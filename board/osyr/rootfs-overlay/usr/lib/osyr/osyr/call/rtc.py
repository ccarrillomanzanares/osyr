"""Private calls on the OSYR desktop: one side of a call with the media helper osyr-call-rtc
(docs/CALLS-PLAN.md 4.3.1, 5.2-5.4). Stdlib only.

WPE WebKit has no working Encoded Transform, so OSYR's voice does not go through the call page: the
handshake, the check code and the sealed signalling run here (osyr/call/callcrypto.py, OpenSSL), and the
helper (C++, libdatachannel + Opus + OpenSSL) does WebRTC and seals each voice frame with the two media keys
it is handed on its standard input. The helper never sees the link secret; the server never sees keys,
SDP or addresses (signalling is sealed with k_sig exactly as the page does). Interoperates with the page.

    helper = RtcHelper()                       # starts osyr-call-rtc (--audio pulse, the call's devices)
    peer = Peer("a", secret, api_url, helper)  # "a": makes the room (caller); "b": the guest
    peer.run(on_event)                         # blocks until the call ends; on_event(kind, data)

Events for on_event: ("room", None) room made/joined, ("code", [4 indexes into SAS_EMOJI]),
("state", "connected"|...), ("guard", True) the microphone is live, ("stats", {...counts}),
("ended", why) with why "hangup", "other", "not_secure", "no_frames", "ice_failed", "gone", "network",
"audio", "helper". Blob framing inside room.send (the page's): 0x01 || JSON (handshake),
0x02 || u32 n || box (sealed signalling).
P5 (osyr/call/private.py) builds on this: contacts, mail, ringing, window, history and traces.
"""
import base64
import hashlib
import json
import os
import queue
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.request

from osyr.call import callcrypto as cc

HELPER = "/usr/bin/osyr-call-rtc"
ICE_DEFAULT = ["stun:stun.cloudflare.com:3478"]
CAPS = "codec=opus"                 # the codec only: nothing in the clear tells OSYR from a browser
TTL = 3600
USER_AGENT = "osyr-call/1"          # Cloudflare refuses urllib's own (error 1010), as for osyr-sync


class CallEnded(Exception):
    def __init__(self, why):
        super().__init__(why)
        self.why = why


def proof_of_work(challenge, room_hex, bits):
    """The nonce for room.create (D3a): SHA-256("osyr-call pow v1" + challenge + room + nonce) starting with
    `bits` zero bits; the challenge comes from pow.challenge (it cannot be computed ahead)."""
    if bits <= 0:
        return "0"
    pre = b"osyr-call pow v1" + challenge.encode() + room_hex.encode()
    i = 0
    while True:
        nonce = format(i, "x")
        h = int.from_bytes(hashlib.sha256(pre + nonce.encode()).digest(), "big")
        if h >> (256 - bits) == 0:
            return nonce
        i += 1


class RtcHelper:
    """osyr-call-rtc as a child process: JSON lines in and out. Kills only its own child."""

    def __init__(self, argv=None, binary=HELPER, stderr=subprocess.DEVNULL):
        self.proc = subprocess.Popen([binary] + list(argv or []), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=stderr, close_fds=True)
        self.events = queue.Queue()
        self._w = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            try:
                self.events.put(json.loads(line))
            except ValueError:
                self.events.put({"ev": "error", "why": "helper", "detail": "bad output"})
        self.events.put({"ev": "exit", "code": self.proc.wait()})

    def send(self, obj):
        data = (json.dumps(obj, separators=(",", ":")) + "\n").encode()
        with self._w:
            try:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
            except (BrokenPipeError, ValueError):
                pass

    def give_keys(self, media_keys):
        k = {d: {"key": media_keys[d]["key"].hex(), "salt": media_keys[d]["salt"].hex()} for d in ("send", "recv")}
        self.send({"op": "keys", **k})

    def stop(self, timeout=5):
        self.send({"op": "stop"})
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


