#!/usr/bin/env python3
import re
import time
import subprocess
from pathlib import Path

LOG = Path('/volume2/docker/asterisk/qdc507-current/v1/debug')
DOCKER = '/usr/local/bin/docker'

deadline = time.monotonic() + 90
triggered = False
trigger_time = None
found = False

print('STK_PDU_MONITOR_READY=1', flush=True)
print('TRIGGER_ONE_AUTH_REQUEST_NOW=1', flush=True)

with LOG.open('r', encoding='utf-8', errors='replace') as f:
    f.seek(0, 2)

    while time.monotonic() < deadline:
        line = f.readline()

        if not line:
            if triggered and time.monotonic() - trigger_time > 12:
                break
            time.sleep(0.1)
            continue

        if '[sim7600ce]' not in line:
            continue

        if not triggered:
            if re.search(r'\[\+STIN:\s*23\]', line) and '←' in line:
                triggered = True
                trigger_time = time.monotonic()
                print('GET_INPUT_23_DETECTED=1', flush=True)

                p = subprocess.run(
                    [DOCKER, 'exec', 'qdc507-hardware',
                     'asterisk', '-rx',
                     'quectel cmd sim7600ce AT+STGI=23'],
                    capture_output=True,
                    text=True,
                    timeout=10
                )
                print(
                    'STGI_COMMAND_QUEUED=' +
                    str(int(p.returncode == 0 and
                            'queued' in p.stdout.lower())),
                    flush=True
                )
                continue

        if triggered and '+STGI:' in line:
            m = re.search(
                r'\+STGI:\s*23\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*["“]?([0-9A-Fa-f]+)',
                line
            )
            if m:
                found = True
                print('STGI_PDU_RECEIVED=1')
                print('STGI_TAG=' + m.group(1))
                print('STGI_DECLARED_LENGTH=' + m.group(2))
                print('STGI_HEX_CHARS=' + str(len(m.group(3))))
                print('STGI_PAYLOAD_REDACTED=1')
                break
            else:
                print('STGI_RESPONSE_UNPARSED_REDACTED=1')

print('GET_INPUT_DETECTED=' + str(int(triggered)))
print('PDU_RECEIVED=' + str(int(found)))
print('TEST_COMPLETE=1')
