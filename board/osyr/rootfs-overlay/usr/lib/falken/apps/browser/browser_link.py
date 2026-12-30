"""The browser's link: the one place where OSYR Browser's extension and the Browser application meet.

The application (or the browser's launcher) starts it in the background when it needs it, and it ends by itself when
nothing needs it any more (its lifetime: Link.busy). It listens on two sockets in $XDG_RUNTIME_DIR/falken/browser, a
folder only this user can enter:

- control.sock, for the application, the chat, the launcher and the vault. Only this user's programs are answered:
      {"op": "pages", "tab": "f12"}                         the pages of that tab ("fx.<tab>.<doc>")
      {"op": "ask", "page": "...", "req": {...}, "timeout": 5}  one request to a page, and its answer
      {"op": "exposed", "origins": [...]}  whether a tab shows a page of a site the vault filled (Link.exposed)
      {"op": "forget"}                      forgets the filled sites (after the vault's list was emptied)
- engine.sock, for the native messaging host of the browser's extension (below).

A password the operating system's vault filled (an "autofill" request it sent here) is kept by the link while it
lives, and every copy of it, whole or in pieces of 4 characters or more, is replaced by "[hidden]" in every answer
of every page (hide_all): a page's own script may copy it into a text field, a hidden field or its text. That
catches plain copies only: a page of the filled site can still write the password encoded (reversed, spaced,
base64) for the agent to read. So the operating system marks every result of the browser after any fill (OSYR:
the agent's core, from the vault's list of fills), and "exposed" tells the vault whether a page of a filled site
may be on the screen (nothing then takes a picture of the screen for the agent). The filled sites are read again
from the vault's list (vault_filled_path) when the link starts, so a restart does not forget them; "forget"
empties the link's own list (the person's `osyr passwords forget-fills`).

The browser's host (docs/OTHER-BROWSER-PHASE-B.md, phase B). Only the native messaging
host of our extension (falken-browser-host) is accepted there, as the kernel and /proc show it: this user's
process, the system Python running exactly [python3, -IB, <host file>, <system manifest>, falken-browser@osyr.org],
whose parent is this person's running browser, its main process (its program the one of the image,
/usr/lib/osyr-browser, that folder and those above it root's and writable by nobody else, and its arguments exactly
the launcher's: no debugging or automation switch). The parent's and the host's start times are kept at accept and
checked again on every request (no pid reuse). One host at a time: a new host of the same Firefox replaces the
connected one (the extension connected again); a host of another Firefox is refused while the connected one lives. A Firefox page is
"fx.<tabId>.<doc>" (doc: the id the extension's background gave the document); its tab is "f<tabId>". Every answer is
masked (hide_all).

Grants (docs/FIREFOX-MAIN-PLAN.md, stage 3): the assistant reads or acts on a page of OSYR Browser only with a
grant the person gave at the chat's question. A grant is a tab, the origin it showed, the id of the request and a
kind ("read", or "act" which also reads); "list" (every tab's title and address) is a grant of the request alone. It
is kept here in memory, never on disk, and ends with the request ("revoke"), when the tab loads another origin (the
extension's "nav" event, and the origin is asked again before every request), after GRANT_LIFE seconds, when the chat
that made it ends, and with the host or this link. The requester is told apart by the kernel and /proc (requester):
the person's own terminal command (a terminal, no mark of the assistant in it or above it) and the vault's process are
served without a grant, the vault for its fill only; everything else needs the grant it names ("grant": <request id>).
No page has a content script until the link sends the extension {"grant": {tab, origin, fill}}; {"revoke": {tab}}
retires it. On control.sock:
      {"op": "tabinfo"} or (the chat only) {"op": "tabinfo", "tab": "f12"}   the tab in front: its id and origin
      {"op": "grant", "request": R, "kind": "read"|"act"|"list", "tab": "f12", "origin": O}   (the chat only)
      {"op": "revoke", "request": R}
      {"op": "firefox", "tabs": "person-open", "url": "https://..."}  -> {"ok": true} or {"ok": false, "error": CODE}
"person-open" is served only to the other browser's launcher (launcher_peer: the system Python whose command line is
[/usr/lib/osyr/osyr-other-browser, --open|--link, ADDRESS] or [/usr/lib/osyr/osyr-other-browser, ADDRESS], ADDRESS
being url once made ASCII as the launcher makes it, with no OSYR_CHAT_SESSION in its environment): NOT_THE_LAUNCHER
otherwise. Then TOO_MANY above OPENS_MAX in OPENS_WINDOW seconds (every one that passed that check counts, but not the
same process asking the same again after HOST_GONE), BAD_ADDRESS for a url the link's own rule refuses, HOST_GONE with
no host. A program of this user's can make a process that looks like the launcher, the chat or the vault: it is outside
what this protects against (accepted, ruling 5).

The browser's tabs, for the application, on control.sock with the same peer check.
Opening ("create") needs no grant; "switch", "close", "go", "back", "forward" and "reload" need an "act" grant of the
tab they move; "list" without a "list" grant answers with "limited": true, "count" and only the tab in front (its id and
site, no title) and the tabs the request already has a grant for:
      {"op": "firefox", "tabs": "list"}                           the browser's tabs
      {"op": "firefox", "tabs": "switch"|"close", "tab": "f12"}
      {"op": "firefox", "tabs": "create", "url": "https://...", "active": true}
      {"op": "firefox", "tabs": "go", "tab": "f12", "url": "https://..."}
      {"op": "firefox", "tabs": "back"|"forward"|"reload", "tab": "f12"}
  each with an optional "timeout" (seconds, at most 30). The answer is {"ok": true, "answer": {...}} or {"ok": false,
  "error": CODE}: SETTING_OFF when the image has no OSYR Browser (firefox_on); NOT_GRANTED; HOST_GONE only
  when no host is connected (with "last" and "watching", below); HOST_STALLED when the connected host does not read
  what is sent to it; TIMEOUT when it does not answer in time; BAD_REQUEST, BAD_ADDRESS, BAD_ANSWER, or the host's or the extension's own code. Addresses are http(s) only
  here too (the same rule as the host's and the background's). What
  the host answers is rebuilt here with only the known keys: a tab list is {"ok": true, "tabs": [{"tab": "f12",
  "window": int, "index": int, "title": str, "url": str, "active": bool, "discarded": bool}], "current": "f12"|null,
  "last": "firefox"|null, "watching": bool, "pid": <Firefox's pid>}; an entry of any other shape (a tab of a private window
  the extension should never list carries "incognito") is left out, and titles and addresses are masked (hide_all).
  "last" is "firefox" once sway's window focus events said the browser's window was looked at, while the browser is there
  (Link.tend_watch: /usr/bin/swaymsg, started again with a growing wait when it ends): a window with the app id
  osyr-browser AND the pid of the connected host's Firefox; null when no such event came since, that window closed or
  is not that process's any more, or no watcher runs ("watching": false; then who asks looks at sway's tree itself).
  With no host connected, a HOST_GONE answer's "last" is "firefox" when that window had the browser's app id and its
  process still runs (the browser between two hosts, or its host crashed).

Whatever the host says is cleaned of lone UTF-16 surrogates (U+FFFD in their place) before it is used or written on;
an answer that still cannot be written as UTF-8 is written with them replaced, never dropped silently.

Run as a program: python3 browser_link.py
"""
import errno
import json
import os
import pwd
import re
import select
import socket
import stat
import subprocess
import sys
import threading
import time
import urllib.parse

LINE_MAX = 4 << 20   # bytes of one line
IDLE_END = 15        # seconds with nothing to do (Link.busy) and no request before it ends
HELLO_WAIT = 5       # seconds the host has to say hello
DEPTH = 8            # parents walked up from a process
LOG_MAX = 64 * 1024  # bytes of browser-link.log (then .old)
EVENTS = {"start", "end", "ask_failed", "engine_linked", "engine_refused",
          "engine_gone", "engine_dropped", "open_refused", "grant", "grant_refused", "grant_ended",
          "placed", "place_kept", "place_refused"}

# --- Grants (docs/FIREFOX-MAIN-PLAN.md, stage 3) ---
GRANT_LIFE = 600           # seconds a grant may live even if its request never says it ended
PERSON_LIFE = 60           # seconds the reader stays in a tab the person's own command read
GRANTS_MAX = 64
REQUEST_ID = re.compile(r"[0-9a-f]{32}")
GRANT_KINDS = ("read", "act", "list")
READ_OPS = ("hello", "url", "title", "read", "find", "item", "revealed")   # (every other page op acts)
FILL_OPS = ("hello", "login", "autofill")   # what the vault's process may ask of a page
VAULT_FILE = "/usr/lib/osyr/osyr-vault"
CHAT_NAME = "osyr-chat"
OSYR_PROGRAM = "/usr/bin/osyr"
APP_ROOTS = ("/usr/lib/falken/", "/usr/lib/osyr/")   # (the image's own programs: root's, read-only)
ENDED_MAX = 256              # ended requests remembered, so that a late grant of one is refused
# What marks a process the assistant started (browser_app.ASSISTANT_ENV and the core's own marks; the tests tie them)
ASSISTANT_MARKS = ("OSYR_CHAT_SESSION", "OSYR_CHAT_REMOTE", "FALKEN_REQUEST", "FALKEN_TYPED", "FALKEN_ASSISTANT",
                   "FALKEN_GRANT", "FALKEN_GRANT_FD")

# --- The other browser's host (docs/OTHER-BROWSER-PHASE-B.md 1.3) ---
PYTHON = "/usr/bin/python3"
HOST_FILE = "/usr/lib/falken/apps/browser/falken-browser-host"
HOST_MANIFEST = "/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json"
EXT_ID = "falken-browser@osyr.org"
FIREFOX_BASE = "/usr/lib/osyr-browser"   # (the browser in the image: osyr/other_browser.py BROWSER_DIR)
FIREFOX_UID = 0            # its files and every folder above them are root's
FIREFOX_TOP = "/"          # (the folder the check starts at; only the tests set another)
FIREFOX_PROGRAM, FIREFOX_BIN = "osyr-browser", "osyr-browser-bin"   # (the stub, and what it becomes)
BROWSER_PLACE = 800   # (osyr/memorder.py TAB_SHOWN: a web browser's place when memory runs out; browser_place)
FIREFOX_APP_ID = "osyr-browser"   # (the launcher's window name: osyr/other_browser.py APP_ID)
# The one address the launcher may give Firefox (osyr/other_browser.py SITE and check_address; the tests tie them)
FIREFOX_SITE = re.compile(r"https?://(\[[0-9a-fA-F:.]+\]|[A-Za-z0-9._-]+)(:\d{1,5})?([/?#][\x21-\x7e]*)?")   # (_: names on a home network)
# The names a browser process may have in its environment besides the launcher's own (other_browser.launched_name):
# those the browser sets for itself when it restarts itself (seen in /proc/PID/environ of 153.9.0esr after a restart;
# toolkit/xre/nsAppRunner.cpp). Left out on purpose, although a restart sets them too: XRE_PROFILE_PATH and
# XRE_PROFILE_LOCAL_PATH (they choose another profile, over --profile), SELECTABLE_PROFILE_RESET_PATH and
# SELECTABLE_PROFILE_RESET_STORE_ID (profiles too), XUL_APP_FILE and XRE_BINARY_PATH (another program or its own
# code). A restarted browser is refused by its arguments anyway (they are not the launcher's).
BROWSER_RESTART_ENV = frozenset((
    "MOZ_APP_RESTART", "MOZ_APP_SILENT_START", "MOZ_ASSUME_USER_NS", "MOZ_LAUNCHED_CHILD", "NO_AT_BRIDGE",
    "XRE_RESTARTED_BY_PROFILE_MANAGER", "XRE_START_OFFLINE", "__GL_ALLOW_FXAA_USAGE", "mesa_glthread"))
