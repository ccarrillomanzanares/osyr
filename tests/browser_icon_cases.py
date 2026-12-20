#!/usr/bin/env python3
"""OSYR — the browser's site icons (browser_icon.py, docs/BROWSER-PLAN.md 14.10) against a local https server with
a test CA: what is fetched and from where, redirects and addresses, sizes and time, the decoder on hostile pictures
(in bubblewrap too), the cache, a pinned tab's own copy, and the strip's copy for the bar.

Usage: tests/browser_icon_cases.py      (no image needed; openssl, Pillow and bubblewrap on the build machine)
"""
import contextlib
import http.server
import io
import json
import os
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib

import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
APP = os.path.join(OVERLAY, "lib", "falken", "apps", "browser")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-icon-"))
RUN = os.path.join(HOME, "run")
os.makedirs(RUN, mode=0o700)
os.chmod(HOME, 0o700)
for var in ("https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY", "OSYR_CHAT_SESSION", "FALKEN_REQUEST",
            "FALKEN_CALLER", "SWAYSOCK"):
    os.environ.pop(var, None)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=RUN, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"))
sys.dont_write_bytecode = True
sys.path[:0] = [os.path.join(OVERLAY, "lib", "falken"), APP, os.path.join(OVERLAY, "lib", "osyr")]

import browser_icon as I  # noqa: E402

FAILED, TOTAL = [], [0]


def check(name, ok, detail=""):
    TOTAL[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:700]}")


# --- A test CA and a server ---------------------------------------------------------------------------------------

PKI = os.path.join(HOME, "pki")
os.makedirs(PKI)


def ssl_files():
    def sh(*a):
        subprocess.run(a, check=True, capture_output=True, cwd=PKI, timeout=60)
    sh("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key", "-out", "ca.pem", "-days",
       "2", "-subj", "/CN=OSYR icon test CA", "-addext", "keyUsage=critical,keyCertSign,cRLSign",
       "-addext", "basicConstraints=critical,CA:TRUE")
    sh("openssl", "req", "-newkey", "rsa:2048", "-nodes", "-keyout", "srv.key", "-out", "srv.csr", "-subj",
       "/CN=good.test")
    with open(os.path.join(PKI, "ext.cnf"), "w") as fh:
        # (Python's default context checks strictly: the key identifiers and the leaf's own constraints are needed)
        fh.write("subjectAltName=DNS:good.test,DNS:evil.test,DNS:mixed.test,IP:127.0.0.1,IP:127.0.0.2\n"
                 "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
                 "extendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n")
    sh("openssl", "x509", "-req", "-in", "srv.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-CAcreateserial", "-out",
       "srv.pem", "-days", "2", "-extfile", "ext.cnf")


def png(w=16, h=16, rgba=(255, 0, 0, 128), frames=1, fmt="PNG", **kw):
    from PIL import Image
    im = Image.new("RGBA", (w, h), rgba)
    out = io.BytesIO()
    if frames > 1:
        im.save(out, fmt, save_all=True, append_images=[Image.new("RGBA", (w, h), (0, i % 255, 0, 255))
                                                         for i in range(frames - 1)], **kw)
    else:
        im.save(out, fmt, **kw)
    return out.getvalue()


def chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def huge_png(w, h):
    """A PNG that says it is w x h in a few bytes"""
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"\0" * 64)) + chunk(b"IEND", b"")


def ico_with(inner, w=0, h=0):
    """An ICO with one entry (w, h as its directory says: 0 is 256) holding `inner` (a PNG)"""
    head = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(inner), 6 + 16)
    return head + entry + inner


ROUTES = {}   # path: (status, headers, body or a callable(handler))


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    seen = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        Handler.seen.append((self.path, dict(self.headers)))
        status, headers, body = ROUTES.get(self.path.split("?")[0], (404, {}, b"no"))
        if callable(body):
            return body(self)
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)


def serve():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.handle_error = lambda *a: None   # (a client that stops reading, on purpose: no noise)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(os.path.join(PKI, "srv.pem"), os.path.join(PKI, "srv.key"))
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]


def drip(h):
    h.send_response(200)
    h.send_header("Content-Type", "image/x-icon")
    h.send_header("Content-Length", "1000")
    h.end_headers()
    try:
        for _ in range(40):
            h.wfile.write(b"\0")
            h.wfile.flush()
            time.sleep(0.25)
    except OSError:
        pass


