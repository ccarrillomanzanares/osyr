"""Private calls: the reference of the crypto core in Python (docs/CALLS-PLAN.md, 5.1, 5.3, 5.4).

The call itself runs in the page (usr/share/osyr/call/callcrypto.js); this module gives the same bytes
from an independent implementation, OpenSSL's libcrypto through ctypes: ML-KEM-768 (OpenSSL 3.5 or
later), X25519 and AES-256-GCM (osyr.sync.crypto), SHA3/SHAKE/SHA-256/HMAC (hashlib). The tests
compare both (tests/callcrypto_cases.py, tests/call_vectors.json); OSYR's own Python can use it too.
The byte layout of every value is written at the top of callcrypto.js.

  mlkem_keygen(seed64) -> (ek1184, dk2400)      seed = d || z (FIPS 203 KeyGen_internal)
  mlkem_encaps(ek, m32) -> (ct1088, ss32)        derandomized (OpenSSL's "ikme")
  mlkem_decaps(dk, ct) -> ss32
  xwing_keygen(seed32) -> pk1216                 draft-connolly-cfrg-xwing-kem-11
  xwing_encaps(pk, eseed64) -> (ct1120, ss32)
  xwing_decaps(ct, seed32) -> ss32
  Caller / Guest                                 the handshake (5.3), same messages as the JS
  FrameSealer / FrameOpener                      voice frames (5.4)
"""
import ctypes
import hashlib
import hmac
import json
import os

from osyr.sync import crypto as _c

XWING_PK, XWING_CT = 1216, 1120
FRAME_RATCHET = 2 ** 20
FRAME_CTR_MAX = 2 ** 48
REPLAY_WINDOW = 128
FRAME_PAD = 128          # sealed frame plaintext: u16 length || frame || zeros, a multiple of this (callcrypto.js)
_LABEL = b"\\.//^\\"

# The 64 check-code emoji (same order as SAS_EMOJI in callcrypto.js).
SAS_EMOJI = [
    ("🐶", "dog"), ("🐱", "cat"), ("🦁", "lion"), ("🐴", "horse"), ("🦄", "unicorn"), ("🐷", "pig"),
    ("🐘", "elephant"), ("🐰", "rabbit"), ("🐼", "panda"), ("🐓", "rooster"), ("🐧", "penguin"),
    ("🐢", "turtle"), ("🐟", "fish"), ("🐙", "octopus"), ("🦋", "butterfly"), ("🌷", "tulip"),
    ("🌳", "tree"), ("🌵", "cactus"), ("🍄", "mushroom"), ("🌍", "globe"), ("🌙", "moon"),
    ("🔥", "fire"), ("🌈", "rainbow"), ("🍎", "apple"), ("🍌", "banana"), ("🍇", "grapes"),
    ("🍓", "strawberry"), ("🍒", "cherries"), ("🍋", "lemon"), ("🥕", "carrot"), ("🌽", "corn"),
    ("🍕", "pizza"), ("🍔", "burger"), ("🎂", "cake"), ("🍪", "cookie"), ("🍩", "doughnut"),
    ("🧀", "cheese"), ("🏀", "basketball"), ("🎸", "guitar"), ("🎺", "trumpet"), ("🥁", "drum"),
    ("🎈", "balloon"), ("🎁", "gift"), ("🔑", "key"), ("🔨", "hammer"), ("💡", "light bulb"),
    ("📚", "books"), ("🔔", "bell"), ("🚲", "bicycle"), ("🚗", "car"), ("🚀", "rocket"),
    ("🚂", "train"), ("🚁", "helicopter"), ("🏠", "house"), ("👑", "crown"), ("💎", "diamond"),
    ("🎩", "top hat"), ("👓", "glasses"), ("🧦", "socks"), ("🌂", "umbrella"), ("🐝", "bee"),
    ("🦀", "crab"), ("🐸", "frog"), ("🦉", "owl"),
]


class NotSecure(Exception):
    """The handshake stopped: a check failed. Nothing more is accepted."""


# ---------- ML-KEM-768 through libcrypto ----------

class _Param(ctypes.Structure):
    _fields_ = [("key", ctypes.c_char_p), ("data_type", ctypes.c_uint), ("data", ctypes.c_void_p),
                ("data_size", ctypes.c_size_t), ("return_size", ctypes.c_size_t)]


