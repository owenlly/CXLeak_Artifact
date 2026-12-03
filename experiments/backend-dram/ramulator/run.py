"""Run the paper's two Ramulator mapping comparisons from a pinned source build."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import time

from model import ROOT, VENDOR, SCOPES, WORKLOADS, MAPPERS, digest, metrics, trace_path
from plot import draw

BUILD = ROOT / 'build'


def output(command):
    return subprocess.check_output(command, text=True, stderr=subprocess.STDOUT).strip()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n')


@contextmanager
def cleanup_signals():
    handlers = {s: signal.signal(s, signal.SIG_IGN) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        yield
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


def interrupted(signum, frame):
    raise KeyboardInterrupt(f'Received signal {signum}')


def execute(command, log, timeout=1800):
    with Path(log).open('w') as handle:
        process = subprocess.Popen(command, cwd=ROOT, stdout=handle, stderr=subprocess.STDOUT,
                                   start_new_session=True)
        try:
            process.wait(timeout=timeout)
            if process.returncode:
                raise RuntimeError(f'Command exited {process.returncode}; see {log}')
        finally:
            with cleanup_signals():
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()


def check(scopes):
    for executable in ('git', 'cmake', 'g++', 'make'):
        if not shutil.which(executable):
            raise RuntimeError(f'Missing dependency: {executable}')
    import matplotlib
    import numpy
    lock = json.loads((ROOT / 'simulator-lock.json').read_text())
    if not (VENDOR / 'CMakeLists.txt').is_file():
        raise RuntimeError('Initialize the simulator with git submodule update --init --recursive from the artifact root')
    revision = output(['git', '-C', str(VENDOR), 'rev-parse', 'HEAD'])
    if revision != lock['commit']:
        raise RuntimeError('Simulator revision differs from simulator-lock.json; run git submodule update --init --recursive')
    if output(['git', '-C', str(VENDOR), 'status', '--porcelain', '--untracked-files=no']):
        raise RuntimeError('The pinned simulator has modified tracked files')
    manifest = json.loads((ROOT / 'source-manifest.json').read_text())
    for scope in scopes:
        if digest(trace_path(scope)) != manifest[scope]['trace_sha256']:
            raise RuntimeError(f'Trace checksum mismatch: {scope}')
        for mapping in MAPPERS:
            name = f'configs/{scope}-{mapping}.yaml'
            if digest(ROOT / name) != manifest[name]['sha256']:
                raise RuntimeError(f'Configuration checksum mismatch: {name}')
    print(f'Input checks passed; simulator {revision[:12]}', flush=True)
    return lock


def ensure_build(lock, jobs, force=False):
    provenance = BUILD / 'provenance.json'
    if provenance.is_file() and not force:
        old = json.loads(provenance.read_text())
        if (old['simulator_commit'] == lock['commit']
                and all((BUILD / name).is_file() and digest(BUILD / name) == value
                        for name, value in old['binary_sha256'].items())):
            print('Using the verified existing build', flush=True)
            return old
    BUILD.mkdir(exist_ok=True)
    started = time.monotonic()
    print('Building Ramulator from source (first build downloads pinned dependencies)...', flush=True)
    execute(['cmake', '-S', str(VENDOR), '-B', str(BUILD), '-DCMAKE_BUILD_TYPE=Release'], BUILD / 'configure.log')
    execute(['cmake', '--build', str(BUILD), '--parallel', str(jobs)], BUILD / 'build.log')
    dependencies = {name: output(['git', '-C', str(BUILD / '_deps' / (name + '-src')), 'rev-parse', 'HEAD'])
                    for name in lock['dependencies']}
    if dependencies != lock['dependencies']:
        raise RuntimeError('Build dependency revisions do not match the lock file')
    record = {'simulator_commit': lock['commit'], 'dependencies': dependencies,
              'binary_sha256': {name: digest(BUILD / name) for name in ('ramulator2', 'libramulator.so')},
              'compiler': output(['g++', '--version']), 'cmake': output(['cmake', '--version']),
              'elapsed_seconds': time.monotonic() - started,
              'built_utc': datetime.now(timezone.utc).isoformat()}
    write_json(provenance, record)
    print(f'Build complete: {record["elapsed_seconds"]:.1f} seconds', flush=True)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope', choices=(*SCOPES, 'all'), default='all')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true')
    mode.add_argument('--build', action='store_true')
    parser.add_argument('--jobs', type=int, default=4, help='Parallel compiler jobs; default 4')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.jobs < 1 or args.jobs > 32:
        parser.error('jobs must be between 1 and 32')
    if args.output and (args.check or args.build):
        parser.error('--output is only used for simulation runs')
    scopes = SCOPES if args.scope == 'all' else (args.scope,)
    lock = check(scopes)
    if args.check:
        print('No machine settings were changed. Run --build for a source build, or run the selected scope.')
        return
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    with (ROOT / '.run.lock').open('w') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        build = ensure_build(lock, args.jobs, force=args.build)
        if args.build:
            return
        out = (args.output or ROOT / 'results' / datetime.now().strftime('%Y%m%d-%H%M%S-%f')).resolve()
        out.mkdir(parents=True, exist_ok=False)
        print(f'Results directory: {out}', flush=True)
        traces = {scope: {'path': str(trace_path(scope)), 'sha256': digest(trace_path(scope))} for scope in scopes}
        metadata = {'hostname': platform.node(), 'kernel': platform.release(), 'scopes': list(scopes),
                    'started_utc': datetime.now(timezone.utc).isoformat(), 'simulation': True,
                    'build': build, 'simulator': lock, 'traces': traces,
                    'parameters': {s: WORKLOADS[s] for s in scopes},
                    'runner_sha256': {name: digest(ROOT / name) for name in ('run.py', 'plot.py', 'model.py')}}
        write_json(out / 'environment.json', metadata)
        started = time.monotonic()
        for scope in scopes:
            directory = out / scope
            directory.mkdir()
            for mapping in MAPPERS:
                config = (ROOT / 'configs' / f'{scope}-{mapping}.yaml').read_text()
                config, count = re.subn(r'(?m)^  path: .+$', '  path: ' + json.dumps(str(trace_path(scope))), config)
                if count != 1:
                    raise RuntimeError('Expected one trace path in the configuration')
                effective = directory / f'{mapping}.yaml'
                effective.write_text(config)
                command = [str(BUILD / 'ramulator2'), '-f', str(effective)]
                stats = directory / f'{mapping}.stats'
                print(f'Simulating {scope}: {mapping}', flush=True)
                point_start = time.monotonic()
                execute(command, stats)
                values = metrics(stats, scope, mapping)
                write_json(directory / f'{mapping}.json', {
                    'command': command, 'returncode': 0, 'elapsed_seconds': time.monotonic() - point_start,
                    'stats_sha256': digest(stats), 'config_sha256': digest(effective),
                    'trace_sha256': traces[scope]['sha256'], 'metrics': values,
                })
                print(f'{scope}/{mapping}: {time.monotonic() - point_start:.1f} seconds', flush=True)
        inputs = {scope: out for scope in scopes}
        draw(inputs, out)
        write_json(out / 'plot-inputs.json', {'results': {s: str(out) for s in scopes}})
        write_json(out / 'completed.json', {'completed_utc': datetime.now(timezone.utc).isoformat(),
                                          'scopes': list(scopes), 'elapsed_seconds': time.monotonic() - started})
        print(f'Complete: {out}', flush=True)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit('Interrupted; partial measurements will not be selected automatically')
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from exc
