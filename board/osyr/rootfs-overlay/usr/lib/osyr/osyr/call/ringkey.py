"""Ring mode, the sender's half and the shared check (docs/CALLS-PLAN.md 5.10): the pair ring key of two verified call
cards, and the X-OSYR-Ring tag an invitation mail carries so that the other person's device may ring for it.

Pair ring key. When the identity proof of an OSYR-to-OSYR call succeeds (rtc.Peer.pair_ring_key, plan 5.6) both sides
hold P = HKDF-SHA256(ikm = ss_ab || ss_ba, salt = k_conf, info = "osyr-call pair ring v1" || th || SHA-256(pk_a) ||
SHA-256(pk_b), 32): the same inputs as the identity proof, another label. Its id is kid = SHA-256("osyr-call pair kid
v1" || P)[:8]. A device keeps P only for a card the person verified (compared the emoji), in
~/.config/osyr/call/secrets/pairkeys.json (0600 in the 0700 secrets folder, store.write_private; sealed by the file key
on the phone), never synced, never shown to the assistant:

    {"v": 1, "cards": {"<fp of the other card, 64 hex>": [{"kid": "<11 b64url>", "key": "<43 b64url>",
                                                            "me": "<fp of this device's card, 64 hex>", "t": <unix>}]}}

newest first, at most KEEP per card. fp is trust.fingerprint (SHA-256("osyr-call identity v1" || pk)). trust.py
deletes a card's keys when the person unverifies the contact, when its key changes and when another card replaces
it; an entry made with another card of this device ("me") is never used.

Tag. One header per card of the recipient that has a pair key (at most MAX_TAGS):

    X-OSYR-Ring: v1.<kid, 11 b64url>.<t, 10 digits>.<voice|video>.<mac, 22 b64url>

mac = HMAC-SHA256(P, mac_input(...))[:16], mac_input = (all fixed sizes, 146 bytes)
    b"osyr-ring mail v1" (17) || kid (8) || t as unsigned 64-bit big-endian (8) || kind (1: 0x01 voice, 0x02 video)
    || room (16: HKDF(s, "osyr-call room v1") of the link in the body) || SHA-256(recipient address, stripped and
    lower-cased, UTF-8) (32) || fp of the SENDER's card (32) || fp of the RECIPIENT's card (32)
The two fingerprints in sender-then-recipient order are the direction: a tag is never valid the other way round (a
device cannot be rung by a tag it could have made itself). ring_tag_check parses with TAG_RE before anything else
and compares in constant time.

Nothing here talks to the network, writes a trace or logs: the callers trace fixed codes only.
"""
import base64
import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import re
import threading
import time

from .. import filekey
from . import store

PAIR_INFO = b"osyr-call pair ring v1"
KID_INFO = b"osyr-call pair kid v1"
MAC_INFO = b"osyr-ring mail v1"
HEADER = "X-OSYR-Ring"
KEEP = 3              # pair keys kept per card (one side may end before the other's proof arrived)
MAX_TAGS = 4          # tag headers in one mail; a mail with more is not a ring at all
MAX_VALUE = 128       # characters of one header value looked at (a tag is 54)
KID_LEN, KEY_LEN, MAC_LEN, ROOM_LEN = 8, 32, 16, 16
KIND_BYTE = {"voice": b"\x01", "video": b"\x02"}
# (the same pattern is in falken/apps/mail/mail_app.py, which takes the tags; tests/callring_cases.py checks both)
TAG_RE = re.compile(r"v1\.[A-Za-z0-9_-]{11}\.[0-9]{10}\.(voice|video)\.[A-Za-z0-9_-]{22}", re.ASCII)
FP_RE = re.compile(r"[0-9a-f]{64}", re.ASCII)


# --- encoding ------------------------------------------------------------------------------------------------

def b64url(b):
    return base64.urlsafe_b64encode(bytes(b)).decode().rstrip("=")


def _unb64(s, n):
    """Bytes of a canonical unpadded base64url string of exactly n bytes, else None (no second spelling of a tag)."""
    try:
        raw = base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    except (ValueError, TypeError):
        return None
    return raw if len(raw) == n and b64url(raw) == s else None


def kid_of(key):
    return hashlib.sha256(KID_INFO + bytes(key)).digest()[:KID_LEN]


def address_hash(addr):
    return hashlib.sha256(str(addr).strip().lower().encode("utf-8")).digest()


