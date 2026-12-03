# Figure 13 — LLM decode slowdown on Pool-CXL

This experiment compares token-generation speed for four LLMs using
Pool-CXL memory. It shows the effect of competing traffic from the same
machine or another machine. The command redraws the paper's original
measurements.

## Setup

Python 3, NumPy and Matplotlib are required. From the artifact root:

```sh
cd experiments/fig13_llm-pool
```

The Pool-CXL device is a prototype owned by a third-party company, so we
cannot provide reviewers with access to it. This workflow uses archived
measurements; no model downloads or llama.cpp installation are needed.

## Plot saved measurements

Regenerate Figure 13 (about 1–3 seconds; no sudo):

```sh
python3 plot.py
```

The command covers Llama3-8B, Gemma3-12B, Mistral-NeMo-12B, and Qwen3-14B.
For each model it reads three conditions: no contention, contention from the
same machine, and contention from a second machine sharing Pool-CXL.
It verifies the archive, recalculates all 12 decode slowdown values,
and checks them against the paper's saved points. Slowdown is the same
model's no-contention throughput divided by its measured throughput.
It prints a new timestamped directory under `plots/`, containing:

- `fig13-llm-pool.pdf` and `.png`;
- `fig13-points.csv`, including baseline throughput, measured throughput and slowdown;
- `summary.json` and `plot-inputs.json`, recording the inputs and checksums.

Repeating the command creates a new directory. No CXL hardware, BIOS change
or machine-setting changes are needed.

Reference CSVs are grouped by model under `reference_data/`: `llama3-8b/`,
`gemma3-12b/`, `mistral-nemo-12b/`, and `qwen3-14b/`. Each contains
`no-contention.csv`, `intra-machine.csv`, and `cross-machine.csv`.

The 12 original result CSVs, combined table, saved plotting points and original
plotting script are in `reference_data/`; the original paper PDF is in
`reference_plots/`. Source paths and checksums are recorded in `manifest.json`.

## Expected results

The no-contention bar is 1; larger bars mean lower decode throughput. Compare
same-machine and cross-machine interference for each model. The 12 values in
`fig13-points.csv` should match the saved points in `reference_data/`, and the
PDF should reproduce the trends in `reference_plots/`. No model inference,
thread sweep, or timed memory access runs during this command.
