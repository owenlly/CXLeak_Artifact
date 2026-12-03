# Figure 15 — Burst-induced latency fluctuations

This experiment examines how a short burst of memory traffic changes latency
on DIMM and both CXL devices. Panel (a) measures the burst response live on
Titan; panel (b) reconstructs latency variability from the paper's original
traces.

## Setup

Use Titan with SNC2 off and both ASIC-CXL-1 and ASIC-CXL-2 available.
GCC, make, libnuma development headers, msr-tools, Python 3, NumPy and
Matplotlib are required. From the artifact root:

```sh
cd experiments/fig15_burst-fluctuations
```

Run one measurement at a time. The runner selects performance mode and disables
SMT, prefetchers and automatic NUMA balancing during measurement. It restores
the original settings on completion, error, or Ctrl-C.

## Check

Check the hardware and dependencies without changing settings
(about 1–3 seconds):

```sh
python3 run.py --scope burst --check
```

## Run

Measure Figure 15(a) on all three devices and generate its plots
(about 1–2 minutes):

```sh
sudo python3 run.py --scope burst
```

The command runs DIMM, ASIC-CXL-1 and ASIC-CXL-2 sequentially. Each device
uses a 5-second measurement, with one extra thread generating a 100-millisecond
burst at the 2-second mark. DIMM has 24 background threads; each CXL device
has 12. All accesses are sequential reads with a 64-byte stride and a
256 MiB buffer per thread. There is one burst trial per device.

| Device and target memory | Latency CPU | Background CPUs | Burst CPU |
|---|---|---|---|
| DIMM, node 0, socket 0 | 0 | 1–24 | 25 |
| ASIC-CXL-1, node 2, socket 0 | 0 | 1–12 | 13 |
| ASIC-CXL-2, node 4, socket 1 | 32 | 33–44 | 45 |

All threads are local to the selected memory's socket; each comparison adds
one temporary reader to the otherwise unchanged background load.

It prints a new timestamped directory under `results/`, containing the raw
10-microsecond latency bins, benchmark logs, Figure 15(a) PDFs/PNGs,
plotted points, summary metrics and saved machine settings.

Figure 15(b) uses archived data because a complete live run takes about
90–100 minutes: 3 devices × 13 thread settings × 5 trials × 20 seconds,
plus warmup and pauses. The thread settings are 0–12 inclusive. All 195
original traces are included; the command
below recalculates the 39 CV points from them.

## Expected results

In panel (a), compare baseline, the 2.0–2.1 s burst interval, and recovery in
`fig15a-metrics.csv` and the latency curves. Panel (b) reports the coefficient
of variation (standard deviation divided by mean latency): larger CV means
more variable latency. Compare its 39 points with the archived summary and
both panels with `reference_plots/`.

## Plot saved measurements

Redraw Figure 15(a) from the latest completed live measurement
(about 5–10 seconds; no sudo):

```sh
python3 plot.py --scope burst
```

Generate Figure 15(b) from the original traces (about 5–10 seconds; no sudo):

```sh
python3 plot.py --scope cv
```

Combine the latest live (a) with archived (b) (about 5–10 seconds):

```sh
python3 plot.py --scope all
```

### Reference data

Reference traces are grouped by panel in `reference_data/burst/` and
`reference_data/variation/`, then by `dimm/`, `asic-cxl-1/`, and `asic-cxl-2/`.
Each variation dataset further groups its five trials by amplifier thread count.

To redraw both panels entirely from the original paper data
(about 5–10 seconds):

```sh
python3 plot.py --scope all --results reference_data
```

Each plot command prints a new timestamped directory under `plots/`.
Outputs depend on the selected scope:

| Output | Contents |
|---|---|
| `fig15-burst-fluctuations.pdf` / `.png` | Combined (a,b), with live/archived panels labeled |
| `fig15a-burst-response.pdf` / `.png` | Panel (a), using the paper's layout, binning and spike filter |
| `fig15a-burst-response-raw.pdf` / `.png` | Panel (a), without spike replacement |
| `shared-device-legend.pdf` / `.png` | Separate device legend, as in the paper |
| `fig15b-trace-variation.pdf` / `.png` | Panel (b), CV versus amplifier thread count |
| `fig15a-points.csv` | Raw and plotted burst latency, including filter flags |
| `fig15a-metrics.csv` | Baseline, burst and post-burst mean latency |
| `fig15b-points.csv`, `fig15b-per-run.csv` | CV summaries and statistics for all 195 traces |
| `summary.json`, `plot-inputs.json` | Per-panel data sources, statistics and checksums |

Repeating a command creates a new directory. Plotting needs no CXL hardware,
sudo or machine-setting changes. The original one-millisecond binning and
spike filter are used for (a); an unfiltered plot is also saved. The archived
CV values are checked against the paper's saved points.

Original traces, summaries and plotting scripts are in `reference_data/`;
the paper PDFs are in `reference_plots/`. Source details are recorded in
`manifest.json`; the single spike replacement is recorded in
`reference_data/burst/plot_filter_log.csv`.

## Restore after a hard interruption

Normal completion and Ctrl-C restore settings automatically. After a killed
runner, stop its remaining benchmark and restore its saved state
(usually under 1 minute):

```sh
sudo python3 run.py --restore latest
```
