"""talk — hands-free conversation with OSYR (like a phone call with the assistant).

Turned on and off by the person only: Super+Alt+Space (osyr-voice talk) or /talk in the chat.
While it is on, the chat process

  - listens to the microphone (pw-record, 16 kHz mono, raw samples through a pipe: no file),
  - cuts what it hears into utterances with a small voice activity detector (Vad: energy over
    an adaptive noise floor and zero crossings, 20 ms frames; the end of an utterance is
    END_MS of silence),
  - transcribes each utterance with whisper.cpp kept loaded (Stt: whisper-server on a Unix
    socket that only this user can open; a patched server without /load or static files),
  - and speaks the answer sentence by sentence as the model writes it (Speaker: Piper through
    sherpa-onnx, espeak for languages without a Piper voice).

If the person speaks while it talks, the voice stops at once (barge-in). With PipeWire's echo
canceller (module-echo-cancel with webrtc, EchoCancel) the microphone does not hear the
assistant's own voice; without it, the detector asks for a much louder and longer sound
while the assistant is speaking.

Speech never leaves the computer: recognition and synthesis are always local, also when the
model is an external provider (only the text goes to it, as when typing). Audio is not saved.
It turns itself off after IDLE_S without speech and when the chat closes (the microphone
process is the chat's child, reads into a pipe, and dies with it).
"""
import array
import ctypes
import difflib
import http.client
import io
import json
import math
import os
import queue
import re
import shutil
import signal
import socket
import subprocess
import threading
import time
import uuid
import wave

from . import voice

RATE = 16000
FRAME_MS = 20
FRAME = RATE * FRAME_MS // 1000        # samples per frame
FRAME_BYTES = FRAME * 2                # 16-bit mono
END_MS = 700        # silence that ends an utterance
PRE_MS = 300        # audio kept from before the start (the first syllable starts quietly)
MAX_S = 30          # an utterance longer than this is cut and transcribed
IDLE_S = 300        # conversation mode goes off after five minutes without speech
CUE_AFTER = 2.5     # seconds a tool runs before "one moment" is said
ECHO_S = 6.0        # an utterance that repeats what the assistant said this recently is its own echo
ECHO_LIKE = 0.75    # (the share of the heard words found, in order, in what it said)
STALL_S = 5.0       # the microphone gives nothing for this long while it is read: it stopped
TICK_S = 1.0        # how often the watchdog looks (the idle time, a stalled microphone, the echo canceller)
WHISPER_SERVER = "/opt/whisper/bin/whisper-server"
AEC_LIB = "/usr/lib/spa-0.2/aec/libspa-aec-webrtc.so"
AEC_CONF = "/usr/share/osyr/pipewire/talk-echo-cancel.conf"
AEC_SOURCE, AEC_SINK = "osyr-talk-source", "osyr-talk-sink"

# What is said aloud in the conversation's language (Spanish, else English)
WORDS = {
    "es": {"cue": "Un momento.", "confirm": "Para confirmar, escribe s y pulsa Intro.",
           "on": "Te escucho.", "off": "Conversación terminada.", "idle": "Cinco minutos sin hablar: dejo de escuchar."},
    "en": {"cue": "One moment.", "confirm": "To confirm, type y and press Enter.",
           "on": "I'm listening.", "off": "Conversation ended.", "idle": "Five minutes without speech: I stop listening."},
}


def _norm_words(text):
    return re.findall(r"\w+", (text or "").lower())


def echo_of(heard, said):
    """Is what the microphone heard the assistant's own voice? (most of its words, in order, are
    in what the assistant said lately). An utterance of one or two words only when it is a whole
    sentence it said."""
    h = _norm_words(heard)
    if not h or not said:
        return False
    s = [_norm_words(x) for x in said]
    if len(h) < 3:
        return any(h == x for x in s)
    flat = [w for x in s for w in x]
    m = difflib.SequenceMatcher(None, h, flat, autojunk=False)
    return sum(b.size for b in m.get_matching_blocks()) / len(h) >= ECHO_LIKE


def words(lang, key):
    return WORDS.get((lang or "")[:2], WORDS["en"])[key]


class BargeIn(Exception):
    """The person spoke while the answer was being written or said: stop it."""


def state_file():
    return os.path.join(voice.runtime_dir(), "osyr", "talk")


def active():
    """Is a chat in conversation mode? (for the bar: its pid is in the state file and alive)"""
    return bool(voice.alive(state_file(), "osyr-chat"))


def _die_with_parent():
    """preexec_fn: the child gets SIGTERM if the chat (the thread that started it) goes away."""
    try:
        ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
    except (OSError, AttributeError):
        pass