_OCTET = 5  # OSSL_PARAM_OCTET_STRING
_vp, _int, _sz = ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t
_MLKEM = {
    "EVP_PKEY_CTX_new_from_name": (_vp, [_vp, ctypes.c_char_p, ctypes.c_char_p]),
    "EVP_PKEY_CTX_new_from_pkey": (_vp, [_vp, _vp, ctypes.c_char_p]),
    "EVP_PKEY_CTX_free": (None, [_vp]),
    "EVP_PKEY_keygen_init": (_int, [_vp]),
    "EVP_PKEY_CTX_set_params": (_int, [_vp, _vp]),
    "EVP_PKEY_generate": (_int, [_vp, ctypes.POINTER(_vp)]),
    "EVP_PKEY_get_octet_string_param": (_int, [_vp, ctypes.c_char_p, _vp, _sz, ctypes.POINTER(_sz)]),
    "EVP_PKEY_new_raw_public_key_ex": (_vp, [_vp, ctypes.c_char_p, ctypes.c_char_p, _vp, _sz]),
    "EVP_PKEY_new_raw_private_key_ex": (_vp, [_vp, ctypes.c_char_p, ctypes.c_char_p, _vp, _sz]),
    "EVP_PKEY_encapsulate_init": (_int, [_vp, _vp]),
    "EVP_PKEY_encapsulate": (_int, [_vp, _vp, ctypes.POINTER(_sz), _vp, ctypes.POINTER(_sz)]),
    "EVP_PKEY_decapsulate_init": (_int, [_vp, _vp]),
    "EVP_PKEY_decapsulate": (_int, [_vp, _vp, ctypes.POINTER(_sz), _vp, _sz]),
    "EVP_PKEY_free": (None, [_vp]),
}
_ready = None


def _lib():
    global _ready
    lib = _c._load()
    if _ready is not lib:
        for fn, (res, args) in _MLKEM.items():
            f = getattr(lib, fn)  # AttributeError: a libcrypto older than OpenSSL 3.5
            f.restype, f.argtypes = res, args
        _ready = lib
    return lib


def _params(**kv):
    """An OSSL_PARAM array of octet strings; keeps the buffers alive on the array object."""
    arr = (_Param * (len(kv) + 1))()
    bufs = []
    for i, (k, v) in enumerate(kv.items()):
        b = ctypes.create_string_buffer(bytes(v), len(v))
        bufs.append(b)
        arr[i] = _Param(k.encode(), _OCTET, ctypes.cast(b, _vp), len(v), 0)
    arr._bufs = bufs
    return arr


def _octet(lib, pkey, name, size):
    buf = ctypes.create_string_buffer(size)
    n = _sz(0)
    if lib.EVP_PKEY_get_octet_string_param(pkey, name.encode(), buf, size, ctypes.byref(n)) != 1 or n.value != size:
        raise RuntimeError(f"ML-KEM: no {name}")
    return buf.raw


def mlkem_keygen(seed):
    """(ek, dk) from the 64-byte seed d || z."""
    if len(seed) != 64:
        raise ValueError("the ML-KEM seed must be 64 bytes")
    lib = _lib()
    ctx = lib.EVP_PKEY_CTX_new_from_name(None, b"ML-KEM-768", None)
    if not ctx:
        raise RuntimeError("this libcrypto has no ML-KEM-768 (OpenSSL 3.5 or later needed)")
    pkey = _vp()
    try:
        p = _params(seed=seed)
        if (lib.EVP_PKEY_keygen_init(ctx) != 1 or lib.EVP_PKEY_CTX_set_params(ctx, p) != 1
                or lib.EVP_PKEY_generate(ctx, ctypes.byref(pkey)) != 1):
            raise RuntimeError("ML-KEM keygen failed")
        return _octet(lib, pkey, "pub", 1184), _octet(lib, pkey, "priv", 2400)
    finally:
        if pkey:
            lib.EVP_PKEY_free(pkey)
        lib.EVP_PKEY_CTX_free(ctx)


