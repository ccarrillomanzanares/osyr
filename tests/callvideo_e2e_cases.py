#!/usr/bin/env python3
"""OSYR <-> OSYR video through the whole OSYR side (docs/VIDEO-CALLS-PLAN.md 8.2, 8.3): two private-call Sessions
(osyr/call/private.py) with the REAL call server on a free local port, the REAL media helper (a host build:
OSYR_RTC_BUILD, default build/host/rtc-build; scripts/call-rtc-hostbuild.sh) and stand-ins for the two video programs
(tests/fake_call_capture.py, the gate and frame format of osyr-call-capture; tests/fake_call_view.py, which takes
the opened VP8 frames the helper passes on and, with a viewer build (scripts/call-view-hostbuild.sh, OSYR_VIEW_BUILD),
decodes them with the REAL osyr-call-view --stats; without one it can only count them). Checks: video is offered and agreed ("v":1 both ways); the camera turns on only through the
gate (a bar that does not answer: CAMERA_NO_INDICATOR, no capture started); the other side gets the sealed video
state and the frames, the colour sent when a viewer build decodes them; a window share reaches the other side's viewer as track 2; turning
off stops it; the server never sees the video state in the clear; at the end no capture or viewer is left.
Kills only its own children. python3 tests/callvideo_e2e_cases.py   exit 0 = all passed, or skipped with no helper build (as the other call suites)."""
import base64
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmpclean  # noqa: E402,F401

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-callvideo-e2e-"))
os.makedirs(os.path.join(HOME, "run"), mode=0o700)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_DATA_HOME=os.path.join(HOME, ".local/share"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local/state"), XDG_RUNTIME_DIR=os.path.join(HOME, "run"),
                  LANG="en_US.UTF-8")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.environ.get("OSYR_RTC_BUILD", os.path.join(ROOT, "build/host/rtc-build"))
HELPER = os.path.join(BUILD, "osyr-call-rtc")
if not os.access(HELPER, os.X_OK):
    print(f"skip: no helper build at {HELPER} (scripts/call-rtc-hostbuild.sh, or OSYR_RTC_BUILD)")
    sys.exit(0)
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.call import callcrypto as cc, media, private as pv  # noqa: E402
from osyr import camera  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import view_tools as vt  # noqa: E402
DECODE = vt.viewer_cmd() is not None

FAILED, TOTAL = [], 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}", flush=True)


def wait(cond, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


def lines(path):
    try:
        with open(path) as f:
            return [json.loads(x) for x in f if x.strip()]
    except OSError:
        return []


SERVER = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "scripts", "call-server.py"), "serve", "--port", "0",
                           "--pow-bits", "8"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
line = SERVER.stdout.readline()
URL = f"http://127.0.0.1:{int(line.split(':')[1].split(',')[0])}/call/api/v1"
pv.set_say_code(False)
SENT = []


class Recording(pv.Server):
    def call(self, op, timeout=35, **body):
        if op == "room.send":
            SENT.append(base64.b64decode(body["blob"]))
        return super().call(op, timeout, **body)


CAP_LOG = os.path.join(HOME, "capture.log")
media.CAPTURE = os.path.join(ROOT, "tests", "fake_call_capture.py")
media.VIEWER = os.path.join(ROOT, "tests", "fake_call_view.py")
media.CAMERA_DEVICE = "/dev/video-test"
os.environ["FAKE_CAPTURE_LOG"] = CAP_LOG
BAR = {"answers": True}
camera.call_gate = lambda nonce, device="": BAR["answers"]       # (the bar's acknowledgement: tested in camera's suite)
camera.call_gate_end = lambda: None
camera.refresh_bar = lambda: None
_beats = {}
pv.band_seen = lambda: (_beats.get("gen"), time.monotonic())  # (osyr-recbar's beat: none here; the gate: callvideo_cases.py)
_real_write = pv.Session._write_state


def _write_and_beat(self):     # the band "drawn" as soon as the state asks for it
    _real_write(self)
    if self.video["share"]:
        _beats["gen"] = self._band_id(self._share_gen)


pv.Session._write_state = _write_and_beat


def helper_cmd(name):
    return [HELPER, "--audio", "file", "--tone",
            "440" if name == "a" else "660", "--out", os.path.join(HOME, name + ".s16")]


