"""Run Figure 4(c,d) prefetcher measurements on Titan."""
import argparse
import csv
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reviewer_common import restore_file, select_results
import platform
import shutil
import signal
import subprocess
import tempfile
import time

from plot import DEVICES, read_sweep, render_device

ROOT = Path(__file__).resolve().parent
CPU = Path("/sys/devices/system/cpu")
NODES = Path("/sys/devices/system/node")
CXL = Path("/sys/bus/cxl/devices")
PARAMETERS = {
    "DURATION_S": "20", "BUF_MB": "256", "LAT_CORE": "32",
    "BW_CORE_START": "1", "BW_THREAD_START": "0", "BW_THREAD_END": "31",
    "LAT_RW": "read", "BW_RW": "read", "LAT_PATTERN": "seq",
    "BW_PATTERN": "seq", "LAT_STRIDE": "64", "BW_STRIDE": "64",
    "LAT_MEM_CHANNEL": "0", "BW_MEM_CHANNEL": "0", "LAT_PERCENTILES": "0",
    "BW_SEQ_UNROLL": "16", "BW_CHASE_LANES": "1",
}
CASES = {
    "write-bw-read-lat-off": ("off", "read", "write"),
    "write-bw-read-lat-on": ("on", "read", "write"),
}


def output(command):
    return subprocess.check_output(command, text=True).strip()


def online_cpus():
    return sorted(int(p.name[3:]) for p in CPU.glob("cpu[0-9]*")
                  if not (p / "online").exists() or (p / "online").read_text().strip() == "1")


def titan_topology(devices):
    required_cpus = {cpu for _, _, _, latency_core, bw_start in devices
                     for cpu in (latency_core, *range(bw_start, bw_start + 31))}
    if not required_cpus <= os.sched_getaffinity(0):
        raise RuntimeError("Required Figure 3 CPUs must be available")
    for cpu in required_cpus:
        socket = (CPU / f"cpu{cpu}/topology/physical_package_id").read_text().strip()
        if socket != ("1" if 32 <= cpu <= 63 else "0"):
            raise RuntimeError(f"CPU {cpu} has an unexpected socket assignment")
    if "dimm" in (device for device, *_ in devices):
        if (NODES / "node0/cpulist").read_text().strip() == "":
            raise RuntimeError("DIMM node 0 has no CPUs")
    cxl_devices = {device: node for device, node, *_ in devices if node != 0}
    block = int(Path("/sys/devices/system/memory/block_size_bytes").read_text(), 16)
    pci_devices = {}
    identities = {"asic-cxl-1": ("0x1344", "0x6400", None),
                  "asic-cxl-2": ("0x1b00", "0xc001", "0x144d")}
    for device, node in cxl_devices.items():
        if (NODES / f"node{node}/cpulist").read_text().strip():
            raise RuntimeError(f"Expected memory-only NUMA node {node}")
        distances = [int(value) for value in (NODES / f"node{node}/distance").read_text().split()]
        expected_socket_node = 1 if device == "asic-cxl-2" else 0
        if distances[expected_socket_node] >= distances[1 - expected_socket_node]:
            raise RuntimeError(f"NUMA node {node} is not nearest to socket {expected_socket_node}")
        blocks = list((NODES / f"node{node}").glob("memory[0-9]*"))
        if not blocks:
            raise RuntimeError(f"NUMA node {node} has no memory blocks")
        address = min(int(p.name[6:]) for p in blocks) * block
        for region in CXL.glob("region[0-9]*"):
            if int((region / "resource").read_text(), 0) != address:
                continue
            if int((region / "interleave_ways").read_text()) != 1:
                continue
            endpoint = (CXL / (region / "target0").read_text().strip()).resolve().parent
            pci = (endpoint / "uport").resolve().parent
            vendor, model, subsystem = identities[device]
            if ((pci / "vendor").read_text().strip() == vendor
                    and (pci / "device").read_text().strip() == model
                    and (subsystem is None or
                         (pci / "subsystem_vendor").read_text().strip() == subsystem)):
                pci_devices[device] = pci.name
                break
        if device not in pci_devices:
            raise RuntimeError(f"Could not verify NUMA node {node} as {device}")
    return pci_devices


