"""Camera — photos with the webcam, and what shows the person that a camera is on (docs/CAMERA-PLAN.md).

    osyr camera status        the cameras, and whether one is in use now (and by what, when that is known)
    osyr camera photo         a photo, after a question every time, saved in ~/Pictures/Camera

The rules (docs/SECURITY.md, "Camera"):
- Asked every time: `camera photo` asks its own question (a one-use ticket, never "always"), as `app type` does.
- Never without the indicator: a photo is taken only in the graphical session, once the bar (osyr-status) has
  shown it is on. The bar shows ● CAM from the kernel's own notice of every open of a camera node (inotify on
  /dev/video*: whoever opens it), and while a camera is open it also puts a notice on mako's overlay layer, above
  a fullscreen window that hides the bar. The browser has no camera (docs/CAMERA-PLAN.md: not now, and why).
- The trace (tools.log) has the command, its result, how long it took and the picture's size in pixels and KB:
  never the picture, its name or its folder.

OSYR_DEV and OSYR_SYSFS change /dev and /sys for the tests; OSYR_CAMERA_FFMPEG the program that captures.
"""
import argparse
import ctypes
import glob
import json
import os
import re
import secrets
import stat
import struct
import subprocess
import sys
import threading
import time

from . import notify, trace, voice
from . import yesno
from .result import Result, fail

DEV = os.environ.get("OSYR_DEV", "/dev")
SYSFS = os.environ.get("OSYR_SYSFS", "/sys")
FOLDER = os.path.join("Pictures", "Camera")
ASK_VALID = 120           # seconds a question's ticket is good for (once)
WARMUP_FRAMES = 12        # frames thrown away first: the webcam sets its exposure and white balance on them
CAPTURE_TIMEOUT = 25
SHOWN_WAIT = 3.0          # seconds the bar has to show ● CAM photo before the camera is opened (else no photo)
# Infrared cameras (face login) are UVC devices too: never chosen by default, they give a grey picture
INFRARED = re.compile(r"\b(ir|infra-?red)\b", re.I)


# --- The cameras ------------------------------------------------------------------------------

def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def _num(path):
    m = re.search(r"(\d+)$", path)
    return int(m.group(1)) if m else 0


def cameras():
    """[{device, name, infrared}] of the nodes that capture video, read from sysfs (never by opening them:
    opening is what lights the indicator). A UVC camera has two nodes, the picture (index 0) and its metadata."""
    out = []
    for node in sorted(glob.glob(os.path.join(SYSFS, "class", "video4linux", "video*")), key=_num):
        dev = os.path.basename(node)
        if _read(os.path.join(node, "index")) not in ("", "0"):
            continue
        if not os.path.exists(os.path.join(DEV, dev)):
            continue
        name = _read(os.path.join(node, "name")) or dev
        out.append({"device": dev, "name": name, "infrared": bool(INFRARED.search(name))})
    return out


def nodes():
    """Every camera node in /dev (video*), the metadata ones too: all of them are watched."""
    return sorted(glob.glob(os.path.join(DEV, "video[0-9]*")), key=_num)


def _char_dev(path):
    """The device number of the character device path leads to (an open file of /proc), or None."""
    st = os.stat(path)
    return st.st_rdev if stat.S_ISCHR(st.st_mode) else None


def holders(paths=None):
    """[(pid, name)] of this user's processes that hold a camera node open (from /proc; another user's
    processes are not readable: for those the bar has the kernel's notice, Watch)."""
    want = {os.path.realpath(p) for p in (paths if paths is not None else nodes())}
    if not want:
        return []
    # The devices themselves too: a program in a container (the box's camera, osyr box term --camera) has the node
    # under the name it has there (/dev/video0), which may be another camera's name here, or none
    devs = set()
    for p in want:
        try:
            st = os.stat(p)
        except OSError:
            continue
        if stat.S_ISCHR(st.st_mode):
            devs.add(st.st_rdev)
    out = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        fd_dir = f"/proc/{pid}/fd"
        try:
            fds = os.listdir(fd_dir)
        except OSError:
            continue
        for fd in fds:
            try:
                link = os.readlink(os.path.join(fd_dir, fd))
                if link in want or (devs and link.startswith("/dev/") and _char_dev(os.path.join(fd_dir, fd)) in devs):
                    out.append((int(pid), _read(f"/proc/{pid}/comm") or "?"))
                    break
            except OSError:
                continue
    return out


