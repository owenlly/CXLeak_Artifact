# Cross-Machine CXL Pool Interference

This experiment examines whether traffic from one machine affects another
machine using the same CXL memory pool. The commands redraw the two figures
from the paper's original measurements. The Pool-CXL device is a prototype
owned by a third-party company, so we cannot provide reviewers with access
to it.

## Setup

Python 3, NumPy, and Matplotlib are required. From the artifact root:

```sh
cd experiments/cross-machine-cxl-pool
```

The command only reads the bundled CSVs; it needs no hardware or BIOS changes
and does not modify machine settings.

## Plot saved measurements

Regenerate both panels (a few seconds; no sudo):

```sh
python3 plot.py
```

The latency panel reads 23 saved bandwidth/latency points. The bandwidth
panel holds H0 at 24 threads and varies H1 over the 22 recorded settings
(1–21 and 23 threads). These are archived sweeps; this command launches no
workloads on either machine. It verifies the archive and prints a new timestamped directory under
`plots/`, containing `latency_vs_bw.pdf`, `bw_contention.pdf`, and
`plot-inputs.json`. Repeating the command creates a new directory.

The CSVs are copied directly from the paper repository into `reference_data/`; the original paper
PDFs are in `reference_plots/`. File sources, checksums, and data limitations
are recorded in [the archive notes](reference_data/README.md) and `manifest.json`.

## Expected results

Increasing traffic on one machine raises the other machine's memory latency;
in the bandwidth panel, H0 loses bandwidth as H1's load grows. Compare the new
PDFs with `reference_plots/` and the plotted points with the two CSVs in
`reference_data/`. The archive notes identify the corrected fixed-load legend
and the missing 22-thread measurement.