def mac_input(kid, t, kind, room, recipient, sender_fp, recipient_fp):
    """The 146 bytes the tag's MAC covers (layout in the module text). ValueError on anything out of shape."""
    if len(kid) != KID_LEN or len(room) != ROOM_LEN or kind not in KIND_BYTE:
        raise ValueError("shape")
    if not (isinstance(t, int) and 10 ** 9 <= t < 10 ** 10):
        raise ValueError("time")
    if not (isinstance(sender_fp, str) and FP_RE.fullmatch(sender_fp) and isinstance(recipient_fp, str)
            and FP_RE.fullmatch(recipient_fp)):
        raise ValueError("fingerprint")
    if (not isinstance(recipient, str) or not recipient.strip() or not recipient.isascii() or "\n" in recipient
            or "\r" in recipient):
        raise ValueError("recipient")   # (an address beyond ASCII, IDN or not, gets no tag: one spelling only)
    return (MAC_INFO + bytes(kid) + t.to_bytes(8, "big") + KIND_BYTE[kind] + bytes(room) + address_hash(recipient)
            + bytes.fromhex(sender_fp) + bytes.fromhex(recipient_fp))


def _mac(key, data):
    return hmac.new(bytes(key), data, hashlib.sha256).digest()[:MAC_LEN]


# --- the tag ---------------------------------------------------------------------------------------------------

def ring_tag_make(key, t, kind, room, recipient, sender_fp, recipient_fp):
    """The X-OSYR-Ring value for one card: `key` the pair key P (32 bytes), `t` unix seconds, `kind` voice | video,
    `room` the link's room id (16 bytes), `recipient` the address the mail goes to, the two card fingerprints (hex)
    sender first. Built and then checked against TAG_RE, so nothing else can ever reach a mail header."""
    if len(key) != KEY_LEN:
        raise ValueError("key")
    kid = kid_of(key)
    mac = _mac(key, mac_input(kid, t, kind, room, recipient, sender_fp, recipient_fp))
    tag = f"v1.{b64url(kid)}.{t:010d}.{kind}.{b64url(mac)}"
    if not TAG_RE.fullmatch(tag):
        raise ValueError("tag")
    return tag


def ring_tag_parse(value):
    """(kid bytes, t, kind, mac bytes) of one header value, or None. The strict pattern comes first; only spaces and
    tabs around the value (header unfolding) are forgiven."""
    if not isinstance(value, str) or len(value) > MAX_VALUE:
        return None
    v = value.strip(" \t")
    m = TAG_RE.fullmatch(v)
    if not m:
        return None
    _, kid_s, t_s, kind, mac_s = v.split(".")
    kid, mac = _unb64(kid_s, KID_LEN), _unb64(mac_s, MAC_LEN)
    if kid is None or mac is None:
        return None
    return kid, int(t_s), kind, mac


def ring_tag_check(values, keys, room, recipient, me_fp):
    """The receiving side (the R2 watcher): which verified card rang, or None.

    values: every X-OSYR-Ring value of the mail (a str for one); more than MAX_TAGS -> None, whatever they are.
    keys: this device's pair keys, load()["cards"] ({card fp: [entries]}).
    room: the room id (16 bytes) of the ONE link in the mail's body; recipient: the address of the account the
    watcher is logged in to (never the mail's To); me_fp: this device's card fingerprint.
    -> {"card": fp of the card whose key made it, "t": the tag's time, "kind": voice | video}. Freshness, the
    contact's trust state and the rest of the order of checks are the caller's (plan, review point 5)."""
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple)) or not values or len(values) > MAX_TAGS:
        return None
    if not (isinstance(keys, dict) and isinstance(me_fp, str) and FP_RE.fullmatch(me_fp)):
        return None
    for value in values:
        got = ring_tag_parse(value)
        if got is None:
            continue
        kid, t, kind, mac = got
        for fp, entries in keys.items():
            if not (isinstance(fp, str) and FP_RE.fullmatch(fp)):
                continue
            for e in _good_entries(entries):
                if e["me"] != me_fp or not hmac.compare_digest(e["kid_b"], kid):
                    continue
                try:
                    want = _mac(e["key_b"], mac_input(kid, t, kind, room, recipient, fp, me_fp))
                except ValueError:
                    continue   # (this value cannot be a tag for this mail; another value may be)
                if hmac.compare_digest(want, mac):
                    return {"card": fp, "t": t, "kind": kind}
    return None


# --- the stored pair keys --------------------------------------------------------------------------------------

def path():
    return os.path.join(store.secrets_dir(), "pairkeys.json")


def _good_entries(entries):
    """The well-formed entries of one card, with their bytes ("kid_b", "key_b"); anything odd is skipped."""
    out = []
    for e in entries if isinstance(entries, list) else []:
        if not isinstance(e, dict):
            continue
        key = _unb64(e.get("key"), KEY_LEN) if isinstance(e.get("key"), str) else None
        kid = _unb64(e.get("kid"), KID_LEN) if isinstance(e.get("kid"), str) else None
        if key is None or kid is None or kid != kid_of(key) or not (isinstance(e.get("me"), str) and FP_RE.fullmatch(e["me"])):
            continue
        out.append(dict(e, key_b=key, kid_b=kid))
    return out


