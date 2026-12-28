"""onscreen: whether a password may be on the screen now, for what takes a picture of it for the assistant (the
`look` tool, `osyr ai look`, `osyr ui screenshot`; docs/PASSWORDS-PLAN.md, 4). Nothing here opens the vault.

The screen may hold a password while:
- `osyr passwords show` shows one in a terminal (a marker shown.PID in the vault's runtime folder, there while it
  shows; one whose process has ended is not counted),
- a window of the vault (app id falken-passwords: its key prompt, `fill --window`) is open, or its prompt is up,
- a window of another secret is open (app id osyr-secret: the personal call link and its QR code, `osyr call
  mylink`; whoever sees it can call the person),
- a private or group call shows video or shares the screen (docs/VIDEO-CALLS-PLAN.md 7.3, decision V-D9: other
  people's faces and what is shared are not the person's to send to a model): the call's state file says a camera
  (own or another's) or a share is on, or the call's video window (app id osyr-call-video) is open,
- the vault filled a password in this session (the list "filled", written before the page gets the password)
  and the browser has any tab running, whatever site it shows: a page can draw the password (a canvas, an image)
  and can move its tab to another site with it encoded. Until the browser closes, the person logs out, or
  `osyr passwords forget-fills`. Fails closed: a list of tabs that cannot be read counts as a tab running.
- the same, for the other browser (Firefox) while it runs: some active tab of it shows a site filled in this session
  or no web page (the link's `exposed`, Firefox's part); the link not reachable or its host not connected count as
  showing it when the vault filled in Firefox in this session (docs/OTHER-BROWSER-PHASE-B.md 11.5).

reason() gives None, or a short word for why; the caller refuses then. Cheap when nothing was ever filled.
"""
import json
import os
import stat
import subprocess

APP_ID = "falken-passwords"
SECRET_APP_ID = "osyr-secret"          # a window that shows another secret (the personal call link)
CALL_VIDEO_APP_ID = "osyr-call-video"  # the video window of a private or group call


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
    """A window of the vault, or of another secret, on any workspace (sway's tree): its app id, or False (also when
    sway does not answer: no screen then)."""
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
        if node.get("app_id") in (APP_ID, SECRET_APP_ID, CALL_VIDEO_APP_ID):
            return node["app_id"]
        todo += (node.get("nodes") or []) + (node.get("floating_nodes") or [])
    return False


FIREFOX_BASE = "/usr/lib/osyr-browser"   # (the browser in the image: osyr/other_browser.py BROWSER_DIR)
# (Mozilla's copy that v0.69.0 to v0.76.0 fetched stays on the disk for now: started by hand, it is still a browser)
OLD_FIREFOX_BASE = "/home/.osyr/firefox"


def firefox_running():
    """Whether a program of this person's runs from the other browser's installation (Firefox's main process or any
    of its own): the vault fills there too (docs/OTHER-BROWSER-PHASE-B.md 11.5). True when /proc cannot be read.
    The Diagrams editor's copy (the same program, a throw-away profile, never filled) counts on purpose: telling it
    apart would rest on arguments any program of this person's can give, and counting it can only refuse more."""
    folders = (os.path.join(os.path.realpath(FIREFOX_BASE), ""),
               os.path.join(os.path.realpath(OLD_FIREFOX_BASE), "versions", ""))
    uid = os.getuid()
    try:
        names = os.listdir("/proc")
    except OSError:
        return True
    for n in names:
        if not n.isdigit():
            continue
        try:
            if os.stat(f"/proc/{n}").st_uid != uid:
                continue
            exe = os.readlink(f"/proc/{n}/exe")
        except OSError:
            continue
        if exe.startswith(folders):
            return True
    return False


def filled_list(name="filled"):
    """The origins in one of the vault's lists of fills (strings only)."""
    d = folder()
    out = []
    try:
        with open(os.path.join(d, name), encoding="utf-8") as fh:
            for line in fh:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if isinstance(o, str) and o not in out:
                    out.append(o)
    except (OSError, TypeError):
        pass
    return out


