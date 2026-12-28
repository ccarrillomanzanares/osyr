"""osyr screen record — record the screen to a video in ~/Videos (wf-recorder).

    osyr screen record start [--area | --window | --output NAME] [--sound] [--mic] [--max MINUTES]
                             [--fps N]
    osyr screen record stop
    osyr screen record status

What it keeps to the rules of OSYR (8 Dec 2026, approved by the owner):
- While a recording runs a red band is always on the top of the screen (a second sway bar, shown by
  start before the recorder begins: if it cannot be shown, nothing is recorded). Nothing in OSYR turns it off
  but stopping: Super+Alt+R, `osyr screen record stop`, "para de grabar" to the assistant, or the limit.
- It stops by itself after the limit (30 minutes by default, 240 at most) and when the disk is nearly full.
- The assistant asks every time before a recording with the microphone (osyr-chat); `start` itself never asks.
- Nothing is uploaded: the video is a file in ~/Videos and the trace (tools.log) holds only how long it was,
  how big (MB) and why it ended. The path and the area are kept only in the state of the recording
  ($XDG_RUNTIME_DIR/osyr/screenrec/state.json, which stays until the next login or start; the problem report
  never reads it: diag_text() gives it the phase, the reason and the last lines of the recorder, scrubbed).
- If the program that watches is killed, the recorder is stopped the next time anything asks (active()), and
  by the kernel at once (PDEATHSIG); the band stays until the recorder is gone. A band that is not really on
  screen (osyr-recbar writes a heartbeat every second) stops the recording after a few seconds.
- Light on old computers: the frame rate comes from the CPU (10 fps up to 2 threads or without AVX2, 15 up to
  4 threads, 24 up to 8, else 30), the smaller computers record at most 1280 pixels wide, the encoder is
  VP8 realtime (libvpx) with half the threads, sound as Opus, in .webm. There is no .mp4: H.264 needs x264, which
  would make the image's ffmpeg GPL and has patent issues (decision of 8 Dec 2026). It is written as .mkv (which
  survives a power cut) and turned into .webm when it stops (a copy, no new encoding).

The recording runs in a program of its own, /usr/lib/osyr/osyr-screenrec (run() below), that outlives the
command that started it.
"""
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

from . import trace
from .result import Result, fail

RECORDER = "wf-recorder"
PROGRAM = os.environ.get("OSYR_SCREENREC_PROGRAM") or "/usr/lib/osyr/osyr-screenrec"   # (the tests give their own)
DEFAULT_MINUTES, MAX_MINUTES = 30, 240
MIN_FREE = 1 << 30            # stop with less than 1 GiB free
BAR = "osyr-rec"              # the id of the red bar (etc/sway/config.d/60-osyr-screenrec.conf)
MIX = "osyr-rec-mix"          # the pulse sink that mixes the system sound and the microphone
STALE, GRACE = 3, 6           # seconds without a heartbeat of the band: asked to show again / recording stopped
REMUX_MARGIN = 64 << 20       # free space needed beyond the size of the recording to copy it into .webm
FORMATS = ("webm", "mp4")      # (mp4 is asked for by some people: it answers that it is not available)


def runtime_dir():
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "osyr", "screenrec")


def state_file():
    return os.path.join(runtime_dir(), "state.json")


def videos_dir():
    return os.environ.get("OSYR_VIDEOS") or os.path.join(os.path.expanduser("~"), "Videos")


def wayland_env():
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("WAYLAND_DISPLAY", "wayland-1")   # from a tty or the serial console
    return env


def pretty(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home + "/") else path


def need_total():
    """The free space a recording needs to start: twice the floor it stops at."""
    return 2 * MIN_FREE


def human_mb(n):
    return f"{n / 1048576:.1f} MB" if n < 1 << 30 else f"{n / (1 << 30):.2f} GB"


def clock(seconds):
    s = int(seconds)
    return f"{s // 60:02d}:{s % 60:02d}"


# --- the state of the recording ---------------------------------------------------------------------

