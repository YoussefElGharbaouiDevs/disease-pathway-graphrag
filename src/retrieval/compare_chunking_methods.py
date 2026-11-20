"""Compare chunking methods on saved PDF extraction with interchangeable models."""
import argparse
from collections import Counter
from contextlib import closing
from functools import lru_cache
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import sqlite3
from statistics import median
import time

import numpy as np

from answer import ROOT, lucene_query
from benchmark_chunks import QUESTIONS
from benchmark_structured_papers import LAYOUT_QUESTIONS
from build_paper_index import load_sources, prepare, plain, normalized as normalize_text
from chunking_methods import check_spans, make_candidates, metadata_context
from experiment_models import Encoder, generate_contexts

DEFAULT_EMBEDDING = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_CONTEXT = "Qwen/Qwen2-0.5B-Instruct"
BUDGET = 4096
normalized = lru_cache(maxsize=20000)(normalize_text)


def cached_model(name):
    location = Path.home() / ".cache/huggingface/hub" / ("models--" + name.replace("/", "--")) / "snapshots"
    if location.is_dir():
        snapshots = sorted(p for p in location.iterdir() if p.is_dir())
        if snapshots:
            return str(snapshots[-1])
    return name


def read_corpus():
    sources, unavailable = load_sources(profile="local")
    corrections_path = ROOT / "ressources/evidence/structure_corrections.json"
    corrections = json.loads(corrections_path.read_text(encoding="utf-8"))
    records = []
    fingerprints = {}
    for source in sources:
        cache = ROOT / ".local/structured_papers" / f"{source['source_id']}.json"
        raw = json.loads(cache.read_text(encoding="utf-8"))
        if raw["sha256"] != source["sha256"]:
            raise ValueError("Saved extraction does not match its PDF")
        elements, assets = prepare(source, raw, corrections)
        records.append((source, raw, elements, assets))
        fingerprints[source["source_id"]] = dict(pdf=source["sha256"], extraction=hashlib.sha256(cache.read_bytes()).hexdigest())
    fingerprints["corrections"] = hashlib.sha256(corrections_path.read_bytes()).hexdigest()
    return records, fingerprints


def all_questions():
    return [q for q, ids in QUESTIONS] + [q for q, sid, eid, anchors in LAYOUT_QUESTIONS]


def matches(question_index, hits, claims):
    if question_index < len(QUESTIONS):
        ids = QUESTIONS[question_index][1]
        return all(any(h["source_id"] == claims[key]["source_id"] and
                       normalized(claims[key]["quote"]) in normalized(h["text"]) for h in hits) for key in ids)
    question, sid, eid, anchors = LAYOUT_QUESTIONS[question_index-len(QUESTIONS)]
    return any(any(s["element_id"] == sid+":"+eid for s in h["spans"]) and
               all(normalized(anchor) in normalized(h["text"]) for anchor in anchors) for h in hits)


def ranks_bm25(index_texts, questions):
    output = []
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE passages USING fts5(text)")
        db.executemany("INSERT INTO passages(rowid,text) VALUES (?,?)", enumerate(index_texts, 1))
        for question in questions:
            output.append([row[0]-1 for row in db.execute(
                "SELECT rowid FROM passages WHERE passages MATCH ? ORDER BY bm25(passages),rowid",
                (lucene_query(question, ""),))])
    return output


def reciprocal_fusion(lexical, dense):
    scores = Counter()
    for ranking in (lexical[:50], dense[:50]):
        for rank, index in enumerate(ranking, 1):
            scores[index] += 1 / (60 + rank)
    return sorted(scores, key=lambda index: (-scores[index], index))


def returned_chunks(candidate, ranking, token_counts, budget=None):
    output, seen, used = [], set(), 0
    for index in ranking:
        leaf = candidate["chunks"][index]
        chunk = candidate["parents"].get(leaf.get("parent_id"), leaf)
        if chunk["chunk_id"] in seen:
            continue
        seen.add(chunk["chunk_id"])
        cost = token_counts[chunk["chunk_id"]]
        if budget is not None and used + cost > budget:
            continue
        output.append(chunk)
        used += cost
        if len(output) == 5:
            break
    return output, used


