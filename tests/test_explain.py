"""Step 5a: generated explanations cite supplied evidence, pass wording checks, or fall back."""
import json
from pathlib import Path
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
for folder in ("tests", "app", "src/retrieval", "src/generation", "src/evaluation"):
    sys.path.insert(0, str(ROOT / folder))
import answer
import explain as ex
import explorer
from llm_client import LLMClient, LLMUnavailable
from test_shared_retriever import FakeClient, make_retriever


def packet_for(code="J44"):
    retriever = make_retriever(mode="bm25_diagnostic")
    return answer.retrieve(f"What could have contributed to {code}?", code, depth=1, client=FakeClient(),
                           paper_retriever=retriever)


def reply(sentences):
    return {"content": json.dumps({"sentences": sentences}), "usage": {}, "model": "fake"}


GOOD = [
    {"section": "contributors", "text": "The authors suggest a shared smoking exposure rather than atherosclerosis causing COPD.", "cite": ["C002"]},
    {"section": "limitations", "text": "Registry order does not establish an underlying causal pattern.", "cite": ["C001"]},
]


class FakeLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def describe(self):
        return {"provider": "fake", "model": "fake-model", "base_url": "none"}

    def chat(self, messages, **kwargs):
        self.calls.append(messages)
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class ExplanationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packet = packet_for()
        cls.items = ex.build_evidence(cls.packet)
        cls.items_with_unreviewed = ex.build_evidence(cls.packet, include_unreviewed=True)
        cls.ids = {i["id"]: i for i in cls.items}

    def test_unreviewed_passages_never_reach_the_model_by_default(self):
        self.assertFalse([i for i in self.items if i["kind"] == "unreviewed"])
        llm = FakeLLM(reply(GOOD))
        ex.explain(self.packet, llm)
        prompt = llm.calls[0][1]["content"]
        for passage in self.packet["candidate_evidence"]["passages"]:
            if not passage["overlapping_claims_shown_above"]:
                self.assertNotIn(passage["text"][:80], prompt)

    def test_evidence_is_labelled_and_unreviewed_passages_are_separate(self):
        self.assertIn("P1", self.ids)
        self.assertIn("not a cause", self.ids["P1"]["label"])
        self.assertIn("C002", self.ids)
        self.assertIn("G1", self.ids)
        for item in self.items:
            if item["id"].startswith("U"):
                self.assertEqual(item["kind"], "unreviewed")

    def test_valid_output_is_accepted_and_rendered_with_disclaimer(self):
        result = ex.explain(self.packet, FakeLLM(reply(GOOD)))
        self.assertEqual(result["status"], "generated")
        paths = [s for s in result["sentences"] if s["section"] == "paths"]
        self.assertTrue(paths and all(s["written_by"] == "code" for s in paths))
        self.assertIn("not a cause", paths[0]["text"])
        gap = next(i for i in result["evidence"] if i["id"] == "G1")
        gaps = [s for s in result["sentences"] if s["section"] == "gaps"]
        self.assertEqual(gaps, [{"section": "gaps", "text": gap["text"], "cite": ["G1"], "written_by": "code"}])
        for text in (ex.render_markdown(result), ex.render_html(result)):
            self.assertIn(ex.DISCLAIMER, text)
            self.assertIn("C002", text)

    def test_failed_checks_are_sent_back_once_then_accepted(self):
        bad = GOOD + [{"section": "overview", "text": "Smoking will develop into COPD for most people.", "cite": ["C002"]}]
        llm = FakeLLM(reply(bad), reply(GOOD))
        result = ex.explain(self.packet, llm)
        self.assertEqual(result["status"], "generated")
        self.assertEqual(len(llm.calls), 2)
        self.assertIn("predicts the future", llm.calls[1][-1]["content"])

    def test_repeated_failure_falls_back_without_generated_text(self):
        bad = [{"section": "overview", "text": "Your COPD was caused by atherosclerosis.", "cite": ["P1"]}]
        llm = FakeLLM(reply(bad), reply(bad), reply(bad))
        result = ex.explain(self.packet, llm)
        self.assertEqual(result["status"], "fallback")
        self.assertEqual(len(llm.calls), 3)
        self.assertIn("failed the safety and citation checks", result["reason"])
        self.assertEqual(result["sentences"], [])
        self.assertIn(ex.DISCLAIMER, ex.render_html(result))

    def test_provider_error_or_no_model_falls_back(self):
        self.assertEqual(ex.explain(self.packet, FakeLLM(RuntimeError("HTTP 429")))["status"], "fallback")
        self.assertEqual(ex.explain(self.packet, None)["status"], "fallback")

    def check(self, sentence):
        return ex.validate(json.dumps({"sentences": GOOD + [sentence]}), self.items)[1]

    def test_individual_checks(self):
        u = None  # unreviewed items are no longer given to the model; see the dedicated test
        cases = [
            ({"section": "overview", "text": "Atherosclerosis causes COPD.", "cite": ["P1"]}, "causal wording"),
            ({"section": "overview", "text": "Your risk is higher.", "cite": ["P1"]}, "personally"),
            ({"section": "overview", "text": "There is a 30% risk of COPD.", "cite": ["P1"]}, "percentage"),
            ({"section": "overview", "text": "Something is recorded.", "cite": ["X9"]}, "unknown evidence"),
            ({"section": "overview", "text": "Something is recorded.", "cite": []}, "no citation"),
            ({"section": "mechanisms", "text": "A pathway is proposed.", "cite": ["P1"]}, "must cite evidence of kind"),
        ]
        cases += [
            # Regressions from the first live runs (24 November 2026).
            ({"section": "paths", "text": "Atherosclerosis was recorded before COPD.", "cite": ["P1"]}, "written by the application"),
            ({"section": "overview", "text": "Many prior diagnoses converge on COPD in the population.", "cite": ["P1", "P2", "P3"]},
             "not supported by the cited evidence"),
            ({"section": "overview", "text": "Psoriasis can be part of the disease pathway leading to COPD.", "cite": ["P3"]},
             "produces another"),
        ]
        cases += [
            ({"section": "overview", "text": "COPD clusters then proceed to respiratory failure and pneumonia.", "cite": ["P1"]},
             "after the selected diagnosis"),
            ({"section": "contributors", "text": "Smoking exposure is discussed (C002).", "cite": ["C002"]}, "evidence id"),
        ]
        if u:
            cases.append(({"section": "contributors", "text": "A passage mentions smoking.", "cite": [u]}, "unreviewed_leads"))
        for sentence, expected in cases:
            errors = self.check(sentence)
            self.assertTrue(any(expected in e for e in errors), (sentence, errors))
        self.assertEqual(self.check({"section": "limitations", "text": "Temporal order does not establish that one condition causes another.",
                                     "cite": ["C001"]}), [])
        missing = ex.validate(json.dumps({"sentences": GOOD[:1]}), self.items)[1]
        self.assertTrue(any("limitations" in e for e in missing))
        model_gap = {"section": "gaps", "text": "Only 16 papers were searched, leaving many studies unexamined.", "cite": ["G1"]}
        self.assertTrue(any("gaps section is written by the application" in e for e in self.check(model_gap)))
        # Live v8 run: the same paraphrase moved into limitations, citing G1.
        moved = {"section": "limitations", "text": "Only 16 papers were searched, leaving many studies unexamined.", "cite": ["G1"]}
        self.assertTrue(any("stated by the application" in e for e in self.check(moved)))
        prompt = ex.user_prompt(self.packet, self.items)
        self.assertNotIn('"G1"', prompt)
        self.assertNotIn("not the scientific literature", prompt)
        self.assertTrue(ex.validate("not json", self.items)[1])


