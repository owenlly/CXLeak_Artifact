# Figure 4(a,b) — Access types

Measures write latency under increasing read traffic on ASIC-CXL-1/2.
Bandwidth workers are local to each device; the write-latency probe is on the other socket.

Use the prepared AE environment with SNC2 off.

## Run

From the artifact root; continue only if the check passes:

```sh
cd experiments/fig4_access-types
sudo modprobe msr
python3 run.py --check

sudo python3 run.py --device asic-cxl-1  # 13–14 min
sudo python3 run.py --device asic-cxl-2  # 13–14 min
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

Read traffic raises write latency much more sharply on ASIC-CXL-1 than on ASIC-CXL-2; in
the paper, ASIC-CXL-1 exceeds 3 µs at about five bandwidth threads. Compare the curves
with `reference_plots/` and each device's `summary.csv` with `reference_data/`. Figures
show 1–29 bandwidth threads; the CSVs keep all 32 points (0–31). Live values vary between
runs.

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), stop leftover benchmark processes and restore the saved settings:

```sh
sudo pkill -f '/tmp[^ ]*/benchmark/'
sudo python3 run.py --restore latest
```
