
import os, stat, hashlib, zipfile, io
from pathlib import Path

L=Path('/volume2/docker/asterisk/qdc507-16k-lab')
LIVE=L/'sim7600-v74-shadow-live'
INBOX=L.parent/'qdc507-current/v2/sim7600-v74-events/inbox'
Z=L/'sim7600-v74-shadow-activate-r3.zip'

def need(v,m):
    if not v:
        raise RuntimeError(m)

need(os.geteuid()==0,'ROOT_REQUIRED')

fd=os.open(str(Z),
           os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)

with os.fdopen(fd,'rb') as f:
    s=os.fstat(f.fileno())
    need(stat.S_ISREG(s.st_mode)
         and s.st_size<=2097152,'PACKAGE_TYPE')
    raw=f.read(2097153)

need(hashlib.sha256(raw).hexdigest()==
     '005c331c761f7481be8437e9ef2be07c360314ef18257e218ac97f4f4acb8109',
     'WORKER_PACKAGE_PIN_DRIFT')

with zipfile.ZipFile(io.BytesIO(raw)) as z:
    source=z.read('activate.py')
    emitter=z.read('call-event.py')

need(hashlib.sha256(emitter).hexdigest()==
     '4a05af3a1da1a33e99caf3b5ddacde8974ff2a28acf334e1ecc690c24cabbaa8',
     'EMITTER_PIN_DRIFT')

flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW

ld=os.open(str(LIVE),flags)

try:
    ad=os.open('archive',flags,dir_fd=ld)

    try:
        for d in (ld,ad):
            s=os.fstat(d)
            need(
                s.st_uid==0 and s.st_gid==0
                and stat.S_IMODE(s.st_mode)==0o700,
                'PRIVATE_DIRECTORY_DRIFT'
            )

        ind=os.open(str(INBOX),flags)

        try:
            s=os.fstat(ind)
            need(
                s.st_uid==0 and s.st_gid==1000
                and stat.S_IMODE(s.st_mode)==0o770,
                'INBOX_PERMISSIONS'
            )

            N={
                '__name__':'v74_verified_worker',
                '__file__':str(LIVE/'activate.py')
            }

            E={
                '__name__':'v74_verified_emitter',
                '__file__':str(LIVE/'call-event.py')
            }

            exec(compile(source,N['__file__'],'exec'),N)
            exec(compile(emitter,E['__file__'],'exec'),E)

            os.fchdir(ad)

            N['receive'](
                '/proc/self/fd/'+str(ind)+'/.',
                Path('.'),E,1000
            )

            print('V74_PINNED_MEMORY_WORKER=PASS',
                  flush=True)

        finally:
            os.close(ind)
    finally:
        os.close(ad)
finally:
    os.close(ld)
