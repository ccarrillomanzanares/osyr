#!/usr/bin/env python3
"""OSYR — how the chat runs an 'osyr' command that uses the box (run_osyr in osyr-chat).

Usage: tests/boxchat_cases.py     prints the cases that fail; exit code 1 if any.
'osyr' is a stand-in on the PATH that starts a helper of its own, as the real one starts the
container engine. Checks how long each kind of command may run and whether its progress is
shown (opening a program of a box that must be made again first takes minutes), and that a
command stopped at its limit, or with Ctrl+C, leaves nothing running behind the chat.
The limits are shortened to a second so that the cases do not wait for them.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
HOME = tempfile.mkdtemp(prefix="osyr-boxchat-")
BIN = os.path.join(HOME, "bin")
os.makedirs(BIN)
# The stand-in: writes down its own process and its helper's, then does what OSYR_STUB says.
#   ok      answers at once
#   hang    never answers; ends when asked to stop, and writes down that it was asked
#   deaf    never answers and does not listen to being asked
with open(os.path.join(BIN, "osyr"), "w") as f:
    f.write(f"""#!{sys.executable}
import json, os, signal, subprocess, sys, time
HOME, how = {HOME!r}, os.environ.get("OSYR_STUB", "ok")
if how == "ok":
    print(json.dumps({{"ok": True, "code": "OK", "data": {{"args": sys.argv[1:]}}}}))
    sys.exit(0)
def asked(*a):
    open(os.path.join(HOME, "asked-to-stop"), "w").close()
    time.sleep(0.3)   # (putting things back takes a moment)
    open(os.path.join(HOME, "put-back"), "w").close()
    sys.exit(1)
signal.signal(signal.SIGTERM, signal.SIG_IGN if how == "deaf" else asked)
helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
open(os.path.join(HOME, "pids"), "w").write(f"{{os.getpid()}} {{helper.pid}}")
time.sleep(60)
""")
os.chmod(os.path.join(BIN, "osyr"), 0o755)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, PATH=BIN + os.pathsep + os.environ["PATH"])
sys.path.insert(0, os.path.join(OVERLAY, "lib", "osyr"))
loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "bin", "osyr-chat"))
chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
loader.exec_module(chat)
from osyr import box  # noqa: E402  (the same module the chat asks whether a remake is due)

SEEN = []


class Quick(subprocess.Popen):
    """The real thing, with every wait cut to a second; what was asked for is written down."""
    def __init__(self, *args, **kwargs):
        SEEN.append({"stderr": kwargs.get("stderr"), "group": kwargs.get("start_new_session", False), "limits": []})
        super().__init__(*args, **kwargs)

    def communicate(self, input=None, timeout=None):
        SEEN[-1]["limits"].append(timeout)
        return super().communicate(input, None if timeout is None else min(timeout, 1))


def alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError:
        return False


def run(command, stub="ok", due=False, interrupt=False):
    """One command through run_osyr: (result, what the chat asked of the process, the stand-in's
    processes still alive two seconds later)."""
    for name in ("pids", "asked-to-stop", "put-back"):
        with contextlib.suppress(OSError):
            os.unlink(os.path.join(HOME, name))
    os.environ["OSYR_STUB"] = stub
    box.remake_due = lambda: due
    del SEEN[:]
    real, chat.subprocess.Popen = subprocess.Popen, Quick
    if interrupt:   # Ctrl+C at the chat, while it waits for the command
        first = Quick.communicate

        def communicate(self, input=None, timeout=None):
            if len(SEEN[-1]["limits"]) == 0:
                SEEN[-1]["limits"].append(timeout)
                time.sleep(0.5)
                raise KeyboardInterrupt
            return first(self, input, timeout)
        Quick.communicate = communicate
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                result = chat.run_osyr(command)
            except KeyboardInterrupt:
                result = "interrupted"
    finally:
        chat.subprocess.Popen = real
        if interrupt:
            Quick.communicate = first
    left = []
    try:
        pids = [int(x) for x in open(os.path.join(HOME, "pids")).read().split()]
    except OSError:
        pids = []
    end = time.monotonic() + 2
    while time.monotonic() < end and any(alive(p) for p in pids):
        time.sleep(0.05)
    left = [p for p in pids if alive(p)]
    for p in left:
        with contextlib.suppress(OSError):
            os.kill(p, 9)
    return result, (SEEN[-1] if SEEN else {}), (left if pids else None)


def main():
    failed, count = [], [0]

    def check(name, ok, detail=""):
        count[0] += 1
        if not ok:
            failed.append(name)
            print(f"FAIL {name}: {str(detail)[:400]}")

    chat.ask = lambda *a, **k: ("yes", None)   # the person says yes to every question
    pipe = subprocess.PIPE

    # How long, and whether the progress is shown (stderr left alone goes to the person's screen)
    r, seen, _ = run("app run vlc", due=True)
    check("app-run-remake-due-long-limit", isinstance(r, dict) and r.get("ok") and seen.get("limits") == [3600], (r, seen))
    check("app-run-remake-due-progress-shown", seen.get("stderr") is None and seen.get("group") is True, seen)
    r, seen, _ = run("app run vlc")
    check("app-run-usual-limit", isinstance(r, dict) and r.get("ok") and seen.get("limits") == [180]
          and seen.get("stderr") == pipe and seen.get("group") is True, (r, seen))
    r, seen, _ = run("app list", due=True)
    check("app-list-usual-limit", seen.get("limits") == [180] and seen.get("stderr") == pipe and seen.get("group") is True, seen)
    r, seen, _ = run("box status")
    check("box-command-long-limit", r.get("ok") and seen.get("limits") == [3600] and seen.get("stderr") is None
          and seen.get("group") is True, (r, seen))
    r, seen, _ = run("net status", due=True)
    check("other-command-as-before", r.get("ok") and seen.get("limits") == [180] and seen.get("stderr") == pipe
          and not seen.get("group") and r.get("data", {}).get("args") == ["net", "status", "--json"], (r, seen))

    # Stopped at the limit: asked first (the command puts back what it had half done), and
    # neither it nor what it started stays behind
    r, seen, left = run("app run vlc", stub="hang", due=True)
    check("limit-says-so", isinstance(r, dict) and r.get("code") == "TIMEOUT" and "3600" in r["data"]["error"], r)
    check("limit-asks-to-stop-first", os.path.exists(os.path.join(HOME, "put-back")), os.listdir(HOME))
    check("limit-leaves-nothing-running", left == [], left)
    r, seen, left = run("box install vlc", stub="hang")
    check("box-limit-leaves-nothing-running", r.get("code") == "TIMEOUT" and left == []
          and os.path.exists(os.path.join(HOME, "put-back")), (r, left))
    # One that does not listen is ended all the same
    r, seen, left = run("box install vlc", stub="deaf")
    check("deaf-command-ended", r.get("code") == "TIMEOUT" and left == [], (r, left))
    # Ctrl+C at the chat: the command no longer gets it from the keyboard by itself (it runs in
    # a group of its own), so the chat passes it on
    r, seen, left = run("box install vlc", stub="hang", interrupt=True)
    check("ctrl-c-stops-the-command", r == "interrupted" and left == []
          and os.path.exists(os.path.join(HOME, "put-back")), (r, left))

    print(f"{count[0] - len(failed)}/{count[0]} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