# --- Voice activity detection ------------------------------------------------------------

def frame_level(frame):
    """(dBFS, zero-crossing rate) of a frame of 16-bit samples (bytes or array)."""
    a = frame if isinstance(frame, array.array) else array.array("h", bytes(frame))
    n = len(a)
    if not n:
        return -100.0, 0.0
    energy = sum(x * x for x in a) / n
    crossings = sum(1 for i in range(1, n) if (a[i - 1] < 0) != (a[i] < 0))
    db = 10 * math.log10(energy / (32768.0 * 32768.0)) if energy > 0 else -100.0
    return db, crossings / n


class Vad:
    """Cuts a stream of 20 ms frames into utterances.

    A frame is voiced when it is MARGIN dB over the noise floor (followed slowly while nobody
    speaks, at once when the room gets quieter), above ABS_MIN, and its zero-crossing rate is
    not that of hiss (unless it is loud). Speech starts when START of the last WINDOW frames are
    voiced; it ends after END_MS without voice. While the assistant is speaking (speaking=True),
    a start needs more voiced frames (10 of 15, 300 ms) over a higher margin: with echo
    cancellation 4 dB more; without it 18 dB more and at least -28 dBFS, so the loudspeaker's
    echo is not taken for the person (who then has to speak up to interrupt).

    feed(frame, speaking) -> None, ("start", None) or ("end", pcm_bytes). An utterance with less
    than MIN_VOICED voiced frames is dropped (a click, a cough) and gives ("drop", None).
    """
    MARGIN, ABS_MIN, ZCR_MAX, LOUD = 10.0, -55.0, 0.45, 12.0
    WINDOW, START, BARGE_WINDOW = 10, 6, 15
    MIN_VOICED = 12

    def __init__(self, aec=True, end_ms=END_MS, pre_ms=PRE_MS, max_s=MAX_S):
        self.aec = aec
        self.end_frames = end_ms // FRAME_MS
        self.pre_frames = pre_ms // FRAME_MS
        self.max_frames = max_s * 1000 // FRAME_MS
        self.floor = None
        self.recent = []     # voiced flags of the last frames
        self.pre = []        # the frames before a start
        self.speech = None   # frames of the utterance being heard (None: not in speech)
        self.voiced = 0
        self.silent = 0

    def thresholds(self, speaking):
        """(margin dB, absolute minimum dBFS, voiced frames needed, window) for a start."""
        if not speaking:
            return self.MARGIN, self.ABS_MIN, self.START, self.WINDOW
        if self.aec:
            return self.MARGIN + 4, self.ABS_MIN + 5, 10, self.BARGE_WINDOW
        return self.MARGIN + 18, -28.0, 10, self.BARGE_WINDOW

    def is_voiced(self, db, zcr, margin, abs_min):
        floor = self.floor if self.floor is not None else db
        over = db - floor
        if db < abs_min or over < margin:
            return False
        return zcr <= self.ZCR_MAX or over >= margin + self.LOUD

    def follow_floor(self, db):
        if self.floor is None:
            self.floor = db
        elif db < self.floor:
            self.floor += 0.5 * (db - self.floor)
        else:
            self.floor += 0.02 * (db - self.floor)
        self.floor = min(-25.0, max(-90.0, self.floor))

    def feed(self, frame, speaking=False):
        db, zcr = frame_level(frame)
        frame = bytes(frame)
        if self.floor is None:
            self.floor = min(-25.0, max(-90.0, db))
        if self.speech is None:
            margin, abs_min, need, window = self.thresholds(speaking)
            v = self.is_voiced(db, zcr, margin, abs_min)
            self.recent = (self.recent + [v])[-window:]
            self.pre = (self.pre + [frame])[-self.pre_frames:]
            if sum(self.recent) >= need:
                self.speech, self.voiced, self.silent = list(self.pre), sum(self.recent), 0
                self.pre, self.recent = [], []
                return ("start", None)
            if not v and not speaking:
                self.follow_floor(db)  # (the room, not the assistant's own voice)
            return None
        v = self.is_voiced(db, zcr, self.MARGIN, self.ABS_MIN)
        self.speech.append(frame)
        self.voiced += v
        self.silent = 0 if v else self.silent + 1
        if self.silent >= self.end_frames or len(self.speech) >= self.max_frames:
            # (the trailing silence is mostly left out: whisper invents words in silence)
            keep = len(self.speech) - max(0, self.silent - 10)
            pcm, enough = b"".join(self.speech[:keep]), self.voiced >= self.MIN_VOICED
            self.speech, self.voiced, self.silent = None, 0, 0
            return ("end", pcm) if enough else ("drop", None)
        return None

    def in_speech(self):
        return self.speech is not None


