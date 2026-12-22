"""osyr sys keyboard — swap the Alt and Windows (Super) keys of one keyboard, kept for the person.

Some keyboards send the two keys the other way round (a Microsoft wireless keyboard did, 22 Dec 2026). The setting is
per keyboard and per person: one line `input "<identifier>" xkb_options altwin:swap_alt_win` in the person's own sway
folder (~/.config/sway/config.d/11-osyr-keyboard-swap.conf, next to the layout's 10-osyr-keyboard.conf). sway reads that
folder at login and applies a keyboard's lines again whenever that keyboard is plugged in, so nothing else runs at
those moments. Why one line is enough (read in sway 1.12's source, 22 Dec 2026, review): the line is stored with no
device yet, and when the keyboard appears input-manager.c apply_input_type_config() merges the `input type:keyboard`
block (layout, repeat) UNDER it, the line's own options on top; a later `swaymsg input type:keyboard xkb_layout ..`
(osyr ui keyboard) is merged into it by merge_type_on_existing() (it has its input_type by then); a keyboard that is
not plugged in at that moment gets the newest type block at its next plug. So the keyboard keeps its layout and repeat. No root, no helper: the file is the person's, and the only text that goes into it is an identifier
sway itself reported, checked against ID_OK (letters, digits and _ . : + @ / ( ) , - only): a device's name is chosen by
whoever made the device, and a name with a quote, a newline or a ';' would otherwise write a sway command.
A keyboard is shown by its short name (the name sway gives it, serial-looking words and addresses removed).
"""
import json
import os
import re
import subprocess

from .result import Result, fail

CONF = "11-osyr-keyboard-swap.conf"
OPTION = "altwin:swap_alt_win"
# (inside double quotes sway's parser takes ( ) and , as plain letters; a quote, a backslash, a ';' or a line break
# never get in: they would end the quotes or the command)
ID_OK = re.compile(r"[A-Za-z0-9_.:+@/(),-]{1,120}")
LINE = re.compile(r'^input "([^"\n]+)" xkb_options ' + re.escape(OPTION) + r"$")
SERIALISH = re.compile(r"^(?:[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}|[0-9A-Fa-f]{8,}|[A-Z0-9]{10,}|\d{6,})$")


def conf_path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "sway", "config.d", CONF)


def short_name(name):
    words = [w for w in str(name or "").replace("_", " ").split() if not SERIALISH.match(w)]
    return " ".join(words)[:48] or "keyboard"


def sway_inputs():
    """The keyboards sway sees: [{"identifier", "name"}], or None when there is no sway to ask. A virtual keyboard
    (identifier 0:0:...) is not one a person owns."""
    if not os.environ.get("SWAYSOCK"):
        return None
    try:
        p = subprocess.run(["swaymsg", "-t", "get_inputs", "-r"], capture_output=True, text=True, timeout=10)
        rows = json.loads(p.stdout) if p.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if not isinstance(rows, list):
        return None
    out = []
    for r in rows:
        if isinstance(r, dict) and r.get("type") == "keyboard" and isinstance(r.get("identifier"), str) \
                and not r["identifier"].startswith("0:0:"):
            out.append({"identifier": r["identifier"], "name": short_name(r.get("name"))})
    return out


def saved():
    """The identifiers with the swap on in the person's file."""
    try:
        with open(conf_path(), encoding="utf-8") as f:
            return [m.group(1) for m in (LINE.match(l.rstrip("\n")) for l in f) if m]
    except OSError:
        return []


def write(ids):
    path = conf_path()
    if not ids:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("# OSYR: keyboards whose Alt and Windows keys are swapped (osyr sys keyboard)\n")
        for i in sorted(set(ids)):
            f.write(f'input "{i}" xkb_options {OPTION}\n')
    os.replace(tmp, path)


def labelled(kbs):
    """Short names made unique: a second keyboard with the same name is 'name (2)'."""
    seen, out = {}, []
    for k in kbs:
        n = seen[k["name"]] = seen.get(k["name"], 0) + 1
        out.append(dict(k, label=k["name"] if n == 1 else f'{k["name"]} ({n})'))
    return out


