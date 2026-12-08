"""The browser's camera and microphone: OSYR asks the person, per site (docs/CAMERA-PLAN.md, part 3).

cog (patched: --media-permission-helper) runs `osyr-browser-media WHAT URI` when a page asks for the camera or the
microphone, without waiting for it; exit status 0 lets the page have them, anything else refuses. WHAT is
"camera", "microphone", "camera,microphone", or "devices" (the names of the devices, for a page's list: only for a
site already allowed, never asked).

- Saved per site (scheme://host[:port]) in the browser's profile, media.json, the file Falken's apps/browser lists
  (browser.permissions) and takes back (browser.revoke): {"sites": {origin: {"camera": "allow"|"deny",
  "microphone": ..., "since": "2026-12-08T21:05"}}}. A site with every kind it asks for allowed is let in at once;
  one with any of them refused is refused at once; any other is asked.
- The question is OSYR's, never the page's: a terminal window of its own (app id falken-ask: 'osyr app type' and
  'app key' refuse falken- windows, and the keys a page or the assistant send go to the window that has the focus,
  which this one takes). The first keys after it opens are ignored (the person may be typing in the page). No answer
  in ANSWER_WAIT seconds is a no, not saved.
- Only https pages (and http on this computer): the browser does not offer the camera to others anyway.
- Only with the bar running (camera.indicator_running): a page uses the camera only where ● CAM can be shown.
- The trace: what was asked and the answer, never the site.
"""
import json
import os
import re
import secrets
import select
import subprocess
import sys
import termios
import time
import tty
import urllib.parse

from . import camera, trace

KINDS = ("camera", "microphone")
ANSWER_WAIT = 60
DEAF_FIRST = 0.8    # seconds of keys thrown away when the question opens
ANSWERS = {"y": "once", "a": "always", "n": "no", "v": "never", "\x1b": "no"}


def profile_dir():
    """The browser's profile: FALKEN_BROWSER_PROFILE (apps/browser gives it to cog, whose XDG_DATA_HOME is the
    sites' own storage), else ~/.local/share/falken/browser."""
    p = os.environ.get("FALKEN_BROWSER_PROFILE")
    if p:
        return p
    return os.path.join(os.path.expanduser("~"), ".local", "share", "falken", "browser")


def store_path():
    return os.path.join(profile_dir(), "media.json")


def origin_of(uri):
    """scheme://host[:port] of a page whose site may be asked about, or None (not https, nor http here)."""
    try:
        u = urllib.parse.urlsplit(str(uri))
        host = (u.hostname or "").lower()
        port = u.port
    except ValueError:
        return None
    if not host or not re.fullmatch(r"[a-z0-9.:\[\]-]{1,253}", host):
        return None
    local = host in ("localhost", "127.0.0.1", "[::1]", "::1")
    if u.scheme != "https" and not (u.scheme == "http" and local):
        return None
    default = {"https": 443, "http": 80}[u.scheme]
    return f"{u.scheme}://{host}" + (f":{port}" if port and port != default else "")


def site_of(origin):
    return urllib.parse.urlsplit(origin).netloc


def load():
    try:
        with open(store_path()) as f:
            d = json.load(f)
        sites = d.get("sites") if isinstance(d, dict) else None
        return {"sites": sites if isinstance(sites, dict) else {}, "revoked": d.get("revoked") or {}}
    except (OSError, ValueError):
        return {"sites": {}, "revoked": {}}


def save(d):
    os.makedirs(profile_dir(), mode=0o700, exist_ok=True)
    tmp = store_path() + f".{secrets.token_hex(4)}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(d, f, indent=1, sort_keys=True)
    os.replace(tmp, store_path())


def saved_answer(origin, kinds):
    """'allow' if every kind is allowed for the site, 'deny' if any is refused, else None (ask)."""
    entry = load()["sites"].get(origin) or {}
    said = [entry.get(k) for k in kinds]
    if "deny" in said:
        return "deny"
    if said and all(s == "allow" for s in said):
        return "allow"
    return None


def remember(origin, kinds, answer):
    d = load()
    entry = d["sites"].setdefault(origin, {})
    for k in kinds:
        entry[k] = answer
    entry["since"] = time.strftime("%Y-%m-%dT%H:%M")
    save(d)


def words(kinds):
    return " and ".join({"camera": "CAMERA", "microphone": "MICROPHONE"}[k] for k in kinds)


