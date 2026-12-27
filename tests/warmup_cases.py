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
import re
import os
import subprocess
import sys
import socket
import tempfile
import threading
import time
import types
import zlib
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

class Clock:
    """The chat's time where the reading speed matters (staged_flow): only the fake server's reads move time(), so a
    "slow computer" takes exactly what its speed says, however busy this machine is. The rest is the real module."""

    def __init__(self):
        self.now = time.time()

    def time(self):
        return self.now

    def __getattr__(self, name):
        return getattr(time, name)

class Llama(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    posts, saved, headers_seen = [], {}, []
    refuse_save = False
    with_tools = False      # /apply-template writes the tools first, as Qwen3.5's template does
    prompts, restored = [], []
    slot = []               # the tokens slot 0 holds: a failed restore empties it, as llama-server does
    joins = False           # a text that ends in "}" ends in another token than the same text followed by more
    drop_save = ()          # names whose save breaks the connection (not an HTTP error)
    tps = None              # reading speed (tokens/s) of a slow computer: a read moves clock (None: takes no time)
    clock = None            # the Clock the chat reads while tps is set
    on_read = None          # called after a read, before its answer (something that happens while the chat reads)
    stall = {}              # a prompt of this many tokens is not answered until this Event is set (a piece given up)
    reads = []              # the tokens each /completion really read (not those the slot already held)
    recurrent = False       # every prompt read from its first token (the slot taken by another program in between)

    @staticmethod
    def tokens(text):
        out = [zlib.crc32(text[i:i + 4].encode()) for i in range(0, len(text) - len(text) % 4, 4)]
        if Llama.joins and out and text.endswith("}"):
            out[-1] = -1
        return out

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
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):   # (a client that gave up)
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
            if Llama.with_tools:
                tools = "".join("\n" + json.dumps(t) for t in body.get("tools") or [])
                return self.j(200, {"prompt": "<|im_start|>system\n# Tools\n\n<tools>" + tools + "\n</tools>\n\n"
                                    + body["messages"][0]["content"] + "<|im_end|>\n<|im_start|>user\n@@Q@@"})
            return self.j(200, {"prompt": "<|im_start|>system\n" + "x" * 4000 + "<|im_end|>\n<|im_start|>user\n@@Q@@"})
        if self.path == "/tokenize":
            return self.j(200, {"tokens": Llama.tokens(body.get("content", ""))})
        if self.path.startswith("/slots/0?action=restore"):
            Llama.restored.append(body.get("filename"))
            if body.get("filename") in Llama.saved:
                Llama.slot = list(Llama.saved[body["filename"]])
                return self.j(200, {"id_slot": 0, "filename": body["filename"], "n_restored": len(Llama.slot)})
            Llama.slot = []
            # (llama-server b8117, server-context.cpp: a file that is not there, as one it cannot read)
            return self.j(400, {"error": {"code": 400, "message": "Unable to restore slot, no available space in KV "
                                          "cache or invalid slot save file", "type": "invalid_request_error"}})
        if self.path.startswith("/slots/0?action=save"):
            if Llama.refuse_save:
                return self.j(403, {"error": {"code": 403, "type": "osyr_guard"}})
            if body.get("filename") in Llama.drop_save:
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            Llama.saved[body.get("filename")] = list(Llama.slot)
            return self.j(200, {"id_slot": 0, "filename": body.get("filename"), "n_saved": len(Llama.slot)})
        if self.path.startswith("/slots/"):
            return self.j(200, {})
        if self.path == "/completion":
            Llama.prompts.append(body.get("prompt"))
            p = body.get("prompt")
            toks = list(p) if isinstance(p, list) else Llama.tokens(p or "")
            read = len(toks) if Llama.recurrent else len(toks) - warmup.common_tokens(Llama.slot, toks)
            Llama.reads.append(read)
            if Llama.tps:
                Llama.clock.now += read / Llama.tps
            if Llama.on_read:
                Llama.on_read(toks)
            if len(toks) in Llama.stall:
                Llama.stall[len(toks)].wait(120)
                return   # (the chat gave up; the slot is left as it was: nothing changes under the next start)
            Llama.slot = toks
            return self.j(200, {"content": "", "timings": {"prompt_n": read,
                                                           "prompt_per_second": float(Llama.tps or 5000)}})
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
        for _ in range(1200):   # (up to 60 s: a busy machine starts it late)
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
        proc.communicate(timeout=60)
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
        Llama.refuse_save, Llama.saved = True, {}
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


# --- The head: the prompt before the first use_ tool, saved apart and restored when the tools change ----------------
# (22 Dec 2026: on the i5-1035G1 laptop an application opened under "named" changed the tool list at token ~2,615 and
# llama-server, with the 4B's recurrent memory, read a 10,000-token prompt again from zero)

def tool(name, about="x" * 300):
    return {"type": "function", "function": {"name": name, "description": about, "parameters": {"type": "object"}}}


OSYR_T, STUB, OTHER = tool("osyr", "the osyr tool " * 80), tool("use_notes", "opens the notes"), tool("shell")
NOTES = [tool("notes_find", "finds a note"), tool("notes_show", "shows a note")]
BASE_TOOLS = [OSYR_T, STUB, OTHER]
STUBS = {"use_notes": "notes"}

check("first-stub", warmup.first_stub(BASE_TOOLS, STUBS) == 1 and warmup.first_stub([OSYR_T, OTHER], STUBS) is None)
pre = "<|im_start|>system\n# Tools\n\n<tools>" + "".join("\n" + json.dumps(t) for t in BASE_TOOLS) + "\n</tools>sys"
h = warmup.head_text(pre, BASE_TOOLS, STUBS)
check("head-before-stub", h is not None and pre.startswith(h) and h.endswith(json.dumps(OSYR_T))
      and "use_notes" not in h, h and h[-80:])
