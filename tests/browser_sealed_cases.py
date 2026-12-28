#!/usr/bin/env python3
"""OSYR — the browser's tab bar changes nothing the model reads (the sealed training base, docs/BROWSER-PLAN.md
section 14).

Usage: tests/browser_sealed_cases.py [BASE]      BASE: the commit to compare with (default 89b1f2a2, before the bar)

The same fixed run is made with BASE's tree (taken with git archive into a temporary folder) and with this tree:
the chat's tools as the model gets them (every way of offering them: each, named, choose; names, descriptions,
parameters), the help of `osyr browser`, `osyr doc` (the topics, and the browser's topic), and a fixed list of
`osyr browser ...` commands (--json) against the stand-in browser (tests/doubles/browser_fake.py), with a made-up sway:
the browser's windows all on workspace 2 (as before the bar), then one on workspace 2 and the others in sway's
scratchpad (as with the bar), each window with its engine's pid. The two runs must give the same bytes, once the
temporary paths and process numbers are written alike, except the ONE deliberate difference listed in DELIBERATE:
the browser's topic of `osyr doc`, which reads the person's help (help.md), where the tab bar is described (help.md
changes with releases, as it did in v0.67.0). Runs on the build machine, no image needed.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = sys.argv[1] if len(sys.argv) > 1 else "89b1f2a2"
# What may differ, on purpose (said in docs/BROWSER-PLAN.md section 14): the help's text about the browser, and the
# shell guard's answer to the tab bar's own programs (a command no training example has: its own refusal, 20 Dec 2026)
# The list of osyr doc's topics may grow with the help: the other browser's section (docs/SECURITY.md 17) added one
# The shell guard's two deliberate answers among the neighbours (SECURITY.md 17b, 22 Dec 2026): exactly these lines,
# exactly these answers; every other neighbour answers as before
GUARD_CHANGED = {
    # (28 Dec 2026, FIREFOX-MAIN-PLAN.md ruling 5: a line never clears the marks that say it is the assistant's)
    "env -u OSYR_CHAT_SESSION ls": {"class": "block", "code": "USE_OSYR_TOOL", "hint": "Not run. Do what was asked "
                                    "with its own tool.", "reason": "a line never sets or clears the variables that "
                                    "say it is the assistant's"},
    "wtype -k p": {"class": "confirm", "code": None, "hint": None,
                   "reason": "it types or clicks into the windows on the screen as if it were you"},
    "swaymsg exec osyr-diag": {"class": "block", "code": "USE_OSYR_TOOL",
                               "hint": "Not run. Programs are started with the osyr tool (app run <name>), never "
                                       "through the desktop's own exec.",
                               "reason": "it asks the desktop to start a program, outside every check"},
}
DELIBERATE = {"doc web browser tabs", "guard tab bar", "doc topics"}
# The one line of the chat's command list that is not the browser's, added on purpose (21 Dec 2026, the screens'
# remembered layout: `screen layout show|forget`): taken out of this tree's tools before the comparison
OTHER_LINES = (# (22 Dec 2026, chat-guards, apps.py ALSO_CALLED: the agenda's use_ tool says "(calendar)" after "The user's agenda";
               # taken out in the 4 tool lists of the named and choose forms)
               " (calendar)",
               # (22 Dec 2026, sys-fix: `sys keyboard` joins the keyboard line, `bt reset` ends the bluetooth line of the osyr tool's command list)
               " | sys keyboard: list the keyboards | sys keyboard swap-alt-win on|off [<keyboard>]: swap the Alt and "
               "Windows keys of one keyboard (when it sends them the wrong way round)",
               " | bt reset: brings back a Bluetooth adapter that disappeared (it happens after sleep)",
               # (22 Dec 2026, power-limit: `sys power limit` sits in the osyr tool's command list, between `sys power` and `sys diagnose`)
               "sys power limit [<watts>|default]: shows the processor's sustained power limit and temperature (bare), or sets it (asked first; administrator only; applied at every start while plugged in; 'default' = the firmware's own); with no number given, show it and ask which | ",
               # (22 Dec 2026, the one microphone rule: `audio mic list|use` ends the audio line of the osyr tool's command list)
               " | audio mic list|use [headset|computer|auto]",
               # (23 Dec 2026, small-73 item 5: `audio voice engine` says what its words mean and what bare does)
               " (natural = human, fast = robotic; bare: which one is in use and why)",
               " | screen layout show|forget: the arrangement of the screens OSYR remembers",
               " | screen list|off|on <laptop|monitor|monitor 2> | screen move <desktop|all> <screen>: the screens by name; never all off",
               # (21 Dec 2026: the one line of the osyr tool's command list for turning on the other browser by OSYR's own
               # question; written as the JSON text has it, with the line end escaped)
               "\\n- browser engine firefox on: when the user asks you to use Firefox (OSYR asks them yes or no; after a no, do "
               "not ask again) | browser engine firefox off",
               # (22 Dec 2026: a program on the desktop the person names, and where each one is; the owner's decision)
               " [--desktop <n>] | app move <id|front> <desktop> | app where [<id>]: which desktop and screen")
# The one sentence added to the open capability's description (21 Dec 2026: "open gmail.com in Firefox" was opened in this
# browser and said to be done, and then "Firefox is not installed"): taken out of this tree's texts before the comparison,
# where it appears (the tools in every form, the help of `osyr browser`). Nothing else of the description may differ.
OTHER_SENTENCES = (". It opens in the browser; the user is asked before a page is read",
                   # (22 Dec 2026, "voice anywhere", docs/VOICE-ANYWHERE.md 7.3 item 2: the one sentence added at the end
                   # of the look tool's description, in both its variants)
                   " For 'this' or 'here' (the window in front), use front first.")
# The one tool added (22 Dec 2026, "voice anywhere", docs/VOICE-ANYWHERE.md 4.1 and 7.3 item 1): `front`, exactly this
# definition, taken out of this tree's tool lists (every form, first and later) before the comparison
FRONT_TOOL = {"type": "function", "function": {
    "name": "front",
    "description": ("Only when the user's words point at what they have in front of them ('this', 'this mail', "
                    "'this page', 'here', 'what I'm looking at'): what that window is and, when OSYR can read it, "
                    "what it says. Not for anything else: for their mail, notes or the web use those tools."),
    "parameters": {"type": "object", "properties": {}}}}
FRONT_PLACES = 3 * 2   # (each, named, choose) x (first, later)


def strip_front(doc):
    """Takes the `front` tool out of the parsed run's tool lists; how many lists had it exactly once, as defined."""
    n = 0
    for key, value in doc.items():
        if key.startswith("tools ") and isinstance(value, list):
            mine = [t for t in value if isinstance(t, dict) and (t.get("function") or {}).get("name") == "front"]
            if len(mine) == 1 and mine[0] == FRONT_TOOL:
                value.remove(mine[0])
                n += 1
    return n
