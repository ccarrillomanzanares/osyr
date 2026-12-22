#!/usr/bin/env python3
"""OSYR — push to talk (Super+Space, Super+Ctrl+Space, the chat's /voice: osyr/ptt.py, osyr/voice.py,
osyr-voice) with a fake recorder and a fake asr-server (llama.cpp's server for speech): no microphone, no model.

Usage: tests/ptt_cases.py     prints the cases that fail; exit code 1 if any.

  timing-*    the time held against the audio kept, the recorder's first audio, all in tools.log
  file-*      each press's WAV under its own name: a new press never writes over one being understood
  queue-*     one transcription at a time, and the person told when theirs waits
  one-*       one recording at a time; a recording whose release was lost is dropped at the next press
  lang-*      the language: the one set, else read without one and the words decide; Catalan is refused plainly
  cpu-*       the recogniser on all cores but one, at nice 4 (talk.STT_NICE: not under osyr-llama's 5)
  server-*    asr-server started at the key press, used at the release, kept warm, ended idle;
              conversation mode's own server used when it runs; one of its own for a reading when none can be had
  speak-*     OSYR does not speak into a recording
  inbox-*     words said while the chat was busy are not overwritten by the next ones
  chat-*      the chat's /voice: the same rules, and its chat.log line
  anywhere-*  osyr-voice start signals the window in front; osyr-voice ask (Super+A) with and without a chat
"""
import array
import contextlib
import math
import glob
import io
import importlib.machinery
import importlib.util
import json
import os
import shutil
import socketserver
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
VOICE_BIN = os.path.join(OVERLAY, "usr", "bin", "osyr-voice")
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-ptt-"))
RUN = os.path.join(TMP, "run")
STATE = os.path.join(TMP, "state")
BIN = os.path.join(TMP, "bin")
MODELS = os.path.join(TMP, "models")
for d in (RUN, STATE, BIN, MODELS, os.path.join(TMP, "home")):
    os.makedirs(d, mode=0o700, exist_ok=True)
os.environ.update(HOME=os.path.join(TMP, "home"), XDG_STATE_HOME=STATE, XDG_RUNTIME_DIR=RUN,
                  XDG_CONFIG_HOME=os.path.join(TMP, "home", ".config"), LANG="es_ES.UTF-8", OSYR_LIB=LIB,
                  PATH=BIN + os.pathsep + os.environ["PATH"], OSYR_VOICE_BIN=os.path.join(BIN, "voice-wrapper.py"))
sys.path.insert(0, LIB)
from osyr import ptt, talk, trace, voice  # noqa: E402

# The real server gets a clean environment (talk.asr_env): in this process the doubles' FAKE_* settings, which the
# cases change as they go, are added to it (the double started by osyr-voice reads them from its parent)
_real_env = talk.asr_env
talk.asr_env = lambda: dict(_real_env(), **{k: v for k, v in os.environ.items() if k.startswith("FAKE_")})

bad, names = [], []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def write(path, text, mode=0o755):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)


# --- The doubles ----------------------------------------------------------------------------

# pw-dump: one microphone, the default one (osyr/micpick.py decides which microphone push to talk records)
write(os.path.join(BIN, "pw-dump"), """#!/bin/sh
echo '[{"id": 40, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "alsa_input.test-mic", "media.class": "Audio/Source", "node.description": "Test Mic"}}}]'
""")

