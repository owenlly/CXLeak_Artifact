# Figure 5(a,b) — Cross-SNC latency

This experiment tests whether memory traffic in one SNC domain slows reads
in another domain on the same CPU socket. It compares DIMM and ASIC-CXL-2
by measuring latency as traffic increases. The default commands collect
fresh measurements on Titan with SNC2 enabled.

## Setup

Run after ASIC-CXL-1 is removed, SNC2 is enabled in BIOS, and Titan
has rebooted. Keep ASIC-CXL-2 available. **SNC2 does not take effect on Titan
while ASIC-CXL-1 is installed.** The topology check must pass before measuring.

Use the dependencies listed in the [artifact README](../../../README.md).
From the artifact root:

```sh
cd experiments/fig5_cross-snc/latency
sudo modprobe msr
```

## Check

Check the required hardware layout without measuring or changing settings
(a few seconds). Continue only if it succeeds:

```sh
python3 run.py --check
```

## Run

Run DIMM for Figure 5(a) (about 6 minutes):

```sh
sudo python3 run.py --device dimm
```

Run ASIC-CXL-2 for Figure 5(b) (about 6 minutes):

```sh
sudo python3 run.py --device asic-cxl-2
```

Each device uses 0–15 bandwidth threads (16 points), sequential read/read
accesses with a 64-byte stride, 20 seconds per point, and 256 MiB per thread.
At load N, the first N bandwidth CPUs below are used.

| Device | Latency thread and memory | Bandwidth threads and memory |
|---|---|---|
| DIMM | CPU 16, SNC node 1, reads DIMM node 1 | CPUs 1–15, SNC node 0, read DIMM node 0 |
| ASIC-CXL-2 | CPU 48, SNC node 3, reads CXL node 4 | CPUs 32–46, SNC node 2, read CXL node 4 |

The DIMM comparison is within socket 0; the CXL comparison is within socket 1.
In both cases the threads occupy different SNC domains on the same socket.
DIMM traffic goes to separate memory nodes, while both CXL streams reach the
same device. SNC2 is configured in BIOS and is not changed by the runner.

The runner sets the performance governor, disables SMT and prefetchers during
measurement, and restores their previous settings on completion, error, or
Ctrl-C.

Each command automatically generates its PDF and prints a new timestamped
result directory under `results/`, containing the CSVs, raw logs, and run
metadata. Repeating a command creates a new directory.

The PDFs are `fig5a-dimm.pdf` and `fig5b-asic-cxl-2.pdf`.

Alternatively, run all listed devices sequentially (about 12–14 minutes):

```sh
sudo python3 run.py --device all
```

## Expected results

DIMM latency should remain close to idle latency as traffic increases in the
other SNC domain. ASIC-CXL-2 latency should rise because both domains share the
CXL device. Compare the curves and per-device `summary.csv` with
`reference_plots/` and `reference_data/` for Figure 5(a,b). The plots show
1–15 bandwidth threads; the CSVs also retain the idle 0-thread baseline.

## Plot saved measurements

The following commands use the most recently completed matching measurements
and print the selected input directories. Each takes a few seconds, needs no
sudo, and writes a new timestamped directory under `plots/`.

Redraw DIMM:

```sh
python3 plot.py --device dimm
```

Redraw ASIC-CXL-2:

```sh
python3 plot.py --device asic-cxl-2
```

### Reference data

If the BIOS configuration is unavailable, regenerate both panels from the
included original paper measurements (a few seconds):

```sh
python3 plot.py --device all --results reference_data
```

These commands use `reference_data/`, write a new directory under `plots/`,
and need no sudo. Compare with `reference_plots/`; the
[source records](reference_data/README.md) identify the bundled CSVs and logs.

## Restore after a hard interruption

After `kill -9` or a host interruption, this command restores the most recently
started run's saved settings (a few seconds). It does not stop surviving
benchmark processes: if only the runner was killed, let its remaining sweep
finish before restoring settings or starting another experiment:

```sh
sudo python3 run.py --restore latest
```
