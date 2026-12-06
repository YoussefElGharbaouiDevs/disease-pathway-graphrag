"""Run the read-only disease explorer on localhost with python app/explorer.py."""
import argparse
import json
import sys
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src/retrieval"))
sys.path.insert(0, str(HERE.parent / "src/generation"))
from explain import explain, render_html as explanation_html, render_markdown as explanation_markdown
from answer import ALIASES, Client, list_diagnoses, load_claim_map, render_answer, resolve_code, retrieve
from paper_retriever import MODES, PaperRetriever
sys.path.insert(0, str(HERE.parent / "src/symptoms"))
from chat import Chat, SHORT_NAMES
import pubmed_links

JENSEN = "https://doi.org/10.1038/ncomms5022"


def h(value):
    return escape(str(value), quote=True)


def paper(c):
    return (f'<article><small>{h(c["claim_type"].replace("_", " "))}</small><p>{h(c["statement"])}</p>'
            f'<details><summary>Read source passage · PDF p. {c["pdf_page"]}</summary>'
            f'<blockquote>{h(c["quote"])}</blockquote><p>{h(c["scope_note"])}</p>'
            f'<a href="https://doi.org/{h(c["source_doi"])}">{h(c["source_title"])} ↗</a></details></article>')


def path_view(packet):
    rows, panels = [], {}
    claims = packet["claims"]
    for path in packet["paths"]:
        nodes = []
        for i, (code, name) in enumerate(zip(path["codes"], path["names"])):
            final = i == path["hops"]
            nodes.append(f'<span class="node{" final" if final else ""}"><b>{h(code)}</b>{h(name)}</span>')
            if final:
                continue
            rid = path["relationship_ids"][i]
            key = "link-" + rid.replace(":", "-")
            pair = f'{code} → {path["codes"][i+1]}'
            nodes.append(f'<a class="arrow" href="#{h(key)}" aria-label="Inspect {h(pair)}" title="Inspect {h(pair)}">→</a>')
            if key in panels:
                continue
            annotations = [c for c in claims if rid in c["relationship_ids"]]
            companion_ids = {cid for c in annotations for cid in c.get("companion_claim_ids", [])}
            evidence = "".join(paper(c) for c in claims if c in annotations or c["claim_id"] in companion_ids)
            panels[key] = (f'<section class="edge" id="{h(key)}"><h3>{h(pair)}</h3>'
                           f'<p>{h(name)} preceded {h(path["names"][i+1])} in the Jensen study.</p>'
                           f'<dl><dt>Patients in pair</dt><dd>{int(path["patient_counts"][i]):,}</dd>'
                           f'<dt>Reported relative risk</dt><dd>{float(path["relative_risks_reported"][i]):.3g}</dd></dl>'
                           f'<a href="{JENSEN}">Jensen · Supplementary Data 1 · row {h(path["source_rows"][i])} ↗</a>'
                           + (evidence or '<p class="muted">No checked paper explanation for this pair yet.</p>') + '</section>')
        rows.append('<div class="path" tabindex="0">' + ''.join(nodes) + '</div>')
    if not rows:
        return '<section class="card"><h2>Incoming paths</h2><p>No earlier diagnosis was found within this depth.</p></section>'
    return ('<div class="columns"><section class="card"><h2>Incoming paths</h2>'
            '<p class="muted">Read from left to right. Select an arrow to inspect its evidence.</p>'
            + ''.join(rows) + '<p class="foot">Longer paths combine observed pairs. Each count belongs to a single pair.</p></section>'
            '<aside class="card"><h2>Link evidence</h2>' + ''.join(panels.values()) + '</aside></div>')


LINK_LABELS = {"ASSOCIATED_WITH": "Associated with", "PROPOSED_MECHANISM": "Proposed mechanism (hypothesis)",
               "SHARED_CAUSE": "Possible shared cause", "INTERVENTION_EFFECT": "Trial result"}
RELATION = {"ASSOCIATED_WITH": "is associated with", "PROPOSED_MECHANISM": "is proposed as a possible pathway to",
            "SHARED_CAUSE": "is a possible shared cause of", "INTERVENTION_EFFECT": "was tested in trials for"}


def link_sentence(l):
    targets = ", ".join(l["targets"])
    if l["type"] == "SHARED_CAUSE" and l.get("pair_earlier"):
        targets = f'{l["pair_earlier"][0]} and {targets}'
    return (f'<b>{h(" + ".join(l["sources"]))}</b> <span class="relation">{h(RELATION.get(l["type"], "is linked to"))}</span> '
            f'{h(targets)}')


