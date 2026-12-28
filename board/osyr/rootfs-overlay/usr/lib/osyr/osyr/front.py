"""The window in front (docs/VOICE-ANYWHERE.md 3 and 4): which window the person had in front of them when a
request started, kept by the system and never by the model, and what the `front` tool answers about it.

- Watcher: the chat's thread that follows sway's window events and keeps, at every moment, the last focused window
  that is neither the chat's nor the floating prompt's (excluded_pids: their pids). freeze(how) copies it into a
  request (a key press, the start of speech, the prompt opened, Enter in the chat); freeze_fast(how) does the same
  without ever running a program (for a signal handler). Nothing else can set it: a program can at most make the chat
  freeze sway's real focus at that moment.
- describe(snapshot, sess, run, provider_local): the `front` tool's result. It reads nothing of the window itself:
  sway's tree, /proc and a Falken view's request file only say WHICH window it is; every piece of content comes from
  `run` (the agent's run_command), so every gate of an application call applies (the remote provider's question
  F.6, the send question after a vault fill, the outside-content mark at the end of the result).
- The frozen window is identified by sway's container id AND its pid (with the pid's start time) AND its app id: any
  of them different when it is read, and it is FRONT_GONE.
- Never content: OSYR's own private windows (vault, secrets, call video, the meeting question, a floating prompt the
  chat did not start), the lock, terminals, the box's windows, a private Firefox window. A program's title only for a
  local provider, and never for a browser's or the box's window.
- Results carry a closed vocabulary (codes, kinds, OSYR's own application names); traces carry codes only: never a
  title, a page's text, an address or a path.

The bench (bench/driver.py setup.front, setup.away) has no sway: OSYR_TEST_FRONT and OSYR_TEST_AWAY are honoured only
inside the bench's test session (test_mode), never in a person's session.
"""
import json
import os
import re
import signal
import stat
import subprocess
import threading
import time
from typing import NamedTuple

FRONT_SIGNAL = signal.SIGRTMIN + 6   # osyr-voice start -> the chat: freeze the window in front now (push to talk)

SELF_APP_IDS = ("osyr-ask",)   # the floating prompt; the real one is excluded by its pid (excluded_pids)
OWN = ("falken-passwords", "osyr-secret", "osyr-call-video", "osyr-meeting-ask", "osyr-ask")
# A window of another program may choose any app id (etc/sway/config): an id of OSYR's or Falken's that is not proven
# to be the program it names (a browser tab's engine, a view's process) is treated as OSYR's own: never read
OWN_PREFIXES = ("falken-", "osyr-")
FIREFOX_APP_IDS = ("osyr-browser", "osyr-other-browser", "firefox", "firefox-esr", "org.mozilla.firefox")   # = passwords/daemon.py
VIEW_APP_ID = "falken-view"
BROWSER_TAB = re.compile(r"falken-browser\.(t[1-9][0-9]{0,8})")
BOX_COMMS = ("conmon", "crun", "runc", "catatonit", "podman", "slirp4netns")
# A program whose title is never given (a browser's title is the page's: it may be what the person typed in a field)
BROWSERISH = re.compile(r"firefox|chrom|browser|brave|epiphany|webkit|opera|vivaldi|qutebrowser|falkon|midori|"
                        r"librewolf|^cog$|navigat|edge", re.I)
TERMINALS = re.compile(r"foot|xterm|kitty|alacritty|konsole|terminal|tilix|rxvt|wezterm|^st$|sakura|terminology", re.I)
VIEW_CODE = "from falken import view"     # (osyr/falkencli.py: the view's window runs python -I -c <this...> <app>)
GUARDS = ("prompt", "show", "window", "secret", "video")   # onscreen codes that refuse; "browser" goes on (15.2)
RETRY = (1, 2, 5)              # seconds before the subscription is started again after it ended
LINE_MAX = 1 << 20             # one event of sway's (a longer line is skipped whole)
REQUEST_MAX = 64 << 10         # a view's request file
TITLE_MAX = 200
NAME_MAX = 60
ARG_KEY = re.compile(r"[a-z][a-z0-9_]{0,40}")
CAP_NAME = re.compile(r"[a-z][a-z0-9_-]{0,40}")
TEST_CON = -1                  # the container id of the bench's pretend window

SWAYMSG = "/usr/bin/swaymsg" if os.path.exists("/usr/bin/swaymsg") else "swaymsg"
PROC = "/proc"

CODES = ("OK", "FRONT_NONE", "REPEATED", "FRONT_LOCKED", "FRONT_GUARDED", "FRONT_GONE", "FRONT_OWN",
         "FRONT_MISMATCH", "FRONT_NOT_ALLOWED", "FRONT_TERMINAL", "FRONT_NO_READER", "USER_DECLINED", "NOT_SENT")
