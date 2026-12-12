#!/usr/bin/python3.8
"""SIM7600CE-only node reconciliation; never opens serial character devices."""
import argparse
import fcntl
import os
from pathlib import Path
import stat
import tempfile
import time

SYS = Path('/sys')
DEV = Path('/dev')
PORT = '1-9.2'
ROLES = {'at': 2, 'pcm16': 4}

class Unavailable(RuntimeError):
    pass

def require(ok, msg):
    if not ok:
        raise Unavailable(msg)

def identity(sys):
    u = sys / 'bus/usb/devices' / PORT
    vals = tuple((u / n).read_text().strip() for n in
                 ('idVendor', 'idProduct', 'busnum', 'devnum'))
    require(vals[:2] == ('1e0e', '9001'), 'WRONG_USB_IDENTITY')
    require(all(x.isdecimal() for x in vals[2:]), 'INVALID_USB_GENERATION')
    return vals, u.resolve(strict=True)

def sample(sys=SYS, dev=DEV):
    g, root = identity(sys)
    result = {}
    for role, interface in ROLES.items():
        expected = root / (PORT + ':1.' + str(interface))
        matches = []
        for p in (sys / 'class/tty').glob('ttyUSB*'):
            try:
                path = (p / 'device').resolve(strict=True)
            except FileNotFoundError:
                continue
            if expected in path.parents:
                matches.append(p)
        require(len(matches) == 1, 'AMBIGUOUS_INTERFACE_' + role)
        p = matches[0]
        a,b = map(int, (p / 'dev').read_text().strip().split(':'))
        require(a == 188, 'WRONG_MAJOR_' + role)
        st = (dev / p.name).lstat()
        r = os.makedev(a,b)
        require(stat.S_ISCHR(st.st_mode) and st.st_rdev == r, 'TTY_NODE_MISMATCH_' + role)
        real = (sys / 'dev/char' / ('%d:%d' % (a,b))).resolve(strict=True)
        require(expected in real.parents, 'WRONG_INTERFACE_' + role)
        result[role] = (p.name, r)
    require(len({v[1] for v in result.values()}) == 2, 'DUPLICATE_ROLE')
    require(identity(sys) == (g,root), 'USB_CHANGED')
    # Conservative: do not expose a role also referenced by QDC507.
    for name in ROLES:
        p = dev / 'qdc507' / name
        try:
            st = p.stat()
        except FileNotFoundError:
            continue
        require(not (stat.S_ISCHR(st.st_mode) and st.st_rdev in
                     {v[1] for v in result.values()}), 'QDC_NODE_COLLISION')
    return g, result

def matches(p, r):
    try:
        s = p.lstat()
    except FileNotFoundError:
        return False
    return (stat.S_ISCHR(s.st_mode) and s.st_rdev == r and
            s.st_uid == 0 and s.st_gid == 1000 and stat.S_IMODE(s.st_mode) == 0o660)

def validate_dir(d, create=False):
    if create:
        d.mkdir(mode=0o755, exist_ok=True)
    s = d.lstat()
    require(stat.S_ISDIR(s.st_mode) and s.st_uid == 0 and s.st_gid == 0,
            'UNSAFE_DEVICE_DIRECTORY')
    require(not (stat.S_IMODE(s.st_mode) & 0o022), 'WRITABLE_DEVICE_DIRECTORY')
    if create and stat.S_IMODE(s.st_mode) != 0o755:
        d.chmod(0o755)
    elif not create:
        require(stat.S_IMODE(s.st_mode) == 0o755, 'DEVICE_DIRECTORY_MODE')
    for name in ROLES:
        p = d / name
        try:
            s = p.lstat()
        except FileNotFoundError:
            continue
        require(stat.S_ISCHR(s.st_mode), 'UNSAFE_EXISTING_NODE_' + name)
    return d.stat().st_ino

def sync(check=False, d=DEV/'sim7600ce', sample_fn=sample,
         lock_path='/run/sim7600ce-v73-device-sync.lock', pause=time.sleep):
    # Lock scope is SIM7600CE only. Directory inode is never replaced.
    with open(lock_path,'a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        first = sample_fn()
        pause(0.3)
        require(sample_fn() == first, 'USB_NOT_STABLE')
        gen, nodes = first
        ino = validate_dir(d, create=not check)
        changed = [n for n,(_,r) in nodes.items() if not matches(d/n,r)]
        if check:
            require(not changed, 'NODE_SYNC_REQUIRED')
        elif changed:
            with tempfile.TemporaryDirectory(prefix='.sync-',dir=str(d)) as tmp:
                tmp=Path(tmp)
                for name in changed:
                    p=tmp/name
                    os.mknod(str(p),stat.S_IFCHR|0o660,nodes[name][1])
                    os.chown(str(p),0,1000)
                    os.chmod(str(p),0o660)
                require(sample_fn()==first and validate_dir(d)==ino,'USB_CHANGED_BEFORE_UPDATE')
                for name in changed:
                    os.replace(str(tmp/name),str(d/name))
        require(sample_fn()==first and validate_dir(d)==ino,'USB_CHANGED_AFTER_UPDATE')
        require(all(matches(d/n,r) for n,(_,r) in nodes.items()),'FINAL_NODE_MISMATCH')
        print('SIM7600_NODE_SYNC=PASS generation='+gen[3]+' '+
              ' '.join(n+'='+v[0] for n,v in nodes.items())+
              ' changed='+str(len(changed)),flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--check',action='store_true')
    a=p.parse_args()
    try:
        sync(a.check)
    except (OSError, ValueError, Unavailable) as e:
        # Fail closed. The V73 guard rejects stale nodes; no unsafe fallback.
        print('SIM7600_NODE_SYNC_DEFERRED='+str(e),flush=True)
        return 1
    return 0

if __name__=='__main__':
    raise SystemExit(main())
