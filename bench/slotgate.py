#!/usr/bin/env python3
"""The real image mode's slot gate: one llama-server with several slots (-np N) shared by
several virtual machines, each believing it has the server's slot 0 (docs/BENCH-TASK-FORMAT.md,
"Real image mode").

osyr-chat always asks for slot 0 of its local model: "id_slot": 0 in what it posts, and
/slots/0?action=save|restore for the fixed prompt. A gate listens on a loopback port of its
own for one VM and passes every request to the server with the slot changed to that VM's:
the number in the path, "id_slot" in the body, and the name of the saved prompt (so that two
slots never write the same file at once). The answer is passed back as it comes, streamed.

    slotgate.py HOST:PORT SLOT [LISTEN_PORT [LOG]]   one gate, until interrupted (for tests)

LOG: a file where every chat request is appended as one JSON line, as the server got it
({"t", "slot", "body"}): what the model really read, for the training data (bench/sft_data.py).

With slot 0 it changes nothing but the saved prompt's name: a server with one slot per VM
(-np 1, as bench/run.py starts them) is reached through it too. Standard library only.
"""
import json
import re
import socket
import sys
import threading
import time

# Any slot number: since v0.60 the image's model guard uses slot 1 for side requests and erases a slot when the user of
# it changes (/slots/1?action=erase); unmapped, that reached another VM's slot on the shared server
SLOT_PATH = re.compile(rb"^/slots/(?:0|[1-9][0-9]*)(?=[/?]|$)")
MAX_HEAD = 64 * 1024


def rewrite(path, body, slot):
    """(path, body) of a request as the server must get it for 'slot'."""
    path = SLOT_PATH.sub(b"/slots/%d" % slot, path)
    if body[:1] == b"{":
        try:
            d = json.loads(body)
        except ValueError:
            return path, body
        if isinstance(d, dict):
            changed = False
            if "id_slot" in d:
                d["id_slot"], changed = slot, True
            if path.startswith(b"/slots/") and isinstance(d.get("filename"), str):
                d["filename"], changed = f"slot{slot}-{d['filename']}", True
            if changed:
                body = json.dumps(d).encode()
    return path, body


def read_request(conn):
    """(method, path, version, headers as a list of (name, value), body), or None."""
    buf = b""
    while b"\r\n\r\n" not in buf:
        d = conn.recv(65536)
        if not d or len(buf) > MAX_HEAD:
            return None
        buf += d
    head, _, body = buf.partition(b"\r\n\r\n")
    lines = head.split(b"\r\n")
    try:
        method, path, version = lines[0].split(b" ", 2)
    except ValueError:
        return None
    headers = [tuple(x.strip() for x in ln.split(b":", 1)) for ln in lines[1:] if b":" in ln]
    length = next((int(v) for k, v in headers if k.lower() == b"content-length"), 0)
    while len(body) < length:
        d = conn.recv(65536)
        if not d:
            return None
        body += d
    return method, path, version, headers, body[:length]


class Gate:
    """A listening loopback port for one VM: .port, .requests (how many it has passed), .close()."""

    def __init__(self, host, port, slot=0, listen=0, log=None):
        self.upstream, self.slot, self.requests = (host, port), slot, 0
        self.log, self.lock = log, threading.Lock()
        self.srv = socket.socket()
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", listen))
        self.srv.listen(16)
        self.port = self.srv.getsockname()[1]
        self.closed = False
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while not self.closed:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        u = None
        try:
            c.settimeout(600)
            req = read_request(c)
            if req is None:
                return
            method, path, version, headers, body = req
            path, body = rewrite(path, body, self.slot)
            keep = [(k, v) for k, v in headers
                    if k.lower() not in (b"content-length", b"connection", b"host", b"transfer-encoding")]
            keep += [(b"Host", b"%s:%d" % (self.upstream[0].encode(), self.upstream[1])),
                     (b"Connection", b"close"), (b"Content-Length", str(len(body)).encode())]
            if method in (b"GET", b"HEAD") and not body:
                keep = keep[:-1]
            u = socket.create_connection(self.upstream, timeout=30)
            u.settimeout(900)
            u.sendall(b" ".join((method, path, version)) + b"\r\n"
                      + b"".join(k + b": " + v + b"\r\n" for k, v in keep) + b"\r\n" + body)
            self.requests += 1
            if self.log and method == b"POST" and path.endswith(b"/chat/completions"):
                with self.lock, open(self.log, "a") as f:
                    f.write(json.dumps({"t": time.time(), "slot": self.slot,
                                        "body": json.loads(body)}) + "\n")
            while True:          # one request per connection: the answer ends when the server closes
                d = u.recv(65536)
                if not d:
                    break
                c.sendall(d)
        except (OSError, ValueError):
            pass
        finally:
            for s in (c, u):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass

    def close(self):
        self.closed = True
        try:
            self.srv.shutdown(socket.SHUT_RDWR)   # wakes the thread waiting in accept()
        except OSError:
            pass
        self.srv.close()


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    host, _, port = sys.argv[1].rpartition(":")
    g = Gate(host or "127.0.0.1", int(port), int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 0,
             sys.argv[4] if len(sys.argv) > 4 else None)
    print(f"slot {g.slot} of {host}:{port} on 127.0.0.1:{g.port}", flush=True)
    threading.Event().wait()


if __name__ == "__main__":
    sys.exit(main())