# --- What is using it, as each user of it says -------------------------------------------------

def runtime_dir():
    return voice.runtime_dir()


def state_path():
    """$XDG_RUNTIME_DIR/osyr/camera.json while `camera photo` has the camera."""
    return os.path.join(runtime_dir(), "osyr", "camera.json")


def _alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def _load(path):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def photo_state():
    """What `camera photo` wrote before opening the camera ({pid, what, device, nonce}), while its process lives."""
    d = _load(state_path())
    return d if d and _alive(d.get("pid")) else None


def bar_text(opens):
    """The bar's camera part. opens: how many opens of a camera node are not yet closed (the kernel's count, or
    this user's processes holding one, whichever is larger). '● CAM photo' while `camera photo` has it (one open
    accounted for), and '● CAM' whenever more are open than that: whatever opened them, they are shown."""
    st = photo_state()
    accounted = 1 if st else 0
    parts = [f"● CAM {_what(st)}"] if accounted else []
    if opens > accounted:
        parts.append("● CAM")
    if call_sharing():
        parts.append("● SHARE")     # (a private call shares a window or the screen: VIDEO-CALLS-PLAN 7.2)
    return " ".join(parts)


def _what(st):
    return "call" if st and st.get("what") == "call" else "photo"


def call_sharing(state=None):
    """A live private call shares a window or the screen now (its state file)."""
    try:
        from .passwords import onscreen
        from .call import store
        s = store.read_private() if state is None else state
        return bool(((s.get("call") or {}).get("video") or {}).get("share")) and onscreen.call_video(s)
    except Exception:  # noqa: BLE001 (the bar never breaks on this)
        return False


def call_band(state=None):
    """What the red band (osyr-recbar) shows for a live private call (VIDEO-CALLS-PLAN 7.2), in the person's language:
    {"text": "" or the words, "gen": the share's band generation or None, "dnd": a whole-screen share is on}. The
    camera's part while the call's camera is on (above a fullscreen window the band is the lasting sign: the notice is
    short); the share's part says what is shared, the whole screen or one window (never which), or that a whole-screen
    share is paused (black) for a private window. Never raises."""
    out = {"text": "", "gen": None, "dnd": False}
    try:
        from .call import private, store
        from .passwords import onscreen
        s = store.read_private() if state is None else state
        if not onscreen.call_video(s):
            return out
        c = s.get("call") or {}
        v = c.get("video") or {}
        parts = []
        if v.get("cam"):
            parts.append(private.words("win_cam_on"))
        if v.get("share"):
            if c.get("share_paused"):
                parts.append(private.words("band_share_paused"))
            else:
                parts.append(private.words("band_share_screen" if c.get("share_kind") == "screen" else "band_share_window"))
            g = c.get("band")
            out["gen"] = g if isinstance(g, str) and len(g) <= 40 else None
            out["dnd"] = c.get("share_kind") == "screen"
        out["text"] = "   ".join(parts)
    except Exception:  # noqa: BLE001 (the band never breaks on this)
        pass
    return out


def call_share_band():
    """The band's words for the call (call_band()["text"])."""
    return call_band()["text"]


def band_path():
    """$XDG_RUNTIME_DIR/osyr/call-band: osyr-recbar writes there "<generation> <monotonic seconds>" each second the band
    is on screen with a call's share in it; the call waits for its own generation (private.py), on the monotonic
    clock (the same CLOCK_MONOTONIC for every process: a change of the wall clock cannot fake or hide a beat)."""
    return os.path.join(runtime_dir(), "osyr", "call-band")


def call_band_beat(gen):
    try:
        _private_dir(os.path.dirname(band_path()))
        with open(band_path() + ".tmp", "w") as f:
            f.write(f"{gen} {time.monotonic():.3f}")
        os.replace(band_path() + ".tmp", band_path())
    except OSError:
        pass


def call_band_seen():
    """(generation, monotonic seconds) of the band's last beat for a call's share, or (None, None)."""
    try:
        gen, mono = _read(band_path()).split()
        return gen, float(mono)
    except ValueError:
        return None, None


DND = {"on": None}
DND_MODE = "call-share"      # etc/xdg/mako/config: other programs' notifications hidden (they are content)


