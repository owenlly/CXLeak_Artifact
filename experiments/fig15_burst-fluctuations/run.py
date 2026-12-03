"""Measure Figure 15(a) on DIMM and both ASIC-CXL devices on Titan."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import time

import machine
from model import live_burst_points, burst_metrics
from plot import draw

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from archive_common import write_csv
from reviewer_common import restore_file

CASES = {
    'dimm': {'node': 0, 'latency_cpu': 0, 'background_threads': 24, 'bandwidth_cpus': '1-25'},
    'asic-cxl-1': {'node': 2, 'latency_cpu': 0, 'background_threads': 12, 'bandwidth_cpus': '1-13'},
    'asic-cxl-2': {'node': 4, 'latency_cpu': 32, 'background_threads': 12, 'bandwidth_cpus': '33-45'},
}


def check():
    for name in ('gcc', 'make', 'rdmsr', 'wrmsr'):
        if not shutil.which(name): raise RuntimeError(f'Missing executable: {name}')
    cpu_nodes = [p for p in machine.NODES.glob('node[0-9]*') if (p / 'cpulist').read_text().strip()]
    if len(cpu_nodes) != 2: raise RuntimeError('Use Titan with SNC2 off')
    devices = {name: machine.topology(name, 8) for name in ('asic-cxl-1', 'asic-cxl-2')}
    for device, case in CASES.items():
        start, end = map(int, case['bandwidth_cpus'].split('-'))
        for cpu in [case['latency_cpu'], *range(start, end + 1)]:
            node = 1 if device == 'asic-cxl-2' else 0
            if cpu not in os.sched_getaffinity(0) or not (machine.CPU / f'cpu{cpu}/node{node}').exists():
                raise RuntimeError('Unexpected Titan CPU/NUMA layout')
        text = (machine.NODES / f"node{case['node']}/meminfo").read_text()
        free = int(re.search(r'MemFree:\s+(\d+) kB', text)[1])
        if free < 10 * 1024**2: raise RuntimeError(f'Keep at least 10 GiB free on {device}')
    return {'devices': devices, 'cases': CASES, 'duration_s': 5, 'buffer_mib_per_thread': 256,
            'pulse_threads': 1, 'pulse_start_us': 2_000_000, 'pulse_duration_us': 100_000,
            'stride_bytes': 64, 'bandwidth_unroll': 16, 'sample_bin_us': 10,
            'access_pattern': 'sequential', 'access_mode': 'read'}


def measure(build, device, case, out):
    directory = out / device
    directory.mkdir()
    command = [str(build / 'bandwidth-latency'), '-B', case['bandwidth_cpus'],
               '-l', str(case['latency_cpu']), '-n', str(case['node']), '-N', str(case['node']),
               '-s', '64', '-S', '64', '-x', '0', '-X', '0', '-c', '0', '-C', '0',
               '-p', 'seq', '-P', 'seq', '-r', 'read', '-R', 'read', '--bw-seq-unroll', '16',
               '--bw-pulse-threads', '1', '--bw-pulse-start-us', '2000000', '--bw-pulse-us', '100000',
               '--lat-timeseries-us', '10', '--lat-timeseries-out', str(directory / 'latency_timeseries.csv'),
               '-t', '5', '-m', '256']
    (directory / 'command.json').write_text(json.dumps(command, indent=2) + '\n')
    started = time.monotonic()
    print('Measuring:', device, flush=True)
    with (directory / 'run.log').open('w') as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            identity = machine.process_identity(process.pid)
            if not identity or identity['group'] != process.pid: raise RuntimeError('Missing benchmark process identity')
            (out / 'sweep-process.json').write_text(json.dumps(identity, indent=2) + '\n')
            process.wait(timeout=120)
            if process.returncode: raise RuntimeError(f'{device} failed; see {directory / "run.log"}')
        finally:
            with machine.protect_cleanup():
                try: os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError: pass
                process.wait()
                (out / 'sweep-process.json').unlink(missing_ok=True)
    text = (directory / 'run.log').read_text()
    if re.search(r'warning|error|mbind:', text, re.I):
        raise RuntimeError(f'Benchmark reported a setup or measurement problem: {directory / "run.log"}')
    match = re.search(r'SUMMARY: bw_threads=(\d+), latency=([\d.]+) ns, bandwidth=([\d.]+) MB/s', text)
    if not match or int(match[1]) != case['background_threads'] + 1:
        raise RuntimeError(f'Missing or invalid benchmark summary: {device}')
    return {'device': device, 'bandwidth_threads': int(match[1]), 'latency_ns': float(match[2]),
            'bandwidth_mib_s': float(match[3]), 'elapsed_s': time.monotonic() - started}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope', choices=('burst',))
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--restore', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.restore and (args.scope or args.check or args.output): parser.error('Use --restore separately')
    if args.check:
        print(json.dumps(check(), indent=2)); return
    if not args.scope and not args.restore: parser.error('Select --scope burst')
    if os.geteuid() != 0: parser.error('Use sudo to measure or restore')
    with open('/run/lock/cxleak-fig3.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.restore:
            path = restore_file(ROOT, args.restore)
            with machine.protect_cleanup():
                machine.stop_saved_sweep(path)
                machine.restore_state(json.loads(path.read_text()))
            print('Original system settings restored'); return
        config = check()
        out = (args.output or ROOT / 'results' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')).resolve()
        out.mkdir(parents=True, exist_ok=False)
        print('Results directory:', out, flush=True)
        started = time.monotonic()
        state = machine.capture_state()
        (out / 'system-state-before.json').write_text(json.dumps(state, indent=2) + '\n')
        info = {'hostname': platform.node(), 'kernel': platform.release(),
                'started_utc': datetime.now(timezone.utc).isoformat(), 'devices': list(CASES),
                'scopes': ['burst'], 'snc2': False, 'configuration': config,
                'source_sha256': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in [*ROOT.glob('*.py'), *(ROOT / 'benchmark').glob('*')] if p.is_file()},
                'reviewer_common_sha256': hashlib.sha256((ROOT.parent / 'reviewer_common.py').read_bytes()).hexdigest()}
        (out / 'environment.json').write_text(json.dumps(info, indent=2) + '\n')
        for sig in (signal.SIGINT, signal.SIGTERM): signal.signal(sig, machine.interrupted)
        try:
            build = out / 'build'
            shutil.copytree(ROOT / 'benchmark', build)
            with (out / 'build.log').open('w') as log:
                subprocess.run(['make', '-C', str(build), 'CC=gcc',
                                'CFLAGS=-O2 -Wall -Wextra -march=native -mavx2 -mavx512f -std=gnu11',
                                'LDFLAGS=-lpthread -lnuma -lrt'], check=True, stdout=log, stderr=subprocess.STDOUT)
            for path in state['governors']: Path(path).write_text('performance')
            (machine.CPU / 'smt/control').write_text('off')
            subprocess.run(['wrmsr', '-a', '0x1a4', '0x2f'], check=True)
            Path('/proc/sys/kernel/numa_balancing').write_text('0')
            active = machine.capture_state()
            if (active['smt'] != 'off' or active['numa_balancing'] != '0'
                    or set(active['governors'].values()) != {'performance'}
                    or any(int(v, 16) != 0x2f for v in active['msr_0x1a4'].values())):
                raise RuntimeError('Requested machine settings did not take effect')
            (out / 'system-state-measuring.json').write_text(json.dumps(active, indent=2) + '\n')
            summaries = [measure(build, device, case, out) for device, case in CASES.items()]
            write_csv(out / 'benchmark-summary.csv', summaries)
            burst, changes, bins = live_burst_points(out)
            write_csv(out / 'fig15a-points.csv', burst)
            write_csv(out / 'fig15a-metrics.csv', burst_metrics(burst))
            draw(burst, None, out, live=True)
            (out / 'summary.json').write_text(json.dumps({'live_measurement': True, 'panel': 'a',
                'burst_points': len(burst), 'input_bins': bins, 'spike_replacements': changes,
                'metrics': burst_metrics(burst)}, indent=2) + '\n')
        finally:
            with machine.protect_cleanup():
                machine.restore_state(state)
                (out / 'system-state-restored.json').write_text(json.dumps(machine.capture_state(), indent=2) + '\n')
                if os.environ.get('SUDO_UID'):
                    uid, gid = int(os.environ['SUDO_UID']), int(os.environ['SUDO_GID'])
                    for path in [out, *out.rglob('*')]:
                        if not path.is_symlink(): os.chown(path, uid, gid)
        (out / 'completed.json').write_text(json.dumps({'completed_utc': datetime.now(timezone.utc).isoformat(),
                                                       'elapsed_s': time.monotonic() - started}, indent=2) + '\n')
        if os.environ.get('SUDO_UID'): os.chown(out / 'completed.json', uid, gid)
        print('Completed:', out, flush=True)


if __name__ == '__main__':
    main()
