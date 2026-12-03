# Back-end DRAM — Address mapping

Uses user-space timing measurements to identify row and column address bits on ASIC-CXL-1/2.
Each device is measured from its local CPU socket over physical-address bits PA6–PA36.
It supports Table III (Section III-C, "Back-end DRAM").

Use the prepared AE environment with SNC2 off.

## Run

From the artifact root; continue only if the check passes:

```sh
cd experiments/backend-dram/address-mapping
sudo modprobe msr
python3 run.py --check

sudo python3 run.py --device asic-cxl-1  # 1–3 min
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

Flipping a row bit causes a row conflict and higher latency than flipping a column bit.
Each tested bit is compared with a row control and a column control: PA18/PA8 on
ASIC-CXL-1 and PA22/PA10 on ASIC-CXL-2. Compare the `comparison` column of the summary CSV
with Table III and `reference_data/`, and the plots with `reference_plots/`. One run may
not resolve every bit, and this test does not separate bank bits from channel bits; see
[channel placement](../channel-mapping/README.md).

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), stop leftover benchmark processes and restore the saved settings:

```sh
sudo pkill -f '/tmp[^ ]*/benchmark/'
sudo python3 run.py --restore latest
```
