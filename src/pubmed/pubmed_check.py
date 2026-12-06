"""Steps 3 and 4 of the PubMed pipeline: check every extracted relation in code, then merge.

Checks (in this order; the first failure is the recorded reason):
    bad_relation        relation type is not one of the four allowed
    sentence_not_found  the quoted sentence is not in the title or abstract (after normalisation)
    off_target          the outcome is not the target disease
    sentence_off_target the quoted sentence does not name the target disease (the model put COPD in the
                        outcome field, but the evidence is about something else, e.g. "respiratory diseases")
    self_loop           the cause is the target disease itself
    unmapped_cause      the cause matches no known node (logged for the synonym list, never guessed)
    cause_not_in_sentence  the quoted sentence never names the cause (none of its node's names, after
                        expanding abbreviations): the model attached the cause to the wrong evidence
Kept relations are merged into one link per (cause node, relation, disease) that counts distinct PMIDs.

    python src/pubmed/pubmed_check.py --disease J44 --model openai/gpt-oss-120b
"""
import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pubmed_common as pc

STRONG_DESIGNS = {"cohort", "meta_analysis", "randomized_trial", "mendelian_randomization"}
PUBTYPE_DESIGNS = {"meta-analysis": "meta_analysis", "systematic review": "meta_analysis",
                   "randomized controlled trial": "randomized_trial", "review": "review"}


def _words(text):
    """Space-padded word string for whole-word matching. A dot survives only inside a number (pm2.5)."""
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", pc.normalise(text))
    return f" {re.sub(r'[^a-z0-9.+/-]+', ' ', text)} "


class Mapper:
    """Maps free-text names to node ids: the longest whole-word alias wins.

    On a tie, a curated alias (priority 1: reviewed nodes and synonyms.json) beats a plain
    Jensen diagnosis name (priority 0); a tie that is still open stays unmapped."""

    def __init__(self, aliases, patterns=()):
        self.patterns = [(p["id"], re.compile(p["regex"])) for p in patterns]
        self.aliases = {}
        for item in aliases:
            node_id, name, priority = item if len(item) == 3 else (*item, 1)
            key = _words(name).strip()
            if key:
                ids = self.aliases.setdefault(key, {})
                ids[node_id] = max(priority, ids.get(node_id, 0))
        self.names = {}

    @classmethod
    def load(cls, root=pc.ROOT):
        pairs, names = [], {}
        reviewed = pc.load_json(root / "ressources" / "evidence" / "reviewed_links.json")
        synonyms = pc.load_json(root / "ressources" / "pubmed" / "synonyms.json")
        for node in reviewed["nodes"] + synonyms["nodes"]:
            names[node["id"]] = node["name"]
            for name in [node["name"]] + node.get("aliases", []):
                pairs.append((node["id"], name))
        for node_id, extra in synonyms.get("extra_aliases", {}).items():
            pairs.extend((node_id, name) for name in extra)
        diagnoses = {}
        with (root / "data" / "extracted" / "diagnoses.csv").open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                diagnoses[row["code"]] = row["name"]
                names[f"DX:{row['code']}"] = row["name"]
                pairs.append((f"DX:{row['code']}", row["name"], 0))
        for code, extra in synonyms.get("diagnosis_aliases", {}).items():
            if code in diagnoses:
                pairs.extend((f"DX:{code}", name) for name in extra)
        mapper = cls(pairs, synonyms.get("patterns", []))
        mapper.names = names
        return mapper

    def names_in(self, node_id, text):
        """Does the text name this node (any alias, or its fallback pattern)?"""
        words = _words(text)
        if any(f" {alias} " in words for alias, ids in self.aliases.items() if node_id in ids):
            return True
        return any(rx.search(words) for pid, rx in self.patterns if pid == node_id)

    def map(self, text):
        words = _words(text)
        best, best_len = {}, 0
        for alias, ids in self.aliases.items():
            if f" {alias} " in words:
                if len(alias) > best_len:
                    best, best_len = dict(ids), len(alias)
                elif len(alias) == best_len:
                    for node_id, priority in ids.items():
                        best[node_id] = max(priority, best.get(node_id, 0))
        if not best:
            # Fallback rules (e.g. gene variants), only when no alias matched at all.
            return next((node_id for node_id, rx in self.patterns if rx.search(words)), None)
        top = max(best.values())
        winners = [node_id for node_id, priority in best.items() if priority == top]
        return winners[0] if len(winners) == 1 else None


