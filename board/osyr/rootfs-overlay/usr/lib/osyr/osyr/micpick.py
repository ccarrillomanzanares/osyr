"""Which microphone OSYR's own listening records from: THE one place that decides it, for conversation mode (talk.py),
push to talk, dictation and the floating prompt (voice.start), the microphone check (osyr audio mic check) and meeting
recordings (meeting.py). Calls (osyr call) and screen recordings with --mic are not "listening": they keep their own.

The rule (the owner's decision of 22 Dec 2026, after a real failure: conversation mode listened with the laptop's
microphone while the person muted the headset with its button, believing it could not hear them):

  a. a microphone the person chose (`osyr audio mic use headset|computer|<number>`, kept in voice.json as "mic") is
     used, and nothing else: if it is not there, listening does not start and says so (MIC_MISSING);
  b. else a connected Bluetooth headset with a microphone;
  c. else the default microphone (or, when the default is not a microphone, the first real one).

The node is pinned for the whole listening session: pw-record gets `--target <node>` with `node.dont-reconnect`, so
the stream never moves to another microphone by itself (without it WirePlumber moves a stream whose device went away
to the default one: the laptop's microphone, silently). When the device goes away, the stream ends and the listening
stops, saying which microphone was lost (talk.Talk.mic_lost; meeting.py's reason "mic_lost").

A headset's microphone: WirePlumber 0.5 (bluetooth.autoswitch-to-headset-profile, on by default) keeps a source
`bluez_input.<address>` (bluez5.loopback = true) for every headset that has a microphone, also in the music profile
(A2DP). Recording from it makes WirePlumber switch the headset to its hands-free profile (HFP/HSP: microphone, lower
sound quality) while the stream is linked, and back to the music profile 2 s after it ends
(scripts/device/autoswitch-bluetooth-profile.lua). So OSYR records from that node, never from the profile's own node
(`bluez_input.<address>.<n>`, which exists only in the hands-free profile), and does not set profiles itself.
On 21 Dec 2026 that switch failed once on a real laptop ("Failure in Bluetooth audio transport") and the link was
lost: v0.71.0 then never picked a headset's microphone by itself. Now a loss is said, never hidden (above).

Logs: codes and kinds only (`audio mic` in tools.log: MIC_HEADSET, MIC_CHOSEN, MIC_DEFAULT, MIC_UNREADABLE (pw-dump failed: nothing recorded), MIC_MISSING,
NO_MIC); a headset's node name holds its address: `public()` masks it for every log.
"""
import json
import os
import re
import subprocess
import time

from . import trace

_told = set()
WHY_WORDS = {"chosen": "chosen by you", "headset": "a headset is connected", "default": "the default microphone"}
USES = ("auto", "headset", "computer")


class MicMissing(OSError):
    """The microphone the person chose is not there (or there is none at all): listening does not start."""

    def __init__(self, line, code="MIC_MISSING"):
        super().__init__(line)
        self.strerror = line
        self.code = code


def is_bluetooth(node_name):
    return (node_name or "").startswith(("bluez_input.", "bluez_source."))


def is_profile_node(node_name):
    """A headset profile's own source (bluez_input.<address>.<n>), not the steady one WirePlumber keeps."""
    return is_bluetooth(node_name) and bool(re.search(r"\.\d+$", node_name or ""))


def address_of(node_name):
    """The headset part of a Bluetooth node name, comparable between its nodes (colons and underscores alike)."""
    if not is_bluetooth(node_name):
        return None
    rest = node_name.split(".", 1)[1] if "." in node_name else ""
    rest = re.sub(r"\.\d+$", "", rest)
    return rest.replace(":", "_").upper() or None


def public(node_name):
    """A node name fit for a log: a headset's address is never written."""
    if is_bluetooth(node_name):
        return node_name.split(".", 1)[0] + ".<headset>"
    return node_name


