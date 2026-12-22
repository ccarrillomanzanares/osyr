"""miclevel — the microphone's hardware gain: the sound card's own mixer (ALSA, through amixer).

Why (diag report of 8 Dec 2026, an HP laptop with an AMD A8): the built-in microphone had
'Internal Mic Boost' at 3 of 3 (+36 dB) and 'Capture' at 63 of 63 (+30 dB). Speech reached 0 dB and
12-16 % of the frames were clipped, and the recogniser (whisper then) read the distorted sound as nothing. A clipped
sound cannot be mended after the card made it: the gain has to come down before the converter.

- Watch: conversation mode feeds it the microphone's frames. When 2 s of speech have more than
  2 % of their frames clipped, it lowers the card's gain one step (first the microphone's boost,
  12 dB a step on HD-Audio, then 'Capture', 3 dB a step), measures the next 2 s again, and goes on
  only while it still clips. Never under a floor (FLOOR_BOOSTED_DB for a card with a boost, 0 dB of
  'Capture' otherwise): a deaf microphone is worse than a loud one. The person is told once.
- Also from what was let go (22 Dec 2026, an HP laptop with a Realtek ALC236: 'Capture' at 63/63 and a floor of -48 dB,
  and almost every utterance let go as noise, none of it clipped for the frames the watch judges): `rejected()` counts the
  utterances talk let go as noise (no voice, sparse voice, too many words...) and, REJECTED_IN_A_ROW of them in a row
  with the floor over HOT_FLOOR_DB (or clipped), lowers one step. `start_check()`: 3 s into a session, when the card's
  capture control is at its maximum and the floor is hot, it takes START_STEPS steps at once, instead of waiting for
  clipping (the sound the assistant's own voice made does not count as clipping: talk.py leaves it out).
- Through PipeWire (PwLevel, most laptops): the source's volume, whose usual floor (0.25) it passes only while it
  still clips, down to the card's own floor (10 Dec 2026: 0.25 still clipped 10-27 %). When the card's gain does
  not follow a step (PipeWire made it up in software, after the converter), one step on the card itself (amixer).
- review_wav(): the same for one recording (push to talk, /voice): at most one step for each.
- The level is kept per microphone (PipeWire node, or card) in ~/.local/state/osyr/mic-level.json.
  Only a level the person chose ('osyr audio mic level') is put back at the session's start and
  when conversation mode starts; one OSYR lowered by itself is left to WirePlumber, so the person's
  own volume is never undone ('osyr audio volume --mic' forgets the entry). Speech heard under
  -30 dB three times in a row raises the level a step, never back to where it clipped.
- set_level() and check(): 'osyr audio mic level' and 'osyr audio mic check' (audio.py).

The card is the one behind the default PipeWire source (or the one conversation mode records from):
its pw-dump properties (alsa.card, alsa.id), never ALSA's "default", which on that laptop is no card
at all (card 0 is HDMI). A source with no ALSA card under it (Bluetooth, a virtual one), a card with
no capture control, or no amixer: nothing is changed, it is traced, and the warning stays.

Traces: control, old and new step, clipped_pct before and after; never the sound.
"""
import array
import json
import math
import os
import re
import subprocess
import time
import wave

AMIXER = "amixer"
FRAME = 320              # 20 ms at 16 kHz
CLIP = 32000             # a sample this loud (of 32767) counts as clipped
WINDOW = 100             # frames: 2 s
CLIP_HIGH = 2.0          # % of a window's frames clipped: one step down
CLIP_OK = 0.5            # % under which it is settled
VOICE_DB = -30.0         # a window whose loudest frame is under this has no speech to judge
QUIET_DB = -30.0         # an utterance whose loudest moment is under this was heard too quietly...
QUIET_IN_A_ROW = 3       # ...and this many in a row raise the level one step
HOT_FLOOR_DB = -50.0     # a room floor above this (dBFS, the recogniser's quietest-frame measure) is a microphone set too hot:
                         # the HP laptop's built-in one at Capture 63/63 (+30 dB) had -48 and its speech was let go as noise
REJECTED_MAX = 3         # steps a session takes this way at most (a fan's floor does not go away by lowering)
REJECTED_IN_A_ROW = 2    # utterances in a row let go as noise, with the floor hot or clipped, lower the level one step
START_STEPS = 2          # steps (3 dB each) at a session's start, one at a time (the floor is measured again between
                         # them), when an ALSA card's capture is at its maximum and the floor is hot
SETTLE_FRAMES = 10       # frames skipped after a change (the sound already on its way)
FLOOR_BOOSTED_DB = 10.0  # total gain (boost + capture) a card with a microphone boost keeps at least
CAPTURE_STEP_DB = 3.0    # one step of 'Capture'
SPAN_DB = 36.0           # 'osyr audio mic level 0' is this far under the maximum (or the floor, if higher)
# (low is near the floor: on the A8 laptop the right level was 5 dB over it, 0.30 of PipeWire's volume)
NAMED = {"low": 15, "medium": 45, "high": 100}
TOLD = {"es": "He bajado la sensibilidad del micrófono porque saturaba.",
        "en": "I lowered the microphone's sensitivity because it was clipping.",
        "fr": "J'ai baissé la sensibilité du micro parce qu'il saturait.",
        "ca": "He abaixat la sensibilitat del micròfon perquè saturava.",
        "de": "Ich habe die Empfindlichkeit des Mikrofons gesenkt, weil es übersteuerte.",
        "it": "Ho abbassato la sensibilità del microfono perché saturava.",
        "pt": "Baixei a sensibilidade do microfone porque estava a saturar."}


