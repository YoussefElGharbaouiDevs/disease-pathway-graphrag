"""Experimental chunk builders. Source spans remain authoritative."""
import copy
import hashlib
import json
import re

import numpy as np

from build_paper_index import make_chunks, plain, record_chunk
from benchmark_chunks import chunks as windows

EXCLUDED = {"reference", "header_footer", "backmatter", "picture", "formula"}


def identify(chunk, tag):
    value = json.dumps([tag, chunk["source_id"], chunk["spans"], chunk["text"]], sort_keys=True)
    chunk["chunk_id"] = tag + ":" + hashlib.sha256(value.encode()).hexdigest()[:24]
    chunk["word_count"] = len(chunk["text"].split())
    return chunk


def slice_chunk(parent, start, end, tag):
    spans = []
    position = 0
    for span in parent["spans"]:
        length = span["end"] - span["start"]
        left, right = max(start, position), min(end, position + length)
        if left < right:
            spans.append(dict(element_id=span["element_id"],
                              start=span["start"] + left - position,
                              end=span["start"] + right - position))
        position += length + 2
    result = copy.deepcopy(parent)
    result["text"] = parent["text"][start:end]
    result["spans"] = spans
    return identify(result, tag)


def page_chunks(records):
    output = []
    for source, raw, elements, assets in records:
        for page in range(1, raw["pages"] + 1):
            members = [e for e in elements if e["page"] == page and
                       e["role"] not in EXCLUDED and e["text"].strip()]
            if members:
                output.append(identify(record_chunk(source, members, "page"), "page"))
    return output


def structure_chunks(records, size):
    return [chunk for source, raw, elements, assets in records
            for chunk in make_chunks(source, elements, assets, size)]


def sentences(text):
    # Citation years and abbreviations are not sentence boundaries. A newline
    # from PDF extraction alone also does not establish a sentence ending.
    depth, depths = 0, []
    for char in text:
        if char in "([":
            depth += 1
        elif char in ")]":
            depth = max(0, depth - 1)
        depths.append(depth)
    ends = []
    for match in re.finditer(r"(?<=[.!?])\s+(?=[A-Z0-9])|\n{2,}(?=[A-Z])", text):
        if depths[match.start()]:
            continue
        before = text[:match.start()].rstrip()
        if re.search(r"\b(?:et al|e\.g|i\.e|Fig|Figs|Eq|Eqs|Dr|Prof|No|vs)\.$", before, re.I):
            continue
        ends.append(match.end())
    boundaries = [0] + ends + [len(text)]
    return [(a, b) for a, b in zip(boundaries, boundaries[1:]) if text[a:b].strip()]


def semantic_chunks(records, encoder, percentile):
    parents = structure_chunks(records, 1000000)
    buffers = []
    sentence_groups = []
    for parent in parents:
        spans = sentences(parent["text"]) if parent["kind"] == "prose" else []
        sentence_groups.append(spans)
        for i in range(len(spans)):
            left = spans[max(0, i-1)][0]
            right = spans[min(len(spans)-1, i+1)][1]
            buffers.append(plain(parent["text"][left:right]))
    print(f"Semantic boundary encoding: {len(buffers)} sentence contexts", flush=True)
    vectors = encoder.encode(buffers)
    result, offset = [], 0
    for parent, spans in zip(parents, sentence_groups):
        if not spans:
            result.append(parent)
            continue
        local = vectors[offset:offset+len(spans)]
        offset += len(spans)
        distances = 1 - np.sum(local[:-1] * local[1:], axis=1)
        threshold = float(np.percentile(distances, percentile)) if len(distances) else 1.0
        start = 0
        word_count = 0
        for i, (left, right) in enumerate(spans):
            length = len(parent["text"][left:right].split())
            if word_count and word_count + length > 640:
                result.append(slice_chunk(parent, start, left, f"semantic{percentile}"))
                start, word_count = left, 0
            word_count += length
            if i < len(distances) and distances[i] > threshold and word_count >= 80:
                result.append(slice_chunk(parent, start, right, f"semantic{percentile}"))
                start, word_count = right, 0
        if start < len(parent["text"]) and parent["text"][start:].strip():
            result.append(slice_chunk(parent, start, len(parent["text"]), f"semantic{percentile}"))
    # Exceptionally long sentences also respect the ceiling.
    bounded = []
    for chunk in result:
        if chunk["kind"] != "prose" or len(chunk["text"].split()) <= 640:
            bounded.append(chunk)
            continue
        for window in windows({"text": chunk["text"], "passage_id": ""}, 640, 0, True):
            bounded.append(slice_chunk(chunk, window.start, window.end, f"semantic{percentile}"))
    return bounded


def hierarchical_chunks(records):
    parents = structure_chunks(records, 640)
    children = []
    for parent in parents:
        if parent["kind"] != "prose":
            children.append(dict(parent, parent_id=parent["chunk_id"]))
            continue
        for window in windows({"text": parent["text"], "passage_id": ""}, 160, 32, True):
            child = slice_chunk(parent, window.start, window.end, "leaf")
            # A leaf belongs to the specific parent it was sliced from.
            child["chunk_id"] += ":" + parent["chunk_id"].split(":")[-1]
            child["parent_id"] = parent["chunk_id"]
            children.append(child)
    return children, {p["chunk_id"]: p for p in parents}


def check_spans(chunks, elements):
    for chunk in chunks:
        reconstructed = []
        pages = set()
        for span in chunk["spans"]:
            element = elements[span["element_id"]]
            if element["role"] in EXCLUDED:
                raise ValueError(f"Excluded material entered chunk {chunk['chunk_id']}")
            if not 0 <= span["start"] < span["end"] <= len(element["text"]):
                raise ValueError("Invalid source offset")
            reconstructed.append(element["text"][span["start"]:span["end"]])
            pages.add(element["page"])
        if " ".join("\n\n".join(reconstructed).split()) != " ".join(chunk["text"].split()):
            raise ValueError(f"Chunk text does not resolve to source spans: {chunk['chunk_id']}")
        chunk["pages"] = sorted(pages)


def metadata_context(chunk):
    return f"Paper: {chunk['title']}\nSection: {chunk['section']}\nContent type: {chunk['kind']}\n"


def make_candidates(records, encoder):
    result = {"page": {"chunks": page_chunks(records), "parents": {}}}
    for size in (160, 240, 320, 480, 640):
        result[f"structure_{size}"] = dict(chunks=structure_chunks(records, size), parents={})
    for percentile in (90, 95):
        result[f"semantic_p{percentile}"] = dict(chunks=semantic_chunks(records, encoder, percentile), parents={})
    children, parents = hierarchical_chunks(records)
    result["hierarchical_160_640"] = dict(chunks=children, parents=parents)
    for name in ("contextual_metadata_320", "contextual_llm_320"):
        result[name] = dict(chunks=copy.deepcopy(result["structure_320"]["chunks"]), parents={})
    return result

