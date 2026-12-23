#!/usr/bin/env python3
"""OSYR — USB disks for the person on screen (osyr-automount, osyr/seat.py, osyr/disk.py).

Usage: tests/disk_cases.py     prints the cases that fail; exit code 1 if any. No root, no real disk, no logind.
A pretend loginctl says who is on screen, pretend blkid/lsblk/findmnt/mount/umount record what they are asked, and
chown is recorded instead of done. What needs the real thing (udev, a USB stick, logind) is in tests/vm-checks.sh
(block M3).
"""
import importlib.machinery
import importlib.util
import os
import stat
import sys
import tempfile
import threading
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-disk-"))
BIN, STATE, MEDIA = (os.path.join(TMP, d) for d in ("bin", "state", "media"))
NOTES = os.path.join(TMP, "notes")
for d in (BIN, STATE, MEDIA, NOTES):
    os.makedirs(d)
sys.path.insert(0, LIB)
os.environ["OSYR_TEST_BIN"] = BIN
os.environ.update(HOME=TMP, XDG_STATE_HOME=os.path.join(TMP, "s"))
from osyr import disk, multiuser as mu, notify, seat  # noqa: E402

FAILED, COUNT = [], [0]


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def script(name, body):
    p = os.path.join(BIN, name)
    with open(p, "w") as f:
        f.write("#!/bin/sh\n" + body)
    os.chmod(p, 0o755)
    return p


LOG = os.path.join(TMP, "calls.log")
# blkid: the file system of the pretend partition (state/blkid); lsblk: its parent disk (state/parent) or the system's;
# findmnt: the source of a mount point listed in state/mounts ("target source" lines); mount, umount, sync, systemctl: logged
script("blkid", f'cat {STATE}/blkid\n')
script("lsblk", f'case "$*" in *-sno*) echo "sda1 part"; echo "sda disk";; *) cat {STATE}/parent;; esac\n')
script("findmnt", f'''echo "findmnt $*" >> {LOG}
case "$*" in
  *"-no SOURCE /") echo /dev/sda1;;
  *"-no SOURCE /home") echo /dev/sda1;;
  *"-no SOURCE "*) t=$(echo "$*" | sed 's/.*-no SOURCE //'); grep "^$t " {STATE}/mounts | cut -d' ' -f2;;
  *"-no TARGET"*) cat {STATE}/mountpoint 2>/dev/null;;
esac
exit 0
''')
# mount: state/mountfail says what refuses: "rw" (only a read-write mount, as a volume Windows left dirty) or "all"
script("mount", f'''echo "mount $*" >> {LOG}
mode=$(cat {STATE}/mountfail 2>/dev/null)
case "$mode" in
  all) echo "wrong fs type, bad option, bad superblock" >&2; exit 32;;
  rw) case "$*" in *,ro*) exit 0;; *) echo "mount: wrong fs type or volume is dirty" >&2; exit 32;; esac;;
esac
exit 0
''')
for name in ("umount", "sync", "systemctl"):
    script(name, f'echo "{name} $*" >> {LOG}\nexit 0\n')
script("loginctl", f'''case "$1" in
  show-seat) cat {STATE}/seat;;
  show-session) cat {STATE}/session-"$2" 2>/dev/null || exit 1;;
esac
''')
with open(os.path.join(TMP, "passwd"), "w") as f:
    f.write("root:x:0:0::/root:/bin/sh\nosyr-greeter:x:970:970::/var/lib/osyr-greeter:/bin/false\n"
            "alice:x:1001:1001::/home/alice:/bin/sh\nbob:x:1002:1002::/home/bob:/bin/sh\n")
with open(os.path.join(TMP, "group"), "w") as f:
    f.write("wheel:x:10:alice\nosyr-people:x:990:alice,bob\n")
seat.LOGINCTL = os.path.join(BIN, "loginctl")
seat.PASSWD, seat.GROUP_FILE = os.path.join(TMP, "passwd"), os.path.join(TMP, "group")


