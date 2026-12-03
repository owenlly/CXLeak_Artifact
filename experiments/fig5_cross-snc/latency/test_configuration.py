"""Validate newer benchmark headers against the archived paper configurations."""
import json
from pathlib import Path
import unittest

from run import validate_configuration


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.expected = json.loads(
            (Path(__file__).parent / "expected_configurations.json").read_text())

    @staticmethod
    def current_header(expected):
        return expected.replace(
            "  Latency R/W mode", "  BW seq unroll      : 1\n"
            "  BW chase lanes     : 1\n  Latency R/W mode") + "\n\nStarting test...\n"

    def test_accepts_all_paper_configurations_with_explicit_defaults(self):
        for device, configurations in self.expected.items():
            for threads, expected in configurations.items():
                with self.subTest(device=device, threads=threads):
                    validate_configuration(self.current_header(expected), expected, device)

    def test_rejects_nondefault_unroll_or_chase_lanes(self):
        expected = self.expected["dimm"]["0"]
        for field in ("  BW seq unroll      : 1", "  BW chase lanes     : 1"):
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError, "unexpected"):
                validate_configuration(self.current_header(expected).replace(field, field[:-1] + "2"),
                                       expected, "dimm")

    def test_rejects_missing_or_duplicate_new_fields(self):
        expected = self.expected["dimm"]["0"]
        field = "  BW seq unroll      : 1\n"
        for replacement in ("", field * 2):
            with self.subTest(replacement=replacement), self.assertRaises(RuntimeError):
                validate_configuration(self.current_header(expected).replace(field, replacement),
                                       expected, "dimm")

    def test_rejects_changed_cpu_or_memory_placement(self):
        expected = self.expected["dimm"]["0"]
        for old, new in (("Latency core       : 16", "Latency core       : 0"),
                         ("Latency NUMA node  : 1", "Latency NUMA node  : 0")):
            with self.subTest(field=old), self.assertRaisesRegex(RuntimeError, "differs"):
                validate_configuration(self.current_header(expected).replace(old, new), expected, "dimm")

    def test_rejects_unrecognized_configuration_changes(self):
        expected = self.expected["dimm"]["0"]
        with self.assertRaisesRegex(RuntimeError, "differs"):
            validate_configuration("  Unexpected option : 1\n" + self.current_header(expected),
                                   expected, "dimm")


if __name__ == "__main__":
    unittest.main()
