#!/usr/bin/env python3
"""OSYR — which microphone OSYR listens with (osyr/micpick.py: one rule for conversation mode, push to talk, dictation,
the floating prompt, the microphone check and meetings), with fake PipeWire answers: no real audio, no Bluetooth.

Usage: tests/micpick_cases.py     prints the cases that fail; exit code 1 if any.

  rule-*      the rule: a chosen microphone, else a connected headset's, else the default; a chosen one that is not
              there is said (MIC_MISSING), never replaced; a headset's profile node is the same microphone
  parse-*     pw-dump's sources and default, `pw-cli ls Node`'s names, a headset's card profile, logs without addresses
  pin-*       every recorder is pinned to its microphone (node.dont-reconnect): push to talk, the check, meetings,
              conversation mode and its echo canceller
  cmd-*       osyr audio mic list|use and osyr audio status: which one and why, the choice kept in voice.json
  talk-*      conversation mode (the 22 Dec 2026 failure): says which microphone and why; keeps it; a lost microphone
              stops the listening and says so on screen and aloud; a headset that comes later is offered once, never
              taken by itself; a new choice by the person moves it; the headset's switch to its call mode is traced
"""
import argparse
import json
import os
import sys
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
HOME = tempfile.mkdtemp(prefix="osyr-micpick-")
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local", "state"), LANG="en_US.UTF-8")
sys.path.insert(0, os.path.join(OVERLAY, "lib", "osyr"))
from osyr import audio, meeting, micpick, talk, voice  # noqa: E402

failed, names = [], []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        failed.append(name)
        print(f"FAIL {name}: {detail}")


HEAD = "bluez_input.AA:BB:CC:DD:EE:FF"           # WirePlumber's steady headset source (bluez5.loopback)
HEAD_PROFILE = "bluez_input.AA_BB_CC_DD_EE_FF.0"  # the hands-free profile's own node (only in that profile)
BUILTIN = "alsa_input.pci-0000_00_1b.0.analog-stereo"
USB = "alsa_input.usb-Mic-00.mono-fallback"


def node(name, cls="Audio/Source", desc=None, dev=None, oid=None):
    props = {"node.name": name, "media.class": cls, "node.description": desc or name + " d"}
    if micpick.is_bluetooth(name) and not micpick.is_profile_node(name):
        props["bluez5.loopback"] = True   # (WirePlumber's steady source of a headset)
    if dev is not None:
        props["device.id"] = dev
    return {"id": oid, "type": "PipeWire:Interface:Node", "info": {"props": props}}


def meta(default):
    return {"type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"},
            "metadata": [{"key": "default.audio.source", "value": {"name": default}}]}


def dump(*objs):
    return json.dumps(list(objs))


def srcs(*names_):
    return [{"name": n, "desc": n + " d", "bluetooth": micpick.is_bluetooth(n), "headset": micpick.is_bluetooth(n)}
            for n in names_]


def rule_cases():
    d = micpick.decide(srcs(BUILTIN, HEAD), BUILTIN)
    check("rule-auto-headset-connected", d["node"] == HEAD and d["why"] == "headset" and d["bluetooth"]
          and d["code"] == "MIC_HEADSET", d)
    d = micpick.decide(srcs(BUILTIN, USB), USB)
    check("rule-auto-no-headset-default", d["node"] == USB and d["why"] == "default", d)
    d = micpick.decide(srcs(BUILTIN), "alsa_output.monitor")
    check("rule-auto-default-not-a-mic-first-real", d["node"] == BUILTIN and not d["problem"], d)
    d = micpick.decide(srcs(BUILTIN, HEAD), BUILTIN, {"use": "computer"})
    check("rule-chosen-computer-over-headset", d["node"] == BUILTIN and d["why"] == "chosen", d)
    d = micpick.decide(srcs(BUILTIN), BUILTIN, {"use": "headset"})
    check("rule-chosen-headset-missing-said-not-replaced", d["node"] is None and d["code"] == "MIC_MISSING"
          and "not connected" in d["problem"] and "osyr audio mic use computer" in d["problem"], d)
    d = micpick.decide(srcs(BUILTIN, HEAD), BUILTIN, {"use": "headset"})
    check("rule-chosen-headset-there", d["node"] == HEAD and d["why"] == "chosen", d)
    d = micpick.decide(srcs(BUILTIN, USB), BUILTIN, {"use": "node", "node": USB, "name": "USB Mic"})
    check("rule-chosen-device-by-name", d["node"] == USB and d["code"] == "MIC_CHOSEN", d)
    d = micpick.decide(srcs(BUILTIN), BUILTIN, {"use": "node", "node": USB, "name": "USB Mic"})
    check("rule-chosen-device-gone-said", d["problem"] and "USB Mic" in d["problem"] and d["node"] is None, d)
    d = micpick.decide(srcs(BUILTIN, HEAD), BUILTIN, {"use": "node", "node": HEAD_PROFILE, "name": "Buds"})
    check("rule-chosen-headset-by-its-address", d["node"] == HEAD, d)
    d = micpick.decide([], None, None, looked=False)
    check("rule-nothing-could-be-read-refused", d["node"] is None and d["problem"] and "could not be read" in d["problem"]
          and d["code"] == "MIC_UNREADABLE", d)
    d = micpick.decide([], None, {"use": "headset"}, looked=False)
    check("rule-nothing-could-be-read-not-a-false-missing", d["code"] == "MIC_UNREADABLE", d)
    phone = {"name": "bluez_input.11_22_33_44_55_66.2", "desc": "Phone", "bluetooth": True, "headset": False}
    d = micpick.decide([phone] + srcs(BUILTIN), BUILTIN)
    check("rule-a-phone-is-not-a-headset", d["node"] == BUILTIN and d["why"] == "default", d)
    two = srcs("bluez_input.ZZ:01", "bluez_input.AA:02", BUILTIN)
    d1, d2 = micpick.decide(two, BUILTIN), micpick.decide(list(reversed(two)), BUILTIN)
    check("rule-two-headsets-same-one", d1["node"] == d2["node"] == "bluez_input.AA:02", (d1, d2))
    check("parse-headset-node", micpick.is_headset_node({"bluez5.loopback": True})
          and micpick.is_headset_node({"api.bluez5.profile": "headset-head-unit", "device.form-factor": "headset"})
          and not micpick.is_headset_node({"api.bluez5.profile": "a2dp-source", "device.form-factor": "phone"})
          and not micpick.is_headset_node({"api.bluez5.profile": "headset-head-unit", "device.form-factor": "phone"}))
    d = micpick.decide([], None, None, looked=True)
    check("rule-no-microphone-at-all", d["code"] == "NO_MIC" and d["problem"], d)
    d = micpick.decide(srcs(BUILTIN), BUILTIN, {"use": "computer"})
    check("rule-chosen-computer", d["node"] == BUILTIN and d["why"] == "chosen", d)


