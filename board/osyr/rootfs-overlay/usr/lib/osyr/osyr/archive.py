"""osyr files archive — list, test, extract and create .zip, .tar(.gz/.xz/.zst/.bz2), .7z and .rar.

  list     what is inside, without extracting
  test     read all of it and say whether it is sound (extracts nothing)
  extract  into a NEW folder next to the archive (or --to): nothing is ever written over a file
           that is there without the person's yes (CONFIRM_REQUIRED, the same token as the others)
  create   a zip (or --format tar.gz|tar.xz|tar.zst|7z) of files and folders; a rar cannot be made

Zip and tar are read with Python's zipfile and tarfile; .7z and .rar with libarchive's bsdtar (it
reads them; encrypted ones it cannot). Nothing here ever lets an archive decide where it writes:

- Everything is checked BEFORE a byte is written: names (no absolute path, no '..'), links (a
  symlink must stay inside the new folder; a hard link must name an earlier file), device files,
  fifos and the setuid/setgid bits are refused (the whole archive, with a code), and so is an
  archive with more than MAX_ENTRIES entries or more bytes than the cap (10 times the archive, at
  least FLOOR, and at most the free space minus MARGIN).
- It is extracted into a hidden folder of its own beside the destination and, for zip and tar, by
  this file's own code (files and folders first, symlinks last, never through a link, never over a
  name used twice). The actual bytes are counted while they are written, whatever the archive said.
  Whatever program wrote the folder, it is then checked again (real paths of the links, device
  files, setuid, hard links to outside) and only then moved to its place.
- A password is typed by the person (a prompt in the terminal; the chat asks for it privately and
  gives it to the command on stdin). It is never an argument, never in a result and never traced.
- list, test and extract read in a child process with a memory and a CPU limit (in_child), and tarfile's header
  readers have limits of their own (GuardedInfo): a crafted header ends as a refusal, never as gigabytes.
- The traces (tools.log) get counts, sizes and codes: never a name.
"""
import errno
import hashlib
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile

from . import files, shellguard, term, trace, zones
from .result import Result, fail

MAX_ENTRIES = 50_000
RATIO = 10                  # bytes out per byte of archive...
FLOOR = 64 << 20            # ...but always at least this much (a small text archive packs far better than 10x)
MARGIN = 256 << 20          # free space that is always left
LIST_MAX = 60
MAX_NAME = 4096
MAX_PART = 255
MAX_DEPTH = 64
CHUNK = 1 << 20
BSDTAR = os.environ.get("OSYR_BSDTAR") or shutil.which("bsdtar")
CREATE_FORMATS = ("zip", "tar", "tar.gz", "tar.xz", "tar.zst", "tar.bz2", "7z")
SUFFIXES = (".tar.gz", ".tar.xz", ".tar.zst", ".tar.bz2", ".tgz", ".txz", ".tbz2", ".tzst",
            ".zip", ".tar", ".7z", ".rar")


class Refused(Exception):
    def __init__(self, code, hint, **data):
        super().__init__(code)
        self.code, self.hint, self.data = code, hint, data

    def result(self):
        return fail(self.code, self.hint, self.data)


# ---------------------------------------------------------------- what kind of archive it is

def kind_of(path):
    """'zip', 'tar', '7z' or 'rar', from the first bytes (the name only decides when they say nothing)."""
    try:
        with open(path, "rb") as f:
            head = f.read(512)
    except OSError as e:
        raise Refused("FILES_UNREADABLE", None, error=e.strerror or "")
    if head[:4] in (b"PK\x03\x04", b"PK\x05\x06"):
        return "zip"
    if head[:6] == b"7z\xbc\xaf\x27\x1c":
        return "7z"
    if head[:7] == b"Rar!\x1a\x07\x00" or head[:8] == b"Rar!\x1a\x07\x01\x00":
        return "rar"
    if head[:2] == b"\x1f\x8b" or head[:6] == b"\xfd7zXZ\x00" or head[:3] == b"BZh" or head[:4] == b"\x28\xb5\x2f\xfd" \
            or head[257:262] == b"ustar":
        return "tar"
    low = path.lower()
    if low.endswith((".tar", ".tgz", ".txz", ".tbz2", ".tzst")) or ".tar." in low:
        return "tar"
    raise Refused("ARCHIVE_UNKNOWN", "Not a zip, tar, 7z or rar archive.")


def stem_of(path):
    base = os.path.basename(path)
    for s in SUFFIXES:
        if base.lower().endswith(s) and len(base) > len(s):
            return base[:-len(s)]
    return base.rsplit(".", 1)[0] if "." in base[1:] else base


# ---------------------------------------------------------------- the entries of an archive
# Every reader gives the same thing: a list of entries {"name", "type", "size", "mode", "target", "ref"}
# type: file | dir | symlink | hardlink | other

def clean_name(raw):
    """The name as a relative path of plain parts, or None for the root ('./'); Refused if it can lead out."""
    if not isinstance(raw, str) or "\x00" in raw or "\n" in raw or "\r" in raw:
        raise Refused("ARCHIVE_UNSAFE_NAME", "The archive has a name that cannot be a file name; it is not opened.")
    n = raw.replace("\\", "/")
    if n.startswith("/") or re.match(r"[A-Za-z]:", n):
        raise Refused("ARCHIVE_UNSAFE_NAME", "The archive has files with an absolute path (a way to write "
                      "over the system); nothing was extracted.")
    parts = [p for p in n.split("/") if p not in ("", ".")]
    if ".." in parts:
        raise Refused("ARCHIVE_UNSAFE_NAME", "The archive has files that climb out of their folder ('..'); "
                      "nothing was extracted.")
    if not parts:
        return None
    if len(parts) > MAX_DEPTH or len(n) > MAX_NAME or any(len(p) > MAX_PART for p in parts):
        raise Refused("ARCHIVE_UNSAFE_NAME", "The archive has names that are too long or too deep.")
    return "/".join(parts)


def zip_entries(zf):
    out = []
    for info in zf.infolist():
        mode = (info.external_attr >> 16) & 0xFFFF if info.create_system == 3 else 0
        fmt = stat.S_IFMT(mode)
        raw = info.filename
        if info.is_dir():
            kind = "dir"
        elif fmt == stat.S_IFLNK:
            kind = "symlink"
        elif fmt in (stat.S_IFCHR, stat.S_IFBLK, stat.S_IFIFO, stat.S_IFSOCK):
            kind = "other"
        else:
            kind = "file"
        target = None
        if kind == "symlink":
            if info.file_size > 4096 or info.flag_bits & 1:
                raise Refused("ARCHIVE_UNSAFE_LINK", "The archive has a link that cannot be checked.")
            target = zf.read(info).decode("utf-8", "replace")
        out.append({"raw": raw, "type": kind, "size": info.file_size, "mode": mode & 0o7777, "target": target,
                    "ref": info, "enc": bool(info.flag_bits & 1)})
    return out


HEADER_READ_MAX = 2 << 20   # tarfile reads a GNU long name or a pax header whole: one read this big is refused
HEADER_BYTES_MAX = 4 << 20  # all the extension headers in front of one member together
HEADER_CHAIN_MAX = 4        # headers in front of one member (a global pax, a per-file pax; a GNU long link and name)
PAX_RECORDS_MAX = 10_000    # records in one pax header (a path, times, a few dozen xattrs in real archives)
SPARSE_MAX = 1 << 17        # regions of one sparse file (GNU extension blocks, or the pax sparse 1.0 map)
ZSTD_WINDOW_MB = 128        # what Python's zstd decoder accepts by default (zstd --long=27); larger is refused

