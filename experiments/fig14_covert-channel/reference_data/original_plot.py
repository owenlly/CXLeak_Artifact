#!/usr/bin/env python3
import argparse
import csv
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D


BLUE = "#456990"
RED = "#D95F66"
AXIS_BLUE = "#244B73"
AXIS_RED = "#C84E55"
GRID = "#D0D7E2"
LINEWIDTH = 1.25
MARKERSIZE = 3.4
FRAMEWIDTH = 0.45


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


def style_axes_frame(*axes):
    for ax in axes:
        for spine in ax.spines.values():
            spine.set_linewidth(FRAMEWIDTH)
        ax.tick_params(width=FRAMEWIDTH)


def parse_receiver_signal(path: Path) -> pd.DataFrame:
    rows = []
    first_ns = None
    with path.open(encoding="utf-8") as f:
        for line in f:
            match = re.match(r"\s*(\d+)\s+ns:\s+([\d.]+)\s+cycles\s*$", line)
            if not match:
                continue
            time_ns = int(match.group(1))
            latency_cycles = float(match.group(2))
            if first_ns is None:
                first_ns = time_ns
            rows.append(
                {
                    "sample": len(rows),
                    "time_ms": (time_ns - first_ns) / 1_000_000.0,
                    "latency_cycles": latency_cycles,
                }
            )
    if not rows:
        raise ValueError(f"No receiver signal rows parsed from {path}")
    return pd.DataFrame(rows)


