"""Compare Figure 3 local-socket sweeps with live remote-socket sweeps."""
import argparse
import csv
import json
import math
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reviewer_common import select_results, plot_output

ROOT = Path(__file__).resolve().parent

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

DEVICES = {
    "dimm": ("dimm", 0, "dimm-remote-socket", 32, 33),
    "asic-cxl-1": ("asic-cxl-1", 2, "asic-cxl-1-remote-socket", 32, 33),
    "asic-cxl-2": ("asic-cxl-2", 4, "asic-cxl-2-remote-socket", 0, 1),
}


def read_sweep(path):
    with path.open(newline="", encoding="utf-8") as stream:
        reader = csv.DictReader(stream)
        required = {"bw_threads", "latency_ns", "bandwidth_MBps"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f"{path}: missing columns {sorted(required)}")
        rows = {}
        for line, row in enumerate(reader, 2):
            try:
                n = int(row["bw_threads"])
                latency = float(row["latency_ns"])
                bandwidth = float(row["bandwidth_MBps"])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{path}:{line}: invalid measurement") from exc
            if (n in rows or not 0 <= n <= 31 or not math.isfinite(latency)
                    or latency <= 0 or not math.isfinite(bandwidth) or bandwidth < 0
                    or (n == 0 and bandwidth != 0) or (n > 0 and bandwidth == 0)):
                raise ValueError(f"{path}:{line}: invalid or duplicate measurement")
            rows[n] = (bandwidth / 1000, latency)
    if sorted(rows) != list(range(32)):
        raise ValueError(f"{path}: expected all 32 thread counts (0–31)")
    return rows


def draw_comparison(local_csv, remote_csv, output, device):
    local = read_sweep(local_csv)
    remote = read_sweep(remote_csv)
    plt.rcParams.update({"pdf.fonttype": 42, "savefig.bbox": "tight"})
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.3))
    for name, rows, color in (("BW cores local (Fig. 3)", local, "#2878B5"),
                              ("BW cores remote", remote, "#D95F66")):
        x = list(range(32))
        bw = [rows[n][0] for n in x]
        lat = [rows[n][1] for n in x]
        axes[0].plot(x, bw, label=f"{name} (peak {max(bw):.1f} GB/s)",
                     color=color, linewidth=1.7)
        axes[1].plot(x, lat, label=name, color=color, linewidth=1.7)
    axes[0].set_ylabel("Read bandwidth (GB/s)")
    axes[1].set_ylabel("Read latency (ns)")
    for axis in axes:
        axis.set_xlabel("Bandwidth threads")
        axis.set_xlim(0, 31)
        axis.grid(axis="y", color="#D0D7E2", linewidth=0.7)
        axis.legend(frameon=False, fontsize=8)
    fig.suptitle(device.upper())
    fig.tight_layout()
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output)
    plt.close(fig)
    print(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=DEVICES, required=True)
    parser.add_argument("--local-results", type=Path,
                        help="Override the Figure 3 result recorded by the remote run")
    parser.add_argument("--results", "--remote-results", dest="results", type=Path,
                        help="Override the latest completed matching remote run")
    parser.add_argument("--output", type=Path, help="New plot directory (default: timestamp under plots/)")
    args = parser.parse_args()
    source = select_results(ROOT, args.results, devices=[args.device])
    bundled_local = source / "local-figure3"
    local = (args.local_results or (bundled_local if bundled_local.is_dir() else
             Path(json.loads((source / "environment.json").read_text())["local_figure3_results"])))
    read_sweep(local / args.device / "summary.csv")
    read_sweep(source / args.device / "summary.csv")
    out = plot_output(ROOT, args.output, {"local": local.resolve(), "remote": source})
    draw_comparison(local / args.device / "summary.csv", source / args.device / "summary.csv",
                    out / f"{args.device}-remote-socket.pdf", args.device)


if __name__ == "__main__":
    main()
