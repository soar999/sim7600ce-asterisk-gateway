set -eu

python3 - <<'PY'
from pathlib import Path

root = Path("/usr/src/asterisk-chan-quectel/src")

# V1：安全遍历通话链表
p = root / "chan_quectel.c"
s = p.read_text()

old = "AST_LIST_TRAVERSE(&(pvt->chans), cpvt, entry)"
new = "AST_LIST_TRAVERSE_SAFE_BEGIN(&(pvt->chans), cpvt, entry)"

start = s.index("void pvt_disconnect(")
end = s.index("if (pvt->initialized)", start)
section = s[start:end]

if section.count(old) != 1:
    raise SystemExit("V1_CONTEXT_MISMATCH")

section = section.replace(old, new, 1)
section = section.replace(
    "            cpvt_change_state(cpvt, CALL_STATE_RELEASED, AST_CAUSE_NORMAL_UNSPECIFIED);\n        }",
    "            cpvt_change_state(cpvt, CALL_STATE_RELEASED, AST_CAUSE_NORMAL_UNSPECIFIED);\n        }\n        AST_LIST_TRAVERSE_SAFE_END;",
    1
)

s = s[:start] + section + s[end:]
p.write_text(s)

# V2：在处理 AT 超时前保存命令标志
p = root / "monitor_thread.c"
s = p.read_text()

start = s.index("static void cmd_timeout(")
end = s.index("static int cmd_timeout_taskproc(", start)

section = s[start:end]

needle = "    if (at_response(pvt, &pvt->empty_str, RES_TIMEOUT))"
flag = "    if (ecmd->flags & ATQ_CMD_FLAG_IGNORE)"

if section.count(needle) != 1 or section.count(flag) != 1:
    raise SystemExit("V2_CONTEXT_MISMATCH")

section = section.replace(
    needle,
    "    const unsigned int saved_flags = ecmd->flags;\n\n" + needle,
    1
)
section = section.replace(
    flag,
    "    if (saved_flags & ATQ_CMD_FLAG_IGNORE)",
    1
)

s = s[:start] + section + s[end:]
p.write_text(s)

print("V1_V2_PATCH_APPLIED=1")
PY

cd /usr/src/asterisk-chan-quectel
cmake --build build -j2

SO=$(find build -type f -name chan_quectel.so -print -quit)
test -n "$SO"

cp "$SO" /lab/sim7600ce-chan-quectel-safe-v2.so

sha256sum /lab/sim7600ce-chan-quectel-safe-v2.so
echo "V2_BUILD_OK=1"
