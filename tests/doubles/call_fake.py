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

With `kind = "private"` it stands in for the running private call instead (osyr/call/private.py, `Call.handle`),
listening where `ask`/`request` look for it (private.sock, private.json). That is what `osyr call camera on|off`,
`share stop` and `verify NAME` talk to (videocli.py, privatecli.py): with no private call they answer CALL_NO_CALL or
CALL_VERIFY_NEEDS_CALL. It takes `video = {cam, share, possible}` (what is on at the start; `possible` defaults to
true) and `trust` ("new" by default, "verified", "changed", or "none" for a call with no security key). It answers
camera, share, video, verify, unverify, status, mute and hangup with the real codes and checks the person's-yes
tokens with the real functions (video_token_ok, verify_token): turning the camera or a share ON without one is
refused, as it is there.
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
        self.private = call.get("kind") == "private"
        if self.private and state != "active":
            raise ValueError("setup.call kind private: state active")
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
        v = call.get("video") or {}
        self.video = {"cam": bool(v.get("cam")), "share": bool(v.get("share")), "peer_cam": False, "peer_share": False,
                      "tiles": 0}
        self.possible = v.get("possible", True) is not False
        self.trust = None if call.get("trust") == "none" else (call.get("trust") or "new")
        self.verified = self.trust == "verified"
        self.used = set()

    # --- the daemon's own contract --------------------------------------------------------------------
    def write_state(self):
        if self.private:
            return self.write_private_state()
        with self.lock:
            c = dict(self.call) if self.call else None
            if c:
                c["muted"] = self.muted
                c["seconds"] = round(time.time() - c["answered"]) if c.get("answered") else 0
        accounts = {a["name"]: "ok" for a in store.load_accounts()}
        store.write_private(store.state_file(), json.dumps({"pid": os.getpid(), "call": c, "accounts": accounts}))

    def handle(self, req):
        op = str(req.get("op") or "")
        fn = getattr(self, f"{'pop' if self.private else 'op'}_{op}", None)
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

    # --- the private call's own contract (private.py Call.handle, video_op, verify) -----------------------
    def _video(self):
        return dict(self.video, possible=self.possible)

    def write_private_state(self):
        with self.lock:
            c = self.call
            data = None
            if c:
                data = {"state": c["state"], "peer": c.get("name") or "guest", "kind": "private", "muted": self.muted,
                        "seconds": round(time.time() - c["answered"]) if c.get("answered") else 0, "trust": self.trust,
                        "video": self._video()}
        store.write_private(store.private_state_file(), json.dumps({"pid": os.getpid(), "call": data, "code": []}))

    def pop_status(self, req):
        with self.lock:
            c = self.call
        if not c:
            return {"ok": False, "code": "CALL_NO_CALL"}
        return {"ok": True, "data": {"call": {"state": c["state"], "peer": c.get("name") or "guest", "kind": "private",
                                              "muted": self.muted, "trust": self.trust, "video": self._video()}}}

    def pop_video(self, req):
        return {"ok": True, "data": {"video": self._video()}}

    def _video_op(self, op, req):
        from osyr.call import private as pv
        on = req.get("on") is True
        if on:
            tok = req.get("token")
            if tok in self.used or not pv.video_token_ok(tok, op, os.getpid()):
                return {"ok": False, "code": "CALL_VIDEO_NO_YES"}
            self.used.add(tok)
            if not self.possible:
                return {"ok": False, "code": "VIDEO_UNAVAILABLE", "data": {"video": self._video()}}
            if op == "share" and req.get("target") != "screen" and not str(req.get("target") or "").startswith("window:"):
                return {"ok": False, "code": "SHARE_CANCELLED"}
        self.video["cam" if op == "camera" else "share"] = on
        self.write_state()
        return {"ok": True, "data": {"video": self._video()}}

    def pop_camera(self, req):
        return self._video_op("camera", req)

    def pop_share(self, req):
        return self._video_op("share", req)

    def pop_mute(self, req):
        on = req.get("state")
        self.muted = (not self.muted) if on is None else (on == "on")
        self.write_state()
        return {"ok": True, "data": {"muted": self.muted}}

    def pop_hangup(self, req):
        with self.lock:
            c, self.call = self.call, None
        if c:
            self.ended = "hangup"
        self.write_state()
        return {"ok": True}

    def pop_verify(self, req):
        from osyr.call import private as pv
        with self.lock:
            name = (self.call or {}).get("name") or ""
        tok = req.get("token")
        if not tok or tok in self.used or tok != pv.verify_token(name, os.getpid()):
            return {"ok": False, "code": "CALL_VERIFY_NO_YES"}
        self.used.add(tok)
        if self.trust is None:
            return {"ok": False, "code": "CALL_VERIFY_NO_KEY"}
        if not name:
            return {"ok": False, "code": "CALL_VERIFY_UNKNOWN"}
        self.trust, self.verified = "verified", True
        self.write_state()
        return {"ok": True, "data": {"verified": "verified", "name": name}}

    def pop_unverify(self, req):
        if self.trust in ("verified", "changed"):
            self.trust, self.verified = "new", False
            self.write_state()
        return {"ok": True}

    # --- the socket ---------------------------------------------------------------------------------------
    def start(self, path=None):
        path = path or (store.private_socket() if self.private else store.socket_path())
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
                    "ended": self.ended, "muted": bool(self.muted), "events": list(self.events),
                    "private": self.private, "camera": bool(self.video["cam"]), "sharing": bool(self.video["share"]),
                    "verified": bool(self.verified)}
