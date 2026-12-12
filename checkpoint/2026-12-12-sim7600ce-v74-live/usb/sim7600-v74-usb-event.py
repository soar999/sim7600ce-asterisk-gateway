#!/usr/bin/python3.8
"""V74 phase 1: event-driven SIM7600 node sync, parallel trial with V73 fallback.
No serial opens, no container restarts, no changes to QDC or CDM2 code.
"""
import argparse, fcntl, fnmatch, hashlib, json, os, re, shutil, stat, subprocess, sys, tempfile, time
from pathlib import Path
L=Path('/volume2/docker/asterisk/qdc507-16k-lab')
W=L/'sim7600-v73-deploy-EXAMPLE'
SYNC=W/'sim7600-device-sync-v73.py'
PIN='db82308312e751fe950c8c4640f8dba009c83244a3eafca414a39e5548b22c04'
CAND='86f15a15ac42d0031b19d937b8292bb2991b0b857604f46390dc95df9d7318ed'
ROOT=L/'sim7600-v74-usb-event'
MARK=Path('/run/sim7600-v74-usb.pending')
UNIT='sim7600-v74-usb-sync.service'
WATCH='sim7600-v74-usb-sync.path'
SERVICE=Path('/etc/systemd/system')/UNIT
PATHUNIT=SERVICE.with_name(WATCH)
RULE=Path('/etc/udev/rules.d/89-sim7600-v74-usb.rules')
DROP=Path('/etc/systemd/system/sim7600-cdm2.service.d/90-sim7600-usb-sync.conf')
PYTHON='/usr/bin/python3.8'
PATTERN='*/1-9.2/1-9.2:1.*/*'
C='sim7600ce-asterisk'; Q='qdc507-hardware'

def need(ok,msg):
    if not ok: raise RuntimeError(msg)

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def run(*a,timeout=20):
    p=subprocess.run(a,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=timeout)
    if p.returncode: raise RuntimeError('COMMAND_FAILED '+str(a[:3])+' rc='+str(p.returncode)+' '+p.stderr.strip()[-250:])
    return p.stdout.strip()

def output(*a):
    p=subprocess.run(a,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=20)
    return p.returncode,p.stdout.strip()

def properties(unit):
    s=run('systemctl','show',unit,'-p','ActiveState','-p','Result','-p','ExecMainStartTimestampMonotonic')
    return dict(line.split('=',1) for line in s.splitlines() if '=' in line)

def reconcile(attempt,clock=time.monotonic,sleep=time.sleep,budget=50):
    # Only retry in response to a boot/event, never in the healthy idle path.
    end=clock()+budget
    delay=0.5; n=0
    while True:
        n+=1
        if attempt(): return n
        remaining=end-clock()
        if remaining<=0: return 0
        sleep(min(delay,remaining)); delay=min(delay*2,4)

def claim(marker):
    try: marker.unlink()
    except FileNotFoundError: pass

def worker():
    need(os.geteuid()==0,'ROOT_REQUIRED')
    # Consume first. A subsequent event leaves a new marker for path activation.
    claim(MARK)
    print('V74_USB_EVENT_BEGIN',flush=True)
    def attempt():
        if not SYNC.is_file(): return False
        need(sha(SYNC)==PIN,'V73_SYNC_SOURCE_DRIFT')
        try:
            p=subprocess.run([PYTHON,'-I','-B',str(SYNC)],timeout=8)
            return p.returncode==0
        except subprocess.TimeoutExpired:
            print('V74_SYNC_ATTEMPT_TIMEOUT',flush=True); return False
    n=reconcile(attempt)
    if n:
        print('V74_USB_EVENT_SYNC=PASS attempts='+str(n),flush=True); return 0
    print('V74_USB_EVENT_SYNC=DEFERRED next_hardware_event_or_v73_fallback',flush=True)
    return 1

def rules(touch):
    need(re.fullmatch(r'/[A-Za-z0-9_./-]+',touch) is not None,'UNSAFE_TOUCH_PATH')
    lines=['# SIM7600CE physical USB port only; enqueue wakeup, never run recovery in udev.']
    for action in ('add','remove'):
        lines.append('ACTION=="%s", SUBSYSTEM=="tty", KERNEL=="ttyUSB*", DEVPATH=="%s", RUN+="%s %s"' %(action,PATTERN,touch,MARK))
        lines.append('ACTION=="%s", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", KERNEL=="1-9.2", RUN+="%s %s"' %(action,touch,MARK))
    return '\n'.join(lines)+'\n'