ABSURD = "The archive has headers far larger or more numerous than any real archive needs; it is not opened."


def absurd(what):
    return Refused("ARCHIVE_UNSAFE_NAME", ABSURD, header=what)


class Guard:
    """The unpacked stream under tarfile, refusing the one huge read a crafted long-name or pax header asks for.
    unread() gives back bytes GuardedInfo looked at first (a pax header's records are counted before tarfile
    parses them)."""

    def __init__(self, f):
        self._f = f
        self._back = b""

    def read(self, n=-1):
        if n is None or n < 0 or n > HEADER_READ_MAX:
            raise absurd("read")
        if self._back:
            out, self._back = self._back[:n], self._back[n:]
            if len(out) < n:
                out += self._f.read(n - len(out))
            return out
        return self._f.read(n)

    def unread(self, data):
        self._back = data + self._back

    def tell(self):
        return self._f.tell() - len(self._back)

    def seek(self, pos, whence=0):
        if whence == 1:
            pos, whence = self.tell() + pos, 0
        self._back = b""
        return self._f.seek(pos, whence)

    def __getattr__(self, name):
        return getattr(self._f, name)


EXT_TYPES = (tarfile.GNUTYPE_LONGNAME, tarfile.GNUTYPE_LONGLINK, tarfile.XHDTYPE, tarfile.XGLTYPE,
             tarfile.SOLARIS_XHDTYPE)
PAX_FILE_TYPES = (tarfile.XHDTYPE, tarfile.SOLARIS_XHDTYPE)
tarfile_mod = tarfile   # (in GuardedInfo's methods, "tarfile" is the TarFile being read, as in the stdlib)


class GuardedInfo(tarfile.TarInfo):
    """tarfile's header readers with limits, so that no header makes it hold more than a few MB:

    - a GNU long name or a pax header bigger than HEADER_READ_MAX is refused before it is read (Guard alone
      stopped it only while tarfile asked for it in one read: Python 3.14.5 and later read it 1 MiB at a time,
      gh-151497, and the image's 3.14.8 took 2 GB for a 1 MB .tar.gz claiming a 1000 MB name, 18 Dec 2026);
    - the extension headers in front of one member are at most HEADER_CHAIN_MAX and HEADER_BYTES_MAX together,
      and a per-file pax header followed by another is refused (tarfile keeps every buffer of such a chain and
      recurses once per header: 82 KB of .tar.gz held 672 MB, and 5,000 tiny ones ran out of stack);
    - a pax header has at most PAX_RECORDS_MAX records;
    - a sparse file has at most SPARSE_MAX regions, in GNU extension blocks (tarfile read them while the archive
      said "one more": 2.9 GB) or in a pax 1.0 map (whose declared count it trusted: MemoryError).
    The limits are far above what tar, bsdtar and Python write (checked with GNU tar: 300-character paths,
    sparse files in every format, xattrs). The process that reads also has a memory limit (in_child)."""

    def _proc_member(self, tarfile):
        depth = getattr(tarfile, "_osyr_depth", 0)
        if depth == 0:
            tarfile._osyr_bytes, tarfile._osyr_pax = 0, False
        if self.type in EXT_TYPES:
            if depth >= HEADER_CHAIN_MAX:
                raise absurd("chain")
            if self.type in PAX_FILE_TYPES:
                if tarfile._osyr_pax:
                    raise absurd("pax-chain")
                tarfile._osyr_pax = True
            self._count(tarfile, self.size)
        tarfile._osyr_depth = depth + 1
        try:
            return super()._proc_member(tarfile)
        finally:
            tarfile._osyr_depth = depth

    def _count(self, tarfile, n):
        if n > HEADER_READ_MAX:
            raise absurd("size")
        tarfile._osyr_bytes = getattr(tarfile, "_osyr_bytes", 0) + n
        if tarfile._osyr_bytes > HEADER_BYTES_MAX:
            raise absurd("bytes")

    def _proc_gnulong(self, tarfile):
        if self.size > HEADER_READ_MAX:
            raise absurd("size")
        return super()._proc_gnulong(tarfile)

    def _proc_pax(self, tarfile):
        if self.size > HEADER_READ_MAX:
            raise absurd("size")
        f = tarfile.fileobj
        if isinstance(f, Guard):
            want, buf = self._block(self.size), b""
            while len(buf) < want:
                part = f.read(min(CHUNK, want - len(buf)))
                if not part:
                    break
                buf += part
            f.unread(buf)
            if buf[:self.size].count(b"\n") > PAX_RECORDS_MAX:
                raise absurd("pax-records")
        return super()._proc_pax(tarfile)

    def _proc_sparse(self, tarfile):
        structs, isextended, origsize = self._sparse_structs
        del self._sparse_structs
        while isextended:
            if len(structs) > SPARSE_MAX:
                raise absurd("sparse")
            self._count(tarfile, tarfile_mod.BLOCKSIZE)
            buf = tarfile.fileobj.read(tarfile_mod.BLOCKSIZE)
            if len(buf) < tarfile_mod.BLOCKSIZE:
                raise tarfile_mod.ReadError("unexpected end of data")
            pos = 0
            for _ in range(21):
                try:
                    offset = tarfile_mod.nti(buf[pos:pos + 12])
                    numbytes = tarfile_mod.nti(buf[pos + 12:pos + 24])
                except ValueError:
                    break
                if offset and numbytes:
                    structs.append((offset, numbytes))
                pos += 24
            isextended = bool(buf[504])
        self.sparse = structs
        self.offset_data = tarfile.fileobj.tell()
        tarfile.offset = self.offset_data + self._block(self.size)
        self.size = origsize
        return self

    def _proc_gnusparse_10(self, next, pax_headers, tarfile):
        sparse = []
        buf = tarfile.fileobj.read(tarfile_mod.BLOCKSIZE)
        self._count(tarfile, tarfile_mod.BLOCKSIZE)
        fields, _, buf = buf.partition(b"\n")
        try:
            fields = int(fields)
        except ValueError:
            raise tarfile_mod.InvalidHeaderError("invalid header") from None
        if not 0 <= fields <= SPARSE_MAX:
            raise absurd("sparse")
        while len(sparse) < fields * 2:
            if b"\n" not in buf:
                more = tarfile.fileobj.read(tarfile_mod.BLOCKSIZE)
                if not more or len(buf) > 64:
                    raise tarfile_mod.InvalidHeaderError("invalid header")
                self._count(tarfile, tarfile_mod.BLOCKSIZE)
                buf += more
            number, buf = buf.split(b"\n", 1)
            try:
                sparse.append(int(number))
            except ValueError:
                raise tarfile_mod.InvalidHeaderError("invalid header") from None
        next.offset_data = tarfile.fileobj.tell()
        next.sparse = list(zip(sparse[::2], sparse[1::2]))


def open_tar(path):
    with open(path, "rb") as f:
        head = f.read(6)
    if head[:2] == b"\x1f\x8b":
        import gzip
        raw = gzip.open(path, "rb")
    elif head[:6] == b"\xfd7zXZ\x00":
        import lzma
        raw = lzma.open(path, "rb")
    elif head[:3] == b"BZh":
        import bz2
        raw = bz2.open(path, "rb")
    elif head[:4] == b"\x28\xb5\x2f\xfd":
        from compression import zstd   # (Python 3.14)
        raw = zstd.open(path, "rb")
    else:
        raw = open(path, "rb")
    try:
        return tarfile.open(fileobj=Guard(raw), mode="r:", tarinfo=GuardedInfo)
    except BaseException:
        raw.close()
        raise


