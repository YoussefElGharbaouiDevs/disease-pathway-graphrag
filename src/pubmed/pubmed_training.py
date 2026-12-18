"""Export checked targets with one global PMID holdout across all diseases."""
import argparse
from pathlib import Path

import pubmed_common as pc


def pmid(value):
    raw = str(value).strip()
    if not raw.isascii() or not raw.isdigit() or int(raw) <= 0:
        raise ValueError(f"Invalid PMID {raw!r}")
    return str(int(raw))


def holdout(folder):
    manifest = pc.load_json(folder / "holdout.json")
    expected = set(manifest["label_files"])
    paths = sorted(folder.glob("*_labels.jsonl"))
    if not paths or not expected or expected != {p.name for p in paths}:
        raise ValueError("Missing or undeclared test set. Update holdout.json before exporting.")
    held = set()
    for path in paths:
        rows = pc.read_jsonl(path)
        if not rows or pc.digest(rows) != manifest["label_files"][path.name]:
            raise ValueError(f"Changed test set: {path.name}. Verify the holdout manifest.")
        held.update(pmid(r["pmid"]) for r in rows)
    return held, manifest


def export(rows, path, model, versions, folder=pc.RES / "testset"):
    held, manifest = holdout(folder)
    unique = {}
    for row in rows:
        key = pmid(row["pmid"])
        item = dict(row, pmid=key)
        if key in unique and item != unique[key]:
            raise ValueError(f"Conflicting targets for PMID {key}")
        unique[key] = item
    train = [r for key, r in unique.items() if key not in held]
    if held.intersection(r["pmid"] for r in train):
        raise ValueError("Evaluation leakage")
    report = dict(model=model, prompt_versions=versions, holdout=manifest, input_sha256=pc.digest(rows),
                  held_out=len(held), excluded=len(unique.keys() & held), training=len(train),
                  duplicates=len(rows) - len(unique), training_sha256=pc.digest(train))
    pc.write_jsonl(path, train)
    pc.write_json(Path(path).with_suffix(".manifest.json"), report)
    return report


def from_checked(doc):
    """Keep negative examples, grouping only by the original abstract ID."""
    # Do not teach that an unresolved comparison is a negative example.
    pending = {d["pmid"] for d in doc.get("decisions", []) if d["decision"].startswith("review_")}
    groups = {key: [] for key in doc["checked_pmids"]}
    for link in doc["links"]:
        for e in link["findings"]:
            groups[e["pmid"]].append({k: e[k] for k in ("cause", "relation", "outcome", "sentence", "study_design")})
    code = doc["summary"]["disease"]
    return [{"code": code, "pmid": key, "relations": relations} for key, relations in groups.items()
            if key not in pending]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disease", required=True)
    parser.add_argument("--model", required=True)
    args = parser.parse_args()
    code = pc.disease(args.disease)["code"]
    stem = pc.slug(args.model)
    doc = pc.load_json(pc.DATA / "checked" / code / f"{stem}.json")
    print(export(from_checked(doc), pc.DATA / "training" / code / f"{stem}.jsonl",
                 doc["summary"]["model"], doc["summary"]["prompt_versions"]))