# --- Sentences as the model writes them ------------------------------------------------

ABBREV = {"sr", "sra", "srta", "dr", "dra", "d", "dña", "ud", "uds", "vd", "vds", "etc", "ej", "pág", "pag",
          "núm", "num", "no", "nº", "av", "avda", "aprox", "tel", "tlf", "art", "cap", "ed", "vol", "min", "máx",
          "mín", "max", "mr", "mrs", "ms", "prof", "st", "vs", "eg", "ie", "approx", "dept", "est", "fig", "inc",
          "ltd", "co", "jr", "sra", "a.m", "p.m", "e.g", "i.e", "p.ej", "ee.uu", "uu"}
CLAUSE_AFTER = 120   # characters: a sentence this long is said up to its last comma
FIRST_CLAUSE = 40    # (but never a piece shorter than this)


def speakable(text):
    """The text without what is not said: markdown marks, links' addresses, bare URLs."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)          # [text](url) -> text
    text = re.sub(r"https?://\S+|www\.\S+", "", text)
    text = re.sub(r"[*_`#>|~]", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r" +([.,;:!?…])", r"\1", text)


class Sentences:
    """Turns the pieces of a streamed answer into sentences to say, as soon as each is whole.

    A sentence ends at . ! ? … followed by a space and a next character (the next piece may
    still change things: "3." + "5" is a number), or at a line break. Not at a known
    abbreviation (Sr., e.g., etc. followed by lowercase), an initial (J. R.), a list number at
    the start of a line ("1. Abre..."), nor a dot followed by a lowercase letter. Code blocks
    (``` ... ```) are not said. A long sentence is said up to its last comma, so the first
    words are heard sooner; one longer than voice.SENTENCE_MAX is always cut.
    """

    def __init__(self):
        self.buf = ""
        self.code = False
        self.line_start = True

    def feed(self, piece):
        self.buf += piece
        return self._take(final=False)

    def flush(self):
        out = self._take(final=True)
        rest, self.buf = self.buf, ""
        if not self.code:
            out += self._finish(rest)
        self.code = False
        return out

    def _finish(self, text):
        text = speakable(text).strip().lstrip("-–—•* ").strip()
        if not re.search(r"\w", text):
            return []
        return voice.sentences(text) if len(text) > voice.SENTENCE_MAX else [text]

    def _take(self, final):
        out = []
        while True:
            # code fences: everything inside is skipped
            fence = self.buf.find("```")
            if self.code:
                if fence < 0:
                    # (keep a possible half fence)
                    self.buf = self.buf[-2:] if not final else ""
                    return out
                self.buf, self.code = self.buf[fence + 3:], False
                self.buf = self.buf.split("\n", 1)[1] if "\n" in self.buf else ""
                continue
            cut = self._boundary(self.buf if fence < 0 else self.buf[:fence], final)
            if cut is None and fence >= 0:
                out += self._finish(self.buf[:fence])
                self.buf, self.code = self.buf[fence + 3:], True
                continue
            if cut is None:
                cut = self._clause(self.buf)
            if cut is None:
                return out
            out += self._finish(self.buf[:cut])
            self.buf = self.buf[cut:]

    def _boundary(self, text, final):
        nl = text.find("\n")
        for m in re.finditer(r"[.!?…]+[\"')»”]*(?=(\s))", text):
            end = m.end()
            if nl >= 0 and nl < m.start():
                break
            rest = text[end:].lstrip(" \t")
            if not rest and not final:
                return None  # the next character decides
            if not rest:
                continue
            if m.group().startswith(".") and len(m.group()) == 1 and self._not_end(text, m.start(), rest):
                continue
            return end
        if nl >= 0:
            return nl + 1
        return None

    @staticmethod
    def _not_end(text, dot, rest):
        before = re.search(r"([\w.ºª]+)$", text[:dot])
        word = (before.group(1) if before else "").lower()
        if rest[:1].islower():
            return True
        if word in ABBREV or word.rstrip(".") in ABBREV:
            return True
        if len(word) == 1 and word.isalpha():
            return True                       # an initial
        line = text[:dot].rsplit("\n", 1)[-1].strip()
        return line.isdigit()                 # "1. Open..." at the start of a line

    @staticmethod
    def _clause(text):
        if len(text) < CLAUSE_AFTER:
            return None
        cut = max(text.rfind(", ", 0, voice.SENTENCE_MAX), text.rfind("; ", 0, voice.SENTENCE_MAX),
                  text.rfind(": ", 0, voice.SENTENCE_MAX))
        if cut >= FIRST_CLAUSE:
            return cut + 2
        if len(text) > voice.SENTENCE_MAX:
            sp = text.rfind(" ", 0, voice.SENTENCE_MAX)
            return sp + 1 if sp > 0 else voice.SENTENCE_MAX
        return None


# --- Speaking -------------------------------------------------------------------------

def no_option(text):
    """A piece to say can never look like an option to the program that says it (a sentence cut at a
    comma can start with "-w/home/u/.profile", which espeak would take as the file to write)."""
    return re.sub(r"^[\s\-\u2010-\u2015\u2212]+", "", text or "")


def synth_command(text, lang, out):
    """(argv, text for its stdin): the program that writes the sentence as a WAV. espeak reads the
    text from stdin; Piper (sherpa-onnx) only takes it as an argument, which is never an option:
    it is the last one and cannot start with a dash (no_option)."""
    text = no_option(text)
    piper = voice.piper_voice(lang)
    if piper:
        return [voice.PIPER_TTS, f"--vits-model={piper}/model.onnx", f"--vits-tokens={piper}/tokens.txt",
                f"--vits-data-dir={voice.PIPER_DIR}/espeak-ng-data", "--num-threads=2",
                f"--sid={voice.speaker(lang)}", f"--output-filename={out}", text], None
    return ["espeak", "-v", voice.lang_code(lang), "-s", "165", "-w", out, "--stdin"], text


def wav_seconds(path):
    try:
        with wave.open(path) as w:
            return w.getnframes() / float(w.getframerate() or 1)
    except (OSError, EOFError, wave.Error):
        return 30.0


class Proc:
    """A process the speaker started: in its own group, registered as a voice so that the rest
    of the system (a recording, /speak off) can silence it too."""

    def __init__(self, argv, text=None):
        self.p = subprocess.Popen(argv, stdin=subprocess.DEVNULL if text is None else subprocess.PIPE,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                                  preexec_fn=_die_with_parent)
        try:
            voice._save(voice._voices() + [self.p.pid])
        except OSError:
            pass
        if text is not None:
            try:
                self.p.stdin.write(text.encode("utf-8", "replace"))
            except OSError:
                pass
            finally:
                try:
                    self.p.stdin.close()
                except OSError:
                    pass

    def wait(self, timeout=None):
        return self.p.wait(timeout)

    def kill(self):
        try:
            os.killpg(self.p.pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            self.p.wait(2)
        except subprocess.TimeoutExpired:
            pass


class Speaker:
    """Says sentences in order as they arrive: while one plays, the next is synthesised.
    cut() silences it at once and forgets what was waiting (barge-in).

    synth(text, lang, path) and play(path) return objects with wait(timeout) and kill();
    the defaults run Piper/espeak and pw-play (to the echo canceller's sink when it is on)."""

    def __init__(self, synth=None, play=None, folder=None, target=None):
        self.synth = synth or (lambda text, lang, out: Proc(*synth_command(text, lang, out)))
        self.target = target
        self.play = play or self._play
        self.folder = folder or os.path.join(voice.runtime_dir(), "osyr")
        self.texts = queue.Queue()
        self.wavs = queue.Queue(maxsize=2)
        self.gen = 0             # bumped by cut(): what belongs to an older generation is dropped
        self.lock = threading.Lock()
        self.current = []        # processes running now
        self.pending = 0         # sentences given and not yet finished playing
        self.closed = False
        self.on_cut_outside = None
        self.spoken = []         # [text, when it stopped playing (None: playing now)], for the echo check
        threading.Thread(target=self._synth_loop, daemon=True).start()
        threading.Thread(target=self._play_loop, daemon=True).start()

    def _play(self, path):
        argv = ["timeout", "-k", "2", str(int(wav_seconds(path)) + 10), "pw-play"]
        if self.target:
            argv += ["--target", self.target]
        return Proc(argv + [path])

    def say(self, text, lang):
        text = no_option(text)
        if not text or self.closed:
            return
        with self.lock:
            self.pending += 1
            gen = self.gen
        self.texts.put((gen, text, lang))

    def busy(self):
        return self.pending > 0

    def wait(self, timeout=30):
        end = time.monotonic() + timeout
        while self.busy() and time.monotonic() < end:
            time.sleep(0.02)
        return not self.busy()

    def cut(self):
        with self.lock:
            self.gen += 1
            procs, self.current = self.current, []
            self.pending = 0
            self._stopped_playing()
        for q in (self.texts, self.wavs):
            while True:
                try:
                    item = q.get_nowait()
                except queue.Empty:
                    break
                if q is self.wavs and item and item[1]:
                    _unlink(item[1])
        for p in procs:
            p.kill()

    def _stopped_playing(self, now=None):
        now = time.monotonic() if now is None else now
        for s in self.spoken:
            if s[1] is None:
                s[1] = now
        self.spoken = [s for s in self.spoken if now - s[1] < 60]

    def said_lately(self, within=ECHO_S, now=None):
        """What it said (or is saying) in the last seconds: the microphone may hear it back."""
        now = time.monotonic() if now is None else now
        with self.lock:
            return [t for t, end in self.spoken if end is None or now - end <= within]

    def close(self):
        self.closed = True
        self.cut()
        self.texts.put(None)

    def _track(self, proc, add=True):
        with self.lock:
            if add:
                self.current.append(proc)
            elif proc in self.current:
                self.current.remove(proc)

    def _done(self, gen):
        with self.lock:
            if gen == self.gen and self.pending > 0:
                self.pending -= 1

    def _synth_loop(self):
        n = 0
        while True:
            item = self.texts.get()
            if item is None:
                self.wavs.put(None)
                return
            gen, text, lang = item
            if gen != self.gen:
                continue
            os.makedirs(self.folder, exist_ok=True)
            n += 1
            out = os.path.join(self.folder, f"talk-{os.getpid()}-{n}.wav")
            ok = False
            try:
                p = self.synth(text, lang, out)
                self._track(p)
                ok = p.wait(60) == 0
                self._track(p, add=False)
            except (OSError, subprocess.TimeoutExpired):
                pass
            if gen != self.gen or not ok:
                _unlink(out)
                self._done(gen)
                continue
            self.wavs.put((gen, out, text))

    def _play_loop(self):
        while True:
            item = self.wavs.get()
            if item is None:
                return
            gen, path, text = item
            if gen != self.gen:
                _unlink(path)
                continue
            rc = None
            with self.lock:
                said = [text, None]
                self.spoken.append(said)
            try:
                p = self.play(path)
                self._track(p)
                rc = p.wait(None)
                self._track(p, add=False)
            except (OSError, subprocess.TimeoutExpired):
                pass
            with self.lock:
                if said[1] is None:
                    said[1] = time.monotonic()
            _unlink(path)
            if gen == self.gen and isinstance(rc, int) and rc < 0:
                # killed by someone else (a recording started, /speak off): the rest is not said
                self.cut()
                if self.on_cut_outside:
                    self.on_cut_outside()
                continue
            self._done(gen)


def _unlink(path):
    try:
        os.unlink(path)
    except OSError:
        pass


# --- Listening: whisper.cpp kept loaded ------------------------------------------------

class UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path, timeout=120):
        super().__init__("localhost", timeout=timeout)
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def wav_bytes(pcm):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return buf.getvalue()


