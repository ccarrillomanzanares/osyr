#!/usr/bin/env python3
"""OSYR — the microphone's hardware level (osyr/miclevel.py, osyr audio mic level|check), with a fake
amixer and pw-dump: no sound card is touched.

Usage: tests/miclevel_cases.py     prints the cases that fail; exit code 1 if any.

  parse-*    amixer contents: the exact output of the diag report of 8 Dec 2026 (HP laptop, AMD A8,
             HD-Audio, card 1: 'Internal Mic Boost' 3/3 and 'Capture' 63/63), a card with no boost,
             a USB microphone (dBminmax), a card with no microphone gain at all
  card-*     the card behind the default PipeWire source (alsa.card, alsa.id, api.alsa.path), never
             ALSA's "default"; Bluetooth and virtual sources have none
  step-*     one step at a time: the boost first, then 'Capture' by 3 dB, never under the floor
  watch-*    conversation mode's watcher: lowers while 2 s of speech clip, re-measures, tells once,
             traces each step (never the sound), gives up gracefully
  level-*    osyr audio mic level [auto|low|medium|high|<percent>], kept per card and put back
  check-*    analyze() and the advice of osyr audio mic check; review_wav() after push to talk
"""
import argparse
import array
import json
import math
import os
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = tempfile.mkdtemp(prefix="osyr-miclevel-")
os.environ.update(HOME=HOME, XDG_STATE_HOME=os.path.join(HOME, ".local", "state"),
                  XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_RUNTIME_DIR=HOME)
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import audio, miclevel as ml  # noqa: E402

failed, names = [], []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        failed.append(name)
        print(f"FAIL {name}: {detail}")


with open(os.path.join(ROOT, "tests", "data", "amixer-hp-a8.txt")) as f:
    HP = f.read()   # the report's 'amixer -c 1 contents', as it was

NO_BOOST = """numid=2,iface=MIXER,name='Capture Switch'
  ; type=BOOLEAN,access=rw------,values=2
  : values=on,on
numid=1,iface=MIXER,name='Capture Volume'
  ; type=INTEGER,access=rw---R--,values=2,min=0,max=63,step=0
  : values=63,63
  | dBscale-min=-17.25dB,step=0.75dB,mute=0
numid=3,iface=MIXER,name='Master Playback Volume'
  ; type=INTEGER,access=rw---R--,values=1,min=0,max=87,step=0
  : values=60
  | dBscale-min=-65.25dB,step=0.75dB,mute=0
"""

USB = """numid=2,iface=MIXER,name='Mic Capture Switch'
  ; type=BOOLEAN,access=rw------,values=1
  : values=on
numid=3,iface=MIXER,name='Mic Capture Volume'
  ; type=INTEGER,access=rw---R--,values=1,min=0,max=35,step=0
  : values=35
  | dBminmax-min=-12.00dB,max=23.00dB
numid=1,iface=CARD,name='Keep Interface'
  ; type=BOOLEAN,access=rw------,values=1
  : values=off
"""

NOTHING = """numid=1,iface=CARD,name='HDMI/DP,pcm=3 Jack'
  ; type=BOOLEAN,access=r-------,values=1
  : values=off
"""

# pw-dump of the report's laptop (the properties osyr-bench gave, read only), and of other sources
HP_NODE = {"media.class": "Audio/Source", "node.name": "alsa_input.pci-0000_00_14.2.analog-stereo",
           "alsa.card": 1, "alsa.id": "Generic", "alsa.card_name": "HD-Audio Generic",
           "alsa.components": "HDA:10ec0282,103c82f6,00100003", "api.alsa.path": "front:1", "device.api": "alsa",
           "device.bus": "pci"}
USB_NODE = {"media.class": "Audio/Source", "node.name": "alsa_input.usb-Mic-00.mono-fallback",
            "api.alsa.path": "hw:CARD=Device,DEV=0", "alsa.card_name": "USB PnP Sound Device", "device.bus": "usb"}
BT_NODE = {"media.class": "Audio/Source", "node.name": "bluez_input.AA_BB.0", "device.api": "bluez5"}


ACP_NODE = dict(HP_NODE, **{"object.path": "alsa:acp:Generic:0:capture", "card.profile.device": 0, "id": 56,
                             "node.description": "Built-in Audio Analog Stereo"})


def dump(node, default=None):
    return json.dumps([{"id": 30, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"},
                        "metadata": [{"subject": 0, "key": "default.audio.source",
                                      "value": {"name": default or node["node.name"]}}]},
                       {"id": node.get("id", 56), "type": "PipeWire:Interface:Node", "info": {"props": node}}])


