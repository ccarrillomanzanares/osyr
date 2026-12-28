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
import io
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
        self.stuck_ids = set()      # these windows only
        self.sent = []
        self.next_id = 200
        self.recent = []            # window ids, the one looked at last first (sway's "focus" lists)

    def add(self, pid, app_id, ws, floating=False):
        self.next_id += 1
        self.windows.append({"id": self.next_id, "pid": pid, "app_id": app_id, "ws": ws, "floating": floating})
        self.desks.setdefault(ws, self.desks.get(self.focused, "eDP-1"))
        return self.next_id

    def look_at(self, wid):
        self.recent = [wid] + [x for x in self.recent if x != wid]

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
        root = {"id": 1, "type": "root", "nodes": outs, "floating_nodes": []}
        rank = {w: i for i, w in enumerate(self.recent)}

        def best(n):
            kids = (n.get("nodes") or []) + (n.get("floating_nodes") or [])
            if not kids:
                return rank.get(n["id"], len(rank) + 1)
            n["focus"] = [k["id"] for k in sorted(kids, key=best)]
            return min(best(k) for k in kids)
        best(root)
        return root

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
            if w and not self.stuck and w["id"] not in self.stuck_ids:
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
        {"id": "osyr-browser", "name": "OSYR Browser", "where": "system", "exec": "/usr/lib/osyr/osyr-other-browser",
         "terminal": False}]
RUNNING = {"gimp": [GIMP_PID], "osyr-browser": [FX_PID]}
app.all_apps = lambda: [dict(a) for a in APPS]
app.box_processes = lambda: []
app.pids = lambda a, in_box=None, mine=None: list(RUNNING.get(a["id"], []))
app.other_browser_state = lambda: ("installed", bool(RUNNING.get("osyr-browser")))
app.builtin = lambda: [{"id": "browser", "name": "Browser", "where": "falken", "about": "the web"}]
front.ancestors = lambda pid, limit=64: [pid, 4000, CHAT_PID]


def classify(n):
    if str(n.get("app_id")).startswith("falken-browser.t") and n.get("pid") == TAB_PID:
        return "browser", {"app": "browser", "tab": "t1"}
    if n.get("app_id") == "falken-passwords":
        return "own", {"app": None}
    if n.get("app_id") == "osyr-browser":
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
    for words, want in ((["Other", "browser", "3"], ("Other browser", "3")), (["gimp", "to", "desktop", "2"], ("gimp", "2")),
                        (["gimp", "monitor", "2"], ("gimp", "monitor 2")), (["front", "4"], ("front", "4")),
                        (["gimp"], (None, None)), (["Other browser", "al", "2"], ("Other browser", "2")),
                        # (review L1: the words that only say "desktop number" are not the program's, in any language)
                        (["gimp", "to", "desktop", "number", "2"], ("gimp", "2")),
                        (["gimp", "sur", "le", "bureau", "2"], ("gimp", "2")),
                        (["Other", "browser", "a", "l'escriptori", "3"], ("Other browser", "3")),
                        (["vlc", "al", "escritorio", "número", "2"], ("vlc", "2")),
                        (["vlc", "na", "área", "de", "trabalho", "2"], ("vlc", "2")),
                        (["gimp", "auf", "Desktop", "2"], ("gimp", "2")),
                        (["gimp", "to", "the", "monitor", "2"], ("gimp", "monitor 2"))):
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


def cases_image_browser_names():
    """The name `app list` prints ("OSYR Browser") means the image's browser when the image has it; the Falken words
    stay OSYR's own."""
    kept = app.firefox_is_browser
    try:
        app.firefox_is_browser = lambda: True
        for name in ("OSYR Browser", "osyr browser", "the osyr browser", "OSYR's browser"):
            desk()
            RUNNING["osyr-browser"] = [FX_PID]
            SWAY.add(FX_PID, "osyr-browser", "4")
            r = app.where(A(app=name.split()))
            check(f"where {name} = the image's browser", r.ok and r.data.get("id") == "osyr-browser"
                  and r.data.get("desktop") == "4", r.as_dict())
            r = app.move(A(words=name.split() + ["3"]))
            check(f"move {name} moves the image's browser", r.ok and r.data.get("id") == "osyr-browser"
                  and r.data.get("desktop") == "3", r.as_dict())
        r = app.where(A(app=["falken", "browser"]))
        check("where falken browser = the Falken browser", r.ok and r.data.get("id") == "browser"
              and r.data.get("desktop") == "2", r.as_dict())
        app.firefox_is_browser = lambda: False
        r = app.where(A(app=["the", "osyr", "browser"]))
        check("where the osyr browser, image without it = the Falken browser",
              r.ok and r.data.get("id") == "browser", r.as_dict())
    finally:
        app.firefox_is_browser = kept
        RUNNING.pop("osyr-browser", None)


