#!/usr/bin/env python3
"""OSYR — acting without moving the person (docs/VOICE-ANYWHERE.md section 7, "voice anywhere"): the quiet mode of the
browser (env FALKEN_STAY=1, the `screen` parameter), `osyr app run` coming back to the workspace the person was
on when the program fails, and the system's sway rule for cog.

Usage: tests/stay_cases.py     prints the cases that fail; exit code 1 if any.
No browser, no sway: the link's side of the browser and sway are replaced by recorders. Without FALKEN_STAY the browser
does what it always did (the older suites prove it: browser_cases, browser_sealed_cases, otherbrowser_*).
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
APP = os.path.join(OVERLAY, "lib", "falken", "apps", "browser")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-stay-"))
os.chmod(HOME, 0o700)
for var in list(os.environ):
    if var.startswith(("OSYR_", "FALKEN_")) or var in ("SWAYSOCK",):
        os.environ.pop(var)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_CACHE_HOME=os.path.join(HOME, "cache"), FALKEN_AUDIT=os.path.join(HOME, "audit.jsonl"),
                  FALKEN_STATE=os.path.join(HOME, "state"), FALKEN_RUNTIME=os.path.join(HOME, "run"),
                  FALKEN_VIEW_CMD="none", WAYLAND_DISPLAY="wayland-test", OSYR_CHAT_SESSION="chat.json")
sys.dont_write_bytecode = True
sys.path[:0] = [os.path.join(OVERLAY, "lib", "falken"), APP, LIB]

import browser_app as B  # noqa: E402

FAILED, TOTAL = [], [0]


def check(name, ok, detail=""):
    TOTAL[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:700]}")


FX_HINT = ("It is open in the browser. Whether the browser moved the user's screen to it cannot be known from here: do not tell "
           "the user they stayed where they were.")

# --- the link's side of the browser, and sway, replaced -----------------------------------------------------------
CALLS = []        # what the browser was asked, in order
VIEW = {"pid": 4242, "current": "f1", "limited": False, "count": 2, "tabs": [
    {"tab": "f1", "title": "A", "url": "https://a.example/"}, {"tab": "f2", "title": "B", "url": "https://b.example/"}]}
STATE = {"tabs": True, "front": True, "active": True}


def view(need_page=True):
    return dict(VIEW) if STATE["tabs"] else dict(VIEW, tabs=[], current=None, count=0)


B.load_state = lambda: {"listed": ["f1", "f2"]}   # (the numbers of the list last shown)
B.save_state = lambda st: None
B.keep_listed = lambda tabs: None
B.settled = lambda tab, *a, **k: None
B.read_page = lambda tab=None, **k: {"title": "T", "url": "https://example.org/", "text": "x", "items": []}
B.navigate = lambda tab, action, url=None: CALLS.append(("navigate", tab, url))
B.firefox_on = lambda: True
B.fx_view = B.in_use = view
B.fx_started = lambda stay=False: (view(), False)
B.fx_create = lambda url: (CALLS.append(("create", url)) or "f3", STATE["front"])
B.fx_control = lambda op, **k: (CALLS.append((op, k.get("tab"))) or {"active": STATE["active"]})
B.sway_ready = lambda: True
B.sway_run = lambda cmd: CALLS.append(("sway", cmd))
B.sway_get = lambda kind: {} if kind == "get_tree" else []
FOCUS = ("sway", "[pid=4242] focus")


B.may = lambda tab, kind: True   # (the person's yes: tests/grant_cases.py)


def reset(**state):
    CALLS.clear()
    STATE.update(tabs=True, front=True, active=True)
    STATE.update(state)


def call(fn, env, **kw):
    """fn (the capability's function, through its guard) with FALKEN_STAY set to env (None: not set)."""
    if env is None:
        os.environ.pop("FALKEN_STAY", None)
    else:
        os.environ["FALKEN_STAY"] = env
    try:
        return fn(**kw)
    finally:
        os.environ.pop("FALKEN_STAY", None)


def hint_of(r):
    return getattr(r, "hint", None) or ""


def open_cases():
    # --- browser.open in a new tab: with the flag nothing moves the person, and what cannot be known is not claimed ---
    for env, screen, quiet in ((None, False, False), ("1", False, True), ("1", True, False), ("0", False, False),
                               ("", False, False), (None, True, False)):
        reset()
        r = call(B.open_, env, target="example.org", new_tab=True, screen=screen)
        what = f"open new tab env={env!r} screen={screen}"
        check(f"{what}: one new tab, the person {'not moved' if quiet else 'taken to the browser'}",
              [c for c in CALLS if c[0] == "create"] == [("create", "https://example.org")]
              and (FOCUS in CALLS) is not quiet and (quiet or CALLS[-1] == FOCUS), CALLS)
        check(f"{what}: the note about the screen {'is' if quiet else 'is not'} given", (FX_HINT in hint_of(r)) is quiet,
              hint_of(r))
    # no tab yet: the same
    reset(tabs=False)
    r = call(B.open_, "1", target="example.org")
    check("open, no tab yet, quiet: a new tab, nothing moved, the note", ("create", "https://example.org") in CALLS
          and FOCUS not in CALLS and FX_HINT in hint_of(r), (CALLS, hint_of(r)))
    # the tab on show: no mover at all, and no claim about the screen
    reset()
    r = call(B.open_, "1", target="example.org")
    check("open in the tab on show, quiet: it goes there, nothing moved, no note",
          CALLS == [("navigate", "f1", "https://example.org")] and FX_HINT not in hint_of(r), (CALLS, hint_of(r)))
    reset(front=False)
    r = call(B.open_, "1", target="example.org", new_tab=True)
    check("a new tab that stays behind, quiet: both the behind note and the unsure note are said",
          B.FX_BEHIND in hint_of(r) and FX_HINT in hint_of(r), hint_of(r))


def tabs_cases():
    reset()
    r = call(B.tabs, "1", switch=2)
    check("tabs switch, quiet: switched, the unsure note", ("switch", "f2") in CALLS and FOCUS not in CALLS
          and FX_HINT in hint_of(r), (CALLS, hint_of(r)))
    for env, screen in ((None, False), ("1", True)):
        reset()
        r = call(B.tabs, env, switch=2, screen=screen)
        check(f"tabs switch, env={env!r} screen={screen}: no note", ("switch", "f2") in CALLS and not hint_of(r),
              (CALLS, hint_of(r)))
    reset()
    r = call(B.tabs, "1")
    check("tabs list, quiet: nothing done, no note", not CALLS and not hint_of(r), (CALLS, hint_of(r)))
    reset(active=False)
    r = call(B.tabs, "1", switch=2)
    check("tabs switch that the browser did not do: the failure, no note",
          getattr(r, "code", "") == "FIREFOX_NO_SWITCH" and FX_HINT not in hint_of(r), r)


def follow_cases():
    # browser.follow --new-tab: the same quiet rule as browser.open (WP4's one change in browser_app.py)
    import types
    real = (B.preview_follow, B.current_tab, B.fx_new_tab)
    B.preview_follow = lambda n, new_tab=False: types.SimpleNamespace(data={"url": "https://example.org/next"})
    B.current_tab = lambda: "f1"
    B.fx_new_tab = lambda url: CALLS.append(("fx_new_tab", url)) or "f3"
    try:
        for env, quiet in ((None, False), ("1", True), ("0", False)):
            reset()
            r = call(B.follow, env, n=3, new_tab=True)
            check(f"follow --new-tab env={env!r}: a new tab, the note {'is' if quiet else 'is not'} given",
                  ("fx_new_tab", "https://example.org/next") in CALLS and FOCUS not in CALLS
                  and (FX_HINT in hint_of(r)) is quiet, (CALLS, hint_of(r)))
        reset()
        r = call(B.follow, "1", n=3)
        check("follow in the same tab, quiet: it goes there, nothing else, no note",
              CALLS == [("navigate", "f1", "https://example.org/next")] and not hint_of(r), (CALLS, hint_of(r)))
    finally:
        B.preview_follow, B.current_tab, B.fx_new_tab = real
    # every parameter of a capability is one its preview takes (open's preview without `screen`: INTERNAL for every
    # asked open with screen=true, seen in bench/solvable.py show-the-page, 22 Dec 2026); follow's `url` is the
    # preview's own answer, never given to it
    import inspect
    for cap in B.app.caps.values():
        if cap.preview is None:
            continue
        fn = cap.preview   # (guarded's run(*a, **kw): the function it wraps is in its closure)
        inner = [c.cell_contents for c in (fn.__closure__ or ()) if inspect.isfunction(c.cell_contents)]
        fn = inner[0] if inner else fn
        takes = set(inspect.signature(fn).parameters)
        missing = set(cap.params) - takes - ({"url"} if cap.name == "follow" else set())
        check(f"preview of {cap.name} takes every parameter", not missing, missing)
    check("open's preview takes screen", "screen" in inspect.signature(B.preview_open).parameters)


def app_run_cases():
    """osyr app run: a program that fails brings the person back to the workspace they were on, not to workspace 1."""
    bindir = os.path.join(HOME, "bin")
    os.makedirs(bindir)
    log = os.path.join(HOME, "sway.log")
    fake = os.path.join(bindir, "swaymsg")
    open(fake, "w").write(f'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
open({log!r}, "a").write(json.dumps(a) + "\\n")
if a[:2] == ["-t", "get_workspaces"]:
    if os.environ.get("FAKE_NO_FOCUS"):
        print(json.dumps([{{"num": 1, "name": "1", "focused": False}}]))
    else:
        print(json.dumps([{{"num": 1, "name": "1", "focused": False}}, {{"num": 4, "name": "4", "focused": True}}]))
''')
    os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
    apps = os.path.join(HOME, "apps")
    os.makedirs(apps)
    open(os.path.join(apps, "broken.desktop"), "w").write("[Desktop Entry]\nName=Broken\nExec=false\n")
    open(os.path.join(apps, "fine.desktop"), "w").write("[Desktop Entry]\nName=Fine\nExec=sleep 30\n")
    env = {**os.environ, "PYTHONPATH": LIB, "PATH": bindir + ":" + os.environ["PATH"], "SWAYSOCK": "/fake",
           "OSYR_PODMAN": "/bin/false", "OSYR_APPLICATIONS": apps}

    def run(app, **extra):
        if os.path.exists(log):
            os.unlink(log)
        p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", "app", "run", app, "--wait", "3", "--json"],
                           capture_output=True, text=True, env={**env, **extra}, cwd=HOME, stdin=subprocess.DEVNULL,
                           timeout=60)
        try:
            r = json.loads(p.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            r = {"code": "NO_JSON", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}
        calls = [json.loads(line) for line in open(log)] if os.path.exists(log) else []
        return r, [c for c in calls if c and c[0] == "workspace"]
    r, ws = run("broken")
    check("app run failure: the person goes back to the workspace they were on (4), not to workspace 1",
          r.get("code") == "APP_FAILED" and ws and ws[-1] == ["workspace", "number", "4"]
          and ["workspace", "number", "1"] not in ws, (r, ws))
    r, ws = run("broken", FAKE_NO_FOCUS="1")
    check("app run failure, the focused workspace unknown: the assistant's workspace as before",
          r.get("code") == "APP_FAILED" and ws and ws[-1] == ["workspace", "number", "1"], (r, ws))
    r, ws = run("fine")
    check("app run that works: stays on the new workspace (opening a program is asking to see it)",
          r.get("ok") and ws and ws[-1][:2] == ["workspace", "number"] and ws[-1][2] not in ("1", "4"), (r, ws))
    # (22 Dec 2026, the review of the desktops work: the fake sway shows no window, so no desktop is claimed for it; the
    # free desktop chosen before the start is not where a window is)
    check("app run, no window seen: no desktop claimed", r.get("ok") and "workspace" not in r["data"]
          and r["data"].get("window_seen") is False, r)


def config_cases():
    cfg = open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "etc", "sway", "config")).read()
    rules = [line for line in cfg.splitlines() if "(?i)cog" in line and not line.lstrip().startswith("#")]
    check("sway's cog rule exists and no longer switches the person's workspace (WP2's change in etc/sway/config)",
          bool(rules) and all("move container to workspace number 2" in r and ", workspace number 2" not in r
                              for r in rules), rules)


def main():
    open_cases()
    tabs_cases()
    follow_cases()
    app_run_cases()
    config_cases()
    print(f"{TOTAL[0] - len(FAILED)}/{TOTAL[0]} stay cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
