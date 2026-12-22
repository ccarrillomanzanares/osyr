"""What happens when the computer is not used: the lock, the screen turning off, sleeping, and the lid.

osyr ui lock [minutes|off]                  minutes without use before the screen locks (1-240; off needs the
                                            administrator password, typed to sudo itself; decided 9 Dec 2026)
osyr ui screen-off [minutes|off]            minutes without use before the screen turns off (1-240); below the
                                            lock time the screen locks then too, never a dark unlocked screen
osyr ui suspend [minutes|off] [--battery|--plugged]   minutes without use before the computer sleeps (5-480;
                                            30 on battery and plugged in by default; decided 9 Dec 2026)
osyr ui suspend now                         puts the computer to sleep right now (sudo -n systemctl suspend, the one
                                            command /etc/sudoers.d/zz-osyr-power allows the people; the screen locks
                                            first, osyr-sleep-lock.service runs before every sleep)
osyr ui lid [suspend|lock|nothing] [--plugged]        what closing the lid does: on battery always sleeps;
                                            plugged in it may also only lock, or do nothing

The first three are the person's own, in ~/.config/osyr/idle.conf, which osyr-idle reads as numbers (never runs)
and hands to swayidle. The lid is logind's, a setting of the system: written by a root helper with sudo and no
password, for these words only (/usr/lib/osyr/osyr-settings-root, /etc/sudoers.d/zz-osyr-settings).
"""
import argparse
import json
import os
import subprocess
import sys

from . import ownfolders
from .result import Result, fail

LOCK_DEFAULT, LOCK_MAX = 20, 240
SCREEN_OFF_AFTER_LOCK = 5        # with no screen-off setting: 5 min after the lock, as before
SCREEN_MAX = 240
SUSPEND_MIN, SUSPEND_MAX = 5, 480
SUSPEND_DEFAULT = 30
KEYS = ("LOCK_MINUTES", "SCREEN_OFF_MINUTES", "SUSPEND_BATTERY_MINUTES", "SUSPEND_PLUGGED_MINUTES")
HELPER = "/usr/lib/osyr/osyr-settings-root"
LID_CONF = os.environ.get("OSYR_LID_CONF", "/etc/systemd/logind.conf.d/50-osyr-lid.conf")
LID_WORDS = {"suspend": "suspend", "lock": "lock", "ignore": "nothing"}     # logind's word -> ours


def conf_path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "osyr", "idle.conf")


def parse(lines):
    """{KEY: int} from the lines of idle.conf: only the values written as plain numbers (the last line of each wins).
    The same rule as setting() in usr/bin/osyr-idle (sed '^KEY=digits$', no stripping, last match): a line with a space
    or a carriage return after the number does not count, there or here. Lines are split on "\n" only."""
    out = {}
    for line in lines:
        k, _, v = line.rstrip("\n").partition("=")
        if k in KEYS and v.isascii() and v.isdigit() and len(v.lstrip("0") or "0") <= 3:
            out[k] = int(v)
    return out


def read():
    """{KEY: int} of the person's idle.conf."""
    try:
        with open(conf_path(), newline="\n") as f:   # (no \r translation: sed does none)
            return parse(f)
    except OSError:
        return {}


def write(values):
    path = conf_path()
    ownfolders.makedirs(os.path.dirname(path))
    lines = ["# osyr ui lock|screen-off|suspend: minutes without use (0 = never). Read by osyr-idle as numbers."]
    lines += [f"{k}={values[k]}" for k in KEYS if k in values]
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)


def settings(v=None):
    """The values osyr-idle uses: lock, screen_off (None: never), suspend battery/plugged (0: never).
    v: the numbers already read (osyr/secchecks.py reads the file itself, with care); default: the person's file."""
    v = read() if v is None else v
    lock = v.get("LOCK_MINUTES", LOCK_DEFAULT)
    if "SCREEN_OFF_MINUTES" in v:
        off = v["SCREEN_OFF_MINUTES"] or None
    else:
        off = lock + SCREEN_OFF_AFTER_LOCK if lock else None
    return {"lock_minutes": lock, "screen_off_minutes": off,
            "suspend_battery_minutes": v.get("SUSPEND_BATTERY_MINUTES", SUSPEND_DEFAULT),
            "suspend_plugged_minutes": v.get("SUSPEND_PLUGGED_MINUTES", SUSPEND_DEFAULT)}