def links_view(links):
    """Step 4b: accepted paper links ending at this diagnosis. Reviewed by the author, not clinically."""
    if not links:
        return ''
    items = []
    for l in links:
        via = (f'<p class="muted">Through: {h(", ".join(l["mechanisms"]))}</p>' if l.get("mechanisms") else '')
        who = (f'<p class="muted">Population: {h(l["population"])}</p>' if l.get("population") else '')
        scope = (f'<p class="muted">{h(l["scope_note"])}</p>' if l.get("scope_note") else '')
        conflicts = ''.join(f'<p class="conflict"><b>Conflicting evidence:</b> {h(c)}</p>' for c in l.get("conflicts", []))
        note = (f'<p class="muted">Open review note: {h(l["open_review_note"])}</p>' if l.get("open_review_note") else '')
        items.append(f'<article><small>{h(LINK_LABELS.get(l["type"], l["type"]))} · {h(l["link_id"])}</small>'
                     f'<p>{link_sentence(l)}</p>'
                     f'<p>{h(l["wording"])}</p>{via}{who}{scope}{conflicts}{note}'
                     f'<p class="muted">{h(l["source_id"])} · PDF p. {h(l["pdf_page"])} · claim {h(l["claim_id"])} · '
                     f'<a href="https://doi.org/{h(l["source_doi"])}">source ↗</a></p></article>')
    return ('<section class="card links"><h2>Links from the papers</h2>'
            '<p class="muted">Factors and mechanisms that the papers connect to this diagnosis. Reviewed by the project '
            'author, <b>not clinically reviewed</b>. These are associations and hypotheses, not causes.</p>'
            + ''.join(items) + '</section>')


LIT_DIRECTION = {"increases_risk": "raises the risk of", "protective": "lowers the risk of",
                 "associated_with": "is associated with", "proposed_mechanism": "is proposed as a pathway to",
                 "mixed": "has mixed findings for"}
LIT_TYPES = {"increases_risk": "raises risk", "protective": "lowers risk", "associated_with": "associated",
             "proposed_mechanism": "proposed mechanism"}


def pubmed(pmid):
    return f'<a href="https://pubmed.ncbi.nlm.nih.gov/{h(pmid)}/">PMID {h(pmid)} ↗</a>'


def literature_item(l, name):
    j = l.get("jensen")
    registry = ('' if j is None else
                f' · <span class="agree">also a registry pair: {j["patients"]:,} patients, RR {j["relative_risk"]}</span>'
                if j.get("found") else ' · not among the registry pairs')
    types = ", ".join(f'{LIT_TYPES.get(t, t)} {n}' for t, n in l["types"].items())
    designs = ", ".join(f'{d.replace("_", " ")} {n}' for d, n in l["designs"].items())
    examples = sorted(l["examples"], key=lambda e: len(e["sentence"]))         # short quotes first
    quotes = ''.join(f'<blockquote>{h(e["sentence"])}<br><small>{h(LIT_TYPES.get(e.get("relation"), ""))}</small> '
                     f'{pubmed(e["pmid"])}</blockquote>' for e in examples)
    others = ", ".join(pubmed(p) for p in l["pmids"] if p not in {e["pmid"] for e in l["examples"]})
    return (f'<article class="lit {h(l["confidence"])}"><p><b>{h(l["cause_name"])}</b> '
            f'<span class="relation">{h(LIT_DIRECTION.get(l["direction"], "is linked to"))}</span> {h(name)}</p>'
            f'<p class="muted"><span class="count">{l["papers"]} paper{"s" if l["papers"] != 1 else ""}</span> · '
            f'{h(l["confidence"])} confidence{registry}</p>'
            f'<details><summary>Evidence</summary><p class="muted">Findings: {h(types)} · Designs: {h(designs)}</p>'
            f'<p class="muted">Written in the papers as: {h("; ".join(l["cause_texts"]))}</p>{quotes}'
            + (f'<p class="muted">Other papers: {others}</p>' if others else '') + '</details></article>')


def literature_view(lit, name):
    """Step 5 (PubMed pipeline): automatic, code-checked links from PubMed abstracts that end at FINAL."""
    if not lit or not lit.get("links"):
        return ''
    name = lit.get("name") or name                    # the plain name (COPD), not the ICD title
    main = [l for l in lit["links"] if not l.get("genetic_variants")]
    genes = [l for l in lit["links"] if l.get("genetic_variants")]
    score = lit.get("test_score")
    quality = (f' Reader precision on the hand-labelled COPD test set: {score["precision"]:.2f} '
               f'(recall {score["recall"]:.2f}).' if score else '')
    gene_block = ''.join(f'<details class="genes"><summary>Candidate-gene variants · {l["papers"]} papers</summary>'
                         '<p class="muted">Shown apart: many small single-gene studies, often not replicated. '
                         'Different genes are grouped here, so the count is not the strength of one finding.</p>'
                         + literature_item(l, name) + '</details>' for l in genes)
    source = ('' if lit.get("source") == "neo4j" else
              f'<p class="badge">Read from {h(lit.get("source"))}</p>')
    return (f'<section class="card literature"><h2>What the literature links to {h(name)}</h2>{source}'
            f'<p class="muted">Automatic extraction from <b>{h(lit.get("abstracts_read", "?"))} PubMed abstracts</b> by '
            f'{h(lit.get("model", "?"))}. Every relation was checked by code: the quoted sentence is in the abstract and '
            f'names both the factor and the disease. <b>Not reviewed by a person.</b>{h(quality)} Paper counts are '
            'distinct articles; these are associations reported in studies, not proven causes.</p>'
            + ''.join(literature_item(l, name) for l in main) + gene_block + '</section>')


