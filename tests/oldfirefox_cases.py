#!/usr/bin/env python3
"""The removal of Mozilla's old copy, /home/.osyr/firefox (osyr/oldfirefox.py), on a pretend tree; and when it may
happen: only on the kept system version. Standard library only; runs on any machine."""
import contextlib
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))

from osyr import image, oldfirefox as of, slots  # noqa: E402

FAILED, COUNT = [], [0]


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


ME = os.getuid()


def tree(tmp):
    """A pretend / with the copy as v0.76.0 left it, and things beside it that must stay."""
    top = tempfile.mkdtemp(dir=tmp)
    os.chmod(top, 0o755)
    for d in ("home", "home/.osyr", "home/.osyr/firefox", "home/.osyr/firefox/versions/153/firefox",
              "home/.osyr/models", "home/ana"):
        os.makedirs(os.path.join(top, d), exist_ok=True)
        os.chmod(os.path.join(top, d), 0o755)
    for d in ("home/.osyr/firefox/versions", "home/.osyr/firefox/versions/153"):
        os.chmod(os.path.join(top, d), 0o755)
    for f, n in (("home/.osyr/firefox/versions/153/firefox/firefox", 9000), ("home/.osyr/firefox/state.json", 10),
                 ("home/.osyr/models/model.gguf", 100), ("home/ana/mine.txt", 5)):
        with open(os.path.join(top, f), "wb") as h:
            h.write(b"x" * n)
    os.symlink("versions/153", os.path.join(top, "home/.osyr/firefox/current"))
    os.symlink("../../../ana", os.path.join(top, "home/.osyr/firefox/versions/away"))
    os.symlink("../../models/model.gguf", os.path.join(top, "home/.osyr/firefox/versions/model"))
    return top


def run(top, **kw):
    mi = os.path.join(top, "mountinfo")
    if not os.path.exists(mi):
        open(mi, "w").write("22 1 8:1 / / rw - ext4 /dev/sda1 rw\n")
    args = {"root_uid": ME, "owner_uid": ME, "mountinfo": mi}
    args.update(kw)
    return of.remove(top, **args)


def there(top, rel="home/.osyr/firefox"):
    return os.path.lexists(os.path.join(top, rel))


def others_intact(top):
    return all(there(top, p) for p in ("home/.osyr/models/model.gguf", "home/ana/mine.txt"))


def remove_cases(tmp):
    top = tree(tmp)
    code, size, n = run(top)
    check("removed", code == "REMOVED" and not there(top) and size >= 9000 and n >= 7, (code, size, n))
    check("nothing-else-touched", others_intact(top) and there(top, "home/.osyr"))
    check("again-is-nothing", run(top) == ("NOT_THERE", 0, 0))
    empty = tempfile.mkdtemp(dir=tmp)
    os.chmod(empty, 0o755)
    check("no-home", run(empty)[0] == "NOT_THERE")

    # the folder, or one above it, is a link: nothing is followed
    for rel, want in (("home/.osyr/firefox", "NOT_A_FOLDER"), ("home/.osyr", "UNEXPECTED_PARENT"),
                      ("home", "UNEXPECTED_PARENT")):
        top = tree(tmp)
        os.rename(os.path.join(top, rel), os.path.join(top, "real"))
        os.symlink(os.path.join(top, "real"), os.path.join(top, rel))
        code, size, n = run(top)
        inside = os.path.join(top, "real", os.path.relpath("home/.osyr/firefox/state.json", rel))
        check(f"link-at-{rel}", code == want and n == 0 and os.path.isfile(inside), (code, n))
    top = tree(tmp)
    shutil.rmtree(os.path.join(top, "home/.osyr/firefox"))
    open(os.path.join(top, "home/.osyr/firefox"), "w").write("a file")
    check("a-file", run(top)[0] == "NOT_A_FOLDER" and there(top))

    # owners and modes
    top = tree(tmp)
    check("parent-not-roots", run(top, root_uid=ME + 1)[0] == "UNEXPECTED_PARENT" and there(top))
    for rel in ("home", "home/.osyr"):
        top = tree(tmp)
        os.chmod(os.path.join(top, rel), 0o775)
        check(f"parent-writable-{rel}", run(top)[0] == "UNEXPECTED_PARENT" and there(top, "home/.osyr/firefox/state.json"))
    top = tree(tmp)
    os.chmod(os.path.join(top, "home/.osyr/firefox"), 0o757)
    check("folder-writable", run(top)[0] == "UNEXPECTED_OWNER" and there(top, "home/.osyr/firefox/state.json"))
    # a third person's folder: parents "root's" = me, the folder is mine, the account another, and root another
    real = os.fstat

    def fstat(fd):
        st = real(fd)
        if os.readlink(f"/proc/self/fd/{fd}").endswith("/firefox"):
            values = list(st)
            values[4] = ME + 7
            return os.stat_result(values)
        return st
    top = tree(tmp)
    of.os.fstat = fstat
    try:
        code = run(top)[0]
    finally:
        of.os.fstat = real
    check("folder-of-a-stranger", code == "UNEXPECTED_OWNER" and there(top, "home/.osyr/firefox/state.json"), code)

    # mounts
    for point in ("home/.osyr/firefox", "home/.osyr/firefox/versions"):
        top = tree(tmp)
        mi = os.path.join(top, "mi")
        open(mi, "w").write(f"30 22 8:2 / {os.path.join(top, point)} rw - ext4 /dev/sdb1 rw\n")
        check(f"mounted-{point}", run(top, mountinfo=mi)[0] == "MOUNTED" and there(top, "home/.osyr/firefox/state.json"))
    top = tree(tmp)
    check("mounts-unreadable", run(top, mountinfo=os.path.join(top, "none"))[0] == "MOUNTED" and there(top))
    mi = os.path.join(top, "mi")
    open(mi, "w").write(f"30 22 8:2 / {top}/home/.osyr/firefox-other rw - ext4 /dev/sdb1 rw\n")
    check("a-neighbour-mounted", not of.mounted_under(f"{top}/home/.osyr/firefox", mi))

    top = tree(tmp)
    deep = os.path.join(top, "home/.osyr/firefox", *(["d"] * (of.MAX_DEPTH + 3)))
    os.makedirs(deep)
    check("too-deep", run(top)[0] == "TOO_DEEP" and there(top) and others_intact(top))