def cases_where():
    desk()
    RUNNING["osyr-browser"] = [FX_PID]
    SWAY.add(FX_PID, "osyr-browser", "4")
    r = app.where(A(app=["gimp"]))
    check("where gimp", r.ok and r.data.get("desktop") == "4" and r.data.get("screen") == "monitor"
          and r.data.get("desktop_shown") is False, r.as_dict())
    check("where gimp: the text", "desktop 4" in r.text and "monitor" in r.text and "Super+4" in r.text, r.text)
    r = app.where(A(app=["Firefox"]))
    check("where Firefox = the Other browser", r.ok and r.data.get("id") == "osyr-browser"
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
          and "OSYR Browser" in rows["4"]["programs"], rows)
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
    saved_wait = (app.WINDOW_WAIT, app.DESKTOP_WAIT, app.OTHER_BROWSER_LOOK)
    app.WINDOW_WAIT = app.DESKTOP_WAIT = app.OTHER_BROWSER_LOOK = 0.1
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
              and r.data.get("desktop") == "6" and "open on desktop 6" in r.text, r.as_dict())
        check("run: the hint names app move and where", "osyr app move gimp <desktop>" in (r.hint or "") and "osyr app where gimp" in (r.hint or ""), r.hint)
        # no window within the wait: not claimed
        no_gimp()
        FakeProc.opens = "never"
        r = app.run(A(app="gimp", file=[], wait=0, desktop=None))
        check("run: no window seen, said so in the data", r.ok and r.data.get("window_seen") is False
              and "desktop" not in r.data and "workspace" not in r.data, r.as_dict())
        # (review H2: no place in the text, the hint or the trace when no window was seen; the free desktop chosen
        # before the start is not where the window is)
        check("run: no window seen, no place said", "not appeared yet" in r.text and not re.search(r"desktop \d|workspace \d",
              r.text + (r.say or "")) and "Super+" not in (r.hint or "") and r.trace == "desktop=unknown window=late",
              (r.text, r.hint, r.say, r.trace))
        check("run: no window seen, never a second start", "Do not open it again" in (r.hint or "")
              and "osyr app where gimp" in (r.hint or ""), r.hint)
        # (review M5: with --desktop, up to DESKTOP_WAIT; then ok, not a failure, and no place)
        r = app.run(A(app="gimp", file=[], wait=0, desktop="2"))
        check("run --desktop, no window: ok, window_seen false, no place", r.ok and r.code == "OK"
              and r.data.get("window_seen") is False and r.data.get("opened") is True and r.data.get("asked") == "2"
              and "desktop" not in r.data and "desktop 2" not in r.text and "Do not open it again" in (r.hint or ""),
              r.as_dict())
        check("run --desktop waits longer for a slow computer", saved_wait[1] >= 15 and saved_wait[0] < saved_wait[1],
              saved_wait)
        # the Other browser: no free desktop chosen here (its launcher chooses one: doing both skipped one)
        no_gimp()
        SWAY.sent.clear()
        FakeProc.opens = "3"
        r = app.run(A(app="Other browser", file=[], wait=0, desktop=None))
        check("run Other browser: no 'workspace number' before the start", not any(s.startswith("workspace") for s in SWAY.sent),
              SWAY.sent)
    finally:
        subprocess.Popen = real
        app.WINDOW_WAIT, app.DESKTOP_WAIT, app.OTHER_BROWSER_LOOK = saved_wait
        FakeProc.opens = None


def cases_two_words():
    """`osyr app run Other browser` (22 Dec 2026, the owner's 2019 PC): the two words were taken as an application and a
    file (APP_NO_SUCH_FILE, "find it first"). The words together are the application when they name one."""
    a = A(app="Other", file=["browser"], wait=0, desktop=None)
    check("two words: Other browser is one name", app.name_in_words(a) and a.app == "Other browser" and a.file == [],
          a.__dict__)
    a = A(app="Other", file=["browser", "https://example.org"], wait=0, desktop=None)
    check("two words: the address stays a file", app.name_in_words(a) and a.app == "Other browser"
          and a.file == ["https://example.org"], a.__dict__)
    a = A(app="Mozilla", file=["Firefox"], wait=0, desktop=None)
    check("two words: Mozilla Firefox", app.name_in_words(a) and a.app == "Mozilla Firefox", a.__dict__)
    a = A(app="the", file=["browser"], wait=0, desktop=None)
    check("two words: the browser", app.name_in_words(a) and a.app == "the browser", a.__dict__)
    a = A(app="gimp", file=["holiday-photo.png"], wait=0, desktop=None)
    check("two words: a missing file is not joined to a name", not app.name_in_words(a) and a.app == "gimp", a.__dict__)
    r = app.run(A(app="gimp", file=["holiday-photo.png"], wait=0, desktop=None))
    check("two words: the hint says to quote or use the id", r.code == "APP_NO_SUCH_FILE" and "osyr app list" in (r.hint or "")
          and "in quotes" in (r.hint or "") and "osyr files find" in (r.hint or ""), r.as_dict())
    here = os.path.join(TMP, "notes.txt")
    open(here, "w").close()
    a = A(app="gimp", file=[here], wait=0, desktop=None)
    check("two words: a file that exists stays a file", not app.name_in_words(a) and a.file == [here], a.__dict__)


