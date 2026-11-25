"""Step 4b: reviewed links are valid, backward-only, and shown with their review status."""
import copy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
for folder in ("src/graph", "src/retrieval", "tests", "app"):
    sys.path.insert(0, str(ROOT / folder))
import import_links as il


class ReviewedLinksTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data, cls.claims, cls.dx = il.load(), il.load_claims(), il.load_diagnosis_codes()

    def test_file_is_valid_and_matches_the_review(self):
        self.assertEqual(il.validate(self.data, self.claims, self.dx), [])
        links = {l["link_id"]: l for l in self.data["links"]}
        self.assertEqual(sum(l["status"] == "accepted" for l in links.values()), 15)
        self.assertEqual(links["L04"]["status"], "rejected")
        self.assertEqual(self.data["review"]["clinical_review_status"], "not_reviewed")
        self.assertNotIn("I10", links["L11"]["to"])                                  # decision L11
        self.assertNotIn("B18", links["L05"]["from"] + links["L05"]["to"])          # decision L05

    def test_validation_refuses_bad_links(self):
        def broken(change):
            data = copy.deepcopy(self.data)
            change(next(l for l in data["links"] if l["link_id"] == "L02"))
            return il.validate(data, self.claims, self.dx)
        self.assertTrue(broken(lambda l: l.update(claim_id="C999")))
        self.assertTrue(broken(lambda l: l.update(type="CAUSAL_FINDING")))
        self.assertTrue(broken(lambda l: l.update(to=["Z99"])))
        self.assertTrue(broken(lambda l: l.update(wording="")))
        self.assertTrue(broken(lambda l: l.update(**{"from": ["EXP:unknown"]})))

    def test_backward_only(self):
        self.assertEqual(il.links_for(self.data, "I70"), [])          # L01 belongs to the pair's later diagnosis
        self.assertIn("L01", il.links_for(self.data, "J44"))
        self.assertEqual(il.links_for(self.data, "K76"), [])
        self.assertIn("L08", il.links_for(self.data, "E11"))            # through the composite outcome
        bad = copy.deepcopy(self.data)
        next(l for l in bad["links"] if l["link_id"] == "L01")["to"].append("I70")
        self.assertTrue(any("later diagnosis" in e for e in il.validate(bad, self.claims, self.dx)))

    def test_schema_and_writes_go_in_separate_transactions(self):
        # Live run, 25 November 2026: Neo4j refused a write after a schema change in the same transaction.
        batch = il.statements(self.data, self.claims)[0]
        schema = [s for s in batch if il.is_schema(s)]
        writes = [s for s in batch if not il.is_schema(s)]
        self.assertTrue(schema and writes)
        self.assertTrue(all("CONSTRAINT" in s["statement"] for s in schema))
        self.assertFalse(any("CONSTRAINT" in s["statement"] for s in writes))

    def test_link_query_is_anchored_on_final(self):
        self.assertIn("MATCH (final:Diagnosis {diagnosis_id:$id})", il.LINK_QUERY)
        self.assertIn("status:'accepted'", il.LINK_QUERY)
        self.assertIn("-[:TO]->(t)", il.LINK_QUERY)

    def test_explorer_shows_links_with_review_status_and_conflict(self):
        import explorer
        from test_shared_retriever import fake_links
        html = explorer.links_view(fake_links("J44"))
        self.assertIn("not clinically reviewed", html)
        self.assertIn("Hepatitis C infection", html)
        self.assertIn("Conflicting evidence", html)
        self.assertEqual(explorer.links_view([]), "")
        self.assertNotIn("→", html)                                            # no arrow implying 'leads to'
        self.assertIn("is a possible shared cause of</span> Atherosclerosis and", html)
        self.assertIn("is associated with", html)


if __name__ == "__main__":
    unittest.main()
