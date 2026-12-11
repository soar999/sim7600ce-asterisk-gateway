from pathlib import Path

p = Path("/usr/src/asterisk-chan-quectel/src/monitor_thread.c")
s = p.read_text()

def replace(old, new, label):
    global s
    n = s.count(old)
    if n != 1:
        raise RuntimeError(f"{label}: context count={n}")
    s = s.replace(old, new, 1)
    print(label + "=PASS")

# Only query during an unambiguous outgoing call setup.
# Caller must hold pvt->lock.
replace(
    "static void monitor_threadproc_pvt(struct pvt* const pvt)",
    """static int v5_ringback_pending(struct pvt* pvt)
{
    struct cpvt* call;
    struct cpvt* candidate = NULL;
    unsigned int total = 0;

    if (!pvt->is_simcom ||
        !pvt->initialized ||
        pvt->terminate_monitor ||
        !pvt->has_voice ||
        CONF_UNIQ(pvt, uac) != TRIBOOL_FALSE ||
        CONF_SHARED(pvt, multiparty)) {
        return 0;
    }

    AST_LIST_TRAVERSE(&pvt->chans, call, entry) {
        ++total;
        candidate = call;
    }

    return total == 1 &&
           candidate &&
           candidate->channel &&
           CPVT_DIR_OUTGOING(candidate) &&
           !CPVT_IS_LOCAL(candidate) &&
           candidate->simcom_atd_accepted &&
           CPVT_TEST_FLAG(candidate, CALL_FLAG_NEED_HANGUP) &&
           candidate->state == CALL_STATE_DIALING;
}

static void v5_ringback_query(struct pvt* pvt)
{
    if (!v5_ringback_pending(pvt)) {
        return;
    }

    /* Never stack CLCC behind an outstanding AT command. */
    if (at_queue_head_cmd(pvt)) {
        return;
    }

    if (at_enqueue_clcc(&pvt->sys_chan)) {
        ast_log(LOG_WARNING,
                "[%s] V5_CLCC_POLL_FAILED\\n",
                PVT_ID(pvt));
    } else {
        ast_log(LOG_NOTICE,
                "[%s] V5_CLCC_POLL\\n",
                PVT_ID(pvt));
    }
}

static int v5_ringback_query_taskproc(void* tpdata)
{
    return PVT_TASKPROC_TRYLOCK_AND_EXECUTE(
        tpdata, v5_ringback_query);
}

static void monitor_threadproc_pvt(struct pvt* const pvt)""",
    "V5_PENDING_CALL_GUARD"
)

replace(
    "    static const int RESPONSE_READ_TIMEOUT     = 10000;",
    """    static const int RESPONSE_READ_TIMEOUT     = 10000;
    static const int V5_RINGBACK_POLL_MS        = 1000;""",
    "V5_POLL_INTERVAL"
)

replace(
    "    int read_result = 0;\n    while (1) {",
    """    int read_result = 0;
    int v5_simcom_ready = 0;
    while (1) {""",
    "V5_MONITOR_STATE"
)

# When temporarily unable to lock a SimCom device,
# retry the monitor loop without injecting AT commands.
replace(
    """            int t = RESPONSE_READ_TIMEOUT;
            if (!at_wait(fd, &t)) {
                if (ast_taskprocessor_push(tps, at_enqueue_ping_taskproc, pvt)) {""",
    """            int t = v5_simcom_ready ?
                V5_RINGBACK_POLL_MS : RESPONSE_READ_TIMEOUT;

            if (!at_wait(fd, &t)) {
                if (v5_simcom_ready) {
                    continue;
                }
                if (ast_taskprocessor_push(tps, at_enqueue_ping_taskproc, pvt)) {""",
    "V5_LOCK_CONTENTION_GUARD"
)

# Snapshot call state only under the device lock.
# A short monitor wakeup is NOT an AT command timeout.
replace(
    """            if (at_queue_timeout(pvt, &t)) {
                is_cmd_timeout = 0;
            }

            ast_mutex_unlock(&pvt->lock);""",
    """            if (at_queue_timeout(pvt, &t)) {
                is_cmd_timeout = 0;
            }

            v5_simcom_ready = pvt->is_simcom &&
                             pvt->initialized;

            const int v5_pending =
                v5_ringback_pending(pvt);

            const int v5_short_cmd_wait =
                is_cmd_timeout && v5_pending &&
                t > V5_RINGBACK_POLL_MS;

            if (v5_short_cmd_wait) {
                t = V5_RINGBACK_POLL_MS;
            }

            ast_mutex_unlock(&pvt->lock);""",
    "V5_LOCKED_STATE_SNAPSHOT"
)

replace(
    """                } else if (!at_wait(fd, &t)) {
                    if (ast_taskprocessor_push(tps, cmd_timeout_taskproc, pvt)) {""",
    """                } else if (!at_wait(fd, &t)) {
                    if (v5_short_cmd_wait) {
                        continue;
                    }
                    if (ast_taskprocessor_push(tps, cmd_timeout_taskproc, pvt)) {""",
    "V5_PRESERVE_REAL_CMD_TIMEOUT"
)

# Only replace the idle wait during DIALING.
# ALERTING/ACTIVE retain original V4 behavior.
replace(
    """                t = RESPONSE_READ_TIMEOUT;
                if (!at_wait(fd, &t)) {
                    if (check_taskprocessor(tps, dev)) {""",
    """                t = v5_pending ?
                    V5_RINGBACK_POLL_MS :
                    RESPONSE_READ_TIMEOUT;

                if (!at_wait(fd, &t)) {
                    if (v5_pending) {
                        if (ast_taskprocessor_push(
                                tps,
                                v5_ringback_query_taskproc,
                                pvt)) {
                            ast_debug(5,
                                "[%s] V5 poll task enqueue failed\\n",
                                dev);
                        }
                        continue;
                    }

                    if (check_taskprocessor(tps, dev)) {""",
    "V5_DIALING_POLL_SCHEDULER"
)

p.write_text(s)

print("V5_ALL_PATCHES=PASS")
