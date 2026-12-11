from pathlib import Path
import difflib

root = Path("/usr/src/asterisk-chan-quectel/src")

def patch(name, old, new):
    p = root / name
    s = p.read_text()
    count = s.count(old)

    if count != 1:
        raise RuntimeError(
            f"V6_CONTEXT_MISMATCH {name}: {count}"
        )

    result = s.replace(old, new, 1)

    print("".join(difflib.unified_diff(
        s.splitlines(True),
        result.splitlines(True),
        fromfile=name + ".v5",
        tofile=name + ".v6"
    )))

    p.write_text(result)

# 1. Declare a dedicated PCM TTY open function.

patch(
    "tty.h",
    "int tty_open(const char* dev, int typ);",
    """int tty_open(const char* dev, int typ);
int tty_open_audio(const char* dev, int typ);"""
)

# 2. Every PCM open must enable nonblocking I/O.
# Preserve the existing TTY initialization and flow control.
# Never return an audio FD with unverified blocking flags.

patch(
    "tty.c",
    "int tty_open(const char* dev, int typ)\n{",
    r"""int tty_open_audio(const char* dev, int typ)
{
    const int fd = tty_open(dev, typ);

    if (fd < 0) {
        return -1;
    }

    const int flags = fcntl(fd, F_GETFL);

    if (flags < 0 ||
        fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0) {

        const int err = errno;

        ast_log(LOG_ERROR,
            "[TTY] V6_PCM_NONBLOCK_FAILED %s: %s\n",
            dev, strerror(err));

        tty_close(dev, fd);
        return -1;
    }

    const int verified = fcntl(fd, F_GETFL);

    if (verified < 0 || !(verified & O_NONBLOCK)) {

        ast_log(LOG_ERROR,
            "[TTY] V6_PCM_NONBLOCK_VERIFY_FAILED %s\n",
            dev);

        tty_close(dev, fd);
        return -1;
    }

    ast_log(LOG_NOTICE,
        "[TTY] V6_PCM_NONBLOCK_OK %s fd=%d flags=%#x\n",
        dev, fd, verified);

    return fd;
}

int tty_open(const char* dev, int typ)
{"""
)

# 3. First open uses the same checked function as reopen.

needle = (
    "pvt->audio_fd = "
    "tty_open(CONF_UNIQ(pvt, audio_tty), pvt->is_simcom);"
)

replacement = (
    "pvt->audio_fd = "
    "tty_open_audio(CONF_UNIQ(pvt, audio_tty), pvt->is_simcom);"
)

patch("chan_quectel.c", needle, replacement)

# 4. Fix the proven regression:
# reopening a PCM port must not lose O_NONBLOCK.

patch("monitor_thread.c", needle, replacement)

# 5. A valid file descriptor can also be zero.

patch(
    "monitor_thread.c",
    "return (pvt->audio_fd > 0);",
    "return (pvt->audio_fd >= 0);"
)

# Verify all PCM open paths.

for name in ("chan_quectel.c", "monitor_thread.c"):
    s = (root / name).read_text()

    assert needle not in s
    assert replacement in s

for name in (
    "tty.c", "tty.h",
    "chan_quectel.c", "monitor_thread.c"
):
    (Path("/lab") / ("sim7600ce-v6-" + name)).write_text(
        (root / name).read_text()
    )

print("V6_ALL_PATCHES=PASS")
