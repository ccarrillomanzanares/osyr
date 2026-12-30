#!/usr/bin/env python3
"""OSYR — removing cog changes nothing the model reads but what was meant (docs/FIREFOX-MAIN-PLAN.md stage 5 and its
section 5: the texts the owner reads before an image is built).

Usage: tests/browser_sealed_cases.py [BASE]      BASE: the commit to compare with (default 122d551a, the last one with
two browsers)

The same fixed run is made with BASE's tree (taken with git archive into a temporary folder) and with this tree, both on
OSYR Browser: the chat's tools as the model gets them (every way of offering them: each, named, choose; names,
descriptions, parameters), the help of `osyr browser`, `osyr doc` (the topics, and the browser's topic), and a fixed list
of `osyr browser ...` commands (--json) as the assistant runs them, on the tree's own link and host and the fake Firefox
of otherbrowser_engine_cases (tests/doubles/osyr_fox.py runs the commands). The two runs must give the same bytes, once
the temporary paths and process numbers are written alike, except what is listed here: REMOVED, texts that must be in
BASE's and not in this tree's, taken out before the comparison; DELIBERATE, answers that may differ whole. No image
needed. (Until 30 Dec 2026 this suite compared with 89b1f2a2, the tree before cog's tab bar, on cog.)
"""
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = sys.argv[1] if len(sys.argv) > 1 else "122d551a"
# What may differ whole: the person's help (help.md changes with releases) and the shell guard's answers about the
# programs of cog's tab bar, which go with it
DELIBERATE = {"doc web browser tabs", "doc topics", "guard tab bar"}
# Texts that go with cog: (what, the text, in how many answers of BASE it is). As they are in the JSON's strings
REMOVED = (
    ("T7, the chat's command list", "\\n- browser engine firefox on: when the user asks you to use Firefox (OSYR asks them "
     "yes or no; after a no, do not ask again) | browser engine firefox off", 6),   # (each, named, choose) x (first, later)
    # "Chrome" is not a name of OSYR Browser (the owner's decision, 30 Dec 2026): the answer to another browser's name
    ("Chrome, in NOT_ON_OSYR's hint", " or Chrome", 1),
)
PATHS = ["board/osyr/rootfs-overlay/usr", "tests", "package/falken-browser-ext"]