def candidate_view(candidates):
    """Raw search results, folded away: for reviewers and the demo, not an explanation for users.

    Passages from the same paper are merged under one entry, and the warning is given once."""
    papers, shown_above = {}, set()
    for c in candidates["passages"]:
        if c["overlapping_claims_shown_above"]:
            shown_above.update(c["overlapping_claims_shown_above"])
            continue
        entry = papers.setdefault(c["source_id"], {"title": c["title"], "url": c["url"], "pages": [], "passages": []})
        entry["pages"] += [p for p in c["pages"] if p not in entry["pages"]]
        entry["passages"].append(c)
    items = []
    for source_id, e in papers.items():
        cite = f'<a href="{h(e["url"])}">{h(e["title"])} ↗</a>' if e["url"] else h(e["title"])
        texts = ''.join(f'<details><summary>Passage · PDF p. {h(", ".join(map(str, c["pages"])))}</summary>'
                        f'<blockquote>{h(c["text"])}</blockquote>'
                        f'<p class="muted">Elements: {h(", ".join(c["element_ids"]))}</p></details>' for c in e["passages"])
        items.append(f'<article class="candidate"><p><b>{h(source_id)}</b> · PDF p. {h(", ".join(map(str, sorted(e["pages"]))))} · '
                     f'{cite}</p>{texts}</article>')
    note = (f'<p class="muted">Also retrieved: passages containing reviewed statement(s) {h(", ".join(sorted(shown_above)))}, '
            'shown above.</p>') if shown_above else ''
    body = ''.join(items) or '<p>No other passage was retrieved within the context budget.</p>'
    count = sum(len(e["passages"]) for e in papers.values())
    return (f'<details class="card candidates"><summary>Raw search results for reviewers ({count} passage'
            f'{"s" if count != 1 else ""} from {len(papers)} paper{"s" if len(papers) != 1 else ""})</summary>'
            f'<p class="badge">Unreviewed · not explanations</p>'
            f'<p class="muted">What the paper search found in {len(candidates["sources_searched"])} indexed papers '
            f'(mode: <b>{h(candidates["mode"])}</b>, profile: {h(candidates["profile"])}). Nothing here has been checked, '
            'none of it is attached to an arrow, and the explanation never uses it. These passages are the queue for new '
            'reviewed statements. Finding nothing here describes this corpus, not science in general.</p>'
            + note + body + '</details>')


def chat_view(code, depth, suggestions=()):
    """Step 5b chat panel; replies come from POST /chat (src/symptoms/chat.py), never from a model."""
    return (f'<section class="card chat" id="chat" data-code="{h(code)}" data-depth="{h(depth)}"><h2>Ask</h2>'
            '<div class="suggestions"><span class="muted">Best covered:</span>'
            + ''.join(f'<button type="button" data-value="{h(s["value"])}"{" aria-current=\"true\"" if s["code"] == code else ""}>'
                      f'{h(s["label"])} <small>{h(s["code"])}</small></button>' for s in suggestions) + '</div>'
            '<div class="log" aria-live="polite"></div><div class="choices"></div>'
            '<form><input name="q" autocomplete="off" aria-label="Message" '
            'placeholder="A diagnosis, where in the body, or a factor such as smoking"><button>Send</button>'
            '<button type="button" class="clear secondary">Clear</button></form>'
            '<p class="muted">Answers come only from this project\'s reviewed data. Not medical advice; '
            'it cannot tell you what you have.</p></section>')