# pw-record: its first audio after FAKE_PW_DELAY s, then 16 kHz mono 16-bit in real time until SIGINT
write(os.path.join(BIN, "pw-record"), f"""#!{sys.executable}
import os, signal, struct, sys, time
out = sys.argv[-1]
stop = []
signal.signal(signal.SIGINT, lambda *a: stop.append(1))
owner = int(os.environ.get("OSYR_TEST_OWNER", "0"))
def orphaned():
    # the suite that started this double is gone (killed, timed out): do not outlive it
    try:
        return bool(owner) and (os.kill(owner, 0) or open("/proc/%d/stat" % owner).read().split(")")[-1].split()[0] == "Z")
    except OSError:
        return bool(owner)
hard_end = time.time() + 600
end = time.time() + float(os.environ.get("FAKE_PW_DELAY", "0"))
silent = os.environ.get("FAKE_PW_SILENT") == "1"   # (a muted microphone: digital zeros)
import math
def voiced(i):   # (0.3 s of quiet, then 0.7 s of a voiced sound, each second: what talk.has_speech takes for a voice)
    return 0 if i % 16000 < 4800 else int(6000 * math.sin(2 * math.pi * 150 * i / 16000) + 2000 * math.sin(2 * math.pi * 300 * i / 16000))
while time.time() < end and not stop:
    time.sleep(0.01)
    if orphaned(): sys.exit(0)
f = open(out, "wb")
f.write(b"RIFF" + struct.pack("<I", 0xffffffff) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16) + b"data" + struct.pack("<I", 0xffffffff))
t0, done = time.time(), 0
while not stop:
    if orphaned() or time.time() > hard_end: break
    due = int((time.time() - t0) * 16000) * 2
    f.write(b"\\0" * (due - done) if silent else b"".join(struct.pack("<h", voiced(i)) for i in range(done // 2, due // 2)))
    f.flush(); done = due
    time.sleep(0.02)
f.close()
""")
# asr-server (llama.cpp's server) on the Unix socket given by --host: /health once its "model" is loaded (FAKE_LOAD_S),
# /v1/audio/transcriptions says FAKE_TEXT ("hola") after FAKE_STT_S; FAKE_STT_ERROR: answers that error instead
write(os.path.join(BIN, "asr-server"), f"""#!{sys.executable}
import json, os, socketserver, sys, time
from http.server import BaseHTTPRequestHandler
# (OSYR starts the real one with a clean environment: the doubles' settings come from the parent's)
env_llama = [k for k in os.environ if k.startswith("LLAMA_ARG")]
try:
    for kv in open("/proc/%d/environ" % os.getppid(), "rb").read().split(b"\\0"):
        k, _, v = kv.decode(errors="replace").partition("=")
        if k.startswith("FAKE_"):
            os.environ.setdefault(k, v)
except OSError:
    pass
a = sys.argv
sock = a[a.index("--host") + 1]
log = os.environ.get("FAKE_LOG") or "/dev/null"
with open(log, "a") as f:
    f.write(json.dumps({{"server": a, "nice": os.nice(0), "pid": os.getpid(), "oom": int(open("/proc/self/oom_score_adj").read()),
                        "env_llama": env_llama}}) + "\\n")
time.sleep(float(os.environ.get("FAKE_LOAD_S", "0.3")))
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def address_string(self):
        return "unix"
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        lang = body.split(b'name="language"\\r\\n\\r\\n')[1].split(b"\\r\\n")[0].decode()
        t0 = time.time()
        time.sleep(float(os.environ.get("FAKE_STT_S", "0.3")))
        with open(log, "a") as f:
            f.write(json.dumps({{"request": lang, "bytes": len(body), "path": self.path, "t0": t0, "t1": time.time(),
                                "pid": os.getpid()}}) + "\\n")
        if os.environ.get("FAKE_STT_ERROR"):
            out, code = json.dumps({{"error": {{"message": os.environ["FAKE_STT_ERROR"]}}}}).encode(), 500
        else:
            out, code = json.dumps({{"text": os.environ.get("FAKE_TEXT", "hola")}}).encode(), 200
        self.send_response(code); self.send_header("Content-Length", str(len(out))); self.end_headers()
        self.wfile.write(out)
class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
S(sock, H).serve_forever()
""")
# osyr-voice with the doubles' paths (and the keeper started by ensure_server goes through it too)
write(os.path.join(BIN, "voice-wrapper.py"), f"""#!{sys.executable}
import os, runpy, sys
sys.path.insert(0, os.environ["OSYR_LIB"])
from osyr import ptt, voice
voice.MODEL_DIR = {MODELS!r}
ptt.SERVER = os.path.join({BIN!r}, "asr-server")
if os.environ.get("FAKE_KEEPER", "1") != "1":
    ptt.ensure_server = lambda: None   # (no keeper: each reading starts a server of its own)
ptt.IDLE_S = float(os.environ.get("FAKE_IDLE_S", "300"))
import time
time.sleep(float(os.environ.get("FAKE_DELAY_START", "0")))
sys.argv = [{VOICE_BIN!r}] + sys.argv[1:]
runpy.run_path({VOICE_BIN!r}, run_name="__main__")
""")
write(os.path.join(BIN, "busctl"), f'#!/bin/sh\necho "$@" >> {TMP}/notified\n')
for name in ("cohere-transcribe-2.0-nano-Q4_K_M.gguf", "mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf"):
    with open(os.path.join(MODELS, name), "wb") as f:
        f.write(b"x")
FAKE_LOG = os.path.join(TMP, "fake.log")
os.environ["FAKE_LOG"] = FAKE_LOG


def fake_log():
    try:
        with open(FAKE_LOG) as f:
            return [json.loads(ln) for ln in f if ln.strip()]
    except OSError:
        return []


def tools():
    try:
        with open(trace.log_path()) as f:
            return [json.loads(ln) for ln in f]
    except OSError:
        return []


def notified():
    try:
        return open(os.path.join(TMP, "notified")).read()
    except OSError:
        return ""


def keepers():
    """This run's `osyr-voice serve` processes: found by their environment (this run's FAKE_LOG), not by
    their command line, which osyr/procname.py rewrites to "<osyr-voice's path> serve" whenever that fits
    in the original one (it did from ~/osyr, not from a longer worktree path)."""
    out, mark = [], f"FAKE_LOG={FAKE_LOG}".encode()
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                argv = open(f"/proc/{d}/cmdline", "rb").read().split(b"\0")
                env = open(f"/proc/{d}/environ", "rb").read().split(b"\0")
            except OSError:
                continue
            if (b"serve" in argv and mark in env and os.path.basename(argv[0]) != b"sh"
                    and not any(a.endswith(b"asr-server") for a in argv)):
                out.append(int(d))
    return out


def stop_keepers():
    for pid in keepers():
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    end = time.time() + 5
    while keepers() and time.time() < end:
        time.sleep(0.05)


def reset(**env):
    """A clean runtime folder and logs; env: the doubles' settings for this case."""
    stop_keepers()
    for name in ("osyr/voice.pid", "osyr/voice.press", "osyr/voice.wav", "notified"):
        for base in (RUN, TMP):
            try:
                os.unlink(os.path.join(base, name))
            except OSError:
                pass
    try:   # (the chat's pidfile is in the hidden runtime folder now: a fake chat started before the reset keeps it)
        pinned = open(voice.paths()["chat"]).read()
    except OSError:
        pinned = None
    shutil.rmtree(os.path.join(RUN, "osyr"), ignore_errors=True)
    if pinned is not None:
        voice.private_dir()
        with open(voice.paths()["chat"], "w") as f:
            f.write(pinned)
    shutil.rmtree(STATE, ignore_errors=True)
    for f in glob.glob(os.path.join(RUN, "osyr", "voice-*.wav")) + [FAKE_LOG]:
        try:
            os.unlink(f)
        except OSError:
            pass
    for name in ("osyr/voice.released",):
        try:
            os.unlink(os.path.join(RUN, name))
        except OSError:
            pass
    for k in ("FAKE_PW_DELAY", "FAKE_STT_S", "FAKE_LOAD_S", "FAKE_KEEPER", "FAKE_IDLE_S", "FAKE_DELAY_START",
              "FAKE_TEXT", "FAKE_STT_ERROR", "FAKE_PW_SILENT"):
        os.environ.pop(k, None)
    os.environ.update({k: str(v) for k, v in env.items()})


