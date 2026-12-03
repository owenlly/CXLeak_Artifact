import glob
import os

import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import Patch

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EXPERIMENT_DIR = os.path.dirname(BASE_DIR)
RESULTS_DIR = os.path.join(EXPERIMENT_DIR, "data")
PLOTS_DIR = os.path.join(EXPERIMENT_DIR, "plots")

INTRATE_TASKS = [502, 505, 531, 557]
INTSPEED_TASKS = [602, 605, 620, 631, 657]
DEVICE_DISPLAY_NAMES = {
    "DIMM": "DIMM",
    "ASIC-CXL-1": "ASIC-CXL-1",
    "ASIC-CXL-2": "ASIC-CXL-2",
}
PLOT_CATEGORIES = [
    ("DIMM", 0, "DIMM"),
    ("DIMM", 1, "DIMM + Cont."),
    ("ASIC-CXL-1", 0, "ASIC-CXL-1"),
    ("ASIC-CXL-1", 1, "ASIC-CXL-1 + Cont."),
    ("ASIC-CXL-2", 0, "ASIC-CXL-2"),
    ("ASIC-CXL-2", 1, "ASIC-CXL-2 + Cont."),
]
BASELINE_DEVICE = "DIMM"
BASELINE_CONTENTION = 0
DISPLAY_Y_MAX = 8.0
TICK_FONT_SIZE = 6.7
LEGEND_FONT_SIZE = 5.8
CATEGORY_COLORS = {
    ("DIMM", 0): "#9DB7D6",
    ("DIMM", 1): "#456990",
    ("ASIC-CXL-1", 0): "#F0A2A4",
    ("ASIC-CXL-1", 1): "#D95F66",
    ("ASIC-CXL-2", 0): "#8AD8CC",
    ("ASIC-CXL-2", 1): "#2FAE9B",
}
EDGE_COLOR = "#303030"


def benchmark_sort_key(benchmark_name):
    return int(benchmark_name.split(".")[0])


def process_csv_files(benchmark_suite="intrate"):
    df_list = []
    files = sorted(glob.glob(os.path.join(RESULTS_DIR, f"{benchmark_suite}*.csv")))

    if benchmark_suite == "intrate":
        task_list = INTRATE_TASKS
    elif benchmark_suite == "intspeed":
        task_list = INTSPEED_TASKS
    else:
        raise ValueError(f"Unsupported benchmark suite: {benchmark_suite}")

    for file_path in files:
        try:
            print(f"Processing file: {file_path}")
            df = pd.read_csv(file_path)
            required_columns = ["Benchmark", "Est. Peak Run Time"]
            if not all(col in df.columns for col in required_columns):
                continue

            df_selected = df[required_columns].copy()
            df_selected.rename(columns={"Est. Peak Run Time": "Run Time"}, inplace=True)

            filename = os.path.basename(file_path)
            parts = filename.replace(".csv", "").split(".")
            if len(parts) < 4:
                continue

            device = parts[1]
            contention = int(parts[3])

            df_selected["Device"] = device
            df_selected["Device_Label"] = DEVICE_DISPLAY_NAMES.get(device, device)
            df_selected["Contention"] = contention
            df_selected["Benchmark_ID"] = df_selected["Benchmark"].apply(benchmark_sort_key)
            df_filtered = df_selected[df_selected["Benchmark_ID"].isin(task_list)].drop(
                "Benchmark_ID", axis=1
            )

            if not df_filtered.empty:
                df_list.append(df_filtered)
        except Exception as exc:
            print(f"Error processing file {file_path}: {exc}")

    if not df_list:
        return pd.DataFrame()

    final_df = pd.concat(df_list, ignore_index=True)
    final_df["Benchmark"] = pd.Categorical(
        final_df["Benchmark"],
        categories=sorted(final_df["Benchmark"].unique(), key=benchmark_sort_key),
        ordered=True,
    )
    return final_df.sort_values(["Benchmark", "Device", "Contention"]).reset_index(drop=True)


