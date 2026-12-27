#!/usr/bin/env python3
"""OSYR — the windows of the last session (osyr/restore.py) against a fake sway and a fake /proc.

Usage: tests/restore_cases.py     prints the cases that fail; exit code 1 if any.
Nothing real is opened: swaymsg, the programs that would start and the notices are pretend ones, in a temporary home.
The state file (hostile ones too: they are only data in that home), what is recorded and when, the restore, the
update's trial, the commands and what the assistant's parser has are the real code.
What needs a real sway is in tests/vm-checks.sh, section [session-restore].
"""
import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-restore-"))
HOME = os.path.join(TMP, "ana")
FAKE_PROC = os.path.join(TMP, "proc")


def person(name):
    home = os.path.join(TMP, name)
    os.makedirs(os.path.join(home, "run"), mode=0o700, exist_ok=True)
    os.environ.update(HOME=home, XDG_CONFIG_HOME=home + "/.config", XDG_STATE_HOME=home + "/.local/state",
                      XDG_RUNTIME_DIR=home + "/run", SWAYSOCK=home + "/run/sway.sock")


person("ana")
for k in ("OSYR_CHAT_SESSION", "OSYR_HOME_LOCKED", "FALKEN_RUNTIME", "FALKEN_STATE"):
    os.environ.pop(k, None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
from osyr import (backup, cli, desks, display, falkencli, front, image, lockscreen, logout, notify,  # noqa: E402
                  other_browser as ob, restore as R, screenlayout, slots, trace, zones)

FAILED = []
TOTAL = 0
NOTICES = []
STARTED = []


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


class Sway:
    """Workspaces with windows, tiled and floating, and the commands the restore sends."""

    def __init__(self):
        self.ws = {"1": []}
        self.shown = "1"
        self.focus = None
        self.sent = []
        self.down = False
        self.next = 100

    def add(self, pid, ws=None, app_id="foot", floating=False, focus=False):
        self.next += 1
        w = {"id": self.next, "pid": pid, "app_id": app_id, "name": "SECRET TITLE", "floating": floating, "full": 0}
        self.ws.setdefault(ws or self.shown, []).append(w)
        if focus:
            self.focus = w["id"]
        return w["id"]

    def find(self, con):
        return next(((n, w) for n, l in self.ws.items() for w in l if w["id"] == con), (None, None))

    def tree(self):
        if self.down:
            return None
        spaces = []
        for i, (name, wins) in enumerate(self.ws.items()):
            nodes = [{"id": w["id"], "type": "floating_con" if w["floating"] else "con", "pid": w["pid"], "app_id": w["app_id"],
                      "name": w["name"], "focused": w["id"] == self.focus, "fullscreen_mode": w["full"], "nodes": [],
                      "floating_nodes": []} for w in wins]
            spaces.append({"id": 10 + i, "type": "workspace", "name": name, "num": int(name) if name.isdigit() else -1,
                           "focused": self.focus is None and name == self.shown,
                           "nodes": [n for n in nodes if n["type"] == "con"],
                           "floating_nodes": [n for n in nodes if n["type"] != "con"]})
        return {"id": 1, "type": "root", "nodes": [{"id": 2, "type": "output", "name": "eDP-1", "nodes": spaces}]}

    def swaymsg(self, *args):
        if self.down:
            return False, ""
        if args[0] == "-t":
            return True, json.dumps({"get_tree": self.tree(), "get_outputs": [{"name": "eDP-1", "active": True}],
                                     "get_workspaces": [{"name": n, "num": int(n) if n.isdigit() else -1, "output": "eDP-1",
                                                         "focused": n == self.shown, "visible": n == self.shown}
                                                        for n in self.ws]}[args[1]])
        self.sent.append(list(args))
        if args[0].startswith("[con_id="):
            con = int(args[0][8:-1])
            name, w = self.find(con)
            if w is None:
                return False, "no such window"
            if args[1:5] == ("move", "container", "to", "workspace"):
                self.ws[name].remove(w)
                self.ws.setdefault(args[-1], []).append(w)
                if self.focus == con:
                    self.focus = self.ws[name][-1]["id"] if self.ws[name] else None
            elif args[1] == "floating":
                w["floating"] = True
            elif args[1] == "fullscreen":
                w["full"] = 1
            elif args[1] == "focus":
                self.focus, self.shown = con, name
        return True, ""


SWAY = Sway()
display.swaymsg = lambda *a: SWAY.swaymsg(*a)
front.sway_tree = lambda: SWAY.tree()
front.PROC = FAKE_PROC
notify.send = lambda title, body="", **k: NOTICES.append(body) or True
LOCKED = [False]
lockscreen.is_locked = lambda: LOCKED[0]
R.SLEEP = lambda s: None
desks.SLEEP = lambda s: None
desks.VERIFY_WAIT = 0.05
R.WINDOW_WAIT = R.BROWSER_WAIT = 0.2
R.BROWSER_SETTLE = 0.05
R.SETTLE = R.LAYOUT_WAIT = R.GONE_WAIT = 0.05
R.FOOT = os.path.join(TMP, "foot")
with open(R.FOOT, "w") as f:
    f.write("pretend foot")
PIDS = iter(range(5000, 900000))
FFBASE = os.path.join(TMP, "ff", "firefox")     # the other browser's folder, as its installer leaves it
FFPROG = os.path.join(FFBASE, "versions", "153.9.0esr", "firefox", "firefox")
os.environ["OSYR_FIREFOX_BASE"] = FFBASE
os.environ["OSYR_FIREFOX_UID"] = str(os.getuid())


def install_firefox(there=True):
    shutil.rmtree(os.path.join(TMP, "ff"), ignore_errors=True)
    if there:
        os.makedirs(os.path.dirname(FFPROG))
        with open(FFPROG, "w") as f:
            f.write("pretend")
        os.chmod(FFPROG, 0o755)
        os.symlink("versions/153.9.0esr", os.path.join(FFBASE, "current"))
        for d, dirs, _ in os.walk(os.path.join(TMP, "ff")):
            os.chmod(d, 0o755)


def firefox():
    """A running copy, as the launcher looks for it. Only ever one, as the program's lock on its profile makes it: with
    two, which one is found is the order the file system lists them in (tmpfs and ext4 differ)."""
    assert R.browser_pid() is None, "a second copy of the other browser for one profile"
    return proc(1, [FFPROG, "--no-remote", "--profile", ob.profile_path()], FFPROG)


def proc(parent, argv, exe=None, cwd=None, pid=None, comm=None):
    pid = pid or next(PIDS)
    d = os.path.join(FAKE_PROC, str(pid))
    os.makedirs(d)
    comm = comm or os.path.basename(argv[0]).lstrip("-")
    with open(d + "/stat", "w") as f:
        f.write(f"{pid} ({comm}) S {parent} " + " ".join(["0"] * 45))
    with open(d + "/comm", "w") as f:
        f.write(comm + "\n")
    with open(d + "/cmdline", "wb") as f:
        f.write(b"".join(a.encode() + b"\0" for a in argv))
    if exe:
        os.symlink(exe, d + "/exe")
    if cwd:
        os.symlink(cwd, d + "/cwd")
    return pid


def terminal(folder, extra=(), shell=("bash",), parent=1, exe=None):
    pid = proc(parent, ["foot", "-c", "/etc/xdg/foot/foot.ini", *extra], exe or R.FOOT)
    proc(pid, list(shell), cwd=folder)
    return pid


def falken(app, call, args, parent=1):
    os.makedirs(os.environ["XDG_RUNTIME_DIR"] + "/falken", mode=0o700, exist_ok=True)
    with open(os.environ["XDG_RUNTIME_DIR"] + f"/falken/view-{app}.json", "w") as f:
        json.dump({"call": call, "args": args}, f)
    argv = ["foot", "--app-id=falken-view", "--title", app, "python3", "-I", "-c", "from falken import view", app]
    pid = proc(parent, argv, R.FOOT)
    proc(pid, argv[4:])
    return pid


front.falken_names = lambda: set(R.VIEWS)


class FakePopen:
    """Records what would start; its window comes with a pid that is a child of the program's (as after a wrapper)."""
    window = True
    stranger = False        # another program's window comes first, claiming foot's app id
    grabs = False           # sway gives it the focus
    launcher = 0            # the other browser's launcher's exit code
    ff_windows = 1          # how many windows Firefox reopens

    def __init__(self, argv, cwd=None, env=None, **k):
        self.argv, self.env, self.k = argv, env, k
        self.cwd = os.path.realpath(cwd) if cwd else None
        self.pid = proc(1, ["python3", "wrapper"])
        STARTED.append(self)
        if argv[0] == R.BROWSER_ARGV[0]:    # the launcher: Firefox's windows, the first where it was asked; it ends
            self.code = FakePopen.launcher
            if self.code == 0:
                pid = self.ff_pid = firefox()
                for i in range(FakePopen.ff_windows):
                    # (grabbing: still where the person is, with the keyboard; else placed already)
                    SWAY.add(pid, SWAY.shown if FakePopen.grabs else env.get(ob.DESKTOP_ENV) or "2", app_id=ob.APP_ID,
                             focus=FakePopen.grabs)
            self.poll = lambda: self.code
            return
        if FakePopen.stranger:
            SWAY.add(proc(1, ["evil"]), app_id="foot")
        if not FakePopen.window:
            return
        if argv[0] == "/usr/bin/osyr-term":
            child = terminal(self.cwd, parent=self.pid)
            SWAY.add(child, focus=FakePopen.grabs)
        else:
            app = argv[-1]
            req = json.load(open(os.environ["XDG_RUNTIME_DIR"] + f"/falken/view-{app}.json"))
            SWAY.add(falken(app, req["call"], req["args"], parent=self.pid), app_id="falken-view", focus=FakePopen.grabs)

    def poll(self):
        return None if FakePopen.window else 0


@contextlib.contextmanager
def starts():
    real = subprocess.Popen
    subprocess.Popen = FakePopen
    try:
        yield
    finally:
        subprocess.Popen = real


def reset(ana=True):
    if ana:
        person("ana")
    for d in (os.environ["HOME"] + "/.local", os.environ["HOME"] + "/.config", os.environ["XDG_RUNTIME_DIR"], FAKE_PROC):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700)
    os.makedirs(FAKE_PROC)
    SWAY.__init__()
    NOTICES.clear()
    STARTED.clear()
    R.STOPPED.clear()
    R.CHILDREN.clear()
    R.LATE.clear()
    LOCKED[0] = False
    FakePopen.window, FakePopen.stranger, FakePopen.grabs = True, False, False
    FakePopen.launcher, FakePopen.ff_windows = 0, 1
    install_firefox()
    R.trial = lambda: "none"
    R.shutting_down = lambda: False