def unit_text():
    return ('[Unit]\nDescription=SIM7600CE V74 event-driven USB node reconciliation\nAfter=local-fs.target\nRequiresMountsFor='+str(W)+'\n\n[Service]\nType=oneshot\nUser=root\nUMask=0077\nTimeoutStartSec=75\nExecStart='+PYTHON+' -I -B '+str(ROOT/'worker.py')+' --worker\n\n[Install]\nWantedBy=multi-user.target\n')

def path_text():
    return ('[Unit]\nDescription=SIM7600CE V74 USB event wakeup\n\n[Path]\nPathExists='+str(MARK)+'\nUnit='+UNIT+'\n\n[Install]\nWantedBy=multi-user.target\n')

def snap(n):
    d=json.loads(run('docker','inspect',n))[0]
    need(d['State']['Running'],'CONTAINER_NOT_RUNNING_'+n)
    return d['Id'],d['State']['StartedAt']

def actual_role(role):
    s=(Path('/dev/sim7600ce')/role).stat()
    need(stat.S_ISCHR(s.st_mode) and os.major(s.st_rdev)==188,'INVALID_NODE_'+role)
    return '/dev/ttyUSB'+str(os.minor(s.st_rdev))

def preflight():
    need(os.geteuid()==0,'ROOT_REQUIRED')
    need(sha(SYNC)==PIN,'V73_SYNC_SOURCE_DRIFT')
    need(DROP.read_text()=='[Service]\nExecStartPre=-'+PYTHON+' -I -B '+str(SYNC)+'\n','V73_FALLBACK_CHANGED')
    need(run('systemctl','is-active','sim7600-cdm2.timer')=='active','CDM2_TIMER_NOT_ACTIVE')
    need(run('systemctl','is-active','sim7600-stk.service')=='active','STK_NOT_ACTIVE')
    need(run('docker','exec',C,'sha256sum','/usr/lib/asterisk/modules/chan_quectel.so').split()[0]==CAND,'NOT_V73_DRIVER')
    udev=shutil.which('udevadm'); touch=shutil.which('touch')
    need(udev and touch,'UDEV_OR_TOUCH_UNAVAILABLE')
    need(RULE.parent.is_dir(),'UDEV_RULE_DIR_UNAVAILABLE')
    print('UDEV_VERSION='+run(udev,'--version'))
    # Verify live udev device-path lookup before writing any rules.
    for role in ('at','pcm16'):
        p=run(udev,'info','--query=path','--name='+actual_role(role))
        need(fnmatch.fnmatchcase(p,PATTERN),'UDEV_PATH_MISMATCH_'+role)
        print('UDEV_PATH_'+role+'='+p)
    print(run(PYTHON,'-I','-B',str(SYNC),'--check'))
    need(not any(p.exists() or p.is_symlink() for p in (ROOT,SERVICE,PATHUNIT,RULE,MARK)),'V74_FILES_ALREADY_EXIST_STOP')
    return udev,touch

def write_new(p,content,mode):
    fd=os.open(str(p),os.O_CREAT|os.O_EXCL|os.O_WRONLY,mode)
    with os.fdopen(fd,'w') as f:
        f.write(content); f.flush(); os.fsync(f.fileno())

