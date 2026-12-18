"""Step 5 of the PubMed pipeline: turn checked relations into display links and store them in Neo4j.

For each disease, the checked output of one reading model becomes one link per cause:
- papers are counted across relation types ("increases risk" and "associated with" are hard to tell
  apart, even for a person), and the types are kept as detail, with a direction label;
- candidate-gene variants are flagged so the explorer can show them apart, below the other causes;
- a cause that is a Jensen diagnosis says whether the registry has the same pair (cause -> disease).

    python src/pubmed/pubmed_links.py build                    # data/pubmed/links/<code>.json for every checked disease
    python src/pubmed/pubmed_links.py build --disease J44 --model qwen3-8b-q4km-think
    python src/pubmed/pubmed_links.py import                   # write the built links to the local Neo4j

Graph shape (additive; Jensen, evidence and the reviewed 4b links are untouched):
    (:PubMedLink {link_id, disease, papers, direction, confidence, ...})-[:FROM]->(cause)
    (:PubMedLink)-[:TO]->(:Diagnosis)
    (:PubMedArticle {pmid})-[:SUPPORTS {sentence, relation}]->(:PubMedLink)
The cause is the Jensen Diagnosis node when it is one, else a factor node with the same label and id
as in the synonym list (an existing 4b node when the id is shared).
"""
import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pubmed_common as pc
from pubmed_check import Mapper, STRONG_DESIGNS

PROJECT_ID = "disease-pathway-graphrag"
LINKS_DIR = pc.DATA / "links"
GENE_NODE = "GEN:candidate_gene_variant"
MODEL_LABELS = {"qwen3-8b-q4km-think": "Qwen3-8B run locally", "qwen3-8b-q4km-nothink": "Qwen3-8B run locally",
                "openai/gpt-oss-120b": "gpt-oss-120b (Groq)"}
DIRECTIONS = {"increases_risk": "raises the risk of", "protective": "lowers the risk of",
              "associated_with": "is associated with", "proposed_mechanism": "is proposed as a pathway to",
              "mixed": "has mixed findings for"}


def jensen_pairs(path=pc.ROOT / "data" / "extracted" / "jensen_diagnosis_pairs.csv"):
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return {(r["diagnosis_1_code"], r["diagnosis_2_code"]): r for r in csv.DictReader(handle)}


def node_labels(root=pc.ROOT):
    """Node id -> graph label, from the reviewed 4b nodes and the synonym list."""
    labels = {}
    for path in (root / "ressources" / "evidence" / "reviewed_links.json", pc.RES / "synonyms.json"):
        for node in pc.load_json(path)["nodes"]:
            labels[node["id"]] = node["label"]
    return labels


def direction(types):
    """The dominant direction. 'mixed' only when the minority direction has at least a quarter of the
    papers that state one (17 'raises' and 1 'lowers' is still 'raises the risk')."""
    up, down = types.get("increases_risk", 0), types.get("protective", 0)
    if up and down and min(up, down) / (up + down) >= 0.25:
        return "mixed"
    if up or down:
        return "increases_risk" if up >= down else "protective"
    return max(types, key=lambda t: (types[t], t))


def confidence(papers, designs):
    if papers >= 5 and STRONG_DESIGNS & set(designs):
        return "high"
    return "medium" if papers >= 2 else "low"


def display_names(mapper_names):
    """Plain names for diagnosis causes: the first alias in the synonym list ("tuberculosis"), not the ICD title."""
    names = dict(mapper_names)
    for code, aliases in pc.load_json(pc.RES / "synonyms.json").get("diagnosis_aliases", {}).items():
        if f"DX:{code}" in names and aliases:
            names[f"DX:{code}"] = aliases[0][0].upper() + aliases[0][1:]
    return names


def examples(findings):
    """Select one example per direction first, including opposing results from one PMID."""
    selected = []
    for kind in pc.RELATIONS:
        match = next((e for e in findings if e["relation"] == kind), None)
        if match:
            selected.append(match)
    for e in findings:
        if len(selected) < 4 and e["pmid"] not in {s["pmid"] for s in selected}:
            selected.append(e)
    return [{k: e[k] for k in ("sentence", "pmid", "relation", "cause")} for e in selected]


