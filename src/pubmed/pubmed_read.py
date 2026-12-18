"""Step 2 of the PubMed pipeline: a model reads each abstract and returns relations.

Works with any OpenAI-compatible server: Groq (the default, key from .env) or a local server
(vLLM, SGLang, Ollama, llama.cpp) on the GPU machine. One JSONL line per abstract is written to
data/pubmed/read/<code>/<model>.jsonl. A restart skips PMIDs already written; --retry-errors
re-reads the ones that failed.

    python src/pubmed/pubmed_read.py --disease J44 --limit 5
    python src/pubmed/pubmed_read.py --disease J44 --provider local --base-url http://127.0.0.1:8000/v1 \
        --model Qwen/Qwen2.5-32B-Instruct-AWQ --concurrency 8
    python src/pubmed/pubmed_read.py --disease J44 --pmids-from ressources/pubmed/testset/J44_labels.jsonl
"""
import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "generation"))
import pubmed_common as pc
from llm_client import LLMClient, LLMError, LLMUnavailable

PROMPT_PATH = pc.RES / "reader_prompt.md"


def load_prompt(path=PROMPT_PATH):
    version, _, body = Path(path).read_text(encoding="utf-8").partition("\n---\n")
    return version.strip(), body.strip()


def user_message(entry, abstract):
    return (f"Target disease: {entry['name']} (ICD-10 {entry['code']}; also written as: "
            f"{', '.join(entry.get('outcome_terms', [])[:6])}).\n\n"
            f"PMID: {abstract['pmid']}\nTitle: {abstract.get('title', '')}\n\nAbstract:\n{abstract.get('abstract', '')}")


def strip_fences(content):
    text = content.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    return text.strip()


def parse_answer(content):
    """Model text -> list of relation dicts. Raises ValueError when the shape is wrong.

    Field values are kept as given; the checks step decides what is valid, so nothing is
    silently repaired here."""
    data = json.loads(strip_fences(content))
    relations = data.get("relations") if isinstance(data, dict) else data
    if not isinstance(relations, list):
        raise ValueError("answer has no 'relations' list")
    cleaned = []
    for item in relations:
        if not isinstance(item, dict):
            raise ValueError("a relation is not an object")
        missing = [k for k in ("cause", "relation", "outcome", "sentence") if not isinstance(item.get(k), str) or not item[k].strip()]
        if missing:
            raise ValueError(f"a relation lacks {', '.join(missing)}")
        cleaned.append({"cause": str(item["cause"]).strip(), "relation": str(item["relation"]).strip(),
                        "outcome": str(item["outcome"]).strip(),
                        "study_design": str(item.get("study_design", "other")).strip() or "other",
                        "sentence": str(item["sentence"]).strip()})
    return cleaned


def read_one(client, system, entry, abstract, attempts=3, json_mode=True, max_tokens=4000):
    """Read one abstract. Returns the output row; never raises for a bad answer."""
    started = time.monotonic()
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user_message(entry, abstract)}]
    error = None
    for _ in range(attempts):
        try:
            reply = client.chat(messages, temperature=0.0, max_tokens=max_tokens, json_mode=json_mode)
            relations = parse_answer(reply["content"])
            return {"pmid": abstract["pmid"], "relations": relations,
                    "seconds": round(time.monotonic() - started, 2), "usage": reply.get("usage", {})}
        except (ValueError, json.JSONDecodeError) as exc:
            error = f"bad answer: {exc}"
        except LLMError as exc:
            error = f"provider error: {exc}"
            if exc.status in (401, 403, 404):
                break
    return {"pmid": abstract["pmid"], "error": error, "seconds": round(time.monotonic() - started, 2)}


def select(abstracts, done, pmids=None, limit=None):
    chosen = [a for a in abstracts if a["pmid"] not in done]
    if pmids is not None:
        wanted = set(pmids)
        chosen = [a for a in chosen if a["pmid"] in wanted]
    return chosen[:limit] if limit else chosen


