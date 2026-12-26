"""osyr share — send files to a phone over the home wifi, and receive files from it.

    osyr share <files...> [--minutes N]   a QR code on the screen; the phone's camera opens it and
                                          the phone downloads the file (several: one zip)
    osyr share receive [--minutes N]      a QR code to a page where the phone picks files to send;
                                          they land in ~/Downloads/phone
    osyr share stop                       stops what is being shared now

No cable, no cloud, no application on the phone. How it is kept safe:
- Plain HTTP with a 128-bit random token in the address, not HTTPS: a phone refuses a self-signed
  certificate with a frightening warning (teaching the person to click through it), and no public
  certificate can be had for an address of the home network. What HTTP does not hide is covered by
  the rest: the token is the only way in, is new each time, and dies when the share ends; only the
  home subnet can reach the port; the share lasts minutes and ends after the one download.
- It listens on the home network's address only (osyr/lan.py: a private IPv4 address of the wifi or
  the cable), on a random port, and the firewall opens that port to that subnet only while it runs
  (/usr/lib/osyr/osyr-share-port, with sudo and no password; the kernel closes it by itself when its
  time is up, even if this program is killed). A public address is refused.
- OSYR does not know which networks are the person's home: it asks every time, naming the network
  (the wifi's name or "the cable") and every file. From the chat that question is the command's own
  (CONFIRM_REQUIRED), never answered with "always".
- It serves only the files named, opened once after the question: the address never maps to a path.
  Passwords and keys (zones.hidden) are refused.
- What is received is written only into ~/Downloads/phone, under a cleaned name that never replaces a
  file, with a size limit per file and in total and room left on the disk.
- tools.log keeps counts, sizes and durations; never names, addresses or the token.
"""
import argparse
import hashlib
import hmac
import http.server
import ipaddress
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import socketserver
import stat
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
import zipfile

from . import lan, trace, yesno, zones
from .result import Result, fail

DEFAULT_MINUTES, MAX_MINUTES = 10, 60
MAX_FILES = 100
RECEIVE_FILE_MAX = 4 * 1024 ** 3          # one file from the phone (a long video)
RECEIVE_TOTAL_MAX = 8 * 1024 ** 3         # all of one 'share receive'
RECEIVE_KEEP_FREE = 1024 ** 3             # never fill the disk: this much stays free
RECEIVE_MAX_FILES = 500
BAD_MAX = 50                              # requests with a wrong address: then it stops (someone is guessing)
CONNECTIONS_MAX = 8
CHUNK = 256 * 1024
HELPER = os.environ.get("OSYR_SHARE_PORT_CMD") or "/usr/lib/osyr/osyr-share-port"   # (tests: a fake one)
WINDOW_TITLE = "Share with phone"


class ShareError(Exception):
    def __init__(self, code, text, hint=None):
        super().__init__(text)
        self.code, self.text, self.hint = code, text, hint


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def home():
    return os.path.realpath(os.path.expanduser("~"))


def short(p):
    h = home()
    return "~" + p[len(h):] if p == h or p.startswith(h + "/") else p


def runtime_dir():
    # (never a name of its own in the shared /tmp: another user could make that folder first and read the address)
    d = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "osyr", "share")
    try:
        os.makedirs(d, mode=0o700, exist_ok=True)
        st = os.lstat(d)
        if st.st_uid != os.getuid() or not stat.S_ISDIR(st.st_mode):
            raise PermissionError(f"{d} is not this user's folder")
        os.chmod(d, 0o700)
    except OSError as e:
        raise ShareError("SHARE_NO_RUNTIME", f"This session has no private runtime folder ({d}: "
                         f"{getattr(e, 'strerror', None) or e}): sharing needs one, to keep the address private.",
                         "Run osyr share in a terminal of the graphical session (logged in, not through su or sudo).")
    return d


def inbox():
    return os.path.join(home(), "Downloads", "phone")


# --- What is shared -----------------------------------------------------------------------------

