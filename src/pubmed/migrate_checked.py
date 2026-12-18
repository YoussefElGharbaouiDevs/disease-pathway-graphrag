"""One-time upgrade from legacy unfiltered training + checked pairs. No network or new readings."""
from collections import Counter

import pubmed_check as ck
import pubmed_common as pc


def upgrade(doc, rows, mapper):
    summary = doc["summary"]
    code = summary["disease"]
    entry = pc.disease(code)
    old = [r for r in doc["decisions"] if r["decision"] == "kept"]
    saved = [(row["pmid"], r) for row in rows for r in row["relations"]]
    if len(rows) != summary["abstracts_read"] - summary["no_abstract"]:
        raise ValueError("Need original unfiltered targets, including negatives")
    findings = []
    for decision, (key, rel) in zip(old, saved, strict=True):
        if key != decision["pmid"] or any(decision[k] != rel[k] for k in ("cause", "relation", "outcome")):
            raise ValueError(f"Legacy targets disagree at PMID {key}")
        node = decision["cause_id"]
        # Only re-map affected concepts. Abbreviations in unrelated claims
        # cannot be expanded again without the original abstract.
        if node in {"DX:E55", "DX:K50", "DX:K51"}:
            node = mapper.map(rel["cause"])
            decision["cause_id"] = node
        reason = ck.assertion_decision(rel["sentence"], node, entry, mapper) if node else "review_concept"
        decision["decision"] = reason
        if reason == "kept":
            findings.append((node, key, rel))
    doc["links"] = ck.grouped_links(code, findings, mapper)
    doc["checked_pmids"] = [r["pmid"] for r in rows]
    summary.update(checked_pmids=len(rows), partial=bool(summary["read_error"] or summary["no_abstract"]),
                   provenance="Migrated from previously checked quotations. Source abstracts were not rechecked.",
                   decisions=dict(Counter(r["decision"] for r in doc["decisions"])), links=len(doc["links"]))
    return doc


def main():
    mapper = ck.Mapper.load()
    plans = []
    for path in sorted((pc.DATA / "checked").glob("*/*.json")):
        doc = pc.load_json(path)
        if "checked_pmids" in doc:
            continue
        rows = pc.read_jsonl(pc.DATA / "training" / path.parent.name / (path.stem + ".jsonl"))
        plans.append(upgrade(doc, rows, mapper))
    for result in plans:
        ck.save(result)
        print(result["summary"])


if __name__ == "__main__":
    main()
