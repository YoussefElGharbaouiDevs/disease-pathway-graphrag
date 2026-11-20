"""Build a local structure-aware paper search index, independently of Neo4j."""
import argparse
import copy
from contextlib import closing
import hashlib
import html
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src/extraction"))
from extract_structured_papers import extract, load_sources, PARSER_VERSION
from eligibility import PROFILES
from benchmark_chunks import chunks as word_windows

INDEX = ROOT / "data/extracted/paper_index.sqlite"
REFERENCES = {"references", "literature cited", "bibliography", "references and notes"}
BACKMATTER = re.compile(r"^(acknowledg|author contribution|competing interest|additional information|"
                        r"funding|conflict of interest|publisher.s note|data availability|"
                        r"availability of data|ethics|consent|supplementary information)", re.I)


def plain(text):
    text = re.sub(r"</?(?:sup|sub|br|u|mark|b|i|em|strong)\b[^>]*>", " ", text)
    text = html.unescape(text).replace("\u00ad", "")
    return re.sub(r"\s+", " ", text.replace("**", "").replace("__", "")).strip()


def normalized(text):
    return "".join(re.findall(r"[a-z0-9]+", plain(text).lower()))


def label(text):
    return plain(text).strip("# *:.").lower()


def prepare(source, raw, corrections):
    reviewed_sha = corrections.get(source["source_id"], {}).get("$source_sha256")
    if reviewed_sha and reviewed_sha != source["sha256"]:
        raise ValueError(f"Reviewed source changed: {source['source_id']}")
    elements = copy.deepcopy(raw["elements"])
    by_id = {e["id"]: e for e in elements}
    ref_mode = False
    section = ""
    reference_headings = []
    for element in elements:
        original = element["text"]
        fix = corrections.get(source["source_id"], {}).get(element["id"])
        if fix:
            expected = hashlib.sha256(original.encode()).hexdigest()
            if expected != fix["original_sha256"]:
                raise ValueError(f"Stale reviewed correction: {source['source_id']}:{element['id']}")
            element["text"] = fix.get("text", original)
            element["correction_note"] = fix["note"]
        text = element["text"]
        name = label(text)
        kind = element["boxclass"]
        if name in REFERENCES or re.match(r"^- references\s+\d+[. ]", name):
            ref_mode = True
            reference_headings.append(element["id"])
        elif ref_mode and kind == "section-header" and BACKMATTER.match(name):
            ref_mode = False
        if kind == "section-header":
            section = plain(text).lstrip("# ")
        element["section"] = section
        element["role"] = kind
        if element["is_header_footer"]:
            element["role"] = "header_footer"
        elif ref_mode:
            element["role"] = "reference"
        elif BACKMATTER.match(section):
            element["role"] = "backmatter"
        if fix and fix.get("role"):
            element["role"] = fix["role"]
        element["quality_flags"] = []
        if "\ufffd" in text or "\ufffe" in text:
            element["quality_flags"].append("unresolved_glyph")
        element["source_id"] = source["source_id"]
        element["page_rotation_degrees"] = raw.get("rotations", {}).get(str(element["page"]), 0)
        element["element_id"] = source["source_id"] + ":" + element["id"]
    if not reference_headings:
        raise ValueError(f"Bibliography boundary needs review: {source['source_id']}")
    assets = []
    for kind, records in (("table", raw["tables"]), ("figure", raw["figures"])):
        for record in records:
            asset = copy.deepcopy(record)
            asset["kind"] = kind
            asset["asset_id"] = source["source_id"] + ":" + asset["id"]
            asset["element_ids"] = [asset["element_id"]]
            # Some publishers place captions below a table or label a forest
            # plot as a figure even when its numeric part is detected as a table.
            candidates = []
            for candidate in elements:
                title = plain(candidate["text"]).lstrip("#*_ ")
                if not re.match(r"^(?:Table|Figure|Fig\.?)(?:\s+\d+)?\s*[:.| ]", title):
                    continue
                if candidate["page"] != asset["page"]:
                    continue
                if candidate["boxclass"] != "caption" and not candidate["text"].startswith("**"):
                    continue
                x0, y0, x1, y1 = candidate["bbox"]
                ax0, ay0, ax1, ay1 = asset["bbox"]
                overlap = min(x1, ax1) - max(x0, ax0)
                distance = max(y0 - ay1, ay0 - y1, 0)
                if overlap > 0.5 * min(x1-x0, ax1-ax0) and distance < 90:
                    candidates.append((distance, candidate["id"]))
            caption_id = min(candidates)[1] if candidates else asset.get("caption_element_id")
            asset["caption_element_id"] = caption_id
            if caption_id:
                asset["caption"] = by_id[caption_id]["text"]
                asset["element_ids"].append(caption_id)
                caption_name = plain(asset["caption"]).lstrip("#*_ ")
                if re.match(r"^(Figure|Fig\.?)[ .]", caption_name):
                    asset["kind"] = "figure"
            # Preserve nearby explanatory text with its original role and coordinates.
            # Adjacency is recorded explicitly, without guessing a footnote's meaning.
            if kind == "table":
                index = next(i for i, e in enumerate(elements) if e["id"] == asset["element_id"])
                for candidate in elements[index + 1:index + 3]:
                    x0, y0, x1, y1 = candidate["bbox"]
                    ax0, ay0, ax1, ay1 = asset["bbox"]
                    if (candidate["page"] == asset["page"]
                            and candidate["role"] in ("text", "footnote")
                            and 0 <= y0 - ay1 < 22 and abs(x0 - ax0) < 25
                            and len(candidate["text"].split()) < 200):
                        asset.setdefault("adjacent_context_ids", []).append(candidate["id"])
                        asset["element_ids"].append(candidate["id"])
            asset["element_ids"] = list(dict.fromkeys(asset["element_ids"]))
            assets.append(asset)
    # Reviewed continuations retain every source rectangle and table fragment.
    # They are retrieved together so later rows retain the original headers.
    for group in corrections.get(source["source_id"], {}).get("$groups", []):
        parts = [a for a in assets if a["id"] in group["asset_ids"]]
        if len(parts) != len(group["asset_ids"]):
            raise ValueError(f"Missing reviewed asset group in {source['source_id']}")
        combined = dict(parts[0], id=group["id"], asset_id=source["source_id"]+":"+group["id"],
                        kind=group.get("kind", parts[0]["kind"]), parts=parts, label=group["label"],
                        element_ids=list(dict.fromkeys([i for a in parts for i in a["element_ids"]]
                                                       + group.get("context_ids", []))))
        assets = [a for a in assets if a not in parts] + [combined]
    for asset in assets:
        for key in asset["element_ids"]:
            by_id[key].setdefault("asset_ids", []).append(asset["asset_id"])
    return elements, assets


