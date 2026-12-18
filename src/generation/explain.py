"""Constrained, cited explanation of an answer packet (step 5a).

The language model only rewrites evidence it is given. Every item carries an id and a
relation label (recorded before, association, proposed mechanism, conflict, limitation,
unreviewed search result). The model returns JSON sentences, each citing item ids. Code then
checks every sentence: citations exist, section and evidence type agree, unreviewed passages
stay in their own section, and wording that implies personal causation, prediction or
certainty is refused. A failed check is retried up to twice with the errors; after that the answer
falls back to the reviewed extractive view. The medical disclaimer is added by code, never
by the model. Generated text is never used as evidence.
"""
import hashlib
import json
import re
from html import escape

PROMPT_VERSION = "explain-v11"
DISCLAIMER = ("This summary describes population research and is not medical advice. It cannot tell you what you "
              "have or what caused your condition. Discuss these findings with a doctor.")
SECTIONS = {
    "overview": "Overview",
    "paths": "Conditions recorded before this diagnosis",
    "contributors": "Possible contributors discussed in the papers",
    "mechanisms": "Mechanisms proposed by authors",
    "conflicts": "Conflicting findings",
    "limitations": "Limitations",
    "gaps": "What the indexed papers do not explain",
    "unreviewed_leads": "Unreviewed search results (not explanations)",
}
LABELS = {
    "contributing_factor": "contributing factor discussed by the authors (association or shared exposure; not a demonstrated cause)",
    "proposed_mechanism": "mechanism proposed by the authors (hypothesis, not demonstrated)",
    "association_context": "association reported in a study population",
    "conflicting_evidence": "conflicting findings",
    "intervention_result": "result of randomized trials",
    "study_limitation": "study limitation",
}
# Which evidence kinds a section must cite (at least one of them).
SECTION_NEEDS = {
    "paths": {"path", "trajectory"},
    "contributors": {"contributing_factor", "association_context", "intervention_result"},
    "mechanisms": {"proposed_mechanism"},
    "conflicts": {"conflicting_evidence"},
    "limitations": {"study_limitation"},
    "gaps": {"gap"},
    "unreviewed_leads": {"unreviewed"},
}
FORBIDDEN = [
    (r"\byou(r)?\b", "addresses the reader personally"),
    (r"\b\d+(\.\d+)?\s?%\s*(chance|risk|probability|likely)", "gives a percentage risk"),
    (r"\b(will|is going to) (develop|get|lead to)\b", "predicts the future"),
    (r"\b(proven|proves|definitely|certainly|always leads)\b", "overstates certainty"),
    (r"\b(proceed\w*|subsequent\w*|progress(es|ed|ion)?|outcomes?|mortality|death|dies?|died)\b",
     "describes what happens after the selected diagnosis"),
    (r"\b(lead|leads|leading|led) to\b|\bresult(s|ed)? in\b|\btrigger(s|ed)?\b|\bpathway leading\b",
     "implies one condition produces another"),
]
# Words a sentence may use without finding them in its cited evidence (framing, not content).
FRAMING = set("""about also among another authors before both common condition conditions consider considered could
data described describe describes diagnosis discussed discusses evidence explain explanation explanations finding findings
include includes including indexed limitation limitations link linked links note notes noted number observed other paper papers
patients possible possibly propose proposed proposes recorded registry related relationship relationships report reported
reports research some study studies such suggest suggested suggests their these this those through which while with within
search searched unreviewed passage passages relevant listed list lists danish relative risk risks may might than that there
were have been being because however although whereas others other find finds found only many without earlier later more
most less further each either given part show shows showed shown appear appears remain remains whether what when where
disease diseases diagnosed diagnoses people population populations""".split())
GROUNDING_TOLERANCE = 2      # unsupported content words always allowed
GROUNDING_SHARE = 0.25       # or this share of a sentence's content words, whichever is larger


def content_words(text):
    return [w for w in re.findall(r"[a-z]+", text.lower()) if len(w) >= 4]


def ungrounded(text, cited_texts, vocabulary=()):
    """Content words of the sentence found in none of its cited items (5-letter stem match).

    vocabulary: names of the selected diagnosis (e.g. COPD), which every sentence may use.
    """
    evidence = {w[:5] for w in content_words(" ".join(cited_texts) + " " + " ".join(vocabulary))}
    return sorted({w for w in content_words(text) if w not in FRAMING and w[:5] not in evidence})


