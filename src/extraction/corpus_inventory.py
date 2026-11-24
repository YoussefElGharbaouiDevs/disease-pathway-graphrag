"""Derive per-stage processing state for every registered source from actual artifacts.

The register's single overloaded `processing_status` is replaced by a `processing`
object with one entry per stage. Values come from manifests and indexes on disk, not
from documentation. Neo4j state is read from the saved verified import report; this
script never connects to the database.

    python src/extraction/corpus_inventory.py              # report only
    python src/extraction/corpus_inventory.py --write      # update register + inventory
"""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parents[2]
REGISTER = "ressources/sources.json"
INVENTORY = "ressources/corpus_inventory.json"
INVENTORY_VERSION = 1
REMOVED_FIELDS = ("processing_status", "extracted_pdf_pages", "evidence_processing")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def page_extraction(root):
    manifest = read_json(root / "data/extracted/paper_extraction_manifest.json")
    passages = root / "data/extracted/paper_passages.jsonl"
    if not manifest or not passages.is_file() or sha(passages) != manifest["output_sha256"]:
        return {}, None
    return {s["source_id"]: s for s in manifest["sources"]}, manifest


def structured_indexes(root):
    """Every SQLite index with a manifest under data/extracted; empty files are reported, not used."""
    found = {}
    for path in sorted((root / "data/extracted").glob("*.sqlite")):
        relative = path.relative_to(root).as_posix()
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                row = db.execute("SELECT value FROM metadata WHERE key='manifest'").fetchone()
                chunks = db.execute("SELECT count(*) FROM chunks").fetchone()[0]
        except sqlite3.DatabaseError:
            row, chunks = None, 0
        if not row:
            found[relative] = {"usable": False, "reason": "no manifest or tables (empty/temporary file)"}
            continue
        manifest = json.loads(row[0])
        found[relative] = {
            "usable": True, "method": manifest.get("method", "structure windows"),
            "size_words": manifest.get("size_words"), "overlap_words": manifest.get("overlap_words"),
            "eligibility_profile": manifest.get("eligibility_profile", "unrecorded (built before profiles)"),
            "corrections_sha256": manifest.get("corrections_sha256"),
            "builder_sha256": manifest.get("builder_sha256"),
            "chunks": chunks, "file_sha256": sha(path),
            "status": manifest.get("status", "unlabelled"),
            "sources": {s["source_id"]: manifest["counts"][s["source_id"]]["pages"] for s in manifest["sources"]},
        }
        if manifest.get("supersedes"):
            found[relative]["supersedes"] = manifest["supersedes"]
    final = read_json(root / "evaluation/v1_2/final_configuration.json")
    selected = final["retrieval_configuration"]["index"] if final and final.get("locked") else None
    for name, info in found.items():
        if name == selected:
            info["status"] = "selected_locked_configuration"
        later = [other for other, o in found.items() if o.get("supersedes", "").split(" ")[0] == name]
        if later:
            info["status"] = "superseded"
            info["superseded_by"] = later
    return found


def neo4j_paper_import(root):
    report = read_json(root / "data/reviewed/paper_evidence_import_report.json")
    passages = root / "data/extracted/paper_passages.jsonl"
    if not report or report.get("status") != "imported_and_verified" or not passages.is_file():
        return {}, report
    pages = Counter(json.loads(line)["source_id"] for line in passages.read_text(encoding="utf-8").splitlines())
    if sum(pages.values()) != report["passage_count"]:
        return {}, report  # The saved page file no longer matches what was imported.
    return dict(pages), report


def claim_counts(root):
    path = root / "data/reviewed/paper_claims.jsonl"
    if not path.is_file():
        return Counter()
    return Counter(json.loads(line)["source_id"] for line in path.read_text(encoding="utf-8").splitlines())


