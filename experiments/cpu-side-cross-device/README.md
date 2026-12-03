# CPU-Side Cross-Device Interference

This experiment tests whether traffic to ASIC-CXL-1 slows reads from DIMM
memory. It increases CXL read or write traffic while measuring DIMM latency
from each CPU socket. The measurements show how traffic to one memory device
can affect access to another.

## Setup

Run on Titan with SNC2 off and ASIC-CXL-1 available.

Use the dependencies listed in the [artifact README](../../README.md), plus
`perf` for the running kernel.
From the artifact root:

```sh
cd experiments/cpu-side-cross-device
sudo modprobe msr
```

## Check

Check the required hardware layout without measuring or changing settings
(a few seconds). Continue only if it succeeds:

```sh
python3 run.py --check
```

## Run

Run CXL write bandwidth against DIMM read latency (about 4–5 minutes):

```sh
sudo python3 run.py --bw-mode write
```

Run CXL read bandwidth against DIMM read latency (about 4–5 minutes):

```sh
sudo python3 run.py --bw-mode read
```

Each command runs CXL bandwidth threads on CPUs 1–31 of socket 0, accessing
ASIC-CXL-1 on node 2. It sweeps 0, 4, 8, 16 and 31 threads for each of the
following DIMM read-latency measurements: ten points, 20 seconds per point,
256 MiB per thread, a 128-byte bandwidth stride, and a 64-byte latency stride.

| Placement | Latency thread | Target memory |
|---|---|---|
| Same socket | CPU 0, socket 0 | DIMM node 0, local access |
| Remote socket | CPU 32, socket 1 | DIMM node 0, remote access |

Both placements access the same DIMM on socket 0. The remote-socket case moves
only the latency thread to socket 1, while CXL traffic continues on socket 0.
The experiment also collects host-aggregated CXL receive-buffer and IMC
request-queue insertion counts. Both commands together take about 8–10 minutes.

The runner sets the performance governor, disables SMT and prefetchers during
measurement, and restores their previous settings on completion, error, or
Ctrl-C.

Each command automatically generates its PDF and prints a new timestamped
result directory under `results/`, containing the CSVs, raw logs, and run
metadata. Repeating a command creates a new directory.

The PDF is `cross_device_interference.pdf`.

## Expected results

Compare the local and remote DIMM latency curves at the same CXL worker count.
In `reference_data/`, local DIMM latency increases more than remote DIMM latency,
especially with CXL writes. Compare the PDF and summary CSV against the matching
read/write run in `reference_plots/` and `reference_data/`. The host-wide PMC
counts describe accompanying traffic; they do not isolate one process or socket.

## Plot saved measurements

The following commands use the most recently completed matching measurements
and print the selected input directories. Each takes a few seconds, needs no
sudo, and writes a new timestamped directory under `plots/`.

Redraw the write-bandwidth run:

```sh
python3 plot.py --bw-mode write
```

Redraw the read-bandwidth run:

```sh
python3 plot.py --bw-mode read
```

### Reference data

Reference measurements are grouped by bandwidth mode in `reference_data/read/`
and `reference_data/write/`, each with `same-socket/` and `remote-socket/` comparisons.
Their plots are in `reference_plots/`. Redraw them without hardware access or sudo (a few
seconds), using the commands below. New output goes to `plots/`.

```sh
# write
python3 plot.py --bw-mode write --results reference_data
# read
python3 plot.py --bw-mode read --results reference_data
```

## Restore after a hard interruption

After `kill -9` or a host interruption, this command restores the most recently
started run's saved settings (a few seconds). It does not stop surviving
benchmark processes: if only the runner was killed, let its remaining sweep
finish before restoring settings or starting another experiment:

```sh
sudo python3 run.py --restore latest
```
