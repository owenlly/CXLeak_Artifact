"""Redraw Table V metrics and website confusion matrices from saved predictions."""
import argparse
from pathlib import Path
import sys

import numpy as np

from model import DEVICES, ROOT, SCOPES, class_names, data_directory, read_predictions, reference_predictions, sha256, verify_files, write_csv, write_json
sys.path.insert(0, str(ROOT.parent))
from reviewer_common import plot_output, select_results


def draw_table(row, out, name='table5-asic-cxl-1'):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    write_csv(out / f'{name}.csv', [row])
    plt.rcParams.update({'pdf.fonttype': 42, 'font.size': 10})
    fig, ax = plt.subplots(figsize=(6.6, 1.15))
    ax.axis('off')
    table = ax.table(cellText=[[row['device'], row['model'],
                               f"{row['top1_accuracy_pct']:.2f}%",
                               f"{row['top3_accuracy_pct']:.2f}%",
                               f"{row['f1_weighted_pct']:.2f}%"]],
                     colLabels=['Device', 'Model', 'Top-1 Acc', 'Top-3 Acc', 'F1 Score'],
                     cellLoc='center', loc='center')
    table.auto_set_font_size(False)
    table.set_fontsize(10)
    table.scale(1, 1.6)
    for (r, _), cell in table.get_celld().items():
        cell.set_edgecolor('#8795a5')
        if r == 0:
            cell.set_facecolor('#dae4ef')
    for suffix in ('pdf', 'png'):
        fig.savefig(out / f'{name}.{suffix}', dpi=180, bbox_inches='tight')
    plt.close(fig)


def draw_results(data, out, scope='cnn-bigru', device='asic-cxl-1'):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    row, matrix = read_predictions(data, scope, device)
    sites = class_names(device)
    draw_table(row, out, name=f'table5-{device}' + ('' if scope == 'cnn-bigru' else '-xgboost'))
    write_csv(out / 'confusion-counts.csv', [
        dict(true_site=site, **dict(zip(sites, map(int, counts))))
        for site, counts in zip(sites, matrix)])
    fig, ax = plt.subplots(figsize=(12, 11), layout='constrained')
    normalized = matrix / matrix.sum(axis=1, keepdims=True) * 100
    im = ax.imshow(normalized, cmap='viridis', vmin=0, vmax=100, interpolation='nearest')
    ax.set(xlabel='Predicted website', ylabel='True website')
    ax.set_xticks(np.arange(len(sites)), labels=sites, rotation=90, fontsize=8)
    ax.set_yticks(np.arange(len(sites)), labels=sites, fontsize=8)
    ax.tick_params(axis='both', length=2)
    fig.colorbar(im, ax=ax, label='Test traces (%)', shrink=0.8, pad=0.02)
    for suffix in ('pdf', 'png'):
        fig.savefig(out / f'confusion-matrix.{suffix}', dpi=180, bbox_inches='tight')
    plt.close(fig)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', choices=DEVICES, default='asic-cxl-1')
    parser.add_argument('--scope', choices=SCOPES, default='cnn-bigru')
    parser.add_argument('--results', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    data = select_results(ROOT, args.results, devices=[args.device], scope=args.scope)
    if data == (ROOT / 'reference_data').resolve():
        data = reference_predictions(args.scope, args.device)
        verify_files([str((data / name).relative_to(ROOT))
                      for name in ('probabilities.npy', 'labels.npy', 'indices.npy', 'evaluation.json')]
                     + [str((data_directory(args.device) / 'classes.json').relative_to(ROOT))])
    out = plot_output(ROOT, args.output, {args.scope: data})
    row = draw_results(data, out, args.scope, args.device)
    write_json(out / 'summary.json', row)
    import json
    record = json.loads((out / 'plot-inputs.json').read_text())
    record.update(kind='saved-classifier-predictions', input_sha256={
        name: sha256(data / name) for name in ('probabilities.npy', 'labels.npy', 'indices.npy')})
    record['class_names_sha256'] = sha256(data_directory(args.device) / 'classes.json')
    record['device'] = args.device
    write_json(out / 'plot-inputs.json', record)


if __name__ == '__main__':
    main()
