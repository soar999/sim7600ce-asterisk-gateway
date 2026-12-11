#!/usr/bin/env python3
from pathlib import Path
import datetime
import os
import re
import shutil
import stat
import tempfile

LAB = Path('/volume2/docker/asterisk/qdc507-16k-lab')
LIVE = Path('/volume2/docker/asterisk/qdc507-current/v0/extensions.conf')
EDIT = Path('/volume2/docker/asterisk/qdc507-current/v0-edit/extensions.conf')

original = LIVE.read_text(encoding='utf-8')

if not EDIT.is_file() or EDIT.read_text(encoding='utf-8') != original:
    raise SystemExit('ABORT: V0_EDIT_NOT_SYNCED')

if re.search(r'(?m)^\[sms-via-sim7600ce\][ \t]*$', original):
    raise SystemExit('ABORT: SIM7600_ROUTE_ALREADY_EXISTS')

def change_section(content, name, function):
    pat = r'(?m)^\[' + re.escape(name) + r'\][ \t]*$'
    matches = list(re.finditer(pat, content))
    if len(matches) != 1:
        raise RuntimeError('SECTION_COUNT_INVALID: ' + name)

    start = matches[0].end()
    following = re.search(
        r'(?m)^\[[^\]\r\n]+\][ \t]*$',
        content[start:]
    )
    end = start + following.start() if following else len(content)
    return content[:start] + function(content[start:end]) + content[end:]

def incoming(body):
    old = 'ExecIf($["${ARG1}"="QDC507"]?Set(PREFIX=7))'
    new = 'same => n,ExecIf($["${ARG1}"="SIM7600CE"]?Set(PREFIX=6))'

    if body.count(old) != 1 or 'SIM7600CE' in body:
        raise RuntimeError('INCOMING_PREFIX_RULE_UNEXPECTED')

    return body.replace(old, old + '\n ' + new, 1)

def outgoing(body):
    if not re.search(r'(?m)^exten\s*=>\s*_9X!,', body):
        raise RuntimeError('EXISTING_9_ROUTE_MISSING')
    if re.search(r'(?m)^exten\s*=>\s*_6X!,', body):
        raise RuntimeError('PREFIX_6_ALREADY_ASSIGNED')

    addition = """
exten => _6X!,1,NoOp(OutboundSMSviaSIM7600CEto${EXTEN:1})
 same => n,Gosub(sms-via-sim7600ce,s,1(${EXTEN:1}))
 same => n,Hangup()
"""
    return body.rstrip('\n') + '\n' + addition + '\n'

content = change_section(original, 'sms-in-to-100', incoming)
content = change_section(content, 'messages-from-100', outgoing)

content = content.rstrip() + """

; ===== SIM7600CE outbound SMS =====
[sms-via-sim7600ce]
exten => s,1,NoOp(SendSMSviaSIM7600CEto${ARG1})
 same => n,Set(DEST=${ARG1})
 same => n,ExecIf($["${DEST:0:3}"="+86"]?Set(DEST=${DEST:3}))
 same => n,NoOp(SIM7600CEdestinationnormalizedto${DEST})
 same => n,Set(SMSTXT=${MESSAGE(body)})
 same => n,QUECTEL_SEND_SMS(sim7600ce,${DEST},"${SMSTXT}")
 same => n,NoOp(SIM7600CESMSSENDSTATUS=${MESSAGE_SEND_STATUS})
 same => n,Return()
; ===== END SIM7600CE outbound SMS =====
"""

timestamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
backup = LAB / ('extensions-before-sim7600-sms-' + timestamp + '.conf')
shutil.copy2(str(LIVE), str(backup))
backup.chmod(0o600)

staged = []

try:
    for dest in (LIVE, EDIT):
        fd, temp = tempfile.mkstemp(
            prefix='.sim7600-sms-', dir=str(dest.parent))
        staged.append((temp, dest))
        with os.fdopen(fd, 'w', encoding='utf-8') as fp:
            fp.write(content)
            fp.flush()
            os.fsync(fp.fileno())

        st = dest.stat()
        os.chown(temp, st.st_uid, st.st_gid)
        os.chmod(temp, stat.S_IMODE(st.st_mode))

    for temp, dest in staged:
        os.replace(temp, str(dest))
finally:
    for temp, _ in staged:
        if os.path.exists(temp):
            os.unlink(temp)

print('SIM7600CE_SMS_ROUTE_INSTALLED=1')
print('PREFIX_6_ASSIGNED_TO_SIM7600CE=1')
print('PREFIX_7_8_9_PRESERVED=1')
print('V0_EDIT_SYNCED=1')
print('BACKUP=' + str(backup))
