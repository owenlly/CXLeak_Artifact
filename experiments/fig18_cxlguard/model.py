"""Figure 18 policies and strict raw-log accounting."""
import csv
import json
import math
from pathlib import Path
import re
import statistics

POLICIES = {
    'mba-only': {'label': 'MBA only', 'trigger': 'hybrid', 'nodes': '2',
                 'caps': '3000,2000,1500,1200,1000', 'parking': 'off', 'first': 1},
    'mba-cpu-cap': {'label': 'MBA + CPU cap', 'trigger': 'hybrid', 'nodes': '2',
                    'caps': '3000,2000,1500', 'parking': 'after-mba', 'first': 1},
    'page-migration': {'label': 'Page migration', 'trigger': 'latency', 'nodes': '2,3',
                       'caps': '3000,2000,1500', 'parking': 'off', 'first': 0},
}


def scalar(text, pattern):
    matches = re.findall(pattern, text)
    if len(matches) != 1:
        raise ValueError('Missing or duplicate benchmark result: ' + pattern)
    value = float(matches[0])
    if not math.isfinite(value) or value <= 0:
        raise ValueError('Invalid benchmark value')
    return value


def parse_point(directory, threads):
    directory = Path(directory)
    text = (directory / f'lat_{threads}.log').read_text()
    latency = scalar(text, r'Latency \(avg\)\s*:\s*([\d.]+)\s*ns')
    points = [tuple(map(float, m)) for m in re.findall(r'\[\s*([\d.]+)s\].*?avg=([\d.]+) ns', text)]
    if not points or points[-1][0] < 53 or any(not math.isfinite(y) or y <= 0 for _, y in points):
        raise ValueError('Incomplete latency trace')
    if any(b[0] <= a[0] for a, b in zip(points, points[1:])):
        raise ValueError('Latency timestamps are not increasing')
    tail = [value for elapsed, value in points if elapsed >= points[-1][0] - 15]
    bw = 0.0
    if threads:
        bw_text = (directory / f'bw_{threads}.log').read_text()
        bw = scalar(bw_text, rf'SUMMARY: threads={threads}, bandwidth=([\d.]+) MB/s')
    return {'bw_threads': threads, 'latency_ns': latency,
            'latency_p90_ns': scalar(text, r'Latency \(p90\)\s*:\s*([\d.]+)\s*ns'),
            'latency_p95_ns': scalar(text, r'Latency \(p95\)\s*:\s*([\d.]+)\s*ns'),
            'latency_p99_ns': scalar(text, r'Latency \(p99\)\s*:\s*([\d.]+)\s*ns'),
            'bandwidth_MBps': bw, 'latency_post_mitigation_ns': statistics.mean(tail),
            'post_mitigation_window_s': 15, 'tail_samples': len(tail), 'last_latency_timestamp_s': points[-1][0]}


def write_summary(directory, counts):
    rows = [parse_point(directory, n) for n in counts]
    with (Path(directory) / 'summary.csv').open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return rows


def events(directory):
    return [json.loads(line) for line in (Path(directory) / 'controller-events.jsonl').read_text().splitlines()]


def validate_placement(directory, threads):
    """Check initial placement records from the AE benchmark, before migration."""
    directory = Path(directory)
    for prefix, expected, pages in [('lat', 1, 512), ('bw', threads, 65536)]:
        if not expected:
            continue
        text = (directory / f'{prefix}_{threads}.log').read_text()
        records = re.findall(r'PLACEMENT: node=(\d+) pages=(\d+) verified=(\d+)', text)
        if records != [('2', str(pages), '1')] * expected:
            raise ValueError('Initial NUMA placement records are incomplete or incorrect')
        duration = 55 if prefix == 'lat' else 70
        if re.findall(r'Duration\s*:\s*(\d+) s', text) != [str(duration)]:
            raise ValueError('Incorrect benchmark duration')
        if re.findall(r'Stride\s*:\s*(\d+) bytes', text) != ['64']:
            raise ValueError('Incorrect benchmark stride')