def plot_single_bit(data_path: Path, out_path: Path):
    df = parse_receiver_signal(data_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    fig, ax = plt.subplots(figsize=(2.05, 1.10))
    ax.plot(
        df["sample"],
        df["latency_cycles"],
        color=BLUE,
        marker="o",
        markersize=2.1,
        markevery=2,
        linewidth=1.0,
    )

    zero_positions = [1, 9.5, 13.5, 28, 37]
    one_positions = [5, 19, 23, 32, 41, 46]
    for x in zero_positions:
        ax.text(x, 300, "0", color=AXIS_RED, fontsize=5.8, ha="center", va="center")
    for x in one_positions:
        ax.text(x, 870, "1", color=AXIS_RED, fontsize=5.8, ha="center", va="center")

    ax.set_xlabel("Signal Sample Index", fontsize=7.2, labelpad=1.5)
    ax.set_ylabel("Latency (cycles)", fontsize=7.2, labelpad=1.5)
    ax.set_xlim(0, 50)
    ax.set_xticks([0, 10, 20, 30, 40, 50])
    ax.set_ylim(120, 1050)
    ax.set_yticks([200, 600, 1000])
    ax.tick_params(axis="both", labelsize=6.2, pad=1.0)
    ax.grid(axis="y", color=GRID, linewidth=0.55, alpha=0.9)
    ax.grid(False, axis="x")
    ax.margins(x=0, y=0)
    style_axes_frame(ax)

    fig.tight_layout(pad=0.25)
    fig.savefig(out_path)
    plt.close(fig)
    return df


def parse_sender_buffer_logs(data_dir: Path) -> pd.DataFrame:
    rows = []
    for path in sorted(data_dir.glob("rep_*.log")):
        rep = int(path.stem.split("_", 1)[1])
        sender_buffer_kb = 2 * rep
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                match = re.search(
                    r"Success - Bandwidth:\s*([\d.]+)\s*bps,\s*Lowest Error Rate:\s*([\d.]+)%",
                    line,
                )
                if not match:
                    continue
                rows.append(
                    {
                        "rep": rep,
                        "sender_buffer_kb": sender_buffer_kb,
                        "bandwidth_kbps": float(match.group(1)) / 1000.0,
                        "error_rate_pct": float(match.group(2)),
                    }
                )
    if not rows:
        raise ValueError(f"No success rows parsed from {data_dir}")
    return pd.DataFrame(rows)


def summarize_sender_buffer(raw: pd.DataFrame) -> pd.DataFrame:
    grouped = raw.groupby("sender_buffer_kb", sort=True)
    return grouped.agg(
        bandwidth_kbps_mean=("bandwidth_kbps", "mean"),
        bandwidth_kbps_min=("bandwidth_kbps", "min"),
        bandwidth_kbps_max=("bandwidth_kbps", "max"),
        error_rate_pct_mean=("error_rate_pct", "mean"),
        error_rate_pct_min=("error_rate_pct", "min"),
        error_rate_pct_max=("error_rate_pct", "max"),
        trials=("error_rate_pct", "count"),
    ).reset_index()


def plot_sender_buffer(summary: pd.DataFrame, out_path: Path):
    out_path.parent.mkdir(parents=True, exist_ok=True)

    fig, ax_bw = plt.subplots(figsize=(2.05, 1.10))
    ax_err = ax_bw.twinx()

    x = summary["sender_buffer_kb"]
    bw = summary["bandwidth_kbps_mean"]
    err = summary["error_rate_pct_mean"]
    err_low = err - summary["error_rate_pct_min"]
    err_high = summary["error_rate_pct_max"] - err

    ax_bw.plot(
        x,
        bw,
        color=BLUE,
        marker="o",
        markersize=MARKERSIZE,
        linewidth=LINEWIDTH,
        label="BW",
    )
    ax_err.errorbar(
        x,
        err,
        yerr=[err_low, err_high],
        color=RED,
        marker="x",
        markersize=MARKERSIZE,
        linewidth=LINEWIDTH,
        elinewidth=0.55,
        capsize=2.4,
        label="Error Rate",
    )

    ax_bw.set_xlabel("Sender Buffer Size (KB)", fontsize=7.2, labelpad=1.5)
    ax_bw.set_ylabel("BW (kbps)", color=AXIS_BLUE, fontsize=7.2, labelpad=1.5)
    ax_err.set_ylabel("Error Rate (%)", color=AXIS_RED, fontsize=7.2, labelpad=1.5)
    ax_bw.tick_params(axis="y", labelcolor=AXIS_BLUE, labelsize=6.2, pad=1.0)
    ax_err.tick_params(axis="y", labelcolor=AXIS_RED, labelsize=6.2, pad=1.0)
    ax_bw.tick_params(axis="x", labelsize=6.2, pad=1.0)

    ax_bw.set_xlim(1.5, 16.5)
    ax_bw.set_xticks([2, 4, 8, 16])
    ax_bw.set_ylim(0, 8)
    ax_bw.set_yticks([0, 2, 4, 6, 8])
    ax_err.set_ylim(0, 16)
    ax_err.set_yticks([0, 4, 8, 12, 16])
    ax_bw.margins(x=0, y=0)
    ax_err.margins(x=0, y=0)
    ax_bw.grid(axis="y", color=GRID, linewidth=0.55, alpha=0.9)
    ax_err.grid(False)
    style_axes_frame(ax_bw, ax_err)

    handles = [
        Line2D([0], [0], color=BLUE, marker="o", linestyle="-", linewidth=LINEWIDTH, markersize=MARKERSIZE, label="BW"),
        Line2D([0], [0], color=RED, marker="x", linestyle="-", linewidth=LINEWIDTH, markersize=MARKERSIZE, label="Error Rate"),
    ]
    legend = ax_bw.legend(
        handles=handles,
        loc="upper right",
        fontsize=5.8,
        frameon=True,
        fancybox=False,
        framealpha=0.9,
        borderpad=0.25,
        labelspacing=0.2,
        handletextpad=0.45,
        handlelength=1.35,
        borderaxespad=0.25,
    )
    legend.get_frame().set_linewidth(0.55)

    fig.tight_layout(pad=0.25)
    fig.savefig(out_path)
    plt.close(fig)


def write_csv(path: Path, rows: list[dict] | pd.DataFrame):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(rows, pd.DataFrame):
        rows.to_csv(path, index=False)
        return
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main():
    setup_style()
    script_dir = Path(__file__).resolve().parent
    fig_dir = script_dir.parent

    parser = argparse.ArgumentParser(description="Plot covert-channel Figure 13 panels.")
    parser.add_argument("--single-bit-log", type=Path, default=fig_dir / "data" / "single_bit" / "receiver_signal.log")
    parser.add_argument("--sender-buffer-dir", type=Path, default=fig_dir / "data" / "sender_buffer_size")
    parser.add_argument("--plots-dir", type=Path, default=fig_dir / "plots")
    parser.add_argument("--summary-dir", type=Path, default=fig_dir / "data")
    args = parser.parse_args()

    receiver_df = plot_single_bit(args.single_bit_log, args.plots_dir / "single_bit.pdf")
    write_csv(args.summary_dir / "single_bit_trace.csv", receiver_df)

    sender_raw = parse_sender_buffer_logs(args.sender_buffer_dir)
    sender_summary = summarize_sender_buffer(sender_raw)
    write_csv(args.summary_dir / "sender_buffer_trials.csv", sender_raw)
    write_csv(args.summary_dir / "sender_buffer_summary.csv", sender_summary)
    plot_sender_buffer(sender_summary, args.plots_dir / "performance.pdf")

    print(args.plots_dir / "single_bit.pdf")
    print(args.plots_dir / "performance.pdf")


if __name__ == "__main__":
    main()