def call_dnd(on):
    """mako's do-not-disturb while a call shares the whole screen (osyr-recbar, every second): set when asked, removed
    when not; the first call of a process always sets it right, so a mode left by a crash is removed. True when
    mako's mode is as asked."""
    on = bool(on)
    if DND["on"] is on:
        return True
    try:
        r = subprocess.run(["makoctl", "mode", "-a" if on else "-r", DND_MODE], capture_output=True, timeout=5,
                           stdin=subprocess.DEVNULL)
        ok = r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    if ok:
        DND["on"] = on
    return ok


def refresh_bar():
    try:
        voice.refresh_bar()
    except Exception:  # noqa: BLE001
        pass


def call_gate(nonce, device=""):
    """The camera of a private call (media.py): the same gate as a photo, '● CAM call' drawn and acknowledged
    within SHOWN_WAIT, else False (CAMERA_NO_INDICATOR). The state stays while the call's process lives (the bar
    then counts that open as the call's); call_gate_end() removes it."""
    if not indicator_running():
        return False
    _private_dir(os.path.dirname(state_path()))
    with open(state_path() + ".tmp", "w") as f:
        json.dump({"pid": os.getpid(), "what": "call", "device": device, "nonce": nonce}, f)
    os.replace(state_path() + ".tmp", state_path())
    refresh_bar()
    if wait_shown(nonce):
        return True
    call_gate_end()
    return False


def call_gate_end():
    st = photo_state()
    if st and st.get("what") == "call" and st.get("pid") == os.getpid():
        for p in (state_path(), ack_path()):
            try:
                os.unlink(p)
            except OSError:
                pass
        refresh_bar()


def ack_path():
    """$XDG_RUNTIME_DIR/osyr/camera-shown: the bar writes there the nonce of the photo whose ● CAM it has drawn."""
    return os.path.join(runtime_dir(), "osyr", "camera-shown")


def acknowledge(text):
    """Called by the bar after it has printed a line with this camera text (and put up its notice): it tells a
    waiting `camera photo` that the mark is on the screen, by writing back the nonce of its state."""
    st = photo_state()
    if not st or f"● CAM {_what(st)}" not in text:
        return
    try:
        _private_dir(os.path.dirname(ack_path()))
        with open(ack_path() + ".tmp", "w") as f:
            f.write(str(st.get("nonce", "")))
        os.replace(ack_path() + ".tmp", ack_path())
    except OSError:
        pass


NOTICE = {"on": ""}
CALL_NOTICE_MS = 6000     # a call's camera: a short notice (it covered the video window and the check code); the
                          # lasting signs are the bar's mark and, above fullscreen windows, the red band in overlay
                          # mode (call_band, osyr-recbar)
NOTICE_WORDS = {
    "en": ("● Camera on", "Photo being taken.", "Your camera is on in a call.", "A program has the camera open."),
    "es": ("● Cámara encendida", "Haciendo una foto.", "Tu cámara está encendida en una llamada.",
           "Un programa tiene la cámara abierta."),
    "ca": ("● Càmera encesa", "Fent una foto.", "La teva càmera està encesa en una trucada.",
           "Un programa té la càmera oberta."),
    "fr": ("● Caméra allumée", "Photo en cours.", "Votre caméra est allumée dans un appel.",
           "Un programme a ouvert la caméra."),
    "de": ("● Kamera an", "Foto wird aufgenommen.", "Ihre Kamera ist in einem Anruf an.",
           "Ein Programm hat die Kamera geöffnet."),
    "it": ("● Fotocamera accesa", "Scatto di una foto.", "La tua fotocamera è accesa in una chiamata.",
           "Un programma ha aperto la fotocamera."),
    "pt": ("● Câmara ligada", "A tirar uma foto.", "A sua câmara está ligada numa chamada.",
           "Um programa tem a câmara aberta."),
}


def notice_words(lang=None):
    lang = (lang or os.environ.get("LANG") or "en")[:2]
    return NOTICE_WORDS.get(lang, NOTICE_WORDS["en"])


def notice(text):
    """While a camera is open, a notice on mako's overlay layer (app "OSYR camera"), so that a fullscreen window,
    which hides the bar, does not hide that the camera is on; closed when none is open. It stays while a photo or an
    unknown program has the camera; a call's camera gets a short one (CALL_NOTICE_MS). Only the camera's part of the
    bar's text counts (a call's ● SHARE has the red band). In the system's language.
    True when the notice is as the text asks (put up, or not needed)."""
    text = " ".join(text.replace("● SHARE", "").split())
    if text == NOTICE["on"]:
        return True
    try:
        if text:
            title, photo, call, other = notice_words()
            brief = text == "● CAM call"
            done = notify.send(title, photo if "photo" in text else call if brief else other, "normal",
                               timeout_ms=CALL_NOTICE_MS if brief else 0, replace="camera", app="OSYR camera")
        else:
            done = notify.close("camera") or True
    except (OSError, subprocess.SubprocessError):
        done = False
    if done:
        NOTICE["on"] = text
    return done