# The run, made inside one tree (argv: the tree, a fresh folder, this tree's osyr_fox.py); prints one JSON document
RUN = r'''
import importlib.machinery, importlib.util, json, os, subprocess, sys
TREE, WORK, DRIVER = sys.argv[1:4]
OVERLAY = os.path.join(TREE, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
sys.dont_write_bytecode = True
for var in list(os.environ):
    if var.startswith(("OSYR_", "FALKEN_", "XDG_", "FAKE_")) or var in ("NOTES_DIR", "SWAYSOCK"):
        os.environ.pop(var)
os.environ.update(TMPDIR=WORK, LANG="C.UTF-8", TZ="UTC", HOME=WORK)
sys.path.insert(0, os.path.join(TREE, "tests"))
import otherbrowser_engine_cases as oe
env = oe.Env()
HOME = env.home
os.environ.update(FOX_TREE=TREE, OSYR_BROWSER_DIR=env.world.base, OSYR_BROWSER_TOP=env.world.tmp,
                  OSYR_BROWSER_UID=str(os.getuid()), FALKEN_AUDIT=os.path.join(HOME, "audit.jsonl"),
                  FALKEN_RUNTIME=os.path.join(HOME, "run"), FALKEN_VIEW_CMD="none", OSYR_CHAT_SESSION="chat.json")
ini = os.path.join(env.world.base, "application.ini")
with open(ini, "w") as fh:
    fh.write("[App]\nName=osyr-browser\nVersion=153.0\n")
os.chmod(ini, 0o644)
fox = oe.load("osyr_fox", DRIVER)
os.environ["FALKEN_APPS"] = fox.apps_folder(os.path.join(env.world.tmp, "apps"))
# (this tree's own description of the application, which the chat's tools show)
with open(os.path.join(OVERLAY, "lib", "falken", "apps", "browser.json")) as fh:
    said = json.load(fh)["description"]
manifest = os.path.join(os.environ["FALKEN_APPS"], "browser.json")
with open(manifest) as fh:
    mine = json.load(fh)
with open(manifest, "w") as fh:
    json.dump(dict(mine, description=said), fh)
sys.path.insert(0, LIB)
out = {}

def chat(form):
    os.environ["OSYR_APP_TOOLS"] = form
    loader = importlib.machinery.SourceFileLoader("osyr_chat_" + form, os.path.join(OVERLAY, "bin", "osyr-chat"))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_" + form, loader))
    loader.exec_module(m)
    os.environ.pop("OSYR_APP_TOOLS")
    return m

def run(*args, js=True):
    p = subprocess.run([sys.executable, "-B", DRIVER, *args] + (["--json"] if js else []), capture_output=True,
                       text=True, timeout=90)
    return {"rc": p.returncode, "out": p.stdout, "err": p.stderr}

try:
    if not env.start_fox():
        sys.exit("the browser's host did not connect")
    env.look_at("firefox")
    for form in ("each", "named", "choose"):
        m = chat(form)
        out[f"tools {form} first"] = m.tools_now(True)
        out[f"tools {form} later"] = m.tools_now(False)
    out["help browser"] = run("browser", "--help", js=False)
    out["help"] = run("help", js=False)
    os.environ["OSYR_HELP"] = os.path.join(OVERLAY, "share", "osyr", "help.md")
    out["doc topics"] = run("doc", js=False)
    out["doc web browser tabs"] = run("doc", "web", "browser", "tabs", js=False)
    steps = [("open", "shop.example"), ("read",), ("find", "prices"), ("tabs",), ("open", "duckduckgo.com", "--new-tab"),
             ("tabs",), ("read",), ("follow", "1"), ("back",), ("forward",), ("reload",), ("press", "4"),
             ("fill", "1", "shoes"), ("undo",), ("tabs", "--switch", "1"), ("read",), ("fill", "4", "shoes"),
             ("tabs", "--switch", "9"), ("open", "shop.example/login", "--new-tab"), ("fill", "2", "x"), ("tabs",),
             ("tabs", "--close", "3"), ("tabs",), ("read",), ("tabs",), ("fill", "1", "x"), ("read",),
             ("tabs", "--close", "1"), ("tabs",), ("read",), ("open", "edge"), ("open", "file:///etc/hostname")]
    for i, s in enumerate(steps):
        tabs = sorted(env.fox.ftabs)
        if i in (7, 24):
            env.fox.active = tabs[0]    # the person looks at tab 1: what follows must be of it
        if i in (15, 25):
            env.fox.active = tabs[1]    # and at tab 2: a number of tab 1's page is refused
        out[f"{i:02} osyr browser " + " ".join(s)] = run("browser", *s)
    env.stop_fox()
    out["closed: read"] = run("browser", "read")
    out["closed: tabs"] = run("browser", "tabs")
finally:
    try:
        env.stop_fox()
    except Exception:
        pass
    for c in oe.CHILDREN + oe.obb.CHILDREN:
        try:
            if isinstance(c, int):
                oe.obb.kill_ours(c)
            elif isinstance(c, subprocess.Popen) and c.poll() is None:
                c.kill()
                c.wait(5)
        except (OSError, subprocess.TimeoutExpired):
            pass
# the shell guard: the programs of cog's tab bar (deliberate), and their neighbours, which must answer as before
from osyr import shellguard
def guard(lines):
    return {line: {k: r.get(k) for k in ("class", "code", "reason", "hint")}
            for line in lines for r in [shellguard.classify(line, cwd=HOME, home=HOME)]}
out["guard tab bar"] = guard(["falken-tabs load 1", "swaymsg exec falken-tabs pin 1", "falken-tabbar --send pin"])
out["guard neighbours"] = guard(["falken-host browser", "osyr sync add", "osyr-diag", "wtype -k p",
                                 "swaymsg exec osyr-diag", "env -u OSYR_CHAT_SESSION ls", "python3 -m falken.host"])
with open(os.path.join(WORK, "run.json"), "w") as fh:
    json.dump({"home": env.world.tmp, "out": out}, fh)
'''


