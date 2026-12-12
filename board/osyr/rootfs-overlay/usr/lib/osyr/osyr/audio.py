"""osyr audio — sound: default output and microphone, volume, mute, test, and
the assistant's voice (which speaker reads aloud, how fast it listens).

Everything goes through PipeWire, which serves native, ALSA and PulseAudio
applications. The state is read from pw-dump (JSON); the volume is changed
with wpctl (WirePlumber). Maximum volume 100 %: no amplification, no clipping.
"""
import json
import os
import re
import shutil
import subprocess
import signal
import sys
import tempfile
import time
import wave

from . import miclevel as ml
from . import voice as vc
from .image import USER_AGENT, file_sha256
from .result import REPORT, Result, fail

SINK, SOURCE = "@DEFAULT_AUDIO_SINK@", "@DEFAULT_AUDIO_SOURCE@"
STEP = 5
# Said in the results the person asks again and again when it does not get better (12 Dec 2026, pilot 5: in the
# held-out exam the models went on tuning the microphone for ever and never said /report)
STILL_BAD = "Still bad after this (it does not hear, it is slow or noisy)? Stop trying: the user types /report in the chat."


def run(args, timeout=10):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, "", str(e)


def get_volume(target):
    """(percentage, muted) or None. wpctl: 'Volume: 0.40 [MUTED]'."""
    rc, out, _ = run(["wpctl", "get-volume", target])
    m = re.search(r"Volume:\s*([\d.]+)(.*)", out) if rc == 0 else None
    if not m:
        return None
    return round(float(m.group(1)) * 100), "MUTED" in m.group(2)


def devices():
    """Audio outputs and inputs, and which ones are the defaults."""
    rc, out, _ = run(["pw-dump"], timeout=15)
    try:
        objs = json.loads(out) if rc == 0 else []
    except ValueError:
        objs = []
    defaults = {}
    for o in objs:
        if o.get("type") == "PipeWire:Interface:Metadata" and \
                (o.get("props") or {}).get("metadata.name") == "default":
            for m in o.get("metadata") or []:
                if m.get("key") in ("default.audio.sink", "default.audio.source"):
                    v = m.get("value")
                    defaults[m["key"]] = v.get("name") if isinstance(v, dict) else v
    sinks, sources = [], []
    for o in objs:
        props = (o.get("info") or {}).get("props") or {}
        cls = props.get("media.class")
        if cls not in ("Audio/Sink", "Audio/Source"):
            continue
        d = {"id": o.get("id"), "name": props.get("node.name"),
             "description": props.get("node.description") or props.get("node.nick")}
        if cls == "Audio/Sink":
            d["default"] = d["name"] == defaults.get("default.audio.sink")
            sinks.append(d)
        else:
            d["default"] = d["name"] == defaults.get("default.audio.source")
            sources.append(d)
    return sinks, sources


def refresh_bar():
    vc.refresh_bar()


def no_audio():
    rc, _, err = run(["wpctl", "status"])
    if rc != 0:
        return fail("AUDIO_NO_SERVICE", "Run: systemctl --user status pipewire wireplumber",
                    {"error": err.strip()}, text="The sound service (PipeWire) is not running.")
    return fail("AUDIO_NO_DEVICE", "The sound card may not be supported. " + REPORT,
                text="No sound device found.")


def status(args):
    sinks, sources = devices()
    out_v, in_v = get_volume(SINK), get_volume(SOURCE)
    if not sinks or out_v is None:
        return no_audio()
    data = {"output": {"volume": out_v[0], "muted": out_v[1],
                       "device": next((s["description"] for s in sinks if s["default"]), None)},
            "input": None if in_v is None else
            {"volume": in_v[0], "muted": in_v[1],
             "device": next((s["description"] for s in sources if s["default"]), None)},
            "outputs": sinks, "inputs": sources}
    lines = [f'Output: {data["output"]["device"]}  {"MUTED" if out_v[1] else str(out_v[0]) + "%"}']
    if in_v:
        lines.append(f'Mic:    {data["input"]["device"]}  {"MUTED" if in_v[1] else str(in_v[0]) + "%"}')
    else:
        lines.append("Mic:    none")
    return Result(True, "OK", data, STILL_BAD, text="\n".join(lines))