def mlkem_encaps(ek, m):
    """(ct, ss). OpenSSL checks the key (FIPS 203 7.2) on import: a bad key raises ValueError."""
    if len(ek) != 1184 or len(m) != 32:
        raise ValueError("bad ML-KEM input")
    lib = _lib()
    pkey = lib.EVP_PKEY_new_raw_public_key_ex(None, b"ML-KEM-768", None, bytes(ek), len(ek))
    if not pkey:
        raise ValueError("the ML-KEM public key is not valid")
    ctx = lib.EVP_PKEY_CTX_new_from_pkey(None, pkey, None)
    try:
        ct = ctypes.create_string_buffer(1088)
        ss = ctypes.create_string_buffer(32)
        nct, nss = _sz(1088), _sz(32)
        if (not ctx or lib.EVP_PKEY_encapsulate_init(ctx, _params(ikme=m)) != 1
                or lib.EVP_PKEY_encapsulate(ctx, ct, ctypes.byref(nct), ss, ctypes.byref(nss)) != 1):
            raise RuntimeError("ML-KEM encapsulate failed")
        return ct.raw[:nct.value], ss.raw[:nss.value]
    finally:
        if ctx:
            lib.EVP_PKEY_CTX_free(ctx)
        lib.EVP_PKEY_free(pkey)


def mlkem_decaps(dk, ct):
    if len(dk) != 2400 or len(ct) != 1088:
        raise ValueError("bad ML-KEM input")
    lib = _lib()
    pkey = lib.EVP_PKEY_new_raw_private_key_ex(None, b"ML-KEM-768", None, bytes(dk), len(dk))
    if not pkey:
        raise ValueError("the ML-KEM private key is not valid")
    ctx = lib.EVP_PKEY_CTX_new_from_pkey(None, pkey, None)
    try:
        ss = ctypes.create_string_buffer(32)
        n = _sz(32)
        if (not ctx or lib.EVP_PKEY_decapsulate_init(ctx, None) != 1
                or lib.EVP_PKEY_decapsulate(ctx, ss, ctypes.byref(n), bytes(ct), len(ct)) != 1):
            raise RuntimeError("ML-KEM decapsulate failed")
        return ss.raw[:n.value]
    finally:
        if ctx:
            lib.EVP_PKEY_CTX_free(ctx)
        lib.EVP_PKEY_free(pkey)


# ---------- X-Wing (draft-connolly-cfrg-xwing-kem-11) ----------

def _expand(seed):
    if len(seed) != 32:
        raise ValueError("the X-Wing seed must be 32 bytes")
    e = hashlib.shake_256(bytes(seed)).digest(96)
    ek, dk = mlkem_keygen(e[:64])
    sk_x = e[64:]
    return dk, sk_x, ek, _c.x25519_public(sk_x)


def _combine(ss_m, ss_x, ct_x, pk_x):
    return hashlib.sha3_256(ss_m + ss_x + ct_x + pk_x + _LABEL).digest()


def xwing_keygen(seed):
    _, _, ek, pk_x = _expand(seed)
    return ek + pk_x


def xwing_encaps(pk, eseed):
    if len(pk) != XWING_PK or len(eseed) != 64:
        raise ValueError("bad X-Wing input")
    pk_m, pk_x = pk[:1184], pk[1184:]
    ek_x = eseed[32:]
    ct_x = _c.x25519_public(ek_x)
    ss_x = _c.x25519(ek_x, pk_x)
    ct_m, ss_m = mlkem_encaps(pk_m, eseed[:32])
    return ct_m + ct_x, _combine(ss_m, ss_x, ct_x, pk_x)


def xwing_decaps(ct, seed):
    if len(ct) != XWING_CT:
        raise ValueError("bad X-Wing ciphertext")
    dk, sk_x, _, pk_x = _expand(seed)
    ct_m, ct_x = ct[:1088], ct[1088:]
    return _combine(mlkem_decaps(dk, ct_m), _c.x25519(sk_x, ct_x), ct_x, pk_x)


# ---------- helpers ----------

def sha256(*parts):
    return hashlib.sha256(b"".join(parts)).digest()


def b64url(b):
    import base64
    return base64.urlsafe_b64encode(bytes(b)).rstrip(b"=").decode()