check("head-none-without-stub", warmup.head_text(pre, [OSYR_T, OTHER], STUBS) is None)
check("head-none-stub-first", warmup.head_text(pre, [STUB, OSYR_T], STUBS) is None)
check("head-none-name-twice", warmup.head_text(pre + '"name": "use_notes"', BASE_TOOLS, STUBS) is None)
short = [tool("osyr", "s"), STUB]
check("head-none-short", warmup.head_text("<tools>" + "".join("\n" + json.dumps(t) for t in short), short, STUBS)
      is None)
check("common-tokens", warmup.common_tokens([1, 2, 3, 9], [1, 2, 3, 4, 5]) == 3 and warmup.common_tokens([], [1]) == 0)


def body(tools, system="sys", first="hello", more=()):
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": first}] + list(more)
    return {"messages": msgs, "tools": tools}


SAVED_T = {"prefix": "P.bin", "head": "H.bin", "tools": BASE_TOOLS, "system": "sys", "head_tools": 1}
start = warmup.start_of
opened = [OSYR_T] + NOTES + [OTHER]
last = start(body(BASE_TOOLS, more=[{"role": "assistant", "content": "hi"}]))
check("same-start-nothing", warmup.changed(last, start(body(BASE_TOOLS, more=[{"role": "user", "content": "x"}])))
      is None and warmup.restore_choice(last, start(body(BASE_TOOLS)), SAVED_T) is None)
check("app-opened-head", warmup.changed(last, start(body(opened))) == "tools"
      and warmup.restore_choice(last, start(body(opened)), SAVED_T) == "H.bin")
check("first-changed-prefix", warmup.changed(last, start(body(BASE_TOOLS, first="other"))) == "first"
      and warmup.restore_choice(last, start(body(BASE_TOOLS, first="other")), SAVED_T) == "P.bin")
check("system-end-changed-checkpoint", warmup.restore_choice(last, start(body(BASE_TOOLS, system="sys2")), SAVED_T)
      is None)  # (llama-server's own checkpoint, its last batch before the end, comes before a change this late)
longsys = "S" * 5000
last_long = start(body(BASE_TOOLS, system=longsys))
check("system-early-changed-head",
      warmup.restore_choice(last_long, start(body(BASE_TOOLS, system="T" + longsys[1:])), SAVED_T) == "H.bin")
check("system-end-changed-late-head", warmup.restore_choice(
    last, start(body(BASE_TOOLS, system="sys2")), dict(SAVED_T, requests=warmup.CHECKPOINTS)) == "H.bin")
check("head-changed-none", warmup.restore_choice(last, start(body([tool("osyr", "new")] + BASE_TOOLS[1:])), SAVED_T)
      is None)
check("app-closed-again-prefix",
      warmup.restore_choice(start(body(opened)), start(body(BASE_TOOLS)), SAVED_T) == "P.bin")
check("no-saved-none", warmup.restore_choice(last, start(body(opened)), {}) is None
      and warmup.restore_choice(last, start(body(opened)), dict(SAVED_T, head=None)) is None)
check("prefix-gone-head-still", warmup.restore_choice(last, start(body(opened)), dict(SAVED_T, prefix=None)) == "H.bin")
check("first-after-warm-not-compared", warmup.changed(
    {"tools": start(body(BASE_TOOLS))["tools"], "system": "sys", "first": None}, start(body(BASE_TOOLS))) is None)
check("nothing-sent-yet", warmup.restore_choice(None, start(body(BASE_TOOLS)), SAVED_T) == "P.bin")
check("start-of-no-tools", start({"messages": [{"role": "user", "content": "q"}]})["tools"] == "[]")