def show(text):
    """After the bar printed its line: the notice, then the acknowledgement a waiting photo needs."""
    if notice(text):
        acknowledge(text)


def wait_shown(nonce, limit=None):
    """True once the bar has acknowledged this nonce (drawn ● CAM photo), False after limit seconds."""
    end = time.monotonic() + (SHOWN_WAIT if limit is None else limit)
    while time.monotonic() < end:
        if _read(ack_path()) == nonce:
            return True
        time.sleep(0.05)
    return False


def indicator_running():
    """The bar is there to show ● CAM (its process, by its pid file)."""
    return bool(os.environ.get("WAYLAND_DISPLAY")) and bool(voice.alive(voice.paths()["status"], "osyr-status"))


# --- The kernel's notice of every open: for the bar ---------------------------------------------

IN_ATTRIB, IN_CLOSE_WRITE, IN_CLOSE_NOWRITE, IN_OPEN = 0x4, 0x8, 0x10, 0x20
IN_MOVED_TO, IN_CREATE, IN_DELETE, IN_DELETE_SELF = 0x80, 0x100, 0x200, 0x400
IN_Q_OVERFLOW, IN_IGNORED, IN_CLOEXEC = 0x4000, 0x8000, 0o2000000
EVENT = struct.Struct("iIII")


class Watch:
    """inotify on every camera node (IN_OPEN, IN_CLOSE): the kernel tells of each open whoever makes it, so the
    bar knows the camera is on even when what opened it says nothing. Each node's opens minus closes is how many
    hold it; /dev is watched for cameras plugged in later (udev gives the node its group after making it:
    IN_ATTRIB). watch() runs in a thread and calls
    changed() after every batch of events."""

    def __init__(self, extra_dirs=()):
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.fd = self.libc.inotify_init1(IN_CLOEXEC)
        if self.fd < 0:
            raise OSError(ctypes.get_errno(), "inotify_init1")
        self.wds = {}      # wd -> node path
        self.count = {}    # node path -> opens not yet closed
        self.dirs = {}
        self.ok = True
        self._add_dir(DEV, IN_CREATE | IN_DELETE | IN_ATTRIB)
        for d in extra_dirs:
            self._add_dir(d, IN_CLOSE_WRITE | IN_MOVED_TO | IN_DELETE)
        for n in nodes():
            self._add_node(n)

    def _add(self, path, mask):
        wd = self.libc.inotify_add_watch(self.fd, os.fsencode(path), mask)
        return wd if wd >= 0 else None

    def _add_dir(self, path, mask):
        wd = self._add(path, mask)
        if wd is not None:
            self.dirs[wd] = path

    def _add_node(self, path):
        if path in self.wds.values():
            return True
        wd = self._add(path, IN_OPEN | IN_CLOSE_WRITE | IN_CLOSE_NOWRITE | IN_DELETE_SELF)
        if wd is None:
            return False   # (not readable yet: udev gives it its group a moment later, IN_ATTRIB)
        self.wds[wd] = path
        self.count[path] = 0
        return True

    def watched(self):
        """Every camera node is watched (False if one could not be: the bar then says CAM ?)."""
        return all(n in self.wds.values() for n in nodes())

    def in_use(self):
        return any(c > 0 for c in self.count.values())

    def opens(self):
        return sum(self.count.values())

    def handle(self, buf):
        changed = False
        i = 0
        while i + EVENT.size <= len(buf):
            wd, mask, _cookie, length = EVENT.unpack_from(buf, i)
            name = buf[i + EVENT.size:i + EVENT.size + length].split(b"\0", 1)[0].decode(errors="replace")
            i += EVENT.size + length
            if mask & IN_Q_OVERFLOW:
                # Events were lost: what this user's processes hold is read again; the rest starts from nothing
                for n in self.count:
                    self.count[n] = len(holders([n]))
                changed = True
                continue
            if wd in self.dirs:
                if self.dirs[wd] == DEV and re.fullmatch(r"video\d+", name):
                    changed = True
                    if mask & (IN_CREATE | IN_ATTRIB):
                        self._add_node(os.path.join(DEV, name))
                continue
            node = self.wds.get(wd)
            if node is None:
                continue
            if mask & IN_OPEN:
                self.count[node] = self.count.get(node, 0) + 1
                changed = True
            if mask & (IN_CLOSE_WRITE | IN_CLOSE_NOWRITE):
                self.count[node] = max(0, self.count.get(node, 0) - 1)
                changed = True
            if mask & (IN_DELETE_SELF | IN_IGNORED):
                self.wds.pop(wd, None)
                self.count.pop(node, None)
                changed = True
        return changed

    def watch(self, changed):
        while True:
            try:
                buf = os.read(self.fd, 64 * 1024)
            except InterruptedError:
                continue
            except OSError:
                self.ok = False
                changed()
                return
            if self.handle(buf):
                changed()

    def start(self, changed):
        threading.Thread(target=self.watch, args=(changed,), daemon=True, name="camera-watch").start()