def screen(uid, session="c1", cls="user", remote="no"):
    """Who is on screen: seat0's active session, and that session's user. None: the seat has no active session."""
    with open(os.path.join(STATE, "seat"), "w") as f:
        f.write(f"ActiveSession={session if uid is not None else ''}\n")
    if uid is not None:
        with open(os.path.join(STATE, f"session-{session}"), "w") as f:
            f.write(f"User={uid}\nClass={cls}\nRemote={remote}\n")


def calls():
    try:
        return open(LOG).read().splitlines()
    except OSError:
        return []


def reset(fs="vfat", label="STICK", mounted=""):
    open(LOG, "w").close()
    with open(os.path.join(STATE, "blkid"), "w") as f:
        f.write(f"TYPE={fs}\nLABEL={label}\n")
    with open(os.path.join(STATE, "parent"), "w") as f:
        f.write("sdb\n")
    with open(os.path.join(STATE, "mountpoint"), "w") as f:
        f.write(mounted + "\n" if mounted else "")
    open(os.path.join(STATE, "mounts"), "w").close()
    for f in ("mountfail",):
        try:
            os.unlink(os.path.join(STATE, f))
        except OSError:
            pass
    for f in os.listdir(NOTES):
        os.unlink(os.path.join(NOTES, f))


def load():
    loader = importlib.machinery.SourceFileLoader("osyr_automount", os.path.join(LIB, "osyr-automount"))
    spec = importlib.util.spec_from_loader("osyr_automount", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    m.MEDIA = MEDIA
    m.MOUNT_RE = __import__("re").compile(re_escape(MEDIA) + r"/[^/]+/[^/]+\Z")
    return m


def re_escape(s):
    return __import__("re").escape(s)


am = load()
SENT, CHOWNS = [], []
am.notify.send_to_user = lambda title, body="", urgency="normal", user=None, timeout_ms=0: SENT.append((user, title, body)) or True
real_chown = os.chown
os.chown = lambda path, uid, gid: CHOWNS.append((path, uid, gid))
am._fchown = lambda fd, uid, gid: CHOWNS.append((os.readlink(f"/proc/self/fd/{fd}"), uid, gid))
am.WAIT_STEP = 0.01
am.NOTES = NOTES
disk.NOTES = NOTES


def mount_args():
    return [c for c in calls() if c.startswith("mount ")]


def seat_cases():
    screen(1002)
    check("seat-person", seat.active_person() == ("bob", 1002), str(seat.active_person()))
    screen(970, cls="greeter")
    check("seat-greeter-is-nobody", seat.active_person() is None)
    screen(970)
    check("seat-greeter-uid-is-nobody", seat.active_person() is None)
    screen(None)
    check("seat-no-session", seat.active_person() is None)
    screen(1002, remote="yes")
    check("seat-remote-is-nobody", seat.active_person() is None)
    screen(1002, session="c1; reboot")
    check("seat-bad-session-id", seat.active_person() is None)
    screen(4242)
    check("seat-unknown-uid", seat.active_person() is None)
    screen(0)
    check("seat-root-is-nobody", seat.active_person() is None)
    check("groups", seat.is_admin("alice") and not seat.is_admin("bob") and seat.is_everyday("bob")
          and not seat.is_everyday("root"))
    real, seat.LOGINCTL = seat.LOGINCTL, "/nonexistent/loginctl"
    try:
        check("seat-no-loginctl", seat.active_person() is None)
    finally:
        seat.LOGINCTL = real


def mount_cases():
    # the person on screen: the disk is mounted as them, in their own folder
    reset()
    screen(1002)
    SENT.clear(), CHOWNS.clear()
    rc = am.add("sdb1")
    m = mount_args()
    check("mount-as-person", rc == 0 and len(m) == 1 and "uid=1002,gid=1002" in m[0] and m[0].endswith(f"{MEDIA}/bob/STICK"), str(m))
    check("mount-flags", "nosuid,nodev,noexec" in m[0])
    base = os.path.join(MEDIA, "bob")
    check("person-folder-root-owned-group-read", stat.S_IMODE(os.stat(base).st_mode) == 0o750 and (base, 0, 1002) in CHOWNS,
          str(CHOWNS))
    check("mount-no-canonicalize", "--no-canonicalize" in m[0], m[0])
    check("notice-to-person", SENT and SENT[-1][0] == "bob" and f"{MEDIA}/bob/STICK" in SENT[-1][2], str(SENT))
    # the next person: theirs, not bob's
    reset()
    screen(1001, session="c2")
    SENT.clear(), CHOWNS.clear()
    am.add("sdb1")
    m = mount_args()
    check("mount-as-other-person", len(m) == 1 and "uid=1001,gid=1001" in m[0] and f"{MEDIA}/alice/STICK" in m[0], str(m))
    check("notice-to-other-person", SENT and SENT[-1][0] == "alice", str(SENT))
    # ext4: the empty root goes to the person (owner 0 here: the pretend mount changes nothing)
    reset(fs="ext4")
    SENT.clear()
    am.add("sdb1")
    m = mount_args()
    check("ext4-no-uid-option", len(m) == 1 and "uid=" not in m[0] and "-t ext4" in m[0], str(m))
    # not mounted for nobody: no person, nothing is mounted
    reset()
    screen(None)
    am.WAIT_MAX = 0.05
    SENT.clear()
    rc = am.add("sdb1")
    check("nobody-nothing-mounted", rc == 0 and not mount_args() and not SENT, str(calls()))
    screen(970, cls="greeter")
    rc = am.add("sdb1")
    check("login-screen-nothing-mounted", rc == 0 and not mount_args(), str(calls()))
    # ... and it waits: a login a moment later gets the disk
    reset()
    screen(None)
    am.WAIT_MAX = 5
    t = threading.Timer(0.3, lambda: screen(1002))
    t.start()
    t0 = time.time()
    rc = am.add("sdb1")
    t.join()
    m = mount_args()
    check("waits-for-login-then-mounts", rc == 0 and len(m) == 1 and "uid=1002" in m[0] and time.time() - t0 >= 0.25, str(m))
    am.WAIT_MAX = 12 * 3600
    # the system's own disk, swap and unknown file systems are left alone; encrypted ones only get a notice
    reset()
    screen(1002)
    with open(os.path.join(STATE, "parent"), "w") as f:
        f.write("sda\n")
    am.add("sda2")
    check("system-disk-untouched", not mount_args())
    reset(fs="swap")
    am.add("sdb1")
    check("swap-untouched", not mount_args())
    reset(fs="crypto_LUKS")
    SENT.clear()
    am.add("sdb1")
    check("luks-notice-to-person", not mount_args() and SENT and SENT[-1][0] == "bob" and "Encrypted" in SENT[-1][1], str(SENT))
    # a label cannot climb out of the person's folder
    reset(label="../../etc")
    am.add("sdb1")
    m = mount_args()
    check("label-stays-inside", len(m) == 1 and os.path.dirname(m[0].split()[-1]) == f"{MEDIA}/bob", str(m))
    # a link planted where the next disk goes (to /etc/profile.d, say) is never mounted over: the next free name
    reset(fs="ext4", label="EVIL")
    elsewhere = os.path.join(TMP, "etc-profile-d")
    os.makedirs(elsewhere, exist_ok=True)
    os.symlink(elsewhere, f"{MEDIA}/bob/EVIL")
    CHOWNS.clear()
    am.add("sdb1")
    m = mount_args()
    check("planted-link-not-mounted-over", len(m) == 1 and m[0].endswith(f"{MEDIA}/bob/EVIL-2")
          and os.path.islink(f"{MEDIA}/bob/EVIL") and not any(c[0] == elsewhere for c in CHOWNS), (m, CHOWNS))
    # the person's folder itself a link: nothing mounted
    os.rename(f"{MEDIA}/bob", f"{MEDIA}/bob-real")
    os.symlink(elsewhere, f"{MEDIA}/bob")
    reset(fs="ext4")
    am.add("sdb1")
    check("person-folder-link-nothing-mounted", not mount_args(), calls())
    os.unlink(f"{MEDIA}/bob")
    os.rename(f"{MEDIA}/bob-real", f"{MEDIA}/bob")
    # the source has no hard-coded user any more
    src = open(os.path.join(LIB, "osyr-automount")).read()
    check("no-hard-coded-user", "USER_UID" not in src and '"/run/media/osyr"' not in src)


def readonly_cases():
    import json
    # a Windows volume left dirty: the read-write mount is refused, so it is opened read-only, and says why
    reset(fs="ntfs", label="WINDOWS")
    screen(1002)
    with open(os.path.join(STATE, "mountfail"), "w") as f:
        f.write("rw")
    SENT.clear()
    am.add("sdb1")
    m = mount_args()
    check("ntfs-uses-ntfs3-rw-first", len(m) == 2 and "-t ntfs3" in m[0] and ",ro" not in m[0] and "uid=1002" in m[0], str(m))
    check("ntfs-dirty-retried-read-only", ",ro" in m[1] and "force" not in " ".join(m), str(m))
    note = json.load(open(os.path.join(NOTES, "sdb1")))
    check("ntfs-dirty-note", note["state"] == "readonly" and "Windows" in note["reason"] and note["uid"] == 1002, str(note))
    check("ntfs-dirty-told", SENT and "read-only" in SENT[-1][1] and "Windows" in SENT[-1][2], str(SENT))
    # a volume that opens read-write has no note (and an old one is dropped)
    reset(fs="ntfs", label="WINDOWS")
    am.add("sdb1")
    m = mount_args()
    check("ntfs-clean-one-mount-read-write", len(m) == 1 and ",ro" not in m[0] and not os.listdir(NOTES), str(m))
    # nothing opens it: not mounted, a note with the reason, the person is told, the service does not fail
    reset(fs="exfat", label="BAD")
    with open(os.path.join(STATE, "mountfail"), "w") as f:
        f.write("all")
    SENT.clear()
    rc = am.add("sdb1")
    note = json.load(open(os.path.join(NOTES, "sdb1")))
    check("unopenable-note", rc == 0 and note["state"] == "failed" and "exfat" in note["reason"] and "superblock" in note["reason"], str(note))
    check("unopenable-told-why", SENT and "could not open" in SENT[-1][2] and "superblock" in SENT[-1][2], str(SENT))
    # the note is the person's alone: root's, their group, 0640 (as /run/media/<person> is 0750), never 0644
    st = os.stat(os.path.join(NOTES, "sdb1"))
    acct = am.seat.account(1002)
    gid = acct[2] if acct else 1002
    own = [c for c in CHOWNS if c[0].endswith("/.sdb1.tmp")]
    check("note-mode-0640", oct(st.st_mode & 0o777) == "0o640", oct(st.st_mode))
    check("note-root-and-the-persons-group", own and own[-1][1:] == (0, gid), str(CHOWNS[-3:]))
    check("note-no-tmp-left", sorted(os.listdir(NOTES)) == ["sdb1"], str(os.listdir(NOTES)))
    check("note-says-its-disk", note.get("disk") == "sdb", str(note))
    # unplugging drops the note
    am.remove("sdb1")
    check("remove-drops-note", not os.listdir(NOTES), str(os.listdir(NOTES)))
    # the list: read-only shown as such, with the reason; what could not be opened shown with its reason, per person
    mounts = os.path.join(TMP, "proc-mounts-ro")
    with open(mounts, "w") as f:
        f.write(f"/dev/sdb1 {MEDIA}/bob/WIN ntfs3 ro,nosuid,nodev,noexec 0 0\n/dev/sdc1 {MEDIA}/bob/CARD vfat rw,nosuid 0 0\n")
    for d in ("bob/WIN", "bob/CARD"):
        os.makedirs(f"{MEDIA}/{d}", exist_ok=True)
    me = os.getuid()
    for dev, n in (("sdb1", {"uid": me, "name": "WIN", "device": "/dev/sdb1", "fs": "ntfs3", "state": "readonly", "reason": "Windows did not close it"}),
                   ("sdd1", {"uid": me, "name": "HDD", "device": "/dev/sdd1", "fs": "ntfs3", "state": "failed", "reason": "ntfs3 could not be read"}),
                   ("sde1", {"uid": me + 1, "name": "OTHER", "device": "/dev/sde1", "fs": "vfat", "state": "failed", "reason": "x"})):
        json.dump(n, open(os.path.join(NOTES, dev), "w"))
    disk.FAKE_MOUNTS, disk.BASE = mounts, f"{MEDIA}/bob"
    r = disk.list_(None)
    byname = {d["name"]: d for d in r.data["disks"]}
    check("list-read-only-flag", byname["WIN"]["read_only"] is True and byname["CARD"]["read_only"] is False, str(r.data))
    check("list-read-only-text", "WIN:" in r.text and "ntfs3, read-only" in r.text and "Windows did not close it" in r.text, r.text)
    check("list-rw-text-unchanged", "CARD: " + MEDIA + "/bob/CARD (vfat, " in r.text and "CARD" in r.text.split("\n")[1], r.text)
    check("list-not-opened", [b["name"] for b in r.data["not_opened"]] == ["HDD"] and "HDD: not opened (ntfs3): ntfs3 could not be read" in r.text, r.text)
    check("list-not-opened-own-only", "OTHER" not in r.text, r.text)
    # a bogus partition that could not be opened beside one of the same disk that opened: not "not opened" (the
    # disk named by the note, or worked out from the device's name); a note that is not a JSON object is skipped
    json.dump({"uid": me, "name": "BOGUS", "device": "/dev/sdb2", "disk": "sdb", "fs": "vfat", "state": "failed",
               "reason": "r"}, open(os.path.join(NOTES, "sdb2"), "w"))
    json.dump({"uid": me, "name": "BOGUS2", "device": "/dev/sdc", "fs": "vfat", "state": "failed", "reason": "r"},
              open(os.path.join(NOTES, "sdc"), "w"))
    json.dump([1, 2], open(os.path.join(NOTES, "sdz1"), "w"))
    json.dump({"uid": me, "device": ["x"]}, open(os.path.join(NOTES, "sdy1"), "w"))
    r = disk.list_(None)
    check("list-bogus-sibling-hidden", r.ok and "BOGUS" not in r.text and [b["name"] for b in r.data["not_opened"]] == ["HDD"],
          r.text)
    check("disk-of-names", [disk.disk_of(d) for d in ("/dev/sdq7", "/dev/sdq", "/dev/nvme3n1p2", "/dev/mmcblk4p1")]
          == ["sdq", "sdq", "nvme3n1", "mmcblk4"])
    for f in ("sdb2", "sdc", "sdz1", "sdy1"):
        os.unlink(os.path.join(NOTES, f))
    for f in os.listdir(NOTES):
        os.unlink(os.path.join(NOTES, f))
    json.dump({"uid": me, "name": "HDD", "device": "/dev/sdd1", "fs": "ntfs3", "state": "failed", "reason": "r"},
              open(os.path.join(NOTES, "sdd1"), "w"))
    with open(mounts, "w") as f:
        f.write("")
    r = disk.list_(None)
    check("list-only-unopened", r.ok and r.data["disks"] == [] and "HDD: not opened" in r.text, r.text)
    os.unlink(os.path.join(NOTES, "sdd1"))
    check("list-nothing-unchanged", disk.list_(None).text == "No USB or external disk connected.")
    src = open(os.path.join(LIB, "osyr-automount")).read()
    check("never-forces-ntfs", "force" not in src.replace("Never forced", ""), "force option in the helper")


def unplug_cases():
    """The words around unplugging: safe now, not safe (and who holds it), and the phone on a cable (never root)."""
    import subprocess as sp
    root = tempfile.mkdtemp(prefix="osyr-disk-unplug-", dir=TMP)
    mnt = os.path.join(root, "media", "STICK")
    proc = os.path.join(root, "proc")
    os.makedirs(mnt)
    for pid, comm, link in (("11", "mpv", mnt + "/song.mp3"), ("12", "bash", mnt), ("13", "nano", root + "/elsewhere"),
                            ("14", "other", mnt + "x/near")):
        os.makedirs(os.path.join(proc, pid, "fd"))
        open(os.path.join(proc, pid, "comm"), "w").write(comm + "\n")
        os.symlink(link, os.path.join(proc, pid, "fd" if pid != "12" else "", "3" if pid != "12" else "cwd"))
    check("holders-by-name-only", disk.holders(mnt, proc) == ["bash", "mpv"], disk.holders(mnt, proc))
    real_uid = os.getuid
    os.getuid = lambda: real_uid() + 1   # the processes of another person: not listed
    try:
        others = disk.holders(mnt, proc)
    finally:
        os.getuid = real_uid
    check("holders-only-the-callers-own-programs", others == [], others)
    real_mounted, real_run = disk.mounted, sp.run

    class Done:
        def __init__(self, rc, err=""):
            self.returncode, self.stderr, self.stdout = rc, err, ""
    class A:
        name = "STICK"
    try:
        disk.mounted = lambda: [{"name": "STICK", "path": mnt, "device": "/dev/sdq1", "fs": "vfat", "size": "1 GB",
                                 "free": "1 GB", "read_only": False}]
        disk.PROC = proc
        disk.subprocess.run = lambda *a, **k: Done(1, "STICK is in use: close what is using it and try again")
        r = disk.eject(A())
        check("eject-busy-says-who", not r.ok and r.code == "DISK_BUSY" and r.data["in_use_by"] == ["bash", "mpv"]
              and "Do not unplug STICK yet" in r.hint and "bash, mpv" in r.hint and "osyr disk eject STICK" in r.hint,
              (r.code, r.hint, r.data))
        disk.subprocess.run = lambda *a, **k: Done(1, "umount: weird failure")
        r = disk.eject(A())
        check("eject-failed-says-do-not-unplug", r.code == "DISK_EJECT_FAILED" and "Do not unplug STICK" in r.hint, r.hint)
        disk.subprocess.run = lambda *a, **k: Done(0)
        r = disk.eject(A())
        check("eject-ok-says-unplug", r.ok and r.text == "STICK can be unplugged now.", r.text)
    finally:
        disk.mounted, disk.subprocess.run, disk.PROC = real_mounted, real_run, "/proc"
    # the phone on a cable: only with a phone-class interface and no disk
    sysfs = os.path.join(root, "sys")
    dev = os.path.join(sysfs, "bus", "usb", "devices", "1-2:1.0")
    os.makedirs(dev)
    open(os.path.join(dev, "bInterfaceClass"), "w").write("08\n")
    disk.SYSFS = sysfs
    mounts = os.path.join(root, "mounts")
    open(mounts, "w").close()
    real_fake = disk.FAKE_MOUNTS
    disk.FAKE_MOUNTS = mounts
    try:
        check("no-phone-no-mtp-words", "phone" not in disk.list_(None).text and not disk.phone_cable())
        open(os.path.join(dev, "bInterfaceClass"), "w").write("ff\n")
        open(os.path.join(dev, "interface"), "w").write("MTP\n")
        r = disk.list_(None)
        check("phone-cable-said", r.ok and r.data["disks"] == [] and r.text.startswith("No USB or external disk connected.")
              and "phone connected by cable is not a disk" in r.text and "MTP is not supported" in r.text, r.text)
        open(os.path.join(dev, "bInterfaceClass"), "w").write("06\n")
        os.unlink(os.path.join(dev, "interface"))
        check("phone-imaging-class-said", disk.phone_cable())
    finally:
        disk.FAKE_MOUNTS, disk.SYSFS = real_fake, "/sys"


def file_error_cases():
    # an OSError about a file that falls through a command is a plain answer, not INTERNAL_ERROR
    import errno
    import io
    import contextlib
    import json
    from osyr import cli as ocli
    real = disk.list_

    def boom(a):
        raise OSError(errno.EROFS, "Read-only file system", "/mnt/x/info")
    disk.list_ = boom
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ocli.main(["disk", "list", "--json"])
    finally:
        disk.list_ = real
    out = buf.getvalue()
    check("oserror-is-a-plain-answer", '"FILE_ERROR"' in out and "the disk is read-only" in out and "INTERNAL" not in out, out)

    # ...but only about the person's own files: OSYR's own faults stay INTERNAL_ERROR (review of 22 Dec 2026)
    import subprocess as sp
    home = os.path.expanduser("~")

    def missing_program(a):
        sp.run(["osyr-no-such-program-for-the-test"], capture_output=True)

    def raiser(code, name):
        def f(a):
            raise OSError(code, os.strerror(code), name)
        return f
    for name, fn, want in (
            ("missing-program", missing_program, "INTERNAL_ERROR"),
            ("missing-under-usr", raiser(errno.ENOENT, "/usr/share/osyr/help.md"), "INTERNAL_ERROR"),
            ("missing-in-etc", raiser(errno.ENOENT, "/etc/osyr/x.conf"), "INTERNAL_ERROR"),
            ("missing-in-run", raiser(errno.ENOENT, "/run/osyr-disks/sdb1"), "INTERNAL_ERROR"),
            ("missing-in-config-osyr", raiser(errno.ENOENT, os.path.join(home, ".config", "osyr", "x.json")), "INTERNAL_ERROR"),
            ("missing-in-state-osyr", raiser(errno.ENOENT, os.path.join(home, ".local", "state", "osyr", "x")), "INTERNAL_ERROR"),
            ("missing-in-share-osyr", raiser(errno.ENOENT, os.path.join(home, ".local", "share", "osyr", "x")), "INTERNAL_ERROR"),
            ("missing-relative-name", raiser(errno.ENOENT, "x.json"), "INTERNAL_ERROR"),
            ("missing-dotdot-into-usr", raiser(errno.ENOENT, "/home/../usr/share/osyr/x"), "INTERNAL_ERROR"),
            ("no-file-named", raiser(errno.EROFS, None), "INTERNAL_ERROR"),
            ("fd-not-a-name", raiser(errno.EIO, 3), "INTERNAL_ERROR"),
            ("other-errno", raiser(errno.ECONNRESET, "/home/x/y"), "INTERNAL_ERROR"),
            ("missing-person-file", raiser(errno.ENOENT, os.path.join(home, "Documents", "gone.odt")), "FILE_ERROR"),
            ("missing-on-a-stick", raiser(errno.ENOENT, "/media/STICK/a.txt"), "FILE_ERROR"),
            ("config-osyr-lookalike", raiser(errno.ENOENT, os.path.join(home, ".config", "osyrx", "a")), "FILE_ERROR"),
            ("no-permission", raiser(errno.EACCES, os.path.join(home, "x")), "FILE_ERROR"),
            ("full-disk-even-in-osyr-places", raiser(errno.ENOSPC, os.path.join(home, ".local", "state", "osyr", "x")), "FILE_ERROR"),
            ("eio-relative", raiser(errno.EIO, "a.txt"), "FILE_ERROR")):
        disk.list_ = fn
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ocli.main(["disk", "list", "--json"])
        finally:
            disk.list_ = real
        got = json.loads(buf.getvalue()).get("code")
        check(f"file-error-scope {name}", got == want, buf.getvalue()[-300:])


def eject_cases():
    # bob has STICK mounted; alice asking for it gets nothing and bob's disk stays
    mounts = os.path.join(STATE, "mounts")
    reset()
    with open(mounts, "w") as f:
        f.write(f"{MEDIA}/bob/STICK /dev/sdb1\n")
    os.environ["SUDO_UID"] = "1001"
    rc = am.eject("STICK")
    check("eject-not-others-disk", rc == 1 and not [c for c in calls() if c.startswith("umount")], str(calls()))
    os.environ["SUDO_UID"] = "1002"
    open(LOG, "w").close()
    os.makedirs(f"{MEDIA}/bob/STICK", exist_ok=True)
    rc = am.eject("STICK")
    um = [c for c in calls() if c.startswith("umount")]
    check("eject-own-disk", rc == 0 and um == [f"umount {MEDIA}/bob/STICK"], str(calls()))
    check("eject-stops-unit", "systemctl stop osyr-automount@sdb1.service" in calls())
    for bad in ("..", ".hidden", "a/b", "", "-x", "STICK;ls"):
        open(LOG, "w").close()
        check(f"eject-bad-name {bad!r}", am.eject(bad) == 2 and not [c for c in calls() if c.startswith("umount")])
    # not through sudo, root, a stranger: refused
    for uid in (None, "0", "970", "abc", "4242"):
        if uid is None:
            os.environ.pop("SUDO_UID", None)
        else:
            os.environ["SUDO_UID"] = uid
        open(LOG, "w").close()
        check(f"eject-caller {uid!r}", am.eject("STICK") == 2 and not [c for c in calls() if c.startswith("umount")])
    os.environ.pop("SUDO_UID", None)
    # remove (unplugging) only touches what this helper mounted: /run/media/<person>/<name>
    open(os.path.join(STATE, "mountpoint"), "w").write("/home/bob\n")
    open(LOG, "w").close()
    am.remove("sdb1")
    check("remove-not-elsewhere", not [c for c in calls() if c.startswith("umount")], str(calls()))
    open(os.path.join(STATE, "mountpoint"), "w").write(f"{MEDIA}/bob/STICK\n")
    os.makedirs(f"{MEDIA}/bob/STICK", exist_ok=True)
    am.remove("sdb1")
    check("remove-own-mount", [c for c in calls() if c.startswith("umount")] == [f"umount -l {MEDIA}/bob/STICK"], str(calls()))


def listing_cases():
    # 'osyr disk list' shows the caller's folder only
    mounts = os.path.join(TMP, "proc-mounts")
    with open(mounts, "w") as f:
        f.write(f"/dev/sdb1 {MEDIA}/bob/STICK vfat rw 0 0\n/dev/sdc1 {MEDIA}/alice/CARD vfat rw 0 0\n/dev/sda1 / ext4 rw 0 0\n")
    for d in ("bob/STICK", "alice/CARD"):
        os.makedirs(f"{MEDIA}/{d}", exist_ok=True)
    disk.FAKE_MOUNTS = mounts
    disk.BASE = f"{MEDIA}/bob"
    names = [d["name"] for d in disk.mounted()]
    check("list-own-only", names == ["STICK"], str(names))
    disk.BASE = f"{MEDIA}/alice"
    check("list-other-person", [d["name"] for d in disk.mounted()] == ["CARD"])
    src = open(os.path.join(LIB, "osyr", "disk.py")).read()
    check("disk-no-hard-coded-user", '"/run/media/osyr"' not in src)
    # the default folder is the caller's own
    old = os.environ.pop("OSYR_MEDIA", None)
    try:
        spec = importlib.util.spec_from_file_location("osyr.disk_fresh", os.path.join(LIB, "osyr", "disk.py"),
                                                      submodule_search_locations=None)
        m = importlib.util.module_from_spec(spec)
        m.__package__ = "osyr"
        spec.loader.exec_module(m)
        import pwd
        check("disk-base-is-caller", m.BASE == f"/run/media/{pwd.getpwuid(os.getuid()).pw_name}", m.BASE)
    finally:
        if old is not None:
            os.environ["OSYR_MEDIA"] = old


def unit_cases():
    unit = open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "etc", "systemd", "system", "osyr-automount@.service")).read()
    check("unit-waits-for-login", "TimeoutStartSec=infinity" in unit and "Type=oneshot" in unit)
    limits = open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "etc", "security", "limits.d", "osyr-audio.conf")).read()
    rules = [l.split() for l in limits.splitlines() if l.strip() and not l.startswith("#")]
    check("audio-limit-by-people", ["@osyr-people", "-", "nice", "-11"] in rules and not any(r[0] == "@audio" for r in rules), str(rules))
    check("audio-limit-never-realtime", not any("rtprio" in r for r in rules))
    udev = open(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "etc", "udev", "rules.d", "71-osyr-uaccess.rules")).read()
    for subsystem in ("sound", "video4linux", "drm"):
        check(f"uaccess-{subsystem}", f'SUBSYSTEM=="{subsystem}"' in udev and 'TAG+="uaccess"' in udev)
    check("uaccess-no-group-grant", "GROUP=" not in udev and "MODE=" not in udev and "OWNER=" not in udev)


def main():
    seat_cases()
    mount_cases()
    readonly_cases()
    file_error_cases()
    eject_cases()
    unplug_cases()
    listing_cases()
    unit_cases()
    os.chown = real_chown
    print(f"disk cases: {COUNT[0] - len(FAILED)}/{COUNT[0]} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
