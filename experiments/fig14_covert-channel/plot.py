"""Regenerate Figure 14 from archived measurements on ASIC-CXL-1."""
import argparse
import json
import math
from pathlib import Path
from statistics import mean
import sys

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from archive_common import archive_output, positive, read_csv, verify_archive, verify_points, write_csv

INPUTS = ('single_bit_trace.csv', 'sender_buffer_trials.csv', 'sender_buffer_summary.csv')
BUFFER_SIZES = (2, 4, 8, 16)
BLUE, RED = '#456990', '#D95F66'
AXIS_BLUE, AXIS_RED = '#244B73', '#C84E55'


def load_points(data):
    trace = []
    for index, row in enumerate(read_csv(data / INPUTS[0])):
        sample, time_ms = int(row['sample']), float(row['time_ms'])
        if sample != index or not math.isfinite(time_ms) or time_ms < 0:
            raise ValueError('Invalid trace sample index or timestamp')
        if trace and time_ms <= trace[-1]['time_ms']:
            raise ValueError('Trace timestamps must increase')
        trace.append({'sample': sample, 'time_ms': time_ms,
                      'latency_cycles': positive(row['latency_cycles'])})
    verify_points(trace, read_csv(ROOT / 'reference_data' / INPUTS[0]))

    groups = {size: [] for size in BUFFER_SIZES}
    for row in read_csv(data / INPUTS[1]):
        size, rep = int(row['sender_buffer_kb']), int(row['rep'])
        if size not in groups or size != 2 * rep:
            raise ValueError('Unexpected sender buffer configuration')
        bandwidth = positive(row['bandwidth_kbps'])
        error = float(row['error_rate_pct'])
        if not math.isfinite(error) or not 0 <= error <= 100:
            raise ValueError('Error rate must be finite and between 0 and 100 percent')
        groups[size].append((bandwidth, error))

    summary = []
    for size, trials in groups.items():
        if len(trials) != 10:
            raise ValueError(f'Expected 10 trials for the {size} KB sender buffer')
        row = {'sender_buffer_kb': size}
        for index, metric in enumerate(('bandwidth_kbps', 'error_rate_pct')):
            values = [trial[index] for trial in trials]
            for name, calculate in (('mean', mean), ('min', min), ('max', max)):
                row[f'{metric}_{name}'] = calculate(values)
        row['trials'] = len(trials)
        summary.append(row)
    verify_points(summary, read_csv(data / INPUTS[2]))
    verify_points(summary, read_csv(ROOT / 'reference_data' / INPUTS[2]))
    return trace, summary


def draw_trace(ax, trace):
    ax.plot([row['sample'] for row in trace],
            [row['latency_cycles'] for row in trace],
            color=BLUE, marker='o', markersize=3, markevery=2, linewidth=1.25)
    # Keep the bit annotations and axis limits from the paper's plotting script.
    for bit, positions, height in (
        ('0', (1, 9.5, 13.5, 28, 37), 300),
        ('1', (5, 19, 23, 32, 41, 46), 870),
    ):
        for x in positions:
            ax.text(x, height, bit, color=AXIS_RED, fontsize=10,
                    ha='center', va='center')
    ax.set(xlabel='Signal Sample Index', ylabel='Latency (cycles)',
           xlim=(0, 50), xticks=(0, 10, 20, 30, 40, 50),
           ylim=(120, 1050), yticks=(200, 600, 1000))
    ax.grid(axis='y', color='#D0D7E2', linewidth=.55, alpha=.9)


def draw_performance(ax, summary):
    error_ax = ax.twinx()
    x = [row['sender_buffer_kb'] for row in summary]
    bandwidth = [row['bandwidth_kbps_mean'] for row in summary]
    error = np.array([row['error_rate_pct_mean'] for row in summary])
    low = error - np.array([row['error_rate_pct_min'] for row in summary])
    high = np.array([row['error_rate_pct_max'] for row in summary]) - error
    line, = ax.plot(x, bandwidth, color=BLUE, marker='o', markersize=4,
                    linewidth=1.25, label='BW')
    bars = error_ax.errorbar(x, error, yerr=[low, high], color=RED, marker='x',
                            markersize=4, linewidth=1.25, elinewidth=.8,
                            capsize=3, label='Error Rate')
    ax.set(xlabel='Sender Buffer Size (KB)', ylabel='BW (kbps)',
           xlim=(1.5, 16.5), xticks=BUFFER_SIZES, ylim=(0, 8), yticks=(0, 2, 4, 6, 8))
    error_ax.set(ylabel='Error Rate (%)', ylim=(0, 16), yticks=(0, 4, 8, 12, 16))
    ax.yaxis.label.set_color(AXIS_BLUE)
    ax.tick_params(axis='y', labelcolor=AXIS_BLUE)
    error_ax.yaxis.label.set_color(AXIS_RED)
    error_ax.tick_params(axis='y', labelcolor=AXIS_RED)
    ax.grid(axis='y', color='#D0D7E2', linewidth=.55, alpha=.9)
    ax.legend([line, bars.lines[0]], ['BW', 'Error Rate'],
              loc='upper right', fontsize=9, fancybox=False, framealpha=.9)
    return error_ax


def save_figure(fig, out, name):
    fig.tight_layout(pad=1.1)
    for suffix in ('pdf', 'png'):
        fig.savefig(out / f'{name}.{suffix}', dpi=180, bbox_inches='tight')
    plt.close(fig)


def draw(trace, summary, out):
    plt.rcParams.update({'pdf.fonttype': 42, 'ps.fonttype': 42, 'font.size': 10})
    fig, axes = plt.subplots(1, 2, figsize=(9.5, 3.1))
    draw_trace(axes[0], trace)
    draw_performance(axes[1], summary)
    axes[0].set_title('(a) Example trace', fontsize=11)
    axes[1].set_title('(b) BW/error rate', fontsize=11)
    save_figure(fig, out, 'fig14-covert-channel')

    for name, points, render in (
        ('fig14a-signal-trace', trace, draw_trace),
        ('fig14b-bandwidth-error', summary, draw_performance),
    ):
        fig, ax = plt.subplots(figsize=(4.6, 3.1))
        render(ax, points)
        save_figure(fig, out, name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, default=ROOT / 'reference_data')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    data = args.results.resolve()
    verify_archive(ROOT)
    trace, summary = load_points(data)
    print(f'Using archived ASIC-CXL-1 results: {data}')
    out = archive_output(ROOT, args.output, data, INPUTS, 'historical_covert_channel_results')
    write_csv(out / 'fig14a-points.csv', trace)
    write_csv(out / 'fig14b-points.csv', summary)
    draw(trace, summary, out)
    (out / 'summary.json').write_text(json.dumps({
        'device': 'ASIC-CXL-1', 'trace_samples': len(trace),
        'buffer_sizes_kb': list(BUFFER_SIZES),
        'trials_per_configuration': 10,
        'total_trials': sum(row['trials'] for row in summary),
        'matches_archived_trace': True, 'matches_archived_summary': True,
        'bandwidth_unit': 'kbps', 'error_rate_unit': 'percent',
        'aggregation': 'Arithmetic mean over 10 trials per sender buffer size',
        'error_bars': 'Minimum and maximum error rate over the same 10 trials',
        'live_measurement': False,
    }, indent=2) + '\n')


if __name__ == '__main__':
    main()