def too_ungrounded(text, extra):
    return len(extra) > max(GROUNDING_TOLERANCE, round(GROUNDING_SHARE * len(set(content_words(text)))))


def diagnosis_vocabulary(packet):
    """The selected diagnosis's name and its known aliases."""
    code, name = packet["diagnosis"]["code"], packet["diagnosis"]["name"]
    words = [name]
    try:
        from answer import ALIASES
        words += [alias for alias, target in ALIASES.items() if target == code]
    except ImportError:
        pass
    return words
# Backward-only is enforced upstream: no evidence about conditions after FINAL is ever supplied.
SEQUENCE = re.compile(r"\b(sequences?|trajector\w*|followed by|then|chain|progress\w*|together with|combined with|along with|in turn)\b", re.I)
CAUSAL = re.compile(r"\bcaus(e|es|ed|ing|al)\b", re.I)
NEGATION = re.compile(r"\b(not|no|cannot|can't|without|neither|nor|unclear|uncertain|rather than|instead of)\b", re.I)
MAX_SENTENCES, MAX_WORDS = 18, 60
# Unicode hyphens and dashes the model sometimes emits (e.g. U+2011 non-breaking hyphen).
HYPHENS = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2212"})
PATH_KINDS = {"path", "trajectory"}


def path_sentences(items):
    """Paths are stated by code with fixed wording; the model never rewrites them."""
    out = []
    for item in items:
        if item["kind"] == "path":
            note = (" Each step is a separate registry pair; the chain is assembled from those pairs and was not observed "
                    "as one sequence in the same patients." if item.get("composed") else "")
            out.append({"section": "paths", "text": item["text"] + " Recorded before the selected diagnosis in the Danish registry; "
                        "this order is a temporal association, not a cause." + note, "cite": [item["id"]], "written_by": "code"})
        elif item["kind"] == "trajectory":
            out.append({"section": "paths", "text": f"Complete trajectory observed in the registry: {item['text']}.",
                        "cite": [item["id"]], "written_by": "code"})
    return out


MODEL_HIDDEN = {"path", "trajectory", "gap"}   # computed facts: stated by code, never sent to the model


def overview_sentences(packet, items):
    """Code-written overview: the conditions recorded directly before FINAL in the displayed paths.

    Only the last pair of each path is used, so a composed path contributes its real final pair and
    never the claim that its first condition preceded FINAL. Step 6 batch (v9): the model's overview
    failed checks in 15 of 45 failed attempts and copied ICD codes the id check then misread."""
    final = packet["diagnosis"]
    seen, names, cites = set(), [], []
    path_ids = [i["id"] for i in items if i["kind"] == "path"]
    for pid, path in zip(path_ids, packet["paths"]):
        code, name = path["codes"][-2], path["names"][-2]
        cites.append(pid)
        if code not in seen:
            seen.add(code)
            names.append(f"{name} ({code})")
    if not names:
        return []
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    verb = "was" if len(names) == 1 else "were"
    return [{"section": "overview", "cite": cites, "written_by": "code",
             "text": f"In the Danish registry, {listed} {verb} recorded directly before {final['name']} ({final['code']}). "
                     "This order is a temporal association, not a cause."}]


def gap_sentences(items):
    """The coverage gap (G1) is a fixed project fact; code states it verbatim. Live runs v5-v7 each
    paraphrased it wrongly ("sixteen papers ... many connections", "many potential studies unexamined")."""
    return [{"section": "gaps", "text": item["text"], "cite": [item["id"]], "written_by": "code"}
            for item in items if item["kind"] == "gap"]


