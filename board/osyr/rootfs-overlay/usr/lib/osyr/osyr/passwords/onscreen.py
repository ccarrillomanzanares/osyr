"""onscreen: whether a password may be on the screen now, for what takes a picture of it for the assistant (the
`look` tool, `osyr ai look`, `osyr ui screenshot`; docs/PASSWORDS-PLAN.md, 4). Nothing here opens the vault.

The screen may hold a password while:
- `osyr passwords show` shows one in a terminal (a marker shown.PID in the vault's runtime folder, there while it
  shows; one whose process has ended is not counted),
- a window of the vault (app id falken-passwords: its key prompt, `fill --window`) is open, or its prompt is up,
- a tab of the browser shows a page of a site the vault filled a password into in this session (the list
  "filled", written before the page gets the password): until the tab leaves that site or closes. The page's DOM
  cannot prove the password is not drawn (a canvas, an image, a frame), so the whole site counts. Fails closed: a
  tab with no page linked, a page that does not answer, or a browser's link that cannot be reached while tabs
  run, count as showing it.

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


def live_tabs(b):
    """The tabs tabs.json lists whose process still runs (its start time too, when the list has it)."""
    from .daemon import start_time
    try:
        with open(os.path.join(b.dir, "tabs.json"), encoding="utf-8") as fh:
            st = json.load(fh)
    except (OSError, ValueError):
        return []
    out = []
    for t in (st.get("tabs") or []) if isinstance(st, dict) else []:
        if not isinstance(t, dict) or isinstance(t.get("pid"), bool) or not isinstance(t.get("pid"), int):
            continue
        if not alive(t["pid"]):
            continue
        if t.get("start") is not None and start_time(t["pid"]) not in (None, t.get("start")):
            continue
        out.append(t.get("id"))
    return out


def browser_shows_filled_site(origins):
    """After a fill: whether a tab may show a page of a site the vault filled. The DOM cannot prove a password is
    not drawn (a canvas, an image, a frame, what the site stored and shows after a navigation), so the whole
    site counts, until the tab leaves it or closes. The browser's link answers ("exposed"); it fails closed: a tab
    with no page linked, a page that does not answer, or a link that cannot be reached while tabs run, count as
    showing it."""
    from .daemon import Browser, Refused
    b = Browser()
    if not b.private():
        return False   # (no browser folder: no browser)
    if not live_tabs(b):
        return False   # the browser is closed
    try:
        r = b.request({"op": "exposed", "origins": origins}, timeout=15)
    except Refused:
        return True
    return r.get("exposed") is not False


def fills_noted():
    """Whether the vault filled a password in this login session (its list "filled" is there and not empty),
    until the person logs out or clears it (osyr passwords forget-fills). After any fill, every result of the
    browser is marked for the assistant (agent/core.py run_app), whatever the tab, the site or the capability: a
    hostile site can pass the password on to another origin (postMessage, window.open, a URL)."""
    d = folder()
    if d is None:
        return False
    try:
        st = os.lstat(os.path.join(d, "filled"))
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_size > 0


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
    from .daemon import filled_origins
    if os.path.exists(os.path.join(d, "filled")) and browser_shows_filled_site(filled_origins()):
        return "browser"
    return None


TEXT = {"prompt": "a window of the password vault is open",
        "show": "a password is shown in a terminal (osyr passwords show)",
        "window": "a window of the password vault is open",
        "browser": "the browser shows a site the password vault filled a password into"}


def why(code):
    return TEXT.get(code, "a password may be on the screen")
