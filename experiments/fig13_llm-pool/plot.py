"""Regenerate Figure 13 from archived LLM measurements on Pool-CXL."""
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

MODELS = [
    ('llama3-8b', 'Llama3-8B'),
    ('gemma3-12b', 'Gemma3-12B'),
    ('mistral-nemo-12b', 'Mistral-NeMo-12B'),
    ('qwen3-14b', 'Qwen3-14B'),
]
SCENARIOS = [
    ('CXL', 0, 'No cont.', '#9DB7D6'),
    ('CXL', 1, 'Intra-machine', '#D95F66'),
    ('Pool', 1, 'Cross-machine', '#2FAE9B'),
]


def filename(model, device, contention):
    scenario = 'no-contention' if not contention else 'cross-machine' if device == 'Pool' else 'intra-machine'
    return f'{model}/{scenario}.csv'


def load_points(data):
    measurements = {}
    combined = []
    for model, _ in MODELS:
        for device, contention, _, _ in SCENARIOS:
            source = filename(model, device, contention)
            stages = {}
            for row in read_csv(data / source):
                generated = int(row['n_gen'])
                if generated < 0 or int(row['n_prompt']) < 0 or int(row['n_threads']) <= 0:
                    raise ValueError(f'Invalid benchmark configuration: {source}')
                if row['backends'] != 'CPU':
                    raise ValueError(f'Expected CPU inference: {source}')
                stage = 'tg' if generated > 0 else 'pp'
                if stage in stages:
                    raise ValueError(f'Duplicate {stage} result: {source}')
                positive(row['avg_ns'])
                stages[stage] = positive(row['avg_ts'])
            if set(stages) != {'pp', 'tg'}:
                raise ValueError(f'Expected prompt and decode results: {source}')
            measurements[(model, device, contention)] = stages['tg']
            for stage in ('pp', 'tg'):
                combined.append({
                    'model': model, 'stage': stage, 'device': device,
                    'contention': contention, 'throughput_tok_s': stages[stage],
                })
    verify_points(combined, read_csv(ROOT / 'reference_data/llm_inference_combined.csv'))

    points = []
    for model, label in MODELS:
        baseline = measurements[(model, 'CXL', 0)]
        for device, contention, scenario, _ in SCENARIOS:
            throughput = measurements[(model, device, contention)]
            points.append({
                'model': model, 'model_label': label, 'device': device,
                'contention': contention, 'scenario': scenario,
                'baseline_tok_s': baseline, 'throughput_tok_s': throughput,
                'throughput_slowdown': baseline / throughput,
            })
    verify_points(points, read_csv(ROOT / 'reference_data/llm_decode_slowdown_points.csv'))
    return points


def draw(points, out):
    plt.rcParams.update({'pdf.fonttype': 42, 'ps.fonttype': 42, 'font.size': 10})
    fig, ax = plt.subplots(figsize=(7.6, 3.5))
    x = np.arange(len(MODELS))
    width = .22
    for index, (device, contention, label, color) in enumerate(SCENARIOS):
        values = [row['throughput_slowdown'] for row in points
                  if row['device'] == device and row['contention'] == contention]
        ax.bar(x + (index - 1) * width, values, width, label=label,
               color=color, edgecolor='#303030', linewidth=.4)
    ax.set(ylabel='Throughput slowdown', ylim=(0, 2.5),
           yticks=np.arange(0, 2.6, .5), xticks=x,
           xticklabels=[label for _, label in MODELS])
    ax.tick_params(axis='x', labelsize=9)
    ax.set_axisbelow(True)
    ax.grid(axis='y', alpha=.22)
    handles, labels = ax.get_legend_handles_labels()
    fig.legend(handles, labels, loc='upper center', ncol=3, fontsize=9)
    fig.tight_layout(rect=(0, 0, 1, .88))
    for suffix in ('pdf', 'png'):
        fig.savefig(out / f'fig13-llm-pool.{suffix}', dpi=180, bbox_inches='tight')
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, default=ROOT / 'reference_data')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    data = args.results.resolve()
    verify_archive(ROOT)
    points = load_points(data)
    print(f'Using archived Pool-CXL results: {data}; no live inference.')
    files = [filename(model, device, contention) for model, _ in MODELS
             for device, contention, _, _ in SCENARIOS]
    out = archive_output(ROOT, args.output, data, files, 'historical_llm_pool_results')
    write_csv(out / 'fig13-points.csv', points)
    draw(points, out)
    (out / 'summary.json').write_text(json.dumps({
        'device': 'Pool-CXL', 'model_count': len(MODELS),
        'scenario_count': len(SCENARIOS), 'points': len(points),
        'source_csv_count': len(files), 'source_measurements': 2 * len(files),
        'matches_archived_combined': True, 'matches_archived_points': True,
        'throughput_field': 'avg_ts', 'stage': 'decode (n_gen > 0)',
        'normalization': 'Same-model no-contention throughput divided by measured throughput',
        'live_measurement': False,
    }, indent=2) + '\n')


if __name__ == '__main__':
    main()
