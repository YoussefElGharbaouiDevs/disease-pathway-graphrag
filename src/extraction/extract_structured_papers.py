"""Extract page layout, table grids and caption links for every available PDF."""
import argparse
from dataclasses import asdict
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import tempfile

import pymupdf
import pymupdf4llm

ROOT = Path(__file__).resolve().parents[2]
PARSER_VERSION = version("pymupdf4llm")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, suffix=".tmp",
                                     encoding="utf-8", delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def load_sources(root=ROOT):
    sources = json.loads((root / "ressources/sources.json").read_text(encoding="utf-8"))["sources"]
    available, missing = [], []
    seen = set()
    for source in sources:
        if not source.get("file"):
            missing.append(source["source_id"])
            continue
        path = root / source["file"]
        if not path.is_file():
            raise FileNotFoundError(path)
        digest = sha(path)
        if digest != source["sha256"]:
            raise ValueError(f"Source changed: {source['source_id']}")
        if digest in seen:
            raise ValueError(f"Duplicate PDF registered: {source['source_id']}")
        seen.add(digest)
        available.append(source)
    return available, missing


def extract(source, root=ROOT):
    path = root / source["file"]
    cache = root / ".local/structured_papers" / f"{source['source_id']}.json"
    document = pymupdf.open(path)
    rotations = {}
    for number, page in enumerate(document, 1):
        horizontal, upward, downward = 0, 0, 0
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                weight = sum(len(span["text"]) for span in line["spans"])
                dx, dy = line["dir"]
                if abs(dx) > 0.7:
                    horizontal += weight
                elif dy < 0:
                    upward += weight
                else:
                    downward += weight
        total = horizontal + upward + downward
        if total and max(upward, downward) / total > 0.65:
            rotation = 90 if upward > downward else 270
            page.set_rotation((page.rotation + rotation) % 360)
            rotations[str(number)] = page.rotation
    if cache.exists():
        record = json.loads(cache.read_text(encoding="utf-8"))
        if (record["sha256"] == source["sha256"] and record["parser_version"] == PARSER_VERSION
                and record.get("rotations", {}) == rotations):
            document.close()
            return record
    # Retain the layout registry before selecting our own retrieval chunks.
    try:
        parsed = pymupdf4llm.to_chunks(document, use_ocr=False, table_mode="isolate")
        page_count = len(document)
    finally:
        document.close()
    record = dict(source_id=source["source_id"], sha256=source["sha256"],
                  parser_version=PARSER_VERSION, pages=page_count, rotations=rotations,
                  elements=[asdict(e) for e in parsed.elements],
                  tables=[asdict(t) for t in parsed.tables],
                  figures=[asdict(f) for f in parsed.figures],
                  diagnostics=parsed.diagnostics)
    represented = {element["page"] for element in record["elements"]}
    if represented != set(range(1, page_count + 1)):
        raise ValueError(f"Missing layout pages in {source['source_id']}")
    if sha(path) != source["sha256"]:
        raise ValueError(f"PDF changed during parsing: {source['source_id']}")
    atomic_json(cache, record)
    return record


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    sources, missing = load_sources()
    for source in sources:
        result = extract(source)
        print(f"{source['source_id']}: {result['pages']} pages, "
              f"{len(result['tables'])} tables, {len(result['figures'])} figures", flush=True)
    print(f"{len(sources)} local papers extracted. Full text unavailable for {', '.join(missing)}.")


if __name__ == "__main__":
    main()

