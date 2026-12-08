#!/usr/bin/env python3
"""OSYR — the camera (osyr/camera.py, osyr/browsermedia.py, the bar's ● CAM): with a pretend /dev and /sys, a
stand-in for ffmpeg and one for the question's window. No camera is opened.

Usage: tests/camera_cases.py     prints the cases that fail; exit code 1 if any.
"""
import json
import os
import subprocess
import sys
import tempfile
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
os.environ.pop("FALKEN_BROWSER_PROFILE", None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import browsermedia, camera, cli  # noqa: E402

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
    bar = subprocess.Popen([sys.executable, script("osyr-status", "import signal, time\nsignal.signal(signal.SIGUSR1, signal.SIG_IGN)\ntime.sleep(120)\n")])
    try:
        with open(os.path.join(RUN, "osyr-status.pid"), "w") as f:
            f.write(str(bar.pid))
        time.sleep(0.3)
        photos(bar)
        browser()
    finally:
        bar.kill()
        bar.wait()
    watch()


def photos(bar):
    seen = os.path.join(T, "ffmpeg-saw.json")
    ok_ffmpeg = script("ffmpeg-ok", f"""import json, os, sys
sys.path.insert(0, {os.path.dirname(camera.__file__)!r} + "/..")
from osyr import camera
with open({seen!r}, "w") as f:
    json.dump({{"bar": camera.bar_text(False), "args": sys.argv[1:]}}, f)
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
    check("ffmpeg-v4l2", saw.get("args", [])[:1] == ["-hide_banner"] and os.path.join(DEV, "video0") in saw.get("args", []),
          saw)
    check("state-gone", not os.path.exists(camera.state_path()) and camera.bar_text(False) == "")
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


def browser():
    d = camera.browser_dir()
    os.makedirs(d, mode=0o700, exist_ok=True)
    me = os.getpid()

    def capture(name, **kw):
        with open(os.path.join(d, name), "w") as f:
            json.dump(dict({"pid": me}, **kw), f)

    capture("capture-t1.json", site="meet.jit.si", camera="active", microphone="active")
    check("bar-call", camera.bar_text(True) == "● CAM+MIC meet.jit.si", camera.bar_text(True))
    capture("capture-t1.json", site="meet.jit.si", camera="muted", microphone="active")
    check("bar-paused", camera.bar_text(True) == "● MIC meet.jit.si", camera.bar_text(True))
    capture("capture-t1.json", site="meet.jit.si", camera="muted", microphone="muted")
    check("bar-both-paused", camera.bar_text(False) == "○ CAM+MIC meet.jit.si paused", camera.bar_text(False))
    capture("capture-t1.json", site="evil‮.example ● OK", camera="active", microphone="none")
    check("bar-odd-site", camera.bar_text(False) == "● CAM a site", camera.bar_text(False))
    dead = subprocess.Popen(["true"])
    dead.wait()
    capture("capture-t1.json", pid=dead.pid, site="meet.jit.si", camera="active", microphone="active")
    check("bar-dead-tab", camera.bar_text(False) == "", camera.bar_text(False))
    check("bar-unknown-user", camera.bar_text(True) == "● CAM", camera.bar_text(True))
    os.unlink(os.path.join(d, "capture-t1.json"))

    # --- The browser's question, per site -------------------------------------------------------
    O = browsermedia.origin_of
    check("origins", (O("https://meet.jit.si/Room#x"), O("https://Meet.Google.com:443/abc"), O("https://a.example:8443/"),
                      O("http://localhost:8080/"), O("http://meet.jit.si/"), O("file:///etc/passwd"), O("javascript:x"))
          == ("https://meet.jit.si", "https://meet.google.com", "https://a.example:8443", "http://localhost:8080",
              None, None, None))
    answers = os.path.join(T, "answer")
    term = script("fake-term", f"""import sys
with open({answers!r}) as f:
    a = f.read()
with open(sys.argv[-1], "w") as f:
    f.write(a)
with open({answers!r} + ".asked", "a") as f:
    f.write(" ".join(sys.argv[-3:-1]) + "\\n")
""")
    os.environ["OSYR_ASK_TERMINAL"] = term

    def answer(a):
        with open(answers, "w") as f:
            f.write(a)

    def asked():
        try:
            with open(answers + ".asked") as f:
                return f.read().split("\n")[:-1]
        except OSError:
            return []

    D = browsermedia.decide
    check("devices-not-asked", D("devices", "https://meet.jit.si/r") == (1, "NOT_ALLOWED") and asked() == [])
    check("not-https", D("camera", "http://meet.jit.si/") == (1, "NOT_HTTPS") and asked() == [])
    check("bad-request", D("camera,screen", "https://meet.jit.si/") == (1, "BAD_REQUEST"))
    answer("once")
    check("once", D("camera,microphone", "https://meet.jit.si/r") == (0, "ONCE")
          and asked() == ["meet.jit.si camera,microphone"], asked())
    check("once-not-saved", browsermedia.load()["sites"] == {})
    answer("no")
    check("no", D("camera", "https://meet.jit.si/r") == (1, "NO"))
    answer("garbage")
    check("odd-answer-is-no", D("camera", "https://meet.jit.si/r") == (1, "NO"))
    answer("always")
    check("always", D("camera,microphone", "https://meet.jit.si/r") == (0, "ALWAYS"))
    n = len(asked())
    check("saved-allow", D("microphone", "https://meet.jit.si/other") == (0, "SAVED_ALLOW") and len(asked()) == n)
    check("devices-of-allowed", D("devices", "https://meet.jit.si/") == (0, "SAVED_ALLOW"))
    check("other-site-asked", D("camera", "https://meet.jit.si.evil.example/") == (0, "ALWAYS") and len(asked()) == n + 1)
    answer("never")
    check("never", D("camera", "https://ads.example/") == (1, "NEVER"))
    answer("always")
    check("saved-deny", D("camera,microphone", "https://ads.example/") == (1, "SAVED_DENY") and len(asked()) == n + 2)
    st = os.stat(browsermedia.store_path())
    check("store-private", st.st_mode & 0o077 == 0 and browsermedia.load()["sites"]["https://ads.example"]["camera"]
          == "deny")
    # The profile the browser gives cog (whose XDG_DATA_HOME is the sites' storage) wins
    os.environ["FALKEN_BROWSER_PROFILE"] = os.path.join(T, "profile")
    check("profile-env", browsermedia.store_path() == os.path.join(T, "profile", "media.json"))
    del os.environ["FALKEN_BROWSER_PROFILE"]
    # Without the bar, nothing, not even a site allowed before
    saved = os.environ.pop("WAYLAND_DISPLAY")
    check("no-bar-no-call", D("camera", "https://meet.jit.si/") == (1, "NO_INDICATOR"))
    os.environ["WAYLAND_DISPLAY"] = saved
    rc = browsermedia.main(["camera", "https://meet.jit.si/secret-room?token=abc"])
    log = [e for e in tools_log() if e["tool"] == "browser media"]
    check("trace-no-site", rc == 0 and log and "jit" not in json.dumps(log) and log[-1]["code"] == "SAVED_ALLOW", log)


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
    check("watch-open", w.in_use() and events, (w.count, events))
    g = open(os.path.join(DEV, "video0"))
    f.close()
    time.sleep(0.3)
    check("watch-still-one", w.in_use(), w.count)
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


if __name__ == "__main__":
    main()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} camera cases pass")
    sys.exit(1 if FAILED else 0)