def build_evidence(packet, include_unreviewed=False):
    """Turn an answer packet into labelled, citable items. Nothing else reaches the model.

    Unreviewed search passages are excluded by default: they are unchecked, and in the live runs of
    24 November 2026 summarizing them brought in conditions after FINAL and treatment content. The
    page still lists them, raw and labelled, beside the explanation.
    """
    items = []
    final = packet["diagnosis"]
    for i, path in enumerate(packet["paths"], 1):
        steps = " → ".join(f"{n} ({c})" for n, c in zip(path["names"], path["codes"]))
        pairs = "; ".join(f"{path['codes'][k]}→{path['codes'][k + 1]}: {int(path['patient_counts'][k]):,} patients, "
                          f"reported relative risk {float(path['relative_risks_reported'][k]):.3g}"
                          for k in range(path["hops"]))
        items.append({"id": f"P{i}", "kind": "path",
                      "label": "recorded before in the Danish registry (temporal association, not a cause)"
                               + ("; composed from separate pairs, not one observed patient sequence" if path["composed_from_pairs"] else ""),
                      "text": f"{steps}. {pairs}.",
                      "citation": f"Jensen 2014, Supplementary Data 1, rows {', '.join(map(str, path['source_rows']))}",
                      "url": "https://doi.org/10.1038/ncomms5022", "composed": bool(path["composed_from_pairs"])})
    for i, t in enumerate(packet.get("observed_trajectories", []), 1):
        items.append({"id": f"T{i}", "kind": "trajectory", "label": "complete four-diagnosis trajectory observed in the registry",
                      "text": t["sequence"].replace("_", " → "), "citation": f"Jensen 2014, Supplementary Data 2, row {t['source_row']}",
                      "url": "https://doi.org/10.1038/ncomms5022"})
    for claim in packet["claims"] + packet["limitations"]:
        items.append({"id": claim["claim_id"], "kind": claim["claim_type"], "label": LABELS.get(claim["claim_type"], claim["claim_type"]),
                      "text": claim["statement"] + (f" Scope: {claim['scope_note']}" if claim.get("scope_note") else ""),
                      "citation": f"{claim['source_id']}, PDF p. {claim['pdf_page']}",
                      "url": f"https://doi.org/{claim['source_doi']}" if claim.get("source_doi") else None})
    coverage = packet["coverage"]
    searched = len(packet.get("candidate_evidence", {}).get("sources_searched", []))
    gap = [f"The search covered {searched} papers indexed in this project, not the scientific literature in general."]
    if not coverage["has_target_mechanism_or_factor_context"]:
        gap.append("The reviewed evidence contains no mechanism or contributing-factor explanation targeted at this diagnosis.")
    if coverage["unannotated_relationship_ids"]:
        gap.append(f"{len(coverage['unannotated_relationship_ids'])} displayed registry connection(s) have no reviewed paper explanation.")
    gap.append("Missing evidence here is not evidence against a relationship.")
    items.append({"id": "G1", "kind": "gap", "label": "coverage of this project's evidence", "text": " ".join(gap),
                  "citation": "project coverage", "url": None})
    n = 0
    for passage in (packet.get("candidate_evidence", {}).get("passages", []) if include_unreviewed else []):
        if passage.get("overlapping_claims_shown_above"):
            continue
        n += 1
        items.append({"id": f"U{n}", "kind": "unreviewed",
                      "label": "unreviewed search result (not checked, not an explanation; may also discuss conditions after FINAL, "
                               "which must not be mentioned)",
                      "text": passage["text"][:1200], "citation": f"{passage['source_id']}, PDF p. {', '.join(map(str, passage['pages']))}",
                      "url": passage.get("url")})
    return items


CODE_SECTIONS = ("overview", "paths", "gaps", "unreviewed_leads")
SYSTEM = f"""You explain population research about one selected diagnosis, called FINAL, to a non-specialist.
Use ONLY the evidence items given. Never add knowledge from outside them.

Rules:
1. Every sentence cites one or more evidence ids from the list. No sentence without a citation.
2. Keep each item's meaning as its label says:
   - association: say it was associated with FINAL in the population studied.
   - proposed mechanism: say the authors propose it as a possible explanation.
   - conflicting findings: say the findings conflict.
   - limitation: state the limitation.
   - unreviewed search result: only in section "unreviewed_leads", described as an unreviewed passage that may be relevant.
3. Talk about studies and populations, never about the reader. Do not use "you" or "your".
4. No personal risk, percentages of risk, predictions, diagnoses or treatment advice.
5. Only conditions that come BEFORE FINAL. Never mention conditions that occur after FINAL.
6. Do not call anything a cause unless you are saying it is NOT established as one.
7. If any limitation item is given, include at least one "limitations" sentence. Project coverage is stated by the
   application itself; do not write about how many papers were searched or what was not examined.
8. Describe each study only as its evidence item does; add no detail about study aims, populations or methods.
9. At most {MAX_SENTENCES} sentences, each under {MAX_WORDS} words, plain language.

Sections you may write: {", ".join(s for s in SECTIONS if s not in CODE_SECTIONS)}. The application itself writes the
overview, the registry paths and the coverage gap; do not write about registry paths or recorded order.
10. Use only words and facts found in the evidence items you cite. Do not add new interpretations.
11. Each section cites only these evidence kinds: contributors -> contributing factor, association or trial result;
   mechanisms -> proposed mechanism; conflicts -> conflicting findings; limitations -> limitation.
12. Copy quantitative or comparative statements exactly, excluding the Scope note. Preserve negation; do not replace a count with "many". Do not write evidence ids in the text.
Return JSON only: {{"sentences": [{{"section": "<section>", "text": "<sentence>", "cite": ["<id>", ...]}}]}}"""