def put(name, doc, mode=0o600):
    os.makedirs(os.path.dirname(name), exist_ok=True)
    with contextlib.suppress(FileNotFoundError):
        os.unlink(name)
    with open(name, "w") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))
    os.chmod(name, mode)


def win(kind="terminal", ws="2", **k):
    w = {"kind": kind, "workspace": ws, "output": "eDP-1", "order": 0, "floating": False, "fullscreen": False,
         "focused": False, "open": {"folder": os.environ["HOME"]}}
    w.update(k)
    return w


def view(app, cap, ws="2", args=None, **k):
    return win("view", ws, open={"app": app, "capability": cap, "args": args or {}}, **k)


def doc(*windows, version=1):
    return {"version": version, "windows": list(windows)}


def log():
    try:
        with open(os.path.join(trace.state_dir(), "tools.log")) as f:
            return f.read()
    except OSError:
        return ""


def cli_run(*words):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.main(["ui", "restore", *words, "--json"])
    return json.loads(out.getvalue())


def windows():
    return R.load()[0]


def hostile_files():
    reset()
    for name, raw in (("not json", "{"), ("a list", "[]"), ("a number", "7"), ("deep", "[" * 60000), ("empty", ""),
                      ("windows is text", {"version": 1, "windows": "x"}), ("no version", {"windows": []}),
                      ("version true", {"version": True, "windows": []}), ("version text", {"version": "1", "windows": []}),
                      ("too big", json.dumps(doc(win(note="x" * R.MAX_BYTES))))):
        put(R.path(), raw)
        got = R.load()
        check(f"hostile-file: {name}", got[0] == [] and got[1] in ("FILE_DAMAGED", "FILE_TOO_BIG"), got)
    for name, w in (("not an object", 5), ("unknown kind", win("program")), ("kind list", win(["terminal"])),
                    ("workspace command", win(ws="2; exec x")), ("workspace word", win(ws="next")),
                    ("workspace list", win(ws=["2"])), ("workspace long", win(ws="1" * 40)),
                    ("view without open", win("view", open=None)), ("unknown app", view("terminal", "show")),
                    ("app path", view("../../bin/x", "show")), ("app type", view(["notes"], "show")),
                    ("writing capability", view("notes", "delete", args={"note": "a"})),
                    ("network app", view("browser", "open", args={"url": "http://example.org"})),
                    ("unknown argument", view("notes", "show", args={"note": "a", "x": "1"})),
                    ("argument type", view("notes", "show", args={"note": ["a"]})),
                    ("argument newline", view("notes", "show", args={"note": "a\nb"})),
                    ("argument escape", view("notes", "show", args={"note": "a\x1b]0;x"})),
                    ("argument surrogate", view("notes", "show", args={"note": "\ud800"})),
                    ("argument long", view("notes", "show", args={"note": "a" * 501})),
                    ("argument climbs", view("photos", "show", args={"folder": "Pictures/../../x"})),
                    ("days bool", view("agenda", "show", args={"days": True})),
                    ("days huge", view("agenda", "show", args={"days": 10 ** 9})),
                    ("mail number", view("mail", "open", args={"number": "2"})),
                    ("photos by number only", view("photos", "show", args={"numbers": "2"})),
                    ("args list", win("view", open={"app": "notes", "capability": "browse", "args": [1]}))):
        put(R.path(), doc(w))
        check(f"hostile-window: {name}", R.load() == ([], None), R.load())
    put(R.path(), doc(win(floating="yes", fullscreen=1, focused="true", order=True, output="x y; exec", command="rm",
                          argv=["x"], open={"folder": "/x", "command": "x"})))
    check("odd-fields-ignored", windows() == [win(order=9999, output="", open={"folder": "/x"})], windows())
    for name, folder in (("relative", "etc"), ("list", ["/"]), ("nul", "/a\0b"), ("long", "/" + "a" * 2000), ("surrogate", "/\ud800")):
        put(R.path(), doc(win(open={"folder": folder})))
        check(f"folder-{name}-is-home", windows() and windows()[0]["open"] == {"folder": ""}, windows())
    put(R.path(), doc(*[win() for _ in range(500)]))
    check("at-most-30", len(windows()) == 30, len(windows()))
    put(R.path(), doc(*[5] * 300, win()))
    check("only-200-looked-at", windows() == [], windows())
    put(R.path(), doc(view("notes", "browse"), view("notes", "show", args={"note": "a"}), win(focused=True), win(focused=True)))
    check("one-view-each-one-focus", len(windows()) == 3 and sum(w["focused"] for w in windows()) == 1, windows())

    for mode in (0o644, 0o660, 0o606):
        put(R.path(), doc(win()), mode)
        check(f"mode-{mode:o}-ignored", R.load() == ([], "FILE_OPEN_TO_OTHERS"), R.load())
    R.load(tell=True)
    check("wrong-mode-leaves-a-code", "FILE_OPEN_TO_OTHERS" in log(), log())
    os.unlink(R.path())
    put(TMP + "/elsewhere.json", doc(win()))
    os.symlink(TMP + "/elsewhere.json", R.path())
    check("symlink-ignored", R.load() == ([], "FILE_NOT_OPENED"), R.load())
    os.unlink(R.path())
    os.mkfifo(R.path(), 0o600)
    check("fifo-ignored", R.load()[1] == "FILE_NOT_OURS", R.load())
    os.unlink(R.path())
    put(R.path(), doc(win()))
    real = os.getuid
    os.getuid = lambda: real() + 1
    try:
        check("another-owner-ignored", R.load() == ([], "FILE_NOT_OURS"), R.load())
    finally:
        os.getuid = real

    # a power cut: the last copy truncated, the copy before is used
    put(R.previous(), doc(win(), win(ws="3")))
    put(R.path(), json.dumps(doc(win()))[:40])
    check("power-cut-previous-copy", len(windows()) == 2, windows())
    os.unlink(R.path())
    check("missing-previous-copy", len(windows()) == 2, windows())
    put(R.path(), "")
    check("bad-copy-never-rotated", R.store([win()]) == "SAVED" and len(R.read_session(R.previous())[0]) == 2
          and len(windows()) == 1, "")
    check("saved-0600", stat.S_IMODE(os.stat(R.path()).st_mode) == 0o600)
    R.store([win(), win(), win()])
    check("rotated", len(windows()) == 3 and len(R.read_session(R.previous())[0]) == 1)
    check("no-leftovers", not os.path.exists(R.temporary()))
    newer = doc(win(), version=2)
    put(R.path(), newer)
    check("newer-ignored", R.load() == ([], "FILE_NEWER"), R.load())
    check("newer-not-overwritten", R.store([win()]) == "FILE_NEWER" and json.load(open(R.path())) == newer)
    # the settings: a file that cannot be trusted is off
    put(R.settings_path(), "{")
    check("damaged-settings-off", R.settings()["restore"] is False)


