set -eu

SRC=/usr/src/asterisk-chan-quectel/src/chan_quectel.c

python3 - <<'PY'
from pathlib import Path

p = Path(
    "/usr/src/asterisk-chan-quectel/src/chan_quectel.c"
)
s = p.read_text()

old = """        AST_LIST_TRAVERSE(&(pvt->chans), cpvt, entry) {
            at_hangup_immediately(cpvt, AST_CAUSE_NORMAL_UNSPECIFIED);
            CPVT_RESET_FLAG(cpvt, CALL_FLAG_NEED_HANGUP);
            cpvt_change_state(cpvt, CALL_STATE_RELEASED, AST_CAUSE_NORMAL_UNSPECIFIED);
        }"""

new = """        AST_LIST_TRAVERSE_SAFE_BEGIN(&(pvt->chans), cpvt, entry) {
            at_hangup_immediately(cpvt, AST_CAUSE_NORMAL_UNSPECIFIED);
            CPVT_RESET_FLAG(cpvt, CALL_FLAG_NEED_HANGUP);
            cpvt_change_state(cpvt, CALL_STATE_RELEASED, AST_CAUSE_NORMAL_UNSPECIFIED);
        }
        AST_LIST_TRAVERSE_SAFE_END;"""

if s.count(old) != 1:
    raise SystemExit("PATCH_CONTEXT_MISMATCH=1")

p.write_text(s.replace(old, new, 1))
print("PATCH_APPLIED=1")
PY

echo "===== 3. 编译驱动 ====="
cd /usr/src/asterisk-chan-quectel

cmake --build build -j2

SO=$(find build -type f \
    -name chan_quectel.so -print -quit)

test -n "$SO"

cp "$SO" /lab/sim7600ce-chan-quectel-safe-v1.so

echo "===== 4. 校验新驱动 ====="
sha256sum \
    /out/chan_quectel.so \
    /lab/sim7600ce-chan-quectel-safe-v1.so

if cmp -s /out/chan_quectel.so \
    /lab/sim7600ce-chan-quectel-safe-v1.so; then
    echo "PATCH_BINARY_UNCHANGED=1"
    exit 1
fi

echo "PATCH_BUILD_OK=1"
