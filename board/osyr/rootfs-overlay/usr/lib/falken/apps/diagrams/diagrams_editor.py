"""Diagrams' editor: one diagram of Documents in draw.io, for the person to change by hand with the mouse.

diagrams.edit starts this helper (python3 -I -B diagrams_editor.py --diagram ID --lib FALKEN_LIB) and returns once
the editor shows the diagram. What protects what:

- Who may talk to it. It listens on 127.0.0.1 only, on a port the kernel picks. A connection is accepted only from
  a socket of this user (the kernel's table of TCP sockets, /proc/net/tcp, says whose the other end is: exactly one
  established socket), checked as it is accepted, before it takes one of the 24 slots, a thread or a byte read: so
  another user can neither talk to it nor hold its slots. The engine is given a one-time address (/open/<token>):
  its first request trades it for a session secret in an HttpOnly, SameSite=Strict cookie, and the address is dead
  after that one use, so the token another process may read in the engine's command line is worth nothing. Every
  other request needs the cookie; a Host that is not this address, a POST whose Origin is not this address, a
  request through the proxy for another address, CONNECT or any other method, a path outside draw.io's folder (no
  '..', no hidden names, no link out of it, regular files only): 403, logged (the first 20). A connection that
  breaks is one line in the log (the first 10), never a traceback.
- What the page may reach. Every answer carries a Content-Security-Policy that lets the page load and connect to
  nothing but this address (with data: and blob: for its own pictures); draw.io runs with lockdown, stealth, no
  plugins, no service worker and no storage services (embed=1&proto=json, and package/drawio's PreConfig.js); this
  helper serves its own js/PostConfig.js, which opens no link (window.open, a link's click, draw.io's openLink: the
  person is told the address instead), so a link in a diagram cannot replace the editor's page.
- The engine: OSYR Browser (BROWSER_DIR), the browser in the image. A browser that someone else could change is not
  started. This helper is its proxy; only the environment it needs (its display, the language, folders of its own in
  the runtime folder, removed at the end or by the next launch) and no session bus (the runtime folder it is given is
  an empty one of its own); and, with Landlock ABI 4, a domain of its own that is TCP only: it may connect by TCP to
  this helper's port alone and bind none. Unix sockets (its display) are not limited, nor is UDP, and no file rules
  (the browser's sandbox needs user namespaces).
  It is a second copy of the person's program with a throw-away profile and HOME for this run (nothing of
  their profile, ~/.mozilla or settings is read or written), its own window name, never their running copy
  (--no-remote --new-instance). The profile's user.js (PREFS) sends everything through the proxy with no bypass,
  turns name lookups, UDP protocols (WebRTC, HTTP/3, WebTransport) and its background requests off, and does not
  enable the add-ons of the browser's folder (our extension); were it to run, its host would find no link (no
  runtime folder of the person's) and the link would refuse it (its parent's arguments are not the launcher's).
  Its main barrier is the browser's own sandbox. It is started only inside the Landlock domain: not at all without.
  The prefs are not locked (accepted): the person, who can reach the browser's menus, can change them, the proxy
  included; TCP stays limited to this helper's port by Landlock, UDP would then not be.
  The toolbar is hidden only while the single tab is the editor's: with another tab, a new window or another page it
  shows, so there is a way back.
  Its file dialog (draw.io's import) is GTK's, in the browser's process, which has no file rules: it reaches every
  file the person can, not only Documents. HOME being the run's own, it has a bookmark to their Documents folder.
- The helper itself, once the engine has started, confines itself with Landlock (a kernel without it is logged and
  shown in edit's answer as confined: 0): it may read the system's files, draw.io's and its own code, write only in
  Documents and its runtime folder, make no TCP connection and bind no port (ABI 4), and with ABI 6 neither reach an
  abstract unix socket nor signal a process outside its domain. Landlock does not cover connecting to a unix socket
  by its path (the session bus, and through it systemd's user manager), so a seccomp filter then refuses it any new
  unix socket (x86-64). The one connection to sway it needs (the workspace it goes back to) is opened before and
  kept; the addresses of the compositor and the bus are dropped. A small process started before the helper confines
  itself ends the engine when the helper ends, whatever way.
- What may be written. A save goes only through diagrams_app.save_by_hand, the application's own path: only the
  file it was started for, at most 10 MB, read back first as any draw.io file from elsewhere is (no DOCTYPE or
  entity, a drawing that can be read), the version before kept in Documents/.versions. The state (saves, the mark
  of the file saved) is written at every save, so it is right even if the helper is killed. Save, recover and exit
  go one at a time, and the page marks every drawing it hands over: a recovery older than the last save, arriving
  late, is not kept, and none after Exit.
- What is never lost. draw.io's autosave events keep the unsaved drawing in a recovery file beside the kept
  versions (Documents/.versions/<id>.drawio/unsaved.recovery, never over the diagram); a save or a deliberate
  discard takes it away, and so does deleting the diagram. If the window is closed (or the page loaded again) with
  unsaved changes, the next load brings the latest back, unsaved, and says so; diagrams.read tells the agent they are
  there. A recovery is offered only for the file as it was when it was kept (its mark in unsaved.json, which is
  checked: numbers and a mark only, the folders real ones).

The bridge page holds draw.io in a frame and speaks its embed protocol: init -> load (the xml), autosave -> POST
recover, save -> POST save -> status (saved) or dialog (refused: the person sees why; the change stays in the
editor), exit -> POST event. It ends when the engine ends (the window closed) or draw.io says exit (its Exit
button), and records what happened in its state file, which diagrams.read and diagrams.edit report. What goes wrong
is shown to the person in the editor and written on stderr (Falken's diagrams-editor.err).
"""
import argparse
import ctypes
import fcntl
import html
import http.server
import json
import os
import pathlib
import secrets
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
APP_ID = "falken-diagrams-editor"
DEFAULT_DRAWIO = "/usr/share/drawio"
READY_WAIT = 20.0          # seconds diagrams.edit waits for the editor to show the diagram (a request has 30)
FIRST_WORKSPACE = 3        # (1 is the assistant's, 2 the browser's)
MAX_BODY = (10 << 20) + 4096
MAX_CONNECTIONS = 24       # at once: draw.io loads a few dozen files at start
SOCKET_TIMEOUT = 30
REFUSALS_LOGGED = 20       # distinct refusals logged, of each kind (note_refused)
BUSY = 3                   # the helper's exit status when another editor is open
COOKIE = "falken_editor"
LANGS = {"es": "es", "en": "en", "ca": "ca", "de": "de", "fr": "fr", "it": "it", "pt": "pt"}
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".json": "application/json", ".xml": "application/xml",
        ".txt": "text/plain; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png", ".gif": "image/gif",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".ico": "image/x-icon", ".webp": "image/webp",
        ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf",
        ".wasm": "application/wasm", ".mp3": "audio/mpeg"}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self' data:; connect-src 'self' data: blob:; frame-src 'self'; worker-src 'self' blob:; "
       "media-src 'self' data: blob:; manifest-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'self'")
PARAMS = ("embed=1&proto=json&spin=1&saveAndExit=0&lockdown=1&stealth=1&pwa=0&plugins=0&gapi=0&od=0&db=0&gh=0&gl=0"
          "&tr=0&libraries=1")
