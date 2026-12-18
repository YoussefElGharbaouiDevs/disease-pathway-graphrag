"""Step 4b: import reviewed paper-derived links (docs/schema_design_step4.md) into Neo4j.

The reviewed decisions live in ressources/evidence/reviewed_links.json. Every link is checked before
anything is written: its claim must be one of the verified claims, every endpoint must exist, accepted
links need a source node, a target and wording, rejected links keep their reason, and the reserved
CAUSAL_FINDING type stays empty. Existing Diagnosis, Jensen, Study, Passage and EvidenceClaim data are
not changed (additive import). After the write, everything is read back, and the backward-only query
is checked against the same rule computed in Python.

    python src/graph/import_links.py            # needs the local Neo4j with Jensen and evidence imported
    python src/graph/import_links.py --check    # validate the file only, no database
"""
import argparse
import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
LINKS = ROOT / "ressources/evidence/reviewed_links.json"
CLAIMS = ROOT / "data/reviewed/paper_claims.jsonl"
DIAGNOSES = ROOT / "data/extracted/diagnoses.csv"
REPORT = ROOT / "data/reviewed/reviewed_links_import_report.json"
PROJECT_ID = "disease-pathway-graphrag"

NODE_LABELS = {"Exposure": "EXP", "Behaviour": "BEH", "BodyMeasure": "BODY", "Biomarker": "BIO", "Mechanism": "MECH",
               "Intervention": "INT", "Condition": "COND", "CompositeOutcome": "OUT"}
LINK_TYPES = {"ASSOCIATED_WITH": "associated with", "PROPOSED_MECHANISM": "proposed mechanism",
              "SHARED_CAUSE": "possible shared cause", "INTERVENTION_EFFECT": "trial result"}
RESERVED = {"CAUSAL_FINDING"}          # starts empty; needs a causal design and supervisor acceptance
STATUSES = {"accepted", "rejected"}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path=LINKS):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_claims(path=CLAIMS):
    return {c["claim_id"]: c for c in (json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip())}


def load_diagnosis_codes(path=DIAGNOSES):
    import csv
    with open(path, encoding="utf-8-sig", newline="") as stream:
        return {row["code"]: row["name"] for row in csv.DictReader(stream)}