def make_chunks(source, elements, assets, size=640):
    result = []
    by_id = {e["id"]: e for e in elements}
    excluded = {"header_footer", "reference", "backmatter"}
    used = set()
    for asset in assets:
        members = [by_id[i] for i in asset["element_ids"] if by_id[i]["role"] not in excluded]
        # Figure pixels are retained by source page and rectangle. Only captions
        # enter text search; axis labels alone do not describe a plotted result.
        members = [e for e in members if e["role"] not in ("picture", "formula")]
        if not members:
            continue
        used.update(e["id"] for e in members)
        members.sort(key=lambda e: (e["page"], e["box"]))
        result.append(record_chunk(source, members, asset["kind"], asset_id=asset["asset_id"]))
    group = []
    def flush():
        if not group:
            return
        joined = "\n\n".join(e["text"] for e in group)
        ranges, offset = [], 0
        for e in group:
            ranges.append((e, offset, offset + len(e["text"])))
            offset += len(e["text"]) + 2
        for window in word_windows({"text": joined, "passage_id": source["source_id"]}, size, size // 5, True):
            spans = []
            for e, start, end in ranges:
                left, right = max(start, window.start), min(end, window.end)
                if left < right:
                    spans.append(dict(element_id=e["element_id"], start=left-start, end=right-start))
            chunk = record_chunk(source, [e for e, start, end in ranges
                                         if max(start, window.start) < min(end, window.end)], "prose")
            chunk["text"] = joined[window.start:window.end]
            chunk["spans"] = spans
            result.append(chunk)
        group.clear()
    for e in elements:
        if e["role"] in excluded or e["id"] in used or e["role"] in ("picture", "formula"):
            flush()
            continue
        if not e["text"].strip():
            continue
        if group and group[-1]["section"] != e["section"]:
            flush()
        if e["role"] in ("table", "caption", "footnote"):
            flush()
            result.append(record_chunk(source, [e], e["role"]))
        else:
            group.append(e)
    flush()
    unique = {}
    for chunk in result:
        identity = json.dumps([chunk["source_sha256"], chunk["kind"], chunk["spans"], chunk["text"]], sort_keys=True)
        chunk["chunk_id"] = source["source_id"] + ":" + hashlib.sha256(identity.encode()).hexdigest()[:20]
        chunk["word_count"] = len(chunk["text"].split())
        if chunk["chunk_id"] in unique:
            unique[chunk["chunk_id"]]["asset_ids"].extend(chunk["asset_ids"])
        else:
            unique[chunk["chunk_id"]] = chunk
    return list(unique.values())


def record_chunk(source, elements, kind, asset_id=None):
    return dict(source_id=source["source_id"], source_file=source["file"], source_sha256=source["sha256"],
                title=source["title"], doi=source.get("doi", ""), kind=kind,
                asset_ids=[asset_id] if asset_id else [],
                pages=sorted({e["page"] for e in elements}), section=elements[0]["section"],
                text="\n\n".join(e["text"] for e in elements),
                spans=[dict(element_id=e["element_id"], start=0, end=len(e["text"])) for e in elements],
                quality_flags=sorted({f for e in elements for f in e["quality_flags"]}))


def corpus(root=ROOT, *, profile):
    sources, missing = load_sources(root, profile=profile)
    path = root / "ressources/evidence/structure_corrections.json"
    corrections = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    records = []
    for source in sources:
        raw = extract(source, root)
        elements, assets = prepare(source, raw, corrections)
        records.append((source, raw, elements, assets))
    return records, missing


def create_database(path, records, size, missing, profile=None):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("CREATE TABLE elements (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        db.execute("CREATE TABLE assets (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        db.execute("CREATE TABLE chunks (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        db.execute("CREATE VIRTUAL TABLE search USING fts5(chunk_id UNINDEXED, text)")
        counts = {}
        for source, raw, elements, assets in records:
            chunks = make_chunks(source, elements, assets, size)
            lookup = {e["element_id"]: e for e in elements}
            for chunk in chunks:
                for span in chunk["spans"]:
                    e = lookup[span["element_id"]]
                    assert 0 <= span["start"] < span["end"] <= len(e["text"])
                    assert e["role"] not in ("reference", "header_footer", "backmatter", "picture", "formula")
                db.execute("INSERT INTO chunks VALUES (?,?)", (chunk["chunk_id"], json.dumps(chunk, ensure_ascii=False)))
                db.execute("INSERT INTO search VALUES (?,?)", (chunk["chunk_id"], plain(chunk["text"])))
            db.executemany("INSERT INTO elements VALUES (?,?)",
                           [(e["element_id"], json.dumps(e, ensure_ascii=False)) for e in elements])
            db.executemany("INSERT INTO assets VALUES (?,?)",
                           [(a["asset_id"], json.dumps(a, ensure_ascii=False)) for a in assets])
            counts[source["source_id"]] = dict(pages=raw["pages"], chunks=len(chunks),
                                               tables=len(raw["tables"]), figures=len(raw["figures"]),
                                               references=sum(e["role"] == "reference" for e in elements),
                                               glyph_flags=sum(bool(e["quality_flags"]) for e in elements))
        manifest = dict(schema_version=1, parser_version=PARSER_VERSION, size_words=size,
                        eligibility_profile=profile,
                        overlap_words=size//5, sources=[s for s, _, _, _ in records],
                        unavailable_sources=missing, counts=counts,
                        retriever="SQLite FTS5 BM25", clinical_review_status="not_reviewed")
        db.execute("INSERT INTO metadata VALUES ('manifest',?)", (json.dumps(manifest, ensure_ascii=False),))
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    return manifest


def build(size, root=ROOT, *, profile, target=None):
    """Publish a complete index atomically. Never overwrites a different target than requested."""
    if size <= 0:
        raise ValueError("Chunk size must be positive.")
    records, missing = corpus(root, profile=profile)
    target = Path(target) if target is not None else root / "data/extracted/paper_index.sqlite"
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".sqlite", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        manifest = create_database(temporary, records, size, missing, profile)
        corrections = root / "ressources/evidence/structure_corrections.json"
        manifest["corrections_sha256"] = hashlib.sha256(corrections.read_bytes()).hexdigest() if corrections.exists() else None
        manifest["builder_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        with closing(sqlite3.connect(temporary)) as db, db:
            db.execute("UPDATE metadata SET value=? WHERE key='manifest'", (json.dumps(manifest, ensure_ascii=False),))
        # One atomic replacement publishes the complete index.
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, default=640, help="Prose window in words; tables remain intact.")
    parser.add_argument("--profile", required=True, choices=sorted(PROFILES))
    parser.add_argument("--output", type=Path, help="Index path (default: the legacy data/extracted/paper_index.sqlite).")
    args = parser.parse_args()
    manifest = build(args.size, profile=args.profile, target=args.output)
    print(json.dumps(manifest["counts"], indent=2))