def volume(args):
    target = SOURCE if args.mic else SINK
    cur = get_volume(target)
    if cur is None:
        return no_audio()
    lvl = (args.level or "").strip().rstrip("%")
    if not lvl:
        return Result(True, "OK", {"volume": cur[0], "muted": cur[1]},
                      text=f'{"Mic" if args.mic else "Volume"}: {cur[0]}%' + (" (muted)" if cur[1] else ""))
    try:
        pct = {"up": cur[0] + STEP, "down": cur[0] - STEP}.get(lvl)
        pct = int(lvl) if pct is None else pct
    except ValueError:
        return fail("AUDIO_BAD_LEVEL", "Use: osyr audio volume [up|down|0-100]", {"level": lvl})
    pct = max(0, min(100, pct))
    rc, _, err = run(["wpctl", "set-volume", target, f"{pct / 100:.2f}"])
    if rc != 0:
        return fail("AUDIO_FAILED", "Run: osyr audio status", {"error": err.strip()})
    if pct > 0 and cur[1] and lvl == "up":
        run(["wpctl", "set-mute", target, "0"])  # raising the volume unmutes
    if args.mic:
        _forget_mic_level()
    refresh_bar()
    return Result(True, "OK", {"volume": pct}, text=f'{"Mic" if args.mic else "Volume"}: {pct}%')


def _forget_mic_level():
    """The person set the microphone's volume themselves: a level kept by osyr audio mic level (or lowered by
    OSYR) must not put it back at the next start."""
    try:
        level, _ = ml.open_level()
        if level is not None:
            ml.forget(level)
    except Exception:  # noqa: BLE001 (the volume is set either way)
        pass


def mute(args):
    target = SOURCE if args.mic else SINK
    if get_volume(target) is None:
        return no_audio()
    state = {"on": "1", "off": "0", None: "toggle", "toggle": "toggle"}[args.state]
    rc, _, err = run(["wpctl", "set-mute", target, state])
    if rc != 0:
        return fail("AUDIO_FAILED", "Run: osyr audio status", {"error": err.strip()})
    now = get_volume(target)
    refresh_bar()
    if args.mic:
        return mic_result(now)
    return Result(True, "OK", {"muted": now[1] if now else None},
                  text=f'Sound {"muted" if now and now[1] else "on"}.')


def mic_result(now):
    """The microphone's state in plain words: 'mute ... off' reads easily as 'microphone off'."""
    muted = now[1] if now else None
    if muted is None:
        return Result(True, "OK", {"muted": None, "microphone": None}, "Run: osyr audio status",
                      text="Could not read the microphone's state.")
    return Result(True, "OK", {"muted": muted, "microphone": "muted" if muted else "on"},
                  "Turn it back on: osyr audio mic unmute" if muted else "Mute it: osyr audio mic mute",
                  text="Microphone muted: it hears nothing." if muted else "Microphone on: it can hear.")


# audio mic <word>: what the microphone should be. 'off' is the microphone off, i.e. muted
MIC_STATES = {"mute": "1", "off": "1", "unmute": "0", "on": "0"}


def mic(args):
    if args.state == "level":
        return mic_level(args)
    if args.state == "check":
        return mic_check(args)
    if args.value:
        return fail("AUDIO_BAD_LEVEL", "Use: osyr audio mic [mute|unmute|level [auto|low|medium|high|0-100]|check]",
                    {"value": args.value})
    cur = get_volume(SOURCE)
    if cur is None:
        return no_audio()
    if args.state:
        rc, _, err = run(["wpctl", "set-mute", SOURCE, MIC_STATES[args.state]])
        if rc != 0:
            return fail("AUDIO_FAILED", "Run: osyr audio status", {"error": err.strip()})
        cur = get_volume(SOURCE)
        refresh_bar()
    return mic_result(cur)


NO_MIXER_HINT = ("This microphone's level cannot be changed by OSYR (no gain control on its card, a Bluetooth or "
                 "virtual microphone): lower it in the program or device itself, or with osyr audio volume --mic.")


def _mixer():
    """(Mixer, None) or (None, the failure) for the card behind the default microphone."""
    mixer, why = ml.open_level()
    if mixer is None:
        return None, fail("AUDIO_NO_MIXER", NO_MIXER_HINT, {"why": why},
                          text=f"The microphone's hardware level cannot be read here: {why}.")
    return mixer, None


