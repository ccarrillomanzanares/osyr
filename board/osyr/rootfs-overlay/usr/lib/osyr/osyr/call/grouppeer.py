"""OSYR in a private GROUP call (docs/GROUP-CALLS-PLAN.md 5-8, piece G5): the same protocol as the call page's
group.js, so OSYR and browsers meet in one group, with the media helper osyr-call-rtc in group mode (several
connections, one sealer, a mixer). Stdlib only.

    peer = GroupPeer(secret, api, helper, host=True, name="Ana")   # host: makes the group (slot 0)
    peer = GroupPeer(secret, api, helper, name="Luis", ticket=t)   # guest: knocks (a ticket skips the lobby)
    peer.run(on_event)                                              # blocks until the call ends

What goes through the call server (group.send blob = base64 of these bytes, `to` = one slot, never "*"), exactly
as group.js (plan 7.4):
  0x01 || UTF-8 JSON {"p":G,"m":{..}}   a pair-handshake message of GroupMember (commit, hello, reveal, confirm)
  0x02 || u32 G || u32 n || box         a GroupMember control message sealed on pair generation G
  0x03 || u32 G || u32 n || box         a page message sealed on the same pair chain: {"t":"page.sdp","d":{type,sdp}},
                                        {"t":"page.ice","c":{..}}, {"t":"page.name","n":".."}, and from a rung OSYR
                                        guest to the host {"t":"page.ticket","k":hex} (the page ignores it)
  every sealed plaintext is JSON padded with spaces to 160, 640, 2560 or 5120 bytes
  knock blob: base64(iv 12 || AES-256-GCM(HKDF(s, "osyr-group knock v1", 32), iv, aad = room, {"n":name} padded to
  160)), names cut to 60 UTF-8 bytes; only the host reads it.
Rules kept as the page's (review G4): the host pairs with and puts in an epoch only slots it admitted itself (or
inherited in the roster) -- messages from other slots wait, and after PENDING_S the event ("unadmitted", slot) says
the server added someone the host did not let in; of an unadmitted slot's page messages only page.ticket is taken
(the rest waits), no connection is opened to it and it never counts as a member. A ring's ticket t (plan 7.3) never
leaves as itself (ticket_keys): the knock carries HKDF(t, "osyr-group ticket server v1") (the server holds its hash),
and the guest proves HKDF(t, "osyr-group ticket e2e v1"), whose hash only the host keeps, over the sealed pair
(page.ticket) before the host admits that slot; whoever saw the knock cannot make the proof. From a leave or removal (or an epoch whose roster drops someone)
until the next epoch's key is active the helper sends nothing (hold); not active within HOLD_S = "not_secure".
The code shown is G1's code bound to the host's slot and name (display_code). Media: one connection per other
member through the helper, the higher slot offers once, relay only with turn.cred (no TURN = "no_relay", never a
direct path), Opus 24 kbit/s CBR, no audio-level header extension (stripped from every remote SDP too).

Events for on_event(kind, data): ("joined", {"slot", "host"}), ("knocking", None), ("lobby", [{"knock", "name"}])
(host), ("members", None) (roster, names or host changed: read .view()), ("code", {"code": 4 indexes, "epoch"}),
("state", {"id", "s"}), ("guard", True), ("stats", {...}), ("unadmitted", slot), ("ended", why) with why "hangup",
"removed", "ended", "denied", "locked", "full", "gone", "limit", "network", "not_secure", "no_relay", "no_frames",
"no_media", "no_helper", "helper" or the helper's own word. "no_media": a connection was opened (to a member or to
the forwarder) and none reached "connected" within MEDIA_S (for example a relay that refuses relay-to-relay paths):
a real failure, never shown as "in the call" (v0.55.0 test, 11 Dec 2026).

The forwarder (G6, plan 4.3 and 7.6, the same rule as the page's group-sfu.js): once an epoch's roster has more than
MAX members, or when group.wait says the group's topology is "sfu", the mesh connections close and the helper makes
ONE connection to the forwarder (op "sfu", id SFU_ID): a group.sfu ticket, the helper's offer POSTed to the
forwarder (sfu_url, by default the call server's URL with "api/v1" replaced by "sfu/v1"), its answer back to the
helper. Never back to the mesh in that call. A host makes groups of up to SFU_MAX when the server has a forwarder.
The forwarder from the start (decided 11 Dec 2026, the default): when the server has a forwarder, every group is made
with topology "sfu" (osyr/call/group.py make_group, GroupPeer(topology="sfu"), the page's group.js likewise) and never
uses the mesh; the host goes to the forwarder as soon as its first epoch has another member, joiners straight away
(group.wait says "sfu"). The mesh through TURN is only the fallback for a call server without a forwarder.
"""
import base64
import hashlib
import json
import os
import re
import struct
import threading
import time

from . import callcrypto as cc
from . import groupcrypto as gc
from . import rtc
from ..sync import crypto as _c