class ClientTests(unittest.TestCase):
    def test_missing_key_is_refused_and_key_is_never_described(self):
        with self.assertRaises(LLMUnavailable):
            LLMClient(settings={})
        client = LLMClient(settings={"GROQ_API_KEY": "secret-test-key"})
        self.assertNotIn("secret-test-key", json.dumps(client.describe()))
        self.assertEqual(client.provider, "groq")


class ComposedPathTests(unittest.TestCase):
    def test_composed_paths_are_flagged_by_code_and_never_called_a_sequence(self):
        packet = packet_for()
        packet["paths"].append({"codes": ["E11", "I70", "J44"], "names": ["Diabetes", "Atherosclerosis", "COPD"],
                                "relationship_ids": ["a", "b"], "relative_risks_reported": [2.13, 1.17],
                                "patient_counts": [13742, 10429], "source_rows": [1, 2134], "hops": 2,
                                "composed_from_pairs": True})
        items = ex.build_evidence(packet)
        composed = next(i for i in items if i.get("composed"))
        text = next(s for s in ex.path_sentences(items) if s["cite"] == [composed["id"]])["text"]
        self.assertIn("not observed as one sequence", text)
        bad = {"section": "overview", "text": "A sequence of diabetes to atherosclerosis was recorded before COPD.",
               "cite": [composed["id"]]}
        errors = ex.validate(json.dumps({"sentences": GOOD + [bad]}), items)[1]
        self.assertTrue(any("one observed sequence" in e for e in errors), errors)


