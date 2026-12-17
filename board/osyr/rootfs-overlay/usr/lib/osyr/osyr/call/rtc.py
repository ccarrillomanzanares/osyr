"""Private calls on the OSYR desktop: one side of a call with the media helper osyr-call-rtc
(docs/CALLS-PLAN.md 4.3.1, 5.2-5.4, 7.4). Stdlib only. The ONLY implementation of the room flow, the handshake
and the sealed signalling on the OSYR side: `osyr call private` (osyr/call/private.py, Session) runs on Peer.

WPE WebKit has no working Encoded Transform, so OSYR's voice does not go through the call page: the
handshake, the check code and the sealed signalling run here (osyr/call/callcrypto.py, OpenSSL), and the
helper (C++, libdatachannel + Opus + OpenSSL) does WebRTC and seals each voice frame with the two media keys
it is handed on its standard input. The helper never sees the link secret; the server never sees keys,
SDP or addresses (signalling is sealed with k_sig exactly as the page does). Interoperates with the page.

    helper = RtcHelper()                       # starts osyr-call-rtc (--audio pulse, the call's devices)
    peer = Peer("a", secret, api_url, helper)  # "a": makes the room (caller); "b": the guest
    peer.run(on_event)                         # blocks until the call ends; on_event(kind, data)

`helper` may also be a function that starts the helper: it is then called only once the keys are agreed (no
process waits through the hour a link may stay unanswered). `api` is the server's URL or a function
api(op, **body) -> dict that raises CallEnded("network"|"limit"). `cap`: the room was already made (side a).

Events for on_event: ("room", None) room made/joined, ("code", [4 indexes into SAS_EMOJI]),
("state", "connected"|...), ("guard", True) the microphone is live, ("stats", {...counts}),
("ended", why) with why "hangup", "other", "not_secure", "no_frames", "ice_failed", "gone", "network", "limit",
"no_helper", "helper" or the helper's own error word ("audio", "bad_input", "internal", ...).
Identity (OSYR to OSYR rings, plan 5.6): with `identity={"seed", "pk", "peer"}` (this device's long-term card key and
the card key the other side should hold), each side sends sealed {"t": "id", "ct": X-Wing to the other's card key} and,
once it has the other's, {"t": "idok", "mac": HMAC(K, side)} with K from both shared secrets, this call's transcript
and both card keys. Media starts only when the other's mac is right; a wrong one or none in ID_S ends the call with
"identity". Event ("identity", True) when proven. A link call (a browser guest) has no identity: nothing changes.
Blob framing inside room.send (the page's): 0x01 || JSON (handshake), 0x02 || u32 n || box (sealed signalling).
Guard (4.3.1): the helper keeps the microphone silent until its frames are sealed and the other side's arrive and
stops with no_frames otherwise; Python checks it again: no "guard" event GUARD_S after "connected" ends the call.

Reconnecting (plan 5.8, owner's decision of 11 Dec 2026: a call survives a network change). Each side's first sdp
carries "r": 1 (it can rejoin; older sides ignore the field). When both said so and the path breaks (the helper's
"failed", or "disconnected" for DISC_S), the call is "reconnecting" (event ("state", "reconnecting")) for at most
RECONNECT_S: the offerer (side a) closes the connection and makes a new one, a "leg" (helper op "restart"), whose
offer goes out sealed as {"t":"sdp","d":..,"leg":L}; the answerer (b) asks for one with sealed {"t":"rejoin","leg":L}
and answers an offer of a higher leg with a new connection of its own. Candidates carry their leg; older legs' are
dropped. A leg that is not connected in LEG_S is followed by the next one. Same keys and counters (the helper keeps its
sealer and opener: a frame counter never restarts under the same key), the same sealed signalling chain (the server
sees only more sealed messages, as for the first offer), no new handshake, no new link use. Signalling survives the
drop: failed polls and sends are retried (a send with the same seq and blob, which the server does not queue twice;
a sealed message whose counter was already opened is skipped) until the window ends. Not back within RECONNECT_S:
the call ends with "lost" (bye sent if the other side can still be reached, room ended).
"""
import base64
import hashlib
import hmac
import json
import os
import queue
import re
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from osyr.call import callcrypto as cc

