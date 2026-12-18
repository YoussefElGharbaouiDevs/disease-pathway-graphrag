"""Step 5b: the chat panel's conversation logic (docs/product_decisions.md sections 2-5).

No language model takes part in the conversation. Every reply comes from the reviewed symptom lookup
(ressources/symptoms/symptom_lookup.json), the graph's diagnosis list and the reviewed paper links:

1. Every message is checked for red flags first; a match shows the care message before anything else.
2. A diagnosis name, code or known alias opens that diagnosis. Lay words, or an entry with several
   diagnoses, ask one question with choices.
3. Symptoms go body area -> part -> a list the user picks from: at most two clarifying rounds, and the
   chat never says which diagnosis is likely.
4. With a diagnosis open, follow-up text is matched to graph nodes (factor names and aliases) and answered
   from that diagnosis's reviewed links and its literature links (PubMed pipeline, automatic and code-checked,
   labelled as such), with citations; otherwise it says the papers do not link it. "What leads to it?" lists
   the literature's best-supported factors.

respond() is stateless: the browser sends back the state it received.
"""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
for folder in ("src/symptoms", "src/graph", "src/pubmed", "src/retrieval"):
    if str(ROOT / folder) not in sys.path:
        sys.path.insert(0, str(ROOT / folder))
import lookup
import import_links
import pubmed_links
from pubmed_check import Mapper

LIST_LIMIT = 8
TOP_FACTORS = 6
CAUSE_QUESTION = re.compile(r"\b(what|which)\b.*\b(lead|leads|cause|causes|caused|risk|risks|factors?|contribut\w*|links?)\b"
                            r"|\brisk factors?\b|\bwhy\b|\bliterature\b", re.I)
LIT_WORDS = {"increases_risk": "raises the risk of", "protective": "lowers the risk of",
             "associated_with": "is associated with", "proposed_mechanism": "is proposed as a pathway to",
             "mixed": "has mixed findings for"}
# Plain names for the suggestion buttons; the official ICD-10 name stays on the diagnosis page.
SHORT_NAMES = {"J44": "COPD", "E11": "Type 2 diabetes", "I25": "Chronic ischaemic heart disease",
               "I63": "Stroke (cerebral infarction)", "I50": "Heart failure", "C50": "Breast cancer",
               "I21": "Heart attack"}
# Known aliases for diagnoses the explorer already accepts (kept in step with answer.ALIASES by a test).
EXTRA_ALIASES = {"chronic kidney disease": "N18", "ckd": "N18", "atherosclerosis": "I70", "carpal tunnel syndrome": "G56",
                 "dyspepsia": "K30", "cholelithiasis": "K80", "pneumonia": "J18", "mafld": "K76",
                 "fatty liver disease": "K76", "type 2 diabetes": "E11", "type ii diabetes": "E11"}


