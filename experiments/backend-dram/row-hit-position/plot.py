"""Validate and plot the row-hit-position test from fresh measurements."""
import argparse
import csv
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]))
from reviewer_common import select_results, plot_output, case_directory
DEVICES = {'asic-cxl-1': (18, 8, 18), 'asic-cxl-2': (22, 10, 16)}
HUGE = 2**21


def read_csv(path):
    with Path(path).open(newline='') as handle:
        return list(csv.DictReader(handle))


def validate_addresses(addresses, row_bit, column_bit, row_width, frames, region):
    if len(addresses) != 21 or len(set(addresses)) != 21:
        raise ValueError('Expected 20 distinct conflict addresses and one distinct row hit')
    base = addresses[0]
    mask = (2**row_width - 1) << row_bit
    for index, address in enumerate(addresses):
        if address % 64 or not region[0] <= address < region[1] or address // HUGE * HUGE not in frames:
            raise ValueError('Address is outside the owned allocation or CXL region')
        if index < 20:
            if address != base + (index << row_bit) or (address ^ base) & ~mask:
                raise ValueError('Conflict sequence changes non-row bits or has an incorrect row stride')
        elif address != base ^ (1 << column_bit):
            raise ValueError('Hit address does not change exactly the selected column bit')


def analyze_device(source, device, destination):
    source, destination = Path(source), Path(destination)
    info = json.loads((source / 'environment.json').read_text())
    if device not in info['devices']:
        raise ValueError('Requested device is absent from this run')
    config = info['configurations'][device]
    parameters = info['parameters']
    pairs, repeats = parameters['pairs'], parameters['repeats']
    if (pairs != 100 or repeats != 2000 or parameters['sequence_length'] != 20
            or parameters['positions'] != list(range(1, 20))):
        raise ValueError('Wrong sequence length or position sweep')
    row, column, width = DEVICES[device]
    if (config['row_bit'], config['column_bit']) != (row, column):
        raise ValueError('Wrong device address mapping')
    directory = case_directory(source, device)
    frames = set()
    for record in read_csv(directory / 'allocation.csv'):
        pa, size = int(record['physical_base'], 0), int(record['bytes'])
        if (size != HUGE or pa % HUGE or pa in frames or
                not config['region_start'] <= pa < pa + size <= config['region_end']):
            raise ValueError('Invalid owned physical allocation')
        frames.add(pa)
    if not frames:
        raise ValueError('Empty owned allocation')
    expected = {(position, sample) for position in range(1, 20) for sample in range(pairs)}
    groups = {key: {} for key in expected}
    for record in read_csv(directory / 'addresses.csv'):
        key = (int(record['rh_addr_location']), int(record['sample']))
        index = int(record['address_index'])
        if key not in expected or index not in range(21) or index in groups[key]:
            raise ValueError('Unexpected or duplicate address record')
        groups[key][index] = int(record['physical_address'], 0)
    for group in groups.values():
        if set(group) != set(range(21)):
            raise ValueError('Incomplete address record')
        validate_addresses([group[i] for i in range(21)], row, column, width, frames,
                           (config['region_start'], config['region_end']))
    for position in range(1, 20):
        if len({groups[position, sample][0] for sample in range(pairs)}) != pairs:
            raise ValueError('Repeated base address within one position')
    checks = set()
    for record in read_csv(directory / 'placement-checks.csv'):
        key = (int(record['rh_addr_location']), int(record['sample']), record['when'])
        if (key in checks or record['pfn_stable'] != '1' or record['node_verified'] != '1'
                or int(record['addresses_checked']) != 21):
            raise ValueError('Failed or duplicate physical/NUMA verification')
        checks.add(key)
    if checks != {(*key, when) for key in expected for when in ('before', 'after')}:
        raise ValueError('Missing before/after physical placement checks')
    samples = {}
    for record in read_csv(directory / 'samples.csv'):
        key = (int(record['rh_addr_location']), int(record['sample']))
        if key not in expected or key in samples or int(record['repeats']) != repeats:
            raise ValueError('Incorrect or duplicate measurement')
        for prefix in ('mixed', 'conflict'):
            cycles = int(record[prefix + '_sum_cycles'])
            measured = float(record[prefix + '_cycles_per_access'])
            legacy = int(record[prefix + '_legacy_cycles'])
            if (cycles <= 0 or not math.isfinite(measured)
                    or abs(measured - cycles / repeats / 20) > 1e-8
                    or legacy != cycles // repeats // 20):
                raise ValueError('Incorrect latency calculation')
        samples[key] = record
    if set(samples) != expected:
        raise ValueError('Incomplete sample grid')
    summary = read_csv(directory / 'results.csv')
    if [int(r['rh_addr_location']) for r in summary] != list(range(1, 20)):
        raise ValueError('Incomplete position sweep')
    for result in summary:
        position = int(result['rh_addr_location'])
        for prefix, field in (('mixed', 'row_hit_seq_lat'), ('conflict', 'row_miss_seq_lat')):
            records = [samples[position, sample] for sample in range(pairs)]
            legacy = sum(int(r[prefix + '_legacy_cycles']) for r in records) // pairs
            exact = sum(int(r[prefix + '_sum_cycles']) for r in records) / repeats / 20 / pairs
            recorded = float(result[prefix + '_exact_cycles'])
            if int(result[field]) != legacy or not math.isfinite(recorded) or abs(recorded - exact) > 1e-8:
                raise ValueError('Summary does not match the raw samples')
            result[field] = legacy
            result[prefix + '_exact_cycles'] = exact
        result['rh_addr_location'] = position
    report = {'device': device, 'source': str(source.resolve()), 'parameters': parameters,
              'positions': summary, 'samples': len(samples), 'placement_checks': len(checks),
              'owned_2m_blocks': len(frames),
              'mean_mixed_cycles': sum(r['mixed_exact_cycles'] for r in summary) / 19,
              'mean_conflict_cycles': sum(r['conflict_exact_cycles'] for r in summary) / 19,
              'positions_with_lower_mixed_latency': sum(r['mixed_exact_cycles'] < r['conflict_exact_cycles'] for r in summary)}
    (destination / f'{device}-summary.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def draw(report, destination):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    records = report['positions']
    x = [r['rh_addr_location'] for r in records]
    fig, ax = plt.subplots(figsize=(5.3, 3.0), constrained_layout=True)
    for field, label, color, marker in (
        ('row_hit_seq_lat', 'Mixed sequence (one row hit)', '#3B6DAA', 'o'),
        ('row_miss_seq_lat', 'Conflict-only sequence', '#B2182B', 'x')):
        ax.plot(x, [r[field] for r in records], label=label, color=color, marker=marker,
                linewidth=1.8, markersize=4, markevery=2)
    ax.set(xlabel='Position of the row-hit address h', ylabel='TSC cycles / access',
           title=report['device'], xticks=[1, 5, 9, 13, 17, 19], xlim=(0, 20))
    ax.legend(fontsize=8)
    ax.grid(axis='y', alpha=.25)
    for suffix in ('pdf', 'png'):
        fig.savefig(Path(destination) / f"{report['device']}-row-hit-position.{suffix}", dpi=180)
    plt.close(fig)
    print(f"{report['device']}: mixed {report['mean_mixed_cycles']:.2f}, conflict-only "
          f"{report['mean_conflict_cycles']:.2f} TSC cycles/access; "
          f"mixed lower at {report['positions_with_lower_mixed_latency']}/19 positions", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', choices=(*DEVICES, 'all'), default='all')
    parser.add_argument('--results', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    devices = tuple(DEVICES) if args.device == 'all' else (args.device,)
    inputs = {device: select_results(ROOT, args.results, devices=[device]) for device in devices}
    destination = plot_output(ROOT, args.output, inputs)
    for device, source in inputs.items():
        draw(analyze_device(source, device, destination), destination)


if __name__ == '__main__':
    main()
