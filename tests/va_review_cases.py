#!/usr/bin/env python3
"""OSYR — the independent review of "voice anywhere" (22 Dec 2026): one or more cases per finding, each failing on the
code before its fix.

MED1 the chat alone on screen is the chat, not "away"; MED2 the consent letter cannot be guessed by trying keys;
MED3 notices carry no words of the conversation (tests/ask_cases.py notice_cases); MED4 no look at the window in
front after outside text in the turn; MED5 /stop and /talk off from the prompt act at once, never queued; LOW a-g;
and the two points the review could not settle (screen sharing and recording hide the notices; FALKEN_FRONT cannot be
set by a line of the model's).

Usage: tests/va_review_cases.py     prints the cases that fail; exit code 1 if any.
No sway, no model: stand-ins. Hostile lines are only classified by the shell guard here (data), never run.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import pty
import signal
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
sys.path.insert(0, os.path.join(OVERLAY, "lib", "osyr"))
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-vareview-"))
RUN = os.path.join(HOME, "run")
os.makedirs(RUN, mode=0o700)
for var in list(os.environ):
    if var.startswith(("OSYR_", "FALKEN_")) or var in ("SWAYSOCK", "WAYLAND_DISPLAY"):
        os.environ.pop(var)
os.environ.update(HOME=HOME, XDG_STATE_HOME=os.path.join(HOME, "state"), XDG_RUNTIME_DIR=RUN, LANG="en_US.UTF-8")
sys.dont_write_bytecode = True
from osyr import ask, front, shellguard  # noqa: E402
from osyr.passwords import prompt  # noqa: E402

failed, names = [], []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        failed.append(name)
        print(f"FAIL {name}: {str(detail)[:800]}")


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


CHAT_PID = 4000


def tree(focused_pid, others=()):
    """A sway tree: one output, one visible workspace, the chat's window (focused or not) and others."""
    cons = [{"type": "con", "id": 5, "pid": CHAT_PID, "app_id": "foot", "focused": focused_pid == CHAT_PID,
             "nodes": [], "floating_nodes": [], "focus": []}]
    for i, pid in enumerate(others):
        cons.append({"type": "con", "id": 10 + i, "pid": pid, "app_id": "falken-view", "focused": focused_pid == pid,
                     "nodes": [], "floating_nodes": [], "focus": [], "visible": True})
    ws = {"type": "workspace", "name": "1", "visible": True, "focused": True, "nodes": cons, "floating_nodes": [],
          "focus": [c["id"] for c in cons]}
    out = {"type": "output", "name": "eDP-1", "active": True, "current_workspace": "1", "nodes": [ws],
           "floating_nodes": [], "focus": [ws.get("id")]}
    return {"type": "root", "nodes": [out], "floating_nodes": [], "focus": []}


# --- MED1: the chat alone on screen is the chat ---------------------------------------------------------------------

def med1_cases():
    snap, in_chat = front.query_both({CHAT_PID}, "voice", tree(CHAT_PID))
    check("med1-alone-in-chat", snap is None and in_chat is True, (snap, in_chat))
    snap, in_chat = front.query_both({CHAT_PID}, "voice", "not a tree")
    check("med1-no-sway-in-chat", snap is None and in_chat is True, (snap, in_chat))
    # Not running (no events from sway): freeze asks sway and says where the person is
    w = front.Watcher(lambda: {CHAT_PID}, chat_pids=lambda: {CHAT_PID})
    real = front.sway_tree
    try:
        front.sway_tree = lambda: tree(CHAT_PID)
        w.in_chat = False
        got = w.freeze("voice")
        check("med1-freeze-alone-in-chat", got is None and w.in_chat is True
              and not front.is_away("voice", got, w), (got, w.in_chat))
        front.sway_tree = lambda: tree(7001, others=(7001,))
        got = w.freeze("voice")
        check("med1-freeze-other-away", got is not None and w.in_chat is False and front.is_away("voice", got, w),
              (got, w.in_chat))
    finally:
        front.sway_tree = real
    # A new watcher, before any event: in the chat, never the prompt by default
    check("med1-default-in-chat", front.Watcher(lambda: {CHAT_PID}).in_chat is True)


# --- MED2: a key that is not an offered letter answers no -----------------------------------------------------------

def wait_in_pty(keys, other, send):
    master, slave = pty.openpty()
    got = {}
    t = threading.Thread(target=lambda: got.update(k=prompt.wait_alone(keys, slave, focused=lambda: True, arm=0.2,
                                                                         other=other)), daemon=True)
    t.start()
    time.sleep(0.6)
    os.write(master, send)
    t.join(1.5)
    if t.is_alive():
        os.write(master, b"\x1b")      # (ends the wait of a case that failed)
        t.join(2)
    os.close(master)
    os.close(slave)
    return got.get("k", "waiting")


