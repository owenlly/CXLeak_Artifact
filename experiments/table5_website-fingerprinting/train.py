"""Optionally train a new Table V model using the bundled NumPy splits."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import platform
import time

from model import DEVICES, ROOT, SCOPES, class_names, data_directory, numpy_directory, sha256, verify_files, write_json


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', choices=DEVICES, default='asic-cxl-1')
    parser.add_argument('--scope', choices=SCOPES, required=True)
    parser.add_argument('--epochs', type=int, help='CNN+BiGRU maximum epochs (default: 150)')
    parser.add_argument('--threads', type=int, default=16)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.threads < 1:
        parser.error('--threads must be positive')
    if args.epochs is not None and (args.scope != 'cnn-bigru' or args.epochs < 1):
        parser.error('--epochs must be positive and applies only to cnn-bigru')

    directory = numpy_directory(args.scope, args.device)
    splits = ('train', 'val') if args.scope == 'cnn-bigru' else ('train',)
    inputs = [str((data_directory(args.device) / 'classes.json').relative_to(ROOT))] + [
        str((directory / f'{name}_{split}.npy').relative_to(ROOT))
        for split in splits for name in ('X', 'y', 'indices')]
    hashes = verify_files(inputs)
    sites = class_names(args.device)
    out = (args.output or ROOT / 'training' / args.device / args.scope /
           datetime.now().strftime('%Y%m%d-%H%M%S-%f')).resolve()
    out.mkdir(parents=True, exist_ok=False)
    write_json(out / 'environment.json', {
        'kind': 'model-training', 'scope': args.scope, 'device': args.device,
        'started_utc': datetime.now(timezone.utc).isoformat(),
        'python': platform.python_version(), 'cpu_threads': args.threads,
        'input_sha256': hashes, 'class_names': sites})
    print(f'Training directory: {out}', flush=True)
    started = time.monotonic()
    if args.scope == 'cnn-bigru':
        from models.cnn_bigru.train import train
        checkpoint = train(directory, out, epochs=args.epochs or 150, threads=args.threads)
    else:
        from models.xgboost.train import train
        checkpoint = train(directory, out, threads=args.threads)
    write_json(out / 'completed.json', {
        'completed_utc': datetime.now(timezone.utc).isoformat(),
        'elapsed_seconds': time.monotonic() - started,
        'checkpoint': checkpoint.name, 'checkpoint_sha256': sha256(checkpoint)})
    print(f'Trained model: {checkpoint}', flush=True)


if __name__ == '__main__':
    main()
