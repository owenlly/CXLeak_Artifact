# Figure 5 — Cache capacity

Uses pointer chasing on CPU 32 to measure usable LLC capacity for local DIMM
and ASIC-CXL-2. Compare the latency rise as the working set grows, with SNC2 off and on.
It supports the cache statement in Section III-B, "Cross-SNC Domain Interference": data
from CXL memory can still occupy the entire LLC under SNC.

## Run

From the artifact root, measure the non-SNC baseline (about 2 min):

```sh
cd experiments/fig5_cross-snc/cache
python3 run.py --check --require-non-snc
python3 run.py --device all --require-non-snc
```

The SNC2 half needs ASIC-CXL-1 removed, SNC2 enabled in BIOS, and a reboot. Contact the
authors through HotCRP to schedule this, or skip to the archived plot commands below.
Once SNC2 is on, return to this directory and run the comparison (about 2 min):

```sh
python3 run.py --check --require-snc2
python3 run.py --device all --require-snc2
```

Each command measures both devices. No sudo is needed; machine settings are unchanged.

## Plot

Latest completed measurements for each configuration (a few seconds):

```sh
python3 plot.py --device all --require-non-snc
python3 plot.py --device all --require-snc2
```

Archived reference data (a few seconds; works in either BIOS configuration):

```sh
python3 plot.py --device all --require-non-snc --results reference_data
python3 plot.py --device all --require-snc2 --results reference_data
```

Measurements and `cache_capacity.pdf`: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

With SNC2 off, both curves show the latency knee at the full socket LLC size, about 160
MiB. With SNC2 on, DIMM's knee moves to about half of that (80 MiB), while ASIC-CXL-2
keeps the full 160 MiB. Compare `cache_capacity.pdf` and `summary.csv` with the matching
SNC configuration in `reference_plots/` and `reference_data/`; live values vary between
runs.
