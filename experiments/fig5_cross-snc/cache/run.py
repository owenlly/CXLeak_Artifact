"""Measure pointer-chase latency across working-set sizes on Titan."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import sys
import shutil
import subprocess
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from reviewer_common import run_name
from plot import plot_results

ROOT = Path(__file__).resolve().parent
BENCHMARK = ROOT / "benchmark"
CPU = Path("/sys/devices/system/cpu")
NODES = Path("/sys/devices/system/node")
CXL = Path("/sys/bus/cxl/devices")
FIELDS = ("size_mib", "cpu", "node", "anon_huge_mib", "latency_ns",
          "latency_min_ns", "latency_max_ns", "steps_per_rep")


def cpu_node(cpu):
    nodes = list((CPU / f"cpu{cpu}").glob("node[0-9]*"))
    if len(nodes) != 1:
        raise RuntimeError(f"CPU {cpu} does not have one NUMA node")
    return int(nodes[0].name[4:])


def llc_mib(cpu):
    # SNC2 may expose two 80 MiB L3 instances in one 160 MiB socket.
    socket = (CPU / f"cpu{cpu}/topology/physical_package_id").read_text().strip()
    caches = {}
    for core in range(64):
        core_path = CPU / f"cpu{core}"
        if (core_path / "topology/physical_package_id").read_text().strip() != socket:
            continue
        for index in (core_path / "cache").glob("index[0-9]*"):
            if ((index / "level").read_text().strip() != "3"
                    or (index / "type").read_text().strip() != "Unified"):
                continue
            shared = (index / "shared_cpu_list").read_text().strip()
            size = (index / "size").read_text().strip().upper()
            if size.endswith("K"):
                caches[shared] = int(size[:-1]) / 1024
            elif size.endswith("M"):
                caches[shared] = float(size[:-1])
            else:
                raise RuntimeError(f"Unrecognized LLC size: {size}")
    if not caches:
        raise RuntimeError(f"CPU {cpu} has no unified L3 cache in sysfs")
    return sum(caches.values())


def cxl2_node():
    block_size = int(Path("/sys/devices/system/memory/block_size_bytes").read_text(), 16)
    matches = []
    for node_path in NODES.glob("node[0-9]*"):
        if (node_path / "cpulist").read_text().strip():
            continue
        blocks = list(node_path.glob("memory[0-9]*"))
        if not blocks:
            continue
        address = min(int(p.name[6:]) for p in blocks) * block_size
        for region in CXL.glob("region[0-9]*"):
            if int((region / "resource").read_text(), 0) != address:
                continue
            if int((region / "interleave_ways").read_text()) != 1:
                continue
            endpoint = (CXL / (region / "target0").read_text().strip()).resolve().parent
            pci = (endpoint / "uport").resolve().parent
            if ((pci / "vendor").read_text().strip() == "0x1b00"
                    and (pci / "device").read_text().strip() == "0xc001"
                    and (pci / "subsystem_vendor").read_text().strip() == "0x144d"):
                matches.append((int(node_path.name[4:]), pci.name))
    if len(matches) != 1:
        raise RuntimeError(f"Expected one ASIC-CXL-2 NUMA node, found {matches}")
    return matches[0]


def topology(cpu, devices):
    if cpu not in os.sched_getaffinity(0):
        raise RuntimeError(f"CPU {cpu} is not available to this process")
    socket = int((CPU / f"cpu{cpu}/topology/physical_package_id").read_text())
    local_node = cpu_node(cpu)
    if not list((NODES / f"node{local_node}").glob("memory[0-9]*")):
        raise RuntimeError(f"CPU {cpu}'s NUMA node {local_node} has no DIMM memory")
    placement = {"dimm": {"node": local_node, "pci": None}}
    if "asic-cxl-2" in devices:
        cxl_node, pci = cxl2_node()
        if socket != 1:
            raise RuntimeError("ASIC-CXL-2 is attached to socket 1; use a socket-1 CPU such as 32")
        distances = [int(x) for x in (NODES / f"node{cxl_node}/distance").read_text().split()]
        if distances[local_node] >= distances[cpu_node(0)]:
            raise RuntimeError(f"CXL node {cxl_node} is not local to CPU {cpu}")
        placement["asic-cxl-2"] = {"node": cxl_node, "pci": pci}
    snc2 = (cpu_node(32) != cpu_node(48)
            and all(cpu_node(n) == cpu_node(32) for n in range(32, 48))
            and all(cpu_node(n) == cpu_node(48) for n in range(48, 64)))
    return {"cpu": cpu, "socket": socket, "cpu_node": local_node,
            "llc_mib": llc_mib(cpu), "placement": placement,
            "snc2": snc2}


def default_sizes(llc):
    fractions = (1/16, 1/8, 1/4, 1/2, 3/4, 7/8, 15/16,
                 1, 17/16, 9/8, 5/4, 3/2, 2)
    return sorted({1, 2, 4, 8, *(max(1, round(llc * fraction)) for fraction in fractions)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("dimm", "asic-cxl-2", "all"), default="all")
    parser.add_argument("--cpu", type=int, default=32, help="Core for the chase (default: 32, local to ASIC-CXL-2)")
    parser.add_argument("--sizes-mib", help="Comma-separated working-set sizes; default surrounds the LLC size")
    parser.add_argument("--trials", type=int, default=3, help="Independent trials per size (default: 3)")
    parser.add_argument("--output", type=Path, help="Fresh result directory")
    parser.add_argument("--check", action="store_true", help="Show placement and LLC size without measuring")
    topology_group = parser.add_mutually_exclusive_group()
    topology_group.add_argument("--require-non-snc", action="store_true", help="Stop if SNC2 is active")
    topology_group.add_argument("--require-snc2", action="store_true", help="Stop unless socket 1 has two SNC domains")
    args = parser.parse_args()
    devices = ["dimm", "asic-cxl-2"] if args.device == "all" else [args.device]
    try:
        info = topology(args.cpu, devices)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    if args.require_snc2 and not info["snc2"]:
        parser.error("SNC2 is not active on socket 1; enable it in BIOS before this run")
    if args.require_non_snc and info["snc2"]:
        parser.error("SNC2 is active; disable it in BIOS for the non-SNC baseline")
    if args.check:
        print(json.dumps(info, indent=2))
        return
    if not shutil.which("make") or not shutil.which("gcc"):
        parser.error("make and GCC are required")
    if args.trials < 1 or args.trials > 10:
        parser.error("--trials must be between 1 and 10")
    if args.sizes_mib:
        try:
            sizes = sorted({int(x) for x in args.sizes_mib.split(",")})
        except ValueError:
            parser.error("--sizes-mib must be comma-separated integers")
        if not sizes or sizes[0] <= 0:
            parser.error("--sizes-mib values must be positive")
    else:
        sizes = default_sizes(info["llc_mib"])
    out = (args.output or ROOT / "results" / run_name(args)).resolve()
    out.mkdir(parents=True, exist_ok=False)
    print(f"Results directory: {out}", flush=True)
    metadata = {**info, "hostname": platform.node(), "kernel": platform.release(),
                "started_utc": datetime.now(timezone.utc).isoformat(),
                "sizes_mib": sizes, "devices": devices, "trials_per_size": args.trials,
                "governor": (CPU / f"cpu{args.cpu}/cpufreq/scaling_governor").read_text().strip(),
                "smt": (CPU / "smt/control").read_text().strip(),
                "transparent_hugepages": Path("/sys/kernel/mm/transparent_hugepage/enabled").read_text().strip(),
                "source_sha256": hashlib.sha256((BENCHMARK / "pointer_chase.c").read_bytes()).hexdigest()}
    (out / "environment.json").write_text(json.dumps(metadata, indent=2) + "\n")
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as temp:
        build = Path(temp) / "benchmark"
        shutil.copytree(BENCHMARK, build)
        with (out / "build.log").open("w") as log:
            subprocess.run(["make", "-C", str(build)], stdout=log, stderr=subprocess.STDOUT, check=True)
        for device in devices:
            node = info["placement"][device]["node"]
            directory = out / device
            (directory / "logs").mkdir(parents=True)
            with (directory / "summary.csv").open("w", newline="") as stream, \
                 (directory / "raw_trials.csv").open("w", newline="") as raw_stream:
                writer = csv.DictWriter(stream, fieldnames=(*FIELDS, "trial_count"))
                raw_writer = csv.DictWriter(raw_stream, fieldnames=("trial", *FIELDS))
                writer.writeheader()
                raw_writer.writeheader()
                for size in sizes:
                    trials = []
                    for trial in range(1, args.trials + 1):
                        command = [str(build / "pointer_chase"), "--cpu", str(args.cpu),
                                   "--node", str(node), "--size-mib", str(size)]
                        result = subprocess.run(command, text=True, capture_output=True)
                        (directory / "logs" / f"size_{size}_trial_{trial}.log").write_text(
                            result.stdout + result.stderr)
                        if result.returncode:
                            raise RuntimeError(f"{device}, {size} MiB trial {trial} failed; see its log")
                        rows = list(csv.DictReader(io.StringIO(result.stdout)))
                        if len(rows) != 1 or set(rows[0]) != set(FIELDS):
                            raise RuntimeError(f"{device}, {size} MiB trial {trial} returned invalid CSV")
                        row = rows[0]
                        if (int(row["size_mib"]) != size or int(row["cpu"]) != args.cpu
                                or int(row["node"]) != node or float(row["latency_ns"]) <= 0):
                            raise RuntimeError(f"{device}, {size} MiB trial {trial} returned invalid placement or latency")
                        raw_writer.writerow({"trial": trial, **row})
                        trials.append(row)
                    row = sorted(trials, key=lambda item: float(item["latency_ns"]))[len(trials) // 2]
                    writer.writerow({**row, "trial_count": args.trials})
                    stream.flush()
                    raw_stream.flush()
                    print(f"{device}: {size} MiB -> {row['latency_ns']} ns/load", flush=True)
    plot_results(out, out, devices, info["llc_mib"])
    (out / "completed.json").write_text(json.dumps({
        "completed_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": time.monotonic() - started,
        "devices": devices, "sizes_mib": sizes, "trials_per_size": args.trials,
    }, indent=2) + "\n")
    print(f"Complete: {out}", flush=True)


if __name__ == "__main__":
    main()
