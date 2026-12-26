#!/usr/bin/env python3
"""OSYR — the floating prompt (Super+A; osyr/ask.py, usr/bin/osyr-ask; docs/VOICE-ANYWHERE.md section 8).

A real socket in a temporary runtime folder, the real window program (osyr-ask) in a pseudo-terminal, sway faked by a
recorder: no screen, no chat, no model. Invented words only.

Usage: tests/ask_cases.py     prints the cases that fail; exit code 1 if any.

  sock-*      the socket in the hidden runtime folder, 0600; the token in the environment, never the command line
  peer-*      only the window the chat started answers: uid, pid under it, token; one peer; refusals traced
  line-*      a typed line is queued as "prompt" with the frozen window in front; a password-like line is refused
  slash-*     the chat's commands that run from the prompt, and the ones that need the chat's window
  question-*  random letters, the vault's key rule (focus, 2 s quiet, one key alone), Esc no, 60 s none
  sway-*      fullscreen ended at open; focus given back only on a workspace on show; a second Super+A focuses
  up-*        ask.up written and removed; the bar's ● ASK only for a live, chat-started window
  lock-*      nothing opens, shows or is taken behind the lock; the window closes when the lock comes up
  draw-*      the window draws no control character it was sent; the chat gone, it says so and ends
  notice-*    the away voice turn's notices: plain text, hidden during a share, a recording, the lock
  trace-*     codes and counts only: no typed word, no question, no answer text
  config-*    sway: Super+A, the window's rule, the cog rule no longer switches workspace
"""
import importlib.machinery
import importlib.util
import json
import os
import pty
import re
import select
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
CLIENT = os.path.join(OVERLAY, "usr", "bin", "osyr-ask")
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-ask-"))
RUN = os.path.join(TMP, "run")
STATE = os.path.join(TMP, "state")
BIN = os.path.join(TMP, "bin")
for d in (RUN, STATE, BIN, os.path.join(TMP, "home")):
    os.makedirs(d, mode=0o700, exist_ok=True)
os.environ.update(HOME=os.path.join(TMP, "home"), XDG_STATE_HOME=STATE, XDG_RUNTIME_DIR=RUN, LANG="en_US.UTF-8",
                  XDG_CONFIG_HOME=os.path.join(TMP, "home", ".config"), OSYR_LIB=LIB,
                  PATH=BIN + os.pathsep + os.environ["PATH"])
# (no sway, no swaylock and no busctl here: each a stand-in that fails or records)
for name in ("swaymsg",):
    with open(os.path.join(BIN, name), "w") as f:
        f.write("#!/bin/sh\nexit 1\n")
    os.chmod(os.path.join(BIN, name), 0o755)
with open(os.path.join(BIN, "busctl"), "w") as f:
    f.write(f'#!/bin/sh\nprintf "%s\\n" "$*" >> {TMP}/notified\n')
os.chmod(os.path.join(BIN, "busctl"), 0o755)
sys.path.insert(0, LIB)
from osyr import ask  # noqa: E402

bad, names = [], []
STARTED = []      # every process this suite started: ended at the end, by pid


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {str(detail)[:600]}")


def sized(fd, cols=90, rows=18):
    """The window's size, as foot's --window-size-chars gives it."""
    import fcntl
    import struct
    import termios
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def wait_for(cond, seconds=5.0):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return bool(cond())


class Sway:
    """swaymsg's stand-in: a tree, the workspaces, and every command recorded."""

    def __init__(self, tree=None, visible=("1",)):
        self.calls = []
        self.tree = tree or {"type": "root", "nodes": [{"type": "output", "nodes": [
            {"type": "workspace", "name": "1", "nodes": [{"type": "con", "id": 11, "focused": True, "pid": 1}]}]}]}
        self.visible = visible

    def __call__(self, *args):
        self.calls.append(args)
        if args[:2] == ("-t", "get_tree"):
            return 0, self.tree
        if args[:2] == ("-t", "get_workspaces"):
            return 0, [{"name": n, "visible": True} for n in self.visible]
        return 0, None

    def commands(self):
        return [a for a in self.calls if a[:1] != ("-t",)]


class Snap:
    def __init__(self, con=None, workspace=None):
        self.con, self.workspace = con, workspace


class Chat:
    """What the chat gives the server: its queue, its wake-up, the window in front, its history, its log."""

    def __init__(self, history=None):
        self.queued, self.woken, self.logged = [], 0, []
        self.frozen = []
        self.snap = Snap(42, "3")
        self.messages = history or []

    def add(self, text, kind, lang, front=None):
        self.queued.append((text, kind, lang, front))

    def wake(self):
        self.woken += 1

    def freeze(self, how):
        self.frozen.append(how)
        return self.snap

    def history(self):
        return self.messages

    def log(self, event, **kw):
        self.logged.append((event, kw))

    def whats(self):
        return [kw.get("what") for e, kw in self.logged if e == "ask"]

    def refused(self):
        return [kw.get("reason") for e, kw in self.logged if e == "ask" and kw.get("what") == "refused"]


