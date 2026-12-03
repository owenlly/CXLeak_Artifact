"""Measure DIMM latency under CXL read or write traffic from two sockets."""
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

from plot import draw

ROOT = Path(__file__).resolve().parent
CPU = Path("/sys/devices/system/cpu")
NODES = Path("/sys/devices/system/node")
CXL = Path("/sys/bus/cxl/devices")
EVENTS = ("unc_cxlcm_rxc_pack_buf_inserts.mem_req",
          "unc_m_rpq_inserts.pch0", "unc_m_rpq_inserts.pch1")
LOADS = (0, 4, 8, 16, 31)
PARAMETERS = {
    "DURATION_S": "20", "BUF_MB": "256", "LAT_NODE": "0", "BW_NODE": "2",
    "BW_CORE_START": "1", "LAT_RW": "read", "BW_RW": "write",
    "LAT_PATTERN": "seq", "BW_PATTERN": "seq", "LAT_STRIDE": "64", "BW_STRIDE": "128",
    "LAT_MEM_CHANNEL": "0", "BW_MEM_CHANNEL": "0", "LAT_PERCENTILES": "1",
    "BW_SEQ_UNROLL": "64", "BW_CHASE_LANES": "1",
}
FIELDS = ("placement", "latency_cpu", "bw_threads", "latency_ns",
          "latency_p99_ns", "bandwidth_MBps", "cxl_rx_mem_req",
          "imc_rpq_pch0", "imc_rpq_pch1")


def output(command):
    return subprocess.check_output(command, text=True).strip()


def online_cpus():
    return sorted(int(p.name[3:]) for p in CPU.glob("cpu[0-9]*")
                  if not (p / "online").exists() or (p / "online").read_text().strip() == "1")


