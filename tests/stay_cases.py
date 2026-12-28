#!/usr/bin/env python3
"""OSYR — acting without moving the person (docs/VOICE-ANYWHERE.md section 7, "voice anywhere"): the quiet mode of the
Falken browser (env FALKEN_STAY=1, the `screen` parameter), `osyr app run` coming back to the workspace the person was
on when the program fails, and the system's sway rule for cog.

Usage: tests/stay_cases.py     prints the cases that fail; exit code 1 if any.
No browser, no sway: the browser's engine layer and sway are replaced by recorders. Without FALKEN_STAY the browser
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
                  FALKEN_VIEW_CMD="none", WAYLAND_DISPLAY="wayland-test")
sys.dont_write_bytecode = True
sys.path[:0] = [os.path.join(OVERLAY, "lib", "falken"), APP, LIB]

import browser_app as B  # noqa: E402

FAILED, TOTAL = [], [0]


def check(name, ok, detail=""):
    TOTAL[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:700]}")


STAY_HINT = "It is open on workspace 2 (Super+2 shows it); the user stayed where they were."
FX_HINT = ("It is open in the browser. Whether the browser moved the user's screen to it cannot be known from here: do not tell "
           "the user they stayed where they were.")

# --- the browser's engine layer, replaced -------------------------------------------------------------------------
CALLS = []        # what the browser asked of the engine layer, in order
STATE = {"tabs": ["t1"], "current": "t1", "firefox": False, "fx_front": True, "fx_active": True}


def fake_state():
    return {"tabs": [{"id": t, "pid": 1000 + int(t[1:])} for t in STATE["tabs"]], "current": STATE["current"],
            "next": len(STATE["tabs"]) + 1}


def fake_start_tab(url, switch=True):
    CALLS.append(("start_tab", url, switch))
    tab = f"t{len(STATE['tabs']) + 1}"
    STATE["tabs"].append(tab)
    STATE["current"] = tab
    return tab


class Page(dict):
    pass


B.live_tabs = fake_state
B.load_tabs = lambda: dict(fake_state(), read=None)
B.save_tabs = lambda st: None
B.start_tab = fake_start_tab
B.settled = lambda tab, *a, **k: None
B.read_page = lambda tab=None, **k: {"title": "T", "url": "https://example.org/", "text": "x", "items": []}
B.navigate = lambda tab, action, url=None: CALLS.append(("navigate", tab, url))
B.show_tab = lambda tab, switch=True: CALLS.append(("show_tab", tab, switch))
B.focus = lambda tab: CALLS.append(("focus", tab))
B.firefox_on = lambda: STATE["firefox"]
B.in_use = lambda need_page=True: ("firefox", {"tabs": [{"tab": "fx1", "title": "A", "url": "https://a.example/"},
                                                        {"tab": "fx2", "title": "B", "url": "https://b.example/"}],
                                              "current": "fx1"}, None)
B.fx_view = lambda: {"tabs": [{"tab": "fx1", "title": "A", "url": "https://a.example/"},
                              {"tab": "fx2", "title": "B", "url": "https://b.example/"}], "current": "fx1"}
B.fx_create = lambda url: (CALLS.append(("fx_create", url)) or "fx3", STATE["fx_front"])
B.fx_control = lambda op, **k: (CALLS.append(("fx_control", op)) or {"active": STATE["fx_active"]})
B.is_fx = lambda t: isinstance(t, str) and t.startswith("fx")


B.may = lambda tab, kind: True   # (the person's yes: tests/grant_cases.py)


def reset(**state):
    CALLS.clear()
    STATE.update(tabs=["t1"], current="t1", firefox=False, fx_front=True, fx_active=True)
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


def caps():
    """The browser's capabilities by name (the functions the chat calls)."""
    return {"open": B.open_, "tabs": B.tabs}


