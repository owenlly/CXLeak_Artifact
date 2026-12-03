"""Validate physical-bit partitions and reject incomplete measurement evidence."""
import contextlib
import csv
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from plot import PHASES, analyze_device

ROOT = Path(__file__).resolve().parent


def write_csv(path, rows):
    with path.open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)


class Partition(unittest.TestCase):
    def test_c_address_generator_partitions_cache_lines_without_overlap(self):
        harness = r'''
#define main benchmark_main
#include "channel.c"
#undef main
#include <assert.h>
int main(void) {
    const size_t lines = 65536;
    unsigned char *seen = calloc(lines * 2, 1);
    assert(seen);
    for (int bit = 6; bit <= 20; bit++) {
        memset(seen, 0, lines * 2);
        for (size_t i = 0; i < lines; i++) {
            size_t a = offset(i, bit, 0), b = offset(i, bit, 1);
            assert((a ^ b) == (1ULL << bit));
            for (int value = 0; value < 2; value++) {
                size_t o = offset(i, bit, value);
                assert(o % 64 == 0 && o < lines * 128);
                assert(((o >> bit) & 1) == (unsigned)value);
                assert(!seen[o / 64]++);
                /* Permuted aligned physical frames preserve the selected bit. */
                uint64_t pa = 0x2080000000ULL + ((o / HUGE) ^ 3) * HUGE + o % HUGE;
                assert(((pa >> bit) & 1) == (unsigned)value);
            }
        }
        for (size_t i = 0; i < lines * 2; i++) assert(seen[i] == 1);
    }
    free(seen);
}
'''
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "partition.c"; source.write_text(harness)
            executable = Path(temp) / "partition"
            compiled = subprocess.run(["gcc", "-O2", "-Wall", "-Wextra", "-Werror", "-std=c11", "-I", str(ROOT / "benchmark"),
                                       str(source), "-lnuma", "-pthread", "-o", str(executable)], capture_output=True, text=True)
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            subprocess.run([str(executable)], check=True, timeout=10)


class Evidence(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.device = self.root / "asic-cxl-1"; self.device.mkdir()
        self.start = 130 * 2**30
        (self.root / "environment.json").write_text(json.dumps({
            "configurations": {"asic-cxl-1": {"region_start": self.start, "region_end": self.start + 8 * 2**30}},
            "parameters": {"bits": [6], "trials": 1, "seconds": 1}}))
        allocations = []
        for buf in range(31):
            for block in range(256 if buf == 30 else 128):
                allocations.append(dict(buffer=buf, block=block, physical_base=hex(self.start + len(allocations) * 2**21), bytes=2**21))
        write_csv(self.device / "allocation.csv", allocations)
        self.checks, self.points = [], []
        for ordinal, (name, (zero, one, probe)) in enumerate(PHASES.items()):
            for when in ("before", "after"):
                self.checks.append(dict(bit=6, trial=1, phase=name, ordinal=ordinal, when=when, pages_checked=2**21, valid=1))
            self.points.append(dict(bit=6, trial=1, phase=name, ordinal=ordinal, threads_zero=zero, threads_one=one,
                                    probe_value=probe, duration_s=1, bw_zero_gbs=zero, bw_one_gbs=one, bw_total_gbs=zero+one,
                                    probe_ns=200+zero*10, elapsed_min_s=1, elapsed_max_s=1.001, start_skew_ms=.1,
                                    pfn_stable=1, node_verified=1))
        self.save()

    def save(self):
        write_csv(self.device / "placement-checks.csv", self.checks)
        write_csv(self.device / "measurements.csv", self.points)

    def analyze(self):
        with contextlib.redirect_stdout(io.StringIO()):
            return analyze_device(self.root, "asic-cxl-1", self.root)

    def test_complete_grid_has_equal_worker_count_bandwidth_comparison(self):
        report = self.analyze()
        self.assertEqual(report["summary"][0]["split_gain"], 1)
        self.assertEqual(report["placement_checks"], 22)

    def test_missing_measurement_cannot_be_summarized(self):
        self.points.pop(); self.save()
        with self.assertRaisesRegex(ValueError, "Incomplete measurement grid"):
            self.analyze()

    def test_wrong_bit_value_group_counts_are_rejected(self):
        self.points[1]["threads_one"] = 1; self.save()
        with self.assertRaisesRegex(ValueError, "thread/bit placement"):
            self.analyze()

    def test_missing_post_measurement_placement_check_is_rejected(self):
        self.checks.pop(); self.save()
        with self.assertRaisesRegex(ValueError, "before/after placement"):
            self.analyze()

    def test_moved_pages_are_rejected(self):
        self.points[0]["pfn_stable"] = 0; self.save()
        with self.assertRaisesRegex(ValueError, "placement record"):
            self.analyze()


if __name__ == "__main__":
    unittest.main()
