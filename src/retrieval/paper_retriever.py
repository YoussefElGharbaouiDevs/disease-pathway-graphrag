"""The single paper-passage retriever shared by the explorer and the evaluation runner.

Locked configuration (step 3, 24 November 2026): semantic p90 index with neighbour expansion,
BM25 + MiniLM dense, reciprocal-rank fusion with the same parameters as the saved chunking
comparison. It was selected on development data only; evaluation/v1_2/final_configuration.json
records it. The structure-240 baseline stays available for comparisons.

Modes are explicit. `hybrid` needs the pinned MiniLM snapshot and fails loudly when it is
unavailable; it never falls back. `bm25_diagnostic` is lexical only and is labelled as such.
The context budget is counted with an independently loaded, pinned reference tokenizer, so
changing the embedding model cannot change the budget.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import threading

ROOT = Path(__file__).resolve().parents[2]
for folder in ("src/retrieval", "src/extraction"):
    if str(ROOT / folder) not in sys.path:
        sys.path.insert(0, str(ROOT / folder))
from build_paper_index import plain
from eligibility import check_profile, is_eligible

BASELINE_INDEX = ROOT / "data/extracted/paper_index_structure240_r2.sqlite"
SELECTED_INDEX = ROOT / "data/extracted/paper_index_semantic_p90_r2.sqlite"
DEFAULT_INDEX = SELECTED_INDEX
DEFAULT_EXPANSION = "neighbors"
FINAL_CONFIGURATION = ROOT / "evaluation/v1_2/final_configuration.json"
MODES = ("hybrid", "bm25_diagnostic")
# Step 3 comparison factors. Defaults reproduce the integrated step 1 baseline.
QUERY_POLICIES = ("baseline", "keep_causal_terms")
KEPT_TERMS = frozenset({"cause", "causes", "disease", "diseases", "diagnosis", "diagnoses", "chronic"})
EXPANSIONS = (None, "neighbors")
# Same values as the saved comparison (compare_chunking_methods.py) and evaluation/v1/rubric.json.
FUSION = {"method": "reciprocal_rank_fusion", "k": 60, "candidates_per_ranker": 50, "weights": "equal"}
MAX_PASSAGES = 5
MAX_TOKENS = 4096
EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
EMBEDDING_REVISION = "c9745ed1d9f207416be6d2e6f8de32d1f16199bf"
REFERENCE_TOKENIZER = "sentence-transformers/all-MiniLM-L6-v2"
REFERENCE_TOKENIZER_REVISION = "c9745ed1d9f207416be6d2e6f8de32d1f16199bf"
VECTOR_CACHE = ROOT / ".local/retrieval_cache"


class RetrieverUnavailable(RuntimeError):
    """A requested retrieval mode cannot run; never answered by silently switching modes."""


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def pinned_snapshot(model, revision):
    """Locate the exact pinned revision in the local Hugging Face cache; never pick 'latest'."""
    roots = []
    if os.environ.get("HF_HUB_CACHE"):
        roots.append(Path(os.environ["HF_HUB_CACHE"]))
    if os.environ.get("HF_HOME"):
        roots.append(Path(os.environ["HF_HOME"]) / "hub")
    roots.append(Path.home() / ".cache/huggingface/hub")
    for root in roots:
        path = root / ("models--" + model.replace("/", "--")) / "snapshots" / revision
        if (path / "config.json").is_file():
            return path
    raise RetrieverUnavailable(f"Pinned snapshot {model}@{revision} is not in the local Hugging Face cache "
                               f"(searched: {', '.join(map(str, roots))})")


class ReferenceTokenizer:
    """Budget counter, loaded separately from whatever embedding model is in use."""

    def __init__(self):
        try:
            from transformers import AutoTokenizer
        except ImportError as error:
            raise RetrieverUnavailable("transformers is required to count the context budget") from error
        path = pinned_snapshot(REFERENCE_TOKENIZER, REFERENCE_TOKENIZER_REVISION)
        self.tokenizer = AutoTokenizer.from_pretrained(str(path), local_files_only=True)
        self.description = {"name": REFERENCE_TOKENIZER, "revision": REFERENCE_TOKENIZER_REVISION}

    def count(self, text):
        return len(self.tokenizer.encode(text, add_special_tokens=False, truncation=False, verbose=False))


def load_dense_encoder():
    """The comparison's encoder (token-weighted window pooling), on the pinned snapshot."""
    path = pinned_snapshot(EMBEDDING_MODEL, EMBEDDING_REVISION)
    try:
        from experiment_models import Encoder
    except ImportError as error:
        raise RetrieverUnavailable("Hybrid mode needs torch and sentence-transformers "
                                   "(install requirements-experiments.txt in the project .venv)") from error
    VECTOR_CACHE.mkdir(parents=True, exist_ok=True)
    encoder = Encoder(str(path), "cpu", VECTOR_CACHE / f"minilm_{EMBEDDING_REVISION[:12]}.sqlite")
    encoder.description = {"name": EMBEDDING_MODEL, "revision": EMBEDDING_REVISION, "device": "cpu",
                           "pooling": "token-weighted windows (experiment_models.Encoder)"}
    return encoder


