set -eu

# 从原版源码重新应用 V1、V2，不在运行中的容器修改
sh /lab/sim7600ce-fix-v2-build.sh

python3 - <<'PY'
from pathlib import Path

root = Path("/usr/src/asterisk-chan-quectel/src")

def once(text, old, new, tag):
    count = text.count(old)
    if count != 1:
        raise SystemExit(f"{tag}_CONTEXT_MISMATCH={count}")
    return text.replace(old, new, 1)

# 记录挂断后的 CLCC 查询结果
p = root / "chan_quectel.h"
s = p.read_text()
s = once(
    s,
    "    unsigned long channel_instance;",
    """    unsigned int simcom_clcc_pending;
    unsigned int simcom_clcc_rows;
    unsigned long channel_instance;""",
    "PVT_FIELDS"
)
p.write_text(s)

p = root / "at_response.c"
s = p.read_text()

# 原版普通 OK 分支中的 CLCC 单独处理
start = s.index("static int at_response_ok(")
end = s.index("        case CMD_AT_FINAL:", start)
part = s[start:end]

part = once(
    part,
    "        case CMD_AT_CLCC:\n",
    "",
    "CLCC_OLD_OK"
)
s = s[:start] + part + s[end:]

clcc_ok = """        case CMD_AT_CLCC: {
            if (pvt->is_simcom && pvt->simcom_clcc_pending) {
                unsigned int released = 0;
                unsigned int rows = pvt->simcom_clcc_rows;
                pvt->simcom_clcc_pending = 0;

                if (rows == 0) {
                    struct cpvt* call;
                    AST_LIST_TRAVERSE_SAFE_BEGIN(
                        &pvt->chans, call, entry) {
                        if (call->channel ||
                            call->state == CALL_STATE_RELEASED) {
                            continue;
                        }
                        cpvt_change_state(
                            call, CALL_STATE_RELEASED,
                            AST_CAUSE_NORMAL_CLEARING);
                        ++released;
                    }
                    AST_LIST_TRAVERSE_SAFE_END;
                }

                ast_log(LOG_NOTICE,
                    "[%s] V3A_CLCC rows:%u released:%u\\n",
                    PVT_ID(pvt), rows, released);
            }
            break;
        }

"""

# 限定在 at_response_ok() 中修改，不触碰错误处理函数
limit = s.index(
    "static int at_response_error(",
    s.index("static int at_response_ok(")
)
ok_source = s[:limit]
remaining = s[limit:]

ok_source = once(
    ok_source,
    "        case CMD_AT_FINAL:\n",
    clcc_ok + "        case CMD_AT_FINAL:\n",
    "CLCC_NEW_OK"
)

s = ok_source + remaining

# 仅对 SimCOM 在 CHUP 成功后发起 CLCC
old = """            CPVT_RESET_FLAG(task->cpvt, CALL_FLAG_NEED_HANGUP);
            at_ok_response_dbg(1, pvt, ecmd, "Successful hangup for call idx:%d", task->cpvt->call_idx);
            break;"""

new = """            CPVT_RESET_FLAG(task->cpvt, CALL_FLAG_NEED_HANGUP);
            at_ok_response_dbg(1, pvt, ecmd, "Successful hangup for call idx:%d", task->cpvt->call_idx);

            if (pvt->is_simcom &&
                ecmd->cmd == CMD_AT_CHUP) {
                pvt->simcom_clcc_pending = 1;
                pvt->simcom_clcc_rows = 0;
                if (at_enqueue_clcc(&pvt->sys_chan)) {
                    pvt->simcom_clcc_pending = 0;
                    ast_log(LOG_WARNING,
                        "[%s] V3A_CLCC_ENQUEUE_FAILED\\n",
                        PVT_ID(pvt));
                }
            }
            break;"""

s = once(s, old, new, "POST_CHUP")

# 只统计当前驱动 CLCC 查询返回的通话条目
old = """        case RES_CLCC:
            return at_response_clcc(pvt, response);"""

new = """        case RES_CLCC:
            if (pvt->is_simcom &&
                pvt->simcom_clcc_pending &&
                ecmd && ecmd->cmd == CMD_AT_CLCC) {
                ++pvt->simcom_clcc_rows;
            }
            return at_response_clcc(pvt, response);"""

s = once(s, old, new, "CLCC_ROWS")

# 查询失败时不得清理通话
old = """        case RES_TIMEOUT:
            return at_response_error(pvt, at_res, task, ecmd);"""

new = """        case RES_TIMEOUT:
            if (ecmd && ecmd->cmd == CMD_AT_CLCC) {
                pvt->simcom_clcc_pending = 0;
            }
            return at_response_error(pvt, at_res, task, ecmd);"""

s = once(s, old, new, "CLCC_FAILURE")
p.write_text(s)

print("V3A_PATCH_APPLIED=1")
PY

cd /usr/src/asterisk-chan-quectel
cmake --build build -j2

SO=$(find build -type f -name chan_quectel.so -print -quit)
test -n "$SO"

cp "$SO" /lab/sim7600ce-v3a-clcc.so

echo "===== 驱动校验 ====="
sha256sum \
  /lab/sim7600ce-chan-quectel-safe-v2.so \
  /lab/sim7600ce-v3a-clcc.so

if cmp -s \
  /lab/sim7600ce-chan-quectel-safe-v2.so \
  /lab/sim7600ce-v3a-clcc.so; then
    echo "V3A_UNCHANGED=1"
    exit 1
fi

echo "V3A_BUILD_OK=1"
