#!/usr/bin/env python3
"""OSYR — cases for the agent's model on demand (usr/lib/osyr/osyr-llama-wake, the guard's --wake, osyr-llama.service).

Usage: tests/llamawake_cases.py     prints the cases that fail; exit code 1 if any. No model, no root, no systemd.

The agent's llama-server is not started at boot and has no idle stop of its own; it runs exactly while osyr-llama-wake
does, and that one while something is connected to it: the guard for each request that needs the model, the chat and
the bar while the local model is the chosen provider. Status looks (GET /slots, GET /health with the poll header) never
load it and never keep it loaded.

1. The wake program (Waker, and as a program on a unix socket in front of a fake llama-server): "ready" once the
   model answers /health, "timeout" if not; exits after the idle time; exits at once when the last holder says it is
   done ("R"); not while another holder is still there.
2. The guard with --wake: a request that needs the model holds a wake connection for its whole length and closes it
   after; /slots and a /health with the poll header open none; no wake socket: the request goes on as before.
3. The client (llamaclient.hold, poll) and the image's side: units, preset, no start at boot, the bar's polls, the
   restarts that must not start an idle model, the 10 min.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingMixIn, UnixStreamServer

import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
WAKE = os.path.join(LIB, "osyr-llama-wake")
GUARD = os.path.join(LIB, "osyr-llama-guard")
UNITS = os.path.join(OVERLAY, "etc", "systemd", "system")
sys.path.insert(0, LIB)
from osyr import llamaclient  # noqa: E402
from osyr import multiuser as mu  # noqa: E402

TMP = tempfile.mkdtemp(prefix="osyr-wake-")
bad, names = [], []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def load(path, name):
    loader = importlib.machinery.SourceFileLoader(name, path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


W = load(WAKE, "osyr_llama_wake")


def read(*parts):
    with open(os.path.join(*parts)) as f:
        return f.read()


def until(fn, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.05)
    return fn()


# --- A fake llama-server and a fake wake program ----------------------------------------------------------------------

class Fake:
    ready = True
    requests = []


class FakeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def address_string(self):
        return "unix"

    def j(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(b)
        self.close_connection = True

    def do_GET(self):
        Fake.requests.append(self.path)
        if self.path == "/health":
            return self.j(200 if Fake.ready else 503, {"status": "ok" if Fake.ready else "loading"})
        if self.path == "/slots":
            return self.j(200, [{"id": 0, "is_processing": False}, {"id": 1, "is_processing": False}])
        self.j(404, {})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        Fake.requests.append(self.path)
        self.j(200, {"content": "ok"})


class FakeServer(ThreadingMixIn, UnixStreamServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


def fake_llama(path):
    srv = FakeServer(path, FakeHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class FakeWake:
    """What osyr-llama-wake looks like to the guard: a unix socket that answers "ready" and counts who is connected."""

    def __init__(self, path):
        self.open, self.total = 0, 0
        self.mtx = threading.Lock()
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(path)
        self.sock.listen(16)
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            with self.mtx:
                self.open += 1
                self.total += 1
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        try:
            c.sendall(b"ready\n")
            while c.recv(64):
                pass
        except OSError:
            pass
        finally:
            c.close()
            with self.mtx:
                self.open -= 1


def http_over_unix(path, request, timeout=10):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(path)
    s.sendall(request)
    out = b""
    while True:
        try:
            chunk = s.recv(65536)
        except socket.timeout:
            break
        if not chunk:
            break
        out += chunk
    s.close()
    return out


# --- 1. The wake program ---------------------------------------------------------------------------------------------

def waker():
    t = [0.0]
    flag = [False]
    w = W.Waker("/x", exit_idle=600, ready_seconds=10, clock=lambda: t[0],
                sleep=lambda s: t.__setitem__(0, t[0] + s), ready=lambda: flag[0], say=lambda line: None)
    flag[0] = True
    check("wake-ready-when-model-answers", w.wait_ready() == "ready")
    flag[0] = False
    check("wake-timeout-when-not", w.wait_ready() == "timeout" and t[0] >= 10, t[0])
    w.begin()
    t[0] += 10_000
    check("wake-not-idle-while-held", not w.idle())
    w.end(False)
    check("wake-idle-counts-from-last-close", not w.idle())
    t[0] += 599
    check("wake-not-idle-before-600", not w.idle())
    t[0] += 2
    check("wake-idle-after-600", w.idle())
    t2 = [0.0]
    w2 = W.Waker("/x", say=lambda line: None, clock=lambda: t2[0])
    w2.begin()
    w2.begin()
    w2.end(True)
    t2[0] += 1000
    check("wake-release-waits-for-other-holder", not w2.idle())
    w2.end(True)
    check("wake-release-keeps-the-model-60-s-at-least", not w2.idle())
    t2[0] += 59
    check("wake-not-gone-at-59", not w2.idle())
    t2[0] += 2
    check("wake-gone-after-the-minimum", w2.idle())
    # a holder that arrives in the window cancels the shortened wait (the old `done` never reset)
    w3 = W.Waker("/x", say=lambda line: None, clock=lambda: t2[0])
    w3.begin()
    w3.end(True)
    w3.begin()
    w3.end(False)
    t2[0] += 100
    check("wake-new-holder-cancels-release", not w3.idle())
    # one account cannot hold the model by opening connections; the model's own account (the guard) is exempt
    w4 = W.Waker("/x", say=lambda line: None, own_uid=7)
    got = [w4.begin(1234) for _ in range(W.MAX_PER_UID + 3)]
    check("wake-per-uid-cap", got.count(True) == W.MAX_PER_UID and got[-1] is False, got)
    check("wake-other-uid-still-served", w4.begin(4321) is True)
    own = [w4.begin(7) for _ in range(W.MAX_PER_UID + 3)]
    check("wake-own-account-exempt", all(own))
    for _ in range(W.MAX_PER_UID):
        w4.end(False, 1234)
    check("wake-cap-frees-with-closes", w4.begin(1234) is True and w4.per_uid[1234] == 1)


def program():
    up = os.path.join(TMP, "llama.sock")
    wsock = os.path.join(TMP, "wake.sock")
    srv = fake_llama(up)
    Fake.ready = False
    proc = subprocess.Popen([sys.executable, "-I", WAKE, "--upstream", up, "--listen", wsock, "--exit-idle", "6",
                             "--min-keep", "2", "--ready-seconds", "30"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        check("wake-socket-0666", until(lambda: os.path.exists(wsock) and os.stat(wsock).st_mode & 0o777 == 0o666))
        a = llamaclient.hold(wsock)
        check("hold-connects", a is not None)
        check("hold-alive", a is not None and a.alive())
        a.sock.settimeout(0.5)
        try:
            early = a.sock.recv(16)
        except socket.timeout:
            early = b""
        check("not-ready-while-loading", early == b"", early)
        Fake.ready = True
        a.sock.settimeout(10)
        check("ready-line-once-loaded", a.sock.recv(16) == b"ready\n")
        a.sock.settimeout(None)
        b = llamaclient.hold(wsock)
        b.sock.settimeout(10)
        check("second-holder-ready", b.sock.recv(16) == b"ready\n")
        a.release()
        time.sleep(0.5)
        check("one-holder-left-keeps-running", proc.poll() is None)
        b.release()
        t0 = time.time()
        time.sleep(0.8)
        check("released-model-stays-the-minimum", proc.poll() is None)
        check("last-holder-done-exits-after-minimum", until(lambda: proc.poll() is not None, 8)
              and proc.returncode == 0 and time.time() - t0 >= 1.5, (proc.poll(), time.time() - t0))
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.communicate()
    # Idle: a connection that is not held and gone, then the idle time
    os.unlink(wsock)   # (the first program's socket file stays behind it)
    proc = subprocess.Popen([sys.executable, "-I", WAKE, "--upstream", up, "--listen", wsock, "--exit-idle", "1"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        until(lambda: os.path.exists(wsock) and os.stat(wsock).st_mode & 0o777 == 0o666)
        c = llamaclient.hold(wsock)
        c.sock.settimeout(10)
        c.sock.recv(16)
        c.sock.close()   # (gone without saying it is done)
        t0 = time.time()
        check("idle-exit-after-last-connection", until(lambda: proc.poll() is not None, 15) and time.time() - t0 < 12,
              proc.poll())
        check("idle-exit-code-0", proc.returncode == 0, proc.returncode)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.communicate()
    srv.shutdown()
    r = subprocess.run([sys.executable, "-I", WAKE], capture_output=True, text=True, timeout=20)
    check("no-socket-refuses", r.returncode == 2 and "nothing to listen on" in r.stderr, (r.returncode, r.stderr))


# --- 2. The guard with --wake -----------------------------------------------------------------------------------------

def guard_with_wake():
    up = os.path.join(TMP, "up2.sock")
    gsock = os.path.join(TMP, "g2.sock")
    wsock = os.path.join(TMP, "w2.sock")
    srv = fake_llama(up)
    Fake.ready = True
    fw = FakeWake(wsock)
    env = dict(os.environ, OSYR_LIB=LIB)
    proc = subprocess.Popen([sys.executable, "-I", GUARD, "--role", "llama", "--upstream", up, "--listen", gsock,
                             "--wake", wsock], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        until(lambda: os.path.exists(gsock) and os.stat(gsock).st_mode & 0o777 == 0o666)

        def get(path, extra=""):
            return http_over_unix(gsock, f"GET {path} HTTP/1.1\r\nHost: x\r\n{extra}\r\n".encode())

        def post(path, body=b"{}"):
            return http_over_unix(gsock, (f"POST {path} HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                                          f"Content-Length: {len(body)}\r\n\r\n").encode() + body)

        out = get("/slots")
        check("slots-never-wakes", b"200 OK" in out and fw.total == 0, (out[:40], fw.total))
        out = get("/health", f"{mu.POLL_HEADER}: 1\r\n")
        check("health-poll-never-wakes", b"200 OK" in out and fw.total == 0, (out[:40], fw.total))
        out = get("/health")
        check("health-without-poll-wakes", b"200 OK" in out and fw.total == 1, (out[:40], fw.total))
        out = post("/completion", b'{"prompt": "x"}')
        check("completion-wakes", b"200 OK" in out and fw.total == 2, (out[:40], fw.total))
        out = get("/props")
        check("props-wakes", fw.total == 3, fw.total)
        check("wake-connection-closed-after-request", until(lambda: fw.open == 0), fw.open)
        # while a request is on, the wake connection is open (a slow upstream: the model answers late)
        slow = os.path.join(TMP, "slow.sock")
        gs2 = os.path.join(TMP, "g3.sock")
        ls = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        ls.bind(slow)
        ls.listen(2)
        seen = []

        def slow_upstream():
            c, _ = ls.accept()
            c.recv(65536)
            time.sleep(1.0)
            seen.append(fw.open)
            body = b'{"content": "ok"}'
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                      + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body)
            c.close()
        threading.Thread(target=slow_upstream, daemon=True).start()
        p3 = subprocess.Popen([sys.executable, "-I", GUARD, "--role", "llama", "--upstream", slow, "--listen", gs2,
                               "--wake", wsock], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        try:
            until(lambda: os.path.exists(gs2) and os.stat(gs2).st_mode & 0o777 == 0o666)
            http_over_unix(gs2, b"POST /completion HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\n{}")
            check("wake-held-during-the-whole-request", seen == [1], seen)
            check("wake-closed-after-slow-request", until(lambda: fw.open == 0), fw.open)
        finally:
            p3.kill()
            p3.communicate()
            ls.close()
    finally:
        proc.kill()
        proc.communicate()
        srv.shutdown()
    # No wake socket (tests, an image from before): the request goes on to whatever is behind
    up3 = os.path.join(TMP, "up4.sock")
    g4 = os.path.join(TMP, "g4.sock")
    srv = fake_llama(up3)
    p4 = subprocess.Popen([sys.executable, "-I", GUARD, "--role", "llama", "--upstream", up3, "--listen", g4,
                           "--wake", os.path.join(TMP, "nothing.sock")], env=env, stdout=subprocess.DEVNULL,
                          stderr=subprocess.PIPE, text=True)
    try:
        until(lambda: os.path.exists(g4) and os.stat(g4).st_mode & 0o777 == 0o666)
        out = http_over_unix(g4, b"GET /health HTTP/1.1\r\nHost: x\r\n\r\n")
        check("no-wake-socket-goes-on", b"200 OK" in out, out[:60])
    finally:
        p4.kill()
        p4.communicate()
        srv.shutdown()
    # Model not running (nothing behind): the looks answer 502, they do not hang
    p5 = subprocess.Popen([sys.executable, "-I", GUARD, "--role", "llama", "--upstream", os.path.join(TMP, "gone.sock"),
                           "--listen", os.path.join(TMP, "g5.sock"), "--wake", os.path.join(TMP, "nothing.sock")],
                          env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        g5 = os.path.join(TMP, "g5.sock")
        until(lambda: os.path.exists(g5) and os.stat(g5).st_mode & 0o777 == 0o666)
        t0 = time.time()
        a = http_over_unix(g5, b"GET /slots HTTP/1.1\r\nHost: x\r\n\r\n")
        b = http_over_unix(g5, f"GET /health HTTP/1.1\r\nHost: x\r\n{mu.POLL_HEADER}: 1\r\n\r\n".encode())
        check("idle-model-looks-answer-502", b" 502 " in a.split(b"\r\n")[0] and b" 502 " in b.split(b"\r\n")[0]
              and time.time() - t0 < 5, (a[:30], b[:30]))
    finally:
        p5.kill()
        p5.communicate()


def rules():
    G = load(GUARD, "osyr_llama_guard")
    g = G.Guard("llama", "/nonexistent", log=lambda line: None, wake="/w")
    hdr = lambda **kw: {k.lower(): v for k, v in kw.items()}  # noqa: E731
    wakes = lambda m, p, h=None, body=b"{}": g.route(1000, m, p, h or {}, body).get("wake")  # noqa: E731
    check("route-health-wakes", wakes("GET", "/health") is True)
    check("route-health-poll-does-not", wakes("GET", "/health", {mu.POLL_HEADER.lower(): "1"}) is False)
    check("route-poll-header-only-for-health", wakes("GET", "/props", {mu.POLL_HEADER.lower(): "1"}) is True)
    check("route-slots-answer-no-wake", g.route(1000, "GET", "/slots", {}, b"").get("answer") == "slots")
    check("route-completion-wakes", wakes("POST", "/completion") is True)
    check("route-chat-completions-wakes", wakes("POST", "/v1/chat/completions") is True)
    check("route-tokenize-wakes", wakes("POST", "/tokenize") is True)
    check("vision-embed-have-no-wake", G.Guard("vision", "/x").wake is None and G.Guard("embed", "/x").wake is None)
    del hdr


# --- 3. The client and the image's side ---------------------------------------------------------------------------------

def client_and_image():
    os.environ.pop("OSYR_LLAMA_PORT", None)
    check("hold-none-without-socket", llamaclient.hold(os.path.join(TMP, "nope.sock")) is None)
    os.environ["OSYR_LLAMA_PORT"] = "1"
    check("hold-none-with-test-port", llamaclient.hold(os.path.join(TMP, "nope.sock")) is None)
    os.environ.pop("OSYR_LLAMA_PORT", None)
    check("wake-socket-constant", mu.GUARD_WAKE_SOCKET == "/run/osyr-llama-guard/wake.sock")

    svc = read(UNITS, "osyr-llama.service")
    check("model-not-wanted-at-boot", "[Install]" not in svc and "WantedBy" not in svc)
    check("model-stops-when-unneeded", "StopWhenUnneeded=yes" in svc)
    wsvc = read(UNITS, "osyr-llama-wake.service")
    check("wake-wants-model-not-requires", "Wants=osyr-llama.service" in wsvc and "Requires=osyr-llama.service" not in wsvc)
    check("wake-10-min", "--exit-idle 600" in wsvc and "--upstream /run/osyr-llama/llama.sock" in wsvc)
    check("wake-same-service-user-as-model", "User=osyr-llama" in wsvc and "DynamicUser=yes" in wsvc)
    check("wake-sandbox", all(x in wsvc for x in ("ProtectSystem=strict", "NoNewPrivileges=yes", "IPAddressDeny=any",
                                                  "RestrictAddressFamilies=AF_UNIX", "PrivateDevices=yes")))
    wsock = read(UNITS, "osyr-llama-wake.socket")
    check("wake-socket-unit", f"ListenStream={mu.GUARD_WAKE_SOCKET}" in wsock and "SocketMode=0666" in wsock
          and "WantedBy=sockets.target" in wsock)
    guard = read(UNITS, "osyr-llama-guard.service")
    check("guard-unit-has-wake", f"--wake {mu.GUARD_WAKE_SOCKET}" in guard and "Requires=osyr-llama.service" not in guard
          and "Wants=osyr-llama.service" not in guard)
    preset = read(OVERLAY, "etc", "systemd", "system-preset", "10-osyr.preset")
    check("preset-enables-wake-socket", "enable osyr-llama-wake.socket" in preset)
    check("preset-does-not-enable-model", not re.search(r"^enable osyr-llama\.service", preset, re.M))
    post = read(ROOT, "board", "osyr", "post-build.sh")
    check("post-build-no-model-at-boot", not re.search(r'^ln .*osyr-llama\.service', post, re.M))
    check("no-unit-wants-the-model-but-wake", all("osyr-llama.service" not in re.findall(r"^(?:Wants|Requires|BindsTo)=(.*)$",
                                                  read(UNITS, f), re.M).__str__()
                                                  for f in os.listdir(UNITS) if f.endswith(".service")
                                                  and f != "osyr-llama-wake.service"))
    status = read(OVERLAY, "usr", "bin", "osyr-status")
    check("bar-polls-without-waking", "llamaclient.urlopen(LLAMA, timeout=1, poll=True)" in status)
    check("bar-holds-only-for-local", re.search(r"model_hold\(False\)[^\n]*\n[^\n]*return \"remote\"", status) is not None
          and "    model_hold(True)\n" in status)
    chat = read(OVERLAY, "usr", "bin", "osyr-chat")
    check("chat-holds-when-it-waits-for-local", re.search(r"def wait_for_server\(\):\n[^\n]*\n    hold_model\(\)", chat) is not None)
    models = read(OVERLAY, "usr", "lib", "osyr", "osyr", "models.py")
    check("model-switch-does-not-start-idle-model", '"try-restart", "osyr-llama.service"' in models)
    live = read(OVERLAY, "usr", "lib", "osyr", "osyr", "live.py")
    check("live-update-knows-wake", '"usr/lib/osyr/osyr-llama-wake": ["osyr-llama-wake.service"]' in live)
    # Nothing that only looks at the model may load it
    for rel, needle in (("usr/lib/osyr/osyr/power.py", "/slots"), ("usr/lib/osyr/osyr/docsearch.py", "/slots"),
                        ("usr/lib/osyr/osyr/meeting.py", "/slots")):
        check(f"look-is-slots-only-{os.path.basename(rel)}", needle in read(OVERLAY, rel))
    conf = read(OVERLAY, "etc", "osyr", "llama.conf")
    check("conf-explains-on-demand", "not started at boot" in conf)


def behaviour():
    """What the programs do with the model, against the fake wake socket and a guard with nothing behind it."""
    import types
    from osyr import ai
    wsock = os.path.join(TMP, "w9.sock")
    fw = FakeWake(wsock)
    gsock = os.path.join(TMP, "g9.sock")
    env = dict(os.environ, OSYR_LIB=LIB)
    proc = subprocess.Popen([sys.executable, "-I", GUARD, "--role", "llama", "--upstream", os.path.join(TMP, "none.sock"),
                             "--listen", gsock, "--wake", wsock], env=env, stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE, text=True)
    old_hosts, old_wake = dict(llamaclient.HOSTS), mu.GUARD_WAKE_SOCKET
    llamaclient.HOSTS["llama.osyr-guard"] = gsock
    mu.GUARD_WAKE_SOCKET = wsock
    os.environ.pop("OSYR_LLAMA_PORT", None)
    try:
        until(lambda: os.path.exists(gsock) and os.stat(gsock).st_mode & 0o777 == 0o666)
        # An outside provider: status, the bar's look and a report's look never touch the model
        remote = {"name": "x", "url": "http://127.0.0.1:9/v1", "model": "m", "local": False}
        keep = (ai.provider, ai.reachable, ai.context_of)
        ai.provider, ai.reachable, ai.context_of = (lambda name=None: dict(remote)), (lambda p: (True, None)), (lambda p: 1)
        try:
            ai.status(types.SimpleNamespace())
        finally:
            ai.provider, ai.reachable, ai.context_of = keep
        try:
            llamaclient.urlopen("http://llama.osyr-guard/health", timeout=3, poll=True)
        except OSError:
            pass
        try:
            llamaclient.urlopen("http://llama.osyr-guard/slots", timeout=3)
        except OSError:
            pass
        check("remote-provider-nothing-wakes-the-model", fw.total == 0, fw.total)
        # Local chosen and the model not loaded: status wakes it and says AI_LOADING, as it did while it loaded
        local = dict(ai.LOCAL, name="local")
        keep = ai.provider
        ai.provider = lambda name=None: dict(local)
        try:
            r = ai.status(types.SimpleNamespace())
        finally:
            ai.provider = keep
        until(lambda: fw.total >= 1)   # (status hangs up at once: the fake's thread may not have counted it yet)
        check("local-idle-status-wakes-and-says-loading", fw.total == 1 and r.code == "AI_LOADING" and not r.ok
              and "Wait a few seconds" in str(r.hint if hasattr(r, "hint") else r.next), (fw.total, r.code))
        # The chat's hold follows the provider it really uses
        src = read(OVERLAY, "usr", "bin", "osyr-chat")
        a = src.index("MODEL_HOLD = []")
        b = src.index("def wait_for_server()")
        ns = {"llamaclient": types.SimpleNamespace(hold=lambda: llamaclient.hold(wsock))}
        exec(src[a:b], ns)
        base = fw.total
        ns["sync_model_hold"](True)
        check("chat-local-holds", until(lambda: fw.open >= 1) and fw.total == base + 1)
        ns["sync_model_hold"](True)
        check("chat-local-holds-once", fw.total == base + 1, fw.total)
        ns["sync_model_hold"](False)
        check("chat-switch-to-remote-releases", not ns["MODEL_HOLD"] and until(lambda: fw.open == 0), fw.open)
        ns["sync_model_hold"](True)
        check("chat-back-to-local-holds-again", until(lambda: fw.total == base + 2) and len(ns["MODEL_HOLD"]) == 1,
              fw.total)
        ns["sync_model_hold"](False)
    finally:
        llamaclient.HOSTS.clear()
        llamaclient.HOSTS.update(old_hosts)
        mu.GUARD_WAKE_SOCKET = old_wake
        proc.kill()
        proc.communicate()
    # A wake program that closes as the request arrives (it was ending): refused 503, never sent on
    closer = os.path.join(TMP, "closer.sock")
    cs = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    cs.bind(closer)
    cs.listen(8)
    seen = []

    def shut():
        while True:
            try:
                c, _ = cs.accept()
            except OSError:
                return
            seen.append(1)
            c.close()
    threading.Thread(target=shut, daemon=True).start()
    up = os.path.join(TMP, "up9.sock")
    srv = fake_llama(up)
    g9 = os.path.join(TMP, "g10.sock")
    p9 = subprocess.Popen([sys.executable, "-I", GUARD, "--role", "llama", "--upstream", up, "--listen", g9,
                           "--wake", closer], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        until(lambda: os.path.exists(g9) and os.stat(g9).st_mode & 0o777 == 0o666)
        Fake.requests[:] = []
        out = http_over_unix(g9, b"POST /completion HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\n{}", timeout=20)
        check("wake-empty-reply-retried-then-503", b" 503 " in out.split(b"\r\n")[0] and len(seen) == 2, (out[:40], len(seen)))
        check("wake-empty-reply-never-sent-on", "/completion" not in Fake.requests, Fake.requests)
    finally:
        p9.kill()
        p9.communicate()
        srv.shutdown()
        cs.close()


rules()
behaviour()
waker()
program()
guard_with_wake()
client_and_image()
print(f"{len(names) - len(bad)}/{len(names)} cases pass")
sys.exit(1 if bad else 0)
