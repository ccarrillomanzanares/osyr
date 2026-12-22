#!/usr/bin/env python3
"""OSYR — the layout of the screens OSYR remembers (osyr/screenlayout.py) against a fake sway.

Usage: tests/screenlayout_cases.py     prints the cases that fail; exit code 1 if any.
Nothing real runs: swaymsg is replaced by a small pretend sway (outputs, workspaces, the commands that change them,
and a record of every command it was given), in a temporary home. The state file, the log, the debounce (with a
clock the test moves), the watcher's loop on a pipe, and the commands through osyr's own parser are all the real code.
"""
import json
import os
import re
import stat
import sys
import tempfile
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-screenlayout-"))
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_STATE_HOME=os.path.join(HOME, "state"),
                  XDG_RUNTIME_DIR=os.path.join(HOME, "run"))
os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import cli, display, screenlayout as sl  # noqa: E402

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


class Sway:
    """A pretend sway: a laptop panel and, when plugged, an HDMI monitor."""

    def __init__(self):
        self.sent = []
        self.down = False
        self.assign = {}        # workspace name -> output, from `workspace <name> output <output>`
        self.delay = 0          # seconds before an `output` command shows (real sway: a few ms after it answers)
        self.pending = []
        self.outputs = []
        self.workspaces = []
        self.frozen = None      # "power": an output command answers success and changes nothing while two screens are
        #                         lit (the 2014 laptop, radeon, 22 Dec 2026); "never": nothing ever changes; "own":
        #                         a change takes only while the screen's own power is off (the single-screen variant:
        #                         invented, nothing on hardware says a screen behaves so)
        self.power_fails = set()    # outputs whose `power on` answers success and leaves them dark
        # Not modelled: a screen plugged in or unplugged while its power is off (what sway and the driver do then is
        # not known), and sway's own refusal of a power command.
        self.ignored = []       # the commands it answered and did not carry out
        self.plug_laptop()

    def mode(self, w, h, r=60000):
        return {"width": w, "height": h, "refresh": r}

    def plug_laptop(self):
        self.outputs = [self.out("eDP-1", "BOE", "0x07C9", "0", 1366, 768, 0)]
        self.workspaces = [{"name": "1", "output": "eDP-1", "focused": True}]

    def out(self, name, make, model, serial, w, h, x, active=True, scale=1.0, transform="normal", extra=(),
            **more):
        modes = [self.mode(w, h), *extra]
        o = {"name": name, "make": make, "model": model, "serial": serial, "active": active, "power": True, "scale": scale,
             "transform": transform, "modes": modes, "non_desktop": False, **more}
        if active:
            o["current_mode"] = self.mode(w, h)
            o["rect"] = {"x": x, "y": 0, "width": w, "height": h}
        return o

    def plug_hdmi(self, name="HDMI-A-1", serial="H4ZN800123"):
        # sway puts a new screen to the right, on, with the workspaces where they were
        self.outputs.append(self.out(name, "Dell", "U2415", serial, 1920, 1080, 1366,
                                     extra=(self.mode(1600, 900),)))

    def unplug(self, name):
        self.outputs = [o for o in self.outputs if o["name"] != name]
        for w in self.workspaces:       # sway moves what was on it to a screen that is left
            if w["output"] == name:
                w["output"] = self.outputs[0]["name"]

    def get(self, name):
        return next(o for o in self.outputs if o["name"] == name)

    def swaymsg(self, *args):
        if self.down:
            return False, "no sway"
        if args[:1] == ("-t",):
            if args[1] == "get_outputs":
                now = time.monotonic()
                for t, a in [p for p in self.pending if p[0] <= now]:
                    self.output(a)
                self.pending = [p for p in self.pending if p[0] > now]
                return True, json.dumps(self.outputs)
            if args[1] == "get_workspaces":
                return True, json.dumps(self.workspaces)
            return True, "[]"
        self.sent.append(list(args))
        if args[0] == "output":
            if self.delay:
                self.pending.append((time.monotonic() + self.delay, args))
            else:
                self.output(args)
        elif args[0] == "workspace":
            a = list(args[1:])
            if "output" in a:       # sway/commands/workspace.c: every word before `output` is the name
                k = a.index("output")
                self.assign[" ".join(a[:k])] = a[k + 1]
            else:
                while a[:1] == ["--no-auto-back-and-forth"]:
                    a = a[1:]
                if a[:1] == ["number"] and len(a) == 2:
                    name = a[1]
                elif len(a) == 1:
                    name = a[0]
                else:
                    return False, "bad workspace command"
                for w in self.workspaces:
                    w["focused"] = w["name"] == name
                if not any(w["name"] == name for w in self.workspaces):
                    self.workspaces.append({"name": name, "output": self.assign.get(name, self.outputs[0]["name"]),
                                            "focused": True})
        elif args[:2] == ("move", "workspace"):
            next(w for w in self.workspaces if w["focused"])["output"] = args[4]
        return True, ""

    def lit_count(self):
        return sum(1 for o in self.outputs if o["active"] and o.get("power", True))

    def output(self, args):
        o = self.get(args[1])
        if args[2] == "power":
            if args[3] == "on" and args[1] in self.power_fails:
                return
            if args[3] == "on" and not o["active"]:     # (assumed: asked to show, a screen that is off comes on)
                self.output([args[0], args[1], "enable"])
            o["power"] = args[3] == "on"
            return
        if (self.frozen == "never" or (self.frozen == "power" and self.lit_count() > 1)
                or (self.frozen == "own" and o["active"] and o.get("power", True))):
            self.ignored.append(list(args))         # "Backend commit failed": answered, not done
            return
        i = 2
        while i < len(args):
            w = args[i]
            if w == "enable":
                o["active"] = True
                o.setdefault("current_mode", dict(o["modes"][0]))
                o.setdefault("rect", {"x": 0, "y": 0, "width": o["modes"][0]["width"],
                                      "height": o["modes"][0]["height"]})
            elif w == "disable":
                o["active"] = False
                o.pop("current_mode", None)
                o.pop("rect", None)
            elif w == "mode":
                # sway: the offered mode of that size with the closest refresh, and success; a size the screen does
                # not offer falls back to its preferred mode (the first here), and success too
                m = re.fullmatch(r"(\d+)x(\d+)(?:@([\d.]+)Hz)?", args[i + 1])
                want = (int(m[1]), int(m[2]))
                r = round(float(m[3]) * 1000) if m[3] else None
                same = [x for x in o["modes"] if (x["width"], x["height"]) == want]
                pick = (min(same, key=lambda x: abs(x["refresh"] - r)) if r is not None else same[0]) if same else o["modes"][0]
                o["current_mode"] = dict(pick)
                o["rect"].update(width=pick["width"], height=pick["height"])
                i += 1
            elif w == "scale":
                o["scale"] = float(args[i + 1])
                i += 1
            elif w == "transform":
                o["transform"] = args[i + 1]
                i += 1
            elif w == "position":
                o["rect"].update(x=int(args[i + 1]), y=int(args[i + 2]))
                i += 2
            i += 1


