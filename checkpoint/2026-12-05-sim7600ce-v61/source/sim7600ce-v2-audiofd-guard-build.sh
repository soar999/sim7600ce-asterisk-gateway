set -eu

echo "===== 1. 恢复V2源码基线 ====="
sh /lab/sim7600ce-fix-v2-build.sh

echo "===== 2. 修复空通道指针风险 ====="
python3 - <<'PY'
from pathlib import Path

p = Path(
    "/usr/src/asterisk-chan-quectel/src/monitor_thread.c"
)
s = p.read_text()

old = """        AST_LIST_TRAVERSE(&(pvt->chans), cpvt, entry) {
            ast_channel_set_fd(cpvt->channel, 0, pvt->audio_fd);
        }"""

new = """        AST_LIST_TRAVERSE(&(pvt->chans), cpvt, entry) {
            if (cpvt->channel && pvt->audio_fd >= 0) {
                ast_channel_set_fd(cpvt->channel, 0, pvt->audio_fd);
            }
        }"""

if s.count(old) != 1:
    raise SystemExit("AUDIO_FD_GUARD_CONTEXT_MISMATCH")

p.write_text(s.replace(old, new, 1))

print("AUDIO_FD_GUARD_APPLIED=1")
PY

echo "===== 3. 编译 ====="
cd /usr/src/asterisk-chan-quectel
cmake --build build -j2

SO=$(find build -type f -name chan_quectel.so -print -quit)
test -n "$SO"

OUT=/lab/sim7600ce-v2-audiofd-guard.so
cp "$SO" "$OUT"

echo "===== 4. 校验 ====="
test -s "$OUT"

if cmp -s \
    /lab/sim7600ce-chan-quectel-safe-v2.so \
    "$OUT"; then
    echo "GUARD_BINARY_UNCHANGED=1"
    exit 1
fi

sha256sum "$OUT"
echo "AUDIO_FD_GUARD_BUILD_OK=1"
