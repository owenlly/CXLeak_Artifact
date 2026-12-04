"""Check split isolation and consistency between original traces and NumPy data."""
import csv
import gzip
import io
import unittest
import json
import tempfile

import numpy as np
import pandas as pd

from model import DEVICES, ROOT, SPLITS, checkpoint_path, data_directory, class_names, load_split, normalize_trace, numpy_directory, read_predictions, reference_predictions, split_indices


class FixedDatasetMixin:
    device = None
    cnn_metrics = None
    xgboost_metrics = None

    def test_xgboost_predictions_and_separate_split(self):
        parts = split_indices('xgboost')
        np.testing.assert_array_equal(np.sort(np.concatenate(list(parts.values()))), np.arange(10000))
        self.assertEqual(len(parts['train']), 8000)
        self.assertEqual(len(parts['test']), 2000)
        self.assertFalse(np.array_equal(parts['test'], split_indices()['test']))
        row, matrix = read_predictions(reference_predictions('xgboost', self.device), 'xgboost', self.device)
        self.assertEqual(row['test_samples'], 2000)
        self.assertEqual(round(row['top1_accuracy_pct'], 2), self.xgboost_metrics[0])
        self.assertEqual(round(row['top3_accuracy_pct'], 2), self.xgboost_metrics[1])
        self.assertEqual(round(row['f1_weighted_pct'], 2), self.xgboost_metrics[2])
        self.assertEqual(matrix.sum(), 2000)

    def test_xgboost_features_match_raw_traces(self):
        from models.xgboost.features import extract_features
        sites = class_names(self.device)
        for split in ('train', 'test'):
            x, y, indices = load_split(numpy_directory('xgboost', self.device), split, 'xgboost')
            for position in (0, len(indices) // 2, len(indices) - 1):
                index = int(indices[position])
                self.assertEqual(y[position], index // 200)
                path = data_directory(self.device) / 'raw' / sites[index // 200] / f'run_{index % 200}.csv.gz'
                lat = pd.read_csv(path)['latency_ns'].to_numpy()
                np.testing.assert_array_equal(x[position], extract_features(lat))

    def test_disjoint_complete_stratified_splits(self):
        parts = split_indices()
        combined = np.concatenate(list(parts.values()))
        np.testing.assert_array_equal(np.sort(combined), np.arange(10000))
        for name, indices in parts.items():
            self.assertEqual(len(indices), SPLITS[name])
            np.testing.assert_array_equal(np.bincount(indices // 200),
                                          np.full(50, SPLITS[name] // 50))

    def test_raw_csvs_match_each_saved_split(self):
        with (data_directory(self.device) / 'samples.csv').open(newline='') as stream:
            records = {int(r['source_index']): r for r in csv.DictReader(stream)}
        self.assertEqual(len(records), 10000)
        sites = class_names(self.device)
        for record in records.values():
            self.assertEqual(record['site'], sites[int(record['class_id'])])
            self.assertEqual(record['path'],
                             f"raw/{record['site']}/run_{record['run_id']}.csv.gz")
        for split in SPLITS:
            x, _, indices = load_split(numpy_directory('cnn-bigru', self.device), split)
            for position in (0, len(indices) // 2, len(indices) - 1):
                record = records[int(indices[position])]
                self.assertEqual(record['split'], split)
                with gzip.open(data_directory(self.device) / record['path'], 'rb') as stream:
                    values = pd.read_csv(io.BytesIO(stream.read()))['latency_ns'].to_numpy()
                np.testing.assert_array_equal(x[position], normalize_trace(values))

    def test_saved_predictions_reproduce_paper_metrics(self):
        row, matrix = read_predictions(reference_predictions('cnn-bigru', self.device), 'cnn-bigru', self.device)
        self.assertEqual(round(row['top1_accuracy_pct'], 2), self.cnn_metrics[0])
        self.assertEqual(round(row['top3_accuracy_pct'], 2), self.cnn_metrics[1])
        self.assertEqual(round(row['f1_weighted_pct'], 2), self.cnn_metrics[2])
        self.assertEqual(matrix.sum(), 2000)
        np.testing.assert_array_equal(matrix.sum(axis=1), np.full(50, 40))


class ASICCXL1(FixedDatasetMixin, unittest.TestCase):
    device = 'asic-cxl-1'
    cnn_metrics = (95.45, 99.30, 95.45)
    xgboost_metrics = (55.40, 78.50, 55.19)


class ASICCXL2(FixedDatasetMixin, unittest.TestCase):
    device = 'asic-cxl-2'
    cnn_metrics = (92.30, 98.90, 92.26)
    xgboost_metrics = (76.45, 93.65, 76.42)


class FPGACXL(FixedDatasetMixin, unittest.TestCase):
    device = 'fpga-cxl'
    cnn_metrics = (97.95, 99.45, 97.95)
    xgboost_metrics = (91.75, 98.75, 91.68)


class DeviceSelection(unittest.TestCase):
    def test_devices_keep_their_original_class_order_and_models(self):
        orders = {device: class_names(device) for device in DEVICES}
        self.assertEqual(len({frozenset(order) for order in orders.values()}), 1)
        self.assertNotEqual(orders['asic-cxl-1'], orders['asic-cxl-2'])
        self.assertEqual(orders['asic-cxl-2'][0], 'weather.com')
        for scope in ('cnn-bigru', 'xgboost'):
            self.assertEqual(len({checkpoint_path(scope, device) for device in DEVICES}),
                             len(DEVICES))

    def test_explicit_result_from_other_device_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            from pathlib import Path
            directory = Path(temporary)
            (directory / 'environment.json').write_text(json.dumps({
                'devices': ['asic-cxl-1'], 'scopes': ['cnn-bigru']}))
            with self.assertRaisesRegex(ValueError, 'selected device'):
                read_predictions(directory, 'cnn-bigru', 'asic-cxl-2')

    def test_reference_from_other_device_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'selected device'):
            read_predictions(reference_predictions('cnn-bigru', 'asic-cxl-1'),
                             'cnn-bigru', 'asic-cxl-2')


if __name__ == '__main__':
    unittest.main()
