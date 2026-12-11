#!/bin/sh
# SIM7600CE-T M22 / chan_quectel e1c02775: combined one-pass experimental update.
# Never modifies production qdc507-hardware. Run as root only on the NAS after reviewing.
set -eu
L=/volume2/docker/asterisk/qdc507-16k-lab
C=sim7600ce-asterisk
M=/usr/lib/asterisk/modules/chan_quectel.so
BUILDER=sim7600ce-upstream-builder:debug
OLD_SHA=520eeea0e945240b7463e03eda9bb335cd30788de0e854e0519ac86eb8e04199
NEW="$L/sim7600ce-v3-onepass-20261118.so"
BACKUP="$L/sim7600ce-before-v3-onepass-20261118.so"
PATCH="$L/sim7600ce-v3-onepass-20261118-patch.py"
MODE=${1:-deploy}
case "$MODE" in deploy|--build-only) ;; *) echo 'USAGE: sh script.sh [--build-only]'; exit 2 ;; esac
mkdir -p "$L"

cat > "$PATCH" <<'PY'
from pathlib import Path

root = Path('/usr/src/asterisk-chan-quectel/src')
lab = Path('/lab')

def replace_once(name, old, new, label):
    p = root / name
    s = p.read_text()
    count = s.count(old)
    if count != 1:
        raise RuntimeError(f'{label}_CONTEXT_MISMATCH={count}')
    p.write_text(s.replace(old, new, 1))
    print(f'{label}_OK=1')

def scoped_replace(name, begin, end, old, new, label):
    p = root / name
    s = p.read_text()
    a = s.index(begin)
    b = s.index(end, a)
    part = s[a:b]
    count = part.count(old)
    if count != 1:
        raise RuntimeError(f'{label}_CONTEXT_MISMATCH={count}')
    p.write_text(s[:a] + part.replace(old, new, 1) + s[b:])
    print(f'{label}_OK=1')

# PVT counters for one completed, internally-generated AT+CLCC response.
replace_once('chan_quectel.h',
    '    unsigned long channel_instance;',
    '    unsigned int simcom_clcc_rows;\n'
    '    unsigned int simcom_chup_retries;\n'
    '    unsigned long channel_instance;',
    'PVT_CLCC_COUNTERS')

# PCM partial-read continuity: per SIP call, not shared across calls.
replace_once('cpvt.h',
    '    void* buffer;           /*!< audio read buffer */',
    '    void* buffer;           /*!< audio read buffer */\n'
    '    size_t simcom_pcm_bytes; /*!< accumulated 16-bit PCM bytes */',
    'CPVT_PCM_ACCUM')

# Protect a detached SIP channel when a USB PCM device is reopened; discard
# stale partial data that belonged to the previous USB file descriptor.
replace_once('monitor_thread.c',
    '        AST_LIST_TRAVERSE(&(pvt->chans), cpvt, entry) {\n'
    '            ast_channel_set_fd(cpvt->channel, 0, pvt->audio_fd);\n'
    '        }',
    '        AST_LIST_TRAVERSE(&(pvt->chans), cpvt, entry) {\n'
    '            if (pvt->is_simcom) {\n'
    '                cpvt->simcom_pcm_bytes = 0;\n'
    '            }\n'
    '            if (cpvt->channel && pvt->audio_fd >= 0) {\n'
    '                ast_channel_set_fd(cpvt->channel, 0, pvt->audio_fd);\n'
    '            }\n'
    '        }',
    'AUDIO_FD_GUARD')

# SIM7600 often does not answer a CCLK/AT heartbeat while a cellular call is
# active. Do not inject periodic pings in that interval. A detached leftover
# call instead triggers a (serially queued) CLCC reconciliation.
replace_once('at_command.c',
    'static void at_enqueue_ping_sys_chan(struct pvt* pvt) { at_enqueue_ping(&pvt->sys_chan); }',
    '''static void at_enqueue_ping_sys_chan(struct pvt* pvt)
{
    if (pvt->is_simcom) {
        struct cpvt* call;
        int attached = 0;
        int detached = 0;
        AST_LIST_TRAVERSE(&pvt->chans, call, entry) {
            if (call->channel) {
                attached = 1;
            } else {
                detached = 1;
            }
        }
        if (attached) {
            return; /* Never interrupt a live SIP call with a periodic AT ping */
        }
        if (detached) {
            at_enqueue_clcc(&pvt->sys_chan);
            return;
        }
    }
    at_enqueue_ping(&pvt->sys_chan);
}''',
    'SIMCOM_PING_GUARD')

