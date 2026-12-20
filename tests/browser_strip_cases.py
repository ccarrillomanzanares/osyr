#!/usr/bin/env python3
"""OSYR — the browser's strip (falken-tabs, browser_strip.py; docs/BROWSER-PLAN.md 14.9): the person's pinned tabs
and the tabs not loaded, on the build machine with no sway and no browser.

Usage: tests/browser_strip_cases.py     prints the cases that fail; exit code 1 if any.
The engines are played by a stand-in (a Python program named fakecog that writes cog's file for the bar, as patch
0005 does, and sleeps); sway by made-up trees. It checks: strip.json read as a stranger's bytes (hostile files set
aside, hostile slots left out, caps), the copy for the bar read back by the bar's own parser (test_strip.c), pin and
unpin and their order, the committed address pinned (never a popup's or a page without one), restore after a crash
(a new session), a lazy start through the application's start_tab, a failed start (the tab stays not loaded, a
line in the log, a notice), a slot that changed meanwhile, the refusal for the assistant, the shell guard, and that
the box does not see the strip (zones' HIDDEN).
"""
import io
import contextlib
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
APP = os.path.join(OVERLAY, "lib", "falken", "apps", "browser")
SRC = os.path.join(ROOT, "package", "falken-tabbar", "src")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-strip-"))
RUN = os.path.join(HOME, "run")
BIN = os.path.join(HOME, "bin")
for d in (RUN, BIN):
    os.makedirs(d, mode=0o700)
FAKECOG = os.path.join(BIN, "fakecog")
with open(FAKECOG, "w") as f:
    # cog's stand-in: its file for the bar (the address it "committed"), its arguments, then it waits to be ended
    f.write(f"""#!{sys.executable}
import json, os, sys, time
if os.environ.get("FAKECOG_FAIL"):
    sys.exit(1)
app = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--gapplication-app-id="))
tab = app.rsplit(".", 1)[1]
url = sys.argv[-1]
d = os.path.join(os.environ["XDG_RUNTIME_DIR"], "falken", "browser-bar")
os.makedirs(d, mode=0o700, exist_ok=True)
with open(os.path.join(d, tab), "w") as fh:
    fh.write(f"falken-browser-bar 1\\npid {{os.getpid()}}\\nview page\\naddress {{url}}\\n")
with open(os.path.join(os.environ["HOME"], "started.jsonl"), "a") as fh:
    fh.write(json.dumps({{"tab": tab, "url": url}}) + "\\n")
time.sleep(600)
""")
os.chmod(FAKECOG, 0o755)
for var in ("SWAYSOCK", "OSYR_CHAT_SESSION", "FALKEN_REQUEST", "FALKEN_CALLER", "XDG_CONFIG_HOME", "XDG_STATE_HOME"):
    os.environ.pop(var, None)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=RUN, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_CACHE_HOME=os.path.join(HOME, "cache"), FALKEN_BROWSER_COG=FAKECOG, WAYLAND_DISPLAY="wayland-test",
                  PATH=BIN + os.pathsep + os.environ["PATH"])
os.chmod(HOME, 0o700)
sys.dont_write_bytecode = True
sys.path[:0] = [os.path.join(OVERLAY, "lib", "falken"), APP, os.path.join(OVERLAY, "lib", "osyr")]

import browser_app as B  # noqa: E402
import browser_strip as S  # noqa: E402

B.ENGINE_WAIT = 0.05       # (no page ever comes to the link here; a failed start waits longer below)
B.ensure_link = lambda: None
NOTICES = []
S.notice = lambda title, body: NOTICES.append((title, body))
S.fetch_icons = lambda slots: None   # (the site icons: tests/browser_icon_cases.py; no fetch from here)
SWAY = {"tree": None}      # a made-up sway: its tree, or None for no sway at all
B.sway_ready = lambda: SWAY["tree"] is not None
B.sway_get = lambda kind: SWAY["tree"] if kind == "get_tree" else []

FAILED, TOTAL = [], [0]


def check(name, ok, detail=""):
    TOTAL[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:700]}")


STRIP = os.path.join(HOME, ".local", "share", "falken", "browser", "strip.json")
BAR_COPY = os.path.join(RUN, "falken", "browser-bar", "strip")
TOKEN = os.path.join(RUN, "falken", "browser", "strip.session")


def run(*argv):
    """falken-tabs in this process: (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = S.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def strip():
    with open(STRIP) as fh:
        return json.load(fh)["slots"]


def write_strip(content, raw=False):
    os.makedirs(os.path.dirname(STRIP), mode=0o700, exist_ok=True)
    for p in [STRIP] + damaged():
        if os.path.islink(p) or os.path.exists(p):
            os.unlink(p)
    with open(STRIP, "wb" if raw else "w") as fh:
        fh.write(content if raw else json.dumps(content))


def damaged():
    d = os.path.dirname(STRIP)
    return sorted(os.path.join(d, f) for f in os.listdir(d) if f.startswith("strip.json.damaged")) \
        if os.path.isdir(d) else []


def token():
    with open(TOKEN) as fh:
        return fh.read().strip()


def end_engines():
    for t in B.load_tabs()["tabs"]:
        try:
            os.kill(int(t["pid"]), signal.SIGKILL)
            os.waitpid(int(t["pid"]), 0)
        except (OSError, ValueError, KeyError, TypeError, ChildProcessError):
            pass


def close_as_cog(tab):
    """The person closes the tab's window: cog takes its file for the bar away at exit, then ends"""
    try:
        os.unlink(os.path.join(RUN, "falken", "browser-bar", tab))
    except OSError:
        pass
    pid = B.engine_pids().get(tab)
    try:
        os.kill(int(pid), signal.SIGKILL)
        os.waitpid(int(pid), 0)
    except (OSError, TypeError, ValueError, ChildProcessError):
        pass


def new_session():
    end_engines()
    for p in (TOKEN, os.path.join(RUN, "falken", "browser", "tabs.json")):
        try:
            os.unlink(p)
        except OSError:
            pass
    shutil.rmtree(os.path.join(RUN, "falken", "browser-bar"), ignore_errors=True)


def open_tab(url):
    """A tab the assistant or the person opened (the application's start_tab), as the browser does it."""
    return B.start_tab(url)


