# Figure 12 — SPEC CPU2017 with SNC2 on/off

These plots compare runtimes for six SPEC CPU2017 benchmarks on DIMM and
ASIC-CXL-2, with and without competing memory traffic. The two panels show
the paper's SNC2-off and SNC2-on comparison. This workflow redraws archived
results without running SPEC.

## Setup

Python 3, NumPy and Matplotlib are required. From the artifact root:

```sh
cd experiments/fig12_spec-snc
```

SPEC CPU2017, its inputs and executables are not distributed; full benchmark
reruns take many hours. Reviewers use the archived CSVs. Redrawing needs no
sudo or particular hardware/BIOS state and changes no machine settings.

## Plot saved measurements

Regenerate both panels and the combined figure (about 1–3 seconds; no sudo):

```sh
python3 plot.py
```

The command draws DIMM and ASIC-CXL-2, each with and without contention, for
both SNC2 panels. Each panel contains `602.gcc_s`, `605.mcf_s`, `620.omnetpp_s`,
`625.x264_s`, `631.deepsjeng_s`, and `657.xz_s`.
It verifies the archive, checks all 48 normalized runtime values
against points extracted from the original paper script, and prints a new
timestamped directory under `plots/`, containing:

- `fig12-spec-snc.pdf` and `.png`: the combined figure;
- `fig12a-snc2-off.pdf` and `.png`, and `fig12b-snc2-on.pdf` and `.png`;
- `fig12-points.csv`, including input files, runtimes and normalized values;
- `summary.json` and `plot-inputs.json`, recording the inputs and checksums.

Repeating the command creates a new directory. No SPEC installation, CXL
hardware, BIOS change or particular SNC2 configuration is needed.

Reference CSVs are grouped by BIOS configuration in `reference_data/non-snc/`
and `reference_data/snc2/`, then by `dimm/` and `asic-cxl-2/`. Each device
contains `no-contention.csv` and `contention.csv`.

The original CSVs and plotting source are in `reference_data/`; the combined
paper figure is `reference_plots/spec2017_intspeed_snc2_compare.pdf`.

## Expected results

Each panel normalizes runtime to its own SNC2 state's uncontended DIMM result;
a value above 1 means slower execution than that baseline. Compare the effect
of contention on DIMM and CXL across the two panels, and compare the new PDFs
with `reference_plots/`. `fig12-points.csv` records each plotted input and its
baseline. This command redraws fixed data; it does not switch SNC2 or run SPEC.
