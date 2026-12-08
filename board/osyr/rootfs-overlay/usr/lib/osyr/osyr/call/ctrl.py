"""baresip's control socket (its ctrl_tcp module on a Unix socket, OSYR's patch): JSON in netstrings.

    -> 15:{"command":"dial","params":"sip:ana@example.org","token":"7"},
    <- {"response":true,"ok":true,"data":"...","token":"7"}
    <- {"event":true,"class":"call","type":"CALL_INCOMING","id":"...","peeruri":"...","accountaor":"...",...}

Responses and events come on the same connection; one reader thread splits them: a response goes to the
command waiting for its token, an event to the handler.
"""
import itertools
import json
import socket
import threading


class CtrlError(Exception):
    pass


def encode(obj):
    data = json.dumps(obj, ensure_ascii=False).encode()
    return str(len(data)).encode() + b":" + data + b","


class Decoder:
    """Splits a byte stream into netstrings."""

    MAX = 1 << 20

    def __init__(self):
        self.buf = b""

    def feed(self, data):
        self.buf += data
        out = []
        while True:
            colon = self.buf.find(b":")
            if colon < 0:
                if len(self.buf) > 12:
                    raise CtrlError("bad netstring length")
                return out
            head = self.buf[:colon]
            if not head.isdigit():
                raise CtrlError("bad netstring length")
            n = int(head)
            if n > self.MAX:
                raise CtrlError("netstring too long")
            if len(self.buf) < colon + 1 + n + 1:
                return out
            body, end = self.buf[colon + 1:colon + 1 + n], self.buf[colon + 1 + n:colon + 2 + n]
            if end != b",":
                raise CtrlError("netstring without its comma")
            self.buf = self.buf[colon + 2 + n:]
            try:
                out.append(json.loads(body.decode("utf-8", "replace")))
            except ValueError:
                raise CtrlError("not JSON") from None


class Ctrl:
    """One connection to baresip. on_event(dict) runs on the reader thread; on_close() when the
    connection ends."""

    def __init__(self, path, on_event=None, on_close=None, timeout=10.0):
        self.path, self.on_event, self.on_close, self.timeout = path, on_event, on_close, timeout
        self.sock = None
        self.lock = threading.Lock()
        self.waiting = {}
        self.ids = itertools.count(1)
        self.closed = threading.Event()

    def connect(self):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(self.path)
        self.sock = s
        threading.Thread(target=self._read, daemon=True).start()
        return self

    def _read(self):
        dec = Decoder()
        try:
            while True:
                data = self.sock.recv(65536)
                if not data:
                    break
                for msg in dec.feed(data):
                    if not isinstance(msg, dict):
                        continue
                    if msg.get("response"):
                        slot = self.waiting.pop(str(msg.get("token")), None)
                        if slot is not None:
                            slot.append(msg)
                            slot[0].set()
                    elif msg.get("event") and self.on_event:
                        try:
                            self.on_event(msg)
                        except Exception:  # noqa: BLE001 (a handler's fault never ends the reading)
                            pass
        except (OSError, CtrlError):
            pass
        self.closed.set()
        for slot in list(self.waiting.values()):
            slot[0].set()
        self.waiting.clear()
        if self.on_close:
            self.on_close()

    def command(self, command, params=""):
        """(ok, data) of one command; CtrlError when baresip does not answer."""
        if self.sock is None or self.closed.is_set():
            raise CtrlError("not connected")
        tok = str(next(self.ids))
        slot = [threading.Event()]
        self.waiting[tok] = slot
        with self.lock:
            try:
                self.sock.sendall(encode({"command": command, "params": params, "token": tok}))
            except OSError as e:
                self.waiting.pop(tok, None)
                raise CtrlError(f"send failed: {type(e).__name__}") from None
        if not slot[0].wait(self.timeout) or len(slot) < 2:
            self.waiting.pop(tok, None)
            raise CtrlError("no answer")
        msg = slot[1]
        return bool(msg.get("ok")), str(msg.get("data") or "")

    def close(self):
        try:
            if self.sock:
                self.sock.close()
        except OSError:
            pass