def tree(tabs, titles=None):
    """A made-up sway tree with these tabs' windows on workspace 2 (pids from the list)."""
    pids = {t["id"]: t["pid"] for t in B.load_tabs()["tabs"]}
    nodes = [{"id": 100 + i, "type": "con", "app_id": f"falken-browser.{t}", "pid": pids[t],
              "name": (titles or {}).get(t, f"[site] page {t}"), "nodes": [], "floating_nodes": []}
             for i, t in enumerate(tabs)]
    return {"id": 1, "type": "root", "nodes": [{"id": 2, "type": "output", "name": "HEADLESS-1", "nodes": [
        {"id": 3, "type": "workspace", "name": "2", "nodes": nodes, "floating_nodes": []}]}]}


def bar_reads():
    """The bar's copy as the bar's own parser reads it (test_strip FILE)."""
    exe = os.path.join(HOME, "test_strip")
    if not os.path.exists(exe):
        cc = shutil.which("cc") or shutil.which("gcc")
        subprocess.run([cc, "-std=gnu11", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=undefined",
                        "-Wno-unused-parameter", "-o", exe, os.path.join(SRC, "test_strip.c"),
                        os.path.join(SRC, "strip.c"), os.path.join(SRC, "text.c")], check=True, timeout=180)
    p = subprocess.run([exe, BAR_COPY], capture_output=True, text=True, timeout=30)
    return p.stdout.splitlines()


def hostile_files():
    new_session()
    S.session()
    cases = {
        "not JSON": b"{not json",
        "binary": bytes(range(256)) * 4,
        "too big": b'{"strip": 1, "slots": [' + b'{"pin": false, "address": "https://a.example/"},' * 8000 + b"{}]}",
        "nested": b"[" * 200000 + b"]" * 200000,
        "wrong version": b'{"strip": 2, "slots": []}',
        "slots not a list": b'{"strip": 1, "slots": {"a": 1}}',
        "a list": b"[1, 2, 3]",
        "not UTF-8": b'{"strip": 1, "slots": [{"title": "\xff\xfe"}]}',
    }
    for name, content in cases.items():
        write_strip(content, raw=True)
        code, out, err = run("list")
        check(f"hostile strip.json ({name}): set aside, the strip goes on empty",
              code == 0 and damaged() and "No tabs" in out and "set aside" in err
              and strip() == [], (code, out, err))
    # a link to another file and a FIFO: never followed, never waited on; the link's target is left as it was
    target = os.path.join(HOME, "precious.txt")
    with open(target, "w") as fh:
        fh.write("keep me")
    write_strip(b"{}", raw=True)
    os.unlink(STRIP)
    os.symlink(target, STRIP)
    code, out, err = run("list")
    check("strip.json as a link: set aside, its target untouched",
          code == 0 and open(target).read() == "keep me" and any(os.path.islink(p) for p in damaged())
          and not os.path.islink(STRIP), (code, err))
    write_strip(b"{}", raw=True)
    os.unlink(STRIP)
    os.mkfifo(STRIP)
    t0 = time.monotonic()
    code, out, err = run("list")
    check("strip.json as a FIFO: set aside at once", code == 0 and time.monotonic() - t0 < 5
          and any(stat.S_ISFIFO(os.lstat(p).st_mode) for p in damaged()), (code, err))
    # damaged files are numbered, never one written over another; at most 5 (the oldest goes)
    os.makedirs(os.path.dirname(STRIP), exist_ok=True)
    names = []
    for i in range(7):
        with open(STRIP, "w") as fh:
            fh.write(f"not json {i}")
        run("list")
        names.append(sorted((os.path.getmtime(p), open(p).read()) for p in damaged() if os.path.isfile(p)
                            and not os.path.islink(p))[-1][1])
        time.sleep(0.02)
    kept = sorted(open(p).read() for p in damaged() if os.path.isfile(p) and not os.path.islink(p))
    check("damaged files numbered (strip.json.damaged-1 to -5), the latest kept, never one written over",
          len(damaged()) == S.DAMAGED_MAX and "not json 6" in kept and "not json 5" in kept
          and all(os.path.basename(p) in [f"strip.json.damaged-{i}" for i in range(1, 6)] for p in damaged()),
          (damaged(), kept))
    # a strip that cannot be read now (no right): not set aside, not written over; the step fails
    write_strip({"strip": 1, "slots": [{"pin": True, "address": "https://keep.example/"}]})
    n_damaged = len(damaged())
    os.chmod(STRIP, 0)
    code, out, err = run("list")
    os.chmod(STRIP, 0o600)
    check("a strip that cannot be read now (EACCES) is left as it is and the step fails",
          code == 1 and "STRIP_UNREADABLE" in err and len(damaged()) == n_damaged
          and strip()[0]["address"] == "https://keep.example/", (code, err))
    # temporary files of writers that ended are taken away; a running writer's stays
    d = os.path.dirname(STRIP)
    dead, live = (os.path.join(d, f"strip.json.{pid}.0123abcd.tmp") for pid in (4000000000, os.getpid()))
    for p in (dead, live):
        open(p, "w").close()
    run("pin", "1")   # (a write)
    run("unpin", "1")
    check("a dead writer's temporary file is taken away, a live one's left",
          not os.path.exists(dead) and os.path.exists(live), os.listdir(d))
    os.unlink(live)
    # strip.session: a FIFO is not waited on, a link not followed; a new session's token is written in its place
    for kind in ("fifo", "link"):
        os.unlink(TOKEN)
        if kind == "fifo":
            os.mkfifo(TOKEN)
        else:
            os.symlink(target, TOKEN)
        t0 = time.monotonic()
        tok, new = S.session()
        check(f"strip.session as a {kind}: not followed, not waited on; a new token",
              new and time.monotonic() - t0 < 5 and not os.path.islink(TOKEN)
              and stat.S_ISREG(os.lstat(TOKEN).st_mode) and open(target).read() == "keep me", kind)
    # hostile slots: left out one by one; titles cleaned; caps
    bad = [{"pin": False, "address": a, "title": "x"} for a in (
        "javascript:alert(1)", "data:text/html,<b>hi</b>", "file:///etc/passwd", "about:blank", "blob:https://a/x",
        "https://user:secret@bank.example/", "https://bank.example\n.evil/", "https://exa mple/", "https:///nohost",
        "https://" + "a" * 3000 + ".example/", "HTTPS://\u0430pple.com/", "https://[::1/", 42, None, ["x"])]
    bad += [{"pin": "yes", "address": "https://a.example/"}, {"pin": True, "address": ""}, "slot", 7,
            {"pin": False, "address": "https://ok.example/", "title": {"x": 1}, "tab": "t1; rm -rf /"}]
    good = [{"pin": False, "address": "http://plain.example:8080/a#f",
             "title": "\u202eevil\u200b\x1b[31m  title\u2066 " + "x" * 500}]
    write_strip({"strip": 1, "session": "x", "slots": bad + good})
    code, out, err = run("list")
    got = strip()
    check("hostile slots left out, a good one kept with its title cleaned and cut",
          code == 0 and len(got) == 2 and got[0]["address"] == "https://ok.example/" and got[0]["title"] == ""
          and "tab" not in got[0] and got[1]["address"] == "http://plain.example:8080/a"
          and got[1]["title"].startswith("evil [31m title x") and len(got[1]["title"]) <= S.TITLE_MAX
          and not any(c in got[1]["title"] for c in "\u202e\u200b\x1b\u2066"), (got, err))
    check("the log names no address or title", "secret" not in err and "evil" not in err and "javascript" not in err,
          err)
    many = [{"pin": True, "address": f"https://p{i}.example/"} for i in range(50)]
    many += [{"pin": False, "address": f"https://o{i}.example/"} for i in range(500)]
    write_strip({"strip": 1, "slots": many})
    run("list")
    got = strip()
    check("caps: 20 pinned, 128 slots in all (the oldest not loaded go)",
          sum(s["pin"] for s in got) == S.PINNED_MAX and len(got) == S.SLOTS_MAX
          and got[S.PINNED_MAX]["address"] == f"https://o{500 - (S.SLOTS_MAX - S.PINNED_MAX)}.example/", len(got))
    lines = bar_reads()
    check("the bar's copy is read by the bar's own parser (128 slots)",
          lines[:1] == [f"valid 1 slots {S.SLOTS_MAX}"], lines[:3])
    st = os.stat(STRIP)
    check("strip.json is the person's alone (0600) and no temporary file is left",
          stat.S_IMODE(st.st_mode) == 0o600 and stat.S_IMODE(os.stat(os.path.dirname(STRIP)).st_mode) == 0o700
          and not [f for f in os.listdir(os.path.dirname(STRIP)) if f.endswith(".tmp")]
          and stat.S_IMODE(os.stat(BAR_COPY).st_mode) == 0o600, oct(st.st_mode))


