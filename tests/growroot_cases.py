#!/usr/bin/env python3
"""OSYR — the USB stick's partition takes the whole device (osyr/growroot.py).

Usage: python3 -B tests/growroot_cases.py     prints the cases that fail; exit code 1 if any.
No root and no image: the plan is checked on tables as `sfdisk --json` gives them, and the table
is written by the real sfdisk into a sparse file laid out like osyr.img. Telling the kernel and
growing a mounted ext4 need the image: tests/vm-checks.sh ([system] disk-grown), where the test
VM's disk is 16 GiB.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import growroot  # noqa: E402

MiB, GiB = 1024 ** 2, 1024 ** 3
bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(f"{name}: {detail}")


def table(ident="0xa105a105", root_size=7168 * 2048, label="dos", parts=None):
    """Like osyr.img: ESP at 1 MiB (64 MiB), root right after it."""
    return {"label": label, "id": ident, "device": "/dev/vda", "unit": "sectors", "sectorsize": 512,
            "partitions": parts if parts is not None else [
                {"node": "/dev/vda1", "start": 2048, "size": 131072, "type": "ef", "bootable": True},
                {"node": "/dev/vda2", "start": 133120, "size": root_size, "type": "83"}]}


ROOT_BYTES = 7168 * MiB
START = 133120

# --- the plan --------------------------------------------------------------------------------
# A 32 GB stick, fresh: the table, the kernel and the filesystem, ending on a 1 MiB boundary
disk = 32_000_000_000
steps, why = growroot.plan(table(), disk, 2, ROOT_BYTES, ROOT_BYTES)
check("fresh-stick-three-steps", [s[0] for s in steps] == ["table", "kernel", "fs"], f"{steps} {why}")
if steps:
    _, start, size = steps[0]
    check("keeps-start", start == START, steps[0])
    check("ends-aligned", (start + size) % 2048 == 0, steps[0])
    check("within-device", (start + size) * 512 <= disk and disk - (start + size) * 512 < MiB, steps[0])
    check("never-shrinks", size > 7168 * 2048, steps[0])
    check("kernel-bytes", steps[1] == ("kernel", START * 512, size * 512), steps[1])

# The test VM's 16 GiB disk
steps, _ = growroot.plan(table(), 16 * GiB, 2, ROOT_BYTES, ROOT_BYTES)
check("vm-16g", steps and steps[0][2] == 16 * GiB // 512 - START, steps)

# Already grown (second start): nothing, and it says so
grown = 16 * GiB // 512 - START
steps, why = growroot.plan(table(root_size=grown), 16 * GiB, 2, grown * 512, grown * 512 - 4096)
check("idempotent", steps == [] and "already" in why, f"{steps} {why}")

# The raw image itself as the disk (no room after it), and a device only a little larger
steps, why = growroot.plan(table(), ROOT_BYTES + START * 512, 2, ROOT_BYTES, ROOT_BYTES)
check("image-as-disk", steps == [], f"{steps} {why}")
steps, why = growroot.plan(table(), ROOT_BYTES + START * 512 + 10 * MiB, 2, ROOT_BYTES, ROOT_BYTES)
check("small-gain-skipped", steps == [], f"{steps} {why}")

# Cut short after the table: the kernel still has the old size -> kernel and fs only
steps, _ = growroot.plan(table(root_size=grown), 16 * GiB, 2, ROOT_BYTES, ROOT_BYTES)
check("resume-after-table", [s[0] for s in steps] == ["kernel", "fs"], steps)
# Cut short after the kernel (or the next start read the table): the filesystem only
steps, _ = growroot.plan(table(root_size=grown), 16 * GiB, 2, grown * 512, ROOT_BYTES)
check("resume-after-kernel", steps == [("fs",)], steps)

# Never on an installed disk or another disk
steps, why = growroot.plan(table(), disk, 2, ROOT_BYTES, ROOT_BYTES, installed=True)
check("installed-skip", steps == [] and "installed" in why, why)
steps, why = growroot.plan(table(ident="0x1234abcd"), disk, 2, ROOT_BYTES, ROOT_BYTES)
check("other-id-skip", steps == [] and "id" in why, why)
steps, why = growroot.plan(table(label="gpt"), disk, 2, ROOT_BYTES, ROOT_BYTES)
check("gpt-skip", steps == [], why)
four = table()["partitions"] + [{"node": "/dev/vda3", "start": 20_000_000, "size": 2048, "type": "83"},
                                {"node": "/dev/vda4", "start": 30_000_000, "size": 2048, "type": "83"}]
steps, why = growroot.plan(table(parts=four), disk, 2, ROOT_BYTES, ROOT_BYTES)
check("installed-layout-skip", steps == [], why)
steps, why = growroot.plan(table(), disk, 3, ROOT_BYTES, ROOT_BYTES)
check("root-not-2-skip", steps == [], why)
swapped = table()
swapped["partitions"][0]["type"] = "83"
steps, why = growroot.plan(swapped, disk, 2, ROOT_BYTES, ROOT_BYTES)
check("no-esp-skip", steps == [], why)
# A device smaller than the table (a stick that lies, a truncated write): left alone
steps, why = growroot.plan(table(), 4 * GiB, 2, ROOT_BYTES, ROOT_BYTES)
check("smaller-device-skip", steps == [] and "past the end" in why, why)
# Past what MBR can hold (2 TiB): capped, still on a boundary
steps, _ = growroot.plan(table(), 4 * 1024 * GiB, 2, ROOT_BYTES, ROOT_BYTES)
check("mbr-cap", steps and START + steps[0][2] <= 2 ** 32 - 1 and steps[0][2] <= 2 ** 32 - 1
      and (START + steps[0][2]) % 2048 == 0, steps)

# --- a stick that lies about its size (reads only) ----------------------------------------------
MBR = bytes(range(256)) * 16          # the first 4 KiB
OTHER = b"\0" * 4096
seen = []


def reader(real=None, fail_at=None):
    """A device of `real` bytes that wraps past them (None: a true one)."""
    def read(off):
        seen.append(off)
        if fail_at is not None and off >= fail_at:
            raise OSError(5, "Input/output error")
        if real is not None:
            off %= real
        return MBR if off == 0 else OTHER
    return read


check("probe-offsets", list(growroot.probe_offsets(64 * 10 ** 9)) == [8 * GiB, 16 * GiB, 32 * GiB],
      list(growroot.probe_offsets(64 * 10 ** 9)))
check("probe-offsets-small", list(growroot.probe_offsets(8 * GiB)) == [], "an 8 GiB device: nothing past it")
check("fake-64-holds-8", growroot.repeats(reader(real=8 * GiB), 64 * 10 ** 9) == 8 * GiB)
check("fake-64-holds-16", growroot.repeats(reader(real=16 * GiB), 64 * 10 ** 9) == 16 * GiB)
seen.clear()
check("true-64-grown", growroot.repeats(reader(), 64 * 10 ** 9) is None)
check("true-probes-in-range", all(o % 4096 == 0 and o + 4096 <= 64 * 10 ** 9 for o in seen), seen)
check("true-16g-vm-grown", growroot.repeats(reader(), 16 * GiB) is None)
check("read-error-not-grown", growroot.repeats(reader(fail_at=16 * GiB), 64 * 10 ** 9) == 16 * GiB)
check("short-read-not-grown", growroot.repeats(lambda off: MBR if off == 0 else b"", 64 * 10 ** 9) == 8 * GiB)
# the real reader on a file (no O_DIRECT needed for the comparison itself)
_tmp = tempfile.mkdtemp(prefix="osyr-growroot-")
try:
    f_ = os.path.join(_tmp, "d")
    with open(f_, "wb") as f:
        f.write(MBR)
        f.truncate(17 * GiB)
        f.seek(16 * GiB)
        f.write(MBR)   # a stick that wraps at 16 GiB
    try:
        rd, cl = growroot.direct_reader(f_)
    except OSError:          # a filesystem without O_DIRECT: the plain reader
        growroot.os.O_DIRECT = 0
        rd, cl = growroot.direct_reader(f_)
    try:
        check("direct-reader-finds-wrap", growroot.repeats(rd, 17 * GiB) == 16 * GiB)
    finally:
        cl()
finally:
    shutil.rmtree(_tmp, ignore_errors=True)

# --- the table written by the real sfdisk -----------------------------------------------------
if shutil.which("sfdisk"):
    tmp = tempfile.mkdtemp(prefix="osyr-growroot-")
    try:
        img = os.path.join(tmp, "disk.img")
        with open(img, "wb") as f:
            f.truncate(16 * GiB)   # sparse
        layout = ("label: dos\nlabel-id: 0xa105a105\nunit: sectors\n\n"
                  "start=2048, size=131072, type=ef, bootable\nstart=133120, size=14680064, type=83\n")
        subprocess.run(["sfdisk", "-q", img], input=layout, text=True, check=True, capture_output=True)
        t = growroot.read_table(img)
        steps, why = growroot.plan(t, 16 * GiB, 2, ROOT_BYTES, ROOT_BYTES)
        check("file-plan", steps and steps[0][0] == "table", f"{steps} {why}")
        if steps:
            growroot.write_table(img, steps[0][1], steps[0][2])
            t2 = growroot.read_table(img)
            p1, p2 = sorted(t2["partitions"], key=lambda p: p["start"])
            check("file-root-grown", p2["start"] == START and p2["size"] == steps[0][2], p2)
            check("file-esp-untouched", p1 == sorted(t["partitions"], key=lambda p: p["start"])[0], p1)
            check("file-id-kept", t2["id"] == "0xa105a105" and p2["type"] == "83", t2)
            steps2, why2 = growroot.plan(t2, 16 * GiB, 2, p2["size"] * 512, p2["size"] * 512)
            check("file-second-run-nothing", steps2 == [], f"{steps2} {why2}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
else:
    print("(no sfdisk here: the table cases are skipped)")

# --- the unit and its drop-in ----------------------------------------------------------------
units = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "etc", "systemd", "system")
unit = open(os.path.join(units, "osyr-growroot.service")).read()
check("unit-before-login", "Before=systemd-user-sessions.service" in unit, unit)
check("unit-exec", "ExecStart=/usr/lib/osyr/osyr-growroot" in unit, unit)
dropin = open(os.path.join(units, "multi-user.target.d", "10-osyr-growroot.conf")).read()
check("dropin-wants", "Wants=osyr-growroot.service" in dropin, dropin)
check("launcher-exec", os.access(os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr",
                                              "osyr-growroot"), os.X_OK))
# the image's disk id is the one genimage writes
cfg = open(os.path.join(ROOT, "board", "osyr", "genimage.cfg")).read()
check("disk-id-matches-genimage", f"disk-signature = 0x{growroot.USB_DISK_ID:08x}" in cfg)

for b in bad:
    print("FAIL", b)
print(f"growroot: {len(bad)} failed")
sys.exit(1 if bad else 0)
