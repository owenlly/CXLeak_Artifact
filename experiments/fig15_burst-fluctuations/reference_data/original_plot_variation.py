#!/usr/bin/env python3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.transforms import Bbox


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
DATA = ROOT / "data" / "cv_tail_summary.csv"
OUT = ROOT / "plots" / "cv_comparison.pdf"
FIGSIZE = (2.05, 1.10)
PANEL_BBOX = Bbox.from_bounds(0, 0, *FIGSIZE)

BLUE = "#456990"
RED = "#D95F66"
GREEN = "#3AAE90"
GRID = "#D0D7E2"
LINEWIDTH = 1.25
MARKERSIZE = 2.6
MARKEREVERY = 2
FRAMEWIDTH = 0.45

SERIES = [
    ("dimm_stride64", "DIMM", BLUE, "o"),
    ("asic-cxl-1_single_ch", "ASIC-CXL-1", RED, "x"),
    ("asic-cxl-2_stride64", "ASIC-CXL-2", GREEN, "^"),
]


def setup_style():
    matplotlib.rcParams.update(
        {
            "figure.dpi": 300,
            "savefig.dpi": 300,
            "savefig.bbox": "tight",
            "savefig.pad_inches": 0.035,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
        }
    )


def style_axes(ax):
    for spine in ax.spines.values():
        spine.set_linewidth(FRAMEWIDTH)
    ax.tick_params(axis="both", width=FRAMEWIDTH, length=2.5, pad=1.2)
    ax.grid(axis="y", color=GRID, linewidth=0.55, alpha=0.9)
    ax.grid(False, axis="x")
    ax.set_axisbelow(True)


def main():
    setup_style()
    df = pd.read_csv(DATA)

    fig, ax = plt.subplots(figsize=FIGSIZE)

    for device, label, color, marker in SERIES:
        sub = df[df["device"] == device].sort_values("threads")
        if sub.empty:
            raise ValueError(f"Missing rows for {device}")
        ax.plot(
            sub["threads"],
            sub["avg_cv"],
            color=color,
            marker=marker,
            markevery=MARKEREVERY,
            linewidth=LINEWIDTH,
            markersize=MARKERSIZE,
            label=label,
        )

    ax.set_xlabel("# of Mem Amplifier Threads", fontsize=7.2, labelpad=1.5)
    ax.set_ylabel("CV", fontsize=7.2, labelpad=1.5)
    ax.set_xlim(0, 12)
    ax.set_xticks([0, 2, 4, 6, 8, 10, 12])
    ax.set_ylim(0, 0.04)
    ax.set_yticks([0.00, 0.01, 0.02, 0.03, 0.04])
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda x, _: f"{x:.2f}"))
    ax.tick_params(axis="both", labelsize=6.2, pad=1.0)
    style_axes(ax)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.subplots_adjust(left=0.24, right=0.98, bottom=0.31, top=0.95)
    fig.savefig(OUT, bbox_inches=PANEL_BBOX, pad_inches=0)
    print(OUT)


if __name__ == "__main__":
    main()
