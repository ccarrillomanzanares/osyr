"""ptt — what push to talk (Super+Space, Super+Ctrl+Space dictation, the chat's /voice) needs
around voice.py (report of 8 Dec 2026 from a 2014 laptop, AMD A8-7410, 4 cores):

- each press's timing, for tools.log: from the key to the recorder running (python's start-up
  included), to the first audio written, and the time held against the audio kept (press_*);
- one transcription at a time: a press made while the one before is still being understood is
  recorded, then waits its turn (queue). Two whisper-cli at 4 threads each on 4 cores took 31 s and
  20 s for 2 s of speech that alone takes 5 s;
- whisper kept loaded: a whisper-server started when the key goes down (the model loads while the
  person speaks) and ended after IDLE_S without use (serve, run as `osyr-voice serve`); conversation
  mode's own server is used when it is running. All cores but one, at nice 10: the desktop and the
  sound server (no realtime priority on that laptop) keep a core.
"""
import contextlib
import ctypes
import fcntl
import glob
import json
import os
import re
import signal
import subprocess
import sys
import time

from . import voice

IDLE_S = 300        # seconds the loaded model stays after the last press
NICE = 10
LOAD_WAIT = 60      # seconds a transcription waits for a server that is still loading its model
FIRST_WAIT = 1.5    # seconds the key press waits for the recorder's first audio (to trace it)
LOST_S = 120        # a recording this old when the key goes down again: its release was lost
SERVER = "/opt/whisper/bin/whisper-server"
VOICE_BIN = os.environ.get("OSYR_VOICE_BIN", "/usr/bin/osyr-voice")
WAV_HEADER = 44

LAST = {}           # this process's last press: what stop() measured, then how it was understood


def threads():
    """All the cores but one (at least one, at most 4, as conversation mode's server)."""
    return max(1, min(4, (os.cpu_count() or 1) - 1))


def lower_priority():
    """preexec_fn for whisper: nice 10, and SIGKILL if the process that started it goes away."""
    try:
        os.nice(NICE)
    except OSError:
        pass
    try:
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
    except (OSError, AttributeError):
        pass


def folder():
    d = os.path.join(voice.runtime_dir(), "osyr")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def sock_path():
    return os.path.join(folder(), "ptt-whisper.sock")


def _file(name):
    return os.path.join(folder(), name)


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def _touch(path):
    try:
        with open(path, "a"):
            pass
        os.utime(path)
    except OSError:
        pass


# --- One press's timing ---------------------------------------------------------------------

def process_age():
    """Seconds since this process started (python's own start-up included), or None."""
    try:
        with open("/proc/self/stat") as f:
            start = int(f.read().rsplit(")", 1)[1].split()[19])
        with open("/proc/uptime") as f:
            up = float(f.read().split()[0])
        return round(max(0.0, up - start / os.sysconf("SC_CLK_TCK")), 2)
    except (OSError, ValueError, IndexError):
        return None


def press_path():
    return os.path.join(voice.runtime_dir(), "osyr-voice.press")


def press_began(pid, from_key=True):
    """Right after the recorder started: when (its pid file's time, written as it was started), and how
    long that was after the key (this process's age then: python's start-up and the imports included)."""
    now = time.time()
    try:
        t0 = min(now, os.path.getmtime(voice.paths()["pid"]))
    except OSError:
        t0 = now
    age = process_age()
    spawn = round(max(0.0, age - (now - t0)), 2) if age is not None and from_key else None
    info = {"t0": t0, "spawn_s": spawn, "pid": pid}
    try:
        with open(press_path(), "w") as f:
            json.dump(info, f)
    except OSError:
        pass
    return info


def press_info():
    try:
        with open(press_path()) as f:
            info = json.load(f)
        return info if isinstance(info, dict) else {}
    except (OSError, ValueError):
        return {}


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def first_audio(wav, pid, t0, limit=FIRST_WAIT):
    """Waits (up to `limit` after t0, when the recorder started) for its first audio on disk and notes how
    long it took; None if none came (a recorder slow to start, or one that died)."""
    while time.time() - t0 < limit:
        try:
            if os.path.getsize(wav) > WAV_HEADER:
                took = round(time.time() - t0, 2)
                info = press_info()
                if info.get("pid") == pid:  # (not after its release: the file is gone by then)
                    info["first_s"] = took
                    with open(press_path() + ".tmp", "w") as f:
                        json.dump(info, f)
                    os.replace(press_path() + ".tmp", press_path())
                return took
        except OSError:
            pass
        if not _alive(pid):
            return None
        time.sleep(0.02)
    return None