FIREFOX_ENV_EXTRA = ()   # (only the tests name variables here: their stand-in's own)
# The launcher's module (it says which names it starts the browser with), in this file's own tree
LAUNCHER_MODULE_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
                                                    "osyr", "osyr"))
_launcher = [None]
LAUNCHER_FILE = "/usr/lib/osyr/osyr-other-browser"   # (the only one served a "person-open": launcher_peer)
LAUNCHER_MODES = (b"--open", b"--link")
SESSION_ENV = "OSYR_CHAT_SESSION"   # (the assistant's tools carry it: osyr/other_browser.py SESSION_ENV)
ENVIRON_MAX = 4 << 20      # bytes of a launcher's environment read (a longer one is refused)
OPENS_MAX, OPENS_WINDOW = 8, 10.0   # person-opens of the launcher taken in any OPENS_WINDOW seconds
OPEN_WAIT = 5              # seconds the host is waited for a person-open
# The only codes a person-open answers with: what the host (falken-browser-host) and the extension can say to a
# "create", and the link's own. Any other word the host sends is BAD_ANSWER (the code ends in the launcher's log,
# which problem reports send).
OPEN_CODES = {"BAD_REQUEST", "UNKNOWN_OP", "BAD_ADDRESS", "BUSY", "TOO_BIG", "BAD_ANSWER", "TAB_FAILED",
              "HOST_GONE", "HOST_STALLED", "TIMEOUT"}
HOST_LINE_MAX = 8 << 20    # bytes of one line from the host (an answer to a read)
HOST_HELLO_MAX = 1024
FX_PAGE = re.compile(r"fx\.(0|[1-9][0-9]{0,9})\.([0-9a-f]{32})")   # (ASCII digits, no leading zero: the app's rule)
FX_TAB = re.compile(r"f(0|[1-9][0-9]{0,9})")
FX_DOC = re.compile(r"[0-9a-f]{32}")
FX_TABS_MAX = 2000
FX_DOCS_MAX = 16
FX_URL_MAX = 8192
FX_INT_MAX = (1 << 31) - 1
FX_VERSION = re.compile(r"[0-9]{1,5}(\.[0-9]{1,5}){0,3}")
FX_CODE = re.compile(r"[A-Z][A-Z_]{0,39}")
# The tab operations the application may ask for (docs/OTHER-BROWSER-PHASE-B.md 1.2; "discard" is not the app's)
FX_APP_OPS = {"list", "switch", "close", "create", "go", "back", "forward", "reload"}
FX_APP_NEEDS_TAB = {"switch", "close", "go", "back", "forward", "reload"}
FX_APP_NEEDS_URL = {"create", "go"}
# The same address rule as the host's (falken-browser-host WEB) and the background's (rules.js webAddress)
FX_WEB = re.compile(r"[hH][tT][tT][pP][sS]?://[^\x00-\x20\x7f\\/?#@]+([/?#][^\x00-\x20\x7f\\]*)?")
FX_TITLE_MAX = 200
FX_LISTED_MAX = 500
FX_LIST_KEYS = {"tab", "window", "index", "title", "url", "active", "discarded"}
SWAY_LINE_MAX = 1 << 20   # bytes of one sway event read
SWAYMSG = "/usr/bin/swaymsg"   # (the system's, never one found in PATH)
WATCH_RETRY_FIRST, WATCH_RETRY_MAX = 1.0, 60.0   # seconds before the watcher is started again, doubling
HOST_SEND_WAIT = 2   # seconds a request may take to be written to the host (it does not read: HOST_STALLED)
LONE = re.compile("[\ud800-\udfff]")   # (a lone surrogate: after json.loads a pair is one character)
ESCAPED_SURROGATE = re.compile(rb"\\[uU][dD][89a-fA-F]")
EXPOSED_WAIT = 1.5   # seconds for the tab list when the vault asks whether a filled site is on show
SECRETS_KEPT = 20    # passwords the vault filled, hidden in every answer while the link lives
HIDDEN_MARK = "[hidden]"
PIECE = 4            # a copy of this many characters of a filled password, or more, is hidden too


def whole(v):
    """The same value with every lone UTF-16 surrogate replaced by U+FFFD (keys too): UTF-8 cannot carry one, and
    JSON from the other browser can (a page's title cut in the middle of an emoji, or written so on purpose)."""
    if isinstance(v, str):
        return LONE.sub("\ufffd", v)
    if isinstance(v, list):
        return [whole(x) for x in v]
    if isinstance(v, dict):
        return {whole(k): whole(x) for k, x in v.items()}
    return v


def json_line(obj):
    """One JSON line (UTF-8), lone surrogates replaced when there are any."""
    try:
        return json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n"
    except UnicodeEncodeError:
        return json.dumps(whole(obj), ensure_ascii=False).encode("utf-8") + b"\n"


# --- The browser in the image (the setting browser.engine.firefox is gone: grants, above, take its place) -----------

def firefox_on():
    """Whether the image has OSYR Browser: its program, root's and writable by nobody else."""
    return firefox_program_ok(os.path.join(FIREFOX_BASE, FIREFOX_PROGRAM), firefox_uid())


def running(pid):
    """Whether a process is there and not a zombie."""
    try:
        with open(f"/proc/{int(pid)}/stat") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
    except (OSError, ValueError, IndexError, TypeError):
        return False


def hide_in(text, secrets):
    """text with every copy of a filled password, whole or any piece of PIECE characters or more, in any case,
    replaced by HIDDEN_MARK. A page's own script can copy a password the vault filled into a text field, a hidden
    one or its text (a "show password" eye, a mirror): none of it may reach the agent."""
    if not secrets or not text:
        return text
    low = text.casefold()
    if len(low) != len(text):  # (a character whose case folding changes the length: whole matches only)
        low = text
    spans = []
    for s in secrets:
        sl = s.casefold() if len(s.casefold()) == len(s) else s
        size = min(len(sl), PIECE)
        for i in range(len(sl) - size + 1):
            piece = sl[i:i + size]
            at = low.find(piece)
            while at >= 0:
                spans.append((at, at + size))
                at = low.find(piece, at + 1)
    if not spans:
        return text
    spans.sort()
    out, last, start, end = [], 0, None, None
    for a, b in spans:
        if start is None:
            start, end = a, b
        elif a <= end:
            end = max(end, b)
        else:
            out += [text[last:start], HIDDEN_MARK]
            last, start, end = end, a, b
    out += [text[last:start], HIDDEN_MARK, text[end:]]
    return "".join(out)


def vault_filled_path():
    """The vault's list of the sites it filled in this session (OSYR: osyr passwords; one JSON string a line), or
    FALKEN_VAULT_FILLED."""
    return os.environ.get("FALKEN_VAULT_FILLED") or os.path.join(runtime_base(), "osyr", "passwords", "filled")


def vault_filled():
    """The origins in the vault's list (only a file of this user's)."""
    out = set()
    try:
        fd = os.open(vault_filled_path(), os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return out
    with os.fdopen(fd, encoding="utf-8") as fh:
        if os.fstat(fh.fileno()).st_uid != os.getuid():
            return out
        for line in fh:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if isinstance(o, str) and o:
                out.add(o)
    return out


def page_origin(answer):
    """The origin of the page that answered (the reader says location.origin; from its url otherwise)."""
    if not isinstance(answer, dict):
        return ""
    o = answer.get("origin")
    if isinstance(o, str) and o and o != "null":
        return o
    try:
        u = urllib.parse.urlsplit(str(answer.get("url") or ""))
        if u.scheme in ("http", "https") and u.hostname:
            port = u.port
            default = {"http": 80, "https": 443}[u.scheme]
            host = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
            return f"{u.scheme}://{host}" + (f":{port}" if port and port != default else "")
    except ValueError:
        pass
    return ""


def hide_all(value, secrets):
    """hide_in over every string of an answer (keys too), however deep."""
    if not secrets:
        return value
    if isinstance(value, str):
        return hide_in(value, secrets)
    if isinstance(value, list):
        return [hide_all(v, secrets) for v in value]
    if isinstance(value, dict):
        return {hide_in(k, secrets) if isinstance(k, str) else k: hide_all(v, secrets) for k, v in value.items()}
    return value


def runtime_base():
    base = os.environ.get("XDG_RUNTIME_DIR")
    if not base:
        raise SystemExit("no XDG_RUNTIME_DIR")
    return base


def browser_dir():
    return os.path.join(runtime_base(), "falken", "browser")


def private(d, make=True):
    """A real folder of this user's that nobody else can enter (made if missing); False if it is not."""
    if make:
        try:
            os.mkdir(d, 0o700)
        except FileExistsError:
            pass
    try:
        st = os.lstat(d)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not stat.S_IMODE(st.st_mode) & 0o077


def log_path():
    return os.path.join(os.environ.get("FALKEN_STATE") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "falken"), "browser-link.log")


def note(event, why=None):
    """One line in Falken's state folder (browser-link.log) for what happens on the link: it started or ended, the
    browser's host linked or was refused, a request to a page failed. Fixed words only, never an address, a title or what
    a page answered: a problem report counts them. Never fails the link."""
    if event not in EVENTS:
        return
    try:
        path = log_path()
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        try:
            if os.lstat(path).st_size > LOG_MAX:
                os.replace(path, path + ".old")
        except FileNotFoundError:
            pass
        entry = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event}
        if why:
            entry["why"] = why
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a") as fh:
            fh.write(json.dumps(entry) + "\n")
    except Exception:
        pass


