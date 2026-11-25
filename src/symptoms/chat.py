"""Step 5b: the chat panel's conversation logic (docs/product_decisions.md sections 2-5).

No language model takes part in the conversation. Every reply comes from the reviewed symptom lookup
(ressources/symptoms/symptom_lookup.json), the graph's diagnosis list and the reviewed paper links:

1. Every message is checked for red flags first; a match shows the care message before anything else.
2. A diagnosis name, code or known alias opens that diagnosis. Lay words, or an entry with several
   diagnoses, ask one question with choices.
3. Symptoms go body area -> part -> a list the user picks from: at most two clarifying rounds, and the
   chat never says which diagnosis is likely.
4. With a diagnosis open, follow-up text is matched to graph nodes (factor names and aliases) and answered
   only from that diagnosis's reviewed links, with citations; otherwise it says the papers do not link it.

respond() is stateless: the browser sends back the state it received.
"""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
for folder in ("src/symptoms", "src/graph"):
    if str(ROOT / folder) not in sys.path:
        sys.path.insert(0, str(ROOT / folder))
import lookup
import import_links

LIST_LIMIT = 8
# Plain names for the suggestion buttons; the official ICD-10 name stays on the diagnosis page.
SHORT_NAMES = {"J44": "COPD", "E11": "Type 2 diabetes", "I25": "Chronic ischaemic heart disease",
               "I63": "Stroke (cerebral infarction)", "I50": "Heart failure", "C50": "Breast cancer"}
# Known aliases for diagnoses the explorer already accepts (kept in step with answer.ALIASES by a test).
EXTRA_ALIASES = {"chronic kidney disease": "N18", "ckd": "N18", "atherosclerosis": "I70", "carpal tunnel syndrome": "G56",
                 "dyspepsia": "K30", "cholelithiasis": "K80", "pneumonia": "J18", "mafld": "K76",
                 "fatty liver disease": "K76", "type 2 diabetes": "E11", "type ii diabetes": "E11"}


class Chat:
    def __init__(self, table=None, diagnoses=None, links=None):
        self.table = table or lookup.load()
        self.dx = diagnoses or lookup.graph_diagnoses()
        self.links = links or import_links.load()
        self.nodes = {n["id"]: n for n in self.links["nodes"]}
        self.claims = None

    def suggestions(self):
        """Always-visible buttons: the featured diagnoses (at least two reviewed explanatory claims), best covered first."""
        if not hasattr(self, "_suggestions"):
            sys.path.insert(0, str(ROOT / "src/evaluation"))
            from run_explanations import featured, load_claims
            self._suggestions = [{"label": SHORT_NAMES.get(code, self.dx[code]["name"]), "code": code,
                                  "value": "dx:" + code} for code, _, _ in featured(load_claims(), set(self.dx))]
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

    def follow_up(self, code, text, out):
        """Answer from reviewed links that end at `code` and involve a node the text names.

        Returns ("answered", out), ("unlinked", message) when a node is named but not linked, or (None, None)."""
        mentioned = [n for n in self.links["nodes"]
                     if any(lookup.matches(w, text) for w in [n["name"]] + n.get("aliases", []))]
        if not mentioned:
            return None, None
        ids = {n["id"] for n in mentioned}
        hits = [l for l in self.links["links"] if l["link_id"] in import_links.links_for(self.links, code)
                and ids & set(l["from"] + l.get("via", []))]
        names = ", ".join(n["name"] for n in mentioned)
        if not hits:
            return "unlinked", (f"The reviewed links in the indexed papers do not connect {names} to "
                                f"{self.dx[code]['name']}. Missing evidence here is not evidence against a relationship.")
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