class LiveFailureRegressionTests(unittest.TestCase):
    """Cases taken from a real depth-2 COPD run (prompt v5, attempt 1)."""

    @classmethod
    def setUpClass(cls):
        packet = packet_for()
        packet["paths"].append({"codes": ["E11", "I70", "J44"], "names": ["Diabetes", "Atherosclerosis", "COPD"],
                                "relationship_ids": ["a", "b"], "relative_risks_reported": [2.13, 1.17],
                                "patient_counts": [13742, 10429], "source_rows": [1, 2134], "hops": 2,
                                "composed_from_pairs": True})
        cls.packet = packet
        cls.items = ex.build_evidence(packet)
        cls.composed = next(i["id"] for i in cls.items if i.get("composed"))

    def errors(self, *extra):
        return ex.validate(json.dumps({"sentences": GOOD + list(extra)}), self.items)[1]

    def test_paths_cited_outside_overview_are_refused(self):
        bad = {"section": "contributors", "text": "Atherosclerosis was recorded before COPD in the Danish registry.",
               "cite": ["P1", "C002"]}
        self.assertTrue(any("stated by the application; do not cite" in e for e in self.errors(bad)))

    def test_composed_path_joined_with_together_with_is_refused(self):
        bad = {"section": "overview", "text": "Diabetes together with atherosclerosis was recorded before COPD.",
               "cite": [self.composed]}
        self.assertTrue(any("one observed sequence" in e for e in self.errors(bad)))

    def test_composed_path_is_never_cited_by_the_model(self):
        # Live v6 output: P2 composed E11->I70->J44, model wrote "diabetes was recorded before COPD".
        bad = {"section": "overview", "text": "Diabetes was recorded before COPD in the Danish registry.",
               "cite": [self.composed]}
        self.assertTrue(any("cites a composed path" in e for e in self.errors(bad)))

    def test_at_most_one_sentence_cites_paths(self):
        extra = {"section": "overview", "text": "Atherosclerosis was recorded before COPD in the Danish registry.",
                 "cite": ["P1"]}
        self.assertTrue(any("at most one overview sentence" in e for e in self.errors(extra, extra)))

    def test_icd_codes_are_not_mistaken_for_evidence_ids(self):
        # Step 6 batch v9: "Malignant neoplasm of breast (C50)" failed every C50 run as an "evidence id".
        ok = {"section": "contributors", "text": "The authors suggest a shared smoking exposure (C50, G45) rather than causation.",
              "cite": ["C002"]}
        self.assertFalse(any("evidence ids" in e for e in self.errors(ok)))
        bad = dict(ok, text="The authors suggest a shared smoking exposure (C002) rather than causation.")
        self.assertTrue(any("evidence ids ['C002']" in e for e in self.errors(bad)))

    def test_overview_is_written_by_code_from_final_pairs_only(self):
        overview = ex.overview_sentences(self.packet, self.items)
        self.assertEqual(len(overview), 1)
        text = overview[0]["text"]
        self.assertIn("Atherosclerosis (I70)", text)
        self.assertNotIn("Diabetes", text)          # composed path E11 -> I70 -> J44 contributes only I70
        self.assertEqual(text.count("Atherosclerosis (I70)"), 1)
        self.assertIn("not a cause", text)
        model = {"section": "overview", "text": "Atherosclerosis was recorded before COPD.", "cite": ["C002"]}
        self.assertTrue(any("overview is written by the application" in e for e in self.errors(model)))

    def test_paths_never_reach_the_model_and_raw_replies_are_kept(self):
        prompt = ex.user_prompt(self.packet, self.items)
        self.assertNotIn('"P1"', prompt)
        self.assertNotIn("Danish registry", prompt)
        result = ex.explain(self.packet, FakeLLM(reply(GOOD)))
        self.assertEqual(result["status"], "generated")
        self.assertIn('"sentences"', result["attempts"][0]["content"])
        self.assertEqual(result["sentences"][0]["section"], "overview")
        self.assertEqual(result["sentences"][0]["written_by"], "code")

    def test_unicode_hyphens_are_normalised(self):
        sentences, errors = ex.validate(json.dumps({"sentences": GOOD + [
            {"section": "limitations", "text": "Registry order does not establish an underlying causal\u2011pattern.",
             "cite": ["C001"]}]}), self.items)
        self.assertEqual(errors, [])
        self.assertNotIn("\u2011", sentences[-1]["text"])

    def test_third_attempt_can_still_succeed(self):
        bad = [{"section": "overview", "text": "Your COPD was caused by atherosclerosis.", "cite": ["P1"]}]
        llm = FakeLLM(reply(bad), reply(bad), reply(GOOD))
        self.assertEqual(ex.explain(self.packet, llm)["status"], "generated")
        self.assertEqual(len(llm.calls), 3)


