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

# --- `browser engine firefox on|off`: there is no such setting any more (docs/FIREFOX-MAIN-PLAN.md, stage 3) ---
# (the person's yes is now asked for each request and tab: tests/grant_cases.py)
from osyr import falkencli  # noqa: E402
asked = []


def fake_input(prompt=""):
    asked.append(prompt)
    return "y"


for words in (["firefox", "on"], ["firefox", "off"], ["firefox"], ["cog", "on"], ["--setting=firefox on"]):
    builtins.input = fake_input
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            r = chat.engine_request(["browser", "engine", *words], None)
    finally:
        builtins.input = real_input
    check(f"engine-{words}-changes-nothing-and-asks-nothing", r == {"ok": True, "code": "OK", "data": {},
          "say": falkencli.ENGINE_GONE} and asked == [], (r, asked))
print("FAILED: " + ", ".join(FAILED) if FAILED else "all cases pass")
sys.exit(1 if FAILED else 0)
