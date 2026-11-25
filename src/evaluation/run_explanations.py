"""Step 6: batch-run generated explanations for the featured diagnoses and summarise failures.

Featured diagnoses are chosen by reviewed evidence coverage (docs/product_decisions.md), computed here
from ressources/evidence/claims.json so the choice is reproducible: rank diagnoses by the number of
non-limitation claims that target them (explanation_target_codes), then by how many claim types they
have, then by code. Only diagnoses present in the Neo4j graph are kept.

Each diagnosis is run at depths 1, 2 and 3 with one fixed question. Every result is saved, and a review
sheet lists each model-written sentence beside the exact evidence it cites, for a human to mark.

    python src/evaluation/run_explanations.py --profile local              # needs Neo4j and an LLM key
    python src/evaluation/run_explanations.py --profile local --list       # only show the featured ranking
    python src/evaluation/run_explanations.py --profile local --run-id X   # resume run X (skips finished items)

A provider failure (rate limit, timeout) is recorded as provider_error, not as a failed check, and is
retried when the run is resumed. Output goes to .local/step6/<run-id>/ (not committed).
"""
import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
for folder in ("src/retrieval", "src/generation"):
    if str(ROOT / folder) not in sys.path:
        sys.path.insert(0, str(ROOT / folder))

CLAIMS = ROOT / "ressources/evidence/claims.json"
RUNS = ROOT / ".local/step6"
QUESTION = "What could contribute to {name}?"
DEPTHS = (1, 2, 3)


def load_claims(path=CLAIMS):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data["claims"] if isinstance(data, dict) else data


MIN_CLAIMS = 2   # a diagnosis needs at least two reviewed explanatory claims to be featured


def featured(claims, graph_codes=None, n=7, min_claims=MIN_CLAIMS):
    """Return [(code, claim_count, claim_types)] ranked by reviewed explanatory coverage."""
    counts, types = Counter(), {}
    for claim in claims:
        if claim["claim_type"] == "study_limitation":
            continue
        sources = set(claim.get("explanation_source_codes") or [])
        for code in set(claim.get("explanation_target_codes") or []) - sources:   # same backward-only rule as answer.py
            counts[code] += 1
            types.setdefault(code, set()).add(claim["claim_type"])
    ranked = sorted((c for c in counts if counts[c] >= min_claims), key=lambda c: (-counts[c], -len(types[c]), c))
    if graph_codes is not None:
        ranked = [c for c in ranked if c in graph_codes]
    return [(c, counts[c], sorted(types[c])) for c in ranked[:n]]


def check_name(error):
    """'Sentence 3 (contributors): words not supported ...: a, b.' -> 'words not supported by the cited evidence'."""
    text = re.sub(r"^Sentence \d+ \([^)]*\): ", "", error)
    text = re.sub(r"\s*[:;(\[].*$", "", text).rstrip(".")
    return re.sub(r"^\d+ sentences cite", "N sentences cite", text)


def outcome(explanation):
    attempts = explanation.get("attempts", [])
    if any("error" in a for a in attempts):
        return "provider_error"
    return explanation["status"]


def summarise(results):
    done = [r for r in results if r["outcome"] != "provider_error"]
    generated = [r for r in done if r["outcome"] == "generated"]
    first = [r for r in generated if r["attempts"] == 1]
    checks = Counter(check_name(e) for r in done for e in r["errors"])
    return {"runs": len(results), "provider_errors": len(results) - len(done), "completed": len(done),
            "generated": len(generated), "fallback": len(done) - len(generated),
            "passed_first_attempt": len(first), "failed_checks": dict(checks.most_common())}


