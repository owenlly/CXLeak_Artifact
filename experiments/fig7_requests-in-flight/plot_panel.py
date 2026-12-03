#!/usr/bin/env python3
import argparse
import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.transforms import Bbox


BYTES_PER_MIB = 1024.0 * 1024.0
NS_PER_S = 1_000_000_000.0
BLOCK_SIZE_BYTES = 64.0
FIG_WIDTH_IN = 1.18
FIG_HEIGHT_IN = 0.92
MIN_THREADS = 1
MAX_THREADS = 29
X_MAX = 30
BLUE = "#456990"
RED = "#D95F66"
GREEN = "#2FAE9B"
LINEWIDTH = 0.9
MARKERSIZE = 1.6
MARKEREVERY = 4


STYLES = {
    "dimm": {"color": BLUE, "marker": "o", "linestyle": "-"},
    "asic-cxl-1": {"color": RED, "marker": "x", "linestyle": "-"},
    "asic-cxl-2": {"color": GREEN, "marker": "^", "linestyle": "-"},
    "same-channel": {"color": RED, "marker": "x", "linestyle": "-"},
    "cross-channel": {"color": BLUE, "marker": "o", "linestyle": "-"},
    "cross-device": {"color": BLUE, "marker": "o", "linestyle": "-"},
}

LEGEND_LABELS = {
    "dimm": "DIMM",
    "asic-cxl-1": "AC-1",
    "asic-cxl-2": "AC-2",
    "same-channel": "Same channel",
    "cross-channel": "Cross channel",
    "cross-device": "BW: AC-1 #1\nLat: AC-1 #2",
}

DEVICE_SATURATION_MARKERS = [
    {"x": 4, "color": RED, "dash_offset": 0},
    {"x": 4, "color": GREEN, "dash_offset": 1.2},
    {"x": 8, "color": BLUE, "dash_offset": 0},
]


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


def read_csv_rows(path: Path):
    with path.open(newline="", encoding="utf-8") as f:
        return [row for row in csv.DictReader(f) if row.get("bw_threads")]


def load_from_summary(path: Path, panel: str, series: str):
    rows = read_csv_rows(path)
    idle = next((row for row in rows if int(row["bw_threads"]) == 0), None)
    if idle is None:
        raise ValueError(f"Missing bw_threads=0 row in {path}")
    idle_latency_ns = float(idle["latency_ns"])

    out = []
    for row in rows:
        bw_threads = int(row["bw_threads"])
        latency_ns = float(row["latency_ns"])
        bandwidth_mibps = float(row["bandwidth_MBps"])
        request_rate_rps = bandwidth_mibps * BYTES_PER_MIB / BLOCK_SIZE_BYTES
        queueing_latency_ns = max(latency_ns - idle_latency_ns, 0.0)
        queue_inflight = request_rate_rps * queueing_latency_ns / NS_PER_S
        out.append(
            {
                "panel": panel,
                "series": series,
                "bw_threads": bw_threads,
                "idle_latency_ns": idle_latency_ns,
                "latency_ns": latency_ns,
                "queueing_latency_ns": queueing_latency_ns,
                "bandwidth_MBps": bandwidth_mibps,
                "request_rate_Mrps": request_rate_rps / 1_000_000.0,
                "queue_inflight": queue_inflight,
                "source_csv": str(path),
            }
        )
    return sorted(out, key=lambda row: row["bw_threads"])


def write_points_csv(path: Path, rows):
    fields = [
        "panel",
        "series",
        "bw_threads",
        "idle_latency_ns",
        "latency_ns",
        "queueing_latency_ns",
        "bandwidth_MBps",
        "request_rate_Mrps",
        "queue_inflight",
        "source_csv",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    key: round(row[key], 6) if isinstance(row[key], float) else row[key]
                    for key in fields
                }
            )


def plot_panel(panel, title: str, output: Path, show_ylabel: bool):
    fig, ax = plt.subplots(figsize=(FIG_WIDTH_IN, FIG_HEIGHT_IN))
    ymax = 0.0

    for label, rows in panel["series"]:
        style = STYLES[label]
        x = [row["bw_threads"] for row in rows]
        y = [row["queue_inflight"] for row in rows]
        ymax = max(ymax, max(y))
        ax.plot(
            x,
            y,
            color=style["color"],
            marker=style["marker"],
            markevery=MARKEREVERY,
            linewidth=LINEWIDTH,
            markersize=MARKERSIZE,
            markeredgewidth=0.7,
            linestyle=style["linestyle"],
            label=LEGEND_LABELS[label],
        )

    if title == "Device-level":
        for marker in DEVICE_SATURATION_MARKERS:
            ax.axvline(
                marker["x"],
                color=marker["color"],
                linewidth=0.55,
                linestyle=(marker["dash_offset"], (2.0, 1.6)),
                alpha=0.95,
                zorder=0,
            )

    ax.set_xlim(0, X_MAX)
    ax.set_xticks([0, 15, 30])
    ax.margins(x=0)
    if title == "CPU-side path":
        ax.set_ylim(-1.25, 16.25)
        ax.set_yticks([0, 5, 10, 15])
    else:
        ax.set_ylim(-50, 650)
        ax.set_yticks([0, 200, 400, 600])
    ax.set_xlabel("# of BW Threads", fontsize=5.8, labelpad=1.0)
    if show_ylabel:
        ax.set_ylabel("Requests in Flight", fontsize=5.4, labelpad=1.4)
    ax.tick_params(axis="both", labelsize=5.4, pad=1.0, width=0.35, length=2.0)
    ax.grid(axis="y", color="#D0D7E2", linewidth=0.3, alpha=0.9)
    for spine in ax.spines.values():
        spine.set_linewidth(0.45)
    legend = ax.legend(
        loc="upper left",
        ncol=1,
        fontsize=4.5,
        frameon=True,
        fancybox=False,
        framealpha=0.9,
        borderpad=0.22,
        labelspacing=0.05,
        handlelength=0.78,
        handletextpad=0.30,
        borderaxespad=0.2,
    )
    legend.get_frame().set_linewidth(0.35)

    fig.subplots_adjust(left=0.28, right=0.92, bottom=0.27, top=0.95)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(
        output,
        bbox_inches=Bbox.from_bounds(0, 0, FIG_WIDTH_IN, FIG_HEIGHT_IN),
        pad_inches=0,
    )
    plt.close(fig)
    print(output)