def topology():
    if not set(range(33)) <= os.sched_getaffinity(0):
        raise RuntimeError("CPUs 0–32 must be available")
    if (CPU / "cpu0/node0").exists() is False or (CPU / "cpu32/node1").exists() is False:
        raise RuntimeError("Expected non-SNC Titan CPU and NUMA layout")
    if not list((NODES / "node0").glob("memory[0-9]*")):
        raise RuntimeError("DIMM node 0 is unavailable")
    node = NODES / "node2"
    if (node / "cpulist").read_text().strip():
        raise RuntimeError("CXL node 2 is not memory-only")
    distances = [int(x) for x in (node / "distance").read_text().split()]
    if distances[0] >= distances[1]:
        raise RuntimeError("CXL node 2 is not local to socket 0")
    block = int(Path("/sys/devices/system/memory/block_size_bytes").read_text(), 16)
    blocks = list(node.glob("memory[0-9]*"))
    if not blocks:
        raise RuntimeError("CXL node 2 has no memory blocks")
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
            return pci.name
    raise RuntimeError("CXL node 2 does not match ASIC-CXL-1")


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
    originally_online = set(state["online_cpus"])
    for cpu in sorted(originally_online - set(online_cpus())):
        try:
            (CPU / f"cpu{cpu}/online").write_text("1")
        except OSError as exc:
            errors.append(str(exc))
    for cpu in online_cpus():
        if cpu not in originally_online:
            try:
                (CPU / f"cpu{cpu}/online").write_text("0")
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
    handlers = {sig: signal.signal(sig, signal.SIG_IGN)
                for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


def read_perf(path):
    counts = {}
    with path.open(newline="") as stream:
        for row in csv.reader(stream):
            if len(row) > 2 and row[2] in EVENTS:
                counts[row[2]] = int(row[0].replace(",", ""))
    if set(counts) != set(EVENTS):
        raise RuntimeError(f"Missing PMU counts in {path}: {counts}")
    return counts


def one_point(build, out, placement, latency_cpu, load, expected, parameters):
    directory = out / placement / f"load_{load}"
    directory.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, **parameters)
    env.update(LAT_CORE=str(latency_cpu), BW_THREAD_START=str(load), BW_THREAD_END=str(load))
    perf_file = out / placement / f"load_{load}-perf.csv"
    command = ["perf", "stat", "-a", "-x,", "-o", str(perf_file),
               "-e", ",".join(EVENTS), "bash",
               str(build / "shell_scripts/run_bw_threads_sweep.sh"), str(directory)]
    console = out / placement / f"load_{load}-console.log"
    with console.open("w") as log:
        process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT,
                                   start_new_session=True)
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
    benchmark_log = (directory / "logs" / f"bw_{load}.log").read_text()
    configuration = benchmark_log.split("Starting test...")[0].strip()
    if configuration != expected:
        raise RuntimeError(f"{placement}, load {load}: configuration differs from paper")
    with (directory / "summary.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != 1 or int(rows[0]["bw_threads"]) != load:
        raise RuntimeError(f"{placement}, load {load}: missing measurement")
    counts = read_perf(perf_file)
    row = rows[0]
    return dict(placement=placement, latency_cpu=latency_cpu, bw_threads=load,
                latency_ns=row["latency_ns"], latency_p99_ns=row["latency_p99_ns"],
                bandwidth_MBps=row["bandwidth_MBps"],
                cxl_rx_mem_req=counts[EVENTS[0]], imc_rpq_pch0=counts[EVENTS[1]],
                imc_rpq_pch1=counts[EVENTS[2]])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="New results directory")
    parser.add_argument("--bw-mode", choices=("read", "write"), default="write",
                        help="CXL bandwidth access mode (default: write)")
    parser.add_argument("--restore", type=Path, help="Restore a saved state file, or latest after a hard interruption")
    parser.add_argument("--check", action="store_true", help="Check topology without measuring")
    args = parser.parse_args()
    if os.geteuid() != 0 and not args.check:
        parser.error("Run with sudo to configure and restore the host")
    if args.check:
        print(f"ASIC-CXL-1 PCI device: {topology()}")
        return
    for tool in (("rdmsr", "wrmsr") if args.restore else
                 ("gcc", "make", "perf", "rdmsr", "wrmsr")):
        if not shutil.which(tool):
            parser.error(f"Missing executable: {tool}")
    with open("/run/lock/cxleak-fig3.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.restore:
            with protect_cleanup():
                restore_state(json.loads(restore_file(ROOT, args.restore).read_text()))
            print("System settings restored")
            return
        pci = topology()
        provenance = json.loads((ROOT / "provenance.json").read_text())
        for name, digest in provenance["sha256"].items():
            if hashlib.sha256((ROOT / "benchmark" / name).read_bytes()).hexdigest() != digest:
                raise RuntimeError(f"Bundled source changed: {name}")
        out = (args.output or ROOT / "results" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")).resolve()
        out.mkdir(parents=True, exist_ok=False)
        print(f"Results directory: {out}", flush=True)
        state = capture_state()
        (out / "system-state-before.json").write_text(json.dumps(state, indent=2) + "\n")
        parameters = {**PARAMETERS, "BW_RW": args.bw_mode}
        (out / "environment.json").write_text(json.dumps({
            "started_utc": datetime.now(timezone.utc).isoformat(),
            "hostname": platform.node(), "kernel": platform.release(),
            "asic_cxl_1_pci": pci, "parameters": parameters,
            "placements": {"same-socket": 0, "remote-socket": 32},
            "loads": LOADS, "events": EVENTS, "provenance": provenance,
            "lscpu": output(["lscpu"]),
        }, indent=2) + "\n")
        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGINT, interrupted)
        started = time.monotonic()
        expected = json.loads((ROOT / f"expected_{args.bw_mode}_configurations.json").read_text())
        with tempfile.TemporaryDirectory() as temp:
            build = Path(temp) / "benchmark"
            shutil.copytree(ROOT / "benchmark", build)
            with (out / "build.log").open("w") as log:
                subprocess.run(["make", "-C", str(build)], stdout=log,
                               stderr=subprocess.STDOUT, check=True)
            try:
                for path in state["governors"]:
                    Path(path).write_text("performance")
                (CPU / "smt/control").write_text("off")
                subprocess.run(["wrmsr", "-a", "0x1a4", "0x2f"], check=True)
                active = capture_state()
                if ((CPU / "smt/active").read_text().strip() != "0"
                        or any(int(v, 16) != 0x2f for v in active["msr_0x1a4"].values())
                        or set(active["governors"].values()) != {"performance"}):
                    raise RuntimeError("Measurement settings could not be verified")
                (out / "system-state-measuring.json").write_text(json.dumps(active, indent=2) + "\n")
                with (out / "summary.csv").open("w", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=FIELDS)
                    writer.writeheader()
                    for placement, latency_cpu in (("same-socket", 0), ("remote-socket", 32)):
                        for load in LOADS:
                            config = expected[str(load)]
                            if latency_cpu == 32:
                                config = config.replace("Latency core       : 0", "Latency core       : 32", 1)
                            print(f"Measuring {placement}, CXL {args.bw_mode} threads {load}", flush=True)
                            row = one_point(build, out, placement, latency_cpu, load, config, parameters)
                            writer.writerow(row)
                            stream.flush()
                            print(f"  DIMM latency {row['latency_ns']} ns", flush=True)
            finally:
                with protect_cleanup():
                    restore_state(state)
                    (out / "system-state-restored.json").write_text(json.dumps(capture_state(), indent=2) + "\n")
                    print("Original system settings restored", flush=True)
        draw(out / "summary.csv", out / "cross_device_interference.pdf", args.bw_mode)
        (out / "completed.json").write_text(json.dumps({
            "completed_utc": datetime.now(timezone.utc).isoformat(),
            "elapsed_seconds": time.monotonic() - started,
            "measurements": 2 * len(LOADS),
        }, indent=2) + "\n")
        print(f"Complete: {out}", flush=True)


if __name__ == "__main__":
    main()
