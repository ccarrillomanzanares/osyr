"""osyr audio — sound: default output and microphone, volume, mute, test, and
the assistant's voice (which speaker reads aloud, how fast it listens).

Everything goes through PipeWire, which serves native, ALSA and PulseAudio
applications. The state is read from pw-dump (JSON); the volume is changed
with wpctl (WirePlumber). Maximum volume 100 %: no amplification, no clipping.
"""
import json
import os
import re
import subprocess
import signal
import sys
import tempfile
import time
import wave

from . import micpick
from . import miclevel as ml
from . import voice as vc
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
    lid, did, d, _ = listening_ids()
    data["listening"] = listening_data(d)
    lv = get_volume(str(lid)) if lid is not None else in_v
    data["listening"]["muted"] = lv[1] if lv else None
    lines.append("OSYR listens with: " + listening_line(d) + ". Change it: osyr audio mic use headset|computer|auto "
                 "(osyr audio mic list shows them)")
    return Result(True, "OK", data, STILL_BAD, text="\n".join(lines))


def listening_data(d):
    return {"device": d["desc"], "why": d["why"], "headset": d["bluetooth"], "problem": d["problem"],
            "choice": (micpick.choice() or {}).get("use", "auto"),
            "change": "osyr audio mic use headset|computer|auto (osyr audio mic list shows them)"}


def listening_line(d):
    """The microphone OSYR's own listening uses (micpick.py) and why, in plain words."""
    if d["problem"]:
        return f"nothing: {d['problem']}"
    return f"{d['desc']} ({micpick.WHY_WORDS.get(d['why'], d['why'])})"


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


def listening_ids():
    """(the listening microphone's node id or None, the default source's id or None, micpick's decision, the default's
    name): `osyr audio mic mute|unmute|level|check` act on the microphone OSYR listens with (osyr/micpick.py), not
    only on the default one."""
    rc, out, _ = run(["pw-dump"], timeout=15)
    out = out if rc == 0 else ""
    srcs, default = micpick.sources(out), micpick.default_of(out)
    d = micpick.decide(srcs, default, micpick.choice(), looked=bool(micpick._objects(out)))
    lid = next((x["id"] for x in srcs if x["name"] == d["node"] and x.get("id") is not None), None)
    did = next((x["id"] for x in srcs if x["name"] == default and x.get("id") is not None), None)
    return lid, did, d, default


def set_mic_mute(state):
    """wpctl set-mute on the listening microphone and, when the default one is another, on it too (a program that
    records the default must not hear either). (rc, err, the listening id or None, both muted: True when two)."""
    lid, did, d, _ = listening_ids()
    target = str(lid) if lid is not None else SOURCE
    rc, _, err = run(["wpctl", "set-mute", target, state])
    both = lid is not None and did is not None and did != lid
    if rc == 0 and both:
        rc, _, err = run(["wpctl", "set-mute", SOURCE, state])
    return rc, err, target, both, d


def mute(args):
    if args.mic:
        if get_volume(SOURCE) is None:
            return no_audio()
        state = {"on": "1", "off": "0", None: "toggle", "toggle": "toggle"}[args.state]
        if state == "toggle":
            lid, _, _, _ = listening_ids()
            now = get_volume(str(lid) if lid is not None else SOURCE)
            state = "0" if now and now[1] else "1"
        rc, err, target, both, d = set_mic_mute(state)
        if rc != 0:
            return fail("AUDIO_FAILED", "Run: osyr audio status", {"error": err.strip()})
        refresh_bar()
        r = mic_result(get_volume(target))
        r.data.update(device=d["desc"], also_default=both)
        return r
    target = SINK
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
    if args.state == "use":
        return mic_use(args)
    if args.state == "list":
        return mic_list(args)
    if args.value:
        return fail("AUDIO_BAD_LEVEL", "Use: osyr audio mic [mute|unmute|level [auto|low|medium|high|0-100]|check|"
                    "list|use [auto|headset|computer|<number>]]", {"value": args.value})
    if get_volume(SOURCE) is None:
        return no_audio()
    lid, did, d, _ = listening_ids()
    target, both = (str(lid) if lid is not None else SOURCE), False
    if args.state:
        rc, err, target, both, d = set_mic_mute(MIC_STATES[args.state])
        if rc != 0:
            return fail("AUDIO_FAILED", "Run: osyr audio status", {"error": err.strip()})
        refresh_bar()
    r = mic_result(get_volume(target))
    r.data.update(device=d["desc"], also_default=both)   # (the wording stays; which microphone is in the data)
    return r