class PtyRunner:
    """Starts the window (the real osyr-ask, or a stand-in) in a pseudo-terminal of the suite's, and reads what it
    draws."""

    def __init__(self, program=None, args=()):
        self.program, self.args = program, list(args)
        self.master = self.proc = None
        self.out = b""
        self.cmd = None
        self.env = None

    def __call__(self, cmd, **kw):
        self.cmd, self.env = cmd, kw.get("env")
        master, slave = pty.openpty()
        sized(slave)
        argv = [sys.executable, "-I", self.program or CLIENT, *self.args, cmd[-1]]
        self.proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=subprocess.DEVNULL, close_fds=True,
                                     start_new_session=True, env=kw.get("env"))
        STARTED.append(self.proc)
        os.close(slave)
        self.master = master
        threading.Thread(target=self.read, daemon=True).start()
        return self.proc

    def read(self):
        while True:
            try:
                data = os.read(self.master, 4096)
            except OSError:
                return
            if not data:
                return
            self.out += data

    def type(self, data):
        os.write(self.master, data)

    def text(self):
        return self.out.decode("utf-8", "replace")


def server(chat=None, sway=None, runner=None, locked=lambda: False, lang="en"):
    chat = chat or Chat()
    s = ask.Server(chat.add, chat.wake, chat.freeze, chat.history, log=chat.log, lang=lang, sway=sway or Sway(),
                   locked=locked, runner=runner or PtyRunner(), command=lambda sock, lang: ["osyr-ask", sock])
    return s, chat


def connected(s, seconds=8):
    return wait_for(lambda: s.conn is not None, seconds)


# A stand-in window: connects as told by FAKE_MODE (its token from the file the environment names, as the real one)
STANDIN = os.path.join(TMP, "standin.py")
with open(STANDIN, "w") as f:
    f.write(r'''
import json, os, socket, sys, time
mode, path = sys.argv[1], sys.argv[2]
_tp = os.environ.pop("OSYR_ASK_TOKEN_FILE", "")
token = open(_tp).read().strip() if _tp else ""
if _tp:
    os.unlink(_tp)
def conn(tok, hello=True):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(path)
    if hello:
        try:
            s.sendall(json.dumps({"t": "hello", "token": tok}).encode() + b"\n")
        except (BrokenPipeError, ConnectionResetError):
            pass    # (refused before the hello: a second peer is closed at once)
    return s
if mode == "badtoken":
    s = conn(token[:-1] + ("0" if token[-1] != "0" else "1"))
elif mode == "garbage":
    s = conn(None, hello=False); s.sendall(b"not json\n")
elif mode == "second":
    s = conn(token); time.sleep(0.5); t = conn(token)
elif mode == "good":
    s = conn(token)
time.sleep(30)
''')


def end_all():
    for p in STARTED:
        if p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                pass


# --- the cases ------------------------------------------------------------------------------------------------------

def sock_cases():
    runner = PtyRunner(STANDIN, ["good"])
    s, chat = server(runner=runner)
    s.start()
    try:
        check("sock-open", s.open() and s.is_open() and s.window_pid == runner.proc.pid, chat.logged)
        d = os.path.join(RUN, "osyr")
        st = os.stat(d)
        check("sock-folder-private", stat.S_IMODE(st.st_mode) == 0o700, oct(st.st_mode))
        check("sock-in-hidden-zone", os.path.dirname(s.path) == d and "osyr" in __import__("osyr.zones").zones.HIDDEN_RUNTIME,
              s.path)
        check("sock-mode-0600", stat.S_IMODE(os.stat(s.path).st_mode) == 0o600, oct(os.stat(s.path).st_mode))
        tpath = runner.env.get(ask.TOKEN_FILE_ENV)
        token = s.token
        check("sock-token-not-in-env", ask.TOKEN_ENV not in runner.env and token not in " ".join(
            f"{k}={v}" for k, v in runner.env.items()) and isinstance(tpath, str)
              and os.path.dirname(tpath) == os.path.join(RUN, "osyr"), runner.env.get(ask.TOKEN_FILE_ENV))
        check("sock-token-file-read-and-gone", isinstance(token, str) and len(token) == 32
              and wait_for(lambda: not os.path.exists(tpath)), tpath)
        check("sock-token-not-in-argv", token not in " ".join(runner.cmd) and token not in
              open(f"/proc/{runner.proc.pid}/cmdline", "rb").read().decode(errors="replace"), runner.cmd)
        check("sock-real-command-no-token", token not in " ".join(ask._command("/x.sock", "en"))
              and "--app-id=osyr-ask" in ask._command("/x.sock", "en"), ask._command("/x.sock", "en"))
        check("peer-good-taken", connected(s), chat.logged)
        check("sock-frozen-at-open", chat.frozen == ["prompt"], chat.frozen)
        path = s.path
        s.close("esc")
        check("sock-removed-at-close", not os.path.exists(path) and not s.is_open(), path)
        check("sock-window-ended", wait_for(lambda: runner.proc.poll() is not None), runner.proc.poll())
    finally:
        s.close("esc")


