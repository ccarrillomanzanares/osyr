"""voice — talk to OSYR: record (PipeWire), transcribe (whisper.cpp, locally)
and read aloud (Piper, or espeak for languages without a Piper voice).

Holding Super+Space records; on release it is transcribed and the text reaches
the chat (input file + SIGUSR1 to the osyr-chat process). In the chat, /voice
records until Enter is pressed.
"""
from . import ownfolders
import contextlib
import functools
import json
import os
import re
import shutil
import signal
import subprocess
import time

WHISPER = "/opt/whisper/bin/whisper-cli"
MODEL_DIR = "/usr/share/osyr/models/whisper"
MIN_SECONDS = 0.6   # shorter presses are ignored

# The person's choices (osyr audio voice): which speaker of each language's voice,
# and "fast" listening (whisper base, downloaded to their folder) or "accurate"
# (small, in the image). Missing file or key: the image's defaults.
PREFS = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                     "osyr", "voice.json")
USER_MODELS = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
                           "osyr", "models", "whisper")
FAST_MODEL = {"file": "ggml-base-q5_1.bin", "size": 59707625,
              "url": "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base-q5_1.bin",
              "sha256": "422f1ae452ade6f30a004d7e5c6a43195e4433bc370bf23fac9cc591f01a8898"}


def prefs():
    try:
        with open(PREFS) as f:
            p = json.load(f)
        return p if isinstance(p, dict) else {}
    except (OSError, ValueError):
        return {}


def lang_code(explicit=None):
    """Language code for the voice: the one given, else the system's (LANG), else 'es'.
    Only a plain code ('es', 'en', 'pt-br'); anything odd falls back to 'es'."""
    code = (explicit or os.environ.get("LANG", "es")[:2] or "es").lower()
    return code if re.fullmatch(r"[a-z]{2,3}(-[a-z0-9]+)?", code) else "es"


def save_prefs(p):
    ownfolders.makedirs(os.path.dirname(PREFS))
    with open(PREFS + ".tmp", "w") as f:
        json.dump(p, f, indent=1)
    os.replace(PREFS + ".tmp", PREFS)


def runtime_dir():
    return os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"


def paths():
    d = runtime_dir()
    return {"wav": os.path.join(d, "osyr-voice.wav"), "pid": os.path.join(d, "osyr-voice.pid"),
            "inbox": os.path.join(d, "osyr-chat.inbox"), "chat": os.path.join(d, "osyr-chat.pid"),
            "status": os.path.join(d, "osyr-status.pid")}


def alive(pidfile, name):
    """pid recorded in pidfile if that process is still alive and is `name` (a dead chat
    that did not delete its pidfile would leave a pid the kernel may give to another program)."""
    try:
        pid = int(open(pidfile).read())
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            argv = f.read().split(b"\0")
    except (OSError, ValueError):
        return None
    return pid if any(a.endswith(name.encode()) for a in argv[:2]) else None


def recording():
    try:
        pid = int(open(paths()["pid"]).read())
        os.kill(pid, 0)
        return pid
    except (OSError, ValueError):
        return None


def refresh_bar():
    """Redraws the bar (● REC indicator) without waiting for its 5 s cycle."""
    pid = alive(paths()["status"], "osyr-status")
    if pid:
        try:
            os.kill(pid, signal.SIGUSR1)
        except OSError:
            pass