def osyr_voice(*args, wait=True, env=None):
    argv = [sys.executable, "-I", os.path.join(BIN, "voice-wrapper.py"), *args]
    env = dict(os.environ, **(env or {}))
    if wait:
        return subprocess.run(argv, capture_output=True, text=True, timeout=120, env=env)
    return subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env)


def last(tool):
    got = [e for e in tools() if e["tool"] == tool]
    return got[-1] if got else {}


def number(detail, label):
    """The seconds after `label` in a tools.log detail ("held 2.1 s" -> 2.1), or None."""
    import re
    m = re.search(rf"\b{label} ([0-9.]+) s", detail or "")
    return float(m.group(1)) if m else None


# --- The cases ------------------------------------------------------------------------------

def timing_cases():
    reset(FAKE_PW_DELAY=0.4, FAKE_KEEPER=0)
    r = osyr_voice("start")
    start = last("voice start")
    first = number(start.get("detail"), "first audio")
    check("timing-start-ok", r.returncode == 0 and start.get("code") == "OK", (start, r.stderr[-300:]))
    check("timing-first-audio", first is not None and 0.35 <= first <= 1.0, start)
    check("timing-key-to-recorder", number(start.get("detail"), "key to recorder") is not None, start)
    time.sleep(2.0)
    osyr_voice("stop")
    stop = last("voice stop")
    d = stop.get("detail", "")
    held, audio = number(d, "held"), number(d, "audio")
    check("timing-stop-ok", stop.get("code") in ("OK", "NO_CHAT") and "stt own" in d and "lang es" in d, stop)
    # held from the recorder's start: the 0.4 s it took to write anything are what is missing
    check("timing-held-vs-audio", held is not None and audio is not None and 2.2 <= held <= 3.5
          and 0.2 <= held - audio <= 0.8, stop)
    check("timing-to-text", number(d, "to text") is not None and number(d, "queued") == 0.0, stop)
    check("timing-release-to-stop", number(d, "release to stop") is not None, stop)
    check("timing-no-words", "hola" not in json.dumps(tools()), tools())


def file_cases():
    """A press while the one before is being understood records a new file; the old one stays whole."""
    reset(FAKE_KEEPER=0, FAKE_STT_S=3.0)
    osyr_voice("start")
    time.sleep(1.0)
    first = osyr_voice("stop", wait=False)
    time.sleep(0.6)  # (it is being understood now)
    osyr_voice("start")
    time.sleep(1.0)
    second = osyr_voice("stop", wait=False)
    first.wait(60), second.wait(60)
    runs = [e for e in fake_log() if "request" in e]
    check("file-two-runs", len(runs) == 2, runs)
    # (each press its own WAV, read whole: about a second of audio each, none cut by the next press)
    check("file-not-overwritten", all(e["bytes"] > 16000 * 2 * 0.6 for e in runs), runs)
    check("file-removed", not glob.glob(os.path.join(RUN, "osyr", "voice-*.wav")),
          glob.glob(os.path.join(RUN, "osyr", "voice-*.wav")))
    # one at a time: the second reading started after the first ended, and the person was told
    if len(runs) == 2:
        a, b = sorted(runs, key=lambda e: e["t0"])
        check("queue-one-at-a-time", b["t0"] >= a["t1"] - 0.05, (a["t0"], a["t1"], b["t0"]))
    check("queue-told", "Still understanding" in notified(), notified())
    # (the second release came about 1.6 s into the first's 3 s of reading: it waited about 1.4 s)
    queued = sorted(number(e.get("detail"), "queued") or 0 for e in tools() if e["tool"] == "voice stop")
    check("queue-traced", len(queued) == 2 and queued[0] == 0.0 and queued[1] >= 0.5, tools())


def one_cases():
    reset(FAKE_KEEPER=0)
    osyr_voice("start")
    osyr_voice("start")
    check("one-recording-refused", last("voice start").get("code") == "ALREADY_RECORDING", tools())
    recorders = [d for d in os.listdir("/proc") if d.isdigit() and
                 os.path.join(BIN, "pw-record").encode() in _cmd(d)]
    check("one-recorder-running", len(recorders) == 1, recorders)
    # its release never came: two minutes later the next press drops it and records anew
    info = ptt.press_info()
    info["t0"] -= ptt.LOST_S + 5
    with open(ptt.press_path(), "w") as f:
        json.dump(info, f)
    old = voice.recording()
    osyr_voice("start")
    s = last("voice start")
    check("one-lost-release-dropped", s.get("code") == "OK" and "release was lost" in s.get("detail", "")
          and voice.recording() and voice.recording() != old, (s, old, voice.recording()))
    osyr_voice("stop")


def _cmd(pid):
    try:
        return open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ")
    except OSError:
        return b""


def voiced(i):
    """The fake recorder's sound: 0.3 s of quiet, then 0.7 s of a voiced sound (150 Hz and its octave), each second."""
    return 0 if i % 16000 < 4800 else int(6000 * math.sin(2 * math.pi * 150 * i / 16000)
                                          + 2000 * math.sin(2 * math.pi * 300 * i / 16000))


def clip(seconds, silent=False):
    """A recording of that length: the voiced sound, or digital zeros (a muted microphone)."""
    path = os.path.join(TMP, f"clip-{seconds}-{silent}.wav")
    n = int(16000 * seconds)
    with wave.open(path, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"\0\0" * n if silent else array.array("h", (voiced(i) for i in range(n))).tobytes())
    return path


