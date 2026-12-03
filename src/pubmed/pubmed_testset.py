"""Hand-labelled test set for the reader: pick abstracts, label them, score any model against them.

    # 1. Pick 20 abstracts (stratified by study type) and write the label file to fill in.
    #    --prefill copies a reader's answers in as a starting point to correct (marked "prefilled").
    python src/pubmed/pubmed_testset.py pick --disease J44 --n 20 [--prefill openai/gpt-oss-120b]

    # 2. Print a review sheet (abstract + current labels) to .local/pubmed/testset/J44_sheet.md
    python src/pubmed/pubmed_testset.py sheet --disease J44

    # 3. Score a model's reader output against the labels.
    python src/pubmed/pubmed_testset.py score --disease J44 --model openai/gpt-oss-120b

Labels live in ressources/pubmed/testset/<code>_labels.jsonl, one line per abstract:
    {"pmid": "...", "title": "...", "status": "todo|done", "relations": [{cause, relation, outcome, study_design, sentence}]}
Only lines with status "done" are scored. A match is the same mapped cause, the same relation type
and an on-target outcome; a cause that maps to no node is compared by its normalised text.
"""
import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pubmed_common as pc
from pubmed_check import Mapper, decide, expand, on_target

TESTSET = pc.RES / "testset"


def labels_path(code):
    return TESTSET / f"{code}_labels.jsonl"


def stratum(abstract):
    types = {pc.normalise(t) for t in abstract.get("publication_types", [])}
    if types & {"meta-analysis", "systematic review"}:
        return "meta-analysis"
    if types & {"randomized controlled trial", "clinical trial"}:
        return "trial"
    if "observational study" in types:
        return "observational"
    return "other"


def pick(abstracts, n=20, seed=7):
    """Round-robin over study-type strata so the set is not all one design. Deterministic."""
    rng = random.Random(seed)
    strata = {}
    for abstract in abstracts:
        strata.setdefault(stratum(abstract), []).append(abstract)
    for items in strata.values():
        rng.shuffle(items)
    chosen, order = [], sorted(strata)
    while len(chosen) < n and any(strata.values()):
        for name in order:
            if strata[name] and len(chosen) < n:
                chosen.append(strata[name].pop())
    return chosen


def cmd_pick(code, n, prefill=None, force=False):
    path = labels_path(code)
    if path.exists() and not force:
        raise SystemExit(f"{path.relative_to(pc.ROOT)} already exists; labels are hand work, so it is not overwritten (use --force).")
    abstracts = pc.read_jsonl(pc.abstracts_path(code))
    if len(abstracts) < n:
        raise SystemExit(f"Only {len(abstracts)} abstracts for {code}; fetch more first.")
    answers = {}
    if prefill:
        answers = {r["pmid"]: r.get("relations", []) for r in pc.read_jsonl(pc.read_path(code, prefill)) if not r.get("error")}
    rows = []
    for abstract in pick(abstracts, n):
        row = {"pmid": abstract["pmid"], "title": abstract["title"], "stratum": stratum(abstract), "status": "todo",
               "relations": answers.get(abstract["pmid"], [])}
        if abstract["pmid"] in answers:
            row["prefilled"] = prefill
        rows.append(row)
    pc.write_jsonl(path, rows)
    return path, Counter(r["stratum"] for r in rows)


def cmd_sheet(code):
    abstracts = {a["pmid"]: a for a in pc.read_jsonl(pc.abstracts_path(code))}
    out = pc.LOCAL / "testset" / f"{code}_sheet.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"# Test set review sheet: {code}", "",
             "Edit the labels in ressources/pubmed/testset/ (set status to done when a line is checked). "
             "This sheet is regenerated and git-ignored.", ""]
    for i, row in enumerate(pc.read_jsonl(labels_path(code)), 1):
        abstract = abstracts.get(row["pmid"], {})
        lines += [f"## {i}. PMID {row['pmid']} ({row.get('stratum', '?')}, {row.get('status')})", "",
                  f"**{abstract.get('title', row.get('title', ''))}**", "", abstract.get("abstract", "(abstract not fetched)"), "",
                  "Current labels:" if row["relations"] else "No labels yet.", ""]
        for r in row["relations"]:
            lines.append(f"- {r.get('cause')} -> {r.get('relation')} -> {r.get('outcome')} · \"{r.get('sentence')}\"")
        lines.append("")
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def key(relation, entry, mapper, abstract=None):
    text = relation.get("cause", "")
    cause = mapper.map(text) or mapper.map(expand(text, abstract)) or "TXT:" + pc.normalise(text)
    outcome = entry["code"] if on_target(relation.get("outcome", ""), entry) else "TXT:" + pc.normalise(relation.get("outcome", ""))
    return cause, relation.get("relation"), outcome


