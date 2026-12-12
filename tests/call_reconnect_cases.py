"""Reconnecting private calls (docs/CALLS-PLAN.md 5.8): OSYR to OSYR (rtc.Peer + osyr-call-rtc on both sides)
through the REAL call server. The drop: the helper of the test build (OSYR_RTC_TEST_HOOKS; not in the image) drops
its media in and out from a moment on (op test_block), as a path broken by a network change does; on loopback ICE
itself still answers, so what is checked is OSYR's own detection (no packet for 2.5 s), the new legs, the keys and the
window. (A relay that disappears, the other kind of drop, is in tests/call_page/reconnect.js: a browser's relay-only
policy really uses only the relay, libdatachannel's only hides the other candidates.)

1. Both paths break 2 s after the guard for 6 s: both sides say "reconnecting", then "reconnected" without a new
   handshake; the voice goes on both ways, no frame is refused (the frame counters went on under the same keys) and
   every sealed frame is still 144 bytes.
2. The paths break for good: both sides end with "lost" once the (shortened) window is over.
3. An older side that cannot rejoin (--no-rejoin): nobody tries, and the call goes on as before.

Usage: python3 tests/call_reconnect_cases.py   (helper from scripts/call-rtc-hostbuild.sh)"""
import base64
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import call_rtc_cases as R  # noqa: E402

ROOT, HELPER = R.ROOT, R.HELPER
fails = 0


def ok(cond, msg):
    global fails
    print(("  ok   " if cond else "  FAIL ") + msg, flush=True)
    if not cond:
        fails += 1