def cog_cases():
    # --- browser.open, a new tab, cog ---
    for env, screen, expect_switch, hint in ((None, False, True, False), ("1", False, False, True),
                                             ("1", True, True, False), ("0", False, True, False),
                                             ("", False, True, False), (None, True, True, False)):
        reset()
        r = call(B.open_, env, target="example.org", new_tab=True, screen=screen)
        started = [c for c in CALLS if c[0] == "start_tab"]
        check(f"open new tab env={env!r} screen={screen}: the engine starts with switch={expect_switch}",
              started == [("start_tab", "https://example.org/", expect_switch)] or
              (len(started) == 1 and started[0][2] is expect_switch), CALLS)
        check(f"open new tab env={env!r} screen={screen}: the hint {'says' if hint else 'does not say'} the person stayed",
              (STAY_HINT in hint_of(r)) is hint, hint_of(r))
    # the first tab (nothing open): the same
    reset(tabs=[], current=None)
    r = call(B.open_, "1", target="example.org")
    check("open, no tab yet, quiet: started without switching, hint", [c[2] for c in CALLS if c[0] == "start_tab"]
          == [False] and STAY_HINT in hint_of(r), (CALLS, hint_of(r)))
    # navigating the tab on show: no mover at all, and no claim about where the tab is
    reset()
    r = call(B.open_, "1", target="example.org")
    check("open in the tab on show, quiet: nothing started, nothing shown, no hint",
          not [c for c in CALLS if c[0] in ("start_tab", "show_tab", "focus")] and STAY_HINT not in hint_of(r), CALLS)
    # --- browser.tabs switch ---
    reset(tabs=["t1", "t2"], current="t2")
    r = call(B.tabs, None, switch=1)
    check("tabs switch, no flag: as always (the person goes there)", ("show_tab", "t1", True) in CALLS
          and STAY_HINT not in hint_of(r), CALLS)
    reset(tabs=["t1", "t2"], current="t2")
    r = call(B.tabs, "1", switch=1)
    check("tabs switch, quiet: shown without moving the person, hint", ("show_tab", "t1", False) in CALLS
          and not [c for c in CALLS if c[0] == "focus"] and STAY_HINT in hint_of(r), (CALLS, hint_of(r)))
    reset(tabs=["t1", "t2"], current="t2")
    r = call(B.tabs, "1", switch=1, screen=True)
    check("tabs switch, quiet but screen=true: the person goes there, no hint", ("show_tab", "t1", True) in CALLS
          and STAY_HINT not in hint_of(r), (CALLS, hint_of(r)))
    reset(tabs=["t1", "t2"], current="t2")
    r = call(B.tabs, "1")
    check("tabs list, quiet: nothing shown, no hint", not [c for c in CALLS if c[0] in ("show_tab", "focus")]
          and not hint_of(r), (CALLS, hint_of(r)))


def firefox_cases():
    # The new tab of Firefox: what is certain is said, what is not is not claimed
    reset(firefox=True)
    r = call(B.open_, "1", target="example.org", new_tab=True)
    check("firefox new tab, quiet: the hint does not claim the person stayed (it cannot be known)",
          FX_HINT in hint_of(r) and STAY_HINT not in hint_of(r), hint_of(r))
    reset(firefox=True)
    r = call(B.open_, None, target="example.org", new_tab=True)
    check("firefox new tab, no flag: no stay hint at all", FX_HINT not in hint_of(r) and STAY_HINT not in hint_of(r),
          hint_of(r))
    reset(firefox=True)
    r = call(B.open_, "1", target="example.org", new_tab=True, screen=True)
    check("firefox new tab, quiet with screen=true: no stay hint", FX_HINT not in hint_of(r), hint_of(r))
    reset(firefox=True)
    r = call(B.open_, "1", target="example.org")
    check("firefox, same tab, quiet: no claim either way", FX_HINT not in hint_of(r) and STAY_HINT not in hint_of(r),
          hint_of(r))
    reset(firefox=True, fx_front=False)
    r = call(B.open_, "1", target="example.org", new_tab=True)
    check("firefox new tab behind, quiet: both the behind note and the unsure note are said",
          B.FX_BEHIND in hint_of(r) and FX_HINT in hint_of(r), hint_of(r))
    reset(firefox=True)
    r = call(B.tabs, "1", switch=2)
    check("firefox tabs switch, quiet: unsure note, never the stay hint", FX_HINT in hint_of(r)
          and STAY_HINT not in hint_of(r) and ("fx_control", "switch") in CALLS, (CALLS, hint_of(r)))
    reset(firefox=True)
    r = call(B.tabs, None, switch=2)
    check("firefox tabs switch, no flag: no hint", not hint_of(r), hint_of(r))
    reset(firefox=True)
    r = call(B.tabs, "1")
    check("firefox tabs list, quiet: no hint", not hint_of(r), hint_of(r))
    reset(firefox=True, fx_active=False)
    r = call(B.tabs, "1", switch=2)
    check("firefox tabs switch that Firefox did not do: the failure as before, no stay hint",
          getattr(r, "code", "") == "FIREFOX_NO_SWITCH" and STAY_HINT not in hint_of(r), r)


