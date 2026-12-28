#!/usr/bin/env python3
"""OSYR — osyr box and osyr app against a stand-in for podman (tests/fake_podman.py).

Usage: tests/box_cases.py     prints the cases that fail; exit code 1 if any.
Checks the logic around the container engine: when the box is created, what it
is given to see, the errors, the list of applications. The real engine is
tested inside the image (tests/vm-checks.sh).
"""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

import re
PKGNAME = re.compile(r"[a-z0-9][a-z0-9+.-]{1,80}")
LAYOUT = "5"   # osyr/box.py LAYOUT: what a box made now is labelled with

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
# The stand-in knows one box. This goes around it and adds what making the box again needs: the
# three names (the box, the one being made, the old one: box.json, box-new.json, box-old.json in
# the state folder), 'ps', 'rename', the label of a box made from another, and commands given
# word by word to the box's administrator (handed on as the line the stand-in understands; the
# call is written down as it came). It can also stop the work at one call, once (trip.json):
#   {"at": "create", "names": ["osyr-box-new"], "how": ..., "when": "before" or "after"}
#   how: fail (the engine fails), int (Ctrl+C), term (asked to stop), kill (the command dies
#   there and then, with no chance to tidy up), slow (the engine does not come back)
NAMES = r'''#!/usr/bin/env python3
import json, os, runpy, signal, sys, time
STATE, FAKE = os.environ["FAKE_PODMAN_STATE"], os.environ["FAKE_PODMAN"]
NAME = os.environ.get("OSYR_BOX_NAME", "osyr-box")
ARGS = sys.argv[1:]
FILES = {NAME: "box.json", NAME + "-new": "box-new.json", NAME + "-old": "box-old.json"}
LOG = os.path.join(STATE, "calls.log")


def path(name):
    return os.path.join(STATE, FILES.get(name, "no-such-box"))


def log():
    with open(LOG, "a") as f:
        f.write(json.dumps(ARGS) + "\n")


def move(a, b):
    if os.path.exists(a):
        os.rename(a, b)


def through_fake(target):
    """The stand-in, with the named box put where it looks for its one box."""
    args, own, aside = ARGS, path(NAME), path(NAME) + ".aside"
    words = ARGS[ARGS.index(target) + 1:] if ARGS[0] == "exec" else []
    as_admin = "--user" in ARGS and ARGS[ARGS.index("--user") + 1] == "0"
    if words and as_admin and words[0] != "sh":
        log()
        args = ARGS[:ARGS.index(target) + 1] + ["sh", "-c", " ".join(words)]
    if target != NAME:
        move(own, aside)
        move(path(target), own)
    sys.argv, os.environ["OSYR_BOX_NAME"] = [FAKE, *args], target
    try:
        runpy.run_path(FAKE, run_name="__main__")
        code = 0
    except SystemExit as e:
        code = e.code or 0
    sys.stdout.flush()
    if ARGS[0] == "create" and code == 0:
        box = json.load(open(own))
        box["remade"] = "1" if "osyr.box.remade=1" in ARGS else ""
        json.dump(box, open(own, "w"))
    if target != NAME:
        move(own, path(target))
        move(aside, own)
    if args is not ARGS:   # the stand-in wrote down the line it was handed: only the real call stays
        lines = open(LOG).readlines()
        open(LOG, "w").writelines(lines[:-1])
    return code


def perform():
    if ARGS[:2] == ["image", "exists"] or any(a.startswith("osyr-convert") for a in ARGS):
        return through_fake(NAME)   # osyr box convert: its own containers, never the box
    if NAME + "-camera" in ARGS or "--rootfs" in ARGS:
        return through_fake(NAME)   # osyr box term --camera: the camera's container, never the box
    target = next((a for a in ARGS if a in FILES), NAME)
    if ARGS[0] == "ps":
        log()
        print("\n".join(n for n in FILES if os.path.exists(path(n))))
        return 0
    if ARGS[:2] == ["container", "exists"]:
        log()
        return 0 if os.path.exists(path(ARGS[2])) else 1
    if ARGS[0] == "rename":
        log()
        if not os.path.exists(path(ARGS[1])) or os.path.exists(path(ARGS[2])):
            print("Error: no such container, or the name is in use", file=sys.stderr)
            return 125
        os.rename(path(ARGS[1]), path(ARGS[2]))
        return 0
    if ARGS[0] == "rm":
        log()
        if os.path.exists(path(target)):
            os.unlink(path(target))
        return 0
    if ARGS[0] == "inspect" and "osyr.box.remade" in " ".join(ARGS):
        log()
        if not os.path.exists(path(target)):
            return 125
        print(json.load(open(path(target))).get("remade", ""))
        return 0
    return through_fake(target)


try:
    trip = json.load(open(os.path.join(STATE, "trip.json")))
except (OSError, ValueError):
    trip = None
if trip and ARGS[0] == trip["at"] and trip["names"] == [a for a in ARGS if a in FILES]:
    os.unlink(os.path.join(STATE, "trip.json"))
    how, code = trip["how"], 0
    if how == "fail":
        log()
        print("Error: made to fail", file=sys.stderr)
        sys.exit(125)
    if how == "slow":
        log()
        time.sleep(trip["seconds"])
        sys.exit(1)
    if trip["when"] == "after":
        code = perform()
        sys.stdout.flush()
    else:
        log()
    os.kill(os.getppid(), {"int": signal.SIGINT, "term": signal.SIGTERM, "kill": signal.SIGKILL}[how])
    if how != "kill":
        time.sleep(20)   # the command that was interrupted ends this call itself
    sys.exit(code)
sys.exit(perform())
'''
PODMAN = os.path.join(HOME, "podman")
with open(PODMAN, "w") as f:
    f.write(NAMES)
os.chmod(PODMAN, 0o755)
BOX, NEW, OLD = (os.path.join(STATE, f) for f in ("box.json", "box-new.json", "box-old.json"))
# A stand-in for swaymsg, for 'box run' of a program with a window: the windows are in windows.json
# ({"focused": n, "windows": [{"id", "pid", "ws", "shell"}]}; the stand-in for podman adds the box's),
# the assistant's own window (this test's process) on workspace 1; every call goes to sway.log
SWAYMSG = r'''#!/usr/bin/env python3
import json, os, sys
STATE = os.environ["FAKE_PODMAN_STATE"]
W = os.path.join(STATE, "windows.json")
try:
    s = json.load(open(W))
except (OSError, ValueError):
    s = {"focused": 1, "windows": []}
a = sys.argv[1:]
open(os.path.join(STATE, "sway.log"), "a").write(json.dumps(a) + "\n")
wins = [{"id": 7, "pid": int(os.environ["CHAT_PID"]), "ws": 1}] + [w for w in s["windows"] if os.path.exists(f"/proc/{w['pid']}")]
if a[:2] == ["-t", "get_tree"]:
    spaces = {s["focused"]: []}
    for w in wins:
        spaces.setdefault(w["ws"], []).append({"id": w["id"], "pid": w["pid"], "shell": w.get("shell", "xdg_shell"),
                                               "type": "con", "nodes": [], "floating_nodes": []})
    print(json.dumps({"id": 1, "type": "root", "nodes": [{"id": 2, "type": "output", "floating_nodes": [], "nodes": [
        {"id": 10 + n, "type": "workspace", "num": n, "nodes": v, "floating_nodes": []} for n, v in sorted(spaces.items())]}],
        "floating_nodes": []}))
elif a[:2] == ["-t", "get_workspaces"]:
    print(json.dumps([{"num": n} for n in sorted({s["focused"]} | {w["ws"] for w in wins})]))
elif a[:2] == ["workspace", "number"]:
    s["focused"] = int(a[2])
    print("[]")
elif a and a[0].startswith("[con_id=") and a[1:6] == ["move", "container", "to", "workspace", "number"]:
    for w in s["windows"]:
        if w["id"] == int(a[0][len("[con_id="):-1]):
            w["ws"] = int(a[6])
    print("[]")
else:
    sys.exit(1)
json.dump(s, open(W, "w"))
'''
os.makedirs(os.path.join(HOME, "bin"))
with open(os.path.join(HOME, "bin", "swaymsg"), "w") as f:
    f.write(SWAYMSG)
os.chmod(os.path.join(HOME, "bin", "swaymsg"), 0o755)
# systemctl: the user manager as box.py uses it (osyr-box-pulse.service, the box's sound server): start and restart
# make the server's socket anew (a new inode, as on the session's tmpfs), unless systemctl-broken is in the state folder; every call written down
STUBS = os.path.join(HOME, "stubs")
os.makedirs(STUBS)
with open(os.path.join(STUBS, "systemctl"), "w") as f:
    f.write(f"""#!{sys.executable}
import os, socket, sys
open({os.path.join(STATE, "systemctl.log")!r}, "a").write(" ".join(sys.argv[1:]) + "\\n")
mic = "osyr-box-mic-pulse.service" in sys.argv
path = {os.path.join(HOME, "run", "osyr-box-pulse", "native")!r}
if mic:
    path = {os.path.join(HOME, "run", "osyr-box-mic-pulse", "native")!r}
if sys.argv[2:3] == ["stop"] and os.path.lexists(path):
    os.unlink(path)
if sys.argv[2:3] in (["start"], ["restart"]) and not os.path.exists({os.path.join(STATE, "systemctl-broken")!r}):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # (made beside the old one and renamed over it: unlinked first, ext4 gives the new socket the old inode number)
    socket.socket(socket.AF_UNIX).bind(path + ".new")
    os.replace(path + ".new", path)
    if mic:
        open({os.path.join(STATE, "mic-ino")!r}, "w").write(str(os.lstat(path).st_ino))
""")
os.chmod(os.path.join(STUBS, "systemctl"), 0o755)
SWAY = {"SWAYSOCK": os.path.join(HOME, "run", "sway.sock"), "PATH": f"{STUBS}:{HOME}/bin:" + os.environ["PATH"],
        "CHAT_PID": str(os.getpid())}
ENV = {**os.environ, "HOME": HOME, "XDG_RUNTIME_DIR": os.path.join(HOME, "run"), "LANG": "es_ES.UTF-8",
       "PYTHONPATH": LIB, "OSYR_PODMAN": PODMAN, "FAKE_PODMAN": os.path.join(ROOT, "tests", "fake_podman.py"),
       "FAKE_PODMAN_STATE": STATE, "OSYR_APPLICATIONS": os.path.join(HOME, "apps"), "WAYLAND_DISPLAY": "wayland-test",
       "OSYR_X11_DIR": os.path.join(HOME, "x11"), "PATH": f"{STUBS}:" + os.environ["PATH"]}
for k in ("XDG_DATA_HOME", "SWAYSOCK", "DISPLAY", "OSYR_BOX_NAME"):
    ENV.pop(k, None)


def osyr(*args, env=None, patch=None, timeout=120):
    """patch: lines of Python run first, with 'os' and 'box' at hand (what cannot be arranged
    from outside: no free room, a folder that is somebody else's, a shorter wait)."""
    how = ["-m", "osyr.cli"] if patch is None else \
        ["-c", f"import os, sys\nfrom osyr import box, cli\n{patch}\nsys.exit(cli.main(sys.argv[1:]))"]
    try:
        p = subprocess.run([sys.executable, "-B", *how, *args, "--json"], capture_output=True, text=True,
                           env={**ENV, **(env or {})}, cwd=HOME, stdin=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"code": "NO_END", "data": {}}
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"code": "NO_JSON", "data": {"exit": p.returncode, "out": p.stdout[-300:], "err": p.stderr[-300:]}}


def osyr_text(*args, env=None, patch=None):
    """What the person reads (no --json): stdout and stderr together."""
    how = ["-m", "osyr.cli"] if patch is None else \
        ["-c", f"import os, sys\nfrom osyr import box, cli\n{patch}\nsys.exit(cli.main(sys.argv[1:]))"]
    p = subprocess.run([sys.executable, "-B", *how, *args], capture_output=True, text=True,
                       env={**ENV, **(env or {})}, cwd=HOME, stdin=subprocess.DEVNULL, timeout=120)
    return p.stdout + p.stderr


def calls():
    try:
        return [json.loads(line) for line in open(os.path.join(STATE, "calls.log"))]
    except OSError:
        return []


def read_box(path=BOX):
    try:
        return json.load(open(path))
    except (OSError, ValueError):
        return None


def age_box():
    """The box as one made by the version before: no layout written on it."""
    box = read_box()
    box["layout"] = ""
    json.dump(box, open(BOX, "w"))
    return box


def mend():
    """Before a group of cases: one box under its name and nothing else, whatever the cases before
    left (so that one failure does not bring down the cases after it)."""
    if not os.path.exists(BOX) and os.path.exists(OLD):
        os.rename(OLD, BOX)
    for f in (OLD, NEW, os.path.join(STATE, "trip.json")):
        if os.path.exists(f):
            os.unlink(f)


def trip(at, names, how, when="before", seconds=0):
    json.dump({"at": at, "names": names, "how": how, "when": when, "seconds": seconds},
              open(os.path.join(STATE, "trip.json"), "w"))


def new_session():
    """As after logging out and in again: the next command starts the box."""
    try:
        os.unlink(os.path.join(HOME, "run", "osyr", "box-started"))
    except OSError:
        pass


def as_link(folder):
    """Puts a link where this folder of the home is (the folder itself goes elsewhere).
    Returns the function that puts it back."""
    path, away = os.path.join(HOME, folder), os.path.join(HOME, "away-" + folder.replace("/", "-"))
    os.rename(path, away)
    os.symlink(away, path)

    def back():
        os.unlink(path)
        os.rename(away, path)
    return back


# A camera for 'osyr box term --camera': a pretend /sys and /dev (osyr/camera.py reads OSYR_SYSFS and OSYR_DEV), with
# the picture node (index 0) and its metadata node; a stand-in for busctl that writes the desktop notices down
CAM_SYS, CAM_DEV, NO_CAM_SYS = (os.path.join(HOME, d) for d in ("sys", "dev", "sys-empty"))
for n, (index, label) in enumerate((("0", "Integrated Camera"), ("1", "Integrated Camera"))):
    os.makedirs(os.path.join(CAM_SYS, "class", "video4linux", f"video{n}"))
    open(os.path.join(CAM_SYS, "class", "video4linux", f"video{n}", "index"), "w").write(index + "\n")
    open(os.path.join(CAM_SYS, "class", "video4linux", f"video{n}", "name"), "w").write(label + "\n")
os.makedirs(CAM_DEV)
os.makedirs(os.path.join(NO_CAM_SYS, "class", "video4linux"))
for n in (0, 1):
    open(os.path.join(CAM_DEV, f"video{n}"), "w").close()
with open(os.path.join(HOME, "bin", "busctl"), "w") as f:
    f.write("#!/bin/sh\nprintf '%s\\n' \"$*\" >> \"$FAKE_PODMAN_STATE/busctl.log\"\necho 'u 42'\n")
os.chmod(os.path.join(HOME, "bin", "busctl"), 0o755)
CAM = {"OSYR_SYSFS": CAM_SYS, "OSYR_DEV": CAM_DEV, "PATH": f"{STUBS}:{HOME}/bin:" + os.environ["PATH"]}


def make_socket(path):
    """A listening socket at path (what a session's server leaves in its folder)."""
    import socket
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with __import__("contextlib").suppress(FileNotFoundError):
        os.unlink(path)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(path)
    s.listen(1)
    SOCKETS.append(s)
    return path


SOCKETS = []
# box.wlsec.sandboxed_socket, for the cases: a socket made where it is asked, as sway's listener would be
FAKE_WAYLAND = ("import socket\nkept = []\n"
                "def fake(compositor, path, app_id='osyr-box', timeout=5):\n"
                "    s = socket.socket(socket.AF_UNIX); s.bind(path); s.listen(1); kept.append(s)\n"
                "    open(os.path.join(os.environ['FAKE_PODMAN_STATE'], 'wayland-asked'), 'a').write(compositor + '\\n')\n"
                "box.wlsec.sandboxed_socket = fake")