def load():
    """{"v": 1, "cards": {...}}; an empty one when there is no file. filekey.Locked when it is there but does not open
    (the caller must not write then: the next save would drop every key)."""
    try:
        d = json.loads(store.read_secret(path()))
    except filekey.Locked:
        raise
    except (OSError, ValueError):
        return {"v": 1, "cards": {}}
    if not isinstance(d, dict) or not isinstance(d.get("cards"), dict):
        return {"v": 1, "cards": {}}
    return {"v": 1, "cards": d["cards"]}


def _save(d):
    store.private_dir(store.conf_dir())
    store.private_dir(store.secrets_dir())
    store.write_private(path(), json.dumps(d, separators=(",", ":")))


_tls = threading.local()


@contextlib.contextmanager
def locked():
    """One writer at a time for the pair keys AND the marks they belong to (trust.py takes it around its own
    read-modify-writes): an exclusive flock on secrets/pairkeys.lock, re-entrant within a thread."""
    if getattr(_tls, "depth", 0):
        _tls.depth += 1
        try:
            yield
        finally:
            _tls.depth -= 1
        return
    store.private_dir(store.conf_dir())
    store.private_dir(store.secrets_dir())
    fd = os.open(os.path.join(store.secrets_dir(), "pairkeys.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        _tls.depth = 1
        try:
            yield
        finally:
            _tls.depth = 0
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def remember(peer_fp, my_fp, key, now=None, keep=None):
    """Keeps P for the card `peer_fp` (newest first, KEEP of them). Entries made with another card of this device are
    dropped everywhere, and so are the cards not in `keep` (the verified cards of every contact, from trust.py: no
    orphan key is kept); a `peer_fp` not in `keep` is not stored (-> None). Returns the kid (bytes)."""
    if not (FP_RE.fullmatch(peer_fp or "") and FP_RE.fullmatch(my_fp or "") and len(key) == KEY_LEN):
        raise ValueError("shape")
    with locked():
        return _remember(peer_fp, my_fp, key, now, keep)


def _remember(peer_fp, my_fp, key, now, keep):
    d = load()
    kid = kid_of(key)
    e = {"kid": b64url(kid), "key": b64url(key), "me": my_fp, "t": int(now or time.time())}
    cards = {}
    for fp, entries in d["cards"].items():
        good = [{k: x[k] for k in ("kid", "key", "me", "t") if k in x} for x in _good_entries(entries) if x["me"] == my_fp]
        if FP_RE.fullmatch(str(fp)) and good and (keep is None or fp in keep):
            cards[fp] = good
    if keep is not None and peer_fp not in keep:
        if cards != d["cards"]:
            _save({"v": 1, "cards": cards})
        return None
    cards[peer_fp] = ([e] + [x for x in cards.get(peer_fp, []) if x["kid"] != e["kid"]])[:KEEP]
    _save({"v": 1, "cards": cards})
    return kid


def forget_cards(fps):
    """Deletes the pair keys of these cards (fingerprints). Returns how many cards had some. A file that does not
    open (filekey.Locked) raises: the caller says so, nothing is half-done."""
    fps = {f for f in fps if isinstance(f, str)}
    if not fps or not os.path.exists(path()):
        return 0
    with locked():
        return _forget_cards(fps)


def _forget_cards(fps):
    d = load()
    gone = [f for f in list(d["cards"]) if f in fps]
    for f in gone:
        del d["cards"][f]
    if gone:
        _save(d)
    return len(gone)


def newest(fp, my_fp, cards=None):
    """(key bytes, kid bytes) of the newest pair key of card `fp` made with this device's card, or None."""
    cards = load()["cards"] if cards is None else cards
    for e in _good_entries(cards.get(fp)):
        if e["me"] == my_fp:
            return e["key_b"], e["kid_b"]
    return None


def tags_for(card_fps, my_fp, room, recipient, kind="voice", now=None):
    """The tag values for an invitation to `recipient`: one per card of `card_fps` (in that order; the caller gives
    only verified cards, trust.ring_cards) that has a pair key made with this device's card, MAX_TAGS at most."""
    cards = load()["cards"]
    t = int(now or time.time())
    out = []
    for fp in card_fps:
        k = newest(fp, my_fp, cards)
        if k is not None and len(out) < MAX_TAGS:
            out.append(ring_tag_make(k[0], t, kind, room, recipient, my_fp, fp))
    return out