def read_state():
    try:
        with open(state_file()) as f:
            s = json.load(f)
        return s if isinstance(s, dict) else None
    except (OSError, ValueError):
        return None


def write_state(s):
    os.makedirs(runtime_dir(), mode=0o700, exist_ok=True)
    tmp = state_file() + f".{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(s, f)
    os.replace(tmp, state_file())


def heartbeat_file():
    return os.path.join(runtime_dir(), "heartbeat")


def heartbeat_age():
    """Seconds since osyr-recbar last wrote that the band is on screen (a huge number if it never did)."""
    try:
        with open(heartbeat_file()) as f:
            return time.time() - float(f.read())
    except (OSError, ValueError):
        return 1e9


def beat():
    try:
        with open(heartbeat_file() + ".tmp", "w") as f:
            f.write(str(time.time()))
        os.replace(heartbeat_file() + ".tmp", heartbeat_file())
    except OSError:
        pass


def recorder_alive(pid):
    try:
        with open(f"/proc/{int(pid)}/cmdline", "rb") as f:
            argv = f.read().split(b"\0")
    except (OSError, ValueError, TypeError):
        return False
    return any(os.path.basename(a) == b"wf-recorder" for a in argv[:3])


def pid_alive(pid):
    """Is that process the recording's program (and not a number the system gave to something else)?"""
    try:
        with open(f"/proc/{int(pid)}/cmdline", "rb") as f:
            argv = f.read().split(b"\0")
    except (OSError, ValueError, TypeError):
        return False
    return any(a.endswith(b"osyr-screenrec") for a in argv[:3])


def active():
    """The state of the recording that is running now, or None. A recording whose program died is ended here:
    its recorder is stopped (the band stays until it is gone), the sound modules are unloaded and what was
    recorded is kept."""
    s = read_state()
    if not s or s.get("phase") not in ("starting", "recording", "finishing"):
        return None
    if pid_alive(s.get("pid")) or (s.get("phase") == "starting" and time.time() - s.get("started", 0) < 5):
        return s
    recover(s)
    return None


def unload(modules):
    for m in reversed(modules or []):
        try:
            pactl("unload-module", str(m))
        except (RuntimeError, OSError, subprocess.TimeoutExpired):
            pass


def visible(raw):
    return raw.replace("/.osyr-screen-", "/osyr-screen-")


