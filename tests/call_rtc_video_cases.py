"""1:1 video in osyr-call-rtc (docs/VIDEO-CALLS-PLAN.md 5, 8.2; protocol at the top of its main.cpp), on the host:

  1. unit tests: videocrypt-test (tests/video_vectors.json: the bytes of videocrypto.js/.py) and vp8-test (VP8 RTP
     payload, hostile packets)
  2. SDP: the helper's offer with video (mid 0 audio, 1 camera, 2 screen; VP8 only; nack, nack pli, ccm fir; no
     header extension at all); its answers to a Chrome-like offer (audio + 2 video m-lines, VP8/VP9/H264/AV1, many
     extensions): with video, VP8 sendrecv and our own feedback only; WITHOUT video (today's behaviour), the video
     m-lines answered inactive, VP8 only, no extension, no SSRC of the offer echoed
  3. helper <-> helper, both with video (keys and signalling passed directly between the two, no call server):
     A sends a red test camera, B a blue camera and a green screen; the opened VP8 frames come out of --view-fd whole,
     starting at a key frame, and the REAL viewer (osyr-call-view --stats, which decodes them in its sandbox: the
     helper never does) shows each side the other's colours (BT.601) and sizes; frames opened, none dropped beyond a
     few at the start, sealed sizes on the buckets; {"op":"keyframe"} makes the other side send a key frame; a camera
     turned off stops its frames, the other side says so and its view gets a stop record; garbage VP8 inside validly
     sealed frames (test_garbage) only passes through: the helper and the voice go on, the viewer drops it and
     decodes again from the next key frame
  4. reconnect (test_block, as tests/call_reconnect_cases.py): video comes back on the new leg with a key frame, the
     frame counters go on (no counter used twice: no replay, ctr only grows), the viewer's colours are right
  5. one side without video: voice only, works; the other's camera sends nothing
  6. sources: raw I420 frames from an inherited fd (yellow), and bad sources (unknown, a frame size not allowed)
     give video_error source while the voice goes on

Helper from scripts/call-rtc-hostbuild.sh (a test build: OSYR_RTC_TEST_HOOKS gives test:RRGGBB, test_block and
test_garbage; OSYR_RTC_BUILD), viewer from scripts/call-view-hostbuild.sh (OSYR_VIEW_BUILD; tests/view_tools.py).
Kills only its own children.
    python3 tests/call_rtc_video_cases.py        exit 0 = all passed
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.environ.get("OSYR_RTC_BUILD", os.path.join(ROOT, "build/host/rtc-build"))
HELPER = os.path.join(BUILD, "osyr-call-rtc")
sys.path.insert(0, os.path.join(ROOT, "board/osyr/rootfs-overlay/usr/lib/osyr"))
from osyr.call import videocrypto as vc  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import view_tools as vt  # noqa: E402

fails = 0


def ok(cond, msg):
    global fails
    print(("  ok   " if cond else "  FAIL ") + msg, flush=True)
    if not cond:
        fails += 1


def yuv(rgb):
    """BT.601 studio range, as the helper's test source."""
    r, g, b = (rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255
    return (16 + (65.481 * r + 128.553 * g + 24.966 * b) / 255, 128 + (-37.797 * r - 74.203 * g + 112.0 * b) / 255,
            128 + (112.0 * r - 93.786 * g - 18.214 * b) / 255)


def near(got, rgb, tol=12):
    return bool(got) and all(abs(a - b) <= tol for a, b in zip(got, yuv(rgb)))


class Helper:
    """One osyr-call-rtc; its events collected with their time."""

    def __init__(self, name, tmp, tone, extra=(), pass_fds=(), view=False):
        self.name = name
        self.recs, self.stops, self.bad, self.first_key = {1: 0, 2: 0}, {1: 0, 2: 0}, [], {}
        self.viewer = None
        extra, pass_fds = list(extra), tuple(pass_fds)
        if view:   # --view-fd: the records counted here, and decoded by the real viewer
            vr, vw = os.pipe()
            extra += ["--view-fd", str(vw)]
            pass_fds += (vw,)
            self.viewer = vt.ViewStats(every=5)
        self.p = subprocess.Popen([HELPER, "--audio", "file", "--tone", str(tone), "--out", os.path.join(tmp, name + ".s16")]
                                  + extra, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, pass_fds=pass_fds)
        if view:
            os.close(vw)
            threading.Thread(target=self._view, args=(vr,), daemon=True).start()
        self.ev, self.peer, self.lock = [], None, threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _view(self, fd):
        with os.fdopen(fd, "rb", buffering=0) as f:
            while True:
                head = f.read(5)
                if not head:
                    break
                if len(head) < 5:
                    head += f.read(5 - len(head))
                t, n = head[0], struct.unpack("<I", head[1:5])[0]
                if t not in (1, 2) or n > vt.MAX_FRAME:
                    self.bad.append((t, n))
                    break
                body = b""
                while len(body) < n:
                    c = f.read(n - len(body))
                    if not c:
                        break
                    body += c
                if len(body) < n:
                    self.bad.append(("short", t, n))
                    break
                if n:
                    self.first_key.setdefault(t, not body[0] & 1)
                    self.recs[t] += 1
                else:
                    self.stops[t] += 1
                self.viewer.write(head + body)
        self.viewer.close()

    def pic(self, track):
        """The viewer's last line for a track: {track, frames (decoded), w, h, yuv, dropped, in}."""
        return self.viewer.last(track) if self.viewer else {}

    def _read(self):
        for line in self.p.stdout:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            self.ev.append((time.time(), e))
            if e.get("ev") == "signal" and self.peer:
                self.peer.send({"op": "signal", "m": e["m"]})

    def send(self, obj):
        with self.lock:
            try:
                self.p.stdin.write(json.dumps(obj) + "\n")
                self.p.stdin.flush()
            except (BrokenPipeError, ValueError):
                pass

    def stats(self):
        return next((e for _, e in reversed(self.ev) if e.get("ev") == "stats"), {})

    def video(self, track):
        return (self.stats().get("video") or {}).get(track) or {}

    def has(self, **kw):
        return any(all(e.get(k) == v for k, v in kw.items()) for _, e in self.ev)

    def count(self, **kw):
        return sum(1 for _, e in self.ev if all(e.get(k) == v for k, v in kw.items()))

    def stop(self):
        self.send({"op": "stop"})
        try:
            self.p.stdin.close()
        except (BrokenPipeError, ValueError):
            pass
        try:
            self.p.wait(15)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()


def wait(cond, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if cond():
            return True
        time.sleep(0.1)
    return False


def pair(tmp, video_a=True, video_b=True, rejoin=False, extra_a=(), fds_a=(), view=False):
    keys = [os.urandom(32).hex(), os.urandom(12).hex(), os.urandom(32).hex(), os.urandom(12).hex()]
    A = Helper("a", tmp, 440, extra_a, fds_a, view=view)
    B = Helper("b", tmp, 660, view=view)
    A.peer, B.peer = B, A
    A.send({"op": "keys", "send": {"key": keys[0], "salt": keys[1]}, "recv": {"key": keys[2], "salt": keys[3]}})
    B.send({"op": "keys", "send": {"key": keys[2], "salt": keys[3]}, "recv": {"key": keys[0], "salt": keys[1]}})
    B.send({"op": "start", "role": "answer", "video": video_b, "rejoin": rejoin})
    A.send({"op": "start", "role": "offer", "video": video_a, "rejoin": rejoin})
    return A, B


def helper_sdp(lines, timeout=10):
    p = subprocess.run([HELPER, "--audio", "file"], input="".join(json.dumps(x) + "\n" for x in lines), capture_output=True,
                       text=True, timeout=timeout)
    ev = [json.loads(x) for x in p.stdout.splitlines()]
    return next((e["m"]["d"]["sdp"] for e in ev if e.get("ev") == "signal" and e["m"].get("t") == "sdp"), ""), ev, p.returncode


def mblocks(sdp):
    blocks, cur = [], None
    for line in sdp.splitlines():
        if line.startswith("m="):
            cur = [line]
            blocks.append(cur)
        elif cur is not None:
            cur.append(line)
    return blocks


def chrome_offer():
    """A Chrome-like offer: audio + 2 video m-lines (camera, screen), sendrecv, many codecs and extensions."""
    L = ["v=0", "o=- 4611731400430051336 2 IN IP4 127.0.0.1", "s=-", "t=0 0", "a=group:BUNDLE 0 1 2",
         "a=extmap-allow-mixed", "a=msid-semantic: WMS stream1"]
    common = ["c=IN IP4 0.0.0.0", "a=rtcp:9 IN IP4 0.0.0.0", "a=ice-ufrag:abcd", "a=ice-pwd:abcdefghijklmnopqrstuvwx",
              "a=ice-options:trickle",
              "a=fingerprint:sha-256 6B:8B:F0:65:5F:78:E2:51:3B:AC:6F:F3:3F:46:1B:35:DC:B8:5F:64:1A:24:C2:43:F0:A1:58:D0:A1:2C:19:08",
              "a=setup:actpass"]
    L += ["m=audio 9 UDP/TLS/RTP/SAVPF 111 63 9 0 8 13 110 126"] + common + [
        "a=mid:0", "a=extmap:1 urn:ietf:params:rtp-hdrext:ssrc-audio-level",
        "a=extmap:2 http://www.webrtc.org/experiments/rtp-hdrext/abs-send-time",
        "a=extmap:3 http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01",
        "a=extmap:4 urn:ietf:params:rtp-hdrext:sdes:mid", "a=sendrecv", "a=msid:stream1 audio1", "a=rtcp-mux",
        "a=rtcp-rsize", "a=rtpmap:111 opus/48000/2", "a=rtcp-fb:111 transport-cc", "a=fmtp:111 minptime=10;useinbandfec=1",
        "a=rtpmap:63 red/48000/2", "a=fmtp:63 111/111", "a=rtpmap:9 G722/8000", "a=rtpmap:0 PCMU/8000",
        "a=rtpmap:8 PCMA/8000", "a=rtpmap:13 CN/8000", "a=rtpmap:110 telephone-event/48000",
        "a=rtpmap:126 telephone-event/8000", "a=ssrc:1111 cname:chromecname", "a=ssrc:1111 msid:stream1 audio1"]
    for mid, ssrc, rtx in (("1", 2222, 2223), ("2", 3333, 3334)):
        L += ["m=video 9 UDP/TLS/RTP/SAVPF 96 97 98 99 102 103 45 46"] + common + [
            f"a=mid:{mid}", "a=extmap:14 urn:ietf:params:rtp-hdrext:toffset",
            "a=extmap:2 http://www.webrtc.org/experiments/rtp-hdrext/abs-send-time",
            "a=extmap:13 urn:3gpp:video-orientation",
            "a=extmap:3 http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01",
            "a=extmap:5 http://www.webrtc.org/experiments/rtp-hdrext/playout-delay",
            "a=extmap:6 http://www.webrtc.org/experiments/rtp-hdrext/video-content-type",
            "a=extmap:7 http://www.webrtc.org/experiments/rtp-hdrext/video-timing",
            "a=extmap:8 http://www.webrtc.org/experiments/rtp-hdrext/color-space",
            "a=extmap:4 urn:ietf:params:rtp-hdrext:sdes:mid",
            "a=extmap:10 urn:ietf:params:rtp-hdrext:sdes:rtp-stream-id",
            "a=extmap:11 urn:ietf:params:rtp-hdrext:sdes:repaired-rtp-stream-id",
            "a=sendrecv", f"a=msid:stream1 video{mid}", "a=rtcp-mux", "a=rtcp-rsize",
            "a=rtpmap:96 VP8/90000", "a=rtcp-fb:96 goog-remb", "a=rtcp-fb:96 transport-cc", "a=rtcp-fb:96 ccm fir",
            "a=rtcp-fb:96 nack", "a=rtcp-fb:96 nack pli", "a=rtpmap:97 rtx/90000", "a=fmtp:97 apt=96",
            "a=rtpmap:98 VP9/90000", "a=rtcp-fb:98 nack", "a=fmtp:98 profile-id=0", "a=rtpmap:99 rtx/90000",
            "a=fmtp:99 apt=98", "a=rtpmap:102 H264/90000", "a=rtcp-fb:102 nack",
            "a=fmtp:102 level-asymmetry-allowed=1;packetization-mode=1;profile-level-id=42001f",
            "a=rtpmap:103 rtx/90000", "a=fmtp:103 apt=102", "a=rtpmap:45 AV1/90000", "a=rtpmap:46 rtx/90000",
            "a=fmtp:46 apt=45", f"a=ssrc-group:FID {ssrc} {rtx}", f"a=ssrc:{ssrc} cname:chromecname",
            f"a=ssrc:{ssrc} msid:stream1 video{mid}", f"a=ssrc:{rtx} cname:chromecname", f"a=ssrc:{rtx} msid:stream1 video{mid}"]
    return "\r\n".join(L) + "\r\n"


KEYS = {"op": "keys", "send": {"key": "ab" * 32, "salt": "cd" * 12}, "recv": {"key": "ef" * 32, "salt": "01" * 12}}


def sdp_cases():
    print("2. SDP")
    offer, _, _ = helper_sdp([KEYS, {"op": "start", "role": "offer", "video": True}])
    b = mblocks(offer)
    mids = [next((x[6:] for x in blk if x.startswith("a=mid:")), None) for blk in b]
    ok([blk[0].split()[0] for blk in b] == ["m=audio", "m=video", "m=video"] and mids == ["0", "1", "2"],
       f"offer with video: audio mid 0, camera mid 1, screen mid 2 ({mids})")
    vids = b[1:]
    ok(all(blk[0].endswith("SAVPF 96") and "a=rtpmap:96 VP8/90000" in blk and "a=sendrecv" in blk for blk in vids),
       "video m-lines: VP8 only, sendrecv")
    ok(all({"a=rtcp-fb:96 nack", "a=rtcp-fb:96 nack pli", "a=rtcp-fb:96 ccm fir"} <= set(blk) for blk in vids),
       "video feedback: nack, nack pli, ccm fir")
    ok("extmap" not in offer, "no header extension anywhere in the offer")
    plain, _, _ = helper_sdp([KEYS, {"op": "start", "role": "offer"}])
    ok(len(mblocks(plain)) == 1 and "m=video" not in plain, "without video: the offer is audio only, as before")

    co = chrome_offer()
    sig = {"op": "signal", "m": {"t": "sdp", "d": {"type": "offer", "sdp": co}}}
    ans, ev, rc = helper_sdp([KEYS, {"op": "start", "role": "answer"}, sig])
    b = mblocks(ans)
    ok(len(b) == 3 and b[0][0].startswith("m=audio") and "a=sendrecv" in b[0], "no video: audio answered sendrecv")
    ok(all(blk[0].startswith("m=video") and ("a=inactive" in blk or blk[0].split()[1] == "0") for blk in b[1:]),
       "no video: both video m-lines answered inactive")
    ok("extmap" not in ans and "VP9" not in ans and "H264" not in ans and "AV1" not in ans and "rtx" not in ans,
       "no video: no extension, no codec of the offer but VP8 echoed")
    ok("2222" not in ans and "3333" not in ans and "ssrc-group" not in ans, "no video: the offer's SSRCs are not echoed")
    ok(not any(e.get("ev") == "error" for e in ev), "no error")
    ans, ev, rc = helper_sdp([KEYS, {"op": "start", "role": "answer", "video": True}, sig])
    b = mblocks(ans)
    ok(len(b) == 3 and all(blk[0].endswith("SAVPF 96") and "a=sendrecv" in blk and "a=rtpmap:96 VP8/90000" in blk
                           for blk in b[1:]), "with video: both video m-lines VP8 (the offer's 96), sendrecv")
    ok(all({"a=rtcp-fb:96 nack", "a=rtcp-fb:96 nack pli", "a=rtcp-fb:96 ccm fir"} <= set(blk) for blk in b[1:])
       and "goog-remb" not in ans and "transport-cc" not in ans, "with video: our own feedback lines only")
    ok("extmap" not in ans and "ssrc-group" not in ans, "with video: no extension, no SSRC group echoed")
    ok(all(any(x.startswith("a=ssrc:") for x in blk) for blk in b[1:]), "with video: our SSRC on each video m-line")


def check_buckets(v):
    return all(vc.bucket_size(s - 16) == s - 16 for s in (v.get("sizes_min", 0), v.get("sizes_max", 0)) if s)


def main():
    if not os.path.exists(HELPER):
        print("skip: no helper at", HELPER, "(run scripts/call-rtc-hostbuild.sh)")
        return 0
    if vt.viewer_cmd() is None:
        print("skip: no viewer build at", vt.VIEW, "(run scripts/call-view-hostbuild.sh): it decodes the video here")
        return 1
    print("1. unit tests")
    for exe, args in (("videocrypt-test", [os.path.join(ROOT, "tests/video_vectors.json")]), ("vp8-test", [])):
        r = subprocess.run([os.path.join(BUILD, exe)] + args, capture_output=True, text=True, timeout=300)
        print("  " + r.stdout.strip().replace("\n", "\n  "))
        ok(r.returncode == 0, exe)
    sdp_cases()
    tmp = tempfile.mkdtemp(prefix="callvid-")
    RED, BLUE, GREEN, YELLOW = 0xff0000, 0x0000ff, 0x00ff00, 0xffff00

    print("3. helper <-> helper with video")
    A, B = pair(tmp, view=True)
    try:
        ok(wait(lambda: A.has(ev="guard") and B.has(ev="guard"), 30), "both guards passed")
        A.send({"op": "video", "track": "camera", "on": True, "source": "test:ff0000"})
        B.send({"op": "video", "track": "camera", "on": True, "source": "test:0000ff"})
        B.send({"op": "video", "track": "screen", "on": True, "source": "test:00ff00"})
        st = dict(x.split(":", 1) for x in open(f"/proc/{A.p.pid}/status"))
        lim = {x[:26].strip(): x[26:].split() for x in open(f"/proc/{A.p.pid}/limits").read().splitlines()[1:]}
        ok(st["NoNewPrivs"].strip() == "1" and lim["Max core file size"][:2] == ["0", "0"]
           and int(lim["Max open files"][1]) <= 512 and lim["Max address space"][1] != "unlimited",
           f"the helper hardens itself: no_new_privs, no core, NOFILE {lim['Max open files'][1]}, AS {lim['Max address space'][1]}")
        ok(wait(lambda: A.has(ev="video", track="camera", dir="recv", on=True) and A.has(ev="video", track="screen", dir="recv", on=True)
                and B.has(ev="video", track="camera", dir="recv", on=True), 15), "each side says the other's tracks are on")
        ok(A.has(ev="video", track="camera", dir="send", on=True) and B.has(ev="video", track="screen", dir="send", on=True),
           "and its own are sent")
        time.sleep(6)
        ac, as_, bc = A.video("camera"), A.video("screen"), B.video("camera")
        pa1, pa2, pb1 = A.pic(1), A.pic(2), B.pic(1)
        print(f"  a's viewer: camera {pa1}, screen {pa2}\n  b's viewer: camera {pb1}")
        ok(near(pa1.get("yuv"), BLUE) and near(pa2.get("yuv"), GREEN) and near(pb1.get("yuv"), RED),
           "each side's viewer decodes the other's colours")
        ok((pa1.get("w"), pa1.get("h")) == (640, 360) and (pa2.get("w"), pa2.get("h")) == (1280, 720),
           "picture sizes: camera 640x360, screen 1280x720")
        ok(all(p.get("dropped") == 0 for p in (pa1, pa2, pb1)), "the viewers dropped nothing (the view starts at a key frame)")
        print(f"  a camera {ac}\n  a screen {as_}\n  b camera {bc}")
        bv = B.video("camera")
        ok(bc.get("opened", 0) >= 60 and ac.get("opened", 0) >= 60 and as_.get("opened", 0) >= 20,
           "frames opened: camera 15/s, screen 5/s")
        ok(all(x.get("dropped", 99) <= 3 for x in (ac, as_, bc)), "none dropped beyond a few at the start")
        ok("decoded" not in ac and "rx_yuv" not in ac and "rx_size" not in ac, "the helper decodes nothing (no such stats)")
        ok(all(check_buckets(x) for x in (A.video("camera"), bv, B.video("screen"))),
           "every sealed size is a bucket + tag (sizes_min/max)")
        ok(bv.get("keyframes", 0) >= 1 and ac.get("rx_keyframes", 0) >= 1, "key frames sent and received")
        ok(A.recs[1] >= 30 and A.recs[2] >= 10 and not A.bad and A.first_key == {1: True, 2: True},
           f"--view-fd: whole VP8 frames of both tracks, each track starting at a key frame ({A.recs}, bad {A.bad})")
        ok(ac.get("to_view", 0) >= A.recs[1] - 20 and ac.get("view_lost") == 0, f"to_view and view_lost counted ({ac.get('to_view')}, {ac.get('view_lost')})")
        st = A.stats()
        ok(st.get("rtp_ext") == 0 and st.get("dropped") == 0 and st.get("opened", 0) > 200, "the voice goes on, no extension")
        # {"op":"keyframe"}: b asks a for a key frame of its camera now
        k0, q0 = A.video("camera").get("keyframes", 0), B.video("camera").get("key_asks", 0)
        time.sleep(1.2)
        B.send({"op": "keyframe", "track": "camera"})
        ok(wait(lambda: A.video("camera").get("keyframes", 0) > k0 and B.video("camera").get("key_asks", 0) > q0, 5),
           "keyframe op: b asks (PLI) and a sends a key frame at once")
        # garbage VP8 inside validly sealed frames: passes through the helper, the viewer drops it
        o0, d0, v0 = B.video("camera").get("opened", 0), B.pic(1).get("dropped", 0), B.stats().get("opened", 0)
        A.send({"op": "test_garbage", "track": "camera", "n": 40})
        time.sleep(4)
        bvc = B.video("camera")
        ok(B.p.poll() is None and bvc.get("opened", 0) >= o0 + 40 and (bvc.get("drops") or {}).get("bad") == 0,
           f"40 garbage frames sealed by a: b opens them and goes on ({bvc.get('opened')} opened)")
        sb = B.stats()
        ok(sb.get("opened", 0) > v0 + 150 and sb.get("dropped") == 0, "b's voice goes on through it")
        ok(B.viewer.p.poll() is None, "b's viewer does not stop on it")
        B.send({"op": "keyframe", "track": "camera"})
        f0 = B.pic(1).get("frames", 0)
        ok(wait(lambda: B.pic(1).get("frames", 0) > f0 + 10 and near(B.pic(1).get("yuv"), RED), 8)
           and B.pic(1).get("dropped", 0) > d0, f"it dropped the garbage, and after the next key frame decodes red again ({B.pic(1)})")
        n0 = B.video("camera").get("opened", 0)
        A.send({"op": "video", "track": "camera", "on": False})
        ok(wait(lambda: A.has(ev="video", track="camera", dir="send", on=False), 5), "a: camera send off")
        ok(wait(lambda: B.has(ev="video", track="camera", dir="recv", on=False), 6), "b says a's camera is off (3 s without frames)")
        ok(wait(lambda: B.stops[1] >= 1, 2) and wait(lambda: B.pic(1).get("w") == 0, 2),
           f"and its view gets a stop record: the tile goes ({B.stops}, {B.pic(1)})")
        n1 = B.video("camera").get("opened", 0)
        time.sleep(2)
        ok(B.video("camera").get("opened", 0) == n1 and n1 > n0, "no camera frame after off")
        A.send({"op": "video", "track": "camera", "on": True, "source": "test:ff0000"})
        ok(wait(lambda: B.count(ev="video", track="camera", dir="recv", on=True) == 2, 8), "on again: b sees it again")
        ok(wait(lambda: near(B.pic(1).get("yuv"), RED) and B.video("camera").get("opened", 0) > n1 + 15, 8),
           "and its viewer decodes red again")
    finally:
        A.stop()
        B.stop()
    ok(A.ev[-1][1].get("ev") == "ended" and A.p.returncode == 0 and B.p.returncode == 0, "both end normally")

    print("4. reconnect")
    A, B = pair(tmp, rejoin=True, view=True)
    try:
        ok(wait(lambda: A.has(ev="guard") and B.has(ev="guard"), 30), "both guards passed")
        A.send({"op": "video", "track": "camera", "on": True, "source": "test:ff0000"})
        B.send({"op": "video", "track": "camera", "on": True, "source": "test:0000ff"})
        ok(wait(lambda: A.video("camera").get("opened", 0) > 30 and B.video("camera").get("opened", 0) > 30, 15), "video flows")
        before_a, before_b = A.video("camera"), B.video("camera")
        A.send({"op": "test_block", "ms": 4000})
        B.send({"op": "test_block", "ms": 4000})
        ok(wait(lambda: A.has(ev="state", s="disconnected") and B.has(ev="state", s="disconnected"), 10), "both see the path break")
        B.send({"op": "restart"})
        A.send({"op": "restart"})
        ok(wait(lambda: A.count(ev="state", s="connected") >= 2 and B.count(ev="state", s="connected") >= 2, 30), "new leg connected")
        ok(wait(lambda: A.video("camera").get("opened", 0) > before_a.get("opened", 0) + 40
                and B.video("camera").get("opened", 0) > before_b.get("opened", 0) + 40, 20), "video back both ways")
        time.sleep(1)
        aa, bb = A.video("camera"), B.video("camera")
        print(f"  a before {before_a}\n  a after  {aa}\n  b after  {bb}")
        ok(aa.get("rx_keyframes", 0) > before_a.get("rx_keyframes", 0) and bb.get("rx_keyframes", 0) > before_b.get("rx_keyframes", 0),
           "a key frame on the new leg, both ways")
        ok(aa.get("ctr", 0) > before_a.get("ctr", 0) and bb.get("ctr", 0) > before_b.get("ctr", 0)
           and aa.get("sent", 0) > before_a.get("sent", 0), "the frame counters went on (never restarted under the same key)")
        ok(all((x.get("drops") or {}).get(k, 1) == 0 for x in (aa, bb) for k in ("replay", "bad", "old")),
           "nothing refused as replayed or bad: no counter used twice")
        ok(wait(lambda: near(A.pic(1).get("yuv"), BLUE) and near(B.pic(1).get("yuv"), RED), 5)
           and A.pic(1).get("frames", 0) > 40, f"the viewers' colours are right after the reconnect ({A.pic(1)}, {B.pic(1)})")
        ok(A.stats().get("dropped") == 0 and A.stats().get("opened", 0) > 300, "the voice came back too")
    finally:
        A.stop()
        B.stop()

    print("5. one side without video")
    A, B = pair(tmp, video_b=False)
    try:
        ok(wait(lambda: A.has(ev="guard") and B.has(ev="guard"), 30), "both guards passed (voice)")
        A.send({"op": "video", "track": "camera", "on": True, "source": "test:ff0000"})
        B.send({"op": "video", "track": "camera", "on": True, "source": "test:0000ff"})
        time.sleep(4)
        ok(B.has(ev="video_error", track="camera", why="source"), "b (no video): the video op says video_error, the call goes on")
        ok(A.video("camera").get("sent") == 0 and A.video("camera").get("rx_frames") == 0,
           "a's camera sends nothing on an inactive m-line, and receives nothing")
        ok("video" not in B.stats(), "b's stats are today's (no video section)")
        sa, sb = A.stats(), B.stats()
        ok(sa.get("opened", 0) > 150 and sb.get("opened", 0) > 150 and sa.get("dropped") == 0 and sb.get("dropped") == 0,
           "voice both ways, nothing dropped")
    finally:
        A.stop()
        B.stop()
    ok(A.p.returncode == 0 and B.p.returncode == 0, "both end normally")

    print("6. sources")
    src_r, src_w = os.pipe()
    A, B = pair(tmp, fds_a=(src_r,), view=True)
    os.close(src_r)
    stop = threading.Event()

    def writer():
        y, u, v = (round(x) for x in yuv(YELLOW))
        frame = struct.pack("<II", 320, 180) + bytes([y]) * (320 * 180) + bytes([u]) * (160 * 90) + bytes([v]) * (160 * 90)
        try:
            while not stop.is_set():
                os.write(src_w, frame)
                time.sleep(1 / 15)
        except OSError:
            pass
    try:
        ok(wait(lambda: A.has(ev="guard") and B.has(ev="guard"), 30), "both guards passed")
        threading.Thread(target=writer, daemon=True).start()
        A.send({"op": "video", "track": "camera", "on": True, "source": f"fd:{src_r}"})
        ok(wait(lambda: near(B.pic(1).get("yuv"), YELLOW) and B.pic(1).get("w") == 640 and B.video("camera").get("opened", 0) > 20, 15),
           f"raw I420 320x180 from an fd: b's viewer decodes yellow at 640x360 ({B.pic(1)})")
        A.send({"op": "video", "track": "screen", "on": True, "source": "nothing:1"})
        A.send({"op": "video", "track": "screen", "on": True, "source": "fd:1"})
        ok(wait(lambda: A.count(ev="video_error", track="screen", why="source") >= 2, 5), "an unknown source and fd 1: video_error source")
        r2, w2 = os.pipe()
        os.write(w2, struct.pack("<II", 3, 3))
        A2, B2 = pair(tmp, fds_a=(r2,))
        os.close(r2)
        ok(wait(lambda: A2.has(ev="guard") and B2.has(ev="guard"), 30), "(a second call) guards passed")
        A2.send({"op": "video", "track": "camera", "on": True, "source": f"fd:{r2}"})
        ok(wait(lambda: A2.has(ev="video_error", track="camera", why="source"), 5), "a 3x3 frame (odd size): video_error source")
        wait(lambda: A2.stats().get("opened", 0) > 50, 15)   # (50 frames take 1 s of audio; a busy machine takes longer to report them)
        ok(A2.p.poll() is None and A2.stats().get("dropped") == 0 and A2.stats().get("opened", 0) > 50, "the voice goes on")
        A2.stop()
        B2.stop()
        os.close(w2)
        ok(A.p.poll() is None and B.p.poll() is None, "the first call too")
    finally:
        stop.set()
        A.stop()
        B.stop()
        os.close(src_w)
    print("FAILED: %d" % fails if fails else "all passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
