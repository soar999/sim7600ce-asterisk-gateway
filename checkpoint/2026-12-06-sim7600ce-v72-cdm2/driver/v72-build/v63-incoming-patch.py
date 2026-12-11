from pathlib import Path
import hashlib
import difflib

R = Path('src')
P = R / 'at_response.c'

def snapshot():
    return {
        str(p): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in R.rglob('*') if p.is_file()
    }

before = snapshot()
old = P.read_text()
s = old

assert 'V4_BIND_ACTIVE' in s
assert 'V3_CLCC' in s
assert 'V62_PCM_RX_REALIGNED' in (
    R / 'channel.c'
).read_text()

def replace(a, b, label):
    global s
    assert s.count(a) == 1, label
    s = s.replace(a, b, 1)
    print(label + '=PASS')

anchor = (
    'static int at_response_cring('
    'struct pvt* const pvt, '
    'const struct ast_str* const response)'
)

helper = r'''
/* V63: supplementary incoming-call discovery. */
static void v63_incoming_probe(struct pvt* pvt)
{
    if (!pvt->is_simcom ||
        !pvt->initialized ||
        pvt->terminate_monitor ||
        !pvt->has_voice ||
        CONF_UNIQ(pvt, uac) != TRIBOOL_FALSE ||
        CONF_SHARED(pvt, multiparty) ||
        !pvt_enabled(pvt) ||
        !AST_LIST_EMPTY(&pvt->chans) ||
        at_queue_head_cmd(pvt)) {
        return;
    }

    if (at_enqueue_clcc(&pvt->sys_chan)) {
        ast_log(LOG_WARNING,
            "[%s] V63_RING_CLCC_FAILED\n",
            PVT_ID(pvt));
    } else {
        ast_log(LOG_NOTICE,
            "[%s] V63_RING_CLCC\n",
            PVT_ID(pvt));
    }
}

'''

replace(anchor, helper + anchor, 'V63_PROBE')

replace(
    r'''        case RES_RING:
            ast_debug(2, "[%s] Receive RING\n", PVT_ID(pvt));
            break;''',
    r'''        case RES_RING:
            ast_debug(2, "[%s] Receive RING\n", PVT_ID(pvt));
            v63_incoming_probe(pvt);
            break;''',
    'V63_RING'
)

replace(
    r'''    ast_debug(2, "[%s] Receive RING: %s\n", PVT_ID(pvt), ring_type);
    return 0;''',
    r'''    ast_debug(2, "[%s] Receive RING: %s\n", PVT_ID(pvt), ring_type);
    if (ring_type && !strcmp(ring_type, "VOICE")) {
        v63_incoming_probe(pvt);
    }
    return 0;''',
    'V63_CRING'
)

# Do not create duplicate incoming channels
# when CLCC reports an existing call index.

a = s.index('static void handle_clcc(')
b = s.index('static void current_line(', a)

part = s[a:b]

needle = 'if (pvt_enabled(pvt)) {'

assert part.count(needle) == 2

part = part.replace(
    needle,
    'if (pvt_enabled(pvt) && '
    '(!pvt->is_simcom || !cpvt)) {'
)

s = s[:a] + part + s[b:]

print('V63_DEDUP=PASS')

# Audit only: never send duplicate missed-call messages.

replace(
    '        case RES_MISSED_CALL:\n',
    '',
    'V63_MISSED_REMOVE'
)

replace(
    '        case RES_OK:\n'
    '            at_response_ok(pvt, at_res, task, ecmd);',
    r'''        case RES_MISSED_CALL:
            if (pvt->is_simcom) {
                ast_log(LOG_NOTICE,
                    "[%s] V63_MODEM_MISSED_CALL\n",
                    PVT_ID(pvt));
            }
            return 0;

        case RES_OK:
            at_response_ok(pvt, at_res, task, ecmd);''',
    'V63_MISSED_AUDIT'
)

P.write_text(s)

after = snapshot()

assert before.keys() == after.keys()

changed = sorted(
    p for p in before if before[p] != after[p]
)

print('CHANGED_FILES=', changed)

assert changed == ['src/at_response.c']

Path('/out/v63-incoming.diff').write_text(
    ''.join(difflib.unified_diff(
        old.splitlines(True),
        s.splitlines(True),
        fromfile='a/src/at_response.c',
        tofile='b/src/at_response.c'
    ))
)

print('V63_SOURCE_SCOPE=PASS')
