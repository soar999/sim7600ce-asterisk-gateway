#!/usr/bin/env python3
import re
import subprocess

C = 'qdc507-hardware'
DOCKER = '/usr/local/bin/docker'

def ast(command):
    p = subprocess.run(
        [DOCKER, 'exec', C, 'asterisk', '-rx', command],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=20
    )
    if p.returncode:
        raise RuntimeError(p.stderr or p.stdout)
    return p.stdout

context = ast('dialplan show internal-100')

if "Context 'internal-100'" not in context:
    raise SystemExit('ABORT: INTERNAL_100_NOT_FOUND')

if re.search(r"(?m)^\s*'(_?6[^']*)'\s*=>", context):
    raise SystemExit('ABORT: PREFIX_6_ALREADY_IN_USE')

devices = ast('quectel show devices')

if not re.search(r'^sim7600ce\s+1\s+Free\b', devices, re.M):
    raise SystemExit('ABORT: SIM7600CE_NOT_FREE')

steps = [
    '_6X.,1,NoOp(SIM7600CE_16K_TEST)',
    '_6X.,2,Dial(Quectel/sim7600ce/${EXTEN:1},90)',
    '_6X.,3,Hangup()',
]

added = False
for step in steps:
    result = ast(
        'dialplan add extension ' +
        step + ' into internal-100'
    )
    print(result.strip())
    if 'added into' not in result.lower():
        raise SystemExit(
            'ABORT: DIALPLAN_ADD_FAILED_CHECK_PARTIAL_ROUTE'
        )
    added = True

if added:
    print('SIM7600CE_VOICE_TEST_ROUTE_READY=1')
    print('DIAL_PREFIX=6')
    print('EXISTING_QDC507_ROUTE_UNCHANGED=1')
    print('RUNTIME_ONLY_NOT_PERSISTENT=1')
