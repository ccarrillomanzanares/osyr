"""osyr ui — interface: screen brightness, the idle settings (osyr/idle.py), the keyboard layout and the bar's clock.

Brightness is changed through logind (Session.SetBrightness), which allows it
for the user of the active session without root or udev rules. OSYR_SYSFS
changes the /sys root for the tests.
"""
import argparse
import os
import subprocess

from . import ownfolders
from .result import Result, fail

SYSFS = os.environ.get("OSYR_SYSFS", "/sys")
MIN_PERCENT = 5  # never 0: a black screen with no easy way back
STEP = 10
# Commands that are the person's alone and that the assistant is told nothing of (osyr ui restore): osyr-chat turns this
# off, so for its checks and its help they do not exist; a command run from a chat's session does not have them either
PERSON_COMMANDS = True
# Like systemd-backlight: firmware (ACPI) before platform and raw
PREFERENCE = {"firmware": 0, "platform": 1, "raw": 2}


def read_int(path):
    with open(path) as f:
        return int(f.read().strip())


def backlight():
    base = os.path.join(SYSFS, "class", "backlight")
    try:
        names = os.listdir(base)
    except OSError:
        return None
    devs = []
    for name in names:
        d = os.path.join(base, name)
        try:
            kind = open(os.path.join(d, "type")).read().strip()
            mx = read_int(os.path.join(d, "max_brightness"))
            cur = read_int(os.path.join(d, "brightness"))
        except (OSError, ValueError):
            continue
        if mx > 0:
            devs.append((PREFERENCE.get(kind, 3), name, cur, mx))
    if not devs:
        return None
    _, name, cur, mx = sorted(devs)[0]
    return {"device": name, "value": cur, "max": mx, "percent": round(cur * 100 / mx)}


def set_value(dev, value):
    rc = subprocess.run(
        ["busctl", "--system", "--", "call", "org.freedesktop.login1",
         "/org/freedesktop/login1/session/auto", "org.freedesktop.login1.Session",
         "SetBrightness", "ssu", "backlight", dev["device"], str(value)],
        capture_output=True).returncode
    if rc == 0:
        return True
    try:  # no logind session (e.g. root over ssh): write directly
        with open(os.path.join(SYSFS, "class", "backlight", dev["device"], "brightness"), "w") as f:
            f.write(str(value))
        return True
    except OSError:
        return False


def brightness(args):
    dev = backlight()
    if dev is None:
        return fail("UI_NO_BACKLIGHT", "This screen has no adjustable backlight.",
                    text="No adjustable backlight found.")
    if args.level is None:
        return Result(True, "OK", dev, text=f'Brightness: {dev["percent"]}%')
    lvl = args.level.strip()
    try:
        if lvl == "up":
            pct = dev["percent"] + STEP
        elif lvl == "down":
            pct = dev["percent"] - STEP
        else:
            pct = int(lvl.rstrip("%"))
    except ValueError:
        return fail("UI_BAD_LEVEL", "Use: osyr ui brightness [up|down|0-100]", {"level": lvl})
    pct = max(MIN_PERCENT, min(100, pct))
    value = max(1, round(pct * dev["max"] / 100))
    if not set_value(dev, value):
        return fail("UI_BRIGHTNESS_DENIED", "Run it from the graphical session.", dev)
    dev.update(value=value, percent=pct)
    return Result(True, "OK", dev, text=f"Brightness: {pct}%")


def level_arg(v):
    """up, down or a percentage 0-100: anything else is a usage error, so the agent
    knows before asking for confirmation (an 800 used to be silently cut to 100)."""
    w = v.strip().lower()
    if w in ("up", "down"):
        return w
    try:
        n = int(w.rstrip("%"))
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{v}' is not up, down or a percentage 0-100") from None
    if not 0 <= n <= 100:
        raise argparse.ArgumentTypeError(f"{n} is not a percentage: use 0-100 (e.g. 80)")
    return str(n)


