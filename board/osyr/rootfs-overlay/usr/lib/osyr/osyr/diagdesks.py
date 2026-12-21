"""OSYR — the problem report's pictures of the desktops (osyr-diag, docs/SECURITY.md "Screen").

The fault is often on another desktop (sway workspace) than the one in view. For every workspace that has windows
this moves to it, so that the person SEES what would be captured, asks yes or no for that one (default no), takes the
picture only on yes, and at the end goes back to the workspace and the window that had the focus. The report's own
terminal (a sway window) steps aside to the scratchpad while a picture is taken and comes back to ask.

A desktop is not even shown when the screen is locked, when a window of the password vault or of another secret (its
key prompt too) is on it, or when a call's video is on it (refusal()). A password filled into a page does not refuse:
the person sees the desktop, is reminded to check it, and says yes or no.

Exit codes of main(): 0 done (the pictures asked for are in the folder), 3 not possible here (no sway, no terminal, the
report is not a sway window, nothing but the report on any desktop): the caller does what it did before, one picture of
the screen in view.
"""
import json
import os
import signal
import subprocess
import sys
import time

from . import yesno

MAX_ONE = 4 * 1024 * 1024
MAX_ALL = 12 * 1024 * 1024
SKIP_WORKSPACE = "__i3_scratch"


def pause(seconds):
    time.sleep(float(os.environ.get("OSYR_DIAG_PAUSE", seconds)))