def start():
    """Starts recording in the background (16 kHz mono, what Whisper wants).
    It also silences OSYR's voice (the person wants to talk, and the microphone must not hear it), but only
    once the recorder is on its way: on the A8 laptop a press of 8 s gave 2.8 s of audio (8 Dec 2026), so
    nothing that can wait goes before pw-record. The pid file's time is when the press began (stop()
    compares it with the audio that arrived: HELD)."""
    if recording():
        return False
    p = paths()
    proc = subprocess.Popen(["pw-record", "--rate", "16000", "--channels", "1",
                             "--format", "s16", p["wav"]],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    with open(p["pid"], "w") as f:
        f.write(str(proc.pid))
    stop_speaking()
    refresh_bar()
    return True


HELD = {"seconds": None}   # how long the last recording ran (stop() sets it): with seconds(wav), the audio lost


def stop():
    """Stops the recording; returns the WAV path, or None if it was too short."""
    p = paths()
    pid = recording()
    if not pid:
        return None
    try:
        HELD["seconds"] = max(0.0, time.time() - os.path.getmtime(p["pid"]))
    except OSError:
        HELD["seconds"] = None
    os.kill(pid, signal.SIGINT)  # pw-record closes the WAV properly on SIGINT
    for _ in range(50):
        try:
            os.kill(pid, 0)
            time.sleep(0.05)
        except OSError:
            break
    try:
        os.unlink(p["pid"])
    except FileNotFoundError:
        pass
    refresh_bar()
    try:
        size = os.path.getsize(p["wav"])
    except OSError:
        return None
    return p["wav"] if size > 44 + 16000 * 2 * MIN_SECONDS else None


def model():
    """The whisper model to use: the fast one if the person chose it and it is
    downloaded; otherwise the image's (the first .bin in MODEL_DIR)."""
    fast = os.path.join(USER_MODELS, FAST_MODEL["file"])
    if prefs().get("listen") == "fast" and os.path.exists(fast):
        return fast
    try:
        files = sorted(f for f in os.listdir(MODEL_DIR) if f.endswith(".bin"))
    except OSError:
        files = []
    return os.path.join(MODEL_DIR, files[0]) if files else None


SURE = 0.8     # from here up, whisper's guess of the language is taken as the person's usual one
UNSURE = 0.5   # below this, its guess is not trusted


SHORT = 5      # seconds: a recording shorter than this is read at once in the usual language


def seconds(wav):
    """Length of a recording as osyr-voice makes them (16 kHz, 16 bits, one channel)."""
    try:
        return max(0, os.path.getsize(wav) - 44) / 32000
    except OSError:
        return 0


def usual_language():
    """The language the person usually speaks: the one they set, else the last one whisper
    was sure of, else the system's."""
    p = prefs()
    for code in (p.get("language"), p.get("heard")):
        if isinstance(code, str) and re.fullmatch(r"[a-z]{2,3}", code):
            return code
    return lang_code()[:2]


def fast_args(wav):
    """whisper-cli's arguments that make a short clip fast: the audio context cut to the clip (whisper
    always encodes 30 s: 30 s -> ~3.5 s for a sentence on an AMD A8 without AVX2, same words), which needs
    flash attention off (-nfa: with it whisper.cpp 1.9.5 loops) and no temperature fallback (-tpi 0: it
    turned a loop into 36-56 s). Same computation as conversation mode (talk.fit_ctx)."""
    try:
        from . import talk
        ctx = talk.fit_ctx(seconds(wav))
    except Exception:  # noqa: BLE001 (the plain way still works)
        return []
    return ["-ac", str(ctx), "-nfa", "-tpi", "0"] if ctx else []


def chosen_model():
    """The model the conversation mode's speed check found best here (talk-speed.json), if it is
    still valid and on disk; else model()."""
    try:
        from . import talk
        r = talk.load_speed(talk.speed_key(talk.candidates()))
        if r and r.get("model") and os.path.exists(r["model"]):
            return r["model"]
    except Exception:  # noqa: BLE001
        pass
    return model()


def whisper(wav, language):
    """One run of whisper.cpp: (text, language it worked in, how sure it was of it or None)."""
    from . import ptt
    # The model already loaded (whisper-server, started at the key press: osyr/ptt.py), else whisper-cli,
    # which loads it for each press. Both on all cores but one, at nice 4 (ptt.NICE).
    sock, how = ptt.server_socket()
    if sock:
        try:
            out = ptt.transcribe_with_server(sock, wav, language)
            ptt.LAST["whisper"] = how
            return out[0], out[1] or (None if language == "auto" else language), out[2]
        except Exception as e:  # noqa: BLE001 (whisper-cli still works)
            how = f"cli after server {type(e).__name__}"
    ptt.LAST["whisper"] = how
    m = chosen_model()
    if not m or not os.path.exists(WHISPER):
        raise RuntimeError("speech recognition is not installed")
    # (without -np: the line that says which language it detected is among what -np hides)
    p = subprocess.run([WHISPER, "-m", m, "-f", wav, "-l", language, "-t", str(ptt.threads()), "-nt"]
                       + fast_args(wav),
                       capture_output=True, text=True, timeout=300, preexec_fn=ptt.lower_priority)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip()[-300:] or "whisper failed")
    text = " ".join(line.strip() for line in p.stdout.splitlines() if line.strip())
    text = re.sub(r"\[[A-Z_ ]+\]|\((?:[^)]*music|[^)]*silence)[^)]*\)", "", text, flags=re.I).strip()
    found = re.search(r"auto-detected language:\s*(\w+)(?:\s*\(p\s*=\s*([0-9.]+)\))?", p.stderr)
    if not found:
        return text, (None if language == "auto" else language), None
    return text, found.group(1), (float(found.group(2)) if found.group(2) else None)