def main():
    srv = Recording(URL)
    room = pv.make_room(srv)
    sa = pv.Session("a", room["s"], cap=room["cap"], name="Ana", server=srv, helper=helper_cmd("a"),
                    run=os.path.join(HOME, "run-a"), notice=lambda *a: None, stun=["stun:127.0.0.1:9"], video=True)
    sb = pv.Session("b", cc.parse_link(room["link"]), name="", server=srv, helper=helper_cmd("b"),
                    run=os.path.join(HOME, "run-b"), notice=lambda *a: None, stun=["stun:127.0.0.1:9"], video=True)
    out = {}
    ta = threading.Thread(target=lambda: out.__setitem__("a", sa.run()), daemon=True)
    tb = threading.Thread(target=lambda: out.__setitem__("b", sb.run()), daemon=True)
    ta.start()
    time.sleep(0.2)
    tb.start()
    check("connected", wait(lambda: sa.state == "active" and sb.state == "active" and sa.peer.guarded and sb.peer.guarded, 30),
          f"{sa.state} {sb.state}")
    check("video agreed both ways (v:1)", sa.peer.video_ok and sb.peer.video_ok and sa.video_possible())
    pid = os.getpid()
    for name, ses in (("a", sa), ("b", sb)):     # (each side's window logs to its own file)
        ses.peer.media.viewer_cmd = ["env", f"FAKE_VIEW_LOG={os.path.join(HOME, name + '-view.log')}",
                                     f"FAKE_VIEW_DECODE={int(DECODE)}", media.VIEWER]
    if not DECODE:
        print("(no viewer build: frames are counted, colours not checked; scripts/call-view-hostbuild.sh)")

    # the gate: a bar that does not answer, no camera
    BAR["answers"] = False
    r = sa.handle("camera", on=True, token=pv.video_token("camera", pid))
    check("no indicator: CAMERA_NO_INDICATOR", not r["ok"] and r.get("code") == "CAMERA_NO_INDICATOR", r)
    check("no indicator: the capture never got its go", not any("--camera" in x["argv"] for x in lines(CAP_LOG)) or
          not media.VideoMedia, "")
    check("no indicator: camera stays off", not sa.video["cam"])
    BAR["answers"] = True

    # camera on, a -> b
    r = sa.handle("camera", on=True, token=pv.video_token("camera", pid))
    check("camera on", r["ok"] and sa.video["cam"], r)
    check("b hears of it (sealed video state)", wait(lambda: sb.video["peer_cam"], 10), sb.video)
    blog = os.path.join(HOME, "b-view.log")
    check("b's window gets a's camera", wait(lambda: any(x["track"] == 1 and x["frames"] > 10 for x in lines(blog)), 20),
          lines(blog)[-1:])
    last = [x for x in lines(blog) if x["track"] == 1][-1:] or [{}]
    if DECODE:
        yuv = last[0].get("yuv") or [0, 0, 0]
        check("the colour that was sent (red), decoded by the real viewer",
              abs(yuv[0] - 81) <= 12 and abs(yuv[1] - 90) <= 12 and abs(yuv[2] - 240) <= 12, last)
        check("640x360", last[0].get("w") == 640 and last[0].get("h") == 360, last)
        check("nothing dropped by the viewer", last[0].get("dropped") == 0, last)
    else:
        check("VP8 frames, the first a key frame", last[0].get("keys", 0) >= 1 and last[0].get("bytes", 0) > 0, last)
    check("b's state counts a tile", wait(lambda: sb.video["tiles"] >= 1, 5), sb.video)

    # b shares a window
    r = sb.handle("share", on=True, target="window:7", token=pv.video_token("share", pid))
    check("b shares a window", r["ok"] and sb.video["share"], r)
    check("the capture was asked for that window, with the gate", wait(lambda:
          any(x["argv"][:2] == ["--screen", "window:7"] and "--gate" in x["argv"] for x in lines(CAP_LOG)), 5), lines(CAP_LOG))
    alog = os.path.join(HOME, "a-view.log")
    check("a's window gets the share (track 2)", wait(lambda: any(x["track"] == 2 and x["frames"] > 5 for x in lines(alog)), 20),
          lines(alog)[-1:])
    check("a knows b shares", wait(lambda: sa.video["peer_share"], 5), sa.video)

    # off
    r = sa.handle("camera", on=False)
    check("camera off (free, no token)", r["ok"] and not sa.video["cam"])
    check("b hears it is off", wait(lambda: not sb.video["peer_cam"], 10), sb.video)
    n0 = max([x["frames"] for x in lines(blog) if x["track"] == 1] or [0])
    time.sleep(2)
    n1 = max([x["frames"] for x in lines(blog) if x["track"] == 1] or [0])
    check("no more camera pictures after off", n1 - n0 <= 10, (n0, n1))
    r = sb.handle("share", on=False)
    check("share stop", r["ok"] and not sb.video["share"])

    # the server: only sealed blobs; no video state in the clear
    check("the server never sees the video state", not any(b'"cam"' in b or b'"share"' in b for b in SENT))
    st = sa.handle("status")["data"]["call"]
    check("status: counts only", set(st["video"]) == {"cam", "share", "peer_cam", "peer_share", "tiles", "possible"}, st)

    sa.handle("hangup")
    ta.join(20)
    tb.join(20)
    check("ended", out.get("a") in ("ended", "ended_other") and out.get("b") in ("ended", "ended_other"), out)
    time.sleep(1)
    left = subprocess.run(["pgrep", "-f", "-P", str(os.getpid()), "fake_call_(capture|view)"], capture_output=True, text=True).stdout
    check("no capture or viewer left", not left.strip(), left)
    check("video stats kept (counts)", (sa.video_stats.get("camera") or {}).get("sent") or 0 > 0, sa.video_stats)


if __name__ == "__main__":
    try:
        main()
    finally:
        SERVER.terminate()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    sys.exit(1 if FAILED else 0)
