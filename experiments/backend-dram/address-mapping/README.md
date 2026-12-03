# Back-end DRAM — user-space address-mapping validation

This experiment tests which physical-address bits select DRAM rows and
columns on ASIC-CXL-1 and ASIC-CXL-2. It compares access times for addresses
that differ in selected bits, using fresh measurements on Titan.

## Setup

Run on Titan with SNC2 off. The benchmark runs in user space; sudo is
required for physical page numbers, page locking, and system configuration.

Use the dependencies in the [artifact README](../../../README.md).
From the artifact root:

```sh
cd experiments/backend-dram/address-mapping
sudo modprobe msr
```

## Check

Check the CPU, CXL device, NUMA placement, physical-address window, and available
memory without allocating memory or changing settings (a few seconds):

```sh
python3 run.py --check
```

## Run

Run ASIC-CXL-1 on CPU 0, accessing node 2 locally on socket 0 (about 1–3 minutes):

```sh
sudo python3 run.py --device asic-cxl-1
```

Run ASIC-CXL-2 on CPU 32, accessing node 4 locally on socket 1 (about 1–3 minutes):

```sh
sudo python3 run.py --device asic-cxl-2
```

Each command tests PA6–PA36. For every covered bit it measures 100 address
sets, with 5,000 repetitions for each of four conditions (no fixed seconds
per point): flip the tested bit,
flip a row-control bit, flip both, and flip a column-control bit. The benchmark
checks actual physical-address XOR masks and verifies page placement before
and after measuring each set. It accesses only its own allocated pages.

Allocation grows in 2 GiB steps to at most 240 GiB on the selected device,
leaving at least 8 GiB free at the initial availability check. Unused pages
are released before timing; all allocations are released on exit. Keep other
memory benchmarks idle. The runner sets the performance governor, disables
SMT, prefetchers, and automatic NUMA balancing, then restores their previous
settings on completion, error, or Ctrl-C.

Each command prints a new timestamped directory under `results/`, containing
raw `pairs.csv`, allocation/coverage records,
machine-state records, and automatically generated `*-mapping.csv`, JSON,
PDF, and PNG files. Repeating a command creates a new directory.

## Expected results

Compare the measured latency for each flipped bit with the row and column
controls: row-conflict accesses should be slower than column accesses. The
controls are PA18/PA8 on ASIC-CXL-1 and PA22/PA10 on ASIC-CXL-2. Use the paired
confidence intervals and the summary CSV's `comparison` column to compare with
the paper mapping and `reference_data/`/`reference_plots/`. A completed run does
not establish every bit: physical-address coverage and timing separation matter.
This test groups bank/channel behavior together; it does not separate them.

For the additional channel-placement experiment with bank-bit controls, follow
the [channel test instructions](../channel-mapping/README.md).

## Plot saved measurements

Select the most recently completed measurement for the requested device and
write a new timestamped directory under `plots/` (a few seconds; no sudo):

```sh
python3 plot.py --device asic-cxl-1
python3 plot.py --device asic-cxl-2
```

The plots use measured latency and paired bootstrap confidence intervals.
Gray bands mark bits without sufficient timing evidence or address coverage. The input run is printed and
recorded in `plot-inputs.json`.

### Reference data

Reference measurements are grouped by device in `reference_data/asic-cxl-1/`
and `reference_data/asic-cxl-2/`.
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