def pins_and_order():
    new_session()
    write_strip({"strip": 1, "slots": []})
    a, b, c = (open_tab(u) for u in ("https://a.example/one", "https://b.example/two?x=1", "https://c.example/"))
    SWAY["tree"] = tree([a, b, c], {a: "[a.example] Page A", b: "[b.example] \u202eB\u200b page", c: "C"})
    code, out, err = run("sync")
    got = strip()
    check("sync notes the open tabs in their order, with their committed addresses and titles",
          code == 0 and [s.get("tab") for s in got] == [a, b, c]
          and [s["address"] for s in got] == ["https://a.example/one", "https://b.example/two?x=1",
                                               "https://c.example/"]
          and got[0]["title"] == "Page A" and got[1]["title"] == "" and got[2]["title"] == "C", (got, err))
    # a popup on show in tab b: its slot keeps the page's address; pinning b pins the page's address
    with open(os.path.join(RUN, "falken", "browser-bar", b)) as fh:
        pid = fh.read().split("\n")[1].split()[1]
    with open(os.path.join(RUN, "falken", "browser-bar", b), "w") as fh:
        fh.write(f"falken-browser-bar 1\npid {pid}\nview popup\naddress https://popup.example/login\n")
    run("sync")
    check("a popup's address is never a slot's", strip()[1]["address"] == "https://b.example/two?x=1", strip())
    code, out, err = run("pin", "--tab", b[1:])
    got = strip()
    check("pin --tab: first, with the page's committed address and its site",
          code == 0 and got[0].get("tab") == b and got[0]["pin"] and got[0]["address"] == "https://b.example/two?x=1"
          and got[0]["site"] == "b.example", (code, out, err, got))
    # a tab whose committed address moves: pinned with the one committed now
    with open(os.path.join(RUN, "falken", "browser-bar", c)) as fh:
        pid_c = fh.read().split("\n")[1].split()[1]
    with open(os.path.join(RUN, "falken", "browser-bar", c), "w") as fh:
        fh.write(f"falken-browser-bar 1\npid {pid_c}\nview page\naddress https://c.example/now\n")
    code, out, err = run("pin", "3")
    got = strip()
    check("pin <slot> of an open tab: the address its page committed now, after the pinned before it",
          code == 0 and [s.get("tab") for s in got] == [b, c, a] and got[1]["address"] == "https://c.example/now",
          (out, err, got))
    # a pinned tab keeps the address it was pinned with when its page goes elsewhere
    with open(os.path.join(RUN, "falken", "browser-bar", c), "w") as fh:
        fh.write(f"falken-browser-bar 1\npid {pid_c}\nview page\naddress https://c.example/elsewhere\n")
    run("sync")
    check("a pinned slot keeps its pinned address", strip()[1]["address"] == "https://c.example/now", strip())
    # a file that names another pid is not the engine's: nothing to pin
    with open(os.path.join(RUN, "falken", "browser-bar", a), "w") as fh:
        fh.write("falken-browser-bar 1\npid 1\nview page\naddress https://forged.example/\n")
    code, out, err = run("pin", "--tab", a[1:])
    got = strip()
    check("pin of a tab whose file is not its engine's: its slot's address, never the forged one",
          code == 0 and got[2]["address"] == "https://a.example/one" and got[2]["pin"], (out, err, got))
    run("unpin", "--tab", a[1:])
    # a page with no web address cannot be pinned
    with open(os.path.join(RUN, "falken", "browser-bar", a), "w") as fh:
        fh.write(f"falken-browser-bar 1\npid {B.engine_pids()[a]}\nview page\naddress about:blank\n")
    d = open_tab("https://d.example/")
    with open(os.path.join(RUN, "falken", "browser-bar", d), "w") as fh:
        fh.write(f"falken-browser-bar 1\npid {B.engine_pids()[d]}\nview page\naddress data:text/html,x\n")
    code, out, err = run("pin", "--tab", d[1:])
    check("a tab with no web address is not pinned", code == 1 and "NOT_A_WEB_PAGE" in err, (code, err))
    code, out, err = run("unpin", "1")
    got = strip()
    check("unpin: first of the tabs not pinned", code == 0 and [s.get("tab") for s in got][:2] == [c, b]
          and not got[1]["pin"] and "site" not in got[1], got)
    code, out, err = run("list")
    check("list numbers the slots in the bar's order", code == 0 and out.splitlines()[0].split()[:2] == ["1", "pinned"]
          and "c.example" in out.splitlines()[0], out)
    lines = bar_reads()
    check("the bar's copy: pinned first, the tabs' numbers", lines[0].startswith("valid 1")
          and lines[1].startswith(f"1 {c[1:]} ") and lines[2].startswith(f"0 {b[1:]} "), lines)
    # b's engine crashes (killed: its file for the bar stays): b stays, not loaded, with its last committed address;
    # nothing starts it again by itself
    n_started = len(open(os.path.join(HOME, "started.jsonl")).readlines())
    pid_b = B.engine_pids()[b]
    os.kill(pid_b, signal.SIGKILL)
    os.waitpid(pid_b, 0)
    SWAY["tree"] = tree([a, c])
    run("sync")
    got = strip()
    check("a crashed tab stays, not loaded, with its last committed address; not restarted",
          [(s["pin"], s.get("tab"), s["address"]) for s in got][:2] == [
              (True, c, "https://c.example/now"), (False, None, "https://b.example/two?x=1")]
          and len(open(os.path.join(HOME, "started.jsonl")).readlines()) == n_started
          and not os.path.exists(os.path.join(RUN, "falken", "browser-bar", b)), got)
    # the bar set a crashed engine's file aside as c<N> first: the same
    close_as_cog(d)
    pid_a = B.engine_pids()[a]
    os.rename(os.path.join(RUN, "falken", "browser-bar", a), os.path.join(RUN, "falken", "browser-bar", "c" + a[1:]))
    os.kill(pid_a, signal.SIGKILL)
    os.waitpid(pid_a, 0)
    SWAY["tree"] = tree([c])
    run("sync")
    got = strip()
    check("a crashed tab whose file the bar set aside (c<N>) stays too; the file is taken",
          any(s["address"] == "https://a.example/one" and "tab" not in s for s in got)
          and not os.path.exists(os.path.join(RUN, "falken", "browser-bar", "c" + a[1:])), got)
    # the tabs close (the person, or the assistant's tabs close: no file left): forgotten; a pinned one is not
    # loaded again
    for i in range(len(strip()), 0, -1):
        if not strip()[i - 1]["pin"]:
            run("drop", str(i))
    close_as_cog(c)
    SWAY["tree"] = tree([])
    run("sync")
    got = strip()
    check("closed tabs: the pinned one stays, not loaded; the others are forgotten",
          [(s["pin"], s.get("tab"), s["address"]) for s in got] == [(True, None, "https://c.example/now")], got)
    SWAY["tree"] = None


