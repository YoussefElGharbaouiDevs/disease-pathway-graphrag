"""Validate frozen cases and source anchors without running any evaluation query."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src/retrieval"))
from build_paper_index import corpus, plain, normalized
from benchmark_chunks import QUESTIONS
from benchmark_structured_papers import LAYOUT_QUESTIONS
from suite import SUITE, file_hash


def text_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def validate_shapes(payloads):
    all_ids, families, questions = set(), {}, set()
    for split, data in payloads.items():
        if data["split"] != split or len(data["cases"]) != 20:
            raise ValueError("Expected 20 cases in each named split")
        groups_used = set()
        counts = Counter()
        for c in data["cases"]:
            if c["case_id"] in all_ids or normalized(c["question"]) in questions:
                raise ValueError("Duplicate case or question")
            if c["family_id"] in families and families[c["family_id"]] != split:
                raise ValueError("A question family crosses the split")
            all_ids.add(c["case_id"])
            families[c["family_id"]] = split
            questions.add(normalized(c["question"]))
            if c["split"] != split:
                raise ValueError("Case split disagrees with file")
            for field in ("required_answer_points", "required_qualifications", "must_not_claim",
                          "acceptable_uncertainty", "review_status", "domain", "task_type"):
                if not c.get(field):
                    raise ValueError("Missing rubric field: " + field)
            counts[c["answerability"]] += 1
            if c["answerability"] == "supported":
                if not c["support_groups"] or c["retrieval_mode"] not in ("answer_support", "designated_location"):
                    raise ValueError("Supported case lacks evidence or retrieval mode")
                for group in c["support_groups"]:
                    if not group["any_of"]:
                        raise ValueError("Empty support group")
                    for key in group["any_of"]:
                        if key not in data["evidence"]:
                            raise ValueError("Dangling evidence reference")
                        groups_used.add(key)
            elif c["answerability"] == "must_abstain_or_limit":
                if c["support_groups"] or c["retrieval_mode"] != "not_scored":
                    raise ValueError("Abstention incorrectly counted as positive retrieval")
            else:
                raise ValueError("Unknown answerability")
        if counts != {"supported": 16, "must_abstain_or_limit": 4}:
            raise ValueError("Expected 16 evidence-backed and 4 boundary cases per split")
        if groups_used != set(data["evidence"]):
            raise ValueError("Unreferenced evidence in bank")
    # Exact reused gold evidence is prohibited between the new splits.
    left = {(e["source_id"], normalized(e["quote"])) for e in payloads["development"]["evidence"].values()}
    right = {(e["source_id"], normalized(e["quote"])) for e in payloads["reserved_final"]["evidence"].values()}
    if left & right:
        raise ValueError("Identical gold evidence crosses the split")


def validate(directory=SUITE):
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    for filename, expected in manifest["files"].items():
        if file_hash(directory / filename) != expected:
            raise ValueError("Frozen file changed: " + filename)
    for filename, expected in manifest["project_inputs"].items():
        if file_hash(ROOT / filename) != expected:
            raise ValueError("Pinned project input changed: " + filename)
    payloads = {split: json.loads((directory / (split + ".json")).read_text(encoding="utf-8"))
                for split in ("development", "reserved_final")}
    validate_shapes(payloads)
    legacy = {normalized(q) for q, _ in QUESTIONS} | {normalized(q) for q, *_ in LAYOUT_QUESTIONS}
    records, missing = corpus()
    sources = {s["source_id"]: s for s, _, _, _ in records}
    elements = {e["element_id"]: e for _, _, es, _ in records for e in es}
    claims = {c["claim_id"]: c for c in map(json.loads,
        (ROOT / "data/reviewed/paper_claims.jsonl").read_text(encoding="utf-8").splitlines())}
    summary = {}
    for split, data in payloads.items():
        for c in data["cases"]:
            if normalized(c["question"]) in legacy:
                raise ValueError("Exact legacy question reused")
            fixture = c.get("input_fixture", {})
            if fixture.get("expected_unavailable_fulltext") and fixture["requested_source"] not in missing:
                raise ValueError("Unavailable-source premise no longer holds")
            if fixture.get("expected_unknown_source") and fixture["requested_source"] in sources:
                raise ValueError("Unknown-source premise no longer holds")
        for key, evidence in data["evidence"].items():
            source = sources[evidence["source_id"]]
            if (evidence["source_sha256"] != source["sha256"] or evidence["source_file"] != source["file"]
                    or text_hash(evidence["quote"]) != evidence["quote_sha256"]):
                raise ValueError("Source/quotation fingerprint mismatch: " + key)
            if evidence["kind"] == "reviewed_claim":
                c = claims[evidence["claim_id"]]
                page = c.get("pdf_page", int(c["passage_id"].split(":p")[-1]))
                if (c["quote"] != evidence["quote"] or c["source_id"] != evidence["source_id"]
                        or page != evidence["page"]):
                    raise ValueError("Reviewed claim mismatch: " + key)
            elif evidence["kind"] == "prepared_element":
                e = elements[evidence["element_id"]]
                text = plain(e["text"])
                if (e["role"] in ("reference", "header_footer", "picture", "backmatter", "formula")
                        or e["source_id"] != evidence["source_id"] or e["page"] != evidence["page"]
                        or text_hash(text) != evidence["plain_text_sha256"]
                        or not 0 <= evidence["plain_start"] < evidence["plain_end"] <= len(text)
                        or text[evidence["plain_start"]:evidence["plain_end"]] != evidence["quote"]):
                    raise ValueError("Prepared-source anchor mismatch: " + key)
            else:
                raise ValueError("Unknown evidence kind")
        summary[split] = dict(cases=len(data["cases"]),
            answerability=dict(Counter(c["answerability"] for c in data["cases"])),
            task_types=dict(Counter(c["task_type"] for c in data["cases"])),
            source_ids=sorted({e["source_id"] for e in data["evidence"].values()}),
            evidence_units=len(data["evidence"]))
    return dict(validation="passed", queries_executed=0, splits=summary)


if __name__ == "__main__":
    print(json.dumps(validate(), indent=2))