def tar_entries(tf):
    out = []
    for ti in tf:
        kind = ("dir" if ti.isdir() else "symlink" if ti.issym() else "hardlink" if ti.islnk()
                else "file" if ti.isreg() else "other")
        out.append({"raw": ti.name, "type": kind, "size": ti.size if kind == "file" else 0,
                    "mode": ti.mode & 0o7777, "target": ti.linkname if kind in ("symlink", "hardlink") else None,
                    "ref": ti, "enc": False})
        if len(out) > MAX_ENTRIES:
            break
    return out


LIST_LINE = re.compile(r"^([-dlhcbps])([rwxsStT-]{9})[+@.]?\s+\d+\s+\S+\s+\S+\s+(\d+)\s+"
                       r"(?:\w{3}\s+\d{1,2}\s+(?:\d{4}|\d\d:\d\d)|\d{4}-\d\d-\d\d\s+\d\d:\d\d)\s(.*)$")


def bsdtar_entries(path):
    """The entries of a 7z or rar from bsdtar's listing (names with -tf; types, sizes and modes best-effort
    from -tvf: the tree is checked again after extracting)."""
    if not BSDTAR:
        raise Refused("ARCHIVE_TOOL_MISSING", "This OSYR image cannot open .7z and .rar files yet.")
    names = run_list([BSDTAR, "-tf", path])
    verbose = run_list([BSDTAR, "-tvf", path])
    parsed = []
    for line in verbose:
        m = LIST_LINE.match(line)
        if m:
            t, perm, size, rest = m.groups()
            mode = 0
            for i, ch in enumerate(perm):
                if ch in "rwxst":
                    mode |= 1 << (8 - i)
            if perm[2] in "sS":
                mode |= 0o4000
            if perm[5] in "sS":
                mode |= 0o2000
            parsed.append({"t": t, "mode": mode, "size": int(size), "rest": rest})
    use = len(parsed) == len(names)
    out = []
    for i, name in enumerate(names):
        e = {"raw": name, "type": "file", "size": 0, "mode": 0, "target": None, "ref": None, "enc": False}
        if name.endswith("/"):
            e["type"] = "dir"
        if use:
            p = parsed[i]
            e["size"], e["mode"] = p["size"], p["mode"]
            e["type"] = {"-": "file", "d": "dir", "l": "symlink", "h": "hardlink"}.get(p["t"], "other")
            if p["t"] == "l" and " -> " in p["rest"]:
                e["target"] = p["rest"].split(" -> ", 1)[1]
            elif p["t"] == "h" and " link to " in p["rest"]:
                e["target"] = p["rest"].split(" link to ", 1)[1]
            elif p["t"] in "lh":
                raise Refused("ARCHIVE_UNSAFE_LINK", "The archive has a link that cannot be checked.")
        out.append(e)
    return out


def run_list(cmd):
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
                         stdin=subprocess.DEVNULL)
    lines = []
    try:
        for line in p.stdout:
            lines.append(line.rstrip("\n"))
            if len(lines) > MAX_ENTRIES + 1:
                p.kill()
                raise Refused("ARCHIVE_TOO_MANY", f"More than {MAX_ENTRIES} files in the archive: not opened.",
                              entries=len(lines))
        err = p.stderr.read()
        p.wait(timeout=600)
    finally:
        if p.poll() is None:
            p.kill()
        p.wait()
    if p.returncode != 0:
        bad_password(err)
        raise Refused("ARCHIVE_UNREADABLE", "It could not be read: damaged, or not an archive.",
                      error=err.strip()[-200:])
    return lines


def bad_password(err):
    low = (err or "").lower()
    if any(w in low for w in ("encrypted", "passphrase", "password")):
        raise Refused("ARCHIVE_ENCRYPTED_UNSUPPORTED", "This archive is password-protected in a way OSYR "
                      "cannot open (encrypted 7z and rar). Zip with a password does work.")


# ---------------------------------------------------------------- the rules, before anything is written

def free_space(folder):
    try:
        return shutil.disk_usage(folder).free
    except OSError:
        return 0