def build_links(checked, code, mapper_names, pairs):
    by_cause = defaultdict(list)
    for group in checked["links"]:
        if not group.get("findings") or set(group["pmids"]) != {e["pmid"] for e in group["findings"]}:
            raise ValueError("Missing full findings. Migrate legacy files or recheck the source abstracts.")
        by_cause[group["cause_id"]].extend(group["findings"])
    out, full_names = [], mapper_names
    mapper_names = display_names(mapper_names)
    for cause_id, findings in by_cause.items():
        by_pmid = defaultdict(list)
        for e in findings:
            by_pmid[e["pmid"]].append(e)
        types, designs, votes = Counter(), Counter(), Counter()
        for group in by_pmid.values():
            kinds = {e["relation"] for e in group}
            types.update(sorted(kinds))
            reported = {e["study_design"] for e in group}
            designs[next(iter(reported)) if len(reported) == 1 else "conflicting_reports"] += 1
            # A study reporting opposing directions has one mixed vote.
            votes[direction(dict.fromkeys(kinds, 1))] += 1
        label = "mixed" if votes["mixed"] else direction(votes)
        jensen = None
        if cause_id.startswith("DX:"):
            pair = pairs.get((cause_id[3:], code))
            jensen = ({"found": True, "patients": int(pair["n_patients"]), "relative_risk": round(float(pair["relative_risk"]), 2),
                       "source_row": pair["source_row"]} if pair else {"found": False})
        out.append({"link_id": f"PM:{code}:{cause_id}", "disease": code, "cause_id": cause_id,
                    "cause_name": mapper_names.get(cause_id, cause_id), "papers": len(by_pmid),
                    "cause_full_name": full_names.get(cause_id, cause_id),
                    "pmids": sorted(by_pmid), "types": dict(types.most_common()), "direction": label,
                    "designs": dict(designs.most_common()), "paper_votes": dict(votes),
                    "confidence": confidence(len(by_pmid), designs),
                    "genetic_variants": cause_id == GENE_NODE, "jensen": jensen,
                    "findings": findings, "examples": examples(findings),
                    "cause_texts": list(dict.fromkeys(e["cause"] for e in findings)), "status": "automatic"})
    out.sort(key=lambda l: (l["genetic_variants"], -l["papers"], l["cause_name"], l["link_id"]))
    return out


def pick_model(code, allow_partial=False):
    """Prefer the largest eligible set of unique, source-matched PMIDs."""
    folder = pc.DATA / "checked" / code
    best = None
    for path in sorted(folder.glob("*.json")) if folder.exists() else []:
        summary = pc.load_json(path)["summary"]
        if not summary.get("checked_pmids") or (summary.get("partial") and not allow_partial):
            continue
        if best is None or summary["checked_pmids"] > best[1]["checked_pmids"]:
            best = (path, summary)
    return best


def test_score(model_slug):
    path = pc.DATA / "scores" / "J44" / f"{model_slug}.json"
    if not path.exists():
        return None
    score = pc.load_json(path)
    if pc.slug(score["model"]) != model_slug or score["disease"] != "J44":
        return None
    after = score["after_checks"]["strict"]
    labels = pc.read_jsonl(pc.RES / "testset" / f"{score['disease']}_labels.jsonl")
    if len(labels) != score["abstracts"] or any(not l.get("labelled_by") for l in labels):
        return None
    return {"disease": score["disease"], "abstracts": score["abstracts"], "model": score["model"],
            "stage": "historical strict score after checks", "labels": sorted({l["labelled_by"] for l in labels}),
            "precision": after["precision"], "recall": after["recall"], "f1": after["f1"]}


def build_id(doc):
    return pc.digest({k: v for k, v in doc.items() if k not in ("built_at_utc", "build_id", "source")})


