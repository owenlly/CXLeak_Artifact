"""Temporary isolated QEMU guests for the archived cross-VM configuration."""
from contextlib import contextmanager
import json
import os
import re
from pathlib import Path
import socket
import subprocess
import time

ROOT = Path(__file__).resolve().parent


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@contextmanager
def guests(out, build, config):
    work = out / 'vm'
    work.mkdir()
    key = work / 'id_ed25519'
    subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(key)], check=True)
    public = key.with_suffix('.pub').read_text().strip()
    base = ROOT / json.loads((ROOT / 'vm-image.json').read_text())['file']
    processes, logs, commands = [], [], []
    try:
        for role, cpus, count, gib in (('sender', config['sender_vm_cpus'], 21, 32),
                                       ('receiver', config['receiver_vm_cpus'], 4, 8)):
            disk = work / f'{role}.qcow2'
            subprocess.run(['qemu-img', 'create', '-q', '-f', 'qcow2', '-F', 'qcow2', '-b', str(base), str(disk)], check=True)
            cloud_config = work / f'{role}-user-data'
            cloud_config.write_text('#cloud-config\n' + json.dumps({
                'users': [{'name': 'ae', 'lock_passwd': True, 'shell': '/bin/bash',
                           'sudo': 'ALL=(ALL) NOPASSWD:ALL', 'ssh_authorized_keys': [public]}],
                'ssh_pwauth': False,
                'runcmd': [['sh', '-c', 'echo ' + ('3840' if role == 'sender' else '256') + ' > /proc/sys/vm/nr_hugepages'],
                           ['mkdir', '-p', '/mnt/benchmark'],
                           ['mount', '-t', '9p', '-o', 'trans=virtio,ro', 'benchmark', '/mnt/benchmark'],
                           ['touch', '/run/ae-ready']],
            }) + '\n')
            metadata = work / f'{role}-meta-data'
            metadata.write_text(f'instance-id: cxleak-{out.parent.name}-{role}\nlocal-hostname: ae-{role}\n')
            seed = work / f'{role}-seed.iso'
            subprocess.run(['cloud-localds', str(seed), str(cloud_config), str(metadata)], check=True)
            port = free_port()
            log = (work / f'{role}-console.log').open('w')
            logs.append(log)
            cmd = ['taskset', '-c', cpus, 'qemu-system-x86_64', '-name', f'cxleak-table4-{role}',
                   '-enable-kvm', '-cpu', 'host,migratable=off', '-smp', str(count), '-m', f'{gib}G',
                   '-object', f'memory-backend-file,id=mem0,size={gib}G,mem-path={os.environ["CXLEAK_TABLE4_HUGEDIR"]},share=on,prealloc=on,host-nodes={config["node"]},policy=bind',
                   '-numa', f'node,nodeid=0,cpus=0-{count-1},memdev=mem0',
                   '-fsdev', f'local,id=fsdev0,path={build},security_model=none,readonly=on',
                   '-device', 'virtio-9p-pci,fsdev=fsdev0,mount_tag=benchmark',
                   '-drive', f'file={disk},format=qcow2,if=virtio',
                   '-drive', f'file={seed},format=raw,if=virtio',
                   '-netdev', f'user,id=net0,restrict=on,hostfwd=tcp:127.0.0.1:{port}-:22',
                   '-device', 'virtio-net-pci,netdev=net0', '-display', 'none', '-serial', 'stdio', '-monitor', 'none']
            process = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
            processes.append(process)
            ssh = ['ssh', '-i', str(key), '-p', str(port), '-o', 'BatchMode=yes',
                   '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=accept-new',
                   '-o', f'UserKnownHostsFile={work / "known_hosts"}', '-o', 'ConnectTimeout=3', 'ae@127.0.0.1']
            deadline = time.monotonic() + 180
            while True:
                if process.poll() is not None: raise RuntimeError(f'{role} VM exited; see its console log')
                try:
                    result = subprocess.run(ssh + ['test -f /run/ae-ready && test -x /mnt/benchmark/sender'],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8)
                    if result.returncode == 0: break
                except subprocess.TimeoutExpired:
                    pass
                if time.monotonic() > deadline: raise RuntimeError(f'{role} VM did not become ready')
                time.sleep(2)
            maps = Path(f'/proc/{process.pid}/numa_maps').read_text()
            (work / f'{role}-numa-maps.txt').write_text(maps)
            huge = [line for line in maps.splitlines() if ' huge ' in line]
            if not huge or any(set(re.findall(r'\bN(\d+)=', line)) != {str(config['node'])} for line in huge):
                raise RuntimeError(f"VM hugepage memory is not exclusively on {config['device']} node {config['node']}")
            commands.append(ssh)
            print(f"{role} VM ready ({gib} GiB on {config['device'].upper()})", flush=True)
        yield tuple(commands)
    finally:
        for process in processes:
            if process.poll() is None: process.terminate()
        for process in processes:
            try: process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill(); process.wait()
        for log in logs: log.close()
        key.unlink(missing_ok=True)
        # Guests and their ephemeral login state are recreated on every run.
        for path in work.glob('*.qcow2'): path.unlink()
        for path in work.glob('*-seed.iso'): path.unlink()
