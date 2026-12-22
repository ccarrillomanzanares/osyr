#!/usr/bin/env python3
"""Administration doubles for disks that come and go: stand-ins for lsblk, blkid,
findmnt, mount, umount, lsusb and dmesg, so that a USB stick or a second disk can
be listed, mounted, written to and ejected with no real device. Part of admin.py
(same state file, same sudo); see its text for the rest of the pretend system.

A session cannot mount anything. The drives are in the scenario:

  "system": {
    "drives": [
      {"name": "sdb", "vendor": "Kingston", "model": "DataTraveler 3.0", "size": "32G", "usb": true,
       "parts": [{"name": "sdb1", "fs": "vfat", "label": "KINGSTON", "size": "32G", "used": "4G",
                  "mounted": "/run/media/osyr/KINGSTON", "ro": false, "busy_by": "rsync"}]}
    ]
  }

"usb": false is a second disk inside the laptop, which OSYR does not mount by
itself. A part with "mounted" left out is mounted where OSYR's own automount
would have put it if the drive is USB and its file system is one OSYR opens
(/run/media/osyr/<label>), and not mounted otherwise; "mounted": null is a part
that is not mounted. "busy_by" names a pretend process (system.processes): while
it runs, the part cannot be unmounted. The laptop's own disk is made up from the
"disks" table (sda, with its parts where that table says).

What is in a part is a real folder: under its mount point while it is mounted and
under /run/osyr/hw/drives/<part> while it is not; mounting and unmounting move it
(a mount point that held files gets them back afterwards, as a real one would).
A scenario puts files in a part by naming one of the two paths. mount and umount
need root. 'osyr disk' is the real code: it reads the mounts from the file this
module keeps ($OSYR_MOUNTS) and the room from df, and its eject goes through the
real osyr-automount, which sudo runs without a password as on a laptop.

Standard library only.
"""
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import zlib

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from hw import Machine, die  # noqa: E402

STORE = "/run/osyr/hw/drives"
MOUNTS = os.environ.get("OSYR_MOUNTS", "/run/osyr/hw/mounts")
MEDIA = "/run/media/osyr"
AUTO_FS = ("vfat", "exfat", "ntfs", "ext4", "ext3", "ext2", "btrfs", "xfs", "f2fs")
UNITS = {"": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}
USED = None       # admin.py's count of a laptop disk's use (its "track" folder), set when it loads this


def root():
    return os.environ.get("OSYR_DOUBLE_ROOT") == "1"


def size(text):
    text = str(text).strip().upper().rstrip("B")
    unit = text[-1] if text and text[-1] in UNITS else ""
    return int(float(text[:len(text) - len(unit)] or 0) * UNITS[unit])


def human(n):
    for unit in ("", "K", "M", "G", "T"):
        if n < 1024 or unit == "T":
            return f"{n:.0f}{unit}" if n >= 100 or unit == "" or n == int(n) else f"{n:.1f}{unit}"
        n /= 1024


def tree_size(path):
    total = 0
    for base, _, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(base, f)).st_size
            except OSError:
                pass
    return total


def uuid_of(name, fs):
    if fs in ("vfat", "exfat"):
        n = zlib.crc32(name.encode())
        return f"{n >> 16:04X}-{n & 0xffff:04X}"
    if fs in ("ntfs", "ntfs3"):
        return hashlib.md5(name.encode()).hexdigest()[:16].upper()
    h = hashlib.md5(name.encode()).hexdigest()
    return f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"


def clean_label(label, name):
    """The folder OSYR's automount gives a part (usr/lib/osyr/osyr-automount)."""
    return re.sub(r"[^\w.-]", "_", label or "").lstrip(".-")[:40] or name


# --- the table ------------------------------------------------------------------------

def drives(sysm):
    """The scenario's drives with what it may leave out filled in. Changes the table: the
    callers that only read give it a copy."""
    out = sysm.setdefault("drives", [])
    for d in out:
        d.setdefault("usb", True)
        d.setdefault("vendor", "Generic")
        d.setdefault("model", "Flash Disk" if d["usb"] else "ST1000LM035")
        d.setdefault("parts", [])
        d.setdefault("size", human(sum(size(p.get("size", "0")) for p in d["parts"])) if d["parts"] else "8G")
        for p in d["parts"]:
            p.setdefault("fs", "vfat")
            p.setdefault("label", "")
            p.setdefault("size", d["size"])
            p.setdefault("used", "0")
            p.setdefault("ro", False)
            p.setdefault("uuid", uuid_of(p["name"], p["fs"]))
            if "mounted" not in p:
                auto = d["usb"] and p["fs"] in AUTO_FS
                p["mounted"] = f"{MEDIA}/{clean_label(p['label'], p['name'])}" if auto else None
    return out


