#!/usr/bin/env python3
"""A stand-in for osyr-call-capture in tests (callvideo_e2e_cases.py): the same command line, gate and frames.
--camera DEV: 640x360 flat colour FAKE_CAPTURE_CAMERA (Y,U,V; default red 81,90,240); --screen X: 320x240 green
(145,54,34). Reads the nonce line, then waits for "go <nonce>" before any frame (anything else: exit 3). 15 fps
until stdin ends or SIGTERM. Writes its start to FAKE_CAPTURE_LOG (one JSON line) if set."""
import json
import os
import signal
import struct
import sys
import threading
import time

a = sys.argv[1:]
cam = "--camera" in a
log = os.environ.get("FAKE_CAPTURE_LOG")
if log:
    with open(log, "a") as f:
        f.write(json.dumps({"argv": a}) + "\n")
nonce = sys.stdin.readline().strip()
go = sys.stdin.readline().strip()
if go != f"go {nonce}" or not nonce:
    sys.exit(3)
stop = threading.Event()
signal.signal(signal.SIGTERM, lambda *x: stop.set())
threading.Thread(target=lambda: (sys.stdin.read(), stop.set()), daemon=True).start()
w, h = (640, 360) if cam else (320, 240)
y, u, v = [int(x) for x in os.environ.get("FAKE_CAPTURE_CAMERA", "81,90,240").split(",")] if cam else (145, 54, 34)
frame = struct.pack("<II", w, h) + bytes([y]) * (w * h) + bytes([u]) * (w * h // 4) + bytes([v]) * (w * h // 4)
out = sys.stdout.buffer
while not stop.is_set():
    try:
        out.write(frame)
        out.flush()
    except (BrokenPipeError, OSError):
        break
    time.sleep(1 / 15)
