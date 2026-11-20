"""Import page-addressable text and assistant-checked claim records as separate evidence."""

import hashlib
import json
import re
from datetime import datetime, timezone

from neo4j_client import Client, PROJECT_ID, ROOT


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_records(root=ROOT):
    directory = root / "data/reviewed"
    report = json.loads((directory / "paper_claims_manifest.json").read_text())
    if report["status"] != "quotes_and_targets_verified":
        raise ValueError("Evidence source checks have not passed")
    if any(sha(root / path) != digest for path, digest in report["inputs"].items()):
        raise ValueError("Evidence preparation inputs changed; rerun preparation")
    if sha(root / report["output"]) != report["output_sha256"]:
        raise ValueError("Prepared claim file changed")
    extraction = json.loads((root / "data/extracted/paper_extraction_manifest.json").read_text())
    if any(sha(root / source["file"]) != source["sha256"] for source in extraction["sources"]):
        raise ValueError("A source PDF changed")
    pages = [json.loads(line) for line in (root / "data/extracted/paper_passages.jsonl").read_text(encoding="utf-8").splitlines()]
    claims = [json.loads(line) for line in (root / report["output"]).read_text(encoding="utf-8").splitlines()]
    by_id = {page["passage_id"]: page for page in pages}
    for claim in claims:
        page = by_id[claim["passage_id"]]
        if (page["source_id"] != claim["source_id"] or page["source_sha256"] != claim["source_sha256"]
                or page["text"][claim["quote_start_char"]:claim["quote_end_char"]] != claim["quote"]):
            raise ValueError("Claim citation does not resolve to its exact source quotation")
    return pages, claims, report


