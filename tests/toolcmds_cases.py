#!/usr/bin/env python3
"""OSYR — the commands the model is shown (the `osyr` tool's description in osyr-chat) against the commands that
exist (the parser of `osyr`).

Usage: tests/toolcmds_cases.py     prints the cases that fail; exit code 1 if any. No model, no root.

Why (18 Dec 2026, exam 6): `osyr ai temperature` (v0.59.0) was in no text the model gets, so both models failed all 180
conversations of its three families, and `call mailring hours off` was missing the same way. The tool description
says "Use ONLY these commands" and the system text says that what is not among them "OSYR cannot do yet", so a command
that exists and is not listed does not exist for the model. This walks every command the parser registers and
requires that it is either in the description or in HIDDEN below with the reason it is left out. Also the other way:
a command named in the description that the parser does not know (a stale line) fails.
"""
import argparse
import importlib.machinery
import importlib.util
import os
import re
import sys
import tempfile

import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
TMP = tempfile.mkdtemp(prefix="osyr-toolcmds-")
os.environ.update(HOME=TMP, XDG_RUNTIME_DIR=TMP, XDG_CONFIG_HOME=os.path.join(TMP, "c"), XDG_STATE_HOME=os.path.join(TMP, "s"),
                  OSYR_LIB=LIB, OSYR_APP_TOOLS="each", OSYR_WRITE="1")   # (write tools on: 'files undo' is listed)
sys.path.insert(0, LIB)
sys.path.insert(0, HERE)
from osyr import cli  # noqa: E402

bad = []
names = []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


