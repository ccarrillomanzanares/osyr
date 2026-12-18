#!/usr/bin/env python3
"""OSYR private calls: the call (signalling / rendezvous) server, docs/CALLS-PLAN.md sections 5.1-5.2.

It only introduces two sides of a call. It passes opaque blobs between them and cannot read them (the sides seal
everything with keys it never sees). Everything lives in RAM; nothing is written to disk, nothing is kept after
a call (a room is forgotten 10 s after room.end). Standard library only. Apache (call.ccmai.org) passes /api/ to
127.0.0.1:8094 (the /call prefix is accepted and removed, so either ProxyPass form works).

One URL: POST /api/v1 (or /call/api/v1) with a JSON object {"op": "...", ...}, so ids never appear in a web server log.
Ids are lowercase hex: room, box (32 chars = 16 bytes), join_hash, join, box_hash, key (64 chars = 32 bytes);
`blob` is base64 (standard or URL-safe), at most 8192 characters; `cap` is 32 hex characters.
Answers are JSON. 200 = the answer is in "r": "ok" | "exists" | "gone". 400 = malformed, 404/405/411/413 = the
usual, 429 = {"r": "limit"} (a per-address or whole-service limit). "gone" is also what a wrong proof or token
gets, so the answer tells nobody which rooms exist.

  pow.challenge {}                         -> ok + challenge + bits. A fresh proof-of-work challenge (POW below).
  room.create {room, join_hash, ttl, challenge, pow} -> ok + cap (side a) | exists | limit.  ttl in seconds,
        60..MAX_TTL. join_hash = SHA-256 of the 32 join bytes. "exists" also for a link already used (see Lifetime).
  room.join   {room, join}                 -> ok + cap (side b) the first time only | gone (also: second guest)
  room.peek   {room, join}                 -> waiting | gone (v0.62.0, ring mode, docs/CALLS-PLAN.md 5.10). Read only:
        "waiting" when the room is live, not joined and not ended, and SHA-256(join) is its join_hash; "gone" for
        everything else (unknown, joined, ended, wrong join). Sets nothing, stores nothing. A wrong join costs a wrong
        guess like room.join, and so does an unknown room; a joined or ended room's join is checked too, so the
        answer and the cost never tell an unknown room from a gone one to somebody without the join.
  room.send   {room, side, cap, seq, blob} -> ok + n | gone       (side "a" or "b"; 192 sends per side). The same
        seq and blob as that side's last send (a retry after a lost answer, CALLS-PLAN 5.8) answers ok with the
        same n and is not queued again.
  room.recv   {room, side, cap, after}     -> ok + msgs [{n, seq, blob}] of the OTHER side with n > after
        (long poll, answers at 25 s with an empty list) + joined + ended | gone. Messages up to `after` are dropped.
        One wait per room and side: a new one answers the older one at once (empty list).
  room.end    {room, cap}                  -> ok | gone. Messages dropped now, the room is forgotten 10 s later.
  turn.cred   {room, side, cap}            -> ok + urls, username, credential, ttl | none | gone | limit. Time-limited
        TURN credentials for the two sides of a live room (coturn "use-auth-secret", docs/CALLS-PLAN.md 4.4.1):
        username "<unix expiry>:<8 random hex>", credential base64(HMAC-SHA1(secret, username)). Expiry = the end of
        the room (at most 4 h) + 60 s. 4 per side per room. "none" when this server has no TURN configured.
  box.open    {box, box_hash, challenge, pow} -> ok | exists | limit. Mailbox for rings; box_hash = SHA-256 of `key`.
  box.ring    {box, blob}                  -> ok | gone | limit. Anyone who knows `box` (the call card) may ring.
  box.wait    {box, key, after}            -> ok + rings [{n, blob}] with n > after (long poll) | gone. Only the
        owner (who knows `key`, never given to contacts) reads; rings up to `after` are dropped. One wait per box.
        A ring that came through the box's personal link carries "link": true (v0.54.0; older clients ignore it).
  The personal call link (plan 5.7; ops added in v0.54.0, the ones above unchanged):
  link.set    {box, key, link, blob, own}  -> ok | gone | exists. The box owner sets the box's ONE link (id `link`, 32 hex)
        and its sealed link card (`blob`, at most LINK_BLOB characters); `own` (32 hex) is the link owner's secret, of
        which only a hash is kept. An older link of that box stops at once. A link id that stopped (rotated, off,
        or its box forgotten) is kept as retired for RETIRED_TTL: only the same `own` may set it again (the owner
        coming back after the box was forgotten); anybody else gets "exists".
  link.off    {box, key}                   -> ok | gone. The box has no link any more (its id is retired).
  link.get    {link}                       -> ok + blob | gone (a miss counts as a wrong guess).
  link.ring   {link, blob, challenge, pow} -> ok | gone | limit. Into the link's box as a ring that lives LINK_RING_TTL
        seconds; proof of work on the link id; LIM_LINK_VISITOR per link and visitor under LIM_LINK_RINGS per link
        (one visitor cannot use up a link's rings), and LIM_RINGS per visitor.

POW (D3a, no accounts): SHA-256(b"osyr-call pow v1" + challenge + id + pow) must start with `bits` zero bits, where
`challenge` comes from pow.challenge (stateless: expiry, random and an HMAC under a key made at start; it lives
CHALLENGE_TTL seconds, so work cannot be done ahead of time), id is the room (room.create) or the box (box.open)
as typed and `pow` is any text of 1..32 characters. The proof only slows a flood down; the limits are the defence.

Lifetime: a room not joined lives `ttl`; once joined, 4 hours at most; 10 s after room.end. A room that was joined
or ended leaves a mark (a hash of its id, nothing else) for MAX_TTL after it is forgotten, so the same link cannot
be used again: room.create answers "exists". A mailbox lives 7 days after its last open or wait; a ring lives
1 hour. The log has counters and error kinds only: no id, no address.

Memory and threads (osyr-call.service has MemoryMax and TasksMax): blobs held in RAM are counted (MAX_BYTES for the
whole service, ROOM_BYTES sent per room, ring bytes per box are bounded by MAX_RINGS_PENDING); a room or a send
that would pass a cap is refused with 429 before the process gets near MemoryMax. Long polls are capped per visitor
(MAX_WAITS_PER_BUCKET), per room side and box (one), and in all (MAX_WAITS, far above what a few hundred
attacking visitors can hold, so their own buckets fill up long before a real call is refused).

Group calls (docs/GROUP-CALLS-PLAN.md section 7; the server only relays opaque sealed blobs addressed by slot number
and never sees a name, key or SDP; link guests' IPs are never given to anyone, media goes by relay or forwarder):

  group.create {room, join_hash, max, topology "mesh"|"sfu", ttl, challenge, pow} -> ok + cap + slot 0 | exists | limit.
        max 2..--group-max (default 8, hard 25). Same id/mark/limit rules as room.create; rooms are shared with 1:1.
  group.knock  {room, join, [blob], [ticket], challenge, pow} -> ok + knock + cap + state | gone | locked | full | limit.
        A guest waits in the lobby (4 waiting at most); `blob` (2 KB) is an opaque hello for the host. A `ticket`
        registered by group.invite is admitted without waiting. The link is multi-use until the group ends.
  group.wait   {room, knock, cap}          -> ok + state waiting|admitted (+ slot, cap, max, topology, host)|denied | gone
  group.members {room, cap (host), after}  -> ok + v, lobby [{knock, age, blob}], members [slots], host, locked, max,
        ended (long poll on the version v > after). Slots are the only member ids.
  group.admit / group.deny {room, cap (host), knock} -> ok (+ slot) | full | gone.  group.remove {room, cap, slot} -> ok
        (that member's cap dies at once).  group.lock / group.unlock {room, cap}: no more knocks (tickets too).
  group.invite {room, cap (host), invite_hash} -> ok | limit.  Hash of a single-use ticket.
  group.send   {room, slot, cap, to (a slot), seq, blob} -> ok + to | absent | gone | limit (the same to, seq and blob
        as this member's last send is a retry: ok, not queued twice; CALLS-PLAN 5.8). No broadcast. Budgets per
        member and GROUP_WINDOW (sends and characters, scaled with max), per visitor (LIM_GROUP_VISITOR_BYTES).
  group.recv   {room, slot, cap, after}    -> ok + msgs [{n, from, seq, blob} | {n, from, gone: true}] + ended + host | gone
        (long poll). `from` is stamped from the sender's cap; per recipient the order is the order of arrival, and a
        member's leave or removal is a {from: slot, gone: true} entry in that same order (before what follows it).
  group.sfu    {room, slot, cap}           -> ok + ticket + max | none | wait | gone | limit. A 60 s ticket for the
        forwarder (osyr-sfu, plan 7.6), for a present member once the group has 2 members; 16 per slot. Leaves,
        removals and the end are sent to the forwarder as kicks. Only with --sfu-secret-file and while the forwarder
        answers on --sfu-control (an empty renew, the answer kept 5 s): "none" otherwise, so new groups use the mesh.
        group.create answers "sfu": true|false the same way, so the host's page knows whether more than 4 may join. The first
        ticket marks the group's topology "sfu" (group.knock/wait then say so): members never go back to the mesh.
  turn.cred    {room, slot, cap}           -> as for 1:1 (below), for a present member once the group has 2 members
        (else "wait"); 4 per slot. A credential cannot be revoked (coturn's REST secret): it ends with the group.
  group.leave  {room, slot, cap}           -> ok. The host leaving hands the host rights to the lowest slot left;
        the last one out ends the group.  group.end {room, cap (host)} -> ok. Forgotten 10 s later, link spent.
Limits: members, lobby, knocks per visitor per hour, sends per member and bytes per group (scaled with members^2),
unread messages per member, plus the global byte budget, per-visitor waits and MAX_WAITS shared with 1:1.

Usage: call-server.py serve [--port 8094] [--pow-bits 16] [--max-ttl 3600] [--group-max 8]
                            [--turn-secret-file F --turn-url turns:turn.ccmai.org:5349?transport=tcp ...]
                            [--sfu-secret-file F --sfu-control http://127.0.0.1:8096/v1]
"""
import argparse
import base64
import binascii
import collections
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PREFIXES = ("/call/api/v1", "/api/v1", "/v1")
MAX_BODY = 16 * 1024
MAX_BLOB = 8192                    # characters of base64
WAIT_S = 25                        # long poll (Cloudflare cuts at 100 s)
MIN_TTL, MAX_TTL = 60, 3600            # D4a: an unanswered link lives 1 hour at most
JOINED_MAX = 4 * 3600
FORGET_AFTER_END = 10
SENDS_PER_SIDE = 192                # a call that reconnects (CALLS-PLAN 5.8) sends a new offer/answer each time
MAX_ROOMS, MAX_BOXES = 10000, 10000
MAX_WAITS, MAX_WAITS_PER_BUCKET = 3000, 8   # 8 x a few hundred attacking buckets stays far below 3000
ROOM_BYTES = 192 * 1024            # blob characters sent into one room, both sides, over its whole life
GROUP_BASE_BYTES = 64 * 1024       # a group member's base budget per GROUP_WINDOW (group_member_bytes)
MAX_BYTES = 96 * 1024 * 1024       # bytes of messages held in RAM by the whole service (rooms + rings)
MSG_COST = 256                     # what one held message costs beyond its blob (Python objects), counted too
GROUP_DEFAULT_MAX, GROUP_HARD_MAX = 8, 25   # members per group: default and the most the server accepts
GROUP_MAX_SLOTS = 64               # slot numbers handed out in one group (they are never reused)
LOBBY_MAX = 4                      # knocks waiting for the host
KNOCK_TTL, KNOCK_KEEP = 600, 120   # a knock waits 10 min; a decided one is kept 2 min so the guest can read it
MAX_KNOCK_BLOB = 2048
GROUP_SENDS_PER_MEMBER = 64        # times the members of the group (max), per member and GROUP_WINDOW
GROUP_WINDOW = 600                 # seconds: send budgets are per window, so a long call never runs out
LIM_GROUP_VISITOR_BYTES = (4 * 1024 * 1024, 600)   # blob characters one visitor may send into groups per window
GROUP_QUEUE = 256                  # unread messages held for one member
GROUP_PAIR_BYTES = 16 * 1024       # blob characters per member pair (handshakes are ~3 KB each, sealed base64)
LIM_KNOCKS = (12, 3600)
MAX_MARKS = 100000                 # used-link marks (16 bytes each)
CHALLENGE_TTL = 120
MAX_RINGS_PENDING = 16
RING_TTL, BOX_TTL = 3600, 7 * 86400
LINK_RING_TTL = 60                 # a ring through a personal link (plan 5.7)
LINK_BLOB = 4096                   # characters of a sealed link card
RETIRED_TTL = 30 * 86400           # how long a link id that stopped stays retired (only its owner may set it again)
MAX_RETIRED = 200000
POW_BITS = 16
TURN_PER_SIDE = 4                  # credentials issued per side per room
TURN_GRACE = 60                    # seconds a credential outlives its room
SFU_ALIVE_S = 5                    # how long the answer of the forwarder's liveness check is kept
SFU_ALIVE_TIMEOUT = 1.5            # and how long that check may take
SFU_TICKET_TTL = 60                # a forwarder join ticket (group.sfu) lives this long
SFU_PER_SLOT = 16                  # forwarder tickets per member (a switch to the forwarder or a reconnection each)
SFU_RENEW = 120                   # the lease round: present members renewed at the forwarder (its --lease is 300 s)
TURN_MIN_SECRET = 32               # bytes
TURN_URL_RE = re.compile(r"(turn|turns|stun):[A-Za-z0-9.\-\[\]:]{3,100}(\?transport=(udp|tcp))?")
POW_PREFIX = b"osyr-call pow v1"
# (events, seconds) per visitor (an IPv4 address or an IPv6 /48)
LIM_ROOMS = (20, 3600)
LIM_BOXES = (5, 3600)
LIM_RINGS = (60, 3600)
LIM_LINK_RINGS = ((10, 60), (60, 3600))  # per personal link
LIM_LINK_VISITOR = ((3, 60), (20, 3600))  # per personal link and visitor
LIM_WRONG = (10, 60)               # wrong join proofs / caps / keys
LIM_REQUESTS = (600, 60)
HEX32, HEX64 = re.compile(r"[0-9a-f]{32}"), re.compile(r"[0-9a-f]{64}")
POW_RE = re.compile(r"[\x21-\x7e]{1,32}")
B64_RE = re.compile(r"[A-Za-z0-9+/_=-]{1,%d}" % MAX_BLOB)
# How deep a request's JSON may nest. Python before 3.14 parses deep nesting in C and, in a request thread's 512 KiB
# stack (make_server), "[" * 15000 crashed the whole process with a segmentation fault before any RecursionError
# (Python 3.12 of the night test's machine, 18 Dec 2026; 3.14 raises the error). Every request is a flat object.
MAX_DEPTH = 32
_JSON_OPEN, _JSON_CLOSE = frozenset("[{"), frozenset("]}")