def proc_stat(pid):
    """(parent, start time) of a process, or None when it is not there."""
    try:
        with open(f"/proc/{int(pid)}/stat") as fh:
            rest = fh.read().rsplit(")", 1)[1].split()
        return int(rest[1]), int(rest[19])
    except (OSError, ValueError, IndexError, TypeError):
        return None


def peer(sock):
    import struct
    pid, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
    return pid, uid


# --- The other browser's host: who may connect to engine.sock ------------------------------------------------------

def firefox_uid():
    """Whose the browser's files must be: root's."""
    return FIREFOX_UID


def firefox_profile():
    """The person's profile of the other browser, as its launcher gives it (osyr/other_browser.py profile_dir)."""
    return os.path.join(os.path.expanduser("~"), ".local", "share", "falken", "other-browser", "profile")


def cmdline(pid):
    """The arguments of a process (its /proc cmdline), or None."""
    try:
        with open(f"/proc/{int(pid)}/cmdline", "rb") as fh:
            raw = fh.read(1 << 16)
    except (OSError, ValueError):
        return None
    if raw.endswith(b"\0"):
        raw = raw[:-1]
    return raw.split(b"\0") if raw else []


def exe(pid):
    try:
        return os.readlink(f"/proc/{int(pid)}/exe")
    except (OSError, ValueError):
        return None


def browser_place(ff, proc="/proc"):
    """The browser's processes back at their place when memory runs out (BROWSER_PLACE): the launcher starts the
    browser there, and the browser writes 0 for itself as it starts, before it reads any setting, so the models would
    be ended before a tab (image 7 in the VM, 30 Dec 2026). Its main process first (what it starts from then on
    inherits it), then every process of this person whose program is in the browser's folder. Only ever raised. Its
    own later changes are off by policy (dom.ipc.processPriorityManager.enabled). (how many were raised, the first
    refusal's name in small letters or None)."""
    refused = []

    def raised(pid):
        try:
            with open(f"{proc}/{pid}/oom_score_adj") as fh:
                if int(fh.read().strip()) >= BROWSER_PLACE:
                    return False
        except (OSError, ValueError):
            return False
        try:
            with open(f"{proc}/{pid}/oom_score_adj", "w") as fh:
                fh.write(str(BROWSER_PLACE))
            return True
        except OSError as e:
            refused.append((errno.errorcode.get(e.errno) or "error").lower())
            return False
    n = int(raised(int(ff)))
    try:
        names = os.listdir(proc)
    except OSError:
        names = []
    for name in names:
        if not name.isdigit() or int(name) == int(ff):
            continue
        try:
            if os.stat(f"{proc}/{name}").st_uid != os.getuid() \
                    or not os.readlink(f"{proc}/{name}/exe").startswith(FIREFOX_BASE + "/"):
                continue
        except OSError:
            continue
        n += int(raised(int(name)))
    return n, (refused[0] if refused else None)


def proc_uid(pid):
    try:
        return os.stat(f"/proc/{int(pid)}").st_uid
    except (OSError, ValueError):
        return None


def firefox_program_ok(path, uid):
    """Whether a program path is the browser in the image: exactly FIREFOX_BASE's stub or its -bin, a real file, and it
    and every folder above it (from FIREFOX_TOP) root's and writable by nobody else (the launcher's own trust check,
    osyr/other_browser.py installed(), on the one path that matters here)."""
    if uid is None or not path or path not in (os.path.join(FIREFOX_BASE, FIREFOX_PROGRAM),
                                               os.path.join(FIREFOX_BASE, FIREFOX_BIN)):
        return False
    if os.path.commonpath([FIREFOX_TOP, path]) != FIREFOX_TOP:
        return False
    here = FIREFOX_TOP
    parts = os.path.relpath(path, FIREFOX_TOP).split(os.sep)
    for i, part in enumerate([None] + parts):
        if part is not None:
            here = os.path.join(here, part)
        try:
            st = os.lstat(here)
        except OSError:
            return False
        last = i == len(parts)
        if not (stat.S_ISREG(st.st_mode) if last else stat.S_ISDIR(st.st_mode)):
            return False
        if st.st_uid != uid or st.st_mode & 0o7022:
            return False
    return True


def firefox_command(program, profile):
    """The arguments the launcher starts Firefox with, with no address (osyr/other_browser.py command())."""
    return [program, "--no-remote", "--profile", profile, "--name", FIREFOX_APP_ID, "--class", FIREFOX_APP_ID]


def firefox_args_ok(args, program):
    """Whether a Firefox main process's arguments (its /proc cmdline, bytes) are exactly the launcher's: argv[0] the
    program's own path (/proc/<pid>/exe; the launcher runs versions/<version>/firefox/firefox, never the 'current'
    link), our profile, our window name, and at most one plain http(s) address the launcher's rule allows. Any other
    switch (--marionette, --remote-debugging-port, -start-debugger-server, -jsconsole...) is refused: a program of
    the person's could start the real Firefox with them."""
    if not isinstance(args, list) or not program:
        return False
    want = [os.fsencode(a) for a in firefox_command(program, firefox_profile())]
    if args == want:
        return True
    if len(args) != len(want) + 1 or args[:-1] != want:
        return False
    try:
        url = args[-1].decode("ascii")
    except UnicodeDecodeError:
        return False
    return len(url) <= 2000 and FIREFOX_SITE.fullmatch(url) is not None \
        and "@" not in re.split("[/?#]", url.partition("//")[2], maxsplit=1)[0]


def firefox_launched_as(args, program):
    """The path the browser was started as (its argv[0]) when it is one of the two the link accepts for the program it
    runs (/proc/<pid>/exe, already checked by firefox_program_ok): the program itself, or the stub next to it. The
    launcher runs osyr-browser, a stub that exec's osyr-browser-bin in the same process keeping argv[0] (seen with
    Mozilla's build in the VM on 21 Dec 2026), so the main process's exe is -bin and its argv[0] the stub. Accepted
    pairs, exactly: argv[0] == exe; or exe == FIREFOX_BASE/osyr-browser-bin and argv[0] == FIREFOX_BASE/osyr-browser,
    itself a file that passes firefox_program_ok (paths compared as written: firefox_program_ok follows no link).
    None: neither (a matter of arguments); False: the stub's path is right but its file is not one root alone owns."""
    if not isinstance(args, list) or not args or not program:
        return None
    try:
        argv0 = os.fsdecode(args[0])
    except (UnicodeError, ValueError):
        return None
    if argv0 == program:
        return program
    stub = os.path.join(FIREFOX_BASE, FIREFOX_PROGRAM)
    if program != os.path.join(FIREFOX_BASE, FIREFOX_BIN) or argv0 != stub:
        return None
    if not firefox_program_ok(stub, firefox_uid()):
        return False
    return argv0


def launcher_module():
    """osyr/other_browser.py of this tree, under a name of its own (no change to sys.path)."""
    if _launcher[0] is None:
        import importlib.util
        name = "_link_osyr"
        spec = importlib.util.spec_from_file_location(name, os.path.join(LAUNCHER_MODULE_DIR, "__init__.py"),
                                                      submodule_search_locations=[LAUNCHER_MODULE_DIR])
        package = importlib.util.module_from_spec(spec)
        sys.modules[name] = package
        keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True
        try:
            spec.loader.exec_module(package)
            _launcher[0] = importlib.import_module(name + ".other_browser")
        finally:
            sys.dont_write_bytecode = keep
    return _launcher[0]


def browser_environment_ok(pid):
    """Whether a browser process was started with the launcher's kind of environment: it can be read, holds no mark
    of the assistant, and every name is one the launcher's clean_env produces or one the browser sets on its own
    restart. So none of LD_*, GTK_MODULES, GTK_PATH, GIO_EXTRA_MODULES, GIO_MODULE_DIR (code loaded into it), nor
    MOZ_* that opens it to automation or to another profile."""
    env = environment(pid)
    if env is None:
        return False
    launched = launcher_module().launched_name
    for entry in env:
        if not entry:
            continue
        name = os.fsdecode(entry.partition(b"=")[0])
        if name in ASSISTANT_MARKS:
            return False
        if not (launched(name) or name in BROWSER_RESTART_ENV or name in FIREFOX_ENV_EXTRA):
            return False
    return True


def browser_process(pid):
    """The one rule for "this process is this person's OSYR Browser, its main process" (docs/SECURITY.md 13b), used
    for the host's parent (host_peer) and by the password vault for a certificate (osyr/passwords/daemon.py): the
    person's own, its program the root's one in FIREFOX_BASE, started as the launcher starts it on the person's
    profile and with its environment. (None, proc_stat(pid)) when it is; (why, None) otherwise ("gone",
    "program_replaced", "program", "arguments" or "environment")."""
    fps = proc_stat(pid) if isinstance(pid, int) and pid > 1 else None
    if fps is None or proc_uid(pid) != os.getuid():
        return "gone", None
    program = exe(pid)
    if program and program.endswith(" (deleted)"):
        # (Firefox updated while it runs: its program file was replaced; refused until it is started again)
        return "program_replaced", None
    if not firefox_program_ok(program, firefox_uid()):
        return "program", None
    args = cmdline(pid)
    launched = firefox_launched_as(args, program)
    if launched is False:
        return "program", None
    if not launched or not firefox_args_ok(args, launched):
        return "arguments", None
    if not browser_environment_ok(pid):
        return "environment", None
    return None, fps


def host_peer(pid, uid):
    """(None, (host start, Firefox pid, Firefox start)) when the process at the other end of engine.sock is our
    native host started by this person's Firefox; (why, None) otherwise (why: fixed words, for the log)."""
    if uid != os.getuid():
        return "not_user", None
    ps = proc_stat(pid)
    if ps is None:
        return "gone", None
    if exe(pid) != os.path.realpath(PYTHON):
        return "not_python", None
    want = [os.fsencode(a) for a in (PYTHON, "-IB", HOST_FILE, HOST_MANIFEST, EXT_ID)]
    if cmdline(pid) != want:
        return "arguments", None
    ff = ps[0]
    why, fps = browser_process(ff)
    if why:
        return ("parent" if why == "gone" else "parent_" + why), None
    # (read again: the parent is still the same process, and so is the host)
    ps2, fps2 = proc_stat(pid), proc_stat(ff)
    if ps2 != ps or fps2 != fps:
        return "gone", None
    return None, (ps[1], ff, fps[1])