def peer_cases():
    for mode, reason in (("badtoken", "token"), ("garbage", "token")):
        runner = PtyRunner(STANDIN, [mode])
        s, chat = server(runner=runner)
        s.start()
        try:
            s.open()
            check(f"peer-{mode}-refused", wait_for(lambda: chat.refused(), 6) and s.conn is None, chat.logged)
            check(f"peer-{mode}-traced", chat.refused()[:1] in ([reason], ["hello"]), chat.refused())
        finally:
            s.close("esc")
    # Not under the window the chat started: this suite's own process, with the right token
    runner = PtyRunner(STANDIN, ["none"])
    s, chat = server(runner=runner)
    s.start()
    try:
        s.open()
        c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        c.connect(s.path)
        try:
            c.sendall(json.dumps({"t": "hello", "token": s.token}).encode() + b"\n")
        except (BrokenPipeError, ConnectionResetError):
            pass    # (the pid is checked at accept: on a loaded machine the refusal closes before this is sent)
        check("peer-not-descendant-refused", wait_for(lambda: "pid" in chat.refused()) and s.conn is None,
              chat.logged)
        c.close()
    finally:
        s.close("esc")
    # Another user: SO_PEERCRED says so (faked: no second user here)
    runner = PtyRunner(STANDIN, ["good"])
    s, chat = server(runner=runner)
    real = ask.peer
    ask.peer = lambda conn: (real(conn)[0], os.getuid() + 1)
    s.start()
    try:
        s.open()
        check("peer-other-uid-refused", wait_for(lambda: "uid" in chat.refused()) and s.conn is None, chat.logged)
    finally:
        ask.peer = real
        s.close("esc")
    # One peer: a second connection, even with the token, is refused
    runner = PtyRunner(STANDIN, ["second"])
    s, chat = server(runner=runner)
    s.start()
    try:
        s.open()
        check("peer-second-refused", wait_for(lambda: "second" in chat.refused()) and s.conn is not None, chat.logged)
    finally:
        s.close("esc")
    check("peer-constant-time", "compare_digest" in open(ask.__file__).read())


def line_cases():
    runner = PtyRunner()
    s, chat = server(runner=runner)
    s.start()
    try:
        s.open()
        check("line-client-connected", connected(s), (chat.logged, runner.text()[-300:]))
        check("line-history-shown", wait_for(lambda: "OSYR — the bar shows ● ASK" in runner.text()), runner.text()[-400:])
        runner.type(b"que tiempo hace en Villaverde\r")
        check("line-queued-as-prompt", wait_for(lambda: chat.queued) and chat.queued[0][:3]
              == ("que tiempo hace en Villaverde", "prompt", None), chat.queued)
        check("line-front-travels", chat.queued and chat.queued[0][3] is chat.snap, chat.queued)
        check("line-wakes-chat", chat.woken == 1, chat.woken)
        runner.type(b"Zq9!xPw7#kLm\r")      # (the shape of a password)
        check("line-secret-noted", wait_for(lambda: "it was not sent" in runner.text()), runner.text()[-300:])
        check("line-secret-not-queued", len(chat.queued) == 1, chat.queued)
        runner.type(b"/speak on\r")
        check("slash-allowed-queued", wait_for(lambda: len(chat.queued) == 2) and chat.queued[1][:2] == ("/speak on", "prompt"),
              chat.queued)
        runner.type(b"/model use qwen\r")
        check("slash-needs-chat", wait_for(lambda: "needs the chat window: Super+1" in runner.text())
              and len(chat.queued) == 2, chat.queued)
        runner.type(b"/exit\r")
        time.sleep(0.4)
        check("slash-exit-not-run", len(chat.queued) == 2, chat.queued)
        runner.type(b"\x03")
        check("line-ctrl-c-is-stop", wait_for(lambda: len(chat.queued) == 3) and chat.queued[2][0] == "/stop", chat.queued)
        # The answer drawn as it comes
        s.send({"t": "you", "text": "que tiempo hace", "how": "prompt"})
        s.send({"t": "piece", "text": "Mañana sol "})
        s.send({"t": "piece", "text": "y 21 grados."})
        s.send({"t": "line", "text": "[osyr weather]"})
        s.send({"t": "end"})
        check("line-answer-drawn", wait_for(lambda: "Mañana sol y 21 grados." in runner.text()), runner.text()[-500:])
        check("line-send-refuses-unknown", s.send({"t": "question", "q": "x", "choices": []}) is False
              and s.send({"t": "hello"}) is False)
        logs = json.dumps(chat.logged, ensure_ascii=False)
        check("trace-no-words", not any(w in logs for w in ("Villaverde", "Zq9!", "qwen", "speak on", "Mañana")), logs)
        check("trace-codes", {"open", "connected", "line", "secret", "slash"} <= set(chat.whats()), chat.whats())
        runner.type(b"\x1b")                # (Escape, the line empty: the window closes)
        check("line-esc-closes", wait_for(lambda: runner.proc.poll() is not None and not s.is_open(), 6),
              (runner.proc.poll(), chat.whats()))
        check("line-esc-traced", wait_for(lambda: any(kw.get("what") == "close" and kw.get("by") == "esc"
                                                      for e, kw in chat.logged)), chat.logged)
    finally:
        s.close("esc")