HELPER = "/usr/bin/osyr-call-rtc"
ICE_DEFAULT = ["stun:stun.cloudflare.com:3478"]
CAPS = "codec=opus"                 # the codec only: nothing in the clear tells OSYR from a browser
CAPS_VIDEO = "codec=opus;video=vp8"  # (and video: the page says the same; a side without it gets no video m-line)
TTL = 3600
USER_AGENT = "osyr-call/1"          # Cloudflare refuses urllib's own (error 1010), as for osyr-sync
GUARD_S = 5                         # Python's own check, after the helper's (3 s)
MAX_SDP = 32768                     # the most the other side may make the helper parse
MAX_CANDIDATE = 1024
ID_S = 15                           # the other side proves its card key within this after the keys, or the call ends
RECONNECT_S = 45                    # plan 5.8: a broken path has this long to come back, or the call ends ("lost")
DISC_S = 0.5                        # "disconnected" for this long counts as broken (the helper says it after 2.5 s without a packet)
LEG_S = 12                          # a new leg not connected by then: the next one
REJOIN_V = 1
ICE_BATCH, ICE_BATCH_S = 16, 0.4  # a later leg's candidates: up to 16 per message, sent 0.4 s after the first                        # the "r" of the first sdp: this side can rejoin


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


AUDIO_LEVEL = re.compile(r"^a=extmap:\S+ urn:ietf:params:rtp-hdrext:(ssrc|csrc)-audio-level\b[^\r\n]*\r?\n", re.I | re.M)


def no_audio_level(sdp):
    """An SDP without the RTP audio-level header extensions (RFC 6464/6465): they travel outside the encryption and
    would tell anyone on the path who talks when (the page removes them too; the helper never offers them)."""
    return AUDIO_LEVEL.sub("", sdp)


def clean_signal(msg):
    """The page's signalling message rebuilt from known fields only (strings, bounded): the only thing that
    reaches the helper. None when it is not a usable sdp/ice message."""
    if not isinstance(msg, dict):
        return None
    if msg.get("t") == "sdp" and isinstance(msg.get("d"), dict):
        d = msg["d"]
        if d.get("type") in ("offer", "answer") and isinstance(d.get("sdp"), str) and 0 < len(d["sdp"]) <= MAX_SDP:
            return {"t": "sdp", "d": {"type": d["type"], "sdp": no_audio_level(d["sdp"])}}
        return None
    if msg.get("t") == "ice" and isinstance(msg.get("c"), dict):
        c = msg["c"]
        cand, mid = c.get("candidate"), c.get("sdpMid")
        if isinstance(cand, str) and len(cand) <= MAX_CANDIDATE and (mid is None or (isinstance(mid, str) and len(mid) <= 32)):
            return {"t": "ice", "c": {"candidate": cand, "sdpMid": mid if mid is not None else "0", "sdpMLineIndex": 0}}
    return None