def screen(packet, diagnoses, depth, llm_available=False, suggestions=()):
    code, name = packet["diagnosis"]["code"], packet["diagnosis"]["name"]
    options = ''.join(f'<option value="{h(d["code"])}">{h(d["name"])}</option>' for d in diagnoses)
    options += ''.join(f'<option value="{h(alias)}">{h(c)}</option>' for alias, c in ALIASES.items())
    depths = ''.join(f'<option value="{i}"{" selected" if i == depth else ""}>{i} step{"s" if i > 1 else ""}</option>' for i in (1, 2, 3))
    form = (f'<form action="/"><label>Final disease<input list="diseases" name="disease" value="{h(code)}" required>'
            f'<datalist id="diseases">{options}</datalist></label><label>Search depth<select name="depth">{depths}</select></label>'
            '<button>Explore paths</button></form>')
    args = urlencode({"disease": code, "depth": depth})
    if "explanation" in packet:
        explanation = explanation_html(packet["explanation"])
    elif llm_available:
        explanation = (f'<section class="card explanation"><a class="button" href="/?{args}&explain=1">'
                       'Generate a cited explanation</a><p class="muted">A language model rewrites only the evidence on this '
                       'page; every sentence must cite it and pass automatic checks.</p></section>')
    else:
        explanation = ''

    context = ''.join(paper(c) for c in packet["claims"] if c["relevance"] != "direct_path_annotation")
    limits = ''.join(paper(c) for c in packet["limitations"])
    trajectories = ''.join(f'<li>{h(t["sequence"].replace("_", " → "))} · '
                           f'<a href="{JENSEN}">Supplementary Data 2, row {h(t["source_row"])}</a></li>'
                           for t in packet["observed_trajectories"])
    trajectory_view = ('<details class="card"><summary>Complete trajectories ending here</summary><ul>'
                       + trajectories + '</ul></details>') if trajectories else ''
    return (f'<header><strong>Disease Pathway Explorer</strong><span>Research workspace</span></header><main>'
            f'{form}{chat_view(code, depth, suggestions)}<div class="heading"><div><small>Final diagnosis · {h(code)}</small><h1>{h(name)}</h1></div>'
            f'<span><a href="/?{args}">Simple view</a> · <a href="/export?{args}">Export cited answer ↓</a></span></div>{explanation}{path_view(packet)}'
            + literature_view(packet.get("literature_links"), name)
            + links_view(packet.get("reviewed_links", [])) +
            '<section class="card"><h2>Research on this diagnosis</h2>'
            + (context or '<p>No additional checked explanation for this diagnosis.</p>') + '</section>'
            + candidate_view(packet["candidate_evidence"])
            + trajectory_view + '<details class="card"><summary>Study limitations</summary>' + limits + '</details>'
            '<p class="foot">Study-level associations. Clinical review is pending.</p></main>')


# ---- Demo view: the default page. The full research view stays one click away (?details=1). -----------
import math
from functools import lru_cache

CHAINS = 8
FACTORS_PER_STEP = 2


@lru_cache(maxsize=64)
def read_links(code):
    """Literature links of a disease the pipeline has read, as {cause_id: link}; empty when not read."""
    doc = pubmed_links.load_links(code)
    return {l["cause_id"]: l for l in doc["links"] if not l.get("genetic_variants")} if doc else {}


def node_id(l):
    return "f-" + "".join(ch if ch.isalnum() else "-" for ch in l["cause_id"].lower())


def chains_for(packet, code, name):
    """Chains of nodes ending at the disease: 'this leads to that, which leads to the disease'.

    Built from (a) earlier diagnoses the papers link to the disease, (b) the registry paths stored in Neo4j,
    and (c) one step further back wherever the earlier diagnosis has itself been read (its own top factors).
    A node is (cause_id, label); an edge carries its paper count, or 0 when only the registry records it."""
    names = {f"DX:{code}": name}
    chains = []
    for path in packet["paths"]:
        nodes = [f"DX:{c}" for c in path["codes"]]
        names.update({f"DX:{c}": SHORT_NAMES.get(c, n) for c, n in zip(path["codes"], path["names"])})
        chains.append(nodes)
    for cause_id, l in read_links(code).items():
        if cause_id.startswith("DX:"):
            names[cause_id] = l["cause_name"]
            chains.append([cause_id, f"DX:{code}"])
    longer = []
    for chain in chains:
        first = chain[0]
        if len(chain) < 4 and first.startswith("DX:"):
            back = sorted(read_links(first[3:]).values(), key=lambda l: -l["papers"])[:FACTORS_PER_STEP]
            for l in back:
                if l["cause_id"] not in chain:
                    names[l["cause_id"]] = l["cause_name"]
                    longer.append([l["cause_id"]] + chain)
    def papers(a, b):
        link = read_links(b[3:]).get(a) if b.startswith("DX:") else None
        return link["papers"] if link else 0
    registry = {(a, b) for path in packet["paths"] for a, b in zip([f"DX:{c}" for c in path["codes"]],
                                                                    [f"DX:{c}" for c in path["codes"][1:]])}
    scored, seen = [], set()
    for chain in longer + chains:
        if tuple(chain) in seen:
            continue
        seen.add(tuple(chain))
        edges = [(a, b, papers(a, b), (a, b) in registry) for a, b in zip(chain, chain[1:])]
        score = sum(e[2] for e in edges) + sum(0.5 for e in edges if not e[2])
        scored.append((len([e for e in edges if e[2]]), score, chain, edges))
    scored.sort(key=lambda t: (-t[0], -t[1], len(t[2])))
    return [(c, e) for _, _, c, e in scored[:CHAINS]], names