class Launcher:
    """subprocess.Popen for the Other browser's launcher (osyr/other_browser.py launch): it places its own window (on
    the desktop OSYR_OTHER_BROWSER_DESKTOP names, else `lands`) and then ends; a copy already running is only brought
    to the front. `ignores`: it puts the window on `lands` whatever it was told (a launcher that failed to move it)."""
    lands, ignores, envs, waits, count = "3", False, [], [], 0

    def __init__(self, cmd, env=None, **kw):
        Launcher.count += 1
        Launcher.envs.append(dict(env or {}))
        self.returncode, self.stderr = None, io.BytesIO(b"")
        have = [w for w in SWAY.windows if w["app_id"] == "osyr-browser"]
        if have:
            SWAY.look_at(have[0]["id"])
        else:
            asked = (env or {}).get(app.OTHER_BROWSER_DESKTOP_ENV)
            wid = SWAY.add(FX_PID, "osyr-browser", Launcher.lands if Launcher.ignores or not asked else asked)
            SWAY.look_at(wid)
            RUNNING["osyr-browser"] = [FX_PID]

    def wait(self, timeout=None):
        Launcher.waits.append(timeout)
        self.returncode = 0
        return 0


def cases_review_run():
    """The review of 22 Dec 2026: H1 (one placer for the Other browser), H3 (only a new window is the one opened),
    M6 (OSYR's own windows are never a program's)."""
    real = subprocess.Popen
    saved = (app.WINDOW_WAIT, app.DESKTOP_WAIT, app.OTHER_BROWSER_LOOK)
    app.WINDOW_WAIT = app.DESKTOP_WAIT = app.OTHER_BROWSER_LOOK = 0.1
    try:
        # H3: GIMP already open on 4; a second start opens a new window on the desktop in front: that one is said
        subprocess.Popen = FakeProc
        desk()
        FakeProc.opens = "5"
        r = app.run(A(app="gimp", file=[], wait=0, desktop=None))
        check("H3: the new window's desktop, not the old one's", r.ok and r.data.get("desktop") == "5", r.as_dict())
        # with --desktop only the new window is moved; the old one stays where the person left it
        desk()
        FakeProc.opens = "5"
        r = app.run(A(app="gimp", file=[], wait=0, desktop="2"))
        old = next(w for w in SWAY.windows if w["pid"] == GIMP_PID)
        check("H3: --desktop moves only the new window", r.ok and r.data.get("desktop") == "2" and old["ws"] == "4"
              and sum(1 for x in SWAY.sent if "move container" in x) == 1, (r.as_dict(), SWAY.sent))
        # no new window at all: never the old one's place
        desk()
        FakeProc.opens = "never"
        r = app.run(A(app="gimp", file=[], wait=0, desktop="2"))
        check("H3: no new window, the old one is not taken for it", r.ok and r.data.get("window_seen") is False
              and old["ws"] == "4" and not any("move container" in x for x in SWAY.sent), (r.as_dict(), SWAY.sent))
        # M6: a window of OSYR's own under the program's pid is never its window
        desk()
        SWAY.add(GIMP_PID, "falken-passwords", "3", floating=True)
        nodes = app.of_app(desks.look().windows, APPS[0], [])
        check("M6: OSYR's own window is not the program's", [n["app_id"] for n in nodes] == ["gimp"], nodes)
        r = app.where(A(app=["gimp"]))
        check("M6: where says only the program's", r.ok and "windows" not in r.data and r.data.get("desktop") == "4",
              r.as_dict())
        # H1: the Other browser's launcher is told the desktop and is the one placer; the place is read after it ends
        subprocess.Popen = Launcher
        for ignores in (False, True):
            no_gimp()
            Launcher.envs.clear()
            Launcher.waits.clear()
            Launcher.ignores = ignores
            SWAY.sent.clear()
            r = app.run(A(app="Other browser", file=[], wait=3, desktop="2"))
            fx = next(w for w in SWAY.windows if w["app_id"] == "osyr-browser")
            told = Launcher.envs[-1].get(app.OTHER_BROWSER_DESKTOP_ENV)
            check(f"H1: the launcher is told the desktop (ignores={ignores})", told == "2", Launcher.envs)
            check(f"H1: its end is waited for, up to its own 20 s (ignores={ignores})", Launcher.waits
                  and Launcher.waits[0] >= 22, Launcher.waits)
            check(f"H1: osyr app run never moves the launcher's window (ignores={ignores})",
                  not any("move container" in x for x in SWAY.sent), SWAY.sent)
            if not ignores:
                check("H1: placed by the launcher, said from sway", r.ok and r.data.get("desktop") == "2"
                      and fx["ws"] == "2" and "open on desktop 2" in r.text, r.as_dict())
            else:
                check("H1: the launcher put it elsewhere: the real place, never 'on 2'", not r.ok
                      and r.code == "APP_MOVE_FAILED" and r.data.get("desktop") == "3" and "desktop 3" in r.text
                      and "open on desktop 2" not in r.text, r.as_dict())
        Launcher.ignores = False
        # without --desktop: the launcher chooses; the place read after it ended, from sway
        no_gimp()
        Launcher.lands = "5"
        r = app.run(A(app="Firefox", file=[], wait=3, desktop=None))
        check("H1: without --desktop, nothing told, the place read after", r.ok and r.data.get("desktop") == "5"
              and app.OTHER_BROWSER_DESKTOP_ENV not in Launcher.envs[-1], (r.as_dict(), Launcher.envs[-1]))
        # already open: the launcher only brings it to the front; then app run moves it, and says it was open
        SWAY.sent.clear()
        r = app.run(A(app="Other browser", file=[], wait=3, desktop="2"))
        fx = next(w for w in SWAY.windows if w["app_id"] == "osyr-browser")
        check("H3: already open, moved to the desktop asked", r.ok and fx["ws"] == "2" and r.data.get("already_open") is True
              and "already open" in r.text and r.data.get("desktop") == "2", (r.as_dict(), SWAY.sent))
        r = app.run(A(app="Other browser", file=[], wait=3, desktop=None))
        check("H3: already open, without --desktop: where it is", r.ok and r.data.get("already_open") is True
              and r.text.startswith("OSYR Browser was already open: it is on desktop 2"), r.as_dict())
        Launcher.lands = "3"
    finally:
        subprocess.Popen = real
        app.WINDOW_WAIT, app.DESKTOP_WAIT, app.OTHER_BROWSER_LOOK = saved
        FakeProc.opens = None