def parse_cases():
    text = dump(node(BUILTIN), node(HEAD), node(HEAD_PROFILE), node("osyr-talk-source"),
                node("alsa_output.x", "Audio/Sink"), meta(HEAD))
    got = [s["name"] for s in micpick.sources(text)]
    check("parse-sources-one-per-headset-no-own", got == [BUILTIN, HEAD], got)
    check("parse-default", micpick.default_of(text) == HEAD, micpick.default_of(text))
    only_profile = [s["name"] for s in micpick.sources(dump(node(BUILTIN), node(HEAD_PROFILE)))]
    check("parse-profile-node-kept-when-alone", only_profile == [BUILTIN, HEAD_PROFILE], only_profile)
    check("parse-public-hides-address", micpick.public(HEAD) == "bluez_input.<headset>"
          and micpick.public(BUILTIN) == BUILTIN, micpick.public(HEAD))
    check("parse-address-same-for-both-nodes", micpick.address_of(HEAD) == micpick.address_of(HEAD_PROFILE),
          (micpick.address_of(HEAD), micpick.address_of(HEAD_PROFILE)))
    ls = ('\tid 31, type PipeWire:Interface:Node/3\n\t\tobject.serial = "31"\n\t\tnode.description = "Built-in"\n'
          f'\t\tnode.name = "{BUILTIN}"\n\t\tmedia.class = "Audio/Source"\n'
          '\tid 40, type PipeWire:Interface:Node/3\n\t\tnode.name = "alsa_output.x"\n\t\tmedia.class = "Audio/Sink"\n'
          f'\tid 52, type PipeWire:Interface:Node/3\n\t\tnode.name = "{HEAD}"\n\t\tmedia.class = "Audio/Source"\n')
    got = micpick.node_names(lambda argv: ls if argv[:2] == ["pw-cli", "ls"] else "")
    check("parse-pw-cli-sources", got == {BUILTIN, HEAD}, got)
    check("parse-pw-cli-unreadable", micpick.node_names(lambda argv: "") is None)
    check("parse-present", micpick.present(HEAD, {BUILTIN, HEAD_PROFILE}) is True
          and micpick.present(HEAD, {BUILTIN}) is False and micpick.present(HEAD, None) is None)
    check("parse-new-headset", micpick.new_headset({BUILTIN, HEAD}, BUILTIN) == HEAD
          and micpick.new_headset({BUILTIN, HEAD}, HEAD) is None and micpick.new_headset({BUILTIN}, BUILTIN) is None)
    dev = {"id": 77, "type": "PipeWire:Interface:Device",
           "info": {"params": {"Profile": [{"index": 2, "name": "headset-head-unit"}]}}}
    p = micpick.bt_profile(HEAD, dump(node(HEAD, dev=77), dev))
    check("parse-bt-profile", p == "headset-head-unit" and micpick.is_headset_profile(p)
          and not micpick.is_headset_profile("a2dp-sink") and micpick.bt_profile(HEAD, "[]") is None, p)