def head_flow():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Llama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    old = chat.BASE, chat.tools_now, chat.system_prompt, chat.AGENT.apps.stubs
    chat.BASE = f"http://127.0.0.1:{server.server_address[1]}"
    chat.tools_now, chat.system_prompt, chat.AGENT.apps.stubs = (lambda: BASE_TOOLS), (lambda: "sys"), STUBS

    def fresh(**kw):
        Llama.with_tools, Llama.refuse_save, Llama.joins, Llama.drop_save = True, False, False, ()
        for k, v in kw.items():
            setattr(Llama, k, v)
        Llama.posts[:], Llama.prompts[:], Llama.restored[:] = [], [], []

    def prefix_tokens():
        pr = Llama.tokens("<|im_start|>system\n# Tools\n\n<tools>" + "".join("\n" + json.dumps(t) for t in BASE_TOOLS)
                          + "\n</tools>\n\nsys<|im_end|>\n")
        return pr
    try:
        # nothing saved yet: the head is read and saved, then the rest of the prefix from it
        Llama.saved, Llama.slot = {}, []
        fresh()
        got = chat.warm_prefix(limit=None)
        saves = [p for p in Llama.posts if p.startswith("/slots/0?action=save")]
        # (since v0.73.0 both stages are read as the prefix's own tokens, in pieces: here one piece each)
        check("head-read-then-prefix", got.get("outcome") == "saved" and got.get("head_tokens", 0) >= 64
              and len(Llama.prompts) == 2 and all(isinstance(x, list) for x in Llama.prompts)
              and len(Llama.prompts[0]) == got["head_tokens"] and Llama.prompts[1] == prefix_tokens()
              and len(saves) == 2 and len(Llama.saved) == 2,
              (got, Llama.posts, Llama.prompts[:1]))
        check("head-saved-before-rest", [p for p in Llama.posts if p == "/completion" or p.startswith("/slots/0?action=save")]
              == ["/completion", "/slots/0?action=save", "/completion", "/slots/0?action=save"], Llama.posts)
        check("head-saved-name", chat.SAVED.get("head") in Llama.saved and chat.SAVED.get("prefix") in Llama.saved
              and chat.SAVED["head"].startswith(f"head-u{me}-") and mu.slot_file_ok(chat.SAVED["head"], me)
              and chat.SAVED["prefix"].startswith(f"prefix-u{me}-"), chat.SAVED)
        check("head-is-prefix-start", Llama.saved[chat.SAVED["prefix"]][:len(Llama.saved[chat.SAVED["head"]])]
              == Llama.saved[chat.SAVED["head"]] and Llama.slot == prefix_tokens())
        Llama.restored[:] = []  # (the read-ahead's own tries, before anything was saved)
        check("last-start-after-warm", chat.LAST_START.get("first") is None and chat.LAST_START.get("system") == "sys")
        # the first request, nothing opened: llama-server's own cache, no restore
        r = chat.before_local_request(body(BASE_TOOLS))
        check("first-request-no-restore", r is None and Llama.restored == [], (r, Llama.restored))
        chat.before_local_request(body(BASE_TOOLS, more=[{"role": "assistant", "content": "a"},
                                                         {"role": "user", "content": "b"}]))
        check("next-turn-no-restore", Llama.restored == [], Llama.restored)
        # an application opens: the head is restored before the request
        r = chat.before_local_request(body(opened))
        check("opened-restores-head", r and r.get("state") == "head" and r.get("ok")
              and Llama.restored == [chat.SAVED["head"]] and Llama.slot == Llama.saved[chat.SAVED["head"]],
              (r, Llama.restored))
        # older turns dropped with the application closed again: the whole prefix
        r = chat.before_local_request(body(BASE_TOOLS, first="later"))
        check("trim-restores-prefix", r and r.get("state") == "prefix" and Llama.restored[-1] == chat.SAVED["prefix"],
              (r, Llama.restored))
        # a transient error (the guard's 503, a server that is busy): the state is not forgotten
        busy = Llama.do_POST

        def unavailable(self):
            if self.path.startswith("/slots/0?action=restore"):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                return self.j(503, {"error": "busy"})
            return busy(self)
        Llama.do_POST = unavailable
        try:
            r = chat.before_local_request(body(opened, first="later"))
        finally:
            Llama.do_POST = busy
        check("transient-error-kept", r and r.get("ok") is False and r.get("error") == "HTTP 503"
              and chat.SAVED.get("head") and chat.SAVED.get("prefix"), (r, chat.SAVED))
        # a file that is gone (400 from llama-server): forgotten, not asked for again
        head = chat.SAVED["head"]
        kept = Llama.saved.pop(head)
        r = chat.before_local_request(body(BASE_TOOLS, first="again"))   # (back to the prefix)
        r = chat.before_local_request(body(opened, first="again"))
        check("head-gone-forgotten", r and r.get("ok") is False and r.get("error") == "HTTP 400"
              and chat.SAVED.get("head") is None and chat.SAVED.get("prefix"), (r, chat.SAVED))
        n = len(Llama.restored)
        r = chat.before_local_request(body(BASE_TOOLS[:1] + NOTES, first="again"))
        check("head-gone-not-tried", len(Llama.restored) == n and r and r.get("state") is None, (r, Llama.restored))

        # A new chat after an image update: the prefix is there, its head is not (only the newest file is carried):
        # the head is read and saved, then the prefix restored again, and the slot ends holding the prefix
        fresh()
        got = chat.warm_prefix(limit=None)
        # (the head's file was forgotten above when llama-server said 400: it is not asked for again, only made)
        check("restored-head-missing-made", got.get("outcome") == "restored" and got.get("head_restore") == "not saved"
              and Llama.restored == [chat.SAVED.get("prefix"), chat.SAVED.get("prefix")]
              and head in Llama.saved and chat.SAVED.get("head") == head and chat.SAVED.get("prefix")
              and Llama.slot == prefix_tokens() and chat.LAST_START.get("system") == "sys", (got, chat.SAVED))
        # both there: two restores, nothing read
        fresh()
        got = chat.warm_prefix(limit=None)
        check("restored-both", got.get("outcome") == "restored" and Llama.prompts == []
              and Llama.restored == [head, chat.SAVED["prefix"]] and Llama.slot == prefix_tokens(), (got, Llama.restored))
        # the head there, the prefix not: the head restored again after the failed restore emptied the slot, then the
        # rest read from it
        pname = chat.SAVED["prefix"]
        Llama.saved.pop(pname)
        fresh()
        got = chat.warm_prefix(limit=None)
        check("head-there-prefix-read", got.get("outcome") == "saved" and Llama.restored == [head, pname, head]
              and len(Llama.prompts) == 1 and pname in Llama.saved and Llama.slot == prefix_tokens(),
              (got, Llama.restored, len(Llama.prompts)))
        # a fallback (read False) with nothing saved: nothing known, and the slot not said to hold the prefix
        Llama.saved = {}
        fresh()
        got = chat.warm_prefix(limit=None, read=False)
        check("fallback-nothing-known", got.get("outcome") == "skipped" and chat.SAVED == {} and not chat.LAST_START
              and Llama.slot == [], (got, chat.SAVED, chat.LAST_START))
        # the head's text alone ends in another token than inside the prefix: what is read is the prefix's own start
        Llama.saved = {}
        fresh(joins=True)
        got = chat.warm_prefix(limit=None)
        full = prefix_tokens()
        check("head-token-boundary", got.get("outcome") == "saved" and isinstance(Llama.prompts[0], list)
              and Llama.prompts[0] == full[:len(Llama.prompts[0])] and len(Llama.prompts[0]) >= 64
              and Llama.saved[chat.SAVED["head"]] == full[:len(Llama.prompts[0])], (got, Llama.prompts[:1]))
        # the head's save breaks the connection (not an HTTP error): the prefix is still read and saved
        Llama.saved = {}
        fresh(drop_save=(head,))
        got = chat.warm_prefix(limit=None)
        check("head-save-broken-prefix-read", got.get("outcome") == "saved" and got.get("head_save")
              and chat.SAVED.get("head") is None and chat.SAVED.get("prefix") in Llama.saved
              and Llama.slot == prefix_tokens(), (got, chat.SAVED))
        # a computer with more than one person: the saves are refused, nothing is restored later, but the slot holds
        # the prefix (read for this session)
        Llama.saved = {}
        fresh(refuse_save=True)
        got = chat.warm_prefix(limit=None)
        Llama.restored[:] = []
        check("two-people-no-saved", got.get("outcome") == "read" and got.get("head_save") == "HTTP 403"
              and chat.SAVED == {} and chat.LAST_START.get("system") == "sys"
              and chat.before_local_request(body(opened)) is not None and Llama.restored == [],
              (got, chat.SAVED, Llama.restored))
    finally:
        Llama.with_tools = Llama.refuse_save = Llama.joins = False
        Llama.drop_save = ()
        chat.BASE, chat.tools_now, chat.system_prompt, chat.AGENT.apps.stubs = old
        server.shutdown()
        server.server_close()


