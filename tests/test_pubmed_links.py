"""Step 5 of the PubMed pipeline: display links, Neo4j statements, explorer panel and chat answers."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in ("src/pubmed", "src/symptoms", "src/graph"):
    sys.path.insert(0, str(ROOT / folder))
import pubmed_links as pl


def checked_link(cause, relation, pmids, designs=None, sentence="s"):
    return {"cause_id": cause, "relation": relation, "papers": len(pmids), "pmids": pmids,
            "designs": designs or {"cohort": len(pmids)}, "examples": [{"pmid": pmids[0], "sentence": sentence}],
            "cause_texts": [cause.lower()]}


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.checked = {"links": [
            checked_link("EXP:tobacco_smoke", "increases_risk", ["1", "2", "3", "4", "5"]),
            checked_link("EXP:tobacco_smoke", "associated_with", ["5", "6"]),         # PMID 5 counted once
            checked_link("EXP:tobacco_smoke", "protective", ["7"]),
            checked_link("BEH:alcohol", "increases_risk", ["8", "9"]),
            checked_link("BEH:alcohol", "protective", ["10"]),
            checked_link(pl.GENE_NODE, "increases_risk", [str(i) for i in range(20, 40)]),
            checked_link("DX:J45", "increases_risk", ["11"]),
            checked_link("DX:F10", "increases_risk", ["12"]),
        ]}
        pairs = {("F10", "J44"): {"n_patients": "1234", "relative_risk": "2.345", "source_row": "99"}}
        for group in self.checked["links"]:
            group["findings"] = []
            for key in group["pmids"]:
                item = dict(pmid=key, relation=group["relation"], cause=group["cause_id"], outcome="COPD",
                            study_design="cohort", sentence="A supporting sentence for this finding.")
                group["findings"].append(dict(item, finding_id=pl.pc.digest(["J44", group["cause_id"], item])))
        self.links = pl.build_links(self.checked, "J44", {"EXP:tobacco_smoke": "Tobacco smoke"}, pairs)
        self.by = {l["cause_id"]: l for l in self.links}

    def test_one_link_per_cause_counting_distinct_papers(self):
        smoke = self.by["EXP:tobacco_smoke"]
        self.assertEqual(smoke["papers"], 7)
        self.assertEqual(smoke["types"], {"increases_risk": 5, "associated_with": 2, "protective": 1})
        self.assertEqual(smoke["direction"], "increases_risk")       # 5 against 1 is not "mixed"
        self.assertEqual(self.by["BEH:alcohol"]["direction"], "mixed")   # 2 against 1 is
        self.assertEqual(smoke["confidence"], "high")
        self.assertEqual(smoke["status"], "automatic")

    def test_gene_variants_come_last_whatever_their_count(self):
        self.assertTrue(self.links[-1]["genetic_variants"])
        self.assertEqual(self.links[0]["cause_id"], "EXP:tobacco_smoke")

    def test_registry_agreement_only_for_diagnoses(self):
        self.assertIsNone(self.by["EXP:tobacco_smoke"]["jensen"])
        self.assertEqual(self.by["DX:J45"]["jensen"], {"found": False})
        self.assertEqual(self.by["DX:F10"]["jensen"], {"found": True, "patients": 1234, "relative_risk": 2.35, "source_row": "99"})

    def test_statements_are_backward_only_and_schema_comes_first(self):
        doc = {"disease": "J44", "model": "m", "test_score": None, "review_status": "automatic", "links": self.links}
        doc["build_id"] = pl.build_id(doc)
        batch, links, papers = pl.statements([doc], {"EXP:tobacco_smoke": "Exposure", "BEH:alcohol": "Behaviour"})
        first_write = next(i for i, s in enumerate(batch) if not s["statement"].startswith("CREATE CONSTRAINT"))
        self.assertTrue(all(not s["statement"].startswith("CREATE CONSTRAINT") for s in batch[first_write:]))
        self.assertEqual({l["to_id"] for l in links}, {"S006:ICD10:J44"})             # every link ends at FINAL
        self.assertEqual(next(l for l in links if l["cause_id"] == "DX:F10")["from_dx"], "S006:ICD10:F10")
        self.assertEqual(len({p["pmid"] for p in papers}), 32)
        self.assertIn("DETACH DELETE", batch[first_write]["statement"])                 # rebuild, no stale links


class ExplorerTests(unittest.TestCase):
    def test_panel_labels_automatic_links_and_folds_gene_variants(self):
        sys.path.insert(0, str(ROOT / "app"))
        try:
            import explorer
        except (ImportError, SyntaxError) as error:  # needs the retrieval stack and Python 3.12
            self.skipTest(f"explorer not importable here: {error}")
        links = BuildTests("setUp")
        links.setUp()
        lit = {"links": links.links, "source": "neo4j", "model": "qwen", "abstracts_read": 300,
               "test_score": {"precision": 0.75, "recall": 0.63, "f1": 0.68}}
        html = explorer.literature_view(lit, "COPD <test>")
        self.assertIn("Not reviewed by a person", html)
        self.assertIn("COPD &lt;test&gt;", html)
        self.assertIn('class="genes"', html)
        self.assertLess(html.index("Tobacco smoke"), html.index("Candidate-gene variants"))
        self.assertIn("https://pubmed.ncbi.nlm.nih.gov/1/", html)
        self.assertEqual(explorer.literature_view({"links": []}, "x"), "")


class ChatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from chat import Chat
        cls.chat = Chat()
        if not pl.load_links("J44"):
            raise unittest.SkipTest("no built literature links for J44")

    def test_what_leads_to_it_lists_factors_without_genes_first(self):
        r = self.chat.respond({"stage": "diagnosis", "code": "J44"}, text="what leads to it?")
        text = "\n".join(r["messages"])
        self.assertIn("Tobacco smoke raises the risk of COPD", text)
        self.assertIn("not reviewed by a person", text)
        self.assertNotIn("Candidate-gene variants raises", text)

    def test_a_cause_question_naming_the_disease_answers_directly(self):
        for text in ("what leads to COPD?", "What the literature links to COPD", "risk factors for copd"):
            r = self.chat.respond(text=text)
            self.assertEqual(r["open"], "J44", text)
            self.assertIn("Tobacco smoke raises the risk of COPD", "\n".join(r["messages"]), text)

    def test_a_named_factor_is_answered_from_the_literature(self):
        r = self.chat.respond({"stage": "diagnosis", "code": "J44"}, text="what about air pollution?")
        self.assertTrue(any("PubMed paper" in m and "PMID" in m for m in r["messages"]))

    def test_literature_diseases_are_suggested(self):
        self.assertIn("J44", [s["code"] for s in self.chat.suggestions()])


if __name__ == "__main__":
    unittest.main()
