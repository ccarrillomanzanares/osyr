#!/usr/bin/env python3
"""OSYR — the local model is never loaded by a listing, a status or the diagnostic when an outside provider is chosen
(22 Dec 2026: `osyr ai list` woke the 5 GB model on a computer using a remote provider).

Usage: tests/localwake_cases.py     prints the cases that fail; exit code 1 if any.
The guard is a function: every request that would reach the local model is recorded; a request that loads it is one
that is not a poll of /health (llamaclient.urlopen(..., poll=True)). No server, no root.
"""
import io
import json
import os
import sys
import tempfile
import urllib.error
import tmpclean  # noqa: E402,F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="osyr-localwake-")
from osyr import ai, llamaclient, sys as osyr_sys  # noqa: E402

bad = []
TOTAL = 0
asked = []


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


class Resp(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


up = {"on": False}


def fake_urlopen(req, data=None, timeout=60, kind=None, poll=False):
    url = req if isinstance(req, str) else req.full_url
    asked.append((url, bool(poll)))
    if poll:
        if not up["on"]:
            raise urllib.error.HTTPError(url, 502, "Bad Gateway", {}, io.BytesIO(b""))
        return Resp(b"{}")
    return Resp(json.dumps({"data": [{"id": "Qwen3.5-4B-Q4_K_M.gguf"}]}).encode())


llamaclient.urlopen = fake_urlopen
ai.llamaclient.urlopen = fake_urlopen


def fake_get_json(url, p, timeout=10):
    asked.append((url, False))      # (what asks the model something: it loads it)
    return {"data": [{"id": "Qwen3.5-4B-Q4_K_M.gguf"}]}


ai.get_json = fake_get_json


def loads():
    """Requests that would have loaded the model: not a poll."""
    return [u for u, poll in asked if not poll]


# a remote provider chosen
ai.save({"active": "vps", "providers": {"vps": {"url": "https://example.invalid/v1", "model": "big", "api_key": "k"}}})
asked.clear()
r = ai.list_providers(None)
check("ai list, remote chosen, model not loaded: the model is not asked", r.ok and not loads(), asked)
local = next(i for i in r.data["providers"] if i["name"] == "local")
check("ai list: the local row still shows a model name (the configured one)", bool(local.get("model")), local)
up["on"] = True
asked.clear()
r = ai.list_providers(None)
local = next(i for i in r.data["providers"] if i["name"] == "local")
check("ai list, remote chosen, model loaded already: its name is read", local["model"] == "Qwen3.5-4B-Q4_K_M", local)
up["on"] = False
asked.clear()
ai.public(ai.provider("local"))
check("public(local) never loads it for a remote choice", not loads(), asked)

# local chosen: the name is asked, as before (the person uses it)
ai.save({"active": "local", "providers": {}})
asked.clear()
local = ai.public(ai.provider("local"))
check("local chosen: its name is asked", local["model"] == "Qwen3.5-4B-Q4_K_M" and loads(), (local, asked))

# the diagnostic's selftest
ai.save({"active": "vps", "providers": {"vps": {"url": "https://example.invalid/v1", "model": "big", "api_key": "k"}}})
asked.clear()
res = osyr_sys.t_model()
check("selftest model, remote chosen: only looks, never loads", res[0] == "warn" and "not checked" in res[1] and not loads(), (res, asked))
ai.save({"active": "local", "providers": {}})
asked.clear()
real_sh = osyr_sys.sh
osyr_sys.sh = lambda argv, **k: (0, "active", "")
res = osyr_sys.t_model()
osyr_sys.sh = real_sh
check("selftest model, local chosen: loads it as before", res[0] == "ok" and loads(), (res, asked))

print(f"{TOTAL - len(bad)}/{TOTAL} localwake cases pass")
sys.exit(1 if bad else 0)