# Appending a CLCC behind CHUP is essential: both should not be inserted at
# queue-head priority, which can reverse their order under other AT traffic.
scoped_replace('at_command.c',
    'int at_enqueue_clcc(struct cpvt* cpvt)',
    'int at_enqueue_conference(struct cpvt* cpvt)',
    'if (at_queue_insert_const(cpvt, &cmd, 1u, 1)) {',
    'if (at_queue_insert_const(cpvt, &cmd, 1u, cpvt->pvt->is_simcom ? 0 : 1)) {',
    'SIMCOM_CLCC_ORDER')

# A reconciliation is requested on every SIP hangup, even when a CHUP was
# already sent or NEED_HANGUP had been cleared by an earlier state change.
scoped_replace('channel.c',
    'static int channel_hangup(struct ast_channel* channel)',
    'static int channel_answer(struct ast_channel* channel)',
    '        cpvt->channel = NULL;',
    '''        cpvt->channel = NULL;
        if (pvt->is_simcom && at_enqueue_clcc(&pvt->sys_chan)) {
            ast_log(LOG_WARNING, "[%s] V3 CLCC query enqueue failed after SIP hangup\\n", PVT_ID(pvt));
        }''',
    'POST_HANGUP_CLCC')

# USB/TTY read may return less than a 20-ms PCM frame. Preserve fragments and
# suppress artificial full-silence frames for every short USB read.
replace_once('channel.c',
    '    const int res = read(fd, buf, frame_size);',
    '''    if (pvt->is_simcom && CPVT_IS_MASTER(cpvt) && frame_size > 0) {
        size_t have = cpvt->simcom_pcm_bytes;
        if (have >= frame_size) {
            have = 0;
        }
        const ssize_t got = read(fd, (char*)buf + have, frame_size - have);
        if (got <= 0) {
            if (got < 0 && errno != EAGAIN && errno != EINTR) {
                ast_debug(1, "[%s][TTY] SIM7600 PCM read: %s\\n", PVT_ID(pvt), strerror(errno));
                cpvt->simcom_pcm_bytes = 0;
                return NULL;
            }
            return &ast_null_frame;
        }
        PVT_STAT(pvt, a_read_bytes) += got;
        have += (size_t)got;
        cpvt->simcom_pcm_bytes = have;
        if (have < frame_size) {
            PVT_STAT(pvt, read_sframes)++;
            return &ast_null_frame;
        }
        cpvt->simcom_pcm_bytes = 0;
        PVT_STAT(pvt, read_frames)++;
        if (CPVT_TEST_FLAG(cpvt, CALL_FLAG_MULTIPARTY)) {
            write_conference(pvt, buf, frame_size);
        }
        return cpvt_prepare_voice_frame(cpvt, buf, frame_size / sizeof(int16_t), fmt);
    }
    const int res = read(fd, buf, frame_size);''',
    'SIMCOM_PCM_REASSEMBLY')

replace_once('channel.c',
    'f_ret:\n    if (f == NULL || f->frametype == AST_FRAME_NULL) {',
    'f_ret:\n    if (f == &ast_null_frame) {\n        return f;\n    }\n'
    '    if (f == NULL || f->frametype == AST_FRAME_NULL) {',
    'PCM_SHORT_READ_NO_SILENCE')

# Previously, each +CLCC row cleared the ALIVE bits independently. For SimCom
# clear once on the first row of an internal query, and mark subsequent rows.
replace_once('at_response.c',
    '    struct cpvt* cpvt;\n'
    '    AST_LIST_TRAVERSE(&pvt->chans, cpvt, entry) {\n'
    '        CPVT_RESET_FLAG(cpvt, CALL_FLAG_ALIVE);\n'
    '    }\n\n'
    '    RAII_VAR(struct ast_str*, line, ast_str_create(LINE_DEF_LEN), ast_free);',
    '    if (!pvt->is_simcom) {\n'
    '        struct cpvt* cpvt;\n'
    '        AST_LIST_TRAVERSE(&pvt->chans, cpvt, entry) {\n'
    '            CPVT_RESET_FLAG(cpvt, CALL_FLAG_ALIVE);\n'
    '        }\n'
    '    }\n\n'
    '    RAII_VAR(struct ast_str*, line, ast_str_create(LINE_DEF_LEN), ast_free);',
    'SIMCOM_CLCC_FLAG_SNAPSHOT')

