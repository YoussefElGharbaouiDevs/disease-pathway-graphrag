"""Product questions are frozen before any evidence mapping or retrieval run."""
import csv
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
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


    def test_evidence_map_resolves_against_claims_index_and_graph(self):
        sys.path.insert(0, str(ROOT / "src/retrieval"))
        from build_paper_index import plain
        mapping = json.loads((SUITE / "evidence_map.json").read_text(encoding="utf-8"))
        questions = (SUITE / "questions.json").read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(questions).hexdigest(), mapping["mapped_against"]["questions_sha256_lf"])
        case_ids = [c["case_id"] for c in json.loads(questions)["cases"]]
        self.assertEqual(sorted(c["case_id"] for c in mapping["cases"]), sorted(case_ids))
        claims = {json.loads(l)["claim_id"]: json.loads(l) for l in
                  (ROOT / "data/reviewed/paper_claims.jsonl").read_text(encoding="utf-8").splitlines()}
        with open(ROOT / "data/extracted/relationships.csv", encoding="utf-8-sig", newline="") as stream:
            rels = {r["relationship_id"]: r for r in csv.DictReader(stream)}
        incoming = Counter(r["target_diagnosis_id"].split(":")[-1] for r in rels.values())
        with open(ROOT / "data/extracted/diagnoses.csv", encoding="utf-8-sig", newline="") as stream:
            codes = {r["code"] for r in csv.DictReader(stream)}
        index = ROOT / mapping["mapped_against"]["index"]
        with closing(sqlite3.connect(index.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            elements = {k: json.loads(v) for k, v in db.execute("SELECT id, payload FROM elements")}
        sha = lambda s: hashlib.sha256(s.encode()).hexdigest()
        for key, e in mapping["evidence"].items():
            if e["kind"] == "reviewed_claim":
                self.assertEqual(claims[e["claim_id"]]["quote"], e["quote"], key)
            elif e["kind"] == "prepared_element":
                text = plain(elements[e["element_id"]]["text"])
                self.assertEqual(sha(text), e["plain_text_sha256"], key)
                self.assertEqual(text[e["plain_start"]:e["plain_end"]], e["quote"], key)
            elif e["kind"] == "graph_pair":
                r = rels[e["relationship_id"]]
                self.assertEqual(int(r["n_patients"]), e["n_patients"], key)
                self.assertEqual(r["target_diagnosis_id"].split(":")[-1], e["later"], key)
            elif e["kind"] == "graph_incoming":
                self.assertEqual(incoming[e["final"]], e["published_incoming_pairs"], key)
                self.assertGreater(e["published_incoming_pairs"], 0, key)
            else:
                self.fail("Unknown evidence kind " + e["kind"])
        for case in mapping["cases"]:
            for group in case["support_groups"]:
                for key in group["any_of"]:
                    self.assertIn(key, mapping["evidence"])
            for code in case.get("allowed_topic_codes", []) + ([case["final_diagnosis"]] if case.get("final_diagnosis") else []):
                self.assertIn(code, codes, case["case_id"])


if __name__ == "__main__":
    unittest.main()