def pathway_view(packet, code, name):
    """'This leads to that, which leads to the disease', drawn as columns from left to right."""
    chains, names = chains_for(packet, code, name)
    if not chains:
        return ''
    depth = max(len(c) for c, _ in chains)
    columns = [[] for _ in range(depth)]          # column depth-1 is the disease
    for chain, _ in chains:
        for i, node in enumerate(chain):
            col = depth - len(chain) + i
            if node not in columns[col] and not any(node in c for c in columns):
                columns[col].append(node)
    where = {}
    w, row, top_pad = 1100, 72, 40
    hgt = max(len(c) for c in columns) * row + 2 * top_pad
    xs = [120 + i * (w - 330) / max(1, depth - 1) for i in range(depth)]      # first column stays inside the frame
    for i, col in enumerate(columns):
        for j, node in enumerate(col):
            where[node] = (xs[i], top_pad + (j + 0.5) * (hgt - 2 * top_pad) / len(col))
    box_w, box_h = 230, 48
    edges = []
    drawn = set()
    for _, chain_edges in chains:
        for a, b, n, in_registry in chain_edges:
            if (a, b) in drawn:
                continue
            drawn.add((a, b))
            (x1, y1), (x2, y2) = where[a], where[b]
            x1, x2 = x1 + box_w / 2, x2 - (box_w / 2 + 6 if b != f"DX:{code}" else 82)
            mid = (x1 + x2) / 2
            style = (f'stroke="#c4622d" stroke-width="{1.5 + min(n, 20) / 4:.1f}" stroke-opacity=".6"' if n else
                     'stroke="#9aa8b8" stroke-width="1.6" stroke-dasharray="6 5"')
            # The count sits at the start of the edge: edges meet at the disease, labels there would overlap.
            label = (f'<text x="{x1 + 12:.0f}" y="{y1 - 7:.0f}" text-anchor="start" class="elabel">'
                     f'{n} paper{"s" if n != 1 else ""}</text>' if n else '')
            edges.append(f'<path d="M{x1:.0f},{y1:.0f} C{mid:.0f},{y1:.0f} {mid:.0f},{y2:.0f} {x2:.0f},{y2:.0f}" fill="none" '
                         f'{style} marker-end="url(#{"lit" if n else "reg"}-arrow)"/>{label}')
    nodes = []
    for node, (x, y) in where.items():
        label = names.get(node, node.split(":", 1)[1])
        label = label if len(label) <= 21 else label[:19] + "…"
        if node == f"DX:{code}":
            nodes.append(f'<ellipse cx="{x:.0f}" cy="{y:.0f}" rx="80" ry="40" fill="#1f5f99"/>'
                         f'<text x="{x:.0f}" y="{y + 6:.0f}" text-anchor="middle" class="disease">{h(label)}</text>')
            continue
        is_dx = node.startswith("DX:")
        read = is_dx and read_links(node[3:])
        shape = (f'<rect x="{x - box_w / 2:.0f}" y="{y - box_h / 2:.0f}" width="{box_w}" height="{box_h}" '
                 f'rx="{8 if is_dx else 20}" class="{"dx" if is_dx else "factor"}{" read" if read else ""}"/>'
                 f'<text x="{x:.0f}" y="{y + 5:.0f}" text-anchor="middle" class="nlabel">{h(label)}</text>')
        nodes.append(f'<a href="/?{urlencode({"disease": node[3:]})}"><title>Open {h(label)}</title>{shape}</a>' if read
                     else f'<g><title>{h(names.get(node, node))}</title>{shape}</g>')
    markers = ('<marker id="lit-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="11" markerHeight="11" '
               'markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#c4622d"/></marker>'
               '<marker id="reg-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="10" markerHeight="10" '
               'markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="#9aa8b8"/></marker>')
    legend = ('<div class="legend"><span><i class="up"></i>linked by papers (number of papers)</span>'
              '<span><i class="reg"></i>often diagnosed one after the other in Danish hospital records (6.2 million patients)</span>'
              '<span><i class="box"></i>a disease</span><span><i class="pill"></i>a factor</span>'
              '<span>diseases with a darker border open their own page</span></div>')
    return (f'<section class="card pathways"><h2>How it builds up</h2>'
            f'<p class="muted">Chains that lead to {h(name)}: what comes first on the left, {h(name)} on the right.</p>'
            f'<svg viewBox="0 0 {w} {hgt:.0f}" role="img" aria-label="Chains of factors and diseases leading to {h(name)}">'
            f'<defs>{markers}</defs>{"".join(edges)}{"".join(nodes)}</svg>{legend}'
            '<p class="source">Nodes and links from the Neo4j graph: PubMed literature links, and disease pairs from the Danish '
            f'national patient registry, 1996–2010 (<a href="{JENSEN}">Jensen et al., 2014 ↗</a>)</p></section>')


DEMO_FACTORS = 10
DEMO_EARLIER = 6
CHIP = {"increases_risk": ("raises risk", "up"), "protective": ("lowers risk", "down"), "mixed": ("mixed", "mixed"),
        "associated_with": ("associated", "flat"), "proposed_mechanism": ("mechanism", "flat")}


