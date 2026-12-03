# Remote-socket NUMA effects

Compares Figure 3 with bandwidth workers moved to the other socket.
The latency probe and target memory stay fixed; only the bandwidth-worker placement changes.
It supports Section III-B, "Remote-Socket NUMA Effects".

Use the prepared AE environment with SNC2 off. First complete all three device runs in
[Figure 3](../fig3_bandwidth-latency/README.md); their latest results are reused.

## Run

From the artifact root; continue only if the check passes:

```sh
cd experiments/remote-socket-numa-effects
sudo modprobe msr
python3 run.py --check

sudo python3 run.py --device dimm  # 12–13 min
sudo python3 run.py --device asic-cxl-1  # 13–14 min
sudo python3 run.py --device asic-cxl-2  # 13–14 min
```

## Plot

Latest completed measurements (a few seconds; no sudo):

```sh
python3 plot.py --device dimm
python3 plot.py --device asic-cxl-1
python3 plot.py --device asic-cxl-2
```

Archived reference data (a few seconds):

```sh
python3 plot.py --device dimm --results reference_data
python3 plot.py --device asic-cxl-1 --results reference_data
python3 plot.py --device asic-cxl-2 --results reference_data
```

Measurements and figures: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

With bandwidth workers on the other socket, both CXL devices peak at a much lower
bandwidth than in Figure 3 (14.5–14.6 GB/s versus 24–25 GB/s in the paper), and latency
keeps rising with load. DIMM's peak changes little (68.4 versus 69.2 GB/s). Compare each
device's PDF and summary CSVs with `reference_plots/` and `reference_data/`; live values
vary between runs.

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), stop leftover benchmark processes and restore the saved settings:

```sh
sudo pkill -f '/tmp[^ ]*/benchmark/'
sudo python3 run.py --restore latest
```