head_flow()


# --- The reading speed of the replies (22 Dec 2026, the i5-1035G1 laptop: planned from 27.8 tokens/s measured once on
# the cool machine, read at 8.5-18.8 in its replies) ----------------------------------------------------------------

def speed_from_replies():
    setup = {"gpu": "off", "threads": "auto", "threads_batch": "auto", "cap": ""}
    battery = dict(setup, threads="2")
    now = 1_800_000_000
    model = "Qwen3.5-4B-Q4_K_M.gguf"
    rec_path = warmup.read_state("ai-read-speed.json")
    with contextlib.suppress(FileNotFoundError):
        os.remove(rec_path)
    rr = lambda m, n, tps, st=setup, when=now, resumed=None: warmup.record_read(m, n, tps, st, when, resumed)  # noqa
    check("reads-short-not-kept", not rr(model, 120, 30) and warmup.read_record() is None)
    check("reads-after-resume-not-kept", not rr(model, 900, 4, resumed=60) and warmup.read_record() is None
          and rr(model, 900, 14, resumed=7200))
    os.remove(rec_path)
    for i, tps in enumerate((18.8, 8.5)):
        rr(model, 600 + i, tps, when=now - 100 + i)
    check("replies-need-three", warmup.replies_speed(warmup.read_record(), model, setup, now) is None)
    for i, tps in enumerate((15, 15, 14, 16, 12, 17, 15.5)):
        rr(model, 600 + i, tps, when=now - 90 + i)
    rec = warmup.read_record()
    reads = rec["setups"][json.dumps(setup, sort_keys=True)]
    check("reads-last-kept", len(reads) == warmup.READ_SAMPLES and reads[-1][2] == 15.5, rec)
    # the low quartile of the last eight: 8.5 12 14 15 15 15.5 16 17 -> 12
    check("replies-low-quartile", warmup.replies_speed(rec, model, setup, now) == 12.0,
          warmup.replies_speed(rec, model, setup, now))
    measured = {"read_tps": 27.8, "write_tps": 5.1, "model": "Qwen3.5-4B-Q4_K_M", "when": now - 86400, "setup": setup,
                "after_resume_s": None}
    check("usable-slower-replies", warmup.usable_speed(measured, model, setup, now, rec) == (12.0, "replies"))
    check("usable-slower-measured", warmup.usable_speed(dict(measured, read_tps=9), model, setup, now, rec) == (9, "measured"))
    check("usable-replies-without-measure", warmup.usable_speed(None, model, setup, now, rec) == (12.0, "replies"))
    check("usable-no-replies-as-before", warmup.usable_speed(measured, model, setup, now) == (27.8, "measured"))
    check("replies-other-setup-ignored", warmup.replies_speed(rec, model, dict(setup, cap="2"), now) is None
          and warmup.replies_speed(rec, "other.gguf", setup, now) is None)
    check("replies-old-ignored", warmup.replies_speed(rec, model, setup, now + (warmup.SPEED_DAYS + 1) * 86400) is None)
    # on battery (another setup) the reads are kept apart: back on mains, the mains' reads are still there
    for tps in (6, 6.5, 7):
        rr(model, 700, tps, st=battery)
    rec = warmup.read_record()
    check("setups-kept-apart", warmup.replies_speed(rec, model, battery, now) == 6.0
          and warmup.replies_speed(rec, model, setup, now) == 12.0, rec)
    rr("other.gguf", 900, 40)
    check("reads-new-model-starts-again", list(warmup.read_record()["setups"].values()) == [[[now, 900, 40.0]]])
    os.remove(rec_path)
    # a reply of the local model goes to the record; a remote one's does not
    old = chat.LOCAL_MODEL[0]
    chat.LOCAL_MODEL[0] = model
    try:
        sess = type("S", (), {})()
        sess.provider, sess.last = {"name": "local", "local": True}, {"read": 812, "cached": 20, "prompt_tps": 9.9}
        chat.note_read_speed(sess)
        sess.provider = {"name": "vps", "local": False}
        sess.last = {"read": 900, "prompt_tps": 50.0}
        chat.note_read_speed(sess)
        got = warmup.read_record()
        check("reply-read-recorded", got and [r[1:] for v in got["setups"].values() for r in v] == [[812, 9.9]], got)
    finally:
        chat.LOCAL_MODEL[0] = old
        with contextlib.suppress(FileNotFoundError):
            os.remove(rec_path)
    # the question's system message counts for the whole prefix (its end holds the memory notes)
    check("request-needs-system", warmup.request_needs("prefix", BASE_TOOLS, BASE_TOOLS, 1, "sys", "sys")
          and not warmup.request_needs("prefix", BASE_TOOLS, BASE_TOOLS, 1, "sys + a new note", "sys")
          and not warmup.request_needs("prefix", BASE_TOOLS, BASE_TOOLS, 1, None, "sys")
          and warmup.request_needs("head", BASE_TOOLS, BASE_TOOLS, 1, "other", "sys"))