class FakeCards:
    """amixer -c N contents|cset, and pw-dump, on texts held in memory. cset changes the text."""

    def __init__(self, cards, node):
        self.cards, self.node, self.calls = dict(cards), node, []
        self.fail_cset = False
        self.volume = 1.0   # wpctl's volume of the source (ACP: the card's boost and capture as one)
        # ACP as osyr-bench showed it (10 Dec 2026): the volume's dB under the maximum (+66) are the card's gain,
        # 'Capture' first (up to +30), then the boost in 12 dB steps; under 'Capture's lowest, software only.
        # A cset of either is read back into the volume. acp_follows False: a card whose gain does not follow.
        self.acp = "1" if str(node.get("object.path", "")).startswith("alsa:acp:") and "1" in self.cards else None
        self.acp_follows = True

    def _acp_set(self, vol):
        need = 66.0 + ml.vol_db(vol)
        cap = max(0, min(63, math.floor((min(30.0, need) + 17.25) / 0.75 + 1e-6)))
        boost = max(0, min(3, math.floor((need - (-17.25 + cap * 0.75)) / 12 + 1e-6)))
        self._cset("1", "9", f"{cap},{cap}")
        self._cset("1", "11", f"{boost},{boost}")

    def _cset(self, card, numid, vals):
        lines = self.cards[card].splitlines()
        for i, line in enumerate(lines):
            if line.startswith(f"numid={numid},"):
                j = i + 1
                while not lines[j].strip().startswith(": values="):
                    j += 1
                lines[j] = "  : values=" + vals
        self.cards[card] = "\n".join(lines) + "\n"

    def __call__(self, argv, timeout=5):
        self.calls.append(argv)
        if argv[0] == "pw-dump":
            return 0, dump(self.node), ""
        if argv[0] == "wpctl":
            if argv[2] not in (str(self.node.get("id", 56)), "@DEFAULT_AUDIO_SOURCE@"):
                return 1, "", f"Translate ID error: '{argv[2]}' is not a valid ID"
            if argv[1] == "get-volume":
                return 0, f"Volume: {self.volume:.2f}\n", ""
            if argv[1] == "set-volume":
                self.volume = float(argv[3])
                if self.acp and self.acp_follows:
                    self._acp_set(self.volume)
                return 0, "", ""
        if argv[0] != ml.AMIXER:
            return 127, "", "not found"
        card = argv[2]
        if card not in self.cards:
            return 1, "", f"amixer: Control hw:{card} open error: No such file or directory"
        if argv[3] == "contents":
            return 0, self.cards[card], ""
        if argv[3:5] == ["-q", "cset"]:
            if self.fail_cset:
                return 1, "", "amixer: Control hw:1 element write error: Operation not permitted"
            numid, vals = argv[5].split("=")[1], argv[6]
            self._cset(card, numid, vals)
            if self.acp == card:  # (ACP reads the card's change back into the source's volume)
                m = ml.Mixer(ml.Card(card, "k"), ml.parse_contents(self.cards[card]))
                self.volume = ml.db_vol(m.gain_db() - 66.0)
            return 0, "", ""
        return 1, "", "?"

    def values(self, card, name):
        c = next(c for c in ml.parse_contents(self.cards[card]) if c.name == name)
        return c.values


def install(fake):
    ml.run = fake
    return fake


def pcm_tone(seconds, db, clip=False):
    """A 220 Hz tone at db dBFS (clip: past full scale, cut at 32767 like a converter does)."""
    amp = 32767 * 10 ** (db / 20) * math.sqrt(2)
    out = array.array("h")
    for i in range(int(seconds * 16000)):
        v = amp * math.sin(2 * math.pi * 220 * i / 16000)
        out.append(int(max(-32767, min(32767, v * (2.5 if clip else 1)))))
    return out.tobytes()


def frames(pcm):
    return [pcm[i:i + 640] for i in range(0, len(pcm) - 639, 640)]


def reset_state():
    try:
        os.unlink(ml.state_path())
    except OSError:
        pass


def parse_cases():
    cs = ml.parse_contents(HP)
    names_ = [c.name for c in cs]
    check("parse-all-controls", len(cs) == 23 and "Internal Mic Boost Volume" in names_, (len(cs), names_))
    m = ml.Mixer(ml.Card("1", "k"), cs)
    check("parse-picks-internal-boost", [b.name for b in m.boosts] == ["Internal Mic Boost Volume"],
          m.boosts)
    check("parse-picks-capture", m.capture and m.capture.name == "Capture Volume" and m.capture.values == [63, 63]
          and m.capture.count == 2, m.capture)
    check("parse-db", m.gain_db() == 66.0 and m.max_db() == 66.0 and m.capture.db(0) == -17.25,
          (m.gain_db(), m.max_db()))
    check("parse-describe", m.describe() == "Internal Mic Boost 3/3 (+36 dB), Capture 63/63 (+30 dB)", m.describe())
    # an external microphone plugged in: its own boost
    plugged = HP.replace("name='Mic Jack'\n  ; type=BOOLEAN,access=r-------,values=1\n  : values=off",
                         "name='Mic Jack'\n  ; type=BOOLEAN,access=r-------,values=1\n  : values=on")
    m2 = ml.Mixer(ml.Card("1", "k"), ml.parse_contents(plugged))
    check("parse-jack-plugged-picks-its-boost", plugged != HP and [b.name for b in m2.boosts] == ["Mic Boost Volume"],
          m2.boosts)
    nb = ml.Mixer(ml.Card("0", "k"), ml.parse_contents(NO_BOOST))
    check("parse-no-boost", nb.boosts == [] and nb.capture.name == "Capture Volume", (nb.boosts, nb.capture))
    usb = ml.Mixer(ml.Card("Device", "k"), ml.parse_contents(USB))
    check("parse-usb-minmax", usb.capture.name == "Mic Capture Volume" and usb.capture.db(35) == 23.0
          and usb.capture.db(0) == -12.0 and usb.capture.count == 1, usb.capture)
    none = ml.Mixer(ml.Card("0", "k"), ml.parse_contents(NOTHING))
    check("parse-nothing", none.parts() == [], none.parts())
    check("parse-garbage", ml.parse_contents("Host is down\n") == [] and ml.parse_contents(None) == [])


