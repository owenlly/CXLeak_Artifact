"""Regenerate Figure 11 from archived SPEC CPU2017 runtime measurements."""
import argparse
import json
import math
from pathlib import Path
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from archive_common import archive_output, positive, read_csv, verify_archive, write_csv

BENCHMARKS = ['602.gcc_s', '605.mcf_s', '620.omnetpp_s', '631.deepsjeng_s', '657.xz_s']
CONFIGURATIONS = [
    ('DIMM', 0, 'dimm', 'DIMM', '#9DB7D6'),
    ('DIMM', 1, 'dimm', 'DIMM + Cont.', '#456990'),
    ('ASIC-CXL-1', 0, 'asic-cxl-1', 'ASIC-CXL-1', '#F0A2A4'),
    ('ASIC-CXL-1', 1, 'asic-cxl-1', 'ASIC-CXL-1 + Cont.', '#D95F66'),
    ('ASIC-CXL-2', 0, 'asic-cxl-2', 'ASIC-CXL-2', '#8AD8CC'),
    ('ASIC-CXL-2', 1, 'asic-cxl-2', 'ASIC-CXL-2 + Cont.', '#2FAE9B'),
]


def filename(device, contention):
    condition = 'contention' if contention else 'no-contention'
    return f'{device.lower()}/{condition}.csv'


def load_points(data):
    reference = {}
    for row in read_csv(ROOT / 'reference_data/spec2017_combined.csv'):
        key = (row['Device'], int(row['Contention']), row['Benchmark'])
        if key in reference:
            raise ValueError(f'Duplicate result in archived combined table: {key}')
        reference[key] = positive(row['Run Time'])
    expected = {(device, contention, benchmark)
                for device, contention, _, _, _ in CONFIGURATIONS for benchmark in BENCHMARKS}
    if set(reference) != expected:
        raise ValueError('Expected 30 results in the archived combined table')

    selected = {}
    for device, contention, _, _, _ in CONFIGURATIONS:
        source = filename(device, contention)
        seen = set()
        for row in read_csv(data / source):
            benchmark = row['Benchmark']
            if benchmark not in BENCHMARKS:
                continue
            if benchmark in seen:
                raise ValueError(f'Duplicate benchmark: {source}: {benchmark}')
            seen.add(benchmark)
            if row['Peak Status'] != 'S' or row['Peak Selected'] != '1':
                raise ValueError(f'Incomplete or unselected result: {source}: {benchmark}')
            threads = int(row['Peak # Threads'])
            if threads <= 0:
                raise ValueError(f'Invalid thread count: {source}: {benchmark}')
            runtime = positive(row['Est. Peak Run Time'])
            key = (device, contention, benchmark)
            if not math.isclose(runtime, reference[key], rel_tol=1e-12, abs_tol=1e-12):
                raise ValueError(f'Runtime differs from archived combined table: {key}')
            selected[key] = (runtime, threads)
        if seen != set(BENCHMARKS):
            raise ValueError(f'Expected all five benchmarks in {source}')

    points = []
    for original_device, contention, device, _, _ in CONFIGURATIONS:
        for benchmark in BENCHMARKS:
            runtime, threads = selected[(original_device, contention, benchmark)]
            baseline, _ = selected[('DIMM', 0, benchmark)]
            points.append({
                'benchmark': benchmark, 'device': device, 'contention': contention,
                'source': filename(original_device, contention), 'peak_threads': threads,
                'runtime_s': runtime, 'baseline_source': filename('DIMM', 0),
                'baseline_runtime_s': baseline, 'normalized_runtime': runtime / baseline,
            })
    return points


def draw(points, out):
    plt.rcParams.update({'pdf.fonttype': 42, 'ps.fonttype': 42, 'font.size': 10})
    fig, ax = plt.subplots(figsize=(7.8, 3.6))
    x = np.arange(len(BENCHMARKS))
    width = .12
    for index, (_, contention, device, label, color) in enumerate(CONFIGURATIONS):
        values = [row['normalized_runtime'] for row in points
                  if row['device'] == device and row['contention'] == contention]
        positions = x + (index - 2.5) * width
        ax.bar(positions, values, width, label=label, color=color,
               edgecolor='#303030', linewidth=.4)
        for position, value in zip(positions, values):
            if value > 8:
                ax.annotate(f'{value:.2f}', xy=(position, 7.15),
                            xytext=(position + .55, 7.15), ha='center', va='center',
                            color='#B02425', fontsize=9,
                            arrowprops={'arrowstyle': '->', 'color': '#B02425', 'linewidth': .7})
    ax.set(ylabel='Normalized runtime', ylim=(0, 8), yticks=np.arange(0, 8.1, 2),
           xticks=x, xticklabels=BENCHMARKS)
    ax.tick_params(axis='x', labelsize=9)
    ax.set_axisbelow(True)
    ax.grid(axis='y', alpha=.22)
    handles, labels = ax.get_legend_handles_labels()
    fig.legend(handles, labels, loc='upper center', ncol=3, fontsize=9)
    fig.tight_layout(rect=(0, 0, 1, .82))
    for suffix in ('pdf', 'png'):
        fig.savefig(out / f'fig11-spec-contention.{suffix}', dpi=180, bbox_inches='tight')
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, default=ROOT / 'reference_data')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    data = args.results.resolve()
    verify_archive(ROOT)
    points = load_points(data)
    print(f'Using archived SPEC results: {data}; no SPEC execution.')
    files = [filename(device, contention) for device, contention, _, _, _ in CONFIGURATIONS]
    out = archive_output(ROOT, args.output, data, files, 'historical_spec_results')
    write_csv(out / 'fig11-points.csv', points)
    draw(points, out)
    (out / 'summary.json').write_text(json.dumps({
        'benchmark_count': len(BENCHMARKS), 'configuration_count': len(CONFIGURATIONS),
        'points': len(points), 'matches_archived_combined': True,
        'runtime_field': 'Est. Peak Run Time',
        'normalization': 'Same benchmark, DIMM without contention',
        'live_measurement': False,
    }, indent=2) + '\n')


if __name__ == '__main__':
    main()
