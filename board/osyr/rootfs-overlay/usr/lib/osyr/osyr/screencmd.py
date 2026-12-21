"""osyr screen list|on|off|move — the person (and, by voice, the assistant) says which screen, in plain words.

    osyr screen list                 the screens connected: a short name, on or off, size, which desktops are on each
    osyr screen off WHICH            turn a screen off (never the last one that is on)
    osyr screen on WHICH             turn a screen on (and see that it really came on)
    osyr screen move DESKTOP WHICH   a desktop (workspace number or name, or `all`) to that screen

WHICH is "laptop" (the internal screen: eDP, LVDS or DSI, as screenlayout.INTERNAL), "monitor", "monitor 2"... (the
others, in the order of their connectors' names), or sway's own name (HDMI-A-1). These are reversible and never leave
the desktop without a screen, so the assistant runs them without a question (decided 21 Dec 2026).

A change made here is the person's choice, not a hot-plug: it does not change the set of connected screens (an
output that is off is still listed by sway), so screenlayout's watcher saves it like any change (and `note_change()`
saves it at once, as `osyr ui display` does). It is runtime only (`output NAME enable|disable`): nothing is written
to the config file `osyr ui display` writes, so a screen turned off here comes back with the next login unless the
remembered layout says otherwise.

Hot-plug failure (seen 21 Dec 2026 on a laptop of 2014 whose graphics driver has no atomic modesetting: radeon): a monitor plugged in with the session open stays
connected but inactive; sway's log says `drmModePageFlip failed: Device or resource busy` / `Backend commit failed`,
and every later `output NAME enable` fails the same. What worked by hand: the other screens' power off, one second,
enable, two seconds, their power on. `bring_on()` does that, once, only when the plain `enable` did not make the
screen active, with the power always sent back on in a `finally`; it never touches `enable`/`disable` of the other
screens, so it cannot leave the desktop without a screen that is lit. The watcher uses it once for each appearance of a
screen (screenlayout.Watcher.hotplug). If it does not work the result says so (SCREEN_NOT_ON), never "done".

Log (tools.log, tool `screen output`; connector names and counts only, never a serial number): OFF, ON, ON_RETRY (the
plain enable did not work: the power sequence starts), ON_RECOVERED, ON_FAILED, LAST_ON, MOVE_FAILED, POWER_BACK_FAILED, MOVED, and
the watcher's HOTPLUG_ON_RETRY, HOTPLUG_ON_RECOVERED, HOTPLUG_ON_FAILED.
"""
import re
import time

from . import screenlayout as sl
from . import trace
from .result import Result, fail

TOOL = "screen output"
SLEEP = time.sleep          # (the tests do not wait the seconds of the power sequence)
PATIENCE = 1.5              # seconds sway is given to show a command's effect (it carries it out a moment later)
POWER_OFF_WAIT = 1.0
ENABLE_WAIT = 2.0
DESKTOP = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,31}")      # what goes into a sway command: no spaces, no ; or ,
LAPTOP_WORDS = ("laptop", "internal", "built in", "builtin", "laptop screen", "laptop display")
MONITOR_WORDS = ("monitor", "external", "external monitor", "external screen", "external display")


def log(event, code, detail=None):
    trace.record(TOOL, event, code, None, detail)


# --- the names ---------------------------------------------------------------------------------------

def short_names(screens):
    """{sway name: what the person says}: "laptop" for the first internal screen, then "monitor", "monitor 2"...
    for the others in the order of their connectors' names."""
    inner = [s for s in screens if s["name"].startswith(sl.INTERNAL)][:1]
    names = {s["name"]: "laptop" for s in inner}
    rest = sorted((s for s in screens if s not in inner), key=lambda s: s["name"])
    for i, s in enumerate(rest, 1):
        names[s["name"]] = "monitor" if i == 1 else f"monitor {i}"
    return names