def card_cases():
    c, why = ml.source_card(dump_text=dump(HP_NODE))
    check("card-from-alsa-card", c and c.ref == "1" and c.key == "Generic|HDA:10ec0282,103c82f6,00100003", (c, why))
    node = dict(HP_NODE)
    for k in ("alsa.card", "alsa.id"):
        node.pop(k)
    c, _ = ml.source_card(dump_text=dump(node))
    check("card-from-path", c and c.ref == "1", c)
    c, _ = ml.source_card(dump_text=dump(USB_NODE))
    check("card-usb-by-id", c and c.ref == "Device" and c.bus == "usb", c)
    c, why = ml.source_card(dump_text=dump(BT_NODE))
    check("card-bluetooth-none", c is None and "bluez5" in why, why)
    # the echo canceller's source is the default: the real microphone behind it
    echo = {"media.class": "Audio/Source", "node.name": "osyr-talk-source"}
    text = json.dumps(json.loads(dump(echo)) + [{"id": 57, "type": "PipeWire:Interface:Node", "info": {"props": HP_NODE}}])
    c, _ = ml.source_card(dump_text=text)
    check("card-behind-echo-canceller", c and c.ref == "1", c)
    c, why = ml.source_card(dump_text="[]")
    check("card-no-microphone", c is None and why == "no microphone", why)
    # amixer is asked for that card, never for "default" (no default card on that laptop)
    fake = install(FakeCards({"1": HP}, HP_NODE))
    m, why = ml.open_mixer()
    check("card-amixer-on-card-1", m and ["amixer", "-c", "1", "contents"] in fake.calls
          and not any("default" in a for call in fake.calls for a in call), fake.calls)
    install(FakeCards({"1": NOTHING}, HP_NODE))
    m, why = ml.open_mixer()
    check("card-no-gain-control", m is None and "no microphone gain" in why, why)
    install(FakeCards({}, HP_NODE))
    m, why = ml.open_mixer()
    check("card-amixer-fails", m is None and "amixer failed" in why, why)


def step_cases():
    m = ml.Mixer(ml.Card("1", "k"), ml.parse_contents(HP))
    moves = []
    while True:
        mv = m.step_down()
        if mv is None:
            break
        c, new = mv
        moves.append((c.name.split()[0], c.value, new))
        c.values = [new, new]
    check("step-boost-first", moves[:3] == [("Internal", 3, 2), ("Internal", 2, 1), ("Internal", 1, 0)], moves[:4])
    caps = [mv for mv in moves if mv[0] == "Capture"]
    check("step-capture-3-db", caps and caps[0] == ("Capture", 63, 59), caps[:2])
    check("step-floor", m.gain_db() >= ml.FLOOR_BOOSTED_DB and m.gain_db() < ml.FLOOR_BOOSTED_DB + 3,
          (m.gain_db(), moves[-2:]))
    nb = ml.Mixer(ml.Card("0", "k"), ml.parse_contents(NO_BOOST))
    while (mv := nb.step_down()):
        mv[0].values = [mv[1]] * 2
    check("step-no-boost-floor-0-db", -0.01 <= nb.gain_db() < 3, nb.gain_db())
    usb = ml.Mixer(ml.Card("D", "k"), ml.parse_contents(USB))
    n = 0
    while (mv := usb.step_down()):
        mv[0].values = [mv[1]]
        n += 1
    check("step-usb-floor-0-db", n >= 6 and -0.01 <= usb.gain_db() < 3, (n, usb.gain_db()))


def watch_cases():
    reset_state()
    fake = install(FakeCards({"1": HP}, HP_NODE))
    events, told = [], []
    w = ml.Watch(tracer=lambda **kw: events.append(kw), tell=told.append)
    loud = frames(pcm_tone(2.0, -3, clip=True))
    clean = frames(pcm_tone(2.0, -9))
    for f in loud:
        w.feed(f)
    low = [e for e in events if e.get("what") == "lowered"]
    check("watch-lowers-on-clipping", len(low) == 1 and low[0]["control"] == "Internal Mic Boost Volume"
          and low[0]["old"] == 3 and low[0]["new"] == 2 and low[0]["clipped_pct"] > 2, events)
    check("watch-sets-both-channels", fake.values("1", "Internal Mic Boost Volume") == [2, 2]
          and ["amixer", "-c", "1", "-q", "cset", "numid=11", "2,2"] in fake.calls, fake.calls[-1])
    check("watch-tells-once", told == ["lowered"], told)
    check("watch-trace-has-no-sound", all(set(e) <= {"step", "what", "control", "old", "new", "clipped_pct", "peak_db", "reason",
                                                     "gain_db", "clipped_pct_before", "steps", "level",
                                                     "by", "hardware"} for e in events),
          events)
    # still clipping: another step, not told again
    for f in loud + loud:
        w.feed(f)
    low = [e for e in events if e.get("what") == "lowered"]
    after = [e for e in events if e.get("what") == "after"]
    check("watch-steps-while-clipping", len(low) == 2 and low[1]["new"] == 1 and told == ["lowered"], low)
    check("watch-measures-after", after and after[0]["clipped_pct_before"] > 2 and "clipped_pct" in after[0], after)
    for f in clean + clean:
        w.feed(f)
    steps = len([e for e in events if e.get("what") == "lowered"])
    check("watch-settles", any(e.get("what") == "settled" for e in events) and steps in (2, 3), events[-2:])
    kept = ml.load_state()["cards"].get("Generic|HDA:10ec0282,103c82f6,00100003")
    check("watch-keeps-the-level", kept and kept["mode"] == "auto"
          and kept["controls"]["Internal Mic Boost Volume"] == 3 - steps, kept)
    # the assistant speaking: not judged
    events.clear()
    w2 = ml.Watch(tracer=lambda **kw: events.append(kw), tell=told.append)
    for f in loud:
        w2.feed(f, speaking=True)
    check("watch-ignores-own-voice", events == [], events)
    # silence and quiet speech: nothing
    for f in frames(pcm_tone(2.0, -45)):
        w2.feed(f)
    check("watch-quiet-nothing", events == [], events)
    # a Bluetooth microphone: nothing changed, traced, nobody told
    install(FakeCards({}, BT_NODE))
    events.clear()
    told2 = []
    w3 = ml.Watch(tracer=lambda **kw: events.append(kw), tell=told2.append)
    for f in loud + loud:
        w3.feed(f)
    check("watch-bluetooth-gives-up", len(events) == 1 and events[0]["what"] == "cannot" and not events[0]["ok"]
          and told2 == [] and not w3.lowered, events)
    # a card without controls
    install(FakeCards({"1": NOTHING}, HP_NODE))
    events.clear()
    w4 = ml.Watch(tracer=lambda **kw: events.append(kw))
    for f in loud:
        w4.feed(f)
    check("watch-no-controls-gives-up", events and events[0]["what"] == "cannot" and "no microphone gain" in events[0]["why"],
          events)
    # amixer refuses the write
    reset_state()
    fake = install(FakeCards({"1": HP}, HP_NODE))
    fake.fail_cset = True
    events.clear()
    w5 = ml.Watch(tracer=lambda **kw: events.append(kw))
    for f in loud:
        w5.feed(f)
    check("watch-write-refused", events and events[0]["what"] == "cannot" and "amixer" in events[0]["why"]
          and events[0].get("control") == "Internal Mic Boost Volume", events)
    # a level the person chose: left alone
    fake = install(FakeCards({"1": HP}, HP_NODE))
    m, _ = ml.open_mixer()
    ml.save_card(m, "manual", "high")
    events.clear()
    w6 = ml.Watch(tracer=lambda **kw: events.append(kw))
    for f in loud:
        w6.feed(f)
    check("watch-manual-left-alone", events and events[0]["what"] == "cannot" and fake.values("1", "Internal Mic Boost Volume")
          == [3, 3], events)
    # at the floor
    reset_state()
    floor = HP.replace("  : values=3,3\n  | dBscale-min=0.00dB,step=12.00dB,mute=0\nnumid=4",
                       "  : values=0,0\n  | dBscale-min=0.00dB,step=12.00dB,mute=0\nnumid=4").replace(
        ": values=63,63", ": values=37,37")
    install(FakeCards({"1": floor}, HP_NODE))
    events.clear()
    w7 = ml.Watch(tracer=lambda **kw: events.append(kw))
    for f in loud:
        w7.feed(f)
    check("watch-at-floor", floor != HP and events and events[0]["what"] == "cannot" and events[0]["why"] == "at the floor",
          events)
    check("watch-told-words", ml.told("es") == "He bajado la sensibilidad del micrófono porque saturaba."
          and ml.told("en").startswith("I lowered"))