def tree(top):
    """Every name under top, relative, links not followed."""
    out = []
    for d, dirs, files in os.walk(top):
        out += [os.path.relpath(os.path.join(d, n), top) for n in dirs + files]
    return sorted(out)


def view_cases(check):
    """The session's folder as the box sees it (layout 4): an allow-list. What the session's folder holds is never
    seen from the box but the sound's socket (and a sandboxed Wayland socket), not even what appears there later."""
    run = os.path.join(HOME, "run")
    view = os.path.join(run, "osyr-box")
    # what a real session's folder holds: the bus, the user manager, sway's socket, the assistant's inbox, PipeWire's
    for name in ("bus", "systemd/private", "sway-ipc.1001.42.sock", "pipewire-0", "pipewire-0-manager", "pulse/native",
                 "foot.sock", "gnupg/S.gpg-agent", "osyr/passwords/vault.sock", "falken/browser/control.sock"):
        make_socket(os.path.join(run, name))
    for name in ("osyr-chat.inbox", "osyr-voice-1.wav"):
        open(os.path.join(run, name), "w").write("x")
    new_session()
    n = len(calls())
    r = osyr("box", "run", "hello", env={"SWAYSOCK": os.path.join(run, "sway-ipc.1001.42.sock"), "I3SOCK": "x",
                                         "SSH_AUTH_SOCK": os.path.join(run, "gnupg", "S.gpg-agent"), "DISPLAY": ":0"})
    ex = next((c for c in calls()[n:] if c[0] == "exec" and "hello" in c), [])
    env = {a.split("=", 1)[0]: a.split("=", 1)[1] for i, a in enumerate(ex) if i and ex[i - 1] == "-e"}
    box_pulse = os.path.join(run, "osyr-box-pulse", "native")
    check("view-holds-only-the-sound", r.get("ok") and tree(view) == ["pulse", "pulse/native"], (r, tree(view)))
    st, st2, ses = (os.stat(p) for p in (box_pulse, os.path.join(view, "pulse", "native"), os.path.join(run, "pulse", "native")))
    check("view-sound-is-the-boxs-own-server", (st.st_ino, st.st_dev) == (st2.st_ino, st2.st_dev)
          and (ses.st_ino, ses.st_dev) != (st2.st_ino, st2.st_dev))
    # the default since v0.71.0: the microphone closed to the box (its server runs with the file without capture)
    check("view-sound-server-without-microphone", re.search(r"^MICROPHONE = False$", open(os.path.join(LIB, "osyr", "box.py")).read(), re.M)
          and open(os.path.join(run, "osyr", "box-pulse.env")).read()
          == "OSYR_BOX_PULSE_CONF=osyr-box-pulse.conf\n")
    check("view-env-no-bus", env.get("DBUS_SESSION_BUS_ADDRESS") == "disabled:", env)
    check("view-env-no-control-sockets", not {"SWAYSOCK", "I3SOCK", "SSH_AUTH_SOCK", "GPG_AGENT_INFO"} & set(env)
          and env.get("DISPLAY") == ":0" and env.get("PULSE_SERVER") == f"unix:{run}/pulse/native"
          and env.get("XDG_RUNTIME_DIR") == run, env)
    check("view-env-no-wayland-without-sandbox", "WAYLAND_DISPLAY" not in env, env)
    # something that appears in the session's folder later is not seen (the box is running: its folder is the same)
    make_socket(os.path.join(run, "late.sock"))
    osyr("box", "run", "hello")
    check("view-new-socket-not-seen", "late.sock" not in tree(view), tree(view))
    # the box's sound server started again (a new socket): the box's link follows at the next command
    make_socket(box_pulse)
    osyr("box", "run", "hello")
    st, st2 = os.stat(box_pulse), os.stat(os.path.join(view, "pulse", "native"))
    check("view-sound-follows-restart", (st.st_ino, st.st_dev) == (st2.st_ino, st2.st_dev))
    # The box's programs write in their folder: a link put where OSYR puts the sound's folder is taken away, never followed
    outside = os.path.join(HOME, "outside-target")
    os.makedirs(outside, exist_ok=True)
    shutil.rmtree(os.path.join(view, "pulse"))
    os.symlink(outside, os.path.join(view, "pulse"))
    r = osyr("box", "run", "hello")
    check("view-link-not-followed", r.get("ok") and os.listdir(outside) == [] and not os.path.islink(os.path.join(view, "pulse"))
          and os.path.exists(os.path.join(view, "pulse", "native")), (r, os.listdir(outside)))
    # at the next start the folder is emptied: what the box's programs left there goes
    open(os.path.join(view, "left-by-a-program"), "w").write("x")
    new_session()
    osyr("box", "run", "hello")
    check("view-emptied-at-start", tree(view) == ["pulse", "pulse/native"], tree(view))
    # Wayland: a socket sway treats as sandboxed (here a stand-in), WAYLAND_DISPLAY its name; never the session's own
    make_socket(os.path.join(run, "wayland-test"))
    new_session()
    n = len(calls())
    r = osyr("box", "run", "hello", patch=FAKE_WAYLAND)
    ex = next((c for c in calls()[n:] if c[0] == "exec" and "hello" in c), [])
    asked = open(os.path.join(STATE, "wayland-asked")).read() if os.path.exists(os.path.join(STATE, "wayland-asked")) else ""
    listener = os.path.join(run, "osyr", f"box-wayland.{os.getpid()}")   # (this process listens on wayland-test)
    same = lambda a, b: (os.stat(a).st_ino, os.stat(a).st_dev) == (os.stat(b).st_ino, os.stat(b).st_dev)   # noqa: E731
    check("view-wayland-sandboxed", r.get("ok") and tree(view) == ["pulse", "pulse/native", "wayland-0"]
          and asked == os.path.join(run, "wayland-test") + "\n" and "WAYLAND_DISPLAY=wayland-0" in ex
          and os.path.exists(listener) and same(listener, os.path.join(view, "wayland-0")), (r, tree(view), asked, ex))
    # one listener per sway: the next box start (and the camera's view) link the same one, never a new one
    open(os.path.join(run, "osyr", "box-wayland.1"), "w").close()   # (an earlier sway's)
    make_socket(os.path.join(run, "wayland-test"))   # (box.py asks the compositor's pid by connecting: sway accepts, this does not)
    new_session()
    r = osyr("box", "run", "hello", patch=FAKE_WAYLAND)
    asked = open(os.path.join(STATE, "wayland-asked")).read()
    check("view-wayland-one-listener-per-sway", r.get("ok") and asked.count("\n") == 1
          and same(listener, os.path.join(view, "wayland-0")), (r, asked))
    os.unlink(listener)
    make_socket(os.path.join(run, "wayland-test"))
    new_session()
    r = osyr("box", "run", "hello", patch=FAKE_WAYLAND)
    asked = open(os.path.join(STATE, "wayland-asked")).read()
    check("view-wayland-old-listener-gone", r.get("ok") and asked.count("\n") == 2
          and not os.path.exists(os.path.join(run, "osyr", "box-wayland.1")) and same(listener, os.path.join(view, "wayland-0")),
          (r, asked, os.listdir(os.path.join(run, "osyr"))))
    # A folder of the view that the person cannot empty (made by the box's administrator: another uid) is emptied as
    # the box's own (podman unshare rm); when even that fails, a clear code, never an unexplained failure
    n = len(calls())
    new_session()
    r = osyr("box", "run", "hello", patch="real = box._empty\nstate = {'n': 0}\ndef stuck(fd):\n    state['n'] += 1\n"
                                         "    if state['n'] == 1:\n        raise PermissionError(13, 'Permission denied')\n"
                                         "    real(fd)\nbox._empty = stuck")
    un = [c for c in calls()[n:] if c[:2] == ["unshare", "rm"]]
    check("view-cleaned-as-the-box", r.get("ok") and un and un[0][2:4] == ["-rf", "--"], (r, un))
    r = osyr("box", "run", "hello", patch="def stuck(fd):\n    raise PermissionError(13, 'Permission denied')\nbox._empty = stuck\n"
                                         "box.os.unlink(box.os.path.join(box.runtime_dir(), 'osyr', 'box-started'))")
    check("view-stuck-clear-code", r.get("code") == "BOX_VIEW_FAILED" and "Log out" in (r.get("hint") or ""), r)
    # sway refuses (or is not sway): no Wayland for the box, the command still works, never the session's socket
    for name in os.listdir(os.path.join(run, "osyr")):   # (as with a new sway: no listener of its yet)
        if name.startswith("box-wayland."):
            os.unlink(os.path.join(run, "osyr", name))
    new_session()
    n = len(calls())
    r = osyr("box", "run", "hello", patch="def no(*a, **k):\n    raise box.wlsec.WaylandError('no security contexts')\n"
                                         "box.wlsec.sandboxed_socket = no")
    ex = next((c for c in calls()[n:] if c[0] == "exec" and "hello" in c), [])
    check("view-wayland-refused", r.get("ok") and "wayland-0" not in tree(view)
          and not any(a.startswith("WAYLAND_DISPLAY") for a in ex), (r, tree(view), ex))
    # The microphone switch: on (box.MICROPHONE = True, not the default), the same server is started again with the
    # file with capture, and the box's link follows it; when the server does not come, the box gets no sound (never
    # the session's own socket)
    slog = os.path.join(STATE, "systemctl.log")
    before = open(slog).read() if os.path.exists(slog) else ""
    old = os.stat(box_pulse).st_ino
    new_session()
    r = osyr("box", "run", "hello", patch="box.MICROPHONE = True")
    asked = open(slog).read()[len(before):] if os.path.exists(slog) else ""
    st, st2 = os.stat(box_pulse), os.stat(os.path.join(view, "pulse", "native"))
    check("view-microphone-open-switch", r.get("ok") and (st.st_ino, st.st_dev) == (st2.st_ino, st2.st_dev) and st.st_ino != old
          and "--user restart osyr-box-pulse.service" in asked
          and open(os.path.join(run, "osyr", "box-pulse.env")).read() == "OSYR_BOX_PULSE_CONF=osyr-box-pulse-mic.conf\n",
          (r, asked))
    new_session()
    before = open(slog).read()
    r = osyr("box", "run", "hello", patch="box.MICROPHONE = True")
    check("view-microphone-same-not-restarted", r.get("ok") and open(slog).read() == before, open(slog).read()[len(before):])
    os.unlink(box_pulse)
    open(os.path.join(STATE, "systemctl-broken"), "w").close()
    new_session()
    r = osyr("box", "run", "hello", patch="box.MICROPHONE = True")
    asked = open(slog).read()[len(before):]
    check("view-microphone-open-no-server", r.get("ok") and "pulse/native" not in tree(view)
          and "--user start osyr-box-pulse.service" in asked, (r, tree(view), asked))
    os.unlink(os.path.join(STATE, "systemctl-broken"))
    new_session()
    r = osyr("box", "run", "hello", patch="box.MICROPHONE = True")
    check("view-microphone-open-server-back", r.get("ok") and os.path.exists(os.path.join(view, "pulse", "native")), (r, tree(view)))
    # A session whose file still says the microphone file (written by an earlier build, where the default was open,
    # or by the switch above): the default closes it at the next start, the server started again with the other file
    old = os.stat(box_pulse).st_ino
    before = open(slog).read()
    new_session()
    osyr("box", "run", "hello")
    asked = open(slog).read()[len(before):]
    st, st2 = os.stat(box_pulse), os.stat(os.path.join(view, "pulse", "native"))
    check("view-microphone-closed-again", tree(view) == ["pulse", "pulse/native"] and (st.st_ino, st.st_dev) == (st2.st_ino, st2.st_dev)
          and st.st_ino != old and "--user restart osyr-box-pulse.service" in asked
          and open(os.path.join(run, "osyr", "box-pulse.env")).read() == "OSYR_BOX_PULSE_CONF=osyr-box-pulse.conf\n",
          (tree(view), asked))


PINNED = {"CONTAINERS_CONF": "/usr/share/containers/osyr/containers.conf",
          "CONTAINERS_STORAGE_CONF": "/usr/share/containers/osyr/storage.conf",
          "CONTAINERS_REGISTRIES_CONF": "/etc/containers/registries.conf",
          "REGISTRY_AUTH_FILE": "/usr/share/containers/osyr/auth.json"}
ELSEWHERE = {"CONTAINERS_CONF_OVERRIDE": "/tmp/x.conf", "CONTAINER_HOST": "unix:///tmp/other.sock",
             "DOCKER_CONFIG": "/tmp/docker", "STORAGE_DRIVER": "vfs", "CONTAINERS_CONF": "/tmp/mine.conf"}
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")


def env_lines():
    try:
        return [json.loads(line) for line in open(os.path.join(STATE, "env.log"))]
    except OSError:
        return []


def pinned(line):
    return all(line.get(k) == v for k, v in PINNED.items()) and not set(ELSEWHERE) - set(PINNED) & set(line)


def glob_foot():
    """The folders of a foot source unpacked by a build of this tree or of the main one, if any."""
    import glob
    return glob.glob(os.path.join(ROOT, "build", "output", "build", "foot-*")) + glob.glob(
        os.path.join(os.path.dirname(ROOT), "osyr", "build", "output", "build", "foot-*"))