def in_process(fn):
    """fn() with voice.py pointed at the doubles (no keeper: a server of its own per reading), its prefs as given."""
    saved = (voice.MODEL_DIR, ptt.SERVER, ptt.LOAD_WAIT)
    voice.MODEL_DIR, ptt.SERVER = MODELS, os.path.join(BIN, "asr-server")
    try:
        return fn()
    finally:
        voice.MODEL_DIR, ptt.SERVER, ptt.LOAD_WAIT = saved


def langs():
    return [e["request"] for e in fake_log() if "request" in e]


def lang_cases():
    reset(FAKE_STT_S=0, FAKE_LOAD_S=0)
    saved = voice.prefs
    try:
        # set: always given, also for a long clip; over 30 s it goes in pieces, each in that language
        voice.prefs = lambda: {"language": "es"}
        in_process(lambda: voice.transcribe(clip(8.0)))
        in_process(lambda: voice.transcribe(clip(40.0)))
        check("lang-set-long", langs() == ["es", "es", "es"], langs())
        # none set: read without a language; words that are clearly English make it English
        voice.prefs = lambda: {}
        os.environ["LANG"] = "es_ES.UTF-8"
        os.environ["FAKE_TEXT"] = "what is the weather like in Madrid today"
        text, lang = in_process(lambda: voice.transcribe(clip(4.0)))
        check("lang-auto-guessed", lang == "en" and langs()[-1] == "", (lang, langs()))
        # ...a short command says nothing clear: the system's
        os.environ["FAKE_TEXT"] = "volumen cincuenta"
        text, lang = in_process(lambda: voice.transcribe(clip(4.0)))
        check("lang-system", lang == "es" and langs()[-1] == "", (lang, langs()))
        # under voice.SHORT_HINT_S: read in the expected language (the system's), not without one
        text, lang = in_process(lambda: voice.transcribe(clip(2.0)))
        check("lang-short-given-expected", lang == "es" and langs()[-1] == "es", (lang, langs()))
        # Spanish that the word lists once took for Catalan ("va"): read, never refused
        os.environ["FAKE_TEXT"] = "Va a ser difícil, ella va al mercado"
        try:
            text, lang = in_process(lambda: voice.transcribe(clip(4.0)))
        except voice.LanguageNotHeard as e:
            text, lang = None, f"refused {e.lang}"
        check("lang-spanish-va-not-refused", text and lang == "es", (text, lang))
        os.environ.pop("FAKE_TEXT")
        # set wins over the system's and over the last one heard
        voice.prefs = lambda: {"language": "es", "heard": "en"}
        text, lang = in_process(lambda: voice.transcribe(clip(2.0)))
        check("lang-set-wins", lang == "es" and langs()[-1] == "es", langs())
        # a language given by the caller (the self-test's "en") is used as it is
        text, lang = in_process(lambda: voice.transcribe(clip(2.0), "en"))
        check("lang-given", lang == "en" and langs()[-1] == "en", langs())
        # Catalan: set, or the system's with none set: refused plainly, nothing read
        n = len(langs())
        for prefs, env in (({"language": "ca"}, "es_ES.UTF-8"), ({}, "ca_ES.UTF-8")):
            voice.prefs = lambda p=prefs: p
            os.environ["LANG"] = env
            try:
                in_process(lambda: voice.transcribe(clip(2.0)))
                got = None
            except voice.LanguageNotHeard as e:
                got = e.lang
            check(f"lang-catalan-refused-{'set' if prefs else 'system'}", got == "ca" and len(langs()) == n, (got, langs()))
        check("lang-catalan-line", "català" in voice.not_heard_line("ca") and "Catalan" in voice.not_heard_line("en")
              and all(voice.not_heard_line(x) for x in ("es", "fr", "de", "it", "pt")), voice.NOT_HEARD_LINE)
        # detect mode: words clearly Catalan are refused too (not given as Spanish)
        voice.prefs = lambda: {"detect": "on"}
        os.environ["LANG"] = "es_ES.UTF-8"
        os.environ["FAKE_TEXT"] = "aquesta és la meva casa i això és molt bonic amb els amics"
        try:
            in_process(lambda: voice.transcribe(clip(3.0)))
            got = None
        except voice.LanguageNotHeard as e:
            got = e.lang
        check("lang-detect-catalan-refused", got == "ca", got)
    finally:
        voice.prefs = saved
        os.environ["LANG"] = "es_ES.UTF-8"
        os.environ.pop("FAKE_TEXT", None)
        with contextlib.suppress(OSError):
            os.unlink(voice.PREFS)   # (a language heard clearly is kept there: not for the next cases)


