#!/usr/bin/env python3
"""OSYR — the camera (osyr/camera.py and the bar's ● CAM): with a pretend /dev and /sys, a stand-in for ffmpeg,
one for busctl (the notices) and stand-in bars: one that draws with the bar's own code, one that never answers,
one that is gone. No camera is opened.

Usage: tests/camera_cases.py     prints the cases that fail; exit code 1 if any.
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import time
import types

T = os.path.realpath(tempfile.mkdtemp(prefix="osyr-camera-"))
HOME, RUN, DEV, SYS = (os.path.join(T, d) for d in ("home", "run", "dev", "sys"))
for d in (HOME, DEV):
    os.makedirs(d)
os.makedirs(RUN, mode=0o700)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=RUN, XDG_STATE_HOME=os.path.join(HOME, ".local", "state"),
                  OSYR_DEV=DEV, OSYR_SYSFS=SYS, LANG="en_US.UTF-8")
os.environ.pop("WAYLAND_DISPLAY", None)
NOTICES = os.path.join(T, "busctl.log")
BIN = os.path.join(T, "bin")
os.makedirs(BIN)
with open(os.path.join(BIN, "busctl"), "w") as f:   # the notices: recorded, and an id given back as busctl does
    f.write(f'#!/bin/sh\necho "$*" >> {NOTICES}\necho "u 7"\n')
os.chmod(os.path.join(BIN, "busctl"), 0o755)
os.environ["PATH"] = BIN + ":" + os.environ.get("PATH", "")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import camera, cli  # noqa: E402

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def node(n, name, index):
    d = os.path.join(SYS, "class", "video4linux", f"video{n}")
    os.makedirs(d, exist_ok=True)
    for k, v in (("name", name), ("index", str(index))):
        with open(os.path.join(d, k), "w") as f:
            f.write(v + "\n")
    open(os.path.join(DEV, f"video{n}"), "w").close()


def script(name, body):
    p = os.path.join(T, name)
    with open(p, "w") as f:
        f.write(f"#!{sys.executable}\n{body}")
    os.chmod(p, 0o755)
    return p


def args(**kw):
    return types.SimpleNamespace(json=True, confirm=None, device=None, **kw)


def tools_log():
    try:
        with open(os.path.join(HOME, ".local", "state", "osyr", "tools.log")) as f:
            return [json.loads(line) for line in f]
    except OSError:
        return []


def main():
    # --- The cameras, from sysfs, never by opening them --------------------------------------
    check("none", camera.cameras() == [], camera.cameras())
    r = camera.status(args())
    check("status-none", r.ok and r.data["cameras"] == [], r.as_dict())
    node(0, "HP TrueVision HD Camera: HP Tru", 0)
    node(1, "HP TrueVision HD Camera: HP Tru", 1)      # (UVC's metadata node)
    node(2, "Integrated IR Camera", 0)
    cams = camera.cameras()
    check("cameras", [(c["device"], c["infrared"]) for c in cams] == [("video0", False), ("video2", True)], cams)
    check("choose-default-not-ir", camera.choose(cams, None)["device"] == "video0")
    check("choose-by-name", camera.choose(cams, "integrated ir camera")["device"] == "video2")
    check("choose-unknown", camera.choose(cams, "video9") is None)
    check("parser", cli.validate(["camera", "photo"]) is None and cli.validate(["camera", "status"]) is None
          and cli.validate(["camera", "record"]) is not None)

    # --- Never without the indicator ------------------------------------------------------------
    r = camera.photo(args())
    check("no-screen", r.code == "CAMERA_NO_INDICATOR", r.as_dict())
    os.environ["WAYLAND_DISPLAY"] = "wayland-test"
    r = camera.photo(args())
    check("no-bar", r.code == "CAMERA_NO_INDICATOR", r.as_dict())
    # A bar that is gone (its pid file left behind)
    gone = subprocess.Popen([sys.executable, script("osyr-status", "pass\n")])
    gone.wait()
    with open(os.path.join(RUN, "osyr-status.pid"), "w") as f:
        f.write(str(gone.pid))
    check("dead-bar", camera.photo(args()).code == "CAMERA_NO_INDICATOR")
    # A bar that is there but never draws the mark: no photo, nothing opened, nothing left behind
    os.environ["OSYR_CAMERA_FFMPEG"] = script("ffmpeg-never", f"open({os.path.join(T, 'ffmpeg-ran')!r}, 'w')\n")
    deaf = start_bar("import signal, time\nsignal.signal(signal.SIGUSR1, signal.SIG_IGN)\ntime.sleep(120)\n")
    try:
        t = camera.photo(args()).confirm
        camera.SHOWN_WAIT = 0.8
        r = camera.photo(types.SimpleNamespace(json=True, confirm=t, device=None))
        check("deaf-bar-no-photo", r.code == "CAMERA_NO_INDICATOR" and not os.path.exists(os.path.join(T, "ffmpeg-ran"))
              and not os.path.exists(camera.state_path()), r.as_dict())
        log = [e for e in tools_log() if e["tool"] == "camera capture"]
        check("deaf-bar-traced", log and log[-1]["code"] == "CAMERA_NO_INDICATOR", log)
    finally:
        deaf.kill()
        deaf.wait()
    camera.SHOWN_WAIT = 3.0
    # The bar as it is: on SIGUSR1 it draws with the bar's own functions (bar_text, then show: the notice and the
    # acknowledgement), as osyr-status does after printing its line
    bar = start_bar(f"""import os, signal, sys, time