def pin_cases():
    check("pin-argv", micpick.record_argv(HEAD) == ["--target", HEAD, "-P", "{ node.dont-reconnect = true }"]
          and micpick.record_argv(None) == [])
    real = talk.subprocess.Popen
    seen = []
    talk.subprocess.Popen = lambda argv, **kw: seen.append(argv) or types.SimpleNamespace(pid=1)
    try:
        talk.microphone(BUILTIN)
        talk.microphone(talk.AEC_SOURCE)
    finally:
        talk.subprocess.Popen = real
    check("pin-talk-microphone-any-target", all("node.dont-reconnect = true" in " ".join(a) for a in seen), seen)
    conf = os.path.join(HOME, "aec.conf")
    with open(conf, "w") as f:
        f.write('capture.props = {\n                node.name        = "osyr-talk-capture"\n}\n')
    with open(talk.EchoCancel(conf=conf).conf_for(HEAD)) as f:
        text = f.read()
    check("pin-echo-canceller-capture", f'target.object    = "{HEAD}"' in text and "node.dont-reconnect = true" in text,
          text)
    # push to talk / dictation / the floating prompt (voice.start)
    rv = (voice.subprocess.Popen, micpick.choice, micpick._run, voice.stop_speaking, voice.refresh_bar)
    started = []

    class Rec:
        pid = 2 ** 22 + 9

        def kill(self):
            pass

        def wait(self):
            pass
    voice.subprocess.Popen = lambda argv, **kw: started.append(argv) or Rec()
    voice.stop_speaking = voice.refresh_bar = lambda *a, **k: None
    micpick._run = lambda argv: dump(node(BUILTIN), node(HEAD), meta(BUILTIN)) if argv == ["pw-dump"] else ""
    micpick.choice = lambda: None
    try:
        voice.start()
        check("pin-push-to-talk-headset", started and "--target" in started[0] and HEAD in started[0]
              and "{ node.dont-reconnect = true }" in started[0], started)
        try:
            os.unlink(voice.paths()["pid"])
        except OSError:
            pass
        micpick.choice = lambda: {"use": "node", "node": USB, "name": "USB Mic"}
        try:
            voice.start()
            raised = None
        except micpick.MicMissing as e:
            raised = e
        check("pin-push-to-talk-chosen-missing-refused", raised is not None and "USB Mic" in raised.strerror
              and isinstance(raised, OSError) and len(started) == 1, (raised, started))
    finally:
        voice.subprocess.Popen, micpick.choice, micpick._run, voice.stop_speaking, voice.refresh_bar = rv
        for f in (voice.paths()["pid"],):
            if os.path.lexists(f):
                os.unlink(f)
    argv = meeting.recorder_args({"wav": "/x.wav", "mic": HEAD})
    check("pin-meeting", argv[-1] == "/x.wav" and "--target" in argv and HEAD in argv
          and "{ node.dont-reconnect = true }" in argv, argv)
    check("pin-meeting-unknown-unpinned", "--target" not in meeting.recorder_args({"wav": "/x.wav", "mic": None}))
    for lang in ("en", "es", "fr", "ca", "de", "it", "pt"):
        check(f"pin-meeting-lost-words-{lang}", meeting.WORDS[lang].get("mic_lost"), lang)


def cmd_cases():
    sink = node("alsa_output.pci.analog-stereo", "Audio/Sink", desc="Speakers")
    world = {"dump": dump(node(BUILTIN, desc="Built-in Audio"), node(HEAD, desc="Buds Pro"), sink, meta(BUILTIN))}
    ra, rm = audio.run, micpick._run

    def fake_run(args, timeout=10):
        if args == ["pw-dump"]:
            return 0, world["dump"], ""
        if args[:2] == ["wpctl", "get-volume"]:
            return 0, "Volume: 0.50", ""
        return 0, "", ""
    audio.run = fake_run
    micpick._run = lambda argv: fake_run(argv)[1]
    try:
        r = audio.mic(argparse.Namespace(state="list", value=None))
        check("cmd-list", r.ok and "1. Built-in Audio (default)" in r.text and "2. Buds Pro (headset)" in r.text
              and "<- OSYR listens with it" in r.text.splitlines()[1] and "a headset is connected" in r.text, r.text)
        r = audio.mic(argparse.Namespace(state="use", value=None))
        check("cmd-use-alone-says-which-and-why", r.ok and "Buds Pro (a headset is connected)" in r.text
              and "automatic" in r.text, r.text)
        r = audio.mic(argparse.Namespace(state="use", value="computer"))
        check("cmd-use-computer", r.ok and "Built-in Audio (chosen by you)" in r.text
              and voice.prefs().get("mic") == {"use": "computer"}, (r.text, voice.prefs()))
        check("cmd-choice-read-back", micpick.choice() == {"use": "computer"}, micpick.choice())
        r = audio.mic(argparse.Namespace(state="use", value="2"))
        check("cmd-use-number", r.ok and voice.prefs()["mic"]["node"] == HEAD and "call mode" in r.text, r.text)
        r = audio.mic(argparse.Namespace(state="use", value="9"))
        check("cmd-use-bad-number", not r.ok and r.code == "AUDIO_BAD_MIC", r.as_dict())
        r = audio.mic(argparse.Namespace(state="use", value="buds"))
        check("cmd-use-by-name", r.ok and voice.prefs()["mic"]["name"] == "Buds Pro", r.text)
        world["dump"] = dump(node(BUILTIN, desc="Built-in Audio"), sink, meta(BUILTIN))
        r = audio.mic(argparse.Namespace(state="use", value="headset"))
        check("cmd-use-headset-not-connected-saved-and-said", r.ok and "not connected" in r.text
              and "osyr bt connect" in (r.hint or ""), (r.text, r.hint))
        r = audio.status(argparse.Namespace())
        check("cmd-status-listening-line", "OSYR listens with: nothing: the microphone you chose" in r.text
              and r.data["listening"]["choice"] == "headset", r.text)
        r = audio.mic(argparse.Namespace(state="use", value="auto"))
        check("cmd-use-auto", r.ok and "mic" not in voice.prefs() and "Built-in Audio (the default microphone)" in r.text,
              r.text)
        r = audio.status(argparse.Namespace())
        check("cmd-status-default", "OSYR listens with: Built-in Audio (the default microphone)" in r.text, r.text)
    finally:
        audio.run, micpick._run = ra, rm


