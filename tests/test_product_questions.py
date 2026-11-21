"""Product questions are frozen before any evidence mapping or retrieval run."""
import hashlib
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "evaluation/product_v1"


class ProductQuestionTests(unittest.TestCase):
    def test_questions_match_frozen_manifest(self):
        manifest = json.loads((SUITE / "manifest.json").read_text(encoding="utf-8"))
        for name, digest in manifest["files"].items():
            data = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest, name)

    def test_every_case_has_a_known_expected_behaviour(self):
        data = json.loads((SUITE / "questions.json").read_text(encoding="utf-8"))
        self.assertEqual(data["split"], "development")
        self.assertEqual(len(data["cases"]), 21)
        self.assertEqual(len({c["case_id"] for c in data["cases"]}), 21)
        for case in data["cases"]:
            self.assertIn(case["expected_behavior"], data["behaviors"].values())


if __name__ == "__main__":
    unittest.main()
