# Figure 13 — LLM slowdown on Pool-CXL

Compares four LLMs with no contention, same-machine contention, and cross-machine contention.
Uses archived measurements because Pool-CXL is a third-party prototype without reviewer access.

## Plot

From the artifact root; requires Python 3, NumPy and Matplotlib (1–3 s):

```sh
cd experiments/fig13_llm-pool
python3 plot.py
```

Reads `reference_data/` and writes `fig13-llm-pool.pdf` plus plotted CSVs to
`plots/<run>-<timestamp>/`.

## Expected results

The no-contention bar is 1; larger bars mean lower decode throughput. In the archived
data, all four models slow by about 1.9–2.0× under same-machine contention and about 1.7×
under cross-machine contention. The 12 values in `fig13-points.csv` should match
`reference_data/`, and the PDF should match `reference_plots/`.