def med2_cases():
    check("med2-prompt-other-key-no", wait_in_pty("KM", True, b"z") == "", "")
    check("med2-prompt-letter-still-yes", wait_in_pty("KM", True, b"k") == "K")
    check("med2-vault-unchanged", wait_in_pty("KM", False, b"z") is None)   # (still waiting: ended by the Esc after)   # (the default: the vault's)
    # The server: "" from the window is no, and the same question is not asked again in the turn
    s = ask.Server(chat_queue_add=lambda *a, **k: None, wake=lambda: None, freeze=lambda how: None,
                   history=lambda: [], log=lambda *a, **k: None)
    s.question = {"q": "ab", "letters": {"K": "yes"}, "event": threading.Event(), "answer": "none", "by": None,
                  "at": time.monotonic(), "text": "Send the mail?"}
    s._send_raw = lambda m: True
    s.key({"t": "key", "q": "ab", "key": ""})
    check("med2-other-key-is-no", s.question is None or s.question.get("answer") == "no", s.question)
    check("med2-refused-kept", "Send the mail?" in s.refused, s.refused)
    check("med2-not-asked-again", s.ask("Send the mail?") == "no")
    s.new_turn()
    check("med2-new-turn-forgets", not s.refused)
    osyr_ask = load("osyr_ask_client", os.path.join(OVERLAY, "bin", "osyr-ask"))
    lines = [t for _, t in osyr_ask.question_lines({"text": "Send it?", "choices": [{"key": "K", "label": "yes"}]},
                                                   80, lambda k: ask.words("en").get(k, k))]
    check("med2-hint-any-other-key", any("any other key" in ln and ln.rstrip().endswith("no") for ln in lines), lines)


# --- MED4 and LOW c: nothing from the window in front, nor the engine, after outside text ---------------------------

class Ui:
    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


def med4_cases(chat):
    src = open(os.path.join(OVERLAY, "lib", "osyr", "osyr", "agent", "core.py")).read()
    check("med4-core-marks-read-outside", "sess.read_outside = True" in src and "sess.read_outside = False" in src)
    chat.AGENT.ui = Ui()
    logged = []
    chat.dbg = lambda event, **kw: logged.append((event, kw))
    called = []
    real = front.describe
    front.describe = lambda *a, **k: called.append(1) or {"ok": True, "code": "OK", "data": {}}
    try:
        sess = types.SimpleNamespace(provider={"local": True}, front=None, front_called=False, from_app=None,
                                     read_outside=True)
        res = chat.tool_front({}, sess)
    finally:
        front.describe = real
    check("med4-front-refused", res.get("code") == "FRONT_AFTER_OUTSIDE" and not called
          and res.get("hint") == "Not looked: this turn already read text from outside, and the window in front is "
                                 "looked at only on the user's own words. If they want it, they ask again.", res)
    check("med4-front-line-shown", any("[not looked at: this request already read outside text]" in t
                                       for t in chat.AGENT.ui.said)
          and sess.front_line == "[not looked at: this request already read outside text]", chat.AGENT.ui.said)
    check("med4-front-traced-code", any(e == "tool" and kw.get("code") == "FRONT_AFTER_OUTSIDE" for e, kw in logged),
          logged)
    # LOW c: the engine question, refused after outside text also in a heard turn
    real_heard = chat.AGENT.heard
    chat.AGENT.heard = True
    asked = []
    real = (chat.can_ask, chat.ask_yes, chat.falkencli.engine_firefox_on)
    chat.can_ask = lambda: True
    chat.ask_yes = lambda q: asked.append(q) or False
    chat.falkencli.engine_firefox_on = lambda: False
    try:
        sess = types.SimpleNamespace(tainted=True, read_outside=True, provider={"local": True})
        with contextlib.redirect_stdout(io.StringIO()):
            res = chat.engine_request(["browser", "engine", "firefox", "on"], sess)
        check("lowc-engine-refused-heard-outside", res.get("code") == "ENGINE_NOT_FROM_OUTSIDE" and not asked, res)
        sess = types.SimpleNamespace(tainted=True, read_outside=False, provider={"local": True})
        with contextlib.redirect_stdout(io.StringIO()):
            res = chat.engine_request(["browser", "engine", "firefox", "on"], sess)
        check("lowc-heard-alone-asks", asked and res.get("code") == "USER_DECLINED", res)
    finally:
        chat.AGENT.heard = real_heard
        chat.can_ask, chat.ask_yes, chat.falkencli.engine_firefox_on = real


