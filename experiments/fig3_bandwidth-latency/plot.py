"""Plot Figure 3 from a completed experiment directory or the archived data."""
import argparse
import csv
import math
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reviewer_common import select_results, plot_output, case_directory

ROOT = Path(__file__).resolve().parent

from plot_panel import draw_panel, setup_style

DEVICES = {
    "dimm": ("dimm", 0, "fig3a-dimm", 32, 1),
    "asic-cxl-1": ("asic-cxl-1", 2, "fig3b-asic-cxl-1", 32, 1),
    "asic-cxl-2": ("asic-cxl-2", 4, "fig3c-asic-cxl-2", 0, 33),
}
# FPGA-CXL was measured on another server, which reviewers cannot access, so it is drawn
# only from reference_data. That server has 20 cores per socket: loads stop at 19.
ARCHIVED = {"fpga-cxl": ("fig3d-fpga-cxl", 19)}


def read_sweep(path, last=29):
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
    missing = sorted(set(range(1, last + 1)) - rows.keys())
    if missing:
        raise ValueError(f"{path}: missing plotted loads {missing}")
    return [rows[n] for n in range(1, last + 1)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=(*DEVICES, *ARCHIVED, "all"), default="all")
    parser.add_argument("--results", type=Path, help="Override the latest completed matching run")
    parser.add_argument("--output", type=Path, help="New plot directory (default: timestamp under plots/)")
    args = parser.parse_args()
    if args.device in ARCHIVED and args.results is None:
        parser.error("FPGA-CXL uses archived data: add --results reference_data")
    devices = list(DEVICES) if args.device == "all" else [args.device]
    if args.device == "all" and args.results is not None:
        devices += [device for device in ARCHIVED if (args.results / device).is_dir()]
    sources, panels = {}, []
    for device in devices:
        if device in ARCHIVED:
            name, last = ARCHIVED[device]
            sources[device] = case_directory(args.results.resolve(), device)
            print(f"Using results: {sources[device]}", flush=True)
        else:
            name, last = DEVICES[device][2], 29
            sources[device] = select_results(ROOT, args.results, devices=[device])
        panels.append((read_sweep(case_directory(sources[device], device) / "summary.csv", last),
                       name, last + 1))
    out = plot_output(ROOT, args, sources)
    setup_style()
    for rows, name, x_max in panels:
        draw_panel(rows, out, name, x_max, list(range(0, x_max + 1, 5)))


if __name__ == "__main__":
    main()