speed_from_replies()


# --- The read in stages on a slow computer: the head saved first, the rest read on from it; pieces; the limit; a
# piece given up; what is asked to be restored; a question that arrives meanwhile -------------------------------------

def staged_flow():
    from osyr import advise
    server = ThreadingHTTPServer(("127.0.0.1", 0), Llama)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    old = chat.BASE, chat.tools_now, chat.system_prompt, chat.AGENT.apps.stubs
    real_time, chat.time = chat.time, Clock()
    Llama.clock = chat.time
    knobs = {k: getattr(warmup, k) for k in ("CHUNK", "FIRST_CHUNK", "READ_MIN", "CHUNK_MIN_S", "CHUNK_SLACK")}
    chat.BASE = f"http://127.0.0.1:{server.server_address[1]}"
    chat.tools_now, chat.system_prompt, chat.AGENT.apps.stubs = (lambda: BASE_TOOLS), (lambda: "sys"), STUBS
    warmup.CHUNK, warmup.FIRST_CHUNK, warmup.READ_MIN = 64, 32, 50
    setup = warmup.llama_setup()

    def fresh(tps, measured=None, keep=False, **kw):
        Llama.with_tools, Llama.refuse_save, Llama.joins, Llama.drop_save = True, False, False, ()
        Llama.tps, Llama.stall, Llama.recurrent, Llama.on_read = tps, {}, False, None
        for k, v in kw.items():
            setattr(Llama, k, v)
        Llama.posts[:], Llama.prompts[:], Llama.restored[:], Llama.reads[:] = [], [], [], []
        chat.WARM_WAIT["event"].clear()
        chat.WARM_WAIT.update(tools=None, system=None)
        if not keep:
            Llama.saved, Llama.slot = {}, []
            for f in ("warm-saved.json", "ai-read-speed.json", "warm-notes.json"):
                with contextlib.suppress(FileNotFoundError):
                    os.remove(warmup.read_state(f))
        advise.save_speed({"read_tps": measured or tps, "write_tps": 1, "model": "q", "when": int(time.time()),
                           "setup": setup, "after_resume_s": None})

    def ops():
        return [p.split("?action=")[-1] if "?action=" in p else p for p in Llama.posts
                if p == "/completion" or "?action=" in p]
    try:
        # A slow computer (100 tokens/s here; the head is 314 tokens, the whole prefix 453): the limit fits the head
        # (3.1 s, 3.9 with the margin) but not the rest after it: the head is saved, the rest is not begun, and no
        # request is sent after the head's save
        fresh(100)
        got = chat.warm_prefix(limit=4.5)
        k = got.get("head_tokens")
        st = got.get("stages") or [{}, {}]
        check("slow-head-saved-first", got.get("outcome") == "head" and len(Llama.saved) == 1
              and chat.SAVED.get("head") in Llama.saved and chat.SAVED.get("prefix") is None
              and st[0].get("outcome") == "saved" and st[1].get("outcome") == "not begun"
              and ops()[-1] == "save" and sum(Llama.reads) == k, (got, ops()))
        check("slow-head-in-pieces", [len(p) for p in Llama.prompts] == warmup.chunk_ends(0, k, 100)
              and len(Llama.prompts) > 3, [len(p) for p in Llama.prompts])
        check("slow-head-traced", "the rest" not in got.get("why", "") and "over the" in got.get("why", "")
              and got.get("read_tps") == 100 and got.get("speed") == "measured" and got.get("read_tokens") == k
              and got.get("read_tps_real") == 100, got)   # (the Clock: exactly the stand-in's speed)
        check("slow-head-slot-known", chat.LAST_START.get("system") == "sys" and chat.LAST_START.get("first") is None)
        # The next start reads on from the head: the head restored (the whole prefix never saved: not asked for),
        # only the rest read, then saved
        fresh(100, keep=True)
        got = chat.warm_prefix(limit=4.5)
        check("resume-from-head", got.get("outcome") == "saved" and got.get("from_tokens") == k
              and got.get("restore") == "not saved" and Llama.restored == [chat.SAVED.get("head")]
              and sum(Llama.reads) == got.get("tokens") - k and chat.SAVED.get("prefix") in Llama.saved
              and Llama.slot == Llama.saved[chat.SAVED["prefix"]], (got, Llama.restored, Llama.reads))
        # and the one after restores both, reads nothing
        fresh(100, keep=True)
        got = chat.warm_prefix(limit=4.5)
        check("then-restored", got.get("outcome") == "restored" and Llama.reads == [], got)

        # A speed that says even the head cannot finish: nothing is read at all
        fresh(100, measured=40)
        got = chat.warm_prefix(limit=4.5)
        check("too-slow-nothing-read", got.get("outcome") == "skipped" and Llama.reads == []
              and got.get("stages", [{}])[0].get("outcome") == "not begun", got)
        # The replies read slower than the measurement: the plan takes theirs
        fresh(100, measured=300)
        for _ in range(3):
            warmup.record_read("q.gguf", 800, 40, setup, after_resume_s=None)
        got = chat.warm_prefix(limit=4.5)
        check("replies-speed-planned", got.get("read_tps") == 40 and got.get("speed") == "replies"
              and got.get("outcome") == "skipped" and Llama.reads == [], got)
        # The i5 laptop's case, at this scale: measured 2.78 times faster than it reads (27.8 against ~10 there).
        # Planned from the measurement alone, the whole prefix "fits" 2.5 s and the read begins; its pieces show the
        # real speed and the read stops before the limit, nothing past it. With the replies' speed recorded, the plan
        # knows from the start: the head alone fits a 4.5 s limit and is saved
        fresh(100, measured=278)
        got = chat.warm_prefix(limit=2.5)
        check("i5-measured-only-corrected", got.get("read_tps") == 278 and got.get("speed") == "measured"
              and got.get("outcome") in ("stopped", "skipped") and got.get("seconds", 9) <= 2.5
              and got.get("stopped", "").startswith("the rest of the head"), got)
        fresh(100, measured=278)
        for _ in range(3):
            warmup.record_read("q.gguf", 800, 100, setup, after_resume_s=None)
        got = chat.warm_prefix(limit=4.5)
        check("i5-replies-plan-head", got.get("read_tps") == 100 and got.get("speed") == "replies"
              and got.get("outcome") == "head" and len(Llama.saved) == 1, got)

        # A piece that takes far longer than the speed says is given up (the server stops between batches); the head
        # saved before it stays, and the next start reads on from it
        # (the piece's limit is a real socket timeout: 5 s, so that only the piece held back passes it)
        warmup.CHUNK_MIN_S, warmup.CHUNK_SLACK = 5, 2
        fresh(1000)
        held = threading.Event()
        Llama.stall = {k + 64: held}
        got = chat.warm_prefix(limit=None)
        held.set()
        st = got.get("stages") or [{}, {}]
        check("piece-timeout-head-kept", got.get("outcome") == "head" and "a piece took over" in got.get("stopped", "")
              and st[0].get("outcome") == "saved" and st[1].get("outcome") == f"stopped at {k}"
              and chat.SAVED.get("head") in Llama.saved and chat.SAVED.get("prefix") is None, got)
        fresh(1000, keep=True)
        got = chat.warm_prefix(limit=None)
        check("after-timeout-resumes", got.get("outcome") == "saved" and got.get("from_tokens") == k
              and Llama.restored[0] == chat.SAVED.get("head") and sum(Llama.reads) == got.get("tokens") - k, got)
        warmup.CHUNK_MIN_S, warmup.CHUNK_SLACK = knobs["CHUNK_MIN_S"], knobs["CHUNK_SLACK"]

        # restore=HTTP 400 at every start (v0.71.0): a state never saved was asked for. With no record yet (the first
        # start of this version) each is tried once; the 400 is remembered and never asked again
        fresh(None)
        got = chat.warm_prefix(limit=None, read=False)
        check("no-record-tried-once", got.get("restore") == "HTTP 400" and got.get("head_restore") == "HTTP 400"
              and len(Llama.restored) == 2 and warmup.load_saved() == {}, (got, Llama.restored))
        fresh(None, keep=True)
        got = chat.warm_prefix(limit=None, read=False)
        check("400-not-asked-again", Llama.restored == [] and got.get("restore") == "not saved"
              and got.get("head_restore") == "not saved", (got, Llama.restored))
        # a state saved before this version (a record does not exist yet) is restored and then recorded
        fresh(None)
        chat.warm_prefix(limit=None)
        names = dict(warmup.load_saved())
        os.remove(warmup.read_state("warm-saved.json"))
        fresh(None, keep=True)
        got = chat.warm_prefix(limit=None)
        check("older-state-restored-recorded", got.get("outcome") == "restored" and warmup.load_saved() == names,
              (got, warmup.load_saved()))
        # a restore that brings back another token count than its stage's is not trusted: forgotten, read again
        pname = chat.SAVED["prefix"]
        Llama.saved[pname] = Llama.saved[pname][:100]
        fresh(None, keep=True)
        got = chat.warm_prefix(limit=None)
        check("restore-count-verified", got.get("restore") == f"100 tokens, not {got.get('tokens')}"
              and got.get("outcome") == "saved" and got.get("from_tokens") == k
              and len(Llama.saved[pname]) == got.get("tokens"), got)
        # ...and before a request too
        Llama.saved[chat.SAVED["head"]] = Llama.saved[chat.SAVED["head"]][:50]
        chat.LAST_START.clear()
        chat.LAST_START.update(warmup.start_of(body(BASE_TOOLS)))
        r = chat.before_local_request(body([OSYR_T] + NOTES + [OTHER]))
        check("request-restore-count-verified", r and r.get("ok") is False and r.get("tokens") == 50
              and chat.SAVED.get("head") is None and r.get("state") == "head", (r, chat.SAVED))

        # A question that arrives while the read-ahead runs, with the same tools: what it needs is read and saved
        # whatever the limit (it would read the same tokens itself), and nothing else waits
        fresh(300)
        chat.AGENT.warm_waiting(None, BASE_TOOLS, "sys")
        got = chat.warm_prefix(limit=0.3)
        check("waiting-same-tools-saved", got.get("outcome") == "saved" and len(Llama.saved) == 2, got)
        # with an application opened by its words: the head is shared and finished, the rest is not begun
        fresh(300)
        opened_t = [OSYR_T] + NOTES + [OTHER]
        chat.AGENT.warm_waiting(None, opened_t)
        got = chat.warm_prefix(limit=None)
        check("waiting-other-tools-head-only", got.get("outcome") == "head"
              and (got.get("stages") or [{}, {}])[1].get("outcome", "").startswith("not begun: a question")
              and sum(Llama.reads) == k, got)
        # the question arrives in the middle of the rest: the read stops at the end of the piece it is reading
        fresh(100)
        Llama.on_read = lambda toks: len(toks) > k and chat.AGENT.warm_waiting(None, opened_t)
        got = chat.warm_prefix(limit=None)
        stop = (got.get("stages") or [{}, {}])[1].get("outcome", "")
        at = int(stop.rsplit(" ", 1)[-1]) if stop.startswith("stopped at") else -1
        check("waiting-mid-rest-stops", got.get("outcome") == "head" and k < at < got.get("tokens", 0)
              and sum(Llama.reads) == at and "does not need" in got.get("stopped", ""), got)
        # a request whose tools are not known (choose): nothing more is begun
        fresh(300)
        chat.AGENT.warm_waiting(None, None)
        got = chat.warm_prefix(limit=None)
        check("waiting-unknown-nothing", got.get("outcome") == "skipped" and Llama.reads == [], got)
        # a new read-ahead forgets the question of the last one (cleared before its thread starts)
        chat.AGENT.warm_waiting(None, BASE_TOOLS)
        chat.AGENT.warmer({"name": "local", "local": True}, True)
        check("warmer-clears-waiting", not chat.WARM_WAIT["event"].is_set() and chat.WARM_WAIT["tools"] is None)
        check("request-needs", warmup.request_needs("head", opened_t, BASE_TOOLS, 1)
              and not warmup.request_needs("prefix", opened_t, BASE_TOOLS, 1, "sys", "sys")
              and warmup.request_needs("prefix", BASE_TOOLS, BASE_TOOLS, 1, "sys", "sys")
              and not warmup.request_needs("head", None, BASE_TOOLS, 1)
              and not warmup.request_needs("head", [tool("osyr", "new")] + BASE_TOOLS[1:], BASE_TOOLS, 1))
        new_cases(fresh, k, opened_t)
        check("chunk-ends", warmup.chunk_ends(0, 100, None) == [32, 96, 100] and warmup.chunk_ends(10, 10, 5) == []
              and warmup.chunk_ends(0, 130, 9) == [64, 128, 130])
        check("chunk-timeout", warmup.chunk_timeout(64, None, None) == 3600 and warmup.chunk_timeout(64, None, 50) == 50
              and warmup.chunk_timeout(1024, 10, None) == 1024 / 10 * knobs["CHUNK_SLACK"]
              and warmup.chunk_timeout(1024, 10, 100) == 100)
    finally:
        for k_, v in knobs.items():
            setattr(warmup, k_, v)
        Llama.with_tools = Llama.refuse_save = Llama.joins = False
        Llama.drop_save, Llama.tps, Llama.stall, Llama.recurrent = (), None, {}, False
        chat.WARM_WAIT["event"].clear()
        chat.BASE, chat.tools_now, chat.system_prompt, chat.AGENT.apps.stubs = old
        chat.time, Llama.clock, Llama.on_read = real_time, None, None
        server.shutdown()
        server.server_close()


