"""growroot — on the USB stick (or the OVA's disk) the system's partition takes the whole device.

osyr.img holds a 64 MiB ESP and a 7 GiB root, and on the stick the user's home folder (and the
box, `~/.local/share/containers`) lives inside that root. Written to a 32 or 64 GB stick, the rest
of the stick was never used: the box ran out of room (BOX_DISK_FULL, 8 Dec 2026). At every start,
osyr-growroot.service (root) grows partition 2 to the end of the device and then its ext4,
while it is mounted (the kernel grows ext4 online). Nothing is moved and nothing is copied: the
partition keeps its start and only its end moves, into space no partition uses.

It does nothing unless all of this holds, so it never touches an installed disk or another one:
  - / is partition 2 of a disk whose table is MBR with the image's own id (0xa105a105: the
    installer gives every disk a random one) and exactly two partitions, the ESP (type ef) first
    and the root (type 83) last;
  - there is no /etc/osyr/install.conf (written by osyr-install on an installed root);
  - the device has at least 64 MiB more than the partition (never shrinks; a second start finds
    nothing to do);
  - the device does not repeat itself: its first 4 KiB, read again at 8, 16, 32 GiB... up to
    its size, never come back (a fake-capacity stick wraps past its real end; only read).
Each step looks at what is there, not at a flag, so a start that was cut short is finished by the
next one: the table written but the kernel not told (it reads the table at the next start), or
the kernel told but the filesystem not grown.

Its trace is the journal (docs/TRACES.md): one line saying what it found and what it did, or why
it did nothing; a failure ends the unit with an error (systemd-failed.txt in the report).
"""
import ctypes
import fcntl
import json
import mmap
import os
import re
import struct
import subprocess

USB_DISK_ID = 0xA105A105        # board/osyr/genimage.cfg: disk-signature
INSTALL_INFO = os.environ.get("OSYR_INSTALL_INFO", "/etc/osyr/install.conf")  # (tests)
SYS_BLOCK = os.environ.get("OSYR_SYS_BLOCK", "/sys/class/block")              # (tests)
MiB = 1024 * 1024
MIN_GAIN = 64 * MiB             # less than this is not worth a new partition table
MBR_MAX = 2 ** 32 - 1           # an MBR entry's start and size are 32-bit sector counts

BLKPG = 0x1269                  # _IO(0x12, 105)
BLKPG_RESIZE_PARTITION = 3


class GrowError(Exception):
    pass


def gib(n):
    return f"{n / 1024 ** 3:.1f} GiB"


