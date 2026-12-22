"""osyr ui display — displays: list, on/off, resolution, scale, extend and
mirror.

The state comes from sway (swaymsg -t get_outputs, JSON). Each change is
applied at once and saved per monitor model (make, model and serial number)
in ~/.config/sway/config.d/50-osyr-displays.conf: when it is plugged in again,
sway sets it up as it was. Sway does not mirror displays: wl-mirror does, a
full-screen window on the target display that copies the source one.

`mode` takes the display's name and the resolution in either order, and
without a name it changes the only display, or the only external one; when
the name is missing or unknown, the error lists the names there are.

Sway's "success" is not trusted (22 Dec 2026: on a laptop with the radeon
driver sway said yes to a position and nothing changed): every setting goes
through outputset.change(), which looks at get_outputs again and retries once
with the other screens' power off. A setting that still did not take is not
written to the file and the command says so: SCREEN_NOT_CHANGED.
"""
import json
import os
import re
import signal
import subprocess

from .result import Result, fail

CONF = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                    "sway", "config.d", "50-osyr-displays.conf")


def env():
    e = dict(os.environ)
    e.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    if "SWAYSOCK" not in e:  # from a tty or the serial console
        d = e["XDG_RUNTIME_DIR"]
        socks = [f for f in os.listdir(d) if f.startswith("sway-ipc.")] if os.path.isdir(d) else []
        if socks:
            e["SWAYSOCK"] = os.path.join(d, socks[0])
    return e


def swaymsg(*args):
    p = subprocess.run(["swaymsg", *args], capture_output=True, text=True, timeout=10, env=env())
    return p.returncode == 0, p.stdout.strip() or p.stderr.strip()


def outputs():
    ok, out = swaymsg("-t", "get_outputs", "-r")
    if not ok:
        return None
    res = []
    for o in json.loads(out):
        mode = o.get("current_mode") or {}
        res.append({
            "name": o["name"], "id": f'{o.get("make", "")} {o.get("model", "")} {o.get("serial", "")}'.strip(),
            "description": f'{o.get("make", "")} {o.get("model", "")}'.strip(),
            "enabled": o.get("active", False), "internal": o["name"].startswith(("eDP", "LVDS", "DSI")),
            "mode": f'{mode.get("width")}x{mode.get("height")}@{round(mode.get("refresh", 0) / 1000)}Hz'
            if mode else None,
            "scale": o.get("scale"), "position": [o.get("rect", {}).get("x"), o.get("rect", {}).get("y")],
            "width": (o.get("rect") or {}).get("width"), "height": (o.get("rect") or {}).get("height"),
            "modes": sorted({f'{m["width"]}x{m["height"]}@{round(m["refresh"] / 1000)}Hz'
                             for m in o.get("modes", [])},
                            key=lambda s: [-int(x) for x in re.findall(r"\d+", s)]),
        })
    return res


def find(outs, name):
    name = (name or "").lower()
    for o in outs:
        if o["name"].lower() == name or (name and name in o["description"].lower()):
            return o
    return None


# What may go to sway and into the file it reads at every start. sway takes ';' and ',' as
# "next command", and one of its commands starts a program: only the settings this file
# builds itself pass, whatever the words on the command line were. The monitor's own name
# (maker, model, serial) comes from the monitor: one that would not stay inside its quotes
# is not written to the file (the setting then holds until the session ends).
SETTING = re.compile(r"enable|disable|mode \d+x\d+(@\d+(\.\d+)?Hz)?|scale \d+(\.\d+)?|position -?\d+ -?\d+")
OUTPUT = re.compile(r"[A-Za-z0-9_.:-]+")
MONITOR = re.compile(r"[^\x00-\x1f\x7f\"\\]+")


def remember(o, setting):
    """Saves 'setting' (e.g. 'mode 1920x1080@60Hz') for that monitor."""
    if not SETTING.fullmatch(setting) or not MONITOR.fullmatch(o["id"]):
        return
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    try:
        lines = open(CONF).read().splitlines()
    except OSError:
        lines = ["# OSYR — displays (written by 'osyr ui display'). It can be edited."]
    key = setting.split()[0]
    ident = f'output "{o["id"]}"'
    lines = [l for l in lines if not (l.startswith(ident) and l[len(ident):].split()[:1] == [key])]
    lines.append(f"{ident} {setting}")
    with open(CONF, "w") as f:
        f.write("\n".join(lines) + "\n")


NOT_CHANGED = "NOT_CHANGED"      # (apply's message when sway said yes and nothing changed)
BUSY = "SCREENS_BUSY"            # (another process of OSYR's was changing the screens: nothing was sent)


def apply(o, setting):
    """(ok, message): sway refused it (its message), or it did not take (NOT_CHANGED), or it did (remembered)."""
    return apply_many([(o, setting)])


