"""Checks and output records for archived paper figures."""
import csv
import hashlib
import json
import math
from pathlib import Path

from reviewer_common import plot_output


def read_csv(path):
    with Path(path).open(newline='') as stream:
        return list(csv.DictReader(stream))


def positive(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f'Expected a finite positive value: {value}')
    return number


def verify_archive(root):
    manifest = json.loads((root / 'manifest.json').read_text())
    for name, record in manifest['files'].items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != record['sha256']:
            raise ValueError(f'Archived file differs from the copied original: {name}')


def verify_points(actual, archived):
    """Compare regenerated values with the separately archived figure points."""
    if len(actual) != len(archived):
        raise ValueError('Regenerated and archived point counts differ')
    for current, saved in zip(actual, archived):
        if current.keys() != saved.keys():
            raise ValueError('Regenerated and archived point columns differ')
        for key, value in current.items():
            if isinstance(value, (float, int)):
                match = math.isclose(float(value), float(saved[key]), rel_tol=1e-12, abs_tol=1e-12)
            else:
                match = str(value) == saved[key]
            if not match:
                raise ValueError(f'Regenerated point differs from archive: {key}: {value} != {saved[key]}')


def write_csv(path, rows):
    with Path(path).open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def archive_output(root, explicit, data, files, kind):
    out = plot_output(root, explicit, {'archived_data': data})
    record_path = out / 'plot-inputs.json'
    record = json.loads(record_path.read_text())
    record.update(measurement_kind=kind, live_measurement=False,
                  input_sha256={name: hashlib.sha256((data / name).read_bytes()).hexdigest() for name in files})
    record_path.write_text(json.dumps(record, indent=2) + '\n')
    return out
