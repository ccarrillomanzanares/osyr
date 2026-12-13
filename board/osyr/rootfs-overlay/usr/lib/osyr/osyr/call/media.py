"""The video pipes of a private call on the OSYR desktop (docs/VIDEO-CALLS-PLAN.md 8.2, 8.3).

    osyr-call-capture --camera /dev/videoN | --screen output|window:<id>   ->  frames  ->  osyr-call-rtc (fd:N)
    osyr-call-rtc --view-fd N   ->  opened VP8 frames, still encoded  ->  osyr-call-view (decodes; the video window)

This process sits between them and holds no picture longer than one frame: it only moves whole frames, so a capture
that is stopped half way through a frame never leaves the helper's input out of step (the helper keeps its input
open while a track is off and reads on from a frame boundary). Capture frames: u32le width, u32le height, I420
(width*height*3/2); sizes are checked (even, at most 1920x1080). From the helper to the viewer: u8 track (1 camera,
2 screen), u32le length (at most 4 MiB; 0 = the track stopped), the VP8 frame. The helper holds the call's keys, so
it never decodes the other side's video: the viewer does, in its sandbox (VIDEO-CALLS-PLAN 8.2). A viewer decodes
only from a key frame: when one (re)starts, and whenever it says {"ev":"need_key"}, ask_key(track) asks the helper
to ask the other side for one (at most every KEY_ASK_S per track).

The camera's gate (SECURITY.md 11b): osyr-call-capture --camera waits for "go <nonce>" on its stdin and opens
nothing before; the nonce is given only once the bar has drawn "● CAM call" (camera.py, the same acknowledgement as a
photo's), within 3 seconds, else CAMERA_NO_INDICATOR and nothing is opened.

A whole-screen share sends black frames while a secret window (osyr-secret, the password vault) is on screen: the
capture says so on its stderr ({"ev":"private_window","on":true|false}) and on_private(track, on) tells the session,
which tells the person (a notice, the band) and the trace: a share is never black without the person knowing. The
call's own video window does not black it out (osyr-call-capture's names.c). The video window is closed once the
other side sends nothing (both tracks stopped): an empty window is not left open.
"""
import json
import os
import secrets
import shutil
import struct
import subprocess
import threading
import time

CAPTURE = "osyr-call-capture"
VIEWER = "osyr-call-view"
MAX_W, MAX_H = 1920, 1080
MAX_VP8 = 4 << 20             # one VP8 frame to the viewer
KEY_ASK_S = 0.5
TRACKS = ("camera", "screen")
CAMERA_DEVICE = None          # (tests; else the first /dev/videoN)


def available():
    """Video is offered only where both programs are installed (and the helper, which ships with them)."""
    return bool(shutil.which(CAPTURE)) and bool(shutil.which(VIEWER))


def _read_exact(f, n):
    buf = bytearray()
    while len(buf) < n:
        b = f.read(n - len(buf))
        if not b:
            return None
        buf += b
    return bytes(buf)