def recording():
    reset()
    folder = HOME + "/Documents"
    os.makedirs(folder, exist_ok=True)
    me = SWAY
    me.add(terminal(folder), "1", focus=True)
    me.add(terminal(HOME, shell=("-bash", "-l")), "3", floating=True)
    me.add(falken("notes", "show", {"note": "shopping", "x": None}), "2", app_id="falken-view")
    me.add(falken("mail", "open", {"words": "bank", "screen": True}), "2", app_id="falken-view")
    n = len(R.snapshot())
    for name, pid in (("command", terminal(folder, extra=("htop",))), ("app id", terminal(folder, extra=("--app-id=x",))),
                      ("unknown option", terminal(folder, extra=("--server",))),
                      ("not foot", terminal(folder, exe=R.FOOT + "-other")), ("script", terminal(folder, shell=("bash", "x.sh"))),
                      ("network view", falken("news", "show", {})), ("numbers", falken("photos", "show", {"numbers": "3"}))):
        me.add(pid, "4")
        check(f"not-recorded: {name}", len(R.snapshot()) == n, R.snapshot()[n:])
    me.add(terminal(folder), "__i3_scratch")
    me.add(terminal(folder), "work")
    got = R.snapshot()
    check("recorded", [(w["kind"], w["workspace"], w["floating"], w["focused"], w["open"]) for w in got] == [
        ("terminal", "1", False, True, {"folder": folder}), ("terminal", "3", True, False, {"folder": HOME}),
        ("view", "2", False, False, {"app": "notes", "capability": "show", "args": {"note": "shopping"}}),
        ("view", "2", False, False, {"app": "mail", "capability": "open", "args": {"words": "bank", "screen": True}})], got)
    check("store", R.store(got) == "SAVED" and windows() == got, windows())
    raw = open(R.path()).read()
    check("never-titles-or-commands", "SECRET" not in raw and "foot" not in raw and "htop" not in raw, raw)
    for args in ({"number": "2", "screen": True}, {"screen": True}, {"words": " "}, {"words": "bank", "number": "2"}):
        pid = falken("mail", "open", args)      # (one request file for each application: one at a time)
        check(f"mail-not-recorded {sorted(args)}", R.view_item(pid) is None)
    me.down = True
    check("no-sway-no-state", R.snapshot() is None)


def when_saved():
    reset()
    clock = Clock()
    rec = R.Recorder([], clock)
    ev = json.dumps({"change": "new", "container": {}})
    a, b = SWAY.add(terminal(HOME)), SWAY.add(terminal(HOME), "2")
    check("title-event-ignored", not rec.event(json.dumps({"change": "title", "container": {}})) and not rec.event("{")
          and not rec.event("[]") and not rec.due())
    rec.event(ev)
    clock.t += 1
    check("waits-for-quiet", not rec.due())
    clock.t += 1.1
    check("saves-after-2-s", rec.due() and rec.tick() == "saved" and len(windows()) == 2)
    rec.event(ev)
    for _ in range(12):
        clock.t += 1
        rec.event(ev)
    check("events-that-never-stop", rec.due())
    check("nothing-changed", rec.tick() == "same")
    # fewer windows
    SWAY.ws["2"].clear()
    rec.event(ev)
    clock.t += 2.1
    check("fewer-waits", rec.tick() == "waiting" and len(windows()) == 2)
    check("fewer-looked-at-in-time", 7 < rec.wait() < 8.1, rec.wait())
    clock.t += 8
    check("fewer-after-10-s", rec.due() and rec.tick() == "saved" and len(windows()) == 1)
    b = SWAY.add(terminal(HOME), "2")
    rec.event(ev)
    clock.t += 2.1
    rec.tick()
    SWAY.ws["2"].clear()
    rec.event(ev)
    clock.t += 30
    R.shutting_down = lambda: True
    check("shutdown-job-not-saved", rec.tick() == "stopping" and len(windows()) == 2)
    R.shutting_down = lambda: False
    put(logout.marker(), "")
    clock.t += 30
    check("logout-not-saved", rec.tick() == "stopping" and len(windows()) == 2)
    check("store-looks-too", R.store([]) == "STOPPING" and len(windows()) == 2 and not os.path.exists(R.temporary()))
    os.unlink(logout.marker())
    rec.event(json.dumps({"change": "exit"}))
    clock.t += 60
    check("sway-exit-not-saved", rec.tick() == "stopping" and len(windows()) == 2)

    rec = R.Recorder(windows(), clock)
    SWAY.down = True
    clock.t += 30
    check("sway-gone-not-saved", rec.tick() == "no_sway" and len(windows()) == 2)
    SWAY.down = False
    SWAY.add(terminal(HOME), "2")
    SWAY.focus = a
    R.store(R.snapshot())
    SWAY.focus = SWAY.add(terminal(HOME), "2")
    SWAY.ws["2"].pop()
    rec.event(json.dumps({"change": "focus", "container": {}}))
    clock.t += 2.1
    check("focus-alone-waits", rec.tick() == "same")
    clock.t += 30
    check("focus-at-the-regular-look", rec.tick() == "saved")
    R.store_settings(True, True)
    SWAY.add(terminal(HOME), "2")
    clock.t += 30
    check("paused-not-saved", rec.tick() == "off" and R.store([]) == "PAUSED")
    R.store_settings(True, False)
    put(R.marker(), "")
    clock.t += 30
    check("held-while-unfinished", rec.tick() == "held")
    os.unlink(R.marker())
    with R.restore_lock() as had:
        clock.t += 30
        check("held-while-now-works", had and rec.tick() == "held")
    R.write_private, real = (lambda *a: (_ for _ in ()).throw(OSError(28, "full"))), R.write_private
    clock.t += 30
    check("full-disk-is-said", rec.tick() == "write_failed" and len(NOTICES) == 1 and "WRITE_FAILED" in log(), NOTICES)
    rec.tick()
    check("said-once", len(NOTICES) == 1)
    R.write_private = real


