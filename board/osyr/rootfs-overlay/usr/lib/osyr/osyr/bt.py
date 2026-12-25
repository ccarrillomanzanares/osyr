"""osyr bt — Bluetooth: headphones, speakers, keyboards and mice.

BlueZ over D-Bus with busctl (JSON), like wifi with iwd. Connecting pairs the
device, marks it as trusted (it reconnects by itself) and connects it. A device is
found by its address or its name (when it is not among BlueZ's devices, or is there but never
paired, connect runs a discovery of its own and keeps it alive until it is done: BlueZ drops
such a device about 30 s after a discovery ends); if more than one fits, nothing is picked (anyone in
radio reach can give their device the same name). A device never paired before is only
paired after a yes to a question that shows its name, address and kind. A device that
also says it is a keyboard is not trusted and only its sound is connected.
An adapter that vanishes after sleep (some Realtek ones) comes back by itself after the resume
(osyr-bt-recover); `osyr bt reset` does the same by hand.
PipeWire picks up headphone sound with nothing else to do. Pairing without an
agent uses BlueZ's "Just Works" mode, the one almost all headphones and
speakers use; keyboards that ask for a PIN are not covered yet.
"""
import argparse
import hashlib
import os
import subprocess
import sys
import time

from . import audio, micpick, yesno
from .net import busctl, run
from .result import Result, fail

BLUEZ = "org.bluez"


# What is read of a device when busctl cannot dump all of it
DEVICE_PROPS = ("Address", "Alias", "Name", "Icon", "UUIDs", "Paired", "Connected", "Trusted", "RSSI")