def pw_cases():
    """The A8 laptop's card is driven by PipeWire (ACP): its source volume is the boost and the capture as one,
    and amixer's changes do not stick (WirePlumber puts them back). The level goes through wpctl."""
    reset_state()
    fake = install(FakeCards({"1": HP}, ACP_NODE))
    lv, why = ml.open_level()
    check("pw-chosen-for-acp", lv and lv.kind == "pipewire" and lv.id == 56 and lv.key ==
          "node:alsa_input.pci-0000_00_14.2.analog-stereo", (lv, why))
    check("pw-db", abs(ml.vol_db(0.25) + 36.1) < 0.2 and ml.db_vol(-36) == 0.251 and abs(ml.vol_db(0.30) + 31.4) < 0.1)
    events, told = [], []
    w = ml.Watch(tracer=lambda **kw: events.append(kw), tell=told.append)
    loud = frames(pcm_tone(2.0, -3, clip=True))
    for f in loud * 14:
        w.feed(f)
    low = [e for e in events if e.get("what") == "lowered"]
    sets = [c for c in fake.calls if c[:2] == ["wpctl", "set-volume"]]
    check("pw-steps-by-wpctl", low and low[0]["by"] == "pipewire" and low[0]["control"] == "source volume"
          and low[0]["old"] == 1.0 and low[0]["new"] == ml.db_vol(-6) and sets[0] == ["wpctl", "set-volume", "56", "0.794"]
          and not any(c[3:5] == ["-q", "cset"] for c in fake.calls[:sets and fake.calls.index(sets[0]) + 3]
                      if c[0] == "amixer"), (low[:1], sets[:1]))
    check("pw-trace-hardware", "Internal Mic Boost" in low[0]["hardware"], low[0])
    check("pw-floor", abs(fake.volume - ml.db_vol(-56)) < 0.002 and any(e.get("why") == "at the floor" for e in events)
          and told == ["lowered"] and fake.values("1", "Capture Volume") == [36, 36], (fake.volume, events[-1]))
    # (ACP sets the boost in 12 dB steps, rounding down: a step of the volume that left the card where it was, the
    # rest made up in software, is made on the card by amixer: the boost 2->1 at 0.63, 'Capture' 63->59 at 0.32)
    check("pw-boost-step-by-amixer", [(e["control"], e["old"], e["new"]) for e in events if e.get("by") == "amixer"]
          == [("Internal Mic Boost Volume", 2, 1), ("Capture Volume", 63, 59)]
          and fake.values("1", "Internal Mic Boost Volume") == [0, 0],
          [e for e in events if e.get("by") == "amixer"])
    check("pw-floor-stays", len(low) == len([e for e in events if e.get("what") == "lowered"]) and len(low) < 12, len(low))
    kept = ml.load_state()["cards"].get("node:alsa_input.pci-0000_00_14.2.analog-stereo")
    check("pw-kept-by-node", kept and abs(kept["controls"]["source volume"] - fake.volume) < 0.006, kept)
    # the small step when it clips a little
    fake.volume = 1.0
    lv, _ = ml.open_level()
    check("pw-small-step", lv.next_step(3.0)[2] == ml.db_vol(-3) and lv.next_step(30.0)[2] == ml.db_vol(-6))
    # the commands through PipeWire; restore after a reboot put 0.20 back
    r = audio.mic(ns(value="low"))
    check("pw-level-low", r.ok and abs(fake.volume - ml.db_vol(ml.PW_FLOOR_DB * 0.85)) < 0.002 and 0.29 <= fake.volume <= 0.33,
          (r.text, fake.volume))
    want = fake.volume
    fake.volume = 0.20
    r = audio.mic(ns(value="restore"))
    check("pw-restore", r.ok and abs(fake.volume - want) < 0.002, (r.data, fake.volume))
    r = audio.mic(ns())
    check("pw-show", r.ok and r.data["by"] == "pipewire" and "dB from the maximum" in r.text, r.text)
    # a soft-mixer source (PipeWire does not drive the hardware): amixer
    install(FakeCards({"1": HP}, dict(ACP_NODE, **{"api.alsa.soft-mixer": "true"})))
    lv, _ = ml.open_level()
    check("pw-soft-mixer-uses-amixer", lv and lv.kind == "amixer", lv)
    # wpctl cannot read it: amixer
    fk = install(FakeCards({"1": HP}, dict(ACP_NODE, id=99)))
    fk.node = dict(ACP_NODE, id=99)
    fk.__class__ = type("NoWp", (FakeCards,), {"__call__": lambda self, argv, timeout=5: (1, "", "x")
                                               if argv[0] == "wpctl" else FakeCards.__call__(self, argv, timeout)})
    lv, _ = ml.open_level()
    check("pw-no-wpctl-falls-back", lv and lv.kind == "amixer", lv)


