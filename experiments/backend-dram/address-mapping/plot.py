"""Analyze measured address pairs and plot the latest completed device run."""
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
CONDITIONS = ("single", "conflict", "combined", "hit")
FIRST_BIT, LAST_BIT = 6, 36


def expected_role(device, bit):
    if device == "asic-cxl-1":
        return "selection" if bit in (6, 7, 15, 16, 17, 36) else "row" if 18 <= bit <= 35 else "column"
    return "selection" if 6 <= bit <= 9 or 17 <= bit <= 21 else "row" if 22 <= bit <= LAST_BIT else "column"


def classify(values):
    """Paired bootstrap; classify only when controls and both contrasts agree."""
    single, conflict, combined, hit = values.T
    rng = np.random.default_rng(2027)
    ix = rng.integers(0, len(values), size=(2000, len(values)))
    gap = np.median(conflict - hit)
    gaps = np.median((conflict - hit)[ix], axis=1)
    gap_ci = np.quantile(gaps, [0.025, 0.975])
    result = {"reference_gap": float(gap), "reference_gap_ci_low": float(gap_ci[0]),
              "reference_gap_ci_high": float(gap_ci[1]), "observed_role": "inconclusive"}
    if gap_ci[0] <= 5:
        return result
    for name, data in (("single", single), ("combined", combined)):
        ratios = np.median((data - hit)[ix], axis=1) / gaps
        low, high = np.quantile(ratios, [0.025, 0.975])
        result.update({name + "_normalized": float(np.median(data - hit) / gap),
                       name + "_ci_low": float(low), name + "_ci_high": float(high)})
    if result["single_ci_low"] > 0.65 and result["combined_ci_low"] > 0.65:
        result["observed_role"] = "row"
    elif result["single_ci_high"] < 0.35 and result["combined_ci_high"] < 0.35:
        result["observed_role"] = "selection"
    elif result["single_ci_high"] < 0.35 and result["combined_ci_low"] > 0.65:
        result["observed_role"] = "column"
    return result


