#!/usr/bin/env python3
import os
import stat
from pathlib import Path

USB = Path('/sys/bus/usb/devices/1-3.2')
DEST = Path('/dev/sim7600ce')

def read(name):
    return (USB / name).read_text().strip().lower()

if read('idVendor') != '1e0e':
    raise SystemExit('WRONG_VENDOR')

if read('idProduct') != '9001':
    raise SystemExit('WRONG_PRODUCT')

def locate(interface):
    matches = []

    for entry in Path('/sys/class/tty').glob('ttyUSB*'):
        real = os.path.realpath(str(entry / 'device'))
        expected = '/1-3.2/1-3.2:1.%d/' % interface

        if expected in real:
            matches.append(entry.name)

    if len(matches) != 1:
        raise RuntimeError(
            'INTERFACE_%d_MATCHES=%d' %
            (interface, len(matches))
        )

    name = matches[0]
    st = os.stat('/dev/' + name)

    if not stat.S_ISCHR(st.st_mode):
        raise RuntimeError('NOT_CHARACTER_DEVICE')

    if os.major(st.st_rdev) != 188:
        raise RuntimeError('WRONG_DEVICE_MAJOR')

    return name, st.st_rdev

ports = {
    'at': locate(2),
    'pcm16': locate(4),
}

if DEST.is_symlink():
    raise SystemExit('INVALID_DESTINATION')

DEST.mkdir(mode=0o755, exist_ok=True)

gid = os.stat('/dev/qdc507/at').st_gid

for name, (source, device) in ports.items():
    target = DEST / name

    if target.is_symlink():
        raise RuntimeError('SYMLINK_NOT_ALLOWED')

    if target.exists():
        st = os.lstat(str(target))
        if not stat.S_ISCHR(st.st_mode):
            raise RuntimeError('INVALID_EXISTING_NODE')
        if st.st_rdev != device:
            target.unlink()

    if not target.exists():
        os.mknod(
            str(target),
            stat.S_IFCHR | 0o660,
            device
        )

    os.chown(str(target), 0, gid)
    os.chmod(str(target), 0o660)

    print('%s -> /dev/%s' % (target, source))

print('SIM7600CE_MAPPING_OK=1')
