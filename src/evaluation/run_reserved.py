"""Run the reserved final split ONCE with the locked retrieval configuration.

Safeguards:
  * refuses unless the configuration file is locked to the frozen suite manifest;
  * refuses unless the index, code and retriever defaults are exactly the locked ones;
  * refuses if a reserved result was already recorded (one-shot);
  * retrieves every question before the gold answers are read, from gold-free inputs.

Retrieval-only scoring, identical to the development comparison (no graph, no answer model).

    python src/evaluation/run_reserved.py
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
for folder in ("src/evaluation", "src/retrieval", "src/extraction"):
    if str(ROOT / folder) not in sys.path:
        sys.path.insert(0, str(ROOT / folder))
import paper_retriever as shared
from run_development import collectively_covered, git_head, groups_met, intact, quote_integrity
from suite import SUITE, load_questions

RESULT = ROOT / "evaluation/v1_2/reserved_result.json"
RUNS = ROOT / ".local/evaluation_runs"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_locked(config, retriever):
    rc = config["retrieval_configuration"]
    problems = []
    if not config.get("locked"):
        problems.append("configuration is not locked")
    if sha(ROOT / rc["index"]) != rc["index_sha256"] or Path(retriever.index).resolve() != (ROOT / rc["index"]).resolve():
        problems.append("index differs from the locked one")
    for path, digest in rc["code_sha256"].items():
        if sha(ROOT / path) != digest:
            problems.append("code changed since locking: " + path)
    described = retriever.describe()
    if (described["mode"], described["query_policy"], described["expansion"]) != ("hybrid", rc["query_policy"], "neighbors"):
        problems.append("retriever settings differ from the locked ones")
    if described["fusion"] != {k: rc["fusion"][k] for k in shared.FUSION}:
        problems.append("fusion differs from the locked one")
    budget = described["budget"]
    if (budget["max_passages"], budget["max_tokens"]) != (rc["budget"]["max_passages"], rc["budget"]["max_tokens"]):
        problems.append("budget differs from the locked one")
    if problems:
        raise RuntimeError("Refusing the reserved run: " + "; ".join(problems))


def run(retriever, config_path=shared.FINAL_CONFIGURATION, directory=SUITE, result_path=RESULT,
        output_root=RUNS, verify=True):
    result_path = Path(result_path)
    if result_path.exists():
        raise RuntimeError(f"The reserved split was already run ({result_path}); it is used once only")
    config = json.loads(Path(config_path).read_text(encoding="utf-8"))
    if verify:
        check_locked(config, retriever)
    questions = load_questions("reserved_final", final_config_path=config_path, directory=directory)
    started = datetime.now(timezone.utc)
    returned = {q["case_id"]: retriever.search(q["question"])["passages"] for q in questions}
    # Gold is read only after every question has been answered.
    gold = json.loads((Path(directory) / "reserved_final.json").read_text(encoding="utf-8"))
    bank, cases = gold["evidence"], {c["case_id"]: c for c in gold["cases"]}
    per_case = []
    for case_id, passages in returned.items():
        case = cases[case_id]
        designated = case["retrieval_mode"] == "designated_location"
        keys = [k for g in case["support_groups"] for k in g["any_of"]]
        strict = {k for k in keys if any(intact(bank[k], p, designated) for p in passages)}
        collective = {k for k in keys if collectively_covered(bank[k], passages, designated)}
        scored = case["answerability"] == "supported"
        per_case.append({"case_id": case_id, "scored": scored,
                         "pass_retrieved_strict": groups_met(case, strict) if scored else None,
                         "pass_retrieved_collective": groups_met(case, collective) if scored else None,
                         "tokens_used": sum(p["tokens"] for p in passages),
                         "returned": [{k: p[k] for k in ("chunk_id", "source_id", "pages", "tokens", "rank")} for p in passages]})
    scored = [c for c in per_case if c["scored"]]
    integrity = quote_integrity(retriever, bank)
    summary = {"supported_cases": len(scored),
               "retrieved_strict": sum(c["pass_retrieved_strict"] for c in scored),
               "retrieved_collective": sum(c["pass_retrieved_collective"] for c in scored),
               "corpus_quote_integrity": f"{sum(integrity.values())}/{len(integrity)}",
               "median_tokens": sorted(c["tokens_used"] for c in scored)[len(scored) // 2] if scored else None,
               "boundary_cases_not_scored": len(per_case) - len(scored)}
    record = {"split": "reserved_final", "run_once": True, "started_utc": started.isoformat(),
              "finished_utc": datetime.now(timezone.utc).isoformat(), "git_head": git_head(),
              "final_configuration": Path(config_path).resolve().relative_to(ROOT).as_posix()
                                     if Path(config_path).resolve().is_relative_to(ROOT) else str(config_path),
              "final_configuration_sha256": sha(config_path), "retriever": retriever.describe(),
              "scoring": "Retrieval only, as in the development comparison; answer sufficiency not assessed.",
              "summary": summary,
              "cases": [{k: c[k] for k in ("case_id", "scored", "pass_retrieved_strict", "pass_retrieved_collective", "tokens_used")}
                        for c in per_case]}
    directory_out = Path(output_root) / ("reserved_" + started.strftime("%Y%m%dT%H%M%SZ"))
    directory_out.mkdir(parents=True, exist_ok=False)
    (directory_out / "results.json").write_bytes(
        (json.dumps(dict(record, cases=per_case, quote_integrity=integrity), indent=2, ensure_ascii=False) + "\n").encode())
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_bytes((json.dumps(record, indent=2, ensure_ascii=False) + "\n").encode())
    return record


if __name__ == "__main__":
    print("Loading the locked retriever (pinned MiniLM)...", flush=True)
    retriever = shared.PaperRetriever(profile="local")
    record = run(retriever)
    print(json.dumps(record["summary"], indent=2))
    print("Recorded:", RESULT.relative_to(ROOT).as_posix())