def factor_row(l, top):
    label, kind = CHIP.get(l["direction"], ("linked", "flat"))
    width = max(4, round(100 * l["papers"] / top))
    examples = sorted(l["examples"], key=lambda e: len(e["sentence"]))[:2]
    quotes = ''.join(f'<blockquote>{h(e["sentence"])} {pubmed(e["pmid"])}</blockquote>' for e in examples)
    j = l.get("jensen")
    registry = ('' if not j else f'<p class="muted">Also seen in the Danish registry: {j["patients"]:,} patients.</p>'
                if j.get("found") else '')
    return (f'<details class="factor" id="{node_id(l)}"><summary><span class="fname">{h(l["cause_name"])}</span>'
            f'<span class="bar"><i style="width:{width}%"></i></span>'
            f'<span class="papers">{l["papers"]} paper{"s" if l["papers"] != 1 else ""}</span>'
            f'<span class="chip {kind}">{h(label)}</span></summary>'
            f'<div class="why">{quotes}{registry}<p class="muted">{h(l["confidence"].capitalize())} confidence · '
            f'{len(l["pmids"])} PubMed article{"s" if len(l["pmids"]) != 1 else ""}</p></div></details>')


def demo_factors(lit, name):
    if not lit or not lit.get("links"):
        return ('<section class="card"><h2>What leads to it</h2><p class="muted">The literature has not been read for this '
                'diagnosis yet. The registry view below still applies.</p></section>')
    main = [l for l in lit["links"] if not l.get("genetic_variants")]
    genes = [l for l in lit["links"] if l.get("genetic_variants")]
    top = max([l["papers"] for l in main] or [1])
    rows = ''.join(factor_row(l, top) for l in main[:DEMO_FACTORS])
    rest = main[DEMO_FACTORS:]
    more = (f'<details class="more"><summary>{len(rest)} more factors</summary>'
            + ''.join(factor_row(l, top) for l in rest) + '</details>') if rest else ''
    gene_line = (f'<p class="muted">Plus {sum(l["papers"] for l in genes)} papers on single-gene variants, '
                 'kept apart: small studies that are often not replicated.</p>') if genes else ''
    score = lit.get("test_score")
    quality = f' · precision {score["precision"]:.2f} on a hand-labelled test set' if score else ''
    return (f'<section class="card"><h2>What leads to {h(name)}</h2>'
            '<p class="muted">Factors that research papers link to it. Longer bars mean more papers; click a factor for the evidence.</p>'
            f'<div class="factors">{rows}</div>{more}{gene_line}'
            f'<p class="source">From {h(lit.get("abstracts_read", "?"))} PubMed abstracts read by {h(lit.get("model", "a model"))} '
            f'and checked by code{h(quality)} · not reviewed by a person · associations, not proven causes</p></section>')


def demo_earlier(packet, name):
    """Earlier diagnoses, explained by papers rather than registry numbers.

    1. Diagnoses the PubMed abstracts link to this disease (literature links whose cause is a diagnosis).
    2. Registry pairs that a reviewed paper statement explains (e.g. a shared smoking exposure).
    3. Registry pairs no paper explains yet: named in one line, without numbers."""
    lit = packet.get("literature_links") or {}
    registry = {}
    for path in packet["paths"]:
        registry.setdefault(path["codes"][-2], (path["names"][-2], path["relationship_ids"][-1] if path.get("relationship_ids") else None))
    rows, explained = [], set()
    for l in [l for l in lit.get("links", []) if l["cause_id"].startswith("DX:")][:DEMO_EARLIER]:
        code = l["cause_id"][3:]
        explained.add(code)
        label, kind = CHIP.get(l["direction"], ("linked", "flat"))
        quote = min(l["examples"], key=lambda e: len(e["sentence"])) if l["examples"] else None
        tag = '<span class="tag">also in the registry</span>' if code in registry else ''
        rows.append(f'<li><div class="row"><span class="fname">{h(l["cause_name"])}</span>{tag}'
                    f'<span class="papers">{l["papers"]} paper{"s" if l["papers"] != 1 else ""}</span>'
                    f'<span class="chip {kind}">{h(label)}</span></div>'
                    + (f'<p class="quote">“{h(quote["sentence"])}” {pubmed(quote["pmid"])}</p>' if quote else '') + '</li>')
    for code, (earlier, rid) in registry.items():
        if code in explained or len(rows) >= DEMO_EARLIER + 2:      # a reviewed explanation always gets a row
            continue
        claims = [c for c in packet.get("claims", []) if rid and rid in c.get("relationship_ids", [])]
        if not claims:
            continue
        explained.add(code)
        c = claims[0]
        rows.append(f'<li><div class="row"><span class="fname">{h(earlier)}</span><span class="tag">in the registry</span>'
                    f'<span class="chip flat">explained</span></div><p class="quote">{h(c["statement"])} '
                    f'<a href="https://doi.org/{h(c["source_doi"])}">{h(c["source_title"])}, p. {h(c["pdf_page"])} ↗</a></p></li>')
    unexplained = [registry[c][0] for c in registry if c not in explained]
    rest = (f'<p class="muted">Also recorded before {h(name)} in the Danish registry, not yet explained by the papers: '
            f'{h(", ".join(unexplained))}.</p>') if unexplained else ''
    body = f'<ul class="earlier">{"".join(rows)}</ul>' if rows else (
        f'<p class="muted">No paper read so far links an earlier diagnosis to {h(name)}.</p>')
    return (f'<section class="card"><h2>Earlier diagnoses linked to {h(name)}</h2>'
            '<p class="muted">Other diseases that the papers connect to it, with what they say.</p>'
            f'{body}{rest}<p class="source">Papers: PubMed abstracts and reviewed project papers · registry: '
            f'<a href="{JENSEN}">Jensen et al., 2014 ↗</a></p></section>')