def free_udp():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Turn:
    """A coturn of our own on loopback (killed by its own handle only)."""

    def __init__(self, secret, tmp):
        self.secret, self.tmp, self.port, self.proc = secret, tmp, free_udp(), None
        self.lo = 40000 + secrets.randbelow(20000)

    def start(self):
        self.proc = subprocess.Popen(
            ["turnserver", "-n", "--listening-ip=127.0.0.1", "--relay-ip=127.0.0.1", f"--listening-port={self.port}",
             f"--min-port={self.lo}", f"--max-port={self.lo + 200}", "--use-auth-secret",
             f"--static-auth-secret={self.secret}", "--realm=osyr-test", "--allow-loopback-peers", "--no-cli",
             "--no-tls", "--no-dtls", "--log-file=stdout", "--simple-log", "--no-tcp-relay",
             f"--pidfile={os.path.join(self.tmp, 'turn.pid')}"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        t0 = time.time()
        for line in self.proc.stdout:
            if "Relay ports initialization done" in line or time.time() - t0 > 10:
                break
        threading.Thread(target=lambda: [None for _ in self.proc.stdout], daemon=True).start()
        time.sleep(0.5)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()


def call_server(secret_file, turn_port, log):
    p = subprocess.Popen([sys.executable, "-I", os.path.join(ROOT, "scripts/call-server.py"), "serve", "--port", "0",
                          "--pow-bits", "0", "--turn-secret-file", secret_file,
                          "--turn-url", f"turn:127.0.0.1:{turn_port}?transport=udp"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    for line in p.stdout:
        m = re.search(r"127\.0\.0\.1:(\d+)", line)
        if m:
            threading.Thread(target=lambda: [log.append(x) for x in p.stdout], daemon=True).start()
            return p, int(m.group(1))
    raise RuntimeError("call-server did not start")


class Side:
    """One tests/call_rtc_peer.py process; its JSON events collected as they come, with their time."""

    def __init__(self, side, s, port, tone, out, extra=()):
        args = [sys.executable, os.path.join(ROOT, "tests/call_rtc_peer.py"), "--side", side, "--secret", s,
                "--api", f"http://127.0.0.1:{port}/call/api/v1", "--helper", HELPER, "--tone", str(tone),
                "--out", out] + list(extra)
        self.p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.ev = []
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout:
            if line.startswith("{"):
                self.ev.append((time.time(), json.loads(line)))

    def has(self, kind, data=None):
        return any(e["ev"] == kind and (data is None or e["data"] == data) for _, e in self.ev)

    def when(self, kind, data=None):
        return next((t for t, e in self.ev if e["ev"] == kind and (data is None or e["data"] == data)), None)

    def last(self, kind):
        return next((e["data"] for _, e in reversed(self.ev) if e["ev"] == kind), None)

    def states(self):
        return [e["data"] for _, e in self.ev if e["ev"] == "state"]

    def wait(self, cond, timeout):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if cond():
                return True
            time.sleep(0.2)
        return False

    def finish(self, timeout=30):
        try:
            self.p.wait(timeout)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


def stats_at(side, t):
    """The last stats event before time t."""
    return next((e["data"] for tt, e in reversed(side.ev) if e["ev"] == "stats" and tt <= t), {}) or {}


def tail_power(path, hz, seconds=2.5):
    """Goertzel power of the last `seconds` of a 48 kHz s16 file (what was played after the drop)."""
    import array
    a = array.array("h")
    with open(path, "rb") as f:
        a.frombytes(f.read())
    n = int(48000 * seconds)
    tmp = path + ".tail"
    with open(tmp, "wb") as f:
        a[-n:].tofile(f)
    return R.tone_power(tmp, hz, skip_s=0)


def main():
    if not os.path.exists(HELPER):
        print("skip: no helper at", HELPER, "(run scripts/call-rtc-hostbuild.sh)")
        return 0
    tmp = tempfile.mkdtemp(prefix="callrec-")
    cs, port = R.call_server()
    try:
        print("1. both paths break 2 s after the guard and stay broken for 6 s")
        s = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")
        oa, ob = os.path.join(tmp, "a.s16"), os.path.join(tmp, "b.s16")
        blk = ["--block-after", "2", "--block-ms", "6000"]
        A = Side("a", s, port, 440, oa, blk + ["--after-reconnect", "5"])
        ok(A.wait(lambda: A.has("room"), 30), "caller's room made")
        B = Side("b", s, port, 660, ob, blk)
        ok(A.wait(lambda: A.has("guard") and B.has("guard"), 40), "both guards passed")
        t_drop = max(A.when("guard"), B.when("guard")) + 2
        ok(A.wait(lambda: A.has("state", "reconnecting") and B.has("state", "reconnecting"), 20),
           "both sides say reconnecting (%.1f s / %.1f s after the drop)" % ((A.when("state", "reconnecting") or 0) - t_drop,
                                                                             (B.when("state", "reconnecting") or 0) - t_drop))
        before_a, before_b = stats_at(A, t_drop), stats_at(B, t_drop)
        ok(A.wait(lambda: A.has("state", "reconnected") and B.has("state", "reconnected"), 40),
           "both sides reconnected (%.1f s / %.1f s after the drop; the path was back after 6 s)" % (
               (A.when("state", "reconnected") or 0) - t_drop, (B.when("state", "reconnected") or 0) - t_drop))
        A.finish(40)
        B.finish(40)
        la, lb = A.last("exit"), B.last("exit")
        ok(la == "hangup" and lb == "other", f"the call went on and ended normally: a {la}, b {lb}")
        ok(sum(1 for _, e in A.ev if e["ev"] == "code") == 1 and sum(1 for _, e in B.ev if e["ev"] == "code") == 1,
           "one handshake, one check code (none new on reconnecting)")
        sa, sb = A.last("stats") or {}, B.last("stats") or {}
        print(f"  a: before {before_a.get('opened')} opened, at the end {sa.get('opened')}, drops {sa.get('drops')}")
        print(f"  b: before {before_b.get('opened')} opened, at the end {sb.get('opened')}, drops {sb.get('drops')}")
        ok(sa.get("opened", 0) > before_a.get("opened", 0) + 150 and sb.get("opened", 0) > before_b.get("opened", 0) + 150,
           "frames opened again both ways after the reconnect (150+ more each)")
        ok((sa.get("drops") or {}).get("replay", 1) == 0 and (sb.get("drops") or {}).get("replay", 1) == 0
           and sa.get("dropped", 1) == 0 and sb.get("dropped", 1) == 0,
           "no frame refused (no replay: the counters went on under the same keys)")
        ok(sa.get("sealed_body") == [144, 144] and sb.get("sealed_body") == [144, 144], "every sealed frame still 144 bytes")
        p440a, rmsa = tail_power(oa, 440)
        p660a, _ = tail_power(oa, 660)
        p660b, rmsb = tail_power(ob, 660)
        p440b, _ = tail_power(ob, 440)
        ok(p660a > 20 * p440a and rmsa > 1000, f"after the drop a hears b's 660 Hz (rms {rmsa:.0f})")
        ok(p440b > 20 * p660b and rmsb > 1000, f"after the drop b hears a's 440 Hz (rms {rmsb:.0f})")

        print("2. the paths break for good (window 8 s)")
        s = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")
        blk = ["--block-after", "2", "--reconnect-s", "8"]
        A = Side("a", s, port, 440, os.path.join(tmp, "a2.s16"), blk)
        ok(A.wait(lambda: A.has("room"), 30), "caller's room made")
        B = Side("b", s, port, 660, os.path.join(tmp, "b2.s16"), blk)
        ok(A.wait(lambda: A.has("guard") and B.has("guard"), 40), "both guards passed")
        t_drop = max(A.when("guard"), B.when("guard")) + 2
        A.finish(40)
        B.finish(40)
        ta, tb = A.when("exit"), B.when("exit")
        ends = {A.last("exit"), B.last("exit")}
        ok("lost" in ends and ends <= {"lost", "other"},
           f"the call ends with lost (the other side may hear its bye first: other): a {A.last('exit')}, b {B.last('exit')}")
        ok(ta and tb and ta - t_drop < 16 and tb - t_drop < 16, "when the window is over (%.1f s / %.1f s after the drop)" % (
            (ta or 0) - t_drop, (tb or 0) - t_drop))
        ok(A.has("state", "reconnecting") and not A.has("state", "reconnected"), "a said reconnecting, never reconnected")

        print("3. an older side that cannot rejoin: a 6 s drop")
        s = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")
        blk = ["--block-after", "2", "--block-ms", "6000"]
        A = Side("a", s, port, 440, os.path.join(tmp, "a3.s16"), blk + ["--seconds", "14"])
        ok(A.wait(lambda: A.has("room"), 30), "caller's room made")
        B = Side("b", s, port, 660, os.path.join(tmp, "b3.s16"), blk + ["--no-rejoin"])
        A.finish(60)
        B.finish(60)
        ok(not A.has("state", "reconnecting") and not B.has("state", "reconnecting"), "nobody tried to reconnect")
        ok(A.last("exit") == "hangup" and B.last("exit") == "other", f"the call goes on as before: a {A.last('exit')}, b {B.last('exit')}")
        print("4. eight drops in one call (the signalling budget of a room must last; CALLS-PLAN 5.8)")
        s = base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")
        blk = ["--block-after", "2", "--block-ms", "5000", "--block-repeat", "7"]
        A = Side("a", s, port, 440, os.path.join(tmp, "a4.s16"), blk + ["--after-reconnect", "3"])
        ok(A.wait(lambda: A.has("room"), 30), "caller's room made")
        B = Side("b", s, port, 660, os.path.join(tmp, "b4.s16"), blk)
        ok(A.wait(lambda: A.has("guard") and B.has("guard"), 40), "both guards passed")
        A.finish(400)
        B.finish(40)
        na = sum(1 for _, e in A.ev if e["ev"] == "state" and e["data"] == "reconnected")
        ok(na >= 8 and A.last("exit") == "hangup" and B.last("exit") == "other",
           f"8 drops, 8 reconnects, then a normal hang-up, never LIMIT (a: {na}; exits {A.last('exit')} {B.last('exit')})")
        sa = A.last("stats") or {}
        ok(sa.get("dropped", 1) == 0, "no frame refused after 8 legs")
    finally:
        cs.terminate()
        cs.wait()
        shutil.rmtree(tmp, ignore_errors=True)
    print("FAILED: %d" % fails if fails else "all passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
