#!/usr/bin/env python3
"""OSYR — screen recording (osyr/screen.py, usr/lib/osyr/osyr-screenrec) against a fake recorder.

Usage: tests/screenrec_cases.py     prints the cases that fail; exit code 1 if any.
The real `osyr screen record` runs, in a temporary home, with stand-ins first in the PATH: the doubles'
wf-recorder (writes a file until it is asked to stop), slurp and pactl, and a swaymsg and an ffmpeg made here.
No desktop, no sound, no video is encoded. The chat's rules for the microphone are tested in the same file.
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
DOUBLES = os.path.join(ROOT, "tests", "doubles")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-screenrec-"))
BIN = os.path.join(HOME, "bin")
RUN = os.path.join(HOME, "run")
for d in (BIN, RUN, os.path.join(HOME, "state")):
    os.makedirs(d, exist_ok=True)
os.chmod(RUN, 0o700)

SWAYMSG = '''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
with open(os.environ["FAKE_SWAY_LOG"], "a") as f:
    f.write(" ".join(a) + "\\n")
if a[:1] == ["bar"]:
    sys.exit(1 if os.environ.get("FAKE_BAR_FAILS") else 0)
if "get_outputs" in a:
    one = os.environ.get("FAKE_ONE_SCREEN")
    print(json.dumps([{"name": "eDP-1", "active": True}, {"name": "HDMI-A-1", "active": not one, "focused": not one},
                      {"name": "DP-9", "active": False}]))
elif "get_tree" in a:
    win = {"type": "con", "focused": True, "rect": {"x": 10, "y": 20, "width": 800, "height": 600}, "nodes": [], "floating_nodes": []}
    other = {"type": "con", "focused": False, "rect": {"x": 0, "y": 0, "width": 1, "height": 1}, "nodes": [], "floating_nodes": []}
    print(json.dumps({"type": "root", "nodes": [{"type": "output", "nodes": [{"type": "workspace", "nodes": [other, win]}]}]}))
'''
FFMPEG = '''#!/usr/bin/env python3
import os, shutil, sys
a = sys.argv[1:]
if os.environ.get("FAKE_REMUX_FAILS"):
    open(a[-1], "wb").write(b"partial")      # a copy that fails leaves a piece behind
    sys.exit(1)
shutil.copy(a[a.index("-i") + 1], a[-1])
'''
BUSCTL = "#!/bin/sh\necho 'u 1'\n"
for name, body in (("swaymsg", SWAYMSG), ("ffmpeg", FFMPEG), ("busctl", BUSCTL)):
    with open(os.path.join(BIN, name), "w") as f:
        f.write(body)
    os.chmod(os.path.join(BIN, name), 0o755)
for name in ("wf-recorder", "slurp", "pactl"):
    os.symlink(os.path.join(DOUBLES, name), os.path.join(BIN, name))

ENV = dict(os.environ, HOME=HOME, PATH=BIN + ":" + os.environ["PATH"], XDG_RUNTIME_DIR=RUN, XDG_STATE_HOME=os.path.join(HOME, "state"),
           WAYLAND_DISPLAY="wayland-test", OSYR_SCREENREC_PROGRAM=os.path.join(LIB, "osyr-screenrec"),
           FAKE_SWAY_LOG=os.path.join(HOME, "sway.log"), OSYR_FAKE_REC_LOG=os.path.join(HOME, "rec.log"),
           OSYR_FAKE_PACTL_LOG=os.path.join(HOME, "pactl.log"), OSYR_FAKE_PACTL_MODULES=os.path.join(HOME, "pactl.modules"), OSYR_FAKE_PACTL_COUNT=os.path.join(HOME, "pactl.count"),
           PYTHONDONTWRITEBYTECODE="1")
for k in ("FAKE_BAR_FAILS", "FAKE_REMUX_FAILS", "OSYR_FAKE_REC_FAIL", "OSYR_FAKE_SLURP_CANCEL"):
    ENV.pop(k, None)

FAILED, TOTAL = [], 0
sys.path.insert(0, LIB)


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def osyr(*args, env=None, timeout=90):
    code = "import sys; sys.path.insert(0, %r); from osyr.cli import main; sys.exit(main())" % LIB
    p = subprocess.run([sys.executable, "-I", "-c", code, *args, "--json"], capture_output=True, text=True,
                       env=dict(ENV, **(env or {})), timeout=timeout)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "code": "BAD_OUTPUT", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}


def lines(name):
    try:
        with open(os.path.join(HOME, name)) as f:
            return f.read().splitlines()
    except OSError:
        return []


def recorder_calls():
    return [json.loads(x) for x in lines("rec.log")]


def reset():
    for n in ("sway.log", "rec.log", "pactl.log"):
        try:
            os.unlink(os.path.join(HOME, n))
        except OSError:
            pass
    shutil.rmtree(os.path.join(HOME, "Videos"), ignore_errors=True)
    state = os.path.join(RUN, "osyr", "screenrec", "state.json")
    if os.path.exists(state):
        os.unlink(state)


def videos():
    try:
        return sorted(os.listdir(os.path.join(HOME, "Videos")))
    except OSError:
        return []


def flag(c, name):
    return c[c.index(name) + 1] if name in c else None


def start_stop(*opts, env=None, wait=1.0):
    reset()
    r = osyr("screen", "record", "start", *opts, env=env)
    time.sleep(wait)
    s = osyr("screen", "record", "status")
    e = osyr("screen", "record", "stop")
    return r, s, e


def tool_log():
    try:
        with open(os.path.join(HOME, "state", "osyr", "tools.log")) as f:
            return f.read()
    except OSError:
        return ""


BAR_PROC = []


def recbar(on=True):
    """osyr-recbar, the band's own program, as sway would run it (its heartbeat is what the recording waits for)."""
    for p in BAR_PROC:
        p.kill()
        p.wait()
    BAR_PROC.clear()
    if on:
        BAR_PROC.append(subprocess.Popen([os.path.join(LIB, "osyr-recbar")], env=ENV, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL))


