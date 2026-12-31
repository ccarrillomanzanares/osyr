"""osyr ui restore — at login, the windows of the last session open again as they were (terminals, views and the other browser).

    osyr ui restore [status]    on or off, and how many windows are kept
    osyr ui restore on|off      turn it on (the default) or off; off deletes what is kept
    osyr ui restore pause       stop recording (what is kept stays) until 'resume' or 'on'
    osyr ui restore forget      delete what is kept; it is recorded again at the next change
    osyr ui restore now         open what is kept and is not open already
    osyr ui restore watch       (desktop start) the service: restore at the start, then follow sway

The commands are the person's: the assistant's parser does not have them (ui.PERSON_COMMANDS).

What is kept (~/.local/state/osyr/session.json, 0600, and one copy before it, session.json.prev), for each window: its
kind (KINDS), its workspace, output, order, floating, fullscreen, focused, and what to open: a terminal's folder, or a
Falken view's request (application, capability, arguments of VIEWS); for the other browser (Firefox) nothing but that
the window was open (no output either). Never a window's title, a web address, a profile or a command line. The output
is only noted: which screen a workspace is on is screenlayout.py's. Both browsers bring back their own tabs (the
built-in one is not opened from here: it is going away), the chat opens anyway; other programs are left for a later
phase.

THE FILE IS UNTRUSTED. Whatever it says, only three things are ever started, each with a fixed argument list and no shell:
the other browser's launcher (BROWSER_ARGV, below), the terminal (TERMINAL_ARGV) and Falken's own view window, for an application, capability and arguments of VIEWS (read
capabilities that put something on the screen and use no network: tests/restore_cases.py checks the table against the
applications themselves, and falken/view.py refuses any other when it calls one). A terminal's folder is opened as a
folder of this person's (else their home) and handed over as the working folder, never in an argument. Sizes and counts
are bounded, unknown fields are ignored, a file of another owner, open to others, or not plain is ignored; a file of a
NEWER format (the system went back to an older version) is ignored, and nothing is recorded over it.

When it is saved: DEBOUNCE seconds after sway's last window or workspace event, and every EVERY seconds for the folders
of the terminals and the focus. FEWER windows than before are saved only after SHRINK seconds of quiet, and nothing is
saved once the log-out marker (logout.py), sway's own shutdown event or a queued shutdown job is seen: the windows that
close as the computer goes off are not the person's choice. The new file is written beside, synced and moved into place.

When it is restored: once, by `watch`, in the person's own sway session, after screenlayout.py put the screens back.
Never with the home locked; while the screen is locked it waits. While a new system version is on trial it waits until
`osyr update image confirm` has kept it (nothing is opened during the check); if the version was not kept, nothing is
opened and nothing recorded, so the session is there for the version that starts next. A marker (session.restoring) is
there while it restores and GUARD seconds more: found at the start, the desktop went down in that time, so it is not
repeated by itself: a notice offers `osyr ui restore now`, and nothing is recorded meanwhile (it would write over what
`now` opens). Only a log-out or a shutdown takes it away earlier.

A window that could not be opened (a slow computer) goes to a file apart, session.missing.json: `now` and every login
try it again until it opens or the person drops it (`on`, `forget`, `off`). Recording never writes that file, so the
smaller set that is open afterwards loses nothing.

The other browser comes last, and its launcher is started once at most however many windows are kept: BROWSER_ARGV,
no address, in its quiet mode and marked as a restore's (no notice of any kind, no download), with the desktop of the
first kept window when that is a number of one to three digits (else the launcher's own). Not when it runs already; when
it is not installed its windows are dropped, with a trace. The launcher makes every check of the installation. The
terminals and views are finished first (the focus too); then the browser has BROWSER_WAIT seconds in all. Firefox
reopens its own windows if the person set it so; once the launcher has ended, the new windows go to the kept desktops
in order (the order they came in), as far as there are both. It is never a window "that could not be opened": no
notice, nothing in session.missing.json; a launcher that fails or a window that is closed is a line of the trace, and a
window that comes late goes to its desktop (adopt). The worst a forged file does with it: Firefox is opened once.

The windows open one at a time. A new window is known by its process (the one started, or a descendant), never by its
app id (the other browser's: by the running copy the launcher looks for), and moved by sway's container id (desks.py, which reads the tree again). `no_focus` for that pid keeps the
keyboard where it is; at the end the window that had the focus gets it only if the person touched nothing meanwhile.

Traces (tools.log, `ui restore`): codes and counts only.
"""
import collections
import contextlib
import errno
import fcntl
import json
import os
import re
import select
import shutil
import signal
import stat
import subprocess
import time
import unicodedata

from . import desks, display, front, ownfolders, screenlayout, trace
from .result import Result, fail, why_not

TOOL = "ui restore"
VERSION = 1
MAX_WINDOWS = 30
MAX_ENTRIES = 200           # entries of the file that are looked at
MAX_BYTES = 128 * 1024
MAX_TEXT = 500              # one argument of a view
MAX_FOLDER = 1024
DEBOUNCE = 2.0
MAX_DEBOUNCE = 10.0         # events that never stop: saved all the same
SHRINK = 10.0
EVERY = 30.0
WINDOW_WAIT = 20.0          # a window is waited for (a slow laptop's terminal takes seconds)
STEP = 0.25
LAYOUT_WAIT = 15.0
SETTLE = 8.0                # the chat's window comes first (it opens at every login)
TRIAL_WAIT = 30 * 60
GONE_WAIT = 4.0             # after sway went: an orderly end of the session shows itself within this
GUARD = 30.0                # a desktop that goes down this soon after a restore: it is not repeated by itself
TERMINAL_ARGV = ("/usr/bin/osyr-term",)
FOOT = "/usr/bin/foot"
SHELLS = ("bash", "sh", "zsh", "fish", "dash")
CONSOLE = "/usr/lib/osyr/osyr-console"
BROWSER_ARGV = ("/usr/lib/osyr/osyr-other-browser",)
BROWSER_DESKTOP = re.compile(r"[1-9][0-9]{0,2}")    # what the launcher is told (other_browser.asked_desktop)
BROWSER_WAIT = 40.0         # the whole browser phase (its launcher places for up to 20 s of it)
BROWSER_SETTLE = 4.0        # seconds with no new window of it: they are all there
KINDS = ("terminal", "view", "browser")
WORKSPACE = screenlayout.WORKSPACE      # begins with a digit: never a word sway takes ("next", "back_and_forth")
SLEEP = time.sleep


# --- what may be opened again ------------------------------------------------------------------------------------

def text(v):
    """An argument in words: short, one line, nothing that drives a terminal, no step up a folder."""
    return (isinstance(v, str) and 0 < len(v) <= MAX_TEXT and not any(unicodedata.category(c) in ("Cc", "Cs") for c in v)
            and ".." not in v.split("/"))


def flag(v):
    return isinstance(v, bool)


def days(v):
    return screenlayout.whole(v, 1, 366)


# application: (its window's title, {capability: {argument: check}}). Read capabilities with a view and no network
# only. The browser, news, maps and weather have no view.
VIEWS = {
    "agenda": ("Agenda", {"show": {"day": text, "days": days, "event": text}}),
    "contacts": ("Contacts", {"show": {"contact": text}}),
    "diagrams": ("Diagrams", {"show": {"diagram": text}, "browse": {}}),
    "documents": ("Documents", {"show": {"document": text, "pages": flag}, "browse": {}}),
    "mail": ("Mail", {"open": {"words": text, "screen": flag}}),     # (a number is of the list of that moment)
    "music": ("Music", {"show": {"what": text}}),
    "notes": ("Notes", {"show": {"note": text}, "browse": {}}),
    "photos": ("Photos", {"show": {"words": text, "when": text, "folder": text, "album": text, "numbers": text},
                          "compare": {"photo": text}}),
    "sheets": ("Sheets", {"show": {"sheet": text, "tab": text}, "browse": {}}),
    "slides": ("Slides", {"show": {"presentation": text, "pictures": flag}, "browse": {}}),
    "videos": ("Videos", {"show": {"what": text}}),
}


