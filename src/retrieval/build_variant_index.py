"""Build a comparison-candidate index in the same SQLite schema as the baseline index.

Step 3 compares chunking strategies under one retriever. This builder writes the semantic
p90 candidate (the benchmarked `semantic_chunks` code) for the same corrected, eligible
corpus, so the only difference from the baseline is how passages are cut. Boundary
detection uses the pinned MiniLM snapshot, so it must run where that model is cached.

    python src/retrieval/build_variant_index.py --method semantic_p90 --profile local
"""
import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
for folder in ("src/retrieval", "src/extraction"):
    if str(ROOT / folder) not in sys.path:
        sys.path.insert(0, str(ROOT / folder))
from build_paper_index import corpus, plain, PARSER_VERSION
from eligibility import PROFILES

METHODS = {"semantic_p90": 90}
CORRECTIONS = ROOT / "ressources/evidence/structure_corrections.json"
NOT_SEARCHABLE = {"reference", "header_footer", "backmatter", "picture", "formula"}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def default_output(method):
    return ROOT / f"data/extracted/paper_index_{method}_r2.sqlite"


def build(method, *, profile, output=None, encoder=None):
    from chunking_methods import check_spans, semantic_chunks
    if method not in METHODS:
        raise ValueError(f"Unknown method {method!r}; choose one of {sorted(METHODS)}")
    output = Path(output) if output else default_output(method)
    if output.exists():
        raise FileExistsError(f"{output} exists; existing indexes are never overwritten")
    if encoder is None:
        from paper_retriever import load_dense_encoder
        encoder = load_dense_encoder()
    records, missing = corpus(profile=profile)
    chunks = semantic_chunks(records, encoder, METHODS[method])
    elements = {e["element_id"]: e for _, _, es, _ in records for e in es}
    check_spans(chunks, elements)  # every chunk must resolve to source spans
    for chunk in chunks:
        for span in chunk["spans"]:
            if elements[span["element_id"]]["role"] in NOT_SEARCHABLE:
                raise ValueError(f"Non-searchable element in chunk {chunk['chunk_id']}")
    if len({c["chunk_id"] for c in chunks}) != len(chunks):
        raise ValueError("Duplicate chunk identifiers")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".sqlite", delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with closing(sqlite3.connect(temporary)) as db, db:
            db.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("CREATE TABLE elements (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE assets (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE chunks (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            db.execute("CREATE VIRTUAL TABLE search USING fts5(chunk_id UNINDEXED, text)")
            for chunk in chunks:
                db.execute("INSERT INTO chunks VALUES (?,?)", (chunk["chunk_id"], json.dumps(chunk, ensure_ascii=False)))
                db.execute("INSERT INTO search VALUES (?,?)", (chunk["chunk_id"], plain(chunk["text"])))
            for _, _, es, assets in records:
                db.executemany("INSERT INTO elements VALUES (?,?)", [(e["element_id"], json.dumps(e, ensure_ascii=False)) for e in es])
                db.executemany("INSERT INTO assets VALUES (?,?)", [(a["asset_id"], json.dumps(a, ensure_ascii=False)) for a in assets])
            counts = {}
            for chunk in chunks:
                counts.setdefault(chunk["source_id"], 0)
                counts[chunk["source_id"]] += 1
            manifest = dict(
                schema_version=1, index_id=f"{method}_r2", method=method, percentile=METHODS[method],
                status="comparison_candidate",
                status_note="Step 3 comparison candidate on the revision-2 corrected corpus; not a selected configuration.",
                parser_version=PARSER_VERSION, eligibility_profile=profile, unavailable_sources=missing,
                sources=[s for s, _, _, _ in records],
                counts={s["source_id"]: dict(pages=raw["pages"], chunks=counts.get(s["source_id"], 0)) for s, raw, _, _ in records},
                boundary_encoder=getattr(encoder, "description", "injected"),
                corrections_sha256=sha(CORRECTIONS),
                builder_sha256=sha(Path(__file__)), chunking_code_sha256=sha(ROOT / "src/retrieval/chunking_methods.py"),
                retriever="shared paper retriever", clinical_review_status="not_reviewed")
            db.execute("INSERT INTO metadata VALUES ('manifest',?)", (json.dumps(manifest, ensure_ascii=False),))
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError("SQLite integrity check failed")
        os.replace(temporary, output)
    finally:
        if temporary.exists():
            temporary.unlink()
    return manifest, output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--method", required=True, choices=sorted(METHODS))
    parser.add_argument("--profile", required=True, choices=sorted(PROFILES))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    manifest, path = build(args.method, profile=args.profile, output=args.output)
    print(f"{manifest['index_id']}: {sum(v['chunks'] for v in manifest['counts'].values())} chunks -> {path}")