def told(lang):
    return TOLD.get((lang or "")[:2], TOLD["en"])


def run(argv, timeout=5):
    """(exit code, output, error). Replaced in the tests."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", f"{type(e).__name__}: {e}"


# --- amixer contents --------------------------------------------------------------------

class Control:
    def __init__(self, numid, iface, name):
        self.numid, self.iface, self.name = numid, iface, name
        self.type, self.access, self.count = "", "", 1
        self.min = self.max = 0
        self.values = []
        self.db_min = self.db_max = self.db_step = None  # dB at min, at max; per unit for dBscale

    @property
    def writable(self):
        return "w" in self.access[:2]

    @property
    def value(self):
        return self.values[0] if self.values else self.min

    def has_db(self):
        return self.db_step is not None or (self.db_min is not None and self.db_max is not None)

    def db(self, v):
        """dB at step v, or None when the card does not say."""
        if self.db_step is not None:
            return self.db_min + (v - self.min) * self.db_step
        if self.db_min is not None and self.db_max is not None and self.max > self.min:
            return self.db_min + (self.db_max - self.db_min) * (v - self.min) / (self.max - self.min)
        return None

    def __repr__(self):
        return f"Control({self.name!r}, {self.values}, {self.min}-{self.max})"


def _db(text):
    return float(text.replace("dB", ""))


def parse_contents(text):
    """amixer -c N contents, as a list of Control. Lines it does not know are skipped."""
    out, cur = [], None
    for line in (text or "").splitlines():
        s = line.strip()
        m = re.match(r"numid=(\d+),iface=(\w+),name='(.*)'", s)
        if m:
            cur = Control(int(m.group(1)), m.group(2), m.group(3))
            out.append(cur)
            continue
        if cur is None:
            continue
        if s.startswith("; type="):
            f = dict(kv.split("=", 1) for kv in s[2:].split(",") if "=" in kv)
            cur.type, cur.access = f.get("type", ""), f.get("access", "")
            try:
                cur.count = int(f.get("values", "1"))
                cur.min, cur.max = int(f.get("min", "0")), int(f.get("max", "0"))
            except ValueError:
                pass
        elif s.startswith(": values="):
            try:
                cur.values = [{"on": 1, "off": 0}.get(v, v) for v in s[len(": values="):].split(",")]
                cur.values = [int(v) for v in cur.values]
            except ValueError:
                cur.values = []
        elif s.startswith("| dBscale-"):
            f = dict(kv.split("=", 1) for kv in s[2:].replace("dBscale-", "").split(",") if "=" in kv)
            try:
                cur.db_min, cur.db_step = _db(f["min"]), _db(f["step"])
            except (KeyError, ValueError):
                pass
        elif s.startswith("| dBminmax-") or s.startswith("| dBrange-"):
            f = dict(kv.split("=", 1) for kv in re.sub(r"dB(minmax|range)-", "", s[2:]).split(",") if "=" in kv)
            try:
                cur.db_min, cur.db_max = _db(f["min"]), _db(f["max"])
            except (KeyError, ValueError):
                pass
    return out


def _volume(c):
    return c.iface == "MIXER" and c.type == "INTEGER" and c.writable and c.max > c.min and "Playback" not in c.name


def pick_boosts(controls):
    """The boost of the microphone in use: an external one whose jack is plugged, else the built-in
    one ('Internal Mic Boost'), else every microphone boost the card has."""
    boosts = [c for c in controls if _volume(c) and re.search(r"\bMic Boost\b", c.name)]
    if len(boosts) <= 1:
        return boosts
    jacks = {c.name[:-len(" Jack")]: bool(c.values and c.values[0]) for c in controls
             if c.iface == "CARD" and c.name.endswith(" Jack") and c.type == "BOOLEAN"}
    for b in boosts:  # an external microphone plugged in: its own boost
        prefix = b.name.split(" Boost")[0]
        if not prefix.startswith("Internal") and jacks.get(prefix):
            return [b]
    internal = [b for b in boosts if b.name.startswith("Internal Mic")]
    return internal or boosts


def pick_capture(controls):
    """The capture gain: 'Capture Volume' itself, else the microphone's ('Mic Capture Volume' on
    most USB microphones), else any other '... Capture Volume'."""
    caps = [c for c in controls if _volume(c) and c.name.endswith("Capture Volume")]
    for want in (lambda c: c.name == "Capture Volume", lambda c: "Mic" in c.name, lambda c: True):
        for c in caps:
            if want(c):
                return c
    return None


# --- Which card -----------------------------------------------------------------------------

class Card:
    def __init__(self, ref, key, name="", bus=""):
        self.ref, self.key, self.name, self.bus = ref, key, name, bus

    def __repr__(self):
        return f"Card({self.ref!r}, {self.key!r})"


def card_from_props(props):
    """The ALSA card under a PipeWire node, from its properties; None if it has none."""
    def get(*keys):
        for k in keys:
            v = props.get(k)
            if v not in (None, ""):
                return str(v)
        return None
    ref = get("alsa.card", "api.alsa.pcm.card", "api.alsa.card")
    if ref is None:
        m = re.search(r"(?:CARD=([\w-]+))|:(\d+)", get("api.alsa.path") or "")
        ref = (m.group(1) or m.group(2)) if m else None
    cid = get("alsa.id")
    if ref is None and cid:
        ref = cid
    if ref is None:
        return None
    ident = get("alsa.components", "alsa.long_card_name", "api.alsa.card.longname", "alsa.card_name",
                "api.alsa.card.name") or ""
    # (the key stays the same when the card's number changes: its short id and what it is made of)
    key = f"{cid or ref}|{re.sub(r' at 0x[0-9a-f]+ irq \d+', '', ident)}"[:120]
    return Card(ref, key, get("alsa.card_name", "api.alsa.card.name") or cid or ref, get("device.bus") or "")


def source_node(source=None, dump_text=None):
    """(the node's properties with its "id", or None; why not). source: a node's name; None: the default
    source. The echo canceller's own source is never it: the real microphone behind it is."""
    if dump_text is None:
        rc, dump_text, err = run(["pw-dump"], timeout=15)
        if rc != 0:
            return None, "pw-dump failed: " + (err.strip()[:120] or f"exit {rc}")
    try:
        objs = json.loads(dump_text or "[]")
    except ValueError:
        return None, "pw-dump gave no JSON"
    objs = objs if isinstance(objs, list) else []
    if not source:
        for o in objs:
            if isinstance(o, dict) and (o.get("props") or {}).get("metadata.name") == "default":
                for m in o.get("metadata") or []:
                    if m.get("key") == "default.audio.source":
                        v = m.get("value")
                        source = v.get("name") if isinstance(v, dict) else v
    nodes = [dict(((o.get("info") or {}).get("props") or {}), id=o.get("id")) for o in objs if isinstance(o, dict)]
    nodes = [p for p in nodes if p.get("media.class") == "Audio/Source"]
    node = next((p for p in nodes if p.get("node.name") == source), None)
    if node is not None and str(node.get("node.name", "")).startswith("osyr-talk"):
        node = None  # (the echo canceller's source: the real microphone is behind it)
    if node is None:
        node = next((p for p in nodes if not str(p.get("node.name", "")).startswith("osyr-talk")), None)
    if node is None:
        return None, "no microphone"
    return node, ""


def source_card(source=None, dump_text=None):
    """(Card or None, why not) behind the source."""
    node, why = source_node(source, dump_text)
    if node is None:
        return None, why
    card = card_from_props(node)
    if card is None:
        return None, f"not a sound card's microphone ({node.get('device.api') or 'no ALSA card'})"
    return card, ""


def acp_managed(node):
    """Does PipeWire's ALSA card profile (ACP) drive this source's hardware gain? Then its volume is the
    card's own boost and capture as one control (the A8 laptop: 'Internal Mic Boost' and 'Capture'
    merged), and setting them with amixer does not stick: WirePlumber puts its volume back."""
    if node.get("device.api") != "alsa":
        return False
    if str(node.get("api.alsa.soft-mixer", "")).lower() in ("true", "1"):
        return False
    return str(node.get("object.path", "")).startswith("alsa:acp:") or "card.profile.device" in node


# --- The mixer of one card -----------------------------------------------------------------

class Mixer:
    def __init__(self, card, controls):
        self.card = card
        self.all = controls
        self.boosts = pick_boosts(controls)
        self.capture = pick_capture(controls)

    def parts(self):
        return self.boosts + ([self.capture] if self.capture else [])

    def has_db(self):
        return all(c.has_db() for c in self.parts())

    def gain_db(self, values=None):
        values = values or {}
        if not self.has_db():
            return None
        return sum(c.db(values.get(c.name, c.value)) for c in self.parts())

    def max_db(self):
        return sum(c.db(c.max) for c in self.parts()) if self.has_db() else None

    def floor_db(self):
        """The least total gain: a microphone that needs a boost is deaf under FLOOR_BOOSTED_DB;
        without one, 'Capture' at 0 dB (or its lowest, when 0 dB is above its range)."""
        if not self.has_db():
            return None
        boost_min = sum(c.db(c.min) for c in self.boosts)
        if self.boosts:
            return max(FLOOR_BOOSTED_DB, boost_min + (self.capture.db(self.capture.min) if self.capture else 0))
        c = self.capture
        return min(max(0.0, c.db(c.min)), c.db(c.max))

    def capture_floor(self):
        """The lowest step of 'Capture' when its dB are not known: half its range."""
        c = self.capture
        return c.min + (c.max - c.min) // 2

    def step_down(self):
        """The next step down: (control, new value), or None at the floor."""
        floor = self.floor_db()
        for b in self.boosts:
            if b.value > b.min:
                new = b.value - 1
                if floor is None or self.gain_db({b.name: new}) >= floor - 0.01:
                    return b, new
        c = self.capture
        if not c:
            return None
        if c.has_db() and floor is not None:
            per = c.db(c.min + 1) - c.db(c.min)
            units = max(1, round(CAPTURE_STEP_DB / per)) if per > 0 else 1
            new = c.value - units
            while new < c.value and (new < c.min or self.gain_db({c.name: new}) < floor - 0.01):
                new += 1
            return (c, new) if new < c.value else None
        units = max(1, round((c.max - c.min) * 0.05))
        new = max(self.capture_floor(), c.value - units)
        return (c, new) if new < c.value else None

    def for_percent(self, pct):
        """{control name: value} for a level of 0-100 %: 100 is the card's maximum, 0 is SPAN_DB under it
        (never under the floor). The boost stays as low as the capture allows (less noise from it)."""
        pct = max(0, min(100, pct))
        out = {}
        if not self.has_db():
            for b in self.boosts:
                out[b.name] = b.min + round((b.max - b.min) * pct / 100)
            if self.capture:
                lo = self.capture_floor()
                out[self.capture.name] = lo + round((self.capture.max - lo) * pct / 100)
            return out
        top, floor = self.max_db(), self.floor_db()
        target = max(top - SPAN_DB, floor) + pct / 100 * (top - max(top - SPAN_DB, floor))
        cap = self.capture
        cap_max = cap.db(cap.max) if cap else 0.0
        rest = target
        for b in self.boosts:
            others = sum(o.db(o.max) for o in self.boosts if o is not b and o.name not in out)
            v = b.min
            while v < b.max and b.db(v) + others + cap_max < rest - 0.01:
                v += 1
            out[b.name] = v
            rest -= b.db(v)
        if cap:
            v = min(range(cap.min, cap.max + 1), key=lambda s: (abs(cap.db(s) - rest), -s))
            out[cap.name] = v
        return out

    def percent(self):
        """Where it is now, as for_percent() counts (None without dB)."""
        if not self.has_db():
            return None
        top, floor = self.max_db(), self.floor_db()
        low = max(top - SPAN_DB, floor)
        if top <= low:
            return 100
        return max(0, min(100, round(100 * (self.gain_db() - low) / (top - low))))

    def set(self, control, value):
        """(ok, error). Every channel to the same step."""
        vals = ",".join([str(value)] * max(1, control.count))
        rc, _, err = run([AMIXER, "-c", str(self.card.ref), "-q", "cset", f"numid={control.numid}", vals])
        if rc != 0:
            return False, (err.strip() or f"amixer exit {rc}")[:160]
        control.values = [value] * max(1, control.count)
        return True, ""

    def describe(self):
        parts = []
        for c in self.parts():
            d = c.db(c.value)
            parts.append(f"{c.name.replace(' Volume', '')} {c.value}/{c.max}" + (f" ({d:+.0f} dB)" if d is not None else ""))
        return ", ".join(parts)

    def snapshot(self):
        return {c.name: c.value for c in self.parts()}

    # (the interface Watch, apply() and audio.py use, the same for PwLevel)
    kind = "amixer"

    @property
    def key(self):
        return self.card.key

    @property
    def label(self):
        return self.card.name

    def next_step(self, clipped_pct=0.0):
        mv = self.step_down()
        return None if mv is None else (mv[0].name, mv[0].value, mv[1])

    def step_up(self):
        """One step up, the opposite order of step_down (Capture by 3 dB, then the boost): (name, old, new) or None."""
        c = self.capture
        if c and c.value < c.max:
            per = (c.db(c.min + 1) - c.db(c.min)) if c.has_db() else 0
            units = max(1, round(CAPTURE_STEP_DB / per)) if per > 0 else max(1, round((c.max - c.min) * 0.05))
            return c.name, c.value, min(c.max, c.value + units)
        for b in self.boosts:
            if b.value < b.max:
                return b.name, b.value, b.value + 1
        return None

    def set_value(self, name, value):
        c = next((c for c in self.parts() if c.name == name), None)
        if c is None or not isinstance(value, int) or isinstance(value, bool):
            return False, "no such control"
        value = max(c.min, min(c.max, value))
        if value == c.value and all(v == value for v in c.values):
            return True, ""
        return self.set(c, value)

    def controls(self):
        return {c.name: {"value": c.value, "max": c.max} for c in self.parts()}

    def hardware(self):
        return self.describe()


def read_mixer(card):
    """(Mixer or None, why not) of a card."""
    rc, out, err = run([AMIXER, "-c", str(card.ref), "contents"])
    if rc != 0:
        return None, "amixer failed: " + (err.strip()[:120] or f"exit {rc}")
    m = Mixer(card, parse_contents(out))
    if not m.capture and not m.boosts:
        return None, "the card has no microphone gain control (" + (card.bus or "?") + ")"
    return m, ""


def open_mixer(source=None, dump_text=None):
    """(Mixer or None, why not) for the card behind the source (amixer only)."""
    card, why = source_card(source, dump_text)
    if card is None:
        return None, why
    return read_mixer(card)


# --- Through PipeWire: the source's volume, which ACP turns into the card's gain ---------------

VOL = "source volume"
PW_STEP_DB = 3.0      # one step down; PW_BIG_STEP_DB when it clips a lot
PW_BIG_STEP_DB = 6.0
PW_BIG_CLIP = 10.0    # % clipped from which the big step is taken
PW_FLOOR_DB = -36.0   # under the card's maximum: the usual floor (and 'osyr audio mic level 0'). On the A8 laptop
                      # (maximum +66 dB) 0.30 (-31 dB) was right (peak 0 dB, 0.03 % clipped) and 0.20 (-42 dB) far
                      # too quiet (8 Dec 2026)...
PW_CLIP_FLOOR_DB = -48.0  # ...but on 10 Dec, at 0.25 (Capture 62/63, +29 dB, no boost) every recording still clipped
                      # 10-27 %: while it clips at the usual floor it goes on down to the card's own floor (the floor
                      # of the amixer path, Mixer.floor_db(), as dB under its maximum) or, when the card cannot be
                      # read, this. Never under PW_CLIP_FLOOR_MIN_DB. A level too low comes back up (Watch.heard).
PW_CLIP_FLOOR_MIN_DB = -60.0


def vol_db(v):
    """wpctl's volume (cubic) as dB under the maximum: 0.25 is -36 dB (its linear volume is 0.25 ** 3)."""
    return 60 * math.log10(v) if v > 0 else -100.0


def db_vol(db):
    return round(10 ** (db / 60), 3)


class PwLevel:
    """The source's volume through wpctl (the node's id). mixer: the card's Mixer, read only to say what
    the hardware ended at (None when amixer cannot read it)."""
    kind = "pipewire"

    def __init__(self, node, volume, mixer=None):
        self.node, self.id, self.volume, self.mixer = node, node.get("id"), volume, mixer
        self.key = "node:" + str(node.get("node.name"))
        self.label = node.get("node.description") or node.get("node.nick") or node.get("node.name") or "?"

    def gain_db(self, values=None):
        return vol_db((values or {}).get(VOL, self.volume))

    def max_db(self):
        return 0.0

    def floor_db(self):
        return PW_FLOOR_DB

    def clip_floor_db(self):
        """How low it may go while it still clips: the card's own floor when its dB are known (the A8 laptop: 10 dB
        of a maximum of 66, so -56), else PW_CLIP_FLOOR_DB."""
        m = self.mixer
        top, floor = (m.max_db(), m.floor_db()) if m is not None else (None, None)
        f = floor - top if top is not None and floor is not None else PW_CLIP_FLOOR_DB
        return max(PW_CLIP_FLOOR_MIN_DB, min(PW_FLOOR_DB, f))

    def hw_db(self):
        """The card's own gain now (dB), as amixer reads it; None when it cannot."""
        return self.mixer.gain_db() if self.mixer is not None else None

    def refresh(self):
        """Reads the volume again (ACP changes it when the card's mixer is changed under it)."""
        now = read_volume(self.id)
        self.volume = now if now is not None else self.volume

    def has_db(self):
        return True

    def percent(self):
        return max(0, min(100, round(100 * (1 - self.gain_db() / PW_FLOOR_DB))))

    def for_percent(self, pct):
        pct = max(0, min(100, pct))
        return {VOL: db_vol(PW_FLOOR_DB * (1 - pct / 100))}

    def next_step(self, clipped_pct=0.0):
        """One step down. Under the usual floor only while it clips (clipped_pct over CLIP_HIGH)."""
        step = PW_BIG_STEP_DB if clipped_pct > PW_BIG_CLIP else PW_STEP_DB
        floor = self.clip_floor_db() if clipped_pct > CLIP_HIGH else PW_FLOOR_DB
        db = max(floor, self.gain_db() - step)
        new = db_vol(db)
        if new >= self.volume - 0.001:
            return None
        return VOL, round(self.volume, 3), new

    def step_up(self):
        if self.volume >= 0.999:
            return None
        return VOL, round(self.volume, 3), db_vol(min(0.0, self.gain_db() + PW_STEP_DB))

    def set_value(self, name, value):
        if name != VOL or not isinstance(value, (int, float)) or isinstance(value, bool):
            return False, "no such control"
        value = max(db_vol(self.clip_floor_db()), min(1.0, float(value)))
        if abs(value - self.volume) < 0.0005:
            return True, ""
        rc, _, err = run(["wpctl", "set-volume", str(self.id), f"{value:.3f}"])
        if rc != 0:
            return False, (err.strip() or f"wpctl exit {rc}")[:160]
        now = read_volume(self.id)
        # (wpctl shows two decimals: 0.116 reads 0.12, and the same step would be taken again and again)
        self.volume = value if now is None or abs(now - value) < 0.006 else now
        if self.mixer is not None:  # (what ACP made of it, for the trace)
            m, _ = read_mixer(self.mixer.card)
            self.mixer = m or self.mixer
        return True, ""

    def snapshot(self):
        return {VOL: round(self.volume, 3)}

    def controls(self):
        return {VOL: {"value": round(self.volume, 3), "max": 1.0}}

    def hardware(self):
        return self.mixer.describe() if self.mixer is not None else ""

    def describe(self):
        hw = self.hardware()
        return (f"{round(self.volume * 100)}% ({self.gain_db():+.0f} dB from the maximum)"
                + (f": {hw}" if hw else ""))


def read_volume(target):
    rc, out, _ = run(["wpctl", "get-volume", str(target)])
    m = re.search(r"Volume:\s*([\d.]+)", out or "") if rc == 0 else None
    return float(m.group(1)) if m else None


def open_level(source=None, dump_text=None):
    """(the level of the microphone behind the source, or None; why not). Through PipeWire when its card
    profile drives the hardware (most laptops), else the card's mixer itself (amixer)."""
    node, why = source_node(source, dump_text)
    if node is None:
        return None, why
    card = card_from_props(node)
    if acp_managed(node) and node.get("id") is not None:
        vol = read_volume(node["id"])
        if vol is not None:
            mixer = read_mixer(card)[0] if card else None
            return PwLevel(node, vol, mixer), ""
    if card is None:
        return None, f"not a sound card's microphone ({node.get('device.api') or 'no ALSA card'})"
    return read_mixer(card)


# --- What is kept -----------------------------------------------------------------------------

def state_path():
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"),
                        "osyr", "mic-level.json")


