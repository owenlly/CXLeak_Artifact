"""Summarize live ASIC-CXL measurements and archived Table IV results."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from model import SCOPES, ARCHIVED_SCOPES, ARCHIVED_DEVICES, archived_attempts, archived_trials, summarize, write_csv
from machine import DEVICES
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from reviewer_common import plot_output, select_results


def is_archive(data):
    roots = [data, *(data / device for device in (*DEVICES, *ARCHIVED_DEVICES, 'pool-cxl'))]
    return any((root / scope / 'results.log').is_file()
               for root in roots for scope in ARCHIVED_SCOPES)


def archive_device_root(data, scope, device):
    selected = 'pool-cxl' if scope == 'cross-machine' else device
    if data.name in (*DEVICES, *ARCHIVED_DEVICES, 'pool-cxl'):
        if data.name != selected:
            raise ValueError('Archived results do not match the selected device')
        return data
    return data / selected


def rows_from(data, scopes, device='asic-cxl-1'):
    if is_archive(data):
        rows = []
        for scope in scopes:
            source = archive_device_root(data, scope, device)
            rows.append(summarize(scope, archived_trials(source, scope),
                                  archived_attempts(source, scope), device))
        return rows
    info = json.loads((data / 'environment.json').read_text())
    if device not in info['devices']:
        raise ValueError('Saved run does not match the selected device')
    rows = []
    for scope in scopes:
        record = json.loads((data / scope / 'summary.json').read_text())
        trials = json.loads((data / scope / 'trials.json').read_text())
        row = summarize(scope, trials, record['attempts'], device)
        if row != record:
            raise ValueError('Saved summary differs from the trial measurements')
        rows.append(row)
    return rows


def draw(rows, out):
    devices = {row['device'] for row in rows}
    name = ('table4-pool-cxl' if devices == {'Pool-CXL'} else
            'table4-asic-cxl-2' if devices == {'ASIC-CXL-2'} else
            'table4-fpga-cxl' if devices == {'FPGA-CXL'} else
            'table4-asic-cxl-1' if devices == {'ASIC-CXL-1'} else 'table4-covert-channel')
    write_csv(out / f'{name}.csv', rows)
    plt.rcParams.update({'pdf.fonttype': 42, 'font.size': 10})
    fig, ax = plt.subplots(figsize=(8.2, 1.1 + .35 * len(rows)))
    ax.axis('off')
    table = ax.table(cellText=[[r['device'], r['scope'], f"{r['bandwidth_kbps']:.3f}",
                              f"{r['error_rate_pct']:.3f}",
                              str(r['successful_trials'])] for r in rows],
                    colLabels=['Device', 'Scenario', 'Bandwidth (kbps)', 'Error rate (%)', 'Trials'],
                    cellLoc='center', loc='center')
    table.auto_set_font_size(False)
    table.set_fontsize(9)
    table.scale(1, 1.7)
    for (r, c), cell in table.get_celld().items():
        cell.set_edgecolor('#8795a5')
        if r == 0: cell.set_facecolor('#dae4ef')
    for suffix in ('pdf', 'png'):
        fig.savefig(out / f'{name}.{suffix}', dpi=180, bbox_inches='tight')
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', choices=(*DEVICES, *ARCHIVED_DEVICES), default='asic-cxl-1')
    parser.add_argument('--scope', choices=(*ARCHIVED_SCOPES, 'all'), default='all')
    parser.add_argument('--results', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    archive = args.results is not None and is_archive(args.results)
    include_pool = (archive and args.device == 'asic-cxl-1'
                    and (args.results / 'pool-cxl/cross-machine/results.log').is_file())
    scopes = list(ARCHIVED_SCOPES if include_pool else SCOPES) if args.scope == 'all' else [args.scope]
    if 'cross-machine' in scopes and args.device != 'asic-cxl-1':
        parser.error('The cross-machine scope is the Pool-CXL archived case')
    if 'cross-machine' in scopes and not archive:
        parser.error('The Pool-CXL case uses archived data: add --results reference_data')
    if args.device in ARCHIVED_DEVICES and not archive:
        parser.error('FPGA-CXL uses archived data: add --results reference_data')
    inputs, rows = {}, []
    if args.results is None and args.scope == 'all':
        for scope in scopes:
            data = select_results(ROOT, devices=[args.device], scope=scope)
            inputs[scope] = data
            rows.extend(rows_from(data, [scope], args.device))
    else:
        data = select_results(ROOT, args.results, devices=[args.device], scope=args.scope)
        if archive:
            for scope in scopes:
                source = archive_device_root(data, scope, args.device)
                inputs[f'{source.name}/{scope}'] = source / scope
        else:
            inputs['table4'] = data
        rows = rows_from(data, scopes, args.device)
    # The cross-machine case is Pool-CXL data; name its directory after that device,
    # not after the --device default.
    named = (argparse.Namespace(**{**vars(args), 'device': 'pool-cxl'})
             if args.scope == 'cross-machine' else args)
    out = plot_output(ROOT, named, inputs)
    record = json.loads((out / 'plot-inputs.json').read_text())
    record['live_measurement'] = not archive
    record['input_sha256'] = {}
    for name, data in inputs.items():
        for path in [*data.glob('*.log'), *data.glob('*/trials.json'), *data.glob('*/summary.json')]:
            record['input_sha256'][f'{name}/{path.relative_to(data)}'] = hashlib.sha256(path.read_bytes()).hexdigest()
    (out / 'plot-inputs.json').write_text(json.dumps(record, indent=2) + '\n')
    if 'cross-machine' in scopes:
        source = archive_device_root(args.results, 'cross-machine', args.device)
        write_csv(out / 'cross-machine-trials.csv', archived_trials(source, 'cross-machine'))
    draw(rows, out)


if __name__ == '__main__':
    main()
