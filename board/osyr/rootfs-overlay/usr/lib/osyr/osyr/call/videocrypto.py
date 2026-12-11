"""Video frames of private calls: the Python reference (docs/VIDEO-CALLS-PLAN.md 5.1-5.4, piece V1).

Same bytes as usr/share/osyr/call/videocrypto.js (the byte-exact definition is at its top) and the helper's
C++ (package/osyr-call-rtc/src/videocrypt.cpp); tests/video_vectors.json is made here (tests/video_vectors_make.py)
and replayed by the JS and the C++. Voice frames are unchanged (callcrypto.py, groupcrypto.py).

  track_keys(k_dir, t)                 1:1: the track's base key and salt from a direction's voice key
  group_track_keys(K, t, slot, epoch)  group: from the sender key of the epoch
  kid_1to1(t, step) / kid_group(t, slot, epoch, step) and split_kid_video(kid)
  bucket_size(n) / pad_video(frame) / unpad_video(p)
  vp8_prefix(key)                      the synthetic clear prefix (key frame: 10 bytes, else 3)
  VideoSealer / VideoOpener            1:1 (one per direction and track)
  GroupVideoSealer / GroupVideoOpener  group (one sealer per track; one opener for every slot, track and epoch)
"""
from osyr.sync import crypto as _c
from osyr.call import callcrypto as cc

CAMERA, SCREEN = 1, 2
TRACKS = (CAMERA, SCREEN)
STEP = 2 ** 20                    # frames per ratchet step (as voice)
CTR_MAX_1TO1 = 2 ** 48            # as 1:1 voice
CTR_MAX_GROUP = 2 ** 36           # as group voice (step < 2^16)
MAX_FRAME = 4 * 2 ** 20 - 4       # bigger frames are dropped (never sent, never opened)
BUCKET_BASE = (256, 288, 336, 368, 416, 464)   # 16 * ceil(256 * 2^(i/6) / 16), i = 0..5; then doubled
NOMINAL_W, NOMINAL_H = 640, 360   # the size the synthetic key-frame prefix states (never the real one)
REPLAY_WINDOW = cc.REPLAY_WINDOW


def _u16(n):
    return n.to_bytes(2, "big")


def track_keys(k_dir, t):
    if t not in TRACKS or len(k_dir) != 32:
        raise ValueError("bad track")
    return (_c.hkdf(k_dir, b"osyr-call track key v1" + bytes([t]), 32),
            _c.hkdf(k_dir, b"osyr-call track salt v1" + bytes([t]), 12))


def group_track_keys(K, t, slot, epoch):
    if t not in TRACKS or not (0 <= slot < 65536 and 0 <= epoch < 65536):
        raise ValueError("bad track")
    tail = bytes([t]) + _u16(slot) + _u16(epoch)
    return (_c.hkdf(K, b"osyr-group track key v1" + tail, 32), _c.hkdf(K, b"osyr-group track salt v1" + tail, 12))


def kid_1to1(t, step):
    if t not in TRACKS or not 0 <= step < 2 ** 32:
        raise ValueError("KID out of range")
    return t * 2 ** 32 + step


def kid_group(t, slot, epoch, step):
    if t not in TRACKS or not (0 <= slot < 65536 and 0 <= epoch < 65536 and 0 <= step < 65536):
        raise ValueError("KID out of range")
    return t * 2 ** 48 + slot * 2 ** 32 + epoch * 2 ** 16 + step


def split_kid_group(kid):
    return kid >> 48, (kid >> 32) & 0xFFFF, (kid >> 16) & 0xFFFF, kid & 0xFFFF


