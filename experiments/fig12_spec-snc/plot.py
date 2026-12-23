"""Draw Figure 12 from the SPEC CPU2017 CSVs for each panel's SNC2 state."""
import argparse
import json
from pathlib import Path
import sys

import matplotlib
matplotlib.use('Agg')
from matplotlib.font_manager import FontProperties
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from archive_common import archive_output, positive, read_csv, verify_points, write_csv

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
            source = filename(state, original_device, contention)
            for benchmark in BENCHMARKS:
                baseline = runtime[baseline_source][benchmark]
                points.append({
                    'panel_snc2': state, 'benchmark': benchmark, 'device': device,
                    'contention': contention, 'source_snc2': state, 'source': source,
                    'runtime_s': runtime[source][benchmark], 'baseline_source': baseline_source,
                    'baseline_runtime_s': baseline,
                    'normalized_runtime': runtime[source][benchmark] / baseline,
                })
    return points


def draw_panel(ax, points, state):
    x = np.arange(len(BENCHMARKS))
    width = .16
    for index, (_, contention, device, label, color) in enumerate(CONFIGURATIONS):
        values = [row['normalized_runtime'] for row in points
                  if row['panel_snc2'] == state and row['device'] == device
                  and row['contention'] == contention]
        ax.bar(x + (index - 1.5) * width, values, width, label=label,
               color=color, edgecolor='#303030', linewidth=.35)
    panel = '(a) SNC2 Off' if state == 'off' else '(b) SNC2 On'
    ax.set(ylim=(0, 8), yticks=np.arange(0, 8.1, 2),
           xticks=x, xticklabels=[b.split('.')[0] for b in BENCHMARKS])
    ax.set_xlabel(panel, labelpad=3.2)
    ax.tick_params(labelsize=6.5, pad=1)
    ax.grid(axis='y', alpha=.22, linewidth=.45)


def save_figure(fig, out, name):
    for suffix in ('pdf', 'png'):
        fig.savefig(out / f'{name}.{suffix}', dpi=360, bbox_inches='tight')
    plt.close(fig)


def draw(points, out):
    plt.rcParams.update({'pdf.fonttype': 42, 'ps.fonttype': 42, 'font.size': 8.2,
                         'axes.linewidth': .55, 'xtick.major.width': .55,
                         'ytick.major.width': .55, 'savefig.pad_inches': .025})
    font = Path('/usr/share/fonts/opentype/linux-libertine/LinLibertine_RB.otf')
    panel_font = (FontProperties(fname=str(font), size=8.2) if font.is_file()
                  else FontProperties(family='serif', weight='bold', size=8.2))
    fig, axes = plt.subplots(1, 2, figsize=(3.8, 1.55), sharey=True,
                             gridspec_kw={'wspace': .1})
    for ax, state in zip(axes, STATES):
        draw_panel(ax, points, state)
        ax.xaxis.label.set_fontproperties(panel_font)
    axes[0].set_ylabel('Normalized Runtime', fontsize=7.2, labelpad=4)
    handles, labels = axes[0].get_legend_handles_labels()
    legend = fig.legend(handles, labels, loc='lower center', bbox_to_anchor=(.59, .735),
                        ncol=4, fontsize=6.5, framealpha=.9, columnspacing=.5,
                        handlelength=1, handletextpad=.3, borderpad=.24)
    legend.get_frame().set_edgecolor('#B0B0B0')
    legend.get_frame().set_linewidth(.45)
    fig.subplots_adjust(left=.16, right=.995, bottom=.29, top=.74)
    save_figure(fig, out, 'fig12-spec-snc')
    for state in STATES:
        fig, ax = plt.subplots(figsize=(3.2, 2), constrained_layout=True)
        draw_panel(ax, points, state)
        ax.set_ylabel('Normalized Runtime')
        ax.legend(loc='upper left', ncol=2, fontsize=6.5)
        name = 'fig12a-snc2-off' if state == 'off' else 'fig12b-snc2-on'
        save_figure(fig, out, name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, default=ROOT / 'reference_data')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    data = args.results.resolve()
    points = load_points(data)
    verify_points(points, read_csv(ROOT / 'reference_data/paper-script-points.csv'))
    print(f'Using archived SPEC results: {data}; no SPEC execution.')
    files = sorted({row['source'] for row in points})
    out = archive_output(ROOT, args, data, files, 'historical_spec_results')
    write_csv(out / 'fig12-points.csv', points)
    draw(points, out)
    (out / 'summary.json').write_text(json.dumps({
        'benchmark_count': len(BENCHMARKS), 'configuration_count_per_panel': len(CONFIGURATIONS),
        'panel_count': len(STATES), 'points': len(points),
        'matches_paper_script_points': True,
        'runtime_field': 'Est. Peak Run Time',
        'normalization': 'Same benchmark, DIMM without contention, panel SNC2 state',
        'cxl_source_snc2': {f"{row['panel_snc2']}_panel": row['source_snc2']
                            for row in points if row['device'] == 'asic-cxl-2'},
        'archived_csv_count': len(STATES) * len(CONFIGURATIONS),
        'plotted_csv_count': len(files),
        'live_measurement': False,
    }, indent=2) + '\n')
    print(f'Verified all {len(points)} points against paper-script-points.csv.')


if __name__ == '__main__':
    main()
