#!/usr/bin/env python3
"""OSYR — what 'osyr ui display' hands to sway and writes into sway's settings (osyr/display.py).

Usage: tests/display_cases.py     prints the cases that fail; exit code 1 if any.
sway takes ';' and ',' as "next command" and has a command that starts a program, and the
file is read at every start of the session: only settings the command builds itself may
reach either. Nothing is run: swaymsg is replaced by a recorder, in a temporary home.
"""
import json
import os
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import types

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-display-"))
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
import re  # noqa: E402
from osyr import display, outputset  # noqa: E402

FAILED = []
TOTAL = 0
sent = []
SERIAL = ["H4ZN800123"]
FROZEN = [False]        # sway answers success and changes nothing (the radeon laptop's fault, 22 Dec 2026)
STATE = {}


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def fresh_state():
    mode = {"width": 1920, "height": 1080, "refresh": 60000}
    STATE["outs"] = [
        {"name": "eDP-1", "make": "BOE", "model": "0x07C9", "serial": "0", "active": True, "current_mode": dict(mode),
         "scale": 1.0, "rect": {"x": 0, "y": 0, "width": 1920, "height": 1080}, "modes": [mode]},
        {"name": "HDMI-A-1", "make": "Dell", "model": "U2415", "serial": SERIAL[0], "active": True,
         "current_mode": dict(mode), "scale": 1.0, "rect": {"x": 1920, "y": 0, "width": 1920, "height": 1080},
         "modes": [mode, {"width": 1600, "height": 900, "refresh": 60000}]}]


def swaymsg(*args):
    if args[:2] == ("-t", "get_outputs"):
        for o in STATE["outs"]:
            o["serial"] = SERIAL[0] if o["name"] == "HDMI-A-1" else o["serial"]
        return True, json.dumps(STATE["outs"])
    if args[:2] == ("-t", "get_workspaces"):     # (read by osyr/screenlayout.py after a change: not a command)
        return True, "[]"
    sent.append(list(args))
    if args[0] == "output" and not FROZEN[0] and args[2] != "power":   # what sway does with it (enough for the check)
        o = next(x for x in STATE["outs"] if x["name"] == args[1])
        w = list(args[2:])
        if w[0] == "mode":      # sway: the closest refresh of that size, else the preferred mode (first), success
            m = re.fullmatch(r"(\d+)x(\d+)(?:@([\d.]+)Hz)?", w[1])
            same = [x for x in o["modes"] if (x["width"], x["height"]) == (int(m[1]), int(m[2]))]
            r = round(float(m[3]) * 1000) if m[3] else None
            pick = (min(same, key=lambda x: abs(x["refresh"] - r)) if r else same[0]) if same else o["modes"][0]
            o["current_mode"] = dict(pick)
        elif w[0] == "scale":
            o["scale"] = float(w[1])
        elif w[0] == "position":
            o["rect"].update(x=int(w[1]), y=int(w[2]))
        elif w[0] in ("enable", "disable"):
            o["active"] = w[0] == "enable"
    return True, ""


def run(action, name=None, value=None):
    sent.clear()
    fresh_state()
    return display.display(types.SimpleNamespace(action=action, name=name, value=value))


def saved():
    try:
        return open(display.CONF).read()
    except OSError:
        return ""