def load_state():
    try:
        with open(state_path()) as f:
            s = json.load(f)
        return s if isinstance(s, dict) and isinstance(s.get("cards"), dict) else {"cards": {}}
    except (OSError, ValueError):
        return {"cards": {}}


def save_card(mixer, mode, why):
    s = load_state()
    s["cards"][mixer.key] = {"mode": mode, "controls": mixer.snapshot(), "why": why,
                                  "when": int(time.time())}
    path = state_path()
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path + ".tmp", "w") as f:
            json.dump(s, f, indent=1)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def saved(mixer):
    e = load_state()["cards"].get(mixer.key)
    return e if isinstance(e, dict) else None


def forget(mixer):
    s = load_state()
    if s["cards"].pop(mixer.key, None) is not None:
        try:
            with open(state_path() + ".tmp", "w") as f:
                json.dump(s, f, indent=1)
            os.replace(state_path() + ".tmp", state_path())
        except OSError:
            pass


def apply(level, values):
    """Sets {name: value}; [(name, old, new)] changed, and the first error."""
    changed, error = [], ""
    for name, new in values.items():
        old = level.snapshot().get(name)
        if old is None:
            continue
        ok, err = level.set_value(name, new)
        now = level.snapshot().get(name)
        if ok and now != old:
            changed.append((name, old, now))
        elif not ok and not error:
            error = err
    return changed, error