KINDS = ("own", "browser", "firefox", "view", "terminal", "box", "program")
HINTS = {
    "FRONT_NONE": "No other window was in front: the user was in the chat. Ask them which window they mean.",
    "REPEATED": "You already looked at the window in front in this turn (the answer is above). Do not look again: "
                "answer the user with what you have.",
    "FRONT_LOCKED": "The screen is locked: nothing on it is read. Tell the user.",
    "FRONT_GUARDED": "Something private is on the screen, so the window in front is not read. Tell the user.",
    "FRONT_GONE": "The window that was in front has closed.",
    "FRONT_OWN": "A window of OSYR's own that the assistant does not read.",
    "FRONT_MISMATCH": "The browser tab in front is not the one OSYR reads; ask the user to click it and ask again.",
    "FRONT_NOT_ALLOWED": "Firefox is not open to the assistant; the user can allow it: osyr browser engine",
    "FRONT_TERMINAL": "A terminal: OSYR does not read terminals for you. The user can hear it with Super+R.",
    "FRONT_NO_READER": "OSYR has no reader for this program. If the user wants it looked at, they can type /look.",
}


class Snapshot(NamedTuple):
    """What is frozen into a request: built from sway's events and tree only, never from text. The title stays in
    memory (the Firefox check, a local provider's answer about a program): it is never logged."""
    con: int
    pid: int
    start: object        # the pid's start time (/proc/PID/stat field 22), None when it could not be read
    app_id: str
    klass: str           # X11 class (Xwayland), "" for a Wayland window
    workspace: str
    output: str
    title: str
    at: float            # time.monotonic() when it was taken
    how: str             # "key" | "vad" | "prompt" | "typed" | "fallback"
    in_chat: bool = False   # the chat's own window had the focus when it was frozen (3.3: then the turn is not away)


# --- /proc, through PROC (the tests point it at a pretend one) ---------------------------------------------------

def _read(pid, name, limit=1 << 16):
    try:
        with open(os.path.join(PROC, str(int(pid)), name), "rb") as f:
            return f.read(limit)
    except (OSError, ValueError, TypeError):
        return None


def _stat(pid):
    raw = _read(pid, "stat")
    if not raw:
        return None
    text = raw.decode("utf-8", "replace")
    try:
        return text[text.rindex(")") + 2:].split()
    except ValueError:
        return None


def start_time(pid):
    """The process's start time (field 22 of /proc/PID/stat), or None."""
    f = _stat(pid)
    try:
        return int(f[19]) if f else None
    except (IndexError, ValueError):
        return None


def parent(pid):
    f = _stat(pid)
    try:
        return int(f[1]) if f else None
    except (IndexError, ValueError):
        return None


def comm(pid):
    raw = _read(pid, "comm", 64)
    return raw.decode("utf-8", "replace").strip() if raw else ""


def cmdline(pid):
    raw = _read(pid, "cmdline")
    return [a.decode("utf-8", "replace") for a in raw.split(b"\0")[:-1]] if raw else []


def ancestors(pid, limit=64):
    out = []
    while pid and pid > 1 and pid not in out and len(out) < limit:
        out.append(pid)
        pid = parent(pid)
    return out


def children(pid):
    try:
        names = os.listdir(PROC)
    except OSError:
        return []
    return [int(n) for n in names if n.isdigit() and parent(int(n)) == pid]


# --- sway --------------------------------------------------------------------------------------------------------

def sway_tree():
    """sway's tree, or None."""
    try:
        p = subprocess.run([SWAYMSG, "-t", "get_tree", "-r"], stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=5)
        tree = json.loads(p.stdout) if p.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError, RecursionError):
        return None
    return tree if isinstance(tree, dict) else None


def is_window(n):
    return isinstance(n, dict) and n.get("type") in ("con", "floating_con") and not n.get("nodes") \
        and isinstance(n.get("id"), int) and bool(n.get("pid") or n.get("app_id") or n.get("window_properties"))


def kids(n):
    return [c for c in (n.get("nodes") or []) + (n.get("floating_nodes") or []) if isinstance(c, dict)]


def placed(tree):
    """Every window of the tree with (its workspace's name, its output's name)."""
    out, stack = [], [(tree, "", "", 0)]
    while stack:
        n, ws, o, depth = stack.pop()
        if depth > 64:
            continue
        if n.get("type") == "output":
            o = str(n.get("name") or "")
        if n.get("type") == "workspace":
            ws = str(n.get("name") or "")
        if is_window(n):
            out.append((n, ws, o))
        stack += [(c, ws, o, depth + 1) for c in kids(n)]
    return out


def focus_order(n, depth=0):
    """The windows under a node, the one focused last first (sway's 'focus' lists)."""
    if depth > 64:
        return
    by = {c["id"]: c for c in kids(n) if "id" in c}
    order = [i for i in (n.get("focus") or []) if i in by] + [i for i in by if i not in (n.get("focus") or [])]
    for i in order:
        c = by[i]
        if is_window(c):
            yield c
        else:
            yield from focus_order(c, depth + 1)