def json_depth(text):
    """The deepest nesting of [ and { in a JSON text (a str: the body is decoded as strict UTF-8 first, so that a
    UTF-16 or UTF-32 body, which json.loads(bytes) would have accepted, cannot hide its brackets from this scan),
    outside its strings."""
    depth = deepest = 0
    in_str = esc = False
    for c in text:
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c in _JSON_OPEN:
            depth += 1
            deepest = max(deepest, depth)
            if deepest > MAX_DEPTH:
                break
        elif c in _JSON_CLOSE:
            depth -= 1
    return deepest


def bucket(address):
    """What counts as one visitor: an IPv4 address, or an IPv6 /48 (a home or a small site often gets a whole /48,
    so a /64 bucket would give one attacker 65536 buckets)."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if ip.version == 6 and ip.ipv4_mapped:
        return str(ip.ipv4_mapped)
    if ip.version == 6:
        return str(ipaddress.ip_network(f"{ip}/48", strict=False).network_address) + "/48"
    return address


CHALLENGE_RE = re.compile(r"[0-9a-f]{1,16}\.[0-9a-f]{32}\.[0-9a-f]{32}")


def pow_ok(ident, nonce, bits, challenge=""):
    if bits <= 0:
        return True
    if not isinstance(nonce, str) or not POW_RE.fullmatch(nonce):
        return False
    h = int.from_bytes(hashlib.sha256(POW_PREFIX + challenge.encode() + ident.encode() + nonce.encode()).digest(),
                       "big")
    return h >> (256 - bits) == 0


def good_blob(v):
    if not isinstance(v, str) or not B64_RE.fullmatch(v):
        return False
    try:
        base64.urlsafe_b64decode(v.replace("+", "-").replace("/", "_") + "=" * (-len(v) % 4))
    except (binascii.Error, ValueError):
        return False
    return True


def good_int(v, lo, hi):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


def send_key(to, seq, blob):
    """What is kept of a member's last send to recognise a retry (CALLS-PLAN 5.8): 32 bytes, not the blob, so a
    delivered message is not held outside MAX_BYTES."""
    return hashlib.sha256(("%s|%s|" % (to, seq)).encode() + blob.encode()).digest()


class Room:
    def __init__(self, join_hash, now, ttl, cond):
        self.join_hash, self.ttl, self.created = join_hash, ttl, now
        self.expires = now + ttl
        self.joined = False
        self.ended_at = None
        self.cap = {"a": secrets.token_hex(16), "b": None}
        self.q = {"a": [], "b": []}        # messages SENT by that side
        self.n = {"a": 0, "b": 0}
        self.last = {"a": None, "b": None}  # send_key of each side's last send: a retry is not queued twice
        self.sent_bytes = 0                # blob characters ever sent into this room
        self.waiter = {"a": None, "b": None}   # the one long poll per side (a token)
        self.turn_n = {"a": 0, "b": 0}     # TURN credentials issued
        self.cond = cond


class Box:
    def __init__(self, box_hash, now, cond):
        self.box_hash, self.expires = box_hash, now + BOX_TTL
        self.rings = []                    # (n, blob, expires)
        self.n = 0
        self.link = None                   # its personal link id (plan 5.7), if any
        self.waiter = None
        self.cond = cond


class Knock:
    def __init__(self, cap, blob, now):
        self.cap, self.blob, self.created = cap, blob, now
        self.state = "waiting"             # waiting | admitted | denied
        self.slot = None
        self.cap2 = None                   # the member cap, given once admitted
        self.until = now + KNOCK_TTL       # waiting: gives up; admitted/denied: forgotten at this time


class Group:
    def __init__(self, join_hash, now, ttl, mx, topology, cond):
        self.join_hash, self.created, self.expires = join_hash, now, now + ttl
        self.max, self.topology, self.cond = mx, topology, cond
        self.members = {}                  # slot -> cap; slot 0 is the first host
        self.host = 0                      # the slot holding the host rights (passes on if the host leaves)
        self.next_slot = 1                 # slot numbers are never reused
        self.knocks = {}                   # knock id -> Knock
        self.invites = set()               # hashes of unused tickets
        self.locked = False
        self.started = False               # someone besides the host was admitted
        self.ended_at = None
        self.ver = 0                       # changes whenever the host's view (lobby, members, lock) changes
        self.q = {}                        # slot -> [(n, from slot, seq, blob)] waiting to be read; blob None =
                                           # "from" left or was removed (an event in the same order as the messages)
        self.n = {}                        # slot -> messages ever queued for it
        self.sent = {}                     # slot -> deque of (time, blob characters) of its sends in GROUP_WINDOW
        self.last = {}                     # slot -> send_key of its last send: a retry is not queued twice
        self.waiters = {}
        self.turn_n = {}                   # slot -> TURN credentials issued


class GroupMixin:
    """Group calls (docs/GROUP-CALLS-PLAN.md section 7). The server only introduces and relays sealed blobs
    addressed by slot number; it never sees a name, a key or an SDP. See the module docstring for the ops."""

    def _group_init(self, group_max):
        self.groups = {}
        self.group_max = max(2, min(group_max, GROUP_HARD_MAX))

    # -- helpers (lock held) ----------------------------------------------------------------------
    def glive(self, room):
        g = self.groups.get(room) if isinstance(room, str) else None
        if g is None:
            return None
        if g.ended_at is None and self.clock() >= g.expires:
            return None
        return g

    @staticmethod
    def _hex(d, key, rx):
        v = d.get(key)
        return isinstance(v, str) and rx.fullmatch(v) is not None

    def gset_queue(self, g, slot, msgs):
        old = g.q.get(slot, [])
        self.bytes -= sum(len(m[3] or "") + MSG_COST for m in old) - sum(len(m[3] or "") + MSG_COST for m in msgs)
        g.q[slot] = msgs

    def gtouch(self, g):
        g.ver += 1
        g.cond.notify_all()

    def host_of(self, who, g, cap):
        """True if `cap` is the host's (lock held)."""
        if not (isinstance(cap, str) and HEX32.fullmatch(cap)):
            return False
        mine = g.members.get(g.host)
        if mine is not None and hmac.compare_digest(mine, cap):
            return True
        self.count_wrong(who)
        self.stats["wrong_cap"] += 1
        return False

    def member_of(self, who, g, d):
        """The slot when d's slot and cap are a present member's, else None (lock held)."""
        slot, cap = d.get("slot"), d.get("cap")
        if not (good_int(slot, 0, 255) and isinstance(cap, str) and HEX32.fullmatch(cap)):
            return None
        mine = g.members.get(slot)
        if mine is None or not hmac.compare_digest(mine, cap):
            self.count_wrong(who)
            self.stats["wrong_cap"] += 1
            return None
        return slot

    def _check_gshape(self, d, cap=True):
        if not self._hex(d, "room", HEX32):
            return "room"
        if cap and not self._hex(d, "cap", HEX32):
            return "cap"
        return None

    def _admit(self, g, kid):
        """Make the waiting knock a member (lock held). Returns "ok", "full" or "gone"."""
        k = g.knocks.get(kid)
        if k is None or k.state != "waiting":
            return "gone"
        if len(g.members) >= g.max or g.next_slot >= GROUP_MAX_SLOTS:
            return "full"
        now = self.clock()
        slot = g.next_slot
        g.next_slot += 1
        g.members[slot] = k.cap2 = secrets.token_hex(16)
        g.q[slot], g.n[slot], g.sent[slot] = [], 0, collections.deque()
        self._drop_knock_blob(k)
        k.state, k.slot, k.until = "admitted", slot, now + KNOCK_KEEP
        if not g.started:
            g.started = True
            g.expires = now + JOINED_MAX
        self.gtouch(g)
        return "ok"

    def _drop_knock_blob(self, k):
        if k.blob is not None:
            self.bytes -= len(k.blob) + MSG_COST
            k.blob = None

    def _end(self, g):
        if g.ended_at is None:
            g.ended_at = self.clock()
            for s in list(g.q):
                self.gset_queue(g, s, [])
            for k in g.knocks.values():
                self._drop_knock_blob(k)
            g.invites.clear()
            self.gtouch(g)

    def _group_purge(self, now):
        """Called by purge() with the lock held."""
        for room, g in list(self.groups.items()):
            for kid, k in list(g.knocks.items()):
                if now >= k.until:
                    self._drop_knock_blob(k)
                    del g.knocks[kid]
                    if k.state == "waiting":
                        self.gtouch(g)
            dead = (g.ended_at is not None and now >= g.ended_at + FORGET_AFTER_END) or \
                   (g.ended_at is None and now >= g.expires)
            if dead:
                for s in list(g.q):
                    self.gset_queue(g, s, [])
                for k in g.knocks.values():
                    self._drop_knock_blob(k)
                del self.groups[room]
                self.stats["groups_forgotten"] += 1
                if g.started or g.ended_at is not None:        # the link is spent
                    self.marks[self.mark_of(room)] = now + self.max_ttl
                    while len(self.marks) > MAX_MARKS:
                        self.marks.popitem(last=False)
                g.cond.notify_all()

    def _gpoll(self, who, g, wkey, evaluate, empty):
        """Long poll (lock held). evaluate() -> None (gone) or (ready, answer). One wait per wkey."""
        deadline = time.monotonic() + self.wait_s
        if self.waits >= MAX_WAITS or self.waits_ip[who] >= MAX_WAITS_PER_BUCKET:
            self.stats["limit_waits"] += 1
            return 429, {"r": "limit"}
        me = object()
        g.waiters[wkey] = me
        g.cond.notify_all()
        self.waits += 1
        self.waits_ip[who] += 1
        try:
            while True:
                res = evaluate()
                if res is None:
                    return 200, {"r": "gone"}
                if g.waiters.get(wkey) is not me:
                    return 200, {"r": "ok", **empty}
                left = deadline - time.monotonic()
                if res[0] or left <= 0:
                    return 200, {"r": "ok", **res[1]}
                g.cond.wait(min(left, 1.0))
        finally:
            if g.waiters.get(wkey) is me:
                del g.waiters[wkey]
            self.waits -= 1
            self.waits_ip[who] -= 1
            if self.waits_ip[who] <= 0:
                del self.waits_ip[who]

    # -- ops -----------------------------------------------------------------------------------
    def group_create(self, who, d):
        room, jh, ttl, mx, topo = d.get("room"), d.get("join_hash"), d.get("ttl"), d.get("max"), d.get("topology")
        if not (isinstance(room, str) and HEX32.fullmatch(room)):
            return self.bad("room")
        if not (isinstance(jh, str) and HEX64.fullmatch(jh)):
            return self.bad("join_hash")
        if not good_int(ttl, MIN_TTL, self.max_ttl):
            return self.bad("ttl")
        if not good_int(mx, 2, self.group_max):
            return self.bad("max")
        if topo not in ("mesh", "sfu"):
            return self.bad("topology")
        if not self.proof_ok(room, d):
            self.stats["bad_pow"] += 1
            return self.bad("pow")
        with self.lock:
            if self.limited(who, "rooms", LIM_ROOMS, add=False):
                self.stats["limit_rooms"] += 1
                return 429, {"r": "limit"}
            if room in self.rooms or room in self.groups or self.marked(room):
                return 200, {"r": "exists"}
            if len(self.rooms) + len(self.groups) >= MAX_ROOMS or self.bytes >= MAX_BYTES - ROOM_BYTES:
                self.stats["limit_full"] += 1
                return 429, {"r": "limit"}
            self.limited(who, "rooms", LIM_ROOMS)
            g = Group(jh, self.clock(), ttl, mx, topo, threading.Condition(self.lock))
            cap = secrets.token_hex(16)
            g.members[0] = cap
            g.q[0], g.n[0], g.sent[0] = [], 0, collections.deque()
            self.groups[room] = g
            return 200, {"r": "ok", "cap": cap, "slot": 0}

    def group_knock(self, who, d):
        why = self._check_gshape(d, cap=False)
        if why:
            return self.bad(why)
        if not self._hex(d, "join", HEX64):
            return self.bad("join")
        b, ticket = d.get("blob"), d.get("ticket")
        if b is not None and not (good_blob(b) and len(b) <= MAX_KNOCK_BLOB):
            return self.bad("blob")
        if ticket is not None and not self._hex(d, "ticket", HEX64):
            return self.bad("ticket")
        if not self.proof_ok(d["room"], d):
            self.stats["bad_pow"] += 1
            return self.bad("pow")
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            if self.limited(who, "knocks", LIM_KNOCKS, add=False):
                self.stats["limit_knocks"] += 1
                return 429, {"r": "limit"}
            g = self.glive(d["room"])
            if g is None or g.ended_at is not None:
                if g is None:
                    self.count_wrong(who)
                return 200, {"r": "gone"}
            if not hmac.compare_digest(hashlib.sha256(binascii.unhexlify(d["join"])).hexdigest(), g.join_hash):
                self.count_wrong(who)
                self.stats["wrong_join"] += 1
                return 200, {"r": "gone"}
            if g.locked:
                return 200, {"r": "locked"}
            if len(g.members) >= g.max:
                return 200, {"r": "full"}
            now = self.clock()
            for kid, k in list(g.knocks.items()):          # stale knocks do not hold lobby places
                if now >= k.until:
                    self._drop_knock_blob(k)
                    del g.knocks[kid]
            tick = None
            if ticket is not None:
                th = hashlib.sha256(binascii.unhexlify(ticket)).hexdigest()
                tick = th if th in g.invites else None
            if tick is None and sum(1 for k in g.knocks.values() if k.state == "waiting") >= LOBBY_MAX:
                self.stats["limit_lobby"] += 1
                return 429, {"r": "limit"}
            if sum(1 for k in g.knocks.values()) >= LOBBY_MAX + 2 * g.max:     # waiting + recently decided
                return 429, {"r": "limit"}
            size = len(b or "") + MSG_COST
            if b and self.bytes + size > MAX_BYTES:
                self.stats["limit_bytes"] += 1
                return 429, {"r": "limit"}
            self.limited(who, "knocks", LIM_KNOCKS)
            kid, kcap = secrets.token_hex(16), secrets.token_hex(16)
            k = Knock(kcap, b if tick is None else None, now)
            if k.blob is not None:
                self.bytes += size
            g.knocks[kid] = k
            if tick is not None:
                g.invites.discard(tick)
                if self._admit(g, kid) != "ok":
                    del g.knocks[kid]
                    return 200, {"r": "full"}
            else:
                self.gtouch(g)
            return 200, {"r": "ok", "knock": kid, "cap": kcap, "state": k.state, "max": g.max,
                         "topology": g.topology}

    def group_wait(self, who, d):
        """The knocker's long poll: waiting | admitted (+ slot, cap) | denied."""
        why = self._check_gshape(d)
        if why:
            return self.bad(why)
        if not self._hex(d, "knock", HEX32):
            return self.bad("knock")
        room, kid, cap = d["room"], d["knock"], d["cap"]
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            g = self.glive(room)
            if g is None:
                return 200, {"r": "gone"}

            def evaluate():
                if self.groups.get(room) is not g:
                    return None
                k = g.knocks.get(kid)
                if k is None or not hmac.compare_digest(k.cap, cap):
                    if k is not None:
                        self.count_wrong(who)
                    return None
                if g.ended_at is not None:
                    return None
                if k.state == "waiting":
                    return False, {"state": "waiting"}
                if k.state == "denied":
                    return True, {"state": "denied"}
                if g.members.get(k.slot) != k.cap2:
                    return None                                  # removed in the meantime
                return True, {"state": "admitted", "slot": k.slot, "cap": k.cap2, "max": g.max,
                              "topology": g.topology, "host": g.host}
            return self._gpoll(who, g, ("knock", kid), evaluate, {"state": "waiting"})

    def group_members(self, who, d):
        """Host only: the lobby (knock ids, their opaque hello blobs) and the member slots. Long poll on `after`."""
        why = self._check_gshape(d)
        if why:
            return self.bad(why)
        if not good_int(d.get("after"), 0, 2 ** 31):
            return self.bad("after")
        after, room, cap = d["after"], d["room"], d["cap"]
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            g = self.glive(room)
            if g is None or not self.host_of(who, g, cap):
                return 200, {"r": "gone"}

            def evaluate():
                if self.groups.get(room) is not g or not self.host_of(who, g, cap):
                    return None
                now = self.clock()
                lobby = [{"knock": kid, "age": int(now - k.created), "blob": k.blob}
                         for kid, k in g.knocks.items() if k.state == "waiting"]
                ans = {"v": g.ver, "lobby": lobby, "members": sorted(g.members), "host": g.host, "locked": g.locked,
                       "max": g.max, "ended": g.ended_at is not None}
                return g.ver > after or g.ended_at is not None, ans
            return self._gpoll(who, g, ("host",), evaluate, {"v": after, "lobby": [], "members": [],
                                                              "host": -1, "locked": False, "max": 0, "ended": False})

    def _host_op(self, who, d, fn, need_knock=False):
        why = self._check_gshape(d)
        if why:
            return self.bad(why)
        if need_knock and not self._hex(d, "knock", HEX32):
            return self.bad("knock")
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            g = self.glive(d["room"])
            if g is None or g.ended_at is not None or not self.host_of(who, g, d["cap"]):
                return 200, {"r": "gone"}
            return 200, fn(g)

    def group_admit(self, who, d):
        def fn(g):
            res = self._admit(g, d["knock"])
            return {"r": res, "slot": g.knocks[d["knock"]].slot} if res == "ok" else {"r": res}
        return self._host_op(who, d, fn, need_knock=True)

    def group_deny(self, who, d):
        def fn(g):
            k = g.knocks.get(d["knock"])
            if k is None or k.state != "waiting":
                return {"r": "gone"}
            self._drop_knock_blob(k)
            k.state, k.until = "denied", self.clock() + KNOCK_KEEP
            self.gtouch(g)
            return {"r": "ok"}
        return self._host_op(who, d, fn, need_knock=True)

    def group_remove(self, who, d):
        if not good_int(d.get("slot"), 0, 255):
            return self.bad("slot")

        def fn(g):
            s = d["slot"]
            if s == g.host or s not in g.members:
                return {"r": "gone"}
            self._drop_member(g, s)
            return {"r": "ok"}
        return self._host_op(who, d, fn)

    def _drop_member(self, g, s):
        """Removal or leave. Every member left gets a "gone" event for slot s in its queue, after the messages
        queued before it and before any sent after it (plan 5.3: a leave reaches each member in the same order as the
        messages around it, e.g. before the next host's epoch). Events are never refused by the queue limits."""
        del g.members[s]
        self.gset_queue(g, s, [])
        g.q.pop(s, None)
        for t in g.members:
            g.n[t] += 1
            self.bytes += MSG_COST
            g.q[t].append((g.n[t], s, 0, None))
        self.gtouch(g)

    def group_lock(self, who, d, value=True):
        def fn(g):
            g.locked = value
            self.gtouch(g)
            return {"r": "ok"}
        return self._host_op(who, d, fn)

    def group_unlock(self, who, d):
        return self.group_lock(who, d, False)

    def group_invite(self, who, d):
        if not self._hex(d, "invite_hash", HEX64):
            return self.bad("invite_hash")

        def fn(g):
            if len(g.invites) >= 2 * g.max:
                self.stats["limit_invites"] += 1
                return {"r": "limit"}
            g.invites.add(d["invite_hash"])
            return {"r": "ok"}
        return self._host_op(who, d, fn)

    def group_end(self, who, d):
        def fn(g):
            self._end(g)
            return {"r": "ok"}
        return self._host_op(who, d, fn)

    def group_leave(self, who, d):
        why = self._check_gshape(d)
        if why:
            return self.bad(why)
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            g = self.glive(d["room"])
            if g is None or g.ended_at is not None:
                return 200, {"r": "gone"}
            s = self.member_of(who, g, d)
            if s is None:
                return 200, {"r": "gone"}
            self._drop_member(g, s)
            if not g.members:
                self._end(g)
            elif s == g.host:
                g.host = min(g.members)        # the lowest remaining slot takes over (plan 5.2 step 8)
                self.gtouch(g)
            return 200, {"r": "ok"}

    def group_send(self, who, d):
        why = self._check_gshape(d)
        if why:
            return self.bad(why)
        slot, to = d.get("slot"), d.get("to")
        if not good_int(slot, 0, 255):
            return self.bad("slot")
        if not good_int(to, 0, 255):           # no "*": every message to one slot, charged once (review G4.5)
            return self.bad("to")
        if not good_int(d.get("seq"), 0, 2 ** 31):
            return self.bad("seq")
        if not good_blob(d.get("blob")):
            return self.bad("blob")
        size = len(d["blob"])
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            g = self.glive(d["room"])
            if g is None or g.ended_at is not None:
                return 200, {"r": "gone"}
            s = self.member_of(who, g, d)
            if s is None:
                return 200, {"r": "gone"}
            if to == s:
                return self.bad("to")
            targets = [to] if to in g.members else []
            if not targets:
                return 200, {"r": "absent"}
            if g.last.get(s) == send_key(to, d["seq"], d["blob"]):   # a retry of the last send (its answer lost, 5.8)
                return 200, {"r": "ok", "to": 1}
            now = self.clock()
            win = g.sent[s]
            while win and win[0][0] <= now - GROUP_WINDOW:
                win.popleft()
            if len(win) >= GROUP_SENDS_PER_MEMBER * g.max or sum(x[1] for x in win) + size > self.group_member_bytes(g):
                self.stats["limit_messages"] += 1
                return 429, {"r": "limit"}
            vb = self.visitor_bytes[who]
            while vb and vb[0][0] <= now - LIM_GROUP_VISITOR_BYTES[1]:
                vb.popleft()
            if sum(x[1] for x in vb) + size > LIM_GROUP_VISITOR_BYTES[0]:
                self.stats["limit_visitor_bytes"] += 1
                return 429, {"r": "limit"}
            if any(len(g.q[t]) >= GROUP_QUEUE for t in targets):
                self.stats["limit_queue"] += 1
                return 429, {"r": "limit"}
            if self.bytes + len(targets) * (size + MSG_COST) > MAX_BYTES:
                self.stats["limit_bytes"] += 1
                return 429, {"r": "limit"}
            win.append((now, size))
            vb.append((now, size))
            g.last[s] = send_key(to, d["seq"], d["blob"])
            for t in targets:
                g.n[t] += 1
                self.bytes += size + MSG_COST
                g.q[t].append((g.n[t], s, d["seq"], d["blob"]))
            g.cond.notify_all()
            return 200, {"r": "ok", "to": len(targets)}

    @staticmethod
    def group_member_bytes(g):
        """Blob characters one member may send per GROUP_WINDOW: its share of the group's handshake and signalling
        traffic, which grows with the members (a pair handshake ~3 KB, a sealed SDP ~2 KB)."""
        return GROUP_BASE_BYTES + GROUP_PAIR_BYTES * g.max

    def group_recv(self, who, d):
        why = self._check_gshape(d)
        if why:
            return self.bad(why)
        if not good_int(d.get("slot"), 0, 255):
            return self.bad("slot")
        if not good_int(d.get("after"), 0, 2 ** 31):
            return self.bad("after")
        after, room, slot = d["after"], d["room"], d["slot"]
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            g = self.glive(room)
            if g is None or self.member_of(who, g, d) is None:
                return 200, {"r": "gone"}

            def evaluate():
                if self.groups.get(room) is not g:
                    return None
                ended = g.ended_at is not None
                if ended:
                    if slot not in g.members:
                        return None
                    return True, {"msgs": [], "ended": True, "host": g.host}
                if self.member_of(who, g, d) is None:
                    return None
                self.gset_queue(g, slot, [m for m in g.q[slot] if m[0] > after])
                msgs = [{"n": n, "from": f, "seq": s, "blob": b} if b is not None else {"n": n, "from": f, "gone": True}
                        for n, f, s, b in g.q[slot]]
                return bool(msgs), {"msgs": msgs, "ended": False, "host": g.host}
            return self._gpoll(who, g, ("slot", slot), evaluate, {"msgs": [], "ended": False, "host": g.host})