def validate(data, claims, diagnoses):
    """Return a list of problems; an empty list means the file may be imported."""
    errors = []
    nodes = {}
    for node in data["nodes"]:
        if node["id"] in nodes:
            errors.append(f"duplicate node {node['id']}")
        nodes[node["id"]] = node
        prefix = NODE_LABELS.get(node["label"])
        if prefix is None:
            errors.append(f"{node['id']}: unknown label {node['label']}")
        elif not node["id"].startswith(prefix + ":"):
            errors.append(f"{node['id']}: id must start with {prefix}:")
        for code in [node.get("narrower_than"), node.get("same_concept_as")] + node.get("members", []):
            if code and code not in diagnoses:
                errors.append(f"{node['id']}: diagnosis {code} is not in the graph")
    review = data.get("review")
    if not isinstance(review, dict):
        return errors + ["Missing review record"]
    if review.get("status") != "author_reviewed":
        errors.append("Author review is required")
    if review.get("clinical_review_status") != "not_reviewed":
        errors.append("This workflow only accepts explicit clinical status not_reviewed")
    if not isinstance(review.get("reviewer"), str) or not review["reviewer"].strip():
        errors.append("Missing reviewer identity")
    try:
        date.fromisoformat(review.get("date"))
    except (ValueError, TypeError):
        errors.append("Missing or invalid review date")
    seen = set()
    for link in data["links"]:
        lid = link["link_id"]
        if lid in seen:
            errors.append(f"duplicate link {lid}")
        seen.add(lid)
        if link["type"] in RESERVED:
            errors.append(f"{lid}: {link['type']} is reserved and must stay empty")
        elif link["type"] not in LINK_TYPES:
            errors.append(f"{lid}: unknown type {link['type']}")
        if link["status"] not in STATUSES:
            errors.append(f"{lid}: unknown status {link['status']}")
        if link["claim_id"] not in claims:
            errors.append(f"{lid}: claim {link['claim_id']} is not a verified claim")
        ends = link["from"] + link.get("via", [])
        for ref in ends:
            if ref not in nodes:
                errors.append(f"{lid}: unknown node {ref}")
        for ref in link["to"]:
            if ref not in nodes and ref not in diagnoses:
                errors.append(f"{lid}: unknown target {ref}")
        if set(link["from"]) & set(link["to"]):
            errors.append(f"{lid}: a node cannot be both source and target")
        if link["status"] == "accepted":
            if not link["from"] or not link["to"] or not link.get("wording"):
                errors.append(f"{lid}: an accepted link needs a source, a target and wording")
        elif not link.get("reason"):
            errors.append(f"{lid}: a rejected link keeps its reason")
        contra = link.get("contradicted_by")
        if contra:
            if contra["claim_id"] not in claims:
                errors.append(f"{lid}: conflicting claim {contra['claim_id']} is not a verified claim")
            for ref in contra.get("confounders", []):
                if ref not in nodes:
                    errors.append(f"{lid}: unknown confounder {ref}")
        pair = link.get("shared_cause_of_pair")
        if pair and link["type"] != "SHARED_CAUSE":
            errors.append(f"{lid}: only a shared cause names a registry pair")
        if link["type"] == "SHARED_CAUSE":
            # Backward-only: the link belongs to the pair's later diagnosis; the earlier one is named, not a target.
            if not pair or not link.get("pair_earlier") or link["pair_earlier"] in link["to"]:
                errors.append(f"{lid}: a shared cause names its pair and points only at the pair's later diagnosis")
    return errors


def links_for(data, code):
    """Accepted links that end at diagnosis `code`, directly or through a composite outcome (backward-only)."""
    members = {n["id"]: set(n.get("members", [])) for n in data["nodes"] if n["label"] == "CompositeOutcome"}
    return sorted(l["link_id"] for l in data["links"] if l["status"] == "accepted"
                  and any(t == code or code in members.get(t, ()) for t in l["to"]))


# Anchored on FINAL as the last node: (source)<-[:FROM]-(link)-[:TO]->(FINAL or a composite containing FINAL).
LINK_QUERY = """
MATCH (final:Diagnosis {diagnosis_id:$id})
MATCH (l:Link {project_id:$project, status:'accepted'})-[:TO]->(t)
WHERE t = final OR (t)-[:HAS_MEMBER]->(final)
WITH DISTINCT l, final
RETURN l.link_id AS link_id, l.type AS type, l.wording AS wording, l.population AS population,
       l.scope_note AS scope_note, l.open_review_note AS open_review_note, l.review_status AS review_status,
       l.reviewer AS reviewer, l.review_date AS review_date, l.claim_id AS claim_id, l.source_id AS source_id,
       l.pdf_page AS pdf_page, l.source_doi AS source_doi,
       COLLECT { MATCH (e:Diagnosis {code:l.pair_earlier}) RETURN e.name } AS pair_earlier,
       COLLECT { MATCH (l)-[:FROM]->(f) RETURN f.name ORDER BY f.name } AS sources,
       COLLECT { MATCH (l)-[:VIA]->(m) RETURN m.name ORDER BY m.name } AS mechanisms,
       COLLECT { MATCH (l)-[:TO]->(x) RETURN x.name ORDER BY x.name } AS targets,
       COLLECT { MATCH (r:EvidenceRecord)-[:CONTRADICTS]->(l) RETURN r.wording } AS conflicts
ORDER BY l.link_id
"""


def query_links(client, code):
    return client.query(LINK_QUERY, {"id": "S006:ICD10:" + code, "project": PROJECT_ID})


