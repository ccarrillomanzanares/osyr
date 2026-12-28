"""osyr box — programs that are not in OSYR, installed in a box.

OSYR's own system is replaced as a whole by updates and has no package manager.
What the user asks to install goes into "the box": a container with Debian
stable, run by podman as the user (no root), with Debian's own package manager
inside. There is one box per user; it is created the first time something is
installed and lives in the user's folder (~/.local/share/containers), so it
survives system updates.

The box is there to keep the system clean, not to distrust the programs: they
see the user's folder, the screen and the sound, like programs on any Linux.
They do not see what holds keys and passwords (HIDDEN), nor the system itself, nor the session's
folder ($XDG_RUNTIME_DIR): only a folder of their own in its place (VIEW, see view), with a Wayland
socket that sway treats as sandboxed (osyr/wlsec.py) and the sound's socket; never the session's bus,
its user manager, sway's control socket, the assistant's inbox or OSYR's own sockets.
Programs that only speak X11 reach the session's Xwayland through the folder of its
sockets (X11_DIR), mounted when the box is made: a box made before OSYR had Xwayland
lacks it, and 'osyr box upgrade' makes it again without losing its programs. The same is done
by itself, the next time the box is used, for a box made with an older LAYOUT (what it hides
and how).

Graphical programs installed here are opened with 'osyr app'; programs
without a window, and scripts that need the box's programs (python3 <file>), with
'osyr box run'; the person's own terminal in the box is 'osyr box shell' and 'osyr box term' (see there). A command of 'box run' that opens a window is left running, its window
on a workspace of its own (see run).

State, in ~/.local/share/osyr/box/:
  installed.json  the packages the user asked for (not their dependencies)
  apps.json       the applications found in the box, for 'osyr app'
  lists           its date is the last time the package lists were downloaded
  remake.lock     held by the command that is making the box again (see remake)
  run.out, run.err  what the last 'box run' wrote (kept while a program it left open runs)
  camera.json     the programs the person allowed to use the camera (0600); camera.log: each use, start and end
  camera.lock, camera.use  held, and what has the camera, while 'box term --camera' runs
  microphone.json  the programs the person allowed to use the microphone (0600); microphone.log: each use, start and end
  microphone.lock, microphone.use  held, and what has the microphone, while 'box term --microphone' runs
"""
import contextlib
import errno
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time

from . import memorder
from . import wlsec
from . import ownfolders
from . import zones
from . import yesno
from .result import Result, fail

PODMAN = os.environ.get("OSYR_PODMAN", "podman")
# Podman's settings, the image's only: every podman call of OSYR runs with these (podman_env()). Without them podman
# also reads ~/.config/containers (containers.conf and its .d, storage.conf, registries.conf.d, mounts.conf,
# policy.json, registries.d, certs.d, auth.json) and ~/.docker: places a program could write to give the next box
# OCI hooks or a helper to run outside, a folder of the home mounted in, or another registry. Read from podman
# 5.7's code (go.podman.io/common/pkg/config, storage/types, image/v5): CONTAINERS_CONF makes it read that one
# file and nothing of the home's; CONTAINERS_STORAGE_CONF the same for storage; REGISTRY_AUTH_FILE skips the home's
# credentials. CONTAINERS_REGISTRIES_CONF does NOT stop ~/.config/containers/registries.conf.d from being merged,
# and policy.json, mounts.conf, registries.d and certs.d have no variable at all: those are closed by the box never
# seeing ~/.config/containers (zones.OWN_DIRS) and the assistant never writing there. docs/SECURITY.md 4.
PODMAN_CONF = "/usr/share/containers/osyr"
PODMAN_ENV = {"CONTAINERS_CONF": f"{PODMAN_CONF}/containers.conf",
              "CONTAINERS_STORAGE_CONF": f"{PODMAN_CONF}/storage.conf",
              "CONTAINERS_REGISTRIES_CONF": "/etc/containers/registries.conf",
              "REGISTRY_AUTH_FILE": f"{PODMAN_CONF}/auth.json"}
# Variables that would send podman elsewhere (another engine, another storage driver, settings added on top): dropped
PODMAN_ENV_DROP = ("CONTAINERS_CONF_OVERRIDE", "CONTAINER_HOST", "CONTAINER_CONNECTION", "CONTAINER_SSHKEY",
                   "CONTAINER_PASSPHRASE", "DOCKER_CONFIG", "DOCKER_HOST", "STORAGE_DRIVER", "STORAGE_OPTS",
                   "REGISTRIES_CONFIG_PATH")
IMAGE = os.environ.get("OSYR_BOX_IMAGE", "docker.io/library/debian:stable")
NAME = os.environ.get("OSYR_BOX_NAME", "osyr-box")
LISTS_MAX_AGE = 24 * 3600   # the package lists are downloaded again after a day
MIN_FREE_MB = 500           # below this, nothing is installed
COVER = "tmpfs-size=64k,tmpfs-mode=0700,notmpcopyup"   # an empty folder over one the box must not see
OUT_MAX = 2800              # characters of output the model sees from 'box run'
WATCH_SECONDS = 0.5         # how often 'box run' looks for a window of the command while it runs
PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.-]{1,80}")    # the whole name (fullmatch): no other character, a line break included
SEARCH_WORD = re.compile(r"[\w+.][\w+.-]{1,39}")       # the whole word, and never one that reads as an option
# Folders of the user that the programs in the box do not see: keys, passwords,
# the assistant's own configuration, conversations and logs, Falken's records and the
# box itself. The list is the whole system's (osyr/zones.py); the last three of the
# session's folder are the container engine's own.
# (not ~/osyr-keys, which hardly anyone has: covering it would make it in every home, check_folders)
HIDDEN = tuple(d for d in zones.HIDDEN_DIRS if d != "osyr-keys")
# What the session runs or loads from the home (zones.SESSION_FILES, SESSION_DIRS): read-only in the box, each mounted
# onto itself. A missing one is made first (the mount's place), empty, or with these contents where an empty file
# would not read as a missing one: bash reads ~/.bash_login or ~/.profile only when there is no ~/.bash_profile, and
# readline reads /etc/inputrc only when there is no ~/.inputrc.
READ_ONLY_FILES = zones.SESSION_FILES
READ_ONLY_DIRS = zones.SESSION_DIRS
MADE_CONTENT = {
    ".bash_profile": "# Made by OSYR before its box started (the box may not make this file). It reads what bash reads\n"
                     "# when there is no ~/.bash_profile. Yours to change.\n"
                     "if [ -r ~/.bash_login ]; then . ~/.bash_login; elif [ -r ~/.profile ]; then . ~/.profile; fi\n",
    ".inputrc": "# Made by OSYR before its box started (the box may not make this file): the system's, as without it.\n"
                "$include /etc/inputrc\n",
}
# Git in the box keeps its settings here (GIT_CONFIG_GLOBAL), never in ~/.gitconfig or ~/.config/git, which git run
# outside reads (a setting there can run a program: core.pager, core.fsmonitor, aliases with !)
BOX_GITCONFIG = ".config/osyr-box/gitconfig"
HIDDEN_RUNTIME = zones.BOX_RUNTIME + ("containers", "libpod", "crun")   # (covered up to layout 3; made at every start)
# The session's folder as the box sees it (layout 4 on): VIEW, a folder of its own in the session's folder, mounted
# where the session's folder is. It holds only what view() puts there, and what the box's programs make there
# themselves: nothing that appears later in the session's folder is seen from the box (an allow-list, not a list
# of what to hide). Everything else of the session's folder stays out: the session's bus (bus) and through it the
# user manager (systemd/private), sway's control socket (sway-ipc.*.sock, which runs any command outside), the
# assistant's inbox (osyr-chat.inbox), the voice recordings, OSYR's and Falken's folders, PipeWire's own sockets
# (pipewire-0, pipewire-0-manager), the terminal server, any agent socket. docs/SECURITY.md, "The box's view of
# the session".
VIEW = "osyr-box"
VIEW_CAMERA = "osyr-box-camera"   # the camera's container's own view (camera_session): the same two sockets, nothing else
VIEW_WAYLAND = "wayland-0"   # the sandboxed Wayland socket in VIEW (osyr/wlsec.py): WAYLAND_DISPLAY in the box
# THE microphone switch, the only one: whether a program of the box may record from the microphone. Either way the
# box's sound is a PulseAudio server of its own (the user unit osyr-box-pulse.service, started here when needed),
# never the session's pipewire-pulse: that one loads any module a client asks for (OSYR's recordings need it), and a
# module runs outside the box (module-ladspa-sink loads a library by its path). The box's server loads none.
#   True: its clients get the ordinary access (/usr/share/pipewire/osyr-box-pulse-mic.conf): sound out and in.
#   False: its clients come with access "osyr-box" (/usr/share/pipewire/osyr-box-pulse.conf), and WirePlumber gives
#   them no capture node (/usr/share/wireplumber/scripts/client/osyr-box-access.lua): sound out only.
# When that server cannot be started the box gets no sound at all, never the session's socket. A change takes effect
# at the box's next start (the next session, or osyr box upgrade): the server is started again with the other file
# (a session whose file still says the other one, such as one written by an earlier build, gets the restart too).
# False since v0.71.0 (the owner's decision, 22 Dec 2026): the box's programs play sound but cannot record. This switch
# is never turned on by a command. What opens the microphone is a grant for ONE program (osyr box microphone allow,
# osyr box term --microphone; mic_session): that program runs in a container of its own, with a sound server of its own
# (osyr-box-mic-pulse.service) whose socket is linked only into that container's view, so the box's programs never
# have a way to it.
MICROPHONE = False
PULSE_BOX = "osyr-box-pulse/native"               # in $XDG_RUNTIME_DIR: osyr-box-pulse.service's socket
PULSE_BOX_UNIT = "osyr-box-pulse.service"
VIEW_MIC = "osyr-box-mic"                         # the microphone program's container's own view (mic_session)
PULSE_MIC = "osyr-box-mic-pulse/native"           # in $XDG_RUNTIME_DIR: osyr-box-mic-pulse.service's socket
PULSE_MIC_UNIT = "osyr-box-mic-pulse.service"
PULSE_BOX_ENV = "osyr/box-pulse.env"              # in $XDG_RUNTIME_DIR (hidden from the box): which of its two files
PULSE_BOX_CONF = {True: "osyr-box-pulse-mic.conf", False: "osyr-box-pulse.conf"}
# What the box was made with: raise it whenever the way the box is made changes what it hides,
# and 'ensure' makes an older box again (keeping its programs). A box with no label is layout 0.
#   1  every hidden folder made before the box, and every folder above one a mount point
#   2  ~/.cache/falken/browser hidden too (WebKit's cache of the Falken browser was there before 7 Dec)
#   3  the folders the other browser loads programs from (zones.BROWSER_CODE_DIRS: native messaging hosts and the
#      like in ~/.mozilla and ~/.config/mozilla); a Firefox in the box keeps its profile in ~/.mozilla/firefox.
#      Made in the same release as the box's place when memory runs out (--oom-score-adj, memorder.BOX): a box of
#      layout 2 or lower is made again by itself and gets both; memory_place_ok() then only catches a box of layout 3
#      made by a build that had the folders and not the value (osyr box upgrade, by hand)
#   4  the session's folder: the box's own (VIEW), not the whole of it with a few folders covered
#   5  ~/.osyr-browser hidden too (the browser's own user folder, zones.OWN_DIRS)
LAYOUT = 5
LAYOUT_LABEL = "osyr.box.layout"
# Where sway's Xwayland listens (wlroots makes the folder when sway starts, even though Xwayland
# itself is started only when the first X11 program asks)
X11_DIR = os.environ.get("OSYR_X11_DIR", "/tmp/.X11-unix")
KEEP_IMAGE = "osyr-box-base"   # what 'box upgrade' keeps of the old box: the new one is made from it
# While the box is made again (remake): the new one is built under NEW and the old one keeps the
# name until the new one has started; the old one then waits under OLD to be deleted. Either can
# be left behind by a remake that was cut: settle() puts that right before any other command.
NEW = NAME + "-new"
OLD = NAME + "-old"
REMADE_LABEL = "osyr.box.remade"   # on a box made from the saved image of another: it holds all that one held
OLD_DELETE_TIMEOUT = 120


class BoxError(Exception):
    def __init__(self, code, hint=None, data=None):
        super().__init__(code)
        self.code, self.hint, self.data = code, hint, data or {}


def home():
    return os.path.expanduser("~")


def state_dir():
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(home(), ".local", "share"), "osyr", "box")


def runtime_dir():
    return os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"


def say(text):
    """Progress, for the person: to stderr, so that the JSON on stdout stays alone."""
    print(text, file=sys.stderr, flush=True)