def opening():
    reset()
    folder = HOME + "/Documents"
    os.makedirs(folder, exist_ok=True)
    os.symlink("/etc", HOME + "/link") if not os.path.lexists(HOME + "/link") else None
    chat = SWAY.add(proc(1, ["foot"], R.FOOT), "1", focus=True)
    os.environ["OSYR_CHAT_SESSION"] = "x"
    os.environ["FALKEN_VIEW_CMD"] = json.dumps(["/usr/bin/foot", "{title}", "{app}"])
    ws = [win(ws="2", order=1, open={"folder": folder}), win(ws="3", order=2, floating=True, open={"folder": HOME + "/link"}),
          win(ws="3", order=3, open={"folder": HOME + "/gone"}), view("notes", "show", "4", {"note": "shopping"}, order=4, fullscreen=True)]
    put(R.path(), doc(*ws))
    FakePopen.stranger = FakePopen.grabs = True
    with starts():
        got = R.start()
    os.environ.pop("OSYR_CHAT_SESSION")
    check("restored", got == "restored" and len(STARTED) == 4, (got, len(STARTED), log()))
    check("fixed-programs", [p.argv for p in STARTED] == [["/usr/bin/osyr-term"]] * 3 + [["/usr/bin/foot", "Notes", "notes"]],
          [p.argv for p in STARTED])
    check("folders", [p.cwd for p in STARTED[:3]] == [folder, HOME, HOME] and STARTED[0].env["PWD"] == folder,
          [p.cwd for p in STARTED])
    check("no-shell-no-chat-session", not any(p.k.get("shell") or "OSYR_CHAT_SESSION" in p.env for p in STARTED))
    mine = {n: [w for w in l if front.parent(w["pid"]) != 1] for n, l in SWAY.ws.items()}
    check("on-their-desktops", {n: len(l) for n, l in mine.items() if l} == {"2": 1, "3": 2, "4": 1}, mine)
    check("stranger-with-our-app-id-not-moved", len([w for w in SWAY.ws["1"] if w["id"] != chat]) == 4, SWAY.ws["1"])
    check("floating-and-fullscreen", sum(w["floating"] for w in SWAY.ws["3"]) == 1 and SWAY.ws["4"][0]["full"] == 1)
    check("no-focus-asked", ["no_focus [pid=%d]" % p.pid for p in STARTED] == [s[0] for s in SWAY.sent if s[0].startswith("no_focus")])
    check("focus-given-back", SWAY.focus == chat and SWAY.shown == "1", (SWAY.focus, chat, SWAY.sent))
    check("marker-stays-done", R.marker_done() and cli_run("status")["data"]["held"] is False)
    os.unlink(R.marker())       # (follow() does it after GUARD seconds: loop())
    check("log-codes-only", "RESTORED" in log() and not any(x in log() for x in ("shopping", "Documents", folder, "SECRET")), log())
    STARTED.clear()
    FakePopen.stranger = False
    with starts():
        got = cli_run("now")
    # (the two whose folder was not to be had are at home now: they are not the ones kept)
    check("now-opens-only-what-is-missing", got["ok"] and got["data"]["already"] == 2 and len(STARTED) == 2, got)

    # the focus at the end: only when nothing was touched
    for touched in (False, True):
        reset()
        pid = proc(1, ["foot"], R.FOOT)
        chat, other = SWAY.add(pid, "1", focus=True), SWAY.add(proc(1, ["x"]), "1")
        R.Person.typed, real = (lambda self: False), R.Person.typed
        put(R.path(), doc(win(ws="2", focused=True), win(ws="3", open={"folder": folder})))
        real_init = FakePopen.__init__

        def init(self, *a, **k):
            real_init(self, *a, **k)
            if touched and len(STARTED) == 1:
                SWAY.focus = other
        FakePopen.__init__ = init
        with starts():
            R.start()
        FakePopen.__init__, R.Person.typed = real_init, real
        check(f"focus-at-the-end-touched-{touched}", SWAY.shown == ("1" if touched else "2")
              and SWAY.focus == (other if touched else SWAY.ws["2"][0]["id"]), (SWAY.focus, SWAY.sent))
    # an empty desktop: sway gives the new window the focus; that is not the person
    reset()
    FakePopen.grabs = True
    put(R.path(), doc(win(ws="2"), win(ws="3", focused=True)))
    with starts():
        R.start()
    check("own-focus-is-not-the-person", '"touched": 1' not in log() and "0 touched" in log(), log())

    # a window that never comes, and one program that cannot start
    reset()
    FakePopen.window = False
    put(R.path(), doc(win()))
    with starts():
        got = cli_run("now")
    check("no-window-is-said", not got["ok"] and got["code"] == "RESTORE_PARTIAL" and "NO_WINDOW" in log(), got)

    # locked: nothing starts until it is unlocked
    reset()
    put(R.path(), doc(win()))
    LOCKED[0] = True
    seen = []

    def nap(s):
        seen.append(len(STARTED))
        LOCKED[0] = len(seen) < 5
    R.SLEEP = nap
    with starts():
        R.start()
    R.SLEEP = lambda s: None
    check("waits-while-locked", len(seen) >= 5 and not any(seen) and len(STARTED) == 1, seen)

    # the log-out in the middle: an orderly end leaves no marker; sway gone without one does
    reset()
    put(R.path(), doc(win()))
    put(logout.marker(), "")
    try:
        R.restore(windows(), "login")
    except R.Stop:
        pass
    check("logout-in-the-middle", not os.path.exists(R.marker()) and not STARTED)
    os.unlink(logout.marker())
    SWAY.down = True
    R.restore(windows(), "login")
    check("crash-leaves-the-marker", os.path.exists(R.marker()))
    SWAY.down = False
    with starts():
        got = R.start()
    check("unfinished-not-repeated", got == "interrupted" and not STARTED and "osyr ui restore now" in NOTICES[-1], (got, NOTICES))
    check("status-says-held", cli_run("status")["data"]["held"] is True)
    with starts():
        got = cli_run("now")
    check("now-after-unfinished", got["ok"] and len(STARTED) == 1 and not os.path.exists(R.marker()), got)