def _level_data(mixer):
    entry = ml.saved(mixer) or {}
    return {"card": mixer.label, "by": mixer.kind, "level": mixer.describe(), "percent": mixer.percent(),
            "gain_db": None if mixer.gain_db() is None else round(mixer.gain_db(), 1),
            "mode": entry.get("mode", "auto"),
            "controls": mixer.controls()}


def mic_level(args):
    """osyr audio mic level [auto|low|medium|high|<percent>|restore]: the card's own gain (boost and
    capture), not PipeWire's volume. A level chosen here is kept and put back at each session; OSYR
    then leaves it alone ('auto' lets it lower the level by itself again when the sound clips)."""
    word = (args.value or "").strip().lower().rstrip("%")
    if word == "restore":  # (the session's start: quiet, never a failure)
        changed = ml.restore()
        return Result(True, "OK", {"changed": [f"{n} {o}->{v}" for n, o, v in changed]},
                      text=f"Put back {len(changed)} level(s)." if changed else "Nothing to put back.")
    mixer, err = _mixer()
    if mixer is None:
        return err
    if not word:
        d = _level_data(mixer)
        pct = f"{d['percent']}%, " if d["percent"] is not None else ""
        how = ("chosen by you" if d["mode"] == "manual" else "automatic: lowered by itself when the sound clips")
        return Result(True, "OK", d, "Change it: osyr audio mic level low|medium|high|<0-100>; test it: osyr audio mic check. "
                      + STILL_BAD,
                      text=f"Microphone level: {pct}{d['level']} ({how}).")
    if word == "auto":
        ml.save_card(mixer, "auto", "chosen")
        d = _level_data(mixer)
        return Result(True, "OK", d, text="Microphone level: automatic. OSYR lowers it by itself when the sound "
                      f"clips (now: {d['level']}).")
    if word not in ml.NAMED and not re.fullmatch(r"\d{1,3}", word):  # (no "-0", "+5", "1e2": only digits or a word)
        return fail("AUDIO_BAD_LEVEL", "Use: osyr audio mic level [auto|low|medium|high|0-100]", {"level": word})
    pct = ml.NAMED[word] if word in ml.NAMED else int(word)
    if not 0 <= pct <= 100:
        return fail("AUDIO_BAD_LEVEL", "A percentage from 0 to 100.", {"level": word})
    changed, error = ml.apply(mixer, mixer.for_percent(pct))
    if error:
        return fail("AUDIO_FAILED", "Run: osyr audio status", {"error": error, "changed": len(changed)},
                    text=f"The microphone's level could not be changed: {error}")
    ml.save_card(mixer, "manual", word)
    d = _level_data(mixer)
    return Result(True, "OK", dict(d, changed=[f"{n} {o}->{v}" for n, o, v in changed]),
                  "Test it while you speak: osyr audio mic check. Back to automatic: osyr audio mic level auto",
                  text=f"Microphone level {word if word in ml.NAMED else str(pct) + '%'}: {d['level']}.")


def record_seconds(seconds, out):
    """Records the default microphone (16 kHz mono) for that long. None, or what went wrong."""
    try:
        p = subprocess.Popen(["pw-record", "--rate", "16000", "--channels", "1", "--format", "s16", out],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             start_new_session=True)
    except OSError as e:
        return f"pw-record could not start: {e.strerror or type(e).__name__}"
    end = time.monotonic() + seconds
    while time.monotonic() < end and p.poll() is None:
        time.sleep(0.05)
    if p.poll() is not None:
        err = (p.stderr.read() or b"").decode("utf-8", "replace").strip()
        return f"pw-record ended by itself (exit {p.returncode}){': ' + err[:120] if err else ''}"
    p.send_signal(signal.SIGINT)  # (it closes the WAV properly)
    try:
        p.wait(3)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
    return None


