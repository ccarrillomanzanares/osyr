#!/usr/bin/env python3
"""OSYR — the lines handed to busctl (osyr/notify.py, osyr/net.py, osyr/ui.py, reminders).

Usage: tests/notify_cases.py     prints the cases that fail; exit code 1 if any.
busctl takes options from any place on its line, so a text that comes from outside (a
reminder, an error, the name of a device) must come after the mark that ends the options.
Nothing is run: the calls are recorded.
"""
import getpass
import os
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import types

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-notify-"))
os.environ.update(HOME=HOME, XDG_STATE_HOME=os.path.join(HOME, ".local/state"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import net, notify, remind, ui  # noqa: E402

FAILED = []
TOTAL = 0
calls = []


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def recorder(argv, *a, **kw):
    calls.append(list(argv))
    return types.SimpleNamespace(returncode=0, stdout="", stderr="")


def after_mark(argv, *texts):
    """Every option of ours comes before "--", and the verb and each outside text after it."""
    if "--" not in argv:
        return False
    mark = argv.index("--")
    return all(a.startswith("-") for a in argv[1:mark]) and argv[mark + 1] in ("call", "set-property") and all(
        t in argv[mark + 1:] and t not in argv[:mark] for t in texts)


def main():
    ODD = ("--address=x", " --help", "-H host")
    real = notify.subprocess.run
    notify.subprocess.run = recorder
    try:
        for text in ODD:
            calls.clear()
            notify.send(text, text, "critical")
            check(f"notification {text!r}", len(calls) == 1 and after_mark(calls[0], text), calls)
        # (from a system service to the person's session)
        calls.clear()
        real_exists, notify.os.path.exists = notify.os.path.exists, lambda p: True
        try:
            notify.send_to_user("--address=x", "--help", user=getpass.getuser())
        finally:
            notify.os.path.exists = real_exists
        check("notification to the session", len(calls) == 1 and after_mark(calls[0], "--address=x", "--help"), calls)
        # a reminder shows its text as it was given
        calls.clear()
        real_speak, remind.voice.speak = remind.voice.speak, lambda *a, **kw: None
        real_sleep, remind.time.sleep = remind.time.sleep, lambda s: None
        try:
            remind.announce({"id": "abc123", "when": "2026-12-05 10:00", "text": "--address=x"})
        finally:
            remind.voice.speak, remind.time.sleep = real_speak, real_sleep
        check("reminder", len(calls) == 1 and after_mark(calls[0], "--address=x"), calls)
    finally:
        notify.subprocess.run = real
    # the shared helper for the system bus (wifi, Bluetooth): a path or a name after the mark
    calls.clear()
    real_run, net.run = net.run, lambda argv, **kw: (calls.append(list(argv)), (0, "", ""))[1]
    try:
        net.busctl("call", "org.bluez", "--address=x", "org.bluez.Device1", "Connect")
    finally:
        net.run = real_run
    check("system bus helper", len(calls) == 1 and after_mark(calls[0], "--address=x"), calls)
    # the screen's brightness: the device's name comes from /sys
    calls.clear()
    real = ui.subprocess.run
    ui.subprocess.run = recorder
    try:
        ui.set_value({"device": "--address=x"}, 5)
    finally:
        ui.subprocess.run = real
    check("brightness", len(calls) == 1 and after_mark(calls[0], "--address=x"), calls)
    print(f"{TOTAL - len(FAILED)}/{TOTAL} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
