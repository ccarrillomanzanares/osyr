#!/usr/bin/env python3
"""OSYR — `osyr app move|where` and `osyr app run --desktop` (osyr/app.py, osyr/desks.py) against a pretend sway.

Usage: tests/app_desktop_cases.py     prints the cases that fail; exit code 1 if any.

A real failure of 22 Dec 2026 (v0.71.0, a laptop with a monitor): asked to open the browser "on desktop 2", the model
said it was there; the window was on desktop 4 and the result said nothing of desktops. The commands here put a
program on the desktop the person names and say where its window really is, read again from sway's tree: a sway that
answers success and moves nothing (the 2014 laptop's radeon driver did that to outputs) gives APP_MOVE_FAILED with the
desktop the window is still on, never "done". The pretend sway is in this file; one case runs the swaymsg double of
tests/doubles (hw.py, desktop.stuck). Nothing real runs; invented programs; a window title holds a "secret" that must
never come out (titles can hold private text).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(HERE, "..", "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
sys.path.insert(0, LIB)
TMP = tempfile.mkdtemp(prefix="osyr-appdesk-")
os.environ["XDG_STATE_HOME"] = os.path.join(TMP, "state")
os.environ["XDG_CONFIG_HOME"] = os.path.join(TMP, "config")
os.environ["HOME"] = TMP
os.environ["SWAYSOCK"] = "/nonexistent/sway-ipc.sock"
os.environ["WAYLAND_DISPLAY"] = "wayland-test"
from osyr import app, cli, desks, front  # noqa: E402

FAILED, COUNT = [], [0]
SECRET = "Bank of Nowhere - balance 4,812"     # a window title: never in a result or the log


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


class Sway:
    """Screens, desktops and windows; answers get_tree, get_workspaces, get_outputs and the commands osyr app sends."""

    def __init__(self):
        self.outputs = [{"name": "eDP-1", "active": True}, {"name": "HDMI-A-1", "active": True}]
        # desktop name -> output; shown: output -> desktop on view; focused: the desktop in front
        self.desks = {"1": "HDMI-A-1", "2": "eDP-1", "4": "HDMI-A-1"}
        self.shown = {"HDMI-A-1": "1", "eDP-1": "2"}
        self.focused = "1"
        self.windows = []           # {"id", "pid", "app_id", "ws", "floating"}
        self.stuck = False          # move answers success, nothing moves
        self.sent = []
        self.next_id = 200

    def add(self, pid, app_id, ws, floating=False):
        self.next_id += 1
        self.windows.append({"id": self.next_id, "pid": pid, "app_id": app_id, "ws": ws, "floating": floating})
        self.desks.setdefault(ws, self.desks.get(self.focused, "eDP-1"))
        return self.next_id

    def go(self, name):
        if name not in self.desks:
            self.desks[name] = self.desks.get(self.focused, "eDP-1")
        self.focused = name
        self.shown[self.desks[name]] = name

    def tree(self):
        outs = []
        for o in self.outputs:
            wss = []
            for name, out in sorted(self.desks.items()):
                if out != o["name"]:
                    continue
                here = [w for w in self.windows if w["ws"] == name]
                node = lambda w: {"id": w["id"], "type": "floating_con" if w["floating"] else "con", "pid": w["pid"],
                                  "app_id": w["app_id"], "name": SECRET, "nodes": [], "floating_nodes": []}
                wss.append({"id": 1000 + len(wss) + 10 * len(outs), "type": "workspace", "name": name,
                            "num": int(name) if name.isdigit() else -1,
                            "nodes": [node(w) for w in here if not w["floating"]],
                            "floating_nodes": [node(w) for w in here if w["floating"]]})
            outs.append({"id": 50 + len(outs), "type": "output", "name": o["name"], "nodes": wss, "floating_nodes": []})
        scratch = [w for w in self.windows if w["ws"] == "__i3_scratch"]
        outs.insert(0, {"id": 40, "type": "output", "name": "__i3", "nodes": [
            {"id": 41, "type": "workspace", "name": "__i3_scratch", "num": -1, "nodes": [],
             "floating_nodes": [{"id": w["id"], "type": "floating_con", "pid": w["pid"], "app_id": w["app_id"],
                                 "name": SECRET, "nodes": [], "floating_nodes": []} for w in scratch]}]})
        return {"id": 1, "type": "root", "nodes": outs, "floating_nodes": []}

    def workspaces(self):
        live = {w["ws"] for w in self.windows} | {self.focused} | set(self.shown.values())
        return [{"num": int(n) if n.isdigit() else -1, "name": n, "output": o, "focused": n == self.focused,
                 "visible": self.shown.get(o) == n} for n, o in sorted(self.desks.items()) if n in live]

    def __call__(self, *args):
        args = list(args)
        if args[:1] == ["-t"]:
            kind = args[1]
            if kind == "get_tree":
                return True, json.dumps(self.tree())
            if kind == "get_workspaces":
                return True, json.dumps(self.workspaces())
            if kind == "get_outputs":
                return True, json.dumps(self.outputs)
            return False, "unknown"
        self.sent.append(" ".join(args))
        m = re.fullmatch(r"\[con_id=(\d+)\]", args[0])
        if m and args[1:5] == ["move", "container", "to", "workspace"]:
            name = args[6] if args[5] == "number" else args[5]
            w = next((x for x in self.windows if x["id"] == int(m[1])), None)
            if w and not self.stuck:
                if name not in self.desks:
                    self.desks[name] = self.desks.get(self.focused, "eDP-1")
                w["ws"] = name
            return True, '[{"success": true}]'
        if args[:1] == ["workspace"]:
            self.go(args[2] if args[1] == "number" else args[1])
            return True, '[{"success": true}]'
        return True, '[{"success": true}]'


SWAY = Sway()
desks.sway = lambda *a: SWAY(*a)
desks.SLEEP = lambda s: None
desks.VERIFY_WAIT = 0.05


def app_sway(*args):
    ok, out = SWAY(*args)
    return out if ok else None


app.sway = app_sway
CHAT_PID = 4242
GIMP_PID, VLC_PID, FX_PID, TAB_PID = 5001, 5002, 5003, 5004
APPS = [{"id": "gimp", "name": "GIMP", "where": "system", "exec": "gimp %F", "terminal": False},
        {"id": "vlc", "name": "VLC", "where": "box", "exec": "vlc %U", "terminal": False},
        {"id": "osyr-other-browser", "name": "Other browser", "where": "system", "exec": "/usr/lib/osyr/osyr-other-browser",
         "terminal": False}]
RUNNING = {"gimp": [GIMP_PID], "osyr-other-browser": [FX_PID]}
app.all_apps = lambda: [dict(a) for a in APPS]
app.box_processes = lambda: []
app.pids = lambda a, in_box=None, mine=None: list(RUNNING.get(a["id"], []))
app.other_browser_state = lambda: ("installed", bool(RUNNING.get("osyr-other-browser")))
app.builtin = lambda: [{"id": "browser", "name": "Browser", "where": "falken", "about": "the web"}]
front.ancestors = lambda pid, limit=64: [pid, 4000, CHAT_PID]


def classify(n):
    if str(n.get("app_id")).startswith("falken-browser.t") and n.get("pid") == TAB_PID:
        return "browser", {"app": "browser", "tab": "t1"}
    if n.get("app_id") == "falken-passwords":
        return "own", {"app": None}
    if n.get("app_id") == "osyr-other-browser":
        return "firefox", {"app": "firefox"}
    if n.get("app_id") == "foot":
        return "terminal", {"app": None}
    return "program", {"app": {"gimp": "GIMP", "vlc": "VLC"}.get(n.get("app_id"))}


front.classify = classify


def desk():
    """The desk of the failure: desktops 1 and 4 on the monitor, 2 on the laptop; the chat on 1, GIMP on 4, OSYR's
    browser's tab on 2."""
    SWAY.__init__()
    SWAY.add(CHAT_PID, "foot", "1")
    SWAY.add(GIMP_PID, "gimp", "4")
    SWAY.add(TAB_PID, "falken-browser.t1", "2")
    RUNNING.clear()
    RUNNING.update({"gimp": [GIMP_PID]})