def analyze_device(run, device, destination):
    run, destination = Path(run), Path(destination)
    directory = run / device
    metadata = json.loads((run / "environment.json").read_text())
    config = metadata["configurations"][device]
    parameters = metadata["parameters"]
    coverage = {}
    with (directory / "coverage.csv").open() as f:
        for row in csv.DictReader(f):
            coverage[int(row["bit"])] = {key: int(value) for key, value in row.items()}
    groups = {bit: [] for bit in range(FIRST_BIT, LAST_BIT + 1)}
    with (directory / "pairs.csv").open() as f:
        for row in csv.DictReader(f):
            bit = int(row["bit"])
            pa = {key: int(row["pa_" + key], 0) for key in ("a", "single", "conflict", "combined", "hit")}
            row_bit, column_bit = int(row["row_anchor"]), int(row["column_anchor"])
            masks = {"single": 1 << bit, "conflict": 1 << row_bit,
                     "combined": (1 << row_bit) ^ (1 << bit), "hit": 1 << column_bit}
            if (bit not in groups or row_bit != (30 if bit == config["row_bit"] else config["row_bit"])
                    or column_bit != config["column_bit"]
                    or any(pa["a"] ^ pa[key] != mask for key, mask in masks.items())
                    or any(not config["region_start"] <= value < config["region_end"] for value in pa.values())
                    or row["pfn_stable"] != "1" or row["node_verified"] != "1"
                    or int(row["repeats"]) != parameters["repeats"]):
                raise ValueError(f"Invalid physical-address evidence: {device} PA{bit}")
            values = [float(row[name + "_cycles"]) for name in CONDITIONS]
            if not np.isfinite(values).all() or min(values) <= 0:
                raise ValueError("Invalid measured latency")
            groups[bit].append((pa, values))
    rows = []
    for bit, samples in groups.items():
        cov = coverage[bit]
        row = {"bit": bit, "expected_role": expected_role(device, bit), "pairs": len(samples),
               "unique_pairs": len({tuple(sorted((pa["a"], pa["single"]))) for pa, _ in samples}),
               "sampled_2m_bases": len({pa["a"] >> 21 for pa, _ in samples}),
               "eligible_2m_bases": cov["complete_eligible_bases"],
               "observed_role": "no_coverage", "comparison": "no_coverage"}
        if cov["complete_eligible_bases"] >= parameters["minimum_2m_bases"]:
            if len(samples) != parameters["pairs"]:
                raise ValueError(f"Incomplete measurement: {device} PA{bit}")
            values = np.array([v for _, v in samples])
            row.update({name + "_median_cycles": float(np.median(values[:, j])) for j, name in enumerate(CONDITIONS)})
            row.update(classify(values))
            row["comparison"] = ("inconclusive" if row["observed_role"] == "inconclusive" else
                                 "supported" if row["observed_role"] == row["expected_role"] else "not_supported")
        elif samples:
            raise ValueError("Samples present for a bit without required address coverage")
        rows.append(row)
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with (destination / f"{device}-mapping.csv").open("w") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    report = {
        "device": device, "source": str(run.resolve()),
        "allocation": json.loads((directory / "allocation.json").read_text()),
        "parameters": parameters,
        "analyzed_bits": list(groups),
        "counts": {status: sum(r["comparison"] == status for r in rows)
                   for status in ("supported", "not_supported", "inconclusive", "no_coverage")},
        "limitation": "Row-conflict timing groups bank/channel selection bits together; it does not distinguish channel from bank. Row and column controls use the paper mapping, so this validates that hypothesis rather than independently discovering an arbitrary mapping.",
        "high_bits": [r for r in rows if r["bit"] >= 36], "bits": rows,
    }
    (destination / f"{device}-mapping.json").write_text(json.dumps(report, indent=2) + "\n")
    print(device, json.dumps(report["counts"]), flush=True)
    return report


def draw(report, destination):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    rows = report["bits"]
    fig, axes = plt.subplots(2, 1, figsize=(11, 6), sharex=True, constrained_layout=True)
    for name, label in (("single", "Flip tested bit"), ("combined", "Flip row anchor + tested bit"),
                        ("hit", "Column control"), ("conflict", "Row control")):
        axes[0].plot([r["bit"] for r in rows], [r.get(name + "_median_cycles", np.nan) for r in rows],
                     ".-", label=label, linewidth=1)
    for name, label in (("single", "Flip tested bit"), ("combined", "Flip row anchor + tested bit")):
        x = [r["bit"] for r in rows]
        y = [r.get(name + "_normalized", np.nan) for r in rows]
        line, = axes[1].plot(x, y, ".-", label=label, linewidth=1)
        for r in rows:
            if name + "_normalized" in r:
                axes[1].vlines(r["bit"], r[name + "_ci_low"], r[name + "_ci_high"], color=line.get_color(), alpha=.4)
    axes[0].set(ylabel="Median TSC cycles / access", title=report["device"] + " — measured physical-address pairs")
    axes[0].legend(ncol=2, fontsize=8)
    axes[1].axhline(.35, color="gray", linestyle=":")
    axes[1].axhline(.65, color="gray", linestyle=":")
    axes[1].set(xlabel="Physical address bit", ylabel="Normalized conflict contrast", xticks=range(FIRST_BIT, LAST_BIT + 1))
    for ax in axes:
        ax.grid(alpha=.2)
        for r in rows:
            if r["comparison"] in ("no_coverage", "inconclusive"):
                ax.axvspan(r["bit"] - .35, r["bit"] + .35, color="gray", alpha=.15)
    fig.savefig(destination / f"{report['device']}-mapping.pdf")
    fig.savefig(destination / f"{report['device']}-mapping.png", dpi=160)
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
    for device, run in inputs.items():
        draw(analyze_device(run, device, destination), destination)


if __name__ == "__main__":
    main()
