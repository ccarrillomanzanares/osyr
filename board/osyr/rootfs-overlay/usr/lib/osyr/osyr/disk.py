"""osyr disk — connected USB sticks, SD cards and external disks (osyr-automount).

They are mounted by themselves on plugging in, for the person on screen, at /run/media/<that person>/<name>.
Each person lists and ejects only their own. Before removing them, "osyr disk eject <name>" finishes writing and
unmounts them (with passwordless sudo, only for that: /etc/sudoers.d/zz-osyr-disk; the helper checks the disk is
under the caller's own folder).
"""
import json
import os
import pwd
import re
import shutil
import subprocess

from . import security
from .result import Result, fail

def _me():
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        return str(os.getuid())


BASE = os.environ.get("OSYR_MEDIA") or f"/run/media/{_me()}"   # the caller's own folder
HELPER = "/usr/lib/osyr/osyr-automount"
FAKE_MOUNTS = os.environ.get("OSYR_MOUNTS")   # a file to read instead of /proc/mounts (tests/doubles/disks.py)
# What osyr-automount wrote about disks it opened read-only or could not open (the tests' doubles keep theirs beside the mounts file)
NOTES = os.environ.get("OSYR_DISK_NOTES") or (os.path.join(os.path.dirname(FAKE_MOUNTS), "disknotes") if FAKE_MOUNTS
                                              else "/run/osyr-disks")


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def room(mnt):
    """(size, free) of what is mounted there, as text; "?" for a disk pulled out without ejecting
    (the mount is still listed, the disk is not)."""
    if FAKE_MOUNTS:      # the tests: the disks are doubles, and so is the df that knows their size
        try:
            w = subprocess.run(["df", "-Pk", mnt], capture_output=True, text=True, timeout=10).stdout.splitlines()[-1].split()
            return human(int(w[1]) * 1024), human(int(w[3]) * 1024)
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            return "?", "?"
    try:
        u = shutil.disk_usage(mnt)
        return human(u.total), human(u.free)
    except OSError:
        return "?", "?"


def notes():
    """What osyr-automount recorded about this person's disks: {device: note}. Only their own (by uid)."""
    out = {}
    try:
        names = os.listdir(NOTES)
    except OSError:
        return out
    for n in names:
        if n.startswith("."):
            continue
        try:
            with open(os.path.join(NOTES, n)) as f:
                note = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(note, dict) or not isinstance(note.get("device"), str) or not note["device"]:
            continue
        if note.get("uid") == os.getuid() or (FAKE_MOUNTS and "uid" not in note):
            out[note["device"]] = note
    return out


def disk_of(dev):
    """The whole disk a device belongs to ("sdb" for /dev/sdb1 and /dev/sdb, "nvme0n1" for /dev/nvme0n1p2): read from
    /sys when it knows the device, else from the name."""
    name = os.path.basename(str(dev or ""))
    try:
        if os.path.exists(f"/sys/class/block/{name}/partition"):
            return os.path.basename(os.path.dirname(os.path.realpath(f"/sys/class/block/{name}")))
    except OSError:
        pass
    m = re.fullmatch(r"((?:nvme\d+n\d+)|(?:mmcblk\d+)|(?:loop\d+))p\d+|([a-z]+)\d+", name)
    return (m.group(1) or m.group(2)) if m else name


def mounted():
    out = []
    note = notes()
    for line in open(FAKE_MOUNTS or "/proc/mounts"):
        w = line.split()
        src, mnt, fs = w[:3]
        if mnt.startswith(BASE + "/"):
            size, free = room(mnt)
            ro = len(w) > 3 and "ro" in w[3].split(",")
            d = {"name": os.path.basename(mnt), "path": mnt, "device": src, "fs": fs,
                 "size": size, "free": free, "read_only": ro}
            if ro and note.get(src, {}).get("reason"):
                d["reason"] = note[src]["reason"]
            out.append(d)
    return out


def unopened(open_devices):
    """Disks the person has plugged in that could not be opened, with the reason: [{name, device, fs, reason}]. A
    partition that failed beside one of the same disk that opened is left out: a USB stick without a partition table
    sometimes shows a bogus partition that cannot be mounted, and the stick itself is open."""
    open_disks = {disk_of(d) for d in open_devices}
    return [{"name": n.get("name", ""), "device": dev, "fs": n.get("fs", ""), "reason": n.get("reason", "")}
            for dev, n in sorted(notes().items()) if n.get("state") == "failed" and dev not in open_devices
            and (n.get("disk") if isinstance(n.get("disk"), str) and n.get("disk") else disk_of(dev)) not in open_disks]