def run(code, client, limit=None, pmids=None, concurrency=1, retry_errors=False, json_mode=True,
        out=None, abstracts=None, log=print, max_tokens=4000):
    entry = pc.disease(code)
    version, system = load_prompt()
    model = client.describe()["model"]
    out = Path(out) if out else pc.read_path(code, model)
    abstracts = pc.read_jsonl(pc.abstracts_path(code)) if abstracts is None else abstracts
    if not abstracts:
        raise SystemExit(f"No abstracts for {code}. Run: python src/pubmed/pubmed_fetch.py --disease {code}")
    previous = {r["pmid"]: r for r in pc.read_jsonl(out)}
    abstracts = list({a["pmid"]: a for a in abstracts}.values())
    # A PMID alone cannot identify a reading after a prompt or source revision.
    fingerprints = {a["pmid"]: pc.digest([model, version, system, user_message(entry, a)]) for a in abstracts}
    done = {pmid for pmid, row in previous.items()
            if pmid in fingerprints and row.get("input_hash") == fingerprints[pmid]
            and not (retry_errors and row.get("error"))}
    todo = select(abstracts, done, pmids, limit)
    if pmids is not None:
        absent = set(pmids) - {a["pmid"] for a in abstracts}
        if absent:
            log(f"warning: {len(absent)} requested PMIDs are not in the abstracts file; fetch them first")
    log(f"{code}: {len(todo)} to read, {len(done)} already in {out.name} (model {model}, prompt {version})")
    lock, counts, started = threading.Lock(), {"ok": 0, "error": 0}, time.monotonic()
    out.parent.mkdir(parents=True, exist_ok=True)

    def work(abstract):
        row = read_one(client, system, entry, abstract, json_mode=json_mode, max_tokens=max_tokens)
        row.update(code=code, model=model, prompt_version=version, input_hash=fingerprints[abstract["pmid"]],
                   source_hash=pc.digest(pc.full_text(abstract)))
        with lock:
            # Checkpoint only completed rows. A failed filtered retry must not
            # delete other failures or the last successful reading.
            old = previous.get(row["pmid"])
            if row.get("error") and old and not old.get("error"):
                pc.write_jsonl(pc.LOCAL / "failed_retries" / out.stem / f"{code}-{row['pmid']}.jsonl", [row])
            else:
                previous[row["pmid"]] = row
                pc.write_jsonl(out, previous.values())
            counts["error" if row.get("error") else "ok"] += 1
            n = counts["ok"] + counts["error"]
            if n % 10 == 0 or n == len(todo):
                rate = (time.monotonic() - started) / n
                log(f"  {n}/{len(todo)} read · {counts['error']} errors · {rate:.1f} s each · "
                    f"~{rate * (len(todo) - n) / 60:.0f} min left")
        return row

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        for future in as_completed([pool.submit(work, a) for a in todo]):
            future.result()
    return {"disease": code, "model": model, "prompt_version": version, "read": counts["ok"],
            "errors": counts["error"], "file": str(out)}


def make_client(provider=None, model=None, base_url=None, timeout=180):
    return LLMClient(provider=provider, model=model, base_url=base_url, timeout=timeout)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--disease", required=True)
    parser.add_argument("--limit", type=int, help="Read at most this many new abstracts.")
    parser.add_argument("--pmids-from", help="Only these PMIDs (.jsonl with a pmid field, or one per line).")
    parser.add_argument("--provider", help="groq (default from .env) or local.")
    parser.add_argument("--base-url", help="For --provider local, e.g. http://127.0.0.1:8000/v1 (or LLM_BASE_URL in .env).")
    parser.add_argument("--model", help="Model name as the server knows it (or LLM_MODEL in .env).")
    parser.add_argument("--concurrency", type=int, default=1, help="Parallel requests: 1 for Groq's free tier, more for a batching local server.")
    parser.add_argument("--retry-errors", action="store_true", help="Re-read abstracts whose earlier answer failed.")
    parser.add_argument("--no-json-mode", action="store_true", help="For servers that reject response_format.")
    parser.add_argument("--max-tokens", type=int, default=4000,
                        help="Answer budget per abstract (default 4000). Thinking models may need more; the server's context must fit prompt + budget.")
    args = parser.parse_args(argv)
    from pubmed_fetch import pmids_from
    try:
        client = make_client(args.provider, args.model, args.base_url)
    except LLMUnavailable as error:
        raise SystemExit(f"Model not configured: {error}")
    summary = run(args.disease, client, limit=args.limit,
                  pmids=pmids_from(args.pmids_from) if args.pmids_from else None,
                  concurrency=args.concurrency, retry_errors=args.retry_errors, json_mode=not args.no_json_mode,
                  max_tokens=args.max_tokens)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
