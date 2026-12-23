# Table V — Website fingerprinting

Evaluates supplied CNN+BiGRU and XGBoost models on 2,000 test traces per device.
Full data collection takes several days, and no training GPU is provided;
reviewers use the supplied raw data, NumPy arrays and trained models. The FPGA-CXL
traces are archived: that device cannot be provided for reviewer access, but its models
are evaluated the same way.

## Dataset

The AE server already has the data. A fresh GitHub clone includes the trained models
in `models/` but omits the input data. Download the files you need from
[Zenodo](https://doi.org/10.5281/zenodo.25553999) to `~/Downloads/`.

- `table5-numpy.zip` (214 MB) is required for `--check` and model evaluation.
- `table5-raw.zip` (2.16 GB) is optional and contains the original CSV traces.

From the artifact root, extract the downloaded archives into the experiment directory.
Both ZIPs already contain `reference_data/`.

```sh
unzip -q ~/Downloads/table5-numpy.zip -d experiments/table5_website-fingerprinting
# Optional, if you downloaded the raw traces
unzip -q ~/Downloads/table5-raw.zip -d experiments/table5_website-fingerprinting
```

The files go under `reference_data/<device>/numpy/` and `reference_data/<device>/raw/`
for `asic-cxl-1`, `asic-cxl-2` and `fpga-cxl`.

## Run

Use Python 3.11 or 3.12. From the artifact root, create the environment once
(2–5 min); activate it again when returning to this experiment:

```sh
cd experiments/table5_website-fingerprinting
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
```

Check the supplied data and models (5–15 s each), then evaluate on the CPU:

```sh
python3 run.py --device asic-cxl-1 --scope cnn-bigru --check
python3 run.py --device asic-cxl-1 --scope xgboost --check
python3 run.py --device asic-cxl-2 --scope cnn-bigru --check
python3 run.py --device asic-cxl-2 --scope xgboost --check
python3 run.py --device fpga-cxl --scope cnn-bigru --check
python3 run.py --device fpga-cxl --scope xgboost --check

python3 run.py --device asic-cxl-1 --scope cnn-bigru  # 3–5 min
python3 run.py --device asic-cxl-1 --scope xgboost    # 2–5 s
python3 run.py --device asic-cxl-2 --scope cnn-bigru  # 3–5 min
python3 run.py --device asic-cxl-2 --scope xgboost    # 2–5 s
python3 run.py --device fpga-cxl --scope cnn-bigru    # 3–5 min
python3 run.py --device fpga-cxl --scope xgboost      # 2–5 s
```

No training is needed. Total including setup: about 15–20 min.

## Plot

Latest completed evaluations (1–3 s each):

```sh
python3 plot.py --device asic-cxl-1 --scope cnn-bigru
python3 plot.py --device asic-cxl-1 --scope xgboost
python3 plot.py --device asic-cxl-2 --scope cnn-bigru
python3 plot.py --device asic-cxl-2 --scope xgboost
python3 plot.py --device fpga-cxl --scope cnn-bigru
python3 plot.py --device fpga-cxl --scope xgboost
```

Archived reference predictions (1–3 s each):

```sh
python3 plot.py --device asic-cxl-1 --scope cnn-bigru --results reference_data
python3 plot.py --device asic-cxl-1 --scope xgboost --results reference_data
python3 plot.py --device asic-cxl-2 --scope cnn-bigru --results reference_data
python3 plot.py --device asic-cxl-2 --scope xgboost --results reference_data
python3 plot.py --device fpga-cxl --scope cnn-bigru --results reference_data
python3 plot.py --device fpga-cxl --scope xgboost --results reference_data
```

Predictions, tables and confusion matrices: `results/<run>-<timestamp>/`. Redraws: `plots/<run>-<timestamp>/`.

## Expected results

With the supplied models and fixed test set, the metrics should reproduce the values
below, which match Table V. Small numerical differences across library versions are
possible.

| Device | Model | Top-1 | Top-3 | Weighted F1 |
|---|---|---:|---:|---:|
| ASIC-CXL-1 | CNN+BiGRU | 95.45% | 99.30% | 95.45% |
| ASIC-CXL-1 | XGBoost | 55.40% | 78.50% | 55.19% |
| ASIC-CXL-2 | CNN+BiGRU | 92.30% | 98.90% | 92.26% |
| ASIC-CXL-2 | XGBoost | 76.45% | 93.65% | 76.42% |
| FPGA-CXL | CNN+BiGRU | 97.95% | 99.45% | 97.95% |
| FPGA-CXL | XGBoost | 91.75% | 98.75% | 91.68% |

Compare the table and confusion matrix with the same device/model in `reference_plots/`.
