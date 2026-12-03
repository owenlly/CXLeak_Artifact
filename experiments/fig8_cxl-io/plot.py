"""Generate Figure 8 from the reviewer's completed BAR measurements."""
import argparse
import csv
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reviewer_common import select_results, plot_output, case_directory
from plot_traffic import COUNTERS, DURATIONS, load_bar_series, plot as plot_traffic
from plot_latency import load_bar_rows, plot as plot_latency

ROOT = Path(__file__).resolve().parent
SCOPES = {"traffic": "fig8a-traffic", "latency": "fig8b-bar-latency"}


def read_summary(path, scope):
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    if any(row["mode"] != "bar" for row in rows):
        raise ValueError(f"{path}: expected BAR measurements only")
    if scope == "traffic":
        keys = [(int(r["lat_duration_s"]), r["counter"]) for r in rows]
        expected = [(d, c) for d in DURATIONS for c in COUNTERS]
        if sorted(keys) != sorted(expected):
            raise ValueError(f"{path}: expected exactly two counters at all five durations")
        for row in rows:
            count = float(row["count"])
            if (row["returncode"] != "0" or row["scope"] != "-a"
                    or row["event"] != row["counter"] or not math.isfinite(count) or count < 0):
                raise ValueError(f"{path}: invalid perf result")
    else:
        if [int(row["bw_threads"]) for row in rows] != list(range(32)):
            raise ValueError(f"{path}: expected all 32 thread counts, including zero")
        for row in rows:
            latency = [float(row[k]) for k in ("min_cycles", "avg_cycles", "max_cycles")]
            bw = float(row["bandwidth_MBps"])
            if (not all(math.isfinite(v) and v > 0 for v in latency)
                    or latency != sorted(latency) or int(row["accesses"]) <= 0
                    or not math.isfinite(bw) or bw < 0
                    or (int(row["bw_threads"]) > 0 and bw == 0)
                    or (int(row["bw_threads"]) == 0 and bw != 0)):
                raise ValueError(f"{path}: invalid bandwidth/latency result")
    return rows


def render_scope(scope, source, output):
    path = case_directory(source, scope) / "summary.csv"
    read_summary(path, scope)
    name = SCOPES[scope]
    if scope == "traffic":
        series = load_bar_series(path)
        plot_traffic(series, output / f"{name}.pdf")
        rows = [{"duration_s": duration, "counter": counter, "count": series[counter][duration]}
                for duration in DURATIONS for counter in COUNTERS]
    else:
        rows = load_bar_rows(path)
        plot_latency(rows, output / f"{name}.pdf")
    with (output / f"{name}-points.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(output / f"{name}.pdf", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=(*SCOPES, "all"), default="all")
    parser.add_argument("--results", type=Path, help="Use an explicitly selected existing run")
    parser.add_argument("--output", type=Path, help="New plot directory (default: timestamp under plots/)")
    args = parser.parse_args()
    scopes = list(SCOPES) if args.scope == "all" else [args.scope]
    inputs = {scope: select_results(ROOT, args.results, scope=scope) for scope in scopes}
    for scope, source in inputs.items():
        read_summary(case_directory(source, scope) / "summary.csv", scope)
    out = plot_output(ROOT, args.output, inputs)
    for scope, source in inputs.items():
        render_scope(scope, source, out)


if __name__ == "__main__":
    main()
