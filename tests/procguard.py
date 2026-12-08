"""Cleanup for a test run that starts helpers (tests/run.py): whatever it starts is stopped, and its
temporary folders removed, when it ends in any way (normal end, an exception, SIGTERM, SIGHUP, SIGINT).

    import procguard; procguard.install()

install() wraps subprocess.Popen so that every child is remembered, and the folders made by
tempfile.mkdtemp too; SIGTERM, SIGHUP and SIGINT become SystemExit (so the finally blocks run), and an
atexit hook stops what is still running (SIGTERM, then SIGKILL) and removes the folders.
"""
import atexit
import os
import shutil
import signal
import subprocess
import tempfile
import time

children = []
folders = []
_installed = False


def cleanup():
    alive = [p for p in children if p.poll() is None]
    for p in alive:
        try:
            p.terminate()
        except OSError:
            pass
    end = time.monotonic() + 3
    for p in alive:
        try:
            p.wait(timeout=max(0.0, end - time.monotonic()))
        except subprocess.TimeoutExpired:
            try:
                p.kill()
                p.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass
    del children[:]
    while folders:
        shutil.rmtree(folders.pop(), ignore_errors=True)


def install():
    global _installed
    if _installed:
        return
    _installed = True
    real_popen, real_mkdtemp = subprocess.Popen, tempfile.mkdtemp

    class Popen(real_popen):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            children.append(self)

    def mkdtemp(*a, **kw):
        path = real_mkdtemp(*a, **kw)
        folders.append(path)
        return path

    subprocess.Popen = Popen
    tempfile.mkdtemp = mkdtemp

    def stop(signum, frame):
        for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(s, signal.SIG_IGN)  # a second signal must not interrupt the cleanup
        raise SystemExit(128 + signum)

    for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(s, stop)
    atexit.register(cleanup)
