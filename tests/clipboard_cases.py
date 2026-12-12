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
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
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
open(os.path.join(RUN, "wayland-test"), "w").close()    # the session's socket, for the service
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
import json, os, subprocess, sys
d = os.environ["FAKE_CLIP"]
rd = lambda n, default="": open(os.path.join(d, n)).read() if os.path.exists(os.path.join(d, n)) else default
a = sys.argv[1:]
if "--list-types" in a:
    if os.path.exists(os.path.join(d, "types-fail")): sys.exit(1)
    sys.stdout.write(rd("types", "text/plain;charset=utf-8\\nUTF8_STRING\\n")); sys.exit(0)
if "--watch" in a:
    cmd = a[a.index("--watch") + 1:]
    open(os.path.join(d, "watch-runs"), "a").write("x")
    if os.path.exists(os.path.join(d, "watch-script")):
        for it in json.loads(rd("watch-script")):
            env = dict(os.environ, CLIPBOARD_STATE=it.get("state", "data"))
            open(os.path.join(d, "types"), "w").write(it.get("types", "text/plain\\n"))
            subprocess.run(cmd, input=it.get("text", "").encode(), env=env)
        sys.exit(0)
    if os.path.exists(os.path.join(d, "watch-exit")):
        sys.exit(int(rd("watch-exit")))
    p = subprocess.run(cmd, input=rd("text").encode(), env=dict(os.environ, CLIPBOARD_STATE=rd("state", "data"))); sys.exit(0)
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


def copy(text, types="text/plain;charset=utf-8\nUTF8_STRING\n", app="foot", state="data"):
    """What the watcher's record sees when something is copied."""
    for n, v in (("types", types), ("app", app)):
        with open(os.path.join(FAKE, n), "w") as f:
            f.write(v)
    env = dict(os.environ)
    if state is None:
        env.pop("CLIPBOARD_STATE", None)
    else:
        env["CLIPBOARD_STATE"] = state
    r = subprocess.run(["osyr", "--json", "clipboard", "record"], input=text if isinstance(text, bytes) else text.encode(),
                       capture_output=True, env=env)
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


def closed_cases():
    """Fail closed, wl-paste 2.3.0's CLIPBOARD_STATE, and a folder that already exists."""
    reset()
    open(os.path.join(FAKE, "types-fail"), "w").close()
    check("list-types-fails-closed", copy("an ordinary text") == "SKIPPED_UNKNOWN" and texts() == [], texts())
    check("list-types-empty-closed", (os.unlink(os.path.join(FAKE, "types-fail")), copy("an ordinary text", types="\n"))[1]
          == "SKIPPED_UNKNOWN" and texts() == [], texts())
    check("state-sensitive", copy("an ordinary text", state="sensitive") == "SKIPPED_SENSITIVE")
    check("state-nil", copy("", state="nil") == "SKIPPED_EMPTY")
    check("state-clear", copy("an ordinary text", state="clear") == "SKIPPED_EMPTY")
    check("state-unset", copy("an ordinary text", state=None) == "SKIPPED_UNKNOWN")
    check("state-nothing-kept", texts() == [], texts())
    check("state-data", copy("an ordinary text") == "OK" and texts() == ["an ordinary text"], texts())
    # a folder that exists with other permissions is put right
    reset()
    os.makedirs(os.path.join(RUN, "osyr"))
    os.chmod(os.path.join(RUN, "osyr"), 0o755)
    copy("one text")
    check("existing-dir-chmod", stat.S_IMODE(os.stat(os.path.join(RUN, "osyr")).st_mode) == 0o700,
          oct(os.stat(os.path.join(RUN, "osyr")).st_mode))
    # a text cut inside a character by the size limit is too big, not "not text"
    check("too-big-mid-character", copy("é" * 300001) == "SKIPPED_TOO_BIG" and copy("😀" * 100001) == "SKIPPED_TOO_BIG")
    check("big-but-kept", copy("é" * 60000) == "OK")
    # control characters never reach the menu
    copy("red\x1b[31mtext\x07 and\x00 more")
    menu = subprocess.run(["osyr", "clipboard", "history", "menu"], capture_output=True, text=True).stdout
    check("menu-printable", "\x1b" not in menu and "\x07" not in menu and "\x00" not in menu and "red" in menu, repr(menu))


def id_cases():
    reset()
    for t in ("alpha text", "beta text", "gamma text"):
        copy(t)
    ids = {l.split(": ", 1)[1]: l.split(": ", 1)[0] for l in subprocess.run(
        ["osyr", "clipboard", "history", "menu"], capture_output=True, text=True).stdout.splitlines()}
    copy("delta text")         # the list moves while the menu is open
    code, r = run("clipboard", "history", "paste", "--id", ids["alpha text"])
    check("paste-by-id", code == 0 and open(os.path.join(FAKE, "text")).read() == "alpha text", r)
    code, r = run("clipboard", "history", "paste", "--id", "000000000000")
    check("paste-by-id-gone", r.get("code") == "CLIPBOARD_NO_ENTRY", r)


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
    check("menu", menu == f"{clipboard.entry_id('one')}: one\n" and len(clipboard.entry_id("one")) == 12, menu)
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
    check("one-lock", not os.path.exists(os.path.join(os.path.dirname(disk), "clipboard-history.lock")))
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
    time.sleep(1)       # (a record the watcher had just started finishes)