def picker_view(code):
    """Simple view: choose a disease from buttons, nothing to type. Only diseases the literature has been read for."""
    docs = [pubmed_links.load_links(p.stem) for p in sorted(pubmed_links.LINKS_DIR.glob("*.json"))] \
        if pubmed_links.LINKS_DIR.exists() else []
    docs = sorted((d for d in docs if d and d.get("links")), key=lambda d: -len(d["links"]))
    buttons = ''.join(f'<a class="pick-btn" href="/?{urlencode({"disease": d["disease"]})}"'
                      + (' aria-current="page"' if d["disease"] == code else '')
                      + f'>{h(d.get("name") or d["disease"])}<small>{sum(not l["genetic_variants"] for l in d["links"])} factors · '
                      f'{h(d["disease"])}</small></a>'
                      for d in docs)
    return (f'<section class="card picker"><h2>Choose a disease</h2><nav aria-label="Diseases">{buttons}</nav>'
            '<p class="muted">Diseases whose PubMed literature has been read so far. More are added by running the pipeline.</p>'
            '</section>')


def landing_screen():
    """First screen (and after a refresh): only the question and the disease options, like the start of a chat."""
    docs = [pubmed_links.load_links(p.stem) for p in sorted(pubmed_links.LINKS_DIR.glob("*.json"))] \
        if pubmed_links.LINKS_DIR.exists() else []
    docs = sorted((d for d in docs if d and d.get("links")), key=lambda d: -len(d["links"]))
    options = ''.join(f'<a class="pick-btn" href="/?{urlencode({"disease": d["disease"]})}">{h(d.get("name") or d["disease"])}'
                      f'<small>{sum(not l["genetic_variants"] for l in d["links"])} factors</small></a>' for d in docs)
    return ('<header><strong>Disease Pathway Explorer</strong><span>Research prototype</span></header>'
            '<main class="landing"><section class="card start">'
            '<p class="bubble">Hi! I can show what research papers link to a disease, before it is diagnosed. '
            'Which disease do you want to explore?</p>'
            f'<nav class="options" aria-label="Diseases">{options}</nav>'
            '<p class="muted">Diseases whose PubMed literature has been read so far.</p></section></main>')