def clip_floor_cases():
    """osyr-bench, 10 Dec 2026 (v0.52.0): the source at 0.25, the usual floor, was still Capture 62/63 (+29 dB) with
    no boost, and every recording clipped 10-27 %: 'at the floor' each time, nothing lowered. While it clips it now
    goes under that floor, and the card's own gain must come down with it (else amixer lowers it)."""
    reset_state()
    bench = HP.replace("  : values=3,3\n  | dBscale-min=0.00dB,step=12.00dB,mute=0\nnumid=4",
                       "  : values=0,0\n  | dBscale-min=0.00dB,step=12.00dB,mute=0\nnumid=4").replace(
        ": values=63,63", ": values=62,62")
    fake = install(FakeCards({"1": bench}, ACP_NODE))
    fake.volume = 0.25
    events = []
    w = ml.Watch(tracer=lambda **kw: events.append(kw))
    for f in frames(pcm_tone(2.0, -3, clip=True)):
        w.feed(f)
    low = [e for e in events if e.get("what") == "lowered"]
    check("clip-under-pw-floor", low and fake.volume < 0.25 and low[0].get("under_floor") is True
          and not any(e.get("why") == "at the floor" for e in events), events)
    check("clip-hardware-lower", fake.values("1", "Capture Volume")[0] < 62, fake.values("1", "Capture Volume"))
    # it only clipped a little, or not at all: the usual floor holds
    lv, _ = ml.open_level()
    check("clip-floor-only-while-clipping", lv.next_step(1.0) is None and lv.next_step(15.0) is not None
          and abs(getattr(lv, "clip_floor_db", lambda: 0)() + 56) < 0.01, (lv.next_step(1.0), lv.clip_floor_db()))
    # the card cannot be read: down to PW_CLIP_FLOOR_DB at most
    check("clip-floor-no-card", getattr(ml, "PW_CLIP_FLOOR_DB", None) is not None
          and ml.PwLevel(ACP_NODE, 0.25, None).clip_floor_db() == ml.PW_CLIP_FLOOR_DB)
    # review_wav (push to talk) at 0.25: one step under the floor, not 'at the floor'
    reset_state()
    fake = install(FakeCards({"1": bench}, ACP_NODE))
    fake.volume = 0.25
    path = os.path.join(HOME, "ptt-clipped.wav")
    with wave.open(path, "wb") as wv:
        wv.setnchannels(1)
        wv.setsampwidth(2)
        wv.setframerate(16000)
        wv.writeframes(pcm_tone(2.2, -3, clip=True))
    events = []
    got = ml.review_wav(path, tracer=lambda **kw: events.append(kw))
    check("clip-review-wav-lowers", got == "lowered" and fake.volume < 0.25 and fake.values("1", "Capture Volume")[0] < 62,
          (got, fake.volume, events))
    # a card whose gain does not follow the source's volume (PipeWire scales it in software, after the converter):
    # amixer lowers the card's capture itself, and the step is traced as such
    reset_state()
    fake = install(FakeCards({"1": bench}, ACP_NODE))
    fake.volume = 0.25
    fake.acp_follows = False
    events = []
    w = ml.Watch(tracer=lambda **kw: events.append(kw))
    for f in frames(pcm_tone(2.0, -3, clip=True)):
        w.feed(f)
    card = [e for e in events if e.get("by") == "amixer"]
    check("clip-card-did-not-follow", card and card[0]["control"] == "Capture Volume" and card[0]["old"] == 62
          and card[0]["new"] == 58 and card[0]["why"] == "the card's gain did not follow"
          and fake.values("1", "Capture Volume") == [58, 58], (events, fake.values("1", "Capture Volume")))
    # ...and at the card's floor it says so (and does not go under it)
    reset_state()
    floor = bench.replace(": values=62,62", ": values=36,36")
    fake = install(FakeCards({"1": floor}, ACP_NODE))
    fake.volume = 0.25
    fake.acp_follows = False
    events = []
    w = ml.Watch(tracer=lambda **kw: events.append(kw))
    for f in frames(pcm_tone(2.0, -3, clip=True)):
        w.feed(f)
    check("clip-card-at-its-floor", any(e.get("why") == "the card's gain did not follow, at its floor" for e in events)
          and fake.values("1", "Capture Volume") == [36, 36], events)


