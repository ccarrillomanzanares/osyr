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


def people_cases():
    """System notices with several people: to the person on screen, or kept for an administrator."""
    import json
    import stat
    from osyr import seat
    me = getpass.getuser()
    state = tempfile.mkdtemp(prefix="osyr-notify-seat-")
    folder = os.path.join(state, "notices")
    ctl = os.path.join(state, "loginctl")
    with open(ctl, "w") as f:
        f.write(f'#!/bin/sh\ncase "$1" in show-seat) cat {state}/seat;; show-session) cat {state}/session;; esac\n')
    os.chmod(ctl, 0o755)
    with open(os.path.join(state, "passwd"), "w") as f:
        f.write(f"root:x:0:0::/root:/bin/sh\n{me}:x:{os.getuid()}:{os.getgid()}::{HOME}:/bin/sh\n"
                "pat:x:1201:1201::/home/pat:/bin/sh\nada:x:1202:1202::/home/ada:/bin/sh\n")
    group = os.path.join(state, "group")
    with open(group, "w") as f:
        f.write("wheel:x:10:ada\nosyr-people:x:990:pat,ada\n")
    seat.LOGINCTL, seat.PASSWD, seat.GROUP_FILE = ctl, os.path.join(state, "passwd"), group
    notify.NOTICES = folder

    def screen(uid):
        with open(os.path.join(state, "seat"), "w") as f:
            f.write("ActiveSession=" + ("c1" if uid else "") + "\n")
        with open(os.path.join(state, "session"), "w") as f:
            f.write(f"User={uid}\nClass=user\nRemote=no\n")

    def queued():
        return sorted(n for n in os.listdir(folder) if n.endswith(".json")) if os.path.isdir(folder) else []

    real_run, real_exists = notify.subprocess.run, notify.os.path.exists

    def only_busctl(argv, *a, **kw):   # (the pretend loginctl really runs; only the notices are recorded)
        return real_run(argv, *a, **kw) if argv[0] == ctl else recorder(argv, *a, **kw)
    notify.subprocess.run = only_busctl
    notify.os.path.exists = lambda p: True if p.endswith("/bus") else real_exists(p)
    try:
        # to the person on screen: nobody on screen means nobody gets it
        screen(None)
        calls.clear()
        check("nobody-on-screen", notify.send_to_user("t", "b") is False and not calls, calls)
        screen(os.getuid())
        seat.account = lambda x, real=seat.account: real(x)
        # (the person on screen is this test's own user: the one the busctl is run as)
        mu_people = seat.is_person_uid
        seat.is_person_uid = lambda uid: True
        calls.clear()
        check("to-person-on-screen", notify.send_to_user("t", "b") is True and len(calls) == 1, calls)
        # an administrator's notices: nobody on screen -> kept; an ordinary person on screen -> kept, not shown
        screen(None)
        calls.clear()
        check("admin-notice-kept-when-nobody", notify.send_to_admin("Update", "A new image") is True and len(queued()) == 1 and not calls,
              (queued(), calls))
        check("admin-notice-once", notify.send_to_admin("Update", "A new image") is True and len(queued()) == 1)
        check("queue-modes", stat.S_IMODE(os.stat(folder).st_mode) == 0o770
              and stat.S_IMODE(os.stat(os.path.join(folder, queued()[0])).st_mode) == 0o660)
        # as root: owners set on descriptors only (never os.chown by name in a folder the administrators write)
        named, real = [], (os.chown, os.fchown, os.geteuid, notify._wheel_gid)
        os.chown = lambda *a, **k: named.append(a)
        os.fchown = lambda fd, u, g: None
        os.geteuid = lambda: 0
        notify._wheel_gid = lambda: os.getgid()
        try:
            kept = notify.queue("As root", "x", folder=folder)
        finally:
            os.chown, os.fchown, os.geteuid, notify._wheel_gid = real
        check("queue-owner-by-descriptor", kept is True and named == [], named)
        for n in [x for x in queued() if json.load(open(os.path.join(folder, x)))["title"] == "As root"]:
            os.unlink(os.path.join(folder, n))
        d = json.load(open(os.path.join(folder, queued()[0])))
        check("queued-content", d["title"] == "Update" and d["body"] == "A new image", str(d))
        # pat is an ordinary person: the notice is not shown to them
        seat.account = lambda x: ("pat", 1201, 1201, "/home/pat") if x in ("pat", 1201) else None
        screen(1201)
        calls.clear()
        check("admin-notice-not-for-ordinary", notify.send_to_admin("Health", "x") is True and not calls and len(queued()) == 2, (queued(), calls))
        # ada is an administrator: shown at once, not kept
        seat.account = lambda x: ("ada", 1202, 1202, "/home/ada") if x in ("ada", 1202) else None
        screen(1202)
        real_pw = notify.pwd.getpwnam
        notify.pwd.getpwnam = lambda n: real_pw(me)
        calls.clear()
        try:
            ok = notify.send_to_admin("Shown", "now")
        finally:
            notify.pwd.getpwnam = real_pw
        check("admin-notice-shown-to-admin", ok is True and len(calls) == 1 and len(queued()) == 2, (queued(), calls))
        # a flood is capped
        for i in range(70):
            notify.queue("flood", str(i))
        check("queue-capped", len(queued()) == notify.MAX_QUEUED, len(queued()))
        # at an administrator's login the waiting notices are shown once and removed; others see nothing
        seat.account = lambda x: ("ordinary", os.getuid(), 0, "/") if x == "ordinary" else None
        real_getpwuid = notify.pwd.getpwuid
        before = queued()
        notify.pwd.getpwuid = lambda uid: types.SimpleNamespace(pw_name="pat")
        calls.clear()
        check("show-pending-not-for-ordinary", notify.show_pending() == 0 and queued() == before and not calls)
        notify.pwd.getpwuid = lambda uid: types.SimpleNamespace(pw_name="ada")
        calls.clear()
        shown = notify.show_pending()
        check("show-pending-for-admin", shown == len(before) and queued() == [] and len(calls) == shown, (shown, len(before), queued()))
        check("show-pending-once", notify.show_pending() == 0)
        notify.pwd.getpwuid = real_getpwuid
        seat.is_person_uid = mu_people
    finally:
        notify.subprocess.run, notify.os.path.exists = real_run, real_exists
    # the system services' notices go to the person on screen, not to a named user; diskwatch falls back to an administrator
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
    for name in ("osyr-automount", "osyr-diskwatch", "osyr-printer-notice"):
        src = open(os.path.join(root, name)).read()
        check(f"{name}-no-hard-coded-osyr", 'user="osyr"' not in src and "user='osyr'" not in src)
    check("send_to_user-default-is-screen", 'user="osyr"' not in open(os.path.join(root, "osyr", "notify.py")).read())
    check("diskwatch-falls-back-to-admin", "notify.send_to_admin(" in open(os.path.join(root, "osyr-diskwatch")).read())
    check("notices-command", open(os.path.join(root, "osyr-notices")).readline().strip() == "#!/usr/bin/python3 -I"
          and os.access(os.path.join(root, "osyr-notices"), os.X_OK))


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
    people_cases()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