def build(code=None, model=None, allow_partial=False):
    codes = [code] if code else sorted(p.name for p in (pc.DATA / "checked").iterdir() if p.is_dir())
    mapper, pairs, written = Mapper.load(), jensen_pairs(), []
    pending = []
    for c in codes:
        if model:
            path = pc.DATA / "checked" / c / f"{pc.slug(model)}.json"
            if not path.exists():
                raise SystemExit(f"No checked output for {c} with {model}")
            summary = pc.load_json(path)["summary"]
        else:
            found = pick_model(c, allow_partial)
            if not found:
                raise SystemExit(f"No eligible checked build for {c}. Inspect coverage before using --allow-partial.")
            path, summary = found
        if not summary.get("checked_pmids") or (summary.get("partial") and not allow_partial):
            raise SystemExit(f"Refusing incomplete build for {c}")
        checked = pc.load_json(path)
        entry = pc.disease(c)
        links = build_links(checked, c, mapper.names, pairs)
        doc = {"disease": c, "name": entry["name"], "built_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "model": MODEL_LABELS.get(summary["model"], summary["model"]), "model_id": summary["model"],
               "prompt_versions": summary.get("prompt_versions"),
               "read_from": summary.get("read_from"), "abstracts_read": summary["abstracts_read"],
               "checked_pmids": summary["checked_pmids"], "partial": summary["partial"],
               "provenance": summary.get("provenance"), "relations_kept": summary["decisions"].get("kept", 0), "test_score": test_score(path.stem) if c == "J44" else None,
               "review_status": "automatic extraction, checked by code, not reviewed by a person",
               "links": links}
        LINKS_DIR.mkdir(parents=True, exist_ok=True)
        out = LINKS_DIR / f"{c}.json"
        doc["build_id"] = build_id(doc)
        validate_evidence(doc)
        pending.append((out, doc))
        written.append((c, len(links), summary["model"], out))
    for out, doc in pending:
        pc.write_json(out, doc)
    return written


def load_links(code):
    path = LINKS_DIR / f"{code}.json"
    if not path.exists():
        return None
    doc = pc.load_json(path)
    if doc["disease"] != code or doc.get("build_id") != build_id(doc):
        raise ValueError(f"Stale or incomplete PubMed file for {code}. Rebuild before use.")
    return doc


LINK_QUERY = """
MATCH (l:PubMedLink {project_id:$project, disease:$code})
RETURN l.details AS details, l.build_meta AS build_meta
ORDER BY l.genetic_variants, l.papers DESC, l.cause_name, l.link_id
"""


def graph_snapshot(client, code):
    rows = client.query(LINK_QUERY, {"project": PROJECT_ID, "code": code})
    if not rows:
        return None
    metas = {r.get("build_meta") for r in rows}
    if len(metas) != 1 or None in metas:
        raise ValueError("Unversioned or mixed PubMed graph. Reimport the built links.")
    doc = json.loads(metas.pop())
    doc["links"] = sorted((json.loads(row["details"]) for row in rows),
                          key=lambda l: (l["genetic_variants"], -l["papers"], l["cause_name"], l["link_id"]))
    if doc["disease"] != code or doc.get("build_id") != build_id(doc):
        raise ValueError("Graph build verification failed")
    return doc


def query_links(client, code):
    return (graph_snapshot(client, code) or {"links": []})["links"]


def snapshot(code, client=None):
    """Never combine file metadata with graph rows. Fresh files win version conflicts."""
    built = load_links(code)
    reason = "local file"
    if client is not None:
        try:
            graph = graph_snapshot(client, code)
        except (RuntimeError, OSError, ValueError, KeyError) as exc:
            if built is None:
                raise RuntimeError("No verified PubMed snapshot available") from exc
            reason = "local file (graph query or verification failed)"
        else:
            if graph and (not built or built["build_id"] == graph["build_id"]):
                return dict(graph, source="neo4j")
            reason = "local file (graph version differs)" if graph else "local file (no graph links)"
    return dict(built, source=reason) if built else {"links": [], "source": None}