SWAY = Sway()
sl.sway = SWAY.swaymsg
display.swaymsg = SWAY.swaymsg       # (the same pretend sway for the display commands)
from osyr import outputset  # noqa: E402
REAL_SLEEP = outputset.SLEEP


def reset(laptop_only=True):
    SWAY.__init__()
    for f in (sl.path(), sl.path() + ".bad"):
        try:
            os.unlink(f)
        except OSError:
            pass
    if not laptop_only:
        SWAY.plug_hdmi()


def state():
    with open(sl.path()) as f:
        return json.load(f)


def tools_log():
    try:
        with open(os.path.join(os.environ["XDG_STATE_HOME"], "osyr", "tools.log")) as f:
            return f.read()
    except OSError:
        return ""


def desk():
    """The desk: the laptop and the monitor, with desktops 1 and 2 on the monitor, the monitor on the left."""
    reset(laptop_only=False)
    SWAY.workspaces = [{"name": "1", "output": "eDP-1", "focused": False}, {"name": "2", "output": "eDP-1",
                                                                          "focused": False},
                       {"name": "3", "output": "eDP-1", "focused": True}]
    SWAY.swaymsg("output", "HDMI-A-1", "scale", "1.5")
    SWAY.swaymsg("output", "HDMI-A-1", "position", "-1920", "0")
    for n in ("1", "2"):
        SWAY.swaymsg("workspace", "number", n)
        SWAY.swaymsg("move", "workspace", "to", "output", "HDMI-A-1")
    SWAY.swaymsg("workspace", "number", "3")
    SWAY.sent.clear()


def fresh_session():
    """The next login: the same two screens, sway's own defaults (everything on the laptop, the monitor to its right)."""
    SWAY.__init__()
    SWAY.plug_hdmi()
    SWAY.workspaces = [{"name": "1", "output": "eDP-1", "focused": True}]
    SWAY.sent.clear()


SAFE = re.compile(r"[A-Za-z0-9_.:@=-]+")


def only_safe(sent):
    return all(SAFE.fullmatch(a) for c in sent for a in c)


def put(doc):
    os.makedirs(os.path.dirname(sl.path()), exist_ok=True)
    with open(sl.path(), "w") as f:
        f.write(doc if isinstance(doc, str) else json.dumps(doc))
    os.chmod(sl.path(), 0o600)


def good_set(a="eDP-1x", b=None, enabled=True, **extra):
    s = {a: {"enabled": enabled, "width": 1366, "height": 768, "refresh": 60000, "scale": 1.0,
             "transform": "normal", "x": 0, "y": 0, **extra}}
    if b:
        s[b] = {"enabled": True, "width": 1920, "height": 1080, "x": 1366, "y": 0}
    return {"screens": s, "workspaces": {}}


