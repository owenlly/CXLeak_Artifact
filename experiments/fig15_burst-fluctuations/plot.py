"""Plot live Figure 15(a) measurements and archived Figure 15(b) traces."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

from model import DEVICES, burst_points, burst_metrics, cv_points, live_burst_points

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from archive_common import verify_archive, write_csv
from reviewer_common import plot_output, select_results


def burst_axis(ax, points, raw=False, live=False, paper_panel=False):
    ax.axvspan(0, 100, color='#F0B85A', alpha=.22)
    ax.axvline(0, color='.35', linestyle='--', linewidth=.8)
    ax.axvline(100, color='.35', linestyle=':', linewidth=.8)
    key = 'avg_latency_ns' if raw else 'plot_latency_ns'
    for device, (label, _, _, color, _) in DEVICES.items():
        series = [r for r in points if r['device'] == device]
        ax.plot([r['rel_ms'] for r in series], [r[key] for r in series], color=color,
                linewidth=1.45 if paper_panel else 1.2, label=label)
    ax.set(xlabel='Time from burst start (ms)', ylabel='Average latency (ns)',
           xlim=(-500, 1000), xticks=[-500, 0, 500, 1000], ylim=(180, 500), yticks=[200, 300, 400, 500])
    ax.grid(axis='y', alpha=.25)
    if paper_panel:
        ax.set_xlabel('Time from Burst Start (ms)', fontsize=7.2, labelpad=1.5)
        ax.set_ylabel('Avg Latency (ns)', fontsize=7.2, labelpad=1.5)
        for spine in ax.spines.values():
            spine.set_linewidth(.45)
        ax.tick_params(axis='both', labelsize=6.2, width=.45, length=2.5, pad=1.2)
        ax.grid(axis='y', color='#D0D7E2', linewidth=.55, alpha=.9)
        ax.grid(False, axis='x')
        ax.set_axisbelow(True)
        ax.get_xticklabels()[0].set_horizontalalignment('left')
        ax.get_xticklabels()[-1].set_horizontalalignment('right')
    if live:
        low, high = min(r[key] for r in points), max(r[key] for r in points)
        margin = max(10., (high - low) * .05)
        if low < 180 or high > 500:
            ax.set_ylim(max(0, min(180, low - margin)), max(500, high + margin))
            ax.yaxis.set_major_locator(plt.MaxNLocator(6))


def cv_axis(ax, points):
    for device, (label, _, _, color, marker) in DEVICES.items():
        series = [r for r in points if r['device'] == device]
        ax.plot([r['threads'] for r in series], [r['avg_cv'] for r in series], color=color,
                marker=marker, markevery=2, markersize=4, linewidth=1.3, label=label)
    ax.set(xlabel='Number of memory-amplifier threads', ylabel='CV', xlim=(0, 12),
           xticks=list(range(0, 13, 2)), ylim=(0, .04), yticks=[0, .01, .02, .03, .04])
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda value, _: f'{value:.2f}'))
    ax.grid(axis='y', alpha=.25)


def save(fig, out, name):
    for suffix in ('pdf', 'png'):
        fig.savefig(out / f'{name}.{suffix}', dpi=300)
    plt.close(fig)


def draw(burst, cv, out, live=False):
    plt.rcParams.update({'pdf.fonttype': 42, 'ps.fonttype': 42, 'font.size': 9})
    if burst is not None and cv is not None:
        fig, axes = plt.subplots(1, 2, figsize=(9, 3.3), constrained_layout=True)
        burst_axis(axes[0], burst, live=live)
        cv_axis(axes[1], cv)
        axes[0].set_title('(a) Burst response' + (' (live)' if live else ''))
        axes[1].set_title('(b) Trace variation' + (' (archived)' if live else ''))
        axes[0].legend(fontsize=7.5, loc='upper right' if live else 'center right')
        axes[1].legend(fontsize=7.5, loc='upper left')
        save(fig, out, 'fig15-burst-fluctuations')
    if burst is not None:
        for name, raw in [('fig15a-burst-response', False), ('fig15a-burst-response-raw', True)]:
            # Match the original paper panel, including its separate legend.
            fig, ax = plt.subplots(figsize=(2.05, 1.10))
            burst_axis(ax, burst, raw, live, paper_panel=True)
            fig.subplots_adjust(left=.24, right=.98, bottom=.31, top=.95)
            save(fig, out, name)
        handles = [Line2D([0], [0], color=color, linewidth=1., label=label)
                   for label, _, _, color, _ in DEVICES.values()]
        fig = plt.figure(figsize=(2.32, .20))
        legend = fig.legend(handles=handles, loc='center', ncol=3, fontsize=4.6,
                            frameon=True, fancybox=False, framealpha=.9, borderpad=.32,
                            labelspacing=.18, handletextpad=.55, handlelength=1.05,
                            columnspacing=1.05)
        legend.get_frame().set_linewidth(.28)
        save(fig, out, 'shared-device-legend')
    if cv is not None:
        fig, ax = plt.subplots(figsize=(6.4, 3.3), constrained_layout=True)
        cv_axis(ax, cv)
        ax.legend(fontsize=8, loc='upper right')
        save(fig, out, 'fig15b-trace-variation')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope', choices=('burst', 'cv', 'all'), default='all')
    parser.add_argument('--results', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    explicit = args.results.resolve() if args.results else None
    archive = explicit if explicit and (explicit / 'burst').is_dir() else ROOT / 'reference_data'
    use_archived_burst = explicit is not None and explicit == archive
    if args.scope in ('cv', 'all') or use_archived_burst:
        verify_archive(ROOT)
    burst = cv = None
    inputs, panels, files, summary = {}, {}, {}, {}
    live = False
    if args.scope in ('burst', 'all'):
        if use_archived_burst:
            data = archive
            print(f'Using archived burst traces: {data}', flush=True)
            burst, changes, bins = burst_points(data)
            paths = [*data.glob('burst/raw/*.csv.gz'), data / 'burst/victim_burst_latency.csv',
                     data / 'burst/plot_filter_log.csv']
        else:
            data = select_results(ROOT, explicit, devices=DEVICES, scope='burst')
            if not (data / 'completed.json').is_file():
                raise ValueError('Figure 15(a) requires a completed measurement')
            burst, changes, bins = live_burst_points(data)
            live = True
            paths = [data / device / 'latency_timeseries.csv' for device in DEVICES]
        inputs['burst'] = data
        panels['a'] = {'live_measurement': live, 'input': str(data)}
        files.update({f'burst/{p.relative_to(data)}': p for p in paths})
        summary.update(burst_points=len(burst), original_burst_bins=bins,
                       spike_replacements=changes, burst_metrics=burst_metrics(burst))
    if args.scope in ('cv', 'all'):
        if args.scope == 'cv' and explicit and explicit != archive:
            parser.error('CV uses archived traces; omit --results or select reference_data')
        print(f'Using archived CV traces: {archive}', flush=True)
        cv, per_run = cv_points(archive)
        inputs['cv'] = archive
        panels['b'] = {'live_measurement': False, 'input': str(archive)}
        paths = [*archive.glob('variation/raw/*/threads_*/run_*.csv.gz'), archive / 'variation/cv_tail_summary.csv']
        files.update({f'cv/{p.relative_to(archive)}': p for p in paths})
        summary.update(cv_points=len(cv), cv_traces=len(per_run),
                       cv_samples=sum(r['samples'] for r in per_run), matches_archived_cv=True,
                       cv_definition='mean of five per-trace population standard deviation / mean values')
    out = plot_output(ROOT, args.output, inputs)
    record = json.loads((out / 'plot-inputs.json').read_text())
    record.update(panels=panels, input_sha256={name: hashlib.sha256(p.read_bytes()).hexdigest()
                                             for name, p in files.items()})
    (out / 'plot-inputs.json').write_text(json.dumps(record, indent=2) + '\n')
    if burst is not None:
        write_csv(out / 'fig15a-points.csv', burst)
        write_csv(out / 'fig15a-metrics.csv', burst_metrics(burst))
    if cv is not None:
        write_csv(out / 'fig15b-points.csv', cv)
        write_csv(out / 'fig15b-per-run.csv', per_run)
    draw(burst, cv, out, live=live)
    summary['panels'] = panels
    (out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')


if __name__ == '__main__':
    main()
