#!/usr/bin/python3.8
"""V74 shadow activation. No production SMS writes; no container restart.
Requires exact passed Asterisk candidate and existing QDC recovery source pins.
"""
import ast, errno, hashlib, json, os, re, runpy, secrets, stat, subprocess, sys, tempfile, time
from pathlib import Path
L=Path('/volume2/docker/asterisk/qdc507-16k-lab'); B=L.parent/'qdc507-current'
D=Path(__file__).resolve().parent; LIVE=L/'sim7600-v74-shadow-live'
SH=B/'v2/sim7600-v74-events'; INBOX=SH/'inbox'
Q='qdc507-hardware'; S='sim7600ce-asterisk'; PY='/usr/bin/python3.8'
RT=L/'qdc507-v44-runtime.py'; ROOT=L/'qdc507-hot-recovery-v1'; PORTS=ROOT/'nas_ports.py'; CONF=B/'v0/extensions.conf'
TEST=L/'sim7600-v74-hangup-EXAMPLE'; BASE=L/'sim7600-v74-call-prestage-EXAMPLE'
PIN='70f4315aeecaf0c670d2a5710060219b54c7f53871b53da67daf79119489ccdc'
NEW='52e7981e24a8f82f5caaf8cacbe1b28e44bb7b0ab3a7ddab2d7f538b960c25b0'
RPIN='955dc291c568dddda3937b292a67e18edb8452c5c1ea1e83ddfceb9a1480668e'; PPIN='1cc38bf6c03fc84f774dd18f6419ba220e7abb198f4e2f785f75a8289f36cc51'
EPIN='4a05af3a1da1a33e99caf3b5ddacde8974ff2a28acf334e1ecc690c24cabbaa8'; DRIVER='86f15a15ac42d0031b19d937b8292bb2991b0b857604f46390dc95df9d7318ed'
UNIT='sim7600-v74-call-shadow'; UNITS=Path('/etc/systemd/system'); SERVICE=UNIT+'.service'; WATCH=UNIT+'.path'

def need(v,m):
    if not v:raise RuntimeError(m)
def sha(b):return hashlib.sha256(b).hexdigest()
def say(s):print(s,flush=True)
def run(*a,timeout=30):
    p=subprocess.run(list(map(str,a)),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=timeout)
    need(p.returncode==0,'COMMAND_FAILED '+str(a[:4])+' '+p.stderr[-400:]);return p.stdout.strip()
