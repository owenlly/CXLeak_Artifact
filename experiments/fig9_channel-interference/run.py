"""Reproduce Figure 9 dual-channel bandwidth scaling on Titan."""
import argparse
from contextlib import contextmanager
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
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reviewer_common import restore_file
from plot import validate_run, plot_device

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


def topology(device):
    snc2 = device == "dimm"
    if not set(range(32)) <= os.sched_getaffinity(0):
        raise RuntimeError("CPUs 0–31 must be available")
    physical_cores = set()
    for cpu in range(64):
        path = CPU / f"cpu{cpu}"
        node = cpu // (16 if snc2 else 32)
        socket = cpu // 32
        actual_nodes = sorted(p.name for p in path.glob("node[0-9]*"))
        actual_socket = int((path / "topology/physical_package_id").read_text())
        if actual_nodes != [f"node{node}"] or actual_socket != socket:
            requirement = ("Enable SNC2 in BIOS and reboot for Figure 9(a). "
                           "On Titan, ASIC-CXL-1 must be removed for SNC2 to take effect."
                           if snc2 else "Use Titan with SNC2 off for Figure 9(b).")
            raise RuntimeError(f"CPU {cpu}: nodes={actual_nodes}, socket={actual_socket}; "
                               f"expected node{node}, socket{socket}. {requirement}")
        if cpu < 32:
            physical_cores.add((socket, int((path / "topology/core_id").read_text())))
    if len(physical_cores) != 32:
        raise RuntimeError("CPUs 0–31 must be 32 distinct physical cores")
    config = {"snc2": snc2, "batch1_node": 0 if snc2 else 2,
              "batch2_node": 1 if snc2 else 2, "stride": 64 if snc2 else 128,
              "batch1_cpus": list(range(16)), "batch2_cpus": list(range(16, 32))}
    for node in set((config["batch1_node"], config["batch2_node"])):
        path = NODES / f"node{node}"
        if not list(path.glob("memory[0-9]*")):
            raise RuntimeError(f"NUMA node {node} has no memory blocks")
        free = int(re.search(r"MemFree:\s+(\d+) kB", (path / "meminfo").read_text()).group(1))
        if free < (6 if snc2 else 10) * 1024**2:
            raise RuntimeError(f"Insufficient free memory on node {node}")
    if not snc2:
        path = NODES / "node2"
        if (path / "cpulist").read_text().strip():
            raise RuntimeError("Expected a memory-only CXL node 2")
        block = int(Path("/sys/devices/system/memory/block_size_bytes").read_text(), 16)
        address = min(int(p.name[6:]) for p in path.glob("memory[0-9]*")) * block
        for region in CXL.glob("region[0-9]*"):
            if int((region / "resource").read_text(), 0) != address:
                continue
            if int((region / "interleave_ways").read_text()) != 1:
                continue
            endpoint = (CXL / (region / "target0").read_text().strip()).resolve().parent
            pci = (endpoint / "uport").resolve().parent
            if ((pci / "vendor").read_text().strip() == "0x1344"
                    and (pci / "device").read_text().strip() == "0x6400"
                    and int((pci / "numa_node").read_text()) == 0):
                config["pci"] = pci.name
                break
        if "pci" not in config:
            raise RuntimeError("Node 2 is not the expected local ASIC-CXL-1")
    return config


def sweep_environment(config):
    # Override every original script parameter: inherited shell variables must
    # not silently change the paper configuration.
    return {
        "DURATION_S": "20", "BUF_MB": "256",
        "BATCH1_THREADS": "16", "BATCH1_CORES": "0-15",
        "BATCH2_THREAD_START": "0", "BATCH2_THREAD_END": "16", "BATCH2_CORE_START": "16",
        **{f"BATCH{batch}_{key}": value for batch in (1, 2) for key, value in {
            "NODE": str(config[f"batch{batch}_node"]), "STRIDE": str(config["stride"]),
            "SLEEP_MS": "0", "CHANNEL": str(batch - 1), "PATTERN": "seq", "RW": "read",
        }.items()},
    }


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("dimm", "asic-cxl-1"))
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--restore", type=Path)
    args = parser.parse_args()
    if args.restore and (args.device or args.check or args.output):
        parser.error("Use --restore separately")
    if not args.device and not args.restore:
        parser.error("Choose --device dimm for 9(a), or --device asic-cxl-1 for 9(b)")
    if args.check:
        print(args.device, json.dumps(topology(args.device), sort_keys=True))
        return
    if os.geteuid() != 0:
        parser.error("Use sudo for machine settings and NUMA page verification")
    with open("/run/lock/cxleak-fig3.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.restore:
            with protect_cleanup():
                state_file = restore_file(ROOT, args.restore)
                stop_saved_sweep(state_file)
                restore_state(json.loads(state_file.read_text()))
            print("System settings restored")
            return
        config = topology(args.device)
        for executable in ("make", "gcc", "rdmsr", "wrmsr"):
            if not shutil.which(executable):
                parser.error(f"Missing executable: {executable}")
        out = (args.output or ROOT / "results" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")).resolve()
        out.mkdir(parents=True, exist_ok=False)
        print(f"Results directory: {out}", flush=True)
        state = capture_state()
        (out / "system-state-before.json").write_text(json.dumps(state, indent=2) + "\n")
        parameters = sweep_environment(config)
        metadata = {
            "started_utc": datetime.now(timezone.utc).isoformat(), "hostname": platform.node(),
            "kernel": platform.release(), "devices": [args.device], "snc2": config["snc2"],
            "configuration": config, "parameters": parameters,
            "benchmark_sha256": {str(p.relative_to(ROOT / "benchmark")): hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in (ROOT / "benchmark").rglob("*") if p.is_file()},
            "lscpu": output(["lscpu"]), "gcc": output(["gcc", "--version"]),
        }
        (out / "environment.json").write_text(json.dumps(metadata, indent=2) + "\n")
        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGINT, interrupted)
        started = time.monotonic()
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
                topology(args.device)
                command = ["bash", str(build / "shell_scripts/run_node2_batch2_sweep.sh"), str(out / args.device)]
                (out / "command.json").write_text(json.dumps(command, indent=2) + "\n")
                print(f"Measuring {args.device}: fixed 16 threads, sweep 0–16, 20 seconds/point", flush=True)
                with (out / "sweep.log").open("w") as log:
                    process = subprocess.Popen(command, env={**os.environ, **parameters}, stdout=log,
                                               stderr=subprocess.STDOUT, start_new_session=True)
                    try:
                        identity = process_identity(process.pid)
                        if identity is None or identity["group"] != process.pid:
                            raise RuntimeError("Could not record the sweep process identity")
                        (out / "sweep-process.json").write_text(json.dumps(identity, indent=2) + "\n")
                        process.wait(timeout=1020)
                        if process.returncode:
                            raise subprocess.CalledProcessError(process.returncode, command)
                    finally:
                        with protect_cleanup():
                            try:
                                os.killpg(process.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                            process.wait()
                validate_run(out / args.device, args.device)
            finally:
                with protect_cleanup():
                    restore_state(state)
                    (out / "system-state-restored.json").write_text(json.dumps(capture_state(), indent=2) + "\n")
                    print("Original system settings restored", flush=True)
        plot_device(out / args.device, args.device, out)
        (out / "completed.json").write_text(json.dumps({
            "completed_utc": datetime.now(timezone.utc).isoformat(), "devices": [args.device],
            "elapsed_seconds": time.monotonic() - started,
        }, indent=2) + "\n")
        print(f"Complete: {out}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from exc

