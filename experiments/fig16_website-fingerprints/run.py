"""Run the original Chrome-based website trace demo on ASIC-CXL-1."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import time
import machine
from model import SITES, load_trace, summarize
from plot import draw

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from reviewer_common import restore_file


def check(scopes):
    for tool in ('gcc', 'make', 'taskset', 'timeout', 'numactl', 'rdmsr', 'wrmsr', 'google-chrome'):
        if not shutil.which(tool): raise RuntimeError(f'Missing executable: {tool}')
    if len([p for p in machine.NODES.glob('node[0-9]*') if (p / 'cpulist').read_text().strip()]) != 2:
        raise RuntimeError('Use Titan with SNC2 off')
    device = machine.topology('asic-cxl-1', 8)
    for cpu in range(10):
        if cpu not in os.sched_getaffinity(0) or not (machine.CPU / f'cpu{cpu}/node0').exists():
            raise RuntimeError('Expected Titan CPUs 0–9 on socket 0')
    return {'device': device, 'scopes': scopes, 'reader_duration_s': 20,
            'browser_duration_s': 18, 'reader_to_browser_delay_s': 2,
            'amplifier_warmup_s': 10, 'amplifier_threads': 8, 'amplifier_cpus': '0-7',
            'browser_cpu': 8, 'reader_cpu': 9, 'stride_bytes': 128, 'channel': 0,
            'buffer_mib_per_thread': 512, 'browser': shutil.which('google-chrome'),
            'browser_version': subprocess.check_output(['google-chrome', '--version'], text=True).strip(),
            'urls': {scope: f'https://{SITES[scope]}/' for scope in scopes}}


def remove_profiles(out):
    for scope in SITES:
        path = out / scope / 'browser-profile'
        if path.exists(): shutil.rmtree(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope', choices=(*SITES, 'all'))
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--restore', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.restore and (args.scope or args.check or args.output): parser.error('Use --restore separately')
    scopes = list(SITES) if args.scope in (None, 'all') else [args.scope]
    if args.check:
        print(json.dumps(check(scopes), indent=2)); return
    if not args.scope and not args.restore: parser.error('Select --scope')
    if os.geteuid() != 0: parser.error('Use sudo to measure or restore')
    with open('/run/lock/cxleak-fig3.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.restore:
            path = restore_file(ROOT, args.restore)
            with machine.protect_cleanup():
                machine.stop_saved_sweep(path, 'browser-process.json')
                machine.stop_saved_sweep(path)
                remove_profiles(path.parent)
                machine.restore_state(json.loads(path.read_text()))
            print('Original system settings restored'); return
        uid, gid = int(os.environ.get('SUDO_UID', 0)), int(os.environ.get('SUDO_GID', 0))
        if uid == 0: parser.error('Run sudo from a normal user account so Chrome can keep its sandbox')
        config = check(scopes)
        out = (args.output or ROOT / 'results' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')).resolve()
        out.mkdir(parents=True, exist_ok=False)
        print('Results directory:', out, flush=True)
        started = time.monotonic()
        state = machine.capture_state()
        (out / 'system-state-before.json').write_text(json.dumps(state, indent=2) + '\n')
        info = {'hostname': platform.node(), 'kernel': platform.release(),
                'started_utc': datetime.now(timezone.utc).isoformat(), 'devices': ['asic-cxl-1'],
                'scopes': scopes + (['all'] if len(scopes) == len(SITES) else []), 'snc2': False,
                'configuration': config, 'live_measurement': True, 'display_offset_ns': 0,
                'source_sha256': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in [*ROOT.glob('*.py'), *(ROOT / 'benchmark').glob('*')] if p.is_file()}}
        (out / 'environment.json').write_text(json.dumps(info, indent=2) + '\n')
        for sig in (signal.SIGINT, signal.SIGTERM): signal.signal(sig, machine.interrupted)
        try:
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
            command = [sys.executable, str(ROOT / 'worker.py'), '--scopes', *scopes,
                       '--output', str(out), '--chrome', config['browser'], '--uid', str(uid), '--gid', str(gid)]
            process = subprocess.Popen(command, start_new_session=True)
            try:
                identity = machine.process_identity(process.pid)
                if not identity or identity['group'] != process.pid:
                    raise RuntimeError('Missing worker process identity')
                (out / 'sweep-process.json').write_text(json.dumps(identity, indent=2) + '\n')
                process.wait(timeout=90 + 60 * len(scopes))
                if process.returncode: raise RuntimeError(f'Demo failed; see logs in {out}')
            finally:
                with machine.protect_cleanup():
                    try: os.killpg(process.pid, signal.SIGTERM)
                    except ProcessLookupError: pass
                    try: process.wait(timeout=10)
                    except subprocess.TimeoutExpired: pass
                    machine.stop_saved_sweep(out / 'system-state-before.json', 'browser-process.json')
                    try: os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError: pass
                    process.wait()
                    (out / 'sweep-process.json').unlink(missing_ok=True)
                    (out / 'browser-process.json').unlink(missing_ok=True)
                    remove_profiles(out)
            traces = {scope: load_trace(out / scope / 'trace.csv', scope) for scope in scopes}
            draw(traces, out)
            (out / 'summary.json').write_text(json.dumps({'live_measurement': True,
                'display_offset_ns': 0, 'traces': summarize(traces)}, indent=2) + '\n')
        finally:
            with machine.protect_cleanup():
                machine.restore_state(state)
                (out / 'system-state-restored.json').write_text(json.dumps(machine.capture_state(), indent=2) + '\n')
                for path in [out, *out.rglob('*')]:
                    if not path.is_symlink(): os.chown(path, uid, gid)
        (out / 'completed.json').write_text(json.dumps({'completed_utc': datetime.now(timezone.utc).isoformat(),
                                                       'elapsed_s': time.monotonic() - started}, indent=2) + '\n')
        os.chown(out / 'completed.json', uid, gid)
        print('Completed:', out, flush=True)


if __name__ == '__main__': main()