def objects():
    r = busctl("call", BLUEZ, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
    if r is None:
        return objects_by_parts()
    return r[0] if isinstance(r, list) and r and isinstance(r[0], dict) else {}


def objects_by_parts():
    """busctl cannot write a device's ManufacturerData as JSON (a dictionary with number keys:
    "Failed to dump DBus message to JSON object"), and almost every device seen in a scan has
    it, so one scan made the whole list unreadable. Here each object is read on its own and a
    device that still fails is read property by property. None if BlueZ does not answer."""
    rc, out, _ = run(["busctl", "--system", "tree", BLUEZ, "--list"])
    if rc != 0:
        return None
    objs = {}
    for path in sorted(out.split()):
        if not path.startswith("/org/bluez/hci"):
            continue
        is_dev = "/dev_" in path
        iface = BLUEZ + (".Device1" if is_dev else ".Adapter1")
        props = busctl("call", BLUEZ, path, "org.freedesktop.DBus.Properties", "GetAll", "s", iface)
        if isinstance(props, list) and props and isinstance(props[0], dict):
            props = props[0]
        else:
            props = None
        if props is None and is_dev:
            props = {}
            for name in DEVICE_PROPS:
                v = busctl("get-property", BLUEZ, path, iface, name)
                if v is not None:
                    props[name] = v
        if props is None:
            continue
        objs[path] = {iface: props}
    return objs or None


def adapter(objs):
    for path, ifaces in sorted(objs.items()):
        a = ifaces.get(BLUEZ + ".Adapter1")
        if a:
            return path, a
    return None, None


def devices(objs):
    out = []
    for path, ifaces in sorted(objs.items()):
        d = ifaces.get(BLUEZ + ".Device1")
        if not d:
            continue
        out.append({"path": path, "address": d.get("Address"),
                    "name": d.get("Alias") or d.get("Name") or d.get("Address"),
                    "type": d.get("Icon") or "", "uuids": [str(u).lower() for u in d.get("UUIDs") or []],
                    "paired": bool(d.get("Paired")), "bonded": d.get("Bonded"),
                    "connected": bool(d.get("Connected")), "trusted": bool(d.get("Trusted")),
                    "rssi": d.get("RSSI")})
    return out


def public(d):
    return {k: v for k, v in d.items() if k != "path"}


# The records osyr-bt-recover (root) keeps of an adapter it saw: one for this boot, one for this computer
SEEN_FILES = ("/run/osyr/bt-seen", "/var/lib/osyr/bt-adapter")
LOST_HINT = ("The Bluetooth adapter has disappeared (it happens after sleep on some computers). "
             "Run: osyr bt reset. If that does not bring it back, restart the computer.")


def adapter_was_seen():
    """An adapter that can vanish was seen earlier in this boot, or is recorded for this computer (osyr-bt-recover writes
    the records: a line `dev=PORT ID removable|fixed|unknown 1|0`, the 1 for an adapter that is fixed, on its list or lost
    once here, and the record expires after some boots without it): then a missing adapter has vanished, it is not that
    there never was one. A USB dongle that was taken out is not "disappeared"."""
    files = (os.environ.get("OSYR_BT_SEEN_FILES", "").split(":") if os.environ.get("OSYR_BT_SEEN_FILES") is not None
             and os.geteuid() != 0 else SEEN_FILES)
    for f in files:
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                for line in fh.read(4096).splitlines():
                    w = line.partition("=")[2].split()
                    if line.startswith("dev=") and len(w) == 4 and w[3] == "1":
                        return True
        except OSError:
            pass
    return False


def no_bt(objs):
    # bluetooth.service only starts if /sys/class/bluetooth exists
    if objs is None and os.path.isdir("/sys/class/bluetooth"):
        return fail("BT_NO_SERVICE", "Run: systemctl status bluetooth",
                    text="The Bluetooth service is not running.")
    if adapter_was_seen():
        return fail("BT_ADAPTER_LOST", LOST_HINT, text="The Bluetooth adapter has disappeared.")
    return fail("BT_NO_ADAPTER", "This computer has no Bluetooth (or it is blocked).",
                text="No Bluetooth adapter found.")


def reset(args):
    """osyr bt reset: the recovery of an adapter that vanished (after sleep), by the root helper; the same steps as
    the one that runs after every resume (osyr-bt-recover)."""
    from . import idle
    res = idle.run_helper("bt-reset", timeout=150)   # (the program's own limit as root is 120 s)
    code = res.get("code")
    if res.get("ok") and code == "BT_PRESENT":
        return Result(True, "BT_PRESENT", {"adapter": res.get("adapter")}, text="Bluetooth is there: nothing to reset.")
    if res.get("ok"):
        return Result(True, "OK", {"step": res.get("step")}, text="The Bluetooth adapter is back.")
    if code == "BT_NEVER_SEEN":
        return fail("BT_NO_ADAPTER", "This computer has no Bluetooth (or it is blocked).",
                    text="No Bluetooth adapter found.")
    if code == "BT_BUSY":
        return fail("BT_BUSY", "A recovery is already running (after the resume). Wait a minute, then run: osyr bt status",
                    text="The Bluetooth recovery is already running.")
    if code == "BT_UNPLUGGED":
        return fail("BT_NO_ADAPTER", "If it is a USB adapter, plug it in again.",
                    text="No Bluetooth adapter found (the one seen before was a USB one that is not plugged in).")
    if code in (None, "ADMIN_FAILED", "NOT_ALLOWED"):
        return fail("ADMIN_FAILED", "The reset could not run. Restart the computer.", text="The reset could not run.")
    return fail("BT_RESET_FAILED", "The adapter did not come back. Restart the computer.",
                {"steps": res.get("steps") or []}, text="The Bluetooth adapter did not come back.")


def get_adapter():
    objs = objects()
    path, a = adapter(objs or {})
    return objs, path, a


def power(path, on):
    busctl("set-property", BLUEZ, path, BLUEZ + ".Adapter1", "Powered", "b", "true" if on else "false")


# Services a device says it offers (BlueZ UUIDs): sound, and keyboards/mice/pads
AUDIO_UUIDS = ("0000110b", "0000110a", "00001108", "0000111e", "0000110d")
HID_UUIDS = ("00001124", "00001812")


def has_uuid(d, prefixes):
    return [u for u in d.get("uuids") or [] if u[:8] in prefixes]


def offers_audio(d):
    return bool(has_uuid(d, AUDIO_UUIDS)) or (d.get("type") or "").startswith("audio-")


def offers_input(d):
    return bool(has_uuid(d, HID_UUIDS)) or (d.get("type") or "").startswith("input-")


def kind(d):
    """What the device says it is, in plain words. The device says it itself: a hint for the
    person, not a proof."""
    icon = d.get("type") or ""
    word = {"input-keyboard": "keyboard", "input-mouse": "mouse", "input-tablet": "tablet",
            "input-gaming": "game controller"}.get(icon, "keyboard or mouse")
    if offers_audio(d) and offers_input(d):
        return "audio and " + word
    if offers_audio(d):
        return "audio"
    return word if offers_input(d) else (icon or "unknown kind")


def mixed(d):
    return offers_audio(d) and offers_input(d)


def candidates(objs, what):
    """The devices that fit what the person said: an address, else an exact name, else a part
    of a name (3 letters at least). An exact name counts alone only if no other device has it."""
    w = (what or "").strip().lower()
    devs = devices(objs)
    for fits in (lambda d: (d["address"] or "").lower() == w,
                 lambda d: (d["name"] or "").lower() == w,
                 lambda d: len(w) > 2 and w in (d["name"] or "").lower()):
        found = [d for d in devs if fits(d)]
        if found:
            return found
    return []


def pick(objs, what):
    """(device or None, None), or (None, a failure) when more than one device fits."""
    found = candidates(objs, what)
    if len(found) > 1:
        lines = "\n".join(f'  {d["name"]}  {d["address"]}  {kind(d)}' for d in found)
        return None, fail("BT_AMBIGUOUS", "Say which one, by its address: osyr bt connect AA:BB:CC:DD:EE:FF",
                          {"device": what, "candidates": [{"name": d["name"], "address": d["address"],
                                                          "kind": kind(d)} for d in found]},
                          text=f'More than one device fits "{what}". Say which, by its address:\n{lines}')
    return (found[0] if found else None), None


def confirm_token(d):
    # bound to the address: a yes given for one device does not pair another
    return hashlib.sha256(f'bt-pair\0{(d["address"] or "").lower()}'.encode()).hexdigest()[:12]


def status(args):
    objs, path, a = get_adapter()
    if not path:
        return no_bt(objs)
    devs = [d for d in devices(objs) if d["paired"] or d["connected"]]
    lines = [f'Bluetooth: {"on" if a.get("Powered") else "off"} ({a.get("Alias") or a.get("Name")})']
    for d in devs:
        state = "connected" if d["connected"] else "paired"
        if d["paired"] and d["bonded"] is False:
            state += ", not saved (it will be forgotten)"
        lines.append(f'  {"*" if d["connected"] else " "} {d["name"]}  {d["address"]}  {d["type"]}  {state}')
    if not devs:
        lines.append("  No paired devices.")
    return Result(True, "OK", {"powered": bool(a.get("Powered")), "devices": [public(d) for d in devs]},
                  text="\n".join(lines))


def on_off(args):
    objs, path, a = get_adapter()
    if not path:
        return no_bt(objs)
    power(path, args.action == "on")
    return Result(True, "OK", {"powered": args.action == "on"}, text=f"Bluetooth {args.action}.")


def scan(args):
    objs, path, a = get_adapter()
    if not path:
        return no_bt(objs)
    if not a.get("Powered"):
        power(path, True)
        time.sleep(1)
    # BlueZ stops a discovery when the D-Bus client that started it goes away, so a short
    # busctl StartDiscovery scans nothing: one bluetoothctl stays alive for the whole scan
    # and ends it (and the discovery) when its time is up.
    seconds = max(1, int(args.seconds))
    rc, _, err = run(["bluetoothctl", "--timeout", str(seconds), "scan", "on"], timeout=seconds + 20)
    if rc != 0:
        return fail("BT_SCAN_FAILED", "Run: systemctl status bluetooth",
                    {"error": (err or "").strip()[:200]},
                    text="Could not scan: " + ((err or "").strip()[:200] or "bluetoothctl failed."))
    devs = sorted(devices(objects() or {}), key=lambda d: -(d["rssi"] or -999))
    if not devs:
        return Result(True, "BT_NONE_FOUND", {"devices": []},
                      "Put the device in pairing mode and scan again.", text="No devices found.")
    lines = [f'{"*" if d["connected"] else " "} {d["name"][:30]:<30} {d["address"]}  {d["type"]}'
             for d in devs]
    return Result(True, "OK", {"devices": [public(d) for d in devs]},
                  "Run: osyr bt connect <name or address>", text="\n".join(lines))


class Discovery:
    """A discovery kept alive for as long as the `with` block lasts. BlueZ drops a device that was
    never paired about 30 s after the discovery that saw it stops, and ends a discovery when the
    D-Bus client that started it goes away: so one bluetoothctl stays alive here, and only that
    child process is ended (terminate, then kill) when the block ends, whatever happens in it."""

    def __init__(self):
        self.proc = None

    def __enter__(self):
        self.proc = start_discovery()
        return self

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def __exit__(self, *exc):
        p = self.proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=5)
            except Exception:
                try:
                    p.kill()
                    p.wait(timeout=5)
                except Exception:
                    pass
        return False


