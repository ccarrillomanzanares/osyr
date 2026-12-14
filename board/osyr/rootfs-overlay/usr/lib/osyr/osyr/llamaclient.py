"""How OSYR's programs reach the image's local model servers: through the model guard (osyr-llama-guard).

Since v0.60 llama-server listens only on unix sockets that the guard alone can open (docs/MULTIUSER-PLAN.md 2.5);
every program talks to the guard's sockets in /run/osyr-llama-guard/ (multiuser.GUARD_*), which learn who is
asking from the kernel (SO_PEERCRED) and pick the slot themselves. The client only says the kind of request in
the X-OSYR-Slot header: "chat" (the chat's own conversation) or "side" (everything else; the default).

The URLs stay ordinary http URLs so that the code that builds requests does not change: base("llama") is
http://llama.osyr-guard (a name that never resolves), and the opener installed here sends a request for that name
to the guard's unix socket instead of the network. Any other URL goes out as before (the same default handlers).

OSYR_LLAMA_PORT / OSYR_VISION_PORT (tests, the benchmark, the sandbox) still point a program at a TCP server of
their own on 127.0.0.1; nothing in the image sets them.
"""
import http.client
import os
import socket
import urllib.request

from . import multiuser as mu

HOSTS = {"llama.osyr-guard": mu.GUARD_SOCKET, "vision.osyr-guard": mu.GUARD_VISION_SOCKET,
         "embed.osyr-guard": mu.GUARD_EMBED_SOCKET}
_ENV = {"llama": "OSYR_LLAMA_PORT", "vision": "OSYR_VISION_PORT"}
KINDS = tuple(mu.SLOTS)


def base(server="llama"):
    """The root URL of a model server: the guard's (http://<server>.osyr-guard), or http://127.0.0.1:<port> when the
    environment names a port (tests, benchmark, sandbox)."""
    port = os.environ.get(_ENV.get(server, ""), "").strip()
    if port:
        return f"http://127.0.0.1:{port}"
    return f"http://{server}.osyr-guard"


def is_guard(url):
    """True when a URL is one of the guard's names (it goes to a unix socket, never to the network)."""
    host = urllib.request.urlparse(url).hostname or ""
    return host in HOSTS


class _UnixConnection(http.client.HTTPConnection):
    def __init__(self, host, path, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, **_kw):
        super().__init__(host, timeout=timeout)
        self._path = path

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            if self.timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                s.settimeout(self.timeout)
            s.connect(self._path)
        except OSError:
            s.close()
            raise
        self.sock = s


class GuardHandler(urllib.request.AbstractHTTPHandler):
    """http:// to a guard name goes to its unix socket; any other host is left to the next handler."""
    handler_order = 50    # before a proxy (100) and the ordinary HTTPHandler (500)

    def http_open(self, req):
        path = HOSTS.get(req.host.split(":")[0])
        if path is None:
            return None
        return self.do_open(lambda host, **kw: _UnixConnection(host, path, **kw), req)

    http_request = urllib.request.AbstractHTTPHandler.do_request_


def install():
    """Makes urllib.request.urlopen() (without an SSL context, as for the local model) reach the guard names. The
    opener is the default one plus GuardHandler, so every other URL behaves exactly as before."""
    cur = getattr(urllib.request, "_opener", None)
    if cur is None or not any(isinstance(h, GuardHandler) for h in getattr(cur, "handlers", ())):
        urllib.request.install_opener(urllib.request.build_opener(GuardHandler()))


def urlopen(req, data=None, timeout=60, kind=None):
    """urllib.request.urlopen for the local model servers, with the kind of request in the X-OSYR-Slot header
    ("chat" or "side"; None: no header, which the guard takes as side)."""
    if isinstance(req, str):
        req = urllib.request.Request(req, data=data)
    elif data is not None:
        req.data = data
    if kind is not None:
        req.add_header(mu.SLOT_HEADER, kind if kind in KINDS else mu.SLOT_DEFAULT)
    install()
    return urllib.request.urlopen(req, timeout=timeout)


install()
