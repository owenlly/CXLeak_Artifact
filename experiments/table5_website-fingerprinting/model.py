"""Fixed data splits and metrics for the Table V classifier evaluation."""
import csv
import hashlib
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
CLASSES = 50
TRACES_PER_CLASS = 200
SEQUENCE_LENGTH = 8600
SPLITS = {'train': 6400, 'val': 1600, 'test': 2000}
DEVICES = ('asic-cxl-1', 'asic-cxl-2')
SCOPES = ('cnn-bigru', 'xgboost')


def data_directory(device='asic-cxl-1'):
    if device not in DEVICES:
        raise ValueError(f'Unsupported device: {device}')
    return ROOT / 'reference_data' / device


def checkpoint_path(scope, device='asic-cxl-1'):
    data_directory(device)
    folder, name = {'cnn-bigru': ('cnn_bigru', 'model.keras'),
                    'xgboost': ('xgboost', 'model.ubj')}[scope]
    return ROOT / 'models' / folder / device / name


def numpy_directory(scope, device='asic-cxl-1'):
    return data_directory(device) / 'numpy' / scope


def reference_predictions(scope, device='asic-cxl-1'):
    return data_directory(device) / 'predictions' / scope


def class_names(device='asic-cxl-1'):
    records = json.loads((data_directory(device) / 'classes.json').read_text())
    if len(records) != CLASSES or [row['class_id'] for row in records] != list(range(CLASSES)):
        raise ValueError('Website names must follow the original model class order')
    names = [row['site'] for row in records]
    if any(not isinstance(name, str) or not name for name in names) or len(set(names)) != CLASSES:
        raise ValueError('Expected 50 distinct website names')
    return names


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n')


def write_csv(path, rows):
    with Path(path).open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def split_indices(scope='cnn-bigru'):
    from sklearn.model_selection import train_test_split
    if scope == 'xgboost':
        train, test = train_test_split(np.arange(10000), test_size=0.2, random_state=42)
        return {'train': train, 'test': test}
    # Keep one-hot stratification and the original two consecutive splits.
    labels = np.eye(CLASSES, dtype=np.float32)[
        np.repeat(np.arange(CLASSES), TRACES_PER_CLASS)]
    remaining, test = train_test_split(
        np.arange(len(labels)), test_size=0.2, random_state=42, stratify=labels)
    train, val = train_test_split(
        remaining, test_size=0.2, random_state=42, stratify=labels[remaining])
    return {'train': train, 'val': val, 'test': test}


def normalize_trace(values):
    values = np.asarray(values)
    if values.ndim != 1 or len(values) == 0 or not np.isfinite(values).all():
        raise ValueError('Expected a nonempty finite latency trace')
    deviation = values.std()
    if deviation == 0:
        raise ValueError('Cannot normalize a constant latency trace')
    normalized = (values - values.mean()) / deviation
    result = np.zeros((SEQUENCE_LENGTH, 1), dtype=np.float32)
    count = min(len(values), SEQUENCE_LENGTH)
    result[:count, 0] = normalized[:count]
    return result


def load_split(directory, split, scope='cnn-bigru'):
    directory = Path(directory)
    arrays = [np.load(directory / f'{name}_{split}.npy', allow_pickle=False,
                      mmap_mode='r') for name in ('X', 'y', 'indices')]
    x, y, indices = arrays
    selected = split_indices(scope)[split]
    count = len(selected)
    shape = (count, SEQUENCE_LENGTH, 1) if scope == 'cnn-bigru' else (count, 16)
    dtype = np.float32 if scope == 'cnn-bigru' else np.float64
    if x.shape != shape or x.dtype != dtype:
        raise ValueError(f'Invalid X_{split} shape or dtype')
    label_shape = (count, CLASSES) if scope == 'cnn-bigru' else (count,)
    label_dtype = np.float32 if scope == 'cnn-bigru' else np.int64
    if y.shape != label_shape or y.dtype != label_dtype:
        raise ValueError(f'Invalid y_{split} shape or dtype')
    if indices.shape != (count,) or not np.issubdtype(indices.dtype, np.integer):
        raise ValueError(f'Invalid indices_{split}')
    if not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError(f'Non-finite {split} data')
    if not np.array_equal(indices, selected):
        raise ValueError(f'{split} indices differ from the original fixed split')
    expected_y = indices // TRACES_PER_CLASS
    if scope == 'cnn-bigru':
        expected_y = np.eye(CLASSES, dtype=np.float32)[expected_y]
    if not np.array_equal(y, expected_y):
        raise ValueError(f'{split} labels do not match source trace indices')
    return arrays


