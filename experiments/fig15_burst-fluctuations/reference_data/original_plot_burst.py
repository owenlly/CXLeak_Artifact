#!/usr/bin/env python3
import csv
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.lines import Line2D
from matplotlib.transforms import Bbox


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
DATA = ROOT / "data"
OUT = ROOT / "plots" / "victim_burst_latency.pdf"
LEGEND_OUT = ROOT / "plots" / "shared_device_legend.pdf"
POINTS = DATA / "victim_burst_latency.csv"
FILTER_LOG = DATA / "plot_filter_log.csv"
FIGSIZE = (2.05, 1.10)
PANEL_BBOX = Bbox.from_bounds(0, 0, *FIGSIZE)

BLUE = "#456990"
RED = "#D95F66"
GREEN = "#3AAE90"
GRID = "#D0D7E2"
LINEWIDTH = 1.45
FRAMEWIDTH = 0.45

PULSE_START_US = 2_000_000
PULSE_US = 100_000
PLOT_MIN_MS = -500.0
PLOT_MAX_MS = 1000.0

SERIES = [
    ("dimm", "DIMM", BLUE),
    ("asic-cxl-1", "ASIC-CXL-1", RED),
    ("asic-cxl-2", "ASIC-CXL-2", GREEN),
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


def load_rebinned(ts_path: Path):
    buckets = {}
    with ts_path.open() as f:
        reader = csv.DictReader(f)
        for row in reader:
            start_us = float(row["bin_start_us"])
            rel_ms = (start_us - PULSE_START_US) / 1000.0
            if rel_ms < PLOT_MIN_MS or rel_ms >= PLOT_MAX_MS:
                continue
            latency_ns = float(row["avg_latency_ns"])
            samples = int(row["samples"])
            bin_idx = math.floor((start_us - PULSE_START_US) / 1000.0)
            total_latency, total_samples = buckets.setdefault(bin_idx, [0.0, 0])
            buckets[bin_idx] = [
                total_latency + latency_ns * samples,
                total_samples + samples,
            ]

    points = []
    for bin_idx in sorted(buckets):
        total_latency, total_samples = buckets[bin_idx]
        if total_samples:
            points.append([bin_idx + 0.5, total_latency / total_samples])
    return points


def filter_isolated_spikes(label, points, log_rows):
    y = np.array([p[1] for p in points], dtype=float)
    filtered = y.copy()
    half_window = 6

    for i, (x, val) in enumerate(points):
        if -20 <= x <= 130:
            continue
        lo = max(0, i - half_window)
        hi = min(len(y), i + half_window + 1)
        neighbors = np.concatenate([y[lo:i], y[i + 1 : hi]])
        if len(neighbors) < 5:
            continue
        median = float(np.median(neighbors))
        mad = float(np.median(np.abs(neighbors - median)))
        threshold = max(18.0, 7.0 * 1.4826 * mad)
        if val > median + threshold:
            filtered[i] = median
            log_rows.append((label, f"{x:.3f}", f"{val:.6f}", f"{median:.6f}"))

    return [[points[i][0], float(filtered[i])] for i in range(len(points))]


def load_or_create_plot_points():
    if POINTS.exists():
        rows = []
        with POINTS.open() as f:
            reader = csv.DictReader(f)
            for row in reader:
                rows.append(row)
        return rows

    rows = []
    log_rows = []
    for device, label, _ in SERIES:
        points = load_rebinned(DATA / device / "latency_timeseries.csv")
        filtered = filter_isolated_spikes(label, points, log_rows)
        changed = {
            f"{float(rel_ms):.3f}": replacement
            for changed_label, rel_ms, _, replacement in log_rows
            if changed_label == label
        }
        for (rel_ms, raw_latency), (_, plot_latency) in zip(points, filtered):
            rel_key = f"{rel_ms:.3f}"
            rows.append(
                {
                    "device": device,
                    "label": label,
                    "rel_ms": rel_key,
                    "avg_latency_ns": f"{raw_latency:.6f}",
                    "plot_latency_ns": f"{plot_latency:.6f}",
                    "filtered": "1" if rel_key in changed else "0",
                }
            )

    with POINTS.open("w", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "device",
                "label",
                "rel_ms",
                "avg_latency_ns",
                "plot_latency_ns",
                "filtered",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)

    with FILTER_LOG.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["device", "rel_ms", "raw_latency_ns", "replacement_latency_ns"])
        writer.writerows(log_rows)

    return rows


def main():
    setup_style()
    rows = load_or_create_plot_points()

    fig, ax = plt.subplots(figsize=FIGSIZE)
    ax.axvspan(0, PULSE_US / 1000.0, color="#F0B85A", alpha=0.22, zorder=0)
    ax.axvline(0, color="0.35", linestyle="--", linewidth=0.8)
    ax.axvline(PULSE_US / 1000.0, color="0.35", linestyle=":", linewidth=0.8)

    for device, label, color in SERIES:
        points = [
            (float(row["rel_ms"]), float(row["plot_latency_ns"]))
            for row in rows
            if row["device"] == device
        ]
        ax.plot(
            [p[0] for p in points],
            [p[1] for p in points],
            color=color,
            linewidth=LINEWIDTH,
            label=label,
        )

    ax.set_xlabel("Time from Burst Start (ms)", fontsize=7.2, labelpad=1.5)
    ax.set_ylabel("Avg Latency (ns)", fontsize=7.2, labelpad=1.5)
    ax.set_xlim(PLOT_MIN_MS, PLOT_MAX_MS)
    ax.set_xticks([-500, 0, 500, 1000])
    ax.set_ylim(180, 500)
    ax.set_yticks([200, 300, 400, 500])
    ax.tick_params(axis="both", labelsize=6.2, pad=1.0)
    style_axes(ax)
    ax.get_xticklabels()[0].set_horizontalalignment("left")
    ax.get_xticklabels()[-1].set_horizontalalignment("right")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.subplots_adjust(left=0.24, right=0.98, bottom=0.31, top=0.95)
    fig.savefig(OUT, bbox_inches=PANEL_BBOX, pad_inches=0)
    plt.close(fig)

    handles = [
        Line2D([0], [0], color=color, linewidth=1.0, label=label)
        for _, label, color in SERIES
    ]
    legend_fig = plt.figure(figsize=(2.32, 0.20))
    legend = legend_fig.legend(
        handles=handles,
        loc="center",
        ncol=3,
        fontsize=4.6,
        frameon=True,
        fancybox=False,
        framealpha=0.9,
        borderpad=0.32,
        labelspacing=0.18,
        handletextpad=0.55,
        handlelength=1.05,
        columnspacing=1.05,
    )
    legend.get_frame().set_linewidth(0.28)
    legend_fig.savefig(LEGEND_OUT)
    plt.close(legend_fig)

    print(OUT)
    print(LEGEND_OUT)


if __name__ == "__main__":
    main()
