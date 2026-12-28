"""osyr-vault: the vault's own process, alive only while the vault is unlocked (docs/PASSWORDS-PLAN.md, 1 and 2).

`osyr passwords unlock`, typed by the person in a terminal, opens the vault with the master password and starts
this process with the file key on a pipe. It keeps that key (16 bytes, in a bytearray) and nothing else: every
request reads the vault file again. It ends, zeroing the key, when:
- nobody used it for LOCK_MINUTES (10 by default; LOCK_MINUTES= in ~/.config/osyr/passwords.conf, 1 to 240),
- the screen locks (a swaylock of this user's is running: looked at every second),
- it is told to (`osyr passwords lock`, SIGTERM, SIGHUP, SIGINT: the laptop going to sleep sends one).

Its memory is not dumpable (no core file, no ptrace or /proc/PID/mem for the user's other programs; secure.py).

It listens on $XDG_RUNTIME_DIR/osyr/passwords/vault.sock (a folder of 0700; zones.py keeps the assistant's shell
out of $XDG_RUNTIME_DIR/osyr) and answers only this user's programs (SO_PEERCRED), one JSON line each:

    {"op": "status"}                                      unlocked, entries, seconds before it locks
    {"op": "list", "words": "..."}                        [{id, site, origin, user}]: never a password
    {"op": "add", "site", "user", "password", "notes", "url"}
    {"op": "generate", "site", "user", "url", "length", "symbols"}   a new entry; the password is not answered
    {"op": "delete", "id"}
    {"op": "import", "entries": [...]}
    {"op": "fill", "tab": "t1"}                           autofill in the browser's tab, after the person's key
    {"op": "lock"}
    {"op": "certificate-add", "certificate", "chain", "key"}   a personal certificate (osyr passwords certificate
                                                          import, which read the .p12); answers its public facts
    {"op": "certificates"}                                [{id, name, serial_number, issuer, dates, state}]: no key
    {"op": "certificate-remove", "id"}
    {"op": "certificate", "host", "port", "page"}         only from the browser's certificate helper (below)
    {"op": "certificate-tokens"}                          only from OSYR Browser: the certificates, public parts
    {"op": "certificate-sign", "id", "how", "digest"}     only from OSYR Browser: a signature made here (below)

No answer ever carries a password, a one-time code, a note or a card number. Only `fill` sends a password
anywhere: to the page's own web extension, through the browser's link, after the person pressed the key shown in
a window of their own (prompt.py), and only into a page whose origin is exactly the entry's.

The one answer that carries a secret is `certificate` (docs/PASSWORDS-PLAN.md, section 6): a site asked the
browser for the person's certificate (TLS client authentication), the browser's engine (cog, OSYR's patch) started
the certificate helper (osyr-vault-cert), and the helper asks here. It is answered only when the process asking is
the system's Python whose parent is the engine of one of the browser's tabs (its pid and start time in tabs.json,
its program cog), and only after the person pressed the key shown in the vault's window, which names the site that
asks; it answers the certificate and its key as PEM, which the helper hands to that engine, and nothing else.

OSYR Browser never gets the key (docs/FIREFOX-MAIN-PLAN.md, stage 4b): its PKCS#11 module
(package/osyr-vault-pkcs11) asks for the public parts and for signatures, which are made here. Both are answered only
when the process asking (SO_PEERCRED) is the person's OSYR Browser, its main process, by the browser link's own rule
(browser_link.browser_process). Before the first signature with a certificate the person presses a letter in the
vault's window; that yes is kept in this process's memory until the vault locks, that browser process ends or 8 hours
pass, and a no holds for 60 seconds. At most 30 signatures a minute. Neither request keeps the vault unlocked: only
the person's own key in the window counts as use.
"""
import base64
import collections
import errno
import hmac
import select
import json
import os
import re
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

from . import ossl, secure, vault

LOCK_MINUTES = 10
LOCK_MINUTES_MAX = 240
LINE_MAX = 8 << 20        # bytes of a request (an import of thousands of entries)
PROMPT_WAIT = 60          # seconds the person has to press the key
PAGE_WAIT = 5             # seconds for the page's answer
DEPTH = 8                 # parents walked up from the prompt's process to the window it was started in
KEYS = "ACDEFGHJKLMPRTUVWXZ"   # the letters a prompt asks for (not Y, N, Q, S, O, I, B: easy to press by habit)
EVENTS = {"start", "lock", "fill", "fill_refused", "prompt_failed", "certificate", "certificate_refused",
          "certificate_allowed", "certificate_signed"}
LOG_MAX = 64 * 1024

# The browser's certificate (certificate-tokens, certificate-sign)
TOKENS_MAX = 16           # certificates the module shows (its CERTS_MAX)
YES_LIFE = 8 * 3600       # seconds a yes for a certificate lasts at most
NO_LIFE = 60              # seconds a no holds
SIGN_RATE, SIGN_WINDOW = 30, 60.0   # signatures taken in any SIGN_WINDOW seconds
SIGN_HOWS = {"rsa-pkcs1": "rsa", "rsa-pss": "rsa", "ecdsa": "ec"}
TAB_WAIT = 2              # seconds the link is given to name the tab in front (only a hint in the window)
# A certificate-sign is answered within this, whatever it waits for (the module waits a little longer): the
# browser's network thread stands still meanwhile
CERT_ANSWER = PROMPT_WAIT + 10
ASK_LEAST = 5             # seconds a window is worth opening for
HELLO_WAIT = 10.0         # seconds from the connection for certificate-hello and its request to have arrived
LINE_WAIT = PROMPT_WAIT + 30   # seconds for the line of any other request
HELLO_START = b'{"op": "certificate-'
CONNECTIONS_MAX = 32      # open at once; one more is closed at once
CERT_OPS = ("certificate-tokens", "certificate-sign")
# The module's limits (package/osyr-vault-pkcs11): what is over one is not shown
MODULE_LIMITS = {"certificate": 8192, "subject": 1024, "issuer": 1024, "serial": 64, "modulus": 1024, "exponent": 8,
                 "ec_params": 32, "ec_point": 200}
MODULE_LABEL = 199        # bytes of a label
MODULE_CHAIN, MODULE_CHAINS = 10, 64    # authorities of one certificate, and in all
MODULE_TOTAL = 480 * 1024               # bytes of all of them together


def lasting():
    """Seconds since boot, the time asleep counted too."""
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def runtime():
    base = os.environ.get("XDG_RUNTIME_DIR")
    if not base:
        raise vault.VaultError("NO_SESSION", "Run it from the graphical session.")
    d = os.path.join(base, "osyr", "passwords")
    for p in (os.path.dirname(d), d):
        try:
            os.mkdir(p, 0o700)
        except FileExistsError:
            pass
        st = os.lstat(p)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
            raise vault.VaultError("UNSAFE_RUNTIME", f"{p} is not a private folder of this user.")
    return d


def socket_path():
    return os.path.join(runtime(), "vault.sock")


def prompt_marker():
    """There while a prompt of the vault is on the screen: `osyr app type` types nothing then (drive.py)."""
    return os.path.join(runtime(), "prompt.up")


def marker_hold(up, holder=None):
    """prompt.up is there while ANY window of the vault's kind is up (the vault's fill and certificate windows, the
    chat's send question): each window holds it with a file of its own, prompt.up.<random>, and the last one to close
    takes prompt.up away. Under a lock, so that a window coming up while another closes keeps it. Returns the holder's
    path (up) or None."""
    import fcntl
    d = runtime()
    fd = os.open(os.path.join(d, "prompt.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if up:
            holder = os.path.join(d, f"prompt.up.{secrets.token_hex(6)}")
            for p in (holder, prompt_marker()):
                with open(p, "w") as fh:
                    fh.write(str(os.getpid()))
            return holder
        if holder:
            try:
                os.unlink(holder)
            except OSError:
                pass
        if not any(n.startswith("prompt.up.") and alive_holder(os.path.join(d, n)) for n in os.listdir(d)):
            try:
                os.unlink(prompt_marker())
            except OSError:
                pass
        return None
    finally:
        os.close(fd)


def alive_holder(path):
    """A holder whose process still runs (a holder left by a process that was killed does not keep the marker)."""
    try:
        with open(path) as fh:
            pid = int(fh.read().strip())
    except (OSError, ValueError):
        return False
    if start_time(pid) is None:
        try:
            os.unlink(path)
        except OSError:
            pass
        return False
    return True


def lock_minutes():
    test = os.environ.get("OSYR_TEST_PASSWORDS_LOCK_SECONDS")  # (tests only: a lock after a few seconds)
    if test:
        return max(1, int(test)) / 60
    conf = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "osyr",
                        "passwords.conf")
    try:
        with open(conf, encoding="utf-8") as fh:
            for line in fh:
                k, _, v = line.split("#", 1)[0].partition("=")
                if k.strip() == "LOCK_MINUTES":
                    n = int(v.strip().strip('"\''))
                    return max(1, min(n, LOCK_MINUTES_MAX))
    except (OSError, ValueError):
        pass
    return LOCK_MINUTES


def log_path():
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return os.path.join(base, "osyr", "passwords.log")


def note(event, why=None, at=None, facts=None):
    """One line in passwords.log: fixed words only (an event, a reason code and, for a refusal, which check refused:
    at, a short word of ours), never a site, a user or a password. A problem report never sends this file (osyr-diag
    NEVER_SENT_LOGS); only its counts. Never fails."""
    if event not in EVENTS:
        return
    try:
        p = log_path()
        os.makedirs(os.path.dirname(p), mode=0o700, exist_ok=True)
        try:
            if os.lstat(p).st_size > LOG_MAX:
                os.replace(p, p + ".old")
        except FileNotFoundError:
            pass
        entry = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event}
        if why and why.replace("_", "").isalnum():
            entry["why"] = why[:40]
        if at and at.replace("_", "").isalnum():
            entry["at"] = at[:40]
        for name, value in (facts or {}).items():   # (a certificate's id, the way it signed, a count)
            if isinstance(value, int) or isinstance(value, str) and value.replace("_", "").isalnum():
                entry[name] = value if isinstance(value, int) else value[:40]
        fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "a") as fh:
            fh.write(json.dumps(entry) + "\n")
    except Exception:
        pass


