# Figure 5 — Cache capacity

This experiment measures how much last-level cache is usable for data in
local DIMM and ASIC-CXL-2 memory. It measures read latency as the data size
grows, with SNC2 off and on, to locate the point where data stops fitting
in cache.

## Setup

Run the non-SNC baseline before the BIOS change, then the SNC2 comparison
after ASIC-CXL-1 is removed and SNC2 is enabled in BIOS. Both runs compare
local DIMM and local ASIC-CXL-2 with a pointer-chasing benchmark on CPU 32.

Use the dependencies listed in the [artifact README](../../../README.md).
From the artifact root:

```sh
cd experiments/fig5_cross-snc/cache
```

## Check

Check the non-SNC baseline layout (a few seconds):

```sh
python3 run.py --check --require-non-snc
```

After the hardware change and reboot, enter this directory again and check
SNC2 instead (a few seconds). Continue only if the relevant check succeeds:

```sh
python3 run.py --check --require-snc2
```

## Run

Run the non-SNC baseline (about 2 minutes):

```sh
python3 run.py --device all --require-non-snc
```

After enabling SNC2 in BIOS, run the SNC2 comparison (about 2 minutes):

```sh
python3 run.py --device all --require-snc2
```

Both commands run DIMM followed by ASIC-CXL-2. CPU 32 is on socket 1 in both
configurations: it reads DIMM node 1 with SNC2 off or DIMM node 2 with SNC2 on,
and ASIC-CXL-2 node 4 in either case. Thus both devices remain local; the BIOS
change alters the SNC/cache partitioning.

For the 160 MiB socket LLC, the default sizes are 1, 2, 4, 8, 10, 20, 40, 80,
120, 140, 150, 160, 170, 180, 200, 240, and 320 MiB. Each size has three
independent trials per device. A trial warms up for two pointer-chain traversals,
then times three repetitions of at least two traversals and at least 2 million
loads each, reporting the median. The summary takes the median trial: there
is no fixed seconds-per-point setting, and larger sizes take longer.

Each command automatically generates `cache_capacity.pdf` and prints a new
timestamped directory under `results/`, containing per-device `summary.csv`,
`raw_trials.csv`, logs, and `environment.json`. Repeating a command creates a
new directory. This benchmark needs no sudo and does not change the CPU
governor, SMT, or prefetcher settings.

## Expected results

With SNC2 off, both curves should show the full socket LLC boundary (about
160 MiB). With SNC2 on, compare DIMM's expected half-LLC boundary (about
80 MiB) with ASIC-CXL-2's expected full-LLC boundary (about 160 MiB). Compare
the latency knees in `cache_capacity.pdf` and `summary.csv` with the matching
SNC state in `reference_data/` and `reference_plots/`.

## Plot saved measurements

Each command selects the most recently completed run with the requested SNC2
state, prints its input directory, and writes a new timestamped directory
under `plots/` (a few seconds; no sudo):

Redraw the non-SNC baseline:

```sh
python3 plot.py --device all --require-non-snc
```

Redraw the SNC2 comparison:

```sh
python3 plot.py --device all --require-snc2
```

### Reference data

The two reference datasets are the required BIOS comparison:

| Configuration | Reference measurements | Reference plot |
|---|---|---|
| SNC2 off | `reference_data/runs/non-snc/` | `reference_plots/non-snc/cache_capacity.pdf` |
| SNC2 on | `reference_data/runs/snc2/` | `reference_plots/snc2/cache_capacity.pdf` |

Each dataset contains DIMM and ASIC-CXL-2 measurements. Redraw them without hardware access or sudo (a few
seconds), using the commands below. New output goes to `plots/`.

```sh
# non-snc
python3 plot.py --device all --require-non-snc --results reference_data
# snc2
python3 plot.py --device all --require-snc2 --results reference_data
```

## Restore after a hard interruption

No machine settings need restoration for this benchmark. Repeat the run to
collect a complete dataset after an interrupted measurement.