def from_b64url(s, length=None):
    import base64
    import re
    if not isinstance(s, str) or re.search(r"[^A-Za-z0-9_-]", s) or len(s) % 4 == 1:
        raise ValueError("bad base64url")
    out = base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))
    if b64url(out) != s or (length is not None and len(out) != length):
        raise ValueError("bad base64url")
    return out


def _u64(n):
    return n.to_bytes(8, "big")


# ---------- link (5.1) ----------

def link_string(s):
    return "v1." + b64url(s)


def parse_link(text):
    frag = text.split("#", 1)[1] if "#" in text else text
    if not frag.startswith("v1."):
        raise ValueError("not a call link")
    return from_b64url(frag[3:], 32)


def derive_link(s):
    if len(s) != 32:
        raise ValueError("the link secret must be 32 bytes")
    join = _c.hkdf(s, b"osyr-call join v1", 32)
    return {"room": _c.hkdf(s, b"osyr-call room v1", 16), "join": join, "join_hash": sha256(join),
            "psk": _c.hkdf(s, b"osyr-call psk v1", 32)}


# ---------- handshake (5.3) ----------

def commit_of(n_b):
    return sha256(b"osyr-call commit v1", n_b)


def sas_of(room, pk_a, n_b):
    h = sha256(b"osyr-call sas v1", room, pk_a, n_b)
    v = int.from_bytes(h[:3], "big")
    return [(v >> sh) & 63 for sh in (18, 12, 6, 0)]


def transcript(room, c, pk_a, n_b, ct, caps_a, caps_b):
    a, b = caps_a.encode(), caps_b.encode()
    return sha256(b"osyr-call v1", room, c, pk_a, n_b, ct, len(a).to_bytes(2, "big"), a,
                  len(b).to_bytes(2, "big"), b)


def key_schedule(ss, psk, th):
    k = lambda label, n: _c.hkdf(ss, b"osyr-call " + label + b" v1" + th, n, salt=psk)  # noqa: E731
    return {"sig": k(b"sig", 32), "ab": k(b"ab", 32), "ba": k(b"ba", 32), "salt_ab": k(b"salt ab", 12),
            "salt_ba": k(b"salt ba", 12), "conf": k(b"conf", 32)}


def _check_caps(caps):
    if not isinstance(caps, str) or len(caps) > 256 or any(not 0x20 <= ord(ch) <= 0x7e for ch in caps):
        raise NotSecure("bad capabilities")


class _Handshake:
    def __init__(self, side, s, caps):
        _check_caps(caps)
        self.side, self.peer = side, ("b" if side == "a" else "a")
        self.link = derive_link(s)
        self.state, self.failed = "start", None
        self.send_n = self.recv_n = 0
        self.keys = None
        self.my_confirm = self.peer_confirmed = False

    @property
    def ready(self):
        return self.state == "ready"

    def _fail(self, why):
        self.failed, self.state, self.keys = why, "failed", None
        raise NotSecure(why)

    def _guard(self, ok, why):
        if not ok:
            self._fail(why)

    def _after_secret(self, ss, ct):
        self.ct = ct
        self.th = transcript(self.link["room"], self.c, self.pk_a, self.n_b, ct, self.caps_a, self.caps_b)
        self.keys = key_schedule(ss, self.link["psk"], self.th)
        self.sas = sas_of(self.link["room"], self.pk_a, self.n_b)

    def _nonce(self, side, n):
        return side.encode() + b"\0\0\0" + _u64(n)

    def _seal(self, t, pt):
        n = self.send_n
        self.send_n += 1
        box = _c._encrypt(self.keys["sig"], self._nonce(self.side, n), pt, self.side.encode() + _u64(n))
        return {"t": t, "n": n, "box": b64url(box)}

    def _open(self, msg):
        n = msg.get("n")
        self._guard(isinstance(n, int) and n == self.recv_n, "out of order")
        box = from_b64url(msg.get("box"))
        self._guard(len(box) >= 16, "a message did not open")
        try:
            pt = _c._decrypt(self.keys["sig"], self._nonce(self.peer, n), box[:-16], box[-16:],
                             self.peer.encode() + _u64(n))
        except _c.BadData:
            self._fail("a message did not open")
        self.recv_n += 1
        return pt

    def _confirm(self):
        self.my_confirm = True
        return self._seal("confirm", hmac.new(self.keys["conf"], self.side.encode() + self.th, hashlib.sha256).digest())

    def _on_confirm(self, msg):
        self._guard(self.keys is not None and not self.peer_confirmed, "unexpected confirm")
        pt = self._open(msg)
        want = hmac.new(self.keys["conf"], self.peer.encode() + self.th, hashlib.sha256).digest()
        self._guard(hmac.compare_digest(pt, want), "key confirmation failed")
        self.peer_confirmed = True
        if self.my_confirm:
            self.state = "ready"
        return []

    def receive(self, msg):
        if self.failed:
            raise NotSecure(self.failed)
        try:
            return self._handle(msg)
        except NotSecure:
            raise
        except Exception:
            self._fail("bad message")

    @property
    def sas_indexes(self):
        if not self.ready:
            raise RuntimeError("the check code exists only after the handshake")
        return list(self.sas)

    def seal_signal(self, payload):
        if not self.ready:
            raise RuntimeError("not ready")
        pt = payload if isinstance(payload, bytes) else json.dumps(payload, separators=(",", ":")).encode()
        return self._seal("sealed", pt)

    def open_signal(self, msg):
        if self.failed:
            raise NotSecure(self.failed)
        self._guard(msg.get("t") == "sealed", "bad message")
        return self._open(msg)

    def media_keys(self):
        ab = {"key": self.keys["ab"], "salt": self.keys["salt_ab"]}
        ba = {"key": self.keys["ba"], "salt": self.keys["salt_ba"]}
        return {"send": ab, "recv": ba} if self.side == "a" else {"send": ba, "recv": ab}