def minutes_arg(lo, hi, words=()):
    """words: extra words that are not minutes and come back as they are (osyr ui suspend now)."""
    def parse(v):
        w = v.strip().lower()
        if w in words:
            return w
        if w in ("off", "never", "0", "no"):
            return 0
        w = w.removesuffix("min").removesuffix("m").strip()
        if w.isdigit() and lo <= int(w) <= hi:
            return int(w)
        raise argparse.ArgumentTypeError(f"{v}: use minutes ({lo}-{hi}) or off")
    return parse


def relaunch():
    """swayidle again with the new times; False outside the graphical session (it applies at the next login)."""
    if not os.environ.get("SWAYSOCK"):
        return False
    uid = str(os.getuid())
    subprocess.run(["pkill", "-x", "-u", uid, "swayidle"], capture_output=True)
    # a stopped one (SIGSTOP) does not die from SIGTERM until it continues
    subprocess.run(["pkill", "-CONT", "-x", "-u", uid, "swayidle"], capture_output=True)
    return subprocess.run(["swaymsg", "exec", "osyr-idle"], capture_output=True).returncode == 0


def later(applied):
    return "" if applied else " (from the next login)"


# --- osyr ui lock ----------------------------------------------------------------------------------

def describe_lock(m, off):
    if m == 0:
        return "The screen never locks by itself (it still locks before the computer sleeps and with Super+Ctrl+L)."
    return f"The screen locks after {m} min without use" + (f" and turns off after {off} min." if off else ".")


def lock(args):
    s = settings()
    if args.minutes is None:
        return Result(True, "OK", {"lock_minutes": s["lock_minutes"]},
                      text=describe_lock(s["lock_minutes"], s["screen_off_minutes"]))
    if args.minutes == 0 and s["lock_minutes"] != 0:
        # Turning the lock off needs the administrator password, every time, typed to sudo itself in the
        # terminal (never to the chat or the model; decided 9 Dec 2026): anyone at the computer could use it.
        from . import security
        if os.geteuid() == 0:
            return fail("RUN_WITHOUT_SUDO", "Run it without sudo: osyr ui lock off. It asks for the password itself.",
                        text="Run it without sudo: it asks for the password itself.")
        security.forget()
        try:
            asked = subprocess.run([security.SUDO, "-v"]).returncode == 0
        except (OSError, KeyboardInterrupt):
            asked = False
        security.forget()
        if not asked:
            return fail("SUDO_FAILED", "The user did not give the administrator password. Do not ask for it in the chat.",
                        text="The password was not given: the lock was left as it was.")
    v = read()
    v["LOCK_MINUTES"] = args.minutes
    write(v)
    applied = relaunch()
    s = settings()
    r = Result(True, "OK", {"lock_minutes": args.minutes, "applied": applied},
               text=describe_lock(args.minutes, s["screen_off_minutes"]) + later(applied))
    r.trace = f"minutes={args.minutes} applied={str(applied).lower()}"
    return r


# --- osyr ui screen-off ----------------------------------------------------------------------------

def screen_off(args):
    s = settings()
    if args.minutes is None:
        off = s["screen_off_minutes"]
        return Result(True, "OK", {"screen_off_minutes": off or 0},
                      text=f"The screen turns off after {off} min without use." if off
                      else "The screen never turns off by itself.")
    v = read()
    v["SCREEN_OFF_MINUTES"] = args.minutes
    write(v)
    applied = relaunch()
    text = (f"The screen turns off after {args.minutes} min without use." if args.minutes
            else "The screen never turns off by itself.")
    lock_m = settings()["lock_minutes"]
    if args.minutes and lock_m and args.minutes < lock_m:
        text += " It locks then too (before its own time, which is longer)."
    r = Result(True, "OK", {"screen_off_minutes": args.minutes, "applied": applied}, text=text + later(applied))
    r.trace = f"minutes={args.minutes} applied={str(applied).lower()}"
    return r


# --- osyr ui suspend -------------------------------------------------------------------------------

def describe_suspend(b, p):
    def one(m):
        return f"after {m} min without use" if m else "never by itself"
    return f"The computer sleeps on battery: {one(b)}; plugged in: {one(p)}."