def mic_check(args):
    """osyr audio mic check: records a few seconds while the person speaks and says how it sounds
    (peak, floor, clipping) and what to do. Nothing is kept: the recording is deleted at once."""
    if get_volume(SOURCE) is None:
        return no_audio()
    secs = max(2, min(15, int(getattr(args, "seconds", 5) or 5)))
    mixer, _ = ml.open_level()
    fd, wav = tempfile.mkstemp(suffix=".wav", prefix="osyr-mic-check-")
    os.close(fd)
    try:
        print(f"Speak now, as you would to the assistant, for {secs} seconds...", file=sys.stderr, flush=True)
        why = record_seconds(secs, wav)
        if why:
            return fail("AUDIO_RECORD_FAILED", "Run: osyr audio status", {"error": why},
                        text=f"Could not record: {why}.")
        try:
            with wave.open(wav, "rb") as w:
                if w.getsampwidth() != 2:
                    raise wave.Error("not 16-bit")
                pcm = w.readframes(w.getnframes())
                if w.getnchannels() > 1:  # (the first channel)
                    pcm = b"".join(pcm[i:i + 2] for i in range(0, len(pcm), 2 * w.getnchannels()))
        except (OSError, EOFError, wave.Error) as e:
            return fail("AUDIO_RECORD_FAILED", REPORT, {"error": type(e).__name__}, text="The recording could not be read.")
    finally:
        try:
            os.unlink(wav)
        except OSError:
            pass
    a = ml.analyze(pcm)
    verdict, advice = ml.advice(a)
    d = dict(a, verdict=verdict, advice=advice)
    if mixer is not None:
        d.update(level=mixer.describe(), percent=mixer.percent(), mode=(ml.saved(mixer) or {}).get("mode", "auto"))
    lines = [f"Loudest: {a['peak_db']:.0f} dB, speech: {a['speech_db']:.0f} dB, room: {a['floor_db']:.0f} dB, "
             f"clipped: {a['clipped_pct']:.1f}% of the time ({a['seconds']:.0f} s).",
             (f"Level now: {d['level']}." if mixer is not None else "Level: not adjustable by OSYR here."), advice]
    return Result(True, "OK", d, STILL_BAD, text="\n".join(lines))


def test(args):
    """Says a sentence through the default output (espeak -> pw-play)."""
    if get_volume(SINK) is None:
        return no_audio()
    text = args.text or "OSYR sound test. Prueba de sonido."
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
        wav = f.name
    try:
        rc, _, err = run(["espeak", "-v", args.voice, "-w", wav, text], timeout=30)
        if rc != 0:
            return fail("AUDIO_TTS_FAILED", None, {"error": err.strip()})
        rc, _, err = run(["pw-play", wav], timeout=60)
        if rc != 0:
            return fail("AUDIO_FAILED", "Run: osyr audio status", {"error": err.strip()})
    finally:
        os.unlink(wav)
    return Result(True, "OK", {"text": text}, STILL_BAD, text="Played a test sound.")


# A sentence to hear each voice with
SAMPLES = {"es": "Hola, esta es mi voz.", "en": "Hello, this is my voice.",
           "ca": "Hola, aquesta és la meva veu.", "de": "Hallo, das ist meine Stimme.",
           "fr": "Bonjour, voici ma voix.", "it": "Ciao, questa è la mia voce.",
           "pt": "Olá, esta é a minha voz."}


def _lang(args):
    return vc.lang_code(getattr(args, "lang", None))


def voice_status(args):
    lang = _lang(args)
    n = vc.speakers(lang)
    name = ""
    try:  # e.g. "es_ES-sharvard-medium:1"
        name = open(os.path.join(vc.PIPER_DIR, lang, "voice")).read().split(":")[0].split("-")[1]
    except (OSError, IndexError):
        pass
    listen = "fast" if vc.prefs().get("listen") == "fast" else "accurate"
    fast_file = os.path.join(vc.USER_MODELS, vc.FAST_MODEL["file"])
    data = {"language": lang, "heard_as": vc.usual_language(), "voice": name or ("espeak" if not n else ""), "speakers": n,
            "speaker": vc.speaker(lang) + 1 if n else None, "listen": listen,
            "fast_downloaded": os.path.exists(fast_file), "listen_model": os.path.basename(vc.model() or "")}
    if n > 1:
        speak = (f'Voice: {name or "Piper"} ({lang}), speaker {data["speaker"]} of {n}. '
                 f"Change it: osyr audio voice speaker <1-{n}>")
    elif n == 1:
        speak = f'Voice: {name or "Piper"} ({lang}), the only speaker in this language.'
    else:
        speak = f"Voice: eSpeak ({lang}): there is no natural voice for this language."
    hear = ("Listening: fast (whisper base: about twice as fast, makes more mistakes)." if listen == "fast" else
            "Listening: accurate (whisper small). On a slow computer: osyr audio voice listen fast")
    engine, why = vc.tts_engine(lang)
    data.update(engine=engine, engine_why=why, engine_choice=vc.engine_choice())
    if n and engine == "espeak":
        speak += f" In use now: the fast voice (eSpeak), {ENGINE_WHY.get(why, why)}; osyr audio voice engine natural for this one."
    return Result(True, "OK", data, STILL_BAD, text=speak + "\n" + hear)


