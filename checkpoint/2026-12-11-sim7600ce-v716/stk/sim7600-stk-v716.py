import signal
import socket
import sys
#!/usr/bin/python3.8

import os
import re
import time
import queue
import fcntl
import secrets
import threading
import subprocess
from pathlib import Path

SIM = "sim7600ce-asterisk"
NAS = "qdc507-hardware"
CTX = "messages-from-100"

Q = Path(
    "/volume2/docker/asterisk/"
    "qdc507-current/v2/sms-queue/pending"
)

TTL = 45

def cli(container, command):
    p = subprocess.run(
        ["docker", "exec", container,
         "asterisk", "-rx", command],
        capture_output=True,
        text=True,
        timeout=8
    )
    if p.returncode:
        raise RuntimeError("CLI_FAILED")
    return p.stdout

def at(command):
    r = cli(
        SIM,
        "quectel cmd sim7600ce " + command
    )
    if "AT command queued" not in r:
        raise RuntimeError("AT_QUEUE_FAILED")

def enqueue(token):
    qid = "stk-" + str(time.time_ns())

    fields = {
        "gw": "SIM7600CE",
        "src": "STK",
        "conv": token,
        "body": (
            "收到本次SIM卡认证输入请求。"
            "请核对你正在进行的网页认证，"
            "回复1确认。45秒内有效。"
        )
    }

    owner = Q.stat()

    for key in ("gw", "src", "conv", "body"):
        dst = Q / (qid + "." + key)
        tmp = Q / ("." + qid + "." + key)

        with tmp.open("x", encoding="utf-8") as f:
            f.write(fields[key])
            f.flush()
            os.fsync(f.fileno())

        os.chown(tmp, owner.st_uid, owner.st_gid)
        os.chmod(tmp, 0o640)
        os.replace(tmp, dst)

    return qid

def remove_pending(qid):
    if not qid:
        return

    with open(
        "/run/qdc507-sms-queue-tick.lock", "r+"
    ) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)

        for key in ("body", "gw", "src", "conv"):
            p = Q / (qid + "." + key)
            p.unlink(missing_ok=True)


def container_generation():
    # Only runtime identity; never inspect or print container environment/credentials.
    r = subprocess.check_output(
        ["docker", "inspect", "--format",
         "{{.Id}}|{{.State.StartedAt}}|{{.State.Pid}}|{{.State.Running}}", SIM],
        text=True, timeout=5
    ).strip().split("|")
    if (len(r) != 4 or not re.fullmatch(r"[0-9a-f]{64}", r[0])
            or not r[1] or not r[2].isdigit() or int(r[2]) <= 1
            or r[3] != "true"):
        raise RuntimeError("SIM_CONTAINER_NOT_READY")
    return (r[0], r[1], int(r[2]))


def require_generation(expected):
    if container_generation() != expected:
        raise RuntimeError("STK_CONTAINER_GENERATION_CHANGED")


def secure_cli(command, expected=None, deadline=None):
    if expected is not None:
        require_generation(expected)
    pid = subprocess.check_output(
        ["docker", "inspect", "--format",
         "{{.State.Pid}}", SIM],
        text=True, timeout=5
    ).strip()

    if not pid.isdigit() or int(pid) <= 1:
        raise RuntimeError("SIM_CONTAINER_NOT_READY")

    if expected is not None and int(pid) != expected[2]:
        raise RuntimeError("STK_CLI_PID_CHANGED")

    raw = subprocess.check_output(
        ["docker", "exec", SIM,
         "cat", "/proc/net/unix"],
        text=True, timeout=5
    )

    path = None

    for line in raw.splitlines():
        parts = line.split()

        if len(parts) < 8:
            continue

        candidate = parts[-1]

        if not (
            candidate.startswith("/")
            and candidate.endswith("/asterisk.ctl")
        ):
            continue

        resolved = subprocess.check_output(
            ["docker", "exec", SIM,
             "readlink", "-f", candidate],
            text=True, timeout=5
        ).strip()

        hostpath = (
            "/proc/" + pid + "/root" + resolved
        )

        if Path(hostpath).is_socket():
            path = hostpath
            break

    if path is None:
        raise RuntimeError("ASTERISK_SOCKET_NOT_FOUND")

    if expected is not None:
        require_generation(expected)

    with socket.socket(
        socket.AF_UNIX, socket.SOCK_STREAM
    ) as sock:

        sock.settimeout(8)
        sock.connect(path)

        greeting = b""

        while b"\n" not in greeting:
            chunk = sock.recv(4096)

            if not chunk:
                raise RuntimeError("CLI_GREETING_FAILED")

            greeting += chunk

            if len(greeting) > 8192:
                raise RuntimeError("CLI_GREETING_INVALID")

        if expected is not None:
            require_generation(expected)
        if deadline is not None and time.monotonic() >= deadline:
            raise RuntimeError("SESSION_EXPIRED")

        sock.sendall(
            ("cli quit after " + command).encode()
            + b"\0"
        )

        result = b""

        while True:
            chunk = sock.recv(4096)

            if not chunk:
                break

            result += chunk

            if len(result) > 65536:
                raise RuntimeError("CLI_RESPONSE_TOO_LONG")

        if expected is not None:
            require_generation(expected)
        return result.decode(errors="replace")