def prf(tp, n_pred, n_gold):
    p = tp / n_pred if n_pred else 0.0
    r = tp / n_gold if n_gold else 0.0
    return {"precision": round(p, 3), "recall": round(r, 3), "f1": round(2 * p * r / (p + r), 3) if p + r else 0.0,
            "tp": tp, "predicted": n_pred, "gold": n_gold}


def score(labels, predictions, entry, mapper, abstracts=None):
    """labels and predictions: {pmid: [relations]}. Strict = cause+relation+outcome; loose ignores relation type."""
    totals = Counter()
    per_relation = {r: Counter() for r in pc.RELATIONS}
    missing = []
    for pmid, gold_relations in labels.items():
        if pmid not in predictions:
            missing.append(pmid)
        abstract = (abstracts or {}).get(pmid)
        gold = {key(r, entry, mapper, abstract) for r in gold_relations}
        pred = {key(r, entry, mapper, abstract) for r in predictions.get(pmid, [])}
        totals["tp"] += len(gold & pred)
        totals["pred"] += len(pred)
        totals["gold"] += len(gold)
        totals["loose_tp"] += len({(c, o) for c, _, o in gold} & {(c, o) for c, _, o in pred})
        totals["loose_pred"] += len({(c, o) for c, _, o in pred})
        totals["loose_gold"] += len({(c, o) for c, _, o in gold})
        for rel in pc.RELATIONS:
            g = {k for k in gold if k[1] == rel}
            p = {k for k in pred if k[1] == rel}
            per_relation[rel].update(tp=len(g & p), pred=len(p), gold=len(g))
    return {"abstracts": len(labels), "missing_predictions": missing,
            "strict": prf(totals["tp"], totals["pred"], totals["gold"]),
            "loose_ignoring_relation_type": prf(totals["loose_tp"], totals["loose_pred"], totals["loose_gold"]),
            "per_relation": {r: prf(c["tp"], c["pred"], c["gold"]) for r, c in per_relation.items()}}


def cmd_score(code, model):
    rows = [r for r in pc.read_jsonl(labels_path(code)) if r.get("status") == "done"]
    if not rows:
        raise SystemExit("No labels with status 'done' yet.")
    labels = {r["pmid"]: r["relations"] for r in rows}
    predictions = {r["pmid"]: r.get("relations", []) for r in pc.read_jsonl(pc.read_path(code, model)) if not r.get("error")}
    entry, mapper = pc.disease(code), Mapper.load()
    abstracts = {a["pmid"]: a for a in pc.read_jsonl(pc.abstracts_path(code))}
    result = score(labels, predictions, entry, mapper, abstracts)
    # The pipeline only keeps what passes the code checks, so score that too: it is what reaches the graph.
    checked = {pmid: [r for r in rels if pmid in abstracts and decide(r, abstracts[pmid], entry, mapper)[0] == "kept"]
               for pmid, rels in predictions.items()}
    result["after_checks"] = {k: v for k, v in score(labels, checked, entry, mapper, abstracts).items() if k != "missing_predictions"}
    result.update(disease=code, model=model)
    out = pc.DATA / "scores" / code / f"{pc.slug(model)}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result, out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("pick")
    p.add_argument("--disease", required=True)
    p.add_argument("--n", type=int, default=20)
    p.add_argument("--prefill", help="Model whose reader output pre-fills the labels.")
    p.add_argument("--force", action="store_true")
    s = sub.add_parser("sheet")
    s.add_argument("--disease", required=True)
    c = sub.add_parser("score")
    c.add_argument("--disease", required=True)
    c.add_argument("--model", required=True)
    args = parser.parse_args(argv)
    if args.command == "pick":
        path, strata = cmd_pick(args.disease, args.n, args.prefill, args.force)
        print(f"Wrote {path.relative_to(pc.ROOT)}: {dict(strata)}")
    elif args.command == "sheet":
        print(f"Wrote {cmd_sheet(args.disease)}")
    else:
        result, out = cmd_score(args.disease, args.model)
        s = result["strict"]
        a = result["after_checks"]["strict"]
        print(f"{args.model} on {result['abstracts']} labelled abstracts")
        print(f"  reader output : precision {s['precision']}, recall {s['recall']}, F1 {s['f1']} "
              f"(loose F1 {result['loose_ignoring_relation_type']['f1']})")
        print(f"  after checks  : precision {a['precision']}, recall {a['recall']}, F1 {a['f1']} "
              f"(loose F1 {result['after_checks']['loose_ignoring_relation_type']['f1']})")
        if result["missing_predictions"]:
            print(f"warning: no prediction for {len(result['missing_predictions'])} labelled PMIDs (read them first)")
        print(f"Written: {out.relative_to(pc.ROOT)}")


if __name__ == "__main__":
    main()
