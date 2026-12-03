#!/usr/bin/env python3
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import numpy as np


BLUE = "#456990"
RED = "#D95F66"
AXIS_BLUE = "#244B73"
AXIS_RED = "#C84E55"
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


def draw_panel(rows, output_root, out_name, x_max, ticks):
    x = [row["bw_threads"] for row in rows]
    bw = [row["bandwidth_MBps"] for row in rows]
    latency = [row["latency_ns"] for row in rows]

    fig, ax_bw = plt.subplots(figsize=(3.8, 1.8))
    ax_lat = ax_bw.twinx()
    color_bw = BLUE
    color_lat = RED

    ax_bw.plot(
        x,
        bw,
        color=color_bw,
        marker="o",
        markevery=MARKEREVERY,
        linewidth=LINEWIDTH,
        markersize=MARKERSIZE,
        label="BW (GB/s)",
    )
    ax_lat.plot(
        x,
        latency,
        color=color_lat,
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

    bandwidth_min = 0
    bandwidth_max = 80000
    latency_min = 0
    latency_max = 2400

    ax_bw.set_xlim(0, x_max)
    ax_bw.margins(x=0)
    ax_bw.set_xticks(ticks)
    ax_bw.set_ylim(bandwidth_min, bandwidth_max)
    ax_lat.set_ylim(latency_min, latency_max)
    ax_bw.set_yticks(np.arange(0, bandwidth_max + 1, 20000))
    ax_lat.set_yticks(np.arange(0, latency_max + 1, 600))
    ax_bw.grid(axis="y", color="#D0D7E2", linewidth=0.8, alpha=0.9)
    ax_lat.grid(False)

    fig.tight_layout()
    output_root.mkdir(parents=True, exist_ok=True)
    out_pdf = output_root / f"{out_name}.pdf"
    fig.savefig(out_pdf)
    plt.close(fig)
    print(out_pdf)
