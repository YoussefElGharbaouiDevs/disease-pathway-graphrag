"""Incoming paths: one row per distinct predecessor of FINAL, each extended back (gout case, 25 November 2026)."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/retrieval"))
import answer


def path(codes, counts):
    return {"codes": codes, "names": codes, "relationship_ids": [f"r{i}" for i in range(len(codes) - 1)],
            "relative_risks_reported": [1.5] * (len(codes) - 1), "patient_counts": counts,
            "source_rows": [1] * (len(codes) - 1), "hops": len(codes) - 1}


class StubClient:
    def query(self, statement, parameters):
        if "*1]" in statement:
            return [path(["I25", "M10"], [900]), path(["N18", "M10"], [700]), path(["I10", "M10"], [650])]
        if "*2]" in statement:
            self.predecessors = parameters["predecessors"]
            return [path(["I20", "I25", "M10"], [500, 900]), path(["E11", "N18", "M10"], [400, 700])]
        if "*3]" in statement:
            return [path(["J21", "J45", "I25", "M10"], [50, 80, 900])]
        raise AssertionError(statement)


class PathTests(unittest.TestCase):
    def test_rows_show_different_predecessors_extended_back(self):
        client = StubClient()
        rows = answer.graph_paths(client, "M10", 3, 3, set())
        self.assertEqual([r["codes"][-2] for r in rows], ["I25", "N18", "I10"])     # three different predecessors
        self.assertEqual(rows[0]["codes"], ["J21", "J45", "I25", "M10"])             # extended to depth 3
        self.assertEqual(rows[1]["codes"], ["E11", "N18", "M10"])                    # extended to depth 2
        self.assertEqual(rows[2]["codes"], ["I10", "M10"])                           # nothing earlier: one step
        self.assertEqual([r["composed_from_pairs"] for r in rows], [True, True, False])
        self.assertEqual(sorted(client.predecessors), ["I10", "I25", "N18"])

    def test_depth_one_is_direct_pairs_only(self):
        rows = answer.graph_paths(StubClient(), "M10", 1, 3, set())
        self.assertTrue(all(r["hops"] == 1 for r in rows))


if __name__ == "__main__":
    unittest.main()