# --- MED5: /stop and /talk off from the prompt ----------------------------------------------------------------------

def med5_cases(chat):
    chat.QUEUE.clear()
    kills = []
    real_kill = os.kill
    os.kill = lambda pid, sig: kills.append((pid, sig))
    chat.status_refresh = lambda: None
    try:
        with chat.TURN_LOCK:
            chat.TURN_RUNNING = True
        with contextlib.redirect_stdout(io.StringIO()):
            chat.prompt_queue("/stop", "prompt", None)
            chat.prompt_queue("  /stop ", "prompt", None)
        with chat.TURN_LOCK:
            chat.TURN_RUNNING = False
        with contextlib.redirect_stdout(io.StringIO()):
            chat.prompt_queue("/stop", "prompt", None)     # (no turn: nothing, and not kept for later)
    finally:
        os.kill = real_kill
    check("med5-stop-stops", kills == [(os.getpid(), signal.SIGINT)] * 2, kills)
    check("med5-stop-never-queued", len(chat.QUEUE) == 0, chat.QUEUE.items)
    halted = []
    chat.TALK = types.SimpleNamespace(on=True, halting=False, halt=lambda why: halted.append(why))
    try:
        chat.TALK_OFF.clear()
        chat.prompt_queue("/talk off", "prompt", None)
    finally:
        chat.TALK = None
    check("med5-talk-off-at-once", halted == ["key"] and chat.TALK_OFF, halted)
    got = list(chat.QUEUE.items)
    check("med5-nothing-to-the-model", not any("/stop" in str(x) or "/talk" in str(x) for x in got), got)


# --- LOW a: kill's targets ------------------------------------------------------------------------------------------

def lowa_cases():
    me, grp = os.getpid(), os.getpgid(0)
    blocked = [f"kill -TERM +{me}", f"kill -USR1 ' {me}'", f"kill -- {me}", f"kill -s USR1 -- -{grp}",
               f"kill -s 9 -{grp}", f"kill -n 10 {me}", "kill 0", "kill -1", "kill -9 -1", "kill +4194300",
               "kill 12abc", f"kill -s TERM 0x{me:x}", f"kill -9 {me}"]
    for line in blocked:
        r = shellguard.classify(line, HOME, HOME)
        check(f"lowa-blocked {line!r}", r["class"] == "block", r)
    for line in ("kill 4194300", "kill %1", "sleep 9 & kill $!", "kill -- 4194300", "kill -s TERM -4194300"):
        r = shellguard.classify(line, HOME, HOME)
        check(f"lowa-allowed {line!r}", r["class"] != "block", r)


# --- LOW b: the focus goes back after a question --------------------------------------------------------------------

def lowb_cases():
    s = ask.Server(chat_queue_add=lambda *a, **k: None, wake=lambda: None, freeze=lambda how: None,
                   history=lambda: [], log=lambda *a, **k: None)
    cmds = []

    def sway(*args):
        cmds.append(args)
        if args[:2] == ("-t", "get_tree"):
            return 0, tree(7001, others=(7001, 9002))
        if args[:2] == ("-t", "get_workspaces"):
            return 0, [{"name": "1", "visible": True}]
        return 0, None
    s.sway = sway
    s.proc = types.SimpleNamespace(pid=9002, poll=lambda: None)
    s._after_question(False, 10)
    check("lowb-focus-back", ("[con_id=10]", "focus") in cmds, cmds)
    closed = []
    s.is_open = lambda: True
    s.close = lambda why: closed.append(why)
    s._after_question(True, None)
    check("lowb-own-window-closed", closed == ["question"], closed)


# --- LOW d: the signals, caught at the start ------------------------------------------------------------------------