MAX = 4                       # the mesh: up to 4 members (plan 4.3)
SFU_MAX = 8                   # through the forwarder (G6), when the call server has one
SFU_ID = 65536                # the helper's id of its forwarder connection
TTL = 3600
HOLD_S = 10
PENDING_S = 5
GUARD_S = 15                  # Python's own check after the helper's per-connection guard
MEDIA_S = 30                  # a connection opened and none connected by then: "no_media"
NAME_BYTES, KNOCK_PAD = 60, 160
PAD_CLASSES = (160, 640, 2560, 5120)
K_HS, K_CTL, K_PAGE = 1, 2, 3
CAPS = "codec=opus"
MAX_SDP = 20000               # (the page refuses more)
TICKETS_MAX = 16

_BAD_CHARS = re.compile("[\u0000-\u001f\u007f-\u009f​-‏ -‮⁦-⁩﻿]")


# ---------- formats shared with group.js ----------

def sfu_url_of(api_url):
    """The forwarder's URL next to a call server's: .../api/v1 -> .../sfu/v1 (None when the URL is not like that)."""
    if not isinstance(api_url, str):
        return None
    u = api_url.rstrip("/")
    return u[:-len("api/v1")] + "sfu/v1" if u.endswith("/api/v1") else None


def clean_name(n):
    """A member's own words for itself: control and direction characters out, at most NAME_BYTES UTF-8 bytes."""
    x = _BAD_CHARS.sub("", str(n)).strip()
    while len(x.encode()) > NAME_BYTES:
        x = x[:-1]
    return x


def _knock_key(s):
    return _c.hkdf(s, b"osyr-group knock v1", 32)


def seal_name(s, room, name):
    n = clean_name(name)
    while len(json.dumps({"n": n}, ensure_ascii=False, separators=(",", ":")).encode()) > KNOCK_PAD:
        n = n[:-1]
    pt = json.dumps({"n": n}, ensure_ascii=False, separators=(",", ":")).encode().ljust(KNOCK_PAD, b" ")
    iv = os.urandom(12)
    return base64.b64encode(iv + _c._encrypt(_knock_key(s), iv, pt, room)).decode()


def open_name(s, room, blob):
    """The knocker's name, '' for none, None when it was not made with this link and room."""
    try:
        b = base64.b64decode(blob, validate=True)
        pt = _c._decrypt(_knock_key(s), b[:12], b[12:-16], b[-16:], room)
        n = json.loads(pt).get("n")
        return clean_name(n) if isinstance(n, str) else ""
    except Exception:  # noqa: BLE001 (anything that does not open is "no name"; the host decides)
        return None


def ticket_keys(ticket_hex):
    """A ring's ticket t (32 bytes, hex) -> (server value, end-to-end proof), both hex (review G5.1). The server holds
    sha256 of the first (group.invite) and sees the first in the knock; the host alone holds sha256 of the second,
    which the rung guest sends sealed in its pair. Whoever saw the knock (the server) cannot make the proof."""
    t = bytes.fromhex(ticket_hex)
    return (gc._c.hkdf(t, b"osyr-group ticket server v1", 32).hex(),
            gc._c.hkdf(t, b"osyr-group ticket e2e v1", 32).hex())


def ticket_hashes(ticket_hex):
    """(what group.invite registers, what the host keeps to check page.ticket)."""
    srv, e2e = ticket_keys(ticket_hex)
    return hashlib.sha256(bytes.fromhex(srv)).hexdigest(), hashlib.sha256(bytes.fromhex(e2e)).hexdigest()


def display_code(code, host, host_name):
    """G1's code bound to the host's slot and name (review G4.3): what every screen shows."""
    nm = host_name.encode()
    h = hashlib.sha256(b"osyr-group page code v1" + bytes(code) + struct.pack(">HH", host, len(nm)) + nm).digest()
    x = int.from_bytes(h[:3], "big")
    return [(x >> sh) & 63 for sh in (18, 12, 6, 0)]


def pad_json(obj):
    j = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode()
    for n in PAD_CLASSES:
        if len(j) <= n:
            return j.ljust(n, b" ")
    raise ValueError("message too large")


def encode_blob(obj):
    def sealed(kind, gen, m):
        return bytes([kind]) + struct.pack(">II", gen, m["n"]) + cc.from_b64url(m["box"])
    if "a" in obj:
        return sealed(K_PAGE, obj["p"], obj["a"])
    if isinstance(obj.get("m"), dict) and obj["m"].get("t") == "sealed":
        return sealed(K_CTL, obj["p"], obj["m"])
    return bytes([K_HS]) + json.dumps(obj, separators=(",", ":")).encode()


def decode_blob(b):
    """-> (kind, {"p", "m"} | {"p", "a"}) ; anything malformed -> (0, None)."""
    try:
        if b[0] == K_HS:
            o = json.loads(b[1:])
            if not isinstance(o, dict) or not isinstance(o.get("m"), dict) or o["m"].get("t") == "sealed" or "a" in o:
                return 0, None
            return K_HS, o
        if b[0] in (K_CTL, K_PAGE) and len(b) > 9:
            gen, n = struct.unpack(">II", b[1:9])
            m = {"t": "sealed", "n": n, "box": cc.b64url(b[9:])}
            return b[0], ({"p": gen, "m": m} if b[0] == K_CTL else {"p": gen, "a": m})
    except (ValueError, IndexError, struct.error):
        pass
    return 0, None


