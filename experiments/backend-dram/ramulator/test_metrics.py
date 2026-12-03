"""Protect the paper's counter interpretation and rejection of partial output."""
from pathlib import Path
import tempfile
import unittest
from model import metrics


class MetricsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'point.stats'
        lines = ['impl: ChRaBgCoBaRo', 'total_num_read_requests: 800000',
                 'total_num_write_requests: 200000', 'total_num_other_requests: 0',
                 'memory_system_cycles: 10000000']
        for channel in (0, 1):
            lines.extend([f'id: Channel {channel}', f'num_read_reqs_{channel}: 900000000',
                          f'avg_read_latency_{channel}: 0.1', f'read_latency_{channel}: 200000000'])
            for kind in ('read', 'write'):
                for event in ('hits', 'misses', 'conflicts'):
                    value = (400000 if kind == 'read' else 100000) if event == 'hits' else 0
                    lines.append(f'{kind}_row_{event}_{channel}: {value}')
        self.text = '\n'.join(lines) + '\n'

    def measure(self, text=None):
        self.path.write_text(self.text if text is None else text)
        return metrics(self.path, 'mixed', 'linear')

    def test_uses_row_events_instead_of_enqueue_attempt_counters(self):
        result = self.measure()
        self.assertEqual(result['latency_cycles'], 500)
        self.assertEqual(result['latency_ns'], 312.5)
        self.assertAlmostEqual(result['bandwidth_gbs'], 10.24)

    def test_rejects_incomplete_trace(self):
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            self.measure(self.text.replace('total_num_read_requests: 800000', 'total_num_read_requests: 799999'))

    def test_rejects_truncated_stats(self):
        with self.assertRaisesRegex(ValueError, 'expected one'):
            self.measure(self.text.replace('read_latency_1: 200000000\n', ''))

    def test_rejects_wrong_mapper(self):
        with self.assertRaisesRegex(ValueError, 'incorrect address mapper'):
            self.measure(self.text.replace('ChRaBgCoBaRo', 'MOP4CLXORRowBits'))

    def test_rejects_nonfinite_and_negative_counters(self):
        for value in ('nan', 'inf', '-1'):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'invalid'):
                self.measure(self.text.replace('memory_system_cycles: 10000000', 'memory_system_cycles: '+value))


if __name__ == '__main__':
    unittest.main()
