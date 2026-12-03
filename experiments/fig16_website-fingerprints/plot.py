"""Plot the live website demo or explicitly selected paper traces."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from model import SITES, load_trace, summarize
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from reviewer_common import select_results, plot_output
from archive_common import verify_archive, write_csv


def panel(ax, scope, points, index, archived, paper=False):
    ax.scatter([p['time_s'] for p in points], [p['plot_latency_ns'] for p in points],
               color='#456990', s=.42 if paper else 1., alpha=.88, linewidths=0)
    ax.text(.03, .94, f'({chr(97 + index)}) {SITES[scope]}', transform=ax.transAxes,
            fontsize=6.2 if paper else 9, fontweight='bold', ha='left', va='top')
    ax.set_xlim(0, 16 if paper else 20)
    ax.set_xticks([0, 4, 8, 12, 16] if paper else [0, 5, 10, 15, 20])
    if archived and paper:
        ax.set_ylim(400, 480)
        ax.set_yticks([400, 440, 480])
    else:
        ax.margins(y=.15)
        ax.yaxis.set_major_locator(plt.MaxNLocator(4))
    for spine in ax.spines.values(): spine.set_linewidth(.45)
    ax.tick_params(axis='both', width=.45, length=2.2, pad=1., labelsize=5.8 if paper else 8)
    ax.grid(axis='y', color='#D0D7E2', linewidth=.45, alpha=.9)
    ax.set_axisbelow(True)
    ax.set_xlabel('Time (s)', fontsize=6.8 if paper else 9, labelpad=1.2)
    ax.set_ylabel('Latency (ns)', fontsize=6.8 if paper else 9, labelpad=1.4)


def save(fig, out, name):
    for suffix in ('pdf', 'png'): fig.savefig(out / f'{name}.{suffix}', dpi=300)
    plt.close(fig)


def draw(traces, out, archived=False):
    plt.rcParams.update({'pdf.fonttype': 42, 'ps.fonttype': 42})
    for scope, points in traces.items():
        fig, ax = plt.subplots(figsize=(6.4, 2.5), constrained_layout=True)
        panel(ax, scope, points, list(SITES).index(scope), archived)
        save(fig, out, f'{SITES[scope]}')
    if all(scope in traces for scope in ('google', 'baidu')):
        fig, axes = plt.subplots(1, 2, figsize=(3.32, .90), sharex=True, sharey=True)
        for i, scope in enumerate(('google', 'baidu')):
            panel(axes[i], scope, traces[scope], i, archived, paper=True)
        axes[1].set_ylabel('')
        fig.subplots_adjust(left=.11, right=.985, bottom=.28, top=.97, wspace=.16)
        save(fig, out, 'fig16-website-fingerprints')
    if len(traces) > 1:
        columns = 2
        rows = (len(traces) + 1) // 2
        fig, axes = plt.subplots(rows, columns, figsize=(9, 2.5 * rows),
                                 squeeze=False, constrained_layout=True)
        for i, (scope, points) in enumerate(traces.items()):
            panel(axes.flat[i], scope, points, list(SITES).index(scope), archived)
        for ax in list(axes.flat)[len(traces):]: ax.set_visible(False)
        save(fig, out, 'website-demo')
    write_csv(out / 'trace-summary.csv', summarize(traces))
    write_csv(out / 'plot-points.csv', [p for points in traces.values() for p in points])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope', choices=(*SITES, 'all'), default='all')
    parser.add_argument('--results', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    scopes = list(SITES) if args.scope == 'all' else [args.scope]
    explicit = args.results.resolve() if args.results else None
    archived = explicit is not None and (explicit / 'google.com/trace.csv').is_file()
    if archived: verify_archive(ROOT)
    inputs, traces, paths = {}, {}, {}
    for scope in scopes:
        data = select_results(ROOT, explicit, devices=['asic-cxl-1'], scope=scope)
        path = data / SITES[scope] / 'trace.csv' if archived else data / scope / 'trace.csv'
        if not archived and not (data / 'completed.json').is_file():
            raise ValueError('Select a completed live measurement')
        inputs[scope], paths[scope] = data, path
        traces[scope] = load_trace(path, scope, archived)
    out = plot_output(ROOT, args.output, inputs)
    record = json.loads((out / 'plot-inputs.json').read_text())
    record.update(live_measurement=not archived, display_offset_ns=340 if archived else 0,
                  input_sha256={scope: hashlib.sha256(path.read_bytes()).hexdigest()
                                for scope, path in paths.items()})
    (out / 'plot-inputs.json').write_text(json.dumps(record, indent=2) + '\n')
    draw(traces, out, archived)


if __name__ == '__main__': main()
