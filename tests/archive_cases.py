#!/usr/bin/env python3
"""OSYR — cases for osyr/archive.py (osyr files archive list|test|extract|create).

Crafted malicious archives (zip-slip, links that leave, device files, setuid, bombs, a name used twice)
must be refused whole with a code and leave nothing behind; honest ones round-trip; a file that is
there is never replaced unasked; a password never reaches a result or a trace; the traces hold counts,
sizes and codes and no name.

Usage: tests/archive_cases.py     prints the cases that fail; exit code 1 if any.
.7z cases run when bsdtar is found (PATH, or OSYR_BSDTAR) and are skipped, said so, otherwise.
It works in a temporary home folder; nothing outside it is written.
"""
import io
import json
import os
import shutil
import stat
import struct
import sys
import tarfile
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import types
import warnings
import zipfile

warnings.simplefilter("ignore")  # (a zip with a name twice is the point of one case)

HOME = tempfile.mkdtemp(prefix="osyr-archive-")
os.environ.update(HOME=HOME, XDG_STATE_HOME=os.path.join(HOME, ".local/state"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import archive, files, trace  # noqa: E402

if not archive.BSDTAR:   # (the image's build tree has one, once libarchive's bsdtar is built)
    for cand in ("~/osyr/build/output/host/bin/bsdtar", "~/osyr/build/output/target/usr/bin/bsdtar"):
        if os.path.exists(os.path.expanduser(cand)):
            archive.BSDTAR = os.path.expanduser(cand)
            break

FAILED, COUNT = [], [0]
SECRET_NAME = "zq-private-name"       # a file name that must never reach a trace


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


def ns(**kw):
    base = dict(path=None, to=None, sources=[], format=None, confirm=None, password_stdin=False, json=True)
    base.update(kw)
    return types.SimpleNamespace(**base)


def res(r):
    return r.as_dict()


def path(*p):
    return os.path.join(HOME, "w", *p)


def fresh():
    shutil.rmtree(path(), ignore_errors=True)
    os.makedirs(path())


def everything():
    """Every path under the whole home folder (not only the working folder), links as links."""
    out = set()
    for base, dirs, names in os.walk(HOME):
        for n in dirs + names:
            out.add(os.path.join(base, n))
    return out


def left_over():
    """Anything an extraction left in the working folder besides what the test put there."""
    return [n for n in os.listdir(path()) if n.startswith(".osyr-extract-")]


def make_zip(name, members):
    """members: (name, bytes|None for a folder, mode or None, link target or None)."""
    with zipfile.ZipFile(path(name), "w", zipfile.ZIP_DEFLATED) as z:
        for n, data, mode, link in members:
            zi = zipfile.ZipInfo(n)
            zi.create_system = 3
            if link is not None:
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                z.writestr(zi, link)
            elif data is None:
                zi.external_attr = (stat.S_IFDIR | 0o755) << 16
                z.writestr(zi, b"")
            else:
                zi.external_attr = (stat.S_IFREG | (mode or 0o644)) << 16
                z.writestr(zi, data, zipfile.ZIP_DEFLATED)
    return path(name)


def make_tar(name, members, mode="w:gz"):
    """members: TarInfo objects with optional data in .data."""
    with tarfile.open(path(name), mode) as t:
        for ti in members:
            ti, data = ti
            t.addfile(ti, io.BytesIO(data) if data is not None else None)
    return path(name)


def tinfo(name, kind=tarfile.REGTYPE, data=None, mode=0o644, link=""):
    ti = tarfile.TarInfo(name)
    ti.type, ti.mode, ti.linkname = kind, mode, link
    if data is not None:
        ti.size = len(data)
    return ti, data


def extract(arch, **kw):
    return res(archive.do_extract(ns(path=arch, **kw)))


def refused(name, arch, code, **kw):
    before = everything()
    r = extract(arch, **kw)
    after = everything()
    check(f"{name}: code", r["code"] == code and not r["ok"], f"{r['code']} {r['data']}")
    check(f"{name}: nothing left behind, here or anywhere under HOME", after == before, sorted(after - before)[:5])
    return r


def crypt_zip(name, member, data, password):
    """A zip with the old 'ZipCrypto' password (the writer of Python cannot make one): the test's own copy of it."""
    import zlib
    table = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
        table.append(c)
    keys = [305419896, 591751049, 878082192]

    def upd(b):
        keys[0] = table[(keys[0] ^ b) & 255] ^ (keys[0] >> 8)
        keys[1] = ((keys[1] + (keys[0] & 255)) * 134775813 + 1) & 0xFFFFFFFF
        keys[2] = table[(keys[2] ^ (keys[1] >> 24)) & 255] ^ (keys[2] >> 8)

    for ch in password.encode():
        upd(ch)

    def enc(b):
        t = keys[2] | 2
        out = b ^ (((t * (t ^ 1)) >> 8) & 255)
        upd(b)
        return out
    crc = zlib.crc32(data) & 0xFFFFFFFF
    head = os.urandom(11) + bytes([crc >> 24])
    body = bytes(enc(b) for b in head + data)
    n = member.encode()
    local = struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 1, 0, 0, 0x21, crc, len(body), len(data), len(n), 0) + n
    central = struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, 1, 0, 0, 0x21, crc, len(body), len(data),
                          len(n), 0, 0, 0, 0, 0o100644 << 16, 0) + n
    end = struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 1, 1, len(central), len(local) + len(body), 0)
    with open(path(name), "wb") as f:
        f.write(local + body + central + end)
    return path(name)


# ---------------------------------------------------------------- the header limits and the child's limits
# (bombs found by the review of 18 Dec 2026; each is refused by the parser's own limit, and again, with that limit
# lifted, by the memory, stack or CPU limit of the child process that reads)

BS = 512


def max_rss():
    import resource
    return max(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)


def raw_hdr(name, typ, size, fmt=tarfile.USTAR_FORMAT):
    t = tarfile.TarInfo(name)
    t.type, t.size = typ, size
    return t.tobuf(format=fmt)


def pax_record(k, v):
    body = f" {k}={v}\n"
    n = len(body) + 1
    while len(str(n)) + len(body) != n:
        n += 1
    return (str(n) + body).encode()


def padded(data):
    return data + b"\0" * (-len(data) % BS)


def write_gz(name, chunks, level=9):
    import gzip
    with gzip.open(path(name), "wb", compresslevel=level) as g:
        for c in chunks:
            g.write(c)
    return path(name)


