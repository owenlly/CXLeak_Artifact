"""Plot freshly simulated linear/XOR mapping comparisons."""
import argparse
import csv
import json
from pathlib import Path
import sys

from model import ROOT, SCOPES, load_scope
sys.path.insert(0, str(ROOT.parents[1]))
from reviewer_common import plot_output, select_results


def draw(inputs, destination):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    destination = Path(destination)
    summary, measurements = [], []
    fig, axes = plt.subplots(1, len(inputs), figsize=(4.5 * len(inputs), 3.3), squeeze=False,
                             constrained_layout=True)
    for ax, (scope, directory) in zip(axes[0], inputs.items()):
        linear, xor = load_scope(directory, scope)
        measurements.extend((linear, xor))
        ratios = [xor['latency_cycles'] / linear['latency_cycles'], xor['bandwidth_gbs'] / linear['bandwidth_gbs']]
        summary.append({'scope': scope, 'latency_reduction_percent': (1 - ratios[0]) * 100,
                        'bandwidth_increase_percent': (ratios[1] - 1) * 100})
        x = np.arange(2)
        ax.bar(x - .18, [1, 1], width=.36, label='Linear', color='#456990')
        bars = ax.bar(x + .18, ratios, width=.36, label='XOR', color='#D95F66')
        ax.bar_label(bars, labels=[f'{r:.3f}' for r in ratios], padding=3, fontsize=9)
        ax.axhline(1, color='gray', linestyle='--', linewidth=.7)
        ax.set(xticks=x, xticklabels=['Read latency', 'Bandwidth'], ylabel='Normalized to linear',
               title={'mixed': 'Mixed stream/random', 'page-migration': '4 KiB page migration (batch 8)'}[scope],
               ylim=(0, max(1, *ratios) * 1.22))
        ax.legend(loc='upper left', fontsize=9)
        ax.grid(axis='y', alpha=.2)
        ax.set_axisbelow(True)
        print(f"{scope}: latency reduction {summary[-1]['latency_reduction_percent']:.3f}%; "
              f"bandwidth increase {summary[-1]['bandwidth_increase_percent']:.3f}%", flush=True)
    for name, rows in [('measurements', measurements), ('summary', summary)]:
        with (destination / f'{name}.csv').open('w', newline='') as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader(); writer.writerows(rows)
    (destination / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    for suffix in ('pdf', 'png'):
        fig.savefig(destination / f'ramulator-mapping.{suffix}', dpi=180)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope', choices=(*SCOPES, 'all'), default='all')
    parser.add_argument('--results', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    scopes = SCOPES if args.scope == 'all' else (args.scope,)
    inputs = {scope: select_results(ROOT, args.results, scope=scope) for scope in scopes}
    for scope, source in inputs.items():
        load_scope(source, scope)
    out = plot_output(ROOT, args.output, inputs)
    draw(inputs, out)


if __name__ == '__main__':
    main()