_ABBR = re.compile(r"\(([A-Z][A-Za-z0-9-]{1,9})\)")


def abbreviations(text):
    """Abbreviations defined in the abstract as 'long form (ABBR)'. The long form is taken as the
    words just before the bracket, as many as the abbreviation has letters (e.g. 'periodontal
    disease (PD)', 'prior pulmonary tuberculosis (PTB)')."""
    found = {}
    for match in _ABBR.finditer(text or ""):
        abbr = match.group(1)
        letters = sum(ch.isupper() for ch in abbr) or len(abbr)
        words = re.findall(r"[A-Za-z0-9'-]+", text[:match.start()])[-letters:]
        if words:
            found.setdefault(abbr, " ".join(words))
    return found


def expand(cause, abstract):
    """Replace abbreviations in a cause with the long form the abstract defines for them."""
    table = abbreviations(pc.full_text(abstract)) if abstract else {}
    for abbr, long_form in table.items():
        cause = re.sub(rf"\b{re.escape(abbr)}\b", long_form, cause)
    return cause


def on_target(outcome, entry):
    words = _words(outcome)
    return any(f" {_words(term).strip()} " in words for term in entry.get("outcome_terms", []))


def design_of(relation, abstract):
    design = pc.normalise(relation.get("study_design", "")).replace("-", "_").replace(" ", "_")
    if design in pc.DESIGNS and design != "other":
        return design
    for pubtype in abstract.get("publication_types", []):
        if pc.normalise(pubtype) in PUBTYPE_DESIGNS:
            return PUBTYPE_DESIGNS[pc.normalise(pubtype)]
    return "other"


def decide(relation, abstract, entry, mapper):
    """One relation -> (reason, cause_id). reason is 'kept' or the first failed check."""
    if relation.get("relation") not in pc.RELATIONS:
        return "bad_relation", None
    sentence = pc.normalise(relation.get("sentence", "")).rstrip(" .;:,")
    if len(sentence) < 15 or sentence not in pc.normalise(pc.full_text(abstract)):
        return "sentence_not_found", None
    if not on_target(relation.get("outcome", ""), entry):
        return "off_target", None
    if not on_target(expand(relation.get("sentence", ""), abstract), entry):
        return "sentence_off_target", None
    cause_id = mapper.map(relation.get("cause", "")) or mapper.map(expand(relation.get("cause", ""), abstract))
    # "Parental COPD" maps to family history and is kept; a cause that IS the disease is not.
    if cause_id == f"DX:{entry['code']}" or (cause_id is None and on_target(relation.get("cause", ""), entry)):
        return "self_loop", cause_id
    if cause_id is None:
        return "unmapped_cause", None
    if not mapper.names_in(cause_id, expand(relation.get("sentence", ""), abstract)):
        return "cause_not_in_sentence", cause_id
    return "kept", cause_id


def confidence(papers, designs):
    if papers >= 5 and STRONG_DESIGNS & set(designs):
        return "high"
    if papers >= 2:
        return "medium"
    return "low"