def peer(sock):
    pid, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
    return pid, uid


def parent(pid):
    try:
        with open(f"/proc/{int(pid)}/stat") as fh:
            return int(fh.read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def start_time(pid):
    """When a process started (clock ticks since boot), or None: with its number, it names one process."""
    try:
        with open(f"/proc/{int(pid)}/stat") as fh:
            return int(fh.read().rsplit(")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def descends(pid, ancestor):
    for _ in range(DEPTH):
        if pid == ancestor:
            return True
        pid = parent(pid)
        if not pid or pid <= 1:
            return False
    return False


def screen_locked(uid=None):
    """A swaylock of this user's is running."""
    uid = os.getuid() if uid is None else uid
    try:
        names = os.listdir("/proc")
    except OSError:
        return False
    for n in names:
        if not n.isdigit():
            continue
        try:
            if os.stat(f"/proc/{n}").st_uid != uid:
                continue
            with open(f"/proc/{n}/comm") as fh:
                if fh.read().strip() == "swaylock":
                    return True
        except OSError:
            continue
    return False


# The codes a page's extension may give back (anything else a page says is not passed on: a page could put words in
# it that would reach the assistant)
PAGE_CODES = {"NO_LOGIN_FORM", "NOT_MAIN_FRAME", "STALE_TICKET", "ORIGIN_CHANGED", "PAGE_CHANGED", "PAGE_ERROR",
              "PAGE_NOT_READY", "PAGE_GONE", "BAD_REQUEST"}


def page_code(code, default):
    return code if code in PAGE_CODES else default


LINK_NOT_OURS = ("The program at the browser's end is not OSYR's own browser link: the vault sent it nothing and "
                 "nothing was filled.")


class Refused(Exception):
    """A refusal: its code and hint (what the caller is told), and at, which check refused (a short word of ours, only
    for passwords.log: two refusals with the same code can then be told apart)."""
    def __init__(self, code, hint=None, data=None, at=None):
        super().__init__(code)
        self.code, self.hint, self.data, self.at = code, hint, data or {}, at


# --- The browser, through Falken's browser link ---------------------------------------------------------------

LINK_PROGRAM = "/usr/lib/falken/apps/browser/browser_link.py"


def link_program():
    # (tests only: the tree's copy of the link)
    return os.environ.get("OSYR_TEST_PASSWORDS_LINK") or LINK_PROGRAM


class Browser:
    """The Falken browser's link (apps/browser/browser_link.py): its control socket, in the application's private
    folder $XDG_RUNTIME_DIR/falken/browser, which no page's sandbox sees. Nothing is sent to it unless it is this
    user's and is the link program as the browser application starts it (link_ok)."""

    def __init__(self):
        base = os.environ.get("XDG_RUNTIME_DIR") or ""
        self.dir = os.path.join(base, "falken", "browser")
        self.sent = False

    def private(self):
        for d in (os.path.dirname(self.dir), self.dir):
            try:
                st = os.lstat(d)
            except OSError:
                return False
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) & 0o077:
                return False
        return True

    def tabs(self):
        if not self.private():
            raise Refused("NO_BROWSER", "The browser is not open.", at="cog_no_folder")
        try:
            with open(os.path.join(self.dir, "tabs.json"), encoding="utf-8") as fh:
                st = json.load(fh)
        except (OSError, ValueError):
            raise Refused("NO_BROWSER", "The browser is not open.", at="cog_no_tabs")
        if not isinstance(st, dict):
            raise Refused("NO_BROWSER", "The browser is not open.", at="cog_bad_tabs")
        ids = [t.get("id") for t in st.get("tabs") or [] if isinstance(t, dict) and isinstance(t.get("id"), str)]
        return ids, st.get("current")

    def tab_engines(self):
        """[(tab, pid, start)] of the tabs' engines (cog), as the browser application wrote them in tabs.json."""
        try:
            with open(os.path.join(self.dir, "tabs.json"), encoding="utf-8") as fh:
                st = json.load(fh)
        except (OSError, ValueError):
            return []
        if not self.private() or not isinstance(st, dict):
            return []
        out = []
        for t in st.get("tabs") or []:
            if isinstance(t, dict) and isinstance(t.get("id"), str) and isinstance(t.get("pid"), int) \
                    and not isinstance(t.get("pid"), bool) and isinstance(t.get("start"), int):
                out.append((t["id"], t["pid"], t["start"]))
        return out

    def link_ok(self, pid):
        """The process at the other end is the link: the system's Python (/proc/PID/exe), started exactly as the
        browser application starts it (python3 -I -B <the link's file>, which the system owns), and the one that
        wrote link.pid. (Its parent is not checked: the application that starts it ends after each call, and the
        link is then a child of the session's service manager.) Limits in docs/PASSWORDS-PLAN.md: a program of
        the person's own can still start the real link itself, or stand in front of the folder before it."""
        try:
            exe = os.path.realpath(f"/proc/{pid}/exe")
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                argv = [a.decode("utf-8", "replace") for a in fh.read().split(b"\0")[:-1]]
            with open(os.path.join(self.dir, "link.pid")) as fh:
                wrote = int(fh.read().strip() or 0)
        except (OSError, ValueError):
            return False
        pythons = {os.path.realpath(p) for p in ("/usr/bin/python3", sys.executable) if p}
        return exe in pythons and argv[1:4] == ["-I", "-B", link_program()] and wrote == pid

    def request(self, req, timeout=PAGE_WAIT):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout + 2)
        try:
            path = os.path.join(self.dir, "control.sock")
            st = os.lstat(path)
            if not stat.S_ISSOCK(st.st_mode) or st.st_uid != os.getuid():
                raise Refused("NO_BROWSER", "The browser is not open.", at="link_bad_socket")
            s.connect(path)
            pid, uid = peer(s)
            if uid != os.getuid() or not self.link_ok(pid):
                # (a security refusal, with a code of its own: never "the browser is not open", never "press the key
                # again", docs/PASSWORDS-PLAN.md)
                raise Refused("LINK_NOT_OURS", LINK_NOT_OURS, at="link_not_ours")
            # (a bytearray, zeroed once sent: an autofill carries the password, docs/OTHER-BROWSER-PHASE-B.md 11.4)
            line = bytearray(json.dumps(req, ensure_ascii=False).encode("utf-8") + b"\n")
            try:
                s.sendall(line)
                self.sent = True   # (from here on, the request may have done its work: ask_code)
            finally:
                line[:] = bytes(len(line))
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf += chunk
                if len(buf) > (1 << 20):
                    raise Refused("PAGE_NOT_ANSWERING", "The page gave too long an answer.")
        except OSError:
            # (no control.sock: the link does not run; it starts with cog's first tab, the assistant's use of
            # Firefox, or the vault itself for a Firefox window in front, browser_in_front)
            raise Refused("NO_BROWSER", "The browser is not open.", at="no_link")
        finally:
            s.close()
        try:
            out = json.loads(buf.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise Refused("PAGE_NOT_ANSWERING", "The page's answer could not be read.")
        return out if isinstance(out, dict) else {}

    def ask(self, page, req, timeout=PAGE_WAIT):
        out = self.request({"op": "ask", "page": page, "req": req, "timeout": timeout}, timeout)
        if not out.get("ok") or not isinstance(out.get("answer"), dict):
            raise Refused("PAGE_NOT_ANSWERING", "The page does not answer: it may still be loading.")
        return out["answer"]

    def ask_code(self, page, req, timeout=PAGE_WAIT):
        """(the page's answer, None) or (None, the refusal's code): the link's own code for a Firefox page
        ({"code"}), PAGE_GONE for a page the link no longer has, else PAGE_NOT_ANSWERING. Nothing of the request is in
        what comes back."""
        self.sent = False
        try:
            out = self.request({"op": "ask", "page": page, "req": req, "timeout": timeout}, timeout)
        except Refused as e:
            return None, ("LINK_LOST" if self.sent else e.code)
        if out.get("ok") and isinstance(out.get("answer"), dict):
            return out["answer"], None
        code = out.get("code")
        if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z_]{0,39}", code):
            return None, code
        if "the page is gone" in str(out.get("error") or ""):
            return None, "PAGE_GONE"
        return None, "PAGE_NOT_ANSWERING"

    def pages(self, tab):
        out = self.request({"op": "pages", "tab": tab})
        return [str(p) for p in out.get("pages") or [] if isinstance(p, str)]

    def start_link(self):
        """Starts the browser's link as the browser application starts it (python3 -I -B <the link's file>, in the
        background): the vault then checks it as always (link_ok). For a Firefox window in front with no link running
        (the assistant not used since login, docs/OTHER-BROWSER-PHASE-B.md 11.1)."""
        try:
            proc = subprocess.Popen([sys.executable, "-I", "-B", link_program()], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                                    close_fds=True)
        except OSError:
            return False
        threading.Thread(target=proc.wait, daemon=True).start()   # (reaped when it ends)
        return True

    def firefox_wait(self, start):
        """The link's Firefox tab list once Firefox's host is connected, waiting up to HOST_WAIT seconds (after
        starting the link when start); the last answer otherwise ({"ok": false, "error": "NO_LINK"} with no link)."""
        if start and not self.start_link():
            return {"ok": False, "error": "NO_LINK"}
        deadline = time.monotonic() + HOST_WAIT + (LINK_START_WAIT if start else 0)
        while True:
            try:
                out = self.request(FX_LIST, timeout=FX_LIST["timeout"] + 4)
            except Refused as e:
                if e.code == "LINK_NOT_OURS":
                    raise
                out = {"ok": False, "error": "NO_LINK"}
            if out.get("error") not in ("HOST_GONE", "NO_LINK") or time.monotonic() >= deadline:
                return out
            time.sleep(0.25)

    def page_on_show(self, tab):
        out = self.request({"op": "pages", "tab": tab})
        found = []
        for p in out.get("pages") or []:
            try:
                h = self.ask(str(p), {"op": "hello"}, timeout=1.5)
            except Refused:
                continue
            if h.get("ok"):
                found.append((str(p), h))
        if not found:
            raise Refused("PAGE_NOT_READY", "The page is not ready yet.")
        found.sort(key=lambda ph: (not ph[1].get("hidden"), ph[1].get("stamp") or 0), reverse=True)
        return found[0][0]


# The notices of a fill refused for the other browser (code OTHER_BROWSER; passwords/cli.py shows the hint after the
# person's key): docs/OTHER-BROWSER-PHASE-B.md 11.7
OTHER_BROWSER_UNSURE = ("Nothing was filled: the vault cannot tell which browser you are looking at. Click in the "
                        "browser's window and press the key again.")
OTHER_BROWSER_OFF = ("Nothing was filled: the vault fills in OSYR Browser only while the assistant's use "
                     "of Firefox is on; turning it on also lets the assistant read and act in Firefox's pages when you "
                     "ask it. To turn it on, run in a terminal: osyr browser engine firefox on (to turn it off: osyr "
                     "browser engine firefox off). To copy the password instead: osyr passwords copy NAME.")
OTHER_BROWSER_NOT_LINKED = ("Nothing was filled: Firefox is not connected to OSYR yet. Wait a moment and press the key "
                            "again.")
OTHER_BROWSER_NO_PAGE = ("Nothing was filled: the Firefox window in front is a private window or shows no page. The "
                         "vault never fills a private window.")
OTHER_BROWSER_NOTICES = (OTHER_BROWSER_UNSURE, OTHER_BROWSER_OFF, OTHER_BROWSER_NOT_LINKED, OTHER_BROWSER_NO_PAGE)
OTHER_BROWSER_HINT = OTHER_BROWSER_UNSURE   # (the name earlier versions used)


# The other browser's window as sway names it: OSYR's launcher's (--name/--class), and Firefox's own names
FIREFOX_APP_IDS = {"osyr-browser", "osyr-other-browser", "firefox", "firefox-esr", "org.mozilla.firefox"}
FIREFOX_APP_ID = "osyr-browser"   # (the launcher's: the one the link and the application follow)
COG_APP = re.compile(r"falken-browser\.(t[1-9][0-9]{0,8})")   # (a cog tab's window: browser_app.tab_of)
FX_TAB = re.compile(r"f(0|[1-9][0-9]{0,9})")
FX_LIST = {"op": "firefox", "tabs": "list", "timeout": 3}
HOST_WAIT = 5      # seconds Firefox's host is given to connect to a link the vault found without one
LINK_START_WAIT = 3


def sway_tree():
    """sway's tree (a dict), or None (no sway, no answer)."""
    if not os.environ.get("SWAYSOCK"):
        return None
    try:
        p = subprocess.run(["swaymsg", "-t", "get_tree", "-r"], capture_output=True, timeout=3)
        tree = json.loads(p.stdout or b"{}")
    except (OSError, subprocess.TimeoutExpired, ValueError, RecursionError):
        return None
    return tree if isinstance(tree, dict) else None


def sway_nodes(n):
    return [c for c in (n.get("nodes") or []) + (n.get("floating_nodes") or []) if isinstance(c, dict)]


def focused_window(tree=False):
    """(app_id or X11 class, pid) of the window sway has in front now, or (None, None). tree: sway's tree, or False to
    ask sway now."""
    tree = sway_tree() if tree is False else tree
    todo, seen = [tree], 0
    while todo and seen < 10000:
        n = todo.pop()
        seen += 1
        if not isinstance(n, dict):
            continue
        if n.get("focused") is True and n.get("type") in ("con", "floating_con"):
            app = n.get("app_id") or (n.get("window_properties") or {}).get("class")
            pid = n.get("pid")
            return (app if isinstance(app, str) else None,
                    pid if isinstance(pid, int) and not isinstance(pid, bool) else None)
        todo.extend(sway_nodes(n))
    return None, None


VAULT_APP_ID = "falken-passwords"   # (the vault's own windows: Super+P's unlock --fill, ask_person, the certificate's)


def focus_order(tree, depth=0):
    """sway's windows (con, floating_con with an app id or a class) in its focus order, the one focused last first:
    each container's "focus" list names its children from the most recently focused."""
    if not isinstance(tree, dict) or depth > 64 or tree.get("name") in ("__i3", "__i3_scratch"):
        return
    if tree.get("type") in ("con", "floating_con") and (tree.get("app_id") or tree.get("window_properties")):
        yield tree
    kids = {c.get("id"): c for c in sway_nodes(tree)}
    order = [kids[i] for i in tree.get("focus") or [] if i in kids]
    order += [c for c in kids.values() if not any(c is o for o in order)]
    for c in order:
        yield from focus_order(c, depth + 1)


def window_of(n):
    app = n.get("app_id") or (n.get("window_properties") or {}).get("class")
    pid = n.get("pid")
    return (app if isinstance(app, str) else None, pid if isinstance(pid, int) and not isinstance(pid, bool) else None)


PROMPTS = set()   # the pids of the vault's own windows this process has open (ask_person)


def vault_window_ours(pid):
    """The window with the vault's app id is really the vault's: any program can claim that app id, so its process
    must be this vault's own, either the window that started this process (Super+P with the vault locked: the
    terminal of `osyr passwords unlock --fill`, which started the vault, is still its parent's parent while the fill
    runs) or a window this process opened itself (PROMPTS, or one under it)."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return False
    if descends(os.getpid(), pid):
        return True
    return any(descends(pid, p) for p in list(PROMPTS))


def workspace_of(tree, node):
    """The workspace in sway's tree that holds node, or None."""
    todo, seen = [(tree, None)], 0
    while todo and seen < 10000:
        n, ws = todo.pop()
        seen += 1
        if not isinstance(n, dict):
            continue
        if n.get("type") == "workspace":
            ws = n
        if n is node:
            return ws
        todo.extend((c, ws) for c in sway_nodes(n))
    return None


def focused_node(tree):
    todo, seen = [tree], 0
    while todo and seen < 10000:
        n = todo.pop()
        seen += 1
        if not isinstance(n, dict):
            continue
        if n.get("focused") is True and n.get("type") in ("con", "floating_con"):
            return n
        todo.extend(sway_nodes(n))
    return None


def front_for_fill(tree):
    """(app, pid, under_vault) of the window a fill is for: the one in front, or, when the vault's own window is in
    front (Super+P with the vault locked: the master password is typed in it and the fill follows at once, the owner's
    laptop 22 Dec 2026), the window sway had focused just before it (the page the person pressed the key on), looked
    for only in the vault window's own workspace (a window not on show is never the one), and only when that window
    is really the vault's (vault_window_ours). Nothing else in front changes: the chat, a terminal, any other window
    is taken as it is."""
    app, pid = focused_window(tree)
    if app != VAULT_APP_ID or not vault_window_ours(pid):
        return app, pid, False
    ws = workspace_of(tree, focused_node(tree))
    if ws is None:
        return app, pid, False
    for n in focus_order(ws):
        if n.get("focused") is True:
            continue
        a, p = window_of(n)
        if a and a != VAULT_APP_ID:
            return a, p, True
    return app, pid, False


def firefox_window_open(tree):
    """A window with one of Firefox's app ids anywhere in sway's tree (which program drew it is not checked: this only
    chooses the words of a refusal)."""
    return any(window_of(n)[0] in FIREFOX_APP_IDS for n in focus_order(tree))


def focused_app_id():
    """The app_id (or X11 class) of the window sway has in front now, or None (no sway, no answer)."""
    return focused_window()[0]


def sway_last_browser(tree, ff_pid):
    """Which browser's window sway's focus order names first: "firefox" (the launcher's app id and the connected host's
    Firefox pid), "cog" (a cog tab's window whose pid is that tab's engine in tabs.json), or None. The browser
    application's own rule (browser_app.sway_last), for a link that has seen no focus event yet. Its limit: sway
    orders focus by container."""
    if not isinstance(tree, dict):
        return None
    engines = {tab: pid for tab, pid, start in Browser().tab_engines() if start_time(pid) == start}

    def kind(n):
        pid = n.get("pid")
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
            return None
        m = COG_APP.fullmatch(str(n.get("app_id") or ""))
        if m and engines.get(m.group(1)) == pid:
            return "cog"
        if n.get("app_id") == FIREFOX_APP_ID and isinstance(ff_pid, int) and pid == ff_pid:
            return "firefox"
        return None

    def last(n, depth=0):
        if n.get("name") in ("__i3", "__i3_scratch") or depth > 64:
            return None
        k = kind(n)
        if k:
            return k
        kids = {c.get("id"): c for c in sway_nodes(n)}
        for cid in n.get("focus") or []:
            if cid in kids:
                found = last(kids[cid], depth + 1)
                if found:
                    return found
        return None

    return last(tree)


def fx_view_ok(view):
    """The link's tab list of the other browser, as it rebuilt it (browser_link.fx_tab_list): its shape."""
    return isinstance(view, dict) and isinstance(view.get("tabs"), list) \
        and (view.get("current") is None or (isinstance(view.get("current"), str) and FX_TAB.fullmatch(view["current"])))


def browser_in_front(b):
    """Which browser a fill goes to (docs/OTHER-BROWSER-PHASE-B.md 11.1): None for cog (the fill goes on as it always
    did), or the other browser's tab list (Firefox, the link's {"op": "firefox", "tabs": "list"} answer) whose
    "current" tab is the one to fill. Refused (OTHER_BROWSER, with the notice's words) whenever it cannot be told, so a
    fill never goes to cog while the person looks at Firefox (THE GOVERNING RULE, section 10), nor to Firefox while they
    look at cog. Every fill (the person's key, osyr passwords fill, the assistant's browser.autofill) comes here first."""
    tree = sway_tree()
    app, front_pid, _under = front_for_fill(tree)
    ff_front = app in FIREFOX_APP_IDS
    cog_front = isinstance(app, str) and COG_APP.fullmatch(app) is not None
    try:
        out = b.request(FX_LIST, timeout=FX_LIST["timeout"] + 4)
    except Refused as e:
        if e.code == "LINK_NOT_OURS":
            raise   # (whatever is in front: nothing goes to a link that is not ours)
        if not ff_front:
            if e.code == "NO_BROWSER" and firefox_window_open(tree):
                # (no link, Firefox open but not the window the key was pressed on: never "OSYR's browser is not
                # open", which sends the person the wrong way)
                raise Refused("OTHER_BROWSER", OTHER_BROWSER_UNSURE, at="no_link_ff_not_front")
            raise   # (no link, nothing of Firefox's in front: cog's NO_BROWSER, as before)
        out = None
    if ff_front and (out is None or out.get("error") == "HOST_GONE"):
        # A Firefox window in front and no host on the link (none running yet, or the host not connected yet): the link
        # is started as the browser application starts it, and Firefox's host is given HOST_WAIT seconds
        out = b.firefox_wait(start=out is None)
    if out.get("error") == "SETTING_OFF":
        if ff_front:
            raise Refused("OTHER_BROWSER", OTHER_BROWSER_OFF, at="setting_off")
        return None
    if out.get("ok") and fx_view_ok(out.get("answer")):
        view = out["answer"]
        last = view.get("last")
        if last not in ("cog", "firefox"):
            # (a link with no focus event yet, as one the vault just started: sway's focus order may name Firefox's
            # window, with the connected host's Firefox pid. Never cog this way: cog needs the link's own word, as
            # before step B6)
            last = "firefox" if sway_last_browser(tree, view.get("pid")) == "firefox" else None
        if last == "firefox" and not cog_front and (not ff_front or front_pid == view.get("pid")):
            if view.get("current") is None:
                raise Refused("OTHER_BROWSER", OTHER_BROWSER_NO_PAGE, at="ff_no_page")
            return view
        if last == "cog" and not ff_front:
            return None
        raise Refused("OTHER_BROWSER", OTHER_BROWSER_UNSURE,
                      at="last_" + str(last or "none") + ("_ff_front" if ff_front else "_cog_front" if cog_front else ""))
    if out.get("error") in ("HOST_GONE", "NO_LINK"):
        if ff_front or out.get("last") == "firefox":
            raise Refused("OTHER_BROWSER", OTHER_BROWSER_NOT_LINKED, at="ff_" + out["error"].lower())
        if out.get("error") == "HOST_GONE" and out.get("watching") is True and out.get("last") in ("cog", None):
            return None
    err = out.get("error")
    raise Refused("OTHER_BROWSER", OTHER_BROWSER_UNSURE,
                  at="link_" + (err.lower() if isinstance(err, str) and re.fullmatch(r"[A-Z_]{1,30}", err) else "other"))


def not_the_other_browser(b):
    """Refuses a fill (Refused OTHER_BROWSER) unless it goes to cog (browser_in_front); kept for its callers."""
    if browser_in_front(b) is not None:
        raise Refused("OTHER_BROWSER", OTHER_BROWSER_UNSURE)


def web_origin(url):
    """The origin of an http(s) address as the vault's entries have it (vault.origin), or ""."""
    if not isinstance(url, str) or not re.match(r"[hH][tT][tT][pP][sS]?://", url):
        return ""
    return vault.origin(url)


def fx_entry(view, tab):
    for t in view.get("tabs") or []:
        if isinstance(t, dict) and t.get("tab") == tab:
            return t
    return None


# The background's and the link's refusals of a Firefox page that mean "not the page shown when the person chose"
FX_CHANGED = {"NOT_ON_SHOW", "PRIVATE_WINDOW", "ORIGIN_CHANGED", "PAGE_CHANGED", "PAGE_NOT_READABLE", "STALE_TICKET"}
# ...and the ones that come after the autofill went on its way: the page may have been filled (section 11.2 step 6):
# no answer in time (the host's or the link's TIMEOUT), the host or the link gone or stalled meanwhile, the document
# gone with the fill posted to it or the tab moved after the page filled (the background's FILL_UNKNOWN), an answer
# too big or malformed
FX_SENT_UNSURE = {"TIMEOUT", "HOST_GONE", "HOST_STALLED", "FILL_UNKNOWN", "LINK_LOST", "BAD_ANSWER", "TOO_BIG"}
MAYBE_FILLED = "The page may have been filled: it stopped answering during the fill. Look at the page."
NOT_KEPT = ("The page did not keep what the vault wrote (it only accepts typing): copy it instead with osyr passwords "
            "copy NAME.")


def fx_refusal(code, at_fill):
    """What a refusal of the Firefox page at login or at the fill says (section 11.2 step 6)."""
    if code == "PAGE_GONE":
        return Refused("PAGE_GONE", "The page was closed or changed: nothing was filled.")
    if at_fill or code in FX_CHANGED:
        return Refused("NOT_FILLED", "The page changed before the fill: nothing was filled.")
    return Refused("PAGE_NOT_ANSWERING", "The page does not answer: it may still be loading.")


# --- Personal certificates: who may ask for one ------------------------------------------------------------------

CERT_HELPER = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                           "osyr-vault-cert")
COG_PROGRAM = "/usr/bin/cog"
HOST_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789.-:[]")


