#!/usr/bin/env python3
"""OSYR — `osyr bt connect`: which device, and the question before a first pairing (osyr/bt.py).

Usage: tests/bt_cases.py     prints the cases that fail; exit code 1 if any.
BlueZ is a fake: bt.busctl is replaced by a function that holds some devices and records the
calls, so nothing here needs an adapter. What a real BlueZ does with a trusted device that
offers sound and a keyboard was not tried (see the report of this change).
"""
import argparse
import copy
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import bt  # noqa: E402

FAILED = []
TOTAL = 0
A2DP = "0000110b-0000-1000-8000-00805f9b34fb"
HID = "00001124-0000-1000-8000-00805f9b34fb"
calls = []
state = {}


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def dev(n, name, icon, uuids, paired=False):
    return (f"/org/bluez/hci0/dev_{n}", {"org.bluez.Device1": {
        "Address": n.replace("_", ":"), "Alias": name, "Icon": icon, "UUIDs": uuids,
        "Paired": paired, "Connected": False, "Trusted": False}})


def world(*devices):
    objs = {"/org/bluez/hci0": {"org.bluez.Adapter1": {"Powered": True, "Alias": "box"}}}
    objs.update(copy.deepcopy(dict(devices)))
    return objs


def fake_busctl(*args, timeout=15):
    calls.append(args)
    if args[:4] == ("call", "org.bluez", "/", "org.freedesktop.DBus.ObjectManager"):
        return [state["objs"]]
    dev1 = state["objs"].get(args[2], {}).get("org.bluez.Device1") if len(args) > 2 else None
    if dev1 is not None and args[0] == "call" and args[4] == "Pair":
        dev1["Paired"] = True
    if dev1 is not None and args[0] == "call" and args[4] in ("Connect", "ConnectProfile") and not state.get("dead"):
        dev1["Connected"] = True
    return {}


scan_state = {"found": False, "ran": []}


def fake_busctl_scan(*args, timeout=15):
    # BlueZ's rule: a discovery started by a busctl call ends when that call ends
    calls.append(args)
    if args[:4] == ("call", "org.bluez", "/", "org.freedesktop.DBus.ObjectManager"):
        return [state["objs"] if scan_state["found"] else world()]
    return {}


def fake_run_scan(argv, timeout=15):
    # a process that stays on the bus for the scan keeps the discovery alive until it exits
    scan_state["ran"].append((argv, timeout))
    if argv[:1] == ["bluetoothctl"] and argv[-2:] == ["scan", "on"] and not scan_state.get("broken"):
        scan_state["found"] = True
        return 0, "", ""
    return 1, "", "Failed to start discovery"


class FakeProc:
    """The bluetoothctl that connect keeps alive: records whether it was still running at each call."""
    made = []

    def __init__(self):
        self.running, self.ended = True, None
        FakeProc.made.append(self)

    def poll(self):
        return None if self.running else 0

    def terminate(self):
        self.running, self.ended = False, "terminate"

    def kill(self):
        self.running, self.ended = False, "kill"

    def wait(self, timeout=None):
        return 0


def live():
    return [p for p in FakeProc.made if p.running]


# a device that BlueZ forgot after the scan and shows again only while a discovery runs
late = {"dev": None, "polls": 0, "need": 2, "log": []}


def fake_busctl_late(*args, timeout=15):
    calls.append(args)
    if args[:4] == ("call", "org.bluez", "/", "org.freedesktop.DBus.ObjectManager"):
        if live() and late["dev"] is not None:
            late["polls"] += 1
            if late["polls"] >= late["need"]:
                w = world(late["dev"])
                w[late["dev"][0]]["org.bluez.Device1"].update(Paired=late.get("paired", False),
                                                              Connected=late.get("connected", False))
                return [w]
        return [world()]
    if args[0] == "call" and "Pair" in args:
        late["paired"] = True
    if args[0] == "call" and ("Connect" in args or "ConnectProfile" in args):
        late["connected"] = True
    if args[0] in ("call", "set-property") and args[-1] != "" and (
            "Pair" in args or "Connect" in args or "Trusted" in args):
        late["log"].append((args[-1] if args[0] == "set-property" else [x for x in args if x in ("Pair", "Connect")][0],
                            bool(live())))
    return {}