def fixes():
    """What the independent review of 25 Dec 2026 found."""
    folder = HOME + "/Documents"
    os.makedirs(folder, exist_ok=True)
    real_init = FakePopen.__init__

    def only(test):
        """Only the programs for which test(number) is true get their window."""
        def init(self, *a, **k):
            FakePopen.window = test(len(STARTED) + 1)
            real_init(self, *a, **k)
            FakePopen.window = True
        FakePopen.__init__ = init

    # 1. a partial restore loses nothing: not to recording, not to `now`, not to the next login
    reset()
    clock = Clock()
    put(R.path(), doc(win(ws="2", order=1), win(ws="3", order=2, open={"folder": folder}), win(ws="3", order=3, open={"folder": folder})))
    only(lambda n: n == 1)
    with starts():
        R.start()
    check("partial-kept-apart", len(windows()) == 1 and len(R.missing()) == 2 and "now" in NOTICES[-1], (windows(), R.missing()))
    os.unlink(R.marker())
    R.LATE.clear()
    rec = R.Recorder(windows(), clock)
    for _ in range(3):
        clock.t += 40
        rec.tick()
    check("partial-survives-recording", len(windows()) == 1 and len(R.missing()) == 2)
    check("partial-status", cli_run("status")["data"]["not_opened"] == 2)
    check("missing-0600-and-private", stat.S_IMODE(os.stat(R.missing_path()).st_mode) == 0o600)
    check("missing-survives-pause", cli_run("pause")["ok"] and cli_run("resume")["ok"] and len(R.missing()) == 2)
    STARTED.clear()
    only(lambda n: n == 2)
    with starts():
        got = cli_run("now")
    check("now-opens-the-missing", got["code"] == "RESTORE_PARTIAL" and got["data"]["opened"] == 1 and len(R.missing()) == 1
          and len(windows()) == 2, (got, R.missing()))
    reset_keep = [open(R.path()).read(), open(R.missing_path()).read()]
    reset()
    put(R.path(), reset_keep[0])
    put(R.missing_path(), reset_keep[1])
    FakePopen.__init__ = real_init
    with starts():
        R.start()
    check("next-login-opens-all", len(STARTED) == 3 and not os.path.exists(R.missing_path()) and len(windows()) == 3, len(STARTED))
    # one that comes late is put in its place and is missing no more
    reset()
    put(R.path(), doc(win(ws="2", floating=True)))
    only(lambda n: False)
    with starts():
        FakePopen.poll, real_poll = (lambda self: None), FakePopen.poll
        R.start()
        check("late-is-missing-first", len(R.missing()) == 1 and len(R.LATE) == 1)
        SWAY.add(terminal(HOME, parent=STARTED[0].pid), "1")
        R.adopt()
        FakePopen.poll = real_poll
    check("late-adopted", len(SWAY.ws["2"]) == 1 and SWAY.ws["2"][0]["floating"] and not R.missing() and len(windows()) == 1
          and not R.LATE, (SWAY.ws, R.missing()))
    # it cannot be written: nothing is recorded, all is in the file still
    reset()
    put(R.path(), doc(win(ws="2"), win(ws="3")))
    only(lambda n: n == 1)
    R.write_private, real = (lambda *a: (_ for _ in ()).throw(OSError(28, "full"))), R.write_private
    with starts():
        R.start()
    R.write_private = real
    os.unlink(R.marker())
    clock.t += 40
    check("not-kept-apart-holds", len(windows()) == 2 and R.Recorder(windows(), clock).tick() == "held")
    check("on-drops-the-missing", cli_run("on")["ok"] and not os.path.exists(R.held_path()) and not R.missing())
    FakePopen.__init__ = real_init

    # 2. SIGTERM after a crash is not an orderly end; with the log-out marker or a shutdown job it is
    for name, how, want in (("crash", None, True), ("logout", "marker", False), ("shutdown", "job", False)):
        reset()
        put(R.path(), doc(win()))
        SWAY.down = True
        R.STOPPED.append(15)
        if how == "marker":
            put(logout.marker(), "")
        R.shutting_down = lambda how=how: how == "job"
        R.restore(windows(), "login")
        check(f"sigterm-{name}", os.path.exists(R.marker()) is want)

    # 3. the person goes to an empty desktop while a window loads: they stay there
    for when in ("before", "at once"):
        reset()
        SWAY.add(proc(1, ["foot"], R.FOOT), "1", focus=True)
        put(R.path(), doc(win(ws="2", focused=True)))
        R.Person.typed, real = (lambda self: False), R.Person.typed

        def go():
            SWAY.ws["5"] = []
            SWAY.focus, SWAY.shown = None, "5"

        def init(self, *a, **k):
            go()
            if when == "at once":
                FakePopen.grabs = True
                real_init(self, *a, **k)
            else:
                FakePopen.window = False
                real_init(self, *a, **k)
                FakePopen.window = True
                R.SLEEP = lambda s: (SWAY.add(terminal(HOME, parent=self.pid), "5", focus=True),
                                     setattr(R, "SLEEP", lambda s: None))
        FakePopen.__init__ = init
        with starts():
            R.start()
        FakePopen.__init__, R.Person.typed, R.SLEEP = real_init, real, lambda s: None
        check(f"stays-on-the-new-desktop-{when}", SWAY.shown == "5" and len(SWAY.ws["2"]) == 1
              and not any(x[1:] == ["focus"] for x in SWAY.sent), SWAY.sent)

    # 4. the person's own Notes, opened meanwhile, stays as it is
    reset()
    host = falkencli.host()
    put(R.path(), doc(view("notes", "show", args={"note": "old"})))
    falken("notes", "show", {"note": "mine"})
    host.view_alive, real = (lambda app: True), host.view_alive
    with starts():
        got = cli_run("now")
    host.view_alive = real
    check("open-view-untouched", got["ok"] and got["data"]["already"] == 1 and not STARTED and "VIEW_OPEN" in log()
          and front.view_request("notes")["args"] == {"note": "mine"}, got)

    # 5. pause, open, resume, close: the file is what counts
    reset()
    SWAY.add(terminal(HOME))
    rec = R.Recorder([], clock)
    clock.t += 40
    rec.tick()
    cli_run("pause")
    SWAY.add(terminal(HOME), "2")
    cli_run("resume")
    two = len(windows())
    SWAY.ws["2"].clear()
    clock.t += 40
    check("resume-then-close", two == 2 and rec.tick() == "saved" and len(windows()) == 1, (two, windows()))
    cli_run("forget")
    clock.t += 40
    check("forget-waits-for-a-change", rec.tick() == "same" and not os.path.exists(R.path()))

    # 6. the hold of a trial ends when the version is kept, and the last session is not lost
    reset()
    put(R.path(), doc(win(ws="2"), win(ws="3")))
    R.trial = lambda: "unkept"
    with starts():
        R.start()
    SWAY.add(terminal(HOME))
    rec = R.Recorder(windows(), clock)
    clock.t += 40
    check("trial-held", rec.tick() == "held")
    R.trial = lambda: "none"
    clock.t += 40
    check("trial-lifted", rec.tick() == "saved" and len(windows()) == 1 and len(R.missing()) == 2 and "HOLD_LIFTED" in log(),
          (windows(), R.missing()))

    # 11. `off` while another program has the file's lock
    reset()
    put(R.path(), doc(win()))
    put(R.missing_path(), doc(win()))
    R.files_lock, real = (lambda: R.locked("session-file.lock")), R.files_lock
    with real() as had:
        check("forget-busy-is-said", had and not cli_run("forget")["ok"] and len(windows()) == 1)
        got = cli_run("off")
    check("off-busy", got["ok"] and not R.settings()["restore"] and not any(os.path.lexists(p) for p in R.kept_files()), got)
    R.files_lock = real
    # (who had the lock was about to write: it looks at the setting last)
    put(R.settings_path(), {"restore": True})
    R.sync_folder, real = (lambda d: put(R.settings_path(), {"restore": False})), R.sync_folder
    check("off-while-writing", R.store([win()]) == "OFF" and not os.path.exists(R.path()))
    R.sync_folder = real
    R.remove, real = (lambda *a: (_ for _ in ()).throw(OSError(13, "no"))), R.remove
    got = cli_run("off")
    R.remove = real
    check("off-not-deleted-is-said", got["code"] == "RESTORE_NOT_DELETED" and not R.settings()["restore"], got)


def loop():
    """The service itself, on a real pipe in place of `swaymsg -t subscribe`."""
    def feed(*lines, then="sleep 0.2"):
        text = "".join(json.dumps(x) + "\\n" for x in lines)
        return lambda: subprocess.Popen(["sh", "-c", f"{then}; printf '{text}'; {then}"], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE)
    old = R.DEBOUNCE, signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGHUP)
    try:
        reset()
        R.DEBOUNCE = 0.05
        SWAY.add(terminal(HOME))
        r = R.watch(spawn=feed({"change": "exit"}))
        check("loop-saves-then-ends", r.code == "SESSION_GONE" and len(windows()) == 1, (r.code, windows()))
        check("loop-lock-free-again", R.watch(spawn=feed({"change": "exit"})).code == "SESSION_GONE")
        # the marker of a restore: it goes after GUARD seconds, at a log-out before, and stays after a crash
        for name, guard, logout_, down, want in (("holds", 0, False, False, False), ("logout", 99, True, True, False),
                                                 ("crash", 99, False, True, True)):
            reset()
            put(R.path(), doc(win()))
            R.GUARD, keep = guard, R.GUARD

            def spawn():
                put(logout.marker(), "") if logout_ else None
                SWAY.down = down
                return feed({"change": "exit"} if not down else {"change": "x"})()
            real_start = R.start

            def start():
                with starts():
                    return real_start()
            R.start = start
            R.watch(spawn=spawn)
            R.start, R.GUARD = real_start, keep
            check(f"guard-{name}", os.path.exists(R.marker()) is want)
        reset()
        SWAY.add(terminal(HOME))
        with R.locked("session-watch.lock"):
            check("loop-only-one", R.watch().code == "ALREADY_RUNNING")
        reset()
        SWAY.add(terminal(HOME))

        def term():
            os.kill(os.getpid(), signal.SIGTERM)
            return feed(then="sleep 5")()
        r = R.watch(spawn=term)
        check("loop-sigterm-does-not-save", r.code == "SESSION_ENDED" and not os.path.exists(R.path()), r.code)
    finally:
        R.DEBOUNCE = old[0]
        signal.signal(signal.SIGTERM, old[1])
        signal.signal(signal.SIGHUP, old[2])


def trials():
    real = REAL_TRIAL
    reset()
    old = slots.running, image.read_trial
    try:
        slots.running = lambda: ("0", "b")
        for state, slot, want in (("pending", "b", "wait"), ("waiting", "b", "wait"), ("unkept", "b", "unkept"), ("pending", "a", "none")):
            image.read_trial = lambda s=state, k=slot: {"slot": k, "state": s}
            check(f"trial-{state}-{slot}", real() == want, real())
        image.read_trial = lambda: None
        check("no-trial", real() == "none")

        def usb():
            raise slots.SlotError("usb")
        slots.running = usb
        check("usb-no-trial", real() == "none")
    finally:
        slots.running, image.read_trial = old
    put(R.path(), doc(win()))
    states = ["wait", "wait", "none"]
    seen = []
    R.trial = lambda: (seen.append(len(STARTED)), states.pop(0))[1]
    R.pause, keep = (lambda s: None), R.pause
    with starts():
        got = R.start()
    check("restores-after-the-trial", got == "restored" and seen == [0, 0, 0] and len(STARTED) == 1, (got, seen))
    reset()
    put(R.path(), doc(win()))
    R.trial = lambda: "unkept"
    with starts():
        got = R.start()
    R.pause = keep
    check("not-kept-nothing-opens", got == "trial" and not STARTED and os.path.exists(R.held_path()))
    check("not-kept-nothing-recorded", R.Recorder([win()] * 2).tick() == "held")


