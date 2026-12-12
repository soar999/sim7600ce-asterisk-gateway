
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
CUTOFF=1797078862
TICKPIN='5eab3ad8e3ae378d5299e570d04aa2464ec20ac58ee5a89503a5b1125ad7ce05'; CONSUMERPIN='7ace9f56b2322ca2a80f35540af17ecdbd4194eb0d99c6867f42e48d0878d6a7'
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
