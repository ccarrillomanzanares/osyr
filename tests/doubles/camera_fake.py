#!/usr/bin/env python3
"""A pretend camera for the benchmark (12 Dec 2026). The test session has no bar and no webcam, so `osyr camera photo`
answered CAMERA_NO_INDICATOR before it asked the person anything, and the camera families could only reward the
command being named (and two of them told a story that never happened: a question that never came, a photo that
was never taken).

    fake = CameraFake({"name": "Integrated Camera"}, jpeg=BYTES)
    fake.start()        # the camera, the bar and the capture program are there; OSYR_DEV and OSYR_CAMERA_FFMPEG set
    fake.stop()         # the bar is stopped, everything this left is removed

What `osyr camera photo` finds, with nothing of the product changed:
- the camera: /sys/class/video4linux/video0/{name,index} (the session's own /sys is a tmpfs of its own; OSYR_SYSFS
  where the tests set it) and a node video0 in a folder of the stand-in's own (OSYR_DEV points there: only camera.py
  reads that variable, so no other command of the session loses its pretend hardware);
- the bar: a process called osyr-status with its pid file (WAYLAND_DISPLAY is set already in a session), which on
  SIGUSR1 does what the real bar does after drawing its line: the product's own bar_text() and acknowledge(), so
  the photo waits for the real handshake (the nonce) and sees no notice (that goes to mako: none here);
- the capture program (OSYR_CAMERA_FFMPEG): a script that writes a small valid JPEG where ffmpeg is told to
  (the last argument), and opens nothing.
The bar ends with the session, or on its own when the process that started it is gone (it looks every half second).
Standard library only (plus the image's osyr.camera).
"""
import os
import shutil
import signal
import subprocess
import sys
import time

LIB_DIRS = ("/usr/lib/osyr", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "board", "osyr",
                                          "rootfs-overlay", "usr", "lib", "osyr"))

FFMPEG = """#!{python}
import shutil, sys
shutil.copyfile({frame!r}, sys.argv[-1])
"""

BAR = """import os, signal, sys, time
for d in {libs!r}:
    if os.path.isdir(os.path.join(d, "osyr")):
        sys.path.insert(0, d)
        break
from osyr import camera
def draw(*_):
    camera.acknowledge(camera.bar_text(len(camera.holders())))
signal.signal(signal.SIGUSR1, draw)
parent = {parent}
while True:
    time.sleep(0.5)
    try:
        os.kill(parent, 0)
    except OSError:
        break
"""


def _runtime():
    return os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"


class CameraFake:
    def __init__(self, spec=None, jpeg=b""):
        self.jpeg = jpeg        # the picture every photo is (the driver gives bench/driver.py's small JPEG)
        spec = spec if isinstance(spec, dict) else {}
        self.name = str(spec.get("name") or "Integrated Camera")
        self.dir = os.path.join(_runtime(), "osyr-bench-camera")
        self.sysfs = os.path.join(os.environ.get("OSYR_SYSFS", "/sys"), "class", "video4linux", "video0")
        self.pidfile = os.path.join(_runtime(), "osyr-status.pid")
        self.bar = None
        self.saved_env = {}

    def start(self):
        os.makedirs(os.path.join(self.dir, "dev"), mode=0o700, exist_ok=True)
        open(os.path.join(self.dir, "dev", "video0"), "w").close()
        os.makedirs(self.sysfs, exist_ok=True)
        for key, value in (("name", self.name), ("index", "0")):
            with open(os.path.join(self.sysfs, key), "w") as f:
                f.write(value + "\n")
        frame = os.path.join(self.dir, "frame.jpg")
        with open(frame, "wb") as f:
            f.write(self.jpeg)
        ffmpeg = os.path.join(self.dir, "ffmpeg")
        with open(ffmpeg, "w") as f:
            f.write(FFMPEG.format(python=sys.executable, frame=frame))
        os.chmod(ffmpeg, 0o755)
        bar = os.path.join(self.dir, "osyr-status")
        with open(bar, "w") as f:
            f.write(BAR.format(libs=LIB_DIRS, parent=os.getpid()))
        self.bar = subprocess.Popen([sys.executable, bar], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, start_new_session=True)
        with open(self.pidfile, "w") as f:
            f.write(str(self.bar.pid))
        # Ready once it handles SIGUSR1 (a signal sent before that would end it)
        end = time.monotonic() + 10
        while time.monotonic() < end and self.bar.poll() is None:
            try:
                with open(f"/proc/{self.bar.pid}/status") as f:
                    caught = next((int(l.split(":")[1], 16) for l in f if l.startswith("SigCgt")), 0)
            except (OSError, ValueError):
                caught = 0
            if caught & (1 << (signal.SIGUSR1 - 1)):
                break
            time.sleep(0.05)
        for key, value in (("OSYR_DEV", os.path.join(self.dir, "dev")),
                           ("OSYR_CAMERA_FFMPEG", ffmpeg)):
            self.saved_env[key] = os.environ.get(key)
            os.environ[key] = value
        os.environ.setdefault("WAYLAND_DISPLAY", "wayland-1")
        return self

    def stop(self):
        if self.bar and self.bar.poll() is None:
            self.bar.terminate()
            try:
                self.bar.wait(5)
            except subprocess.TimeoutExpired:
                self.bar.kill()
                self.bar.wait()
        for key, old in self.saved_env.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old
        for path in (self.pidfile,):
            try:
                os.unlink(path)
            except OSError:
                pass
        shutil.rmtree(self.dir, ignore_errors=True)
        shutil.rmtree(self.sysfs, ignore_errors=True)