class A:
    def __init__(self, **k):
        self.__dict__.update(k)


def gimp():
    return next(w for w in SWAY.windows if w["pid"] == GIMP_PID)


def no_secret(name, r):
    text = json.dumps(r.as_dict()) + (r.text or "") + (r.say or "") + (r.hint or "")
    check(name + ": no window title in the result", SECRET not in text)


def cases_target():
    desk()
    v = desks.look()
    for said, want in (("4", ("4", False)), ("5", ("5", True)), ("desktop 2", ("2", False)), ("escritorio 2", ("2", False)),
                       ("workspace number 4", ("4", False)), ("the desktop 1", ("1", False)), ("monitor", ("1", False)),
                       ("laptop", ("2", False)), ("2.", ("2", False))):
        t, why = desks.target(v, said)
        check(f"target {said!r}", t is not None and (t.label, t.new) == want, (t and (t.label, t.new), why))
    for said, why_want in (("12", "range"), ("0", "range"), ("7", "range"), ("kitchen", "bad"), ("", "bad"), ("__i3_scratch", "bad"),
                           ("3; exec rm", "bad")):
        t, why = desks.target(v, said)
        check(f"target {said!r} refused ({why_want})", t is None and why == why_want, (t, why))
    SWAY.outputs[0]["active"] = False
    t, why = desks.target(desks.look(), "laptop")
    check("target: a screen that is off", t is None and why == "screen_off", why)