# --- idle: lock, screen off, sleep, lid (osyr/idle.py; osyr-idle reads the file) ----------------------

def relaunch_idle():
    """swayidle again (time or script changed). True if sway launched it."""
    from . import idle
    return idle.relaunch()


# --- the keyboard layout of the desktop -------------------------------------------------------------
# Only sway's: the text console (the login and the disk's passphrase) keeps the layout chosen at the first
# start, on purpose: a passphrase typed with one layout cannot be typed again with another.

XKB_RULES = os.environ.get("OSYR_XKB_RULES", "/usr/share/X11/xkb/rules/evdev.lst")


def keyboard_conf():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                        "sway", "config.d", "10-osyr-keyboard.conf")


def layouts():
    """{code: name} of the xkb layouts the image has."""
    out, inside = {}, False
    try:
        for line in open(XKB_RULES, encoding="utf-8", errors="replace"):
            if line.startswith("!"):
                inside = line.split()[1:2] == ["layout"]
                continue
            w = line.split(None, 1)
            if inside and len(w) == 2:
                out[w[0]] = w[1].strip()
    except OSError:
        pass
    return out or {"es": "Spanish", "latam": "Spanish (Latin American)", "us": "English (US)", "gb": "English (UK)",
                   "fr": "French", "de": "German", "it": "Italian", "pt": "Portuguese"}


def keyboard_now():
    try:
        return open(keyboard_conf()).read().split("xkb_layout", 1)[1].split()[0]
    except (OSError, IndexError):
        return "es"


def keyboard(args):
    known = layouts()
    if args.layout is None:
        cur = keyboard_now()
        return Result(True, "OK", {"layout": cur, "name": known.get(cur, cur)},
                      text=f"Keyboard: {known.get(cur, cur)} ({cur}).")
    want = args.layout.strip()
    code = want.lower() if want.lower() in known else next(
        (c for c, n in known.items() if n.lower() == want.lower()), None)
    if code is None:
        near = sorted(c for c, n in known.items() if want.lower() in n.lower())[:12]
        return fail("UI_KEYBOARD_UNKNOWN", "Use a layout code, e.g. es, us, gb, fr, de, it, pt, latam",
                    {"layout": want[:40], "near": near}, text=f"Unknown keyboard layout: {want}")
    path = keyboard_conf()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(f"# OSYR — keyboard layout (osyr ui keyboard)\ninput type:keyboard xkb_layout {code}\n")
    applied = bool(os.environ.get("SWAYSOCK")) and subprocess.run(
        ["swaymsg", "input", "type:keyboard", "xkb_layout", code], capture_output=True).returncode == 0
    r = Result(True, "OK", {"layout": code, "name": known[code], "applied": applied},
               text=f"Keyboard: {known[code]} ({code})." + ("" if applied else " (from the next login)"))
    r.trace = f"layout={code} applied={str(applied).lower()}"
    from . import login
    login.sync_later("keyboard")
    return r


# --- the bar's clock: 24 or 12 hours ----------------------------------------------------------------

def clock_conf():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "osyr", "clock.conf")


def clock_hours():
    try:
        for line in open(clock_conf()):
            if line.strip() == "HOURS=12":
                return 12
    except OSError:
        pass
    return 24


def clock_format():
    """strftime's hour and minutes as the person chose (the bar and the lock screen)."""
    return "%I:%M %p" if clock_hours() == 12 else "%H:%M"


def clock(args):
    if args.hours is None:
        h = clock_hours()
        return Result(True, "OK", {"hours": h}, text=f"The bar's clock shows {h} hours.")
    h = int(args.hours)
    path = clock_conf()
    ownfolders.makedirs(os.path.dirname(path))
    with open(path, "w") as f:
        f.write(f"# osyr ui clock: the bar's clock, 24 or 12 hours\nHOURS={h}\n")
    from . import voice
    voice.refresh_bar()
    r = Result(True, "OK", {"hours": h}, text=f"The bar's clock shows {h} hours.")
    r.trace = f"hours={h}"
    return r


