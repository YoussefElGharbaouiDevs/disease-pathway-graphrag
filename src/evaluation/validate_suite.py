"""Validate frozen cases and source anchors without running any evaluation query.

Two manifests are supported:

* v1   — the original frozen manifest. Its pinned project inputs are checked against the
         byte-for-byte snapshot in evaluation/v1/pinned_inputs/, so v1 stays verifiable after
         the corrected register was written. Hashes are over raw bytes (the original CRLF files).
* v1.1, v1.2 — successor manifests. Same questions, evidence and rubric; each re-pins corrected
         inputs. Hashes are over content with CRLF normalized to LF, so they hold on any checkout.
         When a later revision changes an input, the older successor keeps a byte snapshot of it in
         its own pinned_inputs/ folder and validates from there.

`--hashes-only` checks the manifests without the local PDF corpus (e.g. on a fresh clone).
"""
import argparse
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

MANIFESTS = {"v1": SUITE / "manifest.json", "v1.1": ROOT / "evaluation/v1_1/manifest.json",
             "v1.2": ROOT / "evaluation/v1_2/manifest.json"}
LATEST = "v1.2"
PINNED_SNAPSHOT = SUITE / "pinned_inputs"
REGISTER_IDENTITY = "ressources/sources.json#identity"
IDENTITY_FIELDS = ("source_id", "status", "file", "sha256", "doi", "title")
# The suite's evidence spans papers that only the local profile includes (S016, S018).
SUITE_PROFILE = "local"


def text_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def lf_hash(path):
    """Line-ending-independent content hash used by v1.1."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def register_identity_hash(path):
    """Hash only what defines the corpus, not derived processing state that changes with every build."""
    register = json.loads(Path(path).read_text(encoding="utf-8"))
    identity = [{field: source.get(field) for field in IDENTITY_FIELDS} for source in register["sources"]]
    return hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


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


def check_v1_hashes():
    """Original manifest: raw-byte hashes; project inputs read from the pinned snapshot."""
    manifest = json.loads(MANIFESTS["v1"].read_text(encoding="utf-8"))
    for filename, expected in manifest["files"].items():
        if file_hash(SUITE / filename) != expected:
            raise ValueError("Frozen file changed: " + filename)
    for filename, expected in manifest["project_inputs"].items():
        snapshot = PINNED_SNAPSHOT / filename
        if not snapshot.is_file() or file_hash(snapshot) != expected:
            raise ValueError("Pinned v1 input snapshot missing or changed: " + filename)
    return {split: SUITE / (split + ".json") for split in ("development", "reserved_final")}, \
        PINNED_SNAPSHOT / "data/reviewed/paper_claims.jsonl", []


def pinned_path(version, filename):
    """A successor's own snapshot of an input wins over the live file."""
    snapshot = MANIFESTS[version].parent / "pinned_inputs" / filename
    return snapshot if snapshot.is_file() else ROOT / filename


def check_successor_hashes(version, require_local=True):
    manifest = json.loads(MANIFESTS[version].read_text(encoding="utf-8"))
    v1 = json.loads(MANIFESTS["v1"].read_text(encoding="utf-8"))
    for filename, expected in manifest["files"].items():
        if lf_hash(ROOT / filename) != expected:
            raise ValueError("Frozen file changed: " + filename)
    # Questions, evidence and rubric must stay identical to v1 (same bytes on the original checkout).
    for filename in v1["files"]:
        if "evaluation/v1/" + filename not in manifest["files"]:
            raise ValueError("Successor omits a v1 file: " + filename)
    if file_hash(ROOT / manifest["successor_of"]["manifest"]) != manifest["successor_of"]["manifest_sha256"]:
        raise ValueError("The manifest this revision succeeds has changed")
    for filename, expected in manifest["project_inputs"]["tracked"].items():
        actual = register_identity_hash(pinned_path(version, "ressources/sources.json")) if filename == REGISTER_IDENTITY \
            else lf_hash(pinned_path(version, filename))
        if actual != expected:
            raise ValueError("Pinned project input changed: " + filename)
    missing = []
    for filename, expected in manifest["project_inputs"]["local_generated"].items():
        path = pinned_path(version, filename)
        if not path.is_file():
            missing.append(filename)
        elif lf_hash(path) != expected:
            raise ValueError("Pinned local input changed: " + filename)
    if missing and require_local:
        raise ValueError("Local generated inputs missing: " + ", ".join(missing))
    return {split: ROOT / f"evaluation/v1/{split}.json" for split in ("development", "reserved_final")}, \
        ROOT / "data/reviewed/paper_claims.jsonl", missing


def validate(version=LATEST, hashes_only=False):
    if version not in MANIFESTS:
        raise ValueError("Unknown evaluation version")
    if version == "v1":
        files, claims_path, missing = check_v1_hashes()
    else:
        files, claims_path, missing = check_successor_hashes(version, require_local=not hashes_only)
    payloads = {split: json.loads(path.read_text(encoding="utf-8")) for split, path in files.items()}
    validate_shapes(payloads)
    result = dict(version=version, queries_executed=0)
    if hashes_only:
        return dict(result, validation="hashes_and_shapes_passed", local_inputs_missing=missing,
                    note="Source anchors not checked: requires the local PDF corpus.")
    legacy = {normalized(q) for q, _ in QUESTIONS} | {normalized(q) for q, *_ in LAYOUT_QUESTIONS}
    records, unavailable = corpus(profile=SUITE_PROFILE)
    sources = {s["source_id"]: s for s, _, _, _ in records}
    elements = {e["element_id"]: e for _, _, es, _ in records for e in es}
    claims = {c["claim_id"]: c for c in map(json.loads, claims_path.read_text(encoding="utf-8").splitlines())}
    summary = {}
    for split, data in payloads.items():
        for c in data["cases"]:
            if normalized(c["question"]) in legacy:
                raise ValueError("Exact legacy question reused")
            fixture = c.get("input_fixture", {})
            if fixture.get("expected_unavailable_fulltext") and fixture["requested_source"] not in unavailable:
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
    return dict(result, validation="passed", splits=summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", choices=sorted(MANIFESTS), default=LATEST)
    parser.add_argument("--hashes-only", action="store_true")
    args = parser.parse_args()
    print(json.dumps(validate(args.version, args.hashes_only), indent=2))
