# Archived Figure 5 measurements

These original measurements show DIMM and ASIC-CXL-2 latency under bandwidth
traffic in another SNC domain on the same socket. They can regenerate
Figure 5(a,b) when the SNC2 hardware/BIOS configuration cannot be arranged.

## Setup

Use Python 3, NumPy, and Matplotlib. No sudo or hardware changes are needed.
From the artifact root:

```sh
cd experiments/fig5_cross-snc/latency
```

## Plot saved measurements

Redraw both devices from the archived CSVs (a few seconds):

```sh
python3 plot.py --device all --results reference_data
```

The command writes `fig5a-dimm.pdf` and `fig5b-asic-cxl-2.pdf` into a new directory
under `plots/`, without changing machine settings. For live measurements and
thread placement, follow the [experiment README](../README.md).

## Expected results

DIMM latency remains close to idle while ASIC-CXL-2 latency rises under load.
Compare the regenerated panels with `reference_plots/` in the experiment folder.
Each device contains 16 points (0–15 bandwidth threads, 20 seconds per point).
Plotting reads these fixed points and launches no benchmark.

## Included data

The CSVs and logs were copied without changing their bytes from
`cxl_contention_security/bandwidth-latency_inter_mixed/results_paper/l2_prefetcher_off/snc/`.
The device directories are `dimm/` and `asic-cxl-2/`. Each contains `summary.csv`,
`run.log`, and `logs/bw_0.log` through `logs/bw_15.log`.
`manifest.json` records source mappings and hashes. The CSV's `log_file` values
retain collection-time absolute paths; the corresponding logs are available
under each bundled device directory's `logs/` folder.