def concept_id(name):
    return "TOPIC:" + re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def run(root=ROOT):
    pages, claims, manifest = load_records(root)
    client = Client(root)
    if client.query("MATCH (d:Diagnosis {project_id:$project}) RETURN count(d) AS n", {"project": PROJECT_ID})[0]["n"] != 681:
        raise ValueError("Import the Jensen graph first")
    if client.query("MATCH (n) WHERE n.project_id IS NULL OR n.project_id<>$project RETURN count(n) AS n",
                    {"project": PROJECT_ID})[0]["n"]:
        raise ValueError("Refusing to modify a database with unrelated nodes")
    # Removing managed records needs an explicit migration, not a partially applied upsert.
    for label, field, incoming in [("EvidenceClaim", "claim_id", {c["claim_id"] for c in claims}),
                                   ("Passage", "passage_id", {p["passage_id"] for p in pages})]:
        existing = client.query(f"MATCH (n:{label} {{project_id:$project}}) RETURN n.{field} AS id", {"project": PROJECT_ID})
        if {row["id"] for row in existing} - incoming:
            raise ValueError("Evidence update removes existing IDs; use an explicit migration before importing")
    queries = [
        "CREATE CONSTRAINT pfa_passage_id IF NOT EXISTS FOR (p:Passage) REQUIRE p.passage_id IS UNIQUE",
        "CREATE CONSTRAINT pfa_claim_id IF NOT EXISTS FOR (c:EvidenceClaim) REQUIRE c.claim_id IS UNIQUE",
        "CREATE CONSTRAINT pfa_topic_id IF NOT EXISTS FOR (t:EvidenceConcept) REQUIRE t.concept_id IS UNIQUE",
        "CREATE FULLTEXT INDEX paper_passages IF NOT EXISTS FOR (p:Passage) ON EACH [p.text,p.title]",
        "CREATE FULLTEXT INDEX paper_claims IF NOT EXISTS FOR (c:EvidenceClaim) ON EACH [c.statement,c.concept_terms,c.scope_note]",
    ]
    client.commit([{"statement": query} for query in queries])
    register = json.loads((root / "ressources/sources.json").read_text(encoding="utf-8"))["sources"]
    source_ids = {page["source_id"] for page in pages}
    sources = [{"source_id": source["source_id"], "title": source["title"], "doi": source["doi"],
                "source_file": source["file"], "paper_sha256": source["sha256"],
                "publication_url": "https://doi.org/" + source["doi"], "project_id": PROJECT_ID}
               for source in register if source["source_id"] in source_ids]
    page_records = [dict(page, project_id=PROJECT_ID) for page in pages]
    claim_records = []
    for claim in claims:
        claim_records.append(dict(claim, project_id=PROJECT_ID,
                                  concept_terms=" ".join(claim["concepts"]),
                                  concept_ids=[concept_id(name) for name in claim["concepts"]],
                                  companion_claim_ids=claim.get("companion_claim_ids", [])))
    concepts = {concept_id(name): {"concept_id": concept_id(name), "name": name,
                "category": "paper_topic", "project_id": PROJECT_ID} for claim in claims for name in claim["concepts"]}
    statements = [
        ("UNWIND $rows AS row MERGE (s:Study {source_id:row.source_id}) SET s += row", sources),
        ("UNWIND $rows AS row MERGE (p:Passage {passage_id:row.passage_id}) SET p += row "
         "WITH p MATCH (s:Study {source_id:p.source_id}) MERGE (p)-[:FROM_SOURCE]->(s)", page_records),
        ("UNWIND $rows AS row MERGE (t:EvidenceConcept {concept_id:row.concept_id}) SET t += row", list(concepts.values())),
        ("UNWIND $rows AS row MERGE (c:EvidenceClaim {claim_id:row.claim_id}) SET c += row "
         "WITH c MATCH (p:Passage {passage_id:c.passage_id}) MERGE (c)-[:SUPPORTED_BY]->(p)", claim_records),
        ("UNWIND $rows AS row MATCH (c:EvidenceClaim {claim_id:row.claim_id}) "
         "UNWIND row.diagnosis_ids AS id MATCH (d:Diagnosis {diagnosis_id:id}) MERGE (c)-[:CONTEXT_FOR_DIAGNOSIS]->(d)", claim_records),
        ("UNWIND $rows AS row MATCH (c:EvidenceClaim {claim_id:row.claim_id}) "
         "UNWIND row.concept_ids AS id MATCH (t:EvidenceConcept {concept_id:id}) MERGE (c)-[:MENTIONS_CONCEPT]->(t)", claim_records),
        ("UNWIND $rows AS row MATCH (c:EvidenceClaim {claim_id:row.claim_id}) "
         "UNWIND row.study_scope AS id MATCH (s:Study {source_id:id}) MERGE (c)-[:APPLIES_TO_STUDY]->(s)", claim_records),
        ("UNWIND $rows AS row MATCH (c:EvidenceClaim {claim_id:row.claim_id}) "
         "UNWIND row.companion_claim_ids AS id MATCH (other:EvidenceClaim {claim_id:id}) MERGE (c)-[:RELATED_EVIDENCE]->(other)", claim_records),
    ]
    # Retire only stale links owned by these managed claims; unchanged imports create no new links.
    for relation, property_name, target_field, is_list in [
        ("SUPPORTED_BY", "passage_id", "passage_id", False),
        ("CONTEXT_FOR_DIAGNOSIS", "diagnosis_ids", "diagnosis_id", True),
        ("MENTIONS_CONCEPT", "concept_ids", "concept_id", True),
        ("APPLIES_TO_STUDY", "study_scope", "source_id", True),
        ("RELATED_EVIDENCE", "companion_claim_ids", "claim_id", True),
    ]:
        condition = f"NOT t.{target_field} IN c.{property_name}" if is_list else f"t.{target_field} <> c.{property_name}"
        statements.append((f"MATCH (c:EvidenceClaim {{project_id:$project}})-[r:{relation}]->(t) "
                           f"WHERE c.claim_id IN $ids AND {condition} DELETE r", []))
    imported = client.commit([{"statement": query, "parameters": {"rows": rows}, "includeStats": True}
                              if "DELETE r" not in query else {"statement": query, "includeStats": True,
                              "parameters": {"project": PROJECT_ID, "ids": [c["claim_id"] for c in claims]}}
                              for query, rows in statements])
    stored_pages = client.query("MATCH (p:Passage {project_id:$project}) RETURN properties(p) AS p", {"project": PROJECT_ID})
    page_lookup = {item["p"]["passage_id"]: item["p"] for item in stored_pages}
    if len(page_lookup) != len(page_records):
        raise ValueError("Passage count mismatch")
    for page in page_records:
        if any(page_lookup[page["passage_id"]].get(key) != value for key, value in page.items()):
            raise ValueError("Imported passage property mismatch")
    stored_claims = client.query("MATCH (c:EvidenceClaim {project_id:$project})-[:SUPPORTED_BY]->(p:Passage) "
                                 "RETURN properties(c) AS c,p.passage_id AS passage", {"project": PROJECT_ID})
    claim_lookup = {item["c"]["claim_id"]: item for item in stored_claims}
    if len(claim_lookup) != len(claim_records) or len(stored_claims) != len(claim_records):
        raise ValueError("Claim citation count mismatch")
    for claim in claim_records:
        actual = claim_lookup[claim["claim_id"]]
        if actual["passage"] != claim["passage_id"] or any(actual["c"].get(key) != value for key, value in claim.items()):
            raise ValueError("Imported claim property/citation mismatch")
    for relationship, expected in [("CONTEXT_FOR_DIAGNOSIS", sum(len(c["diagnosis_ids"]) for c in claims)),
                                    ("MENTIONS_CONCEPT", sum(len(c["concepts"]) for c in claims)),
                                    ("APPLIES_TO_STUDY", sum(len(c["study_scope"]) for c in claims))]:
        count = client.query(f"MATCH (c:EvidenceClaim {{project_id:$project}})-[r:{relationship}]->() RETURN count(r) AS n",
                             {"project": PROJECT_ID})[0]["n"]
        if count != expected:
            raise ValueError("Evidence link count mismatch: " + relationship)
    client.query("CALL db.awaitIndexes(30)")
    report = {"imported_at_utc": datetime.now(timezone.utc).isoformat(), "status": "imported_and_verified",
              "source_count": len(sources), "passage_count": len(pages), "claim_count": len(claims),
              "concept_count": len(concepts), "clinical_review_status": "not_reviewed",
              "directly_qualified_relationship_count": manifest["directly_qualified_relationship_count"],
              "source_claim_manifest_sha256": sha(root / "data/reviewed/paper_claims_manifest.json"),
              "transaction_stats": [item["stats"] for item in imported]}
    (root / "data/reviewed/paper_evidence_import_report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Imported and verified {len(pages)} pages, {len(claims)} claims and {len(concepts)} topics from {len(sources)} papers.")
    return report


if __name__ == "__main__":
    run()