def cases_review_launcher():
    """H1 in the launcher itself: the desktop it is told, and place() moving there by number or by name."""
    from osyr import other_browser as ob
    check("H1: the same variable on both sides", ob.DESKTOP_ENV == app.OTHER_BROWSER_DESKTOP_ENV)
    for said, want in (("2", 2), ("web", "web"), ("", None), ("3; exec rm -rf ~", None), ("0", None), ("__i3_scratch", None)):
        got = ob.asked_desktop({ob.DESKTOP_ENV: said} if said else {})
        check(f"H1: asked_desktop({said!r})", got == want, got)
    # the launcher's choice, run: the desktop it is told, else browser_desktop (2; a free one while cog's is there)
    class Child:
        pid, returncode = 4321, 0

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("x", timeout)
    placed, tree = [], {"app": "foot"}
    names = ("installed", "profile_dir", "cache_dir", "foreign_files", "say", "running", "place", "remind_at_launch",
             "trace", "log_path")
    kept = [getattr(ob, n) for n in names], ob.subprocess.Popen, app.sway, app.free_workspace, dict(os.environ)
    try:
        ob.installed = lambda: ("1", "/bin/false")
        ob.profile_dir = lambda home=None: os.path.join(TMP, "p")
        ob.cache_dir = lambda home, make=True: os.path.join(TMP, "c")
        ob.foreign_files, ob.say, ob.running = lambda env=None: [], lambda *a, **k: None, lambda *a, **k: None
        ob.place = lambda pid, ws, **k: placed.append(ws) or True
        ob.remind_at_launch, ob.trace = lambda: False, lambda *a, **k: None
        ob.log_path = lambda: os.path.join(TMP, "launcher.log")
        ob.subprocess.Popen = lambda *a, **k: Child()
        app.sway = lambda *a: json.dumps({"nodes": [{"type": "workspace", "num": 2, "nodes": [{"app_id": tree["app"]}]}]})
        app.free_workspace = lambda: 5
        os.environ.update(WAYLAND_DISPLAY="w", XDG_RUNTIME_DIR=TMP)
        os.environ.pop("OSYR_CHAT_SESSION", None)
        for told, there in (("4", "foot"), (None, "foot"), (None, "falken-browser.t1")):
            os.environ.pop(ob.DESKTOP_ENV, None)
            if told:
                os.environ[ob.DESKTOP_ENV] = told
            tree["app"] = there
            ob.launch([])
    finally:
        for n, v in zip(names, kept[0]):
            setattr(ob, n, v)
        ob.subprocess.Popen, app.sway, app.free_workspace = kept[1:4]
        os.environ.clear()
        os.environ.update(kept[4])
    check("H1: the launcher uses the desktop it is told, else the browser's", placed == [4, 2, 5], placed)
    check("H1: Firefox never sees the variable", ob.DESKTOP_ENV not in ob.clean_env({ob.DESKTOP_ENV: "2", "HOME": TMP}))
    sent = []
    saved = (app.sway_windows, app.sway, ob.trace)
    app.sway_windows = lambda: {91: {"pid": 77, "shell": "xdg", "ws": 4, "name": "4"}}
    app.sway = lambda *a: sent.append(" ".join(a)) or ""
    ob.trace = lambda *a, **k: None
    try:
        ob.place(77, 2, wait=0.5)
        check("H1: place() by number", sent[:2] == ["[con_id=91] move container to workspace number 2", "workspace number 2"], sent)
        sent.clear()
        ob.place(77, "web", wait=0.5)
        check("H1: place() by name", sent[:2] == ["[con_id=91] move container to workspace web", "workspace web"], sent)
        sent.clear()
        ob.place(77, 4, wait=0.5)
        check("H1: place() leaves it where it already is", not sent, sent)
    finally:
        app.sway_windows, app.sway, ob.trace = saved