def press_ended(wav, released, stop_s, release_s=None):
    """At the release: the time held (from the recorder's start to the stop asked at `released`) against
    the audio kept. Fills LAST."""
    info = press_info()
    _unlink(press_path())
    LAST.clear()
    t0 = info.get("t0")
    LAST.update(audio_s=round(voice.seconds(wav), 1), stop_s=round(stop_s, 2), release_s=release_s,
                held_s=round(released - t0, 1) if isinstance(t0, (int, float)) else None,
                first_s=info.get("first_s"), spawn_s=info.get("spawn_s"))
    return LAST


def lost_recording():
    """True when the recording running started more than LOST_S ago: its key release never came."""
    t0 = press_info().get("t0")
    return isinstance(t0, (int, float)) and time.time() - t0 > LOST_S


def summary():
    """The press for tools.log: numbers and fixed words, never the words heard."""
    parts = []
    for key, label in (("held_s", "held"), ("audio_s", "audio"), ("first_s", "first audio"),
                       ("spawn_s", "key to recorder"), ("release_s", "release to stop"), ("queued_s", "queued"),
                       ("text_s", "to text")):
        v = LAST.get(key)
        if isinstance(v, (int, float)):
            parts.append(f"{label} {v:.1f} s" if key != "first_s" else f"{label} {v:.2f} s")
    if LAST.get("whisper"):
        parts.append(f"whisper {LAST['whisper']}")
    if LAST.get("lang"):
        parts.append(f"lang {LAST['lang']}")
    return ", ".join(parts)


def taken_wav(pid=None):
    return os.path.join(voice.runtime_dir(), f"osyr-voice-{pid or os.getpid()}.wav")


def start(from_key=True):
    """voice.start() for a key press or /voice. One recording at a time: False if one is running (unless
    its release was lost: older than LOST_S, then it is dropped and LAST["lost"] says so). The recorder
    writes a new file, never the one a press before is still being understood from. Then it notes the
    press's timing, has whisper load while the person speaks, and waits for the first audio."""
    LAST.clear()
    if voice.recording():
        if not lost_recording():
            return False
        discard(voice.stop() or voice.paths()["wav"], force=True)
        LAST["lost"] = True
    for old in glob.glob(os.path.join(voice.runtime_dir(), "osyr-voice-*.wav")):
        pid = os.path.basename(old)[11:-4]
        if not (pid.isdigit() and _alive(int(pid))):
            _unlink(old)  # (left by a press whose process ended before it could remove it)
    _unlink(voice.paths()["wav"])
    if not voice.start():
        return False
    pid = voice.recording()
    if not pid:
        return True
    info = press_began(pid, from_key)
    LAST["whisper"] = ensure_server()
    LAST["first_s"] = first_audio(voice.paths()["wav"], pid, info["t0"])
    return True


def stop(from_key=True):
    """voice.stop(), its WAV moved to this process's own name (a new press records a new file), and the
    press's timing in LAST (from_key: this process was started by the key's release, and its age says how
    long that took). The WAV, or None (too short, or no recording)."""
    released, t0 = time.time(), time.monotonic()
    release_s = process_age() if from_key else None
    wav = voice.stop()
    if not wav:
        press_ended(voice.paths()["wav"], released, time.monotonic() - t0, release_s)
        return None
    taken = taken_wav()
    try:
        os.replace(wav, taken)
    except OSError:
        taken = wav
    press_ended(taken, released, time.monotonic() - t0, release_s)
    return taken


def discard(wav, force=False):
    """Removes a press's WAV once understood (only ours: never a file given to `osyr-voice transcribe`)."""
    if wav and (force or (os.path.dirname(wav) == voice.runtime_dir()
                          and re.fullmatch(r"osyr-voice-\d+\.wav", os.path.basename(wav)))):
        _unlink(wav)


# --- One transcription at a time ------------------------------------------------------------

@contextlib.contextmanager
def queue(on_wait=None):
    """Holds the transcription turn; a second one waits (on_wait() is called once when it has to)."""
    f = open(_file("ptt-transcribe.lock"), "a")
    t0 = time.monotonic()
    try:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if on_wait:
                try:
                    on_wait()
                except Exception:  # noqa: BLE001 (a notice never costs the text)
                    pass
            fcntl.flock(f, fcntl.LOCK_EX)
        LAST["queued_s"] = round(time.monotonic() - t0, 1)
        yield
    finally:
        f.close()


# --- whisper kept loaded ---------------------------------------------------------------------

def healthy(sock, timeout=1.0):
    if not os.path.exists(sock):
        return False
    try:
        from . import talk
        c = talk.UnixHTTP(sock, timeout)
        try:
            c.request("GET", "/health")
            r = c.getresponse()
            r.read()
            return r.status == 200
        finally:
            c.close()
    except Exception:  # noqa: BLE001 (not answering: not usable)
        return False


def talk_socket():
    """Conversation mode's whisper-server, when the chat has one running (the model already loaded)."""
    for sock in sorted(glob.glob(os.path.join(folder(), "whisper-*.sock"))):
        if healthy(sock, 0.5):
            return sock
    return None


