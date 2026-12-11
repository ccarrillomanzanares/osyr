#!/usr/bin/env python3
"""Make tests/video_vectors.json: the shared vectors of the video frames of private calls (docs/VIDEO-CALLS-PLAN.md
5.1-5.4, piece V1).

Usage: tests/video_vectors_make.py

Everything is made by the Python reference (osyr/call/videocrypto.py over OpenSSL) from fixed inputs; the JS
(videocrypto.js, tests/videocrypto_test.mjs in a browser) and the helper's C++ (videocrypt-test) must give the same
bytes. Voice vectors (call_vectors.json, group_vectors.json) are untouched: voice bytes do not change.
"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.call import videocrypto as v  # noqa: E402


def det(label, n):
    return hashlib.shake_256(b"osyr-video test " + label.encode()).digest(n)


def frame(label, n, key):
    b = bytearray(det("frame " + label, n))
    if n:
        b[0] = (b[0] & 0xFE) | (0 if key else 1)
    return bytes(b)


# (label, length, key frame?, start counter)
FRAMES = [("small key", 9, True, 0), ("delta", 300, False, 1), ("bucket edge", 252, False, 7),
          ("next bucket", 253, False, 8), ("big key", 5000, True, 2 ** 20 + 3), ("large ctr", 1000, False, 2 ** 35 + 17)]


def make():
    out = {"buckets": [[n, v.bucket_size(n)] for n in (0, 1, 256, 257, 288, 289, 465, 4096, 100000, 4 * 2 ** 20, 4 * 2 ** 20 + 1)],
           "prefix": {"key": v.vp8_prefix(True).hex(), "delta": v.vp8_prefix(False).hex()}}
    kd = det("k_dir", 32)
    one = {"k_dir": kd.hex(), "tracks": [], "frames": []}
    for t in v.TRACKS:
        k, s = v.track_keys(kd, t)
        one["tracks"].append({"t": t, "key": k.hex(), "salt": s.hex()})
        for label, n, key, ctr in FRAMES:
            f = frame(f"{t} {label}", n, key)
            sealed = v.VideoSealer(kd, t, start_counter=ctr).seal(f)
            one["frames"].append({"t": t, "ctr": ctr, "frame": f.hex(), "sealed": sealed.hex()})
    out["one"] = one
    K = det("sender key", 32)
    grp = {"K": K.hex(), "slot": 5, "epoch": 3, "tracks": [], "frames": []}
    for t in v.TRACKS:
        k, s = v.group_track_keys(K, t, 5, 3)
        grp["tracks"].append({"t": t, "key": k.hex(), "salt": s.hex()})
        for label, n, key, ctr in FRAMES:
            f = frame(f"g{t} {label}", n, key)
            sl = v.GroupVideoSealer(5, t)
            sl.set_key(3, K, start_counter=ctr)
            grp["frames"].append({"t": t, "ctr": ctr, "frame": f.hex(), "sealed": sl.seal(f).hex()})
    out["group"] = grp
    return out


if __name__ == "__main__":
    path = os.path.join(ROOT, "tests", "video_vectors.json")
    with open(path, "w") as f:
        json.dump(make(), f, indent=1)
        f.write("\n")
    print("written", path)