def validate_evidence(doc):
    if not doc["links"]:
        raise ValueError("Refusing to replace graph data with an empty build")
    if doc.get("build_id") != build_id(doc):
        raise ValueError("Invalid PubMed build fingerprint")
    for link in doc["links"]:
        rows = link.get("findings", [])
        ids = {e["pmid"] for e in rows}
        if (not ids or sorted(ids) != link["pmids"] or len(ids) != link["papers"]
                or link["disease"] != doc["disease"] or sum(link["designs"].values()) != len(ids)):
            raise ValueError(f"Incomplete evidence: {link['link_id']}")
        for e in rows:
            payload = {k: v for k, v in e.items() if k != "finding_id"}
            if (not e["sentence"].strip() or e["relation"] not in pc.RELATIONS
                    or e["finding_id"] != pc.digest([doc["disease"], link["cause_id"], payload])):
                raise ValueError(f"Invalid finding: {link['link_id']}")


def statements(docs, labels):
    links, factors, papers = [], {}, []
    for doc in docs:
        validate_evidence(doc)
        meta = json.dumps({k: v for k, v in doc.items() if k != "links"}, ensure_ascii=False)
        for l in doc["links"]:
            links.append({"link_id": l["link_id"], "disease": l["disease"], "cause_id": l["cause_id"],
                          "cause_name": l["cause_name"], "papers": l["papers"], "direction": l["direction"],
                          "confidence": l["confidence"], "genetic_variants": l["genetic_variants"],
                          "status": "automatic", "model": doc["model"], "project_id": PROJECT_ID,
                          "details": json.dumps(l, ensure_ascii=False), "build_meta": meta,
                          "to_id": "S006:ICD10:" + l["disease"],
                          "from_dx": "S006:ICD10:" + l["cause_id"][3:] if l["cause_id"].startswith("DX:") else None})
            if not l["cause_id"].startswith("DX:"):
                factors[l["cause_id"]] = {"id": l["cause_id"], "name": l["cause_name"],
                                          "label": labels.get(l["cause_id"], "Factor"), "project_id": PROJECT_ID}
            for e in l["findings"]:
                papers.append(dict(e, link_id=l["link_id"], project_id=PROJECT_ID))
    by_label = {}
    for f in factors.values():
        by_label.setdefault(f["label"], []).append(f)
    out = [{"statement": "CREATE CONSTRAINT pfa_pubmed_link IF NOT EXISTS FOR (l:PubMedLink) REQUIRE l.link_id IS UNIQUE"},
           {"statement": "CREATE CONSTRAINT pfa_pubmed_article IF NOT EXISTS FOR (p:PubMedArticle) REQUIRE p.pmid IS UNIQUE"}]
    out += [{"statement": f"CREATE CONSTRAINT pfa_{label.lower()}_id IF NOT EXISTS FOR (n:{label}) REQUIRE n.id IS UNIQUE"}
            for label in by_label]
    codes = sorted({d["disease"] for d in docs})
    out += [
        # Rebuild these diseases' literature links, so a new build never leaves stale ones behind.
        {"statement": "MATCH (l:PubMedLink {project_id:$project}) WHERE l.disease IN $codes DETACH DELETE l",
         "parameters": {"project": PROJECT_ID, "codes": codes}},
    ]
    for label, group in by_label.items():
        # An existing 4b node keeps its own properties; a new factor gets its name.
        out.append({"statement": f"UNWIND $rows AS row MERGE (n:{label} {{id:row.id}}) "
                                 "ON CREATE SET n.name = row.name, n.project_id = row.project_id, n.source = 'pubmed_synonyms'",
                    "parameters": {"rows": group}})
    out += [
        {"statement": "UNWIND $rows AS row CREATE (l:PubMedLink) SET l = row "
                      "WITH l, row MATCH (d:Diagnosis {diagnosis_id:row.to_id}) MERGE (l)-[:TO]->(d)",
         "parameters": {"rows": links}},
        {"statement": "UNWIND $rows AS row MATCH (l:PubMedLink {link_id:row.link_id}) "
                      "OPTIONAL MATCH (d:Diagnosis {diagnosis_id:row.from_dx}) "
                      "OPTIONAL MATCH (f {id:row.cause_id}) WHERE row.from_dx IS NULL AND f.project_id = $project "
                      "WITH l, coalesce(d, f) AS cause WHERE cause IS NOT NULL MERGE (l)-[:FROM]->(cause)",
         "parameters": {"rows": links, "project": PROJECT_ID}},
        {"statement": "UNWIND $rows AS row MERGE (p:PubMedArticle {pmid:row.pmid}) "
                      "SET p.project_id = row.project_id, p.url = 'https://pubmed.ncbi.nlm.nih.gov/' + row.pmid + '/' "
                      "WITH p, row MATCH (l:PubMedLink {link_id:row.link_id}) "
                      "MERGE (p)-[s:SUPPORTS {finding_id:row.finding_id}]->(l) SET s = row",
         "parameters": {"rows": papers}},
    ]
    return out, links, papers