def recover(s):
    """The program that records is gone: stop what it left running and keep what was recorded. Done once: the band's
    program and a command may find it at the same moment (a lock, and the state is read again inside it)."""
    import fcntl
    os.makedirs(runtime_dir(), mode=0o700, exist_ok=True)
    with open(os.path.join(runtime_dir(), "recover.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = read_state()
        if now and now.get("phase") in ("starting", "recording", "finishing") and now.get("pid") == s.get("pid"):
            _recover(now)


def _recover(s):
    child = s.get("child")
    if recorder_alive(child):
        for sig, wait in ((signal.SIGINT, 10), (signal.SIGKILL, 2)):
            try:
                os.killpg(int(child), sig)
            except OSError:
                pass
            for _ in range(int(wait * 10)):
                if not recorder_alive(child):
                    break
                time.sleep(0.1)
            if not recorder_alive(child):
                break
    unload(s.get("modules"))
    saved, size = None, 0
    raw = s.get("raw") or ""
    try:
        if os.path.getsize(raw) > 0:
            saved = visible(raw)
            os.replace(raw, saved)
            size = os.path.getsize(saved)
    except OSError:
        pass
    seconds = max(0, time.time() - s.get("started", time.time()))
    s.update(phase="done" if saved else "failed", reason="crashed", saved=saved, bytes=size, seconds=seconds,
             error=None if saved else "the program that records stopped")
    write_state(s)
    bar(False)
    trace.record("screen record", "ok" if saved else "fail", "OK" if saved else "SCREEN_CRASHED", seconds,
                 f"{round(size / 1048576)} MB crashed")


def leftovers(out):
    """Recordings an earlier run left as hidden .mkv files (nothing is recording now): made visible. Their count."""
    n = 0
    try:
        names = os.listdir(out)
    except OSError:
        return 0
    for name in names:
        if name.startswith(".osyr-screen-") and name.endswith(".mkv"):
            try:
                os.replace(os.path.join(out, name), os.path.join(out, name[1:]))
                n += 1
            except OSError:
                pass
    return n


def grown(s):
    try:
        return os.path.getsize(s["raw"])
    except (OSError, KeyError):
        return 0


# --- the red band -------------------------------------------------------------------------------------

def bar(show, overlay=False):
    """Shows or hides the red bar. True if sway did it. overlay: drawn above every window, a fullscreen one too
    (a call's camera or share: osyr-recbar); else docked (a fullscreen window covers it)."""
    try:
        p = subprocess.run(["swaymsg", "bar", BAR, "mode", ("overlay" if overlay else "dock") if show else "invisible"],
                           capture_output=True, timeout=5, env=wayland_env())
    except (OSError, subprocess.TimeoutExpired):
        return False
    return p.returncode == 0


def bar_text():
    """What the red band says (osyr-recbar prints it every second): empty when nothing is recording."""
    s = active()
    if not s:
        return ""
    if s.get("phase") == "starting":
        return "● REC starting...  Super+Alt+R to stop"
    if s.get("phase") == "finishing":
        return "● REC saving the video..."
    left = max(0, s["limit"] - (time.time() - s["started"]))
    what = "+".join(x for x, on in (("screen", True), ("sound", s.get("sound")), ("mic", s.get("mic"))) if on)
    return f"● REC {what} {clock(time.time() - s['started'])}  (stops in {clock(left)})  Super+Alt+R to stop"


# --- what the computer can do -------------------------------------------------------------------------

def cpu():
    """(threads, has avx2) of this computer."""
    flags = ""
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("flags"):
                    flags = line
                    break
    except OSError:
        pass
    return os.cpu_count() or 1, " avx2" in flags


def pick_fps(threads, avx2):
    if threads <= 2 or not avx2:
        return 10
    if threads <= 4:
        return 15
    return 24 if threads <= 8 else 30


def recorder_args(spec):
    """The wf-recorder command of a recording (a list; nothing from outside goes through a shell)."""
    threads = max(1, spec["threads"] // 2)
    c = [RECORDER, "-f", spec["raw"], "-m", "matroska", "-r", str(spec["fps"])]
    c += ["-c", "libvpx", "-p", "deadline=realtime", "-p", "cpu-used=8", "-p", f"threads={threads}",
          "-p", "b=" + ("1000000" if spec["small"] else "2000000")]
    if spec["small"]:
        c += ["-F", "scale='min(1280,iw)':-2"]
    if spec.get("source"):
        c += [f"--audio={spec['source']}", "-C", "libopus"]
    if spec.get("output"):
        c += ["-o", spec["output"]]
    if spec.get("geometry"):
        c += ["-g", spec["geometry"]]
    return c


# --- the screen to record -------------------------------------------------------------------------------

def sway_json(*what):
    p = subprocess.run(["swaymsg", "-t", *what, "-r"], capture_output=True, text=True, timeout=5, env=wayland_env())
    return json.loads(p.stdout)


def focused_window(node):
    """The rectangle of the window that has the focus ('x,y WxH'), or None."""
    if node.get("focused") and node.get("type") in ("con", "floating_con") and not node.get("nodes"):
        r = node.get("rect") or {}
        if r.get("width", 0) > 0 and r.get("height", 0) > 0:
            return f"{r['x']},{r['y']} {r['width']}x{r['height']}"
    for child in (node.get("nodes") or []) + (node.get("floating_nodes") or []):
        found = focused_window(child)
        if found:
            return found
    return None


GEOMETRY = re.compile(r"-?\d+,-?\d+ \d+x\d+")
OUTPUT = re.compile(r"[A-Za-z0-9._:-]{1,40}")


def aim(args):
    """(output name or None, geometry or None, failure or None) for --output, --area or --window."""
    if args.output:
        if not OUTPUT.fullmatch(args.output):
            return None, None, fail("SCREEN_BAD_OUTPUT", "Run: osyr ui display list", {"output": args.output[:40]})
        try:
            names = [o["name"] for o in sway_json("get_outputs") if o.get("active")]
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
            names = None
        if names is not None and args.output not in names:
            return None, None, fail("SCREEN_BAD_OUTPUT", "Run: osyr ui display list", {"output": args.output})
        return args.output, None, None
    if args.window:
        try:
            geo = focused_window(sway_json("get_tree"))
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
            geo = None
        if not geo:
            return None, None, fail("SCREEN_NO_WINDOW", "Click the window to record so it has the focus, then try again.")
        return None, geo, None
    if args.area:
        if not shutil.which("slurp"):
            return None, None, fail("SCREEN_NO_SLURP", "Record the whole screen or a window instead.")
        try:
            p = subprocess.run(["slurp"], capture_output=True, text=True, timeout=60, env=wayland_env())
        except (OSError, subprocess.TimeoutExpired):
            return None, None, fail("SCREEN_AREA_CANCELLED", "No area was chosen. Ask the user again if they want one.")
        geo = p.stdout.strip()
        if p.returncode != 0 or not GEOMETRY.fullmatch(geo):
            return None, None, fail("SCREEN_AREA_CANCELLED", "No area was chosen. Ask the user again if they want one.")
        return None, geo, None
    # With more than one screen on, the recorder asks which one on its terminal and gives up (28 Dec 2026, a laptop
    # with a monitor: "Failed to select output"): the screen with the focus is recorded, the first one when none has it.
    try:
        on = [o for o in sway_json("get_outputs") if o.get("active")]
    except (OSError, ValueError, KeyError, AttributeError, subprocess.TimeoutExpired):
        on = []
    if len(on) > 1:
        name = next((o["name"] for o in on if o.get("focused")), on[0]["name"])
        if OUTPUT.fullmatch(name):
            return name, None, None
    return None, None, None


# --- the commands ---------------------------------------------------------------------------------------

def start(args):
    if not shutil.which(RECORDER):
        return fail("SCREEN_NO_RECORDER", "This computer cannot record the screen (wf-recorder is missing).")
    if not os.environ.get("WAYLAND_DISPLAY") and not os.path.exists(f"/run/user/{os.getuid()}/wayland-1"):
        return fail("SCREEN_NO_DESKTOP", "The desktop is not running: there is no screen to record.")
    from .passwords import onscreen
    if onscreen.reason() == "video":     # (VIDEO-CALLS-PLAN 7.3: other people's faces and what they share are not recorded)
        return fail("SCREEN_CALL_VIDEO", "The screen is not recorded while a call shows video or shares a screen. "
                    "Tell the user; record after the video or the share is off.",
                    text="Not recording: a call shows video or shares a screen.")
    if active():
        return fail("SCREEN_ALREADY_RECORDING", "Stop it first: osyr screen record stop", {"path": pretty(read_state().get("final", ""))})
    minutes = args.max if args.max is not None else DEFAULT_MINUTES
    if not 1 <= minutes <= MAX_MINUTES:
        return fail("USAGE", f"The limit is 1 to {MAX_MINUTES} minutes.", {"max": minutes})
    out = videos_dir()
    try:
        os.makedirs(out, exist_ok=True)
        free = shutil.disk_usage(out).free
    except OSError as e:
        return fail("SCREEN_NO_FOLDER", "The Videos folder cannot be used.", {"error": str(e)[:100]})
    recovered = leftovers(out)
    if free < 2 * MIN_FREE:
        # (12 Dec 2026: "2.00 GB free, 2 GB needed" read as a contradiction: the free space was a few MB under
        # 2 GB. All three numbers are in whole MB, the missing one rounded up, so they always add up.)
        need_mb, free_mb = need_total() >> 20, free >> 20
        missing_mb = max(1, need_mb - free_mb)
        left = f"{free_mb} MB free, {need_mb} MB needed: {missing_mb} MB more must be freed"
        return fail("SCREEN_DISK_LOW", f"Not enough free space to record ({left}). Tell the user to delete files "
                    "they do not need, then record again.", {"free_mb": free_mb, "needed_mb": need_mb,
                                                            "missing_mb": missing_mb},
                    text=f"Not enough free space to record: {left}.")
    if args.format == "mp4":
        return fail("SCREEN_NO_MP4", "mp4 is not available on OSYR (no H.264 encoder); the video is saved as .webm. "
                    "Run the command without --format.", {"format": "mp4"})
    fmt, note = "webm", None
    output, geometry, failure = aim(args)
    if failure:
        return failure
    threads, avx2 = cpu()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    spec = {"format": fmt, "fps": args.fps or pick_fps(threads, avx2), "threads": threads,
            "small": threads <= 4 or not avx2, "limit": minutes * 60, "sound": bool(args.sound), "mic": bool(args.mic),
            "output": output, "geometry": geometry, "min_free": MIN_FREE,
            "raw": os.path.join(out, f".osyr-screen-{stamp}.mkv"), "final": os.path.join(out, f"osyr-screen-{stamp}.{fmt}")}
    # The red band first: with no band, nothing is recorded
    if not bar(True):
        return fail("SCREEN_NO_INDICATOR", "The red mark that shows a recording could not be shown, so nothing was recorded. "
                    "Is the desktop running?")
    try:
        os.makedirs(runtime_dir(), mode=0o700, exist_ok=True)
        log = open(os.path.join(runtime_dir(), "run.log"), "wb")
        proc = subprocess.Popen([PROGRAM, json.dumps(spec)],
                                stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, env=wayland_env())
    except OSError as e:
        bar(False)
        return fail("SCREEN_START_FAILED", "The recording could not start.", {"error": str(e)[:100]})
    s = dict(spec, phase="starting", started=time.time(), pid=proc.pid)
    write_state(s)       # (the program writes its own, with the same pid; there is never a state with no program)
    deadline = time.time() + 12
    while time.time() < deadline:
        time.sleep(0.2)
        s = read_state() or s
        if s.get("phase") == "recording":
            break
        if s.get("phase") in ("failed", "done") or proc.poll() is not None:
            bar(False)
            return fail("SCREEN_START_FAILED", "The recording could not start.",
                        {"error": str(s.get("error") or "the recorder stopped at once")[:200]})
    else:
        stop_program(proc.pid)
        bar(False)
        return fail("SCREEN_START_FAILED", "The recording did not start in time.")
    what = ("the " + ("area" if args.area else "window" if args.window else f"screen {output}" if output else "whole screen")
            + (", with the system sound" if args.sound else "") + (" and the microphone" if args.mic and args.sound else
                                                                    ", with the microphone" if args.mic else ""))
    text = (f"Recording {what}: {clock(spec['limit'])} at most, {spec['fps']} frames a second, .{fmt}. "
            f"Stop it with Super+Alt+R or: osyr screen record stop")
    return Result(True, "OK", {"recording": True, "format": fmt, "fps": spec["fps"], "max_minutes": minutes,
                               "sound": spec["sound"], "mic": spec["mic"], "folder": pretty(out), "note": note,
                               "recovered": recovered},
                  "Say that a red mark is on the screen while it records and how to stop it."
                  + (f" {recovered} earlier recording(s) that was cut short are now in the folder as .mkv." if recovered else ""),
                  text=text)


def stop_program(pid):
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass


def stop(args):
    s = active()
    if not s:
        last = read_state() or {}
        if last.get("phase") == "done" and last.get("reason") == "crashed" and last.get("saved"):
            return finished(last)
        return fail("SCREEN_NOT_RECORDING", "Nothing is being recorded.", text="Nothing is being recorded.")
    stop_program(s["pid"])
    t0, cur = time.time(), s
    while time.time() - t0 < 180:
        time.sleep(0.3)
        cur = read_state() or {}
        if cur.get("phase") in ("done", "failed") or not pid_alive(s["pid"]):
            return finished(read_state() or s)
        if time.time() - t0 > 60 and cur.get("phase") != "finishing":
            break
    return Result(True, "SCREEN_STILL_SAVING", {"saving": True}, "Tell the user it is still saving the video and will say when it is done.",
                  text="Still saving the video; a notice says when it is done.")


def finished(s):
    if s.get("phase") == "failed" or not s.get("saved"):
        return fail("SCREEN_FAILED", "The recording did not work.", {"error": str(s.get("error") or "no file was written")[:200]})
    shown = pretty(s["saved"])
    note = s.get("note")
    return Result(True, "OK", {"path": shown, "seconds": round(s.get("seconds", 0)), "bytes": s.get("bytes", 0),
                               "reason": s.get("reason"), "note": note},
                  "Tell the user where the video is." + (f" {note}" if note else ""),
                  text=f"Saved {shown} ({clock(s.get('seconds', 0))}, {human_mb(s.get('bytes', 0))})." + (f" {note}" if note else ""))


def status(args):
    s = active()
    if s:
        elapsed = time.time() - s["started"]
        if s.get("phase") == "finishing":
            return Result(True, "OK", {"recording": False, "saving": True}, text="Saving the video.")
        return Result(True, "OK", {"recording": True, "seconds": round(elapsed), "bytes": grown(s), "format": s["format"],
                                   "sound": s["sound"], "mic": s["mic"], "max_minutes": s["limit"] // 60},
                      text=f"Recording for {clock(elapsed)} ({human_mb(grown(s))} so far), stops by itself in "
                           f"{clock(max(0, s['limit'] - elapsed))}.")
    last = read_state()
    if last and last.get("saved"):
        return Result(True, "OK", {"recording": False, "last": pretty(last["saved"]), "last_reason": last.get("reason")},
                      text=f"Not recording. The last video: {pretty(last['saved'])}")
    return Result(True, "OK", {"recording": False}, text="Not recording.")


def positive(text):
    try:
        v = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text}")
    if v < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return v


def register(sub):
    p = sub.add_parser("screen", help="the screens (list, on, off, move), screen recording, and the layout OSYR remembers")
    s = p.add_subparsers(dest="action", required=True)
    from . import screenlayout, screencmd
    screenlayout.register(s)
    screencmd.register(s)
    r = s.add_parser("record", help="record the screen to a video in Videos (osyr screen record start [--max MINUTES])")
    rs = r.add_subparsers(dest="op", required=True)
    st = rs.add_parser("start", help="start recording (a red mark shows on screen until it stops)")
    what = st.add_mutually_exclusive_group()
    what.add_argument("--area", action="store_true", help="choose a part of the screen with the mouse")
    what.add_argument("--window", action="store_true", help="the window that has the focus")
    what.add_argument("--output", metavar="NAME", help="one screen (osyr ui display list)")
    st.add_argument("--sound", action="store_true", help="record the sound the computer plays")
    st.add_argument("--mic", action="store_true", help="record the microphone (the assistant asks every time)")
    st.add_argument("--max", type=positive, metavar="MINUTES", help=f"stop after this many minutes (e.g. --max 10; default {DEFAULT_MINUTES}, at most {MAX_MINUTES})")
    st.add_argument("--format", choices=FORMATS, default="webm", help="webm (mp4 is not available)")
    st.add_argument("--fps", type=positive, help=argparse.SUPPRESS)
    st.set_defaults(func=start)
    rs.add_parser("stop", help="stop and save the video").set_defaults(func=stop)
    rs.add_parser("status", help="is it recording, for how long").set_defaults(func=status)


# --- the program that records (/usr/lib/osyr/osyr-screenrec) --------------------------------------------

def pactl(*a):
    p = subprocess.run(["pactl", *a], capture_output=True, text=True, timeout=10)
    if p.returncode != 0:
        raise RuntimeError(f"pactl {a[0]} failed")
    return p.stdout.strip()


def leftover_modules():
    """Ids of the mixing sink's modules an earlier recording left loaded (the program was killed)."""
    try:
        out = pactl("list", "short", "modules")
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        return []
    return [w[0] for w in (line.split("\t") for line in out.splitlines()) if len(w) >= 3 and MIX in w[2]]


def audio_source(spec, modules, saved):
    """The pulse source to record: the system sound is the default sink's monitor, the microphone the default
    source; both together go through a mixing sink (its modules are unloaded when the recording ends; their ids
    go to the state at once, so that a killed program does not leave them).
    The mixing sink has the lowest priority.session (-1): WirePlumber picks the default output by that number
    (scripts/default-nodes/find-best-default-node.lua), so any real output wins; it could be the default only if
    the computer had no other output at all."""
    if not (spec["sound"] or spec["mic"]):
        return None
    sink = pactl("get-default-sink") + ".monitor" if spec["sound"] else None
    mic = pactl("get-default-source") if spec["mic"] else None
    if not (sink and mic):
        return sink or mic
    unload(leftover_modules())
    for args in (["module-null-sink", f"sink_name={MIX}",
                  f'sink_properties="device.description={MIX} priority.session=-1"'],
                 ["module-loopback", f"source={sink}", f"sink={MIX}", "latency_msec=60"],
                 ["module-loopback", f"source={mic}", f"sink={MIX}", "latency_msec=60"]):
        modules.append(pactl("load-module", *args))
        saved(modules)
    return MIX + ".monitor"


def remux(spec):
    """.mkv to .webm without encoding again. True if the final file is there; a failed copy leaves no file."""
    c = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", spec["raw"], "-c", "copy"]
    try:
        p = subprocess.run(c + [spec["final"]], capture_output=True, timeout=600)
        ok = p.returncode == 0 and os.path.getsize(spec["final"]) > 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    if not ok:
        try:
            os.unlink(spec["final"])
        except OSError:
            pass
    return ok


def die_with_parent():
    """For the recorder: if the program that watches it is killed, it is told to finish (SIGINT) by the kernel."""
    try:
        import ctypes
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGINT)    # PR_SET_PDEATHSIG
    except Exception:
        pass


def run(argv):
    """The recording's own program: starts wf-recorder and watches it (the limit, the disk, the recorder dying,
    the red band) until it is told to stop; then saves the video, hides the red band and tells the person."""
    spec = json.loads(argv[0])
    stopping = []
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: stopping.append("stopped"))
    spec["pid"] = os.getpid()
    t0 = time.time()
    s = dict(spec, phase="starting", started=t0, child=None, modules=[])
    write_state(s)
    modules, child, error, kind, reason = [], None, None, None, "stopped"

    def keep(**kw):
        s.update(kw)
        write_state(s)

    try:
        # The red band has to be on screen (osyr-recbar says so every second) before anything is recorded
        waited = time.time()
        while heartbeat_age() > STALE and not stopping and time.time() - waited < 8:
            time.sleep(0.2)
        if not stopping and heartbeat_age() > STALE:
            error, kind = "the red mark is not on screen", "NO_BAND"
        elif not stopping:
            spec["source"] = audio_source(spec, modules, lambda m: keep(modules=list(m)))
        if error is None and not stopping:
            log = open(os.path.join(runtime_dir(), "recorder.log"), "wb")
            child = subprocess.Popen(recorder_args(spec), stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                     env=wayland_env(), start_new_session=True, preexec_fn=die_with_parent)
            keep(child=child.pid)
            for _ in range(8):
                time.sleep(0.25)
                if child.poll() is not None:
                    break
            if child.poll() is not None:
                error, kind = tail(os.path.join(runtime_dir(), "recorder.log")) or "the recorder stopped at once", "RECORDER_FAILED"
            else:
                t0 = time.time()
                keep(phase="recording", started=t0)
                last_disk = 0
                while True:
                    time.sleep(0.4)
                    if stopping:
                        break
                    if child.poll() is not None:
                        reason = "recorder_ended"
                        break
                    if time.time() - t0 >= spec["limit"]:
                        reason = "limit"
                        break
                    age = heartbeat_age()
                    if age > STALE:          # a sway reload takes a second: ask for the band again, and stop if it stays away
                        bar(True)
                        if age > GRACE:
                            reason = "no_band"
                            break
                    if time.time() - last_disk >= 2:
                        last_disk = time.time()
                        try:
                            if shutil.disk_usage(os.path.dirname(spec["raw"])).free < spec["min_free"]:
                                reason = "disk"
                                break
                        except OSError:
                            reason = "disk"
                            break
        elif error is None:
            error, kind = "stopped before it began", "STOPPED"
    except Exception as e:
        error, kind = f"{type(e).__name__}: {e}"[:200], type(e).__name__
    seconds = time.time() - t0
    keep(phase="finishing", reason=reason)
    if child is not None and child.poll() is None:
        try:
            os.killpg(child.pid, signal.SIGINT)     # it finishes the file when it is asked to
        except OSError:
            pass
        try:
            child.wait(timeout=20)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except OSError:
                pass
            child.wait()
    unload(modules)
    saved, size, note = None, 0, None
    if error is None and os.path.exists(spec["raw"]) and os.path.getsize(spec["raw"]) > 0:
        try:
            room = shutil.disk_usage(os.path.dirname(spec["raw"])).free - os.path.getsize(spec["raw"])
        except OSError:
            room = 0
        if room > REMUX_MARGIN and remux(spec):
            saved = spec["final"]
            os.unlink(spec["raw"])
        else:                                       # keep what was recorded, as it is
            note = ("There was not enough free space to convert it, so it is kept as .mkv (plays in most players)."
                    if room <= REMUX_MARGIN else "It could not be converted to .webm, so it is kept as .mkv (plays in most players).")
            saved = visible(spec["raw"])
            os.replace(spec["raw"], saved)
        size = os.path.getsize(saved)
    elif error is None:
        error, kind = "no video was written", "NO_VIDEO"
    final = dict(s, phase="done" if saved else "failed", reason=reason, error=error, saved=saved, bytes=size, seconds=seconds, note=note)
    write_state(final)
    bar(False)
    trace.record("screen record", "ok" if saved else "fail", "OK" if saved else "SCREEN_" + re.sub(r"[^A-Z0-9]+", "_", (kind or "FAILED").upper())[:30],
                 seconds, f"{round(size / 1048576)} MB {reason}" + (f" {kind}" if kind and re.fullmatch(r"[A-Za-z_]\w{0,40}", kind) else ""))
    notice(final)
    return 0 if saved else 1


def diag_text():
    """What the problem report gets of a recording (osyr-diag): the phase, the reason, sizes in MB and the last lines of
    the recorder's own messages, with every path, quoted text and the folder's names taken out."""
    s = read_state() or {}
    out = [f"phase={s.get('phase')} reason={s.get('reason')} format={s.get('format')} fps={s.get('fps')} "
           f"sound={s.get('sound')} mic={s.get('mic')} seconds={round(s.get('seconds') or 0)} "
           f"mb={round((s.get('bytes') or 0) / 1048576)} note={'yes' if s.get('note') else 'no'}", "-- recorder.log (last lines)"]
    try:
        with open(os.path.join(runtime_dir(), "recorder.log"), "rb") as f:
            lines = f.read()[-2000:].decode(errors="replace").splitlines()[-8:]
    except OSError:
        lines = []
    for line in lines:
        line = re.sub(r"[\w.~-]*/[^\s:;,'\"]*", "<path>", line)
        line = re.sub(r"\"[^\"]*\"|'[^']*'", "'?'", line)
        out.append(line[:200])
    return "\n".join(out)


def tail(path):
    try:
        with open(path, "rb") as f:
            return f.read()[-200:].decode(errors="replace").strip().splitlines()[-1][:200]
    except (OSError, IndexError):
        return ""


def notice(s):
    from . import notify
    why = {"limit": "The time limit was reached. ", "disk": "The disk is almost full. ",
           "recorder_ended": "The recorder stopped. "}.get(s.get("reason"), "")
    try:
        if s.get("saved"):
            notify.send("Recording saved", f"{why}{pretty(s['saved'])} ({clock(s['seconds'])}, {human_mb(s['bytes'])})")
        else:
            notify.send("Recording failed", f"{why}Nothing was saved. /report sends the details.", "critical")
    except Exception:
        pass