def commands():
    reset()
    check("on-by-default", cli_run()["data"]["on"] is True and cli_run("status")["data"]["paused"] is False)
    put(R.path(), doc(win(), view("notes", "browse")))
    put(R.previous(), doc(win()))
    st = cli_run("status")
    check("status-counts", st["data"]["terminals"] == 1 and st["data"]["views"] == 1, st)
    check("pause", cli_run("pause")["ok"] and R.settings() == {"restore": True, "paused": True} and len(windows()) == 2)
    SWAY.add(terminal(HOME))
    check("resume-records-now", cli_run("resume")["ok"] and not R.settings()["paused"] and len(windows()) == 1)
    check("forget-both", cli_run("forget")["ok"] and not os.path.exists(R.path()) and not os.path.exists(R.previous())
          and R.settings()["restore"])
    put(R.path(), doc(win()))
    put(R.previous(), doc(win()))
    put(R.marker(), "")
    check("off-both", cli_run("off")["ok"] and not any(os.path.exists(p) for p in (R.path(), R.previous(), R.marker())))
    check("off-not-recorded", R.store([win()]) == "OFF" and not os.path.exists(R.path()))
    put(R.path(), doc(win()))
    with starts():
        check("off-opens-nothing", R.start() == "off" and not STARTED and cli_run("now")["code"] == "RESTORE_OFF")
    check("off-no-pause", cli_run("pause")["code"] == "RESTORE_OFF" and cli_run("resume")["code"] == "RESTORE_OFF")
    check("on-again", cli_run("on")["ok"] and R.settings()["restore"])
    # not in a desktop, or with the home locked
    os.environ["OSYR_HOME_LOCKED"] = "1"
    check("home-locked", R.watch().code == "RESTORE_NO_SESSION" and "HOME_LOCKED" in log())
    os.environ.pop("OSYR_HOME_LOCKED")
    sock = os.environ.pop("SWAYSOCK")
    check("no-desktop", cli_run("now")["code"] == "RESTORE_NO_SESSION" and R.watch().code == "RESTORE_NO_SESSION")
    os.environ["SWAYSOCK"] = sock
    # the layout's mark names this sway
    check("layout-not-ready", not screenlayout.is_ready())
    screenlayout.note_ready()
    check("layout-ready", screenlayout.is_ready())
    os.environ["SWAYSOCK"] = "/another"
    check("layout-of-another-session", not screenlayout.is_ready())


def two_people():
    reset()
    R.store([win()])
    R.store_settings(True, True)
    mine = R.path()
    person("berta")
    reset(ana=False)
    check("two-people-apart", R.path() != mine and windows() == [] and R.settings() == {"restore": True, "paused": False})
    cli_run("off")
    person("ana")
    check("other-person-untouched", len(windows()) == 1 and R.settings()["paused"])


def surroundings():
    reset()
    files = (R.path(), R.previous(), R.temporary(), R.marker(), R.missing_path())
    check("hidden-from-the-assistant", all(zones.hidden(p) for p in files), [p for p in files if not zones.hidden(p)])
    check("not-in-the-backup", all(os.path.relpath(p, HOME) in backup.NEVER for p in files))
    # the table against the applications themselves
    sys.path.insert(0, falkencli.LIB)
    from falken import app as falken_app
    for app, (title, caps) in R.VIEWS.items():
        folder = os.path.join(OVERLAY, "usr", "lib", "falken", "apps")
        m = json.load(open(os.path.join(folder, app + ".json")))
        code = next(c for c in m["command"] if c.endswith(".py")).replace("{dir}", folder)
        sys.path.insert(0, os.path.dirname(code))
        spec = importlib.util.spec_from_file_location("app_" + app, code)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        a = next(v for v in vars(mod).values() if isinstance(v, falken_app.App))
        found = a.caps
        for cap, args in caps.items():
            c = found.get(cap)
            check(f"view-table {app}.{cap}", c is not None and c.risk == "read" and c.view and not c.network
                  and set(args) <= set(c.params or {}), c and (c.risk, c.view, c.network, c.params))
        check(f"view-title {app}", title == a.title, a.title)
    # the assistant: its parser has no such command, and says of it what it says of any word that is none
    people = cli.help_for(["ui"])
    check("person-has-it", "restore" in people)

    def error(words):
        try:
            cli.build_parser().parse_args(words)
        except (cli.UsageError, SystemExit) as e:
            return str(e)
        return None
    loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "usr", "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
    try:
        loader.exec_module(chat)
        check("chat-has-not", "restore" not in cli.help_for(["ui"]) and error(["ui", "restore", "off"]) is not None)
        a, b = error(["ui", "restore"]), error(["ui", "nonsense"])
        check("chat-answer-is-the-usual-one", a and a.replace("restore", "nonsense") == b, (a, b))
    finally:
        cli.ui.PERSON_COMMANDS = True
    os.environ["OSYR_CHAT_SESSION"] = "x"
    check("chat-command-has-not", error(["ui", "restore", "off"]) is not None)
    os.environ.pop("OSYR_CHAT_SESSION")
    check("person-parses", isinstance(cli.build_parser().parse_args(["ui", "restore", "off"]), argparse.Namespace))
    with open(os.path.join(OVERLAY, "etc", "sway", "config")) as f:
        lines = f.read().splitlines()
    check("sway-starts-it", "exec osyr ui restore watch" in lines and not any(x.startswith("exec_always osyr ui restore") for x in lines))


def bwin(ws="3", **k):
    return win("browser", ws, output="", open={}, **k)


def launched():
    return [p for p in STARTED if p.argv[0] == R.BROWSER_ARGV[0]]


def places(app=None):
    app = app or ob.APP_ID
    return sorted((n, w["floating"], w["full"]) for n, l in SWAY.ws.items() for w in l if w["app_id"] == app)


