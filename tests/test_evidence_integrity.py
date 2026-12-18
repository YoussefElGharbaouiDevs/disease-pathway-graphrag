"""Regression tests for the displayed evidence, imports and dataset boundaries."""
import base64
from copy import deepcopy
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
for folder in ("tests", "app", "src/pubmed", "src/graph", "src/generation", "src/retrieval", "src/symptoms"):
    sys.path.insert(0, str(ROOT / folder))
import answer
import chat
import explain
import explorer
import import_links
import pubmed_check as ck
import pubmed_common as pc
import pubmed_links as pl
import pubmed_read as rd
import pubmed_training as training
from test_shared_retriever import FakeClient
from test_pubmed_pipeline import ABSTRACT, FakeClient as Reader
from test_explain import FakeLLM, GOOD, reply


class IntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mapper = ck.Mapper.load()
        cls.docs = [pl.load_links(code) for code in ("C50", "I21", "I25", "J44")]

    def test_concepts_and_outcome_scope(self):
        for term, expected in [("vitamin D", None), ("vitamin D intake", "EXP:vitamin_d_intake"),
                               ("vitamin D deficiency", "DX:E55"), ("low vitamin D", "BIO:vitamin_d_level"),
                               ("inflammatory bowel disease", "COND:ibd"), ("Crohn's disease", "DX:K50"),
                               ("ulcerative colitis", "DX:K51")]:
            self.assertEqual(self.mapper.map(term), expected)
        for term, code in [("Crohn's disease", "K50"), ("ulcerative colitis", "K51"), ("IBD", None)]:
            for target in ("K50", "K51"):
                self.assertEqual(ck.on_target(term, pc.disease(target)), code == target)
        links = self.docs[0]["links"]
        self.assertEqual([l["cause_id"] for l in links if "18711029" in l["pmids"]], ["EXP:vitamin_d_intake"])
        self.assertNotIn("deficiency", " ".join(answer.literature_section(self.docs[0], "C50")).lower())
        self.assertFalse(any("25422184" in l["pmids"] for l in links))

    def test_null_positive_and_subgroups(self):
        for sentence, status in [
            ("There was no association between smoking and COPD.", "null_result"),
            ("Smoking was associated with COPD.", "kept"),
            ("Smoking was not associated with COPD in group A but increased COPD risk in group B.", "review_comparison"),
            ("Smoking was associated with COPD, whereas dust was not associated with COPD.", "kept"),
            ("Smoking was associated with a lower risk of COPD.", "kept")]:
            rel = dict(cause="smoking", sentence=sentence, outcome="COPD",
                       relation="protective" if "lower" in sentence else "associated_with")
            self.assertEqual(ck.decide(rel, {"abstract": sentence}, pc.disease("J44"), self.mapper)[0], status)

    def test_chat_target_precedence_and_missing_coverage(self):
        bot = chat.Chat()
        for old, text, target in [("C50", "What leads to COPD?", "J44"),
                                  ("J44", "what leads to breast cancer?", "C50"),
                                  ("J44", "risk factors for a heart attack?", "I21"),
                                  ("J44", "what leads to it?", "J44")]:
            result = bot.respond({"stage": "diagnosis", "code": old}, text=text)
            self.assertEqual(result["state"]["code"], target)
            if target != old:
                self.assertEqual(result["open"], target)
            self.assertIn("PMID", " ".join(result["messages"]))
            self.assertEqual(result["literature_source"]["build_id"], pl.load_links(target)["build_id"])
        old = {"stage": "diagnosis", "code": "C50"}
        self.assertIn("No PubMed", bot.respond(old, text="what leads to J45?")["messages"][-1])
        self.assertEqual(bot.respond(old, text="risk factors for C50 and J44?")["state"]["stage"], "name_choice")
        self.assertNotIn("deficiency", bot.respond(old, text="what about vitamin D intake?")["messages"][0])

    def test_polarity_units_and_quantity(self):
        src = "In 120 participants, factor A was not associated with condition B."
        items = [dict(id="Q1", kind="association_context", text=src, label="finding")]
        def errors(text):
            return explain.validate(json.dumps({"sentences": [
                dict(section="contributors", text=text, cite=["Q1"])]}), items)[1]
        self.assertFalse(errors(src.replace("participants", "people")))
        for bad in (src.replace("120", "9000"), src.replace("not ", ""), src.replace("participants", "mg")):
            self.assertTrue(errors(bad))
        self.assertFalse(explain.preserves_claim("B was higher than A", "A was higher than B"))
        self.assertFalse(explain.preserves_claim("A was lower than B", "A was higher than B"))

    def test_bad_generated_numbers_fall_back(self):
        packet = {"diagnosis": {"code": "J44", "name": "COPD"}, "paths": [],
                  "coverage": {"has_target_mechanism_or_factor_context": False, "unannotated_relationship_ids": []},
                  "claims": [{"claim_id": "C1", "claim_type": "association_context", "source_id": "S1",
                              "pdf_page": 1, "statement": "In 120 participants, factor A was associated with COPD."}],
                  "limitations": []}
        bad = reply([dict(section="contributors", cite=["C1"],
                          text="In 9000 participants, factor A was associated with COPD.")])
        llm = FakeLLM(bad, bad, bad)
        result = explain.explain(packet, llm)
        self.assertEqual(len(llm.calls), 3)
        self.assertEqual(result["status"], "fallback")
        self.assertNotIn("9000", explain.render_html(result))
        self.assertNotIn("9000", explain.render_markdown(result))

    def test_import_is_complete_and_repeatable(self):
        labels = pl.node_labels()
        batch, links, rows = pl.statements(self.docs, labels)
        self.assertEqual(rows, pl.statements(self.docs, labels)[2])
        self.assertTrue(all(r["sentence"] and r["relation"] for r in rows))
        self.assertEqual(len(rows), len({r["finding_id"] for r in rows}))
        self.assertEqual({(r["link_id"], r["pmid"]) for r in rows},
                         {(l["link_id"], p) for d in self.docs for l in d["links"] for p in l["pmids"]})
        self.assertIn("finding_id:row.finding_id", batch[-1]["statement"])
        bad = deepcopy(self.docs[0])
        bad["links"][0]["findings"].clear()
        bad["build_id"] = pl.build_id(bad)
        with self.assertRaises(ValueError):
            pl.statements([bad], labels)

    def test_article_counts_and_competing_results(self):
        for doc in self.docs:
            for link in doc["links"]:
                self.assertEqual(sum(link["designs"].values()), link["papers"])
                self.assertEqual(sum(link["paper_votes"].values()), link["papers"])
        tobacco = next(l for l in self.docs[-1]["links"] if l["cause_id"] == "EXP:tobacco_smoke")
        self.assertEqual(tobacco["papers"], 19)
        gout = next(l for l in self.docs[1]["links"] if l["cause_id"] == "DX:M10")
        self.assertEqual(gout["direction"], "mixed")
        self.assertEqual({e["relation"] for e in gout["examples"]}, {"increases_risk", "protective"})
        self.assertEqual(len([e for e in gout["findings"] if e["pmid"] == "29041963"]), 2)

    def test_graph_depth_cycles_and_direction(self):
        for depth in (1, 2, 3):
            packet = {"depth": depth, "paths": [], "literature_links": self.docs[1]}
            chains = explorer.chains_for(packet, "I21", "Heart attack")["chains"]
            self.assertTrue(all(len(c["edges"]) <= depth and c["nodes"][-1] == "DX:I21" for c in chains))
            self.assertEqual(any(c["nodes"] == ["DX:E78", "DX:I25", "DX:I21"] for c in chains), depth >= 2)
            self.assertIn("mixed", explorer.pathway_view(packet, "I21", "Heart attack"))
        packet = {"paths": [], "depth": 1, "literature_links": self.docs[0]}
        self.assertIn("lowers risk", explorer.pathway_view(packet, "C50", "Breast cancer"))
        packet = {"paths": [dict(codes=["C50", "I25", "C50"], names=["x", "y", "x"]),
                            dict(codes=["I70", "C50"], names=["x", "y"], source_rows=[23])],
                  "depth": 1, "literature_links": {"links": []}}
        chains = explorer.chains_for(packet, "C50", "Breast cancer")["chains"]
        self.assertEqual(len(chains), 1)
        self.assertEqual(chains[0]["edges"][0]["registry_row"], 23)

    def test_snapshot_never_splices_metadata(self):
        doc = deepcopy(self.docs[0])
        doc["model"] = "another run"
        doc["build_id"] = pl.build_id(doc)
        client = Mock()
        rows = pl.statements([doc], pl.node_labels())[1]
        client.query.return_value = rows
        self.assertEqual(answer.literature_links(client, "C50")["model"], self.docs[0]["model"])
        with patch.object(pl, "load_links", return_value=None):
            self.assertEqual(pl.snapshot("C50", client)["model"], "another run")
        client.query.side_effect = RuntimeError("offline")
        self.assertIn("failed", pl.snapshot("C50", client)["source"])
        bot = chat.Chat()
        with patch.object(pl, "load_links", side_effect=[doc, self.docs[0]]):
            self.assertNotEqual(bot.literature("C50")["build_id"], bot.literature("C50")["build_id"])

    def test_training_is_disjoint_and_manifest_is_required(self):
        held, _ = training.holdout(pc.RES / "testset")
        self.assertEqual(len(held), 35)
        for p in (pc.DATA / "training").glob("*/*.jsonl"):
            rows = pc.read_jsonl(p)
            self.assertFalse(held & {r["pmid"] for r in rows})
            self.assertEqual(pc.digest(rows), pc.load_json(p.with_suffix(".manifest.json"))["training_sha256"])
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "training.jsonl"
            rows = [dict(pmid="0" + next(iter(held)), code="C50", relations=[])]
            with self.assertRaises(FileNotFoundError):
                training.export(rows, out, "model", [], Path(tmp))
            self.assertEqual(training.export(rows, out, "model", [])["training"], 0)

    def test_benchmark_is_disease_specific(self):
        for doc in self.docs:
            note = explorer.benchmark_note(doc)
            if doc["disease"] == "J44":
                for expected in ("J44", "Claude", "35 abstracts", "0.75"):
                    self.assertIn(expected, note)
            else:
                self.assertEqual(note, "")
        self.assertEqual(explorer.benchmark_note({}), "")

    def test_coverage_and_resume(self):
        doc, _ = ck.check("J44", [dict(pmid="1")], [], self.mapper)
        self.assertEqual(doc["summary"]["checked_pmids"], 0)
        self.assertTrue(doc["summary"]["partial"])
        self.assertEqual(self.docs[-1]["checked_pmids"], 298)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows.jsonl"
            rows = [dict(ABSTRACT, pmid=str(i)) for i in range(2)]
            def run(answer, **opts):
                return rd.run("J44", Reader([answer]), out=path, abstracts=rows, log=lambda _: None, **opts)
            run("bad")
            run("[]", retry_errors=True, pmids=["0"])
            self.assertTrue(next(r for r in pc.read_jsonl(path) if r["pmid"] == "1")["error"])
            before = path.read_bytes()
            rows[0]["abstract"] += " Edited."
            self.assertEqual(run("bad")["errors"], 1)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(run("[]")["read"], 1)
            with patch.object(rd, "load_prompt", return_value=("reader-next", "changed")):
                self.assertEqual(run("[]")["read"], 2)

    def test_missing_sources_cannot_replace_outputs(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(pc, "DATA", Path(tmp)), patch.object(pc, "LOCAL", Path(tmp)):
            out = pc.DATA / "checked/J44/demo.json"
            pc.write_json(out, {"links": ["previous"], "summary": {"checked_pmids": 1, "partial": True}})
            before = out.read_bytes()
            pc.write_jsonl(pc.read_path("J44", "demo"), [{"pmid": "1", "relations": []}])
            with self.assertRaises(SystemExit):
                ck.run("J44", "demo", allow_partial=True)
            self.assertEqual(out.read_bytes(), before)
            self.assertIsNone(pl.pick_model("J44"))
            self.assertEqual(pl.pick_model("J44", allow_partial=True)[0], out)

    def test_review_holds_are_not_exported_as_negative_examples(self):
        for path in (pc.DATA / "checked").glob("*/*.json"):
            doc = pc.load_json(path)
            review = {r["pmid"] for r in doc["decisions"] if r["decision"].startswith("review_")}
            target = pc.DATA / "training" / path.parent.name / (path.stem + ".jsonl")
            self.assertFalse(review & {r["pmid"] for r in pc.read_jsonl(target)})
            self.assertEqual(pc.digest(training.from_checked(doc)), pc.load_json(target.with_suffix(".manifest.json"))["input_sha256"])

    def test_invalid_review_rejected(self):
        for key, value in [("status", "unreviewed"), ("clinical_review_status", "unknown"),
                           ("clinical_review_status", None), ("date", "invalid"), ("reviewer", "")]:
            data = import_links.load()
            data["review"][key] = value
            self.assertTrue(import_links.validate(data, import_links.load_claims(), import_links.load_diagnosis_codes()))

        broken = import_links.load()
        broken["review"].pop("clinical_review_status")
        with patch.object(import_links, "load", return_value=broken), patch("neo4j_client.Client") as client:
            with self.assertRaises(ValueError):
                import_links.run()
            client.assert_not_called()

    def test_lock_checks_more_than_hash(self):
        rc = pc.load_json(ROOT / "evaluation/v1_2/final_configuration.json")["retrieval_configuration"]
        model = rc["embedding"]
        search = dict(index_id=rc["index_id"], index_sha256=rc["index_sha256"], profile="local", mode="hybrid",
                      sources_searched=list(range(16)), expansion="neighbors", query_policy="baseline", fusion=rc["fusion"],
                      budget=dict(rc["budget"], tokenizer=dict(name=model["model"], revision=model["revision"])),
                      embedding=dict(model, name=model["model"], pooling="token-weighted windows"))
        self.assertEqual(answer.locked_status(search), "locked configuration")
        for field in (dict(mode="bm25_diagnostic"), dict(profile="public"), dict(expansion=None), dict(embedding=None)):
            self.assertNotEqual(answer.locked_status(dict(search, **field)), "locked configuration")


class SmokeTests(unittest.TestCase):
    def test_research_navigation_and_download(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), explorer.Handler)
        server.paper_retriever = Mock()
        server.paper_retriever.search.return_value = dict(mode="bm25_diagnostic", profile="public",
                                                        passages=[], sources_searched=[], index_id="fixture")
        server.claim_map = {"mappings": []}
        server.llm = FakeLLM(reply(GOOD))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        def get(path):
            with urlopen(f"http://127.0.0.1:{server.server_port}/{path}", timeout=10) as response:
                return response.read().decode()
        try:
            with patch.object(explorer, "Client", FakeClient):
                page = get("?disease=J44&depth=1&details=1")
                self.assertIn('name="details" value="1"', page)
                self.assertIn("details=1&explain=1", page)
                self.assertIn('id="chat"', page)
                self.assertIn('details: "1"', get("explorer.js"))
                shown = get("?disease=J44&depth=1&details=1&explain=1")
                download = base64.b64decode(re.search('base64,([^"]+)', shown)[1]).decode()
                self.assertIn(GOOD[0]["text"], download)
                self.assertIn("Explorer connections", download)
                self.assertEqual(len(server.llm.calls), 1)
                packet = json.loads(get("evidence.json?disease=I21&depth=1"))
                self.assertTrue(all(len(c["edges"]) == 1 for c in packet["pathway"]["chains"]))
                self.assertIn(packet["literature_links"]["build_id"], get("export?disease=I21&depth=1"))
        finally:
            server.shutdown()
            server.server_close()
