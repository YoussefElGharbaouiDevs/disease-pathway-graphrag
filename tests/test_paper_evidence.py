"""Check quotation provenance, scientific scope and honest evidence gaps."""

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/extraction"))
sys.path.insert(0, str(ROOT / "src/graph"))
sys.path.insert(0, str(ROOT / "src/retrieval"))
from prepare_evidence import resolve_claim
from import_evidence import load_records
from answer import render_answer, resolve_code, retrieve, select_claims


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pages, cls.claims, cls.manifest = load_records(ROOT)
        cls.page_lookup = {page["passage_id"]: page for page in cls.pages}

    def test_every_claim_has_an_exact_pinned_source_quote(self):
        self.assertEqual(len(self.pages), 165)
        self.assertEqual(len(self.claims), 27)
        for claim in self.claims:
            page = self.page_lookup[claim["passage_id"]]
            self.assertEqual(page["source_id"], claim["source_id"])
            self.assertEqual(page["source_sha256"], claim["source_sha256"])
            self.assertEqual(page["text"][claim["quote_start_char"]:claim["quote_end_char"]], claim["quote"])
            self.assertEqual(claim["clinical_review_status"], "not_reviewed")

    def test_nonexistent_quote_is_rejected(self):
        seed = json.loads((ROOT / "ressources/evidence/claims.json").read_text(encoding="utf-8"))["claims"][0]
        seed = dict(seed, quote_start="A sentence that does not occur in this paper.")
        with self.assertRaisesRegex(ValueError, "quotation start"):
            resolve_claim(seed, self.page_lookup, {}, {})

    def test_nonexistent_pair_cannot_gain_an_explanation(self):
        seeds = json.loads((ROOT / "ressources/evidence/claims.json").read_text(encoding="utf-8"))["claims"]
        seed = copy.deepcopy(next(s for s in seeds if s["claim_id"] == "C002"))
        seed["target_pairs"] = [["I70", "J44"]]
        nodes = {code: {"diagnosis_id": "S006:ICD10:" + code} for code in ["I70", "J44"]}
        with self.assertRaisesRegex(ValueError, "No actual directional pair"):
            resolve_claim(seed, self.page_lookup, nodes, {})

    def test_related_condition_is_not_promoted_to_a_cause(self):
        selected, _ = select_claims(self.claims, "E66", set())
        # Adipose aromatization is proposed to explain breast cancer, not obesity itself.
        self.assertNotIn("C015", {claim["claim_id"] for claim in selected})

    def test_conflicting_companion_is_retained(self):
        claims = copy.deepcopy(self.claims)
        companion = next(c for c in claims if c["claim_id"] == "C007")
        companion["explanation_target_codes"] = []
        companion["diagnosis_codes"] = []
        selected, _ = select_claims(claims, "J44", set())
        by_id = {c["claim_id"]: c for c in selected}
        self.assertIn("C006", by_id)
        self.assertEqual(by_id["C007"]["relevance"], "required_conflicting_evidence")

    def test_jensen_causality_limit_is_selected_without_search_ranking(self):
        for code in ("J44", "N18", "E66", "C50"):
            _, limitations = select_claims(self.claims, code, set())
            self.assertIn("C001", {c["claim_id"] for c in limitations})

    def test_forward_search_is_rejected_before_querying(self):
        for mode in ("forward", "both"):
            with self.assertRaisesRegex(ValueError, "backward"):
                retrieve("COPD", direction=mode)

    def test_renal_gap_is_explicit_and_context_is_not_a_mechanism(self):
        selected, limitations = select_claims(self.claims, "N18", {"S006:SD1:22"})
        self.assertEqual({claim["claim_id"] for claim in selected}, {"C026"})
        packet = {"diagnosis": {"code": "N18", "name": "Chronic renal failure"}, "question": "What might explain N18?",
                  "direction": "backward", "depth": 1, "paths": [], "claims": selected,
                  "related_context": [], "limitations": limitations, "observed_trajectories": [],
                  "coverage": {"has_target_mechanism_or_factor_context": False,
                               "unannotated_relationship_ids": ["S006:SD1:22"]}}
        answer = render_answer(packet)
        self.assertIn("no targeted biological mechanism", answer)
        self.assertIn("coverage gap", answer)
        self.assertIn("PDF p. 11", answer)
        self.assertNotIn("## Mechanisms and contributing factors", answer)

    def test_ambiguous_diagnosis_is_not_guessed(self):
        nodes = [{"code": "I10", "name": "Essential hypertension"}, {"code": "C50", "name": "Malignant neoplasm of breast"}]
        with self.assertRaisesRegex(ValueError, "select one diagnosis"):
            resolve_code("Explain hypertension and breast cancer", nodes)
        self.assertEqual(resolve_code("Explain hypertension and breast cancer", nodes, "C50"), "C50")


if __name__ == "__main__":
    unittest.main()