def clean_ice(c):
    """A page.ice candidate rebuilt from known fields (strings, bounded) or None."""
    if not isinstance(c, dict):
        return None
    cand, mid = c.get("candidate"), c.get("sdpMid")
    if not isinstance(cand, str) or not cand or len(cand) > rtc.MAX_CANDIDATE:
        return None
    if mid is not None and not (isinstance(mid, str) and len(mid) <= 32):
        return None
    return {"candidate": cand, "sdpMid": mid if mid is not None else "0", "sdpMLineIndex": 0}


# ---------- GroupMember with the page's padding and the helper's keys ----------

class _Opener(gc.GroupOpener):
    def __init__(self, on_key, on_forget):
        super().__init__()
        self._on_key, self._on_forget = on_key, on_forget

    def add_key(self, slot, epoch, K):
        if (slot, epoch) not in self.streams:
            self._on_key(slot, epoch, K)
        super().add_key(slot, epoch, K)

    def forget(self, slot):
        self._on_forget(slot)
        super().forget(slot)


class _Member(gc.GroupMember):
    def __init__(self, s, slot, peer, host):
        super().__init__(s, slot, CAPS, host=host)
        self._peer = peer
        self.opener = _Opener(peer._helper_key, peer._helper_forget)

    def _seal(self, peer, msg):
        gen, hs = self.ready_pair(peer)
        return peer, {"p": gen, "m": hs.seal_signal(pad_json(msg))}

    def _start_epoch(self, e, host, roster):
        if self.cur and any(x not in roster for x in self.cur.roster):
            self._peer._hold(len(roster) >= 2)
        return super()._start_epoch(e, host, roster)

    def _activate(self, st, now_ms=None):
        super()._activate(st, now_ms)
        self._peer._helper_key(self.slot, st.e, st.my_key)
        if self._peer.hold_since and st.e > self._peer.hold_epoch:
            self._peer.hold_since = 0


