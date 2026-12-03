"""Owned process group for the original Figure 18 workload timeline."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from model import POLICIES, parse_point, write_summary

ROOT = Path(__file__).resolve().parent
STOP = False


def interrupted(signum, frame):
    global STOP
    STOP = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--policy', choices=POLICIES, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--cgroup', required=True)
    parser.add_argument('--points')
    args = parser.parse_args()
    config = POLICIES[args.policy]
    counts = [int(n) for n in args.points.split(',')] if args.points else list(range(config['first'], 33))
    if len(counts) != len(set(counts)) or not counts or any(n not in range(33) for n in counts):
        parser.error('Invalid point list')
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    out = args.output
    out.mkdir()
    probe = args.build / 'probe/bandwidth-latency'
    ready = out / 'controller-ready.json'
    command = [sys.executable, str(ROOT / 'controller/detector.py'), '--node', '2',
               '--lat-core', '32', '--whitelist', 'latency', '--cxl-nodes', config['nodes'],
               '--trigger-mode', config['trigger'], '--prealert-threshold', '1.15',
               '--q-safe', '100', '--q-critical', '250', '--q-bw-source', 'total',
               '--mba-caps', config['caps'], '--parking-mode', config['parking'],
               '--parking-budgets', '16,12,8,4', '--parking-period-us', '5000',
               '--parking-cgroup', args.cgroup, '--interval', '0', '--probe-binary', str(probe),
               '--workload-pgid', str(os.getpgrp()), '--ready-file', str(ready),
               '--events-file', str(out / 'controller-events.jsonl'), '--mbm-directory', str(out / 'mbm')]
    (out / 'controller-command.json').write_text(json.dumps(command, indent=2) + '\n')
    records = []
    children = []
    with (out / 'controller.log').open('w') as log:
        controller = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env={**os.environ,'PYTHONUNBUFFERED':'1'})
        children.append(controller)
        began = time.monotonic()
        def healthy():
            if STOP:
                raise KeyboardInterrupt
            if controller.poll() is not None:
                raise RuntimeError('CXLGuard exited; see controller.log')
        def delay(seconds):
            until = time.monotonic() + seconds
            while time.monotonic() < until:
                healthy()
                time.sleep(min(.1, max(0, until - time.monotonic())))
        try:
            while not ready.exists() or time.monotonic() - began < 20:
                healthy()
                if time.monotonic() - began > 60:
                    raise RuntimeError('CXLGuard initialization timed out')
                time.sleep(.1)
            for threads in counts:
                healthy()
                record = {'threads': threads, 'started_epoch': time.time()}
                bw = None
                with (out / f'bw_{threads}.log').open('w') as bw_log, (out / f'lat_{threads}.log').open('w') as lat_log:
                    if threads:
                        bw_command = [str(args.build / 'bandwidth/bandwidth'), '-B', ','.join(map(str,range(threads))),
                                      '-n', '2', '-t', '70', '-m', '256']
                        record['bandwidth_command'] = bw_command
                        bw = subprocess.Popen(bw_command, stdout=bw_log, stderr=subprocess.STDOUT)
                        children.append(bw)
                    delay(10)
                    if bw and bw.poll() is not None:
                        raise RuntimeError('Bandwidth exited before latency sampling')
                    lat_command = [str(args.build / 'latency/latency'), '-c','33','-n','2',
                                   '-t','55','-m','2','-L','10','-q']
                    record['latency_command'] = lat_command
                    latency = subprocess.Popen(lat_command, stdout=lat_log, stderr=subprocess.STDOUT)
                    children.append(latency)
                    deadline = time.monotonic() + 120
                    while latency.poll() is None or (bw and bw.poll() is None):
                        healthy()
                        if time.monotonic() > deadline:
                            raise RuntimeError('Workload point timed out')
                        time.sleep(.1)
                    record['latency_returncode'] = latency.returncode
                    record['bandwidth_returncode'] = bw.returncode if bw else 0
                    if record['latency_returncode'] or record['bandwidth_returncode']:
                        raise RuntimeError('Workload failed; see point logs')
                measured = parse_point(out, threads)
                record['finished_epoch'] = time.time()
                record['elapsed_seconds'] = record['finished_epoch'] - record['started_epoch']
                records.append(record)
                (out / 'points.json').write_text(json.dumps(records, indent=2) + '\n')
                print(f"{args.policy} {threads}/32: BW {measured['bandwidth_MBps']/1000:.2f} GB/s, tail latency {measured['latency_post_mitigation_ns']:.2f} ns", flush=True)
            write_summary(out, counts)
        finally:
            for child in children[1:]:
                if child.poll() is None:
                    child.terminate()
            for child in children[1:]:
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill(); child.wait()
            controller.terminate()
            try:
                controller.wait(timeout=20)
            except subprocess.TimeoutExpired:
                controller.kill(); controller.wait()
            if controller.returncode:
                raise RuntimeError(f'Controller exited with status {controller.returncode}')


if __name__ == '__main__':
    main()