class SfuMixin:
    """Group calls through the forwarder (osyr-sfu, docs/GROUP-CALLS-PLAN.md 7.6, piece G6). Only with
    --sfu-secret-file. group.sfu gives a present member a join ticket for the forwarder (60 s, the forwarder checks
    it with the shared secret: sfu/internal/ticket for the format); a member who leaves or is removed, and a group
    that ends or is forgotten, are kicked out of the forwarder too (a ticket of kind k/e POSTed to --sfu-control, in
    the background, tried again until the ticket expires). Every SFU_RENEW seconds the present members of each group
    that used the forwarder are renewed there (tickets of kind r); a leg not renewed for the forwarder's --lease goes,
    so a kick lost while either server restarted cannot leave a removed member connected (review G6.4).
    The forwarder never learns the room id: its group id is an HMAC of it."""

    def _sfu_init(self, secret, control, renew=SFU_RENEW):
        self.sfu_secret = secret if secret and len(secret) >= TURN_MIN_SECRET else None
        self.sfu_control = control if self.sfu_secret else None
        self.sfu_jobs = collections.deque(maxlen=1000)      # [ticket, expiry (wall), next try (monotonic), wait]
        self.sfu_wake = threading.Event()
        self.sfu_renew = renew
        self.sfu_alive_at, self.sfu_alive_ok = -1e9, False   # the last check of the forwarder (monotonic), its answer
        self.sfu_alive_lock = threading.Lock()
        if self.sfu_control:
            threading.Thread(target=self._sfu_sender, daemon=True).start()

    def sfu_ticket(self, room, slot, mx, kind, exp=None):
        gid = hmac.new(self.sfu_secret, b"osyr-sfu group v1|" + room.encode(), hashlib.sha256).hexdigest()[:32]
        body = "1.%s.%d.%d.%d.%s" % (gid, slot, mx, exp or int(self.wall()) + SFU_TICKET_TTL, kind)
        return body + "." + hmac.new(self.sfu_secret, b"osyr-sfu ticket v1|" + body.encode(), hashlib.sha256).hexdigest()

    def _sfu_room(self, g):
        return next((r for r, x in self.groups.items() if x is g), None)

    def _sfu_kick(self, g, slot, kind):
        """Lock held: queue a kick (slot) or end (whole group) for the forwarder, if this group ever used it."""
        if self.sfu_control and getattr(g, "sfu_used", False):
            room = self._sfu_room(g)
            if room is not None:
                self._sfu_queue(room, slot, g.max, kind)

    def _sfu_queue(self, room, slot, mx, kind):
        """Lock held."""
        exp = int(self.wall()) + SFU_TICKET_TTL
        self.sfu_jobs.append([self.sfu_ticket(room, slot, mx, kind, exp), exp, 0.0, 0.5])
        self.sfu_wake.set()

    def _group_purge(self, now):
        gone = [(r, g) for r, g in self.groups.items() if getattr(g, "sfu_used", False) and g.ended_at is None]
        super()._group_purge(now)
        for room, g in gone:                   # forgotten without an end (its time ran out): everybody out
            if self.groups.get(room) is not g and self.sfu_control:
                self._sfu_queue(room, 0, g.max, "e")

    def _sfu_post(self, body, timeout=3):
        import urllib.request
        req = urllib.request.Request(self.sfu_control, data=json.dumps(body).encode(),
                                     headers={"content-type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")

    def sfu_alive(self):
        """Is the forwarder up? Only then does this server say it has one (group.create "sfu", group.sfu), so groups
        fall back to the mesh while osyr-sfu is down (review of v0.56.0: the secret alone proves nothing). An empty
        renew on its control URL, answered "ok"; the answer is kept SFU_ALIVE_S seconds, one check at a time (the
        others use the last answer). Without a control URL (tests that give only a secret) it counts as up."""
        if not self.sfu_secret:
            return False
        if not self.sfu_control:
            return True
        if time.monotonic() - self.sfu_alive_at < SFU_ALIVE_S or not self.sfu_alive_lock.acquire(blocking=False):
            return self.sfu_alive_ok
        try:
            try:
                ok = self._sfu_post({"op": "renew", "tickets": []}, timeout=SFU_ALIVE_TIMEOUT).get("r") == "ok"
            except Exception as e:       # kind only
                self.stats["sfu_down_" + type(e).__name__] += 1
                ok = False
            self.sfu_alive_ok, self.sfu_alive_at = ok, time.monotonic()
            return ok
        finally:
            self.sfu_alive_lock.release()

    def _sfu_renew_tickets(self):
        """Lock held: a renew ticket for every present member of every live group that used the forwarder."""
        out = []
        for room, g in self.groups.items():
            if getattr(g, "sfu_used", False) and g.ended_at is None:
                out += [self.sfu_ticket(room, s, g.max, "r") for s in g.members]
        return out

    def _sfu_sender(self):
        """Kicks, each tried again (0.5 s, 1 s, 2 s ... at most 10 s apart) until its ticket expires; and the lease
        round every sfu_renew seconds."""
        next_renew = time.monotonic() + self.sfu_renew
        while True:
            now = time.monotonic()
            due = min([j[2] for j in self.sfu_jobs] + [next_renew])
            if due > now:
                self.sfu_wake.wait(due - now)
            self.sfu_wake.clear()
            now = time.monotonic()
            if now >= next_renew:
                next_renew = now + self.sfu_renew
                with self.lock:
                    tickets = self._sfu_renew_tickets()
                for i in range(0, len(tickets), 400):
                    try:
                        self._sfu_post({"op": "renew", "tickets": tickets[i:i + 400]})
                        self.stats["sfu_renew"] += 1
                    except Exception as e:       # kind only
                        self.stats["sfu_renew_" + type(e).__name__] += 1
            for _ in range(len(self.sfu_jobs)):
                j = self.sfu_jobs.popleft()
                if j[2] > time.monotonic():
                    self.sfu_jobs.append(j)
                    continue
                try:
                    self._sfu_post({"op": "kick", "ticket": j[0]})
                    self.stats["sfu_kick"] += 1
                except Exception as e:       # kind only
                    self.stats["sfu_kick_" + type(e).__name__] += 1
                    if self.wall() + j[3] < j[1]:          # the forwarder may be restarting: again, until it expires
                        j[2], j[3] = time.monotonic() + j[3], min(j[3] * 2, 10.0)
                        self.sfu_jobs.append(j)
                    else:
                        self.stats["sfu_kick_lost"] += 1

    def _drop_member(self, g, s):
        super()._drop_member(g, s)
        self._sfu_kick(g, s, "k")

    def _end(self, g):
        if g.ended_at is None:
            self._sfu_kick(g, 0, "e")
        super()._end(g)

    def group_create(self, who, d):
        code, res = super().group_create(who, d)
        if res.get("r") == "ok":
            res["sfu"] = self.sfu_alive()          # the host's page caps a group at 4 without a (working) forwarder
        return code, res

    def group_sfu(self, who, d):
        """group.sfu {room, slot, cap} -> ok + ticket + max | none | wait | gone | limit."""
        why = self._check_gshape(d)
        if why:
            return self.bad(why)
        if not good_int(d.get("slot"), 0, 255):
            return self.bad("slot")
        if not self.sfu_alive():               # (no forwarder, or it is down: the mesh, never a dead end)
            return 200, {"r": "none"}
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            g = self.glive(d["room"])
            if g is None or g.ended_at is not None:
                return 200, {"r": "gone"}
            s = self.member_of(who, g, d)
            if s is None:
                return 200, {"r": "gone"}
            if not g.started or len(g.members) < 2:
                return 200, {"r": "wait"}
            n = getattr(g, "sfu_n", {})
            if n.get(s, 0) >= SFU_PER_SLOT:
                self.stats["limit_sfu"] += 1
                return 429, {"r": "limit"}
            n[s] = n.get(s, 0) + 1
            g.sfu_n, g.sfu_used = n, True
            g.topology = "sfu"                     # sticky: later joiners go straight to the forwarder (group.wait)
            self.stats["sfu_ticket"] += 1
            return 200, {"r": "ok", "ticket": self.sfu_ticket(d["room"], s, g.max, "j"), "max": g.max}


class App(SfuMixin, GroupMixin):
    """The state of one server: rooms, mailboxes, per-visitor counters. `clock` is injectable for tests."""

    def __init__(self, clock=time.monotonic, pow_bits=POW_BITS, max_ttl=MAX_TTL, wait_s=WAIT_S, group_max=GROUP_DEFAULT_MAX,
                 turn_secret=None, turn_urls=(), wall=time.time, sfu_secret=None, sfu_control=None, sfu_renew=None):
        self.clock, self.pow_bits, self.max_ttl, self.wait_s = clock, pow_bits, max_ttl, wait_s
        self.wall = wall                        # unix time: coturn reads the expiry in the username as such
        self.turn_secret = turn_secret if turn_secret and len(turn_secret) >= TURN_MIN_SECRET else None
        self.turn_urls = list(turn_urls) if self.turn_secret else []
        self.lock = threading.Lock()
        self.rooms, self.boxes = {}, {}
        self.links = {}                         # personal link id -> [box id, sealed link card, owner hash] (plan 5.7)
        self.retired = collections.OrderedDict()  # link id that stopped -> (owner hash, until)
        self.hits = collections.defaultdict(lambda: collections.defaultdict(collections.deque))
        self.visitor_bytes = collections.defaultdict(collections.deque)   # who -> (time, characters) into groups
        self.waits = 0
        self.waits_ip = collections.Counter()
        self.bytes = 0                          # blob characters held in rooms and boxes
        self.marks = collections.OrderedDict()  # hash of a used room id -> when the mark goes
        self.pow_key = secrets.token_bytes(32)  # challenges die with the process
        self.stats = collections.Counter()      # counters for the log: kinds only, never ids
        self._group_init(group_max)
        self._sfu_init(sfu_secret, sfu_control, sfu_renew or SFU_RENEW)

    # -- limits (call with the lock held) ----------------------------------------------------
    def limited(self, who, kind, lim, add=True):
        n, secs = lim
        now = self.clock()
        d = self.hits[kind][who]
        while d and d[0] <= now - secs:
            d.popleft()
        if len(d) >= n:
            return True
        if add:
            d.append(now)
        return False

    def count_wrong(self, who):
        self.hits["wrong"][who].append(self.clock())     # recorded even past the limit: a guesser stays blocked

    def wrong_blocked(self, who):
        return self.limited(who, "wrong", LIM_WRONG, add=False)

    # -- memory: blob bytes held (lock held) ---------------------------------------------------
    def set_queue(self, r, side, msgs):
        self.bytes -= sum(len(m[2]) + MSG_COST for m in r.q[side]) - sum(len(m[2]) + MSG_COST for m in msgs)
        r.q[side] = msgs

    def set_rings(self, b, rings):
        self.bytes -= sum(len(x[1]) + MSG_COST for x in b.rings) - sum(len(x[1]) + MSG_COST for x in rings)
        b.rings = rings

    @staticmethod
    def mark_of(room):
        return hashlib.sha256(b"osyr-call used " + room.encode()).digest()[:16]

    def marked(self, room):
        m = self.marks.get(self.mark_of(room))
        return m is not None and m > self.clock()

    # -- proof of work ---------------------------------------------------------------------------
    def challenge(self):
        exp = "%x" % int(self.clock() + CHALLENGE_TTL)
        rnd = secrets.token_hex(16)
        mac = hmac.new(self.pow_key, f"{exp}.{rnd}".encode(), hashlib.sha256).hexdigest()[:32]
        return f"{exp}.{rnd}.{mac}"

    def challenge_ok(self, c):
        if not (isinstance(c, str) and CHALLENGE_RE.fullmatch(c)):
            return False
        exp, rnd, mac = c.split(".")
        want = hmac.new(self.pow_key, f"{exp}.{rnd}".encode(), hashlib.sha256).hexdigest()[:32]
        return hmac.compare_digest(want, mac) and int(exp, 16) > self.clock()

    def proof_ok(self, ident, d):
        if self.pow_bits <= 0:
            return True
        c = d.get("challenge")
        return self.challenge_ok(c) and pow_ok(ident, d.get("pow"), self.pow_bits, c)

    # -- upkeep ------------------------------------------------------------------------------
    def purge(self):
        now = self.clock()
        with self.lock:
            self._group_purge(now)
            for who, vb in list(self.visitor_bytes.items()):
                while vb and vb[0][0] <= now - LIM_GROUP_VISITOR_BYTES[1]:
                    vb.popleft()
                if not vb:
                    del self.visitor_bytes[who]
            for k, r in list(self.rooms.items()):
                dead = (r.ended_at is not None and now >= r.ended_at + FORGET_AFTER_END) or \
                       (r.ended_at is None and now >= r.expires)
                if dead:
                    self.set_queue(r, "a", [])
                    self.set_queue(r, "b", [])
                    del self.rooms[k]
                    self.stats["rooms_forgotten"] += 1
                    if r.joined or r.ended_at is not None:      # this link is spent: it cannot open a room again
                        self.marks[self.mark_of(k)] = now + self.max_ttl
                        while len(self.marks) > MAX_MARKS:
                            self.marks.popitem(last=False)
                    r.cond.notify_all()      # the condition shares self.lock, held here
            for k, b in list(self.boxes.items()):
                if now >= b.expires:
                    self.set_rings(b, [])
                    if b.link is not None:
                        self.drop_link(b.link)
                    del self.boxes[k]
                    b.cond.notify_all()
                else:
                    self.set_rings(b, [x for x in b.rings if x[2] > now])
            while self.retired and next(iter(self.retired.values()))[1] <= now:
                self.retired.popitem(last=False)
            while self.marks and next(iter(self.marks.values())) <= now:
                self.marks.popitem(last=False)
            for kind in list(self.hits):
                per = self.hits[kind]
                horizon = 3600
                for who in list(per):
                    d = per[who]
                    while d and d[0] <= now - horizon:
                        d.popleft()
                    if not d:
                        del per[who]

    def counts(self):
        with self.lock:
            return {"rooms": len(self.rooms), "groups": len(self.groups), "boxes": len(self.boxes), "waits": self.waits, "bytes": self.bytes,
                    "marks": len(self.marks)}

    # -- ops ---------------------------------------------------------------------------------
    def handle(self, who, d):
        """Returns (http status, answer dict). `d` is a decoded JSON object."""
        op = d.get("op")
        fn = {"pow.challenge": self.pow_challenge, "room.create": self.room_create, "room.join": self.room_join, "room.peek": self.room_peek, "room.send": self.room_send,
              "room.recv": self.room_recv, "room.end": self.room_end, "turn.cred": self.turn_cred, "box.open": self.box_open,
              "box.ring": self.box_ring, "box.wait": self.box_wait, "link.set": self.link_set,
              "link.off": self.link_off, "link.get": self.link_get, "link.ring": self.link_ring,
              **{"group." + n: getattr(self, "group_" + n) for n in (
                  "create", "knock", "wait", "members", "admit", "deny", "remove", "lock", "unlock", "invite",
                  "send", "recv", "leave", "end", "sfu")}}.get(op) if isinstance(op, str) else None
        if fn is None:
            return 400, {"error": "unknown op"}
        with self.lock:
            if self.limited(who, "req", LIM_REQUESTS):
                self.stats["limit_requests"] += 1
                return 429, {"r": "limit"}
        res = fn(who, d)
        self.stats["op_" + op.replace(".", "_")] += 1
        return res

    @staticmethod
    def bad(why):
        return 400, {"error": why}

    def pow_challenge(self, who, d):
        return 200, {"r": "ok", "challenge": self.challenge(), "bits": max(0, self.pow_bits)}

    def room_create(self, who, d):
        room, jh, ttl = d.get("room"), d.get("join_hash"), d.get("ttl")
        if not (isinstance(room, str) and HEX32.fullmatch(room)):
            return self.bad("room")
        if not (isinstance(jh, str) and HEX64.fullmatch(jh)):
            return self.bad("join_hash")
        if not good_int(ttl, MIN_TTL, self.max_ttl):
            return self.bad("ttl")
        if not self.proof_ok(room, d):
            self.stats["bad_pow"] += 1
            return self.bad("pow")
        with self.lock:
            if self.limited(who, "rooms", LIM_ROOMS, add=False):
                self.stats["limit_rooms"] += 1
                return 429, {"r": "limit"}
            if room in self.rooms or self.marked(room):
                return 200, {"r": "exists"}
            if len(self.rooms) >= MAX_ROOMS or self.bytes >= MAX_BYTES - ROOM_BYTES:
                self.stats["limit_full"] += 1
                return 429, {"r": "limit"}
            self.limited(who, "rooms", LIM_ROOMS)
            r = Room(jh, self.clock(), ttl, threading.Condition(self.lock))
            self.rooms[room] = r
            return 200, {"r": "ok", "cap": r.cap["a"]}

    def live_room(self, room):
        """The room, if it exists and is not over (lock held)."""
        r = self.rooms.get(room) if isinstance(room, str) else None
        if r is None:
            return None
        now = self.clock()
        if r.ended_at is None and (now >= r.expires):
            return None
        return r

    def room_join(self, who, d):
        room, join = d.get("room"), d.get("join")
        if not (isinstance(room, str) and HEX32.fullmatch(room)):
            return self.bad("room")
        if not (isinstance(join, str) and HEX64.fullmatch(join)):
            return self.bad("join")
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            r = self.live_room(room)
            if r is None or r.ended_at is not None or r.joined:
                if r is None:
                    self.count_wrong(who)
                return 200, {"r": "gone"}
            h = hashlib.sha256(binascii.unhexlify(join)).hexdigest()
            if not hmac.compare_digest(h, r.join_hash):
                self.count_wrong(who)
                self.stats["wrong_join"] += 1
                return 200, {"r": "gone"}
            r.joined = True
            r.expires = self.clock() + JOINED_MAX
            r.cap["b"] = secrets.token_hex(16)
            return 200, {"r": "ok", "cap": r.cap["b"]}

    def room_peek(self, who, d):
        """Ring mode (docs/CALLS-PLAN.md 5.10): is this room still waiting for its guest? Read only."""
        room, join = d.get("room"), d.get("join")
        if not (isinstance(room, str) and HEX32.fullmatch(room)):
            return self.bad("room")
        if not (isinstance(join, str) and HEX64.fullmatch(join)):
            return self.bad("join")
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            r = self.rooms.get(room)
            h = hashlib.sha256(binascii.unhexlify(join)).hexdigest()
            if r is None or not hmac.compare_digest(h, r.join_hash):
                self.count_wrong(who)
                self.stats["wrong_peek"] += 1
                return 200, {"r": "gone"}
            if self.live_room(room) is None or r.ended_at is not None or r.joined:
                return 200, {"r": "gone"}
            return 200, {"r": "waiting"}

    def side_room(self, who, d):
        """(room, side) when the room is live and the cap is that side's; else None (lock held)."""
        side, cap = d.get("side"), d.get("cap")
        r = self.live_room(d.get("room"))
        if r is None or side not in ("a", "b") or not (isinstance(cap, str) and HEX32.fullmatch(cap)):
            return None
        mine = r.cap[side]
        if mine is None or not hmac.compare_digest(mine, cap):
            self.count_wrong(who)
            self.stats["wrong_cap"] += 1
            return None
        return r, side

    def turn_cred(self, who, d):
        if "slot" in d:
            return self.group_turn_cred(who, d)
        why = self.check_room_shape(d)
        if why:
            return self.bad(why)
        if not self.turn_secret or not self.turn_urls:
            return 200, {"r": "none"}
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            sr = self.side_room(who, d)
            if sr is None or sr[0].ended_at is not None or not sr[0].joined:
                return 200, {"r": "gone"}
            r, side = sr
            if r.turn_n[side] >= TURN_PER_SIDE:
                self.stats["limit_turn"] += 1
                return 429, {"r": "limit"}
            r.turn_n[side] += 1
            left = max(0, r.expires - self.clock())
            ttl = int(left) + TURN_GRACE
            user = "%d:%s" % (int(self.wall()) + ttl, secrets.token_hex(4))
            mac = hmac.new(self.turn_secret, user.encode(), hashlib.sha1).digest()
            self.stats["turn_cred"] += 1
            return 200, {"r": "ok", "urls": self.turn_urls, "username": user,
                         "credential": base64.b64encode(mac).decode(), "ttl": ttl}

    def turn_answer(self, left):
        ttl = int(max(0, left)) + TURN_GRACE
        user = "%d:%s" % (int(self.wall()) + ttl, secrets.token_hex(4))
        mac = hmac.new(self.turn_secret, user.encode(), hashlib.sha1).digest()
        self.stats["turn_cred"] += 1
        return 200, {"r": "ok", "urls": self.turn_urls, "username": user,
                     "credential": base64.b64encode(mac).decode(), "ttl": ttl}

    def group_turn_cred(self, who, d):
        """turn.cred {room, slot, cap} for a member of a group (the page's relay-only mode, GROUP-CALLS-PLAN G-D4).
        TURN_PER_SIDE per slot; expiry = the group's end (at most 4 h) + TURN_GRACE."""
        why = self._check_gshape(d)
        if why:
            return self.bad(why)
        if not good_int(d.get("slot"), 0, 255):
            return self.bad("slot")
        if not self.turn_secret or not self.turn_urls:
            return 200, {"r": "none"}
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            g = self.glive(d["room"])
            if g is None or g.ended_at is not None:
                return 200, {"r": "gone"}
            s = self.member_of(who, g, d)
            if s is None:
                return 200, {"r": "gone"}
            if not g.started or len(g.members) < 2:     # nobody to talk to yet: no relay (review G4.4)
                return 200, {"r": "wait"}
            if g.turn_n.get(s, 0) >= TURN_PER_SIDE:
                self.stats["limit_turn"] += 1
                return 429, {"r": "limit"}
            g.turn_n[s] = g.turn_n.get(s, 0) + 1
            return self.turn_answer(g.expires - self.clock())

    def check_room_shape(self, d, side=True):
        if not (isinstance(d.get("room"), str) and HEX32.fullmatch(d["room"])):
            return "room"
        if side and d.get("side") not in ("a", "b"):
            return "side"
        if not (isinstance(d.get("cap"), str) and HEX32.fullmatch(d["cap"])):
            return "cap"
        return None

    def room_send(self, who, d):
        why = self.check_room_shape(d)
        if why:
            return self.bad(why)
        if not good_int(d.get("seq"), 0, 2 ** 31):
            return self.bad("seq")
        if not good_blob(d.get("blob")):
            return self.bad("blob")
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            sr = self.side_room(who, d)
            if sr is None or sr[0].ended_at is not None:
                return 200, {"r": "gone"}
            r, side = sr
            if r.last[side] == send_key(None, d["seq"], d["blob"]):     # a retry of the last send (its answer was lost)
                return 200, {"r": "ok", "n": r.n[side]}
            size = len(d["blob"])
            if r.n[side] >= SENDS_PER_SIDE or r.sent_bytes + size > ROOM_BYTES:
                self.stats["limit_messages"] += 1
                return 429, {"r": "limit"}
            if self.bytes + size + MSG_COST > MAX_BYTES:
                self.stats["limit_bytes"] += 1
                return 429, {"r": "limit"}
            r.n[side] += 1
            r.last[side] = send_key(None, d["seq"], d["blob"])
            r.sent_bytes += size
            self.bytes += size + MSG_COST
            r.q[side].append((r.n[side], d["seq"], d["blob"]))
            r.cond.notify_all()
            return 200, {"r": "ok", "n": r.n[side]}

    def room_recv(self, who, d):
        why = self.check_room_shape(d)
        if why:
            return self.bad(why)
        if not good_int(d.get("after"), 0, 2 ** 31):
            return self.bad("after")
        after = d["after"]
        deadline = time.monotonic() + self.wait_s
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            sr = self.side_room(who, d)
            if sr is None:
                return 200, {"r": "gone"}
            if self.waits >= MAX_WAITS or self.waits_ip[who] >= MAX_WAITS_PER_BUCKET:
                self.stats["limit_waits"] += 1
                return 429, {"r": "limit"}
            me = object()
            sr[0].waiter[sr[1]] = me       # one wait per room side: an older one answers now
            sr[0].cond.notify_all()
            self.waits += 1
            self.waits_ip[who] += 1
            try:
                while True:
                    sr = self.side_room(who, d)
                    if sr is None:
                        return 200, {"r": "gone"}
                    r, side = sr
                    other = "b" if side == "a" else "a"
                    self.set_queue(r, other, [m for m in r.q[other] if m[0] > after])   # what was read is dropped
                    left = deadline - time.monotonic()
                    if r.waiter[side] is not me:      # a newer wait took over: this answer goes nowhere useful
                        return 200, {"r": "ok", "msgs": [], "joined": r.joined, "ended": r.ended_at is not None}
                    if r.q[other] or r.ended_at is not None or left <= 0:
                        msgs = [{"n": n, "seq": s, "blob": b} for n, s, b in r.q[other]]
                        return 200, {"r": "ok", "msgs": msgs, "joined": r.joined, "ended": r.ended_at is not None}
                    r.cond.wait(min(left, 1.0))
            finally:
                r0 = self.rooms.get(d["room"])
                if r0 is not None and r0.waiter.get(d["side"]) is me:
                    r0.waiter[d["side"]] = None
                self.waits -= 1
                self.waits_ip[who] -= 1
                if self.waits_ip[who] <= 0:
                    del self.waits_ip[who]

    def room_end(self, who, d):
        why = self.check_room_shape(d, side=False)
        if why:
            return self.bad(why)
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            r = self.live_room(d["room"])
            if r is None:
                return 200, {"r": "gone"}
            side = next((s for s in ("a", "b") if r.cap[s] and hmac.compare_digest(r.cap[s], d["cap"])), None)
            if side is None:
                self.count_wrong(who)
                return 200, {"r": "gone"}
            if r.ended_at is None:
                r.ended_at = self.clock()
                self.set_queue(r, "a", [])
                self.set_queue(r, "b", [])
                r.cond.notify_all()
            return 200, {"r": "ok"}

    # -- mailboxes ---------------------------------------------------------------------------
    def box_open(self, who, d):
        box, bh = d.get("box"), d.get("box_hash")
        if not (isinstance(box, str) and HEX32.fullmatch(box)):
            return self.bad("box")
        if not (isinstance(bh, str) and HEX64.fullmatch(bh)):
            return self.bad("box_hash")
        if not self.proof_ok(box, d):
            self.stats["bad_pow"] += 1
            return self.bad("pow")
        with self.lock:
            if self.limited(who, "boxes", LIM_BOXES, add=False):
                return 429, {"r": "limit"}
            b = self.boxes.get(box)
            if b is not None:
                if hmac.compare_digest(b.box_hash, bh):        # the owner opening it again
                    b.expires = self.clock() + BOX_TTL
                    return 200, {"r": "ok"}
                return 200, {"r": "exists"}
            if len(self.boxes) >= MAX_BOXES:
                return 429, {"r": "limit"}
            self.limited(who, "boxes", LIM_BOXES)
            self.boxes[box] = Box(bh, self.clock(), threading.Condition(self.lock))
            return 200, {"r": "ok"}

    def box_ring(self, who, d):
        box = d.get("box")
        if not (isinstance(box, str) and HEX32.fullmatch(box)):
            return self.bad("box")
        if not good_blob(d.get("blob")):
            return self.bad("blob")
        with self.lock:
            if self.limited(who, "rings", LIM_RINGS):
                self.stats["limit_rings"] += 1
                return 429, {"r": "limit"}
            b = self.boxes.get(box)
            if b is None:
                return 200, {"r": "gone"}
            now = self.clock()
            return self.add_ring(b, d["blob"], now + RING_TTL, False)

    def add_ring(self, b, blob, expires, via_link):
        """A ring into a box (lock held): pending and memory caps, then the box's waiter is woken."""
        now = self.clock()
        self.set_rings(b, [x for x in b.rings if x[2] > now])
        if len(b.rings) >= MAX_RINGS_PENDING:
            self.stats["limit_box_full"] += 1
            return 429, {"r": "limit"}
        if self.bytes + len(blob) + MSG_COST > MAX_BYTES:
            self.stats["limit_bytes"] += 1
            return 429, {"r": "limit"}
        b.n += 1
        self.bytes += len(blob) + MSG_COST
        b.rings.append((b.n, blob, expires, via_link))
        b.cond.notify_all()
        return 200, {"r": "ok"}

    def box_wait(self, who, d):
        box, key = d.get("box"), d.get("key")
        if not (isinstance(box, str) and HEX32.fullmatch(box)):
            return self.bad("box")
        if not (isinstance(key, str) and HEX64.fullmatch(key)):
            return self.bad("key")
        if not good_int(d.get("after"), 0, 2 ** 31):
            return self.bad("after")
        after = d["after"]
        deadline = time.monotonic() + self.wait_s
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            key_hash = hashlib.sha256(binascii.unhexlify(key)).hexdigest()
            b = self.boxes.get(box)
            if b is None:
                return 200, {"r": "gone"}
            if not hmac.compare_digest(key_hash, b.box_hash):
                self.count_wrong(who)
                return 200, {"r": "gone"}
            if self.waits >= MAX_WAITS or self.waits_ip[who] >= MAX_WAITS_PER_BUCKET:
                self.stats["limit_waits"] += 1
                return 429, {"r": "limit"}
            me = object()
            b.waiter = me                  # one wait per box: an older one answers now
            b.cond.notify_all()
            self.waits += 1
            self.waits_ip[who] += 1
            try:
                while True:
                    b = self.boxes.get(box)
                    if b is None:
                        return 200, {"r": "gone"}
                    if not hmac.compare_digest(key_hash, b.box_hash):
                        return 200, {"r": "gone"}
                    now = self.clock()
                    b.expires = now + BOX_TTL
                    self.set_rings(b, [x for x in b.rings if x[0] > after and x[2] > now])
                    left = deadline - time.monotonic()
                    if b.waiter is not me:
                        return 200, {"r": "ok", "rings": []}
                    if b.rings or left <= 0:
                        return 200, {"r": "ok", "rings": [dict({"n": x[0], "blob": x[1]}, **({"link": True} if x[3] else {}))
                                                          for x in b.rings]}
                    b.cond.wait(min(left, 1.0))
            finally:
                b0 = self.boxes.get(box)
                if b0 is not None and b0.waiter is me:
                    b0.waiter = None
                self.waits -= 1
                self.waits_ip[who] -= 1
                if self.waits_ip[who] <= 0:
                    del self.waits_ip[who]

    # -- the personal call link (plan 5.7) -------------------------------------------------------
    def owned_box(self, who, d):
        """(None, the box) when `box` and `key` are the owner's; else (an answer, None). Lock held."""
        box, key = d.get("box"), d.get("key")
        if not (isinstance(box, str) and HEX32.fullmatch(box)):
            return self.bad("box"), None
        if not (isinstance(key, str) and HEX64.fullmatch(key)):
            return self.bad("key"), None
        if self.wrong_blocked(who):
            return (429, {"r": "limit"}), None
        b = self.boxes.get(box)
        if b is None:
            return (200, {"r": "gone"}), None
        if not hmac.compare_digest(hashlib.sha256(binascii.unhexlify(key)).hexdigest(), b.box_hash):
            self.count_wrong(who)
            return (200, {"r": "gone"}), None
        return None, b

    def drop_link(self, link):
        """A link stops (lock held): its card is forgotten, its id retired so that only its owner may set it again."""
        held = self.links.pop(link, None)
        if held is None:
            return
        self.bytes -= len(held[1]) + MSG_COST
        self.retired.pop(link, None)
        self.retired[link] = (held[2], self.clock() + RETIRED_TTL)
        while len(self.retired) > MAX_RETIRED:
            self.retired.popitem(last=False)

    def link_set(self, who, d):
        link, blob, own = d.get("link"), d.get("blob"), d.get("own")
        if not (isinstance(link, str) and HEX32.fullmatch(link)):
            return self.bad("link")
        if not (good_blob(blob) and len(blob) <= LINK_BLOB):
            return self.bad("blob")
        if not (isinstance(own, str) and HEX32.fullmatch(own)):
            return self.bad("own")
        tag = hashlib.sha256(binascii.unhexlify(own)).hexdigest()
        with self.lock:
            res, b = self.owned_box(who, d)
            if res:
                return res
            held = self.links.get(link)
            if held is not None and (held[0] != d["box"] or not hmac.compare_digest(held[2], tag)):
                return 200, {"r": "exists"}                 # (16 random bytes: only a copied id gets here)
            old = self.retired.get(link)
            if held is None and old is not None and not hmac.compare_digest(old[0], tag):
                self.count_wrong(who)
                return 200, {"r": "exists"}                 # a retired id: only its owner takes it back
            new_bytes = len(blob) + MSG_COST - (len(held[1]) + MSG_COST if held else 0)
            if self.bytes + new_bytes > MAX_BYTES or (b.link is None and len(self.links) >= MAX_BOXES):
                return 429, {"r": "limit"}
            if b.link is not None and b.link != link:
                self.drop_link(b.link)                      # the old link stops at once
            self.retired.pop(link, None)
            b.link = link
            self.bytes += new_bytes
            self.links[link] = [d["box"], blob, tag]
            b.expires = self.clock() + BOX_TTL
            return 200, {"r": "ok"}

    def link_off(self, who, d):
        with self.lock:
            res, b = self.owned_box(who, d)
            if res:
                return res
            if b.link is not None:
                self.drop_link(b.link)
                b.link = None
            return 200, {"r": "ok"}

    def live_link(self, link):
        """(box, link card) of a live personal link, or None (lock held)."""
        held = self.links.get(link)
        if held is None:
            return None
        b = self.boxes.get(held[0])
        if b is None or b.link != link:
            self.drop_link(link)
            return None
        return b, held[1]

    def link_get(self, who, d):
        link = d.get("link")
        if not (isinstance(link, str) and HEX32.fullmatch(link)):
            return self.bad("link")
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            got = self.live_link(link)
            if got is None:
                self.count_wrong(who)
                return 200, {"r": "gone"}
            return 200, {"r": "ok", "blob": got[1]}

    def link_ring(self, who, d):
        link = d.get("link")
        if not (isinstance(link, str) and HEX32.fullmatch(link)):
            return self.bad("link")
        if not good_blob(d.get("blob")):
            return self.bad("blob")
        if not self.proof_ok(link, d):
            self.stats["bad_pow"] += 1
            return self.bad("pow")
        with self.lock:
            if self.wrong_blocked(who):
                return 429, {"r": "limit"}
            got = self.live_link(link)
            if got is None:
                self.count_wrong(who)
                return 200, {"r": "gone"}
            mine = link + "/" + who
            if any(self.limited(mine, "link_visitor_%d" % i, lim, add=False) for i, lim in enumerate(LIM_LINK_VISITOR)) \
                    or any(self.limited(link, "link_rings_%d" % i, lim, add=False) for i, lim in enumerate(LIM_LINK_RINGS)) \
                    or self.limited(who, "rings", LIM_RINGS):
                self.stats["limit_link_rings"] += 1
                return 429, {"r": "limit"}
            for i, lim in enumerate(LIM_LINK_VISITOR):
                self.limited(mine, "link_visitor_%d" % i, lim)
            for i, lim in enumerate(LIM_LINK_RINGS):
                self.limited(link, "link_rings_%d" % i, lim)
            self.stats["link_rings"] += 1
            return self.add_ring(got[0], d["blob"], self.clock() + LINK_RING_TTL, True)


class Handler(BaseHTTPRequestHandler):
    server_version = "osyr-call"
    sys_version = ""
    timeout = 30          # a client that stops sending does not hold a thread for ever

    def log_message(self, fmt, *a):      # no request line, no address: nothing per request is logged
        pass

    def log_error(self, fmt, *a):
        pass

    def client_ip(self):
        # One proxy (Apache on this machine) appends the real address at the end of X-Forwarded-For. From
        # any other peer the header means nothing.
        peer = self.client_address[0]
        if peer not in ("127.0.0.1", "::1"):
            return peer
        last = ",".join(self.headers.get_all("X-Forwarded-For", [])).split(",")[-1].strip()
        try:
            ipaddress.ip_address(last)
        except ValueError:
            return peer
        return last

    def answer(self, code, obj, extra=()):
        body = json.dumps(obj, separators=(",", ":")).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass
        self.close_connection = True

    def refuse(self, code, text, extra=()):
        """An early refusal: the unread body is dropped with the connection."""
        self.answer(code, {"error": text}, extra)

    def do_GET(self):
        self.refuse(405, "POST only", [("Allow", "POST")])

    do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = do_GET

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path not in PREFIXES:
            return self.refuse(404, "not found")
        cl = self.headers.get("Content-Length")
        if cl is None:
            return self.refuse(411, "Content-Length required")
        if not (cl.isascii() and cl.isdigit()) or len(cl) > 9:
            return self.refuse(400, "bad Content-Length")
        if int(cl) > MAX_BODY:
            return self.refuse(413, "too large")
        try:
            raw = self.rfile.read(int(cl))
        except OSError:
            return
        if len(raw) != int(cl):
            return self.refuse(400, "body truncated")
        try:
            text = raw.decode("utf-8")          # strict: anything else is malformed (UnicodeDecodeError)
            d = json.loads(text) if json_depth(text) <= MAX_DEPTH else None
        except (ValueError, RecursionError):
            d = None
        if not isinstance(d, dict):
            return self.refuse(400, "a JSON object is required")
        who = bucket(self.client_ip())
        try:
            code, res = self.server.app.handle(who, d)
        except Exception as e:      # kind only: the request has ids in it
            self.server.app.stats["error_" + type(e).__name__] += 1
            return self.refuse(500, "server error")
        self.answer(code, res, [("Retry-After", "60")] if code == 429 else ())


def make_server(app, port=0, host="127.0.0.1"):
    threading.stack_size(512 * 1024)       # one thread per request; long polls hold theirs (TasksMax in the unit)
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    srv.app = app
    return srv


def upkeep_loop(app, log_every=600):
    last = time.monotonic()
    while True:
        time.sleep(1)
        app.purge()
        if time.monotonic() - last >= log_every:
            last = time.monotonic()
            with app.lock:
                snap = dict(app.stats)
                app.stats.clear()
            print("stats " + json.dumps({**snap, **app.counts()}, sort_keys=True), flush=True)


def main(argv=None):
    global MAX_WAITS
    p = argparse.ArgumentParser(description="OSYR private calls signalling server")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the server on 127.0.0.1")
    s.add_argument("--port", type=int, default=8094)
    s.add_argument("--pow-bits", type=int, default=POW_BITS)
    s.add_argument("--max-ttl", type=int, default=MAX_TTL, help="at most %d" % MAX_TTL)
    s.add_argument("--group-max", type=int, default=GROUP_DEFAULT_MAX,
                   help="most members of a group call (default %d, at most %d)" % (GROUP_DEFAULT_MAX, GROUP_HARD_MAX))
    s.add_argument("--max-waits", type=int, default=MAX_WAITS,
                   help="long polls in all; behind Apache keep it well under its MaxRequestWorkers, since each "
                        "long poll holds one Apache worker and the rest of the site needs the others")
    s.add_argument("--turn-secret-file", help="coturn's static-auth-secret (at least 32 bytes), read once at start")
    s.add_argument("--turn-url", action="append", default=[],
                   help="a TURN/STUN URL handed to room members with credentials; repeatable")
    s.add_argument("--sfu-secret-file", help="the secret shared with osyr-sfu (at least 32 bytes): enables group.sfu")
    s.add_argument("--sfu-control", default="http://127.0.0.1:8096/v1", help="osyr-sfu's local URL, for kicks")
    args = p.parse_args(argv)
    sfu_secret = None
    if args.sfu_secret_file:
        with open(args.sfu_secret_file, "rb") as f:
            sfu_secret = f.read().strip()
        if len(sfu_secret) < TURN_MIN_SECRET:
            p.error("the forwarder secret must be at least %d bytes" % TURN_MIN_SECRET)
        if not re.fullmatch(r"http://(127\.0\.0\.1|\[::1\]|localhost):\d{1,5}/[A-Za-z0-9/_.-]*", args.sfu_control):
            p.error("--sfu-control must be a local http URL")
    secret = None
    if args.turn_secret_file:
        with open(args.turn_secret_file, "rb") as f:
            secret = f.read().strip()
        if len(secret) < TURN_MIN_SECRET:
            p.error("the TURN secret must be at least %d bytes" % TURN_MIN_SECRET)
        if not args.turn_url or not all(TURN_URL_RE.fullmatch(u) for u in args.turn_url):
            p.error("--turn-url is required with a secret and must look like turns:host:5349?transport=tcp")
    MAX_WAITS = max(MAX_WAITS_PER_BUCKET, min(args.max_waits, MAX_WAITS))
    app = App(pow_bits=args.pow_bits, max_ttl=min(args.max_ttl, MAX_TTL), group_max=args.group_max,
              turn_secret=secret, turn_urls=args.turn_url, sfu_secret=sfu_secret, sfu_control=args.sfu_control)
    srv = make_server(app, args.port)
    threading.Thread(target=upkeep_loop, args=(app,), daemon=True).start()
    print(f"call-server on 127.0.0.1:{srv.server_address[1]}, RAM only", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