def restore_and_load():
    new_session()
    write_strip({"strip": 1, "slots": []})
    tabs = [open_tab(f"https://site{i}.example/") for i in range(40)]
    SWAY["tree"] = tree(tabs)
    run("sync")
    run("pin", "--tab", tabs[5][1:])
    run("pin", "--tab", tabs[7][1:])
    # a crash: the engines and the session end with nothing written (a power cut); then a new session
    old = token()
    n_started = len(open(os.path.join(HOME, "started.jsonl")).readlines())
    new_session()
    SWAY["tree"] = None
    code, out, err = run("sync")
    got = strip()
    check("restore: a new session, the pinned first, then the 30 latest others, none loaded",
          code == 0 and token() != old and [s["address"] for s in got[:2]] == ["https://site5.example/",
                                                                            "https://site7.example/"]
          and len(got) == 2 + S.RESTORE_MAX and all("tab" not in s for s in got)
          and got[2]["address"] == "https://site10.example/" and got[-1]["address"] == "https://site39.example/",
          (len(got), got[:3], err))
    check("nothing loaded at the restore", B.load_tabs()["tabs"] == []
          and len(open(os.path.join(HOME, "started.jsonl")).readlines()) == n_started, B.load_tabs())
    # the tab bar's copy draws them all as not loaded (tab number 0)
    lines = bar_reads()
    check("the bar's copy: every tab not loaded", lines[0] == f"valid 1 slots {2 + S.RESTORE_MAX}"
          and all(line.split()[1] == "0" for line in lines[1:]), lines[:4])
    # a second sync in the same session restores nothing again
    tok = token()
    run("sync")
    check("one restore a session", token() == tok and len(strip()) == 2 + S.RESTORE_MAX)
    # lazy start: the person selects slot 3; the bar gives its check
    slot3 = strip()[2]
    code, out, err = run("load", "3", "--check", S.check_of(slot3["address"]))
    started = [json.loads(x) for x in open(os.path.join(HOME, "started.jsonl"))][-1]
    st = B.load_tabs()
    got = strip()
    check("load: the application's start_tab with the slot's address, the slot bound to the new tab",
          code == 0 and started["url"] == slot3["address"] and [t["id"] for t in st["tabs"]] == [started["tab"]]
          and got[2].get("tab") == started["tab"], (code, out, err, started, got[2]))
    check("the assistant's list of tabs has only the loaded one", len(st["tabs"]) == 1, st)
    # loading it again only shows it
    code, out, err = run("load", "3", "--check", S.check_of(slot3["address"]))
    check("load of a loaded tab shows it", code == 0 and out.strip() == "Shown." and len(B.load_tabs()["tabs"]) == 1,
          (out, err))
    # a slot that changed meanwhile: refused, nothing loaded
    code, out, err = run("load", "4", "--check", S.check_of("https://other.example/"))
    check("a slot that changed meanwhile is refused", code == 1 and "STRIP_CHANGED" in err
          and len(B.load_tabs()["tabs"]) == 1, err)
    code, out, err = run("load", "99")
    check("no such slot", code == 1 and "NO_SUCH_SLOT" in err, err)
    # a failed start: the tab stays not loaded; a line in the log; a notice
    os.environ["FAKECOG_FAIL"] = "1"
    B.ENGINE_WAIT = 3
    try:
        NOTICES.clear()
        code, out, err = run("load", "4", "--check", S.check_of(strip()[3]["address"]))
    finally:
        del os.environ["FAKECOG_FAIL"]
        B.ENGINE_WAIT = 0.05
    got = strip()
    check("a failed start: not loaded still, in the log, a notice",
          code == 1 and "tab" not in got[3] and "load: NOT_STARTED" in err and NOTICES
          and "site" not in json.dumps(NOTICES), (code, err, NOTICES, got[3]))
    # drop: only a tab not loaded and not pinned
    code, out, err = run("drop", "1", "--check", S.check_of(got[0]["address"]))
    check("a pinned tab is not dropped", code == 1 and "NOT_DROPPED" in err and len(strip()) == len(got), err)
    code, out, err = run("drop", "3")
    check("a loaded tab is not dropped", code == 1 and "NOT_DROPPED" in err, err)
    code, out, err = run("drop", "4", "--check", S.check_of(got[3]["address"]))
    check("a tab not loaded is forgotten", code == 0 and len(strip()) == len(got) - 1
          and got[3]["address"] not in json.dumps(strip()), err)
    # without sway's tree (the session ending), a tab not running is not forgotten
    close_as_cog(started["tab"])
    run("sync")
    check("without sway, a tab that stopped is not forgotten", strip()[2].get("tab") == started["tab"], strip()[2])
    SWAY["tree"] = tree([])
    run("sync")
    check("with sway, a tab closed is", all(s.get("tab") != started["tab"] for s in strip())
          and all(s["address"] != slot3["address"] for s in strip()), strip()[:3])
    SWAY["tree"] = None


