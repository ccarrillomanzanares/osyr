#!/usr/bin/env python3
"""OSYR — cases for 'osyr ai temperature' (v0.59.0): how varied the chat's answers are, saved for the person.

Usage: tests/aitemp_cases.py     prints the cases that fail; exit code 1 if any. No model, no root.
The command runs through the real command line (a child process with its own XDG_CONFIG_HOME). The chat is the
real osyr-chat, loaded again for each case so that it reads the saved value as it does when it starts; its request
goes to a stand-in OpenAI-compatible server (and to the Anthropic stand-in, which must see no temperature).
"""
import contextlib
import http.server
import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import shutil
import subprocess
import sys
import tempfile
import threading
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
TMP = tempfile.mkdtemp(prefix="osyr-aitemp-")
HOME = os.path.join(TMP, "home")
CONF = os.path.join(HOME, ".config")
AIJSON = os.path.join(CONF, "osyr", "ai.json")
os.makedirs(CONF)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=CONF, XDG_STATE_HOME=os.path.join(HOME, ".local", "state"),
                  XDG_RUNTIME_DIR=HOME)
os.environ.pop("OSYR_TEMPERATURE", None)
sys.path.insert(0, LIB)
sys.path.insert(0, HERE)

bad = []
names = []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def osyr(*args, env=None):
    """(exit code, parsed JSON, stderr) of `osyr ai temperature ...` through the real command line."""
    e = dict(os.environ)
    e.pop("OSYR_TEMPERATURE", None)
    e.update(env or {})
    code = "import sys; sys.path.insert(0, %r); from osyr.cli import main; sys.exit(main())" % LIB
    p = subprocess.run([sys.executable, "-B", "-c", code, "ai", "temperature", *args, "--json"],
                       capture_output=True, text=True, env=e, timeout=60, cwd=TMP)
    try:
        out = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        out = {"unreadable": p.stdout[-300:]}
    return p.returncode, out, p.stderr


def reset():
    shutil.rmtree(os.path.join(CONF, "osyr"), ignore_errors=True)


# --- The command ----------------------------------------------------------------------------------------------
reset()
rc, r, _ = osyr()
check("show-default", rc == 0 and r["ok"] and r["data"] == {"temperature": 0.0, "source": "default"}, r)
check("show-does-not-write", not os.path.exists(AIJSON))

rc, r, _ = osyr("0.3")
check("set", rc == 0 and r["ok"] and r["data"]["temperature"] == 0.3 and r["data"]["source"] == "saved", r)
rc, r, _ = osyr()
check("show-saved", r["data"] == {"temperature": 0.3, "source": "saved"}, r)
st = os.stat(AIJSON)
check("file-0600", stat.S_IMODE(st.st_mode) == 0o600, oct(st.st_mode))

rc, r, _ = osyr("0,7")
check("comma-form", r["ok"] and r["data"]["temperature"] == 0.7, r)
rc, r, _ = osyr("2")
check("limit-2-accepted", r["ok"] and r["data"]["temperature"] == 2.0, r)
rc, r, _ = osyr("0")
check("zero-accepted-and-saved", r["ok"] and r["data"] == {"temperature": 0.0, "source": "saved", "saved": 0.0}, r)

for bad_value in ("2.1", "-0.1", "abc", "nan", "inf", "1e999", "0.5.5"):
    rc, r, _ = osyr("--", bad_value) if bad_value.startswith("-") else osyr(bad_value)
    check(f"refused-{bad_value}", rc != 0 and not r["ok"] and r["code"] == "AI_TEMPERATURE_RANGE"
          and "0 to 2" in (r.get("hint") or ""), (rc, r))
rc, r, _ = osyr()
check("refused-keeps-the-old-value", r["data"] == {"temperature": 0.0, "source": "saved"}, r)

rc, r, _ = osyr("default")
check("default-removes", r["ok"] and r["data"]["temperature"] == 0.0 and r["data"]["source"] == "default"
      and "temperature" not in json.load(open(AIJSON)), r)

# The rest of ai.json (the providers and their keys) stays as it was
json.dump({"active": "local", "providers": {"x": {"url": "http://h/v1", "api_key": "k"}}, "second": "x"},
          open(AIJSON, "w"))
osyr("0.4")
cfg = json.load(open(AIJSON))
check("keeps-providers", cfg["providers"] == {"x": {"url": "http://h/v1", "api_key": "k"}} and cfg["second"] == "x"
      and cfg["temperature"] == 0.4, cfg)