def follow_cases():
    # browser.follow --new-tab: the same quiet rule as browser.open (WP4's one change in browser_app.py)
    import types
    real = (B.preview_follow, B.current_tab, B.fx_new_tab)
    B.preview_follow = lambda n, new_tab=False: types.SimpleNamespace(data={"url": "https://example.org/next"})
    B.current_tab = lambda: STATE["current"]
    B.fx_new_tab = lambda url: CALLS.append(("fx_new_tab", url)) or "fx3"
    try:
        for env, switch, hint in ((None, True, False), ("1", False, True), ("0", True, False)):
            reset()
            r = call(B.follow, env, n=3, new_tab=True)
            check(f"follow --new-tab env={env!r}: the engine starts with switch={switch}",
                  [c for c in CALLS if c[0] == "start_tab"] == [("start_tab", "https://example.org/next", switch)],
                  CALLS)
            check(f"follow --new-tab env={env!r}: the hint {'says' if hint else 'does not say'} the person stayed",
                  (STAY_HINT in hint_of(r)) is hint, hint_of(r))
        reset()
        r = call(B.follow, "1", n=3)
        check("follow in the same tab, quiet: nothing started or shown, no hint",
              not [c for c in CALLS if c[0] in ("start_tab", "show_tab", "focus")] and not hint_of(r), (CALLS, hint_of(r)))
        reset(firefox=True)
        r = call(B.follow, "1", n=3, new_tab=True)
        check("follow --new-tab in Firefox, quiet: the unsure note, never the stay hint",
              ("fx_new_tab", "https://example.org/next") in CALLS and FX_HINT in hint_of(r)
              and STAY_HINT not in hint_of(r), (CALLS, hint_of(r)))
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


def placing_cases():
    # place_new_tab: the person goes with the new tab only without the quiet mode (real show_command on a made-up tree)
    said = []
    def make_tree():
        win = {"id": 101, "type": "con", "app_id": "falken-browser.t1", "name": "t1", "nodes": [], "floating_nodes": [],
               "focus": [], "pid": 1001}
        return {"id": 1, "type": "root", "nodes": [{"id": 2, "type": "output", "name": "o", "nodes": [
            {"id": 11, "type": "workspace", "name": "1", "nodes": [{"id": 50, "app_id": "foot", "nodes": [],
                                                                     "focus": []}], "floating_nodes": [], "focus": [50]},
            {"id": 12, "type": "workspace", "name": "2", "nodes": [], "floating_nodes": [], "focus": [],
             "rect": {"width": 1280, "height": 752}},
            {"id": 13, "type": "workspace", "name": "3", "nodes": [win], "floating_nodes": [], "focus": [101]}],
            "focus": [11, 13, 12]}], "focus": [2]}
    tree = make_tree()
    workspaces = [{"name": "1", "focused": True, "visible": True}, {"name": "2", "focused": False, "visible": False},
                  {"name": "3", "focused": False, "visible": True}]

    def fake_run(cmd):
        said.append(cmd)
        if "move container to workspace number 2" in cmd:   # (sway moves it: the tree after)
            ws = tree["nodes"][0]["nodes"]
            ws[1]["nodes"].append(ws[2]["nodes"].pop())
    saved = {k: getattr(B, k) for k in ("sway_get", "sway_ready", "sway_run", "show_tab")}
    B.sway_ready = lambda: True
    B.sway_get = lambda kind: tree if kind == "get_tree" else workspaces
    B.sway_run = fake_run

    def real_show_tab(tab, switch=True):
        cmd = B.show_command(tree, workspaces, tab, switch)
        if cmd:
            said.append(cmd)
    B.show_tab = real_show_tab
    try:
        ok = B.place_new_tab("t1", 1001, switch=False)
        text = " ; ".join(said)
        check("place_new_tab quiet: moved to workspace 2, never a workspace switch nor a focus",
              ok and "move container to workspace number 2" in text and "workspace number 2;" not in text
              and "focus" not in text, said)
        said.clear()
        tree.update(make_tree())
        ok = B.place_new_tab("t1", 1001)
        text = " ; ".join(said)
        check("place_new_tab as always: the person goes to workspace 2 and the tab has the focus",
              ok and "workspace number 2" in text and "[con_id=101] focus" in text, said)
    finally:
        for k, v in saved.items():
            setattr(B, k, v)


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
    cog_cases()
    firefox_cases()
    follow_cases()
    placing_cases()
    app_run_cases()
    config_cases()
    print(f"{TOTAL[0] - len(FAILED)}/{TOTAL[0]} stay cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
