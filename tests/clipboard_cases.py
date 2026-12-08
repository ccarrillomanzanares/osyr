#!/usr/bin/env python3
"""OSYR — the clipboard history (osyr/clipboard.py), with a fake wl-paste, wl-copy and swaymsg.

Usage: tests/clipboard_cases.py     prints the cases that fail; exit code 1 if any.
What is kept (order, 30 at most, no repeats), where and with which permissions, what is never kept (a password
manager's hint, a password's shape, a manager's window, an image, nothing), pause, clear, delete, paste, the
option that keeps it on disk, the service (wl-paste --watch) restarting, the traces (counts and actions, never a
text) and the chat's clipboard tool (numbers first, a text only on request, a remote provider asked).
"""
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import redirect_stderr, redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
CHAT = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "bin", "osyr-chat")
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-clip-"))
HOME, RUN, BIN = (os.path.join(TMP, d) for d in ("home", "run", "bin"))
for d in (HOME, RUN, BIN):
    os.makedirs(d)
os.chmod(RUN, 0o700)
FAKE = os.path.join(TMP, "fake")        # the fake clipboard: types, text, focused app
os.makedirs(FAKE)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=RUN, XDG_STATE_HOME=os.path.join(TMP, "state"),
                  XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  PATH=BIN + ":" + os.environ["PATH"], FAKE_CLIP=FAKE, WAYLAND_DISPLAY="wayland-test")
os.environ.pop("XDG_RUNTIME_DIR_UNUSED", None)
sys.path.insert(0, LIB)
from osyr import clipboard, cli  # noqa: E402

SECRET = "Private-Words-91c2"
bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def script(name, body):
    path = os.path.join(BIN, name)
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, 0o755)


script("wl-paste", """#!/usr/bin/env python3
import os, subprocess, sys
d = os.environ["FAKE_CLIP"]
rd = lambda n, default="": open(os.path.join(d, n)).read() if os.path.exists(os.path.join(d, n)) else default
a = sys.argv[1:]
if "--list-types" in a:
    sys.stdout.write(rd("types", "text/plain;charset=utf-8\\nUTF8_STRING\\n")); sys.exit(0)
if "--watch" in a:
    cmd = a[a.index("--watch") + 1:]
    open(os.path.join(d, "watch-runs"), "a").write("x")
    if os.path.exists(os.path.join(d, "watch-exit")):
        sys.exit(int(rd("watch-exit")))
    p = subprocess.run(cmd, input=rd("text").encode()); sys.exit(0 if len(sys.argv) else p.returncode)
if not os.path.exists(os.path.join(d, "text")):
    sys.stderr.write("Nothing is copied\\n"); sys.exit(1)
sys.stdout.write(rd("text"))
""")
script("wl-copy", """#!/usr/bin/env python3
import os, sys
d = os.environ["FAKE_CLIP"]
open(os.path.join(d, "text"), "w").write(sys.stdin.read())
open(os.path.join(d, "copied-by"), "w").write(" ".join(sys.argv[1:]))
""")
script("swaymsg", """#!/usr/bin/env python3
import json, os
app = open(os.path.join(os.environ["FAKE_CLIP"], "app")).read().strip() if os.path.exists(os.path.join(os.environ["FAKE_CLIP"], "app")) else "foot"
print(json.dumps({"type": "root", "nodes": [{"type": "con", "focused": True, "app_id": app, "nodes": []}]}))
""")
# the `osyr` the watcher starts: this tree's command line
script("osyr", f"""#!/bin/sh
exec python3 -I -c 'import sys; sys.path.insert(0, "{LIB}"); from osyr.cli import main; sys.exit(main())' "$@"
""")


def copy(text, types="text/plain;charset=utf-8\nUTF8_STRING\n", app="foot"):
    """What the watcher's record sees when something is copied."""
    for n, v in (("types", types), ("app", app)):
        with open(os.path.join(FAKE, n), "w") as f:
            f.write(v)
    r = subprocess.run(["osyr", "--json", "clipboard", "record"], input=text if isinstance(text, bytes) else text.encode(),
                       capture_output=True)
    try:
        return json.loads(r.stdout)["code"]
    except ValueError:
        return r.stderr.decode()[-200:]


