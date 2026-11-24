"""Eligibility profiles, derived register state and evaluation-version integrity."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/extraction"))
sys.path.insert(0, str(ROOT / "src/evaluation"))
from eligibility import is_eligible, select_sources
import corpus_inventory
import validate_suite


def register():
    return json.loads((ROOT / "ressources/sources.json").read_text(encoding="utf-8"))


class EligibilityTests(unittest.TestCase):
    def test_public_profile_excludes_local_research(self):
        eligible, excluded = select_sources(register()["sources"], "public", ROOT)
        ids = {s["source_id"] for s in eligible}
        self.assertFalse({"S016", "S018"} & ids)
        self.assertTrue(all(s["status"] == "available" for s in eligible))
        self.assertIn("S016", {e["source_id"] for e in excluded})

    def test_local_profile_includes_local_research(self):
        eligible, _ = select_sources(register()["sources"], "local", ROOT)
        ids = {s["source_id"] for s in eligible}
        self.assertTrue({"S016", "S018"} <= ids)
        self.assertFalse({"S010", "S014"} & ids)
        self.assertEqual(len(ids), 16)

    def test_unknown_status_and_profile_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Unknown source status"):
            is_eligible({"source_id": "X", "status": "maybe_ok"}, "local")
        with self.assertRaisesRegex(ValueError, "Unknown deployment profile"):
            is_eligible({"source_id": "X", "status": "available"}, "everything")

    def test_file_existence_alone_does_not_make_a_source_eligible(self):
        with tempfile.TemporaryDirectory() as temp:
            pdf = Path(temp) / "paper.pdf"
            pdf.write_bytes(b"%PDF-test")
            source = {"source_id": "X", "status": "pending_access", "file": "paper.pdf",
                      "sha256": hashlib.sha256(pdf.read_bytes()).hexdigest()}
            eligible, excluded = select_sources([source], "local", temp)
            self.assertEqual(eligible, [])
            self.assertEqual(excluded[0]["source_id"], "X")

    def test_eligible_source_with_missing_file_is_an_error(self):
        source = {"source_id": "X", "status": "available", "file": "absent.pdf", "sha256": "0"}
        with tempfile.TemporaryDirectory() as temp, self.assertRaises(FileNotFoundError):
            select_sources([source], "public", temp)


class RegisterStateTests(unittest.TestCase):
    def test_register_processing_matches_artifacts(self):
        current = register()
        _, states, supplements, _, _, _ = corpus_inventory.derive(ROOT)
        for source in current["sources"]:
            self.assertNotIn("processing_status", source)
            self.assertEqual(source["processing"], states[source["source_id"]])
        self.assertTrue(all(s["processing"] == supplements for s in current["supplements"]))

    def test_local_research_sources_have_truthful_stages(self):
        _, states, *_ = corpus_inventory.derive(ROOT)
        for sid in ("S016", "S018"):
            self.assertEqual(states[sid]["structured_extraction"]["state"], "done")
            self.assertEqual(states[sid]["neo4j_import"]["state"], "not_imported")

    def test_register_identity_unchanged_since_v1(self):
        snapshot = validate_suite.PINNED_SNAPSHOT / "ressources/sources.json"
        self.assertEqual(validate_suite.register_identity_hash(snapshot),
                         validate_suite.register_identity_hash(ROOT / "ressources/sources.json"))


class EvaluationVersionTests(unittest.TestCase):
    def test_v1_files_and_snapshot_match_original_manifest(self):
        manifest = json.loads(validate_suite.MANIFESTS["v1"].read_text(encoding="utf-8"))
        for name, digest in manifest["files"].items():
            self.assertEqual(validate_suite.file_hash(validate_suite.SUITE / name), digest)
        for name, digest in manifest["project_inputs"].items():
            self.assertEqual(validate_suite.file_hash(validate_suite.PINNED_SNAPSHOT / name), digest)

    def test_successor_hashes_hold_for_lf_and_crlf_checkouts(self):
        for version in ("v1.1", "v1.2"):
            self.check_line_endings(version)

    def check_line_endings(self, version):
        manifest = json.loads(validate_suite.MANIFESTS[version].read_text(encoding="utf-8"))
        pinned = dict(manifest["files"])
        pinned.update({k: v for k, v in manifest["project_inputs"]["tracked"].items() if "#" not in k})
        with tempfile.TemporaryDirectory() as temp:
            for name, digest in pinned.items():
                data = validate_suite.pinned_path(version, name).read_bytes()
                lf = data.replace(b"\r\n", b"\n")
                for variant, content in (("lf", lf), ("crlf", lf.replace(b"\n", b"\r\n"))):
                    path = Path(temp) / f"{variant}-{Path(name).name}"
                    path.write_bytes(content)
                    self.assertEqual(validate_suite.lf_hash(path), digest, (name, variant))

    def test_successor_keeps_questions_identical_to_v1(self):
        v1 = json.loads(validate_suite.MANIFESTS["v1"].read_text(encoding="utf-8"))
        successor = json.loads(validate_suite.MANIFESTS["v1.1"].read_text(encoding="utf-8"))
        self.assertEqual(set(successor["files"]), {"evaluation/v1/" + name for name in v1["files"]})
        self.assertEqual(successor["successor_of"]["manifest_sha256"],
                         validate_suite.file_hash(validate_suite.MANIFESTS["v1"]))
        self.assertEqual(successor["retrieval_runs"], 0)

    def test_hash_only_validation_runs_without_the_pdf_corpus(self):
        result = validate_suite.validate("v1.2", hashes_only=True)
        self.assertEqual(result["queries_executed"], 0)
        self.assertEqual(result["validation"], "hashes_and_shapes_passed")


if __name__ == "__main__":
    unittest.main()
