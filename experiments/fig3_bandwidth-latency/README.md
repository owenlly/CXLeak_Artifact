# Figure 3 — Bandwidth and latency

Measures read bandwidth and latency as traffic increases on DIMM and ASIC-CXL-1/2
(panels a–c). Bandwidth workers are local to the selected memory; the latency probe is on
the other socket. FPGA-CXL (panel d) uses archived data because that device cannot be
provided for reviewer access.

Use the prepared AE environment with SNC2 off.

## Run

From the artifact root; continue only if the check passes:

```sh
cd experiments/fig3_bandwidth-latency
sudo modprobe msr
python3 run.py --check

sudo python3 run.py --device dimm  # 12–13 min
sudo python3 run.py --device asic-cxl-1  # 12–13 min
sudo python3 run.py --device asic-cxl-2  # 12–13 min
```

## Plot

Latest completed measurements (a few seconds; no sudo):

```sh
python3 plot.py --device dimm
python3 plot.py --device asic-cxl-1
python3 plot.py --device asic-cxl-2
```

Archived reference data, including the FPGA-CXL panel (a few seconds):

```sh
python3 plot.py --device all --results reference_data
```

Measurements and figures: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

Bandwidth rises to saturation while latency keeps increasing with load. The CXL devices
show a much larger latency increase than DIMM. Compare the curves with `reference_plots/`
and each device's `summary.csv` with `reference_data/`. Figures show 1–29 bandwidth
threads; the CSVs keep all 32 points (0–31). Live values vary between runs.

The FPGA-CXL panel shows 1–19 threads, because its server has 20 cores per socket.

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), stop leftover benchmark processes and restore the saved settings:

```sh
sudo pkill -f '/tmp[^ ]*/benchmark/'
sudo python3 run.py --restore latest
```
