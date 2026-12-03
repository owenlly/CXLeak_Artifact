"""Figure 18 accounting and controller-scope regression checks."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from model import parse_point, validate_placement

ROOT=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('fig18_detector', ROOT/'controller/detector.py')
detector=importlib.util.module_from_spec(spec)
spec.loader.exec_module(detector)


class Metrics(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.lat='''[  10.0s] round 0: avg=2000.00 ns (32768 accesses)
[  39.8s] round 10: avg=500.00 ns (32768 accesses)
[  40.0s] round 20: avg=400.00 ns (32768 accesses)
[  54.8s] round 30: avg=300.00 ns (32768 accesses)
Latency (avg) : 700.00 ns
Latency (p90) : 800.00 ns
Latency (p95) : 900.00 ns
Latency (p99) : 1000.00 ns
'''
        (self.root/'lat_32.log').write_text(self.lat)
        (self.root/'bw_32.log').write_text('SUMMARY: threads=32, bandwidth=24000.00 MB/s\n')

    def test_tail_window_matches_paper_and_keeps_whole_run_bandwidth(self):
        row=parse_point(self.root,32)
        self.assertEqual(row['latency_post_mitigation_ns'],400)
        self.assertEqual(row['latency_ns'],700)
        self.assertEqual(row['bandwidth_MBps'],24000)
        self.assertEqual(row['tail_samples'],3)

    def test_missing_bandwidth_and_incomplete_latency_fail(self):
        (self.root/'bw_32.log').unlink()
        with self.assertRaises(FileNotFoundError):parse_point(self.root,32)
        (self.root/'bw_32.log').write_text('SUMMARY: threads=32, bandwidth=24000.00 MB/s\n')
        (self.root/'lat_32.log').write_text(self.lat.replace('54.8s','41.0s'))
        with self.assertRaisesRegex(ValueError,'Incomplete'):parse_point(self.root,32)

    def test_wrong_count_and_duplicate_summary_fail(self):
        for text in ['SUMMARY: threads=31, bandwidth=24000.00 MB/s\n',
                     'SUMMARY: threads=32, bandwidth=24000.00 MB/s\n'*2]:
            (self.root/'bw_32.log').write_text(text)
            with self.assertRaises(ValueError):parse_point(self.root,32)

    def test_idle_point_has_zero_bandwidth(self):
        (self.root/'lat_0.log').write_text(self.lat)
        self.assertEqual(parse_point(self.root,0)['bandwidth_MBps'],0)

    def test_placement_checks_require_every_worker(self):
        (self.root/'lat_2.log').write_text('Duration : 55 s\nStride : 64 bytes\nPLACEMENT: node=2 pages=512 verified=1\n')
        bw='Duration : 70 s\nStride : 64 bytes\n'
        record='PLACEMENT: node=2 pages=65536 verified=1\n'
        (self.root/'bw_2.log').write_text(bw+record*2)
        validate_placement(self.root,2)
        (self.root/'bw_2.log').write_text(bw+record)
        with self.assertRaises(ValueError):validate_placement(self.root,2)


class Controller(unittest.TestCase):
    def test_process_group_scope_excludes_unrelated_pid(self):
        with mock.patch.object(detector,'WORKLOAD_PGID',123), mock.patch.object(detector.os,'getpgid',return_value=999):
            self.assertFalse(detector.owned_pid(7))
            with mock.patch.object(detector.subprocess,'run') as execute:
                self.assertFalse(detector.migrate_pages(7,2,3))
                execute.assert_not_called()

    def test_padded_kernel_schemata_readback(self):
        self.assertTrue(detector.mba_readback_matches('    MB:0= 3000;1= 3000\n    L3:0=fffff;1=fffff\n',3000))
        for value in ('MB:0=3000;1=2000', 'MB:garbage', 'MB:0=3000;0=3000', 'L3:0=fffff'):
            self.assertFalse(detector.mba_readback_matches(value,3000))

    def test_queue_estimator_and_whitelist(self):
        self.assertEqual(detector.estimate_queue_entries(100,200,1000),0)
        self.assertAlmostEqual(detector.estimate_queue_entries(1200,200,64),1.048576)
        self.assertTrue(detector.is_whitelisted('latency',{'latency'}))
        self.assertFalse(detector.is_whitelisted('bandwidth',{'latency'}))



if __name__=='__main__':unittest.main()
