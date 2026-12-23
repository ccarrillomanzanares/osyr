"""voice — talk to OSYR: record (PipeWire), transcribe (Cohere Transcribe 2.0 Nano with llama.cpp's server, locally)
and read aloud (Piper, or espeak for languages without a Piper voice).

Holding Super+Space records; on release it is transcribed and the text reaches
the chat (input file + SIGUSR1 to the osyr-chat process). In the chat, /voice
records until Enter is pressed.
"""
from . import micpick, ownfolders
import contextlib
import functools
import http.client
import json
import os
import re
import shutil
import signal
import subprocess
import time

# The recogniser: llama.cpp's server built for speech (package/llama-cpp-asr) with Cohere Transcribe 2.0 Nano,
# its decoder and its audio encoder (mmproj-*.gguf) in MODEL_DIR. One model for everyone (whisper and its
# "fast"/"accurate" choice went in v0.63.0: Cohere was both faster and far more accurate on the 2014 laptop).
ASR_SERVER = "/opt/asr/bin/asr-server"
MODEL_DIR = "/usr/share/osyr/models/stt"
MIN_SECONDS = 0.6   # shorter presses are ignored

# The person's choices (osyr audio voice): which speaker of each language's voice, the language they speak,
# detection... Missing file or key: the image's defaults.
PREFS = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                     "osyr", "voice.json")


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
    # The chat's inbox and pidfile are in the hidden runtime folder ($XDG_RUNTIME_DIR/osyr, 0700; zones.HIDDEN_RUNTIME,
    # covered in the box): a line the assistant runs is refused when it writes there (shellguard), so it cannot leave
    # words in the inbox that the chat would take as the person's push to talk (docs/VOICE-ANYWHERE.md 1.8, 15.11)
    # The push-to-talk recording and its recorder's pid are there too (with ptt.py's press marks and taken WAVs): a
    # line cannot plant or replace the voice that is about to be understood as the person's own
    return {"wav": os.path.join(d, "osyr", "voice.wav"), "pid": os.path.join(d, "osyr", "voice.pid"),
            "inbox": os.path.join(d, "osyr", "chat.inbox"), "chat": os.path.join(d, "osyr", "chat.pid"),
            "status": os.path.join(d, "osyr-status.pid")}


INBOX_MAX = 64 * 1024   # bytes of one inbox (a dictation is a few hundred)


def private_dir():
    """$XDG_RUNTIME_DIR/osyr, made 0700 if it is not there (and made 0700 again when an older program of this user left
    it open to others); OSError when it is not a folder of this user's (a link, another owner): then nothing is written
    there or read from it."""
    import stat
    d = os.path.join(runtime_dir(), "osyr")
    try:
        os.mkdir(d, 0o700)
    except FileExistsError:
        pass
    fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        st = os.fstat(fd)
        if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
            raise OSError(f"{d} is not a folder of this user's")
        if stat.S_IMODE(st.st_mode) & 0o077:
            os.fchmod(fd, 0o700)
    finally:
        os.close(fd)
    return d


def write_private(path, text):
    """Writes a small file of the hidden folder: created 0600 or truncated, never through a link, only a plain file of
    this user's (OSError otherwise)."""
    import stat
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1:
            raise OSError(f"{os.path.basename(path)} is not a file of this user's")
        if stat.S_IMODE(st.st_mode) & 0o077:
            os.fchmod(fd, 0o600)
        os.ftruncate(fd, 0)
        os.write(fd, text.encode())
    finally:
        os.close(fd)


def read_private(path, limit=4096):
    """Reads a small file of the hidden folder written by write_private: never through a link, only a plain file of
    this user's, with one name, not open to others, at most `limit` bytes (OSError otherwise)."""
    import stat
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        st = os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1
                or stat.S_IMODE(st.st_mode) & 0o077 or st.st_size > limit):
            raise OSError(f"{os.path.basename(path)} refused")
        return os.read(fd, limit).decode("utf-8", "replace")
    finally:
        os.close(fd)


def private_size(path):
    """The size of a plain file of this user's (a link, a FIFO or anything else: OSError)."""
    import stat
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
        raise OSError(f"{os.path.basename(path)} refused")
    return st.st_size


