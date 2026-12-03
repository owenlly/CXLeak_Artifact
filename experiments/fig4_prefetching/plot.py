"""Draw Figure 4(c,d) from live ASIC-CXL measurements."""
import argparse
import csv
import math
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reviewer_common import select_results, plot_output

ROOT = Path(__file__).resolve().parent

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FuncFormatter
import numpy as np

DEVICES = {
    "asic-cxl-1": ("asic-cxl-1", 2, "fig4c-asic-cxl-1", 32, 1),
    "asic-cxl-2": ("asic-cxl-2", 4, "fig4d-asic-cxl-2", 0, 33),
}
BLUE, RED = "#456990", "#D95F66"
AXIS_BLUE, AXIS_RED = "#244B73", "#C84E55"


def read_sweep(path):
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        required = {"bw_threads", "latency_ns", "bandwidth_MBps"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f"{path}: expected columns {sorted(required)}")
        rows = {}
        for line, row in enumerate(reader, 2):
            try:
                n = int(row["bw_threads"])
                latency = float(row["latency_ns"])
                bandwidth = float(row["bandwidth_MBps"])
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{path}:{line}: invalid measurement") from exc
            if (n in rows or n < 0 or not math.isfinite(latency) or latency <= 0
                    or not math.isfinite(bandwidth) or bandwidth < 0 or (n and bandwidth == 0)):
                raise ValueError(f"{path}:{line}: duplicate load or invalid measurement")
            rows[n] = dict(bw_threads=n, latency_ns=latency, bandwidth_MBps=bandwidth)
    missing = sorted(set(range(1, 30)) - rows.keys())
    if missing:
        raise ValueError(f"{path}: missing plotted loads {missing}")
    return [rows[n] for n in range(1, 30)]


def draw_panel(sweeps, output, latency_max):
    fig, ax_bw = plt.subplots(figsize=(3.8, 1.8))
    ax_lat = ax_bw.twinx()
    for rows, linestyle in sweeps:
        x = [row["bw_threads"] for row in rows]
        ax_bw.plot(x, [row["bandwidth_MBps"] for row in rows], color=BLUE,
                   linestyle=linestyle, marker="o", markevery=2, linewidth=1.9, markersize=3.4)
        ax_lat.plot(x, [row["latency_ns"] for row in rows], color=RED,
                    linestyle=linestyle, marker="x", markevery=2, linewidth=1.9, markersize=3.4)
    ax_bw.set_xlabel("# of BW Threads", fontsize=12)
    ax_bw.set_ylabel("BW (GB/s)", color=AXIS_BLUE, fontsize=12)
    ax_lat.set_ylabel("Latency (ns)", color=AXIS_RED, fontsize=12)
    ax_bw.yaxis.label.set_y(0.46)
    ax_bw.tick_params(axis="y", labelcolor=AXIS_BLUE)
    ax_lat.tick_params(axis="y", labelcolor=AXIS_RED)
    ax_bw.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{int(value / 1000)}"))
    ax_bw.set_xlim(0, 30)
    ax_bw.margins(x=0)
    ax_lat.margins(x=0)
    ax_bw.set_xticks(list(range(0, 31, 5)))
    ax_bw.set_ylim(0, 80000)
    ax_lat.set_ylim(0, latency_max)
    ax_bw.set_yticks(np.arange(0, 80001, 20000))
    ax_lat.set_yticks(np.arange(0, 3601, 900) if latency_max == 3600
                      else [0, 700, 1400, 2100, 2900])
    ax_bw.grid(axis="y", color="#D0D7E2", linewidth=0.8, alpha=0.9)
    ax_lat.grid(False)
    if len(sweeps) == 2:
        legend = ax_bw.legend(
            [Line2D([0], [0], color="#4A4A4A", linestyle=style, linewidth=1.9)
             for _, style in sweeps],
            ["Pref. off", "Pref. on"], loc="upper left", fontsize=8.5,
            frameon=True, fancybox=False, framealpha=0.9, ncol=1,
            borderpad=0.34, labelspacing=0.25, handletextpad=0.55,
            handlelength=1.6, borderaxespad=0.25,
        )
        legend.get_frame().set_linewidth(0.8)
    fig.tight_layout()
    fig.savefig(output)
    plt.close(fig)
    print(output)


def render_device(results, device, output):
    name = DEVICES[device][2]
    write_read_off = read_sweep(results / device / "write-bw-read-lat-off/summary.csv")
    write_read_on = read_sweep(results / device / "write-bw-read-lat-on/summary.csv")
    output.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"figure.dpi": 300, "savefig.dpi": 300,
                         "savefig.bbox": "tight", "savefig.pad_inches": 0.02,
                         "pdf.fonttype": 42, "ps.fonttype": 42})
    draw_panel([(write_read_off, "-"), (write_read_on, (0, (2.0, 1.2)))],
               output / f"{name}.pdf", 2900)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=(*DEVICES, "all"), default="all")
    parser.add_argument("--results", type=Path, help="Override the latest completed matching run")
    parser.add_argument("--output", type=Path, help="New plot directory (default: timestamp under plots/)")
    args = parser.parse_args()
    devices = list(DEVICES) if args.device == "all" else [args.device]
    sources = {device: select_results(ROOT, args.results, devices=[device]) for device in devices}
    for device in devices:
        for case in ['write-bw-read-lat-off', 'write-bw-read-lat-on']:
            read_sweep(sources[device] / device / case / "summary.csv")
    out = plot_output(ROOT, args.output, sources)
    for device in devices:
        render_device(sources[device], device, out)


if __name__ == "__main__":
    main()
