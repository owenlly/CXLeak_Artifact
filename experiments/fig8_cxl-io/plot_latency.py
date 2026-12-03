#!/usr/bin/env python3
import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import numpy as np
from matplotlib.lines import Line2D


BLUE = "#456990"
RED = "#D95F66"
AXIS_BLUE = "#244B73"
AXIS_RED = "#C84E55"
GRID = "#D0D7E2"
MIN_THREADS = 1
MAX_THREADS = 29
LINEWIDTH = 1.9
MARKERSIZE = 3.4
MARKEREVERY = 2


def setup_style():
    matplotlib.rcParams.update(
        {
            "figure.dpi": 300,
            "savefig.dpi": 300,
            "savefig.bbox": "tight",
            "savefig.pad_inches": 0.09,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
        }
    )


def load_bar_rows(path: Path):
    rows = []
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row.get("mode", "").strip() != "bar":
                continue
            bw_threads = int(row["bw_threads"])
            if bw_threads < MIN_THREADS or bw_threads > MAX_THREADS:
                continue
            rows.append(
                {
                    "bw_threads": bw_threads,
                    "bandwidth_gbps": float(row["bandwidth_MBps"]) / 1000.0,
                    "latency_kcycles": float(row["avg_cycles"]) / 1000.0,
                }
            )
    rows.sort(key=lambda row: row["bw_threads"])
    if not rows:
        raise ValueError(f"No BAR rows found in {path}")
    return rows


def plot(rows, out_path: Path):
    setup_style()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    fig, ax_bw = plt.subplots(figsize=(3.8, 1.8))
    ax_lat = ax_bw.twinx()

    x = [row["bw_threads"] for row in rows]
    bw = [row["bandwidth_gbps"] for row in rows]
    lat = [row["latency_kcycles"] for row in rows]

    ax_bw.plot(
        x,
        bw,
        color=BLUE,
        marker="o",
        markersize=MARKERSIZE,
        markevery=MARKEREVERY,
        linewidth=LINEWIDTH,
    )
    ax_lat.plot(
        x,
        lat,
        color=RED,
        marker="x",
        markersize=MARKERSIZE,
        markevery=MARKEREVERY,
        linewidth=LINEWIDTH,
    )

    ax_bw.set_xlabel("# of BW Threads", fontsize=12)
    ax_bw.set_ylabel("BW (GB/s)", color=AXIS_BLUE, fontsize=12)
    ax_lat.set_ylabel("Latency (kcycles)", color=AXIS_RED, fontsize=12)
    ax_bw.tick_params(axis="y", labelcolor=AXIS_BLUE)
    ax_lat.tick_params(axis="y", labelcolor=AXIS_RED)

    ax_bw.set_xlim(0, 30)
    ax_bw.set_xticks(np.arange(0, 31, 5))
    ax_bw.set_ylim(0, 40)
    ax_bw.set_yticks([0, 10, 20, 30, 40])
    ax_lat.set_ylim(40, 60)
    ax_lat.set_yticks([40, 45, 50, 55, 60])
    ax_lat.yaxis.set_major_formatter(ticker.FuncFormatter(lambda value, _: f"{int(value)}"))

    ax_bw.margins(x=0, y=0)
    ax_lat.margins(x=0, y=0)
    ax_bw.grid(axis="y", color=GRID, linewidth=0.8, alpha=0.9)
    ax_lat.grid(False)

    handles = [
        Line2D([0], [0], color=BLUE, marker="o", linestyle="-", linewidth=LINEWIDTH, markersize=MARKERSIZE, label="CXL.mem BW"),
        Line2D([0], [0], color=RED, marker="x", linestyle="-", linewidth=LINEWIDTH, markersize=MARKERSIZE, label="BAR latency"),
    ]
    legend = ax_bw.legend(
        handles=handles,
        loc="upper left",
        fontsize=8.5,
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

    fig.tight_layout(pad=0.45)
    fig.savefig(out_path)
    plt.close(fig)