def kept_cases(tmp):
    """kept() with pretend slots, ESP and trial record."""
    d = tempfile.mkdtemp(dir=tmp)
    esp = os.path.join(d, "esp")
    os.makedirs(os.path.join(esp, "osyr/grub"))
    saved = (slots.running, slots.part, image.Mounts, image.TRIAL, image.LOCK, slots.read_grubenv)
    env = {"slot": "b"}
    slots.running = lambda: ("abcd1234", "b")
    slots.part = lambda sig, n: "/dev/fake1"
    image.Mounts = lambda: type("M", (), {"mount": lambda s, *a: esp, "close": lambda s: None})()
    image.TRIAL = os.path.join(d, "trial")
    image.LOCK = os.path.join(d, "lock")
    slots.read_grubenv = lambda path: dict(env)
    try:
        check("kept", of.kept() is True)
        env["slot"] = "a"
        check("on-trial-grubenv", of.kept() is False)
        env["slot"] = "b"
        for state in ("pending", "waiting", "unkept"):
            open(image.TRIAL, "w").write('{"slot": "b", "state": "%s"}' % state)
            check(f"record-{state}", of.kept() is False)
        open(image.TRIAL, "w").write('{"slot": "a", "state": "pending"}')
        check("a-newer-one-waits", of.kept() is True)
        open(image.TRIAL, "w").write("cut sh")
        check("record-unreadable", of.kept() is False)
        os.unlink(image.TRIAL)

        def no_disk():
            raise slots.SlotError("USB")
        slots.running = no_disk
        check("not-installed", of.kept() is False)
        slots.running = lambda: ("abcd1234", "b")

        def broken(path):
            raise OSError(5, "I/O")
        slots.read_grubenv = broken
        check("esp-unreadable", of.kept() is False)
    finally:
        slots.running, slots.part, image.Mounts, image.TRIAL, image.LOCK, slots.read_grubenv = saved

    # main: nothing is removed unless kept
    calls = []
    saved = of.kept, of.remove, of.log, of.os.geteuid, of.os.path.lexists
    of.log = lambda event, **kw: calls.append((event, kw))
    of.remove = lambda: calls.append(("remove", {})) or ("REMOVED", 5, 1)
    of.os.geteuid = lambda: 0
    of.os.path.lexists = lambda p: True
    try:
        of.kept = lambda: False
        check("main-not-kept", of.main() == 0 and [c[0] for c in calls] == ["old-firefox-kept-for-now"], calls)
        calls.clear()
        of.kept = lambda: True
        check("main-removes-and-says-what", of.main() == 0 and calls[-1] == ("old-firefox-removed",
                                                                            {"bytes": 5, "entries": 1}), calls)
    finally:
        of.kept, of.remove, of.log, of.os.geteuid, of.os.path.lexists = saved


def unit_cases():
    read = lambda p: open(os.path.join(OVERLAY, p)).read()
    unit = read("etc/systemd/system/osyr-old-firefox.service")
    check("unit", "\nExecStart=/usr/lib/osyr/osyr-old-firefox\n" in unit
          and "\nConditionPathIsDirectory=/home/.osyr/firefox\n" in unit and "\nRequiresMountsFor=/home\n" in unit)
    check("unit-started-after-the-check", "\nExecStopPost=-/usr/bin/systemctl start --no-block osyr-old-firefox.service\n"
          in read("etc/systemd/system/osyr-boot-ok.service"))
    check("program", os.access(os.path.join(OVERLAY, "usr/lib/osyr/osyr-old-firefox"), os.X_OK))
    with open(os.path.join(ROOT, "board", "osyr", "users.txt")) as f:
        check("the-account", f"\nosyr-firefox {of.ACCOUNT_UID} " in f.read())


def main():
    tmp = tempfile.mkdtemp(prefix="osyr-oldfirefox-")
    try:
        remove_cases(tmp)
        kept_cases(tmp)
        unit_cases()
    finally:
        with contextlib.suppress(OSError):
            shutil.rmtree(tmp)
    print(f"{COUNT[0] - len(FAILED)}/{COUNT[0]} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