def main():
    # --- one screen: saved when changed, put back
    reset()
    check("first-save", sl.save_now()[0] is True)
    SWAY.swaymsg("output", "eDP-1", "scale", "1.25")
    r = sl.save_now()
    st = state()
    check("save-one", r[0] and st["sets"][0]["screens"]["BOE 0x07C9 0"]["scale"] == 1.25 and st["version"] == 1,
          json.dumps(st))
    check("state-private", stat.S_IMODE(os.stat(sl.path()).st_mode) == 0o600
          and stat.S_IMODE(os.stat(os.path.dirname(sl.path())).st_mode) == 0o700)
    check("save-same-twice-no-write", sl.save_now()[0] is False)
    SWAY.swaymsg("output", "eDP-1", "scale", "1")
    SWAY.sent.clear()
    check("apply-one", sl.apply_now() == "APPLIED" and SWAY.get("eDP-1")["scale"] == 1.25
          and SWAY.sent == [["output", "eDP-1", "enable", "scale", "1.25"]], str(SWAY.sent))
    SWAY.sent.clear()
    check("apply-again-nothing", sl.apply_now() == "UNCHANGED" and SWAY.sent == [], str(SWAY.sent))

    # --- two screens: the real case (desktops 1 and 2 on the monitor)
    desk()
    r = sl.save_now()
    st = state()
    mon = "Dell U2415 H4ZN800123"
    two = next(s for s in st["sets"] if len(s["screens"]) == 2)
    check("save-two", r[0] and two["workspaces"] == {"1": mon, "2": mon, "3": "BOE 0x07C9 0"}
          and two["screens"][mon]["scale"] == 1.5 and two["screens"][mon]["x"] == -1920, json.dumps(two))
    fresh_session()
    check("apply-two", sl.apply_now() == "APPLIED", str(SWAY.sent))
    ws = {w["name"]: w["output"] for w in SWAY.workspaces}
    check("apply-two-screens", SWAY.get("HDMI-A-1")["scale"] == 1.5 and SWAY.get("HDMI-A-1")["rect"]["x"] == -1920,
          str(SWAY.outputs))
    check("apply-two-workspaces", ws.get("1") == "HDMI-A-1" and "2" not in ws, str(SWAY.workspaces))   # (2 is not made)
    check("apply-assigns-future-workspace", ["workspace", "2", "output", "HDMI-A-1"] in SWAY.sent
          and SWAY.assign.get("2") == "HDMI-A-1" and not any(" " in k for k in SWAY.assign)
          and "3" not in SWAY.assign, f"{SWAY.sent} {SWAY.assign}")
    check("apply-focus-back", ["workspace", "--no-auto-back-and-forth", "1"] in SWAY.sent
          and not any(c[:2] == ["workspace", "number"] for c in SWAY.sent), str(SWAY.sent))
    check("apply-argv-safe", only_safe(SWAY.sent), str(SWAY.sent))
    SWAY.swaymsg("workspace", "2")      # the person opens desktop 2 later: sway puts it on the assigned screen
    check("apply-future-workspace-lands", {w["name"]: w["output"] for w in SWAY.workspaces}.get("2") == "HDMI-A-1",
          str(SWAY.workspaces))
    # the same two screens on other connectors are the same set
    fresh_session()
    SWAY.outputs[1]["name"] = "DP-3"
    check("apply-other-connector", sl.apply_now() == "APPLIED" and SWAY.get("DP-3")["scale"] == 1.5
          and any(c[:2] == ["output", "DP-3"] for c in SWAY.sent), str(SWAY.sent))

    # --- unknown set: nothing
    reset()
    SWAY.plug_hdmi(serial="OTHER1")
    SWAY.sent.clear()
    check("unknown-set-nothing", sl.apply_now() == "NOT_REMEMBERED" and SWAY.sent == [], str(SWAY.sent))
    reset()
    SWAY.down = True
    check("no-sway", sl.apply_now() == "NO_SWAY" and sl.save_now() is None)

    # --- the watcher: plug, unplug, debounce, by-hand moves
    clock = [100.0]
    desk()
    sl.save_now()           # the desk layout is remembered
    SWAY.unplug("HDMI-A-1")
    sl.save_now()           # and the laptop alone
    w = sl.Watcher(debounce=1.5, clock=lambda: clock[0])
    SWAY.sent.clear()
    check("watch-start-laptop", w.start() in ("UNCHANGED", "APPLIED"))
    # plug the monitor: sway puts it on, to the right, with the default scale
    SWAY.plug_hdmi()
    SWAY.sent.clear()
    check("event-output", w.event('{"change": "unspecified"}') and w.dirty == 100.0)
    clock[0] = 100.5
    check("not-due-yet", not w.due() and abs(w.wait() - 1.0) < 1e-6)
    clock[0] = 101.6
    check("plug-applies", w.due() and w.tick() == "applied:APPLIED" and SWAY.get("HDMI-A-1")["scale"] == 1.5
          and SWAY.get("HDMI-A-1")["rect"]["x"] == -1920, str(SWAY.sent))
    check("plug-saved-nothing-itself", len(state()["sets"]) == 2)
    ws = {x["name"]: x["output"] for x in SWAY.workspaces}
    check("plug-workspaces-back", ws.get("1") == "HDMI-A-1", str(SWAY.workspaces))
    SWAY.sent.clear()
    clock[0] = 110
    w.event('{"change": "unspecified"}')
    clock[0] = 112
    check("after-apply-same-no-write", w.tick() == "same" and SWAY.sent == [])
    SWAY.unplug("HDMI-A-1")
    SWAY.sent.clear()
    w.event('{"change": "unspecified"}')
    clock[0] = 115
    check("unplug-applies-laptop-set", w.tick() in ("applied:UNCHANGED", "applied:APPLIED"))
    check("unplug-laptop-state-intact", any(len(s["screens"]) == 1 for s in state()["sets"]))
    # a workspace moved by hand
    SWAY.plug_hdmi()
    clock[0] = 120
    w.event('{"change": "unspecified"}')
    clock[0] = 122
    w.tick()
    SWAY.swaymsg("workspace", "number", "1")
    SWAY.swaymsg("move", "workspace", "to", "output", "eDP-1")
    SWAY.sent.clear()
    check("workspace-focus-event-ignored", not w.event('{"change": "focus", "current": {}, "old": {}}'))
    check("workspace-move-event", w.event('{"change": "move", "current": {"name": "1"}, "old": null}'))
    clock[0] = 130
    check("move-saved", w.tick() == "saved", "")
    two = next(s for s in state()["sets"] if len(s["screens"]) == 2)
    check("move-saved-value", two["workspaces"].get("1") == "BOE 0x07C9 0" and two["workspaces"].get("2") == mon,
          json.dumps(two["workspaces"]))
    # two quick changes: one look
    clock[0] = 200
    w.event('{"change": "unspecified"}')
    clock[0] = 200.8
    w.event('{"change": "move", "current": {}, "old": {}}')
    clock[0] = 201.5
    check("debounce-restarts", not w.due())
    clock[0] = 202.4
    check("debounce-one-look", w.due() and w.tick() in ("same", "saved") and not w.due() and w.wait() is None)
    check("junk-event-ignored", not w.event("not json") and not w.event("[1]") and w.dirty is None)

    # --- never everything off
    reset()
    put({"version": 1, "sets": [good_set("BOE 0x07C9 0", enabled=False)]})
    SWAY.sent.clear()
    r = sl.apply_now()
    check("all-off-ignored", not any("disable" in c for c in SWAY.sent) and SWAY.get("eDP-1")["active"], str(SWAY.sent))
    reset(laptop_only=False)
    two_off = {"screens": {"BOE 0x07C9 0": {"enabled": False}, mon: {"enabled": False}}, "workspaces": {}}
    put({"version": 1, "sets": [two_off]})
    sl.apply_now()
    check("all-off-two-ignored", all(o["active"] for o in SWAY.outputs) and not any("disable" in c for c in SWAY.sent),
          str(SWAY.sent))
    put({"version": 1, "sets": [{"screens": {"BOE 0x07C9 0": {"enabled": False}, mon: {"enabled": True}},
                                 "workspaces": {"1": mon}}]})
    SWAY.sent.clear()
    sl.apply_now()
    check("one-off-one-on-applied", not SWAY.get("eDP-1")["active"] and SWAY.get("HDMI-A-1")["active"]
          and ["output", "eDP-1", "disable"] in SWAY.sent, str(SWAY.sent))
    ws = {x["name"]: x["output"] for x in SWAY.workspaces}
    check("workspace-goes-to-the-screen-that-is-on", ws.get("1") == "HDMI-A-1", str(ws))

    # --- a mode the screen does not offer is not asked for
    reset()
    put({"version": 1, "sets": [good_set("BOE 0x07C9 0", width=1280, height=720)]})
    SWAY.sent.clear()
    sl.apply_now()
    check("mode-not-offered", not any("mode" in c for c in SWAY.sent), str(SWAY.sent))

    # --- the state file that cannot be trusted
    for name, content in (("not-json", "{{{"), ("not-object", "[1, 2]"), ("wrong-version", '{"version": 2, "sets": []}'),
                          ("unknown-top-key", '{"version": 1, "sets": [], "x": 1}'),
                          ("sets-not-list", '{"version": 1, "sets": {}}'), ("empty", "")):
        reset()
        put(content)
        SWAY.sent.clear()
        got = sl.apply_now()
        check(f"corrupt-{name}", got == "NOT_REMEMBERED" and os.path.exists(sl.path() + ".bad")
              and not os.path.exists(sl.path()) and SWAY.sent == [], f"{got} {SWAY.sent}")
        check(f"corrupt-{name}-saves-again", sl.save_now()[0] and state()["version"] == 1)
    if os.geteuid() != 0:
        check("corrupt-logged", "SCREEN_STATE_BAD" in tools_log() and '"tool": "screen layout"' in tools_log(),
              tools_log()[-300:])
    reset()
    put("x" * (sl.MAX_BYTES + 10))
    check("too-big-set-aside", sl.load() == [] and os.path.exists(sl.path() + ".bad"))
    reset()
    other = os.path.join(HOME, "elsewhere.json")
    with open(other, "w") as f:
        json.dump({"version": 1, "sets": [good_set("BOE 0x07C9 0")]}, f)
    os.makedirs(os.path.dirname(sl.path()), exist_ok=True)
    os.symlink(other, sl.path())
    check("symlink-refused", sl.load() == [] and os.path.exists(other), "")
    try:
        os.unlink(sl.path() + ".bad")
    except OSError:
        pass

    # --- hostile content in the state file (data, never commands)
    bad_sets = [
        good_set("a; exec rm -rf x"), good_set("Dell\nexec x"), good_set("x$(id)"), good_set("a`id`"),
        good_set("BOE 0x07C9 0", scale="1.0; exec x"), good_set("BOE 0x07C9 0", scale=float("nan")),
        good_set("BOE 0x07C9 0", scale=1e9), good_set("BOE 0x07C9 0", transform="90; exec x"),
        good_set("BOE 0x07C9 0", width="1366"), good_set("BOE 0x07C9 0", width=-4), good_set("BOE 0x07C9 0", x=True),
        good_set("BOE 0x07C9 0", extra_key=1), good_set("BOE 0x07C9 0", enabled="yes"),
        {"screens": {"BOE 0x07C9 0": {"enabled": True}}, "workspaces": {"1; exec x": "BOE 0x07C9 0"}},
        {"screens": {"BOE 0x07C9 0": {"enabled": True}}, "workspaces": {"1": "nobody"}},
        {"screens": {"BOE 0x07C9 0": {"enabled": True}}, "workspaces": [], "more": 1},
        {"screens": {}, "workspaces": {}}, "text", 7, None,
    ]
    reset()
    put(json.dumps({"version": 1, "sets": bad_sets}))
    check("hostile-all-dropped", sl.load() == [], str(sl.load()))
    SWAY.sent.clear()
    check("hostile-nothing-sent", sl.apply_now() == "NOT_REMEMBERED" and SWAY.sent == [])
    reset()
    put({"version": 1, "sets": [bad_sets[0], good_set("BOE 0x07C9 0", scale=1.75), bad_sets[4]]})
    SWAY.sent.clear()
    sl.apply_now()
    check("hostile-mixed-good-kept", SWAY.get("eDP-1")["scale"] == 1.75 and only_safe(SWAY.sent), str(SWAY.sent))
    ws_bad = {"screens": {"BOE 0x07C9 0": {"enabled": True}}, "workspaces": {"1": "BOE 0x07C9 0"}}
    put({"version": 1, "sets": [ws_bad]})
    check("known-keys-only-ok", len(sl.load()) == 1)

    # --- hostile names that come from sway (data)
    reset()
    SWAY.outputs.append(SWAY.out("HDMI-A-1; exec evil", "Dell", "U2415", "1", 800, 600, 1366))
    SWAY.outputs.append(SWAY.out("DP-2", "Evil\nexec x", "$(id)", "Unknown", 800, 600, 3000))
    SWAY.outputs.append(SWAY.out("DP-3", "Unknown", "Unknown", "", 800, 600, 4000))
    scr = sl.screens_now()
    names = [s["name"] for s in scr]
    ids = {s["name"]: s["id"] for s in scr}
    check("hostile-name-left-out", "HDMI-A-1; exec evil" not in names and names == ["eDP-1", "DP-2", "DP-3"], str(names))
    check("hostile-make-falls-to-connector", ids["DP-2"] == "DP-2" and ids["DP-3"] == "DP-3", str(ids))
    SWAY.workspaces.append({"name": "9; exec x", "output": "DP-2"})
    SWAY.workspaces.append({"name": "7", "output": "HDMI-A-1; exec evil"})
    sl.save_now()
    txt = open(sl.path()).read()
    check("hostile-not-saved", "exec" not in txt and "$(" not in txt, txt)
    check("unknown-make-uses-connector", "DP-3" in json.loads(txt)["sets"][0]["screens"])
    # two equal monitors without a serial
    reset()
    SWAY.outputs.append(SWAY.out("DP-1", "Acme", "M1", "", 1920, 1080, 1366))
    SWAY.outputs.append(SWAY.out("DP-2", "Acme", "M1", "", 1920, 1080, 3286))
    ids = sorted(s["id"] for s in sl.screens_now())
    check("twin-screens-told-apart", ids == ["Acme M1@DP-1", "Acme M1@DP-2", "BOE 0x07C9 0"], str(ids))

    # --- the bound
    reset()
    reset()
    sets = [good_set("BOE 0x07C9 0", b=f"Dell U2415 S{i:02d}") for i in range(20)]
    put({"version": 1, "sets": sets[:16]})
    SWAY.plug_hdmi(serial="S99")
    sl.save_now()
    got = [sorted(k for k in s["screens"] if k != "BOE 0x07C9 0")[0] for s in state()["sets"]]
    check("bound-16", len(got) == 16 and got[-1] == "Dell U2415 S99" and "Dell U2415 S00" not in got, str(got))
    put({"version": 1, "sets": sets})
    check("bound-on-read", len(sl.load()) == 16 and sl.load()[0]["screens"].keys() == sets[4]["screens"].keys())

    # --- the commands: parser, show, forget, help
    check("cli-valid", all(cli.validate(a) is None for a in (["screen", "layout"], ["screen", "layout", "show"],
                                                              ["screen", "layout", "forget"])))
    check("cli-bad", cli.validate(["screen", "layout", "nonsense"]) is not None)
    help_screen = cli.help_for(["screen"]) or ""
    help_layout = cli.help_for(["screen", "layout"]) or ""
    check("help-shows-layout", "layout" in help_screen and "forget" in help_layout and "show" in help_layout,
          help_layout)
    check("help-hides-service-steps", not any(w in help_layout for w in ("apply", "save", "watch")), help_layout)
    desk()
    sl.save_now()
    sent_before = len(SWAY.sent)
    r = cli_run(["screen", "layout"])
    text = sl.show().text
    check("show", r["ok"] and r["code"] == "OK" and r["data"]["remembered"] and "HDMI-A-1" in text
          and "desktops 1, 2" in text and r["say"], text)
    check("show-is-read-only", len(SWAY.sent) == sent_before)
    r = cli_run(["screen", "layout", "forget"])
    check("forget", r["ok"] and r["data"]["forgotten"] and r["say"]
          and not any(len(s["screens"]) == 2 for s in state()["sets"]), str(r))
    r = cli_run(["screen", "layout"])
    check("show-after-forget", r["ok"] and not r["data"]["remembered"] and r["hint"], str(r))
    r = cli_run(["screen", "layout", "forget"])
    check("forget-nothing", r["ok"] and not r["data"]["forgotten"], str(r))
    SWAY.down = True
    r = cli_run(["screen", "layout"])
    check("show-no-sway", not r["ok"] and r["code"] == "SCREEN_NO_SESSION" and r["hint"], str(r))
    SWAY.down = False

    # --- 'osyr ui display' saves at once
    reset(laptop_only=False)
    display.stop_mirror = lambda: None
    import types
    SWAY.sent.clear()
    r = display.display(types.SimpleNamespace(action="scale", name="HDMI-A-1", value="1.25"))
    two = next((s for s in state()["sets"] if len(s["screens"]) == 2), None)
    check("display-command-saves", r.ok and two and two["screens"][mon]["scale"] == 1.25, str(r.code))

    # --- the accessibility zoom is not kept as the scale
    reset()
    os.makedirs(os.environ["XDG_RUNTIME_DIR"] + "/osyr", exist_ok=True)
    from osyr import a11y
    a11y.save({**a11y.DEFAULTS, "zoom": 1.5})
    a11y.save_bases({"eDP-1": 1.0})
    SWAY.swaymsg("output", "eDP-1", "scale", "1.5")
    sl.save_now()
    check("zoom-not-kept", state()["sets"][0]["screens"]["BOE 0x07C9 0"]["scale"] == 1.0, json.dumps(state()))
    a11y.save({**a11y.DEFAULTS, "zoom": 1.0})

    # --- the service's own loop on a pipe: apply at the start, then follow, then end with sway
    reset()
    desk()
    sl.save_now()
    fresh_session()

    pipes = []

    def spawn():
        p = Pipe()
        pipes.append(p)
        threading.Timer(0.6, lambda: (setattr(SWAY, "down", True), os.close(p.w))).start()
        return p

    import threading
    res = sl.watch(debounce=0.2, retry=(0.01,), spawn=spawn)
    check("watch-ends-with-sway", res.code == "SESSION_GONE" and len(pipes) == 1, res.code)
    SWAY.down = False
    check("watch-applied-at-start", SWAY.get("HDMI-A-1")["scale"] == 1.5 and
          {w["name"]: w["output"] for w in SWAY.workspaces}.get("1") == "HDMI-A-1", str(SWAY.sent))
    fd = os.open(os.path.join(os.environ["XDG_RUNTIME_DIR"], "osyr", "screen-layout.lock"), os.O_RDWR)
    import fcntl
    fcntl.flock(fd, fcntl.LOCK_EX)
    check("watch-one-at-a-time", sl.watch(spawn=spawn).code == "ALREADY_RUNNING")
    os.close(fd)
    if os.geteuid() != 0:
        log = tools_log()
        check("log-has-no-workspace-names", "SAVED" in log and "APPLIED" in log and "exec" not in log, log[-400:])
        check("log-has-no-serial", "H4ZN800123" not in log and "S99" not in log and "Dell U2415" in log, log[-600:])
    more()
    outputset.SLEEP = lambda t: None
    try:
        not_taken()
    finally:
        outputset.SLEEP = REAL_SLEEP


