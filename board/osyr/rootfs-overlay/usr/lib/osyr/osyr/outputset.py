"""Sending an output setting to sway and seeing that it took (22 Dec 2026, for the version after v0.71.0).

Sway's answer to `output NAME ...` is not the truth. Seen on the owner's 2014 laptop (AMD, `radeon`: no atomic
modesetting, wlroots' legacy DRM path), sway 1.12: `swaymsg output HDMI-A-1 position 1366 0` answers `success: true`,
sway's log says `drmModePageFlip failed: Device or resource busy` / `Backend commit failed`, and `get_outputs` still
shows the old rect. What worked by hand: the other screen's power off, a second, the change, a second, its power on.
The same fault kept a monitor plugged in with the session open dark (v0.71.0's `screencmd.bring_on`, folded in here).

`change(commands)` is the one way OSYR's own code sends output settings (the remembered layout put back, every
`osyr ui display` writer, `osyr screen on|off`):

1. the commands are sent; one that sway refuses (an error, not a silent no) is REFUSED and left alone;
2. `get_outputs` is looked at again (up to PATIENCE seconds: sway carries a command out a moment after it answers) and
   what was asked (on/off, mode, scale, transform, position) is compared with what is there;
3. what did not take is sent again ONCE inside the power sequence: every other lit screen's power off, POWER_OFF_WAIT,
   the commands, CHANGE_WAIT, their power on (always, in a `finally`); then it looks again.
   Which screen stays lit: the first external screen among the ones that did not take (the 2014 laptop's log names
   the HDMI connector), else the first of them. With no other lit screen, a screen that is on has its own power cycled
   around the change instead: that single-screen variant is UNTESTED on hardware (the fault was seen with two
   screens); a screen that is off with nothing else lit just gets the commands once more.

The word: DIRECT (it took at once), RECOVERED (it took in the power sequence), FAILED (it did not). Never a loop, never
more than one sequence for one call, bounded waits (SLEEP is the tests' indirection: they do not wait).

While a change runs, `busy()` keeps a small marker in $XDG_RUNTIME_DIR/osyr/screen-busy.json (pid, a deadline at most
BUSY_MAX seconds ahead): the layout watcher (another process) does not save what it sees then, so the transient
`power off` and a half-applied change are never remembered. After a FAILED change the marker stays for FAILED_KEEP
seconds marked failed: the watcher takes it (`take_failed()`) and keeps the remembered layout as it was.

Log (tools.log, tool `screen output`; connector names and counts only): <prefix><label>_RETRY, _RECOVERED, _FAILED
(label CHANGE, ON or OFF; prefix "", LAYOUT_, DISPLAY_, HOTPLUG_), POWER_BACK_FAILED.
"""
import contextlib
import json
import os
import re
import time

from . import trace

TOOL = "screen output"
SLEEP = time.sleep          # (the tests do not wait the seconds below)
PATIENCE = 1.5              # seconds sway is given to show a command's effect
STEP = 0.1
POWER_OFF_WAIT = 1.0
CHANGE_WAIT = 2.0
BUSY_MAX = 60               # a marker is never trusted past this, nor once its process is gone
FAILED_KEEP = 30
SCALE_TOLERANCE = 0.01      # sway rounds a scale to a multiple of 1/120
REFRESH_TOLERANCE = 1000    # mHz: "@60Hz" asks for 59.951 Hz too
NAME = re.compile(r"[A-Za-z0-9_.:-]{1,40}")
MODE = re.compile(r"(\d{1,5})x(\d{1,5})(?:@(\d{1,4}(?:\.\d{1,3})?)Hz)?")
INTERNAL = ("eDP", "LVDS", "DSI")


def sl():
    from . import screenlayout
    return screenlayout


def log(event, code, detail=None):
    trace.record(TOOL, event, code, None, detail)


# --- what was asked, and whether it is there ------------------------------------------------------