class Mic:
    """A microphone that gives nothing until it is ended (or its device goes: `gone`)."""

    def __init__(self, target):
        self.stdout, self.target, self.terminated = self, target, False

    def read(self, n):
        while not self.terminated:
            time.sleep(0.005)
        return b""

    def terminate(self):
        self.terminated = True

    def poll(self):
        return 0 if self.terminated else None


class Stt:
    starts = 0

    def available(self):
        return True

    def start(self):
        self.starts += 1
        return True

    def stop(self):
        pass


class Aec:
    def available(self):
        return False

    def stop(self):
        pass


class Speaker:
    def __init__(self):
        self.said, self.target = [], None

    def say(self, text, lang):
        self.said.append(text)

    def cut(self):
        pass

    def busy(self):
        return False


def decision(n, why="headset"):
    d = micpick.decide(srcs(n), None, None)
    d["why"] = why
    return d


class AecOn:
    """An echo canceller that starts, and dies when told (its microphone gone)."""

    def __init__(self):
        self.dead = False

    def available(self):
        return True

    def start(self, source=None):
        self.source, self.dead = source, False
        return True

    def alive(self):
        return not self.dead

    def stop(self):
        pass


def make(pick, present, choice=lambda: None, profile=None, aec=None, call_busy=None):
    shown, events, mics = [], [], []

    def mic(target):
        m = Mic(target)
        mics.append(m)
        return m
    t = talk.Talk(lambda text, lang: None, show=shown.append, mic=mic, stt=Stt(), aec=aec or Aec(), speaker=Speaker(),
                  log=lambda **kw: events.append(kw), pick=pick, names=lambda: set(present), choice=choice,
                  profile=profile, tick=0.02, look_s=0.05, **({"call_busy": call_busy} if call_busy else {}))
    t.lang = "en"
    return t, shown, events, mics


def wait(cond, s=4.0):
    end = time.monotonic() + s
    while not cond() and time.monotonic() < end:
        time.sleep(0.02)
    return cond()


def talk_cases():
    real_aec = talk.voice.prefs
    talk.voice.prefs = lambda: {"echo": "off"}   # (no canceller: the tests' microphone is read directly)
    try:
        _talk_cases()
    finally:
        talk.voice.prefs = real_aec