def voice_speaker(args):
    lang = _lang(args)
    n = vc.speakers(lang)
    if n == 0:
        return fail("VOICE_NO_PIPER", None, {"language": lang},
                    text=f"There is no natural voice for '{lang}' (it uses eSpeak, with one voice).")
    if not 1 <= args.number <= n:
        return fail("VOICE_BAD_SPEAKER", f"Choose 1 to {n}.", {"language": lang, "speakers": n},
                    text=f"The '{lang}' voice has {n} speaker(s): choose 1 to {n}.")
    p = vc.prefs()
    if not isinstance(p.get("speaker"), dict):  # a hand-edited or old file
        p["speaker"] = {}
    p["speaker"][lang] = args.number - 1
    vc.save_prefs(p)
    if not args.quiet:
        vc.speak(SAMPLES.get(lang, SAMPLES["en"]), lang)
    return Result(True, "OK", {"language": lang, "speaker": args.number, "speakers": n},
                  text=f"Speaker {args.number} of {n} for '{lang}'. Spoken answers use it from now on.")


NET_HINT = "Check the Internet connection: osyr net status"


def _download_fast():
    """Downloads whisper base to the person's folder (resumable, like the system update)
    and checks its sha256. None, or (what went wrong, hint)."""
    m = vc.FAST_MODEL
    os.makedirs(vc.USER_MODELS, exist_ok=True)
    dst = os.path.join(vc.USER_MODELS, m["file"])
    part = dst + ".part"
    have = os.path.getsize(part) if os.path.exists(part) else 0
    need = m["size"] - have + 64 * 1024 * 1024  # a margin so the home folder is not left full
    free = shutil.disk_usage(vc.USER_MODELS).free
    if free < need:
        return (f"not enough free space ({need >> 20} MB needed, {free >> 20} MB free)",
                "Free some space in your folder: osyr disk list")
    tty = sys.stderr.isatty()
    print("Downloading the fast listening model (60 MB)" + (f", resuming at {have >> 20} MB" if have else "")
          + "...", file=sys.stderr, flush=True)
    try:
        p = subprocess.run(["curl", "-fL", "-C", "-", "--retry", "5", "--retry-delay", "5",
                            "-A", USER_AGENT, "-o", part, m["url"]] + (["-#"] if tty else ["-sS"]),
                           stdin=subprocess.DEVNULL, timeout=3600)
    except OSError as e:
        return str(e), REPORT
    except subprocess.TimeoutExpired:
        return "the download took too long; run it again to resume it", NET_HINT
    if p.returncode != 0:
        return "the download stopped; run it again to resume it", NET_HINT
    try:
        if os.path.getsize(part) != m["size"]:
            os.unlink(part)
            return "the downloaded file has the wrong size; try again", NET_HINT
        if file_sha256(part) != m["sha256"]:
            os.unlink(part)
            return "the download is corrupt (checksum mismatch); try again", NET_HINT
        os.replace(part, dst)
    except OSError as e:
        return str(e), REPORT
    return None


def voice_language(args):
    """The language spoken to the microphone: a code, or 'auto' (whisper's own guess, helped by
    the last language it was sure of)."""
    code = args.code.lower()
    if code != "auto" and not re.fullmatch(r"[a-z]{2,3}", code):
        return fail("VOICE_BAD_LANGUAGE", "A language code such as es, en, fr, de, it, pt, ca; or auto.",
                    {"language": args.code})
    p = vc.prefs()
    p.pop("language", None)
    if code != "auto":
        p["language"] = code
    vc.save_prefs(p)
    return Result(True, "OK", {"language": code}, text=(
        "The language of what you say is detected by itself again." if code == "auto" else
        f"What you say is taken as {code} whenever the recognition is not sure of the language."))


ENGINE_WORDS = {"piper": "natural (Piper)", "espeak": "fast (eSpeak)"}
ENGINE_WHY = {"chosen": "you chose it", "auto-slow": "automatic: the natural voice was measured too slow here",
              "auto-fast": "automatic", "no-voice": "there is no natural voice for this language"}


