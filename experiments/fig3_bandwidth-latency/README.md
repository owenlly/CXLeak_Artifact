# Figure 3(a–c) — Bandwidth and latency

This experiment measures how read latency changes as memory traffic increases
on DIMM, ASIC-CXL-1, and ASIC-CXL-2. It adds read threads and plots the measured
bandwidth and latency against the thread count, using fresh measurements on Titan.

## Setup

Run on Titan with SNC2 off.

Use the dependencies listed in the [artifact README](../../README.md).
From the artifact root:

```sh
cd experiments/fig3_bandwidth-latency
sudo modprobe msr
```

## Check

Check the required hardware layout without measuring or changing settings
(a few seconds). Continue only if it succeeds:

```sh
python3 run.py --check
```

## Run

Run DIMM for Figure 3(a) (about 12 minutes):

```sh
sudo python3 run.py --device dimm
```

Run ASIC-CXL-1 for Figure 3(b) (about 13 minutes):

```sh
sudo python3 run.py --device asic-cxl-1
```

Run ASIC-CXL-2 for Figure 3(c) (about 13 minutes):

```sh
sudo python3 run.py --device asic-cxl-2
```

Each device uses read bandwidth and read latency, with 0–31 bandwidth threads,
20 seconds per point (32 points), 256 MiB per thread, and 64-byte sequential
accesses.

| Device | Memory node and socket | Latency thread | Bandwidth threads |
|---|---|---|---|
| DIMM | Node 0, socket 0 | CPU 32, socket 1 | CPUs 1–31, socket 0 |
| ASIC-CXL-1 | Node 2, socket 0 | CPU 32, socket 1 | CPUs 1–31, socket 0 |
| ASIC-CXL-2 | Node 4, socket 1 | CPU 0, socket 0 | CPUs 33–63, socket 1 |

Both streams access the selected device. Bandwidth threads are local to its
socket; the latency thread is on the other socket. At load N, the first N
bandwidth CPUs in the listed range are used; load 0 measures idle latency.


The runner sets the performance governor, disables SMT and prefetchers during
measurement, and restores their previous settings on completion, error, or
Ctrl-C.

Each command automatically generates its PDF and prints a new timestamped
result directory under `results/`, containing the CSVs, raw logs, and run
metadata. Repeating a command creates a new directory.

The PDFs are `fig3a-dimm.pdf`, `fig3b-asic-cxl-1.pdf`, and `fig3c-asic-cxl-2.pdf`.

Alternatively, run all listed devices sequentially (about 38–40 minutes):

```sh
sudo python3 run.py --device all
```

## Expected results

The figures display 1–29 bandwidth threads, as in the paper; the CSVs retain
all 32 measured points (0–31).

Bandwidth should rise toward saturation, while latency increases under load.
The reference CXL curves show a larger latency increase than DIMM.
Compare the new PDF and device `summary.csv` with the corresponding files in
`reference_plots/` and `reference_data/`. Compare the curve shapes and saturation
region; live values can vary with background activity.

## Plot saved measurements

The following commands use the most recently completed matching measurements
and print the selected input directories. Each takes a few seconds, needs no
sudo, and writes a new timestamped directory under `plots/`.

Redraw DIMM:

```sh
python3 plot.py --device dimm
```

Redraw ASIC-CXL-1:

```sh
python3 plot.py --device asic-cxl-1
```

Redraw ASIC-CXL-2:

```sh
python3 plot.py --device asic-cxl-2
```

### Reference data

Reference measurements are grouped by device in `reference_data/dimm/`,
`reference_data/asic-cxl-1/`, and `reference_data/asic-cxl-2/`.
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
