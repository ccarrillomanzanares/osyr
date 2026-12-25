"""osyr screen layout — OSYR remembers the layout the person makes, for each set of connected screens.

    osyr screen layout [show]      what is remembered for the screens that are connected now
    osyr screen layout forget      forget it (the next change is remembered again)
    osyr screen layout apply       (desktop start) put the remembered layout back
    osyr screen layout save        (desktop start) remember the layout as it is now
    osyr screen layout watch       (desktop start) the service: apply at the start, then follow sway

What is remembered, for each set of screens: for every screen on or off, mode, scale, transform and position, and
which workspaces (desktops) live on which screen. A screen is known by its maker, model and serial number
(`swaymsg -t get_outputs`), or by its connector name (eDP-1, HDMI-A-1) when those are empty or "Unknown"; the set is
the sorted list of them, so the same two screens on other connectors are the same set. Another set is another
layout: a laptop alone, the laptop at the desk with its monitor.

When it saves (decided 21 Dec 2026): `watch` follows sway's own events (`swaymsg -t subscribe`, "output" and
"workspace"), so every way of changing a screen is seen: `osyr ui display ...`, `swaymsg`, and a workspace moved by
hand (`move workspace to output`, from a key the person added or a command). A burst of events (one
change makes several) is one save, taken DEBOUNCE seconds after the last. Saving at set points (logout, a command)
would lose the move of a workspace made by hand and a session that ends badly; a watcher that sleeps on a pipe costs
nothing. `osyr ui display` also saves at once, so a change is kept even if the watcher is not running.
It saves only what the person did: the tick that sees a screen plugged in or removed applies the remembered layout of
the new set (never saves it first: sway's own placement of the workspaces is not the person's choice).

Where it puts things back: at the start of the desktop (`watch` does it first) and when a screen is added or removed.
Never a layout that would leave no screen on: if the remembered one turns every connected screen off, the on/off part
is ignored; and after every apply, with or without a memory (a set not seen before, an unplug, a stale `disable` left
by an older config file), if no connected screen is on the internal one (else the first) is turned on. A `swaymsg
reload` makes sway forget its runtime output settings (OSYR itself reloads for the theme, the zoom and the live
mode): the watcher takes it like a new set of screens, puts the layout back and saves nothing. A mode the screen does
not offer is not asked for.

Sway's `success` is not trusted (22 Dec 2026, the 2014 laptop with the radeon driver: a position answered yes and did
not change; the watcher then saved the wrong arrangement): every output command here goes through outputset.change()
(looked at again, retried once with the other screens' power off), and the watcher saves nothing while OSYR's own
change runs nor what a FAILED change left behind (Watcher, outputset.py).

The state is the person's own: ~/.config/osyr/screen-layouts.json (0600, written whole and moved into place), at most
MAX_SETS sets (the one used longest ago dropped: a set is used when it is applied or saved), each field checked on reading (kinds, ranges, known keys only), since it ends in
swaymsg commands: those are built as argument lists, never through a shell, from numbers and words of fixed lists,
and a connector's name that is not a plain word is never used. A file that is not ours or cannot be read is set aside
(screen-layouts.json.bad) and the defaults go on, with a line in tools.log (`screen layout`: counts and screens' make and model,
never a serial number, a window or a workspace's name).
"""
import errno
import fcntl
import json
import math
import os
import re
import select
import subprocess
import sys
import time

from . import display, ownfolders, trace
from .result import Result, fail

TOOL = "screen layout"
VERSION = 1
MAX_SETS = 16
MAX_SCREENS = 8
MAX_WORKSPACES = 64
MAX_BYTES = 256 * 1024
DEBOUNCE = 1.5          # seconds of quiet after the last event before it looks
NAME = re.compile(r"[A-Za-z0-9_.:-]{1,40}")                   # a connector (the same words display.OUTPUT takes)
SCREEN_ID = re.compile(r"[A-Za-z0-9 _.:+/()@-]{1,120}")
WORKSPACE = re.compile(r"[0-9][A-Za-z0-9_.:-]{0,31}")         # 'workspace number N': a name that begins with a digit
TRANSFORMS = ("normal", "90", "180", "270", "flipped", "flipped-90", "flipped-180", "flipped-270")
SCREEN_KEYS = {"enabled", "width", "height", "refresh", "scale", "transform", "x", "y"}
SET_KEYS = {"screens", "workspaces"}
TOP_KEYS = {"version", "sets"}
INTERNAL = ("eDP", "LVDS", "DSI")


# --- sway --------------------------------------------------------------------------------------------

