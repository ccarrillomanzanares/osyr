"""The browser's site icons for its tab bar (docs/BROWSER-PLAN.md 14.10): https://<site>/favicon.ico of a site a tab
COMMITTED, made into a 32x32 picture the bar draws as it is (4096 bytes of premultiplied ARGB, cairo's ARGB32 in this
computer's byte order). The bar never decodes anything; this program does, apart, with limits.

Three steps, three processes, each started with an empty environment:
- `worker ORIGIN...` (started by falken-tabs sync, detached, one at a time: icons.lock): for each origin not in the
  cache, runs `fetch`, killed at FETCH_KILL seconds with its process group, and writes what it gives, whole, in the
  cache (0600). On any failure nothing is written (the bar keeps the site's letter tile) and the origin is not tried
  again in this session.
- `fetch ORIGIN`: GET https://<host>[:port]/favicon.ico. No cookies, no referrer, a fixed User-Agent; the name is
  resolved here and the connection made to the address checked (a public one: never this computer or a local
  network, unless the site itself is such an address), with the name for TLS (SNI, certificate checked with the
  system's bundle) and Host, so a second DNS answer cannot move it; at most REDIRECTS redirects, https only, each
  checked again; READ_WAIT seconds in all; at most BYTES_MAX bytes read (never trusting Content-Length). Not through
  a proxy: with one set for https, no icon is fetched (going around the person's proxy would show their address).
  Then the bytes go to `decode`, in bubblewrap with no network, no home and no environment (without bubblewrap,
  nothing is decoded), and its 4096 bytes come out on stdout.
- `decode`: Pillow, only ICO, PNG, GIF, JPEG and WebP (never SVG), the size read before the pixels (at most
  PIXELS_MAX), a decompression bomb an error, the first frame only.
Each step limits itself (address space, CPU seconds, open files, no core file, no file written by fetch or decode):
limits of the kernel's, not a sandbox for the fetch; the decode's bubblewrap is one.
"""
import errno
import hashlib
import http.client
import io
import ipaddress
import json
import os
import re
import resource
import secrets
import signal
import socket
import ssl
import stat
import subprocess
import sys
import time
import urllib.parse

SIZE = 32
ICON_BYTES = SIZE * SIZE * 4         # what the bar reads: exactly this many bytes
BYTES_MAX = 64 * 1024                # bytes of a favicon read at most
PIXELS_MAX = 1024 * 1024             # pixels of a picture decoded at most
REDIRECTS = 3
READ_WAIT = 5                        # seconds of the network part
TOTAL_WAIT = 6                       # seconds of fetch and decode together (the decode has what is left)
FETCH_KILL = TOTAL_WAIT + 2          # seconds after which the worker kills fetch's process group
MEMORY = 256 << 20                   # bytes of address space of fetch and decode
CPU_SECONDS = TOTAL_WAIT             # seconds of CPU of fetch and decode (each): a decode costs 0.12 s on the server
#  that builds OSYR (Python, the imports and Pillow, 20 Dec 2026), 3.3 s in the vm without KVM; the wall wait bounds
#  a decode to TOTAL_WAIT anyway, so a lower limit only failed slow machines
CACHE_MAX = 500                      # icons in the cache (the oldest go)
REFRESH = 7 * 24 * 3600              # an icon is fetched again at most this often
ORIGINS_MAX = 16                     # origins one worker takes
FORMATS = ["ICO", "PNG", "GIF", "JPEG", "WEBP"]
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit (KHTML, like Gecko)"
BWRAP = "/usr/bin/bwrap"
ORIGIN = re.compile(r"https://([a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?)(?::([1-9][0-9]{0,4}))?")


class IconError(Exception):
    pass


# --- Names ----------------------------------------------------------------------------------------------------------

def origin_of(address):
    """https://host[:port] of a committed https address (lower case, the port only when not 443), or None: no icon
    for a plain http site, an IPv6 address or anything else."""
    if not isinstance(address, str) or not address.lower().startswith("https://"):
        return None
    try:
        p = urllib.parse.urlsplit(address)
        port = p.port
    except ValueError:
        return None
    host = (p.hostname or "").lower()
    if not host or "@" in p.netloc:
        return None
    if ":" in host:
        return None   # (an IPv6 address written as the site: its letter tile, no icon)
    origin = f"https://{host}" + (f":{port}" if port and port != 443 else "")
    return origin if ORIGIN.fullmatch(origin) else None