def cog_programs():
    # (tests only: a stand-in engine, which is a Python program)
    test = os.environ.get("OSYR_TEST_PASSWORDS_COG")
    return {os.path.realpath(p) for p in ([test] if test else [COG_PROGRAM, shutil.which("cog") or COG_PROGRAM])}


def cert_helper_tab(pid):
    """The tab whose engine started the certificate helper at the other end of the socket (SO_PEERCRED), or None.
    The helper is the system's Python (/proc/PID/exe), running osyr-vault-cert, and its parent is the engine of a
    tab of the browser: that tab's pid and start time in tabs.json, and its program cog. The engine starts nothing
    else that runs Python (its own children are WebKit's network process and, through bubblewrap, the pages')."""
    if not pid or pid <= 1:
        return None
    try:
        exe = os.path.realpath(f"/proc/{pid}/exe")
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            # (procname.own() pads the rewritten command line with zeros: the empty words at its end are not words)
            argv = [a.decode("utf-8", "replace") for a in fh.read().rstrip(b"\0").split(b"\0")]
    except OSError:
        return None
    pythons = {os.path.realpath(p) for p in ("/usr/bin/python3", sys.executable) if p}
    helper = os.path.realpath(os.environ.get("OSYR_TEST_PASSWORDS_CERT_HELPER") or CERT_HELPER)
    # (its command line: as the kernel started it from its #! line, or as procname.own() rewrote it)
    named = [os.path.realpath(a) if a.startswith("/") else a for a in argv]
    if exe not in pythons or not (named == [helper] or named[1:] in (["-I", helper], ["-I", "-B", helper])):
        return None
    ppid = parent(pid)
    if not ppid or ppid <= 1:
        return None
    try:
        engine = os.path.realpath(f"/proc/{ppid}/exe")
    except OSError:
        return None
    if engine not in cog_programs():
        return None
    for tab, tpid, tstart in Browser().tab_engines():
        if tpid == ppid and start_time(ppid) == tstart:
            return tab
    return None