def evaluate(directory, candidates, config, encoder):
    questions = all_questions()
    tracked = [Path(__file__), Path(__file__).with_name("chunking_methods.py"),
               Path(__file__).with_name("experiment_models.py"),
               Path(__file__).with_name("benchmark_chunks.py"),
               Path(__file__).with_name("benchmark_structured_papers.py"),
               ROOT / "data/reviewed/paper_claims.jsonl"]
    (directory / "evaluation_manifest.json").write_text(json.dumps(dict(
        questions=questions, budget=BUDGET, max_passages=5,
        sha256={str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in tracked}
    ), indent=2), encoding="utf-8")
    claims = {r["claim_id"]: r for r in map(json.loads,
              (ROOT / "data/reviewed/paper_claims.jsonl").read_text(encoding="utf-8").splitlines())}
    query_vectors = encoder.encode(questions)
    results = {}
    for name, candidate in candidates.items():
        print("Evaluating " + name, flush=True)
        started = time.perf_counter()
        chunks = candidate["chunks"]
        texts = []
        for chunk in chunks:
            if name == "contextual_metadata_320":
                prefix = metadata_context(chunk)
            elif name == "contextual_llm_320":
                if not chunk.get("index_context"):
                    raise ValueError("Generate LLM contexts before evaluation")
                prefix = chunk["index_context"] + "\n"
            else:
                prefix = ""
            texts.append(prefix + plain(chunk["text"]))
        vectors = encoder.encode(texts)
        lexical = ranks_bm25(texts, questions)
        scores = query_vectors @ vectors.T
        dense = [list(np.argsort(-row, kind="stable")) for row in scores]
        rankings = dict(bm25=lexical, dense=dense,
                        hybrid=[reciprocal_fusion(a, b) for a, b in zip(lexical, dense)])
        returned = list(candidate["parents"].values()) if candidate["parents"] else chunks
        token_counts = {c["chunk_id"]: encoder.token_count(plain(c["text"])) for c in returned}
        intact = sum(any(c["source_id"] == claim["source_id"] and
                         normalized(claim["quote"]) in normalized(c["text"]) for c in returned)
                     for claim in claims.values())
        method = dict(indexed_chunks=len(chunks), returned_units=len(returned), intact_quotes=intact,
                      index_tokens=sum(encoder.token_count(t) for t in texts), retrievers={})
        for retriever, query_rankings in rankings.items():
            tests = []
            for qi, ranking in enumerate(query_rankings):
                top, top_tokens = returned_chunks(candidate, ranking, token_counts)
                limited, used = returned_chunks(candidate, ranking, token_counts, BUDGET)
                rank = next((i for i in range(1, len(limited)+1) if matches(qi, limited[:i], claims)), 0)
                tests.append(dict(question=questions[qi], hit_at_5=matches(qi, top, claims),
                                  hit_with_budget=matches(qi, limited, claims), first_complete_rank=rank,
                                  tokens=used, uncapped_tokens=top_tokens,
                                  returned=[c["chunk_id"] for c in limited],
                                  sources=[c["source_id"] for c in limited]))
            method["retrievers"][retriever] = dict(
                success=sum(t["hit_with_budget"] for t in tests),
                quotations=sum(t["hit_with_budget"] for t in tests[:14]),
                layout=sum(t["hit_with_budget"] for t in tests[14:]),
                uncapped_success=sum(t["hit_at_5"] for t in tests),
                median_tokens=median(t["tokens"] for t in tests),
                tests=tests)
        method["evaluation_seconds"] = time.perf_counter() - started
        results[name] = method
        (directory / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(name, {k: v["success"] for k, v in method["retrievers"].items()}, flush=True)
    return results


def report(directory, config, results):
    contexts = json.loads((directory / "contexts.json").read_text(encoding="utf-8"))
    lines = ["# Chunking method comparison", "",
             "All 16 available PDFs (200 pages), using saved extraction and the existing 23 questions. "
             "The detailed visual PDF audit remains deferred. The same prepared source material, "
             "embedding model and query text are used across candidates.", "",
             "The suite contains 14 questions with complete required quotations and 9 questions with "
             "required source elements and literal anchors. Every local paper is represented. "
             "These are development questions previously used during implementation. "
             "They are not a held-out clinical validation set.", "",
             "## Models and comparison settings", "",
             f"- Embedding model or pinned local snapshot: `{config['embedding_model']}`.",
             f"- Context generator or pinned local snapshot: `{config['context_model']}`.",
             f"- Context generation runtime: `{contexts['settings']['runtime']}`.",
             f"- Device: {config['device']}. Models can be changed in a fresh experiment directory.",
             "- BM25, cosine vector search and equal-weight reciprocal rank fusion (RRF k=60, top 50 from each) were tested.",
             "- Main metric: all required evidence in at most five returned source passages, with a 4,096-token budget. "
             "Token counts use the embedding tokenizer. Whole passages exceeding the remaining budget are skipped. "
             "Parent expansion is counted against the same budget. Each required quotation must be intact in one "
             "returned passage; fragments spread across passages do not pass this strict metric. "
             "The intact-quote column is a corpus coverage check, separate from retrieval success.",
             "- Long chunks are encoded in non-overlapping windows within the encoder limit. "
             "Window embeddings are weighted by their content-token count, averaged and normalized. "
             "No passage tail is silently truncated. This pooling policy is itself a modeling choice.",
             "- Generated prefixes affect retrieval only. Success is checked against the original source text, "
             "excluding those prefixes. Context generation receives no evaluation question or expected answer.", "",
             "## Candidate definitions", "",
             "- Page: one cleaned physical PDF page, including that page's table fragments.",
             "- Structure 160/240/320/480/640: the existing section-aware, sentence-aware windows, about 20% overlap. "
             "Reviewed table continuations and linked captions stay together.",
             "- Semantic p90/p95: adjacent sentence contexts (previous/current/next sentence) are embedded. "
             "Boundary rules protect parenthesized citations and common abbreviations; a single PDF line break alone is not a boundary. "
             "A boundary occurs above the section's 90th/95th distance percentile after at least 80 words. "
             "Prose has a 640-word ceiling and no overlap. Section and table boundaries remain respected. "
             "This is an explicit custom implementation of semantic splitting.",
             "- Hierarchical: 160-word searchable children with approximately 32-word overlap inside the existing "
             "640-word parents. The first retrieved child returns its whole parent, with parents deduplicated. "
             "Tables/captions remain intact. This is two-level parent retrieval, without auto-merging thresholds.",
             "- Contextual metadata 320: the 320-word candidate with paper title, section and content-type prefix.",
             "- Contextual LLM 320: the same chunks with a generated contextual sentence. "
             f"Generation uses a {config['context_prompt_tokens']}-token prompt ceiling, the title, section, "
             "bounded document-opening and section excerpts, and a target-passage excerpt. Maximum output is 72 tokens. "
             "This local bounded-context variant has different model and document-context conditions from Anthropic's published experiment.", "",
             "## Results", "",
             "| Method | Indexed units | Intact quotes in returned units | BM25 success /23 | Dense success /23 | Hybrid success /23 | Hybrid quote /14 | Hybrid layout /9 | Hybrid median tokens | Hybrid uncapped top-5 /23 |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, r in results.items():
        h = r["retrievers"]["hybrid"]
        lines.append(f"| {name} | {r['indexed_chunks']} | {r['intact_quotes']}/27 | "
                     f"{r['retrievers']['bm25']['success']} | {r['retrievers']['dense']['success']} | "
                     f"{h['success']} | {h['quotations']} | {h['layout']} | {h['median_tokens']:g} | "
                     f"{h['uncapped_success']} |")
    lines += ["", "## Indexing cost", "",
              "Token volume includes searchable prefixes and overlapping text. This measures indexed text, "
              "not embedding API charges, GPU memory or elapsed runtime. Hierarchical parent text is returned "
              "after retrieval; only children are embedded.", "",
              "| Method | Indexed tokens |", "|---|---:|"]
    for name, r in results.items():
        lines.append(f"| {name} | {r['index_tokens']:,} |")
    context_values = list(contexts["items"].values())
    lines += ["", f"The generated-context candidate required {len(context_values)} unique passage contexts. "
              f"Empty outputs: {sum(not v.strip() for v in context_values)}. "
              f"Outputs longer than the requested 45 words: {sum(len(v.split()) > 45 for v in context_values)}. "
              "The 45-word instruction is a soft limit; generation has a hard 72-token ceiling. "
              "A small output sample included generic descriptions, copied text and an unfinished sentence. "
              "These prefixes were retained for the benchmark. Generated context has not undergone clinical review "
              "and is used only as a retrieval aid. This is a limitation of this local generation setup, "
              "not a conclusion about what a stronger context model could achieve.",
              "", "## Per-question hybrid results", "",
              "| Question | " + " | ".join(results) + " |",
              "|---|" + "---:|" * len(results)]
    for i, question in enumerate(all_questions()):
        values = [str(r["retrievers"]["hybrid"]["tests"][i]["first_complete_rank"] or "miss")
                  for r in results.values()]
        lines.append("| " + question + " | " + " | ".join(values) + " |")
    lines += ["", "## Runtime and reproducibility", "",
              "The saved context-generation elapsed timer includes long interruptions while the laptop was inactive. "
              "It is unsuitable for comparing inference speed or estimating runtime on another machine. "
              "The run uses local models and a local inference server. No external inference API was called.",
              f"Machine-readable inputs, model configuration, per-question results and generated contexts are in "
              f"`{directory.as_posix()}`.",
              "", "Run stages with the same directory using "
              "`python src/retrieval/compare_chunking_methods.py --stage prepare|contexts|evaluate`. "
              "For another machine, provide `--embedding-model`, `--context-model`, `--device`, "
              "`--context-prompt-tokens` and a fresh `--directory`. "
              "The original PDFs, saved extraction and source correction file must also be available.",
              "", "Example for a fresh experiment on a CUDA host (replace the model IDs):", "",
              "```powershell",
              'python src/retrieval/compare_chunking_methods.py --stage prepare --directory .local/comparison_gpu --embedding-model "EMBEDDING_MODEL_ID" --context-model "CONTEXT_MODEL_ID" --device cuda --context-prompt-tokens 4096',
              "python src/retrieval/compare_chunking_methods.py --stage contexts --directory .local/comparison_gpu --context-batch-size 1",
              "python src/retrieval/compare_chunking_methods.py --stage evaluate --directory .local/comparison_gpu",
              "```", "",
              "Model settings are saved during prepare and reused by subsequent stages. Optional benchmark dependencies "
              "are pinned in requirements-experiments.txt; exact local versions "
              "are recorded in config.json. CUDA support depends on the host's PyTorch installation. "
              "The encoder currently implements symmetric sentence embeddings. Models requiring query/document "
              "instructions, different pooling or specialized loaders need an adapter before a fair comparison. "
              "Increasing the prompt ceiling increases the bounded excerpts; it does not automatically supply the entire paper.",
              "", "## Interpretation limits", "",
              "The largest success count identifies a candidate under this exact model, question set and budget. "
              "A one-question difference is 4.35 percentage points here. Ranking may change with another "
              "embedding model, a more capable context generator, longer document context or new questions. "
              "Retrieval success does not establish clinical correctness or causal validity.",
              "", "Method references: [LlamaIndex semantic and hierarchical parser documentation]"
              "(https://developers.llamaindex.ai/python/framework/module_guides/loading/node_parsers/modules/) "
              "and [Anthropic Contextual Retrieval](https://www.anthropic.com/research/contextual-retrieval).", ""]
    text = "\n".join(lines)
    (directory / "report.md").write_text(text, encoding="utf-8")
    (ROOT / "docs/chunking_methods_comparison.md").write_text(text, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("prepare", "contexts", "evaluate"), required=True)
    parser.add_argument("--directory", type=Path, default=ROOT / ".local/chunking_comparison")
    parser.add_argument("--embedding-model", default=DEFAULT_EMBEDDING)
    parser.add_argument("--context-model", default=DEFAULT_CONTEXT)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--context-prompt-tokens", type=int, default=1600)
    parser.add_argument("--context-batch-size", type=int, default=4)
    parser.add_argument("--skip-generated-context", action="store_true")
    parser.add_argument("--context-server", help="Optional local llama.cpp server URL.")
    args = parser.parse_args()
    directory = args.directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    records, fingerprints = read_corpus()
    config_path = directory / "config.json"
    if args.stage == "prepare":
        config = dict(embedding_model=cached_model(args.embedding_model), context_model=cached_model(args.context_model),
                      device=args.device, context_prompt_tokens=args.context_prompt_tokens,
                      input_fingerprints=fingerprints, questions=all_questions(),
                      packages={n: version(n) for n in ("torch", "transformers", "sentence-transformers", "numpy")})
        if config_path.exists() and json.loads(config_path.read_text(encoding="utf-8")) != config:
            raise ValueError("Experiment config changed. Choose a fresh directory.")
        config_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
        encoder = Encoder(config["embedding_model"], config["device"], directory / "vectors.sqlite")
        started = time.perf_counter()
        candidates = make_candidates(records, encoder)
        elements = {e["element_id"]: e for s, raw, es, assets in records for e in es}
        for name, candidate in candidates.items():
            check_spans(candidate["chunks"], elements)
            check_spans(candidate["parents"].values(), elements)
            print(name, len(candidate["chunks"]), "indexed units", flush=True)
        (directory / "candidates.json").write_text(json.dumps(candidates, ensure_ascii=False), encoding="utf-8")
        (directory / "preparation.json").write_text(json.dumps(dict(seconds=time.perf_counter()-started,
                encoder_seconds=encoder.seconds, encoded_windows=encoder.new_windows), indent=2), encoding="utf-8")
    else:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        if config["input_fingerprints"] != fingerprints:
            raise ValueError("Corpus changed since candidate preparation")
        candidates = json.loads((directory / "candidates.json").read_text(encoding="utf-8"))
        if args.stage == "contexts":
            generate_contexts(candidates["contextual_llm_320"]["chunks"], records,
                              config["context_model"], config["device"], directory / "contexts.json",
                              config["context_prompt_tokens"], args.context_batch_size, args.context_server)
            (directory / "candidates.json").write_text(json.dumps(candidates, ensure_ascii=False), encoding="utf-8")
        else:
            if args.skip_generated_context:
                candidates = {k: v for k, v in candidates.items() if k != "contextual_llm_320"}
            encoder = Encoder(config["embedding_model"], config["device"], directory / "vectors.sqlite")
            results = evaluate(directory, candidates, config, encoder)
            if not args.skip_generated_context:
                report(directory, config, results)
                print("Report saved to docs/chunking_methods_comparison.md", flush=True)


if __name__ == "__main__":
    main()