def silence_cases():
    """A muted microphone (digital zeros) is never sent to the recogniser: Cohere invents a sentence for it."""
    reset(FAKE_STT_S=0, FAKE_LOAD_S=0)
    saved = voice.prefs
    voice.prefs = lambda: {}
    try:
        for secs in (1.2, 3.0, 40.0):
            n = len(langs())
            text, lang = in_process(lambda: voice.transcribe(clip(secs, silent=True)))
            check(f"silence-not-read-{secs:g}s", text == "" and len(langs()) == n, (text, langs()))
        # ...and a heard language is never saved from it
        check("silence-saves-nothing", "heard" not in voice.prefs() and not os.path.exists(voice.PREFS)
              or "heard" not in json.load(open(voice.PREFS)), voice.PREFS)
        # 40 s: one voiced piece of 30 s and a silent one: one request only
        n = len(langs())
        path = os.path.join(TMP, "half-silent.wav")
        with wave.open(path, "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
            w.writeframes(array.array("h", (voiced(i) for i in range(16000 * 12))).tobytes() + b"\0\0" * (16000 * 31))
        voice.prefs = lambda: {"language": "es"}
        in_process(lambda: voice.transcribe(path))
        check("silence-piece-skipped", len(langs()) == n + 1, langs()[n:])
    finally:
        voice.prefs = saved
    # push to talk with a muted microphone: nothing heard, nothing sent
    reset(FAKE_PW_SILENT=1, FAKE_LOAD_S=0.1, FAKE_STT_S=0.1)
    osyr_voice("start")
    time.sleep(1.5)
    osyr_voice("stop")
    s = last("voice stop")
    check("silence-ptt-nothing-heard", s.get("code") == "NOTHING_HEARD" and not any("request" in e for e in fake_log()),
          (s, fake_log()))


def cpu_cases():
    reset(FAKE_STT_S=0, FAKE_LOAD_S=0)
    os.environ["LLAMA_ARG_UI_MCP_PROXY"] = "1"   # (the session's: never reaches the server)
    try:
        in_process(lambda: voice.transcribe(clip(2.0), "es"))
    finally:
        os.environ.pop("LLAMA_ARG_UI_MCP_PROXY")
    run = [e for e in fake_log() if "server" in e][-1]
    argv = run["server"]
    threads = argv[argv.index("-t") + 1]
    check("cpu-threads", threads == str(max(1, min(4, (os.cpu_count() or 1) - 1))), argv)
    check("cpu-nice", run["nice"] == min(19, os.nice(0) + ptt.NICE), (run["nice"], os.nice(0)))
    from osyr import talk
    check("cpu-nice-as-talk", ptt.NICE == talk.STT_NICE == 4, (ptt.NICE, talk.STT_NICE))
    check("cpu-oom-first", run.get("oom") == talk.STT_OOM_ADJ == 500, run)
    check("cpu-server-hardened", all(x in argv for x in ("--no-webui", "--no-slots", "--offline"))
          and argv[argv.index("--host") + 1].endswith(".sock") and "--mmproj" in argv and not run["env_llama"], run)
    def gone(pid):
        try:
            return open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] == "Z"
        except OSError:
            return True
    check("cpu-own-server-ended", not os.path.exists(argv[argv.index("--host") + 1]) and wait_for(lambda: gone(run["pid"]), 5),
          run)
    # an error of the recogniser is raised (and so shown and traced by the callers), never swallowed
    os.environ["FAKE_STT_ERROR"] = "the model failed"
    try:
        in_process(lambda: voice.transcribe(clip(2.0), "es"))
        got = None
    except RuntimeError as e:
        got = str(e)
    finally:
        os.environ.pop("FAKE_STT_ERROR")
    check("cpu-error-raised", got and "asr-server: HTTP 500" in got and "the model failed" in got, got)


def wait_for(cond, limit=10):
    end = time.time() + limit
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def server_cases():
    # Loaded while the key is held: the release finds it ready
    reset(FAKE_LOAD_S=0.8, FAKE_STT_S=0.2)
    osyr_voice("start")
    check("server-started-at-press", wait_for(lambda: keepers()), "no keeper")
    time.sleep(1.5)
    osyr_voice("stop")
    stop = last("voice stop")
    log = fake_log()
    # (no language set, under voice.SHORT_HINT_S: read in the system's)
    check("server-used", "stt warm" in stop.get("detail", "") and any(e.get("request") == "es" for e in log),
          (stop, log))
    check("server-only-one", len([e for e in log if "server" in e]) == 1, log)
    started = [e for e in log if "server" in e]
    check("server-nice-threads", started and started[0]["nice"] >= os.nice(0) + ptt.NICE
          and started[0]["server"][started[0]["server"].index("-t") + 1] == str(ptt.threads()), started)
    # A second press keeps the same one
    osyr_voice("start")
    time.sleep(0.8)
    osyr_voice("stop")
    check("server-kept", len([e for e in fake_log() if "server" in e]) == 1 and len(keepers()) == 1,
          (fake_log(), keepers()))
    check("server-second-warm", "stt warm" in last("voice stop").get("detail", ""), last("voice stop"))

    # Pressed and released at once while the model still loads: waits for it rather than loading it twice
    reset(FAKE_LOAD_S=1.5, FAKE_STT_S=0.1)
    osyr_voice("start")
    time.sleep(0.8)
    osyr_voice("stop")
    d = last("voice stop").get("detail", "")
    check("server-waited-for-load", "stt loaded" in d and len([e for e in fake_log() if "server" in e]) == 1,
          (d, fake_log()))

    # Ended after IDLE_S without a press, and traced
    reset(FAKE_LOAD_S=0.1, FAKE_IDLE_S=1.5)
    osyr_voice("start")
    time.sleep(0.8)
    osyr_voice("stop")
    check("server-idle-end", wait_for(lambda: not keepers(), 8), keepers())
    srv = last("voice server")
    check("server-idle-traced", srv.get("event") == "ok" and "end idle" in srv.get("detail", "")
          and f"nice {ptt.NICE}" in srv.get("detail", ""), srv)
    check("server-socket-removed", not os.path.exists(ptt.sock_path()))

    # Conversation mode's server, when it runs, is used (no second model in memory)
    reset(FAKE_LOAD_S=0)
    os.makedirs(os.path.join(RUN, "osyr"), mode=0o700, exist_ok=True)
    talk_sock = os.path.join(RUN, "osyr", "asr-4242-1.sock")
    srv = subprocess.Popen([os.path.join(BIN, "asr-server"), "-m", "x", "--host", talk_sock])
    try:
        wait_for(lambda: ptt.healthy(talk_sock))
        osyr_voice("start")
        time.sleep(0.8)
        osyr_voice("stop")
        check("server-talk-no-second", not keepers() and not os.path.exists(ptt.sock_path()), keepers())
        check("server-talk-used", "stt talk" in last("voice stop").get("detail", "")
              and any("request" in e for e in fake_log()), (last("voice stop"), fake_log()))
    finally:
        srv.terminate()
        srv.wait()

    # No keeper (it could not be started): a server of its own for the reading, ended after it
    reset(FAKE_KEEPER=0, FAKE_LOAD_S=0.1)
    osyr_voice("start")
    time.sleep(0.8)
    osyr_voice("stop")
    check("server-missing-own", "stt own" in last("voice stop").get("detail", "")
          and any("request" in e for e in fake_log()) and not keepers(), (last("voice stop"), fake_log()))

    # A server that dies in the middle: a server of its own still gives the text
    reset(FAKE_LOAD_S=0.1)
    osyr_voice("start")
    time.sleep(0.8)
    for e in fake_log():
        if "pid" in e:
            os.kill(e["pid"], 9)
    # (the keeper notices within a moment and removes the socket; a request made before that fails over)
    osyr_voice("stop")
    s = last("voice stop")
    check("server-died-own", s.get("code") in ("OK", "NO_CHAT") and "stt own" in s.get("detail", "")
          and len([e for e in fake_log() if "server" in e]) == 2, (s, fake_log()))
    check("server-died-traced", wait_for(lambda: last("voice server").get("code") == "SERVER_DIED", 8),
          last("voice server"))
    stop_keepers()


