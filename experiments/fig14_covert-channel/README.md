# Figure 14 — Covert channel on ASIC-CXL-1

Replots the receiver latency trace and the bandwidth/error-rate results for different sender buffers.
Both panels use the original archived measurements.

## Plot

From the artifact root; requires Python 3, NumPy and Matplotlib (1–3 s):

```sh
cd experiments/fig14_covert-channel
python3 plot.py
```

Reads `reference_data/` and writes `fig14-covert-channel.pdf` plus plotted CSVs to
`plots/<run>-<timestamp>/`.

## Expected results

Panel (a) shows the receiver's latency alternating between low and high intervals that
follow the sender's bits. Panel (b) shows the bandwidth/error-rate trade-off for 2, 4, 8
and 16 KB sender buffers. `fig14a-points.csv` and `fig14b-points.csv` should match the
CSVs in `reference_data/`, and both panels should match `reference_plots/`.
