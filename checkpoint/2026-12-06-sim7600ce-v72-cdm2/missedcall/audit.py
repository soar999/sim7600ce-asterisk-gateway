#!/usr/bin/python3.8

import re
import time
import subprocess
import datetime
import sys

def parse(lines):
    events = []

    for line in lines.splitlines():
        m = re.match(
            r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)'
            r'(?:\.(\d+))?Z\s+(.*)$',
            line
        )

        if not m:
            continue

        ts = datetime.datetime.fromisoformat(
            m[1] + '+00:00'
        ).timestamp()

        if m[2]:
            ts += float('0.' + m[2])

        msg = m[3]

        events.append((ts, msg))

    return events

def logs(container):
    return parse(subprocess.check_output(
        ['docker', 'logs', '--timestamps',
         '--since', '15m', container],
        stderr=subprocess.STDOUT,
        text=True,
        timeout=25
    ))

def norm(n):
    n = re.sub(r'[^0-9+]', '', n)

    if n.startswith('+86'):
        n = n[3:]

    if len(n) == 13 and n.startswith('86'):
        n = n[2:]

    return n or 'unknown'

def classify(hardware, software, now):
    calls = []
    active = {}
    nas = {}
    failures = set()

    for ts, msg in sorted(hardware):
        m = re.search(
            r'CDM2_HW_STATE idx=(\d+) '
            r'state=(\d+) src=(\S+)',
            msg
        )

        if m:
            idx, state, src = (
                int(m[1]), int(m[2]), norm(m[3])
            )

            if state in (4, 5):
                if idx not in active:
                    c = dict(idx=idx, src=src,
                             start=ts, end=None)
                    active[idx] = c
                    calls.append(c)
                elif active[idx]['src'] == 'unknown':
                    active[idx]['src'] = src

            elif state == 6 and idx in active:
                active.pop(idx)['end'] = ts

        elif 'CDM2_HW_MISSED' in msg:
            if len(active) == 1:
                idx = next(iter(active))
                active.pop(idx)['end'] = ts

    for ts, msg in sorted(software):

        if 'Executing' in msg:
            m = re.search(
                r'NoOp\("([^"]+)", '
                r'"SIM7600_INBOUND_NO_CONTACT"\)',
                msg
            )

            if m:
                failures.add(m[1])

            continue

        m = re.search(
            r'CDM2_BEGIN gw=SIM7600CE '
            r'uid=(\S+) src=(\S+) '
            r'channel=(\S+)',
            msg
        )

        if m:
            nas[m[1]] = dict(
                uid=m[1], src=norm(m[2]),
                channel=m[3], start=ts
            )

        m = re.search(
            r'CDM2_END gw=SIM7600CE '
            r'uid=(\S+) status=(\S*) '
            r'ring_ms=(\S*) answered=(\S*) '
            r'cause=(\S*) wait=(\S*)',
            msg
        )

        if m and m[1] in nas:
            nas[m[1]].update(
                end=ts, status=m[2],
                ring=m[3], answered=m[4],
                cause=m[5], wait=m[6]
            )

    def candidates(c):
        stop = c['end'] or now

        return [
            n for n in nas.values()
            if c['start'] - 3 <= n['start']
            <= stop + 3
            and (
                c['src'] == n['src']
                or c['src'] == 'unknown'
                or n['src'] == 'unknown'
            )
        ]

    results = []

    for c in calls:

        matches = candidates(c)

        if len(matches) > 1:
            result = 'CORRELATION_AMBIGUOUS'

        elif not matches:
            if c['end'] and now-c['end'] >= 10:
                result = 'HW_NO_NAS_SUSPECTED'
            else:
                result = 'WAITING_EVIDENCE'

        else:
            n = matches[0]

            if sum(n in candidates(x)
                   for x in calls) != 1:
                result = 'CORRELATION_AMBIGUOUS'

            elif 'end' not in n:
                result = 'CALL_IN_PROGRESS'

            elif (
                n['answered'] == '1'
                or n['status'] == 'ANSWER'
            ):
                result = 'ANSWERED'

            elif n['ring'].isdigit():
                result = 'RING_SIGNAL_RECEIVED'

            elif n['channel'] in failures:
                result = 'NO_CONTACT'

            elif n['status'] in (
                'CHANUNAVAIL', 'CONGESTION'
            ):
                result = 'SIP_FAILED_SUSPECTED'

            else:
                result = 'DELIVERY_UNCONFIRMED'

        results.append((c, result))

    return results

def selftest():
    def run(s, expected, hw=None):
        h = hw or [
            (100, 'CDM2_HW_STATE idx=3 state=4 src=10086'),
            (115, 'CDM2_HW_STATE idx=3 state=6 src=10086')
        ]

        got = classify(h, s, 130)

        assert len(got) == 1
        assert got[0][1] == expected, got

        print(expected+'=PASS')

    begin = (
        101, 'CDM2_BEGIN gw=SIM7600CE '
        'uid=100.1 src=10086 channel=PJSIP/test'
    )

    def end(status, ring, answered):
        return (
            115, 'CDM2_END gw=SIM7600CE uid=100.1 '
            'status='+status+' ring_ms='+ring+
            ' answered='+answered+' cause=16 wait=14'
        )

    run(
        [begin, end('ANSWER','800','1')],
        'ANSWERED'
    )

    run(
        [begin, end('CANCEL','0','0')],
        'RING_SIGNAL_RECEIVED'
    )

    run(
        [begin, end('CANCEL','','0')],
        'DELIVERY_UNCONFIRMED'
    )

    run(
        [begin, end('CHANUNAVAIL','','0')],
        'SIP_FAILED_SUSPECTED'
    )

    run(
        [
            begin,
            (102, 'Executing NoOp("PJSIP/test", '
                  '"SIM7600_INBOUND_NO_CONTACT")'),
            end('','','0')
        ],
        'NO_CONTACT'
    )

    run([], 'HW_NO_NAS_SUSPECTED')

    print('CDM2_OFFLINE_TEST=PASS')


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        selftest()
        sys.exit(0)
    
    hardware = logs('sim7600ce-asterisk')
    software = logs('qdc507-hardware')
    
    results = classify(
        hardware, software, time.time()
    )
    
    print('MODE=AUDIT')
    print('HARDWARE_CALLS='+str(len(results)))
    
    for c, result in results:
    
        src = c['src']
    
        if src != 'unknown':
            src = '****'+src[-4:]
    
        print(
            time.strftime(
                '%Y-%m-%d %H:%M:%S',
                time.localtime(c['start'])
            ),
            'idx='+str(c['idx']),
            'src='+src,
            'result='+result
        )
    
    print('SMS_SENT=0')
