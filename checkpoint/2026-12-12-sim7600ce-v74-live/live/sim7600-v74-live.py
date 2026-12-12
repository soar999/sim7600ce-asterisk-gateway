#!/usr/bin/python3.8
"""V74 Live alert installer: --selftest, --apply, --rollback. No dialplan changes."""
import ast, base64, hashlib, io, json, os, re, stat, subprocess, sys, tempfile, time, zipfile
from pathlib import Path
L=Path('/volume2/docker/asterisk/qdc507-16k-lab')
B=L.parent/'qdc507-current'; LIVE=L/'sim7600-v74-shadow-live'
SH=B/'v2/sim7600-v74-events'; INBOX=SH/'inbox'; ARCHIVE=LIVE/'archive'
Z=L/'sim7600-v74-shadow-activate-r3.zip'
SERVICE='sim7600-v74-call-shadow.service'; WATCH='sim7600-v74-call-shadow.path'; RETRY='sim7600-v74-call-live-retry.timer'
U=Path('/etc/systemd/system'); UNIT=U/SERVICE; RUNIT=U/RETRY
BACKUP=LIVE/'shadow-r4-service.before-live'; MANIFEST=LIVE/'v74-live-install.json'; WORKFILE=LIVE/'call-live-worker.py'
ZPIN='005c331c761f7481be8437e9ef2be07c360314ef18257e218ac97f4f4acb8109'
SPIN='8d678bd5efa9803a55713c3c90fcc5659713935bc0c13628495c39caeed0855e'
EPIN='4a05af3a1da1a33e99caf3b5ddacde8974ff2a28acf334e1ecc690c24cabbaa8'
DPIN='52e7981e24a8f82f5caaf8cacbe1b28e44bb7b0ab3a7ddab2d7f538b960c25b0'
Q=B/'v2/sms-queue'; LOCK=Path('/run/qdc507-sms-queue-tick.lock')
TICK=Path('/usr/local/sbin/qdc507-sms-tick.py'); CONSUMER=Path('/usr/local/sbin/qdc507-sms-queue-deliver-pinned.py')
COUNTER=Path('/run/sim7600-v74-live-retry-count')
WORKER=r'''
import os, stat, time, json, hashlib, fcntl, tempfile, re, subprocess, zipfile, io, sys
from pathlib import Path
L=Path('/volume2/docker/asterisk/qdc507-16k-lab')
LIVE=L/'sim7600-v74-shadow-live'; B=L.parent/'qdc507-current'
INBOX=B/'v2/sim7600-v74-events/inbox'; Q=B/'v2/sms-queue'
LOCK=Path('/run/qdc507-sms-queue-tick.lock')
Z=L/'sim7600-v74-shadow-activate-r3.zip'
ZPIN='005c331c761f7481be8437e9ef2be07c360314ef18257e218ac97f4f4acb8109'
EPIN='4a05af3a1da1a33e99caf3b5ddacde8974ff2a28acf334e1ecc690c24cabbaa8'
WATCH='sim7600-v74-call-shadow.path'; RETRY='sim7600-v74-call-live-retry.timer'
COUNTER=Path('/run/sim7600-v74-live-retry-count')
CUTOFF=__CUTOFF__
TICKPIN='__TICKPIN__'; CONSUMERPIN='__CONSUMERPIN__'
TICK=Path('/usr/local/sbin/qdc507-sms-tick.py'); CONSUMER=Path('/usr/local/sbin/qdc507-sms-queue-deliver-pinned.py')
FLAGS=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK
DIRFLAGS=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW

def need(v,m):
    if not v: raise RuntimeError(m)
def sha(b): return hashlib.sha256(b).hexdigest()
def say(s): print(s,flush=True)
def read(p,limit=2097152,root=False):
    fd=os.open(str(p),FLAGS)
    with os.fdopen(fd,'rb') as f:
        s=os.fstat(f.fileno()); need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_size<=limit,'UNSAFE_FILE')
        if root: need(s.st_uid==0 and not s.st_mode&0o022,'UNTRUSTED_ROOT_FILE')
        b=f.read(limit+1); need(len(b)<=limit,'FILE_TOO_BIG'); return b
def fsdir(p):
    fd=os.open(str(p),DIRFLAGS)
    try: os.fsync(fd)
    finally: os.close(fd)
def write(p,b,uid,gid,mode):
    fd,t=tempfile.mkstemp(prefix='.v74-live-',dir=str(p.parent))
    try:
        with os.fdopen(fd,'wb') as f:
            os.fchown(f.fileno(),uid,gid); os.fchmod(f.fileno(),mode)
            f.write(b); f.flush(); os.fsync(f.fileno())
        os.replace(t,p)
    finally:
        if os.path.lexists(t): os.unlink(t)
def ident(e): return 'cdm2-sim-'+sha((e['uid']+'|'+e['channel']).encode())[:32]
def fields(e):
    src=e['src']; stamp=time.strftime('%Y-%m-%d %H:%M:%S',time.localtime(e['start']))
    return dict(gw=b'SIM7600CE',src=src.encode(),conv=('6'+src if src.isdigit() else 'CDM2-SIM7600').encode(),body=('异常漏接来电提醒\n来电号码：'+src+'\n时间：'+stamp+'\n线路：SIM7600CE\n原因：无可用SIP注册联系人，来电未能转发至手机。').encode())
def exists(p): return os.path.lexists(p)
def lock_open(p):
    fd=os.open(str(p),os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK)
    s=os.fstat(fd)
    try: need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o077,'UNTRUSTED_SMS_LOCK')
    except BaseException: os.close(fd); raise
    return os.fdopen(fd,'r+')
def enqueue(e,queue,lockpath,deadline):
    key=ident(e); need(key==e['id'],'CDM2_ID_MISMATCH')
    f=fields(e)
    def same_body(b):
        # CDM2 uses log time, V74 uses call start; allow only that line to differ.
        x=b.split(b'\n'); y=f['body'].split(b'\n')
        return len(x)==len(y)==5 and x[:2]==y[:2] and x[3:]==y[3:] and bool(re.fullmatch('时间：\\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2}:\\d{2}',x[2].decode('utf-8',errors='replace')))
    with lock_open(lockpath) as lock:
        while True:
            try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB); break
            except BlockingIOError:
                need(time.monotonic()<deadline,'SMS_LOCK_BUSY'); time.sleep(.2)
        # Open both existing queue directories without following final symlinks.
        pd=os.open(str(queue/'pending'),DIRFLAGS)
        try:
            dd=os.open(str(queue/'delivered'),DIRFLAGS)
            try:
                p=Path('/proc/self/fd')/str(pd); d=Path('/proc/self/fd')/str(dd)/key
                owner=os.fstat(pd)
                if exists(d):
                    s=d.lstat(); need(stat.S_ISDIR(s.st_mode),'UNSAFE_DELIVERED_DIR')
                    marker=d/'multiv2.json'; need(exists(marker),'DELIVERED_ARCHIVE_INCOMPLETE')
                    try: state=json.loads(read(marker,1048576))
                    except Exception as ex: raise RuntimeError('DELIVERED_MARKER_INVALID') from ex
                    need(isinstance(state,dict) and state.get('version')==2,'DELIVERED_MARKER_VERSION')
                    # Timestamp from old CDM2 can differ; verify the identity fields.
                    for k in ('gw','src','conv'): need(read(d/k,8192)==f[k],'DELIVERED_ID_COLLISION')
                    need(same_body(read(d/'body',8192)),'DELIVERED_BODY_COLLISION')
                    return 'ALREADY_DELIVERED'
                paths={k:p/(key+'.'+k) for k in f}
                if exists(paths['body']):
                    for k in ('gw','src','conv'): need(read(paths[k],8192)==f[k],'PENDING_ID_COLLISION')
                    need(same_body(read(paths['body'],8192)),'PENDING_BODY_COLLISION')
                    os.fsync(pd)
                    return 'ALREADY_PENDING'
                # A prior interrupted producer may have left only sidecars.
                need(not exists(p/(key+'.multiv2.json')),'ORPHAN_DELIVERY_STATE')
                for k in ('gw','src','conv'):
                    if exists(paths[k]): need(read(paths[k],8192)==f[k],'PARTIAL_QUEUE_COLLISION')
                    else: write(paths[k],f[k],owner.st_uid,owner.st_gid,0o640)
                os.fsync(pd)
                write(paths['body'],f['body'],owner.st_uid,owner.st_gid,0o640)
                os.fsync(pd)
                for k in f: need(read(paths[k],8192)==f[k],'QUEUE_READBACK_FAILED')
                return 'ENQUEUED'
            finally: os.close(dd)
        finally: os.close(pd)
def policy_hook(validate,archive,queue,lockpath,cutoff,deadline,log=say):
    def hook(e,name,E):
        e=validate(e,name,E)
        dest=archive/name
        if exists(dest):
            # The original receiver will compare and consume the duplicate.
            # A historical Shadow archive is never replayed into SMS.
            return e
        if e['start']<cutoff:
            log('V74_LIVE_PRE_CUTOVER_ARCHIVE_ONLY='+e['id']); return e
        need(time.monotonic()<deadline,'BATCH_DEFERRED')
        try: result=enqueue(e,queue,lockpath,min(deadline,time.monotonic()+20))
        except Exception as ex:
            # R3 catches ValueError/TypeError/KeyError as invalid input. Queue
            # failures must instead escape so the inbox event is retained.
            raise RuntimeError('V74_QUEUE_DEFER_'+type(ex).__name__+' '+str(ex)[:100]) from ex
        log('V74_LIVE_'+result+'='+e['id'])
        return e
    return hook
def ctl(*a):
    r=subprocess.run(['systemctl']+list(a),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=12)
    need(r.returncode==0,'SYSTEMCTL_FAILED '+str(a)); return r.stdout.strip()
def count_read():
    if not exists(COUNTER): return 0
    v=read(COUNTER,32,True).decode().strip(); need(v.isdigit(),'RETRY_COUNTER_INVALID'); return int(v)
def retry_fail():
    # Only failures arm the timer; healthy idle path does not run periodically.
    ctl('--no-block','stop',WATCH)
    n=count_read()+1
    write(COUNTER,(str(n)+'\n').encode(),0,0,0o600)
    if n<=5:
        ctl('--no-block','restart',RETRY); say('V74_LIVE_RETRY_ARMED='+str(n))
    else:
        ctl('--no-block','stop',RETRY); say('V74_LIVE_RETRY_EXHAUSTED=1 INBOX_RETAINED=1')
def retry_ok():
    if exists(COUNTER):
        read(COUNTER,32,True)
        ctl('--no-block','stop',RETRY)
        ctl('--no-block','start',WATCH)
        COUNTER.unlink()
        say('V74_LIVE_RETRY_RECOVERED=1')
def process():
    need(os.geteuid()==0,'ROOT_REQUIRED')
    need(sha(read(TICK,2097152,True))==TICKPIN and sha(read(CONSUMER,2097152,True))==CONSUMERPIN,'SMS_CONSUMER_PIN_DRIFT')
    raw=read(Z); need(sha(raw)==ZPIN,'WORKER_PACKAGE_PIN_DRIFT')
    with zipfile.ZipFile(io.BytesIO(raw)) as z: source=z.read('activate.py'); emitter=z.read('call-event.py')
    need(sha(emitter)==EPIN,'EMITTER_PIN_DRIFT')
    ld=os.open(str(LIVE),DIRFLAGS)
    try:
        ad=os.open('archive',DIRFLAGS,dir_fd=ld)
        try:
            for fd in (ld,ad):
                s=os.fstat(fd); need(s.st_uid==0 and s.st_gid==0 and stat.S_IMODE(s.st_mode)==0o700,'PRIVATE_DIRECTORY_DRIFT')
            ind=os.open(str(INBOX),DIRFLAGS)
            try:
                s=os.fstat(ind); need(s.st_uid==0 and s.st_gid==1000 and stat.S_IMODE(s.st_mode)==0o770,'INBOX_PERMISSIONS')
                N={'__name__':'v74_verified_worker','__file__':str(LIVE/'activate.py')}
                E={'__name__':'v74_verified_emitter','__file__':str(LIVE/'call-event.py')}
                exec(compile(source,N['__file__'],'exec'),N); exec(compile(emitter,E['__file__'],'exec'),E)
                # Keep the tested R3 receiver, validation, atomic archive and unlink.
                # Only add queue commit immediately after successful validation.
                os.fchdir(ad)
                N['validate']=policy_hook(N['validate'],Path('.'),Q,LOCK,CUTOFF,time.monotonic()+40)
                N['receive']('/proc/self/fd/'+str(ind)+'/.',Path('.'),E,1000)
                say('V74_LIVE_WORKER=PASS')
            finally: os.close(ind)
        finally: os.close(ad)
    finally: os.close(ld)
def main():
    try: process(); retry_ok()
    except Exception as ex:
        say('V74_LIVE_DEFER='+type(ex).__name__+' '+str(ex)[:120])
        retry_fail(); raise
if __name__=='__main__': main()
'''