def more():
    """The review of 21 Dec 2026 (screens-remember): each case here failed before its fix."""
    import threading
    clock = [500.0]
    mon = "Dell U2415 H4ZN800123"

    # reload: sway throws the run-time settings away; that is put back, never saved as the person's choice
    desk()
    sl.save_now()
    w = sl.Watcher(debounce=1.5, clock=lambda: clock[0])
    w.start()
    SWAY.swaymsg("output", "HDMI-A-1", "scale", "1")
    SWAY.swaymsg("output", "HDMI-A-1", "position", "1366", "0")
    check("reload-event-seen", w.event('{"change": "reload", "current": null, "old": null}'))
    check("reload-then-output-events", w.event('{"change": "unspecified"}'))
    clock[0] += 2
    r = w.tick()
    two = next(x for x in state()["sets"] if len(x["screens"]) == 2)
    check("reload-puts-back-not-saves", r.startswith("applied:") and SWAY.get("HDMI-A-1")["scale"] == 1.5
          and two["screens"][mon]["scale"] == 1.5 and two["screens"][mon]["x"] == -1920, f"{r} {json.dumps(two)}")
    clock[0] += 2
    w.event('{"change": "unspecified"}')
    clock[0] += 2
    check("after-reload-saves-again", w.tick() in ("same", "saved"))

    # never all off: a remembered {laptop off, TV on}, the TV unplugged, nothing remembered for the laptop alone
    reset(laptop_only=False)
    put({"version": 1, "sets": [{"screens": {"BOE 0x07C9 0": {"enabled": False}, mon: {"enabled": True}},
                                 "workspaces": {}}]})
    w = sl.Watcher(debounce=1.5, clock=lambda: clock[0])
    w.start()
    check("tv-only-on", not SWAY.get("eDP-1")["active"] and SWAY.get("HDMI-A-1")["active"], str(SWAY.outputs))
    SWAY.unplug("HDMI-A-1")
    SWAY.sent.clear()
    w.event('{"change": "unspecified"}')
    clock[0] += 2
    r = w.tick()
    check("unplug-never-all-off", SWAY.get("eDP-1")["active"] and ["output", "eDP-1", "enable"] in SWAY.sent
          and r == "applied:APPLIED" and "NONE_ON_FIXED" in tools_log() or os.geteuid() == 0, f"{r} {SWAY.sent}")
    check("unplug-never-all-off-on", SWAY.get("eDP-1")["active"], str(SWAY.outputs))
    # a stale `disable` (the old per-monitor config file) at the start, nothing remembered
    reset()
    SWAY.swaymsg("output", "eDP-1", "disable")
    w = sl.Watcher(debounce=1.5, clock=lambda: clock[0])
    r = w.start()
    check("stale-disable-start", SWAY.get("eDP-1")["active"] and r == "APPLIED", f"{r} {SWAY.outputs}")
    reset(laptop_only=False)        # with two screens, both off: the internal one comes on
    SWAY.swaymsg("output", "eDP-1", "disable")
    SWAY.swaymsg("output", "HDMI-A-1", "disable")
    SWAY.sent.clear()
    sl.apply_now()
    check("stale-disable-two-internal-first", SWAY.sent == [["output", "eDP-1", "enable"]]
          and not SWAY.get("HDMI-A-1")["active"], str(SWAY.sent))

    # saving keeps a desktop that is not there at the moment (an empty desktop vanishes in sway)
    desk()
    sl.save_now()
    SWAY.workspaces = [x for x in SWAY.workspaces if x["name"] != "2"]
    SWAY.swaymsg("output", "HDMI-A-1", "scale", "1.25")
    sl.save_now()
    two = next(x for x in state()["sets"] if len(x["screens"]) == 2)
    check("save-keeps-missing-workspace", two["workspaces"].get("2") == mon and two["screens"][mon]["scale"] == 1.25,
          json.dumps(two))
    desk()
    sl.save_now()       # the person moves desktop 2 to the laptop: that is kept, not the old place
    SWAY.swaymsg("workspace", "number", "2")
    SWAY.swaymsg("move", "workspace", "to", "output", "eDP-1")
    sl.save_now()
    two = next(x for x in state()["sets"] if len(x["screens"]) == 2)
    check("save-moved-workspace-wins", two["workspaces"].get("2") == "BOE 0x07C9 0", json.dumps(two))

    # the log never has a serial number
    log = tools_log()
    check("log-no-serial", "H4ZN800123" not in log and "OTHER1" not in log, log[-300:])

    # a screen that is not for the desktop (a VR headset) is not one of the set
    reset()
    SWAY.outputs.append(SWAY.out("DP-9", "Valve", "Index", "V1", 800, 600, 1366, non_desktop=True))
    check("non-desktop-left-out", [s["name"] for s in sl.screens_now()] == ["eDP-1"], str(sl.screens_now()))

    # `show` writes nothing, even when the file is bad (RecursionError too); the next save sets it aside
    reset()
    put("[" * 100000)
    check("deep-json-set-aside", sl.load() == [] and os.path.exists(sl.path() + ".bad"))
    reset()
    put("[" * 100000)
    r = cli_run(["screen", "layout"])
    check("show-bad-file-writes-nothing", r["ok"] and not r["data"]["remembered"] and r["data"]["file_damaged"]
          and os.path.exists(sl.path()) and not os.path.exists(sl.path() + ".bad"), str(r))
    r = sl.save_now()
    check("save-after-bad-sets-aside", r and r[0] and os.path.exists(sl.path() + ".bad") and state()["version"] == 1)
    check("event-deep-json", sl.Watcher().event("[" * 100000) is False)

    # the watcher does not end because of one unexpected error
    reset()
    desk()
    sl.save_now()
    fresh_session()
    real_save = sl.save_now
    sl.save_now = lambda *a, **k: 1 / 0
    n0 = count("SCREEN_WATCH_ERROR")

    def spawn_err():
        p = Pipe(b'{"change": "move", "current": {}, "old": null}\n')
        threading.Timer(0.7, lambda: (setattr(SWAY, "down", True), os.close(p.w))).start()
        return p
    try:
        # the first look is the plugged set already seen at the start, so it saves: and that raises
        res = sl.watch(debounce=0.2, retry=(0.01,), spawn=spawn_err)
    finally:
        sl.save_now = real_save
        SWAY.down = False
    check("watch-survives-error", res.code == "SESSION_GONE" and (count("SCREEN_WATCH_ERROR") > n0
                                                                 or os.geteuid() == 0), res.code)

    # a subscription that never holds is told about a few times, not at every retry
    reset()
    ends = [0]
    n0 = count("WATCH_ENDED")

    def spawn_dead():
        ends[0] += 1
        if ends[0] > 8:
            SWAY.down = True
        p = Pipe(b"")
        os.close(p.w)
        return p
    res = sl.watch(debounce=0.2, retry=(0.001,), spawn=spawn_dead)
    SWAY.down = False
    check("watch-ended-few-lines", res.code == "SESSION_GONE" and ends[0] > 8
          and (count("WATCH_ENDED") - n0 <= sl.MAX_ENDED_LOGS or os.geteuid() == 0), f"{ends[0]} {count('WATCH_ENDED') - n0}")

    # the subscription comes first, then the look; after a new subscription the set is looked at again
    reset()
    order = []
    real_start = sl.Watcher.start
    sl.Watcher.start = lambda self: order.append("start")
    real_resync = sl.Watcher.resync
    sl.Watcher.resync = lambda self: order.append("resync")
    spawned = [0]

    def spawn_order():
        spawned[0] += 1
        order.append("spawn")
        if spawned[0] > 1:
            SWAY.down = True
        p = Pipe(b"")
        os.close(p.w)
        return p
    try:
        sl.watch(debounce=0.2, retry=(0.001,), spawn=spawn_order)
    finally:
        sl.Watcher.start, sl.Watcher.resync = real_start, real_resync
        SWAY.down = False
    check("subscribe-before-start", order[:3] == ["spawn", "start", "spawn"] and "resync" in order[2:], str(order))
    desk()
    sl.save_now()
    fresh_session()
    w = sl.Watcher()
    w.key = ["BOE 0x07C9 0"]        # the watcher last saw the laptop alone; an event was missed while it was away
    check("resync-sees-new-set", w.resync() == "APPLIED" and SWAY.get("HDMI-A-1")["scale"] == 1.5 and w.resync() is None)

    # sway applies a command a moment after it answers: the change from `osyr ui display` is still the one saved
    reset(laptop_only=False)
    display.stop_mirror = lambda: None
    import types
    SWAY.delay = 0.03
    r = display.display(types.SimpleNamespace(action="scale", name="HDMI-A-1", value="1.75"))
    SWAY.delay = 0
    two = next((x for x in state()["sets"] if len(x["screens"]) == 2), None)
    check("display-save-waits-for-sway", r.ok and two and two["screens"][mon]["scale"] == 1.75,
          json.dumps(two))

    # sets age by use: the one applied last is not the one dropped
    reset()
    sets = [good_set("BOE 0x07C9 0", b=f"Dell U2415 S{i:02d}") for i in range(16)]
    put({"version": 1, "sets": sets})
    SWAY.plug_hdmi(serial="S00")        # the oldest saved set, now in use
    sl.apply_now()
    SWAY.unplug("HDMI-A-1")
    SWAY.plug_hdmi(serial="S99")
    sl.save_now()
    keys = [sorted(k for k in x["screens"] if k != "BOE 0x07C9 0")[0] for x in state()["sets"]]
    check("sets-age-by-use", len(keys) == 16 and "Dell U2415 S00" in keys and "Dell U2415 S01" not in keys, str(keys))