def chunked(h, body):
    h.send_response(200)
    h.send_header("Content-Type", "image/png")
    h.send_header("Transfer-Encoding", "chunked")
    h.end_headers()
    for i in range(0, len(body), 4096):
        part = body[i:i + 4096]
        h.wfile.write(f"{len(part):x}\r\n".encode() + part + b"\r\n")
    h.wfile.write(b"0\r\n\r\n")


# --- The cases ----------------------------------------------------------------------------------------------------

def fetch_cases(port):
    real_gai, real_public = socket.getaddrinfo, I.public
    names = {"good.test": ["127.0.0.1"], "evil.test": ["10.0.0.5"], "mixed.test": ["127.0.0.1", "10.0.0.5"]}

    def gai(host, p, *a, **kw):
        if host in names:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, p)) for ip in names[host]]
        if host.replace(".", "").isdigit():
            return real_gai(host, p, *a, **kw)
        raise socket.gaierror("no such name")
    # (here 127.0.0.1 stands for a public address: the server is on it; 127.0.0.2 and 10.x stay what they are)
    socket.getaddrinfo, I.public = gai, (lambda ip: ip == "127.0.0.1" or real_public(ip))
    ctx_file = os.path.join(PKI, "ca.pem")
    os.environ["SSL_CERT_FILE"] = ctx_file
    good = f"https://good.test:{port}"

    def got(route, value, origin=good, decoder=I.decode):
        ROUTES["/favicon.ico"] = route if isinstance(route, tuple) else (200, {"Content-Type": "image/x-icon"}, route)
        Handler.seen.clear()
        t0 = time.monotonic()
        try:
            return I.fetch(origin, decoder=decoder), None, time.monotonic() - t0
        except I.IconError as e:
            return None, str(e), time.monotonic() - t0
    try:
        icon = png(16, 16, (255, 0, 0, 128))
        out, err, _ = got(icon, None)
        px = out[4 * (8 * 32 + 16):4 * (8 * 32 + 16) + 4] if out else b""
        check("a PNG icon: 32x32 premultiplied ARGB, 4096 bytes (B, G, R, A in memory here)",
              out is not None and len(out) == 4096 and px == bytes((0, 0, 128, 128)), (err, px))
        seen = Handler.seen[-1] if Handler.seen else ("", {})
        hdr = {k.lower(): v for k, v in seen[1].items()}
        check("the request: /favicon.ico, the fixed User-Agent, no cookie, no referrer, Host of the name",
              seen[0] == "/favicon.ico" and hdr.get("user-agent") == I.USER_AGENT and "cookie" not in hdr
              and "referer" not in hdr and hdr.get("host") == f"good.test:{port}", seen)
        out, err, _ = got(ico_with(png(48, 48), 48, 48), None)
        check("an ICO icon", out is not None and len(out) == 4096, err)
        out, err, _ = got(png(64, 64, frames=200, fmt="GIF", duration=10), None)
        check("a GIF of many frames: its first frame", out is not None, err)
        out, err, _ = got(png(32, 32, fmt="WEBP"), None)
        check("a WebP icon", out is not None, err)
        out, err, _ = got(_jpeg(), None)
        check("a JPEG icon", out is not None, err)
        cases = {
            "an ICO declaring 65535x65535": ico_with(huge_png(65535, 65535)),
            "a PNG declaring 65535x65535": huge_png(65535, 65535),
            "a PNG of 1.5 megapixels": huge_png(1500, 1000),
            "a truncated WebP": png(32, 32, fmt="WEBP")[:40],
            "SVG bytes called an icon": b'<svg xmlns="http://www.w3.org/2000/svg"><rect width="9" height="9"/></svg>',
            "a BMP (not one of the five)": png(16, 16, (0, 0, 255, 255), fmt="BMP"),
            "64 KB + 1": png() + b"\0" * (I.BYTES_MAX + 1 - len(png())),
            "10 MB": b"\x89PNG" + b"\0" * (10 << 20),
            "empty": b"",
        }
        for name, body in cases.items():
            out, err, _ = got(body, None)
            check(f"no icon from {name}", out is None and err, err)
        out, err, _ = got(png() + b"\0" * (I.BYTES_MAX - len(png())), None)
        check("exactly 64 KB: read", out is not None, err)
        out, err, _ = got((200, {"Content-Type": "image/png"}, lambda h: chunked(h, png() + b"\0" * 70000)), None)
        check("64 KB + more without a length (chunked): read stops, no icon", out is None and err == "TOO_BIG", err)
        for kind in ("text/html", "image/svg+xml", "text/plain"):
            out, err, _ = got((200, {"Content-Type": kind}, png()), None)
            check(f"no icon from a {kind} answer", out is None and err == "NOT_A_PICTURE", err)
        out, err, took = got((200, {}, drip), None)
        check("a slow drip: given up at 5 s", out is None and err == "TIMEOUT" and took < I.READ_WAIT + 1.5,
              (err, took))
        ROUTES["/ok.ico"] = (200, {"Content-Type": "image/png"}, png())
        redirects = {
            "to http": f"http://good.test:{port}/ok.ico",
            "to a name of a local address (10.x)": f"https://evil.test:{port}/ok.ico",
            "to a name with one local address of two": f"https://mixed.test:{port}/ok.ico",
            "to 127.0.0.2 (another address than the site)": f"https://127.0.0.2:{port}/ok.ico",
            "to javascript:": "javascript:alert(1)",
            "to a user name": f"https://x@good.test:{port}/ok.ico",
        }
        for name, to in redirects.items():
            out, err, _ = got((302, {"Location": to}, b""), None)
            check(f"a redirect {name}: refused", out is None and err in (
                "BAD_REDIRECT", "LOCAL_ADDRESS", "NOT_HTTPS"), err)
        out, err, _ = got((301, {"Location": "/ok.ico"}, b""), None)
        check("a redirect on the same site (https): followed", out is not None, err)
        for i in range(5):
            ROUTES[f"/r{i}"] = (302, {"Location": f"/r{i + 1}"}, b"")
        ROUTES["/r5"] = ROUTES["/ok.ico"]
        out, err, _ = got((302, {"Location": "/r3"}, b""), None)
        check("3 redirects: followed", out is not None, err)
        out, err, _ = got((302, {"Location": "/r0"}, b""), None)
        check("more than 3 redirects: refused", out is None and err == "TOO_MANY_REDIRECTS", err)
        out, err, _ = got(png(), None, origin=f"https://evil.test:{port}")
        check("a site whose name resolves to a local address: nothing fetched", out is None and err == "LOCAL_ADDRESS",
              err)
        out, err, _ = got(png(), None, origin=f"https://127.0.0.1:{port}")
        check("a site that is itself an address (the person's own network): fetched", out is not None, err)
        os.environ["https_proxy"] = "http://proxy.example:3128"
        out, err, _ = got(png(), None)
        os.environ.pop("https_proxy")
        check("with a proxy for https: nothing fetched (never around it)", out is None and err == "PROXY", err)
        os.environ["SSL_CERT_FILE"] = "/nonexistent"
        out, err, _ = got(png(), None)
        check("a certificate not of a known CA: refused", out is None and err == "TLS", err)
        os.environ["SSL_CERT_FILE"] = ctx_file
        for bad in ("http://good.test", "https://good.test/x", "https://a b", "file:///etc", "https://[::1]"):
            out, err, _ = got(png(), None, origin=bad)
            check(f"not an origin: {bad}", out is None and err == "BAD_ORIGIN", err)
    finally:
        socket.getaddrinfo, I.public = real_gai, real_public


