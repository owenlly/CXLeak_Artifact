"""Validate row sequences and raw-to-summary accounting without hardware."""
import csv
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from plot import analyze_device, validate_addresses, HUGE

ROOT = Path(__file__).resolve().parent


def write_csv(path, rows):
    with path.open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


class AddressConstruction(unittest.TestCase):
    def test_c_generator_rejects_missing_pages_and_bank_carries(self):
        # Exercise the actual C address constructor for both device mappings.
        program = r'''#define main benchmark_main
#include "row_hit.c"
#undef main
#include <assert.h>
int main(void) {
    block_t storage[32];
    blocks = storage;
    lookup_count = (1ULL << 39) / HUGE;
    lookup = calloc(lookup_count, sizeof(*lookup));
    for (int device = 0; device < 2; device++) {
        row_bit = device ? 22 : 18;
        col_bit = device ? 10 : 8;
        int width = device ? 16 : 18;
        row_mask = ((1ULL << width) - 1) << row_bit;
        for (int boundary = 0; boundary < 2; boundary++) {
            memset(lookup, 0, lookup_count * sizeof(*lookup));
            uint64_t base = boundary ? (1ULL << (row_bit + width)) - (2ULL << row_bit) : (16ULL << 30);
            base += 64;
            block_count = 0;
            for (int i = 0; i < 20; i++) {
                uint64_t index = (base + ((uint64_t)i << row_bit)) / HUGE;
                if (!lookup[index]) {
                    storage[block_count] = (block_t){index * HUGE, (unsigned char *)(uintptr_t)(0x10000000ULL + block_count * HUGE), false};
                    lookup[index] = ++block_count;
                }
            }
            sample_t sample;
            assert(make_sample(base, &sample) == !boundary);
            if (!boundary) {
                for (int i = 0; i < 20; i++) assert(sample.pa[i] == base + ((uint64_t)i << row_bit));
                assert(sample.pa[20] == (base ^ (1ULL << col_bit)));
                lookup[sample.pa[19] / HUGE] = 0;
                assert(!make_sample(base, &sample));
            }
        }
    }
    free(lookup);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'test.c'
            binary = Path(directory) / 'test'
            source.write_text(program)
            subprocess.run(['gcc', '-O2', '-Wall', '-Wextra', '-Werror', '-std=c11',
                            '-I', str(ROOT / 'benchmark'), str(source), '-lnuma', '-o', str(binary)], check=True)
            subprocess.run([str(binary)], check=True)

    def test_address_validator_checks_column_and_owned_allocation(self):
        for row, column, width in ((18, 8, 18), (22, 10, 16)):
            base = 16 << 30
            addresses = [base + (i << row) for i in range(20)] + [base ^ (1 << column)]
            frames = {a // HUGE * HUGE for a in addresses}
            region = (base, base + (1 << 30))
            validate_addresses(addresses, row, column, width, frames, region)
            wrong_hit = addresses[:-1] + [base ^ (1 << (column + 1))]
            with self.assertRaisesRegex(ValueError, 'column bit'):
                validate_addresses(wrong_hit, row, column, width, frames, region)
            with self.assertRaisesRegex(ValueError, 'owned allocation'):
                validate_addresses(addresses, row, column, width, frames - {max(frames)}, region)


class Measurements(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.device = 'asic-cxl-1'
        self.directory = self.root / self.device
        self.directory.mkdir()
        (self.root / 'environment.json').write_text(json.dumps({
            'devices': [self.device], 'configurations': {self.device: {
                'row_bit': 18, 'column_bit': 8, 'region_start': 16 << 30, 'region_end': 17 << 30}},
            'parameters': {'pairs': 100, 'repeats': 2000, 'sequence_length': 20, 'positions': list(range(1, 20))}}))
        addresses, checks, samples, results, frames = [], [], [], [], set()
        for position in range(1, 20):
            for sample in range(100):
                base = (16 << 30) + sample * 64
                group = [base + (i << 18) for i in range(20)] + [base ^ 256]
                for index, pa in enumerate(group):
                    frames.add(pa // HUGE * HUGE)
                    addresses.append(dict(rh_addr_location=position, sample=sample, address_index=index, physical_address=hex(pa)))
                for when in ('before', 'after'):
                    checks.append(dict(rh_addr_location=position, sample=sample, when=when,
                                       addresses_checked=21, pfn_stable=1, node_verified=1))
                record = dict(rh_addr_location=position, sample=sample, repeats=2000)
                for prefix, value in (('mixed', 120.75 + sample % 2), ('conflict', 125.25 + sample % 2)):
                    record.update({prefix + '_sum_cycles': int(value * 40000),
                                   prefix + '_cycles_per_access': value,
                                   prefix + '_legacy_cycles': int(value)})
                samples.append(record)
            results.append(dict(rh_addr_location=position, row_hit_seq_lat=120, row_miss_seq_lat=125,
                                mixed_exact_cycles=121.25, conflict_exact_cycles=125.75))
        self.rows = {'addresses.csv': addresses, 'placement-checks.csv': checks,
                     'samples.csv': samples, 'results.csv': results,
                     'allocation.csv': [dict(physical_base=hex(pa), bytes=HUGE) for pa in sorted(frames)]}
        for name, rows in self.rows.items():
            write_csv(self.directory / name, rows)

    def analyze(self):
        return analyze_device(self.root, self.device, self.root)

    def test_original_integer_averaging_and_raw_totals(self):
        report = self.analyze()
        self.assertEqual(report['samples'], 1900)
        self.assertEqual(report['placement_checks'], 3800)
        self.assertEqual(report['positions'][0]['row_hit_seq_lat'], 120)
        self.assertEqual(report['mean_mixed_cycles'], 121.25)

    def test_missing_sample_and_placement_check_are_rejected(self):
        for name in ('samples.csv', 'placement-checks.csv'):
            with self.subTest(file=name):
                write_csv(self.directory / name, self.rows[name][:-1])
                with self.assertRaises(ValueError):
                    self.analyze()
                write_csv(self.directory / name, self.rows[name])

    def test_nan_and_inconsistent_accounting_are_rejected(self):
        for name, field, value in (('samples.csv', 'mixed_sum_cycles', 1),
                                   ('samples.csv', 'mixed_cycles_per_access', 'nan'),
                                   ('results.csv', 'mixed_exact_cycles', 'nan'),
                                   ('results.csv', 'row_hit_seq_lat', 121)):
            with self.subTest(file=name, field=field):
                changed = [dict(row) for row in self.rows[name]]
                changed[0][field] = value
                write_csv(self.directory / name, changed)
                with self.assertRaises(ValueError):
                    self.analyze()
                write_csv(self.directory / name, self.rows[name])

    def test_moved_page_and_duplicate_addresses_are_rejected(self):
        changed = [dict(row) for row in self.rows['placement-checks.csv']]
        changed[0]['pfn_stable'] = 0
        write_csv(self.directory / 'placement-checks.csv', changed)
        with self.assertRaisesRegex(ValueError, 'verification'):
            self.analyze()
        write_csv(self.directory / 'placement-checks.csv', self.rows['placement-checks.csv'])
        changed = [dict(row) for row in self.rows['addresses.csv']]
        changed[20]['physical_address'] = changed[0]['physical_address']
        write_csv(self.directory / 'addresses.csv', changed)
        with self.assertRaisesRegex(ValueError, 'distinct'):
            self.analyze()


if __name__ == '__main__':
    unittest.main()
