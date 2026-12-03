# Figure 14 — Contention-based covert channel on ASIC-CXL-1

This experiment shows how shared CXL memory contention carries a signal
between two processes. Figure 14(a) shows the receiver's latency trace;
Figure 14(b) compares bandwidth and error rate at different sender buffer
sizes. The command redraws the paper's original measurements.

## Setup

Python 3, NumPy and Matplotlib are required. From the artifact root:

```sh
cd experiments/fig14_covert-channel
```

## Plot saved measurements

Regenerate Figure 14(a,b) (about 1–3 seconds; no sudo):

```sh
python3 plot.py
```

The command verifies the archive, plots the 51 saved latency samples, and
recalculates bandwidth and error rate from 40 measurements: 10 trials each
at 2, 4, 8 and 16 KB. It checks the calculated values against the saved summary.
The curves show means; the error-rate bars span the minimum and maximum.
It prints a new timestamped directory under `plots/`, containing:

- `fig14-covert-channel.pdf` and `.png`, with both panels;
- `fig14a-signal-trace.pdf` and `.png`;
- `fig14b-bandwidth-error.pdf` and `.png`;
- `fig14a-points.csv` and `fig14b-points.csv`;
- `summary.json` and `plot-inputs.json`, recording the inputs and checksums.

Repeating the command creates a new directory. This workflow uses archived
measurements and needs no CXL hardware, BIOS change or machine-setting changes.

Reference data separates the two panels: `reference_data/single-bit/trace.csv`
for (a), and `reference_data/buffer-size/trials.csv` and `summary.csv` for (b).

The three original CSVs and original plotting script are in `reference_data/`;
the two original paper PDFs are in `reference_plots/`. Source paths and
checksums are recorded in `manifest.json`.

## Expected results

Panel (a) shows low/high receiver-latency intervals corresponding to the
sender's signal. Panel (b) shows the measured bandwidth/error tradeoff for
2, 4, 8, and 16 KB buffers. Compare `fig14a-points.csv` and `fig14b-points.csv`
with the saved CSVs in `reference_data/`, and compare both panels with
`reference_plots/`. The command reads fixed samples and trials; it does not
launch a sender or receiver.