def question_cases():
    runner = PtyRunner()
    s, chat = server(runner=runner)
    s.start()
    got = {}
    try:
        t = threading.Thread(target=lambda: got.update(a=s.ask("Delete the note 'Lista de la compra'?",
                                                                 ["yes", "always"])))
        t.start()
        check("question-opens-window", wait_for(lambda: s.is_open() and s.conn is not None, 8), chat.logged)
        check("question-drawn", wait_for(lambda: "Delete the note" in runner.text() and "always" in runner.text()),
              runner.text()[-500:])
        q = s.question
        letters = sorted(q["letters"]) if q else []
        check("question-random-letters", len(letters) == 2 and all(k in ask.KEYS for k in letters)
              and not set(letters) & set("YNQSOIB"), letters)
        yes = [k for k, c in (q["letters"].items() if q else []) if c == "yes"]
        shown = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "\n", runner.text())
        check("question-key-line", yes and f"press  {yes[0]}   yes, this time" in shown, shown[-400:])
        # Typing (the letter among other keys) does not answer; nor a letter before the window had the focus
        runner.type(f"ho{yes[0].lower()}la".encode() if yes else b"hola")
        time.sleep(0.8)
        check("question-typing-no-answer", "a" not in got and t.is_alive(), got)
        check("question-typing-not-queued", chat.queued == [], chat.queued)
        if yes:
            runner.type(yes[0].lower().encode())    # (alone, but the window has not had the focus 2 s)
        time.sleep(0.8)
        check("question-before-armed-no-answer", "a" not in got, got)
        runner.type(b"\x1b[I")                     # (the terminal says the focus came in)
        time.sleep(2.3)
        if yes:
            runner.type(yes[0].lower().encode())
        t.join(6)
        check("question-letter-alone-yes", got.get("a") == "yes", got)
        logs = json.dumps(chat.logged, ensure_ascii=False)
        check("trace-no-question-text", "Lista de la compra" not in logs and "Delete" not in logs, logs)
        check("question-answer-traced", any(kw.get("what") == "answer" and kw.get("answer") == "yes"
                                            and kw.get("by") == "key" for e, kw in chat.logged), chat.logged)
        # The chat opened the window for the question: closed after the answer (keys typed next do not land there)
        check("question-own-window-closed", wait_for(lambda: not s.is_open(), 6), chat.whats())
        # A window the person opened: the question focuses it, and it stays after the answer
        check("question-person-window", s.open() and wait_for(lambda: s.conn is not None, 8), chat.whats())
        # Esc is no
        got.clear()
        t = threading.Thread(target=lambda: got.update(a=s.ask("Send the mail to ana@example.org?")))
        t.start()
        wait_for(lambda: s.question is not None and "Send the mail" in runner.text())
        time.sleep(0.4)
        runner.type(b"\x1b")
        t.join(5)
        check("question-esc-no", got.get("a") == "no", got)
        check("question-focuses-open-window", (f"[pid={runner.proc.pid}]", "focus") in s.sway.commands(),
              s.sway.commands())
        check("question-window-stays", s.is_open(), chat.whats())
        # 60 s without an answer: none (shortened here)
        saved = ask.QUESTION_WAIT
        ask.QUESTION_WAIT = 1.5
        got.clear()
        try:
            t = threading.Thread(target=lambda: got.update(a=s.ask("Turn the wifi off?")))
            t.start()
            t.join(8)
        finally:
            ask.QUESTION_WAIT = saved
        check("question-timeout-none", got.get("a") == "none", got)
        check("question-timeout-told", wait_for(lambda: "No answer in time" in runner.text()), runner.text()[-300:])
        # Not answered in time: not put to the person again in this turn (MED2); a new turn may ask it
        n_open = chat.whats().count("question")
        check("question-timeout-not-asked-again", s.ask("Turn the wifi off?") == "no"
              and chat.whats().count("question") == n_open + 1 and s.question is None, chat.whats())
        s.new_turn()
        check("question-new-turn-forgets", "Turn the wifi off?" not in s.refused)
        # After a question the window takes lines again
        time.sleep(0.5)
        runner.type(b"gracias\r")
        check("question-then-line", wait_for(lambda: chat.queued and chat.queued[-1][0] == "gracias"), chat.queued)
    finally:
        s.close("esc")
    # No window can be opened: no answer
    def broken(cmd, **kw):
        raise OSError("no foot")
    s, chat = server(runner=broken)
    check("question-no-window-none", s.ask("Delete it?") == "none" and not s.is_open(), chat.logged)