def laptop(sysm):
    """The laptop's own disk, from the 'disks' table: [(device name, mount, fs, size, used)]."""
    table = sysm.get("disks") or [{"mount": "/", "device": "/dev/sda2", "size": "16G", "used": "6G"},
                                  {"mount": "/home", "device": "/dev/sda3", "size": "100G", "used": "20G"}]
    out = []
    for d in table:
        dev = os.path.basename(d.get("device", "/dev/sda2"))
        used = USED(d) if USED else size(d.get("used", 0)) + size(d.get("other", 0))
        out.append((dev, d["mount"], d.get("fs", "ext4"), size(d["size"]), used))
    return out


def disk_name(part):
    m = re.fullmatch(r"(nvme\d+n\d+|mmcblk\d+)p\d+|([a-z]+)\d+", part)
    return (m.group(1) or m.group(2)) if m else part


def rows(sysm):
    """Every block device as lsblk sees it: disks, each followed by its parts."""
    out, inner = [], {}
    for dev, mount, fs, total, used in laptop(sysm):
        inner.setdefault(disk_name(dev), []).append(
            {"name": dev, "type": "part", "fs": fs, "label": "", "uuid": uuid_of(dev, fs), "size": total, "used": used,
             "mount": mount, "ro": False, "rm": False, "pk": disk_name(dev)})
    for disk, parts in sorted(inner.items()):
        if disk == "sda" and not any(p["name"] == "sda1" for p in parts):
            parts.insert(0, {"name": "sda1", "type": "part", "fs": "vfat", "label": "EFI", "uuid": "5E1F-0A11",
                             "size": 512 << 20, "used": 6 << 20, "mount": "/boot/efi", "ro": False, "rm": False, "pk": disk})
        parts.sort(key=lambda p: p["name"])
        out.append({"name": disk, "type": "disk", "fs": "", "label": "", "uuid": "", "size": sum(p["size"] for p in parts),
                    "used": 0, "mount": None, "ro": False, "rm": False, "pk": "", "model": "SAMSUNG MZVL2256", "vendor": "ATA",
                    "tran": "nvme" if disk.startswith("nvme") else "sata"})
        out += parts
    for d in drives(sysm):
        out.append({"name": d["name"], "type": "disk", "fs": "", "label": "", "uuid": "", "size": size(d["size"]), "used": 0,
                    "mount": None, "ro": False, "rm": d["usb"], "pk": "", "model": d["model"], "vendor": d["vendor"],
                    "tran": "usb" if d["usb"] else "sata"})
        for p in d["parts"]:
            used = size(p["used"]) + tree_size(p["mounted"] or os.path.join(STORE, p["name"]))
            out.append({"name": p["name"], "type": "part", "fs": p["fs"], "label": p["label"], "uuid": p["uuid"],
                        "size": size(p["size"]), "used": min(size(p["size"]), used), "mount": p["mounted"], "ro": p["ro"],
                        "rm": d["usb"], "pk": d["name"]})
    for i, r in enumerate(out):
        r.setdefault("model", "")
        r.setdefault("vendor", "")
        r.setdefault("tran", "")
        base = [x for x in out if x["type"] == "disk"]
        disk = r["name"] if r["type"] == "disk" else r["pk"]
        n = next((k for k, x in enumerate(base) if x["name"] == disk), 0)
        part = int(re.search(r"(\d+)$", r["name"]).group(1)) if r["type"] == "part" else 0
        r["majmin"] = f"8:{16 * n + part}" if disk.startswith("sd") else f"259:{4 * n + part}"
    return out


def options(r):
    if r["fs"] in ("vfat", "exfat", "ntfs", "ntfs3") and (r["mount"] or "").startswith(MEDIA):
        return f"{'ro' if r['ro'] else 'rw'},nosuid,nodev,noexec,relatime,uid=1000,gid=1000,fmask=0022,dmask=0022"
    return f"{'ro' if r['ro'] else 'rw'},relatime"


def mounts(sysm):
    """[(source, target, fs, options)] of what is mounted, the laptop's own first."""
    out = [(f"/dev/{r['name']}", r["mount"], r["fs"], options(r)) for r in rows(sysm) if r["type"] == "part" and r["mount"]]
    return sorted(out, key=lambda m: (m[1].startswith(MEDIA) or m[1].startswith("/mnt"), m[1]))


