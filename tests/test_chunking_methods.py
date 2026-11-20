"""Regression checks for experimental scientific-text chunk boundaries."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src/retrieval"))
from chunking_methods import check_spans, sentences, slice_chunk


class ChunkingMethodTests(unittest.TestCase):
    def test_citation_year_does_not_split_sentence(self):
        text = "The association was reported (Murphy et al. 2020; Tan et al. 2021), with limitations. Another finding follows."
        parts = [text[a:b].strip() for a, b in sentences(text)]
        self.assertEqual(len(parts), 2)
        self.assertIn("Tan et al. 2021), with limitations.", parts[0])

    def test_line_wrap_and_figure_abbreviation_are_not_endings(self):
        text = "The study includes\nEuropean participants and Fig. 2 shows the results. The next sentence follows."
        parts = [text[a:b].strip() for a, b in sentences(text)]
        self.assertEqual(len(parts), 2)
        self.assertIn("Fig. 2 shows the results.", parts[0])

    def test_slice_across_source_elements_preserves_offsets(self):
        elements = {
            "a": dict(text="First sentence.", page=1, role="text"),
            "b": dict(text="Second sentence.", page=2, role="text"),
        }
        parent = dict(source_id="S001", text="First sentence.\n\nSecond sentence.",
                      spans=[dict(element_id="a", start=0, end=15),
                             dict(element_id="b", start=0, end=16)])
        chunk = slice_chunk(parent, 6, 23, "test")
        check_spans([chunk], elements)
        self.assertEqual(chunk["text"], "sentence.\n\nSecond")
        self.assertEqual(chunk["pages"], [1, 2])
        self.assertEqual(chunk["spans"][1]["end"], 6)


if __name__ == "__main__":
    unittest.main()
