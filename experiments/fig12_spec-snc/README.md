# Figure 12 — SPEC CPU2017 with SNC2 off/on

Compares SPEC runtimes on DIMM and ASIC-CXL-2 with SNC2 off/on and with/without contention.
Uses archived results; SPEC is not provided and a complete rerun takes many hours.

## Plot

From the artifact root; requires Python 3, NumPy and Matplotlib (1–3 s):

```sh
cd experiments/fig12_spec-snc
python3 plot.py
```

Reads `reference_data/` and writes `fig12-spec-snc.pdf` plus plotted CSVs to
`plots/<run>-<timestamp>/`.

## Expected results

Each panel normalizes runtime to uncontended DIMM in the same SNC2 state. With SNC2 on,
contention slows DIMM by only about 1.09× on average (1.58× with SNC2 off), while ASIC-CXL-2
under contention remains about 3.94–4.10× slower than that baseline. The redrawn PDFs and
`fig12-points.csv` should match `reference_plots/` and `reference_data/`.