def new_cases(fresh, k, opened_t):
    """The review of 22 Dec 2026 (branch warm-fix): cancel, the head read again under a restored prefix, saving
    refused, two chats on one slot."""
    from osyr.agent import core
    # 1. a read-ahead not wanted any more (the person chose another provider) stops before its next piece; a new
    # session start cancels the old one and no request waits for it
    fresh(100)
    box = []
    chat.AGENT.warmer({"name": "local", "local": True}, True)   # (a fresh cancel Event, as a session start makes)
    t = threading.Thread(target=lambda: box.append(chat.warm_prefix(limit=None, cancel=chat.WARM_CANCEL[0])))
    sess = types.SimpleNamespace(agent=chat.AGENT, provider={"name": "vps", "local": False}, tools=False,
                                 warm=t)
    # (the person chooses another provider while the second piece is read)
    Llama.on_read = lambda toks: len(Llama.prompts) == 2 and core.Session.start_warm(sess)
    t.start()
    t.join(60)
    got = box[0] if box else {}
    check("cancel-stops-read", got.get("stopped", "").startswith("not wanted") and sum(Llama.reads) < k
          and sess.warm is None and chat.WARM_CANCEL[0].is_set(), (got, sess.warm))
    src = open(os.path.join(LIB, "osyr", "agent", "core.py")).read()
    check("warm-waiting-only-local", src.count('if (getattr(sess, "provider", None) or {}).get("local"):\n') >= 2
          and "self.warm_waiting(sess, tools, first.get(\"content\"))" in src)

    # 2. updated from v0.72.0: the prefix carried, not its head. The head is read again only while nobody waits; a
    # question stops it at once and the prefix is restored; a head whose save fails is not read again this boot
    def prefix_only():
        fresh(300)
        chat.warm_prefix(limit=None)
        head = chat.SAVED["head"]
        Llama.saved.pop(head)
        os.remove(warmup.read_state("warm-saved.json"))   # (a v0.72.0 system: no record)
        fresh(300, keep=True)
        return head
    head = prefix_only()
    chat.AGENT.warm_waiting(None, BASE_TOOLS, "sys")
    got = chat.warm_prefix(limit=None)
    check("head-again-not-while-waiting", got.get("outcome") == "restored" and Llama.reads == []
          and "head_again" not in got, got)
    head = prefix_only()
    Llama.tps = 100
    Llama.on_read = lambda toks: chat.AGENT.warm_waiting(None, BASE_TOOLS, "sys")   # (asked while the head is read)
    got = chat.warm_prefix(limit=None)
    check("head-again-yields", got.get("outcome") == "restored" and "question" in got.get("head_again", "")
          and sum(Llama.reads) < k and Llama.slot == Llama.saved[chat.SAVED["prefix"]] and head not in Llama.saved,
          got)
    head = prefix_only()
    Llama.drop_save = (head,)
    got = chat.warm_prefix(limit=None)
    n = len(Llama.reads)
    fresh(300, keep=True)
    again = chat.warm_prefix(limit=None)
    check("head-again-failed-once", got.get("head_again") == "not saved" and n >= 1 and again.get("outcome") == "restored"
          and Llama.reads == [] and warmup.load_notes().get("head_failed") == head, (got, again))

    # 3. saving refused (the guard's 403 with more than one person; a full disk): noted, and the next start reads
    # with the short limit only; once a save works again the note goes
    fresh(300, refuse_save=True)
    got = chat.warm_prefix()
    again = chat.warm_prefix()
    check("refused-short-limit", got.get("limit") == warmup.WARM_LIMIT and got.get("save") == "HTTP 403"
          and again.get("limit") == warmup.SHORT_LIMIT and "refused" in again.get("short", "")
          and warmup.load_notes().get("save_refused") == "HTTP 403", (got, again))
    Llama.refuse_save = False
    chat.warm_prefix()
    check("refused-note-cleared", not warmup.load_notes().get("save_refused"), warmup.load_notes())
    fresh(300)
    one = chat.multiuser.one_person
    chat.multiuser.one_person = lambda *a: False
    try:
        got = chat.warm_prefix()
    finally:
        chat.multiuser.one_person = one
    check("two-people-short-limit", got.get("limit") == warmup.SHORT_LIMIT
          and got.get("short") == "more than one person on this computer", got)
    check("notes-per-boot", warmup.load_notes(boot="another-boot") == {})

    # 4. two chats of one account: the second does not read ahead (the lock); a piece that llama-server read from
    # its start again ends the read at once
    fresh(300)
    held = chat.warm_lock()
    try:
        got = chat.warm_prefix(limit=None)
    finally:
        held.close()
    check("lock-second-chat-skips", held and got.get("outcome") == "skipped" and "another chat" in got.get("why", "")
          and Llama.posts == [], got)
    # a cancelled read-ahead of this process still holds the lock until its piece ends: the new one waits for it
    # (bounded) instead of being skipped
    fresh(300)
    prev = threading.Event()
    chat.WARM_DONE[0] = prev
    held = chat.warm_lock()
    target = chat.AGENT.warmer({"name": "local", "local": True}, True)
    box = []
    th = threading.Thread(target=lambda: box.append(target()))
    th.start()
    time.sleep(0.6)
    waiting = th.is_alive() and not box and Llama.posts == []
    held.close()    # (the old one's piece ended: lock released, then its Event)
    prev.set()
    th.join(30)
    check("new-warm-waits-for-the-cancelled-one", waiting and box and box[0].get("outcome") != "skipped", (waiting, box))
    check("new-warm-sets-done", chat.WARM_DONE[0].is_set())
    # ...and gives up waiting when it is cancelled itself
    fresh(300)
    chat.WARM_DONE[0] = threading.Event()
    target = chat.AGENT.warmer({"name": "local", "local": True}, True)
    box = []
    th = threading.Thread(target=lambda: box.append(target()))
    th.start()
    time.sleep(0.4)
    chat.AGENT.cancel_warm()
    th.join(10)
    check("new-warm-cancelled-while-waiting", not th.is_alive() and box and box[0].get("outcome") in ("stopped", "skipped"), box)
    chat.WARM_DONE[0].set()
    fresh(300, recurrent=True)
    got = chat.warm_prefix(limit=None)
    check("reread-stops", got.get("reread") and "again from its start" in got.get("stopped", "")
          and len(Llama.prompts) == 2 and got.get("outcome") in ("stopped", "head"), (got, len(Llama.prompts)))


