#!/usr/bin/env python3
"""OSYR — a chat command typed at a question for a yes or no (osyr-chat: slash_answer, ask, ask_yes).

Usage: tests/consent_slash_cases.py     prints the cases that fail; exit code 1 if any.
Real failure, 21 Dec 2026: the person typed "/talk off" while the question for a command was on the screen. It was taken as
the ANSWER (USER_DECLINED with user_said "/talk off" and the hint "They wrote what to do instead: follow it"), so the model was
told to follow "/talk off" as an instruction, and the chat command itself did not run. Now: a no (nothing runs without a yes),
the chat command goes where a line typed during a turn goes (on_typed_line), and the model reads only that the person declined.
"""
import builtins
import contextlib
import importlib.machinery as m
import importlib.util as u
import io
import os
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
home = tempfile.mkdtemp(prefix="osyr-consent-")
for var in ("NOTES_DIR", "FALKEN_APPS", "WAYLAND_DISPLAY", "OSYR_SANDBOX", "XDG_DATA_HOME", "XDG_STATE_HOME",
            "XDG_CONFIG_HOME", "OSYR_CHAT_SESSION"):
    os.environ.pop(var, None)
os.environ.update(HOME=home, XDG_RUNTIME_DIR=home)
sys.path.insert(0, os.path.join(OVERLAY, "lib", "osyr"))
loader = m.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "bin", "osyr-chat"))
chat = u.module_from_spec(u.spec_from_loader("osyr_chat", loader))
loader.exec_module(chat)
FAILED = []


def check(name, ok, detail=""):
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


typed = []
chat.on_typed_line = lambda line: typed.append(line)
real_input = builtins.input


def reply(text, fn, *args):
    builtins.input = lambda prompt="": text
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return fn(*args)
    finally:
        builtins.input = real_input


for said in ("/talk off", "/talk", "/clear", "/report", "/update undo", "/new"):
    typed.clear()
    check(f"ask-{said}-is-a-no-without-words", reply(said, chat.ask, "Run 'ls'?") == ("no", ""))
    check(f"ask-{said}-goes-to-the-chat", typed == [said], typed)
    typed.clear()
    check(f"ask-always-{said}", reply(said, chat.ask, "Run 'ls'?", {"x": 1}) == ("no", "") and typed == [said], typed)
    typed.clear()
    check(f"ask_yes-{said}-is-a-no", reply(said, chat.ask_yes, "Go ahead?") is False and typed == [said], typed)
# the model's result: only that the person declined
res = chat.declined("this command", "")
check("declined-has-no-user-said", "user_said" not in res["data"] and "follow it" not in res["hint"]
      and res["hint"] == "The user did not allow this command. Do not try it again; tell them it was not done.", res)
# /stop at a question is a no, and nothing is queued or said
typed.clear()
check("stop-is-a-no", reply("/stop", chat.ask, "Run 'ls'?") == ("no", "") and typed == [])
typed.clear()
check("stop-ask-yes", reply("/stop", chat.ask_yes, "Go ahead?") is False and typed == [])
# what is not a chat command stays as it was
for said, want in (("y", ("yes", "")), ("yes", ("yes", "")), ("n", ("no", "")), ("", ("no", "")),
                   ("use cat instead", ("no", "use cat instead")), ("/home/ana/notes.txt instead", ("no", "/home/ana/notes.txt instead")),
                   ("/ ", ("no", "/")), ("//", ("no", "//")), ("/1", ("no", "/1"))):
    typed.clear()
    check(f"plain-{said!r}", reply(said, chat.ask, "Run 'ls'?") == want and typed == [], (reply(said, chat.ask, "x"), typed))
typed.clear()
check("ask_yes-yes", reply("y", chat.ask_yes, "Go ahead?") is True and reply("nope", chat.ask_yes, "Go ahead?") is False
      and typed == [])

