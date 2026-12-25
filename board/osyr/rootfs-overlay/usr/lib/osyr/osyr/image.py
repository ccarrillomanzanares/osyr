"""osyr update image — update the whole system without reinstalling (A/B slots).

Only on an OSYR installed on disk (osyr-install leaves root B free for this).
  check     downloads the signed manifest (osyr.img.xz.manifest + .sig, next to the
            published image) and says whether there is a newer version
  apply     file by file when the version is published that way (see "file by file"
            below): the free slot is built from this system's own files plus the few
            that changed, downloaded one by one. Otherwise, or if that fails, the whole
            root: downloads osyr.img.xz to /home (resumes if cut off), checks its sha256
            and writes its root to the free slot. Then it carries over the system state
            (password, wifi, Bluetooth, language, time, /home, changed settings),
            brings it up to the latest code and sets it to boot ONCE (try)
  confirm   osyr-boot-ok.service: the trial boot works (the desktop starts once the person
            logs in; it waits for the login however long it takes), it stays
  keep      the person keeps the new version: the trial one running now, or the one that
            was not kept (it starts again on trial at the next restart)
  notice    at the desktop start: says so if a new version was not kept
  fallback  emergency.service: if the trial boot fails, restart into the previous one
  rollback  go back to the version in the other slot (with the current state)
Trust: the manifest is signed by the release key (ssh-keygen, namespace
osyr-image, /etc/osyr/update-signers) and carries the sha256 of the image, of
the root and of the list of files. A root is never written unverified, and the
version never goes back (git ancestry).
"""
import base64
import calendar
import collections
import contextlib
import errno
import fcntl
import glob
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
import urllib.parse

from . import multiuser as mu
from . import privstate
from . import slots
from . import warmup
from . import yesno
from . import update as code
from .result import Result, fail

DEFAULT_URL = "https://ccmai.org/osyr/releases/osyr.img.xz"
NAMESPACE = "osyr-image"
WORK = "/run/osyr-update"
IDLE = "/run/osyr/no-idle"  # while it exists the computer does not suspend (an update is being written)
DOWNLOADS = os.environ.get("OSYR_UPDATE_DOWNLOADS", "/home/.osyr-update")
USER_AGENT = "OSYR/1.0"  # Cloudflare (ccmai.org) rejects Python's user agent
BLOCK = 4 * 1024 * 1024

# System state that lives in the root and has to move to the new one
COPY_FILES = ["etc/locale.conf", "etc/vconsole.conf", "etc/hostname", "etc/machine-id",
              "etc/localtime", "etc/crypttab", "etc/osyr/install.conf",
              "var/lib/osyr/login-look.conf"]   # the login screen's copy of the look (osyr/login.py)
# Not etc/subuid and etc/subgid: merge_accounts carries the people's ranges (merge_subids), and a copy over its result
# would carry a range it refused (an overlap). Nor etc/login.defs: the new image's is the one (HOME_MODE, the uid and
# subordinate ranges); OSYR never writes it at run time, so a copy would only keep an older image's on every update.
COPY_GLOBS = [("etc/ssh", "ssh_host_")]
COPY_DIRS = ["var/lib/iwd", "var/lib/bluetooth", "var/lib/systemd/timesync",
             "var/lib/systemd/backlight", "var/lib/systemd/linger", "var/spool/cron/crontabs"]
ONLY_IF_MISSING_DIRS = ["etc/nftables.d", "etc/osyr"]  # local rules and data (diag token...)


class ImageError(Exception):
    pass


def need_root(action):
    if os.geteuid() != 0:
        return fail("NEEDS_ROOT", f"Run: sudo osyr update image {action} (in the OSYR chat the user types /update)",
                    text="Updating the OSYR system needs administrator rights.")
    return None


def run(args, check=True, **kw):
    p = subprocess.run(args, capture_output=True, text=True, stdin=subprocess.DEVNULL, **kw)
    if check and p.returncode != 0:
        raise ImageError(f"{args[0]}: {(p.stderr or p.stdout).strip()[-300:]}")
    return p


def mark_reboot():
    code.mark_reboot()


# --- signed manifest -------------------------------------------------------------------

def image_url():
    try:
        return code.https_only("IMAGE_URL", code.read_kv(code.CONF).get("IMAGE_URL", DEFAULT_URL))
    except RuntimeError as e:
        raise ImageError(str(e))


def get(url, timeout=30, limit=None):
    """limit: read at most that many bytes (a list whose signed size is known)."""
    if not url.startswith("https://") and not code.testing():
        # (every address, also one built from a name in the manifest; urllib would open file: too)
        raise ImageError(f"not an https:// address: {url[:80]}")
    if url.startswith("file://"):
        with open(url[7:], "rb") as f:
            return f.read(limit)
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(limit)


def principals():
    """Signers in update-signers that are valid for images."""
    out = []
    try:
        for line in open(code.SIGNERS):
            f = line.split()
            if not f or f[0].startswith("#"):
                continue
            ns = [o for o in f[1:] if o.startswith("namespaces=")]
            if not ns or NAMESPACE in ns[0].split("=", 1)[1].strip('"').split(","):
                out.append(f[0])
    except OSError:
        pass
    return out


def verify(manifest, sig):
    """Checks the manifest's signature; returns the dictionary."""
    names = principals()
    if not names:
        raise ImageError(f"no key in {code.SIGNERS} may sign OSYR images: run 'sudo osyr update code apply' first")
    os.makedirs(WORK, exist_ok=True)
    sigfile = os.path.join(WORK, "manifest.sig")
    open(sigfile, "wb").write(sig)
    for name in names:
        p = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", code.SIGNERS, "-I", name,
                            "-n", NAMESPACE, "-s", sigfile,
                            *(["-r", code.REVOKED] if os.path.exists(code.REVOKED) else [])],
                           input=manifest, capture_output=True)
        if p.returncode == 0:
            m = {}
            for line in manifest.decode().splitlines():
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    m[k.strip()] = v.strip()
            for k in ("VERSION", "COMMIT", "IMAGE_SHA256", "IMAGE_SIZE", "ROOT_OFFSET", "ROOT_SIZE",
                      "ROOT_SHA256"):
                if not m.get(k):
                    raise ImageError(f"the signed manifest has no {k}")
            expired(m)
            return m
    raise ImageError("the image manifest is not signed by an OSYR release key")


def today():
    """The time, never earlier than what this system has seen signed: its own image's build and
    the release applied last. The clock can be set back from the network; these cannot."""
    return max(time.time(), installed_date() or 0, code.applied_release()[1])


