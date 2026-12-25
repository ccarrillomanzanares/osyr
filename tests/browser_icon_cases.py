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
        fh.write("subjectAltName=DNS:good.test,DNS:evil.test,DNS:mixed.test,DNS:rebind.test,IP:127.0.0.1,IP:127.0.0.2\n"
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
        os.environ["SSL_CERT_FILE"] = "/nonexistent"
        out, err, _ = got(png(), None)
        check("a certificate not of a known CA: refused", out is None and err == "TLS", err)
        os.environ["SSL_CERT_FILE"] = ctx_file
        for bad in ("http://good.test", "https://good.test/x", "https://a b", "file:///etc", "https://[::1]"):
            out, err, _ = got(png(), None, origin=bad)
            check(f"not an origin: {bad}", out is None and err == "BAD_ORIGIN", err)
        # the site's own address on another port is another site: a redirect there is refused
        I.public = real_public   # (here 127.0.0.1 is what it is: a local address)
        out, err, _ = got((302, {"Location": f"https://127.0.0.1:{port}/ok.ico"}, b""), None,
                          origin=f"https://127.0.0.1:{port}")
        check("a site that is a local address itself: fetched from it (the person's own network)", out is not None, err)
        out, err, _ = got((302, {"Location": f"https://127.0.0.1:{port + 1}/ok.ico"}, b""), None,
                          origin=f"https://127.0.0.1:{port}")
        I.public = lambda ip: ip == "127.0.0.1" or real_public(ip)
        check("a site that is an address: a redirect to the same address on another port is refused",
              out is None and err == "LOCAL_ADDRESS", err)
        # DNS rebinding: the name answers a public address first, a local one after; the connection goes to the
        # address checked, and the name is asked once
        asked, conns = [], []
        def rebinding(host, p, *a, **kw):
            if host == "rebind.test":
                asked.append(host)
                ip = "127.0.0.1" if len(asked) == 1 else "10.0.0.7"
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, p))]
            return gai(host, p, *a, **kw)
        real_cc = socket.create_connection
        socket.getaddrinfo = rebinding
        socket.create_connection = lambda addr, *a, **kw: (conns.append(addr[0]), real_cc(addr, *a, **kw))[1]
        try:
            out, err, _ = got(png(), None, origin=f"https://rebind.test:{port}")
        finally:
            socket.getaddrinfo, socket.create_connection = gai, real_cc
        check("DNS rebinding: the connection goes to the address checked; the name is asked once",
              out is not None and asked == ["rebind.test"] and conns == ["127.0.0.1"], (err, asked, conns))
    finally:
        socket.getaddrinfo, I.public = real_gai, real_public


def address_cases():
    """public(): a table of its own, whatever Python's version says"""
    no = ["10.1.2.3", "172.16.5.4", "192.168.1.1", "127.0.0.1", "169.254.1.1", "100.64.0.1", "0.0.0.0", "224.0.0.1",
          "255.255.255.255", "198.18.0.1", "192.0.2.1", "::1", "::", "fe80::1", "fec0::1", "fc00::1", "fd12::1",
          "ff02::1", "::ffff:10.0.0.1", "::ffff:127.0.0.1", "64:ff9b::a00:1", "64:ff9b::7f00:1", "2002:a00:1::1",
          "2001:db8::1", "2001::1", "64:ff9b:1::1", "not an address"]
    yes = ["1.1.1.1", "93.184.215.14", "2606:4700:4700::1111", "::ffff:1.1.1.1", "64:ff9b::101:101"]
    check("not public: private, loopback, link-local, CGNAT, multicast, unspecified, site-local fec0::/10, ULA, "
          "v4-mapped and NAT64 of a local IPv4, 6to4, documentation",
          not any(I.public(a) for a in no), [a for a in no if I.public(a)])
    check("public: plain public addresses, and NAT64 or v4-mapped of a public IPv4", all(I.public(a) for a in yes),
          [a for a in yes if not I.public(a)])


def _jpeg():
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (32, 32), (10, 200, 30)).save(out, "JPEG", quality=80)
    return out.getvalue()


def python_outside_usr():
    """The folders outside /usr that this Python needs to start and to find Pillow (a venv, as on the night test's
    machine). The decode's sandbox shows only /usr and the program's folder, which is all the image's Python needs."""
    dirs, path = {sys.prefix}, sys.executable
    while os.path.islink(path):
        dirs.add(os.path.dirname(os.path.dirname(path)))
        path = os.path.normpath(os.path.join(os.path.dirname(path), os.readlink(path)))
    try:
        import PIL
        dirs.add(os.path.dirname(os.path.dirname(PIL.__file__)))
    except ImportError:
        pass
    return sorted(d for d in dirs if d != "/usr" and not d.startswith("/usr/"))