def rows(data, claims):
    review = data["review"]
    nodes = [dict({k: v for k, v in n.items() if k not in ("members",)}, project_id=PROJECT_ID,
                  review_status=review["status"]) for n in data["nodes"]]
    links, records = [], []
    for l in data["links"]:
        claim = claims[l["claim_id"]]
        base = {"link_id": l["link_id"], "type": l["type"], "status": l["status"], "claim_id": l["claim_id"],
                "source_id": claim["source_id"], "pdf_page": claim["pdf_page"], "source_doi": claim["source_doi"],
                "review_status": review["status"], "reviewer": review["reviewer"], "review_date": review["date"],
                "clinical_review_status": review["clinical_review_status"], "decision": l["decision"],
                "project_id": PROJECT_ID, "proposed_by": "assistant (from verified claim)"}
        for key in ("wording", "population", "scope_note", "open_review_note", "shared_cause_of_pair", "pair_earlier",
                    "reason", "candidate", "note"):
            if key in l:
                base[key] = l[key]
        base.update({"from_ids": l["from"], "via_ids": l.get("via", []),
                     "to_node_ids": [t for t in l["to"] if ":" in t],
                     "to_diagnosis_ids": ["S006:ICD10:" + t for t in l["to"] if ":" not in t]})
        links.append(base)
        records.append({"record_id": "R-" + l["link_id"], "relation": "SUPPORTS", "link_id": l["link_id"],
                        "claim_id": l["claim_id"], "source_id": claim["source_id"], "project_id": PROJECT_ID,
                        "wording": l.get("wording") or l.get("reason"), "confounder_ids": []})
        contra = l.get("contradicted_by")
        if contra:
            c2 = claims[contra["claim_id"]]
            records.append({"record_id": contra["record_id"], "relation": "CONTRADICTS", "link_id": l["link_id"],
                            "claim_id": contra["claim_id"], "source_id": c2["source_id"], "project_id": PROJECT_ID,
                            "wording": contra["wording"], "confounder_ids": contra.get("confounders", [])})
    return nodes, links, records