def wanted(words):
    """What the words after `output NAME` ask for: {"active", "mode", "scale", "transform", "xy"} (each optional)."""
    w, i = {}, 0
    while i < len(words):
        k = words[i]
        nxt = words[i + 1] if i + 1 < len(words) else None
        if k in ("enable", "disable"):
            w["active"] = k == "enable"
        elif k == "mode" and nxt:
            m = MODE.fullmatch(nxt)
            if m:
                w["mode"] = (int(m[1]), int(m[2]), round(float(m[3]) * 1000) if m[3] else None)
            i += 1
        elif k == "scale" and nxt:
            try:
                w["scale"] = float(nxt)
            except ValueError:
                pass
            i += 1
        elif k == "transform" and nxt:
            w["transform"] = nxt
            i += 1
        elif k == "position" and i + 2 < len(words):
            try:
                w["xy"] = (int(words[i + 1]), int(words[i + 2]))
            except ValueError:
                pass
            i += 2
        i += 1
    return w


def matches(s, want):
    """True when screen s (a dict of screenlayout.screens_now) is as `want` says."""
    if "active" in want and s["enabled"] != want["active"]:
        return False
    if want.get("active") is False:
        return True
    if not s["enabled"] and any(k in want for k in ("mode", "scale", "transform", "xy")):
        return False
    if "mode" in want:
        w, h, r = want["mode"]
        cur = s.get("mode") or (None, None, None)
        if (cur[0], cur[1]) != (w, h):
            return False
        if r is not None and not (isinstance(cur[2], (int, float)) and abs(cur[2] - r) < REFRESH_TOLERANCE):
            return False
    if "scale" in want and not (isinstance(s.get("scale"), (int, float))
                                and abs(s["scale"] - want["scale"]) < SCALE_TOLERANCE):
        return False
    if "transform" in want and s.get("transform") != want["transform"]:
        return False
    if "xy" in want and (s.get("x"), s.get("y")) != want["xy"]:
        return False
    return True


def not_taken(commands):
    """The commands whose effect get_outputs does not show (a screen that is gone counts as done: nothing to do), or
    None when sway cannot be asked."""
    now = sl().screens_now()
    if now is None:
        return None
    by = {s["name"]: s for s in now}
    return [c for c in commands if c[1] in by and not matches(by[c[1]], wanted(c[2:]))]


def wait_taken(commands):
    """Looks again until every command shows, at most PATIENCE seconds. The commands that still do not."""
    looks = 1 + max(1, int(PATIENCE / STEP + 0.5))
    left = commands
    for i in range(looks):
        left = not_taken(commands)
        if left is None:
            return list(commands)
        if not left:
            return []
        if i < looks - 1:
            SLEEP(STEP)
    return left


# --- the change --------------------------------------------------------------------------------------

class Outcome:
    """word: DIRECT, RECOVERED or FAILED (of the commands sway accepted); left: those that did not take; refused:
    (command, sway's message) for each one sway answered with an error."""

    def __init__(self, word, left=(), refused=()):
        self.word, self.left, self.refused = word, list(left), list(refused)

    def took(self, command):
        return command not in self.left and all(command != c for c, _ in self.refused)


def valid(c):
    return (isinstance(c, list) and len(c) >= 3 and c[0] == "output" and isinstance(c[1], str) and NAME.fullmatch(c[1])
            and all(isinstance(w, str) for w in c[2:]) and "power" not in c[2:])


def change(commands, label="CHANGE", prefix="", who=""):
    """Sends the output commands (lists: ["output", NAME, words...]), checks them, retries what did not take once
    inside the power sequence. Returns an Outcome. Never raises for sway's sake; never loops."""
    commands = [list(c) for c in commands if valid(list(c))]
    if not commands:
        return Outcome("DIRECT")
    with busy():
        refused, sent = [], []
        for c in commands:
            ok, msg = sl().sway(*c)
            if ok:
                sent.append(c)
            else:
                refused.append((c, str(msg)[:200]))
        todo = wait_taken(sent) if sent else []
        if not todo:
            return Outcome("DIRECT", refused=refused)
        sequence(todo, label, prefix, who)
        left = wait_taken(todo)
        if left:
            log("fail", prefix + label + "_FAILED", f"{who} {', '.join(c[1] for c in left)}".strip())
            mark_failed()
            return Outcome("FAILED", left, refused)
        log("ok", prefix + label + "_RECOVERED", f"{who} {', '.join(c[1] for c in todo)}".strip())
        return Outcome("RECOVERED", refused=refused)