def sway(*args):
    """(ok, text) of one swaymsg; never raises."""
    try:
        return display.swaymsg(*args)
    except (OSError, subprocess.SubprocessError) as e:
        return False, type(e).__name__


def read_json(*what):
    ok, out = sway("-t", *what, "-r")
    if not ok:
        return None
    try:
        data = json.loads(out)
    except ValueError:
        return None
    return data if isinstance(data, list) else None


def whole(v, lo, hi):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def real(v, lo, hi):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and lo <= v <= hi


def screens_now():
    """The connected screens as dicts (name, id, and what sway says of each), or None without sway. A screen whose
    connector's name is not a plain word is left out: nothing is ever said to it."""
    raw = read_json("get_outputs")
    if raw is None:
        return None
    out = []
    for o in raw:
        if not isinstance(o, dict) or not isinstance(o.get("name"), str) or not NAME.fullmatch(o["name"]):
            continue
        if o.get("non_desktop") is True:        # a VR headset or the like: not a screen of the desktop
            continue
        parts = {}
        for k in ("make", "model", "serial"):
            v = o.get(k)
            v = v.strip() if isinstance(v, str) else ""
            if v and v.lower() != "unknown":
                parts[k] = v
        ident = " ".join(parts.values())
        if not SCREEN_ID.fullmatch(ident or ""):
            ident = o["name"]
        label = " ".join(v for k, v in parts.items() if k != "serial")     # what the log may say: no serial number
        if not SCREEN_ID.fullmatch(label or ""):
            label = o["name"]
        mode = o.get("current_mode") if isinstance(o.get("current_mode"), dict) else {}
        rect = o.get("rect") if isinstance(o.get("rect"), dict) else {}
        modes = [(m.get("width"), m.get("height"), m.get("refresh")) for m in (o.get("modes") or [])
                 if isinstance(m, dict)]
        out.append({"name": o["name"], "id": ident, "label": label, "enabled": o.get("active") is True,
                    "power": o.get("power") is not False,
                    "mode": (mode.get("width"), mode.get("height"), mode.get("refresh")) if mode else None,
                    "scale": o.get("scale"), "transform": o.get("transform"),
                    "x": rect.get("x"), "y": rect.get("y"), "modes": modes})
    ids = [s["id"] for s in out]
    for s in out:       # two identical screens with no serial: told apart by their connector
        if ids.count(s["id"]) > 1:
            s["id"] = f'{s["id"]}@{s["name"]}'
    return [s for s in out if SCREEN_ID.fullmatch(s["id"])][:MAX_SCREENS]


def workspaces_now():
    raw = read_json("get_workspaces")
    return [w for w in raw if isinstance(w, dict) and isinstance(w.get("name"), str)
            and isinstance(w.get("output"), str)] if raw is not None else []


def key_of(screens):
    return sorted(s["id"] for s in screens)


# --- the state file ----------------------------------------------------------------------------------

def path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                        "osyr", "screen-layouts.json")


def log(event, code, detail=None, seconds=None):
    trace.record(TOOL, event, code, seconds, detail)


def valid_screen(v):
    if not isinstance(v, dict) or not set(v) <= SCREEN_KEYS or not isinstance(v.get("enabled"), bool):
        return False
    if ("width" in v) != ("height" in v) or ("x" in v) != ("y" in v):
        return False
    return (("width" not in v or (whole(v["width"], 1, 16384) and whole(v["height"], 1, 16384)))
            and ("refresh" not in v or whole(v["refresh"], 0, 1000000))
            and ("scale" not in v or real(v["scale"], 0.25, 8))
            and ("transform" not in v or v["transform"] in TRANSFORMS)
            and ("x" not in v or (whole(v["x"], -100000, 100000) and whole(v["y"], -100000, 100000))))


def valid_set(v):
    if not isinstance(v, dict) or not set(v) <= SET_KEYS or not isinstance(v.get("screens"), dict):
        return False
    scr = v["screens"]
    if not 1 <= len(scr) <= MAX_SCREENS or not all(isinstance(k, str) and SCREEN_ID.fullmatch(k) and valid_screen(s)
                                                  for k, s in scr.items()):
        return False
    ws = v.get("workspaces", {})
    return (isinstance(ws, dict) and len(ws) <= MAX_WORKSPACES
            and all(isinstance(k, str) and WORKSPACE.fullmatch(k) and isinstance(i, str) and i in scr
                    for k, i in ws.items()))