# --- The question, in its own window -----------------------------------------------------------

def prompt(site, kinds, answer_file):
    """Runs inside the question's window: shows it, reads one key, writes the answer."""
    w = words(kinds)
    sys.stdout.write(f"\n  {site}\n  wants to use your {w}.\n\n"
                     f"   y   allow this time\n"
                     f"   a   always allow on {site}\n"
                     f"   n   not now\n"
                     f"   v   never on {site}\n\n"
                     f"  (Esc: not now. Nothing is allowed in {ANSWER_WAIT} s without an answer.)\n")
    sys.stdout.flush()
    answer = "no"
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setcbreak(fd)
        time.sleep(DEAF_FIRST)
        termios.tcflush(fd, termios.TCIFLUSH)   # (keys meant for the page are not an answer)
        end = time.monotonic() + ANSWER_WAIT
        while time.monotonic() < end:
            r, _, _ = select.select([fd], [], [], max(0.0, end - time.monotonic()))
            if not r:
                break
            key = os.read(fd, 16).decode(errors="replace")[:1].lower()
            if key in ANSWERS:
                answer = ANSWERS[key]
                break
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    with open(answer_file, "w") as f:
        f.write(answer)


def ask(site, kinds):
    """The person's answer (once, always, no, never), or 'no' when nobody answered or there is no screen."""
    if not os.environ.get("WAYLAND_DISPLAY"):
        return "no"
    d = os.path.join(camera.runtime_dir(), "osyr")
    os.makedirs(d, mode=0o700, exist_ok=True)
    answer_file = os.path.join(d, f"media-answer-{secrets.token_hex(6)}")
    term = os.environ.get("OSYR_ASK_TERMINAL") or "foot"
    cmd = [term, "-c", "/etc/xdg/foot/foot.ini", "--app-id=falken-ask", "--title", f"{site}: {words(kinds).lower()}",
           "-W", "64x13", sys.executable, "-I", os.path.abspath(sys.argv[0]), "--prompt", site, ",".join(kinds),
           answer_file]
    if term != "foot":
        cmd = [term, sys.executable, "-I", os.path.abspath(sys.argv[0]), "--prompt", site, ",".join(kinds), answer_file]
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return "no"
    try:
        p.wait(timeout=ANSWER_WAIT + 5)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    try:
        with open(answer_file) as f:
            got = f.read().strip()
        os.unlink(answer_file)
    except OSError:
        got = "no"
    return got if got in ("once", "always", "no", "never") else "no"


def decide(what, uri):
    """0 (yes) or 1 (no) for cog, and the code for the trace."""
    origin = origin_of(uri)
    if what == "devices":
        if origin and any(v == "allow" for k, v in (load()["sites"].get(origin) or {}).items() if k in KINDS):
            return 0, "SAVED_ALLOW"
        return 1, "NOT_ALLOWED"
    kinds = [k for k in KINDS if k in what.split(",")]
    if not kinds or what.replace("camera", "").replace("microphone", "").strip(",") != "":
        return 1, "BAD_REQUEST"
    if not origin:
        return 1, "NOT_HTTPS"
    saved = saved_answer(origin, kinds)
    if saved == "deny":
        return 1, "SAVED_DENY"
    if not camera.indicator_running():
        # (no bar, no ● CAM: never, even for a site allowed before)
        return 1, "NO_INDICATOR"
    if saved == "allow":
        return 0, "SAVED_ALLOW"
    answer = ask(site_of(origin), kinds)
    if answer == "always":
        remember(origin, kinds, "allow")
    elif answer == "never":
        remember(origin, kinds, "deny")
    return (0 if answer in ("once", "always") else 1), answer.upper()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--prompt"] and len(argv) == 4:
        prompt(argv[1], [k for k in argv[2].split(",") if k in KINDS], argv[3])
        return 0
    if len(argv) != 2:
        print("usage: osyr-browser-media camera|microphone|camera,microphone|devices URI", file=sys.stderr)
        return 2
    start = time.monotonic()
    try:
        rc, code = decide(argv[0], argv[1])
    except Exception as e:
        trace.record("browser media", "crash", None, time.monotonic() - start, trace.crash(e))
        return 1
    what = argv[0] if re.fullmatch(r"[a-z,]{1,30}", argv[0]) else "?"
    trace.record("browser media", "ok" if rc == 0 else "fail", code, time.monotonic() - start, what)
    return rc
