"""Plot DIMM latency under same-socket and remote-socket CXL interference."""
import argparse
import csv
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reviewer_common import select_results, plot_output

ROOT = Path(__file__).resolve().parent

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt


def draw(csv_path, output, bw_mode):
    with csv_path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    placements = {name: sorted((r for r in rows if r["placement"] == name),
                               key=lambda r: int(r["bw_threads"]))
                  for name in ("same-socket", "remote-socket")}
    for name, group in placements.items():
        if [int(r["bw_threads"]) for r in group] != [0, 4, 8, 16, 31]:
            raise ValueError(f"Incomplete {name} measurements in {csv_path}")
    plt.rcParams.update({"pdf.fonttype": 42, "savefig.bbox": "tight"})
    fig, axes = plt.subplots(1, 2, figsize=(8.7, 3.2))
    for name, group in placements.items():
        x = [int(r["bw_threads"]) for r in group]
        y = [float(r["latency_ns"]) for r in group]
        label = "Same socket" if name == "same-socket" else "Remote socket"
        color = "#D95F66" if name == "same-socket" else "#456990"
        axes[0].plot(x, y, marker="o", color=color, label=label)
        axes[1].plot(x, [value / y[0] for value in y], marker="o", color=color, label=label)
    axes[0].set_ylabel("DIMM latency (ns)")
    axes[1].set_ylabel("DIMM latency / own idle baseline")
    for axis in axes:
        axis.set_xlabel(f"CXL {bw_mode}-bandwidth threads")
        axis.set_xticks([0, 4, 8, 16, 31])
        axis.grid(axis="y", color="#D0D7E2", linewidth=0.7)
        axis.legend(frameon=False)
    fig.tight_layout()
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output)
    plt.close(fig)
    print(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bw-mode", choices=("read", "write"), help="Mode to redraw (default: write)")
    parser.add_argument("--results", type=Path, help="Override the latest completed matching run")
    parser.add_argument("--output", type=Path, help="New plot directory (default: timestamp under plots/)")
    args = parser.parse_args()
    source = select_results(ROOT, args.results, bw_mode=args.bw_mode or "write")
    environment = json.loads((source / "environment.json").read_text())
    mode = environment["parameters"]["BW_RW"]
    if args.bw_mode and mode != args.bw_mode:
        parser.error("The specified results use a different bandwidth mode")
    out = plot_output(ROOT, args.output, {mode: source})
    draw(source / "summary.csv", out / "cross_device_interference.pdf", mode)


if __name__ == "__main__":
    main()