def snap_of(w, start=111):
    return front.Snapshot(con=w["id"], pid=w["pid"], start=start, app_id=w["app_id"], klass="", workspace=w["ws"],
                          output="", title=SECRET, at=0.0, how="typed")


def cases_review_front():
    """M1: from the chat, 'front' is the window frozen when the request began; L5: "terminal" is not the chat, and
    "this window" with no other window in front is the chat."""
    saved = (front.query, front.start_time)
    front.start_time = lambda pid: 111
    # (the live focus is the chat's own window by now: never taken from the chat)
    front.query = lambda *a, **k: None
    try:
        desk()
        os.environ[front.FRONT_ENV] = front.to_env(snap_of(gimp()))
        check("M1: the env value holds no title", SECRET not in os.environ[front.FRONT_ENV])
        r = app.move(A(words=["front", "2"]))
        check("M1: the frozen window is moved", r.ok and gimp()["ws"] == "2" and r.data.get("name") == "GIMP", r.as_dict())
        # it closed, or its pid is another program now: refused, nothing sent
        desk()
        os.environ[front.FRONT_ENV] = front.to_env(snap_of(gimp(), start=222))
        SWAY.sent.clear()
        r = app.move(A(words=["the window in front", "2"]))
        check("M1: gone: APP_FRONT_GONE, nothing moved", not r.ok and r.code == "APP_FRONT_GONE" and not SWAY.sent
              and gimp()["ws"] == "4", r.as_dict())
        os.environ[front.FRONT_ENV] = "none"
        r = app.move(A(words=["front", "2"]))
        check("M1: no window was in front: APP_FRONT_NONE", not r.ok and r.code == "APP_FRONT_NONE", r.as_dict())
        r = app.move(A(words=["this", "window", "3"]))
        chat = next(w for w in SWAY.windows if w["pid"] == CHAT_PID)
        check("L5: 'this window' with none in front is the chat", r.ok and r.data.get("id") == "chat" and chat["ws"] == "3",
              r.as_dict())
        desk()
        os.environ[front.FRONT_ENV] = front.to_env(snap_of(gimp()))
        r = app.move(A(words=["this", "window", "5"]))
        check("L5: 'this window' is the frozen one when there is one", r.ok and gimp()["ws"] == "5", r.as_dict())
        os.environ.pop(front.FRONT_ENV)
        desk()
        SWAY.sent.clear()
        r = app.move(A(words=["terminal", "3"]))
        chat = next(w for w in SWAY.windows if w["pid"] == CHAT_PID)
        check("L5: 'terminal' is not the chat", r.data.get("id") != "chat" and chat["ws"] == "1", r.as_dict())
        check("M1: osyr-chat gives each `osyr app` call the frozen window",
              "os.environ[front.FRONT_ENV] = front.to_env(getattr(sess, \"front\", None))" in open(os.path.join(
                  HERE, "..", "board", "osyr", "rootfs-overlay", "usr", "bin", "osyr-chat"), encoding="utf-8").read())
        check("M1: the same variable on both sides", front.FRONT_ENV == app.FRONT_ENV)
        check("M1: to_env/from_env round trip", front.from_env(front.to_env(snap_of(gimp()))).con == gimp()["id"]
              and front.from_env("none") is None and front.from_env("{bad") is None)
    finally:
        os.environ.pop(front.FRONT_ENV, None)
        front.query, front.start_time = saved


