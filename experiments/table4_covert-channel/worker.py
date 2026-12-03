"""Collect bounded trials of the original fixed-payload benchmark."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time
from model import decode, summarize
from machine import DEVICES, benchmark_config

ROOT = Path(__file__).resolve().parent


def stop(process):
    if process.poll() is None:
        process.terminate()
        try: process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait()


def ready(process, log, role):
    deadline = time.monotonic() + 45
    while f'AE_READY {role}' not in log.read_text():
        if process.poll() is not None:
            raise RuntimeError(f'{role} exited before initialization completed: {log}')
        if time.monotonic() > deadline: raise RuntimeError(f'{role} initialization timed out')
        time.sleep(.02)


def trials(scope, out, sender_cmd, receiver_cmd, build, device='asic-cxl-1'):
    good = []
    maximum = benchmark_config(device, scope)['maximum_attempts']
    for attempt in range(1, maximum + 1):
        trial = out / f'trial-{attempt:02d}'
        trial.mkdir()
        (build / 'start.signal').unlink(missing_ok=True)
        with (trial / 'sender.log').open('w') as sender_log, (trial / 'receiver_signal.log').open('w') as receiver_log:
            sender = subprocess.Popen(sender_cmd, cwd=build, stdout=sender_log, stderr=subprocess.STDOUT,
                                      env={**os.environ, 'CXLEAK_WAIT_START': '1'})
            receiver = None
            try:
                ready(sender, trial / 'sender.log', 'sender')
                receiver = subprocess.Popen(receiver_cmd, cwd=build, stdout=receiver_log,
                                            stderr=subprocess.STDOUT)
                ready(receiver, trial / 'receiver_signal.log', 'receiver')
                (build / 'start.signal').touch()
                receiver.wait(timeout=30)
                sender.wait(timeout=30)
                if sender.returncode or receiver.returncode:
                    raise RuntimeError(f'Benchmark failed: {trial}')
            finally:
                stop(sender)
                if receiver is not None: stop(receiver)
        result = decode(trial / 'receiver_signal.log', (build / 'msg_2048_random.txt').read_text().strip(), scope, device=device)
        result['attempt'] = attempt
        (trial / 'decoded.json').write_text(json.dumps(result, indent=2) + '\n')
        if result['success']:
            good.append({key: result[key] for key in ('attempt', 'bandwidth_bps', 'error_rate_pct')})
        print(f"{scope}: attempt {attempt}, decoded {len(good)}/10; "
              f"{result['bandwidth_bps']/1000:.3f} kbps, {result['error_rate_pct']:.3f}% error", flush=True)
        if len(good) == 10:
            record = summarize(scope, good, attempt, device)
            (out / 'trials.json').write_text(json.dumps(good, indent=2) + '\n')
            (out / 'summary.json').write_text(json.dumps(record, indent=2) + '\n')
            return
    raise RuntimeError(f'Fewer than 10 decoded trials after {maximum} attempts; raw attempts retained')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', choices=tuple(DEVICES), default='asic-cxl-1')
    parser.add_argument('--scope', choices=('cross-process', 'cross-vm'), required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    def interrupted(signum, frame):
        raise KeyboardInterrupt(f'Received signal {signum}')
    for sig in (signal.SIGINT, signal.SIGTERM): signal.signal(sig, interrupted)
    out = args.output.resolve()
    out.mkdir()
    build = out / 'build'
    config = benchmark_config(args.device, args.scope)
    (out / 'configuration.json').write_text(json.dumps(config, indent=2) + '\n')
    shutil.copytree(ROOT / config['benchmark_directory'], build)
    threads = config['sender_threads']
    with (out / 'build.log').open('w') as log:
        for name in ('sender', 'receiver'):
            cmd = ['gcc', str(build / f'{name}.c'), '-o', str(build / name),
                   '-lnuma', '-fopenmp', f'-DTHREAD_NUM={threads}',
                   f"-DNUMA_NODE={0 if args.scope == 'cross-vm' else config['node']}"]
            if args.scope == 'cross-vm': cmd.append('-static')
            subprocess.run(cmd, check=True, stdout=log, stderr=subprocess.STDOUT)
    if args.scope == 'cross-process':
        trials(args.scope, out, ['numactl', f"--membind={config['node']}", 'taskset', '-c', config['sender_cpus'], './sender'],
               ['numactl', f"--membind={config['node']}", 'taskset', '-c', str(config['receiver_cpu']), './receiver'], build, args.device)
    else:
        from vm import guests
        with guests(out, build, config) as (sender, receiver):
            trials(args.scope, out, sender + ['cd /mnt/benchmark && sudo env CXLEAK_WAIT_START=1 taskset -c 0-14 ./sender'],
                   receiver + ['cd /mnt/benchmark && sudo taskset -c 0 ./receiver'], build, args.device)


if __name__ == '__main__':
    main()