sys.path.insert(0, {LIB!r})
from osyr import camera
def draw(*_):
    camera.show(camera.bar_text(len(camera.holders())))
signal.signal(signal.SIGUSR1, draw)
while True:
    time.sleep(1)
""")
    try:
        photos(bar)
        bar_texts()
    finally:
        bar.kill()
        bar.wait()
    watch()


LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")


def start_bar(body):
    bar = subprocess.Popen([sys.executable, script("osyr-status", body)])
    with open(os.path.join(RUN, "osyr-status.pid"), "w") as f:
        f.write(str(bar.pid))
    # ready once it handles or ignores SIGUSR1 (/proc: SigCgt, SigIgn); before that the signal a photo sends
    # would end it. A fixed half second was too short on a busy machine (up to 10 s waited for here)
    end = time.monotonic() + 10
    while time.monotonic() < end and bar.poll() is None:
        try:
            with open(f"/proc/{bar.pid}/status") as f:
                masks = {k: int(v, 16) for k, v in (l.split(":") for l in f if l.startswith(("SigCgt", "SigIgn")))}
        except (OSError, ValueError):
            masks = {}
        if any(m & (1 << (signal.SIGUSR1 - 1)) for m in masks.values()):
            break
        time.sleep(0.05)
    return bar


def notices():
    try:
        with open(NOTICES) as f:
            return f.read().splitlines()
    except OSError:
        return []


def photos(bar):
    seen = os.path.join(T, "ffmpeg-saw.json")
    ok_ffmpeg = script("ffmpeg-ok", f"""import json, os, sys
sys.path.insert(0, {LIB!r})
from osyr import camera
try:
    shown = open(camera.ack_path()).read()
except OSError:
    shown = ""
notes = open({NOTICES!r}).read() if os.path.exists({NOTICES!r}) else ""
with open({seen!r}, "w") as f:
    json.dump({{"bar": camera.bar_text(1), "shown": shown, "nonce": (camera.photo_state() or {{}}).get("nonce"),
               "notice": "OSYR camera" in notes and "Notify" in notes, "args": sys.argv[1:]}}, f)
