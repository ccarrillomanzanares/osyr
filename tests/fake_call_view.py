#!/usr/bin/env python3
"""A stand-in for osyr-call-view in tests: reads the records OSYR's media.py passes on from the helper (u8 track,
u32le length, an opened VP8 frame still encoded; length 0 = the track stopped) from stdin. It cannot decode, so it
keeps, in FAKE_VIEW_LOG, one JSON line per track every 5 frames: {"track", "frames", "bytes", "keys", "pid"}.
With FAKE_VIEW_DECODE=1 and a viewer build (tests/view_tools.py: OSYR_VIEW_BUILD, default build/view) it hands the
records to the REAL viewer's --stats mode and logs its lines instead: {"track", "frames" (decoded), "w", "h",
"yuv": [means of Y, U, V], "dropped", "pid"}. Exits 0 at the end of its input, or 2 on bad framing as the viewer."""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import view_tools as vt  # noqa: E402

log = os.environ.get("FAKE_VIEW_LOG", os.devnull)
f = sys.stdin.buffer
n, size, keys = {}, {}, {}


def say(obj):
    obj["pid"] = os.getpid()
    with open(log, "a") as g:
        g.write(json.dumps(obj) + "\n")


real = None
if os.environ.get("FAKE_VIEW_DECODE") == "1" and vt.viewer_cmd():
    real = vt.ViewStats(every=5)
    real.on_line = lambda j: say(dict(j))


def end(code):
    if real:
        real.close()
    sys.exit(code)


def exact(k):
    b = b""
    while len(b) < k:
        x = f.read(k - len(b))
        if not x:
            end(0 if not b else 2)
        b += x
    return b


while True:
    t, length = struct.unpack("<BI", exact(5))
    if t not in (1, 2) or length > vt.MAX_FRAME:
        end(2)
    data = exact(length) if length else b""
    if real:
        real.write(vt.record(t, data))
        continue
    n[t] = n.get(t, 0) + 1
    size[t] = size.get(t, 0) + len(data)
    keys[t] = keys.get(t, 0) + (1 if data and not data[0] & 1 else 0)
    if n[t] % 5 == 1:
        say({"track": t, "frames": n[t], "bytes": size[t], "keys": keys[t], "stopped": not data})