def cap_for(archive, folder):
    """The most bytes an extraction may write: 10x the archive (at least FLOOR), and the free space minus MARGIN."""
    cap = max(os.path.getsize(archive) * RATIO, FLOOR)
    free = free_space(folder)
    room = free - min(MARGIN, free // 10)
    if room <= 0:
        raise Refused("ARCHIVE_NO_SPACE", "There is not enough free space to extract it.", free=free_space(folder))
    return min(cap, room)


def inside(folder, target, links, depth=0):
    """Does this link, followed through the archive's other links, stay inside the extraction folder?"""
    return inside_stack(folder, target, links, depth) is not None


def inside_stack(folder, target, links, depth):
    stack = [p for p in folder.split("/") if p]
    for comp in target.split("/"):
        if comp in ("", "."):
            continue
        if comp == "..":
            if not stack:
                return None
            stack.pop()
            continue
        stack.append(comp)
        here = "/".join(stack)
        if here in links:
            if depth > 20 or links[here].startswith("/"):
                return None
            stack.pop()
            stack = inside_stack("/".join(stack), links[here], links, depth + 1)
            if stack is None:
                return None
    return stack


def check_entries(entries, cap):
    """Refuse the whole archive if any entry can do harm. Returns the entries with a clean 'name'."""
    if len(entries) > MAX_ENTRIES:
        raise Refused("ARCHIVE_TOO_MANY", f"More than {MAX_ENTRIES} files in the archive: not opened.",
                      entries=len(entries))
    total, files_seen, out = 0, set(), []
    links = {}
    for e in entries:
        if e["type"] == "symlink":
            n = clean_name(e["raw"])
            if n:
                links[n] = (e["target"] or "").replace("\\", "/")
    for e in entries:
        name = clean_name(e["raw"])
        if name is None:
            continue
        e["name"] = name
        parts = name.split("/")
        if any("/".join(parts[:i]) in links for i in range(1, len(parts))):
            raise Refused("ARCHIVE_UNSAFE_LINK", "The archive puts files inside a link; nothing was extracted.")
        if e["type"] == "other":
            raise Refused("ARCHIVE_UNSAFE_DEVICE", "The archive has device files or pipes, which are never "
                          "extracted; nothing was extracted.")
        if e["mode"] & 0o6000:
            raise Refused("ARCHIVE_UNSAFE_SETUID", "The archive has programs with the setuid or setgid bit; "
                          "nothing was extracted.")
        if e["type"] == "symlink":
            t = (e["target"] or "").replace("\\", "/")
            if not t or t.startswith("/") or "\x00" in t or not inside(posixpath.dirname(name), t, links):
                raise Refused("ARCHIVE_UNSAFE_LINK", "The archive has links that point outside their folder; "
                              "nothing was extracted.")
        elif e["type"] == "hardlink":
            try:
                t = clean_name(e["target"] or "")
            except Refused:
                t = None
            if not t or t not in files_seen:
                raise Refused("ARCHIVE_UNSAFE_LINK", "The archive has links that point outside their folder; "
                              "nothing was extracted.")
            e["target_name"] = t
            e["size"] = 0
        elif e["type"] == "file":
            files_seen.add(name)
        total += max(0, e["size"])
        if total > cap:
            raise Refused("ARCHIVE_TOO_BIG", "The archive would unpack to far more than its size (a 'zip bomb', "
                          "or just very big): nothing was extracted.", entries=len(entries), bytes=total, cap=cap)
        out.append(e)
    return out


# ---------------------------------------------------------------- writing (zip and tar: this file's own code)

def mode_for(mode, is_dir=False):
    return 0o755 if is_dir or mode & 0o111 else 0o644


def write_tree(entries, opener, stage, cap):
    """Files and folders first, then links; never through a link; a name twice is refused. Returns (files, bytes)."""
    total, count = 0, 0
    links = []
    for e in entries:
        path = os.path.join(stage, e["name"])
        if e["type"] == "dir":
            make_parent(path, stage)
            try:
                os.makedirs(path, mode=0o755, exist_ok=True)
            except (FileExistsError, NotADirectoryError) as ex:
                raise Refused("ARCHIVE_UNSAFE_NAME", "The archive uses the same name for a file and a folder; "
                              "nothing was extracted.") from ex
            if not os.path.isdir(path) or os.path.islink(path):
                raise Refused("ARCHIVE_UNSAFE_NAME", "The archive uses the same name for a file and a folder.")
        elif e["type"] in ("symlink",):
            links.append(e)
        else:
            make_parent(path, stage)
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            except OSError as ex:
                raise Refused("ARCHIVE_UNSAFE_NAME", "The archive uses the same name twice or in two ways; "
                              "nothing was extracted.") from ex
            with os.fdopen(fd, "wb") as out:
                if e["type"] == "hardlink":
                    src = os.path.join(stage, e["target_name"])
                    with open(src, "rb") as f:
                        total = copy(f, out, total, cap)
                else:
                    with opener(e) as f:
                        total = copy(f, out, total, cap)
                os.fchmod(out.fileno(), mode_for(e["mode"]))
            count += 1
    for e in links:
        path = os.path.join(stage, e["name"])
        make_parent(path, stage)
        try:
            os.symlink(e["target"].replace("\\", "/"), path)
        except OSError as ex:
            raise Refused("ARCHIVE_UNSAFE_NAME", "The archive uses the same name twice or in two ways; "
                          "nothing was extracted.") from ex
        count += 1
    return count, total


def make_parent(path, stage=None):
    try:
        os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
        if stage:   # (whatever the names said, the real folder must be inside the stage)
            real, top = os.path.realpath(os.path.dirname(path)), os.path.realpath(stage)
            if real != top and not real.startswith(top + os.sep):
                raise Refused("ARCHIVE_UNSAFE_LINK", "The archive puts files inside a link; nothing was extracted.")
    except (FileExistsError, NotADirectoryError) as ex:
        raise Refused("ARCHIVE_UNSAFE_NAME", "The archive uses the same name for a file and a folder; "
                      "nothing was extracted.") from ex


def copy(src, dst, total, cap):
    while True:
        block = src.read(CHUNK)
        if not block:
            return total
        total += len(block)
        if total > cap:   # (the archive's own sizes are not believed: these are the bytes that came out)
            raise Refused("ARCHIVE_TOO_BIG", "The archive unpacks to far more than its size (a 'zip bomb'): "
                          "stopped, nothing was kept.", bytes=total, cap=cap)
        dst.write(block)


def verify_tree(stage, cap):
    """The folder as it is on disk, whoever wrote it. Returns (entries, bytes); Refused if anything is wrong."""
    root = os.path.realpath(stage)
    seen, links, entries, total = {}, [], 0, 0
    for base, dirs, names in os.walk(stage, followlinks=False):
        for n in dirs + names:
            p = os.path.join(base, n)
            st = os.lstat(p)
            entries += 1
            if entries > MAX_ENTRIES:
                raise Refused("ARCHIVE_TOO_MANY", f"More than {MAX_ENTRIES} files in the archive.")
            if stat.S_ISLNK(st.st_mode):
                real = os.path.realpath(p)
                if real != root and not real.startswith(root + os.sep):
                    raise Refused("ARCHIVE_UNSAFE_LINK", "The archive has links that point outside their folder; "
                                  "nothing was kept.")
            elif stat.S_ISDIR(st.st_mode):
                os.chmod(p, 0o755)
            elif stat.S_ISREG(st.st_mode):
                if st.st_mode & 0o6000:
                    raise Refused("ARCHIVE_UNSAFE_SETUID", "The archive has programs with the setuid or setgid "
                                  "bit; nothing was kept.")
                key = (st.st_dev, st.st_ino)
                seen[key] = seen.get(key, 0) + 1
                links.append((key, st.st_nlink))
                total += st.st_size
                if total > cap:
                    raise Refused("ARCHIVE_TOO_BIG", "The archive unpacks to far more than its size: "
                                  "nothing was kept.", bytes=total, cap=cap)
            else:
                raise Refused("ARCHIVE_UNSAFE_DEVICE", "The archive has device files or pipes; nothing was kept.")
    if any(nlink > seen[key] for key, nlink in links):
        raise Refused("ARCHIVE_UNSAFE_LINK", "The archive has links to files outside it; nothing was kept.")
    return entries, total


def tree_bytes(stage):
    total = 0
    for base, _, names in os.walk(stage):
        for n in names:
            try:
                total += os.lstat(os.path.join(base, n)).st_size
            except OSError:
                pass
    return total


def bsdtar_extract(path, stage, cap, password=None):
    """bsdtar writes into the stage while this watches its size: over the cap it is killed."""
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen([BSDTAR, "-x", "-f", path, "-C", stage, "--no-same-owner", "--no-same-permissions"],
                             stdout=subprocess.DEVNULL, stderr=err, stdin=subprocess.DEVNULL, start_new_session=True)
        start = time.monotonic()
        try:
            while p.poll() is None:
                time.sleep(0.2)
                if tree_bytes(stage) > cap:
                    raise Refused("ARCHIVE_TOO_BIG", "The archive unpacks to far more than its size (a 'zip bomb'): "
                                  "stopped, nothing was kept.", cap=cap)
                if time.monotonic() - start > 3600:
                    raise Refused("ARCHIVE_TIMEOUT", "It took more than an hour; stopped.")
        finally:
            if p.poll() is None:
                p.kill()
            p.wait()
        err.seek(0)
        text = err.read().decode("utf-8", "replace")
    if p.returncode != 0:
        bad_password(text)
        raise Refused("ARCHIVE_UNREADABLE", "It could not be extracted: damaged, or not an archive.",
                      error=text.strip()[-200:])


# ---------------------------------------------------------------- opening an archive

class Archive:
    """An opened archive: .entries (unchecked), .open(entry) for zip and tar."""

    def __init__(self, path, password=None):
        self.path, self.kind, self.password = path, kind_of(path), password
        self.zf = self.tf = None
        self.entries = []
        try:
            if self.kind == "zip":
                self.zf = zipfile.ZipFile(path)
                if password is not None:
                    self.zf.setpassword(password.encode("utf-8"))
                self.entries = zip_entries(self.zf)
            elif self.kind == "tar":
                try:
                    self.tf = open_tar(path)
                except tarfile.ReadError as e:
                    raise Refused("ARCHIVE_UNREADABLE", "It could not be read: damaged, or not an archive.") from e
                except (tarfile.CompressionError, ValueError, OSError, AttributeError, ImportError, EOFError):
                    if not BSDTAR:
                        raise Refused("ARCHIVE_UNREADABLE", "It could not be read: damaged, or not an archive.")
                    self.kind = "bsdtar"
                    self.entries = bsdtar_entries(path)
                else:
                    self.entries = tar_entries(self.tf)
            else:
                self.entries = bsdtar_entries(path)
        except zipfile.BadZipFile as e:
            raise Refused("ARCHIVE_UNREADABLE", "It could not be read: damaged, or not an archive.") from e
        except Exception:
            self.close()
            raise

    def close(self):
        for x in (self.zf, self.tf):
            if x:
                x.close()

    @property
    def native(self):
        return self.kind in ("zip", "tar")

    def encrypted(self):
        return any(e["enc"] for e in self.entries)

    def opener(self, e):
        if self.zf:
            try:
                if e["enc"]:
                    if e["ref"].compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED,
                                                      zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):
                        raise Refused("ARCHIVE_ENCRYPTED_UNSUPPORTED", "This zip uses the newer AES encryption, "
                                      "which OSYR cannot open yet.")
                return self.zf.open(e["ref"])
            except NotImplementedError as ex:
                raise Refused("ARCHIVE_ENCRYPTED_UNSUPPORTED", "This zip uses a compression or encryption OSYR "
                              "cannot open yet.") from ex
            except RuntimeError as ex:
                raise Refused("ARCHIVE_WRONG_PASSWORD", "The password does not open it.") from ex
        return self.tf.extractfile(e["ref"])


