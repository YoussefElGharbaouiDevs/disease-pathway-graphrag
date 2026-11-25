"""Step 5b: the reviewed symptom lookup stays consistent with the graph and the product rules."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/symptoms"))
import lookup


class LookupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.table, cls.graph = lookup.load(), lookup.graph_diagnoses()

    def test_graph_list_is_complete(self):
        self.assertEqual(len(self.graph), 681)

    def test_every_offered_code_exists_in_the_graph(self):
        for tr in self.table["name_translations"]:
            self.assertEqual([c for c in tr["codes"] if c not in self.graph], [], tr["id"])
        for area in self.table["body_areas"]:
            for sub in area["subgroups"]:
                self.assertTrue(lookup.expand(sub["blocks"], self.graph), f"{area['id']}/{sub['id']} is empty")

    def test_blocks_are_well_formed_and_two_rounds_at_most(self):
        self.assertLessEqual(self.table["rules"]["max_clarifying_rounds"], 2)
        for area in self.table["body_areas"]:
            for sub in area["subgroups"]:
                for start, end in sub["blocks"]:
                    self.assertRegex(start, r"^[A-Z]\d{2}$")
                    self.assertLessEqual(start, end)

    def test_every_red_flag_has_a_message_and_lists_are_ordered(self):
        for flag in self.table["red_flags"]:
            self.assertIn(flag["message"], self.table["messages"])
        codes = lookup.expand([["J40", "J47"]], self.graph)
        self.assertEqual(codes[0], "J44")                          # reviewed context first
        empty = [c for c in codes if self.graph[c]["incoming"] == 0]
        self.assertEqual(codes[len(codes) - len(empty):], empty)   # nothing-to-show diagnoses last

    def test_result_wording_never_suggests_a_diagnosis(self):
        frame = self.table["messages"]["result_frame"]
        self.assertIn("not a list of what you might have", frame)
        for tr in self.table["name_translations"]:
            self.assertNotRegex(tr.get("question", "").lower(), r"you (might|may|probably|likely) have")

    def test_questions_only_where_they_help(self):
        # A single diagnosis named by the user goes straight to it; a question is only for a choice or a lay word.
        for tr in self.table["name_translations"]:
            self.assertEqual(lookup.needs_question(tr), "question" in tr, tr["id"])
            if "question" in tr:
                self.assertFalse(tr["question"].lower().strip("?") in {f"do you mean {n}" for n in tr["names"]},
                                 f"{tr['id']}: question only repeats the word")
        gout = next(tr for tr in self.table["name_translations"] if tr["id"] == "gout")
        self.assertNotIn("question", gout)
        hf = next(tr for tr in self.table["name_translations"] if tr["id"] == "heart_failure")
        self.assertFalse(lookup.asks(hf, "heart failure"))
        self.assertTrue(lookup.asks(hf, "weak heart"))

    def test_no_word_is_wasted(self):
        self.assertEqual(lookup.wasted_terms(self.table), [])

    def test_care_messages_name_the_listed_numbers_and_stay_flagged(self):
        numbers = self.table["emergency_numbers"]
        self.assertEqual(numbers["status"], "needs_clinical_reviewer_confirmation")
        for key in ("urgent_care", "crisis"):
            for n in numbers["numbers"]:
                self.assertIn(n["number"], self.table["messages"][key])
        severe = next(f for f in self.table["red_flags"] if f["id"] == "severe_or_sudden_pain")
        self.assertTrue(any(lookup.matches(t, "I have severe stomach pain") for t in severe["terms"]))

    def test_matching_is_whole_word(self):
        self.assertTrue(lookup.matches("alzheimer", "My mum has Alzheimer's"))
        self.assertTrue(lookup.matches("chest pain", "I have CHEST PAIN since morning"))
        self.assertFalse(lookup.matches("gout", "I want to go out"))
        self.assertFalse(lookup.matches("ear", "I have a fear of heights"))


if __name__ == "__main__":
    unittest.main()