def inbox_take(path=None):
    """Takes the inbox, if there is one: renamed first to a name of its own (whoever renames it has it: a push to talk
    delivering at this moment either is in what is read here or makes the next inbox, never both nor lost), then read
    without following a link, only a plain file of this user's with one name, not open to others, at most INBOX_MAX
    bytes, and removed. {"text", "lang"} or None (none there, or one refused)."""
    import stat
    import secrets
    path = path or paths()["inbox"]
    try:
        private_dir()
    except OSError:
        return None
    mine = f"{path}.read-{os.getpid()}-{secrets.token_hex(4)}"
    try:
        os.rename(path, mine)
    except OSError:
        return None
    try:
        fd = os.open(mine, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        _unlink(mine)
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1 \
                or stat.S_IMODE(st.st_mode) & 0o077 or st.st_size > INBOX_MAX:
            return None
        raw = os.read(fd, INBOX_MAX + 1)
        if len(raw) > INBOX_MAX:
            return None
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return None
    finally:
        os.close(fd)
        _unlink(mine)
    if not isinstance(data, dict) or not isinstance(data.get("text"), str):
        return None
    lang = data.get("lang") if isinstance(data.get("lang"), str) and len(data["lang"]) <= 8 else None
    return {"text": data["text"].strip(), "lang": lang}


def inbox_put(data, path=None):
    """Writes the inbox: a new file of this user's (0600, never through a link: O_EXCL) renamed into place."""
    import secrets
    path = path or paths()["inbox"]
    private_dir()
    tmp = f"{path}.new-{os.getpid()}-{secrets.token_hex(4)}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        _unlink(tmp)
        raise


def inbox_waiting(path=None):
    return os.path.lexists(path or paths()["inbox"])


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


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
        pid = int(read_private(paths()["pid"], 32))
        if pid <= 1:
            return None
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
    """Starts recording in the background (16 kHz mono, what the recogniser wants).
    It also silences OSYR's voice (the person wants to talk, and the microphone must not hear it), but only
    once the recorder is on its way: on the A8 laptop a press of 8 s gave 2.8 s of audio (8 Dec 2026), so
    nothing that can wait goes before pw-record. The pid file's time is when the press began (stop()
    compares it with the audio that arrived: HELD)."""
    if recording():
        return False
    p = paths()
    private_dir()
    try:
        os.unlink(p["wav"])   # (pw-record follows a link: whatever is there is removed first)
    except FileNotFoundError:
        pass
    # (the one rule for every listening: micpick.py. MicMissing, an OSError, when the chosen one is not there;
    # pinned: it never moves to another microphone by itself)
    mic = micpick.target()
    proc = subprocess.Popen(["pw-record", "--rate", "16000", "--channels", "1",
                             "--format", "s16", *micpick.record_argv(mic), p["wav"]],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        write_private(p["pid"], str(proc.pid))
    except OSError:
        proc.kill()   # (a pid file that cannot be written: no recording nobody could stop)
        proc.wait()
        return False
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
        HELD["seconds"] = max(0.0, time.time() - os.lstat(p["pid"]).st_mtime)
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
        size = private_size(p["wav"])
    except OSError:
        return None
    return p["wav"] if size > 44 + 16000 * 2 * MIN_SECONDS else None


def _model_file(encoder):
    try:
        files = sorted(f for f in os.listdir(MODEL_DIR) if f.endswith(".gguf") and f.startswith("mmproj-") == encoder)
    except OSError:
        files = []
    return os.path.join(MODEL_DIR, files[0]) if files else None


def model():
    """The speech model's decoder (the first .gguf in MODEL_DIR that is not an encoder), or None."""
    return _model_file(False)


def encoder():
    """The speech model's audio encoder (mmproj-*.gguf in MODEL_DIR), or None."""
    return _model_file(True)


def seconds(wav):
    """Length of a recording as osyr-voice makes them (16 kHz, 16 bits, one channel)."""
    try:
        return max(0, os.path.getsize(wav) - 44) / 32000
    except OSError:
        return 0


def usual_language():
    """The language the person usually speaks: the one they set, else the last one its words were
    clearly in (guess_language), else the system's."""
    p = prefs()
    for code in (p.get("language"), p.get("heard")):
        if isinstance(code, str) and re.fullmatch(r"[a-z]{2,3}", code):
            return code
    return lang_code()[:2]


class LanguageNotHeard(RuntimeError):
    """The language to listen in is one the recogniser does not know (Catalan): nothing is transcribed, and
    the person is told plainly (not_heard_line), never given Catalan read as Spanish."""

    def __init__(self, lang):
        super().__init__(f"listening in {lang} is not available yet")
        self.lang = lang


# OSYR speaks seven languages; Cohere Transcribe 2.0 Nano understands 14, six of them OSYR's (es en fr de it pt):
# not Catalan (measured on the 2014 laptop, 17 Dec 2026: 76 % of the words wrong, read as Spanish)
HEARD = ("es", "en", "fr", "de", "it", "pt")
NOT_HEARD = ("ca",)
NOT_HEARD_LINE = {
    "es": "Todavía no puedo escuchar en catalán: el reconocimiento de voz no lo entiende. Escribe, o elige otro idioma "
          "para hablarme (osyr audio voice language es). En catalán sí te hablo.",
    "en": "I cannot listen in Catalan yet: speech recognition does not understand it. Type instead, or choose another "
          "language to speak to me in (osyr audio voice language en). I still speak Catalan.",
    "fr": "Je ne peux pas encore écouter en catalan : la reconnaissance vocale ne le comprend pas. Écris, ou choisis une "
          "autre langue pour me parler (osyr audio voice language fr). Je parle toujours catalan.",
    "ca": "Encara no puc escoltar en català: el reconeixement de veu no l'entén. Escriu, o tria una altra llengua per "
          "parlar-me (osyr audio voice language es). En català sí que et parlo.",
    "de": "Ich kann noch nicht auf Katalanisch zuhören: Die Spracherkennung versteht es nicht. Schreib stattdessen, oder "
          "wähle eine andere Sprache zum Sprechen (osyr audio voice language de). Katalanisch spreche ich weiterhin.",
    "it": "Non posso ancora ascoltare in catalano: il riconoscimento vocale non lo capisce. Scrivi, oppure scegli un'altra "
          "lingua per parlarmi (osyr audio voice language it). In catalano continuo a parlare.",
    "pt": "Ainda não consigo ouvir em catalão: o reconhecimento de voz não o entende. Escreve, ou escolhe outra língua "
          "para me falares (osyr audio voice language pt). Em catalão continuo a falar.",
}


def not_heard_line(lang=None):
    """What the person is told when listening in Catalan is asked, in their language (the system's)."""
    return NOT_HEARD_LINE.get((lang or usual_language() or "")[:2], NOT_HEARD_LINE["en"])


def check_heard(lang):
    """Raises LanguageNotHeard for a language the recogniser does not know (Catalan)."""
    if (lang or "")[:2] in NOT_HEARD:
        raise LanguageNotHeard(lang[:2])


# The most common words of each of OSYR's languages (shared ones included) and the letters only some of them write:
# the language of a transcription made without one (the recogniser's own detection does not say which it heard)
_COMMON = {
    "es": "de la que el en y a los se del las un por con no una su para es al lo como más pero sus le ya o este sí "
          "porque esta entre cuando muy sin sobre también me hasta hay donde quien desde todo nos durante todos uno les "
          "ni contra otros ese eso ante ellos e esto antes algunos qué unos yo otro otras otra él tanto esa estos mucho "
          "nada muchos cual poco ella estar estas algunas algo mi mis tú te tu tus fue ser son está han ha puede pueden "
          "hace había pon dime quiero tengo va voy vamos van vas estoy están eres somos tiene tienes hago",
    "en": "the of and to a in is it you that he was for on are with as i his they be at one have this from or had by "
          "not but what some we can out other were all there when up use your how said an each she which do their if "
          "will way about many then them would like so these her see him has more could go come did my no most who "
          "over know than call first may down been now find any new work part take get made after back only please",
    "fr": "de la le et les des en un du une que est pour qui dans par plus pas au sur ne se ce il sont avec ou son mais "
          "comme on tout nous sa aux elle ses leur cette été ont fait peut aussi bien être très où sans deux je tu vous "
          "y d l qu c n s j quel quelle va vais vas allons suis",
    "ca": "de la el i que a els en les un per amb no una del es és al com més però dels seu seva va ser ha són entre "
          "també aquest aquesta això quan sense molt fins tot pot han hi ho ens li l d s n m t des dins on sobre perquè "
          "ja jo tu ell ella nosaltres vull fer",
    "de": "der die und in den von zu das mit sich des auf für ist im dem nicht ein eine als auch es an werden aus er "
          "hat dass sie nach wird bei einer um am sind noch wie einem über einen so zum war haben nur oder aber vor zur "
          "bis mehr durch man sein wurde sei ich du wir bitte",
    "it": "di e il la che a per un in è del non le si da una con i dei sono gli al della alla anche come ma più nel lo "
          "ha questo questa delle nella ci essere stato può tra fra loro molto cui se ed hanno era solo dopo l d "
          "dell nell all sull va vado vai andiamo sono sei",
    "pt": "de a o que e do da em um para é com não uma os no se na por mais as dos como mas foi ao ele das tem à seu "
          "sua ou ser quando muito há nos já está eu também só pelo pela até isso ela entre era depois sem mesmo aos "
          "ter seus quem nas me esse eles estão você tinha foram essa num nem suas meu às minha têm numa pelos elas "
          "vai vou vamos são",
}
_COMMON_SETS = {code: set(words.split()) for code, words in _COMMON.items()}
_LETTERS = {"ñ": ("es",), "ã": ("pt",), "õ": ("pt",), "ß": ("de",), "ä": ("de",), "ö": ("de",), "ü": ("de",),
            "l·l": ("ca",), "ç": ("fr", "ca", "pt"), "è": ("ca", "it", "fr"), "ò": ("ca", "it"),
            "ê": ("fr", "pt"), "â": ("fr", "pt"), "î": ("fr",), "û": ("fr",), "œ": ("fr",)}
GUESS_MIN = 3   # words (or telling letters) of the best language: below this, no guess
CATALAN_ONLY_MIN = 2   # Catalan is refused on a guess only with this many words of no other language (or "l·l")
# The lead (guess_language's "how sure") from which a guess is used. On the 210 test sentences of 17 Dec 2026 (30 per
# language, the reference texts and Cohere's own readings): from 0.3 up no guess was wrong; 0.0 is a tie
GUESS_SURE = 0.3


def guess_language(text):
    """(language, how sure 0-1) of a transcription, or (None, None) when it says too little (a short command: the
    caller keeps the expected language). Each language scores its common words and telling letters; how sure is the
    best one's lead over the second (1: no other language scored)."""
    low = (text or "").lower()
    score = {code: 0 for code in _COMMON_SETS}
    for w in re.findall(r"\w+", low):
        for code, words in _COMMON_SETS.items():
            if w in words:
                score[code] += 1
    for mark, codes in _LETTERS.items():
        n = low.count(mark)
        for code in codes:
            score[code] += n
    ranked = sorted(score.items(), key=lambda kv: -kv[1])
    (best, top), (_, second) = ranked[0], ranked[1]
    if top < GUESS_MIN:
        return None, None
    return best, round((top - second) / top, 2)


def catalan_only(text):
    """How many words of the text are Catalan and of no other language OSYR knows (and each "l·l"): the evidence
    needed to refuse a reading as Catalan. "Va a ser difícil" has none ("va" is Spanish too)."""
    low = (text or "").lower()
    others = set().union(*(w for code, w in _COMMON_SETS.items() if code != "ca"))
    n = sum(1 for w in re.findall(r"\w+", low) if w in _COMMON_SETS["ca"] and w not in others)
    return n + low.count("l·l")


def guessed_catalan(text, lang):
    """Is a reading guessed as Catalan (lang) really Catalan? Only with CATALAN_ONLY_MIN words of no other
    language: a wrong refusal is worse than a missed one (the caller keeps the expected language)."""
    return lang in NOT_HEARD and catalan_only(text) >= CATALAN_ONLY_MIN


def recognise(wav, language):
    """One reading of a WAV: (text, language, how sure of it or None). language: a code, or "auto" (the model's
    own detection; the language is then guessed from the words). The model already loaded is used (asr-server,
    started at the key press: osyr/ptt.py, or conversation mode's); else one is started here for this reading
    and ended after it. All cores but one, at nice 4 (ptt.NICE)."""
    from . import ptt
    sock, how = ptt.server_socket()
    if sock:
        try:
            out = ptt.transcribe_with_server(sock, wav, language)
            ptt.LAST["stt"] = how
            return out
        except (LanguageNotHeard, TimeoutError):
            raise   # (a server busy past the timeout: a second 490 MB one beside it would only make things worse)
        except (OSError, http.client.HTTPException) as e:
            # the keeper went away (it died, or ended idle just then): one of its own for this reading, traced in LAST
            how = f"own after server {type(e).__name__}"
        # (an error the server answered with is raised: the caller shows and traces it; no second server is started
        # beside a loaded one)
    ptt.LAST["stt"] = how if how != "cli" else "own"
    return ptt.transcribe_own(wav, language)


def transcribe(wav, language="auto"):
    """transcribe_() timed, one at a time (ptt.queue: two at once took 31 s and 20 s for 2 s of speech on an A8)."""
    from . import ptt

    def queued():
        from . import notify
        notify.send("Voice", "Still understanding what you said before; this comes next.", "low", timeout_ms=4000)
    with ptt.queue(queued):
        t1 = time.time()
        out = transcribe_(wav, language)
    ptt.LAST.update(text_s=round(time.time() - t1, 1), lang=out[1])
    return out


def set_language():
    """The language the person set (osyr audio voice language), or None (they chose auto, or never set one)."""
    code = prefs().get("language")
    return code if isinstance(code, str) and re.fullmatch(r"[a-z]{2,3}", code) else None


LANGS = ("es", "en", "fr", "ca", "de", "it", "pt")   # the seven OSYR speaks
DETECT_SURE = GUESS_SURE   # detect mode: a guessed language is taken from this lead up (else the usual one)


def detect_on():
    """Is detect mode on (osyr audio voice detect on)? Off unless the person asked: then each utterance is
    recognised without a language and answered in the language its words are in (guess_language)."""
    return prefs().get("detect") == "on"


def detected(lang, sure, text_ok=True):
    """The language to use for an utterance guessed as `lang` with certainty `sure`, or None when it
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


def transcribe_(wav, language="auto"):
    """(text, language). A language given, or the one the person set (osyr audio voice language), is given to the
    model. Without one: read without a language (the model finds it by itself), and the language of the words
    is guessed (guess_language) for the answer; when that is not clear, the one heard last, else the system's.
    Catalan is never read (LanguageNotHeard): set, expected, or guessed in detect mode."""
    if language != "auto":
        check_heard(language)
        return recognise(wav, language)[0], language
    chosen = set_language()
    if chosen and not detect_on():
        check_heard(chosen)
        return recognise(wav, chosen)[0], chosen
    heard = prefs().get("heard")
    hint = chosen or (heard if isinstance(heard, str) and re.fullmatch(r"[a-z]{2,3}", heard) else (
        system_language() or usual_language()))
    if not detect_on():
        check_heard(hint)   # (a Catalan system with no language set: not read as Spanish)
        if seconds(wav) < SHORT_HINT_S:
            return recognise(wav, hint)[0], hint
    text, lang, sure = recognise(wav, "auto")
    use = detected(lang, sure, bool(text.strip()))
    if use in NOT_HEARD:
        if guessed_catalan(text, use):
            raise LanguageNotHeard(use)
        use = None   # (not clearly Catalan: "Va a ser difícil" is Spanish)
    if use:
        if not detect_on():
            remember_heard(use, text)
        return text, use
    check_heard(hint)
    return text, hint


# A short reading is given the expected language: without one, Cohere read 21 of 120 cuts of 1.2 and 2 s of the kit
# sentences worse (nothing, or another language: "Idols me" for "Ay, Dios mío"); over whole sentences both gave the same
# words (17 Dec 2026, 60 sentences in six languages). Kept short: a wrong expected language mangles the words ("Las
# equipes virtuelles son soumises" for a French sentence given Spanish), so the person should set theirs (help.md)
SHORT_HINT_S = 3.0
HEARD_WORDS = 6   # a reading must have this many words for its language to count towards "heard"


def remember_heard(lang, text):
    """Keeps `lang` as the language heard last (usual_language's second choice) only when two readings in a row of
    HEARD_WORDS words or more were in it: one reading (a misread noise, a foreign name) never flips it."""
    p = prefs()
    if lang not in HEARD or len(re.findall(r"\w+", text or "")) < HEARD_WORDS or p.get("heard") == lang:
        return
    new = dict(p, heard=lang) if p.get("heard_once") == lang else dict(p, heard_once=lang)
    if new.get("heard") == lang:
        new.pop("heard_once", None)
    try:
        save_prefs(new)
    except OSError:
        pass


def deliver(text, lang):
    """Hands the text to the open chat (the inbox in the hidden runtime folder, then SIGUSR1). False if there is
    no chat."""
    p = paths()
    pid = alive(p["chat"], "osyr-chat")
    if not pid:
        return False
    # One the chat has not read yet (it was busy) is kept: the new words go after it (taken by renaming it, as the
    # chat does: inbox_take)
    before = inbox_take(p["inbox"])
    if before and before["text"]:
        text = before["text"] + " " + text
    try:
        inbox_put({"text": text, "lang": lang}, p["inbox"])
    except OSError:
        return False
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
    private_dir()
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


def tts_measured_when():
    """When the natural voice was last measured here (seconds since the epoch), or None."""
    try:
        with open(speed_file()) as f:
            w = (json.load(f) or {}).get("when")
    except (OSError, ValueError, AttributeError):
        return None
    return w if isinstance(w, (int, float)) and not isinstance(w, bool) and w > 0 else None


def provider_kind():
    """"local" (the model runs on this computer and holds its CPU while it works) or "remote"; "local" if unknown."""
    try:
        from . import ai
        return "local" if ai.provider().get("local", True) else "remote"
    except Exception:  # noqa: BLE001
        return "local"


def tts_stale(m, kind=None):
    """Must the natural voice be measured again? No measure yet, one taken while the CPU was busy (uncertain), or one
    taken under another provider than now (local/remote: the local model holds the CPU, a remote one does not; a
    measure from before the provider was kept has none)."""
    if not isinstance(m, dict):
        return True
    return bool(m.get("uncertain")) or m.get("provider") != (kind or provider_kind())


def tts_engine(lang):
    """(engine, why): "piper" or "espeak", and why: chosen (osyr audio voice engine natural|fast),
    auto-slow (Piper measured too slow here: espeak, which is instant), auto-fast (Piper, measured fast
    enough or not measured yet), no-voice (no Piper voice for this language). A measure counts only under the
    conditions it was taken in (its provider is today's, the CPU was not busy): else Piper, until measured again."""
    piper = piper_voice(lang_code(lang))
    choice = engine_choice()
    if not piper:
        return "espeak", "chosen" if choice == "fast" else "no-voice"
    if choice == "natural":
        return "piper", "chosen"
    if choice == "fast":
        return "espeak", "chosen"
    m = tts_measure()
    if m and m["slow"] and not tts_stale(m):
        return "espeak", "auto-slow"
    return "piper", "auto-fast"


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
        private_dir()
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
        d = private_dir()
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
        d = private_dir()
        said = os.path.join(d, f"say-{os.getpid()}-{time.monotonic_ns()}.txt")
        try:
            with os.fdopen(os.open(said, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "w") as f:
                f.write(text)
            text_fd = os.open(said, os.O_RDONLY | os.O_NOFOLLOW)
        finally:
            with contextlib.suppress(OSError):
                os.unlink(said)
        cmd, args = f'espeak -v {voice} -s 165 --stdout --stdin <&3 | pw-play -', []
    d = private_dir()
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