# The browser in the image (= osyr/other_browser.py BROWSER_DIR and PROGRAM, apps/browser/browser_link.py FIREFOX_*),
# whose it must be, and the folder the check starts at (only the tests set others)
BROWSER_DIR = "/usr/lib/osyr-browser"
BROWSER_PROGRAMS = ("osyr-browser", "osyr-browser-bin")   # the stub, and what it becomes
BROWSER_UID = 0
BROWSER_TOP = "/"
BROWSER_SET_ENV = {"MOZ_ENABLE_WAYLAND": "1", "GDK_BACKEND": "wayland", "MOZ_CRASHREPORTER_DISABLE": "1"}
# The throw-away profile's user.js (the system's policies apply too: etc/osyr-browser/policies). The proxy's port is
# added by write_profile.
PREFS = {
    # everything through this helper: no bypass (localhost included), never direct when it fails
    "network.proxy.type": 1,
    "network.proxy.http": "127.0.0.1",
    "network.proxy.ssl": "127.0.0.1",
    "network.proxy.no_proxies_on": "",
    "network.proxy.allow_hijacking_localhost": True,
    "network.proxy.failover_direct": False,
    "network.proxy.allow_bypass": False,
    # few at once: the helper takes MAX_CONNECTIONS and a save that is dropped is not sent again
    "network.http.max-persistent-connections-per-proxy": 6,
    # no name lookups and nothing over UDP, which the Landlock domain does not limit
    "network.dns.disabled": True,
    "network.trr.mode": 5,
    "network.dns.disablePrefetch": True,
    "network.dns.disablePrefetchFromHTTPS": True,
    "network.http.http3.enable": False,
    "network.webtransport.enabled": False,
    "media.peerconnection.enabled": False,
    # no requests of its own
    "network.prefetch-next": False,
    "network.predictor.enabled": False,
    "network.http.speculative-parallel-limit": 0,
    "network.captive-portal-service.enabled": False,
    "network.connectivity-service.enabled": False,
    "network.manage-offline-status": False,
    # (release builds ignore this one: their Remote Settings requests are refused by the helper, as any other)
    "services.settings.server": "data:,#remote-settings-dummy/v1",
    "app.normandy.enabled": False,
    "datareporting.policy.dataSubmissionEnabled": False,
    "browser.safebrowsing.malware.enabled": False,
    "browser.safebrowsing.phishing.enabled": False,
    "browser.safebrowsing.downloads.enabled": False,
    "browser.safebrowsing.blockedURIs.enabled": False,
    "browser.safebrowsing.provider.mozilla.updateURL": "",
    "browser.safebrowsing.provider.google.updateURL": "",
    "browser.safebrowsing.provider.google4.updateURL": "",
    "extensions.update.enabled": False,
    "extensions.systemAddon.update.enabled": False,
    "extensions.getAddons.cache.enabled": False,
    "browser.region.network.url": "",
    "browser.region.update.enabled": False,
    "browser.search.update": False,
    "dom.push.connection.enabled": False,
    "geo.enabled": False,
    # the add-ons of the browser's folder are not turned on in this new profile (scopes: all)
    "extensions.autoDisableScopes": 15,
    # no session restore, no first-run or update pages, nothing asked
    "browser.startup.page": 0,
    "browser.sessionstore.resume_from_crash": False,
    "browser.startup.homepage_override.mstone": "ignore",
    "startup.homepage_welcome_url": "",
    "startup.homepage_welcome_url.additional": "",
    "browser.aboutwelcome.enabled": False,
    "termsofuse.bypassNotification": True,
    "browser.shell.checkDefaultBrowser": False,
    "browser.cache.disk.enable": False,
    # chrome/userChrome.css: USER_CHROME
    "toolkit.legacyUserProfileCustomizations.stylesheets": True,
}
TITLE_SUFFIX = " - Diagrams editor"   # the page's title ends with it (the tab's label, cut at 256 by the browser)
TITLE_SHOWN = 200
# No tabs or address bar while the one tab is the editor's. Any other tab, window or page shows them again (Ctrl+T and
# Ctrl+N cannot be taken from the browser: without them the person would be left on a blank page).
USER_CHROME = (f':root:has(.tabbrowser-tab[selected][label$="{TITLE_SUFFIX}"])'
               ':not(:has(.tabbrowser-tab:not([selected]))) #navigator-toolbox { visibility: collapse !important; }\n')
# What the engine is given of the environment (and its profile's folders). No session bus: the engine gets a runtime
# folder of its own inside its profile (0700, empty: no bus socket for GLib to find there) and the compositor's socket
# by its full path, and no DBUS_SESSION_BUS_ADDRESS.
ENGINE_ENV = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LANGUAGE", "TZ", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR",
              "XDG_SESSION_TYPE", "FONTCONFIG_FILE", "FONTCONFIG_PATH")
# (installed() and the helper say this when there is no browser to show the editor)
NO_BROWSER = "the browser that shows the editor could not be started"


def log(*words):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "diagrams-editor:", *words, file=sys.stderr, flush=True)


# --- What the application asks -------------------------------------------------------------------

def drawio_dir():
    return os.environ.get("FALKEN_DRAWIO_DIR") or DEFAULT_DRAWIO


ENGINE_OOM_ADJ = 800   # the engine's place when memory runs out (OSYR's osyr/memorder.py: web pages go first)
# The browser writes 0 for its own main process as it starts, whatever it was given, and its first processes take
# that (seen on image 7, 30 Dec 2026): a small program of its own, started before this helper closes the files to
# itself, gives the place back to every process of this person whose program is in the browser's folder, a few times
# while the engine starts, and ends. (The person's own browser gets it from the extension's host, which the editor's
# copy does not run. Only ever raised; the browser's own later changes are off by policy.)
ENGINE_PLACE_AT = (3, 7, 20, 30, 60, 120)   # seconds between its passes (the last one four minutes after the start)
ENGINE_PLACER = r"""
import os, sys, time
base, place = sys.argv[1] + "/", int(sys.argv[2])
for wait in sys.argv[3:]:
    time.sleep(float(wait))
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            if os.stat("/proc/" + name).st_uid != os.getuid() or not os.readlink("/proc/" + name + "/exe").startswith(base):
                continue
            with open("/proc/" + name + "/oom_score_adj") as fh:
                if int(fh.read().strip()) >= place:
                    continue
            with open("/proc/" + name + "/oom_score_adj", "w") as fh:
                fh.write(str(place))
        except (OSError, ValueError):
            pass
"""


