"""Plot Figure 5(a,b) from a completed cross-SNC run."""
import argparse
import csv
import math
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from reviewer_common import select_results, plot_output

ROOT = Path(__file__).resolve().parent

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import numpy as np


DEVICES = {
    "dimm": ("dimm", 1, 0, "fig5a-dimm", 16, 1),
    "asic-cxl-2": ("asic-cxl-2", 4, 4, "fig5b-asic-cxl-2", 48, 32),
}

BLUE = "#456990"
RED = "#D95F66"
AXIS_BLUE = "#244B73"
AXIS_RED = "#C84E55"
GRID = "#D0D7E2"
MIN_THREADS = 1
MAX_THREADS = 15
LINEWIDTH = 1.9
MARKERSIZE = 3.4
MARKEREVERY = 2


def setup_style():
    matplotlib.rcParams.update(
        {
            "figure.dpi": 300,
            "savefig.dpi": 300,
            "savefig.bbox": "tight",
            "savefig.pad_inches": 0.02,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
        }
    )


def read_sweep(csv_path: Path):
    rows = {}
    with csv_path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        required = {"bw_threads", "bandwidth_MBps", "latency_ns"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f"{csv_path}: expected columns {sorted(required)}")
        for line, row in enumerate(reader, 2):
            try:
                threads = int(row["bw_threads"])
                bw = float(row["bandwidth_MBps"])
                lat = float(row["latency_ns"])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{csv_path}:{line}: invalid measurement") from exc
            if (threads in rows or threads < 0 or threads > MAX_THREADS
                    or not math.isfinite(lat) or lat <= 0
                    or not math.isfinite(bw) or bw < 0
                    or (threads == 0 and bw != 0) or (threads > 0 and bw == 0)):
                raise ValueError(f"{csv_path}:{line}: invalid or duplicate measurement")
            rows[threads] = {"bw_threads": threads, "bandwidth_MBps": bw, "latency_ns": lat}
    if set(rows) != set(range(MAX_THREADS + 1)):
        raise ValueError(f"{csv_path}: expected all 0–{MAX_THREADS} load levels")
    return [rows[n] for n in range(MIN_THREADS, MAX_THREADS + 1)]


def render_device(results: Path, device: str, output_root: Path):
    rows = read_sweep(results / device / "summary.csv")
    out_name = DEVICES[device][3]
    x = [row["bw_threads"] for row in rows]
    bw = [row["bandwidth_MBps"] for row in rows]
    latency = [row["latency_ns"] for row in rows]

    fig, ax_bw = plt.subplots(figsize=(3.8, 1.8))
    ax_lat = ax_bw.twinx()

    ax_bw.plot(
        x,
        bw,
        color=BLUE,
        marker="o",
        markevery=MARKEREVERY,
        linewidth=LINEWIDTH,
        markersize=MARKERSIZE,
        label="BW (GB/s)",
    )
    ax_lat.plot(
        x,
        latency,
        color=RED,
        marker="x",
        markevery=MARKEREVERY,
        linewidth=LINEWIDTH,
        markersize=MARKERSIZE,
        label="Latency (ns)",
    )

    ax_bw.set_xlabel("# of BW Threads", fontsize=12)
    ax_bw.set_ylabel("BW (GB/s)", color=AXIS_BLUE, fontsize=12)
    ax_lat.set_ylabel("Latency (ns)", color=AXIS_RED, fontsize=12)
    ax_bw.yaxis.label.set_y(0.46)
    ax_bw.tick_params(axis="y", labelcolor=AXIS_BLUE)
    ax_lat.tick_params(axis="y", labelcolor=AXIS_RED)
    ax_bw.yaxis.set_major_formatter(ticker.FuncFormatter(lambda value, _: f"{int(value / 1000)}"))

    ax_bw.set_xlim(0, 16)
    ax_bw.set_xticks([0, 4, 8, 12, 16])
    ax_bw.set_ylim(0, 80000)
    ax_bw.set_yticks(np.arange(0, 80001, 20000))
    ax_lat.set_ylim(0, 1200)
    ax_lat.set_yticks([0, 300, 600, 900, 1200])
    ax_bw.margins(x=0, y=0)
    ax_lat.margins(x=0, y=0)
    ax_bw.grid(axis="y", color=GRID, linewidth=0.8, alpha=0.9)
    ax_lat.grid(False)

    fig.tight_layout()
    output_root.mkdir(parents=True, exist_ok=True)
    out_pdf = output_root / f"{out_name}.pdf"
    fig.savefig(out_pdf)
    plt.close(fig)
    print(out_pdf)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=(*DEVICES, "all"), default="all")
    parser.add_argument("--results", type=Path, help="Override the latest completed matching run")
    parser.add_argument("--output", type=Path, help="New plot directory (default: timestamp under plots/)")
    args = parser.parse_args()
    devices = list(DEVICES) if args.device == "all" else [args.device]
    sources = {device: select_results(ROOT, args.results, devices=[device]) for device in devices}
    for device in devices:
        for case in ['']:
            read_sweep(sources[device] / device / case / "summary.csv")
    out = plot_output(ROOT, args.output, sources)
    setup_style()
    for device in devices:
        render_device(sources[device], device, out)


if __name__ == "__main__":
    main()