def lexical_query(question, diagnosis_name=None, policy="baseline"):
    """Stop-list query, plus the complete diagnosis name kept as one phrase.

    baseline: the comparison's stop list. keep_causal_terms: the same list without causal and
    disease words (cause, disease, diagnosis, chronic...), which the failure audit showed matter.
    """
    from answer import STOP, lucene_query, words  # same query builder as the comparison
    if policy == "baseline":
        query = lucene_query(question, "")
    elif policy == "keep_causal_terms":
        stop = STOP - KEPT_TERMS
        tokens = list(dict.fromkeys(t for t in words(question) if len(t) > 2 and t not in stop))[:24]
        query = " OR ".join('"' + token + '"' for token in tokens) or '"trajectory"'
    else:
        raise ValueError(f"Unknown query policy {policy!r}; choose one of {QUERY_POLICIES}")
    if diagnosis_name:
        words = re.findall(r"[a-z0-9]+", diagnosis_name.lower())
        if words:
            query += ' OR "' + " ".join(words) + '"'
    return query


class PaperRetriever:
    """Load once (model, vectors, lexical index); then call search() per question."""

    def __init__(self, index=DEFAULT_INDEX, *, profile, mode="hybrid", encoder=None, tokenizer=None,
                 register=ROOT / "ressources/sources.json", query_policy="baseline", expansion=DEFAULT_EXPANSION):
        if mode not in MODES:
            raise ValueError(f"Unknown retrieval mode {mode!r}; choose one of {MODES}")
        if query_policy not in QUERY_POLICIES:
            raise ValueError(f"Unknown query policy {query_policy!r}; choose one of {QUERY_POLICIES}")
        if expansion not in EXPANSIONS:
            raise ValueError(f"Unknown expansion {expansion!r}; choose one of {EXPANSIONS}")
        self.query_policy = query_policy
        self.expansion = expansion
        self.profile = check_profile(profile)
        self.mode = mode
        self.index = Path(index)
        if not self.index.is_file():
            raise RetrieverUnavailable(f"Paper index not found: {self.index}")
        statuses = {s["source_id"]: s for s in json.loads(Path(register).read_text(encoding="utf-8"))["sources"]}
        self.urls = {sid: ("https://doi.org/" + s["doi"]) if s.get("doi") else s.get("publication_url")
                     for sid, s in statuses.items()}
        self.lock = threading.Lock()
        with closing(sqlite3.connect(self.index.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            self.manifest = json.loads(db.execute("SELECT value FROM metadata WHERE key='manifest'").fetchone()[0])
            chunks = [json.loads(payload) for (payload,) in db.execute("SELECT payload FROM chunks ORDER BY rowid")]
        # Eligibility is re-applied at query time, so a local index can still serve a public profile safely.
        self.chunks = [c for c in chunks if is_eligible(statuses[c["source_id"]], self.profile)]
        self.sources = sorted({c["source_id"] for c in self.chunks})
        self.texts = [plain(c["text"]) for c in self.chunks]
        self.tokenizer = tokenizer or ReferenceTokenizer()
        self.tokens = [self.tokenizer.count(text) for text in self.texts]
        # Neighbours: adjacent passages of the same source and section, in index order.
        same = lambda i, j: (0 <= j < len(self.chunks) and self.chunks[i]["source_id"] == self.chunks[j]["source_id"]
                             and self.chunks[i].get("section") == self.chunks[j].get("section"))
        self.neighbors = [[j for j in (i - 1, i + 1) if same(i, j)] for i in range(len(self.chunks))]
        self.lexical = sqlite3.connect(":memory:", check_same_thread=False)
        self.lexical.execute("CREATE VIRTUAL TABLE passages USING fts5(text)")
        self.lexical.executemany("INSERT INTO passages(rowid,text) VALUES (?,?)",
                                 [(i + 1, text) for i, text in enumerate(self.texts)])
        self.encoder = None
        if mode == "hybrid":
            self.encoder = encoder or load_dense_encoder()
            self.vectors = self.encoder.encode(self.texts)
        self.index_sha256 = sha(self.index)

    def describe(self):
        return {"mode": self.mode, "profile": self.profile, "query_policy": self.query_policy,
                "expansion": self.expansion,
                "index": self.index.resolve().relative_to(ROOT).as_posix() if self.index.resolve().is_relative_to(ROOT)
                         else str(self.index),
                "index_id": self.manifest.get("index_id"), "index_status": self.manifest.get("status"),
                "index_sha256": self.index_sha256, "sources_searched": self.sources,
                "fusion": FUSION if self.mode == "hybrid" else None,
                "embedding": getattr(self.encoder, "description", None) if self.encoder else None,
                "budget": {"max_passages": MAX_PASSAGES, "max_tokens": MAX_TOKENS,
                           "tokenizer": getattr(self.tokenizer, "description", "injected")}}

    def bm25_ranking(self, query):
        return [rowid - 1 for (rowid,) in self.lexical.execute(
            "SELECT rowid FROM passages WHERE passages MATCH ? ORDER BY bm25(passages), rowid", (query,))]

    def dense_ranking(self, question):
        import numpy as np
        scores = self.encoder.encode([question])[0] @ self.vectors.T
        return [int(i) for i in np.argsort(-scores, kind="stable")]

    @staticmethod
    def fuse(lexical, dense):
        scores = {}
        for ranking in (lexical[:FUSION["candidates_per_ranker"]], dense[:FUSION["candidates_per_ranker"]]):
            for rank, index in enumerate(ranking, 1):
                scores[index] = scores.get(index, 0.0) + 1 / (FUSION["k"] + rank)
        return sorted(scores, key=lambda index: (-scores[index], index))

    def search(self, question, diagnosis_name=None):
        """Return a self-describing packet of at most 5 passages within 4,096 reference tokens."""
        with self.lock:
            return self._search(question, diagnosis_name)

    def _search(self, question, diagnosis_name):
        query = lexical_query(question, diagnosis_name, self.query_policy)
        lexical = self.bm25_ranking(query)
        dense = self.dense_ranking(question) if self.mode == "hybrid" else None
        ranking = self.fuse(lexical, dense) if self.mode == "hybrid" else lexical
        positions = {"bm25": {i: r for r, i in enumerate(lexical, 1)},
                     "dense": {i: r for r, i in enumerate(dense, 1)} if dense else {}}
        passages, skipped, used, skipped_count, covered = [], [], 0, 0, set()
        for rank, index in enumerate(ranking, 1):
            if index in covered:
                continue  # already delivered inside an expanded passage
            unit = [index]
            if self.expansion == "neighbors":
                unit = sorted([index] + [j for j in self.neighbors[index] if j not in covered])
            text = " ".join(self.texts[i] for i in unit)
            cost = self.tokenizer.count(text) if len(unit) > 1 else self.tokens[index]
            if used + cost > MAX_TOKENS and len(unit) > 1:
                unit, text, cost = [index], self.texts[index], self.tokens[index]  # expansion is optional, the hit is not
            if used + cost > MAX_TOKENS:
                # Whole passages only: never clip evidence to fit.
                skipped_count += 1
                if len(skipped) < 20:
                    skipped.append({"chunk_id": self.chunks[index]["chunk_id"], "rank": rank, "tokens": cost})
                continue
            chunk = self.chunks[index]
            passages.append({
                "chunk_id": chunk["chunk_id"], "position": unit[0], "positions": unit, "source_id": chunk["source_id"],
                "title": chunk["title"], "doi": chunk.get("doi", ""), "url": self.urls.get(chunk["source_id"]),
                "pages": sorted({p for i in unit for p in self.chunks[i]["pages"]}), "section": chunk.get("section", ""),
                "kind": chunk.get("kind"),
                "element_ids": list(dict.fromkeys(s["element_id"] for i in unit for s in self.chunks[i]["spans"])),
                "expanded_with": [self.chunks[i]["chunk_id"] for i in unit if i != index],
                "text": text, "tokens": cost, "rank": rank,
                "bm25_rank": positions["bm25"].get(index), "dense_rank": positions["dense"].get(index),
                "review_status": "unreviewed_candidate_evidence"})
            covered.update(unit)
            used += cost
            if len(passages) == MAX_PASSAGES:
                break
        return {**self.describe(), "question": question, "diagnosis_phrase": diagnosis_name,
                "lexical_query": query, "tokens_used": used, "skipped_over_budget": skipped,
                "skipped_over_budget_count": skipped_count,
                "passages": passages}
