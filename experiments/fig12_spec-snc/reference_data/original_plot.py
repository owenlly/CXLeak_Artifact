import glob
import os

import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np
import pandas as pd
from matplotlib.transforms import Bbox

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
EXPERIMENT_DIR = os.path.dirname(BASE_DIR)
DATA_DIR = os.path.join(EXPERIMENT_DIR, "data")
PLOTS_DIR = os.path.join(EXPERIMENT_DIR, "plots")
RESULTS_DIRS = {
    "off": os.path.join(DATA_DIR, "snc2_off"),
    "on": os.path.join(DATA_DIR, "snc2_on"),
}
CXL_RESULTS_DIR = RESULTS_DIRS["on"]
INTSPEED_TASKS = [602, 605, 620, 625, 631, 657]
BENCHMARK_LABELS = {
    "602.gcc_s": "602",
    "605.mcf_s": "605",
    "620.omnetpp_s": "620",
    "625.x264_s": "625",
    "631.deepsjeng_s": "631",
    "657.xz_s": "657",
}
PLOT_CATEGORIES = [
    ("DIMM", 0, "DIMM"),
    ("DIMM", 1, "DIMM + Cont."),
    ("ASIC-CXL-2", 0, "ASIC-CXL-2"),
    ("ASIC-CXL-2", 1, "ASIC-CXL-2 + Cont."),
]
CATEGORY_COLORS = {
    ("DIMM", 0): "#9DB7D6",
    ("DIMM", 1): "#456990",
    ("ASIC-CXL-2", 0): "#8AD8CC",
    ("ASIC-CXL-2", 1): "#2FAE9B",
}
EDGE_COLOR = "#303030"
BASELINE_DEVICE = "DIMM"
BASELINE_CONTENTION = 0
Y_MAX = 8.0
TICK_FONT_SIZE = 6.5
Y_LABEL_FONT_SIZE = 7.2
FIG_WIDTH_IN = 1.82
FIG_HEIGHT_IN = 1.18
COMBINED_WIDTH_IN = 3.8
COMBINED_HEIGHT_IN = 1.55
LIBERTINE_FONT = "/usr/share/fonts/opentype/linux-libertine/LinLibertine_R.otf"
LIBERTINE_BOLD_FONT = "/usr/share/fonts/opentype/linux-libertine/LinLibertine_RB.otf"


if os.path.exists(LIBERTINE_FONT):
    font_manager.fontManager.addfont(LIBERTINE_FONT)
if os.path.exists(LIBERTINE_BOLD_FONT):
    font_manager.fontManager.addfont(LIBERTINE_BOLD_FONT)

PANEL_LABEL_FONT = (
    font_manager.FontProperties(fname=LIBERTINE_BOLD_FONT, size=8.2)
    if os.path.exists(LIBERTINE_BOLD_FONT)
    else font_manager.FontProperties(family="serif", weight="bold", size=8.2)
)


def benchmark_sort_key(benchmark_name):
    return int(benchmark_name.split(".")[0])


def load_results(snc_state):
    dataframes = []
    dimm_results_dir = RESULTS_DIRS[snc_state]

    for device, contention, _ in PLOT_CATEGORIES:
        source_dir = CXL_RESULTS_DIR if device == "ASIC-CXL-2" else dimm_results_dir
        file_path = os.path.join(source_dir, f"intspeed.{device}.contention.{contention}.csv")
        if not os.path.exists(file_path):
            continue

        df = pd.read_csv(file_path)
        if "Benchmark" not in df.columns or "Est. Peak Run Time" not in df.columns:
            continue

        selected = df[["Benchmark", "Est. Peak Run Time"]].copy()
        selected = selected.dropna(subset=["Est. Peak Run Time"])
        selected["Benchmark_ID"] = selected["Benchmark"].apply(benchmark_sort_key)
        selected = selected[selected["Benchmark_ID"].isin(INTSPEED_TASKS)]
        if selected.empty:
            continue

        selected = selected.rename(columns={"Est. Peak Run Time": "Run Time"})
        selected["Device"] = device
        selected["Contention"] = contention
        dataframes.append(selected.drop(columns=["Benchmark_ID"]))

    if not dataframes:
        return pd.DataFrame()

    final_df = pd.concat(dataframes, ignore_index=True)
    final_df["Benchmark"] = pd.Categorical(
        final_df["Benchmark"],
        categories=sorted(final_df["Benchmark"].unique(), key=benchmark_sort_key),
        ordered=True,
    )
    return final_df.sort_values(["Benchmark", "Device", "Contention"]).reset_index(drop=True)


def normalized_runtime_by_category(df, benchmarks):
    baseline_data = df[
        (df["Device"] == BASELINE_DEVICE) & (df["Contention"] == BASELINE_CONTENTION)
    ]
    baseline_dict = {
        benchmark: baseline_data[baseline_data["Benchmark"] == benchmark]["Run Time"].iloc[0]
        for benchmark in benchmarks
        if not baseline_data[baseline_data["Benchmark"] == benchmark].empty
    }

    values_by_category = {}
    for device, contention, label in PLOT_CATEGORIES:
        category_data = df[(df["Device"] == device) & (df["Contention"] == contention)]
        normalized = []
        for benchmark in benchmarks:
            benchmark_data = category_data[category_data["Benchmark"] == benchmark]
            if benchmark_data.empty or benchmark not in baseline_dict:
                normalized.append(0)
                continue
            normalized.append(benchmark_data["Run Time"].iloc[0] / baseline_dict[benchmark])
        values_by_category[(device, contention, label)] = normalized
    return values_by_category


