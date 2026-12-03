# Figure 4(c,d) — Write bandwidth and read latency with prefetching

This experiment tests how CPU prefetching affects read latency during heavy
write traffic on ASIC-CXL-1 and ASIC-CXL-2. It measures bandwidth and latency
with prefetchers off and on, using fresh measurements on Titan.

## Setup

Run on Titan with SNC2 off.

Use the dependencies listed in the [artifact README](../../README.md).
From the artifact root:

```sh
cd experiments/fig4_prefetching
sudo modprobe msr
```

## Check

Check the required hardware layout without measuring or changing settings
(a few seconds). Continue only if it succeeds:

```sh
python3 run.py --check
```

## Run

Run ASIC-CXL-1 for Figure 4(c) (about 25 minutes):

```sh
sudo python3 run.py --device asic-cxl-1
```

Run ASIC-CXL-2 for Figure 4(d) (about 25 minutes):

```sh
sudo python3 run.py --device asic-cxl-2
```

Each device uses 0–31 write-bandwidth threads and measures read latency, first
with prefetchers off and then on: two 32-point sweeps, 20 seconds per point,
256 MiB per thread, and 64-byte sequential accesses. Only the prefetcher state
changes between the two sweeps.

| Device | Memory node and socket | Latency thread | Bandwidth threads |
|---|---|---|---|
| ASIC-CXL-1 | Node 2, socket 0 | CPU 32, socket 1 | CPUs 1–31, socket 0 |
| ASIC-CXL-2 | Node 4, socket 1 | CPU 0, socket 0 | CPUs 33–63, socket 1 |

Both streams access the selected device. Bandwidth threads are local to its
socket; the latency thread is on the other socket. At load N, the first N
bandwidth CPUs in the listed range are used; load 0 measures idle latency.


The runner sets the performance governor and disables SMT. It switches
prefetchers off for the first sweep and on for the second, then restores all
previous settings on completion, error, or Ctrl-C.

Each command automatically generates its PDF and prints a new timestamped
result directory under `results/`, containing the CSVs, raw logs, and run
metadata. Repeating a command creates a new directory.

The PDFs are `fig4c-asic-cxl-1.pdf` and `fig4d-asic-cxl-2.pdf`.

Alternatively, run all listed devices sequentially (about 50 minutes):

```sh
sudo python3 run.py --device all
```

## Expected results

The figures display 1–29 bandwidth threads, as in the paper; the CSVs retain
all 32 measured points (0–31).

Compare prefetch-off and prefetch-on curves at the same bandwidth-thread count.
In the reference measurements, prefetching lowers read latency on ASIC-CXL-1
and raises it on ASIC-CXL-2 over much of the loaded range.
Compare the new PDF and device `summary.csv` with the corresponding files in
`reference_plots/` and `reference_data/`. Compare the curve shapes and saturation
region; live values can vary with background activity.

## Plot saved measurements

The following commands use the most recently completed matching measurements
and print the selected input directories. Each takes a few seconds, needs no
sudo, and writes a new timestamped directory under `plots/`.

Redraw ASIC-CXL-1:

```sh
python3 plot.py --device asic-cxl-1
```

Redraw ASIC-CXL-2:

```sh
python3 plot.py --device asic-cxl-2
```

### Reference data

Reference measurements are grouped by device in `reference_data/asic-cxl-1/`
and `reference_data/asic-cxl-2/`. Each contains `write-bw-read-lat-off/` and
`write-bw-read-lat-on/` for the prefetcher comparison.
Their plots are in `reference_plots/`. Redraw them without hardware access or sudo (a few
seconds), using the commands below. New output goes to `plots/`.

```sh
python3 plot.py --device all --results reference_data
```

## Restore after a hard interruption

After `kill -9` or a host interruption, this command restores the most recently
started run's saved settings (a few seconds). It does not stop surviving
benchmark processes: if only the runner was killed, let its remaining sweep
finish before restoring settings or starting another experiment:

```sh
sudo python3 run.py --restore latest
```
