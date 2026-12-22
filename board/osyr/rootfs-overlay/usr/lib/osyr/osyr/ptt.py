"""ptt — what push to talk (Super+Space, Super+Ctrl+Space dictation, the chat's /voice) needs
around voice.py (report of 8 Dec 2026 from a 2014 laptop, AMD A8-7410, 4 cores):

- each press's timing, for tools.log: from the key to the recorder running (python's start-up
  included), to the first audio written, and the time held against the audio kept (press_*);
- one transcription at a time, in the order they were asked: a press made while the one before is
  still being understood is recorded, then waits its turn (queue). Two recognisers at 4 threads each on 4 cores took 31 s
  and 20 s for 2 s of speech that alone takes 5 s;
- the speech model kept loaded: its server (asr-server, llama.cpp with Cohere Transcribe 2.0 Nano, ~490 MB) started
  when the key goes down (the model loads while the person speaks) and ended after IDLE_S without use (serve, run as
  `osyr-voice serve`); conversation mode's own server is used when it is running (and stops ours when it starts its
  own). With no server to use, one is started for that reading alone (transcribe_own). All cores but one, at nice 4
  like conversation mode's: the sound server keeps a core, the local model does not starve it.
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
# The recogniser's niceness: talk.STT_NICE (not imported: osyr-voice starts pw-record before anything heavy loads).
# Under the sound server, never under the local model (osyr-llama runs at nice 5: at 10 the recogniser starved)
NICE = 4
STARTING_S = 10     # a keeper asked for this recently is still on its way: wait for it, not a server of our own
LOAD_WAIT = 60      # seconds a transcription waits for a server that is still loading its model
FIRST_WAIT = 1.5    # seconds the key press waits for the recorder's first audio (to trace it)
LOST_S = 120        # a recording this old when the key goes down again: its release was lost
SERVER = voice.ASR_SERVER
VOICE_BIN = os.environ.get("OSYR_VOICE_BIN", "/usr/bin/osyr-voice")
WAV_HEADER = 44

LAST = {}           # this process's last press: what stop() measured, then how it was understood


def threads():
    """All the cores but one (at least one, at most 4, as conversation mode's server)."""
    return max(1, min(4, (os.cpu_count() or 1) - 1))


def lower_priority():
    """preexec_fn for the recogniser: nice NICE, and SIGKILL if the process that started it goes away."""
    try:
        os.nice(NICE)
    except OSError:
        pass
    try:
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
    except (OSError, AttributeError):
        pass


def folder():
    """$XDG_RUNTIME_DIR/osyr (voice.private_dir): the recordings, the press marks and the speech server's socket are
    there, where a line the assistant runs cannot write (shellguard) and the box does not see."""
    return voice.private_dir()


def sock_path():
    return os.path.join(folder(), "ptt-asr.sock")


def _file(name):
    return os.path.join(folder(), name)


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def _mark(path):
    """A mark of the hidden folder, made now (voice.write_private: never through a link)."""
    try:
        voice.write_private(path, "")
        os.utime(path, follow_symlinks=False)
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
    return os.path.join(voice.runtime_dir(), "osyr", "voice.press")


def press_began(pid, from_key=True):
    """Right after the recorder started: when (its pid file's time, written as it was started), and how
    long that was after the key (this process's age then: python's start-up and the imports included)."""
    now = time.time()
    try:
        t0 = min(now, os.lstat(voice.paths()["pid"]).st_mtime)
    except OSError:
        t0 = now
    age = process_age()
    spawn = round(max(0.0, age - (now - t0)), 2) if age is not None and from_key else None
    info = {"t0": t0, "spawn_s": spawn, "pid": pid, "from_key": bool(from_key)}
    try:
        voice.write_private(press_path(), json.dumps(info))
    except OSError:
        pass
    return info


def press_info():
    try:
        info = json.loads(voice.read_private(press_path()))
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
            if voice.private_size(wav) > WAV_HEADER:
                took = round(time.time() - t0, 2)
                info = press_info()
                if info.get("pid") == pid:  # (not after its release: the file is gone by then)
                    info["first_s"] = took
                    voice.write_private(press_path(), json.dumps(info))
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
    """True when the recording running was started by the key more than LOST_S ago: its release never
    came. A recording of the chat's /voice runs until Enter, however long: never taken for lost."""
    info = press_info()
    t0 = info.get("t0")
    return info.get("from_key", True) is True and isinstance(t0, (int, float)) and time.time() - t0 > LOST_S


def released_path():
    return os.path.join(voice.runtime_dir(), "osyr", "voice.released")


def released_first():
    """A quick tap: the release's osyr-voice ran before the press's had started the recorder (it found
    nothing to stop and left this mark). True, and the mark removed, if that release came after this
    process started."""
    age = process_age()
    try:
        when = os.lstat(released_path()).st_mtime
    except OSError:
        return False
    if age is None or when < time.time() - age - 0.05:
        return False
    _unlink(released_path())
    return True


def summary():
    """The press for tools.log: numbers and fixed words, never the words heard."""
    parts = []
    for key, label in (("held_s", "held"), ("audio_s", "audio"), ("first_s", "first audio"),
                       ("spawn_s", "key to recorder"), ("release_s", "release to stop"), ("queued_s", "queued"),
                       ("text_s", "to text")):
        v = LAST.get(key)
        if isinstance(v, (int, float)):
            parts.append(f"{label} {v:.1f} s" if key != "first_s" else f"{label} {v:.2f} s")
    if LAST.get("stt"):
        parts.append(f"stt {LAST['stt']}")
    if LAST.get("lang"):
        parts.append(f"lang {LAST['lang']}")
    return ", ".join(parts)


def taken_wav(pid=None):
    return os.path.join(voice.runtime_dir(), "osyr", f"voice-{pid or os.getpid()}.wav")


def start(from_key=True):
    """voice.start() for a key press or /voice. One recording at a time: False if one is running (unless
    its release was lost: older than LOST_S, then it is dropped and LAST["lost"] says so). The recorder
    writes a new file, never the one a press before is still being understood from. Then it notes the
    press's timing, has the speech model load while the person speaks, and waits for the first audio."""
    LAST.clear()
    if voice.recording():
        if not lost_recording():
            return False
        discard(voice.stop() or voice.paths()["wav"], force=True)
        LAST["lost"] = True
    for old in glob.glob(os.path.join(voice.runtime_dir(), "osyr", "voice-*.wav")):
        pid = os.path.basename(old)[6:-4]
        if not (pid.isdigit() and _alive(int(pid))):
            _unlink(old)  # (left by a press whose process ended before it could remove it)
    _unlink(voice.paths()["wav"])
    if not voice.start():
        return False
    pid = voice.recording()
    if not pid:
        return True
    info = press_began(pid, from_key)
    if from_key and released_first():
        # (the key is already up: a recording started now would run until the next press)
        discard(voice.stop() or voice.paths()["wav"], force=True)
        _unlink(voice.paths()["wav"])
        _unlink(press_path())
        LAST["tap"] = True
        return False
    LAST["stt"] = ensure_server()
    LAST["first_s"] = first_audio(voice.paths()["wav"], pid, info["t0"])
    return True


def stop(from_key=True):
    """voice.stop(), its WAV moved to this process's own name (a new press records a new file), and the
    press's timing in LAST (from_key: this process was started by the key's release, and its age says how
    long that took). The WAV, or None (too short, or no recording)."""
    released, t0 = time.time(), time.monotonic()
    release_s = process_age() if from_key else None
    _touch(_file("ptt-asr.used"))  # (the loaded model is about to be needed: not ended idle now)
    if from_key and not voice.recording() and not os.path.exists(voice.paths()["pid"]):
        _mark(released_path())  # (a quick tap: the press's osyr-voice may not have started the recorder yet)
    wav = voice.stop()
    if not wav:
        press_ended(voice.paths()["wav"], released, time.monotonic() - t0, release_s)
        _unlink(voice.paths()["wav"])  # (too short: nothing is left in the runtime folder)
        return None
    taken = taken_wav()
    try:
        os.replace(wav, taken)
    except OSError:
        press_ended(wav, released, time.monotonic() - t0, release_s)
        discard(wav, force=True)
        return None
    press_ended(taken, released, time.monotonic() - t0, release_s)
    return taken


def discard(wav, force=False):
    """Removes a press's WAV once understood (only ours: never a file given to `osyr-voice transcribe`)."""
    if wav and (force or (os.path.dirname(wav) == os.path.join(voice.runtime_dir(), "osyr")
                          and re.fullmatch(r"voice-\d+\.wav", os.path.basename(wav)))):
        _unlink(wav)


# --- One transcription at a time ------------------------------------------------------------

def _waiting():
    """The tickets in the queue, oldest first, without those whose process has gone."""
    out = []
    for path in glob.glob(os.path.join(folder(), "ptt-queue-*")):
        parts = os.path.basename(path).split("-")
        if len(parts) != 4 or not (parts[2].isdigit() and parts[3].isdigit()):
            continue
        if not _alive(int(parts[3])):
            _unlink(path)  # (a process that ended while waiting: never blocks the others)
            continue
        out.append(((int(parts[2]), int(parts[3])), path))
    return [p for _, p in sorted(out)]


@contextlib.contextmanager
def queue(on_wait=None):
    """Holds the transcription turn; others wait, served in the order they came (a ticket each: flock
    alone wakes waiters in any order). on_wait() is called once when it has to wait. The lock (also what
    `serve` looks at: never ended idle while it is held) is taken by the ticket first in line."""
    ticket = _file(f"ptt-queue-{time.time_ns():020d}-{os.getpid()}")
    with open(ticket, "w"):
        pass
    f = open(_file("ptt-transcribe.lock"), "a")
    t0 = time.monotonic()
    told = False
    try:
        while True:
            line = _waiting()
            if line and line[0] == ticket:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    pass
            if not told:
                told = True
                if on_wait:
                    try:
                        on_wait()
                    except Exception:  # noqa: BLE001 (a notice never costs the text)
                        pass
            time.sleep(0.05)
        LAST["queued_s"] = round(time.monotonic() - t0, 1)
        yield
    finally:
        _unlink(ticket)
        f.close()


def transcribing():
    """Is a transcription running (the queue's lock held)?"""
    try:
        with open(_file("ptt-transcribe.lock"), "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            return False
    except OSError:
        return False


# --- the speech model kept loaded ---------------------------------------------------------------------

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
    """Conversation mode's server, when the chat has one running (the model already loaded)."""
    for sock in sorted(glob.glob(os.path.join(folder(), "asr-*.sock"))):
        if healthy(sock, 0.5):
            return sock
    return None


def keeper_running():
    """Is `osyr-voice serve` running? (it holds the lock exclusively for as long as it lives; the probe is a
    shared lock, so two probes never see each other as a keeper)"""
    try:
        with open(_file("ptt-asr.lock"), "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            return False
    except OSError:
        return False


def can_serve():
    return os.access(SERVER, os.X_OK) and bool(voice.model()) and bool(voice.encoder())


def ensure_server():
    """At the key press: the server starts loading the model while the person speaks (or the one
    already loaded is kept IDLE_S longer). Returns "warm", "starting" or None (no server here)."""
    _touch(_file("ptt-asr.used"))
    if not can_serve():
        return None
    if talk_socket():
        return "talk"  # (conversation mode's model is loaded: not a second one)
    if keeper_running():
        return "warm"
    _touch(_file("ptt-asr.starting"))  # (until the keeper holds its lock, server_socket() waits for it)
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
    """(socket, how) of a server to use: conversation mode's, else ours once its model is loaded
    (waiting up to `wait` while the keeper lives); (None, "own") to start one for this reading (transcribe_own)."""
    sock = talk_socket()
    if sock:
        return sock, "talk"
    mine = sock_path()
    if healthy(mine):
        return mine, "warm"
    end = time.monotonic() + wait
    while (keeper_running() or starting()) and time.monotonic() < end:
        if healthy(mine):
            return mine, "loaded"
        time.sleep(0.1)
    return None, "own"


def starting():
    """Was a keeper asked for less than STARTING_S ago (it may not hold its lock yet)?"""
    try:
        return time.time() - os.path.getmtime(_file("ptt-asr.starting")) < STARTING_S
    except OSError:
        return False


def stop_server():
    """Ends our server (conversation mode loads its own: two models would not fit a small
    laptop's memory). Not while a press is being understood with it."""
    if transcribing():
        return False
    try:
        with open(_file("ptt-asr.json")) as f:
            pid = int(json.load(f)["pid"])
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            if b"serve" not in f.read().split(b"\0"):
                return False
        os.kill(pid, signal.SIGTERM)
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def pcm_of(wav):
    """The samples of a WAV as pw-record writes it (16 kHz, 16 bits, mono); after its 'data' chunk
    to the end of the file (a recorder stopped hard leaves a wrong length in the header)."""
    with open(wav, "rb") as f:
        data = f.read()
    at = data.find(b"data", 12)
    pcm = data[at + 8:] if at >= 0 else data[WAV_HEADER:]
    return pcm[:len(pcm) - len(pcm) % 2]


def transcribe_with_server(sock, wav, language):
    """(text, language, how sure of it or None) from a running server (talk.Stt's request)."""
    from . import talk
    stt = talk.Stt(model=voice.model() or "-", threads=threads())
    stt.sock = sock
    _touch(_file("ptt-asr.used"))  # (never ended idle while this request runs: serve() also checks the queue)
    text, lang = stt.transcribe(pcm_of(wav), language, timeout=300)
    _touch(_file("ptt-asr.used"))
    return text, lang, stt.last_sure if language == "auto" else None


def transcribe_own(wav, language):
    """(text, language, how sure or None) with a server started for this reading alone and ended after it: no
    keeper could be had (it failed to start, or died). Slower (the model loads first: ~1-2 s), never silent: a
    server that does not start raises with its reason."""
    from . import talk
    voice.check_heard(language)
    stt = talk.Stt(server=SERVER, threads=threads())
    if not stt.available():
        raise RuntimeError("speech recognition is not installed")
    try:
        if not stt.start():
            raise RuntimeError(f"speech recognition did not start: {stt.why}")
        text, lang = stt.transcribe(pcm_of(wav), language, timeout=300)
        return text, lang, stt.last_sure if language == "auto" else None
    finally:
        stt.stop()


def serve():
    """`osyr-voice serve`: the server with the model loaded, until IDLE_S without a press.
    One at a time (a lock). Traced in tools.log when it ends (`voice server`)."""
    from . import trace
    lock = open(_file("ptt-asr.lock"), "a")
    for _ in range(20):  # (a client's probe holds it for an instant: 1 s before taking it for another keeper)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            time.sleep(0.05)
    else:
        return 0
    model, enc = voice.model(), voice.encoder()
    if not model or not enc or not os.access(SERVER, os.X_OK):
        return 0
    from . import talk
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, lambda *_: sys.exit(0))
    sock = sock_path()
    _unlink(sock)
    try:
        with open(_file("ptt-asr.json"), "w") as f:
            json.dump({"pid": os.getpid()}, f)
    except OSError:
        pass
    errpath = _file("ptt-asr.err")   # (its errors: the last line goes to tools.log when it ends badly)
    t0 = time.monotonic()
    loaded, why, proc = None, "idle", None
    argv = talk.asr_argv(SERVER, model, enc, threads(), sock)
    try:
        with open(errpath, "w") as err:
            proc = subprocess.Popen(argv, env=talk.asr_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err,
                                    preexec_fn=talk._private(lower_priority), cwd=folder())
        _touch(_file("ptt-asr.used"))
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
                idle = time.time() - os.path.getmtime(_file("ptt-asr.used"))
            except OSError:
                idle = IDLE_S + 1
            if idle > IDLE_S and not transcribing():  # (never in the middle of a transcription)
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
        _unlink(_file("ptt-asr.starting"))
        _unlink(_file("ptt-asr.json"))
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
