"""osyr app type / osyr app key — the keyboard of an open program (step 1 of program control).

The assistant can type text into a program's window and press key combinations (Ctrl+S,
Enter, Tab...), through wtype (the virtual keyboard of Wayland). Nothing else: no mouse
and no view of the window. Every call asks the person first, showing what will be typed
and where; the window is focused and checked before a single key goes out.

What it does NOT know: whether the window asks for a password (it only looks at the
title), or what the window shows after the keys.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time

from . import app as apps
from . import yesno
from .result import Result, fail

MAX_TEXT = 4000        # characters per call
DELAY_MS = 10          # between characters: unmeasured; a toolkit that drops characters needs more
LOOK_SECONDS = 1.0     # the person sees the result before the screen goes back to the assistant
SHOWN = 80             # characters of the text shown in the question
MODS = ("ctrl", "alt", "shift")  # never super (the session's keys), and never ctrl+alt (Ctrl+Alt+F1, Ctrl+Alt+Del)
SUPER = ("super", "win", "logo", "meta", "mod4", "cmd")
NAMED = {"enter": "Return", "return": "Return", "tab": "Tab", "escape": "Escape", "esc": "Escape",
         "backspace": "BackSpace", "delete": "Delete", "del": "Delete", "home": "Home", "end": "End",
         "pageup": "Page_Up", "pagedown": "Page_Down", "up": "Up", "down": "Down", "left": "Left",
         "right": "Right", "space": "space", **{f"f{i}": f"F{i}" for i in range(1, 13)}}
ALLOWED = ("letters, digits, f1-f12, enter, tab, escape, backspace, delete, home, end, pageup, pagedown, "
           "up, down, left, right, space; with ctrl, alt or shift (not both ctrl and alt)")
# Typing into a terminal would run commands without the assistant's shell checks
TERMINAL = re.compile(r"foot|xterm|kitty|alacritty|konsole|terminal|tilix|rxvt|wezterm|^st$|sakura|terminology", re.I)
# A window that asks for a secret: only its title can tell, and most do not say it
SECRET = re.compile(r"password|passphrase|contraseñ|authenticat|autentic|sign in|log ?in|iniciar sesi|credential"
                    r"|unlock|\bpin\b", re.I)


def parse_keys(combo):
    """'ctrl+s' -> (['ctrl'], 's'). ValueError with the reason if it is not allowed."""
    parts = [p.strip() for p in combo.strip().lower().split("+")]
    if not combo.strip() or "" in parts:
        raise ValueError(f"{combo!r} is not a key combination (write ctrl+s, enter, tab...)")
    *mods, key = parts
    for m in mods:
        if m in SUPER:
            raise ValueError("Super keys act on the session, not on the program")
        if m not in MODS:
            raise ValueError(f"unknown modifier {m!r}")
    if len(set(mods)) != len(mods):
        raise ValueError("a modifier is repeated")
    if "ctrl" in mods and "alt" in mods:
        raise ValueError("ctrl+alt combinations act on the session")
    if key in MODS or key in SUPER:
        raise ValueError("a modifier alone is not a key")
    if len(key) == 1 and key.isascii() and key.isalnum():
        return mods, key
    if key in NAMED:
        return mods, NAMED[key]
    raise ValueError(f"key {key!r} is not allowed")


def keys_args(combos):
    """The wtype arguments for each combination, in order."""
    out = []
    for i, c in enumerate(combos):
        mods, key = parse_keys(c)
        if i:
            out += ["-s", "80"]
        for m in mods:
            out += ["-M", m]
        out += ["-k", key]
        for m in reversed(mods):
            out += ["-m", m]
    return out


def say_keys(combos):
    return " ".join("+".join(p.capitalize() if len(p) > 1 else p.upper() for p in c.lower().split("+")) for c in combos)


def short(text):
    t = text.replace("\n", "↵").replace("\t", "⇥")
    return t if len(t) <= SHOWN else t[:SHOWN] + "…"


def focused_id():
    try:
        tree = json.loads(apps.sway("-t", "get_tree") or "")
    except ValueError:
        return None
    stack = [tree]
    while stack:
        n = stack.pop()
        if n.get("focused") and n.get("pid"):
            return n["id"]
        stack += n.get("nodes", []) + n.get("floating_nodes", [])
    return None


def focus(con):
    """Focuses the window (the screen goes to its workspace) and waits until sway says it has the focus."""
    apps.sway(f"[con_id={con}]", "focus")
    for _ in range(10):
        if focused_id() == con:
            return True
        time.sleep(0.1)
    return False


def pick(wins):
    """The window of the application that takes the keys: the one with the focus; else its newest
    dialog (a "Save as" box sits over the main window, which takes no keys meanwhile); else the first."""
    dialogs = sorted((w for w in wins if w.get("floating")), key=lambda w: w.get("id") or 0)
    return next((w for w in wins if w.get("focused")), dialogs[-1] if dialogs else wins[0])


# A browser's window: its title is the page's own, which a page may set to anything, a password the vault filled
# included (docs/OTHER-BROWSER-PHASE-B.md 11.5): never given to the assistant from here
ASK_APP_ID = "osyr-ask"   # the floating prompt's window (docs/VOICE-ANYWHERE.md 8)
# (falken-browser: a window of the old browser left running across a code update still has a page-controlled title;
# kept for one version, 30 Dec 2026 review)
BROWSER_WINDOW = re.compile(r"(osyr-browser|osyr-other-browser|firefox|firefox-esr|org\.mozilla\.firefox|falken-browser(\..*)?)",
                            re.IGNORECASE)


def told_title(app, win):
    """The window's title as the assistant may be told it: "" for a browser's window (the other browser's)."""
    if app.get("id") == apps.OTHER_BROWSER_ID or BROWSER_WINDOW.fullmatch(str(win.get("app_id") or "")) \
            or BROWSER_WINDOW.fullmatch(str((win.get("window_properties") or {}).get("class") or "")):
        return ""
    return win.get("name") or ""


def after(app, win, before_ids):
    """What the keys left behind, read after them: the window's title now, and the title of a
    window of the application that was not there before (a dialog the keys opened), or None."""
    wins = apps.window_nodes(app)
    now = next((told_title(app, w) for w in wins if w.get("id") == win["id"]), None)
    new = [w for w in wins if w.get("id") not in before_ids]
    return now, ((told_title(app, pick(new)) or "a window with no title") if new else None)


def target(args):
    """(application, window, None) or (None, None, the failure)."""
    app, several = apps.find(args.app)
    if not app:
        return None, None, apps.not_found(args.app, several)
    if not os.environ.get("WAYLAND_DISPLAY") or not os.environ.get("SWAYSOCK"):
        return None, None, fail("APP_NO_SESSION", "Programs are driven from the graphical session.")
    wins = apps.window_nodes(app, with_own=True)   # (an own window is refused below, by its name, not "not open")
    if not wins:
        return None, None, fail("APP_NOT_RUNNING", f"It has no window. Open it first: osyr app run {app['id']}",
                                {"id": app["id"]}, text=f"{app['name']} is not open.")
    win = pick(wins)
    title = win.get("name") or ""
    if app.get("terminal") or TERMINAL.search(app["id"]) or TERMINAL.search(win.get("app_id") or ""):
        return None, None, fail("TYPE_REFUSED", "Terminals are not driven by keyboard: they would run commands "
                                "without the shell's checks. Use the shell tool.", {"id": app["id"]})
    if (app["id"].lower().startswith("falken-") or app["id"].lower() == ASK_APP_ID
            or any((w.get("app_id") or "").lower().startswith("falken-") or (w.get("app_id") or "").lower() == ASK_APP_ID
                   for w in wins)):
        # (that window is where the person reads what an application will change and says yes; the floating prompt,
        # app id osyr-ask, is where they answer too: never typed into by the assistant)
        return None, None, fail("TYPE_REFUSED", "Windows of Falken applications are not driven by keyboard: the "
                                "user answers there. Tell the user to do it in that window.", {"id": app["id"]})
    if app["id"] == apps.OTHER_BROWSER_ID or any(
            BROWSER_WINDOW.fullmatch(str(w.get("app_id") or ""))
            or BROWSER_WINDOW.fullmatch(str((w.get("window_properties") or {}).get("class") or "")) for w in wins):
        # (keys typed into a browser where the person is signed in would bypass the browser tools' rules)
        return None, None, fail("TYPE_REFUSED", "Browser windows are not driven by keyboard: use the browser tools "
                                "(browser.open, browser.read, browser.fill, browser.press).", {"id": app["id"]})
    if vault_prompt_up():
        return None, None, fail("TYPE_REFUSED", VAULT_UP + " Wait for the user.", {"id": app["id"]})
    if SECRET.search(title):
        return None, None, fail("TYPE_REFUSED", "The window looks like it asks for a password or a login "
                                "(by its title). Tell the user to type it themselves.",
                                {"id": app["id"], "title": told_title(app, win)})
    return app, win, None


def confirmed(args, token, question):
    """None if the person said yes; otherwise the Result to give back."""
    if args.confirm == token:
        return None
    if not args.json and sys.stdin.isatty() and args.confirm is None:
        print(question)
        if yesno.yes(yesno.typed("Continue? [y/N] ")):
            return None
        return fail("CANCELLED", text="Nothing was typed.")
    return Result(False, "CONFIRM_REQUIRED", {}, question, confirm=token, text=question)


def vault_prompt_up():
    """The password vault's window is on the screen (docs/PASSWORDS-PLAN.md): it takes the keyboard, so no key is
    sent while it is there, whatever window was meant."""
    base = os.environ.get("XDG_RUNTIME_DIR")
    return bool(base) and os.path.lexists(os.path.join(base, "osyr", "passwords", "prompt.up"))


VAULT_UP = "The password vault is asking the user something in its own window: nothing is typed while it is there."


def wtype(wargs):
    """None if it worked, else what went wrong."""
    if vault_prompt_up():
        return VAULT_UP
    # wtype decodes its arguments with the locale and fails on an accent outside UTF-8. A session
    # without a UTF-8 locale (a serial console, ssh) gets one the image has (C.UTF-8 was not enough
    # in the VM on 4 Dec: "Failed to deencode input argv").
    env = dict(os.environ)
    cur = env.get("LC_ALL") or env.get("LC_CTYPE") or env.get("LANG") or ""
    if "utf" not in cur.lower() or cur.upper().startswith("C."):
        env["LC_ALL"] = "en_US.UTF-8"
    try:
        p = subprocess.run(["wtype", *wargs], capture_output=True, text=True, timeout=120, env=env,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)
    return None if p.returncode == 0 else (p.stderr.strip() or f"wtype exit {p.returncode}")


def act(args, what, wargs, secret, done, hint_of):
    """Asks, focuses, checks, sends, and gives the screen back to where the person was.
    what: 'Type 5 characters into {name}: «...»'; done: (text for people, data)."""
    app, win, bad = target(args)
    if bad:
        return bad
    ws = win.get("ws")
    title = told_title(app, win)
    question = what.format(name=app["name"]) + f" ({'workspace ' + str(ws) if ws else 'its window'}" \
        + (f", «{title}»)" if title else ")")
    token = hashlib.sha1(f"{app['id']}\0{secret}".encode()).hexdigest()[:12]
    ask = confirmed(args, token, question)
    if ask:
        return ask
    before = focused_id()  # where the person was: the assistant, which asks the next question
    if not focus(win["id"]):
        if before:
            apps.sway(f"[con_id={before}]", "focus")
        return fail("APP_NOT_FOCUSED", f"The window did not take the focus, so nothing was typed. Try once more; "
                    f"if it fails again, tell the user to click on {app['name']}.", {"id": app["id"]})
    seen = {w.get("id") for w in apps.window_nodes(app)}
    if focused_id() != win["id"]:  # (another window took the focus meanwhile: the keys would go there)
        if before:
            apps.sway(f"[con_id={before}]", "focus")
        return fail("APP_NOT_FOCUSED", "Another window took the focus, so nothing was typed.", {"id": app["id"]})
    err = wtype(wargs)
    time.sleep(LOOK_SECONDS)
    if before and before != win["id"]:
        apps.sway(f"[con_id={before}]", "focus")
    if err:
        return fail("TYPE_FAILED", "Typing failed; tell the user.", {"id": app["id"], "error": err[:200]})
    # The title is read again: the one from before the keys says nothing about what they did
    now, opened = after(app, win, seen)
    data = {"id": app["id"], "title": now if now is not None else "", **done[1]}
    if now is None:
        data["closed"] = True     # the window the keys went to is gone (a dialog that was accepted)
    if opened:
        data["opened"] = opened
    if ws:
        data["workspace"] = ws
    hint = hint_of(ws)
    if opened:
        hint = f"A window of {app['name']} opened: «{opened}». The next keys go to it. " + (hint or "")
    return Result(data=data, text=done[0].format(name=app["name"]), hint=hint.strip() or None)


def person_way():
    """The method experiment's person's way (OSYR_METHOD=person, set only by the benchmark): the assistant looks at
    the window with 'look' instead of asking the person what it shows."""
    return os.environ.get("OSYR_METHOD") == "person"


LOOK_NEXT = "Look at the screen (the look tool) to see what the window shows now, then go on."


def type_text(args):
    text = args.text_opt if args.text_opt is not None else args.text
    if not text:
        return fail("TYPE_NO_TEXT", "Give the text: osyr app type <id> <text>")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", text):
        return fail("TYPE_REFUSED", "The text has control characters; only newlines and tabs can be typed.")
    if len(text) > MAX_TEXT:
        return fail("TYPE_TOO_LONG", f"At most {MAX_TEXT} characters per call ({len(text)} given): "
                    "type it in parts, one call each.", {"length": len(text)})
    n = len(text)
    return act(args, f"Type {n} characters into {{name}}: «{short(text).replace('{', '{{').replace('}', '}}')}»",
               ["-d", str(DELAY_MS), "--", text], "type\0" + text,
               ("Typed " + f"{n} characters into {{name}}.", {"typed": n}),
               lambda ws: ("It is typed, NOT saved: saving is a separate key press (app key <id> ctrl+s), then a "
                           "save dialog needs the file name typed (app type <id> <name>) and app key <id> enter. "
                           + (LOOK_NEXT if person_way() else
                              "You cannot see the window: say what you did and ask the user what they see.")
                           + (f" The window is on workspace {ws}: Super+{ws} shows it." if ws else "")))


def press_keys(args):
    try:
        wargs = keys_args(args.keys)
    except ValueError as e:
        return fail("TYPE_REFUSED", f"{e}. Allowed: {ALLOWED}.", {"keys": args.keys})
    shown = say_keys(args.keys)
    return act(args, f"Press {shown} in {{name}}", wargs, "key\0" + " ".join(args.keys),
               (f"Pressed {shown} in {{name}}.", {"pressed": args.keys}),
               lambda ws: ((LOOK_NEXT if person_way() else
                            "You cannot see the window: if the keys open a dialog or change something, say what "
                            "you did and ask the user what they see before going on.")
                           + (f" The window is on workspace {ws}: Super+{ws} shows it." if ws else "")))


def register(a):
    t = a.add_parser("type", help="type text into an open program's window (asks first; a newline presses Enter)")
    t.add_argument("app")
    t.add_argument("text", nargs="?")
    t.add_argument("--text", dest="text_opt", help="the text, when it may start with a dash")
    t.add_argument("--confirm", metavar="TOKEN")
    t.set_defaults(func=type_text)
    k = a.add_parser("key", help="press keys in an open program's window, e.g. ctrl+s enter (asks first)")
    k.add_argument("app")
    k.add_argument("keys", nargs="+", metavar="combo")
    k.add_argument("--confirm", metavar="TOKEN")
    k.set_defaults(func=press_keys)
