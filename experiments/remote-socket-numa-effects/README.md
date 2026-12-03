# Remote-Socket NUMA Effects

This experiment tests how memory interference changes when the traffic comes
from the other CPU socket. It measures DIMM and both CXL devices while keeping
the latency probe and memory location fixed. The new measurements are
compared with the local-traffic results from Figure 3.

## Setup

Run on Titan with SNC2 off. First run the three devices in
[Figure 3](../fig3_bandwidth-latency/README.md) to collect your local comparison.
The runner selects the most recently completed Figure 3 run for each device,
prints that directory, and records it with the new remote measurements.

Use the dependencies listed in the [artifact README](../../README.md).
From the artifact root:

```sh
cd experiments/remote-socket-numa-effects
sudo modprobe msr
```

## Check

Check the required hardware layout without measuring or changing settings
(a few seconds). Continue only if it succeeds:

```sh
python3 run.py --check
```

## Run

Run remote bandwidth cores for DIMM (about 12–13 minutes):

```sh
sudo python3 run.py --device dimm
```

Run remote bandwidth cores for ASIC-CXL-1 (about 13–14 minutes):

```sh
sudo python3 run.py --device asic-cxl-1
```

Run remote bandwidth cores for ASIC-CXL-2 (about 13–14 minutes):

```sh
sudo python3 run.py --device asic-cxl-2
```

Each command uses 0–31 sequential read-bandwidth threads (32 points), read
latency, a 64-byte stride, 20 seconds per point, and 256 MiB per thread.
At load N, the first N bandwidth CPUs in the range are used.

| Device and memory | Latency CPU, unchanged | Figure 3 bandwidth CPUs | This experiment's bandwidth CPUs |
|---|---|---|---|
| DIMM, node 0, socket 0 | CPU 32, socket 1 | 1–31, socket 0 | 33–63, socket 1 |
| ASIC-CXL-1, node 2, socket 0 | CPU 32, socket 1 | 1–31, socket 0 | 33–63, socket 1 |
| ASIC-CXL-2, node 4, socket 1 | CPU 0, socket 0 | 33–63, socket 1 | 1–31, socket 0 |

Both streams access the device in the first column. The latency thread remains
remote; only bandwidth workers move from the memory's local socket to the
other socket.

The runner sets the performance governor, disables SMT and prefetchers during
measurement, and restores their previous settings on completion, error, or
Ctrl-C.

Each command automatically generates its PDF and prints a new timestamped
result directory under `results/`, containing the CSVs, raw logs, and run
metadata. Repeating a command creates a new directory.

The PDFs are `dimm-remote-socket.pdf`, `asic-cxl-1-remote-socket.pdf`, and
`asic-cxl-2-remote-socket.pdf`.

## Expected results

Compare local and remote bandwidth/latency curves for each device, using the
Figure 3 baseline recorded with the run. The reference CXL runs reach lower
bandwidth with remote workers; DIMM's peak changes much less. Compare the PDFs
and summary CSVs with `reference_data/` and `reference_plots/` for the same device.

## Plot saved measurements

The following commands use the most recently completed matching measurements
and print the selected input directories. Each takes a few seconds, needs no
sudo, and writes a new timestamped directory under `plots/`.
The local curve comes from the Figure 3 directory recorded by the selected
remote run, so replotting preserves the original comparison.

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
`reference_data/asic-cxl-1/`, and `reference_data/asic-cxl-2/`. Each contains
`local/` for the Figure 3 baseline and `remote/` for the remote-worker sweep.
Their plots are in `reference_plots/`. Redraw them without hardware access or sudo (a few
seconds), using the commands below. New output goes to `plots/`.

```sh
# dimm
python3 plot.py --device dimm --results reference_data
# asic-cxl-1
python3 plot.py --device asic-cxl-1 --results reference_data
# asic-cxl-2
python3 plot.py --device asic-cxl-2 --results reference_data
```

## Restore after a hard interruption

After `kill -9` or a host interruption, this command restores the most recently
started run's saved settings (a few seconds). It does not stop surviving
benchmark processes: if only the runner was killed, let its remaining sweep
finish before restoring settings or starting another experiment:

```sh
sudo python3 run.py --restore latest
```