def place_engine():
    """Starts the program that gives the engine's processes their place back (ENGINE_PLACER). Never fails the editor."""
    try:
        subprocess.Popen([sys.executable, "-I", "-B", "-c", ENGINE_PLACER, BROWSER_DIR, str(ENGINE_OOM_ADJ),
                          *map(str, ENGINE_PLACE_AT)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True, cwd="/", env={"PATH": "/usr/bin:/bin"})
    except (OSError, subprocess.SubprocessError) as e:
        log(f"the engine's place when memory runs out was not given back ({type(e).__name__})")


def trusted_browser(program):
    """Whether the browser's two programs and every folder above them (from BROWSER_TOP) are real ones of
    BROWSER_UID's that nobody else can write (the launcher's own rule, osyr/other_browser.py installed())."""
    folder = os.path.dirname(program)
    paths = [(BROWSER_TOP, stat.S_ISDIR)]
    if os.path.commonpath([BROWSER_TOP, folder]) != BROWSER_TOP:
        return False
    here = BROWSER_TOP
    for part in os.path.relpath(folder, BROWSER_TOP).split(os.sep):
        if part != ".":
            here = os.path.join(here, part)
            paths.append((here, stat.S_ISDIR))
    paths += [(os.path.join(folder, n), stat.S_ISREG) for n in BROWSER_PROGRAMS]
    for path, kind in paths:
        try:
            st = os.lstat(path)
        except OSError:
            return False
        if not kind(st.st_mode) or st.st_uid != BROWSER_UID or st.st_mode & 0o7022:
            return False
    return os.access(program, os.X_OK)


def engine():
    """The program that shows the editor: the browser in the image. None when it cannot be used (not there, or one
    that someone else could change)."""
    program = os.path.join(BROWSER_DIR, BROWSER_PROGRAMS[0])
    return program if trusted_browser(program) else None


def has_screen():
    """A Wayland display this session can open a window on: its socket is there (in a test session with no
    compositor, WAYLAND_DISPLAY may be set and nothing listens)."""
    name = os.environ.get("WAYLAND_DISPLAY")
    if not name:
        return False
    path = name if os.path.isabs(name) else os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "", name)
    try:
        return stat.S_ISSOCK(os.stat(path).st_mode)
    except OSError:
        return False


def installed():
    """None when the editor can be opened, else why not (in words for the agent)."""
    root = drawio_dir()
    if not (os.path.isfile(os.path.join(root, "index.html")) and os.path.isfile(os.path.join(root, "js", "app.min.js"))):
        return "the draw.io editor is not installed on this system"
    # (the browser is only started inside a Landlock domain for TCP: ABI 4)
    if not engine() or landlock_abi() < 4:
        return NO_BROWSER
    return None


def folder():
    """The helper's runtime folder (Falken's runtime folder/diagrams-editor, the user's alone)."""
    from falken import host
    path = os.path.join(host.runtime_dir(), "diagrams-editor")
    host.own_private_dir(path)
    return path


def state_path():
    return os.path.join(folder(), "editor.json")


def read_state():
    try:
        with open(state_path(), encoding="utf-8") as fh:
            st = json.load(fh)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(st):
    path = state_path()
    tmp = f"{path}.{secrets.token_hex(4)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(st, fh)
    os.replace(tmp, path)


