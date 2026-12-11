#!/usr/bin/env python3
"""OSYR — video calls: the video frame crypto (docs/VIDEO-CALLS-PLAN.md V1, formats at the top of videocrypto.js).

Usage: tests/videocrypto_cases.py     prints the cases that fail; exit code 1 if any.

1. The Python reference (osyr/call/videocrypto.py) against tests/video_vectors.json, and its behaviour: buckets,
   canonical padding, the synthetic prefix, tamper, replay, wrong track, a relabelled KID, separate counters.
2. The JS (videocrypto.js) in a headless Chromium against the same vectors (tests/videocrypto_test.mjs). Browser as in
   tests/callcrypto_cases.py; OSYR_SKIP_BROWSER=1 skips that part on purpose.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmpclean  # noqa: E402,F401
import callcrypto_cases as base  # noqa: E402

ROOT = base.ROOT
from osyr.call import videocrypto as v  # noqa: E402
import video_vectors_make as make  # noqa: E402

V = json.load(open(os.path.join(ROOT, "tests", "video_vectors.json")))
H = bytes.fromhex
check = base.check


def python():
    check("vectors are what the maker makes now", make.make() == V)
    for n, b in V["buckets"]:
        check(f"bucket {n}", v.bucket_size(n) == b)
    # every bucket is a multiple of 16 and the steps are at most 17 %
    sizes, n = [], 1
    while n:
        n = v.bucket_size((sizes[-1] + 1) if sizes else 1)
        if n:
            sizes.append(n)
    check("buckets multiples of 16", all(s % 16 == 0 for s in sizes))
    check("buckets grow by <= 17 %", all(b / a <= 1.17 for a, b in zip(sizes, sizes[1:])), str(len(sizes)))
    kd = H(V["one"]["k_dir"])
    for f in V["one"]["frames"]:
        if f["ctr"] // v.STEP <= 1:
            o = v.VideoOpener(kd).open(H(f["sealed"]))
            check(f"py 1:1 open t{f['t']} ctr {f['ctr']}", o == (f["t"], H(f["frame"])))
    s, o = v.VideoSealer(kd, v.CAMERA), v.VideoOpener(kd)
    a = s.seal(bytes([0x10]) + bytes(400))
    check("py key frame prefix", a[:10] == v.vp8_prefix(True))
    check("py open", o.open(a) is not None)
    check("py replay dropped", o.open(a) is None)
    b = s.seal(bytes([0x11, 2, 3]))
    check("py delta prefix", b[:3] == v.vp8_prefix(False))
    t = bytearray(b)
    t[-1] ^= 1
    check("py tamper dropped", o.open(bytes(t)) is None)
    lie = bytearray(b)
    lie[0] = 0x10
    check("py lying prefix dropped", o.open(bytes(lie)) is None)
    rel = bytearray(s.seal(bytes([0x11])))
    rel[4] = 2
    check("py relabelled track dropped", o.open(bytes(rel)) is None)
    check("py same frame camera vs screen differs",
          v.VideoSealer(kd, v.CAMERA).seal(b"\x11ab") != v.VideoSealer(kd, v.SCREEN).seal(b"\x11ab"))
    check("py non-canonical pad", v.unpad_video(bytes([0, 0, 0, 1, 7]) + bytes(250) + b"\x01") is None)
    check("py wrong bucket", v.unpad_video(bytes(300)) is None)
    check("py too large", v.bucket_size(4 * 2 ** 20 + 1) is None)
    try:
        v.pad_video(bytes(v.MAX_FRAME + 1))
        check("py frame above 4 MiB refused", False)
    except ValueError:
        check("py frame above 4 MiB refused", True)
    K = H(V["group"]["K"])
    g = v.GroupVideoOpener()
    g.add_key(5, 3, K)
    for f in V["group"]["frames"]:
        if f["ctr"] // v.STEP <= 1:
            check(f"py group open t{f['t']} ctr {f['ctr']}", g.open(H(f["sealed"])) == (5, f["t"], H(f["frame"])))
    other = v.GroupVideoSealer(6, v.CAMERA)
    other.set_key(3, K)
    check("py group unknown sender", g.open(other.seal(b"\x11x")) is None)
    g.forget(5)
    mine = v.GroupVideoSealer(5, v.CAMERA)
    mine.set_key(3, K)
    check("py group forgotten", g.open(mine.seal(b"\x11x")) is None)
    check("py group KID < 2^50", v.kid_group(2, 65535, 65535, 65535) < 2 ** 50)


if __name__ == "__main__":
    python()
    base.browser("videocrypto_test.html", min_checks=40)
    print(f"{base.TOTAL - len(base.FAILED)}/{base.TOTAL} passed")
    sys.exit(1 if base.FAILED else 0)
