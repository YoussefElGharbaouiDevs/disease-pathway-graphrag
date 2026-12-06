"""Step 5b chat: red flags first, at most two rounds, lists the user picks from, answers only from reviewed data."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
for folder in ("src/symptoms", "src/retrieval", "app", "tests"):
    sys.path.insert(0, str(ROOT / folder))
from chat import Chat, EXTRA_ALIASES

DIAGNOSIS_WORDS = ("you have", "you might have", "you may have", "likely", "probably", "diagnosis is")


class ChatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.chat = Chat()

    def texts(self, reply):
        return " ".join(reply["messages"] + [reply["urgent"] or ""] + [c["label"] for c in reply["choices"]]).lower()

    def test_red_flag_comes_first_and_the_chat_continues(self):
        r = self.chat.respond(text="I have severe stomach pain")
        self.assertIn("141", r["urgent"])
        self.assertEqual(r["state"]["stage"], "area_part")              # still helps after the warning

    def test_crisis_message_stands_alone(self):
        r = self.chat.respond(text="I want to kill myself, my stomach hurts")
        self.assertIn("harming yourself", r["urgent"])
        self.assertEqual((r["messages"], r["choices"]), ([], []))

    def test_symptom_takes_at_most_two_rounds_and_ends_in_a_list(self):
        r1 = self.chat.respond(text="my stomach hurts")
        part = next(c for c in r1["choices"] if "Gullet" in c["label"])["value"]
        r2 = self.chat.respond(r1["state"], choice=part)
        self.assertTrue(all(c["value"].startswith(("dx:", "all:", "restart")) for c in r2["choices"]))
        self.assertIn("not a list of what you might have", r2["messages"][0])
        r3 = self.chat.respond(r2["state"], choice=r2["choices"][0]["value"])
        self.assertIsNotNone(r3["open"])

    def test_names_go_straight_and_choices_ask_once(self):
        self.assertEqual(self.chat.respond(text="gout")["open"], "M10")
        self.assertEqual(self.chat.respond(text="J44")["open"], "J44")
        r = self.chat.respond(text="I have sugar problems")
        self.assertIsNone(r["open"])
        self.assertIn("dx:E11", [c["value"] for c in r["choices"]])
        self.assertIsNone(self.chat.respond(text="weak heart")["open"])           # lay word: confirm first
        self.assertEqual(self.chat.respond(text="heart failure")["open"], "I50")

    def test_follow_up_answers_only_from_reviewed_links(self):
        on = {"stage": "diagnosis", "code": "J44"}
        r = self.chat.respond(on, text="what about smoking?")
        self.assertIsNone(r["open"])
        self.assertIn("S012, PDF p. 2", " ".join(r["messages"]))
        self.assertIn("not clinically reviewed", self.texts(r))
        hcv = self.chat.respond(on, text="and hepatitis C?")
        self.assertIn("conflicting evidence", self.texts(hcv))
        # On E11, obesity is a linked factor: answer, do not leave for diagnosis E66.
        e11 = self.chat.respond({"stage": "diagnosis", "code": "E11"}, text="what about obesity?")
        self.assertIsNone(e11["open"])
        self.assertIn("cardiometabolic multimorbidity", self.texts(e11))
        # On J44, obesity has no reviewed link but the PubMed abstracts link it: answered, labelled automatic.
        j44 = self.chat.respond(on, text="what about obesity?")
        self.assertIsNone(j44["open"])
        self.assertIn("pubmed paper", self.texts(j44))
        self.assertIn("not reviewed by a person", self.texts(j44))
        # A factor linked by neither source: say so, never guess.
        none = self.chat.respond(on, text="what about estradiol?")
        self.assertIsNone(none["open"])
        self.assertIn("neither the reviewed links nor the pubmed abstracts", self.texts(none))

    def test_never_states_a_likely_diagnosis(self):
        for text in ("my stomach hurts", "sugar problems", "chest", "back pain and stiff joints", "blah blah"):
            r = self.chat.respond(text=text)
            for words in DIAGNOSIS_WORDS:
                self.assertNotIn(words, " ".join(r["messages"]).lower().replace("not a list of what you might have", ""))

    def test_unknown_text_offers_body_areas(self):
        r = self.chat.respond(text="blah blah")
        self.assertEqual(r["state"]["stage"], "area_choice")
        self.assertEqual(len(r["choices"]), len(self.chat.table["body_areas"]))

    def test_aliases_match_the_explorer(self):
        import answer
        for alias, code in EXTRA_ALIASES.items():
            self.assertEqual(answer.ALIASES.get(alias, code), code)


if __name__ == "__main__":
    unittest.main()


class SuggestionTests(unittest.TestCase):
    def test_suggestions_are_the_featured_diagnoses_and_open_them(self):
        chat = Chat()
        s = chat.suggestions()
        codes = [x["code"] for x in s]
        self.assertEqual(codes[:6], ["I25", "J44", "I63", "C50", "E11", "I50"])   # featured first
        self.assertTrue(set(codes[6:]) <= {p.stem for p in Path(ROOT, "data/pubmed/links").glob("*.json")})
        self.assertEqual(s[1]["label"], "COPD")
        self.assertEqual(chat.respond(choice=s[1]["value"])["open"], "J44")

    def test_suggestions_are_always_on_the_page(self):
        import explorer
        html = explorer.chat_view("J44", 2, Chat().suggestions())
        self.assertIn('data-value="dx:I25"', html)
        self.assertIn('aria-current="true">COPD', html)
