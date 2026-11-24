"""The locked configuration matches the code, and the reserved run is guarded and one-shot."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
for folder in ("tests", "src/evaluation", "src/retrieval", "src/extraction"):
    sys.path.insert(0, str(ROOT / folder))
import paper_retriever as shared
from paper_retriever import PaperRetriever
import run_reserved
from suite import file_hash
from test_shared_retriever import StubTokenizer

sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
CONFIG = json.loads(shared.FINAL_CONFIGURATION.read_text(encoding="utf-8"))


class LockedConfigurationTests(unittest.TestCase):
    def test_configuration_is_locked_to_the_frozen_suite(self):
        self.assertTrue(CONFIG["locked"])
        self.assertEqual(CONFIG["suite_manifest_sha256"], file_hash(ROOT / "evaluation/v1/manifest.json"))

    def test_code_and_index_match_the_lock(self):
        rc = CONFIG["retrieval_configuration"]
        for path, digest in rc["code_sha256"].items():
            self.assertEqual(sha(ROOT / path), digest, path)
        self.assertEqual(sha(ROOT / rc["index"]), rc["index_sha256"])

    def test_retriever_defaults_are_the_locked_configuration(self):
        rc = CONFIG["retrieval_configuration"]
        self.assertEqual(shared.DEFAULT_INDEX.resolve(), (ROOT / rc["index"]).resolve())
        self.assertEqual(shared.DEFAULT_EXPANSION, "neighbors")
        self.assertEqual({k: rc["fusion"][k] for k in shared.FUSION}, shared.FUSION)
        self.assertEqual((shared.MAX_PASSAGES, shared.MAX_TOKENS),
                         (rc["budget"]["max_passages"], rc["budget"]["max_tokens"]))


class ReservedRunGuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.retriever = PaperRetriever(profile="local", mode="bm25_diagnostic", tokenizer=StubTokenizer())

    def synthetic_suite(self, temp):
        """A sentinel reserved split built from a real passage; the real reserved file is never read."""
        directory = Path(temp)
        passage = self.retriever.chunks[10]
        quote = self.retriever.texts[10][:120]
        payload = {"cases": [
            {"case_id": "FINAL_SENTINEL", "question": "sentinel question about " + quote[:40], "answerability": "supported",
             "retrieval_mode": "answer_support", "support_groups": [{"any_of": ["e1"]}]},
            {"case_id": "FINAL_BOUNDARY", "question": "sentinel boundary", "answerability": "must_abstain_or_limit",
             "retrieval_mode": "not_scored", "support_groups": []}],
            "evidence": {"e1": {"kind": "reviewed_claim", "source_id": passage["source_id"], "quote": quote}}}
        (directory / "reserved_final.json").write_text(json.dumps(payload), encoding="utf-8")
        (directory / "manifest.json").write_text(json.dumps({"files": {
            "reserved_final.json": file_hash(directory / "reserved_final.json")}}), encoding="utf-8")
        config = directory / "final.json"
        config.write_text(json.dumps({"locked": True, "retrieval_configuration": {"test": "synthetic"},
                                      "suite_manifest_sha256": file_hash(directory / "manifest.json")}), encoding="utf-8")
        return directory, config

    def test_synthetic_run_scores_and_is_one_shot(self):
        with tempfile.TemporaryDirectory() as temp:
            directory, config = self.synthetic_suite(temp)
            result = Path(temp) / "result.json"
            record = run_reserved.run(self.retriever, config, directory, result, Path(temp) / "runs", verify=False)
            self.assertEqual(record["summary"]["supported_cases"], 1)
            self.assertEqual(record["summary"]["boundary_cases_not_scored"], 1)
            self.assertTrue(result.exists())
            with self.assertRaisesRegex(RuntimeError, "already run"):
                run_reserved.run(self.retriever, config, directory, result, Path(temp) / "runs", verify=False)

    def test_unlocked_or_mismatched_configuration_is_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            directory, config = self.synthetic_suite(temp)
            with self.assertRaisesRegex(RuntimeError, "Refusing the reserved run"):
                run_reserved.run(self.retriever, shared.FINAL_CONFIGURATION, directory,
                                 Path(temp) / "result.json", Path(temp) / "runs", verify=True)

    def test_real_result_is_not_written_by_tests(self):
        self.assertFalse(run_reserved.RESULT.exists() and "sentinel" in run_reserved.RESULT.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
