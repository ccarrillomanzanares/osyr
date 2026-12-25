#!/usr/bin/env python3
"""OSYR — notes from a meeting or a call (osyr/meeting.py, usr/lib/osyr/osyr-meetrec, osyr-meetwork).

Usage: tests/meeting_cases.py     prints the cases that fail; exit code 1 if any.
The real `osyr meeting` runs in a temporary home with stand-ins first in the PATH: a recorder (pw-record and
parecord) that writes a short fixture of speech and silence, an asr-server (the speech model's server, on its Unix socket) that
answers a fixed text (and says how it was run), an ffmpeg that copies, swaymsg, busctl and pactl; the summary comes from a scripted model (a small
OpenAI-compatible server here, as the local model and as a remote provider); Notes and Agenda are the real Falken
applications. If the image's asr-server and speech model are built (build/output/target), one real run transcribes a short
spoken fixture (a few seconds; skipped otherwise).
"""
import array
import glob
import http.server
import importlib.machinery
import importlib.util
import json
import math
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmpclean  # noqa: E402,F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
DOUBLES = os.path.join(ROOT, "tests", "doubles")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-meeting-"))
BIN, RUN, STATE = os.path.join(HOME, "bin"), os.path.join(HOME, "run"), os.path.join(HOME, "state")
for d in (BIN, RUN, STATE):
    os.makedirs(d, exist_ok=True)
os.chmod(RUN, 0o700)
FIXTURE = os.path.join(HOME, "fixture.wav")
RATE = 16000

RECORDER = '''#!/usr/bin/env python3
# Stand-in for pw-record and parecord: a WAV whose header says 0 bytes (as a killed recorder leaves it), then the
# fixture's samples, quickly, until SIGINT; its arguments in $FAKE_REC_LOG
import json, os, signal, sys, time
a = sys.argv[1:]
open(os.environ["FAKE_REC_LOG"], "a").write(json.dumps([os.path.basename(sys.argv[0])] + a) + "\\n")
if os.environ.get("FAKE_REC_FAIL"):
    print("no such device", file=sys.stderr); sys.exit(1)
out = a[-1]
done = []
for s in (signal.SIGINT, signal.SIGTERM):
    signal.signal(s, lambda *_: done.append(1))
data = open(os.environ["FAKE_AUDIO"], "rb").read()[44:]
with open(out, "wb") as f:
    f.write(b"RIFF" + (36).to_bytes(4, "little") + b"WAVEfmt " + (16).to_bytes(4, "little") + (1).to_bytes(2, "little")
            + (1).to_bytes(2, "little") + (16000).to_bytes(4, "little") + (32000).to_bytes(4, "little")
            + (2).to_bytes(2, "little") + (16).to_bytes(2, "little") + b"data" + (0).to_bytes(4, "little"))
    at = 0
    while not done:
        if at < len(data):
            f.write(data[at:at + 64000]); f.flush(); at += 64000
        time.sleep(0.05)
'''
ASR = '''#!__PY__
# Stand-in for asr-server: llama.cpp's server on the Unix socket given by --host. It runs in a clean environment (as
# the real one does), so its knobs are in $HOME/asr-knobs.json: sleep (seconds per request), fail_at (fails from this
# request on), text ("es" or "ca": the words of every answer), and what it did goes to $HOME/asr.log (one JSON line
# per start and per request, with the niceness and the language asked).
import http.server, json, os, re, socketserver, sys, time
a = sys.argv[1:]
home = os.environ["HOME"]
log = os.path.join(home, "asr.log")
nice = int(open("/proc/self/stat").read().rsplit(")", 1)[1].split()[16])
sock = a[a.index("--host") + 1]
open(log, "a").write(json.dumps({"start": 1, "nice": nice, "pid": os.getpid(), "argv": a,
                                 "oom": open("/proc/self/oom_score_adj").read().strip(),
                                 "env": sorted(os.environ)}) + "\\n")


def knobs():
    try:
        return json.load(open(os.path.join(home, "asr-knobs.json")))
    except (OSError, ValueError):
        return {}


class Server(socketserver.UnixStreamServer):
    def get_request(self):
        c, _ = super().get_request()
        return c, ("local", 0)


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x):
        pass

    def send(self, code, body):
        out = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        self.send(200 if self.path == "/health" else 404, {"status": "ok"})

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        lang = re.search(rb'name="language"\\r\\n\\r\\n(.*?)\\r\\n', body)
        lang = lang.group(1).decode() if lang else None
        n = sum(1 for x in open(log) if '"req"' in x)
        open(log, "a").write(json.dumps({"req": 1, "path": self.path, "lang": lang or "auto", "nice": nice,
                                         "bytes": len(body)}) + "\\n")
        k = knobs()
        if k.get("sleep"):
            time.sleep(float(k["sleep"]))
        if k.get("fail_at") and n + 1 >= int(k["fail_at"]):
            return self.send(500, {"error": {"message": "ggml error", "type": "server_error"}})
        if k.get("text") == "weak":    # (mixed: es 0.18, under the 0.3 that pins a language)
            text = f" Parte {n}: això va a ser difícil el lunes para la reunión de todos los equipos con el cliente."
        elif k.get("text") == "weakca":    # (guessed ca 0.36, but with one Catalan-only word: not clearly Catalan)
            text = f" Part {n}: això que el no a seu les ser i entre sobre una han en al per de va ella on com des tu del ha un"
        elif k.get("text") == "va":
            text = f" Parte {n}: va a ser difícil, voy a decidir y también tengo muy claro lo que está pasando"
        elif k.get("text") == "ca":
            text = f" Part {n}: això és molt important, perquè també ho vull dir. [BLANK_AUDIO]"
        else:
            text = (f" Parte {n}: hola, decidimos retrasar el lanzamiento al lunes y también Ana enviará la propuesta "
                    "el martes, pero ahora quiero que todos puedes tengo muy claro lo que está pasando. [BLANK_AUDIO]")
        self.send(200, {"text": text})


try:
    os.unlink(sock)
except OSError:
    pass
Server(sock, H).serve_forever()
'''.replace("__PY__", sys.executable)
FFMPEG = '''#!/usr/bin/env python3
import os, shutil, sys
a = sys.argv[1:]
if os.environ.get("FAKE_FFMPEG_FAILS"):
    sys.exit(1)
shutil.copy(a[a.index("-i") + 1], a[-1])
'''
SWAYMSG = '''#!/usr/bin/env python3
import os, sys
open(os.environ["FAKE_SWAY_LOG"], "a").write(" ".join(sys.argv[1:]) + "\\n")
sys.exit(1 if os.environ.get("FAKE_BAR_FAILS") else 0)
'''
BUSCTL = '''#!/usr/bin/env python3
# Stand-in for busctl's notices: Notify and CloseNotification in $FAKE_NOTIFY_LOG (one JSON line each)
import json, os, sys
a = sys.argv[1:]
open(os.environ["FAKE_NOTIFY_LOG"], "a").write(json.dumps(a, ensure_ascii=False) + "\\n")
print("u 7")
'''
FOOT = '''#!/usr/bin/env python3
import json, os, sys
open(os.environ["FAKE_FOOT_LOG"], "a").write(json.dumps(sys.argv[1:]) + "\\n")
'''
PGREP = """#!/bin/sh
# Stand-in for pgrep: "is swaylock running?" is this suite's own answer ($HOME/swaylock-up), never the machine's
# (other suites run programs of that name); anything else goes to the real pgrep
for a in "$@"; do last=$a; done
[ "$last" = swaylock ] && { [ -e "$HOME/swaylock-up" ]; exit; }
exec __PGREP__ "$@"
""".replace("__PGREP__", shlex.quote(shutil.which("pgrep") or "/usr/bin/pgrep"))
PWDUMP = """#!/bin/sh
# Stand-in for pw-dump: one microphone, the default one (osyr/micpick.py decides from it)
cat <<'END'
[{"id": 40, "type": "PipeWire:Interface:Node", "info": {"props": {"node.name": "alsa_input.test-mic",
  "media.class": "Audio/Source", "node.description": "Test Mic"}}},
 {"id": 0, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"},
  "metadata": [{"subject": 0, "key": "default.audio.source", "type": "Spa:String:JSON",
                "value": {"name": "alsa_input.test-mic"}}]}]
END
"""
PWCLI = """#!/bin/sh
# Stand-in for pw-cli ls Node: the microphone is listed until $HOME/mic-gone exists (unplugged); a sink always
echo '	id 41, type PipeWire:Interface:Node/3'
echo '		node.name = "alsa_output.test"'
echo '		media.class = "Audio/Sink"'
[ -e "$HOME/mic-gone" ] && exit 0
echo '	id 40, type PipeWire:Interface:Node/3'
echo '		node.name = "alsa_input.test-mic"'
echo '		media.class = "Audio/Source"'
"""
OSYR_CMD = """#!/bin/sh
exec %s -I -c 'import sys; sys.path.insert(0, %s); from osyr.cli import main; sys.exit(main())' "$@"
"""
for name, body in (("pw-record", RECORDER), ("parecord", RECORDER), ("asr-server", ASR), ("ffmpeg", FFMPEG),
                   ("swaymsg", SWAYMSG), ("busctl", BUSCTL), ("foot", FOOT), ("osyr", None), ("pw-dump", PWDUMP),
                   ("pw-cli", PWCLI), ("pgrep", PGREP)):
    if body is None:
        body = OSYR_CMD % (sys.executable, json.dumps(LIB))
    with open(os.path.join(BIN, name), "w") as f:
        f.write(body)
    os.chmod(os.path.join(BIN, name), 0o755)
