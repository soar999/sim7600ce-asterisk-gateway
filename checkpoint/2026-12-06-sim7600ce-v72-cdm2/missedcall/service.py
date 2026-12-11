import os
import re
import sys
import time
import runpy
import sqlite3
import hashlib
import tempfile
import fcntl
from pathlib import Path

D = Path(__file__).resolve().parent
A = runpy.run_path(str(D/'audit.py'))

Q = Path('/volume2/docker/asterisk/qdc507-current/v2/sms-queue')
LOCK = Path('/run/qdc507-sms-queue-tick.lock')

def confirmed(events):
    calls = {}

    for ts, msg in sorted(events):
        if 'Executing' in msg:
            m = re.search(
                r'NoOp\("([^"]+)", '
                r'"SIM7600_INBOUND_NO_CONTACT"\)',
                msg
            )
            if m:
                for n in calls.values():
                    if (n['channel'] == m[1]
                            and 'end' not in n):
                        n['failed'] = True
            continue

        m = re.search(
            r'CDM2_BEGIN gw=SIM7600CE '
            r'uid=([0-9.]+) src=(\S+) channel=(\S+)',
            msg
        )

        if m:
            calls[m[1]] = dict(
                uid=m[1], src=A['norm'](m[2]),
                channel=m[3], start=ts, failed=False
            )

        m = re.search(
            r'CDM2_END gw=SIM7600CE '
            r'uid=(\S+) status=(\S*) '
            r'ring_ms=(\S*) answered=(\S*)',
            msg
        )

        if m and m[1] in calls:
            calls[m[1]].update(
                end=ts, status=m[2],
                ring=m[3], answered=m[4]
            )

    return [
        n for n in calls.values()
        if n['failed']
        and 'end' in n
        and n['answered'] == '0'
        and n['status'] != 'ANSWER'
        and n['ring'] == ''
    ]

def qid(n):
    raw = n['uid']+'|'+n['channel']
    return 'cdm2-sim-'+hashlib.sha256(
        raw.encode()
    ).hexdigest()[:32]

def enqueue(n, queue, lockpath):
    ident = qid(n)
    p = queue/'pending'
    d = queue/'delivered'

    with lockpath.open('r+') as lock:
        try:
            fcntl.flock(
                lock, fcntl.LOCK_EX | fcntl.LOCK_NB
            )
        except BlockingIOError:
            return False

        if (d/ident/'multiv2.json').exists():
            return True

        if (p/(ident+'.body')).exists():
            return True

        if (d/ident).exists():
            raise RuntimeError('ARCHIVE_INCOMPLETE')

        src = n['src']
        stamp = time.strftime(
            '%Y-%m-%d %H:%M:%S',
            time.localtime(n['start'])
        )

        fields = {
            'gw': 'SIM7600CE',
            'src': src,
            'conv': '6'+src if src.isdigit()
                    else 'CDM2-SIM7600',
            'body': (
                '异常漏接来电提醒\n'
                '来电号码：'+src+'\n'
                '时间：'+stamp+'\n'
                '线路：SIM7600CE\n'
                '原因：无可用SIP注册联系人，'
                '来电未能转发至手机。'
            )
        }

        owner = p.stat()

        for key in ('gw','src','conv','body'):
            fd, tmp = tempfile.mkstemp(
                prefix='.cdm2-', dir=str(p)
            )

            try:
                with os.fdopen(fd,'w',
                               encoding='utf-8') as f:
                    f.write(fields[key])
                    f.flush()
                    os.fsync(f.fileno())

                os.chown(tmp,owner.st_uid,owner.st_gid)
                os.chmod(tmp,0o640)
                os.replace(tmp,p/(ident+'.'+key))
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)

        fd = os.open(str(p),os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

        return True

def test():
    begin = (
        100,
        'CDM2_BEGIN gw=SIM7600CE '
        'uid=100.1 src=10086 channel=PJSIP/test'
    )

    failed = (
        101,
        'Executing NoOp("PJSIP/test", '
        '"SIM7600_INBOUND_NO_CONTACT")'
    )

    end = (
        102,
        'CDM2_END gw=SIM7600CE uid=100.1 '
        'status= ring_ms= answered=0'
    )

    events = [begin,failed,end]
    calls = confirmed(events)

    assert len(calls)==1
    assert not confirmed([begin,end])
    assert not confirmed(events[:-1])

    ringing = (
        102,end[1].replace('ring_ms= ','ring_ms=0 ')
    )

    assert not confirmed([begin,failed,ringing])

    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        (p/'pending').mkdir()
        (p/'delivered').mkdir()
        (p/'lock').touch()

        assert enqueue(calls[0],p,p/'lock')
        assert enqueue(calls[0],p,p/'lock')

        assert len(list(
            (p/'pending').glob('*.body')
        ))==1

    print('CONFIRMED_FAILURE_TEST=PASS')
    print('NORMAL_RING_SUPPRESSION=PASS')
    print('QUEUE_DEDUP_TEST=PASS')
    print('PRODUCTION_SMS_SENT=0')

def main():
    mode, since = (D/'mode').read_text().split()
    since = float(since)
    assert mode in ('audit','live')

    hardware = A['logs']('sim7600ce-asterisk')
    software = A['logs']('qdc507-hardware')

    now = time.time()

    db = sqlite3.connect(str(D/'events.sqlite3'))

    db.execute('CREATE TABLE IF NOT EXISTS events '
               '(id TEXT PRIMARY KEY, created REAL)')

    db.commit()

    def seen(key):
        return db.execute(
            'SELECT 1 FROM events WHERE id=?',
            (key,)
        ).fetchone()

    def save(key):
        db.execute(
            'INSERT OR IGNORE INTO events VALUES (?,?)',
            (key,now)
        )
        db.commit()

    for c,result in A['classify'](
            hardware,software,now):

        if c['start'] < since:
            continue

        key = 'audit:{}:{}:{}'.format(
            c['idx'],c['start'],result
        )

        if not seen(key):
            print('CDM2_AUDIT',result,
                  'idx='+str(c['idx']),
                  'src=****'+c['src'][-4:],
                  flush=True)
            save(key)

    for n in confirmed(software):

        if n['start'] < since:
            continue

        if now-n['end'] < 5:
            continue

        key = qid(n)

        if seen(key):
            continue

        if mode != 'live':
            save('audit-'+key)
            continue

        if enqueue(n,Q,LOCK):
            save(key)
            print('CDM2_ALERT_ENQUEUED='+key,
                  flush=True)

    db.close()

if __name__ == '__main__':
    if '--selftest' in sys.argv:
        test()
    else:
        main()
