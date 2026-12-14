#!/usr/bin/env python3
"""OSYR — cases for the chat's saved fixed prompt behind the model guard (osyr/warmup.py, osyr-chat warm_prefix and
local_post; docs/MULTIUSER-PLAN.md 2.5, M4 of v0.60.0).

Usage: tests/warmup_cases.py     prints the cases that fail; exit code 1 if any. No model, no root.

- the saved state's name carries the account's uid and is what the guard accepts as the caller's (and only theirs);
- the chat reaches the local model through the guard's socket, says "chat" for its own slot, and the read-ahead is
  saved and then restored through a real guard in front of a fake llama-server;
- where the guard refuses saving (a computer with more than one person) the read-ahead still happens, for this
  session only ("read"), and nothing breaks.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import ThreadingMixIn, UnixStreamServer

import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
GUARD = os.path.join(LIB, "osyr-llama-guard")
sys.path.insert(0, LIB)
HOME = tempfile.mkdtemp(prefix="osyr-warmup-")
os.environ.update(HOME=HOME, XDG_STATE_HOME=os.path.join(HOME, "state"), XDG_RUNTIME_DIR=HOME,
                  XDG_CONFIG_HOME=os.path.join(HOME, "config"), XDG_DATA_HOME=os.path.join(HOME, "data"),
                  OSYR_FALKEN_APPS="0", LANG="en_US.UTF-8", LC_ALL="en_US.UTF-8", LANGUAGE="en")
os.environ.pop("OSYR_LLAMA_PORT", None)
from osyr import multiuser as mu  # noqa: E402
from osyr import llamaclient, warmup  # noqa: E402

bad, names = [], []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


# --- The name ----------------------------------------------------------------------------------------------------

me = os.getuid()
n = warmup.slot_name("q.gguf", 5, "b8117", "the prefix")
check("name-has-uid", n.startswith(f"prefix-u{me}-") and mu.SLOT_FILE_RE.match(n), n)
check("name-is-callers", mu.slot_file_ok(n, me) and not mu.slot_file_ok(n, me + 1))
check("name-stable", n == warmup.slot_name("q.gguf", 5, "b8117", "the prefix"))
check("name-per-uid", warmup.slot_name("q.gguf", 5, "b8117", "the prefix", uid=1001)
      != warmup.slot_name("q.gguf", 5, "b8117", "the prefix", uid=1002))
check("name-per-prompt", n != warmup.slot_name("q.gguf", 5, "b8117", "another prefix"))


# --- A fake llama-server -----------------------------------------------------------------------------------------

class Llama(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    posts, saved, headers_seen = [], set(), []
    refuse_save = False

    def log_message(self, *a):
        pass

    def address_string(self):
        return "local"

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
        if self.path == "/health":
            return self.j(200, {"status": "ok"})
        if self.path == "/props":
            return self.j(200, {"model_path": "/m/q.gguf", "build_info": "b8117-35acaa0",
                                "default_generation_settings": {"n_ctx": 16384}, "n_ctx": 16384})
        self.j(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        Llama.posts.append(self.path)
        Llama.headers_seen.append({k.lower(): v for k, v in self.headers.items()})
        if self.path == "/apply-template":
            return self.j(200, {"prompt": "<|im_start|>system\n" + "x" * 4000 + "<|im_end|>\n<|im_start|>user\n@@Q@@"})
        if self.path == "/tokenize":
            return self.j(200, {"tokens": list(range(len(body.get("content", "")) // 4))})
        if self.path.startswith("/slots/0?action=restore"):
            return self.j(200, {}) if body.get("filename") in Llama.saved else self.j(404, {"error": "no"})
        if self.path.startswith("/slots/0?action=save"):
            if Llama.refuse_save:
                return self.j(403, {"error": {"code": 403, "type": "osyr_guard"}})
            Llama.saved.add(body.get("filename"))
            return self.j(200, {})
        if self.path.startswith("/slots/"):
            return self.j(200, {})
        if self.path == "/completion":
            return self.j(200, {"content": ""})
        self.j(404, {})


class UnixLlama(ThreadingMixIn, UnixStreamServer):
    daemon_threads = True


def load_chat():
    loader = importlib.machinery.SourceFileLoader("osyr_chat_warmup", os.path.join(OVERLAY, "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_warmup", loader))
    with contextlib.redirect_stdout(io.StringIO()):
        loader.exec_module(chat)
    return chat


chat = load_chat()
check("chat-base-guard", chat.BASE == "http://llama.osyr-guard", chat.BASE)
src = open(os.path.join(OVERLAY, "bin", "osyr-chat")).read()
check("chat-no-tcp-default", "8083" not in src and "127.0.0.1" not in src)


# --- Through a real guard ----------------------------------------------------------------------------------------

def through_guard():
    tmp = tempfile.mkdtemp(prefix="osyr-warmup-g-")
    up, gsock = os.path.join(tmp, "up.sock"), os.path.join(tmp, "g.sock")
    srv = UnixLlama(up, Llama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    proc = subprocess.Popen([sys.executable, "-I", GUARD, "--role", "llama", "--upstream", up, "--listen", gsock],
                            env=dict(os.environ, OSYR_LIB=LIB), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            text=True)
    old = dict(llamaclient.HOSTS)
    llamaclient.HOSTS["llama.osyr-guard"] = gsock
    try:
        for _ in range(100):
            if os.path.exists(gsock) and os.stat(gsock).st_mode & 0o777 == 0o666:
                break
            time.sleep(0.05)
        check("server-ready-through-guard", chat.server_ready())
        Llama.posts[:], Llama.headers_seen[:] = [], []
        got = chat.warm_prefix(limit=None)
        if mu.one_person():
            check("warm-saved-through-guard", got.get("outcome") == "saved" and got.get("file", "").startswith(
                f"prefix-u{me}-") and any(p.startswith("/slots/0?action=save") for p in Llama.posts), (got, Llama.posts))
            check("warm-erased-first", Llama.posts[:2] == ["/apply-template", "/slots/0?action=erase"]
                  or "/slots/0?action=erase" in Llama.posts, Llama.posts)
            Llama.posts[:] = []
            again = chat.warm_prefix(limit=None)
            check("warm-restored-through-guard", again.get("outcome") == "restored" and "/completion" not in Llama.posts,
                  (again, Llama.posts))
        else:
            check("warm-read-two-people", got.get("outcome") == "read", got)
        check("guard-strips-kind-header", not any(mu.SLOT_HEADER.lower() in h for h in Llama.headers_seen))
    finally:
        llamaclient.HOSTS.clear()
        llamaclient.HOSTS.update(old)
        proc.terminate()
        proc.communicate(timeout=10)
        srv.shutdown()
        srv.server_close()


through_guard()


# --- A server that refuses saving (a computer with more than one person), on a TCP port of the tests ----------------

def refused_save():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Llama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    old = chat.BASE
    chat.BASE = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        Llama.refuse_save, Llama.saved = True, set()
        Llama.posts[:], Llama.headers_seen[:] = [], []
        got = chat.warm_prefix(limit=None)
        check("save-refused-still-read", got.get("outcome") == "read" and got.get("save") == "HTTP 403"
              and "/completion" in Llama.posts, (got, Llama.posts))
        check("chat-says-chat", all(h.get(mu.SLOT_HEADER.lower()) == "chat" for h in Llama.headers_seen),
              Llama.headers_seen)
        Llama.headers_seen[:] = []
        chat.local_post("/completion", {"prompt": "x"}, kind="side")
        check("local-post-side", Llama.headers_seen[-1].get(mu.SLOT_HEADER.lower()) == "side", Llama.headers_seen)
    finally:
        Llama.refuse_save = False
        chat.BASE = old
        server.shutdown()
        server.server_close()


refused_save()
print(f"{len(names) - len(bad)}/{len(names)} cases pass")
sys.exit(1 if bad else 0)