class Slow:
    """subprocess.Popen for a launcher that has not ended (wait times out) and records the environment it was given."""
    envs = []

    def __init__(self, cmd, env=None, **kw):
        Slow.envs.append(dict(env or {}))
        self.returncode, self.stderr = None, io.BytesIO(b"")
        if cmd and "osyr-browser" in " ".join(map(str, cmd)):
            RUNNING["osyr-browser"] = [FX_PID]
            SWAY.add(FX_PID, "osyr-browser", "5")
        else:
            RUNNING["gimp"] = [GIMP_PID + 50]
            SWAY.add(GIMP_PID + 50, "gimp", SWAY.focused)

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired("x", timeout)


def cases_rereview():
    """The second review of 22 Dec 2026: a launcher still at work is not read; a started program's environment holds
    neither the frozen window nor the desktop variable (the launcher's only); no old window is taken for a new one when
    sway was not read before the start; every new window of the Other browser is placed; the chat drops the frozen
    window after the call; an own window frozen as the front is refused."""
    from osyr import other_browser as ob
    real, saved = subprocess.Popen, (app.WINDOW_WAIT, app.DESKTOP_WAIT, app.OTHER_BROWSER_LOOK, app.LAUNCHER_WAIT)
    app.WINDOW_WAIT = app.DESKTOP_WAIT = app.OTHER_BROWSER_LOOK = 0.1
    subprocess.Popen = Slow
    os.environ[app.FRONT_ENV] = "none"
    try:
        # 1: the launcher has not ended after its wait and a desktop was asked: no place is read, not APP_MOVE_FAILED
        desk()
        Slow.envs.clear()
        r = app.run(A(app="Other browser", file=[], wait=0, desktop="2"))
        check("R1: launcher unfinished, --desktop: not seen, never APP_MOVE_FAILED", r.ok and r.code == "OK"
              and r.data.get("window_seen") is False and "desktop" not in r.data and "app where" in (r.hint or ""),
              r.as_dict())
        check("R1: the launcher was told the desktop", Slow.envs and Slow.envs[-1].get(app.OTHER_BROWSER_DESKTOP_ENV) == "2",
              Slow.envs)
        # 2: a started program has neither variable; the launcher has only the desktop one, never the frozen window
        desk()
        Slow.envs.clear()
        app.run(A(app="gimp", file=[], wait=0, desktop="2"))
        check("R2: a program's environment has neither variable", Slow.envs and app.FRONT_ENV not in Slow.envs[-1]
              and app.OTHER_BROWSER_DESKTOP_ENV not in Slow.envs[-1], list(Slow.envs[-1]) if Slow.envs else None)
        os.environ[app.OTHER_BROWSER_DESKTOP_ENV] = "9"
        desk()
        Slow.envs.clear()
        app.run(A(app="gimp", file=[], wait=0, desktop=None))
        check("R2: nor a stray desktop variable of the caller's", Slow.envs and app.OTHER_BROWSER_DESKTOP_ENV not in Slow.envs[-1],
              list(Slow.envs[-1]) if Slow.envs else None)
        os.environ.pop(app.OTHER_BROWSER_DESKTOP_ENV)
        desk()
        Slow.envs.clear()
        app.run(A(app="Other browser", file=[], wait=0, desktop="2"))
        check("R2: the launcher has the desktop, not the frozen window", Slow.envs
              and Slow.envs[-1].get(app.OTHER_BROWSER_DESKTOP_ENV) == "2" and app.FRONT_ENV not in Slow.envs[-1], Slow.envs)
        # 5: sway answers after the start but could not be read before: old windows are not taken for new ones
        desk()
        real_look, calls = desks.look, [0]

        def look_late(*a, **k):
            calls[0] += 1
            return None if calls[0] == 1 else real_look(*a, **k)
        desks.look = look_late
        try:
            r = app.run(A(app="gimp", file=[], wait=0, desktop=None))
        finally:
            desks.look = real_look
        check("R5: no view before the start: no place said", r.ok and r.data.get("window_seen") is False
              and "desktop" not in r.data, r.as_dict())
        # 4: every new window of the Other browser's pid is moved, not only the first
        sent = []
        sv = (app.sway_windows, app.sway, ob.trace)
        app.sway_windows = lambda: {91: {"pid": 77, "ws": 4, "name": "4"}, 92: {"pid": 77, "ws": 5, "name": "5"}}
        app.sway = lambda *a: sent.append(" ".join(a)) or ""
        ob.trace = lambda *a, **k: None
        try:
            ob.place(77, 2, wait=0.5)
        finally:
            app.sway_windows, app.sway, ob.trace = sv
        check("R4: both windows moved", "[con_id=91] move container to workspace number 2" in sent
              and "[con_id=92] move container to workspace number 2" in sent, sent)
        # 6: the frozen front window is one of OSYR's own (the vault): refused, nothing moved
        desk()
        wid = SWAY.add(GIMP_PID + 1, "falken-passwords", "3", floating=True)
        saved_front = (front.query, front.start_time)
        front.start_time = lambda pid: 111
        front.query = lambda *a, **k: None
        try:
            os.environ[app.FRONT_ENV] = front.to_env(snap_of(next(w for w in SWAY.windows if w["id"] == wid)))
            SWAY.sent.clear()
            r = app.move(A(words=["front", "2"]))
            own = next(w for w in SWAY.windows if w["id"] == wid)
            check("R6: an own window in front is not moved", not r.ok and not any("move container" in x for x in SWAY.sent)
                  and own["ws"] == "3", (r.as_dict(), SWAY.sent))
        finally:
            front.query, front.start_time = saved_front
        # 3: osyr-chat drops the frozen window after the call
        chat = open(os.path.join(HERE, "..", "board", "osyr", "rootfs-overlay", "usr", "bin", "osyr-chat"),
                    encoding="utf-8").read()
        check("R3: osyr-chat pops the frozen window in a finally", "def _run_osyr_args(args, sess=None, text=None):" in chat
              and "finally:\n        os.environ.pop(front.FRONT_ENV, None)" in chat)
    finally:
        subprocess.Popen = real
        os.environ.pop(app.FRONT_ENV, None)
        os.environ.pop(app.OTHER_BROWSER_DESKTOP_ENV, None)
        app.WINDOW_WAIT, app.DESKTOP_WAIT, app.OTHER_BROWSER_LOOK, app.LAUNCHER_WAIT = saved


