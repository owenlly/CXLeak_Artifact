# Figure 6 — Cross-machine Pool-CXL interference

Shows latency and bandwidth interference between two machines sharing Pool-CXL.
Uses archived measurements because this third-party prototype is not available for reviewer access.

## Plot

From the artifact root; requires Python 3, NumPy and Matplotlib (a few seconds):

```sh
cd experiments/fig6_cross-machine-cxl-pool
python3 plot.py
```

Reads `reference_data/` and writes `latency_vs_bw.pdf` and `bw_contention.pdf` to
`plots/<run>-<timestamp>/`.

## Expected results

Latency on one machine rises as the other machine adds traffic. In the bandwidth panel,
H0's fixed 24-thread load loses bandwidth as H1's load grows (from about 26 GB/s to 18.8
GB/s in the paper). The redrawn PDFs should match `reference_plots/`. The archived H1
thread counts are 1–21 and 23; there is no 22-thread point.