def resolve(which, screens, names):
    """The screen meant by WHICH, or None. Sway's name in any case; otherwise the short name (a few synonyms)."""
    word = " ".join(str(which or "").split())
    for s in screens:
        if s["name"].lower() == word.lower():
            return s
    w = re.sub(r"^(the|my) ", "", word.lower().replace("-", " ").replace("_", " "))
    w = " ".join(w.split())
    if w in LAPTOP_WORDS:
        w = "laptop"
    m = re.fullmatch(r"(?:" + "|".join(MONITOR_WORDS) + r")\s*(\d*)", w)
    if m:
        w = "monitor" if m.group(1) in ("", "1") else f"monitor {m.group(1)}"
    for s in screens:
        if names.get(s["name"]) == w:
            return s
    return None


def unknown(which, screens, names):
    said = ", ".join(f'"{names[s["name"]]}"' for s in screens)
    return fail("SCREEN_UNKNOWN", f"Say one of {said}, or the connector's name (osyr screen list).",
                {"which": str(which)[:40], "screens": [names[s["name"]] for s in screens]},
                text=f'There is no screen called "{str(which)[:40]}". The screens are: {said}.')


def say_list(items):
    items = [str(i) for i in items]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def desktops_on(name, workspaces):
    return sorted((w["name"] for w in workspaces if w["output"] == name), key=lambda n: (len(n), n))


def size_of(s):
    return f"{s['mode'][0]}x{s['mode'][1]}" if s["enabled"] and s["mode"] and s["mode"][0] else None


def the(short):
    return "the laptop" if short == "laptop" else f"the {short}"


# --- sway --------------------------------------------------------------------------------------------

def is_on(name):
    now = sl.screens_now()
    return any(s["name"] == name and s["enabled"] for s in (now or []))


def wait_for(name, want, patience=PATIENCE, step=0.1):
    """True when the screen is (want) on or off, looking until the patience is over."""
    end = time.monotonic() + patience
    while True:
        if is_on(name) == want:
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(step)


def bring_on(name, prefix=""):
    """Makes the screen `name` active. "DIRECT" if a plain enable did it, "RECOVERED" if the power sequence did,
    "FAILED" if the screen is still not active (each time sway is looked at again). One enable and at most one
    sequence: it never loops. The other screens' power is sent back on whatever happens."""
    sl.sway("output", name, "enable")
    if wait_for(name, True):
        return "DIRECT"
    others = [s["name"] for s in (sl.screens_now() or []) if s["enabled"] and s["name"] != name]
    log("ok", prefix + "ON_RETRY", f"{len(others)} other screens' power off, enable, power on")
    try:
        for o in others:
            sl.sway("output", o, "power", "off")
        SLEEP(POWER_OFF_WAIT)
        sl.sway("output", name, "enable")
        SLEEP(ENABLE_WAIT)
    finally:
        for o in others:
            ok, _ = sl.sway("output", o, "power", "on")
            if not ok:
                sl.sway("output", o, "power", "on")
                log("fail", "POWER_BACK_FAILED", "a screen's power on was refused")
    if wait_for(name, True):
        log("ok", prefix + "ON_RECOVERED", name)
        return "RECOVERED"
    log("fail", prefix + "ON_FAILED", name)
    return "FAILED"


# --- the commands ------------------------------------------------------------------------------------

def need(args):
    """(screens, names) or a Result when there is no sway."""
    screens = sl.screens_now()
    if not screens:
        return sl.no_session()
    return screens, short_names(screens)


