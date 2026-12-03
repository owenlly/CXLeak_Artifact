"""Pinned inputs and the paper's Ramulator statistics calculation."""
import hashlib
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]))
from reviewer_common import case_directory
VENDOR = ROOT / 'benchmark' / 'ramulator2'
SCOPES = ('mixed', 'page-migration')
MAPPERS = {'linear': 'ChRaBgCoBaRo', 'xor': 'MOP4CLXORRowBits'}
WORKLOADS = {
    'mixed': {'group': 'mixed4', 'stem': 'ls_hybrid50_mixed4_rw80',
              'trace': 'ls_hybrid50_mixed4_rw80_1M.trace', 'reads': 800000, 'writes': 200000},
    'page-migration': {'group': 'page_migration', 'stem': 'ls_page_migration_4k_batch8',
                       'trace': 'ls_page_migration_4k_batch8.trace', 'reads': 640000, 'writes': 640000},
}
TCK_NS = .625


def digest(path):
    with Path(path).open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def trace_path(scope):
    w = WORKLOADS[scope]
    return VENDOR / 'experiments/mapping_compare/traces' / w['group'] / w['trace']


def metrics(path, scope, mapping):
    text = Path(path).read_text()
    def number(key):
        matches = re.findall(r'^\s*' + re.escape(key) + r':\s*([^\n]+)$', text, re.M)
        if len(matches) != 1:
            raise ValueError(f'{path}: expected one {key}')
        value = float(matches[0])
        if not math.isfinite(value) or value < 0:
            raise ValueError(f'{path}: invalid {key}')
        return value
    expected = WORKLOADS[scope]
    if not re.search(r'^\s*impl: ' + re.escape(MAPPERS[mapping]) + r'$', text, re.M):
        raise ValueError(f'{path}: incorrect address mapper')
    if any(number('total_num_' + kind + '_requests') != expected[kind + 's'] for kind in ('read', 'write')):
        raise ValueError(f'{path}: incomplete or incorrect workload')
    if number('total_num_other_requests') != 0:
        raise ValueError(f'{path}: unexpected request type')
    channels = re.findall(r'^\s*id: Channel (\d+)\s*$', text, re.M)
    if channels != ['0', '1']:
        raise ValueError(f'{path}: expected two channels')
    reads = sum(number(f'read_row_{kind}_{ch}') for kind in ('hits', 'misses', 'conflicts') for ch in (0, 1))
    writes = sum(number(f'write_row_{kind}_{ch}') for kind in ('hits', 'misses', 'conflicts') for ch in (0, 1))
    cycles = number('memory_system_cycles')
    if not 0 < reads <= expected['reads'] or not 0 < writes <= expected['writes'] or cycles <= 0:
        raise ValueError(f'{path}: invalid scheduled-request counts or cycle count')
    # Match the original plotting script: use row-event counters, not the
    # controller's num_read_reqs counters, which include rejected enqueue attempts.
    latency_cycles = sum(number(f'read_latency_{ch}') for ch in (0, 1)) / reads
    if latency_cycles <= 0:
        raise ValueError(f'{path}: zero latency')
    return {'scope': scope, 'mapping': mapping, 'latency_cycles': latency_cycles,
            'latency_ns': latency_cycles * TCK_NS,
            'bandwidth_gbs': (reads + writes) * 64 / (cycles * TCK_NS),
            'memory_system_cycles': int(cycles), 'scheduled_reads': int(reads), 'scheduled_writes': int(writes)}


def load_scope(directory, scope):
    directory = Path(directory)
    metadata = json.loads((directory / 'environment.json').read_text())
    if scope not in metadata['scopes']:
        raise ValueError(f'Run does not contain {scope}')
    case = case_directory(directory, scope)
    rows = []
    for mapping in MAPPERS:
        record = json.loads((case / f'{mapping}.json').read_text())
        stats = case / f'{mapping}.stats'
        config = case / f'{mapping}.yaml'
        if (record['returncode'] != 0 or record['stats_sha256'] != digest(stats)
                or record['config_sha256'] != digest(config)
                or record['trace_sha256'] != metadata['traces'][scope]['sha256']):
            raise ValueError('Result/configuration provenance check failed')
        rows.append(metrics(stats, scope, mapping))
    return rows
