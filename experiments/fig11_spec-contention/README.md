# Figure 11 — SPEC CPU2017 under memory contention

Compares SPEC runtimes with and without competing traffic on DIMM and ASIC-CXL-1/2.
Uses archived results; SPEC is not provided and a complete rerun takes many hours.

## Plot

From the artifact root; requires Python 3, NumPy and Matplotlib (1–3 s):

```sh
cd experiments/fig11_spec-contention
python3 plot.py
```

Reads `reference_data/` and writes `fig11-spec-contention.pdf` plus plotted CSVs to
`plots/<run>-<timestamp>/`.

## Expected results

Bars show runtime divided by the same benchmark's uncontended DIMM runtime, so 1 is the
baseline and larger is slower. Contention slows the benchmarks far more on CXL than on
DIMM: on average about 1.66× on DIMM, 4.43× on ASIC-CXL-2 and 7.78× on ASIC-CXL-1 in the
archived data. The redrawn PDF and `fig11-points.csv` should match `reference_plots/` and
`reference_data/`.