class RtcHelper:
    """osyr-call-rtc as a child process: JSON lines in and out (protocol at the top of its main.cpp).
    Kills only its own child. stderr: a file object, a path (opened 0600, appended) or DEVNULL.
    Hardening: only the descriptors in pass_fds are inherited (close_fds); the helper itself sets no_new_privs, no
    core dump and bounded descriptors and address space as its first step, before the keys can reach it (they come on
    its stdin, from give_keys). (No preexec_fn here: it is not safe in this threaded process.) It never decodes the
    other side's video: with video, media.VideoMedia hands the opened frames to osyr-call-view, which does."""

    def __init__(self, argv=None, binary=HELPER, stderr=subprocess.DEVNULL, pass_fds=()):
        err, opened = stderr, False
        if isinstance(stderr, str):
            err = os.fdopen(os.open(stderr, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "ab")
            opened = True
        try:
            self.proc = subprocess.Popen([binary] + list(argv or []), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=err, close_fds=True, pass_fds=tuple(pass_fds))
        finally:
            if opened:
                err.close()
        self.events = queue.Queue()
        self._w = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    @classmethod
    def from_command(cls, command, stderr=subprocess.DEVNULL, pass_fds=()):
        return cls(command[1:], binary=command[0], stderr=stderr, pass_fds=pass_fds)

    def _read(self):
        for line in self.proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                ev = None
            self.events.put(ev if isinstance(ev, dict) else {"ev": "error", "why": "helper", "detail": "bad output"})
        self.events.put({"ev": "exit", "code": self.proc.wait()})

    def send(self, obj):
        data = (json.dumps(obj, separators=(",", ":")) + "\n").encode()
        with self._w:
            try:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
            except (OSError, ValueError):
                return False
        return True

    def give_keys(self, media_keys):
        k = {d: {"key": media_keys[d]["key"].hex(), "salt": media_keys[d]["salt"].hex()} for d in ("send", "recv")}
        self.send({"op": "keys", **k})

    def stop(self, timeout=5):
        self.send({"op": "stop"})
        try:
            with self._w:
                self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.proc.terminate()   # (our own child, by its handle)
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()


def turn_ice(cred):
    """The helper's ice list entries for a turn.cred answer: "turn:USER:PASS@host:port?transport=x", user and
    password percent-encoded (the username holds a ':' and the password base64's + / =). [] for anything odd:
    a call without TURN is still a call. (libdatachannel v0.23.2 percent-decodes both: docs/CALLS-PLAN.md 4.4.1.)"""
    try:
        if cred.get("r") != "ok":
            return []
        user, pw = urllib.parse.quote(cred["username"], safe=""), urllib.parse.quote(cred["credential"], safe="")
        out = []
        for u in cred["urls"][:4]:
            m = re.fullmatch(r"(turns?):([A-Za-z0-9.\-\[\]:]{3,100}(?:\?transport=(?:udp|tcp))?)", u)
            if m:
                out.append("%s:%s:%s@%s" % (m.group(1), user, pw, m.group(2)))
        return out
    except (KeyError, TypeError, AttributeError):
        return []


class Peer:
    """One side of a private call through the call server (P2's API), media through RtcHelper."""

    def __init__(self, side, secret, api, helper, ice=None, ttl=TTL, timeout=30, cap=None, identity=None,
                 no_turn=False, rejoin=True, relay=False, reconnect_s=RECONNECT_S, video=False):
        assert side in ("a", "b")
        self.side, self.timeout = side, timeout
        if callable(api):
            self._api = api
        else:
            self.api_url = api
            self._api = self._urllib_api
        self._helper_arg = helper
        self.helper = helper if isinstance(helper, RtcHelper) else None
        self.ice = ICE_DEFAULT if ice is None else list(ice)
        self.ttl = ttl
        self.no_turn = no_turn      # D10 relay-only is a later step; this switch is for tests and for settings
        self.link = cc.derive_link(secret)
        self.room = self.link["room"].hex()
        caps = CAPS_VIDEO if video else CAPS
        self.hs = cc.Caller(secret, caps) if side == "a" else cc.Guest(secret, caps)
        self.cap, self.seq, self.after = cap, 0, 0
        self.made = cap is not None
        self.sealed_ready = False
        self.connected = False
        self.guarded = False
        self.finished = threading.Event()
        self.closed = threading.Event()     # bye sent, helper stopped, room ended
        self._send_lock = threading.Lock()
        self._end_lock = threading.Lock()
        self._why = None
        self.on_event = lambda kind, data: None
        self.identity = identity            # {"seed": 32 bytes, "pk": this card's key, "peer": the other's} or None
        self._id_out = self._id_in = None
        self.id_proven = False
        # the identity proof's outcome, explicitly (ring mode by mail, CALLS-PLAN 5.10): "wrong" only when the other
        # side's proof MAC ARRIVED and did not check; "missing" when the call ended (ID_S passed, a bye, the server's
        # end, the network) before any proof came; "proven" once it checked; None in a call with no identity
        self.id_result = None
        # reconnecting (plan 5.8)
        self.rejoin = rejoin                # this side offers to rejoin ("r" in its first sdp)
        self.relay = relay                  # TURN only (tests; D10 later)
        self.reconnect_s = reconnect_s
        self.peer_rejoin = False            # the other side's first sdp said it can
        self.leg = 0
        self._sdp0 = False                  # the first (leg 0) sdp from the other side came
        self._leg_answered = set()          # side a: legs whose answer came
        self.broken_since = 0               # monotonic time the path broke (0: not reconnecting)
        self.leg_started = 0
        self._disc_since = 0
        self._hint_at = 0
        self.reconnects = 0                 # how many times the path broke (and came back, or not)
        self._ice_used = None
        self._ice_batch = None
        self._rj = threading.RLock()
        self._ticking = False
        # video (VIDEO-CALLS-PLAN 5, 8.3): this side offers it ("v":1 in its first sdp); it goes when both did
        self.want_video = bool(video)
        self.peer_v = False
        self._shows = {"camera": False, "screen": False}
        self.media = None                   # media.VideoMedia of the session (sources and the video window)

    @property
    def video_ok(self):
        return self.want_video and self.peer_v and self.helper is not None

    def video(self, op, on, target=None):
        """Turns our camera ("camera") or share ("share") on or off through the helper; the sealed {"t":"video"}
        tells the other side what we show. -> {"ok"} or {"ok": False, "code"}."""
        track = "camera" if op == "camera" else "screen"
        if on:
            if not self.video_ok or self.media is None:
                return {"ok": False, "code": "VIDEO_UNAVAILABLE"}
            err = self.media.start(track, target)
            if err:
                return {"ok": False, "code": err}
            self.helper.send({"op": "video", "track": track, "on": True, "source": self.media.source(track)})
        else:
            try:
                if self.helper is not None:
                    self.helper.send({"op": "video", "track": track, "on": False})
            finally:                # (the capture stops even when the helper cannot be told: it is gone or broken)
                if self.media is not None:
                    self.media.stop(track)
        self._shows[track] = bool(on)
        if self.video_ok:
            try:
                self.send_signal({"t": "video", "cam": self._shows["camera"], "share": self._shows["screen"]})
            except (OSError, CallEnded):
                pass
        return {"ok": True}

    _shows = None

    # --- server ---
    def _urllib_api(self, op, **body):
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

    def api(self, op, **body):
        r = self._api(op, **body)
        if not isinstance(r, dict):
            raise CallEnded("network")
        return r

    def _post_locked(self, blob):
        self.seq += 1
        body = dict(room=self.room, side=self.side, cap=self.cap, seq=self.seq, blob=base64.b64encode(blob).decode())
        first = None
        while True:
            try:
                r = self.api("room.send", **body)
                break
            except CallEnded as e:
                # (plan 5.8: once keyed, a send that could not reach the server is tried again, with the same seq and
                # blob, until the reconnect window ends; the server does not queue a retry twice)
                if e.why != "network" or not self.sealed_ready or not self.rejoin or self.finished.is_set():
                    raise
                now = time.monotonic()
                first = first or now
                if now - (self.broken_since or first) > self.reconnect_s:
                    raise CallEnded("lost")
                time.sleep(1)
        if r.get("r") != "ok":
            raise CallEnded("gone")

    def send_handshake(self, msg):
        with self._send_lock:
            self._post_locked(b"\x01" + json.dumps(msg, separators=(",", ":")).encode())

    def send_signal(self, obj):
        with self._send_lock:   # sealed counters must reach the server in order
            box = self.hs.seal_signal(obj)
            self._post_locked(b"\x02" + struct.pack(">I", box["n"]) + cc.from_b64url(box["box"]))

    # --- flow ---
    def run(self, on_event=lambda kind, data: None):
        self.on_event = on_event
        if self.helper is not None:
            threading.Thread(target=self._helper_loop, args=(self.helper,), daemon=True).start()
        try:
            self._open_room()
            on_event("room", None)
            if self.side == "b":
                self.send_handshake(self.hs.commit_message())
            self._recv_loop()
        except CallEnded as e:
            self._end(e.why)
        except (cc.NotSecure, ValueError, KeyError, TypeError, struct.error):
            self._end("not_secure")
        self.finished.wait()
        self.closed.wait(20)
        return self._why

    def _open_room(self):
        if self.side == "a":
            if self.made:
                return
            c = self.api("pow.challenge")
            if c.get("r") != "ok" or not isinstance(c.get("challenge"), str) or not isinstance(c.get("bits"), int) \
                    or not 0 <= c["bits"] <= 24:
                raise CallEnded("network")
            r = self.api("room.create", room=self.room, join_hash=hashlib.sha256(self.link["join"]).hexdigest(),
                         ttl=self.ttl, challenge=c["challenge"], pow=proof_of_work(c["challenge"], self.room, c["bits"]))
        else:
            r = self.api("room.join", room=self.room, join=self.link["join"].hex())
        if r.get("r") != "ok" or not isinstance(r.get("cap"), str):
            raise CallEnded("limit" if r.get("r") == "limit" else "gone")
        self.cap = r["cap"]

    def _recv_loop(self):
        fails, first = 0, None
        while not self.finished.is_set():
            try:
                r = self.api("room.recv", room=self.room, side=self.side, cap=self.cap, after=self.after)
                fails, first = 0, None
            except CallEnded:
                if self.finished.is_set():
                    return
                fails += 1
                now = time.monotonic()
                first = first or now
                if self.sealed_ready and self.rejoin:     # plan 5.8: the signalling waits out a network change
                    if now - (self.broken_since or first) > self.reconnect_s:
                        raise CallEnded("lost")
                elif fails > 4:
                    raise CallEnded("network")
                time.sleep(min(fails, 3))
                continue
            if r.get("r") != "ok":
                raise CallEnded("other" if self.sealed_ready else "gone")
            for m in r.get("msgs") or []:
                self.after = max(self.after, int(m["n"]))
                self._on_blob(base64.b64decode(m["blob"], validate=True))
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
            if n < self.hs.recv_n:
                return   # a retried send that was already opened (plan 5.8): nothing new
            msg = json.loads(self.hs.open_signal({"t": "sealed", "n": n, "box": cc.b64url(b[5:])}))
            if isinstance(msg, dict) and msg.get("t") == "bye":
                raise CallEnded("lost" if msg.get("lost") is True else "other")   # lost: its window ended (5.8)
            if isinstance(msg, dict) and msg.get("t") in ("id", "idok"):
                self._on_identity(msg)
                return
            if self.identity and not self.id_proven:
                raise cc.NotSecure("signal before the other side proved its card key")
            if isinstance(msg, dict) and msg.get("t") == "rejoin":
                self._on_rejoin(msg)
                return
            if isinstance(msg, dict) and msg.get("t") == "video":    # what the other side shows (counts only)
                if not self.video_ok or set(msg) - {"t", "cam", "share", "leg"} or \
                        not isinstance(msg.get("cam"), bool) or not isinstance(msg.get("share"), bool):
                    raise cc.NotSecure("bad video message")
                self.on_event("video_peer", {"cam": msg["cam"], "share": msg["share"]})
                return
            leg = msg.get("leg", 0) if isinstance(msg, dict) else 0
            if type(leg) is not int or not 0 <= leg < 2 ** 31:
                raise cc.NotSecure("bad leg")
            if msg.get("t") == "ice" and "cs" in msg:     # a later leg's batch of candidates (5.8)
                cs = msg["cs"]
                if not leg or not isinstance(cs, list) or not 0 < len(cs) <= ICE_BATCH:
                    raise cc.NotSecure("bad candidates")
                clean = [clean_signal({"t": "ice", "c": c}) for c in cs]
                if any(x is None for x in clean):
                    raise cc.NotSecure("bad candidates")
                if leg == self.leg:
                    for x in clean:
                        if x["c"]["candidate"]:
                            self.helper.send({"op": "signal", "m": x})
                return
            clean = clean_signal(msg)
            if clean is None:
                raise cc.NotSecure("unknown signal")
            if clean["t"] == "sdp":
                if leg == 0 and not self._sdp0:
                    self.peer_v = msg.get("v") == 1
                if not self._on_sdp_leg(leg, clean["d"]["type"], msg.get("r")):
                    return
            elif leg != self.leg:
                return   # a candidate of another leg
            if clean["t"] == "ice" and not clean["c"]["candidate"]:
                return   # end of candidates
            self.helper.send({"op": "signal", "m": clean})
        else:
            raise cc.NotSecure("bad blob")

    def _keyed(self):
        self.sealed_ready = True
        theirs = self.hs.caps_b if self.side == "a" else self.hs.caps_a
        if "video=vp8" not in str(theirs).split(";"):
            self.want_video = False     # the other side cannot: a voice call exactly as before (no m-line, no v:1)
        self.on_event("code", list(self.hs.sas_indexes))
        if self.identity:
            ct, self._id_out = cc.xwing_encaps(self.identity["peer"], os.urandom(64))
            self.send_signal({"t": "id", "ct": cc.b64url(ct)})
            t = threading.Timer(ID_S, self._id_check)
            t.daemon = True
            t.start()
            return   # (no media until the other side has proven its card key)
        self._start_media()

    # --- identity (plan 5.6) ---
    def _id_key(self, label):
        """HKDF(ss_ab || ss_ba, salt = k_conf, info = label || th || H(pk_a) || H(pk_b), 32): only the two card holders
        of this call can compute it."""
        mine, peer = self.identity["pk"], self.identity["peer"]
        pk_a, pk_b = (mine, peer) if self.side == "a" else (peer, mine)
        ss_ab, ss_ba = (self._id_out, self._id_in) if self.side == "a" else (self._id_in, self._id_out)
        return cc._c.hkdf(ss_ab + ss_ba, label + self.hs.th + cc.sha256(pk_a) + cc.sha256(pk_b), 32,
                          salt=self.hs.keys["conf"])

    def _id_mac(self, side):
        k = self._id_key(b"osyr-call id v1")
        return hmac.new(k, b"osyr-call id ok v1" + side.encode(), hashlib.sha256).digest()

    def pair_ring_key(self):
        """Ring mode (CALLS-PLAN 5.10): the pair ring key P of the two cards of this call, the same on both sides; only
        once the other side proved its card key (None before, and in a link call)."""
        if not (self.identity and self.id_proven and self._id_in is not None and self._id_out is not None):
            return None
        return self._id_key(b"osyr-call pair ring v1")

    def _on_identity(self, msg):
        if not self.identity:
            raise cc.NotSecure("identity not expected")
        if msg["t"] == "id":
            if self._id_in is not None:
                raise cc.NotSecure("identity twice")
            self._id_in = cc.xwing_decaps(cc.from_b64url(msg.get("ct"), cc.XWING_CT), self.identity["seed"])
            self.send_signal({"t": "idok", "mac": cc.b64url(self._id_mac(self.side))})
            return
        if self._id_in is None or self.id_proven:
            raise cc.NotSecure("identity out of order")
        got = cc.from_b64url(msg.get("mac"), 32)
        if not hmac.compare_digest(got, self._id_mac(self.hs.peer)):
            self.id_result = "wrong"
            raise CallEnded("identity")
        self.id_proven = True
        self.id_result = "proven"
        self.on_event("identity", True)
        self._start_media()

    def _id_check(self):
        if not self.id_proven and not self.finished.is_set():
            self._end("identity")     # (no proof in ID_S: id_result stays "missing", never "wrong")

    def id_outcome(self):
        """"proven" | "wrong" (a proof MAC came and did not check) | "missing" (none came, or not yet) | None (no
        identity in this call)."""
        if not self.identity:
            return None
        return self.id_result or "missing"

    def _start_media(self):
        if self.helper is None:
            try:
                self.helper = self._helper_arg()
            except (OSError, TypeError):
                raise CallEnded("no_helper")
            threading.Thread(target=self._helper_loop, args=(self.helper,), daemon=True).start()
        self.helper.give_keys(self.hs.media_keys())
        ice = list(self.ice) + self._turn_servers()
        self._ice_used = ice
        start = {"op": "start", "role": "offer" if self.side == "a" else "answer", "ice": ice,
                 "rejoin": bool(self.rejoin), "relay": bool(self.relay)}
        if self.want_video:
            start["video"] = True
        self.helper.send(start)
        if self.rejoin and not self._ticking:
            self._ticking = True
            threading.Thread(target=self._ticker, daemon=True).start()

    # --- reconnecting (plan 5.8) ---
    def _on_sdp_leg(self, leg, typ, r):
        """An sdp of the other side: True when it goes to the helper. Leg 0 is the call's first offer/answer (its "r"
        says the other side can rejoin); a higher leg only when both said so: an offer of a newer leg (side b: a new
        connection first), or the answer of the current leg (side a). Older legs are dropped; anything else is not
        secure."""
        with self._rj:
            if leg == 0:
                if self._sdp0:
                    if self.leg > 0:
                        return False      # (a stale first sdp after a rejoin: nothing to do)
                    raise cc.NotSecure("a second sdp")
                self._sdp0 = True
                self.peer_rejoin = type(r) is int and r >= REJOIN_V
                return True
            if not (self.rejoin and self.peer_rejoin and self._sdp0):
                raise cc.NotSecure("a rejoin nobody agreed to")
            if leg < self.leg:
                return False
            if self.side == "b" and typ == "offer" and leg > self.leg:
                self._begin_reconnect()
                self.leg = leg
                self.leg_started = time.monotonic()
                self.helper.send({"op": "restart", "ice": self._ice_used or []})
                return True
            if self.side == "a" and typ == "answer" and leg == self.leg and leg not in self._leg_answered:
                self._leg_answered.add(leg)
                return True
            raise cc.NotSecure("unexpected sdp")

    def _on_rejoin(self, msg):
        leg = msg.get("leg")
        if self.side != "a" or type(leg) is not int or not 0 < leg < 2 ** 31:
            raise cc.NotSecure("bad rejoin")
        with self._rj:
            if not (self.rejoin and self.peer_rejoin) or leg <= self.leg or self.finished.is_set():
                return            # (already on that leg or a newer one)
            self._begin_reconnect()
            self._new_leg(leg)

    def _begin_reconnect(self):
        with self._rj:
            if self.broken_since or self.finished.is_set():
                return
            self.broken_since = time.monotonic()
            self.reconnects += 1
        self.on_event("state", "reconnecting")

    def _new_leg(self, leg=None):
        """Side a: the next connection (the helper closes the old one and offers again with the same keys)."""
        with self._rj:
            self.leg = leg if leg is not None else self.leg + 1
            self.leg_started = time.monotonic()
            self.helper.send({"op": "restart", "ice": self._ice_used or []})

    def _broken(self):
        """The path broke: reconnect if both sides can and the call was connected once, else end as before
        (ice_failed: a call that never had a path is not a drop)."""
        if self.finished.is_set():
            return
        with self._rj:
            if not (self.rejoin and self.peer_rejoin and self.connected):
                pass
            else:
                fresh = not self.broken_since
                self._begin_reconnect()
                if self.side == "a":
                    if fresh or time.monotonic() - self.leg_started > 1:
                        self._new_leg()
                else:
                    self._hint()
                return
        self._end("ice_failed")

    def _batch_ice(self, c):
        """A later leg's candidates go in batches of up to ICE_BATCH, ICE_BATCH_S after the first ({"t":"ice","cs":
        [..],"leg":L}; only to a side that announced rejoin, which reads them): ~2 sends per leg instead of ~10."""
        with self._rj:
            if self._ice_batch is None or self._ice_batch[0] != self.leg:
                self._ice_batch = (self.leg, [])
                t = threading.Timer(ICE_BATCH_S, self._flush_ice)
                t.daemon = True
                t.start()
            self._ice_batch[1].append(c)
            full = len(self._ice_batch[1]) >= ICE_BATCH
        if full:
            self._flush_ice()

    def _flush_ice(self):
        with self._rj:
            b, self._ice_batch = self._ice_batch, None
        if b and b[1] and b[0] == self.leg and not self.finished.is_set():
            try:
                self.send_signal({"t": "ice", "cs": b[1], "leg": b[0]})
            except CallEnded as e:
                self._end(e.why)

    def _hint(self):
        """Side b: ask the offerer for a new leg (sealed; sent from its own thread: a send may wait out the drop)."""
        self._hint_at = time.monotonic()
        want = self.leg + 1

        def go():
            try:
                self.send_signal({"t": "rejoin", "leg": want})
            except CallEnded as e:
                self._end(e.why)
            except (cc.NotSecure, RuntimeError):
                self._end("not_secure")
        threading.Thread(target=go, daemon=True).start()

    def _ticker(self):
        while not self.finished.wait(0.5):
            now = time.monotonic()
            if self._disc_since and not self.broken_since and self.peer_rejoin and now - self._disc_since > DISC_S:
                self._disc_since = 0
                self._broken()
            if not self.broken_since:
                continue
            if now - self.broken_since > self.reconnect_s:
                self._end("lost")
                return
            with self._rj:
                if self.side == "a" and now - self.leg_started > LEG_S:
                    self._new_leg()
                elif self.side == "b" and now - max(self._hint_at, self.leg_started) > LEG_S:
                    self._hint()

    def _turn_servers(self):
        """Short-lived TURN credentials from the call server (room members only); none on any failure."""
        if self.no_turn:
            return []
        try:
            return turn_ice(self.api("turn.cred", room=self.room, side=self.side, cap=self.cap))
        except CallEnded:
            return []

    def _helper_loop(self, helper):
        while True:
            ev = helper.events.get()
            kind = ev.get("ev")
            try:
                if kind == "signal" and not self.finished.is_set():
                    m = ev.get("m")
                    if isinstance(m, dict):
                        m = dict(m)
                        if self.leg and m.get("t") == "ice":
                            self._batch_ice(m.get("c"))     # (one message per batch: the room's send budget lasts)
                            continue
                        if self.leg:
                            m["leg"] = self.leg
                        elif m.get("t") == "sdp" and self.rejoin:
                            m["r"] = REJOIN_V
                        if not self.leg and m.get("t") == "sdp" and self.want_video:
                            m["v"] = 1
                    self.send_signal(m)
                elif kind == "state":
                    s = ev.get("s")
                    if s == "connected":
                        self._disc_since = 0
                        if self.broken_since:
                            self.broken_since = 0
                            self.on_event("state", "reconnected")
                    elif s == "disconnected":
                        self._disc_since = self._disc_since or time.monotonic()
                    elif s == "failed" and self.rejoin:
                        self._broken()
                    if s == "connected" and not self.connected:
                        self.connected = True
                        t = threading.Timer(GUARD_S, self._guard_check)
                        t.daemon = True
                        t.start()
                    self.on_event("state", s)
                elif kind == "guard":
                    self.guarded = True
                    self.on_event("guard", True)
                elif kind == "stats":
                    self.on_event("stats", ev)
                elif kind in ("video", "video_error"):
                    tr = ev.get("track")
                    if tr in ("camera", "screen"):
                        self.on_event(kind, {"track": tr, "dir": ev.get("dir"), "on": ev.get("on") is True,
                                             "why": ev.get("why") if isinstance(ev.get("why"), str) and ev["why"].isidentifier() else None})
                elif kind == "error":
                    why = ev.get("why")
                    self._end(why if isinstance(why, str) and why.isidentifier() and len(why) <= 24 else "helper")
                elif kind in ("ended", "exit"):
                    self._end("helper")
                    return
            except CallEnded as e:
                self._end(e.why)
            except (cc.NotSecure, ValueError, TypeError):
                self._end("not_secure")

    def _guard_check(self):
        if not self.guarded and not self.finished.is_set():
            self._end("no_frames")

    def mute(self, on):
        if self.helper is not None:
            self.helper.send({"op": "mute", "on": bool(on)})

    def hangup(self):
        self._end("hangup")

    def _end(self, why):
        with self._end_lock:
            if self.finished.is_set():
                return
            self._why = why
            self.finished.set()
        if self.sealed_ready and why != "other":
            try:   # tells the other side at once (any reason: an error here is an end there)
                self.send_signal({"t": "bye", "lost": True} if why == "lost" else {"t": "bye"})
            except (CallEnded, cc.NotSecure):
                pass
        if self.helper is not None:
            self.helper.send({"op": "stop"})
        if self.cap:
            try:
                self.api("room.end", room=self.room, cap=self.cap)
            except CallEnded:
                pass
        if self.helper is not None:
            self.helper.stop()
        self.closed.set()
        self.on_event("ended", why)
