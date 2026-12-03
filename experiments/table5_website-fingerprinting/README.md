# Table V — Website fingerprinting

Table V measures how accurately CNN+BiGRU and XGBoost identify 50 websites
from CXL latency traces recorded on ASIC-CXL-1 and ASIC-CXL-2. Reviewers
load the supplied trained models and evaluate fixed test sets; the raw traces,
NumPy data, and reference predictions are also provided.

## Setup

Use Python 3.11 or 3.12. Reviewers do not need CXL hardware, BIOS changes or
sudo for CPU evaluation. Titan does not provide a GPU for model training.
Recording 200 traces per website at 20 seconds each takes about 56 hours per
device, or 4.6 days for both devices in sequence, before browser startup and
pauses. Reviewers therefore use existing data and trained models. Git includes
both models per device and saved predictions; the original CSVs and NumPy
datasets are provided under `cxleak_ae` on Titan.
For offline redrawing from a Git checkout, use the reference predictions
under **Plot saved measurements**.
From the artifact root, install the dependencies once (about 2–5 minutes,
depending on download speed):

```sh
cd experiments/table5_website-fingerprinting
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
```

Keep the environment active for the commands below. Evaluation works offline
after setup. Select the recorded device with `--device asic-cxl-1` or
`--device asic-cxl-2`; omitting this option defaults to ASIC-CXL-1.

| Included files | Contents |
|---|---|
| `models/cnn_bigru/<device>/model.keras` | Original trained CNN+BiGRU model for each device |
| `models/cnn_bigru/network.py`, `models/cnn_bigru/train.py` | Shared original network definition and training code |
| `models/xgboost/<device>/model.ubj`, `training.json` | XGBoost model trained once for the artifact using the original settings, with its training record |
| `models/xgboost/features.py`, `models/xgboost/train.py` | Shared feature extraction and training code |
| `reference_data/<device>/raw/<website>/` | All 10,000 original CSV traces per device, losslessly gzip-compressed |
| `reference_data/<device>/classes.json` | Original website names in that device's model class order |
| `reference_data/<device>/numpy/cnn-bigru/` | CNN arrays: 6,400 training, 1,600 validation and 2,000 test samples |
| `reference_data/<device>/numpy/xgboost/` | 16-feature arrays: 8,000 training and 2,000 test samples |
| `reference_data/<device>/samples.csv` | Original run numbers, website labels, split membership, CSV paths and checksums |
| `reference_data/<device>/predictions/<scope>/` | Saved reference predictions for each model |
| `reference_plots/<device>/<scope>/` | Reference table and confusion matrix with website names |
| `prepare.py`, `train.py` | Entry points for rebuilding NumPy data and optionally training a new model |

The NumPy files were reconstructed from the original CSVs with the original
class order and split seed 42. CNN+BiGRU uses normalized latency traces padded
or truncated to 8,600 points: float32 `X` with shape `(samples, 8600, 1)` and
50-class one-hot `y`. XGBoost uses 16 unnormalized summary features: float64
`X` with shape `(samples, 16)` and integer labels. Each model has its own fixed
split; `indices` links each array row to that device's `samples.csv`.

## Check

Verify all archived file checksums for the selected device (including its
10,000 raw traces), then load the selected model and verify its fixed splits
(about 5–15 seconds per command):

```sh
python3 run.py --device asic-cxl-1 --scope cnn-bigru --check
python3 run.py --device asic-cxl-1 --scope xgboost --check
python3 run.py --device asic-cxl-2 --scope cnn-bigru --check
python3 run.py --device asic-cxl-2 --scope xgboost --check
```

## Run

Evaluate ASIC-CXL-1 (CNN+BiGRU about 3–5 minutes; XGBoost about 2–5 seconds):

```sh
python3 run.py --device asic-cxl-1 --scope cnn-bigru
python3 run.py --device asic-cxl-1 --scope xgboost
```

Evaluate ASIC-CXL-2 (CNN+BiGRU about 3–5 minutes; XGBoost about 2–5 seconds):

```sh
python3 run.py --device asic-cxl-2 --scope cnn-bigru
python3 run.py --device asic-cxl-2 --scope xgboost
```