def _talk_cases():
    present = {BUILTIN, HEAD}
    profiles = iter(["a2dp-sink", "headset-head-unit"] + ["headset-head-unit"] * 50)
    t, shown, events, mics = make(lambda: dict(decision(HEAD), desc="Buds Pro"), present,
                                  profile=lambda n: next(profiles))
    ok, how = t.start()
    check("talk-starts-with-the-headset", ok and mics[0].target == HEAD and t.source == HEAD, (ok, mics[0].target))
    check("talk-says-which-and-why", "listening with Buds Pro (a headset is connected)" in t.mic_line
          and "lower quality" in t.mic_line and "mute button" in t.mic_line, t.mic_line)
    ev = next((e for e in events if e.get("step") == "mic" and e.get("ok")), {})
    check("talk-log-has-no-address", ev.get("source") == "bluez_input.<headset>" and ev.get("device") == "headset"
          and ev.get("why") == "headset" and ev.get("pinned") is True and "AA" not in json.dumps(events), ev)
    check("talk-log-choice", any(e.get("step") == "mic-choice" and e.get("code") == "MIC_HEADSET" for e in events), events)
    check("talk-headset-profile-traced", wait(lambda: any(e.get("step") == "bt-profile" for e in events))
          and any(e.get("step") == "bt-profile" and e.get("ok") and e.get("profile") == "headset-head-unit"
                  for e in events), [e for e in events if e.get("step") == "bt-profile"])
    # the headset goes away: off, said on screen and aloud, never the laptop's microphone instead
    present.discard(HEAD)
    check("talk-lost-stops", wait(lambda: not t.on) and t.stopped_why == "microphone lost", t.stopped_why)
    check("talk-lost-said-on-screen", any("lost the microphone I was listening with (Buds Pro)" in x
                                          and "osyr audio mic use computer" in x for x in shown), shown)
    check("talk-lost-said-aloud", wait(lambda: talk.words("en", "lost") in t.speaker.said), t.speaker.said)
    check("talk-lost-no-other-microphone", len(mics) == 1 and mics[0].terminated, len(mics))
    check("talk-lost-traced", any(e.get("line") == "lost" and e.get("code") == "MIC_LOST" for e in events), events)
    for lang in ("es", "en", "fr", "ca", "de", "it", "pt"):
        check(f"talk-lost-words-{lang}", talk.WORDS[lang].get("lost"), lang)

    # a headset connected after the start: offered once, never taken by itself
    present = {BUILTIN}
    t, shown, events, mics = make(lambda: dict(decision(BUILTIN, "default"), desc="Built-in Audio"), present)
    t.start()
    check("talk-builtin-default", "listening with Built-in Audio (the default microphone)" in t.mic_line, t.mic_line)
    present.add(HEAD)
    wait(lambda: any("headset microphone is connected" in x for x in shown))
    time.sleep(0.3)
    offers = [x for x in shown if "headset microphone is connected" in x]
    check("talk-new-headset-offered-once", len(offers) == 1 and "osyr audio mic use headset" in offers[0]
          and "keep listening with Built-in Audio" in offers[0], shown)
    check("talk-new-headset-not-taken", t.on and len(mics) == 1 and t.source == BUILTIN, (t.on, len(mics)))
    check("talk-new-headset-traced", any(e.get("step") == "mic-available" for e in events), events)
    t.stop("off")

    # the person chooses the headset while the mode is on: it moves (their decision), once nobody speaks
    present = {BUILTIN, HEAD}
    chosen = [None]
    pick = [dict(decision(BUILTIN, "default"), desc="Built-in Audio")]
    t, shown, events, mics = make(lambda: pick[0], present, choice=lambda: chosen[0])
    t.start()
    t.busy_turn = True
    pick[0] = dict(decision(HEAD, "chosen"), desc="Buds Pro")
    chosen[0] = {"use": "headset"}
    time.sleep(0.3)
    check("talk-change-waits-for-the-turn", len(mics) == 1, len(mics))
    t.busy_turn = False
    check("talk-change-moves-to-the-chosen", wait(lambda: len(mics) == 2 and t.on) and mics[1].target == HEAD
          and mics[0].terminated, [m.target for m in mics])
    check("talk-change-said", any("changing to the microphone you chose (Buds Pro)" in x for x in shown), shown)
    check("talk-change-traced", any(e.get("step") == "mic-change" for e in events), events)
    t.stop("off")

    # a choice that is not connected: said, the one in use is kept
    chosen = [None]
    present = {BUILTIN}
    t, shown, events, mics = make(lambda: micpick.decide(srcs(BUILTIN), BUILTIN, chosen[0]), present,
                                  choice=lambda: chosen[0])
    t.start()
    chosen[0] = {"use": "headset"}
    check("talk-change-missing-stops", wait(lambda: not t.on) and t.stopped_why == "chosen microphone missing"
          and any("the microphone you chose (the headset's microphone) is not connected" in x
                  and "osyr audio mic use computer" in x for x in shown) and len(mics) == 1, (t.stopped_why, shown))
    check("talk-change-missing-said-aloud", wait(lambda: talk.words("en", "missing") in t.speaker.said),
          t.speaker.said)
    for lang in ("es", "en", "fr", "ca", "de", "it", "pt"):
        check(f"talk-missing-words-{lang}", talk.WORDS[lang].get("missing"), lang)

    # a move keeps the speech recogniser (no reload for a change of microphone)
    present = {BUILTIN, HEAD}
    chosen = [None]
    pick = [dict(decision(BUILTIN, "default"), desc="Built-in Audio")]
    t, shown, events, mics = make(lambda: pick[0], present, choice=lambda: chosen[0])
    t.start()
    pick[0], chosen[0] = dict(decision(HEAD, "chosen"), desc="Buds Pro"), {"use": "headset"}
    # (the line is made after the new microphone is opened: waited for too)
    check("talk-move-keeps-the-recogniser", wait(lambda: len(mics) == 2 and t.on and "Buds Pro" in t.mic_line)
          and t.stt.starts == 1
          and t.source == HEAD and "Buds Pro" in t.mic_line, (t.stt.starts, len(mics)))
    # ...and the move is the person's: it is still found lost afterwards
    present.discard(HEAD)
    check("talk-moved-then-lost", wait(lambda: not t.on) and t.stopped_why == "microphone lost", t.stopped_why)

    # lost found twice (listener and looker): said once; what was heard and not answered is dropped
    present = {BUILTIN, HEAD}
    t, shown, events, mics = make(lambda: dict(decision(HEAD), desc="Buds Pro"), present)
    cleared = []
    t.clear_heard = lambda: cleared.append(1)
    t.look_s = 0
    t.start()
    present.discard(HEAD)
    th = [threading.Thread(target=t.mic_lost) for _ in range(3)]
    for x in th:
        x.start()
    for x in th:
        x.join()
    check("talk-lost-once", sum(1 for e in events if e.get("line") == "lost") == 1
          and sum(1 for x in shown if "lost the microphone" in x) == 1 and cleared == [1], (events, shown, cleared))

    # with the echo canceller: a lost headset is said as lost, not as "the echo canceller stopped"
    present = {BUILTIN, HEAD}
    aec = AecOn()
    real_prefs = talk.voice.prefs
    talk.voice.prefs = lambda: {"echo": "on"}
    try:
        t, shown, events, mics = make(lambda: dict(decision(HEAD), desc="Buds Pro"), present, aec=aec)
        t.look_s = 0   # (only the watcher's echo canceller branch)
        t.start()
        check("talk-echo-reads-the-canceller", t.with_aec and mics[0].target == talk.AEC_SOURCE and aec.source == HEAD,
              (t.with_aec, mics[0].target))
        present.discard(HEAD)
        aec.dead = True
        check("talk-echo-lost-said-as-lost", wait(lambda: not t.on) and t.stopped_why == "microphone lost"
              and not any("echo canceller stopped" in x for x in shown)
              and wait(lambda: talk.words("en", "lost") in t.speaker.said), (t.stopped_why, shown))
    finally:
        talk.voice.prefs = real_prefs

    # a call: the mode comes back on the microphone it had, or not at all
    present = {BUILTIN, HEAD}
    busy = [False]
    pick = [dict(decision(HEAD), desc="Buds Pro")]
    t, shown, events, mics = make(lambda: pick[0], present, call_busy=lambda: busy[0])
    t.start()
    busy[0] = True
    wait(lambda: not t.on)
    pick[0] = dict(decision(BUILTIN, "default"), desc="Built-in Audio")   # (what a fresh pick would give now)
    busy[0] = False
    # (the mode is "on" before start() returns and the line saying so is printed: the line is waited for too)
    check("talk-after-call-same-microphone",
          wait(lambda: t.on and len(mics) == 2 and any("on again (listening with Buds Pro" in x for x in shown))
          and mics[1].target == HEAD, ([m.target for m in mics], shown))
    t.stop("off")
    t, shown, events, mics = make(lambda: pick[0], present, call_busy=lambda: busy[0])
    pick[0] = dict(decision(HEAD), desc="Buds Pro")
    t.start()
    busy[0] = True
    wait(lambda: not t.on)
    present.discard(HEAD)
    pick[0] = dict(decision(BUILTIN, "default"), desc="Built-in Audio")
    busy[0] = False
    check("talk-after-call-lost-stays-off", wait(lambda: any("lost the microphone" in x and "during the call" in x
                                                             for x in shown)) and not t.on and len(mics) == 1
          and wait(lambda: talk.words("en", "lost") in t.speaker.said), ([m.target for m in mics], shown))

    # the chat log (sent in problem reports) never has a headset's name or address
    events = []
    t = talk.Talk(lambda text, lang: None, show=lambda x: None, mic=lambda target: Mic(target), stt=Stt(), aec=Aec(),
                  speaker=Speaker(), log=lambda **kw: events.append(kw), names=lambda: {BUILTIN},
                  pick=lambda: micpick.decide(srcs(BUILTIN), BUILTIN, {"use": "node", "node": HEAD,
                                                                        "name": "Carla's Buds"}))
    t.start()

    def broken(target):
        raise OSError(2, f"no such node {target}")
    t2 = talk.Talk(lambda text, lang: None, show=lambda x: None, mic=broken, stt=Stt(), aec=Aec(), speaker=Speaker(),
                   log=lambda **kw: events.append(kw), names=lambda: {HEAD},
                   pick=lambda: dict(decision(HEAD), desc="Carla's Buds"))
    t2.start()
    t3, _, ev3, _ = make(lambda: dict(decision(HEAD), desc="Carla's Buds"), {HEAD})
    t3.mic_factory = lambda target: Mic(target)
    t3.mic_pick = dict(decision(HEAD), desc="Carla's Buds")
    t3.warn("Talk: the microphone gave no sound (muted, or the wrong input?)", step="level", peak_db=-100.0,
            device=t3._log_desc(t3.mic_pick))
    dumped = json.dumps(events + ev3)
    check("talk-log-no-name-or-address", "Carla" not in dumped and "AA:BB" not in dumped and "AA_BB" not in dumped
          and any(e.get("code") == "MIC_MISSING" for e in events)
          and any("could not be opened" in str(e.get("line")) for e in events), dumped[:600])

    # the chosen microphone is not there at the start: it does not start, and says why
    t, shown, events, mics = make(lambda: micpick.decide(srcs(BUILTIN), BUILTIN, {"use": "headset"}), {BUILTIN})
    ok, why = t.start()
    check("talk-chosen-missing-not-started", not ok and not mics and "not connected" in why, why)

    # the stream ends with its device: lost, not "the microphone stopped"
    present = {BUILTIN, HEAD}
    t, shown, events, mics = make(lambda: dict(decision(HEAD), desc="Buds Pro"), present)
    t.look_s = 0   # (only the stream's end looks)
    t.start()
    present.discard(HEAD)
    mics[0].terminated = True
    check("talk-stream-end-lost", wait(lambda: not t.on) and t.stopped_why == "microphone lost",
          (t.stopped_why, shown))

    # the headset never goes to its call mode: traced and told
    t, shown, events, mics = make(lambda: dict(decision(HEAD), desc="Buds Pro"), {BUILTIN, HEAD},
                                  profile=lambda n: "a2dp-sink")
    real_wait = talk.PROFILE_WAIT_S
    talk.PROFILE_WAIT_S = 0.6
    try:
        t.start()
        check("talk-profile-not-switched-told", wait(lambda: any("did not switch to its call mode" in x for x in shown))
              and any(e.get("step") == "bt-profile" and e.get("ok") is False for e in events), shown)
    finally:
        talk.PROFILE_WAIT_S = real_wait
        t.stop("off")


