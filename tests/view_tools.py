"""Test tools for osyr-call-view, the call's video window, which decodes the VP8 frames that osyr-call-rtc opens and
passes on (docs/VIDEO-CALLS-PLAN.md 8.2): the viewer's build, its --stats mode, and VP8 test streams.

  viewer_cmd()               the command that runs the viewer here (through the Buildroot target tree's own loader:
                             it is cross-built against that tree by scripts/call-view-hostbuild.sh), or None
  ViewStats(track_names)     a viewer --stats process fed from a pipe; .write(record) and .last(track) (its JSON lines)
  vp8_frames(rgb, w, h, ...) [(key, frame bytes)] of one flat colour, made with the host's ffmpeg (libvpx), or None
  record(track, frame)       one record of the view format: u8 track, u32le length, the frame

OSYR_VIEW_BUILD: the directory with osyr-call-view (default build/view of this tree); OSYR_BR_OUTPUT: the Buildroot
output dir whose target tree gives the loader and libraries (default ~/osyr/build/output)."""
import json
import os
import pwd
import shutil
import struct
import subprocess
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# (the account's own home, not $HOME: suites point HOME at a temporary folder)
BR = os.environ.get("OSYR_BR_OUTPUT", os.path.join(pwd.getpwuid(os.getuid()).pw_dir, "osyr/build/output"))
TARGET = os.path.join(BR, "target")
VIEW_BUILD = os.environ.get("OSYR_VIEW_BUILD", os.path.join(ROOT, "build/view"))
VIEW = os.path.join(VIEW_BUILD, "osyr-call-view")
LOADER = [os.path.join(TARGET, "lib/ld-linux-x86-64.so.2"), "--library-path",
          os.path.join(TARGET, "lib") + ":" + os.path.join(TARGET, "usr/lib")]
MAX_FRAME = 4 << 20


def viewer_cmd():
    """[loader..., viewer] or None when there is no viewer build (or no target tree to run it with)."""
    if os.path.exists(VIEW) and os.path.exists(LOADER[0]):
        return LOADER + [VIEW]
    return None


def record(track, frame):
    return bytes([track]) + struct.pack("<I", len(frame)) + frame


def read_record(f):
    """(track, frame) from a binary file object of the view format; None at the end or on bad framing."""
    head = _exact(f, 5)
    if head is None:
        return None
    t, n = head[0], struct.unpack("<I", head[1:])[0]
    if t not in (1, 2) or n > MAX_FRAME:
        return None
    body = _exact(f, n) if n else b""
    if body is None:
        return None
    return t, body


def _exact(f, n):
    buf = bytearray()
    while len(buf) < n:
        b = f.read(n - len(buf))
        if not b:
            return None
        buf += b
    return bytes(buf)


def yuv(rgb):
    """BT.601 studio range (as the helper's test source and the viewer's colours)."""
    r, g, b = (rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255
    return (16 + (65.481 * r + 128.553 * g + 24.966 * b) / 255, 128 + (-37.797 * r - 74.203 * g + 112.0 * b) / 255,
            128 + (112.0 * r - 93.786 * g - 18.214 * b) / 255)


def near(got, rgb, tol=12):
    return bool(got) and all(abs(a - b) <= tol for a, b in zip(got, yuv(rgb)))


def vp8_frames(rgb, w, h, n=15, fps=15, key_every=15):
    """n VP8 frames of a flat colour, w x h, through the host's ffmpeg (libvpx): [(key, bytes)], or None without
    ffmpeg."""
    ff = shutil.which("ffmpeg")
    if not ff:
        return None
    d = tempfile.mkdtemp(prefix="osyr-vp8-")
    out = os.path.join(d, "v.ivf")
    try:
        p = subprocess.run([ff, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                            f"color=c=0x{rgb:06x}:s={w}x{h}:r={fps}", "-frames:v", str(n), "-c:v", "libvpx",
                            "-g", str(key_every), "-keyint_min", str(key_every), "-b:v", "400k", "-f", "ivf", out], capture_output=True, timeout=120)
        if p.returncode != 0:
            return None
        with open(out, "rb") as f:
            data = f.read()
    finally:
        shutil.rmtree(d, ignore_errors=True)
    if data[:4] != b"DKIF":
        return None
    off, frames = struct.unpack("<H", data[6:8])[0], []
    while off + 12 <= len(data):
        k = struct.unpack("<I", data[off:off + 4])[0]
        fr = data[off + 12:off + 12 + k]
        frames.append((not fr[0] & 1, fr))
        off += 12 + k
    return frames


class ViewStats:
    """A viewer --stats process: records written to its stdin, its JSON lines collected. Kills only its own child."""

    def __init__(self, every=5, cmd=None):
        cmd = cmd or viewer_cmd()
        if cmd is None:
            raise FileNotFoundError("no viewer build (scripts/call-view-hostbuild.sh)")
        self.p = subprocess.Popen(cmd + ["--stats", str(every)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
        self.lines, self.err = [], []
        self._lock = threading.Lock()
        self.on_line = None
        threading.Thread(target=self._out, daemon=True).start()
        threading.Thread(target=self._err, daemon=True).start()

    def _out(self):
        for line in self.p.stdout:
            try:
                j = json.loads(line)
            except ValueError:
                continue
            with self._lock:
                self.lines.append(j)
            if self.on_line:
                self.on_line(j)

    def _err(self):
        for line in self.p.stderr:
            try:
                self.err.append(json.loads(line))
            except ValueError:
                pass

    def write(self, data):
        try:
            self.p.stdin.write(data)
            self.p.stdin.flush()
            return True
        except (BrokenPipeError, ValueError, OSError):
            return False

    def last(self, track):
        with self._lock:
            return next((x for x in reversed(self.lines) if x.get("track") == track), {})

    def close(self, timeout=10):
        try:
            self.p.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        try:
            return self.p.wait(timeout)
        except subprocess.TimeoutExpired:
            self.p.kill()
            return self.p.wait()