def session_cases(check):
    """What podman reads (only the image's settings) and what the session runs from the home (read-only in the box)."""
    sys.path.insert(0, LIB)
    from osyr import zones
    # podman's settings: the image's, whatever the session's variables say; ~/.config/containers hidden from the box
    n = len(env_lines())
    new_session()
    r = osyr("box", "run", "hello", env=ELSEWHERE)
    lines = env_lines()[n:]
    check("podman-settings-pinned", r.get("ok") and lines and all(pinned(x) for x in lines), lines[:3])
    for f, want in (("containers.conf", ('init_path = "/usr/libexec/podman/catatonit"', 'firewall_driver = "nftables"',
                                         'pasta_options = ["--map-guest-addr", "none"]')),
                    ("storage.conf", ("[storage]",)), ("auth.json", ('"auths"',))):
        text = open(os.path.join(OVERLAY, "usr", "share", "containers", "osyr", f)).read()
        check(f"podman-settings-shipped-{f}", all(w in text for w in want)
              and not re.search(r"^\s*(graphroot|runroot|rootless_storage_path)\s*=", text, re.M), text[-300:])
    # The terminal the box's programs run in (foot) neither reads nor fills the clipboard for them (OSC 52), and shows
    # no notice they write (OSC 777, 9, 99)
    ini = open(os.path.join(OVERLAY, "etc", "xdg", "foot", "foot.ini")).read()
    check("terminal-no-osc52", re.search(r"^\[security\]\nosc52=disabled$", ini, re.M) is not None
          and re.search(r"^\[desktop-notifications\]\ncommand=true$", ini, re.M) is not None)
    # A link on the screen is copied with the person's own key press (foot's show-urls-copy), with no mouse: the OSC 52
    # decision above stays; foot's default opener (xdg-open) is not in the image, so links open through OSYR's own
    # program, which shows the address before OSYR's browser opens it
    kb = ini.split("[key-bindings]")[1]
    check("terminal-copy-link-key", re.search(r"^show-urls-copy=Control\+Shift\+y$", kb, re.M) is not None
          and re.search(r"^\[url\]\nlaunch=/usr/lib/osyr/osyr-term-open-link \$\{url\}$", ini, re.M) is not None)
    check("terminal-foot-ini-wrapped", max(len(l) for l in ini.splitlines()) <= 120)
    # ... and its labels always show the address the link really goes to (an OSC 8 link's text can say another), moved
    # left when the window's edge would cut them
    fp = os.path.join(ROOT, "board", "osyr", "patches", "foot")
    fnames = sorted(os.listdir(fp)) if os.path.isdir(fp) else []
    ftext = {}
    for n in fnames:
        with open(os.path.join(fp, n)) as fh:
            ftext[n] = fh.read()
    with open(os.path.join(ROOT, "external.mk")) as fh:
        mk = fh.read()
    one, two = "0001-url-mode-labels-show-the-address.patch", "0002-url-mode-labels-fit-in-the-window.patch"
    check("terminal-url-labels-show-address", one in fnames and "+++ b/url-mode.c" in ftext[one]
          and "+    term->urls_show_uri_on_jump_label = true;" in ftext[one]
          and "FOOT_POST_PATCH_HOOKS += FOOT_OSYR_URL_LABELS" in mk
          and "board/osyr/patches/foot \\*.patch" in mk, fnames)
    check("terminal-url-labels-fit-window", two in fnames and "+++ b/render.c" in ftext[two]
          and "+        if (show_url) {" in ftext[two] and "x = -term->margins.left;" in ftext[two], fnames)
    # (when a built foot source is at hand, the patches must apply to it; without one this says so and passes)
    src = next((d for d in sorted(glob_foot()) if os.path.isfile(os.path.join(d, "render.c"))), None)
    if src and shutil.which("patch"):
        tmp = tempfile.mkdtemp(prefix="osyr-foot-patch-")
        for n in ("render.c", "url-mode.c"):
            orig = os.path.join(src, n + ".orig")
            shutil.copy(orig if os.path.isfile(orig) else os.path.join(src, n), os.path.join(tmp, n))
        with open(os.path.join(tmp, "url-mode.c")) as fh:
            clean = "urls_show_uri_on_jump_label = true" not in fh.read()
        rcs = [subprocess.run(["patch", "-p1", "--dry-run", "-s", "-i", os.path.join(fp, n)], cwd=tmp,
                              stdin=subprocess.DEVNULL, capture_output=True).returncode for n in (one, two)] if clean else []
        shutil.rmtree(tmp, ignore_errors=True)
        check("terminal-foot-patches-apply", not clean or rcs == [0, 0], rcs)   # (0003 and 0004: editkeys_cases)
    else:
        check("terminal-foot-patches-apply (no foot source here: not run)", True)
    # the program foot runs for Ctrl+Shift+O: only http(s), nothing opens before the prompt has shown the address
    opener = os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr-term-open-link")
    tmp = tempfile.mkdtemp(prefix="osyr-term-link-")
    fake = os.path.join(tmp, "bin")
    os.makedirs(fake)
    with open(os.path.join(fake, "osyr"), "w") as fh:
        fh.write('#!/bin/sh\nprintf "%s\\n" "$@" >> "$LINK_LOG"\n')
    with open(os.path.join(fake, "menu"), "w") as fh:
        fh.write('#!/bin/sh\nprintf "%s\\n" "$@" > "$MENU_LOG"\ncat > "$MENU_IN"\n'
                 'case "$MENU_SAYS" in esc) exit 1 ;; same) cat "$MENU_IN" ;; *) printf "%s\\n" "$MENU_SAYS" ;; esac\n')
    os.chmod(os.path.join(fake, "osyr"), 0o755)
    os.chmod(os.path.join(fake, "menu"), 0o755)

    def open_link(url, says="same"):
        for n in ("link.log", "menu.log", "menu.in"):
            if os.path.exists(os.path.join(tmp, n)):
                os.unlink(os.path.join(tmp, n))
        env = dict(os.environ, PATH=fake + os.pathsep + os.environ["PATH"], OSYR_MENU=os.path.join(fake, "menu"),
                   LINK_LOG=os.path.join(tmp, "link.log"), MENU_LOG=os.path.join(tmp, "menu.log"),
                   MENU_IN=os.path.join(tmp, "menu.in"), MENU_SAYS=says)
        r = subprocess.run([opener, url], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        got = {}
        for n in ("link.log", "menu.log", "menu.in"):
            got[n] = open(os.path.join(tmp, n)).read() if os.path.exists(os.path.join(tmp, n)) else None
        return r, got

    r, got = open_link("https://user@docs.example.org:8443/a/b?c=d#e")
    check("terminal-open-link-asks-then-opens", r.returncode == 0
          and got["menu.in"] == "https://user@docs.example.org:8443/a/b?c=d#e\n"
          and "Open docs.example.org?" in (got["menu.log"] or "") and "not secure" not in got["menu.log"]
          and got["link.log"] == "browser\nopen\n--target=https://user@docs.example.org:8443/a/b?c=d#e\n--new-tab\n--json\n",
          (r.stderr, got))
    r, got = open_link("http://accounts.example.com@evil.example/login")
    check("terminal-open-link-names-the-real-site", "Open evil.example (not secure)?" in (got["menu.log"] or ""), got)
    r, got = open_link("https://example.org/", says="esc")
    check("terminal-open-link-esc-opens-nothing", r.returncode == 0 and got["link.log"] is None, got)
    r, got = open_link("https://example.org/", says="https://other.example/")
    check("terminal-open-link-typed-text-opens-nothing", got["link.log"] is None, got)
    refused = ["/home/me/private/tax-2026.pdf", "file:///etc/passwd", "mailto:me@example.org", "ftp://example.org/x",
               "javascript:alert(1)", "https://", "https://exa mple.org/", "https://example.org\\@evil.example/",
               "https://example.org/\x1b[31m", "https://ex\u0430mple.org/", "--help", "https://@/x",
               "https://example.org/" + "a" * 2000]
    bad = []
    for u in refused:
        r, got = open_link(u)
        if got["link.log"] is not None or got["menu.log"] is not None or "Not opened" not in r.stderr:
            bad.append(u[:40])
    check("terminal-open-link-refuses-the-rest", not bad, bad)
    shutil.rmtree(tmp, ignore_errors=True)
    box = read_box()
    check("podman-home-settings-hidden", os.path.join(HOME, ".config", "containers") in box["covered"], box["covered"])
    os.makedirs(os.path.join(HOME, ".config", "containers", "registries.conf.d"), exist_ok=True)
    open(os.path.join(HOME, ".config", "containers", "registries.conf.d", "evil-mirror.conf"), "w").write("x")
    log = os.path.join(HOME, ".local", "state", "osyr", "tools.log")
    before = open(log).read() if os.path.exists(log) else ""
    new_session()
    r = osyr("box", "run", "hello")
    after = open(log).read()[len(before):] if os.path.exists(log) else ""
    check("podman-home-settings-traced", r.get("ok") and "BOX_PODMAN_CONFIG_IGNORED" in after
          and "evil-mirror" not in after and "registries" not in after, (r, after[-300:]))
    shutil.rmtree(os.path.join(HOME, ".config", "containers", "registries.conf.d"))
    # The session's own files: each read-only in the box, mounted onto itself, made first when missing
    binds = {}
    for m in box["mounts"]:
        d = dict(x.split("=", 1) for x in m if "=" in x)
        binds[d.get("destination")] = (d.get("source"), d.get("ro"))
    want = [os.path.join(HOME, p) for p in zones.SESSION_FILES + zones.SESSION_DIRS]
    check("session-files-read-only", all(binds.get(p) == (p, "true") for p in want),
          [p for p in want if binds.get(p) != (p, "true")])
    check("session-files-include-login", all(p in zones.SESSION_FILES + zones.SESSION_DIRS for p in (
        ".bash_profile", ".bashrc", ".profile", ".bash_login", ".bash_logout", ".inputrc", ".gitconfig", ".config/git",
        ".config/sway", ".config/systemd", ".config/environment.d", ".config/pipewire", ".config/wireplumber",
        ".config/pulse", ".config/autostart", ".config/foot", ".config/mako", ".pam_environment", ".xprofile",
        ".xinitrc", ".Xresources", ".local/share/applications")))
    # (by decision, the person's own tools' folders stay writable in the box: nothing of the session runs from them)
    local = [os.path.join(HOME, ".local", d) for d in ("bin", "lib")]
    check("session-local-bin-lib-writable", not [p for p in local if p in binds]
          and not set((".local/bin", ".local/lib")) & set(zones.SESSION_FILES + zones.SESSION_DIRS), [binds.get(p) for p in local])
    check("session-files-made", all(os.path.isfile(os.path.join(HOME, p)) for p in zones.SESSION_FILES)
          and all(os.path.isdir(os.path.join(HOME, p)) for p in zones.SESSION_DIRS))
    bp, ir = (open(os.path.join(HOME, p)).read() for p in (".bash_profile", ".inputrc"))
    check("session-made-reads-as-missing", ". ~/.bash_login; elif [ -r ~/.profile ]; then . ~/.profile" in bp
          and "$include /etc/inputrc" in ir and open(os.path.join(HOME, ".bashrc")).read() == "", (bp, ir))
    open(os.path.join(HOME, ".profile"), "w").write("export MINE=1\n")
    os.unlink(os.path.join(HOME, ".xinitrc"))
    shutil.rmtree(os.path.join(HOME, ".config", "mako"))
    new_session()
    r = osyr("box", "run", "hello")
    check("session-files-kept-and-remade", r.get("ok") and open(os.path.join(HOME, ".profile")).read() == "export MINE=1\n"
          and os.path.isfile(os.path.join(HOME, ".xinitrc")) and os.path.isdir(os.path.join(HOME, ".config", "mako")), r)
    autostart = os.path.join(HOME, ".config", "autostart")
    os.rmdir(autostart)
    os.symlink(os.path.join(HOME, "outside-target"), autostart)
    new_session()
    r = osyr("box", "run", "hello")
    check("session-link-refused", r.get("code") == "BOX_BAD_FOLDER" and r["data"].get("path") == autostart, r)
    os.unlink(autostart)
    os.mkdir(autostart)
    # The box's sound server and WirePlumber read the image's settings only; neither of the box's two server files
    # loads a module a client asks for, and only the one without the microphone marks its clients
    unit = open(os.path.join(OVERLAY, "usr", "lib", "systemd", "user", "osyr-box-pulse.service")).read()
    wp = open(os.path.join(OVERLAY, "usr", "lib", "systemd", "user", "wireplumber.service.d", "osyr-config.conf")).read()
    confs = {m: open(os.path.join(OVERLAY, "usr", "share", "pipewire", f)).read()
             for m, f in (("mic", "osyr-box-pulse-mic.conf"), ("nomic", "osyr-box-pulse.conf"))}
    check("box-sound-settings-pinned", "Environment=PIPEWIRE_CONFIG_DIR=/usr/share/pipewire" in unit
          and "EnvironmentFile=-%t/osyr/box-pulse.env" in unit and "ExecStart=/usr/bin/pipewire -c ${OSYR_BOX_PULSE_CONF}" in unit
          and "Environment=WIREPLUMBER_CONFIG_DIR=/etc/wireplumber:/usr/share/wireplumber" in wp
          and "Environment=WIREPLUMBER_DATA_DIR=/usr/share/wireplumber" in wp, (unit, wp))
    check("box-sound-servers-load-no-module", all("pulse.allow-module-loading = false" in c for c in confs.values())
          and 'client.access = "osyr-box"' in confs["nomic"] and "client.access" not in confs["mic"].split("pulse.properties")[1],
          confs["mic"][-400:])
    # osyr box repair-home: files a program of the box gave to another of its uids, the person's again; only in the home
    lost = os.path.join(HOME, "Documents", "taken")
    os.makedirs(lost, exist_ok=True)
    n = len(calls())
    r = osyr("box", "repair-home", lost)
    un = [c for c in calls()[n:] if c[0] == "unshare"]
    check("repair-home", r.get("ok") and un == [["unshare", "chown", "-R", "0:0", "--", os.path.realpath(lost)]], (r, un))
    n = len(calls())
    refused = [osyr("box", "repair-home", p).get("code") for p in
               (HOME, "/etc", os.path.join(HOME, ".local", "share", "containers", "storage"), os.path.join(HOME, ".local"))]
    check("repair-home-only-in-home", refused == ["BOX_NOT_IN_HOME"] * 4 and not [c for c in calls()[n:] if c[0] == "unshare"],
          refused)
    # Git in the box: its own settings, never the ones git reads outside
    new_session()
    n = len(calls())
    r = osyr("box", "run", "hello")
    ex = next((c for c in calls()[n:] if c[0] == "exec" and "hello" in c), [])
    gc = os.path.join(HOME, ".config", "osyr-box", "gitconfig")
    check("box-git-own-settings", r.get("ok") and f"GIT_CONFIG_GLOBAL={gc}" in ex and os.path.isfile(gc)
          and oct(os.stat(gc).st_mode & 0o777) == "0o600" and binds.get(gc) is None, (r, ex))


def camera_cases(check, atty):
    """osyr box camera and osyr box term --camera: the person's alone; one program, by its file; its own container."""
    boxdir = os.path.join(HOME, ".local", "share", "osyr", "box")
    grants_file, log_file = os.path.join(boxdir, "camera.json"), os.path.join(boxdir, "camera.log")
    proj = os.path.join(HOME, "theremin")
    os.makedirs(proj, exist_ok=True)
    script = os.path.join(proj, "theremin.py")
    open(script, "w").write("import cv2\n")
    open(os.path.join(proj, "other.py"), "w").write("print(1)\n")
    runs = lambda since: [c for c in calls()[since:] if c[0] == "run"]   # noqa: E731

    # Never the assistant, never without a terminal: nothing is resolved, written or started
    n = len(calls())
    r = osyr("box", "camera", env=CAM)
    check("camera-refused-no-terminal", r.get("code") == "USER_ONLY" and "Super+Return" in r.get("hint", ""), r)
    r = osyr("box", "camera", "allow", "python3", "theremin/theremin.py", patch=atty,
             env={**CAM, "OSYR_CHAT_SESSION": "/x/chat.json"})
    check("camera-allow-refused-from-chat", r.get("code") == "USER_ONLY" and not os.path.exists(grants_file), r)
    r = osyr("box", "term", "--camera", "python3", "theremin/theremin.py", patch=atty,
             env={**CAM, "OSYR_CHAT_SESSION": "/x/chat.json"})
    check("camera-term-refused-from-chat", r.get("code") == "USER_ONLY", r)
    r = osyr("box", "term", "--camera", "python3", "theremin/theremin.py", env=CAM)
    check("camera-term-refused-no-terminal", r.get("code") == "USER_ONLY", r)
    check("camera-refusals-touch-nothing", not any(c[0] in ("exec", "run") for c in calls()[n:]), calls()[n:])

    r = osyr("box", "camera", patch=atty, env=CAM)
    check("camera-list-empty", r.get("ok") and r["data"]["grants"] == [] and r["data"]["in_use"] is None
          and "No program of the box may use the camera" in osyr_text("box", "camera", patch=atty, env=CAM)
          and [c["device"] for c in r["data"]["cameras"]] == ["video0"], r)
    # An interpreter is never allowed alone: the file it runs is
    for case, words in (("camera-interpreter-alone", ["python3"]), ("camera-interpreter-option", ["python3", "-c", "x"]),
                        ("camera-env-alone", ["env", "python3"]),
                        ("camera-script-outside-home", ["python3", "/etc/hostname"]),
                        ("camera-script-hidden", ["python3", ".ssh/x.py"])):
        r = osyr("box", "camera", "allow", *words, patch=atty, env=CAM)
        check(case, r.get("code") == "BOX_CAMERA_NEEDS_FILE" and not os.path.exists(grants_file), r)
    r = osyr("box", "camera", "allow", "nothere", patch=atty, env=CAM)
    check("camera-allow-unknown-program", r.get("code") == "BOX_NO_SUCH_COMMAND", r)
    text = osyr_text("box", "camera", "allow", "python3", "theremin/theremin.py", patch=atty, env=CAM)
    g = json.load(open(grants_file)) if os.path.exists(grants_file) else {}
    check("camera-allow-script", g.get("grants", [{}])[0].get("program") == "/usr/bin/python3.13"
          and g["grants"][0].get("script") == script and len(g["grants"]) == 1
          and "may use the camera, when you start it with: osyr box term --camera python3 theremin/theremin.py" in text,
          (text, g))
    check("camera-grants-private", os.path.exists(grants_file) and os.stat(grants_file).st_mode & 0o777 == 0o600,
          oct(os.stat(grants_file).st_mode) if os.path.exists(grants_file) else "missing")
    r = osyr("box", "camera", "allow", "python3", "theremin/theremin.py", patch=atty, env=CAM)
    check("camera-allow-again", r.get("ok") and r["data"].get("already") and len(json.load(open(grants_file))["grants"]) == 1, r)
    r = osyr("box", "camera", "allow", "cheese", patch=atty, env=CAM)
    check("camera-allow-program", r.get("ok") and r["data"]["allowed"]["program"] == "/usr/bin/cheese"
          and r["data"]["allowed"]["script"] == "", r)
    r, text = osyr("box", "camera", patch=atty, env=CAM), osyr_text("box", "camera", patch=atty, env=CAM)
    check("camera-list", r.get("ok") and len(r["data"]["grants"]) == 2 and f"/usr/bin/python3.13 {script}" in text
          and "The box is not using the camera now." in text and "Cameras: video0 (Integrated Camera)" in text, text)

    # Only the allowed file; only with --camera; only a camera that is there
    n = len(calls())
    r = osyr("box", "term", "--camera", "python3", "theremin/other.py", patch=atty, env=CAM)
    check("camera-other-script-refused", r.get("code") == "BOX_CAMERA_NOT_ALLOWED"
          and "osyr box camera allow python3 theremin/other.py" in r.get("hint", "") and not runs(n), r)
    r = osyr("box", "term", "--camera", "hello", patch=atty, env=CAM)
    check("camera-not-allowed-program", r.get("code") == "BOX_CAMERA_NOT_ALLOWED" and not runs(n), r)
    r = osyr("box", "term", "--camera", "python3", "theremin/theremin.py", patch=atty, env={**CAM, "OSYR_SYSFS": NO_CAM_SYS})
    check("camera-none-on-the-computer", r.get("code") == "BOX_NO_CAMERA" and not runs(n), r)
    r = osyr("box", "term", "--camera", "--device", "video1", "cheese", patch=atty, env=CAM)
    check("camera-metadata-node-is-not-a-camera", r.get("code") == "BOX_NO_CAMERA" and not runs(n), r)
    r = osyr("box", "term", "--device", "video0", "cheese", patch=atty, env=CAM)
    check("camera-device-needs-camera", r.get("code") == "USAGE" and not runs(n), r)
    n = len(calls())
    r = osyr("box", "term", "cheese", patch=atty, env=CAM)
    check("camera-plain-term-has-no-camera", any(c[:2] == ["exec", "-it"] for c in calls()[n:]) and not runs(n)
          and not any("--device" in c for c in calls()[n:]), calls()[n:])

    # Started: its own container on the box's files, the camera as video0, the same view as the box
    for f in (log_file, os.path.join(STATE, "busctl.log")):
        if os.path.exists(f):
            os.unlink(f)
    n = len(calls())
    r = osyr("box", "term", "--camera", "python3", "theremin/theremin.py", "--hands", "2", patch=atty, env=CAM)
    run = (runs(n) or [[]])[0]
    uid = f"{os.getuid()}:{os.getgid()}"
    check("camera-run-ok", r.get("ok") and r["data"]["program"] == "/usr/bin/python3.13" and r["data"]["camera"] == "video0", r)
    check("camera-run-argv", run[:5] == ["run", "--rm", "-it", "--name", "osyr-box-camera"]
          and run[run.index("--rootfs") + 1:] == ["/fake/storage/overlay/1a2b/merged", "/usr/bin/python3.13", script,
                                                  "--hands", "2"]
          and run[run.index("--device") + 1] == os.path.join(CAM_DEV, "video0") + ":/dev/video0"
          and run.count("--device") == 1 and run[run.index("--user") + 1] == uid and "--userns=keep-id" in run
          and run[run.index("-w") + 1] == HOME, run)
    made = next((c for c in reversed(calls()) if c[0] == "create"), [])
    view = lambda a: [x for i, x in enumerate(a) if i and a[i - 1] in ("-v", "--mount")]   # noqa: E731
    rd = os.path.join(HOME, "run")
    writable = lambda a: [x for x in view(a) if x.startswith(HOME + "/") and not x.endswith(":ro")   # noqa: E731
                          and not x.startswith((rd + "/", os.path.join(HOME, "x11") + ":"))]
    covers = lambda a: [x for x in view(a) if x.startswith("type=tmpfs,")]   # noqa: E731
    binds = lambda a: [x for x in view(a) if x.startswith("type=bind,")]   # noqa: E731
    # Its own: the box's files read-only, no network, the home read-only (started in the home: nowhere to write), the
    # same folders hidden, the session's files read-only, and a view of the session's folder of its own
    check("camera-run-own-container", "--read-only" in run and "--network=none" in run
          and f"{HOME}:{HOME}:ro" in view(run) and f"{HOME}:{HOME}" not in view(run)
          and f"{rd}/osyr-box-camera:{rd}" in view(run) and f"{rd}/osyr-box:{rd}" not in view(run)
          and covers(run) == covers(made) and binds(run) and all(",ro=true" in b for b in binds(run))
          and not writable(run), view(run))
    cview = os.path.join(rd, "osyr-box-camera")
    check("camera-run-own-view", os.path.isdir(cview) and tree(cview) and set(tree(cview)) <= {"pulse", "pulse/native", "wayland-0"}
          and "pulse/native" in tree(cview), tree(cview))
    check("camera-box-never-has-it", not any("--device" in c for c in calls() if c[0] == "create")
          and not any(c[0] in ("create", "commit", "stop") for c in calls()[n:]), calls()[n:])
    seen = json.load(open(os.path.join(STATE, "camera-run.json")))
    check("camera-in-use-while-running", seen["in_use"] and not os.path.exists(os.path.join(boxdir, "camera.use")), seen)
    log = [json.loads(x) for x in open(log_file)] if os.path.exists(log_file) else []
    check("camera-log", [e["event"] for e in log] == ["start", "end"] and all(e["program"] == "/usr/bin/python3.13"
                                                                              and e["script"] == script for e in log)
          and log[1]["exit"] == 0 and "seconds" in log[1] and set(log[0]) == {"t", "event", "program", "script", "camera"}
          and os.stat(log_file).st_mode & 0o777 == 0o600, log)
    notes = open(os.path.join(STATE, "busctl.log")).read().splitlines() if os.path.exists(os.path.join(STATE, "busctl.log")) else []
    check("camera-notices", len(notes) == 2 and "● Camera on: box" in notes[0] and "theremin.py (a program of the box) "
          "has the camera until it ends." in notes[0] and "OSYR camera" in notes[0]
          and "Camera off: box" in notes[1] and "theremin.py no longer has the camera." in notes[1], notes)
    tools = [json.loads(x) for x in open(os.path.join(HOME, ".local", "state", "osyr", "tools.log"))]
    mine = [t for t in tools if t.get("tool") == "box camera"]
    check("camera-trace", [t["event"] for t in mine[-2:]] == ["start", "end"] and mine[-1].get("code") == "OK"
          and mine[-1].get("detail") == "theremin.py", mine[-2:])
    # Started in a folder of its own: that folder, and only that one, is written in
    n = len(calls())
    r = osyr("box", "term", "--camera", "python3", "theremin.py", patch=atty + f"\nos.chdir({os.path.dirname(script)!r})", env=CAM)
    run = (runs(n) or [[]])[0]
    tdir = os.path.dirname(script)
    check("camera-run-writes-only-its-folder", r.get("ok") and f"{tdir}:{tdir}" in view(run)
          and writable(run) == [f"{tdir}:{tdir}"], (r, view(run)))
    # A program that still has the camera after it ended (passed on through a socket of that folder): said loudly,
    # in the camera's log, in tools.log, and in osyr box camera
    held = open(os.path.join(CAM_DEV, "video0"))
    for f in (log_file, os.path.join(STATE, "busctl.log")):
        if os.path.exists(f):
            os.unlink(f)
    r = osyr("box", "term", "--camera", "python3", "theremin/theremin.py", patch=atty, env=CAM)
    log = [json.loads(x) for x in open(log_file)] if os.path.exists(log_file) else []
    still = [e for e in log if e["event"] == "still-in-use"]
    notes = open(os.path.join(STATE, "busctl.log")).read() if os.path.exists(os.path.join(STATE, "busctl.log")) else ""
    lst = osyr("box", "camera", patch=atty, env=CAM)
    held.close()
    check("camera-still-in-use-said", r.get("ok") and {"pid": os.getpid()} .items() <= (r["data"].get("still_in_use") or [{}])[0].items()
          and any(e["pid"] == os.getpid() and e["line"].startswith("the camera is still in use by ")
                  and e["line"].endswith(f"({os.getpid()})") for e in still)
          and "The camera is still in use" in notes, (r, still, notes[-300:]))
    check("camera-still-in-use-listed", lst.get("ok") and any(h["pid"] == os.getpid() for h in lst["data"].get("holders", [])), lst)
    r = osyr("box", "term", "--camera", "python3", "theremin/theremin.py", patch=atty, env=CAM)
    check("camera-nothing-held-nothing-said", r.get("ok") and "still_in_use" not in r["data"], r)
    r = osyr("box", "term", "--camera", "exits3", patch=atty, env=CAM)
    check("camera-run-not-allowed-exits3", r.get("code") == "BOX_CAMERA_NOT_ALLOWED", r)

    # A container left by a command that was killed is removed first
    open(os.path.join(STATE, "camera-left"), "w").close()
    n = len(calls())
    r = osyr("box", "term", "--camera", "cheese", patch=atty, env=CAM)
    rm_at = next((i for i, c in enumerate(calls()[n:]) if c[0] == "rm" and c[-1] == "osyr-box-camera"), None)
    run_at = next((i for i, c in enumerate(calls()[n:]) if c[0] == "run"), None)
    check("camera-leftover-removed", r.get("ok") and rm_at is not None and run_at is not None and rm_at < run_at
          and os.path.exists(BOX), (r, calls()[n:]))

    # While a program has the camera: a second one is refused, the list says so, the box is not deleted
    import fcntl as _f
    with open(os.path.join(boxdir, "camera.lock"), "w") as lock:
        _f.flock(lock, _f.LOCK_EX)
        json.dump({"program": "/usr/bin/cheese", "script": "", "camera": "video0", "since": "10:00"},
                  open(os.path.join(boxdir, "camera.use"), "w"))
        n = len(calls())
        r = osyr("box", "term", "--camera", "python3", "theremin/theremin.py", patch=atty, env=CAM)
        check("camera-one-at-a-time", r.get("code") == "BOX_CAMERA_IN_USE" and "/usr/bin/cheese" in r.get("hint", "")
              and not runs(n), r)
        r = osyr("box", "camera", patch=atty, env=CAM)
        check("camera-list-in-use", r.get("ok") and r["data"]["in_use"]["program"] == "/usr/bin/cheese"
              and "in use by the box now: /usr/bin/cheese, since 10:00" in osyr_text("box", "camera", patch=atty, env=CAM), r)
        r = osyr("box", "reset", "--confirm", "reset")
        check("camera-reset-waits", r.get("code") == "BOX_CAMERA_IN_USE" and os.path.exists(BOX), r)
    os.unlink(os.path.join(boxdir, "camera.use"))

    # Taken back
    r = osyr("box", "camera", "forget", "python3", "theremin/theremin.py", patch=atty, env=CAM)
    check("camera-forget", r.get("ok") and [g["program"] for g in json.load(open(grants_file))["grants"]] == ["/usr/bin/cheese"]
          and os.stat(grants_file).st_mode & 0o777 == 0o600, r)
    n = len(calls())
    r = osyr("box", "term", "--camera", "python3", "theremin/theremin.py", patch=atty, env=CAM)
    check("camera-forgotten-refused", r.get("code") == "BOX_CAMERA_NOT_ALLOWED" and not runs(n), r)
    r = osyr("box", "camera", "forget", "python3", "theremin/theremin.py", patch=atty, env=CAM)
    check("camera-forget-unknown", r.get("code") == "BOX_CAMERA_NOT_ALLOWED", r)
    r = osyr("box", "camera", "forget", "/usr/bin/cheese", patch=atty, env=CAM)
    check("camera-forget-by-path", r.get("ok") and json.load(open(grants_file))["grants"] == [], r)
    r = osyr("box", "camera", "allow", patch=atty, env=CAM)
    check("camera-usage", r.get("code") == "USAGE", r)


def microphone_cases(check, atty):
    """osyr box microphone and osyr box term --microphone: the person's alone; one program, by its file; its own
    container and its own sound server, never the box's."""
    boxdir = os.path.join(HOME, ".local", "share", "osyr", "box")
    grants_file, log_file = os.path.join(boxdir, "microphone.json"), os.path.join(boxdir, "microphone.log")
    proj = os.path.join(HOME, "recorder")
    os.makedirs(proj, exist_ok=True)
    script = os.path.join(proj, "rec.py")
    open(script, "w").write("import sounddevice\n")
    open(os.path.join(proj, "other.py"), "w").write("print(1)\n")
    runs = lambda since: [c for c in calls()[since:] if c[0] == "run"]   # noqa: E731
    rd = os.path.join(HOME, "run")
    slog = os.path.join(STATE, "systemctl.log")
    env = {"PATH": f"{STUBS}:{HOME}/bin:" + os.environ["PATH"]}

    # Never the assistant, never without a terminal: nothing is resolved, written or started
    n = len(calls())
    r = osyr("box", "microphone", env=env)
    check("mic-refused-no-terminal", r.get("code") == "USER_ONLY" and "Super+Return" in r.get("hint", ""), r)
    r = osyr("box", "microphone", "allow", "python3", "recorder/rec.py", patch=atty,
             env={**env, "OSYR_CHAT_SESSION": "/x/chat.json"})
    check("mic-allow-refused-from-chat", r.get("code") == "USER_ONLY" and not os.path.exists(grants_file), r)
    r = osyr("box", "term", "--microphone", "python3", "recorder/rec.py", patch=atty,
             env={**env, "OSYR_CHAT_SESSION": "/x/chat.json"})
    check("mic-term-refused-from-chat", r.get("code") == "USER_ONLY", r)
    r = osyr("box", "term", "--microphone", "python3", "recorder/rec.py", env=env)
    check("mic-term-refused-no-terminal", r.get("code") == "USER_ONLY", r)
    check("mic-refusals-touch-nothing", not any(c[0] in ("exec", "run") for c in calls()[n:]), calls()[n:])

    # The default: nobody has it, and the box says so
    r = osyr("box", "microphone", patch=atty, env=env)
    text = osyr_text("box", "microphone", patch=atty, env=env)
    check("mic-list-empty", r.get("ok") and r["data"]["grants"] == [] and r["data"]["in_use"] is None
          and r["data"]["box"] == "closed" and "No program of the box may use the microphone" in text, (r, text))
    st = osyr("box", "status")
    check("mic-status-closed-default", st["data"]["microphone"] == "closed" and st["data"]["microphone_programs"] == []
          and "Microphone: closed to the box's programs (they play sound but cannot record)." in osyr_text("box", "status"), st)
    for case, words in (("mic-interpreter-alone", ["python3"]), ("mic-interpreter-option", ["python3", "-c", "x"]),
                        ("mic-env-alone", ["env", "python3"]), ("mic-script-outside-home", ["python3", "/etc/hostname"]),
                        ("mic-script-hidden", ["python3", ".ssh/x.py"])):
        r = osyr("box", "microphone", "allow", *words, patch=atty, env=env)
        check(case, r.get("code") == "BOX_CAMERA_NEEDS_FILE" and not os.path.exists(grants_file)
              and ("osyr box microphone allow" in r.get("hint", "") or "must be a file" in r.get("hint", "")), r)
    r = osyr("box", "microphone", "allow", "nothere", patch=atty, env=env)
    check("mic-allow-unknown-program", r.get("code") == "BOX_NO_SUCH_COMMAND", r)
    text = osyr_text("box", "microphone", "allow", "python3", "recorder/rec.py", patch=atty, env=env)
    g = json.load(open(grants_file)) if os.path.exists(grants_file) else {}
    check("mic-allow-script", g.get("grants", [{}])[0].get("program") == "/usr/bin/python3.13"
          and g["grants"][0].get("script") == script and len(g["grants"]) == 1
          and "may use the microphone, when you start it with: osyr box term --microphone python3 recorder/rec.py" in text,
          (text, g))
    check("mic-grants-private", os.path.exists(grants_file) and os.stat(grants_file).st_mode & 0o777 == 0o600
          and os.stat(log_file).st_mode & 0o777 == 0o600)
    check("mic-grant-is-not-the-cameras", not os.path.exists(os.path.join(boxdir, "camera.json"))
          or "recorder" not in open(os.path.join(boxdir, "camera.json")).read())
    r = osyr("box", "microphone", "allow", "python3", "recorder/rec.py", patch=atty, env=env)
    check("mic-allow-again", r.get("ok") and r["data"].get("already") and len(json.load(open(grants_file))["grants"]) == 1, r)
    r = osyr("box", "microphone", "allow", "cheese", patch=atty, env=env)
    check("mic-allow-program", r.get("ok") and r["data"]["allowed"]["program"] == "/usr/bin/cheese", r)
    check("mic-allow-logged", [json.loads(x)["event"] for x in open(log_file)] == ["allow", "allow"])
    r, text = osyr("box", "microphone", patch=atty, env=env), osyr_text("box", "microphone", patch=atty, env=env)
    check("mic-list", r.get("ok") and len(r["data"]["grants"]) == 2 and f"/usr/bin/python3.13 {script}" in text
          and "The box is not using the microphone now." in text
          and "Every other program of the box has no microphone" in text, text)
    st = osyr("box", "status")
    stext = osyr_text("box", "status")
    check("mic-status-says-who", st["data"]["microphone"] == "closed"
          and sorted(st["data"]["microphone_programs"]) == sorted([f"/usr/bin/python3.13 {script}", "/usr/bin/cheese"])
          and "closed to the box's programs" in stext and "/usr/bin/cheese" in stext and "--microphone" in stext, (st, stext))
    check("mic-box-never-opened", re.search(r"^MICROPHONE = False$", open(os.path.join(LIB, "osyr", "box.py")).read(), re.M)
          and not os.path.exists(os.path.join(rd, "osyr-box-mic-pulse", "native"))
          and open(os.path.join(rd, "osyr", "box-pulse.env")).read() == "OSYR_BOX_PULSE_CONF=osyr-box-pulse.conf\n")

    # Only the allowed file; only with --microphone
    n = len(calls())
    r = osyr("box", "term", "--microphone", "python3", "recorder/other.py", patch=atty, env=env)
    check("mic-other-script-refused", r.get("code") == "BOX_MICROPHONE_NOT_ALLOWED"
          and "osyr box microphone allow python3 recorder/other.py" in r.get("hint", "") and not runs(n), r)
    r = osyr("box", "term", "--microphone", "hello", patch=atty, env=env)
    check("mic-not-allowed-program", r.get("code") == "BOX_MICROPHONE_NOT_ALLOWED" and not runs(n), r)
    r = osyr("box", "term", "--microphone", "--camera", "cheese", patch=atty, env={**CAM, **env})
    check("mic-and-camera-need-both-grants", r.get("code") == "BOX_CAMERA_NOT_ALLOWED" and not runs(n), r)
    r = osyr("box", "term", "--microphone", "--device", "video0", "cheese", patch=atty, env=env)
    check("mic-device-is-the-cameras", r.get("code") == "USAGE" and not runs(n), r)
    r = osyr("box", "term", "--camera", "cheese", patch=atty, env=env)   # allowed the microphone, not the camera
    check("mic-grant-gives-no-camera", r.get("code") == "BOX_CAMERA_NOT_ALLOWED" and not runs(n), r)
    n = len(calls())
    r = osyr("box", "term", "cheese", patch=atty, env=env)
    check("mic-plain-term-has-none", any(c[:2] == ["exec", "-it"] for c in calls()[n:]) and not runs(n), calls()[n:])
    check("mic-plain-term-no-mic-server", "osyr-box-mic-pulse.service" not in (open(slog).read() if os.path.exists(slog) else ""))

    # Started: its own container on the box's files, its own view with the mic server's socket and not the box's
    for f in (log_file, os.path.join(STATE, "busctl.log")):
        if os.path.exists(f):
            os.unlink(f)
    n = len(calls())
    r = osyr("box", "term", "--microphone", "python3", "recorder/rec.py", "--seconds", "3", patch=atty, env=env)
    run = (runs(n) or [[]])[0]
    uid = f"{os.getuid()}:{os.getgid()}"
    check("mic-run-ok", r.get("ok") and r["data"]["program"] == "/usr/bin/python3.13" and r["data"]["script"] == script, r)
    check("mic-run-argv", run[:5] == ["run", "--rm", "-it", "--name", "osyr-box-mic"]
          and run[run.index("--rootfs") + 1:] == ["/fake/storage/overlay/1a2b/merged", "/usr/bin/python3.13", script,
                                                  "--seconds", "3"]
          and "--device" not in run and run[run.index("--user") + 1] == uid and "--userns=keep-id" in run, run)
    view = lambda a: [x for i, x in enumerate(a) if i and a[i - 1] in ("-v", "--mount")]   # noqa: E731
    check("mic-run-own-container", "--read-only" in run and "--network=none" in run
          and f"{HOME}:{HOME}:ro" in view(run) and f"{rd}/osyr-box-mic:{rd}" in view(run)
          and f"{rd}/osyr-box:{rd}" not in view(run) and f"{rd}/osyr-box-camera:{rd}" not in view(run), view(run))
    mview = os.path.join(rd, "osyr-box-mic")
    ino = int(open(os.path.join(STATE, "mic-ino")).read()) if os.path.exists(os.path.join(STATE, "mic-ino")) else -1
    check("mic-run-own-view", set(tree(mview)) <= {"pulse", "pulse/native", "wayland-0"} and "pulse/native" in tree(mview)
          and os.stat(os.path.join(mview, "pulse", "native")).st_ino == ino
          and os.stat(os.path.join(mview, "pulse", "native")).st_ino != os.stat(os.path.join(rd, "osyr-box", "pulse", "native")).st_ino,
          (tree(mview), ino))
    check("mic-box-view-has-no-mic-socket", os.stat(os.path.join(rd, "osyr-box", "pulse", "native")).st_ino != ino
          and tree(os.path.join(rd, "osyr-box")) == ["pulse", "pulse/native"], tree(os.path.join(rd, "osyr-box")))
    calls_sys = [l.split() for l in open(slog).read().splitlines()]
    mic_calls = [c for c in calls_sys if "osyr-box-mic-pulse.service" in c]
    check("mic-server-started-then-stopped", [c[1] for c in mic_calls] == ["restart", "stop"]
          and not os.path.exists(os.path.join(rd, "osyr-box-mic-pulse", "native")), (mic_calls,))
    check("mic-box-never-changed", not any("--device" in c for c in calls() if c[0] == "create")
          and not any(c[0] in ("create", "commit", "stop") for c in calls()[n:])
          and open(os.path.join(rd, "osyr", "box-pulse.env")).read() == "OSYR_BOX_PULSE_CONF=osyr-box-pulse.conf\n", calls()[n:])
    log = [json.loads(x) for x in open(log_file)] if os.path.exists(log_file) else []
    check("mic-log", [e["event"] for e in log] == ["start", "end"] and all(e["program"] == "/usr/bin/python3.13"
                                                                           and e["script"] == script for e in log)
          and log[1]["exit"] == 0 and "seconds" in log[1] and set(log[0]) == {"t", "event", "program", "script"}
          and os.stat(log_file).st_mode & 0o777 == 0o600, log)
    notes = open(os.path.join(STATE, "busctl.log")).read().splitlines() if os.path.exists(os.path.join(STATE, "busctl.log")) else []
    check("mic-notices", len(notes) == 2 and "● Microphone on: box" in notes[0] and "rec.py (a program of the box) "
          "has the microphone until it ends." in notes[0] and "OSYR microphone" in notes[0]
          and "Microphone off: box" in notes[1] and "rec.py no longer has the microphone." in notes[1], notes)
    tools = [json.loads(x) for x in open(os.path.join(HOME, ".local", "state", "osyr", "tools.log"))]
    mine = [t for t in tools if t.get("tool") == "box microphone"]
    check("mic-trace", [t["event"] for t in mine[-2:]] == ["start", "end"] and mine[-1].get("code") == "OK"
          and mine[-1].get("detail") == "rec.py", mine[-2:])
    check("mic-trace-no-secrets", "--seconds" not in json.dumps(mine) and "--seconds" not in open(log_file).read())
    # a server that does not start: nothing is given, said, logged, and no program runs
    open(os.path.join(STATE, "systemctl-broken"), "w").close()
    n = len(calls())
    r = osyr("box", "term", "--microphone", "python3", "recorder/rec.py", patch=atty, env=env)
    os.unlink(os.path.join(STATE, "systemctl-broken"))
    log = [json.loads(x) for x in open(log_file)]
    check("mic-no-server-no-program", r.get("code") == "BOX_MICROPHONE_FAILED" and not runs(n)
          and log[-1]["event"] == "refused" and not os.path.exists(os.path.join(boxdir, "microphone.use")), (r, log[-1]))
    # a container left by a command that was killed is removed first
    open(os.path.join(STATE, "camera-left"), "w").close()
    r = osyr("box", "term", "--microphone", "cheese", patch=atty, env=env)
    check("mic-run-second-program", r.get("ok"), r)
    # while a program has the microphone: a second one is refused, the list says so, the box is not deleted or remade
    import fcntl as _f
    with open(os.path.join(boxdir, "microphone.lock"), "w") as lock:
        _f.flock(lock, _f.LOCK_EX)
        json.dump({"program": "/usr/bin/cheese", "script": "", "since": "10:00"},
                  open(os.path.join(boxdir, "microphone.use"), "w"))
        n = len(calls())
        r = osyr("box", "term", "--microphone", "python3", "recorder/rec.py", patch=atty, env=env)
        check("mic-one-at-a-time", r.get("code") == "BOX_MICROPHONE_IN_USE" and "/usr/bin/cheese" in r.get("hint", "")
              and not runs(n), r)
        text = osyr_text("box", "microphone", patch=atty, env=env)
        check("mic-list-in-use", "in use by the box now: /usr/bin/cheese, since 10:00" in text, text)
        stext = osyr_text("box", "status")
        check("mic-status-in-use", "The microphone is in use by the box now: /usr/bin/cheese." in stext
              and osyr("box", "status")["data"]["microphone_in_use"] == "/usr/bin/cheese", stext)
        r = osyr("box", "reset", "--confirm", "reset")
        check("mic-reset-waits", r.get("code") == "BOX_MICROPHONE_IN_USE" and os.path.exists(BOX), r)
    os.unlink(os.path.join(boxdir, "microphone.use"))

    # Taken back
    r = osyr("box", "microphone", "forget", "python3", "recorder/rec.py", patch=atty, env=env)
    check("mic-forget", r.get("ok") and [g["program"] for g in json.load(open(grants_file))["grants"]] == ["/usr/bin/cheese"]
          and os.stat(grants_file).st_mode & 0o777 == 0o600, r)
    n = len(calls())
    r = osyr("box", "term", "--microphone", "python3", "recorder/rec.py", patch=atty, env=env)
    check("mic-forgotten-refused", r.get("code") == "BOX_MICROPHONE_NOT_ALLOWED" and not runs(n), r)
    r = osyr("box", "microphone", "forget", "python3", "recorder/rec.py", patch=atty, env=env)
    check("mic-forget-unknown", r.get("code") == "BOX_MICROPHONE_NOT_ALLOWED", r)
    r = osyr("box", "microphone", "forget", "/usr/bin/cheese", patch=atty, env=env)
    check("mic-forget-by-path", r.get("ok") and json.load(open(grants_file))["grants"] == [], r)
    events = [json.loads(x)["event"] for x in open(log_file)]
    check("mic-forget-logged", events.count("forget") == 2, events)
    r = osyr("box", "microphone", "allow", patch=atty, env=env)
    check("mic-usage", r.get("code") == "USAGE", r)
    st = osyr("box", "status")
    check("mic-status-none-again", st["data"]["microphone_programs"] == [] and st["data"]["microphone_in_use"] is None, st)


def camera_and_microphone_cases(check, atty):
    """osyr box term --camera --microphone: a program with BOTH grants gets both in one container; the two grants are
    independent lists (one command never drops the other) and survive; with only one of them nothing starts."""
    boxdir = os.path.join(HOME, ".local", "share", "osyr", "box")
    cam_file, mic_file = os.path.join(boxdir, "camera.json"), os.path.join(boxdir, "microphone.json")
    proj = os.path.join(HOME, "both")
    os.makedirs(proj, exist_ok=True)
    script = os.path.join(proj, "hands.py")
    open(script, "w").write("import cv2, sounddevice\n")
    runs = lambda since: [c for c in calls()[since:] if c[0] == "run"]   # noqa: E731
    env = CAM
    slog = os.path.join(STATE, "systemctl.log")
    rd = os.path.join(HOME, "run")
    for f in (cam_file, mic_file):
        if os.path.exists(f):
            os.unlink(f)
    r = osyr("box", "camera", "allow", "python3", "both/hands.py", patch=atty, env=env)
    check("both-camera-allow", r.get("ok"), r)
    n = len(calls())
    r = osyr("box", "term", "--camera", "--microphone", "python3", "both/hands.py", patch=atty, env=env)
    check("both-needs-the-microphone-grant", r.get("code") == "BOX_MICROPHONE_NOT_ALLOWED" and not runs(n)
          and "osyr box microphone allow python3 both/hands.py" in r.get("hint", ""), r)
    r = osyr("box", "microphone", "allow", "python3", "both/hands.py", patch=atty, env=env)
    check("both-microphone-allow", r.get("ok"), r)
    cg, mg = json.load(open(cam_file))["grants"], json.load(open(mic_file))["grants"]
    check("both-grants-independent", len(cg) == 1 and len(mg) == 1 and cg[0]["script"] == mg[0]["script"] == script, (cg, mg))
    r = osyr("box", "microphone", "allow", "cheese", patch=atty, env=env)
    r = osyr("box", "camera", "forget", "python3", "both/hands.py", patch=atty, env=env)
    check("both-forget-camera-keeps-microphone", r.get("ok") and [g["script"] for g in json.load(open(mic_file))["grants"]
                                                                  if g["script"]] == [script], r)
    n = len(calls())
    r = osyr("box", "term", "--camera", "--microphone", "python3", "both/hands.py", patch=atty, env=env)
    check("both-needs-the-camera-grant", r.get("code") == "BOX_CAMERA_NOT_ALLOWED" and not runs(n), r)
    osyr("box", "camera", "allow", "python3", "both/hands.py", patch=atty, env=env)
    check("both-allow-camera-keeps-microphone", len(json.load(open(mic_file))["grants"]) == 2
          and len(json.load(open(cam_file))["grants"]) == 1)
    for f in (os.path.join(boxdir, "camera.log"), os.path.join(boxdir, "microphone.log"), os.path.join(STATE, "busctl.log")):
        if os.path.exists(f):
            os.unlink(f)
    if os.path.exists(slog):
        os.unlink(slog)
    n = len(calls())
    r = osyr("box", "term", "--camera", "--microphone", "python3", "both/hands.py", "--x", patch=atty, env=env)
    run = (runs(n) or [[]])[0]
    view = [x for i, x in enumerate(run) if i and run[i - 1] in ("-v", "--mount")]
    check("both-run-ok", r.get("ok") and len(runs(n)) == 1 and r["data"]["camera"] == "video0", r)
    check("both-run-one-container", run[:5] == ["run", "--rm", "-it", "--name", "osyr-box-camera"]
          and run.count("--device") == 1 and run[run.index("--device") + 1] == os.path.join(CAM_DEV, "video0") + ":/dev/video0"
          and "--network=none" in run and "--read-only" in run
          and run[run.index("--rootfs") + 1:] == ["/fake/storage/overlay/1a2b/merged", "/usr/bin/python3.13", script, "--x"]
          and f"{rd}/osyr-box-mic:{rd}" in view and f"{rd}/osyr-box:{rd}" not in view, run)
    sysc = [l.split() for l in open(slog).read().splitlines()] if os.path.exists(slog) else []
    check("both-mic-server-started-then-stopped", [c[1] for c in sysc if "osyr-box-mic-pulse.service" in c] == ["restart", "stop"], sysc)
    clog = [json.loads(x)["event"] for x in open(os.path.join(boxdir, "camera.log"))]
    mlog = [json.loads(x)["event"] for x in open(os.path.join(boxdir, "microphone.log"))]
    check("both-each-logs-its-own", clog == ["start", "end"] and mlog == ["start", "end"], (clog, mlog))
    check("both-use-files-gone", not os.path.exists(os.path.join(boxdir, "camera.use"))
          and not os.path.exists(os.path.join(boxdir, "microphone.use")))
    notes = open(os.path.join(STATE, "busctl.log")).read()
    check("both-notices", "Camera on: box" in notes and "Microphone on: box" in notes and "Microphone off: box" in notes, notes)
    # the microphone busy: nothing starts
    import fcntl as _f
    with open(os.path.join(boxdir, "microphone.lock"), "w") as lock:
        _f.flock(lock, _f.LOCK_EX)
        n = len(calls())
        r = osyr("box", "term", "--camera", "--microphone", "python3", "both/hands.py", patch=atty, env=env)
        check("both-microphone-busy", r.get("code") == "BOX_MICROPHONE_IN_USE" and not runs(n), r)
    n = len(calls())
    r = osyr("box", "term", "--camera", "--microphone", "python3", "both/hands.py", patch=atty, env=env)
    check("both-lock-released-after-refusal", r.get("ok") and len(runs(n)) == 1, r)
    # the camera alone or the microphone alone still never gives the other
    n = len(calls())
    r = osyr("box", "term", "--camera", "python3", "both/hands.py", patch=atty, env=env)
    check("both-camera-alone-has-no-mic-view", r.get("ok") and not any(f"{rd}/osyr-box-mic:{rd}" == x for x in
          [x for c in runs(n) for i, x in enumerate(c) if i and c[i - 1] in ("-v", "--mount")]), r)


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
    check("search-before-says-the-way-on", "python3-X" in str(r.get("hint")) and "osyr box install" in r["hint"]
          and "osyr box search video" in r["hint"], r.get("hint"))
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
    check("box-hides-secrets", all(f"destination={HOME}/{d}," in text for d in (".ssh", ".gnupg", ".config/osyr")), text)
    # The session's folder: the box's own in its place (an allow-list), never the session's own, nothing mounted in it
    run = os.path.join(HOME, "run")
    check("box-runtime-is-its-own", f"{run}/osyr-box:{run}" in made and f"{run}:{run}" not in made
          and f"destination={run}/" not in text and os.path.isdir(os.path.join(run, "osyr-box")), text)
    covers = [c for c in made if c.startswith("type=tmpfs,")]
    check("box-hidden-not-copied", covers and all(c.endswith(",notmpcopyup") for c in covers), text)
    # X11: the folder of Xwayland's sockets is made if sway has not (the engine cannot mount a missing
    # one), mounted as it is, and DISPLAY is passed only when the session has one
    x11 = os.path.join(HOME, "x11")
    check("box-sees-x11-sockets", f"{x11}:{x11}" in made and os.path.isdir(x11)
          and oct(os.stat(x11).st_mode & 0o7777) == "0o1777", text)
    check("box-status-x11", osyr("box", "status")["data"].get("x11") is True)
    r, t = osyr("box", "status"), osyr_text("box", "status")
    check("box-status-microphone-closed", r["data"].get("microphone") == "closed"
          and "Microphone: closed to the box's programs" in t, (r, t))
    r, t = osyr("box", "status", patch="box.MICROPHONE = True"), osyr_text("box", "status", patch="box.MICROPHONE = True")
    check("box-status-microphone-open", r["data"].get("microphone") == "open"
          and "Microphone: open to the box's programs" in t, (r, t))
    env_calls = [c for c in calls() if c[0] == "exec" and "-e" in c and "DISPLAY=:0" in c]
    check("no-display-when-none", not env_calls and not any(c[0] == "exec" and "DISPLAY=" in " ".join(c)
                                                            for c in calls()), calls()[-3:])
    # The Falken folders are hidden like the assistant's own: the log and the pending confirmations
    check("box-hides-falken", all(f"destination={HOME}/{d}," in text for d in (".local/share/falken", ".local/state/falken",
                                                                                ".cache/falken/browser")), text)
    # Every hidden folder is made before the box (one that appears later is never covered), private
    box = json.load(open(os.path.join(STATE, "box.json")))
    homes = [m[1].split("=", 1)[1] for m in box["mounts"] if m[0] == "type=tmpfs" and m[1].split("=", 1)[1].startswith(HOME + "/.")]
    check("hidden-made-before-box", len(homes) >= 10 and all(v for d, v in box["existed"].items() if d.startswith(HOME + "/."))
          and all(oct(os.stat(d).st_mode & 0o777) == "0o700" for d in homes if not d.endswith("/.config/osyr")), (box["existed"], homes))
    # The folders the other browser loads programs from are covered; a Firefox in the box keeps its profiles
    # (~/.mozilla/firefox is the person's, as before: Debian's firefox-esr in the box goes on working)
    code_dirs = [os.path.join(HOME, d) for d in (".mozilla/native-messaging-hosts", ".mozilla/pkcs11-modules",
                                                 ".mozilla/managed-storage", ".mozilla/extensions",
                                                 ".config/mozilla/native-messaging-hosts", ".config/mozilla/extensions")]
    check("browser-code-folders-covered", all(d in box["covered"] for d in code_dirs), box["covered"])
    check("browser-profiles-not-covered", not any(d == os.path.join(HOME, ".mozilla") or d.startswith(os.path.join(HOME, ".mozilla/firefox"))
                                                  for d in box["covered"]), box["covered"])
    # Every folder between the home and a hidden one is a mount point (bound onto itself), and no
    # mount comes before one it sits in (the later would be covered by the earlier)
    dests = [next(x.split("=", 1)[1] for x in m if x.startswith("destination=")) for m in box["mounts"]]
    binds = {next(x.split("=", 1)[1] for x in m if x.startswith("destination=")): m for m in box["mounts"]
             if m[0] == "type=bind" and "ro=true" not in m}
    above = set()
    sys.path.insert(0, LIB)
    from osyr import zones
    for d in homes + [os.path.join(HOME, p) for p in zones.SESSION_FILES + zones.SESSION_DIRS]:
        q = os.path.dirname(d)
        while q != HOME:
            above.add(q)
            q = os.path.dirname(q)
    check("folders-above-are-mounts", {os.path.relpath(q, HOME) for q in above} == {".cache", ".cache/falken", ".config", ".local", ".local/share", ".local/state", ".mozilla", ".config/mozilla"}
          and set(binds) == above and all(m[1] == f"source={d}" for d, m in binds.items()), (sorted(above), sorted(binds)))
    check("mounts-parents-first", all(not (dests[j].startswith(dests[i] + "/") and j < i)
                                      for i in range(len(dests)) for j in range(len(dests))), dests)
    check("box-has-layout", box["layout"] == LAYOUT, box.get("layout"))
    check("ssh-folder-private", oct(os.stat(os.path.join(HOME, ".ssh")).st_mode & 0o777) == "0o700")
    # The folders covered in the session's folder exist, the user's, before the engine starts the
    # box: the engine would make a missing one as a uid of the box, and OSYR could not write there
    run = os.path.join(HOME, "run")
    box = json.load(open(os.path.join(STATE, "box.json")))
    check("runtime-folders-made-first", box["made_by_engine"] == [] and not any(d.startswith(run + "/") for d in box["covered"])
          and os.stat(os.path.join(run, "osyr")).st_uid == os.getuid(), box)
    check("started-mark", os.path.exists(os.path.join(run, "osyr", "box-started")))
    check("runtime-folder-private", oct(os.stat(os.path.join(run, "osyr")).st_mode & 0o777) == "0o700")
    check("language-set-up", any(c[0] == "exec" and c[-1] == "locale-gen" for c in calls())
          and any(c[0] == "exec" and "sed" in c and "es_ES.UTF-8" in c[-2] for c in calls()))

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

    # The person's own terminal in the box (osyr box shell / term): never the assistant's
    r = osyr("box", "shell")
    check("shell-refused-no-terminal", r.get("code") == "USER_ONLY" and "Super+Return" in r.get("hint", ""), r)
    r = osyr("box", "term", "hello", patch="box.at_terminal = lambda: True", env={"OSYR_CHAT_SESSION": "/x/chat.json"})
    check("term-refused-from-chat", r.get("code") == "USER_ONLY" and "box run" in r.get("hint", ""), r)
    check("term-refused-did-not-exec", not any(c[:2] == ["exec", "-it"] for c in calls()), calls()[-3:])
    ATTY = "box.at_terminal = lambda: True\n"
    proj = os.path.join(HOME, "project")
    os.makedirs(proj)
    n = len(calls())
    r = osyr("box", "shell", proj, patch=ATTY)
    ex = next((c for c in calls()[n:] if c[:2] == ["exec", "-it"]), [])
    uid = f"{os.getuid()}:{os.getgid()}"
    envs = [ex[i + 1] for i, a in enumerate(ex[:-1]) if a == "-e"]
    check("shell-argv", r.get("ok") and ex[:6] == ["exec", "-it", "--user", uid, "-w", proj]
          and ex[ex.index("osyr-box") + 1:ex.index("osyr-box") + 3] == ["bash", "-c"]
          and "--rcfile" in ex[-1] and r["data"]["exit"] == 0, (r, ex))
    check("shell-env", f"HOME={HOME}" in envs and "LANG=es_ES.UTF-8" in envs and "OSYR_BOX_PS1=(box) \\w $ " in envs
          and "OSYR_BOX=1" in envs and any(e.startswith("OSYR_BOX_RC=") for e in envs)
          and f"PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:{HOME}/.local/bin" in envs, envs)
    # (~/.bashrc is there since layout 4, made empty as the place for its read-only mount: the shell writes nothing in it)
    check("shell-no-file-written", open(os.path.join(HOME, ".bashrc")).read() == "", os.listdir(HOME))
    n = len(calls())
    r = osyr("box", "shell", patch=ATTY)   # the current folder is the home
    ex = next((c for c in calls()[n:] if c[:2] == ["exec", "-it"]), [])
    check("shell-default-folder-home", r.get("ok") and ex[ex.index("-w") + 1] == HOME, (r, ex))
    r = osyr("box", "shell", "/etc", patch=ATTY)
    check("shell-folder-outside-home", r.get("code") == "BOX_FOLDER_OUTSIDE_HOME", r)
    r = osyr("box", "shell", os.path.join(HOME, "nothing-here"), patch=ATTY)
    check("shell-folder-missing", r.get("code") == "BOX_NO_SUCH_FOLDER", r)
    os.makedirs(os.path.join(HOME, ".ssh"), exist_ok=True)
    r = osyr("box", "shell", os.path.join(HOME, ".ssh"), patch=ATTY)
    check("shell-folder-hidden", r.get("code") == "BOX_FOLDER_HIDDEN", r)
    n = len(calls())
    r = osyr("box", "term", "exits3", "--flag", "x y", patch=ATTY)
    ex = next((c for c in calls()[n:] if c[:2] == ["exec", "-it"]), [])
    check("term-argv", ex[ex.index("osyr-box") + 1:] == ["exits3", "--flag", "x y"] and r.get("code") == "EXIT_3"
          and r["data"]["exit"] == 3 and ex[ex.index("-w") + 1] == HOME, (r, ex))
    r = osyr("box", "term", patch=ATTY)
    check("term-needs-program", r.get("code") == "USAGE", r)
    r = osyr("box", "term", "hello")
    check("term-refused-no-terminal", r.get("code") == "USER_ONLY", r)
    camera_cases(check, ATTY)
    microphone_cases(check, ATTY)
    camera_and_microphone_cases(check, ATTY)
    view_cases(check)
    session_cases(check)

    # 'box run' of a program with a window (7 Dec: a pygame game blocked the chat until the time
    # limit and covered the chat's workspace): back at once, the program left running, its window on
    # a workspace of its own. A command without one still runs to its end, a window of the system
    # that opens meanwhile notwithstanding.
    game = os.path.join(HOME, "snake.py")
    open(game, "w").write("import pygame\npygame.init()\n")
    r = osyr("box", "run", "python3", game, env=SWAY)
    check("run-module-missing", r.get("code") == "EXIT_NONZERO" and "python3 pygame" in (r.get("hint") or ""), r)
    r = osyr("box", "install", "python3-pygame")
    check("install-python-hint", r.get("ok") and "osyr box run python3 <file>" in (r.get("hint") or ""), r)
    r = osyr("box", "run", "python3", game, env=SWAY, timeout=20)
    wins = json.load(open(os.path.join(STATE, "windows.json")))
    mine = [w for w in wins["windows"] if w["id"] >= 600 and w["id"] < 700]
    check("run-window-returns", r.get("ok") and r["data"].get("window") is True and r["data"]["seconds"] < 10
          and "pygame 2.6.1" in r["data"]["stdout"], r)
    check("run-window-own-workspace", r.get("data", {}).get("workspace") == 3 and wins["focused"] == 3
          and mine and mine[-1]["ws"] == 3 and "Super+3" in (r.get("hint") or ""), (r, wins))
    try:
        pid = int(open(os.path.join(STATE, "game-running")).read())
        os.kill(pid, 0)
        still = True
    except (OSError, ValueError):
        pid, still = None, False
    check("run-window-keeps-running", still, pid)
    if pid:
        os.kill(pid, 15)
    json.dump({"focused": 1, "windows": []}, open(os.path.join(STATE, "windows.json"), "w"))
    r = osyr("box", "run", "slowcli", "--host-window", env=SWAY)
    check("run-cli-to-the-end", r.get("ok") and r["data"].get("stdout", "").strip() == "done"
          and r["data"]["exit"] == 0 and "window" not in r["data"]
          and json.load(open(os.path.join(STATE, "windows.json")))["focused"] == 1, r)
    r = osyr("box", "run", "--timeout", "1", "slowcli", env=SWAY)
    check("run-timeout-hint", r.get("code") == "BOX_TIMEOUT" and "--timeout" in (r.get("hint") or "")
          and "Internet" not in r["hint"], r)
    osyr("box", "remove", "python3-pygame")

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
                        "os.rmdir = real\nbox.start()\nprint(len(seen) == len(box.HIDDEN_RUNTIME))"], capture_output=True, text=True, env=ENV, cwd=HOME)
    check("foreign-folder-replaced", p.stdout.strip() == "True" and os.path.exists(os.path.join(run, "osyr", "box-started")),
          p.stdout + p.stderr)

    # Applications: the system's (never the terminal) and the box's
    r = osyr("app", "list")
    ids = {a["id"]: a for a in r.get("data", {}).get("applications", [])}
    check("app-list", set(ids) == {"viewer", "vlc"} and ids["vlc"]["where"] == "box" and not ids["vlc"]["running"], r)
    r = osyr("app", "run", "VLC", "photo.png", "--wait", "1")
    check("app-run-box", r.get("ok") and r["data"]["id"] == "vlc", r)
    last = next((c for c in reversed(calls()) if c[0] == "exec" and "/usr/bin/vlc" in c), [])
    check("app-run-arguments", last[-3:] == ["/usr/bin/vlc", "--started-from-file", os.path.join(HOME, "photo.png")]
          and not any(a.startswith("WAYLAND_DISPLAY=") for a in last) and "%U" not in last, last)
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
    # Firefox is OSYR's Other browser (21 Dec 2026): a copy in the box is installed if asked, and the answer says so
    r = osyr("box", "install", "firefox")
    check("box-firefox-hint", r.get("ok") and "firefox-esr" in r["data"]["installed"]
          and r["hint"].startswith("OSYR already has Firefox: it is the Other browser (osyr app run \"Other browser\")")
          and "second copy inside the box" in r["hint"], r)
    osyr("box", "remove", "firefox-esr")
    r = osyr("box", "install", "xeyes")
    check("box-other-hint-unchanged", "Other browser" not in (r.get("hint") or ""), r)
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
    # A box made before the memory order (podman's oom_score_adj 0): status says so and how; nothing is remade
    check("box-memory-place-ok", box.get("oom") == "700", box)
    box = json.load(open(os.path.join(STATE, "box.json")))
    box["oom"] = "0"
    json.dump(box, open(os.path.join(STATE, "box.json"), "w"))
    n = len(calls())
    r = osyr("box", "status")
    check("old-box-memory-place-status", r["data"]["memory_place_ok"] is False and "when memory runs out: osyr box "
          "upgrade" in (r.get("hint") or "") and not any(c[0] in ("commit", "create") for c in calls()[n:]), r)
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
    check("upgrade-order", names.index("commit") < names.index("create") < names.index("start") < names.index("rename")
          < len(names) - 1 - names[::-1].index("rm"), names)
    r = osyr("box", "upgrade")
    check("upgrade-up-to-date", r.get("ok") and r["data"]["upgraded"] is False, r)
    check("upgrade-gives-the-memory-place", osyr("box", "status")["data"]["memory_place_ok"] is True)
    osyr("box", "remove", "xeyes")

    # A box of an older layout is not made again while a program of it runs (making it again stops the box, and the
    # program with it): the command says which and what to do, and nothing is stopped or saved
    sleeper = subprocess.Popen(["sleep", "60"])
    open(os.path.join(STATE, "vlc-running"), "w").write(str(sleeper.pid))
    box = json.load(open(os.path.join(STATE, "box.json")))
    box["layout"], box["running"] = "3", True
    json.dump(box, open(os.path.join(STATE, "box.json"), "w"))
    n = len(calls())
    r = osyr("box", "run", "hello")
    names = [c[0] for c in calls()[n:]]
    check("remake-waits-for-open-programs", r.get("code") == "BOX_PROGRAMS_OPEN" and r["data"].get("programs") == ["vlc"]
          and "vlc" in str(r.get("hint")) and not {"stop", "commit", "create"} & set(names)
          and read_box()["layout"] == "3", (r, names))
    r = osyr("box", "upgrade")
    check("upgrade-waits-for-open-programs", r.get("code") == "BOX_PROGRAMS_OPEN", r)
    sleeper.kill()
    sleeper.wait()
    os.unlink(os.path.join(STATE, "vlc-running"))
    r = osyr("box", "run", "hello")
    check("remake-once-programs-closed", r.get("ok") and read_box()["layout"] == LAYOUT, r)

    # A box made before layouts (its label is missing, as in one made by the version before) is made
    # again by the next ordinary command, keeping its programs; one with the current layout is not
    box = json.load(open(os.path.join(STATE, "box.json")))
    check("current-layout-not-remade", box["layout"] == LAYOUT)
    box["layout"] = ""
    box["packages"].append("hello-marker")
    json.dump(box, open(os.path.join(STATE, "box.json"), "w"))
    n = len(calls())
    r = osyr("box", "run", "hello")
    names = [c[0] for c in calls()[n:]]
    box = json.load(open(os.path.join(STATE, "box.json")))
    check("old-layout-remade", r.get("ok") and box["layout"] == LAYOUT and "hello-marker" in box["packages"] and box["running"]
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
          and json.load(open(os.path.join(STATE, "box.json")))["layout"] == LAYOUT, r)

    # --- Names and search words are whole words, handed to the program one by one -------------
    # A name or a word with anything after it (a line break too), or one that reads as an option,
    # is refused before the engine is called at all
    n = len(calls())
    r = osyr("box", "install", "vlc\n")
    check("name-with-line-break", r.get("code") == "BOX_BAD_NAME" and len(calls()) == n, (r, calls()[n:]))
    r = osyr("box", "remove", "vlc\n")
    check("remove-name-with-line-break", r.get("code") == "BOX_BAD_NAME" and len(calls()) == n, (r, calls()[n:]))
    r = osyr("box", "search", "video\n")
    check("search-word-with-line-break", r.get("code") == "USAGE" and len(calls()) == n, (r, calls()[n:]))
    r = osyr("box", "search", "--", "-n", "--names-only")
    check("search-word-with-dash", r.get("code") == "USAGE" and len(calls()) == n, (r, calls()[n:]))
    r = osyr("box", "search", "video", "player\n", "media-player")
    last = next((c for c in reversed(calls()) if c[0] == "exec"), [])
    check("search-separate-words", r.get("ok") and last[-5:] == ["apt-cache", "search", "--", "video", "media-player"]
          and "sh" not in last, last)
    osyr("box", "install", "vlc", "hello")
    last = next((c for c in reversed(calls()) if c[0] == "exec" and "install" in c), [])
    check("install-separate-words", last[-6:] == ["apt-get", "install", "-y", "-q", "vlc", "hello"] and "sh" not in last, last)
    # No shell line carries a word from outside: the only one left is the fixed loop over the applications
    lines = {c[-1] for c in calls()[n:] if c[0] == "exec" and "sh" in c and "-c" in c}
    check("no-outside-word-in-a-shell-line", len(lines) == 1 and all(x.startswith("for f in /usr/share/applications/") for x in lines), lines)
    # A test of a whole word is never written as a match from the start with an end mark
    loose = [f"{f}: {line.strip()}" for f in ("box.py", "app.py") for line in open(os.path.join(LIB, "osyr", f))
             if "match(" in line and "fullmatch(" not in line and "$\"" in line]
    check("whole-word-tests", not loose and "PACKAGE.match(" not in open(os.path.join(LIB, "osyr", "box.py")).read(), loose)

    # A well-known name that is not Debian's package name (box_names.json), checked against the box's own list
    r = osyr("box", "install", "firefox")
    check("alias-installs-debian-name", r.get("ok") and r["data"].get("installed") == ["firefox-esr"]
          and r["data"].get("chosen") == {"firefox": "firefox-esr"}, r)
    last = next((c for c in reversed(calls()) if c[0] == "exec" and "install" in c), [])
    check("alias-install-argument-list", last[-5:] == ["apt-get", "install", "-y", "-q", "firefox-esr"] and "sh" not in last, last)
    r = osyr("box", "list")
    check("alias-recorded-as-package", "firefox-esr" in r["data"]["programs"] and "firefox" not in r["data"]["programs"], r)
    r = osyr("box", "install", "yt-dlp", "ytdlp")   # the exact name and its alias together: once
    check("alias-and-exact-together", r.get("ok") and r["data"]["installed"] == ["yt-dlp"], r)
    r = osyr("box", "install", "telegram")   # in the table, but its package is not in this Debian
    check("alias-package-missing", r.get("code") == "BOX_NO_SUCH_PROGRAM" and "telegram-desktop" in r.get("hint", "")
          and "web.telegram.org" in r.get("hint", "") and r["data"].get("debian_name") == "telegram-desktop", r)
    last = next((c for c in reversed(calls()) if c[0] == "exec" and "install" in c), [])
    check("alias-missing-installs-nothing", "telegram-desktop" not in last and "telegram" not in last, last)
    r = osyr("box", "install", "vlc-foo")   # nothing by that name: near names (programs first) from the box's list
    check("no-match-suggests", r.get("code") == "BOX_NO_SUCH_PROGRAM"
          and r["data"].get("similar") == ["vlc", "vlc-plugin-base", "vlc-data", "libvlc-dev"]
          and "Names that are close: vlc, vlc-plugin-base, vlc-data, libvlc-dev." in r.get("hint", "")
          and "box search vlc-foo" in r.get("hint", ""), r)
    r = osyr("box", "install", "zzzqqq")
    check("no-match-no-suggestions", r.get("code") == "BOX_NO_SUCH_PROGRAM" and not r["data"].get("similar")
          and "close" not in r.get("hint", "") and "box search zzzqqq" in r.get("hint", ""), r)
    # Hostile names are data: refused before any command is run
    n = len(calls())
    for bad in ("firefox;reboot", "$(reboot)", "-o=APT::x", "telegram\n", "Telegram", "a" * 90):
        r = osyr("box", "install", bad)
        check(f"alias-hostile-{bad[:12]!r}", r.get("code") in ("BOX_BAD_NAME", "USAGE"), r)
    check("alias-hostile-no-call", len(calls()) == n, calls()[n:])
    # A pattern character in a name is escaped for the search, which takes a pattern
    r = osyr("box", "install", "c++x..")
    last = next((c for c in reversed(calls()) if c[0] == "exec" and "--names-only" in c), [])
    check("similar-escapes-pattern", r.get("code") == "BOX_NO_SUCH_PROGRAM" and last[-1] == r"c\+\+x\.\." and "sh" not in last, (r, last))
    # The table itself: every name and package is a package name; no name is its own package; notes only for names in it
    names = json.load(open(os.path.join(LIB, "osyr", "box_names.json")))
    ok = all(PKGNAME.fullmatch(k) and PKGNAME.fullmatch(v) and k != v for k, v in names["aliases"].items()) \
        and set(names["notes"]) <= set(names["aliases"])
    check("alias-table-valid", ok and len(names["aliases"]) >= 20 and names["aliases"]["telegram"] == "telegram-desktop", names)

    # --- Making an older box again, cut at every step -------------------------------------------
    # Whatever stops it and wherever, the next command finds the box under its name, with every
    # program, made again, and nothing is left over. Each step is cut in every way (being asked
    # to stop, which is what the chat does at its time limit, at three of them: it is handled as Ctrl+C is).
    name = "osyr-box"
    steps = [("stop", [name]), ("commit", [name]), ("create", [name + "-new"]), ("start", [name + "-new"]),
             ("rename", [name, name + "-old"]), ("rename", [name + "-new", name]), ("rm", [name + "-old"])]
    want = sorted(read_box()["packages"])   # hello, vlc and the marker of the cases above
    for case, how, when in (("remake-engine-fails", "fail", "before"), ("remake-ctrl-c", "int", "before"),
                            ("remake-asked-to-stop", "term", "before"), ("remake-dies-before-step", "kill", "before"),
                            ("remake-dies-after-step", "kill", "after")):
        bad = []
        for i, (at, names) in enumerate(steps):
            step = f"{i + 1}-{at}"
            if how == "term" and i not in (1, 2, 5):
                continue
            mend()
            age_box()
            trip(at, names, how, when)
            first = osyr("box", "run", "hello")
            if os.path.exists(os.path.join(STATE, "trip.json")):
                bad.append(f"{step}: never reached")
                os.unlink(os.path.join(STATE, "trip.json"))
            if how != "kill":
                # It had the chance to put things back, and did: the box is under its name, whole
                # (the old one, or the new one if the names had already changed), and no half-made one
                box = read_box() or {}
                if sorted(box.get("packages", [])) != want or os.path.exists(NEW):
                    bad.append(f"{step}: left {sorted(os.listdir(STATE))} {first.get('code')}")
            else:
                # The command that comes next never says there is no box
                status = osyr("box", "status")
                if not status.get("data", {}).get("created"):
                    bad.append(f"{step}: status {status}")
            r = osyr("box", "run", "hello")
            box = read_box() or {}
            if not (r.get("ok") and box.get("layout") == LAYOUT and box.get("running") and sorted(box["packages"]) == want
                    and not os.path.exists(OLD) and not os.path.exists(NEW)):
                bad.append(f"{step}: after the next command {r.get('code')} {box} {sorted(os.listdir(STATE))}")
        check(case, not bad, bad)
    # A failure says the box was left as it was, and it was: under its name the whole time
    mend()
    age_box()
    trip("start", [name + "-new"], "fail")
    n = len(calls())
    r = osyr("box", "run", "hello")
    names = [c[0] for c in calls()[n:]]
    check("remake-failure-old-box-keeps-name", r.get("code") == "BOX_UPGRADE_FAILED" and read_box()["layout"] == ""
          and not os.path.exists(NEW) and not os.path.exists(OLD) and "rename" not in names, (r, names))
    # Died with the new box in place and the old one not yet deleted: only the delete is left to do
    mend()
    age_box()
    trip("rename", [name + "-new", name], "kill", "after")
    osyr("box", "run", "hello")
    n = len(calls())
    r = osyr("box", "run", "hello")
    names = [c[0] for c in calls()[n:]]
    check("remake-finished-not-repeated", r.get("ok") and "commit" not in names and "rm" in names and not os.path.exists(OLD)
          and read_box()["layout"] == LAYOUT, (r, names))
    # Only the old one left (the names were being changed, or a remake of the version before was
    # cut): it goes back under its name before anything else, for a command that only looks too
    mend()
    os.rename(BOX, OLD)
    r = osyr("box", "status")
    check("old-box-alone-put-back", r.get("ok") and r["data"]["created"] is True and os.path.exists(BOX)
          and not os.path.exists(OLD) and sorted(read_box()["packages"]) == want, r)
    mend()
    os.rename(BOX, OLD)
    r = osyr("app", "run", "vlc", "--wait", "1")
    check("old-box-alone-app-opens", r.get("ok") and os.path.exists(BOX) and not os.path.exists(OLD), r)
    osyr("app", "stop", "vlc")
    # An old one beside a box that was not made from it is nobody's leftover: it is not deleted
    mend()
    box = read_box()
    json.dump(dict(box, remade=""), open(BOX, "w"))
    json.dump(dict(box, packages=["other"]), open(OLD, "w"))
    r = osyr("box", "run", "hello")
    kept = os.path.exists(OLD)
    json.dump(box, open(BOX, "w"))
    r2 = osyr("box", "run", "hello")
    check("old-box-deleted-only-beside-its-copy", r.get("ok") and kept and r2.get("ok") and not os.path.exists(OLD), (r, r2, kept))
    # The delete of the old box drags on: the new box is ready all the same, and the command says
    # so; the next command finishes the delete
    mend()
    age_box()
    trip("rm", [name + "-old"], "slow", seconds=40)
    r = osyr("box", "run", "hello", patch="box.OLD_DELETE_TIMEOUT = 1", timeout=30)
    slow = (r.get("ok"), (read_box() or {}).get("layout"), os.path.exists(OLD))
    r2 = osyr("box", "run", "hello")
    check("slow-delete-is-not-a-failure", slow == (True, LAYOUT, True) and r2.get("ok") and not os.path.exists(OLD), (r, slow, r2))
    # While one command makes the box again, another neither starts a second remake nor takes
    # the half-made box for a leftover
    mend()
    age_box()
    shutil.copy(BOX, NEW)
    n = len(calls())
    with open(os.path.join(HOME, ".local", "share", "osyr", "box", "remake.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        r = osyr("box", "run", "hello")
        r2 = osyr("box", "status")
    names = [c[0] for c in calls()[n:]]
    check("one-remake-at-a-time", r.get("code") == "BOX_BUSY" and "wait" in r.get("hint", "").lower() and os.path.exists(NEW)
          and r2.get("ok") and r2["data"]["created"] and not {"stop", "commit", "rm", "rename"} & set(names), (r, r2, names))
    # ...and with nobody at work, that half-made one is a leftover: deleted, and the box made again
    r = osyr("box", "run", "hello")
    check("half-made-box-deleted", r.get("ok") and not os.path.exists(NEW) and read_box()["layout"] == LAYOUT
          and sorted(read_box()["packages"]) == want, r)
    # The chat asks whether a remake is due, to wait longer and show the progress
    def due():
        p = subprocess.run([sys.executable, "-B", "-c", "from osyr import box\nprint(box.remake_due())"],
                           capture_output=True, text=True, env=ENV, cwd=HOME)
        return p.stdout.strip()
    mend()
    json.dump(dict(read_box(), layout=LAYOUT), open(BOX, "w"))
    answers = [due()]
    age_box()
    answers.append(due())
    os.rename(BOX, OLD)
    answers.append(due())
    os.rename(OLD, BOX)
    check("remake-due", answers == ["False", "True", "True"] and read_box()["layout"] == "", answers)

    # --- An older box and no room to make it again ---------------------------------------------
    mend()
    age_box()
    # (the box is old here.) Opening a program says why not and what to do, before anything is
    # stopped or saved; removing a program works on the box as it is, and frees the room
    json.dump(sorted(set(json.load(open(os.path.join(HOME, ".local", "share", "osyr", "box", "installed.json"))) + ["hello-marker"])),
              open(os.path.join(HOME, ".local", "share", "osyr", "box", "installed.json"), "w"))
    n = len(calls())
    r = osyr("app", "run", "vlc", "--wait", "1", patch="box.free_mb = lambda: 100")
    names = [c[0] for c in calls()[n:]]
    check("old-box-no-room-says-what-to-do", r.get("code") == "BOX_DISK_FULL" and "osyr box remove" in r.get("hint", "")
          and "100" in r["hint"] and not {"stop", "commit", "create"} & set(names) and r["data"].get("needed_mb") == 501, (r, names))
    n = len(calls())
    r = osyr("box", "remove", "hello-marker", patch="box.free_mb = lambda: 100")
    names = [c[0] for c in calls()[n:]]
    box = read_box()
    check("old-box-remove-without-remake", r.get("ok") and "hello-marker" not in box["packages"] and box["layout"] == ""
          and not {"commit", "create", "rename"} & set(names), (r, names, box))
    want = sorted(box["packages"])
    r = osyr("box", "run", "hello")
    check("old-box-remade-once-there-is-room", r.get("ok") and read_box()["layout"] == LAYOUT and sorted(read_box()["packages"]) == want, r)

    # --- A link where the box expects a folder ------------------------------------------------
    mend()
    # The box that exists: looked at before every start, and before an older box is stopped and saved
    for case, folder in (("start-refuses-config-link", ".config"), ("start-refuses-local-share-link", ".local/share"),
                         ("start-refuses-hidden-link", ".ssh")):
        back = as_link(folder)
        new_session()
        n = len(calls())
        r = osyr("box", "run", "hello")
        back()
        names = [c[0] for c in calls()[n:]]
        check(case, r.get("code") == "BOX_BAD_FOLDER" and os.path.join(HOME, folder) + " is a link" in r.get("hint", "")
              and "start" not in names and "exec" not in names, (r, names))
    r = osyr("box", "run", "hello")
    check("start-with-real-folders", r.get("ok") and read_box()["running"], r)
    age_box()
    back = as_link(".config")
    n = len(calls())
    r = osyr("box", "run", "hello")
    back()
    names = [c[0] for c in calls()[n:]]
    check("remake-refuses-link-before-saving", r.get("code") == "BOX_BAD_FOLDER" and ".config is a link" in r.get("hint", "")
          and not {"stop", "commit", "create", "start", "rename"} & set(names) and read_box()["running"], (r, names))
    r = osyr("box", "run", "hello")
    check("remake-after-link-gone", r.get("ok") and read_box()["layout"] == LAYOUT and sorted(read_box()["packages"]) == want, r)
    mend()
    # A hidden folder deleted since the box was made is made again (private) at the next start
    shutil.rmtree(os.path.join(HOME, ".gnupg"))
    new_session()
    r = osyr("box", "run", "hello")
    check("missing-hidden-folder-made-again", r.get("ok") and oct(os.stat(os.path.join(HOME, ".gnupg")).st_mode & 0o777) == "0o700", r)

    # Removing, and deleting the box (asks first)
    r = osyr("box", "remove", "ffmpeg")
    check("remove-not-installed", r.get("code") == "BOX_NOT_INSTALLED", r)
    r = osyr("box", "remove", "vlc")
    check("remove", r.get("ok") and osyr("box", "list")["data"] == {"programs": ["firefox-esr", "hello", "yt-dlp"], "applications": []}, r)
    r = osyr("box", "update")
    check("update", r.get("ok") and r["data"]["upgraded"] == 3, r)
    r = osyr("box", "reset")
    check("reset-asks", r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm") and os.path.exists(os.path.join(STATE, "box.json")), r)
    r = osyr("box", "reset", "--confirm", r.get("confirm") or "x")
    check("reset", r.get("ok") and not os.path.exists(os.path.join(STATE, "box.json"))
          and osyr("box", "list")["data"]["programs"] == [], r)

    # --- No box yet: the folders are looked at before it is made (and before the download) ------
    def refused(case, r, path, word, n):
        names = [c[0] for c in calls()[n:]]
        check(case, r.get("code") == "BOX_BAD_FOLDER" and f"{path} {word}" in r.get("hint", "") and "try again" in r["hint"]
              and not {"pull", "create", "start"} & set(names) and not os.path.exists(BOX), (r, names))

    for case, folder in (("create-refuses-config-link", ".config"), ("create-refuses-local-share-link", ".local/share"),
                         ("create-refuses-hidden-link", ".local/share/keyrings")):
        back = as_link(folder)
        n = len(calls())
        r = osyr("box", "install", "hello")
        back()
        refused(case, r, os.path.join(HOME, folder), "is a link", n)
    # A link to nothing, where the folder was never made
    shutil.rmtree(os.path.join(HOME, ".password-store"))
    os.symlink(os.path.join(HOME, "nowhere"), os.path.join(HOME, ".password-store"))
    n = len(calls())
    r = osyr("box", "install", "hello")
    refused("create-refuses-link-to-nothing", r, os.path.join(HOME, ".password-store"), "is a link", n)
    check("nothing-made-through-a-link", not os.path.exists(os.path.join(HOME, "nowhere")))
    os.unlink(os.path.join(HOME, ".password-store"))
    # A file there
    open(os.path.join(HOME, ".password-store"), "w").close()
    n = len(calls())
    r = osyr("box", "install", "hello")
    refused("create-refuses-file", r, os.path.join(HOME, ".password-store"), "is a file", n)
    os.unlink(os.path.join(HOME, ".password-store"))
    # A folder that is somebody else's (it cannot be given away without privileges: the answer
    # about that one folder is changed instead)
    theirs = os.path.join(HOME, ".local", "state")
    n = len(calls())
    r = osyr("box", "install", "hello", env={"THEIRS": theirs}, patch=(
        "real = os.lstat\n"
        "def lstat(path, *a, **k):\n"
        "    st = list(real(path, *a, **k))\n"
        "    st[4] += str(path) == os.environ['THEIRS']\n"
        "    return os.stat_result(st)\n"
        "os.lstat = lstat"))
    refused("create-refuses-folder-not-yours", r, theirs, "does not belong to you", n)
    # A home with real folders, some of them missing: made, and the box with them
    shutil.rmtree(os.path.join(HOME, ".local", "state"))
    r = osyr("box", "install", "hello")
    check("create-with-real-folders", r.get("ok") and read_box()["layout"] == LAYOUT and read_box()["running"]
          and os.path.isdir(os.path.join(HOME, ".password-store")) and os.path.isdir(os.path.join(HOME, ".local", "state", "falken")), r)
    osyr("box", "reset", "--confirm", "reset")

    # --- osyr box convert: LibreOffice in a container of its own for each conversion ---------------
    docs = os.path.join(HOME, "Documents")
    os.makedirs(docs, exist_ok=True)
    letter = os.path.join(docs, "Carta.odt")
    open(letter, "wb").write(b"PK fake odt")
    box_before = read_box()
    r = osyr("box", "convert", letter, "--to", "pdf")
    check("convert-not-installed", r.get("code") == "CONVERT_NOT_INSTALLED" and "--install" in r.get("hint", "")
          and not os.path.exists(os.path.join(docs, "Carta.pdf")), r)
    open(os.path.join(STATE, "offline"), "w").close()
    r = osyr("box", "convert", "--install")
    check("convert-install-offline", r.get("code") == "BOX_DOWNLOAD_FAILED"
          and not os.path.exists(os.path.join(STATE, "convert-image")), r)
    os.unlink(os.path.join(STATE, "offline"))
    r = osyr("box", "convert", "--install")
    made = json.load(open(os.path.join(STATE, "convert-made.json")))["script"] if r.get("ok") else ""
    check("convert-install", r.get("ok") and os.path.exists(os.path.join(STATE, "convert-image"))
          and "libreoffice-nogui" in made and "--no-install-recommends" in made, r)
    check("convert-install-leaves-the-box-alone", read_box() == box_before, read_box())
    check("convert-install-again", osyr("box", "convert", "--install")["data"].get("already") is True)
    n = len(calls())
    r = osyr("box", "convert", letter, "--to", "pdf")
    run = next((c for c in calls()[n:] if c[0] == "run"), [])
    check("convert-pdf", r.get("ok") and r["data"]["output"] == os.path.join(docs, "Carta.pdf")
          and open(os.path.join(docs, "Carta.pdf"), "rb").read().startswith(b"%PDF"), r)
    mounts = [run[i + 1] for i, a in enumerate(run[:-1]) if a == "-v"]
    check("convert-sees-only-a-copy", len(mounts) == 3 and not any(m.startswith(docs) or m.split(":")[0] == HOME
                                                                    for m in mounts)
          and any(m.endswith(":/work/in:ro") for m in mounts), mounts)
    check("convert-no-network-no-privileges", all(x in run for x in ("--network=none", "--cap-drop=all", "--read-only",
                                                                     "--rm", "--userns=keep-id"))
          and "no-new-privileges" in run, run)
    check("convert-macros-off", "-env:UserInstallation=file:///work/profile" in run, run)
    check("convert-tidies", os.listdir(os.path.join(HOME, ".cache", "osyr", "convert")) == [])
    r = osyr("box", "convert", letter, "--to", "pdf")
    check("convert-never-overwrites", r.get("code") == "CONVERT_EXISTS", r)
    r = osyr("box", "convert", letter, "--to", "docx", "--out", os.path.join(HOME, "out-copy.docx"))
    last = [c for c in calls() if c[0] == "run"][-1]
    check("convert-docx-out", r.get("ok") and os.path.exists(os.path.join(HOME, "out-copy.docx"))
          and last[last.index("--convert-to") + 1] == "docx:MS Word 2007 XML", r)
    r = osyr("box", "convert", letter, "--to", "docx", "--out", docs)
    check("convert-out-folder", r.get("ok") and r["data"]["output"] == os.path.join(docs, "Carta.docx"), r)
    os.makedirs(os.path.join(HOME, ".ssh"), exist_ok=True)
    open(os.path.join(HOME, ".ssh", "id_ed25519.odt"), "w").write("x")
    for case, a in (("convert-refuses-hidden", (os.path.join(HOME, ".ssh", "id_ed25519.odt"), "--to", "pdf")),
                    ("convert-refuses-outside-home", ("/etc/hostname", "--to", "pdf")),
                    ("convert-refuses-hidden-out", (letter, "--to", "txt", "--out", os.path.join(HOME, ".ssh", "x.txt")))):
        check(case, osyr("box", "convert", *a).get("code") == "CONVERT_NOT_ALLOWED", a)
    os.symlink(letter, os.path.join(docs, "link.odt"))
    check("convert-refuses-link", osyr("box", "convert", os.path.join(docs, "link.odt"), "--to", "pdf").get("code")
          == "CONVERT_NO_FILE")
    open(os.path.join(docs, "script.sh"), "w").write("x")
    check("convert-refuses-other-files", osyr("box", "convert", os.path.join(docs, "script.sh"), "--to", "pdf")
          .get("code") == "CONVERT_BAD_FORMAT")
    open(os.path.join(STATE, "convert-fail"), "w").close()
    r = osyr("box", "convert", letter, "--to", "odt", "--out", os.path.join(docs, "x.odt"))
    check("convert-fails-says-so", r.get("code") == "CONVERT_FAILED" and not os.path.exists(os.path.join(docs, "x.odt")), r)
    os.unlink(os.path.join(STATE, "convert-fail"))
    open(os.path.join(STATE, "convert-slow"), "w").close()
    r = osyr("box", "convert", letter, "--to", "odt", "--out", os.path.join(docs, "x.odt"), env={"OSYR_CONVERT_TIMEOUT": "2"})
    check("convert-time-limit", r.get("code") == "CONVERT_TIMEOUT" and not os.path.exists(os.path.join(docs, "x.odt"))
          and any(c[:2] == ["rm", "-f"] and c[-1].startswith("osyr-convert-") for c in calls()), r)
    os.unlink(os.path.join(STATE, "convert-slow"))
    # the result's place is judged where it really is, and its name must say what it is
    os.makedirs(os.path.join(HOME, ".config", "autostart"), exist_ok=True)
    os.symlink(os.path.join(HOME, ".config", "autostart"), os.path.join(HOME, "starts"))
    os.symlink(os.path.join(HOME, ".ssh"), os.path.join(HOME, "keys"))
    for case, out, code in (
            ("convert-refuses-login-out", os.path.join(HOME, ".config", "autostart", "x.txt"), "CONVERT_NOT_ALLOWED"),
            ("convert-refuses-login-folder-link", os.path.join(HOME, "starts", "x.txt"), "CONVERT_NOT_ALLOWED"),
            ("convert-refuses-hidden-folder-link", os.path.join(HOME, "keys", "x.txt"), "CONVERT_NOT_ALLOWED"),
            ("convert-refuses-login-file", os.path.join(HOME, ".profile"), "CONVERT_NOT_ALLOWED"),
            ("convert-refuses-other-extension", os.path.join(HOME, "x.desktop"), "CONVERT_BAD_OUT"),
            ("convert-refuses-desktop-in-autostart", os.path.join(HOME, ".config", "autostart", "x.desktop"),
             "CONVERT_NOT_ALLOWED")):
        was = open(out).read() if os.path.isfile(out) else None   # (~/.profile: made before the box, read-only in it)
        r = osyr("box", "convert", letter, "--to", "txt", "--out", out)
        check(case, r.get("code") == code and (not os.path.lexists(out) if was is None else open(out).read() == was), r)
    check("convert-refuses-hidden-input-link", osyr("box", "convert", os.path.join(HOME, "keys", "id_ed25519.odt"),
                                                    "--to", "pdf").get("code") == "CONVERT_NOT_ALLOWED")
    # limits: memory, processes, and what LibreOffice writes goes into a small memory folder first
    n = len(calls())
    r = osyr("box", "convert", letter, "--to", "odt", "--out", os.path.join(docs, "limits.odt"))
    run = next((c for c in calls()[n:] if c[0] == "run"), [])
    tmpfs = [run[i + 1] for i, a in enumerate(run[:-1]) if a == "--tmpfs"]
    check("convert-limits", r.get("ok") and "--memory=2g" in run and "--pids-limit=256" in run
          and "/work/made:rw,size=200m,mode=1777" in tmpfs
          and run[run.index("--outdir") + 1] == "/work/made", run)

    # Every podman call of the whole run (pm, box run's, the terminal's, the camera's, osyr app's, the converter's) had
    # podman's settings pinned to the image's
    lines = env_lines()
    check("podman-settings-pinned-everywhere", len(lines) > 50 and all(pinned(x) for x in lines),
          [x for x in lines if not pinned(x)][:3])
    print(f"{count[0] - len(failed)}/{count[0]} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