def need(v,m):
    if not v: raise RuntimeError(m)
def sha(b): return hashlib.sha256(b).hexdigest()
def log(s): print(s,flush=True)
def run(*a,timeout=90):
    r=subprocess.run(list(map(str,a)),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=timeout)
    need(r.returncode==0,'COMMAND_FAILED '+str(a[:4])+' '+r.stderr[-300:]); return r.stdout.strip()
def state(u):
    return subprocess.run(['systemctl','is-active',u],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=15).stdout.strip()
def safe_read(p,root=True,limit=2097152):
    fd=os.open(str(p),os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        s=os.fstat(f.fileno()); need(stat.S_ISREG(s.st_mode) and s.st_nlink==1 and s.st_size<=limit,'UNSAFE_FILE '+str(p))
        if root: need(s.st_uid==0 and not s.st_mode&0o022,'UNTRUSTED_FILE '+str(p))
        b=f.read(limit+1); need(len(b)<=limit,'FILE_TOO_BIG'); return b
def fsdir(p):
    fd=os.open(str(p),os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)
def atomic(p,data,mode):
    fd,t=tempfile.mkstemp(prefix='.v74-live-',dir=str(p.parent))
    try:
        with os.fdopen(fd,'wb') as f:
            os.fchown(f.fileno(),0,0); os.fchmod(f.fileno(),mode); f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(t,p); fsdir(p.parent); need(safe_read(p)==data,'WRITE_READBACK '+str(p))
    finally:
        if os.path.lexists(t): os.unlink(t)
def create(p,data):
    fd=os.open(str(p),os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f: f.write(data); f.flush(); os.fsync(f.fileno())
    fsdir(p.parent)
def dirs():
    for p,mode,gid in ((LIVE,0o700,0),(ARCHIVE,0o700,0),(INBOX,0o770,1000)):
        s=p.lstat(); need(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and s.st_gid==gid and stat.S_IMODE(s.st_mode)==mode,'DIRECTORY_DRIFT '+str(p))
    for p in (LIVE,ARCHIVE):
        r=subprocess.run(['/usr/syno/bin/synoacltool','-get',str(p)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=10)
        need(bool(re.fullmatch(r"(?:\(synoacltool\.c,\s*\d+\)\s*)?It's Linux mode",(r.stdout+r.stderr).strip())),'PRIVATE_ACL_DRIFT '+str(p))
def package():
    raw=safe_read(Z,False); need(sha(raw)==ZPIN,'R3_PACKAGE_DRIFT')
    with zipfile.ZipFile(io.BytesIO(raw)) as z: source=z.read('activate.py'); emitter=z.read('call-event.py')
    need(sha(emitter)==EPIN,'EMITTER_PIN_DRIFT')
    E={'__name__':'verified_emitter','__file__':str(LIVE/'call-event.py')}
    N={'__name__':'verified_activation','__file__':str(LIVE/'activate.py')}
    exec(compile(emitter,E['__file__'],'exec'),E); exec(compile(source,N['__file__'],'exec'),N)
    need(safe_read(SH/'call-event.py')==emitter,'AGI_SOURCE_DRIFT')
    return N,E

def check_pins(N):
    conf=safe_read(N['CONF'],False); p=safe_read(N['PORTS']); r=safe_read(N['RT'])
    need(sha(conf)==DPIN and N['NEW']==DPIN,'DIALPLAN_DRIFT')
    need(N['literal'](p,'CURRENT_CONFIG')['/etc/asterisk/extensions.conf']==DPIN,'RECOVERY_DIALPLAN_PIN_DRIFT')
    need(N['literal'](r,'BUNDLE_PINS')['nas_ports.py']==sha(p),'RECOVERY_RUNTIME_PIN_DRIFT')
    need(N['hash_live'](N['Q'],'/etc/asterisk/extensions.conf')==DPIN,'CONTAINER_DIALPLAN_DRIFT')
    need(N['hash_live'](N['S'],'/usr/lib/asterisk/modules/chan_quectel.so')==N['DRIVER'],'DRIVER_DRIFT')
    return (sha(conf),sha(p),sha(r))
def sms_pins():
    t=safe_read(TICK); c=safe_read(CONSUMER)
    tree=ast.parse(t); ast.parse(c)
    vals=[ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(x,ast.Name) and x.id=='PIN' for x in n.targets)]
    need(vals==[sha(c)],'SMS_TICK_CONSUMER_PIN_MISMATCH')
    need(str(CONSUMER).encode() in t and str(LOCK).encode() in t and b'fcntl.flock' in t,'SMS_TICK_INTERFACE_DRIFT')
    need(b'multiv2.json' in c and b'NO_UNEXPIRED_CONTACTS_PENDING_RETAINED' in c and b'ARCHIVED_PROTOCOL_HANDOFF' in c and b'PENDING_RETAINED' in c and b'atomic_json' in c,'NOT_MULTICONTACT_V2')
    for p in (Q,Q/'pending',Q/'delivered'):
        need(stat.S_ISDIR(p.lstat().st_mode),'SMS_QUEUE_DIR_DRIFT')
    s=LOCK.lstat(); need(stat.S_ISREG(s.st_mode) and s.st_uid==0 and s.st_nlink==1 and not s.st_mode&0o077,'SMS_LOCK_DRIFT')
    need(state('qdc507-sms-tick.timer')=='active','SMS_TIMER_NOT_ACTIVE')
    effective=run('systemctl','show','qdc507-sms-tick.service','-p','ExecStart')
    need(str(TICK) in effective,'SMS_EFFECTIVE_EXECSTART_DRIFT')
    return sha(t),sha(c)
def build(cutoff,tp,cp):
    w=WORKER.replace('__CUTOFF__',str(cutoff)).replace('__TICKPIN__',tp).replace('__CONSUMERPIN__',cp)
    compile(w,'v74-live-worker','exec')
    # Keep systemd 219's ExecStart short; verify bytes before executing them.
    loader = """import os,stat,hashlib,subprocess
try:
    fd=os.open(%r,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        st=os.fstat(f.fileno()); b=f.read(65537)
        if not (stat.S_ISREG(st.st_mode) and st.st_uid==0 and st.st_gid==0 and st.st_nlink==1 and stat.S_IMODE(st.st_mode)==0o500 and len(b)<=65536 and hashlib.sha256(b).hexdigest()==%r): raise RuntimeError('LIVE_WORKER_PIN_DRIFT')
    code=compile(b,%r,'exec')
except Exception:
    print('V74_LIVE_LOADER_FAILED_INBOX_RETAINED=1',flush=True)
    subprocess.run(['systemctl','--no-block','stop',%r,%r],timeout=12)
    raise
exec(code,globals())
""" % (str(WORKFILE),sha(w.encode()),str(WORKFILE),WATCH,RETRY)
    compile(loader,'v74-live-loader','exec')
    enc=base64.b64encode(loader.encode()).decode()
    unit=('[Unit]\nDescription=SIM7600 V74 live alert queue\n[Service]\nType=oneshot\nUser=root\nUMask=0077\nTimeoutStartSec=100\nExecStart=/usr/bin/python3.8 -I -B -c "import base64;exec(base64.b64decode(\''+enc+'\'))"\n').encode()
    timer=('[Unit]\nDescription=SIM7600 V74 deferred event retry (armed on error only)\n[Timer]\nOnActiveSec=30s\nAccuracySec=1s\nUnit='+SERVICE+'\n').encode()
    return w,unit,timer

def selftest(N=None,E=None):
    import fcntl
    w,_,_=build(100,'0'*64,'1'*64); W={'__name__':'test_worker'}; exec(compile(w,'test_worker','exec'),W)
    if E is not None:
        e=E['event']('SIM7600CE','1','0','','','100.1','PJSIP/test','10086','100')
        need(isinstance(e,dict) and W['ident'](e)==e['id'],'V74_CDM2_ID_MISMATCH')
        for a in [('SIM7600CE','1','1','',''),('SIM7600CE','1','0','ANSWER',''),('SIM7600CE','1','0','','0'),('SIM7600CE','0','0','',''),('QDC507','1','0','','')]:
            need(not E['event'](*a,'100.1','PJSIP/test','10086','100'),'POLICY_REGRESSION')
        validate=N['validate']
    else:
        e=dict(uid='100.1',channel='PJSIP/test',gw='SIM7600CE',src='10086',start=100,reason='NO_CONTACT',status='',answered='0',ring_ms=''); e['id']=W['ident'](e)
        validate=lambda e,n,E:e
    with tempfile.TemporaryDirectory(prefix='v74-live-test-') as t:
        p=Path(t); q=p/'q'; q.mkdir(); (q/'pending').mkdir(); (q/'delivered').mkdir(); a=p/'archive'; a.mkdir(); lock=p/'lock'; lock.touch(mode=0o600)
        key=e['id']; name=key+'.json'; deadline=lambda:time.monotonic()+2
        hook=lambda cutoff:W['policy_hook'](validate,a,q,lock,cutoff,deadline(),lambda s:None)
        need(hook(101)(e,name,E)==e and not list((q/'pending').iterdir()),'HISTORICAL_REPLAY')
        (a/name).write_text(json.dumps(e)); hook(100)(e,name,E); need(not list((q/'pending').iterdir()),'SHADOW_REPLAY'); (a/name).unlink()
        with lock.open('r+') as f:
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            try: W['enqueue'](e,q,lock,time.monotonic()+.1)
            except RuntimeError as ex: need('SMS_LOCK_BUSY' in str(ex),'LOCK_TEST_WRONG_ERROR')
            else: raise RuntimeError('LOCK_NOT_RESPECTED')
        need(not list((q/'pending').iterdir()),'LOCK_TEST_WROTE_QUEUE')
        # Simulate producer crash after writing a sidecar.
        (q/'pending'/(key+'.gw')).write_bytes(b'SIM7600CE')
        need(hook(100)(e,name,E)==e,'HOOK_FAILED')
        f=W['fields'](e); paths={k:q/'pending'/(key+'.'+k) for k in f}
        need(all(paths[k].read_bytes()==f[k] for k in f),'BODY_OR_FIELDS_MISMATCH')
        before=paths['body'].stat().st_ino
        need(W['enqueue'](e,q,lock,deadline())=='ALREADY_PENDING' and paths['body'].stat().st_ino==before,'PENDING_DEDUP_FAILED')
        d=q/'delivered'/key; d.mkdir()
        for k in f: paths[k].rename(d/k)
        try: W['enqueue'](e,q,lock,deadline())
        except RuntimeError as ex: need('DELIVERED_ARCHIVE_INCOMPLETE' in str(ex),'INCOMPLETE_TEST_WRONG_ERROR')
        else: raise RuntimeError('INCOMPLETE_ARCHIVE_ACCEPTED')
        (d/'multiv2.json').write_text('{"version":2}')
        need(W['enqueue'](e,q,lock,deadline())=='ALREADY_DELIVERED','DELIVERED_DEDUP_FAILED')
        need(not list((q/'pending').iterdir()),'DELIVERED_REQUEUED')
        if N is not None:
            # R3 receiver integration with original emitter and isolated queue.
            i=p/'inbox'; i.mkdir(); os.chown(i,0,os.geteuid()); i.chmod(0o770)
            e2=E['event']('SIM7600CE','1','0','','','100.2','PJSIP/test','10086','100')
            n2=e2['id']+'.json'; old=N['validate']; N['validate']=W['policy_hook'](old,a,q,lock,100,deadline(),lambda s:None)
            E['publish'](i,e2)
            try:
                with lock.open('r+') as f:
                    fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    N['validate']=W['policy_hook'](old,a,q,lock,100,time.monotonic()+.1,lambda s:None)
                    try: N['receive'](i,a,E,os.geteuid())
                    except RuntimeError: pass
                    else: raise RuntimeError('LOCK_FAILURE_CONSUMED_EVENT')
                need((i/n2).is_file() and not (a/n2).exists(),'EVENT_LOST_ON_LOCK_FAILURE')
                N['validate']=W['policy_hook'](old,a,q,lock,100,deadline(),lambda s:None)
                N['receive'](i,a,E,os.geteuid()); need(not (i/n2).exists() and json.loads((a/n2).read_text())==e2,'RECEIVER_RETRY_FAILED')
                need((q/'pending'/(e2['id']+'.body')).is_file(),'RECEIVER_QUEUE_MISSING')
                E['publish'](i,e2); N['receive'](i,a,E,os.geteuid()); need(not (i/n2).exists(),'RECEIVER_DUPLICATE_NOT_CONSUMED')
            finally: N['validate']=old
        calls=[]; W['COUNTER']=p/'retry-count'; W['ctl']=lambda *args:calls.append(args)
        for j in range(5): W['retry_fail']()
        need(sum(x==('--no-block','restart',RETRY) for x in calls)==5,'RETRY_COUNT_MISMATCH')
        W['retry_fail'](); need(calls[-1]==('--no-block','stop',RETRY),'RETRY_NOT_BOUNDED')
        W['retry_ok'](); need(not W['COUNTER'].exists() and calls[-1]==('--no-block','start',WATCH),'RETRY_RECOVERY_FAILED')
    log('V74_LIVE_QUEUE_POLICY_DEDUP_SELFTEST=PASS')
    if N is not None: log('V74_REAL_R3_RECEIVER_ISOLATED_RETRY=PASS')
    log('PRODUCTION_SMS_WRITES=0 (selftest)')

def quiet():
    run('systemctl','stop',WATCH)
    if state(RETRY) in ('active','activating'): run('systemctl','stop',RETRY)
    end=time.monotonic()+110
    while state(SERVICE) in ('active','activating','deactivating','reloading'):
        need(time.monotonic()<end,'WORKER_STILL_RUNNING'); time.sleep(.25)
    # In case an exiting failure worker armed a retry after first stop.
    if state(RETRY) in ('active','activating'): run('systemctl','stop',RETRY)
    run('systemctl','stop',WATCH)

def preflight():
    need(os.geteuid()==0,'ROOT_REQUIRED'); dirs()
    N,E=package(); pins=check_pins(N); tp,cp=sms_pins()
    need(state('sim7600-cdm2.timer')=='inactive' and state('sim7600-cdm2.service')=='inactive','CDM2_NOT_STOPPED')
    need(state('sim7600-v74-usb-sync.path')=='active','USB_PATH_INACTIVE')
    need(run('docker','exec',N['Q'],'asterisk','-rx','database get missedcall mode').strip()=='Value: live','MISSEDCALL_MODE_NOT_LIVE')
    identities={n:N['identity'](n) for n in (N['Q'],N['S'])}
    for n in identities: need(N['idle'](n),'CALL_ACTIVE '+n)
    log('SMS_TICK_SHA256='+tp); log('SMS_CONSUMER_SHA256='+cp)
    log('V74_PRODUCTION_PREFLIGHT=PASS')
    return N,E,pins,tp,cp,identities

def apply():
    N,E,pins,tp,cp,ids=preflight(); selftest(N,E)
    old=safe_read(UNIT); need(sha(old)==SPIN,'SHADOW_SERVICE_PIN_DRIFT')
    need(state(WATCH)=='active' and state(SERVICE)=='inactive','SHADOW_STATE_DRIFT')
    need(not any(INBOX.iterdir()),'PENDING_SHADOW_EVENTS')
    need(not any(os.path.lexists(x) for x in (RUNIT,BACKUP,MANIFEST,COUNTER,WORKFILE)),'LIVE_ARTIFACT_ALREADY_EXISTS')
    # Verify the effective unit is the expected file, not a drop-in.
    for u in (SERVICE,WATCH):
        need(run('systemctl','show',u,'-p','FragmentPath')=='FragmentPath='+str(U/u),'UNIT_FRAGMENT_DRIFT')
        need(run('systemctl','show',u,'-p','DropInPaths')=='DropInPaths=','UNIT_OVERRIDE_PRESENT')
    expected=('[Unit]\nDescription=SIM7600 V74 event path\n[Path]\nPathExistsGlob='+str(INBOX/'*.json')+'\nUnit='+SERVICE+'\n[Install]\nWantedBy=multi-user.target\n').encode()
    need(safe_read(U/WATCH)==expected,'WATCH_UNIT_DRIFT')
    cutoff=int(time.time()); w,new,timer=build(cutoff,tp,cp)
    manifest=dict(shadow=SPIN,live=sha(new),retry=sha(timer),worker=sha(w.encode()),cutoff=cutoff,tick=tp,consumer=cp)
    stopped=False; committed=False; live_installed=False; made=[]
    try:
        stopped=True; quiet(); need(not any(INBOX.iterdir()),'EVENT_ARRIVED_DURING_SWITCH')
        need(all(N['idle'](n) for n in ids),'CALL_STARTED_DURING_SWITCH')
        need(check_pins(N)==pins and sms_pins()==(tp,cp),'PRODUCTION_DRIFT')
        create(BACKUP,old); made.append(BACKUP)
        create(MANIFEST,(json.dumps(manifest,sort_keys=True)+'\n').encode()); made.append(MANIFEST)
        atomic(WORKFILE,w.encode(),0o500); made.append(WORKFILE)
        atomic(RUNIT,timer,0o644); made.append(RUNIT)
        atomic(UNIT,new,0o644); live_installed=True
        run('systemctl','daemon-reload')
        need(run('systemctl','show',RETRY,'-p','LoadState')=='LoadState=loaded','RETRY_TIMER_NOT_LOADED')
        need(run('systemctl','show',RETRY,'-p','DropInPaths')=='DropInPaths=','RETRY_OVERRIDE_PRESENT')
        need(state(RETRY) in ('inactive','unknown'),'RETRY_UNEXPECTED_ACTIVE')
        # No synthetic production messages. If a genuine new call arrives after
        # cutoff during switch, processing it is authorized by --apply.
        run('systemctl','start',SERVICE)
        need(run('systemctl','show',SERVICE,'-p','Result')=='Result=success','LIVE_WORKER_START_FAILED')
        run('systemctl','start',WATCH)
        need(state(WATCH)=='active','PATH_NOT_ACTIVE')
        need(check_pins(N)==pins and sms_pins()==(tp,cp),'FINAL_PRODUCTION_DRIFT')
        need(all(N['identity'](n)==v for n,v in ids.items()),'CONTAINER_IDENTITY_CHANGED')
        need(state('sim7600-cdm2.timer')=='inactive' and state('sim7600-v74-usb-sync.path')=='active','SERVICE_DRIFT')
        committed=True
    finally:
        if not committed and stopped:
            log('V74_LIVE_ACTIVATION_ABORTED=1')
            # Do not roll back or delete any SMS that may already be committed.
            quiet()
            if (live_installed or sha(safe_read(UNIT))==sha(new)) and any(INBOX.iterdir()):
                # Never downgrade pending Live events into silent Shadow events.
                # Retain the installed unit and the inbox for explicit recovery.
                log('V74_LIVE_PENDING_RETAINED=1 AUTO_ROLLBACK_DEFERRED=1')
                log('LIVE_WATCH_AND_RETRY_STOPPED=1 CHECK_JOURNAL_BEFORE_RESUME=1')
            else:
                if safe_read(UNIT)!=old: atomic(UNIT,old,0o644)
                for p in reversed(made):
                    if os.path.lexists(p): p.unlink(); fsdir(p.parent)
                if os.path.lexists(COUNTER): safe_read(COUNTER); COUNTER.unlink()
                run('systemctl','daemon-reload'); run('systemctl','start',WATCH)
                log('V74_SHADOW_UNIT_RESTORED=1')
    log('V74_LIVE_WORKER_SHA256='+sha(w.encode())); log('V74_LIVE_UNIT_SHA256='+sha(new)); log('V74_LIVE_CUTOFF='+str(cutoff))
    log('V74_LIVE_ACTIVATION=PASS'); log('CDM2_STOPPED=1 CONTAINERS_NOT_RESTARTED=1 DIALPLAN_UNCHANGED=1')
    log('NO_SYNTHETIC_PRODUCTION_SMS=1 REAL_NO_CONTACT_TEST_PENDING=1')

def rollback():
    need(os.geteuid()==0,'ROOT_REQUIRED'); dirs()
    old=safe_read(BACKUP); m=json.loads(safe_read(MANIFEST))
    need(sha(old)==SPIN and m['shadow']==SPIN,'BACKUP_DRIFT')
    need(sha(safe_read(UNIT))==m['live'] and sha(safe_read(RUNIT))==m['retry'] and sha(safe_read(WORKFILE))==m['worker'],'LIVE_UNIT_DRIFT')
    # Refuse to downgrade with unprocessed live events; they must not silently
    # become Shadow-only archives. Already queued SMS are not recalled.
    quiet()
    if any(INBOX.iterdir()):
        run('systemctl','start',WATCH); raise RuntimeError('ROLLBACK_REFUSED_PENDING_EVENTS')
    atomic(UNIT,old,0o644); RUNIT.unlink(); fsdir(U)
    if os.path.lexists(COUNTER): safe_read(COUNTER); COUNTER.unlink()
    run('systemctl','daemon-reload'); run('systemctl','start',WATCH)
    need(state(WATCH)=='active' and sha(safe_read(UNIT))==SPIN,'ROLLBACK_READBACK')
    # Retain install metadata and backup for investigation; no re-apply by default.
    log('V74_SHADOW_ROLLBACK=PASS ALREADY_QUEUED_SMS_RETAINED=1')

if __name__=='__main__':
    if sys.argv[1:]==['--selftest']:
        if Z.exists(): N,E=package(); selftest(N,E)
        else: selftest()
    elif sys.argv[1:]==['--apply']: apply()
    elif sys.argv[1:]==['--rollback']: rollback()
    else: raise SystemExit('use --selftest, --apply or --rollback')
