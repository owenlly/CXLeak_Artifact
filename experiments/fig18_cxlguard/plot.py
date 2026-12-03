"""Plot Figure 18 from completed CXLGuard measurements."""
import argparse
import json
from pathlib import Path
import sys
from model import POLICIES, parse_point, events, validate_placement

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from reviewer_common import select_results, plot_output


def draw(inputs, destination):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import csv
    figure, axes = plt.subplots(2, 1, sharex=True, figsize=(6.4, 4.6), constrained_layout=True)
    colors = ['#456990', '#D95F66', '#3AAE90']
    styles = ['-', '--', ':']
    markers = ['o', 's', 'D']
    report, points = {}, []
    for policy, source in inputs.items():
        metadata = json.loads((Path(source) / 'environment.json').read_text())
        if policy not in metadata['scopes'] or metadata['parameters']['duration_bw_s'] != 70:
            raise ValueError('Wrong policy or measurement duration')
        directory = Path(source) / policy
        counts = list(range(POLICIES[policy]['first'], 33))
        point_records = json.loads((directory / 'points.json').read_text())
        if [r['threads'] for r in point_records] != counts or any(r['latency_returncode'] or r['bandwidth_returncode'] for r in point_records):
            raise ValueError('Incomplete policy sweep')
        for n in counts:
            validate_placement(directory, n)
        rows = [parse_point(directory, n) for n in counts]
        selected = [r for r in rows if r['bw_threads'] >= 1]
        index = list(POLICIES).index(policy)
        common = dict(color=colors[index], linestyle=styles[index], marker=markers[index], markevery=4,
                      markersize=4, linewidth=1.5, label=POLICIES[policy]['label'])
        axes[0].plot([r['bw_threads'] for r in selected], [r['bandwidth_MBps'] / 1000 for r in selected], **common)
        axes[1].plot([r['bw_threads'] for r in selected], [r['latency_post_mitigation_ns'] for r in selected], **common)
        activity = events(directory)
        if any(e.get('success') is False for e in activity if e['event'] in ('mba','cpu-cap')):
            raise ValueError('Failed controller action recorded')
        action_counts = {kind: sum(e['event'] == kind for e in activity) for kind in ('mba', 'cpu-cap', 'migration')}
        report[policy] = {'source': str(source), 'points': len(rows), 'actions': action_counts,
                          'latency_32_ns': rows[-1]['latency_post_mitigation_ns'], 'bandwidth_32_MBps': rows[-1]['bandwidth_MBps']}
        for row in rows:
            points.append({'policy': policy, **row})
    axes[0].set_ylabel('Bandwidth (GB/s)')
    axes[1].set_ylabel('Latency (ns)')
    axes[1].set_xlabel('Number of bandwidth threads')
    axes[1].set(xlim=(0, 33), xticks=[0, 8, 16, 24, 32])
    for ax in axes:
        ax.set_ylim(bottom=0)
        ax.grid(axis='y', alpha=.25)
    axes[0].legend(fontsize=8)
    for suffix in ('pdf', 'png'):
        figure.savefig(Path(destination) / f'fig18-cxlguard.{suffix}', dpi=180)
    plt.close(figure)
    with (Path(destination) / 'fig18-points.csv').open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(points[0]))
        writer.writeheader(); writer.writerows(points)
    (Path(destination) / 'summary.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope', choices=(*POLICIES, 'all'), default='all')
    parser.add_argument('--results', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    policies = tuple(POLICIES) if args.scope == 'all' else (args.scope,)
    inputs = {policy: select_results(ROOT, args.results, scope=policy) for policy in policies}
    draw(inputs, plot_output(ROOT, args.output, inputs))


if __name__ == '__main__':
    main()