class Peer:
    """One side of a private call through the call server (P2's API), media through RtcHelper."""

    def __init__(self, side, secret, api_url, helper, ice=None, ttl=TTL, timeout=30):
        assert side in ("a", "b")
        self.side, self.api_url, self.helper = side, api_url, helper
        self.ice = ICE_DEFAULT if ice is None else list(ice)
        self.ttl, self.timeout = ttl, timeout
        self.link = cc.derive_link(secret)
        self.room = self.link["room"].hex()
        self.hs = cc.Caller(secret, CAPS) if side == "a" else cc.Guest(secret, CAPS)
        self.cap, self.seq, self.after = None, 0, 0
        self.sealed_ready = False
        self.finished = threading.Event()
        self._send_lock = threading.Lock()
        self._why = None

    # --- server ---
    def api(self, op, **body):
        req = urllib.request.Request(self.api_url, data=json.dumps({"op": op, **body}).encode(),
                                     headers={"content-type": "application/json", "user-agent": USER_AGENT},
                                     method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            raise CallEnded("limit" if e.code == 429 else "network")
        except (urllib.error.URLError, OSError, ValueError):
            raise CallEnded("network")

    def _post(self, blob):
        with self._send_lock:   # sealed counters must arrive in order
            self.seq += 1
            r = self.api("room.send", room=self.room, side=self.side, cap=self.cap, seq=self.seq,
                         blob=base64.b64encode(blob).decode())
        if r.get("r") != "ok":
            raise CallEnded("gone")

    def send_handshake(self, msg):
        self._post(b"\x01" + json.dumps(msg, separators=(",", ":")).encode())

    def send_signal(self, obj):
        with self._send_lock:
            box = self.hs.seal_signal(obj)
            blob = b"\x02" + struct.pack(">I", box["n"]) + cc.from_b64url(box["box"])
            self.seq += 1
            r = self.api("room.send", room=self.room, side=self.side, cap=self.cap, seq=self.seq,
                         blob=base64.b64encode(blob).decode())
        if r.get("r") != "ok":
            raise CallEnded("gone")

    # --- flow ---
    def run(self, on_event=lambda kind, data: None):
        self.on_event = on_event
        threading.Thread(target=self._helper_loop, daemon=True).start()
        try:
            self._open_room()
            on_event("room", None)
            if self.side == "b":
                self.send_handshake(self.hs.commit_message())
            self._recv_loop()
        except CallEnded as e:
            self._end(e.why)
        except cc.NotSecure:
            self._end("not_secure")
        self.finished.wait()
        return self._why

    def _open_room(self):
        if self.side == "a":
            c = self.api("pow.challenge")
            if c.get("r") != "ok" or not isinstance(c.get("challenge"), str) or not isinstance(c.get("bits"), int) \
                    or not 0 <= c["bits"] <= 24:
                raise CallEnded("network")
            r = self.api("room.create", room=self.room, join_hash=hashlib.sha256(self.link["join"]).hexdigest(),
                         ttl=self.ttl, challenge=c["challenge"], pow=proof_of_work(c["challenge"], self.room, c["bits"]))
        else:
            r = self.api("room.join", room=self.room, join=self.link["join"].hex())
        if r.get("r") != "ok":
            raise CallEnded("limit" if r.get("r") == "limit" else "gone")
        self.cap = r["cap"]

    def _recv_loop(self):
        fails = 0
        while not self.finished.is_set():
            try:
                r = self.api("room.recv", room=self.room, side=self.side, cap=self.cap, after=self.after)
                fails = 0
            except CallEnded:
                if self.finished.is_set():
                    return
                fails += 1
                if fails > 4:
                    raise
                time.sleep(fails)
                continue
            if r.get("r") != "ok":
                raise CallEnded("other" if self.sealed_ready else "gone")
            for m in r.get("msgs") or []:
                self.after = max(self.after, m["n"])
                self._on_blob(base64.b64decode(m["blob"]))
                if self.finished.is_set():
                    return
            if r.get("ended") and not r.get("msgs"):
                raise CallEnded("other")

    def _on_blob(self, b):
        if not b:
            raise cc.NotSecure("empty")
        if b[0] == 1:
            if self.sealed_ready:
                raise cc.NotSecure("handshake after keys")
            for out in self.hs.receive(json.loads(b[1:])):
                self.send_handshake(out)
            if self.hs.ready:
                self._keyed()
        elif b[0] == 2 and len(b) > 5:
            if not self.sealed_ready:
                raise cc.NotSecure("sealed before keys")
            n = struct.unpack(">I", b[1:5])[0]
            msg = json.loads(self.hs.open_signal({"t": "sealed", "n": n, "box": cc.b64url(b[5:])}))
            if msg.get("t") == "bye":
                raise CallEnded("other")
            if msg.get("t") in ("sdp", "ice"):
                self.helper.send({"op": "signal", "m": msg})
            else:
                raise cc.NotSecure("unknown signal")
        else:
            raise cc.NotSecure("bad blob")

    def _keyed(self):
        self.sealed_ready = True
        self.on_event("code", self.hs.sas_indexes)
        self.helper.give_keys(self.hs.media_keys())
        self.helper.send({"op": "start", "role": "offer" if self.side == "a" else "answer", "ice": self.ice})

    def _helper_loop(self):
        while True:
            ev = self.helper.events.get()
            kind = ev.get("ev")
            try:
                if kind == "signal" and not self.finished.is_set():
                    self.send_signal(ev["m"])
                elif kind == "state":
                    self.on_event("state", ev.get("s"))
                elif kind == "guard":
                    self.on_event("guard", True)
                elif kind == "stats":
                    self.on_event("stats", ev)
                elif kind == "error":
                    self._end(ev.get("why") or "helper")
                elif kind in ("ended", "exit"):
                    self._end("helper")
                    return
            except CallEnded as e:
                self._end(e.why)

    def hangup(self):
        if self.sealed_ready and not self.finished.is_set():
            try:
                self.send_signal({"t": "bye"})
            except CallEnded:
                pass
        self._end("hangup")

    def _end(self, why):
        if self.finished.is_set():
            return
        self._why = why
        self.finished.set()
        self.helper.send({"op": "stop"})
        if self.cap:
            try:
                self.api("room.end", room=self.room, cap=self.cap)
            except CallEnded:
                pass
        self.on_event("ended", why)