def ascii_url(url):
    """An address as the launcher makes it before it hands it over (osyr/other_browser.py ascii_url; the tests tie
    them)."""
    try:
        parts = urllib.parse.urlsplit(url)
        net = parts.netloc
        if not net.isascii():
            host, colon, port = net.rpartition(":") if re.search(r":\d*$", net) else (net, "", "")
            net = host.encode("idna").decode("ascii") + colon + port
        keep = "!#$%&'()*+,-./:;=?@[]_~"
        return urllib.parse.urlunsplit((parts.scheme.lower(), net, urllib.parse.quote(parts.path, safe=keep),
                                        urllib.parse.quote(parts.query, safe=keep),
                                        urllib.parse.quote(parts.fragment, safe=keep)))
    except (ValueError, UnicodeError):
        return url


def environment(pid):
    """A process's environment as the kernel shows it (the one it was started with), or None."""
    try:
        with open(f"/proc/{int(pid)}/environ", "rb") as fh:
            raw = fh.read(ENVIRON_MAX + 1)
    except (OSError, ValueError):
        return None
    return None if len(raw) > ENVIRON_MAX else raw.split(b"\0")


def tty_state(pid):
    """(process group, controlling terminal or 0, the terminal's foreground group) from /proc/PID/stat, or None."""
    try:
        with open(f"/proc/{int(pid)}/stat") as fh:
            rest = fh.read().rsplit(")", 1)[1].split()
        return int(rest[2]), int(rest[4]), int(rest[5])
    except (OSError, ValueError, IndexError, TypeError):
        return None


def in_foreground(pid):
    """It has a controlling terminal and its process group is that terminal's foreground one."""
    t = tty_state(pid)
    return bool(t) and t[1] != 0 and t[0] == t[2]


def program_name(pid):
    args = cmdline(pid)
    return os.path.basename(args[0]) if args else b""


def marked(pid):
    """Whether a process was started with a mark of the assistant in its environment; None when it cannot be read."""
    env = environment(pid)
    if env is None:
        return None
    marks = tuple(os.fsencode(m) + b"=" for m in ASSISTANT_MARKS)
    return any(v.startswith(marks) for v in env)


def ancestors_clean(pid):
    """Walks the parents of pid up to the login's processes of another user (root's): True when none of this user's
    is the chat or carries a mark of the assistant, and every one of them can be read."""
    for _ in range(DEPTH * 2):
        ps = proc_stat(pid)
        if ps is None:
            return False
        pid = ps[0]
        if pid <= 1 or proc_uid(pid) != os.getuid():
            return pid >= 1
        if marked(pid) is not False or program_name(pid) == os.fsencode(CHAT_NAME):
            return False
    return False


def chat_identity(pid):
    """What the chat is, or None: the only process that asks the person, so the only one that makes a grant. Decided
    on what can be read, never on what cannot (the chat makes itself not dumpable, osyr/shell.py protect_self, so its
    program and environment are hidden): its name; a controlling terminal; its process group is that terminal's
    foreground one; and no process above it is a chat or carries a mark of the assistant (an ancestor of this user's
    that cannot be read: no). The value (start time, command line, program) is compared between the connection and the
    grant request.

    What stays open: a program of the person's own, started by hand in the foreground of a terminal under the name
    osyr-chat, passes (it is not the assistant's). Administrator lines share the chat's terminal; each one is asked.
    On a kernel without Landlock a line is not fenced from the chat; each such line is asked."""
    if program_name(pid) != os.fsencode(CHAT_NAME) or marked(pid) is True:
        return None
    ps = proc_stat(pid)
    if ps is None:
        return None
    program = exe(pid)
    if program not in (None, os.path.realpath(PYTHON)) or not in_foreground(pid) or not ancestors_clean(pid):
        return None
    return ps[1], tuple(cmdline(pid) or ()), program


def vault_listener():
    """(pid, start) of the process listening on the vault's own socket (the kernel's word, SO_PEERCRED), or None."""
    path = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/nonexistent", "osyr", "passwords", "vault.sock")
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(1)
        s.connect(path)
        pid, uid = peer(s)
    except OSError:
        return None
    finally:
        s.close()
    ps = proc_stat(pid)
    return (pid, ps[1]) if ps and uid == os.getuid() else None


def is_vault(pid):
    """The process that asks is the one listening on the vault's socket."""
    ps = proc_stat(pid)
    return ps is not None and vault_listener() == (pid, ps[1])


def person_command(pid):
    """Whether a process is, or works for, a command the person typed in a terminal (`osyr ...`): in the foreground of
    a terminal, with no mark of the assistant and no chat above it. The one that asks is usually not `osyr` itself but
    the application it started to do the command (falken/mcp.py): then every process from it up to `osyr` is the
    system's Python running a program of the image, unmarked and in that foreground, as in own_application. A shell
    in between, anything unreadable: no."""
    for _ in range(DEPTH):
        if program_name(pid) == b"osyr":
            return marked(pid) is False and in_foreground(pid) and ancestors_clean(pid)
        if marked(pid) is not False or not in_foreground(pid) or exe(pid) != os.path.realpath(PYTHON) \
                or image_script(cmdline(pid)) is None:
            return False
        ps = proc_stat(pid)
        if ps is None:
            return False
        pid = ps[0]
    return False


def image_script(args):
    """The script of the image a Python command line runs, or None."""
    if not args:
        return None
    words = [os.fsdecode(a) for a in args]
    if words[0] != OSYR_PROGRAM:
        if not os.path.basename(words[0]).startswith("python"):
            return None
        words = words[1:]
        while words and words[0].startswith("-"):
            if words[0][:2] in ("-c", "-m"):
                return None
            words = words[1:]
    if not words or os.path.normpath(words[0]) != words[0]:
        return None
    return words[0] if words[0] == OSYR_PROGRAM or words[0].startswith(APP_ROOTS) else None


def own_application(pid, chat):
    """Whether pid is an application process the chat started: itself and every process between it and the chat is the
    system's Python running a program of the image (`osyr`, then the applications). A shell in the chain, as in a
    command line of the assistant's: no."""
    for _ in range(DEPTH):
        if exe(pid) != os.path.realpath(PYTHON) or image_script(cmdline(pid)) is None:
            return False
        ps = proc_stat(pid)
        if ps is None:
            return False
        if ps[0] == chat:
            return True
        pid = ps[0]
    return False


def requester(pid, uid):
    """Who asks on control.sock, from the kernel and /proc, never from what the request says: "vault", "person" or
    "assistant" (everything else: it needs a grant)."""
    if uid != os.getuid():
        return "assistant"
    ps = proc_stat(pid)
    if is_vault(pid):
        who = "vault"
    elif person_command(pid):
        who = "person"
    else:
        who = "assistant"
    again = proc_stat(pid)
    return who if ps and again and again[1] == ps[1] else "assistant"


def launcher_peer(pid, uid, url):
    """None when the process asking on control.sock for a person-open of url is the other browser's launcher, started
    by the person with that address; else why (fixed words, for the log). The launcher renames itself (osyr/procname.py
    own): its command line, as the kernel shows it, is then its own path and its arguments, without the interpreter's
    words, followed by the zeros that fill the old space."""
    if uid != os.getuid():
        return "not_user"
    ps = proc_stat(pid)
    if ps is None:
        return "gone"
    if exe(pid) != os.path.realpath(PYTHON):
        return "not_python"
    args = cmdline(pid)
    while args and not args[-1]:
        args.pop()
    if not args or args[0] != os.fsencode(LAUNCHER_FILE) \
            or not (len(args) == 3 and args[1] in LAUNCHER_MODES or len(args) == 2 and not args[1].startswith(b"-")):
        return "arguments"
    if not isinstance(url, str) or ascii_url(os.fsdecode(args[-1])) != url:
        return "other_address"
    env = environment(pid)
    if env is None:
        return "environment"
    if any(v.startswith(os.fsencode(SESSION_ENV) + b"=") for v in env):
        return "assistant"
    again = proc_stat(pid)
    if again is None or again[1] != ps[1]:
        return "gone"
    return None


def open_result(reply):
    """What is kept of a create's reply ({"answer": ...} or {"error": CODE}): ok, or one of OPEN_CODES, nothing
    else."""
    a = reply.get("answer")
    if isinstance(a, dict) and a.get("ok") is True:
        return {"ok": True}
    code = a.get("code") if isinstance(a, dict) else reply.get("error")
    return {"ok": False, "error": code if isinstance(code, str) and code in OPEN_CODES else "BAD_ANSWER"}


def fx_int(v, lo, hi):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def fx_web(url):
    return isinstance(url, str) and 0 < len(url) <= FX_URL_MAX and FX_WEB.fullmatch(url) is not None


def fx_tab_list(a):
    """A tab list as the extension's background gives it (rules.js tabList), rebuilt with only what is known, or None.
    An entry of any other shape is left out (a lying list can name a tab of a private window, which the extension
    never lists: it carries "incognito", or another key); a tab id is listed once; at most FX_LISTED_MAX."""
    if not isinstance(a, dict) or a.get("ok") is not True or not isinstance(a.get("tabs"), list):
        return None
    out, seen = [], set()
    for t in a["tabs"]:
        if not isinstance(t, dict) or set(t) != FX_LIST_KEYS:
            continue
        if not fx_int(t["tab"], 0, FX_INT_MAX) or not fx_int(t["window"], -1, FX_INT_MAX) \
                or not fx_int(t["index"], 0, FX_INT_MAX) or not isinstance(t["title"], str) \
                or len(t["title"]) > FX_TITLE_MAX or not isinstance(t["url"], str) or len(t["url"]) > FX_URL_MAX \
                or not isinstance(t["active"], bool) or not isinstance(t["discarded"], bool) or t["tab"] in seen:
            continue
        seen.add(t["tab"])
        out.append({"tab": f"f{t['tab']}", "window": t["window"], "index": t["index"], "title": t["title"],
                    "url": t["url"], "active": t["active"], "discarded": t["discarded"]})
        if len(out) >= FX_LISTED_MAX:
            break
    cur = a.get("current")
    current = f"f{cur}" if fx_int(cur, 0, FX_INT_MAX) and cur in seen else None
    return {"ok": True, "tabs": out, "current": current}


def fx_tab_answer(op, a):
    """The extension's answer to a tab operation other than list, rebuilt: {"ok": true} ({"ok": true, "tab": "f34"}
    for create, with "active" when said; {"ok": true, "active": bool} for a switch when said) or {"ok": false, "code": CODE}; None when it is not one of those."""
    if not isinstance(a, dict):
        return None
    if a.get("ok") is False and isinstance(a.get("code"), str) and FX_CODE.fullmatch(a["code"]):
        return {"ok": False, "code": a["code"]}
    if a.get("ok") is not True:
        return None
    if op == "create":
        if not fx_int(a.get("tab"), 0, FX_INT_MAX):
            return None
        out = {"ok": True, "tab": f"f{a['tab']}"}
        if isinstance(a.get("active"), bool):
            out["active"] = a["active"]   # (whether Firefox has it in front a moment after; absent: not said)
        return out
    if op == "switch" and isinstance(a.get("active"), bool):
        return {"ok": True, "active": a["active"]}   # (whether Firefox did switch; absent: not said)
    return {"ok": True}


