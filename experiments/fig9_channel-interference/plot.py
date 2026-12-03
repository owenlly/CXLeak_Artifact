#!/usr/bin/env python3
import argparse
import csv
import re
import json
import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reviewer_common import select_results, plot_output, case_directory
ROOT = Path(__file__).resolve().parent
DEVICES = ("dimm", "asic-cxl-1")


BLUE = "#456990"
RED = "#D95F66"
GREEN = "#2FAE9B"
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
            "savefig.pad_inches": 0.05,
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
        }
    )


def load_rows(path: Path):
    rows = []
    fixed_threads = None
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if not row.get("batch2_threads"):
                continue
            swept_threads = int(row["batch2_threads"])
            if swept_threads < MIN_THREADS or swept_threads > MAX_THREADS:
                continue
            if fixed_threads is None:
                match = re.search(r"batch1_threads=(\d+)", row.get("summary_line", ""))
                if match:
                    fixed_threads = int(match.group(1))
            rows.append(
                {
                    "swept_threads": swept_threads,
                    "fixed_bw_gbps": float(row["batch1_bw_MBps"]) / 1000.0,
                    "swept_bw_gbps": float(row["batch2_bw_MBps"]) / 1000.0,
                    "total_bw_gbps": float(row["total_bw_MBps"]) / 1000.0,
                }
            )
    rows.sort(key=lambda row: row["swept_threads"])
    if not rows:
        raise ValueError(f"No rows found in {path}")
    return rows, fixed_threads


def plot_one(input_csv: Path, output: Path, y_max: float = 90.0, y_ticks=None):
    rows, fixed_threads = load_rows(input_csv)
    setup_style()
    output.parent.mkdir(parents=True, exist_ok=True)

    x = [row["swept_threads"] for row in rows]
    fixed_bw = [row["fixed_bw_gbps"] for row in rows]
    swept_bw = [row["swept_bw_gbps"] for row in rows]
    total_bw = [row["total_bw_gbps"] for row in rows]

    fig, ax = plt.subplots(figsize=(3.8, 1.8))
    fixed_label = f"Ch 0 ({fixed_threads} threads)" if fixed_threads else "Ch 0"

    ax.plot(
        x,
        fixed_bw,
        color=BLUE,
        marker="o",
        markevery=MARKEREVERY,
        markersize=MARKERSIZE,
        linewidth=LINEWIDTH,
        label=fixed_label,
    )
    ax.plot(
        x,
        swept_bw,
        color=RED,
        marker="x",
        markevery=MARKEREVERY,
        markersize=MARKERSIZE,
        linewidth=LINEWIDTH,
        label="Ch 1",
    )
    ax.plot(
        x,
        total_bw,
        color=GREEN,
        marker="^",
        markevery=MARKEREVERY,
        markersize=MARKERSIZE,
        linewidth=LINEWIDTH,
        label="Total",
    )

    ax.set_xlabel("# of Ch 1 Threads", fontsize=12)
    ax.set_ylabel("BW (GB/s)", fontsize=12)
    ax.set_xlim(0, 16)
    ax.margins(x=0)
    ax.set_xticks(np.arange(0, 17, 2))
    ax.set_ylim(-0.03 * y_max, y_max)
    ax.set_yticks(y_ticks if y_ticks is not None else [0, 30, 60, 90])
    ax.yaxis.set_major_formatter(ticker.FuncFormatter(lambda value, _: f"{int(value)}"))
    ax.grid(axis="y", color=GRID, linewidth=0.8, alpha=0.9)
    ax.grid(False, axis="x")

    legend = ax.legend(
        loc="upper center",
        ncol=3,
        fontsize=8.5,
        frameon=True,
        fancybox=False,
        framealpha=0.9,
        borderpad=0.34,
        labelspacing=0.25,
        handletextpad=0.55,
        handlelength=1.6,
        borderaxespad=0.25,
        columnspacing=0.9,
    )
    legend.get_frame().set_linewidth(0.8)

    fig.tight_layout(pad=0.35)
    fig.savefig(output)
    plt.close(fig)
    print(output)