def speak_cases():
    reset()
    sleeper = subprocess.Popen(["sleep", "30"])
    try:
        voice.private_dir()
        voice.write_private(voice.paths()["pid"], str(sleeper.pid))
        spawned = []
        saved = voice.subprocess.Popen
        voice.subprocess.Popen = lambda *a, **k: spawned.append(a) or saved(["true"])
        try:
            r = voice.speak("Hola, ¿qué tal?", "es")
        finally:
            voice.subprocess.Popen = saved
        check("speak-not-into-recording", r is None and not spawned, spawned)
        check("speak-skip-traced", last("voice speak").get("code") == "VOICE_MIC_OPEN", tools())
    finally:
        sleeper.kill()
        sleeper.wait()
        os.unlink(voice.paths()["pid"])


def inbox_cases():
    reset()
    chat = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)", "osyr-chat"])
    try:
        # (voice.alive() wants a process called osyr-chat: a copy of python under that name)
        exe = os.path.join(TMP, "osyr-chat")
        shutil.copy(sys.executable, exe)
        chat.kill()
        chat.wait()
        chat = subprocess.Popen([exe, "-c", "import signal, time; signal.signal(signal.SIGUSR1, lambda *a: None); "
                                 "time.sleep(30)"])
        time.sleep(0.3)
        voice.private_dir()
        with open(voice.paths()["chat"], "w") as f:
            f.write(str(chat.pid))
        ok1 = voice.deliver("pon el volumen al cincuenta", "es")
        ok2 = voice.deliver("y apaga la wifi", "es")
        data = json.load(open(voice.paths()["inbox"]))
        check("inbox-kept", ok1 and ok2 and data["text"] == "pon el volumen al cincuenta y apaga la wifi", data)
    finally:
        chat.kill()
        chat.wait()


def chat_cases():
    reset(FAKE_PW_DELAY=0.2, FAKE_KEEPER=0, FAKE_STT_S=0.1)
    loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "usr", "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
    loader.exec_module(chat)
    logged = []
    chat.dbg = lambda event, **kw: logged.append((event, kw))
    saved_input = chat.input if hasattr(chat, "input") else None
    import builtins
    real_input = builtins.input
    builtins.input = lambda prompt="": time.sleep(1.5) or ""
    saved = (voice.MODEL_DIR, ptt.SERVER, ptt.ensure_server)
    voice.MODEL_DIR, ptt.SERVER, ptt.ensure_server = MODELS, os.path.join(BIN, "asr-server"), lambda: None
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            text, lang = chat.record_until_enter()
        ev = [kw for e, kw in logged if e == "voice"]
        check("chat-voice-text", text == "hola" and lang == "es", (text, lang))
        check("chat-voice-timing", ev and ev[-1].get("code") == "OK" and ev[-1].get("held_s")
              and ev[-1].get("first_s") and ev[-1].get("stt") == "own" and "audio_s" in ev[-1], ev)
        check("chat-voice-file-removed", not glob.glob(os.path.join(RUN, "osyr", "voice-*.wav")))
        # Super+Space held while /voice is asked: one recording at a time
        osyr_voice("start")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            text, _ = chat.record_until_enter()
        check("chat-voice-one-at-a-time-said", "one recording at a time" in out.getvalue(), out.getvalue())
        ev = [kw for e, kw in logged if e == "voice"]
        check("chat-voice-one-at-a-time", text == "" and ev[-1].get("code") == "ALREADY_RECORDING", ev)
        osyr_voice("stop")
        # /voice with Catalan set: the plain line, nothing sent to the chat, traced
        saved_prefs = voice.prefs
        voice.prefs = lambda: {"language": "ca"}
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                text, lang = chat.record_until_enter()
        finally:
            voice.prefs = saved_prefs
        ev = [kw for e, kw in logged if e == "voice"]
        check("chat-voice-catalan", text == "" and voice.not_heard_line("ca") in out.getvalue()
              and ev[-1].get("code") == "LANGUAGE_NOT_HEARD", (out.getvalue(), ev[-1:]))
    finally:
        builtins.input = real_input
        voice.MODEL_DIR, ptt.SERVER, ptt.ensure_server = saved
        del saved_input


def chat_module():
    loader = importlib.machinery.SourceFileLoader("osyr_chat2", os.path.join(OVERLAY, "usr", "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat2", loader))
    loader.exec_module(chat)
    return chat


QUEUER = """
import os, sys, time
sys.path.insert(0, os.environ["OSYR_LIB"])
from osyr import ptt
with ptt.queue():
    with open(sys.argv[2], "a") as f:
        f.write(sys.argv[1] + "\\n")
    time.sleep(0.4)
"""