def line(d):
    ro = ", read-only" if d.get("read_only") else ""
    text = f'{d["name"]}: {d["path"]} ({d["fs"]}{ro}, {d["free"]} free of {d["size"]})'
    return text + (f' - read-only because {d["reason"]}' if d.get("reason") else "")


SYSFS = os.environ.get("OSYR_SYSFS", "/sys")
PROC = os.environ.get("OSYR_PROC", "/proc")


def phone_cable():
    """True when a USB device that looks like a phone (or a camera) in its file-transfer mode is connected: an
    interface of the imaging class (06: PTP, and most MTP phones) or a vendor interface that names itself MTP. Read
    from /sys, as the person; nothing is run."""
    try:
        names = os.listdir(os.path.join(SYSFS, "bus", "usb", "devices"))
    except OSError:
        return False
    for n in names:
        base = os.path.join(SYSFS, "bus", "usb", "devices", n)
        try:
            cls = open(os.path.join(base, "bInterfaceClass")).read().strip().lower()
        except OSError:
            continue
        if cls == "06":
            return True
        if cls == "ff":
            try:
                if "mtp" in open(os.path.join(base, "interface")).read().lower():
                    return True
            except OSError:
                pass
    return False


def holders(path, proc=None):
    """The names of the person's own programs that have a file open under path, or whose folder it is: [name].
    Read from /proc (a person sees only their own processes' files); names only, never their arguments."""
    found = set()
    proc = proc or PROC
    try:
        pids = [n for n in os.listdir(proc) if n.isdigit() and int(n) != os.getpid()]
    except OSError:
        return []
    for pid in pids:
        base = os.path.join(proc, pid)
        try:
            if os.stat(base).st_uid != os.getuid():   # only the caller's own programs (another person's /proc entries may be readable)
                continue
        except OSError:
            continue
        links = [os.path.join(base, "cwd")]
        try:
            links += [os.path.join(base, "fd", f) for f in os.listdir(os.path.join(base, "fd"))]
        except OSError:
            pass
        for link in links:
            try:
                t = os.readlink(link)
            except OSError:
                continue
            if t == path or t.startswith(path + "/"):
                try:
                    found.add(open(os.path.join(base, "comm")).read().strip() or pid)
                except OSError:
                    found.add("a program")
                break
    return sorted(found)


def list_(args):
    ds = mounted()
    bad = unopened({d["device"] for d in ds})
    if not ds and not bad:
        text = "No USB or external disk connected."
        if phone_cable():
            text += (" A phone connected by cable is not a disk: OSYR cannot open phones that way (MTP is not "
                     "supported). Use osyr share to send files to or from the phone over the wifi, or a USB stick.")
        return Result(True, "OK", {"disks": []}, text=text)
    lines = [line(d) for d in ds]
    lines += [f'{b["name"]}: not opened ({b["fs"]}): {b["reason"]}' for b in bad]
    data = {"disks": ds}
    if bad:
        data["not_opened"] = bad
    return Result(True, "OK", data, text="\n".join(lines))


def eject(args):
    here = {d["name"]: d for d in mounted()}
    if args.name not in here:
        return fail("DISK_NOT_CONNECTED", "Run: osyr disk list", {"name": args.name})
    p = subprocess.run([security.SUDO, "-n", HELPER, "eject", args.name], capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        if "in use" in p.stderr:
            who = holders(here[args.name]["path"])
            by = f" by {', '.join(who)}" if who else ""
            return fail("DISK_BUSY", f"Do not unplug {args.name} yet: it is still in use{by}. Close "
                        f"{'it' if len(who) == 1 else 'them' if who else 'the files and windows that use it'}, then "
                        f"run: osyr disk eject {args.name}",
                        {"name": args.name, "in_use_by": who, "error": p.stderr.strip()[-200:]})
        return fail("DISK_EJECT_FAILED", f"Do not unplug {args.name}: it was not closed. Try again: "
                    f"osyr disk eject {args.name}", {"name": args.name, "error": p.stderr.strip()[-200:]})
    return Result(True, "OK", {"name": args.name},
                  text=f"{args.name} can be unplugged now.")


def register(sub):
    p = sub.add_parser("disk", help="USB sticks and external disks")
    s = p.add_subparsers(dest="action", required=True)
    s.add_parser("list", help="connected USB sticks and external disks").set_defaults(func=list_)
    e = s.add_parser("eject", help="finish writing and unmount, to unplug it safely")
    e.add_argument("name")
    e.set_defaults(func=eject)