scoped_replace('at_response.c',
    'int at_response(struct pvt* const pvt,',
    '        case RES_CCWA:',
    '        case RES_CLCC:\n            return at_response_clcc(pvt, response);',
    '''        case RES_CLCC:
            if (pvt->is_simcom && ecmd && ecmd->cmd == CMD_AT_CLCC) {
                if (pvt->simcom_clcc_rows == 0) {
                    struct cpvt* call;
                    AST_LIST_TRAVERSE(&pvt->chans, call, entry) {
                        CPVT_RESET_FLAG(call, CALL_FLAG_ALIVE);
                    }
                }
                ++pvt->simcom_clcc_rows;
            }
            return at_response_clcc(pvt, response);''',
    'SIMCOM_CLCC_ROW_TRACKING')

# In the CLCC OK branch, only detached calls missing from an authoritative
# completed result can be freed. If a detached call remains on the modem,
# queue a bounded retry of CHUP and a verification CLCC.
p = root / 'at_response.c'
s = p.read_text()
a = s.index('static int at_response_ok(')
b = s.index('static int at_response_error(', a)
section = s[a:b]
old = '        case CMD_AT_CLCC:\n'
if section.count(old) != 1:
    raise RuntimeError('CLCC_OK_CASE_CONTEXT_MISMATCH')
section = section.replace(old, '', 1)
new_case = '''        case CMD_AT_CLCC: {
            if (pvt->is_simcom) {
                const unsigned int rows = pvt->simcom_clcc_rows;
                unsigned int released = 0;
                unsigned int attached = 0;
                unsigned int detached = 0;
                struct cpvt* call;
                AST_LIST_TRAVERSE_SAFE_BEGIN(&pvt->chans, call, entry) {
                    if (call->channel) {
                        ++attached;
                    } else if (rows == 0 || !CPVT_TEST_FLAG(call, CALL_FLAG_ALIVE)) {
                        cpvt_change_state(call, CALL_STATE_RELEASED,
                                          AST_CAUSE_NORMAL_CLEARING);
                        ++released;
                    } else {
                        ++detached;
                    }
                }
                AST_LIST_TRAVERSE_SAFE_END;
                pvt->simcom_clcc_rows = 0;
                if (!detached) {
                    pvt->simcom_chup_retries = 0;
                } else if (!attached && detached == 1 &&
                           pvt->simcom_chup_retries < 2) {
                    ++pvt->simcom_chup_retries;
                    if (at_enqueue_hangup(&pvt->sys_chan, 0,
                                          AST_CAUSE_NORMAL_CLEARING)) {
                        ast_log(LOG_WARNING, "[%s] V3 CHUP retry enqueue failed\\n", PVT_ID(pvt));
                    } else {
                        at_enqueue_clcc(&pvt->sys_chan);
                    }
                }
                ast_log(LOG_NOTICE, "[%s] V3_CLCC rows=%u released=%u stale=%u retry=%u\\n",
                        PVT_ID(pvt), rows, released, detached,
                        pvt->simcom_chup_retries);
            }
            at_ok_response_dbg(3, pvt, ecmd, NULL);
            break;
        }
'''
needle = '        case CMD_AT_FINAL:\n'
if section.count(needle) != 1:
    raise RuntimeError('CLCC_OK_INSERT_CONTEXT_MISMATCH')
section = section.replace(needle, new_case + needle, 1)
s = s[:a] + section + s[b:]
p.write_text(s)
print('SIMCOM_CLCC_COMPLETION_OK=1')

# Never reuse the row count after an ERROR or TIMEOUT.
p = root / 'at_response.c'
s = p.read_text()
a = s.index('static int at_response_error(')
needle = '    if (!ecmd) {'
section = s[a:]
if section.count(needle) < 1:
    raise RuntimeError('CLCC_ERROR_CONTEXT_MISMATCH')
section = section.replace(needle,
    '''    if (pvt->is_simcom && ecmd && ecmd->cmd == CMD_AT_CLCC) {
        pvt->simcom_clcc_rows = 0;
    }
    if (!ecmd) {''', 1)
p.write_text(s[:a] + section)
print('SIMCOM_CLCC_ERROR_CLEAR_OK=1')

for src in ('chan_quectel.h', 'cpvt.h', 'channel.c', 'at_command.c',
            'at_response.c', 'monitor_thread.c', 'chan_quectel.c'):
    (lab / f'sim7600ce-v3-{src}').write_text((root / src).read_text())
print('SIM7600_V3_ALL_PATCHES_OK=1')
PY