def expired(m):
    """Refuses a manifest past its signed date. Without one a server could go on showing the
    same old signed version for ever, and the laptop would never learn there is a newer one."""
    try:
        until = calendar.timegm(time.strptime(m.get("EXPIRES", ""), "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        raise ImageError("the signed list of the published version has no date it is good until")
    problem = code.floor_problem()   # (else today() would be that false date: "ran out" would mislead)
    if problem:
        raise ImageError(problem)
    if today() > until:
        raise ImageError(f"the signed list of the published version ran out on {m['EXPIRES'][:10]}: "
                         "what the server shows is out of date, and newer versions may be held back. "
                         "Try again in a few days; if it goes on, look at the project's page")


def latest():
    url = image_url()
    try:
        manifest, sig = get(url + ".manifest"), get(url + ".manifest.sig")
    except OSError as e:
        raise ImageError(f"cannot download {url}.manifest: {getattr(e, 'reason', e)}")
    m = verify(manifest, sig)
    base = url.rsplit("/", 1)[0]
    m["URL"] = base + "/" + m.get("IMAGE", url.rsplit("/", 1)[1])
    return m


def models(m):
    """[(path, sha256, size)] of the models the small image does not include."""
    out = []
    for item in filter(None, m.get("MODELS", "").split(",")):
        path, digest, size = item.rsplit(":", 2)
        if path.startswith("/") or ".." in path.split("/"):
            raise ImageError(f"bad model path in the manifest: {path}")
        out.append((path, digest, int(size)))
    return out


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(BLOCK), b""):
            h.update(b)
    return h.hexdigest()


def plan(m, check_hash=True):
    """The download to use: the root without models (osyr-update.img.xz, ~400 MB) if this
    computer's models are the same as the new version's; otherwise, the whole image.
    check_hash=False only compares sizes (for 'check', which must be quick)."""
    need = ("UPDATE_IMAGE", "UPDATE_SHA256", "UPDATE_SIZE", "UPDATE_ROOT_SHA256", "MODELS")
    if all(m.get(k) for k in need):
        ok = True
        for path, digest, size in models(m):
            here = os.path.join(code.ROOT, path)
            if not os.path.isfile(here) or os.path.getsize(here) != size:
                ok = False
                break
            if check_hash:
                print(f"Checking {os.path.basename(path)} on this computer...", flush=True)
                if file_sha256(here) != digest:
                    ok = False
                    break
        if ok:
            return dict(m, URL=m["URL"].rsplit("/", 1)[0] + "/" + m["UPDATE_IMAGE"], KIND="update",
                        IMAGE_SHA256=m["UPDATE_SHA256"], IMAGE_SIZE=m["UPDATE_SIZE"],
                        ROOT_OFFSET="0", ROOT_SHA256=m["UPDATE_ROOT_SHA256"])
    return dict(m, KIND="full")


def copy_models(m, new):
    """This computer's models into the new root (their files are already there, zeroed)."""
    for path, digest, size in models(m):
        src, dst = os.path.join(code.ROOT, path), os.path.join(new, path)
        print(f"Copying {os.path.basename(path)} ({size / 1e9:.1f} GB)...", flush=True)
        h = hashlib.sha256()
        with open(src, "rb") as fi, open(dst, "r+b" if os.path.exists(dst) else "wb") as fo:
            for b in iter(lambda: fi.read(BLOCK), b""):
                fo.write(b)
                h.update(b)
            fo.truncate(size)
            fo.flush()
            os.fsync(fo.fileno())
        if h.hexdigest() != digest:
            raise ImageError(f"{path} changed while copying it; run the update again")


def installed_image():
    """Commit of the running image (code updates do not change it)."""
    c = code.read_kv(code.BUILD_INFO).get("COMMIT", "")
    return c if c and c != "unknown" else None


def _has_commit(c):
    return subprocess.run(["git", "-C", code.SRC, "cat-file", "-e", f"{c}^{{commit}}"],
                          capture_output=True).returncode == 0


def _is_ancestor(a, b):
    return subprocess.run(["git", "-C", code.SRC, "merge-base", "--is-ancestor", a, b],
                          capture_output=True).returncode == 0


def installed_date():
    """Build time of the running image (seconds), or None if build-info does not say."""
    d = code.read_kv(code.BUILD_INFO).get("DATE", "")
    try:
        return calendar.timegm(time.strptime(d, "%Y-%m-%dT%H:%M:%SZ"))
    except ValueError:
        return None


def is_newer(new, base):
    """new comes after base in the signed history (the version never goes back).

    The repository's history was started again on 12 Nov 2026: an image built before
    that has a commit that is not an ancestor of anything published since, and may not
    be in the clone at all. For such an image the dates decide: the new version is
    newer if its commit was made after the running image was built."""
    code.fetch()  # up-to-date clone in /var/lib/osyr/src (shared with update code)
    if not base:
        return True
    if new == base:
        return False
    if not _has_commit(new):
        raise ImageError(f"commit {new[:10]} is not in the OSYR repository")
    if _has_commit(base):
        if _is_ancestor(base, new):
            return True
        if _is_ancestor(new, base):
            return False
    built = installed_date()
    if built is None:
        raise ImageError(f"this image's commit {base[:10]} is not in the OSYR history "
                         "and its build date is unknown")
    r = subprocess.run(["git", "-C", code.SRC, "show", "-s", "--format=%ct", new],
                       capture_output=True, text=True)
    return int(r.stdout.strip()) > built


# --- file by file ----------------------------------------------------------------------
#
# A version published with FILES in its manifest carries a signed list of everything in
# its root (scripts/image-files.py) and one compressed object per different content. The
# free slot gets a new filesystem; every file comes from the running system if its
# sha256 is the one in the list, and from a downloaded object otherwise. Then the slot
# is mounted again read-only and every entry is checked against the list: nothing that
# the release key did not sign stays in it. Whatever fails here raises ImageError and
# 'apply' goes on with the whole image, as before. docs/ARCHITECTURE.md has the design.

OBJECTS_DIR = os.environ.get("OSYR_UPDATE_OBJECTS", "/home/.osyr-update-objects")
LIST_HEADER = "# osyr-files 1"
ROOT_OWNER = (0, 0)  # "/" of the new slot: root's, writable by root only (scripts/image-files.py check_root)
MAX_OBJECTS = 2000  # more changed files than this: the whole image is the better download
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
FILE_TYPES = {"d": stat.S_IFDIR, "f": stat.S_IFREG, "h": stat.S_IFREG, "l": stat.S_IFLNK,
              "c": stat.S_IFCHR, "b": stat.S_IFBLK, "p": stat.S_IFIFO, "s": stat.S_IFSOCK}

Entry = collections.namedtuple("Entry", "kind mode uid gid mtime size sha csize link xattrs path")


def has_files(m):
    """The published version can be installed file by file (and it is not turned off
    with FILE_UPDATE=no in /etc/osyr/update.conf)."""
    return (all(m.get(k) for k in ("FILES", "FILES_SHA256", "FILES_SIZE", "OBJECTS"))
            and code.read_kv(code.CONF).get("FILE_UPDATE", "yes").lower() != "no")


def parse_list(text):
    """The list of files as [Entry], refusing anything that is not what
    scripts/image-files.py writes (the list is signed; this is a second lock)."""
    lines = text.split("\n")
    if lines[0] != LIST_HEADER:
        raise ImageError("the list of files has a format this OSYR does not know")
    out, kinds = [], {}
    hexdigits = set("0123456789abcdef")
    for n, line in enumerate(lines[1:], 2):
        if not line:
            continue
        f = line.split("\t")
        try:
            if len(f) != 11 or f[0] not in FILE_TYPES:
                raise ValueError("fields")
            kind = f[0]
            mode, uid, gid, mtime = int(f[1], 8), int(f[2]), int(f[3]), int(f[4])
            path = urllib.parse.unquote(f[10], errors="surrogateescape")
            link = urllib.parse.unquote(f[8], errors="surrogateescape")
            parts = path.split("/")
            if mode > 0o7777 or min(uid, gid) < 0 or "\0" in path or path in kinds:
                raise ValueError("attributes")
            if path == ".":
                # a "/" of another owner, or writable by others, would make systemd-tmpfiles refuse every
                # path under it at boot: no /run/osyr-greeter, no login screen (15 Dec 2026)
                if out or kind != "d" or (uid, gid) != ROOT_OWNER or mode & 0o022:
                    raise ValueError("root")
            elif not out or any(p in ("", ".", "..") for p in parts) \
                    or kinds.get("/".join(parts[:-1]) or ".") != "d":
                raise ValueError("path")
            size = sha = csize = None
            if kind == "f":
                size, sha = int(f[5]), f[6]
                csize = int(f[7]) if f[7] else None
                if size < 0 or len(sha) != 64 or set(sha) - hexdigits or (csize is not None and csize <= 0) \
                        or (size == 0 and sha != EMPTY_SHA256):
                    raise ValueError("content")
            elif kind == "h":
                if kinds.get(link) != "f":
                    raise ValueError("hard link")
            elif kind == "l":
                if not link or "\0" in link:
                    raise ValueError("symlink")
            elif kind in "cb":
                major, minor = link.split(":")
                link = os.makedev(int(major), int(minor))
            xattrs = []
            for item in filter(None, f[9].split(",")):
                name, value = item.split("=", 1)
                xattrs.append((urllib.parse.unquote(name), base64.b64decode(value, validate=True)))
        except (ValueError, TypeError, OverflowError) as e:
            raise ImageError(f"the list of files is not valid (line {n}: {e})")
        kinds[path] = kind
        out.append(Entry(kind, mode, uid, gid, mtime, size, sha, csize, link, tuple(xattrs), path))
    if not out:
        raise ImageError("the list of files is empty")
    return out


def fetch_list(m):
    """Downloads the list the signed manifest names and checks its sha256."""
    name, size = m["FILES"], int(m["FILES_SIZE"])
    if "/" in name or name.startswith(".") or "/" in m["OBJECTS"] or m["OBJECTS"].startswith("."):
        raise ImageError("bad file names in the manifest")
    url = m["URL"].rsplit("/", 1)[0] + "/" + name
    try:
        data = get(url, limit=size + 1)
    except OSError as e:
        raise ImageError(f"cannot download {url}: {getattr(e, 'reason', e)}")
    if len(data) != size or hashlib.sha256(data).hexdigest() != m["FILES_SHA256"]:
        raise ImageError("the list of files does not match the signed manifest")
    p = subprocess.run(["xz", "-dc"], input=data, capture_output=True)
    if p.returncode != 0:
        raise ImageError("the list of files cannot be unpacked")
    return parse_list(p.stdout.decode("ascii", "replace"))


def _copy(read, dst, size):
    """read() -> dst, at most size bytes; returns (sha256, bytes). Blocks of zeros are
    left as holes."""
    h = hashlib.sha256()
    done = 0
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        while done <= size:
            b = read(min(BLOCK, size + 1 - done))
            if not b:
                break
            h.update(b)
            if b.count(0) == len(b):
                os.lseek(fd, len(b), os.SEEK_CUR)
            else:
                _write_all(fd, b)
            done += len(b)
        os.ftruncate(fd, min(done, size))
    finally:
        os.close(fd)
    return h.hexdigest(), done


def copy_verified(src, dst, e):
    """The running system's file to the new slot, if it is the one in the list."""
    try:
        fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return False
    with os.fdopen(fd, "rb", buffering=0) as f:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size != e.size:
            return False
        digest, n = _copy(f.read, dst, e.size)
    if digest != e.sha or n != e.size:
        os.unlink(dst)
        return False
    return True


def object_name(sha):
    return f"{sha[:2]}/{sha}.xz"


def fetch_objects(base, wanted):
    """Downloads the objects {sha256: compressed size} to /home; the ones already there
    with their size are not downloaded again. Returns the bytes downloaded."""
    where = OBJECTS_DIR
    os.makedirs(where, mode=0o700, exist_ok=True)
    for f in os.listdir(where):
        if f[:-3] not in wanted or not f.endswith(".xz"):
            os.unlink(os.path.join(where, f))
    todo = {s: n for s, n in wanted.items()
            if not (os.path.exists(f"{where}/{s}.xz") and os.path.getsize(f"{where}/{s}.xz") == n)}
    total = sum(todo.values())
    free = shutil.disk_usage(where).free
    if total + 256 * 1024 ** 2 > free:
        raise ImageError(f"not enough free space in /home for the changed files: {total / 1e6:.0f} MB needed")
    if not todo:
        return 0
    if base.startswith("file://"):
        for s in todo:
            try:
                shutil.copyfile(f"{base[7:]}/{object_name(s)}", f"{where}/{s}.xz")
            except OSError as e:
                raise ImageError(f"object {s[:12]} is not published: {e}")
    else:
        def quoted(text):  # inside "" in a curl config file
            return text.replace("\\", "\\\\").replace('"', '\\"')
        conf = os.path.join(where, "curl.conf")
        with open(conf, "w") as f:
            for s in todo:
                if os.path.exists(f"{where}/{s}.xz"):
                    os.unlink(f"{where}/{s}.xz")  # wrong size: not something to resume
                f.write(f'url = "{quoted(base)}/{object_name(s)}"\noutput = "{quoted(where)}/{s}.xz"\n')
        p = subprocess.run(["curl", "-q", "-fsSL", "--retry", "5", "--retry-delay", "5", "-A", USER_AGENT,
                            "--max-filesize", str(max(todo.values())), "--parallel", "--parallel-max", "4",
                            "-K", conf], capture_output=True, text=True)
        os.unlink(conf)
        if p.returncode != 0:
            raise ImageError(f"downloading the changed files stopped: {p.stderr.strip()[-200:]}")
    for s, n in todo.items():
        if not os.path.exists(f"{where}/{s}.xz") or os.path.getsize(f"{where}/{s}.xz") != n:
            raise ImageError(f"object {s[:12]} does not have the size in the list")
    return total


def unpack_object(path, dst, e):
    """An object (xz) to its file in the new slot; its content must be the listed one."""
    x = subprocess.Popen(["xz", "-dc", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        digest, n = _copy(x.stdout.read, dst, e.size)
        whole = n == e.size and x.wait(timeout=60) == 0  # xz read it to its end and found it sound
    finally:
        x.kill()
        x.wait()
    if digest != e.sha or not whole:
        os.unlink(dst)
        raise ImageError(f"the downloaded {e.path} is not the file in the signed list")


def set_attributes(entries, dst):
    """Owner, mode, extended attributes and time of every entry (directories included,
    so this goes after the last file is written)."""
    for e in entries:
        if e.kind == "h":
            continue
        p = os.path.join(dst, e.path)
        os.chown(p, e.uid, e.gid, follow_symlinks=False)  # (it clears setuid and capabilities)
        if e.kind != "l":
            os.chmod(p, e.mode)
        for name, value in e.xattrs:
            os.setxattr(p, name, value, follow_symlinks=False)
        os.utime(p, (e.mtime, e.mtime), follow_symlinks=False)


def fill_tree(m, entries, src, dst, limit=None):
    """Builds in dst (an empty filesystem) the root the list describes, from src (the
    running root) and downloaded objects. limit: most bytes worth downloading this way.
    Returns {"copied": files taken from src, "fetched": files downloaded,
    "bytes": bytes downloaded}."""
    kinds = {e.path: e.kind for e in entries}
    for name in os.listdir(dst):  # (mkfs leaves lost+found: kept only if the list has it)
        p = os.path.join(dst, name)
        if os.path.isdir(p) and not os.path.islink(p):
            if kinds.get(name) != "d":
                shutil.rmtree(p)
        else:
            os.unlink(p)
    total = sum(e.size for e in entries if e.kind == "f") or 1
    done, shown, copied = 0, -1, 0
    need = []
    for e in entries:
        p = os.path.join(dst, e.path)
        if e.kind == "d":
            if not os.path.isdir(p) or os.path.islink(p):
                os.mkdir(p, 0o700)
        elif e.kind == "f":
            if e.size == 0:
                os.close(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            elif copy_verified(os.path.join(src, e.path), p, e):
                copied += 1
            elif e.csize is None:
                raise ImageError(f"{e.path} on this computer is not the new version's, and it is not "
                                 "published on its own")
            else:
                need.append(e)
            done += e.size
            if done * 10 // total != shown:
                shown = done * 10 // total
                print(f"  copying this system to the other slot: {shown * 10}%", flush=True)
        elif e.kind == "l":
            os.symlink(e.link, p)
        elif e.kind != "h":
            os.mknod(p, FILE_TYPES[e.kind] | 0o600, e.link if e.kind in "cb" else 0)
    wanted = {e.sha: e.csize for e in need}
    size = sum(wanted.values())
    if len(wanted) > MAX_OBJECTS or (limit is not None and size > limit):
        raise ImageError(f"{len(need)} files changed ({size / 1e6:.0f} MB)")
    fetched = 0
    if need:
        print(f"Downloading the {len(need)} files that changed ({size / 1e6:.1f} MB)...", flush=True)
        fetched = fetch_objects(m["URL"].rsplit("/", 1)[0] + "/" + m["OBJECTS"], wanted)
        for e in need:
            unpack_object(f"{OBJECTS_DIR}/{e.sha}.xz", os.path.join(dst, e.path), e)
    for e in entries:
        if e.kind == "h":
            os.link(os.path.join(dst, e.link), os.path.join(dst, e.path), follow_symlinks=False)
    set_attributes(entries, dst)
    return {"copied": copied, "fetched": len(need), "bytes": size, "downloaded": fetched}


def verify_tree(entries, dst):
    """dst holds exactly what the signed list says: every entry with its type, mode,
    owner, time, link, extended attributes and content (read again), and nothing else."""
    by = {e.path: e for e in entries}
    links = collections.Counter(e.link for e in entries if e.kind == "h")
    found = {".": os.lstat(dst)}

    def walk(rel):
        with os.scandir(os.path.join(dst, rel)) as it:
            for x in it:
                path = x.name if rel == "." else f"{rel}/{x.name}"
                st = found[path] = x.stat(follow_symlinks=False)
                if stat.S_ISDIR(st.st_mode):
                    walk(path)
    walk(".")

    def bad(path, what):
        raise ImageError(f"the new system does not match the signed list: {path}: {what}")

    for path in found:
        if path not in by:
            bad(path, "not in the list")
    for e in entries:
        if e.path not in found:
            bad(e.path, "missing")
    for e in entries:
        st = found[e.path]
        p = os.path.join(dst, e.path)
        if stat.S_IFMT(st.st_mode) != FILE_TYPES[e.kind]:
            bad(e.path, "type")
        if e.kind == "h":  # the same file as its first name, which is checked as "f"
            if st.st_ino != found[e.link].st_ino:
                bad(e.path, "hard link")
            continue
        if e.kind != "l" and stat.S_IMODE(st.st_mode) != e.mode:
            bad(e.path, "mode")
        if (st.st_uid, st.st_gid) != (e.uid, e.gid):
            bad(e.path, "owner")
        if int(st.st_mtime) != e.mtime:
            bad(e.path, "time")
        have = tuple((n, os.getxattr(p, n, follow_symlinks=False))
                     for n in sorted(os.listxattr(p, follow_symlinks=False)))
        if have != tuple(sorted(e.xattrs)):
            bad(e.path, "extended attributes")
        if e.kind == "f":
            if st.st_size != e.size or st.st_nlink != 1 + links[e.path]:
                bad(e.path, "size or links")
            if file_sha256(p) != e.sha:
                bad(e.path, "content")
        elif e.kind == "l":
            if os.readlink(p) != e.link:
                bad(e.path, "symlink target")
        elif e.kind in "cb":
            if st.st_rdev != e.link:
                bad(e.path, "device")


def files_estimate(m, root=None):
    """About how many bytes 'apply' would download file by file, or None if it would
    take the whole image. Quick: compares sizes, not contents. root: the running one."""
    try:
        if not has_files(m):
            return None
        total = int(m["FILES_SIZE"])
        for e in fetch_list(m):
            if e.kind != "f" or e.size == 0:
                continue
            try:
                st = os.lstat(os.path.join(root or code.ROOT, e.path))
                same = stat.S_ISREG(st.st_mode) and st.st_size == e.size
            except OSError:
                same = False
            if not same:
                if e.csize is None:
                    return None
                total += e.csize
        return total if total <= files_limit(m) else None
    except (ImageError, OSError, ValueError, KeyError, subprocess.SubprocessError):
        return None


def files_limit(m):
    """Above half of the whole download, the whole image is used: it is one request
    that resumes, and what it writes is checked as a single sha256."""
    return int(m.get("UPDATE_SIZE") or m["IMAGE_SIZE"]) // 2


def files_update(m, dev, target, mounts):
    """The free slot (dev) made from this system's files and the changed ones. On
    return dev holds the verified new root, not mounted. ImageError (or OSError): dev
    is in an unknown state and the caller writes the whole image over it."""
    entries = fetch_list(m)
    with open(dev, "rb") as f:
        cap = f.seek(0, 2)
    size = sum(e.size for e in entries if e.kind == "f")
    if size * 1.05 + 256 * 1024 ** 2 > cap:
        raise ImageError(f"the new system ({size / 2**30:.1f} GiB) does not fit in its partition")
    for e in entries:  # (before erasing the slot: a model of another size ends this at once)
        if e.kind == "f" and e.size and e.csize is None:
            here = os.path.join(code.ROOT, e.path)
            if not os.path.isfile(here) or os.path.getsize(here) != e.size:
                raise ImageError(f"{e.path} on this computer is not the new version's")
    # A bind mount of / sees the root without what is mounted on top (/home, /tmp...)
    src = mounts.mount(code.ROOT, f"{WORK}/cur", "--bind")
    run(["mkfs.ext4", "-q", "-F", "-L", f"osyr-{target}", dev])
    new = mounts.mount(dev, f"{WORK}/new")
    stats = fill_tree(m, entries, src, new, files_limit(m))
    mounts.close()
    run(["sync"])
    # mounted again: what is checked is what the disk holds, not what memory remembers
    print("Checking every file of the new system against the signed list...", flush=True)
    new = mounts.mount(dev, f"{WORK}/new", "-o", "ro")
    verify_tree(entries, new)
    mounts.close()
    shutil.rmtree(OBJECTS_DIR, ignore_errors=True)
    return stats


# --- check -----------------------------------------------------------------------------

def state():
    sig, cur = slots.running()
    return sig, cur, slots.other(cur)


checked = {}   # the manifest the last image_check() verified and compared


def image_check(args):
    r = need_root("check")
    if r:
        return r
    try:
        sig, cur, target = state()
    except slots.SlotError as e:
        return fail("UPDATE_IMAGE_NOT_INSTALLED", "To get a new version on the USB, download the image "
                    "from ccmai.org/osyr.", text=str(e))
    try:
        m = latest()
        base = installed_image()
        newer = is_newer(m["COMMIT"], base)
    except (ImageError, code.NoRelease, RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        return fail("UPDATE_IMAGE_CHECK_FAILED", "Check the network with: osyr net status",
                    {"error": str(e)}, text=f"Could not check for a new OSYR version: {e}")
    checked["manifest"] = m   # what apply installs is this one, the one that was just judged
    data = {"version": m["VERSION"], "commit": m["COMMIT"], "installed": base, "slot": cur,
            "target": target, "download": int(plan(m, check_hash=False)["IMAGE_SIZE"])}
    if not newer:
        return Result(True, "UPDATE_NONE", data, text=f"OSYR {m['VERSION']} is the latest version "
                      f"and this computer has it (or a newer one).")
    gb = data["download"] / 1e9
    size = f"{gb:.1f} GB to download"
    small = files_estimate(m)  # file by file: only what changed
    if small is not None:
        data["download"] = small
        size = f"about {max(small / 1e6, 0.1):.1f} MB to download"
    return Result(True, "UPDATE_AVAILABLE", data, "Type /update in the OSYR chat (or: sudo osyr update image apply)",
                  text=f"New OSYR version: {m['VERSION']} ({size}).")


# --- apply -----------------------------------------------------------------------------

def download(m):
    """osyr.img.xz to /home (resumable); downloads of other versions are deleted."""
    os.makedirs(DOWNLOADS, mode=0o700, exist_ok=True)
    name = f"osyr-{m['COMMIT'][:12]}-{m.get('KIND', 'full')}.img.xz"
    path = os.path.join(DOWNLOADS, name)
    for f in os.listdir(DOWNLOADS):
        if f != name:
            os.unlink(os.path.join(DOWNLOADS, f))
    size = int(m["IMAGE_SIZE"])
    have = os.path.getsize(path) if os.path.exists(path) else 0
    free = shutil.disk_usage(DOWNLOADS).free
    if size - have + 256 * 1024 ** 2 > free:
        raise ImageError(f"not enough free space in /home: {(size - have) / 1e9:.1f} GB needed, "
                         f"{free / 1e9:.1f} GB free")
    if have < size:
        print(f"Downloading OSYR {m['VERSION']} ({size / 1e9:.1f} GB"
              + (f", resuming at {have / 1e9:.1f} GB" if have else "") + ")...", flush=True)
        if m["URL"].startswith("file://"):
            shutil.copyfile(m["URL"][7:], path)
        else:
            p = subprocess.run(["curl", "-q", "-fL", "-C", "-", "--retry", "5", "--retry-delay", "5",
                                "-A", USER_AGENT, "-o", path, m["URL"]]
                               + (["-#"] if sys.stdout.isatty() else ["-sS"]))
            if p.returncode != 0:
                raise ImageError("the download stopped; run the update again to resume it")
    if os.path.getsize(path) != size:
        os.unlink(path)
        raise ImageError("the downloaded file has the wrong size; run the update again")
    print("Checking the download...", flush=True)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(BLOCK), b""):
            h.update(b)
    if h.hexdigest() != m["IMAGE_SHA256"]:
        os.unlink(path)
        raise ImageError("the downloaded file is damaged (sha256 does not match); run the update again")
    return path


def write_root(path, m, dev):
    """The image's root (ROOT_OFFSET/ROOT_SIZE inside osyr.img) to partition dev."""
    off, size = int(m["ROOT_OFFSET"]), int(m["ROOT_SIZE"])
    with open(dev, "rb") as f:
        cap = f.seek(0, 2)
    if size > cap:
        raise ImageError(f"the new system ({size / 2**30:.1f} GiB) does not fit in its partition "
                         f"({cap / 2**30:.1f} GiB)")
    x = subprocess.Popen(["xzcat", path], stdout=subprocess.PIPE)
    h = hashlib.sha256()
    done, shown = 0, -1
    try:
        skip = off
        while skip:
            b = x.stdout.read(min(BLOCK, skip))
            if not b:
                raise ImageError("the image ends before the system partition")
            skip -= len(b)
        fd = os.open(dev, os.O_WRONLY)
        try:
            while done < size:
                b = x.stdout.read(min(BLOCK, size - done))
                if not b:
                    raise ImageError("the image ends inside the system partition")
                _write_all(fd, b)
                h.update(b)
                done += len(b)
                pct = done * 100 // size
                if pct // 10 != shown:
                    shown = pct // 10
                    print(f"  writing the new system: {pct}%", flush=True)
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        x.kill()
        x.wait()
    if h.hexdigest() != m["ROOT_SHA256"]:
        raise ImageError("the written system does not match the signed manifest")


def _write_all(fd, b):
    v = memoryview(b)
    while v:
        n = os.write(fd, v)
        v = v[n:]


def _people_uid(line):
    try:
        return mu.FIRST_UID <= int(line.split(":")[2]) <= mu.LAST_UID
    except (IndexError, ValueError):
        return False


def _table(path):
    rows = {}
    try:
        for line in open(path):
            line = line.rstrip("\n")
            if line and not line.startswith("#"):
                rows[line.split(":", 1)[0]] = line
    except OSError:
        pass
    return rows


def _fsync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# The order the account files are written in (merge_accounts, drop_account): passwd last. A name exists only through
# its passwd line, so until passwd is replaced the system is as before for login, and a cut anywhere before leaves at
# most lines nobody can use (a shadow line, a group, a range for a name passwd does not have yet, or no longer
# grants anything to); a repeated merge or removal still sees dst's passwd as it was and decides the same
ACCOUNT_FILES = (("shadow", 0o600), ("gshadow", 0o600), ("group", 0o644), ("passwd", 0o644))


def _write_table(path, rows, mode):
    """Replaces an account file whole: a new file (made 0600, then given the old file's mode, or `mode`), written and
    flushed to the disk, renamed over the old one, and the folder flushed, so a power cut leaves either file, whole,
    and the files are on the disk in the order they were written. `rows` is a table by name, or (subuid and subgid,
    where a name may have several lines) the list of lines."""
    lines = list(rows.values()) if isinstance(rows, dict) else list(rows)
    st = os.stat(path) if os.path.exists(path) else None
    tmp = path + ".osyr-tmp"
    with contextlib.suppress(FileNotFoundError):
        os.unlink(tmp)  # left by a cut: never written through (it could be a link)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w") as f:
        os.fchmod(f.fileno(), st.st_mode & 0o7777 if st else mode)
        f.write("".join(l + "\n" for l in lines))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    _fsync_dir(os.path.dirname(path) or ".")


def _subid_lines(path):
    """The lines of etc/subuid or etc/subgid, in order. A name may have several (usermod --add-subuids gives a second
    range), so these files are never read as one line per name."""
    try:
        return [l for l in (x.rstrip("\n") for x in open(path)) if l and not l.startswith("#")]
    except OSError:
        return []


def _subid_span(line):
    f = line.split(":")
    return int(f[1]), int(f[1]) + int(f[2])


def merge_subids(src, dst, names):
    """etc/subuid and etc/subgid: the subordinate ranges of `names` (the people) from src go into dst, all of them
    (a person may have several), src's lines replacing dst's for a name both have. A range that overlaps another
    name's in dst is not carried (the files of that person's home were made with it, so it cannot be moved): its
    name is in the list returned. Lines of other names in dst stay as they are."""
    clash = []
    for n in ("subuid", "subgid"):
        old, new = _subid_lines(f"{src}/etc/{n}"), _subid_lines(f"{dst}/etc/{n}")
        if not old:
            continue
        for who in sorted(names):
            mine = [l for l in old if l.split(":", 1)[0] == who]
            if not mine:
                continue
            taken = []
            for l in new:
                if l.split(":", 1)[0] != who:
                    with contextlib.suppress(IndexError, ValueError):
                        taken.append(_subid_span(l))
            carried = []
            for l in mine:
                try:
                    lo, hi = _subid_span(l)
                except (IndexError, ValueError):
                    continue
                if any(lo < b and a < hi for a, b in taken):
                    if who not in clash:
                        clash.append(who)
                    continue
                if l not in carried:
                    carried.append(l)
            if carried:
                new = [l for l in new if l.split(":", 1)[0] != who] + carried
        _write_table(f"{dst}/etc/{n}", new, 0o644)
    return clash


def _drop_from(tables, dst, u, keep_group=False):
    """Takes account `u` out of `tables` (passwd, shadow, group, gshadow of dst, changed in place): its lines, its own
    group (the one of its primary gid and its name, unless keep_group), its memberships; dst's subid files are
    rewritten here. True when it was there."""
    if u not in tables["passwd"]:
        return False
    gid = tables["passwd"][u].split(":")[3]
    del tables["passwd"][u]
    tables["shadow"].pop(u, None)
    g = tables["group"].get(u)
    if not keep_group and g is not None and g.split(":")[2] == gid:
        del tables["group"][u]
        tables["gshadow"].pop(u, None)
    for table in (tables["group"], tables["gshadow"]):
        for name, line in table.items():
            f = line.split(":")
            if len(f) > 3 and u in f[3].split(","):
                f[3] = ",".join(m for m in f[3].split(",") if m and m != u)
                table[name] = ":".join(f)
    for n in ("subuid", "subgid"):
        rows = _subid_lines(f"{dst}/etc/{n}")
        kept = [l for l in rows if l.split(":", 1)[0] != u]
        if len(kept) != len(rows):
            _write_table(f"{dst}/etc/{n}", kept, 0o644)
    return True


def drop_stick_user(old, new, dst):
    """The image ships the USB stick's person (multiuser.STICK_USER, the factory password, an administrator, uid
    1000). osyr-install takes that account out of an installed system and its first person usually gets uid 1000.
    So when the system being merged from (old) has accounts but no STICK_USER, the new image's one goes: its
    passwd, shadow, own group, memberships and subordinate ranges in dst. Otherwise an update would bring back a
    factory-password administrator, with the same uid as the machine's first person. A machine that still has
    the account (the stick, a system installed before v0.60, or a person made later with that name) keeps it.
    `new` (the tables of dst) is changed in place; the subid files of dst are rewritten here."""
    u = mu.STICK_USER
    if not old["passwd"] or u in old["passwd"] or u not in new["passwd"]:
        return
    _drop_from(new, dst, u, keep_group=u in old["group"])


def drop_account(root, name, uid=None):
    """A person removed on this system (osyr people remove) goes from the other slot's root too: merging never
    removes anybody, so without this they would come back with an update or a rollback, able to log in there.
    Only a person (uid in the people's range), and with `uid` only the account with that uid (a person of the same
    name made later is somebody else). True when the account was there and is gone."""
    tables = {n: _table(f"{root}/etc/{n}") for n in ("passwd", "shadow", "group", "gshadow")}
    line = tables["passwd"].get(name)
    if line is None or not _people_uid(line) or uid is not None and line.split(":")[2] != str(uid):
        return False
    _drop_from(tables, root, name)
    for n, mode in ACCOUNT_FILES:  # passwd last: until it goes, a repeated removal finds the person and ends it
        if tables[n] or os.path.exists(f"{root}/etc/{n}"):
            _write_table(f"{root}/etc/{n}", tables[n], mode)
    return True


# The groups whose membership `osyr people` manages for people (an administrator; a person at all): src decides
MANAGED_GROUPS = (mu.ADMIN_GROUP, mu.GROUP)


def merge_accounts(src, dst, both_stale=None, dropping=(), recent="destination"):
    """Accounts from the new root + passwords from the current one; added users (uid >= 1000)
    and group membership are kept. New system users stay. People (uid FIRST_UID..LAST_UID, docs/MULTIUSER-PLAN.md
    2.3.5) are merged in whichever direction the roots are given: a person only in src is added to dst, a person in
    both takes src's passwd and shadow line (a password changed on src wins), the members of the other groups are
    united, and their subuid/subgid ranges go too. In MANAGED_GROUPS (wheel, osyr-people) src's membership replaces
    dst's for every person src has (a union could never take anybody out: a person made no longer an administrator
    would be one again after an update or a rollback); system accounts and people src lacks keep dst's.
    That takes src as the newer side. When BOTH sides changed since they last agreed (both_stale; by default, both
    roots carry the stale-accounts mark), neither is: for a person both have, a managed group keeps them only if both
    sides do (least privilege: an administrator demoted on either side stays demoted; a promotion on one side has to be
    made again), and a person's password is the one changed last (shadow's last-change day; on the same day the side
    that ran most recently, `recent`: "source" or "destination", said by the caller; _newer_password). A merge never leaves wheel without a person (a promotion on one side and a demotion on the other
    would): then every person either side had as an administrator is one (_admins_left); `dropping`, the (name, uid)
    the caller takes out with drop_account right after, do not count as left. Returns the names whose range
    clashed."""
    if both_stale is None:
        both_stale = os.path.exists(f"{src}{mu.STALE_ACCOUNTS}") and os.path.exists(f"{dst}{mu.STALE_ACCOUNTS}")
    old = {n: _table(f"{src}/etc/{n}") for n in ("passwd", "shadow", "group", "gshadow")}
    new = {n: _table(f"{dst}/etc/{n}") for n in ("passwd", "shadow", "group", "gshadow")}
    wheel_before = new["group"].get(mu.ADMIN_GROUP)
    drop_stick_user(old, new, dst)
    def user(line):
        try:
            return 1000 <= int(line.split(":")[2]) < 60000
        except (IndexError, ValueError):
            return False

    def same(u):
        return u in old["passwd"] and u in new["passwd"] \
            and old["passwd"][u].split(":")[2:4] == new["passwd"][u].split(":")[2:4]
    added = [u for u, l in old["passwd"].items() if u not in new["passwd"] and user(l)]
    # An added user dst's passwd has but its shadow lacks: a merge cut short by a power cut (the files are written one
    # by one; in the order passwd first, before v0.60.0's fix, passwd could be in and the rest not). dst never had them
    # as its own, so they are taken as added: src's password, own group and memberships (not as shared, where least
    # privilege would take src's memberships away for a group line not written yet)
    half = [u for u, l in new["passwd"].items() if user(l) and same(u) and u not in new["shadow"]
            and u in old["shadow"]]
    for u in added:
        new["passwd"][u] = old["passwd"][u]
    fresh = added + half
    for u, l in old["passwd"].items():  # a person's own line (shell, name): the current one
        if u in new["passwd"] and _people_uid(l) and _people_uid(new["passwd"][u]) \
                and l.split(":")[2] == new["passwd"][u].split(":")[2]:
            new["passwd"][u] = l
    # The people src knows: in the groups OSYR manages for them (wheel, osyr-people) src's membership is the truth for
    # them, so a person made no longer an administrator there (osyr people admin NAME off) is not one here either
    known = {u for u, l in old["passwd"].items() if _people_uid(l)}
    # (both sides newer in something: a person both had before this merge stays in a managed group only if both say so)
    shared = known & {u for u, l in new["passwd"].items() if _people_uid(l) and u not in fresh}
    for u in list(new["shadow"]) + fresh:  # passwords: the current ones
        if u not in old["shadow"]:
            continue
        if both_stale and u in shared and u in new["shadow"]:
            _newer_password(new["shadow"], old["shadow"], u, recent)
        else:
            new["shadow"][u] = old["shadow"][u]
    gids = {l.split(":")[2] for l in new["group"].values() if len(l.split(":")) > 2}

    def own_group(line):
        """src's group `line` is the primary group of a user this merge gives everything (fresh), or of a user both
        have, the same, whose primary group dst lacks (a cut short merge's)."""
        gid = line.split(":")[2]
        return any(old["passwd"][u].split(":")[3] == gid and (u in fresh or same(u) and gid not in gids)
                   for u, l in new["passwd"].items() if user(l) and u in old["passwd"])
    for g, line in old["group"].items():
        members = set(filter(None, line.split(":")[3].split(",")))
        if g in new["group"]:
            f = new["group"][g].split(":")
            keep = members & set(new["passwd"])
            there = set(filter(None, f[3].split(",")))
            if g in MANAGED_GROUPS and both_stale:
                keep = (keep - shared) | (keep & there & shared)
                there -= known
            elif g in MANAGED_GROUPS:
                there -= known
            f[3] = ",".join(sorted(there | keep))
            new["group"][g] = ":".join(f)
        elif own_group(line):
            new["group"][g] = line  # an added user's own group
            if g in old["gshadow"]:
                new["gshadow"][g] = old["gshadow"][g]
    for g, line in old["group"].items():  # a user's own group dst has without its gshadow line (a cut short merge's)
        gid = line.split(":")[2]
        if g in new["group"] and g not in new["gshadow"] and g in old["gshadow"] \
                and new["group"][g].split(":")[2] == gid \
                and any(same(u) and old["passwd"][u].split(":")[3] == gid for u in new["passwd"]):
            new["gshadow"][g] = old["gshadow"][g]
    _admins_left(new, old["group"].get(mu.ADMIN_GROUP), wheel_before, dropping)
    names = {u for u, l in new["passwd"].items() if _people_uid(l)}
    clash = merge_subids(src, dst, names)  # ranges, shadow, gshadow and group before passwd (ACCOUNT_FILES)
    for n, mode in ACCOUNT_FILES:
        if new[n]:
            _write_table(f"{dst}/etc/{n}", new[n], mode)
    return clash


def _lastchg(line):
    """shadow's last-change field (days since 1970), or -1 when it is empty or not a number."""
    f = (line or "").split(":")
    return int(f[2]) if len(f) > 2 and f[2].strip().isdigit() else -1


def _newer_password(dst_shadow, src_shadow, u, recent="destination"):
    """(merge_accounts, both sides stale) A person's password changed on either side: the line whose last change is
    newer wins (chpasswd writes today's day); on the same day the side that ran most recently (`recent`), whose
    password is most likely the newest, and the one the key file on /home opens with. Said in the update log by side
    and day, never with the hash."""
    mine, theirs = dst_shadow[u], src_shadow[u]
    if mine == theirs:
        return
    a, b = _lastchg(theirs), _lastchg(mine)
    if a > b or a == b and recent == "source":
        dst_shadow[u] = theirs
        kept = "source"
    else:
        kept = "destination"
    code.log_event("update image accounts", "password-chosen", user=u, kept=kept,
                   source_day=a, destination_day=b, **({"same_day": "ran most recently"} if a == b else {}))


def _members(line):
    f = (line or "").split(":")
    return set(filter(None, f[3].split(","))) if len(f) > 3 else set()


def _admins_left(new, src_wheel, dst_wheel, dropping=()):
    """(merge_accounts) wheel as merged keeps at least one person: when none is left (both sides stale, ben made an
    administrator on one and ana, the only other, taken out of it on the other), every person either side had in
    wheel and the merged accounts still have is one again, and the update log says so. Nobody able to administer
    the computer would be worse than an administrator too many: one of them can take it back. A person about to be
    dropped (`dropping`: (name, uid), uid None for any; as drop_account matches them) is not left."""
    line = new["group"].get(mu.ADMIN_GROUP)
    if line is None:
        return
    gone = {n for n, uid in dropping if n in new["passwd"]
            and (uid is None or new["passwd"][n].split(":")[2] == str(uid))}
    people_now = {u for u, l in new["passwd"].items() if _people_uid(l)} - gone
    have = _members(line)
    if have & people_now:
        return
    back = (_members(src_wheel) | _members(dst_wheel)) & people_now
    if not back:
        return
    f = line.split(":")
    f[3] = ",".join(sorted(have | back))
    new["group"][mu.ADMIN_GROUP] = ":".join(f)
    code.log_event("update image accounts", "admins-kept", admins=",".join(sorted(back)),
                   why="no administrator was left after merging both systems' accounts")


def copy_path(src, dst):
    if os.path.islink(src):
        if os.path.lexists(dst):
            os.unlink(dst)
        os.symlink(os.readlink(src), dst)
    elif os.path.isdir(src):
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(src, dst, symlinks=True)
    else:
        shutil.copy2(src, dst)


# Who may sign and where versions come from are the new version's own, never carried over: a
# changed copy would outlive every update (a withdrawn key, an unsigned channel, another server)
NOT_KEPT = ("etc/osyr/update-signers", "etc/osyr/update-revoked", "etc/osyr/update.conf")
CONF_KEPT = ("AUTO_CHECK", "FILE_UPDATE")   # the person's own choices in update.conf: these stay
replaced = []                               # what merge_osyr_conf() did not keep, for the last message


def update_conf(src, dst):
    """The new version's update.conf, with the person's own yes/no choices put into it."""
    old, path = code.read_kv(f"{src}/etc/osyr/update.conf"), f"{dst}/etc/osyr/update.conf"
    try:
        lines = open(path).read().splitlines()
    except OSError:
        return
    new = code.read_kv(path)
    for k in CONF_KEPT:
        v = old.get(k)
        if v in ("yes", "no") and v != new.get(k):
            lines = [x for x in lines if not x.startswith(k + "=")] + [f"{k}={v}"]
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


def merge_osyr_conf(src, dst, base):
    """/etc/osyr/*: what the person changed from their OSYR version is kept
    (if the new version changed it too, the new one is left alongside as .osyr-new)."""
    kept = []
    del replaced[:]
    try:
        files = code.overlay_files(base) if base else {}
    except RuntimeError:
        # no git clone (e.g. going back from a slot that did not have it)
        try:
            code.fetch()
            files = code.overlay_files(base)
        except (RuntimeError, code.NoRelease, OSError, subprocess.SubprocessError):
            # no network: the other slot keeps its /etc/osyr (the one from when it was in use)
            return kept
    for path, _ in sorted(files.items()):
        if not path.startswith("etc/osyr/") or path == "etc/osyr/build-info":
            continue
        try:
            cur = open(f"{src}/{path}", "rb").read()
        except OSError:
            continue
        b = code.blob(base, f"{code.OVERLAY}/{path}")
        if cur == b:
            continue  # untouched: the new version's one applies
        if path in NOT_KEPT and not code.testing():
            replaced.append("/" + path)
            if path.endswith("update.conf"):
                update_conf(src, dst)
            continue
        new_path = f"{dst}/{path}"
        if os.path.exists(new_path) and open(new_path, "rb").read() not in (b, cur):
            shutil.copy2(new_path, new_path + ".osyr-new")
        os.makedirs(os.path.dirname(new_path), exist_ok=True)
        shutil.copy2(f"{src}/{path}", new_path)
        kept.append("/" + path)
    return kept


SLOT_ROOM_MARGIN = 512 * 1024 * 1024  # free space left on the new system after the copy, at least


LEGACY_SLOT_RE = re.compile(r"prefix-[0-9a-f]{16}\.bin\Z")   # before v0.60 the name had no uid


def slot_file_mine(name, uids):
    """A saved prompt that may be carried: an older name without a uid, or one named for one of `uids` (any uid when
    the account files name no person: the machine has at most one, so the files can only be theirs)."""
    m = mu.SLOT_FILE_RE.match(name)
    return bool(LEGACY_SLOT_RE.match(name)) or (m is not None and (not uids or int(m.group(1)) in uids))


def open_newest_slot(src, uids=None, kind="prefix"):
    """The newest saved state under src of this kind ("prefix" or "head", warmup.slot_name), opened for reading:
    (fd, name, size) or None. The folder belongs to the
    model's service user (DynamicUser), which could put links there: the folder is opened without following one
    (every part of the path), each file too (O_NOFOLLOW), and only a regular file is taken (fstat on the fd)."""
    fd = os.open(src, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in warmup.SLOTS_DIR.split("/"):
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = nxt
        best = None
        for name in os.listdir(fd):
            if not (name.startswith(kind + "-") and name.endswith(".bin")) or not slot_file_mine(name, uids or ()):
                continue
            st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if stat.S_ISREG(st.st_mode) and (best is None or st.st_mtime > best[1]):
                best = (name, st.st_mtime)
        if best is None:
            return None
        f = os.open(best[0], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        st = os.fstat(f)
        if not stat.S_ISREG(st.st_mode):
            os.close(f)
            return None
        return f, best[0], st.st_size
    finally:
        os.close(fd)


def slot_folder(dst):
    """The saved states' folder in the system at dst, made if missing, refused if any part of it is a link or not a
    folder (an older slot, when going back, was the service's to change). Returns its path."""
    path = dst
    for i, part in enumerate(warmup.SLOTS_DIR.split("/")):
        path = os.path.join(path, part)
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            os.mkdir(path, 0o700 if part == "private" else 0o755)
            st = os.lstat(path)
        if not stat.S_ISDIR(st.st_mode):
            raise OSError(f"{os.path.join(*warmup.SLOTS_DIR.split('/')[:i + 1])} is not a folder (a link?)")
        if part == "private" and st.st_mode & 0o777 != 0o700:
            os.chmod(path, 0o700)
    return path


def carry_llama_slot(src, dst):
    """carry_one for the newest whole prefix and then the newest head (the prompt's start before its first use_ tool,
    osyr-chat warm_prefix). The head goes also alone: since v0.73.0 the read-ahead saves the head first and a slow
    computer may have only the head (its whole prefix not finished yet; the next start reads on from the head).
    Returns the prefix file's name, or None."""
    name = carry_one(src, dst, "prefix")
    carry_one(src, dst, "head")
    return name


def carry_one(src, dst, kind="prefix"):
    """The local model's fixed prompt already read (osyr-chat's warm_prefix; minutes on a slow laptop, 24 on the
    A8 one) goes to the new system too: only the newest file (198 MB for 4,441 tokens of the 4B; three are kept).
    Its name says which model, llama.cpp and prompt it is for (osyr/warmup.py), so a new version that changed any
    of them never restores it and osyr-llama prunes it later. var/cache/private is root's 0700 as systemd makes it
    (DynamicUser: systemd gives the rest to the service's user when it starts). Only with room to spare (the
    file and SLOT_ROOM_MARGIN); written under a temporary name and renamed, removed on any error. Root copies from
    a folder the service could change: nothing there is followed (open_newest_slot, slot_folder). A failure is
    told and the update goes on (it is only a cache). With more than one person nothing is carried (D16: the
    saved prompt holds one person's notes; the model's guard saves none then). With one, only a file that is
    theirs (named for their uid, or an older unnamed one) goes. Returns the file's name, or None."""
    who = mu.people(f"{src}/etc/passwd", f"{src}/etc/group")
    if len(who) > 1:
        return None
    try:
        got = open_newest_slot(src, {uid for _, uid in who}, kind)
    except FileNotFoundError:
        return None
    except OSError as e:
        print(f"The local model's saved prompt was not carried over ({e}); it is read again when needed.", flush=True)
        return None
    if got is None:
        return None
    fd, name, size = got
    tmp = None
    try:
        folder = slot_folder(dst)
        free = shutil.disk_usage(folder).free
        if free < size + SLOT_ROOM_MARGIN:
            raise OSError(f"not enough room on the new system: {free // 2**20} MB free, "
                          f"{(size + SLOT_ROOM_MARGIN) // 2**20} MB needed")
        tmp = os.path.join(folder, f".{name}.osyr-tmp")
        out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            while True:
                block = os.read(fd, BLOCK)
                if not block:
                    break
                view = memoryview(block)
                while view:
                    view = view[os.write(out, view):]
            os.fsync(out)
        finally:
            os.close(out)
        os.replace(tmp, os.path.join(folder, name))
        tmp = None
        return name
    except OSError as e:
        print(f"The local model's saved prompt was not carried over ({e}); it is read again when needed.", flush=True)
        return None
    finally:
        os.close(fd)
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def home_line(line):
    """This installation's /home line of fstab with nosuid,nodev among its options (docs/SECURITY-PLAN.md 3.2:
    installations made before v0.60.0 get them at their next update). Idempotent; a line it does not understand
    (fewer than four fields, a comment) or one that asks for suid or dev by name is given back as it was."""
    import re
    body = line.rstrip("\n")
    lead = body[:len(body) - len(body.lstrip())]
    parts = re.split(r"(\s+)", body.lstrip())
    fields = parts[0::2]
    if body.lstrip().startswith("#") or len(fields) < 4 or fields[1] != "/home" or not fields[3]:
        return line
    opts = fields[3].split(",")
    if "suid" in opts or "dev" in opts:
        return line
    opts += [o for o in ("nosuid", "nodev") if o not in opts]
    parts[6] = ",".join(opts)
    return lead + "".join(parts) + ("\n" if line.endswith("\n") else "")


def private_other_slot(src, dst, target_slot, encrypted, private, mounts):
    """The system's personal places on the slot being written (osyr/privstate.py). When the running system binds them
    from the encrypted /home and the new one does too, whatever that slot still has of them in clear (an older
    version's copies, when going back and forth) is emptied, and the note that the other slot may hold them is
    cleared. When the slot is an older system that does not bind them, they were copied in clear just above: the note
    says so, for `osyr security status`."""
    if not encrypted:
        return
    mark = privstate.other_slot_marker(src)
    bound_any = any(privstate.bound(place, mounts) for place, _ in privstate.PLACES)
    if private:
        for place, name in privstate.PLACES:
            path = os.path.join(dst, place)
            if privstate.bound(place, mounts) and os.path.isdir(path) and not os.path.islink(path):
                try:
                    privstate.empty(path)
                except OSError as e:
                    print(f"{name}: older copies on the new system's disk could not be removed ({e})", flush=True)
        try:
            if open(mark).read().strip() == target_slot:
                os.unlink(mark)
        except OSError:
            pass
    elif bound_any:
        os.makedirs(os.path.dirname(mark), exist_ok=True)
        with open(mark, "w") as f:
            f.write(target_slot + "\n")


def migrate(src, dst, target_slot, base, fresh=True):
    """System state from src (the current root) to dst (the new one, mounted). fresh: dst was just written from the
    downloaded image (an update), so its accounts are the image's, not a system's."""
    stale = f"{src}{mu.STALE_ACCOUNTS}"
    if os.path.exists(stale):
        # This system's accounts are the older ones (its boot merge did not run). A rollback or keep goes to a system
        # that ran: its accounts first. A fresh image's are the factory's (the stick's osyr, an administrator with
        # uid 1000): never merged from; image_apply merged the other slot's before writing over it.
        if fresh:
            raise ImageError("this system's accounts are older than the other system's and were not merged first: "
                             "restart and try again")
        merge_accounts(dst, src, recent="destination")   # (this system, running, ran most recently)
        os.unlink(stale)
    clash = merge_accounts(src, dst, recent="source")
    try:
        os.unlink(f"{dst}{mu.STALE_ACCOUNTS}")   # the new system gets this system's accounts just now
    except OSError:
        pass
    if clash:
        print("These people's subordinate id ranges overlap another person's on the new system and were not "
              "carried (rootless containers of theirs may need a reset): " + ", ".join(sorted(clash)), flush=True)
    # update code's git clone (a few MB): the other slot needs it to compare
    # /etc/osyr when going back, and to avoid downloading it all again
    if os.path.isdir(f"{code.SRC}/.git"):
        os.makedirs(f"{dst}/var/lib/osyr", exist_ok=True)
        copy_path(code.SRC, f"{dst}/var/lib/osyr/src")
    for rel in COPY_FILES:
        if os.path.lexists(f"{src}/{rel}"):
            os.makedirs(os.path.dirname(f"{dst}/{rel}"), exist_ok=True)
            copy_path(f"{src}/{rel}", f"{dst}/{rel}")
    for d, prefix in COPY_GLOBS:
        if os.path.isdir(f"{src}/{d}"):
            os.makedirs(f"{dst}/{d}", exist_ok=True)
            for f in os.listdir(f"{src}/{d}"):
                if f.startswith(prefix):
                    copy_path(f"{src}/{d}/{f}", f"{dst}/{d}/{f}")
    # Bound from the encrypted /home (osyr/privstate.py): the new system binds the same store, and a copy on its clear
    # root is just what that avoids. Not bound now (a start where /home did not open), or a system that does not bind
    # them (an older one, when going back): copied as before (the new one moves them into the store at its start).
    encrypted = privstate.encrypted(src)
    private = encrypted and privstate.has_unit(dst)
    mounts = privstate.read_mounts() if encrypted else {}   # (the running system's: src is always "/" but in tests)
    for rel in COPY_DIRS:
        if private and privstate.bound(rel, mounts):
            continue
        if os.path.isdir(f"{src}/{rel}"):
            os.makedirs(os.path.dirname(f"{dst}/{rel}"), exist_ok=True)
            copy_path(f"{src}/{rel}", f"{dst}/{rel}")
    if not (private and privstate.bound(warmup.SLOTS_DIR, mounts)):
        carry_llama_slot(src, dst)
    private_other_slot(src, dst, target_slot, encrypted, private, mounts)
    kept = merge_osyr_conf(src, dst, base)
    # The release applied last stays the floor in the new system: an older signed one is not
    # offered again there. And a test system stays a test system
    carry = ["var/lib/osyr/release"] + (["etc/osyr/testing"] if code.testing() else [])
    for rel in carry:
        if os.path.isfile(f"{src}/{rel}") and not os.path.islink(f"{src}/{rel}"):
            os.makedirs(os.path.dirname(f"{dst}/{rel}"), exist_ok=True)
            shutil.copy2(f"{src}/{rel}", f"{dst}/{rel}")
    for rel in ONLY_IF_MISSING_DIRS:
        if os.path.isdir(f"{src}/{rel}"):
            for f in os.listdir(f"{src}/{rel}"):
                s, d = f"{src}/{rel}/{f}", f"{dst}/{rel}/{f}"
                if os.path.isfile(s) and not os.path.lexists(d):
                    os.makedirs(os.path.dirname(d), exist_ok=True)
                    copy_path(s, d)
    # fstab: the new version's + this installation's /home mount (with nosuid,nodev added: home_line)
    home = [home_line(l) for l in open(f"{src}/etc/fstab") if l.split()[1:2] == ["/home"]]
    with open(f"{dst}/etc/fstab") as f:
        lines = [l for l in f if l.split()[1:2] != ["/home"]]
    with open(f"{dst}/etc/fstab", "w") as f:
        f.writelines(lines + home)
    info = f"{dst}/{slots.INSTALL_INFO.lstrip('/')}"
    if os.path.exists(info):
        rows = [l for l in open(info) if not l.startswith("SLOT=")]
        with open(info, "w") as f:
            f.writelines(rows + [f"SLOT={target_slot}\n"])
    # the journal and update code's backups belong to the other root. When going back
    # to a slot (fresh=False) its backups and code-commit are still its own: deleting
    # them would make 'update code' take its already updated code as conflicts.
    if fresh:
        shutil.rmtree(f"{dst}/var/lib/osyr/updates", ignore_errors=True)
    for f in (("code-commit", "update-notified") if fresh else ("update-notified",)):
        try:
            os.unlink(f"{dst}/var/lib/osyr/{f}")
        except FileNotFoundError:
            pass
    return kept


def sync_code(dst):
    """Brings the new root up to the latest signed code (if newer than its image):
    done by 'update code apply' with the root and the state pointing to dst."""
    env = dict(os.environ, OSYR_UPDATE_ROOT=dst, OSYR_UPDATE_STATE=f"{dst}/var/lib/osyr",
               OSYR_UPDATE_SRC=code.SRC, OSYR_UPDATE_RELEASE_ONLY="1")
    osyr = [sys.executable, "-I", "-B", "-c", "import sys; sys.path.insert(0, '/usr/lib/osyr'); "
            "from osyr import procname; procname.own('osyr'); from osyr.cli import main; sys.exit(main())"]
    p = subprocess.run(osyr + ["update", "code", "apply", "--json"], env=env, capture_output=True,
                       text=True, stdin=subprocess.DEVNULL, timeout=600)
    try:
        res = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise ImageError(f"code update of the new system failed: {(p.stderr or p.stdout)[-300:]}")
    if res.get("code") == "CONFIRM_REQUIRED":
        p = subprocess.run(osyr + ["update", "code", "apply", "--json", "--confirm", res["confirm"]],
                           env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=600)
        res = json.loads(p.stdout.strip().splitlines()[-1])
    if not res.get("ok"):
        raise ImageError(f"code update of the new system failed: {res.get('code')} {res.get('data')}")
    # the backups update code keeps are from this operation, useless in the new root
    shutil.rmtree(f"{dst}/var/lib/osyr/updates", ignore_errors=True)
    return (res.get("data") or {}).get("to")


def enable_units(dst):
    """A/B services enabled in the new root (update code does not create links)."""
    for unit, target in (("osyr-boot-ok.service", "multi-user.target"),
                         ("osyr-boot-rearm.service", "multi-user.target"),
                         ("osyr-accounts-merge.service", "multi-user.target")):
        if os.path.exists(f"{dst}/etc/systemd/system/{unit}"):
            wants = f"{dst}/etc/systemd/system/{target}.wants"
            os.makedirs(wants, exist_ok=True)
            link = f"{wants}/{unit}"
            if not os.path.lexists(link):
                os.symlink(f"/etc/systemd/system/{unit}", link)


class Mounts:
    def __init__(self):
        self.done = []

    def mount(self, dev, where, *opts):
        os.makedirs(where, exist_ok=True)
        run(["mount", *opts, dev, where])
        self.done.append(where)
        return where

    def close(self):
        for where in reversed(self.done):
            subprocess.run(["umount", where], capture_output=True)
        self.done = []


def esp_dir(sig, mounts):
    """The mounted ESP (this disk's)."""
    return mounts.mount(slots.part(sig, 1), f"{WORK}/esp")


def set_boot(sig, esp, slot, try_=""):
    """grub.cfg (with the previous version's entry) and grubenv."""
    ua = slots.blkid(slots.part(sig, 2), "UUID")
    ub = slots.blkid(slots.part(sig, 3), "UUID")
    cfg = f"{esp}/osyr/grub/grub.cfg"
    with open(cfg + ".osyr-tmp", "w") as f:
        f.write(slots.grub_cfg(int(sig, 16), ua, ub))
    os.replace(cfg + ".osyr-tmp", cfg)
    slots.write_grubenv(f"{esp}/osyr/grub/grubenv", slot, try_)
    run(["sync"])


# --- people's homes: what a system must have to open them (docs/MULTIUSER-PLAN.md 2.3.5) ---------------------

HOMEKEY_FLOOR = (0, 60)   # the first version that has osyr-homekey, the PAM module and the kernel's fscrypt options
KERNEL_OPTIONS = ("CONFIG_FS_ENCRYPTION=y", "CONFIG_FS_ENCRYPTION_ALGS=y")
KERNEL_CONFIGS = ("boot/config", "usr/share/osyr/kernel.config")   # a copy of the kernel's options, when the image has one


def has_keyfiles(homekeys=None):
    """True when this machine has people's home key files (encrypted homes): from then on a system that cannot open
    them is no way to go (a person would not get in)."""
    try:
        return any(not n.startswith(".") for n in os.listdir(homekeys or mu.HOMEKEYS))
    except OSError:
        return False


def version_tuple(v):
    """(major, minor) of "0.60.0", "v0.60.0" (the manifests' form: publish.sh writes the tag) or "v99.0.0-test";
    (0, 0) when it is not a version."""
    m = re.match(r"v?(\d+)\.(\d+)(?:\.\d+)?(?:-[0-9A-Za-z.-]+)?$", str(v).strip())
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def homekey_gap(version, root=None):
    """Why a system (its version, and its root when mounted) cannot open encrypted homes, or None. Below 0.60, or without
    osyr-homekey, the PAM module or, when the image carries a copy of the kernel's options, the fscrypt ones."""
    if version_tuple(version) < HOMEKEY_FLOOR:
        return f"OSYR {version} cannot open the people's encrypted homes (0.60 is the first that can)"
    if root is not None:
        for need, what in ((mu.HELPER, "the home key tool (osyr-homekey)"), (mu.PAM_MODULE, "the login module for homes")):
            if not os.path.exists(f"{root}{need}"):
                return f"that system has no {what}"
        for rel in KERNEL_CONFIGS:
            try:
                have = open(f"{root}/{rel}").read().split()
            except OSError:
                continue
            miss = [o for o in KERNEL_OPTIONS if o not in have]
            if miss:
                return "that system's kernel lacks " + ", ".join(miss)
            break
    return None


# A slot whose accounts are older than the other's carries this mark (written by `osyr people`, M1): the next boot of
# that slot merges the accounts of the other one first (image_accounts, osyr-accounts-merge.service).

def mark_stale(root, other_slot):
    """Tells the system at `root` that the slot `other_slot` has newer accounts (passwd, shadow, group, subids)."""
    path = f"{root}{mu.STALE_ACCOUNTS}"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".osyr-tmp", "w") as f:
        f.write(other_slot + "\n")
    os.replace(path + ".osyr-tmp", path)


def image_accounts(args, root="/", holding=False):
    """(at boot, before the login: osyr-accounts-merge.service; and apply, keep, rollback before they write the other
    slot) Brings this system's accounts up to the other slot's. When this system carries the stale-accounts mark, or
    changes made on the other system were written down (ACCOUNTS_PENDING) and never carried to this one (a power cut
    or a killed command between the change and its carry), the other slot's accounts are merged into this one and the
    people removed there are taken out here. Changes written down HERE and never carried go to the other slot now (its
    stale mark, a removed person dropped) unless `holding`: apply, keep and rollback hold that slot (SLOT_LOCK) and
    leave them to accounts_later. Nothing marked or written down: nothing done."""
    path = f"{root}{mu.STALE_ACCOUNTS}"
    if not os.path.exists(path) and not pending_waiting():
        return Result(True, "OK", text="accounts are not stale")
    r = need_root("accounts")
    if r:
        return r
    try:
        sig, cur, other = state()
    except slots.SlotError as e:
        return fail("UPDATE_IMAGE_FAILED", text=f"Could not merge the other system's accounts: {e}")
    if holding:
        # (apply, keep, rollback: this system is running, so it ran most recently)
        return _accounts_from_other(root, path, sig, cur, other, take=True, carry=False, recent="destination")
    with other_slot_free() as free:
        # (not free: update image holds the slot; the mark alone is merged, the changes written down wait for it)
        # (at a start, before any login: the other system is the one that ran last)
        return _accounts_from_other(root, path, sig, cur, other, take=free, carry=free, recent="source")


def _accounts_from_other(root, path, sig, cur, other, take, carry, recent="source"):
    mounts = Mounts()
    carried = False
    try:
        entries = pending_take() if take else []
        theirs = [(n, u) for s, n, u in entries if s == other]
        mine = [(s, n, u) for s, n, u in entries if s != other]
        stale = os.path.exists(path) or bool(theirs)
        if stale:
            old = mounts.mount(slots.part(sig, slots.PART[other]), f"{WORK}/accounts", "-o", "ro")
            # the people removed on either side stay removed: a merge only adds, and would bring back a person removed
            # here whose removal never reached the other slot (dropped after the merge, which knows they go: the
            # last-administrator fallback never counts one of them)
            drops = [(n, u) for n, u in theirs + [(n, u) for _s, n, u in mine] if n]
            # (the other slot marked too: it lacks changes of this one, so neither side is the newer one)
            merge_accounts(old, root, both_stale=os.path.exists(f"{old}{mu.STALE_ACCOUNTS}"), dropping=drops,
                           recent=recent)
            mounts.close()
            for name, uid in drops:
                drop_account(root, name, uid)
            with contextlib.suppress(FileNotFoundError):
                os.unlink(path)
        if carry and mine:
            where = mounts.mount(slots.part(sig, slots.PART[other]), f"{WORK}/accounts-mark")
            for _s, name, uid in mine:
                if name:
                    drop_account(where, name, uid)
            mark_stale(where, cur)
            mounts.close()
            mine, carried = [], True
        if take:
            pending_done(mine)
    except (slots.SlotError, ImageError, OSError, subprocess.SubprocessError) as e:
        return fail("UPDATE_IMAGE_FAILED", text=f"Could not merge the other system's accounts: {e}")
    finally:
        mounts.close()
    if not stale:
        return Result(True, "OK", {"carried": carried},
                      text=f"This system's account changes were carried to system {other.upper()}." if carried else
                      "accounts are not stale")
    return Result(True, "OK", {"from": other}, text=f"The accounts of system {other.upper()} were merged into this one.")


def token_for(m, target):
    return hashlib.sha256(f"{m['COMMIT']}:{target}".encode()).hexdigest()[:8]


def image_apply(args):
    r = need_root("apply")
    if r:
        return r
    res = image_check(args)
    if res.code != "UPDATE_AVAILABLE":
        return res
    try:
        sig, cur, target = state()
        m = checked.pop("manifest")  # the manifest image_check() judged, not a second download
    except (slots.SlotError, ImageError, OSError, KeyError) as e:
        return fail("UPDATE_IMAGE_CHECK_FAILED", text=f"Could not check the new version: {e}")
    gap = homekey_gap(m["VERSION"]) if has_keyfiles() else None
    if gap:
        return fail("UPDATE_IMAGE_NO_HOMES", "Nothing was changed.", {"version": m["VERSION"]},
                    text=f"This version is not installed: {gap}. People's homes are encrypted on this computer.")
    t = read_trial()
    if t and t.get("slot") == cur:
        # (before the question: the trial record, and grubenv only when that record names this system) a record of a
        # trial this system already kept (grubenv settled on it, nothing armed: the power went, or the clear failed,
        # after confirm or keep wrote grubenv) is not a trial: it would refuse every update for good
        mounts = Mounts()
        try:
            with locked():
                t = settled_trial(slots.read_grubenv(f"{esp_dir(sig, mounts)}/osyr/grub/grubenv"), read_trial(), cur,
                                  "update image apply")
        except (ImageError, slots.SlotError, OSError, subprocess.SubprocessError):
            pass   # (grubenv not read: the record alone decides, as before; the check holding the slot reads it again)
        finally:
            mounts.close()
    refused = boot_pending(None, t, cur)
    if refused:
        return refused
    token = token_for(m, target)
    msg = [res.text,
           "It is downloaded to /home, written next to the current system and started on the next restart.",
           "Your files, password, wifi and settings stay. If the new version does not start, the computer",
           "goes back to this one by itself."]
    if args.confirm != token:
        if not args.json and sys.stdin.isatty() and args.confirm is None:
            print("\n".join(msg))
            if not yesno.yes(yesno.typed("Update now? [y/N] ")):
                return Result(True, "UPDATE_CANCELLED", text="Nothing changed.")
        else:
            return Result(False, "CONFIRM_REQUIRED", res.data, f"Run: sudo osyr update image apply --confirm {token}",
                          confirm=token, text="\n".join(msg))
    # The other slot is this command's until it is done (keep and rollback refuse meanwhile; a second apply waits): a
    # password changed meanwhile leaves its stale mark (and a person removed meanwhile, their account there) to
    # accounts_later, after the lock is let go
    try:
        with slot_locked():
            return _apply_to_slot(args, m, sig, cur, target)
    finally:
        accounts_later()


def boot_pending(env, t, cur):
    """Why apply must not start now, as a failed Result, or None. apply never changes what the person or the system
    set up for the next start, and never writes the slot grubenv will start next:
    - this system is a new version on trial that confirm has not kept yet (grubenv already names the previous one,
      the trial record names this one; it is kept once someone logs in and the desktop starts) or was not kept:
      UPDATE_IMAGE_TRIAL, to be tried again later;
    - a keep (try=) or a rollback (slot=) was made and the computer not restarted since: UPDATE_IMAGE_RESTART_FIRST.
    `env` None (not read: the early check before the question) looks at the trial record only; an empty grubenv
    (none on that disk) is no reason to refuse (apply writes it)."""
    if t and t.get("slot") == cur and (env is None or env.get("slot") != cur):
        if t.get("state") == "unkept":
            return fail("UPDATE_IMAGE_TRIAL", "Restart first, or keep this version: sudo osyr update image keep",
                        {"slot": cur, "state": "unkept"},
                        text="This version was not kept at this start: the next restart goes back to the previous one. "
                             "Restart first (or keep this one with /update keep), then update. Nothing was changed.")
        return fail("UPDATE_IMAGE_TRIAL", "Log in at the screen and try again in a few minutes, or keep this version "
                                          "now: sudo osyr update image keep (go back: sudo osyr update image rollback)",
                    {"slot": cur, "state": t.get("state")},
                    text="The update installed last is still being checked: it is kept once someone logs in at the "
                         "screen and the desktop starts. Try again in a few minutes after that; where nobody logs in "
                         "at the screen, keep it now with sudo osyr update image keep (/update keep), or go back with "
                         "sudo osyr update image rollback. Nothing was changed.")
    if env and (env.get("slot") != cur or env.get("try")):
        going = "go back to the previous version" if env.get("slot") != cur else "start the new version, on trial"
        return fail("UPDATE_IMAGE_RESTART_FIRST", "Restart the computer, then update.",
                    {"slot": env.get("slot"), "try": env.get("try") or ""},
                    text=f"The computer is set to {going} at the next restart. Restart first to finish that, then "
                         f"update. Nothing was changed.")
    return None


def _apply_to_slot(args, m, sig, cur, target):
    """image_apply once confirmed, holding SLOT_LOCK."""
    dev = slots.part(sig, slots.PART[target])
    if run(["findmnt", "-n", "-S", dev], check=False).stdout.strip():
        return fail("UPDATE_IMAGE_BUSY", text=f"{dev} is mounted: restart and try again.")
    # What the next start will be, read holding the slot (keep and rollback cannot arm it meanwhile; confirm only
    # ever makes this system the one that starts): a trial not kept yet, or a keep or rollback not restarted, wait
    mounts = Mounts()
    try:
        with locked():
            env = slots.read_grubenv(f"{esp_dir(sig, mounts)}/osyr/grub/grubenv")
            refused = boot_pending(env, read_trial(), cur)
    except (ImageError, slots.SlotError, OSError, subprocess.SubprocessError) as e:
        return fail("UPDATE_IMAGE_FAILED", "Nothing was changed.", {"error": str(e)},
                    text=f"Could not read how the computer starts: {e}")
    finally:
        mounts.close()
    if refused:
        return refused
    # This system marked stale (a person added, removed or a password changed on the other one, whose merge at
    # boot did not run): the other slot's accounts come first, while that slot is still the old system. Writing
    # over it would lose them.
    merged = image_accounts(args, holding=True)
    if not merged.ok:
        return fail("UPDATE_IMAGE_FAILED", "Nothing was changed.",
                    text=f"{merged.text} The update was not started, so that nobody's account is lost.")
    with locked():
        # whatever trial was in that slot is gone from here on: 'keep' must never arm a half-written slot
        err = clear_trial()
    if err:
        return fail("UPDATE_IMAGE_FAILED", "Nothing was changed.", {"error": err}, text=f"Could not start: {err}.")
    mounts = Mounts()
    idle = IDLE
    try:
        os.makedirs(os.path.dirname(idle), exist_ok=True)
        open(idle, "w").close()
        path = None
        got = None
        dl_bytes = 0
        if has_files(m):
            # File by file: only what changed is downloaded. Whatever goes wrong, the
            # whole image is written over the slot, as when the version has no list.
            try:
                print(f"Building the new system on {dev} from this one (several minutes)...", flush=True)
                got = files_update(m, dev, target, mounts)
                print(f"  {got['copied']} files from this system, {got['fetched']} downloaded "
                      f"({got['bytes'] / 1e6:.1f} MB)", flush=True)
                d = dict(m, KIND="files")
            except (ImageError, OSError, subprocess.SubprocessError, ValueError) as e:
                mounts.close()
                shutil.rmtree(OBJECTS_DIR, ignore_errors=True)
                if run(["findmnt", "-n", "-S", dev], check=False).stdout.strip():
                    raise ImageError(f"{dev} is still mounted after a failed attempt ({e}): restart and try again")
                print(f"Updating file by file was not possible ({e}): downloading the whole system.",
                      flush=True)
                code.log_event("update image apply", "fallback", code="FILES_UPDATE_FAILED",
                               error=f"{type(e).__name__}: {e}", version=m.get("VERSION"))
                d = None
                got = None
        else:
            d = None
        if d is None:
            d = plan(m)
            path = download(d)
            try:
                dl_bytes = os.path.getsize(path)
            except OSError:
                pass
            print(f"Writing the new system to {dev} (several minutes)...", flush=True)
            write_root(path, d, dev)
            run(["e2fsck", "-fy", dev], check=False)  # 0 or 1: clean or fixed
            # its own UUID: the USB has the same one and GRUB could boot the other
            run(["tune2fs", "-U", "random", "-L", f"osyr-{target}", dev])
            if shutil.which("resize2fs"):
                run(["resize2fs", dev], check=False)
        new = mounts.mount(dev, f"{WORK}/new")
        gap = homekey_gap(m["VERSION"], new) if has_keyfiles() else None
        if gap:
            raise ImageError(f"{gap}; people's homes are encrypted on this computer, so it is not started")
        if d["KIND"] == "update":
            copy_models(d, new)
        print("Moving your settings to the new system...", flush=True)
        kept = migrate("/", new, target, code.installed_commit())
        print("Bringing the new system up to the latest OSYR code...", flush=True)
        synced = sync_code(new)
        enable_units(new)
        new_commit = code.read_kv(f"{new}/etc/osyr/build-info").get("COMMIT") or None
        version = (new_commit or "")[:10]
        mounts.close()
        esp = esp_dir(sig, mounts)
        with locked():
            set_boot(sig, esp, cur, target)
            # its start must reach confirm; if it never does (no kernel, a panic), the previous one says so
            write_trial({"slot": target, "image": new_commit, "state": "pending"})
        mounts.close()
        if path:
            os.unlink(path)
    except (ImageError, slots.SlotError, OSError, subprocess.SubprocessError, ValueError, RuntimeError) as e:
        mounts.close()
        return fail("UPDATE_IMAGE_FAILED", "Run the update again; this system was not changed.",
                    {"error": str(e)}, text=f"The update FAILED: {e}")
    finally:
        try:
            os.unlink(idle)
        except OSError:
            pass
    mark_reboot()
    lines = [f"OSYR {m['VERSION']} is ready (system {target.upper()}, image {version}"
             + (f", code {synced[:10]}" if synced else "") + ").",
             "Restart the computer to start it. The current version stays as the previous one."]
    if kept:
        lines.append("Your changed settings were kept: " + ", ".join(kept))
    if replaced:
        lines.append("These are the new version's, not your changed copy (who signs the versions and where "
                     "they come from are never carried over): " + ", ".join(replaced))
    # what the update log says about how it went: files = file by file (copied: reused from this system,
    # fetched: downloaded), image = the whole osyr.img.xz (bytes: its size)
    how = {"kind": "files", "copied": got["copied"], "fetched": got["fetched"], "bytes": got["bytes"]} if got else \
        {"kind": "image", "bytes": dl_bytes}
    return Result(True, "OK", {"version": m["VERSION"], "slot": target, "previous": cur, "kept": kept, **how},
                  "Restart the computer to finish.", text="\n".join(lines))


# --- boot: confirm, fall back, roll back -----------------------------------------------

HEALTH_WAIT = 300  # seconds after the person logs in: the first start after writing the root is slow
STABLE = 45  # seconds the desktop and the model must keep working (a sway that dies at once is not a desktop)
SESSIONS = "/run/systemd/sessions"  # logind's record of each login session
# The trial of a new version, from apply until it is kept, and afterwards if it was not. In /home, the one
# place both slots share (as the update log): the previous version, once back, can say what happened.
#   pending  apply or keep armed it (try=); its start has not run confirm yet
#   waiting  its start is waiting for the login and the desktop
#   unkept   not kept, with the reason (problem); back=True once the previous version logged it
# Each trial has its own id: whoever changes the start-up settings (apply, keep, rollback) replaces or
# deletes the record under LOCK, and confirm writes only while the record is still its own.
TRIAL = os.environ.get("OSYR_IMAGE_TRIAL", "/home/.osyr-image-trial")
LOCK = "/run/osyr-update.lock"
LATE = "the computer was restarted before the new version could be checked"
# An orderly shutdown or restart while the check runs, with nothing failed so far, is not a failure: the unit
# osyr-boot-rearm (ExecStop, ordered after osyr-boot-ok and osyr-llama so it stops first) arms try= again, and the
# new version is tried again at the next start. Each start counts (confirm adds 1 to "starts" in the record) and
# a re-arm is refused from MAX_STARTS on, so a trial costs at most that many starts. Nothing else re-arms: a hang,
# a crash or a power cut leaves try= empty (GRUB cleared it at the start) and the previous version starts.
MAX_STARTS = 3
FAIL_GRACE = 30   # seconds after the login a desktop may still be starting before "not answering" counts as failing
FAILING = "/run/osyr-image-failing"   # (tmpfs) written by confirm while the check sees the desktop or the model failing
SHUTDOWN_JOBS = ("shutdown.target", "reboot.target", "poweroff.target", "halt.target")
# (kexec and soft-reboot do not go through GRUB: try= would not be read, so they never re-arm)
NO_START = "the new version did not start"


@contextlib.contextmanager
def locked():
    """One at a time: confirm's decision, keep, rollback and apply's changes to the trial and to grubenv."""
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


# apply holds SLOT_LOCK the whole time it reads or writes the other slot (minutes: mkfs, the copy, migrate), and LOCK
# only for its short steps; keep and rollback hold SLOT_LOCK too while they read, merge into and arm that slot in
# grubenv (rollback lets go of it while its question waits, and checks again after), and refuse at once when apply
# has it, so neither can mount a slot being written nor point the start at it. A password changed meanwhile
# (people.accounts_carry) must not mount that slot either: half written, or being merged into. osyr people and osyr-homekey take both locks (other_slot_free) before they write there; when they
# cannot, the change waits in ACCOUNTS_PENDING and whoever held the locks carries it once done (accounts_later), so
# that slot still gets the stale mark (and loses a removed person). confirm takes LOCK only: it never mounts the
# other slot, and writes grubenv and the trial record only while the record is still its own.
SLOT_LOCK = "/run/osyr-update-slot.lock"
# On the /home volume, which both slots see (as TRIAL): a change written down survives a power cut, a killed command and
# the start of the other slot. Root's own folder, 0700 (_pending_dir).
def _test_path(var, default):
    """A test's own place for a file only root writes: honoured in a test (OSYR_TEST set) or when not running as root,
    never for root otherwise (an environment that reached a root command could move its notes)."""
    v = os.environ.get(var)
    return v if v and (os.environ.get("OSYR_TEST") or os.geteuid() != 0) else default


ACCOUNTS_PENDING = _test_path("OSYR_ACCOUNTS_PENDING", "/home/.osyr-accounts/pending")
PENDING_VOLUME = "/home"   # the volume both slots share: the notes are written only while it is mounted
PENDING_MAX = 1 << 20      # bytes a pending file may hold: a larger one is refused, kept as it is
SLOT_WAIT = 5   # seconds a password change waits for update image before it leaves the mark to it


@contextlib.contextmanager
def slot_locked():
    """(apply) Held while the other slot is read, written and merged into; waits for a keep or rollback to end."""
    fd = os.open(SLOT_LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


@contextlib.contextmanager
def slot_held():
    """(keep, rollback) SLOT_LOCK without waiting: yields True holding it, False when apply (or another keep or
    rollback) holds it. Taken before LOCK, as apply does, so the two never wait for each other in a circle."""
    fd = os.open(SLOT_LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        yield _try_lock(fd)
    finally:
        os.close(fd)


def slot_busy(action):
    return fail("UPDATE_IMAGE_BUSY", f"Wait until it has finished, then run: sudo osyr update image {action}",
                {"action": action},
                text="An update is being installed on the other system (or another keep or rollback is running): "
                     "nothing was changed. Try again when it has finished.")


@contextlib.contextmanager
def other_slot_free(wait=SLOT_WAIT, clock=time.monotonic, sleep=time.sleep):
    """Yields True holding LOCK and SLOT_LOCK (apply, keep and rollback cannot use the other slot until the block ends), or
    False when they were not free within `wait` seconds. Never blocks for good: both are tried without waiting, so
    it cannot deadlock with apply, keep or rollback (whatever order they take them in), nor with a caller of its own
    that holds one (the try fails and the change is left pending)."""
    fds = []
    end = clock() + wait
    try:
        got = True
        for path in (LOCK, SLOT_LOCK):
            fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            fds.append(fd)
            while not _try_lock(fd):
                if clock() >= end:
                    got = False
                    break
                sleep(0.2)
            if not got:
                break
        yield got
    finally:
        for fd in fds:
            os.close(fd)


def _try_lock(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False


def _pending_dir():
    """The folder of ACCOUNTS_PENDING, opened: root's own (whoever runs this), 0700, never through a link. Its fd.
    Never on /home's mount point while /home is not mounted (a note written there would be hidden under the mount,
    and lost to both slots): refused (OSError), and the caller logs it."""
    d = os.path.dirname(ACCOUNTS_PENDING)
    vol = PENDING_VOLUME
    if vol and os.path.commonpath([os.path.abspath(d), vol]) == vol and not os.path.ismount(vol):
        code.log_event("update image accounts", "pending-not-written", why=f"{vol} is not mounted")
        raise OSError(errno.ENODEV, f"{vol} is not mounted: account changes are not written down under it")
    os.makedirs(os.path.dirname(d), exist_ok=True)
    try:
        os.mkdir(d, 0o700)
    except FileExistsError:
        pass
    fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        st = os.fstat(fd)
        if st.st_uid != os.geteuid():
            raise OSError(errno.EPERM, f"{d} is not root's own folder")
        if stat.S_IMODE(st.st_mode) != 0o700:
            os.fchmod(fd, 0o700)
    except BaseException:
        os.close(fd)
        raise
    return fd


@contextlib.contextmanager
def _pending_held():
    """(the folder's fd) One writer of the pending files at a time: a change written down while they are taken is
    never lost between the read and the unlink."""
    fd = _pending_dir()
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)


def _pending_read(name, dfd):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dfd)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as f:
        data = f.read(PENDING_MAX + 1)
    if len(data) > PENDING_MAX:
        # (never a part of it: the lines past the cap would be lost once the file is taken and done)
        path = os.path.join(os.path.dirname(ACCOUNTS_PENDING), name)
        code.log_event("update image accounts", "pending-too-big", file=path, limit=PENDING_MAX)
        raise OSError(errno.EFBIG, f"{path} holds more than {PENDING_MAX} bytes: kept as it is, not read. OSYR never "
                                   f"writes that much (a few bytes a change): look at it, move it out of that folder "
                                   f"(sudo mv {path} /root/), then restart: each system merges the other's accounts "
                                   f"only from notes, so check the people on both (osyr people list) after it")
    return data


def _pending_append(name, dfd, data):
    fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=dfd)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)


def pending_add(slot, removed=None, uid=None):
    """Writes down an account change made on system `slot` for the other one, BEFORE the change is made (a removed
    person's name and uid, or "-" for the stale mark only; people.accounts_note). On /home, which both slots see,
    and synced: if the carry never happens (update image holds the slot, a power cut, the command killed), whoever
    takes the slot next, or the next start (osyr-accounts-merge), carries it."""
    with _pending_held() as dfd:
        _pending_append(os.path.basename(ACCOUNTS_PENDING), dfd, _pending_line(slot, removed, uid).encode())
        os.fsync(dfd)


def pending_withdraw(slot, removed, uid):
    """A removal written down ahead (pending_add) that did not happen (userdel failed): its line becomes "<slot> -",
    in the notes or the taken ones, so no carry drops a person who is still here. Already carried (another command
    took it meanwhile and dropped them on the other slot): a "<slot> -" note, so the other slot merges this one's
    accounts at its next start and gets the person back."""
    want = _pending_line(slot, removed, uid).encode()
    base = os.path.basename(ACCOUNTS_PENDING)
    with _pending_held() as dfd:
        for name in (base, base + ".taking"):
            data = _pending_read(name, dfd)
            if not data or want not in data.splitlines(keepends=True):
                continue
            rows = data.splitlines(keepends=True)
            i = len(rows) - 1 - rows[::-1].index(want)
            rows[i] = _pending_line(slot, None, None).encode()
            _pending_rewrite(name, dfd, b"".join(rows))
            os.fsync(dfd)
            return True
        _pending_append(base, dfd, _pending_line(slot, None, None).encode())
        os.fsync(dfd)
        return False


def _pending_rewrite(name, dfd, data):
    """A pending file replaced whole (a new file synced, then renamed over it): never half written."""
    tmp = name + ".tmp"
    with contextlib.suppress(FileNotFoundError):
        os.unlink(tmp, dir_fd=dfd)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=dfd)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.rename(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)


def _pending_line(slot, name, uid):
    """"<slot> -" (the stale mark only) or "<slot> <removed name> <uid or ->"."""
    return f"{slot} {name} {'-' if uid is None else int(uid)}\n" if name else f"{slot} -\n"


def _pending_parse(data):
    """The lines as written by _pending_line, and only those: slot a or b, then "-", or a person's name and a uid in
    the people's range (or "-"). Anything else (another slot, a name the system would not give, a uid outside the
    range or not plain digits, more fields) is left out and counted in the update log."""
    out, bad = [], 0
    for n, ln in enumerate((data or b"").decode("utf-8", "replace").splitlines(), 1):
        f = ln.split(" ")
        if not ln:
            continue
        before = bad
        if f[0] not in ("a", "b") or len(f) not in (2, 3):
            bad += 1
        elif len(f) == 2 and f[1] == "-":
            out.append((f[0], None, None))
        elif len(f) == 3 and mu.NAME_RE.match(f[1]) and f[2] == "-":
            out.append((f[0], f[1], None))
        elif len(f) == 3 and mu.NAME_RE.match(f[1]) and re.fullmatch(r"[0-9]{1,9}", f[2]) \
                and mu.FIRST_UID <= int(f[2]) <= mu.LAST_UID:
            out.append((f[0], f[1], int(f[2])))
        else:
            bad += 1
        if bad > before and bad <= 20:   # (which line, at warning level; never more than 40 plain characters of it)
            code.log_event("update image accounts", "warning", code="PENDING_LINE_IGNORED", line=n,
                           start=re.sub(r"[^A-Za-z0-9 ._-]", "?", ln[:40]))
    if bad:
        code.log_event("update image accounts", "pending-lines-ignored", lines=bad)
    return out


def pending_take():
    """(holding the other slot: other_slot_free, or apply's SLOT_LOCK) The changes written down, as a list of
    (slot, removed name or None, uid or None). They move to ACCOUNTS_PENDING.taking, which stays until the carry is
    done (pending_done): a carry cut short is taken again, with whatever was written down since."""
    base = os.path.basename(ACCOUNTS_PENDING)
    taking = base + ".taking"
    with _pending_held() as dfd:
        new = _pending_read(base, dfd)
        if new is not None:
            if _pending_read(taking, dfd) is None:
                os.rename(base, taking, src_dir_fd=dfd, dst_dir_fd=dfd)
            else:
                _pending_append(taking, dfd, new)
                os.unlink(base, dir_fd=dfd)
            os.fsync(dfd)
        return _pending_parse(_pending_read(taking, dfd))


def pending_done(rest=()):
    """The carry of what pending_take gave is done; `rest` (entries it did not carry) stays taken for the next one."""
    taking = os.path.basename(ACCOUNTS_PENDING) + ".taking"
    with _pending_held() as dfd:
        if rest:
            _pending_rewrite(taking, dfd, "".join(_pending_line(*e) for e in rest).encode())
        else:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(taking, dir_fd=dfd)
        os.fsync(dfd)


def pending_waiting():
    """True when account changes are written down and not carried yet."""
    return any(os.path.lexists(p) for p in (ACCOUNTS_PENDING, ACCOUNTS_PENDING + ".taking"))


def accounts_later():
    """(apply, keep and rollback, once they let go of the other slot) The account changes made while they held it."""
    if not pending_waiting():
        return
    try:
        from . import people
        people.accounts_carry()
    except Exception as e:  # noqa: BLE001  (the update itself went well: what is left is in the log)
        print(f"The accounts changed during the update could not be marked on the other system: {e}", flush=True)


def logged_in(sessions=None):
    """True when the person has logged in at tty1, where osyr-session starts the desktop (logind's record).
    A login on the serial console or over the network starts no desktop and does not count."""
    d = sessions or SESSIONS
    try:
        names = os.listdir(d)
    except OSError:
        return False
    for n in names:
        path = os.path.join(d, n)
        if n.endswith(".ref") or not os.path.isfile(path):
            continue
        kv = slots.read_kv(path)
        if kv.get("CLASS") == "user" and kv.get("UID", "0") != "0" and kv.get("STATE") != "closing" \
                and (kv.get("TTY") == "tty1" or kv.get("VTNR") == "1"):
            return True
    return False


def sway_answers():
    """sway is running AND answers on its socket, asked as its own user (a sway that is starting
    or dying does not answer)."""
    for sock in glob.glob("/run/user/*/sway-ipc.*.sock"):
        try:
            st = os.stat(sock)
            p = subprocess.run(["swaymsg", "-s", sock, "-t", "get_version"], capture_output=True, timeout=10,
                               user=st.st_uid, group=st.st_gid, extra_groups=[], stdin=subprocess.DEVNULL,
                               env={"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": os.path.dirname(sock)})
        except (OSError, subprocess.SubprocessError):
            continue
        if p.returncode == 0:
            return True
    return False


def model_ok(shown=None):
    """The model has not failed and is not restarting after a failure. shown: what systemctl show says. The agent's
    model is on demand (osyr-llama-wake): "inactive" because nothing needs it is fine, and so is a start limit
    that a burst of requests reached (Result=start-limit-hit: nobody crashed it; it starts again by itself when
    the limit window passes). A failed model that crashed (any other Result) or one waiting to restart is not."""
    if shown is None:
        shown = subprocess.run(["systemctl", "show", "-p", "ActiveState,SubState,NRestarts,Result", "osyr-llama.service"],
                               capture_output=True, text=True).stdout
    kv = dict(l.split("=", 1) for l in shown.splitlines() if "=" in l)
    if kv.get("ActiveState") == "failed" and kv.get("Result") == "start-limit-hit":
        return True
    return not (kv.get("ActiveState") == "failed" or kv.get("SubState") == "auto-restart"
                or kv.get("NRestarts", "0") not in ("", "0"))


def probe():
    """(the desktop answers, the model works)."""
    return sway_answers(), model_ok()


def healthy(wait, login=None, check=None, clock=time.monotonic, sleep=time.sleep, on_login=None, stable=None,
            on_check=None):
    """None if the trial version works: once the person has logged in at tty1, the desktop (sway) answering
    and the model working, both without a break for `stable` seconds, starting within `wait` seconds of the
    login. Otherwise, what fails. Reaching multi-user is not enough: with sway or mesa broken it is reached
    all the same, at a text console. The clock starts at the login, never before, and until then it waits
    however long it takes: an installed disk without encryption asks the password at tty1 (9 Dec 2026,
    v0.47: the person logged in at 362 s, the 5 minutes counted from the boot had run out, and a version
    that worked was not kept)."""
    login, check = login or logged_in, check or probe
    stable = STABLE if stable is None else stable
    since = good = None
    while True:
        if since is None:
            if not login():
                sleep(5)
                continue
            since = clock()
            if on_login:
                on_login()
        if not login():
            # logged out (a logout is not a failed desktop): wait for a login again, within the same limits
            since = good = None
            sleep(5)
            continue
        sway, llama = check()
        if on_check:
            on_check(sway and llama, clock() - since)
        if sway and llama:
            good = clock() if good is None else good
            if clock() - good >= stable:
                return None
        else:
            good = None
            if clock() - since >= wait:
                return "the desktop did not start" if not sway else "the AI model failed to start"
        sleep(5)


def read_trial():
    try:
        with open(TRIAL) as f:
            t = json.load(f)
    except (OSError, ValueError):
        return None
    return t if isinstance(t, dict) and t.get("slot") in ("a", "b") else None


def write_trial(rec):
    """Root only (/home is root's): replaced whole, never through a link. Returns the record written
    (with its id and time), or None if it could not be."""
    rec = dict(rec)
    rec.setdefault("t", int(time.time()))
    rec.setdefault("id", os.urandom(8).hex())
    tmp = TRIAL + ".tmp"
    try:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
        with os.fdopen(fd, "w") as f:
            json.dump(rec, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, TRIAL)
        dfd = os.open(os.path.dirname(TRIAL) or ".", os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        return None
    return rec


def clear_trial():
    """Removes the trial record. Returns None, or what went wrong (also in the update log): a record left behind
    can refuse later updates, so the caller says so."""
    try:
        os.unlink(TRIAL)
    except FileNotFoundError:
        pass
    except OSError as e:
        code.log_event("update image", "warning", code="UPDATE_IMAGE_TRIAL_NOT_CLEARED", error=f"{TRIAL}: {e}")
        return f"the trial record {TRIAL} could not be removed ({e.strerror or e})"
    return None


def settled_trial(env, t, cur, command):
    """(holding LOCK) The trial record `t` as it stands once a leftover is gone: a record of this system's trial
    while grubenv already starts this system and arms nothing (confirm or keep wrote grubenv, then the power went,
    or set_install_slot or the clear failed) is no trial; it is removed and the update log says so."""
    if t and t.get("slot") == cur and env.get("slot") == cur and not env.get("try"):
        err = clear_trial()
        code.log_event(command, "trial-record-cleared", slot=cur, state=t.get("state"), image=t.get("image"),
                       cleared=not err)
        return t if err else None
    return t


def still(rec):
    """The trial record is still this one (nobody changed the start-up settings meanwhile)."""
    t = read_trial()
    return bool(rec and t and t.get("id") == rec.get("id"))


FAILING_TEXT = "the desktop or the AI model was failing when the computer was stopped"


def late_text(t):
    """Why a trial that never reached its check is not kept: restarted before it (with how many starts it had)."""
    n = (t or {}).get("starts") or 1
    return LATE if n < 2 else f"the computer was restarted {n} times before the new version could be checked"


def trial_text(t, cur):
    """(title, text) in plain words for the person, when a new version was not kept; otherwise None."""
    if not t or t.get("state") != "unkept":
        return None
    how = "type /update keep in the OSYR chat (or in a terminal: sudo osyr update image keep)"
    if t["slot"] != cur:
        return ("The new OSYR version was not kept",
                f"At its first start {t.get('problem') or NO_START}, so the computer went back to the version "
                f"you had. Your files are fine. To try the new version again, {how}.")
    return ("This OSYR version will not be kept",
            f"At this start {t.get('problem')}. At the next restart the computer goes back to the "
            f"version you had. If this one works for you, {how}.")


def set_install_slot(slot):
    rows = [l for l in open(slots.INSTALL_INFO) if not l.startswith("SLOT=")]
    with open(slots.INSTALL_INFO, "w") as f:
        f.writelines(rows + [f"SLOT={slot}\n"])


def image_confirm(args):
    """osyr-boot-ok.service: if the trial slot started fine, it stays as the good one.
    GRUB clears try= as it boots the trial slot, so from then on grubenv already names the
    previous slot: the next boot is the previous one UNLESS this writes slot=<this one>. It can
    do so at any time during this boot (it only compares slot with the running one), so it
    waits for the person's login as long as it takes; only a restart before then goes back.
    On the previous slot, it turns a trial that never got here (pending: no kernel, a panic,
    emergency mode; waiting: restarted before the login) into 'unkept', for the notice."""
    r = need_root("confirm")
    if r:
        return r
    try:
        sig, cur, _ = state()
    except slots.SlotError as e:
        return Result(True, "UPDATE_IMAGE_NOT_INSTALLED", text=str(e))
    mounts = Mounts()
    img = None
    waited = {}
    try:
        path = f"{esp_dir(sig, mounts)}/osyr/grub/grubenv"
        env = slots.read_grubenv(path)
        if env.get("slot") == cur:
            mounts.close()
            with locked():
                t = settled_trial(env, read_trial(), cur, "update image confirm")
                if t and t["slot"] != cur and not env.get("try") and not t.get("back"):
                    # back on the previous version after a trial that was not kept: once in the log
                    problem = t.get("problem") or (late_text(t) if t.get("state") == "waiting" else NO_START)
                    write_trial(dict(t, state="unkept", problem=problem, back=True))
                    code.log_event("update image confirm", "fallback", slot=cur, unkept=t["slot"],
                                   image=t.get("image"), problem=problem)
            return Result(True, "OK", {"slot": cur}, text=f"System {cur.upper()} is the active one.")
        mounts.close()
        img = installed_image()
        with locked():
            old = read_trial()
            if old and old.get("slot") == cur and old.get("image") == img and old.get("state") == "unkept":
                # this trial already failed: never a new one (try= may have been left armed by a cut)
                mounts.close()
                _disarm(sig, mounts, cur)
                code.log_event("update image confirm", "unkept-start", slot=cur, image=img, problem=old.get("problem"))
                return Result(True, "OK", {"slot": cur, "unkept": True},
                              text=f"System {cur.upper()} was not kept ({old.get('problem')}): the next restart "
                                   f"starts the previous version.")
            same = old and old.get("slot") == cur and old.get("image") == img and old.get("state") in ("pending", "waiting")
            starts = ((old.get("starts") or 0) if same else 0) + 1   # (a start counted again by each restart of the trial)
            mine = write_trial({"slot": cur, "image": img, "state": "waiting", "starts": starts})
            if not mine:
                return fail("UPDATE_IMAGE_CONFIRM_FAILED",
                            text="The trial record could not be written: this start is not kept; the next restart "
                                 "starts the previous version.")
        with contextlib.suppress(OSError):
            os.unlink(FAILING)
        code.log_event("update image confirm", "trial", slot=cur, image=img, start=starts)
        t0 = time.monotonic()

        def on_login():
            waited["login"] = round(time.monotonic() - t0)
            code.log_event("update image confirm", "login", slot=cur, seconds=waited["login"])
        def on_check(good, since):
            # what the re-arm at shutdown must not forgive: a desktop or a model that is failing now. Looked at AFTER
            # the probe: a desktop that died because the computer is being stopped (the session ends in parallel)
            # finds the shutdown job already queued, and is not a failure.
            if good or since < FAIL_GRACE:
                with contextlib.suppress(OSError):
                    os.unlink(FAILING)
            elif not shutting_down() and not os.path.exists(FAILING):
                with contextlib.suppress(OSError), open(FAILING, "w") as f:
                    f.write(f"{time.time():.0f}\n")   # (when it first failed)
        bad = healthy(getattr(args, "wait", HEALTH_WAIT), on_login=on_login, on_check=on_check)
        with locked():
            if not still(mine):
                # while it waited the person chose (keep, rollback, another update): that stays
                code.log_event("update image confirm", "skip", slot=cur, problem=bad or "")
                return Result(True, "OK", {"slot": cur, "changed": True},
                              text="The start-up settings changed while waiting; they stay as they are.")
            if bad:
                rec = {"slot": cur, "image": img, "state": "unkept", "problem": bad}
                # try= first (a re-arm made while the check was ending must not start it again), then the record: a
                # cut between them leaves no armed try= with a record of a trial that failed
                derr = _disarm(sig, mounts, cur)
                if derr:
                    rec["disarm_failed"] = derr
                    code.log_event("update image confirm", "warning", code="UPDATE_IMAGE_DISARM_FAILED", error=derr)
                write_trial(rec)
                title, body = trial_text(rec, cur)
                try:  # an administrator on screen sees it now (the model failed, not the desktop); else the next one
                    from . import notify
                    notify.send_to_admin(title, body, urgency="critical", timeout_ms=0)
                except (OSError, subprocess.SubprocessError):
                    pass
                return fail("UPDATE_IMAGE_UNHEALTHY", "To keep it all the same: sudo osyr update image keep",
                            {"slot": cur, "problem": bad},
                            text=f"System {cur.upper()} is not kept: {bad}. The next restart starts the previous "
                                 f"version; to keep this one: sudo osyr update image keep")
            path = f"{esp_dir(sig, mounts)}/osyr/grub/grubenv"
            slots.write_grubenv(path, cur)
            mounts.close()
            set_install_slot(cur)
            err = clear_trial()
    except (slots.SlotError, ImageError, OSError) as e:
        return fail("UPDATE_IMAGE_CONFIRM_FAILED", text=str(e))
    finally:
        mounts.close()
        accounts_later()
    code.log_event("update image confirm", "ok", slot=cur, image=img, login_seconds=waited.get("login"))
    try:   # the person was told it was being checked: and now that it is kept
        from . import notify
        notify.send_to_admin(KEPT[0], KEPT[1], timeout_ms=15000)
    except (OSError, subprocess.SubprocessError):
        pass
    if err:   # (kept all the same; the next start removes the record)
        return Result(True, "OK", {"slot": cur, "trial_not_cleared": err},
                      text=f"System {cur.upper()} started fine: it stays. But {err}: the next start removes it.")
    return Result(True, "OK", {"slot": cur}, text=f"System {cur.upper()} started fine: it stays.")


def _disarm(sig, mounts, cur):
    """(holding LOCK) try= names this system (a re-arm): taken away; the previous version starts. None, or what failed."""
    try:
        path = f"{esp_dir(sig, mounts)}/osyr/grub/grubenv"
        env = slots.read_grubenv(path)
        if env.get("try") == cur and env.get("slot") in ("a", "b") and env["slot"] != cur:
            slots.write_grubenv(path, env["slot"])
        return None
    except (slots.SlotError, ImageError, OSError) as e:
        return str(e)
    finally:
        mounts.close()


def shutting_down(listing=None):
    """The system is being stopped (shutdown, restart, kexec): a job for one of those targets is queued."""
    if listing is None:
        try:
            listing = subprocess.run(["systemctl", "list-jobs", "--no-legend"], capture_output=True, text=True,
                                     timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return False
    return any(w in SHUTDOWN_JOBS for ln in listing.splitlines() for w in ln.split())


def image_rearm(args, jobs=None):
    """osyr-boot-rearm.service, when it stops at an orderly shutdown or restart: a new version on trial whose check
    was still running (record: this system, `waiting`, no problem, fewer than MAX_STARTS starts) and had not failed
    (no failing mark, the model not failed) is tried again at the next start (try= armed); an ordinary act of the
    person (powering off to move the laptop) is not a failed check. Under LOCK, as keep, rollback and apply: a record
    they replaced or removed, or grubenv already naming this system or armed, is left alone. grubenv first, then the
    record: a power cut between them still starts the trial (confirm counts the start itself)."""
    r = need_root("rearm")
    if r:
        return r
    try:
        sig, cur, _ = state()
    except slots.SlotError as e:
        return Result(True, "UPDATE_IMAGE_NOT_INSTALLED", text=str(e))
    mounts = Mounts()
    try:
        with locked():
            t = read_trial()
            why = None
            # waiting: its start reached confirm. pending and rearmed: this start was stopped before confirm wrote
            # anything; it counts as a start here, so the bound holds all the same
            live = t and t["slot"] == cur and not t.get("problem") and (
                t.get("state") == "waiting" or (t.get("state") == "pending" and t.get("rearmed")))
            starts = ((t.get("starts") or 0) + (t.get("state") == "pending")) if live else 0
            failing = None
            if not live:
                why = "no trial being checked"
            elif not shutting_down(jobs):
                why = "not a shutdown"
            elif os.path.exists(FAILING) or not model_ok():
                why = "the check was failing"
                failing = FAILING_TEXT
            elif starts >= MAX_STARTS:
                why = "too many starts"
                if t.get("state") == "pending":   # (that start never got to check anything: say it was stopped)
                    failing = late_text({"starts": starts})
            if why is None:
                path = f"{esp_dir(sig, mounts)}/osyr/grub/grubenv"
                env = slots.read_grubenv(path)
                if env.get("slot") not in ("a", "b") or env["slot"] == cur or env.get("try"):
                    why = "start-up settings changed"
                else:
                    slots.write_grubenv(path, env["slot"], cur)
                    write_trial(dict(t, state="pending", rearmed=True, starts=starts))
            if why and failing:   # (the reason shown after the fallback: what really happened)
                write_trial(dict(t, problem=failing))
            if why:
                code.log_event("update image rearm", "skip", slot=cur, why=why)
                return Result(True, "OK", {"slot": cur, "rearmed": False}, text=f"Not re-armed: {why}.")
            code.log_event("update image rearm", "rearmed", slot=cur, start=t.get("starts"))
            return Result(True, "OK", {"slot": cur, "rearmed": True},
                          text=f"System {cur.upper()} is tried again at the next start.")
    except (slots.SlotError, ImageError, OSError) as e:
        return fail("UPDATE_IMAGE_REARM_FAILED", text=str(e))
    finally:
        mounts.close()


def image_keep(args):
    """The person keeps the new version: the trial one running now (it stays at once), or the one that
    was not kept (it starts again on trial at the next restart, with this system's current state)."""
    r = need_root("keep")
    if r:
        return r
    try:
        sig, cur, other = state()
    except slots.SlotError as e:
        return fail("UPDATE_IMAGE_NOT_INSTALLED", text=str(e))
    try:
        with slot_held() as free:
            if not free:
                return slot_busy("keep")
            return _keep(args, sig, cur, other)
    finally:
        accounts_later()   # (the slot let go: a password changed meanwhile marks that slot now)


def _keep(args, sig, cur, other):
    """image_keep holding SLOT_LOCK (rollback comes here too, holding it)."""
    mounts = Mounts()
    try:
        with locked():
            t = read_trial()
            path = f"{esp_dir(sig, mounts)}/osyr/grub/grubenv"
            env = slots.read_grubenv(path)
            if env.get("slot") != cur:  # this is the trial version, not kept (yet)
                slots.write_grubenv(path, cur)
                mounts.close()
                set_install_slot(cur)
                err = clear_trial()
                code.log_event("update image keep", "ok", slot=cur, image=installed_image())
                return Result(True, "OK", {"slot": cur, **({"trial_not_cleared": err} if err else {})},
                              text=f"This version (system {cur.upper()}) stays: it is the one that starts from now on."
                                   + (f" But {err}: the next start removes it." if err else ""))
            if not t or t["slot"] != other or not t.get("image"):
                return Result(True, "UPDATE_IMAGE_NOTHING_TO_KEEP", {"slot": cur},
                              text="There is no new version waiting to be kept: this one is the one that starts.")
            mounts.close()
            merged = image_accounts(args, holding=True)   # (the other system's account changes first: never lost)
            if not merged.ok:
                return fail("UPDATE_IMAGE_FAILED", text=f"Could not keep it: {merged.text}")
            new = mounts.mount(slots.part(sig, slots.PART[other]), f"{WORK}/keep")
            info = code.read_kv(f"{new}/etc/osyr/build-info")
            if not os.path.exists(f"{new}/boot/bzImage") or info.get("COMMIT") != t["image"]:
                clear_trial()
                return fail("UPDATE_IMAGE_NO_NEW", "Install it again with /update in the OSYR chat.",
                            text="The new version is no longer on this computer.")
            print("Moving your settings to the new system...", flush=True)
            migrate("/", new, other, code.installed_commit(), fresh=False)
            mounts.close()
            set_boot(sig, esp_dir(sig, mounts), cur, other)
            write_trial({"slot": other, "image": t["image"], "state": "pending"})
    except (slots.SlotError, ImageError, OSError, subprocess.SubprocessError, RuntimeError) as e:
        return fail("UPDATE_IMAGE_FAILED", text=f"Could not keep it: {e}")
    finally:
        mounts.close()
    mark_reboot()
    code.log_event("update image keep", "retry", slot=other, image=t.get("image"))
    return Result(True, "OK", {"slot": other, "trial": True}, "Restart the computer to start it.",
                  text=f"The new version (system {other.upper()}) starts at the next restart. It stays once you "
                       f"log in and the desktop starts; if it does not, the computer comes back to this one.")


def image_notice(args, wait=60, sleep=time.sleep):
    """At the start of the desktop (sway config), as the person: if a new version was not kept, a notice
    that stays until it is closed, once for each time it happened. A trial of the other slot that is
    not yet 'unkept' may be one confirm has not looked at yet (it runs as the session starts): it
    waits up to a minute for that; after an apply not yet restarted, it stays pending and says nothing."""
    try:
        _, cur = slots.running()
    except slots.SlotError:
        return Result(True, "OK", text="Not installed on this disk.")
    t = read_trial()
    for _ in range(wait // 5):
        if not t or t["slot"] == cur or t.get("state") == "unkept":
            break
        sleep(5)
        t = read_trial()
    msg = trial_text(t, cur)
    if not msg and t and t["slot"] == cur and t.get("state") == "waiting":
        return _notice_checking(t)
    if not msg:
        return Result(True, "OK", text="Nothing to say.")
    key = f"{t.get('id')}:{t.get('t')}:{t['slot'] != cur}"
    seen = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"),
                        "osyr", "image-trial-seen")
    try:
        with open(seen) as f:
            if f.read().strip() == key:
                return Result(True, "OK", text="Already said.")
    except OSError:
        pass
    from . import notify
    try:
        sent = notify.send(msg[0], msg[1], urgency="critical", timeout_ms=0)
    except (OSError, subprocess.SubprocessError):
        sent = False
    if sent:
        try:
            os.makedirs(os.path.dirname(seen), exist_ok=True)
            with open(seen, "w") as f:
                f.write(key + "\n")
        except OSError:
            pass
    return Result(True, "UPDATE_IMAGE_NOT_KEPT", {"slot": t["slot"], "shown": sent}, text=f"{msg[0]}. {msg[1]}")


CHECKING = ("A new version is being checked",
            "It is kept once the check ends, usually within a few minutes. You can keep working.")
KEPT = ("The new version is kept", "The check ended well: this is the version that starts from now on.")


def _notice_checking(t):
    """(as the person, at the desktop start) This system is a new version on trial: said once for each start."""
    key = f"{t.get('id')}:checking:{t.get('starts')}"
    seen = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"),
                        "osyr", "image-trial-checking")
    try:
        with open(seen) as f:
            if f.read().strip() == key:
                return Result(True, "OK", text="Already said.")
    except OSError:
        pass
    from . import notify
    try:
        sent = notify.send(CHECKING[0], CHECKING[1], urgency="normal", timeout_ms=20000, replace="image-trial")
    except (OSError, subprocess.SubprocessError):
        sent = False
    if sent:
        try:
            os.makedirs(os.path.dirname(seen), exist_ok=True)
            with open(seen, "w") as f:
                f.write(key + "\n")
        except OSError:
            pass
    return Result(True, "UPDATE_IMAGE_CHECKING", {"shown": sent}, text=f"{CHECKING[0]}. {CHECKING[1]}")


def image_fallback(args):
    """emergency.service: a trial boot that does not get to work goes back to the good one."""
    try:
        sig, cur, _ = state()
        mounts = Mounts()
        try:
            env = slots.read_grubenv(f"{esp_dir(sig, mounts)}/osyr/grub/grubenv")
        finally:
            mounts.close()
    except (slots.SlotError, ImageError, OSError) as e:
        return Result(True, "OK", text=f"no fallback: {e}")
    if env.get("slot") in ("a", "b") and env["slot"] != cur:
        print(f"OSYR: the new version (system {cur.upper()}) did not start properly. "
              f"Going back to the previous one in 10 seconds...", flush=True)
        time.sleep(10)
        subprocess.run(["systemctl", "reboot"])
        return Result(True, "UPDATE_IMAGE_FALLBACK", {"slot": env["slot"]}, text="Restarting.")
    return Result(True, "OK", text="not a trial boot: emergency mode stays")


def image_rollback(args):
    """The other slot becomes the good one again (with the current password, wifi...)."""
    r = need_root("rollback")
    if r:
        return r
    try:
        sig, cur, prev = state()
    except slots.SlotError as e:
        return fail("UPDATE_IMAGE_NOT_INSTALLED", text=str(e))
    try:
        with slot_held() as free:
            if not free:
                return slot_busy("rollback")
            t = read_trial()
            if t and t["slot"] == prev:
                # the other slot is not an older version but the new one on trial (or not kept): making it the
                # good one here would skip its check. It goes the way of 'keep': on trial, checked at its start.
                code.log_event("update image rollback", "keep", slot=prev, image=t.get("image"))
                return _keep(args, sig, cur, prev)
            target = _rollback_target(sig, prev)
        if isinstance(target, Result):
            return target
        dev, info, token, question = target
        # The question waits with no lock held: an unanswered prompt must not block apply (or another keep or
        # rollback). What it was about is checked again once the slot is held (_rollback).
        if getattr(args, "confirm", None) != token:
            if sys.stdin.isatty() and not args.json and getattr(args, "confirm", None) is None:
                print(question)
                if not yesno.yes(yesno.typed("Your files and password stay. Continue? [y/N] ")):
                    return Result(True, "UPDATE_CANCELLED", text="Nothing changed.")
            else:
                return Result(False, "CONFIRM_REQUIRED", {"slot": prev, "image": info["COMMIT"]},
                              f"Run: sudo osyr update image rollback --confirm {token}",
                              confirm=token, text=question)
        with slot_held() as free:
            if not free:
                return slot_busy("rollback")
            return _rollback(args, sig, cur, prev, dev, info)
    finally:
        accounts_later()   # (the slot let go: a password changed meanwhile marks that slot now)


def _rollback_target(sig, prev):
    """(holding SLOT_LOCK) The previous system the question is about: (dev, build-info, token, question), or the
    Result that says why there is none."""
    mounts = Mounts()
    try:
        dev = slots.part(sig, slots.PART[prev])
        old = mounts.mount(dev, f"{WORK}/prev", "-o", "ro")
        info = code.read_kv(f"{old}/etc/osyr/build-info")
        if not os.path.exists(f"{old}/boot/bzImage") or not info.get("COMMIT"):
            return fail("UPDATE_IMAGE_NO_PREVIOUS", text="There is no previous version to go back to.")
        gap = homekey_gap(info.get("VERSION") or "0", old) if has_keyfiles() else None
        if gap:
            return fail("UPDATE_IMAGE_NO_HOMES", "Stay on this version.", {"slot": prev},
                        text=f"Going back is not possible: {gap}. People's homes are encrypted on this computer.")
        token = hashlib.sha256(f"rollback:{info['COMMIT']}:{prev}".encode()).hexdigest()[:8]
        question = f"Go back to the previous OSYR (system {prev.upper()}, image {info['COMMIT'][:10]})?"
        return dev, info, token, question
    except (slots.SlotError, ImageError, OSError, subprocess.SubprocessError, RuntimeError) as e:
        return fail("UPDATE_IMAGE_FAILED", text=f"Could not go back: {e}")
    finally:
        mounts.close()


def _rollback(args, sig, cur, prev, dev, info):
    """image_rollback once asked, holding SLOT_LOCK again: apply and keep cannot write the other slot or the trial
    meanwhile. Refused when what the question was about changed while it waited (an update written over the
    previous system, a new version put on trial there)."""
    mounts = Mounts()
    try:
        merged = image_accounts(args, holding=True)   # (the other system's account changes first: never lost)
        if not merged.ok:
            return fail("UPDATE_IMAGE_FAILED", text=f"Could not go back: {merged.text}")
        with locked():
            t = read_trial()   # (again, under LOCK: apply, keep or confirm may have written it while the question waited)
            if t and t["slot"] == prev:
                return fail("UPDATE_IMAGE_FAILED", "Run it again.",
                            text="Could not go back: the other system is on trial now (it changed while the question "
                                 "waited). Nothing was changed.")
            old = mounts.mount(dev, f"{WORK}/prev")
            if code.read_kv(f"{old}/etc/osyr/build-info").get("COMMIT") != info["COMMIT"]:
                return fail("UPDATE_IMAGE_FAILED", "Run it again.",
                            text="Could not go back: the previous system changed while the question waited. Nothing "
                                 "was changed.")
            migrate("/", old, prev, code.installed_commit(), fresh=False)
            mounts.close()
            set_boot(sig, esp_dir(sig, mounts), prev)
            err = clear_trial()  # going back was the person's choice: nothing to tell later (and confirm stops)
    except (slots.SlotError, ImageError, OSError, subprocess.SubprocessError, RuntimeError) as e:
        return fail("UPDATE_IMAGE_FAILED", text=f"Could not go back: {e}")
    finally:
        mounts.close()
    mark_reboot()
    return Result(True, "OK", {"slot": prev, **({"trial_not_cleared": err} if err else {})},
                  "Restart the computer to finish.",
                  text=f"The previous OSYR (system {prev.upper()}) starts on the next restart."
                       + (f" But {err}." if err else ""))


def image_status(args):
    try:
        sig, cur, other = state()
    except slots.SlotError as e:
        return Result(True, "UPDATE_IMAGE_NOT_INSTALLED", text=str(e))
    data = {"slot": cur, "image": installed_image()}
    text = f"Running system {cur.upper()}, image {str(data['image'])[:10]}."
    msg = trial_text(read_trial(), cur)
    if msg:
        data["not_kept"] = True
        text += f"\n{msg[0]}. {msg[1]}"
    return Result(True, "OK", data, text=text)


def register(s):
    i = s.add_parser("image", help="the whole system, without reinstalling (installed OSYR only)")
    a = i.add_subparsers(dest="image_action", required=True)
    a.add_parser("check", help="is there a newer OSYR version?").set_defaults(func=image_check)
    p = a.add_parser("apply", help="download it and start it on the next restart (asks first)")
    p.add_argument("--confirm", metavar="TOKEN")
    p.set_defaults(func=image_apply)
    p = a.add_parser("rollback", help="go back to the previous version (asks first)")
    p.add_argument("--confirm", metavar="TOKEN")
    p.set_defaults(func=image_rollback)
    a.add_parser("accounts", help="(at boot) merge the other system's accounts if this one is marked stale").set_defaults(
        func=image_accounts)
    a.add_parser("status", help="which system slot is running").set_defaults(func=image_status)
    a.add_parser("confirm", help="(at boot) keep the version that just started, once the desktop starts after "
                 "the login").set_defaults(func=image_confirm)
    a.add_parser("rearm", help="(at shutdown) try the new version again at the next start if its check had not "
                 "failed").set_defaults(func=image_rearm)
    a.add_parser("keep", help="keep the new version that was not kept at its first start").set_defaults(
        func=image_keep)
    a.add_parser("notice", help="(desktop start) say so if a new version was not kept").set_defaults(func=image_notice)
    a.add_parser("fallback", help="(emergency mode) go back if a new version failed").set_defaults(
        func=image_fallback)