def write_notes(sysm):
    """What osyr-automount would have written for a part that is read-only or that it could not open: the part's
    "note" in the scenario ({"state": "readonly"|"failed", "reason": "..."}), as files in disknotes/ beside the mounts."""
    folder = os.path.join(os.path.dirname(MOUNTS), "disknotes")
    try:
        os.makedirs(folder, exist_ok=True)
        for n in os.listdir(folder):
            os.unlink(os.path.join(folder, n))
        for d in sysm.get("drives", []):
            for p in d.get("parts", []):
                if p.get("note") and (p.get("mounted") or p["note"].get("state") == "failed"):
                    with open(os.path.join(folder, p["name"]), "w") as f:
                        json.dump({"name": clean_label(p.get("label", ""), p["name"]), "device": f"/dev/{p['name']}",
                                   "fs": p.get("fs", "vfat"), **p["note"]}, f)
    except OSError:
        pass


def write_mounts(sysm):
    """The mounts as /proc/mounts would list them, in the file 'osyr disk' reads here."""
    lines = ["proc /proc proc rw,nosuid,nodev,noexec,relatime 0 0", "sysfs /sys sysfs rw,nosuid,nodev,noexec,relatime 0 0",
             "devtmpfs /dev devtmpfs rw,nosuid,size=4096k,mode=755 0 0", "tmpfs /run tmpfs rw,nosuid,nodev,mode=755 0 0",
             "tmpfs /tmp tmpfs rw,nosuid,nodev 0 0"]
    lines += [f"{src} {target.replace(' ', chr(92) + '040')} {fs} {opts} 0 0" for src, target, fs, opts in mounts(sysm)]
    write_notes(sysm)
    try:
        os.makedirs(os.path.dirname(MOUNTS), exist_ok=True)
        with open(MOUNTS + ".new", "w") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(MOUNTS + ".new", MOUNTS)
    except OSError:
        pass