# The environment variable wins, and the answer says so
rc, r, _ = osyr(env={"OSYR_TEMPERATURE": "0.9"})
check("environment-wins", r["data"] == {"temperature": 0.9, "source": "environment"}, r)
rc, r, _ = osyr("1", env={"OSYR_TEMPERATURE": "0.9"})
check("set-under-environment-says-so", r["ok"] and r["data"]["source"] == "environment"
      and r["data"]["temperature"] == 0.9 and r["data"]["saved"] == 1.0, r)
osyr("default")

# A saved value that cannot be used is ignored, and the show says so
for junk in ("hot", 7, -1, True, None, [0.5]):
    reset()
    os.makedirs(os.path.dirname(AIJSON))
    json.dump({"active": "local", "providers": {}, "temperature": junk}, open(AIJSON, "w"))
    rc, r, _ = osyr()
    check(f"corrupt-ignored-{junk!r}", r["ok"] and r["data"]["temperature"] == 0.0 and r["data"]["source"] == "default"
          and "warning" in r["data"], r)

# An ai.json that is not JSON at all is never written over: the providers' keys are in it
reset()
os.makedirs(os.path.dirname(AIJSON))
open(AIJSON, "w").write("{not json")
rc, r, _ = osyr("0.5")
check("unreadable-config-refused", rc != 0 and r["code"] == "AI_CONFIG_UNREADABLE" and open(AIJSON).read() == "{not json", r)

# A link in the file's place (or in its temporary's) is not followed
reset()
os.makedirs(os.path.dirname(AIJSON))
victim = os.path.join(TMP, "victim")
open(victim, "w").write('{"providers": {}}')
os.symlink(victim, AIJSON)
rc, r, _ = osyr("0.6")
check("link-not-followed", r["ok"] and open(victim).read() == '{"providers": {}}' and not os.path.islink(AIJSON)
      and json.load(open(AIJSON))["temperature"] == 0.6, (r, open(victim).read()))
reset()
os.makedirs(os.path.dirname(AIJSON))
# (the temporary is named with the process id: a link planted under the old fixed name does nothing either)
os.symlink(victim, AIJSON + ".tmp")
rc, r, _ = osyr("0.6")
check("old-tmp-link-not-followed", r["ok"] and open(victim).read() == '{"providers": {}}', (r, open(victim).read()))

# The text for people says when it takes effect, and that Anthropic gets none
reset()
p = subprocess.run([sys.executable, "-B", "-c",
                    "import sys; sys.path.insert(0, %r); from osyr.cli import main; sys.exit(main())" % LIB,
                    "ai", "temperature", "0.5"], capture_output=True, text=True, timeout=60, cwd=TMP)
check("set-text-says-when", "next time the chat is opened" in p.stdout and "/new does not re-read" in p.stdout, p.stdout)
p = subprocess.run([sys.executable, "-B", "-c",
                    "import sys; sys.path.insert(0, %r); from osyr.cli import main; sys.exit(main())" % LIB,
                    "ai", "temperature"], capture_output=True, text=True, timeout=60, cwd=TMP)
check("show-text-says-anthropic", "Anthropic" in p.stdout, p.stdout)
reset()

# --- The chat --------------------------------------------------------------------------------------------------