def pick_files(names):
    """[(name shown, real path, size)] of the files to send; ShareError when one cannot go."""
    if not names:
        raise ShareError("USAGE", "Name the files to send: osyr share <files...>")
    if len(names) > MAX_FILES:
        raise ShareError("SHARE_TOO_MANY", f"At most {MAX_FILES} files at a time.")
    out, seen = [], set()
    for n in names:
        p = os.path.realpath(os.path.expanduser(n))
        if zones.hidden(p) == "keys" or zones.hidden(p) == "own":
            raise ShareError("SHARE_SECRET", f"{n} is kept private by OSYR (passwords, keys or its own "
                                             "settings): it is not sent.")
        if zones.holds_private_key(p):
            raise ShareError("SHARE_SECRET", f"{n} is a private key: it is not sent.")
        if not os.path.exists(p):
            raise ShareError("SHARE_NOT_FOUND", f"{n}: no such file.", "Find it first: osyr files find <words>")
        if os.path.isdir(p):
            raise ShareError("SHARE_NOT_FILE", f"{n} is a folder: name the files in it.",
                             "List them: osyr files list <folder>")
        if not os.path.isfile(p) or not os.access(p, os.R_OK):
            raise ShareError("SHARE_NOT_FILE", f"{n} cannot be read.")
        if p in seen:
            continue
        seen.add(p)
        out.append((os.path.basename(p), p, os.path.getsize(p)))
    return out


def network_name(iface):
    """The wifi's name, "the cable", or the interface: what the person recognises as their network."""
    if iface == "lo":
        return "this computer only (test)"
    try:
        from . import net
        for d in net.wifi_devices(net.iwd_objects() or {}):
            if d["name"] == iface and d.get("ssid"):
                return f'the wifi "{d["ssid"]}"'
    except Exception:
        pass
    if os.path.exists(f"/sys/class/net/{iface}/wireless"):
        return f"the wifi ({iface})"
    return f"the cable ({iface})"


def confirm_token(kind, files, where, minutes):
    parts = [kind, where["network"], where["iface"], str(minutes)]
    for name, p, size in files:
        try:
            mtime = str(int(os.stat(p).st_mtime))
        except OSError:
            mtime = "?"
        parts += [p, str(size), mtime]
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:12]


def question(kind, files, where, minutes):
    net = f'{network_name(where["iface"])} ({where["network"]})'
    if kind == "send":
        listed = "\n".join(f"  {short(p)} ({human(size)})" for _, p, size in files[:20])
        more = f"\n  ... and {len(files) - 20} more" if len(files) > 20 else ""
        what = (f"Send to a phone on {net}, for {minutes} minutes or until it is downloaded:\n{listed}{more}\n"
                + ("They go as one zip file. " if len(files) > 1 else "")
                + "Anyone on this network who sees the QR code can download "
                + ("them." if len(files) > 1 else "it."))
    else:
        what = (f"Receive files from a phone on {net}, for {minutes} minutes, into {short(inbox())}.\n"
                "Anyone on this network who sees the QR code can send files to this computer.")
    return what + "\nIs this your home or a network you trust?"


def asked(args, token, text, data):
    """None if the person said yes; otherwise the Result to give back (as app.confirmed)."""
    if getattr(args, "confirm", None) == token:
        return None
    if not args.json and sys.stdin.isatty() and getattr(args, "confirm", None) is None:
        print(text)
        try:
            ans = yesno.typed("Continue? [y/N] ").strip().lower()
        except EOFError:
            ans = ""
        if yesno.yes(ans):
            return None
        return fail("CANCELLED", text="Nothing was shared.")
    return Result(False, "CONFIRM_REQUIRED", data, text, confirm=token, text=text)


# --- The firewall ----------------------------------------------------------------------------------

def firewall(*words):
    """Runs the helper with sudo and no password; its JSON, or ShareError."""
    from . import security
    cmd = shlex.split(HELPER) if os.environ.get("OSYR_SHARE_PORT_CMD") else [security.SUDO, "-n", HELPER]
    try:
        p = subprocess.run([*cmd, *words], capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
        out = json.loads((p.stdout or "").strip().splitlines()[-1]) if p.stdout.strip() else {}
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired) as e:
        raise ShareError("SHARE_FIREWALL", f"Could not open the firewall: {type(e).__name__}.")
    if p.returncode != 0 or not out.get("ok"):
        raise ShareError("SHARE_FIREWALL", "Could not open the firewall: " + str(out.get("error") or p.stderr.strip()
                                                                                    or f"exit {p.returncode}"),
                         "Check it: osyr net firewall")
    return out


