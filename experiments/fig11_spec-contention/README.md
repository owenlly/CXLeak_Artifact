# Figure 11 — SPEC CPU2017 under memory contention

This experiment shows how competing memory traffic affects five SPEC CPU2017
benchmarks on DIMM, ASIC-CXL-1, and ASIC-CXL-2. It compares runtimes with and
without contention. The command redraws the paper's original results without
running SPEC.

## Setup

Python 3, NumPy and Matplotlib are required. From the artifact root:

```sh
cd experiments/fig11_spec-contention
```

The SPEC CPU2017 suite, workload inputs and executables are not provided.
Full reruns take many hours: the archived runtimes for the five plotted
benchmarks across all six configurations total about **8.3 hours for peak
alone**, or **16.9 hours for base and peak together**, before compilation and
setup. This AE therefore uses the saved measurements for figure regeneration.

## Plot saved measurements

Regenerate Figure 11 (about 1–3 seconds; no sudo):

```sh
python3 plot.py
```

The command reads all six configurations: DIMM, ASIC-CXL-1, and ASIC-CXL-2,
each with and without contention. It uses peak runtimes for `602.gcc_s`,
`605.mcf_s`, `620.omnetpp_s`, `631.deepsjeng_s`, and `657.xz_s`.
It verifies the archive, checks all 30 runtimes against the paper's
combined table, and prints a new timestamped directory under `plots/`, containing:

- `fig11-spec-contention.pdf` and `.png`;
- `fig11-points.csv`, including runtimes, recorded thread counts and normalized values;
- `summary.json` and `plot-inputs.json`, recording the inputs and checksums.

Repeating the command creates a new directory. No SPEC installation, CXL
hardware, BIOS change or machine-setting changes are needed.

Reference CSVs are grouped by device in `reference_data/dimm/`,
`reference_data/asic-cxl-1/`, and `reference_data/asic-cxl-2/`. Each contains
`no-contention.csv` and `contention.csv`.

The six original result CSVs, combined table and original plotting script
are in `reference_data/`; the original paper PDF is in `reference_plots/`.
Source paths and checksums are recorded in `manifest.json`.

## Expected results

Each bar is runtime divided by the same benchmark's uncontended DIMM runtime;
1 is that baseline and larger values mean slower execution. Compare each
device's uncontended/contended pair, then compare `fig11-points.csv` and the
new PDF with the combined table in `reference_data/` and the paper PDF in
`reference_plots/`. The command performs no timed workload or parameter sweep.
