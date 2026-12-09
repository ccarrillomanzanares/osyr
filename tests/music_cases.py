#!/usr/bin/env python3
"""OSYR — the Music application in OSYR: its capabilities as osyr commands and as the chat's tools.

Usage: tests/music_cases.py     prints the cases that fail; exit code 1 if any.
The Music application itself (tags, the player, playlists) is tested in the Falken repository
(tests/test_music.py). Here nothing makes a sound: the player plays with a command that only waits.
"""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-music-"))
for var in ("NOTES_DIR", "OSYR_SANDBOX", "OSYR_FALKEN_APPS", "OSYR_APP_TOOLS", "XDG_CONFIG_HOME", "XDG_STATE_HOME",
            "WAYLAND_DISPLAY"):
    os.environ.pop(var, None)
WAIT = json.dumps([sys.executable, "-c", "import time; time.sleep(60)", "{file}"])
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_CACHE_HOME=os.path.join(HOME, "cache"), MUSIC_DIR=os.path.join(HOME, "Music"),
                  MUSIC_MEDIA=os.path.join(HOME, "media"), MUSIC_STATE=os.path.join(HOME, "state-music"),
                  MUSIC_PLAY_CMD=WAIT, MUSIC_NO_SYSTEMD="1", MUSIC_VOLUME_CMD="none",
                  FALKEN_APPS=os.path.join(OVERLAY, "lib", "falken", "apps"),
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


def song(rel):
    p = os.path.join(os.environ["MUSIC_DIR"], rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(b"\xff\xfb" + b"\x00" * 64)  # no tags: the artist, album and title come from the folders


def load_chat(**env):
    env.setdefault("OSYR_APP_TOOLS", "each")  # the tool per capability, unless a test asks for another form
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
        with open(os.path.join(os.environ["MUSIC_STATE"], "status.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def until(test, seconds=5):
    end = time.time() + seconds
    while time.time() < end:
        if test():
            return True
        time.sleep(0.05)
    return False


def commands():
    song("Joan Manuel Serrat/Mediterraneo/01 Mediterraneo.mp3")
    song("Joan Manuel Serrat/Mediterraneo/02 Tio Alberto.mp3")
    song("Rosalia/Motomami/Saoko.mp3")
    r = osyr("music", "find", "serrat")
    check("osyr music find", r.get("ok") and "Serrat" in json.dumps(r["data"]), r)
    r = osyr("music", "play", "serrat")
    check("osyr music play", r.get("ok") and r["data"]["songs"] == 2, r)
    check("the player is on, with Serrat's two songs", until(lambda: (status() or {}).get("queue") and
          len(status()["queue"]) == 2 and all("Serrat" in q for q in status()["queue"])), status())
    r = osyr("music", "control", "next")
    check("osyr music control next", r.get("ok") and (status() or {}).get("pos") == 1, (r, status()))
    r = osyr("music", "playing")
    check("osyr music playing", r.get("ok") and r["data"]["n"] == 2, r)
    r = osyr("music", "playlist", "Calma", "--what", "rosalia")
    check("osyr music playlist", r.get("ok") and os.path.exists(os.path.join(os.environ["MUSIC_DIR"], "Playlists", "Calma.m3u8")), r)
    r = osyr("music", "control", "stop")
    check("osyr music control stop", r.get("ok") and until(lambda: status() is None), (r, status()))
    r = osyr("music", "control", "pause")
    check("nothing playing: control says so", r.get("code") == "NOT_PLAYING", r)
    r = osyr("music", "delete", "Calma")
    check("osyr music delete asks first", r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm"), r)


def tools():
    chat = load_chat()
    names = {t["function"]["name"] for t in chat.tools_now(True)}
    want = {"music_find", "music_play", "music_control", "music_playing", "music_show", "music_playlist",
            "music_delete", "music_undo"}
    check("the chat offers the music's capabilities", want <= names, sorted(names))
    check("not its plumbing", not names & {"music_state", "music_revert"}, sorted(names))
    for form in ("named", "choose"):
        chat = load_chat(OSYR_APP_TOOLS=form)
        first = {t["function"]["name"] for t in chat.tools_now(True)}
        check(f"{form}: use_music at first, its tools apart", "use_music" in first and not first & {"music_play"}, sorted(first))
        check(f"{form}: the application the user names", chat.apps_named("pon música") == set()
              and chat.apps_named("open my music") == {"music"}, chat.apps_named("open my music"))


def main():
    try:
        commands()
    finally:
        osyr("music", "control", "stop")
    tools()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