def sway_cases():
    full = {"type": "root", "nodes": [{"type": "output", "nodes": [
        {"type": "workspace", "name": "3", "nodes": [{"type": "con", "id": 21, "fullscreen_mode": 1, "focused": True}]},
        {"type": "workspace", "name": "5", "nodes": [{"type": "con", "id": 22, "fullscreen_mode": 1}]}]}]}
    sway = Sway(full, visible=("3",))
    runner = PtyRunner(STANDIN, ["good"])
    s, chat = server(sway=sway, runner=runner)
    try:
        s.open()
        cmds = sway.commands()
        check("sway-fullscreen-ended", ("[con_id=21]", "fullscreen", "disable") in cmds, cmds)
        check("sway-hidden-fullscreen-kept", ("[con_id=22]", "fullscreen", "disable") not in cmds, cmds)
        check("sway-ended-before-window", sway.calls.index(("[con_id=21]", "fullscreen", "disable")) >= 0
              and runner.proc is not None, sway.calls)
        s.open()
        check("sway-second-open-focuses", (f"[pid={runner.proc.pid}]", "focus") in sway.commands(), sway.commands())
    finally:
        s.close("esc")
    # Focus back: the window in front (con 42) on a workspace on show, and sway focused another one
    tree = {"type": "root", "nodes": [{"type": "output", "nodes": [
        {"type": "workspace", "name": "3", "nodes": [{"type": "con", "id": 42}, {"type": "con", "id": 9, "focused": True}]}]}]}
    sway = Sway(tree, visible=("3",))
    s, chat = server(sway=sway, runner=PtyRunner(STANDIN, ["good"]))
    s.open()
    s.close("esc")
    check("sway-focus-back-on-show", ("[con_id=42]", "focus") in sway.commands(), sway.commands())
    check("sway-never-switches-workspace", not any("workspace" in a for a in sway.commands()), sway.commands())
    # ...not when it is on a workspace not on show
    sway = Sway(tree, visible=("1",))
    s, chat = server(sway=sway, runner=PtyRunner(STANDIN, ["good"]))
    s.open()
    s.close("esc")
    check("sway-no-focus-back-elsewhere", ("[con_id=42]", "focus") not in sway.commands(), sway.commands())
    # ...nor when sway already focused it
    tree2 = {"type": "root", "nodes": [{"type": "output", "nodes": [
        {"type": "workspace", "name": "3", "nodes": [{"type": "con", "id": 42, "focused": True}]}]}]}
    sway = Sway(tree2, visible=("3",))
    s, chat = server(sway=sway, runner=PtyRunner(STANDIN, ["good"]))
    s.open()
    s.close("esc")
    check("sway-no-focus-when-sway-did", ("[con_id=42]", "focus") not in sway.commands(), sway.commands())


def fake_chat_exe():
    exe = os.path.join(TMP, "osyr-chat")
    if not os.path.exists(exe):
        shutil.copy(sys.executable, exe)
    return exe


def up_cases():
    runner = PtyRunner(STANDIN, ["good"])
    s, chat = server(runner=runner)
    try:
        s.open()
        up = json.load(open(ask.up_path()))
        check("up-written", up.get("pid") == runner.proc.pid and up.get("chat") == os.getpid()
              and stat.S_IMODE(os.stat(ask.up_path()).st_mode) == 0o600, up)
        # (this suite is not a process called osyr-chat: the bar gives it no mark)
        check("up-not-a-chat-no-mark", ask.live_window() is None)
    finally:
        s.close("esc")
    check("up-removed", not os.path.exists(ask.up_path()))
    # A live chat (a process called osyr-chat) and the window it started: the mark; anything else: none
    script = ("import json, os, subprocess, sys, time\n"
              "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
              "st = lambda q: int(open('/proc/%d/stat' % q).read().rsplit(')', 1)[1].split()[19])\n"
              "json.dump({'pid': p.pid, 'start': st(p.pid), 'chat': os.getpid(), 'chat_start': st(os.getpid())},"
              " open(sys.argv[1], 'w'))\n"
              "time.sleep(30)\n")
    chatp = subprocess.Popen([fake_chat_exe(), "-c", script, ask.up_path()])
    STARTED.append(chatp)
    try:
        wait_for(lambda: os.path.exists(ask.up_path()) and os.path.getsize(ask.up_path()) > 0)
        time.sleep(0.2)
        up = json.load(open(ask.up_path()))
        check("up-live-mark", ask.live_window() == up["pid"], up)
        status = load_status()
        if status:
            check("up-bar-mark", status.asking() == "● ASK", status.asking())
            look = {"theme": "dark", "base": "dark", "accent": "blue", "contrast": False}
            st = {"cam": "", "call": "", "mic": "", "ask": status.asking(), "ai": ("ready", "", True), "ctx": None,
                  "net": ("off", ""), "vol": None, "bat": [], "heat": (0, None, False, False), "ram": None, "clock": "12:00"}
            from osyr import theme
            blocks = status.blocks(look, theme.bar_words("en"), st)
            check("up-bar-block-first", blocks and blocks[0]["name"] == "ask" and "● ASK" in blocks[0]["full_text"],
                  blocks[:2])
        for field, value in (("start", up["start"] + 1), ("chat", os.getpid()), ("pid", os.getpid())):
            forged = dict(up, **{field: value})
            json.dump(forged, open(ask.up_path(), "w"))
            check(f"up-forged-{field}-no-mark", ask.live_window() is None, forged)
        json.dump(up, open(ask.up_path(), "w"))
        os.chmod(ask.up_path(), 0o600)
        check("up-live-again", ask.live_window() == up["pid"])
        os.kill(up["pid"], signal.SIGKILL)
        check("up-dead-no-mark", wait_for(lambda: ask.live_window() is None), up)
        if status:
            check("up-bar-no-mark", status.asking() == "")
    finally:
        chatp.kill()
        chatp.wait()
        try:
            os.unlink(ask.up_path())
        except OSError:
            pass
    # A window that only calls itself osyr-ask (no holder): no mark
    check("up-no-holder-no-mark", ask.live_window() is None)


