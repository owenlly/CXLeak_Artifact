# Figure 7 — Requests in flight

Estimates queued memory requests from bandwidth and latency. Panels compare
devices, same/different channels, and traffic to two separate ASIC-CXL-1 devices.

Use SNC2 off and both ASIC-CXL-1 devices. First complete all three device runs in
[Figure 3](../fig3_bandwidth-latency/README.md); panel (a) reuses those measurements.

## Run

From the artifact root; continue only if the check passes:

```sh
cd experiments/fig7_requests-in-flight
sudo modprobe msr
python3 run.py --check

sudo python3 run.py --scope channel  # Panel (b), 25 min
sudo python3 run.py --scope cpu      # Panel (c), 13 min
```

## Plot

Latest completed measurements (a few seconds; no sudo):

```sh
python3 plot.py --scope device
python3 plot.py --scope channel
python3 plot.py --scope cpu
```

Archived reference data (a few seconds):

```sh
python3 plot.py --scope all --results reference_data
```

Measurements and figures: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

The same-channel curve has more estimated requests in flight than the cross-channel curve,
and the cross-device estimate in panel (c) is far smaller. These are estimates derived
from bandwidth and latency with Little's law, not queue-counter readings. Compare the PDFs
and `*-points.csv` with `reference_plots/` and `reference_data/`. Figures show 1–29
bandwidth threads; the raw measurements keep 0–31. Live values vary between runs.

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), stop leftover benchmark processes and restore the saved settings:

```sh
sudo pkill -f '/tmp[^ ]*/benchmark/'
sudo python3 run.py --restore latest
```
