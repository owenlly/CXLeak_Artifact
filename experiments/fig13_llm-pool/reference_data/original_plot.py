import glob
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

MODEL_ORDER = [
    "llama3-8b",
    "gemma3-12b",
    "mistral-nemo-12b",
    "qwen3-14b",
]
MODEL_LABELS = {
    "llama3-8b": "Llama3-8B",
    "gemma3-12b": "Gemma3-12B",
    "mistral-nemo-12b": "Mistral-NeMo-12B",
    "qwen3-14b": "Qwen3-14B",
}
SCENARIOS = [
    ("CXL", 0, "No cont."),
    ("CXL", 1, "Intra-machine"),
    ("Pool", 1, "Cross-machine"),
]
SCENARIO_COLORS = {
    ("CXL", 0): "#9DB7D6",
    ("CXL", 1): "#D95F66",
    ("Pool", 1): "#2FAE9B",
}
EDGE_COLOR = "#303030"
TICK_FONT_SIZE = 6.7
LEGEND_FONT_SIZE = 5.8


def parse_results():
    rows = []
    for path in sorted(glob.glob(os.path.join(DATA_DIR, "*.csv"))):
        filename = os.path.basename(path)
        if filename == "combined_llm.csv":
            continue

        parts = filename.replace(".csv", "").split(".")
        if len(parts) != 4 or parts[2] != "contention":
            continue

        model, device, _, contention = parts
        contention = int(contention)
        df = pd.read_csv(path)
        for _, row in df.iterrows():
            stage = "tg" if int(row["n_gen"]) > 0 else "pp"
            rows.append(
                {
                    "model": model,
                    "stage": stage,
                    "device": device,
                    "contention": contention,
                    "throughput_tok_s": float(row["avg_ts"]),
                }
            )

    result = pd.DataFrame(rows)
    result["model"] = pd.Categorical(result["model"], categories=MODEL_ORDER, ordered=True)
    return result.sort_values(["model", "device", "contention", "stage"]).reset_index(drop=True)


def make_decode_slowdown_points(df):
    tg = df[df["stage"] == "tg"].copy()
    baseline = tg[(tg["device"] == "CXL") & (tg["contention"] == 0)].set_index("model")[
        "throughput_tok_s"
    ]

    rows = []
    for model in MODEL_ORDER:
        for device, contention, label in SCENARIOS:
            current = tg[
                (tg["model"] == model)
                & (tg["device"] == device)
                & (tg["contention"] == contention)
            ]
            if current.empty or model not in baseline:
                continue

            throughput = current["throughput_tok_s"].iloc[0]
            rows.append(
                {
                    "model": model,
                    "model_label": MODEL_LABELS[model],
                    "device": device,
                    "contention": contention,
                    "scenario": label,
                    "baseline_tok_s": baseline[model],
                    "throughput_tok_s": throughput,
                    "throughput_slowdown": baseline[model] / throughput,
                }
            )

    return pd.DataFrame(rows)


def plot_decode_slowdown(points):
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
    x = np.arange(len(MODEL_ORDER))
    width = 0.14

    for i, (device, contention, label) in enumerate(SCENARIOS):
        values = []
        for model in MODEL_ORDER:
            row = points[
                (points["model"] == model)
                & (points["device"] == device)
                & (points["contention"] == contention)
            ]
            values.append(row["throughput_slowdown"].iloc[0] if not row.empty else 0)

        offset = (i - (len(SCENARIOS) - 1) / 2) * width
        ax.bar(
            x + offset,
            values,
            width,
            label=label,
            color=SCENARIO_COLORS[(device, contention)],
            edgecolor=EDGE_COLOR,
            linewidth=0.35,
        )

    ax.set_ylabel("Throughput Slowdown", fontsize=TICK_FONT_SIZE, labelpad=4.0)
    ax.set_xticks(x)
    ax.set_xticklabels(
        [MODEL_LABELS[model] for model in MODEL_ORDER],
        rotation=10,
        ha="center",
        va="top",
        rotation_mode="anchor",
        fontsize=TICK_FONT_SIZE,
    )
    ax.set_ylim(0, 2.5)
    ax.set_yticks([0, 0.5, 1.0, 1.5, 2.0, 2.5])
    ax.grid(True, axis="y", alpha=0.22, linewidth=0.45)
    ax.tick_params(axis="y", labelsize=TICK_FONT_SIZE, pad=1.0)
    ax.tick_params(axis="x", pad=4.0)

    legend_handles = [
        Patch(
            facecolor=SCENARIO_COLORS[(device, contention)],
            edgecolor=EDGE_COLOR,
            linewidth=0.35,
            label=label,
        )
        for device, contention, label in SCENARIOS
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

    os.makedirs(PLOTS_DIR, exist_ok=True)
    plt.savefig(os.path.join(PLOTS_DIR, "llm_decode_slowdown.pdf"), bbox_inches="tight")


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(PLOTS_DIR, exist_ok=True)
    raw = parse_results()
    raw.to_csv(os.path.join(DATA_DIR, "llm_inference_combined.csv"), index=False)
    points = make_decode_slowdown_points(raw)
    points.to_csv(os.path.join(DATA_DIR, "llm_decode_slowdown_points.csv"), index=False)
    plot_decode_slowdown(points)


if __name__ == "__main__":
    main()
