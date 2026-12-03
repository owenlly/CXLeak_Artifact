"""Regenerate Figure 12 from the paper's archived SPEC CPU2017 measurements."""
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

BENCHMARKS = ['602.gcc_s', '605.mcf_s', '620.omnetpp_s', '625.x264_s',
              '631.deepsjeng_s', '657.xz_s']
STATES = ('off', 'on')
CONFIGURATIONS = [
    ('DIMM', 0, 'dimm', 'DIMM', '#9DB7D6'),
    ('DIMM', 1, 'dimm', 'DIMM + Cont.', '#456990'),
    ('ASIC-CXL-2', 0, 'asic-cxl-2', 'ASIC-CXL-2', '#8AD8CC'),
    ('ASIC-CXL-2', 1, 'asic-cxl-2', 'ASIC-CXL-2 + Cont.', '#2FAE9B'),
]


def filename(state, device, contention):
    configuration = 'snc2' if state == 'on' else 'non-snc'
    condition = 'contention' if contention else 'no-contention'
    return f'{configuration}/{device.lower()}/{condition}.csv'


def load_points(data):
    runtime = {}
    for state in STATES:
        for original_device, contention, _, _, _ in CONFIGURATIONS:
            source = filename(state, original_device, contention)
            selected = {}
            for row in read_csv(data / source):
                benchmark = row['Benchmark']
                if benchmark not in BENCHMARKS:
                    continue
                if benchmark in selected:
                    raise ValueError(f'Duplicate benchmark: {source}: {benchmark}')
                if (row['Peak Status'] != 'S' or row['Peak Selected'] != '1'
                        or row['Peak # Threads'] != '16'):
                    raise ValueError(f'Unexpected SPEC status/configuration: {source}: {benchmark}')
                selected[benchmark] = positive(row['Est. Peak Run Time'])
            if set(selected) != set(BENCHMARKS):
                raise ValueError(f'Expected all six SPEC benchmarks in {source}')
            runtime[source] = selected

    points = []
    for state in STATES:
        baseline_source = filename(state, 'DIMM', 0)
        for original_device, contention, device, _, _ in CONFIGURATIONS:
            source_state = 'on' if device == 'asic-cxl-2' else state
            source = filename(source_state, original_device, contention)
            for benchmark in BENCHMARKS:
                baseline = runtime[baseline_source][benchmark]
                points.append({
                    'panel_snc2': state, 'benchmark': benchmark, 'device': device,
                    'contention': contention, 'source_snc2': source_state, 'source': source,
                    'runtime_s': runtime[source][benchmark], 'baseline_source': baseline_source,
                    'baseline_runtime_s': baseline,
                    'normalized_runtime': runtime[source][benchmark] / baseline,
                })
    return points


def draw_panel(ax, points, state):
    x = np.arange(len(BENCHMARKS))
    width = .18
    for index, (_, contention, device, label, color) in enumerate(CONFIGURATIONS):
        values = [row['normalized_runtime'] for row in points
                  if row['panel_snc2'] == state and row['device'] == device
                  and row['contention'] == contention]
        ax.bar(x + (index - 1.5) * width, values, width, label=label,
               color=color, edgecolor='#303030', linewidth=.4)
    panel = '(a) SNC2 Off' if state == 'off' else '(b) SNC2 On'
    ax.set(xlabel=panel, ylim=(0, 8), yticks=np.arange(0, 8.1, 2),
           xticks=x, xticklabels=[b.split('.')[0] for b in BENCHMARKS])
    ax.set_axisbelow(True)
    ax.grid(axis='y', alpha=.22)


def save_figure(fig, out, name):
    for suffix in ('pdf', 'png'):
        fig.savefig(out / f'{name}.{suffix}', dpi=180, bbox_inches='tight')
    plt.close(fig)


def draw(points, out):
    plt.rcParams.update({'pdf.fonttype': 42, 'ps.fonttype': 42, 'font.size': 10})
    fig, axes = plt.subplots(1, 2, figsize=(8, 3.2), sharey=True)
    for ax, state in zip(axes, STATES):
        draw_panel(ax, points, state)
    axes[0].set_ylabel('Normalized runtime')
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc='upper center', ncol=4, fontsize=9)
    fig.tight_layout(rect=(0, 0, 1, .88))
    save_figure(fig, out, 'fig12-spec-snc')
    for state in STATES:
        fig, ax = plt.subplots(figsize=(4.8, 3.2), constrained_layout=True)
        draw_panel(ax, points, state)
        ax.set_ylabel('Normalized runtime')
        ax.legend(loc='upper left', ncol=2, fontsize=8)
        name = 'fig12a-snc2-off' if state == 'off' else 'fig12b-snc2-on'
        save_figure(fig, out, name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, default=ROOT / 'reference_data')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    data = args.results.resolve()
    verify_archive(ROOT)
    points = load_points(data)
    verify_points(points, read_csv(ROOT / 'reference_data/paper-script-points.csv'))
    print(f'Using archived SPEC results: {data}; no SPEC execution.')
    files = [filename(state, device, contention) for state in STATES
             for device, contention, _, _, _ in CONFIGURATIONS]
    out = archive_output(ROOT, args.output, data, files, 'historical_spec_results')
    write_csv(out / 'fig12-points.csv', points)
    draw(points, out)
    (out / 'summary.json').write_text(json.dumps({
        'benchmark_count': len(BENCHMARKS), 'configuration_count_per_panel': len(CONFIGURATIONS),
        'panel_count': len(STATES), 'points': len(points),
        'matches_original_script_points': True,
        'reference_points_origin': 'Derived from the unmodified paper plotting script during AE packaging',
        'runtime_field': 'Est. Peak Run Time',
        'normalization': 'Same benchmark, DIMM without contention, panel SNC2 state',
        'cxl_source_snc2': {'off_panel': 'on', 'on_panel': 'on'},
        'archived_csv_count': len(files),
        'plotted_csv_count': len({row['source'] for row in points}),
        'live_measurement': False,
    }, indent=2) + '\n')
    print('Verified all 48 points against the original paper script.')


if __name__ == '__main__':
    main()