def bomb_sparse(blocks):
    """A GNU old-style sparse member whose extension blocks always say "one more"."""
    b = bytearray(raw_hdr("s", tarfile.GNUTYPE_SPARSE, 0, tarfile.GNU_FORMAT))
    b[482] = 1                                    # isextended
    b[148:156] = b" " * 8
    b[148:156] = b"%06o\0 " % sum(b[:BS])
    yield bytes(b)
    entry = b"%011o\0" % 1 + b"%011o\0" % 1
    block = entry * 21 + b"\0" * (504 - 21 * 24) + b"\x01" + b"\0" * 7
    for _ in range(blocks):
        yield block


def bomb_sparse10(blocks):
    """A pax sparse 1.0 member whose map declares 999999999999999 regions."""
    data = (pax_record("GNU.sparse.major", "1") + pax_record("GNU.sparse.minor", "0")
            + pax_record("GNU.sparse.name", "x") + pax_record("GNU.sparse.realsize", "1"))
    yield raw_hdr("././@PaxHeader", tarfile.XHDTYPE, len(data)) + padded(data)
    yield raw_hdr("x", tarfile.REGTYPE, 0o77777777777)
    yield b"999999999999999\n" + b"1\n" * 248
    for _ in range(blocks):
        yield b"1\n" * 256


def pax_chain(n, data):
    for _ in range(n):
        yield raw_hdr("././@PaxHeader", tarfile.XHDTYPE, len(data)) + padded(data)
    yield raw_hdr("f", tarfile.REGTYPE, 0) + b"\0" * 1024


def long_chain(n, size):
    data = b"a" * size
    for _ in range(n):
        yield raw_hdr("././@LongLink", tarfile.GNUTYPE_LONGNAME, size, tarfile.GNU_FORMAT) + padded(data)
    yield raw_hdr("f", tarfile.REGTYPE, 0) + b"\0" * 1024


class Chunked:
    """A stream that never gives more than 1 MiB per read, like Python 3.14.5+'s tarfile asks (gh-151497)."""

    def __init__(self, f):
        self.f = f

    def read(self, n=-1):
        return self.f.read(n if 0 <= n <= (1 << 20) else (1 << 20))

    def __getattr__(self, name):
        return getattr(self.f, name)


def lifted(**kw):
    """Set archive's limits for one case; returns the old values to put back."""
    old = {k: getattr(archive, k) for k in kw}
    for k, v in kw.items():
        setattr(archive, k, v)
    return old


def tools_log():
    p = os.path.join(HOME, ".local", "state", "osyr", "tools.log")
    try:
        with open(p) as f:
            return f.read()
    except OSError:
        return ""