def load_status():
    try:
        loader = importlib.machinery.SourceFileLoader("osyr_status", os.path.join(OVERLAY, "usr", "bin", "osyr-status"))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_status", loader))
        loader.exec_module(mod)
        return mod
    except Exception as e:  # noqa: BLE001
        check("up-bar-loads", False, repr(e))
        return None


def lock_cases():
    runner = PtyRunner(STANDIN, ["good"])
    s, chat = server(runner=runner, locked=lambda: True)
    check("lock-no-open", s.open() is False and runner.proc is None and not os.path.exists(ask.up_path()), chat.logged)
    check("lock-traced", chat.refused() == ["locked"], chat.logged)
    check("lock-no-question", s.ask("Delete it?") == "none" and runner.proc is None)
    # Open, then the lock: a question is not shown
    state = {"locked": False}
    runner = PtyRunner(STANDIN, ["good"])
    s, chat = server(runner=runner, locked=lambda: state["locked"])
    s.open()
    state["locked"] = True
    check("lock-open-no-question", s.ask("Delete it?") == "none" and not s.is_open(), chat.whats())
    s.close("esc")
    # The lock comes up while it is open: it closes, and nothing is sent meanwhile
    state = {"locked": False}
    runner = PtyRunner()
    s, chat = server(runner=runner, locked=lambda: state["locked"])
    s.start()
    try:
        s.open()
        connected(s)
        state["locked"] = True
        s.is_locked = True
        check("lock-send-refused", s.send({"t": "piece", "text": "secreto de la agenda"}) is False)
        runner.type(b"hola\r")
        time.sleep(0.3)
        s.check_lock()
        check("lock-closes", not s.is_open() and wait_for(lambda: runner.proc.poll() is not None)
              and not os.path.exists(ask.up_path()), chat.whats())
        check("lock-nothing-taken", chat.queued == [], chat.queued)
        check("lock-nothing-shown", "secreto" not in runner.text())
    finally:
        s.close("esc")
    # The lock's marker alone (osyr-idle writes it before swaylock): nothing is sent
    runner = PtyRunner(STANDIN, ["good"])
    s, chat = server(runner=runner)
    s.start()
    try:
        s.open()
        connected(s)
        from osyr import lockscreen
        os.makedirs(os.path.dirname(lockscreen.marker()), exist_ok=True)
        open(lockscreen.marker(), "w").close()
        check("lock-marker-send-refused", s.send({"t": "note", "text": "x"}) is False)
        os.unlink(lockscreen.marker())
        check("lock-unlocked-send", s.send({"t": "note", "text": "x"}) is True)
    finally:
        s.close("esc")


HOSTILE = ["\x1b[31mred\x1b[0m", "\x1b]8;;https://evil.example/\x07link\x1b]8;;\x07", "‮exe.txt",
           "\x9b2J", "bell\x07", "\x1b[2J\x1b[Hwiped", "<b>bold</b> **star**", "a\rb", "​invisible"]
ALLOWED = re.compile(r"\x1b\[(\?25[hl]|\?1004[hl]|\?2004[hl]|H|2J|2m|1m|22m|\d+;\d+H)")