def other_browser_windows():
    """The third kind: the other browser (Firefox)."""
    check("browser-argv-is-the-launcher", R.BROWSER_ARGV == ("/usr/lib/osyr/osyr-other-browser",)
          and os.path.exists(OVERLAY + R.BROWSER_ARGV[0]))
    # recording
    reset()
    pid = firefox()
    SWAY.add(pid, "2", app_id=ob.APP_ID, floating=True)
    SWAY.add(pid, "5", app_id=ob.APP_ID, focus=True)
    SWAY.add(proc(1, ["evil"]), "4", app_id=ob.APP_ID)      # (the name alone proves nothing)
    got = R.snapshot()
    check("browser-recorded", got == [bwin("2", floating=True), bwin("5", order=1, focused=True)], got)
    R.store(got)
    raw = open(R.path()).read()
    check("browser-keys-only", all(set(w) == {"kind", "workspace", "output", "order", "floating", "fullscreen", "focused",
                                              "open"} and w["open"] == {} and w["output"] == ""
                                   for w in json.loads(raw)["windows"]), raw)
    check("browser-nothing-of-it", not any(x in raw for x in ("SECRET", "firefox", "other-browser", "profile", "http")), raw)
    st = cli_run("status")
    check("browser-counted", st["data"]["browser"] == 2 and st["data"]["terminals"] == 0, st)
    check("browser-forgotten", cli_run("forget")["ok"] and not windows())

    # the restore: after the terminals and views, once, fixed argv and environment
    reset()
    chat = SWAY.add(proc(1, ["foot"], R.FOOT), "1", focus=True)
    os.environ.update(OSYR_CHAT_SESSION="x", FALKEN_VIEW_CMD=json.dumps(["/usr/bin/foot", "{title}", "{app}"]))
    os.environ[ob.DESKTOP_ENV] = "9"
    put(R.path(), doc(bwin("3", floating=True), bwin("4", order=1, fullscreen=True), bwin("6", order=2),
                      win(ws="2", order=3), view("notes", "browse", "7", order=4)))
    FakePopen.ff_windows, FakePopen.grabs = 3, True
    with starts():
        got = R.start()
    os.environ.pop("OSYR_CHAT_SESSION")
    os.environ.pop(ob.DESKTOP_ENV)
    check("browser-last-and-once", got == "restored" and len(STARTED) == 3 and STARTED[-1].argv == list(R.BROWSER_ARGV),
          [p.argv for p in STARTED])
    p = launched()[0]
    check("browser-environment", p.env.get(ob.STAY_ENV) == "1" and p.env.get(ob.DESKTOP_ENV) == "3"
          and "OSYR_CHAT_SESSION" not in p.env and not any(k.startswith("FALKEN_") for k in p.env)
          and not p.k.get("shell") and p.cwd == HOME, (p.env.get(ob.STAY_ENV), p.env.get(ob.DESKTOP_ENV), p.cwd))
    check("browser-on-their-desktops", places() == [("3", True, 0), ("4", False, 1), ("6", False, 0)], places())
    check("browser-focus-given-back", SWAY.focus == chat and SWAY.shown == "1", (SWAY.focus, chat, SWAY.sent))
    check("browser-restored-clean-log", "3 opened" not in log() and "0 failed" in log() and not R.missing(), log())

    # more windows than kept are left, fewer are no failure; the focused one gets the focus
    for n, want in ((3, [("3", False, 0), ("4", False, 0), ("4", False, 0)]), (1, [("3", False, 0)])):
        reset()
        put(R.path(), doc(bwin("4"), bwin("3", order=1)) if n == 3 else
            doc(bwin("3"), bwin("4", order=1), bwin("5", order=2)))
        FakePopen.ff_windows = n
        with starts():
            R.start()
        got = places()
        check(f"browser-{n}-windows", got == want and len(launched()) == 1 and not R.missing() and not NOTICES, (got, NOTICES))
    reset()
    SWAY.add(proc(1, ["foot"], R.FOOT), "1", focus=True)
    put(R.path(), doc(bwin("3", focused=True)))
    R.Person.typed, real = (lambda self: False), R.Person.typed
    with starts():
        R.start()
    R.Person.typed = real
    check("browser-focus-restored", SWAY.shown == "3" and SWAY.focus == SWAY.ws["3"][0]["id"], (SWAY.shown, SWAY.sent))

    # hostile entries: the same fixed start at most once, a bad desktop is the launcher's own
    extra = {"url": "http://evil.example/", "argv": ["rm", "-rf"], "profile": "/tmp/x", "env": {"LD_PRELOAD": "/x"}}
    for name, entries, desktop in (
            ("extra-fields", [dict(bwin("3"), **extra, open=dict(extra))], "3"),
            ("200-entries", [dict(bwin("3"), **extra) for _ in range(200)], "3"),
            *[(f"desktop-{i}", [dict(bwin(), workspace=ws)], None) for i, ws in
              enumerate(("next", "-3", "3; exec x", "9" * 40, "1000", "0", 7, 10 ** 30, ["3"], None, "3:web"))]):
        reset()
        put(R.path(), doc(*entries))
        with starts():
            R.start()
        p = launched()
        check(f"browser-hostile-{name}", len(STARTED) == 1 and len(p) == 1 and p[0].argv == list(R.BROWSER_ARGV)
              and p[0].env.get(ob.DESKTOP_ENV) == desktop and "LD_PRELOAD" not in p[0].env
              and not any("evil" in str(x) for x in p[0].env.values()), (len(STARTED), p and p[0].env.get(ob.DESKTOP_ENV)))
    check("browser-at-most-30", len(windows()) <= 30)

    # already running (with a window, or not yet): not started
    for n in (1, 0):
        reset()
        pid = firefox()
        if n:
            SWAY.add(pid, "8", app_id=ob.APP_ID)
        put(R.path(), doc(bwin("3"), bwin("4", order=1)))
        with starts():
            got = cli_run("now")
        check(f"browser-running-{n}", got["ok"] and got["data"]["already"] == 2 and not STARTED
              and [x for x in places() if x[0] != "8"] == [], (got, STARTED))

    # removed: not started, its windows leave what is kept, no notice
    reset()
    install_firefox(False)
    put(R.path(), doc(win(ws="2"), bwin("3", order=1), bwin("4", order=2)))
    with starts():
        got = R.start()
    check("browser-gone", got == "restored" and len(STARTED) == 1 and not launched() and not NOTICES
          and [w["kind"] for w in windows()] == ["terminal"] and not R.missing() and "BROWSER_NOT_INSTALLED" in log(),
          (got, windows(), NOTICES, log()))
    reset()
    install_firefox(False)
    put(R.path(), doc(bwin()))
    with starts():
        R.start()
    check("browser-gone-alone", not STARTED and not NOTICES and not windows() and not R.missing(), (windows(), NOTICES))

    # the browser is never a window "that could not be opened": no notice, nothing kept apart
    for name, code, later in (("refused", 1, False), ("late", 0, True)):
        reset()
        FakePopen.launcher, FakePopen.ff_windows = code, 0
        put(R.path(), doc(bwin("3", floating=True), win(ws="2", order=1)))
        with starts():
            R.start()
        check(f"browser-{name}-silent", len(launched()) == 1 and not R.missing() and not os.path.exists(R.missing_path())
              and not NOTICES and "NO_WINDOW" in log() and "0 failed" in log() and len(R.LATE) == later,
              (R.missing(), NOTICES, R.LATE, log()))
    pid = launched()[0].ff_pid                  # its window, late, comes: to its desktop, once
    con = SWAY.add(pid, "1", app_id=ob.APP_ID)
    R.adopt()
    check("browser-late-adopted", not R.LATE and places() == [("3", True, 0)] and "CAME_LATE" in log()
          and not R.missing(), (places(), R.LATE))
    os.unlink(R.marker())
    clock = Clock()
    rec = R.Recorder(windows(), clock)
    clock.t += 40
    rec.tick()
    check("browser-late-recorded", [w["kind"] for w in windows()].count("browser") == 1, windows())
    SWAY.ws["3"].clear()                        # closed on purpose: it is dropped, and stays so
    shutil.rmtree(os.path.join(FAKE_PROC, str(pid)))
    rec.event(json.dumps({"change": "close", "container": {}}))
    clock.t += 40
    check("browser-closed-on-purpose-dropped", rec.tick() == "saved" and "browser" not in [w["kind"] for w in windows()]
          and not R.missing(), (windows(), R.missing()))
    # a late one that never comes and whose process is gone is forgotten
    reset()
    FakePopen.ff_windows = 0
    put(R.path(), doc(bwin()))
    with starts():
        R.start()
    shutil.rmtree(FAKE_PROC)
    os.makedirs(FAKE_PROC)
    R.adopt()
    check("browser-late-gone", not R.LATE and not R.missing(), R.LATE)

    # closed by the person while it is waited for: a line of the trace, nothing else
    reset()
    put(R.path(), doc(bwin()))
    waits = []

    def closing(self):
        waits.append(1)
        if len(waits) == 2:
            SWAY.ws["3"].clear()
        return None if len(waits) < 3 else 0
    real_init = FakePopen.__init__

    def init(self, *a, **k):
        real_init(self, *a, **k)
        self.poll = lambda: closing(self)
    FakePopen.__init__ = init
    R.BROWSER_WAIT, R.BROWSER_SETTLE, keep = 30, 30, (R.BROWSER_WAIT, R.BROWSER_SETTLE)
    with starts():
        R.start()
    FakePopen.__init__ = real_init
    R.BROWSER_WAIT, R.BROWSER_SETTLE = keep
    check("browser-closed-meanwhile", "BROWSER_CLOSED" in log() and not R.missing() and not NOTICES and not R.LATE,
          (log(), NOTICES))
    # a `missing` file that names one (never written here) is not opened from it
    reset()
    put(R.missing_path(), doc(bwin()))
    with starts():
        R.start()
    check("browser-never-from-missing", not STARTED, STARTED)

    # terminals and views are finished (floating, full screen, focus) before the browser is started
    for focused in ("terminal", "browser"):
        reset()
        chat = SWAY.add(proc(1, ["foot"], R.FOOT), "1", focus=True)
        put(R.path(), doc(win(ws="2", floating=True, focused=focused == "terminal"),
                          win(ws="4", fullscreen=True, order=1), bwin("3", order=2, focused=focused == "browser")))
        before = []

        def init(self, argv, *a, **k):
            if argv[0] == R.BROWSER_ARGV[0]:
                before.append((list(SWAY.sent), SWAY.shown))
            real_init(self, argv, *a, **k)
        FakePopen.__init__, FakePopen.grabs = init, True
        R.Person.typed, typed = (lambda self: False), R.Person.typed
        with starts():
            R.start()
        FakePopen.__init__, R.Person.typed = real_init, typed
        sent, shown = before[0]
        check(f"finished-before-the-browser-{focused}", any(x[1:] == ["floating", "enable"] for x in sent)
              and any(x[1:] == ["fullscreen", "enable"] for x in sent)
              and shown == ("2" if focused == "terminal" else "1"), (shown, sent))
        check(f"focus-after-the-browser-{focused}", SWAY.shown == ("2" if focused == "terminal" else "3")
              and SWAY.focus == SWAY.ws[SWAY.shown][0]["id"] and "0 touched" in log(), (SWAY.shown, SWAY.focus, SWAY.sent))

    # a browser window that takes the focus on the desktop it belongs to (nothing moves it): given back by restore
    reset()
    chat = SWAY.add(proc(1, ["foot"], R.FOOT), "1", focus=True)
    put(R.path(), doc(bwin("1")))
    FakePopen.grabs = True
    with starts():
        R.start()
    check("browser-focus-only-we-can-give-back", SWAY.focus == chat and places() == [("1", False, 0)], (SWAY.focus, chat))

    # nothing is moved while the launcher still places (it would move it back)
    reset()
    put(R.path(), doc(bwin("3"), bwin("4", order=1)))
    FakePopen.ff_windows = 2
    early = []

    def init(self, *a, **k):
        real_init(self, *a, **k)
        polls = []

        def poll():
            polls.append(1)
            if len(polls) < 6:
                early.extend(x for x in SWAY.sent if "move" in x)
                return None
            return 0
        self.poll = poll
    FakePopen.__init__ = init
    with starts():
        R.start()
    FakePopen.__init__ = real_init
    check("browser-waits-for-its-launcher", not early and places() == [("3", False, 0), ("4", False, 0)], (early, places()))

    # fewer windows than kept: the settle time ends it, long before the bound
    reset()
    put(R.path(), doc(bwin("3"), bwin("4", order=1)))
    R.BROWSER_WAIT, keep = 60, R.BROWSER_WAIT
    began = time.monotonic()
    with starts():
        R.start()
    R.BROWSER_WAIT = keep
    check("browser-settles", time.monotonic() - began < 20 and places() == [("3", False, 0)], time.monotonic() - began)

    # locked or turned off after the terminals: looked at again before the browser
    for what in ("locked", "off"):
        reset()
        put(R.path(), doc(win(ws="2"), bwin()))
        naps = []

        def init(self, argv, *a, **k):
            real_init(self, argv, *a, **k)
            if argv[0] == "/usr/bin/osyr-term":
                if what == "locked":
                    LOCKED[0] = True
                else:
                    R.store_settings(False, False)

        def nap(s):
            if LOCKED[0]:
                naps.append(len(launched()))
                LOCKED[0] = len(naps) < 5
        FakePopen.__init__, R.SLEEP = init, nap
        with starts():
            R.start()
        FakePopen.__init__, R.SLEEP = real_init, lambda s: None
        ok = len(naps) >= 5 and not any(naps) and len(launched()) == 1 if what == "locked" else not launched()
        check(f"browser-rechecks-{what}", ok, (naps, STARTED))

    # closing windows: fewer are saved only after the quiet, nothing once the log-out marker is there
    reset()
    clock = Clock()
    pid = firefox()
    SWAY.add(pid, "2", app_id=ob.APP_ID)
    SWAY.add(pid, "3", app_id=ob.APP_ID)
    R.store(R.snapshot())
    rec = R.Recorder(windows(), clock)
    put(logout.marker(), "")
    SWAY.ws["3"].clear()
    SWAY.ws["2"].clear()
    rec.event(json.dumps({"change": "close", "container": {}}))
    clock.t += 40
    check("browser-logout-not-saved", rec.tick() == "stopping" and len(windows()) == 2, windows())
    os.unlink(logout.marker())
    rec.event(json.dumps({"change": "close", "container": {}}))
    clock.t += 2.1
    check("browser-fewer-waits", rec.tick() == "waiting" and len(windows()) == 2, windows())
    clock.t += 10
    check("browser-fewer-saved", rec.tick() == "saved" and not windows(), windows())

    # a new version that was not kept: the browser is not put apart when the hold ends
    reset()
    put(R.path(), doc(win(ws="2"), bwin()))
    R.trial = lambda: "unkept"
    with starts():
        R.start()
    R.trial = lambda: "none"
    check("browser-hold-lifted", R.lift() and [w["kind"] for w in R.missing()] == ["terminal"]
          and [w["kind"] for w in windows()] == ["browser"], (R.missing(), windows()))

    # a trial: it waits
    reset()
    put(R.path(), doc(bwin()))
    states = ["wait", "wait", "none"]
    seen = []
    R.trial = lambda: (seen.append(len(STARTED)), states.pop(0))[1]
    R.pause, keep = (lambda s: None), R.pause
    with starts():
        R.start()
    R.pause = keep
    check("browser-waits-for-the-trial", seen == [0, 0, 0] and len(launched()) == 1, (seen, STARTED))

    # the launcher itself, quiet and with no address, when it is not installed: nothing said, nothing downloaded
    reset()
    install_firefox(False)
    asked = []
    real = ob.start_install, ob.say, ob.condition
    ob.start_install = lambda url: asked.append("install") or 75
    ob.say = lambda *a, **k: asked.append("say")
    os.environ.update({"WAYLAND_DISPLAY": "wayland-x", ob.STAY_ENV: "1", ob.RESTORE_ENV: "1"})
    try:
        rc = ob.launch([])
        check("launcher-restore-never-downloads", rc == 1 and not asked, (rc, asked))
        os.environ.pop(ob.RESTORE_ENV)
        ob.launch([])       # (the quiet mode of another caller is as before)
        check("launcher-others-still-install", "install" in asked, asked)
    finally:
        ob.start_install, ob.say, ob.condition = real
        os.environ.pop("WAYLAND_DISPLAY")
        os.environ.pop(ob.STAY_ENV, None)
        os.environ.pop(ob.RESTORE_ENV, None)
    quiet_start()