def read_password(args, needed):
    """(password or None, error result). stdin: one line after --password-stdin; the terminal: a prompt.
    The chat (stdin closed, JSON) gets ARCHIVE_PASSWORD_REQUIRED and asks the person itself."""
    if not needed:
        return None, None
    if getattr(args, "password_stdin", False):
        line = sys.stdin.readline()
        if not line.strip("\r\n"):
            return None, fail("ARCHIVE_PASSWORD_REQUIRED", "The archive needs a password; the user types it.",
                              {"password_needed": True})
        return line.rstrip("\r\n"), None
    if sys.stdin.isatty() and not getattr(args, "json", False):
        try:
            pw = term.read_password("Password of the archive: ")
        except (EOFError, KeyboardInterrupt):
            pw = ""
        if pw:
            return pw, None
    return None, fail("ARCHIVE_PASSWORD_REQUIRED", "The archive has a password. The user types it in the "
                      "terminal when asked; never ask for it in the chat.", {"password_needed": True})


def locate(path):
    """(absolute path, error) of an archive to read."""
    p = files.resolve(path)
    if not os.path.exists(p) and "/" not in path:
        same = files.by_name(path)
        if len(same) == 1:
            p = same[0]
        elif same:
            return None, fail("FILES_SEVERAL", "Several files have that name: use one's path.",
                              {"files": [files.short(x) for x in same]})
    err = files.check(p)
    if err:
        return None, err
    if os.path.isdir(p):
        return None, fail("FILES_IS_FOLDER", "That is a folder, not an archive.", {"path": files.short(p)})
    return p, None


def stat_trace(tool, fmt, entries=None, size=None, extra=""):
    """Counts and sizes of a run (never a name): tools.log 'stat' line."""
    trace.record(f"files archive {tool}", "stat", None, None,
                 f"fmt={fmt}" + (f" entries={entries}" if entries is not None else "")
                 + (f" bytes={size}" if size is not None else "") + extra)


# ---------------------------------------------------------------- reading in a child process
# list, test and extract read an archive somebody else made. Whatever the parsers above miss, the reading runs in a
# child process (a fork: no new program, nothing more on a command line, the same user and rights) with an address
# space of AS_LIMIT and CPU_LIMIT seconds. A child that runs out, is killed or dies without an answer becomes
# ARCHIVE_UNREADABLE "too large to read safely", with a trace line; only that child's PID is ever signalled.
# AS_LIMIT from what honest archives need (18 Dec 2026, Python 3.14, the child's peak address space, VmPeak):
# Python and these modules ~36 MB; a .tar.xz -9 (64 MB dictionary) ~100 MB; a .tar.zst with --long=27 (128 MB, the
# largest window the decoder takes; a larger one is refused with its own message) ~170 MB; a zip of 100,000
# entries ~150 MB. 1 GiB leaves several times that and stops the bombs (a 2.9 GB sparse map, 672 MB of pax
# buffers) long before they hurt a 16 GB laptop. bsdtar (.7z, .rar) runs under the same limit.

AS_LIMIT = 1 << 30
CPU_LIMIT = {"list": 600, "test": 3600, "extract": 3600}
TOO_LARGE = "The archive is too large to read safely; it was not opened."
_CHANNEL = None    # in the child: the pipe to the parent


def note_stage(path):
    """In the child: tell the parent where the hidden extraction folder is, so it is removed if the child dies."""
    if _CHANNEL is not None:
        _send({"stage": path})


def _send(msg):
    import json
    os.write(_CHANNEL, (json.dumps(msg) + "\n").encode("utf-8"))


def _limit(tool):
    """Lower the child's limits (never raise one that is already lower)."""
    import resource
    inf = resource.RLIM_INFINITY
    for what, soft, hard in ((resource.RLIMIT_AS, AS_LIMIT, AS_LIMIT),
                             (resource.RLIMIT_CPU, CPU_LIMIT[tool], CPU_LIMIT[tool] + 5),   # SIGXCPU, then SIGKILL
                             (resource.RLIMIT_CORE, 0, 0)):
        now_soft, now_hard = resource.getrlimit(what)
        hard = hard if now_hard == inf else min(hard, now_hard)
        soft = min(soft, hard) if now_soft == inf else min(soft, now_soft, hard)
        resource.setrlimit(what, (soft, hard))


def _mapped(tool, e):
    """A Result for an exception the readers do not turn into one themselves, or None."""
    if isinstance(e, (MemoryError, RecursionError)):
        stat_trace(tool, "?", extra=f" code=ARCHIVE_UNREADABLE limit={type(e).__name__}")
        return fail("ARCHIVE_UNREADABLE", TOO_LARGE)
    if type(e).__name__ == "ZstdError" and "memory" in str(e):
        stat_trace(tool, "?", extra=" code=ARCHIVE_UNREADABLE limit=zstd-window")
        return fail("ARCHIVE_UNREADABLE", f"It was packed with a zstd window over {ZSTD_WINDOW_MB} MB (zstd --long); "
                    "OSYR does not use that much memory to read an archive. It can be repacked with a smaller one.",
                    {"zstd_window_max_mb": ZSTD_WINDOW_MB})
    return None


def in_child(tool, func, args):
    """func(args) in a forked child with limits; its Result comes back as JSON on a pipe."""
    global _CHANNEL
    import json
    import signal
    r, w = os.pipe()
    sys.stdout.flush()
    sys.stderr.flush()
    pid = os.fork()
    if pid == 0:
        status = 70
        try:
            os.close(r)
            _CHANNEL = w
            _limit(tool)
            try:
                res = func(args)
            except BaseException as e:
                res = _mapped(tool, e)
                if res is None:
                    _send({"crash": trace.crash(e), "interrupted": isinstance(e, KeyboardInterrupt)})
                    raise
            _send({"result": {"ok": res.ok, "code": res.code, "data": res.data, "hint": res.hint,
                              "confirm": res.confirm, "text": res.text, "say": res.say, "trace": res.trace}})
            status = 0
        except BaseException:
            pass
        finally:
            try:
                sys.stderr.flush()
            finally:
                os._exit(status)
    os.close(w)
    raw, stage, waited = b"", None, False
    try:
        while True:
            part = os.read(r, 65536)
            if not part:
                break
            raw += part
        os.waitpid(pid, 0)
        waited = True
    except KeyboardInterrupt:
        os.waitpid(pid, 0)   # (the child got the same Ctrl-C and cleans up its own folder)
        raise
    finally:
        os.close(r)
        if not waited:
            try:
                os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)
            except (ProcessLookupError, ChildProcessError):
                pass
    result = crash = None
    for line in raw.decode("utf-8", "replace").splitlines():
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if "stage" in msg:
            stage = msg["stage"]
        elif "result" in msg:
            result = msg["result"]
        elif "crash" in msg:
            crash = msg
    if result is None and stage and os.path.basename(stage).startswith(".osyr-extract-") \
            and os.path.isdir(stage) and not os.path.islink(stage):
        shutil.rmtree(stage, ignore_errors=True)
    if result is not None:
        res = Result(result["ok"], result["code"], result["data"], result["hint"], result["confirm"], result["text"])
        res.say, res.trace = result["say"], result["trace"]
        return res
    if crash is not None:
        if crash.get("interrupted"):
            raise KeyboardInterrupt
        raise ReaderCrash(crash["crash"])
    stat_trace(tool, "?", extra=" code=ARCHIVE_UNREADABLE limit=killed")
    return fail("ARCHIVE_UNREADABLE", TOO_LARGE)