class Caller(_Handshake):
    def __init__(self, s, caps, seed=None):
        super().__init__("a", s, caps)
        self._seed = seed or os.urandom(32)
        self.pk_a = xwing_keygen(self._seed)
        self.caps_a = caps

    def _handle(self, msg):
        t = msg.get("t")
        if t == "commit":
            self._guard(self.state == "start", "unexpected commit")
            self.c = from_b64url(msg["c"], 32)
            self.state = "committed"
            return [{"t": "hello", "pk": b64url(self.pk_a), "caps": self.caps_a}]
        if t == "reveal":
            self._guard(self.state == "committed", "unexpected reveal")
            n_b, ct = from_b64url(msg["n"], 32), from_b64url(msg["ct"], XWING_CT)
            _check_caps(msg["caps"])
            self._guard(hmac.compare_digest(commit_of(n_b), self.c), "commitment does not match")
            self.n_b, self.caps_b = n_b, msg["caps"]
            try:
                ss = xwing_decaps(ct, self._seed)
            except Exception:
                self._fail("bad ciphertext")
            self._seed = None
            self._after_secret(ss, ct)
            self.state = "keyed"
            return [self._confirm()]
        if t == "confirm":
            return self._on_confirm(msg)
        self._fail("unexpected message")


class Guest(_Handshake):
    def __init__(self, s, caps, nonce=None, eseed=None):
        super().__init__("b", s, caps)
        self.n_b = nonce or os.urandom(32)
        self._eseed = eseed
        self.caps_b = caps
        self.c = commit_of(self.n_b)

    def commit_message(self):
        self._guard(self.state == "start", "commit already sent")
        self.state = "committed"
        return {"t": "commit", "c": b64url(self.c)}

    def _handle(self, msg):
        t = msg.get("t")
        if t == "hello":
            self._guard(self.state == "committed", "unexpected hello")
            pk = from_b64url(msg["pk"], XWING_PK)
            _check_caps(msg["caps"])
            self.pk_a, self.caps_a = pk, msg["caps"]
            try:
                ct, ss = xwing_encaps(pk, self._eseed or os.urandom(64))
            except Exception:
                self._fail("bad public key")
            self._eseed = None
            self._after_secret(ss, ct)
            self.state = "keyed"
            reveal = {"t": "reveal", "n": b64url(self.n_b), "ct": b64url(ct), "caps": self.caps_b}
            return [reveal, self._confirm()]
        if t == "confirm":
            return self._on_confirm(msg)
        self._fail("unexpected message")