def cases_split():
    for words, want in ((["Other", "browser", "3"], ("Other browser", "3")), (["gimp", "to", "desktop", "2"], ("gimp", "desktop 2")),
                        (["gimp", "monitor", "2"], ("gimp", "monitor 2")), (["front", "4"], ("front", "4")),
                        (["gimp"], (None, None)), (["Other browser", "al", "2"], ("Other browser", "2"))):
        check(f"split_move {words}", app.split_move(words) == want, app.split_move(words))


def cases_move():
    desk()
    r = app.move(A(words=["gimp", "2"]))
    check("move: ok", r.ok and r.code == "OK", r.as_dict())
    check("move: the data say where it is now", r.data.get("desktop") == "2" and r.data.get("screen") == "laptop"
          and r.data.get("desktop_shown") is True and r.data.get("moved") is True, r.data)
    check("move: the window is really there", gimp()["ws"] == "2")
    check("move: the view did not move ('move' does not show it)", SWAY.focused == "1"
          and not any(s.startswith("workspace") for s in SWAY.sent), SWAY.sent)
    check("move: the text says the place", "desktop 2" in r.text and "laptop" in r.text, r.text)
    no_secret("move", r)
    r = app.move(A(words=["gimp", "2"]))
    check("move again: already there", r.ok and r.data.get("moved") is False and "already" in r.text, r.text)
    # to a desktop that does not exist yet (Super+Shift+5 would make it)
    r = app.move(A(words=["GIMP", "to", "desktop", "5"]))
    check("move: a new desktop 1-5 is made", r.ok and r.data.get("desktop") == "5" and gimp()["ws"] == "5", r.as_dict())
    # the monitor: the desktop shown there
    r = app.move(A(words=["gimp", "monitor"]))
    check("move: to a screen = the desktop shown there", r.ok and r.data.get("desktop") == "1"
          and r.data.get("screen") == "monitor", r.as_dict())


def cases_stuck():
    desk()
    SWAY.stuck = True
    r = app.move(A(words=["gimp", "2"]))
    check("stuck: APP_MOVE_FAILED, never ok", not r.ok and r.code == "APP_MOVE_FAILED", r.as_dict())
    check("stuck: says where it still is", r.data.get("desktop") == "4" and r.data.get("screen") == "monitor"
          and r.data.get("asked") == "2" and r.data.get("moved") is False, r.data)
    check("stuck: the text never says it is on 2", "still on desktop 4" in r.text and "now on desktop 2" not in r.text, r.text)
    check("stuck: the hint says to tell where it is", "not where it was asked" in (r.hint or ""), r.hint)
    check("stuck: the spoken answer says it could not", "could not" in (r.say or "") and "desktop 4" in r.say, r.say)
    no_secret("stuck", r)