def capture_state():
    online = online_cpus()
    return {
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


def run_sweep(build, device, node, latency_core, bw_start, case, out):
    _, latency_op, bandwidth_op = CASES[case]
    env = dict(os.environ, **PARAMETERS)
    env.update(LAT_NODE=str(node), BW_NODE=str(node),
               LAT_CORE=str(latency_core), BW_CORE_START=str(bw_start),
               LAT_RW=latency_op, BW_RW=bandwidth_op)
    directory = out / device / case
    command = ["bash", str(build / "shell_scripts/run_bw_threads_sweep.sh"), str(directory)]
    with (out / f"{device}-{case}-console.log").open("w") as log:
        process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            process.wait()
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, command)
        finally:
            with protect_cleanup():
                # The shell can exit before its benchmark child. Stop the entire
                # owned group before restoring machine settings.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
    expected = json.loads((ROOT / "expected_configurations.json").read_text())[device][case]
    for n in range(32):
        log = (directory / f"logs/bw_{n}.log").read_text()
        configuration = log.split("Starting test...")[0].strip()
        if configuration != expected[str(n)]:
            raise RuntimeError(f"{device}, {case}, load {n}: configuration differs from the paper log")
        if "SUMMARY:" not in log:
            raise RuntimeError(f"{device}, load {n}: missing result")
    with (directory / "summary.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    if [int(r["bw_threads"]) for r in rows] != list(range(32)):
        raise RuntimeError(f"{device}: incomplete sweep")
    read_sweep(directory / "summary.csv")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=(*DEVICES, "all"), default="all",
                        help="Device to measure (default: all)")
    parser.add_argument("--output", type=Path, help="New results directory")
    parser.add_argument("--restore", type=Path, help="Restore a saved state file, or latest after a hard interruption")
    parser.add_argument("--check", action="store_true", help="Check topology without measuring or changing settings")
    args = parser.parse_args()
    if args.check:
        devices = list(DEVICES.values()) if args.device == "all" else [DEVICES[args.device]]
        print(f"Titan topology verified: {titan_topology(devices)}")
        return
    if os.geteuid() != 0:
        parser.error("Run with sudo to configure and restore SMT, prefetchers and governors")
    required_tools = ("rdmsr", "wrmsr") if args.restore else ("gcc", "make", "rdmsr", "wrmsr")
    for tool in required_tools:
        if not shutil.which(tool):
            parser.error(f"Missing executable: {tool}")
    # Prevent overlapping invocations from restoring each other's system state.
    with open("/run/lock/cxleak-fig3.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.restore:
            with protect_cleanup():
                restore_state(json.loads(restore_file(ROOT, args.restore).read_text()))
            print("System settings restored")
            return
        devices = list(DEVICES.values()) if args.device == "all" else [DEVICES[args.device]]
        pci = titan_topology(devices)
        provenance = json.loads((ROOT / "provenance.json").read_text())
        for name, expected in provenance["sha256"].items():
            if hashlib.sha256((ROOT / "benchmark" / name).read_bytes()).hexdigest() != expected:
                raise RuntimeError(f"Bundled source changed: {name}")
        out = (args.output or ROOT / "results" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")).resolve()
        out.mkdir(parents=True, exist_ok=False)
        print(f"Results directory: {out}", flush=True)
        state = capture_state()
        (out / "system-state-before.json").write_text(json.dumps(state, indent=2) + "\n")
        metadata = {
            "started_utc": datetime.now(timezone.utc).isoformat(),
            "hostname": platform.node(), "kernel": platform.release(), "cxl_pci": pci,
            "parameters": {device: {case: {**PARAMETERS, "LAT_NODE": str(node),
                                           "BW_NODE": str(node), "LAT_CORE": str(latency_core),
                                           "BW_CORE_START": str(bw_start), "LAT_RW": CASES[case][1],
                                           "BW_RW": CASES[case][2]}
                                    for case in CASES}
                           for device, node, _, latency_core, bw_start in devices},
            "provenance": provenance,
            "devices": [device for device, *_ in devices],
            "placements": {device: {"memory_node": node, "latency_cpu": latency_core,
                                    "bandwidth_cpu_start": bw_start}
                           for device, node, _, latency_core, bw_start in devices},
            "lscpu": output(["lscpu"]), "gcc": output(["gcc", "--version"]),
        }
        (out / "environment.json").write_text(json.dumps(metadata, indent=2) + "\n")
        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGINT, interrupted)
        started = time.monotonic()
        with tempfile.TemporaryDirectory() as tmp:
            build = Path(tmp) / "benchmark"
            shutil.copytree(ROOT / "benchmark", build)
            with (out / "build.log").open("w") as log:
                subprocess.run(["make", "-C", str(build)], stdout=log, stderr=subprocess.STDOUT, check=True)
            try:
                for path in state["governors"]:
                    Path(path).write_text("performance")
                (CPU / "smt/control").write_text("off")
                if (CPU / "smt/active").read_text().strip() != "0":
                    raise RuntimeError("SMT is still active")
                for phase, msr_value in (("off", "0x2f"), ("on", "0x0")):
                    subprocess.run(["wrmsr", "-a", "0x1a4", msr_value], check=True)
                    active = capture_state()
                    if any(int(v, 16) != int(msr_value, 16)
                           for v in active["msr_0x1a4"].values()):
                        raise RuntimeError(f"Prefetcher {phase} verification failed")
                    if set(active["governors"].values()) != {"performance"}:
                        raise RuntimeError("Performance governor verification failed")
                    (out / f"system-state-prefetch-{phase}.json").write_text(
                        json.dumps(active, indent=2) + "\n")
                    for device, node, _, latency_core, bw_start in devices:
                        for case, (case_phase, _, _) in CASES.items():
                            if case_phase != phase:
                                continue
                            print(f"Measuring {device}, {case}, node {node}, loads 0–31", flush=True)
                            run_sweep(build, device, node, latency_core, bw_start, case, out)
                            print(f"Completed {device}, {case}", flush=True)
            finally:
                with protect_cleanup():
                    restore_state(state)
                    (out / "system-state-restored.json").write_text(json.dumps(capture_state(), indent=2) + "\n")
                    print("Original system settings restored", flush=True)
        for device, *_ in devices:
            render_device(out, device, out)
        (out / "completed.json").write_text(json.dumps({
            "completed_utc": datetime.now(timezone.utc).isoformat(),
            "elapsed_seconds": time.monotonic() - started,
            "devices": [device for device, *_ in devices],
            "configurations_verified_against_paper_logs": 32 * len(CASES) * len(devices),
        }, indent=2) + "\n")
        print(f"Complete: {out}", flush=True)


if __name__ == "__main__":
    main()