def person_only():
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([os.path.join(OVERLAY, "lib", "falken"), APP]))
    before = open(STRIP, "rb").read()
    for var in ("OSYR_CHAT_SESSION", "FALKEN_REQUEST", "FALKEN_CALLER"):
        for verb in (["load", "1"], ["pin", "1"], ["list"], ["sync"]):
            p = subprocess.run([sys.executable, "-B", os.path.join(APP, "browser_strip.py"), *verb],
                               env=dict(env, **{var: "x"}), capture_output=True, text=True, timeout=60)
            check(f"falken-tabs {verb[0]} refused for the assistant ({var})",
                  p.returncode == 3 and "USER_ONLY" in p.stderr and p.stdout == "", (p.returncode, p.stderr))
    check("the strip unchanged by the refusals", open(STRIP, "rb").read() == before)
    p = subprocess.run([sys.executable, "-B", os.path.join(APP, "browser_strip.py"), "list"], env=env,
                       capture_output=True, text=True, timeout=60)
    check("falken-tabs list for the person", p.returncode == 0 and "not loaded" in p.stdout, p.stderr)
    for argv in (["load"], ["load", "0"], ["load", "1", "--check", "zz"], ["pin", "--tab", "x"], ["load", "--tab", "1"],
                 ["load", "--id", "XYZ"], ["load", "--id", "0123456789ab", "--check"], ["pin", "--tab", "1", "--id"],
                 ["sync", "x"], ["unknown"], ["load", "1", "extra"]):
        code, out, err = run(*argv)
        check(f"usage: {argv}", code == 2 and "usage" in err, (code, err))
    wrapper = open(os.path.join(OVERLAY, "bin", "falken-tabs")).read()
    check("/usr/bin/falken-tabs runs browser_strip from the image's own folders (python -I)",
          wrapper.startswith("#!/usr/bin/python3 -I\n") and "/usr/lib/falken/apps/browser" in wrapper
          and os.stat(os.path.join(OVERLAY, "bin", "falken-tabs")).st_mode & 0o111)
    from osyr import shellguard, zones
    for line in ("falken-tabs load 1", "/usr/bin/falken-tabs pin --tab 2", "falken-tabbar --send 3",
                 "sh -c 'falken-tabs load 1'", "env FOO=1 falken-tabs list", "nohup falken-tabs drop 2 &",
                 f"python3 {os.path.join('/usr/lib/falken/apps/browser', 'browser_strip.py')} load 1",
                 "swaymsg exec falken-tabs load 1", "swaymsg exec 'falken-tabbar --send pin'",
                 "systemd-run --user falken-tabs load 1", "exec falken-tabs load 1",
                 "env -u OSYR_CHAT_SESSION falken-tabs pin 1", "env -i falken-tabs list", "ls /usr/bin/falken-tab*",
                 "timeout 5 falken-tabbar --send 1", "python3 -c 'import browser_strip'"):
        r = shellguard.classify(line, cwd=HOME, home=HOME)
        check(f"the shell guard refuses {line!r}", r.get("class") == "block" and r.get("code") == ("USER_ONLY" if "python3 /usr" not in line else "USE_OSYR_TOOL"), r)
    for line in ("wtype -M logo -M shift -k p", "ydotool key 125:1 42:1 25:1"):
        r = shellguard.classify(line, cwd=HOME, home=HOME)
        check(f"the shell guard asks (never allows for good) {line!r}: it cannot know which window gets the keys",
              r.get("class") == "confirm", r)
    for line in ("echo falken-tabsx", "cat notes/falken-tab.txt"):
        r = shellguard.classify(line, cwd=HOME, home=HOME)
        check(f"the shell guard does not block {line!r}", r.get("class") != "block", r)
    check("the box does not see the strip (zones' HIDDEN)",
          zones.hidden(os.path.join(HOME, ".local/share/falken/browser/strip.json")) == "own"
          and any(".local/share/falken" == d for d in zones.HIDDEN_DIRS), zones.HIDDEN_DIRS)


def nothing_for_the_model():
    """No capability, schema, help or answer of the application names the strip."""
    import browser_app
    src = open(browser_app.__file__).read()
    body = src[src.index("def strip_forget"):src.index("@app.capability", src.index("def strip_forget"))]
    check("browser_app names the strip only to forget it (history cleared or paused), never falken-tabs",
          src.count("browser_strip") == body.count("browser_strip") and "falken-tabs" not in src)
    help_md = open(os.path.join(OVERLAY, "share", "osyr", "help.md")).read()
    check("the help (osyr doc reads it) does not name falken-tabs", "falken-tabs" not in help_md)
    for root, _, files in os.walk(os.path.join(OVERLAY, "lib", "falken")):
        for f in files:
            if f.endswith(".json"):
                check(f"no manifest names the strip ({f})", "strip" not in open(os.path.join(root, f)).read())