def texts():
    return [e["text"] for e in clipboard.entries()]


def reset():
    shutil.rmtree(os.path.join(RUN, "osyr"), ignore_errors=True)
    shutil.rmtree(os.path.join(HOME, ".local"), ignore_errors=True)
    shutil.rmtree(os.path.join(HOME, ".config"), ignore_errors=True)
    shutil.rmtree(os.environ["XDG_STATE_HOME"], ignore_errors=True)


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["--json", *argv])
    try:
        return code, json.loads(out.getvalue() or err.getvalue() or "{}")
    except ValueError:
        return code, {}


def keeping_cases():
    reset()
    check("record-first", copy("one two") == "OK")
    copy("second copy")
    copy("one two")
    check("order-no-repeat", texts() == ["one two", "second copy"], texts())
    p = os.path.join(RUN, "osyr", "clipboard-history.json")
    check("in-runtime-dir", os.path.exists(p), os.listdir(RUN))
    check("file-0600", stat.S_IMODE(os.stat(p).st_mode) == 0o600, oct(os.stat(p).st_mode))
    check("dir-0700", stat.S_IMODE(os.stat(os.path.dirname(p)).st_mode) == 0o700, oct(os.stat(os.path.dirname(p)).st_mode))
    check("not-on-disk", not os.path.exists(os.path.join(HOME, ".local", "share", "osyr", "clipboard-history.json")))
    for i in range(40):
        copy(f"copy number {i}")
    t = texts()
    check("only-30", len(t) == 30 and t[0] == "copy number 39" and t[-1] == "copy number 10", (len(t), t[:2], t[-1:]))
    check("multi-line", copy("line one\nline two\n") == "OK" and texts()[0] == "line one\nline two\n")


def never_cases():
    reset()
    check("hint-type", copy("hunter2 is my word", "text/plain\nx-kde-passwordManagerHint\n") == "SKIPPED_SENSITIVE")
    check("sensitive-type", copy("text from a manager", "text/plain\nx-osyr-sensitive\n") == "SKIPPED_SENSITIVE")
    check("manager-window", copy("some copied words", app="org.keepassxc.KeePassXC") == "SKIPPED_SENSITIVE")
    check("bitwarden-window", copy("more words here", app="Bitwarden") == "SKIPPED_SENSITIVE")
    for i, pw in enumerate(["Tr0ub4dor&3x", "kP9$mQ2#vL7!", "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
                            "-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----"]):
        check(f"password-shape-{i}", copy(pw) == "SKIPPED_SENSITIVE", pw)
    check("ordinary-kept", copy("https://example.org/a/path?x=1") == "OK" and copy("hello") == "OK"
          and copy("dentist on Tuesday at 5") == "OK" and copy("/home/user/file.txt") == "OK")
    check("empty", copy("  \n") == "SKIPPED_EMPTY")
    check("image", copy(b"\x89PNG\r\n\x00\x01", "image/png\n") == "SKIPPED_NOT_TEXT")
    check("binary", copy(b"\xff\xfe\x00\x80") == "SKIPPED_NOT_TEXT")
    check("too-big", copy("x " * 60000) == "SKIPPED_TOO_BIG")
    check("only-the-ordinary", texts() == ["/home/user/file.txt", "dentist on Tuesday at 5", "hello",
                                           "https://example.org/a/path?x=1"], texts())
    check("none-of-the-secrets", not any("hunter2" in t or "Tr0ub4dor" in t or "ghp_" in t or "PRIVATE KEY" in t
                                         or "manager" in t for t in texts()), texts())


