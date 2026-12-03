# Back-end DRAM — row-hit-position test

This experiment tests whether accessing an already open DRAM row reduces
the time needed to read a sequence of addresses. It moves that access through
the sequence and compares it with a sequence of row conflicts. Both CXL
devices are measured live on Titan.

## Setup

Run on Titan with SNC2 off. Each run measures a 20-address sequence with one
row hit at positions 1–19, compared with a 20-address conflict-only sequence.

Use the dependencies in the [artifact README](../../../README.md).
From the artifact root:

```sh
cd experiments/backend-dram/row-hit-position
sudo modprobe msr
```

The benchmark source is in `benchmark/` and is compiled automatically. It runs
in user space; sudo permits physical-page verification and machine settings.

## Check

Check device identity, local CPU placement, memory availability and huge-page
support without changing settings (a few seconds):

```sh
python3 run.py --check
```

## Run

Run ASIC-CXL-1 (about 1 minute):

```sh
sudo python3 run.py --device asic-cxl-1
```

Run ASIC-CXL-2 (about 1–3 minutes):

```sh
sudo python3 run.py --device asic-cxl-2
```

| Device | CPU and socket | Local memory node | Conflict stride | Row-hit column bit |
|---|---|---:|---:|---:|
| ASIC-CXL-1 | CPU 0, socket 0 | 2 | 256 KiB | PA8 |
| ASIC-CXL-2 | CPU 32, socket 1 | 4 | 4 MiB | PA10 |

Each command scans 19 insertion positions. At each position it tests 100
address groups, repeating each of the mixed and conflict-only sequences 2,000
times, rather than running for a fixed time per point. Both sequences contain 20 independent scalar loads. Addresses are
flushed between repetitions. The row hit accesses the same row as the first
address; the other addresses select distinct rows in the same bank.

Keep other memory benchmarks idle. The program allocates CXL memory in 2 GiB
steps until it finds enough complete physical address sequences, up to 240 GiB
with at least 8 GiB left free on the target node. Allocation time depends on
physical-page availability. It releases unused memory before measurement,
locks selected pages, and checks their physical addresses and NUMA placement
before and after every address group. All memory is released on exit.

The runner selects the performance governor, disables SMT, prefetchers and
automatic NUMA balancing, then restores the previous settings on completion,
error or Ctrl-C.

Each command prints a new timestamped directory under `results/`, containing
`results.csv`, raw `samples.csv`, selected physical addresses, placement
checks, allocation and system-state records, and automatically generated
`*-row-hit-position.pdf`/PNG and `*-summary.json`. Repeating a command creates
a new directory.

## Expected results

The plot shows average sequence time per access in **TSC cycles**, using the
original experiment's integer averaging. Lower mixed-sequence time indicates
a benefit from the row hit at that position. Compare the curves across the
sweep; the test characterizes behavior consistent with row-hit preference,
without identifying the device's proprietary scheduling algorithm. Exact
fractional averages and raw tick sums are also saved. Compare each device's
curves and summary with `reference_data/` and `reference_plots/`.

## Plot saved measurements

Redraw the most recently completed run for each requested device (a few
seconds; no sudo):

```sh
python3 plot.py --device asic-cxl-1
python3 plot.py --device asic-cxl-2
```

The command validates the raw measurements and address checks, prints the
selected input and writes a new timestamped directory under `plots/`. Its
inputs are recorded in `plot-inputs.json`.

### Reference data

Reference measurements are grouped by device in `reference_data/asic-cxl-1/`
and `reference_data/asic-cxl-2/`.
Their plots are in `reference_plots/`. Redraw them without hardware access or sudo (a few
seconds), using the commands below. New output goes to `plots/`.

```sh
python3 plot.py --device all --results reference_data
```

## Restore after a hard interruption

Only after `kill -9` or a host interruption, stop any surviving benchmark from
the latest run and restore its saved settings before starting another
experiment (a few seconds):

```sh
sudo python3 run.py --restore latest
```