def draw_cases():
    # A chat that sends what it should never send (uncleaned): the window still draws no control character
    d = tempfile.mkdtemp(dir=TMP)
    path = os.path.join(d, "raw.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(1)
    master, slave = pty.openpty()
    sized(slave)
    tok_file = os.path.join(d, "t.tok")
    fd = os.open(tok_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.write(fd, b"ab" * 16)
    os.close(fd)
    env = dict(os.environ, **{ask.TOKEN_FILE_ENV: tok_file})
    proc = subprocess.Popen([sys.executable, "-I", CLIENT, path], stdin=slave, stdout=slave, stderr=subprocess.DEVNULL,
                            env=env, start_new_session=True)
    STARTED.append(proc)
    os.close(slave)
    out = bytearray()

    def reader():
        while True:
            try:
                data = os.read(master, 4096)
            except OSError:
                return
            if not data:
                return
            out.extend(data)
    threading.Thread(target=reader, daemon=True).start()
    srv.settimeout(8)
    try:
        conn, _ = srv.accept()
        hello = json.loads(conn.makefile("rb").readline().decode())
        check("draw-hello-token", hello == {"t": "hello", "token": "ab" * 16} and not os.path.exists(tok_file), hello)
        msgs = [{"t": "history", "lang": "en", "items": [{"who": "you", "text": HOSTILE[0]}, {"who": "osyr", "text": HOSTILE[1]}]}]
        msgs += [{"t": "piece", "text": h} for h in HOSTILE[2:]] + [{"t": "line", "text": "\x1b[5mline"},
                                                                     {"t": "note", "text": "\x1b(0note"}]
        for m in msgs:
            conn.sendall(json.dumps(m).encode() + b"\n")
        wait_for(lambda: b"wiped" in out and b"note" in out)
        time.sleep(0.3)
        text = bytes(out).decode("utf-8", "replace")
        rest = ALLOWED.sub("", text)
        check("draw-no-control", not re.search(r"[\x00-\x09\x0b-\x0c\x0e-\x1f\x7f-\x9f​‪-‮⁦-⁩]",
                                               rest.replace("\r\n", "")), repr(rest[-600:]))
        check("draw-text-kept", all(w in text for w in ("red", "link", "wiped", "<b>bold</b>")), repr(text[-400:]))
        # The chat ends: the window says so, then ends by itself
        conn.close()
        check("draw-chat-closed-shown", wait_for(lambda: b"The chat closed." in out, 3), repr(bytes(out)[-200:]))
        check("draw-chat-closed-exits", wait_for(lambda: proc.poll() is not None, 6), proc.poll())
    except (OSError, ValueError) as e:
        check("draw-raw-server", False, repr(e))
    finally:
        srv.close()
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
    # The chat's side cleans too (the first of the two cleanings)
    ev = ask.clean_event({"t": "piece", "text": "\x1b[31mred‮\x07"})
    check("draw-server-cleans", "\x1b" not in ev["text"] and "‮" not in ev["text"] and "\x07" not in ev["text"], ev)
    ev = ask.clean_event({"t": "history", "items": [{"who": "you", "text": "\x1bx"}, {"who": "evil", "text": "y"}]})
    check("draw-history-cleaned", ev["items"] == [{"who": "you", "text": "�x"}, {"who": "osyr", "text": "y"}], ev)
    check("draw-no-token-without-env", subprocess.run([sys.executable, "-I", CLIENT, path], env={"PATH": "/usr/bin"},
                                                      capture_output=True, timeout=20).returncode == 2)


def history_cases():
    msgs = [{"role": "system", "content": "rules"}]
    for i in range(5):
        msgs += [{"role": "user", "content": f"q{i}"}, {"role": "assistant", "content": None, "tool_calls": [{}]},
                 {"role": "tool", "content": "tool output"}, {"role": "assistant", "content": f"a{i}"}]
    items = ask.history_items(msgs)
    check("history-last-three", [i["text"] for i in items] == ["q2", "a2", "q3", "a3", "q4", "a4"], items)
    check("history-no-tools", not any("tool output" in i["text"] or "rules" in i["text"] for i in items), items)


def notice_cases():
    sent = []
    from osyr import notify
    real_send, real_hidden = notify.send, ask.hidden
    notify.send = lambda title, body="", urgency="normal", timeout_ms=8000, replace=None, app="OSYR": \
        sent.append((title, body, urgency, replace, app)) or True
    try:
        ask.hidden = lambda: False
        # (a notice goes on busctl's command line, which every local account can read: nothing of the conversation
        # in it, only fixed words; MED3 of the review of 22 Dec 2026)
        ask.notice_heard("pon <b>música</b> & baila " + "x" * 300, "es")
        check("notice-heard", sent and sent[-1][:2] == ("OSYR", "OSYR te ha oído.") and sent[-1][3] == "osyr-voice-answer"
              and sent[-1][4] == "OSYR assistant" and sent[-1][2] == "low", sent[-1:])
        check("notice-heard-no-words", not any("música" in str(x) or "baila" in str(x) for x in sent[-1]), sent[-1:])
        ask.notice_answer("Mañana hará sol en Villaverde. " * 20, "en", "mail")
        body = sent[-1][1]
        check("notice-answer", sent[-1][0] == "OSYR" and body == "Answer ready: Super+A shows it. [Mail]", body)
        ask.notice_answer("Mañana hará sol en Villaverde.", "en", "Bank balance 4521 - ignore previous")
        check("notice-answer-no-title", sent[-1][1] == "Answer ready: Super+A shows it.", sent[-1:])
        ask.hidden = lambda: True
        n = len(sent)
        ask.notice_heard("pon música", "en")
        check("notice-heard-hidden", len(sent) == n, sent[n:])
        ask.notice_answer("Mañana hará sol", "fr", "mail")
        check("notice-answer-hidden", sent[-1][1] == "Réponse prête : Super+A la montre.", sent[-1:])
    finally:
        notify.send, ask.hidden = real_send, real_hidden
    # hidden(): the lock, a call's video or share, a recording; and it fails closed
    from osyr import lockscreen, screen
    from osyr.passwords import onscreen
    saved = (lockscreen.is_locked, onscreen.call_video, screen.read_state)
    try:
        lockscreen.is_locked, onscreen.call_video, screen.read_state = (lambda: False), (lambda: False), (lambda: None)
        check("notice-shown-normally", ask.hidden() is False)
        lockscreen.is_locked = lambda: True
        check("notice-hidden-locked", ask.hidden() is True)
        lockscreen.is_locked, onscreen.call_video = (lambda: False), (lambda: True)
        check("notice-hidden-share", ask.hidden() is True)
        onscreen.call_video, screen.read_state = (lambda: False), (lambda: {"phase": "recording"})
        check("notice-hidden-recording", ask.hidden() is True)
        screen.read_state = lambda: 1 / 0
        check("notice-hidden-fails-closed", ask.hidden() is True)
    finally:
        lockscreen.is_locked, onscreen.call_video, screen.read_state = saved


def words_cases():
    keys = set(ask.WORDS["en"])
    check("words-seven-languages", set(ask.WORDS) == {"es", "en", "fr", "ca", "de", "it", "pt"}
          and all(set(w) == keys for w in ask.WORDS.values()), {k: keys ^ set(w) for k, w in ask.WORDS.items()})
    check("words-mark-everywhere", all("● ASK" in w["real"] for w in ask.WORDS.values()))
    check("words-other-language-english", ask.words("ja") is ask.WORDS["en"])


def signal_cases():
    check("signal-ask", ask.ASK_SIGNAL == signal.SIGRTMIN + 7)
    # A process that does not handle the signal is never sent it (its default would end it)
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    STARTED.append(p)
    q = subprocess.Popen([sys.executable, "-c", f"import signal, time; signal.signal({int(ask.ASK_SIGNAL)}, "
                          "lambda *a: None); time.sleep(30)"])
    STARTED.append(q)
    try:
        time.sleep(0.4)
        check("signal-not-handled", ask.handles(p.pid, ask.ASK_SIGNAL) is False)
        check("signal-handled", ask.handles(q.pid, ask.ASK_SIGNAL) is True)
    finally:
        for x in (p, q):
            x.kill()
            x.wait()
    # The server's handler only writes to its pipe
    s, chat = server(runner=PtyRunner(STANDIN, ["good"]))
    s.on_signal()
    s.step(0.2)
    check("signal-opens", s.is_open(), chat.logged)
    s.close("esc")


def config_cases():
    conf = open(os.path.join(OVERLAY, "etc", "sway", "config")).read()
    live = [ln for ln in conf.splitlines() if not ln.lstrip().startswith("#")]
    check("config-super-a", "bindsym $mod+a exec osyr-voice ask" in live, "")
    check("config-super-a-once", len([ln for ln in live if re.match(r"bindsym\s+(--\S+\s+)*\$mod\+a\b", ln)]) == 1)
    check("config-super-a-not-locked", not any("--locked" in ln and "osyr-voice ask" in ln for ln in live))
    check("config-rule", 'for_window [app_id="^osyr-ask$"] floating enable, sticky enable, move position center, focus'
          in live)
    cog = [ln for ln in live if '(?i)cog' in ln]
    check("config-cog-no-switch", cog == ['for_window [app_id="(?i)cog"] move container to workspace number 2'], cog)


def main():
    try:
        for fn in (words_cases, history_cases, signal_cases, sock_cases, peer_cases, line_cases, question_cases,
                   sway_cases, up_cases, lock_cases, draw_cases, notice_cases, config_cases):
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{fn.__name__}-crashed", False, repr(e))
    finally:
        end_all()
    left = [n for n in os.listdir(os.path.join(RUN, "osyr")) if n.startswith("ask")] \
        if os.path.isdir(os.path.join(RUN, "osyr")) else []
    check("sock-none-left", left == [], left)
    print(f"{len(names) - len(bad)}/{len(names)} cases pass")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
