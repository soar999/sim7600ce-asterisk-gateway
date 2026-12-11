from pathlib import Path

R = Path("/usr/src/asterisk-chan-quectel/src")

def replace(name, old, new, label):
    p = R / name
    s = p.read_text()
    n = s.count(old)
    if n != 1:
        raise RuntimeError(f"{label}: context count={n}")
    p.write_text(s.replace(old, new, 1))
    print(label + "=PASS")

def scoped(name, start, end, old, new, label):
    p = R / name
    s = p.read_text()
    a = s.index(start)
    b = s.index(end, a + len(start))
    part = s[a:b]
    n = part.count(old)
    if n != 1:
        raise RuntimeError(f"{label}: context count={n}")
    p.write_text(s[:a] + part.replace(old, new, 1) + s[b:])
    print(label + "=PASS")

# 1. Per-call tracking, zero initialized by ast_calloc.
replace(
    "cpvt.h",
    "    size_t simcom_pcm_bytes;",
    """    unsigned int simcom_atd_accepted;
    unsigned int simcom_call_idx_bound;
    unsigned int simcom_active_recheck;
    char simcom_dial_number[128];
    size_t simcom_pcm_bytes;""",
    "V4_CPVT_TRACKING"
)

# 2. Remember the destination of the queued ATD.
scoped(
    "at_command.c",
    "int at_enqueue_dial(",
    "int at_enqueue_answer(",
    "    CPVT_SET_FLAG(cpvt, CALL_FLAG_NEED_HANGUP);",
    """    if (pvt->is_simcom &&
        strlen(number) < sizeof(cpvt->simcom_dial_number)) {
        ast_copy_string(cpvt->simcom_dial_number, number,
                        sizeof(cpvt->simcom_dial_number));
    }

    CPVT_SET_FLAG(cpvt, CALL_FLAG_NEED_HANGUP);""",
    "V4_TRACK_DIAL_NUMBER"
)

# 3. Prevent a late ATD OK from reverting ACTIVE.
# If ACTIVE arrived before ATD OK, query CLCC once.
replace(
    "at_response.c",
    """        case CMD_AT_D:
            pvt->dialing = 1;
            cpvt_change_state(task->cpvt, CALL_STATE_DIALING, 0);""",
    """        case CMD_AT_D:
            if (pvt->is_simcom &&
                task->cpvt != &pvt->sys_chan &&
                task->cpvt->channel) {
                struct cpvt* const call = task->cpvt;

                call->simcom_atd_accepted = 1;

                if (call->state == CALL_STATE_INIT ||
                    call->state == CALL_STATE_DIALING) {
                    pvt->dialing = 1;
                    cpvt_change_state(call, CALL_STATE_DIALING, 0);
                }

                if (call->simcom_active_recheck) {
                    call->simcom_active_recheck = 0;

                    if (call->state == CALL_STATE_DIALING &&
                        !call->simcom_call_idx_bound) {
                        if (at_enqueue_clcc(&pvt->sys_chan)) {
                            ast_log(LOG_WARNING,
                                "[%s] V4_RECHECK_ACTIVE_FAILED\\n",
                                PVT_ID(pvt));
                        } else {
                            ast_log(LOG_NOTICE,
                                "[%s] V4_RECHECK_ACTIVE\\n",
                                PVT_ID(pvt));
                        }
                    }
                }
            } else {
                pvt->dialing = 1;
                cpvt_change_state(task->cpvt,
                                  CALL_STATE_DIALING, 0);
            }""",
    "V4_ATD_STATE_GUARD"
)

# 4. Bind unknown ACTIVE only to one unambiguous
# outgoing, attached, pending SimCom voice call.
scoped(
    "at_response.c",
    "static void handle_clcc(",
    "static void current_line(",
    """    int process_state = 1;

    if (cpvt) {""",
    """    int process_state = 1;

    if (!cpvt &&
        pvt->is_simcom &&
        CONF_UNIQ(pvt, uac) == TRIBOOL_FALSE &&
        pvt->has_voice &&
        !CONF_SHARED(pvt, multiparty) &&
        dir == CALL_DIR_OUTGOING &&
        mode == CLCC_CALL_TYPE_VOICE &&
        state == CALL_STATE_ACTIVE &&
        mpty == TRIBOOL_FALSE &&
        call_idx > 0 && call_idx <= MAX_CALL_IDX) {

        struct cpvt* candidate = NULL;
        struct cpvt* item;
        unsigned int total = 0;

        AST_LIST_TRAVERSE(&pvt->chans, item, entry) {
            ++total;
            candidate = item;
        }

        if (total == 1 && candidate &&
            candidate->channel &&
            CPVT_DIR_OUTGOING(candidate) &&
            !CPVT_IS_LOCAL(candidate) &&
            !candidate->simcom_call_idx_bound &&
            CPVT_TEST_FLAG(candidate, CALL_FLAG_NEED_HANGUP) &&
            (candidate->state == CALL_STATE_INIT ||
             candidate->state == CALL_STATE_DIALING) &&
            number && number[0] &&
            candidate->simcom_dial_number[0] &&
            !strcmp(number, candidate->simcom_dial_number)) {

            if (!candidate->simcom_atd_accepted) {
                candidate->simcom_active_recheck = 1;

                ast_log(LOG_NOTICE,
                    "[%s] V4_DEFER_ACTIVE idx=%u\\n",
                    PVT_ID(pvt), call_idx);
                return;
            }

            ast_log(LOG_NOTICE,
                "[%s] V4_BIND_ACTIVE old=%d new=%u\\n",
                PVT_ID(pvt), candidate->call_idx, call_idx);

            candidate->call_idx = (short)call_idx;
            candidate->simcom_call_idx_bound = 1;
            cpvt = candidate;
        }
    }

    if (cpvt) {""",
    "V4_ACTIVE_INDEX_BIND"
)

# 5. Remember indexes already confirmed by modem events.
scoped(
    "at_response.c",
    "static void handle_clcc(",
    "static void current_line(",
    """        if (process_state) {
            process_state = cpvt_change_state(cpvt, state, 0);
        }""",
    """        if (process_state) {
            if (pvt->is_simcom && cpvt->channel &&
                dir == CALL_DIR_OUTGOING &&
                (state == CALL_STATE_DIALING ||
                 state == CALL_STATE_ALERTING ||
                 state == CALL_STATE_ACTIVE)) {
                cpvt->simcom_call_idx_bound = 1;
            }
            process_state = cpvt_change_state(cpvt, state, 0);
        }""",
    "V4_KNOWN_INDEX_TRACK"
)

scoped(
    "at_response.c",
    "static void handle_clcc(",
    "static void current_line(",
    """                    cpvt->call_idx = (short)call_idx;
                    process_state  = cpvt_change_state(cpvt, state, 0);""",
    """                    cpvt->call_idx = (short)call_idx;
                    if (pvt->is_simcom && cpvt->channel &&
                        CPVT_DIR_OUTGOING(cpvt)) {
                        cpvt->simcom_call_idx_bound = 1;
                    }
                    process_state = cpvt_change_state(cpvt, state, 0);""",
    "V4_EXISTING_BIND_TRACK"
)

print("V4_ALL_PATCHES=PASS")