# The fetch as a process: the program itself; with such a Python, the same main() with those folders added to its
# decode's sandbox (nothing else of it changes)
FETCH = [os.path.join(APP, "browser_icon.py")]
EXTRA = [a for d in python_outside_usr() for a in ("--ro-bind", d, d)]
if EXTRA:
    SHIM = ("import sys\n"
            "sys.path[:0] = %r\n"
            "import browser_icon as I\n"
            "plain = I.sandboxed\n"
            "def sandboxed(command):\n"
            "    argv = plain(command)\n"
            "    at = argv.index('--setenv')\n"
            "    return argv[:at] + %r + argv[at:]\n"
            "I.sandboxed = sandboxed\n" % (sys.path[:3], EXTRA))
    exec(SHIM)
    with open(os.path.join(HOME, "fetch.py"), "w") as f:
        f.write(SHIM + "sys.exit(I.main(sys.argv[1:]))\n")
    FETCH = [os.path.join(HOME, "fetch.py")]


def process_cases(port):
    """The real steps: fetch as its own process (an empty environment but the test's CA), decode in bubblewrap."""
    ROUTES["/favicon.ico"] = (200, {"Content-Type": "image/png"}, png())
    env = {"PATH": "/usr/bin:/bin", "SSL_CERT_FILE": os.path.join(PKI, "ca.pem")}
    p = subprocess.run([sys.executable, "-I", "-B", *FETCH, "fetch",
                        f"https://127.0.0.1:{port}"], capture_output=True, env=env, timeout=30)
    check("fetch as a process, decode in bubblewrap: 4096 bytes on stdout",
          p.returncode == 0 and len(p.stdout) == 4096, (p.returncode, p.stderr[-300:]))
    p = subprocess.run([sys.executable, "-I", "-B", *FETCH, "fetch",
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
    # the decode's own sandbox (I.sandboxed, the same function decode_apart uses): a child that reaches a local
    # server (it is listening) and sees the home prints "1 True"; in bubblewrap it must print "0 False"
    lsock = socket.socket()
    lsock.bind(("127.0.0.1", 0))
    lsock.listen(4)
    probe = ("import socket,os\ntry:\n socket.create_connection(('127.0.0.1',%d),timeout=2); net=1\n"
             "except OSError: net=0\nprint(net, os.path.exists(%r), sorted(os.environ))"
             % (lsock.getsockname()[1], HOME))
    bare = subprocess.run([sys.executable, "-I", "-c", probe], capture_output=True, text=True, timeout=30)
    p = subprocess.run(I.sandboxed([sys.executable, "-I", "-c", probe]), capture_output=True, text=True, timeout=30)
    lsock.close()
    check("the probe sees the network and the home without bubblewrap (so the check below can fail)",
          bare.stdout.startswith("1 True"), bare.stdout + bare.stderr[-200:])
    check("in the decode's bubblewrap: no network, no home, no environment",
          p.stdout.startswith("0 False ") and set(eval(p.stdout.split(" ", 2)[2])) <= {"LC_CTYPE", "PWD", "PATH"},
          (p.stdout, p.stderr[-300:]))
    for name, body in (("an ICO saying 65535x65535", ico_with(huge_png(65535, 65535))),
                       ("a PNG of 1.5 megapixels", huge_png(1500, 1000)),
                       ("a truncated WebP", png(32, 32, fmt="WEBP")[:40]),
                       ("SVG", b'<svg xmlns="http://www.w3.org/2000/svg"/>')):
        try:
            I.decode_apart(body)
            ok = False
        except I.IconError:
            ok = True
        check(f"the real bubblewrap decode: no icon from {name}", ok)
    try:
        I.decode_apart(png(), 0.1)
        ok = False
    except I.IconError as e:
        ok = str(e) == "OUR_TIMEOUT"
    check("a decode with no time left: our timeout (not the site's failure)", ok)
    # the limits each step sets on itself
    p = subprocess.run([sys.executable, "-I", "-c", "import sys,resource; sys.path.insert(0, %r); import browser_icon "
                        "as I; I.limit_self(); print(*[resource.getrlimit(r)[0] for r in (resource.RLIMIT_AS, "
                        "resource.RLIMIT_CPU, resource.RLIMIT_CORE, resource.RLIMIT_FSIZE)])" % APP],
                       capture_output=True, text=True, timeout=30)
    check("each step's limits: 256 MB, 6 s of CPU, no core file, no file written",
          p.stdout.split() == [str(256 << 20), "6", "0", "0"], p.stdout + p.stderr)


def worker_cases():
    import browser_app as B
    B.runtime_dir()   # (the application makes the session's folders, private)
    where = I.places()
    os.makedirs(where["runtime"], mode=0o700, exist_ok=True)
    calls = []

    def fake_fetch(origin, env):
        calls.append(origin)
        if "bad" in origin:
            return None, "HTTP_ERROR"
        if "slow" in origin:
            return None, "KILLED"
        if "late" in origin:
            return None, "OUR_TIMEOUT"
        return bytes(4096), None
    real = I.run_fetch
    I.run_fetch = fake_fetch
    try:
        I.worker(where, ["https://a.example", "https://bad.example"], False, {})
        secret = I.secret_of(where["cache"], make=False)
        k = I.key_of("https://a.example", secret)
        st = os.stat(os.path.join(where["cache"], k))
        sst = os.lstat(os.path.join(where["cache"], I.SECRET))
        import hashlib
        check("the worker writes the icon whole in the cache (0600), named by an HMAC with a secret of its own (0600)",
              oct(st.st_mode & 0o777) == "0o600" and st.st_size == 4096 and oct(sst.st_mode & 0o777) == "0o600"
              and k != hashlib.sha256(b"https://a.example").hexdigest()[:16]
              and "example" not in "".join(os.listdir(where["cache"])), os.listdir(where["cache"]))
        calls.clear()
        I.worker(where, ["https://a.example", "https://bad.example"], False, {})
        check("an icon in the cache is not fetched again within the week; a site's failure not again this session",
              calls == [], calls)
        I.worker(where, ["https://slow.example", "https://late.example"], False, {})
        calls.clear()
        I.worker(where, ["https://slow.example", "https://late.example"], False, {})
        check("a kill or a timeout of ours is not the site's failure: tried again",
              calls == ["https://slow.example", "https://late.example"], calls)
        old = time.time() - I.REFRESH - 60
        os.utime(os.path.join(where["cache"], k), (old, old))
        calls.clear()
        I.worker(where, ["https://a.example"], False, {})
        check("after a week it is fetched again", calls == ["https://a.example"], calls)
        calls.clear()
        I.worker(where, ["https://p.example"], True, {})
        check("the worker told there is a proxy fetches nothing", calls == [], calls)
        open(where["paused"], "w").close()
        I.worker(where, ["https://c.example"], False, {})
        check("nothing fetched while the history is paused", calls == [], calls)
        os.unlink(where["paused"])
        # a history clear while a fetch runs: nothing of before is written back (the secret changed)
        def clearing_fetch(origin, env):
            I.clear_cache(where)
            return bytes(4096), None
        I.run_fetch = clearing_fetch
        I.worker(where, ["https://during.example"], False, {})
        new = I.secret_of(where["cache"], make=False)
        check("a history cleared during a fetch: the icon is not written back (the clear-generation stamp)",
              [n for n in os.listdir(where["cache"]) if n != I.SECRET] == [] and new != secret,
              os.listdir(where["cache"]))
        I.run_fetch = fake_fetch
        real_max = I.CACHE_MAX
        I.CACHE_MAX = 3
        I.worker(where, [f"https://n{i}.example" for i in range(6)], False, {})
        I.CACHE_MAX = real_max
        check("the cache keeps at most CACHE_MAX icons (the oldest go)",
              len([n for n in os.listdir(where["cache"]) if n != I.SECRET]) == 3, os.listdir(where["cache"]))
        import fcntl
        fd = os.open(where["lock"], os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX)
        calls.clear()
        I.worker(where, ["https://d.example"], False, {})
        os.close(fd)
        check("one worker at a time (another holding the lock: this one does nothing)", calls == [], calls)
        # its files are never followed through a link
        target = os.path.join(HOME, "precious")
        open(target, "w").write("keep")
        os.unlink(where["failed"]) if os.path.lexists(where["failed"]) else None
        os.symlink(target, where["failed"])
        I.worker(where, ["https://bad2.example"], False, {})
        check("icons-failed as a link: not followed, its target untouched",
              open(target).read() == "keep" and os.path.islink(where["failed"]), open(target).read())
        os.unlink(where["failed"])
        os.unlink(where["lock"])
        os.symlink(target, where["lock"])
        try:
            I.worker(where, ["https://e.example"], False, {})
            ok = False
        except OSError:
            ok = True
        check("icons.lock as a link: refused", ok and open(target).read() == "keep")
        os.unlink(where["lock"])
    finally:
        I.run_fetch = real
    # a fetch that does not end is killed with its group at FETCH_KILL
    real_kill, real_file = I.FETCH_KILL, I.__file__
    I.FETCH_KILL = 1
    hang = os.path.join(HOME, "hang.py")
    with open(hang, "w") as fh:
        fh.write("import os, time\nos.system('sleep 30 &')\ntime.sleep(30)\n")
    I.__file__ = hang
    t0 = time.monotonic()
    data, why = I.run_fetch("https://a.example", {"PATH": "/usr/bin:/bin"})
    I.__file__, I.FETCH_KILL = real_file, real_kill
    check("a fetch that does not end is killed (its whole group) at the limit",
          data is None and why == "KILLED" and time.monotonic() - t0 < 5, (why, time.monotonic() - t0))
    check("one deadline: the decode has what is left of TOTAL_WAIT, the kill comes 2 s after",
          I.FETCH_KILL == I.TOTAL_WAIT + 2 and I.READ_WAIT < I.TOTAL_WAIT)
    # the real worker process: a history clear ends it (its own process group), and it writes nothing after
    mute = socket.socket()
    mute.bind(("127.0.0.1", 0))
    mute.listen(4)   # (accepts, never answers: the fetch waits in TLS)
    env = {"PATH": "/usr/bin:/bin", "HOME": HOME, "XDG_DATA_HOME": os.environ["XDG_DATA_HOME"], "XDG_RUNTIME_DIR": RUN}
    w = subprocess.Popen([sys.executable, "-I", "-B", os.path.join(APP, "browser_icon.py"), "worker",
                          json.dumps({"origins": [f"https://127.0.0.1:{mute.getsockname()[1]}"], "proxy": False})],
                         env=env, start_new_session=True, stderr=subprocess.PIPE)
    t0 = time.monotonic()
    while time.monotonic() - t0 < 10 and not os.path.exists(where["record"]):
        time.sleep(0.05)
    time.sleep(0.5)
    before = I.secret_of(where["cache"], make=False)
    t1 = time.monotonic()
    I.clear_cache(where)
    gone = w.wait(timeout=10)
    check("a history clear ends a running worker (its process group, checked as ours) and takes the lock",
          gone == -9 and time.monotonic() - t1 < 2 and os.listdir(where["cache"]) == [] and before,
          (gone, time.monotonic() - t1, os.listdir(where["cache"]), w.stderr.read()[-300:]))
    mute.close()
    # a record naming another process is not killed
    sleeper = subprocess.Popen(["sleep", "30"], start_new_session=True)
    I.write_whole(where["record"], f"{sleeper.pid} {I.start_time(sleeper.pid)}\n".encode())
    I.clear_cache(where)
    check("a record naming a process that is not a browser_icon worker: not killed", sleeper.poll() is None)
    sleeper.kill()
    sleeper.wait()


def strip_cases():
    import browser_app as B
    import browser_strip as S
    S.log = lambda line: None
    spawned = []
    real_popen = S.subprocess.Popen
    S.subprocess.Popen = lambda argv, **kw: spawned.append((argv, kw))
    try:
        cache = I.private_dir(S.icons_dir())
        a = "https://a.example/page?q=1"
        k = I.key_of(I.origin_of(a), I.secret_of(cache))
        I.write_whole(os.path.join(cache, k), bytes(range(256)) * 16)
        slots = [{"pin": False, "address": a, "title": "", "id": "aaaaaaaaaaaa", "tab": "t1"},
                 {"pin": False, "address": "http://plain.example/", "title": "", "id": "bbbbbbbbbbbb"}]
        copy = S.bar_copy(slots).decode()
        check("the bar's copy names the icon of an https site (c + its key), none for plain http",
              copy.split("\n")[1].split()[4] == "c" + k and copy.split("\n")[2].split()[4] == "-", copy)
        s = slots[0]
        S.pin(slots, s, {})
        psecret = I.secret_of(S.icons_dir(True), make=False)
        pk = I.key_of(I.origin_of(a), psecret)
        check("pinning copies the icon then in the cache for the pinned tab (its own store and secret, never fetched)",
              I.read_icon(os.path.join(S.icons_dir(True), pk)) == bytes(range(256)) * 16 and psecret
              and psecret != I.secret_of(cache, make=False)
              and S.bar_copy(slots).decode().split("\n")[1].split()[4] == "p" + pk, os.listdir(S.icons_dir(True)))
        I.write_whole(os.path.join(cache, k), bytes(4096))
        check("a later fetch does not change the pinned copy",
              I.read_icon(os.path.join(S.icons_dir(True), pk)) == bytes(range(256)) * 16)
        S.unpin(slots, s)
        S.pin(slots, s, {})
        check("pinning again copies again", I.read_icon(os.path.join(S.icons_dir(True), pk)) == bytes(4096))
        S.unpin(slots, s)
        S.pinned_icons(slots)
        check("the copy of a tab no longer pinned goes (its store's secret stays)",
              os.listdir(S.icons_dir(True)) == [I.SECRET], os.listdir(S.icons_dir(True)))
        os.environ["SECRET_SESSION_THING"] = "do-not-pass"
        S.fetch_icons([{"pin": False, "address": "https://new.example/", "tab": "t2"},
                       {"pin": False, "address": "https://notopen.example/"}])
        os.environ.pop("SECRET_SESSION_THING")
        job = json.loads(spawned[-1][0][-1]) if spawned else {}
        check("sync asks a worker (detached, its own session; the environment: paths only) for the open tabs' sites",
              spawned and spawned[-1][1].get("start_new_session") and job == {"origins": ["https://new.example"],
                                                                             "proxy": False}
              and set(spawned[-1][1]["env"]) <= {"PATH", "LANG", "HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR"},
              spawned[-1:])
        spawned.clear()
        open(B.history_paused_path(), "w").close()
        S.fetch_icons([{"pin": False, "address": "https://new2.example/", "tab": "t2"}])
        check("no worker while the history is paused", not spawned, spawned)
        os.unlink(B.history_paused_path())
        for var in ("https_proxy", "http_proxy", "HTTP_PROXY", "all_proxy"):
            os.environ[var] = "http://proxy.example:3128"
            S.fetch_icons([{"pin": False, "address": "https://new2.example/", "tab": "t2"}])
            os.environ.pop(var)
            check(f"no worker with a proxy ({var}): the session's environment decides, here", not spawned, spawned)
        src = open(I.__file__).read()
        check("the fetch itself no longer looks at an environment it does not have (no proxy check there)",
              "proxied()" not in src.split("def fetch(")[1].split("def fetch_bytes")[0])
        old_secret = I.secret_of(cache, make=False)
        os.makedirs(os.path.dirname(S.strip_path()), exist_ok=True)
        S.forget_unpinned()
        check("the history cleared or paused: the icon cache goes, its secret too (a new one next time); the pinned "
              "store stays", os.listdir(cache) == [] and I.secret_of(cache) != old_secret
              and I.SECRET in os.listdir(S.icons_dir(True)), os.listdir(cache))
    finally:
        S.subprocess.Popen = real_popen
    from osyr import zones, backup, shellguard
    check("the box does not see the icons (zones' HIDDEN)",
          zones.hidden(os.path.join(HOME, ".local/share/falken/browser/icons/cache/0123456789abcdef")) == "own"
          and zones.hidden(os.path.join(HOME, ".local/share/falken/browser/pinned-icons/x")) == "own")
    rel = ".local/share/falken/browser/icons/cache"
    check("backups leave the icon cache out (a cache folder inside a hidden one) and keep the pinned copies "
          "(backup.py unchanged: no text the assistant reads changes)",
          backup.left_out(rel, "cache", True)
          and not backup.left_out(".local/share/falken/browser/pinned-icons", "pinned-icons", True)
          and not backup.left_out(".local/share/falken/browser/pinned-icons/.secret", ".secret", False))
    for line in ("swaymsg exec 'python3 -I browser_icon.py fetch https://a.example'", "cat x | browser_icon.py decode",
                 "systemd-run --user python3 -I browser_icon.py worker '{}'"):
        r = shellguard.classify(line, cwd=HOME, home=HOME)
        check(f"the shell guard refuses {line!r} with the tab bar's own refusal",
              r.get("class") == "block" and r.get("code") == "USER_ONLY" and "tab bar" in r.get("reason", ""), r)
    r = shellguard.classify("python3 /usr/lib/falken/apps/browser/browser_icon.py worker '{}'", cwd=HOME, home=HOME)
    check("Python running the application's folder: refused by the rule before (unchanged)",
          r.get("class") == "block" and r.get("code") == "USE_OSYR_TOOL", r)


def main():
    ssl_files()
    port = serve()
    address_cases()
    fetch_cases(port)
    process_cases(port)
    worker_cases()
    strip_cases()
    print(f"{TOTAL[0] - len(FAILED)}/{TOTAL[0]} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