HALLUCINATIONS = re.compile(r"amara\.org|subt[ií]tulos|thanks? (you )?for watching|gracias por ver|"
                            r"suscr[ií]bete|subscribe", re.I)


def clean_text(text):
    text = re.sub(r"\[[A-Z_ ]+\]|\((?:[^)]*music|[^)]*silence|[^)]*música|[^)]*silencio)[^)]*\)", "", text or "",
                  flags=re.I)
    text = " ".join(text.split())
    if HALLUCINATIONS.search(text) or not re.search(r"\w", text):
        return ""
    return text


class Stt:
    """whisper-server with the model loaded once for the whole conversation, on a Unix socket
    in the user's runtime folder (mode 0600: no other user, and no web page, can reach it)."""

    def __init__(self, server=WHISPER_SERVER, model=None, threads=None):
        self.server = server
        self.model = model or voice.model()
        self.threads = threads or max(1, min(4, os.cpu_count() or 1))
        self.sock = os.path.join(voice.runtime_dir(), "osyr", f"whisper-{os.getpid()}.sock")
        self.proc = None

    def available(self):
        return bool(self.model) and os.path.exists(self.model) and os.access(self.server, os.X_OK)

    def start(self, wait=60):
        os.makedirs(os.path.dirname(self.sock), exist_ok=True)
        _unlink(self.sock)
        self.proc = subprocess.Popen([self.server, "-m", self.model, "-t", str(self.threads), "--unix", self.sock,
                                      "-nt", "--suppress-nst", "-nlp"],
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, preexec_fn=_die_with_parent,
                                     cwd=os.path.dirname(self.sock))
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                return False
            if os.path.exists(self.sock):
                try:
                    c = UnixHTTP(self.sock, 5)
                    c.request("GET", "/health")
                    r = c.getresponse()
                    ok = r.status == 200
                    r.read()
                    c.close()
                    if ok:
                        return True
                except OSError:
                    pass
            time.sleep(0.1)
        return False

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
        _unlink(self.sock)

    def transcribe(self, pcm, language):
        """(text, language). language: a code, or 'auto' to detect it (the server runs with -nlp:
        asking how sure it is costs a second pass, 13 s instead of 4-6 s for 3 s of speech)."""
        boundary = uuid.uuid4().hex
        fields = {"language": language, "temperature": "0",
                  "response_format": "verbose_json" if language == "auto" else "json"}
        body = b""
        for k, v in fields.items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n").encode()
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"u.wav\"\r\n"
                 "Content-Type: audio/wav\r\n\r\n").encode() + wav_bytes(pcm) + f"\r\n--{boundary}--\r\n".encode()
        c = UnixHTTP(self.sock, 300)
        try:
            c.request("POST", "/inference", body, {"Content-Type": f"multipart/form-data; boundary={boundary}"})
            r = c.getresponse()
            data = r.read()
        finally:
            c.close()
        if r.status != 200:
            raise RuntimeError(f"whisper-server: HTTP {r.status}")
        res = json.loads(data.decode("utf-8", "replace"))
        if "error" in res:
            raise RuntimeError(f"whisper-server: {res['error']}")
        text = clean_text(res.get("text", ""))
        if language != "auto":
            return text, language
        return text, _code(res.get("detected_language") or res.get("language"))


