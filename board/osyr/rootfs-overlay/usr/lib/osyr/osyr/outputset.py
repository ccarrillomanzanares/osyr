"""Sending an output setting to sway and seeing that it took (22 Dec 2026, for the version after v0.71.0).

Sway's answer to `output NAME ...` is not the truth. Seen on the owner's 2014 laptop (AMD, `radeon`: no atomic
modesetting, wlroots' legacy DRM path), sway 1.12: `swaymsg output HDMI-A-1 position 1366 0` answers `success: true`,
sway's log says `drmModePageFlip failed: Device or resource busy` / `Backend commit failed`, and `get_outputs` still
shows the old rect. What worked by hand: the other screen's power off, a second, the change, a second, its power on.
The same fault kept a monitor plugged in with the session open dark (v0.71.0's `screencmd.bring_on`, folded in here).

`change(commands)` is the one way OSYR's own code sends output settings (the remembered layout put back, every
`osyr ui display` writer, `osyr screen on|off`, the accessibility zoom):

1. the commands are sent; one that sway refuses (an error, not a silent no) is REFUSED and left alone;
2. `get_outputs` is looked at again (up to PATIENCE seconds: sway carries a command out a moment after it answers) and
   what was asked (on/off, mode, scale, transform, position) is compared with what is there. A mode is compared with
   the mode sway would pick from the screen's own list (the closest refresh of that size): sway answers success and
   picks it; a mode the screen does not offer is the caller's to refuse before (sway would fall back to the
   preferred mode and answer success);
3. what did not take is sent again ONCE inside the power sequence: every other lit screen's power off, POWER_OFF_WAIT,
   the commands, CHANGE_WAIT, their power on (always, in a `finally`, and never to an output a `disable` of the
   sequence just turned off); then the power is looked at, a screen still dark gets `power on` once more
   (POWER_STILL_OFF if it stays dark: it stays in the dark list below); then the commands are looked at again.
   Which screen stays lit: the first external screen among the ones that did not take (the 2014 laptop's log names
   the HDMI connector), else the first of them. With no other lit screen, a screen that is on has its own power cycled
   around the change instead: that single-screen variant is UNTESTED on hardware (the fault was seen with two
   screens); a screen that is off with nothing else lit just gets the commands once more.

The word: DIRECT (it took at once), RECOVERED (it took in the power sequence), FAILED (it did not), BUSY (another
process of OSYR's held the screens past LOCK_WAIT: nothing was sent). Never a loop, never more than one sequence for
one call, bounded waits (SLEEP is the tests' indirection: they do not wait).

Coordination, in $XDG_RUNTIME_DIR/osyr (the session's own folder, 0700):
- `screen-change.lock`: one flock held around every change (nested uses are one), so two processes of OSYR's never run
  sequences at once; the layout watcher, in its own process, does not save while another process holds it
  (`other_busy()`): the transient `power off` and a half-applied change are never remembered.
- `screen-failed.json` (pid, a CLOCK_MONOTONIC deadline FAILED_KEEP seconds ahead, shared by every process): written
  after a FAILED change unless another process's is still there; the watcher takes it (`take_failed()`) and keeps the
  remembered layout as it was. A process removes only its own (`drop_failed(own=True)`).
- `screen-dark.json` (pid, the screens a sequence powered off): written before the power off, removed once their power
  is back. A sequence cut short (SIGTERM is turned into an exception during it, so the `finally` runs; SIGKILL or a
  crash cannot be) leaves it: `recover_dark()` powers those screens on (the watcher's start, `one_on()`).
The idle program's blanking (`output * power off`, osyr-idle) is not OSYR's sequence and is never in that list: a dark
screen is fought only when this module darkened it.

Log (tools.log, tool `screen output`; connector names and counts only): <prefix><label>_RETRY, _RECOVERED, _FAILED
(label CHANGE, ON or OFF; prefix "", LAYOUT_, DISPLAY_, HOTPLUG_, FALLBACK_, ZOOM_), POWER_BACK_FAILED,
POWER_STILL_OFF, DARK_RECOVERED, SCREENS_BUSY.
"""
import contextlib
import fcntl
import json
import os
import re
import signal
import threading
import time

from . import trace

TOOL = "screen output"
SLEEP = time.sleep          # (the tests do not wait the seconds below)
CLOCK = time.monotonic      # CLOCK_MONOTONIC: one clock for every process of the machine
PATIENCE = 1.5              # seconds sway is given to show a command's effect
STEP = 0.1
POWER_OFF_WAIT = 1.0
CHANGE_WAIT = 2.0
LOCK_WAIT = 15.0            # another process's change (one sequence: about 7 s) is waited for this long at most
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