class GroupPeer:
    """One member of a group call: the room flow, GroupMember (handshakes, epochs, keys, code), the host's admit /
    deny / remove / lock, and the helper's connections."""

    def __init__(self, secret, api, helper, host=False, name="", ticket=None, ice=None, max_members=MAX, ttl=TTL,
                 timeout=35, clock=time.monotonic, cap=None, tickets=None, sfu_url=None, topology="mesh"):
        self.s = secret
        self.link = gc.derive_group_link(secret)
        self.room = self.link["room"].hex()
        self.is_host_start = host
        self.my_name = clean_name(name)
        self.ticket = ticket                # hex: this guest was rung (plan 7.3)
        # (what the knock carries, and the end-to-end proof for the host: never the ticket itself)
        self.ticket_srv, self.ticket_e2e = ticket_keys(ticket) if ticket else (None, None)
        self.ice = list(ice or [])
        self.max, self.ttl, self.timeout, self.clock = max_members, ttl, timeout, clock
        if callable(api):
            self._api = api
        else:
            self.api_url = api
            self._api = self._urllib_api
        # (review of v0.55.0: a callable api, as GroupSession's, must still find the forwarder: it passes sfu_url)
        self.sfu_url = sfu_url or (sfu_url_of(api) if isinstance(api, str) else None)
        self.topology, self.sfu_on, self.sfu_state = ("sfu" if topology == "sfu" else "mesh"), False, None
        self.media_since = 0                # when the first connection of this call was opened (0: none open)
        self._helper_arg = helper
        self.helper = None
        self.slot = self.cap = self.member = None
        self.seq, self.after = 0, 0
        self.lock = threading.RLock()
        self.finished = threading.Event()
        self.closed = threading.Event()
        self._why = None
        self._end_lock = threading.Lock()
        self.on_event = lambda kind, data: None
        self.present, self.lobby, self.locked = [], [], False
        self.lobby_names = {}
        self.names = {}
        self.name_sent, self.ticket_sent = set(), False
        self.admitted = set()
        self.pending = {}                   # host: slot -> {"since", "msgs"} from slots it did not admit (yet)
        self.unadmitted = set()
        self.tickets = dict(tickets or {})  # host: sha256 hex of a ticket not used yet -> who was rung with it
        self.ticketed = {}                  # host: slot that proved a ticket -> who was rung with it
        self.made_cap = cap                 # host: the group was already made (the command did group.create)
        self.peers = {}                     # slot -> {"sdp_done", "state", "connected_at"}
        self.turn = None
        self.hold_since, self.hold_epoch = 0, 0
        self.was_host = False
        self.host_loop_on = False
        self.shown_key, self.shown_code = None, None
        self.guarded = False
        self.first_connected = 0
        self.stats = {}
        self.muted = False

    # ---------- server ----------
    def _urllib_api(self, op, **body):
        import urllib.error
        import urllib.request
        req = urllib.request.Request(self.api_url, data=json.dumps({"op": op, **body}).encode(),
                                     headers={"content-type": "application/json", "user-agent": rtc.USER_AGENT},
                                     method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                return {"r": "limit"}
            raise rtc.CallEnded("network")
        except (urllib.error.URLError, OSError, ValueError):
            raise rtc.CallEnded("network")

    def api(self, op, **body):
        r = self._api(op, **body)
        if not isinstance(r, dict):
            raise rtc.CallEnded("network")
        return r

    def _pow(self):
        c = self.api("pow.challenge")
        if c.get("r") != "ok" or not isinstance(c.get("challenge"), str) or not isinstance(c.get("bits"), int) \
                or not 0 <= c["bits"] <= 24:
            raise rtc.CallEnded("network")
        return {"challenge": c["challenge"], "pow": rtc.proof_of_work(c["challenge"], self.room, c["bits"])}

    def _post(self, to, obj):
        self.seq += 1
        r = self.api("group.send", room=self.room, slot=self.slot, cap=self.cap, to=to, seq=self.seq,
                     blob=base64.b64encode(encode_blob(obj)).decode())
        if r.get("r") == "limit":
            raise rtc.CallEnded("limit")
        return r.get("r")        # ok | absent (the peer left meanwhile) | gone (we were removed: recv says so)

    def _send_out(self, out):
        for to, b in out or []:
            self._post(to, b)

    # ---------- helper ----------
    def _helper_key(self, slot, epoch, K):
        if self.helper is None:
            return
        key, salt = gc.frame_keys(K, slot, epoch)
        self.helper.send({"op": "sender_key", "slot": slot, "epoch": epoch, "key": key.hex(), "salt": salt.hex()})

    def _helper_forget(self, slot):
        if self.helper is not None:
            self.helper.send({"op": "forget", "slot": slot})

    def _hold(self, expect_epoch):
        self.hold_epoch = max(self.member.active, self.member.epoch) if self.member else 0
        if self.helper is not None:
            # (review G5.5: a late own key of this epoch or older, which still had the leaver, must not end the hold)
            self.helper.send({"op": "hold", "above": self.hold_epoch})
        if expect_epoch and not self.hold_since:
            self.hold_since = self.clock()

    def _start_helper(self):
        h = self._helper_arg
        if not isinstance(h, rtc.RtcHelper):
            try:
                h = h()
            except (OSError, TypeError):
                raise rtc.CallEnded("no_helper")
        self.helper = h
        h.send({"op": "group", "slot": self.slot})
        if self.muted:
            h.send({"op": "mute", "on": True})
        threading.Thread(target=self._helper_loop, args=(h,), daemon=True).start()

    def _helper_loop(self, helper):
        while True:
            ev = helper.events.get()
            kind = ev.get("ev")
            try:
                if kind == "signal" and not self.finished.is_set():
                    with self.lock:
                        self._on_helper_signal(ev.get("id"), ev.get("m"))
                elif kind == "state":
                    if ev.get("id") == SFU_ID:
                        self.sfu_state = ev.get("s")
                        if self.sfu_state == "connected":
                            self.first_connected = self.first_connected or self.clock()
                        elif self.sfu_state == "failed" and not self.finished.is_set():
                            self._end("network")
                    with self.lock:
                        P = self.peers.get(ev.get("id"))
                        if P is not None:
                            P["state"] = ev.get("s")
                            if P["state"] == "connected" and not P.get("connected_at"):
                                P["connected_at"] = self.clock()
                                self.first_connected = self.first_connected or self.clock()
                    self.on_event("state", {"id": ev.get("id"), "s": ev.get("s")})
                elif kind == "guard":
                    self.guarded = True
                    self.on_event("guard", True)
                elif kind == "stats":
                    self.stats = ev
                    self.on_event("stats", ev)
                elif kind == "error":
                    why = ev.get("why")
                    self._end(why if isinstance(why, str) and why.isidentifier() and len(why) <= 24 else "helper")
                elif kind in ("ended", "exit"):
                    self._end("helper")
                    return
            except rtc.CallEnded as e:
                self._end(e.why)
            except (cc.NotSecure, ValueError, TypeError, KeyError):
                self._end("not_secure")

    def _on_helper_signal(self, pid, m):
        if pid == SFU_ID and isinstance(m, dict) and m.get("t") == "sdp" and self.sfu_on:
            d = m.get("d") or {}
            if d.get("type") == "offer" and isinstance(d.get("sdp"), str):
                threading.Thread(target=self._sfu_join, args=(rtc.no_audio_level(d["sdp"]),), daemon=True).start()
            return
        if not isinstance(m, dict) or pid not in self.peers:
            return
        if m.get("t") == "sdp":
            d = m.get("d") or {}
            self._seal_app(pid, {"t": "page.sdp", "d": {"type": d.get("type"), "sdp": rtc.no_audio_level(d.get("sdp") or "")}})
        elif m.get("t") == "ice":
            c = clean_ice(m.get("c"))
            if c and " typ relay" in c["candidate"]:     # (relay only: never an address of this machine)
                self._seal_app(pid, {"t": "page.ice", "c": c})

    # ---------- flow ----------
    def run(self, on_event=lambda kind, data: None):
        self.on_event = on_event
        try:
            self._enter()
            self._start_helper()
            self.on_event("joined", {"slot": self.slot, "host": self.member.host})
            threading.Thread(target=self._ticker, daemon=True).start()
            with self.lock:
                if self.member.host == self.slot:
                    self._after_change()
                else:
                    self._send_out(self.member.connect(self.member.host))
            self._recv_loop()
        except rtc.CallEnded as e:
            self._end(e.why)
        except (cc.NotSecure, ValueError, KeyError, TypeError, struct.error):
            self._end("not_secure")
        self.finished.wait()
        self.closed.wait(20)
        return self._why

    def _enter(self):
        host = 0
        if self.is_host_start and self.made_cap:
            self.cap, self.slot = self.made_cap, 0
            self.present = [0]
        elif self.is_host_start:
            r = self.api("group.create", room=self.room, join_hash=self.link["join_hash"].hex(),
                         max=max(self.max, SFU_MAX), topology="mesh", ttl=self.ttl, **self._pow())
            if r.get("r") != "ok" or not isinstance(r.get("cap"), str) or r.get("slot") != 0:
                raise rtc.CallEnded("limit" if r.get("r") == "limit" else "gone")
            self.max = max(self.max, SFU_MAX) if r.get("sfu") is True else min(self.max, MAX)   # G6
            self.cap, self.slot = r["cap"], 0
            self.present = [0]
        else:
            body = {"room": self.room, "join": self.link["join"].hex(),
                    "blob": seal_name(self.s, self.link["room"], self.my_name)}
            if self.ticket_srv:
                body["ticket"] = self.ticket_srv
            k = self.api("group.knock", **body, **self._pow())
            if k.get("r") != "ok":
                raise rtc.CallEnded({"locked": "locked", "full": "full", "limit": "limit"}.get(k.get("r"), "gone"))
            self.on_event("knocking", None)
            while not self.finished.is_set():
                w = self.api("group.wait", room=self.room, knock=k["knock"], cap=k["cap"])
                if w.get("r") != "ok":
                    raise rtc.CallEnded("gone")
                if w.get("state") != "waiting":
                    break
            if self.finished.is_set():
                raise rtc.CallEnded(self._why or "hangup")
            if w.get("state") == "denied":
                raise rtc.CallEnded("denied")
            if not (isinstance(w.get("cap"), str) and type(w.get("slot")) is int and type(w.get("host")) is int):
                raise rtc.CallEnded("gone")
            self.cap, self.slot, host = w["cap"], w["slot"], w["host"]
            if w.get("topology") == "sfu":
                self.topology = "sfu"           # G6: the group is already on the forwarder
            if type(w.get("max")) is int and 2 <= w["max"] <= 32:
                self.max = w["max"]
        self.member = _Member(self.s, self.slot, self, host)

    def _recv_loop(self):
        fails = 0
        while not self.finished.is_set():
            try:
                r = self.api("group.recv", room=self.room, slot=self.slot, cap=self.cap, after=self.after)
                fails = 0
            except rtc.CallEnded:
                if self.finished.is_set():
                    return
                fails += 1
                if fails > 4:
                    raise
                time.sleep(min(fails, 3))
                continue
            if r.get("r") != "ok":
                raise rtc.CallEnded("removed")
            for m in r.get("msgs") or []:
                if not isinstance(m, dict) or type(m.get("n")) is not int:
                    continue
                self.after = max(self.after, m["n"])
                with self.lock:
                    if self.finished.is_set():
                        return
                    self._on_msg(m)
            if r.get("ended"):
                raise rtc.CallEnded("ended")

    def _on_msg(self, m):
        frm = m.get("from")
        if type(frm) is not int:
            return
        if m.get("gone"):
            self.pending.pop(frm, None)
            self._peer_gone(frm)
            self._after_change()
            return
        try:
            kind, b = decode_blob(base64.b64decode(m.get("blob") or "", validate=True))
        except ValueError:
            kind, b = 0, None
        if self.member.host == self.slot and frm not in self.admitted and frm not in self.member.roster:
            # end to end admission (review G4.1): nothing from a slot this host did not let in, except the pair
            # handshake and the sealed ticket of a rung contact while a ticket is outstanding
            # (review G5.2: of the page messages only page.ticket is taken now: _on_app queues the rest)
            if not (self.tickets and kind in (K_HS, K_PAGE)):
                self._queue(frm, ("msg", m))
                return
        if kind == K_PAGE:
            self._on_app(frm, b)
        else:
            self._send_out(self.member.receive(frm, b if kind else {}))
        self._after_change()

    def _queue(self, frm, item):
        q = self.pending.setdefault(frm, {"since": self.clock(), "msgs": []})
        if len(q["msgs"]) < 32:
            q["msgs"].append(item)

    def _unadmitted(self, frm):
        return self.member.host == self.slot and frm not in self.admitted and frm not in self.member.roster

    def _admit_slot(self, sl):
        self.admitted.add(sl)
        q = self.pending.pop(sl, None)
        for kind, item in (q or {}).get("msgs", []):
            if kind == "msg":
                self._on_msg(item)
            else:
                self._on_page(sl, item)
        self.on_event("members", None)

    def _on_app(self, frm, b):
        in_roster = frm in self.member.roster or frm in self.peers
        gens = self.member.pairs.get(frm)
        hs = gens.get(b["p"]) if gens and type(b.get("p")) is int else None
        if hs is None or not hs.ready or set(b) != {"p", "a"}:
            if in_roster:
                raise cc.NotSecure("a page message without a pair")
            return
        try:
            msg = json.loads(hs.open_signal(b["a"]))
        except (cc.NotSecure, ValueError):
            if in_roster:
                raise cc.NotSecure("a page message that does not open")
            return
        if not isinstance(msg, dict) or not isinstance(msg.get("t"), str) or not msg["t"].startswith("page."):
            raise cc.NotSecure("a control box moved")
        if msg["t"] != "page.ticket" and self._unadmitted(frm):
            self._queue(frm, ("page", msg))     # (opened once: kept opened, handled if the host lets it in)
            return
        self._on_page(frm, msg)

    def _on_page(self, frm, msg):
        t = msg["t"]
        if t == "page.name":
            if isinstance(msg.get("n"), str):
                self.names[frm] = clean_name(msg["n"])
                self.on_event("members", None)
        elif t == "page.sdp":
            if not self.sfu_on and self.topology != "sfu":     # (G6: no mesh once on the forwarder)
                self._on_sdp(frm, msg.get("d"))
        elif t == "page.ice":
            c = clean_ice(msg.get("c"))
            if c and frm in self.peers and self.helper is not None:
                self.helper.send({"op": "signal", "id": frm, "m": {"t": "ice", "c": c}})
        elif t == "page.ticket":
            k = msg.get("k")
            if self.member.host == self.slot and isinstance(k, str) and re.fullmatch(r"[0-9a-f]{64}", k):
                h = hashlib.sha256(bytes.fromhex(k)).hexdigest()
                if h in self.tickets and frm not in self.admitted:
                    self.ticketed[frm] = self.tickets.pop(h)
                    self._admit_slot(frm)
        else:
            raise cc.NotSecure("unknown page message")

    def _seal_app(self, peer, obj):
        rp = self.member.ready_pair(peer)
        if rp:
            self._post(peer, {"p": rp[0], "a": rp[1].seal_signal(pad_json(obj))})

    def _peer_gone(self, p):
        self._close_peer(p)
        self.names.pop(p, None)
        self.name_sent.discard(p)
        self.present = [x for x in self.present if x != p]
        self.admitted.discard(p)
        if p in self.member.roster:
            self._hold(len([x for x in self.member.roster if x != p and x not in self.member.gone]) >= 2)
        self._send_out(self.member.peer_gone(p))
        self.on_event("members", None)

    def _after_change(self):
        if self.finished.is_set():
            return
        m = self.member
        if m.failed:
            raise cc.NotSecure(m.failed)
        for p in m.roster:      # a newcomer pairs with everyone the first epoch names
            if p != self.slot and p not in m.pairs and p not in m.gone:
                self._send_out(m.connect(p))
        if self._want_sfu():
            self._to_sfu()
        if m.host == self.slot:
            if not self.was_host:
                self.was_host = True
                self.admitted.add(self.slot)
                self.admitted.update(m.roster)      # inherited roster
            if not self.host_loop_on:
                self.host_loop_on = True
                threading.Thread(target=self._host_loop, daemon=True).start()
            ready = [p for p in self.present if p != self.slot and p in self.admitted and m.ready_pair(p)
                     and p not in m.gone]
            want = sorted([self.slot] + ready)
            if len(want) >= 2 and any(p not in m.roster for p in want):
                self._send_out(m.new_epoch(want))
            if self._want_sfu():                # (a group made "sfu": its host goes once the first epoch has two)
                self._to_sfu()
        for p in list(m.pairs):
            if p in m.gone or not m.ready_pair(p):
                continue
            if m.host == self.slot and p not in self.admitted and p not in m.roster:
                continue        # (a rung guest before its ticket is proven: no name, no media)
            if self.ticket and not self.ticket_sent and p == m.host and m.host != self.slot:
                self.ticket_sent = True     # (first: until the host checks it, the rest waits on its side)
                self._seal_app(p, {"t": "page.ticket", "k": self.ticket_e2e})
            if p not in self.name_sent:
                self.name_sent.add(p)
                self._seal_app(p, {"t": "page.name", "n": self.my_name})
            if p not in self.peers and not self.sfu_on and self.topology != "sfu":
                self._open_peer(p)
        self._update_code()

    def _want_sfu(self):
        """Lock held. Go to the forwarder now? More than MAX in the epoch, or a group whose topology is "sfu" (a
        joiner at once; its host once the epoch has someone else: alone, the server has no ticket for it)."""
        m = self.member
        if self.sfu_on:
            return False
        if len(m.roster) > MAX:
            return True
        return self.topology == "sfu" and (m.host != self.slot or len(m.roster) >= 2)

    # ---------- media ----------
    def _turn(self):
        if self.turn is not None:
            return self.turn
        r = None
        for _ in range(10):      # "wait": a relay only once the group has two members
            r = self.api("turn.cred", room=self.room, slot=self.slot, cap=self.cap)
            if r.get("r") != "wait":
                break
            time.sleep(1)
        ice = rtc.turn_ice(r or {})
        if not ice:
            raise rtc.CallEnded("no_relay")
        self.turn = ice
        return ice

    def _open_peer(self, p):
        ice = self._turn()
        self.peers[p] = {"sdp_done": False, "state": "new", "connected_at": 0}
        self.media_since = self.media_since or self.clock()
        self.helper.send({"op": "peer", "id": p, "role": "offer" if self.slot > p else "answer",
                          "ice": ice + self.ice, "relay": True})

    def _on_sdp(self, p, d):
        if not isinstance(d, dict) or not isinstance(d.get("sdp"), str) or len(d["sdp"]) > MAX_SDP:
            raise cc.NotSecure("bad sdp")
        if p not in self.peers:
            self._open_peer(p)
        P = self.peers[p]
        if P["sdp_done"]:
            raise cc.NotSecure("a second sdp")   # one offer and one answer, never a renegotiation
        P["sdp_done"] = True
        if (self.slot < p and d.get("type") == "offer") or (self.slot > p and d.get("type") == "answer"):
            self.helper.send({"op": "signal", "id": p, "m": {"t": "sdp", "d": {"type": d["type"],
                                                                              "sdp": rtc.no_audio_level(d["sdp"])}}})
        else:
            raise cc.NotSecure("unexpected sdp")

    # ---------- G6: the forwarder ----------
    def _to_sfu(self):
        """Lock held. The mesh connections close (the helper drops them itself) and one forwarder connection opens."""
        if self.sfu_url is None:
            raise rtc.CallEnded("no_relay")
        r = None
        for _ in range(10):
            r = self.api("group.sfu", room=self.room, slot=self.slot, cap=self.cap)
            if r.get("r") != "wait":
                break
            time.sleep(1)
        if r.get("r") == "none":
            raise rtc.CallEnded("no_relay")
        if r.get("r") != "ok" or not isinstance(r.get("ticket"), str) or len(r["ticket"]) > 200:
            raise rtc.CallEnded("limit" if r.get("r") == "limit" else "network")
        self.sfu_on, self.topology, self.sfu_ticket = True, "sfu", r["ticket"]
        mx = r["max"] if type(r.get("max")) is int and 2 <= r["max"] <= 32 else self.max
        self.peers.clear()
        self.media_since = self.media_since or self.clock()
        self.helper.send({"op": "sfu", "positions": mx - 1, "ice": []})

    def _sfu_join(self, offer):
        import urllib.error
        import urllib.request
        try:
            req = urllib.request.Request(self.sfu_url, data=json.dumps({"op": "join", "ticket": self.sfu_ticket, "sdp": offer}).encode(),
                                         headers={"content-type": "application/json", "user-agent": rtc.USER_AGENT}, method="POST")
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                a = json.load(r)
        except (urllib.error.URLError, OSError, ValueError):
            return self._end("network")
        if not isinstance(a, dict) or a.get("r") != "ok" or not isinstance(a.get("sdp"), str) or len(a["sdp"]) > 40000:
            return self._end("limit" if isinstance(a, dict) and a.get("r") == "limit" else "network")
        if self.helper is not None and not self.finished.is_set():
            self.helper.send({"op": "signal", "id": SFU_ID, "m": {"t": "sdp", "d": {"type": "answer", "sdp": rtc.no_audio_level(a["sdp"])}}})

    def _close_peer(self, p):
        if self.peers.pop(p, None) is not None and self.helper is not None:
            self.helper.send({"op": "close", "id": p})
        if not self.peers and not self.sfu_on and not self.first_connected:
            self.media_since = 0            # (the one being connected left: the host waits alone, not a failure)

    def _update_code(self):
        c, h = self.member.code, self.member.host
        hn = self.my_name if h == self.slot else self.names.get(h)
        key = (self.member.epoch, tuple(c), h, hn) if c and hn is not None else None
        if key == self.shown_key:
            return
        self.shown_key = key
        self.shown_code = display_code(c, h, hn) if key else None
        if self.shown_code:
            self.on_event("code", {"code": list(self.shown_code), "epoch": self.member.epoch})

    # ---------- host ----------
    def _host_loop(self):
        v, fails = 0, 0
        while not self.finished.is_set() and self.member.host == self.slot:
            try:
                r = self.api("group.members", room=self.room, cap=self.cap, after=v)
                fails = 0
            except rtc.CallEnded:
                fails += 1
                if fails > 4 or self.finished.is_set():
                    break
                time.sleep(fails)
                continue
            if r.get("r") != "ok":
                break
            try:
                with self.lock:
                    v = r.get("v", v)
                    self.present = [x for x in r.get("members") or [] if type(x) is int]
                    self.locked = bool(r.get("locked"))
                    self.lobby = [k for k in r.get("lobby") or [] if isinstance(k, dict) and isinstance(k.get("knock"), str)]
                    for k in self.lobby:
                        if k["knock"] not in self.lobby_names:
                            self.lobby_names[k["knock"]] = open_name(self.s, self.link["room"], k["blob"]) if k.get("blob") else None
                    self.on_event("lobby", [{"knock": k["knock"], "name": self.lobby_names.get(k["knock"])} for k in self.lobby])
                    self._after_change()
            except rtc.CallEnded as e:
                self._end(e.why)
                break
            except (cc.NotSecure, ValueError, KeyError, TypeError, struct.error):
                self._end("not_secure")
                break
            if r.get("ended"):
                break
        self.host_loop_on = False

    def _host_op(self, op, **extra):
        if self.finished.is_set() or self.member is None or self.member.host != self.slot:
            return {"r": "not_host"}
        return self.api(op, room=self.room, cap=self.cap, **extra)

    def members_now(self):
        m = self.member
        if not m:
            return []
        # (review G5.2: a host counts only slots it let in; a slot the server added is not a member)
        extra = {p for p in self.peers if p in self.admitted} if m.host == self.slot else set(self.peers)
        return sorted(set(m.roster if m.roster else [self.slot]) | extra)

    def admit(self, knock):
        """The host lets someone from the lobby in (the person's own yes: the window or the CLI's question)."""
        with self.lock:
            if len(self.members_now()) >= self.max:
                return {"r": "full"}
            r = self._host_op("group.admit", knock=knock)
            if r.get("r") == "ok" and type(r.get("slot")) is int:
                if r["slot"] not in self.present:
                    self.present.append(r["slot"])
                self._admit_slot(r["slot"])
                self._after_change()
            return r

    def deny(self, knock):
        with self.lock:
            return self._host_op("group.deny", knock=knock)

    def remove(self, slot):
        with self.lock:
            if slot == self.slot:
                return {"r": "bad"}
            return self._host_op("group.remove", slot=slot)

    def set_lock(self, on):
        with self.lock:
            r = self._host_op("group.lock" if on else "group.unlock")
            if r.get("r") == "ok":
                self.locked = bool(on)
            return r

    def invite(self, label=""):
        """A single-use ticket for a rung contact (plan 7.3): its hash is registered; the ticket goes in the ring.
        `label`: who it is for (the person's own contact name), shown when that member proves the ticket."""
        with self.lock:
            if len(self.tickets) >= TICKETS_MAX:
                return None
            t = os.urandom(32).hex()
            srv_h, e2e_h = ticket_hashes(t)
            r = self._host_op("group.invite", invite_hash=srv_h)
            if r.get("r") != "ok":
                return None
            self.tickets[e2e_h] = label
            return t

    def view(self):
        """What the call window shows (names are the members' own words; never handed to the assistant)."""
        with self.lock:
            m = self.member
            host = m.host if m else None
            mem = []
            for p in self.members_now():
                mem.append({"slot": p, "you": p == self.slot, "host": p == host,
                            "name": self.my_name if p == self.slot else self.names.get(p, ""),
                            "rung": p in self.ticketed, "contact": self.ticketed.get(p) or "",
                            "path": (self.peers.get(p) or {}).get("state")})
            return {"slot": self.slot, "host": host, "i_host": m is not None and host == self.slot,
                    "members": mem, "locked": self.locked, "unadmitted": sorted(self.unadmitted),
                    "lobby": [{"knock": k["knock"], "name": self.lobby_names.get(k["knock"])} for k in self.lobby]
                    if m is not None and host == self.slot else [],
                    "code": self.shown_code, "epoch": m.epoch if m else 0}

    # ---------- timers and the end ----------
    def _ticker(self):
        while not self.finished.wait(1):
            try:
                with self.lock:
                    now = self.clock()
                    if self.hold_since and now - self.hold_since > HOLD_S:
                        raise rtc.CallEnded("not_secure")      # the leaver must not hear on
                    for p, q in self.pending.items():
                        if now - q["since"] > PENDING_S and p not in self.unadmitted:
                            self.unadmitted.add(p)
                            self.on_event("unadmitted", p)
                    if self.first_connected and not self.guarded and now - self.first_connected > GUARD_S:
                        raise rtc.CallEnded("no_frames")
                    if self.media_since and not self.first_connected and now - self.media_since > MEDIA_S:
                        raise rtc.CallEnded("no_media")     # no path at all: never "in the call"
            except rtc.CallEnded as e:
                self._end(e.why)
                return

    def mute(self, on):
        self.muted = bool(on)               # (kept: a helper started later starts muted too)
        if self.helper is not None:
            self.helper.send({"op": "mute", "on": self.muted})

    def hangup(self):
        self._end("hangup")

    def _end(self, why):
        with self._end_lock:
            if self.finished.is_set():
                return
            self._why = why
            self.finished.set()
        if self.helper is not None:
            self.helper.send({"op": "stop"})
        if self.cap and self.slot is not None and why not in ("removed", "ended"):
            try:
                self.api("group.leave", room=self.room, slot=self.slot, cap=self.cap)
            except rtc.CallEnded:
                pass
        if self.helper is not None:
            self.helper.stop()
        self.closed.set()
        self.on_event("ended", why)