staged_flow()


# --- osyr-llama keeps the 3 newest of each kind and account apart; the llama.cpp patch that drops a slot's
# checkpoints with its prompt is applied by external.mk and applies to the package's source ---------------------------

def prune():
    src = open(os.path.join(OVERLAY, "bin", "osyr-llama")).read()
    line = next(x for x in src.splitlines() if "awk -F/" in x)
    prog = re.search(r"awk -F/ '([^']*)'", line).group(1)
    names = [f"/s/prefix-u1000-{i:016x}.bin" for i in range(4)] + [f"/s/head-u1000-{i:016x}.bin" for i in range(2)]
    # (newest first, as ls -t gives them)
    out = subprocess.run(["awk", "-F/", prog], input="\n".join(names) + "\n", capture_output=True, text=True).stdout
    check("prune-kinds-apart", out.split() == [names[3]], out)


def llama_patch():
    mk = open(os.path.join(ROOT, "external.mk")).read()
    pdir = os.path.join(ROOT, "board", "osyr", "patches", "llama-cpp")
    patches = sorted(os.listdir(pdir))
    check("llama-patch-hooked", "LLAMA_CPP_POST_PATCH_HOOKS += LLAMA_CPP_OSYR_CHECKPOINTS" in mk
          and "board/osyr/patches/llama-cpp \\*.patch" in mk and patches, patches)
    text = open(os.path.join(pdir, patches[0])).read()
    check("llama-patch-clears", text.count("+        prompt.checkpoints.clear();") == 1
          and text.count("+                    slot->prompt.checkpoints.clear();") == 1
          and text.count("+                        slot->prompt.checkpoints.clear();") == 1, text[-600:])
    # applies to llama.cpp's source as built, when a build tree is there (a copy: the tree is never written)
    built = os.path.join(os.path.dirname(ROOT), "osyr", "build", "output", "build", "llama-cpp-b8117", "tools",
                         "server", "server-context.cpp")
    if os.path.exists(built):
        tmp = tempfile.mkdtemp(prefix="osyr-llama-patch-")
        os.makedirs(os.path.join(tmp, "tools", "server"))
        with open(built) as f, open(os.path.join(tmp, "tools", "server", "server-context.cpp"), "w") as g:
            g.write(f.read())
        run = lambda *extra: subprocess.run(["patch", "-p1", "--dry-run", "--batch", *extra, "-d", tmp, "-i",  # noqa
                                              os.path.join(pdir, patches[0])], capture_output=True, text=True)
        p = run()
        stamp = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(built))), ".stamp_patched")
        if os.path.exists(stamp) or "Reversed (or previously applied)" in p.stdout:
            # (the build tree is already patched: the patch must come off it cleanly instead)
            p = run("-R")
        check("llama-patch-applies", p.returncode == 0 and "FAILED" not in p.stdout and "fuzz" not in p.stdout,
              p.stdout + p.stderr)


prune()
llama_patch()
print(f"{len(names) - len(bad)}/{len(names)} cases pass")
sys.exit(1 if bad else 0)
