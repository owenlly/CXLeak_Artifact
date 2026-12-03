"""Reconstruct Figure 15 from archived burst and periodic-load traces."""
import csv
import gzip
import math
from pathlib import Path

import numpy as np

DEVICES = {
    'dimm': ('DIMM', 'dimm', 'dimm_stride64', '#456990', 'o'),
    'asic-cxl-1': ('ASIC-CXL-1', 'asic-cxl-1', 'asic-cxl-1_single_ch', '#D95F66', 'x'),
    'asic-cxl-2': ('ASIC-CXL-2', 'asic-cxl-2', 'asic-cxl-2_stride64', '#3AAE90', '^'),
}


def rows(path):
    with Path(path).open(newline='') as stream:
        return list(csv.DictReader(stream))


def close(actual, expected, tolerance=1e-10):
    if not math.isclose(float(actual), float(expected), rel_tol=1e-12, abs_tol=tolerance):
        raise ValueError(f'Archived value mismatch: calculated {actual}, stored {expected}')


def rebin(path):
    buckets = {}
    previous, count = -1., 0
    opener = gzip.open if Path(path).suffix == '.gz' else open
    with opener(path, 'rt', newline='') as stream:
        for row in csv.DictReader(stream):
            start, end = float(row['bin_start_us']), float(row['bin_end_us'])
            latency, samples = float(row['avg_latency_ns']), int(row['samples'])
            if (not all(math.isfinite(v) for v in (start, end, latency))
                    or start <= previous or end <= start or samples < 0 or latency < 0
                    or (samples > 0 and latency <= 0)):
                raise ValueError('Invalid or unordered burst time-series bin')
            previous, count = start, count + 1
            relative = (start - 2_000_000) / 1000
            if -500 <= relative < 1000:
                index = math.floor(relative)
                total, n = buckets.get(index, (0., 0))
                buckets[index] = (total + latency * samples, n + samples)
    if sorted(buckets) != list(range(-500, 1000)) or any(n <= 0 for _, n in buckets.values()):
        raise ValueError('Expected 1500 complete one-millisecond burst bins')
    return [(index + .5, total / n) for index, (total, n) in sorted(buckets.items())], count


def filter_spikes(points):
    """The original paper's one-pass, burst-excluding isolated-spike rule."""
    values = np.array([value for _, value in points])
    filtered = values.copy()
    for i, (x, value) in enumerate(points):
        if -20 <= x <= 130:
            continue
        lo, hi = max(0, i - 6), min(len(values), i + 7)
        neighbors = np.concatenate([values[lo:i], values[i + 1:hi]])
        if len(neighbors) < 5:
            continue
        median = float(np.median(neighbors))
        mad = float(np.median(np.abs(neighbors - median)))
        if value > median + max(18., 7. * 1.4826 * mad):
            filtered[i] = median
    return filtered


def burst_points(data):
    archive = rows(data / 'burst/victim_burst_latency.csv')
    if len(archive) != 4500 or set(row['device'] for row in archive) != {v[1] for v in DEVICES.values()}:
        raise ValueError('Expected three complete archived burst curves')
    points, changes, input_bins = [], [], {}
    for device, (label, source, _, _, _) in DEVICES.items():
        raw, input_bins[device] = rebin(data / 'burst/raw' / f'{device}.csv.gz')
        plotted = filter_spikes(raw)
        saved = [row for row in archive if row['device'] == source]
        if len(saved) != 1500:
            raise ValueError('Incomplete archived burst curve')
        for (t, value), filtered, row in zip(raw, plotted, saved):
            changed = bool(value != filtered)
            if row['label'] != label or row['filtered'] != str(int(changed)):
                raise ValueError('Incorrect burst label or filter flag')
            close(t, row['rel_ms'])
            close(value, row['avg_latency_ns'], 5.1e-7)
            close(filtered, row['plot_latency_ns'], 5.1e-7)
            points.append({'device': device, 'label': label, 'rel_ms': t,
                           'avg_latency_ns': float(f'{value:.6f}'),
                           'plot_latency_ns': float(f'{filtered:.6f}'), 'filtered': int(changed)})
            if changed:
                changes.append({'device': label, 'rel_ms': f'{t:.3f}',
                                'raw_latency_ns': f'{value:.6f}', 'replacement_latency_ns': f'{filtered:.6f}'})
    if changes != rows(data / 'burst/plot_filter_log.csv'):
        raise ValueError('Recalculated spike replacements differ from the paper filter log')
    return points, changes, input_bins