MIC_USE_HINT = ("Choose: osyr audio mic use headset (a connected headset's microphone), computer (the computer's own), "
                "<number> (from osyr audio mic list) or auto (a headset when one is connected, else the default)")


def _inputs():
    """The microphones as micpick sees them (numbered from 1), and the default one's name."""
    rc, out, _ = run(["pw-dump"], timeout=15)
    out = out if rc == 0 else ""
    return micpick.sources(out), micpick.default_of(out), out


def UNREADABLE():
    return fail("AUDIO_UNREADABLE", "Try again in a moment; if it goes on: systemctl --user status pipewire wireplumber",
                {}, text="The sound system could not be read (pw-dump gave nothing): nothing was changed.")


def mic_list(args):
    """osyr audio mic list: the microphones there are, numbered, which one OSYR listens with and why."""
    srcs, default, dump = _inputs()
    if not micpick._objects(dump):
        return UNREADABLE()
    if not srcs:
        return fail("AUDIO_NO_MIC", "Run: osyr audio status", {}, text="No microphone found.")
    d = micpick.decide(srcs, default, micpick.choice(), looked=True)
    rows, lines = [], []
    for i, s in enumerate(srcs, 1):
        uses = s["name"] == d["node"]
        rows.append({"number": i, "device": s["desc"], "headset": s["bluetooth"], "default": s["name"] == default,
                     "listening": uses})
        lines.append(f'{i}. {s["desc"]}' + (" (headset)" if s["bluetooth"] else "")
                     + (" (default)" if s["name"] == default else "") + ("  <- OSYR listens with it" if uses else ""))
    lines.append("OSYR listens with: " + listening_line(d))
    return Result(True, "OK", {"microphones": rows, "listening": listening_data(d)}, MIC_USE_HINT,
                  text="\n".join(lines))


def mic_use(args):
    """osyr audio mic use [auto|headset|computer|<number>|<name>]: the microphone OSYR's own listening uses
    (conversation mode, push to talk, dictation, the floating prompt, meetings), kept in voice.json across restarts
    until changed. Alone: which one and why. Conversation mode that is on moves to it once nobody speaks."""
    word = (args.value or "").strip()
    if not word:
        d = micpick.listening()
        return Result(True, "OK", listening_data(d), MIC_USE_HINT,
                      text=f"OSYR listens with: {listening_line(d)}. Choice: {micpick.chosen_words(micpick.choice())}.")
    low = word.lower()
    if low in ("auto", "headset", "computer"):
        c = None if low == "auto" else {"use": low}
    else:
        srcs, default, dump = _inputs()   # (the list as it is now: the number is the one `mic list` shows now)
        if not micpick._objects(dump):
            return UNREADABLE()
        if low.isdigit():
            n = int(low)
            if not 1 <= n <= len(srcs):
                return fail("AUDIO_BAD_MIC", "See the numbers: osyr audio mic list", {"number": n, "microphones": len(srcs)},
                            text=f"There is no microphone number {n} (there are {len(srcs)}).")
            s = srcs[n - 1]
        else:
            fits = [x for x in srcs if low in (x["desc"] or "").lower()]
            if len(fits) != 1:
                return fail("AUDIO_BAD_MIC", "See them: osyr audio mic list; " + MIC_USE_HINT,
                            {"matches": len(fits)}, text=(f'No microphone is called "{word}".' if not fits else
                                                          f'{len(fits)} microphones fit "{word}": use its number.'))
            s = fits[0]
        c = {"use": "node", "node": s["name"], "name": s["desc"]}
    try:
        micpick.save_choice(c)
    except OSError as e:
        return fail("AUDIO_FAILED", REPORT, {"error": type(e).__name__}, text="The choice could not be saved.")
    from . import trace
    trace.record("audio mic", "ok", "MIC_USE_" + (c["use"] if c else "auto").upper())
    d = micpick.listening(chosen=c)
    now = listening_line(d)
    text = (f"Microphone: {micpick.chosen_words(c)}, kept until you change it. OSYR listens with: {now}."
            if c else f"Microphone: automatic (a headset when one is connected, else the default). Now: {now}.")
    if d["bluetooth"] and not d["problem"]:
        text += " While OSYR listens, the headset is in call mode: its sound is of lower quality."
    hint = ("Conversation mode, if it is on, moves to it as soon as nobody is speaking." if not d["problem"] else
            "Turn the headset on (osyr bt connect <name>), or: osyr audio mic use computer")
    return Result(True, "OK", dict(listening_data(d), choice=(c or {}).get("use", "auto")), hint, text=text)


