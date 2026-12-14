#!/usr/bin/env python3
"""The chat never runs people commands (multi-user, v0.60.0, package M8): `osyr people add|remove|admin|password|lock|
unlock|recovery` and the helpers are refused with USER_ONLY and the command to tell the person; `osyr people list` is
not refused. The shell tool refuses the same by any road (tests/shellguard_cases.py has the shell lines)."""
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
CHAT = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "bin", "osyr-chat")
FAILS = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else "  " + str(detail)))
    if not ok:
        FAILS.append(name)


WORKER = r'''
import importlib.machinery as m, importlib.util as u, json, os, sys
sys.path.insert(0, os.environ["OSYR_LIB"])
l = m.SourceFileLoader("osyr_chat", sys.argv[1])
chat = u.module_from_spec(u.spec_from_loader("osyr_chat", l)); l.exec_module(chat)
chat.ask_yes = lambda q: False
out = {}
for c in json.loads(sys.argv[2]):
    out[c] = chat.run_osyr(c, None)
print(json.dumps(out))
'''

REFUSED = ["people add ana", "people add ana --admin", "people remove ana", "people admin ana on", "people password ana",
           "people lock ana", "people unlock ana", "people recovery", "people", "--json people add ana"]
ALLOWED = ["people list"]


def main():
    env = dict(os.environ, OSYR_LIB=LIB)
    p = subprocess.run([sys.executable, "-I", "-c", WORKER, CHAT, json.dumps(REFUSED + ALLOWED)], capture_output=True,
                       text=True, env=env, timeout=120, stdin=subprocess.DEVNULL)
    try:
        r = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        check("chat-runs", False, p.stderr[-600:])
        return
    for c in REFUSED:
        x = r[c]
        check(f"refused: {c}", x["code"] == "USER_ONLY" and not x["ok"] and "terminal" in x["hint"], x)
        check(f"refused names the command: {c}", "osyr people" in x["hint"] and "Super+Return" in x["hint"], x["hint"])
        check(f"never asks for the phrase: {c}", "never ask for a password or a recovery phrase" in x["hint"], x["hint"])
    for c in ALLOWED:
        check(f"not refused: {c}", r[c].get("code") != "USER_ONLY", r[c])


main()
print(f"{len(REFUSED) * 3 + len(ALLOWED) - len(FAILS)} checks pass" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