echo '===== 1. 前置条件 ====='
test -f "$L/sim7600ce-fix-v2-build.sh" || { echo 'MISSING_BASELINE_V2_SCRIPT'; exit 1; }
docker image inspect "$BUILDER" >/dev/null
test -f "$L/sim7600ce-v2-audiofd-guard.so"
RUNNING=$(docker inspect -f '{{.State.Running}}' "$C")
test "$RUNNING" = true || { echo 'SIM_CONTAINER_NOT_RUNNING'; exit 1; }
CH=$(docker exec "$C" asterisk -rx 'core show channels concise')
if [ -n "$CH" ]; then echo 'ACTIVE_SIP_CHANNELS_ABORT'; exit 1; fi
CURRENT=$(docker exec "$C" sha256sum "$M" | awk '{print $1}')
echo "CURRENT_SHA256=$CURRENT"
test "$CURRENT" = "$OLD_SHA" || { echo 'UNEXPECTED_DRIVER_VERSION_ABORT'; exit 1; }

echo '===== 2. 离线构建全部补丁 ====='
docker run --rm --network none \
  -v "$L:/lab" \
  --entrypoint /bin/sh "$BUILDER" -ec '
    sh /lab/sim7600ce-fix-v2-build.sh
    python3 /lab/sim7600ce-v3-onepass-20261118-patch.py
    cd /usr/src/asterisk-chan-quectel
    cmake --build build -j2
    cp "$(find build -type f -name chan_quectel.so -print -quit)" /lab/sim7600ce-v3-onepass-20261118.so
    test -s /lab/sim7600ce-v3-onepass-20261118.so
    sha256sum /lab/sim7600ce-v3-onepass-20261118.so
    echo V3_COMBINED_BUILD_OK=1
  '
test -s "$NEW"
NEW_SHA=$(sha256sum "$NEW" | awk '{print $1}')
test "$NEW_SHA" != "$OLD_SHA"
printf 'BASE=%s\nTARGET=%s\n' "$OLD_SHA" "$NEW_SHA" > "$L/sim7600ce-v3-onepass-20261118.manifest"
echo "V3_COMBINED_SHA256=$NEW_SHA"
if [ "$MODE" = --build-only ]; then echo 'BUILD_ONLY_COMPLETE=1'; exit 0; fi

echo '===== 3. 部署前二次确认 ====='
CH2=$(docker exec "$C" asterisk -rx 'core show channels concise')
if [ -n "$CH2" ]; then echo 'CALL_STARTED_DURING_BUILD_ABORT'; exit 1; fi
CURRENT2=$(docker exec "$C" sha256sum "$M" | awk '{print $1}')
test "$CURRENT2" = "$OLD_SHA" || { echo 'DRIVER_CHANGED_DURING_BUILD_ABORT'; exit 1; }
echo '===== 4. 备份 + 安装，失败自动回退 ====='
docker cp "$C:$M" "$BACKUP"
test "$(sha256sum "$BACKUP" | awk '{print $1}')" = "$OLD_SHA"
SWITCHED=0
cleanup() {
  code=$1
  trap - EXIT
  if [ "$code" -ne 0 ] && [ "$SWITCHED" -eq 1 ]; then
    echo 'DEPLOY_FAILED_ROLLING_BACK=1'
    docker stop -t 20 "$C" || true
    docker cp "$BACKUP" "$C:$M" || true
    docker start "$C" || true
    sleep 8
    docker exec "$C" asterisk -rx 'quectel start sim7600ce' || true
    echo 'ROLLBACK_ATTEMPTED=1'
  fi
  exit "$code"
}
trap 'cleanup $?' EXIT
SWITCHED=1
docker stop -t 20 "$C"
docker cp "$NEW" "$C:$M"
docker start "$C"
sleep 8
INSTALLED=$(docker exec "$C" sha256sum "$M" | awk '{print $1}')
test "$INSTALLED" = "$NEW_SHA"
docker exec "$C" asterisk -rx 'quectel start sim7600ce'
READY=0
n=0
while [ "$n" -lt 8 ]; do
  sleep 5
  STATE=$(docker exec "$C" asterisk -rx 'quectel show devices' | awk '$1 == "sim7600ce" {print $3; exit}')
  echo "SIM7600_STATE=$STATE"
  if [ "$STATE" = Free ]; then READY=1; break; fi
  n=$((n+1))
done
test "$READY" -eq 1

echo '===== 4. 安装校验 ====='
docker inspect "$C" --format 'STATUS={{.State.Status}} EXIT={{.State.ExitCode}}'
echo "NEW_SHA256=$NEW_SHA"
echo 'V3_ONEPASS_DEPLOY_OK=1'