def cases_review_browser():
    """M2: "the browser" is the one looked at last, in run, move and where; OSYR's own stays on desktop 2."""
    real = subprocess.Popen
    saved = (app.WINDOW_WAIT, app.DESKTOP_WAIT, app.OTHER_BROWSER_LOOK)
    app.WINDOW_WAIT = app.DESKTOP_WAIT = app.OTHER_BROWSER_LOOK = 0.1
    subprocess.Popen = Launcher
    try:
        desk()
        tab = next(w for w in SWAY.windows if w["pid"] == TAB_PID)
        fx = SWAY.add(FX_PID, "osyr-browser", "4")
        RUNNING["osyr-browser"] = [FX_PID]
        SWAY.look_at(tab["id"])
        check("M2: OSYR's browser looked at last", app.browser_meant(desks.look()) == "own")
        SWAY.look_at(fx)
        check("M2: the Other browser looked at last", app.browser_meant(desks.look()) == "other")
        r = app.where(A(app=["the", "browser"]))
        check("M2: where the browser = the Other browser", r.ok and r.data.get("id") == "osyr-browser", r.as_dict())
        r = app.move(A(words=["browser", "5"]))
        check("M2: move the browser = the Other browser", r.ok and r.data.get("id") == "osyr-browser"
              and next(w for w in SWAY.windows if w["id"] == fx)["ws"] == "5", r.as_dict())
        count = Launcher.count
        r = app.run(A(app="navegador", file=[], wait=3, desktop="2"))
        check("M2: run the browser = the Other browser (its launcher)", Launcher.count == count + 1 and r.ok
              and r.data.get("id") == "osyr-browser" and r.data.get("desktop") == "2", r.as_dict())
        # OSYR's own looked at last: shown on desktop 2, nothing started
        SWAY.look_at(tab["id"])
        count, SWAY.sent[:] = Launcher.count, []
        r = app.run(A(app="browser", file=[], wait=3, desktop="2"))
        check("M2: run the browser = OSYR's, on 2, shown", r.ok and Launcher.count == count and r.data.get("id") == "browser"
              and r.data.get("desktop") == "2" and SWAY.focused == "2" and "OSYR's browser is open on desktop 2" in r.text,
              (r.as_dict(), SWAY.focused))
        r = app.run(A(app="browser", file=[], wait=3, desktop="4"))
        check("M2: OSYR's browser elsewhere: APP_DESKTOP_FIXED", not r.ok and r.code == "APP_DESKTOP_FIXED"
              and Launcher.count == count, r.as_dict())
        r = app.where(A(app=["browser"]))
        check("M2: where the browser = OSYR's", r.ok and r.data.get("id") == "browser", r.as_dict())
        # none open: OSYR's own, opened with its tool
        no_gimp()
        SWAY.windows = [w for w in SWAY.windows if w["pid"] != TAB_PID]
        RUNNING.pop("osyr-browser", None)
        r = app.run(A(app="the browser", file=[], wait=3, desktop="2"))
        check("M2: no browser open: OSYR's, with its own tool", not r.ok and r.code == "APP_BUILT_IN"
              and "browser.open" in (r.hint or "") and Launcher.count == count, r.as_dict())
        check("M2: an exact program id is still that program", app.said_browser("Other browser") is False
              and app.said_browser("Browser") is True)
    finally:
        subprocess.Popen = real
        app.WINDOW_WAIT, app.DESKTOP_WAIT, app.OTHER_BROWSER_LOOK = saved


