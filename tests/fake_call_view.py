#!/usr/bin/env python3
"""A stand-in for osyr-call-view in tests: reads u8 track, u32le w, u32le h, I420 frames from stdin and keeps, in
FAKE_VIEW_LOG, one JSON line per track every 5 frames: {"track", "frames", "w", "h", "yuv": [means of Y, U, V]}."""
import json
import os
import struct
import sys

log = os.environ.get("FAKE_VIEW_LOG", os.devnull)
f = sys.stdin.buffer
n = {}


def exact(k):
    b = b""
    while len(b) < k:
        x = f.read(k - len(b))
        if not x:
            sys.exit(0)
        b += x
    return b


while True:
    t, w, h = struct.unpack("<BII", exact(9))
    data = exact(w * h * 3 // 2) if w and h else b""
    n[t] = n.get(t, 0) + 1
    if n[t] % 5 == 1 and data:
        ys, us = w * h, w * h // 4
        mean = [sum(data[0:ys:97]) // len(data[0:ys:97]), sum(data[ys:ys + us:31]) // len(data[ys:ys + us:31]),
                sum(data[ys + us::31]) // len(data[ys + us::31])]
        with open(log, "a") as g:
            g.write(json.dumps({"track": t, "frames": n[t], "w": w, "h": h, "yuv": mean, "pid": os.getpid()}) + "\n")