def double_cases():
    """The bench's stand-in (tests/doubles/hw.py): a connected headset has its source, and the real command line
    chooses it and keeps the choice (the families of bench/make_mic_use_families.py run on this)."""
    import subprocess
    doubles = os.path.join(ROOT, "tests", "doubles")
    with open(os.path.join(doubles, "laptop.json")) as f:
        state = json.load(f)
    state["bt"]["devices"] = [{"address": "50:C2:ED:60:12:9C", "name": "Jabra Evolve2 65", "icon": "audio-headset",
                               "paired": True, "trusted": True, "connected": True, "seen": True}]
    path = os.path.join(HOME, "doubles.json")
    with open(path, "w") as f:
        json.dump(state, f)
    home = tempfile.mkdtemp(prefix="osyr-micpick-cli-")
    env = dict(os.environ, OSYR_DOUBLES_STATE=path, PATH=doubles + os.pathsep + os.environ.get("PATH", ""), HOME=home,
               XDG_CONFIG_HOME=os.path.join(home, ".config"), XDG_STATE_HOME=os.path.join(home, ".local", "state"),
               PYTHONPATH=os.path.join(OVERLAY, "lib", "osyr"))

    def osyr(*argv):
        r = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *argv, "--json"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=60, env=env)
        try:
            return json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"ok": False, "raw": r.stdout[-300:] + r.stderr[-300:]}
    r = osyr("audio", "mic", "list")
    rows = (r.get("data") or {}).get("microphones") or []
    check("double-list-has-the-headset", [x["device"] for x in rows] == ["Built-in Audio Analog Stereo", "Jabra Evolve2 65"]
          and rows[1]["listening"] and rows[1]["headset"], r)
    r = osyr("audio", "status")
    check("double-status-names-it", (r.get("data") or {}).get("listening", {}).get("device") == "Jabra Evolve2 65", r)
    r = osyr("audio", "mic", "use", "computer")
    check("double-use-computer", r.get("ok") and (r.get("data") or {}).get("why") == "chosen"
          and (r.get("data") or {}).get("device") == "Built-in Audio Analog Stereo", r)
    r = osyr("audio", "mic", "use", "2")
    try:
        kept = json.load(open(os.path.join(home, ".config", "osyr", "voice.json")))["mic"]
    except (OSError, ValueError, KeyError):
        kept = None
    check("double-use-number-kept", r.get("ok") and kept and kept["use"] == "node"
          and kept["node"].startswith("bluez_input."), (r, kept))
    # mute acts on the microphone OSYR listens with (the headset) and on the default one too; same wording
    r = osyr("audio", "mic", "mute")
    with open(path) as f:
        st = json.load(f)["audio"]
    node_muted = [v for v in (st.get("nodes") or {}).values() if v["device"].startswith("bluez_input.")]
    check("double-mute-the-listening-one-and-the-default", r.get("ok") and (r.get("data") or {}).get("muted") is True
          and (r.get("data") or {}).get("device") == "Jabra Evolve2 65" and r["data"].get("also_default") is True
          and node_muted and node_muted[0]["muted"] and st["input"]["muted"], (r, st.get("nodes"), st["input"]))
    r = osyr("audio", "status")
    check("double-status-listening-muted", (r.get("data") or {}).get("listening", {}).get("muted") is True, r)
    r = osyr("audio", "mic", "unmute")
    with open(path) as f:
        st = json.load(f)["audio"]
    check("double-unmute-both", r.get("ok") and r["data"]["muted"] is False and not st["input"]["muted"]
          and not any(v["muted"] for v in (st.get("nodes") or {}).values()), (r, st))
    r = osyr("audio", "mic", "use", "computer")
    r = osyr("audio", "mic", "mute")
    with open(path) as f:
        st = json.load(f)["audio"]
    check("double-mute-computer-only", r.get("ok") and r["data"]["also_default"] is False and st["input"]["muted"]
          and not any(v["muted"] for v in (st.get("nodes") or {}).values()), (r, st))
    osyr("audio", "mic", "unmute")
    # PipeWire not answering: said as such, never "no microphone"
    env["PATH"] = os.path.join(HOME, "nopw") + os.pathsep + env["PATH"]
    os.makedirs(os.path.join(HOME, "nopw"), exist_ok=True)
    with open(os.path.join(HOME, "nopw", "pw-dump"), "w") as f:
        f.write("#!/bin/sh\nexit 1\n")
    os.chmod(os.path.join(HOME, "nopw", "pw-dump"), 0o755)
    r = osyr("audio", "mic", "list")
    check("double-unreadable-list", r.get("code") == "AUDIO_UNREADABLE", r)
    r = osyr("audio", "mic", "use", "2")
    check("double-unreadable-use-number", r.get("code") == "AUDIO_UNREADABLE", r)