SLOW = 15  # seconds of waiting for the text after which the faster way is offered, once


def transcribe(wav, language="auto"):
    """transcribe_() timed: on a computer where the accurate model keeps the person waiting
    (31 s for one second of speech on an AMD A8), a notice says once that there is a faster one."""
    from . import ptt
    t0 = time.time()

    def queued():
        from . import notify
        notify.send("Voice", "Still understanding what you said before; this comes next.", "low", timeout_ms=4000)
    with ptt.queue(queued):  # (one at a time: two at once took 31 s and 20 s for 2 s of speech on an A8)
        t1 = time.time()
        out = transcribe_(wav, language)
    ptt.LAST.update(text_s=round(time.time() - t1, 1), lang=out[1])
    try:
        p = prefs()
        if time.time() - t0 > SLOW and p.get("listen") != "fast" and not p.get("slow_told"):
            from . import notify
            if notify.send("Voice", f"That took {time.time() - t0:.0f} seconds to understand. Faster, with a few "
                           "more mistakes: tell the assistant 'listen fast' (osyr audio voice listen fast)."):
                save_prefs(dict(p, slow_told=True))
    except Exception:  # (a notice that fails never costs the text)
        pass
    return out


def set_language():
    """The language the person set (osyr audio voice language), or None (they chose auto, or never set one)."""
    code = prefs().get("language")
    return code if isinstance(code, str) and re.fullmatch(r"[a-z]{2,3}", code) else None


LANGS = ("es", "en", "fr", "ca", "de", "it", "pt")   # the seven OSYR speaks
DETECT_SURE = 0.8   # detect mode: a detected language is taken from this certainty up (else the usual one)


def detect_on():
    """Is detect mode on (osyr audio voice detect on)? Off unless the person asked: then each utterance is
    recognised in the language whisper detects in it, and answered in that language."""
    return prefs().get("detect") == "on"


def detected(lang, sure, text_ok=True):
    """The language to use for an utterance whisper detected as `lang` with certainty `sure`, or None when it
    is not clear (a language OSYR does not know, unsure, nothing said): the caller falls back to the usual one."""
    if text_ok and lang in LANGS and isinstance(sure, (int, float)) and sure >= DETECT_SURE:
        return lang
    return None


