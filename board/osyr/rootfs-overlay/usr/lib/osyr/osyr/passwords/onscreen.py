"""onscreen: whether a password may be on the screen now, for what takes a picture of it for the assistant (the
`look` tool, `osyr ai look`, `osyr ui screenshot`; docs/PASSWORDS-PLAN.md, 4). Nothing here opens the vault.

The screen may hold a password while:
- `osyr passwords show` shows one in a terminal (a marker shown.PID in the vault's runtime folder, there while it
  shows; one whose process has ended is not counted),
- a window of the vault (app id falken-passwords: its key prompt, `fill --window`) is open, or its prompt is up,
- a page of the browser shows a password the vault filled: its field turned to text (a "show password" eye), or
  a copy of it in a field or in the page's text (the browser's reader answers "revealed"). Asked only after the
  vault filled something in this session (the marker "filled"); a page that does not answer then counts as
  showing it.

reason() gives None, or a short word for why; the caller refuses then. Cheap when nothing was ever filled.
"""
import json
import os
import stat
import subprocess

APP_ID = "falken-passwords"


def folder():
    """The vault's runtime folder if it exists and is this user's own (never made here)."""
    base = os.environ.get("XDG_RUNTIME_DIR")
    if not base:
        return None
    d = os.path.join(base, "osyr", "passwords")
    try:
        st = os.lstat(d)
    except OSError:
        return None
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        return None
    return d


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def showing(d):
    for name in os.listdir(d):
        if name.startswith("shown."):
            try:
                pid = int(name.split(".", 1)[1])
            except ValueError:
                continue
            if alive(pid):
                return True
            try:
                os.unlink(os.path.join(d, name))
            except OSError:
                pass
    return False


def vault_window():
    """A window of the vault on any workspace (sway's tree). False when sway does not answer: no screen then."""
    try:
        out = subprocess.run(["swaymsg", "-t", "get_tree", "-r"], capture_output=True, text=True, timeout=5).stdout
        tree = json.loads(out)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False
    todo = [tree]
    while todo:
        node = todo.pop()
        if not isinstance(node, dict):
            continue
        if node.get("app_id") == APP_ID:
            return True
        todo += (node.get("nodes") or []) + (node.get("floating_nodes") or [])
    return False


def browser_reveals():
    from .daemon import Browser, Refused
    b = Browser()
    try:
        ids, _ = b.tabs()
    except Refused:
        return False   # the browser is not open
    for tab in ids:
        try:
            pages = b.request({"op": "pages", "tab": tab}).get("pages") or []
        except Refused as e:
            if e.code == "NO_BROWSER":
                return False
            return True
        for p in pages:
            try:
                r = b.ask(str(p), {"op": "revealed"}, timeout=1.5)
            except Refused:
                return True
            if r.get("revealed") is not False:
                return True
    return False


def reason():
    d = folder()
    if d is None:
        return "window" if vault_window() else None
    if os.path.exists(os.path.join(d, "prompt.up")):
        return "prompt"
    if showing(d):
        return "show"
    if vault_window():
        return "window"
    if os.path.exists(os.path.join(d, "filled")) and browser_reveals():
        return "browser"
    return None


TEXT = {"prompt": "a window of the password vault is open",
        "show": "a password is shown in a terminal (osyr passwords show)",
        "window": "a window of the password vault is open",
        "browser": "the browser may be showing a password the vault filled (its field shown as text, or a copy)"}


def why(code):
    return TEXT.get(code, "a password may be on the screen")
