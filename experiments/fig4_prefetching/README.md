# Figure 4(c,d) — Prefetching

Compares write bandwidth and read latency with prefetchers off and on for ASIC-CXL-1/2.
Each device command runs both settings, with local bandwidth workers and a remote latency probe.

Use the prepared AE environment with SNC2 off.

## Run

From the artifact root; continue only if the check passes:

```sh
cd experiments/fig4_prefetching
sudo modprobe msr
python3 run.py --check

sudo python3 run.py --device asic-cxl-1  # 25 min
sudo python3 run.py --device asic-cxl-2  # 25 min
```

## Plot

Latest completed measurements (a few seconds; no sudo):

```sh
python3 plot.py --device asic-cxl-1
python3 plot.py --device asic-cxl-2
```

Archived reference data (a few seconds):

```sh
python3 plot.py --device all --results reference_data
```

Measurements and figures: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

Compare the prefetch-off and prefetch-on curves at the same bandwidth-thread count. In the
reference runs, prefetching lowers read latency on ASIC-CXL-1 and raises it on ASIC-CXL-2
over much of the loaded range. Compare the curves with `reference_plots/` and each
device's `summary.csv` with `reference_data/`. Figures show 1–29 bandwidth threads; the
CSVs keep all 32 points (0–31). Live values vary between runs.

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), stop leftover benchmark processes and restore the saved settings:

```sh
sudo pkill -f '/tmp[^ ]*/benchmark/'
sudo python3 run.py --restore latest
```