Each command loads the saved model, evaluates its 2,000 test samples and
creates the result table and confusion matrix in a new directory under
`results/`. CNN+BiGRU evaluates batches of 32; XGBoost predicts all test samples
together. CNN+BiGRU uses 16 intra-op and 2 inter-op CPU threads; XGBoost uses
16 threads.
Neither binds specific cores, sockets, or NUMA nodes.
There is no timed per-point measurement or parameter sweep. No training runs
during evaluation. Times above are for Titan's CPU.

## Expected results

Compare the table and confusion matrix with the matching device/model under
`reference_plots/`. With the supplied checkpoint and fixed test set, metrics
should reproduce the following reference values (minor numerical differences
across library versions are possible). `probabilities.npy`, `labels.npy`, and
`indices.npy` retain the evaluation outputs for inspection.

| Device | Model | Top-1 | Top-3 | Weighted F1 |
|---|---|---:|---:|---:|
| ASIC-CXL-1 | CNN+BiGRU | 95.45% | 99.30% | 95.45% |
| ASIC-CXL-1 | XGBoost | 55.40% | 78.50% | 55.19% |
| ASIC-CXL-2 | CNN+BiGRU | 92.30% | 98.90% | 92.26% |
| ASIC-CXL-2 | XGBoost | 76.45% | 93.65% | 76.42% |

## Plot saved measurements

Redraw the most recently completed evaluation for each device and model
(about 1–3 seconds per command):

```sh
python3 plot.py --device asic-cxl-1 --scope cnn-bigru
python3 plot.py --device asic-cxl-1 --scope xgboost
python3 plot.py --device asic-cxl-2 --scope cnn-bigru
python3 plot.py --device asic-cxl-2 --scope xgboost
```

### Reference data

Redraw the included reference predictions (about 1–3 seconds per command):

```sh
python3 plot.py --device asic-cxl-1 --scope cnn-bigru --results reference_data
python3 plot.py --device asic-cxl-1 --scope xgboost --results reference_data
python3 plot.py --device asic-cxl-2 --scope cnn-bigru --results reference_data
python3 plot.py --device asic-cxl-2 --scope xgboost --results reference_data
```

Each plot command creates a new directory under `plots/`. CNN+BiGRU outputs
`table5-<device>.csv` and its PDF/PNG; XGBoost uses `table5-<device>-xgboost`.
Both also output `confusion-counts.csv` and the confusion-matrix PDF/PNG with
website names. Metrics are recalculated from the selected model's predictions.

## Restore after a hard interruption

No machine settings are changed. Rerun the evaluation command; incomplete
runs are excluded from automatic plot selection.

## Optional: rebuild NumPy data

Rebuild the splits from the bundled raw CSVs (about 30–60 seconds per command;
not needed for evaluation):

```sh
python3 prepare.py --device asic-cxl-1 --scope cnn-bigru
python3 prepare.py --device asic-cxl-1 --scope xgboost
python3 prepare.py --device asic-cxl-2 --scope cnn-bigru
python3 prepare.py --device asic-cxl-2 --scope xgboost
```

Each command writes a new `results/numpy-.../` directory and leaves the bundled
files unchanged.

## Optional: train a new model

The training code is included for inspection or retraining. Reviewer evaluation
above uses the supplied checkpoints and does not require this step.

```sh
python3 train.py --device asic-cxl-1 --scope cnn-bigru
python3 train.py --device asic-cxl-1 --scope xgboost
python3 train.py --device asic-cxl-2 --scope cnn-bigru
python3 train.py --device asic-cxl-2 --scope xgboost
```

CNN+BiGRU uses the bundled 6,400 training and 1,600 validation samples, batch
size 16 and at most 150 epochs. It preserves the original learning-rate schedule,
early stopping and checkpoint selection by validation accuracy. Full training
time on Titan has not been measured; CPU training can take a long time.

XGBoost uses the bundled 8,000 training samples and the original 16 features,
with 100 trees per class, learning rate 0.05 and maximum depth 7
(about 5–15 seconds on Titan). Training uses 16 CPU threads by default for both
models. Neither trainer reads the test arrays.

Each command creates `training/<device>/<scope>/<timestamp>/` containing a new
model, training settings and input checksums; CNN+BiGRU also writes `history.json`.
The supplied checkpoints and reference results remain unchanged. A newly
trained CNN may produce different metrics from the supplied checkpoint.

Training uses the included NumPy arrays. `prepare.py` writes separate copies
for comparison.