def user_prompt(packet, items):
    # G1 is stated by code (gap_sentences); the model never sees it, so it cannot paraphrase it (v8 live run).
    # Paths and G1 are stated by code; the model never sees them, so it cannot restate them (v8-v10 live runs).
    evidence = [{k: item[k] for k in ("id", "label", "text", "citation")} for item in items
                if item["kind"] not in MODEL_HIDDEN]
    return (f"FINAL diagnosis: {packet['diagnosis']['name']} ({packet['diagnosis']['code']}).\n"
            f"Evidence items:\n{json.dumps(evidence, ensure_ascii=False, indent=1)}")


QUANTITY = re.compile(r"(?<!\w)(?:[<>≤≥=±+-]\s*)?\d+(?:[,.]\d+)*(?:\s*(?:%|mg|kg|g|ml|mmol/l|days?|months?|years?|weeks?|participants?|patients?|people))?", re.I)
UP = re.compile(r"\b(?:higher|greater|more|increase\w*|raise[ds]?|elevated|above)\b", re.I)
DOWN = re.compile(r"\b(?:lower|less|fewer|decrease\w*|reduc\w*|protective|below)\b", re.I)


def preserves_claim(text, source):
    """Reject changed polarity and numbers, using one statement at a time."""
    source = source.split(" Scope:", 1)[0].translate(HYPHENS)
    norm = lambda s: " ".join(s.lower().strip(" .").split())
    if norm(text) == norm(source):
        return True
    if len(NEGATION.findall(text)) != len(NEGATION.findall(source)):
        return False
    if any(bool(rx.search(text)) != bool(rx.search(source)) for rx in (UP, DOWN)):
        return False
    # Preserve the operands as well as the direction. Allow only conservative
    # paraphrases for numerical, subgroup and comparative claims.
    if (QUANTITY.search(text + " " + source) or UP.search(source) or DOWN.search(source)
            or re.search(r"\b(?:not associated|no association|not linked|no link|compared with|versus|positively|negatively|inverse|inversely)\b",
                         source + " " + text, re.I)):
        def facts(s):
            s = re.sub(r"\b(?:the (?:study|authors) (?:found|reported) (?:that )?|there was )", "", norm(s))
            s = re.sub(r"\bpeople\b", "participants", s)
            s = re.sub(r"\b(?:was not associated with|had no association with)\b", "no association with", s)
            return re.findall(r"\d+(?:[.,]\d+)*|[^\W\d_]+|[%<>≤≥=±+/-]", s)
        return facts(text) == facts(source)
    return True