def sway(*args):
    """swaymsg's answer parsed (the -t queries) or the command's own result: None when sway does not answer."""
    try:
        p = subprocess.run(["swaymsg", *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if p.returncode != 0:
        return None
    try:
        return json.loads(p.stdout) if p.stdout.strip() else []
    except ValueError:
        return None


def quote(name):
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def leaves(node):
    """The windows under a node: dicts of sway's tree that hold no other node."""
    todo, out = [node], []
    while todo:
        n = todo.pop()
        kids = (n.get("nodes") or []) + (n.get("floating_nodes") or [])
        if kids:
            todo += kids
        elif n.get("type") in ("con", "floating_con") and (n.get("pid") or n.get("app_id")):
            out.append(n)
    return out


def desktops(tree, own_id):
    """[(workspace name, [app ids], count)] in the tree's order, without the report's own window and without
    empty workspaces."""
    out, todo = [], [tree]
    while todo:
        n = todo.pop(0)
        if n.get("type") == "workspace" and n.get("name") != SKIP_WORKSPACE:
            wins = [w for w in leaves(n) if w.get("id") != own_id]
            if wins:
                out.append((n["name"], [w.get("app_id") or "" for w in wins], len(wins)))
            continue
        todo += n.get("nodes") or []
    return out


def other_screens(spaces, name):
    """The workspaces in view on the other screens when `name` is brought to its own (a screen shows one workspace)."""
    mine = next((w.get("output") for w in spaces if w.get("name") == name), None)
    return {w["name"] for w in spaces if w.get("visible") and w.get("output") != mine}


def focused_window(tree):
    todo = [tree]
    while todo:
        n = todo.pop()
        if n.get("focused") and n.get("type") in ("con", "floating_con"):
            return n.get("id")
        todo += (n.get("nodes") or []) + (n.get("floating_nodes") or [])
    return None


def in_view(tree, visible):
    """The app ids of the windows on the workspaces now in view (one for each screen)."""
    apps = set()
    todo = [tree]
    while todo:
        n = todo.pop(0)
        if n.get("type") == "workspace":
            if n.get("name") in visible:
                apps |= {w.get("app_id") or "" for w in leaves(n)}
            continue
        todo += n.get("nodes") or []
    return apps


def refusal(apps):
    """Why a desktop is not even shown, or None. Only what must never be on a picture whoever looks: the screen is
    locked, a window of the vault or of a secret (its key prompt included) is on it, a call's video is on it. Unlike
    the picture the assistant looks at, a password filled into a page does not refuse: the person sees the desktop
    and says yes or no (ask() reminds them)."""
    try:
        from . import lockscreen
        if lockscreen.is_locked():
            return "the screen is locked"
        from .passwords import onscreen
        for app in (onscreen.APP_ID, onscreen.SECRET_APP_ID, onscreen.CALL_VIDEO_APP_ID):
            if app in apps:
                return onscreen.why(onscreen.window_code({app}))
        if onscreen.call_video():
            return onscreen.why("video")
        d = onscreen.folder()
        if d is not None and os.path.exists(os.path.join(d, "prompt.up")):
            return onscreen.why("prompt")
    except Exception:  # noqa: BLE001 (it cannot be told: no picture)
        return "it could not be checked that nothing private is on the screen"
    return None


def filled():
    """Whether the vault filled a password in this session (the person is reminded before saying yes)."""
    try:
        from .passwords import onscreen
        return onscreen.fills_noted()
    except Exception:  # noqa: BLE001
        return True


def ask(text):
    """The person's answer to a [y/N] question, as typed ("" at the end of input: the default, no)."""
    try:
        print(text, end="", flush=True)
        return input()
    except EOFError:
        return ""


def main(argv):
    if len(argv) != 2 or not sys.stdin.isatty():
        return 3
    folder, own = argv[0], argv[1].split()
    if len(own) != 2 or not own[0].lstrip("-").isdigit():
        return 3
    own_id, own_kind = int(own[0]), own[1]
    tree = sway("-t", "get_tree")
    spaces = sway("-t", "get_workspaces")
    if not isinstance(tree, dict) or not isinstance(spaces, list):
        return 3
    desks = desktops(tree, own_id)
    home = next((w["name"] for w in spaces if w.get("focused")), None)
    if not desks or home is None:
        return 3
    focus = focused_window(tree)
    os.makedirs(folder, exist_ok=True)
    hidden = [False]

    def hide():
        if not hidden[0] and sway(f"[con_id={own_id}]", "move", "scratchpad") is not None:
            hidden[0] = True

    def show():
        if hidden[0]:
            sway(f"[con_id={own_id}]", "scratchpad", "show")
            hidden[0] = False

    def on_term(*_):
        raise KeyboardInterrupt
    old = signal.signal(signal.SIGTERM, on_term)
    taken, total, stopped = 0, 0, False
    try:
        print(f"OSYR diag: {len(desks)} desktop(s) have windows. For each one this moves to it, so that you see what "
              "would be taken, and asks. Afterwards it comes back here.")
        for i, (name, desk_apps, count) in enumerate(desks, 1):
            # (judged before moving there: a desktop that must not be photographed is not even shown)
            why = refusal(set(desk_apps) | in_view(tree, other_screens(spaces, name)))
            if why:
                print(f"OSYR diag: desktop {i} of {len(desks)} is not offered: {why}.")
                continue
            hide()
            if sway("workspace", quote(name)) is None:
                show()
                print(f"OSYR diag: could not move to desktop {i}.")
                continue
            pause(2)    # (time to see it; the report's window is hidden)
            show()
            visible = {w["name"] for w in (sway("-t", "get_workspaces") or []) if w.get("visible")} or {name}
            why = refusal(in_view(sway("-t", "get_tree") or tree, visible))
            if why:
                print(f"OSYR diag: desktop {i} of {len(desks)} is not offered: {why}.")
                continue
            if filled():
                print("OSYR diag: a password was filled in this session: check that no password or private data is "
                      "on view before saying yes.")
            if not yesno.yes(ask(f"OSYR diag: desktop {i} of {len(desks)} ({count} window(s)) is on show. Take a screenshot of "
                       "it? It goes in the report (it may show private things). [y/N] ")):
                continue
            hide()
            pause(1)
            path = os.path.join(folder, f"screen-desk-{i}.png")
            try:
                got = subprocess.run(["grim", path], capture_output=True, timeout=30).returncode
            except (OSError, subprocess.TimeoutExpired):
                got = 1
            size = os.path.getsize(path) if os.path.exists(path) else 0
            show()
            if got == 0 and 0 < size <= MAX_ONE and total + size <= MAX_ALL:
                taken += 1
                total += size
                print(f"OSYR diag: the picture of desktop {i} is included.")
            else:
                if os.path.exists(path):
                    os.unlink(path)
                print(f"OSYR diag: no picture of desktop {i}: "
                      + ("too large." if size > MAX_ONE or total + size > MAX_ALL else "grim could not take it."))
    except KeyboardInterrupt:
        print("\nOSYR diag: interrupted; going back to your desktop.")
        stopped = True
    finally:
        signal.signal(signal.SIGTERM, old)
        hide()
        sway("workspace", quote(home))
        show()
        if own_kind == "tiled":
            sway(f"[con_id={own_id}]", "floating", "disable")
        if focus is not None and focus != own_id:
            sway(f"[con_id={focus}]", "focus")
    if stopped:
        return 130
    print(f"OSYR diag: {taken} picture(s) of the desktops are included.")
    return 0
