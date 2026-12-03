"""Regenerate the cross-machine Pool-CXL plots from archived paper data."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reviewer_common import plot_output
from plot_panel import setup_style, plot_latency_vs_bw, plot_bw_contention

ROOT = Path(__file__).resolve().parent


def validate_data(data):
    with (data / "latency_vs_bw/results.csv").open(newline="") as stream:
        latency = list(csv.DictReader(stream))
    if [int(row["Thread"]) for row in latency] != list(range(1, 24)):
        raise ValueError("Expected the 23 archived latency points")
    values = [(int(row["Thread"]), float(row["Bandwidth_MB_s"]), float(row["Latency_ns"]))
              for row in latency]
    for _, bw, lat in values:
        if not math.isfinite(bw) or bw < 0 or not math.isfinite(lat) or lat <= 0:
            raise ValueError("Invalid latency measurement")
    with (data / "bw_contention/parsed_result_logs.csv").open(newline="") as stream:
        bandwidth = list(csv.DictReader(stream))
    if [int(row["p1_thread_num"]) for row in bandwidth] != [*range(1, 22), 23]:
        raise ValueError("Expected archived bandwidth points 1–21 and 23; point 22 is absent")
    for row in bandwidth:
        if int(row["p0_thread_num"]) != 24:
            raise ValueError("Expected 24 fixed H0 bandwidth threads")
        for column in ("p0_bw_value", "p1_bw_value"):
            if not math.isfinite(float(row[column])) or float(row[column]) <= 0:
                raise ValueError("Invalid bandwidth measurement")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=ROOT / "reference_data",
                        help="Archived data directory (default: bundled reference_data)")
    parser.add_argument("--output", type=Path,
                        help="New plot directory (default: timestamp under plots/)")
    args = parser.parse_args()
    data = args.results.resolve()
    if data == (ROOT / "reference_data").resolve():
        manifest = json.loads((ROOT / "manifest.json").read_text())
        for name, info in manifest["files"].items():
            if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != info["sha256"]:
                raise ValueError(f"Archived file differs from the copied original: {name}")
    validate_data(data)
    print(f"Using archived paper measurements: {data}; no live hardware measurement.")
    out = plot_output(ROOT, args.output, {"archived_data": data})
    record_path = out / "plot-inputs.json"
    record = json.loads(record_path.read_text())
    record["measurement_kind"] = "historical_paper_data"
    record["label_changes"] = ["H0 fixed bandwidth threads: 64 -> 24",
                               "Latency panel uses a host-neutral bandwidth-thread axis"]
    record_path.write_text(json.dumps(record, indent=2) + "\n")
    setup_style()
    plot_latency_vs_bw(data, out)
    plot_bw_contention(data, out)


if __name__ == "__main__":
    main()