def read(p,h=None):
    fd=os.open(str(p),os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        s=os.fstat(f.fileno())
        need(stat.S_ISREG(s.st_mode) and s.st_nlink==1,'UNTRUSTED_TYPE_OR_LINK '+str(p))
        if p!=CONF:
            need(s.st_uid==0 and not s.st_mode&0o022,'UNTRUSTED_OWNER_MODE '+str(p))
        b=f.read()
    actual=sha(b)
    if p==CONF:
        # This is existing data, not executable recovery code. Allow only exact old/new content.
        need(actual in (PIN,NEW),'UNTRUSTED_CONF_CONTENT '+actual)
    need(h is None or actual==h,'PIN_DRIFT '+str(p)+' actual='+actual);return b
def fsdir(p):
    fd=os.open(str(p),os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
def create(p,b,mode=0o600):
    fd=os.open(str(p),os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,'wb') as f:os.fchmod(f.fileno(),mode);f.write(b);f.flush();os.fsync(f.fileno())
    fsdir(p.parent)
def meta(p):
    s=p.lstat()
    need(stat.S_ISREG(s.st_mode) and s.st_nlink==1,'UNTRUSTED_METADATA '+str(p))
    attrs={k:os.getxattr(p,k,follow_symlinks=False) for k in os.listxattr(p,follow_symlinks=False)}
    return (s.st_uid,s.st_gid,stat.S_IMODE(s.st_mode),attrs)
def acl(p):
    # Synology ACL can have semantics beyond Unix mode. Fail closed if a readable ACL changes.
    import shutil
    tool=shutil.which('synoacltool')
    if not tool:return None
    r=subprocess.run([tool,'-get',str(p)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=10)
    if r.returncode!=0:
        # DSM reports ordinary Linux-mode files as a nonzero exit. Accept only
        # that exact diagnostic, not arbitrary ACL errors or mixed diagnostics.
        lines=[x.strip() for x in (r.stdout+'\n'+r.stderr).splitlines() if x.strip()]
        if len(lines)==1 and re.fullmatch(r"(?:\(synoacltool\.c,\s*\d+\)\s*)?It's Linux mode",lines[0]):
            return ('linux-mode',)
        raise RuntimeError('SYNO_ACL_READ_FAILED '+str(p)+' '+(r.stderr or r.stdout)[-160:])
    return ('synology-acl',r.stdout.strip())
def stage(p,old,new,commit):
    need(read(p)==old,'LIVE_CHANGED '+str(p));s=p.lstat();m=meta(p)
    a=acl(p) if p==CONF else None
    fd,t=tempfile.mkstemp(prefix='.'+p.name+'.v74-',dir=str(p.parent));t=Path(t)
    try:
        with os.fdopen(fd,'wb') as f:
            os.fchown(f.fileno(),m[0],m[1]);os.fchmod(f.fileno(),m[2]);f.write(new);f.flush()
            # Preserve all visible extended attributes, including POSIX ACL if present.
            for k in os.listxattr(t,follow_symlinks=False):
                if k not in m[3]:os.removexattr(t,k,follow_symlinks=False)
            for k,v in m[3].items():
                if k not in os.listxattr(t,follow_symlinks=False) or os.getxattr(t,k,follow_symlinks=False)!=v:
                    os.setxattr(t,k,v,follow_symlinks=False)
            os.fsync(f.fileno())
        need(meta(t)==m,'METADATA_COPY_MISMATCH '+str(p))
        if p==CONF:need(acl(t)==a,'SYNO_ACL_COPY_MISMATCH '+str(p))
        now=p.lstat();need((now.st_dev,now.st_ino)==(s.st_dev,s.st_ino) and read(p)==old and meta(p)==m,'LIVE_CHANGED '+str(p))
        if p==CONF:need(acl(p)==a,'SYNO_ACL_CHANGED '+str(p))
        if commit:
            os.replace(t,p);fsdir(p.parent)
            need(read(p)==new and meta(p)==m,'READBACK '+str(p))
            if p==CONF:need(acl(p)==a,'SYNO_ACL_READBACK '+str(p))
    finally:
        if os.path.lexists(t):t.unlink()
def replace(p,old,new):stage(p,old,new,True)
def literal(b,name):
    a=[ast.literal_eval(x.value) for x in ast.parse(b).body if isinstance(x,ast.Assign) and any(isinstance(t,ast.Name) and t.id==name for t in x.targets)]
    need(len(a)==1,'BAD_LITERAL_'+name);return a[0]
def once(b,a,c):
    need(b.count(a)==1,'ANCHOR_NOT_UNIQUE');return b.replace(a,c)
def repin(conf,p,r):
    a=literal(p,'CURRENT_CONFIG');b=literal(r,'BUNDLE_PINS');need(a['/etc/asterisk/extensions.conf']==PIN and b['nas_ports.py']==PPIN,'OLD_PIN_CHAIN')
    np=once(p,PIN.encode(),sha(conf).encode());nr=once(r,PPIN.encode(),sha(np).encode())
    a['/etc/asterisk/extensions.conf']=sha(conf);b['nas_ports.py']=sha(np)
    need(literal(np,'CURRENT_CONFIG')==a and literal(nr,'BUNDLE_PINS')==b,'PIN_SCOPE');compile(np,'nas_ports.py','exec');compile(nr,'runtime.py','exec');return np,nr

def identity(n):
    j=json.loads(run('docker','inspect',n))[0];need(j['State']['Running'] and (j['State'].get('Health') or {}).get('Status')=='healthy','CONTAINER_UNHEALTHY_'+n)
    return j['Id'],j['State']['StartedAt'],j['State']['Pid'],j['RestartCount']
def cli(n,cmd):return run('docker','exec',n,'asterisk','-rx',cmd)
def hash_live(n,path):return run('docker','exec',n,'sha256sum',path).split()[0]
def idle(n):
    t=cli(n,'core show channels count');return bool(re.search(r'^\s*0 active channels\s*$',t,re.M) and re.search(r'^\s*0 active calls\s*$',t,re.M))
def api():
    read(D/'call-event.py',EPIN);return runpy.run_path(str(D/'call-event.py'))
def validate(e,name,E):
    if not isinstance(e,dict) or set(e)!={'id','gw','uid','channel','src','start','reason','status','answered','ring_ms'}:raise ValueError('EVENT_FIELDS')
    if type(e['start']) is not int or not all(isinstance(v,str) for k,v in e.items() if k!='start'):raise ValueError('EVENT_TYPES')
    if e['reason']!='NO_CONTACT' or len(e['status'])>32:raise ValueError('EVENT_REASON')
    n=E['event'](e['gw'],'1',e['answered'],e['status'],e['ring_ms'],e['uid'],e['channel'],e['src'],str(e['start']))
    if n!=e or name!=e['id']+'.json':raise ValueError('EVENT_POLICY')
    return e

def receive(inbox,archive,E,uid):
    # No container-owned code is imported. Only bounded regular files are read.
    fd=os.open(str(inbox),os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        st=os.fstat(fd);need(st.st_uid==0 and st.st_gid==uid and stat.S_IMODE(st.st_mode)==0o770,'INBOX_PERMISSIONS')
        for name in sorted(os.listdir(fd)):
            if not name.endswith('.json'):continue
            try:
                if not re.fullmatch(r'cdm2-sim-[a-f0-9]{32}\.json',name):raise ValueError('EVENT_FILENAME')
                try:f=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
                except FileNotFoundError:continue
                except OSError as ex:
                    if ex.errno==errno.ELOOP:raise ValueError('SYMLINK')
                    raise
                with os.fdopen(f,'rb') as stream:
                    s=os.fstat(stream.fileno())
                    if not stat.S_ISREG(s.st_mode) or s.st_uid!=uid or s.st_size>8192:raise ValueError('EVENT_FILE')
                    raw=stream.read(8193)
                if len(raw)>8192:raise ValueError('EVENT_TOO_BIG')
                e=validate(json.loads(raw),name,E);dest=archive/name
                if os.path.lexists(dest):
                    if json.loads(read(dest))!=e:raise ValueError('EVENT_COLLISION')
                else:
                    # Atomic archive creation. A crash cannot leave a partial final JSON.
                    t=archive/('.new-'+secrets.token_hex(16));create(t,(json.dumps(e,sort_keys=True)+'\n').encode())
                    try:os.replace(t,dest);fsdir(archive)
                    finally:
                        if os.path.lexists(t):t.unlink();fsdir(archive)
                say('V74_SHADOW_EVENT_ACCEPTED='+e['id'])
            except (ValueError,UnicodeError,TypeError,KeyError) as ex:
                # No untrusted inode is moved into root storage. Only record the rejection.
                say('V74_SHADOW_REJECTED='+type(ex).__name__)
            try:os.unlink(name,dir_fd=fd);os.fsync(fd)
            except FileNotFoundError:pass
    finally:os.close(fd)

def worker():
    need(os.geteuid()==0 and D==LIVE,'WORKER_LOCATION');need(LIVE.lstat().st_uid==0 and stat.S_IMODE(LIVE.lstat().st_mode)==0o700,'LIVE_DIRECTORY')
    receive(INBOX,LIVE/'archive',api(),1000)

def check_candidate():
    old=read(CONF,PIN);need(read(BASE/'original.private.conf',PIN)==old,'PRESTAGE_ORIGINAL_DRIFT')
    new=read(TEST/'candidate.private.conf',NEW)
    need(b'/var/spool/asterisk/sim7600-v74-events/inbox' in new,'INBOX_PATH_DRIFT')
    prop=read(BASE/'candidate.NOT-INSTALLABLE.conf')
    prop=once(prop,b'@V74_AGI_PATH@',b'/var/spool/asterisk/sim7600-v74-events/call-event.py')
    prop=once(prop,b'@V74_SPOOL_PATH@',b'/var/spool/asterisk/sim7600-v74-events/inbox')
    anchor=b' same => n,AGI(/var/spool/asterisk/sim7600-v74-events/call-event.py,'
    prop=once(prop,anchor,b' same => n,Set(AGISIGHUP=no)\n same => n,Set(AGIEXITONHANGUP=no)\n'+anchor)
    need(prop==new,'TESTED_CANDIDATE_DRIFT')
    # Verify reverse patch, independently preserving the entire original dialplan.
    back=new.split(b'\n[sim7600-v74-event]\n')[0]
    back=once(back,b'\n same => n,Set(CDM2_V74_NO_CONTACT=1)',b'')
    back=once(back,b'\n same => n,Gosub(sim7600-v74-event,s,1)',b'')
    need(back==old,'UNRELATED_DIALPLAN_CHANGE')
    return old,new

def install_receiver(emitter):
    # Created before dialplan activation. No live event producer yet.
    svc='[Unit]\nDescription=SIM7600 V74 shadow event archive (no SMS)\n[Service]\nType=oneshot\nUser=root\nUMask=0077\nTimeoutStartSec=60\nExecStart='+PY+' -I -B '+str(LIVE/'activate.py')+' --worker\n'
    watch='[Unit]\nDescription=SIM7600 V74 event path\n[Path]\nPathExistsGlob='+str(INBOX/'*.json')+'\nUnit='+SERVICE+'\n[Install]\nWantedBy=multi-user.target\n'
    dirs=(LIVE,LIVE/'archive',SH,INBOX)
    files={LIVE/'activate.py':(read(D/'activate.py'),0o500),LIVE/'call-event.py':(emitter,0o400),SH/'call-event.py':(emitter,0o555),UNITS/SERVICE:(svc.encode(),0o644),UNITS/WATCH:(watch.encode(),0o644)}
    if not any(os.path.lexists(p) for p in (LIVE,SH,UNITS/SERVICE,UNITS/WATCH)):
        LIVE.mkdir(mode=0o700);(LIVE/'archive').mkdir(mode=0o700)
        SH.mkdir(mode=0o755);SH.chmod(0o755)
        INBOX.mkdir(mode=0o770);os.chown(INBOX,0,1000);INBOX.chmod(0o770)
        for p,(data,mode) in files.items():create(p,data,mode)
        fsdir(SH);fsdir(SH.parent);fsdir(LIVE)
    else:
        # Reuse only our own exact installation, e.g. after a completed rollback.
        for path,mode,gid in zip(dirs,(0o700,0o700,0o755,0o770),(None,None,None,1000)):
            st=path.lstat();need(stat.S_ISDIR(st.st_mode) and st.st_uid==0 and stat.S_IMODE(st.st_mode)==mode and (gid is None or st.st_gid==gid),'SHADOW_DIR_DRIFT '+str(path))
        for p,(data,mode) in files.items():need(read(p)==data and stat.S_IMODE(p.lstat().st_mode)==mode,'SHADOW_FILE_DRIFT '+str(p))
    run('systemctl','daemon-reload');run('systemctl','enable',WATCH);run('systemctl','start',WATCH)
    need(run('systemctl','is-active',WATCH)=='active','PATH_NOT_ACTIVE')
    run('systemctl','start',SERVICE)
    # Direct execution as same UID verifies shebang, access, and executable bit.
    need('V74_EVENT_POLICY_AND_DEDUP=PASS' in run('docker','exec','-u','1000:1000',Q,'/var/spool/asterisk/sim7600-v74-events/call-event.py','--selftest'),'PRODUCTION_AGI_EXEC_CHECK')
    say('V74_SHADOW_RECEIVER_READY=PASS')

def main():
    need(os.geteuid()==0,'ROOT_REQUIRED');os.umask(0o077)
    # Show actual metadata without exposing dialplan contents.
    for path in (CONF,PORTS,RT):
        st=path.lstat();say('V74_FILE_METADATA='+str(path)+' uid='+str(st.st_uid)+' gid='+str(st.st_gid)+' mode='+oct(stat.S_IMODE(st.st_mode))+' nlink='+str(st.st_nlink))
    old,new=check_candidate();p=read(PORTS,PPIN);r=read(RT,RPIN);np,nr=repin(new,p,r)
    for n,h in literal(r,'BUNDLE_PINS').items():read(ROOT/n,h)
    # Dry-run same-directory atomic replacements before changing services or live contents.
    for path,a,b in ((PORTS,p,np),(RT,r,nr),(CONF,old,new)):stage(path,a,b,False)
    say('V74_METADATA_PRESERVATION_PREFLIGHT=PASS')
    emitter=read(D/'call-event.py',EPIN);need(read(BASE/'call-event.py',EPIN)==emitter and read(TEST/'test/call-event.py',EPIN)==emitter,'TESTED_EMITTER_DRIFT')
    need(hash_live(Q,'/etc/asterisk/extensions.conf')==PIN and hash_live(S,'/usr/lib/asterisk/modules/chan_quectel.so')==DRIVER,'ACTIVE_BASELINE_DRIFT')
    edit=B/'v0-edit/extensions.conf';edit_hash=sha(edit.read_bytes())
    before={n:identity(n) for n in (Q,S)}
    q=json.loads(run('docker','inspect',Q))[0]
    for dest,src in (('/etc/asterisk',B/'v0'),('/var/spool/asterisk',B/'v2')):need(any(x['Destination']==dest and x['Source']==str(src) and x['RW'] for x in q['Mounts']),'MOUNT_DRIFT '+dest)
    need(run('systemctl','is-active','sim7600-cdm2.timer')=='active','CDM2_FALLBACK_NOT_ACTIVE')
    m=runpy.run_path(str(RT));need(m['idle']() and idle(S),'CALLS_ACTIVE_TRY_LATER')
    with m['gate'](m['G'],True,timeout=10):
        e=m['verify_live_epoch'](m['E'],m['gen']);g=m['gen']();marker='BLOCKED:v74-shadow:'+secrets.token_hex(16)
        def guard(expect):
            need(m['E'].read_text().strip()==expect and m['gen']()==g,'EPOCH_OR_USB_GENERATION_CHANGED')
            need(all(identity(n)==before[n] for n in before),'CONTAINER_CHANGED')
            m['v443_no_active_reboot']()
        guard(e);need(m['idle']() and idle(S),'CALLS_ACTIVE_TRY_LATER')
        need(len(m['pids']())==1 and not m['event_pending'](m['EVENT_PATH']) and not os.path.lexists(m['EVENT_NOTICE_PATH']),'WATCH_OR_INCIDENT_ACTIVE')
        # Set up shadow receiver first; it never sends SMS. Failure leaves no dialplan edits.
        install_receiver(emitter)
        backup=Path(tempfile.mkdtemp(prefix='backup-',dir=str(LIVE)))
        entries=[(PORTS,p,np),(RT,r,nr),(CONF,old,new)]
        for i,(path,a,b) in enumerate(entries):create(backup/(str(i)+'.before'),a);create(backup/(str(i)+'.after'),b)
        create(backup/'manifest.json',json.dumps({str(path):{'before':sha(a),'after':sha(b)} for path,a,b in entries},indent=2).encode())
        say('V74_BACKUP='+str(backup))
        create(backup/'epoch.before',e.encode());create(backup/'epoch.blocked',marker.encode())
        # Verify the pre-existing recovery dependency chain before making any changes.
        for path,a,b in entries:need(read(path)==a,'PRE_APPLY_DRIFT')
        marked=False;mutated=False
        try:
            marked=True;m['write_marker'](m['E'],marker);guard(marker)
            m['stop_watch']();guard(marker)
            need(m['idle']() and idle(S),'CALLS_ACTIVE_BEFORE_RELOAD')
            for path,a,b in entries:
                guard(marker);mutated=True;replace(path,a,b)
            guard(marker);say(cli(Q,'dialplan reload'))
            need(hash_live(Q,'/etc/asterisk/extensions.conf')==NEW,'RELOADED_CONF_DRIFT')
            need('AGI(' in cli(Q,'dialplan show sim7600-v74-event') and 'Gosub(sim7600-v74-event,s,1)' in cli(Q,'dialplan show mc-end-v1') and 'Set(CDM2_V74_NO_CONTACT=1)' in cli(Q,'dialplan show sim7600-trunk-inbound'),'LIVE_DIALPLAN_NOT_LOADED')
            # A fresh interpreter verifies all current runtime bundle pins, not cached modules.
            say(run(PY,'-I','-B',str(RT),'coldboot','--selftest'))
            guard(marker);m['start_watch']();guard(marker)
            need(len(m['pids']())==1 and run('systemctl','is-active','sim7600-cdm2.timer')=='active' and run('systemctl','is-active',WATCH)=='active','SERVICE_VERIFY')
            need(sha(edit.read_bytes())==edit_hash,'EDIT_COPY_CHANGED')
            m['write_marker'](m['E'],e);need(m['verify_live_epoch'](m['E'],m['gen'])==e,'READY_READBACK')
            create(backup/'COMMITTED',b'1\n');say('V74_SHADOW_ACTIVATION=PASS');say('V74_LIVE_DIALPLAN_SHA256='+NEW);say('V74_NEW_RECOVERY_PINS=PASS');say('CDM2_FALLBACK_RETAINED=1 SHADOW_SMS_WRITES=0 CONTAINERS_NOT_RESTARTED=1')
        except BaseException:
            if marked:
                try:
                    # Do not blindly restore across hardware/container generation changes.
                    if m['E'].read_text().strip()==e: m['write_marker'](m['E'],marker)
                    guard(marker)
                    if mutated:
                        if m['pids']():m['stop_watch']()
                        for path,a,b in reversed(entries):
                            cur=read(path);need(cur in (a,b),'ROLLBACK_UNKNOWN_CONTENT '+str(path))
                            if cur==b:replace(path,b,a)
                        say(cli(Q,'dialplan reload'))
                        need(hash_live(Q,'/etc/asterisk/extensions.conf')==PIN,'ROLLBACK_DIALPLAN_DRIFT')
                        need('Gosub(sim7600-v74-event,s,1)' not in cli(Q,'dialplan show mc-end-v1'),'ROLLBACK_HANDLER_DRIFT')
                    if not m['pids']():m['start_watch']()
                    guard(marker);need(len(m['pids']())==1,'ROLLBACK_WATCH_DRIFT')
                    m['write_marker'](m['E'],e);need(m['verify_live_epoch'](m['E'],m['gen'])==e,'ROLLBACK_READY_DRIFT')
                    create(backup/'ROLLED_BACK',b'1\n');say('V74_DIALPLAN_AND_RECOVERY_ROLLBACK=PASS')
                except BaseException as ex:say('ROLLBACK_DEFERRED='+str(ex)[:250]+'; DO NOT FORCE READY')
            raise

def selftest():
    E=api();E['selftest']();e=E['event']('SIM7600CE','1','0','','','100.1','PJSIP/test','10086','100')
    assert validate(e,e['id']+'.json',E)==e
    for change in ({'id':'wrong'},{'gw':'QDC507'},{'answered':'1'},{'ring_ms':'0'}):
        try:validate(dict(e,**change),e['id']+'.json',E)
        except ValueError:pass
        else:raise AssertionError('BAD_EVENT_ACCEPTED')
    with tempfile.TemporaryDirectory() as td:
        t=Path(td);i=t/'inbox';a=t/'archive';i.mkdir();a.mkdir();os.chown(i,0,os.geteuid());i.chmod(0o770)
        E['publish'](i,e);receive(i,a,E,os.geteuid());assert len(list(a.glob('*.json')))==1 and not list(i.glob('*.json'))
        E['publish'](i,e);receive(i,a,E,os.geteuid());assert len(list(a.glob('*.json')))==1
        (i/(e['id']+'.json')).symlink_to('/etc/passwd');receive(i,a,E,os.geteuid());assert not list(i.glob('*.json'))
        # Verify atomic file replacement and reverse restoration on isolated files.
        p=t/'config';create(p,b'old');replace(p,b'old',b'new');replace(p,b'new',b'old');assert read(p)==b'old'
        g=globals();saved={k:g[k] for k in ('CONF','PIN','NEW','acl')}
        try:
            g.update(CONF=p,PIN=sha(b'old'),NEW=sha(b'new'),acl=lambda path:None)
            os.chown(p,1000,1000);p.chmod(0o664);os.setxattr(p,'user.v74test',b'keep')
            before=meta(p);stage(p,b'old',b'new',False);assert read(p)==b'old' and meta(p)==before
            replace(p,b'old',b'new');assert read(p)==b'new' and meta(p)==before
            replace(p,b'new',b'old');assert meta(p)==before
            p.write_bytes(b'bad')
            try:read(p)
            except RuntimeError:pass
            else:raise AssertionError('UNPINNED_CONF_ACCEPTED')
            g['CONF']=saved['CONF']
            try:read(p)
            except RuntimeError:pass
            else:raise AssertionError('UNTRUSTED_EXECUTABLE_ACCEPTED')
        finally:g.update(saved)
    # Mock the DSM command only, keeping actual ACL classification and
    # actual staging/metadata comparisons in the Linux-mode regression.
    from unittest.mock import patch
    linux="(synoacltool.c, 596)It's Linux mode\n"
    with patch('shutil.which',return_value='/usr/syno/bin/synoacltool'):
        def result(rc,out='',err=''):
            return subprocess.CompletedProcess([],rc,out,err)
        for r in (result(1,linux),result(1,err=linux)):
            with patch('subprocess.run',return_value=r):
                assert acl(Path('/unused'))==('linux-mode',)
        with patch('subprocess.run',return_value=result(0,'ACL version: 1\n')):
            assert acl(Path('/unused'))==('synology-acl','ACL version: 1')
        for r in (result(1,err='Permission denied'),result(1,linux,'Permission denied'),result(1,err='')):
            with patch('subprocess.run',return_value=r):
                try:acl(Path('/unused'))
                except RuntimeError:pass
                else:raise AssertionError('ACL_ERROR_ACCEPTED')
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'extensions.conf';create(p,b'old');os.chown(p,1000,1000);p.chmod(0o644)
            os.setxattr(p,'user.v74test',b'keep');m=meta(p)
            g=globals();saved={k:g[k] for k in ('CONF','PIN','NEW')}
            try:
                g.update(CONF=p,PIN=sha(b'old'),NEW=sha(b'new'))
                with patch('subprocess.run',return_value=result(1,err=linux)):
                    stage(p,b'old',b'new',False);assert read(p)==b'old' and meta(p)==m
                    replace(p,b'old',b'new');assert read(p)==b'new' and meta(p)==m
                    replace(p,b'new',b'old');assert read(p)==b'old' and meta(p)==m
                with patch('subprocess.run',side_effect=[result(1,err=linux),result(0,'ACL version: 1')]):
                    try:stage(p,b'old',b'new',False)
                    except RuntimeError as ex:assert 'SYNO_ACL_COPY_MISMATCH' in str(ex)
                    else:raise AssertionError('ACL_MODE_CHANGE_ACCEPTED')
                assert read(p)==b'old' and meta(p)==m
            finally:g.update(saved)
    say('V74_DSM_LINUX_MODE_REGRESSION=PASS')
    say('V74_PINNED_CONFIG_METADATA_SELFTEST=PASS')
    say('V74_SHADOW_ARCHIVE_SELFTEST=PASS')
if __name__=='__main__':
    if sys.argv[1:]==['--selftest']:selftest()
    elif sys.argv[1:]==['--worker']:worker()
    elif sys.argv[1:]==['--activate']:main()
    else:raise SystemExit('use --selftest or --activate')
