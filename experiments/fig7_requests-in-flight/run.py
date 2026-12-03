"""Run Figure 7 channel and CPU-side contention sweeps on Titan."""
import argparse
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
from plot import read_sweep, render_scope, SCOPES

ROOT = Path(__file__).resolve().parent
CPU = Path("/sys/devices/system/cpu")
NODES = Path("/sys/devices/system/node")
CXL = Path("/sys/bus/cxl/devices")
PARAMETERS = {
    "DURATION_S": "20", "BUF_MB": "256", "LAT_CORE": "32",
    "BW_CORE_START": "1", "BW_THREAD_START": "0", "BW_THREAD_END": "31",
    "LAT_RW": "read", "BW_RW": "read", "LAT_PATTERN": "seq", "BW_PATTERN": "seq",
    "LAT_STRIDE": "128", "BW_STRIDE": "128", "LAT_MEM_CHANNEL": "0",
    "BW_MEM_CHANNEL": "0", "LAT_PERCENTILES": "1", "BW_SEQ_UNROLL": "64",
    "BW_CHASE_LANES": "1", "LAT_NODE": "2", "BW_NODE": "2",
}
CASES = {
    "same-channel": {},
    "cross-channel": {"BW_MEM_CHANNEL": "1"},
    "cross-device": {"LAT_NODE": "3", "LAT_CORE": "0", "LAT_MEM_CHANNEL": "1"},
}


def output(command):
    return subprocess.check_output(command, text=True).strip()


def online_cpus():
    return sorted(int(p.name[3:]) for p in CPU.glob("cpu[0-9]*")
                  if not (p / "online").exists() or (p / "online").read_text().strip() == "1")


def titan_topology(scope):
    if not set(range(33)) <= os.sched_getaffinity(0):
        raise RuntimeError("CPUs 0–32 must be available")
    for cpu in range(33):
        expected_node = 0 if cpu < 32 else 1
        if not (CPU / f"cpu{cpu}/node{expected_node}").exists():
            raise RuntimeError("Expected non-SNC Titan CPU layout")
        if int((CPU / f"cpu{cpu}/topology/physical_package_id").read_text()) != expected_node:
            raise RuntimeError(f"Unexpected socket for CPU {cpu}")
    block = int(Path("/sys/devices/system/memory/block_size_bytes").read_text(), 16)
    found = {}
    for node in ([2] if scope == "channel" else [2, 3]):
        path = NODES / f"node{node}"
        if (path / "cpulist").read_text().strip():
            raise RuntimeError(f"Node {node} must be memory-only")
        distances = [int(x) for x in (path / "distance").read_text().split()]
        if distances[0] >= distances[1]:
            raise RuntimeError(f"Node {node} must be local to socket 0")
        blocks = list(path.glob("memory[0-9]*"))
        if not blocks:
            raise RuntimeError(f"Node {node} has no memory")
        address = min(int(p.name[6:]) for p in blocks) * block
        for region in CXL.glob("region[0-9]*"):
            if int((region / "resource").read_text(), 0) != address:
                continue
            if int((region / "interleave_ways").read_text()) != 1:
                continue
            endpoint = (CXL / (region / "target0").read_text().strip()).resolve().parent
            pci = (endpoint / "uport").resolve().parent
            if ((pci / "vendor").read_text().strip() == "0x1344"
                    and (pci / "device").read_text().strip() == "0x6400"):
                found[str(node)] = pci.name
                break
        if str(node) not in found:
            raise RuntimeError(f"Node {node} is not an ASIC-CXL-1 device")
    if len(set(found.values())) != len(found):
        raise RuntimeError("CPU-side scope requires two distinct ASIC-CXL-1 devices")
    return found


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


