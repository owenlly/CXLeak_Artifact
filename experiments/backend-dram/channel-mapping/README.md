# Back-end DRAM — Channel placement

Compares traffic using the same or different values of PA6 on ASIC-CXL-1/2.
PA7 and PA17 are control bits; each device is measured from its local socket.
It supports the channel column of Table III (Section III-C, "Back-end DRAM").

Use the prepared AE environment with SNC2 off.

## Run

From the artifact root; continue only if the check passes:

```sh
cd experiments/backend-dram/channel-mapping
sudo modprobe msr
python3 run.py --check

sudo python3 run.py --device asic-cxl-1  # 7–8 min
sudo python3 run.py --device asic-cxl-2  # 8–9 min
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

The top panel compares probe latency under loads that use the same and the opposite PA6
value; the bottom panel compares bandwidth at 15 and 30 workers. Table III lists PA6 as
the channel bit on ASIC-CXL-1 and as a bank bit on ASIC-CXL-2, so compare how PA6 behaves
against the bank controls PA7 and PA17. `split_gain` and `latency_ratio_*` in the summary
quantify the difference; compare them and the curves with the same device in
`reference_data/` and `reference_plots/`. Bandwidth growth alone does not identify a
channel bit.

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), stop leftover benchmark processes and restore the saved settings:

```sh
sudo pkill -f '/tmp[^ ]*/benchmark/'
sudo python3 run.py --restore latest
```