def choose(kbs, what):
    """(keyboard, None) or (None, a failure). what None: the only keyboard there is."""
    if what is None:
        if len(kbs) == 1:
            return kbs[0], None
        names = ", ".join(k["label"] for k in kbs)
        return None, fail("KEYBOARD_WHICH", "Say which: osyr sys keyboard swap-alt-win on|off <keyboard>",
                          {"keyboards": [k["label"] for k in kbs]},
                          text=f"Which keyboard? {names or 'none found'}")
    w = what.strip().lower()
    for fits in (lambda k: k["label"].lower() == w, lambda k: len(w) > 1 and w in k["label"].lower()):
        found = [k for k in kbs if fits(k)]
        if len(found) == 1:
            return found[0], None
        if len(found) > 1:
            return None, fail("KEYBOARD_AMBIGUOUS", "Say more of the name.", {"keyboards": [k["label"] for k in found]},
                              text="More than one keyboard fits: " + ", ".join(k["label"] for k in found))
    return None, fail("KEYBOARD_UNKNOWN", "Run: osyr sys keyboard", {"keyboard": what[:40]},
                      text=f'No keyboard called "{what[:40]}" is connected.')


def keyboard(args):
    kbs = sway_inputs()
    if kbs is None:
        return fail("KEYBOARD_NO_DESKTOP", None, {}, text="The keyboards are listed from the desktop session.")
    kbs = labelled(kbs)
    on_ids = set(saved())
    if getattr(args, "kb_action", None) is None:
        lines = [f'  {k["label"]}  Alt and Windows swapped: {"yes" if k["identifier"] in on_ids else "no"}' for k in kbs]
        r = Result(True, "OK", {"keyboards": [{"name": k["label"], "swap_alt_win": k["identifier"] in on_ids} for k in kbs]},
                   "To swap the Alt and Windows keys of one: osyr sys keyboard swap-alt-win on <keyboard>" if kbs else None,
                   text="\n".join(["Keyboards:"] + lines) if kbs else "No keyboard found.")
        r.trace = f"keyboards={len(kbs)} swapped={sum(k['identifier'] in on_ids for k in kbs)}"
        return r
    k, err = choose(kbs, args.keyboard)
    if err:
        return err
    ident = k["identifier"]
    if not ID_OK.fullmatch(ident):
        return fail("KEYBOARD_ID_REFUSED", None, {"keyboard": k["label"]},
                    text=f'The keyboard "{k["label"]}" has a name that cannot be saved safely.')
    want = args.state == "on"
    ids = set(saved())
    (ids.add if want else ids.discard)(ident)
    try:
        write(sorted(ids))
    except OSError as e:
        return fail("KEYBOARD_NOT_SAVED", None, {"error": e.strerror or type(e).__name__},
                    text="Could not save it: " + (e.strerror or type(e).__name__))
    # (now, not only from the next login: sway takes the same line; the identifier was checked above)
    rc = subprocess.run(["swaymsg", "input", f'"{ident}"', "xkb_options", OPTION if want else '""'],
                        capture_output=True).returncode
    r = Result(True, "OK", {"keyboard": k["label"], "swap_alt_win": want, "applied": rc == 0},
               text=f'{k["label"]}: Alt and Windows keys {"swapped" if want else "back as they were"}.'
                    + ("" if rc == 0 else " (from the next login)"))
    r.trace = f"swap={'on' if want else 'off'} applied={str(rc == 0).lower()}"
    return r


def register(s):
    p = s.add_parser("keyboard", help="list the keyboards; swap the Alt and Windows keys of one (it sends them the wrong way round)")
    a = p.add_subparsers(dest="kb_action")
    w = a.add_parser("swap-alt-win", help="swap the Alt and Windows keys of a keyboard, kept for you")
    w.add_argument("state", choices=["on", "off"])
    w.add_argument("keyboard", nargs="?", help="its short name from the list (not needed with only one)")
    p.set_defaults(func=keyboard)
    w.set_defaults(func=keyboard)
