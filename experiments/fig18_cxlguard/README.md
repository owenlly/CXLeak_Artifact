# Figure 18 — Bandwidth and latency under CXLGuard

This experiment tests how CXLGuard protects memory latency from competing
traffic. It compares bandwidth limits, bandwidth limits combined with CPU
limits, and moving memory to another CXL device. Each policy runs on Titan
and plots bandwidth and latency as the number of competing workers increases.

## Setup

Run on Titan with SNC2 off and both ASIC-CXL-1 devices available.

Use the dependencies in the [artifact README](../../README.md), plus Intel
`pqos` (the `intel-cmt-cat` package) and `migratepages` (the `numactl` package).
The kernel must provide resctrl with MBA/MBM support and cgroup v2 CPU quotas.
From the artifact root:

```sh
cd experiments/fig18_cxlguard
sudo modprobe msr
```

All benchmark and controller sources are included and built automatically.
Keep other memory experiments idle while this test is running.

## Check

Check the two ASIC-CXL-1 devices, CPU layout, tools and resource-control support
without changing settings (a few seconds):

```sh
python3 run.py --check
```

During measurement, the runner mounts resctrl in `mba_MBps` mode if it is not mounted. An existing
mount must already use that mode and have no active allocation or monitoring
groups. The runner creates a dedicated CPU-control group for its own workload.

## Run

Run MBA only (about 40–45 minutes):

```sh
sudo python3 run.py --scope mba-only
```

Run MBA followed by CPU-budget capping (about 40–45 minutes):

```sh
sudo python3 run.py --scope mba-cpu-cap
```

Run page migration (about 40–45 minutes):

```sh
sudo python3 run.py --scope page-migration
```

Or run all three sequentially (about 2–2.25 hours):

```sh
sudo python3 run.py --scope all
```

| Setting | Configuration |
|---|---|
| Monitored device | ASIC-CXL-1, NUMA node 2, socket 0 |
| Migration destination | Second ASIC-CXL-1, NUMA node 3, socket 0 |
| Bandwidth workers | CPUs 0–31, socket 0, initially read node 2 locally; 256 MiB per worker |
| Protected latency process | CPU 33, socket 1, remote reads from node 2; 2 MiB |
| CXLGuard latency probe | CPU 32, socket 1, probes node 2 remotely |
| Thread sweep | 1–32 (32 points); migration uses 0–32 (33 points) |
| Point duration | Bandwidth: 70 s; latency: 55 s, starting 10 s later |
| CPU budgets | 16, 12, 8, 4 cores worth of CPU time; 5 ms quota period |

The controller automatically profiles idle latency, identifies its own
bandwidth workload and applies the selected policy. MBA-only steps through
3000, 2000, 1500, 1200, and 1000 MB/s caps; the other two policies use
3000, 2000, and 1500 MB/s. These are adaptive controller actions within each
thread-count point, not separate sweeps. MBA + CPU cap subsequently limits CPU
time; page migration instead moves workload pages to the second device.
MBM samples and all
controller decisions are saved. The migration policy moves pages from node 2
to node 3; its plotted bandwidth includes traffic to both devices.

The runner selects the performance governor, disables SMT, prefetchers and
automatic NUMA balancing, and restores the previous machine settings on
completion, error or Ctrl-C. It stops its own processes, removes its CPU-control
group and restores the previous resctrl mount state. Workload memory is released.

Each command prints a new timestamped directory under `results/`, containing
raw per-point logs, raw MBM CSVs, controller events, command and machine-state
records, per-policy `summary.csv`, and `fig18-cxlguard.pdf`/PNG. A single-policy
command plots that policy; the combined command plots all three.

As in the paper figure, bandwidth uses the whole 70-second workload's reported
average. Latency uses the arithmetic mean of logged round averages from the
last 15 seconds of the trace. The full-run latency average and percentiles
are retained separately. The x axis displays points 1–32. Trigger positions
come from the live controller; the plot does not assume fixed start points.

## Expected results

Compare policies at the same bandwidth-worker count. The reference CPU-cap
policy limits latency more strongly than MBA alone, with a bandwidth tradeoff;
page migration shifts traffic to the other CXL device. Compare `fig18-points.csv`,
per-policy `summary.csv`, and the curves with `reference_data/` and
`reference_plots/`. Controller trigger positions are measured and may vary.

## Plot saved measurements

After all three measurements, redraw Figure 18 from the latest completed run
for each policy (a few seconds; no sudo):

```sh
python3 plot.py --scope all
```

Redraw one policy separately:

```sh
python3 plot.py --scope mba-only
python3 plot.py --scope mba-cpu-cap
python3 plot.py --scope page-migration
```

Each command prints the selected inputs and writes a new timestamped directory
under `plots/`. `plot-inputs.json` records the inputs; `fig18-points.csv` contains
the plotted measurements. Repeating commands does not overwrite earlier runs.

### Reference data

Reference measurements are grouped by policy in `reference_data/mba-only/`,
`reference_data/mba-cpu-cap/`, and `reference_data/page-migration/`.
Their plots are in `reference_plots/`. Redraw them without hardware access or sudo (a few
seconds), using the commands below. New output goes to `plots/`.

```sh
python3 plot.py --scope all --results reference_data
```

## Restore after a hard interruption

Only after `kill -9` or a host interruption, stop surviving processes from the
latest run and restore its saved machine and resource-control settings before
starting another experiment (allow about 0.5–1 minute):

```sh
sudo python3 run.py --restore latest
```