def start_discovery():
    # the --timeout is only a safety net for the case that OSYR itself dies; the block above ends it
    try:
        return subprocess.Popen(["bluetoothctl", "--timeout", str(DISCOVERY_LIMIT), "scan", "on"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return None


FIND_SECONDS = 20     # how long connect looks for a device that is not there (or not paired) yet
POLL_SECONDS = 1
DISCOVERY_LIMIT = 120
NO_WINDOW = " Everything is done with osyr bt: OSYR has no Bluetooth settings window."
PAIRING_MODE = ("Not seen now. Put the device in pairing mode (its light blinking) and run this same command again."
                + NO_WINDOW)


def look(what, disc):
    """Under a live discovery: wait until one device fits (or the time is up).
    Returns (device or None, a failure or None)."""
    deadline = time.monotonic() + FIND_SECONDS
    while True:
        d, err = pick(objects() or {}, what)
        if err or d:
            return d, err
        if not disc.alive() or time.monotonic() >= deadline:
            return None, None
        time.sleep(POLL_SECONDS)


def not_found(what, disc):
    if disc.proc is None or disc.proc.poll() not in (None, 0):
        return fail("BT_SCAN_FAILED", "Run: systemctl status bluetooth", {"device": what},
                    text="Could not look for devices: bluetoothctl did not start.")
    return fail("BT_NOT_FOUND", PAIRING_MODE, {"device": what}, text=f'"{what}": {PAIRING_MODE}')


def connect(args):
    objs, path, a = get_adapter()
    if not path:
        return no_bt(objs)
    if not a.get("Powered"):
        power(path, True)
        time.sleep(1)
    d, err = pick(objs, args.device)
    if err:
        return err
    if d is not None and (d["paired"] or not getattr(args, "confirm", None)):
        # paired: nothing to look for; never paired and no yes yet: only the question
        return pair_and_connect(args, d)
    # Not there, or there but never paired and the yes is given: run a discovery of our own and
    # keep it alive until the connection is made (the device is dropped ~30 s after a discovery ends)
    with Discovery() as disc:
        d, err = look(args.device, disc)
        if err:
            return err
        if d is None:
            return not_found(args.device, disc)
        return pair_and_connect(args, d)


def pair_and_connect(args, d):
    mix = mixed(d)
    if not d["paired"]:
        # Never paired: the person decides, seeing which device this really is
        token = confirm_token(d)
        if getattr(args, "confirm", None) != token:
            question = f'Pair with "{d["name"]}" ({d["address"]}, {kind(d)}) for the first time?'
            if mix:
                question += (" It also says it is a keyboard or mouse: it would be used for sound "
                             "only and not trusted.")
            return Result(False, "CONFIRM_REQUIRED", {"device": d["name"], "address": d["address"],
                                                      "kind": kind(d)}, question, confirm=token, text=question)
        if busctl("call", BLUEZ, d["path"], BLUEZ + ".Device1", "Pair", timeout=60) is None:
            return fail("BT_PAIR_FAILED", "Put the device in pairing mode (its light blinking) and run the same command again." + NO_WINDOW,
                        {"device": d["name"]}, text=f'Could not pair with {d["name"]}.')
        # (Pair answers when the pairing is over: what it claims is checked, so that a pairing BlueZ did not
        # keep is not reported as done)
        now = next((x for x in devices(objects() or {}) if x["path"] == d["path"]), None)
        if now is not None and not now["paired"]:
            return fail("BT_PAIR_FAILED", "Put the device in pairing mode (its light blinking) and run the same command again." + NO_WINDOW,
                        {"device": d["name"]}, text=f'Could not pair with {d["name"]}.')
    hint = None
    if mix:
        # Trusted would let it reconnect by itself whenever it is near, keyboard included:
        # only the sound service is connected and the device is left untrusted
        audio_uuid = has_uuid(d, AUDIO_UUIDS)
        ok = bool(audio_uuid) and busctl("call", BLUEZ, d["path"], BLUEZ + ".Device1", "ConnectProfile",
                                         "s", audio_uuid[0], timeout=60) is not None
        hint = ("This device also says it is a keyboard or mouse: it was not marked as trusted "
                "and only its sound service was connected.")
    else:
        busctl("set-property", BLUEZ, d["path"], BLUEZ + ".Device1", "Trusted", "b", "true")
        ok = busctl("call", BLUEZ, d["path"], BLUEZ + ".Device1", "Connect", timeout=60) is not None
    if not ok or not is_connected(d):
        return fail("BT_CONNECT_FAILED", "Turn the device off and on, then run the same command again." + NO_WINDOW,
                    {"device": d["name"]}, text=f'Paired, but could not connect to {d["name"]}.')
    if offers_audio(d):
        sink = wait_sink(d)
        if sink is None:
            return fail("BT_NO_SOUND", "Turn the device off and on, then run the same command again." + NO_WINDOW,
                        {"device": d["name"]},
                        text=f'Connected to {d["name"]}, but no sound output for it appeared.')
        if not sink.get("default"):
            rc, _, _ = run(["wpctl", "set-default", str(sink["id"])])
            if rc != 0:
                return fail("BT_NO_SOUND", "Run: osyr audio status", {"device": d["name"]},
                            text=f'Connected to {d["name"]}, but it could not be made the sound output.')
        hint = ((hint + " ") if hint else "") + SOUND_GOES.format(name=d["name"])
    micpick.forget()   # (push to talk's kept decision: a headset may have come)
    return Result(True, "OK", public(dict(d, paired=True, connected=True, trusted=not mix)),
                  hint, text=f'Connected to {d["name"]}.' + (f" {hint}" if hint else ""))


# (since the owner's decision of 22 Dec 2026, OSYR's listening uses a connected headset's microphone: osyr/micpick.py)
SOUND_GOES = ("Sound goes to {name}. If it has a microphone, OSYR listens with it from the next time listening starts "
              "(osyr audio mic use computer keeps the computer's).")
SINK_SECONDS = 10


def is_connected(d, tries=3):
    """BlueZ says the device is connected (a Connect that answered is not taken for it at once)."""
    for i in range(tries):
        now = next((x for x in devices(objects() or {}) if x["path"] == d["path"]), None)
        if now is not None and now["connected"]:
            return True
        if i + 1 < tries:
            time.sleep(POLL_SECONDS)
    return False


def wait_sink(d):
    """The sound output PipeWire makes for this device (its node name holds the address), waited for a
    little: it appears a moment after the connection. None if it never does."""
    key = (d["address"] or "").replace(":", "_").upper()
    end = time.monotonic() + SINK_SECONDS
    while True:
        for s in audio.devices()[0]:
            if key in (s.get("name") or "").upper():
                return s
        if time.monotonic() >= end:
            return None
        time.sleep(POLL_SECONDS)


def connect_here(args):
    """osyr bt connect. In a terminal the person is asked the first-pairing question here and a
    yes carries on in this same process; the chat (and --json, and any pipe) get CONFIRM_REQUIRED
    with its token, exactly as before, and answer with --confirm."""
    res = connect(args)
    if (res.code == "CONFIRM_REQUIRED" and res.confirm and not getattr(args, "json", False)
            and sys.stdin.isatty() and sys.stdout.isatty()):
        try:
            said = yesno.yes(yesno.typed(f"{res.text} [y/N] "))
        except (EOFError, KeyboardInterrupt):
            said = False
        if not said:
            return fail("USER_DECLINED", None, {}, text="Not paired.")
        args.confirm = res.confirm
        return connect(args)
    return res


def disconnect(args):
    objs, path, a = get_adapter()
    if not path:
        return no_bt(objs)
    d, err = pick(objs, args.device)
    if err:
        return err
    if d is None:
        return fail("BT_NOT_FOUND", "Run: osyr bt status", {"device": args.device})
    busctl("call", BLUEZ, d["path"], BLUEZ + ".Device1", "Disconnect")
    micpick.forget()
    return Result(True, "OK", {"device": d["name"]}, text=f'Disconnected {d["name"]}.')


def remove(args):
    objs, path, a = get_adapter()
    if not path:
        return no_bt(objs)
    d, err = pick(objs, args.device)
    if err:
        return err
    if d is None:
        return fail("BT_NOT_FOUND", "Run: osyr bt status", {"device": args.device})
    busctl("call", BLUEZ, path, BLUEZ + ".Adapter1", "RemoveDevice", "o", d["path"])
    micpick.forget()
    return Result(True, "OK", {"device": d["name"]}, text=f'Forgot {d["name"]}.')


class Words(argparse.Action):
    """A name given as several words without quotes ('connect Sony WH-1000XM4') is one name."""

    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, " ".join(values))


def register(sub):
    p = sub.add_parser("bt", help="Bluetooth: headphones, speakers, keyboards, mice")
    s = p.add_subparsers(dest="action", required=True)
    s.add_parser("status", help="adapter and paired devices").set_defaults(func=status)
    s.add_parser("on", help="turn Bluetooth on").set_defaults(func=on_off)
    s.add_parser("off", help="turn Bluetooth off").set_defaults(func=on_off)
    s.add_parser("reset", help="bring back an adapter that disappeared (after sleep)").set_defaults(func=reset)
    sc = s.add_parser("scan", help="look for nearby devices")
    sc.add_argument("--seconds", type=int, default=8)
    sc.set_defaults(func=scan)
    for name, fn, h in (("connect", connect_here, "pair (if needed) and connect"),
                        ("disconnect", disconnect, "disconnect a device"),
                        ("remove", remove, "forget a paired device")):
        c = s.add_parser(name, help=h)
        c.add_argument("device", nargs="+", action=Words, help="address (AA:BB:CC:DD:EE:FF) or name")
        if name == "connect":
            c.add_argument("--confirm", metavar="TOKEN")  # the chat's yes to a first pairing
        c.set_defaults(func=fn)