NO_MIXER_HINT = ("This microphone's level cannot be changed by OSYR (no gain control on its card, a Bluetooth or "
                 "virtual microphone): lower it in the program or device itself, or with osyr audio volume --mic.")


def _mixer():
    """(Mixer, None) or (None, the failure) for the card behind the microphone OSYR listens with."""
    d = micpick.listening()
    mixer, why = ml.open_level(d["node"]) if d["node"] else ml.open_level()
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


PROFILE_WAIT_S = 4.0   # a headset's switch to its call profile (micpick.py) is waited for before the seconds count


def wait_headset_profile(node, wait=PROFILE_WAIT_S):
    """The recorder is linked to a headset's microphone: WirePlumber switches it to its call profile in a moment, and
    what it records before is silence. True once it did (or it is not a headset), False after `wait` seconds."""
    if not micpick.is_bluetooth(node):
        return True
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if micpick.is_headset_profile(micpick.bt_profile(node, run(["pw-dump"], timeout=5)[1])):
            return True
        time.sleep(0.3)
    return False


def record_seconds(seconds, out, ready=None):
    """Records the microphone OSYR listens with (16 kHz mono) for that long, counted once a headset is in its call
    profile; ready() is called then (the "speak now"). None, or what went wrong. MicMissing is raised."""
    try:
        mic = micpick.target()
        p = subprocess.Popen(["pw-record", "--rate", "16000", "--channels", "1", "--format", "s16",
                              *micpick.record_argv(mic), out],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                             start_new_session=True)
    except micpick.MicMissing:
        raise
    except OSError as e:
        return f"pw-record could not start: {e.strerror or type(e).__name__}"
    if mic:
        wait_headset_profile(mic)
    if ready:
        ready()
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
    lid, _, d, _ = listening_ids()
    mixer, _ = ml.open_level(d["node"]) if d["node"] else ml.open_level()
    fd, wav = tempfile.mkstemp(suffix=".wav", prefix="osyr-mic-check-")
    os.close(fd)
    try:
        try:
            why = record_seconds(secs, wav, ready=lambda: print(
                f"Speak now, as you would to the assistant, for {secs} seconds...", file=sys.stderr, flush=True))
        except micpick.MicMissing as e:
            return fail("AUDIO_" + e.code, "See them: osyr audio mic list; choose: osyr audio mic use "
                        "headset|computer|auto", {"error": e.code}, text=e.strerror)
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
                pcm = pcm[-secs * w.getframerate() * 2:]   # (the seconds asked: not a headset's switch before them)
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
    heard_as = vc.usual_language()
    data = {"language": lang, "heard_as": heard_as, "voice": name or ("espeak" if not n else ""), "speakers": n,
            "speaker": vc.speaker(lang) + 1 if n else None, "listen_model": os.path.basename(vc.model() or ""),
            "listen_languages": list(vc.HEARD)}
    if n > 1:
        speak = (f'Voice: {name or "Piper"} ({lang}), speaker {data["speaker"]} of {n}. '
                 f"Change it: osyr audio voice speaker <1-{n}>")
    elif n == 1:
        speak = f'Voice: {name or "Piper"} ({lang}), the only speaker in this language.'
    else:
        speak = f"Voice: eSpeak ({lang}): there is no natural voice for this language."
    hear = ("Listening: Cohere Transcribe 2.0 Nano, in Spanish, English, French, German, Italian and Portuguese "
            "(not Catalan yet: type in Catalan).")
    if heard_as in vc.NOT_HEARD:
        hear += " " + vc.not_heard_line()
    engine, why = vc.tts_engine(lang)
    data.update(engine=engine, engine_why=why, engine_choice=vc.engine_choice())
    if n:
        speak += " " + engine_line(engine, why, vc.tts_measure(), vc.tts_measured_when())
    return Result(True, "OK", data, STILL_BAD, text=speak + "\n" + hear)


def ago(then, now=None):
    """'3 hours ago', from a time in seconds since the epoch."""
    secs = max(0, int((time.time() if now is None else now) - then))
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if secs >= size:
            k = secs // size
            return f"{k} {unit}{'' if k == 1 else 's'} ago"
    return "just now"


