"""Regression checks for PDF structure, source fidelity and index publication."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/retrieval"))
import build_paper_index as builder
from search_papers import search


class StructuredPaperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = tempfile.TemporaryDirectory()
        cls.path = Path(cls.directory.name) / "index.sqlite"
        cls.records, cls.missing = builder.corpus(profile="local")
        cls.manifest = builder.create_database(cls.path, cls.records, 640, cls.missing)
        with closing(sqlite3.connect(cls.path)) as db:
            cls.elements = {key: json.loads(payload) for key, payload in db.execute("SELECT * FROM elements")}
            cls.chunks = [json.loads(payload) for _, payload in db.execute("SELECT * FROM chunks")]

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def test_all_available_sources_and_pages_are_accounted_for(self):
        self.assertEqual(len(self.records), 16)
        self.assertEqual(sum(raw["pages"] for _, raw, _, _ in self.records), 200)
        self.assertEqual(set(self.missing), {"S010", "S014"})
        self.assertEqual({c["source_id"] for c in self.chunks}, {s["source_id"] for s, _, _, _ in self.records})
        for source, raw, elements, _ in self.records:
            self.assertEqual({e["page"] for e in elements}, set(range(1, raw["pages"] + 1)))

    def test_retrieval_text_resolves_to_exact_source_elements(self):
        forbidden = {"reference", "header_footer", "backmatter", "picture", "formula"}
        for chunk in self.chunks:
            parts = []
            for span in chunk["spans"]:
                element = self.elements[span["element_id"]]
                self.assertNotIn(element["role"], forbidden)
                self.assertEqual(element["source_id"], chunk["source_id"])
                self.assertIn(element["page"], chunk["pages"])
                self.assertTrue(0 <= span["start"] < span["end"] <= len(element["text"]))
                parts.append(element["text"][span["start"]:span["end"]])
            self.assertEqual(" ".join("\n\n".join(parts).split()), " ".join(chunk["text"].split()))
            self.assertEqual(chunk["quality_flags"], [])
            if chunk["kind"] == "prose":
                self.assertLessEqual(chunk["word_count"], 640)

    def test_all_known_quotations_survive_in_full(self):
        path = ROOT / "data/reviewed/paper_claims.jsonl"
        claims = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        for claim in claims:
            self.assertTrue(any(c["source_id"] == claim["source_id"]
                                and builder.normalized(claim["quote"]) in builder.normalized(c["text"])
                                for c in self.chunks), claim["claim_id"])

    def test_bibliography_is_retained_but_excluded_from_search(self):
        sources_with_refs = {e["source_id"] for e in self.elements.values() if e["role"] == "reference"}
        self.assertEqual(len(sources_with_refs), 16)
        ref_ids = {key for key, e in self.elements.items() if e["role"] == "reference"}
        self.assertFalse(any(s["element_id"] in ref_ids for c in self.chunks for s in c["spans"]))

    def test_rotated_tables_and_continuations_keep_context(self):
        table = next(c for c in self.chunks if "S001:table1" in c["asset_ids"])
        self.assertEqual(table["pages"], [5, 6, 7])
        self.assertIn("|Jensen et al. (16)|2014|Denmark|6,200,000|", table["text"])
        self.assertIn("**Authors**", table["text"])
        clinical = next(c for c in self.chunks if "S016:table2" in c["asset_ids"])
        self.assertEqual(clinical["pages"], [6, 7])
        self.assertIn("**Placebo Group**", clinical["text"])
        self.assertIn("Any stroke", clinical["text"])
        self.assertIn("incidence rates per 100 person", clinical["text"])

    def test_table_caption_values_and_explanation_remain_together(self):
        table = next(c for c in self.chunks if "S006:t0" in c["asset_ids"])
        self.assertIn("P < 1.21", table["text"])
        self.assertIn("<sup>-9</sup>", table["text"])
        self.assertIn("|Type of encounter|62,821|72,832|", table["text"])
        self.assertIn("|Not type of encounter|72,937|81,058|", table["text"])
        self.assertIn("Stratifying for either type", table["text"])

    def test_trial_spanning_heading_preserves_dose_mapping_and_data(self):
        element = self.elements["S016:p4.b4"]
        text = element["text"]
        for heading, count in (("Placebo Group", "3344"),
                               ("Canakinumab 50‑mg Group", "2170"),
                               ("Canakinumab 150‑mg Group", "2284"),
                               ("Canakinumab 300‑mg Group", "2263"),
                               ("Canakinumab All Doses", "6717")):
            self.assertIn(f"**{heading}**<br>**(N = {count})**", text)
        source, raw, _, _ = next(r for r in self.records if r[0]["source_id"] == "S016")
        original = next(e["text"] for e in raw["elements"] if e["id"] == "p4.b4")
        self.assertEqual(text.split("|Age", 1)[1], original.split("|Age", 1)[1])
        self.assertNotIn("**Canakin**|**umab**", text)
        self.assertIn("correction_note", element)

    def test_search_returns_resolvable_layout_evidence(self):
        hits = search("female male average path length multilayer comorbidity network", path=self.path)
        self.assertTrue(any("S008:t0" in hit["asset_ids"] for hit in hits))
        for hit in hits:
            self.assertTrue(hit["citation"])
            self.assertTrue(hit["source_file"])

    def test_inequalities_survive_markup_removal(self):
        self.assertEqual(builder.plain("P < 0.05 and RR > 1, 10<sup>-9</sup>"),
                         "P < 0.05 and RR > 1, 10 -9")

    def test_corrections_reject_changed_extraction(self):
        source, raw, _, _ = next(r for r in self.records if r[0]["source_id"] == "S006")
        bad = {"S006": {"p3.b7": {"original_sha256": "changed", "text": "wrong", "note": "test"}}}
        with self.assertRaisesRegex(ValueError, "Stale reviewed correction"):
            builder.prepare(source, raw, bad)

    def test_failed_build_preserves_existing_index(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "data/extracted/paper_index.sqlite"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"previous-index")
            with patch.object(builder, "corpus", return_value=([], [])):
                with patch.object(builder, "create_database", side_effect=RuntimeError("injected failure")):
                    with self.assertRaisesRegex(RuntimeError, "injected failure"):
                        builder.build(640, root, profile="local")
            self.assertEqual(target.read_bytes(), b"previous-index")
            self.assertEqual(list(target.parent.iterdir()), [target])


if __name__ == "__main__":
    unittest.main()