LANG_NAMES = {"spanish": "es", "english": "en", "catalan": "ca", "french": "fr", "german": "de",
              "italian": "it", "portuguese": "pt"}


def _code(name):
    name = (name or "").lower()
    return LANG_NAMES.get(name, name if re.fullmatch(r"[a-z]{2,3}", name) else None)


class EchoCancel:
    """PipeWire's echo canceller (module-echo-cancel with webrtc) as a client of its own while
    conversation mode is on: the microphone is read from AEC_SOURCE and the voice is played to
    AEC_SINK, so the canceller knows what to take out of what the microphone hears."""

    def __init__(self, conf=AEC_CONF, lib=AEC_LIB):
        self.conf, self.lib, self.proc = conf, lib, None

    def available(self):
        return os.path.exists(self.lib) and os.path.exists(self.conf) and bool(shutil.which("pipewire"))

    def start(self, wait=4):
        self.proc = subprocess.Popen(["pipewire", "-c", self.conf], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                     preexec_fn=_die_with_parent)
        end = time.monotonic() + wait
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                return False
            try:
                out = subprocess.run(["pw-cli", "ls", "Node"], capture_output=True, text=True, timeout=3).stdout
            except (OSError, subprocess.TimeoutExpired):
                out = ""
            if AEC_SOURCE in out and AEC_SINK in out:
                return True
            time.sleep(0.2)
        self.stop()
        return False

    def alive(self):
        return bool(self.proc) and self.proc.poll() is None

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None


