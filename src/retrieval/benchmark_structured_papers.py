"""Evaluate structured retrieval against fixed quotations and layout examples."""
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
from statistics import median
import tempfile

from answer import ROOT
from benchmark_chunks import QUESTIONS
from build_paper_index import corpus, create_database, normalized, make_chunks
from search_papers import search

# Selected before comparing the structured candidates. These measure extraction
# and retrieval of the specified evidence, not the correctness of a final answer.
LAYOUT_QUESTIONS = [
    ("Which large disease trajectory study used 6.2 million Danish patients?",
     "S001", "p5.b4", ["Jensen", "6,200,000", "2014"]),
    ("What was the median time from arthritis to hypertension in the top CHARLS trajectory?",
     "S002", "p8.b5", ["Arthritis", "Hypertension", "2693", "10"]),
    ("How does trajectory analysis group patients and examine changes in health?",
     "S003", "p1.b15", ["grouping patients with similar disease patterns"]),
    ("How can electronic healthcare records help identify risk factors and stratify patients?",
     "S005", "p1.b21", ["inform screening protocols"]),
    ("How many directional diagnosis pairs were in the Danish Disease Trajectory Browser?",
     "S007", "p3.b5", ["9608", "928"]),
    ("What were the female and male average path lengths in the multilayer comorbidity network?",
     "S008", "p4.b5", ["Average Path Length", "3.10", "2.43"]),
    ("How many multimorbidity patterns described the population in the cardiovascular mortality study?",
     "S009", "p1.b10", ["132 different multimorbidity patterns"]),
    ("What was the placebo group size and the canakinumab dose group size in the trial?",
     "S016", "p4.b4", ["3344", "2170", "2284", "2263"]),
    ("What precision and recall did the causal LASSO of disjunctive cause method achieve?",
     "S018", "p12.b5", ["0.907", "0.282", "0.431"]),
]


def main():
    records, missing = corpus(profile="local")
    claims = {c["claim_id"]: c for c in
              map(json.loads, (ROOT / "data/reviewed/paper_claims.jsonl").read_text(encoding="utf-8").splitlines())}
    runs = {}
    rows = []
    for size in (160, 240, 320, 480, 640):
        with tempfile.TemporaryDirectory(dir=ROOT / ".local") as directory:
            path = Path(directory) / "search.sqlite"
            manifest = create_database(path, records, size, missing)
            ranks, words = [], []
            for question, ids in QUESTIONS:
                hits = search(question, path=path)
                evidence_ranks = [
                    next((i for i, hit in enumerate(hits, 1)
                          if hit["source_id"] == claims[key]["source_id"]
                          and normalized(claims[key]["quote"]) in normalized(hit["text"])), 0)
                    for key in ids]
                ranks.append(max(evidence_ranks) if all(evidence_ranks) else 0)
                words.append(sum(h["word_count"] for h in hits))
            layout_ranks = []
            for question, sid, eid, anchors in LAYOUT_QUESTIONS:
                hits = search(question, path=path)
                layout_ranks.append(next((i for i, hit in enumerate(hits, 1)
                                         if any(s["element_id"] == sid + ":" + eid for s in hit["spans"])
                                         and all(normalized(a) in normalized(hit["text"]) for a in anchors)), 0))
            all_chunks = [chunk for source, raw, elements, assets in records
                          for chunk in make_chunks(source, elements, assets, size)]
            intact = sum(any(c["source_id"] == claim["source_id"] and
                             normalized(claim["quote"]) in normalized(c["text"]) for c in all_chunks)
                         for claim in claims.values())
            rows.append(f"| {size} | {len(all_chunks)} | {intact}/27 | "
                        f"{sum(r > 0 for r in ranks)}/14 | {sum(r > 0 for r in layout_ranks)}/9 | "
                        f"{median(words):g} |")
            runs[str(size)] = ranks + layout_ranks
    lines = ["# Structured paper retrieval benchmark", "",
             "18 November 2026. All 16 local papers compete for every query. "
             "SQLite FTS5 BM25 uses the same query tokenizer, with no supplied diagnosis name, "
             "source filter, graph filter, embedding model or reranker. "
             "Prose windows prefer sentence boundaries, use approximately 20% overlap and "
             "respect detected sections. Linked table continuations and captions are kept intact at every size. "
             "The size is measured in whitespace-delimited words.", "",
             "The first 14 prompts reuse the previous known quotations. Nine additional prompts "
             "test designated elements and literal anchors, including tables. They were fixed before "
             "the comparison. The combined suite has expected evidence across all 16 sources. "
             "It is a development evaluation. Clinician-authored held-out questions remain to be collected.", "",
             "| Prose size | Chunks | Intact known quotes | Full quote evidence @5 | Layout evidence @5 | Median top-five words for quotation prompts |",
             "|---|---:|---:|---:|---:|---:|"] + rows + [
             "", "Ranks below identify where all designated evidence has arrived. A miss can occur "
             "even if another relevant passage is returned. Quote matching removes formatting, "
             "whitespace and punctuation, then requires the complete alphanumeric sequence. "
             "Layout prompts require the designated element and all named anchors. This checks "
             "retrieval of the source content. It does not measure a generated answer's correctness.",
             "", "| Prompt | Required evidence | " + " | ".join(runs) + " |",
             "|---|---|" + "---:|" * len(runs)]
    prompts = [(q, ", ".join(ids)) for q, ids in QUESTIONS] + [
        (q, sid+":"+eid) for q, sid, eid, _ in LAYOUT_QUESTIONS]
    for i, (question, evidence) in enumerate(prompts):
        lines.append(f"| {question} | {evidence} | " +
                     " | ".join(str(ranks[i] or "miss") for ranks in runs.values()) + " |")
    text = "\n".join(lines) + "\n"
    (ROOT / "docs/structured_index_benchmark.md").write_text(text, encoding="utf-8")
    print("\n".join(rows))


if __name__ == "__main__":
    main()