def main():
    display.swaymsg = swaymsg
    display.stop_mirror = lambda: None
    outputset.SLEEP = lambda s: None
    fresh_state()
    # the ordinary uses, the words in either order
    r = run("mode", "HDMI-A-1", "1600x900")
    check("mode", r.ok and sent == [["output", "HDMI-A-1", "mode", "1600x900@60Hz"]]
          and 'output "Dell U2415 H4ZN800123" mode 1600x900@60Hz\n' in saved(), f"{r.code} {sent} {saved()!r}")
    r = run("mode", "1920x1080@60hz", "HDMI-A-1")
    check("mode-either-order", r.ok and sent == [["output", "HDMI-A-1", "mode", "1920x1080@60Hz"]], f"{r.code} {sent}")
    r = run("scale", "eDP-1", "1.25")
    check("scale", r.ok and sent == [["output", "eDP-1", "scale", "1.25"]], f"{r.code} {sent}")
    r = run("extend", "left")
    check("extend", r.ok and ["output", "HDMI-A-1", "position", "-1920", "0"] in sent, f"{r.code} {sent}")
    # a value that is not a resolution is not handed on, and nothing of it reaches the file
    before = saved()
    for value in ("1920x1080@60Hz;exec x", "1920x1080,exec x", "x;exec y", "1920x1080@60Hz\nexec x", "1920x1080 exec",
                  "1920x1080@6.0.0Hz", "--help"):
        r = run("mode", "HDMI-A-1", value)
        check(f"mode {value!r}", not r.ok and r.code == "UI_BAD_MODE" and not sent and saved() == before
              and "exec" not in (r.text or "") + (r.hint or ""), f"{r.code} {sent}")
        r = run("mode", value, "HDMI-A-1")
        check(f"mode {value!r} first", not r.ok and not sent and saved() == before, f"{r.code} {sent}")
    r = run("scale", "eDP-1", "1.25;exec x")
    check("scale-not-a-number", not r.ok and r.code == "UI_BAD_SCALE" and not sent, f"{r.code} {sent}")
    # (and whatever the caller, the one place that talks to sway refuses what it did not build)
    o = display.outputs()[1]
    sent.clear()
    ok, _ = display.apply(o, "mode 1x1;exec y")
    check("apply-refuses", ok is False and not sent and saved() == before, f"{ok} {sent}")
    ok, _ = display.apply({**o, "name": "HDMI-A-1;exec y"}, "enable")
    check("apply-refuses-name", ok is False and not sent, f"{ok} {sent}")
    # a monitor whose own name would not stay inside its quotes: applied, not written to the file
    SERIAL[0] = 'A";exec z"'
    r = run("mode", "HDMI-A-1", "1600x900")
    check("monitor-name-not-saved", r.ok and sent == [["output", "HDMI-A-1", "mode", "1600x900@60Hz"]]
          and saved() == before, f"{r.code} {sent} {saved()!r}")
    SERIAL[0] = "H4ZN800123"
    # sway says yes and nothing changes (22 Dec 2026): the command says so, nothing is written to the file
    before = saved()
    FROZEN[0] = True
    r = run("mode", "HDMI-A-1", "1600x900")
    check("frozen-mode-not-changed", not r.ok and r.code == "SCREEN_NOT_CHANGED" and r.hint and saved() == before
          and ["output", "eDP-1", "power", "off"] in sent and sent[-1] == ["output", "eDP-1", "power", "on"],
          f"{r.code} {sent}")
    r = run("extend", "left")
    check("frozen-extend-not-changed", not r.ok and r.code == "SCREEN_NOT_CHANGED" and saved() == before
          and sum(1 for c in sent if c[2:3] == ["power"] and c[3] == "off") == 1, f"{r.code} {sent}")
    check("frozen-says-nothing-saved", "saved" in r.say.lower() and "again" in r.hint, f"{r.say} {r.hint}")
    FROZEN[0] = False
    # a mode the screen does not offer: refused before sway, which would answer success with its preferred mode
    # (a working machine would have been told SCREEN_NOT_CHANGED)
    for value in ("1280x1024", "1600x900@75Hz"):
        r = run("mode", "HDMI-A-1", value)
        check(f"mode-not-offered-{value}", not r.ok and r.code == "UI_BAD_MODE" and not sent and "1600x900@60Hz" in r.text,
              f"{r.code} {sent}")
    r = run("mode", "HDMI-A-1", "1600x900@60.000Hz")
    check("mode-offered-precise", r.ok and sent == [["output", "HDMI-A-1", "mode", "1600x900@60Hz"]], f"{r.code} {sent}")
    print(f"{TOTAL - len(FAILED)}/{TOTAL} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
