"""Evaluate the bundled ASIC-CXL classifiers on their fixed test sets."""
import argparse
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reviewer_common import run_name
from model import DEVICES, ROOT, SCOPES, checkpoint_path, class_names, data_directory, load_split, numpy_directory, split_indices, input_hashes, write_json


def load_model(scope, device='asic-cxl-1'):
    if scope == 'cnn-bigru':
        os.environ['CUDA_VISIBLE_DEVICES'] = '-1'
        os.environ['TF_CPP_MIN_LOG_LEVEL'] = '3'
        os.environ['TF_NUM_INTRAOP_THREADS'] = '16'
        os.environ['TF_NUM_INTEROP_THREADS'] = '2'
        import tensorflow as tf
        model = tf.keras.models.load_model(checkpoint_path(scope, device), compile=False, safe_mode=True)
        if model.input_shape != (None, 8600, 1) or model.output_shape != (None, 50):
            raise ValueError('Unexpected CNN checkpoint input or output shape')
        versions = {'tensorflow': tf.__version__, 'keras': importlib.metadata.version('keras')}
    else:
        import xgboost as xgb
        model = xgb.Booster(params={'nthread': 16})
        model.load_model(checkpoint_path(scope, device))
        if model.num_features() != 16 or model.num_boosted_rounds() != 100:
            raise ValueError('Unexpected XGBoost checkpoint structure')
        versions = {'xgboost': xgb.__version__}
    return model, versions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', choices=DEVICES, default='asic-cxl-1')
    parser.add_argument('--scope', choices=SCOPES, default='cnn-bigru')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    # Load local plotting code before inference so an edit during a long run
    # cannot mix a newer plot module with the already-loaded model module.
    from plot import draw_results
    import numpy as np
    import matplotlib
    import sklearn
    directory = numpy_directory(args.scope, args.device)
    if args.check:
        class_names(args.device)
        for split in split_indices(args.scope):
            load_split(directory, split, args.scope)
        load_model(args.scope, args.device)
        print(f'Check passed: {args.device} {args.scope} model and fixed NumPy splits.')
        return
    started = time.monotonic()
    names = [str(checkpoint_path(args.scope, args.device).relative_to(ROOT)),
             str((data_directory(args.device) / 'classes.json').relative_to(ROOT))] + [
        str((directory / f'{name}_test.npy').relative_to(ROOT)) for name in ('X', 'y', 'indices')]
    hashes = input_hashes(names)
    x, y, indices = load_split(directory, 'test', args.scope)
    model, model_versions = load_model(args.scope, args.device)
    out = (args.output or ROOT / 'results' / run_name(args)).resolve()
    out.mkdir(parents=True, exist_ok=False)
    print(f'Results directory: {out}', flush=True)
    write_json(out / 'environment.json', {
        'hostname': platform.node(), 'started_utc': datetime.now(timezone.utc).isoformat(),
        'devices': [args.device], 'scopes': [args.scope],
        'kind': 'pretrained-model-evaluation', 'training': False,
        'checkpoint_origin': 'original' if args.scope == 'cnn-bigru' else 'rebuilt-by-artifact-author',
        'test_samples': len(x), 'input_sha256': hashes,
        'versions': {'python': platform.python_version(), **model_versions, 'numpy': np.__version__,
                     'scikit-learn': sklearn.__version__, 'matplotlib': matplotlib.__version__},
        'cpu_threads': 16, 'batch_size': 32 if args.scope == 'cnn-bigru' else len(x)})
    if args.scope == 'cnn-bigru':
        batches = []
        for offset in range(0, len(x), 32):
            batches.append(model(x[offset:offset + 32], training=False).numpy())
            if offset % 320 == 0 or offset + 32 >= len(x):
                print(f'Evaluated {min(offset + 32, len(x))}/{len(x)} traces', flush=True)
        probabilities, labels = np.concatenate(batches), y.argmax(axis=1)
    else:
        import xgboost as xgb
        probabilities, labels = model.predict(xgb.DMatrix(x)), y
        print(f'Evaluated {len(x)}/{len(x)} traces', flush=True)
    np.save(out / 'probabilities.npy', probabilities, allow_pickle=False)
    np.save(out / 'labels.npy', labels, allow_pickle=False)
    np.save(out / 'indices.npy', indices, allow_pickle=False)
    row = draw_results(out, out, args.scope, args.device)
    write_json(out / 'summary.json', dict(row, elapsed_seconds=time.monotonic() - started))
    write_json(out / 'completed.json', {'completed_utc': datetime.now(timezone.utc).isoformat()})
    print(f"Top-1 {row['top1_accuracy_pct']:.2f}%, Top-3 {row['top3_accuracy_pct']:.2f}%, "
          f"F1 {row['f1_weighted_pct']:.2f}%", flush=True)
    print(f'Elapsed: {time.monotonic() - started:.1f} seconds', flush=True)


if __name__ == '__main__':
    main()
