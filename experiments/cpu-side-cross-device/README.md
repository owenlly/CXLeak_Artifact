# CPU-side cross-device interference

Tests whether CXL traffic affects reads from a separate DIMM. CXL load stays on
socket 0/node 2; DIMM node 0 is probed from CPU 0 (socket 0) or CPU 32 (socket 1).
It supports Section III-B, "CPU-Side Cross-Device Interference".

Use the prepared AE environment with SNC2 off, ASIC-CXL-1, and `perf`.

## Run

From the artifact root; continue only if the check passes:

```sh
cd experiments/cpu-side-cross-device
sudo modprobe msr
python3 run.py --check

sudo python3 run.py --bw-mode write  # 4–5 min
sudo python3 run.py --bw-mode read   # 4–5 min
```

## Plot

Latest completed measurements (a few seconds; no sudo):

```sh
python3 plot.py --bw-mode write
python3 plot.py --bw-mode read
```

Archived reference data (a few seconds):

```sh
python3 plot.py --bw-mode write --results reference_data
python3 plot.py --bw-mode read --results reference_data
```

Measurements and figures: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

At the same CXL worker count, DIMM latency rises more when probed from the socket that
carries the CXL load (CPU 0) than from the other socket (CPU 32), especially with CXL
writes. Compare the PDF and summary CSVs with the matching read/write run in
`reference_plots/` and `reference_data/`. The performance-counter values are host-wide
totals, not per process or socket. Live values vary between runs.

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), stop leftover benchmark processes and restore the saved settings:

```sh
sudo pkill -f '/tmp[^ ]*/benchmark/'
sudo python3 run.py --restore latest
```