def import_links(root=pc.ROOT):
    sys.path.insert(0, str(root / "src" / "graph"))
    from neo4j_client import Client
    docs = [pc.load_json(p) for p in sorted(LINKS_DIR.glob("*.json"))]
    if not docs:
        raise SystemExit("Nothing to import: run 'pubmed_links.py build' first")
    client = Client(root)
    have = {r["code"] for r in client.query("MATCH (d:Diagnosis {project_id:$p}) RETURN d.code AS code", {"p": PROJECT_ID})}
    missing = sorted({d["disease"] for d in docs} - have)
    missing += sorted({l["cause_id"][3:] for d in docs for l in d["links"] if l["cause_id"].startswith("DX:")} - have)
    if missing:
        raise SystemExit(f"Import the Jensen graph first; diagnoses missing: {missing}")
    batch, links, papers = statements(docs, node_labels(root))
    schema = [s for s in batch if s["statement"].startswith("CREATE CONSTRAINT")]
    client.commit(schema)                                  # Neo4j: schema and writes in separate transactions
    client.commit([s for s in batch if not s["statement"].startswith("CREATE CONSTRAINT")])
    # Read back: every link must end at its disease and start at its cause.
    for doc in docs:
        got = query_links(client, doc["disease"])
        if len(got) != len(doc["links"]):
            raise SystemExit(f"{doc['disease']}: {len(got)} links in Neo4j, {len(doc['links'])} built")
    unattached = client.query("MATCH (l:PubMedLink {project_id:$p}) WHERE NOT (l)-[:FROM]->() OR NOT (l)-[:TO]->() "
                              "RETURN l.link_id AS id", {"p": PROJECT_ID})
    if unattached:
        raise SystemExit(f"Links without a cause or a disease: {[r['id'] for r in unattached][:10]}")
    supports = client.query(
        "MATCH (p:PubMedArticle)-[s:SUPPORTS]->(l:PubMedLink {project_id:$project}) "
        "WHERE l.disease IN $codes RETURN p.pmid AS pmid, l.link_id AS link_id, s.finding_id AS finding_id, "
        "s.sentence AS sentence, s.relation AS relation",
        {"project": PROJECT_ID, "codes": [d["disease"] for d in docs]})
    def signatures(rows):
        return Counter(tuple(r[k] for k in ("pmid", "link_id", "finding_id", "sentence", "relation")) for r in rows)
    if signatures(supports) != signatures(papers):
        raise SystemExit("PubMed support read-back differs from the accepted findings")
    return {d["disease"]: len(d["links"]) for d in docs}, len({p["pmid"] for p in papers})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build")
    b.add_argument("--disease")
    b.add_argument("--model", help="Default: the model whose checked output covers the most abstracts.")
    b.add_argument("--allow-partial", action="store_true")
    sub.add_parser("import")
    args = parser.parse_args(argv)
    if args.command == "build":
        for code, n, model, out in build(args.disease, args.model, args.allow_partial):
            print(f"{code}: {n} links from {model} -> {out.relative_to(pc.ROOT)}")
    else:
        try:
            counts, n_papers = import_links()
        except OSError:                                   # URLError included: nothing listens on the Neo4j port
            raise SystemExit("Neo4j is not reachable. Start the local database (Neo4j Desktop or neo4j console), "
                             "then run this again.")
        print(f"Imported and verified: {counts}; {n_papers} PubMed articles. Status: automatic, not reviewed by a person.")


if __name__ == "__main__":
    main()