def plan(table, disk_bytes, partno, kernel_bytes, fs_bytes, installed=False):
    """What to do, from what is there (no I/O). Returns (steps, why):
    steps is a list of ("table", start, new_size) in sectors, ("kernel", start_bytes, bytes)
    and ("fs",), in that order; empty with `why` saying why there is nothing to do."""
    if installed:
        return [], "an installed disk (install.conf): its partitions are the installer's"
    if table.get("label") != "dos":
        return [], f"not the image's table ({table.get('label')})"
    try:
        ident = int(str(table.get("id", "0")), 16)
    except ValueError:
        ident = 0
    if ident != USB_DISK_ID:
        return [], f"not the image's disk id ({table.get('id')})"
    parts = sorted(table.get("partitions") or [], key=lambda p: int(p["start"]))
    if len(parts) != 2 or partno != 2:
        return [], f"{len(parts)} partitions, root is number {partno}: not the image's layout"
    esp, root = parts
    if str(esp.get("type")).lower() != "ef" or str(root.get("type")).lower() != "83" \
            or not str(root.get("node", "")).endswith("2"):
        return [], "the partitions are not the image's (ESP, then root)"
    ss = int(table.get("sectorsize", 512))
    start, size = int(root["start"]), int(root["size"])
    align = max(1, MiB // ss)
    end = min(disk_bytes // ss, MBR_MAX)          # first sector past the usable space
    new_size = min((end // align) * align - start, (MBR_MAX // align) * align)
    if start + size > disk_bytes // ss:
        return [], (f"the partition ends past the end of the device ({gib((start + size) * ss)} "
                    f"on {gib(disk_bytes)}): left as it is")
    steps = []
    target = size
    if (new_size - size) * ss >= MIN_GAIN:
        steps.append(("table", start, new_size))
        target = new_size
    if kernel_bytes < target * ss:
        steps.append(("kernel", start * ss, target * ss))
    # resize2fs grows it to what the kernel says the partition is (after the step above)
    if fs_bytes + MiB <= target * ss:
        steps.append(("fs",))
    if not steps:
        return [], f"it already takes the device ({gib(size * ss)} on {gib(disk_bytes)})"
    return steps, ""


# --- a stick that lies about its size --------------------------------------------------------

PROBE = 4096
PROBE_FROM = 8 * 1024 ** 3


def probe_offsets(disk_bytes):
    """8 GiB, 16 GiB, 32 GiB... while a 4 KiB read there stays inside the device."""
    off = PROBE_FROM
    while off + PROBE <= disk_bytes:
        yield off
        off *= 2


def repeats(read, disk_bytes):
    """The offset where the device gives back its own first 4 KiB, or None.
    A fake-capacity stick reports, say, 64 GB, holds 8 and wraps what lies past its real end
    back to the start: growing into that would write the new metadata over the MBR, the ESP
    and the root. Only reads; read(offset) returns PROBE bytes or raises OSError, and a read
    that fails or comes back short counts as a repeat (the safe side: not grown)."""
    first = read(0)
    if len(first) != PROBE:
        return 0
    for off in probe_offsets(disk_bytes):
        try:
            got = read(off)
        except OSError:
            return off
        if len(got) != PROBE or got == first:
            return off
    return None


def direct_reader(disk_dev):
    """read(offset) on the device itself, past the page cache (O_DIRECT, read-only), so what is
    compared is what the stick gives back now. Returns (read, close)."""
    fd = os.open(disk_dev, os.O_RDONLY | getattr(os, "O_DIRECT", 0))
    buf = mmap.mmap(-1, PROBE)   # page-aligned, as O_DIRECT wants

    def read(off):
        n = os.preadv(fd, [buf], off)
        return bytes(buf[:n])

    def close():
        buf.close()
        os.close(fd)
    return read, close


# --- what is there ---------------------------------------------------------------------------

def run(cmd, **kw):
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if p.returncode != 0:
        raise GrowError(f"{cmd[0]} exited with {p.returncode}: {(p.stderr or p.stdout).strip()[-300:]}")
    return p.stdout


def read_int(path):
    with open(path) as f:
        return int(f.read().strip())


def root_device():
    """(partition name, disk name, partition number) of /, or None if / is not a partition."""
    src = run(["findmnt", "-n", "-o", "SOURCE", "/"]).strip()
    if not re.fullmatch(r"/dev/[A-Za-z0-9]+", src):
        return None
    name = src[5:]
    sysdir = os.path.realpath(os.path.join(SYS_BLOCK, name))
    if not os.path.exists(os.path.join(sysdir, "partition")):
        return None
    return name, os.path.basename(os.path.dirname(sysdir)), read_int(os.path.join(sysdir, "partition"))


def fs_size(dev):
    out = run(["dumpe2fs", "-h", dev], env=dict(os.environ, LC_ALL="C"))
    f = dict(re.findall(r"^(Block count|Block size):\s*(\d+)", out, re.M))
    if len(f) != 2:
        raise GrowError(f"dumpe2fs did not give the size of {dev}")
    return int(f["Block count"]) * int(f["Block size"])


def read_table(disk_dev):
    return json.loads(run(["sfdisk", "--json", disk_dev]))["partitiontable"]


# --- doing it --------------------------------------------------------------------------------

def write_table(disk_dev, start, new_size):
    """Partition 2 keeps its start and gets the new size; nothing else in the table changes.
    --no-reread/--no-tell-kernel: the disk is in use (the kernel is told below, partition by
    partition); --wipe never: no signature is erased anywhere."""
    run(["sfdisk", "--no-reread", "--no-tell-kernel", "--wipe", "never", "--wipe-partitions", "never",
         "-q", "-N", "2", disk_dev], input=f"{start},{new_size}\n")
    fd = os.open(disk_dev, os.O_RDONLY)
    try:
        os.fsync(fd)   # with --no-tell-kernel sfdisk closes without syncing
    finally:
        os.close(fd)
    got = [p for p in read_table(disk_dev)["partitions"] if int(p["start"]) == start]
    if len(got) != 1 or int(got[0]["size"]) != new_size:
        raise GrowError("the partition table does not read back as written")


def tell_kernel(disk_dev, partno, start_bytes, length_bytes):
    """BLKPG_RESIZE_PARTITION: the kernel takes the new end of a partition that is mounted
    (what `resizepart` does; the image has no partx tools). It refuses a changed start."""
    part = ctypes.create_string_buffer(struct.pack("qqi64s64s", start_bytes, length_bytes, partno, b"", b"")
                                       + b"\0" * 4)   # struct blkpg_partition: 152 bytes
    arg = struct.pack("iiiP", BLKPG_RESIZE_PARTITION, 0, ctypes.sizeof(part), ctypes.addressof(part))
    fd = os.open(disk_dev, os.O_RDONLY)
    try:
        fcntl.ioctl(fd, BLKPG, arg)
    finally:
        os.close(fd)


def main():
    """Returns the exit code; prints one line (the journal is the trace)."""
    try:
        where = root_device()
        if where is None:
            print("osyr-growroot: / is not a disk partition: nothing to grow")
            return 0
        name, disk, partno = where
        dev, disk_dev = f"/dev/{name}", f"/dev/{disk}"
        sysdir = os.path.join(SYS_BLOCK, name)
        disk_bytes = read_int(os.path.join(SYS_BLOCK, disk, "size")) * 512
        kernel_bytes = read_int(os.path.join(sysdir, "size")) * 512
        steps, why = plan(read_table(disk_dev), disk_bytes, partno, kernel_bytes, fs_size(dev),
                          installed=os.path.exists(INSTALL_INFO))
        if not steps:
            print(f"osyr-growroot: {dev}: nothing to do: {why}")
            return 0
        if any(st[0] == "table" for st in steps):
            read, close = direct_reader(disk_dev)
            try:
                at = repeats(read, disk_bytes)
            except OSError as e:
                at, why = 0, e.strerror
            finally:
                close()
            if at is not None:
                print(f"osyr-growroot: {dev}: the device reports {disk_bytes / 1e9:.0f} GB but repeats itself "
                      f"at {at / 1e9:.0f} GB: not grown" + (f" ({why})" if why else ""))
                return 0
        done = []
        before = fs_size(dev)
        for step in steps:
            if step[0] == "table":
                write_table(disk_dev, step[1], step[2])
                done.append("table")
            elif step[0] == "kernel":
                try:
                    tell_kernel(disk_dev, partno, step[1], step[2])
                except OSError as e:
                    # the table is written: the kernel reads it at the next start, and this
                    # service grows the filesystem then
                    print(f"osyr-growroot: {dev}: partition table grown; the kernel takes it at the "
                          f"next start ({e.strerror})")
                    return 0
                if read_int(os.path.join(sysdir, "size")) * 512 != step[2]:
                    raise GrowError("the kernel did not take the new size")
                done.append("kernel")
            else:
                run(["resize2fs", dev])
                done.append("filesystem")
        print(f"osyr-growroot: {dev}: grew {gib(before)} -> {gib(fs_size(dev))} on a {gib(disk_bytes)} "
              f"device ({', '.join(done)})")
        return 0
    except (GrowError, OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
        print(f"osyr-growroot: FAILED: {e}")
        return 1
