"""osyr bt — Bluetooth: headphones, speakers, keyboards and mice.

BlueZ over D-Bus with busctl (JSON), like wifi with iwd. Connecting pairs the
device, marks it as trusted (it reconnects by itself) and connects it. A device is
found by its address or its name; if more than one fits, nothing is picked (anyone in
radio reach can give their device the same name). A device never paired before is only
paired after a yes to a question that shows its name, address and kind. A device that
also says it is a keyboard is not trusted and only its sound is connected.
PipeWire picks up headphone sound with nothing else to do. Pairing without an
agent uses BlueZ's "Just Works" mode, the one almost all headphones and
speakers use; keyboards that ask for a PIN are not covered yet.
"""
import argparse
import hashlib
import os
import time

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
                    "paired": bool(d.get("Paired")),
                    "connected": bool(d.get("Connected")), "trusted": bool(d.get("Trusted")),
                    "rssi": d.get("RSSI")})
    return out


def public(d):
    return {k: v for k, v in d.items() if k != "path"}


def no_bt(objs):
    # bluetooth.service only starts if /sys/class/bluetooth exists
    if objs is None and os.path.isdir("/sys/class/bluetooth"):
        return fail("BT_NO_SERVICE", "Run: systemctl status bluetooth",
                    text="The Bluetooth service is not running.")
    return fail("BT_NO_ADAPTER", "This computer has no Bluetooth (or it is blocked).",
                text="No Bluetooth adapter found.")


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
    lines += [f'  {"*" if d["connected"] else " "} {d["name"]}  {d["address"]}  {d["type"]}' for d in devs]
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
    if d is None:
        return fail("BT_NOT_FOUND", "Run: osyr bt scan", {"device": args.device},
                    text=f'"{args.device}" not found. Put it in pairing mode and run: osyr bt scan')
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
            return fail("BT_PAIR_FAILED", "Put the device in pairing mode and try again.",
                        {"device": d["name"]}, text=f'Could not pair with {d["name"]}.')
    hint = None
    if mix:
        # Trusted would let it reconnect by itself whenever it is near, keyboard included:
        # only the sound service is connected and the device is left untrusted
        audio = has_uuid(d, AUDIO_UUIDS)
        ok = bool(audio) and busctl("call", BLUEZ, d["path"], BLUEZ + ".Device1", "ConnectProfile",
                                    "s", audio[0], timeout=60) is not None
        hint = ("This device also says it is a keyboard or mouse: it was not marked as trusted "
                "and only its sound service was connected.")
    else:
        busctl("set-property", BLUEZ, d["path"], BLUEZ + ".Device1", "Trusted", "b", "true")
        ok = busctl("call", BLUEZ, d["path"], BLUEZ + ".Device1", "Connect", timeout=60) is not None
    if not ok:
        return fail("BT_CONNECT_FAILED", "Turn the device off and on, then try again.",
                    {"device": d["name"]}, text=f'Paired, but could not connect to {d["name"]}.')
    return Result(True, "OK", public(dict(d, paired=True, connected=True, trusted=not mix)),
                  hint, text=f'Connected to {d["name"]}.' + (f" {hint}" if hint else ""))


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
    sc = s.add_parser("scan", help="look for nearby devices")
    sc.add_argument("--seconds", type=int, default=8)
    sc.set_defaults(func=scan)
    for name, fn, h in (("connect", connect, "pair (if needed) and connect"),
                        ("disconnect", disconnect, "disconnect a device"),
                        ("remove", remove, "forget a paired device")):
        c = s.add_parser(name, help=h)
        c.add_argument("device", nargs="+", action=Words, help="address (AA:BB:CC:DD:EE:FF) or name")
        if name == "connect":
            c.add_argument("--confirm", metavar="TOKEN")  # the chat's yes to a first pairing
        c.set_defaults(func=fn)
