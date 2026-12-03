"""Summarize channel-placement measurements with bank-bit controls."""
import argparse
import csv
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from reviewer_common import plot_output, select_results

ROOT = Path(__file__).resolve().parent
DEVICES = ("asic-cxl-1", "asic-cxl-2")
PHASES = {"idle": (0, 0, 0),
          **{f"same_{n}": (n, 0, 0) for n in (4, 8, 15)},
          **{f"opposite_{n}": (0, n, 0) for n in (4, 8, 15)},
          "same_30_zero": (30, 0, 0), "split_30_zero": (15, 15, 0),
          "same_30_one": (0, 30, 1), "split_30_one": (15, 15, 1)}


def read_csv(path):
    with Path(path).open() as f:
        return list(csv.DictReader(f))


def analyze_device(run, device, destination):
    run, destination = Path(run), Path(destination)
    metadata = json.loads((run / "environment.json").read_text())
    config, parameters = metadata["configurations"][device], metadata["parameters"]
    directory = run / device
    bits, trials = parameters["bits"], parameters["trials"]
    allocations = read_csv(directory / "allocation.csv")
    frames = set()
    buffer_frames = {i: 0 for i in range(31)}
    for a in allocations:
        pa, size, buf = int(a["physical_base"], 0), int(a["bytes"]), int(a["buffer"])
        if (size != 2**21 or pa % size or pa in frames or buf not in buffer_frames
                or not config["region_start"] <= pa < pa + size <= config["region_end"]):
            raise ValueError("Invalid or overlapping physical allocation")
        frames.add(pa)
        buffer_frames[buf] += 1
    if buffer_frames != {i: 256 if i == 30 else 128 for i in range(31)}:
        raise ValueError("Unexpected buffer footprints")
    expected = {(bit, trial, phase) for bit in bits for trial in range(1, trials + 1) for phase in PHASES}
    checks = set()
    for row in read_csv(directory / "placement-checks.csv"):
        key = (int(row["bit"]), int(row["trial"]), row["phase"], row["when"])
        if (key in checks or row["valid"] != "1" or int(row["pages_checked"]) != len(frames) * 512):
            raise ValueError("Invalid physical-page verification")
        checks.add(key)
    if checks != {(*key, when) for key in expected for when in ("before", "after")}:
        raise ValueError("Missing before/after placement verification")
    points = {}
    for row in read_csv(directory / "measurements.csv"):
        key = (int(row["bit"]), int(row["trial"]), row["phase"])
        if key not in expected or key in points:
            raise ValueError("Unexpected or duplicate measurement")
        phase = PHASES[row["phase"]]
        if tuple(int(row[k]) for k in ("threads_zero", "threads_one", "probe_value")) != phase:
            raise ValueError("Measured phase does not match thread/bit placement")
        for name in ("duration_s", "bw_zero_gbs", "bw_one_gbs", "bw_total_gbs", "probe_ns",
                     "elapsed_min_s", "elapsed_max_s", "start_skew_ms"):
            row[name] = float(row[name])
            if not np.isfinite(row[name]) or row[name] < 0:
                raise ValueError("Invalid measurement value")
        if (row["pfn_stable"] != "1" or row["node_verified"] != "1"
                or row["duration_s"] != parameters["seconds"]
                or row["elapsed_min_s"] < .95 * parameters["seconds"]
                or row["start_skew_ms"] > 10 or row["probe_ns"] <= 0
                or abs(row["bw_zero_gbs"] + row["bw_one_gbs"] - row["bw_total_gbs"]) > 2e-6
                or any((row[name] > 0) != (count > 0) for name, count in zip(("bw_zero_gbs", "bw_one_gbs"), phase))):
            raise ValueError("Invalid timing, bandwidth or placement record")
        points[key] = row
    if set(points) != expected:
        raise ValueError("Incomplete measurement grid")
    summary = []
    for bit in bits:
        gains, single, same, split, isolation = [], [], [], [], {n: [] for n in (4, 8, 15)}
        for trial in range(1, trials + 1):
            p = {name: points[bit, trial, name] for name in PHASES}
            ratios = []
            for direction in ("zero", "one"):
                s, d = p["same_30_" + direction]["bw_total_gbs"], p["split_30_" + direction]["bw_total_gbs"]
                same.append(s); split.append(d); ratios.append(d / s)
            gains.append(float(np.mean(ratios)))
            single.extend([p["same_15"]["bw_total_gbs"], p["opposite_15"]["bw_total_gbs"]])
            for n in isolation:
                isolation[n].append(p[f"same_{n}"]["probe_ns"] / p[f"opposite_{n}"]["probe_ns"])
        row = {"bit": bit, "trials": trials,
               "single_15_gbs": float(np.median(single)), "same_30_gbs": float(np.median(same)),
               "split_30_gbs": float(np.median(split)), "split_gain": float(np.median(gains)),
               "split_gain_min": min(gains), "split_gain_max": max(gains),
               "same_30_over_single_15": float(np.median(same) / np.median(single))}
        for n, values in isolation.items():
            row.update({f"latency_ratio_{n}": float(np.median(values)),
                        f"latency_ratio_{n}_min": min(values), f"latency_ratio_{n}_max": max(values)})
        summary.append(row)
    with (destination / f"{device}-channel-summary.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=list(summary[0])); writer.writeheader(); writer.writerows(summary)
    report = {"device": device, "source": str(run.resolve()), "parameters": parameters,
              "points": list(points.values()), "summary": summary,
              "placement_checks": len(checks), "verified_physical_frames": len(frames),
              "interpretation": "Split gain compares equal total worker counts. Latency ratios compare equal load counts. These are behavioral evidence to compare across candidate and control bits; no bit is automatically declared a channel solely from bandwidth scaling."}
    (destination / f"{device}-channel-summary.json").write_text(json.dumps(report, indent=2) + "\n")
    for row in summary:
        print(f"{device} PA{row['bit']}: split gain {row['split_gain']:.3f}; same/opposite probe latency at 8 workers {row['latency_ratio_8']:.3f}", flush=True)
    return report


def draw(report, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    bits = report["parameters"]["bits"]
    fig, axes = plt.subplots(2, len(bits), figsize=(4.2 * len(bits), 7), squeeze=False, constrained_layout=True)
    for col, bit in enumerate(bits):
        rows = [p for p in report["points"] if int(p["bit"]) == bit]
        def values(phase, metric):
            return [p[metric] for p in rows if p["phase"] == phase]
        for label, prefix in (("Same bit value", "same"), ("Opposite bit value", "opposite")):
            data = [values("idle", "probe_ns")] + [values(f"{prefix}_{n}", "probe_ns") for n in (4, 8, 15)]
            med = np.array([np.median(x) for x in data])
            error = np.array([med - [min(x) for x in data], [max(x) for x in data] - med])
            axes[0, col].errorbar([0, 4, 8, 15], med, yerr=error, marker="o", capsize=3, label=label)
        axes[0, col].set(title=f"PA{bit}", xlabel="Bandwidth workers", ylabel="Probe latency (ns)", xticks=[0, 4, 8, 15])
        axes[0, col].legend(fontsize=8)
        data = [values("same_15", "bw_total_gbs") + values("opposite_15", "bw_total_gbs"),
                values("same_30_zero", "bw_total_gbs") + values("same_30_one", "bw_total_gbs"),
                values("split_30_zero", "bw_total_gbs") + values("split_30_one", "bw_total_gbs")]
        med = np.array([np.median(x) for x in data])
        axes[1, col].bar(range(3), med, color=["#999999", "#2878b5", "#f28e2b"], alpha=.8)
        for j, points in enumerate(data):
            axes[1, col].scatter(np.linspace(j - .12, j + .12, len(points)), points, color="black", s=15, zorder=3)
        axes[1, col].set(xticks=range(3), xticklabels=["15 workers\none value", "30 workers\none value", "30 workers\nsplit values"], ylabel="Payload bandwidth (GB/s)")
        for ax in axes[:, col]:
            ax.grid(axis="y", alpha=.2); ax.set_axisbelow(True)
    fig.suptitle(report["device"] + " — channel test")
    fig.savefig(destination / f"{report['device']}-channel.pdf")
    fig.savefig(destination / f"{report['device']}-channel.png", dpi=160)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=(*DEVICES, "all"), default="all")
    parser.add_argument("--results", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    devices = DEVICES if args.device == "all" else (args.device,)
    inputs = {device: select_results(ROOT, args.results, devices=[device]) for device in devices}
    destination = plot_output(ROOT, args.output, inputs)
    for device, source in inputs.items():
        draw(analyze_device(source, device, destination), destination)


if __name__ == "__main__":
    main()