def bucket_size(n):
    """The smallest bucket that holds n plaintext bytes (u32 length included), or None above 4 MiB."""
    i = 0
    while True:
        b = BUCKET_BASE[i % 6] << (i // 6)
        if b >= n:
            return b if b <= 4 * 2 ** 20 else None
        i += 1


def pad_video(frame):
    if len(frame) > MAX_FRAME:
        raise ValueError("frame too large")
    size = bucket_size(len(frame) + 4)
    return len(frame).to_bytes(4, "big") + bytes(frame) + bytes(size - len(frame) - 4)


def unpad_video(p):
    """The frame, or None unless canonical: a bucket size, the smallest for the length, zeros after."""
    if len(p) < 4:
        return None
    n = int.from_bytes(p[:4], "big")
    if n > MAX_FRAME or bucket_size(n + 4) != len(p) or any(p[n + 4:]):
        return None
    return bytes(p[4:n + 4])


def vp8_prefix(key):
    """The synthetic VP8 start written in the clear: frame type, version 0, show_frame, first_part_size 0; a key
    frame adds the start code and the nominal size (640x360), never the real one."""
    if key:
        return bytes([0x10, 0, 0, 0x9D, 0x01, 0x2A]) + NOMINAL_W.to_bytes(2, "little") + NOMINAL_H.to_bytes(2, "little")
    return bytes([0x11, 0, 0])


def split_prefix(buf):
    """(key, prefix length) if buf starts with a canonical synthetic prefix, else None."""
    if not buf:
        return None
    key = not (buf[0] & 1)
    p = vp8_prefix(key)
    return (key, len(p)) if buf[:len(p)] == p else None


def is_key_frame(frame):
    """A VP8 frame is a key frame when bit 0 of its first byte is 0 (RFC 6386 9.1)."""
    return bool(frame) and not (frame[0] & 1)


def parse_header_video(buf, max_kid_len):
    """RFC 9605 header like callcrypto.parse_frame_header, with a KID of up to max_kid_len bytes."""
    if not buf:
        return None
    first, o = buf[0], 1
    kid, ctr = (first >> 4) & 7, first & 7
    if first & 0x80:
        n = kid + 1
        if n > max_kid_len or o + n > len(buf):
            return None
        kid, o = int.from_bytes(buf[o:o + n], "big"), o + n
    if first & 0x08:
        n = ctr + 1
        if n > 6 or o + n > len(buf):
            return None
        ctr, o = int.from_bytes(buf[o:o + n], "big"), o + n
    return kid, ctr, o


def _nonce(salt, ctr):
    return bytes(a ^ b for a, b in zip(salt, bytes(4) + ctr.to_bytes(8, "big")))


def _seal(key, salt, kid, ctr, frame):
    prefix = vp8_prefix(is_key_frame(frame))
    aad = prefix + cc.frame_header(kid, ctr)
    return aad + _c._encrypt(key, _nonce(salt, ctr), pad_video(frame), aad)


class _Stream:
    """Receive state of one (track[, slot, epoch]) stream: steps, replay window."""

    def __init__(self, base, salt, ratchet):
        self.keys, self.top, self.salt, self.ratchet = {0: base}, 0, salt, ratchet
        self.highest, self.seen = -1, set()

    def open(self, buf, plen, hl, step, ctr):
        if ctr <= self.highest - REPLAY_WINDOW or ctr in self.seen:
            return None
        if step in self.keys:
            key = self.keys[step]
        elif step == self.top + 1:
            key = self.ratchet(self.keys[self.top])
        else:
            return None
        body = buf[plen + hl:]
        try:
            pt = _c._decrypt(key, _nonce(self.salt, ctr), body[:-16], body[-16:], buf[:plen + hl])
        except _c.BadData:
            return None
        pt = unpad_video(pt)
        if pt is None or is_key_frame(pt) != (not buf[0] & 1):
            return None
        if step == self.top + 1:
            self.keys[step], self.top = key, step
            self.keys = {s: k for s, k in self.keys.items() if s >= step - 1}
        self.seen.add(ctr)
        if ctr > self.highest:
            self.highest = ctr
            self.seen = {c for c in self.seen if c > ctr - REPLAY_WINDOW}
        return pt


class VideoSealer:
    """1:1, one per direction and track. k_dir = that direction's voice key (k_ab or k_ba)."""

    def __init__(self, k_dir, t, start_counter=0):
        self.t = t
        self.base, self.salt = track_keys(k_dir, t)
        self.ctr = start_counter

    def seal(self, frame):
        ctr = self.ctr
        if ctr >= CTR_MAX_1TO1:
            raise RuntimeError("frame counter exhausted")
        self.ctr += 1
        step = ctr // STEP
        key = self.base
        for _ in range(step):
            key = cc.ratchet_key(key)
        return _seal(key, self.salt, kid_1to1(self.t, step), ctr, frame)


class VideoOpener:
    """1:1, one per direction: open(buf) -> (t, frame) or None; one stream per track."""

    def __init__(self, k_dir):
        self.streams = {t: _Stream(*track_keys(k_dir, t), cc.ratchet_key) for t in TRACKS}

    def open(self, buf):
        p = split_prefix(buf)
        if not p:
            return None
        h = parse_header_video(buf[p[1]:], 5)
        if not h or len(buf) < p[1] + h[2] + 16:
            return None
        kid, ctr, hl = h
        t, step = kid >> 32, kid & 0xFFFFFFFF
        if t not in TRACKS or ctr >= CTR_MAX_1TO1 or step != ctr // STEP:
            return None
        out = self.streams[t].open(buf, p[1], hl, step, ctr)
        return None if out is None else (t, out)


class GroupVideoSealer:
    """Group, one per track of this member. set_key() at each epoch switch, as the voice sealer."""

    def __init__(self, slot, t):
        self.slot, self.t, self.epoch, self.ctr = slot, t, None, 0

    def set_key(self, epoch, K, start_counter=0):
        self.base, self.salt = group_track_keys(K, self.t, self.slot, epoch)
        self.epoch, self.ctr = epoch, start_counter

    def seal(self, frame):
        if self.epoch is None:
            raise RuntimeError("no sender key yet")
        ctr = self.ctr
        if ctr >= CTR_MAX_GROUP:
            raise RuntimeError("frame counter exhausted")
        self.ctr += 1
        step = ctr // STEP
        key = self.base
        for _ in range(step):
            key = ratchet_group(key)
        return _seal(key, self.salt, kid_group(self.t, self.slot, self.epoch, step), ctr, frame)


def ratchet_group(key):
    return _c.hkdf(key, b"osyr-group ratchet v1", 32)


class GroupVideoOpener:
    """open(buf) -> (slot, t, frame) or None. Keys by add_key(slot, epoch, K) (every track of that sender)."""

    def __init__(self):
        self.streams = {}

    def add_key(self, slot, epoch, K):
        for t in TRACKS:
            self.streams.setdefault((t, slot, epoch), _Stream(*group_track_keys(K, t, slot, epoch), ratchet_group))

    def forget(self, slot):
        self.streams = {k: v for k, v in self.streams.items() if k[1] != slot}

    def open(self, buf):
        p = split_prefix(buf)
        if not p:
            return None
        h = parse_header_video(buf[p[1]:], 7)
        if not h or len(buf) < p[1] + h[2] + 16:
            return None
        kid, ctr, hl = h
        t, slot, epoch, step = split_kid_group(kid)
        if t not in TRACKS or kid >= 3 * 2 ** 48 or ctr >= CTR_MAX_GROUP or step != ctr // STEP:
            return None
        st = self.streams.get((t, slot, epoch))
        if st is None:
            return None
        out = st.open(buf, p[1], hl, step, ctr)
        return None if out is None else (slot, t, out)
