"""Search all locally indexed papers with PDF page and layout provenance."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from answer import lucene_query
from build_paper_index import INDEX


def search(question, limit=5, source=None, path=INDEX):
    if not 1 <= limit <= 50:
        raise ValueError("Limit must be between 1 and 50.")
    # Read-only URI prevents accidentally creating an empty database.
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        where = " AND json_extract(c.payload,'$.source_id') = ?" if source else ""
        parameters = [lucene_query(question, "")]
        if source:
            parameters.append(source)
        parameters.append(limit)
        query = ("SELECT c.payload, bm25(search) FROM search "
                 "JOIN chunks c ON c.id=search.chunk_id WHERE search MATCH ?" + where +
                 " ORDER BY bm25(search), c.id LIMIT ?")
        results = []
        for payload, score in db.execute(query, parameters):
            chunk = json.loads(payload)
            chunk["score"] = -score
            chunk["citation"] = f"{chunk['source_id']}, PDF pages {', '.join(map(str, chunk['pages']))}"
            results.append(chunk)
        return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--source")
    args = parser.parse_args()
    try:
        hits = search(args.question, args.limit, args.source)
    except sqlite3.OperationalError as error:
        parser.exit(2, f"Paper index unavailable. Run src/retrieval/build_paper_index.py. {error}\n")
    print(json.dumps(hits, indent=2, ensure_ascii=True))