def system_language():
    """The system's language (LC_ALL, LC_MESSAGES, LANG), or None on a "C" or "POSIX" system."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        m = re.match(r"([a-z]{2,3})(?:[_.@]|$)", (os.environ.get(var) or "").lower())
        if m:
            return m.group(1)
    return None


def slow_here():
    """Is understanding slow on this computer (conversation mode's measured test sentence)?"""
    try:
        from . import talk
        r = talk.load_speed(talk.speed_key(talk.candidates()), talk.candidates())[0] or {}
        secs = r.get("seconds")
        return isinstance(secs, (int, float)) and (secs < 0 or secs > talk.FAST_ENOUGH)
    except Exception:  # noqa: BLE001
        return False


def transcribe_(wav, language="auto"):
    """(text, language) with whisper.cpp. The policy of conversation mode (talk.Talk.transcribe): the
    language the person set is always given to whisper (it was detected over it for anything over 5 s:
    'osyr audio voice language es' and 30 s of Spanish read with -l auto, 102 s on an AMD A8, 8 Dec 2026).
    With none set: the one whisper was last sure of, else the system's, for a short clip or on a slow
    computer (a detection pass costs about as much as the reading); a long clip elsewhere is detected,
    and read again in the expected language when whisper is not sure of another one."""
    if language != "auto":
        return whisper(wav, language)[:2]
    if detect_on():
        fallback = set_language() or prefs().get("heard") or system_language() or usual_language()
        text, lang, sure = whisper(wav, "auto")
        use = detected(lang, sure, bool(text.strip()))
        if use:
            return text, use
        if text.strip() and lang != fallback and not slow_here():
            return whisper(wav, fallback)[0], fallback   # (unsure: read again in the usual language)
        return text, fallback
    chosen = set_language()
    if chosen:
        return whisper(wav, chosen)[0], chosen
    heard = prefs().get("heard")
    hint = heard if isinstance(heard, str) and re.fullmatch(r"[a-z]{2,3}", heard) else (
        system_language() or usual_language())
    if seconds(wav) < SHORT or slow_here():
        return whisper(wav, hint)[0], hint
    text, lang, sure = whisper(wav, "auto")
    if sure is None:
        return text, lang or hint
    usual = hint
    if sure < UNSURE and lang != usual:
        try:
            return whisper(wav, usual)[0], usual
        except (RuntimeError, OSError, subprocess.TimeoutExpired):
            return text, lang
    if sure >= SURE and lang and prefs().get("heard") != lang:
        try:
            save_prefs(dict(prefs(), heard=lang))
        except OSError:
            pass
    return text, lang


def deliver(text, lang):
    """Hands the text to the open chat. False if there is no chat."""
    p = paths()
    pid = alive(p["chat"], "osyr-chat")
    if not pid:
        return False
    # One the chat has not read yet (it was busy) is kept: the new words go after it. Taken by renaming it
    # first (the chat does the same): whoever renames it has it, so nothing is read twice or lost.
    mine = f"{p['inbox']}.{os.getpid()}"
    try:
        os.rename(p["inbox"], mine)
        with open(mine) as f:
            before = json.load(f)
        if isinstance(before, dict) and isinstance(before.get("text"), str) and before["text"].strip():
            text = before["text"].strip() + " " + text
    except (OSError, ValueError):
        pass
    try:
        os.unlink(mine)
    except OSError:
        pass
    with open(mine + ".tmp", "w") as f:
        json.dump({"text": text, "lang": lang}, f)
    os.replace(mine + ".tmp", p["inbox"])
    try:
        os.kill(pid, signal.SIGUSR1)
    except OSError:
        return False
    return True


# Only one voice at a time in the whole session (chat, reminders, battery...): each voice
# is a process group (sh | espeak | pw-play) recorded in this file; a new voice cuts
# whole groups off (it used to kill only the sh, and espeak kept playing underneath).
WAIT_MAX = 30  # seconds a notice waits for whatever is being said to finish
# Neural voice (Piper with sherpa-onnx) for the languages that have one in
# PIPER_DIR/<language>; otherwise espeak. osyr-say-piper reads sentence by sentence.
PIPER_DIR = "/usr/share/osyr/models/piper"
PIPER_TTS = "/opt/sherpa-onnx/bin/sherpa-onnx-offline-tts"
SAY_PIPER = "/usr/lib/osyr/osyr-say-piper"
SENTENCE_MAX = 280  # characters: longer sentences are split at commas
VOICE_PROCS = ("sh", "bash", "espeak", "espeak-ng", "pw-play", "pw-cat", "osyr-say-piper",
               "sherpa-onnx-off")  # comm: 15 characters


def speaking_file():
    return os.path.join(runtime_dir(), "osyr", "speaking")


def _alive(pgid):
    """Is any process in that group still part of a voice?"""
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            stat = open(f"/proc/{d}/stat").read()
        except OSError:
            continue
        comm, rest = stat[stat.index("(") + 1:stat.rindex(")")], stat[stat.rindex(")") + 2:].split()
        if rest[0] != "Z" and int(rest[2]) == pgid and comm in VOICE_PROCS:
            return True
    return False


def _voices():
    try:
        groups = [int(x) for x in open(speaking_file()).read().split()]
    except (OSError, ValueError):
        return []
    return [g for g in groups if _alive(g)]


def _save(groups):
    f = speaking_file()
    os.makedirs(os.path.dirname(f), exist_ok=True)
    with open(f + ".tmp", "w") as out:
        out.write(" ".join(map(str, groups)))
    os.replace(f + ".tmp", f)


def speaking():
    return bool(_voices())


def stop_speaking():
    """Silences everything being said (also from other processes)."""
    for g in _voices():
        try:
            os.killpg(g, signal.SIGTERM)
        except OSError:
            pass
    _save([])


def piper_voice(lang):
    d = os.path.join(PIPER_DIR, lang)
    ok = all(os.path.exists(p) for p in (f"{d}/model.onnx", f"{d}/tokens.txt", PIPER_TTS, SAY_PIPER))
    return d if ok else None


ENGINES = ("auto", "natural", "fast")   # osyr audio voice engine: natural is Piper, fast is espeak


def speed_file():
    """Where conversation mode keeps what it measured on this computer (talk.py writes it): how fast
    it understands speech and, in "tts", how fast Piper says a short sentence."""
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "osyr",
                        "talk-speed.json")