def cache_cases():
    """Push to talk keeps its decision CACHE_S seconds (no pw-dump before every press), drops it on a choice or a
    Bluetooth change, and says when the microphone is not the one used last time."""
    calls = []
    world = {"dump": dump(node(BUILTIN, desc="Built-in Audio"), node(HEAD, desc="Buds Pro"), meta(BUILTIN))}

    def run(argv):
        calls.append(argv)
        return world["dump"] if argv == ["pw-dump"] else ""
    rc = micpick.choice
    micpick.choice = lambda: None
    try:
        try:
            os.unlink(micpick._cache_path())
        except OSError:
            pass
        first = micpick.target(run, now=1000.0)
        n = len(calls)
        again = micpick.target(run, now=1010.0)
        check("cache-second-press-no-pw-dump", first == again == HEAD and len(calls) == n == 1, calls)
        micpick.forget()
        world["dump"] = dump(node(BUILTIN, desc="Built-in Audio"), meta(BUILTIN))
        got = micpick.target(run, now=1011.0)
        check("cache-forget-decides-again", got == BUILTIN and len(calls) == 2, calls)
        check("cache-changed-said", micpick.CHANGED == {"from": "Buds Pro", "to": "Built-in Audio"}, micpick.CHANGED)
        micpick.target(run, now=1020.0)
        check("cache-same-not-said-again", not micpick.CHANGED and len(calls) == 2, micpick.CHANGED)
        micpick.target(run, now=1020.0 + micpick.CACHE_S + 1)
        check("cache-expires", len(calls) == 3, calls)
        world["dump"] = ""
        micpick.forget()
        try:
            micpick.target(run, now=2000.0)
            code = None
        except micpick.MicMissing as e:
            code = e.code
        check("cache-unreadable-refused", code == "MIC_UNREADABLE", code)
    finally:
        micpick.choice = rc
    # the microphone check waits for a headset's call profile before its seconds
    seen = iter(["a2dp-sink", "a2dp-sink", "headset-head-unit"])
    ra, rb = audio.run, micpick.bt_profile
    audio.run = lambda argv, timeout=10: (0, "[]", "")
    micpick.bt_profile = lambda n, d: next(seen, "headset-head-unit")
    try:
        check("check-waits-for-the-call-profile", audio.wait_headset_profile(HEAD, wait=3) is True
              and audio.wait_headset_profile(BUILTIN) is True)
        micpick.bt_profile = lambda n, d: "a2dp-sink"
        check("check-profile-gives-up", audio.wait_headset_profile(HEAD, wait=0.4) is False)
    finally:
        audio.run, micpick.bt_profile = ra, rb
    # a meeting of a call: its microphone's loopback is pinned too
    loads = []
    rp = meeting.pactl
    meeting.pactl = lambda *a: (loads.append(a), "alsa_output.x" if a[0].startswith("get-default") else "7")[1]
    try:
        meeting.call_source([], lambda m: None, HEAD)
    finally:
        meeting.pactl = rp
    mic_loop = [a for a in loads if a[:1] == ("load-module",) and f"source={HEAD}" in a]
    check("meeting-call-loopback-pinned", mic_loop and "source_dont_move=true" in mic_loop[0], loads)


def main():
    rule_cases()
    double_cases()
    cache_cases()
    parse_cases()
    pin_cases()
    cmd_cases()
    talk_cases()
    print(f"{len(names) - len(failed)}/{len(names)} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