def create_bar_chart(df):
    if df.empty:
        print("No data to plot")
        return

    benchmarks = list(df["Benchmark"].cat.categories)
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

    fig, ax = plt.subplots(figsize=(3.8, 0.95))

    x = np.arange(len(benchmarks))
    width = 0.12

    baseline_data = df[
        (df["Device"] == BASELINE_DEVICE) & (df["Contention"] == BASELINE_CONTENTION)
    ]
    baseline_dict = {
        benchmark: baseline_data[baseline_data["Benchmark"] == benchmark]["Run Time"].iloc[0]
        for benchmark in benchmarks
        if not baseline_data[baseline_data["Benchmark"] == benchmark].empty
    }
    category_positions = {}
    category_values = {}

    for i, (device, contention, label) in enumerate(PLOT_CATEGORIES):
        category_data = df[(df["Device"] == device) & (df["Contention"] == contention)]
        normalized_times = []
        for benchmark in benchmarks:
            benchmark_data = category_data[category_data["Benchmark"] == benchmark]
            if not benchmark_data.empty and benchmark in baseline_dict:
                current_time = benchmark_data["Run Time"].iloc[0]
                baseline_time = baseline_dict[benchmark]
                normalized_times.append(current_time / baseline_time)
            else:
                normalized_times.append(0)
        offset = (i - (len(PLOT_CATEGORIES) - 1) / 2) * width
        positions = x + offset
        bars = ax.bar(
            positions,
            normalized_times,
            width,
            label=label,
            color=CATEGORY_COLORS[(device, contention)],
            edgecolor=EDGE_COLOR,
            linewidth=0.35,
        )
        category_positions[(device, contention)] = positions
        category_values[(device, contention)] = normalized_times

    ax.set_ylim(0, DISPLAY_Y_MAX)
    truncated_idx = benchmarks.index("605.mcf_s")
    truncated_x = category_positions[("ASIC-CXL-1", 1)][truncated_idx]
    truncated_value = category_values[("ASIC-CXL-1", 1)][truncated_idx]
    ax.annotate(
        f"{truncated_value:.2f}",
        xy=(truncated_x, DISPLAY_Y_MAX - 0.85),
        xytext=(truncated_x + 0.55, DISPLAY_Y_MAX - 0.85),
        arrowprops={
            "arrowstyle": "->",
            "color": "#B02425",
            "linewidth": 0.55,
            "shrinkA": 1.5,
            "shrinkB": 1.5,
        },
        ha="center",
        va="center",
        fontsize=6.5,
        color="#B02425",
    )

    ax.set_ylabel("Normalized Runtime", fontsize=TICK_FONT_SIZE, labelpad=4.0)
    ax.set_xticks(x)
    ax.set_xticklabels(
        benchmarks,
        rotation=12,
        ha="center",
        va="top",
        rotation_mode="anchor",
        fontsize=TICK_FONT_SIZE,
    )
    ax.set_yticks([0, 2, 4, 6, 8])
    legend_handles = [
        Patch(facecolor=CATEGORY_COLORS[(device, contention)], edgecolor=EDGE_COLOR, linewidth=0.35, label=label)
        for device, contention, label in PLOT_CATEGORIES
    ]
    ax.legend(
        handles=legend_handles,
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
    legend = ax.get_legend()
    legend.get_frame().set_edgecolor("#B0B0B0")
    legend.get_frame().set_linewidth(0.45)
    ax.grid(True, axis="y", alpha=0.22, linewidth=0.45)
    ax.tick_params(axis="y", labelsize=TICK_FONT_SIZE, pad=1.0)
    ax.tick_params(axis="x", pad=4.0)

    os.makedirs(PLOTS_DIR, exist_ok=True)
    plt.savefig(os.path.join(PLOTS_DIR, "spec2017_benchmark_comparison.pdf"), bbox_inches="tight")


def main():
    intspeed_df = process_csv_files("intspeed")
    print(intspeed_df)
    save_path = os.path.join(RESULTS_DIR, "spec2017_combined.csv")
    intspeed_df.to_csv(save_path, index=False)
    create_bar_chart(intspeed_df)


if __name__ == "__main__":
    main()