def command_cases():
    reset()
    for t in ("alpha", "beta", "gamma"):
        copy(t)
    code, r = run("clipboard", "history", "list")
    rows = r["data"]["entries"]
    check("list", code == 0 and [x["preview"] for x in rows] == ["gamma", "beta", "alpha"] and rows[0]["n"] == 1, r)
    code, r = run("clipboard", "history", "paste", "3")
    check("paste", code == 0 and open(os.path.join(FAKE, "text")).read() == "alpha", r)
    check("paste-not-on-command-line", open(os.path.join(FAKE, "copied-by")).read() == "")
    check("paste-bad-entry", run("clipboard", "history", "paste", "9")[1].get("code") == "CLIPBOARD_NO_ENTRY"
          and run("clipboard", "history", "paste", "x")[1].get("code") == "CLIPBOARD_NO_ENTRY")
    code, r = run("clipboard", "history", "delete", "2")
    check("delete", code == 0 and texts() == ["gamma", "alpha"], texts())
    check("delete-bad", run("clipboard", "history", "delete", "5")[0] == 1)
    code, r = run("clipboard", "history", "pause")
    check("pause", code == 0 and copy("while paused") == "SKIPPED_PAUSED" and "while paused" not in texts(), texts())
    check("status-paused", run("clipboard", "history", "status")[1]["data"]["paused"] is True)
    run("clipboard", "history", "resume")
    check("resume", copy("after pause") == "OK" and texts()[0] == "after pause", texts())
    run("clipboard", "history", "pause")
    run("clipboard", "history", "pause", "off")
    check("pause-off", copy("again") == "OK")
    code, r = run("clipboard", "history", "clear")
    check("clear", code == 0 and texts() == [], texts())
    check("empty-list", run("clipboard", "history", "list")[1]["data"]["entries"] == [])
    copy("one")
    menu = subprocess.run(["osyr", "clipboard", "history", "menu"], capture_output=True, text=True).stdout
    check("menu", menu == "1: one\n", menu)
    # a paste puts the entry first, as the next copy of the same text would
    copy("two")
    run("clipboard", "history", "paste", "2")
    copy(open(os.path.join(FAKE, "text")).read())
    check("pasted-goes-first", texts() == ["one", "two"], texts())


def disk_cases():
    reset()
    copy("kept in memory")
    code, r = run("clipboard", "history", "keep", "on")
    disk = os.path.join(HOME, ".local", "share", "osyr", "clipboard-history.json")
    check("keep-on", code == 0 and os.path.exists(disk) and stat.S_IMODE(os.stat(disk).st_mode) == 0o600
          and not os.path.exists(os.path.join(RUN, "osyr", "clipboard-history.json")), r)
    check("keep-dir-0700", stat.S_IMODE(os.stat(os.path.dirname(disk)).st_mode) == 0o700)
    copy("kept on disk")
    check("keep-on-reads", texts() == ["kept on disk", "kept in memory"], texts())
    run("clipboard", "history", "keep", "off")
    check("keep-off", not os.path.exists(disk) and texts() == ["kept on disk", "kept in memory"], texts())
    run("clipboard", "history", "keep", "on")
    run("clipboard", "history", "clear")
    check("clear-on-disk", texts() == [])
    run("clipboard", "history", "keep", "off")


