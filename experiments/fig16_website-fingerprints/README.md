# Figure 16 — Website latency traces

Records ASIC-CXL-1 latency while Chrome loads Google, Baidu, YouTube and TikTok.
Live traces show measured latency and vary with page content and network timing.

Use the prepared AE environment with SNC2 off, ASIC-CXL-1, Chrome and Internet access.

## Run

From the artifact root; continue only if the check passes:

```sh
cd experiments/fig16_website-fingerprints
sudo modprobe msr
python3 run.py --scope all --check
sudo python3 run.py --scope all  # All four sites, 2–3 min
```

To collect one site (about 1 min), replace `all` with `google`, `baidu`,
`youtube` or `tiktok`; the same choices work for plotting.

## Plot

Latest completed measurements (1–5 s; no sudo):

```sh
python3 plot.py --scope all
```

Archived reference data (1–5 s):

```sh
python3 plot.py --scope all --results reference_data
```

Measurements and figures: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

Each website produces its own latency pattern while the page loads; compare the Google and
Baidu patterns with Figure 16 in `reference_plots/`. Live traces show raw latency and vary
with page content and network timing, while the archived plots apply the paper's display
offset. `trace-summary.csv` and `plot-points.csv` hold the values. Classification accuracy
is evaluated separately in [Table V](../table5_website-fingerprinting/).

## After a hard interruption

Settings are restored on completion or Ctrl-C. If the runner is killed instead (`kill -9`,
a dropped SSH session), this command stops the run's remaining processes, removes its temporary browser
profiles and restores the saved settings:

```sh
sudo python3 run.py --restore latest
```
