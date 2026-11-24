"""Run the development split through the shared paper retriever and score it.

Development only. This module never loads reserved_final. Questions reach the retriever
through suite.load_questions(), which strips gold answers; gold evidence is read
separately by the scorer.

Three things are reported separately and never mixed:
  (a) retrieved  — evidence found in passages returned by the shared retriever
  (b) supplied   — reviewed claims the answer path adds deterministically (claim selection)
  (c) combined   — support groups satisfied by (a) or (b)
Supplied claims never count as retrieval successes.

    python src/evaluation/run_development.py                 # hybrid, needs Neo4j for (b)
    python src/evaluation/run_development.py --no-graph      # (b) recorded as not run
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
for folder in ("src/evaluation", "src/retrieval"):
    if str(ROOT / folder) not in sys.path:
        sys.path.insert(0, str(ROOT / folder))
from suite import SUITE, load_questions
from build_paper_index import normalized
import paper_retriever as shared

SUCCESSOR_MANIFEST = ROOT / "evaluation/v1_2/manifest.json"
RUNS = ROOT / ".local/evaluation_runs"
TRACKED_CODE = ("src/retrieval/paper_retriever.py", "src/retrieval/answer.py", "src/retrieval/claim_mapping.py",
                "src/evaluation/run_development.py", "src/evaluation/suite.py")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git_head():
    head = (ROOT / ".git/HEAD").read_text().strip()
    if head.startswith("ref: "):
        ref = ROOT / ".git" / head[5:]
        return ref.read_text().strip() if ref.is_file() else head
    return head


def merge_overlapping(left, right):
    """Join two normalized texts, removing the overlap that sliding windows repeat."""
    for size in range(min(len(left), len(right)), 0, -1):
        if left.endswith(right[:size]):
            return left + right[size:]
    return left + right


def intact(evidence, passage, designated):
    if passage["source_id"] != evidence["source_id"]:
        return False
    if designated and evidence["kind"] == "prepared_element" and evidence["element_id"] not in passage["element_ids"]:
        return False
    return normalized(evidence["quote"]) in normalized(passage["text"])


def collectively_covered(evidence, passages, designated):
    """Merge only passages that are adjacent in the index (same source, consecutive positions)."""
    same = sorted((p for p in passages if p["source_id"] == evidence["source_id"]), key=lambda p: p["position"])
    span = lambda p: p.get("positions", [p["position"]])
    if designated and evidence["kind"] == "prepared_element":
        if not any(evidence["element_id"] in p["element_ids"] for p in same):
            return False
    runs, current, last = [], "", None
    for passage in same:
        text = normalized(passage["text"])
        if last is not None and min(span(passage)) == last + 1:
            current = merge_overlapping(current, text)
        else:
            if current:
                runs.append(current)
            current = text
        last = max(span(passage))
    if current:
        runs.append(current)
    target = normalized(evidence["quote"])
    return any(target in run for run in runs)


def groups_met(case, found):
    return all(set(group["any_of"]) & found for group in case["support_groups"])


def quote_integrity(retriever, bank):
    """Before any query: does each pinned quote survive intact in at least one returnable passage?"""
    texts = [(c["source_id"], {s["element_id"] for s in c["spans"]}, normalized(t))
             for c, t in zip(retriever.chunks, retriever.texts)]
    return {key: any(sid == e["source_id"] and normalized(e["quote"]) in text for sid, _, text in texts)
            for key, e in bank.items()}


def graph_answer(question, retriever, claim_map):
    """The explorer's own path: answer.retrieve -> retriever.search. None if no single diagnosis resolves."""
    from answer import retrieve
    try:
        packet = retrieve(question, depth=2, limit=3, paper_retriever=retriever, claim_map=claim_map)
    except ValueError as error:
        if "select one diagnosis" in str(error):
            return None
        raise
    return packet


