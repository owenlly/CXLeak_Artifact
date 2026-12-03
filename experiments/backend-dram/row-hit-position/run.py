"""Run the row-hit-position experiment on ASIC-CXL-1 and ASIC-CXL-2."""
import argparse
import re
from contextlib import contextmanager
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
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from reviewer_common import restore_file
from plot import analyze_device, draw

ROOT = Path(__file__).resolve().parent
CPU = Path("/sys/devices/system/cpu")
NODES = Path("/sys/devices/system/node")
CXL = Path("/sys/bus/cxl/devices")
def output(command):
    return subprocess.check_output(command, text=True).strip()


def online_cpus():
    return sorted(int(p.name[3:]) for p in CPU.glob("cpu[0-9]*")
                  if not (p / "online").exists() or (p / "online").read_text().strip() == "1")


def capture_state():
    online = online_cpus()
    return {
        "numa_balancing": Path("/proc/sys/kernel/numa_balancing").read_text().strip(),
        "smt": (CPU / "smt/control").read_text().strip(),
        "online_cpus": online,
        "msr_0x1a4": {str(c): output(["rdmsr", "-p", str(c), "0x1a4"]) for c in online},
        "governors": {str(p): p.read_text().strip()
                      for p in CPU.glob("cpufreq/policy*/scaling_governor")
                      if int(p.parent.name.removeprefix("policy")) in online},
    }


def restore_state(state):
    errors = []
    try:
        if (CPU / "smt/control").read_text().strip() != state["smt"]:
            (CPU / "smt/control").write_text(state["smt"])
    except OSError as exc:
        errors.append(str(exc))
    # SMT may bring initially offline siblings online. Restore the recorded set.
    originally_online = set(state["online_cpus"])
    for c in sorted(originally_online - set(online_cpus())):
        try:
            (CPU / f"cpu{c}/online").write_text("1")
        except OSError as exc:
            errors.append(str(exc))
    for c in online_cpus():
        if c not in originally_online:
            try:
                (CPU / f"cpu{c}/online").write_text("0")
            except OSError as exc:
                errors.append(str(exc))
    for cpu, value in state["msr_0x1a4"].items():
        try:
            subprocess.run(["wrmsr", "-p", cpu, "0x1a4", "0x" + value], check=True)
        except subprocess.CalledProcessError as exc:
            errors.append(str(exc))
    for path, governor in state["governors"].items():
        try:
            Path(path).write_text(governor)
        except OSError as exc:
            errors.append(str(exc))
    try:
        Path("/proc/sys/kernel/numa_balancing").write_text(state["numa_balancing"])
    except OSError as exc:
        errors.append(str(exc))
    if errors:
        raise RuntimeError("System restoration failed: " + "; ".join(errors))
    if capture_state() != state:
        raise RuntimeError("Restored system state differs from saved state")


def interrupted(signum, frame):
    raise KeyboardInterrupt(f"Received signal {signum}")