def voice_engine(args):
    """osyr audio voice engine [auto|natural|fast]: which program says the answers. natural is Piper
    (sounds human; on a slow computer each sentence takes seconds to start), fast is eSpeak (instant,
    robotic), auto (the default) uses Piper unless conversation mode measured it too slow here."""
    lang = vc.lang_code(None)
    if args.mode:
        p = vc.prefs()
        p.pop("engine", None)
        if args.mode != "auto":
            p["engine"] = args.mode
        vc.save_prefs(p)
    engine, why = vc.tts_engine(lang)
    m = vc.tts_measure()
    data = {"choice": vc.engine_choice(), "engine": engine, "why": why, "language": lang, "measure": m}
    text = f"Voice: {ENGINE_WORDS[engine]}, {ENGINE_WHY.get(why, why)}."
    if m:
        text += f" (The natural voice took {m['seconds']:.1f} s for a short sentence here.)"
    hint = {"auto": "Choose: osyr audio voice engine natural (human, slower) or fast (instant, robotic)",
            "natural": "Back to automatic: osyr audio voice engine auto",
            "fast": "Back to automatic: osyr audio voice engine auto"}[data["choice"]]
    return Result(True, "OK", data, hint, text=text)


def _switch(key, value, default="on"):
    """A voice.json on/off setting: set it (when given) and return what it is."""
    p = vc.prefs()
    if value:
        p.pop(key, None)
        if value != default:
            p[key] = value
        vc.save_prefs(p)
    return p.get(key, default)


def voice_echo(args):
    """osyr audio voice echo [on|off|auto]: the echo canceller of conversation mode. It lets the person speak
    over the assistant at a normal voice, but on a slow processor it costs part of a core and the sound can break up.
    auto (the default): on, except on a computer measured slow, where the mode talks without it and does not
    listen while it speaks (talk.Talk.choose_echo)."""
    now = _switch("echo", args.state, default="auto")
    if now not in ("on", "off", "auto"):
        now = "auto"   # (a value written by hand: conversation mode takes it as automatic too)
    text = {"on": "Echo cancellation: on (you can interrupt the voice at a normal voice), also on a slow computer.",
            "off": "Echo cancellation: off. Use headphones, or speak up to interrupt the voice "
                   "(osyr audio voice interrupt off: it does not listen while it speaks).",
            "auto": "Echo cancellation: automatic (on; on a computer measured slow, off, and it does not listen "
                    "while it speaks)."}[now] + " From the next /talk."
    return Result(True, "OK", {"echo": now}, text=text)


def voice_detect(args):
    """osyr audio voice detect [on|off]: recognise every sentence in the language it is spoken in (whisper
    detects it) and answer in that language. Off by default: detecting costs about twice the time of
    understanding, and a short phrase can be taken for another language. When whisper is not sure it reads
    in the language you set (osyr audio voice language) or the usual one."""
    now = _switch("detect", args.state, default="off")
    if now not in ("on", "off"):
        now = "off"
    text = ("Language detection: on. Each sentence is understood in the language you speak it in, and answered in "
            "it; when it is not sure it uses your usual language. It takes about twice as long to understand. "
            "From the next /talk. osyr audio voice detect off goes back." if now == "on" else
            "Language detection: off. What you say is understood in your usual language (osyr audio voice "
            "language). osyr audio voice detect on lets each sentence be in any language.")
    return Result(True, "OK", {"detect": now}, text=text)


def voice_interrupt(args):
    """osyr audio voice interrupt [on|off]: whether speaking over the assistant's voice stops it. Off, it
    does not listen while it speaks (for loudspeakers without echo cancellation)."""
    now = _switch("interrupt", args.state)
    text = ("Interrupting: on (speak over the voice to stop it)." if now == "on" else
            "Interrupting: off. It does not listen while it speaks; wait until it finishes. From the next /talk.")
    return Result(True, "OK", {"interrupt": now}, text=text)


def voice_listen(args):
    if args.mode == "fast" and not os.path.exists(os.path.join(vc.USER_MODELS, vc.FAST_MODEL["file"])):
        err = _download_fast()
        if err:
            return fail("VOICE_DOWNLOAD_FAILED", err[1], {"error": err[0]},
                        text=f"Could not download the fast model: {err[0]}")
    p = vc.prefs()  # read after the download: it may have taken minutes
    p["listen"] = args.mode
    vc.save_prefs(p)
    text = ("Listening fast from now on (whisper base): about twice as fast, but it makes more "
            "mistakes. Back: osyr audio voice listen accurate" if args.mode == "fast" else
            "Listening accurately from now on (whisper small).")
    return Result(True, "OK", {"listen": args.mode, "model": os.path.basename(vc.model() or "")}, text=text)