def sequence(todo, label, prefix, who):
    """The power sequence: the other lit screens' power off, wait, the commands again, wait, their power on (always)."""
    now = sl().screens_now() or []
    lit = [s["name"] for s in now if s["enabled"] and s.get("power", True)]
    targets = [c[1] for c in todo]
    keep = next((n for n in targets if not n.startswith(INTERNAL)), targets[0])
    dark = [n for n in lit if n != keep]
    own = False
    if not dark and keep in lit:
        dark, own = [keep], True        # one screen lit, and it is the one: its own power (UNTESTED on hardware)
    log("ok", prefix + label + "_RETRY", f"{who} {len(todo)} commands; {len(dark)} screens' power off"
        + (", its own" if own else ""))
    try:
        for n in dark:
            sl().sway("output", n, "power", "off")
        SLEEP(POWER_OFF_WAIT)
        for c in todo:
            sl().sway(*c)
        SLEEP(CHANGE_WAIT)
    finally:
        for n in dark:
            ok, _ = sl().sway("output", n, "power", "on")
            if not ok:
                sl().sway("output", n, "power", "on")
                log("fail", "POWER_BACK_FAILED", "a screen's power on was refused")


# --- the marker the watcher reads --------------------------------------------------------------------

_depth = [0]
_failed = [False]


def marker():
    return os.path.join(sl().run_dir(), "screen-busy.json")


def write_marker(doc):
    try:
        from . import ownfolders
        ownfolders.makedirs(sl().run_dir())
        tmp = f"{marker()}.{os.getpid()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(doc, f)
        os.replace(tmp, marker())
    except OSError:
        pass


def drop_marker():
    try:
        os.unlink(marker())
    except OSError:
        pass


def mark_failed():
    _failed[0] = True


@contextlib.contextmanager
def busy():
    """OSYR's own change of the screens is running (nested uses are one)."""
    _depth[0] += 1
    if _depth[0] == 1:
        _failed[0] = False
        write_marker({"pid": os.getpid(), "until": time.time() + BUSY_MAX, "failed": False})
    try:
        yield
    finally:
        _depth[0] -= 1
        if _depth[0] == 0:
            if _failed[0]:
                write_marker({"pid": os.getpid(), "until": time.time() + FAILED_KEEP, "failed": True})
            else:
                drop_marker()
            _failed[0] = False


def read_marker():
    """The marker as a dict, or None (missing, not ours, not plain, stale or damaged ones are None)."""
    try:
        fd = os.open(marker(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if (st.st_mode & 0o170000) != 0o100000 or st.st_uid != os.getuid() or st.st_size > 4096:
            os.close(fd)
            return None
        with os.fdopen(fd, "rb") as f:
            doc = json.loads(f.read(4097).decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if (not isinstance(doc, dict) or not isinstance(doc.get("pid"), int) or isinstance(doc.get("pid"), bool)
            or not isinstance(doc.get("until"), (int, float)) or not isinstance(doc.get("failed"), bool)):
        return None
    if not time.time() < doc["until"] <= time.time() + BUSY_MAX:
        return None
    return doc


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def other_busy():
    """True while another process of OSYR's (not this one) is changing the screens."""
    m = read_marker()
    return bool(m and not m["failed"] and m["pid"] != os.getpid() and alive(m["pid"]))


def take_failed():
    """True once after a change that FAILED (the marker is removed when taken)."""
    m = read_marker()
    if m and m["failed"]:
        drop_marker()
        return True
    return False
