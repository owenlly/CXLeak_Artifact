"""Titan machine-state and owned-process helpers for Table IV."""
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reviewer_common import restore_file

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


def benchmark_config(device, scope):
    """Original per-device settings, placed on Titan's local socket."""
    placement = DEVICES[device]
    first_cpu = placement['cpu']
    threads = 15 if device == 'asic-cxl-2' or scope == 'cross-vm' else 10
    return {
        'device': device, 'node': placement['node'], 'cpu_node': first_cpu // 32,
        'sender_threads': threads,
        'sender_addresses': 1024 if device == 'asic-cxl-2' else (128 if scope == 'cross-vm' else 256),
        'sender_cpus': f'{first_cpu}-{first_cpu + threads - 1}',
        'receiver_cpu': first_cpu + (19 if device == 'asic-cxl-2' else 30),
        'sender_vm_cpus': f'{first_cpu}-{first_cpu + 20}',
        'receiver_vm_cpus': f'{first_cpu + 28}-{first_cpu + 31}',
        'hugepages': 20480 if scope == 'cross-vm' else (threads + 1) * 256,
        'maximum_attempts': 120 if device == 'asic-cxl-2' else 60,
        'benchmark_directory': str(Path('benchmark') / ('asic-cxl-2' if device == 'asic-cxl-2' else '') / scope),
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