def guard_cases():
    # 1. the parser's limits, each on its own bomb (list and extract both refuse, nothing left, memory small)
    bombs = [("sparse-endless", write_gz("b-sparse.tar.gz", bomb_sparse(20_000)), "sparse"),
             ("sparse-1.0-count", write_gz("b-sp10.tar.gz", bomb_sparse10(2000)), "sparse"),
             ("pax-records", write_gz("b-paxrec.tar.gz", pax_chain(3, b"9 a=bbbb\n" * ((2 << 20) // 9 - 64))),
              "pax-records"),
             ("pax-chain", write_gz("b-paxchain.tar.gz", pax_chain(300, pax_record("a", "b" * 7000))), "pax-chain"),
             ("pax-chain-tiny", write_gz("b-paxtiny.tar.gz", pax_chain(5000, pax_record("a", "b"))), "pax-chain"),
             ("long-chain", write_gz("b-long.tar.gz", long_chain(10, 1000)), "chain"),
             ("header-bytes", write_gz("b-bytes.tar.gz", long_chain(3, (2 << 20) - BS)), "bytes")]
    for label, arch, why in bombs:
        r = refused(f"bomb {label}", arch, "ARCHIVE_UNSAFE_NAME")
        check(f"bomb {label}: the limit that refused it", r["data"].get("header") == why, r["data"])
        r = res(archive.do_list(ns(path=arch)))
        check(f"bomb {label}: list refuses too", r["code"] == "ARCHIVE_UNSAFE_NAME", r)
        r = res(archive.do_test(ns(path=arch)))
        check(f"bomb {label}: test refuses too", r["code"] == "ARCHIVE_UNSAFE_NAME", r)
    check("bombs: memory stays small", max_rss() < 400_000, max_rss())

    # 2. GuardedInfo itself refuses a huge header when the stream is read 1 MiB at a time (no Guard in front)
    pax = raw_hdr("././@PaxHeader", tarfile.XHDTYPE, 1000 << 20)
    try:
        tarfile.open(fileobj=Chunked(io.BytesIO(pax + b"1 x=y\n" * 2000)), mode="r:", tarinfo=archive.GuardedInfo)
        got = None
    except archive.Refused as e:
        got = e.data.get("header")
    check("GuardedInfo refuses a 1000 MB pax header on a chunked stream", got == "size", got)
    hdr = raw_hdr("././@LongLink", tarfile.GNUTYPE_LONGNAME, 1000 << 20, tarfile.GNU_FORMAT)
    try:
        tarfile.open(fileobj=Chunked(io.BytesIO(hdr + b"a" * 4096)), mode="r:", tarinfo=archive.GuardedInfo)
        got = None
    except archive.Refused as e:
        got = e.data.get("header")
    check("GuardedInfo refuses a 1000 MB long name on a chunked stream", got == "size", got)

    # 3. the child process: with the parser's limits lifted, the same kind of bombs end as ARCHIVE_UNREADABLE
    old = lifted(HEADER_CHAIN_MAX=10 ** 9, HEADER_BYTES_MAX=1 << 50, AS_LIMIT=256 << 20)
    try:
        arch = write_gz("c-long.tar.gz", long_chain(200, (2 << 20) - BS), level=1)
        r = res(archive.do_list(ns(path=arch)))
        check("child: 400 MB of chained headers -> ARCHIVE_UNREADABLE", r["code"] == "ARCHIVE_UNREADABLE"
              and "too large to read safely" in (r["hint"] or ""), r)
        os.unlink(arch)
        r = res(archive.do_list(ns(path=write_gz("c-deep.tar.gz", long_chain(5000, 10)))))
        check("child: 5,000 chained headers (RecursionError) -> ARCHIVE_UNREADABLE", r["code"] == "ARCHIVE_UNREADABLE", r)
        r = res(archive.do_extract(ns(path=path("c-deep.tar.gz"))))
        check("child: extract of it -> ARCHIVE_UNREADABLE, nothing left", r["code"] == "ARCHIVE_UNREADABLE"
              and not left_over(), (r, left_over()))
    finally:
        lifted(**old)
    check("child: the limit is in tools.log", "limit=RecursionError" in tools_log() and "limit=MemoryError" in tools_log()
          or "limit=killed" in tools_log())

    def burn(args):
        while True:
            pass
    old = lifted(CPU_LIMIT={"list": 1, "test": 1, "extract": 1})
    try:
        r = res(archive.in_child("list", burn, ns()))
    finally:
        lifted(**old)
    check("child: CPU limit -> ARCHIVE_UNREADABLE", r["code"] == "ARCHIVE_UNREADABLE", r)
    check("child: CPU limit traced", "limit=killed" in tools_log())

    def dies(args):
        stage = tempfile.mkdtemp(prefix=".osyr-extract-", dir=path())
        archive.note_stage(stage)
        with open(os.path.join(stage, "half"), "w") as f:
            f.write("x")
        os.kill(os.getpid(), 9)
    r = res(archive.in_child("extract", dies, ns()))
    check("child killed mid-extract -> ARCHIVE_UNREADABLE", r["code"] == "ARCHIVE_UNREADABLE", r)
    check("child killed mid-extract: its hidden folder is removed", not left_over(), left_over())

    def faulty(args):
        raise KeyError("x")
    try:
        archive.in_child("list", faulty, ns())
        got = None
    except archive.ReaderCrash as e:
        got = str(e)
    check("child: a fault comes back as ReaderCrash with its place, not a message", got and "KeyError" in got
          and "faulty" in got and "'x'" not in got, got)

    def answers(args):
        return archive.fail("X_CODE", "hint", {"n": 1})
    r = res(archive.in_child("list", answers, ns()))
    check("child: its Result comes back whole", r == {"ok": False, "code": "X_CODE", "data": {"n": 1}, "hint": "hint",
                                                     "confirm": None}, r)

    # 4. a zstd window over 128 MB: a clear refusal, not a crash
    try:
        from compression import zstd  # noqa: F401
        has_zstd = True
    except ImportError:
        has_zstd = False
    if has_zstd and shutil.which("zstd"):
        import subprocess
        with open(path("w.tar.zst"), "wb") as out:
            subprocess.run(["zstd", "-q", "--long=30", "-c"], input=tarfile.TarInfo("f").tobuf() + b"\0" * (1 << 20),
                           stdout=out, check=True)
        r = res(archive.do_list(ns(path=path("w.tar.zst"))))
        check("zstd window of 1 GiB: ARCHIVE_UNREADABLE with the reason", r["code"] == "ARCHIVE_UNREADABLE"
              and "zstd window" in (r["hint"] or ""), r)
        r = extract(path("w.tar.zst"))
        check("zstd window of 1 GiB: extract refuses too", r["code"] == "ARCHIVE_UNREADABLE" and not left_over(), r)
    else:
        print("SKIP zstd-window: no zstd program or no compression.zstd in this Python")

    # 5. what GNU tar writes still opens (long paths and links, sparse files in every format, pax headers, xattrs)
    tar = shutil.which("tar")
    if not tar or b"GNU tar" not in __import__("subprocess").run([tar, "--version"], capture_output=True).stdout:
        print("SKIP gnu-tar-archives: no GNU tar on this machine")
        return
    import subprocess
    src = path("gsrc")
    os.makedirs(src)
    deep = os.path.join(src, "d" * 100, "e" * 100)
    os.makedirs(deep)
    long_file = os.path.join(deep, "f" * 98)          # 300 characters from the top of the tree
    with open(long_file, "w") as f:
        f.write("long path\n")
    target = "t" * 150
    with open(os.path.join(src, target), "w") as f:
        f.write("target\n")
    os.symlink(target, os.path.join(src, "link"))
    marks = {0: b"start", 20 << 20: b"middle", (50 << 20) - 3: b"end"}
    with open(os.path.join(src, "sparse.img"), "wb") as f:
        f.truncate(50 << 20)
        for off, data in marks.items():
            f.seek(off)
            f.write(data)
    try:
        os.setxattr(os.path.join(src, target), "user.osyr", b"x")
    except OSError:
        pass
    variants = {"gnu": ["--format=gnu"], "gnu-sparse": ["--format=gnu", "--sparse"],
                "pax": ["--format=pax"], "pax-sparse": ["--format=pax", "--sparse"],
                "pax-sparse-0.1": ["--format=pax", "--sparse", "--sparse-version=0.1"],
                "pax-sparse-1.0": ["--format=pax", "--sparse", "--sparse-version=1.0"],
                "pax-global": ["--format=pax", "--pax-option=comment=made by a test"],
                "posix-xattrs": ["--format=posix", "--xattrs"]}
    for label, opts in variants.items():
        arch = path(f"g-{label}.tar.gz")
        p = subprocess.run([tar, "-czf", arch, *opts, "-C", src, "."], capture_output=True, text=True)
        if p.returncode != 0:
            check(f"gnu tar {label}: built", False, p.stderr[-300:])
            continue
        r = res(archive.do_list(ns(path=arch)))
        check(f"gnu tar {label}: list", r["ok"] and r["data"]["would_refuse"] is None and r["data"]["entries"] >= 6, r["code"])
        dest = path(f"g-out-{label}")
        r = extract(arch, to=dest)
        ok = r["ok"]
        if ok:
            with open(os.path.join(dest, "d" * 100, "e" * 100, "f" * 98)) as f:
                ok = f.read() == "long path\n"
            ok = ok and os.readlink(os.path.join(dest, "link")) == target
            img = os.path.join(dest, "sparse.img")
            ok = ok and os.path.getsize(img) == 50 << 20
            with open(img, "rb") as f:
                for off, data in marks.items():
                    f.seek(off)
                    ok = ok and f.read(len(data)) == data
        check(f"gnu tar {label}: extract gives the same tree", ok, r)
        shutil.rmtree(dest, ignore_errors=True)
        os.unlink(arch)
    shutil.rmtree(src, ignore_errors=True)


def main():
    os.makedirs(os.path.join(HOME, ".ssh"))
    # The image's Python has the modules for .tar.xz, .tar.bz2 and .tar.zst (this machine's Python had them, the
    # image's did not: a .tar.xz was "damaged" on OSYR; 18 Dec 2026)
    dc = open(os.path.join(ROOT, "configs", "osyr_x86_64_defconfig")).read().splitlines()
    check("image python has xz, bz2, zstd", all(f"BR2_PACKAGE_PYTHON3_{m}=y" in dc for m in ("XZ", "BZIP2", "ZSTD")))
    # --- honest archives, both ways -----------------------------------------------------------
    fresh()
    os.makedirs(path("proj/sub"))
    os.makedirs(path("proj/.ssh"))
    open(path("proj/a.txt"), "w").write("alpha\n")
    open(path("proj/sub/b.txt"), "w").write("beta\n")
    open(path("proj/.gitignore"), "w").write("x\n")
    open(path(f"proj/{SECRET_NAME}.txt"), "w").write("s\n")
    open(path("proj/.ssh/id_ed25519"), "w").write("KEY\n")
    os.symlink("a.txt", path("proj/inside-link"))
    os.symlink("/etc/passwd", path("proj/outside-link"))
    os.chmod(path("proj/a.txt"), 0o4755)           # a setuid source must not make an archive we then refuse
    r = res(archive.do_create(ns(sources=[path("proj")])))
    check("create zip", r["ok"] and r["data"]["format"] == "zip" and r["data"]["path"].endswith("proj.zip"), r)
    check("create zip: left out the keys, the outside link", r["data"].get("skipped", 0) >= 2, r["data"])
    with zipfile.ZipFile(path("proj.zip")) as z:
        names = z.namelist()
        modes = [(i.external_attr >> 16) & 0o7000 for i in z.infolist()]
    check("create zip: no keys inside", not any(".ssh" in n or "id_ed25519" in n for n in names), names)
    check("create zip: dotfiles and sub-folders inside", "proj/.gitignore" in names and "proj/sub/b.txt" in names, names)
    check("create zip: no setuid bit", not any(modes), modes)
    r = res(archive.do_create(ns(sources=[path("proj")])))
    check("create never overwrites: a free name", r["ok"] and r["data"]["path"].endswith("proj-2.zip"), r)
    r = res(archive.do_create(ns(sources=[path("proj")], to=path("proj.zip"))))
    check("create over a file asks", r["code"] == "CONFIRM_REQUIRED" and r["confirm"], r)
    r2 = res(archive.do_create(ns(sources=[path("proj")], to=path("proj.zip"), confirm=r["confirm"])))
    check("create over a file with the yes", r2["ok"], r2)
    r = res(archive.do_create(ns(sources=[path("proj")], to=path("proj.rar"))))
    check("create rar: said plainly", r["code"] == "ARCHIVE_CANNOT_CREATE", r)
    r = res(archive.do_create(ns(sources=[os.path.join(HOME, ".ssh")])))
    check("create from the keys folder refused", r["code"] == "FILES_PRIVATE", r)
    r = res(archive.do_create(ns(sources=[path("proj")], to=os.path.join(HOME, ".ssh/x.zip"))))
    check("create into the keys folder refused", not r["ok"] and r["code"] in ("BLOCKED", "FILES_PRIVATE"), r)
    for fmt in ("tar.gz", "tar.xz", "tar.zst"):
        r = res(archive.do_create(ns(sources=[path("proj")], format=fmt)))
        if fmt == "tar.zst" and not r["ok"]:
            check("create tar.zst: said plainly when Python has no zstd", r["code"] == "ARCHIVE_CANNOT_CREATE", r)
            continue
        check(f"create {fmt}", r["ok"] and r["data"]["format"] == fmt, r)
        with tarfile.open(r["data"]["path"].replace("~", HOME)) as t:
            tn = t.getnames()
            check(f"create {fmt}: no keys, no setuid",
                  not any(".ssh" in n for n in tn) and not any(m.mode & 0o7000 for m in t.getmembers()), tn)
    # list, test and extract
    r = res(archive.do_list(ns(path=path("proj.zip"))))
    check("list zip", r["ok"] and r["data"]["entries"] >= 5 and r["data"]["format"] == "zip"
          and not os.path.exists(path("proj-3")), r["data"].get("entries"))
    check("test zip", res(archive.do_test(ns(path=path("proj.zip"))))["ok"])
    r = extract(path("proj.zip"))
    out = r["data"].get("to", "").replace("~", HOME)
    # (proj is the source folder, so the new folder takes a free name beside the archive)
    check("extract zip: next to the archive, a new folder", r["ok"] and out == path("proj-2")
          and open(os.path.join(out, "proj/a.txt")).read() == "alpha\n" and open(path("proj/a.txt")).read() == "alpha\n", r)
    r = extract(path("proj.tar.gz"))
    d = r["data"]["to"].replace("~", HOME)
    check("extract tar.gz", r["ok"] and open(os.path.join(d, "proj/sub/b.txt")).read() == "beta\n", r)
    check("extract tar.gz: link inside kept", os.path.islink(os.path.join(d, "proj/inside-link")))
    check("extract: no setuid, folder 755",
          not os.stat(os.path.join(d, "proj/a.txt")).st_mode & 0o6000 and os.stat(d).st_mode & 0o777 == 0o755)
    r2 = extract(path("proj.tar.gz"))
    check("extract twice: another new folder, the first untouched", r2["ok"] and r2["data"]["to"] != r["data"]["to"], r2)
    check("extract leaves no stage", not left_over(), left_over())
    # a folder that is there: ask before replacing
    os.makedirs(path("here"))
    open(path("here/proj"), "w").write("a file where the archive has a folder")
    r = extract(path("proj.zip"), to=path("here"))
    check("extract into a folder: a file with a folder's name", r["code"] == "ARCHIVE_EXISTS", r)
    shutil.rmtree(path("here"))
    os.makedirs(path("here/proj"))
    open(path("here/proj/a.txt"), "w").write("mine\n")
    open(path("here/keep.txt"), "w").write("keep\n")
    r = extract(path("proj.zip"), to=path("here"))
    check("extract over a file asks", r["code"] == "CONFIRM_REQUIRED" and r["confirm"] and r["data"]["would_replace"] == 1, r)
    check("extract over a file asks: nothing changed yet", open(path("here/proj/a.txt")).read() == "mine\n"
          and not os.path.exists(path("here/proj/sub")))
    check("extract over a file asks: no stage left", not left_over(), left_over())
    r2 = extract(path("proj.zip"), to=path("here"), confirm="0" * 12)
    check("extract: a wrong token does not do it", r2["code"] == "CONFIRM_REQUIRED" and open(path("here/proj/a.txt")).read() == "mine\n")
    r2 = extract(path("proj.zip"), to=path("here"), confirm=r["confirm"])
    check("extract with the yes replaces it", r2["ok"] and r2["data"]["replaced"] == 1
          and open(path("here/proj/a.txt")).read() == "alpha\n" and open(path("here/keep.txt")).read() == "keep\n", r2)
    r = extract(path("proj.zip"), to=os.path.join(HOME, ".ssh/new"))
    check("extract into the keys folder refused", not r["ok"] and r["code"] in ("BLOCKED", "FILES_PRIVATE"), r)
    r = extract("/etc/hostname")
    check("extract outside the user's places refused", r["code"] == "FILES_OUTSIDE", r)

    # --- zip-slip -------------------------------------------------------------------------------
    fresh()
    for name, member in (("dotdot", "../evil.txt"), ("deep", "a/../../evil.txt"), ("abs", "/tmp/osyr-evil.txt"),
                         ("backslash", "..\\evil.txt"), ("drive", "C:/evil.txt"), ("absback", "\\evil.txt")):
        refused(f"zip-slip {name}", make_zip(f"{name}.zip", [("ok.txt", b"x", None, None), (member, b"evil", None, None)]),
                "ARCHIVE_UNSAFE_NAME")
    check("zip-slip: nothing outside", not os.path.exists(os.path.join(HOME, "evil.txt")) and not os.path.exists("/tmp/osyr-evil.txt"))
    refused("tar-slip dotdot", make_tar("s1.tar.gz", [tinfo("../evil.txt", data=b"e")]), "ARCHIVE_UNSAFE_NAME")
    refused("tar-slip absolute", make_tar("s2.tar", [tinfo("/tmp/osyr-evil2.txt", data=b"e")], "w"), "ARCHIVE_UNSAFE_NAME")
    check("tar-slip: nothing outside", not os.path.exists("/tmp/osyr-evil2.txt"))
    refused("name with a NUL or newline", make_zip("nl.zip", [("a\nb.txt", b"x", None, None)]), "ARCHIVE_UNSAFE_NAME")
    refused("too deep", make_zip("deep2.zip", [("/".join(["d"] * 100) + "/f", b"x", None, None)]), "ARCHIVE_UNSAFE_NAME")
    refused("a name for a file and a folder",
            make_zip("clash.zip", [("a", b"file", None, None), ("a/b", b"x", None, None)]), "ARCHIVE_UNSAFE_NAME")
    refused("a name twice", make_zip("twice.zip", [("a.txt", b"1", None, None), ("a.txt", b"2", None, None)]),
            "ARCHIVE_UNSAFE_NAME")

    # --- links that leave -----------------------------------------------------------------------
    refused("zip symlink absolute", make_zip("l1.zip", [("l", None, None, "/etc")]), "ARCHIVE_UNSAFE_LINK")
    refused("zip symlink up", make_zip("l2.zip", [("l", None, None, "../../..")]), "ARCHIVE_UNSAFE_LINK")
    refused("zip symlink up from a folder", make_zip("l3.zip", [("d/l", None, None, "../../x")]), "ARCHIVE_UNSAFE_LINK")
    refused("zip symlink to itself's parent chain (a -> ., a/b -> ..)",
            make_zip("l4.zip", [("a", None, None, "."), ("a/b", None, None, "..")]), "ARCHIVE_UNSAFE_LINK")
    refused("zip symlink empty", make_zip("l5.zip", [("l", None, None, "")]), "ARCHIVE_UNSAFE_LINK")
    refused("tar symlink absolute", make_tar("l6.tar.gz", [tinfo("l", tarfile.SYMTYPE, link="/etc/passwd")]),
            "ARCHIVE_UNSAFE_LINK")
    refused("tar symlink then a file through it",
            make_tar("l7.tar.gz", [tinfo("l", tarfile.SYMTYPE, link="../.."), tinfo("l/evil.txt", data=b"e")]),
            "ARCHIVE_UNSAFE_LINK")
    refused("tar hardlink to a system file", make_tar("h1.tar.gz", [tinfo("h", tarfile.LNKTYPE, link="/etc/passwd")]),
            "ARCHIVE_UNSAFE_LINK")
    refused("tar hardlink to a file not in the archive", make_tar("h2.tar.gz", [tinfo("h", tarfile.LNKTYPE, link="nothing")]),
            "ARCHIVE_UNSAFE_LINK")
    refused("tar hardlink before its file",
            make_tar("h3.tar.gz", [tinfo("h", tarfile.LNKTYPE, link="f"), tinfo("f", data=b"x")]), "ARCHIVE_UNSAFE_LINK")
    r = extract(make_tar("h4.tar.gz", [tinfo("f", data=b"data"), tinfo("h", tarfile.LNKTYPE, link="f")]))
    d = r["data"].get("to", "").replace("~", HOME)
    check("tar hardlink to an earlier file: a copy", r["ok"] and open(os.path.join(d, "h")).read() == "data"
          and os.stat(os.path.join(d, "h")).st_nlink == 1, r)

    # --- the review's holes (chains of links, whole-home targets, huge headers, clashes) -------------------
    def lnk(n, t):
        return (n, None, None, t)
    refused("link chain x/y -> .., z -> x/y/.., g -> z/.. then a file through g", make_zip("chain.zip", [
        ("x/", None, None, None), lnk("x/y", ".."), lnk("z", "x/y/.."), lnk("g", "z/.."),
        ("g/.config/autostart/evil.desktop", b"[Desktop Entry]", None, None)]), "ARCHIVE_UNSAFE_LINK")
    refused("link chain, links only", make_zip("chain2.zip", [lnk("x", "."), lnk("y", "x/.."), lnk("z", "y/..")]),
            "ARCHIVE_UNSAFE_LINK")
    refused("a file inside an earlier link to a folder", make_zip("thru.zip", [lnk("d", "."), ("d/f.txt", b"x", None, None)]),
            "ARCHIVE_UNSAFE_LINK")
    refused("tar: file a then folder a/", make_tar("fd.tar", [tinfo("a", data=b"x"), tinfo("a", tarfile.DIRTYPE, mode=0o755)], "w"),
            "ARCHIVE_UNSAFE_NAME")
    # a GNU long-name header of 1000 MB (about 1 MB packed) must not be read whole
    import gzip
    hdr = tarfile.TarInfo("././@LongLink")
    hdr.type, hdr.size = tarfile.GNUTYPE_LONGNAME, 1000 << 20
    with gzip.open(path("longname.tar.gz"), "wb", compresslevel=9) as g:
        g.write(hdr.tobuf(format=tarfile.GNU_FORMAT))
        for _ in range(1000):
            g.write(b"a" * (1 << 20))
        g.write(b"\0" * 1024)
    import resource
    refused("a huge long-name header", path("longname.tar.gz"), "ARCHIVE_UNSAFE_NAME")
    check("a huge long-name header: memory stays small", max_rss() < 400_000)
    r = res(archive.do_list(ns(path=path("longname.tar.gz"))))
    check("a huge long-name header: list refuses too", r["code"] == "ARCHIVE_UNSAFE_NAME", r)
    # a pax header that claims 1000 MB: refused by its size, before any of it is read (Python 3.14.5 and later read
    # such a header 1 MiB at a time, so the one-read guard alone never saw it)
    pax = tarfile.TarInfo("././@PaxHeader")
    pax.type, pax.size = tarfile.XHDTYPE, 1000 << 20
    with open(path("pax.tar"), "wb") as f:
        f.write(pax.tobuf(format=tarfile.USTAR_FORMAT) + b"1 x=y\n" * 2000 + b"\0" * 1024)
    refused("a huge pax header", path("pax.tar"), "ARCHIVE_UNSAFE_NAME")
    guard_cases()
    # --to the home folder: every target is checked, not only the folder
    for f in (".ssh/authorized_keys", ".profile", ".config/osyr/permissions.json", ".config/autostart/x.desktop"):
        refused(f"extract into ~: {f}", make_zip("home.zip", [("ok.txt", b"x", None, None), (f, b"evil", None, None)]),
                "BLOCKED", to=HOME)
        check(f"extract into ~: {f} not written", not os.path.exists(os.path.join(HOME, f)))
    # every place read at login (zones.LOGIN) is refused as a target of --to ~, and so are other dot places
    from osyr import zones
    check("zones.LOGIN has the code-starting places of ~/.local and the dbus ones",
          all(x in zones.LOGIN for x in (".local/lib", ".local/share/systemd", ".local/share/dbus-1", ".config/dbus-1")))
    pyv = f"python{sys.version_info.major}.{sys.version_info.minor}"
    extra = [f".local/lib/{pyv}/site-packages/zz.pth", ".local/share/systemd/user/x.service",
             ".local/share/systemd/user/default.target.wants/x.service", ".local/share/dbus-1/services/x.service",
             ".config/dbus-1/services/x.service", ".config/systemd/user/x.service", ".local/bin/ls", ".cache/x", ".foo/bar"]
    for f in list(zones.LOGIN) + extra:
        member = f if not f.startswith(".ssh/") or True else f
        refused(f"into ~: {f}", make_zip("login.zip", [("ok.txt", b"x", None, None), (member, b"evil", None, None)]),
                "BLOCKED", to=HOME)
        check(f"into ~: {f} not written", not os.path.exists(os.path.join(HOME, f)))
    # a folder that does not exist yet: the staged files are checked before the rename
    stage = tempfile.mkdtemp(dir=path())
    open(os.path.join(stage, "x.desktop"), "w").write("[Desktop Entry]\n")
    newdest = os.path.join(HOME, ".config", "autostart")
    r = archive.merge(stage, newdest, ns(path_real=path("proj.zip")))
    check("a new folder's files are checked before the rename (autostart)", not r.ok and r.code == "BLOCKED"
          and not os.path.lexists(newdest) and os.path.isdir(stage), r.as_dict() if hasattr(r, "as_dict") else r)
    shutil.rmtree(stage)
    for dest in ("~/.local/share", "~/.config/autostart"):
        r = extract(make_zip("dot.zip", [("applications/f.desktop", b"x", None, None)]), to=dest)
        check(f"extract --to {dest} (a hidden folder of ~) refused", not r["ok"] and not os.path.exists(
            os.path.join(HOME, ".local/share/applications/f.desktop")), r)
    r = extract(make_zip("plain.zip", [("Docs/readme.txt", b"x", None, None)]), to=HOME)
    check("extract --to ~ still takes plain names", r["ok"] and os.path.exists(os.path.join(HOME, "Docs/readme.txt")), r)
    shutil.rmtree(os.path.join(HOME, "Docs"))
    # an existing folder: the clashes are named, the token covers the archive and the names
    os.makedirs(path("dst/b.txt"))
    arch = make_zip("mc.zip", [("a.txt", b"1", None, None), ("b.txt", b"2", None, None)])
    refused("extract: a file where the folder has a folder", arch, "ARCHIVE_EXISTS", to=path("dst"))
    shutil.rmtree(path("dst"))
    os.makedirs(path("dst"))
    open(path("dst/a.txt"), "w").write("mine\n")
    r = extract(arch, to=path("dst"))
    check("extract over a file: the question names it", r["code"] == "CONFIRM_REQUIRED" and "a.txt" in r["hint"], r)
    other = make_zip("mc2.zip", [("a.txt", b"other", None, None)])
    r2 = extract(other, to=path("dst"), confirm=r["confirm"])
    check("extract: a token of another archive does not work", r2["code"] == "CONFIRM_REQUIRED"
          and open(path("dst/a.txt")).read() == "mine\n", r2)
    # a link to a folder in the archive stays a link when merged
    os.makedirs(path("dst2"))
    r = extract(make_zip("ln.zip", [("real/", None, None, None), ("real/f.txt", b"x", None, None), lnk("alias", "real")]),
                to=path("dst2"))
    check("merge keeps a link to a folder a link", r["ok"] and os.path.islink(path("dst2/alias")), r)
    # making an archive: a half-made one in the way is not followed
    os.makedirs(path("mk"))
    open(path("mk/f.txt"), "w").write("x")
    os.symlink(path("elsewhere.txt"), path("mk.zip.osyr-part"))
    r = res(archive.do_create(ns(sources=[path("mk")], to=path("mk.zip"))))
    check("create: a link where the half-made file goes is refused, not followed",
          r["code"] == "ARCHIVE_EXISTS" and not os.path.exists(path("elsewhere.txt")), r)
    os.unlink(path("mk.zip.osyr-part"))

    # --- device files, pipes, setuid ----------------------------------------------------------
    refused("tar char device", make_tar("d1.tar.gz", [tinfo("null", tarfile.CHRTYPE)]), "ARCHIVE_UNSAFE_DEVICE")
    refused("tar block device", make_tar("d2.tar.gz", [tinfo("sda", tarfile.BLKTYPE)]), "ARCHIVE_UNSAFE_DEVICE")
    refused("tar fifo", make_tar("d3.tar.gz", [tinfo("pipe", tarfile.FIFOTYPE)]), "ARCHIVE_UNSAFE_DEVICE")
    zi = zipfile.ZipInfo("dev")
    zi.create_system = 3
    zi.external_attr = (stat.S_IFCHR | 0o666) << 16
    with zipfile.ZipFile(path("d4.zip"), "w") as z:
        z.writestr(zi, b"")
    refused("zip device", path("d4.zip"), "ARCHIVE_UNSAFE_DEVICE")
    refused("tar setuid", make_tar("u1.tar.gz", [tinfo("su", data=b"x", mode=0o4755)]), "ARCHIVE_UNSAFE_SETUID")
    refused("tar setgid", make_tar("u2.tar.gz", [tinfo("sg", data=b"x", mode=0o2755)]), "ARCHIVE_UNSAFE_SETUID")
    refused("zip setuid", make_zip("u3.zip", [("su", b"x", 0o4755, None)]), "ARCHIVE_UNSAFE_SETUID")
    r = res(archive.do_list(ns(path=path("u3.zip"))))
    check("list says what extracting would refuse", r["ok"] and r["data"]["would_refuse"] == "ARCHIVE_UNSAFE_SETUID", r)

    # --- bombs -----------------------------------------------------------------------------------
    old = archive.FLOOR, archive.MAX_ENTRIES
    archive.FLOOR = 1 << 20
    bomb = make_zip("bomb.zip", [("zeros.bin", b"\0" * (30 << 20), None, None)])
    check("the bomb is small", os.path.getsize(bomb) < 100_000, os.path.getsize(bomb))
    r = refused("zip bomb (declared sizes)", bomb, "ARCHIVE_TOO_BIG")
    check("zip bomb: sizes in the answer", r["data"].get("cap") and r["data"].get("bytes", 0) > r["data"]["cap"], r["data"])
    r = res(archive.do_test(ns(path=bomb)))
    check("zip bomb: test refuses too", r["code"] == "ARCHIVE_TOO_BIG", r)
    r = res(archive.do_list(ns(path=bomb)))
    check("zip bomb: list still lists, with the warning", r["ok"] and r["data"]["would_refuse"] == "ARCHIVE_TOO_BIG", r)
    refused("tar bomb", make_tar("bomb.tar.xz", [tinfo("zeros.bin", data=b"\0" * (30 << 20))], "w:xz"), "ARCHIVE_TOO_BIG")
    # an archive that lies about its sizes: only the bytes that really come out count
    real = archive.zip_entries
    archive.zip_entries = lambda zf: [dict(e, size=1) for e in real(zf)]
    refused("zip bomb that lies about its sizes", bomb, "ARCHIVE_TOO_BIG")
    archive.zip_entries = real
    archive.FLOOR = old[0]
    archive.MAX_ENTRIES = 100
    refused("too many files", make_zip("many.zip", [(f"f{i}", b"", None, None) for i in range(200)]), "ARCHIVE_TOO_MANY")
    archive.MAX_ENTRIES = old[1]
    # more than the free space
    real_free = archive.free_space
    archive.free_space = lambda folder: 10 << 20
    refused("not enough free space", make_zip("fits.zip", [("a", b"x" * (50 << 20), None, None)]), "ARCHIVE_TOO_BIG")
    archive.free_space = lambda folder: 0
    refused("no free space at all", make_zip("fits2.zip", [("a", b"x", None, None)]), "ARCHIVE_NO_SPACE")
    archive.free_space = real_free

    # --- damaged and not archives ------------------------------------------------------------------
    open(path("junk.zip"), "wb").write(b"PK\x03\x04" + os.urandom(300))
    refused("a damaged zip", path("junk.zip"), "ARCHIVE_UNREADABLE")
    open(path("notes.txt"), "w").write("just text\n")
    refused("not an archive", path("notes.txt"), "ARCHIVE_UNKNOWN")
    good = make_zip("cut.zip", [("a.bin", os.urandom(5000), None, None)])
    data = open(good, "rb").read()
    open(path("cut.zip"), "wb").write(data[:len(data) // 2])
    refused("a zip cut in half", path("cut.zip"), "ARCHIVE_UNREADABLE")
    r = res(archive.do_extract(ns(path=path("nothing.zip"))))
    check("a missing archive", r["code"] == "FILES_NOT_FOUND", r)

    # --- passwords -----------------------------------------------------------------------------------
    pw_zip = crypt_zip("secret.zip", "inside.txt", b"the contents\n", "hunter2-correct")
    r = res(archive.do_list(ns(path=pw_zip)))
    check("list a zip with a password: names without it", r["ok"] and r["data"]["encrypted"], r)
    r = refused("password: none given (the chat asks the person)", pw_zip, "ARCHIVE_PASSWORD_REQUIRED")
    check("password: the answer says a password is needed", r["data"].get("password_needed") is True)
    sys.stdin = io.StringIO("wrong-one\n")
    r = refused("password: wrong", pw_zip, "ARCHIVE_WRONG_PASSWORD", password_stdin=True)
    sys.stdin = io.StringIO("hunter2-correct\n")
    r = extract(pw_zip, password_stdin=True)
    d = r["data"].get("to", "").replace("~", HOME)
    check("password: the right one", r["ok"] and open(os.path.join(d, "inside.txt")).read() == "the contents\n", r)
    check("password: not in the result", "hunter2" not in json.dumps(r))
    sys.stdin = io.StringIO("hunter2-correct\n")
    check("password: test", res(archive.do_test(ns(path=pw_zip, password_stdin=True)))["ok"])
    sys.stdin = sys.__stdin__

    # --- the traces: counts, sizes and codes; never a name or a password ---------------------------------
    log = open(trace.log_path()).read() if os.path.exists(trace.log_path()) else ""
    check("traces: there are counts", "entries=" in log and "bytes=" in log and "fmt=zip" in log, log[-300:])
    check("traces: codes", "ARCHIVE_UNSAFE_NAME" in log and "ARCHIVE_TOO_BIG" in log, log[-300:])
    check("traces: no file name, no password, no path",
          SECRET_NAME not in log and "hunter2" not in log and "proj" not in log and "evil" not in log and HOME not in log,
          [l for l in log.splitlines() if "proj" in l or "evil" in l][:2])

    # --- .7z with bsdtar -----------------------------------------------------------------------------------
    if archive.BSDTAR:
        import subprocess
        fresh()
        os.makedirs(path("src/sub"))
        open(path("src/one.txt"), "w").write("one\n")
        open(path("src/sub/two.txt"), "w").write("two\n")
        r = res(archive.do_create(ns(sources=[path("src")], format="7z")))
        check("create 7z", r["ok"] and r["data"]["format"] == "7z" and open(path("src.7z"), "rb").read(6) == b"7z\xbc\xaf'\x1c", r)
        r = res(archive.do_list(ns(path=path("src.7z"))))
        check("list 7z", r["ok"] and r["data"]["format"] == "7z" and r["data"]["entries"] == 4, r)
        check("test 7z", res(archive.do_test(ns(path=path("src.7z"))))["ok"])
        r = extract(path("src.7z"))
        d = r["data"].get("to", "").replace("~", HOME)
        check("extract 7z", r["ok"] and open(os.path.join(d, "src/sub/two.txt")).read() == "two\n" and not left_over(), r)

        # a member really named ../one.txt (bsdtar -P keeps the name as given)
        shutil.rmtree(path("slipdir"), ignore_errors=True)
        os.makedirs(path("slipdir/inner"))
        open(path("slipdir/one.txt"), "w").write("one\n")
        subprocess.run([archive.BSDTAR, "--format", "7zip", "-cPf", path("slip.7z"), "-C", path("slipdir/inner"),
                        "../one.txt"], check=True, stderr=subprocess.DEVNULL)
        check("7z slip: the archive really holds ../", b"../one.txt" in subprocess.run(
            [archive.BSDTAR, "-tPf", path("slip.7z")], capture_output=True).stdout)
        refused("7z slip", path("slip.7z"), "ARCHIVE_UNSAFE_NAME")
        os.symlink("/etc/passwd", path("src/abs-link"))
        subprocess.run([archive.BSDTAR, "--format", "7zip", "-cf", path("lnk.7z"), "-C", path(), "src/abs-link"], check=True)
        refused("7z symlink absolute", path("lnk.7z"), "ARCHIVE_UNSAFE_LINK")
        os.unlink(path("src/abs-link"))
        os.symlink("../../..", path("src/up-link"))
        subprocess.run([archive.BSDTAR, "--format", "7zip", "-cf", path("lnk2.7z"), "-C", path(), "src/up-link"], check=True)
        refused("7z symlink up", path("lnk2.7z"), "ARCHIVE_UNSAFE_LINK")
        open(path("src/su"), "w").write("x")
        os.chmod(path("src/su"), 0o4755)
        subprocess.run([archive.BSDTAR, "--format", "7zip", "-cf", path("su.7z"), "-C", path(), "src/su"], check=True)
        refused("7z setuid", path("su.7z"), "ARCHIVE_UNSAFE_SETUID")
        old = archive.FLOOR
        archive.FLOOR = 1 << 20
        open(path("zeros.bin"), "wb").write(b"\0" * (30 << 20))
        subprocess.run([archive.BSDTAR, "--format", "7zip", "-cf", path("bomb.7z"), "-C", path(), "zeros.bin"], check=True)
        refused("7z bomb", path("bomb.7z"), "ARCHIVE_TOO_BIG")
        archive.FLOOR = old
        # the tree is checked after bsdtar too: a stand-in bsdtar that writes a link out of the folder
        shim = path("fake-bsdtar")
        open(shim, "w").write("#!/bin/sh\ncase \"$1\" in\n -tf) echo ok.txt;;\n -tvf) echo '-rw-r--r--  0 0 0 1 Jan  1 00:00 ok.txt';;\n"
                              " -x) shift; while [ \"$1\" != -C ]; do shift; done; ln -s /etc \"$2/escape\"; echo hi > \"$2/ok.txt\";;\nesac\n")
        os.chmod(shim, 0o755)
        real_bsd = archive.BSDTAR
        archive.BSDTAR = shim
        refused("a program that writes a link out of the folder: caught afterwards", path("src.7z"), "ARCHIVE_UNSAFE_LINK")
        archive.BSDTAR = real_bsd
    else:
        print("note: bsdtar not found: the .7z cases were skipped")

    # reading an archive as text points at the archive command (12 Dec 2026: pilot 5, archive-extract)
    with open(path("readme.zip"), "wb") as fh:
        fh.write(b"PK\x03\x04" + b"\0" * 40)
    r = files.read(types.SimpleNamespace(path=path("readme.zip"), start=0))
    check("read-zip-points-to-archive", not r.ok and r.code == "FILES_BINARY" and "osyr files archive list" in (r.hint or "")
          and r.data.get("archive"), r.as_dict())
    with open(path("blob.bin"), "wb") as fh:
        fh.write(b"\x7fELF" + b"\0" * 40)
    r = files.read(types.SimpleNamespace(path=path("blob.bin"), start=0))
    check("read-other-binary-unchanged", r.code == "FILES_BINARY" and "archive list" not in (r.hint or ""), r.as_dict())

    # a document the Documents application owns says how to delete it undoably (12 Dec 2026, docs-delete-restore)
    os.makedirs(os.path.join(HOME, "Documents", ".trash"), exist_ok=True)
    for n in ("Documents/old flat inventory.odt", "Documents/plain.txt", "Documents/.trash/gone inventory.odt"):
        with open(os.path.join(HOME, n), "w") as fh:
            fh.write("x")
    r = files.find(types.SimpleNamespace(words=["inventory"], inside="~/Documents", content=False, confirm=None))
    check("find-odt-says-documents-delete", r.ok and "documents_delete" in (r.hint or "") and "documents_undo" in r.hint
          and "old flat inventory.odt" in r.hint and "shell rm" in r.hint, r.as_dict())
    r = files.find(types.SimpleNamespace(words=["plain"], inside="~/Documents", content=False, confirm=None))
    check("find-txt-no-delete-hint", r.ok and "documents_delete" not in (r.hint or ""), r.as_dict())
    r = files.list_(types.SimpleNamespace(path="~/Documents"))
    check("list-documents-says-delete", r.ok and "documents_delete" in (r.hint or ""), r.as_dict())
    check("list-elsewhere-no-hint", files.list_(types.SimpleNamespace(path="~")).hint is None)

    print(f"{COUNT[0] - len(FAILED)}/{COUNT[0]} archive cases pass")
    shutil.rmtree(HOME, ignore_errors=True)
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