def demo_screen(packet, diagnoses, depth, llm_available=False, suggestions=()):
    code = packet["diagnosis"]["code"]
    lit = packet.get("literature_links") or {}
    name = SHORT_NAMES.get(code) or lit.get("name") or packet["diagnosis"]["name"]
    args = urlencode({"disease": code, "depth": depth})
    if "explanation" in packet:
        explanation = explanation_html(packet["explanation"])
    elif llm_available:
        explanation = (f'<p><a class="button" href="/?{args}&explain=1">Explain it in plain words, with citations</a></p>')
    else:
        explanation = ''
    n_factors = len([l for l in lit.get("links", []) if not l.get("genetic_variants")])
    stats = (f'<div class="stats"><div><b>{n_factors}</b><span>factors from the literature</span></div>'
             f'<div><b>{h(lit.get("abstracts_read", 0))}</b><span>abstracts read</span></div>'
             f'<div><b>{len({l["cause_id"] for l in lit.get("links", []) if l["cause_id"].startswith("DX:")})}</b>'
             '<span>earlier diagnoses in the papers</span></div></div>')
    # No search bar and no free text: a disease is chosen from buttons.
    return (f'<header><a class="home" href="/">Disease Pathway Explorer</a><span>Choose a disease on the right</span></header>'
            '<main class="demo" data-simple="1">'
            f'<div class="demo-head"><div><small>{h(code)} · {h(packet["diagnosis"]["name"])}</small><h1>{h(name)}</h1>'
            '<p class="lede">What the research and the registry connect to this disease, before it is diagnosed.</p></div>'
            f'{stats}</div><div class="demo-grid"><aside>{picker_view(code)}</aside>'
            f'<div class="content">{explanation}{pathway_view(packet, code, name)}{demo_factors(lit, name)}{demo_earlier(packet, name)}</div></div>'
            f'<p class="foot"><a href="/?{args}&details=1">Full research view</a> · <a href="/export?{args}">Export cited answer ↓</a>'
            ' · Research prototype, not medical advice.</p></main>')


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if urlsplit(self.path).path != "/chat":
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 20000:
                raise ValueError("Message too long")
            body = json.loads(self.rfile.read(size))
            text = body.get("text")
            if text is not None and (not isinstance(text, str) or len(text) > 500):
                raise ValueError("Message too long")
            reply = self.server.chat.respond(body.get("state"), text=text, choice=body.get("choice"))
        except (ValueError, KeyError, StopIteration, TypeError):
            return self.send(400, json.dumps({"error": "Could not read that message."}).encode(), "application/json")
        self.send(200, json.dumps(reply, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def send(self, status, body, mime="text/html; charset=utf-8", download=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        if download:
            self.send_header("Content-Disposition", f'attachment; filename="{download}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path in ("/style.css", "/explorer.js"):
            file = HERE / url.path[1:]
            mime = "text/css" if file.suffix == ".css" else "application/javascript"
            return self.send(200, file.read_bytes(), mime)
        if url.path not in ("/", "/export", "/evidence.json"):
            return self.send_error(404)
        params = parse_qs(url.query, keep_blank_values=True)
        if url.path == "/" and "disease" not in params:
            # First visit: only the disease options. The page with results opens once one is chosen.
            html = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
                    'content="width=device-width,initial-scale=1"><title>Disease Pathway Explorer</title>'
                    '<link rel="stylesheet" href="/style.css"></head><body>' + landing_screen() + '</body></html>')
            return self.send(200, html.encode())
        try:
            depth = int(params.get("depth", ["2"])[0])
            if depth not in (1, 2, 3):
                raise ValueError("Choose a depth from 1 to 3.")
            client = Client()
            diagnoses = list_diagnoses(client)
            term = params.get("disease", ["J44"])[0]
            code = resolve_code(term, diagnoses)
            packet = retrieve(f"What could have contributed to {code}?", code, depth=depth, limit=3, client=client,
                              paper_retriever=self.server.paper_retriever, claim_map=self.server.claim_map)
        except ValueError as exc:
            message = "Choose one disease name or ICD code from the list." if "recognized matches" in str(exc) else str(exc)
            return self.send(400, f'<p>{h(message)}</p><a href="/">Return to explorer</a>'.encode())
        except (RuntimeError, OSError):
            return self.send(503, b'<p>The local Neo4j database is unavailable. Start it and refresh.</p><a href="/">Retry</a>')
        if params.get("explain", ["0"])[0] == "1":
            packet["explanation"] = explain(packet, getattr(self.server, "llm", None))
        if url.path == "/evidence.json":
            return self.send(200, json.dumps(packet, ensure_ascii=False).encode(), "application/json; charset=utf-8")
        if url.path == "/export":
            body = (explanation_markdown(packet["explanation"]) + "\n" if "explanation" in packet else "") + render_answer(packet)
            return self.send(200, body.encode(), "text/markdown; charset=utf-8", f"{code}-evidence.md")
        html = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
                'content="width=device-width,initial-scale=1"><title>Disease Pathway Explorer</title>'
                '<link rel="stylesheet" href="/style.css"><script defer src="/explorer.js"></script></head><body>'
                + (screen if params.get("details", ["0"])[0] == "1" else demo_screen)(
                    packet, diagnoses, depth, getattr(self.server, "llm", None) is not None,
                    self.server.chat.suggestions() if getattr(self.server, "chat", None) else ()) + '</body></html>')
        self.send(200, html.encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--profile", choices=("local", "public"), default="local",
                        help="Source eligibility profile. Use public for anything published or shared.")
    parser.add_argument("--mode", choices=MODES, default="hybrid",
                        help="hybrid (default) fails if the dense model is unavailable; bm25_diagnostic is lexical only.")
    parser.add_argument("--no-llm", action="store_true", help="Do not offer generated explanations.")
    args = parser.parse_args()
    llm = None
    if not args.no_llm:
        from llm_client import LLMClient, LLMUnavailable
        try:
            llm = LLMClient()
            print(f"Explanations: {llm.describe()['model']} via {llm.describe()['provider']}", flush=True)
        except LLMUnavailable as error:
            print(f"Explanations disabled: {error}", flush=True)
    # Loaded once; a hybrid start without the pinned dense model stops here instead of degrading silently.
    retriever = PaperRetriever(profile=args.profile, mode=args.mode)
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.paper_retriever = retriever
        server.llm = llm
        server.claim_map = load_claim_map(retriever)
        server.chat = Chat()
        print(f"Paper retriever ready: {args.mode}, profile {args.profile}, {len(retriever.sources)} papers, "
              f"{len(retriever.chunks)} passages", flush=True)
        print(f"Disease explorer: http://127.0.0.1:{args.port}", flush=True)
        server.serve_forever()