SECRET = ".secret"   # beside the icons of a store: the key of its names


def secret_of(store, make=True):
    """A store's random secret (32 bytes as hex, 0600, a regular file of this user's, never through a link), made on
    first use; None when there is none and make is False. The names of the icons are an HMAC of the site with it: the
    cache is not a list anyone can test a site against (SHA-256 of a site would be). History clear makes a new one
    for the cache: the old names mean nothing any more."""
    path = os.path.join(store, SECRET)
    for _ in range(2):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        except FileNotFoundError:
            if not make:
                return None
            private_dir(store)
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            except FileExistsError:
                continue
            with os.fdopen(fd, "w") as fh:
                fh.write(secrets.token_hex(32) + "\n")
            continue
        except OSError:
            return None
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            raw = fh.read(100) if stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() else b""
        m = re.fullmatch(rb"([0-9a-f]{64})\n?", raw)
        return m.group(1).decode() if m else None
    return None


def key_of(origin, secret):
    """The file name of an origin's icon: 16 hex of HMAC-SHA-256 with the store's secret."""
    import hmac
    return hmac.new(secret.encode(), origin.encode(), hashlib.sha256).hexdigest()[:16]


def private_dir(path):
    """A folder of this user's only (0700), made if missing; never through a link."""
    missing, p = [], path
    while p and not os.path.isdir(p):
        missing.append(p)
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    for q in reversed(missing):      # (every folder made is 0700, not the last one only)
        try:
            os.mkdir(q, 0o700)
        except FileExistsError:
            pass
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise OSError(f"not a private folder: {os.path.basename(path)}")
    if stat.S_IMODE(st.st_mode) & 0o077:
        os.chmod(path, 0o700)
    return path


# --- Limits ---------------------------------------------------------------------------------------------------------

def limit_self(write_files=False):
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    if not write_files:
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))


def clean_env(extra=None):
    env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
    for k, v in (extra or {}).items():
        if v:
            env[k] = v
    return env


# --- decode ---------------------------------------------------------------------------------------------------------

