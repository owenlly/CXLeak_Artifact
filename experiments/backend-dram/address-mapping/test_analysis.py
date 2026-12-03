"""Protect against false mapping claims and invalid physical-pair evidence."""
import contextlib
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np

from plot import FIRST_BIT, LAST_BIT, analyze_device, classify


class MappingEvidence(unittest.TestCase):
    def test_row_column_and_selection_contrasts(self):
        for values, role in (([150, 150, 150, 100], "row"),
                             ([100, 150, 150, 100], "column"),
                             ([100, 150, 100, 100], "selection")):
            with self.subTest(role=role):
                self.assertEqual(classify(np.tile(values, (100, 1)))["observed_role"], role)

    def test_controls_without_row_conflict_cannot_establish_mapping(self):
        self.assertEqual(classify(np.tile([100, 100, 100, 100], (100, 1)))["observed_role"], "inconclusive")

    def test_ambiguous_contrast_remains_inconclusive(self):
        self.assertEqual(classify(np.tile([125, 150, 125, 100], (100, 1)))["observed_role"], "inconclusive")

    def fixture(self, root, rows):
        directory = root / "asic-cxl-1"
        directory.mkdir()
        (root / "environment.json").write_text(json.dumps({
            "parameters": {"pairs": 10, "repeats": 100, "minimum_2m_bases": 32},
            "configurations": {"asic-cxl-1": {"region_start": 0, "region_end": 1 << 38,
                                               "row_bit": 18, "column_bit": 8}}}))
        (directory / "allocation.json").write_text("{}")
        with (directory / "coverage.csv").open("w") as f:
            f.write("bit,complete_eligible_bases\n")
            for bit in range(FIRST_BIT, LAST_BIT + 1):
                f.write(f"{bit},0\n")
        fields = ["bit", "row_anchor", "column_anchor", "pa_a", "pa_single", "pa_conflict",
                  "pa_combined", "pa_hit", "pfn_stable", "node_verified", "repeats",
                  "single_cycles", "conflict_cycles", "combined_cycles", "hit_cycles"]
        with (directory / "pairs.csv").open("w") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    def test_missing_high_bit_pairs_are_not_reported_as_reproduced(self):
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(temp)
            self.fixture(root, [])
            report = analyze_device(root, "asic-cxl-1", root)
            self.assertEqual(report["counts"]["supported"], 0)
            self.assertEqual([r["bit"] for r in report["bits"]], list(range(6, 37)))
            self.assertEqual([r["comparison"] for r in report["high_bits"]], ["no_coverage"])

    def test_two_values_of_pa36_are_insufficient_if_other_bits_also_differ(self):
        row = dict(bit=36, row_anchor=18, column_anchor=8,
                   pa_a="0x0", pa_single=hex((1 << 36) | 64),
                   pa_conflict=hex(1 << 18), pa_combined=hex((1 << 36) | (1 << 18)),
                   pa_hit=hex(1 << 8), pfn_stable=1, node_verified=1, repeats=100,
                   single_cycles=100, conflict_cycles=150, combined_cycles=100, hit_cycles=100)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.fixture(root, [row])
            with self.assertRaisesRegex(ValueError, "Invalid physical-address evidence"):
                analyze_device(root, "asic-cxl-1", root)


if __name__ == "__main__":
    unittest.main()