# --- Photos -------------------------------------------------------------------------------------

def ask_path():
    return os.path.join(runtime_dir(), "osyr", "camera-ask.json")


def _private_dir(path):
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def new_ticket(device):
    """The question's one-use ticket, kept where only this user reads it."""
    token = secrets.token_hex(8)
    _private_dir(os.path.dirname(ask_path()))
    fd = os.open(ask_path() + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"token": token, "device": device, "t": time.time()}, f)
    os.replace(ask_path() + ".tmp", ask_path())
    return token


def take_ticket(token, device):
    """True once for a ticket given in the last ASK_VALID seconds for this camera; it is used up either way."""
    d = _load(ask_path())
    try:
        os.unlink(ask_path())
    except OSError:
        pass
    return bool(d and token and secrets.compare_digest(str(d.get("token", "")), str(token))
                and d.get("device") == device and 0 <= time.time() - float(d.get("t", 0)) <= ASK_VALID)


def choose(cams, wanted):
    if wanted:
        w = wanted.removeprefix(DEV + "/").removeprefix("/dev/")
        return next((c for c in cams if c["device"] == w or c["name"].casefold() == wanted.casefold()), None)
    return next((c for c in cams if not c["infrared"]), cams[0] if cams else None)


def photo_name(folder):
    stamp = time.strftime("%Y%m%d_%H%M%S")
    for i in range(100):
        name = f"IMG_{stamp}{'' if i == 0 else f'_{i}'}.jpg"
        if not os.path.exists(os.path.join(folder, name)):
            return name
    return f"IMG_{stamp}_{secrets.token_hex(3)}.jpg"


def ffmpeg():
    return os.environ.get("OSYR_CAMERA_FFMPEG") or "ffmpeg"


