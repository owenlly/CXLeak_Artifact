# Figure 7 — Requests in flight

This experiment estimates how many memory requests are waiting at a time
from measured bandwidth and latency. The three panels compare memory
devices, traffic on the same or different channels, and traffic to separate
CXL devices.

## Setup

Run on Titan with SNC2 off. First complete the three device runs in
[Figure 3](../fig3_bandwidth-latency/README.md); Figure 7(a) reuses those
measurements. Figure 7(b,c) collect new measurements on ASIC-CXL-1.

Use the dependencies listed in the [artifact README](../../README.md).
From the artifact root:

```sh
cd experiments/fig7_requests-in-flight
sudo modprobe msr
```

## Check

Check the CPU layout and the two ASIC-CXL-1 devices without measuring or
changing settings (a few seconds). Continue only if it succeeds:

```sh
python3 run.py --check
```

## Run

Generate Figure 7(a) from the most recently completed Figure 3 run for each
device (a few seconds; no additional measurement):

```sh
python3 plot.py --scope device
```

Run same-channel and cross-channel sweeps for Figure 7(b) (about 25 minutes):

```sh
sudo python3 run.py --scope channel
```

Run the cross-device sweep for Figure 7(c) (about 13 minutes):

```sh
sudo python3 run.py --scope cpu
```

Each sweep uses 0–31 bandwidth threads (32 points), sequential read/read
accesses with a 128-byte stride, 256 MiB per thread, and 20 seconds per point.
Bandwidth workers use the first N CPUs of 1–31 on socket 0 at load N.

| Sweep | Latency thread and memory | Bandwidth memory |
|---|---|---|
| Channel: same | CPU 32, socket 1 → node 2, PA6=0 | Node 2, PA6=0 |
| Channel: different | CPU 32, socket 1 → node 2, PA6=0 | Node 2, PA6=1 |
| CPU: cross-device | CPU 0, socket 0 → node 3, PA6=1 | Node 2, PA6=0 |

Nodes 2 and 3 are two ASIC-CXL-1 devices attached to socket 0. The channel
comparison changes only the bandwidth stream's PA6 value. The CPU scope
accesses separate devices from the same socket; Figure 7(a) retains the
thread placement of its Figure 3 input measurements.

The runner sets the performance governor, disables SMT and prefetchers during
measurement, and restores their previous settings on completion, error, or
Ctrl-C. Each measurement prints a new timestamped directory under `results/`,
containing raw logs, CSVs, machine-state records, and its automatically
generated PDF. Repeating a command creates a new directory.

The requests-in-flight curves are estimates calculated from measured bandwidth
and excess latency using the paper's Little's Law calculation. The PDFs are
`fig7a-device.pdf`, `fig7b-channel.pdf`, and `fig7c-cpu.pdf`; each also has a
corresponding `*-points.csv` containing the derived values.

## Expected results

Compare the PDFs and `*-points.csv` with `reference_plots/` and `reference_data/`.
The reference same-channel curve has more estimated requests in flight than
the cross-channel curve; the cross-device estimate is smaller still. These
are derived estimates, not direct queue-counter measurements. The plots use
1–29 bandwidth threads; raw measurements include 0–31.

## Plot saved measurements

Each command selects the most recently completed matching measurements,
prints its inputs, and writes a new timestamped directory under `plots/`
(a few seconds; no sudo).

Redraw Figure 7(a):

```sh
python3 plot.py --scope device
```

Redraw Figure 7(b):

```sh
python3 plot.py --scope channel
```

Redraw Figure 7(c):

```sh
python3 plot.py --scope cpu
```

After completing all measurements, redraw all three panels:

```sh
python3 plot.py --scope all
```

### Reference data

Reference measurements are grouped by scope under `reference_data/`: `device/`
contains DIMM and both ASIC-CXL devices; `channel/` contains `same-channel/` and
`cross-channel/`; `cpu/` contains the `cross-device/` sweep.
Their plots are in `reference_plots/`. Redraw them without hardware access or sudo (a few
seconds), using the commands below. New output goes to `plots/`.

```sh
python3 plot.py --scope all --results reference_data
```

## Restore after a hard interruption

After `kill -9` or a host interruption, this command restores the most recently
started run's saved settings (a few seconds). It does not stop surviving
benchmark processes: if only the runner was killed, let its remaining sweep
finish before restoring settings or starting another experiment:

```sh
sudo python3 run.py --restore latest
```