# --- The server ------------------------------------------------------------------------------------

class Share:
    """What one share serves, and how it is going. Threads of the server touch it under `lock`."""

    def __init__(self, kind, files, allowed, minutes):
        self.kind, self.allowed = kind, ipaddress.ip_network(allowed, strict=False)
        self.token = secrets.token_urlsafe(16)    # 128 random bits
        self.files = []                           # [(name, fd, size)], opened once, after the question
        for name, p, size in files:
            fd = os.open(p, os.O_RDONLY | os.O_CLOEXEC)
            self.files.append((name, fd, os.fstat(fd).st_size))
        self.deadline = time.monotonic() + minutes * 60
        self.started = time.monotonic()
        self.done = threading.Event()
        self.lock = threading.Lock()
        self.why = None                           # how it ended: DOWNLOADED, EXPIRED, STOPPED, PROBED...
        self.bad = self.downloads = self.received = self.received_bytes = self.sent_bytes = 0
        self.connections = 0
        self.inbox_fd = None                      # receive: ~/Downloads/phone, opened once (ready_inbox)
        self.pending = 0                          # receive: bytes promised to uploads and not written yet
        self.temps = set()                        # receive: the .part files of uploads under way

    def finish(self, why):
        with self.lock:
            if not self.why:
                self.why = why
        self.done.set()

    def close(self):
        """The files and the folder let go of, and the .part files of uploads cut off by the end removed.
        A request still under way reads or writes through these descriptors: they are closed only when
        none is (it sees `done` and stops within moments), else left to the end of the process, so that
        their numbers never become another file's."""
        if self.inbox_fd is not None:
            with self.lock:
                temps, self.temps = list(self.temps), set()
            for t in temps:
                try:
                    os.unlink(t, dir_fd=self.inbox_fd)
                except OSError:
                    pass
        end = time.monotonic() + 5
        while self.connections and time.monotonic() < end:
            time.sleep(0.05)
        if self.connections:
            return
        for _, fd, _ in self.files:
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
        self.files = [(n, -1, size) for n, _, size in self.files]
        if self.inbox_fd is not None:
            try:
                os.close(self.inbox_fd)
            except OSError:
                pass
            self.inbox_fd = None

    @property
    def zip_name(self):
        return "osyr-files.zip"


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, addr, share):
        self.share = share
        super().__init__((addr, 0), Handler)

    def process_request(self, request, client_address):
        with self.share.lock:
            busy = self.share.connections >= CONNECTIONS_MAX
            if not busy:
                self.share.connections += 1
        if busy:
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self.share.lock:
                self.share.connections -= 1


