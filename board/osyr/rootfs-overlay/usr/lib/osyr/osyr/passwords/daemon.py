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

No answer ever carries a password, a one-time code, a note or a card number. Only `fill` sends a password
anywhere: to the page's own web extension, through the browser's link, after the person pressed the key shown in
a window of their own (prompt.py), and only into a page whose origin is exactly the entry's.

The one answer that carries a secret is `certificate` (docs/PASSWORDS-PLAN.md, section 6): a site asked the
browser for the person's certificate (TLS client authentication), the browser's engine (cog, OSYR's patch) started
the certificate helper (osyr-vault-cert), and the helper asks here. It is answered only when the process asking is
the system's Python whose parent is the engine of one of the browser's tabs (its pid and start time in tabs.json,
its program cog), and only after the person pressed the key shown in the vault's window, which names the site that
asks; it answers the certificate and its key as PEM, which the helper hands to that engine, and nothing else.
"""
import json
import os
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
EVENTS = {"start", "lock", "fill", "fill_refused", "prompt_failed", "certificate", "certificate_refused"}
LOG_MAX = 64 * 1024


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


def note(event, why=None):
    """One line in passwords.log: fixed words only (an event and a reason code), never a site, a user or a
    password. A problem report never sends this file (osyr-diag NEVER_SENT_LOGS); only its counts. Never fails."""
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


class Refused(Exception):
    def __init__(self, code, hint=None, data=None):
        super().__init__(code)
        self.code, self.hint, self.data = code, hint, data or {}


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
            raise Refused("NO_BROWSER", "The browser is not open.")
        try:
            with open(os.path.join(self.dir, "tabs.json"), encoding="utf-8") as fh:
                st = json.load(fh)
        except (OSError, ValueError):
            raise Refused("NO_BROWSER", "The browser is not open.")
        if not isinstance(st, dict):
            raise Refused("NO_BROWSER", "The browser is not open.")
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
                raise Refused("NO_BROWSER", "The browser is not open.")
            s.connect(path)
            pid, uid = peer(s)
            if uid != os.getuid() or not self.link_ok(pid):
                raise Refused("NO_BROWSER", "The browser's link is not the one OSYR ships: nothing is sent to it.")
            line = json.dumps(req, ensure_ascii=False).encode("utf-8") + b"\n"
            s.sendall(line)
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf += chunk
                if len(buf) > (1 << 20):
                    raise Refused("PAGE_NOT_ANSWERING", "The page gave too long an answer.")
        except OSError:
            raise Refused("NO_BROWSER", "The browser is not open.")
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


OTHER_BROWSER_HINT = "The vault does not fill in the other browser yet: type it there."


# The other browser's window as sway names it: OSYR's launcher's (--name/--class), and Firefox's own names
FIREFOX_APP_IDS = {"osyr-other-browser", "firefox", "firefox-esr", "org.mozilla.firefox"}


def focused_app_id():
    """The app_id (or X11 class) of the window sway has in front now, or None (no sway, no answer)."""
    if not os.environ.get("SWAYSOCK"):
        return None
    try:
        p = subprocess.run(["swaymsg", "-t", "get_tree", "-r"], capture_output=True, timeout=3)
        tree = json.loads(p.stdout or b"{}")
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None
    todo, seen = [tree], 0
    while todo and seen < 10000:
        n = todo.pop()
        seen += 1
        if not isinstance(n, dict):
            continue
        if n.get("focused") is True and n.get("type") in ("con", "floating_con"):
            app = n.get("app_id") or (n.get("window_properties") or {}).get("class")
            return app if isinstance(app, str) else None
        todo.extend(n.get("nodes") or [])
        todo.extend(n.get("floating_nodes") or [])
    return None


def not_the_other_browser(b):
    """Refuses a fill (Refused OTHER_BROWSER) unless the browser the person looked at last is known not to be the other
    one (Firefox, docs/OTHER-BROWSER-PHASE-B.md 10, the coordinator's decision of 21 Dec 2026): the vault fills only
    cog's pages until step B6, and must never fill a cog tab the person is not looking at. Every fill (the person's
    Super+P, `osyr passwords fill`, the assistant's browser.autofill) comes here first. The link says (its
    {"op": "firefox", "tabs": "list"}): the setting off (SETTING_OFF) or cog looked at last let the fill go on; with
    no host connected, so does no browser looked at last while it watches sway; anything else, Firefox looked at last
    or a link that cannot say (no watcher, no answer, busy), refuses."""
    # The window in front first (sway): a Firefox window there refuses, whatever the link says or whether it runs at
    # all; with the setting off there is no host to ask, and v0.69.0 then went on to cog's page behind it (the
    # owner's laptop, 21 Dec 2026: PAGE_NOT_READY, then NO_BROWSER, and nothing on screen). A window's name can only
    # make the vault refuse, never fill.
    if focused_app_id() in FIREFOX_APP_IDS:
        raise Refused("OTHER_BROWSER", OTHER_BROWSER_HINT)
    out = b.request({"op": "firefox", "tabs": "list", "timeout": 3}, timeout=3 + 4)
    if out.get("error") == "SETTING_OFF":
        return
    if out.get("ok") and isinstance(out.get("answer"), dict) and out["answer"].get("last") == "cog":
        return
    if out.get("error") == "HOST_GONE" and out.get("watching") is True and out.get("last") in ("cog", None):
        return
    raise Refused("OTHER_BROWSER", OTHER_BROWSER_HINT)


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
    question: {"action": "fill", "site": ..., "choices": [user, ...]}, or {"action": "certificate", "site",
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
            size = {"certificate": "104x22", "send": "84x18"}.get(question["action"], "72x14")
            proc = subprocess.Popen(prompt_command(path, size), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    env=dict(os.environ, **{PROMPT_TOKEN_ENV: token}),
                                    stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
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
                    for extra in ("page", "expired", "provider", "via"):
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

    def seconds_left(self):
        return max(0, int(self.minutes * 60 - (time.monotonic() - self.used)))

    def close(self, why):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            self.session.close()
        note("lock", why)

    # --- requests ---
    def answer(self, req, peer=None, early=None):
        """The answer to one request; peer: the pid at the other end of the socket (only `certificate` uses it)."""
        op = req.get("op") if isinstance(req, dict) else None
        if self.closed:
            return {"ok": False, "code": "LOCKED"}
        if op != "status":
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
            if op == "lock":
                return {"ok": True, "lock": True}
            return {"ok": False, "code": "BAD_REQUEST"}
        except vault.VaultError as e:
            return {"ok": False, "code": e.code, "hint": e.hint}
        except Refused as e:
            return {"ok": False, "code": e.code, "hint": e.hint, "data": e.data}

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

    def fill(self, req):
        if not self.filling.acquire(blocking=False):
            raise Refused("BUSY", "The vault is already asking the person about a fill.")
        try:
            return self._fill(req)
        except Refused as e:
            note("fill_refused", e.code)
            raise
        finally:
            self.filling.release()

    def _fill(self, req):
        b = Browser()
        not_the_other_browser(b)
        ids, current = b.tabs()
        tab = req.get("tab") or current
        if tab not in ids:
            raise Refused("NO_BROWSER", "The browser is not open.")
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
            raise Refused("NO_ENTRY_FOR_SITE", f"The vault has no password for {site} (exactly this address). "
                                               "The person adds one: osyr passwords add.", {"site": site})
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


def filled_path():
    return os.path.join(runtime(), "filled")


def mark_filled(origin):
    """Adds the origin to the list of sites the vault filled in this session (one per line; the session's runtime
    folder empties at logout). Refuses the fill if it cannot be written: the screen guard depends on it."""
    try:
        fd = os.open(filled_path(), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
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


def serve(v, srv):
    def handle(conn):
        with conn:
            try:
                pid, uid = peer(conn)
                if uid != os.getuid():
                    return
                conn.settimeout(PROMPT_WAIT + 30)
                f = conn.makefile("rwb")
                line = f.readline(LINE_MAX + 1)
                if not line or len(line) > LINE_MAX:
                    return
                try:
                    req = json.loads(line.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    req = None
                def early(d):
                    f.write(json.dumps(d).encode("utf-8") + b"\n")
                    f.flush()
                out = v.answer(req, peer=pid, early=early) if isinstance(req, dict) else {"ok": False, "code": "BAD_REQUEST"}
                f.write(json.dumps(out, ensure_ascii=False).encode("utf-8") + b"\n")
                f.flush()
                if out.get("lock"):
                    v.close("asked")
            except OSError:
                pass

    while not v.closed:
        try:
            c, _ = srv.accept()
        except socket.timeout:
            continue
        except OSError:
            return
        threading.Thread(target=handle, args=(c,), daemon=True).start()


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
