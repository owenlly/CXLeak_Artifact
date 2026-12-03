# Back-end DRAM — Ramulator address mapping

Compares linear and XOR address mapping using mixed sequential/random traffic
and page-migration traces. Both workloads measure simulated bandwidth and latency.
It supports the XOR-mapping comparison in Section III-C, "Back-end DRAM".

Requires Git, CMake 3.14+, a C++20 compiler, make, Python 3, NumPy and Matplotlib.
The first build needs Internet access; no CXL hardware or sudo is needed.

## Run

From the artifact root; the first build takes 2–4 min plus download time:

```sh
git submodule update --init --recursive
cd experiments/backend-dram/ramulator
python3 run.py --build
python3 run.py --check

python3 run.py --scope mixed           # About 30 s
python3 run.py --scope page-migration  # 30–60 s
```

## Plot

Latest completed simulations (a few seconds):

```sh
python3 plot.py --scope mixed
python3 plot.py --scope page-migration
```

Archived reference data (a few seconds):

```sh
python3 plot.py --scope all --results reference_data
```

Simulation results and figures: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

Latency and bandwidth are normalized to the linear mapping. The paper reports that XOR
mapping gives about 8% lower latency and 32% higher bandwidth on the mixed trace, and 4%
lower latency and 15% higher bandwidth on the page-migration trace. `summary.csv` lists
the measured changes; compare them and `ramulator-mapping.pdf` with `reference_data/` and
`reference_plots/`.