# Commands that exist and are deliberately NOT in the description (a leading part of the words covers every command
# under it). A line costs fixed-prompt tokens and the prompt is over its limit already (ACCESSIBILITY-PLAN.md), so
# what is here is what the model should not run, or what it reaches by another way. A command without evidence that
# a person asks the assistant for it goes here too, until a bench family says otherwise.
HIDDEN = {
    # (22 Dec 2026) open or move a program to a desktop, and where it is: reached through `app --help` and the hints of
    # 'app run' and 'app list' for now; whether the description names them is the owner's decision (the model is
    # fine-tuned on this description): the proposed line is in the commit that added them
    ("app", "move"): "pending the decision to add it to the description (the fine-tuned model's prompt); app --help and hints name it",
    ("app", "where"): "pending the decision to add it to the description (the fine-tuned model's prompt); app --help and hints name it",
    # the person's own secrets and accounts: the description tells the model to hand the command over
    ("passwords", "unlock"): "the master password is typed by the person (the description: add, unlock are the user's)",
    ("passwords", "add"): "a password typed by the person",
    ("passwords", "copy"): "a password is never shown to the model",
    ("passwords", "delete"): "the person's vault, in a terminal",
    ("passwords", "fill"): "the browser's sign-in form: the person confirms with a key",
    ("passwords", "import"): "the person's vault, in a terminal",
    ("passwords", "export"): "the person's vault, in a terminal",
    ("passwords", "change-master"): "the master password is the person's",
    ("passwords", "forget-fills"): "a detail of the browser's fill",
    ("passwords", "certificate", "import"): "a personal certificate's file and password: the person's, in a terminal (USER_ONLY)",
    ("passwords", "certificate", "list"): "the person's certificates: in a terminal (USER_ONLY)",
    ("passwords", "certificate", "remove"): "the person's certificates: in a terminal (USER_ONLY)",
    ("people", "remove"): "the description names it: the people's own, tell them the command",
    ("people", "admin"): "the description names it: the people's own",
    ("people", "password"): "the description names it: the people's own",
    ("people", "recovery"): "the description names it: the people's own",
    ("sync",): "the person's own server, 'yours to run, in a terminal' (keys and devices)",
    ("ai", "add"): "provider keys: the user types /pair (the description says so)",
    ("ai", "pair"): "provider keys: the user types /pair",
    ("ai", "remove"): "deletes a provider and its key: the person's",
    ("ai", "second"): "the provider hard tasks go to: the person's choice, with /pair",
    ("ai", "local", "get"): "downloads a model (disk, time): the user types /model (the description says so)",
    ("ai", "local", "use"): "the user types /model",
    ("ai", "local", "remove"): "the user types /model",
    ("ai", "gpu"): "measures and switches the engine: asked of the person in the chat's own flow, no family asks it",
    ("ai", "look"): "the `look` tool is the model's way to see the screen",
    ("update",): "/update and /install are the user's: the system text says so",
    ("sys", "sudo"): "how often administrator commands ask for the password: the person's",
    ("sys", "power", "apply"): "a step the system runs by itself",
    ("sys", "status"): "what needs attention (the factory password) is shown to the person at login",
    ("a11y", "apply"): "a step the session runs at start",
    ("backup", "key"): "the recovery phrase is the user's own: named in the description as the thing to tell them (osyr backup key show)",
    ("passwords", "show"): "a password is never shown to the model: named in the description as the user's own",
    ("people", "add"): "named in the description as the user's own (osyr people add <name>): the model hands the command over",
    ("sys", "fix"): "the one fix `sys diagnose` proposes: the description says to run only that (the hint carries the words)",
    ("call", "account"): "a SIP account is the user's, set up in a terminal (call account add is refused to the model)",
    ("call", "camera", "on"): "only the user turns a camera on (USER_ONLY); the description says to explain how",
    ("call", "mailring", "on"): "the user's own: ringing more is USER_ONLY; the description names it as the command to tell them",
    ("call", "mailring", "always"): "the user's own (ringing more is USER_ONLY); the description names it",
    ("call", "mylink", "name"): "a setting of the user's personal link; no family asks it",
    ("call", "mylink", "hours"): "a setting of the user's personal link; no family asks it",
    ("call", "listen"): "the call service's own step, not a request a person makes",
    ("call", "window"): "opens the call window: the system opens it",
    ("call", "say-code"): "the verification emoji are read aloud to the user by the window; the model never needs them",
    # reached through a tool or a command of their own
    ("clipboard", "history"): "the `clipboard` tool has history_list|show|paste",
    ("memory", "add"): "the `remember` tool does it",
    ("meeting", "process"): "runs in the background after `meeting stop`",
    ("meeting", "pause"): "stops making the notes for now (a background job): the person's call, no family asks it",
    ("files", "index", "folders"): "settings of the index, no family asks them; `doc` has them",
    ("files", "index", "add"): "settings of the index; `doc` has them",
    ("files", "index", "remove"): "settings of the index; `doc` has them",
    ("files", "index", "run"): "the timer runs it",
    # settings and rare commands, reached with `doc <words>` or `<command> --help` (no bench family asks for them)
    ("audio", "voice", "detect"): "reached with `doc voice` (help.md)",
    ("audio", "voice", "interrupt"): "reached with `doc voice` (help.md)",
    ("audio", "voice", "listen"): "no longer a choice since v0.63.0",
    ("box", "status"): "`box list` says it",
    ("box", "upgrade"): "after an OSYR upgrade, with its own message",
    ("box", "shell"): "the person's own: a shell in the box, in a terminal (USER_ONLY; the assistant learns of it only "
                      "from the refusal's hint)",
    ("box", "term"): "the person's own: a terminal in the box (USER_ONLY; told only by the refusal's hint)",
    ("box", "camera"): "the person's own: the camera into the box (USER_ONLY; told only by the refusal's hint)",
    ("box", "microphone"): "the person's own: the microphone into the box (USER_ONLY; told only by the refusal's hint)",
    ("box", "repair-home"): "the person's own repair (files a box program took away from them), by decision not in the "
                            "description; its own error messages name it",
    ("box", "convert"): "a document conversion: `doc` and the documents tools",
    ("print", "default"): "a setting of the person's printers",
    ("security", "list"): "the table of checks, behind `security status`",
    ("translate", "list"): "the languages are in the description (--to en|es|ca|fr|de|it|pt)",
    ("translate", "get"): "downloads models (disk, network): the command's own hint says it when one is missing",
    ("translate", "remove"): "deletes models: the person's",
}


def subs(p):
    for a in p._actions:
        if isinstance(a, argparse._SubParsersAction):
            return a
    return None


def leaves(p, path=()):
    a = subs(p)
    if a is None:
        yield path
        return
    hidden = {c.dest for c in a._choices_actions if cli._hidden_step(c.help)}
    for name, sp in a.choices.items():
        if name not in hidden:
            yield from leaves(sp, path + (name,))


loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "bin", "osyr-chat"))
chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
loader.exec_module(chat)
text = next(t for t in chat.TOOLS if t["function"]["name"] == "osyr")["function"]["description"]
parser = cli.build_parser()
check("the-description-is-read", len(text) > 3000 and "net wifi scan" in text, len(text))


POSITION = r"(?:^|[|(]|- )\s*"    # a command stands at the start of a line, after "| ", "(" or "- ", not in prose


def listed(words):
    """Is this command in the description: at a command position, its words in order, the last one possibly among
    alternatives ('net wifi scan|disconnect', 'files index [pause|resume]'). A word met in prose ("record a meeting or
    call", "back to the previous version") does not count."""
    word = POSITION if len(words) > 0 else ""
    if len(words) == 1:
        return re.search(word + re.escape(words[0]) + r"(?![\w-])", text, re.M) is not None
    head = r"\s+".join(re.escape(w) for w in words[:-1])
    return re.search(word + head + r"\s+[\[(]?(?:[\w-]+\]?(?: \[?[A-Z]\]?)?\|)*" + re.escape(words[-1]) + r"(?![\w-])", text, re.M) is not None


def hidden_by(words):
    return next((k for k in HIDDEN if tuple(words[:len(k)]) == k), None)




def call_and_share_leaves():
    """`osyr call` and `osyr share` take their words as plain arguments (call/cli.py ACTIONS, groupcli.SUBS, the
    mailring usage line, the words of the call command's own help), so the parser sees one leaf each. Read here from
    those structures, so a new action shows up."""
    from osyr.call import cli as call_cli, groupcli, mailringcli
    out = [("call", a) for a in call_cli.ACTIONS]
    out += [("call", "group", sub) for sub in groupcli.SUBS]
    out += [("call", "mailring", w) for w in re.findall(r"\b(on|off|status|hours|mute|always)\b", mailringcli.USAGE)]
    helptext = next(c.help for c in subs(parser)._choices_actions if c.dest == "call")
    for head, alts in re.findall(r"\b(account|card|mylink|camera|share|mailring) \[?([a-z]+(?:\|[a-z]+)*)\]?", helptext):
        out += [("call", head, a) for a in alts.split("|")]
    out += [("share", "receive"), ("share", "stop")]
    return sorted(set(out))


every = [lf for lf in leaves(parser) if lf] + call_and_share_leaves()
check("the-parser-has-many-commands", len(every) > 150, len(every))
used = set()
for lf in every:
    h = hidden_by(lf)
    if h:
        used.add(h)
    name = " ".join(lf)
    if h:
        check(f"hidden-is-not-also-listed: {name}", not listed(list(lf)), f"'{name}' is in the description and in HIDDEN {h}: take it out of one")
    else:
        check(f"listed: {name}", listed(list(lf)), f"osyr {name} exists and the model is not shown it: add it to the osyr tool's "
                                                    "description in osyr-chat, or to HIDDEN here with the reason")
for k in HIDDEN:
    check(f"hidden-entry-still-exists: {' '.join(k)}", k in used, "no registered command starts with these words: remove the entry")

# the other way: a command the description names that the parser does not know (stale text)
TOK = r"[a-z0-9-]+(?:\|[a-z0-9-]+)*"
stale, seen = [], 0


def walk(p, rest, path):
    global seen
    a = subs(p)
    if a is None:
        return
    m = re.match(r"\s+(" + TOK + r")(?![\w<\[(])", rest)
    if not m:
        return
    for alt in m.group(1).split("|"):
        seen += 1
        if alt not in a.choices:
            stale.append(" ".join(path + [alt]))
            continue
        walk(a.choices[alt], rest[m.end():], path + [alt])


top = subs(parser).choices
for m in re.finditer(r"(?:^|[|:\-(] ?)\s*(" + "|".join(sorted(top, key=len, reverse=True)) + r")(?=\s)", text, re.M):
    walk(top[m.group(1)], text[m.end():], [m.group(1)])
check("the-stale-walk-looked-at-commands", seen > 100, seen)
check("no-stale-command-in-the-description", not stale, stale)

# the cases that failed in exam 6
check("ai-temperature-is-listed", listed(["ai", "temperature"]), "")
check("quiet-hours-off-is-told", "hours off" in text and "stops the ring altogether" in text, "")

print(f"{len(names) - len(bad)}/{len(names)} cases pass")
sys.exit(1 if bad else 0)