class _Count:
    """A write-only stream that counts what goes through (zipfile writes into the socket)."""

    def __init__(self, out):
        self.out, self.n = out, 0

    def write(self, b):
        self.out.write(b)
        self.n += len(b)
        return len(b)

    def flush(self):
        self.out.flush()


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Send to OSYR</title>
<style nonce="{nonce}">body{{font:18px sans-serif;margin:1.5em;max-width:32em}}button,input{{font-size:1.1em;margin:.5em 0}}
#log{{white-space:pre-wrap}}</style></head><body>
<h1>Send files to the computer</h1>
<p>Choose photos or files, then press Send. They arrive in Downloads/phone.</p>
<input type="file" id="f" multiple><br><button id="send">Send</button> <button id="end">Finish</button>
<p id="log"></p>
<script nonce="{nonce}">
const log = t => document.getElementById('log').textContent += t + '\\n';
document.getElementById('send').onclick = async () => {{
  for (const f of document.getElementById('f').files) {{
    log('Sending ' + f.name + '...');
    try {{
      const r = await fetch('up?name=' + encodeURIComponent(f.name), {{method: 'PUT', body: f}});
      const j = await r.json();
      log(j.ok ? 'Arrived: ' + j.name : 'Not sent: ' + j.error);
    }} catch (e) {{ log('Not sent: the computer stopped answering.'); }}
  }}
}};
document.getElementById('end').onclick = async () => {{
  try {{ await fetch('done', {{method: 'POST'}}); }} catch (e) {{}}
  log('Finished. You can close this page.');
}};
</script></body></html>
"""


def safe_name(raw):
    """A name from the phone, made safe to write in one folder: no folders, no control characters,
    no leading dot, at most 150 bytes; "file" when nothing is left."""
    name = unicodedata.normalize("NFC", str(raw or "")).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*\0')
    name = name.strip().lstrip(".").strip()
    stem, ext = os.path.splitext(name)
    if len(ext.encode()) > 16:
        stem, ext = name, ""
    while len((stem + ext).encode()) > 150:
        stem = stem[:-1]
    name = (stem + ext).strip()
    return name if name and name not in (".", "..") else "file"


def unique_into(dfd, tmp, name):
    """Moves tmp to name in the folder dfd, or 'name (2)'... when that exists (never replaces a file):
    its name."""
    stem, ext = os.path.splitext(name)
    for i in range(1, 1000):
        cand = name if i == 1 else f"{stem} ({i}){ext}"
        try:
            os.link(tmp, cand, src_dir_fd=dfd, dst_dir_fd=dfd, follow_symlinks=False)
        except FileExistsError:
            continue
        os.unlink(tmp, dir_fd=dfd)
        return cand
    raise OSError("no free name")


TEMP_PREFIX, TEMP_SUFFIX = ".incoming-", ".part"
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def ready_inbox():
    """~/Downloads/phone, made if it is not there, opened once without following a link (every file
    is then written through this descriptor: a link put in its place later changes nothing); a link
    in place of either folder is refused. The .part files a share left behind are removed."""
    fds = []
    try:
        fds.append(os.open(home(), DIR_FLAGS))
        for d in ("Downloads", "phone"):
            try:
                os.mkdir(d, 0o700, dir_fd=fds[-1])
            except FileExistsError:
                pass
            try:
                fds.append(os.open(d, DIR_FLAGS, dir_fd=fds[-1]))
            except OSError:
                where = "~/Downloads" if d == "Downloads" else short(inbox())
                raise ShareError("SHARE_INBOX", f"{where} is a link or not a folder: files from the phone are "
                                                "not written there.")
        dfd = fds.pop()
    finally:
        for fd in fds:
            os.close(fd)
    for n in os.listdir(dfd):
        if n.startswith(TEMP_PREFIX) and n.endswith(TEMP_SUFFIX):
            try:
                os.unlink(n, dir_fd=dfd)
            except OSError:
                pass
    return dfd


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "osyr"
    sys_version = ""
    timeout = 60

    def log_message(self, *a):  # (never the phone's address or the path: nothing is printed)
        pass

    def allowed(self):
        try:
            return ipaddress.ip_address(self.client_address[0]) in self.server.share.allowed
        except ValueError:
            return False

    def route(self):
        """The part of the path after the token, or None when the token is not the share's."""
        share = self.server.share
        path = urllib.parse.urlsplit(self.path).path
        parts = path.split("/")
        if len(parts) < 2 or not hmac.compare_digest(parts[1].encode(), share.token.encode()):
            return None
        return "/".join(parts[2:])

    def refuse(self, code=404):
        share = self.server.share
        with share.lock:
            share.bad += 1
            too_many = share.bad >= BAD_MAX
        try:
            self.send_response(code)
            self.send_header("Content-Length", "0")
            self.end_headers()
        except OSError:
            pass
        if too_many:
            share.finish("PROBED")

    def common_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")

    def do_HEAD(self):
        self.do_GET(head=True)

    def do_GET(self, head=False):
        share = self.server.share
        rest = self.route() if self.allowed() else None
        if rest is None or share.done.is_set():
            return self.refuse(403 if not self.allowed() else 404)
        if share.kind == "receive":
            if rest != "":
                return self.refuse()
            nonce = secrets.token_urlsafe(12)
            body = PAGE.format(nonce=nonce).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy", f"default-src 'none'; script-src 'nonce-{nonce}'; "
                                                        f"style-src 'nonce-{nonce}'; connect-src 'self'")
            self.common_headers()
            self.end_headers()
            if not head:
                self.wfile.write(body)
            return
        if rest != "":
            return self.refuse()
        if len(share.files) == 1:
            self.send_one(share, head)
        else:
            self.send_zip(share, head)

    def disposition(self, name):
        ascii_name = re.sub(r'[^A-Za-z0-9._ -]', "_", name) or "file"
        return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{urllib.parse.quote(name)}"

    def send_one(self, share, head):
        name, fd, size = share.files[0]
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", self.disposition(name))
        self.common_headers()
        self.end_headers()
        if head:
            return
        sent = 0
        try:
            while sent < size and not share.done.is_set():
                chunk = os.pread(fd, min(CHUNK, size - sent), sent)
                if not chunk:
                    break
                self.wfile.write(chunk)
                sent += len(chunk)
            self.wfile.flush()
        except OSError:
            pass
        with share.lock:
            share.sent_bytes += sent
        if sent == size:
            with share.lock:
                share.downloads += 1
            share.finish("DOWNLOADED")

    def send_zip(self, share, head):
        self.send_response(200)
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Disposition", self.disposition(share.zip_name))
        self.common_headers()
        self.end_headers()
        if head:
            return
        out = _Count(self.wfile)
        complete = False
        try:
            used = set()
            with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED, allowZip64=True) as zf:
                for name, fd, size in share.files:
                    stem, ext = os.path.splitext(name)
                    arc, i = name, 2
                    while arc in used:
                        arc, i = f"{stem} ({i}){ext}", i + 1
                    used.add(arc)
                    st = os.fstat(fd)
                    info = zipfile.ZipInfo(arc, time.localtime(max(st.st_mtime, 315532800))[:6])
                    info.file_size = size
                    info.compress_type = zipfile.ZIP_STORED
                    with zf.open(info, "w", force_zip64=size > 0x7FFFFFFF) as w:
                        off = 0
                        while off < size:
                            if share.done.is_set():
                                raise OSError("stopped")
                            chunk = os.pread(fd, min(CHUNK, size - off), off)
                            if not chunk:
                                raise OSError("the file got shorter")
                            w.write(chunk)
                            off += len(chunk)
            self.wfile.flush()
            complete = True
        except (OSError, ValueError, RuntimeError):
            pass
        with share.lock:
            share.sent_bytes += out.n
        if complete:
            with share.lock:
                share.downloads += 1
            share.finish("DOWNLOADED")

    def answer(self, code, data):
        body = json.dumps(data).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.common_headers()
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass

    def do_POST(self):
        share = self.server.share
        rest = self.route() if self.allowed() else None
        if rest is None or share.kind != "receive" or share.done.is_set() or rest != "done":
            return self.refuse()
        self.answer(200, {"ok": True})
        share.finish("FINISHED")

    def do_PUT(self):
        share = self.server.share
        rest = self.route() if self.allowed() else None
        if rest is None or share.kind != "receive" or share.done.is_set():
            return self.refuse()
        url = urllib.parse.urlsplit(self.path)
        if rest != "up":
            return self.refuse()
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self.answer(411, {"ok": False, "error": "the size of the file is missing"})
        if length < 0 or self.headers.get("Transfer-Encoding"):
            return self.answer(400, {"ok": False, "error": "not a plain upload"})
        raw = urllib.parse.parse_qs(url.query).get("name", [""])[0]
        name = safe_name(raw)
        with share.lock:
            room_total = RECEIVE_TOTAL_MAX - share.received_bytes
            too_many = share.received >= RECEIVE_MAX_FILES
            if not too_many and length <= min(RECEIVE_FILE_MAX, room_total):
                share.received_bytes += length      # (kept for it while it arrives)
        if too_many:
            return self.answer(413, {"ok": False, "error": "too many files"})
        if length > RECEIVE_FILE_MAX or length > room_total:
            return self.answer(413, {"ok": False, "error": f"too big (at most {human(min(RECEIVE_FILE_MAX, room_total))})"})
        dfd = share.inbox_fd
        got, final, tmp = 0, None, None
        # The room on the disk, counting what the uploads under way have still to write (several at once
        # must not go under the floor together)
        with share.lock:
            try:
                st = os.fstatvfs(dfd)
                free = st.f_bavail * st.f_frsize
            except (OSError, TypeError):
                free = 0
            full = free - share.pending - length < RECEIVE_KEEP_FREE
            if full:
                share.received_bytes -= length
            else:
                share.pending += length
                tmp = f"{TEMP_PREFIX}{secrets.token_hex(8)}{TEMP_SUFFIX}"
                share.temps.add(tmp)
        if full:
            return self.answer(507, {"ok": False, "error": "not enough room on the computer"})
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600,
                         dir_fd=dfd)
            with os.fdopen(fd, "wb") as f:
                while got < length and not share.done.is_set():
                    chunk = self.rfile.read(min(CHUNK, length - got))
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
                    with share.lock:
                        share.pending -= len(chunk)
            if got == length and not share.done.is_set():
                final = unique_into(dfd, tmp, name)
        except (OSError, TypeError):
            final = None
        finally:
            with share.lock:
                share.pending -= length - got
                share.temps.discard(tmp)
                if final is None:
                    share.received_bytes -= length
            if final is None:
                try:
                    os.unlink(tmp, dir_fd=dfd)
                except (OSError, TypeError):
                    pass
        if final is None:
            return self.answer(400, {"ok": False, "error": "the file did not arrive whole"})
        with share.lock:
            share.received += 1
        self.answer(200, {"ok": True, "name": final})