def live_burst_points(data):
    """Apply the same weighted bins and spike rule to fresh measurements."""
    points, changes, input_bins = [], [], {}
    for device, (label, _, _, _, _) in DEVICES.items():
        raw, input_bins[device] = rebin(data / device / 'latency_timeseries.csv')
        plotted = filter_spikes(raw)
        for (t, value), filtered in zip(raw, plotted):
            changed = bool(value != filtered)
            points.append({'device': device, 'label': label, 'rel_ms': t,
                           'avg_latency_ns': float(f'{value:.6f}'),
                           'plot_latency_ns': float(f'{filtered:.6f}'), 'filtered': int(changed)})
            if changed:
                changes.append({'device': label, 'rel_ms': f'{t:.3f}',
                                'raw_latency_ns': f'{value:.6f}', 'replacement_latency_ns': f'{filtered:.6f}'})
    return points, changes, input_bins


def burst_metrics(points):
    metrics = []
    for device in DEVICES:
        series = [r for r in points if r['device'] == device]
        baseline = np.mean([r['plot_latency_ns'] for r in series if -500 <= r['rel_ms'] < 0])
        pulse = np.mean([r['plot_latency_ns'] for r in series if 0 <= r['rel_ms'] < 100])
        after = np.mean([r['plot_latency_ns'] for r in series if 150 <= r['rel_ms'] < 400])
        metrics.append({'device': device, 'baseline_latency_ns': float(baseline),
                        'pulse_mean_latency_ns': float(pulse),
                        'pulse_mean_delta_ns': float(pulse - baseline),
                        'post_150_400ms_latency_ns': float(after)})
    return metrics


def cv_points(data):
    archived = rows(data / 'variation/cv_tail_summary.csv')
    saved = {(row['device'], int(row['threads'])): row for row in archived}
    expected = {(config[2], n) for config in DEVICES.values() for n in range(13)}
    if len(archived) != len(saved) or set(saved) != expected:
        raise ValueError('Expected 39 unique device/thread CV configurations')
    points, per_run = [], []
    for device, (_, _, source, _, _) in DEVICES.items():
        for threads in range(13):
            runs = []
            for index in range(5):
                path = data / 'variation/raw' / device / f'threads_{threads}' / f'run_{index}.csv.gz'
                with gzip.open(path, 'rt') as stream:
                    if stream.readline().strip() != 'time_ns,latency_ns':
                        raise ValueError('Incorrect CV trace columns')
                    trace = np.loadtxt(stream, delimiter=',', ndmin=2)
                if (trace.shape[0] < 2 or trace.shape[1] != 2 or not np.isfinite(trace).all()
                        or np.any(trace[:, 1] <= 0) or trace[0, 0] < 0
                        or np.any(np.diff(trace[:, 0]) <= 0) or trace[-1, 0] < 19e9):
                    raise ValueError('Invalid or incomplete CV trace')
                values = trace[:, 1]
                median, p95 = np.percentile(values, [50, 95])
                record = {'device': device, 'threads': threads, 'run': index,
                          'samples': len(values), 'cv': float(np.std(values, ddof=0) / np.mean(values)),
                          'tail_ratio_p95_p50': float(p95 / median),
                          'median_latency_ns': float(median), 'p95_latency_ns': float(p95),
                          'last_timestamp_ns': int(trace[-1, 0])}
                runs.append(record)
                per_run.append(record)
            point = {'device': device, 'threads': threads, 'runs': len(runs),
                     'samples': sum(r['samples'] for r in runs),
                     'avg_cv': float(np.mean([r['cv'] for r in runs])),
                     'avg_tail_ratio_p95_p50': float(np.mean([r['tail_ratio_p95_p50'] for r in runs])),
                     'median_latency_ns': float(np.mean([r['median_latency_ns'] for r in runs])),
                     'p95_latency_ns': float(np.mean([r['p95_latency_ns'] for r in runs]))}
            row = saved[(source, threads)]
            for key, value in point.items():
                if key != 'device':
                    close(value, row[key])
            points.append(point)
    return points, per_run
