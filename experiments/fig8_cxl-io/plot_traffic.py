#!/usr/bin/env python3
import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D


COUNTERS = [
    "unc_m2p_rxc_inserts.all",
    "unc_cxlcm_rxc_pack_buf_inserts.mem_data",
]
LEGEND_LABELS = {
    "unc_m2p_rxc_inserts.all": "CXL.io traffic",
    "unc_cxlcm_rxc_pack_buf_inserts.mem_data": "CXL.mem traffic",
}
DURATIONS = [0, 5, 10, 15, 20]
BLUE = "#456990"
RED = "#D95F66"
GRID = "#D0D7E2"
LINEWIDTH = 1.9
MARKERSIZE = 3.4
MARKEREVERY = 1


def setup_style():
    matplotlib.rcParams.update(
        {
            "figure.dpi": 300,
            "savefig.dpi": 300,
            "savefig.bbox": "tight",
            "savefig.pad_inches": 0.05,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
        }
    )


def load_bar_series(path: Path):
    series = {counter: {} for counter in COUNTERS}
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row.get("mode", "").strip() != "bar":
                continue
            if row.get("returncode") != "0":
                continue
            counter = row.get("counter", "").strip()
            if counter not in series:
                continue
            duration = int(row["lat_duration_s"])
            series[counter][duration] = float(row["count"].strip('"'))
    return series


def plot(series, out_path: Path):
    setup_style()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(3.8, 1.8))
    colors = [BLUE, RED]
    markers = ["o", "x"]

    for counter, color, marker in zip(COUNTERS, colors, markers):
        x = [duration for duration in DURATIONS if duration in series[counter]]
        y = [series[counter][duration] for duration in x]
        ax.plot(
            x,
            y,
            color=color,
            marker=marker,
            markersize=MARKERSIZE,
            markevery=MARKEREVERY,
            linewidth=LINEWIDTH,
            label=LEGEND_LABELS[counter],
        )

    ax.set_xlabel("Duration (s)", fontsize=12)
    ax.set_ylabel("Counter value", fontsize=12)
    ax.set_xlim(-0.8, 20.8)
    ax.set_xticks(DURATIONS)
    ax.set_ylim(-120_000, 1_080_000)
    ax.set_yticks([0, 300_000, 600_000, 900_000])
    ax.ticklabel_format(axis="y", style="sci", scilimits=(0, 0))
    ax.margins(x=0, y=0)
    ax.grid(axis="y", color=GRID, linewidth=0.8, alpha=0.9)
    ax.grid(False, axis="x")

    handles = [
        Line2D([0], [0], color=BLUE, marker="o", linestyle="-", linewidth=LINEWIDTH, markersize=MARKERSIZE, label=LEGEND_LABELS[COUNTERS[0]]),
        Line2D([0], [0], color=RED, marker="x", linestyle="-", linewidth=LINEWIDTH, markersize=MARKERSIZE, label=LEGEND_LABELS[COUNTERS[1]]),
    ]
    legend = ax.legend(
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

    fig.tight_layout(pad=0.35)
    fig.savefig(out_path)
    plt.close(fig)