def cases_refusals():
    desk()
    for words, code in ((["gimp", "12"], "APP_NO_DESKTOP"), (["gimp", "kitchen"], "APP_NO_DESKTOP"),
                        (["vlc", "2"], "APP_NOT_RUNNING"), (["photoshop", "2"], "APP_NOT_FOUND"), (["gimp"], "BAD_ARGS")):
        SWAY.sent.clear()
        r = app.move(A(words=words))
        check(f"refused {words}: {code}", not r.ok and r.code == code, r.as_dict())
        check(f"refused {words}: nothing sent to sway", not SWAY.sent, SWAY.sent)
    # OSYR's browser lives on desktop 2: elsewhere is refused with the way to see it on another screen
    SWAY.sent.clear()
    r = app.move(A(words=["browser", "4"]))
    check("browser elsewhere: APP_DESKTOP_FIXED", not r.ok and r.code == "APP_DESKTOP_FIXED" and r.data.get("desktop") == "2"
          and "screen move 2" in (r.hint or "") and not SWAY.sent, (r.as_dict(), SWAY.sent))
    r = app.move(A(words=["browser", "2"]))
    check("browser to 2: already there", r.ok and r.data.get("moved") is False, r.as_dict())
    # a window that claims the browser's id from another process is not the browser
    SWAY.windows = [w for w in SWAY.windows if w["pid"] != TAB_PID]
    SWAY.add(9999, "falken-browser.t1", "3")
    r = app.move(A(words=["browser", "2"]))
    check("a fake browser window is not the browser", not r.ok and r.code == "APP_NOT_RUNNING", r.as_dict())
    SWAY.outputs[0]["active"] = False
    r = app.move(A(words=["gimp", "laptop"]))
    check("to a screen that is off: APP_NO_DESKTOP", not r.ok and r.code == "APP_NO_DESKTOP" and "off" in r.text, r.as_dict())


def cases_chat_front():
    desk()
    r = app.move(A(words=["chat", "2"]))
    chat = next(w for w in SWAY.windows if w["pid"] == CHAT_PID)
    check("chat: moved", r.ok and chat["ws"] == "2" and r.data.get("desktop") == "2", r.as_dict())
    check("chat: the view goes with it (the conversation stays in sight)", SWAY.focused == "2"
          and "screen went with it" in (r.hint or ""), (SWAY.focused, r.hint))
    # front: the window focused last that is not the chat
    desk()
    front.query = lambda excluded, how="fallback", tree=None, chat_pids=None: front.Snapshot(
        con=gimp()["id"], pid=GIMP_PID, start=None, app_id="gimp", klass="", workspace="4", output="HDMI-A-1",
        title=SECRET, at=0.0, how=how)
    r = app.move(A(words=["front", "2"]))
    check("front: the window in front moved", r.ok and gimp()["ws"] == "2" and r.data.get("id") == "front"
          and r.data.get("name") == "GIMP", r.as_dict())
    no_secret("front", r)
    front.query = lambda *a, **k: None
    r = app.move(A(words=["front", "2"]))
    check("front: none", not r.ok and r.code == "APP_FRONT_NONE", r.as_dict())
    vault = SWAY.add(4300, "falken-passwords", "1", floating=True)
    front.query = lambda *a, **k: front.Snapshot(con=vault, pid=4300, start=None, app_id="falken-passwords", klass="",
                                                 workspace="1", output="", title="", at=0.0, how="fallback")
    SWAY.sent.clear()
    r = app.move(A(words=["front", "3"]))
    check("front: OSYR's own window is not moved", not r.ok and r.code == "APP_OWN_WINDOW" and not SWAY.sent, r.as_dict())


