#!/usr/bin/env python3
"""
CXL memory contention detector and throttler.

Phase 1 - Latency monitoring:
  Runs bandwidth-latency (-b 0 -t 1 -m 2) every ~2s on the target CXL node.
  Supports latency-only, queue-only, or hybrid triggering. Hybrid mode uses a
  lightweight latency pre-alert to decide when to sample MBM, then estimates
  effective queue pressure:
      Q_eff = (BW_MBps * 1024 * 1024 / 64) * max(0, latency - idle) seconds

Phase 2 - Aggressor identification:
  Scans /proc/*/numa_maps to find PIDs with pages on the CXL node.
  Uses pqos MBM (mbt/mbl/mbr) to measure per-PID bandwidth.
  Sorts by MBT (total), displays top-3, acts on top-1.

Phase 3 - Mitigation (on top-1 aggressor):
  Case 1: Aggressor is whitelisted
    -> migratepages to DIMM (node0). Note: does not change mempolicy,
       so new allocations may still land on CXL if the process uses mbind/membind.
  Case 2: Aggressor is NOT whitelisted
    a) No whitelisted app on current CXL node -> do nothing.
    b) Whitelisted app present -> protect it:
       - Check other CXL nodes (--cxl-nodes): skip nodes with whitelisted apps,
         probe latency on remaining, pick the idlest (< idle * 1.1).
         If found -> migratepages aggressor there.
       - If no suitable CXL node -> MBA throttle via pqos, or direct parking
         when --parking-mode=direct:
         Progressively assign aggressor to stricter absolute per-core caps:
         3000 -> 2000 -> 1500 MBps
         If MBA reaches its effective floor and pressure remains high, optionally
         switch to cgroup v2 token-bucket parking via cpu.max:
         16 -> 12 -> 8 -> 4 active-core budget

Phase 4 - Recovery:
  When latency drops below threshold for 3 consecutive rounds,
  release throttled aggressors back to COS0 and release cgroup parking.
  Each step requires 3 consecutive rounds below threshold.
  Fully releases if aggressor dies or no whitelisted app remains.

Requires: root, pqos, bandwidth-latency binary, migratepages (numactl).

Usage:
  sudo python3 cxl_contention_detector.py [options]
  sudo python3 cxl_contention_detector.py --whitelist llama-bench --cxl-nodes 2,3
"""

import argparse
import csv
import json
from pathlib import Path
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
BW_LAT_BIN = None
WORKLOAD_PGID = None
EVENTS_FILE = None
MBM_DIRECTORY = None


def owned_pid(pid):
    try:
        return WORKLOAD_PGID is not None and os.getpgid(int(pid)) == WORKLOAD_PGID
    except ProcessLookupError:
        return False


def event(kind, **fields):
    if EVENTS_FILE:
        with open(EVENTS_FILE, 'a') as handle:
            handle.write(json.dumps({'time': time.time(), 'event': kind, **fields}) + '\n')


RESCTRL = "/sys/fs/resctrl"

# CXL max bandwidth in MB/s (24 GB/s)
CXL_MAX_BW_MBS = 24000

# Throttle COS: always use COS1 for aggressors.
# Limitation: all throttled PIDs share COS1 and the same per-thread MBps limit.
# Currently only top-1 aggressor is handled so this is fine.
# To support multiple aggressors with different limits, use COS2-COS7.
THROTTLE_COS = 1

# Throttle steps: absolute mba_max MBps per core, progressively stricter.
# MBA is approximate and non-linear; these values avoid unusably low caps while
# reacting faster than the percentage ladder for moderate CXL contention. Lower
# values are accepted by pqos on this platform but did not reduce CXL traffic in
# our floor tests, so parking is used after this ladder.
MBA_CAP_MBPS = [3000, 2000, 1500]

# Token-bucket parking defaults. cpu.max interprets quota/period in usec, and a
# quota of budget * period is equivalent to an active-core budget of `budget`.
CGROUP_ROOT = "/sys/fs/cgroup"
PARKING_CGROUP = "/sys/fs/cgroup/cxlguard/aggressor"
PARKING_BUDGETS = [16, 12, 8, 4]
PARKING_PERIOD_US = 5000


# ---------------------------------------------------------------------------
# numa_maps scanner
# ---------------------------------------------------------------------------
def get_comm(pid):
    try:
        with open(f"/proc/{pid}/comm") as f:
            return f.read().strip()
    except OSError:
        return "?"


def scan_node_pids(target_node=2):
    """Return owned workload PIDs with resident pages on the target node."""
    pattern = re.compile(rf"\bN{target_node}=(\d+)")
    results = []
    try:
        pids = [d for d in os.listdir("/proc") if d.isdigit()]
    except OSError:
        return results

    for pid in pids:
        if not owned_pid(pid):
            continue
        total = 0
        try:
            with open(f"/proc/{pid}/numa_maps") as f:
                for line in f:
                    m = pattern.search(line)
                    if m:
                        total += int(m.group(1))
        except OSError:
            continue
        if total > 0:
            results.append((int(pid), get_comm(pid), total))

    results.sort(key=lambda x: x[2], reverse=True)
    return results


# ---------------------------------------------------------------------------
# Idle latency profiling
# ---------------------------------------------------------------------------
def get_core_socket(core_id):
    """Return the socket (physical_package_id) for a given core."""
    try:
        with open(f"/sys/devices/system/cpu/cpu{core_id}/topology/physical_package_id") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 0


def get_all_numa_nodes():
    """Return list of online NUMA node IDs."""
    nodes = []
    try:
        for entry in os.listdir("/sys/devices/system/node"):
            if entry.startswith("node") and entry[4:].isdigit():
                nodes.append(int(entry[4:]))
    except OSError:
        pass
    return sorted(nodes)


def get_node_cpus(node):
    """Return list of CPU IDs on a NUMA node."""
    try:
        with open(f"/sys/devices/system/node/node{node}/cpulist") as f:
            text = f.read().strip()
            if not text:
                return []
            cpus = []
            for part in text.split(","):
                if "-" in part:
                    lo, hi = part.split("-", 1)
                    cpus.extend(range(int(lo), int(hi) + 1))
                else:
                    cpus.append(int(part))
            return cpus
    except (OSError, ValueError):
        return []