@contextmanager
def protect_cleanup():
    """Finish owned-process cleanup and system restoration after an interrupt."""
    handlers = {sig: signal.signal(sig, signal.SIG_IGN)
                for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


DEVICES = {
    "asic-cxl-1": {"node": 2, "cpu": 0, "vendor": "0x1344", "device": "0x6400", "row_bit": 18, "column_bit": 8},
    "asic-cxl-2": {"node": 4, "cpu": 32, "vendor": "0x1b00", "device": "0xc001", "row_bit": 22, "column_bit": 10},
}


def topology(device, max_gib):
    config = dict(DEVICES[device])
    cpu, node = config["cpu"], config["node"]
    socket = 0 if cpu == 0 else 1
    if cpu not in os.sched_getaffinity(0) or not (CPU / f"cpu{cpu}/node{socket}").exists():
        raise RuntimeError("Expected non-SNC Titan CPU layout")
    path = NODES / f"node{node}"
    if (path / "cpulist").read_text().strip():
        raise RuntimeError("Expected a memory-only CXL node")
    block = int(Path("/sys/devices/system/memory/block_size_bytes").read_text(), 16)
    blocks = sorted(int(p.name[6:]) for p in path.glob("memory[0-9]*"))
    if not blocks or blocks != list(range(blocks[0], blocks[-1] + 1)):
        raise RuntimeError("Expected a contiguous CXL physical address window")
    config["region_start"] = blocks[0] * block
    config["region_end"] = (blocks[-1] + 1) * block
    for region in CXL.glob("region[0-9]*"):
        if int((region / "resource").read_text(), 0) != config["region_start"]:
            continue
        if int((region / "interleave_ways").read_text()) != 1:
            continue
        endpoint = (CXL / (region / "target0").read_text().strip()).resolve().parent
        pci = (endpoint / "uport").resolve().parent
        if ((pci / "vendor").read_text().strip() == config["vendor"]
                and (pci / "device").read_text().strip() == config["device"]
                and int((pci / "numa_node").read_text()) == socket):
            config["pci"] = pci.name
            break
    if "pci" not in config:
        raise RuntimeError(f"NUMA node {node} is not the expected {device}")
    free_kb = int(re.search(r"MemFree:\s+(\d+) kB", (path / "meminfo").read_text()).group(1))
    config["max_gib"] = min(max_gib, (free_kb // 1024**2 - 8) // 2 * 2)
    if config["max_gib"] < 2:
        raise RuntimeError("Insufficient free CXL memory; keep at least 8 GiB free")
    return config


def process_identity(pid):
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except FileNotFoundError:
        return None
    return {"pid": pid, "group": int(fields[2]), "start_ticks": int(fields[19]),
            "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip()}


def stop_saved_sweep(state_file):
    """Stop this run's surviving sweep before restoration after kill -9."""
    record = state_file.parent / "sweep-process.json"
    if not record.exists():
        return
    saved = json.loads(record.read_text())
    if saved["boot_id"] != Path("/proc/sys/kernel/random/boot_id").read_text().strip():
        return  # Processes from the previous boot cannot still be running.
    current = process_identity(saved["pid"])
    if current is None:
        return
    if current != saved or saved["group"] != saved["pid"]:
        raise RuntimeError("Saved sweep process identity no longer matches; refusing to signal it")
    try:
        os.killpg(saved["group"], signal.SIGKILL)
    except ProcessLookupError:
        pass
    # A non-child can be a zombie until init reaps it; zombies do no memory work.
    for _ in range(100):
        active = []
        for path in Path("/proc").glob("[0-9]*/stat"):
            try:
                fields = path.read_text().rsplit(")", 1)[1].split()
            except FileNotFoundError:
                continue
            if int(fields[2]) == saved["group"] and fields[0] != "Z":
                active.append(path.parent.name)
        if not active:
            return
        time.sleep(.05)
    raise RuntimeError("Saved sweep processes have not stopped")


def row_topology(device):
    config = topology(device, 240)
    socket = int((CPU / f"cpu{config['cpu']}/topology/physical_package_id").read_text())
    if socket != (0 if device == 'asic-cxl-1' else 1):
        raise RuntimeError('Unexpected physical socket for the measurement CPU')
    if '[never]' in Path('/sys/kernel/mm/transparent_hugepage/enabled').read_text():
        raise RuntimeError('Transparent huge pages must be available')
    return config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', choices=(*DEVICES, 'all'))
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--restore', type=Path)
    args = parser.parse_args()
    if args.restore and (args.device or args.check or args.output):
        parser.error('Use --restore separately')
    devices = list(DEVICES) if args.device in (None, 'all') else [args.device]
    if args.check:
        for device in devices:
            print(device, json.dumps(row_topology(device), sort_keys=True))
        return
    if not args.device and not args.restore:
        parser.error('Choose --device asic-cxl-1 or --device asic-cxl-2')
    if os.geteuid() != 0:
        parser.error('Use sudo for physical-page verification, locking, and machine settings')
    with open('/run/lock/cxleak-fig3.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.restore:
            with protect_cleanup():
                state_file = restore_file(ROOT, args.restore)
                stop_saved_sweep(state_file)
                restore_state(json.loads(state_file.read_text()))
            print('System settings restored')
            return
        for executable in ('make', 'gcc', 'rdmsr', 'wrmsr'):
            if not shutil.which(executable):
                parser.error(f'Missing executable: {executable}')
        configs = {device: row_topology(device) for device in devices}
        out = (args.output or ROOT / 'results' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')).resolve()
        out.mkdir(parents=True, exist_ok=False)
        print(f'Results directory: {out}', flush=True)
        state = capture_state()
        (out / 'system-state-before.json').write_text(json.dumps(state, indent=2) + '\n')
        metadata = {
            'started_utc': datetime.now(timezone.utc).isoformat(), 'hostname': platform.node(),
            'kernel': platform.release(), 'devices': devices, 'configurations': configs,
            'parameters': {'pairs': 100, 'repeats': 2000, 'sequence_length': 20,
                           'positions': list(range(1, 20)), 'seed': '0xc81ea2027',
                           'condition_order': ['mixed', 'conflict-only']},
            'benchmark_sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in (ROOT / 'benchmark').iterdir() if p.is_file()},
            'lscpu': output(['lscpu']), 'gcc': output(['gcc', '--version']),
        }
        (out / 'environment.json').write_text(json.dumps(metadata, indent=2) + '\n')
        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGINT, interrupted)
        started = time.monotonic()
        durations = {}
        with tempfile.TemporaryDirectory() as temp:
            build = Path(temp) / 'benchmark'
            shutil.copytree(ROOT / 'benchmark', build)
            with (out / 'build.log').open('w') as log:
                subprocess.run(['make', '-C', str(build)], stdout=log, stderr=subprocess.STDOUT, check=True)
            try:
                for path in state['governors']:
                    Path(path).write_text('performance')
                (CPU / 'smt/control').write_text('off')
                subprocess.run(['wrmsr', '-a', '0x1a4', '0x2f'], check=True)
                Path('/proc/sys/kernel/numa_balancing').write_text('0')
                active = capture_state()
                if ((CPU / 'smt/active').read_text().strip() != '0'
                        or any(int(v, 16) != 0x2f for v in active['msr_0x1a4'].values())
                        or set(active['governors'].values()) != {'performance'}
                        or active['numa_balancing'] != '0'):
                    raise RuntimeError('Measurement settings verification failed')
                (out / 'system-state-measuring.json').write_text(json.dumps(active, indent=2) + '\n')
                for device, config in configs.items():
                    directory = out / device
                    directory.mkdir()
                    command = [str(build / 'row_hit'), '--out', str(directory), '--pairs', '100', '--repeats', '2000']
                    for key in ('node', 'cpu', 'region_start', 'region_end', 'max_gib', 'row_bit', 'column_bit'):
                        command.extend(['--' + key.replace('_', '-'), str(config[key])])
                    (directory / 'command.json').write_text(json.dumps(command, indent=2) + '\n')
                    print(f'Measuring {device}: 19 positions x 100 address sets x 2000 repeats per condition', flush=True)
                    device_start = time.monotonic()
                    with (directory / 'benchmark.log').open('w') as log:
                        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                        try:
                            identity = process_identity(process.pid)
                            if identity is None or identity['group'] != process.pid:
                                raise RuntimeError('Could not record the benchmark process identity')
                            (out / 'sweep-process.json').write_text(json.dumps(identity, indent=2) + '\n')
                            process.wait(timeout=900)
                            if process.returncode:
                                raise subprocess.CalledProcessError(process.returncode, command)
                        finally:
                            with protect_cleanup():
                                try:
                                    os.killpg(process.pid, signal.SIGKILL)
                                except ProcessLookupError:
                                    pass
                                process.wait()
                                (out / 'sweep-process.json').unlink(missing_ok=True)
                    durations[device] = time.monotonic() - device_start
                    print(f'Completed {device}: {durations[device]:.1f} seconds', flush=True)
            finally:
                with protect_cleanup():
                    restore_state(state)
                    (out / 'system-state-restored.json').write_text(json.dumps(capture_state(), indent=2) + '\n')
                    print('Original system settings restored', flush=True)
        for device in devices:
            draw(analyze_device(out, device, out), out)
        (out / 'completed.json').write_text(json.dumps({
            'completed_utc': datetime.now(timezone.utc).isoformat(), 'devices': devices,
            'elapsed_seconds': time.monotonic() - started, 'device_seconds': durations,
        }, indent=2) + '\n')
        print(f'Complete: {out}', flush=True)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit('Interrupted; partial measurements are not marked complete')
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from exc
