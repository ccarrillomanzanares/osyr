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
READ_WAIT = 5                        # seconds for the whole fetch
FETCH_KILL = 8                       # seconds after which fetch (and its decode) is killed
DECODE_KILL = 4
MEMORY = 256 << 20                   # bytes of address space of fetch and decode
CPU_SECONDS = 3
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


def key_of(origin, pinned=False):
    """The file name of an origin's icon: 16 hex of SHA-256 (the cache does not name the sites in its file names)."""
    return hashlib.sha256(("pin " if pinned else "") .encode() + origin.encode()).hexdigest()[:16]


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


def decode_apart(data):
    """`decode` in bubblewrap: no network, no home, no environment, only /usr read-only and this program's folder."""
    if not os.access(BWRAP, os.X_OK):
        raise IconError("NO_SANDBOX")
    here = os.path.dirname(os.path.abspath(__file__))
    argv = [BWRAP, "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
            "--symlink", "usr/bin", "/bin", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    if not here.startswith("/usr/"):
        argv += ["--ro-bind", here, here]   # (the tests' tree)
    argv += ["--setenv", "PATH", "/usr/bin", "--", sys.executable, "-I", "-B", os.path.join(here, "browser_icon.py"),
             "decode"]
    try:
        p = subprocess.run(argv, input=data, capture_output=True, timeout=DECODE_KILL, env=clean_env())
    except (OSError, subprocess.TimeoutExpired) as e:
        raise IconError(type(e).__name__)
    if p.returncode != 0 or len(p.stdout) != ICON_BYTES:
        raise IconError("DECODE")
    return p.stdout


# --- fetch ----------------------------------------------------------------------------------------------------------

def public(ip):
    try:
        a = ipaddress.ip_address(str(ip).split("%", 1)[0])
    except ValueError:
        return False
    if getattr(a, "ipv4_mapped", None):
        a = a.ipv4_mapped
    return a.is_global and not a.is_multicast and not a.is_unspecified and not a.is_reserved


def resolve(host, port, site):
    """The address to connect to. A name must resolve to public addresses only (one local answer and the name is
    refused); so must an address written as such, unless it is the site's own (`site`: the first host), a page of
    the person's own network that they opened."""
    bare = host.strip("[]")
    try:
        ipaddress.ip_address(bare)
        if bare == site.strip("[]") or public(bare):
            return bare
        raise IconError("LOCAL_ADDRESS")
    except ValueError:
        pass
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


def proxied():
    return any(os.environ.get(v) for v in ("https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"))


def out_of_time(signum, frame):
    raise IconError("TIMEOUT")


def fetch(origin, decoder=None):
    """The 4096 bytes of an origin's icon, or IconError. READ_WAIT seconds in all, a timer's: a site that sends a
    byte now and then never holds it longer."""
    if not ORIGIN.fullmatch(origin or ""):
        raise IconError("BAD_ORIGIN")
    if proxied():
        raise IconError("PROXY")
    before = signal.signal(signal.SIGALRM, out_of_time)
    signal.setitimer(signal.ITIMER_REAL, READ_WAIT)
    try:
        body = fetch_bytes(origin)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)
    return (decoder or decode_apart)(body)


def fetch_bytes(origin):
    context = ssl.create_default_context()
    deadline = time.monotonic() + READ_WAIT
    url = origin + "/favicon.ico"
    site = urllib.parse.urlsplit(origin).hostname or ""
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


def due(cache, origin, failed):
    """Whether an origin's icon should be fetched: not tried and failed in this session, not fetched this week."""
    k = key_of(origin)
    if k in failed:
        return False
    try:
        return time.time() - os.lstat(os.path.join(cache, k)).st_mtime > REFRESH
    except OSError:
        return True


def load_failed(path):
    try:
        with open(path, encoding="ascii", errors="replace") as fh:
            return set(re.findall(r"^[0-9a-f]{16}$", fh.read(64 * 1024), re.M))
    except OSError:
        return set()


def run_fetch(origin, env):
    """`fetch` in its own process group, killed at FETCH_KILL seconds: its 4096 bytes or None."""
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


def worker(cache, failed_path, lock_path, origins, paused_path, env, log=None):
    """Fetches the icons of the origins that are due, one at a time; one worker at a time (the lock)."""
    import fcntl
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0   # (another worker is at it; the next sync asks again)
        os.makedirs(cache, mode=0o700, exist_ok=True)
        done = 0
        for origin in origins[:ORIGINS_MAX]:
            if os.path.exists(paused_path):
                break   # (the history paused meanwhile: nothing more is kept)
            failed = load_failed(failed_path)
            if not ORIGIN.fullmatch(origin) or not due(cache, origin, failed):
                continue
            data, why = run_fetch(origin, env)
            if data is None:
                with open(failed_path, "a", encoding="ascii") as fh:
                    fh.write(key_of(origin) + "\n")
                if log:
                    log(f"no site icon ({why})")
                continue
            if os.path.exists(paused_path):
                break
            write_whole(os.path.join(cache, key_of(origin)), data)
            done += 1
        prune(cache)
        return done
    finally:
        os.close(fd)


def main(argv):
    if argv[:1] == ["decode"] and len(argv) == 1:
        return decode_main()
    if argv[:1] == ["fetch"] and len(argv) == 2:
        return fetch_main(argv[1])
    if argv[:1] == ["worker"] and len(argv) == 2:
        # (the paths and origins come as one JSON argument from falken-tabs; the environment is empty)
        try:
            job = json.loads(argv[1])
            env = clean_env()
            os.environ.clear()
            os.environ.update(env)
            limit_self(write_files=True)
            worker(job["cache"], job["failed"], job["lock"], [str(o) for o in job["origins"]], job["paused"], env)
        except (ValueError, KeyError, TypeError, OSError) as e:
            print(f"browser_icon: {type(e).__name__}", file=sys.stderr)
            return 1
        return 0
    print("usage: browser_icon.py decode | fetch https://<host>[:port] | worker JOB", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