def offered(s, w, h, r=None):
    """The refresh sway picks for WxH[@r] from the screen's own list (the closest; any when r is None), or None when
    the screen does not offer that size."""
    rates = [m[2] for m in (s.get("modes") or []) if (m[0], m[1]) == (w, h) and isinstance(m[2], (int, float))]
    if not rates:
        return None
    return rates if r is None else [min(rates, key=lambda x: abs(x - r))]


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
        rates = offered(s, w, h, r)
        if rates is None:       # (a list without it: only the size can be checked)
            rates = [r] if r is not None else None
        if rates is not None and not (isinstance(cur[2], (int, float))
                                      and any(abs(cur[2] - x) < REFRESH_TOLERANCE for x in rates)):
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


def lit(screens):
    """The screens that show something: on (enabled) and with their power on."""
    return [s for s in screens or [] if s["enabled"] and s.get("power", True)]


# --- the change --------------------------------------------------------------------------------------

class Outcome:
    """word: DIRECT, RECOVERED, FAILED (of the commands sway accepted) or BUSY; left: those that did not take; refused:
    (command, sway's message) for each one sway answered with an error."""

    def __init__(self, word, left=(), refused=()):
        self.word, self.left, self.refused = word, list(left), list(refused)

    def took(self, command):
        return self.word != "BUSY" and command not in self.left and all(command != c for c, _ in self.refused)


class Busy(Exception):
    """Another process of OSYR's is changing the screens (the lock was not had in LOCK_WAIT)."""


def valid(c):
    return (isinstance(c, list) and len(c) >= 3 and c[0] == "output" and isinstance(c[1], str) and NAME.fullmatch(c[1])
            and all(isinstance(w, str) for w in c[2:]) and "power" not in c[2:])


def change(commands, label="CHANGE", prefix="", who=""):
    """Sends the output commands (lists: ["output", NAME, words...]), checks them, retries what did not take once
    inside the power sequence. Returns an Outcome. Never raises for sway's sake; never loops."""
    commands = [list(c) for c in commands if valid(list(c))]
    if not commands:
        return Outcome("DIRECT")
    try:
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
                _failed[0] = True
                return Outcome("FAILED", left, refused)
            log("ok", prefix + label + "_RECOVERED", f"{who} {', '.join(c[1] for c in todo)}".strip())
            return Outcome("RECOVERED", refused=refused)
    except Busy:
        log("fail", "SCREENS_BUSY", f"{who} another change of the screens is running".strip())
        return Outcome("BUSY", commands)


class Stopped(BaseException):
    """SIGTERM during a power sequence: turned into this so that the `finally` gives the power back."""


@contextlib.contextmanager
def term_guard():
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def stop(signum, frame):
        raise Stopped()
    try:
        old = signal.signal(signal.SIGTERM, stop)
    except (ValueError, OSError):
        yield
        return
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, old)


def sequence(todo, label, prefix, who):
    """The power sequence: the other lit screens' power off, wait, the commands again, wait, their power on (always;
    never to an output a `disable` here turned off), then the power looked at and sent once more where it is still
    dark."""
    now = sl().screens_now() or []
    on = [s["name"] for s in lit(now)]
    targets = [c[1] for c in todo]
    disabling = {c[1] for c in todo if "disable" in c[2:]}
    keep = next((n for n in targets if not n.startswith(INTERNAL)), targets[0])
    dark = [n for n in on if n != keep]
    own = False
    if not dark and keep in on:
        dark, own = [keep], True        # one screen lit, and it is the one: its own power (UNTESTED on hardware)
    log("ok", prefix + label + "_RETRY", f"{who} {len(todo)} commands; {len(dark)} screens' power off"
        + (", its own" if own else ""))
    write_dark(dark)
    try:
        with term_guard():
            try:
                for n in dark:
                    sl().sway("output", n, "power", "off")
                SLEEP(POWER_OFF_WAIT)
                for c in todo:
                    sl().sway(*c)
                SLEEP(CHANGE_WAIT)
            finally:
                power_back(dark, disabling)
    except Stopped:
        log("fail", prefix + label + "_FAILED", f"{who} stopped (SIGTERM) in the sequence; power given back".strip())
        raise SystemExit(143)


def power_back(dark, disabling):
    """Their power on; never to an output that a `disable` of the sequence turned off (it would be asked to show
    again). Then looked at: a screen still dark gets one more `power on`; one that stays dark is logged and kept in
    the dark list (recover_dark)."""
    def need():
        now = {s["name"]: s for s in (sl().screens_now() or [])}
        return [n for n in dark if n in now and now[n]["enabled"] and not now[n].get("power", True)]
    now = {s["name"]: s for s in (sl().screens_now() or [])}
    for n in dark:
        if n in disabling and n in now and not now[n]["enabled"]:
            continue
        ok, _ = sl().sway("output", n, "power", "on")
        if not ok:
            log("fail", "POWER_BACK_FAILED", "a screen's power on was refused")
    still = need()
    for n in still:
        sl().sway("output", n, "power", "on")
    still = need() if still else []
    if still:
        log("fail", "POWER_STILL_OFF", ", ".join(still))
        write_dark(still)
    else:
        drop_dark()


