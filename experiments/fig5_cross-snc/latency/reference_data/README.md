# Archived Figure 5 measurements

Original DIMM and ASIC-CXL-2 measurements for redrawing Figure 5(a,b)
when the SNC2 configuration is unavailable.

## Plot

From the artifact root (a few seconds):

```sh
cd experiments/fig5_cross-snc/latency
python3 plot.py --device all --results reference_data
```

Figures go to `plots/<run>-<timestamp>/` in the experiment directory.
For live measurements, see the [experiment README](../README.md).