def engine_choice():
    c = prefs().get("engine")
    return c if c in ENGINES else "auto"


def tts_measure():
    """The last measure of Piper here ({"seconds", "audio_s", "rtf", "slow"}), or None."""
    try:
        with open(speed_file()) as f:
            r = (json.load(f) or {}).get("result") or {}
    except (OSError, ValueError, AttributeError):
        return None
    t = r.get("tts") if isinstance(r, dict) else None
    return t if isinstance(t, dict) and isinstance(t.get("slow"), bool) else None


def tts_engine(lang):
    """(engine, why): "piper" or "espeak", and why: chosen (osyr audio voice engine natural|fast),
    auto-slow (Piper measured too slow here: espeak, which is instant), auto-fast (Piper, measured fast
    enough or not measured yet), no-voice (no Piper voice for this language)."""
    piper = piper_voice(lang_code(lang))
    choice = engine_choice()
    if not piper:
        return "espeak", "chosen" if choice == "fast" else "no-voice"
    if choice == "natural":
        return "piper", "chosen"
    if choice == "fast":
        return "espeak", "chosen"
    m = tts_measure()
    return ("espeak", "auto-slow") if m and m["slow"] else ("piper", "auto-fast")


@functools.lru_cache(maxsize=None)
def speakers(lang):
    """How many speakers the language's Piper voice has (in the model's metadata,
    near the end of the .onnx: 'n_speakers', then its value as text). 0 without a voice.
    Cached: the voices live in the image and do not change while a process runs."""
    d = piper_voice(lang)
    if not d:
        return 0
    try:
        with open(f"{d}/model.onnx", "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 262144))
            tail = f.read()
        m = re.search(rb"n_speakers\x12(.)", tail, re.S)
        return int(tail[m.end():m.end() + m.group(1)[0]]) if m else 1
    except (OSError, ValueError):
        return 1


def speaker(lang):
    """Speaker number (from 0) for the language: the person's choice, or the image's.
    A damaged voice.json (speaker not a dict, a number out of range) means the image's."""
    chosen = prefs().get("speaker")
    n = chosen.get(lang) if isinstance(chosen, dict) else None
    if isinstance(n, int) and not isinstance(n, bool) and 0 <= n < max(1, speakers(lang)):
        return n
    try:
        return int(open(os.path.join(PIPER_DIR, lang, "sid")).read())
    except (OSError, ValueError):
        return 0


def sentences(text):
    """Sentences to read one at a time (so the first one is heard sooner)."""
    out = []
    for part in re.split(r"(?<=[.!?…])\s+|\n+", text):
        part = part.strip().lstrip("-–— ")  # a leading dash would look like an option
        while len(part) > SENTENCE_MAX:
            cut = part.rfind(",", 0, SENTENCE_MAX)
            cut = cut if cut > 40 else part.rfind(" ", 0, SENTENCE_MAX)
            cut = cut if cut > 0 else SENTENCE_MAX
            out.append(part[:cut + 1].strip())
            part = part[cut + 1:].strip().lstrip("-–— ")  # (every piece: "…, -w/home/u/.profile")
        if re.search(r"\w", part):
            out.append(part)
    return [x for x in out if re.search(r"\w", x)]


SPEAK_FAIL_NOTICE = "The voice (piper/espeak) could not speak"
SPEAK_DONE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "osyr-speak-done")
CUT_CODES = (130, 137, 141, 143)  # a new voice, Ctrl+C or a closed pipe: cut off, not a failure
_told = False


