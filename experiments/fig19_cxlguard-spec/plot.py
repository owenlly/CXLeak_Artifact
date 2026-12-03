"""Regenerate Figure 19 from archived SPEC runtime results."""
import argparse
import json
from pathlib import Path
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from archive_common import archive_output, positive, read_csv, verify_archive, verify_points, write_csv

BENCHMARKS = ['602.gcc_s', '605.mcf_s', '620.omnetpp_s', '631.deepsjeng_s', '657.xz_s']
CONFIGURATIONS = [
    ('no-aggressor/results.csv', 'No aggressor', '#9DB7D6'),
    ('mba-cpu-cap/results.csv', 'MBA + CPU cap', '#D95F66'),
    ('page-migration/results.csv', 'Page migration', '#2FAE9B'),
]


def load_points(data):
    runtime = {}
    for filename, _, _ in CONFIGURATIONS:
        selected = {}
        for row in read_csv(data / filename):
            benchmark = row['Benchmark']
            if benchmark not in BENCHMARKS:
                continue
            if benchmark in selected:
                raise ValueError(f'Duplicate benchmark in {filename}: {benchmark}')
            if row['Peak Status'] != 'S' or row['Peak Selected'] != '1' or row['Peak # Threads'] != '16':
                raise ValueError(f'Unexpected SPEC status/configuration: {filename}: {benchmark}')
            selected[benchmark] = positive(row['Est. Peak Run Time'])
        if set(selected) != set(BENCHMARKS):
            raise ValueError(f'Expected all five SPEC benchmarks in {filename}')
        runtime[filename] = selected
    rows = []
    for filename, label, _ in CONFIGURATIONS:
        for benchmark in BENCHMARKS:
            baseline = runtime['no-aggressor/results.csv'][benchmark]
            rows.append({'benchmark': benchmark, 'configuration': label, 'source': filename,
                         'runtime_s': runtime[filename][benchmark], 'baseline_runtime_s': baseline,
                         'normalized_runtime': runtime[filename][benchmark] / baseline})
    verify_points(rows, read_csv(data / 'spec2017_cxlguard_points.csv'))
    return rows


def draw(points, out):
    plt.rcParams.update({'pdf.fonttype': 42, 'ps.fonttype': 42, 'font.size': 10})
    fig, ax = plt.subplots(figsize=(6.4, 3.0), constrained_layout=True)
    x = np.arange(len(BENCHMARKS))
    width = .23
    for index, (filename, label, color) in enumerate(CONFIGURATIONS):
        values = [row['normalized_runtime'] for row in points if row['source'] == filename]
        ax.bar(x + (index - 1) * width, values, width, color=color, edgecolor='#303030',
               linewidth=.4, label=label)
    ax.set(xlabel='SPEC CPU2017 benchmark', ylabel='Normalized runtime', ylim=(0, 2),
           xticks=x, xticklabels=[b.split('.')[0] for b in BENCHMARKS], yticks=np.arange(0, 2.1, .5))
    ax.grid(axis='y', alpha=.25)
    ax.set_axisbelow(True)
    ax.legend(loc='upper center', ncol=3, fontsize=8)
    for suffix in ('pdf', 'png'):
        fig.savefig(out / f'fig19-cxlguard-spec.{suffix}', dpi=180)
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
    files = [item[0] for item in CONFIGURATIONS] + ['spec2017_cxlguard_points.csv']
    out = archive_output(ROOT, args.output, data, files, 'historical_spec_results')
    write_csv(out / 'fig19-points.csv', points)
    draw(points, out)
    (out / 'summary.json').write_text(json.dumps({
        'benchmark_count': len(BENCHMARKS), 'configuration_count': len(CONFIGURATIONS),
        'points': len(points), 'matches_archived_points': True,
        'runtime_field': 'Est. Peak Run Time', 'normalization': 'same benchmark, no aggressor',
        'live_measurement': False}, indent=2) + '\n')


if __name__ == '__main__':
    main()