def watch_cases():
    reset()
    with open(os.path.join(FAKE, "text"), "w") as f:
        f.write("from the watcher")
    for n in ("types", "app", "watch-exit", "watch-runs"):
        try:
            os.unlink(os.path.join(FAKE, n))
        except OSError:
            pass
    p = subprocess.Popen(["osyr", "clipboard", "watch"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t = time.time()
    while time.time() - t < 10 and "from the watcher" not in texts():
        time.sleep(0.2)
    check("watch-records", "from the watcher" in texts(), texts())
    second = subprocess.run(["osyr", "--json", "clipboard", "watch"], capture_output=True, text=True, timeout=10)
    check("watch-one-at-a-time", json.loads(second.stdout).get("code") == "ALREADY_RUNNING", second.stdout)
    # it starts wl-paste again when it stops (the first wait is two seconds)
    t = time.time()
    while time.time() - t < 8 and os.path.getsize(os.path.join(FAKE, "watch-runs")) < 2:
        time.sleep(0.2)
    check("watch-restarts", os.path.getsize(os.path.join(FAKE, "watch-runs")) >= 2, "no second wl-paste")
    p.terminate()
    p.wait(timeout=10)


def trace_cases():
    reset()
    copy(SECRET + " copied")
    copy("Hidden-Pass#9xQ!", app="KeePassXC")
    run("clipboard", "history", "paste", "1")
    run("clipboard", "history", "list")
    run("clipboard", "history", "delete", "1")
    try:
        lines = [json.loads(x) for x in open(os.path.join(os.environ["XDG_STATE_HOME"], "osyr", "tools.log"))]
    except OSError:
        lines = []
    tools = [(x["tool"], x["code"]) for x in lines]
    check("trace-actions", ("clipboard record", "OK") in tools and ("clipboard record", "SKIPPED_SENSITIVE") in tools
          and ("clipboard history paste", "OK") in tools and ("clipboard history delete", "OK") in tools, tools)
    raw = open(os.path.join(os.environ["XDG_STATE_HOME"], "osyr", "tools.log")).read() if lines else ""
    check("trace-no-text", SECRET not in raw and "Hidden-Pass" not in raw and "copied" not in raw, raw[-300:])


CHAT_WORKER = r'''
import importlib.machinery as m, importlib.util as u, json, os, sys, time
sys.path.insert(0, os.environ["OSYR_LIB"])
l = m.SourceFileLoader("osyr_chat", sys.argv[1])
chat = u.module_from_spec(u.spec_from_loader("osyr_chat", l)); l.exec_module(chat)
asked = []
chat.ask_yes = lambda q: (asked.append(q), sys.argv[2] == "yes")[1]
local = type("S", (), {"provider": {"local": True, "name": "local"}})()
remote = type("S", (), {"provider": {"local": False, "name": "server"}})()
out = {}
out["list"] = chat.run_clipboard({"action": "history_list"}, local)
out["find"] = chat.run_clipboard({"action": "history_list", "contains": "dentist"}, local)
out["show"] = chat.run_clipboard({"action": "history_show", "n": 2}, local)
out["paste"] = chat.run_clipboard({"action": "history_paste", "n": 1}, local)
out["none"] = chat.run_clipboard({"action": "history_show", "n": 9}, local)
out["remote"] = chat.run_clipboard({"action": "history_show", "n": 1}, remote)
out["osyr"] = chat.run_osyr("clipboard history list", local)
out["asked"] = asked
print(json.dumps(out))
'''


def chat_cases():
    reset()
    for t in ("the dentist is on Tuesday", "Ana's phone is 600 111 222", "the first thing copied"):
        copy(t)
    for answer in ("no", "yes"):
        env = dict(os.environ, OSYR_LIB=LIB)
        p = subprocess.run([sys.executable, "-I", "-c", CHAT_WORKER, CHAT, answer], capture_output=True, text=True,
                           env=env, timeout=60)
        try:
            r = json.loads(p.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check("chat-runs", False, p.stderr[-400:])
            return
        listing = json.dumps(r["list"])
        check(f"chat-list-no-text-{answer}", r["list"]["ok"] and len(r["list"]["data"]["entries"]) == 3
              and "dentist" not in listing and "Ana" not in listing and "text" not in r["list"]["data"], listing)
        check(f"chat-find-{answer}", [e["n"] for e in r["find"]["data"]["entries"]] == [3] and "dentist" not in json.dumps(r["find"]),
              r["find"])
        check(f"chat-show-{answer}", r["show"]["data"]["text"] == "Ana's phone is 600 111 222", r["show"])
        check(f"chat-paste-{answer}", r["paste"]["ok"] and "text" not in r["paste"]["data"]
              and open(os.path.join(FAKE, "text")).read() == "the first thing copied", r["paste"])
        check(f"chat-no-entry-{answer}", r["none"]["code"] == "CLIPBOARD_NO_ENTRY", r["none"])
        check(f"chat-remote-asks-{answer}", len(r["asked"]) == 1 and (r["remote"]["ok"] == (answer == "yes"))
              and (answer == "yes" or r["remote"]["code"] == "USER_DECLINED"), (r["asked"], r["remote"]))
        check(f"chat-osyr-refused-{answer}", r["osyr"]["code"] == "USER_ONLY", r["osyr"])


for case in (keeping_cases, never_cases, command_cases, disk_cases, watch_cases, trace_cases, chat_cases):
    try:
        case()
    except Exception as e:  # a case that breaks is a failure, not the end of the others
        import traceback
        traceback.print_exc()
        check(case.__name__, False, f"{type(e).__name__}: {e}")
shutil.rmtree(TMP, ignore_errors=True)
print(f"clipboard: {'FAILED ' + ', '.join(bad) if bad else 'all cases pass'}")
sys.exit(1 if bad else 0)
