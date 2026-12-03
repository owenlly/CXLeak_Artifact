# Figure 9 — Channel interference

Measures bandwidth sharing between two groups of readers. Panel (a) uses separate
DIMM SNC domains; panel (b) separates ASIC-CXL-1 traffic using address bit 6.

## Run

From the artifact root:

```sh
cd experiments/fig9_channel-interference
sudo modprobe msr
```

Choose the panel matching the current configuration; each takes 7–8 min.
**DIMM requires ASIC-CXL-1 removed, SNC2 enabled in BIOS, and a reboot.** Contact the
authors through HotCRP to schedule this, or use the archived plot command below:

```sh
python3 run.py --device dimm --check
sudo python3 run.py --device dimm
```

**ASIC-CXL-1 requires SNC2 off and the device installed:**

```sh
python3 run.py --device asic-cxl-1 --check
sudo python3 run.py --device asic-cxl-1
```

## Plot

Redraw the panel(s) already measured (a few seconds; no BIOS change needed):

```sh
python3 plot.py --device dimm
python3 plot.py --device asic-cxl-1
```

Archived reference data (a few seconds):

```sh
python3 plot.py --device dimm --results reference_data
python3 plot.py --device asic-cxl-1 --results reference_data
```

Measurements and figures: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

The paper's claim is that DIMM channels scale independently while ASIC-CXL-1 channels do
not. On DIMM, the first group's bandwidth stays stable as the second group adds to the
total. On ASIC-CXL-1, the two groups compete for a shared total as the second group grows.
Compare the group and total curves and `summary.csv` with the matching panel in
`reference_plots/` and `reference_data/`; live values vary between runs.

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), this command stops the run's remaining processes and restores the
saved settings:

```sh
sudo python3 run.py --restore latest
```