def apply_many(pairs):
    """Several settings sent together, then checked together (one power sequence at most): (ok, message)."""
    for o, setting in pairs:
        if not SETTING.fullmatch(setting) or not OUTPUT.fullmatch(o["name"]):
            return False, "That is not a setting of a display."
    from . import outputset
    commands = [["output", o["name"], *setting.split()] for o, setting in pairs]
    got = outputset.change(commands, prefix="DISPLAY_", who="display")
    for (o, setting), c in zip(pairs, commands):
        if got.took(c):
            remember(o, setting)
    if got.word == "BUSY":
        return False, BUSY
    if got.refused:
        return False, got.refused[0][1]
    if got.word == "FAILED":
        return False, NOT_CHANGED
    return True, ""


def not_changed(names):
    r = fail("SCREEN_NOT_CHANGED", "Unplug the monitor's cable, plug it in again and then ask for the change again; if "
             "that does not help, restart the computer with the monitor connected.", {"displays": names, "saved": False},
             text="The screens did not change: sway accepted the setting, but the graphics driver did not carry it out, "
                  "even after a second try with the other screens dark for a moment. Nothing was saved.")
    r.say = ("The screens did not change, and nothing was saved. Unplug the monitor, plug it in again and ask me "
             "again; or restart with it connected.")
    return r


def failed(msg, names):
    if msg == NOT_CHANGED:
        return not_changed(names)
    if msg == BUSY:
        r = fail("SCREENS_BUSY", "Try again in a moment.", {"displays": names},
                 text="Another change of the screens is running; nothing was changed.")
        r.say = "Another change of the screens is running. Try again in a moment."
        return r
    return fail("UI_DISPLAY_FAILED", "Run: osyr ui display list", {"error": msg}, text=msg)


def no_sway():
    return fail("UI_NO_SESSION", "Run it inside the graphical session.",
                text="The graphical session (sway) is not running.")


def show(outs):
    lines = []
    for o in outs:
        state = f'{o["mode"]}  scale {o["scale"]}  at {o["position"][0]},{o["position"][1]}' \
            if o["enabled"] else "off"
        lines.append(f'{o["name"]:<10} {o["description"][:28]:<28} {state}')
    return "\n".join(lines)


RESOLUTION = re.compile(r"\d+x\d+(@\d+(\.\d+)?Hz)?", re.I)


def which(outs):
    """The display meant when none is named: the only one, or the only external one."""
    if len(outs) == 1:
        return outs[0]
    ext = [o for o in outs if not o["internal"]]
    return ext[0] if len(ext) == 1 else None


def no_display(outs, act, name, value=None):
    """Which display? The error names the ones there are and gives the whole command."""
    names = [o["name"] for o in outs]
    # on/off: no name in the example, it must not steer which screen goes dark
    example = "<name>" if act in ("on", "off") or not names else \
        next((o["name"] for o in outs if not o["internal"]), names[0])
    cmd = f"osyr ui display {act} {example}" + (f" {value}" if value else "")
    known = ", ".join(f'{o["name"]} ({o["description"]})' if o["description"] else o["name"] for o in outs)
    first = f'No display called "{name}".' if name else "Which display? Name it."
    return fail("UI_NO_DISPLAY", f"Name one of {', '.join(names)}, e.g. {cmd}",
                {"name": name, "displays": names}, text=f"{first} Displays: {known}.")


def display(args):
    outs = outputs()
    if outs is None:
        return no_sway()
    act = args.action or "list"
    if act == "list":
        return Result(True, "OK", {"displays": outs}, text=show(outs))

    if act == "mode":  # the name and the resolution in either order; the name may be left out
        words = [w for w in (args.name, args.value) if w]
        i = next((i for i, w in enumerate(words) if RESOLUTION.fullmatch(w)), None)
        res = words.pop(i).lower().replace("hz", "Hz") if i is not None else None
        args.name, args.value = (words[0] if words else None), (res or (words[1] if len(words) > 1 else None))
        o = find(outs, args.name) if args.name else which(outs)
        if o is None:
            return no_display(outs, act, args.name, res)
    else:
        o = find(outs, args.name) if args.name else None
    if act in ("on", "off", "scale") and o is None:  # extend/mirror: optional name
        return no_display(outs, act, args.name, args.value if act == "scale" else None)

    if act == "on":
        ok, msg = apply(o, "enable")
    elif act == "off":
        if sum(1 for x in outs if x["enabled"]) <= 1 and o["enabled"]:
            return fail("UI_LAST_DISPLAY", "Turn another display on first.",
                        text="That is the only display on; turning it off would leave you without screen.")
        ok, msg = apply(o, "disable")
    elif act == "mode":
        if not args.value:
            return Result(True, "OK", {"name": o["name"], "modes": o["modes"]},
                          text=f'{o["name"]} modes: ' + ", ".join(o["modes"]))
        if not RESOLUTION.fullmatch(args.value):
            # (never handed on as it came: see SETTING)
            return fail("UI_BAD_MODE", f'Use one of the modes of {o["name"]}, e.g. osyr ui display mode {o["name"]} '
                        + (o["modes"][0] if o["modes"] else "1920x1080"), {"name": o["name"], "modes": o["modes"]},
                        text=f'That is not a resolution. {o["name"]} modes: ' + ", ".join(o["modes"]))
        size, _, rate = args.value.partition("@")
        want = next((m for m in o["modes"] if m.startswith(size + "@")
                     and (not rate or m == f"{size}@{round(float(rate[:-2]))}Hz")), None)
        if want is None:
            # (sway would answer success and fall back to the screen's preferred mode: refused here, before it)
            return fail("UI_BAD_MODE", f'Use one of the modes of {o["name"]}, e.g. osyr ui display mode {o["name"]} '
                        + (o["modes"][0] if o["modes"] else "1920x1080"), {"name": o["name"], "modes": o["modes"]},
                        text=f'{o["name"]} does not offer {args.value}. Its modes: ' + ", ".join(o["modes"]))
        ok, msg = apply(o, f"mode {want}")
    elif act == "scale":
        try:
            s = float(args.value)
            assert 0.5 <= s <= 3
        except (TypeError, ValueError, AssertionError):
            return fail("UI_BAD_SCALE", "Use a scale between 0.5 and 3, e.g. 1.25")
        ok, msg = apply(o, f"scale {s:g}")
        if ok:  # the screen's own scale from now on; the accessibility zoom goes on top of it
            from . import a11y
            a11y.base_changed(o["name"], s)
    elif act == "extend":
        return extend(outs, args.value or args.name or "right")
    elif act == "mirror":
        return mirror(outs, args.name)
    else:
        return fail("UI_BAD_ACTION", "Run: osyr ui display --help")
    if not ok:
        return failed(msg, [o["name"]])
    note_layout()
    return Result(True, "OK", {"displays": outputs()}, text=show(outputs()))


