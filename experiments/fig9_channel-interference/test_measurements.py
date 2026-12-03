"""Guard against accepting the wrong topology or incomplete measurements."""
import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import run
from plot import validate_run


class TopologyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.cpu, self.nodes = root / "cpu", root / "node"
        for cpu in range(64):
            path = self.cpu / f"cpu{cpu}"
            (path / f"node{cpu // 16}").mkdir(parents=True)
            (path / "topology").mkdir()
            (path / "topology/physical_package_id").write_text(str(cpu // 32))
            (path / "topology/core_id").write_text(str(cpu % 32))
        for node in (0, 1):
            path = self.nodes / f"node{node}"
            (path / f"memory{node}").mkdir(parents=True)
            (path / "meminfo").write_text(f"Node {node} MemFree: 20000000 kB\n")
        for target, value in (("CPU", self.cpu), ("NODES", self.nodes)):
            context = patch.object(run, target, value)
            context.start()
            self.addCleanup(context.stop)
        context = patch.object(run.os, "sched_getaffinity", return_value=set(range(64)))
        context.start()
        self.addCleanup(context.stop)

    def test_accepts_two_snc_domains_on_the_same_socket(self):
        config = run.topology("dimm")
        self.assertEqual((config["batch1_node"], config["batch2_node"]), (0, 1))

    def test_rejects_non_snc_cpu_layout(self):
        (self.cpu / "cpu16/node1").rename(self.cpu / "cpu16/node0")
        with self.assertRaisesRegex(RuntimeError, "Enable SNC2"):
            run.topology("dimm")

    def test_rejects_two_domains_on_different_sockets(self):
        (self.cpu / "cpu16/topology/physical_package_id").write_text("1")
        with self.assertRaisesRegex(RuntimeError, "expected node1, socket0"):
            run.topology("dimm")

    def test_rejects_smt_siblings_as_separate_physical_cores(self):
        (self.cpu / "cpu16/topology/core_id").write_text("0")
        with self.assertRaisesRegex(RuntimeError, "distinct physical cores"):
            run.topology("dimm")


class ResultTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.rows = [{
            "batch2_threads": str(threads), "batch1_bw_MBps": "20000",
            "batch2_bw_MBps": str(threads * 100), "total_bw_MBps": str(20000 + threads * 100),
            "summary_line": f"SUMMARY: batch1_threads=16, batch1_channel=0, batch1_bw=20000 MB/s, "
                            f"batch2_threads={threads}, batch2_channel=1, batch2_bw={threads * 100} MB/s, "
                            f"total_bw={20000 + threads * 100} MB/s",
        } for threads in range(17)]

    def validate(self):
        with (self.root / "summary.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=self.rows[0].keys())
            writer.writeheader()
            writer.writerows(self.rows)
        return validate_run(self.root, "asic-cxl-1", require_logs=False)

    def test_rejects_partial_and_duplicate_sweeps(self):
        self.rows.pop()
        with self.assertRaisesRegex(ValueError, "complete"):
            self.validate()
        self.rows.append(self.rows[-1])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.validate()

    def test_rejects_nonfinite_bandwidth(self):
        self.rows[4]["total_bw_MBps"] = "nan"
        with self.assertRaisesRegex(ValueError, "Non-finite"):
            self.validate()

    def test_rejects_csv_disagreeing_with_raw_summary(self):
        self.rows[4]["summary_line"] = self.rows[4]["summary_line"].replace("threads=16", "threads=15")
        with self.assertRaisesRegex(ValueError, "disagrees"):
            self.validate()

    def test_rejects_logs_without_measurement_configuration(self):
        self.validate()
        (self.root / "logs").mkdir()
        (self.root / "logs/batch2_threads_0.log").write_text(self.rows[0]["summary_line"])
        with self.assertRaisesRegex(ValueError, "Wrong Duration"):
            validate_run(self.root, "asic-cxl-1")


if __name__ == "__main__":
    unittest.main()
