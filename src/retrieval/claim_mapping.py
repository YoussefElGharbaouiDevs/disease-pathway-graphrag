"""Map each reviewed claim quotation to structured-index element spans.

Reviewed claims are anchored to whole-page text (pdf_page + character offsets). The
structured index uses prepared elements whose cleaned text (`plain`) differs in spacing.
This module locates each claim quote inside the index's elements WITHOUT editing the
claim: matching ignores whitespace only; every other character must be identical.

Result kinds:
  exact          quote occurs verbatim in plain(text) of one element
  normalized     quote occurs in one element only once whitespace is ignored
  multi_element  quote runs across consecutive elements of the same source

    python src/retrieval/claim_mapping.py --index data/extracted/paper_index_structure240.sqlite
"""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src/retrieval"))
from build_paper_index import plain

CLAIMS = ROOT / "data/reviewed/paper_claims.jsonl"
OUTPUT = ROOT / "data/reviewed/claim_element_map.json"
NOT_RETURNABLE = {"reference", "header_footer", "backmatter", "picture", "formula"}
MAX_ELEMENTS = 4


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def squeeze(text):
    """Remove whitespace, keeping a map from each kept character to its original position."""
    kept, positions = [], []
    for index, char in enumerate(text):
        if not char.isspace():
            kept.append(char)
            positions.append(index)
    return "".join(kept), positions


def load_elements(index):
    with closing(sqlite3.connect(Path(index).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = [json.loads(payload) for _, payload in db.execute("SELECT id, payload FROM elements ORDER BY rowid")]
    by_source = {}
    for element in rows:
        by_source.setdefault(element["source_id"], []).append(element)
    return by_source


def locate(claim, elements):
    quote = claim["quote"]
    page = claim.get("pdf_page") or int(claim["passage_id"].split(":p")[-1])
    target, _ = squeeze(plain(quote))
    candidates = [i for i, e in enumerate(elements) if e["text"].strip()]
    # Single element first: exact, then whitespace-insensitive.
    for i in candidates:
        text = plain(elements[i]["text"])
        start = text.find(quote)
        if start >= 0:
            return "exact", [span(elements[i], start, start + len(quote))], page
    for i in candidates:
        text = plain(elements[i]["text"])
        squeezed, positions = squeeze(text)
        start = squeezed.find(target)
        if start >= 0:
            return "normalized", [span(elements[i], positions[start], positions[start + len(target) - 1] + 1)], page
    # Consecutive elements of the same source, in reading order.
    for first in range(len(candidates)):
        window = candidates[first:first + MAX_ELEMENTS]
        joined, owners = "", []
        for i in window:
            squeezed, positions = squeeze(plain(elements[i]["text"]))
            joined += squeezed
            owners += [(i, p) for p in positions]
            start = joined.find(target)
            if start >= 0 and owners[start][0] != i:
                end = start + len(target) - 1
                spans, current = [], None
                for k in range(start, end + 1):
                    owner, position = owners[k]
                    if current and current[0] == owner:
                        current[2] = position + 1
                    else:
                        current = [owner, position, position + 1]
                        spans.append(current)
                return "multi_element", [span(elements[o], s, e) for o, s, e in spans], page
    return None, [], page


def span(element, start, end):
    return {"element_id": element["element_id"], "page": element["page"], "role": element["role"],
            "plain_start": start, "plain_end": end,
            "plain_text_sha256": hashlib.sha256(plain(element["text"]).encode()).hexdigest()}


def build(index, claims_path=CLAIMS):
    elements = load_elements(index)
    claims = [json.loads(line) for line in Path(claims_path).read_text(encoding="utf-8").splitlines()]
    mappings, unmapped = [], []
    for claim in claims:
        kind, spans, page = locate(claim, elements.get(claim["source_id"], []))
        record = {"claim_id": claim["claim_id"], "source_id": claim["source_id"], "pdf_page": page,
                  "passage_id": claim["passage_id"], "match": kind, "spans": spans}
        if kind is None:
            record["reason"] = "quote not found in the index's elements for this source"
            unmapped.append(claim["claim_id"])
        else:
            pages = {s["page"] for s in spans}
            record["page_consistent"] = page in pages
            record["returnable"] = all(s["role"] not in NOT_RETURNABLE for s in spans)
        mappings.append(record)
    return {"index": Path(index).resolve().relative_to(ROOT).as_posix(), "index_sha256": sha(index),
            "claims": Path(claims_path).resolve().relative_to(ROOT).as_posix(), "claims_sha256": sha(claims_path),
            "matching": "whitespace-insensitive; all other characters identical; claim quotes never edited",
            "counts": {kind: sum(m["match"] == kind for m in mappings)
                       for kind in ("exact", "normalized", "multi_element")},
            "unmapped": unmapped, "mappings": mappings}


def load(path=OUTPUT, index=None):
    """Load a saved mapping and refuse it if the index or claims changed since it was built."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if index is not None and sha(index) != data["index_sha256"]:
        raise ValueError("Claim mapping was built for a different index; rebuild it")
    if sha(ROOT / data["claims"]) != data["claims_sha256"]:
        raise ValueError("Reviewed claims changed since the mapping was built; rebuild it")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    result = build(args.index)
    args.output.write_bytes((json.dumps(result, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    print(json.dumps({"counts": result["counts"], "unmapped": result["unmapped"]}, indent=2))