def load(name, default):
    try:
        with open(os.path.join(state_dir(), name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save(name, value):
    ownfolders.makedirs(state_dir())
    tmp = os.path.join(state_dir(), name + ".tmp")
    with open(tmp, "w") as f:
        json.dump(value, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(state_dir(), name))


# --- podman ------------------------------------------------------------------------------

def podman_env(base=None):
    """The environment every podman call of OSYR runs with: the session's, with podman's settings pinned to the
    image's (PODMAN_ENV)."""
    env = {k: v for k, v in (os.environ if base is None else base).items() if k not in PODMAN_ENV_DROP}
    env.update(PODMAN_ENV)
    return env


def podman_config_found():
    """Traced once per start (code only, never the names inside): a ~/.config/containers that is not empty, which
    podman no longer reads for OSYR (PODMAN_ENV) but which someone made. Never stops anything."""
    path = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.join(home(), ".config"), "containers")
    try:
        if not os.listdir(path):
            return False
    except OSError:
        return False
    try:
        from . import trace
        trace.record("box", "podman-config", "BOX_PODMAN_CONFIG_IGNORED")
    except Exception:  # noqa: BLE001 (a trace never stops the box)
        pass
    return True


def pm(*args, timeout=120, check=False):
    """Runs podman. Raises BoxError if it is missing or (with check) if it fails."""
    try:
        p = subprocess.run([PODMAN, *args], capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, env=podman_env())
    except FileNotFoundError:
        raise BoxError("BOX_NO_ENGINE", "This OSYR image cannot install programs (no container engine).")
    except subprocess.TimeoutExpired:
        raise BoxError("BOX_TIMEOUT", "It took too long. Check the Internet connection and try again.",
                       {"seconds": timeout})
    if check and p.returncode != 0:
        raise BoxError("BOX_FAILED", None, {"error": (p.stderr or p.stdout).strip()[-400:]})
    return p


def boxes():
    """Which of the box and the two leftovers of a remake (NEW, OLD) exist, in one call."""
    p = pm("ps", "-a", "--format", "{{.Names}}", timeout=60, check=True)
    return {NAME, NEW, OLD} & set(p.stdout.split())


def exists():
    """Whether there is a box. A leftover of a remake that was cut is put right first, so that
    nobody is told there is no box while their programs sit in one."""
    return settle(busy_ok=True)


def running():
    p = pm("inspect", "--type", "container", "--format", "{{.State.Running}}", NAME)
    return p.returncode == 0 and p.stdout.strip() == "true"


def label(key, name=None):
    p = pm("inspect", "--type", "container", "--format", '{{index .Config.Labels "' + key + '"}}', name or NAME)
    return p.stdout.strip() if p.returncode == 0 else ""


def env_args():
    """The session, for a program in the box: screen, sound, language. Built from nothing (podman exec passes none
    of this command's own variables): no SWAYSOCK, I3SOCK, SSH_AUTH_SOCK, GPG_AGENT_INFO or the like. The session's
    bus is switched off by name ("disabled:", not a missing variable, with which a program would look for
    $XDG_RUNTIME_DIR/bus or start one): desktop notices of the box's programs are not shown, and a program that
    insists on a bus starts its own inside the box. WAYLAND_DISPLAY is the box's sandboxed socket, and only when
    there is one (without it, a program falls back to X11)."""
    run = runtime_dir()
    env = {"XDG_RUNTIME_DIR": run, "HOME": home(), "USER": os.environ.get("USER", "osyr"),
           "LANG": os.environ.get("LANG", "C.UTF-8"), "XDG_SESSION_TYPE": "wayland",
           "QT_QPA_PLATFORM": "wayland;xcb", "GDK_BACKEND": "wayland,x11", "MOZ_ENABLE_WAYLAND": "1",
           "SDL_VIDEODRIVER": "wayland,x11", "PULSE_SERVER": f"unix:{run}/pulse/native",
           "DBUS_SESSION_BUS_ADDRESS": "disabled:", "NO_AT_BRIDGE": "1",
           "GIT_CONFIG_GLOBAL": os.path.join(home(), BOX_GITCONFIG)}
    if view_has(VIEW_WAYLAND):
        env["WAYLAND_DISPLAY"] = VIEW_WAYLAND
    for k in ("DISPLAY", "XDG_CURRENT_DESKTOP", "TERM", "LC_ALL"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return [x for k, v in env.items() for x in ("-e", f"{k}={v}")]


# --- the session's folder as the box sees it (VIEW) ---------------------------------------------
# The folder is the box's: its programs write there (as the person), and may put links or folders where OSYR puts its
# sockets. So everything OSYR does in it goes through descriptors of folders opened without following links, never
# through a path the box could have redirected to a place outside.

def view_dir():
    return os.path.join(runtime_dir(), VIEW)


def view_has(name):
    """Whether the box's folder holds the socket name (VIEW_WAYLAND, pulse/native)."""
    try:
        return stat.S_ISSOCK(os.lstat(os.path.join(view_dir(), name)).st_mode)
    except OSError:
        return False


def _open_dir(name, dir_fd=None, make=True):
    """A folder (of the session's folder, or name inside the box's folder with dir_fd), made if missing, opened
    without following a link; one that is not a real folder of the person's is taken away first when it is in the
    box's folder (the box's programs may have put it), refused when it is not."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    for _ in range(2):
        if make:
            with contextlib.suppress(FileExistsError):
                os.mkdir(name, 0o700, dir_fd=dir_fd)
        try:
            fd = os.open(name, flags, dir_fd=dir_fd)
        except OSError as e:
            if dir_fd is None or e.errno not in (errno.ELOOP, errno.ENOTDIR):
                raise
            os.unlink(name, dir_fd=dir_fd)   # a link or a file where the folder goes
            continue
        st = os.fstat(fd)
        if st.st_uid == os.getuid():
            return fd
        os.close(fd)
        break
    raise BoxError("BOX_FAILED", f"{name} is not a folder of yours, and the box needs one there.")


def _empty(fd):
    for name in os.listdir(fd):
        if stat.S_ISDIR(os.lstat(name, dir_fd=fd).st_mode):
            shutil.rmtree(name, dir_fd=fd)
        else:
            os.unlink(name, dir_fd=fd)


def _box_pulse_conf():
    """Writes which file the box's sound server runs with (MICROPHONE) where its unit reads it; True when that
    changed (a running server must start again with the other)."""
    want = f"OSYR_BOX_PULSE_CONF={PULSE_BOX_CONF[bool(MICROPHONE)]}\n"
    path = os.path.join(runtime_dir(), PULSE_BOX_ENV)
    try:
        with open(path, "rb") as f:
            if f.read(256).decode(errors="replace") == want:
                return False
    except OSError:
        pass
    ownfolders.makedirs(os.path.dirname(path))
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(want)
    os.replace(tmp, path)
    return True


def _link_sound(vfd, mic=False):
    """pulse/native in the box's folder: a hard link to the socket of the box's own PulseAudio server (MICROPHONE),
    started (or started again with the other file) when needed. A link, not a mount, so that a server started again
    later is followed at the next command. Nothing when there is no such socket (no sound in the box, never the
    session's own). mic: the view of the one program that has the microphone (mic_session): the socket of the server
    made for it (PULSE_MIC), started afresh now, never the box's own."""
    src = os.path.join(runtime_dir(), PULSE_MIC if mic else PULSE_BOX)
    changed = True if mic else _box_pulse_conf()
    st = _socket_of_mine(src)
    if st is None or changed:
        old = (st.st_dev, st.st_ino) if st else None
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(["systemctl", "--user", "restart" if changed else "start",
                            PULSE_MIC_UNIT if mic else PULSE_BOX_UNIT],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
        st = None
        for _ in range(20):   # (its socket comes a moment after the unit has started)
            now = _socket_of_mine(src)
            if now and (now.st_dev, now.st_ino) != old:
                st = now
                break
            time.sleep(0.1)
    pfd = _open_dir("pulse", vfd)
    try:
        return _link_into(pfd, "native", src if st else None)
    finally:
        os.close(pfd)


def _link_into(dfd, name, src):
    """name in the folder dfd (of a view): a hard link to the socket src (one of the person's), or nothing when src is
    None or no such socket. What the box's programs put there under that name is taken away, never followed."""
    st = _socket_of_mine(src) if src else None
    try:
        have = os.lstat(name, dir_fd=dfd)
    except FileNotFoundError:
        have = None
    if st and have and (have.st_dev, have.st_ino) == (st.st_dev, st.st_ino):
        return True
    if have:
        if stat.S_ISDIR(have.st_mode):
            shutil.rmtree(name, dir_fd=dfd)
        else:
            os.unlink(name, dir_fd=dfd)
    if not st:
        return False
    os.link(src, name, dst_dir_fd=dfd, follow_symlinks=False)
    return True


def _socket_of_mine(path):
    """lstat of path if it is a socket of the person's, else None."""
    try:
        st = os.lstat(path)
    except OSError:
        return None
    return st if stat.S_ISSOCK(st.st_mode) and st.st_uid == os.getuid() else None


def compositor_socket():
    """The session's own Wayland socket (sway's), or None outside a session."""
    name = os.environ.get("WAYLAND_DISPLAY") or "wayland-1"
    path = name if name.startswith("/") else os.path.join(runtime_dir(), name)
    try:
        return path if stat.S_ISSOCK(os.lstat(path).st_mode) else None
    except OSError:
        return None


def _compositor_pid(path):
    """The process id of the compositor listening at path (sway), from the socket itself; None if it does not answer."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
    try:
        s.settimeout(2)
        s.connect(path)
        pid = struct.unpack("3i", s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))[0]
        return pid if pid > 0 else None
    except OSError:
        return None
    finally:
        s.close()


def wayland_listener():
    """The sandboxed Wayland socket of this sway (osyr/wlsec.py), in OSYR's own folder of the session's folder (the
    box does not see it): made once per sway, by its process id, and kept. sway keeps a listener as long as it runs,
    so one made at every box start would pile up. The views get a hard link to it. None without a sway that agrees
    (WaylandError, OSError raised)."""
    compositor = compositor_socket()
    if not compositor:
        return None
    pid = _compositor_pid(compositor)
    if not pid:
        return None
    own = os.path.join(runtime_dir(), "osyr")
    ownfolders.makedirs(own)
    path = os.path.join(own, f"box-wayland.{pid}")
    if _socket_of_mine(path):
        return path
    for old in os.listdir(own):   # (left by an earlier sway: its listener went with it)
        if old.startswith("box-wayland."):
            with contextlib.suppress(OSError):
                os.unlink(os.path.join(own, old))
    # (bind makes the socket by this path; the folder is OSYR's, which no program of the box reaches)
    wlsec.sandboxed_socket(compositor, path)
    return path


def _wayland(vfd):
    """VIEW_WAYLAND in a view: a hard link to this sway's sandboxed socket (wayland_listener). None of the session's
    own: without a sandboxed one, the box's programs have no Wayland (X11 through Xwayland still shows their
    windows)."""
    try:
        src = wayland_listener()
    except (OSError, wlsec.WaylandError) as e:
        with contextlib.suppress(OSError):
            os.unlink(VIEW_WAYLAND, dir_fd=vfd)
        say(f"The box's programs get no Wayland window this time ({e}); X11 programs still show theirs.")
        return False
    return _link_into(vfd, VIEW_WAYLAND, src)


def _view_fd(name=VIEW):
    """A view (the box's folder, or the camera's), made if missing (a real folder of the person's, 0700), opened."""
    rfd = _open_dir(runtime_dir(), make=False)
    try:
        return _open_dir(name, rfd)
    finally:
        os.close(rfd)


def camera_view(name=VIEW_CAMERA, mic=False):
    """The camera's container's view, made anew at each start: the box's sound and Wayland sockets (links to the same
    servers), never the box's folder, where the box's programs could leave what the camera's program would then use.
    name=VIEW_MIC, mic=True: the microphone program's container's (mic_session): the same, but its sound socket is that
    of the server made for it, and the box's own is not there."""
    for attempt in (1, 2):
        try:
            vfd = _view_fd(name)
            try:
                _empty(vfd)
                if not _link_sound(vfd, mic) and mic:
                    raise BoxError("BOX_MICROPHONE_FAILED", "The microphone's sound server did not start, so nothing "
                                   "was given to the program. Try again; if it happens again, send a problem report "
                                   "(osyr-diag).")
                _wayland(vfd)
                return
            finally:
                os.close(vfd)
        except OSError as e:
            if attempt == 2 or not _unshare_empty(os.path.join(runtime_dir(), name)):
                raise BoxError("BOX_VIEW_FAILED", "The program's own folder could not be made ready. Log out and in "
                               "again; if it happens again, send a problem report (osyr-diag).", {"error": str(e)})


def view(fresh=False):
    """Makes the box's folder ready: the folder, then (fresh: emptied first, when the box starts) the sound's socket
    and the sandboxed Wayland socket. Returns what it holds ({"wayland": bool, "sound": bool}). What the box's
    programs left there that the person cannot remove (a file of the box's administrator: another uid outside) is
    removed as the box's own (podman unshare); when even that fails, BOX_VIEW_FAILED, never a box that cannot start
    for an unexplained reason."""
    for attempt in (1, 2):
        try:
            vfd = _view_fd()
            try:
                if fresh:
                    _empty(vfd)
                return {"sound": _link_sound(vfd), "wayland": _wayland(vfd)}
            finally:
                os.close(vfd)
        except OSError as e:
            if attempt == 2 or not _unshare_empty(view_dir()):
                raise BoxError("BOX_VIEW_FAILED", f"The box's own folder ({view_dir()}) could not be made ready. Log out "
                               "and in again (the folder is emptied then); if it happens again, send a problem report "
                               "(osyr-diag).", {"error": str(e)})
            fresh = True


def _unshare_empty(path):
    """Everything in path removed as the box's administrator (podman unshare: the person is root there, and the
    box's other uids are theirs): for what a program of the box made as another uid. The names are listed here and
    given to rm one by one; rm removes a link, never what it points to. True if the folder is empty after."""
    try:
        names = os.listdir(path)
    except OSError:
        return False
    if names:
        with contextlib.suppress(BoxError):
            pm("unshare", "rm", "-rf", "--", *[os.path.join(path, n) for n in names], timeout=60)
    try:
        return not os.listdir(path)
    except OSError:
        return False


def x11_folder():
    """The folder of the X11 sockets, made if it is missing (a bind mount of a missing folder
    fails, and the box may be made from a session without sway, or after /tmp was emptied).
    Made as wlroots makes it (sticky, for everybody), so that sway accepts it later.
    None if it cannot be made: the box is then made without X11 and works as before."""
    if not os.path.isdir(X11_DIR):
        try:
            os.mkdir(X11_DIR, 0o1777)
            os.chmod(X11_DIR, 0o1777)
        except OSError:
            return None
    return X11_DIR


def has_x11():
    """Whether the box was made with the X11 folder. A mount cannot be added to a box that
    exists, so one made before Xwayland came to OSYR does not have it."""
    p = pm("inspect", "--type", "container", "--format", "{{range .Mounts}}{{.Destination}}\n{{end}}", NAME)
    return p.returncode == 0 and X11_DIR in p.stdout.split()


def memory_place():
    """The oom_score_adj the box was made with (podman inspect), or None when it cannot be read. A box made before
    20 Dec 2026 has 0: its programs are then ended after the models when memory runs out, not before (osyr/memorder.py).
    The value of a box that exists cannot be changed: `osyr box upgrade` makes it again (never done silently)."""
    p = pm("inspect", "--type", "container", "--format", "{{.HostConfig.OomScoreAdj}}", NAME)
    try:
        return int(p.stdout.strip()) if p.returncode == 0 else None
    except ValueError:
        return None


OLD_MEMORY_PLACE = ("This box was made before OSYR ended the box's programs before the models when memory runs out: "
                    "osyr box upgrade makes it again (your programs are kept)")


def memory_place_ok():
    place = memory_place()
    return place is None or place >= memorder.BOX


def layout():
    """The LAYOUT the box was made with (0 if it has none: made before layouts existed)."""
    try:
        return int(label(LAYOUT_LABEL))
    except ValueError:
        return 0


def folders_above_hidden():
    """The folders between the home and a hidden one (~/.config for ~/.config/osyr), parents
    first. A program in the box could otherwise rename one of them and make a new folder with
    the hidden one's name, which the assistant would then read outside. The hidden folder
    itself is a mount point and cannot be renamed; these must be too."""
    out = []
    for d in HIDDEN + READ_ONLY_DIRS + READ_ONLY_FILES:
        parts = d.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            above = "/".join(parts[:i])
            if above not in out:
                out.append(above)
    return sorted(out, key=lambda d: d.count("/"))


def free_mb():
    try:
        st = os.statvfs(home())
        return st.f_bavail * st.f_frsize // (1024 * 1024)
    except OSError:
        return None


def check_folders():
    """The home, every folder above a hidden one and every hidden folder: each must be a real
    folder of the user's, and is made if it is missing. The box mounts or covers exactly these, by
    their path; the engine follows a link to wherever it points and puts the mount there, and
    the path itself is then left as open as if the box hid nothing. Looked at before the box is
    made and before every start (the mounts are worked out again at each start), parents first,
    so that nothing is ever made through a link."""
    h = home()
    for d in [""] + folders_above_hidden() + sorted(HIDDEN, key=lambda d: d.count("/")):
        path = os.path.join(h, d) if d else h
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            try:
                os.mkdir(path, 0o700 if d in HIDDEN else 0o777)
            except OSError as e:
                raise BoxError("BOX_FAILED", f"The folder {path} could not be made.", {"error": str(e)})
            continue
        if stat.S_ISLNK(st.st_mode):
            raise BoxError("BOX_BAD_FOLDER", f"{path} is a link to another place, and the box needs the folder itself "
                           "there. Move the folder back to that place (or remove the link) and try again.",
                           {"path": path, "problem": "link"})
        if not stat.S_ISDIR(st.st_mode):
            raise BoxError("BOX_BAD_FOLDER", f"{path} is a file, and a folder of OSYR's must go there. Move it away "
                           "and try again.", {"path": path, "problem": "not_a_folder"})
        if st.st_uid != os.getuid():
            raise BoxError("BOX_BAD_FOLDER", f"{path} does not belong to you, and the box needs it to. Make it yours "
                           f"(sudo chown $USER {shlex.quote(path)}) and try again.",
                           {"path": path, "problem": "not_yours"})
    session_places()


def session_places():
    """Every place of READ_ONLY_FILES and READ_ONLY_DIRS, and the box's own git settings, made if missing (after
    check_folders made the folders above them): the read-only mounts need them, at every start. Each must be the
    person's own and not a link: the engine would put the mount where the link points, and the path itself would be
    left for the box to replace."""
    h = home()
    places = [(d, True) for d in READ_ONLY_DIRS] + [(f, False) for f in READ_ONLY_FILES] + [(BOX_GITCONFIG, False)]
    for rel, folder in sorted(places, key=lambda p: p[0].count("/")):
        path = os.path.join(h, rel)
        parent = os.path.dirname(path)
        try:
            os.mkdir(parent, 0o700)   # (only ~/.config/osyr-box is not made by check_folders)
        except FileExistsError:
            pass
        except OSError as e:
            raise BoxError("BOX_FAILED", f"The folder {parent} could not be made.", {"error": str(e)})
        if os.path.islink(parent) or not os.path.isdir(parent):
            raise BoxError("BOX_BAD_FOLDER", f"{parent} is not a folder (a link, or a file). Move it away and try "
                           "again.", {"path": parent, "problem": "link"})
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            try:
                if folder:
                    os.mkdir(path, 0o700)
                else:
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                    with os.fdopen(fd, "w") as f:
                        f.write(MADE_CONTENT.get(rel, ""))
            except FileExistsError:
                st = os.lstat(path)
            except OSError as e:
                raise BoxError("BOX_FAILED", f"{path} could not be made.", {"error": str(e)})
            else:
                continue
        if stat.S_ISLNK(st.st_mode):
            raise BoxError("BOX_BAD_FOLDER", f"{path} is a link to another place. The box keeps it read-only and needs "
                           "the file itself there: put the file (or folder) it points to in its place, and try again.",
                           {"path": path, "problem": "link"})
        if stat.S_ISDIR(st.st_mode) != folder:
            raise BoxError("BOX_BAD_FOLDER", f"{path} should be a {'folder' if folder else 'file'}. Move it away and "
                           "try again.", {"path": path, "problem": "not_a_folder" if folder else "not_a_file"})
        if st.st_uid != os.getuid():
            raise BoxError("BOX_BAD_FOLDER", f"{path} does not belong to you, and the box needs it to. Make it yours "
                           f"(sudo chown $USER {shlex.quote(path)}) and try again.",
                           {"path": path, "problem": "not_yours"})


def create():
    """Downloads Debian and makes the box. The folders in HIDDEN are covered by empty ones."""
    check_folders()   # before the download: a refusal costs nothing
    if (free_mb() or MIN_FREE_MB) < MIN_FREE_MB:
        raise BoxError("BOX_DISK_FULL", "There is not enough free space for programs. If OSYR runs from the USB "
                       "stick, install it on the disk first (/install).", {"free_mb": free_mb()})
    say("Downloading Debian for the box (about 50 MB, only this first time)...")
    p = pm("pull", "-q", IMAGE, timeout=1800)
    if p.returncode != 0:
        raise BoxError("BOX_DOWNLOAD_FAILED", "Check the Internet connection and try again.",
                       {"error": p.stderr.strip()[-300:]})
    say("Preparing the box...")
    make_container(IMAGE)
    start()
    refresh_lists(force=True)
    # The user's language, so that programs speak it (Debian generates only what is asked for)
    lang = os.environ.get("LANG", "")
    if re.fullmatch(r"[a-z]{2,3}_[A-Z]{2}\.UTF-8", lang):
        say("Setting up the language...")
        for words in (("apt-get", "install", "-y", "-q", "locales"),
                      ("sed", "-i", f"s/^# *{lang} /{lang} /", "/etc/locale.gen"), ("locale-gen",)):
            if root(*words, timeout=900).returncode != 0:
                break


def make_container(image, name=None):
    """The box itself, from an image, with what it sees (and does not)."""
    h = home()
    # Every hidden folder is made now, private, even if it does not exist yet: the cover goes
    # on a folder that exists the day the box is made, so one that appears later (keys made
    # after, the assistant's first start) would be seen. The folders above them are made too,
    # to be mounted on themselves.
    check_folders()
    os.close(_view_fd())   # (the folder must be there: a mount's source; it is filled when the box starts)
    # --oom-score-adj: the box's programs (the person's own choice) are ended when memory runs out after the web pages
    # and before the models and the session (osyr/memorder.py); `podman exec` takes it from the box
    args = ["create", "--name", name or NAME, "--hostname", "box", "--init", "--userns=keep-id",
            "--security-opt", "label=disable", f"--oom-score-adj={memorder.BOX}", "--workdir", h,
            "--label", f"{LAYOUT_LABEL}={LAYOUT}"]
    if image == KEEP_IMAGE:
        args += ["--label", f"{REMADE_LABEL}=1"]
    args += view_args()
    pm(*args, image, "sleep", "infinity", timeout=600, check=True)


def view_args(camera=False, writable=None, own_view=VIEW_CAMERA):
    """What a program of the box sees of the computer: the home with the hidden folders covered and the session's
    own files read-only, its own folder where the session's folder is (VIEW), the graphics devices and the X11
    sockets. The box is made with these. camera: the camera's container (camera_session) instead: the home read-only
    but for the folder writable (if any), and a view of its own (VIEW_CAMERA, or own_view: the microphone's) where the
    session's folder is."""
    h, run = home(), runtime_dir()
    args = ["-v", f"{h}:{h}:ro" if camera else f"{h}:{h}",
            "-v", f"{os.path.join(run, own_view) if camera else view_dir()}:{run}",
            "-v", "/etc/localtime:/etc/localtime:ro"]
    if camera and writable:
        args += ["-v", f"{writable}:{writable}"]
    # The folders above a hidden one, each mounted onto itself (what is written there still lands
    # in the user's folder): a mount point cannot be renamed. Parents before children, so that a
    # later mount is never covered by an earlier one.
    for d in folders_above_hidden():
        args += ["--mount", f"type=bind,source={os.path.join(h, d)},destination={os.path.join(h, d)}"
                 + (",ro=true" if camera else "")]
    # What the session runs from the home: read-only, each onto itself (a mount point is neither renamed nor removed)
    for d in sorted(READ_ONLY_DIRS + READ_ONLY_FILES, key=lambda d: d.count("/")):
        args += ["--mount", f"type=bind,source={os.path.join(h, d)},destination={os.path.join(h, d)},ro=true"]
    # notmpcopyup: by default the engine copies into the empty folder what was under it,
    # which here is the very thing being hidden (and podman's storage does not fit)
    for d in HIDDEN:
        args += ["--mount", f"type=tmpfs,destination={os.path.join(h, d)},{COVER}"]
    if os.path.isdir("/dev/dri"):
        args += ["-v", "/dev/dri:/dev/dri"]
    x11 = x11_folder()
    if x11:
        args += ["-v", f"{x11}:{x11}"]
    return args


def own_runtime_folders():
    """The folders of the session's folder that the box covers (HIDDEN_RUNTIME), made here
    and the user's own, before the engine starts the box. One that is missing is made by
    the engine as the place to mount the cover on, from inside the box and as the box's
    administrator: outside, that is a uid of the user's subordinate range (100000), and
    OSYR could no longer write in its own folder (the first 'box install' of a session
    ended in PermissionError on box-started, 3 Dec). The session's folder is emptied at
    every logout, so this is done at every start, not only when the box is created."""
    for d in HIDDEN_RUNTIME:
        path = os.path.join(runtime_dir(), d)
        try:
            foreign = os.lstat(path).st_uid != os.getuid()
        except FileNotFoundError:
            foreign = False
        if foreign:
            # Left by a start before this was done: the user cannot write in it, but the folder
            # around it is theirs, so it can be taken away (it is empty: only ever a mount point)
            try:
                os.rmdir(path)
            except OSError:
                os.rename(path, f"{path}.foreign-{os.getpid()}")
        os.makedirs(path, mode=0o700, exist_ok=True)


def start(name=None):
    check_folders()
    own_runtime_folders()
    view(fresh=True)   # the box is stopped: nothing of it uses the folder
    podman_config_found()
    x11_folder()   # the engine does not start a box whose mount's source is missing (/tmp emptied by a reboot)
    pm("start", name or NAME, timeout=120, check=True)
    open(os.path.join(runtime_dir(), "osyr", "box-started"), "w").close()
    if not memory_place_ok():
        say(OLD_MEMORY_PLACE)


# --- making the box again, and what a remake that was cut leaves behind -----------------------

@contextlib.contextmanager
def remake_lock():
    """One command at a time makes the box again or tidies up after a remake: another one that
    arrived meanwhile would take the half-made box for a leftover and delete it. The system
    lets go of the lock by itself when the command dies, however it dies."""
    ownfolders.makedirs(state_dir())
    with open(os.path.join(state_dir(), "remake.lock"), "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise BoxError("BOX_BUSY", "The box is being made again by another command (it can take a few minutes). "
                           "Wait for it to finish and try again.")
        yield


def tidy():
    """Puts right whatever a remake left (called with the lock held) and returns whether the
    box exists. The old box goes back under its name unless the new one already has it; a new
    one that never took the name is deleted, finished or not (it is made again, from the old
    one, which lost nothing); the old one is deleted once the new one has the name."""
    found = boxes()
    if NAME not in found and OLD in found:
        pm("rename", OLD, NAME, check=True)
        found = found - {OLD} | {NAME}
    if NEW in found:
        if NAME in found:
            pm("rm", "-f", "-t", "3", NEW, timeout=120, check=True)
        else:
            pm("rename", NEW, NAME, check=True)   # nothing else is left: it holds the programs
            found.add(NAME)
    # (an old one beside a box that was not made from it is not this remake's: left alone)
    if OLD in found and NAME in found and label(REMADE_LABEL) == "1":
        try:
            pm("rm", "-f", "-t", "3", OLD, timeout=OLD_DELETE_TIMEOUT)
        except BoxError as e:
            if e.code != "BOX_TIMEOUT":   # a slow disk: the next command finishes it
                raise
    return NAME in found


def settle(busy_ok=False):
    """Whether the box exists, after putting right what a remake that was cut left behind.
    busy_ok: for a command that only looks, while another command is making the box again."""
    found = boxes()
    if not found - {NAME}:
        return NAME in found
    try:
        with remake_lock():
            return tidy()
    except BoxError as e:
        if busy_ok and e.code == "BOX_BUSY":
            return NAME in found
        raise


def remake_due():
    """Whether the next command that uses the box will make it again first: minutes, not
    seconds. For the chat, which then waits longer and shows the progress."""
    try:
        found = boxes()
        return (NAME in found and layout() < LAYOUT) or (NAME not in found and OLD in found)
    except BoxError:
        return False


def ensure(make=False, remake_old=True):
    """The box, running. make: create it if it does not exist yet. remake_old=False: a box of an
    older LAYOUT is started as it is ('box remove', which frees the room its remake needs)."""
    if not settle():
        if not make:
            raise BoxError("BOX_NOT_CREATED", "There is no box yet: it is created when the first program is "
                           "installed. Run: osyr box install <program>")
        create()
        return
    if layout() < LAYOUT and remake_old:
        # Made with an older view of the user's folder: a mount cannot be changed in a box that
        # exists, so it is made again from what is in it (the programs stay)
        say("This box was made with an older version of OSYR. Making it again, with what it hides now "
            "(your programs are kept)...")
        remake()
        return
    if running():
        # Started in an earlier session (before logging out and in again)? Its view of
        # the session's folder, with the screen and the sound, is stale: started again
        if os.path.exists(os.path.join(runtime_dir(), "osyr", "box-started")):
            view()   # (pipewire-pulse started again since: its new socket)
            return
        pm("stop", "-t", "3", NAME, timeout=60)
    start()


def root(*words, timeout=900):
    """A command as the box's administrator (nothing to do with the computer's), given word by
    word: a name that comes from outside is one argument of the program, never text for a shell."""
    return pm("exec", "--user", "0", "-e", "DEBIAN_FRONTEND=noninteractive", "-e", "LC_ALL=C", "-w", "/",
              NAME, *words, timeout=timeout)


def refresh_lists(force=False):
    stamp = os.path.join(state_dir(), "lists")
    try:
        fresh = time.time() - os.path.getmtime(stamp) < LISTS_MAX_AGE
    except OSError:
        fresh = False
    if fresh and not force:
        return
    say("Reading the list of available programs...")
    p = root("apt-get", "update", "-q", timeout=900)
    if p.returncode != 0:
        raise BoxError("BOX_DOWNLOAD_FAILED", "Check the Internet connection and try again.",
                       {"error": (p.stderr or p.stdout).strip()[-300:]})
    ownfolders.makedirs(state_dir())
    open(stamp, "w").close()


# --- applications found in the box (for osyr app) -------------------------------------

def parse_desktop(text):
    """The [Desktop Entry] group of a .desktop file as a dict."""
    out, inside = {}, False
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            inside = line == "[Desktop Entry]"
        elif inside and "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def app_entry(app_id, entry, lang=""):
    """What 'osyr app' needs from a desktop entry, or None if it is not an application to offer."""
    if entry.get("Type", "Application") != "Application" or entry.get("NoDisplay", "").lower() == "true" \
            or entry.get("Hidden", "").lower() == "true" or not entry.get("Exec"):
        return None
    short = lang.split("_")[0].split(".")[0]
    name = entry.get(f"Name[{lang.split('.')[0]}]") or entry.get(f"Name[{short}]") or entry.get("Name") or app_id
    about = entry.get(f"Comment[{short}]") or entry.get("Comment") or entry.get("GenericName") or ""
    return {"id": app_id, "name": name, "about": about[:80], "exec": entry["Exec"],
            "terminal": entry.get("Terminal", "").lower() == "true"}


def refresh_apps():
    """Reads the applications installed in the box and saves them. Returns the list."""
    # (the one shell line left: a loop over the files, with no word from outside in it)
    p = root("sh", "-c", "for f in /usr/share/applications/*.desktop; do [ -f \"$f\" ] && echo \"@@ $f\" && cat \"$f\"; "
             "done; true", timeout=60)
    apps = []
    for block in re.split(r"^@@ ", p.stdout, flags=re.M)[1:]:
        path, _, text = block.partition("\n")
        app_id = os.path.basename(path.strip())[:-len(".desktop")]
        a = app_entry(app_id, parse_desktop(text), os.environ.get("LANG", ""))
        if a:
            apps.append(a)
    apps.sort(key=lambda a: a["name"].lower())
    save("apps.json", apps)
    return apps


def apps():
    return load("apps.json", [])


def guarded(fn):
    def run(args):
        try:
            return fn(args)
        except BoxError as e:
            return fail(e.code, e.hint, e.data)
    return run


# --- converting documents (osyr box convert) -----------------------------------------------
# The office applications (Falken's Documents, Sheets, Slides) make PDF and Word, Excel and
# PowerPoint copies, and read old .doc/.xls/.ppt files, through LibreOffice. Not in the person's
# box (it sees the whole home, the screen and the session's sockets), but in a container of its
# own for every conversion, made from an image with LibreOffice (CONVERT_IMAGE): no network,
# nothing of the person's mounted but a copy of the one file and an empty folder for the result,
# a fresh LibreOffice profile with macros off, no capabilities, a read-only system, a time limit
# and size limits. The image is made once, when the person agrees (--install: about 300 MB).

CONVERT_IMAGE = os.environ.get("OSYR_CONVERT_IMAGE", "localhost/osyr-convert")
CONVERT_MAKER = "osyr-convert-make"
CONVERT_PACKAGES = ("libreoffice-nogui", "fonts-liberation", "fonts-dejavu-core")
CONVERT_TIMEOUT = int(os.environ.get("OSYR_CONVERT_TIMEOUT", "60"))   # seconds for one conversion
CONVERT_MAX_IN = 100 * 1024 * 1024    # bytes of the file to convert
CONVERT_MAX_OUT = 200 * 1024 * 1024   # bytes of what comes out
CONVERT_MEMORY = "2g"                 # memory one conversion may use
CONVERT_PIDS = 256                    # processes and threads in it
CONVERT_OUT_TMPFS = "200m"            # the memory folder LibreOffice writes the result into
CONVERT_MIN_FREE_MB = 1200            # free space asked before LibreOffice is installed
# What can be asked for: LibreOffice's name of each format (its export filter)
CONVERT_TO = {"pdf": "pdf", "odt": "odt", "ods": "ods", "odp": "odp", "docx": "docx:MS Word 2007 XML",
              "xlsx": "xlsx:Calc MS Excel 2007 XML", "pptx": "pptx:Impress MS PowerPoint 2007 XML",
              "csv": "csv:Text - txt - csv (StarCalc):44,34,76,1", "txt": "txt:Text (encoded):UTF8"}
CONVERT_FROM = {".odt", ".ods", ".odp", ".odg", ".docx", ".docm", ".doc", ".rtf", ".xlsx", ".xlsm", ".xls",
                ".pptx", ".pptm", ".ppt", ".csv", ".txt", ".fodt", ".fods", ".fodp"}
# A LibreOffice profile in which no macro ever runs (security level "very high", execution off)
# and nothing is looked up on the Internet (there is no network anyway)
CONVERT_PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry" xmlns:xs="http://www.w3.org/2001/XMLSchema" \
xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" \
oor:op="fuse"><value>3</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="DisableMacrosExecution" \
oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="BlockUntrustedRefererLinks" \
oor:op="fuse"><value>true</value></prop></item>
<item oor:path="/org.openoffice.Office.Common/Misc"><prop oor:name="UseLocking" oor:op="fuse">\
<value>false</value></prop></item>
</oor:items>
"""


def converter_installed():
    return pm("image", "exists", CONVERT_IMAGE, timeout=60).returncode == 0


def convert_install():
    if converter_installed():
        return Result(data={"installed": True, "already": True}, text="LibreOffice for documents is already installed.")
    if (free_mb() or CONVERT_MIN_FREE_MB) < CONVERT_MIN_FREE_MB:
        raise BoxError("BOX_DISK_FULL", "There is not enough free space for LibreOffice (about 1 GB is needed).",
                       {"free_mb": free_mb()})
    say("Downloading LibreOffice for documents (about 300 MB, only this first time)...")
    p = pm("pull", "-q", IMAGE, timeout=1800)
    if p.returncode != 0:
        raise BoxError("BOX_DOWNLOAD_FAILED", "Check the Internet connection and try again.",
                       {"error": p.stderr.strip()[-300:]})
    pm("rm", "-f", CONVERT_MAKER, timeout=120)
    script = ("apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "
              + " ".join(CONVERT_PACKAGES) + " && apt-get clean && rm -rf /var/lib/apt/lists/*")
    p = pm("run", "--name", CONVERT_MAKER, "-e", "LC_ALL=C", IMAGE, "sh", "-c", script, timeout=3600)
    try:
        if p.returncode != 0:
            out = (p.stdout + p.stderr)
            if "No space left" in out:
                raise BoxError("BOX_DISK_FULL", "The disk filled up. Free some space and try again.",
                               {"free_mb": free_mb()})
            raise BoxError("BOX_DOWNLOAD_FAILED", "LibreOffice could not be downloaded. Check the Internet "
                           "connection and try again.", {"error": out.strip()[-300:]})
        pm("commit", CONVERT_MAKER, CONVERT_IMAGE, timeout=900, check=True)
    finally:
        pm("rm", "-f", CONVERT_MAKER, timeout=120)
    return Result(data={"installed": True}, text="LibreOffice for documents is installed.")


def convert_path(path, what):
    """An absolute path inside the home and outside the hidden places, the places read at login and the
    system's, judged on where it really is (its folder's links followed; the last part itself is kept as
    given, so that a link there is still seen as one), or BoxError."""
    full = os.path.abspath(os.path.expanduser(path))
    full = os.path.join(os.path.realpath(os.path.dirname(full)), os.path.basename(full))
    h = os.path.realpath(home())
    if (not full.startswith(h.rstrip("/") + "/") or zones.hidden(full) or zones.login(full, h)
            or zones.system(full)):
        raise BoxError("CONVERT_NOT_ALLOWED", f"The {what} must be in your home folder, and not in a private place "
                       "or one that is read when you log in.", {what: path})
    return full


@guarded
def convert(args):
    if args.install:
        return convert_install()
    if not args.file or not args.to:
        raise BoxError("USAGE", "Give the file and the format: osyr box convert letter.odt --to pdf "
                       "(osyr box convert --install installs LibreOffice for this, once)")
    fmt = args.to.lower().lstrip(".")
    if fmt not in CONVERT_TO:
        raise BoxError("CONVERT_BAD_FORMAT", "Formats: " + ", ".join(CONVERT_TO), {"to": args.to})
    src = convert_path(args.file, "file")
    ext = os.path.splitext(src)[1].lower()
    try:
        st = os.lstat(src)
    except OSError:
        raise BoxError("CONVERT_NO_FILE", "That file is not there.", {"file": args.file})
    if not stat.S_ISREG(st.st_mode):
        raise BoxError("CONVERT_NO_FILE", "Only a regular file is converted (never a link).", {"file": args.file})
    if ext not in CONVERT_FROM:
        raise BoxError("CONVERT_BAD_FORMAT", "Files that can be converted: " + ", ".join(sorted(CONVERT_FROM)),
                       {"file": args.file})
    if st.st_size > CONVERT_MAX_IN:
        raise BoxError("CONVERT_TOO_BIG", "The file is too big to convert (100 MB at most).", {"size": st.st_size})
    if args.out:
        out = convert_path(args.out, "out")
        if os.path.isdir(out) and not os.path.islink(out):
            out = convert_path(os.path.join(out, os.path.splitext(os.path.basename(src))[0] + "." + fmt), "out")
    else:
        out = os.path.splitext(src)[0] + "." + fmt
    if os.path.splitext(out)[1].lower() != "." + fmt:
        raise BoxError("CONVERT_BAD_OUT", f"The result of --to {fmt} is a .{fmt} file: name it so.", {"out": args.out})
    if os.path.lexists(out):
        raise BoxError("CONVERT_EXISTS", "There is already a file with that name; nothing was overwritten.",
                       {"out": out})
    folder = os.path.dirname(out)
    try:
        if not stat.S_ISDIR(os.lstat(folder).st_mode):
            raise OSError
    except OSError:
        raise BoxError("CONVERT_NO_FOLDER", "The folder for the result is not there.", {"out": out})
    if shutil.which(PODMAN) is None and not os.path.isabs(PODMAN):
        raise BoxError("BOX_NO_ENGINE", "This OSYR image cannot convert documents (no container engine).")
    if not converter_installed():
        raise BoxError("CONVERT_NOT_INSTALLED", "Converting needs LibreOffice, which is not installed yet (about "
                       "300 MB to download, only once). Ask the user; if they agree: osyr box convert --install",
                       {"size": "about 300 MB"})
    work = tempfile.mkdtemp(prefix="convert-", dir=_convert_tmp())
    try:
        for d in ("in", "out", "profile/user"):
            os.makedirs(os.path.join(work, d), mode=0o700)
        name = "input" + ext
        # a copy: the container never sees the person's own file, nor the folder it is in
        with open(src, "rb") as a, open(os.path.join(work, "in", name), "wb") as b:
            shutil.copyfileobj(a, b)
        with open(os.path.join(work, "profile", "user", "registrymodifications.xcu"), "w") as f:
            f.write(CONVERT_PROFILE)
        cname = f"osyr-convert-{os.getpid()}-{int(time.time() * 1000) % 100000}"
        cmd = ["run", "--rm", "--name", cname, "--network=none", "--userns=keep-id", "--security-opt", "label=disable",
               "--security-opt", "no-new-privileges", "--cap-drop=all", "--read-only",
               f"--memory={CONVERT_MEMORY}", f"--pids-limit={CONVERT_PIDS}", f"--oom-score-adj={memorder.BOX}",
               "--tmpfs", "/tmp:rw,size=256m,mode=1777", "--tmpfs", f"/work/made:rw,size={CONVERT_OUT_TMPFS},mode=1777",
               "-e", "HOME=/work/profile", "-e", "LC_ALL=C.UTF-8",
               "-v", f"{work}/in:/work/in:ro", "-v", f"{work}/out:/work/out", "-v", f"{work}/profile:/work/profile",
               "--workdir", "/work", CONVERT_IMAGE,
               # LibreOffice writes into a small memory folder (what it makes cannot fill the disk); only
               # the file it made is then copied out ($0 is soffice, the rest its words)
               "sh", "-c", f'"$0" "$@" && cp /work/made/input.{fmt} /work/out/',
               "soffice", "-env:UserInstallation=file:///work/profile", "--headless", "--norestore", "--nolockcheck",
               "--nodefault", "--nologo", "--convert-to", CONVERT_TO[fmt], "--outdir", "/work/made", f"/work/in/{name}"]
        t0 = time.monotonic()
        try:
            p = pm(*cmd, timeout=CONVERT_TIMEOUT)
        except BoxError as e:
            if e.code != "BOX_TIMEOUT":
                raise
            pm("rm", "-f", "-t", "0", cname, timeout=60)
            raise BoxError("CONVERT_TIMEOUT", f"The conversion took more than {CONVERT_TIMEOUT} seconds and was "
                           "stopped; nothing was made.", {"seconds": CONVERT_TIMEOUT})
        made = os.path.join(work, "out", "input." + fmt)
        try:
            size = os.lstat(made).st_size if stat.S_ISREG(os.lstat(made).st_mode) else -1
        except OSError:
            size = -1
        if p.returncode != 0 or size < 0:
            raise BoxError("CONVERT_FAILED", "LibreOffice could not convert this file; nothing was made.",
                           {"error": (p.stderr or p.stdout).strip()[-300:]})
        if size > CONVERT_MAX_OUT:
            raise BoxError("CONVERT_TOO_BIG", "What came out is too big; nothing was kept.", {"size": size})
        tmp = f"{out}.{os.getpid()}.part"
        shutil.copyfile(made, tmp)
        if os.path.lexists(out):   # (made in the meantime)
            os.unlink(tmp)
            raise BoxError("CONVERT_EXISTS", "There is already a file with that name; nothing was overwritten.",
                           {"out": out})
        os.replace(tmp, out)
        data = {"output": out, "from": src, "to": fmt, "size": size, "seconds": round(time.monotonic() - t0, 1)}
        return Result(data=data, text=f"Made {out}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _convert_tmp():
    """Where the copy and the result wait: the user's cache (the session's folder is in memory, and small)."""
    base = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.join(home(), ".cache"), "osyr", "convert")
    os.makedirs(base, mode=0o700, exist_ok=True)
    return base


# --- commands --------------------------------------------------------------------------

def check_names(names):
    bad = [n for n in names if not PACKAGE.fullmatch(n)]
    if bad:
        raise BoxError("BOX_BAD_NAME", "A program is named with lowercase letters, digits and hyphens, like "
                       "'vlc' or 'libreoffice-writer'. To find the name: osyr box search <words>", {"names": bad})


def well_known():
    """The names people say that are not Debian's package names (box_names.json: reviewed data,
    each target checked against the archive's list): {"aliases": {name: package}, "notes": {name: text}}.
    Everything is checked here again as data: a name that is not a package name is dropped."""
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "box_names.json")) as f:
            raw = json.load(f)
        aliases = {k: v for k, v in raw.get("aliases", {}).items()
                   if isinstance(k, str) and isinstance(v, str) and PACKAGE.fullmatch(k) and PACKAGE.fullmatch(v)}
        notes = {k: v[:300] for k, v in raw.get("notes", {}).items() if k in aliases and isinstance(v, str)}
    except (OSError, ValueError, AttributeError):
        return {}, {}
    return aliases, notes


def is_package(name):
    """Whether the box's Debian has a package with exactly this name (a name only some package
    provides does not count). `name` has passed check_names or well_known."""
    return root("apt-cache", "show", "--no-all-versions", "--", name, timeout=120).returncode == 0


def resolve(names):
    """Each name as Debian has it: a name that is not a package, but is in the table of well-known
    names, becomes the package the table gives. Returns the names to install and {said: chosen}."""
    aliases, notes = well_known()
    out, chosen = [], {}
    for n in names:
        if n in aliases and not is_package(n):
            pkg = aliases[n]
            if not is_package(pkg):
                raise BoxError("BOX_NO_SUCH_PROGRAM", f"'{n}' is called {pkg} in Debian, and this box's Debian "
                               f"(stable) does not have it. {notes.get(n, '')}".strip(),
                               {"not_found": [n], "debian_name": pkg})
            say(f"{n}: installing Debian's {pkg}")
            chosen[n] = pkg
            n = pkg
        out.append(n)
    return list(dict.fromkeys(out)), chosen


def similar(name, limit=5):
    """Package names near one that does not exist (names only, from the box's list): at most `limit`.
    `name` passed check_names, and is escaped because the search takes a pattern."""
    parts = [w for w in dict.fromkeys(re.split(r"[-+.]", name)) if len(w) >= 3 and w != name]
    words = [name] + sorted(parts, key=len, reverse=True)[:2]   # the name, then its longest parts (stable: the first wins a tie)
    for w in words:
        p = root("apt-cache", "search", "--names-only", "--", re.escape(w), timeout=120)
        found = [ln.split(" - ")[0].strip() for ln in p.stdout.splitlines() if " - " in ln]
        found = [n for n in found if PACKAGE.fullmatch(n)]
        found.sort(key=lambda n: (bool(re.search(r"-(dev|doc|dbg|dbgsym|data|common)$", n)) or n.startswith("lib"), len(n)))
        if found:
            return found[:limit]
    return []


@guarded
def status(args):
    if not shutil.which(PODMAN):
        raise BoxError("BOX_NO_ENGINE", "This OSYR image cannot install programs (no container engine).")
    made = exists()
    data = {"created": made, "running": made and running(), "system": "Debian stable",
            "programs": load("installed.json", []), "applications": [a["id"] for a in apps()], "free_mb": free_mb(),
            "microphone": "open" if MICROPHONE else "closed",
            "microphone_programs": [shown(g) for g in camera_grants(MIC_GRANTS)]}
    mic_use = camera_busy(MIC_LOCK, MIC_USE)
    data["microphone_in_use"] = (mic_use.get("script") or mic_use.get("program") or "?") if mic_use is not None else None
    if made:
        data["x11"] = has_x11()
        data["memory_place_ok"] = memory_place_ok()
    text = ("The box has not been created yet: it is created when the first program is installed."
            if not made else
            f"Box with Debian stable, {'running' if data['running'] else 'stopped'}.\n"
            f"Programs installed: {', '.join(data['programs']) or 'none'}\n"
            + ("Microphone: open to the box's programs." if MICROPHONE else
               "Microphone: closed to the box's programs (they play sound but cannot record)"
               + (", but for " + ", ".join(data["microphone_programs"]) + " when you start it with osyr box term "
                  "--microphone" if data["microphone_programs"] else "") + ".")
            + (f"\nThe microphone is in use by the box now: {data['microphone_in_use']}."
               if data["microphone_in_use"] else "")
            + ("" if data["x11"] else "\nThis box was made before OSYR had X11 support: osyr box upgrade")
            + ("" if data["memory_place_ok"] else "\n" + OLD_MEMORY_PLACE))
    hint = (None if data.get("memory_place_ok", True) else OLD_MEMORY_PLACE) if made else \
        "To install a program: osyr box install <program>"
    return Result(data=data, text=text, hint=hint)


@guarded
def install(args):
    check_names(args.program)
    ensure(make=True)
    if (free_mb() or MIN_FREE_MB) < MIN_FREE_MB:
        raise BoxError("BOX_DISK_FULL", "There is not enough free space. Remove a program (osyr box remove) or "
                       "free space in the user's folder.", {"free_mb": free_mb()})
    refresh_lists()
    names, chosen = resolve(args.program)
    before = {a["id"] for a in apps()}
    say(f"Installing {' '.join(names)} (it can take a few minutes)...")
    p = root("apt-get", "install", "-y", "-q", *names, timeout=3000)
    out = p.stdout + p.stderr
    if p.returncode != 0:
        missing = re.findall(r"Unable to locate package (\S+)", out)
        if missing:
            near = similar(missing[0]) if PACKAGE.fullmatch(missing[0]) else []
            raise BoxError("BOX_NO_SUCH_PROGRAM", "Debian has no program with that name. "
                           + (f"Names that are close: {', '.join(near)}. " if near else "")
                           + f"Look for it: osyr box search {missing[0]}", {"not_found": missing, "similar": near})
        if "No space left" in out:
            raise BoxError("BOX_DISK_FULL", "The disk filled up. Remove a program or free space.",
                           {"free_mb": free_mb()})
        raise BoxError("BOX_INSTALL_FAILED", None, {"error": out.strip()[-400:]})
    done = load("installed.json", [])
    save("installed.json", sorted(set(done) | set(names)))
    new = [a for a in refresh_apps() if a["id"] not in before]
    data = {"installed": names, "applications": [{"id": a["id"], "name": a["name"]} for a in new]}
    m = re.search(r"Need to get ([\d.,]+ [kMG]?B)", out)
    if m:
        data["downloaded"] = m.group(1)
    m = re.search(r"After this operation, ([\d.,]+ [kMG]?B) of additional disk space", out)
    if m:
        data["disk_used"] = m.group(1)
    if "is already the newest version" in out and not new and not m:
        data["already_installed"] = True
    if new:
        hint = f"Open it with: osyr app run {new[0]['id']}"
    elif any(n.startswith("python3-") for n in names):
        # (OSYR's own python3 does not see it: a script written for it failed there twice, 7 Dec)
        hint = "It is installed in the box, not in OSYR: run scripts that need it with osyr box run python3 <file>"
    elif all(n.startswith("lib") for n in names):
        hint = "It is a library in the box: programs that use it run with osyr box run <command>"
    else:
        hint = "Run it with: osyr box run <command> (a window it opens goes to a workspace of its own)"
    if any(n in ("firefox", "firefox-esr") for n in names):
        # (21 Dec 2026: OSYR's Other browser is Firefox; asked to "open Firefox" or "is Firefox installed?" a model
        # installed this second one, which opens in the box with an empty profile. Said after, not a refusal: the
        # person may want the box's own)
        hint = ("OSYR already has Firefox: it is the Other browser (osyr app run \"Other browser\"). This is a second "
                "copy inside the box, with a profile of its own; if the user only wanted to open Firefox, open the "
                "Other browser and say the box's copy is not needed. " + hint)
    if chosen:
        data["chosen"] = chosen
    text = f"Installed: {' '.join(names)}" + "".join(f"\n{n}: installed Debian's {p}" for n, p in chosen.items())
    return Result(data=data, hint=hint, text=text)


@guarded
def remove(args):
    check_names(args.program)
    done = load("installed.json", [])
    unknown = [n for n in args.program if n not in done]
    if unknown:
        raise BoxError("BOX_NOT_INSTALLED", "See what is installed: osyr box list",
                       {"not_installed": unknown, "installed": done})
    # (also in a box of an older layout, as it is: this is the command that frees the room its
    # remake needs, so it cannot wait for the remake)
    ensure(remake_old=False)
    say(f"Removing {' '.join(args.program)}...")
    p = root("apt-get", "remove", "-y", "-q", "--autoremove", *args.program, timeout=900)
    if p.returncode != 0:
        raise BoxError("BOX_REMOVE_FAILED", None, {"error": (p.stdout + p.stderr).strip()[-400:]})
    save("installed.json", [n for n in done if n not in args.program])
    refresh_apps()
    return Result(data={"removed": args.program}, text=f"Removed: {' '.join(args.program)}")


@guarded
def search(args):
    words = [w for w in args.words if SEARCH_WORD.fullmatch(w)]
    if not words:
        raise BoxError("USAGE", "Give one or more words: osyr box search video player")
    try:
        ensure()
    except BoxError as e:
        if e.code != "BOX_NOT_CREATED":
            raise
        # (12 Dec 2026: the hint sent the model to 'box install <program>' with the name it had, which Debian did not
        # have, and only that failure sent it back here. Reading commands still do not create the box)
        raise BoxError("BOX_NOT_CREATED", "There is no box yet, and the search needs it: it is created when the first "
                       "program is installed. Install by the Debian package's name (a Python module X is python3-X): "
                       f"osyr box install <name>. If Debian has no such name, 'osyr box search {' '.join(words)}' "
                       "works from then on.")
    refresh_lists()
    p = root("apt-cache", "search", "--", *words, timeout=120)
    found = []
    for line in p.stdout.splitlines():
        name, sep, about = line.partition(" - ")
        if sep:
            found.append({"name": name.strip(), "about": about.strip()[:90]})
    # Names with the words first, then libraries and the rest; -dev, -doc, -dbg at the end
    def rank(r):
        n = r["name"]
        return (bool(re.search(r"-(dev|doc|dbg|dbgsym|data|common)$", n)) or n.startswith("lib"),
                not any(w.lower() in n for w in words), len(n))
    found.sort(key=rank)
    return Result(data={"results": found[:args.limit], "total": len(found)},
                  hint="To install one: osyr box install <name>" if found else "Nothing found: try other words, in English.",
                  text="\n".join(f"{r['name']}: {r['about']}" for r in found[:args.limit]) or "Nothing found.")


@guarded
def listing(args):
    done, found = load("installed.json", []), apps()
    return Result(data={"programs": done, "applications": [{"id": a["id"], "name": a["name"]} for a in found]},
                  text=("Programs: " + (", ".join(done) or "none") + "\nApplications: "
                        + (", ".join(f"{a['name']} ({a['id']})" for a in found) or "none")),
                  hint=None if done else "To install a program: osyr box install <program>")


BOX_ITSELF = {"catatonit", "podman-init", "sleep"}   # what runs in an idle box (--init, sleep infinity)


def open_programs():
    """The programs running in the box now (their names), beyond what keeps it alive; [] when it is stopped."""
    if not running():
        return []
    p = pm("top", NAME, "hpid", "comm", timeout=20)
    if p.returncode != 0:
        return []
    found = []
    for line in p.stdout.splitlines()[1:]:
        words = line.split(None, 1)
        if len(words) == 2 and words[0].isdigit() and words[1].strip() not in BOX_ITSELF:
            found.append(words[1].strip())
    return found


def host_pids():
    """The processes running in the box, by their number as the system sees them."""
    p = pm("top", NAME, "hpid", timeout=20)
    return {int(w) for w in p.stdout.split() if w.isdigit()}


def new_windows(before, sway_windows):
    """The windows of the box's programs that were not there before (ids). Windows that are not the
    box's are added to 'before', so that they are asked about once. A window of Xwayland is taken
    as the box's: the number X11 gives is the one inside the box, and OSYR's own programs speak Wayland."""
    now = sway_windows()
    fresh = {con: w for con, w in (now or {}).items() if con not in before}
    if not fresh:
        return []
    try:
        boxed = host_pids()
    except BoxError:
        boxed = set()
    mine = [con for con, w in fresh.items() if w["pid"] in boxed or w["shell"] == "xwayland"]
    before.update(con for con in fresh if con not in mine)
    return mine


def output_files():
    """Where a command run with 'box run' writes: files, not pipes, so that a program left running
    with its window never waits on a reader that has gone (the chat reads this command's output
    to its end)."""
    ownfolders.makedirs(state_dir())
    files = []
    for name in ("run.out", "run.err"):
        path = os.path.join(state_dir(), name)
        with contextlib.suppress(OSError):
            os.unlink(path)   # (a program still open from an earlier run keeps writing to its own)
        files.append(open(path, "w+b"))
    return files


@guarded
def run(args):
    if not args.command:
        raise BoxError("USAGE", "Give the command: osyr box run ffmpeg -version")
    ensure()
    from . import app   # (it uses this module: imported here)
    cwd = os.getcwd()
    cwd = cwd if (cwd == home() or cwd.startswith(home() + "/")) else home()
    # A program that opens a window (a game, an editor started by hand) is left running, and its
    # window goes to a workspace of its own as with 'osyr app run'. Which is which is seen, not
    # guessed: while the command runs, the session's windows are looked at; one of the box's that
    # appears means a window. A command without one runs to its end, as always. Without a session
    # (no sway) nothing is watched.
    before = app.sway_windows()
    watching = before is not None
    before = set(before or ())
    out, err = output_files()
    t0 = time.monotonic()
    try:
        p = subprocess.Popen([PODMAN, "exec", "--user", f"{os.getuid()}:{os.getgid()}", "-w", cwd, *env_args(),
                              NAME, *args.command], stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                             start_new_session=True, env=podman_env())
    except FileNotFoundError:
        raise BoxError("BOX_NO_ENGINE", "This OSYR image cannot install programs (no container engine).")
    shown = []
    while True:
        try:
            p.wait(timeout=WATCH_SECONDS)
            break
        except subprocess.TimeoutExpired:
            pass
        if time.monotonic() - t0 > args.timeout:
            p.kill()
            p.wait()
            raise BoxError("BOX_TIMEOUT", f"It was still running after {args.timeout} s. For a longer job: "
                           f"osyr box run --timeout <seconds> {args.command[0]} ...", {"seconds": args.timeout})
        if watching:
            shown = new_windows(before, app.sway_windows)
            if shown:
                break
    texts = []
    for f in (out, err):
        f.seek(0)
        texts.append(f.read().decode(errors="replace"))
        f.close()
    stdout, stderr = texts
    data = {"stdout": stdout[:OUT_MAX], "stderr": stderr[-700:], "seconds": round(time.monotonic() - t0, 1)}
    if len(stdout) > OUT_MAX:
        data["truncated"] = True
    if shown:
        workspace = app.own_workspace(shown)
        data.update(running=True, window=True)
        if workspace:
            data["workspace"] = workspace
        return Result(data=data, text=f"{args.command[0]} is running in its window"
                      + (f" on workspace {workspace}." if workspace else "."),
                      hint=("It stays open until the user closes it"
                            + (f"; Super+{workspace} shows it and Super+{app.HOME_WORKSPACE} comes back to the "
                               f"assistant." if workspace else ".")))
    for name in ("run.out", "run.err"):
        with contextlib.suppress(OSError):
            os.unlink(os.path.join(state_dir(), name))
    data["exit"] = p.returncode
    if p.returncode == 127 or (p.returncode in (126, 255) and "not found" in stderr):
        return fail("BOX_NO_SUCH_COMMAND", f"That command is not in the box. Install it: "
                    f"osyr box install {args.command[0]}", data)
    hint = None
    missing = re.search(r"ModuleNotFoundError: No module named '([\w.]+)'", stdout + stderr)
    if missing and p.returncode != 0:
        hint = (f"That Python module is not in the box. Look for its package: osyr box search python3 "
                f"{missing[1].split('.')[0]} (usually python3-<name>; there is no pip)")
    return Result(ok=p.returncode == 0, code="OK" if p.returncode == 0 else "EXIT_NONZERO", data=data,
                  text=(stdout + stderr).rstrip(), hint=hint)


# --- a terminal inside the box (osyr box shell, osyr box term) ----------------------------------
# The person's own: a terminal attached (podman exec -it), no time limit, as them (same uid:gid, home,
# language, working folder). Never the assistant's: it gets USER_ONLY (here, from the chat's marker or
# a missing terminal; osyr-chat also refuses it before it starts). Chosen: 'box term PROGRAM', not
# 'box run -i': 'run' is the one the assistant uses (no terminal, 120 s), and a command that can be
# run by the assistant with one option and by the person with another is easy to mix up in a rule.
BOX_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"   # Debian's own, as 'box run' has it
# What bash reads at start instead of ~/.bashrc: the person's own file, then the prompt that says it is the box
# (an environment variable and a file made on the spot: nothing is written in the home)
BOX_PS1 = "(box) \\w $ "
BOX_RC = '[ -f "$HOME/.bashrc" ] && . "$HOME/.bashrc"; PS1=$OSYR_BOX_PS1'
EDIT_KEYS = "/usr/share/osyr/edit-keys.bash"   # Ctrl+Z and Ctrl+Y at the prompt: the box does not see the file, so
#                                                its text goes with BOX_RC
BOX_SHELL = ["bash", "-c", 'exec bash --rcfile <(printf "%s\\n" "$OSYR_BOX_RC") -i']
CHAT_ENV = "OSYR_CHAT_SESSION"   # set by osyr-chat for its tools (memory.py)


def at_terminal():
    """Whether a person is typing here: the input and the output are a terminal."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def person_only(what):
    """None for the person at a terminal, else the refusal (USER_ONLY)."""
    if os.environ.get(CHAT_ENV) or not at_terminal():
        return fail("USER_ONLY", f"Only the user opens a terminal in the box, in a terminal of their own (Super+Return): "
                    f"osyr box {what}. Tell them; do not try another way. To run a command without a window "
                    f"yourself: osyr box run <command>.")
    return None


def terminal_folder(folder):
    """The working folder of a terminal in the box: FOLDER if it is a folder inside the home (the box sees the
    home at the same path), else the current folder if that is inside the home, else the home itself."""
    root = os.path.realpath(home())
    if folder:
        path = os.path.realpath(os.path.expanduser(folder))
        if not os.path.isdir(path):
            raise BoxError("BOX_NO_SUCH_FOLDER", f"{folder} is not a folder.")
        if path != root and not path.startswith(root + "/"):
            raise BoxError("BOX_FOLDER_OUTSIDE_HOME", "The box sees only your own folder (and what is inside it), not "
                           f"{folder}. Use a folder inside {home()}.")
        top = os.path.relpath(path, root)
        if any(top == d or top.startswith(d + "/") for d in HIDDEN):
            raise BoxError("BOX_FOLDER_HIDDEN", "The box does not see that folder (it holds keys or OSYR's own "
                           "settings). Use another one.")
        return path
    cwd = os.path.realpath(os.getcwd())
    return cwd if (cwd == root or cwd.startswith(root + "/")) else root


def terminal_env():
    """The session's variables (env_args) and a PATH that also finds what a program's own installer put in
    ~/.local/bin of the home (the person's folder, put last: it never hides a system program)."""
    return [*env_args(), "-e", f"PATH={BOX_PATH}:{os.path.join(home(), '.local', 'bin')}", "-e", "OSYR_BOX=1"]


def terminal_session(tool, folder, command, extra_env=()):
    """Run `command` in the box with a terminal, until it ends. Logs its start and, as every command, its end
    (result code and seconds, in tools.log). Returns the Result."""
    from . import trace
    ensure()
    cwd = terminal_folder(folder)
    argv = [PODMAN, "exec", "-it", "--user", f"{os.getuid()}:{os.getgid()}", "-w", cwd, *terminal_env(),
            *[x for e in extra_env for x in ("-e", e)], NAME, *command]
    trace.record(tool, "start")
    t0 = time.monotonic()
    old = signal.signal(signal.SIGINT, signal.SIG_IGN)   # Ctrl+C is for the program in the box, not for this
    try:
        code = subprocess.run(argv, env=podman_env()).returncode
    except FileNotFoundError:
        raise BoxError("BOX_NO_ENGINE", "This OSYR image cannot install programs (no container engine).")
    finally:
        signal.signal(signal.SIGINT, old)
    data = {"exit": code, "seconds": round(time.monotonic() - t0, 1)}
    if code == 0:
        return Result(data=data, text="")
    return Result(ok=False, code=f"EXIT_{code}" if 0 < code < 256 else "EXIT_NONZERO", data=data,
                  text=f"It ended with code {code}.")


def shell_rc():
    """BOX_RC and the prompt's undo and redo keys (without them when the file cannot be read: the shell still opens)."""
    try:
        with open(EDIT_KEYS, encoding="utf-8") as fh:
            return BOX_RC + "\n" + fh.read()
    except (OSError, ValueError):
        return BOX_RC


@guarded
def shell(args):
    refused = person_only("shell [folder]")
    if refused:
        return refused
    return terminal_session("box shell", args.folder, BOX_SHELL, [f"OSYR_BOX_PS1={BOX_PS1}", f"OSYR_BOX_RC={shell_rc()}"])


@guarded
def term(args):
    refused = person_only("term <program> [arguments]")
    if refused:
        return refused
    if not args.command:
        raise BoxError("USAGE", "Give the program: osyr box term claude   (to work in a folder: cd there first, "
                       "or use osyr box shell <folder>)")
    if getattr(args, "camera", False) and getattr(args, "microphone", False):
        return camera_session(args.command, getattr(args, "device", None), with_mic=True)
    if getattr(args, "microphone", False):
        if getattr(args, "device", None):
            raise BoxError("USAGE", "--device chooses the camera, and goes with --camera.")
        return mic_session(args.command)
    if getattr(args, "camera", False):
        return camera_session(args.command, getattr(args, "device", None))
    if getattr(args, "device", None):
        raise BoxError("USAGE", "--device chooses the camera, and goes with --camera: "
                       "osyr box term --camera --device video2 <program>")
    return terminal_session("box term", None, args.command)


# --- the camera, for one program the person names (osyr box camera, osyr box term --camera) ---------------------
# The box itself never has the camera: no /dev/video* is given to it, and that is not changed (a device cannot be
# added to a container that runs, and a box that had one would give it to every program in it). A program the person
# allowed is started, when the person asks with 'osyr box term --camera', in a second, short-lived container: the
# box's own files (its running file system, shared: what is installed in the box is there, and what the program
# writes lands in the box), the same view of the home and the session (view_args), and the one camera node. Its own
# processes, its own process list: the box's programs do not see the camera node, nor the program that has it.
# Chosen over a device given to the box with a group only one exec gets (every program of the box runs as the same
# person, and could read that program's open files through /proc) and over PipeWire's camera (OSYR's PipeWire is
# built without it).
# The decision is the person's, twice: once for the program (allow: the list, which they see and can change) and
# every time it starts (--camera, typed by them). Never the assistant (person_only), never a menu entry or 'box run'.
CAMERA_NAME = NAME + "-camera"   # the camera's container; one at a time
CAMERA_GRANTS = "camera.json"    # {"grants": [{"program", "script", "allowed"}]}, 0600, in state_dir() (hidden from the box)
CAMERA_LOG = "camera.log"        # one JSON line at each start and end: program, camera, times; never what it saw
CAMERA_LOG_MAX = 64 * 1024
CAMERA_DEV_INSIDE = "/dev/video0"   # the camera given is always video0 inside: a program's default camera
# Programs that run a script: the script file is what is allowed, never the interpreter alone ("python3" would give
# the camera to every Python program). env and busybox start any program named after them: they need a file too.
INTERPRETER = re.compile(r"(python|pypy|perl|ruby|node|nodejs|deno|bun|lua|luajit|php|julia|java|tclsh|wish|guile|"
                         r"gjs|Rscript|sh|bash|dash|zsh|fish|ksh|mksh|env|busybox)[\d.]*")
# Inside the box, as the person: the file a program's name runs (the box's PATH, then ~/.local/bin), links followed.
# The name is the shell's $1, never part of the line.
RESOLVE = 'case "$1" in */*) p=$1;; *) p=$(command -v -- "$1") || exit 127;; esac; exec realpath -e -- "$p"'


def camera_refused():
    """None for the person at a terminal, else the refusal (USER_ONLY), as person_only."""
    if os.environ.get(CHAT_ENV) or not at_terminal():
        return fail("USER_ONLY", "Only the user gives the camera to a program of the box, in a terminal of their own "
                    "(Super+Return): osyr box camera allow <program>, then osyr box term --camera <program>. Tell "
                    "them; do not try another way.")
    return None


def _private_write(path, text, append=False):
    """A file only the person reads (0600), in the box's state folder, which the box does not see."""
    ownfolders.makedirs(os.path.dirname(path))
    if append:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a") as f:
            f.write(text)
        return
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def camera_grants(name=CAMERA_GRANTS):
    raw = load(name, {})
    g = raw.get("grants") if isinstance(raw, dict) else None
    return [x for x in (g or []) if isinstance(x, dict) and isinstance(x.get("program"), str)
            and x["program"].startswith("/") and isinstance(x.get("script") or "", str)]


def save_grants(grants, name=CAMERA_GRANTS):
    _private_write(os.path.join(state_dir(), name),
                   json.dumps({"grants": grants}, ensure_ascii=False, indent=1) + "\n")


def camera_log(entry, name=CAMERA_LOG):
    path = os.path.join(state_dir(), name)
    try:
        if os.path.getsize(path) > CAMERA_LOG_MAX:
            os.replace(path, path + ".old")
    except OSError:
        pass
    _private_write(path, json.dumps({"t": time.strftime("%Y-%m-%dT%H:%M:%S"), **entry}, ensure_ascii=False) + "\n",
                   append=True)


def shown(grant):
    return grant["program"] + (f" {grant['script']}" if grant.get("script") else "")


def resolve_program(words, cwd, what="camera"):
    """(program, script, rest): the file the first word runs in the box, and for an interpreter the script file it is
    given (a file of the home, by its real path); rest: the other words. BoxError when either cannot be named."""
    p = pm("exec", "--user", f"{os.getuid()}:{os.getgid()}", "-w", cwd,
           "-e", f"PATH={BOX_PATH}:{os.path.join(home(), '.local', 'bin')}", NAME,
           "sh", "-c", RESOLVE, "sh", words[0], timeout=60)
    program = p.stdout.strip()
    if p.returncode != 0 or not program.startswith("/") or "\n" in program:
        raise BoxError("BOX_NO_SUCH_COMMAND", f"There is no program called {words[0]} in the box. See what is "
                       "installed: osyr box list", {"program": words[0]})
    rest = list(words[1:])
    if not INTERPRETER.fullmatch(os.path.basename(program)):
        return program, "", rest
    name = os.path.basename(program)
    if not rest or rest[0].startswith("-"):
        raise BoxError("BOX_CAMERA_NEEDS_FILE", f"{words[0]} runs other programs, so the {what} is given to one file it "
                       f"runs, never to {words[0]} itself. Name the file right after it: "
                       f"osyr box {what} allow {words[0]} theremin.py", {"program": program, "interpreter": name})
    script = os.path.realpath(os.path.join(cwd, os.path.expanduser(rest[0])))
    root = os.path.realpath(home())
    top = os.path.relpath(script, root)
    if not script.startswith(root + "/") or any(top == d or top.startswith(d + "/") for d in HIDDEN) \
            or not os.path.isfile(script):
        raise BoxError("BOX_CAMERA_NEEDS_FILE", f"{rest[0]} must be a file in your home folder (the box sees only "
                       "that).", {"file": rest[0]})
    return program, script, rest[1:]


def camera_busy(lock="camera.lock", use="camera.use"):
    """What has the camera now ({program, script, camera, since}), or None (lock, use: the microphone's, MIC_LOCK and
    MIC_USE). Held while the program runs (a lock the system lets go of when the command ends, however it ends)."""
    try:
        fd = os.open(os.path.join(state_dir(), lock), os.O_RDONLY)
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return None
    except OSError:
        held = load(use, {})
        return held if isinstance(held, dict) else {}
    finally:
        os.close(fd)


def camera_notice(title, body, keep):
    """A notice on the desktop (the camera's own, above a full-screen window): kept while the program has the camera,
    then replaced by the one that says it ended. Never stops the command."""
    try:
        from . import notify
        notify.send(title, body, "normal", timeout_ms=0 if keep else 10000, replace="box-camera", app="OSYR camera")
    except Exception:  # noqa: BLE001 (no session bus, no notifier: the bar's ● CAM still shows it)
        pass


def which_camera(wanted):
    from . import camera as cam
    found = cam.cameras()
    if not found:
        raise BoxError("BOX_NO_CAMERA", "There is no camera on this computer (or it is switched off).")
    c = cam.choose(found, wanted)
    if not c:
        raise BoxError("BOX_NO_CAMERA", "There is no such camera. Cameras: "
                       + ", ".join(f"{x['device']} ({x['name']})" for x in found), {"cameras": found})
    return c, os.path.join(cam.DEV, c["device"])


def camera_writable(cwd):
    """The one folder the camera's program may write in: the one it was started in, unless that is the home itself or
    holds a place the box hides or keeps read-only (then none: it saves nothing)."""
    h = os.path.realpath(home())
    cwd = os.path.realpath(cwd)
    if not cwd.startswith(h + "/"):
        return None
    places = HIDDEN + READ_ONLY_DIRS + READ_ONLY_FILES + tuple(folders_above_hidden()) + (BOX_GITCONFIG,)
    if any(zones.under(os.path.join(h, d), cwd) or zones.under(cwd, os.path.join(h, d)) for d in places):
        return None
    return cwd


def still_holding(node):
    """[(pid, name)] of the person's processes that still have the camera node open (camera.holders, by the device
    itself, so also one that has it under another name in a container): after the camera's program ended, one that
    got its open camera passed on (a socket in the folder it could write in)."""
    from . import camera as cam
    try:
        return cam.holders([node])
    except Exception:  # noqa: BLE001 (a look that failed is not a finding)
        return []


def camera_session(words, wanted, with_mic=False):
    """'osyr box term --camera PROGRAM ...': the program, if allowed, with the camera, in the camera's container.
    with_mic ('--camera --microphone'): the program needs BOTH permissions (each its own list, its own lock and log)
    and gets both in the one container: the camera node and the microphone's own sound server."""
    from . import trace
    ensure()
    cwd = terminal_folder(None)
    program, script, rest = resolve_program(words, cwd)
    grant = next((g for g in camera_grants() if g["program"] == program and (g.get("script") or "") == script), None)
    if not grant:
        typed = " ".join(shlex.quote(w) for w in words[:2 if script else 1])
        raise BoxError("BOX_CAMERA_NOT_ALLOWED", f"{program}{' ' + script if script else ''} may not use the camera. "
                       f"To allow it: osyr box camera allow {typed}", {"program": program, "script": script})
    if with_mic and not any(g["program"] == program and (g.get("script") or "") == script
                            for g in camera_grants(MIC_GRANTS)):
        typed = " ".join(shlex.quote(w) for w in words[:2 if script else 1])
        raise BoxError("BOX_MICROPHONE_NOT_ALLOWED", f"{program}{' ' + script if script else ''} may not use the "
                       f"microphone. To allow it: osyr box microphone allow {typed}",
                       {"program": program, "script": script})
    cam, node = which_camera(wanted)
    merged = pm("inspect", "--type", "container", "--format", "{{.GraphDriver.Data.MergedDir}}", NAME,
                timeout=30).stdout.strip()
    if not merged.startswith("/") or "\n" in merged:
        raise BoxError("BOX_FAILED", "The box's files could not be found.", {"error": merged[-200:]})
    ownfolders.makedirs(state_dir())
    with contextlib.ExitStack() as locks:
        lock = locks.enter_context(open(os.path.join(state_dir(), "camera.lock"), "w"))
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            use = load("camera.use", {})
            raise BoxError("BOX_CAMERA_IN_USE", "A program of the box has the camera already"
                           + (f" ({use.get('program')})" if isinstance(use, dict) and use.get("program") else "")
                           + ". Close it first.")
        if with_mic:   # the microphone's lock too, with its own message: nothing starts unless both are free
            mlock = locks.enter_context(open(os.path.join(state_dir(), MIC_LOCK), "w"))
            try:
                fcntl.flock(mlock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                use = load(MIC_USE, {})
                raise BoxError("BOX_MICROPHONE_IN_USE", "A program of the box has the microphone already"
                               + (f" ({use.get('program')})" if isinstance(use, dict) and use.get("program") else "")
                               + ". Close it first.")
        if pm("container", "exists", CAMERA_NAME, timeout=30).returncode == 0:
            pm("rm", "-f", "-t", "0", CAMERA_NAME, timeout=60)   # left by a command that was killed
        if with_mic:
            try:
                camera_view(VIEW_MIC, mic=True)
            except BoxError as e:
                _stop_mic_sound()
                camera_log({"event": "refused", "program": program, "script": script, "code": e.code}, MIC_LOG)
                raise
        else:
            camera_view()
        writable = camera_writable(cwd)
        # Its own: the box's files read-only (--read-only: a program cannot leave anything in the box for the box's
        # programs; /tmp and /run are its own, in memory), no network (what it sees stays here, unless it saves it in
        # its folder), the home read-only but for the folder it was started in, its own view of the session's folder
        argv = [PODMAN, "run", "--rm", "-it", "--name", CAMERA_NAME, "--hostname", "box", "--init", "--userns=keep-id",
                "--security-opt", "label=disable", f"--oom-score-adj={memorder.BOX}", "--read-only", "--network=none",
                "--user", f"{os.getuid()}:{os.getgid()}", "-w", cwd, *terminal_env(), *view_args(True, writable, VIEW_MIC if with_mic else VIEW_CAMERA),
                "--device", f"{node}:{CAMERA_DEV_INSIDE}", "--rootfs", merged,
                program, *([script] if script else []), *rest]
        what = {"program": program, "script": script, "camera": cam["device"]}
        save("camera.use", {**what, "since": time.strftime("%H:%M")})
        camera_log({"event": "start", **what})
        trace.record("box camera", "start", detail=os.path.basename(script or program))
        name = os.path.basename(script or program)
        camera_notice("● Camera on: box", f"{name} (a program of the box) has the camera until it ends.", True)
        if with_mic:
            mwhat = {"program": program, "script": script}
            save(MIC_USE, {**mwhat, "since": time.strftime("%H:%M")})
            camera_log({"event": "start", **mwhat}, MIC_LOG)
            trace.record("box microphone", "start", detail=name)
            mic_notice("● Microphone on: box", f"{name} (a program of the box) has the microphone until it ends.",
                       True)
        t0 = time.monotonic()
        code = None
        held = []
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)   # Ctrl+C is for the program, not for this
        try:
            with on_stop(_stopped):
                code = subprocess.run(argv, env=podman_env()).returncode
        except FileNotFoundError:
            raise BoxError("BOX_NO_ENGINE", "This OSYR image cannot install programs (no container engine).")
        finally:
            signal.signal(signal.SIGINT, old)
            seconds = round(time.monotonic() - t0, 1)
            if pm("container", "exists", CAMERA_NAME, timeout=30).returncode == 0:
                pm("rm", "-f", "-t", "0", CAMERA_NAME, timeout=60)
            with contextlib.suppress(OSError):
                os.unlink(os.path.join(state_dir(), "camera.use"))
            if with_mic:
                _stop_mic_sound()
                with contextlib.suppress(OSError):
                    os.unlink(os.path.join(state_dir(), MIC_USE))
                camera_log({"event": "end", **mwhat, "seconds": seconds, "exit": code}, MIC_LOG)
                trace.record("box microphone", "end", f"EXIT_{code}" if code else ("OK" if code == 0 else None),
                             seconds, name)
                mic_notice("Microphone off: box", f"{name} no longer has the microphone.", False)
            camera_log({"event": "end", **what, "seconds": seconds, "exit": code})
            trace.record("box camera", "end", f"EXIT_{code}" if code else ("OK" if code == 0 else None), seconds,
                         name)
            camera_notice("Camera off: box", f"{name} no longer has the camera.", False)
            held = still_holding(node)
            for pid, other in held:
                camera_log({"event": "still-in-use", **what, "holder": other, "pid": pid,
                            "line": f"the camera is still in use by {other} ({pid})"})
            if held:
                trace.record("box camera", "still-in-use", "BOX_CAMERA_STILL_IN_USE", None, name)
                who = ", ".join(f"{other} ({pid})" for pid, other in held)
                camera_notice("● The camera is still in use", f"{name} ended, but the camera is still in use by {who}. "
                              "osyr box camera shows it; closing that program lets it go.", True)
                say(f"The camera is still in use by {who}, after {name} ended. Close that program to let it go.")
    data = {"exit": code, "seconds": seconds, **what}
    if held:
        data["still_in_use"] = [{"pid": pid, "program": other} for pid, other in held]
    if code == 0:
        return Result(data=data, text="")
    return Result(ok=False, code=f"EXIT_{code}" if 0 < code < 256 else "EXIT_NONZERO", data=data,
                  text=f"It ended with code {code}.")


@guarded
def repair_home(args):
    """'osyr box repair-home PATH...': files of the home a program of the box gave to another of its uids (chown, as
    the box's administrator: a uid of the person's subordinate range outside, 100000 and up), which the person can then
    no longer open or remove, given back to the person (podman unshare chown -R 0:0: root of the box's uids is the
    person). Only inside the home, never the home itself and never the box's own storage (~/.local/share/containers,
    whose files must keep the box's uids)."""
    h = os.path.realpath(home())
    storage = os.path.join(h, ".local", "share", "containers")
    done = []
    for given in args.paths:
        real = os.path.realpath(os.path.join(os.getcwd(), os.path.expanduser(given)))
        if real == h or not real.startswith(h + "/") or zones.under(real, storage) or zones.under(storage, real):
            raise BoxError("BOX_NOT_IN_HOME", "Name a file or folder inside your home folder (not the home itself, "
                           "nor the box's own files).", {"path": given})
        if not os.path.lexists(real):
            raise BoxError("BOX_NO_SUCH_FILE", None, {"path": given})
        p = pm("unshare", "chown", "-R", "0:0", "--", real, timeout=900)
        if p.returncode != 0:
            raise BoxError("BOX_FAILED", None, {"path": given, "error": (p.stderr or p.stdout).strip()[-300:]})
        done.append(real)
    return Result(data={"repaired": done}, text="Yours again: " + ", ".join(done))


@guarded
def camera_cmd(args):
    refused = camera_refused()
    if refused:
        return refused
    action, words = (args.words[0], args.words[1:]) if args.words else ("list", [])
    if action == "list" and not words:
        return camera_list()
    if action not in ("allow", "forget") or not words:
        raise BoxError("USAGE", "osyr box camera   (the list)   osyr box camera allow <program> [file]   "
                       "osyr box camera forget <program> [file]")
    return camera_allow(words) if action == "allow" else camera_forget(words)


def camera_list():
    from . import camera as cam
    grants, use, cams = camera_grants(), camera_busy(), cam.cameras()
    lines = (["Programs of the box that may use the camera (each start: osyr box term --camera <program>):"]
             + [f"  {shown(g)}   (allowed {g.get('allowed', '?')})" for g in grants]
             if grants else ["No program of the box may use the camera. To allow one: osyr box camera allow <program>"])
    if use is not None:
        lines.append(f"The camera is in use by the box now: {use.get('script') or use.get('program') or '?'}"
                     + (f", since {use['since']}" if use.get("since") else "") + ".")
    else:
        lines.append("The box is not using the camera now.")
    try:
        holders = cam.holders()
    except Exception:  # noqa: BLE001
        holders = []
    if holders:
        lines.append("Programs that have a camera open now: " + ", ".join(f"{n} ({p})" for p, n in holders) + ".")
    lines.append("Cameras: " + (", ".join(f"{c['device']} ({c['name']})" for c in cams) if cams else "none found"))
    return Result(data={"grants": grants, "in_use": use, "cameras": cams,
                        "holders": [{"pid": p, "program": n} for p, n in holders]}, text="\n".join(lines))


def camera_allow(words):
    ensure()
    program, script, rest = resolve_program(words, terminal_folder(None))
    grants = camera_grants()
    g = {"program": program, "script": script, "allowed": time.strftime("%Y-%m-%d")}
    if any(x["program"] == program and (x.get("script") or "") == script for x in grants):
        return Result(data={"allowed": g, "already": True}, text=f"{shown(g)} may already use the camera.")
    save_grants(grants + [g])
    typed = " ".join(shlex.quote(w) for w in words[:2 if script else 1])
    return Result(data={"allowed": g}, text=f"{shown(g)} may use the camera, when you start it with: "
                  f"osyr box term --camera {typed}\n(Nothing else of the box gets it. osyr box camera forget {typed} "
                  "takes it back.)")


def camera_forget(words):
    """By the name as allow resolves it, or, for a program no longer in the box, by its path or file name."""
    grants = camera_grants()
    try:
        ensure()
        program, script, _ = resolve_program(words, terminal_folder(None))
        keep = [g for g in grants if not (g["program"] == program and (g.get("script") or "") == script)]
    except BoxError:
        target = [os.path.realpath(os.path.expanduser(w)) if "/" in w else w for w in words[:2]]
        keep = [g for g in grants if not (target[0] in (g["program"], os.path.basename(g["program"]))
                                          and (len(target) < 2 or target[1] in (g.get("script") or "",
                                                                                os.path.basename(g.get("script") or ""))))]
    gone = [g for g in grants if g not in keep]
    if not gone:
        raise BoxError("BOX_CAMERA_NOT_ALLOWED", "That program was not allowed to use the camera. The list: "
                       "osyr box camera", {"grants": grants})
    save_grants(keep)
    return Result(data={"forgotten": gone}, text="\n".join(f"{shown(g)} may no longer use the camera." for g in gone))


# --- the microphone, for one program the person names (osyr box microphone, osyr box term --microphone) ------------
# The same shape as the camera's, and for the same reason: the box's programs all run as the same person, in one
# container with one sound server, so a permission "for one program" cannot be kept apart inside it (the server cannot
# tell its clients' programs apart, and any of them could connect as the one that has it). So the program the person
# allowed runs, when they ask with 'osyr box term --microphone', in a second, short-lived container (mic_session, the
# camera's design: the box's files read-only, no network, the home read-only but for the folder it was started in, its
# own view of the session's folder) whose pulse/native is the socket of a sound server made for it
# (osyr-box-mic-pulse.service: its clients get the microphones and no other capture node, and it loads no module).
# That socket is linked only into that container's view (VIEW_MIC), never into the box's folder; the box's own server
# (osyr-box-pulse.service) has no capture at all, as before (MICROPHONE = False), and is the only sound the box's
# programs and the camera's container see. The server is started for the run and stopped when the program ends.
# What it does not do: a program with the microphone can record what the speakers play (the sinks' monitors; as
# every program of the box already can), and it can pass what it heard on through the folder it may write in; its
# permission is for that file by its place. One at a time (a program with the microphone only: --microphone; --camera and --microphone are
# two commands, or together with 'osyr box term --camera --microphone': camera_session(with_mic=True), one container with
# both, needing both grants and both locks). Never the assistant (microphone_refused), never a menu entry or 'box run'.
MIC_NAME = NAME + "-mic"          # the microphone's container; one at a time
MIC_GRANTS = "microphone.json"    # {"grants": [{"program", "script", "allowed"}]}, 0600, in state_dir() (hidden from the box)
MIC_LOG = "microphone.log"        # one JSON line at each start and end: program, times; never what it heard
MIC_LOCK, MIC_USE = "microphone.lock", "microphone.use"


def microphone_refused():
    """None for the person at a terminal, else the refusal (USER_ONLY)."""
    if os.environ.get(CHAT_ENV) or not at_terminal():
        return fail("USER_ONLY", "Only the user gives the microphone to a program of the box, in a terminal of their "
                    "own (Super+Return): osyr box microphone allow <program>, then osyr box term --microphone "
                    "<program>. Tell them; do not try another way.")
    return None


def mic_notice(title, body, keep):
    try:
        from . import notify
        notify.send(title, body, "normal", timeout_ms=0 if keep else 10000, replace="box-microphone",
                    app="OSYR microphone")
    except Exception:  # noqa: BLE001 (no session bus, no notifier: microphone.log and osyr box status still say it)
        pass


def _stop_mic_sound():
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        subprocess.run(["systemctl", "--user", "stop", PULSE_MIC_UNIT], stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=20)


def mic_session(words):
    """'osyr box term --microphone PROGRAM ...': the program, if allowed, with the microphone, in its own container."""
    from . import trace
    ensure()
    cwd = terminal_folder(None)
    program, script, rest = resolve_program(words, cwd, "microphone")
    grant = next((g for g in camera_grants(MIC_GRANTS) if g["program"] == program
                  and (g.get("script") or "") == script), None)
    if not grant:
        typed = " ".join(shlex.quote(w) for w in words[:2 if script else 1])
        raise BoxError("BOX_MICROPHONE_NOT_ALLOWED", f"{program}{' ' + script if script else ''} may not use the "
                       f"microphone. To allow it: osyr box microphone allow {typed}",
                       {"program": program, "script": script})
    merged = pm("inspect", "--type", "container", "--format", "{{.GraphDriver.Data.MergedDir}}", NAME,
                timeout=30).stdout.strip()
    if not merged.startswith("/") or "\n" in merged:
        raise BoxError("BOX_FAILED", "The box's files could not be found.", {"error": merged[-200:]})
    ownfolders.makedirs(state_dir())
    with open(os.path.join(state_dir(), MIC_LOCK), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            use = load(MIC_USE, {})
            raise BoxError("BOX_MICROPHONE_IN_USE", "A program of the box has the microphone already"
                           + (f" ({use.get('program')})" if isinstance(use, dict) and use.get("program") else "")
                           + ". Close it first.")
        if pm("container", "exists", MIC_NAME, timeout=30).returncode == 0:
            pm("rm", "-f", "-t", "0", MIC_NAME, timeout=60)   # left by a command that was killed
        what = {"program": program, "script": script}
        name = os.path.basename(script or program)
        try:
            camera_view(VIEW_MIC, mic=True)
        except BoxError as e:
            _stop_mic_sound()
            camera_log({"event": "refused", **what, "code": e.code}, MIC_LOG)
            trace.record("box microphone", "start", e.code, None, name)
            raise
        writable = camera_writable(cwd)
        argv = [PODMAN, "run", "--rm", "-it", "--name", MIC_NAME, "--hostname", "box", "--init", "--userns=keep-id",
                "--security-opt", "label=disable", f"--oom-score-adj={memorder.BOX}", "--read-only", "--network=none",
                "--user", f"{os.getuid()}:{os.getgid()}", "-w", cwd, *terminal_env(),
                *view_args(True, writable, VIEW_MIC), "--rootfs", merged,
                program, *([script] if script else []), *rest]
        save(MIC_USE, {**what, "since": time.strftime("%H:%M")})
        camera_log({"event": "start", **what}, MIC_LOG)
        trace.record("box microphone", "start", detail=name)
        mic_notice("● Microphone on: box", f"{name} (a program of the box) has the microphone until it ends.", True)
        t0 = time.monotonic()
        code = None
        old = signal.signal(signal.SIGINT, signal.SIG_IGN)   # Ctrl+C is for the program, not for this
        try:
            with on_stop(_stopped):
                code = subprocess.run(argv, env=podman_env()).returncode
        except FileNotFoundError:
            raise BoxError("BOX_NO_ENGINE", "This OSYR image cannot install programs (no container engine).")
        finally:
            signal.signal(signal.SIGINT, old)
            seconds = round(time.monotonic() - t0, 1)
            if pm("container", "exists", MIC_NAME, timeout=30).returncode == 0:
                pm("rm", "-f", "-t", "0", MIC_NAME, timeout=60)
            _stop_mic_sound()   # nothing records from it any more: its server goes, with its socket
            with contextlib.suppress(OSError):
                os.unlink(os.path.join(state_dir(), MIC_USE))
            camera_log({"event": "end", **what, "seconds": seconds, "exit": code}, MIC_LOG)
            trace.record("box microphone", "end", f"EXIT_{code}" if code else ("OK" if code == 0 else None), seconds,
                         name)
            mic_notice("Microphone off: box", f"{name} no longer has the microphone.", False)
    data = {"exit": code, "seconds": seconds, **what}
    if code == 0:
        return Result(data=data, text="")
    return Result(ok=False, code=f"EXIT_{code}" if 0 < code < 256 else "EXIT_NONZERO", data=data,
                  text=f"It ended with code {code}.")


@guarded
def microphone_cmd(args):
    refused = microphone_refused()
    if refused:
        return refused
    action, words = (args.words[0], args.words[1:]) if args.words else ("list", [])
    if action == "list" and not words:
        return mic_list()
    if action not in ("allow", "forget") or not words:
        raise BoxError("USAGE", "osyr box microphone   (the list)   osyr box microphone allow <program> [file]   "
                       "osyr box microphone forget <program> [file]")
    return mic_allow(words) if action == "allow" else mic_forget(words)


def mic_list():
    grants, use = camera_grants(MIC_GRANTS), camera_busy(MIC_LOCK, MIC_USE)
    lines = (["Programs of the box that may use the microphone (each start: osyr box term --microphone <program>):"]
             + [f"  {shown(g)}   (allowed {g.get('allowed', '?')})" for g in grants]
             if grants else ["No program of the box may use the microphone. To allow one: osyr box microphone allow "
                             "<program>"])
    if use is not None:
        lines.append(f"The microphone is in use by the box now: {use.get('script') or use.get('program') or '?'}"
                     + (f", since {use['since']}" if use.get("since") else "") + ".")
    else:
        lines.append("The box is not using the microphone now.")
    lines.append("Every other program of the box has no microphone: it can play sound, not record.")
    return Result(data={"grants": grants, "in_use": use, "box": "open" if MICROPHONE else "closed"},
                  text="\n".join(lines))


def mic_allow(words):
    ensure()
    program, script, rest = resolve_program(words, terminal_folder(None), "microphone")
    grants = camera_grants(MIC_GRANTS)
    g = {"program": program, "script": script, "allowed": time.strftime("%Y-%m-%d")}
    if any(x["program"] == program and (x.get("script") or "") == script for x in grants):
        return Result(data={"allowed": g, "already": True}, text=f"{shown(g)} may already use the microphone.")
    save_grants(grants + [g], MIC_GRANTS)
    camera_log({"event": "allow", "program": program, "script": script}, MIC_LOG)
    typed = " ".join(shlex.quote(w) for w in words[:2 if script else 1])
    return Result(data={"allowed": g}, text=f"{shown(g)} may use the microphone, when you start it with: "
                  f"osyr box term --microphone {typed}\n(Nothing else of the box gets it. osyr box microphone forget "
                  f"{typed} takes it back.)")


def mic_forget(words):
    """By the name as allow resolves it, or, for a program no longer in the box, by its path or file name."""
    grants = camera_grants(MIC_GRANTS)
    try:
        ensure()
        program, script, _ = resolve_program(words, terminal_folder(None), "microphone")
        keep = [g for g in grants if not (g["program"] == program and (g.get("script") or "") == script)]
    except BoxError:
        target = [os.path.realpath(os.path.expanduser(w)) if "/" in w else w for w in words[:2]]
        keep = [g for g in grants if not (target[0] in (g["program"], os.path.basename(g["program"]))
                                          and (len(target) < 2 or target[1] in (g.get("script") or "",
                                                                                os.path.basename(g.get("script") or ""))))]
    gone = [g for g in grants if g not in keep]
    if not gone:
        raise BoxError("BOX_MICROPHONE_NOT_ALLOWED", "That program was not allowed to use the microphone. The list: "
                       "osyr box microphone", {"grants": grants})
    save_grants(keep, MIC_GRANTS)
    for g in gone:
        camera_log({"event": "forget", "program": g["program"], "script": g.get("script") or ""}, MIC_LOG)
    return Result(data={"forgotten": gone}, text="\n".join(f"{shown(g)} may no longer use the microphone."
                                                           for g in gone))


@guarded
def update(args):
    ensure()
    refresh_lists(force=True)
    say("Updating the programs in the box...")
    p = root("apt-get", "upgrade", "-y", "-q", timeout=3000)
    if p.returncode != 0:
        raise BoxError("BOX_UPDATE_FAILED", None, {"error": (p.stdout + p.stderr).strip()[-400:]})
    m = re.search(r"(\d+) upgraded", p.stdout)
    refresh_apps()
    # (not OSYR: a model asked to "update the system" ran this one, 10 Dec 2026)
    from .shellguard import UPDATE_HINT
    return Result(data={"upgraded": int(m.group(1)) if m else 0, "what": "the programs in the box, not OSYR"},
                  hint=UPDATE_HINT, text=f"{m.group(1) if m else 0} packages updated in the box.")


def _stopped(signum, frame):
    raise KeyboardInterrupt


@contextlib.contextmanager
def on_stop(action, signals=(signal.SIGTERM, signal.SIGHUP)):
    """What a request to stop does meanwhile: the chat's time limit and a terminal that closes
    (Ctrl+C already interrupts by itself)."""
    before = {}
    try:
        for s in signals:
            before[s] = signal.signal(s, action)
    except ValueError:   # not the main thread: the signals stay as they were
        pass
    try:
        yield
    finally:
        for s, was in before.items():
            signal.signal(s, was)


def remake():
    """Makes the box again with what it lacks today (the X11 folder, the current LAYOUT), keeping
    its programs: the old box is saved as an image (its own files, with every package installed;
    not the folders mounted into it, which are the user's) and the new one is made from it under
    another name (NEW). Only when the new one has started do the names change: the old one steps
    aside (OLD), the new one takes the name, the old one is deleted. So the name is never without
    a box for longer than the two renames, and if anything stops the work (an error, Ctrl+C, the
    chat's time limit) the old box is left under its name. A command that dies without the chance
    to do that is tidied up after by the next one (settle).
    Everything that can refuse is looked at first: nothing is stopped or saved for a remake that
    cannot end well. The box is stopped meanwhile: windows of programs from it close."""
    with remake_lock():
        if camera_busy() is not None:
            raise BoxError("BOX_CAMERA_IN_USE", "A program of the box has the camera now (osyr box camera), and it runs "
                           "on the box's files. Close it and try again.")
        if camera_busy(MIC_LOCK, MIC_USE) is not None:
            raise BoxError("BOX_MICROPHONE_IN_USE", "A program of the box has the microphone now (osyr box "
                           "microphone), and it runs on the box's files. Close it and try again.")
        busy = open_programs()
        if busy:
            raise BoxError("BOX_PROGRAMS_OPEN", "The box has to be made again (OSYR now shows its programs less of the "
                           "session), and that closes what runs in it: " + ", ".join(busy[:5]) + ". Close "
                           + ("it" if len(busy) == 1 else "them") + " and try again; your programs are kept.",
                           {"programs": busy})
        if OLD in boxes():
            raise BoxError("BOX_UPGRADE_LEFTOVER", f"A copy of the box from an earlier try is still there ({OLD}). "
                           "Look at it with podman, or delete it with: podman rm -f " + OLD)
        check_folders()
        used = pm("inspect", "--type", "container", "--size", "--format", "{{.SizeRw}}", NAME)
        try:
            need = int(used.stdout.strip()) // (1024 * 1024) + MIN_FREE_MB
        except ValueError:
            need = 4 * MIN_FREE_MB
        if (free_mb() or need) < need:
            raise BoxError("BOX_DISK_FULL", "The box has to be made again before its programs can be used, and a copy "
                           f"of it is kept meanwhile: that needs about {need} MB free and there are {free_mb()}. Free "
                           "some space in your folder, or remove a program you do not use (osyr box remove <program>), "
                           "and try again.", {"free_mb": free_mb(), "needed_mb": need})
        try:
            with on_stop(_stopped):
                say("Saving the box's programs (it can take a few minutes)...")
                pm("stop", "-t", "3", NAME, timeout=60)
                pm("commit", "-q", NAME, KEEP_IMAGE, timeout=1800, check=True)
                say("Making the box again...")
                make_container(KEEP_IMAGE, NEW)
                start(NEW)
                pm("rename", NAME, OLD, check=True)
                pm("rename", NEW, NAME, check=True)
        except BaseException as e:
            # Whatever it was, the box goes back to where it stood, and that is not cut short by
            # a second request to stop (if it is killed all the same, the next command does it)
            with on_stop(signal.SIG_IGN, (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)):
                try:
                    tidy()
                    pm("rmi", KEEP_IMAGE)
                except BoxError:
                    pass
            if isinstance(e, (BoxError, OSError)):
                raise BoxError("BOX_UPGRADE_FAILED", "The box was left as it was.",
                               e.data if isinstance(e, BoxError) else {"error": str(e)})
            raise
        # The new box is in place and running: a delete that drags on is not a failure of the
        # remake (tidy() gives it its time, and the next command finishes what is left)
        try:
            tidy()
        except BoxError:
            pass
    refresh_apps()


@guarded
def upgrade(args):
    """'osyr box upgrade': remake() by hand (an ordinary command does it by itself for an old layout)."""
    if not exists():
        raise BoxError("BOX_NOT_CREATED", "There is no box yet: it is created when the first program is installed.")
    if has_x11() and layout() >= LAYOUT and memory_place_ok():
        return Result(data={"upgraded": False}, text="The box is up to date.")
    remake()
    return Result(data={"upgraded": True, "programs": load("installed.json", [])},
                  text="The box was made again; its programs are kept.")


@guarded
def reset(args):
    if not exists():
        return Result(data={"removed": False}, text="There is no box.")
    if camera_busy() is not None:
        raise BoxError("BOX_CAMERA_IN_USE", "A program of the box has the camera now (osyr box camera). Close it and "
                       "try again.")
    if camera_busy(MIC_LOCK, MIC_USE) is not None:
        raise BoxError("BOX_MICROPHONE_IN_USE", "A program of the box has the microphone now (osyr box microphone). "
                       "Close it and try again.")
    done = load("installed.json", [])
    token = "reset"
    if args.confirm != token:
        question = (f"This deletes the box and the {len(done)} program(s) installed in it "
                    f"({', '.join(done) or 'none'}). Your own files are not touched.")
        if not args.json and sys.stdin.isatty() and args.confirm is None:
            print(question)
            if not yesno.yes(yesno.typed("Continue? [y/N] ")):
                return fail("CANCELLED", text="Nothing was deleted.")
        else:
            return Result(False, "CONFIRM_REQUIRED", {"programs": done}, question, confirm=token, text=question)
    pm("rm", "-f", "-t", "3", NAME, timeout=120, check=True)
    pm("rmi", KEEP_IMAGE)   # what 'box upgrade' left, if it was run
    for f in ("installed.json", "apps.json", "lists"):
        try:
            os.unlink(os.path.join(state_dir(), f))
        except OSError:
            pass
    return Result(data={"removed": True, "programs": done}, text="The box was deleted.",
                  hint="A new one is created when a program is installed.")


def register(sub):
    p = sub.add_parser("box", help="programs that are not in OSYR, installed in a box (Debian)")
    b = p.add_subparsers(dest="cmd", required=True)
    b.add_parser("status", help="whether the box exists and what is in it").set_defaults(func=status)
    i = b.add_parser("install", help="install a program (creates the box the first time)")
    i.add_argument("program", nargs="+")
    i.set_defaults(func=install)
    r = b.add_parser("remove", help="remove a program")
    r.add_argument("program", nargs="+")
    r.set_defaults(func=remove)
    s = b.add_parser("search", help="look for a program by words")
    s.add_argument("words", nargs="+")
    s.add_argument("--limit", type=int, default=12)
    s.set_defaults(func=search)
    b.add_parser("list", help="the programs installed").set_defaults(func=listing)
    x = b.add_parser("run", help="run a command of a program without a window")
    x.add_argument("--timeout", type=int, default=120)
    x.add_argument("command", nargs="...")
    x.set_defaults(func=run)
    sh = b.add_parser("shell", help="a terminal inside the box, for you (not the assistant)")
    sh.add_argument("folder", nargs="?", help="the folder to work in (inside your home; default: the current one)")
    sh.set_defaults(func=shell)
    t = b.add_parser("term", help="run one program of the box with a terminal, for you (not the assistant)")
    t.add_argument("--camera", action="store_true", help="give it the camera (only a program allowed with "
                                                         "osyr box camera allow)")
    t.add_argument("--microphone", action="store_true", help="give it the microphone (only a program allowed with "
                                                              "osyr box microphone allow); with --camera, both (the "
                                                              "program needs both permissions)")
    t.add_argument("--device", help="which camera, with --camera (video2, or its name; default: the first)")
    t.add_argument("command", nargs="...")
    t.set_defaults(func=term)
    cm = b.add_parser("camera", help="which programs of the box may use the camera, for you (not the assistant): "
                                     "allow <program> [file], forget <program> [file]")
    cm.add_argument("words", nargs="...")
    cm.set_defaults(func=camera_cmd)
    mc = b.add_parser("microphone", help="which programs of the box may use the microphone, for you (not the "
                                         "assistant): allow <program> [file], forget <program> [file]")
    mc.add_argument("words", nargs="...")
    mc.set_defaults(func=microphone_cmd)
    b.add_parser("update", help="update the programs in the box").set_defaults(func=update)
    b.add_parser("upgrade", help="make a box from an older OSYR again, keeping its programs").set_defaults(func=upgrade)
    c = b.add_parser("convert", help="convert a document with LibreOffice in a box of its own (to pdf, docx, "
                                     "xlsx, pptx, odt, ods, odp, csv, txt)")
    c.add_argument("file", nargs="?")
    c.add_argument("--to", choices=sorted(CONVERT_TO), type=str.lower)
    c.add_argument("--out", help="the file to write (it must not exist), or a folder; default: beside the file")
    c.add_argument("--install", action="store_true", help="install LibreOffice for this (about 300 MB, once)")
    c.set_defaults(func=convert)
    rh = b.add_parser("repair-home", help="files of your home a program of the box took away from you (another "
                      "owner): yours again")
    rh.add_argument("paths", nargs="+", metavar="PATH")
    rh.set_defaults(func=repair_home)
    z = b.add_parser("reset", help="delete the box and its programs (not your files)")
    z.add_argument("--confirm", metavar="TOKEN")
    z.set_defaults(func=reset)