def note_layout():
    """The change is remembered for this set of screens at once (osyr/screenlayout.py; its watcher would see it too)."""
    from . import screenlayout
    screenlayout.note_change()


def extend(outs, where):
    """The external display next to the built-in one (left/right/above/below), both on."""
    stop_mirror()
    main = next((o for o in outs if o["internal"]), outs[0])
    others = [o for o in outs if o is not main]
    if not others:
        return fail("UI_ONE_DISPLAY", "Plug in another display first.", text="There is only one display.")
    from . import outputset
    with outputset.busy():      # (the layout watcher saves nothing until the whole of it is done)
        off = [o for o in [main] + others if not o["enabled"]]
        if off:
            ok, msg = apply_many([(o, "enable") for o in off])
            if not ok:
                return failed(msg, [o["name"] for o in off])
        outs = outputs() or outs
        main = next(o for o in outs if o["name"] == main["name"])
        pairs = []
        for o in (x for x in outs if x["name"] != main["name"]):
            w, h = o["width"] or 1920, o["height"] or 1080
            pos = {"right": (main["width"], 0), "left": (-w, 0),
                   "above": (0, -h), "below": (0, main["height"])}.get(where, (main["width"], 0))
            pairs.append((o, f"position {pos[0]} {pos[1]}"))
        pairs.append((main, "position 0 0"))
        ok, msg = apply_many(pairs)
        if not ok:
            return failed(msg, [o["name"] for o, _ in pairs])
    note_layout()
    return Result(True, "OK", {"displays": outputs()}, text=show(outputs()))


def mirror_pidfile():
    return os.path.join(env()["XDG_RUNTIME_DIR"], "osyr-mirror.pid")


def stop_mirror():
    try:
        os.kill(int(open(mirror_pidfile()).read()), signal.SIGTERM)
    except (OSError, ValueError):
        pass
    try:
        os.unlink(mirror_pidfile())
    except FileNotFoundError:
        pass


def mirror(outs, target_name):
    """Mirrors the built-in display on the external one (or on the one given)."""
    stop_mirror()
    src = next((o for o in outs if o["internal"]), outs[0])
    dst = find(outs, target_name) if target_name else next((o for o in outs if o is not src), None)
    if dst is None or dst is src:
        return fail("UI_ONE_DISPLAY", "Plug in another display first.", text="There is no display to mirror to.")
    if not dst["enabled"]:
        ok, msg = apply(dst, "enable")
        if not ok:
            return failed(msg, [dst["name"]])
    p = subprocess.Popen(["wl-mirror", "--fullscreen-output", dst["name"], src["name"]], env=env(),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    with open(mirror_pidfile(), "w") as f:
        f.write(str(p.pid))
    return Result(True, "OK", {"source": src["name"], "target": dst["name"]},
                  "Stop it with: osyr ui display extend",
                  text=f'Mirroring {src["name"]} on {dst["name"]}.')


def register(sub):
    d = sub.add_parser("display", help="displays: list, on/off, resolution, scale, extend, mirror")
    d.add_argument("action", nargs="?",
                   choices=["list", "on", "off", "mode", "scale", "extend", "mirror"])
    d.add_argument("name", nargs="?", help="display name (e.g. HDMI-A-1) or part of its model")
    d.add_argument("value", nargs="?", help="mode (1920x1080[@60Hz]), scale (1.25) or side for extend; "
                   "for mode, the two in either order, and without a name the only external display")
    d.set_defaults(func=display)
