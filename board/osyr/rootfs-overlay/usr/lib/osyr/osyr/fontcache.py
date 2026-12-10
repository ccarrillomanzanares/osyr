"""OSYR — the user's font cache rebuilt once after the image changes (called by osyr-skel-sync at login).

fontconfig keeps ~/.cache/fontconfig while the font folders keep their date; an image built before 11 Dec 2026
kept the folders' date of the first build, so after an update a new font (Inter, v0.52.0) went unseen. Since then
post-build.sh dates the folders with each build; this is the second guard: when /etc/osyr/build-info differs from
the one seen at the last login, fc-cache runs for the user (a few seconds, once per image). Traced as 'fonts'."""
import hashlib
import os
import shutil
import subprocess
import time

from . import trace

BUILD_INFO = "/etc/osyr/build-info"
TIMEOUT_S = 20   # at login, before the desktop: never longer (fontconfig rescans the re-dated folders anyway)


def stamp_path():
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return os.path.join(base, "osyr", "fonts-build")


def image_id(build_info=BUILD_INFO):
    try:
        with open(build_info, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()[:16]
    except OSError:
        return None


def refresh(build_info=BUILD_INFO):
    """Run fc-cache when the image changed since the last login. Returns what happened: 'same', 'no_image',
    'no_fc_cache', 'done', 'fail' or 'failed_before'. One try per image: a failure is written in the stamp, so a
    later login does not wait for it again. Never raises."""
    now = image_id(build_info)
    if now is None:
        return "no_image"
    path = stamp_path()
    try:
        with open(path) as f:
            seen = f.read().strip()
        if seen == now:
            return "same"
        if seen == now + " failed":
            return "failed_before"
    except OSError:
        pass
    fc = shutil.which("fc-cache")
    if not fc:
        trace.record("fonts", "fail", "NO_FC_CACHE")
        return "no_fc_cache"
    start = time.monotonic()
    path_ok = _stamp(path, now + " failed")   # replaced by the plain id when fc-cache ends well
    try:
        rc = subprocess.run([fc, "-f"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, timeout=TIMEOUT_S).returncode
    except (OSError, subprocess.TimeoutExpired) as e:
        trace.record("fonts", "fail", "FC_CACHE_FAILED", time.monotonic() - start, type(e).__name__)
        return "fail"
    seconds = time.monotonic() - start
    if rc != 0:
        trace.record("fonts", "fail", "FC_CACHE_FAILED", seconds, f"exit {rc}")
        return "fail"
    if not (path_ok and _stamp(path, now)):
        trace.record("fonts", "fail", "STAMP_FAILED", seconds)
        return "fail"
    trace.record("fonts", "ok", "OK", seconds, "cache rebuilt for a new image")
    return "done"


def _stamp(path, text):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text + "\n")
        return True
    except OSError:
        return False