def failure_file():
    return os.path.join(runtime_dir(), "osyr", "speak-failed")


def mark_failure(code):
    """Leaves the word that says why the voice did not sound (the next take_failure tells it)."""
    try:
        f = failure_file()
        os.makedirs(os.path.dirname(f), exist_ok=True)
        with open(f, "w") as out:
            out.write(code)
    except OSError:
        pass


def take_failure():
    """The short line to tell the person when the last voice did not sound, once per process
    (None when it sounded, or when it was already told). Never says what was being read."""
    global _told
    f = failure_file()
    if not os.path.exists(f):
        return None
    try:
        os.unlink(f)
    except OSError:
        pass
    if _told:
        return None
    _told = True
    return SPEAK_FAIL_NOTICE


def _piper_incomplete(lang):
    d = os.path.join(PIPER_DIR, lang)
    return os.path.isdir(d) and piper_voice(lang) is None


def _trace_speak(event, code, engine, lang, detail):
    try:
        from osyr import trace
        trace.record("voice speak", event, code, None, f"engine={engine} lang={lang} {detail}".strip())
    except Exception:  # noqa: BLE001 (a trace never costs the voice)
        pass


def reading_file():
    """The voice group of a screen reading (osyr a11y read), while it lasts."""
    return os.path.join(runtime_dir(), "osyr", "a11y-reading")


def reading():
    """Is a screen reading (osyr a11y read) being said right now?"""
    try:
        g = int(open(reading_file()).read().strip())
    except (OSError, ValueError):
        return False
    return g in _voices()


def mark_reading():
    """The voice just started is a screen reading: the chat's answer does not cut it (speak())."""
    groups = _voices()
    if not groups:
        return
    try:
        with open(reading_file() + ".tmp", "w") as f:
            f.write(str(groups[-1]))
        os.replace(reading_file() + ".tmp", reading_file())
    except OSError:
        pass


