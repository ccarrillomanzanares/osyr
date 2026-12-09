#!/usr/bin/env python3
"""OSYR — push to talk (Super+Space, Super+Ctrl+Space, the chat's /voice: osyr/ptt.py, osyr/voice.py,
osyr-voice) with a fake recorder, a fake whisper-cli and a fake whisper-server: no microphone, no model.

Usage: tests/ptt_cases.py     prints the cases that fail; exit code 1 if any.

  timing-*    the time held against the audio kept, the recorder's first audio, all in tools.log
  file-*      each press's WAV under its own name: a new press never writes over one being understood
  queue-*     one transcription at a time, and the person told when theirs waits
  one-*       one recording at a time; a recording whose release was lost is dropped at the next press
  lang-*      the language: the one set, else the system's (conversation mode's policy)
  cpu-*       whisper-cli on all cores but one, at nice 4 (talk.STT_NICE: not under osyr-llama's 5)
  server-*    whisper-server started at the key press, used at the release, kept warm, ended idle;
              conversation mode's own server used when it runs; whisper-cli when the server fails
  speak-*     OSYR does not speak into a recording
  inbox-*     words said while the chat was busy are not overwritten by the next ones
  chat-*      the chat's /voice: the same rules, and its chat.log line
"""
import contextlib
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
from osyr import ptt, trace, voice  # noqa: E402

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
while time.time() < end and not stop:
    time.sleep(0.01)
    if orphaned(): sys.exit(0)
f = open(out, "wb")
f.write(b"RIFF" + struct.pack("<I", 0xffffffff) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16) + b"data" + struct.pack("<I", 0xffffffff))
t0, done = time.time(), 0
while not stop:
    if orphaned() or time.time() > hard_end: break
    due = int((time.time() - t0) * 16000) * 2
    f.write(b"\\0" * (due - done)); f.flush(); done = due
    time.sleep(0.02)
f.close()
""")
# whisper-cli: notes its argv, its niceness and the clip's size before and after its work, then says "hola"
write(os.path.join(BIN, "whisper-cli"), f"""#!{sys.executable}
import json, os, sys, time
a = sys.argv
wav = a[a.index("-f") + 1]
size0 = os.path.getsize(wav)
t0 = time.time()
time.sleep(float(os.environ.get("FAKE_WHISPER_S", "0.3")))
with open(os.environ["FAKE_LOG"], "a") as f:
    f.write(json.dumps({{"argv": a, "nice": os.nice(0), "t0": t0, "t1": time.time(), "size0": size0,
                        "size1": os.path.getsize(wav)}}) + "\\n")
print("hola")
""")
# whisper-server on a Unix socket: /health once its "model" is loaded (FAKE_LOAD_S), /inference says "hola"
write(os.path.join(BIN, "whisper-server"), f"""#!{sys.executable}
import json, os, socketserver, sys, time
from http.server import BaseHTTPRequestHandler
a = sys.argv
sock = a[a.index("--unix") + 1]
log = os.environ["FAKE_LOG"]
with open(log, "a") as f:
    f.write(json.dumps({{"server": a, "nice": os.nice(0), "pid": os.getpid()}}) + "\\n")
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
        time.sleep(float(os.environ.get("FAKE_WHISPER_S", "0.3")))
        with open(log, "a") as f:
            f.write(json.dumps({{"request": lang, "bytes": len(body)}}) + "\\n")
        out = json.dumps({{"text": "hola"}}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(out))); self.end_headers()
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
voice.WHISPER = os.path.join({BIN!r}, "whisper-cli")
voice.MODEL_DIR = {MODELS!r}
if os.environ.get("FAKE_SERVER", "1") == "1":
    ptt.SERVER = os.path.join({BIN!r}, "whisper-server")
else:
    ptt.SERVER = "/nonexistent/whisper-server"