def read_frame(f, with_track=False):
    """One frame from a pipe: (track or None, w, h, header+data bytes as written), or None at the end or on a bad
    size (the reader stops: a stream that is out of step is not guessed at)."""
    head = _read_exact(f, 9 if with_track else 8)
    if head is None:
        return None
    t = head[0] if with_track else None
    w, h = struct.unpack("<II", head[-8:])
    if not (0 <= w <= MAX_W and 0 <= h <= MAX_H and w % 2 == 0 and h % 2 == 0):
        return None
    body = _read_exact(f, w * h * 3 // 2) if w and h else b""
    if body is None:
        return None
    return t, w, h, head + body


def read_vp8(f):
    """One record from the helper's view fd: (track, header+frame bytes as written), or None at the end or on bad
    framing (a bad track, a length above 4 MiB: the reader stops, a stream out of step is not guessed at)."""
    head = _read_exact(f, 5)
    if head is None:
        return None
    t, n = head[0], struct.unpack("<I", head[1:])[0]
    if t not in (1, 2) or n > MAX_VP8:
        return None
    body = _read_exact(f, n) if n else b""
    if body is None:
        return None
    return t, head + body


class VideoMedia:
    """The pipes and the two kinds of child processes of one call. Kills only its own children."""

    def __init__(self, title="Call", capture=None, viewer=None, camera_device=None, on_off=None, gate=None,
                 on_private=None):
        self.capture, self.viewer_cmd, self.title = capture or CAPTURE, viewer or VIEWER, title
        self.camera_device = camera_device
        self.on_off = on_off or (lambda track, why: None)      # a source ended by itself
        self.gate = gate                                        # camera gate: callable(nonce) -> bool (bar drew it)
        self.on_private = on_private or (lambda track, on: None)   # a whole-screen share blacked out / back
        # the password vault's runtime folder: its shown.<pid> markers say a password is shown in a terminal
        # (passwords/onscreen.py); passed even when it does not exist yet (the capture watches it)
        self.markers_dir = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "osyr",
                                        "passwords")
        self.src = {}                                           # track -> (read fd for the helper, write fd here)
        for t in TRACKS:
            r, w = os.pipe()
            os.set_inheritable(r, True)
            self.src[t] = (r, w)
        self.view_r, self.view_w = os.pipe()
        os.set_inheritable(self.view_w, True)
        self.procs = {}
        self.viewer = None
        self.ask_key = lambda track: None                      # set by the session: {"op":"keyframe"} to the helper
        self._receiving = set()                                 # tracks whose frames come (not stopped)
        self._asked = {}
        self._lock = threading.Lock()
        self.closed = False
        threading.Thread(target=self._view_loop, daemon=True).start()

    # --- for the helper's command line ---
    def helper_args(self):
        return ["--view-fd", str(self.view_w)]

    def pass_fds(self):
        return tuple(r for r, _ in self.src.values()) + (self.view_w,)

    def source(self, track):
        return f"fd:{self.src[track][0]}"

    def after_helper_started(self):
        """The helper holds its own copies now: ours of its ends are closed (so the viewer pipe ends with it)."""
        for t in TRACKS:
            r, w = self.src[t]
            try:
                os.close(r)
            except OSError:
                pass
        try:
            os.close(self.view_w)
        except OSError:
            pass

    # --- sources ---
    def camera_path(self):
        if self.camera_device or CAMERA_DEVICE:
            return self.camera_device or CAMERA_DEVICE
        for n in range(10):
            p = f"/dev/video{n}"
            if os.path.exists(p):
                return p
        return None

    def start(self, track, target=None):
        """Starts the capture of a track. -> None when it runs, or an error code."""
        if track == "camera":
            dev = self.camera_path()
            if not dev:
                return "CALL_NO_CAMERA"
            argv = [self.capture, "--camera", dev]
        else:
            if target == "screen":
                argv = [self.capture, "--screen", "output"]
            elif isinstance(target, str) and target.startswith("window:") and 7 < len(target) <= 80:
                argv = [self.capture, "--screen", target]
            else:
                return "SHARE_CANCELLED"
            argv.append("--gate")
            argv += ["--private-markers", self.markers_dir]   # (a password shown in a terminal: black meanwhile)
        self.stop(track)
        try:
            p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 close_fds=True)
        except OSError:
            return "CALL_NO_CAMERA" if track == "camera" else "SHARE_FAILED"
        nonce = secrets.token_hex(8)
        try:
            p.stdin.write((nonce + "\n").encode())
            p.stdin.flush()
            ok = self.gate(track, nonce) if self.gate else True
            if not ok:
                self._kill(p, close_out=True)
                return "CAMERA_NO_INDICATOR" if track == "camera" else "SHARE_NO_BAND"
            p.stdin.write(f"go {nonce}\n".encode())
            p.stdin.flush()
        except OSError:
            self._kill(p, close_out=True)
            return "CALL_NO_CAMERA" if track == "camera" else "SHARE_FAILED"
        with self._lock:
            self.procs[track] = p
        threading.Thread(target=self._relay, args=(track, p), daemon=True).start()
        threading.Thread(target=self._events, args=(track, p), daemon=True).start()
        return None

    def _events(self, track, p):
        """The capture's stderr (JSON lines, bounded; also read so that it never blocks on a full pipe): only
        {"ev":"private_window","on":bool} is acted on, and only while p is this track's capture."""
        f = p.stderr
        if f is None:
            return
        try:
            while True:
                line = f.readline(512)
                if not line:
                    return
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if isinstance(j, dict) and j.get("ev") == "private_window" and isinstance(j.get("on"), bool):
                    with self._lock:
                        mine = self.procs.get(track) is p
                    if mine and not self.closed:
                        self.on_private(track, j["on"])
        except (OSError, ValueError):
            return

    def _relay(self, track, p):
        w = self.src[track][1]
        why = "ended"
        while True:
            fr = read_frame(p.stdout)
            if fr is None:
                break
            try:
                self._write_all(w, fr[3])
            except OSError:
                why = "helper"
                break
        with self._lock:
            mine = self.procs.get(track) is p
            if mine:
                del self.procs[track]
        self._kill(p)
        if mine and not self.closed:
            self.on_off(track, "SOURCE_ENDED" if why == "ended" else "VIDEO_FAILED")

    @staticmethod
    def _write_all(fd, data):
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            view = view[n:]

    def stop(self, track):
        with self._lock:
            p = self.procs.pop(track, None)
        if p is not None:
            self._kill(p)

    @staticmethod
    def _kill(p, close_out=False):
        """Stops our own child (by its handle). close_out: its stdout and stderr too (only where no thread of ours
        reads them: a capture that never got its go)."""
        try:
            p.stdin.close()
        except (OSError, AttributeError):
            pass
        try:
            p.terminate()          # (our own child, by its handle)
            p.wait(2)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
        except OSError:
            pass
        if close_out:
            for f in (p.stdout, p.stderr):
                try:
                    if f is not None:
                        f.close()
                except OSError:
                    pass

    # --- the video window ---
    def _view_loop(self):
        f = os.fdopen(self.view_r, "rb", buffering=0)
        while True:
            fr = read_vp8(f)
            if fr is None:
                break
            t, data = fr
            stopped = len(data) == 5
            if stopped:
                self._receiving.discard(t)
            else:
                self._receiving.add(t)
            if stopped and not self._receiving:
                self.close_viewer()     # the other side sends nothing now: no empty window left open
                continue
            v = self._viewer(want=not stopped)
            if v is None:
                continue
            try:
                self._write_all(v.stdin.fileno(), data)
            except OSError:
                self.viewer = None      # closed by the person: opened again with the next frame of a track
        self.close_viewer()

    def _key(self, track):
        """Asks for a key frame of track 1 or 2 (rate-limited: the viewer's own asks come from hostile input)."""
        name = TRACKS[track - 1] if track in (1, 2) else None
        if name is None:
            return
        now = time.monotonic()
        if now - self._asked.get(track, -KEY_ASK_S) < KEY_ASK_S:
            return
        self._asked[track] = now
        try:
            self.ask_key(name)
        except Exception:  # noqa: BLE001 — a helper that is gone: nothing to ask
            pass

    def _viewer_out(self, v):
        """The viewer's stdout: {"ev":"need_key","track":N} lines (bounded; anything else ignored)."""
        while True:
            line = v.stdout.readline(256)
            if not line:
                return
            try:
                j = json.loads(line)
            except ValueError:
                continue
            if isinstance(j, dict) and j.get("ev") == "need_key" and j.get("track") in (1, 2):
                self._key(j["track"])

    def _viewer(self, want):
        v = self.viewer
        if v is not None and v.poll() is None:
            return v
        if not want or self.closed:
            return None
        try:
            cmd = list(self.viewer_cmd) if isinstance(self.viewer_cmd, (list, tuple)) else [self.viewer_cmd]
            self.viewer = subprocess.Popen(cmd + ["--title", self.title], stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, close_fds=True)
        except OSError:
            self.viewer = None
            return None
        threading.Thread(target=self._viewer_out, args=(self.viewer,), daemon=True).start()
        for t in sorted(self._receiving):   # a new viewer decodes only from a key frame
            self._key(t)
        return self.viewer

    def viewer_open(self):
        v = self.viewer
        return v is not None and v.poll() is None

    def close_viewer(self):
        v, self.viewer = self.viewer, None
        if v is not None:
            self._kill(v)

    def close(self):
        self.closed = True
        for t in TRACKS:
            self.stop(t)
            try:
                os.close(self.src[t][1])
            except OSError:
                pass
        self.close_viewer()