def is_open():
    """Whether a helper runs now: it holds the lock for as long as it lives (no stale number to be wrong about)."""
    try:
        fd = os.open(os.path.join(folder(), "editor.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def status(pid=None):
    """The last editor's state ({} when none, or another diagram's when pid is given), with "open" now."""
    try:
        st = read_state()
    except OSError:
        return {}
    if not st or (pid is not None and st.get("id") != pid):
        return {}
    st["open"] = is_open() and st.get("phase") in ("starting", "open")
    return st


def focus(st):
    if st.get("app_id") and shutil.which("swaymsg") and os.environ.get("SWAYSOCK"):
        try:
            subprocess.run(["swaymsg", '[app_id="^' + st["app_id"].replace(".", "\\.") + '$"]', "focus"],
                           capture_output=True, timeout=5, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass


def start(pid, lib):
    """Starts the helper for the diagram pid and waits for the editor to show it. (state, None) or (None, why);
    why is "BUSY" when another editor holds the lock."""
    err = None
    try:
        from falken import host
        err = host.error_pipe("diagrams-editor")
    except Exception:  # noqa: BLE001 (the editor opens without its log rather than not at all)
        err = None
    try:
        proc = subprocess.Popen([sys.executable, "-I", "-B", os.path.abspath(__file__), "--diagram", pid, "--lib", lib],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL if err is None else err, start_new_session=True, close_fds=True)
    except OSError as e:
        return None, f"the editor's helper did not start ({e})"
    finally:
        if err is not None:
            os.close(err)

    def mine():
        st = read_state()
        return st if st.get("helper") == proc.pid else {}
    deadline = time.monotonic() + READY_WAIT
    while time.monotonic() < deadline:
        st = mine()
        if st.get("phase") == "open":
            return st, None
        if st.get("phase") in ("failed", "closed"):
            return None, st.get("error") or "the editor closed at once"
        code = proc.poll()
        if code is not None:
            st = mine()
            if st.get("phase") == "open":
                return st, None
            if code == BUSY:
                return None, "BUSY"
            return None, st.get("error") or f"the editor's helper stopped (exit status {code})"
        time.sleep(0.15)
    st = mine() or {"helper": proc.pid, "id": pid}
    st["slow"] = True   # alive, but draw.io has not shown the diagram yet
    return st, None


# --- sway, over one connection opened before the helper confines itself ---------------------------

class Sway:
    """sway's IPC (i3's protocol): connected once, while the helper may still reach the compositor's socket; the
    helper keeps the connection and forgets the address. Every call is None without sway."""

    def __init__(self):
        self.sock = None
        path = os.environ.get("SWAYSOCK")
        if path:
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.settimeout(5)
                s.connect(path)
                self.sock = s
            except OSError:
                self.sock = None

    def ask(self, kind, payload=""):
        if self.sock is None:
            return None
        try:
            body = payload.encode()
            self.sock.sendall(b"i3-ipc" + struct.pack("<II", len(body), kind) + body)
            head = b""
            while len(head) < 14:
                chunk = self.sock.recv(14 - len(head))
                if not chunk:
                    return None
                head += chunk
            n = struct.unpack("<II", head[6:])[0]
            data = b""
            while len(data) < n:
                chunk = self.sock.recv(n - len(data))
                if not chunk:
                    return None
                data += chunk
            return json.loads(data)
        except (OSError, ValueError, struct.error):
            return None

    def workspaces(self):
        return self.ask(1) or []

    def command(self, text):
        return self.ask(0, text)

    def to_free_workspace(self):
        """Goes to the first workspace without windows from 3 on, so the editor has a screen of its own (as `osyr
        app run` opens a program). (the workspace it was on, the one it went to), or (None, None)."""
        ws = self.workspaces()
        if not ws:
            return None, None
        before = next((w.get("num") for w in ws if w.get("focused")), None)
        used = {w.get("num") for w in ws}
        n = next(i for i in range(FIRST_WORKSPACE, 100) if i not in used)
        return (before, n) if self.command(f"workspace number {n}") is not None else (None, None)

    def back(self, before, ws):
        """Back to the workspace it was on, if the person is still on the editor's."""
        if before is None or ws is None:
            return
        now = next((w.get("num") for w in self.workspaces() if w.get("focused")), None)
        if now == ws:
            self.command(f"workspace number {before}")


# --- Landlock --------------------------------------------------------------------------------------

LL_CREATE, LL_ADD, LL_RESTRICT = 444, 445, 446
LL_VERSION = 1
RULE_PATH_BENEATH, RULE_NET_PORT = 1, 2
FS_EXECUTE, FS_WRITE_FILE, FS_READ_FILE, FS_READ_DIR = 1, 2, 4, 8
FS_MAKE_SYM, FS_REFER, FS_TRUNCATE, FS_IOCTL_DEV = 4096, 8192, 16384, 32768
NET_BIND_TCP, NET_CONNECT_TCP = 1, 2
SCOPE_ABSTRACT_UNIX_SOCKET, SCOPE_SIGNAL = 1, 2


class _PathBeneath(ctypes.Structure):
    _pack_ = 1
    _layout_ = "ms"   # (packed: 12 bytes, as the kernel's __attribute__((packed)); the same with either layout)
    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


class _NetPort(ctypes.Structure):
    _fields_ = [("allowed_access", ctypes.c_uint64), ("port", ctypes.c_uint64)]


def _libc():
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    return libc


def landlock_abi():
    return _libc().syscall(LL_CREATE, None, ctypes.c_size_t(0), ctypes.c_uint32(LL_VERSION))


def _restrict(fs, net, scoped, paths=(), ports=()):
    """Builds a ruleset (fs, net, scoped: the access it handles), adds the rules and restricts this thread (and
    what it starts) to it. paths: (path, access); ports: (port, access)."""
    libc = _libc()
    syscall = libc.syscall
    abi = landlock_abi()
    attr = (ctypes.c_uint64 * 3)(fs, net, scoped)
    size = 8 if abi < 4 else (16 if abi < 6 else 24)
    rfd = syscall(LL_CREATE, ctypes.byref(attr), ctypes.c_size_t(size), ctypes.c_uint32(0))
    if rfd < 0:
        raise OSError(ctypes.get_errno(), "landlock_create_ruleset")
    try:
        for p, access in paths:
            try:
                fd = os.open(p, os.O_PATH | os.O_CLOEXEC)
            except OSError:
                continue
            try:
                allowed = access if stat.S_ISDIR(os.fstat(fd).st_mode) else \
                    access & (FS_EXECUTE | FS_READ_FILE | FS_WRITE_FILE | FS_TRUNCATE | FS_IOCTL_DEV)
                rule = _PathBeneath(allowed & fs, fd)
                if syscall(LL_ADD, ctypes.c_int(rfd), ctypes.c_int(RULE_PATH_BENEATH), ctypes.byref(rule),
                           ctypes.c_uint32(0)):
                    raise OSError(ctypes.get_errno(), f"landlock_add_rule {p}")
            finally:
                os.close(fd)
        for port, access in ports:
            rule = _NetPort(access, port)
            if syscall(LL_ADD, ctypes.c_int(rfd), ctypes.c_int(RULE_NET_PORT), ctypes.byref(rule), ctypes.c_uint32(0)):
                raise OSError(ctypes.get_errno(), f"landlock_add_rule port {port}")
        if libc.prctl(38, 1, 0, 0, 0):   # PR_SET_NO_NEW_PRIVS
            raise OSError(ctypes.get_errno(), "PR_SET_NO_NEW_PRIVS")
        if syscall(LL_RESTRICT, ctypes.c_int(rfd), ctypes.c_uint32(0)):
            raise OSError(ctypes.get_errno(), "landlock_restrict_self")
    finally:
        os.close(rfd)


def confine(read_only, read_write):
    """Landlock for the helper: reading (and running) only under read_only and read_write, writing only under
    read_write; with ABI 4 no TCP bind or connect at all (the listening socket is already bound); with ABI 6 no
    abstract unix socket and no signal outside its domain. Returns the ABI used, or 0 when the kernel has no
    Landlock (logged; the helper still listens on 127.0.0.1 only)."""
    abi = landlock_abi()
    if abi < 1:
        log("no Landlock in this kernel: the helper is not confined (it still listens on 127.0.0.1 only)")
        return 0
    fs = (FS_MAKE_SYM << 1) - 1
    if abi >= 2:
        fs |= FS_REFER
    if abi >= 3:
        fs |= FS_TRUNCATE
    if abi >= 5:
        fs |= FS_IOCTL_DEV
    net = NET_BIND_TCP | NET_CONNECT_TCP if abi >= 4 else 0
    scoped = SCOPE_ABSTRACT_UNIX_SOCKET | SCOPE_SIGNAL if abi >= 6 else 0
    read = FS_EXECUTE | FS_READ_FILE | FS_READ_DIR
    _restrict(fs, net, scoped, [(p, read) for p in read_only] + [(p, fs) for p in read_write])
    return abi


def confine_engine(port):
    """Landlock for the engine, in its process before it runs (a preexec): TCP connections to this helper's port
    only, no bind; nothing else (no file rules: the browser's sandbox is its own). True when applied."""
    try:
        if landlock_abi() < 4:
            return False
        _restrict(0, NET_BIND_TCP | NET_CONNECT_TCP, 0, ports=[(port, NET_CONNECT_TCP)])
        return True
    except OSError:
        return False


# --- seccomp: no new unix socket ----------------------------------------------------------------------

_AUDIT_ARCH_X86_64 = 0xC000003E
_NR_SOCKET, _NR_SOCKETPAIR, _NR_IO_URING_SETUP, _NR_SECCOMP = 41, 53, 425, 317
_AF_UNIX = 1


class _SockFilter(ctypes.Structure):
    _fields_ = [("code", ctypes.c_uint16), ("jt", ctypes.c_uint8), ("jf", ctypes.c_uint8), ("k", ctypes.c_uint32)]


class _SockFprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_uint16), ("filter", ctypes.POINTER(_SockFilter))]


def no_new_unix_sockets():
    """A seccomp filter for every thread of this process: socket() and socketpair() of AF_UNIX, and io_uring (which
    could make one), fail with EPERM. Landlock (ABI 8) does not cover connecting to a unix socket by its path: the
    session bus, systemd's user manager. The connections the helper already has stay. True when applied (x86-64
    only; elsewhere False, logged)."""
    import platform
    if platform.machine() != "x86_64":
        log("no seccomp filter on this machine: the helper could still open a unix socket")
        return False
    LD, JEQ, JGE, RET = 0x20, 0x15, 0x35, 0x06
    ERRNO, ALLOW = 0x00050000 | 1, 0x7FFF0000
    prog = [
        (LD, 0, 0, 4),                       # 0 arch
        (JEQ, 1, 0, _AUDIT_ARCH_X86_64),     # 1 -> 3
        (RET, 0, 0, ERRNO),                  # 2 another arch: refused
        (LD, 0, 0, 0),                       # 3 nr
        (JGE, 6, 0, 0x40000000),             # 4 x32: refused (-> 11)
        (JEQ, 3, 0, _NR_SOCKET),             # 5 -> 9
        (JEQ, 2, 0, _NR_SOCKETPAIR),         # 6 -> 9
        (JEQ, 3, 0, _NR_IO_URING_SETUP),     # 7 -> 11
        (RET, 0, 0, ALLOW),                  # 8
        (LD, 0, 0, 16),                      # 9 args[0], low half
        (JEQ, 0, 1, _AF_UNIX),               # 10 AF_UNIX -> 11, else -> 12
        (RET, 0, 0, ERRNO),                  # 11
        (RET, 0, 0, ALLOW),                  # 12
    ]
    arr = (_SockFilter * len(prog))(*[_SockFilter(*p) for p in prog])
    fprog = _SockFprog(len(prog), arr)
    libc = _libc()
    if libc.prctl(38, 1, 0, 0, 0):   # PR_SET_NO_NEW_PRIVS
        log("no seccomp filter (no_new_privs refused): the helper could still open a unix socket")
        return False
    # seccomp(SECCOMP_SET_MODE_FILTER, SECCOMP_FILTER_FLAG_TSYNC, prog): every thread
    if libc.syscall(_NR_SECCOMP, ctypes.c_uint(1), ctypes.c_uint(1), ctypes.byref(fprog)):
        log(f"no seccomp filter ({os.strerror(ctypes.get_errno())}): the helper could still open a unix socket")
        return False
    return True


# --- Who is at the other end ------------------------------------------------------------------------

def _hex_addr(ip, port):
    return "".join(f"{int(x):02X}" for x in reversed(ip.split("."))) + f":{port:04X}"


class TcpTable:
    """The kernel's table of TCP sockets, opened once (before the helper confines itself: Landlock would refuse
    /proc afterwards) and read again from its start for every connection."""

    def __init__(self):
        self.lock = threading.Lock()
        try:
            self.fd = os.open("/proc/self/net/tcp", os.O_RDONLY | os.O_CLOEXEC)
        except OSError:
            self.fd = None

    def text(self):
        if self.fd is None:
            return ""
        with self.lock:
            os.lseek(self.fd, 0, os.SEEK_SET)
            parts = []
            while True:
                chunk = os.read(self.fd, 1 << 16)
                if not chunk:
                    break
                parts.append(chunk)
        return b"".join(parts).decode("ascii", "replace")

    def __del__(self):
        if getattr(self, "fd", None) is not None:
            os.close(self.fd)
            self.fd = None


def peer_uid(client, server_port, table=None):
    """The user of the socket at the other end of a connection from 127.0.0.1 (the kernel's TCP table: the
    client's socket is the one whose local address is the client's and whose remote is this server), or None."""
    want_local, want_remote = _hex_addr(client[0], client[1]), _hex_addr("127.0.0.1", server_port)
    try:
        found = [int(f[7]) for f in (line.split() for line in (table or TcpTable()).text().splitlines()[1:])
                 if len(f) > 7 and f[1] == want_local and f[2] == want_remote and f[3] == "01"]   # ESTABLISHED
    except (OSError, ValueError):
        return None
    return found[0] if len(found) == 1 else None


# --- The bridge ----------------------------------------------------------------------------------

POSTCONFIG_JS = r"""/**
 * Falken Diagrams (diagrams_editor.py): served in place of draw.io's js/PostConfig.js, loaded after app.min.js.
 * No icon search (a web service), and no link is opened: a link would replace the editor's page in the engine
 * (and its unsaved work). The person is told the address instead (the bridge shows it).
 */
window.ICONSEARCH_PATH = null;
window.ICON_SERVICE_PATH = null;
(function () {
  function tell(url) {
    try {
      window.parent.postMessage(JSON.stringify({event: 'falken-link', url: String(url || '').slice(0, 300)}),
                                location.origin);
    } catch (e) { /* nothing to tell */ }
  }
  window.open = function (url) { tell(url); return null; };
  if (window.EditorUi) { EditorUi.prototype.openLink = function (href) { tell(href); return null; }; }
  if (window.Graph) { Graph.prototype.openLink = function (href) { tell(href); return null; }; }
  document.addEventListener('click', function (e) {
    var a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    if (a && !/^#/.test(a.getAttribute('href') || '')) { e.preventDefault(); e.stopPropagation(); tell(a.href); }
  }, true);
})();
"""

BRIDGE_JS = r"""'use strict';
// Falken Diagrams: the bridge between draw.io (embed=1, proto=json, in the frame) and the helper that serves it.
(function () {
  var frame = null, shown = false, dirty = false, pending = null, timer = null, seq = 0;
  // (a mark for each drawing draw.io hands over, growing even across a reload of this page: the helper keeps no
  // recovery older than what was saved)
  function next() { seq = Math.max(Date.now(), seq + 1); return seq; }
  var root = document.documentElement;
  var title = root.getAttribute('data-title') || '';
  window.open = function () { return null; };
  function post(path, body, type, mark) {
    var h = {'Content-Type': type || 'application/json'};
    if (mark) { h['X-Falken-Seq'] = String(mark); }
    return fetch(path, {method: 'POST', cache: 'no-store', credentials: 'same-origin', headers: h, body: body});
  }
  function tell(event, extra) {
    var o = extra || {}; o.event = event;
    return post('event', JSON.stringify(o)).catch(function () {});
  }
  function show(text) {
    var m = document.getElementById('msg'); m.textContent = text; m.hidden = false;
  }
  function send(msg) { frame.contentWindow.postMessage(JSON.stringify(msg), location.origin); }
  function keep() {   // the unsaved drawing, to the recovery file (never over the diagram)
    timer = null;
    if (pending === null) { return; }
    var xml = pending[0], mark = pending[1]; pending = null;
    post('recover', xml, 'application/xml', mark).catch(function () {});
  }
  function save(xml, exit) {
    if (typeof xml !== 'string') { return; }
    send({action: 'spinner', show: true, message: 'Saving'});
    post('save', xml, 'application/xml', next()).then(function (r) {
      return r.json().catch(function () { return {ok: false, message: 'The helper answered ' + r.status + '.'}; });
    }).then(function (a) {
      send({action: 'spinner', show: false});
      if (a.ok) {
        dirty = false; pending = null;
        send({action: 'status', message: a.message || 'Saved', modified: false});
        if (exit) { tell('exit', {modified: false}); }
      } else {
        send({action: 'dialog', title: 'Not saved', message: a.message || 'The diagram was not saved.',
              button: 'OK', modified: true});
      }
    }).catch(function (e) {
      send({action: 'spinner', show: false});
      send({action: 'dialog', title: 'Not saved', button: 'OK', modified: true,
            message: 'The diagram could not be saved: the editor\'s helper does not answer (' + e + '). ' +
                     'Your changes are still here: keep this window open and ask for help.'});
    });
  }
  window.addEventListener('beforeunload', function (e) {
    if (dirty) { e.preventDefault(); e.returnValue = ''; return ''; }
  });
  window.addEventListener('message', function (e) {
    if (!frame || e.source !== frame.contentWindow || e.origin !== location.origin || typeof e.data !== 'string') {
      return;
    }
    var m;
    try { m = JSON.parse(e.data); } catch (x) { return; }
    if (!m || typeof m !== 'object') { return; }
    if (m.event === 'init') {
      fetch('diagram', {cache: 'no-store', credentials: 'same-origin'}).then(function (r) {
        if (!r.ok) { throw new Error('the helper answered ' + r.status); }
        var recovered = r.headers.get('X-Falken-Recovered');
        return r.text().then(function (xml) { return [xml, recovered]; });
      }).then(function (got) {
        send({action: 'load', xml: got[0], autosave: 1, title: title, modified: 'unsavedChanges'});
        if (got[1]) {
          dirty = true;
          send({action: 'status', message: 'Unsaved changes brought back', modified: true});
          send({action: 'dialog', title: 'Unsaved changes brought back', button: 'OK', modified: true,
                message: got[1]});
        }
      }).catch(function (err) {
        show('The diagram could not be opened: ' + err + '. Close this window and ask again.');
        tell('error', {message: 'load: ' + err});
      });
    } else if (m.event === 'load') {
      if (!shown) { shown = true; tell('ready'); }
    } else if (m.event === 'autosave') {
      if (typeof m.xml === 'string') {
        dirty = true; pending = [m.xml, next()];
        if (timer === null) { timer = setTimeout(keep, 1500); }
      }
    } else if (m.event === 'save') {
      save(m.xml, !!m.exit);
    } else if (m.event === 'exit') {
      dirty = false;
      tell('exit', {modified: !!m.modified});
    } else if (m.event === 'falken-link') {
      send({action: 'dialog', title: 'Link not opened', button: 'OK',
            message: 'Links are not opened from the diagram editor (it works offline). The link goes to: ' +
                     String(m.url || '')});
    }
  });
  window.addEventListener('DOMContentLoaded', function () {
    frame = document.getElementById('editor');
    frame.src = frame.getAttribute('data-src');
  });
})();
"""


def bridge_html(title, lang):
    t = html.escape(title[:TITLE_SHOWN], quote=True)
    src = html.escape(f"drawio/index.html?{PARAMS}&lang={lang}", quote=True)
    return (f'<!DOCTYPE html>\n<html lang="{lang}" data-title="{t}"><head><meta charset="utf-8">'
            f'<title>{t}{TITLE_SUFFIX}</title>'
            '<style>html,body{margin:0;height:100%;overflow:hidden;background:#fff}'
            'iframe{border:0;width:100%;height:100%;display:block}'
            '#msg{position:fixed;top:0;left:0;right:0;padding:12px;background:#b00020;color:#fff;'
            'font:16px sans-serif;z-index:9}</style>'
            '<script src="bridge.js"></script></head><body><div id="msg" hidden></div>'
            f'<iframe id="editor" title="draw.io" data-src="{src}"></iframe></body></html>').encode("utf-8")


def person_lang():
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        v = (os.environ.get(var) or "").split(".")[0].replace("-", "_").lower()
        if v:
            if v.startswith("pt_br"):
                return "pt-br"
            return LANGS.get(v.split("_")[0], "en")
    return "en"


class Bridge(http.server.ThreadingHTTPServer):
    """The helper's web server: one diagram, one launch, 127.0.0.1 only, the sockets of one user only (owner: a
    uid, this user's by default). read() -> the diagram's bytes, or (bytes, message) to load a recovered drawing;
    save(bytes, seq) and recover(bytes, seq) -> {"ok", "code", "message"} (seq: the page's mark of that drawing, from
    X-Falken-Seq, or None); events land in self.events and on_event."""
    daemon_threads = True

    def __init__(self, pid, title, root, read, save, recover=None, lang="en", on_event=None, owner=None):
        super().__init__(("127.0.0.1", 0), Handler)
        self.pid, self.title, self.root, self.read, self.save_fn = pid, title, os.path.realpath(root), read, save
        self.recover_fn = recover
        self.boot = secrets.token_urlsafe(32)
        self.session = secrets.token_urlsafe(32)
        self.boot_used = False
        self.lang, self.on_event = lang, on_event
        self.owner = os.getuid() if owner is None else owner
        self.port = self.server_address[1]
        self.origin = f"http://127.0.0.1:{self.port}"
        self.saves, self.refused, self.errors, self.events = 0, 0, 0, []
        self.logged = (set(), set())
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.tcp = TcpTable()

    def url(self):
        """The one-time address the engine is started with."""
        return f"{self.origin}/open/{self.boot}"

    def note_refused(self, why, elsewhere=False):
        """Counts a refusal and logs each distinct one once: REFUSALS_LOGGED of them, those for another site
        (elsewhere: the browser's own background requests) counted apart, so they cannot hide the others."""
        with self.lock:
            self.refused += 1
            seen = self.logged[elsewhere]
            if why in seen or len(seen) > REFUSALS_LOGGED:
                return
            seen.add(why)
            full = len(seen) > REFUSALS_LOGGED
        log("refused: more refusals of this kind are not logged" if full else f"refused ({why})")

    def verify_request(self, request, client_address):
        """Before a slot, a thread or a byte read: a connection of another user is closed at once."""
        if self.owner is not None and peer_uid(client_address, self.port, self.tcp) != self.owner:
            self.note_refused("a connection of another user")
            return False
        return True

    def handle_error(self, request, client_address):
        """One line, not a traceback, for a connection that broke (the other end went away, a timeout)."""
        e = sys.exc_info()[1]
        with self.lock:
            self.errors += 1
            n = self.errors
        if n <= 10:
            log(f"a connection failed: {type(e).__name__}: {str(e)[:120]}")

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            with self.lock:
                self.refused += 1
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "falken-diagrams"
    sys_version = ""
    protocol_version = "HTTP/1.0"
    timeout = SOCKET_TIMEOUT

    def log_message(self, fmt, *args):   # (every page load is no news; refusals and errors are logged apart)
        pass

    def send(self, code, body=b"", ctype="text/plain; charset=utf-8", cache="no-store", headers=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", cache)
        for k, v in headers:
            self.send_header(k, v)
        try:
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except OSError:   # (the other end went away: nothing to tell it)
            self.close_connection = True

    def refuse(self, why, elsewhere=False):
        self.server.note_refused(f"{str(self.command)[:10]}: {why}", elsewhere)
        self.send(403, b"refused")

    def route(self):
        """The path, once the request is known to be the engine's (else None: refused, or answered, here)."""
        s = self.server
        path = self.path
        if "://" in path:   # through the proxy: only this address itself, as if asked directly
            if not path.startswith(s.origin + "/"):
                host = urllib.parse.urlsplit(path).hostname
                self.refuse(f"another site: {str(host)[:80]}", elsewhere=True)
                return None
            path = path[len(s.origin):]
        if self.headers.get("Host") != f"127.0.0.1:{s.port}":
            self.refuse(f"another site: {str(self.headers.get('Host'))[:80]}")
            return None
        path = path.split("?", 1)[0].split("#", 1)[0]
        if path.startswith("/open/") and self.command == "GET":
            given = path[len("/open/"):].encode()
            with s.lock:
                good = not s.boot_used and secrets.compare_digest(given, s.boot.encode())
                if good:
                    s.boot_used = True
            if not good:
                self.refuse("a used or wrong opening address")
                return None
            self.send(303, b"", headers=(("Location", "/"), (
                "Set-Cookie", f"{COOKIE}={s.session}; Path=/; HttpOnly; SameSite=Strict")))
            return None
        cookie = None
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE:
                cookie = v
        if cookie is None or not secrets.compare_digest(cookie.encode(), s.session.encode()):
            self.refuse("no session")
            return None
        return path

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = self.route()
        if path is None:
            return
        s = self.server
        try:
            if path == "/":
                return self.send(200, bridge_html(s.title, s.lang), "text/html; charset=utf-8")
            if path == "/bridge.js":
                return self.send(200, BRIDGE_JS.encode("utf-8"), MIME[".js"])
            if path == "/diagram":
                got = s.read()
                if isinstance(got, tuple):
                    return self.send(200, got[0], "application/xml",
                                     headers=(("X-Falken-Recovered", got[1].encode("ascii", "replace").decode()),))
                return self.send(200, got, "application/xml")
            if path == "/drawio/js/PostConfig.js":
                return self.send(200, POSTCONFIG_JS.encode("utf-8"), MIME[".js"])
            if path.startswith("/drawio/"):
                return self.static(path[len("/drawio/"):])
            return self.send(404, b"not here")
        except Exception as e:  # noqa: BLE001 (told, with its frames in the log, never raised into the server)
            log(f"GET failed: {type(e).__name__}: {e}")
            traceback.print_exc(file=sys.stderr)
            return self.send(500, b"error")

    def static(self, rel):
        s = self.server
        rel = urllib.parse.unquote(rel)
        names = rel.split("/")
        if not rel or "\0" in rel or "\\" in rel or any(n in ("", ".", "..") or n.startswith(".") for n in names):
            return self.refuse("a path outside draw.io's files")
        p = os.path.realpath(os.path.join(s.root, *names))
        if not p.startswith(s.root + os.sep):
            return self.refuse("a link outside draw.io's files")
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        except OSError:
            return self.send(404, b"not found")
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            os.close(fd)
            return self.send(404, b"not found")
        with os.fdopen(fd, "rb") as fh:
            data = fh.read()
        return self.send(200, data, MIME.get(os.path.splitext(p)[1].lower(), "application/octet-stream"),
                         cache="private, max-age=3600")

    def body(self):
        try:
            n = int(self.headers.get("Content-Length") or -1)
        except ValueError:
            n = -1
        if n < 0:
            return None, (411, "no length")
        if n > MAX_BODY:
            return None, (413, "too big")
        return self.rfile.read(n), None

    def do_POST(self):
        path = self.route()
        if path is None:
            return
        s = self.server
        if self.headers.get("Origin") != s.origin:
            return self.refuse("a POST from another origin")
        data, err = self.body()
        if path in ("/save", "/recover"):
            if err:
                msg = ("The diagram is too big to keep (10 MB at most). Nothing was written." if err[0] == 413
                       else "The editor sent no diagram. Nothing was written.")
                log(f"{path[1:]} refused: {err[1]}")
                return self.answer({"ok": False, "code": "TOO_BIG" if err[0] == 413 else "BAD_REQUEST",
                                    "message": msg}, err[0])
            fn = s.save_fn if path == "/save" else s.recover_fn
            if fn is None:
                return self.send(404, b"not here")
            try:
                seq = int(self.headers.get("X-Falken-Seq") or "")
            except ValueError:
                seq = None
            try:
                a = fn(data, seq)
            except Exception as e:  # noqa: BLE001
                log(f"{path[1:]} failed: {type(e).__name__}: {e}")
                traceback.print_exc(file=sys.stderr)
                a = {"ok": False, "code": "CANNOT_WRITE",
                     "message": f"The diagram could not be written ({type(e).__name__}). Nothing changed."}
            if a.get("ok") and path == "/save":
                with s.lock:
                    s.saves += 1
            elif not a.get("ok"):
                log(f"{path[1:]} refused: {a.get('code')}: {a.get('message')}")
            return self.answer(a)
        if path == "/event":
            if err:
                return self.send(err[0], b"refused")
            try:
                ev = json.loads(data.decode("utf-8"))
                name = str(ev.get("event"))[:20]
            except (ValueError, UnicodeDecodeError, AttributeError):
                return self.send(400, b"not JSON")
            if name == "error":
                log("the editor page: " + str(ev.get("message"))[:300])
            s.events.append(name)
            if s.on_event:
                s.on_event(name, ev)
            return self.answer({"ok": True})
        return self.send(404, b"not here")

    def answer(self, obj, code=200):
        self.send(code, json.dumps(obj).encode("utf-8"), "application/json")

    def _refuse_method(self):
        if self.command == "CONNECT":   # (another site over TLS: once per host)
            return self.refuse(f"another site: {self.path.rsplit(':', 1)[0][:80]}", elsewhere=True)
        self.refuse(f"method {str(self.command)[:10]}")

    do_CONNECT = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_TRACE = _refuse_method


# --- The helper ------------------------------------------------------------------------------------

def engine_command(program, app_id, profile):
    """The engine's command line, without the address to show (the caller adds it last): a window named app_id (its
    proxy, the helper, is in the profile: write_profile)."""
    return [program, "--profile", os.path.join(profile, "browser"), "--no-remote", "--new-instance",
            "--name", app_id, "--class", app_id]


def write_profile(profile, port, documents):
    """The browser's throw-away profile and HOME inside profile (all 0700, new), and the file dialog's bookmark to the
    person's documents folder."""
    browser = os.path.join(profile, "browser")
    for d in (browser, os.path.join(browser, "chrome"), os.path.join(profile, "home")):
        os.mkdir(d, 0o700)
    gtk = os.path.join(profile, "config", "gtk-3.0")
    os.makedirs(gtk, mode=0o700, exist_ok=True)
    prefs = dict(PREFS, **{"network.proxy.http_port": port, "network.proxy.ssl_port": port})
    for path, text in ((os.path.join(browser, "user.js"),
                        "".join(f"user_pref({json.dumps(k)}, {json.dumps(v)});\n" for k, v in prefs.items())),
                       (os.path.join(browser, "chrome", "userChrome.css"), USER_CHROME),
                       (os.path.join(gtk, "bookmarks"), pathlib.Path(os.path.abspath(documents)).as_uri() + "\n")):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)


def engine_env(profile, app_id):
    env = {k: v for k, v in os.environ.items() if k in ENGINE_ENV or k.startswith("LC_")}
    env.pop("DBUS_SESSION_BUS_ADDRESS", None)
    env.pop("DBUS_SYSTEM_BUS_ADDRESS", None)
    display = env.get("WAYLAND_DISPLAY")
    if display and not os.path.isabs(display):
        env["WAYLAND_DISPLAY"] = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "", display)
    run = os.path.join(profile, "run")
    os.makedirs(run, mode=0o700, exist_ok=True)
    os.chmod(run, 0o700)
    env["XDG_RUNTIME_DIR"] = run
    env.update(XDG_DATA_HOME=os.path.join(profile, "data"), XDG_CACHE_HOME=os.path.join(profile, "cache"),
               XDG_CONFIG_HOME=os.path.join(profile, "config"))
    # HOME: nothing of the person's ~/.mozilla is read, nothing is written there. The remoting name is the
    # window's app id on Wayland, never the person's browser's.
    env.update(BROWSER_SET_ENV, HOME=os.path.join(profile, "home"), MOZ_APP_REMOTINGNAME=app_id)
    return env