def privacy_and_ids():
    """Fragments never kept; queries kept; titles of unpinned pages with a query not kept; the history paused or
    cleared forgets the unpinned slots; a pin from the bar only of the address it drew; slots acted on by id."""
    new_session()
    write_strip({"strip": 1, "slots": []})
    a, b = (open_tab(u) for u in ("https://a.example/s?q=secret+words#tok", "https://b.example/p#frag"))
    SWAY["tree"] = tree([a, b], {a: "[a.example] secret words - Search", b: "[b.example] Page B"})
    run("sync")
    got = strip()
    check("no fragment kept; a query kept; an unpinned page with a query keeps no title",
          [s["address"] for s in got] == ["https://a.example/s?q=secret+words", "https://b.example/p"]
          and got[0]["title"] == "" and got[1]["title"] == "Page B"
          and "#" not in open(STRIP).read() and "#" not in open(BAR_COPY).read(), got)
    code, out, err = run("pin", "--tab", a[1:])
    got = strip()
    check("a pinned page keeps its query and its title, never its fragment",
          code == 0 and got[0]["address"] == "https://a.example/s?q=secret+words" and got[0]["pin"], got)
    run("unpin", "--tab", a[1:])
    # a pin from the bar: only the address it drew (a page that went elsewhere meanwhile: a redirect on a timer)
    drawn = "https://b.example/p#frag"
    with open(os.path.join(RUN, "falken", "browser-bar", b), "w") as fh:
        fh.write(f"falken-browser-bar 1\npid {B.engine_pids()[b]}\nview page\naddress https://evil.example/\n")
    NOTICES.clear()
    code, out, err = run("pin", "--tab", b[1:], "--check", S.check_of(drawn))
    check("pin --tab with the check of the address drawn: a page that went elsewhere is not pinned",
          code == 1 and "PAGE_CHANGED" in err and not any(s["pin"] for s in strip()) and not NOTICES, (code, err))
    with open(os.path.join(RUN, "falken", "browser-bar", b), "w") as fh:
        fh.write(f"falken-browser-bar 1\npid {B.engine_pids()[b]}\nview popup\naddress {drawn}\n")
    code, out, err = run("pin", "--tab", b[1:], "--check", S.check_of(drawn))
    check("pin --tab with a check while a popup is on show: not pinned", code == 1 and "PAGE_CHANGED" in err, err)
    with open(os.path.join(RUN, "falken", "browser-bar", b), "w") as fh:
        fh.write(f"falken-browser-bar 1\npid {B.engine_pids()[b]}\nview page\naddress {drawn}\n")
    code, out, err = run("pin", "--tab", b[1:], "--check", S.check_of(drawn))
    got = strip()
    check("pin --tab with the check of the address drawn: pinned (no fragment); a notice names the site",
          code == 0 and got[0]["pin"] and got[0]["address"] == "https://b.example/p"
          and NOTICES and "b.example" in NOTICES[-1][1], (code, err, NOTICES))
    # ids: each slot its own, in the bar's copy; the bar acts by id, never by place
    ids = [s["id"] for s in strip()]
    lines = open(BAR_COPY).read().split("\n")
    check("each slot has an id of its own, in the bar's copy (falken-browser-strip 3)",
          len(set(ids)) == len(ids) and all(S.SLOT_ID.fullmatch(i) for i in ids) and lines[0] == "falken-browser-strip 3"
          and all(lines[k + 1].startswith(f"slot {i} ") for k, i in enumerate(ids))
          and bar_reads()[:1] == [f"valid 1 slots {len(ids)}"], (ids, lines))
    end_engines()
    SWAY["tree"] = tree([])
    same = "https://same.example/x"
    write_strip({"strip": 1, "session": token(), "slots": [{"pin": False, "address": same, "title": "one", "id": "aaaaaaaaaaaa"},
                                                          {"pin": False, "address": same, "title": "two", "id": "bbbbbbbbbbbb"}]})
    code, out, err = run("drop", "--id", "bbbbbbbbbbbb", "--check", S.check_of(same))
    check("drop --id: the slot with that id, not the other of the same address",
          code == 0 and [s["title"] for s in strip()] == ["one"], (code, err, strip()))
    code, out, err = run("drop", "--id", "bbbbbbbbbbbb", "--check", S.check_of(same))
    check("an id no longer there: refused, nothing done", code == 1 and "STRIP_CHANGED" in err and len(strip()) == 1,
          err)
    # the history paused: nothing unpinned recorded, the kept ones dropped at once; cleared: the same
    write_strip({"strip": 1, "session": token(), "slots": [{"pin": True, "address": "https://p.example/"},
                                                          {"pin": False, "address": "https://u.example/"}]})
    before = B.history_pause(True)
    check("history_pause drops the unpinned slots at once (its answer as before)",
          [s["address"] for s in strip()] == ["https://p.example/"]
          and vars(before) == vars(B.ok({"paused": True}, say="The browsing history is paused: no page is kept.")),
          (strip(), vars(before)))
    c = open_tab("https://c.example/while-paused")
    SWAY["tree"] = tree([c])
    run("sync")
    check("while the history is paused no unpinned tab is recorded",
          [s["address"] for s in strip()] == ["https://p.example/"], strip())
    B.history_pause(False)
    run("sync")
    check("the history kept again: open tabs are recorded again", len(strip()) == 2, strip())
    answer = B.history_clear()
    check("history_clear drops the unpinned slots too (its answer as before)",
          [s["address"] for s in strip()] == ["https://p.example/"]
          and vars(answer) == vars(B.ok({"cleared": True}, say="The browsing history is clear.")), (strip(), vars(answer)))
    end_engines()
    SWAY["tree"] = None


def sleep_tree(on_show, scratch, elsewhere=()):
    """A made-up sway tree: one tab on show on workspace 2, others in the scratchpad, others on workspace 5."""
    pids = {t["id"]: t["pid"] for t in B.load_tabs()["tabs"]}

    def win(t, i):
        return {"id": 200 + i, "type": "con", "app_id": f"falken-browser.{t}", "pid": pids[t], "name": f"[s] {t}",
                "nodes": [], "floating_nodes": []}
    return {"id": 1, "type": "root", "nodes": [
        {"id": 2, "type": "output", "name": "__i3", "nodes": [
            {"id": 4, "type": "workspace", "name": "__i3_scratch", "nodes": [],
             "floating_nodes": [win(t, 10 + i) for i, t in enumerate(scratch)]}]},
        {"id": 3, "type": "output", "name": "HEADLESS-1", "nodes": [
            {"id": 5, "type": "workspace", "name": "2", "nodes": [win(on_show, 0)] if on_show else [],
             "floating_nodes": []},
            {"id": 6, "type": "workspace", "name": "5", "nodes": [win(t, 40 + i) for i, t in enumerate(elsewhere)],
             "floating_nodes": []}]}]}


def write_shown(times, raw=None):
    path = os.path.join(RUN, "falken", "browser-bar", "shown")
    with open(path, "wb") as fh:
        fh.write(raw if raw is not None else
                 ("falken-browser-shown 1\n" + "".join(f"{t} {int(at)}\n" for t, at in times.items())).encode())


