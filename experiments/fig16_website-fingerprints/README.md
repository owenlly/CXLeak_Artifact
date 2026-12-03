# Figure 16 — Website latency traces

This demo records CXL memory latency while Chrome loads a website on
ASIC-CXL-1. It includes the Google and Baidu examples from Figure 16 and
additional YouTube and TikTok traces.

## Setup

Use Titan with SNC2 off and ASIC-CXL-1 available. GCC, make, libnuma development
headers, numactl, msr-tools, Google Chrome, Python 3 and Matplotlib are required.
NumPy is also required. The live demo needs Internet access. From the artifact root:

```sh
cd experiments/fig16_website-fingerprints
```

Run one experiment at a time. The runner selects performance mode and disables
SMT, prefetchers and automatic NUMA balancing during collection. It restores
the original settings on completion, error, or Ctrl-C.

## Check

Check the hardware and dependencies without launching websites or changing
settings (about 1–3 seconds):

```sh
python3 run.py --scope all --check
```

## Run

Collect all four websites and generate their plots (about 2–3 minutes):

```sh
sudo python3 run.py --scope all
```

The demo follows the original collection script: warm up eight amplifier
threads for 10 seconds, start the 20-second reader, wait 2 seconds, then launch
Chrome with `timeout 18s numactl ... google-chrome --headless ... URL`.
The amplifier uses cores 0–7, Chrome uses core 8 and the reader uses core 9;
all are on socket 0 and target ASIC-CXL-1 memory at node 2 on the same socket. The amplifier and reader use channel 0
with a 128-byte stride and 512 MiB allocated per thread. Amplifiers perform
sequential reads; the reader times 4,096 loads in randomized address order per
sample. Each website gets a separate Chrome process and a
temporary profile, which is removed after collection. `all` records one
trace per site, sequentially; a single-site scope records just that site.
There is no thread-count sweep.

To collect one website separately (about 1 minute each):

```sh
sudo python3 run.py --scope google
sudo python3 run.py --scope baidu
sudo python3 run.py --scope youtube
sudo python3 run.py --scope tiktok
```

Each command prints a new directory under `results/`, containing the raw
`trace.csv` for each website, benchmark and Chrome logs, launch commands,
summary statistics and freshly generated PDFs/PNGs. Live plots show the
measured latency directly, without the paper's display offset.

## Expected results

Inspect changes in the latency trace while each page loads, and compare the
Google/Baidu time patterns with Figure 16 in `reference_plots/`. This demo
records traces; classification accuracy is evaluated separately in
[Table V](../table5_website-fingerprinting/). Live traces use raw latency and
can vary with page content and network timing; archived plots apply the paper's
display offset. Use `trace-summary.csv` and `plot-points.csv` to inspect values.

## Plot saved measurements

Redraw all four websites from their latest completed measurements
(about 1–5 seconds; no sudo):

```sh
python3 plot.py --scope all
```

Or redraw an individual website (about 1–3 seconds):

```sh
python3 plot.py --scope google
python3 plot.py --scope baidu
python3 plot.py --scope youtube
python3 plot.py --scope tiktok
```

### Reference data

Reference traces are grouped by website under `reference_data/`: `google.com/`,
`baidu.com/`, `youtube.com/`, and `tiktok.com/`, each containing `trace.csv`.

Redraw the original archived traces without CXL hardware or Internet access
(about 1–5 seconds):

```sh
python3 plot.py --scope all --results reference_data
```

Archived plots follow the original Figure 16 script's 340 ns display offset;
the original CSV values are preserved. Each plot command creates a new
timestamped directory under `plots/`, containing:

| Output | Contents |
|---|---|
| `fig16-website-fingerprints.pdf` / `.png` | Google and Baidu, using the paper's 16-second window |
| `website-demo.pdf` / `.png` | Combined traces for the selected websites |
| `google.com`, `baidu.com`, `youtube.com`, `tiktok.com` PDFs/PNGs | Individual website traces |
| `plot-points.csv`, `trace-summary.csv` | Plotted values and per-site statistics |
| `plot-inputs.json` | Data sources, display offset and input checksums |

Only outputs applicable to the selected websites are generated. The original
traces and scripts are in `reference_data/`. `reference_plots/` contains the
combined Figure 16 PDF plus the YouTube and TikTok reference PDFs.

## Restore after a hard interruption

Normal completion and Ctrl-C restore settings automatically. After a killed
runner, stop its remaining processes, remove its temporary browser profiles
and restore the saved settings (usually under 1 minute):

```sh
sudo python3 run.py --restore latest
```