def plot_bars(ax, df, panel_label, show_legend=False, show_ylabel=False):
    benchmarks = list(df["Benchmark"].cat.categories)
    x = np.arange(len(benchmarks))
    width = 0.16
    values_by_category = normalized_runtime_by_category(df, benchmarks)

    for idx, (device, contention, label) in enumerate(PLOT_CATEGORIES):
        offset = (idx - (len(PLOT_CATEGORIES) - 1) / 2) * width
        ax.bar(
            x + offset,
            values_by_category[(device, contention, label)],
            width,
            label=label,
            color=CATEGORY_COLORS[(device, contention)],
            edgecolor=EDGE_COLOR,
            linewidth=0.35,
        )

    ax.set_xlabel(panel_label, fontsize=8.2, labelpad=1.0)
    ax.set_xticks(x)
    ax.set_xticklabels(
        [BENCHMARK_LABELS.get(benchmark, benchmark) for benchmark in benchmarks],
        rotation=0,
        ha="center",
        fontsize=6.5,
    )
    ax.set_ylim(0, Y_MAX)
    ax.set_yticks(np.arange(0, Y_MAX + 0.1, 2))
    if show_ylabel:
        ax.set_ylabel("Normalized Runtime", fontsize=7.0, labelpad=1.0)
    ax.grid(True, axis="y", alpha=0.22, linewidth=0.45)
    ax.tick_params(axis="y", labelsize=TICK_FONT_SIZE, pad=1.0)
    ax.tick_params(axis="x", pad=1.0)
    if show_legend:
        legend = ax.legend(
            fontsize=5.8,
            loc="upper left",
            ncol=2,
            frameon=True,
            framealpha=0.9,
            columnspacing=0.45,
            handlelength=0.95,
            handletextpad=0.25,
            borderpad=0.22,
            borderaxespad=0.25,
        )
        legend.get_frame().set_edgecolor("#B0B0B0")
        legend.get_frame().set_linewidth(0.4)


def create_bar_chart(df, title, output_name, show_ylabel):
    if df.empty:
        print(f"No data to plot for {title}")
        return

    benchmarks = list(df["Benchmark"].cat.categories)
    mpl.rcParams.update(
        {
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "font.size": 8.2,
            "axes.linewidth": 0.55,
            "xtick.major.width": 0.55,
            "ytick.major.width": 0.55,
            "savefig.pad_inches": 0,
        }
    )
    fig, ax = plt.subplots(figsize=(FIG_WIDTH_IN, FIG_HEIGHT_IN))
    plot_bars(ax, df, title, show_legend=True, show_ylabel=show_ylabel)
    fig.subplots_adjust(left=0.24, right=0.98, bottom=0.25, top=0.93)

    os.makedirs(PLOTS_DIR, exist_ok=True)
    output_path = os.path.join(PLOTS_DIR, output_name)
    plt.savefig(output_path, bbox_inches=Bbox.from_bounds(0, 0, FIG_WIDTH_IN, FIG_HEIGHT_IN))
    plt.close(fig)
    print(f"Saved {output_path}")


def create_combined_chart():
    dfs = {
        "off": load_results("off"),
        "on": load_results("on"),
    }
    if any(df.empty for df in dfs.values()):
        print("No data to plot for combined SNC figure")
        return

    mpl.rcParams.update(
        {
            "pdf.fonttype": 42,
            "ps.fonttype": 42,
            "font.size": 8.2,
            "axes.linewidth": 0.55,
            "xtick.major.width": 0.55,
            "ytick.major.width": 0.55,
            "savefig.bbox": "tight",
            "savefig.pad_inches": 0.025,
        }
    )
    fig, axes = plt.subplots(
        1,
        2,
        figsize=(COMBINED_WIDTH_IN, COMBINED_HEIGHT_IN),
        sharey=True,
        gridspec_kw={"wspace": 0.1},
    )
    plot_bars(axes[0], dfs["off"], "(a) SNC2 Off")
    plot_bars(axes[1], dfs["on"], "(b) SNC2 On")
    axes[0].set_ylabel("Normalized Runtime", fontsize=Y_LABEL_FONT_SIZE, labelpad=4.0)
    axes[1].tick_params(axis="y", labelleft=False)
    for ax in axes:
        ax.xaxis.labelpad = 3.2
        ax.xaxis.label.set_fontproperties(PANEL_LABEL_FONT)

    handles, labels = axes[0].get_legend_handles_labels()
    legend = fig.legend(
        handles,
        labels,
        loc="lower center",
        bbox_to_anchor=(0.59, 0.735),
        ncol=4,
        fontsize=TICK_FONT_SIZE,
        frameon=True,
        framealpha=0.9,
        columnspacing=0.5,
        handlelength=1.0,
        handletextpad=0.3,
        borderpad=0.24,
    )
    legend.get_frame().set_edgecolor("#B0B0B0")
    legend.get_frame().set_linewidth(0.45)
    fig.subplots_adjust(left=0.16, right=0.995, bottom=0.29, top=0.74)

    os.makedirs(PLOTS_DIR, exist_ok=True)
    output_path = os.path.join(PLOTS_DIR, "spec2017_intspeed_snc2_compare.pdf")
    plt.savefig(output_path, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved {output_path}")


def main():
    for idx, snc_state in enumerate(RESULTS_DIRS):
        df = load_results(snc_state)
        create_bar_chart(
            df,
            title=f"SNC2 {'Off' if snc_state == 'off' else 'On'}",
            output_name=f"spec2017_intspeed_snc2_{snc_state}.pdf",
            show_ylabel=(idx == 0),
        )
    create_combined_chart()


if __name__ == "__main__":
    main()
