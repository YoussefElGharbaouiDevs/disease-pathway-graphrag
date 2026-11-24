"""Step 6 runner: featured ranking is reproducible and failures are summarised by check."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/evaluation"))
import run_explanations as run


class FeaturedTests(unittest.TestCase):
    def test_ranking_uses_target_claims_and_ignores_limitations(self):
        claims = [
            {"claim_type": "proposed_mechanism", "explanation_target_codes": ["A"]},
            {"claim_type": "contributing_factor", "explanation_target_codes": ["A", "B"]},
            {"claim_type": "proposed_mechanism", "explanation_target_codes": ["B"]},
            {"claim_type": "study_limitation", "explanation_target_codes": ["C", "C"]},
            {"claim_type": "study_limitation", "explanation_target_codes": ["C"]},
            {"claim_type": "proposed_mechanism", "explanation_target_codes": ["D"]},
        ]
        self.assertEqual([c for c, _, _ in run.featured(claims)], ["A", "B", "D"])
        self.assertEqual([c for c, _, _ in run.featured(claims, graph_codes={"B", "D"})], ["B", "D"])
        self.assertEqual(run.featured(claims, n=1), [("A", 2, ["contributing_factor", "proposed_mechanism"])])

    def test_real_claims_give_seven_featured_diagnoses(self):
        chosen = [c for c, _, _ in run.featured(run.load_claims())]
        self.assertEqual(chosen, ["I25", "J44", "I63", "C50", "E11", "I50", "K76"])


class SummaryTests(unittest.TestCase):
    def test_check_names_group_errors_and_provider_errors_are_separate(self):
        self.assertEqual(run.check_name("Sentence 2 (contributors): words not supported by the cited evidence: a, b."),
                         "words not supported by the cited evidence")
        self.assertEqual(run.check_name("Sentence 1 (overview): must cite evidence of kind ['x']."),
                         "must cite evidence of kind")
        self.assertEqual(run.outcome({"status": "fallback", "attempts": [{"attempt": 1, "error": "429"}]}), "provider_error")
        table = [{"outcome": "generated", "attempts": 1, "errors": []},
                 {"outcome": "generated", "attempts": 2, "errors": ["Sentence 1 (overview): cites a composed path; x."]},
                 {"outcome": "fallback", "attempts": 3, "errors": ["Missing a limitations sentence."] * 3},
                 {"outcome": "provider_error", "attempts": 1, "errors": []}]
        summary = run.summarise(table)
        self.assertEqual((summary["completed"], summary["generated"], summary["fallback"],
                          summary["passed_first_attempt"], summary["provider_errors"]), (3, 2, 1, 1, 1))
        self.assertEqual(summary["failed_checks"], {"Missing a limitations sentence": 3, "cites a composed path": 1})


if __name__ == "__main__":
    unittest.main()