def aside(why):
    """The file cannot be trusted: moved to .bad (one kept), the defaults go on."""
    try:
        os.replace(path(), path() + ".bad")
    except OSError:
        pass
    log("fail", "SCREEN_STATE_BAD", why)


def read_state():
    """(sets, bad, dropped): the remembered sets, oldest use first (a list of {"screens": {...}, "workspaces": {...}});
    bad is None, or why the file cannot be trusted (nothing is moved or written here); dropped counts the sets that did
    not pass. Never raises."""
    try:
        fd = os.open(path(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return [], None, 0
    except OSError as e:
        return [], f"open {errno.errorcode.get(e.errno, 'ERR')}", 0
    try:
        st = os.fstat(fd)
        if not (st.st_mode & 0o170000) == 0o100000 or st.st_uid != os.getuid() or st.st_size > MAX_BYTES:
            os.close(fd)
            return [], "not a plain file of ours, or too big", 0
        with os.fdopen(fd, "rb") as f:
            doc = json.loads(f.read(MAX_BYTES + 1).decode("utf-8"))
    except (OSError, ValueError, RecursionError, MemoryError):
        return [], "not readable as JSON", 0
    if (not isinstance(doc, dict) or not set(doc) <= TOP_KEYS or doc.get("version") != VERSION
            or not isinstance(doc.get("sets"), list)):
        return [], "wrong shape", 0
    sets = [s for s in doc["sets"] if valid_set(s)]
    seen, kept = set(), []
    for s in sets:
        k = tuple(sorted(s["screens"]))
        if k not in seen:
            seen.add(k)
            kept.append(s)
    return kept[-MAX_SETS:], None, len(doc["sets"]) - len(kept)


def load(set_aside=True):
    """The remembered sets. Never raises: a file that is missing is an empty list; one that is not ours (a link,
    another owner, too big, not JSON, wrong shape) is set aside (unless set_aside is False: a read-only look leaves
    that to the watcher or the next save); a set that does not pass is dropped with a line in the log."""
    sets, bad, dropped = read_state()
    if bad:
        if set_aside:
            aside(bad)
        return []
    if dropped and set_aside:
        log("fail", "SCREEN_SET_DROPPED", f"{dropped} sets did not pass")
    return sets


def store(sets):
    """Writes the whole file (0600) and moves it into place. False if it could not."""
    doc = {"version": VERSION, "sets": [{"screens": s["screens"], "workspaces": s.get("workspaces", {})}
                                        for s in sets[-MAX_SETS:]]}
    try:
        ownfolders.makedirs(os.path.dirname(path()))
        tmp = f"{path()}.{os.getpid()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(doc, f, indent=1, sort_keys=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path())
        return True
    except OSError as e:
        log("fail", "SCREEN_STATE_WRITE", errno.errorcode.get(e.errno, "ERR"))
        return False


def find(sets, key):
    for s in sets:
        if sorted(s["screens"]) == key:
            return s
    return None


# --- save --------------------------------------------------------------------------------------------

def base_scale(name, sway_scale):
    """The screen's own scale: with the accessibility zoom on, sway holds base x zoom, and the base is what is kept."""
    try:
        from . import a11y
        if a11y.load()["zoom"] != 1.0:
            b = a11y.load_bases().get(name)
            if real(b, 0.25, 8):
                return float(b)
            return round(float(sway_scale) / a11y.load()["zoom"], 3)
    except Exception:  # noqa: BLE001 (the zoom is not worth losing a layout)
        pass
    return sway_scale


def snapshot(screens, workspaces, before=None):
    """One set as the screens are now (a screen that is off keeps what was kept of it)."""
    old = (before or {}).get("screens", {})
    scr = {}
    for s in screens:
        e = {"enabled": s["enabled"]}
        if s["enabled"]:
            if s["mode"] and whole(s["mode"][0], 1, 16384) and whole(s["mode"][1], 1, 16384):
                e["width"], e["height"] = s["mode"][0], s["mode"][1]
                if whole(s["mode"][2], 0, 1000000):
                    e["refresh"] = s["mode"][2]
            if real(s["scale"], 0.25, 8):
                e["scale"] = round(float(base_scale(s["name"], s["scale"])), 3)
            if s["transform"] in TRANSFORMS:
                e["transform"] = s["transform"]
            if whole(s["x"], -100000, 100000) and whole(s["y"], -100000, 100000):
                e["x"], e["y"] = s["x"], s["y"]
        else:
            e = dict(old.get(s["id"], {}), enabled=False)
        scr[s["id"]] = e
    byname = {s["name"]: s["id"] for s in screens if s["enabled"]}
    ws = {}
    for w in workspaces:
        if WORKSPACE.fullmatch(w["name"]) and w["output"] in byname and len(ws) < MAX_WORKSPACES:
            ws[w["name"]] = byname[w["output"]]
    exist = {w["name"] for w in workspaces}
    for name, sid in (before or {}).get("workspaces", {}).items():     # an empty desktop is not there: kept as it was
        if name not in exist and sid in scr and len(ws) < MAX_WORKSPACES:
            ws[name] = sid
    return {"screens": scr, "workspaces": ws}


def look():
    """What saving would write: (screens, sets, before, now), or None without sway."""
    screens = screens_now()
    if not screens:
        return None
    sets = load()
    before = find(sets, key_of(screens))
    return screens, sets, before, snapshot(screens, workspaces_now(), before)


def save_now(seen=None):
    """Remembers the layout as it is now. Returns (changed, set) or None without sway."""
    seen = seen or look()
    if seen is None:
        return None
    screens, sets, before, now = seen
    if before is not None and before == now:
        if sets and sets[-1] is not before:     # used now: the one dropped first is the one used longest ago
            store([s for s in sets if s is not before] + [before])
        return False, now
    sets = [s for s in sets if s is not before] + [now]
    if not store(sets):
        return None
    log("ok", "SAVED", f'{len(screens)} screens, {len(now["workspaces"])} workspaces; ' + models(screens))
    return True, now


def models(screens):
    """The screens' make and model for the log (never the serial number): only plain words (a hostile name is left out)."""
    return ", ".join(s["label"] for s in screens)[:100]


# --- apply -------------------------------------------------------------------------------------------

def plan_screen(s, want, allow_off):
    """The swaymsg words that make screen s as `want` says, or None when it already is."""
    args, same = [], True
    if want["enabled"]:
        if not s["enabled"]:
            same = False
        if "width" in want:
            pick = None
            for w, h, r in s["modes"]:
                if w == want["width"] and h == want["height"] and whole(r, 0, 1000000):
                    if pick is None or abs(r - want.get("refresh", r)) < abs(pick - want.get("refresh", r)):
                        pick = r
            if pick is not None:
                if s["mode"] != (want["width"], want["height"], pick):
                    same = False
                    args += ["mode", f'{want["width"]}x{want["height"]}@{pick / 1000:.3f}Hz']
        if "scale" in want and not (real(s["scale"], 0, 100) and abs(s["scale"] - want["scale"]) < 0.001):
            same = False
            args += ["scale", f'{want["scale"]:g}']
        if "transform" in want and s["transform"] != want["transform"]:
            same = False
            args += ["transform", want["transform"]]
        if "x" in want and (s["x"], s["y"]) != (want["x"], want["y"]):
            same = False
            args += ["position", str(want["x"]), str(want["y"])]
        return None if same else ["output", s["name"], "enable"] + args
    if allow_off and s["enabled"]:
        return ["output", s["name"], "disable"]
    return None


def main_screen(screens, want):
    inner = [s for s in screens if s["name"].startswith(INTERNAL)]
    if inner:
        return inner[0]
    return min(screens, key=lambda s: (want[s["id"]].get("x", 0), want[s["id"]].get("y", 0), s["name"]))


def apply_now():
    """Puts back what is remembered for the connected screens. Returns a word: NO_SWAY, NOT_REMEMBERED, APPLIED,
    UNCHANGED, FAILED or BUSY (another process of OSYR's was changing the screens: nothing was sent). Whatever the word
    but BUSY, at the end at least one screen is on."""
    screens = screens_now()
    if not screens:
        return "NO_SWAY"
    sets = load()
    found = find(sets, key_of(screens))
    if found is None:
        return "APPLIED" if one_on(screens, False) else "NOT_REMEMBERED"
    if sets[-1] is not found:       # used now
        store([s for s in sets if s is not found] + [found])
    want = found["screens"]
    allow_off = any(want[s["id"]]["enabled"] for s in screens)
    if not allow_off:
        log("ok", "ALL_OFF_IGNORED", f"{len(screens)} screens")
    commands = []
    for s in screens:       # the screens that are to be on first, the ones to be off after
        if want[s["id"]]["enabled"]:
            c = plan_screen(s, want[s["id"]], allow_off)
            if c:
                commands.append(c)
    for s in screens:
        if not want[s["id"]]["enabled"]:
            c = plan_screen(s, want[s["id"]], allow_off)
            if c:
                commands.append(c)
    from . import outputset
    try:
        with outputset.busy():      # (the watcher, if this is not it, saves nothing meanwhile)
            # sway's `success` is not trusted: each change is looked at again and retried once (outputset.py)
            got = outputset.change(commands, prefix="LAYOUT_", who="layout")
            failed = len(got.left) + len(got.refused)
            for c in commands:
                if got.took(c) and "scale" in c:     # the accessibility zoom goes on top of the scale kept here
                    try:
                        from . import a11y
                        a11y.base_changed(c[1], float(c[c.index("scale") + 1]))
                    except Exception:  # noqa: BLE001
                        pass
            moved = place_workspaces(screens, found, want, allow_off)
            fixed = one_on(screens, bool(commands))
    except outputset.Busy:
        log("fail", "BUSY", f"{len(commands)} screen commands not sent: another change of the screens is running")
        return "BUSY"
    word = "FAILED" if failed else ("APPLIED" if commands or moved or fixed else "UNCHANGED")
    if word != "UNCHANGED":
        log("fail" if failed else "ok", word, f"{len(commands)} screen commands, {moved} workspaces; {models(screens)}")
    return word


def one_on(screens, settle):
    """Never a desktop with no screen lit (a remembered layout, an older config file's `disable`, an unplug that left
    only a screen that is off, a screen whose power OSYR's own sequence could not give back): if none is on with its
    power on, the screens OSYR darkened get their power back (outputset.recover_dark), and if that is not enough the
    internal screen, else the first, is turned on. Screens that are on but dark with nothing of OSYR's behind it are
    the idle program's blanking (`output * power off`): left alone. True if it had to do something.
    `settle`: commands were just sent, and sway carries them out a few milliseconds later."""
    from . import outputset
    if settle:
        time.sleep(0.05)
    now = screens_now() if screens is None or settle else screens
    if not now or outputset.lit(now):
        return False
    ours = outputset.recover_dark()
    if not ours and any(s["enabled"] for s in now):
        return False
    if ours:
        time.sleep(0.05)
        now = screens_now() or now
        if outputset.lit(now):
            log("ok", "NONE_ON_FIXED", f"{len(now)} screens; power given back to {len(ours)}")
            return True
    off = [s for s in now if not s["enabled"]]
    if not off:
        log("fail", "NONE_LIT", f"{len(now)} screens on, none of them lit")
        return True
    pick = next((s for s in off if s["name"].startswith(INTERNAL)), off[0])
    outputset.change([["output", pick["name"], "enable"]], label="ON", prefix="FALLBACK_", who="never all off")
    log("ok", "NONE_ON_FIXED", f"{len(now)} screens; {pick['label']}")
    return True


def place_workspaces(screens, found, want, allow_off):
    """Workspaces to their remembered screen. The ones that exist are moved; the ones that will be made later are
    given their screen too when it is not the main one (sway's own choice is the focused screen: left alone).
    Returns how many it moved. The focus goes back where it was."""
    ws = found.get("workspaces") or {}
    if not ws:
        return 0
    by_id = {s["id"]: s for s in screens}
    now = workspaces_now()
    current = {w["name"]: w["output"] for w in now}
    focused = next((w["name"] for w in now if w.get("focused")), None)
    main = main_screen(screens, want)
    moved = 0
    for name in sorted(ws, key=lambda n: (len(n), n)):
        s = by_id.get(ws[name])
        if s is None or not WORKSPACE.fullmatch(name):
            continue
        will_be_on = want[s["id"]]["enabled"] if allow_off else s["enabled"]
        if not will_be_on:
            continue
        if s is not main:       # (sway joins every word before `output` into the name: no `number` here)
            sway("workspace", name, "output", s["name"])
        if name in current and current[name] != s["name"]:
            ok1, _ = sway("workspace", "--no-auto-back-and-forth", name)
            ok2, _ = sway("move", "workspace", "to", "output", s["name"])
            moved += 1 if ok1 and ok2 else 0
    if moved and focused and WORKSPACE.fullmatch(focused):
        sway("workspace", "--no-auto-back-and-forth", focused)
    return moved


# --- the service -------------------------------------------------------------------------------------

class Watcher:
    """Debounces sway's events: after DEBOUNCE seconds of quiet it looks once. If the set of screens is not the one
    it saw last, or sway reloaded its configuration (which throws away every output setting made at run time), it
    puts back what is remembered for the set (and saves nothing: what sway shows then is not the person's choice); if
    it is the same, it saves.

    What is never saved (22 Dec 2026, the 2014 laptop: sway said yes to a position, nothing changed, and the watcher
    then remembered the wrong arrangement): nothing while another process of OSYR's is changing the screens
    (outputset's lock: its transient `power off` and a half-applied change; the look is put off by one more quiet);
    and after a change that FAILED (an apply of its own, or another process's marker marked failed), what sway shows
    then is kept out of the memory for as long as it stays exactly that (`failed_seen`): the first change the person
    makes after it is saved again."""

    def __init__(self, debounce=DEBOUNCE, clock=time.monotonic):
        self.debounce, self.clock = debounce, clock
        self.dirty = None
        self.key = None
        self.reloaded = False
        self.tried = set()      # screens the hot-plug retry was made for (once for each appearance)
        self.stuck = set()      # screens that would not come on: not the person's choice, never saved as off
        self.failed_seen = None     # the snapshot left by a change that failed: not the person's choice
        self.waiting = False        # (the wait for another process's change is logged once)
        self.kept_told = False

    def applied(self, word):
        """After an apply of its own: a FAILED one leaves what sway shows out of the memory (see the class)."""
        from . import outputset
        outputset.drop_failed()     # (its own marker only: handled here; another process's is left for tick)
        if word == "BUSY":          # nothing was sent: put back again after the next quiet
            self.key = None
            self.dirty = self.clock()
        self.failed_seen = self.screens_part() if word == "FAILED" else None
        return word

    def screens_part(self):
        seen = look()
        self.kept_told = False
        return seen[3]["screens"] if seen else None

    def start(self):
        from . import outputset
        outputset.recover_dark()        # a sequence of OSYR's cut short (a killed process) left screens dark
        screens = screens_now()
        self.key = key_of(screens) if screens else None
        r = self.applied(apply_now())
        if r != "UNCHANGED":
            log("ok", "START_" + r, f"{len(screens or [])} screens")
        return r

    def resync(self):
        """After the subscription was made again: events may have been missed, so the set of screens is looked at
        again (and the layout put back if it is another). Returns the word of apply_now, or None if it is the same."""
        screens = screens_now()
        if not screens or key_of(screens) == self.key:
            return None
        self.key = key_of(screens)
        return self.applied(apply_now())

    def event(self, line):
        """One line of the subscription: True if it is an event that can change the layout."""
        try:
            ev = json.loads(line)
        except (ValueError, RecursionError):
            return False
        if not isinstance(ev, dict):
            return False
        if "change" in ev and "current" in ev and "old" in ev:      # a workspace event
            if ev["change"] not in ("init", "empty", "move", "reload", "rename"):
                return False
            if ev["change"] == "reload":
                self.reloaded = True
        self.dirty = self.clock()
        return True

    def due(self):
        return self.dirty is not None and self.clock() - self.dirty >= self.debounce

    def wait(self):
        """How long to wait for the next line: until the debounce ends, or without limit."""
        return None if self.dirty is None else max(0.0, self.debounce - (self.clock() - self.dirty))

    def hotplug(self, appeared):
        """A screen that appeared and that sway shows connected but inactive, with nothing remembered that says it is
        off: tried once (screencmd.bring_on: the power sequence that worked on the 2014 laptop), logged step by step.
        Then the remembered layout is put back once more. Never a loop: a screen is tried once for each appearance."""
        self.tried &= set(self.key or [])
        todo = [i for i in appeared if i not in self.tried]
        self.tried.update(todo)
        screens = [s for s in (screens_now() or []) if s["id"] in todo and not s["enabled"]]
        if not screens:
            return
        sets, _bad, _dropped = read_state()
        found = find(sets, self.key or [])
        from . import screencmd
        for s in screens:
            want = found["screens"].get(s["id"]) if found else None
            if want is not None and not want["enabled"]:
                continue        # remembered as off: the person's choice
            log("ok", "HOTPLUG_INACTIVE", s["label"])
            if screencmd.bring_on(s["name"], "HOTPLUG_") == "FAILED":
                self.stuck.add(s["id"])
            else:
                self.stuck.discard(s["id"])
                self.applied(apply_now())

    def tick(self):
        """The look after the quiet. Returns "applied:<word>", "saved", "same", "busy" (another process of OSYR's is
        changing the screens: looked at again after one more quiet), "kept" (what sway shows is what a failed change
        left: not saved) or None."""
        from . import outputset
        self.dirty = None
        if outputset.other_busy():
            self.dirty = self.clock()
            if not self.waiting:
                log("ok", "WAIT_OWN_CHANGE", "another process is changing the screens")
                self.waiting = True
            return "busy"
        self.waiting = False
        reloaded, self.reloaded = self.reloaded, False
        screens = screens_now()
        if not screens:
            return None
        key = key_of(screens)
        if key != self.key or reloaded:
            appeared = [] if reloaded else [i for i in key if i not in (self.key or [])]
            self.key = key
            word = self.applied(apply_now())
            guarded("hotplug", lambda: self.hotplug(appeared))
            return "applied:" + word
        if outputset.take_failed():     # another process's change failed: what is there now is not the person's
            self.failed_seen = self.screens_part()
        self.stuck &= {s["id"] for s in screens if not s["enabled"]}
        if self.stuck:      # a screen that sway shows connected but would not come on is not the person's choice
            return "same"
        seen = look()
        if self.failed_seen is not None and seen is not None:
            cur, sets, before, now = seen
            if now["screens"] == self.failed_seen:
                # the screens are still as the failed change left them: their part is not saved; a desktop the
                # person moved meanwhile is (with the screens as remembered)
                if before is None or now["workspaces"] == before.get("workspaces", {}):
                    if not self.kept_told:
                        log("ok", "KEPT_AFTER_FAILED", "a change did not take: the remembered layout is kept")
                        self.kept_told = True
                    return "kept"
                seen = (cur, sets, before, dict(now, screens=before["screens"]))
            else:
                self.failed_seen = None
        r = save_now(seen)
        return None if r is None else ("saved" if r[0] else "same")


def subscribe():
    return subprocess.Popen(["swaymsg", "-m", "-r", "-t", "subscribe", '["output","workspace"]'],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            env=display.env())


def run_dir():
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "osyr")


def ready_path():
    return os.path.join(run_dir(), "screen-layout.ready")


def note_ready():
    """The screens of this session are as remembered (or there was nothing to put back): osyr/restore.py opens the
    windows after this. The mark names the session's sway: one left by an earlier session does not count."""
    try:
        fd = os.open(ready_path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(os.environ.get("SWAYSOCK", ""))
    except OSError as e:
        log("fail", "READY_NOT_NOTED", errno.errorcode.get(e.errno, "ERR"))


def is_ready():
    try:
        with open(ready_path()) as f:
            return bool(os.environ.get("SWAYSOCK")) and f.read(4096) == os.environ["SWAYSOCK"]
    except (OSError, ValueError):
        return False


def watch(args=None, debounce=DEBOUNCE, retry=(1, 2, 5, 10, 30), spawn=subscribe):
    """The service. One per session (a lock). Ends when sway is gone."""
    ownfolders.makedirs(run_dir())
    lock = os.open(os.path.join(run_dir(), "screen-layout.lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return Result(code="ALREADY_RUNNING")
    try:
        return follow(debounce, retry, spawn)
    finally:
        os.close(lock)


MAX_ENDED_LOGS = 3      # a subscription that never holds is told about a few times, not every retry for ever


def guarded(what, fn):
    """One step of the watcher: an unexpected error is logged and the watcher goes on (it must not end for one)."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        log("fail", "SCREEN_WATCH_ERROR", f"{what} {type(e).__name__}")
        return None


def follow(debounce, retry, spawn):
    w = Watcher(debounce)
    tries = 0
    first = True
    ended = 0
    while True:
        started = time.monotonic()
        try:
            p = spawn()     # the subscription first: a change made while it starts is seen
        except OSError as e:
            log("fail", "SCREEN_NO_SWAYMSG", type(e).__name__)
            return fail("SCREEN_NO_SESSION", "Run it inside the graphical session.")
        if first:
            first = False
            guarded("start", w.start)
            note_ready()
        else:
            guarded("resync", w.resync)
        buf = b""
        try:
            while True:
                r, _, _ = select.select([p.stdout], [], [], w.wait())
                if r:
                    chunk = os.read(p.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    buf += chunk
                    buf = buf[-1048576:]
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        w.event(line.decode("utf-8", "replace"))
                if w.due():
                    guarded("tick", w.tick)
        finally:
            try:
                p.kill()
                p.wait(timeout=5)
            except (OSError, subprocess.SubprocessError):
                pass
        if screens_now() is None:       # sway is gone: nothing to follow, and nothing to start again
            return Result(code="SESSION_GONE")
        if time.monotonic() - started > 60:
            tries = ended = 0
        else:
            tries += 1
        ended += 1
        if ended <= MAX_ENDED_LOGS:
            log("fail", "WATCH_ENDED", "the subscription ended")
        time.sleep(retry[min(tries, len(retry) - 1)])


# --- the commands ------------------------------------------------------------------------------------

def no_session():
    return fail("SCREEN_NO_SESSION", "Run it inside the graphical session.",
                text="The graphical session (sway) is not running.")


def describe(screens, found):
    lines = []
    for s in screens:
        w = found["screens"][s["id"]]
        if w["enabled"]:
            bits = [f'{w["width"]}x{w["height"]}' if "width" in w else "on"]
            if "scale" in w:
                bits.append(f'scale {w["scale"]:g}')
            if w.get("transform", "normal") != "normal":
                bits.append(f'turned {w["transform"]}')
            if "x" in w:
                bits.append(f'at {w["x"]},{w["y"]}')
            state = " ".join(bits)
        else:
            state = "off"
        on = sorted((n for n, i in (found.get("workspaces") or {}).items() if i == s["id"]),
                    key=lambda n: (len(n), n))
        lines.append(f'{s["name"]} ({s["id"]}): {state}' + (f'; desktops {", ".join(on)}' if on else ""))
    return "\n".join(lines)


def show(args=None):
    screens = screens_now()
    if not screens:
        return no_session()
    sets, bad, _ = read_state()       # (a look only: a file that cannot be trusted is set aside by the watcher or the next save)
    found = find(sets, key_of(screens)) if not bad else None
    names = [s["name"] for s in screens]
    if found is None:
        r = Result(True, "OK", {"screens": names, "remembered": False, "file_damaged": bool(bad)},
                   "It is remembered when you change the screens or move a desktop to another screen.",
                   text="Nothing is remembered yet for these screens."
                   + (" The file of remembered layouts is damaged: it is set aside, and started again, when the next change is saved."
                      if bad else ""))
        r.say = "Nothing is remembered yet for these screens."
        return r
    r = Result(True, "OK", {"screens": names, "remembered": True, "layout": found},
               text="Remembered for these screens, put back at login and when one is plugged in or removed:\n"
                    + describe(screens, found))
    r.say = "The layout of these screens is remembered."
    return r


def forget(args=None):
    screens = screens_now()
    if not screens:
        return no_session()
    sets = load()
    found = find(sets, key_of(screens))
    if found is None:
        r = Result(True, "OK", {"forgotten": False}, text="Nothing was remembered for these screens.")
        r.say = "Nothing was remembered for these screens."
        return r
    if not store([s for s in sets if s is not found]):
        return fail("SCREEN_STATE_WRITE", "Check the disk: osyr sys status", text="Could not write the layouts.")
    log("ok", "FORGOTTEN", f"{len(screens)} screens; {models(screens)}")
    r = Result(True, "OK", {"forgotten": True},
               "The next change you make to the screens is remembered again.",
               text="Forgot the layout of these screens.")
    r.say = "I forgot the layout of these screens."
    return r


def layout(args):
    act = getattr(args, "layout_action", None) or "show"
    if act == "show":
        return show()
    if act == "forget":
        return forget()
    if act == "save":
        r = save_now()
        return no_session() if r is None else Result(True, "OK", {"changed": r[0]})
    if act == "apply":
        word = apply_now()
        if word == "NO_SWAY":
            return no_session()
        return Result(True, "OK", {"result": word})
    if act == "watch":
        return watch()
    return fail("USAGE", "Run: osyr screen layout --help")


def note_change(patience=0.5, step=0.05):
    """After a change made by 'osyr ui display': remembered at once. Sway applies a command a few milliseconds after
    it answers, so it looks again until get_outputs shows something different from what is remembered (or the
    patience is over: then nothing changed). Never raises."""
    try:
        time.sleep(step)
        end = time.monotonic() + patience
        while True:
            seen = look()
            if seen is None or seen[2] is None or seen[2] != seen[3] or time.monotonic() >= end:
                save_now(seen)
                return
            time.sleep(step)
    except Exception:  # noqa: BLE001
        pass


def register(parent):
    p = parent.add_parser("layout", help="the layout of the screens OSYR remembers: show it (osyr screen layout) "
                          "or forget it (osyr screen layout forget)")
    sub = p.add_subparsers(dest="layout_action", required=False)
    sub.add_parser("show", help="what is remembered for the screens connected now")
    sub.add_parser("forget", help="forget it for these screens (the next change is remembered again)")
    sub.add_parser("apply", help="(desktop start) put the remembered layout back")
    sub.add_parser("save", help="(desktop start) remember the layout as it is now")
    sub.add_parser("watch", help="(desktop start) remember changes and put the layout back when a screen comes or goes")
    p.set_defaults(func=layout)
