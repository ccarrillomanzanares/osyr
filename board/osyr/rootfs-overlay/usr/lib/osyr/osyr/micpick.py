"""Which microphone OSYR's own listening records from (talk mode, push to talk, dictation, the microphone check).

Why: when a Bluetooth headset connects, WirePlumber makes its microphone the default source. Recording from it forces
the headset from music quality (A2DP) to the hands-free profile, and on a real laptop (21 Dec 2026) that switch failed
("Failure in Bluetooth audio transport") and the link was lost. So OSYR never picks a Bluetooth microphone by itself:
when the default source is one, it records from the best other source (the built-in or a wired one) with an explicit
`--target`; with no other source it falls back to the Bluetooth one (a computer with only a headset microphone).

THE single place for a person's choice to use the headset's microphone, later: ALLOW_BLUETOOTH_MIC (an option such as
`osyr audio voice mic headset` would set it, kept with the voice preferences in voice.prefs()). Not built yet.
Calls and meetings (meeting.py) do not go through here: they record the default source, or the one the person names.
"""
import json
import re
import subprocess

from . import trace

ALLOW_BLUETOOTH_MIC = False
_told = set()


def is_bluetooth(node_name):
    return (node_name or "").startswith(("bluez_input.", "bluez_source."))


def _run(argv):
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def default_name(inspect_text):
    m = re.search(r'^[\s*]*node\.name = "(.*)"\s*$', inspect_text or "", re.M)
    return m.group(1) if m else None


def other_source(dump_text):
    """The first real source that is not Bluetooth (nor OSYR's own echo-cancelled one), or None."""
    try:
        nodes = json.loads(dump_text or "[]")
    except ValueError:
        return None
    for n in nodes if isinstance(nodes, list) else []:
        props = ((n.get("info") or {}).get("props") or {}) if isinstance(n, dict) else {}
        name = props.get("node.name") or ""
        if props.get("media.class") == "Audio/Source" and name and not name.startswith("osyr-talk") \
                and not is_bluetooth(name):
            return name
    return None


def told(code):
    """Logs a choice once per process, by its code only (never an address or a name)."""
    if code not in _told:
        _told.add(code)
        trace.record("audio mic", "ok", code)


def target(run=None):
    """The node name to record from, or None to leave the default source (the usual case: a single quick
    `wpctl inspect`; the full dump is only read when the default is a Bluetooth microphone)."""
    run = run or _run
    if ALLOW_BLUETOOTH_MIC or not is_bluetooth(default_name(run(["wpctl", "inspect", "@DEFAULT_AUDIO_SOURCE@"]))):
        return None
    other = other_source(run(["pw-dump"]))
    if other:
        told("BT_MIC_SKIPPED")
        return other
    told("BT_MIC_ONLY")
    return None
