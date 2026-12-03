"""Collect one original-style 20-second trace for each requested website."""
import argparse
import json
import os
from pathlib import Path
import pwd
import shutil
import signal
import subprocess
import time
import machine
from model import SITES, load_trace

ROOT = Path(__file__).resolve().parent


def stop(process, group=False):
    if process is None: return
    try:
        if group: os.killpg(process.pid, signal.SIGTERM)
        elif process.poll() is None: process.terminate()
    except ProcessLookupError: pass
    try: process.wait(timeout=5)
    except subprocess.TimeoutExpired: pass
    try:
        if group: os.killpg(process.pid, signal.SIGKILL)
        elif process.poll() is None: process.kill()
    except ProcessLookupError: pass
    process.wait()


def collect(out, build, scope, chrome, uid, gid, amplifier):
    directory = out / scope
    directory.mkdir()
    profile = directory / 'browser-profile'
    profile.mkdir()
    os.chown(profile, uid, gid)
    account = pwd.getpwuid(uid)
    reader_command = ['taskset', '-c', '9', str(build / 'user_reader')]
    chrome_command = ['timeout', '--kill-after=3s', '18s', 'numactl', '--physcpubind=8',
                      '--membind=2', chrome, '--headless', '--new-window', '--incognito',
                      '--enable-unsafe-swiftshader', '--disable-gpu', '--disable-application-cache',
                      '--disable-notifications', '--disable-audio-output', '--log-level=3',
                      f'--user-data-dir={profile}', f'https://{SITES[scope]}/']
    record = {'site': SITES[scope], 'reader_command': reader_command,
              'chrome_command': chrome_command, 'reader_to_chrome_delay_s': 2,
              'browser_uid': uid, 'display_offset_ns': 0}
    (directory / 'commands.json').write_text(json.dumps(record, indent=2) + '\n')
    reader = browser = None
    started = time.monotonic()
    print('Measuring:', SITES[scope], flush=True)
    try:
        with (directory / 'trace.csv').open('w') as trace, (directory / 'reader.log').open('w') as log, \
                (directory / 'chrome.log').open('w') as chrome_log:
            reader = subprocess.Popen(reader_command, stdout=trace, stderr=log)
            time.sleep(2)
            if reader.poll() is not None: raise RuntimeError('Reader exited before Chrome started')
            if amplifier.poll() is not None: raise RuntimeError('Amplifier exited')
            env = {**os.environ, 'HOME': str(profile), 'USER': account.pw_name, 'LOGNAME': account.pw_name}
            browser_started = time.monotonic()
            browser = subprocess.Popen(chrome_command, stdout=chrome_log, stderr=subprocess.STDOUT,
                                       env=env, user=uid, group=gid,
                                       extra_groups=os.getgrouplist(account.pw_name, gid),
                                       start_new_session=True)
            identity = machine.process_identity(browser.pid)
            if not identity or identity['group'] != browser.pid:
                raise RuntimeError('Missing browser process identity')
            (out / 'browser-process.json').write_text(json.dumps(identity) + '\n')
            browser.wait(timeout=30)
            reader.wait(timeout=30)
            if browser.returncode not in (124, 137):
                raise RuntimeError(f'Chrome exited before the 18-second window; see {directory / "chrome.log"}')
            if reader.returncode or amplifier.poll() is not None:
                raise RuntimeError('The reader or amplifier exited unexpectedly')
            if (directory / 'reader.log').stat().st_size:
                raise RuntimeError(f'Reader reported a problem; see {directory / "reader.log"}')
            record.update(chrome_started_after_reader_s=browser_started - started,
                          chrome_exit_code=browser.returncode, elapsed_s=time.monotonic() - started)
        points = load_trace(directory / 'trace.csv', scope)
        record.update(samples=len(points), trace_duration_s=points[-1]['time_s'])
        (directory / 'summary.json').write_text(json.dumps(record, indent=2) + '\n')
    finally:
        with machine.protect_cleanup():
            stop(browser, group=True)
            stop(reader)
            (out / 'browser-process.json').unlink(missing_ok=True)
            shutil.rmtree(profile)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scopes', nargs='+', choices=SITES, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--chrome', required=True)
    parser.add_argument('--uid', type=int, required=True)
    parser.add_argument('--gid', type=int, required=True)
    args = parser.parse_args()
    for sig in (signal.SIGINT, signal.SIGTERM): signal.signal(sig, machine.interrupted)
    build = args.output / 'build'
    shutil.copytree(ROOT / 'benchmark', build)
    with (args.output / 'build.log').open('w') as log:
        subprocess.run(['make', '-C', str(build)], stdout=log, stderr=subprocess.STDOUT, check=True)
    command = ['taskset', '-c', '0-7', str(build / 'user_amplifier')]
    (args.output / 'amplifier-command.json').write_text(json.dumps(command, indent=2) + '\n')
    with (args.output / 'amplifier.log').open('w') as log:
        amplifier = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)
        try:
            time.sleep(10)
            if amplifier.poll() is not None or (args.output / 'amplifier.log').stat().st_size:
                raise RuntimeError('Amplifier setup failed; see amplifier.log')
            for scope in args.scopes:
                collect(args.output, build, scope, args.chrome, args.uid, args.gid, amplifier)
                time.sleep(2)
        finally:
            with machine.protect_cleanup(): stop(amplifier)


if __name__ == '__main__': main()