def listing(args=None):
    got = need(args)
    if isinstance(got, Result):
        return got
    screens, names = got
    ws = sl.workspaces_now()
    rows, lines, parts = [], [], []
    for s in screens:
        short = names[s["name"]]
        desks = desktops_on(s["name"], ws) if s["enabled"] else []
        size = size_of(s)
        rows.append({"name": short, "output": s["name"], "label": s["label"], "on": s["enabled"], "size": size,
                     "desktops": desks})
        label = s["label"] if s["label"] != s["name"] else ""
        lines.append(f'{short} ({s["name"]}{", " + label if label else ""}): '
                     + (f'on, {size or "on"}' + (f'; desktops {", ".join(desks)}' if desks else "; no desktop")
                        if s["enabled"] else "off"))
        parts.append(f'{the(short)} is ' + ("on" + (f', with desktop{"s" if len(desks) > 1 else ""} {say_list(desks)}'
                                                   if desks else "") if s["enabled"] else "off"))
    r = Result(True, "OK", {"screens": rows}, text="\n".join(lines))
    r.say = (f"You have {len(screens)} screens. " if len(screens) > 1 else "You have one screen. ") + "; ".join(parts) + "."
    return r


def which_of(args):
    w = args.which
    return w if isinstance(w, str) else " ".join(w)


def pick(args):
    """(screens, names, screen) or a Result."""
    got = need(args)
    if isinstance(got, Result):
        return got
    screens, names = got
    which = which_of(args)
    s = resolve(which, screens, names)
    if s is None:
        return unknown(which, screens, names)
    return screens, names, s


def turn_off(args):
    got = pick(args)
    if isinstance(got, Result):
        return got
    screens, names, s = got
    short = names[s["name"]]
    if not s["enabled"]:
        r = Result(True, "OK", {"screen": short, "changed": False}, text=f"{the(short).capitalize()} was already off.")
        r.say = f"{the(short).capitalize()} was already off."
        return r
    if sum(1 for x in screens if x["enabled"]) <= 1:
        r = fail("SCREEN_LAST_ON", "Turn another screen on first (osyr screen on <screen>).",
                 {"screen": short}, text=f"{the(short).capitalize()} is the only screen that is on: turning it off would leave "
                 "you with no screen. Nothing was changed.")
        r.say = f"I can't: {the(short)} is the only screen that is on."
        log("fail", "LAST_ON", short)
        return r
    ok, msg = sl.sway("output", s["name"], "disable")
    if not ok:
        return fail("SCREEN_COMMAND_FAILED", "Run: osyr screen list", {"error": str(msg)[:80]},
                    text=f"Sway did not turn {the(short)} off.")
    wait_for(s["name"], False)
    sl.one_on(None, False)          # (never all off, whatever happened)
    if is_on(s["name"]):
        r = fail("SCREEN_NOT_OFF", "Run: osyr screen list", {"screen": short},
                 text=f"{the(short).capitalize()} is still on.")
        r.say = f"{the(short).capitalize()} did not turn off."
        return r
    sl.note_change()
    log("ok", "OFF", short)
    r = Result(True, "OK", {"screen": short, "changed": True}, "Bring it back with: osyr screen on " + short,
               text=f"Turned {the(short)} off.")
    r.say = f"Done, {the(short)} is off."
    return r


def turn_on(args):
    got = pick(args)
    if isinstance(got, Result):
        return got
    screens, names, s = got
    short = names[s["name"]]
    if s["enabled"]:
        r = Result(True, "OK", {"screen": short, "changed": False}, text=f"{the(short).capitalize()} was already on.")
        r.say = f"{the(short).capitalize()} was already on."
        return r
    how = bring_on(s["name"])
    if how == "FAILED":
        r = fail("SCREEN_NOT_ON", "Unplug the monitor's cable and plug it in again; if that does not help, restart the "
                 "computer with the monitor connected.", {"screen": short},
                 text=f"{the(short).capitalize()} did not come on, even after trying the way that worked on other computers.")
        r.say = f"{the(short).capitalize()} did not come on. Restart the computer with it connected."
        return r
    sl.note_change()
    log("ok", "ON", f"{short} {how.lower()}")
    r = Result(True, "OK", {"screen": short, "changed": True, "recovered": how == "RECOVERED"},
               text=f"Turned {the(short)} on." + (" (It needed a second try.)" if how == "RECOVERED" else ""))
    r.say = f"Done, {the(short)} is on."
    return r


