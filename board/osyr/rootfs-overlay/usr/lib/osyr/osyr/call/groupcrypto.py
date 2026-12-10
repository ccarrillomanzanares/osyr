"""Private group calls: the crypto core, Python reference (docs/GROUP-CALLS-PLAN.md, sections 5 and 6).

The byte layout of every value is in GROUP-CALLS-PLAN.md 5.3; the page runs the same in
usr/share/osyr/call/groupcrypto.js and tests/group_vectors.json (made here) checks both give the same bytes.

  group_link_string / parse_group_link / derive_group_link    the g1 link
  kid_of / split_kid                                         KID = slot*2^32 + epoch*2^16 + step
  GroupSealer / GroupOpener                                  voice frames with sender keys, padded to 64
  GroupMember                                                pairs (1:1 handshake per pair), epochs, sender
                                                             keys, group check code with commit/reveal

GroupMember is transport-free: receive(from_slot, blob) and the actions return a list of (to_slot, blob) to
send with group.send. Randomness comes from rng(label, n) (os.urandom by default; tests pass a fixed one, and
the labels make the JS draw the same bytes).
"""
import hashlib
import hmac
import json
import os
import time

from osyr.call import callcrypto as cc
from osyr.call.callcrypto import NotSecure, b64url, from_b64url
from osyr.sync import crypto as _c

MAX_MEMBERS = 32          # roster size the code accepts (the plan's target is 25)
MAX_PEERS = 2 * MAX_MEMBERS   # pairs being made or alive at once
GROUP_PAD = 64            # padding unit of the group voice profile (Opus 24 kbit/s CBR, 60-byte frames)
STEP = 2 ** 20            # frames per ratchet step
GCTR_MAX = 2 ** 36        # counter limit per sender and epoch (step < 2^16)
KEEP_OLD_MS = 2000        # an old epoch's keys live this long after the switch
EARLY_EPOCHS = 4          # control messages for up to this many epochs ahead are held
EARLY_MAX = 8 * MAX_MEMBERS


def _u16(n):
    return n.to_bytes(2, "big")


def _u32(n):
    return n.to_bytes(4, "big")


def _now_ms():
    return time.monotonic() * 1000


# ---------- link ----------

def group_link_string(s):
    if len(s) != 32:
        raise ValueError("the link secret must be 32 bytes")
    return "g1." + b64url(s)


def parse_group_link(text):
    frag = text.split("#", 1)[1] if "#" in text else text
    if not frag.startswith("g1."):
        raise ValueError("not a group call link")
    return from_b64url(frag[3:], 32)


def derive_group_link(s):
    if len(s) != 32:
        raise ValueError("the link secret must be 32 bytes")
    join = _c.hkdf(s, b"osyr-group join v1", 32)
    return {"room": _c.hkdf(s, b"osyr-group room v1", 16), "join": join, "join_hash": cc.sha256(join),
            "psk": _c.hkdf(s, b"osyr-group psk v1", 32)}


# ---------- frames ----------

def kid_of(slot, epoch, step):
    if not (0 <= slot < 65536 and 0 <= epoch < 65536 and 0 <= step < 65536):
        raise ValueError("KID out of range")
    return (slot << 32) | (epoch << 16) | step


def split_kid(kid):
    return kid >> 32, (kid >> 16) & 0xFFFF, kid & 0xFFFF


def frame_keys(K, slot, epoch):
    tail = _u16(slot) + _u16(epoch)
    return _c.hkdf(K, b"osyr-group frame key v1" + tail, 32), _c.hkdf(K, b"osyr-group frame salt v1" + tail, 12)


def ratchet(key):
    return _c.hkdf(key, b"osyr-group ratchet v1", 32)


