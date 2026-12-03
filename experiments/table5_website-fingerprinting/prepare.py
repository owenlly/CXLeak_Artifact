"""Rebuild the bundled NumPy splits from the original compressed CSV files."""
import argparse
import csv
import gzip
import hashlib
import io
from pathlib import Path

import numpy as np

from model import CLASSES, DEVICES, ROOT, SCOPES, SEQUENCE_LENGTH, SPLITS, class_names, data_directory, normalize_trace, split_indices


def rebuild(output, scope='cnn-bigru', device='asic-cxl-1'):
    import pandas as pd
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    indices = split_indices(scope)
    sites = class_names(device)
    reference = data_directory(device)
    x, positions = {}, {}
    for split, selected in indices.items():
        x[split] = np.lib.format.open_memmap(
            output / f'X_{split}.npy', mode='w+',
            dtype=np.float32 if scope == 'cnn-bigru' else np.float64,
            shape=(len(selected), SEQUENCE_LENGTH, 1) if scope == 'cnn-bigru' else (len(selected), 16))
        y = selected // 200
        if scope == 'cnn-bigru':
            y = np.eye(CLASSES, dtype=np.float32)[y]
        np.save(output / f'y_{split}.npy', y, allow_pickle=False)
        np.save(output / f'indices_{split}.npy', selected, allow_pickle=False)
        positions.update({int(index): (split, j) for j, index in enumerate(selected)})
    with (reference / 'samples.csv').open(newline='') as stream:
        records = list(csv.DictReader(stream))
    if len(records) != sum(SPLITS.values()):
        raise ValueError('Expected 10,000 original traces')
    seen = set()
    for record in records:
        index = int(record['source_index'])
        if index in seen or index not in positions:
            raise ValueError('Duplicate or unexpected source trace index')
        seen.add(index)
        path = (reference / record['path']).resolve()
        if not path.is_relative_to((reference / 'raw').resolve()):
            raise ValueError('Raw CSV must be inside the selected device\'s raw directory')
        with gzip.open(path, 'rb') as stream:
            raw = stream.read()
        if hashlib.sha256(raw).hexdigest() != record['csv_sha256']:
            raise ValueError(f'Raw CSV checksum mismatch: {path}')
        latency = pd.read_csv(io.BytesIO(raw), usecols=['latency_ns'])['latency_ns'].to_numpy()
        split, position = positions[index]
        split_key = 'split' if scope == 'cnn-bigru' else 'xgboost_split'
        if (int(record['class_id']) != index // 200 or int(record['run_id']) != index % 200
                or record[split_key] != split or record['site'] != sites[index // 200]):
            raise ValueError('Trace index, class, and split do not agree')
        if scope == 'cnn-bigru':
            x[split][position] = normalize_trace(latency)
        else:
            from models.xgboost.features import extract_features
            x[split][position] = extract_features(latency)
        if len(seen) % 2000 == 0:
            print(f'Prepared {len(seen)}/10000 traces', flush=True)
    for array in x.values():
        array.flush()
    print(f'NumPy files: {output}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', choices=DEVICES, default='asic-cxl-1')
    parser.add_argument('--scope', choices=SCOPES, default='cnn-bigru')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    from datetime import datetime
    output = args.output or ROOT / 'results' / ('numpy-' + args.device + '-' + args.scope + '-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    rebuild(output, args.scope, args.device)


if __name__ == '__main__':
    main()