def speak(text, lang=None, wait=False, limit=2000, reader=False):
    """Reads the text aloud without blocking. By default it cuts off whatever was being
    said (a new answer from the chat). wait=True (notices): waits for it to finish,
    up to WAIT_MAX s, inside the voice's own process, without blocking the caller.
    Returns None, or the code of why it could not start (VOICE_NO_ENGINE, VOICE_NO_PLAYER):
    traced in tools.log and left for take_failure(). How the voice itself ended (its exit
    code, the tail of its errors) is traced by osyr-speak-done when it finishes; never the text.
    limit: characters said at most. reader: a screen reading (osyr a11y), which nothing else but another
    reading, a stop or a press of push to talk cuts: while one is said, a voice that would cut it is skipped
    (the chat's answer is on the screen) and a notice (wait=True) waits for it as for any voice."""
    if not wait and not reader and reading():
        _trace_speak("skip", "VOICE_A11Y_READING", "none", lang_code(lang), "a screen reading is being said")
        return None
    if recording():
        # (the person holds the key and speaks: the microphone must not hear OSYR. On the A8 laptop the
        # answers to two earlier presses were said into a third one, 8 Dec 2026; the text is on screen)
        _trace_speak("skip", "VOICE_MIC_OPEN", "none", lang_code(lang), "push to talk is recording")
        return None
    voice = lang_code(lang)
    text = re.sub(r"[*_`#>|]", " ", text)[:limit]  # without markdown marks
    piper = piper_voice(voice)
    if piper and tts_engine(voice)[0] == "espeak":
        piper = None  # (the fast voice: chosen, or Piper measured too slow on this computer)
    engine = "piper" if piper else "espeak"
    if not piper and _piper_incomplete(voice):
        _trace_speak("fallback", "VOICE_PIPER_INCOMPLETE", "espeak", voice, "the voice model is incomplete")
    if not shutil.which("pw-play") or not (piper or shutil.which("espeak")):
        code = "VOICE_NO_PLAYER" if not shutil.which("pw-play") else "VOICE_NO_ENGINE"
        _trace_speak("fail", code, engine, voice, "no player (pw-play)" if code == "VOICE_NO_PLAYER" else
                     "no voice model and no espeak")
        mark_failure(code)
        return code
    if piper:
        lines = sentences(text)
        if not lines:
            return None
        d = os.path.join(runtime_dir(), "osyr")
        os.makedirs(d, exist_ok=True)
        lst = os.path.join(d, f"say-{os.getpid()}-{time.monotonic_ns()}.txt")
        with open(lst, "w") as f:
            f.write("\n".join(lines) + "\n")
        cmd, args = f'{SAY_PIPER} "$1" "$2" "$3"', [piper, lst, str(speaker(voice))]
        text_fd = subprocess.DEVNULL
    else:
        # The text is never on the command line (a command line is readable by every user of the computer:
        # /proc/PID/cmdline): it is written to a 0600 file, opened, and the file is deleted before the voice
        # starts; the voice reads it from the open descriptor (its fd 3), so nothing is left behind, whether the
        # voice ends, is stopped or never starts
        d = os.path.join(runtime_dir(), "osyr")
        os.makedirs(d, exist_ok=True)
        said = os.path.join(d, f"say-{os.getpid()}-{time.monotonic_ns()}.txt")
        try:
            with os.fdopen(os.open(said, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "w") as f:
                f.write(text)
            text_fd = os.open(said, os.O_RDONLY | os.O_NOFOLLOW)
        finally:
            with contextlib.suppress(OSError):
                os.unlink(said)
        cmd, args = f'espeak -v {voice} -s 165 --stdout --stdin <&3 | pw-play -', []
    d = os.path.join(runtime_dir(), "osyr")
    os.makedirs(d, exist_ok=True)
    err = os.path.join(d, f"say-err-{os.getpid()}-{time.monotonic_ns()}.txt")
    prefix = ""
    if wait:
        before = _voices()
        if before:
            groups = " ".join(map(str, before))
            prefix = (f"i=0; for g in {groups}; do while [ $i -lt {WAIT_MAX * 5} ] && "
                      f"kill -0 -- -$g 2>/dev/null; do sleep 0.2; i=$((i + 1)); done; done; ")
    else:
        stop_speaking()
    # The voice's errors go to a private file, not to /dev/null; when it ends, osyr-speak-done
    # traces how it went (and removes the file).
    cmd = f'{prefix}{{ {cmd}; }} 2>"$OSYR_SPEAK_ERR"; rc=$?; "$OSYR_SPEAK_DONE" "$rc" 2>/dev/null'
    env = dict(os.environ, OSYR_SPEAK_ERR=err, OSYR_SPEAK_DONE=SPEAK_DONE, OSYR_SPEAK_ENGINE=engine,
               OSYR_SPEAK_LANG=voice, OSYR_SPEAK_T0=repr(time.time()), OSYR_SPOKEN="" if reader else text,
               OSYR_SPEAK_READER="1" if reader else "",
               OSYR_SPEAK_FAILURE=failure_file())
    # The outer sh leaves the voice in the background and exits at once: it is reaped here
    # and the rest of the group is reaped by the system (otherwise the zombies of an open
    # chat would look like live voices). The group keeps its pid as its id.
    try:
        # (fd 3: espeak's text, given as this sh's stdin; the voice itself reads /dev/null)
        p = subprocess.Popen(["sh", "-c", f"exec 3<&0; {{ {cmd}; }} </dev/null >/dev/null 2>&1 &", "osyr-voice",
                              *args], stdin=text_fd, stdout=subprocess.DEVNULL, env=env,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        p.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        _trace_speak("fail", "VOICE_NO_START", engine, voice, type(e).__name__)
        mark_failure("VOICE_NO_START")
        return "VOICE_NO_START"
    finally:
        if text_fd is not subprocess.DEVNULL:
            os.close(text_fd)
    _save(_voices() + [p.pid])
    return None
