# Figure 15 — Burst response and latency variation

Panel (a) measures how a 100 ms burst changes latency under background traffic
on DIMM and ASIC-CXL-1/2. Panel (b) replots archived variability measurements;
a complete live CV collection would take 90–100 min.

Use the prepared AE environment with SNC2 off and both CXL device types.

## Run

From the artifact root; continue only if the check passes:

```sh
cd experiments/fig15_burst-fluctuations
sudo modprobe msr
python3 run.py --scope burst --check
sudo python3 run.py --scope burst  # All three devices, 1–2 min
```

## Plot

Latest live (a), archived (b), or their combined figure (5–10 s; no sudo):

```sh
python3 plot.py --scope burst  # (a): latest live measurements
python3 plot.py --scope cv     # (b): archived traces
python3 plot.py --scope all    # Combined figure
```

Archived reference data (5–10 s):

```sh
python3 plot.py --scope all --results reference_data
```

Measurements and figures: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

In panel (a), latency rises during the 2.0–2.1 s burst and returns to baseline afterwards.
The rise is larger on CXL than on DIMM: about 3 ns on DIMM, 19 ns on ASIC-CXL-1 and 34 ns
on ASIC-CXL-2 in the archived data. `fig15a-metrics.csv` lists the baseline, burst and
recovery values. Panel (b) plots the coefficient of variation of latency (standard
deviation divided by mean); larger means more variable. Compare both panels with
`reference_plots/`; live values vary between runs.

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), this command stops the run's remaining processes and restores the
saved settings:

```sh
sudo python3 run.py --restore latest
```