def statements(data, claims):
    nodes, links, records = rows(data, claims)
    by_label = {}
    for n in nodes:
        by_label.setdefault(n["label"], []).append(n)
    out = [{"statement": f"CREATE CONSTRAINT pfa_{label.lower()}_id IF NOT EXISTS FOR (n:{label}) REQUIRE n.id IS UNIQUE"}
           for label in NODE_LABELS]
    out += [{"statement": "CREATE CONSTRAINT pfa_link_id IF NOT EXISTS FOR (l:Link) REQUIRE l.link_id IS UNIQUE"},
            {"statement": "CREATE CONSTRAINT pfa_record_id IF NOT EXISTS FOR (r:EvidenceRecord) REQUIRE r.record_id IS UNIQUE"}]
    for label, group in by_label.items():
        out.append({"statement": f"UNWIND $rows AS row MERGE (n:{label} {{id:row.id}}) SET n += row",
                    "parameters": {"rows": group}})
    members = [{"id": n["id"], "member": "S006:ICD10:" + m} for n in data["nodes"] for m in n.get("members", [])]
    narrower = [{"id": n["id"], "dx": "S006:ICD10:" + n["narrower_than"]} for n in data["nodes"] if n.get("narrower_than")]
    same = [{"id": n["id"], "dx": "S006:ICD10:" + n["same_concept_as"]} for n in data["nodes"] if n.get("same_concept_as")]
    out += [
        {"statement": "UNWIND $rows AS row MATCH (o:CompositeOutcome {id:row.id}), (d:Diagnosis {diagnosis_id:row.member}) "
                      "MERGE (o)-[:HAS_MEMBER]->(d)", "parameters": {"rows": members}},
        {"statement": "UNWIND $rows AS row MATCH (c:Condition {id:row.id}), (d:Diagnosis {diagnosis_id:row.dx}) "
                      "MERGE (c)-[:NARROWER_THAN]->(d)", "parameters": {"rows": narrower}},
        {"statement": "UNWIND $rows AS row MATCH (b {id:row.id}), (d:Diagnosis {diagnosis_id:row.dx}) "
                      "MERGE (b)-[:SAME_CONCEPT_AS]->(d)", "parameters": {"rows": same}},
        {"statement": "UNWIND $rows AS row MERGE (l:Link {link_id:row.link_id}) SET l += row", "parameters": {"rows": links}},
        # Rebuild this import's own link edges, so a corrected file never leaves a stale edge behind.
        {"statement": "MATCH (l:Link {project_id:$project})-[r:FROM|TO|VIA]->() DELETE r", "parameters": {"project": PROJECT_ID}},
        {"statement": "UNWIND $rows AS row MATCH (l:Link {link_id:row.link_id}) UNWIND row.from_ids AS id MATCH (n {id:id}) "
                      "MERGE (l)-[:FROM]->(n)", "parameters": {"rows": links}},
        {"statement": "UNWIND $rows AS row MATCH (l:Link {link_id:row.link_id}) UNWIND row.via_ids AS id MATCH (n {id:id}) "
                      "MERGE (l)-[:VIA]->(n)", "parameters": {"rows": links}},
        {"statement": "UNWIND $rows AS row MATCH (l:Link {link_id:row.link_id}) UNWIND row.to_node_ids AS id MATCH (n {id:id}) "
                      "MERGE (l)-[:TO]->(n)", "parameters": {"rows": links}},
        {"statement": "UNWIND $rows AS row MATCH (l:Link {link_id:row.link_id}) UNWIND row.to_diagnosis_ids AS id "
                      "MATCH (d:Diagnosis {diagnosis_id:id}) MERGE (l)-[:TO]->(d)", "parameters": {"rows": links}},
        {"statement": "UNWIND $rows AS row MERGE (r:EvidenceRecord {record_id:row.record_id}) SET r += row "
                      "WITH r, row MATCH (l:Link {link_id:row.link_id}) "
                      "FOREACH (_ IN CASE WHEN row.relation = 'SUPPORTS' THEN [1] ELSE [] END | MERGE (r)-[:SUPPORTS]->(l)) "
                      "FOREACH (_ IN CASE WHEN row.relation = 'CONTRADICTS' THEN [1] ELSE [] END | MERGE (r)-[:CONTRADICTS]->(l)) "
                      "WITH r, row MATCH (c:EvidenceClaim {claim_id:row.claim_id}) MERGE (r)-[:BASED_ON]->(c) "
                      "WITH r, row MATCH (s:Study {source_id:row.source_id}) MERGE (r)-[:FROM_SOURCE]->(s)",
         "parameters": {"rows": records}},
        {"statement": "UNWIND $rows AS row MATCH (r:EvidenceRecord {record_id:row.record_id}) UNWIND row.confounder_ids AS id "
                      "MATCH (n {id:id}) MERGE (r)-[:NAMES_CONFOUNDER]->(n)", "parameters": {"rows": records}},
    ]
    return out, nodes, links, records


def is_schema(statement):
    return statement["statement"].lstrip().upper().startswith(("CREATE CONSTRAINT", "CREATE INDEX", "CREATE FULLTEXT"))