def decode(data):
    """32x32 premultiplied ARGB (cairo's ARGB32, native byte order) of the first frame of an ICO, PNG, GIF, JPEG or
    WebP picture, or IconError."""
    import warnings
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = PIXELS_MAX
    warnings.simplefilter("error", Image.DecompressionBombWarning)
    if not data or len(data) > BYTES_MAX:
        raise IconError("SIZE")
    try:
        im = Image.open(io.BytesIO(data), formats=FORMATS)
        if im.format == "ICO":
            # (the entry closest above the size drawn, among the ones not too big; an entry's own size is checked
            # again below once it is chosen)
            sizes = [s for s in im.ico.sizes() if 0 < s[0] * s[1] <= PIXELS_MAX]
            if not sizes:
                raise IconError("TOO_BIG")
            im.size = min((s for s in sizes if min(s) >= SIZE), key=lambda s: s[0] * s[1], default=max(
                sizes, key=lambda s: s[0] * s[1]))
        w, h = im.size
        if not (0 < w and 0 < h and w * h <= PIXELS_MAX):
            raise IconError("TOO_BIG")
        im.load()   # (the first frame: never seeks further)
        if im.size[0] * im.size[1] > PIXELS_MAX:
            raise IconError("TOO_BIG")
        im = im.convert("RGBA")
        im.thumbnail((SIZE, SIZE), Image.LANCZOS)
        canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
        canvas.paste(im, ((SIZE - im.size[0]) // 2, (SIZE - im.size[1]) // 2))
    except IconError:
        raise
    except Exception as e:  # noqa: BLE001 (any fault of the decoder on the web's bytes: no icon)
        raise IconError(type(e).__name__)
    raw = canvas.tobytes()
    out = bytearray(ICON_BYTES)
    little = sys.byteorder == "little"
    for i in range(SIZE * SIZE):
        r, g, b, a = raw[4 * i:4 * i + 4]
        r, g, b = (r * a + 127) // 255, (g * a + 127) // 255, (b * a + 127) // 255
        out[4 * i:4 * i + 4] = bytes((b, g, r, a) if little else (a, r, g, b))
    return bytes(out)


def decode_main():
    limit_self()
    data = sys.stdin.buffer.read(BYTES_MAX + 1)
    try:
        out = decode(data)
    except IconError as e:
        print(f"no icon: {e}", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(out)
    return 0


def sandboxed(command):
    """The command in bubblewrap: no network, no home, no environment, only /usr read-only, a private /tmp and this
    program's folder."""
    here = os.path.dirname(os.path.abspath(__file__))
    argv = [BWRAP, "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--symlink", "usr/bin", "/bin", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    if not here.startswith("/usr/"):
        argv += ["--ro-bind", here, here]   # (the tests' tree)
    return argv + ["--setenv", "PATH", "/usr/bin", "--", *command]


def decode_apart(data, wait=TOTAL_WAIT):
    """`decode` in bubblewrap, within `wait` seconds (what is left of the fetch's own). Without bubblewrap, nothing
    is decoded."""
    if not os.access(BWRAP, os.X_OK):
        raise IconError("NO_SANDBOX")
    if wait <= 0.2:
        raise IconError("OUR_TIMEOUT")
    argv = sandboxed([sys.executable, "-I", "-B", os.path.abspath(__file__), "decode"])
    try:
        p = subprocess.run(argv, input=data, capture_output=True, timeout=wait, env=clean_env())
    except subprocess.TimeoutExpired:
        raise IconError("OUR_TIMEOUT")
    except OSError as e:
        raise IconError(type(e).__name__)
    if p.returncode != 0 or len(p.stdout) != ICON_BYTES:
        raise IconError("DECODE")
    return p.stdout


# --- fetch ----------------------------------------------------------------------------------------------------------

# Never connected to (unless the site itself is one of them): a table of its own, not only Python's is_global, whose
# answers change with the version
NOT_PUBLIC = [ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24",
    "192.0.2.0/24", "192.88.99.0/24", "192.168.0.0/16", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24",
    "224.0.0.0/4", "240.0.0.0/4", "255.255.255.255/32",
    "::/128", "::1/128", "::ffff:0:0/96", "::/96", "64:ff9b:1::/48", "100::/64", "2001::/23", "2001:db8::/32",
    "2002::/16", "3fff::/20", "5f00::/16", "fc00::/7", "fe80::/10", "fec0::/10", "ff00::/8")]
NAT64 = ipaddress.ip_network("64:ff9b::/96")


def public(ip):
    """Whether an address is one of the public internet's (IPv4 mapped in IPv6 and NAT64 as the IPv4 inside)."""
    try:
        a = ipaddress.ip_address(str(ip).split("%", 1)[0])
    except ValueError:
        return False
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    elif a.version == 6 and a in NAT64:
        a = ipaddress.IPv4Address(int(a) & 0xFFFFFFFF)
    if any(a in n for n in NOT_PUBLIC if n.version == a.version):
        return False
    return a.is_global


def resolve(host, port, site):
    """The address to connect to. A name must resolve to public addresses only (one local answer and the name is
    refused); so must an address written as such, unless it is the site's own origin (`site`: (host, port) of the
    first request: the same address on another port is another site), a page of the person's own network that they
    opened."""
    bare = host.strip("[]")
    try:
        ipaddress.ip_address(bare)
        literal = True
    except ValueError:
        literal = False
    if literal:
        if (bare, port) == (site[0].strip("[]"), site[1]) or public(bare):
            return bare
        raise IconError("LOCAL_ADDRESS")
    try:
        infos = socket.getaddrinfo(bare, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise IconError("NO_NAME")
    ips = [i[4][0] for i in infos]
    if not ips or not all(public(ip) for ip in ips):
        raise IconError("LOCAL_ADDRESS")
    return ips[0]


def get(url, deadline, context, site):
    """(status, headers, body) of one GET, connected to the checked address."""
    try:
        p = urllib.parse.urlsplit(url)
        host, port = (p.hostname or ""), p.port or 443
    except ValueError:
        raise IconError("BAD_REDIRECT")
    if p.scheme != "https" or not host or "@" in p.netloc:
        raise IconError("NOT_HTTPS")
    ip = resolve(host, port, site)
    left = deadline - time.monotonic()
    if left <= 0:
        raise IconError("TIMEOUT")
    try:
        raw = socket.create_connection((ip, port), timeout=left)
    except OSError:
        raise IconError("NO_CONNECTION")
    try:
        sock = context.wrap_socket(raw, server_hostname=host)
    except (ssl.SSLError, OSError) as e:
        raw.close()
        raise IconError("TLS" if isinstance(e, ssl.SSLError) else "NO_CONNECTION")
    try:
        conn = http.client.HTTPSConnection(host, port, timeout=left, context=context)
        conn.sock = sock
        path = p.path or "/"
        conn.putrequest("GET", path + (f"?{p.query}" if p.query else ""), skip_host=True,
                        skip_accept_encoding=True)
        conn.putheader("Host", p.netloc.lower())
        conn.putheader("User-Agent", USER_AGENT)
        conn.putheader("Accept", "image/*")
        conn.putheader("Connection", "close")
        conn.endheaders()
        resp = conn.getresponse()
        body = b""
        if resp.status == 200:
            while True:
                if deadline - time.monotonic() <= 0:
                    raise IconError("TIMEOUT")
                chunk = resp.read1(8192)   # (a read that never ends: the timer of fetch ends it)
                if not chunk:
                    break
                body += chunk
                if len(body) > BYTES_MAX:
                    raise IconError("TOO_BIG")
        return resp.status, resp.headers, body
    except (OSError, http.client.HTTPException, ValueError) as e:
        raise IconError("TIMEOUT" if isinstance(e, (socket.timeout, TimeoutError)) else "BAD_RESPONSE")
    finally:
        sock.close()


PROXY_VARS = ("https_proxy", "HTTPS_PROXY", "http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY")


def proxied(env=None):
    """Whether the session has a proxy (falken-tabs' environment: the worker's own is empty, so the decision is
    taken there and given to the worker)."""
    env = os.environ if env is None else env
    return any(env.get(v) for v in PROXY_VARS)


def out_of_time(signum, frame):
    raise IconError("TIMEOUT")


def fetch(origin, decoder=None):
    """The 4096 bytes of an origin's icon, or IconError. The network part READ_WAIT seconds, a timer's (a site that
    sends a byte now and then never holds it longer); the decode what is left of TOTAL_WAIT."""
    if not ORIGIN.fullmatch(origin or ""):
        raise IconError("BAD_ORIGIN")
    deadline = time.monotonic() + TOTAL_WAIT
    before = signal.signal(signal.SIGALRM, out_of_time)
    signal.setitimer(signal.ITIMER_REAL, READ_WAIT)
    try:
        body = fetch_bytes(origin)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
    if decoder:
        return decoder(body)
    return decode_apart(body, deadline - time.monotonic())


def fetch_bytes(origin):
    context = ssl.create_default_context()
    deadline = time.monotonic() + READ_WAIT
    url = origin + "/favicon.ico"
    first = urllib.parse.urlsplit(origin)
    site = (first.hostname or "", first.port or 443)
    for _ in range(REDIRECTS + 1):
        status, headers, body = get(url, deadline, context, site)
        if status in (301, 302, 303, 307, 308):
            to = urllib.parse.urljoin(url, headers.get("Location") or "")
            if not to.lower().startswith("https://"):
                raise IconError("BAD_REDIRECT")
            url = to
            continue
        if status != 200:
            raise IconError("HTTP_ERROR")
        kind = (headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if kind.startswith("text/") or "svg" in kind or "html" in kind:
            raise IconError("NOT_A_PICTURE")
        return body
    raise IconError("TOO_MANY_REDIRECTS")


def fetch_main(origin):
    limit_self()
    try:
        out = fetch(origin)
    except IconError as e:
        print(f"no icon: {e}", file=sys.stderr)
        return 1
    sys.stdout.buffer.write(out)
    return 0


# --- The cache and the worker ---------------------------------------------------------------------------------------

def write_whole(path, data):
    tmp = f"{path}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_icon(path):
    """The 4096 bytes of an icon file of this user's, or None."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_size != ICON_BYTES:
            return None
        data = fh.read(ICON_BYTES + 1)
    return data if len(data) == ICON_BYTES else None


def places(env=None):
    """The icon folders and files, from the session's HOME, XDG_DATA_HOME and XDG_RUNTIME_DIR (the same as the
    browser's: ~/.local/share/falken/browser, the box does not see it). The cache is icons/cache (a cache: never in
    a backup); the pinned tabs' copies are pinned-icons (kept with strip.json)."""
    env = os.environ if env is None else env
    home = env.get("HOME") or ""
    base = env.get("XDG_DATA_HOME") or (os.path.join(home, ".local", "share") if home else "")
    run = env.get("XDG_RUNTIME_DIR") or ""
    if not base.startswith("/") or not run.startswith("/"):
        raise OSError("no HOME or XDG_RUNTIME_DIR")
    data = os.path.join(base, "falken", "browser")
    runtime = os.path.join(run, "falken", "browser")
    return {"data": data, "cache": os.path.join(data, "icons", "cache"), "pinned": os.path.join(data, "pinned-icons"),
            "paused": os.path.join(data, "history-paused"), "runtime": runtime,
            "failed": os.path.join(runtime, "icons-failed"), "lock": os.path.join(runtime, "icons.lock"),
            "record": os.path.join(runtime, "icons.worker")}


def open_own(path, flags, mode=0o600):
    """A file of this user's, never through a link, never a FIFO waited on; a regular file or OSError."""
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, mode)
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
        os.close(fd)
        raise OSError(errno.EPERM, "not a file of this user's")
    return fd


def prune(cache):
    try:
        names = [n for n in os.listdir(cache) if re.fullmatch(r"[0-9a-f]{16}", n)]
    except OSError:
        return
    if len(names) <= CACHE_MAX:
        return
    names.sort(key=lambda n: os.lstat(os.path.join(cache, n)).st_mtime)
    for n in names[:len(names) - CACHE_MAX]:
        try:
            os.unlink(os.path.join(cache, n))
        except OSError:
            pass


def due(cache, key, failed):
    """Whether an icon should be fetched: not failed in this session, not fetched this week."""
    if key in failed:
        return False
    try:
        return time.time() - os.lstat(os.path.join(cache, key)).st_mtime > REFRESH
    except OSError:
        return True


def load_failed(path):
    try:
        fd = open_own(path, os.O_RDONLY)
    except OSError:
        return set()
    with os.fdopen(fd, "rb") as fh:
        return set(re.findall(r"^[0-9a-f]{16}$", fh.read(64 * 1024).decode("ascii", "replace"), re.M))


def note_failed(path, key):
    fd = open_own(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT)
    with os.fdopen(fd, "a", encoding="ascii") as fh:
        fh.write(key + "\n")


OURS = {"KILLED", "OUR_TIMEOUT", "NOT_STARTED"}   # (failures of this computer's, not the site's: tried again)


def run_fetch(origin, env):
    """`fetch` in its own process group, killed with it at FETCH_KILL seconds: (its 4096 bytes, None) or (None,
    why)."""
    argv = [sys.executable, "-I", "-B", os.path.abspath(__file__), "fetch", origin]
    try:
        p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             env=env, start_new_session=True)
    except OSError:
        return None, "NOT_STARTED"
    try:
        out, err = p.communicate(timeout=FETCH_KILL)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.communicate()
        return None, "KILLED"
    if p.returncode != 0 or len(out) != ICON_BYTES:
        m = re.search(rb"no icon: ([A-Za-z_]{1,40})", err)
        return None, m.group(1).decode() if m else f"EXIT_{p.returncode}"
    return out, None


def start_time(pid):
    """The start time of a process of this user's (/proc/PID/stat, field 22), or None."""
    try:
        st = os.stat(f"/proc/{pid}")
        if st.st_uid != os.getuid():
            return None
        with open(f"/proc/{pid}/stat", "rb") as fh:
            return int(fh.read(4096).rsplit(b")", 1)[1].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def worker(where, origins, proxy, env, log=None):
    """Fetches the icons of the origins that are due, one at a time; one worker at a time (icons.lock, its pid in
    icons.worker so that a history clear can end it). Before each write the cache's secret is read again: a history
    cleared meanwhile made a new one (or none yet), and nothing of before is written back."""
    import fcntl
    if proxy:
        return 0   # (the session has a proxy: going around it would show the person's address)
    private_dir(where["runtime"])
    fd = open_own(where["lock"], os.O_RDWR | os.O_CREAT)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0   # (another worker is at it; the next sync asks again)
        write_whole(where["record"], f"{os.getpid()} {start_time(os.getpid())}\n".encode())
        cache = private_dir(where["cache"])
        secret = secret_of(cache)
        if not secret:
            return 0
        done = 0
        for origin in origins[:ORIGINS_MAX]:
            if os.path.exists(where["paused"]):
                break   # (the history paused meanwhile: nothing more is kept)
            if not ORIGIN.fullmatch(origin):
                continue
            key = key_of(origin, secret)
            if not due(cache, key, load_failed(where["failed"])):
                continue
            data, why = run_fetch(origin, env)
            if os.path.exists(where["paused"]) or secret_of(cache, make=False) != secret:
                break   # (paused or cleared meanwhile)
            if data is None:
                if why not in OURS:
                    try:
                        note_failed(where["failed"], key)
                    except OSError:
                        pass   # (not a file of its own: no note, and the site is asked again next time)
                if log:
                    log(f"no site icon ({why})")
                continue
            write_whole(os.path.join(cache, key), data)
            done += 1
        prune(cache)
        return done
    finally:
        os.close(fd)


def end_worker(where):
    """History clear: ends a running worker (the one icons.worker names, if it is still that process of this
    user's, a browser_icon worker leading its own process group), then holds icons.lock while the cache goes. The
    caller clears under the lock it is given back (a file descriptor, or None when the lock could not be had)."""
    import fcntl
    try:
        fd = open_own(where["record"], os.O_RDONLY)
        with os.fdopen(fd, "rb") as fh:
            pid, started = (int(x) for x in fh.read(100).split()[:2])
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            argv = fh.read(8192).split(b"\0")
        if (start_time(pid) == started and os.getpgid(pid) == pid and b"worker" in argv
                and any(a.endswith(b"browser_icon.py") for a in argv)):
            os.killpg(pid, signal.SIGKILL)
    except (OSError, ValueError):
        pass
    try:
        private_dir(where["runtime"])
        lock = open_own(where["lock"], os.O_RDWR | os.O_CREAT)
    except OSError:
        return None
    for _ in range(60):   # (a worker ended above lets it go at once; one that was not ours, within 3 s)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return lock
        except OSError:
            time.sleep(0.05)
    os.close(lock)
    return None


def clear_cache(where):
    """The history cleared or paused: the cache goes whole, its secret too (the next one is new), and the session's
    failures. A worker running is ended first; the pinned tabs' copies stay."""
    lock = end_worker(where)
    try:
        for d in (where["cache"],):
            try:
                names = os.listdir(d)
            except OSError:
                names = []
            for n in names:
                try:
                    os.unlink(os.path.join(d, n))
                except IsADirectoryError:
                    pass
                except OSError:
                    pass
        try:
            os.unlink(where["failed"])
        except OSError:
            pass
    finally:
        if lock is not None:
            os.close(lock)


def main(argv):
    if argv[:1] == ["decode"] and len(argv) == 1:
        return decode_main()
    if argv[:1] == ["fetch"] and len(argv) == 2:
        return fetch_main(argv[1])
    if argv[:1] == ["worker"] and len(argv) == 2:
        # (falken-tabs gives the origins and its decision about a proxy; the paths come from the session's HOME,
        # XDG_DATA_HOME and XDG_RUNTIME_DIR; nothing else of its environment)
        try:
            job = json.loads(argv[1])
            where = places()
            env = clean_env()
            os.environ.clear()
            os.environ.update(env)
            limit_self(write_files=True)
            worker(where, [str(o) for o in job["origins"]], job["proxy"] is not False, env)
        except (ValueError, KeyError, TypeError, OSError) as e:
            print(f"browser_icon: {type(e).__name__}", file=sys.stderr)
            return 1
        return 0
    print("usage: browser_icon.py decode | fetch https://<host>[:port] | worker JOB", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
