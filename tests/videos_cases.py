#!/usr/bin/env python3
"""OSYR — the Videos application in OSYR: its capabilities as osyr commands and as the chat's tools.

Usage: tests/videos_cases.py     prints the cases that fail; exit code 1 if any.
The Videos application itself (finding, the player, the places) is tested in the Falken repository
(tests/test_videos.py). Here there is no window and no sound: mpv is replaced by tests/doubles/fake_mpv.py.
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
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-videos-"))
for var in ("NOTES_DIR", "OSYR_SANDBOX", "OSYR_FALKEN_APPS", "OSYR_APP_TOOLS", "XDG_CONFIG_HOME", "XDG_STATE_HOME",
            "WAYLAND_DISPLAY"):
    os.environ.pop(var, None)
FAKE = json.dumps([sys.executable, os.path.join(ROOT, "tests", "doubles", "fake_mpv.py")])
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_CACHE_HOME=os.path.join(HOME, "cache"), VIDEOS_DIR=os.path.join(HOME, "Videos"),
                  VIDEOS_DOWNLOADS=os.path.join(HOME, "Downloads"), VIDEOS_MEDIA=os.path.join(HOME, "media"),
                  VIDEOS_STATE=os.path.join(HOME, "state-videos"), VIDEOS_MPV=FAKE, VIDEOS_NO_SYSTEMD="1",
                  VIDEOS_VOLUME_CMD="none", FALKEN_APPS=os.path.join(OVERLAY, "lib", "falken", "apps"),
                  FALKEN_AUDIT=os.path.join(HOME, "audit.jsonl"), FALKEN_STATE=os.path.join(HOME, "state"),
                  FALKEN_RUNTIME=os.path.join(HOME, "run"), FALKEN_VIEW_CMD="none")
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def video(rel, tracks=False):
    p = os.path.join(HOME, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(b"\x00" * 64)
    if tracks:
        with open(p + ".tracks.json", "w") as f:
            json.dump([{"type": "audio", "id": 1, "lang": "eng"}, {"type": "audio", "id": 2, "lang": "spa"},
                       {"type": "sub", "id": 1, "lang": "eng"}, {"type": "sub", "id": 2, "lang": "spa"}], f)


def load_chat(**env):
    env.setdefault("OSYR_APP_TOOLS", "each")
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "bin", "osyr-chat"))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
        loader.exec_module(module)
        return module
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def osyr(*args):
    env = dict(os.environ, PYTHONPATH=LIB)
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args, "--json"], capture_output=True, text=True,
                       timeout=60, env=env)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "code": "NO_JSON", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}


def status():
    try:
        with open(os.path.join(os.environ["VIDEOS_STATE"], "status.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def mpv_state(name):
    sys.path.insert(0, os.path.join(OVERLAY, "lib", "falken", "apps", "videos"))
    import videos_common
    c = videos_common.Ipc(status()["sock"])
    try:
        return c.get(name)
    finally:
        c.close()


def until(test, seconds=6):
    end = time.time() + seconds
    while time.time() < end:
        if test():
            return True
        time.sleep(0.05)
    return False


def commands():
    video("Videos/Casablanca (1942).mkv", tracks=True)
    video("Videos/Dark S01E01.mkv")
    video("Videos/Dark S01E02.mkv")
    video("Downloads/Boda de Ana.mp4")
    r = osyr("videos", "find", "casablanca")
    check("osyr videos find", r.get("ok") and "Casablanca" in json.dumps(r["data"]), r)
    r = osyr("videos", "play", "pon la pelicula casablanca")
    check("osyr videos play", r.get("ok") and r["data"]["videos"] == 1, r)
    check("the player is on, full screen mpv's queue is the film", until(lambda: status() and
          [os.path.basename(q) for q in status()["queue"]] == ["Casablanca (1942).mkv"]), status())
    r = osyr("videos", "control", "pause")
    check("osyr videos control pause", r.get("ok") and mpv_state("pause") is True, r)
    r = osyr("videos", "control", "goto", "--minutes", "40")
    check("osyr videos control goto", r.get("ok") and abs(mpv_state("time-pos") - 2400) < 5, r)
    r = osyr("videos", "control", "forward", "--seconds", "90")
    check("osyr videos control forward", r.get("ok") and abs(mpv_state("time-pos") - 2490) < 5, r)
    r = osyr("videos", "control", "subtitles", "--language", "espanol")
    check("osyr videos control subtitles in a language", r.get("ok") and mpv_state("sid") == 2, r)
    r = osyr("videos", "playing")
    check("osyr videos playing", r.get("ok") and r["data"]["audio"] == ["English", "Spanish"], r)
    r = osyr("videos", "control", "stop")
    check("osyr videos control stop", r.get("ok") and until(lambda: status() is None), (r, status()))
    r = osyr("videos", "play", "casablanca")
    check("left at minute 41: play asks first, starts nothing", r.get("ok") and r["data"].get("asks") == "resume"
          and r["data"]["left_at"].startswith("41:") and status() is None, r)
    r = osyr("videos", "play", "casablanca", "--resume")
    check("play with resume continues there", r.get("ok") and until(lambda: status()) and mpv_state("time-pos") > 2400, r)
    r = osyr("videos", "play", "dark")
    check("the episodes of a series play in order", r.get("ok") and r["data"]["videos"] == 2, r)
    r = osyr("videos", "control", "next")
    check("osyr videos control next", r.get("ok") and "S01E02" in json.dumps(r["data"]), r)
    r = osyr("videos", "control", "stop")
    until(lambda: status() is None)
    r = osyr("videos", "control", "pause")
    check("nothing playing: control says so", r.get("code") == "NOT_PLAYING", r)
    r = osyr("videos", "play", "nothing like it")
    check("nothing fits: NOT_FOUND", r.get("code") == "NOT_FOUND", r)
    log = os.path.join(HOME, "state", "videos.log")
    raw = open(log).read() if os.path.exists(log) else ""
    check("videos.log has codes and seconds, no name", raw and not any(
        w in raw for w in ("Casablanca", "casablanca", "Dark", "Boda", "espanol", HOME)), raw[:300])


def tools():
    chat = load_chat()
    names = {t["function"]["name"] for t in chat.tools_now(True)}
    want = {"videos_find", "videos_play", "videos_control", "videos_playing", "videos_show"}
    check("the chat offers the videos' capabilities", want <= names, sorted(names))
    for form in ("named", "choose"):
        chat = load_chat(OSYR_APP_TOOLS=form)
        first = {t["function"]["name"] for t in chat.tools_now(True)}
        check(f"{form}: use_videos at first, its tools apart", "use_videos" in first and not first & {"videos_play"},
              sorted(first))
        check(f"{form}: the application the user names", chat.apps_named("open my videos") == {"videos"},
              chat.apps_named("open my videos"))


def main():
    try:
        commands()
        tools()
    finally:
        try:   # the player ends and the temporary home goes, whatever happened (an error here is not hidden)
            sys.path.insert(0, os.path.join(OVERLAY, "lib", "falken"))
            sys.path.insert(0, os.path.join(OVERLAY, "lib", "falken", "apps", "videos"))
            import videos_app
            videos_app.stop_player()
        finally:
            shutil.rmtree(HOME, ignore_errors=True)
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