SITE_MAX = 100   # a longer name is refused, never shown cut (no window: nothing is sent)


def cert_site(host, port):
    """The site that asks, as shown to the person: the host (as the engine connected to it), and the port when it
    is not 443. None when what came is not a host."""
    h = str(host or "").strip().lower()
    if not h or len(h) > SITE_MAX or any(c not in HOST_CHARS for c in h):
        return None
    if isinstance(port, bool) or not isinstance(port, int) or not 0 < port < 65536:
        return None
    if ":" in h or "[" in h or "]" in h:   # (an IPv6 address: shown [addr], and [addr]:port)
        h = bracketed(h)
        if h is None:
            return None
    return h if port == 443 else f"{h}:{port}"


def bracketed(h):
    """An IPv6 address as a site's name: "[addr]" (None when it is not one)."""
    import ipaddress
    bare = h[1:-1] if h.startswith("[") and h.endswith("]") else h
    try:
        return f"[{ipaddress.IPv6Address(bare).compressed}]"
    except ValueError:
        return None


def page_site(page):
    """The site of the page the tab shows (only its host), or "". A name over SITE_MAX letters is never shown cut:
    "-" (the window then says "a page of another site")."""
    try:
        import urllib.parse
        p = urllib.parse.urlsplit(str(page or "")[:4096])
        host = (p.hostname or "").lower()
    except ValueError:
        return ""
    if host and len(host) > SITE_MAX:
        return "-"
    if host and ":" in host:
        return bracketed(host) or ""
    return host if host and all(c in HOST_CHARS for c in host) else ""


def cert_label(c):
    until = str(c.get("not_after") or "")[:10]
    who = c.get("name") or "(no name)"
    return f"{who}  (issued by {c.get('issuer') or '?'}, valid until {until})"


# --- Personal certificates for OSYR Browser (its PKCS#11 module) ------------------------------------------------

# The rules' code: the link of this vault's own tree (in the image, LINK_PROGRAM). This file is run inside the vault's
# process, so no setting and no environment variable chooses it.
LINK_RULES = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "falken",
                                           "apps", "browser", "browser_link.py"))
_link_rules = [None]


def link_rules():
    """The browser link's module: its rule for who the browser is (browser_process) is this vault's too."""
    if _link_rules[0] is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("osyr_vault_browser_link", LINK_RULES)
        module = importlib.util.module_from_spec(spec)
        keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True
        try:
            spec.loader.exec_module(module)
        finally:
            sys.dont_write_bytecode = keep
        _link_rules[0] = module
    return _link_rules[0]