def stands_alone(app, cap, args):
    """False for a request that means "the photos found last" or "the photo being edited": Photos forgets both after
    half an hour, and would put other photos on the screen. And for a mail without words: "the one opened last", which
    Mail may not know any more."""
    if app == "mail":
        return bool(args.get("words", "").strip())
    if app == "photos" and cap == "show":
        return any(args.get(k) for k in ("words", "when", "folder", "album"))
    if app == "photos":
        return bool(args.get("photo")) and not args["photo"].strip().isdigit()
    return True


def clean_view(v):
    """{"app", "capability", "args"} with only what VIEWS allows, or None."""
    if not isinstance(v, dict) or not isinstance(v.get("app"), str) or not isinstance(v.get("capability"), str):
        return None
    app, cap = v["app"], v["capability"]
    allowed = VIEWS.get(app, ("", {}))[1].get(cap)
    given = v.get("args", {})
    if allowed is None or not isinstance(given, dict) or len(given) > 20:
        return None
    args = {}
    for k, x in given.items():
        if x is None or x == "":
            continue
        if k not in allowed or not allowed[k](x):
            return None         # (dropping one argument would show something else than what was there)
        args[k] = x
    return {"app": app, "capability": cap, "args": args} if stands_alone(app, cap, args) else None


def clean_terminal(v):
    f = v.get("folder") if isinstance(v, dict) else None
    if not isinstance(f, str) or not f.startswith("/") or len(f) > MAX_FOLDER or "\0" in f:
        return {"folder": ""}   # (the home)
    try:
        f.encode("utf-8")
    except UnicodeEncodeError:
        return {"folder": ""}
    return {"folder": f}


def clean_browser(v):
    return {}                   # (nothing is kept of what its windows showed; whatever the file says is dropped)


CLEAN = {"terminal": clean_terminal, "view": clean_view, "browser": clean_browser}


def clean_window(v):
    """One window as this version writes it, or None when it is not one that may be opened."""
    if not isinstance(v, dict) or v.get("kind") not in KINDS:
        return None
    ws = v.get("workspace")
    good = isinstance(ws, str) and WORKSPACE.fullmatch(ws) is not None
    if v["kind"] == "browser":      # (a bad desktop is no desktop: the launcher's own)
        ws = ws if good and (not ws.isdigit() or BROWSER_DESKTOP.fullmatch(ws)) else ""
    elif not good:
        return None
    item = CLEAN[v["kind"]](v.get("open"))
    if item is None:
        return None
    out = v.get("output")
    if v["kind"] == "browser":
        out = None
    return {"kind": v["kind"], "workspace": ws,
            "output": out if isinstance(out, str) and screenlayout.NAME.fullmatch(out) else "",
            "order": v["order"] if screenlayout.whole(v.get("order"), 0, 9999) else 9999,
            "floating": v.get("floating") is True, "fullscreen": v.get("fullscreen") is True,
            "focused": v.get("focused") is True, "open": item}


def clean_windows(entries):
    """(windows, dropped): at most MAX_WINDOWS, in order, one view for each application, one with the focus."""
    got, apps, focus = [], set(), False
    for v in entries[:MAX_ENTRIES]:
        w = clean_window(v)
        if w is None or (w["kind"] == "view" and w["open"]["app"] in apps):
            continue
        if w["kind"] == "view":
            apps.add(w["open"]["app"])
        w["focused"] = w["focused"] and not focus
        focus = focus or w["focused"]
        got.append(w)
        if len(got) == MAX_WINDOWS:
            break
    return sorted(got, key=lambda w: w["order"]), len(entries) - len(got)


# --- files -------------------------------------------------------------------------------------------------------

def log(event, code, detail=None, seconds=None):
    trace.record(TOOL, event, code, seconds, detail)


def path():
    return os.path.join(trace.state_dir(), "session.json")


def previous():
    return path() + ".prev"


def temporary():
    return path() + ".tmp"      # (one name, under the lock: osyr backup leaves it out by name)


def missing_path():
    """The windows a restore could not open (keep()): apart, so that recording what is open now never loses them."""
    return os.path.join(trace.state_dir(), "session.missing.json")


def marker():
    return os.path.join(trace.state_dir(), "session.restoring")


def settings_path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "osyr",
                        "session-restore.json")


def held_path():
    """In the session's own folder: nothing is recorded until the person decides, or the session ends."""
    return os.path.join(screenlayout.run_dir(), "session-restore.held")