def lock_held():
    """True when someone holds the screens' lock (tried from another open file, so this process counts too)."""
    import fcntl
    try:
        fd = os.open(outputset.path("screen-change.lock"), os.O_RDONLY)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def not_taken():
    """22 Dec 2026, the 2014 laptop (radeon, sway 1.12): `output HDMI-A-1 position 1366 0` answered success and changed
    nothing; the layout was put back without effect and the watcher then saved the wrong arrangement. Each case here
    failed before outputset.change()."""
    import time
    mon = "Dell U2415 H4ZN800123"
    clock = [900.0]

    def remembered():
        return next(x for x in state()["sets"] if len(x["screens"]) == 2)["screens"][mon]

    # sway answers success, and the change takes only once the other screen's power is off: recovered
    desk()
    sl.save_now()
    fresh_session()
    SWAY.frozen = "power"
    n0 = count("LAYOUT_CHANGE_RETRY"), count("LAYOUT_CHANGE_RECOVERED")
    seen_mid = []
    real_output = SWAY.output

    def spy(args):      # the lock, the dark list and the snapshot while the laptop's power is off
        real_output(args)
        if tuple(args[2:]) == ("power", "off"):
            seen_mid.append((lock_held(), outputset.darkened(), sl.look()[3]))
    SWAY.output = spy
    word = sl.apply_now()
    SWAY.output = real_output
    powers = [c for c in SWAY.sent if c[2:3] == ["power"]]
    check("frozen-power-recovered", word == "APPLIED" and SWAY.get("HDMI-A-1")["rect"]["x"] == -1920
          and SWAY.get("HDMI-A-1")["scale"] == 1.5, f"{word} {SWAY.sent}")
    check("frozen-power-sequence", powers == [["output", "eDP-1", "power", "off"], ["output", "eDP-1", "power", "on"]]
          and SWAY.get("eDP-1")["power"] and SWAY.get("eDP-1")["active"], str(powers))
    check("frozen-power-logged", (count("LAYOUT_CHANGE_RETRY"), count("LAYOUT_CHANGE_RECOVERED")) == (n0[0] + 1, n0[1] + 1)
          or os.geteuid() == 0, tools_log()[-400:])
    held, dark, snap = seen_mid[0] if seen_mid else (None, None, None)
    check("lock-while-power-off", held is True and dark == ["eDP-1"], f"{held} {dark}")
    check("power-off-is-not-screen-off", snap is not None and all(v["enabled"] for v in snap["screens"].values()), str(snap))
    check("lock-gone-after", not lock_held() and outputset.darkened() == [] and not outputset.take_failed())

    # sway answers success and nothing ever changes: FAILED, one sequence, the power back, the memory kept
    desk()
    sl.save_now()
    fresh_session()
    SWAY.frozen = "never"
    n0 = count("LAYOUT_CHANGE_FAILED")
    word = sl.apply_now()
    powers = [c for c in SWAY.sent if c[2:3] == ["power"]]
    check("frozen-never-failed", word == "FAILED" and SWAY.get("HDMI-A-1")["rect"]["x"] == 1366, f"{word} {SWAY.sent}")
    check("frozen-never-bounded", powers.count(["output", "eDP-1", "power", "off"]) == 1 and powers[-1][3] == "on"
          and SWAY.get("eDP-1")["power"], str(powers))
    check("frozen-never-logged", count("LAYOUT_CHANGE_FAILED") == n0 + 1 or os.geteuid() == 0)
    check("frozen-never-marker-failed", (outputset.failed_doc() or {}).get("pid") == os.getpid())
    outputset.drop_failed()

    # the watcher: its start fails, the echo of its own commands is not saved, the memory keeps the person's layout
    desk()
    sl.save_now()
    fresh_session()
    SWAY.frozen = "never"
    w = sl.Watcher(debounce=1.5, clock=lambda: clock[0])
    check("watch-start-failed", w.start() == "FAILED" and w.failed_seen is not None)
    check("watch-start-marker-taken", outputset.failed_doc() is None)
    w.event('{"change": "unspecified"}')
    clock[0] += 2
    r = w.tick()
    check("failed-apply-not-saved", r == "kept" and remembered()["x"] == -1920 and remembered()["scale"] == 1.5,
          f"{r} {remembered()}")
    check("failed-apply-logged", "KEPT_AFTER_FAILED" in tools_log() or os.geteuid() == 0)
    w.event('{"change": "unspecified"}')
    clock[0] += 2
    check("failed-apply-still-kept", w.tick() == "kept" and remembered()["x"] == -1920)
    # a desktop the person moves meanwhile is remembered, the screens stay as remembered
    SWAY.swaymsg("workspace", "number", "1")
    SWAY.swaymsg("move", "workspace", "to", "output", "eDP-1")
    w.event('{"change": "move", "current": {}, "old": null}')
    clock[0] += 2
    r = w.tick()
    two = next(x for x in state()["sets"] if len(x["screens"]) == 2)
    check("failed-then-desktop-moved", r == "saved" and two["workspaces"].get("1") == "BOE 0x07C9 0"
          and two["screens"][mon]["x"] == -1920, f"{r} {json.dumps(two)}")
    # the person's own change of a screen afterwards is saved as usual
    SWAY.frozen = None
    SWAY.swaymsg("output", "HDMI-A-1", "scale", "1.25")
    w.event('{"change": "unspecified"}')
    clock[0] += 2
    r = w.tick()
    check("failed-then-persons-change-saved", r == "saved" and remembered()["scale"] == 1.25 and w.failed_seen is None,
          f"{r} {remembered()}")

    # a reload whose put-back fails is not saved either
    desk()
    sl.save_now()
    w = sl.Watcher(debounce=1.5, clock=lambda: clock[0])
    w.start()
    SWAY.swaymsg("output", "HDMI-A-1", "scale", "1")       # (what a reload does to the run-time settings)
    SWAY.frozen = "never"
    w.event('{"change": "reload", "current": null, "old": null}')
    clock[0] += 2
    r1 = w.tick()
    w.event('{"change": "unspecified"}')
    clock[0] += 2
    r2 = w.tick()
    check("reload-failed-not-saved", r1 == "applied:FAILED" and r2 == "kept" and remembered()["scale"] == 1.5, f"{r1} {r2}")
    SWAY.frozen = None

    # another process of OSYR's is changing the screens (it holds the lock): nothing saved until it is done
    import fcntl
    desk()
    sl.save_now()
    w = sl.Watcher(debounce=1.5, clock=lambda: clock[0])
    w.start()
    other = os.open(outputset.path("screen-change.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(other, fcntl.LOCK_EX)       # (another open file: to flock it is another holder, as another process)
    SWAY.swaymsg("output", "HDMI-A-1", "scale", "1")       # a half-done change of that process
    w.event('{"change": "unspecified"}')
    clock[0] += 2
    n0 = count("WAIT_OWN_CHANGE")
    r1, r2 = w.tick(), w.tick()
    check("busy-not-saved", r1 == r2 == "busy" and remembered()["scale"] == 1.5 and w.dirty is not None, f"{r1} {r2}")
    check("busy-logged-once", count("WAIT_OWN_CHANGE") - n0 == 1 or os.geteuid() == 0)
    # two changes never run at once: a change that cannot have the lock in LOCK_WAIT sends nothing and says BUSY
    n_sent = len(SWAY.sent)
    got = outputset.change([["output", "HDMI-A-1", "scale", "2"]], who="test")
    check("second-change-busy", got.word == "BUSY" and len(SWAY.sent) == n_sent and not got.took(got.left[0]),
          f"{got.word} {SWAY.sent[n_sent:]}")
    check("apply-busy", sl.apply_now() == "BUSY" and len(SWAY.sent) == n_sent)
    # ... and it failed: its marker says so, the half-done state is kept out
    outputset.write_doc("screen-failed.json", {"pid": os.getppid(), "until": outputset.CLOCK() + 30})
    w.applied("APPLIED")        # (the watcher's own apply never drops another process's marker)
    check("applied-keeps-others-marker", outputset.failed_doc() is not None)
    fcntl.flock(other, fcntl.LOCK_UN)
    os.close(other)
    clock[0] += 2
    r = w.tick()
    check("other-failed-kept", r == "kept" and remembered()["scale"] == 1.5 and outputset.failed_doc() is None, r)
    # a failed marker past its time, too far ahead or damaged says nothing
    for i, doc in enumerate(({"pid": os.getppid(), "until": outputset.CLOCK() - 1},
                             {"pid": os.getppid(), "until": outputset.CLOCK() + 10 ** 6},
                             {"pid": "1", "until": 1}, {"pid": 1, "until": True})):
        outputset.write_doc("screen-failed.json", doc)
        check(f"marker-ignored-{i}", not outputset.take_failed(), str(doc))
    outputset.unlink("screen-failed.json")
    # a failed marker of another live process is not replaced, nor removed by drop_failed
    outputset.write_doc("screen-failed.json", {"pid": os.getppid(), "until": outputset.CLOCK() + 30})
    outputset.write_failed()
    outputset.drop_failed()
    check("others-marker-kept", (outputset.failed_doc() or {}).get("pid") == os.getppid())
    outputset.unlink("screen-failed.json")
    check("own-lock-not-busy", not outputset.other_busy())

    # --- the review of 22 Dec 2026 (screens-verify): each case failed before its fix
    # a mode of the screen's own list at another refresh than asked: sway picks the closest and it is not a failure
    reset(laptop_only=False)
    SWAY.get("HDMI-A-1")["modes"] = [SWAY.mode(1920, 1080, 74973), SWAY.mode(1600, 900)]
    SWAY.sent.clear()
    got = outputset.change([["output", "HDMI-A-1", "mode", "1920x1080@72Hz"]])
    check("mode-closest-refresh-direct", got.word == "DIRECT" and not any(c[2:3] == ["power"] for c in SWAY.sent),
          f"{got.word} {SWAY.sent}")
    # a `disable` inside a sequence: its output is never asked to show again (power on)
    reset(laptop_only=False)
    put({"version": 1, "sets": [{"screens": {"BOE 0x07C9 0": {"enabled": False},
                                             mon: {"enabled": True, "width": 1920, "height": 1080, "x": 0, "y": 0}},
                                 "workspaces": {}}]})
    SWAY.frozen = "power"
    SWAY.sent.clear()
    word = sl.apply_now()
    after = SWAY.sent[SWAY.sent.index(["output", "eDP-1", "power", "off"]):] if ["output", "eDP-1", "power", "off"] in SWAY.sent else []
    check("disable-in-sequence-no-power-on", word == "APPLIED" and not SWAY.get("eDP-1")["active"]
          and SWAY.get("HDMI-A-1")["rect"]["x"] == 0 and ["output", "eDP-1", "power", "on"] not in after and after,
          f"{word} {SWAY.sent}")
    SWAY.frozen = None
    # a power on that answers success and leaves the screen dark: sent once more, logged, kept in the dark list
    reset(laptop_only=False)
    SWAY.frozen = "power"
    SWAY.power_fails = {"eDP-1"}
    n0 = count("POWER_STILL_OFF")
    got = outputset.change([["output", "HDMI-A-1", "scale", "1.25"]])
    check("power-still-off", got.word == "RECOVERED" and SWAY.sent.count(["output", "eDP-1", "power", "on"]) == 2
          and outputset.darkened() == ["eDP-1"] and (count("POWER_STILL_OFF") == n0 + 1 or os.geteuid() == 0),
          f"{got.word} {SWAY.sent} {outputset.darkened()}")
    # ... the watcher's next start gives it back (the dark list is OSYR's: the idle program's blanking is not in it)
    SWAY.power_fails = set()
    SWAY.frozen = None
    w = sl.Watcher(debounce=1.5, clock=lambda: clock[0])
    w.start()
    check("dark-recovered-at-start", SWAY.get("eDP-1")["power"] and outputset.darkened() == []
          and ("DARK_RECOVERED" in tools_log() or os.geteuid() == 0))
    # a sequence killed (SIGKILL) leaves its list: a later start of the watcher powers those screens on
    reset(laptop_only=False)
    SWAY.swaymsg("output", "eDP-1", "power", "off")
    outputset.write_doc("screen-dark.json", {"pid": 2 ** 22 + 12345, "names": ["eDP-1"]})
    sl.Watcher(debounce=1.5, clock=lambda: clock[0]).start()
    check("killed-sequence-recovered", SWAY.get("eDP-1")["power"] and outputset.darkened() == [])
    # SIGTERM in the middle of a sequence: the power is given back before the process ends
    import signal
    reset(laptop_only=False)
    SWAY.frozen = "never"

    def term(t):
        if t == outputset.POWER_OFF_WAIT:
            os.kill(os.getpid(), signal.SIGTERM)
    outputset.SLEEP = term
    before_handler = signal.getsignal(signal.SIGTERM)
    ended = None
    try:
        outputset.change([["output", "HDMI-A-1", "scale", "1.25"]])
    except SystemExit as e:
        ended = e.code
    outputset.SLEEP = lambda t: None
    SWAY.frozen = None
    check("sigterm-power-back", ended == 143 and SWAY.get("eDP-1")["power"] and outputset.darkened() == []
          and signal.getsignal(signal.SIGTERM) is before_handler and not lock_held(),
          f"{ended} {SWAY.sent} {outputset.darkened()} {signal.getsignal(signal.SIGTERM)} {lock_held()}")
    # the idle program's blanking (output * power off) is not fought by the never-all-off rule
    reset(laptop_only=False)
    for o in ("eDP-1", "HDMI-A-1"):
        SWAY.swaymsg("output", o, "power", "off")
    SWAY.sent.clear()
    check("idle-blanking-left-alone", sl.one_on(None, False) is False and SWAY.sent == [], str(SWAY.sent))
    # the never-all-off rule counts screens that are lit: one on but dark by OSYR's own sequence gets its power back
    reset(laptop_only=False)
    SWAY.swaymsg("output", "eDP-1", "disable")
    SWAY.swaymsg("output", "HDMI-A-1", "power", "off")
    outputset.write_doc("screen-dark.json", {"pid": os.getpid(), "names": ["HDMI-A-1"]})
    check("one-on-counts-lit", sl.one_on(None, False) is True and SWAY.get("HDMI-A-1")["power"])
    # ... and when its power will not come back, the laptop's screen is turned on
    reset(laptop_only=False)
    SWAY.swaymsg("output", "eDP-1", "disable")
    SWAY.swaymsg("output", "HDMI-A-1", "power", "off")
    SWAY.power_fails = {"HDMI-A-1"}
    outputset.write_doc("screen-dark.json", {"pid": os.getpid(), "names": ["HDMI-A-1"]})
    check("one-on-falls-back-to-laptop", sl.one_on(None, False) is True and SWAY.get("eDP-1")["active"]
          and SWAY.get("eDP-1")["power"])
    SWAY.power_fails = set()
    # one screen alone: its own power is cycled around the change (the single-screen variant; UNTESTED on hardware)
    reset()
    SWAY.frozen = "own"
    got = outputset.change([["output", "eDP-1", "scale", "1.25"]])
    powers = [c for c in SWAY.sent if c[2:3] == ["power"]]
    check("single-screen-own-power", got.word == "RECOVERED" and SWAY.get("eDP-1")["scale"] == 1.25
          and powers == [["output", "eDP-1", "power", "off"], ["output", "eDP-1", "power", "on"]] and SWAY.get("eDP-1")["power"],
          f"{got.word} {powers}")
    SWAY.frozen = None

    # the parts of a command it compares
    s = {"enabled": True, "mode": (1920, 1080, 59951), "scale": 1.3333, "transform": "normal", "x": 1366, "y": 0}
    check("matches", outputset.matches(s, outputset.wanted(["enable", "mode", "1920x1080@60Hz", "scale", "1.33",
                                                          "transform", "normal", "position", "1366", "0"])))
    check("matches-position", not outputset.matches(s, outputset.wanted(["position", "0", "0"])))
    check("matches-mode", not outputset.matches(s, outputset.wanted(["mode", "1600x900"])))
    check("matches-disable", not outputset.matches(s, outputset.wanted(["disable"]))
          and outputset.matches(dict(s, enabled=False), outputset.wanted(["disable"])))
    check("matches-transform", not outputset.matches(s, outputset.wanted(["transform", "90"])))
    s2 = dict(s, mode=(1920, 1080, 74973), modes=[(1920, 1080, 74973), (1600, 900, 60000)])
    check("matches-resolved-refresh", outputset.matches(s2, outputset.wanted(["mode", "1920x1080@72Hz"])))
    check("power-never-sent-by-change", outputset.change([["output", "eDP-1", "power", "off"]]).word == "DIRECT"
          and SWAY.get("eDP-1")["power"])


class Pipe:
    """A pretend `swaymsg -m` subscription: a pipe with what sway said so far."""

    def __init__(self, data=b'{"change": "unspecified"}\n{"change": "move", "current": {}, "old": null}\n'):
        self.r, self.w = os.pipe()
        self.stdout = os.fdopen(self.r, "rb", buffering=0)
        if data:
            os.write(self.w, data)

    def kill(self):
        pass

    def wait(self, timeout=None):
        pass


def count(word):
    return tools_log().count(word)


def cli_run(words):
    """The command through osyr's own parser, as the assistant runs it (--json): its result as a dict."""
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.main(words + ["--json"])
    return json.loads(out.getvalue())


if __name__ == "__main__":
    main()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} cases pass")
    sys.exit(1 if FAILED else 0)
