#!/usr/bin/env python3
"""The test runner's helpers (tests/run.py's http.server, mock_openai.py, diag-server.py) and its /tmp/osyr-vm-*
folder do not outlive it: not after SIGTERM, SIGINT or SIGHUP, and not after a normal end.
No QEMU: a small parent starts the helpers like vm() does and the case ends it.

Usage: tests/procguard_cases.py     prints the cases that fail; exit code 1 if any.
"""
import json
import os
import signal
import socket
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")

PARENT = r'''
import json, os, subprocess, sys, tempfile, time
sys.path.insert(0, sys.argv[1])
import procguard
procguard.install()
root, mode = sys.argv[2], sys.argv[3]
def port():
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p
tmp = tempfile.mkdtemp(prefix="osyr-vm-")
os.makedirs(tmp + "/www"); os.makedirs(tmp + "/diag")
open(tmp + "/diag.token", "w").write("t" * 20)
quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
ps = [subprocess.Popen(["python3", "-m", "http.server", str(port()), "--bind", "127.0.0.1", "--directory", tmp + "/www"], **quiet),
      subprocess.Popen(["python3", "-B", root + "/tests/mock_openai.py", str(port())], **quiet),
      subprocess.Popen(["python3", "-I", root + "/scripts/diag-server.py", "--port", str(port()), "--dir", tmp + "/diag",
                        "--token-file", tmp + "/diag.token", "--public-url", "http://10.0.2.2:1"], **quiet)]
print(json.dumps({"tmp": tmp, "pids": [p.pid for p in ps]}), flush=True)
if mode == "exit":
    sys.exit(0)
time.sleep(120)
'''


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def case(mode, sig):
    p = subprocess.Popen([sys.executable, "-c", PARENT, TESTS, ROOT, mode], stdout=subprocess.PIPE, text=True)
    info = json.loads(p.stdout.readline())
    time.sleep(0.5)
    if sig:
        check(f"{mode}: helpers are up", all(alive(x) for x in info["pids"]) and os.path.isdir(info["tmp"]), info)
    if sig:
        p.send_signal(sig)
    try:
        p.wait(timeout=15)
    except subprocess.TimeoutExpired:
        p.kill()
        check(f"{mode}: the parent ends", False)
    end = time.time() + 5
    while time.time() < end and any(alive(x) for x in info["pids"]):
        time.sleep(0.1)
    left = [x for x in info["pids"] if alive(x)]
    for x in left:
        os.kill(x, signal.SIGKILL)
    check(f"{mode}: no helper is left", not left, left)
    check(f"{mode}: the /tmp folder is gone", not os.path.exists(info["tmp"]), info["tmp"])
    shutil.rmtree(info["tmp"], ignore_errors=True)   # when the check failed: not left in /tmp for every run


for mode, sig in (("exit", None), ("SIGTERM", signal.SIGTERM), ("SIGINT", signal.SIGINT), ("SIGHUP", signal.SIGHUP)):
    case(mode, sig)
print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
sys.exit(1 if FAILED else 0)