# --- One share, start to end -----------------------------------------------------------------------

def url_of(server, share):
    host, port = server.server_address[:2]
    return f"http://{host}:{port}/{share.token}/"


def terminal_qr(url):
    """The QR code in this terminal. The address goes to qrencode on its standard input: a command
    line is readable by every program (ps), and the token is the only key."""
    if shutil.which("qrencode"):
        subprocess.run(["qrencode", "-t", "ANSIUTF8", "-m", "2"], input=url.encode())


def url_file(url):
    """The address in a file only the person can read ($XDG_RUNTIME_DIR/osyr/share, 0700, the file
    0600), for the window: never on a command line."""
    path = os.path.join(runtime_dir(), f"url-{os.getpid()}-{secrets.token_hex(4)}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(url)
    return path


def window_qr(url, said, seconds):
    """A window with the QR code and the address (foot, as the chat's mail window), and the file that
    carries the address to it; (None, None) if there is no screen to show it on. The window closes by
    itself after `seconds`, should this program not be there to close it."""
    if not (os.environ.get("WAYLAND_DISPLAY") and shutil.which("foot") and shutil.which("qrencode")):
        return None, None
    path = url_file(url)
    script = ('qrencode -t ANSIUTF8 -m 2 < "$1"; printf "\\n%s\\n\\n%s\\n" "$(cat "$1")" "$2"; '
              'exec sleep "$3"')
    from . import a11y   # (the person's look and accessibility options, as every terminal of OSYR's)
    cmd = a11y.terminal("--title", WINDOW_TITLE, "--window-size-chars=60x36")
    try:
        return subprocess.Popen(cmd + ["-e", "sh", "-c", script, "sh", path, said, str(int(seconds))],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True), path
    except OSError:
        os.unlink(path)
        return None, None


def pid_file():
    return os.path.join(runtime_dir(), f"{os.getpid()}.pid")


def start_time(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return f.read().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def serve(server, share, window_text, foreground):
    """Serves until the download, the time limit, Ctrl+C or 'osyr share stop'; then closes the
    port, the window and the files. Returns how it ended, and leaves its trace."""
    url = url_of(server, share)
    stop = lambda *_: share.finish("STOPPED")  # noqa: E731
    main = threading.current_thread() is threading.main_thread()
    old = signal.signal(signal.SIGTERM, stop) if main else None   # (osyr share stop)
    pidf = pid_file()
    win = win_file = None
    try:
        with open(pidf, "w") as f:
            f.write(f"{os.getpid()} {start_time(os.getpid())}\n")
        win, win_file = window_qr(url, window_text, max(0, share.deadline - time.monotonic()) + 60)
        if foreground:
            terminal_qr(url)
            print(f"\n{url}\n\n{window_text}\nWaiting... (Ctrl+C to stop)", flush=True)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.5}, daemon=True)
        thread.start()
        try:
            while not share.done.wait(0.5):
                if time.monotonic() >= share.deadline:
                    share.finish("EXPIRED")
        except KeyboardInterrupt:
            share.finish("STOPPED")
        server.shutdown()
    finally:
        if main:
            signal.signal(signal.SIGTERM, old)
        server.server_close()
        try:
            port = server.server_address[1]
            firewall("close", str(port))
        except (ShareError, IndexError):
            pass
        if win is not None:
            try:
                os.killpg(win.pid, signal.SIGTERM)
            except OSError:
                pass
        if win_file:
            try:
                os.unlink(win_file)
            except OSError:
                pass
        share.close()
        try:
            os.unlink(pidf)
        except OSError:
            pass
        share.why = share.why or "STOPPED"
        record(share)
    return share.why


