# Figure 5(a,b) — Cross-SNC latency

Measures whether traffic in one SNC domain increases read latency in another
on the same socket. It compares separate DIMM nodes with a shared ASIC-CXL-2 device.

Live runs require removing ASIC-CXL-1, enabling SNC2 in BIOS, and rebooting, with
ASIC-CXL-2 kept installed. This cannot be done remotely: contact the authors through
HotCRP to schedule it, or use the archived plot command below.

## Run

From the artifact root; continue only if the check passes:

```sh
cd experiments/fig5_cross-snc/latency
sudo modprobe msr
python3 run.py --check

sudo python3 run.py --device dimm        # 6–7 min
sudo python3 run.py --device asic-cxl-2  # 6–7 min
```

## Plot

Latest completed measurements (a few seconds; no sudo):

```sh
python3 plot.py --device dimm
python3 plot.py --device asic-cxl-2
```

Archived reference data (a few seconds):

```sh
python3 plot.py --device all --results reference_data
```

Measurements and figures: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

DIMM latency stays close to idle as traffic grows in the other SNC domain. ASIC-CXL-2
latency rises, because both domains share the same CXL device. Compare the curves with
`reference_plots/` and each device's `summary.csv` with `reference_data/`. Figures show
1–15 bandwidth threads; the CSVs also keep the idle 0-thread point. Live values vary
between runs.

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), stop leftover benchmark processes and restore the saved settings:

```sh
sudo pkill -f '/tmp[^ ]*/benchmark/'
sudo python3 run.py --restore latest
```