class ReaderCrash(Exception):
    """A fault in the child that read the archive (its place, from trace.crash, is the message)."""


# ---------------------------------------------------------------- commands

def read_list(args):
    p, err = locate(args.path)
    if err:
        return err
    try:
        a = Archive(p)
        try:
            warning = None
            try:
                entries = check_entries(a.entries, max(os.path.getsize(p) * RATIO, FLOOR))
            except Refused as r:   # (listing is harmless: it says what extracting would refuse)
                warning = r.code
                entries = [dict(e, name=e["raw"].replace("\n", " ")) for e in a.entries]
            total = sum(e["size"] for e in entries)
            shown = [e["name"] + ("/" if e["type"] == "dir" else "") + (f" ({files.human(e['size'])})" if e["type"] == "file" else "")
                     for e in entries[:LIST_MAX]]
            more = len(entries) > LIST_MAX
            enc = a.encrypted()
            stat_trace("list", a.kind, len(entries), total)
            data = {"path": files.short(p), "format": a.kind, "entries": len(entries), "bytes": total,
                    "names": shown, "more": more, "encrypted": enc, "would_refuse": warning}
            return Result(True, "OK", data, "Extract it with: osyr files archive extract <path>" if not more else
                          f"{len(entries) - LIST_MAX} more entries.",
                          text=f"{files.short(p)}: {len(entries)} entries, {files.human(total)} unpacked"
                          + (", password-protected" if enc else "")
                          + (f"\nExtracting would be refused: {warning}" if warning else "") + "\n" + "\n".join("  " + s for s in shown)
                          + ("\n  ..." if more else ""))
        finally:
            a.close()
    except Refused as r:
        stat_trace("list", "?", extra=f" code={r.code}")
        return r.result()


def read_test(args):
    p, err = locate(args.path)
    if err:
        return err
    try:
        a = Archive(p)
        try:
            cap = cap_for(p, os.path.dirname(p))
            entries = check_entries(a.entries, cap)
            pw, perr = read_password(args, a.encrypted() and a.native)
            if perr:
                return perr
            if pw is not None and a.zf:
                a.zf.setpassword(pw.encode("utf-8"))
            total = 0
            if a.native:
                for e in entries:
                    if e["type"] in ("file", "hardlink") and e["type"] == "file":
                        with a.opener(e) as f:
                            while True:
                                block = f.read(CHUNK)
                                if not block:
                                    break
                                total += len(block)
                                if total > cap:
                                    raise Refused("ARCHIVE_TOO_BIG", "The archive unpacks to far more than its size.",
                                                  bytes=total, cap=cap)
            else:
                total = bsdtar_test(p, cap)
            stat_trace("test", a.kind, len(entries), total)
            return Result(True, "OK", {"path": files.short(p), "format": a.kind, "entries": len(entries), "bytes": total},
                          text=f"{files.short(p)}: sound ({len(entries)} entries, {files.human(total)})")
        finally:
            a.close()
    except zipfile.BadZipFile:
        return fail("ARCHIVE_UNREADABLE", "The archive is damaged.")
    except (tarfile.TarError, EOFError, OSError, OverflowError, ValueError) as e:
        return fail("ARCHIVE_CORRUPT", "The archive is damaged.", {"error": type(e).__name__})
    except Refused as r:
        stat_trace("test", "?", extra=f" code={r.code}")
        return r.result()