# --- the lock and the small files the other processes read -------------------------------------------

_depth = [0]
_failed = [False]
_lock = [None]


def path(name):
    return os.path.join(sl().run_dir(), name)


def read_doc(name, limit=4096):
    """A small JSON file of ours in the runtime folder, or None (missing, a link, not ours, damaged)."""
    try:
        fd = os.open(path(name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if (st.st_mode & 0o170000) != 0o100000 or st.st_uid != os.getuid() or st.st_size > limit:
            os.close(fd)
            return None
        with os.fdopen(fd, "rb") as f:
            doc = json.loads(f.read(limit + 1).decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("pid"), int) or isinstance(doc.get("pid"), bool):
        return None
    return doc


def write_doc(name, doc):
    try:
        from . import ownfolders
        ownfolders.makedirs(sl().run_dir())
        tmp = f"{path(name)}.{os.getpid()}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(doc, f)
        os.replace(tmp, path(name))
    except OSError:
        pass


def unlink(name):
    try:
        os.unlink(path(name))
    except OSError:
        pass


@contextlib.contextmanager
def busy():
    """OSYR's own change of the screens is running: the lock (nested uses are one). Raises Busy when another process
    holds it past LOCK_WAIT."""
    if _depth[0] == 0:
        _lock[0] = take_lock()
        _failed[0] = False
    _depth[0] += 1
    try:
        yield
    finally:
        _depth[0] -= 1
        if _depth[0] == 0:
            if _failed[0]:
                write_failed()
            _failed[0] = False
            fd, _lock[0] = _lock[0], None
            if fd is not None:
                os.close(fd)


def take_lock():
    try:
        from . import ownfolders
        ownfolders.makedirs(sl().run_dir())
        fd = os.open(path("screen-change.lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    except OSError:
        return None             # (no runtime folder: nobody else can be coordinated with either)
    tries = 1 + int(LOCK_WAIT / 0.2)
    for i in range(tries):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except OSError:
            if i < tries - 1:
                SLEEP(0.2)
    os.close(fd)
    raise Busy()


def other_busy():
    """True while another process of OSYR's holds the screens (this process's own change never counts)."""
    if _depth[0] > 0:
        return False
    try:
        fd = os.open(path("screen-change.lock"), os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def failed_doc():
    d = read_doc("screen-failed.json")
    if d is None or not isinstance(d.get("until"), (int, float)) or isinstance(d.get("until"), bool):
        return None
    return d if CLOCK() < d["until"] <= CLOCK() + FAILED_KEEP else None


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def write_failed():
    d = failed_doc()
    if d is not None and d["pid"] != os.getpid() and alive(d["pid"]):
        return                  # another process's: it already says a change failed, and it is not ours to replace
    write_doc("screen-failed.json", {"pid": os.getpid(), "until": CLOCK() + FAILED_KEEP})


def take_failed():
    """True once after a change that FAILED, whichever process it was (the watcher takes it)."""
    if failed_doc() is not None:
        unlink("screen-failed.json")
        return True
    return False


def drop_failed():
    """This process's own failed marker away (another process's is left for the watcher)."""
    d = read_doc("screen-failed.json")
    if d is not None and d["pid"] == os.getpid():
        unlink("screen-failed.json")


def write_dark(names):
    if names:
        write_doc("screen-dark.json", {"pid": os.getpid(), "names": [n for n in names if NAME.fullmatch(n)][:8]})


def drop_dark():
    d = read_doc("screen-dark.json")
    if d is None or d["pid"] == os.getpid():
        unlink("screen-dark.json")


def darkened():
    """The screens a sequence of OSYR's powered off and did not see come back."""
    d = read_doc("screen-dark.json")
    if d is None or not isinstance(d.get("names"), list):
        return []
    return [n for n in d["names"] if isinstance(n, str) and NAME.fullmatch(n)]


def recover_dark(force=False):
    """Powers on the screens OSYR darkened and did not give back (a sequence cut short, a power on that failed), unless
    the process that darkened them is still at it (force: the caller knows better). The names it turned on."""
    d = read_doc("screen-dark.json")
    names = darkened()
    if not names or (not force and d["pid"] != os.getpid() and alive(d["pid"]) and other_busy()):
        return []
    now = {s["name"]: s for s in (sl().screens_now() or [])}
    fixed = []
    for n in names:
        if n in now and now[n]["enabled"] and not now[n].get("power", True):
            sl().sway("output", n, "power", "on")
            fixed.append(n)
    unlink("screen-dark.json")
    if fixed:
        log("ok", "DARK_RECOVERED", ", ".join(fixed))
    return fixed
