#!/usr/bin/env python3
import os

import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import Patch

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EXPERIMENT_DIR = os.path.dirname(BASE_DIR)
DATA_DIR = os.path.join(EXPERIMENT_DIR, "data")
PLOTS_DIR = os.path.join(EXPERIMENT_DIR, "plots")

INTSPEED_TASKS = [602, 605, 620, 631, 657]
PLOT_CATEGORIES = [
    ("no_mitigation.csv", "No aggressor", "#9DB7D6"),
    ("mitigation_mba.csv", "MBA + CPU cap", "#D95F66"),
    ("mitigation_pm.csv", "Page migration", "#2FAE9B"),
]
BASELINE_FILE = "no_mitigation.csv"
EDGE_COLOR = "#303030"
TICK_FONT_SIZE = 6.7
LEGEND_FONT_SIZE = 5.8
Y_MAX = 2.0
Y_TICKS = [0, 0.5, 1.0, 1.5, 2.0]


def benchmark_sort_key(benchmark_name):
    return int(benchmark_name.split(".")[0])


def load_results():
    frames = []

    for filename, label, _ in PLOT_CATEGORIES:
        path = os.path.join(DATA_DIR, filename)
        df = pd.read_csv(path)
        selected = df[["Benchmark", "Est. Peak Run Time"]].copy()
        selected = selected.dropna(subset=["Est. Peak Run Time"])
        selected["Benchmark_ID"] = selected["Benchmark"].apply(benchmark_sort_key)
        selected = selected[selected["Benchmark_ID"].isin(INTSPEED_TASKS)]
        selected = selected.rename(columns={"Est. Peak Run Time": "Run Time"})
        selected["Configuration"] = label
        selected["Source"] = filename
        frames.append(selected.drop(columns=["Benchmark_ID"]))

    combined = pd.concat(frames, ignore_index=True)
    combined["Benchmark"] = pd.Categorical(
        combined["Benchmark"],
        categories=sorted(combined["Benchmark"].unique(), key=benchmark_sort_key),
        ordered=True,
    )
    return combined.sort_values(["Benchmark", "Source"]).reset_index(drop=True)


def make_points(df):
    benchmarks = list(df["Benchmark"].cat.categories)
    baseline = df[df["Source"] == BASELINE_FILE].set_index("Benchmark")["Run Time"]

    rows = []
    for filename, label, _ in PLOT_CATEGORIES:
        current = df[df["Source"] == filename].set_index("Benchmark")["Run Time"]
        for benchmark in benchmarks:
            if benchmark not in current or benchmark not in baseline:
                continue
            rows.append(
                {
                    "benchmark": benchmark,
                    "configuration": label,
                    "source": filename,
                    "runtime_s": current[benchmark],
                    "baseline_runtime_s": baseline[benchmark],
                    "normalized_runtime": current[benchmark] / baseline[benchmark],
                }
            )

    return pd.DataFrame(rows)


def plot(points):
    mpl.rcParams.update(
        {
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "font.size": 8.8,
            "axes.linewidth": 0.55,
            "xtick.major.width": 0.55,
            "ytick.major.width": 0.55,
            "savefig.bbox": "tight",
            "savefig.pad_inches": 0.035,
        }
    )

    benchmarks = sorted(points["benchmark"].unique(), key=benchmark_sort_key)
    x = np.arange(len(benchmarks))
    width = 0.16

    fig, ax = plt.subplots(figsize=(3.8, 0.95))

    for idx, (filename, label, color) in enumerate(PLOT_CATEGORIES):
        values = []
        subset = points[points["source"] == filename].set_index("benchmark")
        for benchmark in benchmarks:
            values.append(subset.loc[benchmark, "normalized_runtime"] if benchmark in subset.index else 0)

        offset = (idx - (len(PLOT_CATEGORIES) - 1) / 2) * width
        ax.bar(
            x + offset,
            values,
            width,
            label=label,
            color=color,
            edgecolor=EDGE_COLOR,
            linewidth=0.35,
        )

    ax.set_ylabel("Normalized Runtime", fontsize=TICK_FONT_SIZE, labelpad=4.0)
    ax.set_xticks(x)
    ax.set_xticklabels(
        [benchmark.split(".")[0] for benchmark in benchmarks],
        rotation=0,
        ha="center",
        va="top",
        rotation_mode="anchor",
        fontsize=TICK_FONT_SIZE,
    )
    ax.set_ylim(0, Y_MAX)
    ax.set_yticks(Y_TICKS)
    ax.grid(True, axis="y", alpha=0.22, linewidth=0.45)
    ax.tick_params(axis="y", labelsize=TICK_FONT_SIZE, pad=1.0)
    ax.tick_params(axis="x", pad=4.0)

    handles = [
        Patch(facecolor=color, edgecolor=EDGE_COLOR, linewidth=0.35, label=label)
        for _, label, color in PLOT_CATEGORIES
    ]
    legend = ax.legend(
        handles=handles,
        fontsize=LEGEND_FONT_SIZE,
        loc="lower center",
        bbox_to_anchor=(0.5, 1.02),
        ncol=3,
        frameon=True,
        framealpha=0.9,
        columnspacing=0.5,
        handlelength=1.0,
        handletextpad=0.3,
        borderpad=0.24,
        borderaxespad=0.15,
    )
    legend.get_frame().set_edgecolor("#B0B0B0")
    legend.get_frame().set_linewidth(0.45)

    os.makedirs(PLOTS_DIR, exist_ok=True)
    plt.savefig(os.path.join(PLOTS_DIR, "spec2017_cxlguard_compare.pdf"), bbox_inches="tight")
    plt.close(fig)


def main():
    df = load_results()
    df.to_csv(os.path.join(DATA_DIR, "spec2017_cxlguard_combined.csv"), index=False)
    points = make_points(df)
    points.to_csv(os.path.join(DATA_DIR, "spec2017_cxlguard_points.csv"), index=False)
    plot(points)


if __name__ == "__main__":
    main()