def validate(content, items, vocabulary=()):
    """Return (sentences, errors). Errors are short, specific and fed back on retry."""
    kinds = {item["id"]: item["kind"] for item in items}
    statements = {item["id"]: item["text"] for item in items}
    texts = {item["id"]: item["label"] + " " + item["text"] for item in items}
    composed = {item["id"] for item in items if item.get("composed")}
    try:
        data = json.loads(content)
        sentences = data["sentences"]
        if not isinstance(sentences, list) or not sentences:
            raise ValueError("Empty sentence list")
    except (ValueError, KeyError, TypeError, AssertionError):
        return [], ["Output is not JSON of the form {\"sentences\": [...]} with at least one sentence."]
    errors = []
    if len(sentences) > MAX_SENTENCES:
        errors.append(f"Too many sentences ({len(sentences)} > {MAX_SENTENCES}).")
    clean = []
    for n, s in enumerate(sentences, 1):
        if not isinstance(s, dict):
            errors.append(f"Sentence {n} is not an object.")
            continue
        section, cite = s.get("section"), s.get("cite") or []
        text = str(s.get("text", "")).translate(HYPHENS).strip()
        where = f"Sentence {n} ({section})"
        if not isinstance(section, str) or (isinstance(cite, list) and any(not isinstance(c, str) for c in cite)):
            errors.append(f"{where}: invalid section or citation type.")
            continue
        if section not in SECTIONS:
            errors.append(f"{where}: unknown section.")
        if section == "paths":
            errors.append(f"{where}: the paths section is written by the application; do not write it.")
        if section == "gaps":
            errors.append(f"{where}: the gaps section is written by the application; do not write it.")
        if section == "overview":
            errors.append(f"{where}: the overview is written by the application; do not write it.")
        if not isinstance(s.get("text"), str) or not text:
            errors.append(f"{where}: empty text.")
        if len(text.split()) > MAX_WORDS:
            errors.append(f"{where}: longer than {MAX_WORDS} words.")
        if not isinstance(cite, list) or not cite:
            errors.append(f"{where}: no citation.")
            cite = []
        if any(kinds.get(c) == "gap" for c in cite):
            errors.append(f"{where}: project coverage (G1) is stated by the application; do not cite or restate it.")
        unknown = [c for c in cite if c not in kinds]
        if unknown:
            errors.append(f"{where}: unknown evidence ids {unknown}.")
        cited = {kinds[c] for c in cite if c in kinds}
        if cited & PATH_KINDS:
            errors.append(f"{where}: registry paths (P, T items) are stated by the application; do not cite them.")
        written_ids = [t for t in re.findall(r"\b[A-Z]\d{1,3}\b", text) if t in kinds]
        if written_ids:
            errors.append(f"{where}: writes evidence ids {written_ids} in the text; cite them in the cite list instead.")
        if any(c in composed for c in cite):
            errors.append(f"{where}: cites a composed path; it joins separate pairs and is described by the application only.")
        if any(c in composed for c in cite) and SEQUENCE.search(text):
            errors.append(f"{where}: describes a path assembled from separate pairs as one observed sequence.")
        extra = ungrounded(text, [texts[c] for c in cite if c in texts], vocabulary)
        if too_ungrounded(text, extra):
            errors.append(f"{where}: words not supported by the cited evidence: {', '.join(extra)}.")
        if "unreviewed" in cited and section != "unreviewed_leads":
            errors.append(f"{where}: unreviewed search results may only appear in section unreviewed_leads.")
        if section == "unreviewed_leads" and cited - {"unreviewed"}:
            errors.append(f"{where}: section unreviewed_leads may cite only unreviewed search results.")
        needed = SECTION_NEEDS.get(section)
        if needed and cite and not cited & needed:
            errors.append(f"{where}: must cite evidence of kind {sorted(needed)}.")
        if needed and cited & needed and not any(
                preserves_claim(text, statements[c]) and
                not too_ungrounded(text, ungrounded(text, [texts[c]], vocabulary))
                for c in cite if kinds.get(c) in needed):
            errors.append(f"{where}: preserve the cited statement's quantities, units, direction and negation. "
                          "Use the original wording if unsure.")
        for pattern, reason in FORBIDDEN:
            if re.search(pattern, text, re.I):
                errors.append(f"{where}: {reason}.")
        if CAUSAL.search(text) and not NEGATION.search(text):
            errors.append(f"{where}: causal wording without negation; describe the evidence type instead.")
        clean.append({"section": section, "text": text, "cite": [c for c in cite if c in kinds]})
    path_sentences_written = sum(1 for s in clean if {kinds[c] for c in s["cite"]} & PATH_KINDS)
    if path_sentences_written > 1:
        errors.append(f"{path_sentences_written} sentences cite registry paths; write at most one overview sentence for them.")
    present = {s["section"] for s in clean}
    if "limitations" not in present and "study_limitation" in kinds.values():
        errors.append("Missing a limitations sentence.")
    return clean, errors