def register(sub):
    p = sub.add_parser("audio", help="sound: volume, mute, microphone, test")
    s = p.add_subparsers(dest="action", required=True)
    s.add_parser("status", help="output and microphone in use").set_defaults(func=status)
    v = s.add_parser("volume", help="show or set the volume")
    v.add_argument("level", nargs="?", help="up, down or a percentage (0-100)")
    v.add_argument("--mic", action="store_true", help="the microphone instead of the output")
    v.set_defaults(func=volume)
    m = s.add_parser("mute", help="mute or unmute")
    m.add_argument("state", nargs="?", choices=["on", "off", "toggle"])
    m.add_argument("--mic", action="store_true", help="the microphone instead of the output "
                   "(clearer: osyr audio mic mute|unmute)")
    m.set_defaults(func=mute)
    mi = s.add_parser("mic", help="the microphone: mute or unmute it, its hardware level, a test")
    mi.add_argument("state", nargs="?", choices=list(MIC_STATES) + ["level", "check"],
                    help="mute (or off): it hears nothing; unmute (or on): it hears; level: the sound card's "
                         "own gain (alone: show it); check: record a few seconds while you speak and say how it sounds")
    mi.add_argument("value", nargs="?", help="for level: auto, low, medium, high or a percentage (0-100)")
    mi.add_argument("--seconds", type=int, default=5, help="for check: how long it records (default 5)")
    mi.set_defaults(func=mic)
    t = s.add_parser("test", help="play a short spoken test")
    t.add_argument("text", nargs="?")
    t.add_argument("--voice", default="es", help="espeak voice (default: es)")
    t.set_defaults(func=test)
    v = s.add_parser("voice", help="the assistant's voice: speaker, engine, listening speed, "
                    "echo (osyr audio voice echo on|off|auto), interrupt, language")
    vs = v.add_subparsers(dest="voice_action")
    v.set_defaults(func=voice_status)
    st = vs.add_parser("status", help="voice in use and listening mode")
    st.add_argument("--lang", help="language (default: the system's)")
    st.set_defaults(func=voice_status)
    sp = vs.add_parser("speaker", help="which speaker reads aloud (it says a sample)")
    sp.add_argument("number", type=int, help="1, 2... (status says how many there are)")
    sp.add_argument("--lang", help="language (default: the system's)")
    sp.add_argument("--quiet", action="store_true", help="without the spoken sample")
    sp.set_defaults(func=voice_speaker)
    lg = vs.add_parser("language", help="the language you speak, for when the recognition doubts: es, en... or auto")
    lg.add_argument("code")
    lg.set_defaults(func=voice_language)
    en = vs.add_parser("engine", help="which voice says the answers: natural (Piper), fast (eSpeak, instant) "
                       "or auto (natural unless it is too slow on this computer); alone: show it")
    en.add_argument("mode", nargs="?", choices=list(vc.ENGINES))
    en.set_defaults(func=voice_engine)
    ec = vs.add_parser("echo", help="echo cancellation in conversation mode: auto (default: on, off on a computer "
                       "measured slow), on, or off (then use headphones)")
    ec.add_argument("state", nargs="?", choices=["on", "off", "auto"])
    ec.set_defaults(func=voice_echo)
    dt = vs.add_parser("detect", help="understand each sentence in the language it is spoken in and answer in it: "
                       "off (default) or on (about twice the time; falls back to your usual language when unsure)")
    dt.add_argument("state", nargs="?", choices=["on", "off"])
    dt.set_defaults(func=voice_detect)
    it = vs.add_parser("interrupt", help="whether speaking over the voice stops it: on (default) or off")
    it.add_argument("state", nargs="?", choices=["on", "off"])
    it.set_defaults(func=voice_interrupt)
    ls = vs.add_parser("listen", help="fast (whisper base, downloads 60 MB) or accurate (small)")
    ls.add_argument("mode", choices=["fast", "accurate"])
    ls.set_defaults(func=voice_listen)
