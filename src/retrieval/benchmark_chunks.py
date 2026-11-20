"""Compare chunk boundaries on the extracted papers without changing the live index."""
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from statistics import median

from answer import ROOT, lucene_query

# The first seven prompts reproduce the earlier page pilot. Expected quotes were
# chosen before running the comparison. The hepatitis C prompt requires both quotes.
QUESTIONS = [
    ("What could connect atherosclerosis and COPD?", ["C002"]),
    ("How could obesity contribute to type 2 diabetes?", ["C011"]),
    ("How might body fat influence breast cancer risk?", ["C015"]),
    ("What evidence links dyspepsia and gallstones?", ["C019"]),
    ("What could connect fatty liver disease and infections?", ["C022"]),
    ("Where does chronic kidney disease appear in disease trajectories?", ["C026"]),
    ("What happens to cardiovascular events when blood pressure is lowered?", ["C024"]),
    ("Why is a diagnosis appearing earlier in the registry insufficient to infer a cause?", ["C001"]),
    ("What evidence supports and what could confound the hepatitis C and COPD link?", ["C006", "C007"]),
    ("How might higher body weight contribute to carpal tunnel symptoms?", ["C017"]),
    ("Which missing measurements limited the analysis of obesity over follow-up?", ["C013"]),
    ("How can broad disease categories affect comparisons in the CHARLS study?", ["C025"]),
    ("How were age at diagnosis and baseline illness recorded in UK Biobank?", ["C027"]),
    ("Which shared conditions could explain cardiovascular disease in fatty liver patients?", ["C021"]),
]

# size and overlap in whitespace-delimited words; the page is the citation unit.
STRATEGIES = [
    ("Page", 0, 0, False),
    ("80 / 16", 80, 16, False),
    ("160 / 32", 160, 32, False),
    ("320 / 64", 320, 64, False),
    ("480 / 96", 480, 96, False),
    ("160 / 0", 160, 0, False),
    ("320 / 0", 320, 0, False),
    ("160 / 32 sentence", 160, 32, True),
    ("320 / 64 sentence", 320, 64, True),
]


@dataclass(frozen=True)
class Chunk:
    page: str
    start: int
    end: int
    words: int


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def chunks(page, size, overlap, sentence):
    text = page["text"]
    tokens = list(re.finditer(r"\S+", text))
    n = len(tokens)
    sentence_ends = {i for i, t in enumerate(tokens, 1)
                     if re.search(r"""[.!?]["')\]]*$""", t.group())}
    start = 0
    while start < n:
        end = min(start + size, n) if size else n
        if sentence and end < n:
            # Prefer a sentence end in the last quarter of the window.
            end = max((i for i in range(start + 3 * size // 4, end + 1)
                       if i in sentence_ends), default=end)
        yield Chunk(page["passage_id"], tokens[start].start(), tokens[end-1].end(), end-start)
        if end == n:
            break
        next_start = end - overlap
        if sentence:
            # Start after a sentence end near the desired overlap when possible.
            candidates = [i for i in range(next_start - overlap // 2, next_start + overlap // 2 + 1)
                          if start < i < end and i in sentence_ends]
            if candidates:
                next_start = min(candidates, key=lambda i: (abs(i - next_start), i))
        assert start < next_start <= end
        start = next_start


def contains(chunk, gold):
    return (chunk.page == gold["passage_id"] and chunk.start <= gold["quote_start_char"]
            and chunk.end >= gold["quote_end_char"])


def evaluate(pages, claims, size, overlap, sentence):
    index = {}
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE VIRTUAL TABLE texts USING fts5(body)")
        for page in pages:
            text = page["text"]
            previous_end = 0
            for chunk in chunks(page, size, overlap, sentence):
                assert chunk.start <= previous_end or not text[previous_end:chunk.start].strip()
                assert previous_end < chunk.end and (not size or chunk.words <= size)
                previous_end = chunk.end
                idx = len(index) + 1
                index[idx] = chunk
                db.execute("INSERT INTO texts(rowid,body) VALUES (?,?)", (idx, text[chunk.start:chunk.end]))
            assert previous_end == len(text)
        results = []
        for question, ids in QUESTIONS:
            sql = "SELECT rowid FROM texts WHERE texts MATCH ? ORDER BY bm25(texts), rowid LIMIT 5"
            hits = [index[row[0]] for row in db.execute(sql, (lucene_query(question, ""),))]
            ranks = [next((i for i, hit in enumerate(hits, 1) if contains(hit, claims[key])), 0)
                     for key in ids]
            gold_pages = {claims[key]["passage_id"] for key in ids}
            results.append((gold_pages <= {hit.page for hit in hits},
                            max(ranks) if all(ranks) else 0, sum(hit.words for hit in hits)))
    intact = sum(any(contains(c, gold) for c in index.values()) for gold in claims.values())
    return len(index), intact, results


def main():
    pages = read_jsonl(ROOT / "data/extracted/paper_passages.jsonl")
    texts = {p["passage_id"]: p["text"] for p in pages}
    claims = {c["claim_id"]: c for c in read_jsonl(ROOT / "data/reviewed/paper_claims.jsonl")}
    for c in claims.values():
        assert c["quote"] == texts[c["passage_id"]][c["quote_start_char"]:c["quote_end_char"]]
    print(f"{len(pages)} pages, {len({p['source_id'] for p in pages})} papers, {len(claims)} checked quotes.")
    print("| Chunk / overlap (words) | Chunks | Intact quotes in index | Gold page @5 | All gold quotes @1 | All gold quotes @5 | Median words in top 5 |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    runs = {}
    for label, size, overlap, sentence in STRATEGIES:
        count, intact, results = evaluate(pages, claims, size, overlap, sentence)
        runs[label] = results
        page_hits = sum(row[0] for row in results)
        ranks = Counter(row[1] for row in results)
        print(f"| {label} | {count} | {intact}/{len(claims)} | {page_hits} | {ranks[1]} | "
              f"{len(results)-ranks[0]} | {median(r[2] for r in results):g} |")
    print("\n| Prompt | Required claim(s) | " + " | ".join(runs) + " |")
    print("|---|---|" + "---:|" * len(runs))
    for i, (question, ids) in enumerate(QUESTIONS):
        print(f"| {question} | {', '.join(ids)} | " +
              " | ".join(str(rows[i][1] or 'miss') for rows in runs.values()) + " |")


if __name__ == "__main__":
    main()

