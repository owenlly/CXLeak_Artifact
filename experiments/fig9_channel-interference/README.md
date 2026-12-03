# Figure 9 — dual-channel bandwidth scaling

This experiment measures whether two groups of memory readers can increase
their combined bandwidth without slowing each other down. It compares
separate DIMM SNC domains with separate channels on ASIC-CXL-1. Each panel
uses fresh measurements on Titan.

## Setup

Run the two panels separately because they require different BIOS/device
configurations. Keep other memory benchmarks idle.

Use the dependencies in the [artifact README](../../README.md).
From the artifact root:

```sh
cd experiments/fig9_channel-interference
sudo modprobe msr
```

**Figure 9(a), DIMM: enable SNC2 in BIOS and reboot first.** SNC2 separates the
DIMM channels into two domains on the same socket. On Titan, ASIC-CXL-1 must be
removed for SNC2 to take effect. Setting the BIOS option while ASIC-CXL-1 is
installed does not provide the required layout. The author must arrange this
hardware change and reboot before remote reviewers run panel (a).

**Figure 9(b), ASIC-CXL-1: use SNC2 off with ASIC-CXL-1 installed.** This panel
selects the two CXL channels directly using physical-address bit 6 (PA6).
It does not require SNC2.

## Check

For panel (a), verify that CPUs 0–15 and 16–31 belong to separate SNC domains
(nodes 0 and 1) on socket 0, with DIMM memory available (a few seconds):

```sh
python3 run.py --device dimm --check
```

For panel (b), verify the non-SNC CPU layout and local ASIC-CXL-1 on node 2
(a few seconds):

```sh
python3 run.py --device asic-cxl-1 --check
```

Run only the check matching the current hardware configuration. The measurement
command repeats the check and stops if the required topology is absent.

## Run

Measure DIMM and generate Figure 9(a), after the SNC2 check passes
(about 7–8 minutes; the validated run took 7 minutes 2 seconds):

```sh
sudo python3 run.py --device dimm
```

Measure ASIC-CXL-1 and generate Figure 9(b), with SNC2 off
(about 7–8 minutes; the validated run took 7 minutes 27 seconds):

```sh
sudo python3 run.py --device asic-cxl-1
```

Both commands use socket 0: they fix the first group at 16 threads on CPUs
0–15 and sweep the second group from 0 to 16 threads on CPUs 16–31. Each point runs for 20 seconds,
using sequential reads and a 256 MiB buffer per thread, for 17 points total.

| Panel | First group | Second group | Access stride |
|---|---|---|---|
| (a) DIMM | SNC node 0, CPUs 0–15 | SNC node 1, CPUs 16–31 | 64 bytes |
| (b) ASIC-CXL-1 | Node 2, PA6=0, CPUs 0–15 | Node 2, PA6=1, CPUs 16–31 | 128 bytes, offsets 0/64 bytes |

The runner sets the performance governor, disables SMT, prefetchers, and
automatic NUMA balancing, and restores the previous settings on completion,
error, or Ctrl-C. It checks every buffer's NUMA placement before and after each
point. SNC2 is a BIOS setting and is not changed by the runner.

Each command prints a new timestamped directory under `results/`, containing
the device's `summary.csv`, individual point logs, configuration and system-state
records, and `fig9a-dimm.pdf`/PNG or `fig9b-asic-cxl-1.pdf`/PNG. Repeating a command
creates a new directory. The plot shows sweep points 1–15, matching the original
figure; the CSV also includes 0 and 16.

## Expected results

For DIMM, compare whether the first group's bandwidth remains stable while
the second group increases total bandwidth. For ASIC-CXL-1, compare how the
two groups share the available bandwidth as the second group grows. Compare
the group and total bandwidth curves and `summary.csv` with the corresponding
`reference_data/` and `reference_plots/` panel.

## Plot saved measurements

Redraw the latest completed run for the requested device and BIOS configuration
into a new timestamped directory under `plots/` (a few seconds; no sudo):

```sh
python3 plot.py --device dimm
python3 plot.py --device asic-cxl-1
```

Run the command for the panel already measured. The selected input is printed
and recorded in `plot-inputs.json`. Plotting saved data does not require changing
the current BIOS configuration.

### Reference data

Reference measurements are grouped by device in `reference_data/dimm/`
and `reference_data/asic-cxl-1/`.
Their plots are in `reference_plots/`. Redraw them without hardware access or sudo (a few
seconds), using the commands below. New output goes to `plots/`.

```sh
# dimm
python3 plot.py --device dimm --results reference_data
# asic-cxl-1
python3 plot.py --device asic-cxl-1 --results reference_data
```

## Restore after a hard interruption

Only after `kill -9` or a host interruption, restore the most recently started
run's saved settings before starting another experiment (a few seconds):

```sh
sudo python3 run.py --restore latest
```

The restore command stops any surviving sweep belonging to that run before
restoring the saved settings.