def cases_review_said():
    """M3, M4: what a failed move says is where the windows that did not go are; hidden windows and several desktops
    are said as they are. L2: a screen's desktop whose name no command may carry is not "off"."""
    desk()
    second = SWAY.add(GIMP_PID, "gimp", "5")
    SWAY.stuck_ids = {second}
    r = app.move(A(words=["gimp", "2"]))
    check("M3: failed: the window that did not go is said", not r.ok and r.code == "APP_MOVE_FAILED"
          and "still on desktop 5" in r.text and "desktop 4" not in r.text and "desktop 5" in (r.say or "")
          and "desktop 2" not in (r.say or "").replace("not on desktop 2", ""), (r.text, r.say))
    desk()
    gimp()["ws"] = "__i3_scratch"
    r = app.where(A(app=["gimp"]))
    check("M4: all hidden: never 'desktop None'", r.ok and "None" not in (r.say or "") and "hidden" in (r.say or "")
          and "None" not in r.text, (r.text, r.say))
    desk()
    SWAY.add(GIMP_PID, "gimp", "5")
    r = app.where(A(app=["gimp"]))
    check("M4: every desktop said aloud", "desktops 4 and 5" in (r.say or ""), r.say)
    desk()
    SWAY.shown["eDP-1"] = "my desk"
    SWAY.desks["my desk"] = "eDP-1"
    SWAY.add(7777, "gimp", "my desk")
    t, why = desks.target(desks.look(), "laptop")
    check("L2: a shown desktop with an odd name is not 'screen_off'", t is None and why == "bad", (t, why))


def cases_review_place():
    """L3: the browser's place names screens as `osyr app where` does (sway's outputs); L4: of several windows of one
    process, the one looked at last; a cog tab read once it is on desktop 2."""
    desk()
    SWAY.outputs.append({"name": "DP-1", "active": False})   # (a screen that is off: in get_outputs, not in the tree)
    SWAY.desks["6"] = "HDMI-A-1"
    look = desks.look()
    via_app = look.where(gimp())
    via_browser = desks.where_pid(GIMP_PID, tree=SWAY.tree(), workspaces=SWAY.workspaces(), outputs=SWAY.outputs)
    check("L3: one source for the screen's name", via_app["screen"] == via_browser["screen"] == "monitor 2",
          (via_app, via_browser))
    desk()
    a = SWAY.add(FX_PID, "osyr-browser", "4")
    b = SWAY.add(FX_PID, "osyr-browser", "5")
    SWAY.look_at(a)
    SWAY.look_at(b)
    check("L4: Firefox's window looked at last", desks.where_pid(FX_PID).get("desktop") == "5", desks.where_pid(FX_PID))
    SWAY.look_at(a)
    check("L4: ... whichever it is", desks.where_pid(FX_PID).get("desktop") == "4", desks.where_pid(FX_PID))
    falken = os.path.join(HERE, "..", "board", "osyr", "rootfs-overlay", "usr", "lib", "falken")
    sys.path.insert(0, os.path.join(falken, "apps", "browser"))
    import browser_app as ba
    saved = (ba.sway_ready, ba.sway_get, ba.PLACE_SETTLE)
    desk()
    tab = next(w for w in SWAY.windows if w["pid"] == TAB_PID)
    tab["ws"] = "4"
    reads = []

    def get(kind):
        if kind == "get_tree":
            reads.append(1)
            if len(reads) > 2:
                tab["ws"] = "2"     # (sway's rule has moved it by the third look)
        return json.loads(SWAY(*["-t", kind])[1])
    ba.sway_ready, ba.sway_get, ba.PLACE_SETTLE = (lambda: True), get, 5
    try:
        got = ba.desktop_fields(TAB_PID, settle="2")
        check("L4: a new tab's place read once it is on 2", got.get("desktop") == "2" and len(reads) == 3, (got, reads))
        reads.clear()
        tab["ws"] = "4"
        got = ba.desktop_fields(TAB_PID)
        check("L4: without settle, read once", got.get("desktop") == "4" and len(reads) == 1, (got, reads))
    finally:
        ba.sway_ready, ba.sway_get, ba.PLACE_SETTLE = saved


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
        for fn in (cases_target, cases_split, cases_move, cases_stuck, cases_refusals, cases_chat_front, cases_where, cases_image_browser_names,
                   cases_run, cases_review_run, cases_review_launcher, cases_review_front, cases_rereview, cases_review_browser,
                   cases_review_said, cases_review_place, cases_trace, cases_double, cases_falken, cases_two_words):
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