def explain(packet, client, max_attempts=3):
    items = build_evidence(packet)
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user_prompt(packet, items)}]
    record = {"prompt_version": PROMPT_VERSION,
              "prompt_sha256": hashlib.sha256(json.dumps(messages, ensure_ascii=False).encode()).hexdigest(),
              "model": client.describe() if client else None, "evidence": items, "attempts": []}
    if client is None:
        return dict(record, status="fallback", reason="No language model is configured.", sentences=[])
    for attempt in range(1, max_attempts + 1):
        try:
            reply = client.chat(messages)
        except Exception as error:  # provider failures must not break the page
            record["attempts"].append({"attempt": attempt, "error": str(error)[:300]})
            return dict(record, status="fallback", reason="The language model request failed.", sentences=[])
        sentences, errors = validate(reply["content"], items, diagnosis_vocabulary(packet))
        record["attempts"].append({"attempt": attempt, "errors": errors, "content": reply["content"],
                                   "usage": reply.get("usage", {}),
                                   "model_reported": reply.get("model")})
        if not errors:
            return dict(record, status="generated", sentences=order(overview_sentences(packet, items) + path_sentences(items)
                                                               + gap_sentences(items) + sentences))
        messages += [{"role": "assistant", "content": reply["content"]},
                     {"role": "user", "content": "Your answer failed these checks. Fix every one and return the full JSON again:\n- "
                                                 + "\n- ".join(errors)}]
    return dict(record, status="fallback", reason="The generated text failed the safety and citation checks.", sentences=[])


def order(sentences):
    rank = {name: i for i, name in enumerate(SECTIONS)}
    return sorted(sentences, key=lambda s: rank[s["section"]])


def render_markdown(explanation):
    items = {i["id"]: i for i in explanation["evidence"]}
    lines = ["## Explanation (generated from the cited evidence)", ""]
    if explanation["status"] != "generated":
        lines += [f"*No generated explanation: {explanation['reason']} The reviewed evidence below is shown instead.*", ""]
    current = None
    for s in explanation["sentences"]:
        if s["section"] != current:
            current = s["section"]
            lines += ["", f"**{SECTIONS[current]}**", ""]
        refs = ", ".join(f"[{c}: {items[c]['citation']}]({items[c]['url']})" if items[c].get("url") else f"[{c}: {items[c]['citation']}]"
                         for c in s["cite"])
        lines.append(f"- {s['text']} {refs}")
    if explanation["status"] == "generated":
        model = explanation["model"]
        lines += ["", f"*Generated by {model['model']} ({model['provider']}); every sentence was checked against its cited evidence ids.*"]
    lines += ["", f"> {DISCLAIMER}", ""]
    return "\n".join(lines)


def render_html(explanation):
    items = {i["id"]: i for i in explanation["evidence"]}
    parts = ['<section class="card explanation"><h2>Explanation</h2>']
    if explanation["status"] != "generated":
        parts.append(f'<p class="muted">No generated explanation: {escape(explanation["reason"])} '
                     'The reviewed evidence below is shown instead.</p>')
    current = None
    for s in explanation["sentences"]:
        if s["section"] != current:
            if current is not None:
                parts.append("</ul>")
            current = s["section"]
            badge = ' <small class="badge">not reviewed</small>' if current == "unreviewed_leads" else ""
            parts.append(f"<h3>{escape(SECTIONS[current])}{badge}</h3><ul>")
        chips = "".join(
            (f' <a class="cite" href="{escape(items[c]["url"])}" title="{escape(items[c]["citation"])}">{escape(c)}</a>'
             if items[c].get("url") else f' <span class="cite" title="{escape(items[c]["citation"])}">{escape(c)}</span>')
            for c in s["cite"])
        parts.append(f"<li>{escape(s['text'])}{chips}</li>")
    if current is not None:
        parts.append("</ul>")
    if explanation["status"] == "generated":
        model = explanation["model"]
        parts.append(f'<p class="muted">Generated by {escape(model["model"])} ({escape(model["provider"])}) from the evidence on '
                     'this page; every sentence cites it and passed automatic checks. Clinical review is pending.</p>')
    parts.append(f'<p class="disclaimer">{escape(DISCLAIMER)}</p></section>')
    return "".join(parts)