def _run(argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def default_name(inspect_text):
    m = re.search(r'^[\s*]*node\.name = "(.*)"\s*$', inspect_text or "", re.M)
    return m.group(1) if m else None


def _objects(dump_text):
    try:
        objs = json.loads(dump_text or "[]")
    except ValueError:
        return None
    return objs if isinstance(objs, list) else None


def default_of(dump_text):
    """The default source's node name, from pw-dump's "default" metadata (None if not there)."""
    for o in _objects(dump_text) or []:
        if isinstance(o, dict) and o.get("type") == "PipeWire:Interface:Metadata" \
                and (o.get("props") or {}).get("metadata.name") == "default":
            for m in o.get("metadata") or []:
                if isinstance(m, dict) and m.get("key") == "default.audio.source":
                    v = m.get("value")
                    return v.get("name") if isinstance(v, dict) else v
    return None


def sources(dump_text):
    """The real microphones in pw-dump's JSON: [{"name", "desc", "bluetooth"}], in its order. Not OSYR's own echo
    cancelled sources, not a headset's profile node when its steady node is there (the same microphone twice)."""
    out = []
    for o in _objects(dump_text) or []:
        props = ((o.get("info") or {}).get("props") or {}) if isinstance(o, dict) else {}
        name = props.get("node.name") or ""
        if props.get("media.class") != "Audio/Source" or not name or name.startswith(("osyr-talk", "osyr-call")):
            continue
        bt = is_bluetooth(name)
        out.append({"name": name, "desc": props.get("node.description") or props.get("node.nick") or name,
                    "bluetooth": bt, "headset": bt and is_headset_node(props), "id": o.get("id")})
    steady = {address_of(s["name"]) for s in out if s["bluetooth"] and not is_profile_node(s["name"])}
    return [s for s in out if not (is_profile_node(s["name"]) and address_of(s["name"]) in steady)]


HEADSET_FORMS = ("headset", "hands-free", "handsfree", "headphone")


def is_headset_node(props):
    """A headset's microphone, for rule b: WirePlumber's steady source (bluez5.loopback, made only for a device with a
    headset profile), or a hands-free profile's own node of a device whose form factor is a headset. Never a phone or
    a player sending its sound here (A2DP source, audio gateway): those are Bluetooth sources too."""
    if str(props.get("bluez5.loopback", "")).lower() == "true":
        return True
    profile = str(props.get("api.bluez5.profile") or "")
    form = str(props.get("device.form-factor") or props.get("device.form_factor") or "").lower()
    return profile.startswith(("headset-head-unit", "bap-duplex", "hfp-hf", "hsp-hs")) and form in HEADSET_FORMS


def choice():
    """The person's choice in voice.json: {"use": "headset"|"computer"|"node", "node", "name"} or None (auto)."""
    from . import voice  # (voice imports this module)
    c = voice.prefs().get("mic")
    if not isinstance(c, dict) or c.get("use") not in ("headset", "computer", "node"):
        return None
    if c["use"] == "node" and not isinstance(c.get("node"), str):
        return None
    return c


def save_choice(c):
    from . import voice
    forget()
    p = voice.prefs()
    p.pop("mic", None)
    if c:
        p["mic"] = c
    voice.save_prefs(p)


def chosen_words(c):
    if not c:
        return "automatic"
    if c["use"] == "headset":
        return "the headset's microphone"
    if c["use"] == "computer":
        return "the computer's own microphone"
    return c.get("name") or "a microphone"


def decide(srcs, default=None, chosen=None, looked=True):
    """The listening device: {"node", "desc", "why" (chosen, headset, default), "bluetooth", "problem", "code"}.
    looked: PipeWire could be read (if not: MIC_UNREADABLE, nothing is recorded)."""
    def pick(s, why):
        return {"node": s["name"], "desc": s["desc"], "why": why, "bluetooth": s["bluetooth"], "problem": None,
                "code": {"chosen": "MIC_CHOSEN", "headset": "MIC_HEADSET"}.get(why, "MIC_DEFAULT")}
    # (two headsets: the same one every time, by its node name; the answer names it)
    heads = sorted((s for s in srcs if s.get("headset", s["bluetooth"])), key=lambda s: s["name"])
    own = [s for s in srcs if not s["bluetooth"]]
    by_default = next((s for s in own if s["name"] == default), None)
    if chosen:
        if not looked:
            return unreadable(chosen_words(chosen))
        if chosen["use"] == "headset":
            found = heads[0] if heads else None
        elif chosen["use"] == "computer":
            found = by_default or (own[0] if own else None)
        else:
            want = chosen["node"]
            found = next((s for s in srcs if s["name"] == want), None) or next(
                (s for s in heads if address_of(want) and address_of(s["name"]) == address_of(want)), None)
        if found:
            return pick(found, "chosen")
        what = chosen_words(chosen)
        bluetooth = chosen["use"] == "headset" or is_bluetooth(chosen.get("node"))
        return {"node": None, "desc": what, "why": "chosen", "bluetooth": bluetooth, "code": "MIC_MISSING",
                "problem": f"the microphone you chose ({what}) is not connected. "
                           + ("Turn the headset on (osyr bt connect <name>)" if bluetooth else "Connect it")
                           + ", or choose another: osyr audio mic use computer (or auto)"}
    if heads:
        return pick(heads[0], "headset")
    if by_default:
        return pick(by_default, "default")
    if own:
        return pick(own[0], "default")
    if not looked:
        return unreadable("the default microphone")
    return {"node": None, "desc": "none", "why": "default", "bluetooth": False, "problem": "no microphone was found",
            "code": "NO_MIC"}


def unreadable(what):
    """PipeWire could not be read (pw-dump failed or timed out): nothing is recorded, rather than an unpinned default
    or a false "not connected"."""
    return {"node": None, "desc": what, "why": "default", "bluetooth": False, "code": "MIC_UNREADABLE",
            "problem": "the sound system could not be read, so I do not know which microphone to listen with. Try "
                       "again in a moment; if it goes on: osyr audio status"}


def listening(run=None, chosen=False):
    """decide() on what PipeWire has now (one pw-dump). chosen: the choice to use (False: the saved one)."""
    run = run or _run
    dump = run(["pw-dump"])
    c = choice() if chosen is False else chosen
    return decide(sources(dump), default_of(dump), c, looked=bool(_objects(dump)))


def told(code):
    """Logs a choice once per process, by its code only (never an address or a name)."""
    if code not in _told:
        _told.add(code)
        trace.record("audio mic", "fail" if code in ("MIC_MISSING", "NO_MIC", "MIC_UNREADABLE") else "ok", code)


CACHE_S = 30.0      # push to talk's decision is kept this long (a pw-dump before every press cuts the first words)
CHANGED = {}        # target(): {"from": desc, "to": desc} when the microphone is not the one used last time


def _cache_path():
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "osyr", "mic-pick.json")


