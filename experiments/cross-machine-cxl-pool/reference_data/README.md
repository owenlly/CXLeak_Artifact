# Archived Pool-CXL measurements

These archived CSVs measure interference between two machines sharing Pool-CXL:
latency under competing traffic and bandwidth sharing between the machines.
Pool-CXL is a third-party prototype, so reviewers regenerate the figures from
the recorded data rather than accessing the device.

## Setup

Use Python 3, NumPy, and Matplotlib; no sudo, hardware/BIOS changes, or machine
configuration is needed. From the artifact root:

```sh
cd experiments/cross-machine-cxl-pool
```

## Plot saved measurements

Regenerate both panels from these CSVs (a few seconds):

```sh
python3 plot.py
```

The command writes `latency_vs_bw.pdf`, `bw_contention.pdf`, and `plot-inputs.json`
to a new directory under `plots/`. It reads all archived points and does not
launch timed workloads or change machine settings.

## Expected results

Latency increases with traffic from the other machine, and the fixed-load
machine loses bandwidth as the other machine adds workers. Compare with
`reference_plots/` in the experiment directory and the CSVs listed below.

## Included data

The CSVs and PDFs were copied byte-for-byte from the paper repository
`MICRO2026_CXLeak`. `../manifest.json` records the repository commit,
source file hashes, and archive checksums.

| Panel | Available data | Source within the paper figure directory |
|---|---|---|
| Latency versus bandwidth | `latency_vs_bw/results.csv` | `data/latency_vs_bw/results.csv` |
| Bandwidth interference | `bw_contention/parsed_result_logs.csv` | `data/bw_contention/parsed_result_logs.csv` |

Both CSVs are byte-identical to the paper figure inputs. This paper figure
directory has no raw logs.

The bandwidth CSV contains H1 thread counts 1–21 and 23. There is no recorded
22-thread point, and the plotting code does not add one.

`original_plot.py` preserves the paper's plotting source. The artifact's plot
corrects its H0 fixed-load legend from 64 to 24 threads, matching the CSV and
paper prose. The latency panel uses a host-neutral bandwidth-thread label:
the original plot axis names H1 as bandwidth host, while the paper caption names
H0. The data and thread indices are preserved. Unmodified paper PDFs are in
`../reference_plots/`.
