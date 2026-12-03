# Back-end DRAM — Ramulator address mapping

This experiment compares two ways of mapping memory addresses to DRAM
channels: linear and XOR. It measures simulated latency and bandwidth for
mixed sequential/random traffic and page migration. The supplied traces run
in Ramulator, so no CXL hardware is needed.

## Setup

The simulation does not require SNC2 or sudo to build and run.

Dependencies: Git, CMake 3.14 or newer, a C++20 compiler, make, Python 3,
NumPy, and Matplotlib. On Ubuntu these are provided by `git`, `cmake`,
`build-essential`, `python3-numpy`, and `python3-matplotlib`.
The initial submodule and build-dependency downloads require internet access.

From the artifact root, initialize the pinned simulator and enter the experiment:

```sh
git submodule update --init --recursive
cd experiments/backend-dram/ramulator
```

Build from source once (about 2–4 minutes with the default four compiler jobs,
plus download time):

```sh
python3 run.py --build
```

The simulator is a submodule of [CXLeak Ramulator fork](https://github.com/owenlly/ramulator2/tree/cxleak-ae),
pinned to the commit in `simulator-lock.json`. Source dependencies are also
pinned. Build products stay in `build/`. Run commands reuse the verified build,
or build automatically if it is absent.

## Check

Verify dependencies, simulator revision, configuration checksums, and trace
checksums without changing machine settings (a few seconds):

```sh
python3 run.py --check
```

## Run

Each command runs both mappings and generates new statistics and a comparison
plot. The page-migration workload uses 4 KiB pages with batch size 8.

Run the mixed stream/random comparison (about 0.5 minute):

```sh
python3 run.py --scope mixed
```

Run the 4 KiB page-migration comparison (about 0.5–1 minute):

```sh
python3 run.py --scope page-migration
```

Or run both comparisons together (about 1 minute, excluding the first build):

```sh
python3 run.py --scope all
```

| Scope | Trace requests | Read/write mix | Original model configuration |
|---|---:|---|---|
| `mixed` | 1,000,000 | 80% / 20% | 1 bank group, 16 banks; XOR channel row bit 22 |
| `page-migration` | 1,280,000 | 50% / 50% | 2 bank groups, 8 banks each; XOR channel row bit 21 |

Both use two channels, one rank, DDR5-3200 timings, FRFCFS scheduling, and an
open-row policy. The two workloads retain their respective original model
configurations. Compare linear against XOR within each workload. Each scope
runs one simulation per mapping (two per scope, four for `all`), until its
trace is drained; there is no fixed wall-clock duration per point. Simulation
uses ordinary CPU processes and does not pin host threads or memory nodes.

Each command prints a new timestamped directory under `results/`. It contains
raw `linear.stats` and `xor.stats` files, the effective YAML configurations,
command and build records, `measurements.csv`, `summary.csv`/JSON, and
`ramulator-mapping.pdf`/PNG. Outputs are calculated from that command's simulation
results. Repeating a command creates a new directory.

## Expected results

The figure normalizes latency and bandwidth to the linear result. The paper's
reference improvements are approximately 8% lower read latency and 32% higher
bandwidth for the mixed trace, and 4% lower latency and 15% higher bandwidth
for page migration. `summary.csv` reports the measured percentage changes.
Compare these values and `ramulator-mapping.pdf` with `reference_data/` and
`reference_plots/`.

## Plot saved measurements

Redraw a completed comparison (a few seconds; no sudo):

```sh
python3 plot.py --scope mixed
python3 plot.py --scope page-migration
```

To place both comparisons in one figure:

```sh
python3 plot.py --scope all
```

The plot command selects the most recently completed run for each requested
scope, prints its input, and writes a new timestamped directory under `plots/`.
The exact inputs are recorded in `plot-inputs.json`.

### Reference data

Reference simulations are grouped by workload in `reference_data/mixed/`
and `reference_data/page-migration/`; each contains the linear and XOR results.
Their plots are in `reference_plots/`. Redraw them without hardware access or sudo (a few
seconds), using the commands below. New output goes to `plots/`.

```sh
python3 plot.py --scope all --results reference_data
```

## Restore after a hard interruption

No machine-state restoration is needed: these commands do not change CPU,
prefetcher, SMT, NUMA, or BIOS settings. Ctrl-C stops the active simulator. After
a hard interruption, let any surviving simulator process finish before rerunning
the same command. Partial runs have no completion record and are never selected
automatically for plotting.