# The one parameter added to the browser's open and tabs (22 Dec 2026, "voice anywhere", docs/VOICE-ANYWHERE.md 7.3 items
# 3 and 4: `screen`, the quiet mode's way to ask for the screen): taken out of this tree's tools (the tools in the
# forms that list parameters) and of the help of `osyr browser` before the comparison. Nothing else of them may differ.
SCREEN_PARAM = {"type": "boolean", "description": "true only when the user asks to see it on the screen"}
SCREEN_PLACES = 4 + 2   # (the "each" form, first and later: open and tabs) + (the help's two lines)


def strip_screen(doc):
    """Takes the `screen` parameter of the browser's open and tabs out of the parsed run (tools and help); how many
    places it was taken from."""
    n = 0
    for key, value in doc.items():
        if key.startswith("tools ") and isinstance(value, list):
            for tool in value:
                fn = tool.get("function") if isinstance(tool, dict) else None
                if not isinstance(fn, dict) or "browser" not in str(fn.get("name")):
                    continue
                props = (fn.get("parameters") or {}).get("properties")
                if isinstance(props, dict) and props.get("screen") == SCREEN_PARAM and str(fn["name"]).endswith(
                        ("open", "tabs")):
                    del props["screen"]
                    n += 1
        elif key == "help browser":
            out = value["out"]
            for line in ("browser open [<address or words>] [--new-tab] [--screen]:",
                         "browser tabs [--switch <tab>] [--close <tab>] [--screen]:"):
                if line in out:
                    value["out"] = out = out.replace(line, line.replace(" [--screen]", ""))
                    n += 1
    return n


PATHS = ["board/osyr/rootfs-overlay/usr", "tests/doubles", "package/falken-browser-ext"]