def review_cases():
    """The review of miclevel: a level OSYR lowered by itself is never put back over the person's own volume,
    'osyr audio volume N --mic' forgets the kept level, and a level too low goes up again."""
    reset_state()
    fake = install(FakeCards({"1": HP}, ACP_NODE))
    w = ml.Watch()
    for f in frames(pcm_tone(2.0, -3, clip=True)):
        w.feed(f)
    lowered = fake.volume
    fake.volume = 0.6   # the person turned it up themselves
    changed = ml.restore()
    check("review-auto-not-restored", lowered < 1.0 and changed == [] and fake.volume == 0.6, (lowered, changed))
    audio.mic(ns(value="low"))
    fake.volume = 0.6
    check("review-manual-restored", ml.restore() and fake.volume < 0.4, fake.volume)
    # the person's own volume forgets the kept level
    keep_run, keep_bar = audio.run, audio.refresh_bar
    audio.run, audio.refresh_bar = (lambda args, timeout=10: fake(args, timeout)), (lambda: None)
    try:
        r = audio.volume(argparse.Namespace(mic=True, level="60"))
    finally:
        audio.run, audio.refresh_bar = keep_run, keep_bar
    lv, _ = ml.open_level()
    check("review-volume-forgets", r.ok and ml.saved(lv) is None and fake.volume == 0.6, (r.ok, ml.saved(lv)))
    # too quiet three times in a row: one step up; never back to where it clipped; never a chosen level
    reset_state()
    fake = install(FakeCards({"1": HP}, ACP_NODE))
    fake.volume = 0.20
    events = []
    w = ml.Watch(tracer=lambda **kw: events.append(kw))
    w.heard(-40)
    w.heard(-45)
    check("review-two-quiet-nothing", fake.volume == 0.20, fake.volume)
    w.heard(-50)
    up = [e for e in events if e.get("what") == "raised"]
    check("review-quiet-raises", up and 0.20 < fake.volume <= ml.db_vol(ml.PW_FLOOR_DB) and abs(up[0]["new"] - fake.volume) < 0.006,
          (fake.volume, events))
    w.heard(-10)
    w.heard(-40)
    w.heard(-40)
    check("review-loud-one-resets-count", len([e for e in events if e.get("what") == "raised"]) == 1, events[-2:])
    w.ceiling = ml.vol_db(fake.volume) + 2.0  # it clipped 2 dB above: a 3 dB step would reach it
    before = fake.volume
    for _ in range(3):
        w.heard(-40)
    check("review-not-raised-to-clipping", fake.volume == before and events[-1]["what"] == "not-raised", events[-1])
    w.ceiling = None
    lv, _ = ml.open_level()
    ml.save_card(lv, "manual", "low")
    before = fake.volume
    for _ in range(3):
        w.heard(-40)
    check("review-manual-not-raised", fake.volume == before, fake.volume)
    # amixer cards go up too: Capture first
    reset_state()
    low = HP.replace(": values=63,63", ": values=40,40")
    fake = install(FakeCards({"1": low}, HP_NODE))
    w = ml.Watch()
    for _ in range(3):
        w.heard(-40)
    check("review-amixer-raises-capture", fake.values("1", "Capture Volume") == [44, 44],
          fake.values("1", "Capture Volume"))


def ns(**kw):
    d = {"state": "level", "value": None, "seconds": 5}
    d.update(kw)
    return argparse.Namespace(**d)


def level_cases():
    reset_state()
    fake = install(FakeCards({"1": HP}, HP_NODE))
    r = audio.mic(ns())
    check("level-show", r.ok and r.data["percent"] == 100 and r.data["mode"] == "auto"
          and "Internal Mic Boost 3/3" in r.text, (r.ok, r.text))
    r = audio.mic(ns(value="low"))
    b, c = fake.values("1", "Internal Mic Boost Volume"), fake.values("1", "Capture Volume")
    m, _ = ml.open_mixer()
    check("level-low", r.ok and m.gain_db() is not None and 33 <= m.gain_db() <= 38 and b[0] <= 1, (r.text, b, c, m.gain_db()))
    check("level-low-kept-manual", ml.saved(m)["mode"] == "manual", ml.saved(m))
    audio.mic(ns(value="high"))
    check("level-high-is-max", fake.values("1", "Internal Mic Boost Volume") == [3, 3]
          and fake.values("1", "Capture Volume") == [63, 63])
    audio.mic(ns(value="medium"))
    m, _ = ml.open_mixer()
    check("level-medium", 44 <= m.gain_db() <= 48, m.gain_db())
    audio.mic(ns(value="0"))
    m, _ = ml.open_mixer()
    check("level-0-never-under-the-floor", ml.FLOOR_BOOSTED_DB <= m.gain_db() <= 31 and m.percent() == 0,
          (m.gain_db(), m.percent()))
    r = audio.mic(ns(value="150"))
    check("level-bad", not r.ok and r.code == "AUDIO_BAD_LEVEL", r.code)
    r = audio.mic(ns(value="loud"))
    check("level-bad-word", not r.ok and r.code == "AUDIO_BAD_LEVEL", r.code)
    for bad in ("-0", "+5", "1e2", "50.5"):
        r = audio.mic(ns(value=bad))
        check(f"level-bad-{bad}", not r.ok and r.code == "AUDIO_BAD_LEVEL", r.code)
    r = audio.mic(ns(value="auto"))
    m, _ = ml.open_mixer()
    check("level-auto", r.ok and ml.saved(m)["mode"] == "auto", ml.saved(m))
    # put back after WirePlumber or the firmware reset it
    audio.mic(ns(value="low"))
    want = (fake.values("1", "Internal Mic Boost Volume"), fake.values("1", "Capture Volume"))
    fake.cards["1"] = HP
    r = audio.mic(ns(value="restore"))
    check("level-restore", r.ok and len(r.data["changed"]) == 2 and
          (fake.values("1", "Internal Mic Boost Volume"), fake.values("1", "Capture Volume")) == want, (r.data, want))
    r = audio.mic(ns(value="restore"))
    check("level-restore-twice-nothing", r.ok and r.data["changed"] == [], r.data)
    # no mixer: a clear failure, and restore stays quiet
    install(FakeCards({}, BT_NODE))
    r = audio.mic(ns())
    check("level-no-mixer", not r.ok and r.code == "AUDIO_NO_MIXER" and "bluez5" in r.text, (r.code, r.text))
    r = audio.mic(ns(value="restore"))
    check("level-restore-no-mixer-quiet", r.ok, r.code)
    # a USB microphone: capture only
    reset_state()
    fake = install(FakeCards({"Device": USB}, USB_NODE))
    audio.mic(ns(value="low"))
    m, _ = ml.open_mixer()
    check("level-usb-low", 0 <= m.gain_db() <= 2 + 23 and fake.values("Device", "Mic Capture Volume")[0] < 35,
          (m.gain_db(), fake.values("Device", "Mic Capture Volume")))
    # a card with no dB information: proportional, never under half of Capture
    nodb = NO_BOOST.replace("  | dBscale-min=-17.25dB,step=0.75dB,mute=0\n", "")
    fake = install(FakeCards({"0": nodb}, dict(HP_NODE, **{"alsa.card": 0})))
    audio.mic(ns(value="0"))
    check("level-no-db", fake.values("0", "Capture Volume") == [31, 31], fake.values("0", "Capture Volume"))
    # the parser of the command line
    p = argparse.ArgumentParser()
    audio.register(p.add_subparsers())
    a = p.parse_args(["audio", "mic", "level", "low"])
    b = p.parse_args(["audio", "mic", "check"])
    c = p.parse_args(["audio", "mic", "mute"])
    check("level-parser", (a.state, a.value, b.state, c.state) == ("level", "low", "check", "mute"), (a, b, c))
    r = audio.mic(argparse.Namespace(state="mute", value="x", seconds=5))
    check("level-mute-with-value-refused", not r.ok and r.code == "AUDIO_BAD_LEVEL", r.code)