def watch_script_cases():
    """The service with a fake wl-paste --watch that sends several copies, a sensitive one and a clear."""
    reset()
    for n in ("types", "app", "watch-exit", "watch-runs", "text", "types-fail"):
        try:
            os.unlink(os.path.join(FAKE, n))
        except OSError:
            pass
    with open(os.path.join(FAKE, "watch-script"), "w") as f:
        json.dump([{"text": "first copy"}, {"text": "hunter two", "state": "sensitive"}, {"text": "", "state": "clear"},
                   {"text": "second copy"}, {"text": "", "state": "nil"}, {"text": "first copy"}, {"text": "third copy"}], f)
    # (the fake leaves after the script; the real one is started again two seconds later: one round is enough)
    p = subprocess.Popen(["osyr", "clipboard", "watch"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t = time.time()
    while time.time() - t < 10 and "third copy" not in texts():
        time.sleep(0.2)
    p.terminate()
    p.wait(timeout=10)
    os.unlink(os.path.join(FAKE, "watch-script"))
    check("watch-script", texts() == ["third copy", "first copy", "second copy"], texts())
    # the service stops when the session's socket is gone
    env = dict(os.environ, WAYLAND_DISPLAY="no-such-socket")
    r = subprocess.run(["osyr", "--json", "clipboard", "watch"], capture_output=True, text=True, env=env, timeout=10)
    check("watch-no-session", r.returncode != 0 and "CLIPBOARD_NO_SESSION" in r.stdout, r.stdout + r.stderr)
    sock = os.path.join(RUN, "wayland-gone")
    open(sock, "w").close()
    env = dict(os.environ, WAYLAND_DISPLAY="wayland-gone")
    with open(os.path.join(FAKE, "watch-exit"), "w") as f:
        f.write("1")
    q = subprocess.Popen(["osyr", "--json", "clipboard", "watch"], stdout=subprocess.PIPE, text=True, env=env)
    time.sleep(1.5)
    os.unlink(sock)
    try:
        out, _ = q.communicate(timeout=15)
    except subprocess.TimeoutExpired:
        q.kill()
        out = ""
    os.unlink(os.path.join(FAKE, "watch-exit"))
    check("watch-stops-when-session-gone", "SESSION_GONE" in out, out)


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
    check("trace-actions", ("clipboard history paste", "OK") in tools and ("clipboard history delete", "OK") in tools
          and ("clipboard history list", "OK") in tools, tools)
    check("trace-record-not-per-copy", not [t for t in tools if t[0] == "clipboard record"], tools)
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
out["findremote"] = chat.run_clipboard({"action": "history_list", "contains": "dentist"}, remote)
out["listremote"] = chat.run_clipboard({"action": "history_list"}, remote)
out["findnone"] = chat.run_clipboard({"action": "history_list", "contains": "address"}, local)
out["findaccent"] = chat.run_clipboard({"action": "history_list", "contains": "DENTÍST"}, local)
out["redact"] = chat.redact_clipboard([
    {"role": "user", "content": "x"},
    {"role": "assistant", "tool_calls": [{"id": "a", "function": {"name": "clipboard", "arguments": json.dumps({"action": "history_show", "n": 1})}},
                                         {"id": "b", "function": {"name": "clipboard", "arguments": json.dumps({"action": "history_list"})}}]},
    {"role": "tool", "tool_call_id": "a", "content": json.dumps({"data": {"text": "SECRET-TEXT"}})},
    {"role": "tool", "tool_call_id": "b", "content": json.dumps({"data": {"entries": [{"n": 1, "preview": "PREVIEW-TEXT"}]}})}])
out["osyr"] = chat.run_osyr("clipboard history list", local)
marks = {}
for action in ("history_list", "history_show", "history_paste"):
    one = type("S", (), {"provider": {"local": True, "name": "local"}})()
    chat.run_clipboard({"action": action, "n": 1}, one)
    marks[action] = getattr(one, "kept_for", None)
out["marks"] = marks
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
        # The local model gets the start of each copy, to tell which one is meant; a remote provider, no text at all
        rows = r["list"]["data"]["entries"]
        check(f"chat-list-previews-local-{answer}", r["list"]["ok"] and len(rows) == 3 and "text" not in r["list"]["data"]
              and [e["preview"] for e in rows] == ["the first thing copied", "Ana's phone is 600 111 222",
                                                   "the dentist is on Tuesday"], rows)
        far = json.dumps(r["listremote"])
        check(f"chat-list-no-text-remote-{answer}", r["listremote"]["ok"] and len(r["listremote"]["data"]["entries"]) == 3
              and "dentist" not in far and "Ana" not in far and "preview" not in far and "history_show" in far, far)
        check(f"chat-find-{answer}", [e["n"] for e in r["find"]["data"]["entries"]] == [3], r["find"])
        check(f"chat-find-accents-{answer}", [e["n"] for e in r["findaccent"]["data"]["entries"]] == [3], r["findaccent"])
        check(f"chat-find-none-says-what-contains-is-{answer}", r["findnone"]["ok"] and not r["findnone"]["data"]["entries"]
              and "words inside the copied text" in r["findnone"]["hint"], r["findnone"])
        check(f"chat-show-{answer}", r["show"]["data"]["text"] == "Ana's phone is 600 111 222", r["show"])
        check(f"chat-paste-{answer}", r["paste"]["ok"] and "text" not in r["paste"]["data"]
              and open(os.path.join(FAKE, "text")).read() == "the first thing copied", r["paste"])
        check(f"chat-no-entry-{answer}", r["none"]["code"] == "CLIPBOARD_NO_ENTRY", r["none"])
        # the copy the assistant put back is marked as its own (osyr call group join refuses it); the person's are not
        check(f"chat-paste-marked-{answer}", clipboard.copied_by_agent("the first thing copied")
              and not clipboard.copied_by_agent("the dentist is on Tuesday"))
        check(f"chat-remote-asks-{answer}", r["asked"][0].startswith("Send that copy") and (r["remote"]["ok"] == (answer == "yes"))
              and (answer == "yes" or r["remote"]["code"] == "USER_DECLINED"), (r["asked"], r["remote"]))
        check(f"chat-contains-remote-asks-{answer}", len(r["asked"]) == 2 and (r["findremote"]["ok"] == (answer == "yes"))
              and "dentist" not in json.dumps(r["findremote"]), r["findremote"])
        # (neither a text read nor a list's previews stay in the saved conversation)
        check(f"chat-redacted-{answer}", "SECRET-TEXT" not in json.dumps(r["redact"])
              and "PREVIEW-TEXT" not in json.dumps(r["redact"]), r["redact"])
        check(f"chat-osyr-refused-{answer}", r["osyr"]["code"] == "USER_ONLY", r["osyr"])
        # what the tool read is marked as the asking model's alone (core.kept_here keeps it from another provider)
        check(f"chat-reads-marked-{answer}", r["marks"] == {"history_list": "the clipboard", "history_show": "the clipboard",
                                                           "history_paste": None}, r["marks"])


def preview_cases():
    """A short line to choose "the second one I copied" by; a secret is never shown (12 Dec 2026)."""
    long_text = "the dentist is on Tuesday at half past nine, bring the old X-rays"
    pv = clipboard.preview_of(long_text)
    check("preview-short", len(pv) <= 40 and pv.startswith("the dentist is on Tuesday") and pv.endswith("\u2026"), pv)
    check("preview-whole-when-short", clipboard.preview_of("two words") == "two words")
    check("preview-one-line", "\n" not in clipboard.preview_of("a\nb\tc"), clipboard.preview_of("a\nb\tc"))
    for secret in (SECRET, "sk-abcdefghijklmnop", "-----BEGIN OPENSSH PRIVATE KEY-----\nabc"):
        shown = clipboard.preview_of(secret)
        check("preview-secret-hidden", shown == "(hidden)" and secret[:6] not in shown, shown)


def contains_cases():
    reset()
    for x in ("Piso 4B, calle Mayor 12", "the dentist is on Tuesday"):
        copy(x)
    check("matches-no-accent", clipboard.matches("Piso 4B, Calle Mayor 12", "CALLE") and clipboard.matches("Dirección x", "direccion"))
    check("matches-kind-is-not-text", not clipboard.matches("Piso 4B, calle Mayor 12", "direccion"))
    _, r = run("clipboard", "history", "list", "--contains", "direccion")
    check("contains-empty-says-what-it-matches", r.get("ok") and not r["data"]["entries"] and "words inside the copied text" in (r.get("hint") or ""), r)
    _, r = run("clipboard", "history", "list", "--contains", "calle")
    check("contains-finds", len(r["data"]["entries"]) == 1 and r["data"]["entries"][0]["n"] == 2, r)
    check("empty-get-hint-names-history-list", "history_list" in clipboard.EMPTY_GET_HINT)


for case in (contains_cases, preview_cases, keeping_cases, never_cases, closed_cases, id_cases, command_cases, disk_cases, watch_cases,
             watch_script_cases, trace_cases, chat_cases):
    try:
        case()
    except Exception as e:  # a case that breaks is a failure, not the end of the others
        import traceback
        traceback.print_exc()
        check(case.__name__, False, f"{type(e).__name__}: {e}")
shutil.rmtree(TMP, ignore_errors=True)
print(f"clipboard: {'FAILED ' + ', '.join(bad) if bad else 'all cases pass'}")
sys.exit(1 if bad else 0)