def run(retriever, use_graph=True, output_root=RUNS):
    questions = load_questions("development")  # gold-free inputs; development only
    gold = json.loads((SUITE / "development.json").read_text(encoding="utf-8"))
    cases = {c["case_id"]: c for c in gold["cases"]}
    bank = gold["evidence"]
    claim_map = None
    if use_graph:
        from answer import load_claim_map
        claim_map = load_claim_map(retriever)
    started = datetime.now(timezone.utc)
    integrity = quote_integrity(retriever, bank)
    per_case = []
    for item in questions:
        case = cases[item["case_id"]]
        designated = case["retrieval_mode"] == "designated_location"
        packet = graph_answer(item["question"], retriever, claim_map) if use_graph else None
        if packet is not None:
            passages = packet["candidate_evidence"]["passages"]
            supplied_claims = {c["claim_id"] for c in packet["claims"] + packet["limitations"]}
            diagnosis = packet["diagnosis"]["code"]
        else:
            passages = retriever.search(item["question"])["passages"]
            supplied_claims = set() if use_graph else None
            diagnosis = None
        keys = [k for g in case["support_groups"] for k in g["any_of"]]
        strict = {k for k in keys if any(intact(bank[k], p, designated) for p in passages)}
        collective = {k for k in keys if collectively_covered(bank[k], passages, designated)}
        supplied = None if supplied_claims is None else {
            k for k in keys if bank[k]["kind"] == "reviewed_claim" and bank[k]["claim_id"] in supplied_claims}
        scored = case["answerability"] == "supported"
        per_case.append({
            "case_id": case["case_id"], "scored": scored, "retrieval_mode": case["retrieval_mode"],
            "resolved_diagnosis": diagnosis,
            "returned": [{k: p[k] for k in ("chunk_id", "source_id", "pages", "tokens", "rank")} for p in passages],
            "tokens_used": sum(p["tokens"] for p in passages),
            "retrieved_strict": sorted(strict), "retrieved_collective": sorted(collective),
            "supplied": None if supplied is None else sorted(supplied),
            "pass_retrieved_strict": groups_met(case, strict) if scored else None,
            "pass_retrieved_collective": groups_met(case, collective) if scored else None,
            "pass_supplied": None if (supplied is None or not scored) else groups_met(case, supplied),
            "pass_combined": None if (supplied is None or not scored) else groups_met(case, strict | supplied),
        })
    scored = [c for c in per_case if c["scored"]]
    def total(field):
        values = [c[field] for c in scored]
        return None if any(v is None for v in values) else sum(values)
    summary = {
        "supported_cases": len(scored),
        "corpus_quote_integrity": f"{sum(integrity.values())}/{len(integrity)}",
        "a_retrieved_strict": total("pass_retrieved_strict"),
        "a_retrieved_collective": total("pass_retrieved_collective"),
        "b_supplied_by_claim_selection": total("pass_supplied"),
        "c_combined_strict_or_supplied": total("pass_combined"),
        "boundary_cases_not_scored": len(per_case) - len(scored),
    }
    result = {
        "split": "development", "suite_manifest": "evaluation/v1_2/manifest.json",
        "suite_manifest_sha256": sha(SUCCESSOR_MANIFEST),
        "status": "provisional_baseline_not_a_selected_configuration",
        "started_utc": started.isoformat(), "finished_utc": datetime.now(timezone.utc).isoformat(),
        "git_head": git_head(), "code_sha256": {p: sha(ROOT / p) for p in TRACKED_CODE},
        "retriever": retriever.describe(), "graph_used": use_graph,
        "notes": ["Strict = every support group has an evidence quote intact in one returned passage "
                  "(normalized alphanumeric match, as in the historical comparison).",
                  "Collective = quote covered across returned passages of the same source that are adjacent in the index.",
                  "Supplied claims come from deterministic claim selection and never count as retrieval.",
                  "Answer sufficiency and abstention behaviour require human review and are not scored here."],
        "summary": summary, "quote_integrity": integrity, "cases": per_case,
    }
    directory = Path(output_root) / ("development_" + started.strftime("%Y%m%dT%H%M%SZ"))
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "results.json").write_bytes((json.dumps(result, indent=2, ensure_ascii=False) + "\n").encode())
    return result, directory


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=shared.MODES, default="hybrid")
    parser.add_argument("--no-graph", action="store_true", help="Skip Neo4j; supplied-claim results are recorded as not run.")
    args = parser.parse_args()
    retriever = shared.PaperRetriever(profile="local", mode=args.mode)
    result, directory = run(retriever, use_graph=not args.no_graph)
    print(json.dumps(result["summary"], indent=2))
    print("Saved:", directory.relative_to(ROOT).as_posix())