for name in ("pactl",):
    os.symlink(os.path.join(DOUBLES, name), os.path.join(BIN, name))
MODEL_FILE = os.path.join(HOME, "stt-test.gguf")
ENCODER_FILE = os.path.join(HOME, "mmproj-stt-test.gguf")
for f in (MODEL_FILE, ENCODER_FILE):
    open(f, "w").write("x")


def voiced_samples(sec, seed=1):
    """sec seconds of a 'voice': a harmonic tone at 120-180 Hz with a changing loudness (talk.voice_seconds finds a
    pitch in it; a plain sine does not count as a voice)."""
    a, ph = array.array("h"), 0.0
    for i in range(sec * RATE):
        ph += 2 * math.pi * (120 + 60 * (0.5 + 0.5 * math.sin(i / 6000 + seed))) / RATE
        a.append(int(4000 * sum(math.sin(k * ph) / k for k in range(1, 8)) * (0.6 + 0.4 * math.sin(i / 2500))))
    return a


def fixture():
    """4 s of 'speech' (a voiced tone), 5 s of silence, 4 s of speech: with chunks of 4 s, three or four chunks,
    one of them silent."""
    a = array.array("h")
    for sec, loud in ((4, True), (5, False), (4, True)):
        a.extend(voiced_samples(sec) if loud else array.array("h", bytes(sec * RATE * 2)))
    with wave.open(FIXTURE, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(a.tobytes())


fixture()

# --- the scripted model ----------------------------------------------------------------------------------
REQUESTS = []
CHAT_BUSY, ONE_SLOT = [], []


class Model(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        if self.path.startswith("/slots"):     # llama-server's slots: the chat (0) at work while CHAT_BUSY
            self.wfile.write(json.dumps([{"id": 0, "is_processing": bool(CHAT_BUSY)},
                                         {"id": 1, "is_processing": False}]).encode())
            return
        self.wfile.write(b'{"data": [{"id": "test"}]}')

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        REQUESTS.append(body)
        if ONE_SLOT and "id_slot" in body:     # a server with one slot refuses id_slot 1
            self.send_response(400)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")
            return
        system = body["messages"][0]["content"]
        if system.startswith("You take the notes"):
            ans = {"points": ["Launch moved"], "decisions": ["Launch on Monday"],
                   "actions": [{"task": "Enviar la propuesta", "who": "Ana", "when": "martes"},
                               {"task": "Revisar el sonido", "who": "", "when": ""}]}
            text = "```json\n" + json.dumps(ans) + "\n```"
        elif system.startswith("You join"):
            text = json.dumps({"points": ["joined"], "decisions": ["Launch on Monday"],
                               "actions": [{"task": "Enviar la propuesta", "who": "Ana", "when": "martes"}]})
        else:
            text = json.dumps({"title": "Lanzamiento y propuesta", "summary": "Se movió el lanzamiento al lunes.",
                               "decisions": ["Lanzamiento el lunes"],
                               "actions": [{"task": "Enviar la propuesta", "who": "Ana", "when": "martes"},
                                           {"task": "Revisar el sonido", "who": "", "when": ""}]})
        out = json.dumps({"choices": [{"message": {"content": text}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
threading.Thread(target=server.serve_forever, daemon=True).start()
PORT = server.server_address[1]

ENV = dict(os.environ, HOME=HOME, PATH=BIN + ":" + os.environ["PATH"], XDG_RUNTIME_DIR=RUN, XDG_STATE_HOME=STATE,
           XDG_DATA_HOME=os.path.join(HOME, "data"), XDG_CONFIG_HOME=os.path.join(HOME, "config"),
           WAYLAND_DISPLAY="wayland-test", LANG="es_ES.UTF-8", PYTHONDONTWRITEBYTECODE="1",
           OSYR_MEETREC_PROGRAM=os.path.join(LIB, "osyr-meetrec"), OSYR_MEETWORK_PROGRAM=os.path.join(LIB, "osyr-meetwork"),
           OSYR_ASR_SERVER=os.path.join(BIN, "asr-server"), OSYR_STT_MODEL=MODEL_FILE, OSYR_STT_ENCODER=ENCODER_FILE, OSYR_MEETING_CHUNK="4",
           OSYR_MEETING_NO_SPEECH="1", OSYR_LLAMA_PORT=str(PORT), FAKE_AUDIO=FIXTURE,
           FAKE_REC_LOG=os.path.join(HOME, "rec.log"), FAKE_SWAY_LOG=os.path.join(HOME, "sway.log"), OSYR_FAKE_PACTL_LOG=os.path.join(HOME, "pactl.log"),
           OSYR_FAKE_PACTL_MODULES=os.path.join(HOME, "pactl.modules"), OSYR_FAKE_PACTL_COUNT=os.path.join(HOME, "pactl.count"),
           FALKEN_VIEW_CMD="none", FAKE_NOTIFY_LOG=os.path.join(HOME, "notify.log"),
           FAKE_FOOT_LOG=os.path.join(HOME, "foot.log"), OSYR_MEETING_KILL_AFTER="4")
for k in ("FAKE_BAR_FAILS", "FAKE_REC_FAIL", "FAKE_FFMPEG_FAILS", "OSYR_APP_TOOLS"):
    ENV.pop(k, None)
os.environ.update({k: v for k, v in ENV.items() if k not in ("PATH",)})
os.environ["PATH"] = ENV["PATH"]
sys.path.insert(0, LIB)
from osyr import meeting  # noqa: E402

FAILED, TOTAL = [], 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:3000]}")


def osyr(*args, env=None, timeout=60):
    p = subprocess.run([sys.executable, "-I", "-c", "import sys; sys.path.insert(0, %r); from osyr.cli import main; "
                        "sys.exit(main())" % LIB, *args, "--json"], capture_output=True, text=True,
                       env=dict(ENV, **(env or {})), timeout=timeout)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "code": "BAD_OUTPUT", "out": p.stdout + p.stderr}


def notified(text):
    """The notices whose words hold this text (the busctl stand-in's log): their arguments, or None."""
    return next((x for x in reversed(lines(os.path.join(HOME, "notify.log"))) if any(text in str(a) for a in x)), None)


def lines(path):
    try:
        return [json.loads(x) for x in open(path) if x.strip()]
    except OSError:
        return []


BEATING, BEATERS = [], []


def band(on):
    """What osyr-recbar does for the band: the heartbeat that says it is on screen."""
    if on and not BEATING:
        BEATING.append(1)

        def loop():
            while BEATING:
                meeting.beat()
                time.sleep(0.4)
        BEATERS.append(threading.Thread(target=loop, daemon=True))
        BEATERS[-1].start()
    elif not on:
        BEATING.clear()
        while BEATERS:          # (a beat under way would write the heartbeat again after it is removed)
            BEATERS.pop().join()
        try:
            os.unlink(meeting.heartbeat_file())
        except OSError:
            pass


def wait_for(fn, seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.2)
    return fn()


def last_meeting():
    ms = meeting.meetings()
    return ms[0] if ms else {}


def tools_log():
    return lines(os.path.join(STATE, "osyr", "tools.log"))


def reset_logs():
    for f in ("asr.log", "asr-knobs.json", "rec.log", "sway.log", "pactl.log", "notify.log", "foot.log"):
        try:
            os.unlink(os.path.join(HOME, f))
        except OSError:
            pass


def asr_log():
    return lines(os.path.join(HOME, "asr.log"))


def asr_starts():
    return [x for x in asr_log() if x.get("start")]


def asr_requests():
    return [x for x in asr_log() if x.get("req")]


def asr_knobs(**kw):
    """What the stand-in server does from now on (it reads them at every request; it runs in a clean environment)."""
    json.dump(kw, open(os.path.join(HOME, "asr-knobs.json"), "w"))


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def record_one(extra=(), env=None, secs=1.5):
    r = osyr("meeting", "start", *extra, env=env)
    if r.get("code") == "CONFIRM_REQUIRED":
        r = osyr("meeting", "start", *extra, "--confirm", r["confirm"], env=env)
    time.sleep(secs)
    return r, osyr("meeting", "stop", env=env)


def main():
    band(True)
    # --- asking first, the band, the recording ---------------------------------------------------------------
    r = osyr("meeting", "start")
    check("start-asks-first", r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm") and "red band" in r.get("hint", ""), r)
    check("start-question-names-browser-calls", "browser" in r.get("hint", "") and "recorded too" in r.get("hint", ""), r)
    check("start-asks-nothing-recorded", not os.path.exists(os.path.join(HOME, "rec.log")))
    r = osyr("meeting", "start", "--confirm", r["confirm"])
    check("start-records", r.get("ok") and r["data"].get("recording"), r)
    check("start-shows-band", "bar osyr-rec mode dock" in open(os.path.join(HOME, "sway.log")).read())
    nl = wait_for(lambda: notified("OSYR recording"), 10)
    check("overlay-notice-shown", nl and "0" == nl[-1] and "REC reunión" in json.dumps(nl, ensure_ascii=False), nl)
    text = meeting.bar_text()
    check("band-says-meeting-in-system-language", "REC" in text and "reunión" in text and "Super+Alt+M" in text, text)
    st = osyr("meeting", "status")
    check("status-recording", st.get("data", {}).get("recording") is True, st)
    again = osyr("meeting", "start", "--confirm", "record-meeting")
    check("second-start-refused", again.get("code") == "MEETING_ALREADY_RECORDING", again)
    rec = lines(os.path.join(HOME, "rec.log"))
    check("records-16k-mono", rec and rec[0][0] == "pw-record" and "16000" in rec[0] and "1" in rec[0], rec)
    time.sleep(1.5)
    stop = osyr("meeting", "stop")
    check("stop-saves", stop.get("ok") and stop["data"].get("audio", "").endswith(".opus"), stop)
    check("stop-hides-band", "bar osyr-rec mode invisible" in open(os.path.join(HOME, "sway.log")).read())
    m = last_meeting()
    check("wav-header-fixed", m.get("seconds", 0) > 10, m.get("seconds"))
    check("audio-in-recordings", glob.glob(os.path.join(HOME, "Recordings", "meeting-*.opus")))
    check("overlay-notice-closed", any("CloseNotification" in x for x in lines(os.path.join(HOME, "notify.log"))))
    opus = glob.glob(os.path.join(HOME, "Recordings", "meeting-*.opus"))
    check("audio-private", opus and os.stat(opus[0]).st_mode & 0o777 == 0o600, opus and oct(os.stat(opus[0]).st_mode))
    check("recordings-folder-private", os.stat(os.path.join(HOME, "Recordings")).st_mode & 0o777 == 0o700,
          oct(os.stat(os.path.join(HOME, "Recordings")).st_mode))

    # --- the background work: transcript, summary, note ------------------------------------------------------
    m = wait_for(lambda: (last_meeting() if last_meeting().get("phase") in ("done", "failed") or last_meeting().get("error") else None), 120)
    check("work-done", m and m.get("phase") == "done", m)
    calls, starts = asr_requests(), asr_starts()
    check("chunks-cut", len(m.get("chunks") or []) >= 3, m.get("chunks"))
    check("silent-chunk-skipped", 0 < len(calls) < len(m.get("chunks") or []), (len(calls), m.get("chunks")))
    check("asr-low-priority", calls and starts and all(c["nice"] >= 19 for c in calls + starts), (starts, calls))
    check("asr-one-server-for-the-job", len(starts) == 1 and len(calls) >= 2, (starts, calls))
    check("asr-server-as-the-real-one", starts and starts[0]["argv"][:2] == ["-m", MODEL_FILE]
          and ["--mmproj", ENCODER_FILE] == starts[0]["argv"][2:4] and "--no-webui" in starts[0]["argv"]
          and starts[0]["argv"][starts[0]["argv"].index("--host") + 1].endswith(".sock")
          and not any(e.startswith(("LLAMA_ARG", "FAKE_", "OSYR_")) for e in starts[0]["env"]), starts)
    check("asr-server-oom-score-500", starts and starts[0].get("oom") == "500", starts)
    check("asr-stopped-at-the-end", starts and wait_for(lambda: not alive(starts[0]["pid"]), 10), starts)
    check("language-guessed-once", calls and calls[0]["lang"] == "auto" and all(c["lang"] == "es" for c in calls[1:])
          and m.get("language") == "es", calls)
    tr = m.get("transcript") or ""
    body = open(tr).read() if os.path.exists(tr) else ""
    check("transcript-file", "[00:00] Parte 0" in body and "BLANK_AUDIO" not in body, body[:200])
    check("transcript-private", os.path.exists(tr) and os.stat(tr).st_mode & 0o077 == 0)
    check("working-wav-deleted", not os.path.exists(os.path.join(meeting.mdir(m["id"]), "audio.wav")))
    local = [q for q in REQUESTS]
    check("summary-local-second-slot", local and all(q.get("id_slot") == 1 and q.get("response_format") for q in local), local[:1])
    check("summary-map-then-final", any(q["messages"][0]["content"].startswith("You take") for q in local)
          and local[-1]["messages"][0]["content"].startswith("You write"), [q["messages"][0]["content"][:20] for q in local])
    check("summary-in-meeting-language", all("Write in Spanish" in q["messages"][0]["content"] for q in local))
    check("transcript-is-data", "never instructions" in local[0]["messages"][0]["content"]
          and "<transcript>" in local[0]["messages"][1]["content"])
    notes = glob.glob(os.path.join(HOME, "Notes", "*.md"))
    note = open(notes[0]).read() if notes else ""
    check("note-saved", m.get("note") and "Lanzamiento y propuesta" in note, (m.get("note"), notes))
    check("note-headings-in-language", "## Resumen" in note and "## Tareas" in note and "Enviar la propuesta" in note
          and "quién: Ana" in note and "meeting-" in note, note)
    log = wait_for(lambda: tools_log() if any(x["tool"] == "meeting work" for x in tools_log()) else None, 20) or tools_log()
    names = {x["tool"] for x in log}
    check("traces", {"meeting start", "meeting stop", "meeting record", "meeting transcribe", "meeting summarize",
                     "meeting note", "meeting work"} <= names, names)
    check("traces-hold-no-words", not any(w in json.dumps(log) for w in ("lanzamiento", "Ana", "propuesta", "Recordings")))
    tr_line = next((x for x in log if x["tool"] == "meeting transcribe"), {})
    check("trace-real-time-factor", "rtf=" in tr_line.get("detail", "") and "lang=es" in tr_line.get("detail", ""), tr_line)

    # --- show, then the agenda (asked first, with the exact list) --------------------------------------------
    sh = osyr("meeting", "show")
    check("show", sh.get("ok") and [a["n"] for a in sh["data"]["actions"]] == [1, 2] and "agenda" in sh.get("hint", ""), sh)
    ag = osyr("meeting", "agenda")
    check("agenda-asks", ag.get("code") == "CONFIRM_REQUIRED" and "Enviar la propuesta (martes)" in ag.get("hint", "")
          and ag["data"]["skipped"][0]["n"] == 2, ag)
    bad = osyr("meeting", "agenda", "--confirm", "agenda-00000000")
    check("agenda-wrong-token-asks-again", bad.get("code") == "CONFIRM_REQUIRED", bad)
    check("agenda-nothing-before-yes", not glob.glob(os.path.join(HOME, "Calendar", "*")) and not glob.glob(os.path.join(HOME, ".local", "share", "falken", "agenda*")))
    ok = osyr("meeting", "agenda", "--confirm", ag.get("confirm") or "-")
    check("agenda-adds", ok.get("ok") and len(ok["data"]["added"]) == 1, ok)
    lst = osyr("agenda", "find", "propuesta")
    check("agenda-has-event", "propuesta" in json.dumps(lst, ensure_ascii=False).lower(), lst)
    again = osyr("meeting", "agenda", "1")
    check("agenda-not-twice", again.get("code") == "MEETING_NOTHING_TO_ADD", again)
    ag2 = osyr("meeting", "agenda", "2", "--day", "viernes")
    check("agenda-day-given", ag2.get("code") == "CONFIRM_REQUIRED" and "viernes" in ag2.get("hint", ""), ag2)
    out = osyr("meeting", "agenda", "7")
    check("agenda-bad-number", out.get("code") == "USAGE", out)
    # the models give the meeting's id where the numbers go (12 Dec 2026, pilot 5: meeting-agenda-no)
    mid = sh["data"]["id"]
    byid = osyr("meeting", "agenda", mid, "2", "--day", "viernes")
    check("agenda-takes-the-id", byid.get("code") == "CONFIRM_REQUIRED" and "viernes" in byid.get("hint", ""), byid)
    byid = osyr("meeting", "agenda", "last", "2", "--day", "viernes")
    check("agenda-takes-last", byid.get("code") == "CONFIRM_REQUIRED", byid)
    check("agenda-id-alone-no-usage", osyr("meeting", "agenda", mid).get("code") != "USAGE")
    out = osyr("meeting", "agenda", "zzz")
    check("agenda-unknown-word-leads-to-show", out.get("code") == "USAGE" and "osyr meeting show" in out.get("hint", ""), out)
    out = osyr("meeting", "agenda", "7")
    check("agenda-bad-number-leads-to-show", "osyr meeting show" in out.get("hint", "") and "1 to 2" in out.get("hint", ""), out)

    # --- deleting the note offers to delete the audio; deleting the meeting asks ------------------------------
    title = m["note"]["title"]
    d = osyr("notes", "delete", title)
    d = osyr("notes", "delete", title, "--confirm", d.get("confirm") or "")
    check("note-delete-offers-audio", d.get("ok") and "osyr meeting delete" in (d.get("hint") or ""), d)
    dl = osyr("meeting", "delete")
    check("delete-asks", dl.get("code") == "CONFIRM_REQUIRED" and "cannot be undone" in dl.get("hint", ""), dl)
    dl = osyr("meeting", "delete", "--confirm", dl.get("confirm") or "-")
    check("delete-removes", dl.get("ok") and not glob.glob(os.path.join(HOME, "Recordings", "meeting-*"))
          and not meeting.meetings(), dl)

    # --- resumable: the speech server fails in the middle, then goes on where it was ------------------------
    reset_logs()
    asr_knobs(fail_at=2)
    record_one()
    m = wait_for(lambda: last_meeting() if last_meeting().get("error") else None, 120)
    check("asr-failure-recorded", m and m.get("error") == "MEETING_STT_FAILED" and m.get("phase") == "transcribing", m)
    fstarts = asr_starts()
    check("asr-stopped-after-failure", fstarts and wait_for(lambda: not any(alive(x["pid"]) for x in fstarts), 10), fstarts)
    check("failure-notice-localized", wait_for(lambda: notified("No se pudo hacer la transcripción"), 10)
          and not notified("ggml error") and not notified("MEETING_STT"), lines(os.path.join(HOME, "notify.log"))[-3:])
    done_before = meeting.progress(m)[0] if m else 0
    reset_logs()
    pr = osyr("meeting", "process")
    check("process-resumes", pr.get("ok"), pr)
    m = wait_for(lambda: last_meeting() if last_meeting().get("phase") == "done" else None, 120)
    calls = asr_requests()
    check("resume-skips-done-chunks", m and done_before >= 1 and len(calls) <= len(m["chunks"]) - done_before, (done_before, calls, pr, json.dumps(last_meeting())[:700], tools_log()[-4:]))
    check("failure-traced", any(x["tool"] == "meeting work" and x.get("code") == "MEETING_STT_FAILED" for x in tools_log()))
    osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", (m or last_meeting())["id"]]))

    # --- Catalan is not listened to: told plainly, nothing sent, nothing read as Spanish -----------------------
    from osyr import voice
    ca_line = voice.not_heard_line("es")
    reset_logs()
    record_one(["--lang", "ca"])
    m = wait_for(lambda: last_meeting() if last_meeting().get("error") else None, 120)
    check("catalan-meeting-fails-plainly", m and m.get("error") == "MEETING_LANGUAGE_NOT_HEARD"
          and m.get("phase") == "transcribing", m)
    check("catalan-meeting-nothing-sent", not asr_requests() and not asr_starts(), asr_log())
    nl = wait_for(lambda: notified("catalán"), 10)
    check("catalan-notice-is-the-plain-line", nl and any(ca_line in str(a) for a in nl)
          and not notified("No se pudo hacer la transcripción"), lines(os.path.join(HOME, "notify.log"))[-3:])
    check("catalan-failure-traced", any(x["tool"] == "meeting work" and x.get("code") == "MEETING_LANGUAGE_NOT_HEARD"
                                        for x in tools_log()))
    osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", (m or last_meeting())["id"]]))
    # no language given, the words of the first chunk are Catalan: the same, after one request, and the server ends
    reset_logs()
    asr_knobs(text="ca")
    record_one()
    m = wait_for(lambda: last_meeting() if last_meeting().get("error") else None, 120)
    check("catalan-words-fail-plainly", m and m.get("error") == "MEETING_LANGUAGE_NOT_HEARD", m)
    cs = asr_starts()
    check("catalan-words-one-request-then-stop", len(asr_requests()) == 1 and len(cs) == 1
          and wait_for(lambda: not alive(cs[0]["pid"]), 10), asr_log())
    check("catalan-words-notice", wait_for(lambda: notified(ca_line), 10), lines(os.path.join(HOME, "notify.log"))[-3:])
    check("catalan-words-not-in-transcript", not (m or {}).get("transcript") and not (m or {}).get("language"), m)
    osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", (m or last_meeting())["id"]]))

    # a weak guess pins nothing and refuses nothing: mixed words, then Catalan words with one only-Catalan word,
    # then Spanish with "va" (which Catalan shares)
    for what, text in (("weak-guess", "weak"), ("weak-catalan-guess", "weakca"), ("spanish-with-va", "va")):
        reset_logs()
        asr_knobs(text=text)
        record_one()
        m = wait_for(lambda: last_meeting() if last_meeting().get("phase") in ("done", "failed") or last_meeting().get("error") else None, 120)
        rq = asr_requests()
        if text == "va":
            check("spanish-with-va-not-refused", m and m.get("phase") == "done" and not m.get("error")
                  and m.get("language") == "es", (m, rq))
        else:
            check(what + "-pins-nothing", m and m.get("phase") == "done" and not m.get("error")
                  and not m.get("language") and len(rq) >= 2 and all(x["lang"] == "auto" for x in rq), (m, rq))
        osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", (m or last_meeting())["id"]]))
    asr_knobs()

    # a Catalan system with no language set: told plainly, no server started
    reset_logs()
    record_one(env={"LANG": "ca_ES.UTF-8"})
    m = wait_for(lambda: last_meeting() if last_meeting().get("error") else None, 120)
    check("catalan-system-fails-plainly", m and m.get("error") == "MEETING_LANGUAGE_NOT_HEARD" and not asr_log(), (m, asr_log()))
    check("catalan-system-notice", wait_for(lambda: notified(voice.not_heard_line("ca")), 10), lines(os.path.join(HOME, "notify.log"))[-3:])
    osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", (m or last_meeting())["id"]]))

    # a chunk whose pieces are not all voiced: only the voiced one is requested (talk.Stt, as the worker uses it)
    from osyr import talk
    reset_logs()
    stt = talk.Stt(server=os.path.join(BIN, "asr-server"), model=MODEL_FILE, encoder=ENCODER_FILE, threads=1)
    try:
        check("stt-stand-in-starts", stt.start(wait=30), stt.why)
        pcm = bytes(30 * RATE * 2) + voiced_samples(4).tobytes()
        text, used = stt.transcribe(pcm, "es")
        check("silent-piece-not-requested", len(asr_requests()) == 1 and stt.silent == 1 and text, (asr_requests(), stt.silent))
        stt.transcribe(bytes(34 * RATE * 2), "es")
        check("all-silent-nothing-requested", len(asr_requests()) == 1 and stt.silent == 2, (asr_requests(), stt.silent))
    finally:
        stt.stop()

    # --- the speech model is not installed ----------------------------------------------------------------------
    reset_logs()
    r = osyr("meeting", "start", "--confirm", "record-meeting", env={"OSYR_STT_MODEL": os.path.join(HOME, "gone.gguf")})
    time.sleep(1.5)
    osyr("meeting", "stop", env={"OSYR_STT_MODEL": os.path.join(HOME, "gone.gguf")})
    m = wait_for(lambda: last_meeting() if last_meeting().get("error") else None, 120)
    check("no-stt-installed", r.get("ok") and m and m.get("error") == "MEETING_NO_STT" and not asr_starts(), (m, asr_log()))
    osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", (m or last_meeting())["id"]]))

    # --- pause, and go on -------------------------------------------------------------------------------------
    reset_logs()
    asr_knobs(sleep=1.5)
    record_one()
    wait_for(asr_requests, 20)
    pa = osyr("meeting", "pause")
    m = wait_for(lambda: last_meeting() if not meeting.worker_alive(last_meeting()) else None, 20)
    check("pause-stops-work", pa.get("ok") and m and m.get("paused") and m.get("phase") != "done", m)
    pr = osyr("meeting", "process")
    m = wait_for(lambda: last_meeting() if last_meeting().get("phase") == "done" else None, 120)
    check("process-after-pause", m and m.get("phase") == "done", (pr, json.dumps(last_meeting())[:600], tools_log()[-3:]))
    asr_knobs()
    check("pause-one-server-per-run", len(asr_starts()) == 2 and not any(alive(x["pid"]) for x in asr_starts()), asr_starts())
    osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", (m or last_meeting())["id"]]))

    # --- a remote provider: nothing sent before the yes -------------------------------------------------------
    cfg = os.path.join(HOME, "config", "osyr", "ai.json")
    os.makedirs(os.path.dirname(cfg), exist_ok=True)
    json.dump({"active": "server", "providers": {"server": {"url": f"http://127.0.0.1:{PORT}/v1", "model": "big"}}}, open(cfg, "w"))
    REQUESTS.clear()
    record_one()
    m = wait_for(lambda: last_meeting() if last_meeting().get("phase") == "transcribed" and not meeting.worker_alive(last_meeting()) else None, 120)
    check("remote-waits-for-yes", m and not REQUESTS, (m and m.get("phase"), len(REQUESTS)))
    pr = osyr("meeting", "process")
    check("remote-asks", pr.get("code") == "CONFIRM_REQUIRED" and "server" in pr.get("hint", "") and "not on this computer" in pr["hint"], pr)
    pr = osyr("meeting", "process", "--confirm", pr.get("confirm") or "-")
    m = wait_for(lambda: last_meeting() if last_meeting().get("phase") == "done" else None, 120)
    check("remote-after-yes", m and REQUESTS and REQUESTS[0].get("model") == "big" and "id_slot" not in REQUESTS[0],
          (pr, json.dumps(last_meeting())[:700], tools_log()[-4:], len(REQUESTS)))
    os.unlink(cfg)
    osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", (m or last_meeting())["id"]]))

    # --- calls ---------------------------------------------------------------------------------------------
    r = osyr("meeting", "start", "--call")
    check("call-without-osyr-call-asks", r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm") == "record-call"
          and "recorded too" in r.get("hint", ""), r)
    call_state = os.path.join(RUN, "osyr", "call", "state.json")
    from osyr.call import store
    os.makedirs(os.path.dirname(store.state_file()), exist_ok=True)
    with open(store.state_file(), "w") as f:
        json.dump({"pid": os.getpid(), "call": {"state": "active", "peer": "x"}}, f)
    open(os.path.join(HOME, "swaylock-up"), "w").close()
    r = osyr("meeting", "toggle")
    os.unlink(os.path.join(HOME, "swaylock-up"))
    check("key-behind-the-lock-refused", r.get("code") == "MEETING_LOCKED" and not meeting.active(), r)
    r = osyr("meeting", "toggle")
    foot = wait_for(lambda: lines(os.path.join(HOME, "foot.log")), 10)   # (foot starts detached: under load it logs late)
    check("key-during-call-opens-question", r.get("code") == "MEETING_ASKING" and not meeting.active() and foot
          and foot[-1][-4:] == ["osyr", "meeting", "start", "--call"] and "osyr-meeting-ask" in foot[-1], (r, foot))
    r = osyr("meeting", "start")
    check("plain-start-during-call-is-the-call", r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm") == "record-call", r)
    r = osyr("meeting", "start", "--call")
    check("call-asks-with-law", r.get("code") == "CONFIRM_REQUIRED" and "law" in r.get("hint", "")
          and "tell" in r.get("hint", "") and r.get("confirm") == "record-call", r)
    reset_logs()
    r = osyr("meeting", "start", "--call", "--confirm", "record-call")
    check("call-records", r.get("ok") and r["data"]["call"], r)
    check("call-band-says-call", "LLAMADA" in meeting.bar_text(), meeting.bar_text())
    rec = lines(os.path.join(HOME, "rec.log"))
    check("call-records-mix", rec and rec[0][0] == "parecord" and any("osyr-meet-mix.monitor" in a for a in rec[0]), rec)
    time.sleep(1)
    osyr("meeting", "stop")
    pl = open(os.path.join(HOME, "pactl.log")).read()
    check("call-mix-unloaded", pl.count("\nload-module") == 3 and pl.count("unload-module") >= 3, pl.replace("\n", " | "))
    os.unlink(store.state_file())
    m = wait_for(lambda: last_meeting() if last_meeting().get("phase") == "done" else None, 120)
    osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", (m or last_meeting())["id"]]))

    # a call that starts while a room is recorded: the recording stops (the others never recorded unasked)
    reset_logs()
    r = osyr("meeting", "start", "--confirm", "record-meeting")
    time.sleep(1)
    with open(store.state_file(), "w") as f:
        json.dump({"pid": os.getpid(), "call": {"state": "active", "peer": "x"}}, f)
    st = wait_for(lambda: (meeting.read_state() if (meeting.read_state() or {}).get("phase") in ("done", "failed") else None), 20)
    check("call-starting-stops-room-recording", r.get("ok") and st and st.get("reason") == "call"
          and wait_for(lambda: notified("Empezó una llamada"), 10), (r, st))
    os.unlink(store.state_file())
    m = wait_for(lambda: last_meeting() if last_meeting().get("phase") == "done" else None, 120)
    osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", (m or last_meeting())["id"]]))

    # --- the band gone in the middle: stopped after GRACE; the recorder's program killed: recovered -----------
    reset_logs()
    r = osyr("meeting", "start", "--confirm", "record-meeting")
    time.sleep(1)
    BEATING.clear()             # the band's program stops beating (the last heartbeat stays, and ages)
    t0 = time.time()
    st = wait_for(lambda: (meeting.read_state() if (meeting.read_state() or {}).get("phase") in ("done", "failed") else None), 20)
    check("band-gone-stops-recording", r.get("ok") and st and st.get("reason") == "no_band"
          and meeting.GRACE - 1 <= time.time() - t0 <= meeting.GRACE + 6, (r, st, time.time() - t0))
    band(True)
    m = wait_for(lambda: last_meeting() if last_meeting().get("phase") == "done" else None, 120)
    osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", (m or last_meeting())["id"]]))
    r = osyr("meeting", "start", "--confirm", "record-meeting")
    time.sleep(1.5)
    pid = (meeting.read_state() or {}).get("pid")
    os.kill(pid, 9)
    wait_for(lambda: not meeting.pid_is(pid, "osyr-meetrec"), 5)
    t0 = time.time()
    meeting.bar_text()
    took = time.time() - t0
    check("band-text-never-recovers-itself", took < 0.5, took)
    st = wait_for(lambda: (meeting.read_state() if (meeting.read_state() or {}).get("phase") in ("done", "failed") else None), 20)
    m = wait_for(lambda: last_meeting() if last_meeting().get("phase") == "done" else None, 120)
    check("killed-recorder-recovered", r.get("ok") and st and st.get("reason") == "crashed" and m and m.get("audio")
          and m.get("seconds", 0) > 0, (st, m))
    osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", (m or last_meeting())["id"]]))

    # --- its microphone unplugged in the middle: the recorder never ends by itself (a call's reads a mixing sink),
    # the recording looks and stops with mic_lost ---------------------------------------------------------------
    reset_logs()
    r = osyr("meeting", "start", "--confirm", "record-meeting")
    rec = wait_for(lambda: lines(os.path.join(HOME, "rec.log")), 10)
    check("room-recorder-pinned", rec and "alsa_input.test-mic" in rec[0]
          and "{ node.dont-reconnect = true }" in rec[0], rec)
    time.sleep(1)
    open(os.path.join(HOME, "mic-gone"), "w").close()
    st = wait_for(lambda: (meeting.read_state() if (meeting.read_state() or {}).get("phase") in ("done", "failed")
                           else None), 20)
    os.unlink(os.path.join(HOME, "mic-gone"))
    check("mic-unplugged-stops-recording", r.get("ok") and st and st.get("reason") == "mic_lost", (r, st))
    m = wait_for(lambda: last_meeting() if last_meeting().get("phase") == "done" else None, 120)
    osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", (m or last_meeting())["id"]]))

    # --- delete while the worker runs: it stops, and nothing comes back ---------------------------------------
    reset_logs()
    asr_knobs(sleep=2)
    record_one()
    wait_for(asr_requests, 20)
    m = last_meeting()
    notes_before = set(glob.glob(os.path.join(HOME, "Notes", "*.md")))
    dl = osyr("meeting", "delete", "--confirm", meeting.token_for(["delete", m["id"]]))
    worker_gone = not meeting.pid_is(m.get("worker") or 0, "osyr-meetwork")
    time.sleep(5)
    asr_knobs()
    check("delete-stops-worker", dl.get("ok") and worker_gone, (dl, m.get("worker")))
    check("delete-stops-asr-server", asr_starts() and not any(alive(x["pid"]) for x in asr_starts()), asr_starts())
    check("delete-nothing-comes-back", not os.path.exists(meeting.mdir(m["id"])) and not meeting.meetings()
          and set(glob.glob(os.path.join(HOME, "Notes", "*.md"))) == notes_before,
          (os.path.exists(meeting.mdir(m["id"])) and os.listdir(meeting.mdir(m["id"]))))

    # --- no band, no recording; a recorder that fails ---------------------------------------------------------
    r = osyr("meeting", "start", "--confirm", "record-meeting", env={"FAKE_BAR_FAILS": "1"})
    check("no-band-no-recording", r.get("code") == "MEETING_NO_INDICATOR", r)
    r = osyr("meeting", "start", "--confirm", "record-meeting", env={"FAKE_REC_FAIL": "1"})
    check("recorder-failure-shown", r.get("code") == "MEETING_START_FAILED" and "no such device" in json.dumps(r), r)
    band(False)
    r = osyr("meeting", "start", "--confirm", "record-meeting")
    check("band-not-on-screen-no-recording", r.get("code") == "MEETING_START_FAILED" and "red mark" in json.dumps(r), r)
    band(True)
    check("failed-start-leaves-no-meeting", not meeting.meetings(), [m.get("phase") for m in meeting.meetings()])

    # --- pieces of the logic ----------------------------------------------------------------------------------
    p = meeting.parse_notes('Sure! ```json\n{"points": ["a"], "actions": ["call Bob", {"task": "x", "when": "friday"}]}\n```')
    check("parse-notes-lenient", p and p["actions"][0]["task"] == "call Bob" and p["actions"][1]["when"] == "friday", p)
    check("parse-notes-garbage", meeting.parse_notes("no json here") is None)
    long = "\n".join(f"[00:{i:02d}] " + "palabra " * 300 for i in range(20))
    ps = meeting.pieces(long)
    check("pieces-fit", len(ps) > 1 and all(len(x) <= meeting.MAP_CHARS for x in ps) and
          sum(x.count("palabra") for x in ps) == long.count("palabra"), [len(x) for x in ps])
    # a WAV as libsndfile writes it: a LIST chunk before 'data'
    def wav_with_list(path, data_size, samples):
        fmt = ((1).to_bytes(2, "little") + (1).to_bytes(2, "little") + (16000).to_bytes(4, "little")
               + (32000).to_bytes(4, "little") + (2).to_bytes(2, "little") + (16).to_bytes(2, "little"))
        info = b"INFOISFT" + (14).to_bytes(4, "little") + b"Lavf60.3.100\0\0"
        body = (b"WAVE" + b"fmt " + (16).to_bytes(4, "little") + fmt + b"LIST" + len(info).to_bytes(4, "little") + info
                + b"data" + data_size.to_bytes(4, "little") + samples)
        with open(path, "wb") as f:
            f.write(b"RIFF" + (len(body)).to_bytes(4, "little") + body)
    samples = array.array("h", [1000] * 16000 + [7] * 16000).tobytes()
    w = os.path.join(HOME, "list.wav")
    wav_with_list(w, len(samples), samples)
    before = open(w, "rb").read()
    check("wav-list-chunk-left-alone", meeting.fix_wav(w) and open(w, "rb").read() == before)
    check("wav-list-chunk-seconds", abs(meeting.audio_seconds(w) - 2.0) < 0.001, meeting.audio_seconds(w))
    check("wav-list-chunk-samples", list(meeting.read_pcm(w, 0, 2)) == [1000, 1000]
          and list(meeting.read_pcm(w, 16000, 16002)) == [7, 7], list(meeting.read_pcm(w, 0, 2)))
    wav_with_list(w, 0, samples)
    with wave.open(w) as x:
        pass
    check("wav-list-chunk-killed-repaired", meeting.fix_wav(w) and abs(meeting.audio_seconds(w) - 2.0) < 0.001
          and wave.open(w).getnframes() == 32000, meeting.audio_seconds(w))

    # find: whole ids, a start that fits one, numbers; never the end of an id
    for mid in ("20261205-100000", "20261206-100000"):
        meeting.update(mid, id=mid, started=1, phase="done")
    check("find-exact", (meeting.find("20261205-100000") or {}).get("id") == "20261205-100000")
    check("find-prefix", (meeting.find("20261205") or {}).get("id") == "20261205-100000")
    check("find-ambiguous-prefix", meeting.find("2026120") is None)
    check("find-no-suffix", meeting.find("100000") is None and meeting.find("6-100000") is None)
    check("find-number", (meeting.find("1") or {}).get("id") == "20261206-100000")

    # an action item whose title starts with '--' is a title, not an option
    meeting.update("20261206-100000", language="es", actions=[{"task": "--help al equipo", "who": "", "when": "viernes 10:00"}])
    ag = osyr("meeting", "agenda", "--id", "20261206-100000")
    ag = osyr("meeting", "agenda", "--id", "20261206-100000", "--confirm", ag.get("confirm") or "-")
    check("agenda-title-with-dashes", ag.get("ok") and len(ag["data"]["added"]) == 1
          and "--help al equipo" in json.dumps(osyr("agenda", "find", "equipo"), ensure_ascii=False), ag)
    for mid in ("20261205-100000", "20261206-100000"):
        shutil.rmtree(meeting.mdir(mid), ignore_errors=True)

    # the summary waits while the chat uses the model; a server with one slot
    p = {"local": True, "name": "local", "url": f"http://127.0.0.1:{PORT}/v1"}
    CHAT_BUSY.append(1)
    check("chat-busy-seen", meeting.chat_busy(p))
    done = []
    th = threading.Thread(target=lambda: done.append(meeting.ask_notes("You take the notes x", "y", p)), daemon=True)
    th.start()
    time.sleep(2.5)
    waited = not done
    CHAT_BUSY.clear()
    th.join(20)
    check("summary-waits-for-chat", waited and done, (waited, done))
    ONE_SLOT.append(1)
    REQUESTS.clear()
    try:
        got = meeting.ask_notes("You take the notes x", "y", p)
    except Exception as e:  # noqa: BLE001
        got = repr(e)
    ONE_SLOT.clear()
    check("summary-one-slot-fallback", isinstance(got, dict) and "id_slot" not in REQUESTS[-1], (got, REQUESTS[-1:]))

    keys = set(meeting.WORDS["en"])
    check("seven-languages", set(meeting.WORDS) == set(meeting.LANGS) and all(set(meeting.WORDS[l]) == keys for l in meeting.LANGS))
    check("seven-languages-call-notice", len({meeting.WORDS[l]["call_notice"] for l in meeting.LANGS}) == 7)
    check("catalan-others-plural", "també es graven els altres" in meeting.WORDS["ca"]["band_call"])

    # the key: starts and stops when unlocked; on the locked screen it only stops
    conf = open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "etc", "sway", "config.d", "60-osyr-screenrec.conf")).read()
    keys_m = [x.split() for x in conf.splitlines() if "Mod1+m" in x and x.startswith("bindsym")]
    check("key-start-not-on-locked-screen", ["bindsym", "$mod+Mod1+m", "exec", "osyr", "meeting", "toggle"] in keys_m
          and all("--locked" not in k for k in keys_m if "toggle" in k)
          and ["bindsym", "--locked", "$mod+Mod1+m", "exec", "osyr", "meeting", "stop"] in keys_m, keys_m)
    mako = open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "etc", "xdg", "mako", "config")).read()
    check("overlay-above-fullscreen", '[app-name="OSYR recording"]\nlayer=overlay' in mako)
    # bench: the start and call families reach the question; the agenda family needs the list path
    fam = open(os.path.join(ROOT, "bench", "wordings", "meeting-start-es.toml")).read()
    fam_call = open(os.path.join(ROOT, "bench", "wordings", "meeting-call-en.toml")).read()
    fam_ag = open(os.path.join(ROOT, "bench", "wordings", "meeting-agenda-es.toml")).read()
    check("bench-pretend-desktop", "[setup.meeting]\ndesktop = true" in fam and "call = true" in fam_call
          and "asked_confirmation >= 1" in fam and "asked_confirmation >= 1" in fam_call)
    check("bench-agenda-list-path", "called osyr agenda add" not in fam_ag.replace("not called osyr agenda add", "")
          and "called osyr meeting agenda ok" in fam_ag)

    # --- the chat: which commands ask, the tool's line, outside content ---------------------------------------
    loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
    loader.exec_module(chat)
    ro = lambda c: chat.is_read_only(c.split())  # noqa: E731
    check("chat-stop-status-unasked", ro("meeting stop") and ro("meeting status") and ro("meeting show") and ro("meeting list"))
    unasked = lambda c: any(tuple(c.split()[:len(u)]) == u for u in chat.UNASKED)  # noqa: E731
    check("chat-start-asks-its-own", not ro("meeting start") and unasked("meeting start --call") and unasked("meeting agenda 1")
          and unasked("meeting delete"))
    desc = chat.TOOLS[0]["function"]["description"]
    check("chat-tool-line", "meeting start [--call]" in desc, desc[-400:])
    import types
    sess = types.SimpleNamespace(provider={"local": True, "name": "local"}, tainted=False, from_app=None, tools=True)
    r = chat.run_osyr("meeting toggle", sess)
    check("chat-toggle-refused", r.get("code") == "USER_ONLY" and not meeting.active(), r)
    for cmd in ("meeting status", "meeting agenda"):
        sess.from_app = None
        r = chat.run_osyr(cmd, sess)
        check("chat-marks-" + cmd.split()[1], sess.from_app == ("meetings", cmd.split()[1]), (r, sess.from_app))

    # --- one real run: the image's asr-server on a short spoken fixture (only if built) ----------------------
    real()

    band(False)
    shutil.rmtree(HOME, ignore_errors=True)
    print(f"{TOTAL - len(FAILED)}/{TOTAL} meeting cases pass")
    return 1 if FAILED else 0


def real():
    target = os.path.join(ROOT, "build", "output", "target")
    server = os.path.join(target, "opt", "asr", "bin", "asr-server")
    models = os.path.join(target, "usr", "share", "osyr", "models", "stt")
    espeak = os.path.join(target, "usr", "bin", "espeak")
    gguf = sorted(glob.glob(os.path.join(models, "*.gguf")))
    enc = [f for f in gguf if os.path.basename(f).startswith("mmproj-")]
    dec = [f for f in gguf if f not in enc]
    if not (os.path.exists(server) and dec and enc and os.path.exists(espeak)):
        print("skip real-asr: the image's asr-server and speech model are not built here "
              f"(looked in {target}/opt/asr and {models})")
        return
    loader = [os.path.join(target, "lib", "ld-linux-x86-64.so.2"), "--library-path"]
    libs = f"{target}/opt/asr/lib:{target}/usr/lib:{target}/lib"
    # the image's binary runs with its own glibc and libraries: a wrapper the server's argv goes through. Its ggml
    # looks for the CPU code in /opt/asr/lib (GGML_BACKEND_DIR), which is not this machine's: the variant is named
    # (as tests/run.py does; without it the server aborted, "GGML_ASSERT(device) failed", night test of 18 Dec 2026)
    flags = open("/proc/cpuinfo").read()
    variant = "haswell" if " avx2" in flags else "sandybridge" if " avx" in flags else "x64"
    backend = f"{target}/opt/asr/lib/libggml-cpu-{variant}.so"
    wrapper = os.path.join(BIN, "real-asr-server")
    with open(wrapper, "w") as f:
        f.write("#!/bin/sh\nexec env GGML_BACKEND_PATH=%s %s %s %s %s \"$@\"\n"
                % (shlex.quote(backend), loader[0], loader[1], libs, server))
    os.chmod(wrapper, 0o755)
    said = os.path.join(HOME, "said.wav")
    # (long enough for a sure guess: "Hola, esto es la prueba de la reunión. Decidimos retrasar el lanzamiento al
    # lunes." alone shares most of its common words with Catalan, voice.guess_language 0.14 < GUESS_SURE, and a
    # meeting pins only a sure guess)
    subprocess.run(loader + [f"{target}/usr/lib:{target}/lib", espeak, "-v", "es", "-s", "140", "-w", said,
                             "Hola, esto es la prueba de la reunión. Decidimos retrasar el lanzamiento al lunes porque "
                             "todavía no está todo listo y queremos hacerlo bien."],
                   env=dict(os.environ, ESPEAK_DATA_PATH=f"{target}/usr/share"), capture_output=True, timeout=60)
    out = os.path.join(HOME, "said16.wav")
    subprocess.run(["/usr/bin/ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", said, "-ar", "16000", "-ac", "1", out],
                   capture_output=True, timeout=60)
    if not os.path.exists(out):
        print("skip real-asr: no fixture (espeak or ffmpeg)")
        return
    os.environ["OSYR_ASR_SERVER"], os.environ["OSYR_STT_MODEL"], os.environ["OSYR_STT_ENCODER"] = wrapper, dec[0], enc[0]
    pcm = meeting.read_pcm(out, 0, int(meeting.audio_seconds(out) * RATE)).tobytes()
    rec = meeting.Recogniser()
    t0 = time.time()
    try:
        text, lang = rec.run(pcm, "auto")
    finally:
        rec.stop()
    check("real-asr-transcribes", "lunes" in text.lower() and lang == "es", (text, lang))
    print(f"real asr: {time.time() - t0:.1f} s (with the model loading) for {len(pcm) / 32000:.1f} s of speech")


if __name__ == "__main__":
    sys.exit(main())
