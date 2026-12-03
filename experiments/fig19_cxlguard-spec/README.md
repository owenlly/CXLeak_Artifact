# Figure 19 — CXLGuard with SPEC

Compares SPEC runtimes without an aggressor and with CPU capping or page migration.
Uses archived results; SPEC is not provided and a complete rerun takes many hours.

## Plot

From the artifact root; requires Python 3, NumPy and Matplotlib (1–3 s):

```sh
cd experiments/fig19_cxlguard-spec
python3 plot.py
```

Reads `reference_data/` and writes `fig19-cxlguard-spec.pdf` plus plotted CSVs to
`plots/<run>-<timestamp>/`.

## Expected results

Runtime is divided by the same benchmark's no-aggressor runtime, so a value near 1 means
the mitigation recovers baseline performance. In the archived data, both policies bring
runtime back toward the baseline: about 1.4× on average with MBA plus CPU capping and 1.2×
with page migration. `fig19-points.csv` and the PDF should match `reference_data/` and
`reference_plots/`.