def firefox_exposed():
    """After a fill: whether the other browser may show a filled site now. Only while a Firefox of OSYR's runs; then
    the link (the vault's own check of it, link_ok) is asked for Firefox's part of `exposed` with this session's filled
    origins. Any answer but a plain false counts as showing it. The link not reachable, or its host not connected,
    counts only when the vault filled in Firefox in this session (list "filled-fx", written before Firefox gets the
    password): a Firefox that never got one cannot draw it, and the link may well not run (no cog tab, no assistant)."""
    if not firefox_running():
        return False
    from .daemon import Browser, Refused
    try:
        out = Browser().request({"op": "exposed", "browser": "firefox", "origins": filled_list()}, timeout=4)
    except (Refused, OSError, ValueError):
        return bool(filled_list("filled-fx"))
    if out.get("ok") is True and out.get("exposed") is False:
        return False
    if out.get("ok") is True and "exposed" in out and out["exposed"] is None:
        return bool(filled_list("filled-fx"))
    return True


def browser_open():
    """Whether the Falken browser (cog) has a tab running: True also when that cannot be told (its folder is not a
    private one of this user's, or its list of tabs cannot be read). False only when there is no browser folder, no
    list, or every tab in it has ended. (The other browser: firefox_exposed.)"""
    from .daemon import Browser, start_time
    b = Browser()
    if not os.path.lexists(b.dir) and not os.path.lexists(os.path.dirname(b.dir)):
        return False   # the browser never ran in this session
    if not b.private():
        return True
    path = os.path.join(b.dir, "tabs.json")
    if not os.path.lexists(path):
        return False
    try:
        with open(path, encoding="utf-8") as fh:
            st = json.load(fh)
    except (OSError, ValueError):
        return True
    if not isinstance(st, dict) or not isinstance(st.get("tabs") or [], list):
        return True
    for t in st.get("tabs") or []:
        if not isinstance(t, dict) or isinstance(t.get("pid"), bool) or not isinstance(t.get("pid"), int):
            return True
        if alive(t["pid"]) and (t.get("start") is None or start_time(t["pid"]) in (None, t.get("start"))):
            return True
    return False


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


def window_code(apps=None):
    """Why a window on the screen counts, or None. apps: the app ids of the windows in view, when the caller looked at
    one desktop itself (the problem report's pictures, one desktop at a time); None: any workspace's tree."""
    w = vault_window() if apps is None else next((a for a in (APP_ID, SECRET_APP_ID, CALL_VIDEO_APP_ID) if a in apps), False)
    return None if not w else "window" if w == APP_ID else "video" if w == CALL_VIDEO_APP_ID else "secret"


def call_video(state=None):
    """Whether a live call (private or group) shows or sends video now, from its state file: counts only."""
    from ..call import store
    s = store.read_private() if state is None else state
    v = (s.get("call") or {}).get("video") or {}
    if not v or (s.get("call") or {}).get("state") == "ended" or not isinstance(s.get("pid"), int) or not alive(s["pid"]):
        return False
    return bool(v.get("cam") or v.get("share") or v.get("peer_cam") or v.get("peer_share") or v.get("tiles"))


def reason(apps=None):
    if call_video():
        return "video"
    d = folder()
    if d is None:
        return window_code(apps)
    if os.path.exists(os.path.join(d, "prompt.up")):
        return "prompt"
    if showing(d):
        return "show"
    code = window_code(apps)
    if code:
        return code
    if fills_noted() and (browser_open() or firefox_exposed()):
        return "browser"
    return None


TEXT = {"prompt": "a window of the password vault is open",
        "show": "a password is shown in a terminal (osyr passwords show)",
        "window": "a window of the password vault is open",
        "secret": "a window showing a secret (the personal call link and its QR code) is open",
        "browser": "the password vault filled a password in this session and the browser is open",
        "video": "a call shows video or shares a screen (other people's faces and what is shared are not sent to a model)"}


def why(code):
    return TEXT.get(code, "a password may be on the screen")