def last_bar():
    return [x for x in lines("sway.log") if x.startswith("bar")][-1:]


def alive(pid):
    from osyr import screen
    return screen.recorder_alive(pid)


def main():
    from osyr import screen
    os.environ.update(XDG_RUNTIME_DIR=RUN)
    recbar()
    # --- the frame rate comes from the CPU, and the format from what ffmpeg can encode ---
    fps = {k: screen.pick_fps(*k) for k in ((1, True), (4, False), (2, True), (4, True), (8, True), (16, True))}
    check("fps-from-cpu", fps == {(1, True): 10, (4, False): 10, (2, True): 10, (4, True): 15, (8, True): 24, (16, True): 30}, fps)

    # --- nothing is running ---
    reset()
    r = osyr("screen", "record", "status")
    check("status-idle", r["ok"] and r["data"] == {"recording": False}, r)
    r = osyr("screen", "record", "stop")
    check("stop-idle", not r["ok"] and r["code"] == "SCREEN_NOT_RECORDING", r)

    # --- the whole screen: red band first, low-CPU recorder, saved as .webm, band off, trace has sizes only ---
    r, s, e = start_stop()
    check("start-ok", r["ok"] and r["data"]["format"] == "webm" and r["data"]["max_minutes"] == 30, r)
    check("status-recording", s["ok"] and s["data"]["recording"] and s["data"]["bytes"] > 0, s)
    check("stop-saves-webm", e["ok"] and e["data"]["path"].startswith("~/Videos/osyr-screen-") and e["data"]["path"].endswith(".webm")
          and e["data"]["bytes"] > 0, e)
    check("only-the-video-is-left", len(videos()) == 1 and videos()[0].endswith(".webm"), videos())
    sway = lines("sway.log")
    bars = [x for x in sway if x.startswith("bar")]
    check("band-shown-then-hidden", bars[0] == "bar osyr-rec mode dock" and bars[-1] == "bar osyr-rec mode invisible"
          and sway.index("bar osyr-rec mode dock") < len(sway), sway)
    c = (recorder_calls() or [[]])[0]
    check("recorder-low-cpu", flag(c, "-c") == "libvpx" and "deadline=realtime" in c and flag(c, "-m") == "matroska"
          and flag(c, "-r") == str(screen.pick_fps(*screen.cpu())) and not any(x.startswith("--audio") for x in c), c)
    # (two screens on and none asked for: the one with the focus, never the recorder's own question)
    check("recorder-two-screens-the-focused-one", "-g" not in c and flag(c, "-o") == "HDMI-A-1", c)
    log = tool_log()
    check("trace-has-duration-and-size-only", '"tool": "screen record"' in log and " MB " in log and "osyr-screen" not in log
          and "Videos" not in log and "/home" not in log, log[-400:])

    r, s, e = start_stop(env={"FAKE_ONE_SCREEN": "1"})
    c = recorder_calls()[0]
    check("recorder-one-screen-no-output", r["ok"] and "-g" not in c and "-o" not in c, (r, c))

    # --- the choices of the screen ---
    r, s, e = start_stop("--window")
    c = recorder_calls()[0]
    check("window-is-the-focused-one", r["ok"] and flag(c, "-g") == "10,20 800x600", (r, c))
    r, s, e = start_stop("--output", "HDMI-A-1")
    check("output", r["ok"] and flag(recorder_calls()[0], "-o") == "HDMI-A-1", (r, recorder_calls()))
    r = osyr("screen", "record", "start", "--output", "NOPE-1")
    check("unknown-output-refused", not r["ok"] and r["code"] == "SCREEN_BAD_OUTPUT", r)
    r, s, e = start_stop("--area")
    check("area-from-slurp", r["ok"] and flag(recorder_calls()[0], "-g") == "100,50 640x360", (r, recorder_calls()))
    reset()
    r = osyr("screen", "record", "start", "--area", env={"OSYR_FAKE_SLURP_CANCEL": "1"})
    check("area-cancelled", not r["ok"] and r["code"] == "SCREEN_AREA_CANCELLED" and not recorder_calls()
          and not any("dock" in x for x in lines("sway.log")), r)
    r = osyr("screen", "record", "start", "--area", "--window")
    check("area-and-window-together-refused", not r["ok"] and r["code"] == "USAGE", r)

    # --- sound and microphone (through PipeWire's pulse) ---
    r, s, e = start_stop("--sound")
    c = recorder_calls()[0]
    check("system-sound", r["ok"] and "--audio=alsa_output.pci-0000_00_1f.3.analog-stereo.monitor" in c and flag(c, "-C") == "libopus", c)
    r, s, e = start_stop("--mic")
    c = recorder_calls()[0]
    check("microphone", r["ok"] and "--audio=alsa_input.pci-0000_00_1f.3.analog-stereo" in c and r["data"]["mic"] is True, c)
    r, s, e = start_stop("--sound", "--mic")
    c = recorder_calls()[0]
    pl = lines("pactl.log")
    loads = [x for x in pl if x.startswith("load-module")]
    check("both-go-through-a-mix", r["ok"] and "--audio=osyr-rec-mix.monitor" in c and len(loads) == 3
          and sum(x.startswith("unload-module") for x in pl) == 3, (c, pl))
    r, s, e = start_stop("--format", "webm", "--sound")
    c = recorder_calls()[0]
    check("webm", e["ok"] and e["data"]["path"].endswith(".webm") and flag(c, "-c") == "libvpx" and "deadline=realtime" in c
          and flag(c, "-C") == "libopus", (e, c))
    reset()
    r = osyr("screen", "record", "start", "--format", "mp4")
    check("mp4-is-not-available", not r["ok"] and r["code"] == "SCREEN_NO_MP4" and "webm" in r["hint"] and not recorder_calls(), r)
    r, s, e = start_stop(env={"FAKE_REMUX_FAILS": "1"})
    check("remux-fails-keeps-the-recording-and-no-piece", e["ok"] and e["data"]["path"].endswith(".mkv") and len(videos()) == 1
          and not videos()[0].startswith(".") and "converted" in (e["data"].get("note") or ""), (e, videos()))

    # --- a call that shows video is not recorded (VIDEO-CALLS-PLAN 7.3) ---
    reset()
    cdir = os.path.join(RUN, "osyr", "call")
    os.makedirs(cdir, mode=0o700, exist_ok=True)
    st = os.path.join(cdir, "private.json")
    with open(st, "w") as f:
        json.dump({"pid": os.getpid(), "call": {"state": "active", "video": {"cam": False, "share": False, "peer_cam": True,
                                                                             "peer_share": False, "tiles": 1}}}, f)
    r = osyr("screen", "record", "start")
    check("call-video-refused", not r["ok"] and r["code"] == "SCREEN_CALL_VIDEO" and not recorder_calls(), r)
    with open(st, "w") as f:
        json.dump({"pid": os.getpid(), "call": {"state": "active", "video": {"cam": False, "share": False, "peer_cam": False,
                                                                             "peer_share": False, "tiles": 0}}}, f)
    r = osyr("screen", "record", "start")
    check("voice-only-call-records", r["ok"], r)
    osyr("screen", "record", "stop")
    os.unlink(st)

    # --- one at a time, the limit's range ---
    reset()
    a = osyr("screen", "record", "start")
    b = osyr("screen", "record", "start")
    check("second-start-refused", a["ok"] and not b["ok"] and b["code"] == "SCREEN_ALREADY_RECORDING", b)
    osyr("screen", "record", "stop")
    for bad in ("0", "241", "x"):
        r = osyr("screen", "record", "start", "--max", bad)
        check(f"max-{bad}-refused", not r["ok"] and r["code"] == "USAGE", r)
    r, s, e = start_stop("--max", "5")
    check("max-in-the-state", r["ok"] and s["data"]["max_minutes"] == 5, (r, s))

    # --- a nearly full disk: how much is missing, not "2.00 GB free, 2 GB needed" (12 Dec 2026) ---
    reset()
    code = ("import sys, shutil, collections; sys.path.insert(0, %r); from osyr.cli import main; "
            "U = collections.namedtuple('U', 'total used free'); "
            "shutil.disk_usage = lambda p: U(10 << 30, 8 << 30, (2 << 30) - (3 << 20) - 1); "
            "sys.exit(main())" % LIB)
    p = subprocess.run([sys.executable, "-I", "-c", code, "screen", "record", "start", "--max", "10", "--json"],
                       capture_output=True, text=True, env=ENV, timeout=90)
    r = json.loads(p.stdout.strip().splitlines()[-1])
    check("disk-low-says-how-much-is-missing", not r["ok"] and r["code"] == "SCREEN_DISK_LOW"
          and r["data"]["missing_mb"] == 4 and r["data"]["needed_mb"] == 2048 and r["data"]["free_mb"] == 2044
          and "2044 MB free, 2048 MB needed: 4 MB more must be freed" in r["hint"] and not recorder_calls(), r)
    h = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); from osyr.cli import main; sys.exit(main())" % LIB,
                        "screen", "record", "start", "--help"], capture_output=True, text=True, env=ENV, timeout=60)
    check("usage-shows-max", "--max MINUTES" in h.stdout and "e.g. --max 10" in " ".join(h.stdout.split()), h.stdout[-300:])

    # --- no red band, no recording ---
    reset()
    r = osyr("screen", "record", "start", env={"FAKE_BAR_FAILS": "1"})
    check("no-band-no-recording", not r["ok"] and r["code"] == "SCREEN_NO_INDICATOR" and not recorder_calls(), (r, recorder_calls()))
    reset()
    r = osyr("screen", "record", "start", env={"OSYR_FAKE_REC_FAIL": "no screencopy"})
    check("recorder-fails-band-off", not r["ok"] and r["code"] == "SCREEN_START_FAILED"
          and last_bar() == ["bar osyr-rec mode invisible"] and osyr("screen", "record", "status")["data"]["recording"] is False, (r, lines("sway.log")))

    # --- it stops by itself: the time limit and a nearly full disk (the program run with its own settings) ---
    for why, tweak in (("limit", {"limit": 2}), ("disk", {"min_free": 1 << 60})):
        reset()
        out = os.path.join(HOME, "Videos")
        os.makedirs(out)
        spec = {"format": "webm", "fps": 10, "threads": 2, "small": True, "limit": 60, "sound": False, "mic": False, "output": None,
                "geometry": None, "min_free": 1 << 20, "raw": os.path.join(out, ".osyr-screen-t.mkv"),
                "final": os.path.join(out, "osyr-screen-t.webm")}
        spec.update(tweak)
        t0 = time.time()
        p = subprocess.run([os.path.join(LIB, "osyr-screenrec"), json.dumps(spec)], env=ENV, capture_output=True, text=True, timeout=60)
        st = json.load(open(os.path.join(RUN, "osyr", "screenrec", "state.json")))
        check(f"auto-stop-{why}", p.returncode == 0 and st["phase"] == "done" and st["reason"] == why and os.path.exists(spec["final"])
              and not os.path.exists(spec["raw"]) and time.time() - t0 < 30, (p.returncode, p.stderr[-200:], st.get("reason"), st.get("phase")))
        time.sleep(1.5)
        check(f"auto-stop-{why}-band-off", last_bar() == ["bar osyr-rec mode invisible"], lines("sway.log"))
    def state():
        return json.load(open(os.path.join(RUN, "osyr", "screenrec", "state.json")))

    # the program that watches is killed: the recorder is told to finish, the sound modules go, the band stays
    # until the recorder is gone, and what was recorded is kept
    reset()
    a = osyr("screen", "record", "start", "--sound", "--mic")
    st = state()
    check("state-has-recorder-and-modules", a["ok"] and st["child"] and len(st["modules"]) == 3 and st["pid"] > 0, st)
    os.kill(st["pid"], 9)
    time.sleep(0.5)
    r = osyr("screen", "record", "status")
    time.sleep(1.5)
    check("killed-program-ends-the-recorder", r["data"]["recording"] is False and not alive(st["child"]), (r, alive(st["child"])))
    check("killed-program-unloads-the-mix", open(ENV["OSYR_FAKE_PACTL_MODULES"]).read().strip() == "", open(ENV["OSYR_FAKE_PACTL_MODULES"]).read())
    check("killed-program-keeps-the-video", len(videos()) == 1 and videos()[0].startswith("osyr-screen-") and videos()[0].endswith(".mkv"), videos())
    check("killed-program-band-off-after", last_bar() == ["bar osyr-rec mode invisible"], lines("sway.log"))
    r = osyr("screen", "record", "stop")
    check("stop-after-crash-says-where-it-is", r["ok"] and r["data"]["path"].endswith(".mkv") and r["data"]["reason"] == "crashed", r)
    # leftover modules of an earlier crash are unloaded before new ones are loaded
    reset()
    open(ENV["OSYR_FAKE_PACTL_MODULES"], "w").write("7\tmodule-null-sink\tsink_name=osyr-rec-mix\n")
    r, s2, e = start_stop("--sound", "--mic")
    pl = lines("pactl.log")
    check("leftover-modules-unloaded-first", r["ok"] and pl.index("unload-module 7") < pl.index([x for x in pl if x.startswith("load-module")][0]), pl)
    check("mix-never-the-default-output", any("priority.session=-1" in x for x in pl if x.startswith("load-module module-null-sink")), pl)

    # the recorder dies by itself: the recording ends with what it wrote and says why
    reset()
    a = osyr("screen", "record", "start")
    st = state()
    os.kill(st["child"], 9)
    time.sleep(3)
    r = osyr("screen", "record", "status")
    check("recorder-dies-by-itself", a["ok"] and r["data"]["recording"] is False and state()["reason"] == "recorder_ended"
          and state()["phase"] == "done" and len(videos()) == 1 and last_bar() == ["bar osyr-rec mode invisible"], (r, state(), videos()))
    # a hidden .mkv left by an earlier crash is made visible at the next start
    reset()
    os.makedirs(os.path.join(HOME, "Videos"))
    open(os.path.join(HOME, "Videos", ".osyr-screen-19990101-000000.mkv"), "wb").write(b"x" * 100)
    r = osyr("screen", "record", "start")
    time.sleep(0.5)
    osyr("screen", "record", "stop")
    check("leftover-recording-recovered", r["ok"] and r["data"]["recovered"] == 1 and "osyr-screen-19990101-000000.mkv" in videos()
          and ".osyr-screen-19990101-000000.mkv" not in videos(), (r["data"], videos()))
    # a stop that comes while it is starting never launches the recorder
    reset()
    spec = {"format": "webm", "fps": 10, "threads": 2, "small": True, "limit": 60, "sound": False, "mic": False, "output": None,
            "geometry": None, "min_free": 1 << 20, "raw": os.path.join(HOME, "Videos", ".osyr-screen-s.mkv"), "final": os.path.join(HOME, "Videos", "osyr-screen-s.webm")}
    os.makedirs(os.path.join(HOME, "Videos"), exist_ok=True)
    try:
        os.unlink(os.path.join(RUN, "osyr", "screenrec", "heartbeat"))
    except OSError:
        pass
    pr = subprocess.Popen([os.path.join(LIB, "osyr-screenrec"), json.dumps(spec)], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.15)
    pr.terminate()
    pr.wait(timeout=30)
    check("stop-while-starting-no-recorder", not recorder_calls() and not videos(), (recorder_calls(), videos()))
    # no heartbeat of the band: it does not start; and when it stops in the middle, the recording ends
    reset()
    recbar(False)
    try:
        os.unlink(os.path.join(RUN, "osyr", "screenrec", "heartbeat"))
    except OSError:
        pass
    t0 = time.time()
    r = osyr("screen", "record", "start")
    check("no-heartbeat-no-recording", not r["ok"] and r["code"] == "SCREEN_START_FAILED" and not recorder_calls(), (r, recorder_calls()))
    recbar()
    reset()
    a = osyr("screen", "record", "start")
    recbar(False)
    time.sleep(10)
    st = state()
    check("heartbeat-lost-stops-the-recording", a["ok"] and st["phase"] == "done" and st["reason"] == "no_band" and st["saved"], st)
    recbar()
    time.sleep(1.5)
    # the report's piece: no paths
    open(os.path.join(RUN, "osyr", "screenrec", "recorder.log"), "w").write("failed to open /home/x/Videos/secret.mkv: \"my window\" bad\n")
    d = screen.diag_text()
    check("diag-text-scrubbed", "secret" not in d and "/home" not in d and "my window" not in d and "phase=" in d, d)

    # --- the bar text and the key ---
    reset()
    os.environ.update(XDG_RUNTIME_DIR=RUN)
    osyr("screen", "record", "start")
    time.sleep(0.8)
    txt = osyr_text_bar()
    check("bar-text-says-rec", txt.startswith("● REC screen") and "Super+Alt+R" in txt, txt)
    osyr("screen", "record", "stop")
    conf = open(os.path.join(ROOT, "board/osyr/rootfs-overlay/etc/sway/config.d/60-osyr-screenrec.conf")).read()
    check("sway-conf-bar-and-key", "id osyr-rec" in conf and "mode invisible" in conf and "#cc0000" in conf
          and "bindsym --locked $mod+Mod1+r exec osyr screen record stop" in conf, conf[:200])

    # --- the chat: the microphone is asked every time, never "always" ---
    os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME)
    loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
    loader.exec_module(chat)
    key = lambda c: chat.always_key(c.split())     # noqa: E731
    ro = lambda c: chat.is_read_only(c.split())    # noqa: E731
    check("mic-never-always", all(key(c) == "" for c in (
        "screen record start --mic", "screen record start --sound --mic", "screen record start --mi", "screen record start --mic --max 5")),
          [key("screen record start --mic")])
    # (11 Dec 2026: no "always" for any recording either: what is on the screen changes, e.g. a call's video)
    check("no-recording-is-always", key("screen record start --sound") == "" and key("screen record start") == "",
          [key("screen record start")])
    check("start-asks-stop-and-status-do-not", not ro("screen record start") and not ro("screen record start --mic")
          and ro("screen record stop") and ro("screen record status"))
    from osyr import cli
    check("valid-commands", all(cli.validate(c.split()) is None for c in (
        "screen record start", "screen record start --area --sound --max 10", "screen record start --output eDP-1 --format webm",
        "screen record start --window --mic", "screen record stop", "screen record status")))
    check("invalid-commands", all(cli.validate(c.split()) for c in (
        "screen record", "screen record start --max", "screen record start --format avi", "screen record pause")))
    tool = chat.TOOLS[0]["function"]["description"]
    check("tool-describes-it", "screen record start" in tool and "--mic" in tool and "asked each time" in tool)
    # The options are read from the command's own help (9 Dec 2026: the prompt only names them), asked for or
    # as the hint of a mistyped command; never --confirm, which is not the assistant's
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        asked = chat.run_osyr("screen record start --help")
        wrong = chat.run_osyr("screen record start --colour")
        printing = chat.run_osyr("print file --help")
    check("help-asked", asked.get("ok") and asked.get("code") == "HELP" and "--window" in asked["data"]["help"]
          and "--max" in asked["data"]["help"], asked)
    check("help-as-hint", wrong.get("code") == "USAGE" and "--area" in (wrong.get("hint") or ""), wrong)
    check("help-without-confirm", printing.get("code") == "HELP" and "--confirm" not in printing["data"]["help"]
          and "--pages" in printing["data"]["help"], printing)
    check("help-of-nothing", cli.help_for(["nothing"]) is None)
    # No option that carries a secret or skips a question, and no step run at boot (review, 9 Dec 2026)
    for words, gone, kept in ((["net", "wifi", "connect"], ("--password",), "ssid"),
                              (["ai", "add"], ("--api-key", "--key-header", "--no-key", "--insecure"), "--url"),
                              (["files", "archive", "extract"], ("--password",), "--to"),
                              (["update", "image"], ("confirm", "fallback"), "rollback")):
        text = cli.help_for(words)
        check("help-hides-" + "-".join(words), text and kept in text and not any(g in text for g in gone), text)
    # -h after a program's own words is the program's: 'box run du -h x' runs, it is not a help request
    check("help-only-for-command-words", cli.help_request(["box", "run", "--help"]) and cli.help_request(["--help"])
          and not cli.help_request(["box", "run", "du", "-h", "x"]) and not cli.help_request(["box", "run", "ls"])
          and cli.validate(["box", "run", "du", "-h", "x"]) is None)
    # A bare --help is the list of commands, and validate never prints argparse's own output
    with contextlib.redirect_stdout(io.StringIO()) as out_, contextlib.redirect_stderr(io.StringIO()) as err_:
        printed = cli.validate(["--help"]), cli.validate(["screen", "nothing"])
    check("validate-prints-nothing", out_.getvalue() == "" and err_.getvalue() == "" and all(printed), printed)
    with contextlib.redirect_stdout(io.StringIO()):
        bare = chat.run_osyr("--help")
    check("help-bare", bare.get("code") == "HELP" and "screen" in bare["data"]["help"], bare)

    recbar(False)
    recbar(False)
    shutil.rmtree(HOME, ignore_errors=True)
    print(f"{TOTAL - len(FAILED)}/{TOTAL} screenrec cases pass")
    return 1 if FAILED else 0


def osyr_text_bar():
    p = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); from osyr import screen; print(screen.bar_text())" % LIB],
                       capture_output=True, text=True, env=ENV)
    return p.stdout.strip()


if __name__ == "__main__":
    sys.exit(main())
