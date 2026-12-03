#!/usr/bin/env python3
import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


BLUE = "#456990"
RED = "#D95F66"
AXIS_BLUE = "#244B73"
AXIS_RED = "#C84E55"
GRID = "#D0D7E2"
MIN_THREADS = 1
MAX_THREADS = 23
X_MAX = 24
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


def load_latency_vs_bw(csv_path: Path):
    rows = []
    with csv_path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            threads = int(row["Thread"])
            if threads < MIN_THREADS or threads > MAX_THREADS:
                continue
            rows.append(
                {
                    "threads": threads,
                    "bandwidth_gbps": float(row["Bandwidth_MB_s"]) / 1000.0,
                    "latency_ns": float(row["Latency_ns"]),
                }
            )
    rows.sort(key=lambda row: row["threads"])
    return rows


def load_bw_contention(csv_path: Path):
    rows = []
    with csv_path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            threads = int(row["p1_thread_num"])
            if threads < MIN_THREADS or threads > MAX_THREADS:
                continue
            rows.append(
                {
                    "h1_threads": threads,
                    "h0_fixed_bw_gbps": float(row["p0_bw_value"]) / 1000.0,
                    "h1_bw_gbps": float(row["p1_bw_value"]) / 1000.0,
                }
            )
    rows.sort(key=lambda row: row["h1_threads"])
    return rows


def plot_latency_vs_bw(data_root: Path, output_root: Path):
    rows = load_latency_vs_bw(data_root / "latency_vs_bw" / "results.csv")
    x = [row["threads"] for row in rows]
    bw = [row["bandwidth_gbps"] for row in rows]
    latency = [row["latency_ns"] for row in rows]

    fig, ax_bw = plt.subplots(figsize=(3.8, 1.8))
    ax_lat = ax_bw.twinx()

    ax_bw.plot(x, bw, color=BLUE, marker="o", markevery=MARKEREVERY, linewidth=LINEWIDTH, markersize=MARKERSIZE)
    ax_lat.plot(x, latency, color=RED, marker="x", markevery=MARKEREVERY, linewidth=LINEWIDTH, markersize=MARKERSIZE)

    ax_bw.set_xlabel("# of H1 BW Threads", fontsize=12)
    ax_bw.set_ylabel("BW (GB/s)", color=AXIS_BLUE, fontsize=12)
    ax_lat.set_ylabel("Latency (ns)", color=AXIS_RED, fontsize=12)
    ax_bw.tick_params(axis="y", labelcolor=AXIS_BLUE)
    ax_lat.tick_params(axis="y", labelcolor=AXIS_RED)
    ax_bw.set_xlim(0, X_MAX)
    ax_bw.set_xticks([0, 6, 12, 18, 24])
    ax_bw.set_ylim(0, 80)
    ax_bw.set_yticks([0, 20, 40, 60, 80])
    ax_lat.set_ylim(400, 1200)
    ax_lat.set_yticks([400, 600, 800, 1000, 1200])
    ax_bw.margins(x=0, y=0)
    ax_lat.margins(x=0, y=0)
    ax_bw.grid(axis="y", color=GRID, linewidth=0.8, alpha=0.9)
    ax_lat.grid(False)

    fig.tight_layout()
    output_root.mkdir(parents=True, exist_ok=True)
    out_pdf = output_root / "latency_vs_bw.pdf"
    fig.savefig(out_pdf)
    plt.close(fig)
    print(out_pdf)


def plot_bw_contention(data_root: Path, output_root: Path):
    rows = load_bw_contention(data_root / "bw_contention" / "parsed_result_logs.csv")
    x = [row["h1_threads"] for row in rows]
    h0_fixed_bw = [row["h0_fixed_bw_gbps"] for row in rows]
    h1_bw = [row["h1_bw_gbps"] for row in rows]

    fig, ax = plt.subplots(figsize=(3.8, 1.8))
    ax.plot(
        x,
        h0_fixed_bw,
        color=BLUE,
        marker="o",
        markevery=MARKEREVERY,
        linewidth=LINEWIDTH,
        markersize=MARKERSIZE,
        label="H0 BW (64 threads)",
    )
    ax.plot(x, h1_bw, color=RED, marker="x", markevery=MARKEREVERY, linewidth=LINEWIDTH, markersize=MARKERSIZE, label="H1 BW")

    ax.set_xlabel("# of H1 BW Threads", fontsize=12)
    ax.set_ylabel("BW (GB/s)", fontsize=12)
    ax.set_xlim(0, X_MAX)
    ax.set_xticks([0, 6, 12, 18, 24])
    ax.set_ylim(0, 40)
    ax.set_yticks(np.arange(0, 41, 10))
    ax.margins(x=0, y=0)
    ax.grid(axis="y", color=GRID, linewidth=0.8, alpha=0.9)
    legend = ax.legend(
        loc="upper right",
        ncol=1,
        fontsize=8,
        frameon=True,
        fancybox=False,
        framealpha=0.9,
        borderpad=0.34,
        labelspacing=0.25,
        handletextpad=0.55,
        handlelength=1.6,
        borderaxespad=0.25,
    )
    legend.get_frame().set_linewidth(0.8)

    fig.tight_layout()
    output_root.mkdir(parents=True, exist_ok=True)
    out_pdf = output_root / "bw_contention.pdf"
    fig.savefig(out_pdf)
    plt.close(fig)
    print(out_pdf)


def main():
    parser = argparse.ArgumentParser(description="Generate Pool-CXL cross-machine plots.")
    script_dir = Path(__file__).resolve().parent
    experiment_dir = script_dir.parent
    parser.add_argument("--data-root", type=Path, default=experiment_dir / "data")
    parser.add_argument("--output-root", type=Path, default=experiment_dir / "plots")
    args = parser.parse_args()

    setup_style()
    plot_latency_vs_bw(args.data_root, args.output_root)
    plot_bw_contention(args.data_root, args.output_root)


if __name__ == "__main__":
    main()
