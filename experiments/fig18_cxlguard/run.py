"""Run Figure 18 CXLGuard policies on Titan with SNC2 off."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import time

import machine
from model import POLICIES
from plot import draw
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from reviewer_common import restore_file, run_name

ROOT = Path(__file__).resolve().parent
RESCTRL = Path('/sys/fs/resctrl')
CGROUP = Path('/sys/fs/cgroup')


def rdt_mount():
    for line in Path('/proc/mounts').read_text().splitlines():
        fields = line.split()
        if fields[2] == 'resctrl':
            return {'path': fields[1], 'options': fields[3]}
    return None


def resctrl_holders():
    """Processes that still see a resctrl mount when this mount namespace has none.

    The kernel allows a single resctrl mount. A service that starts while resctrl is
    mounted (for example during an automatic package upgrade) copies the mount into its
    private namespace; after our umount it keeps resctrl alive and new mounts fail.
    """
    if rdt_mount(): return []
    holders=[]
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit(): continue
        try:
            if ' - resctrl ' not in (proc/'mountinfo').read_text(): continue
            cgroup=(proc/'cgroup').read_text().strip().rsplit('/',1)[-1]
            name=(proc/'comm').read_text().strip()
        except OSError: continue
        holders.append({'pid':int(proc.name),'name':name,'unit':cgroup if cgroup.endswith('.service') else None})
    return holders


def holder_message(holders):
    names=', '.join(f"{h['unit'] or h['name']} (PID {h['pid']})" for h in holders)
    fixes=sorted({f"sudo systemctl restart {h['unit']}" if h['unit'] else f"sudo kill {h['pid']}" for h in holders})
    return ('resctrl is still mounted in the private mount namespace of '+names+
            ', so it cannot be mounted here. Release it with: '+'; '.join(fixes))


def check():
    for name in ('gcc','make','rdmsr','wrmsr','pqos','migratepages','mount','umount'):
        if not shutil.which(name):
            raise RuntimeError('Missing executable: ' + name)
    first = machine.topology('asic-cxl-1', 16)
    machine.DEVICES['asic-cxl-1-spare'] = {**machine.DEVICES['asic-cxl-1'], 'node':3}
    spare = machine.topology('asic-cxl-1-spare', 16)
    if first['pci'] == spare['pci']:
        raise RuntimeError('Two distinct ASIC-CXL-1 devices are required')
    for cpu in range(34):
        socket = 0 if cpu < 32 else 1
        if cpu not in os.sched_getaffinity(0) or not (machine.CPU/f'cpu{cpu}/node{socket}').exists():
            raise RuntimeError('Expected non-SNC Titan CPU layout')
    flags = Path('/proc/cpuinfo').read_text().split('flags',1)[1].splitlines()[0]
    if not all(flag in flags.split() for flag in ('mba','cqm_mbm_total','cqm_mbm_local')):
        raise RuntimeError('MBA and MBM CPU capabilities are required')
    if 'cpu' not in (CGROUP/'cgroup.controllers').read_text().split():
        raise RuntimeError('The cgroup v2 CPU controller is unavailable')
    mount = rdt_mount()
    if mount:
        if mount['path'] != str(RESCTRL) or 'mba_MBps' not in mount['options'].split(','):
            raise RuntimeError('Existing resctrl mount must already use mba_MBps mode')
        groups = [p.name for p in RESCTRL.iterdir() if p.is_dir() and (p/'tasks').exists()]
        monitors = list((RESCTRL/'mon_groups').iterdir())
        if groups or monitors:
            raise RuntimeError('Existing resctrl groups are in use; run when RDT is idle')
    holders=resctrl_holders()
    if holders: raise RuntimeError(holder_message(holders))
    return {'monitored':first, 'migration_target':spare, 'detector_cpu':32, 'latency_cpu':33,
            'bandwidth_cpus':list(range(32)), 'resctrl_mount':mount}


def capture_resources(out):
    mounted = rdt_mount()
    return {'mount':mounted, 'root_schemata':(RESCTRL/'schemata').read_text() if mounted else None,
            'root_cpus':(RESCTRL/'cpus').read_text() if mounted else None,
            'root_subtree_control':(CGROUP/'cgroup.subtree_control').read_text().split(),
            'cgroup_parent':str(CGROUP/('cxleak-fig18-'+out.name))}


def prepare_resources(state):
    if not state['mount']:
        subprocess.run(['mount','-t','resctrl','resctrl',str(RESCTRL),'-o','mba_MBps'],check=True)
    if 'cpu' not in (CGROUP/'cgroup.subtree_control').read_text().split():
        (CGROUP/'cgroup.subtree_control').write_text('+cpu')
    parent=Path(state['cgroup_parent'])
    parent.mkdir(exist_ok=False)
    (parent/'cgroup.subtree_control').write_text('+cpu')
    (parent/'aggressor').mkdir()


def restore_resources(state):
    parent=Path(state['cgroup_parent'])
    child=parent/'aggressor'
    if child.exists():
        if (child/'cgroup.procs').read_text().strip():
            raise RuntimeError('Owned cgroup still has running processes')
        child.rmdir()
    if parent.exists(): parent.rmdir()
    if 'cpu' not in state['root_subtree_control']:
        (CGROUP/'cgroup.subtree_control').write_text('-cpu')
    if rdt_mount():
        if state['mount'] is None:
            subprocess.run(['umount',str(RESCTRL)],check=True)
            holders=resctrl_holders()
            if holders: print('Warning: the next Figure 18 run will fail. '+holder_message(holders),file=sys.stderr,flush=True)
        else:
            for group in RESCTRL.iterdir():
                if group.is_dir() and (group/'tasks').exists():
                    if (group/'tasks').read_text().strip():
                        raise RuntimeError('RDT group still has live tasks: '+str(group))
                    for monitor in (group/'mon_groups').iterdir(): monitor.rmdir()
                    group.rmdir()
            for monitor in (RESCTRL/'mon_groups').iterdir(): monitor.rmdir()
            (RESCTRL/'schemata').write_text(state['root_schemata'])
            (RESCTRL/'cpus').write_text(state['root_cpus'])
    if rdt_mount() != state['mount']:
        raise RuntimeError('resctrl mount was not restored')
    if sorted((CGROUP/'cgroup.subtree_control').read_text().split()) != sorted(state['root_subtree_control']):
        raise RuntimeError('cgroup controllers were not restored')


def restore(state):
    errors=[]
    try: restore_resources(state['resources'])
    except Exception as exc: errors.append(str(exc))
    try: machine.restore_state(state['machine'])
    except Exception as exc: errors.append(str(exc))
    if errors: raise RuntimeError('; '.join(errors))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scope',choices=(*POLICIES,'all'))
    parser.add_argument('--check',action='store_true')
    parser.add_argument('--restore',type=Path)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--points',help=argparse.SUPPRESS)
    args=parser.parse_args()
    if args.check:
        print(json.dumps(check(),indent=2)); return
    if not args.scope and not args.restore: parser.error('Select --scope')
    if args.restore and (args.scope or args.output or args.points): parser.error('Use --restore separately')
    if os.geteuid()!=0: parser.error('Use sudo to measure or restore')
    with open('/run/lock/cxleak-fig3.lock','w') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if args.restore:
            path=restore_file(ROOT,args.restore)
            with machine.protect_cleanup():
                machine.stop_saved_sweep(path)
                restore(json.loads(path.read_text()))
            print('Original system and resource-control settings restored'); return
        config=check()
        policies=list(POLICIES) if args.scope=='all' else [args.scope]
        out=(args.output or ROOT/'results'/run_name(args)).resolve()
        out.mkdir(parents=True,exist_ok=False)
        print('Results directory:',out,flush=True)
        started=time.monotonic()
        state={'machine':machine.capture_state(),'resources':capture_resources(out)}
        (out/'system-state-before.json').write_text(json.dumps(state,indent=2)+'\n')
        metadata={'hostname':platform.node(),'kernel':platform.release(),'started_utc':datetime.now(timezone.utc).isoformat(),
                  'scopes':policies,'devices':['asic-cxl-1'],'snc2':False,'configurations':config,
                  'parameters':{'duration_bw_s':70,'duration_latency_s':55,'latency_start_delay_s':10,
                                'post_mitigation_window_s':15,'policies':{p:POLICIES[p] for p in policies},'custom_points':args.points},
                  'source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
                                   for p in list(ROOT.glob('*.py')) + [p for folder in ('benchmark','controller')
                                     for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in str(p)]},
                  'reviewer_common_sha256':hashlib.sha256((ROOT.parent/'reviewer_common.py').read_bytes()).hexdigest()}
        (out/'environment.json').write_text(json.dumps(metadata,indent=2)+'\n')
        build=out/'build'
        shutil.copytree(ROOT/'benchmark',build)
        with (out/'build.log').open('w') as log:
            for part in ('bandwidth','latency','probe'):
                subprocess.run(['make','-C',str(build/part)],check=True,stdout=log,stderr=subprocess.STDOUT)
        signal.signal(signal.SIGINT,machine.interrupted)
        signal.signal(signal.SIGTERM,machine.interrupted)
        durations={}
        try:
            for path in state['machine']['governors']: Path(path).write_text('performance')
            (machine.CPU/'smt/control').write_text('off')
            subprocess.run(['wrmsr','-a','0x1a4','0x2f'],check=True)
            Path('/proc/sys/kernel/numa_balancing').write_text('0')
            active=machine.capture_state()
            if (active['smt']!='off' or active['numa_balancing']!='0'
                    or set(active['governors'].values())!={'performance'}
                    or any(int(v,16)!=0x2f for v in active['msr_0x1a4'].values())):
                raise RuntimeError('Measurement machine settings did not take effect')
            (out/'system-state-measuring.json').write_text(json.dumps(active,indent=2)+'\n')
            prepare_resources(state['resources'])
            for policy in policies:
                command=[sys.executable,str(ROOT/'sweep.py'),'--policy',policy,'--output',str(out/policy),
                         '--build',str(build),'--cgroup',state['resources']['cgroup_parent']+'/aggressor']
                if args.points: command+=['--points',args.points]
                begin=time.monotonic()
                print('Measuring',policy,flush=True)
                with (out/(policy+'-sweep.log')).open('w') as log:
                    process=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
                    try:
                        identity=machine.process_identity(process.pid)
                        if not identity or identity['group']!=process.pid: raise RuntimeError('Missing sweep identity')
                        (out/'sweep-process.json').write_text(json.dumps(identity,indent=2)+'\n')
                        while process.poll() is None:
                            time.sleep(.2)
                        if process.returncode: raise RuntimeError(f'{policy} failed; see {policy}-sweep.log')
                    finally:
                        with machine.protect_cleanup():
                            try: os.killpg(process.pid,signal.SIGTERM)
                            except ProcessLookupError: pass
                            try: process.wait(timeout=25)
                            except subprocess.TimeoutExpired: pass
                            try: os.killpg(process.pid,signal.SIGKILL)
                            except ProcessLookupError: pass
                            process.wait()
                            (out/'sweep-process.json').unlink(missing_ok=True)
                durations[policy]=time.monotonic()-begin
                print(f'Completed {policy}: {durations[policy]:.1f} seconds',flush=True)
        finally:
            with machine.protect_cleanup():
                restore(state)
                (out/'system-state-restored.json').write_text(json.dumps({'machine':machine.capture_state(),
                  'resctrl_mount':rdt_mount(),'root_subtree_control':(CGROUP/'cgroup.subtree_control').read_text().split()},indent=2)+'\n')
                print('Original system and resource-control settings restored',flush=True)
        if not args.points:
            draw({p:out for p in policies},out)
        record={'completed_utc':datetime.now(timezone.utc).isoformat(),'scopes':policies,
                'elapsed_seconds':time.monotonic()-started,'policy_seconds':durations}
        (out/('smoke.json' if args.points else 'completed.json')).write_text(json.dumps(record,indent=2)+'\n')
        print('Complete:',out,flush=True)


if __name__=='__main__':
    try: main()
    except KeyboardInterrupt: raise SystemExit('Interrupted; partial run is not marked complete')
    except (OSError,RuntimeError,ValueError,subprocess.SubprocessError) as exc: raise SystemExit(str(exc)) from exc