def review_cases():
    """The independent review of 8 Dec 2026: one case for each of its findings."""
    # 2. Never ended idle in the middle of a transcription (idle 1 s, a request of 3 s)
    reset(FAKE_LOAD_S=0.1, FAKE_IDLE_S=1.0, FAKE_STT_S=3.0)
    osyr_voice("start")
    time.sleep(0.9)
    osyr_voice("stop")
    d = last("voice stop").get("detail", "")
    check("review-idle-not-mid-request", "stt warm" in d or "stt loaded" in d, (d, tools()))
    check("review-idle-not-mid-request-one-server", len([e for e in fake_log() if "server" in e]) == 1, fake_log())
    # ...and the queue's lock alone keeps it (a transcription waiting on a server of its own, say)
    reset(FAKE_LOAD_S=0.1, FAKE_IDLE_S=0.5)
    osyr_voice("start")
    time.sleep(0.8)
    lock = open(os.path.join(RUN, "osyr", "ptt-transcribe.lock"), "a")
    import fcntl
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        time.sleep(3.0)
        check("review-idle-not-while-queue-held", keepers(), "the keeper ended while a transcription ran")
    finally:
        lock.close()
    check("review-idle-after-queue", wait_for(lambda: not keepers(), 10), keepers())
    osyr_voice("stop")
    stop_keepers()

    # 3. Cold start: a keeper asked for but not yet holding its lock is waited for, not a server of its own
    reset()
    saved = ptt.SERVER, ptt.keeper_running
    try:
        os.makedirs(os.path.join(RUN, "osyr"), mode=0o700, exist_ok=True)
        with open(os.path.join(RUN, "osyr", "ptt-asr.starting"), "w"):
            pass
        ptt.keeper_running = lambda: False
        sock = ptt.sock_path()
        late = threading.Timer(0.7, lambda: subprocess.Popen(
            [os.path.join(BIN, "asr-server"), "-m", "x", "--host", sock], env=dict(os.environ, FAKE_LOAD_S="0")))
        late.start()
        got = ptt.server_socket(wait=10)
        check("review-cold-start-waits", got == (sock, "loaded"), got)
        os.unlink(os.path.join(RUN, "osyr", "ptt-asr.starting"))
        check("review-no-keeper-own", ptt.server_socket(wait=10)[1] in ("warm", "loaded"), "server gone")
    finally:
        ptt.SERVER, ptt.keeper_running = saved
        for e in fake_log():
            if "pid" in e:
                try:
                    os.kill(e["pid"], 9)
                except OSError:
                    pass
    # ...and the keeper takes its lock although a probe holds it for a moment
    reset(FAKE_LOAD_S=0.1)
    os.makedirs(os.path.join(RUN, "osyr"), mode=0o700, exist_ok=True)
    probe = open(os.path.join(RUN, "osyr", "ptt-asr.lock"), "a")
    fcntl.flock(probe, fcntl.LOCK_SH)
    keeper = osyr_voice("serve", wait=False)
    time.sleep(0.4)
    probe.close()
    check("review-keeper-waits-for-probe", wait_for(lambda: any("server" in e for e in fake_log()), 5)
          and keeper.poll() is None, (fake_log(), keeper.poll()))
    keeper.terminate()
    keeper.wait(10)

    # 4. A long /voice recording is not dropped as lost when Super+Space is pressed
    reset(FAKE_KEEPER=0)
    check("review-chat-start", ptt.start(from_key=False), "no /voice recording")
    info = ptt.press_info()
    info["t0"] -= ptt.LOST_S + 60
    with open(ptt.press_path(), "w") as f:
        json.dump(info, f)
    pid = voice.recording()
    osyr_voice("start")
    check("review-chat-recording-kept", last("voice start").get("code") == "ALREADY_RECORDING"
          and voice.recording() == pid, (last("voice start"), pid, voice.recording()))
    wav = ptt.stop(from_key=False)
    ptt.discard(wav)

    # 5. Served in the order they came (four waiting behind one)
    reset()
    order = os.path.join(TMP, "order")
    procs = []
    for i in range(5):
        procs.append(subprocess.Popen([sys.executable, "-I", "-c", QUEUER, str(i), order]))
        time.sleep(0.15)
    for q in procs:
        q.wait(30)
    got = open(order).read().split()
    check("review-queue-in-order", got == ["0", "1", "2", "3", "4"], got)
    check("review-queue-tickets-gone", not glob.glob(os.path.join(RUN, "osyr", "ptt-queue-*")))

    # 6. A short press leaves no voice.wav; nor a WAV that could not be moved
    reset(FAKE_KEEPER=0)
    osyr_voice("start")
    osyr_voice("stop")
    check("review-short-no-wav", last("voice stop").get("code") == "SHORT"
          and not os.path.exists(voice.paths()["wav"]), (last("voice stop"), os.listdir(RUN)))
    ptt.start(from_key=False)
    time.sleep(1.0)
    real = os.replace

    def refuse(a, b, *k, **kw):
        if os.path.basename(str(b)).startswith("voice-"):
            raise OSError(18, "cross-device")
        return real(a, b, *k, **kw)
    ptt.os.replace = refuse
    try:
        got = ptt.stop(from_key=False)
    finally:
        ptt.os.replace = real
    check("review-unmoved-removed", got is None and not os.path.exists(voice.paths()["wav"]), (got, os.listdir(RUN)))

    # 7. The inbox: every word reaches the chat once, with deliveries racing the chat's reads
    reset()
    exe = os.path.join(TMP, "osyr-chat")
    if not os.path.exists(exe):
        shutil.copy(sys.executable, exe)
    holder = subprocess.Popen([exe, "-c", "import signal, time; signal.signal(signal.SIGUSR1, lambda *a: None); "
                               "time.sleep(60)"])
    time.sleep(0.3)
    voice.private_dir()
    with open(voice.paths()["chat"], "w") as f:
        f.write(str(holder.pid))
    chat = chat_module()
    seen, done = [], threading.Event()

    def reader():
        while not done.is_set():
            text, _ = chat.read_inbox()
            seen.extend(text.split())
        text, _ = chat.read_inbox()
        seen.extend(text.split())
    t = threading.Thread(target=reader)
    t.start()
    words = [f"w{i}" for i in range(300)]
    try:
        for w in words:
            voice.deliver(w, "es")
    finally:
        done.set()
        t.join(30)
        holder.kill()
        holder.wait()
    check("review-inbox-each-once", sorted(seen) == sorted(words) and seen == words,
          (len(seen), len(words), [w for w in words if seen.count(w) != 1][:5]))
    check("review-inbox-no-leftovers", not glob.glob(voice.paths()["inbox"] + "*"), glob.glob(voice.paths()["inbox"] + "*"))

    # Extra: a quick tap whose release ran before the press's osyr-voice started the recorder
    reset(FAKE_KEEPER=0)
    late_start = osyr_voice("start", wait=False, env={"FAKE_DELAY_START": "1.0"})
    time.sleep(0.3)
    osyr_voice("stop")
    late_start.wait(30)
    time.sleep(0.3)
    check("review-tap-no-recording-left", not voice.recording() and not os.path.exists(voice.paths()["wav"]),
          (voice.recording(), tools()[-3:]))
    check("review-tap-traced", last("voice start").get("code") == "RELEASED_FIRST", tools()[-3:])
    # Extra: conversation mode ends our warm server when it loads its own (not two models in memory)
    reset(FAKE_LOAD_S=0.1)
    osyr_voice("start")
    time.sleep(0.8)
    osyr_voice("stop")
    check("review-stop-server", wait_for(lambda: keepers()) and ptt.stop_server()
          and wait_for(lambda: not keepers(), 8), keepers())


