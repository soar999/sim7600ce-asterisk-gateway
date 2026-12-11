#!/usr/bin/env python3
import os
import stat
import subprocess
from pathlib import Path

DOCKER = '/usr/local/bin/docker'
CONTAINER = 'qdc507-hardware'
HOST_DIR = Path('/dev/sim7600ce')
CONT_DIR = '/dev/sim7600ce'

def run(*args):
    return subprocess.run(
        [DOCKER, 'exec', '-u', '0', CONTAINER, *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True
    ).stdout.strip()

usb = Path('/sys/bus/usb/devices/1-3.1')

if (usb / 'idVendor').read_text().strip().lower() != '1e0e':
    raise SystemExit('WRONG_USB_VENDOR')

if (usb / 'idProduct').read_text().strip().lower() != '9001':
    raise SystemExit('WRONG_USB_PRODUCT')

ports = []

for name in ('at', 'pcm16'):
    path = HOST_DIR / name
    info = os.stat(str(path))

    if not stat.S_ISCHR(info.st_mode):
        raise SystemExit('NOT_CHARACTER_DEVICE: ' + str(path))

    major = os.major(info.st_rdev)
    minor = os.minor(info.st_rdev)

    if major != 188:
        raise SystemExit('WRONG_MAJOR: ' + str(path))

    ports.append((name, major, minor))

gid = int(run('stat', '-c', '%g', '/dev/qdc507/at'))

run('mkdir', '-p', CONT_DIR)

for name, major, minor in ports:
    target = CONT_DIR + '/' + name
    expected = '%x:%x' % (major, minor)

    exists = subprocess.run(
        [DOCKER, 'exec', '-u', '0', CONTAINER,
         'sh', '-c',
         'test -e "$1" || test -L "$1"',
         'sh', target],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    ).returncode == 0

    if exists:
        actual = run('stat', '-c', '%t:%T', target)
        if actual != expected:
            raise SystemExit('EXISTING_NODE_MISMATCH: ' + target)
    else:
        run('mknod', '-m', '660',
            target, 'c', str(major), str(minor))

    run('chown', '0:%d' % gid, target)
    run('chmod', '660', target)

    print('%s MAJOR=%d MINOR=%d' %
          (target, major, minor))

print('SIM7600CE_CONTAINER_MAPPING_OK=1')