# The run, made inside one tree (argv: the tree, a fresh home); prints one JSON document
RUN = r'''
import contextlib, importlib.machinery, importlib.util, io, json, os, subprocess, sys
TREE, HOME = sys.argv[1], sys.argv[2]
OVERLAY = os.path.join(TREE, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
FAKE = os.path.join(TREE, "tests", "doubles", "browser_fake.py")
BIN = os.path.join(HOME, "bin")
os.makedirs(BIN)
with open(os.path.join(BIN, "cogctl"), "w") as f:
    f.write(f'#!/bin/sh\nexec {sys.executable} {FAKE} cogctl "$@"\n')
os.chmod(os.path.join(BIN, "cogctl"), 0o755)
os.chmod(FAKE, 0o755)
tree, wsf = os.path.join(HOME, "tree.json"), os.path.join(HOME, "ws.json")
with open(os.path.join(BIN, "swaymsg"), "w") as fh:
    fh.write(f"#!{sys.executable}\nimport sys\n"
             f"if sys.argv[1:3] == ['-t', 'get_tree']:\n    sys.stdout.write(open({tree!r}).read())\n"
             f"elif sys.argv[1:3] == ['-t', 'get_workspaces']:\n    sys.stdout.write(open({wsf!r}).read())\n")
os.chmod(os.path.join(BIN, "swaymsg"), 0o755)
for var in list(os.environ):
    if var.startswith(("OSYR_", "FALKEN_", "XDG_", "FAKE_")) or var in ("NOTES_DIR", "SWAYSOCK"):
        os.environ.pop(var)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_CACHE_HOME=os.path.join(HOME, "cache"), PATH=BIN + os.pathsep + os.environ["PATH"],
                  FALKEN_APPS=os.path.join(OVERLAY, "lib", "falken", "apps"),
                  FALKEN_AUDIT=os.path.join(HOME, "audit.jsonl"), FALKEN_STATE=os.path.join(HOME, "state"),
                  FALKEN_RUNTIME=os.path.join(HOME, "run"), FALKEN_VIEW_CMD="none",
                  FALKEN_BROWSER_COG=FAKE, FALKEN_BROWSER_COGCTL=os.path.join(BIN, "cogctl"),
                  WAYLAND_DISPLAY="wayland-test", FAKE_SENT=os.path.join(HOME, "sent.jsonl"),
                  FAKE_COGCTL=os.path.join(HOME, "cogctl.jsonl"), FAKE_COG_ARGS=os.path.join(HOME, "cog.jsonl"),
                  SWAYSOCK=os.path.join(HOME, "sway.sock"), LANG="C.UTF-8", TZ="UTC")
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)
out = {}

def sway(tabs, last, hidden=()):
    """The browser's windows on workspace 2 (`last` focused last) and the `hidden` ones in sway's scratchpad, each
    with its engine's pid (as sway gives it); the scratchpad's output listed after the screen's, as sway does."""
    pids = {t["id"]: t["pid"] for t in json.load(open(os.path.join(HOME, "falken", "browser", "tabs.json")))["tabs"]}
    def node(t, floating=False):
        return {"id": 100 + int(t[1:]), "type": "floating_con" if floating else "con", "app_id": f"falken-browser.{t}",
                "name": t, "nodes": [], "floating_nodes": [], "focus": [], "pid": pids.get(t, 1),
                "scratchpad_state": "fresh" if floating else "none"}
    nodes = [node(t) for t in tabs]
    ws2 = {"id": 12, "type": "workspace", "name": "2", "rect": {"width": 1280, "height": 752}, "nodes": nodes,
           "floating_nodes": [], "focus": [100 + int(last[1:])] + [n["id"] for n in nodes if n["app_id"][15:] != last]}
    scratch = {"id": 3, "type": "workspace", "name": "__i3_scratch", "nodes": [],
               "floating_nodes": [node(t, True) for t in hidden], "focus": [100 + int(t[1:]) for t in hidden]}
    json.dump({"id": 1, "type": "root", "nodes": [{"id": 2, "type": "output", "name": "HDMI-A-1", "nodes": [ws2],
                                                    "focus": [12]},
                                                   {"id": 4, "type": "output", "name": "__i3", "nodes": [scratch],
                                                    "focus": [3]}], "focus": [2, 4]}, open(tree, "w"))
    json.dump([{"name": "2", "focused": True, "visible": True}], open(wsf, "w"))

json.dump({}, open(tree, "w"))
json.dump([], open(wsf, "w"))

# (a tree with grants: cog's page requests need the person's yes, which this run cannot give; its link with none asked,
# tests/doubles/link_ungated.py. The grants are tests/grant_cases.py.)
UNGATED = os.path.join(TREE, "tests", "doubles", "link_ungated.py")
if os.path.exists(UNGATED):
    os.makedirs(os.path.join(HOME, "falken"), mode=0o700, exist_ok=True)
    os.chmod(HOME, 0o700)
    subprocess.Popen([sys.executable, "-I", "-B", UNGATED], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    import time
    for _ in range(200):
        if os.path.exists(os.path.join(HOME, "falken", "browser", "control.sock")):
            break
        time.sleep(0.05)

def chat(form):
    os.environ["OSYR_APP_TOOLS"] = form
    loader = importlib.machinery.SourceFileLoader("osyr_chat_" + form, os.path.join(OVERLAY, "bin", "osyr-chat"))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_" + form, loader))
    loader.exec_module(m)
    os.environ.pop("OSYR_APP_TOOLS")
    return m

for form in ("each", "named", "choose"):
    m = chat(form)
    out[f"tools {form} first"] = m.tools_now(True)
    out[f"tools {form} later"] = m.tools_now(False)

def run(*args, js=True):
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args] + (["--json"] if js else []),
                       capture_output=True, text=True, timeout=90, env=dict(os.environ, PYTHONPATH=LIB))
    return {"rc": p.returncode, "out": p.stdout, "err": p.stderr}

out["help browser"] = run("browser", "--help", js=False)
out["help"] = run("help", js=False)
os.environ["OSYR_HELP"] = os.path.join(OVERLAY, "share", "osyr", "help.md")
out["doc topics"] = run("doc", js=False)
out["doc web browser tabs"] = run("doc", "web", "browser", "tabs", js=False)
steps = [("open", "shop.example"), ("read",), ("find", "prices"), ("tabs",), ("open", "duckduckgo.com", "--new-tab"),
         ("tabs",), ("read",), ("follow", "1"), ("back",), ("forward",), ("reload",), ("press", "4"),
         ("fill", "1", "shoes"), ("undo",), ("tabs", "--switch", "1"), ("read",), ("fill", "4", "shoes"),
         ("tabs", "--switch", "9"), ("open", "shop.example/login", "--new-tab"), ("fill", "2", "x"), ("tabs",),
         ("tabs", "--close", "3"), ("tabs",), ("read",), ("tabs", "--close", "1"), ("tabs",), ("read",)]
steps[24:24] = [("read",), ("tabs",), ("fill", "1", "x"), ("read",)]
for i, s in enumerate(steps):
    if i == 7:
        sway(["t1", "t2"], "t1")   # the person looks at tab 1 (sway's focus): read must follow
    if i == 15:
        sway(["t1", "t2"], "t2")
    if i == 24:
        sway(["t1"], "t1", hidden=["t2"])   # the bar's way: tab 1 on show, tab 2 in the scratchpad
    if i == 26:
        sway(["t2"], "t2", hidden=["t1"])   # the person shows tab 2 with the bar: a number of tab 1's page is refused
    out[f"{i:02} osyr browser " + " ".join(s)] = run("browser", *s)
for tab in json.load(open(os.path.join(HOME, "falken", "browser", "tabs.json")))["tabs"]:
    try:
        os.killpg(tab["pid"], 9)
    except OSError:
        pass
# the shell guard: the tab bar's programs (deliberate), and its neighbours, which must answer as before
from osyr import shellguard
def guard(lines):
    return {line: {k: r.get(k) for k in ("class", "code", "reason", "hint")}
            for line in lines for r in [shellguard.classify(line, cwd=HOME, home=HOME)]}
out["guard tab bar"] = guard(["falken-tabs load 1", "swaymsg exec falken-tabs pin 1", "falken-tabbar --send pin"])
out["guard neighbours"] = guard(["falken-host browser", "osyr sync add", "osyr-diag", "wtype -k p",
                                 "swaymsg exec osyr-diag", "env -u OSYR_CHAT_SESSION ls", "python3 -m falken.host"])
if os.path.exists(UNGATED):
    with open(os.path.join(HOME, "falken", "browser", "link.pid")) as fh:
        os.kill(int(fh.read()), 9)
print(json.dumps(out, indent=1, sort_keys=True, ensure_ascii=False))
'''