def engine_line(engine, why, measure, when):
    """What `osyr audio voice` says about the engine: which one speaks, why (the verdict of the measure, and when it was
    taken), and the one command that changes it. Only when the language has a natural voice."""
    took = ""
    if why in ("auto-slow", "auto-fast"):
        if measure:
            took = f" The natural voice took {measure['seconds']:.1f} s for a short sentence here" + (
                f", measured {ago(when)}" if when else "") + "."
        else:
            took = " It has not been measured yet (the first /talk does it)."
    if engine == "espeak":
        return (f"Engine: fast (eSpeak, instant but robotic), {ENGINE_WHY.get(why, why)}.{took} For the natural, human "
                "voice: osyr audio voice engine natural (osyr audio voice engine auto lets OSYR decide again).")
    return (f"Engine: natural (Piper, human), {ENGINE_WHY.get(why, why)}.{took} For the instant, robotic one: "
            "osyr audio voice engine fast (osyr audio voice engine auto lets OSYR decide).")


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




def voice_language(args):
    """The language spoken to the microphone: a code, or 'auto' (the model finds it, and the language of the words
    is guessed for the answer). Catalan is kept (the answers are spoken in it) but cannot be listened to yet: said."""
    code = args.code.lower()
    if code != "auto" and not re.fullmatch(r"[a-z]{2,3}", code):
        return fail("VOICE_BAD_LANGUAGE", "A language code such as es, en, fr, de, it, pt, ca; or auto.",
                    {"language": args.code})
    p = vc.prefs()
    p.pop("language", None)
    if code != "auto":
        p["language"] = code
    vc.save_prefs(p)
    if code in vc.NOT_HEARD:
        return Result(True, "OK", {"language": code, "listening": False}, text=vc.not_heard_line(code), hint=(
            "Typing in Catalan works. To speak to it: osyr audio voice language es (or en, fr, de, it, pt)"))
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
    """osyr audio voice detect [on|off]: recognise every sentence in the language it is spoken in (the model finds
    it; the language of the words is guessed) and answer in that language. Off by default: a short phrase can be
    taken for another language. When the guess is not clear it uses the language you set (osyr audio voice
    language) or the usual one."""
    now = _switch("detect", args.state, default="off")
    if now not in ("on", "off"):
        now = "off"
    text = ("Language detection: on. Each sentence is understood in the language you speak it in, and answered in "
            "it; when it is not sure it uses your usual language. Catalan cannot be listened to yet. "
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
    """osyr audio voice listen ...: there was a choice of listening models (whisper small or base) until v0.63.0;
    now there is one, Cohere Transcribe 2.0 Nano. Kept so the old command says so instead of failing."""
    p = vc.prefs()
    if p.pop("listen", None) is not None:
        vc.save_prefs(p)
    return Result(True, "OK", {"listen": "one", "model": os.path.basename(vc.model() or "")}, text=(
        "There is one listening model now (Cohere Transcribe 2.0 Nano): nothing to choose. A whisper base model "
        "downloaded before is no longer used: ~/.local/share/osyr/models/whisper can be deleted."))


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
    mi = s.add_parser("mic", help="the microphone: mute or unmute it, its hardware level, a test, which one OSYR "
                      "listens with")
    mi.add_argument("state", nargs="?", choices=list(MIC_STATES) + ["level", "check", "list", "use"],
                    help="mute (or off): it hears nothing; unmute (or on): it hears; level: the sound card's "
                         "own gain (alone: show it); check: record a few seconds while you speak and say how it sounds; "
                         "list: the microphones and which one OSYR listens with; use: choose it (kept until changed)")
    mi.add_argument("value", nargs="?", help="for level: auto, low, medium, high or a percentage (0-100); for use: "
                    "headset, computer, auto or a number from list")
    mi.add_argument("--seconds", type=int, default=5, help="for check: how long it records (default 5)")
    mi.set_defaults(func=mic)
    t = s.add_parser("test", help="play a short spoken test")
    t.add_argument("text", nargs="?")
    t.add_argument("--voice", default="es", help="espeak voice (default: es)")
    t.set_defaults(func=test)
    v = s.add_parser("voice", help="the assistant's voice: speaker, engine, "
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
                       "off (default) or on (falls back to your usual language when unsure)")
    dt.add_argument("state", nargs="?", choices=["on", "off"])
    dt.set_defaults(func=voice_detect)
    it = vs.add_parser("interrupt", help="whether speaking over the voice stops it: on (default) or off")
    it.add_argument("state", nargs="?", choices=["on", "off"])
    it.set_defaults(func=voice_interrupt)
    ls = vs.add_parser("listen", help="(no longer a choice: one listening model since v0.63.0)")
    ls.add_argument("mode", nargs="?")
    ls.set_defaults(func=voice_listen)