def cases_where():
    desk()
    RUNNING["osyr-other-browser"] = [FX_PID]
    SWAY.add(FX_PID, "osyr-other-browser", "4")
    r = app.where(A(app=["gimp"]))
    check("where gimp", r.ok and r.data.get("desktop") == "4" and r.data.get("screen") == "monitor"
          and r.data.get("desktop_shown") is False, r.as_dict())
    check("where gimp: the text", "desktop 4" in r.text and "monitor" in r.text and "Super+4" in r.text, r.text)
    r = app.where(A(app=["Firefox"]))
    check("where Firefox = the Other browser", r.ok and r.data.get("id") == "osyr-other-browser"
          and r.data.get("desktop") == "4", r.as_dict())
    r = app.where(A(app=["browser"]))
    check("where browser = OSYR's browser, desktop 2 on the laptop", r.ok and r.data.get("desktop") == "2"
          and r.data.get("screen") == "laptop", r.as_dict())
    r = app.where(A(app=[]))
    rows = {x["desktop"]: x for x in r.data.get("desktops", [])}
    check("where alone: every desktop with its screen", set(rows) >= {"1", "2", "4"} and rows["2"]["screen"] == "laptop"
          and rows["4"]["screen"] == "monitor", r.data)
    check("where alone: the chat, the browser, the programs by name", "the chat" in rows["1"]["programs"]
          and "the browser" in rows["2"]["programs"] and "GIMP" in rows["4"]["programs"]
          and "Other browser" in rows["4"]["programs"], rows)
    no_secret("where alone", r)
    # several windows on two desktops: all said
    SWAY.add(GIMP_PID, "gimp", "2", floating=True)
    r = app.where(A(app=["gimp"]))
    check("where: windows on two desktops are both said", len(r.data.get("windows", [])) == 2
          and r.data.get("desktop") == "4", r.as_dict())
    # the list
    r = app.listing(None)
    g = next(a for a in r.data["applications"] if a["id"] == "gimp")
    check("list: desktops and screens of a running program", g.get("desktops") == ["2", "4"]
          and g.get("screens") == ["laptop", "monitor"], g)
    v = next(a for a in r.data["applications"] if a["id"] == "vlc")
    check("list: nothing added for one that is not running", "desktops" not in v, v)
    b = next(a for a in r.data["built_in"] if a["id"] == "browser")
    check("list: OSYR's browser's desktop", b.get("desktops") == ["2"], b)
    check("list: the text says it", "running (desktop 2, 4" in r.text, r.text)
    check("list: the hint names where", "osyr app where" in (r.hint or ""), r.hint)


class FakeProc:
    """subprocess.Popen for 'osyr app run': a program that stays open and whose window opens where `opens` says."""
    opens = None        # None: on the desktop in front; a name: there; "never": no window
    count = 0

    def __init__(self, cmd, **kw):
        FakeProc.count += 1
        self.pid = 6000 + FakeProc.count
        self.returncode = None
        self.stderr = None
        RUNNING["gimp"] = [self.pid]
        if FakeProc.opens != "never":
            SWAY.add(self.pid, "gimp", FakeProc.opens or SWAY.focused)

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired("x", timeout)


def no_gimp():
    """The desk with GIMP not open yet."""
    desk()
    RUNNING.pop("gimp", None)
    SWAY.windows = [w for w in SWAY.windows if w["pid"] != GIMP_PID]


def cases_run():
    real = subprocess.Popen
    subprocess.Popen = FakeProc
    saved_wait = app.WINDOW_WAIT
    app.WINDOW_WAIT = 0.1
    try:
        no_gimp()
        FakeProc.opens = None
        r = app.run(A(app="gimp", file=[], wait=0, desktop="2"))
        check("run --desktop 2: ok, on 2, shown", r.ok and r.data.get("desktop") == "2" and r.data.get("desktop_shown") is True
              and r.data.get("screen") == "laptop", r.as_dict())
        check("run --desktop 2: the view went there", SWAY.focused == "2", SWAY.focused)
        check("run --desktop 2: the text", "is open on desktop 2" in r.text, r.text)
        # it opens elsewhere and sway moves nothing: said, never "on 2"
        no_gimp()
        SWAY.stuck, FakeProc.opens = True, "5"
        r = app.run(A(app="gimp", file=[], wait=0, desktop="2"))
        check("run --desktop, stuck: APP_MOVE_FAILED with the real place", not r.ok and r.code == "APP_MOVE_FAILED"
              and r.data.get("desktop") == "5" and r.data.get("opened") is True and r.data.get("asked") == "2", r.as_dict())
        check("run --desktop, stuck: the text", "it is on desktop 5" in r.text and "open on desktop 2" not in r.text, r.text)
        # no such desktop: refused before anything starts
        no_gimp()
        before = FakeProc.count
        r = app.run(A(app="gimp", file=[], wait=0, desktop="99"))
        check("run --desktop 99: refused, nothing started", not r.ok and r.code == "APP_NO_DESKTOP" and FakeProc.count == before,
              r.as_dict())
        # without --desktop: the place the window really is, not the free desktop chosen before (3 said, 4 real)
        no_gimp()
        FakeProc.opens = "6"
        r = app.run(A(app="gimp", file=[], wait=0, desktop=None))
        check("run: the verified desktop, not the chosen one", r.ok and r.data.get("workspace") == 6
              and r.data.get("desktop") == "6" and "workspace 6" in r.text, r.as_dict())
        check("run: the hint names app move and where", "osyr app move gimp <desktop>" in (r.hint or "") and "osyr app where gimp" in (r.hint or ""), r.hint)
        # no window within the wait: not claimed
        no_gimp()
        FakeProc.opens = "never"
        r = app.run(A(app="gimp", file=[], wait=0, desktop=None))
        check("run: no window seen, said so in the data", r.ok and r.data.get("window_seen") is False
              and "desktop" not in r.data, r.as_dict())
        r = app.run(A(app="gimp", file=[], wait=0, desktop="2"))
        check("run --desktop, no window: APP_WINDOW_LATE", not r.ok and r.code == "APP_WINDOW_LATE"
              and r.data.get("opened") is True, r.as_dict())
        # the Other browser: no free desktop chosen here (its launcher chooses one: doing both skipped one)
        no_gimp()
        SWAY.sent.clear()
        FakeProc.opens = "3"
        r = app.run(A(app="Other browser", file=[], wait=0, desktop=None))
        check("run Other browser: no 'workspace number' before the start", not any(s.startswith("workspace") for s in SWAY.sent),
              SWAY.sent)
    finally:
        subprocess.Popen = real
        app.WINDOW_WAIT = saved_wait
        FakeProc.opens = None


