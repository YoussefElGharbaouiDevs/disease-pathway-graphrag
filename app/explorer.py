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
from chat import Chat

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
            f'<a href="/export?{args}">Export cited answer ↓</a></div>{explanation}{path_view(packet)}'
            + links_view(packet.get("reviewed_links", [])) +
            '<section class="card"><h2>Research on this diagnosis</h2>'
            + (context or '<p>No additional checked explanation for this diagnosis.</p>') + '</section>'
            + candidate_view(packet["candidate_evidence"])
            + trajectory_view + '<details class="card"><summary>Study limitations</summary>' + limits + '</details>'
            '<p class="foot">Study-level associations. Clinical review is pending.</p></main>')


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
                + screen(packet, diagnoses, depth, getattr(self.server, "llm", None) is not None,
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

