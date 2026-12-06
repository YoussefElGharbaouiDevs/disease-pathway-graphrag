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
from collections import Counter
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


def build_links(checked, code, mapper_names, pairs):
    """Checked output (pubmed_check) -> one link per cause, most papers first, gene variants last."""
    by_cause = {}
    for link in checked["links"]:
        entry = by_cause.setdefault(link["cause_id"], {"pmids": set(), "types": Counter(), "designs": Counter(),
                                                       "examples": [], "cause_texts": []})
        entry["pmids"].update(link["pmids"])
        entry["types"][link["relation"]] += link["papers"]
        entry["designs"].update(link["designs"])
        for example in link["examples"]:
            if len(entry["examples"]) < 4 and example["pmid"] not in {e["pmid"] for e in entry["examples"]}:
                entry["examples"].append(dict(example, relation=link["relation"]))
        entry["cause_texts"] += [t for t in link["cause_texts"] if t not in entry["cause_texts"]][:6]
    out, full_names = [], mapper_names
    mapper_names = display_names(mapper_names)
    for cause_id, e in by_cause.items():
        jensen = None
        if cause_id.startswith("DX:"):
            pair = pairs.get((cause_id[3:], code))
            jensen = ({"found": True, "patients": int(pair["n_patients"]), "relative_risk": round(float(pair["relative_risk"]), 2),
                       "source_row": pair["source_row"]} if pair else {"found": False})
        types = dict(e["types"].most_common())
        out.append({"link_id": f"PM:{code}:{cause_id}", "disease": code, "cause_id": cause_id,
                    "cause_name": mapper_names.get(cause_id, cause_id), "papers": len(e["pmids"]),
                    "cause_full_name": full_names.get(cause_id, cause_id),
                    "pmids": sorted(e["pmids"]), "types": types, "direction": direction(types),
                    "designs": dict(e["designs"].most_common()),
                    "confidence": confidence(len(e["pmids"]), e["designs"]),
                    "genetic_variants": cause_id == GENE_NODE, "jensen": jensen,
                    "examples": e["examples"], "cause_texts": e["cause_texts"][:6], "status": "automatic"})
    out.sort(key=lambda l: (l["genetic_variants"], -l["papers"], l["cause_name"]))
    return out


def pick_model(code):
    """The model whose checked output for this disease is based on the most abstracts."""
    folder = pc.DATA / "checked" / code
    best = None
    for path in sorted(folder.glob("*.json")) if folder.exists() else []:
        summary = pc.load_json(path)["summary"]
        if best is None or summary["abstracts_read"] > best[1]["abstracts_read"]:
            best = (path, summary)
    return best


def test_score(model_slug):
    path = pc.DATA / "scores" / "J44" / f"{model_slug}.json"
    if not path.exists():
        return None
    after = pc.load_json(path)["after_checks"]["strict"]
    return {"testset": "J44 (35 abstracts)", "precision": after["precision"], "recall": after["recall"], "f1": after["f1"]}


def build(code=None, model=None):
    codes = [code] if code else sorted(p.name for p in (pc.DATA / "checked").iterdir() if p.is_dir())
    mapper, pairs, written = Mapper.load(), jensen_pairs(), []
    for c in codes:
        if model:
            path = pc.DATA / "checked" / c / f"{pc.slug(model)}.json"
            if not path.exists():
                raise SystemExit(f"No checked output for {c} with {model}")
            summary = pc.load_json(path)["summary"]
        else:
            found = pick_model(c)
            if not found:
                continue
            path, summary = found
        checked = pc.load_json(path)
        entry = pc.disease(c)
        links = build_links(checked, c, mapper.names, pairs)
        doc = {"disease": c, "name": entry["name"], "built_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "model": MODEL_LABELS.get(summary["model"], summary["model"]), "model_id": summary["model"],
               "prompt_versions": summary.get("prompt_versions"),
               "read_from": summary.get("read_from"), "abstracts_read": summary["abstracts_read"],
               "relations_kept": summary["decisions"].get("kept", 0), "test_score": test_score(path.stem),
               "review_status": "automatic extraction, checked by code, not reviewed by a person",
               "links": links}
        LINKS_DIR.mkdir(parents=True, exist_ok=True)
        out = LINKS_DIR / f"{c}.json"
        out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written.append((c, len(links), summary["model"], out))
    return written


def load_links(code):
    path = LINKS_DIR / f"{code}.json"
    return pc.load_json(path) if path.exists() else None


# ---- Neo4j ----------------------------------------------------------------------------------------
LINK_QUERY = """
MATCH (l:PubMedLink {project_id:$project, disease:$code})
RETURN l.link_id AS link_id, l.cause_id AS cause_id, l.cause_name AS cause_name, l.papers AS papers,
       l.direction AS direction, l.confidence AS confidence, l.genetic_variants AS genetic_variants,
       l.details AS details
ORDER BY l.genetic_variants, l.papers DESC, l.cause_name
"""


def query_links(client, code):
    """Literature links ending at `code` (backward-only: TO is always the selected disease)."""
    rows = client.query(LINK_QUERY, {"project": PROJECT_ID, "code": code})
    for row in rows:
        row.update(json.loads(row.pop("details")))
    return rows


def statements(docs, labels):
    links, factors, papers = [], {}, []
    for doc in docs:
        for l in doc["links"]:
            details = {k: l[k] for k in ("pmids", "types", "designs", "jensen", "examples", "cause_texts")}
            details.update(model=doc["model"], test_score=doc["test_score"], review_status=doc["review_status"])
            links.append({"link_id": l["link_id"], "disease": l["disease"], "cause_id": l["cause_id"],
                          "cause_name": l["cause_name"], "papers": l["papers"], "direction": l["direction"],
                          "confidence": l["confidence"], "genetic_variants": l["genetic_variants"],
                          "status": "automatic", "model": doc["model"], "project_id": PROJECT_ID,
                          "details": json.dumps(details, ensure_ascii=False),
                          "to_id": "S006:ICD10:" + l["disease"],
                          "from_dx": "S006:ICD10:" + l["cause_id"][3:] if l["cause_id"].startswith("DX:") else None})
            if not l["cause_id"].startswith("DX:"):
                factors[l["cause_id"]] = {"id": l["cause_id"], "name": l["cause_name"],
                                          "label": labels.get(l["cause_id"], "Factor"), "project_id": PROJECT_ID}
            sentences = {e["pmid"]: e for e in l["examples"]}
            for pmid in l["pmids"]:
                e = sentences.get(pmid, {})
                papers.append({"pmid": pmid, "link_id": l["link_id"], "sentence": e.get("sentence"),
                               "relation": e.get("relation"), "project_id": PROJECT_ID})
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
                      "MERGE (p)-[s:SUPPORTS]->(l) SET s.sentence = row.sentence, s.relation = row.relation",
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
    return {d["disease"]: len(d["links"]) for d in docs}, len({p["pmid"] for p in papers})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build")
    b.add_argument("--disease")
    b.add_argument("--model", help="Default: the model whose checked output covers the most abstracts.")
    sub.add_parser("import")
    args = parser.parse_args(argv)
    if args.command == "build":
        for code, n, model, out in build(args.disease, args.model):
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