def anywhere_cases():
    """Voice anywhere (docs/VOICE-ANYWHERE.md 3.2, 8.1): `osyr-voice start` tells the chat to record the window in
    front (FRONT_SIGNAL) right after the recorder starts; `osyr-voice ask` (Super+A) tells it to open the floating
    prompt (ask.ASK_SIGNAL). A chat that does not handle a signal is never sent it (a real-time signal's default would
    end it); with no chat, Super+A gives a notice."""
    import signal as sig
    from osyr import ask
    front_sig = int(sig.SIGRTMIN + 6)
    exe = os.path.join(TMP, "osyr-chat")
    if not os.path.exists(exe):
        shutil.copy(sys.executable, exe)
    got = os.path.join(TMP, "chat-got")

    def fake_chat(handled):
        body = "import os, signal, time\n"
        for n in handled:
            body += (f"signal.signal({n}, lambda s, f: open({got!r}, 'a').write(str(s) + chr(10)))\n")
        body += "time.sleep(60)\n"
        p = subprocess.Popen([exe, "-c", body])
        voice.private_dir()
        with open(voice.paths()["chat"], "w") as f:
            f.write(str(p.pid))
        wait_for(lambda: all(ask.handles(p.pid, n) for n in handled), 5)
        return p

    def received():
        try:
            return [int(x) for x in open(got).read().split()]
        except OSError:
            return []

    reset(FAKE_KEEPER=0)
    try:
        os.unlink(voice.paths()["chat"])
    except OSError:
        pass
    r = osyr_voice("ask")
    check("anywhere-ask-no-chat", r.returncode == 1 and last("voice ask").get("code") == "NO_CHAT", (r.stderr[-300:], tools()[-2:]))
    check("anywhere-ask-no-chat-notice", "Super+C" in notified(), notified())
    chat = fake_chat([int(sig.SIGUSR1)])
    try:
        reset(FAKE_KEEPER=0)
        r = osyr_voice("ask")
        check("anywhere-ask-not-ready", r.returncode == 1 and last("voice ask").get("code") == "NOT_READY"
              and chat.poll() is None, (tools()[-2:], chat.poll()))
        osyr_voice("start")
        check("anywhere-start-chat-kept", chat.poll() is None and "front not handled" in (last("voice start").get("detail") or ""),
              (chat.poll(), last("voice start")))
        osyr_voice("stop")
    finally:
        chat.kill()
        chat.wait()
    try:
        os.unlink(got)
    except OSError:
        pass
    chat = fake_chat([int(sig.SIGUSR1), front_sig, int(ask.ASK_SIGNAL)])
    try:
        reset(FAKE_KEEPER=0)
        r = osyr_voice("ask")
        check("anywhere-ask-signalled", r.returncode == 0 and last("voice ask").get("code") == "OK"
              and wait_for(lambda: int(ask.ASK_SIGNAL) in received(), 5), (tools()[-2:], received()))
        osyr_voice("start")
        check("anywhere-start-front-signalled", wait_for(lambda: front_sig in received(), 5)
              and "front signalled" in (last("voice start").get("detail") or ""), (received(), last("voice start")))
        osyr_voice("stop")
        check("anywhere-chat-alive", chat.poll() is None, chat.poll())
    finally:
        chat.kill()
        chat.wait()
        for f in (got, voice.paths()["chat"]):
            try:
                os.unlink(f)
            except OSError:
                pass
    reset(FAKE_KEEPER=0)
    osyr_voice("start")
    check("anywhere-start-no-chat", "no chat" in (last("voice start").get("detail") or ""), last("voice start"))
    osyr_voice("stop")


def main():
    try:
        for fn in (timing_cases, file_cases, one_cases, lang_cases, silence_cases, cpu_cases, server_cases, speak_cases,
                   inbox_cases, chat_cases, review_cases, anywhere_cases):
            fn()
    finally:
        stop_keepers()
        for f in glob.glob(os.path.join(RUN, "osyr", "voice.pid")):
            try:
                os.kill(int(open(f).read()), 9)
            except (OSError, ValueError):
                pass
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"{len(names) - len(bad)}/{len(names)} cases pass")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
