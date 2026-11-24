"""Step 3 — controlled retrieval comparison on development data only.

One factor changes at a time under the same retriever, model, corpus and budget
(5 passages / 4,096 reference tokens):
  chunking:     A structure-240 (baseline) · B semantic p90 · C semantic p90 + neighbour expansion
                · D structure-240 + neighbour expansion (control: separates expansion from semantic cuts)
  query policy: baseline stop list · keep causal and disease terms
Scored on evaluation v1 development (16 supported cases) and on the paper-evidence groups of
the product development questions. Never loads reserved_final. Does not select a winner.

    python src/evaluation/compare_configurations.py              # all configurations
    python src/evaluation/compare_configurations.py --only D     # one chunking, both query policies
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from statistics import mean, median
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
for folder in ("src/evaluation", "src/retrieval", "src/extraction"):
    if str(ROOT / folder) not in sys.path:
        sys.path.insert(0, str(ROOT / folder))
import paper_retriever as shared
import run_development
from run_development import collectively_covered, intact
from suite import load_questions

PRODUCT = ROOT / "evaluation/product_v1"
RUNS = ROOT / ".local/evaluation_runs"
PAPER_KINDS = ("reviewed_claim", "prepared_element")
CHUNKINGS = {
    "A": ("structure-240 (baseline)", shared.BASELINE_INDEX, None),
    "B": ("semantic p90", None, None),
    "C": ("semantic p90 + neighbours", None, "neighbors"),
    "D": ("structure-240 + neighbours", shared.BASELINE_INDEX, "neighbors"),
}
POLICIES = ("baseline", "keep_causal_terms")
TRACKED = ("src/evaluation/compare_configurations.py", "src/evaluation/run_development.py",
           "src/retrieval/paper_retriever.py", "src/retrieval/build_variant_index.py",
           "src/retrieval/chunking_methods.py", "evaluation/product_v1/questions.json",
           "evaluation/product_v1/evidence_map.json", "evaluation/v1_2/manifest.json")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def product_cases():
    questions = {c["case_id"]: c["question"] for c in
                 json.loads((PRODUCT / "questions.json").read_text(encoding="utf-8"))["cases"]}
    mapping = json.loads((PRODUCT / "evidence_map.json").read_text(encoding="utf-8"))
    with open(ROOT / "data/extracted/diagnoses.csv", encoding="utf-8-sig", newline="") as stream:
        names = {r["code"]: r["name"] for r in csv.DictReader(stream)}
    cases = []
    for case in mapping["cases"]:
        groups = [[k for k in g["any_of"] if mapping["evidence"][k]["kind"] in PAPER_KINDS] for g in case["support_groups"]]
        groups = [g for g in groups if g]  # graph facts come from Neo4j, not paper retrieval
        if groups:
            cases.append(dict(case_id=case["case_id"], question=questions[case["case_id"]],
                              diagnosis=names.get(case.get("final_diagnosis")), groups=groups))
    return cases, mapping["evidence"]


def score_product(retriever, cases, bank):
    rows, seconds = [], []
    for case in cases:
        started = time.perf_counter()
        passages = retriever.search(case["question"], case["diagnosis"])["passages"]
        seconds.append(time.perf_counter() - started)
        strict = all(any(any(intact(bank[k], p, False) for p in passages) for k in g) for g in case["groups"])
        collective = all(any(collectively_covered(bank[k], passages, False) for k in g) for g in case["groups"])
        rows.append(dict(case_id=case["case_id"], strict=strict, collective=collective,
                         tokens=sum(p["tokens"] for p in passages),
                         returned=[(p["source_id"], p["pages"]) for p in passages]))
    return rows, seconds


def time_development(retriever):
    seconds = []
    for item in load_questions("development"):
        started = time.perf_counter()
        retriever.search(item["question"])
        seconds.append(time.perf_counter() - started)
    return seconds


def main(only=None):
    started = datetime.now(timezone.utc)
    out = RUNS / ("comparison_" + started.strftime("%Y%m%dT%H%M%SZ"))
    out.mkdir(parents=True)
    print("Loading pinned MiniLM and reference tokenizer once...", flush=True)
    encoder = shared.load_dense_encoder()
    tokenizer = shared.ReferenceTokenizer()
    import build_variant_index
    semantic = build_variant_index.default_output("semantic_p90")
    build_seconds = None
    wanted = only or list(CHUNKINGS)
    if any(k in ("B", "C") for k in wanted) and not semantic.exists():
        print("Building semantic p90 index (sentence-boundary encoding on CPU)...", flush=True)
        t0 = time.perf_counter()
        build_variant_index.build("semantic_p90", profile="local", encoder=encoder)
        build_seconds = round(time.perf_counter() - t0, 1)
    indexes = {"A": shared.BASELINE_INDEX, "B": semantic, "C": semantic, "D": shared.BASELINE_INDEX}
    cases, bank = product_cases()
    results = []
    for key, (label, _, expansion) in CHUNKINGS.items():
        if key not in wanted:
            continue
        for policy in POLICIES:
            name = f"{key}_{policy}"
            print(f"\n== {name}: {label}, query {policy}", flush=True)
            t0 = time.perf_counter()
            retriever = shared.PaperRetriever(indexes[key], profile="local", mode="hybrid", encoder=encoder,
                                              tokenizer=tokenizer, query_policy=policy, expansion=expansion)
            setup = time.perf_counter() - t0
            dev, _ = run_development.run(retriever, use_graph=False, output_root=out / name)
            product, product_seconds = score_product(retriever, cases, bank)
            dev_seconds = time_development(retriever)
            s = dev["summary"]
            results.append(dict(
                config=name, chunking=label, index=indexes[key].relative_to(ROOT).as_posix(),
                index_sha256=retriever.index_sha256, expansion=expansion, query_policy=policy,
                chunks=len(retriever.chunks), index_tokens=sum(retriever.tokens),
                median_chunk_tokens=median(retriever.tokens),
                dev_quote_integrity=s["corpus_quote_integrity"],
                dev_retrieved_strict=s["a_retrieved_strict"], dev_retrieved_collective=s["a_retrieved_collective"],
                dev_supported_cases=s["supported_cases"],
                dev_median_tokens=median(c["tokens_used"] for c in dev["cases"] if c["scored"]),
                product_strict=sum(r["strict"] for r in product), product_collective=sum(r["collective"] for r in product),
                product_cases=len(product), product_rows=product,
                dev_cases=[{k: c[k] for k in ("case_id", "pass_retrieved_strict", "pass_retrieved_collective", "tokens_used")}
                           for c in dev["cases"] if c["scored"]],
                setup_seconds=round(setup, 1),
                mean_query_seconds=round(mean(dev_seconds + product_seconds), 3)))
            r = results[-1]
            print(f"   dev strict {r['dev_retrieved_strict']}/16 · collective {r['dev_retrieved_collective']}/16 · "
                  f"product {r['product_strict']}/{r['product_cases']} · {r['chunks']} chunks · "
                  f"{r['mean_query_seconds']} s/query", flush=True)
    record = dict(
        step="3 — controlled comparison", status="development_only_no_selection",
        started_utc=started.isoformat(), finished_utc=datetime.now(timezone.utc).isoformat(),
        git_head=run_development.git_head(), code_sha256={p: sha(ROOT / p) for p in TRACKED},
        model=encoder.description, tokenizer=tokenizer.description,
        budget={"max_passages": shared.MAX_PASSAGES, "max_tokens": shared.MAX_TOKENS}, fusion=shared.FUSION,
        semantic_index_build_seconds=build_seconds, reserved_final_loaded=False, results=results)
    (out / "results.json").write_bytes((json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode())
    lines = ["| Config | Chunking | Query | Dev strict /16 | Dev collective /16 | Product strict | Dev median tokens | Chunks | Index tokens | s/query |",
             "|---|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for r in results:
        lines.append(f"| {r['config']} | {r['chunking']} | {r['query_policy']} | {r['dev_retrieved_strict']} | "
                     f"{r['dev_retrieved_collective']} | {r['product_strict']}/{r['product_cases']} | {r['dev_median_tokens']} | "
                     f"{r['chunks']} | {r['index_tokens']} | {r['mean_query_seconds']} |")
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n" + "\n".join(lines))
    print("\nSaved:", out.relative_to(ROOT).as_posix())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", nargs="+", choices=sorted(CHUNKINGS), help="Run only these chunkings.")
    main(parser.parse_args().only)
