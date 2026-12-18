"""Step 1 acceptance: one shared retriever behind the explorer and the development runner.

Neo4j is replaced by a fake client serving the real reviewed claims and page texts, and the
dense model by a deterministic stub, so these tests run without the database or model
weights. The live hybrid run on the pinned MiniLM is a separate manual acceptance step.
"""
import csv
import hashlib
import html
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.request import urlopen
from http.server import ThreadingHTTPServer

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for folder in ("app", "src/retrieval", "src/evaluation", "src/extraction"):
    sys.path.insert(0, str(ROOT / folder))
import answer
import explorer
import paper_retriever
from paper_retriever import PaperRetriever, RetrieverUnavailable
import run_development
import claim_mapping
from build_paper_index import plain

INDEX = paper_retriever.DEFAULT_INDEX


class StubEncoder:
    """Deterministic hashed bag-of-words vectors. token_count must never be used for budgeting."""
    description = {"name": "stub-hashed-bow"}

    def encode(self, texts):
        vectors = np.zeros((len(texts), 256), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in plain(text).lower().split():
                vectors[row, int(hashlib.md5(word.encode()).hexdigest(), 16) % 256] += 1
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        return vectors / np.maximum(norms, 1e-12)

    def token_count(self, text):
        raise AssertionError("The embedding tokenizer must not be used for the context budget")


class StubTokenizer:
    description = {"name": "stub-reference", "revision": "test"}

    def count(self, text):
        return max(1, len(text) // 4)


class FakeClient:
    """Answers the four Cypher reads answer.retrieve makes, from the real local evidence files."""

    def __init__(self, *args, **kwargs):
        with open(ROOT / "data/extracted/diagnoses.csv", encoding="utf-8-sig", newline="") as stream:
            self.diagnoses = [{"code": r["code"], "name": r["name"]} for r in csv.DictReader(stream)]
        pages = {json.loads(l)["passage_id"]: json.loads(l)
                 for l in (ROOT / "data/extracted/paper_passages.jsonl").read_text(encoding="utf-8").splitlines()}
        self.rows = []
        for line in (ROOT / "data/reviewed/paper_claims.jsonl").read_text(encoding="utf-8").splitlines():
            claim = json.loads(line)
            claim.setdefault("companion_claim_ids", [])
            page = pages[claim["passage_id"]]
            self.rows.append({"c": claim, "source_text": page["text"], "page": page["pdf_page"],
                              "doi": claim["source_doi"], "source_id": claim["source_id"],
                              "sha": claim["source_sha256"], "file": claim["source_file"]})

    def query(self, statement, parameters=None):
        if "MATCH (d:Diagnosis" in statement:
            return [dict(d) for d in self.diagnoses]
        if "MATCH (c:EvidenceClaim" in statement:
            return json.loads(json.dumps(self.rows))
        if "MATCH p=(earlier" in statement:
            if "*1]" in statement and parameters["id"] == "S006:ICD10:J44":
                return [{"codes": ["I70", "J44"], "names": ["Atherosclerosis", "Chronic obstructive pulmonary disease"],
                         "relationship_ids": ["S006:SD1:2134"], "relative_risks_reported": [2.0],
                         "patient_counts": [1000], "source_rows": [2134], "hops": 1}]
            return []
        if "MATCH (t:Trajectory" in statement:
            return []
        if "MATCH (l:Link" in statement:
            return fake_links(parameters["id"].split(":")[-1])
        if "MATCH (l:PubMedLink" in statement:          # not imported: the explorer falls back to the built file
            return []
        raise AssertionError("Unexpected query: " + statement[:60])


def fake_links(code):
    """What LINK_QUERY returns, computed from the reviewed links file with the same backward-only rule."""
    sys.path.insert(0, str(ROOT / "src/graph"))
    import import_links
    data, claims = import_links.load(), import_links.load_claims()
    nodes = {n["id"]: n["name"] for n in data["nodes"]}
    names = import_links.load_diagnosis_codes()
    out = []
    for link in data["links"]:
        if link["link_id"] not in import_links.links_for(data, code):
            continue
        claim = claims[link["claim_id"]]
        contra = link.get("contradicted_by")
        out.append({"link_id": link["link_id"], "type": link["type"], "wording": link["wording"],
                    "population": link.get("population"), "scope_note": link.get("scope_note"),
                    "open_review_note": link.get("open_review_note"), "review_status": "author_reviewed",
                    "reviewer": "Project author", "review_date": "2026-11-25", "claim_id": link["claim_id"],
                    "source_id": claim["source_id"], "pdf_page": claim["pdf_page"], "source_doi": claim["source_doi"],
                    "pair_earlier": [names[link["pair_earlier"]]] if link.get("pair_earlier") else [],
                    "sources": sorted(nodes[f] for f in link["from"]), "mechanisms": sorted(nodes[m] for m in link.get("via", [])),
                    "targets": sorted(nodes.get(t) or names[t] for t in link["to"]),
                    "conflicts": [contra["wording"]] if contra else []})
    return out


def make_retriever(profile="local", mode="hybrid"):
    return PaperRetriever(INDEX, profile=profile, mode=mode,
                          encoder=StubEncoder() if mode == "hybrid" else None, tokenizer=StubTokenizer())


class SharedRetrieverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.retriever = make_retriever()

    def serve(self, path):
        server = ThreadingHTTPServer(("127.0.0.1", 0), explorer.Handler)
        server.paper_retriever = self.retriever
        server.claim_map = answer.load_claim_map(self.retriever)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.object(explorer, "Client", FakeClient):
                with urlopen(f"http://127.0.0.1:{server.server_address[1]}{path}") as response:
                    return response.read().decode("utf-8")
        finally:
            server.shutdown()
            server.server_close()

    def test_explorer_and_runner_call_the_same_retriever(self):
        self.assertIs(explorer.PaperRetriever, paper_retriever.PaperRetriever)
        self.assertIs(run_development.shared, paper_retriever)
        original = PaperRetriever.search
        with patch.object(PaperRetriever, "search", autospec=True, side_effect=original) as spy:
            self.serve("/evidence.json?disease=J44&depth=1")
            explorer_calls = spy.call_count
            with tempfile.TemporaryDirectory() as temp:
                run_development.run(self.retriever, use_graph=False, output_root=temp)
        self.assertEqual(explorer_calls, 1)
        self.assertEqual(spy.call_count, explorer_calls + 20)
        self.assertTrue(all(call.args[0] is self.retriever for call in spy.call_args_list))

    def test_page_shows_literature_links_and_says_when_not_imported(self):
        if not (ROOT / "data/pubmed/links/J44.json").exists():
            self.skipTest("no built literature links")
        page = self.serve("/?disease=J44&depth=1&details=1")
        self.assertIn("What the literature links to COPD", page)
        self.assertIn("Not reviewed by a person", page)
        self.assertIn("local file (no graph links)", page)
        self.assertIn("https://pubmed.ncbi.nlm.nih.gov/", page)

    def test_first_screen_offers_only_the_disease_options(self):
        page = self.serve("/")
        self.assertIn("Which disease do you want to explore?", page)
        self.assertIn('href="/?disease=J44"', page)
        self.assertNotIn("Factors linked to", page)                          # results appear only after a choice

    def test_default_page_is_the_simple_demo_view(self):
        if not (ROOT / "data/pubmed/links/J44.json").exists():
            self.skipTest("no built literature links")
        page = self.serve("/?disease=J44&depth=1")
        self.assertIn("Factors linked to COPD", page)
        self.assertIn("Other diagnoses linked to COPD", page)
        self.assertIn("Full research view", page)
        self.assertIn("Choose a disease", page)
        self.assertIn('<section class="card pathways">', page)            # chains of nodes leading to the disease
        self.assertIn('href="/?disease=C50"', page)                      # diseases are buttons
        self.assertNotIn('placeholder="A diagnosis', page)               # nothing to type on the simple page
        self.assertNotIn("Raw search results for reviewers", page)       # research details stay in the full view
        self.assertNotIn("more often followed by", page)                 # no registry numbers on the simple page

    def test_copd_returns_unreviewed_candidates_outside_claim_pages_and_off_the_arrows(self):
        packet = json.loads(self.serve("/evidence.json?disease=J44&depth=1"))
        candidates = packet["candidate_evidence"]
        self.assertEqual(candidates["review_status"], "unreviewed_candidate_evidence")
        outside = [p for p in candidates["passages"] if p["outside_claim_backed_pages"]]
        self.assertTrue(outside, "expected a passage from a page that backs no shown claim")
        for passage in outside:
            self.assertEqual(passage["review_status"], "unreviewed_candidate_evidence")
            self.assertTrue(passage["url"] and passage["pages"] and passage["element_ids"])
        page = self.serve("/?disease=J44&depth=1&details=1")
        arrows = page.split('<h2>Link evidence</h2>', 1)[1].split("</aside>", 1)[0]
        self.assertNotIn("Unreviewed candidate", arrows)
        for passage in outside:
            self.assertNotIn(html.escape(passage["text"][:80], quote=True), arrows)
        self.assertIn('<details class="card candidates"><summary>Raw search results for reviewers', page)  # folded away
        self.assertIn("Unreviewed · not explanations", page)
        self.assertEqual(page.count("Unreviewed · not explanations"), 1)                               # warned once
        self.assertIn("mode: <b>hybrid</b>", page)
        markdown = answer.render_answer(packet)
        self.assertIn("## Unreviewed candidate passages (search results, not explanations)", markdown)
        self.assertIn("not the scientific literature in general", markdown)

    def test_reviewed_claim_inside_a_candidate_is_not_shown_twice(self):
        claims = [r["c"] for r in FakeClient().rows]
        mapping = answer.load_claim_map(self.retriever)
        target = next(m for m in mapping["mappings"] if m["claim_id"] == "C004")
        chunk = next(c for c in self.retriever.chunks
                     if {s["element_id"] for s in target["spans"]} <= {s["element_id"] for s in c["spans"]})
        passage = {"source_id": chunk["source_id"], "pages": chunk["pages"], "text": plain(chunk["text"]),
                   "element_ids": [s["element_id"] for s in chunk["spans"]]}
        labelled = answer.label_candidates([passage], mapping, claims, {"C004"})[0]
        self.assertIn("C004", labelled["overlaps_reviewed_claims"])
        self.assertEqual(labelled["overlapping_claims_shown_above"], [cid for cid in labelled["overlaps_reviewed_claims"]
                                                                       if cid == "C004"])
        section = "\n".join(answer.candidate_section({"mode": "hybrid", "profile": "local", "sources_searched": ["S006"],
                                                      "index_id": "x", "index_status": "y",
                                                      "passages": [dict(labelled, url=None, title="t")]}))
        self.assertIn("shown above; not repeated here", section)
        self.assertNotIn(passage["text"][:60], section)

    def test_hybrid_fails_loudly_without_the_pinned_model(self):
        with tempfile.TemporaryDirectory() as temp, \
                patch.dict(os.environ, {"HF_HUB_CACHE": temp}), \
                patch.object(paper_retriever.Path, "home", return_value=Path(temp)):
            os.environ.pop("HF_HOME", None)
            with self.assertRaises(RetrieverUnavailable):
                PaperRetriever(INDEX, profile="local", mode="hybrid", tokenizer=StubTokenizer())

    def test_bm25_diagnostic_results_are_labelled(self):
        packet = make_retriever(mode="bm25_diagnostic").search("smoking and COPD")
        self.assertEqual(packet["mode"], "bm25_diagnostic")
        self.assertIsNone(packet["fusion"])
        self.assertIsNone(packet["embedding"])
        self.assertTrue(all(p["dense_rank"] is None for p in packet["passages"]))

    def test_budget_uses_the_reference_tokenizer(self):
        tokenizer = StubTokenizer()
        packet = self.retriever.search("chronic kidney disease risk factors", "Chronic renal failure")
        self.assertLessEqual(len(packet["passages"]), paper_retriever.MAX_PASSAGES)
        self.assertLessEqual(packet["tokens_used"], paper_retriever.MAX_TOKENS)
        for passage in packet["passages"]:
            self.assertEqual(passage["tokens"], tokenizer.count(passage["text"]))
        limits = json.loads((ROOT / "evaluation/v1/rubric.json").read_text(encoding="utf-8"))["context_limits"]
        self.assertEqual(limits["max_tokens"], paper_retriever.MAX_TOKENS)
        self.assertEqual(limits["max_returned_passages"], paper_retriever.MAX_PASSAGES)
        self.assertEqual(limits["reference_tokenizer"], paper_retriever.REFERENCE_TOKENIZER)
        self.assertEqual(limits["reference_tokenizer_revision"], paper_retriever.REFERENCE_TOKENIZER_REVISION)

    def test_diagnosis_name_is_kept_as_one_phrase(self):
        query = paper_retriever.lexical_query("What could have contributed to J44?",
                                              "Chronic obstructive pulmonary disease")
        self.assertIn('"chronic obstructive pulmonary disease"', query)

    def test_public_profile_excludes_local_research_passages(self):
        public = make_retriever(profile="public", mode="bm25_diagnostic")
        self.assertFalse({"S016", "S018"} & set(public.sources))
        packet = public.search("canakinumab placebo group trial participants")
        self.assertFalse({"S016", "S018"} & {p["source_id"] for p in packet["passages"]})


class ComparisonOptionTests(unittest.TestCase):
    def test_keep_causal_terms_policy_retains_causal_words_only_when_asked(self):
        question = "Why does an earlier registry diagnosis not establish a cause of chronic disease?"
        baseline = paper_retriever.lexical_query(question)
        kept = paper_retriever.lexical_query(question, policy="keep_causal_terms")
        self.assertNotIn('"cause"', baseline)
        for word in ("cause", "chronic", "disease", "diagnosis"):
            self.assertIn(f'"{word}"', kept)
        with self.assertRaises(ValueError):
            paper_retriever.lexical_query(question, policy="anything")

    def test_neighbour_expansion_stays_in_section_and_budget(self):
        retriever = PaperRetriever(INDEX, profile="local", mode="bm25_diagnostic", tokenizer=StubTokenizer(),
                                   expansion="neighbors")
        packet = retriever.search("obesity insulin resistance diabetes pathways")
        self.assertEqual(packet["expansion"], "neighbors")
        self.assertLessEqual(len(packet["passages"]), paper_retriever.MAX_PASSAGES)
        self.assertLessEqual(packet["tokens_used"], paper_retriever.MAX_TOKENS)
        seen = set()
        for passage in packet["passages"]:
            units = passage["positions"]
            self.assertEqual(units, list(range(units[0], units[-1] + 1)))  # contiguous
            self.assertFalse(seen & set(units))                              # never delivered twice
            seen.update(units)
            chunks = [retriever.chunks[i] for i in units]
            self.assertEqual(len({(c["source_id"], c.get("section")) for c in chunks}), 1)
            self.assertEqual(passage["tokens"], StubTokenizer().count(passage["text"]))

    def test_defaults_are_the_locked_configuration(self):
        retriever = PaperRetriever(profile="local", mode="bm25_diagnostic", tokenizer=StubTokenizer())
        packet = retriever.search("smoking and COPD")
        self.assertEqual((packet["query_policy"], packet["expansion"]), ("baseline", "neighbors"))
        self.assertEqual(retriever.index.resolve(), paper_retriever.SELECTED_INDEX.resolve())

    def test_expansion_can_be_switched_off_for_comparisons(self):
        retriever = PaperRetriever(paper_retriever.BASELINE_INDEX, profile="local", mode="bm25_diagnostic",
                                   tokenizer=StubTokenizer(), expansion=None)
        packet = retriever.search("smoking and COPD")
        self.assertTrue(all(p["positions"] == [p["position"]] and not p["expanded_with"] for p in packet["passages"]))


class RunnerTests(unittest.TestCase):
    def test_supplied_claims_never_count_as_retrieval_and_reserved_is_never_loaded(self):
        retriever = make_retriever(mode="bm25_diagnostic")
        packet = {"candidate_evidence": {"passages": []}, "diagnosis": {"code": "E11"},
                  "claims": [{"claim_id": "C011"}, {"claim_id": "C013"}], "limitations": []}
        opened = []
        original_read = Path.read_text
        def watch(path, *args, **kwargs):
            opened.append(path.name)
            return original_read(path, *args, **kwargs)
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(run_development, "graph_answer", return_value=packet), \
                patch.object(run_development, "load_questions", wraps=run_development.load_questions) as loader, \
                patch.object(Path, "read_text", watch), \
                patch("answer.load_claim_map", return_value={"mappings": []}):
            result, _ = run_development.run(retriever, use_graph=True, output_root=temp)
        loader.assert_called_once_with("development")
        self.assertNotIn("reserved_final.json", opened)
        dev01 = next(c for c in result["cases"] if c["case_id"] == "DEV01")
        self.assertEqual(dev01["retrieved_strict"], [])
        self.assertFalse(dev01["pass_retrieved_strict"])
        self.assertTrue(dev01["pass_supplied"])
        self.assertTrue(dev01["pass_combined"])
        self.assertEqual(result["summary"]["supported_cases"], 16)


class ClaimMappingTests(unittest.TestCase):
    def test_all_27_claims_resolve_in_the_index(self):
        data = claim_mapping.load(index=INDEX)
        self.assertEqual(data["unmapped"], [])
        self.assertEqual(len(data["mappings"]), 27)
        rebuilt = claim_mapping.build(INDEX)
        self.assertEqual(rebuilt["unmapped"], [])
        self.assertEqual(rebuilt["counts"], {"exact": 24, "normalized": 2, "multi_element": 1})
        import sqlite3
        db = sqlite3.connect(INDEX.resolve().as_uri() + "?mode=ro", uri=True)
        elements = {k: json.loads(v) for k, v in db.execute("SELECT id, payload FROM elements")}
        claims = {json.loads(l)["claim_id"]: json.loads(l) for l in
                  (ROOT / "data/reviewed/paper_claims.jsonl").read_text(encoding="utf-8").splitlines()}
        for record in rebuilt["mappings"]:
            joined = "".join(plain(elements[s["element_id"]]["text"])[s["plain_start"]:s["plain_end"]]
                             for s in record["spans"])
            self.assertEqual(claim_mapping.squeeze(joined)[0],
                             claim_mapping.squeeze(plain(claims[record["claim_id"]]["quote"]))[0])
            self.assertTrue(record["page_consistent"] and record["returnable"])


if __name__ == "__main__":
    unittest.main()
