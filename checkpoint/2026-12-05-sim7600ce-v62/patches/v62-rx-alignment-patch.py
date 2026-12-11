from pathlib import Path

root = Path("/usr/src/asterisk-chan-quectel/src")

def patch(name, old, new):
    p = root / name
    s = p.read_text()

    if s.count(old) != 1:
        raise RuntimeError(
            "CONTEXT_MISMATCH " + name
        )

    p.write_text(s.replace(old, new, 1))
    print("PATCH_OK=" + name)

# Dedicated PCM accumulator with one-byte lookahead.
patch(
    "cpvt.h",
    "    size_t simcom_pcm_bytes; /*!< accumulated 16-bit PCM bytes */",
    """    size_t simcom_pcm_bytes; /*!< accumulated PCM bytes */
    unsigned char simcom_rx_alignbuf[641];
    unsigned int simcom_rx_votes;
    unsigned int simcom_rx_corrections;"""
)

# Reset detector whenever the audio FD is reopened.
patch(
    "monitor_thread.c",
    "                cpvt->simcom_pcm_bytes = 0;",
    """                cpvt->simcom_pcm_bytes = 0;
                cpvt->simcom_rx_votes = 0;"""
)

# Compare adjacent-sample roughness at two byte phases.
helper = r'''
/* V62: conservative PCM16 byte-phase detector. */

static double v62_pcm_roughness(
    const unsigned char* data,
    double* energy)
{
    double sum = 0.0;
    double diff = 0.0;
    int prev = 0;

    for (unsigned i = 0; i < 320; ++i) {
        unsigned u = (unsigned)data[2*i] |
                     ((unsigned)data[2*i+1] << 8);

        int x = u >= 32768u ?
                (int)u - 65536 : (int)u;

        sum += (double)x * x;

        if (i) {
            double d = (double)x - prev;
            diff += d * d;
        }

        prev = x;
    }

    *energy = sum / 320.0;

    return (diff / 319.0) / (*energy + 1.0);
}

static int v62_pcm_shift_evidence(
    const unsigned char* data)
{
    double e0, e1;

    double q0 = v62_pcm_roughness(data, &e0);
    double q1 = v62_pcm_roughness(data + 1, &e1);

    return e0 > 65536.0 &&
           e1 > 16.0 &&
           e0 > 64.0 * e1 &&
           q0 > 0.12 &&
           q1 < 0.35 &&
           q1 < q0 * 0.35;
}

'''

p = root / "channel.c"
s = p.read_text()

needle = "static struct ast_frame* channel_read_tty("

if s.count(needle) != 1:
    raise RuntimeError("READ_FUNCTION_MISMATCH")

s = s.replace(needle, helper + needle, 1)

needle = (
    "    if (pvt->is_simcom && "
    "CPVT_IS_MASTER(cpvt) && frame_size > 0) {"
)

if s.count(needle) != 1:
    raise RuntimeError("SIMCOM_READ_CONTEXT_MISMATCH")

branch = r'''
    if (pvt->is_simcom &&
        CPVT_IS_MASTER(cpvt) &&
        !CONF_SHARED(pvt, multiparty) &&
        frame_size == 640) {

        unsigned char* a = cpvt->simcom_rx_alignbuf;
        size_t have = cpvt->simcom_pcm_bytes;

        if (have >= sizeof(cpvt->simcom_rx_alignbuf)) {
            have = 0;
            cpvt->simcom_rx_votes = 0;
        }

        ssize_t got = read(
            fd, a + have,
            sizeof(cpvt->simcom_rx_alignbuf) - have
        );

        if (got <= 0) {
            if (got < 0 &&
                errno != EAGAIN &&
                errno != EINTR) {

                cpvt->simcom_pcm_bytes = 0;
                cpvt->simcom_rx_votes = 0;

                ast_log(LOG_WARNING,
                    "[%s] V62_PCM_READ_ERROR: %s\n",
                    PVT_ID(pvt), strerror(errno));

                return NULL;
            }

            return &ast_null_frame;
        }

        PVT_STAT(pvt, a_read_bytes) += got;

        have += (size_t)got;
        cpvt->simcom_pcm_bytes = have;

        if (have < 641) {
            PVT_STAT(pvt, read_sframes)++;
            return &ast_null_frame;
        }

        if (v62_pcm_shift_evidence(a)) {
            ++cpvt->simcom_rx_votes;
        } else {
            cpvt->simcom_rx_votes = 0;
        }

        if (cpvt->simcom_rx_votes >= 3) {
            /* Consume exactly one extra byte to change phase. */
            memcpy(buf, a + 1, 640);

            cpvt->simcom_pcm_bytes = 0;
            cpvt->simcom_rx_votes = 0;
            ++cpvt->simcom_rx_corrections;

            ast_log(LOG_NOTICE,
                "[%s] V62_PCM_RX_REALIGNED idx=%d count=%u\n",
                PVT_ID(pvt),
                cpvt->call_idx,
                cpvt->simcom_rx_corrections);

        } else {
            /* Normal path: preserve lookahead byte. */
            memcpy(buf, a, 640);
            a[0] = a[640];

            cpvt->simcom_pcm_bytes = 1;
        }

        PVT_STAT(pvt, read_frames)++;

        return cpvt_prepare_voice_frame(
            cpvt, buf, 320, fmt
        );
    }

'''

s = s.replace(needle, branch + needle, 1)
p.write_text(s)

print("V62_RX_ALIGNMENT_PATCH=PASS")