def capture(dev, out):
    """One picture from the camera into out (JPEG): first as MJPEG at 1280x720 (most webcams), else in whatever
    the camera gives by itself. (ok, the last line ffmpeg said)."""
    base = [ffmpeg(), "-hide_banner", "-loglevel", "error", "-nostdin", "-f", "v4l2"]
    after = ["-i", dev, "-vf", f"select=gte(n\\,{WARMUP_FRAMES})", "-frames:v", "1", "-update", "1",
             "-q:v", "2", "-y", out]
    said = ""
    for first in (["-input_format", "mjpeg", "-video_size", "1280x720"], []):
        try:
            p = subprocess.run(base + first + after, capture_output=True, text=True, timeout=CAPTURE_TIMEOUT,
                               stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            return False, "timeout"
        except OSError as e:
            return False, f"{type(e).__name__}"
        said = (p.stderr.strip().splitlines() or [""])[-1]
        if p.returncode == 0 and os.path.isfile(out) and os.path.getsize(out) > 0:
            return True, said
        if re.search(r"busy", p.stderr, re.I):
            return False, "busy"
    return False, said or "no picture"


def picture_size(path):
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return None


def shown_path(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home + "/") else path


def status(args):
    cams = cameras()
    users = holders()
    data = {"cameras": [{"device": c["device"], "name": c["name"], "infrared": c["infrared"]} for c in cams],
            "in_use": bool(users) or bool(photo_state()), "by": sorted({n for _, n in users}),
            "indicator": indicator_running()}
    if not cams:
        return Result(True, "OK", data, "This computer has no camera OSYR can use; a USB webcam works once plugged in.",
                      text="No camera found.")
    text = "; ".join(c["name"] + (" (infrared)" if c["infrared"] else "") for c in cams)
    text += ". In use now." if data["in_use"] else ". Not in use."
    return Result(True, "OK", data, text=text)


def photo(args):
    if not indicator_running():
        return fail("CAMERA_NO_INDICATOR", "The camera is only used in the graphical session, where the bar shows "
                    "it is on. Tell the user; nothing was taken.")
    cams = cameras()
    cam = choose(cams, getattr(args, "device", None))
    if not cam:
        if cams:
            return fail("CAMERA_UNKNOWN", "osyr camera status lists the cameras.",
                        {"cameras": [c["name"] for c in cams]})
        return fail("CAMERA_NONE", "This computer has no camera OSYR can use (a USB webcam works once plugged in). "
                    "Tell the user; nothing was taken.")
    dev = os.path.join(DEV, cam["device"])
    question = f"Take a photo with the camera ({cam['name']}) now? It is saved in Pictures/Camera."
    if not take_ticket(getattr(args, "confirm", None), cam["device"]):
        if not args.json and sys.stdin.isatty() and getattr(args, "confirm", None) is None:
            print(question)
            if not yesno.yes(yesno.typed("Continue? [y/N] ")):
                return fail("CANCELLED", text="No photo was taken.")
        else:
            return Result(False, "CONFIRM_REQUIRED", {"camera": cam["name"]}, question,
                          confirm=new_ticket(cam["device"]), text=question)
    if holders([dev]):
        return fail("CAMERA_BUSY", "Another program is using the camera. Tell the user.")
    folder = os.path.join(os.path.expanduser("~"), FOLDER)
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, photo_name(folder))
    tmp = os.path.join(folder, f".camera-{secrets.token_hex(4)}.jpg")
    start = time.monotonic()
    # The bar first: the camera is opened only once the bar says it has drawn ● CAM photo (and put up its
    # notice above any fullscreen window); a bar that does not answer means no photo
    _private_dir(os.path.dirname(state_path()))
    nonce = secrets.token_hex(8)
    with open(state_path() + ".tmp", "w") as f:
        json.dump({"pid": os.getpid(), "what": "photo", "device": cam["device"], "nonce": nonce}, f)
    os.replace(state_path() + ".tmp", state_path())
    try:
        voice.refresh_bar()
        if not wait_shown(nonce):
            trace.record("camera capture", "fail", "CAMERA_NO_INDICATOR", time.monotonic() - start, "bar did not show it")
            return fail("CAMERA_NO_INDICATOR", "The bar did not show that the camera would be on, so no photo was "
                        "taken. Tell the user; if it happens again, they can send a report with /report.")
        good, said = capture(dev, tmp)
        if good:
            os.replace(tmp, out)
    finally:
        for p in (state_path(), tmp, ack_path()):
            try:
                os.unlink(p)
            except OSError:
                pass
        voice.refresh_bar()
    took = time.monotonic() - start
    if not good:
        code = "CAMERA_BUSY" if said == "busy" else "CAMERA_FAILED"
        trace.record("camera capture", "fail", code, took, f"ffmpeg: {said}")
        return fail(code, "The camera gave no picture. Tell the user; " + (
            "another program is using it." if said == "busy" else "if it happens again, they can send a report "
            "with /report."), {"error": trace.scrub(said) or ""})
    size = picture_size(out)
    kb = os.path.getsize(out) // 1024
    # The trace: how it went and how big the picture is, never the picture nor where it is
    trace.record("camera capture", "ok", "OK", took,
                 f"{size[0]}x{size[1]}, {kb} KB" if size else f"{kb} KB")
    data = {"path": shown_path(out), "camera": cam["name"]}
    if size:
        data.update(width=size[0], height=size[1])
    return Result(True, "OK", data, "The photo is in Pictures/Camera; the Photos application finds and shows it (the "
               "newest photo).", text=f"Photo saved in {shown_path(out)}")


def register(sub):
    p = sub.add_parser("camera", help="the webcam: photos (asked every time, shown in the bar while it is on)")
    s = p.add_subparsers(dest="action", required=True)
    s.add_parser("status", help="the cameras, and whether one is in use now").set_defaults(func=status)
    ph = s.add_parser("photo", help="take a photo with the webcam, saved in Pictures/Camera (asks first)")
    ph.add_argument("--device", help="which camera (videoN or its name); the first one by default")
    ph.add_argument("--confirm", help=argparse.SUPPRESS)
    ph.set_defaults(func=photo)
