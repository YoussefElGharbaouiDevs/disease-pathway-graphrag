"""Trace shared benchmark misses using the saved candidates and model cache.

Original benchmark results are immutable inputs. Diagnostics and a controlled
before/after extraction-repair experiment are written in a separate directory.
"""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3

import numpy as np

from answer import ROOT, lucene_query
from build_paper_index import plain
from chunking_methods import check_spans, metadata_context, structure_chunks
from compare_chunking_methods import (BUDGET, Encoder, all_questions, evaluate,
                                     matches, ranks_bm25, read_corpus,
                                     reciprocal_fusion, returned_chunks)


def index_texts(name, candidate):
    output = []
    for chunk in candidate["chunks"]:
        prefix = metadata_context(chunk) if name == "contextual_metadata_320" else ""
        if name == "contextual_llm_320":
            prefix = chunk["index_context"] + "\n"
        output.append(prefix + plain(chunk["text"]))
    return output


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=ROOT / ".local/chunking_comparison")
    parser.add_argument("--check-repair", action="store_true")
    args = parser.parse_args()
    directory = args.directory.resolve()
    output = directory / "failure_audit"
    output.mkdir(parents=True, exist_ok=True)
    config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
    candidates = json.loads((directory / "candidates.json").read_text(encoding="utf-8"))
    results = json.loads((directory / "results.json").read_text(encoding="utf-8"))
    questions = all_questions()
    if questions != config["questions"]:
        raise ValueError("Question definitions changed since the saved experiment")
    claims = {r["claim_id"]: r for r in map(json.loads,
        (ROOT / "data/reviewed/paper_claims.jsonl").read_text(encoding="utf-8").splitlines())}
    missed = [i for i in range(len(questions)) if all(
        not r["retrievers"]["hybrid"]["tests"][i]["hit_with_budget"] for r in results.values())]
    fingerprints = {name: sha(directory / name) for name in ("candidates.json", "results.json", "config.json")}
    encoder = Encoder(config["embedding_model"], config["device"], directory / "vectors.sqlite")
    qvectors = encoder.encode([questions[i] for i in missed])
    audit = dict(input_sha256=fingerprints, questions={})
    for qi in missed:
        audit["questions"][str(qi)] = dict(question=questions[qi],
            lexical_query=lucene_query(questions[qi], ""), methods={})
    for name, candidate in candidates.items():
        print("Tracing " + name, flush=True)
        chunks = candidate["chunks"]
        units = list(candidate["parents"].values()) if candidate["parents"] else chunks
        byid = {c["chunk_id"]: c for c in units}
        texts = index_texts(name, candidate)
        vectors = encoder.encode(texts)
        lexical = ranks_bm25(texts, [questions[i] for i in missed])
        scores = qvectors @ vectors.T
        counts = {c["chunk_id"]: encoder.token_count(plain(c["text"])) for c in units}
        for position, qi in enumerate(missed):
            gold = {c["chunk_id"] for c in units if matches(qi, [c], claims)}
            dense = list(np.argsort(-scores[position], kind="stable"))
            rankings = dict(bm25=lexical[position], dense=dense,
                            hybrid=reciprocal_fusion(lexical[position], dense))
            row = dict(gold_units=[dict(chunk_id=k, tokens=counts[k], pages=byid[k]["pages"])
                                  for k in sorted(gold)], retrievers={})
            for kind, ranking in rankings.items():
                limited, used = returned_chunks(candidate, ranking, counts, BUDGET)
                uncapped, _ = returned_chunks(candidate, ranking, counts)
                first = next((rank for rank, i in enumerate(ranking, 1)
                    if chunks[i].get("parent_id", chunks[i]["chunk_id"]) in gold), None)
                hit = matches(qi, limited, claims)
                saved = results[name]["retrievers"][kind]["tests"][qi]
                if hit != saved["hit_with_budget"] or [c["chunk_id"] for c in limited] != saved["returned"]:
                    raise AssertionError(f"Saved result did not reproduce: {name}/{kind}/{qi}")
                row["retrievers"][kind] = dict(first_gold_search_rank=first,
                    hit_with_budget=hit, uncapped_hit=matches(qi, uncapped, claims), tokens=used,
                    returned=[dict(chunk_id=c["chunk_id"], source=c["source_id"], pages=c["pages"],
                                   section=c["section"], text=c["text"]) for c in limited])
            query_tokens = re.findall(r'"([^\"]+)"', lucene_query(questions[qi], ""))
            row["query_terms_in_gold"] = {k: [t for t in query_tokens if t in
                re.findall(r"[a-z0-9]+", plain(byid[k]["text"]).lower())] for k in sorted(gold)}
            audit["questions"][str(qi)]["methods"][name] = row
    (output / "diagnostics.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# Shared retrieval failure diagnostics", "",
             "Original candidate snapshots; all BM25/dense/hybrid returned IDs reproduced exactly. "
             "Ranks refer to indexed units before parent deduplication and budget filtering. "
             "A dash means no qualifying unit in that ranker list (hybrid uses the top 50 from each ranker).", ""]
    for qi, data in audit["questions"].items():
        lines += [f"## Question {int(qi)+1}: {data['question']}", "",
                  f"Lexical query: `{data['lexical_query']}`", "",
                  "| Method | Gold units (tokens) | BM25 rank | Dense rank | Hybrid rank | Uncapped hybrid hit |",
                  "|---|---:|---:|---:|---:|---|"]
        for name, row in data["methods"].items():
            ranks = [row["retrievers"][k]["first_gold_search_rank"] or "-" for k in ("bm25", "dense", "hybrid")]
            lines.append(f"| {name} | {', '.join(str(g['tokens']) for g in row['gold_units']) or 'absent'} | "
                         + " | ".join(map(str, ranks)) + f" | {row['retrievers']['hybrid']['uncapped_hit']} |")
        lines.append("")
    (output / "ranks.md").write_text("\n".join(lines), encoding="utf-8")
    # A single diagnostic ablation, not a new production query policy.
    baseline = candidates["structure_240"]
    qi = 7
    gold = {i+1 for i, c in enumerate(baseline["chunks"]) if matches(qi, [c], claims)}
    query = lucene_query(questions[qi], "")
    ablation = []
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE p USING fts5(text)")
        db.executemany("INSERT INTO p(rowid,text) VALUES (?,?)",
                       enumerate(index_texts("structure_240", baseline), 1))
        for mode, expression in (("original", query), ("retain_cause_only", query + ' OR "cause"')):
            order = [r[0] for r in db.execute(
                "SELECT rowid FROM p WHERE p MATCH ? ORDER BY bm25(p),rowid", (expression,))]
            ablation.append(dict(mode=mode, query=expression,
                bm25_gold_rank=next((i for i, key in enumerate(order, 1) if key in gold), None)))
    (output / "cause_term_ablation.json").write_text(json.dumps(ablation, indent=2), encoding="utf-8")
    if args.check_repair:
        records, current_fingerprints = read_corpus()
        repaired = dict(chunks=structure_chunks(records, 240), parents={})
        elements = {e["element_id"]: e for s, raw, es, assets in records for e in es}
        check_spans(repaired["chunks"], elements)
        before = candidates["structure_240"]
        old = {c["chunk_id"] for c in before["chunks"]}
        new = {c["chunk_id"] for c in repaired["chunks"]}
        comparison = dict(original_input_fingerprints=config["input_fingerprints"],
                          repaired_input_fingerprints=current_fingerprints,
                          removed_chunks=sorted(old-new), added_chunks=sorted(new-old))
        if len(old-new) != 1 or len(new-old) != 1:
            raise AssertionError("The controlled repair must change exactly one chunk")
        comparison["only_changed_source"] = [c["source_id"] for c in repaired["chunks"] if c["chunk_id"] in new-old]
        if comparison["only_changed_source"] != ["S016"]:
            raise AssertionError("Unexpected source changed")
        (output / "repair_manifest.json").write_text(json.dumps(comparison, indent=2), encoding="utf-8")
        controls = dict(structure_240_original=before, structure_240_header_repair=repaired)
        controlled_results = evaluate(output, controls, config, encoder)
        for kind in ("bm25", "dense", "hybrid"):
            expected = results["structure_240"]["retrievers"][kind]["tests"]
            actual = controlled_results["structure_240_original"]["retrievers"][kind]["tests"]
            if actual != expected:
                raise AssertionError("Original control did not reproduce all 23 saved results")
        repair_ranks = {}
        qi = 21  # The fixed trial-table question; no new question or target is introduced.
        query_vector = encoder.encode([questions[qi]])
        for name, candidate in controls.items():
            texts = index_texts(name, candidate)
            vectors = encoder.encode(texts)
            lexical = ranks_bm25(texts, [questions[qi]])[0]
            dense = list(np.argsort(-(query_vector @ vectors.T)[0], kind="stable"))
            rankings = dict(bm25=lexical, dense=dense, hybrid=reciprocal_fusion(lexical, dense))
            gold = {i for i, chunk in enumerate(candidate["chunks"]) if matches(qi, [chunk], claims)}
            repair_ranks[name] = {kind: next((rank for rank, i in enumerate(order, 1) if i in gold), None)
                                  for kind, order in rankings.items()}
        (output / "repair_ranks.json").write_text(json.dumps(repair_ranks, indent=2), encoding="utf-8")
    for name, digest in fingerprints.items():
        if sha(directory / name) != digest:
            raise AssertionError("Original benchmark input was overwritten")
    print("Failure audit saved to " + str(output), flush=True)


if __name__ == "__main__":
    main()