def exec_mark(pid):
    """What the kernel changes when a process runs another program in its place (exec), pid and start time staying:
    where its stack, arguments and environment begin (/proc/PID/stat, startstack, arg_start, env_start). The kernel
    places them at random; None when they cannot be read. (With that randomness switched off for a process, the
    same program with the same arguments would get the same places.)"""
    try:
        with open(f"/proc/{int(pid)}/stat") as fh:
            rest = fh.read().rsplit(")", 1)[1].split()
        mark = (int(rest[25]), int(rest[45]), int(rest[47]))
    except (OSError, ValueError, IndexError):
        return None
    return mark if all(mark) else None


def browser_peer(pid):
    """(pid, start, exec mark) when the process at the other end of the socket (SO_PEERCRED, already this user's) is
    OSYR Browser's main process; None otherwise."""
    try:
        rules = link_rules()
        mark = exec_mark(pid)
        why, st = rules.browser_process(pid)
        # (read again: still the same process, still the same program)
        if why or mark is None or rules.proc_stat(pid) != st or exec_mark(pid) != mark:
            return None
    except Exception:   # noqa: BLE001 (a link that cannot be read: nobody is the browser)
        return None
    return pid, st[1], mark


def front_site():
    """The host of the tab in front, as the browser's link says it, or "": only a hint in the window."""
    try:
        out = Browser().request({"op": "tabinfo"}, timeout=TAB_WAIT)
    except Refused:
        return ""
    site = page_site(out.get("origin")) if out.get("ok") else ""
    return "" if site == "-" else site


def token_entry(c, parts):
    """One certificate of certificate-tokens: DER pieces in base64, never anything of the key."""
    b64 = {k: base64.b64encode(v).decode("ascii") for k, v in parts.items() if isinstance(v, bytes)}
    return dict(b64, id=c["id"], label=cert_name(c), kind=parts["kind"], size=parts["size"])


def cert_name(c):
    """The label the browser shows: cut to what the module takes."""
    return str(c.get("name") or "")[:60].encode("utf-8", "ignore")[:MODULE_LABEL].decode("utf-8", "ignore")


def part_bytes(parts):
    return sum(len(v) for v in parts.values() if isinstance(v, bytes))


def module_takes(parts):
    """Whether the module takes every piece of a certificate."""
    return all(len(v) <= MODULE_LIMITS[k] for k, v in parts.items() if k in MODULE_LIMITS) \
        and (parts.get("kind") != "rsa" or parts.get("size", 0) >= 128)


# --- The person's key: a window of the vault's own ------------------------------------------------------------

PROMPT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "osyr-vault-prompt")


PROMPT_TOKEN_ENV = "OSYR_VAULT_PROMPT_TOKEN"   # the window's token: in its environment, never its argv


def prompt_command(sock, size="72x14"):
    """The window's command line: the socket's path only. Its token goes in its environment (PROMPT_TOKEN_ENV),
    which only this user can read: a command line is readable by every user of the computer (/proc/PID/cmdline)."""
    custom = os.environ.get("OSYR_TEST_PASSWORDS_PROMPT")
    if custom:
        words = json.loads(custom)
    elif os.environ.get("WAYLAND_DISPLAY"):
        # A terminal window of its own: app id falken-passwords (sway floats it; `osyr app type` never types in a
        # falken- window), and a page cannot draw over another window
        from .. import a11y   # (the person's look and accessibility options, as every terminal of OSYR's)
        words = a11y.terminal("--log-level=error", "--app-id=falken-passwords", "--title", "OSYR passwords",
                              f"--window-size-chars={size}", sys.executable, "-I", "-B", PROMPT, "{sock}")
    else:
        raise Refused("NO_SCREEN", "The vault asks for the person's key in a window: there is no screen.")
    return [str(w).replace("{sock}", sock) for w in words]