def forget():
    """The cached decision is dropped: a choice was made (mic use), a headset connected or disconnected (osyr bt)."""
    try:
        with open(_cache_path()) as f:
            last = json.load(f)
        last["t"] = 0
        _write_cache(last)
    except (OSError, ValueError, TypeError):
        pass


def _write_cache(c):
    path = _cache_path()
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path + ".tmp", "w") as f:
            json.dump(c, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def target(run=None, now=None):
    """For push to talk, dictation, the floating prompt and the microphone check: the node to record from.
    Raises MicMissing when the chosen one is not there or PipeWire cannot be read. The decision is kept CACHE_S
    seconds (forget() drops it); when the microphone differs from the one used last time, CHANGED says so."""
    now = time.time() if now is None else now
    CHANGED.clear()
    c = choice()
    try:
        with open(_cache_path()) as f:
            last = json.load(f)
    except (OSError, ValueError):
        last = {}
    last = last if isinstance(last, dict) else {}
    d = last.get("d") if isinstance(last.get("d"), dict) else None
    if not (d and last.get("choice") == c and 0 <= now - float(last.get("t") or 0) < CACHE_S):
        d = listening(run, chosen=c)
        told(d["code"])
        if d["problem"]:
            raise MicMissing("Not listening: " + d["problem"] + ".", d["code"])
        old = last.get("d") if isinstance(last.get("d"), dict) else None
        if old and old.get("node") and old.get("node") != d["node"]:
            CHANGED.update({"from": old.get("desc"), "to": d["desc"]})
        _write_cache({"t": now, "choice": c, "d": d})
    return d["node"]


def record_argv(node):
    """pw-record's arguments that pin it to that node: it ends when the node goes, it never moves to another."""
    return ["--target", node, "-P", "{ node.dont-reconnect = true }"] if node else []


def node_names(run=None):
    """The names of PipeWire's audio sources now (`pw-cli ls Node`, lighter than pw-dump: conversation mode looks
    every few seconds), or None if they could not be read."""
    out = (run or _run)(["pw-cli", "ls", "Node"])
    if not (out or "").strip():
        return None
    names, cls, name = set(), None, None
    for line in out.splitlines() + ["id end"]:
        s = line.strip()
        if s.startswith("id "):
            if name and cls == "Audio/Source":
                names.add(name)
            cls = name = None
            continue
        m = re.match(r'([\w.\-]+) = "(.*)"$', s)
        if m and m.group(1) == "node.name":
            name = m.group(2)
        elif m and m.group(1) == "media.class":
            cls = m.group(2)
    return names


def present(node, names):
    """Is that node among the names (a headset by its address: its steady node or its profile's)? None: unknown."""
    if names is None or not node:
        return None
    if node in names:
        return True
    a = address_of(node)
    return bool(a) and any(address_of(n) == a for n in names)


def new_headset(names, current):
    """A headset microphone that is there now and is not the one in use (by its node name), or None."""
    for n in sorted(names or ()):
        if is_bluetooth(n) and not (current and address_of(n) == address_of(current)):
            return n
    return None


def bt_profile(node, dump_text):
    """The Bluetooth card profile of the headset behind that node (e.g. a2dp-sink, headset-head-unit), or None."""
    objs = _objects(dump_text) or []
    dev = None
    for o in objs:
        props = ((o.get("info") or {}).get("props") or {}) if isinstance(o, dict) else {}
        if props.get("node.name") == node:
            dev = props.get("device.id")
            break
    if dev is None:
        return None
    for o in objs:
        if isinstance(o, dict) and str(o.get("id")) == str(dev) and o.get("type") == "PipeWire:Interface:Device":
            prof = ((o.get("info") or {}).get("params") or {}).get("Profile") or []
            return (prof[0] or {}).get("name") if prof and isinstance(prof[0], dict) else None
    return None


def is_headset_profile(name):
    return bool(name) and ("headset" in name or "duplex" in name or name.startswith(("hfp", "hsp")))
