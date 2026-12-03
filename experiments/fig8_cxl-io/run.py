"""Run the Figure 8 BAR-read traffic and latency experiments on Titan."""
import argparse
import csv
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
from plot import read_summary, render_scope, SCOPES, COUNTERS

ROOT = Path(__file__).resolve().parent
CPU = Path("/sys/devices/system/cpu")
NODES = Path("/sys/devices/system/node")
CXL = Path("/sys/bus/cxl/devices")
PARAMETERS = {
    "BDF": "0000:16:00.0", "BW_NODE": "2", "BW_CORE_START": "1",
    "BW_THREAD_START": "0", "BW_THREAD_END": "31", "BW_STRIDE": "64",
    "BW_RW": "read", "BW_PATTERN": "seq", "BUF_MB": "256",
    "PERF_USE_SUDO": "0", "USE_SUDO": "0", "PERF_BIN": "perf", "PERF_FIELD_SEP": ";",
}
SCRIPTS = {"traffic": "run_cxl_io_perf_sweep.sh", "latency": "run_bw_threads_sweep_latency.sh"}


def output(command):
    return subprocess.check_output(command, text=True).strip()


def online_cpus():
    return sorted(int(p.name[3:]) for p in CPU.glob("cpu[0-9]*")
                  if not (p / "online").exists() or (p / "online").read_text().strip() == "1")


def titan_topology():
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
    for node in [2]:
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
    if found["2"] != "0000:16:00.0":
        raise RuntimeError("Expected node 2 at the paper's PCI address 0000:16:00.0")
    bar = Path("/sys/bus/pci/devices") / found["2"] / "resource0"
    if bar.stat().st_size < 4:
        raise RuntimeError("ASIC-CXL-1 BAR0 is unavailable")
    for event in COUNTERS:
        if event not in output(["perf", "list", event]):
            raise RuntimeError(f"Missing perf event: {event}")
    return {"node": 2, "pci": found["2"], "bar0_bytes": bar.stat().st_size}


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


def run_scope(build, scope, out, expected):
    directory = out / scope
    command = ["bash", str(build / SCRIPTS[scope]), str(directory)]
    env = dict(os.environ, **PARAMETERS, LAT_CORE="0" if scope == "traffic" else "32",
               COUNTERS_FILE=str(build / "perf_counters"), LC_ALL="C", LANG="C")
    with (out / f"{scope}-console.log").open("w") as log:
        process = subprocess.Popen(command, env=env, stdout=log,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            process.wait(timeout=1800)
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode, command)
        finally:
            with protect_cleanup():
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
    rows = read_summary(directory / "summary.csv", scope)
    for row in rows:
        if scope == "traffic":
            log = directory / "logs" / f"bar_lat_{row['lat_duration_s']}s__{row['counter']}.stdout.log"
            key = row["lat_duration_s"]
            perf_log = log.with_name(log.name.replace(".stdout.log", ".stderr.log"))
            with perf_log.open(newline="") as stream:
                samples = [fields for fields in csv.reader(stream, delimiter=";")
                           if len(fields) >= 5 and fields[2] == row["counter"]]
            if len(samples) != 1 or float(samples[0][4]) < 99.9:
                raise RuntimeError(f"{perf_log}: missing or multiplexed counter")
        else:
            key = row["bw_threads"]
            log = directory / "logs" / f"bar_bw_{key}.log"
        text = log.read_text()
        if text.split("=== Results ===")[0].strip() != expected[scope][key]:
            raise RuntimeError(f"{log}: configuration differs from the original paper log")
        if "=== Results ===" not in text:
            raise RuntimeError(f"{log}: missing benchmark result")
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=(*SCOPES, "all"), help="traffic for 8(a), latency for 8(b)")
    parser.add_argument("--check", action="store_true", help="Check topology, BAR0 presence, and perf event names without measuring")
    parser.add_argument("--output", type=Path, help="New results directory (default: timestamp under results/)")
    parser.add_argument("--restore", type=Path, help="Restore a saved state file, or latest after a hard interruption")
    args = parser.parse_args()
    if args.check:
        print(f"Figure 8 hardware and perf events verified: {titan_topology()}")
        return
    if not args.restore and not args.scope:
        parser.error("Choose --scope traffic or --scope latency")
    if os.geteuid() != 0:
        parser.error("Run with sudo for BAR/PMC access and system configuration")
    for tool in (("rdmsr", "wrmsr") if args.restore else ("gcc", "make", "rdmsr", "wrmsr", "perf")):
        if not shutil.which(tool):
            parser.error(f"Missing executable: {tool}")
    with open("/run/lock/cxleak-fig3.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.restore:
            with protect_cleanup():
                restore_state(json.loads(restore_file(ROOT, args.restore).read_text()))
            print("System settings restored")
            return
        topology = titan_topology()
        scopes = list(SCOPES) if args.scope == "all" else [args.scope]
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
            "started_utc": datetime.now(timezone.utc).isoformat(), "hostname": platform.node(),
            "kernel": platform.release(), "topology": topology, "scopes": scopes,
            "devices": ["asic-cxl-1"], "parameters": PARAMETERS,
            "traffic": {"lat_core": 0, "durations_s": [0, 5, 10, 15, 20], "counters": COUNTERS, "perf_scope": "-a"},
            "latency": {"lat_core": 32, "lat_duration_s": 10, "bw_duration_s": 20},
            "provenance": provenance, "lscpu": output(["lscpu"]),
            "gcc": output(["gcc", "--version"]), "perf": output(["perf", "version"]),
        }
        (out / "environment.json").write_text(json.dumps(metadata, indent=2) + "\n")
        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGINT, interrupted)
        started = time.monotonic()
        verified = 0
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
                for scope in scopes:
                    print(f"Measuring {scope}", flush=True)
                    verified += run_scope(build, scope, out, expected)
                    print(f"Completed {scope}", flush=True)
            finally:
                with protect_cleanup():
                    restore_state(state)
                    (out / "system-state-restored.json").write_text(json.dumps(capture_state(), indent=2) + "\n")
                    print("Original system settings restored", flush=True)
        for scope in scopes:
            render_scope(scope, out, out)
        (out / "completed.json").write_text(json.dumps({
            "completed_utc": datetime.now(timezone.utc).isoformat(),
            "elapsed_seconds": time.monotonic() - started, "scopes": scopes,
            "devices": ["asic-cxl-1"], "configurations_verified_against_paper_logs": verified,
        }, indent=2) + "\n")
        print(f"Complete: {out}", flush=True)


if __name__ == "__main__":
    main()