ptt.IDLE_S = float(os.environ.get("FAKE_IDLE_S", "300"))
import time
time.sleep(float(os.environ.get("FAKE_DELAY_START", "0")))
sys.argv = [{VOICE_BIN!r}] + sys.argv[1:]
runpy.run_path({VOICE_BIN!r}, run_name="__main__")
""")
write(os.path.join(BIN, "busctl"), f'#!/bin/sh\necho "$@" >> {TMP}/notified\n')
with open(os.path.join(MODELS, "ggml-small-q5_1.bin"), "wb") as f:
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
                    and not any(a.endswith(b"whisper-server") for a in argv)):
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
    for name in ("osyr-voice.pid", "osyr-voice.press", "osyr-voice.wav", "osyr-chat.inbox", "notified"):
        for base in (RUN, TMP):
            try:
                os.unlink(os.path.join(base, name))
            except OSError:
                pass
    shutil.rmtree(os.path.join(RUN, "osyr"), ignore_errors=True)
    shutil.rmtree(STATE, ignore_errors=True)
    for f in glob.glob(os.path.join(RUN, "osyr-voice-*.wav")) + [FAKE_LOG]:
        try:
            os.unlink(f)
        except OSError:
            pass
    for name in ("osyr-voice.released",):
        try:
            os.unlink(os.path.join(RUN, name))
        except OSError:
            pass
    for k in ("FAKE_PW_DELAY", "FAKE_WHISPER_S", "FAKE_LOAD_S", "FAKE_SERVER", "FAKE_IDLE_S", "FAKE_DELAY_START"):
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
    reset(FAKE_PW_DELAY=0.4, FAKE_SERVER=0)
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
    check("timing-stop-ok", stop.get("code") in ("OK", "NO_CHAT") and "whisper cli" in d and "lang es" in d, stop)
    # held from the recorder's start: the 0.4 s it took to write anything are what is missing
    check("timing-held-vs-audio", held is not None and audio is not None and 2.2 <= held <= 3.5
          and 0.2 <= held - audio <= 0.8, stop)
    check("timing-to-text", number(d, "to text") is not None and number(d, "queued") == 0.0, stop)
    check("timing-release-to-stop", number(d, "release to stop") is not None, stop)
    check("timing-no-words", "hola" not in json.dumps(tools()), tools())


def file_cases():
    """A press while the one before is being understood records a new file; the old one stays whole."""
    reset(FAKE_SERVER=0, FAKE_WHISPER_S=3.0)
    osyr_voice("start")
    time.sleep(1.0)
    first = osyr_voice("stop", wait=False)
    time.sleep(0.6)  # (it is in whisper now)
    osyr_voice("start")
    time.sleep(1.0)
    second = osyr_voice("stop", wait=False)
    first.wait(60), second.wait(60)
    runs = [e for e in fake_log() if "argv" in e]
    files = [e["argv"][e["argv"].index("-f") + 1] for e in runs]
    check("file-two-runs", len(runs) == 2, runs)
    check("file-own-names", len(set(files)) == 2 and all(os.path.basename(f).startswith("osyr-voice-") for f in files),
          files)
    check("file-not-overwritten", all(e["size0"] == e["size1"] and e["size0"] > 16000 for e in runs), runs)
    check("file-removed", not glob.glob(os.path.join(RUN, "osyr-voice-*.wav")),
          glob.glob(os.path.join(RUN, "osyr-voice-*.wav")))
    # one at a time: the second whisper started after the first ended, and the person was told
    if len(runs) == 2:
        a, b = sorted(runs, key=lambda e: e["t0"])
        check("queue-one-at-a-time", b["t0"] >= a["t1"] - 0.05, (a["t0"], a["t1"], b["t0"]))
    check("queue-told", "Still understanding" in notified(), notified())
    # (the second release came about 1.6 s into the first's 3 s of whisper: it waited about 1.4 s)
    queued = sorted(number(e.get("detail"), "queued") or 0 for e in tools() if e["tool"] == "voice stop")
    check("queue-traced", len(queued) == 2 and queued[0] == 0.0 and queued[1] >= 0.5, tools())


def one_cases():
    reset(FAKE_SERVER=0)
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


def clip(seconds):
    path = os.path.join(TMP, f"clip-{seconds}.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"\0\0" * int(16000 * seconds))
    return path


def in_process(fn):
    """fn() with voice.py pointed at the doubles (whisper-cli only), its prefs as given."""
    saved = (voice.WHISPER, voice.MODEL_DIR, ptt.SERVER)
    voice.WHISPER, voice.MODEL_DIR, ptt.SERVER = os.path.join(BIN, "whisper-cli"), MODELS, "/nonexistent"
    try:
        return fn()
    finally:
        voice.WHISPER, voice.MODEL_DIR, ptt.SERVER = saved


def lang_of(run):
    return run["argv"][run["argv"].index("-l") + 1]


def lang_cases():
    reset(FAKE_WHISPER_S=0)
    saved = voice.prefs
    try:
        # set: always given, also for a long clip (it was -l auto past 5 s: 102 s for 30 s on the A8)
        voice.prefs = lambda: {"language": "es"}
        in_process(lambda: voice.transcribe(clip(8.0)))
        in_process(lambda: voice.transcribe(clip(30.0)))
        runs = [e for e in fake_log() if "argv" in e]
        check("lang-set-long", [lang_of(e) for e in runs] == ["es", "es"], [lang_of(e) for e in runs])
        # none set: the system's for a short clip
        voice.prefs = lambda: {}
        os.environ["LANG"] = "en_US.UTF-8"
        text, lang = in_process(lambda: voice.transcribe(clip(2.0)))
        check("lang-system", lang == "en" and lang_of(fake_log()[-1]) == "en", (lang, fake_log()[-1]))
        # set wins over the system's and over the last one heard
        voice.prefs = lambda: {"language": "es", "heard": "en"}
        text, lang = in_process(lambda: voice.transcribe(clip(2.0)))
        check("lang-set-wins", lang == "es" and lang_of(fake_log()[-1]) == "es", fake_log()[-1])
        # a language given by the caller (the self-test's "en") is used as it is
        text, lang = in_process(lambda: voice.transcribe(clip(2.0), "en"))
        check("lang-given", lang == "en" and lang_of(fake_log()[-1]) == "en", fake_log()[-1])
    finally:
        voice.prefs = saved
        os.environ["LANG"] = "es_ES.UTF-8"


def cpu_cases():
    reset(FAKE_WHISPER_S=0)
    in_process(lambda: voice.transcribe(clip(2.0), "es"))
    run = fake_log()[-1]
    threads = run["argv"][run["argv"].index("-t") + 1]
    check("cpu-threads", threads == str(max(1, min(4, (os.cpu_count() or 1) - 1))), run["argv"])
    check("cpu-nice", run["nice"] == min(19, os.nice(0) + ptt.NICE), (run["nice"], os.nice(0)))
    from osyr import talk
    check("cpu-nice-as-talk", ptt.NICE == talk.STT_NICE == 4, (ptt.NICE, talk.STT_NICE))


def wait_for(cond, limit=10):
    end = time.time() + limit
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def server_cases():
    # Loaded while the key is held: the release finds it ready
    reset(FAKE_LOAD_S=0.8, FAKE_WHISPER_S=0.2)
    osyr_voice("start")
    check("server-started-at-press", wait_for(lambda: keepers()), "no keeper")
    time.sleep(1.5)
    osyr_voice("stop")
    stop = last("voice stop")
    log = fake_log()
    check("server-used", "whisper warm" in stop.get("detail", "") and any(e.get("request") == "es" for e in log),
          (stop, log))
    check("server-no-cli", not any("argv" in e for e in log), log)
    started = [e for e in log if "server" in e]
    check("server-nice-threads", started and started[0]["nice"] >= os.nice(0) + ptt.NICE
          and started[0]["server"][started[0]["server"].index("-t") + 1] == str(ptt.threads()), started)
    # A second press keeps the same one
    osyr_voice("start")
    time.sleep(0.8)
    osyr_voice("stop")
    check("server-kept", len([e for e in fake_log() if "server" in e]) == 1 and len(keepers()) == 1,
          (fake_log(), keepers()))
    check("server-second-warm", "whisper warm" in last("voice stop").get("detail", ""), last("voice stop"))

    # Pressed and released at once while the model still loads: waits for it rather than loading it twice
    reset(FAKE_LOAD_S=1.5, FAKE_WHISPER_S=0.1)
    osyr_voice("start")
    time.sleep(0.8)
    osyr_voice("stop")
    d = last("voice stop").get("detail", "")
    check("server-waited-for-load", "whisper loaded" in d and not any("argv" in e for e in fake_log()), (d, fake_log()))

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
    os.makedirs(os.path.join(RUN, "osyr"), exist_ok=True)
    talk_sock = os.path.join(RUN, "osyr", "whisper-4242-1.sock")
    srv = subprocess.Popen([os.path.join(BIN, "whisper-server"), "-m", "x", "--unix", talk_sock])
    try:
        wait_for(lambda: ptt.healthy(talk_sock))
        osyr_voice("start")
        time.sleep(0.8)
        osyr_voice("stop")
        check("server-talk-no-second", not keepers() and not os.path.exists(ptt.sock_path()), keepers())
        check("server-talk-used", "whisper talk" in last("voice stop").get("detail", "")
              and any(e.get("request") for e in fake_log()), (last("voice stop"), fake_log()))
    finally:
        srv.terminate()
        srv.wait()

    # No server here (an older image): whisper-cli, as before
    reset(FAKE_SERVER=0)
    osyr_voice("start")
    time.sleep(0.8)
    osyr_voice("stop")
    check("server-missing-cli", "whisper cli" in last("voice stop").get("detail", "")
          and any("argv" in e for e in fake_log()), (last("voice stop"), fake_log()))

    # A server that dies in the middle: whisper-cli still gives the text
    reset(FAKE_LOAD_S=0.1)
    osyr_voice("start")
    time.sleep(0.8)
    for e in fake_log():
        if "pid" in e:
            os.kill(e["pid"], 9)
    # (the keeper notices within a moment and removes the socket; a request made before that fails over)
    osyr_voice("stop")
    s = last("voice stop")
    check("server-died-cli", s.get("code") in ("OK", "NO_CHAT") and "whisper cli" in s.get("detail", "")
          and any("argv" in e for e in fake_log()), (s, fake_log()))
    check("server-died-traced", wait_for(lambda: last("voice server").get("code") == "SERVER_DIED", 8),
          last("voice server"))
    stop_keepers()


def speak_cases():
    reset()
    sleeper = subprocess.Popen(["sleep", "30"])
    try:
        with open(voice.paths()["pid"], "w") as f:
            f.write(str(sleeper.pid))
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
    reset(FAKE_PW_DELAY=0.2, FAKE_SERVER=0, FAKE_WHISPER_S=0.1)
    loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "usr", "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
    loader.exec_module(chat)
    logged = []
    chat.dbg = lambda event, **kw: logged.append((event, kw))
    saved_input = chat.input if hasattr(chat, "input") else None
    import builtins
    real_input = builtins.input
    builtins.input = lambda prompt="": time.sleep(1.5) or ""
    saved = (voice.WHISPER, voice.MODEL_DIR, ptt.SERVER)
    voice.WHISPER, voice.MODEL_DIR, ptt.SERVER = os.path.join(BIN, "whisper-cli"), MODELS, "/nonexistent"
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            text, lang = chat.record_until_enter()
        ev = [kw for e, kw in logged if e == "voice"]
        check("chat-voice-text", text == "hola" and lang == "es", (text, lang))
        check("chat-voice-timing", ev and ev[-1].get("code") == "OK" and ev[-1].get("held_s")
              and ev[-1].get("first_s") and ev[-1].get("whisper") == "cli" and "audio_s" in ev[-1], ev)
        check("chat-voice-file-removed", not glob.glob(os.path.join(RUN, "osyr-voice-*.wav")))
        # Super+Space held while /voice is asked: one recording at a time
        osyr_voice("start")
        with contextlib.redirect_stdout(io.StringIO()) as out:
            text, _ = chat.record_until_enter()
        check("chat-voice-one-at-a-time-said", "one recording at a time" in out.getvalue(), out.getvalue())
        ev = [kw for e, kw in logged if e == "voice"]
        check("chat-voice-one-at-a-time", text == "" and ev[-1].get("code") == "ALREADY_RECORDING", ev)
        osyr_voice("stop")
    finally:
        builtins.input = real_input
        voice.WHISPER, voice.MODEL_DIR, ptt.SERVER = saved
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
    reset(FAKE_LOAD_S=0.1, FAKE_IDLE_S=1.0, FAKE_WHISPER_S=3.0)
    osyr_voice("start")
    time.sleep(0.9)
    osyr_voice("stop")
    d = last("voice stop").get("detail", "")
    check("review-idle-not-mid-request", "whisper warm" in d or "whisper loaded" in d, (d, tools()))
    check("review-idle-not-mid-request-no-cli", not any("argv" in e for e in fake_log()), fake_log())
    # ...and the queue's lock alone keeps it (a transcription waiting on whisper-cli, say)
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

    # 3. Cold start: a keeper asked for but not yet holding its lock is waited for, not whisper-cli
    reset()
    saved = ptt.SERVER, ptt.keeper_running
    try:
        os.makedirs(os.path.join(RUN, "osyr"), exist_ok=True)
        with open(os.path.join(RUN, "osyr", "ptt-whisper.starting"), "w"):
            pass
        ptt.keeper_running = lambda: False
        sock = ptt.sock_path()
        late = threading.Timer(0.7, lambda: subprocess.Popen(
            [os.path.join(BIN, "whisper-server"), "-m", "x", "--unix", sock], env=dict(os.environ, FAKE_LOAD_S="0")))
        late.start()
        got = ptt.server_socket(wait=10)
        check("review-cold-start-waits", got == (sock, "loaded"), got)
        os.unlink(os.path.join(RUN, "osyr", "ptt-whisper.starting"))
        check("review-no-keeper-cli", ptt.server_socket(wait=10)[1] in ("warm", "loaded"), "server gone")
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
    os.makedirs(os.path.join(RUN, "osyr"), exist_ok=True)
    probe = open(os.path.join(RUN, "osyr", "ptt-whisper.lock"), "a")
    fcntl.flock(probe, fcntl.LOCK_SH)
    keeper = osyr_voice("serve", wait=False)
    time.sleep(0.4)
    probe.close()
    check("review-keeper-waits-for-probe", wait_for(lambda: any("server" in e for e in fake_log()), 5)
          and keeper.poll() is None, (fake_log(), keeper.poll()))
    keeper.terminate()
    keeper.wait(10)

    # 4. A long /voice recording is not dropped as lost when Super+Space is pressed
    reset(FAKE_SERVER=0)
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

    # 6. A short press leaves no osyr-voice.wav; nor a WAV that could not be moved
    reset(FAKE_SERVER=0)
    osyr_voice("start")
    osyr_voice("stop")
    check("review-short-no-wav", last("voice stop").get("code") == "SHORT"
          and not os.path.exists(voice.paths()["wav"]), (last("voice stop"), os.listdir(RUN)))
    ptt.start(from_key=False)
    time.sleep(1.0)
    real = os.replace

    def refuse(a, b, *k, **kw):
        if os.path.basename(str(b)).startswith("osyr-voice-"):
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
    reset(FAKE_SERVER=0)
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


def main():
    try:
        for fn in (timing_cases, file_cases, one_cases, lang_cases, cpu_cases, server_cases, speak_cases,
                   inbox_cases, chat_cases, review_cases):
            fn()
    finally:
        stop_keepers()
        for f in glob.glob(os.path.join(RUN, "osyr-voice.pid")):
            try:
                os.kill(int(open(f).read()), 9)
            except (OSError, ValueError):
                pass
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"{len(names) - len(bad)}/{len(names)} cases pass")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