class RetryTests(unittest.TestCase):
    def test_overload_is_retried_then_succeeds_and_other_errors_are_not(self):
        from llm_client import LLMError
        client = LLMClient(settings={"GROQ_API_KEY": "k"}, sleep=lambda s: None)
        replies = [LLMError("busy", status=503), LLMError("limit", status=429),
                   {"choices": [{"message": {"content": "{}"}}]}]
        def fake(path, body=None):
            item = replies.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        client._request = fake
        self.assertEqual(client.chat([])["content"], "{}")
        client._request = lambda path, body=None: (_ for _ in ()).throw(LLMError("bad", status=400))
        with self.assertRaises(LLMError):
            client.chat([])


class ExplorerExplanationTests(unittest.TestCase):
    def serve(self, path, llm):
        retriever = make_retriever(mode="bm25_diagnostic")
        server = ThreadingHTTPServer(("127.0.0.1", 0), explorer.Handler)
        server.paper_retriever, server.claim_map, server.llm = retriever, answer.load_claim_map(retriever), llm
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with patch.object(explorer, "Client", FakeClient):
                with urlopen(f"http://127.0.0.1:{server.server_address[1]}{path}") as response:
                    return response.read().decode("utf-8")
        finally:
            server.shutdown()
            server.server_close()

    def test_explanation_only_when_requested(self):
        llm = FakeLLM(reply(GOOD))
        page = self.serve("/?disease=J44&depth=1&details=1", llm)
        self.assertIn("Generate a cited explanation", page)
        self.assertIn("Explain it in plain words", self.serve("/?disease=J44&depth=1", llm))    # demo view
        self.assertEqual(llm.calls, [])
        page = self.serve("/?disease=J44&depth=1&explain=1", llm)
        self.assertIn("Conditions recorded before this diagnosis", page)
        self.assertIn("not medical advice", page)

    def test_no_model_configured_hides_the_button(self):
        self.assertNotIn("Generate a cited explanation", self.serve("/?disease=J44&depth=1&details=1", None))
        self.assertNotIn("Explain it in plain words", self.serve("/?disease=J44&depth=1", None))


if __name__ == "__main__":
    unittest.main()
