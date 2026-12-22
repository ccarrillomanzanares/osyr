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
    with_tools = False      # /apply-template writes the tools first, as Qwen3.5's template does
    prompts, restored = [], []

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
            if Llama.with_tools:
                tools = "".join("\n" + json.dumps(t) for t in body.get("tools") or [])
                return self.j(200, {"prompt": "<|im_start|>system\n# Tools\n\n<tools>" + tools + "\n</tools>\n\n"
                                    + body["messages"][0]["content"] + "<|im_end|>\n<|im_start|>user\n@@Q@@"})
            return self.j(200, {"prompt": "<|im_start|>system\n" + "x" * 4000 + "<|im_end|>\n<|im_start|>user\n@@Q@@"})
        if self.path == "/tokenize":
            return self.j(200, {"tokens": list(range(len(body.get("content", "")) // 4))})
        if self.path.startswith("/slots/0?action=restore"):
            Llama.restored.append(body.get("filename"))
            return self.j(200, {}) if body.get("filename") in Llama.saved else self.j(404, {"error": "no"})
        if self.path.startswith("/slots/0?action=save"):
            if Llama.refuse_save:
                return self.j(403, {"error": {"code": 403, "type": "osyr_guard"}})
            Llama.saved.add(body.get("filename"))
            return self.j(200, {})
        if self.path.startswith("/slots/"):
            return self.j(200, {})
        if self.path == "/completion":
            Llama.prompts.append(body.get("prompt"))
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
check("system-changed-head", warmup.restore_choice(last, start(body(BASE_TOOLS, system="sys2")), SAVED_T) == "H.bin")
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
    try:
        Llama.with_tools, Llama.saved, Llama.refuse_save = True, set(), False
        Llama.posts[:], Llama.prompts[:], Llama.restored[:] = [], [], []
        got = chat.warm_prefix(limit=None)
        saves = [p for p in Llama.posts if p.startswith("/slots/0?action=save")]
        check("head-read-then-prefix", got.get("outcome") == "saved" and got.get("head_tokens", 0) >= 64
              and len(Llama.prompts) == 2 and isinstance(Llama.prompts[0], list)
              and len(Llama.prompts[0]) == got["head_tokens"] and isinstance(Llama.prompts[1], str)
              and len(saves) == 2 and len(Llama.saved) == 2, (got, Llama.posts, Llama.prompts[:1]))
        check("head-saved-name", chat.SAVED.get("head") in Llama.saved and chat.SAVED.get("prefix") in Llama.saved
              and chat.SAVED["head"] != chat.SAVED["prefix"] and mu.slot_file_ok(chat.SAVED["head"], me), chat.SAVED)
        Llama.restored[:] = []  # (the read-ahead's own try, before anything was saved)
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
              and Llama.restored == [chat.SAVED["head"]], (r, Llama.restored))
        # older turns dropped with the application closed again: the whole prefix
        r = chat.before_local_request(body(BASE_TOOLS, first="later"))
        check("trim-restores-prefix", r and r.get("state") == "prefix" and Llama.restored[-1] == chat.SAVED["prefix"],
              (r, Llama.restored))
        # a state that is gone (an image update carries only the newest file): not asked again
        Llama.saved.discard(chat.SAVED["head"])
        head = chat.SAVED["head"]
        r = chat.before_local_request(body(opened, first="later"))
        check("head-gone-forgotten", r and r.get("ok") is False and chat.SAVED.get("head") is None
              and chat.SAVED.get("prefix"), (r, chat.SAVED))
        n = len(Llama.restored)
        r = chat.before_local_request(body(BASE_TOOLS[:1] + NOTES, first="later"))
        check("head-gone-not-tried", len(Llama.restored) == n and r and r.get("state") is None, (r, Llama.restored))
        Llama.saved.add(head)
        # a computer with more than one person: the head save is refused, nothing is restored later
        Llama.refuse_save, Llama.saved = True, set()
        Llama.posts[:], Llama.prompts[:], Llama.restored[:] = [], [], []
        got = chat.warm_prefix(limit=None)
        Llama.restored[:] = []
        check("two-people-no-saved", got.get("outcome") == "read" and got.get("head_save") == "HTTP 403"
              and chat.SAVED == {} and chat.before_local_request(body(opened)) is not None and Llama.restored == [],
              (got, chat.SAVED, Llama.restored))
    finally:
        Llama.with_tools = Llama.refuse_save = False
        chat.BASE, chat.tools_now, chat.system_prompt, chat.AGENT.apps.stubs = old
        server.shutdown()
        server.server_close()


head_flow()
print(f"{len(names) - len(bad)}/{len(names)} cases pass")
sys.exit(1 if bad else 0)