def tree_of(commit, into):
    data = subprocess.run(["git", "-C", ROOT, "archive", "--format=tar", commit, *PATHS], capture_output=True,
                          check=True).stdout
    path = os.path.join(into, "base.tar")
    with open(path, "wb") as fh:
        fh.write(data)
    with tarfile.open(path) as t:
        t.extractall(os.path.join(into, "tree"), filter="data")
    return os.path.join(into, "tree")


def one(tree, work, name):
    """(what the run of a tree gave, its paths, numbers and one-use tickets written alike, or None; its errors)."""
    home = os.path.join(work, name)
    os.makedirs(home, mode=0o700)
    script = os.path.join(home, "run.py")
    with open(script, "w") as fh:
        fh.write(RUN)
    p = subprocess.run([sys.executable, "-I", script, tree, home, os.path.join(ROOT, "tests", "doubles", "osyr_fox.py")],
                       capture_output=True, text=True, timeout=900, cwd=home)
    try:
        with open(os.path.join(home, "run.json")) as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return None, (p.stdout + p.stderr)[-1500:]
    text = json.dumps(got["out"], sort_keys=True, ensure_ascii=False)
    for path, word in ((got["home"], "<HOME>"), (home, "<HOME>"), (tree, "<TREE>")):
        text = text.replace(path, word)
    text = re.sub(r'(\\"pid\\": )\d+', r"\g<1>0", text)
    text = re.sub(r'(\\"(?:ticket|confirm)\\": )\\"[0-9a-f]{8,}\\"', r'\g<1>\\"T\\"', text)
    return json.loads(text), ""


def main():
    work = os.path.realpath(tempfile.mkdtemp(prefix="osyr-sealed-"))
    failed = 0
    try:
        keep = os.environ.get("SEALED_KEEP")   # (a file for this tree's whole run, to read it)
        a, why_a = one(tree_of(BASE, work), work, "h0")
        b, why_b = one(ROOT, work, "h1")
        if a is None or b is None:
            print(f"FAIL the run did not finish: {why_a} {why_b}")
            return 1
        if keep:
            with open(keep, "w") as fh:
                json.dump(b, fh, indent=1, sort_keys=True, ensure_ascii=False)
        for what, words, times in REMOVED:
            found = 0
            for key, value in a.items():
                text = json.dumps(value, ensure_ascii=False)
                if words in text:
                    found += 1
                    a[key] = json.loads(text.replace(words, ""))
            still = [k for k, v in b.items() if words in json.dumps(v, ensure_ascii=False)]
            if found != times or still:
                failed += 1
                print(f"FAIL removed on purpose ({what}): in {found} answers of {BASE}, {times} expected; still in {still}")
        for key in sorted(set(a) | set(b)):
            if a.get(key) == b.get(key) or key in DELIBERATE:
                continue
            failed += 1
            print(f"FAIL {key} is not as in {BASE}:")
            one_line = lambda v: re.sub(r"\\n|(?<=[.,|}])\s", "\n", json.dumps(v, ensure_ascii=False)).split("\n")  # noqa: E731
            for line in list(difflib.unified_diff(one_line(a.get(key)), one_line(b.get(key)), lineterm="", n=0))[2:40]:
                print("   ", line[:400])
        total = len(set(a) | set(b)) + len(REMOVED)
        print(f"{total - failed}/{total} as in {BASE} (deliberate: {', '.join(sorted(DELIBERATE))}; "
              f"{len(REMOVED)} texts removed on purpose)")
        return 1 if failed else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