def load_chat():
    """osyr-chat as it starts now: it reads the temperature once, at the start. (bin, stderr text)"""
    loader = importlib.machinery.SourceFileLoader("osyr_chat_t", os.path.join(OVERLAY, "bin", "osyr-chat"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_t", loader))
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        loader.exec_module(mod)
    return mod, err.getvalue()


from osyr import ai as aiconf  # noqa: E402

aiconf.CONFIG = AIJSON   # (the module is shared: the chat reads the same file)


def save_json(obj):
    os.makedirs(os.path.dirname(AIJSON), exist_ok=True)
    with open(AIJSON, "w") as f:
        json.dump(obj, f)


reset()
c, err = load_chat()
check("chat-default-0", c.TEMPERATURE == 0.0 and c.TEMPERATURE_SOURCE == "default" and err == "", (c.TEMPERATURE, err))
save_json({"temperature": 0.35})
c, err = load_chat()
check("chat-reads-saved", c.TEMPERATURE == 0.35 and c.TEMPERATURE_SOURCE == "saved" and c.AGENT.temperature == 0.35
      and err == "", (c.TEMPERATURE, err))
os.environ["OSYR_TEMPERATURE"] = "0.9"
c, err = load_chat()
check("chat-environment-wins", c.TEMPERATURE == 0.9 and c.TEMPERATURE_SOURCE == "environment", c.TEMPERATURE)
os.environ["OSYR_TEMPERATURE"] = ""
c, err = load_chat()
check("chat-empty-environment-is-unset", c.TEMPERATURE == 0.35, c.TEMPERATURE)
os.environ.pop("OSYR_TEMPERATURE")

save_json({"temperature": "hot"})
c, err = load_chat()
log = open(c.LOG).read() if os.path.exists(c.LOG) else ""
check("chat-corrupt-says-once-and-traces", c.TEMPERATURE == 0.0 and err.count("not a number from 0 to 2") == 1
      and "temperature_ignored" in log, (err, log[-300:]))
save_json({"temperature": 5})
c, err = load_chat()
check("chat-out-of-range-ignored", c.TEMPERATURE == 0.0 and "not a number from 0 to 2" in err, (c.TEMPERATURE, err))


class Stand(http.server.BaseHTTPRequestHandler):
    """An OpenAI-compatible server that keeps what it is sent and answers 'ok'."""
    bodies = []

    def do_GET(self):
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        Stand.bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for ev in ({"choices": [{"index": 0, "delta": {"role": "assistant", "content": "ok"}, "finish_reason": None}]},
                   {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                   {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 1}}):
            self.wfile.write(b"data: " + json.dumps(ev).encode() + b"\n\n")
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stand)
threading.Thread(target=srv.serve_forever, daemon=True).start()


def ask(chat_mod, provider, stand_bodies):
    """One question through the chat's real turn; the request bodies the stand saw."""
    n0 = len(stand_bodies)
    sess = chat_mod.Session(dict(provider))
    sess.ctx.reply_tokens = lambda: 64
    messages = [{"role": "system", "content": "test"}]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        chat_mod.turn(messages, sess, "hello")
    return stand_bodies[n0:]


openai = {"name": "srv", "url": f"http://127.0.0.1:{srv.server_port}/v1", "model": "m", "context": 100000,
          "local": False, "api_key": "k"}
save_json({"temperature": 0.35})
c, _ = load_chat()
sent = ask(c, openai, Stand.bodies)
check("chat-sends-saved-temperature-to-openai-compatible", sent and sent[0].get("temperature") == 0.35,
      sent[:1] and {k: v for k, v in sent[0].items() if k != "messages"})
reset()
c, _ = load_chat()
sent = ask(c, openai, Stand.bodies)
check("chat-sends-0-by-default", sent and sent[0].get("temperature") == 0.0, sent[:1])

import mock_anthropic  # noqa: E402

stand = mock_anthropic.Stand()
save_json({"temperature": 0.35})
c, _ = load_chat()
prov = {"name": "claude", "url": stand.url, "api": "anthropic", "api_key": mock_anthropic.KEY,
        "model": "claude-sonnet-5-5", "context": 1000000, "local": False}
n0 = len(stand.requests)
sess = c.Session(dict(prov))
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    c.turn([{"role": "system", "content": "test"}], sess, "hello")
bodies = [r["body"] for r in stand.requests[n0:]]
check("chat-sends-none-to-anthropic", bodies and all("temperature" not in b for b in bodies) and c.TEMPERATURE == 0.35,
      [sorted(b) for b in bodies])

# --- What the chat asks about --------------------------------------------------------------------------------------
c, _ = load_chat()
ro = c.is_read_only
check("chat-show-needs-no-question", ro(["ai", "temperature"]) and ro(["ai", "temperature", "--json"]))
check("chat-set-asks", not ro(["ai", "temperature", "0.3"]) and not ro(["ai", "temperature", "0,3"])
      and not ro(["ai", "temperature", "0.3", "--json"]))
check("chat-default-asks", not ro(["ai", "temperature", "default"]))
check("chat-other-flag-asks", not ro(["ai", "temperature", "--x"]) and not ro(["ai", "temperature", "-0"]))
check("chat-neighbours-unchanged", ro(["ai", "status"]) and not ro(["ai", "use", "x"]) and not ro(["ai", "second", "x"]))

print(f"{len(names) - len(bad)}/{len(names)} cases pass")
sys.exit(1 if bad else 0)