def keeper_running():
    """Is `osyr-voice serve` running? (it holds a lock for as long as it lives)"""
    try:
        with open(_file("ptt-whisper.lock"), "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            return False
    except OSError:
        return False


def can_serve():
    return os.access(SERVER, os.X_OK) and bool(voice.chosen_model())


def ensure_server():
    """At the key press: whisper-server starts loading the model while the person speaks (or the one
    already loaded is kept IDLE_S longer). Returns "warm", "starting" or None (no server here)."""
    _touch(_file("ptt-whisper.used"))
    if not can_serve():
        return None
    if talk_socket():
        return "talk"  # (conversation mode's model is loaded: not a second one)
    if keeper_running():
        return "warm"
    try:
        # (through sh and '&': the keeper is nobody's child, never left a zombie in an open chat)
        subprocess.run(["sh", "-c", '"$@" </dev/null >/dev/null 2>&1 &', "sh",
                        sys.executable, "-I", VOICE_BIN, "serve"],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       start_new_session=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return "starting"


def server_socket(wait=LOAD_WAIT):
    """(socket, how) of a whisper-server to use: conversation mode's, else ours once its model is loaded
    (waiting up to `wait` while the keeper lives); (None, why) to fall back to whisper-cli."""
    sock = talk_socket()
    if sock:
        return sock, "talk"
    mine = sock_path()
    if healthy(mine):
        return mine, "warm"
    end = time.monotonic() + wait
    while keeper_running() and time.monotonic() < end:
        if healthy(mine):
            return mine, "loaded"
        time.sleep(0.1)
    return None, "cli"


def pcm_of(wav):
    """The samples of a WAV as pw-record writes it (16 kHz, 16 bits, mono); after its 'data' chunk
    to the end of the file (a recorder stopped hard leaves a wrong length in the header)."""
    with open(wav, "rb") as f:
        data = f.read()
    at = data.find(b"data", 12)
    pcm = data[at + 8:] if at >= 0 else data[WAV_HEADER:]
    return pcm[:len(pcm) - len(pcm) % 2]


def transcribe_with_server(sock, wav, language):
    """(text, language, how sure of it or None) from a running whisper-server (talk.Stt's request:
    the audio context cut to the clip, no temperature fallback, a looping text read again)."""
    from . import talk
    stt = talk.Stt(model=voice.chosen_model() or "-", threads=threads())
    stt.sock = sock
    text, lang = stt.transcribe(pcm_of(wav), language, timeout=300)
    _touch(_file("ptt-whisper.used"))
    return text, lang, stt.last_sure if language == "auto" else None


def serve():
    """`osyr-voice serve`: whisper-server with the model loaded, until IDLE_S without a press.
    One at a time (a lock). Traced in tools.log when it ends (`voice server`)."""
    from . import trace
    lock = open(_file("ptt-whisper.lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0
    model = voice.chosen_model()
    if not model or not os.access(SERVER, os.X_OK):
        return 0
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, lambda *_: sys.exit(0))
    sock = sock_path()
    _unlink(sock)
    errpath = _file("ptt-whisper.err")
    t0 = time.monotonic()
    loaded, why, proc = None, "idle", None
    argv = [SERVER, "-m", model, "-t", str(threads()), "--unix", sock, "-nt", "--suppress-nst", "-nlp", "-nfa"]
    try:
        with open(errpath, "w") as err:
            proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                                    preexec_fn=lower_priority, cwd=folder())
        _touch(_file("ptt-whisper.used"))
        while True:
            if proc.poll() is not None:
                why = f"exit {proc.returncode}"
                break
            if loaded is None:
                if healthy(sock):
                    loaded = round(time.monotonic() - t0, 1)
                elif time.monotonic() - t0 > LOAD_WAIT:
                    why = "no answer"
                    break
            try:
                idle = time.time() - os.path.getmtime(_file("ptt-whisper.used"))
            except OSError:
                idle = IDLE_S + 1
            if idle > IDLE_S:
                break
            time.sleep(0.2 if loaded is None else 2)
    except OSError as e:
        why = type(e).__name__
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
        _unlink(sock)
        tail = ""
        if why != "idle":
            try:
                tail = " ; " + open(errpath).read().strip().splitlines()[-1][-80:]
            except (OSError, IndexError):
                pass
        trace.record("voice server", "ok" if why in ("idle", "exit 0") else "fail",
                     "OK" if why in ("idle", "exit 0") else ("SERVER_NO_ANSWER" if why == "no answer" else "SERVER_DIED"),
                     round(time.monotonic() - t0, 1),
                     f"{os.path.basename(model)} loaded in {loaded} s, {threads()} threads, nice {NICE}, end {why}{tail}")
    return 0