def _jpeg():
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (32, 32), (10, 200, 30)).save(out, "JPEG", quality=80)
    return out.getvalue()


def process_cases(port):
    """The real steps: fetch as its own process (an empty environment but the test's CA), decode in bubblewrap."""
    ROUTES["/favicon.ico"] = (200, {"Content-Type": "image/png"}, png())
    env = {"PATH": "/usr/bin:/bin", "SSL_CERT_FILE": os.path.join(PKI, "ca.pem")}
    p = subprocess.run([sys.executable, "-I", "-B", os.path.join(APP, "browser_icon.py"), "fetch",
                        f"https://127.0.0.1:{port}"], capture_output=True, env=env, timeout=30)
    check("fetch as a process, decode in bubblewrap: 4096 bytes on stdout",
          p.returncode == 0 and len(p.stdout) == 4096, (p.returncode, p.stderr[-300:]))
    p = subprocess.run([sys.executable, "-I", "-B", os.path.join(APP, "browser_icon.py"), "fetch",
                        f"https://127.0.0.1:{port}"], capture_output=True, env={"PATH": "/usr/bin:/bin"}, timeout=30)
    check("fetch as a process with the system's CAs only: the test certificate refused",
          p.returncode == 1 and b"TLS" in p.stderr and not p.stdout, p.stderr[-300:])
    for name, body in (("a decompression bomb", ico_with(huge_png(65535, 65535))),
                       ("bytes of nothing", os.urandom(5000))):
        try:
            I.decode_apart(body)
            ok = False
        except I.IconError:
            ok = True
        check(f"decode in bubblewrap: no icon from {name}", ok)
    probe = ("import socket,os,sys\ntry:\n socket.create_connection(('1.1.1.1',53),timeout=2); net=1\n"
             "except OSError: net=0\nprint(net, os.path.exists(%r), sorted(os.environ))" % HOME)
    argv = [I.BWRAP, "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--ro-bind", "/usr", "/usr",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/bin", "/bin",
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--", sys.executable, "-I", "-c", probe]
    p = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    src = open(os.path.join(APP, "browser_icon.py")).read()
    check("the decode's bubblewrap (the same arguments): no network, no home, no environment",
          p.stdout.startswith("0 False ") and set(eval(p.stdout.split(" ", 2)[2])) <= {"LC_CTYPE", "PWD"} and '"--unshare-all", "--die-with-parent", "--new-session", '
          '"--clearenv"' in src, (p.stdout, p.stderr[-300:]))
    # the limits each step sets on itself
    p = subprocess.run([sys.executable, "-I", "-c", "import sys,resource; sys.path.insert(0, %r); import browser_icon "
                        "as I; I.limit_self(); print(*[resource.getrlimit(r)[0] for r in (resource.RLIMIT_AS, "
                        "resource.RLIMIT_CPU, resource.RLIMIT_CORE, resource.RLIMIT_FSIZE)])" % APP],
                       capture_output=True, text=True, timeout=30)
    check("each step's limits: 256 MB, 3 s of CPU, no core file, no file written",
          p.stdout.split() == [str(256 << 20), "3", "0", "0"], p.stdout + p.stderr)


def worker_cases():
    cache = os.path.join(HOME, "cache-test")
    failed = os.path.join(RUN, "icons-failed-test")
    lock = os.path.join(RUN, "icons.lock")
    paused = os.path.join(HOME, "paused")
    calls = []

    def fake_fetch(origin, env):
        calls.append(origin)
        if "bad" in origin:
            return None, "HTTP_ERROR"
        return bytes(4096), None
    real = I.run_fetch
    I.run_fetch = fake_fetch
    try:
        I.worker(cache, failed, lock, ["https://a.example", "https://bad.example"], paused, {})
        k = I.key_of("https://a.example")
        st = os.stat(os.path.join(cache, k))
        check("the worker writes the icon whole in the cache (0600, named by a hash, not the site)",
              oct(st.st_mode & 0o777) == "0o600" and st.st_size == 4096 and "example" not in "".join(os.listdir(cache)),
              os.listdir(cache))
        calls.clear()
        I.worker(cache, failed, lock, ["https://a.example", "https://bad.example"], paused, {})
        check("an icon in the cache is not fetched again within the week; a failure not again in this session",
              calls == [], calls)
        old = time.time() - I.REFRESH - 60
        os.utime(os.path.join(cache, k), (old, old))
        I.worker(cache, failed, lock, ["https://a.example"], paused, {})
        check("after a week it is fetched again", calls == ["https://a.example"], calls)
        open(paused, "w").close()
        calls.clear()
        I.worker(cache, failed, lock, ["https://c.example"], paused, {})
        check("nothing fetched while the history is paused", calls == [], calls)
        os.unlink(paused)
        real_max = I.CACHE_MAX
        I.CACHE_MAX = 3
        I.worker(cache, failed, lock, [f"https://n{i}.example" for i in range(6)], paused, {})
        I.CACHE_MAX = real_max
        check("the cache keeps at most CACHE_MAX icons (the oldest go)", len(os.listdir(cache)) == 3,
              os.listdir(cache))
        import fcntl
        fd = os.open(lock, os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX)
        calls.clear()
        I.worker(cache, failed, lock, ["https://d.example"], paused, {})
        os.close(fd)
        check("one worker at a time (another holding the lock: this one does nothing)", calls == [], calls)
    finally:
        I.run_fetch = real
    # a fetch that hangs is killed with its group at FETCH_KILL
    real_kill = I.FETCH_KILL
    I.FETCH_KILL = 1
    real_file = I.__file__
    hang = os.path.join(HOME, "hang.py")
    with open(hang, "w") as fh:
        fh.write("import os, time\nos.system('sleep 30 &')\ntime.sleep(30)\n")
    I.__file__ = hang
    t0 = time.monotonic()
    data, why = I.run_fetch("https://a.example", {"PATH": "/usr/bin:/bin"})
    I.__file__, I.FETCH_KILL = real_file, real_kill
    check("a fetch that does not end is killed (its whole group) at the limit",
          data is None and why == "KILLED" and time.monotonic() - t0 < 5, (why, time.monotonic() - t0))


def strip_cases():
    import browser_app as B
    import browser_strip as S
    S.log = lambda line: None
    spawned = []
    real_popen = S.subprocess.Popen
    S.subprocess.Popen = lambda argv, **kw: spawned.append((argv, kw))
    try:
        B.private_dir(S.icons_dir())
        a = "https://a.example/page?q=1"
        k = I.key_of(I.origin_of(a))
        I.write_whole(os.path.join(S.icons_dir(), k), bytes(range(256)) * 16)
        slots = [{"pin": False, "address": a, "title": "", "id": "aaaaaaaaaaaa", "tab": "t1"},
                 {"pin": False, "address": "http://plain.example/", "title": "", "id": "bbbbbbbbbbbb"}]
        copy = S.bar_copy(slots).decode()
        check("the bar's copy names the icon of an https site (c + its key), none for plain http",
              copy.split("\n")[1].split()[4] == "c" + k and copy.split("\n")[2].split()[4] == "-", copy)
        s = slots[0]
        S.pin(slots, s, {})
        pk = I.key_of(I.origin_of(a), True)
        check("pinning copies the icon then in the cache for the pinned tab (its own, never fetched)",
              I.read_icon(os.path.join(S.icons_dir(True), pk)) == bytes(range(256)) * 16
              and S.bar_copy(slots).decode().split("\n")[1].split()[4] == "p" + pk, os.listdir(S.icons_dir(True)))
        I.write_whole(os.path.join(S.icons_dir(), k), bytes(4096))
        check("a later fetch does not change the pinned copy",
              I.read_icon(os.path.join(S.icons_dir(True), pk)) == bytes(range(256)) * 16)
        S.unpin(slots, s)
        S.pin(slots, s, {})
        check("pinning again copies again", I.read_icon(os.path.join(S.icons_dir(True), pk)) == bytes(4096))
        S.unpin(slots, s)
        S.pinned_icons(slots)
        check("the copy of a tab no longer pinned goes", not os.listdir(S.icons_dir(True)))
        S.fetch_icons([{"pin": False, "address": "https://new.example/", "tab": "t2"},
                       {"pin": False, "address": "https://notopen.example/"}])
        job = json.loads(spawned[-1][0][-1]) if spawned else {}
        check("sync asks a worker (detached, its own session, an empty environment) for the open tabs' sites only",
              spawned and spawned[-1][1].get("start_new_session") and job.get("origins") == ["https://new.example"]
              and set(spawned[-1][1]["env"]) <= {"PATH", "LANG"}, spawned[-1:])
        spawned.clear()
        open(B.history_paused_path(), "w").close()
        S.fetch_icons([{"pin": False, "address": "https://new2.example/", "tab": "t2"}])
        check("no worker while the history is paused", not spawned, spawned)
        os.unlink(B.history_paused_path())
        os.environ["https_proxy"] = "http://proxy.example:3128"
        S.fetch_icons([{"pin": False, "address": "https://new2.example/", "tab": "t2"}])
        os.environ.pop("https_proxy")
        check("no worker with a proxy for https (it would go around it)", not spawned, spawned)
        S.SWAY = None
        os.makedirs(os.path.dirname(S.strip_path()), exist_ok=True)
        S.forget_unpinned()
        check("the history cleared or paused: the icon cache goes", not os.listdir(S.icons_dir()),
              os.listdir(S.icons_dir()))
    finally:
        S.subprocess.Popen = real_popen
    from osyr import zones
    check("the box does not see the icons (zones' HIDDEN)",
          zones.hidden(os.path.join(HOME, ".local/share/falken/browser/icons/0123456789abcdef")) == "own"
          and zones.hidden(os.path.join(HOME, ".local/share/falken/browser/pinned-icons/x")) == "own")


def main():
    ssl_files()
    port = serve()
    fetch_cases(port)
    process_cases(port)
    worker_cases()
    strip_cases()
    print(f"{TOTAL[0] - len(FAILED)}/{TOTAL[0]} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
