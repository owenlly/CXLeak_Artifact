"""Test CXL channel-placement behavior with bank-bit controls on Titan."""
import argparse
import csv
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


def channel_topology(device):
    config = topology(device, 16)
    if config["max_gib"] < 8:
        raise RuntimeError("Need 8 GiB for buffers and 8 GiB free headroom")
    start = config["cpu"]
    socket = int((CPU / f"cpu{start}/topology/physical_package_id").read_text())
    cores = set()
    for cpu in range(start, start + 31):
        path = CPU / f"cpu{cpu}/topology"
        if cpu not in os.sched_getaffinity(0) or int((path / "physical_package_id").read_text()) != socket:
            raise RuntimeError("Expected 31 available local physical CPUs")
        cores.add(int((path / "core_id").read_text()))
    if len(cores) != 31:
        raise RuntimeError("Worker CPUs must belong to different physical cores")
    size = (CPU / f"cpu{start}/cache/index3/size").read_text().strip()
    cache_bytes = int(size[:-1]) * {"K": 1024, "M": 1024**2}[size[-1]]
    if cache_bytes >= 256 * 1024**2:
        raise RuntimeError("Probe footprint must exceed the local LLC")
    if "[never]" in Path("/sys/kernel/mm/transparent_hugepage/enabled").read_text():
        raise RuntimeError("Transparent huge pages must be available")
    config.update({"llc_bytes": cache_bytes, "bandwidth_cpus": list(range(start + 1, start + 31)),
                   "probe_cpu": start, "allocation_mib": 8192})
    return config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=(*DEVICES, "all"))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--bits", default="6,7,17", help="Comma-separated physical bits; PA6 candidate and PA7/PA17 bank controls by default")
    parser.add_argument("--seconds", type=int, default=3, help="Measured seconds per point, after 0.5 seconds warmup")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--restore", type=Path)
    args = parser.parse_args()
    try:
        bits = [int(x) for x in args.bits.split(",")]
    except ValueError:
        parser.error("bits must be comma-separated integers")
    if not bits or len(set(bits)) != len(bits) or any(b < 6 or b > 20 for b in bits):
        parser.error("Choose distinct physical-address bits from 6 through 20")
    if not 1 <= args.seconds <= 30 or not 1 <= args.trials <= 20:
        parser.error("seconds must be 1–30 and trials 1–20")
    devices = list(DEVICES) if args.device in (None, "all") else [args.device]
    if args.check:
        for device in devices:
            print(device, json.dumps(channel_topology(device), sort_keys=True))
        return
    if not args.device and not args.restore:
        parser.error("Choose --device asic-cxl-1 or --device asic-cxl-2")
    if os.geteuid() != 0:
        parser.error("Use sudo for physical page verification, locking and machine settings")
    with open("/run/lock/cxleak-fig3.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.restore:
            with protect_cleanup():
                restore_state(json.loads(restore_file(ROOT, args.restore).read_text()))
            print("System settings restored")
            return
        for executable in ("make", "gcc", "rdmsr", "wrmsr"):
            if not shutil.which(executable):
                parser.error(f"Missing executable: {executable}")
        configs = {device: channel_topology(device) for device in devices}
        out = (args.output or ROOT / "results" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")).resolve()
        out.mkdir(parents=True, exist_ok=False)
        print(f"Results directory: {out}", flush=True)
        state = capture_state()
        (out / "system-state-before.json").write_text(json.dumps(state, indent=2) + "\n")
        metadata = {
            "started_utc": datetime.now(timezone.utc).isoformat(), "hostname": platform.node(),
            "kernel": platform.release(), "devices": devices, "configurations": configs,
            "parameters": {"bits": bits, "seconds": args.seconds, "trials": args.trials,
                           "warmup_seconds": .5, "bandwidth_mib_per_worker": 128,
                           "probe_mib": 256, "seed": "0xc81ec0de", "max_workers": 30},
            "benchmark_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT / "benchmark").iterdir() if p.is_file()},
            "lscpu": output(["lscpu"]), "gcc": output(["gcc", "--version"]),
        }
        (out / "environment.json").write_text(json.dumps(metadata, indent=2) + "\n")
        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGINT, interrupted)
        started = time.monotonic()
        durations = {}
        with tempfile.TemporaryDirectory() as temp:
            build = Path(temp) / "benchmark"
            shutil.copytree(ROOT / "benchmark", build)
            with (out / "build.log").open("w") as log:
                subprocess.run(["make", "-C", str(build)], stdout=log, stderr=subprocess.STDOUT, check=True)
            try:
                for path in state["governors"]:
                    Path(path).write_text("performance")
                (CPU / "smt/control").write_text("off")
                subprocess.run(["wrmsr", "-a", "0x1a4", "0x2f"], check=True)
                Path("/proc/sys/kernel/numa_balancing").write_text("0")
                active = capture_state()
                if ((CPU / "smt/active").read_text().strip() != "0"
                        or any(int(v, 16) != 0x2f for v in active["msr_0x1a4"].values())
                        or set(active["governors"].values()) != {"performance"}
                        or active["numa_balancing"] != "0"):
                    raise RuntimeError("Measurement settings verification failed")
                (out / "system-state-measuring.json").write_text(json.dumps(active, indent=2) + "\n")
                for device, config in configs.items():
                    directory = out / device
                    directory.mkdir()
                    command = [str(build / "channel"), "--out", str(directory), "--bits", ",".join(map(str, bits)),
                               "--seconds", str(args.seconds), "--trials", str(args.trials)]
                    for key in ("node", "cpu", "region_start", "region_end"):
                        command.extend(["--" + key.replace("_", "-"), str(config[key])])
                    (directory / "command.json").write_text(json.dumps(command, indent=2) + "\n")
                    print(f"Measuring {device}: bits {bits}, {args.trials} trials", flush=True)
                    device_start = time.monotonic()
                    with (directory / "benchmark.log").open("w") as log:
                        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                        try:
                            timeout = 120 + len(bits) * args.trials * 11 * (args.seconds + 4)
                            process.wait(timeout=timeout)
                            if process.returncode:
                                raise subprocess.CalledProcessError(process.returncode, command)
                        finally:
                            with protect_cleanup():
                                try:
                                    os.killpg(process.pid, signal.SIGKILL)
                                except ProcessLookupError:
                                    pass
                                process.wait()
                    durations[device] = time.monotonic() - device_start
                    print(f"Completed {device}: {durations[device]:.1f} seconds", flush=True)
            finally:
                with protect_cleanup():
                    restore_state(state)
                    (out / "system-state-restored.json").write_text(json.dumps(capture_state(), indent=2) + "\n")
                    print("Original system settings restored", flush=True)
        for device in devices:
            draw(analyze_device(out, device, out), out)
        (out / "completed.json").write_text(json.dumps({
            "completed_utc": datetime.now(timezone.utc).isoformat(), "devices": devices,
            "elapsed_seconds": time.monotonic() - started, "device_seconds": durations,
        }, indent=2) + "\n")
        print(f"Complete: {out}", flush=True)


if __name__ == "__main__":
    main()