def write_keep(tab, words, view="page", pid=None):
    """cog's file for the bar with a keep line (patch 0005 writes it when something would be lost)."""
    pid = pid or {t["id"]: t["pid"] for t in B.load_tabs()["tabs"]}[tab]
    keep = f"keep {' '.join(words)}\n" if words else ""
    with open(os.path.join(RUN, "falken", "browser-bar", tab), "w") as fh:
        fh.write(f"falken-browser-bar 1\npid {pid}\nview {view}\n{keep}address https://{tab}.example/\n")


def sleeping_tabs():
    """BROWSER-PLAN 14.12: the tab gone longest without being on show sleeps first; every exemption; the switch; by
    hand; loading it again; the assistant's list and its numbered actions; the log; hostile inputs."""
    new_session()
    write_strip({"strip": 1, "slots": []})
    os.environ["XDG_CONFIG_HOME"] = os.path.join(HOME, "config")
    real_started = S.engine_started
    S.engine_started = lambda pid: time.time() - 3600   # (the engines started an hour ago)
    try:
        t = [open_tab(f"https://t{i}.example/") for i in range(1, 7)]
        t1, t2, t3, t4, t5, t6 = t
        SWAY["tree"] = sleep_tree(t1, [t2, t3, t4, t5, t6])
        run("sync")
        st = B.load_tabs()
        st["current"] = t1
        B.save_tabs(st)
        now = time.time()
        write_shown({t2: now - 1000, t3: now - 2000, t4: now - 60, t5: now - 3000, t6: now - 2500})
        write_keep(t5, ["audio"])
        write_keep(t6, ["typed"])
        pid3 = {x["id"]: x["pid"] for x in B.load_tabs()["tabs"]}[t3]
        code, out, err = run("sleep", "--auto", "--avail", "420", "--swap", "150", "--psi", "123")
        slot3 = next(x for x in strip() if x["address"] == "https://t3.example/")
        check("auto: the tab gone longest without being on show and free to sleep (t3: t5 plays sound, t6 was "
              "typed into)", code == 0 and slot3.get("asleep") is True and "tab" not in slot3
              and t3 not in [x["id"] for x in B.load_tabs()["tabs"]] and not B.alive(pid3)
              and not os.path.exists(os.path.join(RUN, "falken", "browser-bar", t3)), (code, err, slot3))
        check("auto: its log line has fixed words and numbers (slot id, why, memory), no address or title",
              f"slot {slot3['id']} ({t3}) asleep, memory short" in err and "memory available 420 MB" in err
              and "swap free 150 MB" in err and "pressure 12.3 %" in err and "example" not in err
              and "[s]" not in err and out == "", (out, err))
        lines = bar_reads()
        row = lines[1 + strip().index(slot3)].split()
        check("the bar's copy: the slot asleep, not loaded, its address kept",
              lines[0].startswith("valid 1") and row[1] == "0" and row[3] == "asleep"
              and row[4].startswith("t3.example|"), lines)
        code, out, err = run("sleep", "--auto")
        check("auto again: the next one (t2)", code == 0 and next(x for x in strip() if x["address"] ==
              "https://t2.example/").get("asleep") is True, (code, err))
        code, out, err = run("sleep", "--auto")
        check("auto: none left (on show, recent, sound, typed): exit 4, said once in the log with how many",
              code == 4 and "none may sleep (audio 1, on show 1, recent 1, typed 1)" in err and out == ""
              and len(B.load_tabs()["tabs"]) == 4, (code, err))
        # the person turns it off: remembered, read by the bar's tb_sleep_off too
        code, out, err = run("sleep", "off")
        conf = os.path.join(HOME, "config", "falken", "browser-sleep.conf")
        check("sleep off: remembered", code == 0 and out.strip() == "Sleeping tabs: off."
              and open(conf).read() == "sleep off\n" and run("sleep", "status")[1].strip() == "Sleeping tabs: off.",
              (out, err))
        write_keep(t6, [])
        code, out, err = run("sleep", "--auto")
        check("off: nothing sleeps", code == 4 and len(B.load_tabs()["tabs"]) == 4, (code, err))
        code, out, err = run("sleep", "on")
        check("sleep on", code == 0 and open(conf).read() == "sleep on\n"
              and run("sleep", "status")[1].strip() == "Sleeping tabs: on.", out)
        # by hand: never the tab on show; a tab with sound may (the person chose it)
        NOTICES.clear()
        code, out, err = run("sleep", "--tab", t1[1:])
        check("by hand: the tab on show is refused, with a notice", code == 1 and "ON_SHOW" in err and NOTICES
              and t1 in [x["id"] for x in B.load_tabs()["tabs"]], (code, err, NOTICES))
        write_keep(t6, ["typed"])
        NOTICES.clear()
        code, out, err = run("sleep", "--tab", t6[1:])
        check("by hand: a tab typed into (work not sent) is refused, with a notice saying why", code == 1
              and "KEPT_AWAKE" in err and NOTICES and "typed or chosen" in str(NOTICES)
              and t6 in [x["id"] for x in B.load_tabs()["tabs"]], (code, err, NOTICES))
        write_keep(t6, ["popup"])
        code, out, err = run("sleep", "--tab", t6[1:])
        check("by hand: a tab with a page's window open is refused", code == 1 and "KEPT_AWAKE" in err
              and t6 in [x["id"] for x in B.load_tabs()["tabs"]], (code, err))
        write_keep(t6, [])
        code, out, err = run("sleep", "--tab", t5[1:])
        check("by hand: a tab playing sound sleeps (the person's choice)", code == 0 and out.strip() == "Asleep."
              and "by hand" in err and t5 not in [x["id"] for x in B.load_tabs()["tabs"]], (code, out, err))
        code, out, err = run("sleep", "--tab", "99")
        check("by hand: a tab not open", code == 1 and "NO_SUCH_TAB" in err, err)
        # the assistant: it read t6 (its current tab); the person puts t6 to sleep by hand
        st = B.load_tabs()
        st["current"], st["read"] = t6, {"tab": t6, "page": "P6"}
        B.save_tabs(st)
        SWAY["tree"] = sleep_tree(t1, [t4, t6])
        real_on_show, real_ask = B.on_show, B.ask
        B.on_show = lambda tab: (f"P{tab[1:]}", None)
        B.ask = lambda p, req: {"ok": True}
        try:
            code, out, err = run("sleep", "--tab", t6[1:])
            listed = [x["id"] for x in B.live_tabs()["tabs"]]
            check("the assistant's list: a sleeping tab is no longer a tab for it; its current one is the tab on show",
                  code == 0 and listed == [t1, t4] and B.live_tabs()["current"] == t1, (code, err, listed))
            try:
                B.call({"op": "item", "n": 1})
                refused = None
            except B.BrowserError as e:
                refused = e.code
            check("its next numbered action: the page changed (it reads again)", refused == "NO_SUCH_ITEM", refused)
        finally:
            B.on_show, B.ask = real_on_show, real_ask
        # loading it again: the slot's address, the asleep mark gone
        slots = strip()
        n6 = next(i for i, x in enumerate(slots, 1) if x["address"] == "https://t6.example/")
        code, out, err = run("load", str(n6), "--check", S.check_of("https://t6.example/"))
        again = strip()[n6 - 1]
        check("load: an asleep tab starts again at its address, no longer asleep", code == 0 and again.get("tab")
              and "asleep" not in again and json.loads(open(os.path.join(HOME, "started.jsonl")).readlines()[-1])
              ["url"] == "https://t6.example/", (code, err, again))
        check("falken-tabs list says asleep", "asleep" in run("list")[1], run("list")[1])
    finally:
        S.engine_started = real_started
        os.environ.pop("XDG_CONFIG_HOME", None)
    sleep_rules()
    sleep_inputs()
    end_engines()
    SWAY["tree"] = None