def run_sweep(build, case, out, expected):
    parameters = {**PARAMETERS, **CASES[case]}
    directory = out / case
    command = ["bash", str(build / "shell_scripts/run_bw_threads_sweep.sh"), str(directory)]
    with (out / f"{case}-console.log").open("w") as log:
        process = subprocess.Popen(command, env=dict(os.environ, **parameters), stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            process.wait()
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, command)
        finally:
            with protect_cleanup():
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
    for n in range(32):
        log = (directory / f"logs/bw_{n}.log").read_text()
        if log.split("Starting test...")[0].strip() != expected[case][str(n)]:
            raise RuntimeError(f"{case}, load {n}: configuration differs from original paper log")
        if "SUMMARY:" not in log:
            raise RuntimeError(f"{case}, load {n}: missing result")
    read_sweep(directory / "summary.csv")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("channel", "cpu"), help="Figure 7(b) channel or 7(c) CPU-side sweep")
    parser.add_argument("--check", action="store_true", help="Check topology without measuring or changing settings")
    parser.add_argument("--output", type=Path, help="New results directory (default: timestamp under results/)")
    parser.add_argument("--restore", type=Path, help="Restore a saved state file, or latest after a hard interruption")
    args = parser.parse_args()
    if args.check:
        print(f"ASIC-CXL-1 device layout verified: {titan_topology(args.scope)}")
        return
    if not args.restore and not args.scope:
        parser.error("Choose --scope channel or --scope cpu; Figure 7(a) uses plot.py --scope device")
    if os.geteuid() != 0:
        parser.error("Run with sudo to configure and restore SMT, prefetchers and governors")
    for tool in (("rdmsr", "wrmsr") if args.restore else ("gcc", "make", "rdmsr", "wrmsr")):
        if not shutil.which(tool):
            parser.error(f"Missing executable: {tool}")
    with open("/run/lock/cxleak-fig3.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.restore:
            with protect_cleanup():
                restore_state(json.loads(restore_file(ROOT, args.restore).read_text()))
            print("System settings restored")
            return
        pci = titan_topology(args.scope)
        cases = SCOPES[args.scope][2]
        provenance = json.loads((ROOT / "provenance.json").read_text())
        for name, digest in provenance["sha256"].items():
            if hashlib.sha256((ROOT / "benchmark" / name).read_bytes()).hexdigest() != digest:
                raise RuntimeError(f"Bundled source changed: {name}")
        expected = json.loads((ROOT / "expected_configurations.json").read_text())
        out = (args.output or ROOT / "results" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")).resolve()
        out.mkdir(parents=True, exist_ok=False)
        print(f"Results directory: {out}", flush=True)
        state = capture_state()
        (out / "system-state-before.json").write_text(json.dumps(state, indent=2) + "\n")
        metadata = {
            "started_utc": datetime.now(timezone.utc).isoformat(),
            "hostname": platform.node(), "kernel": platform.release(), "cxl_pci": pci,
            "scopes": [args.scope], "devices": ["asic-cxl-1"],
            "parameters": {case: {**PARAMETERS, **CASES[case]} for case in cases},
            "provenance": provenance, "lscpu": output(["lscpu"]),
            "gcc": output(["gcc", "--version"]),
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
                active = capture_state()
                if (CPU / "smt/active").read_text().strip() != "0":
                    raise RuntimeError("SMT is still active")
                if any(int(v, 16) != 0x2f for v in active["msr_0x1a4"].values()):
                    raise RuntimeError("Prefetcher MSR verification failed")
                if set(active["governors"].values()) != {"performance"}:
                    raise RuntimeError("Performance governor verification failed")
                (out / "system-state-measuring.json").write_text(json.dumps(active, indent=2) + "\n")
                for case in cases:
                    print(f"Measuring {case}, loads 0–31, 20 seconds per load", flush=True)
                    run_sweep(build, case, out, expected)
                    print(f"Completed {case}", flush=True)
            finally:
                with protect_cleanup():
                    restore_state(state)
                    (out / "system-state-restored.json").write_text(json.dumps(capture_state(), indent=2) + "\n")
                    print("Original system settings restored", flush=True)
        render_scope(args.scope, {case: out for case in cases}, out)
        (out / "completed.json").write_text(json.dumps({
            "completed_utc": datetime.now(timezone.utc).isoformat(),
            "elapsed_seconds": time.monotonic() - started, "scopes": [args.scope],
            "devices": ["asic-cxl-1"],
            "configurations_verified_against_paper_logs": 32 * len(cases),
        }, indent=2) + "\n")
        print(f"Complete: {out}", flush=True)


if __name__ == "__main__":
    main()