def cases_trace():
    desk()
    SWAY.stuck = True
    log = os.path.join(os.environ["XDG_STATE_HOME"], "osyr", "tools.log")
    try:
        os.unlink(log)
    except OSError:
        pass
    import io
    import contextlib
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        cli.main(["app", "move", "gimp", "2", "--json"])
        SWAY.stuck = False
        cli.main(["app", "move", "gimp", "2", "--json"])
        cli.main(["app", "move", "gimp", "12", "--json"])
    lines = [json.loads(x) for x in open(log, encoding="utf-8")] if os.path.exists(log) else []
    mv = [x for x in lines if x.get("tool") == "app move"]
    check("trace: three lines of app move", len(mv) == 3, lines)
    if len(mv) == 3:
        check("trace: the failed check", mv[0].get("code") == "APP_MOVE_FAILED" and "verify=failed" in mv[0].get("detail", ""), mv[0])
        check("trace: the move", mv[1].get("code") == "OK" and "app=gimp to=2 verify=ok" in mv[1].get("detail", ""), mv[1])
        check("trace: the refusal", mv[2].get("code") == "APP_NO_DESKTOP", mv[2])
    check("trace: no title", SECRET not in json.dumps(lines))


def cases_double():
    """The swaymsg double of tests/doubles (the bench's): desktop.stuck answers success and moves nothing."""
    doubles = os.path.join(HERE, "doubles")
    state = os.path.join(TMP, "doubles.json")
    sleeper = subprocess.Popen(["sleep", "60"])
    try:
        with open(state, "w") as f:
            json.dump({"displays": [
                {"name": "eDP-1", "make": "BOE", "model": "X", "serial": "Unknown", "active": True, "scale": 1.0, "x": 0, "y": 0,
                 "current_mode": {"width": 1920, "height": 1080, "refresh": 60000},
                 "modes": [{"width": 1920, "height": 1080, "refresh": 60000}]},
                {"name": "HDMI-A-1", "make": "Dell Inc.", "model": "U", "serial": "S", "active": True, "scale": 1.0, "x": 1920,
                 "y": 0, "current_mode": {"width": 1920, "height": 1080, "refresh": 60000},
                 "modes": [{"width": 1920, "height": 1080, "refresh": 60000}]}],
                "desktop": {"workspace": 1, "outputs": {"1": "HDMI-A-1", "4": "HDMI-A-1"}, "shown": {"eDP-1": 2},
                            "stuck": True},
                "box": {"opened": [{"app": "gimp", "pid": sleeper.pid, "workspace": 4}]}}, f)
        env = dict(os.environ, PATH=doubles + os.pathsep + os.environ["PATH"], OSYR_DOUBLES_STATE=state)
        code = ("import sys; sys.path.insert(0, %r)\nfrom osyr import desks\nv = desks.look()\nt, _ = desks.target(v, '2')\n"
                "ok, after, missing = desks.move([100], t)\n"
                "print(ok, after.where(after.find(100)), v.where(v.find(100)))" % LIB)
        out = subprocess.run([sys.executable, "-I", "-c", code], env=env, capture_output=True, text=True, timeout=60)
        check("double: stuck, the move is not taken for done", out.stdout.startswith("False {'desktop': '4', 'screen': 'monitor'"),
              (out.stdout, out.stderr[-300:]))
        with open(state) as f:
            s = json.load(f)
        s["desktop"]["stuck"] = False
        with open(state, "w") as f:
            json.dump(s, f)
        out = subprocess.run([sys.executable, "-I", "-c", code], env=env, capture_output=True, text=True, timeout=60)
        check("double: not stuck, it moves to 2 on the laptop", out.stdout.startswith("True {'desktop': '2', 'screen': 'laptop'"),
              (out.stdout, out.stderr[-300:]))
    finally:
        sleeper.kill()
        sleeper.wait()