def derive(root=ROOT):
    root = Path(root)
    register = read_json(root / REGISTER)
    pages, page_manifest = page_extraction(root)
    indexes = structured_indexes(root)
    imported, import_report = neo4j_paper_import(root)
    claims = claim_counts(root)
    states = {}
    for source in register["sources"]:
        sid = source["source_id"]
        cache = read_json(root / ".local/structured_papers" / f"{sid}.json")
        structured_ok = bool(cache) and cache.get("sha256") == source.get("sha256")
        states[sid] = {
            "page_extraction": {"state": "done", "pages": pages[sid]["pages"]}
                               if sid in pages and pages[sid]["sha256"] == source.get("sha256")
                               else {"state": "not_done"},
            "structured_extraction": {"state": "done", "pages": cache["pages"], "parser_version": cache["parser_version"]}
                                     if structured_ok else {"state": "not_done"},
            "structured_index": sorted(name for name, info in indexes.items()
                                       if info["usable"] and sid in info["sources"]),
            "neo4j_import": {"state": "pages_imported", "pages": imported[sid]} if sid in imported
                            else {"state": "not_imported"},
            "claim_review": {"checked_claims": claims.get(sid, 0),
                             "review": "assistant_checked_clinical_unreviewed" if claims.get(sid) else "none"},
        }
    jensen = read_json(root / "data/extracted/jensen_extraction_manifest.json")
    jensen_import = read_json(root / "data/reviewed/neo4j_import_report.json")
    supplement_state = {
        "extraction": jensen["status"] if jensen else "not_done",
        "neo4j_import": "imported_and_verified" if jensen_import and jensen_import.get("status") == "imported_and_verified"
                        else "not_imported",
    }
    return register, states, supplement_state, indexes, page_manifest, import_report


def updated_register(register, states, supplement_state):
    """Replace overloaded status fields in place, keeping each entry's key order."""
    result = dict(register)
    sources = []
    for source in register["sources"]:
        entry = {}
        for key, value in source.items():
            if key == "processing_status":
                entry["processing"] = states[source["source_id"]]
            elif key not in REMOVED_FIELDS and key != "processing":
                entry[key] = value
        entry.setdefault("processing", states[source["source_id"]])
        sources.append(entry)
    result["sources"] = sources
    result["supplements"] = [{**{k: v for k, v in s.items() if k != "processing_status"},
                              "processing": supplement_state} for s in register.get("supplements", [])]
    return result


def inventory(register_sha, states, indexes, page_manifest, import_report, register):
    statuses = {s["source_id"]: s["status"] for s in register["sources"]}
    def members(predicate):
        return sorted(sid for sid, state in states.items() if predicate(state))
    page_sources = members(lambda s: s["page_extraction"]["state"] == "done")
    imported = members(lambda s: s["neo4j_import"]["state"] == "pages_imported")
    return {
        "inventory_version": INVENTORY_VERSION,
        "register": REGISTER, "register_sha256": register_sha,
        "basis": "Derived from on-disk manifests and indexes. Neo4j contents come from the saved verified "
                 "import report, not a live database query.",
        "register_statuses": statuses,
        "page_text_extraction": {"sources": page_sources,
                                 "pages": sum(states[s]["page_extraction"]["pages"] for s in page_sources),
                                 "profile": (page_manifest or {}).get("eligibility_profile",
                                             "unrecorded (extracted before profiles; available-only rule)")},
        "neo4j_paper_import": {"sources": imported,
                               "pages": sum(states[s]["neo4j_import"]["pages"] for s in imported),
                               "claims": (import_report or {}).get("claim_count"),
                               "imported_at_utc": (import_report or {}).get("imported_at_utc")},
        "structured_extraction": {"sources": members(lambda s: s["structured_extraction"]["state"] == "done"),
                                  "pages": sum(s["structured_extraction"].get("pages", 0) for s in states.values())},
        "structured_indexes": {name: {**info, "page_total": sum(info["sources"].values())} if info["usable"] else info
                               for name, info in indexes.items()},
        "claim_review": {sid: s["claim_review"]["checked_claims"] for sid, s in states.items()
                         if s["claim_review"]["checked_claims"]},
    }


def dump(value):
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def main(root=ROOT, write=False):
    root = Path(root)
    register, states, supplement_state, indexes, page_manifest, import_report = derive(root)
    new_register = updated_register(register, states, supplement_state)
    text = dump(new_register)
    if write:
        (root / REGISTER).write_bytes(text.encode("utf-8"))
    result = inventory(hashlib.sha256(text.encode("utf-8")).hexdigest(), states, indexes,
                       page_manifest, import_report, new_register)
    if write:
        (root / INVENTORY).write_bytes(dump(result).encode("utf-8"))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="Update the register and write the inventory file.")
    print(dump(main(write=parser.parse_args().write)), end="")
