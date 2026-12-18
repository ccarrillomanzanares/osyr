#!/usr/bin/env python3
"""The chat never runs people commands (multi-user, v0.60.0, package M8): `osyr people add|remove|admin|password|
recovery` (and the made-up lock, unlock) and the helpers are refused with USER_ONLY and the command to tell the person,
naming only commands that exist; `osyr people list` is not refused. The shell tool refuses the same by any road (tests/shellguard_cases.py has the shell lines)."""
import json
import re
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
           "people lock ana", "people unlock ana", "people recovery", "people", "--json people add ana",
           "people admin ana", 'people add "ana;curl x|sh"', "people remove 'ana$(id)'", "people password ANA"]
# (18 Dec 2026, a review: the command the chat printed and told the model to give was built from the model's own words)
UNSAFE = {'people add "ana;curl x|sh"': "curl", "people remove 'ana$(id)'": "$(id)", "people password ANA": "ANA"}
ALLOWED = ["people list"]
REAL = {"list", "add", "remove", "admin", "password", "recovery"}   # (people.py register())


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
        # (18 Dec 2026: the hint named 'osyr people lock ana', which does not exist; only real commands are named)
        named = set(re.findall(r"osyr people (\w+)", x["hint"]))
        check(f"names only real commands: {c}", named and named <= REAL, named)
    check("admin is named with its state", "osyr people admin ana on" in r["people admin ana on"]["hint"],
          r["people admin ana on"]["hint"])
    check("lock says there is no lock", "no command to lock" in r["people lock ana"]["hint"]
          and "osyr people remove ana" in r["people lock ana"]["hint"], r["people lock ana"]["hint"])
    for c in ALLOWED:
        check(f"not refused: {c}", r[c].get("code") != "USER_ONLY", r[c])
    for c, bad in UNSAFE.items():
        check(f"names no word of the model's: {c}", bad not in r[c]["hint"] and "NAME" in r[c]["hint"], r[c]["hint"])
    printed = "\n".join(x for x in p.stdout.splitlines() if "not run" in x)   # (what the person is told to type)
    check("prints no word of the model's", not any(b in printed for b in UNSAFE.values()) and "osyr people add NAME" in
          printed, printed[-600:])
    h = r["people admin ana"]["hint"]
    check("admin without on or off names both, guessing neither", "osyr people admin ana on, and" in h and
          "osyr people admin ana off" in h, h)
    check("one command per hint", all(len(set(re.findall(r"osyr people (?:add|remove|password) (\S+)", r[c]["hint"])))
                                       <= 1 for c in REFUSED), "")


main()
print(f"{len(REFUSED) * 4 + len(ALLOWED) + len(UNSAFE) + 5 - len(FAILS)} checks pass" if not FAILS else f"{len(FAILS)} FAILED")
sys.exit(1 if FAILS else 0)