def restore(source=None, tracer=None, mixer=None):
    """Puts back the level the person chose (osyr audio mic level) for the microphone behind the source (session
    start, conversation mode). [(name, old, new)] it changed. Only a chosen one: a level OSYR lowered by itself
    is left to WirePlumber, which keeps the source's volume, so that a volume the person set later (the volume
    keys, osyr audio volume --mic) is never undone."""
    if mixer is None:
        mixer, why = open_level(source)
        if mixer is None:
            return []
    entry = saved(mixer)
    if not entry or entry.get("mode") != "manual" or not isinstance(entry.get("controls"), dict):
        return []
    changed, error = apply(mixer, entry["controls"])
    if tracer and (changed or error):
        tracer(step="mic-level", what="restore", ok=not error, changed=[f"{n} {o}->{v}" for n, o, v in changed],
               **({"error": error} if error else {}))
    return changed


# --- Measuring -------------------------------------------------------------------------------

def frame_stats(frame):
    """(dBFS, clipped) of 20 ms of 16-bit samples (bytes)."""
    a = array.array("h", bytes(frame[:len(frame) // 2 * 2]))
    if not a:
        return -100.0, False
    energy = sum(x * x for x in a) / len(a)
    db = 10 * math.log10(energy / (32768.0 * 32768.0)) if energy > 0 else -100.0
    return db, max(max(a), -min(a)) >= CLIP


def analyze(pcm):
    """Peak, floor (the quietest tenth), speech (the loudest tenth) in dBFS and clipped_pct of a
    recording (16 kHz mono 16-bit)."""
    levels, clipped = [], 0
    for i in range(0, len(pcm) - FRAME * 2 + 1, FRAME * 2):
        db, clip = frame_stats(pcm[i:i + FRAME * 2])
        levels.append(db)
        clipped += clip
    if not levels:
        return {"seconds": 0.0, "peak_db": -100.0, "floor_db": -100.0, "speech_db": -100.0, "clipped_pct": 0.0}
    s = sorted(levels)
    return {"seconds": round(len(levels) * FRAME / 16000, 1), "peak_db": round(s[-1], 1),
            "floor_db": round(s[len(s) // 10], 1), "speech_db": round(s[-max(1, len(s) // 10)], 1),
            "clipped_pct": round(100.0 * clipped / len(levels), 1)}


def windows_clipped(pcm):
    """The clipped % of each 2 s window that holds speech."""
    out = []
    step = WINDOW * FRAME * 2
    for i in range(0, len(pcm) - step + 1, step):
        a = analyze(pcm[i:i + step])
        if a["peak_db"] >= VOICE_DB:
            out.append(a["clipped_pct"])
    return out


def advice(a, mixer=None):
    """(word, sentence) about a measure: clipping, ok, quiet, silent."""
    if a["peak_db"] <= -80:
        return "silent", ("No sound at all: the microphone is muted (osyr audio mic unmute) or another "
                          "input is in use (osyr audio status).")
    if a["clipped_pct"] > CLIP_HIGH or (a["clipped_pct"] > CLIP_OK and a["peak_db"] > -1):
        return "clipping", ("Too loud: the sound is clipped and speech recognition will fail. "
                            "Lower it: osyr audio mic level low (or medium).")
    if a["speech_db"] < -40 or a["peak_db"] < -30:
        return "quiet", ("Very quiet: speak closer, or raise it: osyr audio mic level high. "
                         "(If you did not speak, run it again while speaking.)")
    if a["peak_db"] > -6:
        return "loud", "A little loud, but not clipped: fine. If it is not understood well: osyr audio mic level medium."
    return "good", "Good: loud enough and not clipped."


# --- Conversation mode: lowering while it clips ----------------------------------------------

class Watch:
    """Fed every frame of conversation mode. tracer(**fields): its records; tell(line): the person.
    opener(source) -> (Mixer or None, why): the card (replaced in tests)."""

    def __init__(self, source=None, tracer=None, tell=None, opener=None):
        self.source = source
        self.tracer = tracer or (lambda **kw: None)
        self.tell = tell or (lambda line: None)
        self.opener = opener or open_level
        self.mixer = None
        self.off = None          # why it gave up (no card, manual level, the floor, amixer failed)
        self.steps = 0           # steps it lowered
        self.told = False
        self.skip = 0
        self.after = None        # the clipped % before the last step, until the next window measures it
        self.settled = False
        self.ceiling = None      # the gain (dB) at which it clipped: never raised back to it
        self.quiet = 0           # utterances in a row whose loudest moment was under QUIET_DB
        self.rejects = 0         # utterances in a row let go as noise with a hot floor (rejected())
        self.start_stage = 0
        self.rejected_steps = 0
        self.raised = 0
        self._reset()

    def _reset(self):
        self.n = self.clipped = 0
        self.peak = -100.0

    def feed(self, frame, speaking=False):
        if self.off:
            return
        if speaking:  # (the assistant's own voice is not the person's microphone level)
            self._reset()
            return
        if self.skip:
            self.skip -= 1
            return
        db, clip = frame_stats(frame)
        self.n += 1
        self.clipped += clip
        self.peak = max(self.peak, db)
        if self.n < WINDOW:
            return
        pct, peak = round(100.0 * self.clipped / self.n, 1), round(self.peak, 1)
        self._reset()
        if peak < VOICE_DB:
            return  # nobody spoke: nothing to judge
        if self.after is not None:
            self.tracer(step="mic-level", what="after", clipped_pct_before=self.after, clipped_pct=pct, peak_db=peak)
            self.after = None
        if pct > CLIP_HIGH:
            self.lower(pct, peak)
        elif pct < CLIP_OK and self.steps and not self.settled:
            self.settled = True
            self.tracer(step="mic-level", what="settled", clipped_pct=pct, peak_db=peak, steps=self.steps,
                        level=self.mixer.describe() if self.mixer else "")

    def lower(self, pct, peak, reason="clipping"):
        """One step down (True), or why not (False; then it stops watching: the warning stays). reason: what asked."""
        if self.mixer is None:
            self.mixer, why = self.opener(self.source)
            if self.mixer is None:
                self.give_up(why, pct)
                return False
        entry = saved(self.mixer)   # (every time: start_check() and rejected() may have opened it already)
        if entry and entry.get("mode") == "manual":
            self.give_up("the person chose the level (osyr audio mic level)", pct)
            return False
        gain = self.mixer.gain_db()
        if gain is not None and (reason == "clipping" or pct > CLIP_HIGH):   # (only where it clipped)
            self.ceiling = gain if self.ceiling is None else min(self.ceiling, gain)
        move = self.mixer.next_step(pct)
        if move is None:
            self.give_up("at the floor", pct)
            return False
        name, old, new = move
        hw_before = self.mixer.hw_db() if self.mixer.kind == "pipewire" else None
        ok, err = self.mixer.set_value(name, new)
        if not ok:
            self.give_up(f"{self.mixer.kind}: {err}", pct, control=name)
            return False
        self.steps += 1
        self.skip = SETTLE_FRAMES
        self.after = pct
        gain = self.mixer.gain_db()
        extra = {"gain_db": round(gain, 1)} if gain is not None else {}
        if self.mixer.kind == "pipewire" and gain is not None and gain < PW_FLOOR_DB - 0.01:
            extra["under_floor"] = True  # (it still clipped at the usual floor)
        self.tracer(step="mic-level", what="lowered", by=self.mixer.kind, control=name, old=old, new=new,
                    clipped_pct=pct, peak_db=peak, hardware=self.mixer.hardware(), reason=reason, **extra)
        if hw_before is not None:
            hw_after = self.mixer.hw_db()
            if hw_after is not None and hw_after > hw_before - 0.01:
                self.card_step(pct, peak, hw_before)
        save_card(self.mixer, "auto", "clipping")
        if not self.told:
            self.told = True
            self.tell("lowered")
        return True

    def capture_at_max(self):
        """Is an ALSA card's capture control at its maximum (the level a card has after every boot)? Only a card whose
        mixer is read: a Bluetooth headset, a USB microphone behind no control or a source with no card is never "at
        its maximum" (its volume says nothing about a hot converter)."""
        if self.mixer is None:
            self.mixer, _why = self.opener(self.source)
        m = self.mixer
        if m is None:
            return False
        card = getattr(m, "mixer", None) if m.kind == "pipewire" else m
        if card is None or str(getattr(getattr(card, "card", None), "bus", "")) == "bluetooth":
            return False
        cap = getattr(card, "capture", None)
        return cap is not None and cap.value >= cap.max

    def rejected(self, floor_db=None, clipped_pct=0.0, peak_db=None):
        """talk let an utterance go as noise (no voice, sparse voice, too many words, no words), measured at floor_db
        (the room's, over the quietest frames), clipped_pct of its frames clipped. REJECTED_IN_A_ROW of them in a row,
        with a hot floor (HOT_FLOOR_DB) or clipping, lower the level one step (heard() resets the count: it is for
        utterances that were kept). Never a level the person chose. True when it lowered."""
        hot = (floor_db is not None and floor_db > HOT_FLOOR_DB) or clipped_pct > CLIP_HIGH
        self.rejects = self.rejects + 1 if hot else 0
        if self.rejects < REJECTED_IN_A_ROW or self.off or self.rejected_steps >= REJECTED_MAX:
            return False
        self.rejects = 0
        why = f"floor {floor_db:.0f} dB" if floor_db is not None else "clipped"
        done = self.lower(clipped_pct, peak_db if peak_db is not None else -100.0, reason="rejected: " + why)
        if done:
            self.rejected_steps += 1
            self.after = None
            self.settled = False
        return done

    def start_check(self, floor_db, clipped_pct=0.0, peak_db=None):
        """In the first seconds of a session, twice at most (talk.py calls it at 3 s and, if it took a step, 1.5 s later,
        with the floor measured again, only while the assistant is silent): the ALSA card's capture at its maximum (a card
        after a boot, nothing remembered) and a floor over HOT_FLOOR_DB: one step each time (START_STEPS in all), stopping
        when the floor is at or under it. Not for a level the person chose, a Bluetooth headset or a source with no card.
        It sets no ceiling (nothing clipped): a person heard too quietly later may raise the level back. Returns the
        steps taken by this call."""
        if self.start_stage >= START_STEPS or self.off or floor_db is None:
            return 0
        if floor_db <= HOT_FLOOR_DB:
            self.start_stage = START_STEPS
            return 0
        if self.start_stage == 0 and not self.capture_at_max():
            self.start_stage = START_STEPS
            self.tracer(step="mic-level", what="start", ok=True, taken=0, floor_db=round(floor_db, 1),
                        why="not an ALSA card whose capture is at its maximum")
            return 0
        self.start_stage += 1
        n = int(self.lower(clipped_pct, peak_db if peak_db is not None else -100.0, reason="start: hot floor"))
        self.after = None
        self.skip = SETTLE_FRAMES
        self.tracer(step="mic-level", what="start", ok=True, taken=n, step_no=self.start_stage, floor_db=round(floor_db, 1),
                    level=self.mixer.describe() if self.mixer else "")
        return n

    def card_step(self, pct, peak, hw_db):
        """The source's volume went down but the card's own gain did not (PipeWire made it up in software, after
        the converter: the sound is still clipped there, only scaled down, and the clipped % measured afterwards
        would lie). One step of the card's mixer itself, through amixer: the capture control it has, whatever its
        name (Mixer: 'Capture', 'Mic Capture', a boost), never under the card's floor."""
        card = self.mixer.mixer
        move = card.next_step(pct)
        if move is None:
            self.tracer(step="mic-level", what="cannot", ok=False, why="the card's gain did not follow, at its floor",
                        clipped_pct=pct, hardware=card.hardware())
            return
        name, old, new = move
        ok, err = card.set_value(name, new)
        if not ok:
            self.tracer(step="mic-level", what="cannot", ok=False, why=f"amixer: {err}"[:160], control=name,
                        clipped_pct=pct)
            return
        self.mixer.refresh()
        self.tracer(step="mic-level", what="lowered", by="amixer", why="the card's gain did not follow",
                    control=name, old=old, new=new, clipped_pct=pct, peak_db=peak, hardware=card.hardware(),
                    hardware_db_before=round(hw_db, 1))

    def heard(self, peak_db):
        """An utterance was heard, its loudest moment at peak_db. QUIET_IN_A_ROW of them under QUIET_DB raise the
        level one step (never back to where it clipped, never a level the person chose): before, the level only
        ever went down, and a microphone set too low (0.20 on the A8 laptop: speech at -20 to -60 dB) stayed so."""
        self.rejects = 0         # (a kept utterance: the room is not what made the others noise)
        self.quiet = self.quiet + 1 if peak_db < QUIET_DB else 0
        if self.quiet < QUIET_IN_A_ROW:
            return
        self.quiet = 0
        if self.mixer is None:
            self.mixer, why = self.opener(self.source)
            if self.mixer is None:
                self.tracer(step="mic-level", what="cannot", ok=False, why=why[:160], peak_db=round(peak_db, 1))
                return
        entry = saved(self.mixer)
        if entry and entry.get("mode") == "manual":
            return
        move = self.mixer.step_up()
        gain = self.mixer.gain_db()
        if move is None or gain is None:
            return
        name, old, new = move
        after = self.mixer.gain_db({name: new})
        if self.ceiling is not None and after is not None and after >= self.ceiling - 0.01:
            self.tracer(step="mic-level", what="not-raised", why="it clipped there", peak_db=round(peak_db, 1))
            return
        ok, err = self.mixer.set_value(name, new)
        if not ok:
            self.tracer(step="mic-level", what="cannot", ok=False, why=f"{self.mixer.kind}: {err}"[:160])
            return
        self.raised += 1
        new = self.mixer.snapshot().get(name, new)  # (what it is now: a volume under the floor comes up to it)
        self.off = None if self.off == "at the floor" else self.off
        self.tracer(step="mic-level", what="raised", by=self.mixer.kind, control=name, old=old, new=new,
                    peak_db=round(peak_db, 1), hardware=self.mixer.hardware())
        save_card(self.mixer, "auto", "quiet")

    def give_up(self, why, pct, **kw):
        self.off = why
        self.tracer(step="mic-level", what="cannot", ok=False, why=why[:160], clipped_pct=pct, steps=self.steps, **kw)

    @property
    def lowered(self):
        return self.steps > 0


def tools_tracer(**kw):
    """tracer(**fields) to tools.log ('mic level' lines) for those with no chat log of their own (push to talk)."""
    try:
        from . import trace
        what = kw.pop("what", "step")
        kw.pop("step", None)
        detail = " ".join(f"{k}={v}" for k, v in kw.items() if v not in (None, ""))
        trace.record("mic level", what, None if kw.get("ok", True) else "MIC_LEVEL_NOT_CHANGED", None, detail)
    except Exception:  # noqa: BLE001 (a trace never costs the tool its work)
        pass


def review_wav(path, tracer=None, opener=None):
    """After a recording (push to talk, /voice): one step down if a 2 s stretch of it clipped.
    'lowered' (tell the person), or None."""
    try:
        with wave.open(path, "rb") as w:
            if w.getsampwidth() != 2 or w.getnchannels() != 1:
                return None
            pcm = w.readframes(w.getnframes())
    except (OSError, EOFError, wave.Error):
        return None
    clipped = windows_clipped(pcm)
    worst = max(clipped) if clipped else 0.0
    if worst <= CLIP_HIGH:
        return None
    watch = Watch(tracer=tracer, opener=opener)
    watch.lower(worst, 0.0)
    return "lowered" if watch.lowered else None