def run(root=ROOT):
    sys.path.insert(0, str(root / "src/graph"))
    from neo4j_client import Client
    data, claims, diagnoses = load(root / LINKS.relative_to(ROOT)), load_claims(root / CLAIMS.relative_to(ROOT)), load_diagnosis_codes()
    errors = validate(data, claims, diagnoses)
    if errors:
        raise ValueError("Reviewed links file is not valid:\n- " + "\n- ".join(errors))
    client = Client(root)
    if client.query("MATCH (d:Diagnosis {project_id:$project}) RETURN count(d) AS n", {"project": PROJECT_ID})[0]["n"] != 681:
        raise ValueError("Import the Jensen graph first")
    stored = {r["id"] for r in client.query("MATCH (c:EvidenceClaim {project_id:$project}) RETURN c.claim_id AS id", {"project": PROJECT_ID})}
    missing = {l["claim_id"] for l in data["links"]} - stored
    if missing:
        raise ValueError(f"Import the paper evidence first; claims missing in Neo4j: {sorted(missing)}")
    existing = {r["id"] for r in client.query("MATCH (l:Link {project_id:$project}) RETURN l.link_id AS id", {"project": PROJECT_ID})}
    if existing - {l["link_id"] for l in data["links"]}:
        raise ValueError("This file removes existing links; removing a reviewed link needs an explicit migration")
    batch, nodes, links, records = statements(data, claims)
    # Neo4j refuses schema changes and writes in one transaction: constraints first, then the data.
    schema = [s for s in batch if is_schema(s)]
    writes = [s for s in batch if not is_schema(s)]
    client.commit(schema)
    results = client.commit([dict(s, includeStats=True) for s in writes])
    # Read back.
    n_nodes = client.query("MATCH (n) WHERE n.project_id=$project AND any(l IN labels(n) WHERE l IN $labels) RETURN count(n) AS n",
                           {"project": PROJECT_ID, "labels": list(NODE_LABELS)})[0]["n"]
    n_links = client.query("MATCH (l:Link {project_id:$project}) RETURN count(l) AS n", {"project": PROJECT_ID})[0]["n"]
    n_records = client.query("MATCH (r:EvidenceRecord {project_id:$project}) RETURN count(r) AS n", {"project": PROJECT_ID})[0]["n"]
    edges = client.query("MATCH (l:Link {project_id:$project})-[r]->() RETURN type(r) AS t, count(r) AS n", {"project": PROJECT_ID})
    edge_counts = {e["t"]: e["n"] for e in edges}
    expected = {"FROM": sum(len(l["from"]) for l in data["links"]), "TO": sum(len(l["to"]) for l in data["links"]),
                "VIA": sum(len(l.get("via", [])) for l in data["links"])}
    if (n_nodes, n_links, n_records) != (len(nodes), len(links), len(records)):
        raise ValueError(f"Count mismatch after import: nodes {n_nodes}/{len(nodes)}, links {n_links}/{len(links)}, records {n_records}/{len(records)}")
    if any(edge_counts.get(k, 0) != v for k, v in expected.items()):
        raise ValueError(f"Link edge count mismatch: {edge_counts} != {expected}")
    targets = sorted({t for l in data["links"] for t in l["to"] if ":" not in t} |
                     {m for n in data["nodes"] for m in n.get("members", [])})
    for code in targets + ["K76", "A41"]:
        got = sorted(r["link_id"] for r in query_links(client, code))
        if got != links_for(data, code):
            raise ValueError(f"Backward-only query for {code} returned {got}, expected {links_for(data, code)}")
    report = {"imported_at_utc": datetime.now(timezone.utc).isoformat(), "status": "imported_and_verified",
              "review_status": data["review"]["status"], "clinical_review_status": data["review"]["clinical_review_status"],
              "nodes": len(nodes), "links": len(links), "accepted_links": sum(l["status"] == "accepted" for l in data["links"]),
              "evidence_records": len(records), "link_edges": edge_counts,
              "backward_query_checked_for": targets + ["K76", "A41"],
              "source_file_sha256": sha(root / LINKS.relative_to(ROOT)),
              "transaction_stats": [r.get("stats") for r in results]}
    (root / REPORT.relative_to(ROOT)).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Imported and verified {report['accepted_links']} accepted links ({len(links)} with rejected), "
          f"{len(nodes)} nodes and {len(records)} evidence records. Clinical review: not reviewed.")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        problems = validate(load(), load_claims(), load_diagnosis_codes())
        print("valid" if not problems else "\n".join(problems))
        sys.exit(1 if problems else 0)
    run()