def read_file(name):
    """(document, code): code is None, "MISSING", or why the file is not used. Never raises, changes nothing."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except FileNotFoundError:
        return None, "MISSING"
    except OSError:
        return None, "FILE_NOT_OPENED"      # (a link too: ELOOP)
    with os.fdopen(fd, "rb") as f:
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
                return None, "FILE_NOT_OURS"
            if st.st_mode & 0o077:
                return None, "FILE_OPEN_TO_OTHERS"
            raw = f.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                return None, "FILE_TOO_BIG"
            doc = json.loads(raw.decode("utf-8"))
        except (OSError, ValueError, RecursionError, MemoryError):
            return None, "FILE_DAMAGED"
    return (doc, None) if isinstance(doc, dict) else (None, "FILE_DAMAGED")


def read_session(name):
    """(windows, code, dropped) of one of the two copies."""
    doc, code = read_file(name)
    if code:
        return [], code, 0
    v = doc.get("version")
    if screenlayout.whole(v, VERSION + 1, 1 << 31):
        return [], "FILE_NEWER", 0
    if v != VERSION or isinstance(v, bool) or not isinstance(doc.get("windows"), list):
        return [], "FILE_DAMAGED", 0
    windows, dropped = clean_windows(doc["windows"])
    return windows, None, dropped


def load(tell=False):
    """(windows, code): what is kept; the copy before when the last one is missing or cannot be used. code: None,
    "MISSING" (nothing kept) or why nothing can be used. tell: with a trace."""
    windows, code, dropped = read_session(path())
    if tell and code not in (None, "MISSING"):
        log("fail", code, "the last copy is not used")
    if code not in (None, "FILE_NEWER"):
        first = code
        windows, code, dropped = read_session(previous())
        if code == "MISSING":
            code = first
        elif tell:
            log("ok" if code is None else "fail", "PREVIOUS_COPY" if code is None else code, "the copy before")
    if tell and dropped:
        log("ok", "ENTRIES_DROPPED", f"{dropped} entries not known or not valid")
    return windows, code


def missing():
    """The windows of the last session that could not be opened yet."""
    return read_session(missing_path())[0]


def everything(tell=False):
    """(windows, code): what is kept and what could not be opened before; one view for each application."""
    windows, code = load(tell)
    apps = {w["open"]["app"] for w in windows if w["kind"] == "view"}
    more = [dict(w, focused=False) for w in missing()     # (never a browser's, whoever wrote it there)
            if w["kind"] != "browser" and (w["kind"] != "view" or w["open"]["app"] not in apps)]
    return windows + more, None if more else code


def write_private(name, doc, tmp):
    """Written beside (0600), synced; the caller moves it into place."""
    with contextlib.suppress(FileNotFoundError):
        os.unlink(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        os.fchmod(fd, 0o600)
        json.dump(doc, f, ensure_ascii=False)
        f.write("\n")
        f.flush()
        os.fsync(fd)


def sync_folder(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextlib.contextmanager
def locked(name, how=fcntl.LOCK_EX, wait=0.0):
    """A lock in the session's folder: True inside when it was had within `wait` seconds."""
    ownfolders.makedirs(screenlayout.run_dir())
    fd = os.open(os.path.join(screenlayout.run_dir(), name), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        end, had = time.monotonic() + wait, False
        while True:
            try:
                fcntl.flock(fd, how | fcntl.LOCK_NB)
                had = True
            except OSError:
                if time.monotonic() < end:
                    time.sleep(0.05)
                    continue
            break
        yield had
    finally:
        os.close(fd)


def files_lock():
    return locked("session-file.lock", wait=5.0)


def restore_lock(how=fcntl.LOCK_EX, wait=0.0):
    return locked("session-restore.lock", how, wait)


def settings():
    """{"restore", "paused"}: on when nothing was ever set. A file that is there and cannot be trusted is off: the
    person may have turned it off."""
    doc, code = read_file(settings_path())
    if code == "MISSING":
        return {"restore": True, "paused": False}
    if code or not isinstance(doc.get("restore"), bool):
        return {"restore": False, "paused": False, "bad": code or "FILE_DAMAGED"}
    return {"restore": doc["restore"], "paused": doc.get("paused") is True}


def store_settings(on, paused):
    tmp = f"{settings_path()}.{os.getpid()}.tmp"
    ownfolders.makedirs(os.path.dirname(settings_path()))
    write_private(settings_path(), {"restore": on, "paused": paused}, tmp)
    os.replace(tmp, settings_path())


def store(windows, left=None):
    """Writes the session. "SAVED", or why not: OFF, PAUSED, FILE_NEWER, STOPPING, BUSY, WRITE_FAILED.
    left: from keep(), the windows for the file apart, written first: a power cut between the two leaves a window in
    both, never in none. (Paused or logging out does not matter then: it only divides what was kept already.)"""
    try:
        with files_lock() as had:
            if not had:
                return "BUSY"
            s = settings()
            if not s["restore"] or (s["paused"] and left is None):
                return "PAUSED" if s["restore"] else "OFF"
            code = read_session(path())[1]
            if "FILE_NEWER" in (code, read_session(previous())[1]) \
                    or (left is not None and read_session(missing_path())[1] == "FILE_NEWER"):
                return "FILE_NEWER"
            ownfolders.makedirs(trace.state_dir())
            if left:
                write_private(missing_path(), {"version": VERSION, "windows": left}, temporary())
                os.replace(temporary(), missing_path())
                sync_folder(trace.state_dir())
            write_private(path(), {"version": VERSION, "windows": windows}, temporary())
            if left is None and os.path.lexists(logout_marker()):
                os.unlink(temporary())
                return "STOPPING"
            if code is None:        # (a copy that cannot be used never takes the place of a good one)
                os.replace(path(), previous())
            os.replace(temporary(), path())
            sync_folder(trace.state_dir())
            if left is not None and not left:
                remove(missing_path())
            if not settings()["restore"]:   # (`off` does not wait for ever for this lock: what it deleted stays deleted)
                remove(*kept_files())
                return "OFF"
            return "SAVED"
    except OSError as e:
        log("fail", "WRITE_FAILED", errno.errorcode.get(e.errno, "ERR"))
        return "WRITE_FAILED"


def keep(opened, left):
    """After a restore: `left` could not be opened. They go to a file of their own, which recording never writes and
    `now` and the next login open; so the smaller set that is recorded from now on loses nothing. False when it could
    not be written: then the whole session is still in its file, and the caller stops recording (hold)."""
    if len(left) > MAX_WINDOWS:
        log("ok", "ENTRIES_DROPPED", f"{len(left) - MAX_WINDOWS} windows over the limit")
    word = store(opened[:MAX_WINDOWS], left[:MAX_WINDOWS])
    if word not in ("SAVED", "OFF"):
        log("fail", "LEFT_NOT_KEPT", word.lower().replace("_", " "))
    return word in ("SAVED", "OFF")


def remove(*names):
    for n in names:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(n)


def kept_files():
    return path(), previous(), temporary(), missing_path(), marker(), held_path()


def forget_files(whatever=False):
    """whatever (`off`): when the lock is not to be had, they are deleted all the same: the setting is off already, and
    who has the lock looks at it last of all (store)."""
    for _ in range(3):
        with files_lock() as had:
            if had:
                remove(*kept_files())
                return
    if not whatever:
        raise OSError(errno.EBUSY, os.strerror(errno.EBUSY))
    log("ok", "DELETED_UNLOCKED")
    remove(*kept_files())


# --- the windows that are open -----------------------------------------------------------------------------------

def logout_marker():
    from . import logout
    return logout.marker()


def shutting_down():
    """The computer is being stopped. Asked only before fewer windows are saved."""
    try:
        from . import image
        return image.shutting_down()
    except Exception:  # noqa: BLE001 (cannot be told: the seconds of quiet decide)
        return False


def in_order(tree):
    """[(window, workspace, output)] in the tree's own order: tiled, then floating, of each workspace."""
    out = []

    def walk(n, ws, screen, depth):
        if not isinstance(n, dict) or depth > 64:
            return
        if n.get("type") == "output":
            screen = str(n.get("name") or "")
        if n.get("type") == "workspace":
            ws = str(n.get("name") or "")
        if front.is_window(n):
            out.append((n, ws, screen))
        for c in front.kids(n):
            walk(c, ws, screen, depth + 1)
    walk(tree, "", "", 0)
    return out


def processes():
    """{parent: [children, oldest pid first]} of one look at /proc."""
    kids = collections.defaultdict(list)
    try:
        names = os.listdir(front.PROC)
    except OSError:
        return kids
    for n in sorted((int(n) for n in names if n.isdigit())):
        p = front.parent(n)
        if p:
            kids[p].append(n)
    return kids


def is_foot(pid):
    """This person's process running the system's own foot: the program file itself, not a name anyone can take (one
    in the box is another file)."""
    try:
        return os.stat(os.path.join(front.PROC, str(pid))).st_uid == os.getuid() \
            and os.path.samefile(os.path.join(front.PROC, str(pid), "exe"), FOOT)
    except OSError:
        return False


# foot 1.26's options (main.c, longopts): those with a value apart, those alone. Another one, or an app id or a title
# given (a window with a purpose of its own), and it is not a plain terminal
FOOT_VALUE = ("-c", "--config", "-o", "--override", "-D", "--working-directory", "-f", "--font", "-w",
              "--window-size-pixels", "-W", "--window-size-chars", "-d", "--log-level", "-t", "--term")
FOOT_ALONE = ("-L", "--login-shell", "-m", "--maximized", "-F", "--fullscreen", "-S", "--log-no-syslog")


def plain_terminal(argv):
    """A terminal with the person's shell: no command was given to it."""
    rest = argv[1:]
    while rest:
        w = rest.pop(0)
        if w in FOOT_VALUE:
            if not rest:
                return False
            rest.pop(0)
        elif w not in FOOT_ALONE and not (w.startswith("--") and "=" in w and w.split("=", 1)[0] in FOOT_VALUE):
            return False
    return True


def terminal_item(pid, kids):
    if not plain_terminal(front.cmdline(pid)):
        return None
    for c in kids.get(pid, ()):
        argv = front.cmdline(c)
        if argv and os.path.basename(argv[0]).lstrip("-") in SHELLS and set(argv[1:]) <= {"-l", "-i", "--login"}:
            try:
                return clean_terminal({"folder": os.readlink(os.path.join(front.PROC, str(c), "cwd"))})
            except OSError:
                return {"folder": ""}
    return None


def view_item(pid):
    app = front.view_app(pid)
    if app not in VIEWS:
        return None
    req = front.view_request(app)
    if not req:
        return None
    return clean_view({"app": app, "capability": req.get("call"), "args": req.get("args") or {}})


def browser_pid():
    """The process of the browser that runs for this person, as its launcher looks for it, or None."""
    try:
        from . import other_browser
        return other_browser.running_pid(front.PROC)
    except Exception:  # noqa: BLE001 (cannot be told: none)
        return None


def identify(n, kids, browser=None):
    """(kind, item) of a window that can be opened again, or None. browser: browser_pid()."""
    pid = n.get("pid")
    if browser is not None and pid == browser:
        return "browser", {}
    if not screenlayout.whole(pid, 2, 1 << 31) or not is_foot(pid):
        return None
    item = terminal_item(pid, kids)
    if item is not None:
        return "terminal", item
    item = view_item(pid)
    return ("view", item) if item is not None else None


def snapshot(tree=None):
    """The windows as the file keeps them, or None without sway."""
    tree = front.sway_tree() if tree is None else tree
    if tree is None:
        return None
    kids, got, browser = processes(), [], browser_pid()
    for i, (n, ws, screen) in enumerate(in_order(tree)):
        if not WORKSPACE.fullmatch(ws):     # (the scratchpad, a named desktop)
            continue
        what = identify(n, kids, browser)
        if what:
            got.append({"kind": what[0], "workspace": ws, "output": "" if what[0] == "browser" else screen,
                        "order": min(i, 9998),
                        "floating": n.get("type") == "floating_con", "fullscreen": bool(n.get("fullscreen_mode")),
                        "focused": n.get("focused") is True, "open": what[1]})
    return clean_windows(got)[0]


def without_focus(windows):
    return [dict(w, focused=False) for w in windows]


# --- recording --------------------------------------------------------------------------------------------------

WINDOW_EVENTS = ("new", "close", "move", "floating", "fullscreen_mode", "focus")    # (not "title": every command)
WORKSPACE_EVENTS = ("init", "empty", "focus", "move", "rename", "reload")


def restoring_elsewhere():
    """`osyr ui restore now` is opening windows: what is there now is half of it."""
    with restore_lock(fcntl.LOCK_SH) as free:
        return not free


class Recorder:
    """Decides when what is open is saved (see the module). tick() says what it did."""

    def __init__(self, last=(), clock=time.monotonic):
        self.clock = clock
        self.last = list(last)      # what was saved last; used only when `forget` deleted the file: it is not
        #                             written again until something changes
        self.first = self.event_at = None   # the oldest event not looked at yet, and the newest one
        self.looked = clock()
        self.over = False           # sway said it ends
        self.failed = False
        self.told = None

    def event(self, line):
        try:
            ev = json.loads(line)
        except (ValueError, RecursionError):
            return False
        if not isinstance(ev, dict):
            return False
        change = ev.get("change")
        if change == "exit":
            self.over = True
            return True
        if change not in (WINDOW_EVENTS if "container" in ev else WORKSPACE_EVENTS):
            return False
        now = self.clock()
        self.event_at = now
        self.first = now if self.first is None else self.first
        return True

    def wait(self):
        """Seconds until the next look."""
        now, ends = self.clock(), [self.looked + EVERY]
        if self.first is not None:
            ends.append(min(self.event_at + DEBOUNCE, self.first + MAX_DEBOUNCE))
        return max(0.0, min(ends) - now)

    def due(self):
        return self.wait() == 0.0

    def tick(self):
        if self.over:
            return "stopping"
        now = self.clock()
        regular = now - self.looked >= EVERY
        self.looked, self.first = now, None
        s = settings()
        if not s["restore"] or s["paused"]:
            return "off"
        if os.path.lexists(marker()) or restoring_elsewhere() or (os.path.lexists(held_path()) and not lift()):
            return "held"
        windows = snapshot()
        if windows is None:
            return "no_sway"
        # (the file, not what this process saved last: resume, on and now write it too)
        kept, code = load()
        if code == "MISSING":
            kept = self.last
        if windows == kept or (not regular and without_focus(windows) == without_focus(kept)):
            return "same"           # (a change of the focus alone waits for the regular look: fewer writes)
        if os.path.lexists(logout_marker()):
            return "stopping"
        if len(windows) < len(kept):
            quiet = SHRINK if self.event_at is None else now - self.event_at
            if quiet < SHRINK:      # looked at again when the quiet is long enough
                self.looked = min(now, now + (SHRINK - quiet) - EVERY)
                return "waiting"
            if shutting_down():
                return "stopping"
        word = store(windows)
        if word != self.told and word not in ("SAVED", "WRITE_FAILED"):
            log("ok", "NOT_SAVED", word.lower().replace("_", " "))
        self.told = word
        if word == "SAVED":
            if len(windows) != len(kept):
                log("ok", "SAVED", f"{len(windows)} windows")
            self.last, self.failed = windows, False
        elif word == "WRITE_FAILED" and not self.failed:
            self.failed = True
            say("The open windows could not be saved, so they may not come back at the next login (is the disk full or "
                "read-only?).", "critical")
        return word.lower()


def say(body, urgency="normal", stays=False):
    """A notice; one that cannot be shown leaves a trace."""
    try:
        from . import notify
        shown = notify.send("Your windows", body, urgency=urgency, timeout_ms=0 if stays else 15000,
                            replace="session-restore")
    except (OSError, subprocess.SubprocessError):
        shown = False
    if not shown:
        log("fail", "NOTICE_NOT_SHOWN")
    return shown


# --- opening them again -----------------------------------------------------------------------------------------

class Stop(Exception):
    """The session ends, or the person turned it off: an orderly end."""


class SwayGone(Exception):
    pass


class OpenAlready(Exception):
    """The person opened this application's window meanwhile: it stays with what it shows."""


STOPPED = []            # SIGTERM came


def on_term(signum, frame):
    STOPPED.append(signum)


def check_stop():
    if STOPPED or os.path.lexists(logout_marker()):
        raise Stop()


def pause(seconds):
    end = time.monotonic() + seconds
    while True:
        check_stop()
        left = end - time.monotonic()
        if left <= 0:
            return
        SLEEP(min(STEP, left))


def tree_now(tries=3):
    for i in range(tries):
        check_stop()
        t = front.sway_tree()
        if t is not None:
            return t
        SLEEP(STEP)
    raise SwayGone()


def open_folder(folder):
    """(descriptor, real path) of the terminal's folder: a real folder of this person's; else their home. One outside
    the home is accepted on purpose (a USB stick, a work folder in /tmp) as long as the person owns it. The owner is
    read from the open folder itself, so nothing can be put in its place afterwards."""
    home = os.path.expanduser("~")
    for want in (folder, home):
        if not want:
            continue
        fd = None
        try:
            real = os.path.realpath(want, strict=True)
            fd = os.open(real, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            if os.fstat(fd).st_uid == os.getuid() and os.access(f"/proc/self/fd/{fd}", os.X_OK):
                return fd, real
        except (OSError, ValueError):
            pass
        if fd is not None:
            os.close(fd)
    return None, None


def child_env(**more):
    env = {k: v for k, v in os.environ.items() if not k.startswith("FALKEN_") and k != "OSYR_CHAT_SESSION"}
    env.update(more)
    return env


def start_terminal(item):
    fd, real = open_folder(item["folder"])
    if fd is None:
        raise OSError(errno.ENOENT, "no folder")
    if item["folder"] and real != os.path.realpath(item["folder"]):
        log("ok", "FOLDER_HOME", "a terminal's folder is gone or not the person's")
    try:
        return subprocess.Popen(list(TERMINAL_ARGV), cwd=f"/proc/self/fd/{fd}", env=child_env(PWD=real),
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    finally:
        os.close(fd)


def start_view(item):
    """Falken's own window for the request (falken/host.py open_view, which does not say the process it starts)."""
    from . import falkencli
    host = falkencli.host()
    app = item["app"]
    if app not in host.load_manifests():
        raise OSError(errno.ENOENT, "not installed")
    cmd = host.view_command(app, VIEWS[app][0])
    if not cmd:
        raise OSError(errno.ENODEV, "no screen")
    if host.view_alive(app):    # (looked at here, not at the start: the request would change the person's own window)
        raise OpenAlready()
    host.write_view_request(app, {"call": item["capability"], "args": item["args"]})
    err = host.error_pipe("views")
    try:
        return subprocess.Popen(cmd, env=child_env(PYTHONPATH=falkencli.LIB), stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL if err is None else err,
                                start_new_session=True)
    finally:
        if err is not None:
            os.close(err)


START = {"terminal": start_terminal, "view": start_view}


def focus_of(tree):
    """(container id or None, pid, workspace) of what has the focus."""
    for n, ws, _ in in_order(tree):
        if n.get("focused"):
            return n["id"], n.get("pid"), ws

    def workspace(n, depth=0):
        if n.get("type") == "workspace" and n.get("focused"):
            return str(n.get("name") or "")
        return next((r for r in (workspace(c, depth + 1) for c in front.kids(n)) if r), "") if depth < 8 else ""
    return None, None, workspace(tree)


class Person:
    """Did the person touch anything since the restore began? The focus or the desktop changed by something else than
    a window opened here (or the chat's own window, which comes by itself at login), or something was typed into the
    terminal that has the focus. In doubt, yes: then the focus is left alone."""

    def __init__(self, tree):
        self.since = time.time()
        self.at = focus_of(tree)
        self.ours = set()
        self.touched = False

    def look(self, tree, fresh=None):
        """fresh: the container id of our window that has just come: sway may have given it the focus, and it goes
        back where it was."""
        now = focus_of(tree)
        if now[0] is not None and now[0] == fresh:
            if now[2] != self.at[2]:    # (it came up on another desktop: the person went there while it loaded)
                self.touched = True
                self.at = now
                return
            if self.at[0] is not None:
                desks.sway(f"[con_id={self.at[0]}]", "focus")
            else:
                self.at = now       # (an empty desktop: sway gives it the focus whatever is asked)
            return
        if now[0] == self.at[0] and now[2] == self.at[2]:
            return
        if now[0] is None and self.at[0] is None and not now[2]:
            return
        nobody = self.at[0] is None or self.at[0] in self.ours      # (no window of the person's had it)
        moved_away = now[0] is None and now[2] == self.at[2]        # (ours went to its desktop, this one is empty)
        chat = now[1] and CONSOLE in front.cmdline(now[1])
        if not (nobody and (moved_away or chat)):
            self.touched = True
        self.at = now

    def typed(self):
        """The terminal's own clock (the kernel notes when its input was read, to 8 seconds)."""
        con, pid, _ = self.at
        if con is None:
            return False
        if not pid or not is_foot(pid):
            return True
        ttys = set()
        for c in front.children(pid):
            with contextlib.suppress(OSError):
                ttys.add(os.readlink(os.path.join(front.PROC, str(c), "fd", "0")))
        ttys = [t for t in ttys if re.fullmatch(r"/dev/pts/\d+", t)]
        try:
            return not ttys or any(os.stat(t).st_atime >= self.since - 8 for t in ttys)
        except OSError:
            return True


def wait_window(proc, before, person):
    """The new window of this process (or a descendant), and the tree it is in; (None, None) when it does not come."""
    end = time.monotonic() + WINDOW_WAIT
    while True:
        tree = tree_now()
        for n, ws, _ in in_order(tree):
            if n["id"] not in before and n.get("pid") and proc.pid in front.ancestors(n["pid"]):
                return dict(n, ws=ws), tree
        person.look(tree)       # (what the person does while it loads)
        if proc.poll() is not None or time.monotonic() >= end:
            return None, None
        SLEEP(STEP)


def place(con, ws):
    """The window on its desktop, by its container id; the tree is read again until it is there."""
    tgt = desks.Target(number=int(ws)) if ws.isdigit() else desks.Target(name=ws)
    return desks.move([con], tgt)[0]


def key_of(w):
    """What makes two windows the same one for "is it open already"."""
    if w["kind"] == "view":
        return "view", w["open"]["app"]     # (Falken has one window for each application)
    if w["kind"] == "browser":
        return "browser",
    return "terminal", w["workspace"], w["open"]["folder"]


def wait_unlocked():
    from . import lockscreen
    told = False
    while lockscreen.is_locked():
        if not told:
            log("ok", "WAIT_LOCKED")
            told = True
        pause(2)


LATE = []               # (process, window): its window had not come in time; adopt() waits for it


def adopt(left=None):
    """A window that came after its time goes to its desktop all the same, and is no longer missing: out of `left`
    (during the restore), or out of its file. How many came."""
    tree = front.sway_tree() if LATE else None
    came = 0
    for item in list(LATE) if tree is not None else ():
        proc, w = item
        if isinstance(w, list):
            came += adopt_browser(item, tree)
            continue
        n, ws = next(((n, ws) for n, ws, _ in in_order(tree) if n.get("pid") and proc.pid in front.ancestors(n["pid"])),
                     (None, ""))
        if n is None:
            if proc.poll() is not None:
                LATE.remove(item)
            continue
        LATE.remove(item)
        came += 1
        if ws != w["workspace"]:
            place(n["id"], w["workspace"])
        if w["floating"]:
            desks.sway(f"[con_id={n['id']}]", "floating", "enable")
        log("ok", "CAME_LATE", w["kind"])
        if left is not None:
            left.remove(w)
            continue
        apart, gone = dict(w, focused=False), missing()
        if apart in gone:
            gone.remove(apart)
            keep(load()[0] + [apart], gone)
    return came


def browser_installed():
    """False only when the launcher's own check says there is none: every other answer is the launcher's to give."""
    from . import other_browser
    try:
        other_browser.installed()
    except other_browser.Refused as e:
        return e.code != "NOT_INSTALLED"
    except Exception:  # noqa: BLE001
        pass
    return True


def start_browser(ws):
    """The launcher, with no address, in its quiet mode (it moves nobody); ws: the desktop asked of it."""
    from . import other_browser
    env = child_env(**{other_browser.STAY_ENV: "1", other_browser.RESTORE_ENV: "1"})
    env.pop(other_browser.DESKTOP_ENV, None)
    if BROWSER_DESKTOP.fullmatch(ws):
        env[other_browser.DESKTOP_ENV] = str(int(ws))
    return subprocess.Popen(list(BROWSER_ARGV), cwd=os.path.expanduser("~"), env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def browser_windows(tree, pid):
    """[(window, workspace name)] of the browser's process, in the order they came."""
    return sorted(((n, ws) for n, ws, _ in in_order(tree) if pid and n.get("pid") == pid), key=lambda x: x[0]["id"])


def wait_browser(proc, before, person, want, end):
    """(the browser's new windows, whether there was any). Read after its launcher has ended: until then the launcher
    moves each window once, and would undo a move made here. end: the browser phase's."""
    last, seen, got = 0.0, set(), []
    while True:
        tree = tree_now()
        got = [(n, ws) for n, ws in browser_windows(tree, browser_pid()) if n["id"] not in before]
        new = {n["id"] for n, _ in got} - seen
        if new:
            seen |= new
            person.ours |= new
            last = time.monotonic()
        # (one that took the focus: it goes back where it was)
        person.look(tree, fresh=next((n["id"] for n, _ in got if n["id"] in new and n.get("focused")), None))
        code = proc.poll()
        if code is not None and (len(got) >= want or (got and time.monotonic() - last >= BROWSER_SETTLE)
                                 or (not got and (seen or code != 0))):
            return got, bool(seen)
        if time.monotonic() >= end:
            return got, bool(seen)
        SLEEP(STEP)


def put_browser(kept, got):
    """The new windows to the kept desktops in order: ([(container id, kept window)], how many could not be moved).
    More windows: left where they are; fewer: nothing to do."""
    done, not_placed = [], 0
    for w, (n, ws) in zip(kept, got):
        if w["workspace"] and ws != w["workspace"] and not place(n["id"], w["workspace"]):
            log("fail", "NOT_PLACED", "browser")
            not_placed += 1
        done.append((n["id"], w))
    return done, not_placed


def open_browser(kept, person, count):
    """The other browser for all its kept windows: the launcher at most once. [(container id, kept window)] opened.
    Nothing here makes a window "not opened"."""
    wait_unlocked()
    if not settings()["restore"]:
        raise Stop()
    end = time.monotonic() + BROWSER_WAIT
    tree = tree_now()
    person.look(tree)
    if browser_pid() is not None:       # (with or without a window yet)
        count["already"] += len(kept)
        return []
    if not browser_installed():
        log("ok", "BROWSER_NOT_INSTALLED", f"{len(kept)} windows dropped")
        count["dropped"] += len(kept)
        return []
    before = {n["id"] for n, _, _ in in_order(tree)}
    try:
        proc = start_browser(kept[0]["workspace"])
    except (OSError, subprocess.SubprocessError) as e:
        log("fail", "NOT_STARTED", f"browser {errno.errorcode.get(getattr(e, 'errno', None), 'ERR')}")
        return []
    CHILDREN.append(proc)
    got, seen = wait_browser(proc, before, person, len(kept), end)
    if not got:
        if seen:
            log("ok", "BROWSER_CLOSED")
        else:
            log("fail", "NO_WINDOW", "browser")
            if proc.poll() in (None, 0):    # (it may still come)
                LATE.append((proc, list(kept)))
        return []
    done, not_placed = put_browser(kept, got)
    count["opened"] += len(done)
    count["not_placed"] += not_placed
    return done


def adopt_browser(item, tree):
    """A browser whose window had not come in time (LATE): to its desktops once its launcher has ended. How many."""
    proc, kept = item
    if proc.poll() is None:
        return 0
    pid = browser_pid()
    got = browser_windows(tree, pid)
    if not got:
        if pid is None:
            LATE.remove(item)
        return 0
    LATE.remove(item)
    done, _ = put_browser(kept, got)
    for con, w in done:
        if w["floating"]:
            desks.sway(f"[con_id={con}]", "floating", "enable")
    log("ok", "CAME_LATE", "browser")
    return len(done)


def finish(done, person):
    """Floating and full screen: what changes the size of the others, after they are all there."""
    for con, w in done:
        if w["floating"]:
            desks.sway(f"[con_id={con}]", "floating", "enable")
    person.look(tree_now())
    for con, w in done:
        if w["fullscreen"] and w["workspace"] not in ("", person.at[2]):    # (never over what the person looks at)
            desks.sway(f"[con_id={con}]", "fullscreen", "enable")
    person.look(tree_now())


def give_focus(con, w, person):
    desks.sway(f"[con_id={con}]", "focus")
    if w["fullscreen"]:
        desks.sway(f"[con_id={con}]", "fullscreen", "enable")
    person.at = focus_of(tree_now())    # (ours: not the person's doing)


def open_all(windows, left):
    """Opens these windows (clean ones). {"opened", "already", "failed", "not_placed", "touched"}. Stop and SwayGone
    pass. left: a list that starts with them all; what is open is taken out, so it always says what is not."""
    count = collections.Counter(opened=0, already=0, failed=0, not_placed=0)
    browsers = [w for w in windows if w["kind"] == "browser"]   # (last, and as one)
    for w in browsers:      # (never counted as not opened, and never kept apart)
        left.remove(w)
    wait_unlocked()
    tree = tree_now()
    person = Person(tree)
    there = collections.Counter(key_of(w) for w in snapshot(tree) or [])
    done = []
    for w in (w for w in windows if w["kind"] != "browser"):
        if there[key_of(w)] > 0:
            there[key_of(w)] -= 1
            count["already"] += 1
            left.remove(w)
            continue
        wait_unlocked()
        if not settings()["restore"]:
            raise Stop()
        tree = tree_now()
        person.look(tree)
        before = {n["id"] for n, _, _ in in_order(tree)}
        try:
            proc = START[w["kind"]](w["open"])
        except OpenAlready:
            log("ok", "VIEW_OPEN")
            count["already"] += 1
            left.remove(w)
            continue
        except (OSError, subprocess.SubprocessError) as e:
            log("fail", "NOT_STARTED", f"{w['kind']} {errno.errorcode.get(getattr(e, 'errno', None), 'ERR')}")
            count["failed"] += 1
            continue
        CHILDREN.append(proc)
        # Before its window is there (it takes longer to start than this). sway 1.12 has no command that takes a
        # no_focus rule away: it goes when sway reloads its settings or ends. Harm, bounded: at most MAX_WINDOWS rules
        # for each restore, each for one process number (they go up to 4 million), and a later program that got the same
        # number would only open without the keyboard's focus.
        desks.sway(f"no_focus [pid={proc.pid}]")
        n, tree = wait_window(proc, before, person)
        if n is None:
            log("fail", "NO_WINDOW", w["kind"])
            count["failed"] += 1
            if proc.poll() is None:
                LATE.append((proc, w))
            continue
        person.ours.add(n["id"])
        person.look(tree, fresh=n["id"])
        if n["ws"] != w["workspace"] and not place(n["id"], w["workspace"]):
            log("fail", "NOT_PLACED", w["kind"])
            count["not_placed"] += 1
        count["opened"] += 1
        left.remove(w)
        done.append((n["id"], w))
    finish(done, person)
    mine = next(((con, w) for con, w in done if w["focused"]), None)
    if mine is not None and not person.touched and not person.typed():
        give_focus(*mine, person)
    if browsers:
        opened = open_browser(browsers, person, count)
        finish(opened, person)
        theirs = next(((con, w) for con, w in opened if w["focused"]), None)
        if theirs is not None:
            if not person.touched and not person.typed():
                give_focus(*theirs, person)
        elif mine is not None and not person.touched and person.at[0] != mine[0]:
            give_focus(*mine, person)
    count["touched"] = int(person.touched)
    return dict(count)


CHILDREN = []           # the programs started here: ended ones are waited for (no zombies)


def reap():
    CHILDREN[:] = [p for p in CHILDREN if p.poll() is None]


def session_ended_well():
    """Told to end, or sway is gone: is it a log-out or a shutdown? With sway gone, only the log-out marker or a queued
    shutdown job says so. SIGTERM alone does not: after a crash of the desktop logind ends the session's programs with
    it a few seconds later, and the next login would open again what made it crash."""
    if front.sway_tree() is not None:
        return True             # (the desktop is there: whoever ended this program, it was not a crash)
    end = time.monotonic() + GONE_WAIT
    while True:
        if os.path.lexists(logout_marker()) or shutting_down():
            return True
        if time.monotonic() >= end:
            return False
        SLEEP(0.2)


DONE = b"done\n"        # in the marker: the restore ended, and the desktop has to hold for GUARD seconds more


def write_marker(text=b""):
    fd = os.open(marker(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        os.write(fd, text)
        os.fsync(fd)
    finally:
        os.close(fd)
    sync_folder(trace.state_dir())


def marker_done():
    try:
        with open(marker(), "rb") as f:
            return f.read(16) == DONE
    except OSError:
        return False


def restore(windows, how):
    """open_all with the marker around it, holding the restore lock. The counts, or None when the session ended.
    how "login": the marker stays (DONE) and follow() takes it away after GUARD seconds, so that a desktop that crashes
    because of what was opened does not do it at every login."""
    start = time.monotonic()
    ownfolders.makedirs(trace.state_dir())
    write_marker()
    log("start", "OPENING", f"{how}, {len(windows)} windows")
    left = list(windows)
    LATE.clear()
    try:
        got = open_all(windows[:MAX_WINDOWS], left)
        got["opened"] += adopt(left)    # (one that came while the others opened)
    except (Stop, KeyboardInterrupt) as e:
        if isinstance(e, KeyboardInterrupt) or session_ended_well():
            if how == "asked" and not os.path.lexists(logout_marker()):
                divide(windows, left)   # (this desktop goes on, and is recorded again)
            remove(marker())
        log("interrupted", "STOPPED", how, time.monotonic() - start)
        return None
    except SwayGone:
        if session_ended_well():
            remove(marker())
        log("fail", "SWAY_GONE", how, time.monotonic() - start)
        return None
    got["failed"] = len(left)
    dropped = got.pop("dropped", 0)
    if dropped:     # (the other browser is not there any more: its windows leave what is kept, quietly)
        windows = [w for w in windows if w["kind"] != "browser"]
    if divide(windows, left, bool(dropped)):
        remove(held_path())
    if how == "login":
        write_marker(DONE)
    else:
        remove(marker())
    bad = got["failed"] + got["not_placed"]
    log("partial" if bad else "ok", "RESTORED", f"{how}, " + ", ".join(f"{v} {k}" for k, v in sorted(got.items())),
        time.monotonic() - start)
    return got


def divide(windows, left, changed=False):
    """keep() what was opened and what was not; without the second file when all of them are open. When it cannot be
    written, recording stops (hold): the whole session is in its file still."""
    if not os.path.lexists(marker()) or (not left and not changed and not os.path.lexists(missing_path())):
        return True             # (no marker: the person said `forget`, `off` or `on` meanwhile)
    opened = list(windows)
    for w in left:
        opened.remove(w)
    if keep(opened, without_focus(left)):
        return True
    hold("missing", "what could not be opened could not be kept apart")
    return False


def failed_words(got):
    said = []
    if got["failed"]:
        said.append(f"{got['failed']} of your windows could not be opened. They are kept, and tried again at the next "
                    "login. To open them now, type in a terminal: osyr ui restore now. To drop them: osyr ui restore on")
    if got["not_placed"]:
        said.append(f"{got['not_placed']} opened, but not on the desktop where it was.")
    return " ".join(said)


# --- the start of the session ------------------------------------------------------------------------------------

def trial():
    """"none", "wait" (this system version is on trial and `update image confirm` is still checking it) or "unkept"."""
    from . import image, slots
    try:
        _, cur = slots.running()
    except (slots.SlotError, OSError):
        return "none"           # (the USB stick)
    t = image.read_trial()
    if not t or t["slot"] != cur:
        return "none"
    return "unkept" if t.get("state") == "unkept" else "wait"


def wait_layout():
    """screenlayout.py has put the screens back (its mark names this sway). Goes on without it after LAYOUT_WAIT."""
    end = time.monotonic() + LAYOUT_WAIT
    while time.monotonic() < end:
        if screenlayout.is_ready():
            return True
        pause(STEP)
    log("fail", "LAYOUT_NOT_SEEN")
    return False


def hold(what, why):
    """what: "trial" (lift() ends it when the version is kept) or "missing" (until now, on, forget or off)."""
    ownfolders.makedirs(screenlayout.run_dir())
    fd = os.open(held_path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(what)
    log("ok", "HELD", why)


def lift():
    """The new version was kept after all (`osyr update image keep`): recording goes on. The last session was not
    opened: its windows go to the file of those that are missing first, so recording does not write over them."""
    try:
        with open(held_path()) as f:
            what = f.read(16)
    except (OSError, ValueError):
        return False
    if what != "trial" or trial() != "none":
        return False
    windows = everything()[0]
    browsers = [w for w in windows if w["kind"] == "browser"]   # (never kept apart)
    windows = [w for w in windows if w["kind"] != "browser"]
    if windows and not keep(browsers, without_focus(windows)):
        return False
    remove(held_path())
    log("ok", "HOLD_LIFTED", f"{len(windows)} windows")
    if windows:
        say("The new version of the system is kept. The windows of your last session were not opened: they open at the "
            "next login, or now if you type in a terminal: osyr ui restore now", stays=True)
    return True


INTERRUPTED = ("Last time the desktop stopped while the windows of your last session were opening, or just after, so they "
               "were not opened again. To open them, type in a terminal: osyr ui restore now. To leave them and go on: osyr ui restore on")


def start():
    """Once, before anything is recorded. A word for the tests."""
    remove(held_path())
    s = settings()
    if s.get("bad"):
        log("fail", "SETTINGS_NOT_USED", "off")
    if not s["restore"]:
        return "off"
    wait_layout()
    windows, code = everything(tell=True)
    if os.path.lexists(marker()):
        write_marker()          # (no longer "done": it stays until the person decides)
        log("fail", "LAST_NOT_FINISHED")
        pause(6)                # (the notices' program is starting)
        say(INTERRUPTED, stays=True)
        return "interrupted"
    if not windows:
        return "nothing"
    end, t = time.monotonic() + TRIAL_WAIT, trial()
    if t == "wait":
        log("ok", "WAIT_TRIAL")
    while t == "wait" and time.monotonic() < end:
        pause(5)
        t = trial()
    if t != "none":
        hold("trial", "the new version is not kept")
        return "trial"
    end = time.monotonic() + SETTLE
    while time.monotonic() < end and not in_order(tree_now()):
        pause(STEP)
    with restore_lock(wait=WINDOW_WAIT) as had:
        if not had:
            return "busy"       # (the person's own `now` is at it)
        got = restore(windows, "login")
    if got is None:
        return "stopped"
    if failed_words(got):
        say(failed_words(got), stays=bool(got["failed"]))
    return "restored"


def subscribe():
    return subprocess.Popen(["swaymsg", "-m", "-r", "-t", "subscribe", '["window","workspace","shutdown"]'],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            env=display.env())


def own_session():
    """This is a person's program inside their own desktop."""
    return os.geteuid() != 0 and bool(os.environ.get("SWAYSOCK")) and os.environ.get("OSYR_HOME_LOCKED") != "1"


def watch(args=None, spawn=subscribe, retry=(1, 2, 5, 10, 30)):
    if not own_session():
        log("skip", "HOME_LOCKED" if os.environ.get("OSYR_HOME_LOCKED") == "1" else "NO_SESSION")
        return no_session()
    with locked("session-watch.lock") as had:
        if not had:
            return Result(code="ALREADY_RUNNING")
        signal.signal(signal.SIGTERM, on_term)
        signal.signal(signal.SIGHUP, on_term)
        guard = False
        try:
            try:
                guard = start() == "restored"
            except Stop:
                return Result(code="SESSION_ENDED")
            except SwayGone:
                return Result(code="SESSION_GONE")
            except Exception as e:  # noqa: BLE001 (recording goes on; a restore cut short left its marker)
                log("crash", "START_ERROR", trace.crash(e))
                say("The windows of your last session could not be opened. Try: osyr ui restore now", "critical")
            return follow(spawn, retry, guard)
        except Stop:
            return Result(code="SESSION_ENDED")
        finally:
            if guard and marker_done() and session_ended_well():
                remove(marker())


def follow(spawn, retry, guard=False):
    """guard: a restore has just ended; its marker goes when the desktop has held for GUARD seconds."""
    until = time.monotonic() + GUARD
    rec = Recorder(load()[0])
    rec.first = rec.event_at = rec.clock()      # one look now
    tries = 0
    while True:
        began = time.monotonic()
        try:
            p = spawn()
        except OSError as e:
            log("fail", "NO_SWAYMSG", type(e).__name__)
            return no_session()
        buf = b""
        try:
            while not rec.over:
                check_stop()
                # (at most a second at a time: a SIGTERM between the look above and the wait is not slept through)
                if select.select([p.stdout], [], [], min(1.0, rec.wait()))[0]:
                    chunk = os.read(p.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    buf = (buf + chunk)[-(1 << 20):]
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        rec.event(line.decode("utf-8", "replace"))
                if guard and time.monotonic() >= until:
                    guard = False
                    if marker_done():       # (else `osyr ui restore now` is at it)
                        remove(marker())
                    rec.first = rec.event_at = rec.clock()
                if rec.due():
                    reap()
                    try:
                        adopt()
                        rec.tick()
                    except Exception as e:  # noqa: BLE001 (it must not end for one)
                        log("crash", "WATCH_ERROR", trace.crash(e))
        finally:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                p.kill()
                p.wait(timeout=5)
        if rec.over or front.sway_tree() is None:
            return Result(code="SESSION_GONE")
        tries = 0 if time.monotonic() - began > 60 else tries + 1
        if 0 < tries <= 3:
            log("fail", "WATCH_ENDED", "the subscription ended")
        pause(retry[min(tries, len(retry) - 1)])
        rec.first = rec.event_at = rec.clock()      # (events may have been missed)


# --- the person's commands ---------------------------------------------------------------------------------------

def no_session():
    return fail("RESTORE_NO_SESSION", text="This works inside your own desktop: open a terminal there (Super+Return).")


def not_written(e):
    return fail("RESTORE_NOT_SAVED", text=f"It could not be changed: {why_not(e)}.")


def record_now():
    """After on and resume: what is open is kept at once (the watcher looks only when something changes)."""
    if own_session() and not os.path.lexists(marker()) and not os.path.lexists(held_path()):
        windows = snapshot()
        if windows is not None:
            store(windows)


def turn(on, paused, said, drop=False):
    """drop: what was not opened last time is left (`on`)."""
    try:
        store_settings(on, paused)
    except OSError as e:
        return not_written(e)
    try:
        if drop:
            remove(marker(), held_path(), missing_path())
        if not on:
            forget_files(whatever=True)
    except OSError as e:
        return fail("RESTORE_NOT_DELETED", text=f"It is {'on' if on else 'off'} now, but what was kept could not be "
                                                f"deleted: {why_not(e)}.")
    if on and not paused:
        record_now()
    return Result(True, "OK", {"on": on, "paused": paused}, text=said)


def on(args=None):
    return turn(True, False, "On: at login, your terminals (in their folders), the assistant's windows and the browser open "
                             "again where they were.", drop=True)


def off(args=None):
    return turn(False, False, "Off: nothing opens by itself at login, and what was kept is deleted.")


def pause_recording(args=None):
    if not settings()["restore"]:
        return fail("RESTORE_OFF", text="It is off: nothing is recorded. To turn it on: osyr ui restore on")
    return turn(True, True, "Paused: the windows kept until now open at the next login; changes are not recorded until "
                            "'osyr ui restore resume'.")


def resume(args=None):
    if settings()["restore"]:
        return turn(True, False, "Recording again.")
    return fail("RESTORE_OFF", text="It is off. To turn it on: osyr ui restore on")


def forget(args=None):
    try:
        forget_files()
    except OSError as e:
        return not_written(e)
    return Result(True, "OK", {"forgotten": True},
                  text="Forgotten. The next change of your windows is recorded again (to stop that: osyr ui restore off).")


WHY_NOT_USED = {"FILE_NEWER": "What is kept was written by a newer OSYR: it is left as it is, and nothing is recorded over "
                              "it (osyr ui restore forget deletes it).",
                None: ""}


def status(args=None):
    s = settings()
    windows, code = load()
    kinds = collections.Counter(w["kind"] for w in windows)
    held = (os.path.lexists(marker()) and not marker_done()) or os.path.lexists(held_path())
    left = len(missing())
    data = {"on": s["restore"], "paused": s["paused"], "terminals": kinds["terminal"], "views": kinds["view"],
            "browser": kinds["browser"],
            "not_opened": left, "held": held, "file": code or "OK"}
    lines = ["Opening your windows again at login: " + ("off" if not s["restore"] else "paused" if s["paused"] else "on")
             + "."]
    if s.get("bad"):
        lines.append("(Its settings file cannot be used, so it is off: osyr ui restore on, or off, writes it again.)")
    if code in (None, "MISSING"):
        lines.append(f"Kept: {kinds['terminal']} terminals, {kinds['view']} windows of the assistant's applications and "
                     f"{kinds['browser']} of the browser.")
    else:
        lines.append(WHY_NOT_USED.get(code, "What is kept cannot be used; the next change is recorded again."))
    if left:
        lines.append(f"{left} more could not be opened last time and are kept too: osyr ui restore now tries them again, "
                     "osyr ui restore on drops them.")
    if held and s["restore"]:
        lines.append("Nothing is recorded now: the windows of the last session were not opened. To open them: osyr ui "
                     "restore now. To leave them and go on: osyr ui restore on")
    return Result(True, "OK", data, text="\n".join(lines))


def now(args=None):
    if not own_session():
        return no_session()
    windows, code = everything(tell=True)
    if not windows:
        return fail("RESTORE_NOTHING", text=WHY_NOT_USED.get(code) or "There is nothing kept to open.")
    if not settings()["restore"]:
        return fail("RESTORE_OFF", text="It is off. To turn it on: osyr ui restore on")
    with restore_lock(wait=1.0) as had:
        if not had:
            return fail("RESTORE_BUSY", text="Your windows are being opened already.")
        signal.signal(signal.SIGTERM, on_term)
        signal.signal(signal.SIGHUP, on_term)
        got = restore(windows, "asked")
    if got is None:
        return fail("RESTORE_STOPPED", text="Stopped before the end.")
    words = f"{got['opened']} opened, {got['already']} open already."
    bad = failed_words(got)
    r = Result(not bad, "RESTORE_PARTIAL" if bad else "OK", got, text=(words + " " + bad).strip())
    return r


def register(parent):
    p = parent.add_parser("restore", help="open your windows again at login as they were: on, off, pause, forget, now")
    p.set_defaults(func=status)
    sub = p.add_subparsers(dest="restore_action", required=False)
    for name, fn, about in (("on", on, "turn it on (it is, unless you turned it off)"),
                            ("off", off, "turn it off and delete what is kept"),
                            ("status", status, "on or off, and how many windows are kept"),
                            ("pause", pause_recording, "keep what there is and record nothing more"),
                            ("resume", resume, "record again"),
                            ("forget", forget, "delete what is kept"),
                            ("now", now, "open what is kept and is not open already"),
                            ("watch", watch, "(desktop start) restore at the start, then record")):
        sub.add_parser(name, help=about).set_defaults(func=fn)
