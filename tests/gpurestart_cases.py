#!/usr/bin/env python3
"""Cases for a restart of the local model (22 Dec 2026: /gpu ended EXIT_1 and the next two replies were empty):
- models.measure_when_ready: a 502/503 or refused connection after a restart waits for /health and asks again;
- models.gpu off: waits for a model that was running, never loads one that was stopped;
- agent/core.py wait_restart + local_back: an empty reply or 502/503 from the LOCAL model waits once a turn, never
  for a remote provider or after a tool step; the chat waits for the model after /gpu on|off.

Usage: tests/gpurestart_cases.py     prints the cases that fail; exit code 1 if any. No model, no root.
"""
import os
import sys
import types
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
from osyr import advise, models  # noqa: E402
from osyr.agent import core  # noqa: E402

bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(f"{name}: {detail}")


# --- measure_when_ready
answers = [(None, "HTTP 503"), (None, "[Errno 111] Connection refused"), ({"read_tps": 1.0, "write_tps": 2.0}, None)]
waited = []
advise.measure = lambda *a, **k: answers.pop(0)
models.wait_ready = lambda timeout=900: waited.append(timeout) or True
sp, err = models.measure_when_ready()
check("503 then refused then answer: waits twice and gets the speed", sp and err is None and len(waited) == 2, (sp, err, waited))
answers[:] = [(None, "HTTP 400")]
waited.clear()
sp, err = models.measure_when_ready()
check("another error: no waiting", sp is None and err == "HTTP 400" and not waited, (err, waited))
answers[:] = [(None, "HTTP 503")] * 3
waited.clear()
sp, err = models.measure_when_ready()
check("never ready: gives up after 3 looks", sp is None and err == "HTTP 503" and len(waited) == 2, (err, waited))

# --- gpu off waits only for a loaded model
calls = []
models.need_root = lambda action: None
models.gpu_on = lambda: True
models.write_conf = lambda **kw: calls.append(("conf", kw))
models.restart = lambda: calls.append("restart") or (True, "")
models.wait_ready = lambda timeout=900: calls.append("wait") or True
for loaded in (True, False):
    calls.clear()
    models.is_loaded = lambda v=loaded: v
    r = models.gpu_set(types.SimpleNamespace(state="off", keep=False))
    check(f"gpu off, loaded={loaded}", r.ok and ("wait" in calls) == loaded, calls)

# --- wait_restart
class Fake:
    ui = types.SimpleNamespace(DIM="", RESET="", say=lambda t: said.append(t))
    trace = lambda self, *a, **k: traces.append((a, k))
    turn_language = lambda self, sess: "en"


said, traces = [], []
core.local_back = lambda p, limit=0, sleep=None: True
f = Fake()
local = types.SimpleNamespace(provider={"local": True, "url": "http://x/v1"})
check("local, empty reply, no step: waits and asks again", core.Agent.wait_restart(f, local, "empty", False) is True
      and "restarting" in said[-1], said)
check("once a turn", core.Agent.wait_restart(f, local, "empty", False) is False)
local.restart_waited = False
check("not after a tool step", core.Agent.wait_restart(f, local, "empty", True) is False)
remote = types.SimpleNamespace(provider={"local": False, "url": "https://x/v1"})
check("never for a remote provider", core.Agent.wait_restart(f, remote, "http", False) is False)
core.local_back = lambda p, limit=0, sleep=None: False
local.restart_waited = False
check("model never back: no new request", core.Agent.wait_restart(f, local, "http", False) is False)

# --- local_back polls /health
seen = []


class Resp:
    status = 200
    def __enter__(self): return self
    def __exit__(self, *a): return False


def fake_open(url, timeout=0):
    seen.append(url)
    if len(seen) < 3:
        raise urllib.error.URLError("refused")
    return Resp()


real_open = core.urllib.request.urlopen
core.urllib.request.urlopen = fake_open
import importlib  # noqa: E402
importlib.reload(core)
core.urllib.request.urlopen = fake_open
ok = core.local_back({"url": "http://llama.osyr-guard/v1"}, limit=30, sleep=lambda s: None)
core.urllib.request.urlopen = real_open
check("local_back polls /health until 200", ok and seen == ["http://llama.osyr-guard/health"] * 3, seen)

chat = open(os.path.join(OVERLAY, "usr", "bin", "osyr-chat")).read()
i = chat.index('slash("/gpu", [security.SUDO')
check("chat waits for the model after /gpu", "wait_for_server()" in chat[i:i + 600])

print("\n".join(bad) if bad else "gpurestart cases: all passed")
sys.exit(1 if bad else 0)
