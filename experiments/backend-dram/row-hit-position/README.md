# Back-end DRAM — Row-hit position

Compares 20 conflicting reads with a sequence containing one row hit at different positions.
Both CXL devices are measured locally to test whether that row hit reduces access time.
It supports the scheduling-policy discussion in Section III-C, "Back-end DRAM".

Use the prepared AE environment with SNC2 off.

## Run

From the artifact root; continue only if the check passes:

```sh
cd experiments/backend-dram/row-hit-position
sudo modprobe msr
python3 run.py --check

sudo python3 run.py --device asic-cxl-1  # 1 min
sudo python3 run.py --device asic-cxl-2  # 1–3 min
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

The plots show the average time per access in TSC cycles. A lower time for the mixed
sequence than for the all-conflict sequence indicates a benefit from the row hit at that
position, consistent with the row-hit preference discussed in the paper. Compare each
device's curves and summary with `reference_plots/` and `reference_data/`. The test
characterizes this behavior; it does not identify the device's scheduling algorithm.

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), this command stops the run's remaining processes and restores the
saved settings:

```sh
sudo python3 run.py --restore latest
```