def main():
    assert Q.is_dir()


    generation = container_generation()
    last_checked = 0.0

    def guard(force=False):
        nonlocal last_checked
        now = time.monotonic()
        if force or now - last_checked >= 2:
            require_generation(generation)
            last_checked = time.monotonic()

    def at(command):
        guard(True)
        result = secure_cli("quectel cmd sim7600ce " + command,
                            expected=generation)
        if "AT command queued" not in result:
            raise RuntimeError("AT_QUEUE_FAILED")
        guard()

    uptime = secure_cli("core show uptime", expected=generation)
    guard()

    if "System uptime:" not in uptime:
        raise RuntimeError("SECURE_CLI_CHECK_FAILED")

    print("SECURE_CLI=PASS", flush=True)

    pin = Path(__file__).with_name(
        "stk-pin"
    ).read_text().strip()


    if not re.fullmatch(r"[0-9]{6}", pin):
        raise RuntimeError("INVALID_INPUT")

    token = "5" + str(
        secrets.randbelow(900000000)
        + 100000000
    )

    dbkey = "stk-v71/" + token
    qid = None
    proc = None
    events = queue.Queue()
    route_added = False
    reader_closed = threading.Event()

    def reader():
        try:
            for line in proc.stdout:
                if "[sim7600ce]" not in line:
                    continue
                events.put(line)
        finally:
            reader_closed.set()

    def stream_guard(force=False):
        guard(force)
        if reader_closed.is_set() or proc.poll() is not None:
            raise RuntimeError("LOG_STREAM_CLOSED")

    def next_event(deadline):
        while True:
            stream_guard()
            left = deadline - time.monotonic()
            if left <= 0:
                raise RuntimeError("SESSION_TIMEOUT")
            try:
                line = events.get(timeout=min(left, 2))
            except queue.Empty:
                continue
            stream_guard()
            if time.monotonic() >= deadline:
                raise RuntimeError("SESSION_TIMEOUT")
            return line

    def check_urc(line):
        if (
            "V70_STK_STIN" in line
            and "queue_user=0" in line
        ):
            raise RuntimeError("STK_SESSION_CHANGED")

    try:
        endpoint = cli(NAS, "pjsip show endpoint 100")

        if not re.search(r"^\s*InAuth:\s+[^<\s]\S*", endpoint, re.M):
            raise RuntimeError("ENDPOINT_AUTH_UNVERIFIED")


        guard()
        # Fresh listener on this exact container, never replay earlier sessions.
        now_ns = time.time_ns()
        since = "%d.%09d" % divmod(now_ns, 1000000000)
        proc = subprocess.Popen(
            ["docker", "logs", "--since", since,
             "-f", generation[0]],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )

        threading.Thread(
            target=reader, daemon=True
        ).start()

        stream_guard()
        print("V716_GENERATION_WATCH=ACTIVE", flush=True)
        print("READY=1", flush=True)

        while True:
            stream_guard()
            try:
                line = events.get(timeout=2)
            except queue.Empty:
                continue
            stream_guard()

            if (
                "V70_STK_STIN code=23"
                in line
                and "queue_user=0" in line
            ):
                break

        print("STK_GET_INPUT=PASS", flush=True)

        raw_next_event = next_event
        first_info = []
        first_size = []

        def collect_info(line, info, sizes):
            m = re.search(
                r"V71_STK_INPUT format=(\d+) min=(\d+) max=(\d+) show=(\d+)",
                line
            )
            if m:
                info.append(tuple(map(int, m.groups())))

            m = re.search(
                r"V70_STK_STGI bytes=(\d+) queue_user=1",
                line
            )
            if m:
                sizes.append(int(m.group(1)))

        def next_event(deadline):
            line = raw_next_event(deadline)
            collect_info(line, first_info, first_size)
            return line


        deadline = time.monotonic() + TTL

        at("AT+STGI=23")

        valid = False

        while True:
            line = next_event(deadline)
            check_urc(line)

            m = re.search(
                r"V71_STK_INPUT format=(\d+) "
                r"min=(\d+) max=(\d+) show=(\d+)",
                line
            )

            if m:
                fmt, mn, mx, show = map(
                    int, m.groups()
                )

                valid = (
                    fmt == 2
                    and mn <= 6 <= mx
                )

            if "[USER]" in line:
                if "[ERROR]" in line or "TIMEOUT" in line:
                    raise RuntimeError("STGI_FAILED")

                if "[OK]" in line:
                    break

        if not valid:
            raise RuntimeError("INPUT_FORMAT_UNVERIFIED")

        print("STK_INPUT_FORMAT=PASS", flush=True)

        # Temporary exact-match reply route.
        result = cli(
            NAS,
            "dialplan add extension "
            + token
            + ",1,Set(DB("
            + dbkey
            + ")=${MESSAGE(body)}) into "
            + CTX
        )

        route_added = True

        route = cli(
            NAS,
            "dialplan show " + token + "@" + CTX
        )

        expected = (
            "Set(DB(" + dbkey
            + ")=${MESSAGE(body)})"
        )

        if expected not in route:
            raise RuntimeError("REPLY_ROUTE_FAILED")

        print("STK_REPLY_ROUTE=PASS", flush=True)

        stream_guard(True)
        if time.monotonic() >= deadline:
            raise RuntimeError("SESSION_EXPIRED")
        qid = enqueue(token)
        stream_guard(True)

        print("STK_QUEUE_ENQUEUED=PASS", flush=True)

        while time.monotonic() < deadline:
            stream_guard()

            while not events.empty():
                check_urc(events.get_nowait())

            reply = cli(
                NAS,
                "database get stk-v71 " + token
            )

            if re.search(r"^\s*Value:\s*1\s*$", reply, re.M):
                break

            if "Value:" in reply:
                raise RuntimeError("NOT_CONFIRMED")

            time.sleep(0.5)
        else:
            raise RuntimeError("CONFIRM_TIMEOUT")

        print("STK_USER_CONFIRMED=PASS", flush=True)

        # Recheck that the input session is still active.
        at("AT+STIN?")

        active = False

        while True:
            line = next_event(deadline)
            check_urc(line)

            if "V70_STK_STIN code=23 queue_user=1" in line:
                active = True

            if "[USER]" in line:
                if "[ERROR]" in line or "TIMEOUT" in line:
                    raise RuntimeError("STIN_FAILED")

                if "[OK]" in line:
                    break

        if not active or time.monotonic() >= deadline:
            raise RuntimeError("SESSION_EXPIRED")

        # Submit exactly once; never retry automatically.


        session_deadline = deadline

        def urc_code(line):
            m = re.search(
                r"V70_STK_STIN code=(\d+) queue_user=0",
                line
            )
            return int(m.group(1)) if m else None

        def submit_once():
            stream_guard(True)
            if time.monotonic() >= session_deadline:
                raise RuntimeError("SESSION_EXPIRED")
            response = secure_cli(
                'quectel cmd sim7600ce '
                + r'AT+STGR=23,\"'
                + pin
                + r'\"',
                expected=generation, deadline=session_deadline
            )

            if (
                "AT command queued" not in response
                or "[STK_REDACTED]" not in response
            ):
                raise RuntimeError(
                    "STGR_QUEUE_RESULT_UNCERTAIN"
                )

            print("STK_RESPONSE_QUEUED=PASS", flush=True)

            follow = None
            limit = time.monotonic() + 8

            while True:
                line = raw_next_event(limit)
                code = urc_code(line)

                if code is not None:
                    follow = code

                if "[USER]" in line:
                    if "[ERROR]" in line or "TIMEOUT" in line:
                        raise RuntimeError("STGR_FAILED")

                    if "[OK]" in line:
                        print(
                            "STK_MODEM_RESPONSE=OK",
                            flush=True
                        )
                        break

            # Observe immediate follow-up events.
            limit = time.monotonic() + 2

            while time.monotonic() < limit:
                stream_guard()
                try:
                    line = events.get(
                        timeout=max(
                            0, limit - time.monotonic()
                        )
                    )
                except queue.Empty:
                    break

                stream_guard()
                code = urc_code(line)

                if code is not None:
                    follow = code

            print(
                "STK_FOLLOWUP=" + str(follow),
                flush=True
            )

            return follow

        def query(command):
            at(command)
            lines = []

            while True:
                line = raw_next_event(session_deadline)
                check_urc(line)
                lines.append(line)

                if "[USER]" in line:
                    if "[ERROR]" in line or "TIMEOUT" in line:
                        raise RuntimeError("RETRY_QUERY_FAILED")

                    if "[OK]" in line:
                        return lines

        follow = submit_once()

        if follow == 23:
            print("STK_RETRY_CANDIDATE=1", flush=True)

            if time.monotonic() >= session_deadline:
                print("STK_RETRY_SKIP=EXPIRED", flush=True)
                return

            if len(first_info) != 1 or len(first_size) != 1:
                print(
                    "STK_RETRY_SKIP=ORIGINAL_METADATA",
                    flush=True
                )
                return

            lines = query("AT+STIN?")

            if not any(
                "V70_STK_STIN code=23 queue_user=1" in line
                for line in lines
            ):
                print(
                    "STK_RETRY_SKIP=STATE_CHANGED",
                    flush=True
                )
                return

            info = []
            sizes = []

            for line in query("AT+STGI=23"):
                collect_info(line, info, sizes)

            if info != first_info or sizes != first_size:
                print(
                    "STK_RETRY_SKIP=INPUT_CHANGED",
                    flush=True
                )
                return

            while not events.empty():
                check_urc(events.get_nowait())

            if time.monotonic() >= session_deadline:
                print("STK_RETRY_SKIP=EXPIRED", flush=True)
                return

            print("STK_RETRY_COUNT=1", flush=True)
            submit_once()

            print("STK_RETRY_LIMIT_REACHED=1", flush=True)

    finally:
        failed = False
        if proc:
            try:
                if proc.poll() is None:
                    proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=3)
            except Exception:
                failed = True
                print("V716_LOG_FOLLOWER_CLEANUP_FAILED", flush=True)

        # Attempt all cleanup operations, even if one of them fails.
        actions = []
        if route_added:
            actions.append(lambda: cli(NAS, "dialplan remove extension " + token + "@" + CTX))
        actions.append(lambda: cli(NAS, "database del stk-v71 " + token))
        actions.append(lambda: remove_pending(qid))
        for cleanup in actions:
            try:
                cleanup()
            except Exception:
                failed = True
                print("V716_SESSION_CLEANUP_FAILED", flush=True)
        if failed:
            raise RuntimeError("STK_CLEANUP_INCOMPLETE")
        print("STK_TEST_CLEANUP_END", flush=True)

def stop_service(signum, frame):
    raise SystemExit(0)

signal.signal(signal.SIGTERM, stop_service)

if __name__ == "__main__":
    with open("/run/sim7600-stk-v71.lock", "a") as lock:
        fcntl.flock(
            lock, fcntl.LOCK_EX | fcntl.LOCK_NB
        )
        try:
            main()
        except Exception as e:
            print("STK_TEST_FAILED=" + type(e).__name__)
            if isinstance(e, RuntimeError):
                print(str(e))
            raise SystemExit(1)
