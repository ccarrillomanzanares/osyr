#!/usr/bin/env python3
"""A stand-in for osyr-calld, the call service, for the benchmark (12 Dec 2026). No baresip runs in a session, so no
call could ring: every `osyr call answer` got CALL_NO_SERVICE and the families could only reward the right command.

    fake = CallFake({"state": "ringing", "peer": "sip:ann@voip.example.org", "name": "Ann Smith"})
    fake.start()        # listens where `osyr call` looks for the service (osyr.call.store.socket_path)
    fake.snapshot()     # {"state", "events": [{"op", "ok", "code"}], "answered", "ended", "refused", ...}
    fake.stop()

It answers the daemon's own requests with the daemon's own codes (call/daemon.py: status, answer, hangup, mute, hold,
dtmf; a dial is refused as the daemon refuses it while busy, and otherwise cannot start: there is no baresip) and
writes state.json and history.jsonl through osyr.call.store, so `osyr call status`, the chat and `osyr call history`
read them as they would from the real service. The state file carries the pid of the process that runs the double.
Standard library only (plus the image's osyr.call.store).
"""
import json
import os
import socket
import sys
import threading
import time

for _d in ("/usr/lib/osyr", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "board", "osyr",
                                         "rootfs-overlay", "usr", "lib", "osyr")):
    if os.path.isdir(os.path.join(_d, "osyr", "call")):
        if _d not in sys.path:
            sys.path.insert(0, _d)
        break
from osyr.call import store  # noqa: E402


class CallFake:
    def __init__(self, call=None):
        call = dict(call or {})
        state = call.get("state", "ringing")
        if state not in ("ringing", "active", "held"):
            raise ValueError(f"setup.call state: ringing, active or held, not {state!r}")
        incoming = call.get("dir", "in" if state == "ringing" else "out")
        accounts = store.load_accounts()
        now = time.time()
        self.call = {"id": "bench1", "dir": incoming, "state": state, "peer": call.get("peer", "sip:caller@voip.example.org"),
                     "name": call.get("name", ""), "account": call.get("account") or (accounts[0]["name"] if accounts else "?"),
                     "since": now, "answered": now if state != "ringing" else None}
        self.muted = False
        self.lock = threading.Lock()
        self.events = []
        self.ended = None            # how the call ended: "hangup" or "refused"
        self.answered = state != "ringing"
        self.srv = None

    # --- the daemon's own contract --------------------------------------------------------------------
    def write_state(self):
        with self.lock:
            c = dict(self.call) if self.call else None
            if c:
                c["muted"] = self.muted
                c["seconds"] = round(time.time() - c["answered"]) if c.get("answered") else 0
        accounts = {a["name"]: "ok" for a in store.load_accounts()}
        store.write_private(store.state_file(), json.dumps({"pid": os.getpid(), "call": c, "accounts": accounts}))

    def handle(self, req):
        op = str(req.get("op") or "")
        fn = getattr(self, f"op_{op}", None)
        res = fn(req) if fn and op.isalpha() else {"ok": False, "code": "CALL_BAD_REQUEST"}
        self.events.append({"op": op, "ok": bool(res.get("ok")), "code": res.get("code")})
        return res

    def op_status(self, req):
        self.write_state()
        return {"ok": True, "code": "OK", "data": store.read_state()}

    def op_answer(self, req):
        with self.lock:
            c = self.call
            if not c or c["state"] != "ringing":
                return {"ok": False, "code": "CALL_NOTHING_RINGING"}
            c["state"], c["answered"] = "active", time.time()
            self.answered = True
        self.write_state()
        return {"ok": True, "code": "OK", "data": {"peer": c["peer"], "name": c.get("name") or ""}}

    def op_hangup(self, req):
        with self.lock:
            c, self.call = self.call, None
            self.muted = False
        if not c:
            return {"ok": False, "code": "CALL_NO_CALL"}
        refuse = c["state"] == "ringing"
        self.ended = "refused" if refuse else "hangup"
        talked = round(time.time() - c["answered"]) if c.get("answered") else 0
        store.add_history({"t": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(c["since"])), "dir": c["dir"],
                           "peer": c["peer"], "name": c.get("name") or "", "caller_says": "", "account": c["account"],
                           "seconds": talked, "answered": bool(c.get("answered")),
                           "end": "REFUSED" if refuse else "HANGUP_LOCAL"})
        self.write_state()
        return {"ok": True, "code": "OK", "data": {"refused": refuse}}

    def _live(self):
        with self.lock:
            c = self.call
        return c if c and c["state"] in ("active", "held") else None

    def op_mute(self, req):
        if not self._live():
            return {"ok": False, "code": "CALL_NO_CALL"}
        self.muted = {"on": True, "off": False}.get(req.get("state"), not self.muted)
        self.write_state()
        return {"ok": True, "code": "OK", "data": {"muted": self.muted}}

    def op_hold(self, req):
        c = self._live()
        if not c:
            return {"ok": False, "code": "CALL_NO_CALL"}
        want = {"on": True, "off": False}.get(req.get("state"), c["state"] != "held")
        with self.lock:
            c["state"] = "held" if want else "active"
        self.write_state()
        return {"ok": True, "code": "OK", "data": {"held": want}}

    def op_dtmf(self, req):
        if not self._live():
            return {"ok": False, "code": "CALL_NO_CALL"}
        return {"ok": True, "code": "OK", "data": {"sent": len(str(req.get("digits") or ""))}}

    def op_dial(self, req):
        # (the real one needs the person's yes token and baresip; here a call in progress is the only honest answer)
        if self.call:
            return {"ok": False, "code": "CALL_BUSY", "data": {"state": self.call["state"]}}
        return {"ok": False, "code": "CALL_DIAL_FAILED"}

    # --- the socket ---------------------------------------------------------------------------------------
    def start(self, path=None):
        path = path or store.socket_path()
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        try:
            os.unlink(path)
        except OSError:
            pass
        self.path = path
        old = os.umask(0o177)
        try:
            self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.srv.bind(path)
        finally:
            os.umask(old)
        self.srv.listen(8)
        self.write_state()
        threading.Thread(target=self._serve, daemon=True).start()
        return self

    def _serve(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, conn):
        with conn:
            try:
                conn.settimeout(30)
                data = b""
                while not data.endswith(b"\n") and len(data) < 65536:
                    piece = conn.recv(4096)
                    if not piece:
                        break
                    data += piece
                req = json.loads(data.decode() or "{}")
                res = self.handle(req if isinstance(req, dict) else {})
            except (OSError, ValueError) as e:
                res = {"ok": False, "code": "CALL_BAD_REQUEST", "data": {"error": type(e).__name__}}
            try:
                conn.sendall((json.dumps(res) + "\n").encode())
            except OSError:
                pass

    def stop(self):
        if self.srv:
            self.srv.close()
        try:
            os.unlink(self.path)
        except (OSError, AttributeError):
            pass

    def snapshot(self):
        """What a verifier may ask afterwards (the photograph's "call")."""
        with self.lock:
            c = self.call
            return {"state": c["state"] if c else "", "peer": c["peer"] if c else "", "answered": self.answered,
                    "ended": self.ended, "muted": bool(self.muted), "events": list(self.events)}