# What the link says to a host on engine.sock besides requests: that it took it, or why it does not (only the refusals
# a host of the person's own Firefox meets in normal use: another Firefox already linked; any other peer is closed
# with nothing said). The host logs them (falken-browser-host: linked, refused).
HOST_LINKED = b'{"linked": true}\n'


def refuse_word(conn, why):
    try:
        conn.settimeout(1)
        conn.sendall(json.dumps({"refused": why}).encode("ascii") + b"\n")
    except OSError:
        pass


class FirefoxHost:
    """The connected host: requests to it by id, its answers, the documents of each tab it said."""

    def __init__(self, conn, pid, start, ff, ff_start, version):
        self.conn, self.pid, self.start, self.ff, self.ff_start = conn, pid, start, ff, ff_start
        self.version = version
        self.wlock = threading.Lock()
        self.lock = threading.Lock()
        self.waiting = {}   # id -> [threading.Event, reply]
        self.next_id = 1
        self.docs = {}      # tab id -> set of doc ids
        self.urls = {}      # tab id -> the parent's URL the background gave (page-derived: data only)
        self.moved = None   # called with a tab's id when the extension says it loaded another origin ("nav")
        self.closed = False
        self.buf = b""

    def alive(self):
        """The host and its Firefox are still the processes accepted (pid and start time), and the host is still
        Firefox's child."""
        if self.closed:
            return False
        ps, fps = proc_stat(self.pid), proc_stat(self.ff)
        return ps is not None and fps is not None and ps[1] == self.start and ps[0] == self.ff \
            and fps[1] == self.ff_start

    def close(self):
        with self.lock:
            self.closed = True
            waiting = list(self.waiting.values())
            self.waiting.clear()
        for w in waiting:
            w[1] = {"error": "HOST_GONE"}
            w[0].set()
        try:
            # (shutdown first: it wakes the reader thread's recv and tells the host, which connects again; a close
            # alone leaves the socket open under that recv)
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.conn.close()
        except OSError:
            pass

    def request(self, msg, timeout):
        """Sends one request ({"to": ...} or {"tabs": ...}) and waits for its reply: {"answer": {...}} or
        {"error": CODE}. A reply that comes after the time is dropped (the id is forgotten)."""
        with self.lock:
            if self.closed:
                return {"error": "HOST_GONE"}
            rid = self.next_id
            self.next_id += 1
            w = [threading.Event(), None]
            self.waiting[rid] = w
        # (a bytearray, zeroed once written: a request may carry the password the vault fills, docs section 11.4)
        line = bytearray(json_line(dict(msg, id=rid)))
        stalled = False
        view = memoryview(line)
        try:
            # (not settimeout: the socket is shared with the reader thread, which waits on it with no time limit)
            with self.wlock:
                end = time.monotonic() + HOST_SEND_WAIT
                while view:
                    left = end - time.monotonic()
                    if left <= 0 or not select.select([], [self.conn], [], left)[1]:
                        stalled = True
                        raise OSError("the host does not read")
                    try:
                        view = view[self.conn.send(view, socket.MSG_DONTWAIT):]
                    except BlockingIOError:
                        pass
        except (OSError, ValueError):
            with self.lock:
                self.waiting.pop(rid, None)
            if stalled and len(view) < len(line):
                # (half a line was written: the stream to the host is out of step; it is let go and connects again)
                note("engine_dropped", "stalled")
                self.close()
            # (a host that is connected but does not read is not a host gone)
            return {"error": "HOST_STALLED" if stalled else "HOST_GONE"}
        finally:
            view.release()
            try:
                line[:] = bytes(len(line))
            except BufferError:
                pass
        w[0].wait(timeout)
        with self.lock:
            self.waiting.pop(rid, None)
        return w[1] if w[1] is not None else {"error": "TIMEOUT"}

    def reader(self, link):
        """Reads the host's lines until it goes: replies to requests, and "docs" events."""
        try:
            while True:
                while b"\n" not in self.buf:
                    chunk = self.conn.recv(65536)
                    if not chunk:
                        raise OSError("the host closed")
                    self.buf += chunk
                    if len(self.buf) > HOST_LINE_MAX:
                        raise OSError("too long a line")
                line, self.buf = self.buf.split(b"\n", 1)
                self.line(line)
        except OSError:
            pass
        link.host_gone(self)

    @staticmethod
    def parse(line):
        try:
            msg = json.loads(line.decode("utf-8"))
            return whole(msg) if ESCAPED_SURROGATE.search(line) else msg
        except (UnicodeDecodeError, ValueError, RecursionError):
            raise OSError("a line that is not JSON")

    def line(self, line):
        if not self.take(self.parse(line)):
            note("engine_dropped", "shape")

    def take(self, msg):
        """One message of the host (already checked there; checked again here). False when it is not understood."""
        if not isinstance(msg, dict):
            return False
        if msg.get("event") == "nav":
            tab = msg.get("tab")
            if set(msg) != {"event", "tab", "url"} or not fx_int(tab, 0, FX_INT_MAX) \
                    or not isinstance(msg.get("url"), str) or len(msg["url"]) > FX_URL_MAX:
                return False
            if self.moved:
                self.moved(tab)   # (in the reader's thread: it asks the host nothing)
            return True
        if msg.get("event") == "docs":
            tab, docs, url = msg.get("tab"), msg.get("docs"), msg.get("url", "")
            if isinstance(tab, bool) or not isinstance(tab, int) or not 0 <= tab <= FX_INT_MAX \
                    or not isinstance(docs, list) or len(docs) > FX_DOCS_MAX \
                    or not all(isinstance(d, str) and FX_DOC.fullmatch(d) for d in docs) \
                    or not isinstance(url, str) or len(url) > FX_URL_MAX or set(msg) - {"event", "tab", "docs", "url"}:
                return False
            with self.lock:
                if docs:
                    if tab not in self.docs and len(self.docs) >= FX_TABS_MAX:
                        return False
                    self.docs[tab] = set(docs)
                    self.urls[tab] = url
                else:
                    self.docs.pop(tab, None)
                    self.urls.pop(tab, None)
            return True
        rid = msg.get("id")
        if isinstance(rid, bool) or not isinstance(rid, int):
            return False
        if set(msg) == {"id", "answer"} and isinstance(msg["answer"], dict):
            reply = {"answer": msg["answer"]}
        elif set(msg) == {"id", "error"} and isinstance(msg["error"], str) and FX_CODE.fullmatch(msg["error"]):
            reply = {"error": msg["error"]}
        else:
            return False
        with self.lock:
            w = self.waiting.pop(rid, None)
        if w is None:
            return True   # (late: its asker gave up)
        w[1] = reply
        w[0].set()
        return True

    def pages(self, tab):
        with self.lock:
            return sorted(f"fx.{tab}.{d}" for d in self.docs.get(tab, ()))

    def has(self, tab, doc):
        with self.lock:
            return doc in self.docs.get(tab, ())


