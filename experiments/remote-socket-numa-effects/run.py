"""Measure remote-socket DIMM and ASIC-CXL access on Titan."""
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

from plot import DEVICES, draw_comparison, read_sweep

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
    if not (CPU / "cpu0/node0").exists() or not (CPU / "cpu32/node1").exists():
        raise RuntimeError("Expected non-SNC Titan CPU nodes 0 and 1")
    for cpu in required_cpus:
        socket = (CPU / f"cpu{cpu}/topology/physical_package_id").read_text().strip()
        if socket != ("1" if 32 <= cpu <= 63 else "0"):
            raise RuntimeError(f"CPU {cpu} has an unexpected socket assignment")
    if not list((NODES / "node0").glob("memory[0-9]*")):
        raise RuntimeError("DIMM node 0 has no memory")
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


def run_sweep(build, device, node, latency_core, bw_start, out):
    env = dict(os.environ, **PARAMETERS)
    env.update(LAT_NODE=str(node), BW_NODE=str(node),
               LAT_CORE=str(latency_core), BW_CORE_START=str(bw_start))
    directory = out / device
    command = ["bash", str(build / "shell_scripts/run_bw_threads_sweep.sh"), str(directory)]
    with (out / f"{device}-console.log").open("w") as log:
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
    expected = json.loads((ROOT / "expected_remote_configurations.json").read_text())[device]
    for n in range(32):
        log = (directory / f"logs/bw_{n}.log").read_text()
        configuration = log.split("Starting test...")[0].strip()
        if configuration != expected[str(n)]:
            raise RuntimeError(f"{device}, load {n}: configuration differs from the paper log")
        if "SUMMARY:" not in log:
            raise RuntimeError(f"{device}, load {n}: missing result")
    with (directory / "summary.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    read_sweep(directory / "summary.csv")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=DEVICES,
                        help="Device to measure; run devices separately")
    parser.add_argument("--local-results", type=Path,
                        help="Override the latest completed Figure 3 result for this device")
    parser.add_argument("--output", type=Path, help="New results directory")
    parser.add_argument("--restore", type=Path, help="Restore a saved state file, or latest after a hard interruption")
    parser.add_argument("--check", action="store_true", help="Check the non-SNC Titan device layout")
    args = parser.parse_args()
    if not args.device and not args.restore and not args.check:
        parser.error("--device is required")
    if args.check:
        devices = [DEVICES[args.device]] if args.device else list(DEVICES.values())
        print(f"Titan device layout OK: {titan_topology(devices)}")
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
        devices = [DEVICES[args.device]]
        pci = titan_topology(devices)
        local_results = (args.local_results.resolve() if args.local_results
                         else select_results(ROOT.parent / "fig3_bandwidth-latency", devices=[args.device]))
        print(f"Using Figure 3 result: {local_results}", flush=True)
        local_meta = json.loads((local_results / "environment.json").read_text())
        local_done = json.loads((local_results / "completed.json").read_text())
        if args.device not in local_done["devices"]:
            raise RuntimeError("The local result directory does not contain this Figure 3 device")
        if local_meta["hostname"] != platform.node():
            raise RuntimeError("Figure 3 local results were collected on another host")
        local_parameters = local_meta["parameters"]
        if args.device in local_parameters:
            local_parameters = local_parameters[args.device]
        expected_local = {"dimm": ("32", "1", "0"),
                          "asic-cxl-1": ("32", "1", "2"),
                          "asic-cxl-2": ("0", "33", "4")}[args.device]
        if ((local_parameters["LAT_CORE"], local_parameters["BW_CORE_START"],
             local_parameters.get("LAT_NODE", expected_local[2])) != expected_local
                or local_parameters.get("BW_NODE", expected_local[2]) != expected_local[2]
                or local_parameters["BW_RW"] != "read"
                or local_parameters["LAT_RW"] != "read"
                or local_parameters["DURATION_S"] != "20"
                or local_parameters["BUF_MB"] != "256"
                or local_parameters["BW_SEQ_UNROLL"] != "16"):
            raise RuntimeError("Figure 3 local results used unexpected benchmark parameters")
        local_csv = local_results / args.device / "summary.csv"
        read_sweep(local_csv)
        fig3_expected = json.loads((ROOT / "expected_local_configurations.json").read_text())[args.device]
        for n in range(32):
            local_log = (local_results / args.device / f"logs/bw_{n}.log").read_text()
            if local_log.split("Starting test...")[0].strip() != fig3_expected[str(n)]:
                raise RuntimeError(f"Figure 3 local load {n} differs from the original configuration")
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
            "parameters": {device: {**PARAMETERS, "LAT_NODE": str(node),
                                    "BW_NODE": str(node), "LAT_CORE": str(latency_core),
                                    "BW_CORE_START": str(bw_start)}
                           for device, node, _, latency_core, bw_start in devices},
            "provenance": provenance, "local_figure3_results": str(local_results),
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
                subprocess.run(["wrmsr", "-a", "0x1a4", "0x2f"], check=True)
                active = capture_state()
                if (CPU / "smt/active").read_text().strip() != "0":
                    raise RuntimeError("SMT is still active")
                if any(int(v, 16) != 0x2f for v in active["msr_0x1a4"].values()):
                    raise RuntimeError("Prefetcher MSR verification failed")
                if set(active["governors"].values()) != {"performance"}:
                    raise RuntimeError("Performance governor verification failed")
                (out / "system-state-measuring.json").write_text(json.dumps(active, indent=2) + "\n")
                for device, node, _, latency_core, bw_start in devices:
                    print(f"Measuring {device}, node {node}, loads 0–31, 20 seconds per load", flush=True)
                    run_sweep(build, device, node, latency_core, bw_start, out)
                    print(f"Completed {device}", flush=True)
            finally:
                with protect_cleanup():
                    restore_state(state)
                    (out / "system-state-restored.json").write_text(json.dumps(capture_state(), indent=2) + "\n")
                    print("Original system settings restored", flush=True)
        for device, _, name, _, _ in devices:
            draw_comparison(local_csv, out / device / "summary.csv",
                            out / f"{device}-remote-socket.pdf", device)
        (out / "completed.json").write_text(json.dumps({
            "completed_utc": datetime.now(timezone.utc).isoformat(),
            "elapsed_seconds": time.monotonic() - started,
            "devices": [device for device, *_ in devices],
            "configurations_verified_against_paper_logs": 32 * len(devices),
        }, indent=2) + "\n")
        print(f"Complete: {out}", flush=True)


if __name__ == "__main__":
    main()
