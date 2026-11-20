"""Check evaluation separation and prevent gold answers entering model inputs."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/evaluation"))
from suite import SUITE, file_hash, load_questions
from validate_suite import validate_shapes


class EvaluationSuiteTests(unittest.TestCase):
    def test_development_inputs_exclude_gold(self):
        questions = load_questions()
        self.assertEqual(len(questions), 20)
        for q in questions:
            self.assertTrue(q["case_id"].startswith("DEV"))
            self.assertLessEqual(set(q), {"case_id", "question", "input_fixture"})

    def test_reserved_access_requires_matching_locked_configuration(self):
        # Synthetic sentinel questions test the release mechanism without
        # consuming the real reserved question set in a retrieval run.
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            payload = {"cases": [{"case_id": "FINAL_SENTINEL", "question": "Sentinel?",
                                  "required_answer_points": ["Secret gold"]}]}
            (directory / "reserved_final.json").write_text(json.dumps(payload), encoding="utf-8")
            manifest = {"files": {"reserved_final.json": file_hash(directory / "reserved_final.json")}}
            (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "locked final configuration"):
                load_questions("reserved_final", directory=directory)
            config = directory / "locked.json"
            release = {"locked": True, "retrieval_configuration": {"test": "synthetic"},
                       "suite_manifest_sha256": "wrong"}
            config.write_text(json.dumps(release), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "not locked"):
                load_questions("reserved_final", final_config_path=config, directory=directory)
            release["suite_manifest_sha256"] = file_hash(directory / "manifest.json")
            config.write_text(json.dumps(release), encoding="utf-8")
            self.assertEqual(load_questions("reserved_final", final_config_path=config, directory=directory),
                             [{"case_id": "FINAL_SENTINEL", "question": "Sentinel?"}])

    def test_frozen_file_change_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            data = directory / "development.json"
            data.write_text('{"cases": []}', encoding="utf-8")
            (directory / "manifest.json").write_text(json.dumps({"files": {
                "development.json": file_hash(data)}}), encoding="utf-8")
            data.write_text('{"cases": [], "changed": true}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Frozen evaluation file changed"):
                load_questions(directory=directory)

    def payloads(self):
        return {split: json.loads((SUITE / (split + ".json")).read_text(encoding="utf-8"))
                for split in ("development", "reserved_final")}

    def test_question_family_cannot_cross_split(self):
        payloads = self.payloads()
        payloads["reserved_final"]["cases"][0]["family_id"] = payloads["development"]["cases"][0]["family_id"]
        with self.assertRaisesRegex(ValueError, "family crosses"):
            validate_shapes(payloads)

    def test_boundary_case_cannot_be_counted_as_positive_retrieval(self):
        payloads = self.payloads()
        data = payloads["development"]
        boundary = next(c for c in data["cases"] if c["answerability"] == "must_abstain_or_limit")
        boundary["support_groups"] = copy.deepcopy(data["cases"][0]["support_groups"])
        with self.assertRaisesRegex(ValueError, "Abstention incorrectly"):
            validate_shapes(payloads)


if __name__ == "__main__":
    unittest.main()