def check_cases():
    a = ml.analyze(pcm_tone(5.0, -3, clip=True))
    check("check-clipping", a["clipped_pct"] > 50 and ml.advice(a)[0] == "clipping", a)
    a = ml.analyze(pcm_tone(5.0, -12))
    check("check-good", a["clipped_pct"] == 0 and ml.advice(a)[0] == "good", (a, ml.advice(a)))
    a = ml.analyze(pcm_tone(5.0, -50))
    check("check-quiet", ml.advice(a)[0] == "quiet", a)
    a = ml.analyze(b"\0" * 32000 * 5)
    check("check-silent", ml.advice(a)[0] == "silent", a)
    check("check-empty", ml.analyze(b"")["seconds"] == 0)
    # the command: a fake recorder writes the WAV; the result says what to do; the WAV is deleted
    old = audio.record_seconds, audio.get_volume

    def fake_record(secs, out, ready=None):
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(pcm_tone(secs, -3, clip=True))
        fake_record.path = out
    audio.record_seconds, audio.get_volume = fake_record, lambda target: (100, False)
    try:
        install(FakeCards({"1": HP}, HP_NODE))
        r = audio.mic(ns(state="check"))
        check("check-command", r.ok and r.data["verdict"] == "clipping" and "osyr audio mic level low" in r.text
              and "Internal Mic Boost 3/3" in r.data["level"] and not os.path.exists(fake_record.path), (r.ok, r.text))
        audio.record_seconds = lambda secs, out, ready=None: "pw-record ended by itself (exit 1)"
        r = audio.mic(ns(state="check"))
        check("check-recorder-failed", not r.ok and r.code == "AUDIO_RECORD_FAILED", r.code)
    finally:
        audio.record_seconds, audio.get_volume = old
    # after push to talk: one step when it clipped, nothing when it did not
    reset_state()
    fake = install(FakeCards({"1": HP}, HP_NODE))
    path = os.path.join(HOME, "ptt.wav")
    for name, data, want in (("clipped", pcm_tone(3.0, -3, clip=True), "lowered"), ("clean", pcm_tone(3.0, -10), None)):
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(data)
        events = []
        got = ml.review_wav(path, tracer=lambda **kw: events.append(kw))
        check(f"check-review-{name}", got == want, (got, events))
    check("check-review-one-step", fake.values("1", "Internal Mic Boost Volume") == [2, 2],
          fake.values("1", "Internal Mic Boost Volume"))
    check("check-review-unreadable", ml.review_wav(os.path.join(HOME, "missing.wav")) is None)