SUMMARY = re.compile(
    r"SUMMARY: batch1_threads=16, batch1_channel=0, batch1_bw=([0-9.]+) MB/s, "
    r"batch2_threads=(\d+), batch2_channel=1, batch2_bw=([0-9.]+) MB/s, total_bw=([0-9.]+) MB/s"
)


def validate_run(directory, device, *, require_logs=True):
    """Reject partial sweeps, wrong placement/configuration and malformed results."""
    with (directory / "summary.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    if [int(row["batch2_threads"]) for row in rows] != list(range(17)):
        raise ValueError("Expected the complete 0–16 thread sweep, without duplicate points")
    for row in rows:
        threads = int(row["batch2_threads"])
        values = [float(row[key]) for key in ("batch1_bw_MBps", "batch2_bw_MBps", "total_bw_MBps")]
        if any(not math.isfinite(v) or v < 0 for v in values):
            raise ValueError("Non-finite or negative bandwidth")
        fixed, swept, total = values
        if fixed <= 0 or (swept != 0 if threads == 0 else swept <= 0) or abs(fixed + swept - total) > .021:
            raise ValueError("Invalid per-batch or total bandwidth")
        match = SUMMARY.fullmatch(row["summary_line"])
        if not match or int(match[2]) != threads or [float(match[k]) for k in (1, 3, 4)] != values:
            raise ValueError("CSV disagrees with the benchmark SUMMARY")
        if not require_logs:
            continue
        log = (directory / f"logs/batch2_threads_{threads}.log").read_text()
        if log.count(row["summary_line"]) != 1:
            raise ValueError("Missing or repeated raw SUMMARY")
        expected = {"Duration": "20 s", "Buffer size/thread": "256 MB", "Total threads": str(16 + threads)}
        for batch, count in ((1, 16), (2, threads)):
            node = batch - 1 if device == "dimm" else 2
            stride = 64 if device == "dimm" else 128
            cores = range(0, 16) if batch == 1 else range(16, 16 + count)
            expected.update({f"batch{batch} {key}": value for key, value in {
                "threads": str(count), "cores": ",".join(map(str, cores)) if count else "(none)",
                "NUMA node": str(node), "stride": f"{stride} bytes",
                "channel": f"{batch - 1} ({'ignored, stride < 128' if device == 'dimm' else 'active'})",
                "pattern": "sequential", "R/W mode": "read", "msleep": "0 ms",
                "chain len": str(256 * 1024**2 // stride),
            }.items()})
        for key, value in expected.items():
            if not re.search(r"^\s*" + re.escape(key) + r"\s*:\s*" + re.escape(value) + r"$", log, re.M):
                raise ValueError(f"Wrong {key} in point {threads}; expected {value}")
        for phase in ("before", "after"):
            placements = re.findall(rf"^PLACEMENT: phase={phase}, node=(\d+), pages=65536, aligned_128=1$", log, re.M)
            expected_nodes = ["0"] * 16 + ["1"] * threads if device == "dimm" else ["2"] * (16 + threads)
            if sorted(placements) != sorted(expected_nodes):
                raise ValueError(f"Missing or incorrect {phase} NUMA checks in point {threads}")
    return rows


def plot_device(directory, device, out):
    validate_run(directory, device)
    panel, y_max, ticks = ("a", 100, [0, 25, 50, 75, 100]) if device == "dimm" else ("b", 40, [0, 10, 20, 30, 40])
    for extension in ("pdf", "png"):
        plot_one(directory / "summary.csv", out / f"fig9{panel}-{device}.{extension}", y_max, ticks)


def main():
    parser = argparse.ArgumentParser(description="Plot Figure 9 from completed Titan measurements.")
    parser.add_argument("--device", required=True, choices=DEVICES)
    parser.add_argument("--results", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    results = select_results(ROOT, args.results, devices=[args.device], snc2=args.device == "dimm")
    validate_run(case_directory(results, args.device), args.device)
    out = plot_output(ROOT, args.output, {args.device: results})
    plot_device(case_directory(results, args.device), args.device, out)


if __name__ == "__main__":
    main()