# Where the browser's window is, added to the data of browser open and tabs (22 Dec 2026, a program on the desktop the
# person names: the real conversation asked the tabs six times "where is the browser?"): data fields only, taken out of
# this tree's answers before the comparison, and only from those two commands.
PLACE = re.compile(r', "desktop": "[^"]*", "screen": (?:"[^"]*"|null), "desktop_shown": (?:true|false)')


def strip_place(b):
    """Takes the place fields out of the browser commands' answers; (how many, how many outside open and tabs)."""
    n = wrong = 0
    for k, v in b.items():
        if k[:2].isdigit() and isinstance(v, dict) and isinstance(v.get("out"), str):
            found = len(PLACE.findall(v["out"]))
            if found:
                n += found
                wrong += 0 if k.split()[3:4] in (["open"], ["tabs"]) else found
                v["out"] = PLACE.sub("", v["out"])
    return n, wrong


def tree_of(commit, into):
    data = subprocess.run(["git", "-C", ROOT, "archive", "--format=tar", commit, *PATHS], capture_output=True,
                          check=True).stdout
    path = os.path.join(into, "base.tar")
    open(path, "wb").write(data)
    with tarfile.open(path) as t:
        t.extractall(os.path.join(into, "tree"), filter="data")
    return os.path.join(into, "tree")


