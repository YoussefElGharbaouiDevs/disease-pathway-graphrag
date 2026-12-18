"""Local graph-plus-paper retrieval with cited, source-checked extractive answers.

No LLM/API is called. Free-text question routing is deliberately bounded.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src/graph"))
from neo4j_client import Client, PROJECT_ID
from import_links import query_links
sys.path.insert(0, str(ROOT / "src/pubmed"))
import pubmed_links

ALIASES = {
    "copd": "J44", "chronic obstructive pulmonary disease": "J44",
    "type 2 diabetes": "E11", "type ii diabetes": "E11", "chronic kidney disease": "N18",
    "chronic renal failure": "N18", "ckd": "N18", "breast cancer": "C50",
    "hypertension": "I10", "atherosclerosis": "I70", "obesity": "E66",
    "carpal tunnel syndrome": "G56", "dyspepsia": "K30", "cholelithiasis": "K80",
    "gallstones": "K80", "heart failure": "I50", "pneumonia": "J18",
    "mafld": "K76", "fatty liver disease": "K76",
}
STOP = set("a an and are as at be been by can cause causes could diagnosed disease diseases do does effects explain "
           "for from get have how i in is it later me might my of on or patient patients possible probable related "
           "the them these this to what when which why with would recorded diagnosis diagnoses other chronic".split())


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def resolve_code(question, diagnoses, explicit=None):
    known = {row["code"] for row in diagnoses}
    if explicit is not None:
        if explicit.upper() not in known:
            raise ValueError("Diagnosis code is not present in the graph")
        return explicit.upper()
    exact = {row["code"] for row in diagnoses if question.strip().casefold() == row["name"].casefold()}
    if len(exact) == 1:
        return exact.pop()
    normalized = " " + " ".join(words(question)) + " "
    matches = {value for key, value in ALIASES.items() if " " + " ".join(words(key)) + " " in normalized}
    matches.update(code.upper() for code in re.findall(r"\b[A-Za-z][0-9]{2}\b", question) if code.upper() in known)
    for row in diagnoses:
        if " " + " ".join(words(row["name"])) + " " in normalized:
            matches.add(row["code"])
    if len(matches) != 1:
        description = ", ".join(sorted(matches)) or "none"
        raise ValueError(f"Please select one diagnosis with --code (recognized matches: {description}). "
                         "The prototype does not guess an ambiguous diagnosis.")
    return matches.pop()


def lucene_query(question, name):
    tokens = list(dict.fromkeys(token for token in words(question + " " + name) if len(token) > 2 and token not in STOP))[:24]
    return " OR ".join('"' + token + '"' for token in tokens) or '"trajectory"'


def select_claims(claims, code, path_ids):
    """Do not mistake mention of a condition for an explanation of that condition."""
    target = []
    for claim in claims:
        direct = bool(set(claim["relationship_ids"]) & set(path_ids))
        # Backward-only: a claim that starts from FINAL describes what follows it, never what came before.
        # (Step 6 batch, 25 November 2026: C021 and C022 list K76 as source and target, and K76 runs
        # explained what fatty liver leads to.)
        relevant = (code in claim["explanation_target_codes"]
                    and code not in (claim.get("explanation_source_codes") or []))
        if claim["claim_type"] != "study_limitation" and (direct or relevant):
            target.append(dict(claim, relevance="direct_path_annotation" if direct else "directional_disease_context"))
    by_id = {claim["claim_id"]: claim for claim in claims}
    selected_ids = {claim["claim_id"] for claim in target}
    for claim in list(target):
        for companion in claim.get("companion_claim_ids", []):
            if companion not in selected_ids:
                target.append(dict(by_id[companion], relevance="required_conflicting_evidence"))
                selected_ids.add(companion)
    sources = {claim["source_id"] for claim in target}
    limitations = [claim for claim in claims if claim["claim_type"] == "study_limitation"
                   and ("S006" in claim["study_scope"] or sources.intersection(claim["study_scope"])
                        or code in claim["diagnosis_codes"])]
    return target, limitations


def list_diagnoses(client):
    return client.query("MATCH (d:Diagnosis {project_id:$project}) RETURN d.code AS code,d.name AS name ORDER BY name,code",
                        {"project": PROJECT_ID})


PATH_RETURN = ("WITH p, [r IN relationships(p) | r.relationship_id] AS relationship_ids "
               "WITH p, relationship_ids, size([id IN relationship_ids WHERE id IN $annotated]) AS annotated, "
               "[r IN relationships(p)|r.n_patients] AS counts ")


def graph_paths(client, code, depth, limit, annotated_ids):
    """One row per distinct diagnosis recorded directly before FINAL, each extended back as far as `depth` allows.

    Rows used to be chosen per length by the last pair's patient count, so the longer rows reused the strongest
    last pair (for gout: I25 -> M10 three times) and hid the other predecessors. Now the `limit` strongest
    direct predecessors are chosen first (annotated pairs first, then patient count), and each is extended with
    its best earlier pairs. Longer rows are still composed from separate pairs."""
    if depth not in (1, 2, 3) or not 1 <= limit <= 10:
        raise ValueError("Use depth 1-3 and limit 1-10")
    params = {"id": "S006:ICD10:" + code, "project": PROJECT_ID, "annotated": sorted(annotated_ids)}
    fields = ("RETURN [n IN nodes(p)|n.code] AS codes,[n IN nodes(p)|n.name] AS names, relationship_ids, "
              "[r IN relationships(p)|r.relative_risk_reported] AS relative_risks_reported, "
              "counts AS patient_counts, [r IN relationships(p)|r.source_row] AS source_rows, length(p) AS hops")
    valid = ("WHERE all(r IN relationships(p) WHERE r.project_id=$project) "
             "AND all(n IN nodes(p) WHERE single(m IN nodes(p) WHERE m=n)) ")
    direct = client.query("MATCH p=(earlier:Diagnosis)-[:TEMPORALLY_ASSOCIATED_WITH*1]->(d:Diagnosis {diagnosis_id:$id}) "
                          + valid + PATH_RETURN + fields +
                          " ORDER BY annotated DESC, patient_counts[-1] DESC, codes LIMIT $limit", dict(params, limit=limit))
    best = {path["codes"][0]: path for path in direct}
    for hops in range(2, depth + 1):
        longer = client.query(
            f"MATCH p=(earlier:Diagnosis)-[:TEMPORALLY_ASSOCIATED_WITH*{hops}]->(d:Diagnosis {{diagnosis_id:$id}}) "
            + valid + "AND nodes(p)[-2].code IN $predecessors " + PATH_RETURN
            + "ORDER BY annotated DESC, counts[0] DESC, [n IN nodes(p)|n.code] "
            "WITH nodes(p)[-2].code AS predecessor, collect(p)[0] AS p "
            "WITH p, [r IN relationships(p) | r.relationship_id] AS relationship_ids, "
            "[r IN relationships(p)|r.n_patients] AS counts " + fields,
            dict(params, predecessors=list(best)))
        for path in longer:
            best[path["codes"][-2]] = path
    rows = [best[path["codes"][0]] for path in direct]
    for path in rows:
        path.update(direction="backward", composed_from_pairs=path["hops"] > 1)
    return rows


def squeeze(text):
    return re.sub(r"\s+", "", text)


def label_candidates(passages, claim_map, claims, shown_claim_ids):
    """Mark retrieved passages that contain a reviewed claim, so nothing appears twice as different evidence.

    A passage overlaps a claim when every element the claim maps to is in the passage and the
    claim's quote (whitespace-insensitive) is inside the passage text.
    """
    by_id = {c["claim_id"]: c for c in claims}
    claim_pages = {(c["source_id"], c["pdf_page"]) for c in claims if c["claim_id"] in shown_claim_ids}
    labelled = []
    for passage in passages:
        elements = set(passage["element_ids"])
        overlaps = sorted(m["claim_id"] for m in claim_map["mappings"]
                          if m["claim_id"] in by_id and m["source_id"] == passage["source_id"] and m["spans"]
                          and {s["element_id"] for s in m["spans"]} <= elements
                          and squeeze(by_id[m["claim_id"]]["quote"]) in squeeze(passage["text"]))
        shown = [cid for cid in overlaps if cid in shown_claim_ids]
        labelled.append(dict(passage, overlaps_reviewed_claims=overlaps, overlapping_claims_shown_above=shown,
                             outside_claim_backed_pages=not any((passage["source_id"], page) in claim_pages
                                                                for page in passage["pages"])))
    return labelled


def load_claim_map(paper_retriever):
    from claim_mapping import load
    return load(index=paper_retriever.index)


def locked_status(search):
    """Only the complete runtime configuration earns the locked label."""
    unknown = "configuration unverified"
    try:
        final = json.loads((ROOT / "evaluation/v1_2/final_configuration.json").read_text(encoding="utf-8"))
        rc = final["retrieval_configuration"]
        if not final["locked"] or search.get("index_sha256") != rc["index_sha256"]:
            return unknown
        unknown = "index hash matches, configuration unverified"
        embedding, budget = search["embedding"], search["budget"]
        tokenizer = budget["tokenizer"]
        checks = (
            search["index_id"] == rc["index_id"],
            search["profile"] == rc["corpus"]["eligibility_profile"],
            len(set(search["sources_searched"])) == rc["corpus"]["sources"],
            search["mode"] == "hybrid",
            search["query_policy"] == rc["query_policy"],
            search["expansion"] == rc["expansion"].split()[0],
            search["fusion"] == rc["fusion"],
            embedding["name"] == rc["embedding"]["model"],
            embedding["revision"] == rc["embedding"]["revision"],
            embedding["device"] == rc["embedding"]["device"],
            embedding["pooling"].startswith("token-weighted windows"),
            all(budget[k] == rc["budget"][k] for k in ("max_passages", "max_tokens")),
            f"{tokenizer['name']}@{tokenizer['revision']}" == rc["budget"]["reference_tokenizer"],
            all(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest
                for path, digest in rc["code_sha256"].items()),
        )
        if all(checks):
            return "locked configuration"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return unknown


def retrieve(question, code=None, direction=None, depth=1, limit=3, client=None, paper_retriever=None, claim_map=None):
    if direction not in (None, "backward"):
        raise ValueError("The final-disease search only accepts backward paths.")
    if paper_retriever is None:
        raise ValueError("A shared paper retriever is required; construct paper_retriever.PaperRetriever once at startup")
    direction = "backward"
    client = client or Client()
    diagnoses = list_diagnoses(client)
    code = resolve_code(question, diagnoses, code)
    diagnosis = next(row for row in diagnoses if row["code"] == code)
    rows = client.query("MATCH (c:EvidenceClaim {project_id:$project})-[:SUPPORTED_BY]->(p:Passage)-[:FROM_SOURCE]->(s:Study) "
                        "RETURN properties(c) AS c,p.text AS source_text,p.pdf_page AS page,s.doi AS doi, "
                        "s.source_id AS source_id,p.source_sha256 AS sha,p.source_file AS file", {"project": PROJECT_ID})
    claims = []
    for row in rows:
        claim = row["c"]
        if (claim["quote"] != row["source_text"][claim["quote_start_char"]:claim["quote_end_char"]]
                or claim["pdf_page"] != row["page"] or claim["source_doi"] != row["doi"]
                or claim["source_id"] != row["source_id"] or claim["source_sha256"] != row["sha"]
                or claim["source_file"] != row["file"]):
            raise ValueError("Graph contains an unresolved or changed evidence citation")
        claims.append(claim)
    if not claims:
        raise ValueError("Import the paper evidence before asking for explanations")
    claims.sort(key=lambda claim: claim["claim_id"])
    annotated_ids = {rid for claim in claims for rid in claim["relationship_ids"]}
    paths = graph_paths(client, code, depth, limit, annotated_ids)
    path_ids = {rid for path in paths for rid in path["relationship_ids"]}
    selected, limitations = select_claims(claims, code, path_ids)
    # Text search covers every eligible indexed paper, not only pages that back the selected claims.
    search = paper_retriever.search(question, diagnosis["name"])
    claim_map = claim_map or load_claim_map(paper_retriever)
    shown = {c["claim_id"] for c in selected + limitations}
    search = dict(search, index_status=locked_status(search))
    candidates = dict({key: value for key, value in search.items() if key != "passages"},
                      passages=label_candidates(search["passages"], claim_map, claims, shown),
                      review_status="unreviewed_candidate_evidence",
                      meaning=("Search results from the indexed corpus. They are not reviewed explanations and are "
                               "not attached to any displayed connection."))
    trajectories = client.query("MATCH (t:Trajectory {project_id:$project}) "
                                "WHERE t.diagnosis_4_id=$id AND NOT $id IN [t.diagnosis_1_id,t.diagnosis_2_id,t.diagnosis_3_id] "
                                "RETURN t.trajectory_record_id AS id,t.trajectory_id AS sequence,t.source_row AS source_row "
                                "ORDER BY t.source_row LIMIT 3", {"id": "S006:ICD10:" + code, "project": PROJECT_ID}) if depth == 3 else []
    mechanisms = [c for c in selected if c["claim_type"] in ("proposed_mechanism", "contributing_factor")]
    qualified = {rid for claim in selected for rid in claim["relationship_ids"]}
    return {
        "question": question, "diagnosis": diagnosis, "direction": direction, "depth": depth,
        "answer_mode": "local_extractively_grounded_no_llm", "clinical_review_status": "not_reviewed",
        "paths": paths, "claims": selected, "related_context": [], "limitations": limitations,
        "observed_trajectories": trajectories, "candidate_evidence": candidates,
        # Step 4b: accepted, author-reviewed paper links ending at FINAL (backward-only), not clinically reviewed.
        "reviewed_links": query_links(client, code),
        # Step 5 (PubMed pipeline): automatic, code-checked literature links ending at FINAL.
        "literature_links": literature_links(client, code),
        "coverage": {"directly_annotated_relationship_ids": sorted(path_ids & qualified),
                     "unannotated_relationship_ids": sorted(path_ids - qualified),
                     "has_target_mechanism_or_factor_context": bool(mechanisms)},
        "path_selection": "One row per distinct diagnosis recorded directly before FINAL (annotated pairs first, then patient count), each extended back with its best earlier pairs up to the chosen depth.",
        "search_method": (f"Shared paper retriever ({search['mode']}, profile {search['profile']}) over "
                          f"{len(search['sources_searched'])} indexed papers; ranks are relevance, not evidence certainty."),
    }


def literature_links(client, code):
    return pubmed_links.snapshot(code, client)


DIRECTION_WORDS = {"increases_risk": "raises the risk of", "protective": "lowers the risk of",
                   "associated_with": "is associated with", "proposed_mechanism": "is proposed as a pathway to",
                   "mixed": "has mixed findings for"}


def literature_section(lit, name):
    if not lit or not lit.get("links"):
        return []
    lines = ["## Factors linked to this diagnosis in PubMed abstracts", "",
             f"Automatic extraction from {lit.get('abstracts_read', '?')} abstracts by {lit.get('model', '?')}; every relation "
             "was checked by code (the quoted sentence is in the abstract and names the factor and the disease). "
             "Not reviewed by a person. Associations reported in studies, not proven causes.", ""]
    lines += [f"Source: {lit.get('source')} · build {lit.get('build_id', 'unknown')} · "
              f"{lit.get('checked_pmids', '?')} abstracts checked. Confidence uses a paper-count and design heuristic.",
              lit.get("provenance") or "", ""]
    for l in lit["links"]:
        pmids = ", ".join(f"[{p}](https://pubmed.ncbi.nlm.nih.gov/{p}/)" for p in l["pmids"][:6])
        more = f" and {len(l['pmids']) - 6} more" if len(l["pmids"]) > 6 else ""
        tag = " (candidate-gene variants, shown apart)" if l.get("genetic_variants") else ""
        lines.append(f"- **{l['cause_name']}** {DIRECTION_WORDS.get(l['direction'], 'is linked to')} {name}{tag}: "
                     f"{l['papers']} paper(s), {l['confidence']} confidence. PubMed: {pmids}{more}.")
    return lines + [""]


def citation(claim):
    return f"[{claim['source_id']}, PDF p. {claim['pdf_page']}](https://doi.org/{claim['source_doi']})"


def candidate_section(candidates):
    lines = ["", "## Unreviewed candidate passages (search results, not explanations)", "",
             f"Retrieved by the shared paper retriever — mode **{candidates['mode']}**, profile **{candidates['profile']}**, "
             f"{len(candidates['sources_searched'])} indexed papers, index `{candidates['index_id']}` "
             f"({candidates['index_status']}). These passages have not been reviewed. They are not attached to any "
             "connection above and do not explain it.", ""]
    if not candidates["passages"]:
        lines.append("No passage was retrieved within the context budget.")
    for passage in candidates["passages"]:
        pages = ", ".join(map(str, passage["pages"]))
        link = f"[{passage['source_id']}, PDF p. {pages}]({passage['url']})" if passage["url"] else f"{passage['source_id']}, PDF p. {pages}"
        if passage["overlapping_claims_shown_above"]:
            lines.append(f"- {link} — contains reviewed statement(s) {', '.join(passage['overlapping_claims_shown_above'])} "
                         "shown above; not repeated here.")
            continue
        lines.append(f"- {link} · {passage['title']} · elements {', '.join(passage['element_ids'])} · "
                     "status: unreviewed candidate")
        lines.append("  > " + passage["text"].replace("\n", " "))
    return lines


def render_answer(packet):
    diagnosis = packet["diagnosis"]
    lines = [f"# {diagnosis['name']} ({diagnosis['code']})", "", f"Question: {packet['question']}", "",
             f"Exploration: **{packet['direction']}**, up to {packet['depth']} step(s).", "",
             "## Observed diagnosis paths", ""]
    if not packet["paths"]:
        lines.append("No matching temporal paths were found within the requested bounds.")
    for path in packet["paths"]:
        labels = " → ".join(f"{name} ({code})" for name, code in zip(path["names"], path["codes"]))
        rows = ", ".join(str(row) for row in path["source_rows"])
        risks = ", ".join(f"{float(value):.3g}" for value in path["relative_risks_reported"])
        counts = ", ".join(str(n) for n in path["patient_counts"])
        lines.append(f"- {labels}. Pair patient counts: {counts}; reported relative risks: {risks}. "
                     f"[Jensen, Supplementary Data 1, Excel row(s) {rows}](https://doi.org/10.1038/ncomms5022).")
        if path["composed_from_pairs"]:
            lines.append("  This multi-step path is assembled from pair records; it is not proof that the same patients followed the complete sequence.")
    lines += ["", "Relative risks are study comparison measures, not individual probabilities. Paths are selected to expose available evidence, not rank a patient's risk.", ""]
    groups = [
        ("Mechanisms and contributing factors discussed in papers", {"proposed_mechanism", "contributing_factor"}),
        ("Other research findings", {"association_context", "intervention_result"}),
        ("Conflicting findings", {"conflicting_evidence"}),
    ]
    for title, types in groups:
        selected = [c for c in packet["claims"] if c["claim_type"] in types]
        if selected:
            lines += ["## " + title, ""]
            for claim in selected:
                lines += [f"- **{claim['claim_type'].replace('_', ' ')}:** {claim['statement']} {citation(claim)}",
                          f"  Scope: {claim['scope_note']}"]
            lines.append("")
    lines += literature_section(packet.get("literature_links"), diagnosis["name"])
    graph = packet.get("pathway")
    if graph and graph["chains"]:
        lines += ["## Explorer connections", "", "Multiple steps combine separate findings and do not establish causation.", ""]
        for chain in graph["chains"]:
            lines.append("### " + " · ".join(graph["names"][n] for n in chain["nodes"]))
            for e in chain["edges"]:
                sources = ", ".join(f"[PMID {p}](https://pubmed.ncbi.nlm.nih.gov/{p}/)" for p in e["pmids"])
                if e["registry_row"]:
                    sources += f" Jensen, Supplementary Data 1, row {e['registry_row']}"
                lines.append(f"- {graph['names'][e['start']]} · {e['direction']} · {graph['names'][e['end']]} "
                             f"({e['source']}, {(e['build_id'] or '')[:12]}) {sources}")
            lines.append("")
    lines += ["## Limitations", ""]
    for claim in packet["limitations"]:
        lines.append(f"- {claim['statement']} {citation(claim)}")
    lines += ["", "## Evidence gaps", ""]
    candidates = packet.get("candidate_evidence")  # absent in packets saved before step 1
    if not packet["coverage"]["has_target_mechanism_or_factor_context"]:
        lines.append("The current checked evidence set contains no targeted biological mechanism or contributing-factor explanation for this diagnosis in the requested direction. This is a coverage gap, not evidence that no mechanism exists.")
    scope = (f"the {len(candidates['sources_searched'])} papers indexed in this project" if candidates
             else "only the papers indexed in this project")
    lines.append(f"Search covered {scope}, not the scientific literature in general. "
                 "Finding no supporting explanation here means no reviewed explanation was found in the indexed corpus; "
                 "it is not evidence against a relationship.")
    missing = packet["coverage"]["unannotated_relationship_ids"]
    if missing:
        lines.append(f"{len(missing)} displayed pair connection(s) have no direct checked paper annotation. General disease context does not fill those edge-specific gaps.")
    if candidates:
        lines += candidate_section(candidates)
    if packet["observed_trajectories"]:
        lines += ["", "## Separately observed complete trajectories", ""]
        for row in packet["observed_trajectories"]:
            lines.append(f"- {row['sequence'].replace('_', ' → ')}. [Jensen, Supplementary Data 2, Excel row {row['source_row']}](https://doi.org/10.1038/ncomms5022).")
    note = ("A language model rewrote the evidence above in the Explanation section; this section shows the evidence itself. "
            if packet.get("explanation", {}).get("status") == "generated" else "No language model text is used in this section. ")
    lines += ["", "Evidence assembled locally from stored paths and assistant-checked paraphrases. " + note +
              "Clinical review remains pending. Unreviewed candidate passages are search leads, not accepted explanations.", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--code")
    parser.add_argument("--direction", choices=("backward",))
    parser.add_argument("--depth", type=int, choices=(1, 2, 3), default=1)
    parser.add_argument("--limit", type=int, default=3)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--profile", required=True, choices=("local", "public"))
    parser.add_argument("--mode", choices=("hybrid", "bm25_diagnostic"), default="hybrid")
    parser.add_argument("--explain", action="store_true", help="Add a generated, cited explanation (needs an LLM key in .env).")
    args = parser.parse_args()
    try:
        from paper_retriever import PaperRetriever
        retriever = PaperRetriever(profile=args.profile, mode=args.mode)
        packet = retrieve(args.question, args.code, args.direction, args.depth, args.limit, paper_retriever=retriever)
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(2, f"Could not answer: {exc}\n")
    if args.explain:
        sys.path.insert(0, str(ROOT / "src/generation"))
        from explain import explain, render_markdown
        from llm_client import LLMClient
        packet["explanation"] = explain(packet, LLMClient())
    sys.stdout.reconfigure(encoding="utf-8")
    if args.json:
        print(json.dumps(packet, indent=2, ensure_ascii=False))
    else:
        print((render_markdown(packet["explanation"]) + "\n" if args.explain else "") + render_answer(packet))