def pad(frame, unit=GROUP_PAD):
    if len(frame) > 65535:
        raise ValueError("frame too large")
    size = -(-(len(frame) + 2) // unit) * unit
    return _u16(len(frame)) + frame + bytes(size - len(frame) - 2)


def unpad(p, unit=GROUP_PAD):
    if len(p) < unit or len(p) % unit:
        return None
    n = int.from_bytes(p[:2], "big")
    if n + 2 > len(p) or -(-(n + 2) // unit) * unit != len(p) or any(p[n + 2:]):
        return None
    return bytes(p[2:n + 2])


def _nonce(salt, ctr):
    return bytes(a ^ b for a, b in zip(salt, bytes(4) + ctr.to_bytes(8, "big")))


class GroupSealer:
    """One per member, for every connection (one counter). set_key() at each epoch switch."""

    def __init__(self, slot, unit=GROUP_PAD):
        self.slot, self.unit = slot, unit
        self.epoch, self.ctr, self._keys = None, 0, None

    def set_key(self, epoch, K, start_counter=0):   # start_counter: tests only
        base, salt = frame_keys(K, self.slot, epoch)
        self.epoch, self.ctr, self.salt = epoch, start_counter, salt
        key, step = base, 0
        for _ in range(start_counter // STEP):
            key, step = ratchet(key), step + 1
        self._keys = (step, key)

    def seal(self, frame):
        if self.epoch is None:
            raise RuntimeError("no sender key yet")
        ctr = self.ctr
        if ctr >= GCTR_MAX:
            raise RuntimeError("frame counter exhausted")
        self.ctr += 1
        step = ctr // STEP
        while self._keys[0] < step:
            self._keys = (self._keys[0] + 1, ratchet(self._keys[1]))
        header = cc.frame_header(kid_of(self.slot, self.epoch, step), ctr)
        return header + _c._encrypt(self._keys[1], _nonce(self.salt, ctr), pad(frame, self.unit), header)


class _Stream:
    def __init__(self, K, slot, epoch):
        base, self.salt = frame_keys(K, slot, epoch)
        self.keys, self.top = {0: base}, 0
        self.highest, self.seen, self.expires = -1, set(), None


class GroupOpener:
    """open(buf) -> (slot, frame) or None (dropped; the reason counted in self.dropped)."""

    def __init__(self, unit=GROUP_PAD):
        self.unit = unit
        self.streams = {}   # (slot, epoch) -> _Stream
        self.dropped = {"bad": 0, "replay": 0, "old": 0, "nokey": 0}

    def add_key(self, slot, epoch, K):
        if (slot, epoch) not in self.streams:
            self.streams[(slot, epoch)] = _Stream(K, slot, epoch)

    def retire(self, below_epoch, at_ms):
        """Keys of epochs below this one die at at_ms (frames in flight still open until then)."""
        for (slot, e), st in self.streams.items():
            if e < below_epoch and (st.expires is None or st.expires > at_ms):
                st.expires = at_ms

    def forget(self, slot):
        for k in [k for k in self.streams if k[0] == slot]:
            del self.streams[k]

    def open(self, buf, now_ms=None):
        now = _now_ms() if now_ms is None else now_ms
        for k in [k for k, st in self.streams.items() if st.expires is not None and st.expires <= now]:
            del self.streams[k]     # wiped
        h = cc.parse_frame_header(buf)
        if not h or len(buf) < h[2] + 16:
            self.dropped["bad"] += 1
            return None
        kid, ctr, n = h
        slot, epoch, step = split_kid(kid)
        if kid >= 2 ** 48 or step != ctr // STEP or ctr >= GCTR_MAX:
            self.dropped["bad"] += 1
            return None
        st = self.streams.get((slot, epoch))
        if st is None:
            self.dropped["nokey"] += 1
            return None
        if ctr <= st.highest - cc.REPLAY_WINDOW:
            self.dropped["old"] += 1
            return None
        if ctr in st.seen:
            self.dropped["replay"] += 1
            return None
        if step in st.keys:
            key = st.keys[step]
        elif step == st.top + 1:
            key = ratchet(st.keys[st.top])
        else:
            self.dropped["nokey"] += 1
            return None
        body = buf[n:]
        try:
            pt = _c._decrypt(key, _nonce(st.salt, ctr), body[:-16], body[-16:], buf[:n])
        except _c.BadData:
            pt = None
        pt = unpad(pt, self.unit) if pt is not None else None
        if pt is None:
            self.dropped["bad"] += 1
            return None
        if step == st.top + 1:      # only an authentic frame moves the ratchet
            st.keys[step], st.top = key, step
            st.keys = {s: k for s, k in st.keys.items() if s >= step - 1}
        st.seen.add(ctr)
        if ctr > st.highest:
            st.highest = ctr
            st.seen = {c for c in st.seen if c > ctr - cc.REPLAY_WINDOW}
        return slot, pt


# ---------- views and the group code (section 6) ----------

def encode_view(epoch, host, roster, owner, entries):
    """entries: {peer: (gen, th)} for every other roster slot."""
    out = _u32(epoch) + _u16(host) + bytes([len(roster)]) + b"".join(_u16(s) for s in roster) + _u16(owner)
    for k in sorted(entries):
        gen, th = entries[k]
        out += _u16(k) + _u32(gen) + th
    return out


def parse_view(v):
    """-> (epoch, host, roster, owner, {peer: (gen, th)}) or raises ValueError."""
    if len(v) < 7:
        raise ValueError("short view")
    epoch, host, n = int.from_bytes(v[:4], "big"), int.from_bytes(v[4:6], "big"), v[6]
    o = 7 + 2 * n
    if len(v) != o + 2 + 38 * (n - 1) or n < 2:
        raise ValueError("view size")
    roster = [int.from_bytes(v[7 + 2 * i:9 + 2 * i], "big") for i in range(n)]
    owner = int.from_bytes(v[o:o + 2], "big")
    entries, o = {}, o + 2
    for _ in range(n - 1):
        k, gen, th = int.from_bytes(v[o:o + 2], "big"), int.from_bytes(v[o + 2:o + 6], "big"), v[o + 6:o + 38]
        entries[k] = (gen, th)
        o += 38
    return epoch, host, roster, owner, entries


def view_commit(r, v):
    return cc.sha256(b"osyr-group commit v1", r, v)


def group_code(room, epoch, items):
    """items: {slot: (r, V)} for every roster slot -> 4 indexes into SAS_EMOJI."""
    h = hashlib.sha256(b"osyr-group sas v1" + room + _u32(epoch))
    for slot in sorted(items):
        r, v = items[slot]
        h.update(_u16(slot) + r + _u16(len(v)) + v)
    x = int.from_bytes(h.digest()[:3], "big")
    return [(x >> sh) & 63 for sh in (18, 12, 6, 0)]


# ---------- the member ----------

def _valid_roster(roster):
    return (isinstance(roster, list) and 2 <= len(roster) <= MAX_MEMBERS
            and all(type(s) is int and 0 <= s < 65536 for s in roster) and roster == sorted(set(roster)))


def _caps_prefix(a, b, gen):
    return f"group={a}.{b}.{gen}"


class _Epoch:
    def __init__(self, e, host, roster, my_key):
        self.e, self.host, self.roster = e, host, roster
        self.my_key = my_key
        self.sent_key = {}    # peer -> (gen, th) of the pair that carried my key
        self.keys = {}        # peer -> K
        self.recv_key = {}    # peer -> (gen, th) of the pair that carried its key
        self.commits, self.reveals = {}, {}
        self.r = self.view = None
        self.commit_sent = self.reveal_sent = False
        self.code = None


class GroupMember:
    """One member's side of a group call. Every method returns [(to_slot, blob)] to send."""

    def __init__(self, s, slot, caps="", rng=None, host=0):
        if not (type(slot) is int and 0 <= slot < 65536):
            raise ValueError("bad slot")
        if caps:
            cc._check_caps(caps)
        self.s, self.slot, self.host, self.caps = s, slot, host, caps
        self.link = derive_group_link(s)
        self.rng = rng or (lambda label, n: os.urandom(n))
        self.pairs = {}      # peer -> {gen: handshake}
        self.gone = set()    # slots that left or were removed: nothing more from them
        self.epoch, self.cur = 0, None     # last accepted epoch and its state
        self.active = 0      # epoch whose key the sealer uses
        self.early = []      # (from, gen, msg) for an epoch not announced yet
        self.failed = None
        self.warnings = []   # pair failures with someone outside the roster (not fatal)
        self.sealer, self.opener = GroupSealer(slot), GroupOpener()
        self.codes = {}

    # --- helpers

    def _fail(self, why):
        if not self.failed:
            self.failed = why
            self.pairs, self.cur = {}, None
            self.sealer, self.opener = GroupSealer(self.slot), GroupOpener()
        raise NotSecure(why)

    def _guard(self, ok, why):
        if not ok:
            self._fail(why)

    @property
    def roster(self):
        return list(self.cur.roster) if self.cur else []

    @property
    def code(self):
        return self.codes.get(self.epoch)

    def ready_pair(self, peer):
        """The newest ready generation with this peer: (gen, handshake) or None."""
        ready = [(g, h) for g, h in self.pairs.get(peer, {}).items() if h.ready]
        return max(ready, key=lambda x: x[0]) if ready else None

    def _caps(self, peer, gen):
        a, b = min(self.slot, peer), max(self.slot, peer)
        return _caps_prefix(a, b, gen) + (";" + self.caps if self.caps else "")

    def _check_peer_caps(self, peer, gen, hs):
        theirs = getattr(hs, "caps_b" if hs.side == "a" else "caps_a", None)
        if theirs is None:
            return
        want = _caps_prefix(min(self.slot, peer), max(self.slot, peer), gen)
        if not (theirs == want or theirs.startswith(want + ";")):
            hs._fail("the pair's slots do not match")

    def _seal(self, peer, msg):
        gen, hs = self.ready_pair(peer)
        return peer, {"p": gen, "m": hs.seal_signal(msg)}

    # --- pairs

    def connect(self, peer):
        """Start (or restart: a new generation) the pair with a peer. Only the higher slot starts; for a
        higher peer this returns [] and the pair begins when its commit arrives."""
        if self.failed:
            raise NotSecure(self.failed)
        if not (type(peer) is int and 0 <= peer < 65536) or peer == self.slot or peer in self.gone:
            raise ValueError("bad peer")
        if peer > self.slot:
            return []
        gens = self.pairs.setdefault(peer, {})
        gen = max(gens) + 1 if gens else 0
        label = f"pair {peer}.{self.slot}.{gen} "
        hs = cc.Guest(self.s, self._caps(peer, gen), nonce=self.rng(label + "nonce", 32),
                      eseed=self.rng(label + "eseed", 64), link=self.link)
        gens[gen] = hs
        return [(peer, {"p": gen, "m": hs.commit_message()})]

    rehandshake = connect

    def peer_gone(self, slot):
        """The server says this slot left or was removed. The host (perhaps a new one: the lowest remaining
        roster slot) then announces the next epoch without it."""
        if self.failed:
            raise NotSecure(self.failed)
        self.gone.add(slot)
        self.pairs.pop(slot, None)
        self.opener.forget(slot)
        if not self.cur or slot not in self.cur.roster:
            return []
        rest = [s for s in self.cur.roster if s != slot and s not in self.gone]
        if slot == self.host and rest:
            self.host = rest[0]
        if self.host == self.slot and len(rest) >= 2:
            return self.new_epoch(rest)
        return []

    # --- epochs (host)

    def new_epoch(self, roster):
        if self.failed:
            raise NotSecure(self.failed)
        if self.host != self.slot:
            raise RuntimeError("only the host announces epochs")
        if not _valid_roster(roster) or self.slot not in roster or any(s in self.gone for s in roster):
            raise ValueError("bad roster")
        for k in roster:
            if k != self.slot and not self.ready_pair(k):
                raise RuntimeError(f"no ready pair with slot {k}")
        e = self.epoch + 1
        if e >= 65536:
            raise RuntimeError("epochs exhausted")
        out = [self._seal(k, {"t": "epoch", "e": e, "host": self.slot, "roster": roster})
               for k in roster if k != self.slot]
        return out + self._start_epoch(e, self.slot, list(roster))

    def _start_epoch(self, e, host, roster):
        removed = [s for s in (self.cur.roster if self.cur else []) if s not in roster]
        for s in removed:      # its pairs closed: it never gets a key again
            self.gone.add(s)
            self.pairs.pop(s, None)
        self.epoch, self.host = e, host
        self.cur = _Epoch(e, host, roster, self.rng(f"key {e}", 32))
        out = []
        early, self.early = self.early, []
        for frm, gen, msg in early:
            if msg["e"] == e:
                out += self._control(frm, gen, msg)
            elif msg["e"] > e:
                self.early.append((frm, gen, msg))
        return out + self._progress()

    def _progress(self):
        st, out = self.cur, []
        if not st or self.failed:
            return out
        others = [k for k in st.roster if k != self.slot]
        for k in others:
            if k not in st.sent_key and self.ready_pair(k):
                gen, hs = self.ready_pair(k)
                st.sent_key[k] = (gen, hs.th)
                out.append(self._seal(k, {"t": "key", "e": st.e, "k": b64url(st.my_key)}))
        if not st.commit_sent and len(st.sent_key) == len(others) and len(st.keys) == len(others):
            st.r = self.rng(f"r {st.e}", 32)
            st.view = self._make_view(st)
            st.commit_sent = True
            c = view_commit(st.r, st.view)
            out += [self._seal(k, {"t": "commit", "e": st.e, "c": b64url(c)}) for k in others]
        if st.commit_sent and not st.reveal_sent and len(st.commits) == len(others):
            st.reveal_sent = True
            out += [self._seal(k, {"t": "reveal", "e": st.e, "r": b64url(st.r), "v": b64url(st.view)})
                    for k in others]
            self._activate(st)
        if st.reveal_sent and st.code is None and len(st.reveals) == len(others):
            self._finish(st)
        return out

    def _make_view(self, st):
        return encode_view(st.e, st.host, st.roster, self.slot, st.sent_key)

    def _activate(self, st, now_ms=None):
        """Every member holds every key of this epoch: send with it; old keys die in 2 s."""
        self.sealer.set_key(st.e, st.my_key)
        self.active = st.e
        self.opener.retire(st.e, (_now_ms() if now_ms is None else now_ms) + KEEP_OLD_MS)

    def _finish(self, st):
        views = {self.slot: (st.r, st.view)}
        parsed = {}
        for j, (r, v) in st.reveals.items():
            views[j] = (r, v)
            parsed[j] = parse_view(v)[4]
        # A third member sees both sides of every other pair: the two ends must have seen the same handshake.
        for j in parsed:
            for k in parsed:
                if j < k:
                    gj, tj = parsed[j][k]
                    gk, tk = parsed[k][j]
                    self._guard(gj != gk or hmac.compare_digest(tj, tk), "two members saw different handshakes")
        st.code = group_code(self.link["room"], st.e, views)
        self.codes[st.e] = st.code

    # --- receiving

    def receive(self, frm, blob):
        if self.failed:
            raise NotSecure(self.failed)
        if not (type(frm) is int and 0 <= frm < 65536) or frm == self.slot or frm in self.gone:
            return []        # nothing from a slot that left (or a server mistake): dropped
        if not (isinstance(blob, dict) and set(blob) == {"p", "m"} and type(blob["p"]) is int
                and 0 <= blob["p"] < 2 ** 32 and isinstance(blob["m"], dict)):
            return self._pair_failed(frm, "bad message")
        gen, m = blob["p"], blob["m"]
        gens = self.pairs.get(frm)
        if m.get("t") == "commit":
            if frm < self.slot or (gens and gen <= max(gens)) or (not gens and len(self.pairs) >= MAX_PEERS):
                return self._pair_failed(frm, "unexpected commit")
            label = f"pair {self.slot}.{frm}.{gen} "
            hs = cc.Caller(self.s, self._caps(frm, gen), seed=self.rng(label + "seed", 32), link=self.link)
            self.pairs.setdefault(frm, {})[gen] = hs
        else:
            hs = (gens or {}).get(gen)
            if hs is None:
                return self._pair_failed(frm, "no such pair")
        was_ready = hs.ready
        try:
            if was_ready:
                pt = hs.open_signal(m)
            else:
                replies = hs.receive(m)
                self._check_peer_caps(frm, gen, hs)
        except NotSecure as e:
            return self._pair_failed(frm, str(e))
        if was_ready:
            return self._control(frm, gen, self._parse_control(pt))
        out = [(frm, {"p": gen, "m": r}) for r in replies]
        if hs.ready and not was_ready:
            for g in [g for g in self.pairs[frm] if g < gen - 1]:
                del self.pairs[frm][g]     # keep one older generation for messages in flight
            out += self._progress()
        return out

    def _pair_failed(self, frm, why):
        if self.cur and frm in self.cur.roster or any(frm in r for r in self._early_rosters()):
            self._fail(why)
        self.pairs.pop(frm, None)
        self.warnings.append((frm, why))
        return []

    def _early_rosters(self):
        return [m["roster"] for _, _, m in self.early if m.get("t") == "epoch"]

    def _parse_control(self, pt):
        try:
            msg = json.loads(pt)
        except ValueError:
            msg = None
        shapes = {"epoch": {"t", "e", "host", "roster"}, "key": {"t", "e", "k"}, "commit": {"t", "e", "c"},
                  "reveal": {"t", "e", "r", "v"}}
        self._guard(isinstance(msg, dict) and msg.get("t") in shapes and set(msg) == shapes[msg["t"]]
                    and type(msg["e"]) is int and 1 <= msg["e"] < 65536, "bad control message")
        return msg

    def _control(self, frm, gen, msg):
        t, e = msg["t"], msg["e"]
        if t == "epoch":
            if not self.epoch:
                self.host = frm   # a newcomer learns the host from its first epoch (the code binds it)
            self._guard(frm == self.host and msg["host"] == frm, "an epoch from someone who is not the host")
            self._guard(e > self.epoch, "an old epoch")
            self._guard(_valid_roster(msg["roster"]) and self.slot in msg["roster"] and frm in msg["roster"],
                        "bad roster")
            return self._start_epoch(e, frm, msg["roster"])
        if e > self.epoch:
            self._guard(e <= self.epoch + EARLY_EPOCHS and len(self.early) < EARLY_MAX, "too many early messages")
            self.early.append((frm, gen, msg))
            return []
        if e < self.epoch:
            return []    # a late message of a finished epoch
        st = self.cur
        self._guard(frm in st.roster, "a message from outside the roster")

        def b64(x, n=None):
            try:
                return from_b64url(x, n)
            except ValueError:
                self._fail("bad control message")

        if t == "key":
            self._guard(frm not in st.keys, "two keys")
            K = b64(msg["k"], 32)
            st.keys[frm] = K
            st.recv_key[frm] = (gen, self.pairs[frm][gen].th)
            self.opener.add_key(frm, e, K)
        elif t == "commit":
            self._guard(frm in st.keys and frm not in st.commits, "unexpected commit")
            st.commits[frm] = b64(msg["c"], 32)
        else:
            self._guard(frm in st.commits and frm not in st.reveals and st.commit_sent, "unexpected reveal")
            r, v = b64(msg["r"], 32), b64(msg["v"])
            self._guard(hmac.compare_digest(view_commit(r, v), st.commits[frm]), "a reveal does not match its commit")
            try:
                ve, vh, vr, vo, entries = parse_view(v)
            except ValueError:
                self._fail("bad view")
            self._guard((ve, vh, vr, vo) == (e, st.host, st.roster, frm), "a member saw another roster")
            self._guard(sorted(entries) == [k for k in st.roster if k != frm], "a member saw another roster")
            self._guard(entries[self.slot][0] == st.recv_key[frm][0]
                        and hmac.compare_digest(entries[self.slot][1], st.recv_key[frm][1]),
                        "our pair was not the same handshake on both sides")
            st.reveals[frm] = (r, v)
        return self._progress()