def reaper(engine_pid):
    """A small process apart, not confined, that ends the engine when the helper ends (its pipe closes), whatever
    way the helper ends: the confined helper may not signal a process outside its domain. Returns the write end
    of its pipe, to keep open."""
    pidfd = os.pidfd_open(engine_pid)
    r, w = os.pipe()
    child = os.fork()
    if child == 0:
        try:
            os.close(w)
            top = os.sysconf("SC_OPEN_MAX")
            lo, hi = sorted((r, pidfd))
            os.closerange(3, lo)
            os.closerange(lo + 1, hi)
            os.closerange(hi + 1, max(top, hi + 1))
            while os.read(r, 1):
                pass
            try:
                signal.pidfd_send_signal(pidfd, signal.SIGTERM)
                for _ in range(50):
                    time.sleep(0.1)
                    try:
                        signal.pidfd_send_signal(pidfd, 0)
                    except ProcessLookupError:
                        break
                else:
                    signal.pidfd_send_signal(pidfd, signal.SIGKILL)
            except OSError:
                pass
        finally:
            os._exit(0)
    os.close(r)
    os.close(pidfd)
    return w


class Work:
    """What the helper does for the page with the diagram pid: read, save, recover and exit, one at a time. "saved"
    is the page's mark of the newest drawing saved (or closed for good): a recovery the page sent before it and that
    arrives late is not kept. put(**state) records the state (st, under st_lock)."""

    def __init__(self, D, pid, put, st, st_lock):
        self.D, self.pid, self.put, self.st, self.st_lock = D, pid, put, st, st_lock
        self.lock = threading.Lock()
        self.saved = -1

    @staticmethod
    def answer(r):
        return {"ok": r.ok, "code": r.code, "message": r.say if r.ok else r.hint}

    def read(self):
        """The diagram, or the latest unsaved drawing kept for it (also after the page is loaded again)."""
        D = self.D
        rec = D.recovery_of(self.pid)
        if rec:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(rec[1]["time"]))
            return rec[0], (f"These are the changes made by hand on {when} that were not saved (the window was "
                            "closed or the page loaded again). Save keeps them; Exit and discard them drops them.")
        return D.read_bytes(D.path_of(self.pid))

    def save(self, data, seq=None):
        with self.lock:
            r = self.D.save_by_hand(self.pid, data)
            if r.ok:
                self.saved = max(self.saved, seq if isinstance(seq, int) else float("inf"))
                self.D.drop_recovery(self.pid)
                with self.st_lock:
                    self.st["saves"] = int(self.st.get("saves") or 0) + 1
                self.put(rev=r.data.get("rev"), saved_at=time.time(), recovery=False)
            return self.answer(r)

    def recover(self, data, seq=None):
        with self.lock:
            if not isinstance(seq, int) or seq <= self.saved:
                return {"ok": True, "code": "OLD", "message": "Saved already; not kept."}
            r = self.D.keep_recovery(self.pid, data)
            if r.ok and not self.st.get("recovery"):
                self.put(recovery=True)
            return self.answer(r)

    def exit(self):
        """draw.io's Exit: saved, or the person chose to discard their changes: nothing is kept to recover."""
        with self.lock:
            self.saved = float("inf")
            self.D.drop_recovery(self.pid)
            self.put(recovery=False)


