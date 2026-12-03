"""Run Table IV ASIC-CXL benchmarks on Titan with SNC2 off."""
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
from model import SCOPES
from plot import draw, rows_from

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from reviewer_common import restore_file
def hugepage_directory(node):
    return machine.NODES / f'node{node}/hugepages/hugepages-2048kB'


def check(scopes, selected_device='asic-cxl-1'):
    required = ['gcc', 'numactl', 'taskset', 'rdmsr', 'wrmsr']
    if 'cross-vm' in scopes:
        required += ['qemu-system-x86_64', 'qemu-img', 'cloud-localds', 'ssh', 'ssh-keygen']
    for tool in required:
        if not shutil.which(tool): raise RuntimeError(f'Missing executable: {tool}')
    device = machine.topology(selected_device, 48)
    first_cpu = device['cpu']
    cpu_node = first_cpu // 32
    for cpu in range(first_cpu, first_cpu + 32):
        if cpu not in os.sched_getaffinity(0) or not (machine.CPU / f'cpu{cpu}/node{cpu_node}').exists():
            raise RuntimeError(f'Expected CPUs {first_cpu}–{first_cpu + 31} on socket {cpu_node} with SNC2 off')
    cpu_nodes = [p for p in machine.NODES.glob('node[0-9]*') if (p / 'cpulist').read_text().strip()]
    if len(cpu_nodes) != 2: raise RuntimeError('SNC2 must be off')
    if 'cross-vm' in scopes:
        if not Path('/dev/kvm').exists(): raise RuntimeError('KVM is unavailable')
        record = json.loads((ROOT / 'vm-image.json').read_text())
        image = ROOT / record['file']
        if not image.is_file(): raise RuntimeError('The prepared VM base image is missing from .cache/')
        with image.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != record['sha256']:
                raise RuntimeError('VM base image checksum mismatch')
        if not any(line.split()[1:3] == ['/dev/hugepages', 'hugetlbfs'] for line in Path('/proc/mounts').read_text().splitlines()):
            raise RuntimeError('/dev/hugepages must be mounted as hugetlbfs')
    return {'device': device, 'scopes': scopes, 'snc2': False,
            'cases': {scope: machine.benchmark_config(selected_device, scope) for scope in scopes},
            'hugepage_size_mib': 2,
            'successful_trials': 10}


