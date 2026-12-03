"""Plot Figure 7 requests-in-flight estimates from live benchmark measurements."""
import argparse
import csv
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reviewer_common import select_results, plot_output, case_directory
from plot_panel import load_from_summary, setup_style, plot_panel, write_points_csv

ROOT = Path(__file__).resolve().parent
SCOPES = {
    "device": ("Device-level", "fig7a-device", ("dimm", "asic-cxl-1", "asic-cxl-2")),
    "channel": ("Channel-level", "fig7b-channel", ("same-channel", "cross-channel")),
    "cpu": ("CPU-side path", "fig7c-cpu", ("cross-device",)),
}


def read_sweep(path):
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    if [int(row["bw_threads"]) for row in rows] != list(range(32)):
        raise ValueError(f"{path}: expected all 32 loads, including the idle baseline")
    for row in rows:
        lat, bw = float(row["latency_ns"]), float(row["bandwidth_MBps"])
        n = int(row["bw_threads"])
        if (not math.isfinite(lat) or lat <= 0 or not math.isfinite(bw)
                or (n == 0 and bw != 0) or (n > 0 and bw <= 0)):
            raise ValueError(f"{path}: invalid measurement at load {n}")
    return rows


def render_scope(scope, sources, output):
    title, name, labels = SCOPES[scope]
    series, points = [], []
    for label in labels:
        csv_path = case_directory(sources[label], label) / "summary.csv"
        read_sweep(csv_path)
        rows = load_from_summary(csv_path, scope, label)
        # Use the same displayed range as the paper; raw measurements retain 0–31.
        rows = [row for row in rows if 1 <= row["bw_threads"] <= 29]
        series.append((label, rows))
        points.extend(rows)
    setup_style()
    plot_panel({"series": series}, title, output / f"{name}.pdf", show_ylabel=(scope == "device"))
    write_points_csv(output / f"{name}-points.csv", points)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=(*SCOPES, "all"), default="all")
    parser.add_argument("--results", type=Path, help="Override the latest completed matching run for one scope")
    parser.add_argument("--output", type=Path, help="New plot directory (default: timestamp under plots/)")
    args = parser.parse_args()
    reference = args.results is not None and (args.results / "index.json").is_file()
    if args.results and args.scope == "all" and not reference:
        parser.error("Choose one --scope when using --results")
    scopes = list(SCOPES) if args.scope == "all" else [args.scope]
    inputs = {}
    for scope in scopes:
        if scope == "device":
            inputs[scope] = {device: select_results(ROOT.parent / "fig3_bandwidth-latency",
                                                  args.results, devices=[device],
                                                  scope="device" if reference else None)
                             for device in SCOPES[scope][2]}
        else:
            source = select_results(ROOT, args.results, scope=scope)
            inputs[scope] = {label: source for label in SCOPES[scope][2]}
        for label, source in inputs[scope].items():
            read_sweep(case_directory(source, label) / "summary.csv")
    out = plot_output(ROOT, args.output, {f"{scope}/{label}": source
                      for scope, sources in inputs.items() for label, source in sources.items()})
    for scope in scopes:
        render_scope(scope, inputs[scope], out)


if __name__ == "__main__":
    main()