def screenshot(args):
    """A picture of the screen as a file; --area, a rectangle the person chooses, also on the clipboard. Not while a password may be on the
    screen: the assistant could look at the file (the Print Screen key, the person's own, still takes it)."""
    from .passwords import onscreen

    def refused(code):
        if code == "video":
            return fail("UI_CALL_VIDEO", "No picture is taken while a call shows video or shares a screen.",
                        {"error": onscreen.why(code)})
        return fail("UI_PASSWORD_ON_SCREEN", "No picture is taken while a password may be on the screen. Try again "
                    "once it is hidden.", {"error": onscreen.why(code)})

    code = onscreen.reason()
    if code:
        return refused(code)
    area = bool(getattr(args, "area", False))
    try:
        p = subprocess.run(["osyr-screenshot"] + (["--area", "--refuse-secret"] if area else []), capture_output=True, text=True,
                           timeout=300 if area else 30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return fail("UI_NO_SCREENSHOT", "The screen could not be captured.", {"error": str(e)})
    path = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""
    if area and p.returncode == 5:
        return fail("UI_SCREENSHOT_BUSY", "A rectangle is already being chosen on the screen.")
    if area and p.returncode == 6:      # (what was on the screen when the rectangle had been chosen)
        return refused(onscreen.reason() or "password")
    if area and p.returncode == 0 and not path:
        return Result(True, "CANCELLED", {}, text="Cancelled: no picture was taken.")
    if p.returncode not in ((0, 4) if area else (0,)) or not os.path.isfile(path):
        return fail("UI_NO_SCREENSHOT", "The screen could not be captured (is the desktop running?).",
                    {"error": p.stderr.strip()[-300:]})
    home = os.path.expanduser("~")
    shown = "~" + path[len(home):] if path.startswith(home + "/") else path
    data, text = {"path": shown}, f"Screenshot saved in {shown}"
    if area:
        data["clipboard"] = p.returncode == 0
        text += " and copied to the clipboard" if data["clipboard"] else " (it could not be copied to the clipboard)"
    return Result(True, "OK", data, text=text)


def register(sub):
    p = sub.add_parser("ui", help="interface: brightness, lock, screen off, sleep, lid, keyboard, clock, look (theme, accent), the chat's start screen (welcome) and displays")
    s = p.add_subparsers(dest="action", required=True)
    b = s.add_parser("brightness", help="show or set the screen brightness")
    b.add_argument("level", nargs="?", type=level_arg, help="up, down or a percentage (5-100)")
    b.set_defaults(func=brightness)
    from . import idle  # lock, screen-off, suspend, lid
    idle.register(s)
    k = s.add_parser("keyboard", help="show or set the keyboard layout of the desktop")
    k.add_argument("layout", nargs="?", help="a layout code (es, us, gb, fr, de, it, pt, latam...) or its name")
    k.set_defaults(func=keyboard)
    c = s.add_parser("clock", help="show or set the bar's clock: 24 or 12 hours")
    c.add_argument("hours", nargs="?", choices=("24", "12"))
    c.set_defaults(func=clock)
    g = s.add_parser("screenshot", help="save a picture of the screen in Pictures/Screenshots")
    g.add_argument("--area", action="store_true",
                   help="choose a rectangle with the mouse; it also goes to the clipboard")
    g.set_defaults(func=screenshot)
    from . import theme  # the look: osyr ui theme, osyr ui accent
    theme.register(s)
    from . import welcome  # the chat's start screen: osyr ui welcome
    welcome.register(s)
    from . import display  # displays: osyr ui display ...
    display.register(s)
    if PERSON_COMMANDS and not os.environ.get("OSYR_CHAT_SESSION"):
        from . import restore  # the windows of the last session: osyr ui restore
        restore.register(s)
