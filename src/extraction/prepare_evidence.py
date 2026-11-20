"""Resolve curated explanations to exact page quotations and existing graph IDs."""

import csv
import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TYPES = {"proposed_mechanism", "contributing_factor", "association_context", "conflicting_evidence",
         "study_limitation", "intervention_result"}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def resolve_claim(seed, pages, nodes, pairs):
    if seed["claim_type"] not in TYPES:
        raise ValueError("Unsupported claim type")
    passage_id = f"{seed['source_id']}:p{seed['pdf_page']:03}"
    page = pages[passage_id]
    text = page["text"]
    if text.count(seed["quote_start"]) != 1:
        raise ValueError(f"{seed['claim_id']}: quotation start must occur exactly once")
    start = text.index(seed["quote_start"])
    end = text.find(seed["quote_end"], start)
    if end < 0:
        raise ValueError(f"{seed['claim_id']}: quotation end not found")
    end += len(seed["quote_end"])
    if end - start > 2500:
        raise ValueError("Supporting excerpt is unexpectedly long")
    diagnosis_ids = []
    if (set(seed["explanation_target_codes"]) | set(seed["explanation_source_codes"])) - set(seed["diagnosis_codes"]):
        raise ValueError("An explanation target must be an explicitly mapped diagnosis context")
    for code in seed["diagnosis_codes"]:
        if code not in nodes:
            raise ValueError("Unknown diagnosis context code: " + code)
        diagnosis_ids.append(nodes[code]["diagnosis_id"])
    relationship_ids = []
    for a, b in seed["target_pairs"]:
        if (a, b) not in pairs:
            raise ValueError(f"No actual directional pair for {a}->{b}; do not invent one")
        relationship_ids.append(pairs[a, b]["relationship_id"])
    return {
        **{key: value for key, value in seed.items() if key not in ("quote_start", "quote_end", "target_pairs")},
        "passage_id": passage_id, "source_file": page["source_file"], "source_sha256": page["source_sha256"],
        "source_title": page["title"], "source_doi": page["doi"],
        "quote": text[start:end], "quote_start_char": start, "quote_end_char": end,
        "diagnosis_ids": diagnosis_ids, "relationship_ids": relationship_ids,
        "review_status": "assistant_text_checked_clinical_unreviewed",
        "clinical_review_status": "not_reviewed", "reviewer": "Codex (assistant)",
    }


def prepare(root=ROOT):
    directory = root / "data/extracted"
    seed_path = root / "ressources/evidence/claims.json"
    page_path = directory / "paper_passages.jsonl"
    extraction_path = directory / "paper_extraction_manifest.json"
    extraction = json.loads(extraction_path.read_text())
    if sha(page_path) != extraction["output_sha256"]:
        raise ValueError("Paper passages changed since extraction")
    for source in extraction["sources"]:
        if sha(root / source["file"]) != source["sha256"]:
            raise ValueError("Source PDF checksum mismatch")
    pages = {page["passage_id"]: page for page in
             (json.loads(line) for line in page_path.read_text(encoding="utf-8").splitlines())}
    nodes = {row["code"]: row for row in read_csv(directory / "diagnoses.csv")}
    links = read_csv(directory / "relationships.csv")
    by_id = {node["diagnosis_id"]: node["code"] for node in nodes.values()}
    pairs = {(by_id[row["source_diagnosis_id"]], by_id[row["target_diagnosis_id"]]): row for row in links}
    seeds = json.loads(seed_path.read_text(encoding="utf-8"))["claims"]
    if len({seed["claim_id"] for seed in seeds}) != len(seeds):
        raise ValueError("Repeated claim ID")
    claims = [resolve_claim(seed, pages, nodes, pairs) for seed in seeds]
    ids = {claim["claim_id"] for claim in claims}
    for claim in claims:
        if set(claim.get("companion_claim_ids", [])) - ids:
            raise ValueError("Missing conflicting-evidence companion")
    destination = root / "data/reviewed"
    output = destination / "paper_claims.jsonl"
    output.write_text("".join(json.dumps(claim, ensure_ascii=False) + "\n" for claim in claims), encoding="utf-8")
    tracked_inputs = [seed_path, page_path, extraction_path, directory / "diagnoses.csv", directory / "relationships.csv"]
    report = {
        "prepared_at_utc": datetime.now(timezone.utc).isoformat(), "status": "quotes_and_targets_verified",
        "review_scope": "Assistant source-text checks only; no clinical approval.",
        "claim_count": len(claims), "source_count": len({claim["source_id"] for claim in claims}),
        "types": dict(Counter(claim["claim_type"] for claim in claims)),
        "directly_qualified_relationship_count": len({rid for claim in claims for rid in claim["relationship_ids"]}),
        "diagnosis_context_count": len({code for claim in claims for code in claim["diagnosis_codes"]}),
        "inputs": {path.relative_to(root).as_posix(): sha(path) for path in tracked_inputs},
        "output": output.relative_to(root).as_posix(), "output_sha256": sha(output),
    }
    (destination / "paper_claims_manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    register_path = root / "ressources/sources.json"
    register = json.loads(register_path.read_text(encoding="utf-8"))
    counts = Counter(claim["source_id"] for claim in claims)
    for source in register["sources"]:
        if source["source_id"] in counts:
            source["evidence_processing"] = {"selected_claims": counts[source["source_id"]],
                "review_status": "selected_passages_checked_by_assistant_clinical_unreviewed"}
    register_path.write_text(json.dumps(register, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("claim_count", "source_count", "types", "directly_qualified_relationship_count")}, indent=2))
    return report


if __name__ == "__main__":
    prepare()