def record(share):
    """The trace: counts, sizes and seconds only."""
    if share.kind == "send":
        detail = (f"files {len(share.files)} bytes {sum(s for _, _, s in share.files)} "
                  f"sent {share.sent_bytes} downloads {share.downloads} refused {share.bad}")
    else:
        detail = f"received {share.received} bytes {share.received_bytes} refused {share.bad}"
    trace.record(f"share {share.kind}", "ok" if share.why in ("DOWNLOADED", "FINISHED") else share.why.lower(),
                 f"SHARE_{share.why}", time.monotonic() - share.started, detail)


def detach():
    """Forks a process of its own that goes on serving (the chat waits for no one): True in it,
    False in the caller."""
    r, w = os.pipe()
    pid = os.fork()
    if pid:
        os.close(w)
        os.read(r, 1)  # (until the child has let go of the caller's terminal and pipes)
        os.close(r)
        os.waitpid(pid, 0)
        return False
    os.close(r)
    os.setsid()
    if os.fork():
        os._exit(0)
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(null, fd)
    os.close(null)
    os.write(w, b"x")
    os.close(w)
    return True


def start(kind, args, files):
    minutes = args.minutes
    if not 1 <= minutes <= MAX_MINUTES:
        return fail("USAGE", f"--minutes takes 1 to {MAX_MINUTES}.", text=f"--minutes takes 1 to {MAX_MINUTES}.")
    try:
        where = lan.current()
    except lan.LanError as e:
        return fail(e.code, "Connect to your home wifi first: osyr net status", text=e.text)
    background = args.json or not sys.stdin.isatty()
    if background and not (os.environ.get("WAYLAND_DISPLAY") and shutil.which("foot") and shutil.which("qrencode")):
        return fail("SHARE_NO_SCREEN", "Run osyr share in a terminal of the graphical session.",
                    text="There is no screen here to show the QR code on.")
    data = {"files": len(files), "minutes": minutes, "network": network_name(where["iface"])}
    token = confirm_token(kind, files, where, minutes)
    refusal = asked(args, token, question(kind, files, where, minutes), data)
    if refusal:
        return refusal
    share = server = None
    try:
        runtime_dir()   # (the address's private folder: a clear refusal here, not a traceback in serve)
        share = Share(kind, files, where["network"], minutes)
        if kind == "receive":
            share.inbox_fd = ready_inbox()
        server = Server(where["addr"], share)
        firewall("open", str(server.server_address[1]), str(minutes))
    except (ShareError, OSError) as e:
        if server:
            server.server_close()
        if share:
            share.close()
        if isinstance(e, ShareError):
            return fail(e.code, e.hint, text=e.text)
        return fail("SHARE_FAILED", None, {"error": type(e).__name__}, text=f"Could not start sharing: {e.strerror or e}")
    if kind == "send":
        said = (f"Scan this with the phone's camera (the phone on the same wifi). It downloads "
                f"{'the file' if len(files) == 1 else 'a zip with the ' + str(len(files)) + ' files'}; "
                f"this ends after the download or in {minutes} minutes.")
    else:
        said = (f"Scan this with the phone's camera (the phone on the same wifi), choose the files and press "
                f"Send. They arrive in {short(inbox())}. This ends with Finish or in {minutes} minutes.")
    if background:
        try:
            child = detach()
        except OSError as e:
            server.server_close()
            try:
                firewall("close", str(server.server_address[1]))
            except ShareError:
                pass
            share.close()
            return fail("SHARE_FAILED", None, {"error": type(e).__name__}, text="Could not start sharing.")
        if child:
            try:
                serve(server, share, said, False)
            finally:
                os._exit(0)
        server.server_close()
        share.close()
        text = ("A window shows a QR code: scan it with the phone's camera (on the same wifi). "
                + ("The phone downloads " + ("the file" if len(files) == 1 else "a zip with the files")
                   if kind == "send" else f"Files sent from the phone arrive in {short(inbox())}")
                + f". It stops by itself after {minutes} minutes" + (" or the download" if kind == "send" else "")
                + "; to stop it now: osyr share stop.")
        return Result(True, "SHARE_STARTED", data, text=text)
    why = serve(server, share, said, True)
    if kind == "send":
        if why == "DOWNLOADED":
            return Result(True, "OK", data, text="Downloaded. Sharing stopped.")
    else:
        data["received"] = share.received
        if share.received:
            return Result(True, "OK", data, text=f"{share.received} file(s) arrived in {short(inbox())}.")
    texts = {"EXPIRED": "Time is up: nothing more is shared.", "STOPPED": "Stopped.",
             "PROBED": "Stopped: something on the network was guessing addresses.",
             "FINISHED": "Finished: no file arrived."}
    return Result(True, f"SHARE_{why}", data, text=texts.get(why, "Stopped."))