def hot_cases():
    """22 Dec 2026, an HP laptop with a Realtek ALC236: the built-in microphone with 'Capture' at 63/63 and a floor of
    -48 dB, nearly every utterance let go as noise. The watch acts from the utterances let go, and at the start."""
    # the utterances let go
    reset_state()
    fake = install(FakeCards({"1": HP}, ACP_NODE))
    events = []
    w = ml.Watch(tracer=lambda **kw: events.append(kw))
    check("rejected-one-is-not-enough", w.rejected(floor_db=-48.0) is False and not [e for e in events if e["what"] == "lowered"])
    check("rejected-two-lower-a-step", w.rejected(floor_db=-48.0) is True and fake.volume < 1.0, fake.volume)
    low = [e for e in events if e.get("what") == "lowered"]
    check("rejected-traced-why", low and low[0]["reason"].startswith("rejected: floor -48 dB") and low[0]["by"] == "pipewire", low)
    check("rejected-counts-from-zero-again", w.rejected(floor_db=-48.0) is False)
    reset_state()
    fake = install(FakeCards({"1": HP}, ACP_NODE))
    w = ml.Watch(tracer=lambda **kw: None)
    check("rejected-quiet-room-never", not any(w.rejected(floor_db=-60.0) for _ in range(6)) and fake.volume == 1.0)
    check("rejected-clipped-lowers", not w.rejected(floor_db=-60.0, clipped_pct=9.0)
          and w.rejected(floor_db=-60.0, clipped_pct=9.0) and fake.volume < 1.0, fake.volume)
    # a kept utterance in between (heard) starts the count again
    reset_state()
    fake = install(FakeCards({"1": HP}, ACP_NODE))
    w = ml.Watch(tracer=lambda **kw: None)
    w.rejected(floor_db=-48.0)
    w.heard(-20.0)
    check("rejected-kept-resets", w.rejected(floor_db=-48.0) is False and fake.volume == 1.0)
    # never a level the person chose
    reset_state()
    fake = install(FakeCards({"1": HP}, ACP_NODE))
    lv, _ = ml.open_level()
    ml.save_card(lv, "manual", "chosen")
    events = []
    w = ml.Watch(tracer=lambda **kw: events.append(kw))
    w.rejected(floor_db=-48.0)
    check("rejected-manual-untouched", w.rejected(floor_db=-48.0) is False and fake.volume == 1.0
          and any("chose the level" in e.get("why", "") for e in events), events)
    check("rejected-after-give-up-nothing", w.rejected(floor_db=-48.0) is False and w.rejected(floor_db=-48.0) is False)
    # the sane start: capture at its maximum and a hot floor
    reset_state()
    fake = install(FakeCards({"1": HP}, ACP_NODE))
    events = []
    w = ml.Watch(tracer=lambda **kw: events.append(kw))
    n = w.start_check(-47.5, 0.0, -10.0)
    st = [e for e in events if e.get("what") == "start"]
    check("start-one-step-then-measures", n == 1 and 0.8 < fake.volume < 1.0 and st and st[0]["taken"] == 1, (n, fake.volume, events))
    check("start-stops-when-floor-ok", w.start_check(-55.0) == 0 and w.start_check(-47.0) == 0 and fake.volume > 0.8)
    reset_state()
    fake = install(FakeCards({"1": HP}, ACP_NODE))
    w = ml.Watch(tracer=lambda **kw: None)
    check("start-second-step-if-still-hot", w.start_check(-47.5) == 1 and w.start_check(-48.0) == 1 and w.start_check(-48.0) == 0
          and fake.volume < 0.8, fake.volume)
    check("start-sets-no-ceiling", w.ceiling is None, w.ceiling)
    # a person heard too quietly afterwards may go back up past where it started
    w.quiet = 0
    for _ in range(3):
        w.heard(-40.0)
    check("start-quiet-raise-allowed", w.raised == 1, w.raised)
    reset_state()
    fake = install(FakeCards({"1": HP}, ACP_NODE))
    w = ml.Watch(tracer=lambda **kw: None)
    check("start-quiet-room-untouched", w.start_check(-60.0) == 0 and fake.volume == 1.0)
    reset_state()
    fake = install(FakeCards({"1": HP}, ACP_NODE))
    fake._acp_set(0.05)     # a capture already under its maximum (the person's level, or what WirePlumber kept)
    fake.volume = 0.05
    events = []
    w = ml.Watch(tracer=lambda **kw: events.append(kw))
    check("start-capture-not-at-max-untouched", w.start_check(-47.5) == 0 and fake.volume == 0.05
          and [e for e in events if e.get("what") == "start" and e.get("taken") == 0], (fake.volume, events))
    reset_state()
    fake = install(FakeCards({"1": HP}, ACP_NODE))
    lv, _ = ml.open_level()
    ml.save_card(lv, "manual", "chosen")
    w = ml.Watch(tracer=lambda **kw: None)
    check("start-manual-untouched", w.start_check(-47.5) == 0 and fake.volume == 1.0, fake.volume)
    # the card read by amixer alone (no ACP): the capture control itself
    reset_state()
    fake = install(FakeCards({"1": HP}, HP_NODE))
    w = ml.Watch(tracer=lambda **kw: None)
    check("start-amixer-card", w.start_check(-47.5) == 1 and fake.values("1", "Internal Mic Boost Volume") != [3, 3],
          fake.values("1", "Internal Mic Boost Volume"))
    # never a Bluetooth headset, nor a source with no card behind it, whatever its volume
    reset_state()
    fake = install(FakeCards({"1": HP}, BT_NODE))
    w = ml.Watch(tracer=lambda **kw: None, opener=lambda src: (ml.PwLevel(dict(BT_NODE, id=56), 1.0), ""))
    check("start-bluetooth-untouched", w.start_check(-47.5) == 0 and not [c for c in fake.calls if c[:2] == ["wpctl", "set-volume"]],
          fake.calls)
    w = ml.Watch(tracer=lambda **kw: None, opener=lambda src: (None, "no card"))
    check("start-no-card-untouched", w.start_check(-47.5) == 0)
    # a fan's floor: lowering for rejected utterances stops after REJECTED_MAX steps
    reset_state()
    fake = install(FakeCards({"1": HP}, ACP_NODE))
    w = ml.Watch(tracer=lambda **kw: None)
    steps = sum(bool(w.rejected(floor_db=-45.0)) for _ in range(40))
    check("rejected-capped", steps == ml.REJECTED_MAX, steps)


def main():
    real = ml.run
    try:
        parse_cases()
        card_cases()
        step_cases()
        watch_cases()
        hot_cases()
        level_cases()
        pw_cases()
        clip_floor_cases()
        review_cases()
        check_cases()
    finally:
        ml.run = real
    print(f"{len(names) - len(failed)}/{len(names)} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