def restore(state, directory=None):
    errors = []
    huge = hugepage_directory(state.get('hugepage_node', 2))
    try:
        deadline = time.monotonic() + 30
        while True:
            (huge / 'nr_hugepages').write_text(state['hugepages'])
            if (huge / 'nr_hugepages').read_text().strip() == state['hugepages']:
                break
            if time.monotonic() >= deadline:
                raise RuntimeError('Hugepage reservation did not return to its original size')
            time.sleep(.5)
        path = Path(state['huge_directory'])
        if path.exists(): path.rmdir()
    except Exception as exc: errors.append(str(exc))
    if directory is not None:
        work = directory / 'cross-vm/vm'
        for pattern in ('id_ed25519', '*.qcow2', '*-seed.iso'):
            for path in work.glob(pattern):
                try: path.unlink()
                except OSError as exc: errors.append(str(exc))
    try: machine.restore_state(state['machine'])
    except Exception as exc: errors.append(str(exc))
    if errors: raise RuntimeError('; '.join(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', choices=tuple(machine.DEVICES), default='asic-cxl-1')
    parser.add_argument('--scope', choices=(*SCOPES, 'all'))
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--restore', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    scopes = list(SCOPES) if args.scope in (None, 'all') else [args.scope]
    if args.check:
        print(json.dumps(check(scopes, args.device), indent=2)); return
    if not args.scope and not args.restore: parser.error('Select --scope')
    if args.restore and (args.scope or args.output): parser.error('Use --restore separately')
    if os.geteuid() != 0: parser.error('Use sudo to measure or restore')
    with open('/run/lock/cxleak-fig3.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.restore:
            path = restore_file(ROOT, args.restore)
            with machine.protect_cleanup():
                machine.stop_saved_sweep(path)
                restore(json.loads(path.read_text()), path.parent)
            print('Original system settings restored'); return
        config = check(scopes, args.device)
        huge = hugepage_directory(config['device']['node'])
        out = (args.output or ROOT / 'results' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')).resolve()
        out.mkdir(parents=True, exist_ok=False)
        print('Results directory:', out, flush=True)
        state = {'machine': machine.capture_state(), 'hugepages': (huge / 'nr_hugepages').read_text().strip(),
                 'hugepage_node': config['device']['node'],
                 'huge_directory': str(Path('/dev/hugepages') / ('cxleak-table4-' + out.name))}
        (out / 'system-state-before.json').write_text(json.dumps(state, indent=2) + '\n')
        info = {'hostname': platform.node(), 'kernel': platform.release(),
                'started_utc': datetime.now(timezone.utc).isoformat(), 'devices': [args.device],
                'scopes': scopes + (['all'] if len(scopes) == 2 else []), 'snc2': False,
                'configuration': config,
                'source_sha256': {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                                  for p in [*ROOT.glob('*.py'), *(ROOT / 'benchmark').rglob('*')] if p.is_file()}}
        (out / 'environment.json').write_text(json.dumps(info, indent=2) + '\n')
        for sig in (signal.SIGINT, signal.SIGTERM): signal.signal(sig, machine.interrupted)
        started = time.monotonic()
        try:
            for path in state['machine']['governors']: Path(path).write_text('performance')
            (machine.CPU / 'smt/control').write_text('off')
            subprocess.run(['wrmsr', '-a', '0x1a4', '0x2f'], check=True)
            Path('/proc/sys/kernel/numa_balancing').write_text('0')
            active = machine.capture_state()
            if active['smt'] != 'off' or active['numa_balancing'] != '0' or set(active['governors'].values()) != {'performance'} or any(int(v, 16) != 0x2f for v in active['msr_0x1a4'].values()):
                raise RuntimeError('Requested machine settings did not take effect')
            (out / 'system-state-measuring.json').write_text(json.dumps(active, indent=2) + '\n')
            for scope in scopes:
                pages = config['cases'][scope]['hugepages']
                free = int((huge / 'free_hugepages').read_text())
                target = int((huge / 'nr_hugepages').read_text()) + max(0, pages - free)
                (huge / 'nr_hugepages').write_text(str(target))
                if int((huge / 'free_hugepages').read_text()) < pages:
                    raise RuntimeError(f'Cannot reserve {pages} 2 MiB hugepages on {args.device.upper()}')
                if scope == 'cross-vm':
                    Path(state['huge_directory']).mkdir()
                command = [sys.executable, str(ROOT / 'worker.py'), '--device', args.device, '--scope', scope,
                           '--output', str(out / scope)]
                environment = {**os.environ, 'CXLEAK_TABLE4_HUGEDIR': state['huge_directory'],
                               'OMP_DYNAMIC': 'FALSE'}
                process = subprocess.Popen(command, env=environment, start_new_session=True)
                try:
                    identity = machine.process_identity(process.pid)
                    if not identity or identity['group'] != process.pid:
                        raise RuntimeError('Missing worker process identity')
                    (out / 'sweep-process.json').write_text(json.dumps(identity, indent=2) + '\n')
                    process.wait(timeout=1200)
                    if process.returncode: raise RuntimeError(f'{scope} failed; raw attempts retained in {out}')
                finally:
                    with machine.protect_cleanup():
                        try: os.killpg(process.pid, signal.SIGTERM)
                        except ProcessLookupError: pass
                        try: process.wait(timeout=10)
                        except subprocess.TimeoutExpired: pass
                        try: os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError: pass
                        process.wait()
                        (out / 'sweep-process.json').unlink(missing_ok=True)
            rows = rows_from(out, scopes, args.device)
            draw(rows, out)
        finally:
            with machine.protect_cleanup():
                restore(state, out)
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