def bsdtar_test(path, cap):
    p = subprocess.Popen([BSDTAR, "-xOf", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         stdin=subprocess.DEVNULL)
    total = 0
    try:
        while True:
            block = p.stdout.read(CHUNK)
            if not block:
                break
            total += len(block)
            if total > cap:
                raise Refused("ARCHIVE_TOO_BIG", "The archive unpacks to far more than its size.", bytes=total, cap=cap)
        err = p.stderr.read().decode("utf-8", "replace")
        p.wait()
    finally:
        if p.poll() is None:
            p.kill()
        p.wait()
    if p.returncode != 0:
        bad_password(err)
        raise Refused("ARCHIVE_CORRUPT", "The archive is damaged.", error=err.strip()[-200:])
    return total


def free_name(folder, stem, suffix=""):
    n, i = stem + suffix, 2
    while os.path.lexists(os.path.join(folder, n)):
        n = f"{stem}-{i}{suffix}"
        i += 1
    return os.path.join(folder, n)


def writable(path):
    """None if the assistant may write there, else a Result (the same zones as the write tool)."""
    home = files.HOME
    blocked = shellguard.check_write(path, home, home, root=False)
    if blocked:
        return fail("BLOCKED", "Never allowed from the assistant. Tell the user they can do it themselves in a "
                    "terminal.", {"reason": blocked["reason"]})
    rel = os.path.relpath(os.path.realpath(path), os.path.realpath(home))
    if not rel.startswith("..") and any(part.startswith(".") and part != "." for part in rel.split(os.sep)):
        return fail("BLOCKED", "Hidden folders of the home folder are not extraction targets from the assistant.")
    if zones.login(path, home):
        return fail("BLOCKED", "That place is read when you log in; files are not extracted there from the assistant.")
    err = files.check(os.path.dirname(path) if not os.path.isdir(path) else path)
    return err


def read_extract(args):
    p, err = locate(args.path)
    if err:
        return err
    t0 = time.monotonic()
    stage = None
    try:
        a = Archive(p)
        try:
            if args.to:
                dest = files.resolve(args.to)
            else:
                dest = free_name(os.path.dirname(p), stem_of(p))
            parent = os.path.dirname(dest)
            bad = writable(dest) if os.path.isdir(parent) else fail("FILES_NO_FOLDER", "That folder does not exist.")
            if bad:
                return bad
            cap = cap_for(p, parent)
            entries = check_entries(a.entries, cap)
            pw, perr = read_password(args, a.encrypted() and a.native)
            if perr:
                return perr
            if pw is not None and a.zf:
                a.zf.setpassword(pw.encode("utf-8"))
            stage = tempfile.mkdtemp(prefix=".osyr-extract-", dir=parent)
            note_stage(stage)
            os.chmod(stage, 0o700)
            if a.native:
                write_tree(entries, a.opener, stage, cap)
            else:
                bsdtar_extract(p, stage, cap)
            count, total = verify_tree(stage, cap)
            args.path_real = p
            moved = merge(stage, dest, args)
            if isinstance(moved, Result):
                return moved
            stage = None
            stat_trace("extract", a.kind, count, total, f" seconds={time.monotonic() - t0:.1f}")
            return Result(True, "OK", {"path": files.short(p), "to": files.short(dest), "entries": count,
                                       "bytes": total, "replaced": moved},
                          text=f"Extracted {count} entries ({files.human(total)}) to {files.short(dest)}")
        finally:
            a.close()
    except Refused as r:
        stat_trace("extract", "?", extra=f" code={r.code}")
        return r.result()
    except zipfile.BadZipFile:
        return fail("ARCHIVE_UNREADABLE", "The archive is damaged.")
    except (tarfile.TarError, EOFError, OverflowError, ValueError, zlib_error()) as e:
        return fail("ARCHIVE_CORRUPT", "The archive is damaged.", {"error": type(e).__name__})
    except OSError as e:
        if e.errno == errno.ENOSPC:
            return fail("ARCHIVE_NO_SPACE", "The disk filled up; nothing was kept.")
        raise
    finally:
        if stage:
            shutil.rmtree(stage, ignore_errors=True)


def zlib_error():
    import zlib
    return zlib.error


def sha_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def refuse_targets(stage, dest, home):
    """None, or the refusal: every path the stage would put under dest is checked with the write rules, the
    places read at login and the hidden places, whether dest is new or there already. Directly in the home
    folder, only names that do not start with a dot are allowed (a list of allowed places, not of bad ones)."""
    in_home = os.path.realpath(dest) == os.path.realpath(home)
    for base, dirs, names in os.walk(stage):
        rel = os.path.relpath(base, stage)
        for n in dirs + names:
            target = os.path.normpath(os.path.join(dest, rel, n))
            dotted = in_home and any(part.startswith(".") for part in os.path.normpath(os.path.join(rel, n)).split(os.sep))
            if (dotted or shellguard.check_write(target, home, home, root=False)
                    or zones.login(target, home) or zones.hidden(target)):
                return fail("BLOCKED", "The archive has files for a place that is never written from the assistant "
                            "(hidden folders, keys, OSYR's own files, what runs at login); nothing was extracted.",
                            {"files": 1})
    return None


def merge(stage, dest, args):
    """Move the stage to its place. A new folder: one rename. A folder that is there: every target is checked
    first (the zones, the login places, a file against a folder); files that would be replaced need the
    person's yes (CONFIRM_REQUIRED, naming them); returns how many were replaced, or that Result."""
    home, top = files.HOME, os.path.realpath(dest)
    bad = refuse_targets(stage, dest, home)
    if bad:
        return bad
    if not os.path.lexists(dest):
        os.rename(stage, dest)
        os.chmod(dest, 0o755)
        return 0
    if not os.path.isdir(dest) or os.path.islink(dest):
        return fail("ARCHIVE_EXISTS", "There is a file with that name: give another folder with --to.")
    plan, clash = [], []
    for base, dirs, names in os.walk(stage):
        rel = os.path.relpath(base, stage)
        here = os.path.normpath(os.path.join(dest, rel))
        if os.path.realpath(here) != os.path.realpath(os.path.join(top, rel)) or os.path.islink(here):
            return fail("ARCHIVE_UNSAFE_LINK", "A link in the destination folder would take files elsewhere.")
        keep = []
        for n in sorted(dirs + names):
            src, target = os.path.join(base, n), os.path.normpath(os.path.join(dest, rel, n))
            is_dir = os.path.isdir(src) and not os.path.islink(src)
            if os.path.lexists(target):
                there_dir = os.path.isdir(target) and not os.path.islink(target)
                if is_dir and not there_dir or not is_dir and there_dir or (is_dir and os.path.islink(target)):
                    return fail("ARCHIVE_EXISTS", "A file and a folder have the same name there; nothing was extracted.")
                if not is_dir:
                    clash.append(target)
            if is_dir:
                keep.append(n)
            plan.append((src, target, is_dir))
        dirs[:] = keep
    if clash:
        mine = sorted(os.path.relpath(c, dest) for c in clash)
        token = hashlib.sha256("\0".join(["archive-extract", dest, sha_of(args.path_real)] + mine).encode()).hexdigest()[:12]
        if getattr(args, "confirm", None) != token:
            shown = ", ".join(mine[:5]) + (f" and {len(mine) - 5} more" if len(mine) > 5 else "")
            q = f"{len(clash)} files in {files.short(dest)} would be replaced by those in the archive: {shown}."
            return Result(False, "CONFIRM_REQUIRED", {"would_replace": len(clash)}, q, confirm=token, text=q)
    try:
        for src, target, is_dir in plan:
            if is_dir:
                os.makedirs(target, mode=0o755, exist_ok=True)
            else:
                os.replace(src, target)
    except OSError as e:
        return fail("ARCHIVE_FAILED", "It could not be put in place.", {"error": e.strerror or ""})
    shutil.rmtree(stage, ignore_errors=True)
    return len(clash)


# ---------------------------------------------------------------- create

def gather(sources, out_real):
    """[(path on disk, name inside, kind)] of everything the archive will hold, and how many were left out."""
    items, skipped, names = [], 0, set()

    def link(q, name, root):
        if link_ok(q, root) and not zones.hidden(os.path.realpath(q)):
            items.append((q, name, "symlink"))
            return 0
        return 1

    for s in sources:
        base = os.path.basename(s.rstrip("/")) or "root"
        if base in names:
            raise Refused("USAGE", "Two of the items have the same name; archive them one at a time.")
        names.add(base)
        if os.path.islink(s) or not (os.path.isdir(s) or os.path.isfile(s)):
            raise Refused("FILES_NOT_FOUND", "Only files and folders can be archived.")
        if os.path.isfile(s):
            items.append((s, base, "file"))
            continue
        items.append((s, base, "dir"))
        for d, dirs, fs in os.walk(s):
            keep = []
            for x in sorted(dirs):
                q = os.path.join(d, x)
                name = posixpath.join(base, os.path.relpath(q, s))
                if os.path.islink(q):
                    skipped += link(q, name, s)
                elif zones.hidden(q):
                    skipped += 1
                else:
                    keep.append(x)
                    items.append((q, name, "dir"))
            dirs[:] = keep
            for x in sorted(fs):
                q = os.path.join(d, x)
                name = posixpath.join(base, os.path.relpath(q, s))
                if os.path.islink(q):
                    skipped += link(q, name, s)
                elif os.path.realpath(q) == out_real or zones.hidden(q) or not os.path.isfile(q):
                    skipped += 1
                else:
                    items.append((q, name, "file"))
            if len(items) > MAX_ENTRIES:
                raise Refused("ARCHIVE_TOO_MANY", f"More than {MAX_ENTRIES} files: archive a smaller folder.")
    return items, skipped


def link_ok(link, root):
    """A link that stays inside the folder being archived (and is relative): the only kind kept."""
    t = os.readlink(link)
    if t.startswith("/"):
        return False
    r = os.path.realpath(root)
    where = os.path.normpath(os.path.join(os.path.realpath(os.path.dirname(link)), t))
    return where.startswith(r + os.sep) and os.path.realpath(where).startswith(r + os.sep)


def format_of(out, wanted):
    low = out.lower()
    for fmt, suffs in (("tar.gz", (".tar.gz", ".tgz")), ("tar.xz", (".tar.xz", ".txz")),
                       ("tar.zst", (".tar.zst", ".tzst")), ("tar.bz2", (".tar.bz2", ".tbz2")),
                       ("tar", (".tar",)), ("zip", (".zip",)), ("7z", (".7z",))):
        if low.endswith(suffs):
            return fmt
    return wanted


def do_create(args):
    t0 = time.monotonic()
    try:
        sources = []
        for s in args.sources:
            p = files.resolve(s)
            err = files.check(p)
            if err:
                return err
            sources.append(p)
        if args.format and args.format not in CREATE_FORMATS:
            if args.format == "rar":
                return fail("ARCHIVE_CANNOT_CREATE", "A .rar can be opened but not made (the format is not free). "
                            "Make a .zip, .7z or .tar.gz.")
            return fail("USAGE", "Formats: " + ", ".join(CREATE_FORMATS))
        if args.to and args.to.lower().endswith(".rar"):
            return fail("ARCHIVE_CANNOT_CREATE", "A .rar can be opened but not made (the format is not free). "
                        "Make a .zip, .7z or .tar.gz.")
        wanted = args.format or "zip"
        if args.to:
            out = files.resolve(args.to)
            fmt = format_of(out, wanted)
        else:
            fmt = wanted
            first = sources[0]
            stem = os.path.basename(first.rstrip("/")) or "archive"
            if len(sources) == 1 and os.path.isfile(first):
                stem = os.path.splitext(stem)[0]
            out = free_name(os.path.dirname(first), stem, "." + fmt)
        bad = writable(out)
        if bad and not os.path.isdir(os.path.dirname(out)):
            return fail("FILES_NO_FOLDER", "The folder for the archive does not exist.")
        if bad:
            return bad
        if os.path.isdir(out):
            return fail("FILES_IS_FOLDER", "That is a folder; give the archive's own name.")
        if os.path.lexists(out):
            token = hashlib.sha256("\0".join(["archive-create", out] + sources).encode()).hexdigest()[:12]
            if getattr(args, "confirm", None) != token:
                q = f"{files.short(out)} is already there and would be replaced."
                return Result(False, "CONFIRM_REQUIRED", {"exists": True}, q, confirm=token, text=q)
        items, skipped = gather(sources, os.path.realpath(out))
        size = sum(os.path.getsize(i[0]) for i in items if i[2] == "file")
        free = free_space(os.path.dirname(out))
        if size > free - min(MARGIN, free // 10):
            return fail("ARCHIVE_NO_SPACE", "There is not enough free space for it.", {"bytes": size})
        tmp = out + ".osyr-part"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except OSError as ex:
            return fail("ARCHIVE_EXISTS", "A half-made archive is in the way; delete it and try again.",
                        {"error": ex.strerror or ""})
        try:
            if fmt == "7z":
                os.close(fd)
                write_7z(tmp, items, sources)
            else:
                with os.fdopen(fd, "wb") as fobj:
                    if fmt == "zip":
                        write_zip(fobj, items)
                    else:
                        write_tar(fobj, items, fmt)
            os.replace(tmp, out)
        finally:
            if os.path.lexists(tmp):
                os.unlink(tmp)
        n = len([i for i in items if i[2] != "dir"])
        st = os.stat(out)
        stat_trace("create", fmt, n, st.st_size, f" skipped={skipped} seconds={time.monotonic() - t0:.1f}")
        note = f" {skipped} items left out (keys and passwords, links that leave the folder, special files)." if skipped else ""
        return Result(True, "OK", {"path": files.short(out), "format": fmt, "entries": n, "bytes": st.st_size,
                                   "skipped": skipped},
                      note.strip() or None, text=f"Created {files.short(out)} ({n} files, {files.human(st.st_size)})." + note)
    except Refused as r:
        stat_trace("create", "?", extra=f" code={r.code}")
        return r.result()
    except OSError as e:
        if e.errno == errno.ENOSPC:
            return fail("ARCHIVE_NO_SPACE", "The disk filled up; nothing was made.")
        raise


def write_zip(tmp, items):   # (tmp: a file object)
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for path, name, kind in items:
            if kind == "dir":
                z.mkdir(name)
            elif kind == "symlink":
                zi = zipfile.ZipInfo(name)
                zi.create_system = 3
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                z.writestr(zi, os.readlink(path))
            else:
                zi = zipfile.ZipInfo.from_file(path, name)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr &= ~(0o7000 << 16)
                with open(path, "rb") as f, z.open(zi, "w", force_zip64=True) as w:
                    shutil.copyfileobj(f, w, CHUNK)


def write_tar(tmp, items, fmt):   # (tmp: a file object)
    mode = {"tar": "w", "tar.gz": "w:gz", "tar.xz": "w:xz", "tar.zst": "w:zst", "tar.bz2": "w:bz2"}[fmt]
    try:
        tf = tarfile.open(fileobj=tmp, mode=mode)
    except (tarfile.CompressionError, ValueError, AttributeError, OSError) as e:
        raise Refused("ARCHIVE_CANNOT_CREATE", f"This OSYR cannot make .{fmt} files.") from e
    with tf:
        for path, name, kind in items:
            ti = tf.gettarinfo(path, name)
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = ""
            ti.mode &= 0o755 if kind == "dir" else 0o777
            ti.mode &= ~0o7000
            if kind == "file":
                with open(path, "rb") as f:
                    tf.addfile(ti, f)
            else:
                tf.addfile(ti)


def write_7z(tmp, items, sources):
    if not BSDTAR:
        raise Refused("ARCHIVE_TOOL_MISSING", "This OSYR image cannot make .7z files yet.")
    parents = {os.path.dirname(s.rstrip("/")) for s in sources}
    if len(parents) != 1:
        raise Refused("USAGE", "For a .7z, give items that are in the same folder.")
    if any("\n" in i[1] for i in items):
        raise Refused("ARCHIVE_UNSAFE_NAME", "A file name has a line break; use a .zip.")
    with tempfile.NamedTemporaryFile("w", suffix=".list", dir=os.path.dirname(tmp), delete=False) as lst:
        lst.write("\n".join("./" + i[1] for i in items) + "\n")
    try:
        r = subprocess.run([BSDTAR, "--format", "7zip", "-n", "-cf", tmp, "-C", parents.pop(), "-T", lst.name],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=3600)
    finally:
        os.unlink(lst.name)
    if r.returncode != 0:
        raise Refused("ARCHIVE_FAILED", "The archive could not be made.", error=r.stderr.strip()[-200:])


# ---------------------------------------------------------------- registration

def do_list(args):
    return in_child("list", read_list, args)


def do_test(args):
    return in_child("test", read_test, args)


def do_extract(args):
    return in_child("extract", read_extract, args)


def register(s):
    a = s.add_parser("archive", help="list, test, extract and create .zip, .tar.gz, .7z and .rar files")
    sub = a.add_subparsers(dest="archive_action", required=True)
    ls = sub.add_parser("list", help="what is inside an archive, without extracting")
    ls.add_argument("path")
    ls.set_defaults(func=do_list)
    t = sub.add_parser("test", help="read all of an archive and say whether it is sound")
    t.add_argument("path")
    t.add_argument("--password-stdin", action="store_true", help="read the password from one line of stdin")
    t.set_defaults(func=do_test)
    x = sub.add_parser("extract", help="extract into a new folder next to the archive (never over files, unasked)")
    x.add_argument("path")
    x.add_argument("--to", metavar="FOLDER", help="another folder (files in it that would be replaced are asked about)")
    x.add_argument("--password-stdin", action="store_true", help="read the password from one line of stdin")
    x.add_argument("--confirm", metavar="TOKEN")
    x.set_defaults(func=do_extract)
    c = sub.add_parser("create", help="make a .zip (or --format tar.gz, tar.xz, tar.zst, 7z) of files and folders")
    c.add_argument("sources", nargs="+")
    c.add_argument("--to", metavar="FILE", help="the archive's name (its ending sets the format)")
    c.add_argument("--format", metavar="FORMAT", help="zip (default), " + ", ".join(CREATE_FORMATS[1:]))
    c.add_argument("--confirm", metavar="TOKEN")
    c.set_defaults(func=do_create)