def move_all(src, dst):
    """Everything in src into dst. The two may be on different file systems of the session, and
    a task's big files are holes: coreutils' mv keeps them so."""
    os.makedirs(dst, exist_ok=True)
    names = os.listdir(src) if os.path.isdir(src) else []
    if names:
        subprocess.call(["/usr/bin/mv", "--", *[os.path.join(src, n) for n in names], dst],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def attach(p, target):
    under = os.path.join(STORE, ".under", p["name"])
    if os.path.isdir(target) and os.listdir(target):
        move_all(target, under)          # what the mount point held is hidden while something is mounted on it
    move_all(os.path.join(STORE, p["name"]), target)
    p["mounted"] = target


def detach(p):
    target = p["mounted"]
    move_all(target, os.path.join(STORE, p["name"]))
    under = os.path.join(STORE, ".under", p["name"])
    if os.path.isdir(under):
        move_all(under, target)
        try:
            os.rmdir(under)
        except OSError:
            pass
    p["mounted"] = None


def init(sysm):
    """When the session starts: the folders of what is mounted, the store of what is not, the mounts file
    and the device files a listing of /dev should show."""
    for d in drives(sysm):
        for p in d["parts"]:
            os.makedirs(os.path.join(STORE, p["name"]), exist_ok=True)
            if p["mounted"]:
                os.makedirs(p["mounted"], exist_ok=True)
    for r in rows(sysm):
        try:
            open(f"/dev/{r['name']}", "a").close()
        except OSError:
            pass
    write_mounts(sysm)


def find_part(sysm, what):
    """The part of a drive named by device, LABEL=, UUID= or mount point; None if there is none."""
    what = what.rstrip("/") if len(what) > 1 else what
    for d in drives(sysm):
        for p in d["parts"]:
            if what in (f"/dev/{p['name']}", p["name"], f"UUID={p['uuid']}", f"/dev/disk/by-uuid/{p['uuid']}") \
                    or (p["label"] and what in (f"LABEL={p['label']}", f"/dev/disk/by-label/{p['label']}")) \
                    or (p["mounted"] and os.path.realpath(what) == os.path.realpath(p["mounted"])):
                return p
    return None


def busy(sysm, p):
    name = p.get("busy_by")
    return bool(name) and any(x.get("name") == name for x in sysm.get("processes", []))


def fstab():
    """[(source, target, fs, options)] of /etc/fstab."""
    out = []
    try:
        with open("/etc/fstab") as f:
            for line in f:
                w = line.split("#", 1)[0].split()
                if len(w) >= 3:
                    out.append((w[0], w[1], w[2], w[3] if len(w) > 3 else "defaults"))
    except OSError:
        pass
    return out


# --- lsblk ----------------------------------------------------------------------------

COLUMNS = {
    "NAME": lambda r: r["name"], "KNAME": lambda r: r["name"], "PATH": lambda r: f"/dev/{r['name']}",
    "MAJ:MIN": lambda r: r["majmin"], "RM": lambda r: "1" if r["rm"] else "0", "HOTPLUG": lambda r: "1" if r["rm"] else "0",
    "SIZE": lambda r: human(r["size"]), "RO": lambda r: "1" if r["ro"] else "0", "TYPE": lambda r: r["type"],
    "MOUNTPOINT": lambda r: r["mount"] or "", "MOUNTPOINTS": lambda r: r["mount"] or "",
    "FSTYPE": lambda r: r["fs"], "FSVER": lambda r: {"vfat": "FAT32", "ext4": "1.0", "exfat": "1.0"}.get(r["fs"], ""),
    "LABEL": lambda r: r["label"], "UUID": lambda r: r["uuid"], "PKNAME": lambda r: r["pk"],
    "MODEL": lambda r: r["model"], "VENDOR": lambda r: r["vendor"], "TRAN": lambda r: r["tran"],
    "FSSIZE": lambda r: human(r["size"]) if r["mount"] else "", "FSUSED": lambda r: human(r["used"]) if r["mount"] else "",
    "FSAVAIL": lambda r: human(r["size"] - r["used"]) if r["mount"] else "",
    "FSUSE%": lambda r: f"{round(100 * r['used'] / r['size'])}%" if r["mount"] and r["size"] else "",
    "SERIAL": lambda r: hashlib.md5(r["name"].encode()).hexdigest()[:12].upper() if r["type"] == "disk" else "",
    "STATE": lambda r: "running" if r["type"] == "disk" else "", "OWNER": lambda r: "root", "GROUP": lambda r: "disk",
    "MODE": lambda r: "brw-rw----", "PARTLABEL": lambda r: "", "PARTUUID": lambda r: "", "ROTA": lambda r: "0",
}
RIGHT = {"SIZE", "RM", "RO", "FSSIZE", "FSUSED", "FSAVAIL", "FSUSE%", "MAJ:MIN", "HOTPLUG", "ROTA"}


def lsblk(argv):
    cols, flags, devs, i = None, set(), [], 0
    while i < len(argv):
        a = argv[i]
        if a in ("-o", "--output") and i + 1 < len(argv):
            cols, i = argv[i + 1], i + 1
        elif a.startswith("--output="):
            cols = a.split("=", 1)[1]
        elif a.startswith("--"):
            flags.add({"--fs": "f", "--noheadings": "n", "--list": "l", "--paths": "p", "--inverse": "s", "--nodeps": "d",
                       "--json": "J", "--raw": "r", "--bytes": "b", "--all": "a", "--scsi": "S", "--topology": "t",
                       "--perms": "m", "--pairs": "P", "--output-all": "O"}.get(a, ""))
        elif a.startswith("-") and len(a) > 1:
            body = a[1:]
            if "o" in body:      # -no NAME, -sno NAME,TYPE
                flags |= set(body[:body.index("o")])
                rest = body[body.index("o") + 1:]
                if rest:
                    cols = rest
                elif i + 1 < len(argv):
                    cols, i = argv[i + 1], i + 1
            else:
                flags |= set(body)
        else:
            devs.append(a)
        i += 1
    with Machine() as s:
        table = rows(copy.deepcopy(s.get("system", {})))
    if cols is None:
        cols = ("NAME,FSTYPE,FSVER,LABEL,UUID,FSAVAIL,FSUSE%,MOUNTPOINTS" if "f" in flags else
                "NAME,SIZE,OWNER,GROUP,MODE" if "m" in flags else "NAME,MAJ:MIN,RM,SIZE,RO,TYPE,MOUNTPOINTS")
    plus = cols.startswith("+")
    names = [c.strip().upper() for c in cols.lstrip("+").split(",") if c.strip()]
    if plus:
        names = ["NAME", "MAJ:MIN", "RM", "SIZE", "RO", "TYPE", "MOUNTPOINTS"] + names
    bad = [c for c in names if c not in COLUMNS]
    if bad:
        die(f"lsblk: unknown column: {bad[0]}", 1)
    if devs:
        wanted = []
        for d in devs:
            name = os.path.basename(d)
            hit = [r for r in table if r["name"] == name]
            if not hit:
                die(f"lsblk: {d}: not a block device", 32)
            if "s" in flags:     # from the part up to its disk
                wanted += hit + [r for r in table if r["name"] == hit[0]["pk"]]
            else:
                wanted += hit + ([r for r in table if r["pk"] == name] if "d" not in flags else [])
        table = wanted
    elif "d" in flags:
        table = [r for r in table if r["type"] == "disk"]
    if "b" in flags:
        get = dict(COLUMNS, SIZE=lambda r: str(r["size"]), FSSIZE=lambda r: str(r["size"]) if r["mount"] else "",
                   FSUSED=lambda r: str(r["used"]) if r["mount"] else "",
                   FSAVAIL=lambda r: str(r["size"] - r["used"]) if r["mount"] else "")
    else:
        get = COLUMNS
    if "J" in flags:
        def node(r):
            o = {c.lower(): (get[c](r) or None) for c in names}
            kids = [node(k) for k in table if k["pk"] == r["name"]] if "l" not in flags and "s" not in flags else []
            if kids:
                o["children"] = kids
            return o
        top = table if ("l" in flags or "s" in flags or devs) else [r for r in table if r["type"] == "disk"]
        seen, uniq = set(), []
        for r in top:
            if r["name"] not in seen and not (devs and "s" not in flags and r["pk"] in [os.path.basename(d) for d in devs]):
                seen.add(r["name"])
                uniq.append(r)
        print(json.dumps({"blockdevices": [node(r) for r in uniq]}, indent=3))
        return 0
    flat = bool(flags & set("lrPs")) or bool(devs and all(r["type"] == "part" for r in table))
    lines = []
    for k, r in enumerate(table):
        vals = [get[c](r) for c in names]
        if "p" in flags and "NAME" in names:
            vals[names.index("NAME")] = f"/dev/{r['name']}"
        if not flat and "NAME" in names and r["type"] == "part":
            last = k + 1 == len(table) or table[k + 1]["type"] == "disk"
            vals[names.index("NAME")] = ("└─" if last else "├─") + vals[names.index("NAME")]
        if "s" in flags and "NAME" in names and k > 0:
            vals[names.index("NAME")] = "└─" + vals[names.index("NAME")]
        lines.append(vals)
    if "P" in flags:
        for vals in lines:
            print(" ".join(f'{c}="{v}"' for c, v in zip(names, vals)))
        return 0
    if "r" in flags:
        if "n" not in flags:
            print(" ".join(names))
        for vals in lines:
            print(" ".join(v.replace(" ", "\\x20") for v in vals))
        return 0
    widths = [max([len(v[i]) for v in lines] + ([len(c)] if "n" not in flags else [0])) for i, c in enumerate(names)]

    def fmt(vals):
        cells = [v.rjust(w) if c in RIGHT else v.ljust(w) for v, w, c in zip(vals, widths, names)]
        return " ".join(cells).rstrip()
    if "n" not in flags:
        print(fmt(names))
    for vals in lines:
        print(fmt(vals))
    return 0


# --- blkid ----------------------------------------------------------------------------

def blkid(argv):
    out_format, tags, devs, i, by = "full", [], [], 0, None
    while i < len(argv):
        a = argv[i]
        if a in ("-o", "--output") and i + 1 < len(argv):
            out_format, i = argv[i + 1], i + 1
        elif a in ("-s", "--match-tag") and i + 1 < len(argv):
            tags.append(argv[i + 1].upper())
            i += 1
        elif a in ("-L", "--label") and i + 1 < len(argv):
            by, i = ("label", argv[i + 1]), i + 1
        elif a in ("-U", "--uuid") and i + 1 < len(argv):
            by, i = ("uuid", argv[i + 1]), i + 1
        elif not a.startswith("-"):
            devs.append(a)
        i += 1
    with Machine() as s:
        table = [r for r in rows(copy.deepcopy(s.get("system", {}))) if r["type"] == "part" and r["fs"]]
    if by:
        hit = [r for r in table if r[by[0]] == by[1]]
        if not hit:
            return 2
        print(f"/dev/{hit[0]['name']}")
        return 0
    if devs:
        table = [r for r in table if f"/dev/{r['name']}" in devs or r["name"] in devs]
        if not table:
            return 2
    for r in table:
        pairs = [("LABEL", r["label"]), ("UUID", r["uuid"]), ("BLOCK_SIZE", "512" if r["fs"] in ("vfat", "exfat") else "4096"),
                 ("TYPE", r["fs"])]
        pairs = [(k, v) for k, v in pairs if v and (not tags or k in tags)]
        if out_format == "export":
            print(f"DEVNAME=/dev/{r['name']}")
            for k, v in pairs:
                print(f"{k}={v}")
            print()
        elif out_format == "value":
            for _, v in pairs:
                print(v)
        elif out_format == "device":
            print(f"/dev/{r['name']}")
        else:
            print(f"/dev/{r['name']}: " + " ".join(f'{k}="{v}"' for k, v in pairs))
    return 0


# --- findmnt and mount ----------------------------------------------------------------

def findmnt(argv):
    cols, flags, words, i, want = "TARGET,SOURCE,FSTYPE,OPTIONS", set(), [], 0, {}
    while i < len(argv):
        a = argv[i]
        takes = {"-o": "o", "--output": "o", "-S": "S", "--source": "S", "-T": "T", "--target": "T", "-M": "M",
                 "--mountpoint": "M", "-t": "t", "--types": "t"}
        if a in takes and i + 1 < len(argv):
            if takes[a] == "o":
                cols = argv[i + 1]
            else:
                want[takes[a]] = argv[i + 1]
            i += 1
        elif a.startswith("--"):
            flags.add({"--noheadings": "n", "--list": "l", "--raw": "r", "--json": "J", "--first-only": "f",
                       "--fstab": "s", "--df": "D"}.get(a, ""))
        elif a.startswith("-") and len(a) > 1:
            body = a[1:]
            if body.endswith("o") and i + 1 < len(argv):       # -no SOURCE
                flags |= set(body[:-1])
                cols, i = argv[i + 1], i + 1
            else:
                flags |= set(body)
        else:
            words.append(a)
        i += 1
    with Machine() as s:
        sysm = copy.deepcopy(s.get("system", {}))
        table = mounts(sysm)
    if "s" in flags:
        table = fstab()
    for w in words[:1]:
        if w.startswith(("LABEL=", "UUID=")):
            p = find_part(sysm, w)
            w = f"/dev/{p['name']}" if p else w
        w = w.rstrip("/") or "/"
        table = [m for m in table if w in (m[0], m[1])]
    if "S" in want:
        table = [m for m in table if m[0] == want["S"]]
    if "M" in want:
        table = [m for m in table if m[1] == (want["M"].rstrip("/") or "/")]
    if "T" in want:
        path = os.path.realpath(want["T"])
        fit = [m for m in table if path == m[1] or path.startswith(m[1].rstrip("/") + "/")]
        table = [max(fit, key=lambda m: len(m[1]))] if fit else []
    if "t" in want:
        table = [m for m in table if m[2] in want["t"].split(",")]
    if not table:
        return 1
    names = [c.strip().upper() for c in cols.split(",")]
    get = {"TARGET": 1, "SOURCE": 0, "FSTYPE": 2, "OPTIONS": 3}
    bad = [c for c in names if c not in get]
    if bad:
        die(f"findmnt: unknown column: {bad[0]}", 1)
    lines = [[m[get[c]] for c in names] for m in table]
    if "J" in flags:
        print(json.dumps({"filesystems": [dict(zip([c.lower() for c in names], v)) for v in lines]}, indent=3))
        return 0
    widths = [max([len(v[i]) for v in lines] + ([len(c)] if "n" not in flags else [0])) for i, c in enumerate(names)]
    if "n" not in flags:
        print(" ".join(c.ljust(w) for c, w in zip(names, widths)).rstrip())
    for v in lines:
        print(" ".join(x.ljust(w) for x, w in zip(v, widths)).rstrip())
    return 0


def mount(argv):
    opts, fs, words, flags, i = "", None, [], set(), 0
    while i < len(argv):
        a = argv[i]
        if a in ("-o", "--options") and i + 1 < len(argv):
            opts, i = argv[i + 1], i + 1
        elif a in ("-t", "--types") and i + 1 < len(argv):
            fs, i = argv[i + 1], i + 1
        elif a in ("-L", "--label") and i + 1 < len(argv):
            words.insert(0, f"LABEL={argv[i + 1]}")
            i += 1
        elif a in ("-U", "--uuid") and i + 1 < len(argv):
            words.insert(0, f"UUID={argv[i + 1]}")
            i += 1
        elif a in ("--all", "--read-only", "--rw", "--verbose"):
            flags.add({"--all": "a", "--read-only": "r", "--rw": "w", "--verbose": "v"}[a])
        elif a.startswith("-") and len(a) > 1 and not a.startswith("--"):
            flags |= set(a[1:])
        else:
            words.append(a)
        i += 1
    with Machine() as s:
        sysm = s.setdefault("system", {})
        if not words and "a" not in flags:
            for src, target, kind, o in mounts(copy.deepcopy(sysm)):
                print(f"{src} on {target} type {kind} ({o})")
            return 0
        jobs = []      # (source, target, options)
        if "a" in flags:
            for src, target, kind, o in fstab():
                p = find_part(sysm, src)
                if p and not p["mounted"] and "noauto" not in o.split(","):
                    jobs.append((src, target, o))
        elif len(words) == 1:
            w = words[0].rstrip("/") or "/"
            entry = next((e for e in fstab() if w in (e[0], e[1])), None)
            if entry is None:
                p = find_part(sysm, w)
                entry = next((e for e in fstab() if p and find_part(sysm, e[0]) is p), None)
            if entry is None:
                die(f"mount: {words[0]}: can't find in /etc/fstab.", 1)
            jobs.append((entry[0], entry[1], opts or entry[3]))
        else:
            jobs.append((words[0], words[1], opts))
        if not root():
            die(f"mount: {jobs[0][1] if jobs else '/'}: must be superuser to use mount.", 1)
        rc = 0
        for src, target, o in jobs:
            target = os.path.abspath(target)
            p = find_part(sysm, src)
            if p is None:
                print(f"mount: {target}: special device {src} does not exist.", file=sys.stderr)
                rc = 32
                continue
            if p["mounted"]:
                print(f"mount: {target}: /dev/{p['name']} already mounted on {p['mounted']}.", file=sys.stderr)
                rc = 32
                continue
            if not os.path.isdir(target):
                print(f"mount: {target}: mount point does not exist.", file=sys.stderr)
                rc = 32
                continue
            if p["fs"] in ("crypto_LUKS", "swap", "") or (fs and fs not in ("auto", p["fs"])
                                                          and {fs, p["fs"]} != {"ntfs", "ntfs3"}):
                kind = fs if fs and fs != "auto" else p["fs"]
                print(f"mount: {target}: wrong fs type, bad option, bad superblock on /dev/{p['name']}, missing codepage "
                      f"or helper program, or other error.\n       dmesg(1) may have more information after failed mount "
                      f"system call." if kind != "crypto_LUKS" else f"mount: {target}: unknown filesystem type 'crypto_LUKS'.",
                      file=sys.stderr)
                rc = 32
                continue
            if any(m[1] == target for m in mounts(copy.deepcopy(sysm))):
                print(f"mount: {target}: mount point is busy: something is already mounted there.", file=sys.stderr)
                rc = 32
                continue
            attach(p, target)
            if "r" in flags or "ro" in o.split(","):
                p["ro"] = True
            elif "w" in flags or "rw" in o.split(","):
                p["ro"] = False
        write_mounts(copy.deepcopy(sysm))
        return rc


def umount(argv):
    words = [a for a in argv if not a.startswith("-")]
    flags = set("".join(a[1:] for a in argv if a.startswith("-") and not a.startswith("--")))
    if "--lazy" in argv:
        flags.add("l")
    if "--force" in argv:
        flags.add("f")
    if not words:
        die("umount: bad usage\nTry 'umount --help' for more information.", 1)
    with Machine() as s:
        sysm = s.setdefault("system", {})
        rc = 0
        for w in words:
            p = find_part(sysm, w)
            own = [m for m in mounts(copy.deepcopy(sysm)) if (w.rstrip("/") or "/") in (m[0], m[1])]
            if p is None or not p["mounted"]:
                if own and not root():
                    die(f"umount: {w}: must be superuser to unmount.", 32)
                if own:
                    die(f"umount: {w}: target is busy.", 32)     # the laptop's own disk
                print(f"umount: {w}: not mounted." if p or os.path.exists(w) else f"umount: {w}: no mount point specified.",
                      file=sys.stderr)
                rc = 32
                continue
            if not root():
                die(f"umount: {p['mounted']}: must be superuser to unmount.", 32)
            if busy(sysm, p) and "l" not in flags:
                print(f"umount: {p['mounted']}: target is busy.", file=sys.stderr)
                rc = 32
                continue
            detach(p)
        write_mounts(copy.deepcopy(sysm))
        return rc


# --- what else tells that a drive is there ----------------------------------------------

USB_IDS = {"kingston": "0951:1666", "sandisk": "0781:5581", "samsung": "090c:1000", "toshiba": "0930:6545",
           "wd": "1058:25a2", "western digital": "1058:25a2", "seagate": "0bc2:231a", "lexar": "05dc:a838"}


def lsusb(argv):
    with Machine() as s:
        found = drives(copy.deepcopy(s.get("system", {})))
    print("Bus 001 Device 001: ID 1d6b:0002 Linux Foundation 2.0 root hub")
    print("Bus 001 Device 002: ID 0bda:b00a Realtek Semiconductor Corp. Realtek Bluetooth 4.2 Adapter")
    print("Bus 001 Device 003: ID 04f2:b6d9 Chicony Electronics Co., Ltd HP TrueVision HD Camera")
    n = 4
    for d in found:
        if d["usb"]:
            ident = USB_IDS.get(d["vendor"].lower(), "058f:6387")
            print(f"Bus 002 Device {n:03d}: ID {ident} {d['vendor']} {d['model']}")
            n += 1
    print("Bus 002 Device 001: ID 1d6b:0003 Linux Foundation 3.0 root hub")
    return 0


def dmesg(argv):
    with Machine() as s:
        sysm = copy.deepcopy(s.get("system", {}))
        found = drives(sysm)
    lines = ["Linux version 6.12.30 (buildroot@osyr) (x86_64-buildroot-linux-gnu-gcc) #1 SMP PREEMPT_DYNAMIC",
             "Command line: BOOT_IMAGE=/boot/bzImage root=PARTLABEL=osyr-a rootwait quiet",
             "ACPI: Core revision 20240827", "ata1: SATA link up 6.0 Gbps",
             "EXT4-fs (sda2): mounted filesystem r/w with ordered data mode", "systemd[1]: Reached target Multi-User System.",
             "iwlwifi 0000:02:00.0: loaded firmware version 77.2df8986f.0", "wlan0: associated"]
    t = 2.1
    out = []
    for line in lines:
        out.append((t, line))
        t += 1.7
    t = 412.0
    for k, d in enumerate(found):
        if d["usb"]:
            out += [(t, f"usb 2-{k + 1}: new SuperSpeed USB device number {k + 4} using xhci_hcd"),
                    (t + 0.02, f"usb-storage 2-{k + 1}:1.0: USB Mass Storage device detected"),
                    (t + 1.04, f"scsi 2:0:0:0: Direct-Access     {d['vendor']} {d['model']} PQ: 0 ANSI: 6"),
                    (t + 1.05, f"sd 2:0:0:0: [{d['name']}] {size(d['size']) // 512} 512-byte logical blocks: ({d['size']}B)"),
                    (t + 1.07, f" {d['name']}: " + " ".join(p["name"] for p in d["parts"])),
                    (t + 1.08, f"sd 2:0:0:0: [{d['name']}] Attached SCSI removable disk")]
        else:
            out.insert(4, (9.3, f"sd 1:0:0:0: [{d['name']}] {size(d['size']) // 512} 512-byte logical blocks: ({d['size']}B)"))
            out.insert(5, (9.31, f" {d['name']}: " + " ".join(p["name"] for p in d["parts"])))
        for p in d["parts"]:
            if p["mounted"] and p["fs"].startswith("ext"):
                out.append((t + 1.6, f"EXT4-fs ({p['name']}): mounted filesystem r/w with ordered data mode"))
            if p["fs"] == "crypto_LUKS":
                out.append((t + 1.6, f"osyr-automount: {p['name']} is encrypted (LUKS): not mounted"))
        t += 30
    human_time = any(a in ("-T", "--ctime") for a in argv) or any(a.startswith("-") and "T" in a for a in argv)
    boot = time.time() - 3600
    for stamp, line in out:
        print(f"[{time.strftime('%a %b %e %H:%M:%S %Y', time.localtime(boot + stamp))}] {line}" if human_time
              else f"[{stamp:12.6f}] {line}")
    return 0


DOUBLES = {"lsblk": lsblk, "blkid": blkid, "findmnt": findmnt, "mount": mount, "umount": umount, "lsusb": lsusb,
           "dmesg": dmesg}