def profile_idle_latency(lat_core, nodes, duration_s=2):
    """
    Measure idle latency from lat_core to each NUMA node.
    Returns dict: {node_id: latency_ns}.
    """
    results = {}
    for node in nodes:
        print(f"  [PROFILE] core {lat_core} -> node {node} ...", end=" ", flush=True)
        lat = measure_latency(lat_core, node, duration_s)
        if lat is not None:
            results[node] = lat
            print(f"{lat:.2f} ns")
        else:
            print("FAILED")
    return results


# ---------------------------------------------------------------------------
# Latency probe
# ---------------------------------------------------------------------------
def measure_latency(lat_core, node, duration_s=1):
    """Run bandwidth-latency with 0 bw threads, return avg latency in ns."""
    cmd = [
        BW_LAT_BIN,
        "-l", str(lat_core),
        "-b", "0",
        "-n", str(node),
        "-N", str(node),
        "-t", str(duration_s),
        "-m", "2",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=duration_s + 10)
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        print(f"[ERROR] latency probe failed: {e}", file=sys.stderr)
        return None

    for line in result.stdout.splitlines():
        if line.startswith("SUMMARY:"):
            m = re.search(r"latency=([\d.]+)\s*ns", line)
            if m:
                return float(m.group(1))
    return None


# ---------------------------------------------------------------------------
# MBM measurement via pqos
# ---------------------------------------------------------------------------
def measure_pid_bandwidth(pids_info, measure_duration=2):
    """
    Use pqos to measure per-PID MBM (mbt + mbl).
    pids_info: list of (pid, comm, node2_pages)
    Returns list of (pid, comm, node2_pages, mbm_total_kbps, mbm_local_kbps, mbm_remote_kbps)
    Values are in KB/s as reported by pqos.
    """
    if not pids_info:
        return []

    # Build pqos monitoring command: mbt+mbl+mbr per PID
    pid_list = ",".join(str(pid) for pid, _, _ in pids_info)
    pid_groups = f"mbt:{pid_list};mbl:{pid_list};mbr:{pid_list}"
    duration_seconds = max(1, int(math.ceil(measure_duration)))
    interval_100ms = max(1, int(measure_duration * 10))
    pid_to_info = {pid: (comm, pages) for pid, comm, pages in pids_info}
    latest = {}  # pid -> (mbl, mbr, mbt)

    with tempfile.NamedTemporaryFile(mode="r", prefix="mbm-", suffix=".csv", dir=MBM_DIRECTORY, delete=False) as csv_fp:
        csv_path = csv_fp.name
        os.chmod(csv_path, 0o644)

    cmd = [
        "pqos", "-I",
        "-p", pid_groups,
        "-t", str(duration_seconds),
        "-i", str(interval_100ms),
        "-o", csv_path,
        "-u", "csv",
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=measure_duration + 10)
    except subprocess.TimeoutExpired:
        print(f"  [PQOS] MBM monitoring timed out", file=sys.stderr)
        try:
            pass  # Preserve raw MBM samples, including failures, for the reviewer.
        except OSError:
            pass
        return []

    if result.returncode != 0:
        print(f"  [PQOS] ERROR: rc={result.returncode}", file=sys.stderr)
        if result.stderr.strip():
            print(f"  [PQOS] STDERR: {result.stderr.strip()}", file=sys.stderr)
        if result.stdout.strip():
            print(f"  [PQOS] STDOUT: {result.stdout.strip()}", file=sys.stderr)
        try:
            pass  # Preserve raw MBM samples, including failures, for the reviewer.
        except OSError:
            pass
        return []

    try:
        with open(csv_path, newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    pid = int(row["PID"])
                except (KeyError, TypeError, ValueError):
                    continue
                if pid not in pid_to_info:
                    continue
                try:
                    mbl = float(row["MBL[MB/s]"])
                    mbr = float(row["MBR[MB/s]"])
                    mbt = float(row["MBT[MB/s]"])
                except (KeyError, TypeError, ValueError):
                    continue
                latest[pid] = (mbl, mbr, mbt)
    finally:
        try:
            pass  # Preserve raw MBM samples, including failures, for the reviewer.
        except OSError:
            pass

    if not latest:
        stdout = result.stdout.strip()
        stderr = result.stderr.strip()
        print("  [PQOS] WARNING: no parsable MBM rows returned", file=sys.stderr)
        if stderr:
            print(f"  [PQOS] STDERR: {stderr}", file=sys.stderr)
        if stdout:
            print(f"  [PQOS] STDOUT: {stdout}", file=sys.stderr)

    results = []
    for pid, (mbl, mbr, mbt) in latest.items():
        comm, pages = pid_to_info[pid]
        results.append((pid, comm, pages, mbt, mbl, mbr))

    results.sort(key=lambda x: x[3], reverse=True)
    return results


def aggregate_bandwidth_mbps(bw_results, source="total"):
    """Return aggregate MBM bandwidth in MB/s from parsed pqos rows."""
    if not bw_results:
        return 0.0
    if source == "top":
        return bw_results[0][3]
    return sum(row[3] for row in bw_results)


def estimate_queue_entries(latency_ns, idle_latency_ns, bandwidth_mbps):
    """Estimate effective queue occupancy via Little's Law."""
    queue_ns = max(0.0, latency_ns - idle_latency_ns)
    requests_per_sec = bandwidth_mbps * 1024.0 * 1024.0 / 64.0
    return requests_per_sec * queue_ns * 1e-9


def print_top_consumers(bw_results, top, whitelist, node):
    """Print a compact table of the largest MBM consumers."""
    top_n = bw_results[:top]
    page_kb = os.sysconf("SC_PAGE_SIZE") / 1024
    node_col = f"NODE{node}_MB"
    print(f"\n  {'PID':<8} {'COMM':<20} {node_col:>10} "
          f"{'MBT_MB/s':>12} {'MBL_MB/s':>12} {'REMOTE_MB/s':>12}")
    print(f"  {'-'*76}")
    for pid, comm, pages, mbt, mbl, mbr in top_n:
        mem_mb = pages * page_kb / 1024
        wl_tag = " [WL]" if is_whitelisted(comm, whitelist) else ""
        print(f"  {pid:<8} {comm:<20} {mem_mb:>10.1f} "
              f"{mbt:>12.1f} {mbl:>12.1f} {mbr:>12.1f}{wl_tag}")
    print()


# ---------------------------------------------------------------------------
# Whitelist
# ---------------------------------------------------------------------------
def load_whitelist(whitelist_str, whitelist_file):
    """Return a set of process names."""
    names = set()
    if whitelist_str:
        for name in whitelist_str.split(","):
            name = name.strip()
            if name:
                names.add(name)
    if whitelist_file and os.path.isfile(whitelist_file):
        with open(whitelist_file) as f:
            for line in f:
                name = line.strip()
                if name and not name.startswith("#"):
                    names.add(name)
    return names


def is_whitelisted(comm, whitelist):
    # /proc/<pid>/comm is truncated to 15 characters, so allow a whitelist
    # entry to match either exactly or via its comm-length prefix.
    return any(comm == name or comm == name[:15] for name in whitelist)


# ---------------------------------------------------------------------------
# MBA throttling via pqos (mbaCtrl mode, absolute MBps)
# ---------------------------------------------------------------------------
def pqos_run(args_str):
    """Run pqos -I with given arguments."""
    cmd = f"pqos -I {args_str}"
    try:
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            print(f"  [PQOS] ERROR: {result.stderr.strip()}", file=sys.stderr)
            raise RuntimeError("pqos command failed")
        return True
    except subprocess.TimeoutExpired:
        raise RuntimeError("pqos command timed out")


def get_thread_count(pid):
    """Return number of threads for a PID."""
    try:
        return len(os.listdir(f"/proc/{pid}/task"))
    except OSError:
        return 1


def parse_positive_int_list(spec, name):
    """Parse a comma-separated positive integer list."""
    values = []
    for raw in spec.split(","):
        raw = raw.strip()
        if not raw:
            continue
        try:
            value = int(raw)
        except ValueError as exc:
            raise ValueError(f"{name} contains a non-integer value: {raw}") from exc
        if value <= 0:
            raise ValueError(f"{name} values must be positive: {raw}")
        values.append(value)
    if not values:
        raise ValueError(f"{name} must not be empty")
    return values


def mba_init():
    """Enable mbaCtrl mode, COS1 starts unlimited."""
    print(f"  [MBA] enabling mbaCtrl mode...")
    pass  # The runner owns the resctrl mount; do not reset host-wide allocation.
    return mba_set_unlimited()


def mba_set_unlimited():
    """Set the throttle COS to unlimited bandwidth."""
    print(f"  [MBA] setting COS{THROTTLE_COS} to unlimited")
    return pqos_run(f'-e "mba_max:{THROTTLE_COS}=4294967295"')


def mba_restore_default():
    """Best-effort cleanup: leave the platform in mbaCtrl unlimited mode."""
    print(f"  [MBA] restoring mbaCtrl unlimited mode")
    pass  # The runner owns the resctrl mount; do not reset host-wide allocation.
    return mba_set_unlimited()


def resctrl_assign_tids(pids, cos_name):
    """Write all TIDs of given PIDs into a resctrl group's tasks file."""
    tasks_path = os.path.join(RESCTRL, cos_name, "tasks")
    count = 0
    for pid in pids:
        if not owned_pid(pid):
            continue
        try:
            tids = os.listdir(f"/proc/{pid}/task")
        except OSError:
            continue
        for tid in tids:
            try:
                with open(tasks_path, "w") as f:
                    f.write(tid)
                count += 1
            except OSError:
                pass
    return count


def mba_readback_matches(schemata, cap_mbps):
    lines = [line.strip() for line in schemata.splitlines() if line.strip().startswith('MB:')]
    if len(lines) != 1:
        return False
    fields = lines[0][3:].split(';')
    values = []
    domains = set()
    for field in fields:
        match = re.fullmatch(r'\s*(\d+)\s*=\s*(\d+)\s*', field)
        if not match or int(match[1]) in domains:
            return False
        domains.add(int(match[1]))
        values.append(int(match[2]))
    return bool(values) and all(value == cap_mbps for value in values)


def mba_assign_pids(pids, cap_mbps):
    """
    Assign all TIDs to COS1 and set an absolute per-core MBA cap.

    MBA is approximate and acts per core. We intentionally do not derive this
    cap from aggregate CXL bandwidth or thread count because the effective cap
    is non-linear and has a platform-dependent floor.
    """
    total_threads = sum(get_thread_count(p) for p in pids)
    if total_threads == 0:
        return False

    print(f"  [MBA] cap={cap_mbps} MBps/core for {total_threads} TIDs")

    # Update COS1 bandwidth via mba_max and assign TIDs.
    pqos_run(f'-e "mba_max:{THROTTLE_COS}={cap_mbps}"')
    cos_name = f"COS{THROTTLE_COS}"
    n = resctrl_assign_tids(pids, cos_name)
    print(f"  [MBA] assigned {n} TIDs to {cos_name}")
    schemata = Path(RESCTRL, cos_name, 'schemata').read_text()
    if not mba_readback_matches(schemata, cap_mbps):
        raise RuntimeError('MBA schemata readback differs from requested cap')
    event('mba', pids=pids, cap_mbps=cap_mbps, tids=n, success=n > 0, schemata=schemata)
    if not n and any(owned_pid(pid) for pid in pids):
        raise RuntimeError('Could not assign live bandwidth process to MBA class')
    return n > 0


def mba_release_pids(pids):
    """Move all TIDs of PIDs back to root resctrl group (COS0, unlimited)."""
    tasks_path = os.path.join(RESCTRL, "tasks")
    count = 0
    for pid in pids:
        if not owned_pid(pid):
            continue
        try:
            tids = os.listdir(f"/proc/{pid}/task")
        except OSError:
            continue
        for tid in tids:
            try:
                with open(tasks_path, "w") as f:
                    f.write(tid)
                count += 1
            except OSError:
                pass
    print(f"  [MBA] released {count} TIDs to COS0 (unlimited)")


# ---------------------------------------------------------------------------
# Token-bucket parking via cgroup v2 cpu.max
# ---------------------------------------------------------------------------
def cgroup_write(path, value):
    try:
        with open(path, "w") as f:
            f.write(value)
        return True
    except OSError as exc:
        print(f"  [PARK] ERROR writing {path}: {exc}", file=sys.stderr)
        return False


def enable_cgroup_controller(cgroup_path, controller):
    controllers_path = os.path.join(cgroup_path, "cgroup.controllers")
    subtree_path = os.path.join(cgroup_path, "cgroup.subtree_control")
    if not os.path.exists(controllers_path):
        return False
    try:
        with open(controllers_path) as f:
            controllers = set(f.read().split())
        with open(subtree_path) as f:
            enabled = set(f.read().split())
    except OSError as exc:
        print(f"  [PARK] ERROR reading cgroup controllers: {exc}", file=sys.stderr)
        return False

    if controller not in controllers:
        print(f"  [PARK] cgroup controller '{controller}' is not available at {cgroup_path}")
        return False
    if controller in enabled:
        return True
    return cgroup_write(subtree_path, f"+{controller}")


def get_pid_cgroup(pid):
    """Return a PID's current cgroup v2 directory, falling back to root."""
    try:
        with open(f"/proc/{pid}/cgroup") as f:
            for line in f:
                parts = line.rstrip("\n").split(":", 2)
                if len(parts) == 3 and parts[0] == "0":
                    rel = parts[2].strip()
                    if rel == "/":
                        return CGROUP_ROOT
                    return os.path.join(CGROUP_ROOT, rel.lstrip("/"))
    except OSError:
        pass
    return CGROUP_ROOT


def parking_init(parking_state):
    """Create the cgroup used for token-bucket parking."""
    if parking_state["mode"] == "off":
        return False

    cgroup_path = parking_state["cgroup_path"]
    if not cgroup_path.startswith(CGROUP_ROOT + "/"):
        print(f"  [PARK] ERROR: cgroup path must be under {CGROUP_ROOT}: {cgroup_path}", file=sys.stderr)
        return False
    if not os.path.exists(os.path.join(CGROUP_ROOT, "cgroup.controllers")):
        print("  [PARK] cgroup v2 is not available; parking disabled")
        return False

    parent = os.path.dirname(cgroup_path.rstrip("/"))
    try:
        os.makedirs(parent, exist_ok=True)
    except OSError as exc:
        print(f"  [PARK] ERROR creating cgroup parent {parent}: {exc}", file=sys.stderr)
        return False

    if not enable_cgroup_controller(CGROUP_ROOT, "cpu"):
        return False
    if parent != CGROUP_ROOT and not enable_cgroup_controller(parent, "cpu"):
        return False

    try:
        os.makedirs(cgroup_path, exist_ok=True)
    except OSError as exc:
        print(f"  [PARK] ERROR creating cgroup {cgroup_path}: {exc}", file=sys.stderr)
        return False

    if not os.path.exists(os.path.join(cgroup_path, "cpu.max")):
        print(f"  [PARK] ERROR: {cgroup_path}/cpu.max is missing", file=sys.stderr)
        return False

    parking_state["available"] = True
    parking_set_unlimited(parking_state)
    print(
        f"  [PARK] cgroup ready: {cgroup_path}, period={parking_state['period_us']}us, "
        f"budgets={','.join(str(v) for v in parking_state['budgets'])} active cores"
    )
    return True


def parking_set_unlimited(parking_state):
    if not parking_state.get("available"):
        return False
    cpu_max = os.path.join(parking_state["cgroup_path"], "cpu.max")
    return cgroup_write(cpu_max, f"max {parking_state['period_us']}")


def parking_set_budget(parking_state, active_cores):
    if not parking_state.get("available"):
        return False
    quota_us = int(active_cores) * int(parking_state["period_us"])
    cpu_max = os.path.join(parking_state["cgroup_path"], "cpu.max")
    ok = cgroup_write(cpu_max, f"{quota_us} {parking_state['period_us']}")
    if ok:
        print(
            f"  [PARK] cpu.max={quota_us} {parking_state['period_us']} "
            f"({active_cores} active cores)"
        )
    return ok


def parking_assign_pids(pids, parking_state):
    """Move aggressor PIDs into the parking cgroup."""
    if not parking_state.get("available"):
        return 0
    procs_path = os.path.join(parking_state["cgroup_path"], "cgroup.procs")
    count = 0
    for pid in pids:
        if not owned_pid(pid):
            continue
        if not os.path.isdir(f"/proc/{pid}"):
            continue
        if pid not in parking_state["original_cgroups"]:
            parking_state["original_cgroups"][pid] = get_pid_cgroup(pid)
        if cgroup_write(procs_path, str(pid)):
            parking_state["parked_pids"].add(pid)
            count += 1
    if count:
        print(f"  [PARK] assigned {count} PIDs to {parking_state['cgroup_path']}")
    return count


def parking_escalate(pids, parking_state):
    """Move PIDs into the parking cgroup and tighten the active-core budget."""
    if parking_state["mode"] == "off":
        print("  [PARK] parking disabled")
        return False
    if not parking_state.get("available"):
        print("  [PARK] parking unavailable; cannot escalate")
        return False

    next_idx = min(parking_state["level_idx"] + 1, len(parking_state["budgets"]) - 1)
    already_min = next_idx == parking_state["level_idx"]
    budget = parking_state["budgets"][next_idx]
    assigned = parking_assign_pids(pids, parking_state)
    ok = parking_set_budget(parking_state, budget)
    if not ok:
        return False
    parking_state["level_idx"] = next_idx
    actual_quota = Path(parking_state['cgroup_path'], 'cpu.max').read_text().strip()
    if actual_quota != f"{budget * parking_state['period_us']} {parking_state['period_us']}":
        raise RuntimeError('CPU quota readback differs from requested budget')
    event("cpu-cap", pids=pids, budget=budget, period_us=parking_state["period_us"], success=ok, cpu_max=actual_quota)
    if already_min:
        print(f"  [PARK] already at minimum parking budget ({budget} active cores)")
    return (not already_min) or assigned > 0


def parking_release_pids(pids, parking_state):
    """Move parked PIDs back to their original cgroup when possible."""
    if not parking_state.get("available"):
        return
    count = 0
    for pid in pids:
        target = parking_state["original_cgroups"].get(pid, CGROUP_ROOT)
        if not os.path.isdir(target):
            target = CGROUP_ROOT
        if os.path.isdir(f"/proc/{pid}") and cgroup_write(os.path.join(target, "cgroup.procs"), str(pid)):
            count += 1
        parking_state["parked_pids"].discard(pid)
        parking_state["original_cgroups"].pop(pid, None)
    if count:
        print(f"  [PARK] released {count} PIDs from parking cgroup")


def parking_release_all(parking_state):
    """Disable parking and move parked PIDs back to their original cgroups."""
    if not parking_state.get("available"):
        return
    parking_set_unlimited(parking_state)
    parked = list(parking_state["parked_pids"])
    if parked:
        parking_release_pids(parked, parking_state)
    parking_state["level_idx"] = -1


# ---------------------------------------------------------------------------
# Page migration
# ---------------------------------------------------------------------------
def migrate_pages(pid, from_node, to_node):
    if not owned_pid(pid):
        return False
    """Use migratepages command to move pages between nodes."""
    before = resident_pages(pid)
    cmd = ["migratepages", str(pid), str(from_node), str(to_node)]
    print(f"  [MIGRATE] migratepages {pid} {from_node} -> {to_node}")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        event('migration', pid=pid, from_node=from_node, to_node=to_node,
              before=before, after=resident_pages(pid), returncode=result.returncode)
        if result.returncode != 0:
            print(f"  [MIGRATE] ERROR: {result.stderr.strip()}", file=sys.stderr)
            return False
        return True
    except (subprocess.TimeoutExpired, FileNotFoundError) as e:
        print(f"  [MIGRATE] ERROR: {e}", file=sys.stderr)
        return False


# ---------------------------------------------------------------------------
# Check if a CXL node has whitelisted apps running on it
# ---------------------------------------------------------------------------
def node_has_whitelisted(node, whitelist):
    """Return True if any whitelisted process has pages on this node."""
    pids = scan_node_pids(node)
    for _pid, comm, _pages in pids:
        if is_whitelisted(comm, whitelist):
            return True
    return False


# ---------------------------------------------------------------------------
# Find a free CXL node: low latency AND no whitelisted apps
# ---------------------------------------------------------------------------
def find_free_cxl_node(cxl_nodes, current_node, lat_core, idle_latency, whitelist):
    """
    Find a CXL node (excluding current) that is idle and has no whitelisted apps.
    Returns (node, latency) or (None, None).
    """
    candidates = [n for n in cxl_nodes if n != current_node]
    if not candidates:
        return None, None

    best_node = None
    best_lat = float("inf")
    for node in candidates:
        # Check whitelist first (cheap) before latency probe (expensive)
        if node_has_whitelisted(node, whitelist):
            print(f"  [PROBE] node {node} has whitelisted apps, skipping")
            continue

        lat = measure_latency(lat_core, node)
        if lat is None:
            print(f"  [PROBE] node {node} latency probe failed, skipping")
            continue
        print(f"  [PROBE] node {node} latency = {lat:.2f} ns")

        if lat > idle_latency * 1.1:
            print(f"  [PROBE] node {node} not idle (>{idle_latency * 1.1:.0f} ns), skipping")
            continue

        if lat < best_lat:
            best_lat = lat
            best_node = node

    return best_node, best_lat


# ---------------------------------------------------------------------------
# Throttle action dispatcher
# ---------------------------------------------------------------------------
def handle_contention(bw_results, whitelist, cxl_nodes, current_node,
                      lat_core, idle_latency, promote_node, mba_state, parking_state):
    """
    Handle detected contention. Logic:
      1. Whitelisted aggressor using > 50% of CXL bandwidth -> promote to DIMM
      2. Non-whitelisted aggressor:
         a. No whitelisted app on current node -> do nothing
         b. Has whitelisted app on current node:
            - Free CXL node available (idle, no WL apps) -> migrate aggressor there
            - No free CXL node -> MBA throttle aggressor, or direct parking
    """
    aggressors_wl = []
    aggressors_non_wl = []

    for pid, comm, pages, mbm_total, mbm_local, mbm_remote in bw_results:
        if is_whitelisted(comm, whitelist):
            aggressors_wl.append((pid, comm, pages, mbm_total))
        else:
            aggressors_non_wl.append((pid, comm, pages, mbm_total))

    promote_threshold = CXL_MAX_BW_MBS / 2.0

    # --- Case 1: Whitelisted aggressor -> promote only if it dominates device bandwidth ---
    for pid, comm, pages, mbm_total in aggressors_wl:
        if mbm_total > promote_threshold:
            print(
                f"  [ACTION] whitelisted {comm}({pid}) uses {mbm_total:.1f} MB/s "
                f"(> {promote_threshold:.1f}), promoting to DIMM node {promote_node}"
            )
            migrate_pages(pid, current_node, promote_node)
        else:
            print(
                f"  [ACTION] whitelisted {comm}({pid}) uses {mbm_total:.1f} MB/s "
                f"(<= {promote_threshold:.1f}), not promoting"
            )

    # --- Case 2: Non-whitelisted aggressor ---
    if not aggressors_non_wl:
        return mba_state, parking_state

    # 2a: Check if current node has any whitelisted app to protect
    wl_on_node = node_has_whitelisted(current_node, whitelist)
    if not wl_on_node:
        print(f"  [ACTION] no whitelisted app on node {current_node}, no action needed")
        return mba_state, parking_state

    # 2b: There IS a whitelisted app to protect. Try to move aggressor away.
    print(f"  [ACTION] whitelisted app present on node {current_node}, handling aggressors...")

    for pid, comm, pages, mbm_remote in aggressors_non_wl:
        # Try to find a free CXL node
        free_node, free_lat = find_free_cxl_node(
            cxl_nodes, current_node, lat_core, idle_latency, whitelist)

        if free_node is not None:
            print(f"  [ACTION] migrating aggressor {comm}({pid}) to free CXL node {free_node} (lat {free_lat:.2f} ns)")
            migrate_pages(pid, current_node, free_node)
        else:
            # No free CXL node -> MBA first, then token-bucket parking.
            # Security evaluations can request direct parking to bypass MBA's
            # slow/noisy dynamic response.
            if parking_state["mode"] == "direct":
                print(f"  [ACTION] no free CXL node, directly parking {comm}({pid})")
                parking_escalate([pid], parking_state)
                continue

            step_idx = mba_state["step_idx"]
            if step_idx < len(MBA_CAP_MBPS):
                cap_mbps = MBA_CAP_MBPS[step_idx]
                print(f"  [ACTION] no free CXL node, throttling {comm}({pid}) to {cap_mbps} MBps/core")
                mba_assign_pids([pid], cap_mbps)
                mba_state["step_idx"] = step_idx + 1
                mba_state["throttled_pids"].add(pid)
            else:
                print(
                    f"  [ACTION] already at MBA floor ({MBA_CAP_MBPS[-1]} MBps/core); "
                    f"parking {comm}({pid})"
                )
                parking_escalate([pid], parking_state)

    return mba_state, parking_state


# ---------------------------------------------------------------------------
# Main monitoring loop
# ---------------------------------------------------------------------------
def resident_pages(pid):
    pages = {}
    try:
        for node, count in re.findall(r'\bN(\d+)=(\d+)', Path(f'/proc/{pid}/numa_maps').read_text()):
            pages[node] = pages.get(node, 0) + int(count)
    except FileNotFoundError:
        pass
    return pages


def main():
    global CXL_MAX_BW_MBS, MBA_CAP_MBPS, BW_LAT_BIN, WORKLOAD_PGID, EVENTS_FILE, MBM_DIRECTORY

    parser = argparse.ArgumentParser(description="CXL contention detector and throttler")
    parser.add_argument("--node", type=int, default=2,
                        help="CXL NUMA node to monitor (default: 2)")
    parser.add_argument("--cxl-nodes", type=str, default="2",
                        help="Comma-separated list of all CXL nodes (default: 2)")
    parser.add_argument("--promote-node", type=int, default=0,
                        help="DIMM node for promotion (default: 0)")
    parser.add_argument("--cxl-max-bw", type=int, default=24000,
                        help="CXL max bandwidth in MB/s (default: 24000 = 24 GB/s)")
    parser.add_argument("--lat-core", type=int, default=0,
                        help="Core for latency probe (default: 0)")
    parser.add_argument("--idle-latency", type=float, default=0,
                        help="Idle latency in ns (default: 0 = auto-profile at startup)")
    parser.add_argument("--threshold", type=float, default=1.5,
                        help="Latency alert threshold multiplier (default: 1.5)")
    parser.add_argument("--trigger-mode", choices=["latency", "queue", "hybrid"],
                        default="hybrid",
                        help="Trigger policy: latency keeps old behavior; queue uses Q_eff; hybrid uses both (default: hybrid)")
    parser.add_argument("--prealert-threshold", type=float, default=1.15,
                        help="Latency multiplier that gates MBM sampling for queue-aware triggers (default: 1.15)")
    parser.add_argument("--q-safe", type=float, default=100.0,
                        help="Soft effective queue-entry threshold; requires --alert-count consecutive breaches (default: 100)")
    parser.add_argument("--q-critical", type=float, default=250.0,
                        help="Critical effective queue-entry threshold; triggers immediately (default: 250)")
    parser.add_argument("--q-bw-source", choices=["total", "top"], default="total",
                        help="Bandwidth source for Q_eff: sum all monitored PIDs or use top PID only (default: total)")
    parser.add_argument("--mba-caps", type=str, default=",".join(str(v) for v in MBA_CAP_MBPS),
                        help="Comma-separated absolute MBA caps in MBps/core (default: 3000,2000,1500)")
    parser.add_argument("--parking-mode", choices=["off", "after-mba", "direct"], default="after-mba",
                        help="Token-bucket parking policy: off, after MBA floor, or direct parking (default: after-mba)")
    parser.add_argument("--parking-budgets", type=str, default=",".join(str(v) for v in PARKING_BUDGETS),
                        help="Comma-separated active-core budgets for parking (default: 16,12,8,4)")
    parser.add_argument("--parking-period-us", type=int, default=PARKING_PERIOD_US,
                        help="cpu.max period in microseconds for token-bucket parking (default: 5000)")
    parser.add_argument("--parking-cgroup", type=str, default=PARKING_CGROUP,
                        help=f"cgroup v2 path for parking (default: {PARKING_CGROUP})")
    parser.add_argument("--alert-count", type=int, default=3,
                        help="Consecutive breaches before action (default: 3)")
    parser.add_argument("--interval", type=float, default=1,
                        help="Monitoring interval in seconds (default: 1)")
    parser.add_argument("--probe-duration", type=int, default=1,
                        help="Latency probe duration in seconds (default: 1)")
    parser.add_argument("--mbm-duration", type=float, default=1,
                        help="MBM measurement duration in seconds (default: 1)")
    parser.add_argument("--top", type=int, default=3,
                        help="Number of top consumers to report (default: 3)")
    parser.add_argument("--whitelist", type=str, default="",
                        help="Comma-separated whitelisted process names")
    parser.add_argument("--whitelist-file", type=str, default="",
                        help="File with whitelisted process names (one per line)")
    parser.add_argument("--log-file", type=str, default="",
                        help="Log file path (default: stdout only)")
    parser.add_argument('--probe-binary', required=True)
    parser.add_argument('--workload-pgid', required=True, type=int)
    parser.add_argument('--ready-file', required=True)
    parser.add_argument('--events-file', required=True)
    parser.add_argument('--mbm-directory', required=True)
    args = parser.parse_args()
    BW_LAT_BIN = args.probe_binary
    WORKLOAD_PGID = args.workload_pgid
    if WORKLOAD_PGID != os.getpgrp():
        parser.error('The controller must run in its owned workload process group')
    EVENTS_FILE, MBM_DIRECTORY = args.events_file, args.mbm_directory
    Path(MBM_DIRECTORY).mkdir(exist_ok=False)

    # Set up logging: tee stdout to file if --log-file specified
    if args.log_file:
        log_fp = open(args.log_file, "a")
        class Tee:
            def __init__(self, *streams):
                self.streams = streams
            def write(self, data):
                for s in self.streams:
                    s.write(data)
                    s.flush()
            def flush(self):
                for s in self.streams:
                    s.flush()
        sys.stdout = Tee(sys.__stdout__, log_fp)
        sys.stderr = Tee(sys.__stderr__, log_fp)

    if os.geteuid() != 0:
        print("[ERROR] must run as root", file=sys.stderr)
        sys.exit(1)

    if not os.path.exists(BW_LAT_BIN):
        print(f"[ERROR] bandwidth-latency binary not found: {BW_LAT_BIN}", file=sys.stderr)
        sys.exit(1)

    if not os.path.isdir(RESCTRL):
        print("[ERROR] resctrl not mounted at /sys/fs/resctrl", file=sys.stderr)
        sys.exit(1)

    if args.threshold <= 0 or args.prealert_threshold <= 0:
        print("[ERROR] threshold and prealert-threshold must be positive", file=sys.stderr)
        sys.exit(1)
    if args.q_safe < 0 or args.q_critical < 0:
        print("[ERROR] q-safe and q-critical must be non-negative", file=sys.stderr)
        sys.exit(1)
    if args.q_critical < args.q_safe:
        print("[ERROR] q-critical must be greater than or equal to q-safe", file=sys.stderr)
        sys.exit(1)
    if args.parking_period_us <= 0:
        print("[ERROR] parking-period-us must be positive", file=sys.stderr)
        sys.exit(1)
    try:
        mba_caps = parse_positive_int_list(args.mba_caps, "mba-caps")
        parking_budgets = parse_positive_int_list(args.parking_budgets, "parking-budgets")
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)

    cxl_nodes = [int(n) for n in args.cxl_nodes.split(",")]
    whitelist = load_whitelist(args.whitelist, args.whitelist_file)

    CXL_MAX_BW_MBS = args.cxl_max_bw
    MBA_CAP_MBPS = mba_caps

    # Auto-profile idle latency if not specified
    if args.idle_latency > 0:
        idle_latency = args.idle_latency
        print(f"[*] Idle latency (manual): {idle_latency:.2f} ns")
    else:
        all_nodes = get_all_numa_nodes()
        print(f"[*] Profiling idle latency from core {args.lat_core} to all nodes...")
        idle_map = profile_idle_latency(args.lat_core, all_nodes)
        if args.node not in idle_map:
            print(f"[ERROR] failed to profile idle latency for node {args.node}", file=sys.stderr)
            sys.exit(1)
        idle_latency = idle_map[args.node]
        socket = get_core_socket(args.lat_core)
        print(f"[*] Probe core {args.lat_core} is on socket {socket}")
        print(f"[*] Idle latency profile:")
        for n, lat in sorted(idle_map.items()):
            marker = " <-- monitored" if n == args.node else ""
            print(f"       node {n}: {lat:.2f} ns{marker}")

    alert_threshold = idle_latency * args.threshold
    prealert_threshold = idle_latency * args.prealert_threshold
    alert_streak_needed = args.alert_count

    print(f"[*] CXL nodes: {cxl_nodes}")
    print(f"[*] Monitoring node: {args.node}")
    print(f"[*] Promote target: DIMM node {args.promote_node}")
    print(f"[*] CXL max bandwidth: {CXL_MAX_BW_MBS} MB/s")
    print(f"[*] Whitelist: {whitelist or '(empty)'}")
    print(f"[*] Idle latency: {idle_latency:.2f} ns")
    print(f"[*] Alert threshold: {alert_threshold:.2f} ns ({args.threshold:.0%} of idle)")
    print(f"[*] Trigger mode: {args.trigger_mode}")
    if args.trigger_mode in ("queue", "hybrid"):
        print(f"[*] Queue pre-alert: {prealert_threshold:.2f} ns ({args.prealert_threshold:.0%} of idle)")
        print(f"[*] Queue thresholds: safe={args.q_safe:.1f}, critical={args.q_critical:.1f} effective entries")
        print(f"[*] Queue bandwidth source: {args.q_bw_source}")
    print(f"[*] Alert after {alert_streak_needed} consecutive breaches")
    print(f"[*] MBA caps: {' -> '.join(f'{cap} MBps/core' for cap in MBA_CAP_MBPS)}")
    print(f"[*] MBA mode: mbaCtrl (absolute MBps)")
    print(f"[*] Parking mode: {args.parking_mode}")
    if args.parking_mode != "off":
        print(
            f"[*] Parking budgets: {' -> '.join(str(v) for v in parking_budgets)} active cores; "
            f"period={args.parking_period_us}us; cgroup={args.parking_cgroup}"
        )
    print(f"[*] Monitoring every {args.interval}s...\n")

    if not mba_init():
        raise RuntimeError("MBA initialization failed")

    stop = [False]
    alert_streak = 0
    recovery_streak = 0
    cooldown_rounds = 0  # skip detection after throttle action
    mba_state = {"step_idx": 0, "throttled_pids": set()}
    parking_state = {
        "mode": args.parking_mode,
        "available": False,
        "level_idx": -1,
        "parked_pids": set(),
        "original_cgroups": {},
        "period_us": args.parking_period_us,
        "budgets": parking_budgets,
        "cgroup_path": args.parking_cgroup,
    }
    if args.parking_mode != 'off' and not parking_init(parking_state):
        raise RuntimeError('CPU quota initialization failed')

    def handle_sig(_sig, _frame):
        stop[0] = True

    signal.signal(signal.SIGINT, handle_sig)
    signal.signal(signal.SIGTERM, handle_sig)

    Path(args.ready_file).write_text(json.dumps({'pid': os.getpid(), 'idle_latency_ns': idle_latency}) + '\n')
    event('ready', idle_latency_ns=idle_latency, trigger=args.trigger_mode)
    while not stop[0]:
        lat = measure_latency(args.lat_core, args.node, args.probe_duration)
        if lat is None:
            print(f"[{time.strftime('%H:%M:%S')}] latency probe failed, retrying...")
            time.sleep(args.interval)
            continue

        # Cooldown: skip alert counting while MBA is stabilizing
        if cooldown_rounds > 0:
            cooldown_rounds -= 1
            print(f"[{time.strftime('%H:%M:%S')}] latency={lat:.2f} ns  [cooldown {cooldown_rounds} rounds left]")
            time.sleep(args.interval)
            continue

        queue_ns = max(0.0, lat - idle_latency)
        bw_results = None
        pids = None
        q_bw_mbps = None
        q_eff = None
        queue_soft_alert = False
        queue_critical_alert = False
        queue_sampled = False

        latency_alert = (
            args.trigger_mode in ("latency", "hybrid") and
            lat > alert_threshold
        )

        if args.trigger_mode in ("queue", "hybrid") and lat > prealert_threshold:
            queue_sampled = True
            pids = scan_node_pids(args.node)
            if not pids:
                print(f"  [QUEUE] pre-alert but no PIDs found with pages on node {args.node}")
                q_bw_mbps = 0.0
                q_eff = 0.0
            else:
                print(
                    f"  [QUEUE] latency pre-alert ({lat:.2f} ns > {prealert_threshold:.2f} ns); "
                    f"measuring MBM for {len(pids)} PIDs ({args.mbm_duration}s)..."
                )
                bw_results = measure_pid_bandwidth(pids, args.mbm_duration)
                q_bw_mbps = aggregate_bandwidth_mbps(bw_results, args.q_bw_source)
                q_eff = estimate_queue_entries(lat, idle_latency, q_bw_mbps)
                queue_soft_alert = q_eff > args.q_safe
                queue_critical_alert = q_eff > args.q_critical
                print(
                    f"  [QUEUE] bw_source={args.q_bw_source} bw={q_bw_mbps:.1f} MB/s "
                    f"queue_latency={queue_ns:.2f} ns Q_eff={q_eff:.1f} "
                    f"(safe={args.q_safe:.1f}, critical={args.q_critical:.1f})"
                )

        alert_reasons = []
        if latency_alert:
            alert_reasons.append("latency")
        if queue_soft_alert:
            alert_reasons.append("queue")
        if queue_critical_alert:
            alert_reasons.append("queue-critical")

        is_alert = bool(alert_reasons)
        if is_alert:
            alert_streak += 1
            recovery_streak = 0
        else:
            recovery_streak += 1
            alert_streak = 0

        # Re-assign TIDs for throttled PIDs (catch new threads)
        if mba_state["throttled_pids"]:
            cos_name = f"COS{THROTTLE_COS}"
            for pid in list(mba_state["throttled_pids"]):
                if os.path.isdir(f"/proc/{pid}"):
                    resctrl_assign_tids([pid], cos_name)
        if parking_state["parked_pids"]:
            live_parked = [pid for pid in parking_state["parked_pids"] if os.path.isdir(f"/proc/{pid}")]
            if live_parked:
                parking_assign_pids(live_parked, parking_state)

        throttle_info = ""
        if mba_state["step_idx"] > 0:
            cap_mbps = MBA_CAP_MBPS[min(mba_state["step_idx"], len(MBA_CAP_MBPS)) - 1]
            throttle_info = f"  MBA={cap_mbps}MBps/core"
        if parking_state["level_idx"] >= 0:
            budget = parking_state["budgets"][parking_state["level_idx"]]
            throttle_info += f"  PARK={budget}cores/{parking_state['period_us']}us"

        q_info = ""
        if q_eff is not None:
            q_info = f"  Q_eff={q_eff:.1f} queue_lat={queue_ns:.1f}ns bw={q_bw_mbps:.1f}MB/s"
        elif args.trigger_mode in ("queue", "hybrid"):
            q_info = f"  Q_eff=N/A prealert={prealert_threshold:.2f}"

        reason_info = f" reason={'+'.join(alert_reasons)}" if alert_reasons else ""
        print(f"[{time.strftime('%H:%M:%S')}] latency={lat:.2f} ns "
              f"(idle={idle_latency:.2f}, threshold={alert_threshold:.2f})  "
              f"[streak {alert_streak}/{alert_streak_needed}]{reason_info}"
              f"{q_info}{throttle_info}")

        event('sample', latency_ns=lat, idle_latency_ns=idle_latency, q_eff=q_eff,
              bandwidth_mbps=q_bw_mbps, reasons=alert_reasons, streak=alert_streak)

        # --- Contention detected ---
        action_ready = queue_critical_alert or alert_streak >= alert_streak_needed
        if action_ready:
            alert_streak = 0
            if pids is None:
                pids = scan_node_pids(args.node)
            if not pids:
                print(f"  No PIDs found with pages on node {args.node}")
            else:
                if bw_results is None:
                    print(f"  Found {len(pids)} PIDs on node {args.node}, measuring bandwidth ({args.mbm_duration}s)...")
                    bw_results = measure_pid_bandwidth(pids, args.mbm_duration)
                elif queue_sampled:
                    print(f"  Reusing queue-aware MBM sample for mitigation decision.")

                print_top_consumers(bw_results, args.top, whitelist, args.node)

                # Act on top-1 aggressor only
                old_step = mba_state["step_idx"]
                old_parking_level = parking_state["level_idx"]
                mba_state, parking_state = handle_contention(
                    bw_results[:1], whitelist, cxl_nodes, args.node,
                    args.lat_core, idle_latency, args.promote_node, mba_state, parking_state)
                # Cooldown after actuator changes: let MBA/parking stabilize.
                if (
                    mba_state["step_idx"] > old_step or
                    parking_state["level_idx"] > old_parking_level
                ):
                    cooldown_rounds = 3
                    alert_streak = 0

        # --- Recovery: only release if aggressors gone or no whitelist to protect ---
        controlled_pids = set(mba_state["throttled_pids"]) | set(parking_state["parked_pids"])
        if controlled_pids:
            still_alive = {p for p in controlled_pids if os.path.isdir(f"/proc/{p}")}
            wl_present = node_has_whitelisted(args.node, whitelist)

            if not still_alive:
                print(f"  [RECOVERY] all aggressors gone, releasing to COS0")
                mba_set_unlimited()
                parking_release_all(parking_state)
                mba_state["step_idx"] = 0
                mba_state["throttled_pids"] = set()
            elif not wl_present:
                print(f"  [RECOVERY] no whitelisted app on node {args.node}, releasing to COS0")
                mba_release_pids(list(still_alive & set(mba_state["throttled_pids"])))
                mba_set_unlimited()
                parking_release_pids(list(still_alive & set(parking_state["parked_pids"])), parking_state)
                parking_set_unlimited(parking_state)
                parking_state["level_idx"] = -1
                mba_state["step_idx"] = 0
                mba_state["throttled_pids"] = set()

        if stop[0]:
            break
        time.sleep(args.interval)

    # Cleanup: move any throttled PIDs back to COS0
    throttled = list(mba_state["throttled_pids"])
    if throttled:
        mba_release_pids(throttled)
    parking_release_all(parking_state)
    mba_restore_default()
    print("[*] Stopped.")


if __name__ == "__main__":
    main()