def run(pid, lib):
    sys.path.insert(0, lib)
    sys.path.insert(0, HERE)
    import diagrams_app as D
    from falken import host

    lock = os.open(os.path.join(folder(), "editor.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        log("another editor is open")
        return BUSY
    for old in os.listdir(folder()):   # a profile a launch before left (killed): nobody uses it now
        if old.startswith("profile-"):
            shutil.rmtree(os.path.join(folder(), old), ignore_errors=True)
    st = {"id": pid, "helper": os.getpid(), "phase": "starting", "started": time.time(), "saves": 0}
    st_lock = threading.Lock()

    def put(**kw):
        with st_lock:
            st.update(kw)
            write_state(st)
    put()

    def fail(why):
        log(why)
        put(phase="failed", error=why, ended=time.time())
        return 1

    if not D.valid_id(pid) or not D.regular(D.path_of(pid)):
        return fail("the diagram is not a file of Documents")
    try:
        title = D.Opened({"id": pid, "path": D.path_of(pid)}).title or pid
    except Exception as e:  # noqa: BLE001
        return fail(f"the diagram cannot be read as a draw.io diagram ({e})")
    why = installed()
    if why:
        return fail(why)

    work = Work(D, pid, put, st, st_lock)
    read, save, recover = work.read, work.save, work.recover

    done = threading.Event()

    def on_event(name, ev):
        if name == "ready" and st["phase"] == "starting":
            put(phase="open")
        elif name == "exit":
            work.exit()
            done.set()

    srv = Bridge(pid, title, drawio_dir(), read, save, recover, lang=person_lang(), on_event=on_event)
    profile = os.path.join(folder(), "profile-" + secrets.token_hex(6))
    os.mkdir(profile, 0o700)
    for sub in ("data", "cache", "config"):
        os.mkdir(os.path.join(profile, sub), 0o700)
    app_id = f"{APP_ID}.e{secrets.token_hex(4)}"
    program = engine()
    sway, before, ws = Sway(), None, None

    def not_started(why):
        sway.back(before, ws)
        shutil.rmtree(profile, ignore_errors=True)
        return fail(f"the browser engine did not start ({why})")
    if program is None:   # (changed since installed() looked)
        shutil.rmtree(profile, ignore_errors=True)
        return fail(NO_BROWSER)
    try:
        write_profile(profile, srv.port, D.documents_dir())
    except OSError as e:
        return not_started(e)
    before, ws = sway.to_free_workspace()
    err = host.error_pipe("diagrams-engine")
    port = srv.port

    def child():
        ctypes.CDLL(None).prctl(1, signal.SIGTERM, 0, 0, 0)   # PR_SET_PDEATHSIG
        # (when memory runs out, a web engine goes before the session: 800, as the browser's tab on show, inherited
        # by the browser's processes; the editor keeps what was saved and offers the rest back. OSYR's osyr/memorder.py)
        try:
            with open("/proc/self/oom_score_adj", "w") as fh:
                fh.write(str(ENGINE_OOM_ADJ))
        except OSError:
            pass
        if not confine_engine(port):   # (never outside the domain: its proxy setting alone would not hold it)
            raise OSError("no Landlock domain")

    try:
        proc = subprocess.Popen([*engine_command(program, app_id, profile), srv.url()],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL if err is None else err,
                                env=engine_env(profile, app_id), preexec_fn=child, cwd=profile)
    except (OSError, subprocess.SubprocessError) as e:
        return not_started(e)
    finally:
        if err is not None:
            os.close(err)
    keep_alive = reaper(proc.pid)
    place_engine()   # (before confine: under it nothing in /proc can be written)
    for k in ("SWAYSOCK", "I3SOCK", "DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY"):
        os.environ.pop(k, None)
    put(app_id=app_id, engine=proc.pid, workspace=ws, engine_net_confined=landlock_abi() >= 4)
    time.localtime()   # (the time zone, read before the files are closed to this process)
    docs = os.path.realpath(D.documents_dir())
    stdlib = os.path.dirname(os.__file__)
    try:
        abi = confine([d for d in ("/usr", "/lib", "/lib64", "/etc/localtime", stdlib, sys.prefix,
                                   os.path.realpath(drawio_dir()), HERE, lib)
                       if os.path.exists(d)], [docs, folder()])
    except OSError as e:
        log(f"Landlock refused ({e}): the helper is not confined (it still listens on 127.0.0.1 only)")
        abi = 0
    unix = no_new_unix_sockets()   # (after the one sway connection it keeps)
    put(landlock=abi, unix_blocked=unix)
    signal.signal(signal.SIGTERM, lambda *_: done.set())   # (ended from outside: closed as the window is)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    while proc.poll() is None and not done.is_set():
        done.wait(0.25)
    srv.shutdown()
    if st["phase"] == "starting":
        put(error=f"the editor closed before it showed the diagram (engine exit status {proc.poll()})")
        log(st["error"])
    put(phase="closed", ended=time.time(), recovery=D.recovery_of(pid) is not None)
    sway.back(before, ws)
    os.close(keep_alive)   # the reaper ends the engine, if it still runs
    try:
        proc.wait(timeout=8)
        shutil.rmtree(profile, ignore_errors=True)
    except subprocess.TimeoutExpired:
        pass   # (the next launch takes it away)
    log(f"closed: {srv.saves} save(s), {srv.refused} request(s) refused")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="the Diagrams editor's helper (started by diagrams.edit)")
    p.add_argument("--diagram", required=True)
    p.add_argument("--lib", required=True, help="the folder of the Falken library (falken/)")
    a = p.parse_args(argv)
    try:
        return run(a.diagram, a.lib)
    except Exception as e:  # noqa: BLE001 (logged with its frames; the state says failed)
        log(f"stopped: {type(e).__name__}: {e}")
        traceback.print_exc(file=sys.stderr)
        try:
            st = read_state()
            if st.get("helper") == os.getpid():
                st.update(phase="failed", error=f"the editor's helper stopped ({type(e).__name__})", ended=time.time())
                write_state(st)
        except Exception:  # noqa: BLE001
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
