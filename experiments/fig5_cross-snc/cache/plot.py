"""Plot pointer-chase latency and the LLC capacity transition."""
import argparse
import csv
import json
import math
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from reviewer_common import select_results, plot_output

ROOT = Path(__file__).resolve().parent

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

COLORS = {"dimm": "#456990", "asic-cxl-2": "#D95F66"}
LABELS = {"dimm": "Local DIMM", "asic-cxl-2": "Local ASIC-CXL-2"}


def read_rows(path):
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        if not {"size_mib", "latency_ns"}.issubset(reader.fieldnames or []):
            raise ValueError(f"{path}: missing size or latency column")
        rows = []
        for line, row in enumerate(reader, 2):
            try:
                size = int(row["size_mib"])
                latency = float(row["latency_ns"])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{line}: invalid value") from exc
            if size <= 0 or latency <= 0 or not math.isfinite(latency):
                raise ValueError(f"{path}:{line}: invalid measurement")
            rows.append((size, latency))
    rows.sort()
    if not rows or len({size for size, _ in rows}) != len(rows):
        raise ValueError(f"{path}: missing or duplicate sizes")
    return rows


def plot_results(results, output, devices, llc_mib):
    data = {device: read_rows(results / device / "summary.csv") for device in devices}
    plt.rcParams.update({"pdf.fonttype": 42, "savefig.bbox": "tight"})
    fig, axes = plt.subplots(1, 2, figsize=(9.5, 3.5))
    for device, rows in data.items():
        sizes = [size for size, _ in rows]
        values = [latency for _, latency in rows]
        baseline_size = min(sizes, key=lambda size: abs(size - max(4, llc_mib / 16)))
        baseline = dict(rows)[baseline_size]
        axes[0].plot(sizes, values, marker="o", markersize=3, linewidth=1.6,
                     color=COLORS[device], label=LABELS[device])
        axes[1].plot(sizes, [value / baseline for value in values],
                     marker="o", markersize=3, linewidth=1.6,
                     color=COLORS[device], label=LABELS[device])
    for axis in axes:
        axis.set_xscale("log", base=2)
        axis.axvline(llc_mib / 2, color="#777777", linestyle=":", linewidth=1,
                     label="Half LLC")
        axis.axvline(llc_mib, color="#222222", linestyle="--", linewidth=1,
                     label="Full LLC")
        axis.grid(True, which="major", axis="y", color="#D0D7E2", linewidth=0.7)
        axis.set_xlabel("Pointer-chase working set (MiB)")
        axis.set_xlim(min(size for rows in data.values() for size, _ in rows),
                      max(size for rows in data.values() for size, _ in rows))
    axes[0].set_ylabel("Median latency (ns/load)")
    axes[1].set_ylabel("Latency / small working-set latency")
    axes[0].legend(fontsize=8)
    axes[1].legend(fontsize=8)
    fig.tight_layout()
    output.mkdir(parents=True, exist_ok=True)
    path = output / "cache_capacity.pdf"
    fig.savefig(path)
    plt.close(fig)
    print(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("dimm", "asic-cxl-2", "all"), default="all")
    topology_group = parser.add_mutually_exclusive_group()
    topology_group.add_argument("--require-snc2", action="store_true")
    topology_group.add_argument("--require-non-snc", action="store_true")
    parser.add_argument("--results", type=Path, help="Override the latest completed matching run")
    parser.add_argument("--output", type=Path, help="New plot directory (default: timestamp under plots/)")
    args = parser.parse_args()
    devices = ["dimm", "asic-cxl-2"] if args.device == "all" else [args.device]
    snc2 = True if args.require_snc2 else (False if args.require_non_snc else None)
    source = select_results(ROOT, args.results, devices=devices, snc2=snc2)
    info = json.loads((source / "environment.json").read_text())
    if snc2 is not None and info["snc2"] is not snc2:
        parser.error("Saved results do not match the requested SNC2 state")
    out = plot_output(ROOT, args.output, {device: source for device in devices})
    plot_results(source, out, devices, info["llc_mib"])


if __name__ == "__main__":
    main()
