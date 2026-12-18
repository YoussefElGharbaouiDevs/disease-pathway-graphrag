"""Shared paths, settings and text helpers for the PubMed pipeline.

Where things live:
    ressources/pubmed/diseases.json        diseases and their PubMed searches (tracked)
    ressources/pubmed/synonyms.json        names that extracted causes map to (tracked)
    ressources/pubmed/reader_prompt.md     the reader prompt; first line is its version (tracked)
    ressources/pubmed/testset/             hand labels for the test set (tracked)
    .local/pubmed/abstracts/<code>.jsonl   fetched abstracts (git-ignored: publisher text is not redistributed)
    data/pubmed/read/<code>/<model>.jsonl  reader output, one line per abstract (tracked)
    data/pubmed/checked/<code>/<model>.json  check decisions and merged links (tracked)
    data/pubmed/training/<code>/<model>.jsonl  training targets: PMID -> checked relations (tracked, no abstract text)
"""
import hashlib
import tempfile
import json
import os
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RES = ROOT / "ressources" / "pubmed"
LOCAL = ROOT / ".local" / "pubmed"
DATA = ROOT / "data" / "pubmed"

RELATIONS = ("increases_risk", "associated_with", "protective", "proposed_mechanism")
DESIGNS = ("cohort", "case_control", "cross_sectional", "meta_analysis", "randomized_trial",
           "mendelian_randomization", "review", "other")

_QUOTES = {"‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'", "`": "'",
           "“": '"', "”": '"', "„": '"', "″": '"'}
_QUOTES.update({"\u2a7d": "\u2264", "\u2a7e": "\u2265"})   # slanted <= and >= used by some journals
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−﹘﹣－"), "-")


def normalise(text):
    """Lower case, unified quotes and dashes, single spaces. Used for every text comparison."""
    text = unicodedata.normalize("NFKC", text or "")
    text = "".join(_QUOTES.get(c, c) for c in text).translate(_DASHES)
    return re.sub(r"\s+", " ", text).strip().lower()


def slug(text):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-") or "model"


def read_env(keys, root=ROOT):
    """Read selected keys from .env, then the environment. Values are never printed."""
    values = {}
    path = Path(root) / ".env"
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                if key.strip() in keys:
                    values[key.strip()] = value.strip().strip('"').strip("'")
    for key in keys:
        if os.environ.get(key):
            values[key] = os.environ[key]
    return values


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def digest(data):
    payload = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def atomic_text(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        temp.write_text(text, encoding="utf-8", newline="\n")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def write_jsonl(path, rows):
    atomic_text(path, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))


def write_json(path, data):
    atomic_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def load_diseases(path=RES / "diseases.json"):
    data = load_json(path)
    return {d["code"]: d for d in data["diseases"]}, data.get("search_template", "")


def disease(code, path=RES / "diseases.json"):
    diseases, template = load_diseases(path)
    if code not in diseases:
        raise SystemExit(f"Unknown disease {code!r}; known: {', '.join(sorted(diseases))}")
    entry = dict(diseases[code])
    entry["search"] = entry.get("search") or template.replace("{heading}", entry["mesh_heading"])
    if entry.get("search_extra"):
        entry["search"] = f"{entry['search']} {entry['search_extra']}"
    return entry


def abstracts_path(code):
    return LOCAL / "abstracts" / f"{code}.jsonl"


def read_path(code, model):
    return DATA / "read" / code / f"{slug(model)}.jsonl"


def full_text(abstract):
    """Title and abstract together: the text a quoted sentence must come from."""
    return f"{abstract.get('title', '')}\n{abstract.get('abstract', '')}"
