"""Read the original website trace format without filtering samples."""
import csv
import math
from pathlib import Path

SITES = {'google': 'google.com', 'baidu': 'baidu.com',
         'youtube': 'youtube.com', 'tiktok': 'tiktok.com'}


def load_trace(path, scope, archived=False):
    with Path(path).open(newline='') as stream:
        source = list(csv.DictReader(stream))
    if len(source) < 100:
        raise ValueError(f'Incomplete trace: {path}')
    first = int(source[0]['time_ns'])
    previous, points = -1, []
    for row in source:
        stamp, latency = int(row['time_ns']), float(row['latency_ns'])
        if stamp <= previous or not math.isfinite(latency) or latency <= 0:
            raise ValueError(f'Invalid or unordered trace: {path}')
        previous = stamp
        points.append({'site': SITES[scope], 'time_s': (stamp - first) / 1e9,
                       'latency_ns': latency,
                       'plot_latency_ns': latency - (340 if archived else 0)})
    if points[-1]['time_s'] < 16:
        raise ValueError(f'Trace is shorter than the paper window: {path}')
    return points


def summarize(traces):
    return [{'site': SITES[scope], 'samples': len(points),
             'duration_s': points[-1]['time_s'],
             'mean_latency_ns': sum(p['latency_ns'] for p in points) / len(points),
             'minimum_latency_ns': min(p['latency_ns'] for p in points),
             'maximum_latency_ns': max(p['latency_ns'] for p in points)}
            for scope, points in traces.items()]
