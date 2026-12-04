#!/usr/bin/env python3
"""OSYR — osyr box and osyr app against a stand-in for podman (tests/fake_podman.py).

Usage: tests/box_cases.py     prints the cases that fail; exit code 1 if any.
Checks the logic around the container engine: when the box is created, what it
is given to see, the errors, the list of applications. The real engine is
tested inside the image (tests/vm-checks.sh).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
HOME = tempfile.mkdtemp(prefix="osyr-box-")
STATE = os.path.join(HOME, "fake")
os.makedirs(STATE)
os.makedirs(os.path.join(HOME, "run"))
os.makedirs(os.path.join(HOME, ".config", "osyr"))
os.makedirs(os.path.join(HOME, "apps"))
open(os.path.join(HOME, "apps", "foot.desktop"), "w").write("[Desktop Entry]\nName=Foot\nExec=foot\n")
open(os.path.join(HOME, "apps", "viewer.desktop"), "w").write("[Desktop Entry]\nName=Image Viewer\nExec=true %f\n")
open(os.path.join(HOME, "photo.png"), "w").close()
ENV = {**os.environ, "HOME": HOME, "XDG_RUNTIME_DIR": os.path.join(HOME, "run"), "LANG": "es_ES.UTF-8",
       "PYTHONPATH": LIB, "OSYR_PODMAN": os.path.join(ROOT, "tests", "fake_podman.py"),
       "FAKE_PODMAN_STATE": STATE, "OSYR_APPLICATIONS": os.path.join(HOME, "apps"), "WAYLAND_DISPLAY": "wayland-test",
       "OSYR_X11_DIR": os.path.join(HOME, "x11")}
for k in ("XDG_DATA_HOME", "SWAYSOCK", "DISPLAY"):
    ENV.pop(k, None)


def osyr(*args, env=None):
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args, "--json"], capture_output=True, text=True,
                       env={**ENV, **(env or {})}, cwd=HOME, stdin=subprocess.DEVNULL, timeout=120)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"code": "NO_JSON", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}


def calls():
    try:
        return [json.loads(line) for line in open(os.path.join(STATE, "calls.log"))]
    except OSError:
        return []


def main():
    failed = []
    count = [0]

    def check(name, ok, detail=""):
        count[0] += 1
        if not ok:
            failed.append(name)
            print(f"FAIL {name}: {str(detail)[:400]}")

    # Nothing exists yet: reading commands do not create the box
    r = osyr("box", "status")
    check("status-before", r.get("ok") and r["data"]["created"] is False, r)
    r = osyr("box", "search", "video")
    check("search-does-not-create", r.get("code") == "BOX_NOT_CREATED" and not any(c[0] == "pull" for c in calls()), r)
    r = osyr("box", "install", "Bad;Name")
    check("bad-name", r.get("code") == "BOX_BAD_NAME" and not any(c[0] == "exec" for c in calls()), r)
    r = osyr("box", "install", "$(reboot)")
    check("no-shell-in-names", r.get("code") == "BOX_BAD_NAME", r)

    # No network: nothing is created
    open(os.path.join(STATE, "offline"), "w").close()
    r = osyr("box", "install", "hello")
    check("offline", r.get("code") == "BOX_DOWNLOAD_FAILED" and not os.path.exists(os.path.join(STATE, "box.json")), r)
    os.unlink(os.path.join(STATE, "offline"))

    # The first install creates the box
    r = osyr("box", "install", "hello")
    check("first-install", r.get("ok") and r["data"]["installed"] == ["hello"] and r["data"].get("downloaded") == "56.1 kB"
          and "box run" in (r.get("hint") or ""), r)
    made = next((c for c in calls() if c[0] == "create"), [])
    text = " ".join(made)
    check("box-sees-home", f"{HOME}:{HOME}" in made and "--userns=keep-id" in made, text)
    check("box-hides-secrets", all(f"destination={HOME}/{d}," in text for d in (".ssh", ".gnupg", ".config/osyr"))
          and f"destination={HOME}/run/osyr," in text, text)
    covers = [c for c in made if c.startswith("type=tmpfs,")]
    check("box-hidden-not-copied", covers and all(c.endswith(",notmpcopyup") for c in covers), text)
    # X11: the folder of Xwayland's sockets is made if sway has not (the engine cannot mount a missing
    # one), mounted as it is, and DISPLAY is passed only when the session has one
    x11 = os.path.join(HOME, "x11")
    check("box-sees-x11-sockets", f"{x11}:{x11}" in made and os.path.isdir(x11)
          and oct(os.stat(x11).st_mode & 0o7777) == "0o1777", text)
    check("box-status-x11", osyr("box", "status")["data"].get("x11") is True)
    env_calls = [c for c in calls() if c[0] == "exec" and "-e" in c and "DISPLAY=:0" in c]
    check("no-display-when-none", not env_calls and not any(c[0] == "exec" and "DISPLAY=" in " ".join(c)
                                                            for c in calls()), calls()[-3:])
    # The Falken folders are hidden like the assistant's own: the log and the pending confirmations
    check("box-hides-falken", all(f"destination={HOME}/{d}," in text for d in (".local/share/falken", ".local/state/falken"))
          and f"destination={HOME}/run/falken," in text, text)
    # Every hidden folder is made before the box (one that appears later is never covered), private
    box = json.load(open(os.path.join(STATE, "box.json")))
    homes = [m[1].split("=", 1)[1] for m in box["mounts"] if m[0] == "type=tmpfs" and m[1].split("=", 1)[1].startswith(HOME + "/.")]
    check("hidden-made-before-box", len(homes) >= 10 and all(v for d, v in box["existed"].items() if d.startswith(HOME + "/."))
          and all(oct(os.stat(d).st_mode & 0o777) == "0o700" for d in homes if not d.endswith("/.config/osyr")), (box["existed"], homes))
    # Every folder between the home and a hidden one is a mount point (bound onto itself), and no
    # mount comes before one it sits in (the later would be covered by the earlier)
    dests = [next(x.split("=", 1)[1] for x in m if x.startswith("destination=")) for m in box["mounts"]]
    binds = {next(x.split("=", 1)[1] for x in m if x.startswith("destination=")): m for m in box["mounts"] if m[0] == "type=bind"}
    above = set()
    for d in homes:
        q = os.path.dirname(d)
        while q != HOME:
            above.add(q)
            q = os.path.dirname(q)
    check("folders-above-are-mounts", {os.path.relpath(q, HOME) for q in above} == {".config", ".local", ".local/share", ".local/state"}
          and set(binds) == above and all(m[1] == f"source={d}" for d, m in binds.items()), (sorted(above), sorted(binds)))
    check("mounts-parents-first", all(not (dests[j].startswith(dests[i] + "/") and j < i)
                                      for i in range(len(dests)) for j in range(len(dests))), dests)
    check("box-has-layout", box["layout"] == "1", box.get("layout"))
    check("ssh-folder-private", oct(os.stat(os.path.join(HOME, ".ssh")).st_mode & 0o777) == "0o700")
    # The folders covered in the session's folder exist, the user's, before the engine starts the
    # box: the engine would make a missing one as a uid of the box, and OSYR could not write there
    run = os.path.join(HOME, "run")
    box = json.load(open(os.path.join(STATE, "box.json")))
    check("runtime-folders-made-first", box["made_by_engine"] == [] and f"{run}/osyr" in box["covered"]
          and all(os.stat(d).st_uid == os.getuid() for d in box["covered"]), box)
    check("started-mark", os.path.exists(os.path.join(run, "osyr", "box-started")))
    check("runtime-folder-private", oct(os.stat(os.path.join(run, "osyr")).st_mode & 0o777) == "0o700")
    check("language-set-up", any(c[0] == "exec" and "locale-gen" in c[-1] and "es_ES.UTF-8" in c[-1] for c in calls()))

    # An application with a window shows up for osyr app
    r = osyr("box", "install", "vlc")
    apps = r.get("data", {}).get("applications")
    check("install-finds-app", r.get("ok") and apps == [{"id": "vlc", "name": "Reproductor multimedia VLC"}]
          and "osyr app run vlc" in (r.get("hint") or ""), r)
    r = osyr("box", "install", "vlc")
    check("install-again", r.get("ok") and r["data"].get("already_installed") is True, r)
    r = osyr("box", "install", "nosuchprogram")
    check("no-such-program", r.get("code") == "BOX_NO_SUCH_PROGRAM" and "box search" in r.get("hint", ""), r)
    r = osyr("box", "list")
    check("list", r.get("ok") and r["data"]["programs"] == ["hello", "vlc"], r)
    r = osyr("box", "search", "video", "player")
    names = [x["name"] for x in r.get("data", {}).get("results", [])]
    check("search-order", names == ["vlc", "mpv", "vlc-data", "libvlc-dev"], names)  # programs before their parts
    r = osyr("box", "run", "hello")
    check("run", r.get("ok") and r["data"]["stdout"].strip() == "Hello, world!", r)
    r = osyr("box", "run", "nothere", "--version")
    check("run-missing", r.get("code") == "BOX_NO_SUCH_COMMAND" and "box install nothere" in r.get("hint", ""), r)

    # A new session (its folder is emptied at logout): the box is started again, and the covered
    # folders are again made before the engine can
    shutil.rmtree(run)
    os.makedirs(run)
    before = sum(c[0] == "start" for c in calls())
    r = osyr("box", "run", "hello")
    box = json.load(open(os.path.join(STATE, "box.json")))
    check("new-session-restarts", r.get("ok") and sum(c[0] == "start" for c in calls()) == before + 1
          and box["made_by_engine"] == [] and os.path.exists(os.path.join(run, "osyr", "box-started")), (r, box))
    # A folder left by a start of before the fix, not the user's (here: the user seen as another
    # uid): replaced by one that is, and the mark is written
    p = subprocess.run([sys.executable, "-B", "-c", "import os\nfrom osyr import box\nmine = os.getuid()\n"
                        "os.unlink(os.path.join(box.runtime_dir(), 'osyr', 'box-started'))\n"
                        "seen = []\nreal = os.rmdir\nos.rmdir = lambda p: (seen.append(p), real(p))\n"
                        "os.getuid = lambda: mine + 1\nbox.own_runtime_folders()\nos.getuid = lambda: mine\n"
                        "box.start()\nprint(len(seen), len(box.HIDDEN_RUNTIME))"], capture_output=True, text=True, env=ENV, cwd=HOME)
    check("foreign-folder-replaced", p.stdout.split() == ["5", "5"] and os.path.exists(os.path.join(run, "osyr", "box-started")),
          p.stdout + p.stderr)

    # Applications: the system's (never the terminal) and the box's
    r = osyr("app", "list")
    ids = {a["id"]: a for a in r.get("data", {}).get("applications", [])}
    check("app-list", set(ids) == {"viewer", "vlc"} and ids["vlc"]["where"] == "box" and not ids["vlc"]["running"], r)
    r = osyr("app", "run", "VLC", "photo.png", "--wait", "1")
    check("app-run-box", r.get("ok") and r["data"]["id"] == "vlc", r)
    last = next((c for c in reversed(calls()) if c[0] == "exec" and "/usr/bin/vlc" in c), [])
    check("app-run-arguments", last[-3:] == ["/usr/bin/vlc", "--started-from-file", os.path.join(HOME, "photo.png")]
          and "WAYLAND_DISPLAY=wayland-test" in last and "%U" not in last, last)
    r = osyr("app", "list")
    check("app-running", any(a["id"] == "vlc" and a["running"] for a in r.get("data", {}).get("applications", [])), r)
    r = osyr("app", "stop", "vlc")
    check("app-stop", r.get("ok") and r["data"].get("closed") is True, r)
    r = osyr("app", "stop", "vlc")
    check("app-stop-not-running", r.get("code") == "APP_NOT_RUNNING", r)
    r = osyr("app", "run", "gimp")
    check("app-not-found", r.get("code") == "APP_NOT_FOUND" and "box install gimp" in r.get("hint", ""), r)
    r = osyr("app", "run", "vlc", "missing.mp4")
    check("app-missing-file", r.get("code") == "APP_NO_SUCH_FILE", r)
    r = osyr("app", "run", "viewer", "photo.png", "--wait", "1")
    check("app-run-system", r.get("ok") and r["data"]["where"] == "system", r)
    r = osyr("app", "run", "foot")
    check("terminal-not-an-app", r.get("code") == "APP_NOT_FOUND", r)

    # A program that only knows X11 and finds no X server (the session has none): the result says
    # so plainly, for the assistant to tell
    osyr("box", "install", "xeyes")
    r = osyr("app", "run", "xeyes", "--wait", "2")
    check("app-needs-x11", r.get("code") == "APP_NEEDS_X11" and "no X server" in r.get("hint", "")
          and "box search" in r["hint"], r)
    check("blender-message-is-x11", subprocess.run([sys.executable, "-B", "-c", "from osyr import app\nimport sys\n"
          "sys.exit(0 if app.NEEDS_X11.search(\"GHOST: failed to initialize display for back-end(s): ['X11']\\n"
          "  'X11': unable to open a display!\") else 1)"], env=ENV, cwd=HOME).returncode == 0)
    # With a session that has X11 the program gets DISPLAY, and the engine is told the session's own
    r = osyr("app", "run", "xeyes", "--wait", "2", env={"DISPLAY": ":0"})
    last = next((c for c in reversed(calls()) if c[0] == "exec" and "/usr/bin/xeyes" in c), [])
    check("display-passed", "DISPLAY=:0" in last and "no X server" not in r.get("hint", ""), (r, last))
    # A box made before Xwayland (no X11 mount, which cannot be added to a box that exists): the
    # error says to upgrade it, and nothing is deleted
    box = json.load(open(os.path.join(STATE, "box.json")))
    box["x11"] = False
    json.dump(box, open(os.path.join(STATE, "box.json"), "w"))
    r = osyr("app", "run", "xeyes", "--wait", "2", env={"DISPLAY": ":0"})
    check("old-box-says-upgrade", r.get("code") == "APP_NEEDS_X11" and "osyr box upgrade" in r.get("hint", ""), r)
    r = osyr("box", "status")
    check("old-box-status", r["data"]["x11"] is False and r["data"]["created"], r)
    # The upgrade that fails leaves the old box where it was, with its programs
    open(os.path.join(STATE, "fail-create-from-saved"), "w").close()
    r = osyr("box", "upgrade")
    box = json.load(open(os.path.join(STATE, "box.json")))
    check("upgrade-failure-restores", r.get("code") == "BOX_UPGRADE_FAILED" and box["x11"] is False
          and "xeyes" in box["packages"] and not os.path.exists(os.path.join(STATE, "box-old.json")), (r, box))
    os.unlink(os.path.join(STATE, "fail-create-from-saved"))
    # The upgrade: saved as an image, made again with the mount, programs kept, the old one deleted last
    n = len(calls())
    r = osyr("box", "upgrade")
    box = json.load(open(os.path.join(STATE, "box.json")))
    names = [c[0] for c in calls()[n:]]
    check("upgrade", r.get("ok") and r["data"]["upgraded"] is True and box["x11"] is True and "xeyes" in box["packages"]
          and not os.path.exists(os.path.join(STATE, "box-old.json")), (r, box))
    check("upgrade-order", names.index("commit") < names.index("rename") < names.index("create") < names.index("start")
          < len(names) - 1 - names[::-1].index("rm"), names)
    r = osyr("box", "upgrade")
    check("upgrade-up-to-date", r.get("ok") and r["data"]["upgraded"] is False, r)
    osyr("box", "remove", "xeyes")

    # A box made before layouts (its label is missing, as in one made by the version before) is made
    # again by the next ordinary command, keeping its programs; one with the current layout is not
    box = json.load(open(os.path.join(STATE, "box.json")))
    check("current-layout-not-remade", box["layout"] == "1")
    box["layout"] = ""
    box["packages"].append("hello-marker")
    json.dump(box, open(os.path.join(STATE, "box.json"), "w"))
    n = len(calls())
    r = osyr("box", "run", "hello")
    names = [c[0] for c in calls()[n:]]
    box = json.load(open(os.path.join(STATE, "box.json")))
    check("old-layout-remade", r.get("ok") and box["layout"] == "1" and "hello-marker" in box["packages"] and box["running"]
          and "hello" in box["packages"] and "commit" in names and names.index("commit") < names.index("create")
          and not os.path.exists(os.path.join(STATE, "box-old.json")) and osyr("box", "list")["data"]["programs"] == ["hello", "vlc"],
          (r, names, box))
    n = len(calls())
    r = osyr("box", "run", "hello")
    check("layout-current-left-alone", r.get("ok") and not any(c[0] in ("commit", "create") for c in calls()[n:]), calls()[n:])
    # An older box whose remaking fails stays as it was (its programs too), and the command says so
    box["layout"] = ""
    json.dump(box, open(os.path.join(STATE, "box.json"), "w"))
    open(os.path.join(STATE, "fail-create-from-saved"), "w").close()
    r = osyr("box", "run", "hello")
    box = json.load(open(os.path.join(STATE, "box.json")))
    check("old-layout-remake-failure-restores", r.get("code") == "BOX_UPGRADE_FAILED" and box["layout"] == ""
          and "hello-marker" in box["packages"] and not os.path.exists(os.path.join(STATE, "box-old.json")), (r, box))
    os.unlink(os.path.join(STATE, "fail-create-from-saved"))
    r = osyr("box", "upgrade")
    check("upgrade-by-hand-old-layout", r.get("ok") and r["data"]["upgraded"] is True
          and json.load(open(os.path.join(STATE, "box.json")))["layout"] == "1", r)

    # Removing, and deleting the box (asks first)
    r = osyr("box", "remove", "ffmpeg")
    check("remove-not-installed", r.get("code") == "BOX_NOT_INSTALLED", r)
    r = osyr("box", "remove", "vlc")
    check("remove", r.get("ok") and osyr("box", "list")["data"] == {"programs": ["hello"], "applications": []}, r)
    r = osyr("box", "update")
    check("update", r.get("ok") and r["data"]["upgraded"] == 3, r)
    r = osyr("box", "reset")
    check("reset-asks", r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm") and os.path.exists(os.path.join(STATE, "box.json")), r)
    r = osyr("box", "reset", "--confirm", r.get("confirm") or "x")
    check("reset", r.get("ok") and not os.path.exists(os.path.join(STATE, "box.json"))
          and osyr("box", "list")["data"]["programs"] == [], r)

    print(f"{count[0] - len(failed)}/{count[0]} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