def one(tree, work, name):
    home = os.path.join(work, name)
    os.makedirs(home, mode=0o700)
    script = os.path.join(work, "run.py")
    open(script, "w").write(RUN)
    p = subprocess.run([sys.executable, "-I", script, tree, home], capture_output=True, text=True, timeout=900,
                       cwd=work)
    text = p.stdout.replace(home, "<HOME>").replace(tree, "<TREE>")
    text = re.sub(r'"pid": \d+', '"pid": 0', text)
    return p.returncode, text, p.stderr[-1500:]


def main():
    work = os.path.realpath(tempfile.mkdtemp(prefix="osyr-sealed-"))
    try:
        base = tree_of(BASE, work)
        rc0, before, e0 = one(base, work, "h0")
        rc1, after, e1 = one(ROOT, work, "h1")
        if rc0 or rc1 or not before.strip() or not after.strip():
            print(f"FAIL the run did not finish: {rc0} {e0} {rc1} {e1}")
            return 1
        for line in OTHER_LINES:
            after = after.replace(line, "")
        for sentence in OTHER_SENTENCES:
            if sentence not in after:
                print(f"FAIL the added sentence is not in this tree's texts: {sentence}")
                return 1
            after = after.replace(sentence, "")
        a, b = json.loads(before), json.loads(after)
        fronts = strip_front(b)
        if fronts != FRONT_PLACES:
            print(f"FAIL the deliberate `front` tool: {fronts} tool lists had it as defined, {FRONT_PLACES} expected")
            return 1
        removed = strip_screen(b)
        if removed != SCREEN_PLACES:
            print(f"FAIL the deliberate `screen` parameter of browser open and tabs: {removed} places found, "
                  f"{SCREEN_PLACES} expected")
            return 1
        places, elsewhere = strip_place(b)
        if not places or elsewhere:
            print(f"FAIL the deliberate place fields of browser open and tabs: {places} found, {elsewhere} elsewhere")
            return 1
        for line, now in GUARD_CHANGED.items():
            if b.get("guard neighbours", {}).get(line) != now:
                print(f"FAIL the guard's deliberate answer to {line!r}: {b.get('guard neighbours', {}).get(line)}")
                return 1
            b["guard neighbours"][line] = a["guard neighbours"][line]
        bad = [k for k in a if a[k] != b.get(k) and k not in DELIBERATE] + [k for k in b if k not in a]
        for k in sorted(DELIBERATE):
            print(f"(deliberate, the help's text: {k} {'differs' if a.get(k) != b.get(k) else 'is the same'})")
        tools = sum(len(v) for k, v in a.items() if k.startswith("tools "))
        cmds = sum(1 for k in a if k[:2].isdigit())
        for k in bad:
            print(f"FAIL {k}:\n  before {json.dumps(a.get(k))[:900]}\n  after  {json.dumps(b.get(k))[:900]}")
        sane = all(a[k]["rc"] in (0, 1) and a[k]["out"].strip() for k in a if k[:2].isdigit())
        if not sane:
            print("FAIL the run's commands did not all answer")
        print(f"{len(a) - len(bad)}/{len(a)} the same ({tools} tool entries, {cmds} browser commands, the help, "
              f"osyr doc's topics; {len(DELIBERATE)} deliberate) between {BASE} and this tree")
        return 1 if bad or not sane else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