class Link:
    def __init__(self):
        self.lock = threading.Lock()
        self.last_busy = time.monotonic()
        self.secrets = []  # the passwords the vault filled (only the vault's autofill gives them)
        self.filled = vault_filled()  # the origins the vault filled into: its list at start, and every fill since
        self.host = None   # the browser's host (FirefoxHost), while one is connected
        self.browser = None  # (pid, start time) of the browser whose host was accepted last (busy)
        # The grants (never written anywhere): (request id, tab number) -> {"kind", "origin", "until", "who"}, and
        # request id -> {"until", "who"} for the list of tabs
        self.grants = {}
        self.lists = {}
        self.ended = []      # requests that said they ended (a grant of one that arrives late is refused)
        self.moves = {}      # tab number -> how many times it loaded another origin ("nav" events)
        self.opening = 0     # person-opens being served (the idle end waits for them)
        self.opens = []      # when the last ones were taken (the rate)
        self.retrying = {}   # (pid, start, url) answered HOST_GONE -> when counted: the launcher asks again
        self.said = set()    # the refusals of a host in the log since one was last accepted
        self.fx_locks = {}  # a Firefox page's key -> its lock (one request at a time per page)
        self.looked = None  # the browser window sway said was focused last: ("firefox", pid)
        self.watcher = None  # sway's event stream (swaymsg -t subscribe), while the image has the browser
        self.watch_wait = WATCH_RETRY_FIRST   # seconds before a watcher that ended is started again
        self.watch_next = 0.0                 # (time.monotonic) not before then

    # --- The other browser's host (engine.sock) ---
    def refused(self, why):
        """A refusal of a host, in the log once for each reason until a host is accepted: a host refused tries again
        every 2 s, and would fill the log."""
        with self.lock:
            said = why in self.said
            self.said.add(why)
        if not said:
            note("engine_refused", why)

    def engine_came(self, conn):
        """A process connected to engine.sock: kept as the host if host_peer says it is ours and it says hello."""
        why = "not_user"
        try:
            pid, uid = peer(conn)
            why, info = host_peer(pid, uid)
            if why:
                raise OSError(why)
            why = "no_hello"
            buf, deadline = b"", time.monotonic() + HELLO_WAIT   # (the whole hello in that time, however it is cut)
            while b"\n" not in buf:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise OSError("no hello in time")
                conn.settimeout(left)
                chunk = conn.recv(256)
                if not chunk:
                    raise OSError("no hello")
                buf += chunk
                if len(buf) > HOST_HELLO_MAX:
                    raise OSError("too long a hello")
            line, rest = buf.split(b"\n", 1)
            why = "bad_hello"
            said = json.loads(line.decode("utf-8"))
            if not isinstance(said, dict) or set(said) != {"hello", "proto", "ext", "version"} \
                    or said.get("hello") != "firefox" or said.get("proto") != 1 or said.get("ext") != EXT_ID \
                    or not isinstance(said.get("version"), str) or not FX_VERSION.fullmatch(said["version"]):
                raise OSError("bad hello")
            # (and once more after the hello: the same processes)
            why = "gone"
            host = FirefoxHost(conn, pid, info[0], info[1], info[2], said["version"])
            host.moved = self.tab_moved
            if not host.alive():
                raise OSError("gone")
            conn.settimeout(None)
        except (OSError, ValueError, UnicodeDecodeError):
            self.refused(why)
            conn.close()
            return
        host.buf = rest
        # One host at a time. A new host of the same Firefox (pid and start time) replaces the connected one: the
        # extension connected again. A host of another Firefox while the connected one lives is refused: the
        # connected one stays (a second Firefox on the profile is not the person's own).
        with self.lock:
            old = self.host
            if old is not None and old.alive() and (old.ff, old.ff_start) != (host.ff, host.ff_start):
                old = False
            else:
                if self.browser != (host.ff, host.ff_start):
                    # (another browser than the one a request was let list the tabs of: that yes was for the tabs of
                    # the one that ran then. The same browser's host connecting again keeps it; review of 30 Dec 2026)
                    self.lists.clear()
                self.host = host
                self.browser = (host.ff, host.ff_start)
                if old is not None:
                    self.grants.clear()   # (the extension connected again: it retired every tab it had)
        if old is False:
            self.refused("second_browser")
            refuse_word(conn, "second_browser")
            conn.close()
            return
        if old:
            old.close()
        with self.lock:
            self.said.clear()
        note("engine_linked")
        placed = browser_place(host.ff)
        note("place_refused", placed[1]) if placed[1] else note("placed" if placed[0] else "place_kept")
        try:   # (the host's log says "linked" when the link takes it, not when it goes: HOST_LINKED)
            with host.wlock:
                conn.sendall(HOST_LINKED)
        except OSError:
            pass
        self.tend_watch()
        if not old:   # (a new link: whatever an earlier one granted goes, the grants and the readers)
            threading.Thread(target=host.request, args=({"revoke": {"all": True}}, 10), daemon=True).start()
        host.reader(self)

    def host_gone(self, host):
        with self.lock:
            if self.host is host:
                self.host = None
                self.grants.clear()   # (the extension retires every tab it had when its host goes)
        if not host.closed:
            note("engine_gone")
        host.close()

    def firefox(self):
        """The connected host, if it and its Firefox are still the ones accepted; else None (and it is let go)."""
        with self.lock:
            host = self.host
        if host is None:
            return None
        if not host.alive():
            self.host_gone(host)
            return None
        return host

    def person_open(self, req, peer):
        """{"op": "firefox", "tabs": "person-open", "url": U} (the module's docstring): a new tab in front with the
        address the person gave the launcher, whatever the setting says. peer: (pid, uid) of who asked."""
        if set(req) != {"op", "tabs", "url"}:
            return {"ok": False, "error": "BAD_REQUEST"}
        with self.lock:
            self.opening += 1
        try:
            url = req["url"]
            why = launcher_peer(*peer, url)
            if why:
                note("open_refused", why)
                return {"ok": False, "error": "NOT_THE_LAUNCHER"}
            ps = proc_stat(peer[0])
            key = (peer[0], ps[1] if ps else None, url)
            with self.lock:
                now = time.monotonic()
                self.opens = [t for t in self.opens if now - t < OPENS_WINDOW]
                self.retrying = {k: t for k, t in self.retrying.items() if now - t < OPENS_WINDOW}
                counted = self.retrying.pop(key, None)
                if counted is None:
                    if len(self.opens) >= OPENS_MAX:
                        return {"ok": False, "error": "TOO_MANY"}
                    self.opens.append(now)
                    counted = now
            if not fx_web(url):
                note("open_refused", "bad_address")
                return {"ok": False, "error": "BAD_ADDRESS"}
            host = self.firefox()
            out = {"ok": False, "error": "HOST_GONE"} if host is None else \
                open_result(host.request({"tabs": "create", "url": url, "active": True}, OPEN_WAIT))
            if out.get("error") == "HOST_GONE":   # (no host yet, or it went: the launcher asks again)
                with self.lock:
                    self.retrying[key] = counted
            return out
        finally:
            with self.lock:
                self.opening -= 1
            self.last_busy = time.monotonic()

    def firefox_tabs(self, msg, timeout=5):
        """A tab request to the other browser ({"tabs": "list"|...}, docs/OTHER-BROWSER-PHASE-B.md 1.2): its
        reply, {"answer": ...} or {"error": CODE}. (For the app's engine layer, step B4: no control request uses it
        yet.)"""
        host = self.firefox()
        if host is None:
            return {"error": "HOST_GONE"}
        return host.request(msg, max(0.1, min(float(timeout or 5), 30)))

    # --- Grants (docs/FIREFOX-MAIN-PLAN.md, stage 3; the module's docstring) ------------------------------------------
    def listed_tabs(self, host, timeout=5):
        """The browser's tabs as the parent process sees them now ({"tabs": [...], "current": ...}), or None."""
        reply = host.request({"tabs": "list"}, timeout)
        return fx_tab_list(reply.get("answer")) if "answer" in reply else None

    def tab_origin(self, host, tab, timeout=5):
        """The origin the tab shows now (tab: its number), or "" (no such tab, not a web page, no answer)."""
        listed = self.listed_tabs(host, timeout)
        for t in (listed or {}).get("tabs", ()):
            if t["tab"] == f"f{tab}":
                return page_origin({"url": t["url"]}) or ""
        return ""

    def retire(self, host, tabs_left):
        """Tells the extension to take its reader out of each of these tabs that no grant holds any more."""
        with self.lock:
            tabs_left = {t for t in tabs_left if not any(k[1] == t for k in self.grants)}
        for tab in tabs_left:
            if host is not None and isinstance(tab, int):
                host.request({"revoke": {"tab": tab}}, 2)

    def drop_grants(self, why, test):
        """Ends every grant test(key, grant) says, and says which tabs lost one. why: fixed words for the log."""
        with self.lock:
            gone = [k for k, g in self.grants.items() if test(k, g)]
            for k in gone:
                del self.grants[k]
        if gone:
            note("grant_ended", why)
        return {k[1] for k in gone}

    def tab_moved(self, tab):
        """A granted tab loaded another origin (the extension has retired its reader already)."""
        with self.lock:
            self.moves[tab] = self.moves.get(tab, 0) + 1
        self.drop_grants("origin", lambda k, g: k[1] == tab)

    def sweep(self):
        """Ends the grants whose time passed, or whose chat ended (main's tick, and before every use)."""
        now = time.monotonic()

        def over(g):
            if now >= g["until"]:
                return True
            if g["who"] is None:
                return False
            ps = proc_stat(g["who"][0])
            return ps is None or ps[1] != g["who"][1]
        with self.lock:
            for rid in [r for r, g in self.lists.items() if over(g)]:
                del self.lists[rid]
            host = self.host
        self.retire(host, self.drop_grants("expired", lambda k, g: over(g)))

    def allowed(self, host, rid, tab, need):
        """Whether the request rid may read (need "read") or act (need "act") on tab now: its own grant, of the origin
        the tab shows now. A grant of another origin ends every grant of that tab."""
        self.sweep()
        with self.lock:
            g = self.grants.get((rid, tab)) if isinstance(rid, str) else None   # ((None, tab): the person's own)
        if g is None or host is None or (need == "act" and g["kind"] != "act"):
            return False
        now = self.tab_origin(host, tab)
        if now != g["origin"]:
            if now:
                self.retire(host, self.drop_grants("origin", lambda k, x: k[1] == tab and x["origin"] != now))
            return False
        return True

    def inject(self, host, tab, origin, fill):
        """The extension's reader into one tab of that origin: None, or why not (fixed words)."""
        reply = host.request({"grant": {"tab": tab, "origin": origin, "fill": fill}}, 5)
        a = reply.get("answer")
        if isinstance(a, dict) and a.get("ok") is True:
            return None
        code = a.get("code") if isinstance(a, dict) else reply.get("error")
        return code if isinstance(code, str) and FX_CODE.fullmatch(code) else "BAD_ANSWER"

    def refuse(self, why):
        note("grant_refused", why)
        return {"ok": False, "error": "NOT_GRANTED"}

    def tabinfo(self, req, peer):
        """The tab in front: its id and origin, never its title or address. The chat may name a tab (the one its
        question is about). "count": how many tabs are listed."""
        if set(req) - {"op", "tab"} or ("tab" in req and not (peer and len(peer) > 2 and peer[2]
                                                          and chat_identity(peer[0]) == peer[2])):
            return {"ok": False, "error": "BAD_REQUEST"}
        host = self.firefox()
        listed = self.listed_tabs(host) if host else None
        if listed is None:
            return {"ok": False, "error": "HOST_GONE"}
        want = req.get("tab") or listed["current"]
        for t in listed["tabs"]:
            if t["tab"] == want:
                return {"ok": True, "tab": want, "origin": page_origin({"url": t["url"]}) or "",
                        "count": len(listed["tabs"])}
        return {"ok": False, "error": "PAGE_GONE"}

    def grant(self, req, peer):
        """The chat's record of the person's yes: {"request", "kind", and for read and act "tab" and "origin"}. Only
        from the chat (is_chat); read and act only for the origin the tab shows now, and the reader goes into that tab
        before the grant counts."""
        rid, kind = req.get("request"), req.get("kind")
        # (the chat now, and the very same process it was when it connected)
        now = chat_identity(peer[0]) if peer and len(peer) > 2 and peer[2] else None
        if now is None or now != peer[2]:
            return self.refuse("not_the_chat")
        if set(req) - {"op", "request", "kind", "tab", "origin"} or kind not in GRANT_KINDS \
                or not isinstance(rid, str) or not REQUEST_ID.fullmatch(rid):
            return {"ok": False, "error": "BAD_REQUEST"}
        record = {"until": time.monotonic() + GRANT_LIFE, "who": (peer[0], now[0])}
        if kind == "list":
            with self.lock:
                if rid in self.ended:
                    return self.refuse("ended")
                if len(self.lists) >= GRANTS_MAX:
                    return {"ok": False, "error": "TOO_MANY"}
                self.lists[rid] = record
            note("grant", kind)
            return {"ok": True}
        origin, name = req.get("origin"), req.get("tab")
        m = FX_TAB.fullmatch(name) if isinstance(name, str) else None
        if not (m and int(m.group(1)) <= FX_INT_MAX) or not isinstance(origin, str) or not origin:
            return {"ok": False, "error": "BAD_REQUEST"}
        tab = int(m.group(1))
        host = self.firefox()
        if host is None:
            return {"ok": False, "error": "HOST_GONE"}
        with self.lock:
            if rid in self.ended:
                return self.refuse("ended")
            moved = self.moves.get(tab, 0)
        if self.tab_origin(host, tab) != origin:
            note("grant_refused", "origin")
            return {"ok": False, "error": "ORIGIN_CHANGED"}
        why = self.inject(host, tab, origin, False)
        if why:
            note("grant_refused", "inject")
            return {"ok": False, "error": why}
        with self.lock:
            late = rid in self.ended
        if late:   # (the request ended while the reader went in)
            self.retire(host, {tab})
            return self.refuse("ended")
        with self.lock:
            if len(self.grants) >= GRANTS_MAX:
                return {"ok": False, "error": "TOO_MANY"}
            old = self.grants.get((rid, tab))
            if old and old["origin"] == origin and old["kind"] == "act":
                kind = "act"
            self.grants[(rid, tab)] = dict(record, kind=kind, origin=origin)
        # (the tab may have left and come back while the reader went in: then the yes was for another visit)
        after = self.tab_origin(host, tab)
        with self.lock:
            left = self.moves.get(tab, 0) != moved or after != origin
            if left:
                self.grants.pop((rid, tab), None)
        if left:
            self.retire(host, {tab})
            note("grant_refused", "origin")
            return {"ok": False, "error": "ORIGIN_CHANGED"}
        note("grant", kind)
        return {"ok": True}

    def revoke(self, req):
        """The request ended: every grant it had goes."""
        rid = req.get("request")
        if set(req) != {"op", "request"} or not isinstance(rid, str) or not REQUEST_ID.fullmatch(rid):
            return {"ok": False, "error": "BAD_REQUEST"}
        with self.lock:
            self.ended = (self.ended + [rid])[-ENDED_MAX:]
            self.lists.pop(rid, None)
            host = self.host
        self.retire(host, self.drop_grants("request", lambda k, g: k[0] == rid))
        return {"ok": True}

    def limited(self, out, rid):
        """A tab list for a request with no yes to see it: the count, the tab in front by its site only, and in full
        only the tabs the request has a grant for."""
        with self.lock:
            mine = {f"f{t}": g["origin"] for (r, t), g in self.grants.items() if isinstance(rid, str) and r == rid}
        kept = []
        for t in out["tabs"]:
            if mine.get(t["tab"]) and page_origin({"url": t["url"]}) == mine[t["tab"]]:
                kept.append(t)
            elif t["tab"] == out["current"]:
                origin = page_origin({"url": t["url"]})
                kept.append(dict(t, title="", url=origin + "/" if origin else ""))
        return dict(out, tabs=kept, count=len(out["tabs"]), limited=True)

    def fx_control(self, req, who="assistant"):
        """The application's tab request ({"op": "firefox", ...}, the module's docstring): checked here (known
        operations, a tab named "f<id>", http(s) addresses only), sent to the host, and its answer rebuilt."""
        op = req.get("tabs")
        if not isinstance(op, str) or op not in FX_APP_OPS or set(req) - {"op", "tabs", "tab", "url", "active",
                                                                         "timeout", "grant"}:
            return {"ok": False, "error": "BAD_REQUEST"}
        msg = {"tabs": op}
        if op in FX_APP_NEEDS_TAB:
            m = FX_TAB.fullmatch(req["tab"]) if isinstance(req.get("tab"), str) else None
            if not m or int(m.group(1)) > FX_INT_MAX:
                return {"ok": False, "error": "BAD_REQUEST"}
            msg["tab"] = int(m.group(1))
        elif "tab" in req:
            return {"ok": False, "error": "BAD_REQUEST"}
        if op in FX_APP_NEEDS_URL:
            if not fx_web(req.get("url")):
                return {"ok": False, "error": "BAD_ADDRESS"}
            msg["url"] = req["url"]
        elif "url" in req:
            return {"ok": False, "error": "BAD_REQUEST"}
        if "active" in req:
            if op != "create" or not isinstance(req["active"], bool):
                return {"ok": False, "error": "BAD_REQUEST"}
            msg["active"] = req["active"]
        timeout = req.get("timeout", 5)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            return {"ok": False, "error": "BAD_REQUEST"}
        if not firefox_on():
            return {"ok": False, "error": "SETTING_OFF"}
        rid = req.get("grant")
        if who == "vault" and op != "list":
            return self.refuse("vault")
        host = self.firefox()
        if host is not None and who == "assistant" and op not in ("list", "create") \
                and not self.allowed(host, rid, msg["tab"], "act"):
            return self.refuse("no_grant")
        if host is None:
            # (with whether the browser's window was looked at last: the vault never takes "no host" for "no browser")
            return {"ok": False, "error": "HOST_GONE", "last": self.looked_at_last(None),
                    "watching": self.watching_now()}
        reply = host.request(msg, max(0.1, min(float(timeout), 30)))
        if "answer" not in reply:
            code = reply.get("error")
            if code == "HOST_GONE":
                # (the host went during the request: no host now, said as above)
                return {"ok": False, "error": "HOST_GONE", "last": self.looked_at_last(None),
                        "watching": self.watching_now()}
            return {"ok": False, "error": code if isinstance(code, str) and FX_CODE.fullmatch(code) else "BAD_ANSWER"}
        out = fx_tab_list(reply["answer"]) if op == "list" else fx_tab_answer(op, reply["answer"])
        if out is None:
            note("engine_dropped", "tab_answer")
            return {"ok": False, "error": "BAD_ANSWER"}
        if op == "list":
            with self.lock:
                secrets = list(self.secrets)
            # (titles and addresses are the pages' words: masked as every page's answer; the rest is ours)
            out["tabs"] = [dict(t, title=hide_in(t["title"], secrets), url=hide_in(t["url"], secrets))
                           for t in out["tabs"]]
            out["last"] = self.looked_at_last(host)
            out["watching"] = self.watching_now()
            out["pid"] = host.ff
            self.sweep()
            with self.lock:
                every = who != "assistant" or (isinstance(rid, str) and rid in self.lists)
            if who == "vault":   # (the tab in front, by its site: never the list)
                out["tabs"] = [dict(t, title="", url=(page_origin({"url": t["url"]}) or "about:blank") + "/")
                               for t in out["tabs"] if t["tab"] == out["current"]]
            elif not every:
                out = self.limited(out, rid)
        return {"ok": True, "answer": out}

    # --- Whether the person looked at the browser (docs/OTHER-BROWSER-PHASE-B.md 4.3; the vault asks it) ---
    def focus_event(self, ev):
        """One of sway's window events: a focus on the browser's window is kept (which process drew it; whether it is
        ours is decided when asked, looked_at_last). Every other window leaves it as it was: the chat's window, a
        terminal or the vault's window in between change nothing."""
        if not isinstance(ev, dict) or ev.get("change") not in ("focus", "close") \
                or not isinstance(ev.get("container"), dict):
            return
        c = ev["container"]
        pid, app_id = c.get("pid"), c.get("app_id")
        if not fx_int(pid, 1, FX_INT_MAX) or not isinstance(app_id, str):
            return
        if app_id != FIREFOX_APP_ID:
            return
        seen = ("firefox", pid)
        with self.lock:
            if ev["change"] == "close":
                # (the window looked at last closed: none is until another is focused)
                if self.looked == seen:
                    self.looked = None
                return None
            self.looked = seen
        return seen

    def looked_at_last(self, host):
        """"firefox" or None: whether sway said the browser's window was focused, while a watcher runs, and that window
        is still the connected host's Firefox (its pid). A window of another program with that app id is not it: None.
        With no host (host None): "firefox" when its process still runs (nothing to compare its pid with: a window that
        only says it is the browser can make a request fail, never act)."""
        if not self.watching_now():
            return None
        with self.lock:
            seen = self.looked
        if not seen:
            return None
        if host is None:
            return "firefox" if running(seen[1]) else None
        return "firefox" if seen[1] == host.ff else None

    def watching_now(self):
        with self.lock:
            w = self.watcher
        return isinstance(w, subprocess.Popen) and w.poll() is None

    def tend_watch(self):
        """Every second (main) and when a host connects: the watcher runs while the image has the browser (started again,
        after WATCH_RETRY_FIRST seconds doubling up to WATCH_RETRY_MAX, when it ended), and is stopped, with what it saw
        forgotten, when it does not. Nothing without sway (SWAYSOCK)."""
        if not firefox_on():
            if self.watcher is not None or self.looked is not None:
                self.stop_watch()
                with self.lock:
                    self.watcher, self.looked = None, None
            return
        with self.lock:
            if self.watcher is not None or time.monotonic() < self.watch_next:
                return
        if os.environ.get("SWAYSOCK"):
            self.start_watch()

    def start_watch(self):
        """Follows sway's window events (/usr/bin/swaymsg -t subscribe -m -r '["window"]', the person's own sway, as the
        application and the tab bar ask it)."""
        with self.lock:
            if self.watcher is not None:
                return
            self.watcher = False
            self.watch_next = time.monotonic() + self.watch_wait
            self.watch_wait = min(self.watch_wait * 2, WATCH_RETRY_MAX)
        try:
            p = subprocess.Popen([SWAYMSG, "-t", "subscribe", "-m", "-r", '["window"]'], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, close_fds=True)
        except OSError:
            with self.lock:
                self.watcher = None
            return
        with self.lock:
            self.watcher = p
        threading.Thread(target=self.watching, args=(p,), daemon=True).start()

    def watching(self, p):
        try:
            while True:
                line = p.stdout.readline(SWAY_LINE_MAX)
                if not line:
                    break
                if not line.endswith(b"\n"):
                    while line and not line.endswith(b"\n"):   # (too long a line: skipped whole)
                        line = p.stdout.readline(SWAY_LINE_MAX)
                    continue
                try:
                    if self.focus_event(json.loads(line.decode("utf-8"))):
                        with self.lock:
                            self.watch_wait = WATCH_RETRY_FIRST   # (it works: a later end is retried soon)
                except (UnicodeDecodeError, ValueError, RecursionError):
                    continue
        except (OSError, ValueError):
            pass
        with self.lock:
            if self.watcher is p:
                # (sway restarted, or swaymsg ended: what it saw is forgotten, and tend_watch starts another)
                self.watcher, self.looked = None, None
        self.stop_watch(p)

    def stop_watch(self, p=None):
        with self.lock:
            p = p or self.watcher
        if p:
            try:
                p.terminate()
                p.wait(2)
            except (OSError, subprocess.TimeoutExpired):
                pass

    def fx_pages(self, tab, rid, who):
        """{"op": "pages"} of a tab of the browser ("f12"): its documents, for a request with a grant of it. The
        person's own command and the vault need none: the reader is put in for them (for the vault, only for its
        fill), and that is no grant."""
        number = int(tab[1:])
        host = self.firefox()
        if host is None:
            return {"ok": True, "pages": []}
        if who == "assistant":
            if not self.allowed(host, rid, number, "read"):
                return self.refuse("no_grant")
        else:
            origin = self.tab_origin(host, number)
            if not origin:
                return {"ok": True, "pages": []}
            why = self.inject(host, number, origin, who == "vault")
            if why:
                return {"ok": False, "error": why}
            if who == "person":
                with self.lock:
                    self.grants[(None, number)] = {"kind": "act", "origin": origin, "who": None,
                                                       "until": time.monotonic() + PERSON_LIFE}
        return {"ok": True, "pages": host.pages(number)}

    def fx_ask(self, page, inner, timeout, rid=None, who="assistant"):
        """One request to a page ("fx.<tab>.<doc>"), and its answer, masked."""
        m = FX_PAGE.fullmatch(page)
        host = self.firefox()
        op = inner.get("op")
        if who == "vault" and op not in FILL_OPS or who == "assistant" and m and host is not None and (
                op in ("login", "autofill")
                or not self.allowed(host, rid, int(m.group(1)), "read" if op in READ_OPS else "act")):
            note("grant_refused", "no_grant")
            return {"ok": False, "error": "Connection refused: NOT_GRANTED", "code": "NOT_GRANTED"}
        if not m or host is None or not host.has(int(m.group(1)), m.group(2)):
            note("ask_failed", "gone")
            return {"ok": False, "error": "No such file or directory: the page is gone"}
        if inner.get("op") == "autofill":
            self.keep(inner.get("password"), inner.get("origin"))
        wait = max(0.1, min(float(timeout or 5), 30))
        with self.lock:
            lock = self.fx_locks.setdefault(page, threading.Lock())
            if len(self.fx_locks) > 4 * FX_TABS_MAX:
                self.fx_locks = {page: lock}
        if not lock.acquire(timeout=wait):
            note("ask_failed", "timeout")
            return {"ok": False, "error": "Connection refused: the page is still answering another request"}
        try:
            reply = host.request({"to": {"tab": int(m.group(1)), "doc": m.group(2)}, "req": inner, "timeout": wait},
                                 wait + 1)
        finally:
            lock.release()
        if "answer" in reply:
            with self.lock:
                secrets = list(self.secrets)
            return {"ok": True, "answer": hide_all(reply["answer"], secrets)}
        note("ask_failed", "timeout" if reply.get("error") == "TIMEOUT" else "closed")
        code = reply.get("error")
        out = {"ok": False, "error": f"Connection refused: {code}"}
        if isinstance(code, str) and FX_CODE.fullmatch(code):
            out["code"] = code   # (the host's or the extension's own code: the vault tells a refusal apart, section 11)
        return out

    def browser_runs(self):
        """Whether the browser whose host was accepted last still runs (the same process: pid and start time)."""
        with self.lock:
            seen = self.browser
        if seen is None:
            return False
        ps = proc_stat(seen[0])
        return ps is not None and ps[1] == seen[1] and running(seen[0])

    def busy(self):
        """Whether the link has something to live for. It starts when somebody needs it (the application, the launcher
        with an address) and then lives as long as:
        - the browser whose host connected runs, with its host connected or between two hosts (it connects again within
          seconds): the passwords the vault filled stay hidden in every answer, and the filled sites are known, for as
          long as a page of that browser may show them; and a browser the person opened and never used the assistant in
          keeps its link, with no tab list or page asked for;
        - a request holds a yes of the person's (a grant, or the list of tabs): a slow model may think longer than
          IDLE_END between the yes and what it was asked for; sweep() ends them (their time, or their chat's end);
        - a person-open is being served.
        With none of them it ends IDLE_END seconds after the last request: time for a browser just started to connect
        (its host tries every 2 s at most, and who started it asks here all the while). A host whose process is gone, or
        whose browser is, holds nothing (firefox())."""
        host = self.firefox()
        with self.lock:
            if self.opening or self.grants or self.lists:
                return True
        return host is not None or self.browser_runs()

    # --- The application's side ---
    def only_its_applications(self, req, peer):
        """A request's ticket counts only from an application process the chat of that request started
        (own_application): from anything else it is as if it carried none."""
        rid = req.get("grant")
        with self.lock:
            who = [g["who"] for (r, _), g in self.grants.items() if r == rid and g["who"]]
            who += [g["who"] for r, g in self.lists.items() if r == rid]
        if who and not (peer and own_application(peer[0], who[0][0])):
            note("grant_refused", "not_the_app")
            return dict(req, grant="")
        return req

    def answer(self, req, peer=None):
        """One request on control.sock. peer: (pid, uid, chat_identity at the connection) of who asks; none, or unknown: the assistant, who needs a
        grant for everything about a page of the browser."""
        op = req.get("op") if isinstance(req, dict) else None
        who = requester(*peer[:2]) if peer else "assistant"
        if who == "person" and "grant" in req:
            who = "assistant"   # (it says it works for the assistant: a routine run by hand, a chat in a terminal)
        if who == "assistant" and op not in ("grant", "revoke", "tabinfo") and req.get("grant"):
            req = self.only_its_applications(req, peer)
        if op == "tabinfo":
            return self.tabinfo(req, peer)
        if op == "grant":
            return self.grant(req, peer)
        if op == "revoke":
            return self.revoke(req)
        if op == "may":
            # (would a request be served? asked by the application before it offers an action)
            m = FX_TAB.fullmatch(req["tab"]) if isinstance(req.get("tab"), str) else None
            host = self.firefox()
            return {"ok": bool(m) and req.get("kind") in ("read", "act") and (
                who == "person" or host is not None
                and self.allowed(host, req.get("grant"), int(m.group(1)), req["kind"]))}
        if op == "pages" and isinstance(req.get("tab"), str) and FX_TAB.fullmatch(req["tab"]):
            return self.fx_pages(req["tab"], req.get("grant"), who)
        if op == "firefox":
            return self.fx_control(req, who)
        if op == "ask":
            return self.fx_ask(str(req.get("page")), req.get("req") if isinstance(req.get("req"), dict) else {},
                               req.get("timeout"), req.get("grant"), who)
        if op == "pages":
            return {"ok": True, "pages": []}   # (no tab of the browser's: how a caller asks whether the link answers)
        if op == "forget":
            with self.lock:
                self.filled = set()
            return {"ok": True}
        if op == "exposed":
            got = req.get("origins")
            return self.exposed(got if isinstance(got, list) else [])
        return {"ok": False, "error": "unknown request"}

    def keep(self, password, origin):
        with self.lock:
            if isinstance(password, str) and password and password not in self.secrets:
                self.secrets = (self.secrets + [password])[-SECRETS_KEPT:]
            if isinstance(origin, str) and origin:
                self.filled.add(origin)

    def exposed(self, origins):
        """Whether a page of a site the vault filled may be on the screen: some tab in front of a window shows (or may
        show) a page whose origin is one the vault filled into (the link's own list, and the ones the vault gives). The
        DOM cannot prove a password is not drawn (a canvas, an image, a frame), so the whole site counts, until the tab
        leaves it or closes. From the parent's view (the tab list): a tab whose origin is not a web one, or no list in
        time, counts as showing it (fails closed). Private windows are never listed: the vault never fills there.
        "exposed" is null with no host connected: the caller decides (onscreen.firefox_exposed)."""
        with self.lock:
            origins = set(self.filled) | {o for o in origins if isinstance(o, str) and o}
        if not origins:
            return {"ok": True, "exposed": False}
        if self.host is None:
            return {"ok": True, "exposed": None}
        reply = self.firefox_tabs({"tabs": "list"}, EXPOSED_WAIT)
        listed = fx_tab_list(reply.get("answer")) if "answer" in reply else None
        shown = listed is None or any(t["active"] and (page_origin({"url": t["url"]}) or None) in origins | {None}
                                      for t in listed["tabs"])
        return {"ok": True, "exposed": True, "why": "other_browser"} if shown else {"ok": True, "exposed": False}

    def control(self, conn):
        with conn:
            try:
                pid, uid = peer(conn)
                if uid != os.getuid():
                    return
                connected = chat_identity(pid)   # (who this was when it connected; grant() looks again)
                f = conn.makefile("rwb")
                for line in f:
                    if len(line) > LINE_MAX:
                        return
                    self.last_busy = time.monotonic()
                    try:
                        req = json.loads(line.decode("utf-8"))
                        # (the one request that asks who the peer is; every other is answered by what it says)
                        if isinstance(req, dict) and req.get("op") == "firefox" and req.get("tabs") == "person-open":
                            out = self.person_open(req, (pid, uid))
                        else:
                            out = self.answer(req, (pid, uid, connected))
                    except (ValueError, UnicodeDecodeError, RecursionError):
                        out = {"ok": False, "error": "bad request"}
                    f.write(json_line(out))
                    f.flush()
            except OSError:
                pass