class Chat:
    def __init__(self, table=None, diagnoses=None, links=None, literature_client=None):
        self.table = table or lookup.load()
        self.dx = diagnoses or lookup.graph_diagnoses()
        self.links = links or import_links.load()
        self.nodes = {n["id"]: n for n in self.links["nodes"]}
        self.claims = None
        self.literature_client = literature_client
        self._mapper = None

    def literature(self, code):
        if code not in self.dx:
            raise ValueError("Unknown diagnosis")
        doc = pubmed_links.snapshot(code, self.literature_client)
        return doc if doc["links"] else None

    def mapper(self):
        if self._mapper is None:
            self._mapper = Mapper.load()
        return self._mapper

    def suggestions(self):
        """Always-visible buttons: the featured diagnoses (at least two reviewed explanatory claims), best covered first."""
        if not hasattr(self, "_suggestions"):
            sys.path.insert(0, str(ROOT / "src/evaluation"))
            from run_explanations import featured, load_claims
            codes = [code for code, _, _ in featured(load_claims(), set(self.dx))]
            # Diseases covered by the PubMed pipeline are offered too.
            codes += sorted(p.stem for p in pubmed_links.LINKS_DIR.glob("*.json")
                            if p.stem in self.dx and p.stem not in codes) if pubmed_links.LINKS_DIR.exists() else []
            self._suggestions = [{"label": SHORT_NAMES.get(code, self.dx[code]["name"]), "code": code,
                                  "value": "dx:" + code} for code in codes]
        return self._suggestions

    # ---- building blocks -------------------------------------------------------------------------
    def red_flag(self, text):
        for flag in self.table["red_flags"]:
            if any(lookup.matches(t, text) for t in flag["terms"]):
                return flag
        return None

    def name_entry(self, text):
        for tr in self.table["name_translations"]:
            hit = next((t for t in lookup.entry_terms(tr) if lookup.matches(t, text)), None)
            if hit:
                return tr, hit
        return None, None

    def direct_code(self, text):
        """An ICD code, an exact diagnosis name or a known alias in the text."""
        for code in re.findall(r"\b([A-Z]\d{2})\b", text.upper()):
            if code in self.dx:
                return code
        low = text.lower()
        for code, d in self.dx.items():
            if lookup.matches(d["name"], low):
                return code
        return next((c for a, c in EXTRA_ALIASES.items() if lookup.matches(a, low) and c in self.dx), None)

    def cause_targets(self, text):
        """Resolve named targets before falling back to the selected diagnosis."""
        targets = {c for c in re.findall(r"\b[A-Z]\d{2}\b", text.upper()) if c in self.dx}
        names = {d["name"]: c for c, d in self.dx.items()}
        names.update({label: c for c, label in SHORT_NAMES.items()})
        names.update(EXTRA_ALIASES)
        names["myocardial infarction"] = "I21"
        from answer import ALIASES
        names.update(ALIASES)
        targets.update(code for name, code in names.items() if code in self.dx and lookup.matches(name, text))
        for entry in self.table["name_translations"]:
            if targets.intersection(entry["codes"]):
                continue  # An exact display name already resolves this broader family.
            if any(lookup.matches(name, text) for name in lookup.entry_terms(entry)):
                targets.update(c for c in entry["codes"] if c in self.dx)
        return sorted(targets)

    def areas(self, text):
        return [a for a in self.table["body_areas"] if any(lookup.matches(t, text) for t in a["terms"])]

    def area(self, area_id):
        return next(a for a in self.table["body_areas"] if a["id"] == area_id)

    def label(self, code):
        d = self.dx[code]
        return f"{d['name']} ({code})" + ("" if d["incoming"] else " · nothing recorded before it")

    # ---- replies ---------------------------------------------------------------------------------
    def open(self, code, out, note=None):
        out["open"] = code
        out["state"] = {"stage": "diagnosis", "code": code}
        out["messages"].append((note + " " if note else "") + f"Opening {self.dx[code]['name']} ({code}). "
                               "You can ask about a factor, for example \"what about smoking?\".")
        out["choices"] = [{"label": "Not what I meant: start again", "value": "restart"}]
        return out

    def ask_name(self, tr, out):
        out["messages"].append(tr["question"])
        out["choices"] = [{"label": self.label(c), "value": "dx:" + c} for c in tr["codes"]]
        out["choices"].append({"label": "None of these", "value": "restart"})
        out["state"] = {"stage": "name_choice", "entry": tr["id"]}
        return out

    def ask_areas(self, areas, out, intro):
        out["messages"].append(intro)
        out["choices"] = [{"label": a["label"].capitalize(), "value": "area:" + a["id"]} for a in areas]
        out["state"] = {"stage": "area_choice"}
        return out

    def ask_parts(self, area, out):
        if len(area["subgroups"]) == 1:
            return self.list_part(area, area["subgroups"][0], out)
        out["messages"].append(f"Which part of {area['label']}?")
        out["choices"] = [{"label": s["label"], "value": f"part:{area['id']}/{s['id']}"} for s in area["subgroups"]]
        out["state"] = {"stage": "area_part", "area": area["id"]}
        return out

    def list_part(self, area, part, out, everything=False):
        codes = lookup.expand(part["blocks"], self.dx)
        shown = codes if everything else codes[:LIST_LIMIT]
        out["messages"].append(self.table["messages"]["result_frame"].format(area=part["label"].lower())
                               + " Pick one to explore.")
        out["choices"] = [{"label": self.label(c), "value": "dx:" + c} for c in shown]
        if len(codes) > len(shown):
            out["choices"].append({"label": f"Show all {len(codes)}", "value": f"all:{area['id']}/{part['id']}"})
        out["choices"].append({"label": "Start again", "value": "restart"})
        out["state"] = {"stage": "area_list", "area": area["id"], "part": part["id"]}
        return out

    def literature_line(self, link, name):
        pmids = ", ".join(link["pmids"][:4]) + (f" and {len(link['pmids']) - 4} more" if len(link["pmids"]) > 4 else "")
        line = (f"{link['cause_name']} {LIT_WORDS.get(link['direction'], 'is linked to')} {name}: "
                f"{link['papers']} PubMed paper{'s' if link['papers'] != 1 else ''}, {link['confidence']} confidence by project heuristic "
                f"[PMID {pmids}].")
        same = [e for e in link["examples"] if e.get("relation") == link["direction"]] or link["examples"]
        if link["direction"] == "mixed":
            same = [e for e in same if e["relation"] in ("protective", "increases_risk")]
        else:
            same = sorted(same, key=lambda e: len(e["sentence"]))[:1]
        for example in same:
            line += f" Example: \"{example['sentence']}\" (PMID {example['pmid']})"
        return line

    def short(self, code):
        return SHORT_NAMES.get(code, self.dx[code]["name"])

    def top_factors(self, code, out):
        lit = self.literature(code)
        if not lit or not lit["links"]:
            return None
        name = self.short(code)
        out["literature_source"] = {k: lit.get(k) for k in ("source", "build_id")}
        main = [l for l in lit["links"] if not l["genetic_variants"]][:TOP_FACTORS]
        out["messages"].append(f"Factors the PubMed abstracts link to {name}, best supported first:")
        out["messages"] += [self.literature_line(l, name) for l in main]
        genes = next((l for l in lit["links"] if l["genetic_variants"]), None)
        if genes:
            out["messages"].append(f"Also {genes['papers']} papers on single-gene variants, shown apart on the page.")
        out["messages"].append(f"Automatic extraction from {lit['abstracts_read']} abstracts, checked by code, not reviewed "
                               "by a person. These are associations reported in studies, not proven causes.")
        return out

    def follow_up(self, code, text, out):
        """Answer from reviewed links and literature links that end at `code` and involve a factor the text names.

        Returns ("answered", out), ("unlinked", message) when a factor is named but not linked, or (None, None)."""
        mentioned = [n for n in self.links["nodes"]
                     if any(lookup.matches(w, text) for w in [n["name"]] + n.get("aliases", []))]
        lit = self.literature(code)
        lit_id = self.mapper().map(text) if lit else None
        lit_hits = [l for l in lit["links"] if l["cause_id"] == lit_id] if lit_id else []
        if not mentioned and not lit_id:
            return None, None
        ids = {n["id"] for n in mentioned}
        hits = [l for l in self.links["links"] if l["link_id"] in import_links.links_for(self.links, code)
                and ids & set(l["from"] + l.get("via", []))]
        names = ", ".join(n["name"] for n in mentioned) or self.mapper().names.get(lit_id, lit_id)
        if not hits and not lit_hits:
            return "unlinked", (f"Neither the reviewed links nor the PubMed abstracts read for this project connect {names} "
                                f"to {self.dx[code]['name']}. Missing evidence here is not evidence against a relationship.")
        if lit_hits:
            out["literature_source"] = {k: lit.get(k) for k in ("source", "build_id")}
        for l in lit_hits:
            out["messages"].append(self.literature_line(l, self.short(code)) +
                                   " (Automatic extraction, checked by code, not reviewed by a person.)")
        if not hits:
            return "answered", out
        if self.claims is None:
            self.claims = import_links.load_claims()
        for l in hits:
            claim = self.claims[l["claim_id"]]
            line = f"{l['wording']} [{claim['source_id']}, PDF p. {claim['pdf_page']}]"
            if l.get("contradicted_by"):
                line += " Conflicting evidence: " + l["contradicted_by"]["wording"]
            out["messages"].append(line)
        out["messages"].append("Reviewed by the project author, not clinically reviewed. These are associations and "
                               "hypotheses from the papers, not causes.")
        return "answered", out

    # ---- entry point -----------------------------------------------------------------------------
    def respond(self, state=None, text=None, choice=None):
        state = state or {"stage": "start"}
        out = {"messages": [], "choices": [], "state": dict(state), "open": None, "urgent": None}
        if text:
            flag = self.red_flag(text)
            if flag:
                out["urgent"] = self.table["messages"][flag["message"]]
                if flag["message"] == "crisis":       # nothing else is shown with a crisis message
                    out["state"] = {"stage": "start"}
                    return out
        if choice:
            kind, _, value = choice.partition(":")
            if kind == "restart":
                out["state"] = {"stage": "start"}
                out["messages"].append("Type a diagnosis name, or describe where in the body, and I will help "
                                       "you find a diagnosis to explore.")
                return out
            if kind == "dx" and value in self.dx:
                return self.open(value, out)
            if kind == "area":
                return self.ask_parts(self.area(value), out)
            if kind in ("part", "all"):
                area_id, _, part_id = value.partition("/")
                area = self.area(area_id)
                part = next(s for s in area["subgroups"] if s["id"] == part_id)
                return self.list_part(area, part, out, everything=kind == "all")
            raise ValueError("Unknown choice")
        if not text or not text.strip():
            raise ValueError("Empty message")
        if CAUSE_QUESTION.search(text):
            targets = self.cause_targets(text)
            if len(targets) > 1:
                out["messages"].append("Which diagnosis should I look up?")
                out["choices"] = [{"label": self.label(c), "value": "dx:" + c} for c in targets]
                out["state"] = {"stage": "name_choice"}
                return out
            if targets:
                code = targets[0]
                self.open(code, out)
                if not self.top_factors(code, out):
                    out["messages"].append(f"No PubMed factors are available here for {self.short(code)}.")
                return out
            if re.search(r"\b(?:leads? to|causes?|risk factors? for|contributes? to)\s+(?!(?:it|this|that|the condition|the disease)\b)\w", text, re.I):
                out["messages"].append("Which diagnosis do you mean? Please choose its name or ICD code.")
                out["state"] = {"stage": "start"}
                return out
            if state.get("stage") == "diagnosis":
                answered = self.top_factors(state["code"], out)
                if answered:
                    return answered
        if state.get("stage") == "diagnosis":
            # A factor linked to the open diagnosis wins over leaving it ("what about obesity?" on E11).
            kind, result = self.follow_up(state["code"], text, out)
            if kind == "answered":
                return result
            if kind == "unlinked":
                out["messages"].append(result)
                tr, hit = self.name_entry(text)
                other = self.direct_code(text) or (tr["codes"][0] if tr and len(tr["codes"]) == 1 else None)
                if other and other != state["code"]:
                    out["choices"].append({"label": f"Explore {self.label(other)} instead", "value": "dx:" + other})
                out["choices"].append({"label": "Start again", "value": "restart"})
                return out
        tr, hit = self.name_entry(text)
        if tr:
            if lookup.asks(tr, hit):
                return self.ask_name(tr, out)
            return self.open(tr["codes"][0], out)
        code = self.direct_code(text)
        if code:
            return self.open(code, out)
        areas = self.areas(text)
        if len(areas) == 1:
            return self.ask_parts(areas[0], out)
        if areas:
            return self.ask_areas(areas, out, "Which of these is closest?")
        if state.get("stage") == "diagnosis":
            out["messages"].append("I could not match that to a factor in the reviewed links for this diagnosis. "
                                   "Try a factor such as smoking or obesity, or start again.")
            out["choices"] = [{"label": "Start again", "value": "restart"}]
            return out
        out["messages"].append(self.table["messages"]["no_match"])
        return self.ask_areas(self.table["body_areas"], out, "Or choose a body area:")
