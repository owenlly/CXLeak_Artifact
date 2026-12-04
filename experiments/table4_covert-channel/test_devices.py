"""Check device isolation, restoration and original Table IV statistics."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import machine
from model import SCOPES, archived_attempts, archived_trials, summarize
from plot import rows_from
import run

ROOT = Path(__file__).resolve().parent


class Devices(unittest.TestCase):
    def restore_fixture(self, saved_node):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for node in (2, 4):
                huge = root / f'node{node}/hugepages/hugepages-2048kB'
                huge.mkdir(parents=True)
                (huge / 'nr_hugepages').write_text('11')
            owned = root / 'owned'
            owned.mkdir()
            state = {'machine': {'saved': True}, 'hugepages': '3',
                     'huge_directory': str(owned)}
            if saved_node is not None:
                state['hugepage_node'] = saved_node
            with patch.object(machine, 'NODES', root), patch.object(machine, 'restore_state') as restore:
                run.restore(state)
                restored_node = saved_node if saved_node is not None else 2
                for node in (2, 4):
                    value = (run.hugepage_directory(node) / 'nr_hugepages').read_text()
                    self.assertEqual(value, '3' if node == restored_node else '11')
                restore.assert_called_once_with(state['machine'])
                self.assertFalse(owned.exists())

    def test_restore_asic_cxl_2_does_not_change_asic_cxl_1_hugepages(self):
        self.restore_fixture(4)

    def test_restore_existing_asic_cxl_1_state_without_node_field(self):
        self.restore_fixture(None)

    def test_original_asic_cxl_2_logs_reproduce_paper_and_fit_attempt_limit(self):
        reference = ROOT / 'reference_data/asic-cxl-2'
        expected = {'cross-process': (7.93, 4.85), 'cross-vm': (6.96, 11.87)}
        for scope in SCOPES:
            attempts = archived_attempts(reference, scope)
            row = summarize(scope, archived_trials(reference, scope), attempts, 'asic-cxl-2')
            self.assertEqual(row['device'], 'ASIC-CXL-2')
            self.assertEqual((round(row['bandwidth_kbps'], 2), round(row['error_rate_pct'], 2)), expected[scope])
            self.assertGreaterEqual(machine.benchmark_config('asic-cxl-2', scope)['maximum_attempts'], attempts)

    def test_archived_fpga_cxl_logs_reproduce_paper(self):
        reference = ROOT / 'reference_data/fpga-cxl'
        # Table IV truncates these bandwidths to 5.81 and 5.88 kbps.
        expected = {'cross-process': (5.82, 4.73), 'cross-vm': (5.89, 6.80)}
        for scope in SCOPES:
            row = rows_from(reference, [scope], 'fpga-cxl')[0]
            self.assertEqual(row['device'], 'FPGA-CXL')
            self.assertEqual((round(row['bandwidth_kbps'], 2), round(row['error_rate_pct'], 2)), expected[scope])

    def test_plot_rejects_saved_run_from_another_device(self):
        with tempfile.TemporaryDirectory() as directory:
            data = Path(directory)
            (data / 'environment.json').write_text(json.dumps({'devices': ['asic-cxl-1']}))
            with self.assertRaisesRegex(ValueError, 'selected device'):
                rows_from(data, ['cross-process'], 'asic-cxl-2')


class ReferenceLayout(unittest.TestCase):
    def test_each_device_and_scenario_reproduces_its_saved_summary(self):
        reference = ROOT / 'reference_data'
        for device in ('asic-cxl-1', 'asic-cxl-2', 'pool-cxl'):
            with (reference / device / 'summary.csv').open() as stream:
                saved = list(csv.DictReader(stream))
            requested = 'asic-cxl-1' if device == 'pool-cxl' else device
            scopes = [row['scope'] for row in saved]
            for source in (reference, reference / device):
                with self.subTest(device=device, source=source):
                    actual = rows_from(source, scopes, requested)
                    self.assertEqual(len(actual), len(saved))
                    for row, expected in zip(actual, saved):
                        self.assertEqual(row.keys(), expected.keys())
                        for key, value in row.items():
                            if isinstance(value, (float, int)):
                                self.assertAlmostEqual(value, float(expected[key]))
                            else:
                                self.assertEqual(value, expected[key])

    def test_archive_device_directories_cannot_be_mislabeled(self):
        for stored, requested in (('asic-cxl-1', 'asic-cxl-2'),
                                  ('asic-cxl-2', 'asic-cxl-1')):
            with self.subTest(stored=stored, requested=requested):
                with self.assertRaisesRegex(ValueError, 'selected device'):
                    rows_from(ROOT / 'reference_data' / stored,
                              ['cross-process'], requested)

    def test_combined_archive_keeps_pool_and_asic_rows_separate(self):
        rows = rows_from(ROOT / 'reference_data',
                         ['cross-process', 'cross-vm', 'cross-machine'])
        self.assertEqual([(r['device'], r['scope']) for r in rows],
                         [('ASIC-CXL-1', 'cross-process'), ('ASIC-CXL-1', 'cross-vm'),
                          ('Pool-CXL', 'cross-machine')])


if __name__ == '__main__':
    unittest.main()