def verify_files(paths=None, *, device=None):
    manifest = json.loads((ROOT / 'manifest.json').read_text())
    selected = set(paths) if paths is not None else set(manifest['files'])
    if device is not None:
        data_directory(device)
        prefixes = (f'reference_data/{device}/', f'models/cnn_bigru/{device}/',
                    f'models/xgboost/{device}/', f'reference_plots/{device}/')
        selected = {name for name in selected if name.startswith(prefixes)}
        if not selected:
            raise ValueError(f'No archived inputs for {device}')
    for name in sorted(selected):
        record = manifest['files'][name]
        path = ROOT / name
        if not path.is_file() or path.stat().st_size != record['bytes']:
            raise ValueError(f'Missing or changed input: {name}')
        if sha256(path) != record['sha256']:
            raise ValueError(f'Input checksum mismatch: {name}')
    return {name: manifest['files'][name]['sha256'] for name in sorted(selected)}


def summarize(probabilities, labels, scope='cnn-bigru', device='asic-cxl-1'):
    from sklearn.metrics import confusion_matrix, f1_score
    p, labels = np.asarray(probabilities), np.asarray(labels)
    if p.shape != (len(labels), CLASSES) or labels.ndim != 1 or not len(labels):
        raise ValueError('Prediction and label shapes do not match')
    if not np.issubdtype(labels.dtype, np.integer) or np.any((labels < 0) | (labels >= CLASSES)):
        raise ValueError('Labels must be class indices from 0 to 49')
    if (not np.isfinite(p).all() or np.any((p < 0) | (p > 1))
            or not np.allclose(p.sum(axis=1), 1, atol=1e-5)):
        raise ValueError('Invalid class probabilities')
    predicted = p.argmax(axis=1)
    top3 = np.argsort(p, axis=1)[:, -3:]
    row = {'device': device.upper(), 'model': 'CNN+BiGRU' if scope == 'cnn-bigru' else 'XGBoost',
           'test_samples': len(labels),
           'top1_accuracy_pct': float(100 * np.mean(predicted == labels)),
           'top3_accuracy_pct': float(100 * np.any(top3 == labels[:, None], axis=1).mean()),
           'f1_weighted_pct': float(100 * f1_score(labels, predicted, average='weighted')),
           'f1_macro_pct': float(100 * f1_score(labels, predicted, average='macro'))}
    return row, confusion_matrix(labels, predicted, labels=np.arange(CLASSES))


def read_predictions(directory, scope='cnn-bigru', device='asic-cxl-1'):
    directory = Path(directory)
    environment = directory / 'environment.json'
    if environment.is_file():
        info = json.loads(environment.read_text())
        if device not in info.get('devices', []) or scope not in info.get('scopes', []):
            raise ValueError('Prediction run does not match the selected device and model')
    evaluation = directory / 'evaluation.json'
    if evaluation.is_file():
        info = json.loads(evaluation.read_text())
        if info.get('device', device) != device or info.get('scope', scope) != scope:
            raise ValueError('Reference predictions do not match the selected device and model')
    probabilities = np.load(directory / 'probabilities.npy', allow_pickle=False)
    labels = np.load(directory / 'labels.npy', allow_pickle=False)
    if len(labels) != SPLITS['test']:
        raise ValueError('Expected the complete 2,000-trace test set')
    expected_indices = split_indices(scope)['test']
    indices = np.load(directory / 'indices.npy', allow_pickle=False)
    if not np.array_equal(indices, expected_indices):
        raise ValueError('Prediction indices differ from the fixed test set')
    expected_y = expected_indices // TRACES_PER_CLASS
    if not np.array_equal(labels, expected_y):
        raise ValueError('Prediction labels differ from the fixed test set')
    return summarize(probabilities, labels, scope, device)