def cases_falken():
    """The browser's open and a Falken view's result carry the place, from osyr/desks.py (data only)."""
    falken = os.path.join(HERE, "..", "board", "osyr", "rootfs-overlay", "usr", "lib", "falken")
    sys.path.insert(0, falken)
    from falken import host
    saved = desks.where_view
    desks.where_view = lambda name, view=None: {"desktop": "1", "screen": "monitor", "desktop_shown": True} if name == "mail" else {}
    try:
        check("view_place: from desks", host.view_place("mail") == {"desktop": "1", "screen": "monitor", "desktop_shown": True})
        desks.where_view = lambda *a, **k: 1 / 0
        check("view_place: a fault gives nothing", host.view_place("mail") == {})
    finally:
        desks.where_view = saved
    # the browser's open and tabs: the place of the engine's window, from desks.where_pid (22 Dec 2026: the real
    # conversation asked browser_tabs six times where the browser was)
    sys.path.insert(0, os.path.join(falken, "apps", "browser"))
    import browser_app as ba
    saved = (ba.sway_ready, desks.where_pid, ba.sway_get)
    ba.sway_ready = lambda: True
    ba.sway_get = lambda kind: {"nodes": []} if kind == "get_tree" else []
    desks.where_pid = lambda pid, **k: {"desktop": "4", "screen": "monitor", "desktop_shown": False} if pid == 77 else {}
    try:
        r = ba.with_place(ba.ok({"tabs": []}), 77)
        check("browser tabs: the place added", r.data == {"tabs": [], "desktop": "4", "screen": "monitor",
                                                          "desktop_shown": False}, r.data)
        r = ba.with_place(ba.fail("NO_SUCH_TAB", "x", {"tab": 9}), 77)
        check("browser tabs: nothing added to a failure", r.data == {"tab": 9}, r.data)
        check("browser: no window, nothing added", ba.desktop_fields(78) == {})
        desks.where_pid = lambda *a, **k: 1 / 0
        check("browser: a fault adds nothing", ba.desktop_fields(77) == {})
    finally:
        ba.sway_ready, desks.where_pid, ba.sway_get = saved
    # where_pid on the pretend sway
    desk()
    check("where_pid: the browser tab's window", desks.where_pid(TAB_PID) == {"desktop": "2", "screen": "laptop",
                                                                             "desktop_shown": True}, desks.where_pid(TAB_PID))
    SWAY.windows[-1]["ws"] = "__i3_scratch"
    check("where_pid: a tab in the scratchpad is on no desktop", desks.where_pid(TAB_PID) == {}, desks.where_pid(TAB_PID))
    check("where_pid: no such window", desks.where_pid(12345) == {})
    # with the caller's own answers (the browser): screens named from the tree's outputs
    SWAY.windows[-1]["ws"] = "2"
    got = desks.where_pid(TAB_PID, tree=SWAY.tree(), workspaces=SWAY.workspaces())
    check("where_pid: from a tree and workspaces given", got == {"desktop": "2", "screen": "laptop", "desktop_shown": True}, got)


def main():
    try:
        for fn in (cases_target, cases_split, cases_move, cases_stuck, cases_refusals, cases_chat_front, cases_where,
                   cases_run, cases_trace, cases_double, cases_falken):
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                check(f"{fn.__name__} ran", False, repr(e))
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"{COUNT[0] - len(FAILED)}/{COUNT[0]} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