def check(code, read_rows, abstracts, mapper, entry=None):
    entry = entry or pc.disease(code)
    by_pmid = {a["pmid"]: a for a in abstracts}
    decisions, unmapped, training = [], Counter(), []
    reasons = Counter()
    groups = defaultdict(lambda: {"pmids": set(), "design_by_pmid": {}, "examples": [], "cause_texts": Counter()})
    skipped = {"read_error": 0, "no_abstract": 0}
    for row in read_rows:
        if row.get("error"):
            skipped["read_error"] += 1
            continue
        abstract = by_pmid.get(row["pmid"])
        if abstract is None:
            skipped["no_abstract"] += 1
            continue
        kept_here = []
        for relation in row.get("relations", []):
            reason, cause_id = decide(relation, abstract, entry, mapper)
            reasons[reason] += 1
            decisions.append({"pmid": row["pmid"], "cause": relation.get("cause"), "relation": relation.get("relation"),
                              "outcome": relation.get("outcome"), "cause_id": cause_id, "decision": reason})
            if reason == "unmapped_cause":
                unmapped[pc.normalise(relation.get("cause", ""))] += 1
            if reason != "kept":
                continue
            design = design_of(relation, abstract)
            group = groups[(cause_id, relation["relation"])]
            group["pmids"].add(row["pmid"])
            group["design_by_pmid"].setdefault(row["pmid"], design)
            group["cause_texts"][relation["cause"]] += 1
            if len(group["examples"]) < 3 and row["pmid"] not in {e["pmid"] for e in group["examples"]}:
                group["examples"].append({"pmid": row["pmid"], "sentence": relation["sentence"]})
            kept_here.append({k: relation[k] for k in ("cause", "relation", "outcome", "sentence")} | {"study_design": design})
        training.append({"pmid": row["pmid"], "code": code, "relations": kept_here})
    links = []
    for (cause_id, relation), group in groups.items():
        designs = dict(Counter(group["design_by_pmid"].values()).most_common())
        links.append({"cause_id": cause_id, "cause_name": mapper.names.get(cause_id, cause_id), "relation": relation,
                      "disease": code, "papers": len(group["pmids"]), "pmids": sorted(group["pmids"]),
                      "designs": designs, "confidence": confidence(len(group["pmids"]), designs),
                      "cause_texts": [t for t, _ in group["cause_texts"].most_common(5)],
                      "examples": group["examples"], "status": "automatic"})
    links.sort(key=lambda l: (-l["papers"], l["cause_name"]))
    summary = {"disease": code, "abstracts_read": len(read_rows) - skipped["read_error"], **skipped,
               "relations": sum(reasons.values()), "decisions": dict(reasons), "links": len(links)}
    return {"summary": summary, "links": links, "unmapped": unmapped.most_common(), "decisions": decisions}, training


def run(code, model, read_from=None):
    source = read_from or code
    rows = pc.read_jsonl(pc.read_path(source, model))
    if not rows:
        raise SystemExit(f"No reader output at {pc.read_path(source, model)}")
    result, training = check(code, rows, pc.read_jsonl(pc.abstracts_path(source)), Mapper.load())
    result["summary"].update(model=model, prompt_versions=sorted({r.get("prompt_version", "?") for r in rows}))
    if read_from:
        result["summary"]["read_from"] = read_from
    out = pc.DATA / "checked" / code / f"{pc.slug(model)}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    pc.write_jsonl(pc.DATA / "training" / code / f"{pc.slug(model)}.jsonl", training)
    return result, out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--disease", required=True)
    parser.add_argument("--model", required=True, help="Model name used by the reader (selects its output file).")
    parser.add_argument("--read-from", help="Check against another disease's abstracts and reader output, without re-reading "
                                            "(e.g. --disease I21 --read-from I25: heart-attack relations found while reading for I25).")
    args = parser.parse_args(argv)
    result, out = run(args.disease, args.model, args.read_from)
    print(json.dumps(result["summary"], indent=2))
    print(f"\nTop links ({len(result['links'])}):")
    for link in result["links"][:15]:
        print(f"  {link['papers']:>3} papers  {link['confidence']:<6}  {link['cause_name']} -> {link['relation']} -> {args.disease}")
    if result["unmapped"]:
        print("\nUnmapped names to review (add to ressources/pubmed/synonyms.json):")
        for name, n in result["unmapped"][:20]:
            print(f"  {n:>3}  {name}")
    print(f"\nWritten: {out.relative_to(pc.ROOT)}")


if __name__ == "__main__":
    main()