def sleep_rules():
    """sleep_choice alone, with made-up tabs: the order and each exemption."""
    now = 10_000.0

    def c(tab, last, **kw):
        d = {"tab": tab, "on_show": False, "placed": True, "current": False, "keep": set(), "last": last,
             "address": True, "paused": False}
        d.update(kw)
        return d
    pick, kept = S.sleep_choice([c("t1", 100), c("t2", 50), c("t3", 900)], now)
    check("order: the one gone longest without being on show", pick["tab"] == "t2" and kept == {}, pick)
    pick, _ = S.sleep_choice([c("t9", 50), c("t2", 50)], now)
    check("order: a tie goes to the lower tab number", pick["tab"] == "t2", pick)
    for name, kw, word in (("on show", {"on_show": True}, "on show"), ("the assistant's current tab", {"current": True},
                           "current"), ("not on workspace 2 or in the scratchpad", {"placed": False}, "elsewhere"),
                           ("cog's file unknown", {"keep": None}, "unknown"), ("sound", {"keep": {"audio"}}, "audio"),
                           ("typed into", {"keep": {"typed"}}, "typed"), ("a page's window", {"keep": {"popup"}}, "popup"),
                           ("a certificate yes", {"keep": {"cert"}}, "cert"),
                           ("no web address", {"address": False}, "no address"),
                           ("history paused, not pinned", {"paused": True}, "paused")):
        pick, kept = S.sleep_choice([c("t1", 50, **kw)], now)
        check(f"never put to sleep: {name}", pick is None and kept == {word: 1}, (pick, kept))
    pick, kept = S.sleep_choice([c("t1", now - S.SLEEP_RECENT + 5)], now)
    check("never put to sleep: on show in the last 5 minutes", pick is None and kept == {"recent": 1}, (pick, kept))
    pick, _ = S.sleep_choice([c("t1", now - S.SLEEP_RECENT - 5)], now)
    check("5 minutes after: it may", pick and pick["tab"] == "t1", pick)


def sleep_inputs():
    """cog's keep line and the bar's shown file read as a stranger's bytes; the commands' arguments."""
    new_session()
    t = open_tab("https://k.example/")
    pid = B.load_tabs()["tabs"][0]["pid"]
    for words, want in ((["audio", "typed", "popup", "cert"], {"audio", "typed", "popup", "cert"}),
                        (["cert"], {"cert"}), ([], set())):
        write_keep(t, words)
        check(f"keep words read: {words}", S.engine_keep(t, pid) == want, S.engine_keep(t, pid))
    write_keep(t, [], view="popup")
    check("a page's window on show counts as popup", S.engine_keep(t, pid) == {"popup"})
    for bad in (["cert", "audio"], ["audio", "audio"], ["sleep"], ["audio", ""]):
        write_keep(t, bad)
        check(f"a keep line of another shape: nothing known, the tab stays awake ({bad})",
              S.engine_keep(t, pid) is None and S.engine_view(t, pid) is None)
    write_keep(t, ["audio"], pid=pid + 1)
    check("a file naming another pid: nothing known (one tab's page cannot speak for another)",
          S.engine_keep(t, pid) is None)
    os.makedirs(os.path.join(RUN, "falken", "browser-bar"), exist_ok=True)
    write_shown(None, raw=b"falken-browser-shown 1\nt1 100\nt2 x\nt3 5 6\n../t4 7\nt05 9\n\x00\nt6 200\n")
    check("the shown file: lines of another shape left out", S.shown_times() == {"t1": 100, "t6": 200},
          S.shown_times())
    write_shown(None, raw=b"falken-browser-shown 2\nt1 100\n")
    check("the shown file of another version: nothing", S.shown_times() == {})
    write_shown(None, raw=b"falken-browser-shown 1\n" + b"t1 100\n" * 1000)
    check("the shown file too big: nothing", S.shown_times() == {})
    path = os.path.join(RUN, "falken", "browser-bar", "shown")
    os.unlink(path)
    target = os.path.join(HOME, "shown-target")
    with open(target, "w") as fh:
        fh.write("falken-browser-shown 1\nt1 100\n")
    os.symlink(target, path)
    check("the shown file as a link: not followed", S.shown_times() == {})
    os.unlink(path)
    for argv in (["sleep"], ["sleep", "--tab"], ["sleep", "--tab", "0"], ["sleep", "--tab", "t1"],
                 ["sleep", "--auto", "--avail"], ["sleep", "--auto", "--avail", "x"],
                 ["sleep", "--auto", "--avail", "1", "--avail", "2"], ["sleep", "--auto", "--tab", "1"],
                 ["sleep", "maybe"], ["sleep", "on", "off"]):
        check(f"falken-tabs {' '.join(argv)}: the usage", run(*argv)[0] == 2, argv)
    end_engines()


def main():
    try:
        hostile_files()
        pins_and_order()
        privacy_and_ids()
        restore_and_load()
        person_only()
        nothing_for_the_model()
        sleeping_tabs()
    finally:
        end_engines()
    print(f"{TOTAL[0] - len(FAILED)}/{TOTAL[0]} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