def suspend_now(args):
    """Sleep now: the same command osyr-idle uses (sudo -n /usr/bin/systemctl suspend: the people may run it without
    a password; polkit is not on the image, so systemctl alone says "Access denied" to a person). The screen is locked
    by osyr-sleep-lock.service (part of sleep.target), as for the lid and the idle time. Returns when the laptop wakes."""
    if args.battery or args.plugged:
        return fail("USAGE", "'now' takes no --battery or --plugged: osyr ui suspend now",
                    text="Sleeping now takes no --battery or --plugged.")
    from . import security
    try:
        p = subprocess.run([security.SUDO, "-n", "/usr/bin/systemctl", "suspend"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=3600)
    except (OSError, subprocess.TimeoutExpired) as e:
        r = fail("SUSPEND_FAILED", f"The computer could not be put to sleep: {e}",
                 text=f"The computer could not be put to sleep: {e}")
        r.trace = "now=true rc=none"
        return r
    if p.returncode != 0:
        why = (p.stderr or p.stdout or "").strip().splitlines()
        why = why[-1] if why else f"exit {p.returncode}"
        r = fail("SUSPEND_FAILED", f"The computer did not go to sleep: {why}",
                 text=f"The computer did not go to sleep: {why}")
        r.trace = f"now=true rc={p.returncode}"
        return r
    r = Result(True, "OK", {"suspended": True}, text="The computer slept and is awake again (the screen is locked).")
    r.trace = "now=true rc=0"
    return r


def suspend(args):
    if args.minutes == "now":
        return suspend_now(args)
    s = settings()
    b, p = s["suspend_battery_minutes"], s["suspend_plugged_minutes"]
    if args.minutes is None:
        return Result(True, "OK", {"battery_minutes": b, "plugged_minutes": p}, text=describe_suspend(b, p))
    v = read()
    which = ["battery"] if args.battery else ["plugged"] if args.plugged else ["battery", "plugged"]
    for w in which:
        v[f"SUSPEND_{w.upper()}_MINUTES"] = args.minutes
    write(v)
    applied = relaunch()
    s = settings()
    b, p = s["suspend_battery_minutes"], s["suspend_plugged_minutes"]
    r = Result(True, "OK", {"battery_minutes": b, "plugged_minutes": p, "applied": applied},
               text=describe_suspend(b, p) + later(applied))
    r.trace = f"battery={b} plugged={p} applied={str(applied).lower()}"
    return r


# --- osyr ui lid -----------------------------------------------------------------------------------

def lid_now():
    """(on battery, plugged in) in our words, from OSYR's logind file; logind's defaults otherwise."""
    battery, plugged = "suspend", None
    try:
        with open(LID_CONF) as f:
            for line in f:
                k, _, v = line.strip().partition("=")
                if k == "HandleLidSwitch" and v in LID_WORDS:
                    battery = LID_WORDS[v]
                elif k == "HandleLidSwitchExternalPower" and v in LID_WORDS:
                    plugged = LID_WORDS[v]
    except OSError:
        pass
    return battery, plugged or battery


def describe_lid(b, p):  # (b is always suspend now; an older file may still say lock)
    words = {"suspend": "the computer sleeps (the screen locks first)", "lock": "the screen locks and the computer stays on",
             "nothing": "nothing happens"}
    return f"Closing the lid on battery: {words[b]}; plugged in: {words[p]}."


def run_helper(*words, timeout=60):
    """The root helper with sudo and no password: its JSON, or a failure dict. timeout: longer than the helper's own
    run (osyr bt reset: 150 against its 120)."""
    from . import security
    try:
        p = subprocess.run([security.SUDO, "-n", HELPER, *words], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=timeout)
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        return {"ok": False, "code": "ADMIN_FAILED"}


def lid(args):
    b, p = lid_now()
    if args.action is None:
        return Result(True, "OK", {"battery": b, "plugged": p}, text=describe_lid(b, p))
    if not args.plugged and args.action == "suspend":
        return Result(True, "OK", {"battery": "suspend", "plugged": p, "applied": True},
                      text="On battery closing the lid always puts the computer to sleep. " + describe_lid("suspend", p))
    if not args.plugged:
        # On battery the lid always sleeps: a laptop left on or only locked in a bag heats up and empties its
        # battery. Plugged in it can only lock, or do nothing (an external screen)
        return fail("LID_BATTERY_SUSPENDS", f"On battery closing the lid always sleeps. Plugged in it can: "
                    f"osyr ui lid {args.action} --plugged",
                    text="On battery closing the lid always puts the computer to sleep.")
    p = args.action
    res = run_helper("lid", "ignore" if p == "nothing" else p)
    if not res.get("ok"):
        return fail(res.get("code") or "ADMIN_FAILED", "The setting could not be written.",
                    {"error": str(res.get("error") or "")[:200]}, text="Nothing was changed.")
    applied = bool(res.get("applied"))
    r = Result(True, "OK", {"battery": "suspend", "plugged": p, "applied": applied},
               text=describe_lid("suspend", p) + ("" if applied else " (from the next start)"))
    r.trace = f"plugged={p} applied={str(applied).lower()}"
    return r


# --- may the laptop sleep by itself now? (osyr-idle suspend asks before it does) ------------------------

def busy():
    """Why the laptop must not sleep by itself right now, or None: a call, a screen recording, the voice being
    recorded (push to talk, conversation mode), an update being written, or any program holding a logind
    inhibitor of sleep or idle (systemd-inhibit). The automatic sleep only; the lid and the menu still sleep."""
    checks = (("IN_CALL", _in_call), ("RECORDING_SCREEN", _recording_screen), ("RECORDING_MEETING", _recording_meeting), ("RECORDING_VOICE", _recording_voice),
              ("UPDATING", _updating), ("INHIBITED", _inhibited))
    for code, fn in checks:
        try:
            if fn():
                return code
        except Exception:   # noqa: BLE001 (a check that cannot tell: assume busy, never sleep on a guess)
            return code
    return None


def _in_call():
    from .call import store
    return bool(store.in_call())


def _recording_screen():
    from . import screen
    st = screen.read_state()
    return bool(st and st.get("phase") in ("starting", "recording", "finishing") and screen.pid_alive(st.get("pid")))


def _recording_meeting():
    from . import meeting
    st = meeting.read_state()
    return bool(st and st.get("phase") in ("starting", "recording", "finishing") and meeting.pid_is(st.get("pid"), "osyr-meetrec"))


def _recording_voice():
    from . import talk, voice
    return bool(voice.recording() or talk.active())


def _updating():
    """An 'osyr update ... apply|rollback|undo' running (as root, writing the other slot or the code)."""
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                argv = [a.decode(errors="replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        words = [a for a in argv if not a.startswith("-")]
        if "update" in words and any(w in ("apply", "rollback", "undo") for w in words) and any(
                os.path.basename(a) == "osyr" for a in argv[:3]):
            return True
    return False


def _inhibited():
    p = subprocess.run(["systemd-inhibit", "--list", "--no-legend", "--no-pager"], capture_output=True, text=True,
                       timeout=5)
    if p.returncode != 0:
        return False   # (no logind to ask: the other checks stand)
    return any(("sleep" in l or "idle" in l) and "block" in l for l in p.stdout.splitlines())


def idle_busy(args):
    code = busy()
    r = Result(True, "OK", {"busy": code}, text=code or "NONE")
    r.trace = f"busy={code or 'none'}"
    return r


def register(s):
    lk = s.add_parser("lock", help="show or set when the screen locks by itself")
    lk.add_argument("minutes", nargs="?", type=minutes_arg(1, LOCK_MAX), help=f"minutes without use (1-{LOCK_MAX}) or off")
    lk.set_defaults(func=lock)
    so = s.add_parser("screen-off", help="show or set when the screen turns off by itself")
    so.add_argument("minutes", nargs="?", type=minutes_arg(1, SCREEN_MAX), help=f"minutes without use (1-{SCREEN_MAX}) or off")
    so.set_defaults(func=screen_off)
    su = s.add_parser("suspend", help="show or set when the computer sleeps by itself, or sleep now")
    su.add_argument("minutes", nargs="?", type=minutes_arg(SUSPEND_MIN, SUSPEND_MAX, ("now",)),
                    help=f"minutes without use ({SUSPEND_MIN}-{SUSPEND_MAX}), off, or now to sleep right away")
    g = su.add_mutually_exclusive_group()
    g.add_argument("--battery", action="store_true", help="only on battery")
    g.add_argument("--plugged", action="store_true", help="only plugged in")
    su.set_defaults(func=suspend)
    li = s.add_parser("lid", help="show or set what closing the lid does")
    li.add_argument("action", nargs="?", choices=("suspend", "lock", "nothing"))
    li.add_argument("--plugged", action="store_true", help="only when plugged in (nothing is allowed only there)")
    li.set_defaults(func=lid)
    s.add_parser("idle-busy", help=argparse.SUPPRESS).set_defaults(func=idle_busy)
