#!/usr/bin/env python3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.transforms import Bbox


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
DATA = ROOT / "data"
OUT = ROOT / "plots" / "website_fingerprints.pdf"

BLUE = "#456990"
GRID = "#D0D7E2"
POINT_SIZE = 0.42
FRAMEWIDTH = 0.45
FIGSIZE = (3.32, 0.90)
PANEL_BBOX = Bbox.from_bounds(0, 0, *FIGSIZE)

SITES = [
    ("google.com", "google.com"),
    ("baidu.com", "baidu.com"),
]


def setup_style():
    matplotlib.rcParams.update(
        {
            "figure.dpi": 300,
            "savefig.dpi": 300,
            "savefig.bbox": "tight",
            "savefig.pad_inches": 0.03,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
        }
    )


def load_trace(site):
    df = pd.read_csv(DATA / f"{site}.csv")
    df["time_s"] = (df["time_ns"] - df["time_ns"].iloc[0]) / 1_000_000_000.0
    df["plot_latency_ns"] = df["latency_ns"] - 340
    return df


def style_axes(ax):
    for spine in ax.spines.values():
        spine.set_linewidth(FRAMEWIDTH)
    ax.tick_params(axis="both", width=FRAMEWIDTH, length=2.2, pad=1.0)
    ax.grid(axis="y", color=GRID, linewidth=0.45, alpha=0.9)
    ax.grid(False, axis="x")
    ax.set_axisbelow(True)


def main():
    setup_style()
    fig, axes = plt.subplots(1, 2, figsize=FIGSIZE, sharex=True, sharey=True)

    for idx, (site, label) in enumerate(SITES):
        ax = axes.flat[idx]
        df = load_trace(site)
        ax.scatter(
            df["time_s"],
            df["plot_latency_ns"],
            color=BLUE,
            s=POINT_SIZE,
            alpha=0.88,
            linewidths=0,
        )
        ax.text(
            0.03,
            0.94,
            f"({chr(ord('a') + idx)}) {label}",
            transform=ax.transAxes,
            fontsize=6.2,
            fontweight="bold",
            ha="left",
            va="top",
        )
        ax.set_xlim(0, 16)
        ax.set_ylim(400, 480)
        ax.set_xticks([0, 4, 8, 12, 16])
        ax.set_yticks([400, 440, 480])
        ax.tick_params(axis="both", labelsize=5.8)
        style_axes(ax)

    axes[0].set_ylabel("Latency (ns)", fontsize=6.8, labelpad=1.4)
    for ax in axes:
        ax.set_xlabel("Time (s)", fontsize=6.8, labelpad=1.2)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.subplots_adjust(left=0.11, right=0.985, bottom=0.28, top=0.97, wspace=0.16)
    fig.savefig(OUT, bbox_inches=PANEL_BBOX, pad_inches=0)
    plt.close(fig)


if __name__ == "__main__":
    main()