def visible_workspaces(tree):
    """The workspace shown on each screen, the focused screen's first."""
    out = []
    for o in kids(tree):
        if o.get("type") != "output" or o.get("name") == "__i3":
            continue
        wss = {w.get("id"): w for w in kids(o) if w.get("type") == "workspace"}
        shown = next((wss[i] for i in (o.get("focus") or []) if i in wss), None)
        if shown:
            out.append(shown)
    focused = next((w for w in out if any(n.get("focused") for n, _, _ in placed(w))), None)
    return ([focused] if focused else []) + [w for w in out if w is not focused]


def app_id_of(n):
    return str(n.get("app_id") or "")


def class_of(n):
    props = n.get("window_properties")
    return str(props.get("class") or "") if isinstance(props, dict) else ""


def snap_of(n, how, ws="", output="", in_chat=False):
    pid = n.get("pid")
    pid = pid if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 else 0
    return Snapshot(con=int(n["id"]), pid=pid, start=start_time(pid) if pid else None, app_id=app_id_of(n),
                    klass=class_of(n), workspace=ws, output=output, title=str(n.get("name") or "")[:1000],
                    at=time.monotonic(), how=how, in_chat=in_chat)


def _pids(fn):
    try:
        return set(fn() or ())
    except Exception:  # noqa: BLE001 (an exclusion that cannot be told: nothing excluded is wrong, all is safer)
        return None


def query(excluded_pids, how="fallback", tree=None, chat_pids=None):
    """One get_tree: the focused window if it is not excluded; else (the chat or the prompt has the focus) the window
    focused last on a visible workspace that is not excluded. None when there is none (or no sway)."""
    return query_both(excluded_pids, how, tree, chat_pids)[0]


def query_both(excluded_pids, how="fallback", tree=None, chat_pids=None):
    """query(), and whether the chat's own window has the focus: (snapshot or None, in_chat). in_chat is said also when
    there is no snapshot (the chat alone on the screen: review of 22 Dec 2026, MED1); when sway cannot be asked at all,
    the person is taken to be in the chat (as before the window was followed): never the prompt by default."""
    tree = sway_tree() if tree is None else tree
    if not isinstance(tree, dict):
        return None, True
    excluded = _pids(excluded_pids) if callable(excluded_pids) else set(excluded_pids or ())
    if excluded is None:
        return None, True
    chat = _pids(chat_pids) if callable(chat_pids) else excluded
    where = {id(n): (ws, o) for n, ws, o in placed(tree)}
    focused = next((n for n, _, _ in placed(tree) if n.get("focused")), None)
    in_chat = focused is not None and focused.get("pid") in (chat or set())
    if focused is not None and focused.get("pid") not in excluded:
        return snap_of(focused, how, *where.get(id(focused), ("", "")), in_chat=in_chat), in_chat
    for ws in visible_workspaces(tree):
        for w in focus_order(ws):
            if w.get("pid") not in excluded:
                return snap_of(w, how, *where.get(id(w), ("", "")), in_chat=in_chat), in_chat
    return None, in_chat


FRONT_ENV = "OSYR_FRONT_WINDOW"   # (= app.FRONT_ENV)


def to_env(s):
    """The frozen window as one environment value for the commands the chat runs (`osyr app move front`: app.py
    FRONT_ENV): its container id, pid, the pid's start time and its app id or X11 class, never its title; "none"
    without one."""
    if s is None:
        return "none"
    return json.dumps({"con": s.con, "pid": s.pid, "start": s.start, "app_id": s.app_id, "klass": s.klass})


def from_env(raw):
    """to_env's value as a Snapshot (still_there checks it again), or None."""
    try:
        d = json.loads(raw)
        return Snapshot(con=int(d["con"]), pid=int(d["pid"]), start=d.get("start"), app_id=str(d.get("app_id") or ""),
                        klass=str(d.get("klass") or ""), workspace="", output="", title="", at=0.0, how="env")
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def still_there(s, tree=None):
    """The live node of the frozen window (with "workspace" and "output"), only if sway's container id, its pid, the
    pid's start time AND its app id (or X11 class) are all still the same; else None."""
    if s is None:
        return None
    if s.con == TEST_CON:
        return test_node(s)
    if not s.pid or s.start is None:
        return None
    tree = sway_tree() if tree is None else tree
    if not isinstance(tree, dict):
        return None
    for n, ws, o in placed(tree):
        if n.get("id") == s.con:
            if n.get("pid") != s.pid or app_id_of(n) != s.app_id or class_of(n) != s.klass:
                return None
            if start_time(s.pid) != s.start:
                return None
            return dict(n, workspace=ws, output=o)
    return None


# --- What kind of window -----------------------------------------------------------------------------------------

