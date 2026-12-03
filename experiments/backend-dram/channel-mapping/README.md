# Back-end DRAM — channel-placement test

This experiment tests whether choosing different address-bit values reduces
interference between memory accesses. It compares bandwidth and latency on
ASIC-CXL-1 and ASIC-CXL-2 to check the paper's channel mapping. Measurements
are collected live on Titan.

## Setup

Run on Titan with SNC2 off. PA6 is the paper's channel bit on ASIC-CXL-1
and a bank bit on ASIC-CXL-2. PA7 and PA17 serve as additional bank-bit
controls on both devices.

Use the dependencies in the [artifact README](../../../README.md).
From the artifact root:

```sh
cd experiments/backend-dram/channel-mapping
sudo modprobe msr
```

## Check

Check device identity, local physical CPUs, NUMA placement, memory availability,
huge-page support, and LLC size without changing settings (a few seconds):

```sh
python3 run.py --check
```

## Run

Run ASIC-CXL-1, with the probe on CPU 0 and bandwidth workers on CPUs 1–30,
using node 2; all are local to socket 0 (about 7–8 minutes):

```sh
sudo python3 run.py --device asic-cxl-1
```

Run ASIC-CXL-2, with the probe on CPU 32 and bandwidth workers on CPUs 33–62,
using node 4; all are local to socket 1 (about 8–9 minutes):

```sh
sudo python3 run.py --device asic-cxl-2
```

Each command tests PA6, PA7, and PA17. For each bit it runs three trials of:

- An idle pointer-chasing probe.
- 4, 8, and 15 bandwidth workers accessing either the same bit value as the
  probe or the opposite value.
- 30 workers accessing one bit value, compared with 15 workers on each value.
  Both probe values are tested.

Each point has 0.5 seconds of warmup and 3 seconds of measurement. The 11
conditions are shuffled within each trial, giving 99 points per device.
The benchmark uses 8 GiB of owned, locked CXL memory. Each bandwidth worker
reads a selected 128 MiB footprint; the random pointer-chasing probe uses
256 MiB, exceeding Titan's local LLC. Physical-address bits and NUMA placement
are verified before and after every point.

Keep other memory benchmarks idle. The runner sets the performance governor,
disables SMT, prefetchers, and automatic NUMA balancing, then restores their
previous settings on completion, error, or Ctrl-C. Memory is released on exit.

Each command prints a new timestamped directory under `results/`, containing
raw `measurements.csv`, physical allocation and placement checks, machine-state
records, and automatically generated `*-channel.pdf`, PNG, and summary CSV/JSON
files. Repeating a command creates a new directory.

## Expected results

The top plot compares probe latency under the same-value and opposite-value
loads. Lines show trial medians; error bars show the trial range. The bottom
plot compares bandwidth at 15 and 30 workers; dots show individual measurements.
`split_gain` in the summary compares split-value versus same-value bandwidth
at the same total of 30 workers. `latency_ratio_8`, for example, compares probe
latency under eight same-value workers versus eight opposite-value workers.

Compare PA6 against the bank controls using both the latency curves and
bandwidth results. Bandwidth growth alone does not identify a channel bit;
bank parallelism also affects throughput, and shared CXL resources can limit
channel scaling. Compare the ratios and curves with the same device in
`reference_data/` and `reference_plots/`; this supplies behavioral evidence
for the paper mapping.

## Plot saved measurements

Select the most recently completed measurement for the requested device and
write a new timestamped directory under `plots/` (a few seconds; no sudo):

```sh
python3 plot.py --device asic-cxl-1
python3 plot.py --device asic-cxl-2
```

The selected input is printed and recorded in `plot-inputs.json`.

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