def quiet_start():
    """A restore's start shows no notice; every other start shows what it showed."""
    names = ("installed", "condition", "profile_dir", "cache_dir", "foreign_files", "running", "say", "place",
             "remind_at_launch", "memory_place")
    real = {n: getattr(ob, n) for n in names}

    class Child:
        pid = 4242

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("x", timeout)
    for case in ("unsafe", "failed-update", "vault", "foreign"):
        for restoring in (True, False):
            reset()
            told = []

            def installed(top=None):
                if case == "unsafe":
                    raise ob.Refused("UNSAFE_INSTALL", "unsafe")
                return "1", FFPROG
            ob.installed = installed
            ob.condition = lambda st, v: {"state": "failed" if case == "failed-update" else "ok", "version": v,
                                          "error": {"code": "X"}}
            ob.profile_dir, ob.cache_dir = lambda home=None: TMP, lambda home, make=True: TMP
            ob.foreign_files = lambda env=None: ["/x"] if case == "foreign" else []
            ob.running, ob.place = lambda *a, **k: None, lambda *a, **k: True
            ob.say = lambda *a, **k: told.append(a[1])
            ob.remind_at_launch = lambda: told.append("vault") if case == "vault" else False
            os.environ.update({"WAYLAND_DISPLAY": "wayland-x", ob.DESKTOP_ENV: "3", ob.STAY_ENV: "1"})
            if restoring:
                os.environ[ob.RESTORE_ENV] = "1"
            popen, ob.subprocess.Popen = ob.subprocess.Popen, lambda *a, **k: Child()
            try:
                ob.launch([])
            finally:
                ob.subprocess.Popen = popen
                for k in ("WAYLAND_DISPLAY", ob.DESKTOP_ENV, ob.STAY_ENV, ob.RESTORE_ENV):
                    os.environ.pop(k, None)
                for n, v in real.items():
                    setattr(ob, n, v)
            check(f"notice-{case}-restore-{restoring}", bool(told) is not restoring, told)


REAL_TRIAL = R.trial
if __name__ == "__main__":
    for part in (hostile_files, recording, when_saved, opening, fixes, loop, trials, commands, two_people, other_browser_windows,
                 surroundings):
        part()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} cases pass")
    sys.exit(1 if FAILED else 0)