def install():
    udev,touch=preflight(); before={n:snap(n) for n in (C,Q)}
    created=[]; made_root=False
    try:
        ROOT.mkdir(mode=0o700); made_root=True
        p=ROOT/'worker.py'; write_new(p,Path(__file__).read_text(),0o600)
        for p,content in ((SERVICE,unit_text()),(PATHUNIT,path_text()),(RULE,rules(touch))):
            write_new(p,content,0o644); created.append(p)
        run('systemctl','daemon-reload')
        run(udev,'control','--reload-rules') # no udevadm trigger: don't disturb real devices
        run('systemctl','start',WATCH)
        need(run('systemctl','is-active',WATCH)=='active','EVENT_PATH_NOT_ACTIVE')
        old=properties(UNIT).get('ExecMainStartTimestampMonotonic','0')
        MARK.touch(mode=0o600,exist_ok=True)
        end=time.monotonic()+70
        while time.monotonic()<end:
            p=properties(UNIT)
            if (p.get('ExecMainStartTimestampMonotonic','0') not in ('0',old,'') and p.get('ActiveState')=='inactive' and p.get('Result')=='success' and not MARK.exists()): break
            if p.get('ActiveState')=='failed': raise RuntimeError('EVENT_WORKER_FAILED')
            time.sleep(0.5)
        else: raise RuntimeError('PATH_EVENT_TEST_TIMEOUT')
        print('V74_PATH_WAKEUP_TEST=PASS (synthetic marker, not USB unplug)')
        run('systemctl','enable',WATCH,UNIT)
        need(all(snap(n)==before[n] for n in before),'CONTAINER_CHANGED')
        need(run('systemctl','is-active','sim7600-cdm2.timer')=='active','FALLBACK_NOT_ACTIVE')
        print('V74_USB_EVENT_TRIAL=PASS')
        print('V73_CDM2_USB_FALLBACK_RETAINED=1')
        print('QDC507_UNCHANGED=1 SIM7600_CONTAINER_UNCHANGED=1')
        print('REAL_UDEV_UNPLUG_TEST_PENDING=1 CDM2_CALL_EVENT_PENDING=1')
        # Read-only evidence for the next stage; never change QDC dialplan here.
        try:
            for ctx in ('sim7600-trunk-inbound','mc-start-v1','mc-end-v1'):
                t=run('docker','exec',Q,'asterisk','-rx','dialplan show '+ctx)
                print('CALL_EVENT_CONTEXT='+ctx)
                for line in t.splitlines():
                    if any(x in line for x in ('CDM2_BEGIN','CDM2_END','SIM7600_INBOUND_NO_CONTACT','MCV1_MODE','MCV1_DONE','MCV1_ARMED','MCV1_ANSWERED','RINGTIME_MS','LEGACY_MISSEDCALL_DISABLED')):
                        print(line.strip())
        except Exception as e:
            print('CALL_EVENT_CONTEXT_READ_DEFERRED='+type(e).__name__)
    except BaseException:
        print('V74_INSTALL_FAILED; removing only V74 files',flush=True)
        for cmd in (('systemctl','stop',WATCH),('systemctl','stop',UNIT),('systemctl','disable',WATCH,UNIT)):
            subprocess.run(cmd,timeout=20,check=False)
        for p in reversed(created): p.unlink(missing_ok=True)
        if made_root:
            (ROOT/'worker.py').unlink(missing_ok=True)
            ROOT.rmdir()
        MARK.unlink(missing_ok=True)
        subprocess.run(['systemctl','daemon-reload'],timeout=20,check=False)
        subprocess.run([udev,'control','--reload-rules'],timeout=20,check=False)
        raise

def selftest():
    path='/devices/pci0000:00/usb1/1-9/1-9.2/1-9.2:1.2/ttyUSB2/tty/ttyUSB2'
    assert fnmatch.fnmatchcase(path,PATTERN)
    assert not fnmatch.fnmatchcase(path.replace('1-9.2','1-9.1'),PATTERN)
    assert not fnmatch.fnmatchcase(path.replace('1-9.2','1-9.20'),PATTERN)
    for seq,expected in [([True],1),([False,False,True],3),([],0)]:
        now=[0.0]; it=iter(seq)
        def sleep(n): now[0]+=n
        assert reconcile(lambda:next(it,False),lambda:now[0],sleep,8)==expected
    with tempfile.TemporaryDirectory() as d:
        m=Path(d)/'pending'; m.touch(); claim(m); assert not m.exists()
        m.touch(); assert m.exists() # second event remains for next invocation
        claim(m); claim(m)
    assert rules('/bin/touch').count('RUN+=')==4
    assert 'PathExists='+str(MARK) in path_text()
    assert 'WantedBy=multi-user.target' in unit_text()
    print('V74_OFFLINE_TEST=PASS (path isolation, bounded retry, event coalescing, boot units)')

def main():
    p=argparse.ArgumentParser(); g=p.add_mutually_exclusive_group(); g.add_argument('--worker',action='store_true'); g.add_argument('--selftest',action='store_true'); a=p.parse_args()
    if a.selftest: selftest();return 0
    if a.worker: return worker()
    with open('/run/sim7600-v74-install.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB); selftest(); install()
    return 0

if __name__=='__main__': raise SystemExit(main())