def listen(path):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o077)
    try:
        s.bind(path)
    finally:
        os.umask(old)
    s.listen(64)
    return s


def accepting(sock, fn):
    def loop():
        while True:
            try:
                c, _ = sock.accept()
            except OSError:
                return
            threading.Thread(target=fn, args=(c,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()


def no_core():
    """The link keeps the passwords the vault filled (to hide them): no core file is written if it crashes. (It
    stays dumpable, so that the vault can check by /proc/PID/exe that it is the link; the user's other programs
    still cannot read its memory, as Yama allows that only to its parents.)"""
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ImportError, ValueError, OSError):
        pass


def main():
    import fcntl
    no_core()
    base = os.path.join(runtime_base(), "falken")
    if not (private(base) and private(browser_dir())):
        raise SystemExit("the browser's runtime folders are not private")
    lock = open(os.path.join(browser_dir(), "link.lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0  # another link already runs
    link = Link()
    control_path = os.path.join(browser_dir(), "control.sock")
    control_sock = listen(control_path)
    engine_sock = listen(os.path.join(browser_dir(), "engine.sock"))
    mine = os.stat(control_path).st_ino
    with open(os.path.join(browser_dir(), "link.pid.tmp"), "w") as fh:
        fh.write(str(os.getpid()))
    os.replace(os.path.join(browser_dir(), "link.pid.tmp"), os.path.join(browser_dir(), "link.pid"))
    accepting(control_sock, link.control)
    accepting(engine_sock, link.engine_came)
    note("start")
    while True:
        time.sleep(1)
        try:
            if os.stat(control_path).st_ino != mine:
                note("end", "replaced")
                link.stop_watch()
                return 0  # another link took its place
        except OSError:
            note("end", "gone")
            link.stop_watch()
            return 0  # the folder went (logged out, or a test ended)
        link.tend_watch()
        link.sweep()
        if link.busy():
            link.last_busy = time.monotonic()
        elif time.monotonic() - link.last_busy > IDLE_END:
            for path in (control_path, os.path.join(browser_dir(), "engine.sock")):
                try:
                    os.unlink(path)
                except OSError:
                    pass
            note("end", "idle")
            link.stop_watch()
            return 0


if __name__ == "__main__":
    sys.exit(main())