# ---------- voice frames (5.4) ----------

def _minimal(v):
    return v.to_bytes(max(1, (v.bit_length() + 7) // 8), "big")


def frame_header(kid, ctr):
    first, tail = 0, b""
    if kid < 8:
        first |= kid << 4
    else:
        b = _minimal(kid)
        first |= 0x80 | ((len(b) - 1) << 4)
        tail += b
    if ctr < 8:
        first |= ctr
    else:
        b = _minimal(ctr)
        first |= 0x08 | (len(b) - 1)
        tail += b
    return bytes([first]) + tail


def parse_frame_header(buf):
    """(kid, ctr, header length) or None."""
    if not buf:
        return None
    first, o = buf[0], 1
    kid, ctr = (first >> 4) & 7, first & 7
    if first & 0x80:
        n = kid + 1
        if n > 6 or o + n > len(buf):
            return None
        kid, o = int.from_bytes(buf[o:o + n], "big"), o + n
    if first & 0x08:
        n = ctr + 1
        if n > 6 or o + n > len(buf):
            return None
        ctr, o = int.from_bytes(buf[o:o + n], "big"), o + n
    if ctr >= FRAME_CTR_MAX:
        return None
    return kid, ctr, o


def pad_frame(frame):
    if len(frame) > 65535:
        raise ValueError("frame too large")
    size = -(-(len(frame) + 2) // FRAME_PAD) * FRAME_PAD
    return len(frame).to_bytes(2, "big") + frame + bytes(size - len(frame) - 2)


def unpad_frame(p):
    """The frame, or None unless the padding is canonical (as unpadFrame in the JS)."""
    if len(p) < FRAME_PAD or len(p) % FRAME_PAD:
        return None
    n = int.from_bytes(p[:2], "big")
    if n + 2 > len(p) or -(-(n + 2) // FRAME_PAD) * FRAME_PAD != len(p) or any(p[n + 2:]):
        return None
    return bytes(p[2:n + 2])


def _frame_nonce(salt, ctr):
    return bytes(a ^ b for a, b in zip(salt, bytes(4) + _u64(ctr)))


def ratchet_key(key):
    return _c.hkdf(key, b"osyr-call ratchet v1", 32)


def _key_at(key, epoch):
    for _ in range(epoch):
        key = ratchet_key(key)
    return key


class FrameSealer:
    def __init__(self, key, salt, start_counter=0):
        self.key0, self.salt, self.ctr = key, salt, start_counter

    def seal(self, frame):
        ctr = self.ctr
        if ctr >= FRAME_CTR_MAX:
            raise RuntimeError("frame counter exhausted")
        self.ctr += 1
        epoch = ctr // FRAME_RATCHET
        header = frame_header(epoch, ctr)
        return header + _c._encrypt(_key_at(self.key0, epoch), _frame_nonce(self.salt, ctr), pad_frame(frame), header)


class FrameOpener:
    """open() -> the frame, or None (dropped). Same rules as the JS: replay window, one epoch ahead."""

    def __init__(self, key, salt):
        self.keys, self.top, self.salt = {0: key}, 0, salt
        self.highest, self.seen = -1, set()

    def open(self, buf):
        h = parse_frame_header(buf)
        if not h or len(buf) < h[2] + 16:
            return None
        kid, ctr, n = h
        if kid != ctr // FRAME_RATCHET or ctr <= self.highest - REPLAY_WINDOW or ctr in self.seen:
            return None
        if kid in self.keys:
            key = self.keys[kid]
        elif kid == self.top + 1:
            key = ratchet_key(self.keys[self.top])
        else:
            return None
        body = buf[n:]
        try:
            pt = _c._decrypt(key, _frame_nonce(self.salt, ctr), body[:-16], body[-16:], buf[:n])
        except _c.BadData:
            return None
        pt = unpad_frame(pt)
        if pt is None:
            return None
        if kid == self.top + 1:
            self.keys[kid], self.top = key, kid
            self.keys = {e: k for e, k in self.keys.items() if e >= kid - 1}
        self.seen.add(ctr)
        if ctr > self.highest:
            self.highest = ctr
            self.seen = {c for c in self.seen if c > ctr - REPLAY_WINDOW}
        return pt
