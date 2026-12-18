"""Step 1 of the PubMed pipeline: search PubMed and download abstracts with their PMIDs.

Uses NCBI E-utilities (esearch, then efetch as XML). Free; 3 requests per second without a key,
10 with NCBI_API_KEY in .env. NCBI_EMAIL in .env is sent as NCBI asks. Abstracts go to
.local/pubmed/abstracts/<code>.jsonl (git-ignored) and are merged with what is already there.

    python src/pubmed/pubmed_fetch.py --disease J44 --limit 300
    python src/pubmed/pubmed_fetch.py --disease J44 --pmids-from ressources/pubmed/testset/J44_labels.jsonl
    python src/pubmed/pubmed_fetch.py --disease J44 --show-search
    python src/pubmed/pubmed_fetch.py --disease J44 --limit 300 --replace   # after changing the search
"""
import argparse
import json
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pubmed_common as pc

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
TOOL = "disease-pathway-graphrag"
BATCH = 100


class FetchError(RuntimeError):
    pass


class EUtils:
    def __init__(self, api_key=None, email=None, opener=urlopen, sleep=time.sleep, retries=3):
        self.api_key, self.email = api_key, email
        self.interval = 0.11 if api_key else 0.34
        self._open, self._sleep, self.retries = opener, sleep, retries
        self._last = 0.0

    def _get(self, endpoint, params):
        params = dict(params, tool=TOOL)
        if self.email:
            params["email"] = self.email
        if self.api_key:
            params["api_key"] = self.api_key
        url = EUTILS + endpoint + "?" + urlencode(params)
        for attempt in range(self.retries + 1):
            wait = self.interval - (time.monotonic() - self._last)
            if wait > 0:
                self._sleep(wait)
            self._last = time.monotonic()
            try:
                with self._open(Request(url, headers={"User-Agent": TOOL}), timeout=60) as response:
                    return response.read()
            except HTTPError as error:
                if error.code not in (429, 500, 502, 503) or attempt == self.retries:
                    raise FetchError(f"PubMed {endpoint} returned HTTP {error.code}") from None
            except (URLError, TimeoutError) as error:
                if attempt == self.retries:
                    raise FetchError(f"PubMed is unreachable: {error}") from None
            self._sleep(2 ** attempt)

    def search(self, term, limit):
        data = json.loads(self._get("esearch.fcgi", {"db": "pubmed", "term": term, "retmax": limit,
                                                     "sort": "relevance", "retmode": "json"}))
        result = data.get("esearchresult", {})
        return result.get("idlist", []), int(result.get("count", 0))

    def fetch(self, pmids):
        records = []
        for start in range(0, len(pmids), BATCH):
            xml = self._get("efetch.fcgi", {"db": "pubmed", "id": ",".join(pmids[start:start + BATCH]),
                                            "retmode": "xml"})
            records.extend(parse_articles(xml))
        return records


def _text(element):
    return " ".join("".join(element.itertext()).split()) if element is not None else ""


def parse_articles(xml):
    """PubmedArticle XML -> dicts with pmid, title, abstract, year, journal, publication_types."""
    root = ET.fromstring(xml)
    records = []
    for article in root.iter("PubmedArticle"):
        citation = article.find("MedlineCitation")
        pmid = _text(citation.find("PMID"))
        art = citation.find("Article")
        parts = []
        for block in art.findall("Abstract/AbstractText"):
            text = _text(block)
            if not text:
                continue
            label = block.get("Label")
            parts.append(f"{label}: {text}" if label else text)
        year = _text(art.find("Journal/JournalIssue/PubDate/Year"))
        if not year:
            medline = _text(art.find("Journal/JournalIssue/PubDate/MedlineDate"))
            year = medline[:4] if medline[:4].isdigit() else ""
        records.append({
            "pmid": pmid,
            "title": _text(art.find("ArticleTitle")),
            "abstract": "\n".join(parts),
            "year": int(year) if year.isdigit() else None,
            "journal": _text(art.find("Journal/Title")),
            "publication_types": [_text(t) for t in art.findall("PublicationTypeList/PublicationType")],
        })
    return [r for r in records if r["pmid"] and r["abstract"]]


def merge(existing, new):
    """Keep one record per PMID; newer downloads replace older ones. Order: existing first."""
    by_pmid = {r["pmid"]: r for r in existing}
    order = [r["pmid"] for r in existing]
    for record in new:
        if record["pmid"] not in by_pmid:
            order.append(record["pmid"])
        by_pmid[record["pmid"]] = record
    return [by_pmid[p] for p in order]


def pmids_from(path):
    path = Path(path)
    if path.suffix == ".jsonl":
        return [str(r["pmid"]) for r in pc.read_jsonl(path)]
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip().isdigit()]


def run(code, limit=300, pmid_list=None, client=None, out=None, replace=False):
    entry = pc.disease(code)
    if client is None:
        env = pc.read_env(("NCBI_API_KEY", "NCBI_EMAIL"))
        client = EUtils(env.get("NCBI_API_KEY"), env.get("NCBI_EMAIL"))
    if pmid_list:
        pmids, total = list(dict.fromkeys(pmid_list)), len(pmid_list)
    else:
        pmids, total = client.search(entry["search"], limit)
    out = Path(out) if out else pc.abstracts_path(code)
    existing = [] if replace else pc.read_jsonl(out)
    have = {r["pmid"] for r in existing}
    missing = [p for p in pmids if p not in have]
    records = client.fetch(missing) if missing else []
    for record in records:
        record["code"] = code
    merged = merge(existing, records)
    if not merged:
        raise FetchError("No abstracts returned. Existing data was left unchanged.")
    pc.write_jsonl(out, merged)
    return {"disease": code, "matches_in_pubmed": total, "requested": len(pmids), "already_had": len(pmids) - len(missing),
            "downloaded": len(records), "without_abstract": len(missing) - len(records), "stored": len(merged),
            "file": str(out.relative_to(pc.ROOT)) if out.is_relative_to(pc.ROOT) else str(out)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--disease", required=True, help="ICD-10 code from ressources/pubmed/diseases.json")
    parser.add_argument("--limit", type=int, default=300, help="Abstracts to request (default 300).")
    parser.add_argument("--pmids-from", help="Fetch these PMIDs instead of searching (.jsonl with a pmid field, or one PMID per line).")
    parser.add_argument("--show-search", action="store_true", help="Print the PubMed search and stop.")
    parser.add_argument("--replace", action="store_true", help="Start a fresh abstracts file instead of adding to it (after a search change).")
    args = parser.parse_args(argv)
    if args.show_search:
        print(pc.disease(args.disease)["search"])
        return
    try:
        summary = run(args.disease, args.limit, pmids_from(args.pmids_from) if args.pmids_from else None, replace=args.replace)
    except FetchError as error:
        raise SystemExit(f"Fetch failed: {error}")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
