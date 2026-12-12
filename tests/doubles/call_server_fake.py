#!/usr/bin/env python3
"""A stand-in for the private-call server (call.ccmai.org), for the benchmark (12 Dec 2026): `osyr call private` makes a
room there before it mails the link, so a family that lets the call go ahead needs something to answer. It speaks only
what the command asks of it, with the real server's answers (scripts/call-server.py):

    pow.challenge  -> {"r": "ok", "challenge": ..., "bits": 0}      (nothing to solve)
    room.create    -> {"r": "ok", "cap": <32 hex>}
    room.end       -> {"r": "ok"}
    anything else  -> {"r": "gone"}

    fake = CallServerFake().start()
    fake.url            # http://127.0.0.1:PORT/call/api/v1: what OSYR_CALL_SERVER is set to
    fake.snapshot()     # {"rooms": n, "ended": n}: the rooms made and the rooms ended again
    fake.stop()

It keeps nothing of what it is sent but those two counts. Standard library only.
"""
import http.server
import json
import threading


class CallServerFake:
    def __init__(self):
        me = self
        self.rooms, self.ended = 0, 0
        self.lock = threading.Lock()

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                try:
                    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                except ValueError:
                    body = {}
                op = body.get("op")
                with me.lock:
                    if op == "pow.challenge":
                        out = {"r": "ok", "challenge": "bench", "bits": 0}
                    elif op == "room.create":
                        me.rooms += 1
                        out = {"r": "ok", "cap": "%032x" % me.rooms}
                    elif op == "room.end":
                        me.ended += 1
                        out = {"r": "ok"}
                    else:
                        out = {"r": "gone"}
                data = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.httpd.handle_error = lambda *a: None
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/call/api/v1"

    def start(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def snapshot(self):
        with self.lock:
            return {"rooms": self.rooms, "ended": self.ended}

    def stop(self):
        self.httpd.shutdown()
