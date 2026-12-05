#!/usr/bin/env python3
"""OSYR — `osyr bt connect`: which device, and the question before a first pairing (osyr/bt.py).

Usage: tests/bt_cases.py     prints the cases that fail; exit code 1 if any.
BlueZ is a fake: bt.busctl is replaced by a function that holds some devices and records the
calls, so nothing here needs an adapter. What a real BlueZ does with a trusted device that
offers sound and a keyboard was not tried (see the report of this change).
"""
import argparse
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
    objs.update(dict(devices))
    return objs


def fake_busctl(*args, timeout=15):
    calls.append(args)
    if args[:4] == ("call", "org.bluez", "/", "org.freedesktop.DBus.ObjectManager"):
        return [state["objs"]]
    return {}


def did(verb):
    return [c for c in calls if verb in c]


def run(device, confirm=None):
    calls.clear()
    return bt.connect(argparse.Namespace(device=device, confirm=confirm))


def main():
    real = bt.busctl
    bt.busctl = fake_busctl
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

        # nothing fits
        r = run("Nothing")
        check("not found", r.code == "BT_NOT_FOUND", r.as_dict())
    finally:
        bt.busctl = real
    print(f"{TOTAL - len(FAILED)}/{TOTAL} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
