#!/usr/bin/env python3
"""OSYR — video in private calls, the OSYR side's rules (docs/VIDEO-CALLS-PLAN.md 7, 8.3; videocli.py).

Usage: tests/callvideo_cases.py     prints the cases that fail; exit code 1 if any.

No server, no helper: a Session with a stand-in media peer. Checks: from the assistant (no terminal) camera on and
share are USER_ONLY with how the person does it, off and stop pass without a question; the session turns ON only with
the token of the person's yes and only when video is possible; OFF is free; status and the state file carry counts
only (no title, no picture); the look/screenshot refusal while a call shows video (onscreen reason "video"); the shell
guard refuses the call's media programs; the call window shows the notices and the c/s keys in 7 languages; traces
carry codes only; media.py's view pipe passes the helper's VP8 records on whole, stops at bad framing, and asks for a
key frame (once, rate-limited) when a viewer starts or says need_key; the video window closes when the other side sends
nothing; a person's stop is traced as that stop only; a whole-screen share blacked out for a private window is told
(notice, band, call window, trace) and the red band gates a share (13 Dec 2026).
"""
import contextlib
import io
import json
import os
import sys
import tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmpclean  # noqa: E402,F401

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-callvideo-"))
RUN = os.path.join(HOME, "run")
os.makedirs(RUN, mode=0o700)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_DATA_HOME=os.path.join(HOME, ".local/share"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local/state"), XDG_RUNTIME_DIR=RUN, LANG="en_US.UTF-8")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr.call import private as pv, privatecli as pc, videocli as vc, store  # noqa: E402
from osyr.passwords import onscreen  # noqa: E402
from osyr import shellguard  # noqa: E402

FAILED, TOTAL = [], 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print("FAIL", name, detail)


class Args:
    def __init__(self, words):
        self.words, self.json, self.confirm = words, True, None


class FakePeer:      # the media side: records what the session asked
    def __init__(self, ok=True):
        self.video_ok, self.calls, self.ok = ok, [], True

    def video(self, op, on, target=None):
        self.calls.append((op, on, target))
        return {"ok": self.ok} if self.ok else {"ok": False, "code": "CAMERA_NO_INDICATOR"}


def session(possible=True):
    s = pv.Session("a", os.urandom(32), cap="0" * 32, helper=None, run=store.run_dir(), notice=lambda *a: None)
    s.peer = FakePeer(possible)
    s.state = "active"
    return s


def main():
    # 1. the commands from the assistant (no terminal; --json as the osyr tool runs them)
    for words in (["camera", "on"], ["share"], ["share", "screen"], ["share", "window"]):
        r = (vc.camera_cmd if words[0] == "camera" else vc.share_cmd)(Args(words))
        check(f"assistant: osyr call {' '.join(words)} is USER_ONLY", not r.ok and r.code == "USER_ONLY", r.code)
        check(f"assistant: {' '.join(words)} says how the person does it", "call window" in (r.hint or "") and "cannot" in (r.hint or ""))
    r = vc.camera_cmd(Args(["camera", "off"]))
    check("camera off without a call: CALL_NO_CALL (no question)", not r.ok and r.code == "CALL_NO_CALL")
    r = vc.share_cmd(Args(["share", "stop"]))
    check("share stop without a call: CALL_NO_CALL", not r.ok and r.code == "CALL_NO_CALL")
    check("usage", vc.camera_cmd(Args(["camera", "maybe"])).code == "USAGE")

    # 2. the session: ON needs the person's token; OFF is free; counts only
    s = session()
    pid = os.getpid()
    r = s.handle("camera", on=True)
    check("session: camera on without a token refused", not r["ok"] and r["code"] == "CALL_VIDEO_NO_YES" and not s.peer.calls)
    r = s.handle("camera", on=True, token="0" * 16)
    check("session: a wrong token refused", not r["ok"] and r["code"] == "CALL_VIDEO_NO_YES")
    r = s.handle("camera", on=True, token=pv.video_token("share", pid))
    check("session: the share's token does not turn the camera on", not r["ok"])
    r = s.handle("camera", on=True, token=pv.video_token("camera", pid))
    check("session: the person's token turns it on", r["ok"] and s.video["cam"] and s.peer.calls[-1] == ("camera", True, None))
    st = store.read_private()
    check("state file: the camera counts", st["call"]["video"]["cam"] is True and st["call"]["video"]["possible"] is True)
    tok = pv.video_token("camera", pid)
    s.handle("camera", on=False)
    r1, r2 = s.handle("camera", on=True, token=tok), s.handle("camera", on=True, token=tok)
    check("session: a token works once", r1["ok"] and not r2["ok"] and r2["code"] == "CALL_VIDEO_NO_YES", (r1, r2))
    r = s.handle("camera", on=False)
    check("session: off is free", r["ok"] and not s.video["cam"])
    r = s.handle("share", on=True, target="window:12", token=pv.video_token("share", pid))
    check("session: a window share", r["ok"] and s.video["share"] and s.peer.calls[-1] == ("share", True, "window:12"))
    r = s.handle("share", on=True, target="anything", token=pv.video_token("share", pid))
    check("session: a share target that is not a window or the screen: cancelled", not r["ok"] and r["code"] == "SHARE_CANCELLED")
    r = s.handle("share", on=False)
    check("session: stop is free", r["ok"] and not s.video["share"])
    s.on_video("peer", {"cam": True, "share": False})
    r = s.handle("video")
    check("session: video status in counts", r["data"]["video"] == {"cam": False, "share": False, "peer_cam": True,
                                                                     "peer_share": False, "tiles": 0, "possible": True}, r)
    status = s.handle("status")["data"]["call"]
    check("status carries the counts, no title or picture", status["video"]["peer_cam"] is True and
          not any(k in json.dumps(status) for k in ("title", "app_id", "width", "png")))
    s2 = session(possible=False)
    r = s2.handle("camera", on=True, token=pv.video_token("camera", pid))
    check("session: no video possible -> VIDEO_UNAVAILABLE", not r["ok"] and r["code"] == "VIDEO_UNAVAILABLE")
    s3 = session()
    s3.peer.ok = False
    r = s3.handle("camera", on=True, token=pv.video_token("camera", pid))
    check("session: no indicator -> CAMERA_NO_INDICATOR, camera stays off", not r["ok"] and r["code"] == "CAMERA_NO_INDICATOR" and not s3.video["cam"])
    s3.peer.ok = True
    s3.handle("camera", on=True, token=pv.video_token("camera", pid))
    s3.on_video("off", {"track": "camera", "why": "VIDEO_NOT_PRIVATE"})
    check("session: the helper turning a track off is seen", not s3.video["cam"])
    check("session: ... and stopped everywhere (the capture, the other side told)", s3.peer.calls[-1] == ("camera", False, None), s3.peer.calls)

    # 3. look / screenshot refuse while video shows (state file of a live call)
    s.on_video("peer", {"cam": True, "share": False})
    check("onscreen: a call showing video -> reason video", onscreen.call_video() and onscreen.reason() == "video")
    s.on_video("peer", {"cam": False, "share": False})
    check("onscreen: voice only -> no video reason", not onscreen.call_video())
    s.handle("camera", on=True, token=pv.video_token("camera", pid))
    check("onscreen: own camera on -> refuse too", onscreen.call_video())
    s.state = "ended"
    s.write_state()
    check("onscreen: an ended call does not block", not onscreen.call_video())
    from osyr import ui
    s.state = "active"
    s.write_state()
    r = ui.screenshot(None)
    check("osyr ui screenshot refuses while video shows", not r.ok and r.code == "UI_CALL_VIDEO", r.code)
    from osyr import look

    class LA:
        question, file = "what is on the screen", None
    r = look.look(LA())
    check("look refuses while video shows", not r.ok and r.code == "LOOK_CALL_VIDEO", r.code)

    # 4. the shell guard
    for cmd in ("osyr-call-capture --camera /dev/video0", "osyr-call-view", "osyr-call-rtc"):
        c = shellguard.classify(cmd, HOME, HOME)
        check(f"shell guard refuses {cmd.split()[0]}", c["class"] == shellguard.BLOCK and c.get("code") == "USER_ONLY", c)

    # 5. the call window: notices and keys, 7 languages
    for lang in ("es", "en", "fr", "ca", "de", "it", "pt"):
        text = pc.render({"call": {"state": "active", "video": {"cam": True, "share": True, "peer_cam": True, "peer_share": True, "possible": True}}}, lang)
        check(f"window {lang}: four notices and the c/s keys", text.count("\n") > 8 and "c +" in text and "w +" in text, text)
    text = pc.render({"call": {"state": "active", "video": {"possible": False}}}, "en")
    check("window: no c/s keys when video is not possible", "c +" not in text)

    # 6. media.py: the helper's VP8 records to the viewer; key frames asked for when it starts and when it asks
    from osyr.call import media
    import struct
    import time
    got, script = os.path.join(HOME, "viewer.bin"), os.path.join(HOME, "viewer.py")
    with open(script, "w") as f:
        f.write("import sys, json\nout = open(sys.argv[1], 'ab', buffering=0)\n"
                "for i in range(3):\n    print(json.dumps({'ev': 'need_key', 'track': 2}), flush=True)\n"
                "print('not json', flush=True)\nprint(json.dumps({'ev': 'need_key', 'track': 7}), flush=True)\n"
                "import os\nwhile True:\n    b = os.read(0, 4096)\n    if not b:\n        break\n    out.write(b)\n")
    m = media.VideoMedia(viewer=[sys.executable, script, got])
    asks = []
    m.ask_key = asks.append
    recs = [b"\x01" + struct.pack("<I", 4) + b"\x00abc", b"\x02" + struct.pack("<I", 3) + b"\x01xy",
            b"\x02" + struct.pack("<I", 0)]
    os.write(m.view_w, recs[0])
    time.sleep(0.8)
    os.write(m.view_w, recs[1] + recs[2])
    time.sleep(0.5)
    check("media: a new viewer gets a key frame asked for the track that is receiving", asks[:1] == ["camera"], asks)
    check("media: the viewer's need_key asks once (rate-limited), bad lines ignored", asks.count("screen") == 1 and len(asks) == 2, asks)
    os.write(m.view_w, b"\x03" + struct.pack("<I", 1) + b"z" + recs[0])
    time.sleep(0.5)
    check("media: bad framing (track 3) ends the view loop and closes the viewer", not m.viewer_open())
    with open(got, "rb") as f:
        data = f.read()
    check("media: whole records passed on as written, the stop record too, nothing after bad framing",
          data == b"".join(recs), data)
    asks.clear()
    m2 = media.VideoMedia(viewer=[sys.executable, script, got])
    m2.ask_key = asks.append
    os.write(m2.view_w, b"\x01" + struct.pack("<I", (4 << 20) + 1))
    time.sleep(0.3)
    check("media: a length above 4 MiB is bad framing (no viewer started)", m2.viewer is None and not asks, asks)
    m.close()
    m2.close()

    # 6b. the viewer closes once the other side sends nothing (no empty video window left open; 13 Dec 2026)
    m3 = media.VideoMedia(viewer=[sys.executable, script, got])
    m3.ask_key = lambda t: None
    os.write(m3.view_w, recs[0] + recs[1])
    time.sleep(0.8)
    opened = m3.viewer_open()
    os.write(m3.view_w, b"\x01" + struct.pack("<I", 0))
    time.sleep(0.3)
    check("media: one track stopped, the other still coming: the window stays", opened and m3.viewer_open())
    os.write(m3.view_w, b"\x02" + struct.pack("<I", 0))
    time.sleep(0.5)
    check("media: both tracks stopped: the video window is closed", not m3.viewer_open())
    os.write(m3.view_w, recs[0])
    time.sleep(0.8)
    check("media: ... and opens again with the next frame", m3.viewer_open())
    m3.close()

    # 6c. the capture's {"ev":"private_window"} reaches the session (media.py reads the capture's stderr)
    cap = os.path.join(HOME, "cap.py")
    with open(cap, "w") as f:
        f.write(f"#!{sys.executable}\nimport sys, time, json\nsys.stdin.readline(); sys.stdin.readline()\n"
                "sys.stderr.write('junk\\n' + json.dumps({'ev': 'private_window', 'on': True}) + '\\n'); sys.stderr.flush()\n"
                "time.sleep(0.3)\nsys.stderr.write(json.dumps({'ev': 'private_window', 'on': False}) + '\\n'); sys.stderr.flush()\n"
                "time.sleep(5)\n")
    seen = []
    os.chmod(cap, 0o755)
    m4 = media.VideoMedia(capture=cap, on_private=lambda t, on: seen.append((t, on)))
    err = m4.start("screen", "screen")
    time.sleep(1.0)
    check("media: a whole-screen share's private_window on/off reaches the session",
          err is None and seen == [("screen", True), ("screen", False)], (err, seen))
    m4.close()

    # 8. a person's own stop is traced as that stop only (the helper's "video off" during it is not a guard)
    log = os.path.join(HOME, ".local/state/osyr/tools.log")

    def codes():
        return [json.loads(x).get("code") for x in open(log)] if os.path.exists(log) else []

    class EchoPeer(FakePeer):     # the helper's {"ev":"video","on":false} arrives while the stop is being made
        def video(self, op, on, target=None):
            if not on:
                self.sess.on_event("video", {"track": "camera" if op == "camera" else "screen", "dir": "send", "on": False})
            return super().video(op, on, target)

    s5 = session()
    s5.peer = EchoPeer()
    s5.peer.sess = s5
    s5.handle("camera", on=True, token=pv.video_token("camera", pid))
    s5.handle("share", on=True, target="screen", token=pv.video_token("share", pid))
    before = len(codes())
    s5.handle("camera", on=False)
    s5.handle("share", on=False)
    new = codes()[before:]
    check("trace: camera off and share stop log only CAMERA_OFF and SHARE_STOPPED", new == ["CAMERA_OFF", "SHARE_STOPPED"], new)
    check("trace: ... and the helper is told once per stop", [c for c in s5.peer.calls if not c[1]] ==
          [("camera", False, None), ("share", False, None)], s5.peer.calls)
    s5.handle("camera", on=True, token=pv.video_token("camera", pid))
    before = len(codes())
    s5.on_event("video", {"track": "camera", "dir": "send", "on": False})
    check("trace: the helper turning a track off by itself is still VIDEO_NOT_PRIVATE",
          codes()[before:] == ["VIDEO_NOT_PRIVATE"] and not s5.video["cam"], codes()[before:])

    # 9. a whole-screen share blacked out for a private window: the person is told, the trace says so
    told = []
    s6 = session()
    s6.brief = lambda title, body, tag: told.append((title, body, tag))
    s6._share_private("screen", True)
    check("paused: nothing when nothing is shared", not told and not s6.share_paused)
    s6.handle("share", on=True, target="screen", token=pv.video_token("share", pid))
    before = len(codes())
    s6._share_private("camera", True)
    s6._share_private("screen", True)
    s6._share_private("screen", True)
    st = store.read_private()
    check("paused: one notice, in words", len(told) == 1 and told[0][0] == pv.words("n_share_paused") and told[0][2] == "osyr-call-share", told)
    check("paused: the state file says so (the band, the call window)", st["call"].get("share_paused") is True
          and st["call"].get("share_kind") == "screen", st["call"])
    from osyr import camera as cam_mod
    check("paused: the band says the call sees black", cam_mod.call_share_band() == pv.words("band_share_paused"), cam_mod.call_share_band())
    check("paused: the call window says it", pv.words("band_share_paused") in pc.render(st, "en"))
    s6._share_private("screen", False)
    check("resumed: told, and the band says what is shared", len(told) == 2 and told[1][0] == pv.words("n_share_resumed")
          and cam_mod.call_share_band() == pv.words("band_share_screen"), (told, cam_mod.call_share_band()))
    check("paused/resumed: traced as codes", codes()[before:] == ["SHARE_PAUSED_PRIVATE", "SHARE_RESUMED"], codes()[before:])
    s6.handle("share", on=False)
    check("band: empty when nothing is shared", cam_mod.call_share_band() == "" and "share_paused" not in store.read_private()["call"])
    for lang in ("es", "en", "fr", "ca", "de", "it", "pt"):
        w = pv.WORDS[lang]
        check(f"share words {lang}", all(w.get(k) for k in pv.SHARE_WORDS["en"]) and
              (lang == "en" or w["band_share_paused"] != pv.WORDS["en"]["band_share_paused"]))

    # 10. the red band gates a share: osyr-recbar's beat of the share's own generation (monotonic clock); without it
    # the share does not start, and it stops when the beat stops (SHARE_NO_BAND)
    from osyr import camera as cam_mod
    import threading
    kept = (pv.BAND_WAIT_S, pv.BAND_GRACE_S)
    beating = {"on": False}

    def recbar():            # what osyr-recbar does each round, faster: read the state, beat its generation
        while beating.get("run", True):
            if beating["on"]:
                b = cam_mod.call_band()
                if b["gen"]:
                    cam_mod.call_band_beat(b["gen"])
            time.sleep(0.1)
    rb = threading.Thread(target=recbar, daemon=True)
    rb.start()
    try:
        s7 = session()
        s7.brief = lambda *a: told.append(a)
        s7.share_kind = "window"
        pv.BAND_WAIT_S = 0.6
        check("band: no beat -> the share does not start", s7._gate("screen", "n") is False and not s7.video["share"])
        cam_mod.call_band_beat(f"{os.getpid()}.1")      # an older share's beat
        check("band: an older share's beat does not count", s7._gate("screen", "n") is False)
        n = len(told)
        beating["on"] = True
        check("band: its own beat -> the share starts, with a short notice of what is shared",
              s7._gate("screen", "n") is True and s7.video["share"] and told[n:][:1] and told[n][0] == pv.words("band_share_window"), told[n:])
        b = cam_mod.call_band()
        check("band: the band's words and generation; no do-not-disturb for a window share",
              b["text"] == pv.words("band_share_window") and b["gen"] == f"{os.getpid()}.{s7._share_gen}" and not b["dnd"], b)
        s7.share_kind = "screen"
        s7.write_state()
        check("band: a whole-screen share asks for do-not-disturb", cam_mod.call_band()["dnd"] is True)
        before = len(codes())
        pv.BAND_GRACE_S = 0.5
        time.sleep(1.3)
        check("band: beating -> the share goes on", s7.video["share"])
        beating["on"] = False
        end = time.monotonic() + 4
        while (s7.video["share"] or "SHARE_NO_BAND" not in codes()[before:]) and time.monotonic() < end:
            time.sleep(0.1)
        check("band: gone -> the share stops (SHARE_NO_BAND)", not s7.video["share"] and "SHARE_NO_BAND" in codes()[before:]
              and s7.peer.calls[-1] == ("share", False, None), codes()[before:])
        s7.handle("camera", on=True, token=pv.video_token("camera", pid))
        b = cam_mod.call_band()
        check("band: the camera on is on the band too (its lasting sign above fullscreen)",
              b["text"] == pv.words("win_cam_on") and b["gen"] is None and not b["dnd"], b)
        s7.handle("camera", on=False)
        check("band: nothing on, no band", cam_mod.call_band()["text"] == "")
    finally:
        beating["run"] = False
        pv.BAND_WAIT_S, pv.BAND_GRACE_S = kept

    # 11. the band above fullscreen windows (overlay mode) and mako's do-not-disturb, through stand-ins
    fake_bin = os.path.join(HOME, "bin")
    os.makedirs(fake_bin, exist_ok=True)
    cmdlog = os.path.join(HOME, "cmds.log")
    for prog in ("swaymsg", "makoctl"):
        with open(os.path.join(fake_bin, prog), "w") as f:
            f.write(f'#!/bin/sh\necho "{prog} $*" >> {cmdlog}\n')
        os.chmod(os.path.join(fake_bin, prog), 0o755)
    old_path = os.environ["PATH"]
    os.environ["PATH"] = fake_bin + ":" + old_path
    try:
        from osyr import screen as scr
        scr.bar(True, overlay=True)
        scr.bar(True)
        scr.bar(False)
        cam_mod.DND["on"] = None
        cam_mod.call_dnd(False)          # (a new osyr-recbar: removes a mode a crash may have left)
        cam_mod.call_dnd(True)
        cam_mod.call_dnd(True)
        cam_mod.call_dnd(False)
        got = open(cmdlog).read().splitlines()
        check("band: overlay while a call's part shows, dock otherwise, invisible when nothing",
              got[:3] == ["swaymsg bar osyr-rec mode overlay", "swaymsg bar osyr-rec mode dock",
                          "swaymsg bar osyr-rec mode invisible"], got)
        check("do-not-disturb: removed at start, set once, removed after",
              got[3:] == ["makoctl mode -r call-share", "makoctl mode -a call-share", "makoctl mode -r call-share"], got)
        mako = open(os.path.join(ROOT, "board/osyr/rootfs-overlay/etc/xdg/mako/config")).read()
        check("mako: the call-share mode hides others' notices, not OSYR's overlay ones",
              "[mode=call-share]\ninvisible=1" in mako and '[mode=call-share app-name="OSYR camera"]\ninvisible=0' in mako)
    finally:
        os.environ["PATH"] = old_path

    # 12. a capture refused at the gate leaves no pipe open; the capture stops even when the helper cannot be told
    made = []
    real_popen = media.subprocess.Popen

    class Rec(real_popen):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            made.append(self)
    media.subprocess.Popen = Rec
    try:
        m5 = media.VideoMedia(capture=cap, gate=lambda track, nonce: False)
        err = m5.start("screen", "screen")
    finally:
        media.subprocess.Popen = real_popen
    check("media: refused at the gate -> SHARE_NO_BAND, the capture's pipes closed",
          err == "SHARE_NO_BAND" and made and made[-1].stdout.closed and made[-1].stderr.closed, err)
    check("media: the screen share's capture is told where the password markers are",
          "--private-markers" in made[-1].args and made[-1].args[made[-1].args.index("--private-markers") + 1].endswith("osyr/passwords"),
          made[-1].args)
    m5.close()
    from osyr.call import rtc

    class Broken:
        def send(self, msg):
            raise OSError("helper gone")
    stopped = []
    pr = object.__new__(rtc.Peer)
    pr.helper, pr.want_video, pr.peer_v = Broken(), False, False
    pr.media = type("M", (), {"stop": lambda self, t: stopped.append(t)})()
    pr._shows = {"camera": False, "screen": True}
    try:
        pr.video("share", False)
    except OSError:
        pass
    check("rtc: the capture stops even when the helper cannot be told", stopped == ["screen"], stopped)

    class RaisingPeer(FakePeer):
        def video(self, op, on, target=None):
            if not on:
                raise OSError("helper gone")
            return super().video(op, on, target)
    s8 = session()
    s8.peer = RaisingPeer()
    stopped.clear()
    s8.peer.media = type("M", (), {"stop": lambda self, t: stopped.append(t)})()
    s8.handle("share", on=True, target="screen", token=pv.video_token("share", pid))
    s8.on_video("off", {"track": "screen", "why": "SHARE_NO_BAND"})
    check("session: band lost and the helper broken -> the capture still stops", stopped == ["screen"] and not s8.video["share"], stopped)

    # 7. traces: codes only
    log = os.path.join(HOME, ".local/state/osyr/tools.log")
    lines = [json.loads(x) for x in open(log)] if os.path.exists(log) else []
    vid = [x for x in lines if x.get("tool") in ("call video", "call private")]
    check("traces written", any(x.get("code") == "USER_ONLY" for x in vid) and any(x.get("code") == "CAMERA_ON" for x in vid), len(vid))
    check("traces carry no title or target", not any("window:12" in json.dumps(x) for x in vid))


if __name__ == "__main__":
    with contextlib.redirect_stderr(io.StringIO()):
        main()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    sys.exit(1 if FAILED else 0)