def old_scan(seconds):
    """The scan of v0.52.0: start, wait, stop, each a busctl call of its own."""
    bt.busctl("call", "org.bluez", "/org/bluez/hci0", "org.bluez.Adapter1", "StartDiscovery")
    bt.busctl("call", "org.bluez", "/org/bluez/hci0", "org.bluez.Adapter1", "StopDiscovery")
    return bt.devices(bt.objects() or {})


def did(verb):
    return [c for c in calls if verb in c]


def run(device, confirm=None):
    calls.clear()
    return bt.connect(argparse.Namespace(device=device, confirm=confirm))


SINK = {"id": 9, "name": "bluez_output.AA_00_00_00_00_01.1", "default": False}


def main():
    real = bt.busctl
    bt.busctl = fake_busctl
    bt.POLL_SECONDS = 0
    real_wait, real_run_ = bt.wait_sink, bt.run
    bt.wait_sink = lambda d: dict(SINK)
    bt.run = lambda argv, timeout=15: (calls.append(tuple(argv)) or (0, "", ""))
    try:
        jbl = dev("AA_00_00_00_00_01", "JBL Flip 5", "audio-card", [A2DP])
        evil = dev("AA_00_00_00_00_00", "JBL Flip 5", "input-keyboard", [HID])
        mix = dev("AA_00_00_00_00_02", "Sound Board", "audio-headset", [A2DP, HID])
        old = dev("AA_00_00_00_00_03", "Old Buds", "audio-headphones", [A2DP], paired=True)
        longer = dev("AA_00_00_00_00_04", "JBL Flip 5 Mini", "audio-card", [A2DP])
        kbd = dev("AA_00_00_00_00_05", "Typer", "input-keyboard", [HID])

        # two devices with one name: nothing is picked, both addresses are named
        state["objs"] = world(jbl, evil)
        r = run("JBL Flip 5")
        shown = r.text or ""
        check("same name: ambiguous", not r.ok and r.code == "BT_AMBIGUOUS", r.as_dict())
        check("same name: both addresses and kinds named",
              "AA:00:00:00:00:00" in shown and "AA:00:00:00:00:01" in shown and "keyboard" in shown
              and "address" in (r.hint or ""), shown)
        check("same name: nothing paired", not did("Pair") and not did("Trusted"), calls)
        # a part of a name that fits two
        r = run("flip")
        check("part of a name, two fit: ambiguous", r.code == "BT_AMBIGUOUS", r.as_dict())
        # an exact name wins over a longer name that contains it, if only one has it
        state["objs"] = world(jbl, longer)
        r = run("JBL Flip 5")
        check("unique exact name wins over a partial match",
              r.code == "CONFIRM_REQUIRED" and r.data["address"] == "AA:00:00:00:00:01", r.as_dict())
        # by address, even when two share the name
        state["objs"] = world(jbl, evil)
        r = run("aa:00:00:00:00:01")
        check("by address (any case) the first question names that device",
              r.code == "CONFIRM_REQUIRED" and r.data["address"] == "AA:00:00:00:00:01", r.as_dict())
        r = run("AA:00:00:00:00:01", confirm=r.confirm)
        check("by address with the token: connected", r.ok and r.code == "OK", r.as_dict())
        check("by address: only that device was paired",
              [c[2] for c in did("Pair")] == ["/org/bluez/hci0/dev_AA_00_00_00_00_01"], calls)
        # disconnect and remove refuse too
        r = bt.disconnect(argparse.Namespace(device="JBL Flip 5"))
        check("disconnect: ambiguous", r.code == "BT_AMBIGUOUS" and not did("Disconnect"), r.as_dict())

        # a device never paired: asked first, with name, address and kind; nothing paired
        state["objs"] = world(jbl)
        r = run("JBL")
        q = r.hint or ""
        check("first time: CONFIRM_REQUIRED with a token", not r.ok and r.code == "CONFIRM_REQUIRED" and r.confirm,
              r.as_dict())
        check("first time: question shows name, address and kind",
              "JBL Flip 5" in q and "AA:00:00:00:00:01" in q and "audio" in q and r.text == q, q)
        check("first time: nothing paired, trusted or connected before the yes",
              not did("Pair") and not did("Connect") and not did("Trusted"), calls)
        token = r.confirm
        r = run("JBL", confirm="0123456789ab")
        check("wrong token: asked again", r.code == "CONFIRM_REQUIRED" and not did("Pair"), r.as_dict())
        state["objs"] = world(jbl, kbd)
        r = run("Typer")
        check("the token is bound to the address", r.confirm != token, "")
        r = run("Typer", confirm=token)
        check("a token of another device does not pair this one", r.code == "CONFIRM_REQUIRED" and not did("Pair"),
              r.as_dict())
        state["objs"] = world(jbl)
        r = run("JBL", confirm=token)
        check("right token: paired, trusted, connected",
              r.ok and len(did("Pair")) == 1 and len(did("Trusted")) == 1 and len(did("Connect")) == 1
              and r.data["trusted"], (r.as_dict(), calls))

        # already paired: connects as before, no question
        state["objs"] = world(old)
        r = run("Old Buds")
        check("already paired: no question, connected",
              r.ok and not did("Pair") and len(did("Connect")) == 1, (r.as_dict(), calls))

        # a device that offers sound and a keyboard: the question says so; not trusted; sound only
        state["objs"] = world(mix)
        r = run("Sound Board")
        check("mixed: the question says it is also a keyboard",
              r.code == "CONFIRM_REQUIRED" and "also says it is a keyboard" in r.hint
              and "audio and keyboard" in r.hint, r.as_dict())
        r = run("Sound Board", confirm=r.confirm)
        check("mixed: connected, not trusted, sound profile only",
              r.ok and not did("Trusted") and not did("Connect") and len(did("ConnectProfile")) == 1
              and A2DP in did("ConnectProfile")[0] and r.data["trusted"] is False and "not marked as trusted" in r.hint,
              (r.as_dict(), calls))

        # a plain keyboard asked for as a keyboard: asked, then trusted as before
        state["objs"] = world(kbd)
        r = run("Typer")
        check("keyboard: the question says keyboard", r.code == "CONFIRM_REQUIRED" and "keyboard" in r.hint, r.as_dict())
        r = run("Typer", confirm=r.confirm)
        check("keyboard asked for as a keyboard: trusted", r.ok and len(did("Trusted")) == 1, (r.as_dict(), calls))

        # nothing fits: no bluetoothctl to run a discovery with
        real_start = bt.start_discovery
        bt.POLL_SECONDS, real_find = 0, bt.FIND_SECONDS
        bt.start_discovery = lambda: None
        r = run("Nothing")
        check("not found, no discovery possible: said so", r.code == "BT_SCAN_FAILED", r.as_dict())

        # the device is gone (BlueZ dropped it) and is seen again only under a live discovery
        def fresh_proc():
            return FakeProc()
        bt.start_discovery = fresh_proc
        bt.busctl = fake_busctl_late
        try:
            late.update(dev=jbl, polls=0, need=3, log=[], paired=False, connected=False)
            FakeProc.made.clear()
            token = bt.confirm_token(bt.devices(world(jbl))[0])
            calls.clear()
            r = bt.connect(argparse.Namespace(device="JBL Flip 5", confirm=None))
            check("gone device, no yes yet: found under discovery, then asked",
                  r.code == "CONFIRM_REQUIRED" and r.confirm == token and len(FakeProc.made) == 1
                  and not live() and FakeProc.made[0].ended == "terminate", (r.as_dict(), FakeProc.made))
            check("gone device, no yes yet: nothing paired", not any(c for c in late["log"]), late["log"])
            late.update(polls=0, log=[], paired=False, connected=False)
            FakeProc.made.clear()
            r = bt.connect(argparse.Namespace(device="AA:00:00:00:00:01", confirm=token))
            check("the yes: found again, paired, trusted, connected",
                  r.ok and [x[0] for x in late["log"]] == ["Pair", "true", "Connect"], (r.as_dict(), late["log"]))
            check("the yes: the discovery was alive for Pair and Connect, ended after",
                  all(x[1] for x in late["log"]) and not live() and len(FakeProc.made) == 1, (late["log"], FakeProc.made))
            # never seen: bounded, the truthful hint, the discovery ended
            late.update(dev=None, polls=0, log=[])
            FakeProc.made.clear()
            bt.FIND_SECONDS = 0.05
            bt.POLL_SECONDS = 0.01
            r = bt.connect(argparse.Namespace(device="Ghost Buds", confirm=None))
            check("never seen: BT_NOT_FOUND with the pairing-mode hint",
                  r.code == "BT_NOT_FOUND" and r.hint == ("Not seen now. Put the device in pairing mode (its light "
                                                          "blinking) and run this same command again. Everything is done with osyr bt: OSYR has no "
                                                          "Bluetooth settings window.")
                  and "scan" not in (r.hint + r.text), r.as_dict())
            check("never seen: discovery ended", not live() and len(FakeProc.made) == 1, FakeProc.made)
            # a failure inside the block still ends the discovery
            FakeProc.made.clear()
            real_pick = bt.pick
            bt.pick = lambda *a: 1 / 0
            try:
                bt.connect(argparse.Namespace(device="Ghost Buds", confirm="x"))
            except ZeroDivisionError:
                pass
            bt.pick = real_pick
            check("an error inside: discovery still ended", not live(), FakeProc.made)
            # a device already paired: no discovery at all
            FakeProc.made.clear()
            state["objs"] = world(old)
            bt.busctl = fake_busctl
            r = run("Old Buds")
            check("paired device: no discovery started", r.ok and not FakeProc.made, FakeProc.made)
            # terminal: asked there; yes carries on in the same process; no declines; not a tty or json: as before
            state["objs"] = world(jbl)
            import builtins
            real_in, real_stdin, real_stdout = builtins.input, sys.stdin, sys.stdout

            class Tty:
                def __init__(self, tty):
                    self.tty = tty

                def isatty(self):
                    return self.tty

                def write(self, x):
                    return len(x)

                def flush(self):
                    pass
            asked = []
            bt.start_discovery = lambda: None
            try:
                builtins.input = lambda q="": (asked.append(q), "y")[1]
                sys.stdin, sys.stdout = Tty(True), Tty(True)
                calls.clear()
                r = bt.connect_here(argparse.Namespace(device="JBL", confirm=None, json=False))
                sys.stdin, sys.stdout = real_stdin, real_stdout
                check("terminal yes: asked with [y/N] and connected in one run",
                      r.ok and len(asked) == 1 and asked[0].endswith("for the first time? [y/N] ")
                      and len(did("Pair")) == 1 and len(did("Connect")) == 1, (r.as_dict(), asked))
                builtins.input = lambda q="": "n"
                state["objs"] = world(jbl)
                sys.stdin, sys.stdout = Tty(True), Tty(True)
                calls.clear()
                r = bt.connect_here(argparse.Namespace(device="JBL", confirm=None, json=False))
                sys.stdin, sys.stdout = real_stdin, real_stdout
                check("terminal no: declined, nothing paired", r.code == "USER_DECLINED" and not did("Pair"), r.as_dict())
                builtins.input = lambda q="": 1 / 0
                state["objs"] = world(jbl)
                for tty, js in ((False, False), (True, True)):
                    sys.stdin, sys.stdout = Tty(tty), Tty(tty)
                    r = bt.connect_here(argparse.Namespace(device="JBL", confirm=None, json=js))
                    sys.stdin, sys.stdout = real_stdin, real_stdout
                    check(f"tty={tty} json={js}: CONFIRM_REQUIRED as before",
                          r.code == "CONFIRM_REQUIRED" and r.confirm, r.as_dict())
            finally:
                builtins.input, sys.stdin, sys.stdout = real_in, real_stdin, real_stdout
        finally:
            bt.start_discovery, bt.FIND_SECONDS, bt.busctl = real_start, real_find, fake_busctl
            bt.POLL_SECONDS = 1

        # scan: BlueZ ends a discovery when the client that started it exits
        real_run = bt.run
        bt.run = fake_run_scan
        bt.busctl = fake_busctl_scan
        try:
            state["objs"] = world(jbl, kbd)
            scan_state["found"] = False
            check("model: the scan of v0.52.0 finds nothing", old_scan(8) == [], calls)
            calls.clear()
            r = bt.scan(argparse.Namespace(seconds=8))
            ran = scan_state["ran"]
            check("scan: finds the devices", r.ok and r.code == "OK" and len(r.data["devices"]) == 2, r.as_dict())
            check("scan: one process for the whole scan",
                  ran and ran[0][0] == ["bluetoothctl", "--timeout", "8", "scan", "on"] and ran[0][1] > 8
                  and not did("StartDiscovery"), ran)
            scan_state["found"] = False
            scan_state["broken"] = True
            r = bt.scan(argparse.Namespace(seconds=8))
            check("scan: a failed scan is shown, not 'nothing found'",
                  not r.ok and r.code == "BT_SCAN_FAILED" and "discovery" in r.text, r.as_dict())
        finally:
            bt.run = real_run
            bt.busctl = fake_busctl

        # busctl cannot dump a device's ManufacturerData as JSON: the list is read in parts
        parts = {"/org/bluez/hci0": {"org.bluez.Adapter1": {"Powered": True, "Alias": "box"}},
                 jbl[0]: jbl[1], kbd[0]: kbd[1]}
        bad = {kbd[0]}

        def parts_busctl(*args, timeout=15):
            if args[:4] == ("call", "org.bluez", "/", "org.freedesktop.DBus.ObjectManager"):
                return None
            if args[0] == "call" and args[3] == "org.freedesktop.DBus.Properties":
                if args[2] in bad:
                    return None
                return [next(iter(parts[args[2]].values()))]
            if args[0] == "get-property":
                return parts[args[2]][args[3]].get(args[4])
            return {}

        def parts_run(argv, timeout=15):
            return 0, "\n".join(["/org", "/org/bluez", *sorted(parts)]) + "\n", ""

        bt.busctl, bt.run = parts_busctl, parts_run
        try:
            devs = bt.devices(bt.objects() or {})
            check("unreadable device: all devices still listed, by parts",
                  sorted(d["name"] for d in devs) == ["JBL Flip 5", "Typer"]
                  and bt.adapter(bt.objects())[0] == "/org/bluez/hci0", devs)
        finally:
            bt.busctl, bt.run = fake_busctl, real_run

        # after Connect: what is claimed is checked (a sink for an audio device, made the default; no sink: its own code)
        bt.wait_sink = real_wait
        bt.run = lambda argv, timeout=15: (calls.append(tuple(argv)) or (0, "", ""))
        bt.SINK_SECONDS = 0.02
        state["objs"] = world(old)
        real_dev = bt.audio.devices
        try:
            bt.audio.devices = lambda: ([{"id": 4, "name": "alsa_output.pci.analog", "default": True}], [])
            r = run("Old Buds")
            check("audio device, no sink appears: BT_NO_SOUND, not OK",
                  not r.ok and r.code == "BT_NO_SOUND" and "no sound output" in r.text, r.as_dict())
            bt.audio.devices = lambda: ([{"id": 4, "name": "alsa_output.pci.analog", "default": True},
                                         {"id": 8, "name": "bluez_output.AA_00_00_00_00_03.1", "default": False}], [])
            r = run("Old Buds")
            check("sink appears: made the default output, hint says where the sound goes and what listens",
                  r.ok and ("wpctl", "set-default", "8") in calls
                  and r.hint == bt.SOUND_GOES.format(name="Old Buds"),
                  (r.as_dict(), calls))
            bt.audio.devices = lambda: ([{"id": 8, "name": "bluez_output.AA_00_00_00_00_03.1", "default": True}], [])
            r = run("Old Buds")
            check("sink already the default: nothing set", r.ok and ("wpctl", "set-default", "8") not in calls, calls)
            state["dead"] = True
            state["objs"] = world(old)
            r = run("Old Buds")
            check("Connect answered but BlueZ says not connected: BT_CONNECT_FAILED",
                  r.code == "BT_CONNECT_FAILED", r.as_dict())
            state["dead"] = False
            # a keyboard is no audio device: no sink asked for
            bt.audio.devices = lambda: 1 / 0
            state["objs"] = world(dev("AA_00_00_00_00_07", "Typer 2", "input-keyboard", [HID], paired=True))
            r = run("Typer 2")
            check("keyboard: no sink looked for", r.ok and r.hint is None, r.as_dict())
        finally:
            bt.audio.devices = real_dev
            bt.wait_sink, bt.run = lambda d: dict(SINK), real_run_
        # pairing that BlueZ did not keep is not reported as done
        state["objs"] = world(jbl)
        orig = fake_busctl

        def forgets(*args, timeout=15):
            if args[0] == "call" and args[4:5] == ("Pair",):
                calls.append(args)
                return {}
            return orig(*args, timeout=timeout)
        bt.busctl = forgets
        r = run("JBL", confirm=bt.confirm_token(bt.devices(world(jbl))[0]))
        check("Pair answered, device not paired: BT_PAIR_FAILED", r.code == "BT_PAIR_FAILED" and not did("Connect"), r.as_dict())
        bt.busctl = orig
        # bt status: paired devices, truthfully
        state["objs"] = world(jbl)
        r = bt.status(argparse.Namespace())
        check("status: no paired devices said so", r.ok and "No paired devices." in r.text and r.data["devices"] == [], r.text)
        state["objs"] = world(old, jbl)
        state["objs"]["/org/bluez/hci0/dev_AA_00_00_00_00_03"]["org.bluez.Device1"]["Bonded"] = False
        r = bt.status(argparse.Namespace())
        check("status: a paired device that is not saved is said so",
              "Old Buds" in r.text and "not saved" in r.text and "JBL" not in r.text, r.text)
        # 22 Dec 2026: an adapter that vanished after sleep is not "this computer has no Bluetooth"
        import tempfile
        from osyr import idle
        seen = os.path.join(tempfile.mkdtemp(prefix="osyr-btseen-"), "bt-seen")
        os.environ["OSYR_BT_SEEN_FILES"] = seen + ":" + seen + "-known"
        state["objs"] = {}
        bt.busctl = lambda *a, timeout=15: None            # BlueZ has no adapter to talk to
        r = bt.status(argparse.Namespace())
        check("no adapter, none ever seen: still the plain no-Bluetooth answer",
              not r.ok and r.code == "BT_NO_ADAPTER" and "no Bluetooth" in (r.hint or ""), r.as_dict())
        open(seen, "w").write("dev=1-10 0bda:b00c fixed 1\n")
        for fn, label in ((bt.status, "status"), (bt.scan, "scan"), (bt.on_off, "on")):
            r = fn(argparse.Namespace(action="on", seconds=1))
            check(f"{label}: adapter seen earlier: it disappeared, never 'no Bluetooth'",
                  not r.ok and r.code == "BT_ADAPTER_LOST" and "disappeared" in (r.text or "")
                  and "osyr bt reset" in (r.hint or "") and "restart" in (r.hint or "")
                  and "no Bluetooth" not in (r.hint or "") + (r.text or ""), r.as_dict())
        os.unlink(seen)
        open(seen + "-known", "w").write("dev=1-10 0bda:b00c fixed 1\n")
        r = bt.status(argparse.Namespace())
        check("recorded for this computer (an earlier boot): it disappeared", r.code == "BT_ADAPTER_LOST", r.as_dict())
        # a removable USB dongle that is not there: unplugged, not "disappeared"; a non-USB adapter: lost
        open(seen + "-known", "w").write("dev=1-2 1234:5678 removable 0\n")
        r = bt.status(argparse.Namespace())
        check("a removable dongle taken out is not 'disappeared'", r.code == "BT_NO_ADAPTER", r.as_dict())
        open(seen + "-known", "w").write("dev=- - fixed 1\n")
        r = bt.status(argparse.Namespace())
        check("an adapter that is not on USB, gone: disappeared", r.code == "BT_ADAPTER_LOST", r.as_dict())
        open(seen + "-known", "w").write("adapter=1\n")
        r = bt.status(argparse.Namespace())
        check("a record in the old format says nothing", r.code == "BT_NO_ADAPTER", r.as_dict())
        os.unlink(seen + "-known")
        real_helper = idle.run_helper
        asked = []
        timeouts = []
        for answer, want_ok, want_code, label in (
                ({"ok": True, "code": "OK", "step": "reload-btusb"}, True, "OK", "back"),
                ({"ok": True, "code": "BT_PRESENT", "adapter": "hci0"}, True, "BT_PRESENT", "already there"),
                ({"ok": False, "code": "BT_RESET_FAILED", "steps": ["reload-btusb", "port-power-cycle"]}, False,
                 "BT_RESET_FAILED", "did not come back"),
                ({"ok": False, "code": "BT_NEVER_SEEN"}, False, "BT_NO_ADAPTER", "never had one"),
                ({"ok": False, "code": "ADMIN_FAILED"}, False, "ADMIN_FAILED", "helper could not run"),
                ({"ok": False, "code": "BT_BUSY"}, False, "BT_BUSY", "a recovery is running"),
                ({"ok": False, "code": "BT_UNPLUGGED"}, False, "BT_NO_ADAPTER", "dongle unplugged")):
            idle.run_helper = lambda *w, a=answer, **k: (asked.append(w) or timeouts.append(k.get("timeout")) or a)
            r = bt.reset(argparse.Namespace())
            check(f"reset: {label}", r.ok == want_ok and r.code == want_code, r.as_dict())
        check("reset: asks the helper for bt-reset and nothing else", set(asked) == {("bt-reset",)}, asked)
        check("reset: waits longer than the helper's own 120 s", set(timeouts) == {150}, timeouts)
        idle.run_helper = lambda *w, **k: {"ok": False, "code": "BT_RESET_FAILED", "steps": []}
        r = bt.reset(argparse.Namespace())
        check("reset: failed: restart said in the hint", "Restart the computer" in (r.hint or ""), r.as_dict())
        idle.run_helper = real_helper
        os.environ.pop("OSYR_BT_SEEN_FILES")
        bt.busctl = fake_busctl
        # micpick (22 Dec 2026, the owner's decision): a connected headset's microphone is used; tests/micpick_cases.py
        # has the whole rule
        from osyr import micpick, talk
        node = lambda n, cls: {"info": {"props": {"node.name": n, "media.class": cls, "node.description": n + " d",  # noqa: E731
                                                  **({"bluez5.loopback": True} if n.startswith("bluez") else {})}}}
        dump = json.dumps([node("bluez_input.AA_00", "Audio/Source"), node("alsa_input.pci.analog", "Audio/Source")])
        inspect_bt = 'node.name = "bluez_input.AA_00"\nmedia.class = "Audio/Source"\n'
        check("talk: a headset microphone is there: it is picked",
              talk.pick_source(inspect_bt, dump)[0] == "bluez_input.AA_00", talk.pick_source(inspect_bt, dump))
        check("talk: the computer's chosen: the built-in one",
              talk.pick_source(inspect_bt, dump, {"use": "computer"})[0] == "alsa_input.pci.analog", "")
        outs = {("pw-dump",): dump}
        real_choice = micpick.choice
        micpick.choice = lambda: None
        micpick.forget()   # (push to talk's kept decision)
        try:
            check("push to talk / dictation: an explicit --target of the headset's",
                  micpick.target(lambda argv: outs.get(tuple(argv), "")) == "bluez_input.AA_00", "")
            micpick.choice = lambda: {"use": "computer"}
            check("push to talk: the computer's chosen: --target of the built-in one",
                  micpick.target(lambda argv: outs.get(tuple(argv), "")) == "alsa_input.pci.analog", "")
        finally:
            micpick.choice = real_choice
    finally:
        bt.busctl = real
    print(f"{TOTAL - len(FAILED)}/{TOTAL} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