def ask_person(question, cancelled=lambda: False, said=None):
    """Shows the question in the vault's own window and waits for the person's key.
    question: {"action": "fill", "site": ..., "choices": [user, ...]}, or {"action": "certificate-sign", "site" (a
    hint or ""), "choices": [label]}, or {"action": "certificate", "site",
    "page", "choices": [label, ...], "expired": [label, ...]}, or {"action": "send", "site", "provider", "via",
    "choices": ["yes"] or ["yes", "site"]} (the chat's question after a fill: sendask.py). Returns the index chosen, or None: also when
    cancelled() turns true meanwhile (the vault locked), and then the window is closed."""
    d = runtime()
    token = secrets.token_hex(16)
    path = os.path.join(d, f"prompt-{secrets.token_hex(6)}.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o077)
    try:
        srv.bind(path)
    finally:
        os.umask(old)
    srv.listen(2)
    srv.settimeout(1)
    letters = []
    pool = list(KEYS)
    for _ in question["choices"]:
        k = secrets.choice(pool)
        pool.remove(k)
        letters.append(k)
    holder = marker_hold(True)
    proc = None
    try:
        try:
            size = {"certificate": "104x22", "certificate-sign": "104x22",
                    "send": "84x18"}.get(question["action"], "72x14")
            proc = subprocess.Popen(prompt_command(path, size), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    env=dict(os.environ, **{PROMPT_TOKEN_ENV: token}),
                                    stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
            PROMPTS.add(proc.pid)
        except OSError:
            note("prompt_failed", "start")
            raise Refused("NO_SCREEN", "The vault's window did not open.")
        deadline = time.monotonic() + PROMPT_WAIT
        while time.monotonic() < deadline:
            if cancelled():
                return None
            if proc.poll() is not None:
                note("prompt_failed", "closed")
                return None
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            with conn:
                conn.settimeout(max(1, deadline - time.monotonic()))
                try:
                    pid, uid = peer(conn)
                    # Only the window this process started answers (its process or one under it)
                    if uid != os.getuid() or not descends(pid, proc.pid):
                        continue
                    f = conn.makefile("rwb")
                    hello = json.loads(f.readline(4096).decode("utf-8"))
                    if not isinstance(hello, dict) or not secrets.compare_digest(str(hello.get("token")), token):
                        continue
                    shown = {"action": question["action"], "site": question["site"],
                             "choices": [{"user": u, "key": k} for u, k in zip(question["choices"], letters)]}
                    for extra in ("page", "expired", "provider", "via", "certificate"):
                        if extra in question:
                            shown[extra] = question[extra]
                    f.write(json.dumps(shown).encode("utf-8") + b"\n")
                    f.flush()
                    import select
                    while not select.select([conn], [], [], 0.5)[0]:
                        if cancelled() or time.monotonic() > deadline:
                            return None
                    answer = json.loads(f.readline(4096).decode("utf-8"))
                except (OSError, ValueError, UnicodeDecodeError):
                    note("prompt_failed", "talk")
                    return None
                key = answer.get("key") if isinstance(answer, dict) else None
                if said is not None:
                    said.append("answered")   # (the person pressed a key in the window: a letter, or Esc)
                return letters.index(key) if key in letters else None
        note("prompt_failed", "timeout")
        return None
    finally:
        srv.close()
        if proc is not None and proc.poll() is None:   # (still open: the question is over, close it)
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                pass
        marker_hold(False, holder)
        if proc is not None:
            PROMPTS.discard(proc.pid)
        for p in (path,):
            try:
                os.unlink(p)
            except OSError:
                pass
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except OSError:
                pass


# --- The process --------------------------------------------------------------------------------------------------

class Vault:
    def __init__(self, session):
        self.session = session
        self.minutes = lock_minutes()
        self.used = time.monotonic()
        self.lock = threading.Lock()       # one request at a time touches the file key
        self.filling = threading.Lock()    # one autofill at a time
        self.closed = False
        # OSYR Browser's certificate: {id: (browser pid, start, until)}, {id: until}, when the last signatures were
        # made and how many each certificate has made. In memory only: gone when the vault locks.
        self.cert_yes, self.cert_no, self.cert_parts, self.cert_count = {}, {}, {}, {}
        self.cert_times = collections.deque()
        self.cert_skipped = set()          # over the module's limits, said once
        self.signing = threading.Lock()

    def seconds_left(self):
        return max(0, int(self.minutes * 60 - (time.monotonic() - self.used)))

    def close(self, why):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            self.session.close()
            self.cert_yes.clear()
            self.cert_no.clear()
        note("lock", why)

    # --- requests ---
    def answer(self, req, peer=None, early=None, who=None):
        """The answer to one request; peer: the pid at the other end of the socket (only `certificate` uses it).
        who: browser_peer's answer for a connection that passed certificate_connection; without it, the browser's
        two requests are refused."""
        op = req.get("op") if isinstance(req, dict) else None
        if self.closed:
            return {"ok": False, "code": "LOCKED"}
        if op not in ("status", "certificate-hello") + CERT_OPS:
            # (the browser asks by itself: it does not keep the vault unlocked; the person's key does, below)
            self.used = time.monotonic()
        try:
            if op == "status":
                with self.lock:
                    n = len(self.session.load()["entries"])
                return {"ok": True, "unlocked": True, "entries": n, "locks_in": self.seconds_left()}
            if op == "list":
                with self.lock:
                    content = self.session.load()
                found = vault.find(content, req.get("words") or "")
                return {"ok": True, "entries": [vault.public(e) for e in found]}
            if op == "add":
                e = vault.new_entry(req.get("site"), req.get("user"), req.get("password"), req.get("notes") or "",
                                    req.get("otp") or "", req.get("group") or "", req.get("url"))
                with self.lock:
                    self.session.change(lambda c: vault.add(c, e))
                return {"ok": True, "entry": vault.public(e)}
            if op == "generate":
                length = req.get("length") or vault.GEN_LENGTH
                if isinstance(length, bool) or not isinstance(length, int):
                    raise vault.VaultError("BAD_ENTRY", "The length is a number.")
                e = vault.new_entry(req.get("site"), req.get("user"),
                                    vault.generate(length, req.get("symbols") is not False), url=req.get("url"))
                with self.lock:
                    self.session.change(lambda c: vault.add(c, e))
                return {"ok": True, "entry": vault.public(e), "length": length}
            if op == "delete":
                want = str(req.get("id") or "")

                def drop(c):
                    for i, e in enumerate(c["entries"]):
                        if e["id"] == want:
                            return c["entries"].pop(i)
                    raise vault.VaultError("NOT_FOUND", "No entry has that id: osyr passwords list.")
                with self.lock:
                    gone = self.session.change(drop)
                return {"ok": True, "entry": vault.public(gone)}
            if op == "import":
                items = req.get("entries")
                if not isinstance(items, list):
                    raise vault.VaultError("BAD_ENTRY", "Nothing to import.")
                made, named, unread, nopass = import_entries(items)
                with self.lock:
                    added, full = self.session.change(lambda c: merge(c, made))
                return {"ok": True, "added": added, "skipped": len(made) - added - full, "named": named,
                        "unread": unread + full, "nopassword": nopass}
            if op == "fill":
                return self.fill(req)
            if op == "certificate-add":
                from . import pkcs12
                try:   # (checked here again, and the facts from the certificate itself, not from the request)
                    cert, chain = pkcs12.check_entry(req.get("certificate"), req.get("chain") or [], req.get("key"))
                    facts = pkcs12.info(cert)
                except (pkcs12.Pkcs12Error, ossl.Unavailable) as e:
                    raise vault.VaultError(getattr(e, "code", "BAD_ENTRY"), getattr(e, "hint", None))
                c = vault.new_certificate(cert, chain, req.get("key"), facts)
                req = None
                with self.lock:
                    content = self.session.change(lambda content: (vault.add_certificate(content, c), content)[1])
                vault.note_certificates(content)   # (after the vault was written, never before)
                return {"ok": True, "certificate": vault.public_certificate(c)}
            if op == "certificates":
                with self.lock:
                    content = self.session.load()
                vault.note_certificates(content)
                return {"ok": True, "certificates": [vault.public_certificate(c) for c in
                                                     vault.certificates(content)]}
            if op == "certificate-remove":
                def drop_cert(content):
                    after[0] = content
                    return vault.remove_certificate(content, req.get("id"))
                after = [None]
                with self.lock:
                    gone = self.session.change(drop_cert)
                vault.note_certificates(after[0])   # (after the vault was written)
                return {"ok": True, "certificate": vault.public_certificate(gone)}
            if op == "certificate":
                return self.certificate(req, peer, early)
            if op in CERT_OPS:
                if who is None:
                    note("certificate_refused", "NOT_BROWSER")
                    return {"ok": False, "code": "NOT_BROWSER"}
                return self.certificate_tokens() if op == "certificate-tokens" else self.certificate_sign(req, who)
            if op == "lock":
                return {"ok": True, "lock": True}
            return {"ok": False, "code": "BAD_REQUEST"}
        except vault.VaultError as e:
            return {"ok": False, "code": e.code, "hint": e.hint}
        except Refused as e:
            return {"ok": False, "code": e.code, "hint": e.hint, "data": e.data}

    def certificate_connection(self, incoming, pid, end, send):
        """OSYR Browser's two requests (certificate-tokens, certificate-sign). SO_PEERCRED names the process that
        connected, not the one that writes (a connection can be handed on, and its maker then become the browser):
        so the browser is asked who it is first (hello), every piece that comes must be written by that process
        (SCM_CREDENTIALS), and the request must carry the number the hello's answer told. One request per hello,
        and the connection ends with it."""
        def refuse(code):
            note("certificate_refused", code)
            send({"ok": False, "code": "NOT_BROWSER"})

        if incoming.foreign:
            return refuse("NOT_BROWSER")
        who = browser_peer(pid)
        if who is None or self.closed:
            return refuse("LOCKED" if self.closed else "NOT_BROWSER")
        nonce = base64.b64encode(os.urandom(32)).decode("ascii")
        send({"ok": True, "nonce": nonce})
        line = incoming.line(lambda head: end)
        if incoming.foreign:
            return refuse("NOT_BROWSER")
        if line is None:
            return note("certificate_refused", "LATE")
        req = parse_request(line)
        if req is None or req.get("op") not in CERT_OPS:
            return refuse("BAD_REQUEST")
        given = req.get("nonce")
        if not isinstance(given, str) or not given.isascii() or not hmac.compare_digest(given, nonce):
            return refuse("BAD_NONCE")
        if browser_peer(pid) != who:
            return refuse("NOT_BROWSER")
        out = self.answer(req, peer=pid, who=who)
        if browser_peer(pid) != who:     # (again, just before anything is told)
            return note("certificate_refused", "NOT_BROWSER")
        send(out)

    def certificate(self, req, peer, early=None):
        """A site asks the browser for the person's certificate: the person chooses in the vault's window."""
        try:
            out = self._certificate(req, peer, early)
        except Refused as e:
            note("certificate_refused", e.code)
            raise
        if not out.get("ok"):
            note("certificate_refused", out.get("code"))
        return out

    def _certificate(self, req, peer, early=None):
        tab = cert_helper_tab(peer)
        if tab is None:
            raise Refused("NOT_BROWSER", "Only the browser's engine asks for a certificate, when a site asks it.")
        site = cert_site(req.get("host"), req.get("port"))
        if site is None:
            raise Refused("BAD_REQUEST", "That is not a site.")
        if early is not None and req.get("early") is True:
            # The helper has been checked (its program and its parent, through /proc/PID/exe, which a process that
            # is not dumpable hides): it may now make itself not dumpable before anything secret is sent to it
            early({"asking": True})
        page = page_site(req.get("page"))
        with self.lock:
            content = self.session.load()
        certs = vault.certificates(content)
        content = None
        if not certs:
            return {"ok": False, "code": "NO_CERTIFICATE"}
        shown = [vault.public_certificate(c) for c in certs]
        usable = [c for c, p in zip(certs, shown) if p["state"] == "valid"][:len(KEYS)]
        others = [f"{cert_label(c)}: " + ("EXPIRED" if p["state"] == "expired" else "not valid yet")
                  for c, p in zip(certs, shown) if p["state"] != "valid"]
        if not self.filling.acquire(timeout=PROMPT_WAIT + 10):
            raise Refused("BUSY", "The vault is asking the person something else.")
        said = []
        try:
            choice = ask_person({"action": "certificate", "site": site, "page": page,
                                 "choices": [cert_label(c) for c in usable], "expired": others},
                                cancelled=lambda: self.closed, said=said)
        finally:
            self.filling.release()
        if self.closed:
            return {"ok": False, "code": "CANCELLED"}   # (the vault locked while the person was asked: nothing)
        if not usable:
            return {"ok": False, "code": "CERTIFICATE_EXPIRED"}
        if choice is None:   # (Esc: the person's no; the window closed or left unanswered: not a no)
            return {"ok": False, "code": "DECLINED" if said else "UNANSWERED"}
        chosen = usable[choice]
        pem = vault.certificate_pem(chosen)
        try:
            note("certificate")
            return {"ok": True, "pem": pem.decode("ascii"), "tab": tab}
        finally:
            ossl.zero(pem)

    def usable_certificates(self):
        """[(certificate, public parts)] the browser is shown: valid now, of a kind of key it can sign with."""
        with self.lock:
            content = self.session.load()
        out = []
        for c in vault.certificates(content):
            if vault.public_certificate(c)["state"] != "valid":
                continue
            parts = self.cert_parts.get(c.get("sha256"))
            if parts is None:
                try:
                    parts = ossl.public_parts(c.get("certificate") or "")
                except (ossl.BadData, ossl.Unavailable, UnicodeError, ValueError):
                    parts = {"kind": None}
                self.cert_parts[c.get("sha256")] = parts
            if parts["kind"] and not module_takes(parts):
                self.skip_certificate(c)
            elif parts["kind"]:
                out.append((c, parts))
        return out[:TOKENS_MAX]

    def skip_certificate(self, c, key=""):
        """Over the module's limits: not shown, and said once in the log."""
        if (c.get("id"), key) not in self.cert_skipped:
            self.cert_skipped.add((c.get("id"), key))
            note("certificate_refused", "TOO_BIG", facts={"certificate": str(c.get("id"))})

    def certificate_tokens(self):
        out = []
        usable = self.usable_certificates()
        total, chains = sum(part_bytes(p) + MODULE_LABEL for _, p in usable), 0
        for c, parts in usable:
            chain = []
            for n, pem in enumerate((c.get("chain") or [])[:MODULE_CHAIN]):
                try:
                    up = ossl.public_parts(pem)
                except (ossl.BadData, ossl.Unavailable, UnicodeError, ValueError):
                    continue
                up = {k: up[k] for k in ("certificate", "subject", "issuer", "serial")}
                if chains >= MODULE_CHAINS or total + part_bytes(up) > MODULE_TOTAL or not module_takes(up):
                    self.skip_certificate(c, f"chain{n}")
                    continue
                total, chains = total + part_bytes(up), chains + 1
                chain.append({k: base64.b64encode(v).decode("ascii") for k, v in up.items()})
            out.append(dict(token_entry(c, parts), chain=chain))
        return {"ok": True, "certificates": out}

    def certificate_sign(self, req, who):
        try:
            out = self._certificate_sign(req, who, time.monotonic() + CERT_ANSWER)
        except Refused as e:
            note("certificate_refused", e.code)
            raise
        except OSError:    # (a window, a socket or a file of the question's: said and answered, never silence)
            note("prompt_failed", "os")
            out = {"ok": False, "code": "FAILED"}
        if not out.get("ok"):
            note("certificate_refused", out.get("code"))
        return out

    def yes_held(self, cid, who):
        held = self.cert_yes.get(cid)
        if held is not None and held[:len(who)] == who and lasting() < held[len(who)]:
            return True
        self.cert_yes.pop(cid, None)
        return False

    def too_many(self):
        now = lasting()
        while self.cert_times and now - self.cert_times[0] >= SIGN_WINDOW:
            self.cert_times.popleft()
        return len(self.cert_times) >= SIGN_RATE

    def _certificate_sign(self, req, who, deadline):
        cid, how, digest = req.get("id"), req.get("how"), req.get("digest")
        bad = {"ok": False, "code": "BAD_REQUEST"}
        if not isinstance(cid, str) or not isinstance(how, str) or how not in SIGN_HOWS \
                or not isinstance(digest, str) or len(digest) > 128:
            return bad
        try:
            data = base64.b64decode(digest.encode("ascii"), validate=True)
        except (ValueError, UnicodeError):
            return bad
        if not ossl.signable(how, data):
            return bad
        found = next(((c, p) for c, p in self.usable_certificates() if c["id"] == cid), None)
        if found is None:
            return {"ok": False, "code": "NO_CERTIFICATE"}
        cert, parts = found
        if parts["kind"] != SIGN_HOWS[how]:
            return bad
        if self.too_many():
            return {"ok": False, "code": "TOO_MANY"}
        if not self.yes_held(cid, who):
            refused = self.ask_certificate(cert, who, deadline)
            if refused:
                return {"ok": False, "code": refused}
        with self.signing:
            if self.too_many():
                return {"ok": False, "code": "TOO_MANY"}
            # (read again: locked or removed while the person was asked)
            if self.closed:
                return {"ok": False, "code": "CANCELLED"}
            key = next((c["key"] for c, _ in self.usable_certificates() if c["id"] == cid), None)
            if key is None:
                return {"ok": False, "code": "NO_CERTIFICATE"}
            try:
                made = ossl.sign(key, how, data)
            except (ossl.BadData, ossl.Unavailable, UnicodeError, ValueError):
                return {"ok": False, "code": "SIGN_FAILED"}
            key = None
            self.cert_times.append(lasting())
            self.cert_count[cid] = self.cert_count.get(cid, 0) + 1
            note("certificate_signed", facts={"certificate": cid, "how": how.replace("-", "_"),
                                              "count": self.cert_count[cid]})
        return {"ok": True, "signature": base64.b64encode(made).decode("ascii")}

    def ask_certificate(self, cert, who, deadline):
        """The person's key for this certificate and this browser process: None when it may sign, else the code."""
        cid = cert["id"]
        if not self.filling.acquire(timeout=max(0.0, deadline - time.monotonic() - ASK_LEAST)):
            return "BUSY"
        try:
            # (another request may have been answered while this one waited)
            if self.closed:
                return "CANCELLED"
            if self.yes_held(cid, who):
                return None
            if lasting() < self.cert_no.get(cid, 0):
                return "DECLINED"
            said = []
            facts = {"name": str(cert.get("name") or "(no name)"), "issuer": str(cert.get("issuer") or "?"),
                     "until": str(cert.get("not_after") or "")[:10]}
            choice = ask_person({"action": "certificate-sign", "site": front_site(), "choices": [cert_label(cert)],
                                 "certificate": facts},
                                cancelled=lambda: self.closed or time.monotonic() > deadline, said=said)
        finally:
            self.filling.release()
        if self.closed:
            return "CANCELLED"
        if said:
            self.used = time.monotonic()
        if choice is None:   # (Esc: the person's no; the window closed or left unanswered: not a no)
            if said:
                self.cert_no[cid] = lasting() + NO_LIFE
                return "DECLINED"
            return "UNANSWERED"
        self.cert_no.pop(cid, None)
        self.cert_yes[cid] = who + (lasting() + YES_LIFE,)
        note("certificate_allowed", facts={"certificate": cid})
        return None

    def fill(self, req):
        if not self.filling.acquire(blocking=False):
            raise Refused("BUSY", "The vault is already asking the person about a fill.")
        try:
            return self._fill(req)
        except Refused as e:
            note("fill_refused", e.code, getattr(e, "at", None))
            raise
        finally:
            self.filling.release()

    def _fill(self, req):
        b = Browser()
        view = browser_in_front(b)
        if view is not None:
            return self._fill_firefox(b, req, view)
        ids, current = b.tabs()
        tab = req.get("tab") or current
        if tab not in ids:
            raise Refused("NO_BROWSER", "The browser is not open.", at="cog_no_tab")
        page = b.page_on_show(tab)
        login = b.ask(page, {"op": "login"})
        if not login.get("ok"):
            raise Refused(page_code(login.get("code"), "NO_LOGIN_FORM"),
                          "This page has no sign-in form in the main page that the vault fills.")
        page_origin = str(login.get("origin") or "")
        with self.lock:
            content = self.session.load()
        found = vault.for_origin(content, page_origin)
        site = page_origin.split("://", 1)[-1]
        if not found:
            near, count = vault.near_sites(content, page_origin)
            raise Refused("NO_ENTRY_FOR_SITE", f"The vault has no password for {site} (exactly this address). "
                                               "The person adds one: osyr passwords add.",
                          {"site": site, "near_count": count,
                           # the site names go only to a caller that asks for them (the person's own notice or terminal)
                           "near": near if req.get("names") is True else []})
        users = [e.get("user") or "(no user name)" for e in found][:len(KEYS)]
        choice = ask_person({"action": "fill", "site": page_origin, "choices": users})
        if choice is None:
            return {"ok": False, "code": "CANCELLED", "hint": "The person did not confirm: nothing was filled.",
                    "data": {"site": site}}
        entry_id = found[choice]["id"]
        # The page and the form must still be the ones asked about: the extension checks the ticket and the origin
        with self.lock:
            content = self.session.load()
        entry = next((e for e in content["entries"] if e["id"] == entry_id), None)
        if entry is None:
            raise Refused("NOT_FOUND", "That entry was deleted meanwhile.")
        # Before the page gets it, whatever happens next (a page that never answers has it all the same): from now
        # on nothing takes a picture of the screen for the assistant while a tab shows this site (onscreen.py)
        mark_filled(page_origin)
        done = b.ask(page, {"op": "autofill", "ticket": str(login.get("ticket") or ""), "origin": page_origin,
                            "user": entry.get("user") or "", "password": entry.get("password") or ""})
        entry = content = None
        if not done.get("ok"):
            raise Refused(page_code(done.get("code"), "NOT_FILLED"),
                          "The page changed before the fill: nothing was filled.")
        note("fill")
        return {"ok": True, "site": site, "user": users[choice], "user_filled": bool(done.get("user_filled"))}


    def _fill_firefox(self, b, req, view):
        """The fill in the other browser (docs/OTHER-BROWSER-PHASE-B.md 11.2): the active tab of the Firefox window the
        person looked at last, its top document only, and only on an entry of exactly its origin. The origin is
        checked three times with fresh facts: here (the tab's parent address in the link's list, before and after the
        person's choice), by the extension's background when the fill is sent (rules.js fillCheck) and by the page's
        reader (its ticket, its origin, the top document)."""
        tab = view["current"]
        if req.get("tab") and req.get("tab") != tab:
            raise Refused("PAGE_GONE", "The tab asked about is not the one on show in the other browser: nothing was "
                                       "filled.")
        shown = fx_entry(view, tab)
        if not shown or shown.get("active") is not True:
            raise Refused("PAGE_GONE", "The page was closed or changed: nothing was filled.")
        tab_origin = web_origin(shown.get("url"))
        if not tab_origin:
            raise Refused("NO_LOGIN_FORM", "This page has no sign-in form in the main page that the vault fills.")
        page = b.page_on_show(tab)
        login, code = b.ask_code(page, {"op": "login"})
        if login is None:
            raise fx_refusal(code, at_fill=False)
        if not login.get("ok"):
            raise Refused(page_code(login.get("code"), "NO_LOGIN_FORM"),
                          "This page has no sign-in form in the main page that the vault fills.")
        page_origin = str(login.get("origin") or "")
        if page_origin != tab_origin:
            raise Refused("PAGE_GONE", "The page was closed or changed: nothing was filled.")
        with self.lock:
            content = self.session.load()
        found = vault.for_origin(content, page_origin)
        near, count = vault.near_sites(content, page_origin) if not found else ([], 0)
        content = None
        site = page_origin.split("://", 1)[-1]
        if not found:
            raise Refused("NO_ENTRY_FOR_SITE", f"The vault has no password for {site} (exactly this address). "
                                               "The person adds one: osyr passwords add.",
                          {"site": site, "near_count": count,
                           # the site names go only to a caller that asks for them (the person's own notice or terminal)
                           "near": near if req.get("names") is True else []})
        users = [e.get("user") or "(no user name)" for e in found][:len(KEYS)]
        choice = ask_person({"action": "fill", "site": page_origin, "choices": users})
        if choice is None:
            return {"ok": False, "code": "CANCELLED", "hint": "The person did not confirm: nothing was filled.",
                    "data": {"site": site}}
        entry_id = found[choice]["id"]
        # Check 1, with fresh facts: Firefox is still the browser looked at, the same tab is on show with the same
        # origin, and the page is the same document (a navigation gives a new one)
        try:
            again = browser_in_front(b)
        except Refused:
            again = None
        now = fx_entry(again, tab) if again is not None else None
        if again is None or again.get("current") != tab or not now or now.get("active") is not True \
                or web_origin(now.get("url")) != page_origin or page not in b.pages(tab):
            raise Refused("NOT_FILLED", "The page changed before the fill: nothing was filled.")
        with self.lock:
            content = self.session.load()
        entry = next((e for e in content["entries"] if e["id"] == entry_id), None)
        content = None
        if entry is None:
            raise Refused("NOT_FOUND", "That entry was deleted meanwhile.")
        mark_filled(page_origin)   # (before the page gets it, as for cog)
        mark_filled(page_origin, FX_FILLED)   # (and that it was Firefox: onscreen.firefox_exposed)
        done, code = b.ask_code(page, {"op": "autofill", "ticket": str(login.get("ticket") or ""),
                                       "origin": page_origin, "user": entry.get("user") or "",
                                       "password": entry.get("password") or ""})
        entry = None
        if done is None:
            if code in FX_SENT_UNSURE:
                raise Refused("MAYBE_FILLED", MAYBE_FILLED, {"site": site})
            raise fx_refusal(code, at_fill=True)
        if not done.get("ok"):
            if done.get("code") == "NOT_KEPT":
                raise Refused("NOT_KEPT", NOT_KEPT, {"site": site})
            raise Refused(page_code(done.get("code"), "NOT_FILLED"),
                          "The page changed before the fill: nothing was filled.")
        note("fill")
        return {"ok": True, "site": site, "user": users[choice], "user_filled": bool(done.get("user_filled"))}


def filled_path():
    return os.path.join(runtime(), "filled")


FX_FILLED = "filled-fx"   # (the sites filled in the other browser: the screen guard asks its link, onscreen.py)


def mark_filled(origin, name="filled"):
    """Adds the origin to the list of sites the vault filled in this session (one per line; the session's runtime
    folder empties at logout). Refuses the fill if it cannot be written: the screen guard depends on it."""
    try:
        fd = os.open(os.path.join(runtime(), name), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, (json.dumps(origin) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    except OSError:
        raise Refused("NOT_FILLED", "The vault could not note the fill: nothing was filled.")


def filled_origins():
    try:
        with open(filled_path(), encoding="utf-8") as fh:
            out = []
            for line in fh:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if isinstance(o, str) and o not in out:
                    out.append(o)
            return out
    except OSError:
        return []


def import_entries(items):
    """(entries, how many were given a name, how many could not be read, how many had no password) from what an
    import brings. One bad entry never stops the import: an entry that has a password but no title and no address
    is named "no name N" (N counts within the import; with a user name: "no name N (USER)"), and an entry with a
    value that is too long is left out and counted. Nothing of an entry's contents goes into a message."""
    made, named, unread, nopass = [], 0, 0, 0
    for i in items:
        if not isinstance(i, dict):
            unread += 1
            continue
        try:
            if not i.get("password"):
                nopass += 1
                continue
            site = str(i.get("site") or i.get("url") or i.get("title") or "").strip()
            gave = False
            if not site:
                user = " ".join(str(i.get("user") or "").split())[:NO_NAME_USER]
                site = f"no name {named + 1} ({user})" if user else f"no name {named + 1}"
                gave = True
            made.append(vault.new_entry(site, i.get("user"), i.get("password"), i.get("notes") or "",
                                        i.get("otp") or "", i.get("group") or "", i.get("url"),
                                        origin_from_site=False))
            named += gave
        except (vault.VaultError, TypeError, ValueError, AttributeError):
            unread += 1
    return made, named, unread, nopass


NO_NAME_USER = 40


def merge(content, made):
    """Adds the entries that are not there yet (same origin or site, user and password): (how many were added, how
    many were left out because the vault is full)."""
    have = {(e.get("origin") or e.get("site"), e.get("user"), e.get("password")) for e in content["entries"]}
    added = 0
    for n, e in enumerate(made):
        k = (e.get("origin") or e.get("site"), e.get("user"), e.get("password"))
        if k in have or not e.get("password"):
            continue
        try:
            vault.add(content, e)
        except vault.VaultError:
            return added, sum(1 for x in made[n:] if (x.get("origin") or x.get("site"), x.get("user"),
                                                      x.get("password")) not in have)
        have.add(k)
        added += 1
    return added, 0


def parse_request(line):
    try:
        req = json.loads(line.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    return req if isinstance(req, dict) else None


class Incoming:
    """What comes on a connection, piece by piece, each with who wrote it (SO_PASSCRED, SCM_CREDENTIALS). foreign:
    a piece came from another process than the one that connected, or said nobody."""

    def __init__(self, conn, pid, uid):
        self.conn, self.want = conn, (pid, uid)
        self.buf, self.searched, self.foreign = bytearray(), 0, False

    def line(self, deadline):
        """The next line (at the end of the input, what is left), or None: nothing, too long or not in time.
        deadline(what has come) is the time.monotonic() by which the line must be whole."""
        poller = select.poll()
        poller.register(self.conn, select.POLLIN)
        while True:
            at = self.buf.find(b"\n", self.searched)
            if at >= 0:
                line = bytes(self.buf[:at + 1])
                del self.buf[:at + 1]
                self.searched = 0
                return line if len(line) <= LINE_MAX and time.monotonic() <= deadline(line) else None
            self.searched = len(self.buf)
            left = deadline(self.buf) - time.monotonic()
            if len(self.buf) > LINE_MAX or left <= 0 or not poller.poll(int(left * 1000) + 1):
                return None
            chunk, ancillary, _, _ = self.conn.recvmsg(65536, socket.CMSG_SPACE(struct.calcsize("3i")))
            writer = None
            for level, kind, data in ancillary:
                if level == socket.SOL_SOCKET and kind == socket.SCM_CREDENTIALS and len(data) >= 12:
                    writer = struct.unpack("3i", data[:12])[:2]
                elif level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:   # (nobody sends us files)
                    for i in range(0, len(data) - 3, 4):
                        os.close(struct.unpack("i", data[i:i + 4])[0])
            if not chunk:
                return bytes(self.buf) or None
            if writer != self.want:
                self.foreign = True
            self.buf += chunk


def serve_one(v, conn):
    start = time.monotonic()
    pid, uid = peer(conn)
    if uid != os.getuid():
        return
    conn.settimeout(PROMPT_WAIT + 30)

    def send(d):
        conn.sendall(json.dumps(d, ensure_ascii=False).encode("utf-8", "replace") + b"\n")

    def first_line(head):
        head = bytes(head[:len(HELLO_START)])   # (while it can still be the browser's hello: the short time)
        return start + (HELLO_WAIT if HELLO_START.startswith(head) else LINE_WAIT)

    incoming = Incoming(conn, pid, uid)
    line = incoming.line(first_line)
    if line is None:
        return
    req = parse_request(line)
    op = req.get("op") if req is not None else None
    if op == "certificate-hello":
        if time.monotonic() - start <= HELLO_WAIT:
            v.certificate_connection(incoming, pid, start + HELLO_WAIT, send)
        return
    out = v.answer(req, peer=pid, early=send) if req is not None else {"ok": False, "code": "BAD_REQUEST"}
    send(out)
    if out.get("lock"):
        v.close("asked")


def serve(v, srv):
    """Takes connections until the vault closes. A vault that can take none any more locks itself."""
    slots = threading.BoundedSemaphore(CONNECTIONS_MAX)

    def handle(conn):
        try:
            with conn:
                serve_one(v, conn)
        except OSError:
            pass
        finally:
            slots.release()

    try:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)   # (accepted connections get it too)
        while not v.closed:
            try:
                c, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError as e:
                if e.errno not in (errno.EMFILE, errno.ENFILE, errno.ENOBUFS, errno.ENOMEM, errno.ECONNABORTED,
                                   errno.EINTR):
                    return
                time.sleep(0.2)    # (no files or no memory just now: the queue waits)
                continue
            if not slots.acquire(blocking=False):
                c.close()
                continue
            try:
                threading.Thread(target=handle, args=(c,), daemon=True).start()
            except RuntimeError:   # (no thread just now)
                c.close()
                slots.release()
                time.sleep(0.2)
    finally:
        if not v.closed:
            v.close("serve")


def read_key(fd):
    """The start message on stdin: header length (4 bytes, big-endian), the header, the file key (16 bytes)."""
    def exactly(n, into=None):
        buf = into if into is not None else bytearray(n)
        view, got = memoryview(buf), 0
        while got < n:
            k = os.readv(fd, [view[got:]])
            if not k:
                raise EOFError
            got += k
        view.release()
        return buf
    n = int.from_bytes(exactly(4), "big")
    if not 0 < n <= 4096:
        raise EOFError
    header = bytes(exactly(n))
    key = exactly(16)
    return vault.Session(key, header)


def main():
    try:
        from .. import procname
        procname.own("osyr-vault")  # (first: once not dumpable, /proc/self/comm is root's and cannot be written)
    except Exception:
        pass
    secure.harden()
    try:
        session = read_key(0)
    except (EOFError, OSError):
        return 2
    os.close(0)
    v = Vault(session)
    try:
        vault.note_certificates(session.load())   # (the marker follows the vault opened: a restored one too)
        d = runtime()
    except (vault.VaultError, OSError):
        session.close()
        return 3
    import fcntl
    lockfd = os.open(os.path.join(d, "vault.pid"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(lockfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        session.close()
        return 4  # another one is unlocked already
    os.ftruncate(lockfd, 0)
    os.write(lockfd, str(os.getpid()).encode())
    path = socket_path()
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o077)
    try:
        srv.bind(path)
    finally:
        os.umask(old)
    srv.listen(16)
    srv.settimeout(0.5)
    ino = os.stat(path).st_ino

    def stop(signum, frame):
        v.close("signal")
    for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(s, stop)
    threading.Thread(target=serve, args=(v, srv), daemon=True).start()
    note("start")
    try:
        os.write(1, b"ready\n")
        os.close(1)
    except OSError:
        pass
    check_screen = os.environ.get("OSYR_TEST_PASSWORDS_NO_SCREEN_CHECK") != "1"
    while not v.closed:
        time.sleep(0.5)
        if v.seconds_left() <= 0 and not v.filling.locked():
            v.close("idle")
        elif check_screen and screen_locked():
            v.close("screen")
        else:
            try:
                if os.stat(path).st_ino != ino:
                    v.close("replaced")
            except OSError:
                v.close("gone")
    srv.close()
    end = time.monotonic() + 3   # (a question open when it locked: it closes its window and answers "none")
    while v.filling.locked() and time.monotonic() < end:
        time.sleep(0.1)
    time.sleep(0.3)
    try:
        if os.stat(path).st_ino == ino:
            os.unlink(path)
    except OSError:
        pass
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