def review_rows(run_name, packet):
    explanation = packet["explanation"]
    evidence = {i["id"]: i for i in explanation["evidence"]}
    for n, s in enumerate(explanation["sentences"], 1):
        if s.get("written_by") == "code":
            continue
        cited = " || ".join(f"{c}: {evidence[c]['text']}" for c in s["cite"] if c in evidence)
        yield {"run": run_name, "code": packet["diagnosis"]["code"], "depth": packet["depth"], "sentence": n,
               "section": s["section"], "text": s["text"], "cites": " ".join(s["cite"]), "cited_evidence": cited,
               "faithful (yes/no)": "", "problem": "", "reviewer": ""}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile", required=True, choices=("local", "public"))
    parser.add_argument("--count", type=int, default=7)
    parser.add_argument("--list", action="store_true", help="Show the featured ranking and exit.")
    parser.add_argument("--run-id", help="Resume this run; finished items are skipped.")
    parser.add_argument("--pause", type=float, default=15.0, help="Seconds between diagnoses runs (free-tier rate limits).")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    import answer
    client = answer.Client()
    diagnoses = {d["code"]: d["name"] for d in answer.list_diagnoses(client)}
    chosen = featured(load_claims(), set(diagnoses), args.count)
    print("Featured diagnoses (reviewed explanatory claims, claim types):")
    for code, count, kinds in chosen:
        print(f"  {code}  {diagnoses[code]}: {count} claims, {', '.join(kinds)}")
    if args.list:
        return

    from paper_retriever import PaperRetriever
    from explain import explain, PROMPT_VERSION
    from llm_client import LLMClient
    retriever, llm = PaperRetriever(profile=args.profile), LLMClient()
    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = RUNS / run_id
    folder.mkdir(parents=True, exist_ok=True)

    results = []
    for code, _, _ in chosen:
        for depth in DEPTHS:
            name = f"{code}_d{depth}"
            path = folder / f"{name}.json"
            if path.exists():
                packet = json.loads(path.read_text(encoding="utf-8"))
                if (outcome(packet["explanation"]) != "provider_error"
                        and packet["explanation"]["prompt_version"] == PROMPT_VERSION):
                    print(f"{name}: already done ({outcome(packet['explanation'])})")
                    results.append((name, packet))
                    continue
            packet = answer.retrieve(QUESTION.format(name=diagnoses[code]), code, depth=depth,
                                     client=client, paper_retriever=retriever)
            packet["explanation"] = explain(packet, llm)
            path.write_text(json.dumps(packet, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"{name}: {outcome(packet['explanation'])} after {len(packet['explanation']['attempts'])} attempt(s)")
            results.append((name, packet))
            time.sleep(args.pause)

    table = []
    for name, packet in results:
        e = packet["explanation"]
        table.append({"run": name, "code": packet["diagnosis"]["code"], "depth": packet["depth"],
                      "outcome": outcome(e), "attempts": len(e["attempts"]),
                      "errors": [err for a in e["attempts"] for err in a.get("errors", [])],
                      "provider_error": next((a["error"] for a in e["attempts"] if "error" in a), None)})
    summary = dict(summarise(table), run_id=run_id, prompt_version=PROMPT_VERSION, profile=args.profile,
                   model=llm.describe(), question=QUESTION, featured=[c for c, _, _ in chosen], results=table)
    (folder / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    rows = [row for name, packet in results if outcome(packet["explanation"]) == "generated"
            for row in review_rows(name, packet)]
    with open(folder / "review.csv", "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["run"])
        writer.writeheader()
        writer.writerows(rows)

    print(f"\n{'run':10} {'outcome':15} attempts")
    for row in table:
        print(f"{row['run']:10} {row['outcome']:15} {row['attempts']}")
    print(f"\nGenerated {summary['generated']}/{summary['completed']} (first attempt {summary['passed_first_attempt']}), "
          f"fallback {summary['fallback']}, provider errors {summary['provider_errors']}")
    for check, n in summary["failed_checks"].items():
        print(f"  {n:3}  {check}")
    print(f"\nSaved to {folder}  (summary.json, review.csv with {len(rows)} sentences to review)")
    if summary["provider_errors"]:
        print(f"Rerun with --run-id {run_id} to retry the provider errors.")


if __name__ == "__main__":
    main()