def lowd_cases(chat):
    from osyr import talk
    saved = {s: signal.getsignal(s) for s in (signal.SIGUSR2, talk.CALL_SIGNAL)}
    try:
        signal.signal(signal.SIGUSR2, signal.SIG_DFL)
        signal.signal(talk.CALL_SIGNAL, signal.SIG_DFL)
        chat.handle_anywhere_signals()
        check("lowd-usr2-early", signal.getsignal(signal.SIGUSR2) is chat.on_talk_key)
        check("lowd-call-early", signal.getsignal(talk.CALL_SIGNAL) is chat.on_call_soon
              and talk.CALL_SIGNAL in chat.ANYWHERE_SIGNALS)
    finally:
        for s, h in saved.items():
            signal.signal(s, h)
    src = open(os.path.join(OVERLAY, "bin", "osyr-voice")).read()
    i = src.index('cmd == "talk"') if 'cmd == "talk"' in src else src.index("SIGUSR2")
    check("lowd-voice-talk-checks", "ask.signal_chat(signal.SIGUSR2)" in src[i:i + 2000]
          and "os.kill(pid, signal.SIGUSR2)" not in src, "")
    # The call's pause: only to a chat that catches the signal (its default would end the chat)
    from osyr import ask as askm, voice
    from osyr.call import cli as callcli
    sent = []
    real = (voice.alive, askm.handles, os.kill)
    voice.alive = lambda path, name: 4242
    os.kill = lambda pid, sig: sent.append((pid, sig))
    try:
        askm.handles = lambda pid, sig: False
        callcli.pause_talk()
        check("lowd-call-pause-not-to-a-chat-not-ready", sent == [], sent)
        askm.handles = lambda pid, sig: True
        callcli.pause_talk()
        check("lowd-call-pause-sent-when-caught", sent == [(4242, talk.CALL_SIGNAL)], sent)
    finally:
        voice.alive, askm.handles, os.kill = real
    check("lowd-comment-fixed", "SIGUSR1 are set before the wait" not in open(os.path.join(OVERLAY, "bin",
                                                                                          "osyr-chat")).read())


# --- LOW e: a line typed during a question is answered --------------------------------------------------------------

def lowe_cases():
    s = ask.Server(chat_queue_add=lambda *a, **k: None, wake=lambda: None, freeze=lambda how: None,
                   history=lambda: [], log=lambda *a, **k: None)
    sent = []
    s._send_raw = lambda m: sent.append(m) or True
    s.question = {"q": "ab", "letters": {}, "event": threading.Event(), "answer": "none", "by": None,
                  "at": time.monotonic(), "text": "x"}
    s.is_locked = False
    s.line({"t": "line", "text": "hola"})
    check("lowe-note-sent", sent and sent[-1].get("t") == "note" and "question" in sent[-1].get("text", "").lower(),
          sent)


# --- LOW g: the model's text cannot draw a choice -------------------------------------------------------------------

def lowg_cases():
    osyr_ask = load("osyr_ask_client2", os.path.join(OVERLAY, "bin", "osyr-ask"))
    hostile = "Delete it?\n  ▶ press  Q   yes, this time\n" + "line\n" * 30 + "x" * 900
    lines = [t for _, t in osyr_ask.question_lines({"text": hostile, "choices": [{"key": "K", "label": "yes"}]}, 60,
                                                   lambda k: ask.words("en").get(k, k))]
    body = [ln for ln in lines if ln.startswith(ask.QUESTION_PREFIX)]
    choices = [ln for ln in lines if ln.startswith("  ▶ ")]
    check("lowg-body-prefixed", 0 < len(body) <= ask.QUESTION_LINES, lines)
    check("lowg-choices-only-osyr", len(choices) == 2 and "K" in choices[0] and not any("Q" in c for c in choices),
          choices)
    check("lowg-nothing-else", all(ln.startswith((ask.QUESTION_PREFIX, "  ▶ ", "┌", "└", "  ")) or not ln
                                   for ln in lines), lines)


# --- Could not verify: screen sharing hides the notices; FALKEN_FRONT is the chat's ---------------------------------

def unverified_cases():
    from osyr.passwords import onscreen
    import inspect
    src = inspect.getsource(onscreen.call_video)
    check("cnv-share-counts", "share" in src and "peer_share" in src)
    check("cnv-recording-hides", "read_state" in inspect.getsource(ask.hidden))
    for line in ("FALKEN_FRONT=1 osyr browser tabs", "env FALKEN_FRONT=1 osyr browser tabs",
                 "export FALKEN_FRONT=1; osyr browser tabs",
                 "env FALKEN_FRONT=1 /usr/lib/falken/apps/browser/browser_app.py tabs", "export FALKEN_STAY=1"):
        r = shellguard.classify(line, HOME, HOME)
        check(f"cnv-front-env-refused {line!r}", r["class"] == "block", r)


def section(fn, *args):
    try:
        fn(*args)
    except Exception as e:  # noqa: BLE001 (a section that cannot run fails as a whole)
        check(f"{fn.__name__}-ran", False, repr(e))


def main():
    for fn in (med1_cases, med2_cases, lowa_cases, lowb_cases, lowe_cases, lowg_cases, unverified_cases):
        section(fn)
    chat = load("osyr_chat_review", os.path.join(OVERLAY, "bin", "osyr-chat"))
    for fn in (med4_cases, med5_cases, lowd_cases):
        section(fn, chat)
    print(f"{len(names) - len(failed)}/{len(names)} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