def send(args):
    names = list(args.files or [])
    if names[:1] == ["receive"]:
        if len(names) > 1:
            return fail("USAGE", "osyr share receive [--minutes N]", text="'share receive' takes no file names.")
        return start("receive", args, [])
    if names == ["stop"]:
        return stop(args)
    try:
        files = pick_files(names)
    except ShareError as e:
        return fail(e.code, e.hint, text=e.text)
    return start("send", args, files)


def stop(args):
    n = 0
    try:
        folder = runtime_dir()
        names = os.listdir(folder)
    except (OSError, ShareError):
        names = []
    for name in names:
        if not name.endswith(".pid"):
            continue
        try:
            pid, started = open(os.path.join(folder, name)).read().split()
            if start_time(int(pid)) == started and int(pid) != os.getpid():
                os.kill(int(pid), signal.SIGTERM)
                n += 1
            elif start_time(int(pid)) is None:
                os.unlink(os.path.join(folder, name))  # (left by one that was killed)
        except (OSError, ValueError):
            continue
    if not n:
        return Result(True, "SHARE_NONE", {"stopped": 0}, text="Nothing is being shared.")
    return Result(True, "OK", {"stopped": n}, text="Stopped sharing.")


def register(sub):
    p = sub.add_parser("share", help="send files to a phone (a QR code; same wifi), or receive from it",
                       description="osyr share <files...> sends them to a phone on the home wifi; "
                                   "osyr share receive gets files from the phone into ~/Downloads/phone; "
                                   "osyr share stop ends it.")
    p.add_argument("files", nargs="*", help="the files to send, or 'receive', or 'stop'")
    p.add_argument("--minutes", type=int, default=DEFAULT_MINUTES, help="how long it lasts (default 10, at most 60)")
    p.add_argument("--confirm", default=None, help=argparse.SUPPRESS)
    p.set_defaults(func=send)