def microphone(target=None):
    """Raw 16 kHz mono 16-bit samples from the microphone, through a pipe (never a file). With a
    target (the echo canceller's source) the stream never moves to another microphone if the target
    goes away: it ends, and the mode goes off saying why (never silently without echo cancellation)."""
    argv = ["pw-record", "--rate", str(RATE), "--channels", "1", "--format", "s16", "--raw"]
    if target:
        argv += ["--target", target, "-P", "{ node.dont-reconnect = true }"]
    return subprocess.Popen(argv + ["-"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, preexec_fn=_die_with_parent)


# --- Conversation mode -----------------------------------------------------------------

class Talk:
    """Conversation mode of one chat. deliver(text, lang) hands a heard utterance to the chat;
    say(text) prints a line for the person. The parts can be replaced (tests): mic() -> an object
    with .stdout (raw frames), .poll(), .terminate(); stt, speaker, aec, clock."""

    def __init__(self, deliver, show=print, mic=None, stt=None, speaker=None, aec=None,
                 clock=time.monotonic, idle_s=IDLE_S, tick=TICK_S, stall_s=STALL_S):
        self.deliver, self.show = deliver, show
        self.mic_factory = mic
        self.stt = stt if stt is not None else Stt()
        self.aec = aec if aec is not None else EchoCancel()
        self.speaker = speaker
        self.clock, self.idle_s = clock, idle_s
        self.on = False
        self.lang = None          # the conversation's language, once known
        self.with_aec = False
        self.mic = None
        self.thread = None
        self.lock = threading.Lock()
        self.paused = threading.Event()
        self.barged = threading.Event()   # the person spoke over the answer (this turn)
        self.last = clock()
        self.sentences = Sentences()
        self.busy_turn = False
        self.cued = False
        self.stopped_why = None
        self.tick, self.stall_s = tick, stall_s
        self.reading_since = None  # when the listener started waiting for the frame it waits for
        self.halting = None        # off asked from a signal handler (halt): done by the threads
        self.echoes = 0            # utterances dropped as the assistant's own voice
        self.vad_in_speech = False

    # on and off
    def start(self):
        """Turns it on. (ok, message)."""
        if self.on:
            return True, "already on"
        if not self.stt.available():
            if os.path.exists(voice.WHISPER) and not os.path.exists(WHISPER_SERVER):
                return False, "it needs a newer OSYR image (whisper-server is missing): /update"
            return False, "speech recognition is not installed"
        if not self.stt.start():
            self.stt.stop()
            return False, "speech recognition did not start"
        self.with_aec, aec_failed = False, False
        if self.aec.available():
            self.with_aec = self.aec.start()
            aec_failed = not self.with_aec
        if self.speaker is None:
            self.speaker = Speaker()
        # (every time: a mode turned on again with or without the canceller speaks to the right place)
        self.speaker.target = AEC_SINK if self.with_aec else None
        self.speaker.on_cut_outside = self.barged.set
        try:
            self.mic = (self.mic_factory or microphone)(AEC_SOURCE if self.with_aec else None)
        except OSError as e:
            self.stt.stop()
            self.aec.stop()
            return False, f"the microphone could not be opened ({e})"
        self.on, self.last, self.stopped_why, self.halting = True, self.clock(), None, None
        self.reading_since, self.vad_in_speech = None, False
        self.lang = self.lang or (voice.prefs().get("language") if isinstance(voice.prefs().get("language"), str) else None)
        self.paused.clear()
        self._mark(True)
        self.thread = threading.Thread(target=self._listen, daemon=True)
        self.thread.start()
        threading.Thread(target=self._watch, daemon=True).start()
        if self.with_aec:
            return True, "with echo cancellation"
        if aec_failed:
            return True, "WITHOUT echo cancellation: the echo canceller did not start; speak up to interrupt"
        return True, "WITHOUT echo cancellation: speak up to interrupt"

    def halt(self, why="off"):
        """Off, from a signal handler: no lock, no print, no waiting. Only a flag and a signal to the
        microphone process; the listener (its stream ends) and the chat's main loop do the rest."""
        self.halting = why
        mic = self.mic
        pid = getattr(mic, "pid", None)
        try:
            if isinstance(pid, int) and pid > 0:
                os.kill(pid, signal.SIGTERM)
            elif mic is not None:
                mic.terminate()
        except OSError:
            pass

    def stop(self, why="off"):
        with self.lock:
            if not self.on:
                return
            self.on, self.stopped_why = False, why
        if self.mic:
            try:
                self.mic.terminate()
            except OSError:
                pass
        if self.speaker:
            self.speaker.cut()
        self.stt.stop()
        self.aec.stop()
        self._mark(False)
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(3)

    def _mark(self, on):
        f = state_file()
        try:
            if on:
                os.makedirs(os.path.dirname(f), exist_ok=True)
                with open(f, "w") as out:
                    out.write(str(os.getpid()))
            else:
                os.unlink(f)
        except OSError:
            pass
        voice.refresh_bar()

    # listening
    AEC_GONE = ("[conversation mode off: the echo canceller stopped, so the microphone is closed rather "
                "than used without it; /talk turns it on again]")

    def _aec_died(self):
        alive = getattr(self.aec, "alive", None)
        return self.with_aec and alive is not None and not alive()

    def _watch(self):
        """On a clock, not on frames: off after idle_s without speech, when the microphone gives
        nothing while it is read (pw-record stalled), and when the echo canceller dies (the
        microphone would no longer be the cancelled one). Always saying why."""
        while self.on:
            time.sleep(self.tick)
            if not self.on or self.halting:
                return
            now = self.clock()
            speaking = bool(self.speaker and self.speaker.busy())
            if not self.vad_in_speech and not speaking and not self.busy_turn and not self.paused.is_set() \
                    and now - self.last > self.idle_s:
                self.show("[conversation mode off: five minutes without speech]")
                self.stop("idle")
                return
            if self._aec_died():
                self.show(self.AEC_GONE)
                self.stop("echo canceller")
                return
            since = self.reading_since
            if since is not None and now - since > self.stall_s:
                self.show("[conversation mode off: the microphone stopped giving sound]")
                self.stop("microphone")
                return

    def _listen(self):
        vad = Vad(aec=self.with_aec)
        stream = self.mic.stdout
        while self.on:
            self.reading_since = self.clock()
            frame = stream.read(FRAME_BYTES)
            self.reading_since = None
            if not frame or len(frame) < FRAME_BYTES:
                if self.halting:
                    self.stop(self.halting)  # (Super+Alt+Space: the chat says it)
                elif self.on:
                    if self._aec_died():
                        self.show(self.AEC_GONE)
                        self.stop("echo canceller")
                    else:
                        self.show("[conversation mode off: the microphone stopped]")
                        self.stop("microphone")
                return
            if self.paused.is_set():
                vad = Vad(aec=self.with_aec)  # a question waits for a key: nothing heard counts
                self.last = self.clock()
                continue
            speaking = bool(self.speaker and self.speaker.busy())
            ev = vad.feed(frame, speaking)
            self.vad_in_speech = vad.in_speech()
            if ev is None:
                if not vad.in_speech() and not speaking and not self.busy_turn and \
                        self.clock() - self.last > self.idle_s:
                    self.show("[conversation mode off: five minutes without speech]")
                    self.stop("idle")
                    return
                continue
            kind, pcm = ev
            self.last = self.clock()
            if kind == "start" and (speaking or self.busy_turn):
                self.barge_in()
            elif kind == "end":
                self._heard(pcm)

    def barge_in(self):
        """The person speaks over the assistant: its voice stops now; the answer being written
        stops at its next piece (feed() raises BargeIn; the agent's core asks the UI's interrupted() between steps)."""
        if self.speaker:
            self.speaker.cut()
        self.barged.set()

    def _heard(self, pcm):
        said = self.speaker.said_lately() if self.speaker and hasattr(self.speaker, "said_lately") else []
        try:
            text, lang = self.transcribe(pcm)
        except (OSError, RuntimeError, ValueError) as e:
            self.show(f"[conversation: could not understand ({e})]")
            return
        if not text or not self.on or self.halting:
            return  # (heard while the mode was being turned off: dropped)
        if echo_of(text, said):
            self.echoes += 1  # its own voice, heard back (no echo canceller, or one that let it through)
            return
        self.deliver(text, lang)

    def transcribe(self, pcm):
        """(text, language). Once the conversation's language is known it is given to whisper
        (faster, and a short "sí" is not taken for English). A short utterance before that is read
        in the language the person usually speaks (where whisper's guess fails: voice.py); the
        first long one is detected and sets the conversation's language."""
        seconds = len(pcm) / (2 * RATE)
        if self.lang:
            return self.stt.transcribe(pcm, self.lang)
        if seconds < voice.SHORT:
            return self.stt.transcribe(pcm, voice.usual_language())
        text, lang = self.stt.transcribe(pcm, "auto")
        if lang:
            self.lang = lang
        return text, lang or voice.usual_language()

    # speaking
    def speech_lang(self, lang=None):
        return (lang or self.lang or voice.usual_language())[:2]

    def begin_turn(self):
        self.barged.clear()
        self.busy_turn, self.cued = True, False
        self.sentences = Sentences()

    def end_turn(self):
        self.busy_turn = False
        self.last = self.clock()

    def interrupted(self):
        return self.barged.is_set()

    def feed(self, piece, lang=None):
        """A piece of the answer as it streams: whole sentences go to the speaker."""
        if self.barged.is_set():
            raise BargeIn
        for s in self.sentences.feed(piece):
            self.speaker.say(s, self.speech_lang(lang))

    def flush(self, lang=None):
        for s in self.sentences.flush():
            if not self.barged.is_set():
                self.speaker.say(s, self.speech_lang(lang))

    def discard(self):
        """What was half written is not said (an answer cut off, a tool call that follows)."""
        self.sentences = Sentences()

    def say(self, text, lang=None):
        """A whole text (an answer that did not stream, a notice), sentence by sentence."""
        cut = Sentences()
        for s in cut.feed(text) + cut.flush():
            self.speaker.say(s, self.speech_lang(lang))

    def cue(self, lang=None):
        """'One moment', once per turn, when a tool takes long."""
        if self.cued or self.barged.is_set() or not self.on:
            return
        self.cued = True
        self.speaker.say(words(self.speech_lang(lang), "cue"), self.speech_lang(lang))

    def ask_aloud(self, question, lang=None):
        """A question that needs a yes is read aloud and answered by key only (a yes by voice
        is not taken): listening pauses until it is answered."""
        self.paused.set()
        cut = Sentences()
        for s in cut.feed(question) + cut.flush():
            self.speaker.say(s, self.speech_lang(lang))
        self.speaker.say(words(self.speech_lang(lang), "confirm"), self.speech_lang(lang))

    def resume(self):
        self.paused.clear()
        self.last = self.clock()
