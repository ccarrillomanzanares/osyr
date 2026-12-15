#!/usr/bin/env python3
"""OSYR — cases for the model guard (usr/lib/osyr/osyr-llama-guard, docs/MULTIUSER-PLAN.md 2.5, M4 of v0.60.0).

Usage: tests/llamaguard_cases.py     prints the cases that fail; exit code 1 if any. No model, no root.

1. The rules (the Guard class, driven with any uid): id_slot is the guard's whatever the client sends, n and n_cmpl
   dropped; erase and "read from the start" when a slot's user changes (and after a start); save and restore only
   of the caller's own file, only with one person, save only of a slot the caller used last; unknown paths, methods
   and actions refused; the roles (vision: one slot; embeddings: their paths only).
2. The real thing on sockets: the guard started as a program in front of a fake llama-server on a unix socket that
   answers /slots with prompt text; requests through the guard's unix socket and the old TCP port (uid from
   /proc/net/tcp); streamed answers pass as they come; /slots reduced; osyr/llamaclient.py reaches it.
3. The image's side: osyr-llama (--cache-ram 0, unix sockets only, slot saving only with one person) and the units
   (one service user for the servers and the guard, 0700 folders, sockets at multiuser's paths), and no client of
   the model left on a TCP port (grep).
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
import urllib.request
from http.server import BaseHTTPRequestHandler
from socketserver import ThreadingMixIn, UnixStreamServer

import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
GUARD = os.path.join(LIB, "osyr-llama-guard")
UNITS = os.path.join(OVERLAY, "etc", "systemd", "system")
sys.path.insert(0, LIB)
from osyr import multiuser as mu  # noqa: E402
from osyr import llamaclient, warmup  # noqa: E402

TMP = tempfile.mkdtemp(prefix="osyr-guard-")
bad, names = [], []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def load_guard():
    loader = importlib.machinery.SourceFileLoader("osyr_llama_guard", GUARD)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_llama_guard", loader))
    loader.exec_module(mod)
    return mod


G = load_guard()


def refused(fn):
    try:
        fn()
    except G.Refused as e:
        return e.status
    return None


# --- 1. The rules ---------------------------------------------------------------------------------------------

def rules():
    logs = []
    people = [True]
    g = G.Guard("llama", "/nonexistent", one_person=lambda: people[0], log=logs.append)
    hdr = lambda kind: {mu.SLOT_HEADER.lower(): kind} if kind else {}  # noqa: E731
    body = json.dumps({"prompt": "hi", "id_slot": 1, "slot_id": 1, "n": 2, "n_cmpl": 2}).encode()

    p = g.route(1000, "POST", "/completion", hdr("chat"), body)
    check("id-slot-chat", p["data"].get("id_slot") == 0 and p["slot"] == 0, p)
    check("n-dropped", not {"n", "n_cmpl", "slot_id"} & set(p["data"]), p["data"])
    p = g.route(1000, "POST", "/v1/chat/completions", hdr(None), json.dumps({"id_slot": 0}).encode())
    check("id-slot-no-header-side", p["data"].get("id_slot") == 1, p)
    p = g.route(1000, "POST", "/v1/chat/completions", hdr("root-please"), json.dumps({"id_slot": 0}).encode())
    check("id-slot-unknown-kind-side", p["data"].get("id_slot") == 1, p)
    p = g.route(1000, "POST", "/v1/chat/completions?id_slot=0", hdr("side"), b"{}")
    check("query-dropped", p["path"] == "/v1/chat/completions" and p["data"].get("id_slot") == 1, p)
    check("body-not-json", refused(lambda: g.route(1000, "POST", "/completion", {}, b"nope")) == 400)
    check("body-not-object", refused(lambda: g.route(1000, "POST", "/completion", {}, b"[1]")) == 400)
    check("uid-unknown-refused", refused(lambda: g.route(None, "GET", "/health", {}, b"")) == 403)

    for method, path in (("POST", "/slots/0?action=erase"), ("POST", "/v1/models"), ("POST", "/lora-adapters"),
                         ("POST", "/props"), ("GET", "/metrics"), ("POST", "/infill"), ("POST", "/v1/completions"),
                         ("GET", "/v1/../slots"), ("GET", "/%73lots"), ("PUT", "/completion"),
                         ("DELETE", "/slots/0"), ("POST", "/slots/0"), ("POST", "/slots/0?action=save&x=1"),
                         ("POST", "/slots/0?action=save&action=restore"), ("POST", "/embedding"),
                         ("GET", "//health"), ("GET", "/slots/0")):
        check(f"refused-{method}-{path}", refused(lambda: g.route(1000, method, path, {}, b"{}")) in (403, 404))
    check("get-slots-answered-by-guard", g.route(1000, "GET", "/slots", {}, b"") == {"answer": "slots"})
    check("passes-health", g.route(1000, "GET", "/health", {}, b"")["path"] == "/health")
    # (osyr ai status / ai use local / the context detection ask the loaded model's name: 15 Dec 2026, QEMU)
    check("passes-models-get", g.route(1000, "GET", "/v1/models", {}, b"")["path"] == "/v1/models")
    check("passes-apply-template", g.route(1000, "POST", "/apply-template", {}, b'{"x":1}')["body"] == b'{"x":1}')
    check("passes-tokenize-no-slot", g.route(1000, "POST", "/tokenize", {}, b"{}")["slot"] is None)

    # Save and restore
    own = warmup.slot_name("m.gguf", 1, "b1", "prefix", uid=1000)
    other = warmup.slot_name("m.gguf", 1, "b1", "prefix", uid=1001)
    sbody = lambda n: json.dumps({"filename": n}).encode()  # noqa: E731
    check("save-other-file-refused", refused(lambda: g.route(1000, "POST", "/slots/0?action=save", hdr("chat"),
                                                             sbody(other))) == 403)
    check("restore-other-file-refused", refused(lambda: g.route(1000, "POST", "/slots/0?action=restore",
                                                                hdr("chat"), sbody(other))) == 403)
    check("save-path-name-refused", refused(lambda: g.route(1000, "POST", "/slots/0?action=save", hdr("chat"),
                                                            sbody("../" + own))) == 403)
    p = g.route(1000, "POST", "/slots/1?action=restore", hdr("chat"), sbody(own))
    check("restore-slot-from-kind", p["path"] == "/slots/0?action=restore" and p["data"] == {"filename": own}, p)
    people[0] = False
    check("save-refused-two-people", refused(lambda: g.route(1000, "POST", "/slots/0?action=save", hdr("chat"),
                                                             sbody(own))) == 403)
    check("restore-refused-two-people", refused(lambda: g.route(1000, "POST", "/slots/0?action=restore",
                                                                hdr("chat"), sbody(own))) == 403)
    people[0] = True

    # Hand-over of a slot
    erased = []
    erase = lambda s: erased.append(s) or True  # noqa: E731
    save = g.route(1000, "POST", "/slots/0?action=save", hdr("chat"), sbody(own))
    check("save-unknown-owner-refused", refused(lambda: g.take(1000, save, erase)) == 403, g.owner)
    first = g.route(1000, "POST", "/completion", hdr("chat"), b'{"prompt": "A secret", "cache_prompt": true}')
    sent = json.loads(g.take(1000, first, erase))
    check("first-use-erases", erased == [0] and sent.get("cache_prompt") is False, (erased, sent))
    again = g.route(1000, "POST", "/completion", hdr("chat"), b'{"prompt": "A secret 2", "cache_prompt": true}')
    sent = json.loads(g.take(1000, again, erase))
    check("same-uid-keeps-cache", erased == [0] and sent.get("cache_prompt") is True, (erased, sent))
    check("save-own-slot", g.take(1000, save, erase) == sbody(own))
    b = g.route(1001, "POST", "/v1/chat/completions", hdr("chat"), b'{"messages": []}')
    sent = json.loads(g.take(1001, b, erase))
    check("uid-change-erases", erased == [0, 0] and sent.get("cache_prompt") is False and g.owner[0] == 1001,
          (erased, sent, g.owner))
    check("uid-change-logged", any("now uid 1001 (was 1000)" in x for x in logs), logs)
    check("save-after-other-refused", refused(lambda: g.take(1000, save, erase)) == 403)
    side = g.route(1000, "POST", "/completion", hdr("side"), b"{}")
    g.take(1000, side, erase)
    check("slots-tracked-apart", g.owner == {0: 1001, 1: 1000} and erased == [0, 0, 1], (g.owner, erased))
    restore = g.route(1000, "POST", "/slots/0?action=restore", hdr("chat"), sbody(own))
    sent = g.take(1000, restore, erase)
    check("restore-takes-over-after-erase", erased[-1] == 0 and g.owner[0] == 1000 and sent == sbody(own)
          and b"cache_prompt" not in sent, (erased, g.owner, sent))
    check("save-after-restore", g.take(1000, save, erase) == sbody(own))
    check("no-content-in-log", not any("secret" in x.lower() for x in logs), logs)

    # Vision: one slot, nothing saved, erase not possible there (multimodal): read from the start instead
    v = G.Guard("vision", "/nonexistent", one_person=lambda: True, log=logs.append)
    p = v.route(1000, "POST", "/v1/chat/completions", hdr("chat"), b'{"id_slot": 1}')
    check("vision-one-slot", p["data"].get("id_slot") == 0, p)
    verased = []
    sent = json.loads(v.take(1000, p, lambda s: verased.append(s)))
    check("vision-uid-change-no-reuse", sent.get("cache_prompt") is False and verased == [], (sent, verased))
    check("vision-no-slot-actions", refused(lambda: v.route(1000, "POST", "/slots/0?action=save", {},
                                                            sbody(own))) in (403, 404))
    check("vision-no-tokenize", refused(lambda: v.route(1000, "POST", "/tokenize", {}, b"{}")) == 404)
    check("vision-no-slots-list", refused(lambda: v.route(1000, "GET", "/slots", {}, b"")) == 404)

    # Embeddings: their paths, the body as sent
    e = G.Guard("embed", "/nonexistent", log=logs.append)
    p = e.route(1000, "POST", "/v1/embeddings", {}, b'{"input": ["a"]}')
    check("embed-passes-body", p["body"] == b'{"input": ["a"]}' and p["slot"] is None, p)
    check("embed-no-completion", refused(lambda: e.route(1000, "POST", "/completion", {}, b"{}")) == 404)
    check("embed-no-slots", refused(lambda: e.route(1000, "GET", "/slots", {}, b"")) == 404)

    check("paths-from-multiuser", set(G.ROLES["llama"]["get"]) | set(G.ROLES["llama"]["post"])
          >= set(mu.GUARD_PATHS), G.ROLES["llama"])

    # The uid of a TCP connection, from a /proc/net/tcp of our own making
    tcp = os.path.join(TMP, "tcp")
    with open(tcp, "w") as f:
        f.write("  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n")
        f.write("   0: 0100007F:1F93 00000000:0000 0A 00000000:00000000 00:00000000 00000000 61184 0 1 1\n")
        f.write("   1: 0100007F:D431 0100007F:1F93 01 00000000:00000000 00:00000000 00000000  1001 0 2 1\n")
        f.write("   2: 0100007F:1F93 0100007F:D431 01 00000000:00000000 00:00000000 00000000 61184 0 3 1\n")
    check("tcp-uid-of-client", G.peer_uid_tcp(("127.0.0.1", 0xD431), ("127.0.0.1", 8083), tcp) == 1001)
    check("tcp-uid-unknown", G.peer_uid_tcp(("127.0.0.1", 0xD432), ("127.0.0.1", 8083), tcp) is None)
    # only an established connection counts (a closed one's leftover line may name someone else), and never root
    with open(tcp, "a") as f:
        f.write("   3: 0100007F:D433 0100007F:1F93 06 00000000:00000000 00:00000000 00000000  1002 0 4 1\n")
        f.write("   4: 0100007F:D434 0100007F:1F93 01 00000000:00000000 00:00000000 00000000     0 0 5 1\n")
    check("tcp-only-established", G.peer_uid_tcp(("127.0.0.1", 0xD433), ("127.0.0.1", 8083), tcp) is None)
    check("tcp-root-unknown", G.peer_uid_tcp(("127.0.0.1", 0xD434), ("127.0.0.1", 8083), tcp) is None)


# --- 2. On sockets --------------------------------------------------------------------------------------------

class Fake:
    requests = []    # (method, path, headers, body)
    slow = threading.Event()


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
        Fake.requests.append(("GET", self.path, dict(self.headers), b""))
        if self.path == "/health":
            return self.j(200, {"status": "ok"})
        if self.path == "/props":
            return self.j(200, {"model_path": "/m/q.gguf", "build_info": "b8117"})
        if self.path == "/slots":
            return self.j(200, [{"id": 0, "is_processing": True, "prompt": "MY SECRET NOTES",
                                 "next_token": [{"n_decoded": 3}]}, {"id": 1, "is_processing": False, "prompt": ""}])
        self.j(404, {"error": "no"})

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        Fake.requests.append(("POST", self.path, dict(self.headers), body))
        if self.path.startswith("/slots/"):
            return self.j(200, {"id_slot": int(self.path.split("/")[2].split("?")[0])})
        d = json.loads(body or b"{}")
        if d.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for i in range(3):
                self.wfile.write(f'data: {{"n": {i}}}\n\n'.encode())
                self.wfile.flush()
                time.sleep(0.05)
            self.wfile.write(b"data: [DONE]\n\n")
            self.close_connection = True
            return
        if d.get("prompt") == "slow":
            Fake.slow.wait(5)
        self.j(200, {"content": "ok", "id_slot": d.get("id_slot")})


class FakeServer(ThreadingMixIn, UnixStreamServer):
    daemon_threads = True
    broken = []

    def handle_error(self, request, client_address):
        self.broken.append(sys.exc_info()[0].__name__)   # (the server's answer to a client that went away)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def raw_request(addr, data, family=socket.AF_UNIX, timeout=10):
    s = socket.socket(family, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(addr)
    s.sendall(data)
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


def on_sockets():
    up = os.path.join(TMP, "up.sock")
    gsock = os.path.join(TMP, "g.sock")
    srv = FakeServer(up, FakeHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = free_port()
    env = dict(os.environ, OSYR_LIB=LIB)
    proc = subprocess.Popen([sys.executable, "-I", GUARD, "--role", "llama", "--upstream", up, "--listen", gsock,
                             "--listen-tcp", str(port)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True)
    try:
        for _ in range(100):
            if os.path.exists(gsock) and os.stat(gsock).st_mode & 0o777 == 0o666:
                break
            time.sleep(0.05)
        check("guard-socket-0666", os.path.exists(gsock) and os.stat(gsock).st_mode & 0o777 == 0o666)
        old_hosts = dict(llamaclient.HOSTS)
        llamaclient.HOSTS["llama.osyr-guard"] = gsock
        os.environ.pop("OSYR_LLAMA_PORT", None)
        base = llamaclient.base("llama")
        try:
            check("client-base-guard", base == "http://llama.osyr-guard", base)
            with llamaclient.urlopen(base + "/health", timeout=5) as r:
                check("health-through-guard", r.status == 200 and json.load(r) == {"status": "ok"})
            with llamaclient.urlopen(base + "/slots", timeout=5) as r:
                slots = json.load(r)
            check("slots-reduced", slots == [{"id": 0, "is_processing": True}, {"id": 1, "is_processing": False}],
                  slots)
            check("slots-no-prompt-text", "SECRET" not in json.dumps(slots))
            Fake.requests[:] = []
            req = urllib.request.Request(base + "/v1/chat/completions", headers={"Content-Type": "application/json"},
                                         data=json.dumps({"messages": [], "stream": True, "id_slot": 1}).encode())
            with llamaclient.urlopen(req, timeout=10, kind="chat") as r:
                lines = [x.decode().strip() for x in r if x.strip()]
            check("stream-passes", lines == ['data: {"n": 0}', 'data: {"n": 1}', 'data: {"n": 2}', "data: [DONE]"],
                  lines)
            paths = [(m, p) for m, p, _, _ in Fake.requests]
            check("erase-before-first", paths == [("POST", "/slots/0?action=erase"), ("POST", "/v1/chat/completions")],
                  paths)
            sent = json.loads(Fake.requests[-1][3])
            check("server-got-slot-0", sent.get("id_slot") == 0 and sent.get("cache_prompt") is False, sent)
            check("no-client-header-upstream", not any(k.lower() == mu.SLOT_HEADER.lower()
                                                       for k in Fake.requests[-1][2]), Fake.requests[-1][2])
            Fake.requests[:] = []
            with llamaclient.urlopen(base + "/completion", data=b'{"prompt": "x", "id_slot": 0}', timeout=5) as r:
                got = json.load(r)
            check("no-header-side-slot", got.get("id_slot") == 1, got)
            Fake.requests[:] = []
            with llamaclient.urlopen(base + "/completion", data=b'{"prompt": "x"}', timeout=5, kind="chat") as r:
                json.load(r)
            check("same-uid-no-erase", [p for _, p, _, _ in Fake.requests] == ["/completion"]
                  and "cache_prompt" not in json.loads(Fake.requests[-1][3]), Fake.requests)

            own = warmup.slot_name("m.gguf", 1, "b1", "prefix")
            other = warmup.slot_name("m.gguf", 1, "b1", "prefix", uid=os.getuid() + 1)
            if mu.one_person():
                with llamaclient.urlopen(base + "/slots/0?action=save", timeout=5, kind="chat",
                                         data=json.dumps({"filename": own}).encode()) as r:
                    check("save-own-through-guard", r.status == 200)
                check("save-forwarded", Fake.requests[-1][1] == "/slots/0?action=save"
                      and json.loads(Fake.requests[-1][3]) == {"filename": own}, Fake.requests[-1])
            try:
                llamaclient.urlopen(base + "/slots/0?action=restore", timeout=5, kind="chat",
                                    data=json.dumps({"filename": other}).encode())
                code = 200
            except urllib.error.HTTPError as e:
                code = e.code
                err = json.load(e)
            check("restore-other-refused", code == 403 and err["error"]["type"] == "osyr_guard", code)
            try:
                llamaclient.urlopen(base + "/slots/0?action=erase", data=b"{}", timeout=5)
                code = 200
            except urllib.error.HTTPError as e:
                code = e.code
            check("erase-refused", code == 403, code)
            try:
                llamaclient.urlopen(base + "/metrics", timeout=5)
                code = 200
            except urllib.error.HTTPError as e:
                code = e.code
            check("unknown-path-404", code == 404, code)

            # The old port: the same guard, the uid from /proc/net/tcp
            Fake.requests[:] = []
            out = raw_request(("127.0.0.1", port), b"POST /completion HTTP/1.1\r\nHost: x\r\nContent-Length: 12\r\n"
                              b"X-OSYR-Slot: chat\r\n\r\n{\"prompt\":1}", socket.AF_INET)
            check("legacy-tcp-passes", out.startswith(b"HTTP/1.1 200") and b'"id_slot": 0' in out, out[:200])
            out = raw_request(("127.0.0.1", port), b"GET /slots HTTP/1.1\r\nHost: x\r\n\r\n", socket.AF_INET)
            check("legacy-tcp-slots-reduced", out.startswith(b"HTTP/1.1 200") and b"SECRET" not in out, out[:200])

            # Malformed requests
            out = raw_request(gsock, b"POST /completion HTTP/1.1\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n")
            check("chunked-refused", out.startswith(b"HTTP/1.1 411"), out[:60])
            out = raw_request(gsock, b"POST /completion HTTP/1.1\r\nContent-Length: 2\r\nContent-Length: 2\r\n\r\n{}")
            check("two-lengths-refused", out.startswith(b"HTTP/1.1 400"), out[:60])
            out = raw_request(gsock, b"POST /completion HTTP/1.1\r\nContent-Length: 999999999\r\n\r\n")
            check("too-large-refused", out.startswith(b"HTTP/1.1 413"), out[:60])
            out = raw_request(gsock, b"GET /health HTTP/1.1\r\n" + b"X-A: " + b"a" * 40000 + b"\r\n\r\n")
            check("huge-headers-refused", out.startswith(b"HTTP/1.1 431"), out[:60])
            out = raw_request(gsock, b"POST /completion HTTP/1.1\r\nContent-Length: 2\r\nExpect: 100-continue\r\n\r\n",
                              timeout=1)
            check("expect-continue", out.startswith(b"HTTP/1.1 100 Continue"), out[:60])

            # A client that gives up: the guard closes its connection to the server
            Fake.slow.clear()
            s = socket.socket(socket.AF_UNIX)
            s.connect(gsock)
            slow = b'{"prompt": "slow"}'
            s.sendall(b"POST /completion HTTP/1.1\r\nContent-Length: %d\r\n\r\n" % len(slow) + slow)
            time.sleep(0.3)
            s.close()
            time.sleep(0.3)
            Fake.slow.set()
            time.sleep(0.3)
            check("client-gone-closes-upstream", FakeServer.broken in (["BrokenPipeError"], ["ConnectionResetError"]), FakeServer.broken)
        finally:
            llamaclient.HOSTS.clear()
            llamaclient.HOSTS.update(old_hosts)
    finally:
        proc.terminate()
        try:
            _, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            _, err = proc.communicate()
        srv.shutdown()
        srv.server_close()
    me = os.getuid()
    check("journal-line-per-request", f"uid {me} POST /v1/chat/completions -> 200" in err, err[-2000:])
    check("journal-refusal", f"uid {me} POST /slots/0?action=restore -> 403" in err, err[-2000:])
    check("journal-client-gone", f"uid {me} POST /completion -> client gone" in err, err[-2000:])
    check("journal-no-content", "SECRET" not in err and "prompt" not in err, err[-2000:])
    check("journal-quiet-polls", "GET /health -> 200" not in err, err[-2000:])

    # No server behind the guard: 502 (the server's own "loading" is 503; osyr/power.py tells them apart)
    g3 = os.path.join(TMP, "g3.sock")
    p3 = subprocess.Popen([sys.executable, "-I", GUARD, "--upstream", os.path.join(TMP, "none.sock"), "--listen", g3],
                          env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            if os.path.exists(g3) and os.stat(g3).st_mode & 0o777 == 0o666:
                break
            time.sleep(0.05)
        out1 = raw_request(g3, b"GET /health HTTP/1.1\r\n\r\n")
        out2 = raw_request(g3, b"GET /slots HTTP/1.1\r\n\r\n")
        out3 = raw_request(g3, b"POST /completion HTTP/1.1\r\nX-OSYR-Slot: chat\r\nContent-Length: 2\r\n\r\n{}")
        check("no-server-502", all(o.startswith(b"HTTP/1.1 502") for o in (out1, out2, out3)), (out1[:40], out2[:40]))
    finally:
        p3.terminate()
        p3.wait(timeout=5)

    # On demand: an idle role exits by itself
    up2 = os.path.join(TMP, "e.sock")
    g2 = os.path.join(TMP, "ge.sock")
    p2 = subprocess.Popen([sys.executable, "-I", GUARD, "--role", "embed", "--upstream", up2, "--listen", g2,
                           "--exit-idle", "1"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        rc = p2.wait(timeout=15)
    except subprocess.TimeoutExpired:
        p2.kill()
        rc = None
    p2.communicate()
    check("idle-exit", rc == 0, rc)


# --- 3. The image's side ------------------------------------------------------------------------------------------

def read(*parts):
    with open(os.path.join(*parts)) as f:
        return f.read()


def unit_values(text, key):
    return [line.split("=", 1)[1].strip() for line in text.splitlines() if line.startswith(key + "=")]


def image_side():
    launcher = read(OVERLAY, "usr", "bin", "osyr-llama")
    code = "\n".join(x for x in launcher.splitlines() if not x.lstrip().startswith("#"))
    check("cache-ram-0-everywhere", code.count("--cache-ram 0") == 3, code.count("--cache-ram 0"))
    check("no-tcp-port", "--port" not in code and "127.0.0.1" not in code, "")
    check("sockets-at-multiuser-paths", "/run/osyr-llama/llama.sock" == mu.LLAMA_SOCKET
          and '${LLAMA_SOCKET:-/run/osyr-llama/llama.sock}' in code)
    m = re.search(r"if one_person; then(.*?)else(.*?)fi", code, re.S)
    check("slot-save-only-one-person", m and "--slot-save-path" in m.group(1) and "--slot-save-path" not in m.group(2)
          and code.count("--slot-save-path") == 1 and "rm -f" in m.group(2), m and m.groups())

    # one_person() of the launcher, with account tables of our own
    func = re.search(r"^one_person\(\) \{.*?^\}", launcher, re.S | re.M).group(0)
    passwd = os.path.join(TMP, "passwd")
    group = os.path.join(TMP, "group")

    def run_one(people):
        with open(passwd, "w") as f:
            f.write("root:x:0:0::/root:/bin/sh\n" + "".join(f"{n}:x:{1000 + i}:{1000 + i}::/home/{n}:/bin/sh\n"
                                                          for i, n in enumerate(people)))
        with open(group, "w") as f:
            f.write(f"{mu.GROUP}:x:{mu.GID}:{','.join(people)}\n")
        return subprocess.run(["sh", "-c", func + "\none_person"], env=dict(os.environ, OSYR_LIB=LIB,
                              OSYR_PASSWD=passwd, OSYR_GROUP=group)).returncode
    check("launcher-one-person", run_one(["ana"]) == 0)
    check("launcher-two-people", run_one(["ana", "bea"]) == 1)
    check("launcher-broken-lib-means-no-saving", subprocess.run(
        ["sh", "-c", func + "\none_person"], env=dict(os.environ, OSYR_LIB="/nonexistent")).returncode != 0)

    servers = {"osyr-llama.service": ("osyr-llama", mu.LLAMA_SOCKET),
               "osyr-llama-vision.service": ("osyr-llama-vision", "/run/osyr-llama-vision/vision.sock"),
               "osyr-embed.service": ("osyr-embed", "/run/osyr-embed/embed.sock")}
    for unit, (rundir, sock) in servers.items():
        t = read(UNITS, unit)
        check(f"{unit}-shared-user", unit_values(t, "User") == ["osyr-llama"] and unit_values(t, "DynamicUser") == ["yes"])
        check(f"{unit}-own-folder-0700", unit_values(t, "RuntimeDirectory") == [rundir]
              and unit_values(t, "RuntimeDirectoryMode") == ["0700"] and unit_values(t, "UMask") == ["0077"])
        check(f"{unit}-unix-only", unit_values(t, "RestrictAddressFamilies") == ["AF_UNIX"]
              and unit_values(t, "IPAddressDeny") == ["any"])
        check(f"{unit}-socket-in-folder", os.path.dirname(sock) == "/run/" + rundir)
        check(f"{unit}-socket-in-launcher", sock in launcher or sock == mu.LLAMA_SOCKET)
    guards = {"osyr-llama-guard": ("llama", mu.GUARD_SOCKET, mu.LLAMA_SOCKET),
              "osyr-llama-vision-proxy": ("vision", mu.GUARD_VISION_SOCKET, "/run/osyr-llama-vision/vision.sock"),
              "osyr-embed-proxy": ("embed", mu.GUARD_EMBED_SOCKET, "/run/osyr-embed/embed.sock")}
    for name, (role, listen, upstream) in guards.items():
        sk, sv = read(UNITS, name + ".socket"), read(UNITS, name + ".service")
        streams = unit_values(sk, "ListenStream")
        check(f"{name}-listens-guard-socket", streams[0] == listen and unit_values(sk, "SocketMode") == ["0666"],
              streams)
        check(f"{name}-tcp", streams[1:] == (["127.0.0.1:8083"] if role == "llama" else []), streams)
        ex = unit_values(sv, "ExecStart")
        check(f"{name}-runs-guard", ex and ex[0].startswith("/usr/lib/osyr/osyr-llama-guard --role " + role)
              and f"--upstream {upstream}" in ex[0], ex)
        check(f"{name}-shared-user", unit_values(sv, "User") == ["osyr-llama"] and unit_values(sv, "DynamicUser") == ["yes"])
        for k, v in (("ProtectSystem", "strict"), ("ProtectHome", "yes"), ("NoNewPrivileges", "yes"),
                     ("CapabilityBoundingSet", ""), ("PrivateDevices", "yes"), ("MemoryDenyWriteExecute", "yes")):
            check(f"{name}-sandbox-{k}", unit_values(sv, k) == [v], unit_values(sv, k))
        check(f"{name}-no-socket-proxyd", "systemd-socket-proxyd" not in sv)
    check("guard-socket-enabled", "enable osyr-llama-guard.socket" in read(OVERLAY, "etc", "systemd",
                                                                          "system-preset", "10-osyr.preset"))
    check("guard-executable", os.access(GUARD, os.X_OK) and read(GUARD).startswith("#!/usr/bin/python3 -I"))

    # No client of the model on a TCP port: every program goes through osyr/llamaclient.py (the guard's sockets)
    clients = ["usr/lib/osyr/osyr/" + f for f in ("ai.py", "docsearch.py", "sys.py", "power.py", "look.py",
                                                    "advise.py", "brief.py", "meeting.py", "agent/core.py",
                                                    "models.py", "llamaclient.py")]
    clients += ["usr/bin/" + f for f in ("osyr-chat", "osyr-status", "osyr-diag", "osyr-hwtest")]
    for rel in clients:
        text = read(OVERLAY, rel)
        hits = re.findall(r".*\b808[3-6]\b.*", text)
        check(f"no-model-port-{rel}", not hits, hits)
    for unit in os.listdir(UNITS):
        if unit.startswith(("osyr-llama", "osyr-embed")):
            t = read(UNITS, unit)
            check(f"no-old-ports-{unit}", not re.search(r"808[4-6]", t) and "127.0.0.1:8085" not in t)
    diag = read(OVERLAY, "usr", "bin", "osyr-diag")
    check("diag-through-guard", diag.count("--unix-socket \"$GUARD\"") == 2 and mu.GUARD_SOCKET in diag)

    # The client side: the guard's names never go to the network; ports from the environment for tests
    check("client-hosts", set(llamaclient.HOSTS.values()) == {mu.GUARD_SOCKET, mu.GUARD_VISION_SOCKET,
                                                              mu.GUARD_EMBED_SOCKET})
    os.environ["OSYR_LLAMA_PORT"] = "4321"
    check("client-env-port", llamaclient.base("llama") == "http://127.0.0.1:4321")
    os.environ.pop("OSYR_LLAMA_PORT")
    check("client-is-guard", llamaclient.is_guard("http://vision.osyr-guard/v1")
          and not llamaclient.is_guard("http://127.0.0.1:8083/v1"))
    from osyr import ai
    check("ai-local-through-guard", ai.LOCAL["url"] == "http://llama.osyr-guard/v1", ai.LOCAL)
    check("ai-header-local-only", ai.headers(ai.LOCAL, "chat").get(mu.SLOT_HEADER) == "chat"
          and mu.SLOT_HEADER not in ai.headers({"url": "https://x", "local": False}, "chat")
          and ai.headers(ai.LOCAL, "weird").get(mu.SLOT_HEADER) == "side")
    try:
        llamaclient.urlopen("http://embed.osyr-guard/health", timeout=2)
        how = "answered"
    except urllib.error.URLError as e:
        how = type(e.reason).__name__
    check("missing-guard-no-network", how in ("FileNotFoundError", "ConnectionRefusedError", "PermissionError"), how)


def limits():
    """What one person cannot do to the others: hold a connection with a slow request, take every connection, keep the
    slot by not reading the answer, flip a slot (erasing it) with tiny requests."""
    # the whole request within the time: a byte now and then does not keep it open
    a, b = socket.socketpair()
    stop = threading.Event()

    def drip():
        for ch in b"GET /health HTTP/1.1\r\nX: y":
            if stop.wait(0.15):
                return
            try:
                b.send(bytes([ch]))
            except OSError:
                return
    threading.Thread(target=drip, daemon=True).start()
    t0 = time.time()
    try:
        G.read_request(a, seconds=0.6)
        how = "read"
    except OSError as e:
        how = type(e).__name__
    stop.set()
    a.close(), b.close()
    check("request-total-deadline", how in ("timeout", "TimeoutError") and time.time() - t0 < 2, (how, time.time() - t0))

    # an upstream that answers without end, a client that never reads: dropped after SEND_SECONDS, slot lock free
    up = os.path.join(TMP, "flood.sock")
    ls = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    ls.bind(up)
    ls.listen(4)

    def flood():
        while True:
            try:
                c, _ = ls.accept()
            except OSError:
                return
            try:
                c.recv(65536)
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n")
                while True:
                    c.sendall(b"data: " + b"x" * 65536 + b"\n\n")
            except OSError:
                c.close()
    threading.Thread(target=flood, daemon=True).start()
    keep = G.SEND_SECONDS
    G.SEND_SECONDS = 0.5
    g = G.Guard("llama", upstream=up, log=lambda line: None)
    srv = G.Server(g)
    a, b = socket.socketpair()
    b.sendall(b"POST /completion HTTP/1.1\r\nX-OSYR-Slot: chat\r\nContent-Length: 2\r\n\r\n{}")
    t = threading.Thread(target=srv.handle, args=(a, None), daemon=True)
    t0 = time.time()
    t.start()
    t.join(15)
    G.SEND_SECONDS = keep
    free = g.lock(0).acquire(blocking=False)
    check("client-not-reading-dropped-slot-free", not t.is_alive() and free and time.time() - t0 < 10,
          (t.is_alive(), free, time.time() - t0))
    if free:
        g.lock(0).release()
    b.close()
    ls.close()

    # one person cannot take every connection
    me = os.getuid()
    srv.per_uid[me] = G.MAX_PER_UID
    a, b = socket.socketpair()
    b.sendall(b"GET /health HTTP/1.1\r\n\r\n")
    srv.handle(a, None)
    out = b.recv(4096)
    b.close()
    check("per-uid-connection-cap", out.startswith(b"HTTP/1.1 503") and b"too many requests of yours" in out
          and srv.per_uid.get(me) == G.MAX_PER_UID, out[:120])
    del srv.per_uid[me]

    # a slot stays with its last user a moment: another person's request waits, the same person's does not
    g = G.Guard("llama", upstream=up, log=lambda line: None)
    g.owner[0], g.last_used[0] = 1001, 1000.0
    check("slot-hold-other-waits", g.hold_wait(1002, 0, now=1003.0) == G.SLOT_HOLD_SECONDS - 3
          and g.hold_wait(1001, 0, now=1003.0) == 0 and g.hold_wait(1002, 0, now=1000.0 + G.SLOT_HOLD_SECONDS) == 0
          and g.hold_wait(1002, 1, now=1003.0) == 0)


rules()
limits()
on_sockets()
image_side()
print(f"{len(names) - len(bad)}/{len(names)} cases pass")
sys.exit(1 if bad else 0)