def move(args):
    got = need(args)
    if isinstance(got, Result):
        return got
    screens, names = got
    which = which_of(args)
    s = resolve(which, screens, names)
    if s is None:
        return unknown(which, screens, names)
    short = names[s["name"]]
    if not s["enabled"]:
        r = fail("SCREEN_TARGET_OFF", f"Turn it on first: osyr screen on {short}", {"screen": short},
                 text=f"{the(short).capitalize()} is off. Nothing was moved.")
        r.say = f"{the(short).capitalize()} is off. Turn it on first."
        return r
    ws = sl.workspaces_now()
    want = str(args.desktop).strip()
    if want.lower() == "all":
        todo = [w["name"] for w in ws if DESKTOP.fullmatch(w["name"])]
    elif DESKTOP.fullmatch(want):
        if not any(w["name"] == want for w in ws):
            r = fail("SCREEN_NO_DESKTOP", "See them with: osyr screen list", {"desktop": want},
                     text=f"There is no desktop {want} open. Nothing was moved.")
            r.say = f"There is no desktop {want} open."
            return r
        todo = [want]
    else:
        return fail("SCREEN_BAD_DESKTOP", "Say the desktop's number or name, or all.", {"desktop": want[:20]},
                    text="That is not a desktop's number or name.")
    here = {w["name"]: w["output"] for w in ws}
    focused = next((w["name"] for w in ws if w.get("focused")), None)
    moving = [n for n in todo if here.get(n) != s["name"]]
    for n in moving:
        sl.sway("workspace", n, "output", s["name"])        # (it opens there from now on, too)
        sl.sway("workspace", "--no-auto-back-and-forth", n)
        sl.sway("move", "workspace", "to", "output", s["name"])
    if moving and focused and DESKTOP.fullmatch(focused):
        sl.sway("workspace", "--no-auto-back-and-forth", focused)
    time.sleep(0.05)
    now = {w["name"]: w["output"] for w in sl.workspaces_now()}
    moved = [n for n in moving if now.get(n) == s["name"]]
    if len(moved) < len(moving):
        r = fail("SCREEN_MOVE_FAILED", "Run: osyr screen list", {"moved": moved, "failed": [n for n in moving if n not in moved]},
                 text=f'Could not move desktop{"s" if len(moving) - len(moved) > 1 else ""} '
                 f'{", ".join(n for n in moving if n not in moved)} to {the(short)}.')
        r.say = "I could not move all of them."
        log("fail", "MOVE_FAILED", f"{len(moved)} of {len(moving)}")
        return r
    sl.note_change()
    if not moving:
        txt = f"Already on {the(short)}."
        r = Result(True, "OK", {"screen": short, "moved": []}, text=txt)
        r.say = txt
        return r
    log("ok", "MOVED", f"{len(moved)} desktops")
    plural = "s" if len(moved) > 1 else ""
    r = Result(True, "OK", {"screen": short, "moved": moved},
               text=f'Moved desktop{plural} {", ".join(moved)} to {the(short)}.')
    r.say = f'Moved desktop{plural} {say_list(moved)} to {the(short)}.'
    return r


def register(parent):
    parent.add_parser("list", help="the screens connected: name, on or off, size, desktops").set_defaults(func=listing)
    for word, fn, h in (("off", turn_off, "turn a screen off (never the last one on): laptop, monitor, monitor 2 or sway's name"),
                        ("on", turn_on, "turn a screen on: laptop, monitor, monitor 2 or sway's name")):
        p = parent.add_parser(word, help=h)
        p.add_argument("which", nargs="+", metavar="WHICH", help="laptop, monitor, monitor 2 or sway's name (HDMI-A-1)")
        p.set_defaults(func=fn)
    p = parent.add_parser("move", help="move a desktop (number or name, or all) to a screen")
    p.add_argument("desktop", metavar="DESKTOP", help="the desktop's number or name, or all")
    p.add_argument("which", nargs="+", metavar="WHICH", help="laptop, monitor, monitor 2 or sway's name (HDMI-A-1)")
    p.set_defaults(func=move)
