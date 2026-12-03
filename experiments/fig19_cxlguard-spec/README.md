# Figure 19 — Memory DoS under CXLGuard

These plots compare SPEC CPU2017 runtimes without competing memory traffic
and with two CXLGuard protection methods. The methods limit bandwidth and
CPU time or move memory to another device. The figure is redrawn from
archived results for five benchmarks without running SPEC.

## Setup

Python 3, NumPy and Matplotlib are required. From the artifact root:

```sh
cd experiments/fig19_cxlguard-spec
```

SPEC CPU2017, its inputs and executables are not distributed; a full live
benchmark rerun takes many hours. This experiment uses archived results and
requires no sudo, hardware/BIOS configuration, or machine-setting changes.

## Plot saved measurements

Regenerate the figure (about 1–3 seconds; no sudo):

```sh
python3 plot.py
```

The command reads `602.gcc_s`, `605.mcf_s`, `620.omnetpp_s`, `631.deepsjeng_s`,
and `657.xz_s`, each under three configurations: no aggressor, MBA plus CPU
cap, and page migration. It verifies the archive, checks all 15 normalized runtime values
against the paper's stored points, and prints a new timestamped directory
under `plots/`, containing:

- `fig19-cxlguard-spec.pdf` and `.png`;
- `fig19-points.csv`, including runtime in seconds and normalized runtime;
- `summary.json` and `plot-inputs.json`, recording the inputs and checksums.

Repeating the command creates a new directory. No SPEC installation, CXL
hardware or machine-setting changes are needed.

Reference CSVs are grouped by configuration in `reference_data/no-aggressor/`,
`reference_data/mba-cpu-cap/`, and `reference_data/page-migration/`, each
containing `results.csv`.

The original CSVs and plotting source are in `reference_data/`; the original
paper PDF is in `reference_plots/`. Source paths and checksums are recorded
in `manifest.json`.

## Expected results

Runtime is divided by the same benchmark's no-aggressor runtime. A protected
result near 1 indicates performance close to that baseline; values above 1
show remaining slowdown. Compare `fig19-points.csv` with the saved points in
`reference_data/`, and the figure with `reference_plots/`. The command neither
runs SPEC nor applies resource controls to the host.