def browser_tabs_pids():
    """{tab: (pid, start)} from the Falken browser's list of tabs ($XDG_RUNTIME_DIR/falken/browser/tabs.json, a
    private folder of this user's): only the ids and the pids, nothing of the pages."""
    base = os.environ.get("XDG_RUNTIME_DIR")
    if not base:
        return {}
    d = os.path.join(base, "falken", "browser")
    try:
        st = os.lstat(d)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
            return {}
        fd = os.open(os.path.join(d, "tabs.json"), os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as f:
            data = json.loads(f.read(1 << 20))
    except (OSError, ValueError, RecursionError):
        return {}
    out = {}
    for t in (data.get("tabs") if isinstance(data, dict) else None) or []:
        if isinstance(t, dict) and isinstance(t.get("id"), str) and isinstance(t.get("pid"), int) \
                and not isinstance(t.get("pid"), bool):
            out[t["id"]] = (t["pid"], t.get("start") if isinstance(t.get("start"), int) else None)
    return out


def falken_names():
    try:
        from . import falkencli
        return falkencli.names()
    except Exception:  # noqa: BLE001
        return set()


def view_app(pid):
    """The application a Falken view's window shows: the last argument of its program (the foot window's child,
    `python -I -c '...from falken import view...' <app>`), when it is an installed application; else None."""
    if comm(pid) != "foot":
        return None
    for c in children(pid):
        argv = cmdline(c)
        if len(argv) < 3:
            continue
        ours = ("-c" in argv and any(VIEW_CODE in a for a in argv)) or argv[1:3] == ["-m", "falken.view"] \
            or (len(argv) > 3 and argv[2:4] == ["-m", "falken.view"])
        if ours and argv[-1] in falken_names():
            return argv[-1]
    return None


def in_box(pid):
    """Whether the process runs in the box (one of its ancestors is the container's monitor or runtime)."""
    return any(comm(p) in BOX_COMMS for p in ancestors(pid)[1:])


def clean_name(text, n=NAME_MAX):
    t = " ".join("".join(c if c.isprintable() else " " for c in str(text or "")).split())
    return t if len(t) <= n else t[:n - 1] + "…"


def program_name(n, box=False):
    """The program's name as OSYR's own list of applications says it ('osyr app list': a desktop entry's name), or
    None when it is in none."""
    want = {x.lower() for x in (app_id_of(n), class_of(n)) if x}
    if not want:
        return None
    try:
        from . import app
        if box:
            from . import box as box_mod
            apps = box_mod.apps()
        else:
            apps = app.system_apps()
        for a in apps:
            ids = {str(a.get("id") or "").lower(), str(a.get("id") or "").lower().split(".")[-1]}
            try:
                ids.add(app.binary(a).lower())
            except Exception:  # noqa: BLE001
                pass
            if want & (ids - {""}):
                return clean_name(a.get("name")) or None
    except Exception:  # noqa: BLE001 (no list: no name)
        return None
    return None


def classify(n):
    """(kind, info) of a live window: info has "app" (OSYR's name for it, or None) and, by kind, "tab" (a browser
    tab's id) or "view" (the application a view shows)."""
    if n.get("test") is not None:
        return test_classify(n["test"])
    app_id, klass = app_id_of(n), class_of(n)
    pid = n.get("pid") if isinstance(n.get("pid"), int) else 0
    if app_id in OWN or klass in OWN:
        return "own", {"app": None}
    m = BROWSER_TAB.fullmatch(app_id)
    if m:
        engine = browser_tabs_pids().get(m.group(1))
        if engine and engine[0] == pid and (engine[1] is None or engine[1] == start_time(pid)):
            return "browser", {"app": "browser", "tab": m.group(1)}
        return "own", {"app": None}
    if app_id == VIEW_APP_ID:
        shown = view_app(pid)
        return ("view", {"app": shown, "view": shown}) if shown else ("own", {"app": None})
    if app_id.startswith(OWN_PREFIXES) and app_id not in FIREFOX_APP_IDS:
        return "own", {"app": None}
    if pid and in_box(pid):
        return "box", {"app": program_name(n, box=True)}
    if app_id in FIREFOX_APP_IDS or klass in FIREFOX_APP_IDS:
        return "firefox", {"app": "firefox"}
    if comm(pid) == "foot" or TERMINALS.search(app_id) or TERMINALS.search(klass):
        return "terminal", {"app": None}
    return "program", {"app": program_name(n)}


def kind(node):
    """own, browser, firefox, view, terminal, box or program (4.2)."""
    return classify(node)[0]


# --- The bench's pretend window (bench/driver.py setup.front; never in a person's session) ------------------------

def test_mode():
    """Inside the bench's test session only: its doubles are mounted read-only at /run/osyr/doubles, which no program
    of a person's session can create (/run/osyr is the system's)."""
    d = "/run/osyr/doubles"
    return os.path.isdir(d) and not os.access(d, os.W_OK) and not os.access("/run/osyr", os.W_OK) \
        and os.path.isfile(os.path.join(d, "hw.py"))


def test_spec():
    if not test_mode():
        return None
    try:
        spec = json.loads(os.environ.get("OSYR_TEST_FRONT") or "null")
    except ValueError:
        return None
    return spec if isinstance(spec, dict) and spec.get("kind") in KINDS + ("none",) else None


def test_snapshot(how):
    spec = test_spec()
    if spec is None or spec.get("kind") == "none":
        return None
    return Snapshot(con=TEST_CON, pid=0, start=0, app_id=str(spec.get("app_id") or ""), klass="", workspace="3",
                    output="", title=str(spec.get("title") or ""), at=time.monotonic(), how=how,
                    in_chat=not test_away())


def test_away():
    return test_mode() and os.environ.get("OSYR_TEST_AWAY") == "1"


def test_node(s):
    spec = test_spec()
    if spec is None or spec.get("gone"):
        return None
    return {"id": TEST_CON, "pid": 0, "app_id": s.app_id, "name": s.title, "test": spec}


def test_classify(spec):
    k = spec["kind"]
    if k == "view":
        v = spec.get("view") if isinstance(spec.get("view"), dict) else {}
        return "view", {"app": v.get("app"), "view": v.get("app"), "request": v}
    if k == "browser":
        return "browser", {"app": "browser", "tab": None}
    if k == "firefox":
        return "firefox", {"app": "firefox"}
    if k in ("program", "box"):
        return k, {"app": clean_name(spec.get("app")) or None}
    return k, {"app": None}


def is_away(how, snapshot, watcher=None):
    """3.3: a voice, heard or prompt request whose person was not in the chat's window when it was frozen. Typed in
    the chat: never. (The bench's setup.away makes a typed turn away: it has no other way to be.)"""
    if test_away():
        return True
    if how not in ("voice", "heard", "prompt"):
        return False
    if snapshot is not None:
        return not snapshot.in_chat
    return not bool(getattr(watcher, "in_chat", False))


# --- The watcher -------------------------------------------------------------------------------------------------

class Watcher:
    """One per chat: a daemon thread on `swaymsg -t subscribe -m -r '["window"]'`, started again after it ends (1, 2,
    then 5 s). current is replaced whole, never changed in place: a signal handler may read it."""

    def __init__(self, excluded_pids, runner=subprocess.Popen, trace=None, chat_pids=None):
        self.excluded_pids = excluded_pids
        self.chat_pids = chat_pids
        self.runner = runner
        self.trace = trace or (lambda event, **kw: None)
        self.current = None
        self.in_chat = True       # the chat's own window has the focus now (until sway says otherwise: in the chat)
        self.running = False      # the subscription is up
        self.proc = None
        self.thread = None
        self.stopped = False

    def start(self):
        if self.thread is not None or test_mode():
            return
        self.thread = threading.Thread(target=self.loop, name="front-watcher", daemon=True)
        self.thread.start()

    def stop(self):
        self.stopped = True
        p = self.proc
        if p is not None:
            try:
                p.terminate()
            except OSError:
                pass

    def loop(self):
        tries = 0
        while not self.stopped:
            try:
                snap, in_chat = query_both(self.excluded_pids, "fallback",
                                           chat_pids=self.chat_pids or self.excluded_pids)
                if snap is not None:
                    self.current = snap
                self.in_chat = in_chat
                p = self.runner([SWAYMSG, "-t", "subscribe", "-m", "-r", '["window"]'], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, close_fds=True)
            except (OSError, ValueError) as e:
                self.trace("watch", what="died", error=type(e).__name__)
                p = None
            if p is not None:
                self.proc, self.running = p, True
                self.trace("watch", what="restarted" if tries else "started")
                error = self.follow(p)
                self.running = False
                self.trace("watch", what="died", error=error)
                try:
                    p.terminate()
                    p.wait(2)
                except (OSError, subprocess.SubprocessError):
                    pass
            if self.stopped:
                break
            time.sleep(RETRY[min(tries, len(RETRY) - 1)])
            tries += 1

    def follow(self, p):
        """Reads events until the stream ends: the error's class, or "ended"."""
        try:
            while True:
                line = p.stdout.readline(LINE_MAX)
                if not line:
                    return "ended"
                if not line.endswith(b"\n"):
                    while line and not line.endswith(b"\n"):
                        line = p.stdout.readline(LINE_MAX)
                    continue
                try:
                    self.event(json.loads(line.decode("utf-8")))
                except (UnicodeDecodeError, ValueError, RecursionError, TypeError, KeyError):
                    continue
        except (OSError, ValueError) as e:
            return type(e).__name__

    def event(self, ev):
        """One window event of sway's."""
        if not isinstance(ev, dict) or not isinstance(ev.get("container"), dict):
            return
        c, change = ev["container"], ev.get("change")
        if not isinstance(c.get("id"), int):
            return
        cur = self.current
        if change == "focus":
            excluded = _pids(self.excluded_pids)
            if excluded is None:
                return
            if c.get("pid") in excluded:
                chat = _pids(self.chat_pids) if self.chat_pids else excluded
                self.in_chat = c.get("pid") in (chat or set())
                return   # (keep the one before)
            self.in_chat = False
            self.current = snap_of(c, "key")
        elif change == "title" and cur is not None and c["id"] == cur.con:
            self.current = cur._replace(title=str(c.get("name") or "")[:1000])
        elif change == "close" and cur is not None and c["id"] == cur.con:
            self.current = None

    def freeze(self, how):
        """A copy of the window in front for a request, its time and how set; sway asked once when the subscription
        is not running (how then "fallback")."""
        if test_mode():
            return test_snapshot(how)
        if not self.running:
            snap, self.in_chat = query_both(self.excluded_pids, "fallback",
                                            chat_pids=self.chat_pids or self.excluded_pids)
            return snap
        cur, in_chat = self.current, self.in_chat
        return cur._replace(how=how, at=time.monotonic(), in_chat=in_chat) if cur is not None else None

    def freeze_fast(self, how):
        """freeze for a signal handler: two attribute reads and one tuple, never a program, a lock or a file."""
        cur, in_chat = self.current, self.in_chat
        return cur._replace(how=how, at=time.monotonic(), in_chat=in_chat) if cur is not None else None


# --- The front tool ----------------------------------------------------------------------------------------------

def norm(text):
    return " ".join(str(text or "").split()).casefold()


def title_starts(tab_title, window_title):
    """Whether a tab's title (as the browser lists it: spaced, cut with "…") is the start of the window's title."""
    t = norm(tab_title).rstrip("…").rstrip()
    return bool(t) and norm(window_title).startswith(t)


def view_request(app_name):
    """A view's request file ({"call", "args"}), read only if it is a plain file of this user's; None otherwise."""
    base = os.environ.get("FALKEN_RUNTIME") or (os.path.join(os.environ["XDG_RUNTIME_DIR"], "falken")
                                                if os.environ.get("XDG_RUNTIME_DIR") else None)
    if not base or not re.fullmatch(r"[a-z][a-z0-9_-]{0,40}", str(app_name or "")):
        return None
    try:
        fd = os.open(os.path.join(base, f"view-{app_name}.json"), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
                return None
            raw = f.read(REQUEST_MAX + 1)
        if len(raw) > REQUEST_MAX:
            return None
        req = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return None
    return req if isinstance(req, dict) else None


def request_words(app_name, req):
    """[app, capability, --name=value...] of a view's request, without "screen"; None when it is not one."""
    cap, args = req.get("call"), req.get("args") if req.get("args") is not None else {}
    if not isinstance(cap, str) or not CAP_NAME.fullmatch(cap) or not isinstance(args, dict):
        return None
    words = [app_name, cap]
    for k, v in args.items():
        if k == "screen" or v is None or v is False:
            continue
        if not isinstance(k, str) or not ARG_KEY.fullmatch(k):
            return None
        flag = "--" + k.replace("_", "-")
        if v is True:
            words.append(flag)
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            words.append(f"{flag}={v}")
        elif isinstance(v, str) and len(v) <= 2000:
            words.append(f"{flag}={v}")
        elif isinstance(v, (list, dict)):
            words.append(f"{flag}={json.dumps(v, ensure_ascii=False)}")
        else:
            return None
    return words


def risk_of(app_name, cap):
    try:
        from .agent import rules
        meta = rules.capability_meta(app_name, cap)
    except Exception:  # noqa: BLE001
        return None
    return meta.get(rules.RISK) if isinstance(meta, dict) else None


def is_locked():
    spec = test_spec()
    if spec is not None:
        return bool(spec.get("locked"))
    try:
        from . import lockscreen
        return lockscreen.is_locked()
    except Exception:  # noqa: BLE001 (fails closed, as the lock's own check)
        return True


def screen_guard():
    """onscreen.reason(): its code, or "unknown" when it cannot be told (fails closed)."""
    try:
        from .passwords import onscreen
        return onscreen.reason()
    except Exception:  # noqa: BLE001
        return "unknown"


def guard_why(code):
    try:
        from .passwords import onscreen
        return onscreen.why(code)
    except Exception:  # noqa: BLE001
        return "a password may be on the screen"


def own_result(code, kind=None, app=None, **data):
    hint = HINTS[code]
    if code == "FRONT_GUARDED" and data.get("why"):
        hint = f"Something private is on the screen ({data['why']}), so the window in front is not read. Tell the user."
    out = {"ok": False, "code": code, "data": dict(data), "hint": hint}
    if kind:
        out["data"]["window"] = {"kind": kind, "app": app}
    return out


def with_window(res, kind, app):
    """The reader's own result, with the window's kind and OSYR's name for it added (closed vocabulary)."""
    if not isinstance(res, dict):
        res = {"ok": False, "code": "APP_ERROR", "data": {}}
    res = dict(res)
    data = dict(res["data"]) if isinstance(res.get("data"), dict) else {}
    data["window"] = {"kind": kind, "app": app}
    res["data"] = data
    return res


def chars(res):
    try:
        return len(json.dumps(res.get("data"), ensure_ascii=False))
    except (TypeError, ValueError):
        return 0


def describe(snapshot, sess, run, provider_local):
    """The front tool's result (a dict, for Agent.handed -> to_model): 4.2. run(args) is the agent's run_command for
    this session (every application call goes through run_app). sess.front_called (cleared by the chat at the start
    of each turn) makes a second call in the same turn REPEATED. sess.front_trace gets the trace's fields (codes)."""
    trace = {"code": None, "kind": None, "app": None, "reader": None, "guard": None, "chars": 0}

    def done(res, reader=None):
        w = (res.get("data") or {}).get("window") if isinstance(res.get("data"), dict) else None
        trace.update(code=res.get("code") or ("OK" if res.get("ok") else "APP_ERROR"), reader=reader,
                     kind=(w or {}).get("kind"), app=app_field((w or {}).get("app")),
                     chars=chars(res) if res.get("ok") else 0)
        try:
            sess.front_trace = dict(trace)
        except AttributeError:
            pass
        return res

    if snapshot is None:
        return done(own_result("FRONT_NONE"))
    if getattr(sess, "front_called", False):
        return done(own_result("REPEATED"))
    try:
        sess.front_called = True
    except AttributeError:
        pass
    if is_locked():
        return done(own_result("FRONT_LOCKED"))
    guard = screen_guard()
    if guard and guard != "browser":
        trace["guard"] = guard
        return done(own_result("FRONT_GUARDED", why=guard_why(guard)))
    node = still_there(snapshot)
    if node is None:
        return done(own_result("FRONT_GONE"))
    k, info = classify(node)
    app = info.get("app")
    if k == "own":
        return done(own_result("FRONT_OWN", "own", None))
    if k == "terminal":
        return done(own_result("FRONT_TERMINAL", "terminal", None))
    if k == "box":
        return done(own_result("FRONT_NO_READER", "box", app or "a program"))
    if k == "program":
        res = own_result("FRONT_NO_READER", "program", app or "a program")
        title = clean_name(node.get("name"), TITLE_MAX)
        browserish = BROWSERISH.search(app_id_of(node)) or BROWSERISH.search(class_of(node))
        if provider_local and title and not browserish:
            res["data"]["title"] = title
            try:
                sess.from_app = ("front", "title")   # (a window's title is anyone's words: marked as outside content)
            except AttributeError:
                pass
        return done(res)
    if k == "view":
        req = info.get("request") if node.get("test") is not None else view_request(info.get("view"))
        words = request_words(info.get("view"), req) if isinstance(req, dict) and not req.get("close") else None
        if words is None:
            return done(own_result("FRONT_GONE"))
        if risk_of(words[0], words[1]) != "read":
            return done(own_result("FRONT_NO_READER", "view", app))
        return done(with_window(run(words), "view", app), f"{words[0]}.{words[1]}")
    if k == "browser":
        return done(*browser_front(node, info, run))
    if k == "firefox":
        return done(*firefox_front(node, snapshot, run))
    return done(own_result("FRONT_OWN", "own", None))


def passed_through(res):
    """F.6's no (USER_DECLINED) and the send question's (NOT_SENT): returned as they are."""
    return isinstance(res, dict) and res.get("code") in ("USER_DECLINED", "NOT_SENT")


def current_of(tabs_res):
    data = tabs_res.get("data") if isinstance(tabs_res, dict) and tabs_res.get("ok") else None
    tabs = data.get("tabs") if isinstance(data, dict) else None
    if not isinstance(tabs, list):
        return data, None, []
    now = [t for t in tabs if isinstance(t, dict) and t.get("current") is True]
    return data, (now[0] if len(now) == 1 else None), tabs


def browser_front(node, info, run):
    """A tab of the Falken browser in front (its app id names the tab and its pid is that tab's engine): read only if
    the browser says the tab it reads is that one (same place in its list of live tabs; with an "engine" said, cog)."""
    tabs_res = run(["browser", "tabs"])
    if passed_through(tabs_res):
        return with_window(tabs_res, "browser", "browser"), "browser.tabs"
    data, now, tabs = current_of(tabs_res)
    if now is None or (isinstance(data, dict) and data.get("engine") not in (None, "cog")):
        return own_result("FRONT_MISMATCH", "browser", "browser"), "browser.tabs"
    if node.get("test") is None:
        live = [t for t, (pid, start) in browser_tabs_pids().items()
                if start_time(pid) is not None and (start is None or start_time(pid) == start)]
        order = sorted(live, key=lambda t: int(t[1:]))
        if len(order) != len(tabs) or info.get("tab") not in order or now.get("tab") != order.index(info["tab"]) + 1:
            return own_result("FRONT_MISMATCH", "browser", "browser"), "browser.tabs"
    return with_window(run(["browser", "read"]), "browser", "browser"), "browser.read"


def firefox_front(node, snapshot, run):
    """Firefox in front: read only when the browser works on Firefox (its "engine"), the link's own window looked at
    last is the frozen one (same pid: "looked_pid"), and the current tab's title is the start of the window's title
    (a check only: the title never goes to the model). A private window has no current tab: FRONT_MISMATCH."""
    tabs_res = run(["browser", "tabs"])
    if passed_through(tabs_res):
        return with_window(tabs_res, "firefox", "firefox"), "browser.tabs"
    data, now, _ = current_of(tabs_res)
    data = data if isinstance(data, dict) else {}
    if data.get("firefox") is False:
        return own_result("FRONT_NOT_ALLOWED", "firefox", "firefox"), "browser.tabs"
    test = node.get("test") is not None
    if data.get("engine") != "firefox" or now is None \
            or (not test and (data.get("looked_pid") != snapshot.pid
                              or (not data.get("limited")   # (no yes to see the list: no title to compare here; the
                                  and not title_starts(now.get("title"), node.get("name"))))):   # read's own is)
        return own_result("FRONT_MISMATCH", "firefox", "firefox"), "browser.tabs"
    res = run(["browser", "read"])
    if not passed_through(res) and isinstance(res, dict) and res.get("ok") and not test:
        page = (res.get("data") or {}).get("title") if isinstance(res.get("data"), dict) else None
        live = still_there(snapshot)
        if live is None or not title_starts(page, live.get("name")):
            return own_result("FRONT_MISMATCH", "firefox", "firefox"), "browser.read"
    return with_window(res, "firefox", "firefox"), "browser.read"


# --- What the person sees, and the trace ---------------------------------------------------------------------------

FALKEN_APPS = ("notes", "agenda", "music", "photos", "mail", "news", "browser", "documents", "sheets", "slides",
               "contacts", "diagrams", "videos", "weather", "maps")


def app_field(app):
    """The trace's "app": an application of OSYR's own list, or "other"."""
    return app if app in FALKEN_APPS or app == "firefox" else ("other" if app else None)


def app_said(app, lang):
    from . import chatline
    names = chatline.APP_NAMES.get((lang or "en")[:2], chatline.APP_NAMES["en"])
    if app == "firefox":
        return "Firefox"
    return names.get(app) or chatline.APP_NAMES["en"].get(app) or (app.capitalize() if app in FALKEN_APPS else app)


LINES = {
    "FRONT_NONE": "no other window was in front", "REPEATED": "already looked in this request",
    "FRONT_LOCKED": "the screen is locked", "FRONT_GUARDED": "something private is on the screen",
    "FRONT_GONE": "the window has closed", "FRONT_MISMATCH": "the browser tab in front is not the one OSYR reads",
    "FRONT_NOT_ALLOWED": "Firefox is not open to the assistant",
}


def visible_line(result, lang):
    """The dim line every call leaves in the chat (4.3): "[looked at: Mail]", "[looked at: a terminal (not read)]",
    "[could not look: the screen is locked]"; OSYR's name of the application in the chat's language."""
    res = result if isinstance(result, dict) else {}
    code = res.get("code") or ("OK" if res.get("ok") else "")
    w = (res.get("data") or {}).get("window") if isinstance(res.get("data"), dict) else None
    w = w if isinstance(w, dict) else {}
    k, app = w.get("kind"), w.get("app")
    if code in LINES:
        return f"[could not look: {LINES[code]}]"
    if k == "terminal":
        return "[looked at: a terminal (not read)]"
    if k == "own":
        return "[looked at: a window of OSYR's own (not read)]"
    name = app_said(app, lang) if app in FALKEN_APPS or app == "firefox" else clean_name(app or "a program", 40)
    if code == "FRONT_NO_READER":
        return f"[looked at: {name} (not read)]"
    if code == "USER_DECLINED":
        return f"[not looked at: {name} (you said no)]"
    if code == "NOT_SENT":
        return f"[looked at: {name} (kept on this computer)]"
    if res.get("ok"):
        return f"[looked at: {name}]"
    return f"[could not look: {name} did not answer]"


def freeze_fields(snapshot, away):
    """The chat.log `front` event (10.1): no title, no pid, no id."""
    if snapshot is None:
        return {"how": None, "kind": None, "app": None, "age_s": None, "away": bool(away)}
    try:
        node = still_there(snapshot)
        k, info = classify(node) if node is not None else (None, {})
    except Exception:  # noqa: BLE001
        k, info = None, {}
    return {"how": snapshot.how, "kind": k, "app": app_field(info.get("app")),
            "age_s": round(max(0.0, time.monotonic() - snapshot.at), 1), "away": bool(away)}


def trace_fields(sess):
    """The chat.log `tool` event's fields for a front call (10.1): code, kind, app, reader, guard, chars."""
    t = getattr(sess, "front_trace", None)
    return dict(t) if isinstance(t, dict) else {}