from PIL import Image
Image.new("RGB", (1280, 720), (90, 120, 150)).save(sys.argv[-1], "JPEG")
""")
    os.environ["OSYR_CAMERA_FFMPEG"] = ok_ffmpeg
    r = camera.photo(args())
    check("asks-first", r.code == "CONFIRM_REQUIRED" and r.confirm and "Pictures/Camera" in r.hint
          and not os.path.exists(seen), r.as_dict())
    first = r.confirm
    r = camera.photo(types.SimpleNamespace(json=True, confirm="0" * 16, device=None))
    check("wrong-ticket-asks-again", r.code == "CONFIRM_REQUIRED" and not os.path.exists(seen), r.as_dict())
    r2 = camera.photo(types.SimpleNamespace(json=True, confirm=first, device=None))
    check("old-ticket-used-up", r2.code == "CONFIRM_REQUIRED", r2.as_dict())
    r = camera.photo(types.SimpleNamespace(json=True, confirm=r2.confirm, device=None))
    check("photo", r.ok and r.data["path"].startswith("~/Pictures/Camera/IMG_") and r.data.get("width") == 1280,
          r.as_dict())
    try:
        with open(seen) as f:
            saw = json.load(f)
    except (OSError, ValueError):
        saw = {}
    check("bar-shows-it-while-taken", saw.get("bar") == "● CAM photo", saw)
    check("opened-after-the-bar-said-so", saw.get("shown") and saw.get("shown") == saw.get("nonce"), saw)
    check("notice-above-fullscreen", saw.get("notice") is True, notices())
    # the notice is closed by the bar after the photo, at its own pace: waited for, up to 10 s
    end = time.monotonic() + 10
    while time.monotonic() < end and not any("CloseNotification" in n for n in notices()):
        time.sleep(0.1)
    check("notice-closed-after", any("CloseNotification" in n for n in notices()), notices())
    check("ffmpeg-v4l2", saw.get("args", [])[:1] == ["-hide_banner"] and os.path.join(DEV, "video0") in saw.get("args", []),
          saw)
    check("state-gone", not os.path.exists(camera.state_path()) and not os.path.exists(camera.ack_path())
          and camera.bar_text(0) == "")
    files = os.listdir(os.path.join(HOME, "Pictures", "Camera"))
    check("one-file-no-temp", len(files) == 1 and files[0].endswith(".jpg"), files)
    log = [e for e in tools_log() if e["tool"] == "camera capture"]
    check("trace", log and log[-1]["event"] == "ok" and log[-1]["detail"].startswith("1280x720")
          and "IMG_" not in json.dumps(log) and "Pictures" not in json.dumps(log), log)
    # A camera another program has: told, nothing saved
    os.environ["OSYR_CAMERA_FFMPEG"] = script("ffmpeg-busy", "import sys\nprint('/dev/video0: Device or resource busy', "
                                                             "file=sys.stderr)\nsys.exit(1)\n")
    t = camera.photo(args()).confirm
    r = camera.photo(types.SimpleNamespace(json=True, confirm=t, device=None))
    check("busy", r.code == "CAMERA_BUSY" and len(os.listdir(os.path.join(HOME, "Pictures", "Camera"))) == 1,
          r.as_dict())
    log = [e for e in tools_log() if e["tool"] == "camera capture"]
    check("trace-fail-no-path", log[-1]["event"] == "fail" and "/dev" not in log[-1].get("detail", ""), log[-1])


def bar_texts():
    check("bar-nothing", camera.bar_text(0) == "")
    check("bar-unknown-user", camera.bar_text(1) == "● CAM", camera.bar_text(1))
    with open(camera.state_path(), "w") as f:
        json.dump({"pid": os.getpid(), "what": "photo", "device": "video0", "nonce": "x"}, f)
    check("bar-photo-before-open", camera.bar_text(0) == "● CAM photo", camera.bar_text(0))
    check("bar-photo", camera.bar_text(1) == "● CAM photo", camera.bar_text(1))
    # Another open beyond the photo's own is always shown
    check("bar-photo-and-other", camera.bar_text(2) == "● CAM photo ● CAM", camera.bar_text(2))
    dead = subprocess.Popen(["true"])
    dead.wait()
    with open(camera.state_path(), "w") as f:
        json.dump({"pid": dead.pid, "what": "photo", "device": "video0", "nonce": "x"}, f)
    check("bar-stale-photo-state", camera.bar_text(1) == "● CAM", camera.bar_text(1))
    os.unlink(camera.state_path())


def watch():
    # The kernel's notice: every open of a camera node, whoever makes it
    try:
        w = camera.Watch()
    except OSError as e:
        check("watch-start", False, e)
        return
    events = []
    w.start(lambda: events.append(1))
    time.sleep(0.2)
    check("watch-all", w.watched() and not w.in_use())
    f = open(os.path.join(DEV, "video0"))
    time.sleep(0.3)
    check("watch-open", w.in_use() and w.opens() == 1 and events, (w.count, events))
    g = open(os.path.join(DEV, "video0"))
    f.close()
    time.sleep(0.3)
    check("watch-still-one", w.in_use() and w.opens() == 1, w.count)
    g.close()
    time.sleep(0.3)
    check("watch-closed", not w.in_use(), w.count)
    node(4, "USB Camera", 0)   # plugged in later
    time.sleep(0.3)
    h = open(os.path.join(DEV, "video4"))
    time.sleep(0.3)
    check("watch-plugged", w.in_use() and os.path.join(DEV, "video4") in w.count, w.count)
    check("holders", any(pid == os.getpid() for pid, _ in camera.holders()), camera.holders())
    h.close()
    time.sleep(0.3)
    check("watch-plugged-closed", not w.in_use(), w.count)


def call_notice():
    """A call's camera: a short notice in the system's language; a share alone is not "the camera is on" (laptop
    test of 13 Dec 2026: the English notice stayed the whole call over the video window and the check code)."""
    os.environ["LANG"] = "es_ES.UTF-8"
    camera.NOTICE["on"] = ""
    try:
        n = len(notices())
        camera.notice("● CAM call")
        new = notices()[n:]
        check("call-notice-spanish-brief", len(new) == 1 and "Cámara encendida" in new[0] and "llamada" in new[0]
              and new[0].rstrip().endswith(str(camera.CALL_NOTICE_MS)), new)
        n = len(notices())
        camera.notice("● CAM call ● SHARE")
        check("call-notice-share-adds-nothing", notices()[n:] == [], notices()[n:])
        camera.notice("● SHARE")
        new = notices()[n:]
        check("share-alone-not-a-camera", not any("Notify" in x for x in new) and any("CloseNotification" in x for x in new), new)
        n = len(notices())
        camera.notice("● CAM")
        new = notices()[n:]
        check("other-opener-notice-stays", len(new) == 1 and "Un programa" in new[0] and new[0].rstrip().endswith(" 0"), new)
        for lang in camera.NOTICE_WORDS:
            w = camera.notice_words(lang)
            check(f"notice-words-{lang}", len(w) == 4 and all(w) and (lang == "en" or w != camera.NOTICE_WORDS["en"]))
    finally:
        os.environ["LANG"] = "en_US.UTF-8"
        camera.notice("")


if __name__ == "__main__":
    main()
    call_notice()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} camera cases pass")
    sys.exit(1 if FAILED else 0)