# --- Turning on Firefox for the assistant by the person's own yes (docs/OTHER-BROWSER-PHASE-B.md 10.1) ---
from osyr import falkencli  # noqa: E402
L = falkencli.browser_module("browser_link")
conf = os.path.join(tempfile.mkdtemp(prefix="osyr-engq-"), "a", "engine.conf")
L.ENGINE_CONF = conf
chat.can_ask = lambda: True
asked = []


class Sess:
    tainted = False


def engine(words, answer, sess):
    asked.clear()

    def fake_input(prompt=""):
        asked.append(prompt)
        return answer
    builtins.input = fake_input
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return chat.engine_request(["browser", "engine", *words], sess)
    finally:
        builtins.input = real_input


s1 = Sess()
r = engine(["firefox", "on"], "y", s1)
check("engine-yes-turns-it-on", r["ok"] and L.firefox_on() is True and "Firefox window you looked at last" in r["say"], r)
check("engine-question-is-the-fixed-text", len(asked) == 1 and falkencli.ENGINE_QUESTION.split("\n")[1] in asked[0]
      and "stays on until you run: osyr browser engine firefox off" in asked[0] and "accounts you are signed in to" in asked[0],
      asked)
r = engine(["firefox", "on"], "y", s1)
check("engine-already-on-asks-nothing", r["ok"] and asked == [], (r, asked))
r = engine(["firefox", "off"], "", s1)
check("engine-off-asks-nothing", r["ok"] and L.firefox_on() is False and asked == [], (r, asked))
s2 = Sess()
for said in ("n", "", "nope", "use it later", "/talk off", "/stop"):
    typed.clear()
    r = engine(["firefox", "on"], said, Sess())
    check(f"engine-{said!r}-is-a-no", r["code"] == "USER_DECLINED" and L.firefox_on() is False and "user_said" not in r["data"],
          r)
r = engine(["firefox", "on"], "n", s2)
check("engine-no-is-told-not-to-ask-again", r["code"] == "USER_DECLINED" and "Do not ask again in this conversation" in r["hint"]
      and "stays off" in r["hint"], r)
r = engine(["firefox", "on"], "y", s2)
check("engine-after-a-no-no-second-question", r["code"] == "USER_DECLINED" and asked == [] and L.firefox_on() is False, (r, asked))
s3 = Sess()
s3.tainted = True
chat.AGENT.heard = False
r = engine(["firefox", "on"], "y", s3)
check("engine-not-in-a-turn-that-read-outside", r["code"] == "ENGINE_NOT_FROM_OUTSIDE" and asked == [] and not L.firefox_on(), r)
chat.can_ask = lambda: False
r = engine(["firefox", "on"], "y", Sess())
check("engine-nobody-to-ask-stays-refused", r["code"] == "USER_ONLY" and asked == [] and not L.firefox_on()
      and r["hint"] == falkencli.ENGINE_USER_ONLY, r)
chat.can_ask = lambda: True
for bad in (["firefox"], ["firefox", "maybe"], ["cog", "on"], ["firefox", "on", "now"], ["--setting=firefox on"],
            ["firefox", "on", "--force"], ["on"]):
    r = engine(bad, "y", Sess())
    check(f"engine-{bad}-refused", r["code"] == "USER_ONLY" and r["hint"] == falkencli.ENGINE_FORM and asked == []
          and not L.firefox_on(), r)
r = engine(["Firefox ON"], "y", Sess())
check("engine-one-word-form-also", r["ok"] and L.firefox_on() is True, r)
engine(["firefox", "off"], "", Sess())
# the question's words never come from the model, a page or a tool result: the function takes no text but the words
# of the command, and shows only the fixed text
import inspect  # noqa: E402
check("engine-question-only-fixed", "ask_yes(falkencli.ENGINE_QUESTION)" in inspect.getsource(chat.engine_request))
print("FAILED: " + ", ".join(FAILED) if FAILED else "all cases pass")
sys.exit(1 if FAILED else 0)
