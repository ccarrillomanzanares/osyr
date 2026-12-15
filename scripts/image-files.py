#!/usr/bin/env python3
"""OSYR — file list and objects of an image, for the file-by-file 'osyr update image'.

Usage:
  scripts/image-files.py build ROOT OUT --commit COMMIT [--keep PREFIX]... [--have DIR]
      ROOT   the image's root filesystem, mounted read-only (run as root: every file
             must be readable and its owner the real one)
      OUT    receives osyr-COMMIT12.files.xz (the list) and objects/ab/SHA256.xz (one
             per different content, xz of the file)
      --have DIR   objects already published (releases/objects): those are not made again
      --keep P     models under P do get an object (models new in this version)
      The large models (usr/share/osyr/models, 1 MiB or more) get no object: a machine
      copies its own, and one that has other models takes the whole image.
  scripts/image-files.py publish OUT RELEASES --commit COMMIT
      copies the new objects and the list into RELEASES, then deletes the lists of
      versions before the previous one and the objects no remaining list names.

The list (docs/ARCHITECTURE.md, "File-by-file image update") has one line per entry
of the root, fields separated by tabs:
  type mode uid gid mtime size sha256 csize link xattrs path
  type    d directory, f file, l symlink, h hard link to an earlier f, c b p s
  csize   size of the object (empty: no object published for this content)
  link    symlink target, hard link's first path, or major:minor of a device
  xattrs  name=base64 pairs separated by commas
  path and link are percent-encoded; entries are sorted, a directory before its contents.
Its sha256 goes into the signed manifest (image-manifest.py --files): every byte and
every attribute a machine installs is covered by the release signature.
"""
import argparse
import base64
import hashlib
import lzma
import os
import shutil
import stat
import sys
from concurrent.futures import ProcessPoolExecutor
from urllib.parse import quote

HEADER = "# osyr-files 1"
BLOCK = 4 * 1024 * 1024
MODELS = "usr/share/osyr/models"
MIN_MODEL = 1024 * 1024  # the same rule as image-manifest.py (MIN_SIZE)
ROOT_OWNER = (0, 0)  # the root folder's owner and group: a machine's "/" becomes exactly what the list says


def check_root(st, owner=None):
    """The root folder must be root's and writable by root only. One owned by another uid (an
    overlay's upper folder, a copy made as a user) makes the new slot's "/" that uid's: systemd-tmpfiles
    then refuses every path under it ("unsafe path transition") and nothing in /run is made, the
    login screen's folder included (15 Dec 2026)."""
    owner = owner or ROOT_OWNER
    if (st.st_uid, st.st_gid) != tuple(owner) or stat.S_IMODE(st.st_mode) & 0o022:
        raise SystemExit(f"the root folder is {st.st_uid}:{st.st_gid} mode {stat.S_IMODE(st.st_mode):o}, "
                         f"not {owner[0]}:{owner[1]} and writable by its owner only: not the image's own root")


TYPES = {stat.S_IFDIR: "d", stat.S_IFREG: "f", stat.S_IFLNK: "l", stat.S_IFCHR: "c",
         stat.S_IFBLK: "b", stat.S_IFIFO: "p", stat.S_IFSOCK: "s"}


def list_name(commit):
    return f"osyr-{commit[:12]}.files.xz"


def object_path(digest):
    return f"{digest[:2]}/{digest}.xz"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(BLOCK), b""):
            h.update(b)
    return h.hexdigest()


def xattrs(path):
    out = []
    for name in sorted(os.listxattr(path, follow_symlinks=False)):
        value = os.getxattr(path, name, follow_symlinks=False)
        out.append(f"{quote(name, safe='.')}={base64.b64encode(value).decode()}")
    return ",".join(out)


def scan(root):
    """[(relative path, lstat)] of the whole root, sorted, a directory before its contents."""
    rows = [(".", os.lstat(root))]

    def walk(rel):
        with os.scandir(os.path.join(root, rel)) as it:
            for e in sorted(it, key=lambda e: os.fsencode(e.name)):
                path = e.name if rel == "." else f"{rel}/{e.name}"
                st = e.stat(follow_symlinks=False)
                rows.append((path, st))
                if stat.S_ISDIR(st.st_mode):
                    walk(path)
    walk(".")
    return rows


def has_no_object(path, size, keep):
    """Large models: copied from the running system, never downloaded one by one."""
    return (path.startswith(MODELS + "/") and size >= MIN_MODEL
            and not any(path.startswith(k.strip("/")) for k in keep))


def compress(args):
    """One object: the xz of src, written only if its content still has that sha256."""
    src, dst, digest = args
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    h, c = hashlib.sha256(), lzma.LZMACompressor(preset=6)
    tmp = f"{dst}.tmp{os.getpid()}"
    with open(src, "rb") as fi, open(tmp, "wb") as fo:
        for b in iter(lambda: fi.read(BLOCK), b""):
            h.update(b)
            fo.write(c.compress(b))
        fo.write(c.flush())
    if h.hexdigest() != digest:
        os.unlink(tmp)
        raise SystemExit(f"{src} changed while it was being read")
    os.replace(tmp, dst)
    return digest, os.path.getsize(dst)


def build(root, out, commit, keep=(), have=None, jobs=None, owner=None):
    """Writes the list and the objects missing from 'have'. Returns the numbers.
    owner: (uid, gid) the root folder must have, ROOT_OWNER if None (the native tests run as a user)."""
    rows = scan(root)
    check_root(rows[0][1], owner)
    objects = os.path.join(out, "objects")
    os.makedirs(objects, exist_ok=True)
    first = {}    # (dev, inode) -> path of the first name of a file with several
    digests = {}  # path -> sha256
    todo = {}     # sha256 -> source path (objects to make)
    csize = {}    # sha256 -> object size
    for path, st in rows:
        if not stat.S_ISREG(st.st_mode):
            continue
        key = (st.st_dev, st.st_ino)
        if st.st_nlink > 1 and key in first:
            continue
        first[key] = path
        d = digests[path] = sha256(os.path.join(root, path))
        if st.st_size == 0 or has_no_object(path, st.st_size, keep) or d in csize or d in todo:
            continue
        for base in filter(None, (have, objects)):
            p = os.path.join(base, object_path(d))
            if os.path.exists(p):
                csize[d] = os.path.getsize(p)
                break
        else:
            todo[d] = os.path.join(root, path)
    work = [(src, os.path.join(objects, object_path(d)), d) for d, src in sorted(todo.items())]
    if jobs == 1:
        done = map(compress, work)
    else:
        pool = ProcessPoolExecutor(jobs)
        done = pool.map(compress, work, chunksize=16)
    for d, n in done:
        csize[d] = n
    lines = [HEADER]
    seen = {}
    for path, st in rows:
        kind = TYPES.get(stat.S_IFMT(st.st_mode))
        if not kind:
            raise SystemExit(f"{path}: unknown file type")
        size, digest, cs, link = "", "", "", ""
        if kind == "f":
            key = (st.st_dev, st.st_ino)
            if key in seen:
                kind, link = "h", seen[key]
            else:
                seen[key] = path
                size, digest = st.st_size, digests[path]
                cs = csize.get(digest, "")
        elif kind == "l":
            link = os.readlink(os.path.join(root, path))
        elif kind in "cb":
            link = f"{os.major(st.st_rdev)}:{os.minor(st.st_rdev)}"
        attrs = "" if kind == "h" else xattrs(os.path.join(root, path))
        lines.append("\t".join(str(x) for x in (
            kind, f"{stat.S_IMODE(st.st_mode):o}", st.st_uid, st.st_gid, int(st.st_mtime), size, digest,
            cs, quote(link, safe="/", errors="surrogateescape"), attrs,
            quote(path, safe="/", errors="surrogateescape"))))
    name = os.path.join(out, list_name(commit))
    with open(name + ".tmp", "wb") as f:
        f.write(lzma.compress(("\n".join(lines) + "\n").encode(), preset=6))
    os.replace(name + ".tmp", name)
    return {"list": name, "entries": len(rows), "files": len(digests), "objects": len(csize),
            "new_objects": len(work), "objects_bytes": sum(csize.values()),
            "new_bytes": sum(csize[d] for d in todo), "list_bytes": os.path.getsize(name)}


def listed_objects(path):
    """sha256 of every object a published list names."""
    out = set()
    for line in lzma.open(path, "rt"):
        f = line.rstrip("\n").split("\t")
        if len(f) == 11 and f[0] == "f" and f[7]:
            out.add(f[6])
    return out


def publish(out, releases, commit):
    """New objects and the list into releases/; then prunes. Returns the numbers."""
    name = list_name(commit)
    src = os.path.join(out, name)
    need = listed_objects(src)
    dst_objects = os.path.join(releases, "objects")
    copied = 0
    for d in sorted(need):
        rel = object_path(d)
        dst = os.path.join(dst_objects, rel)
        if os.path.exists(dst):
            continue
        s = os.path.join(out, "objects", rel)
        if not os.path.exists(s):
            raise SystemExit(f"object {d} is neither in {out} nor published")
        os.makedirs(os.path.dirname(dst), mode=0o755, exist_ok=True)
        # another name and rename: a downloader never sees a half-written object
        shutil.copyfile(s, dst + ".new")
        os.chmod(dst + ".new", 0o644)
        os.replace(dst + ".new", dst)
        copied += 1
    shutil.copyfile(src, os.path.join(releases, "." + name + ".new"))
    os.chmod(os.path.join(releases, "." + name + ".new"), 0o644)
    os.replace(os.path.join(releases, "." + name + ".new"), os.path.join(releases, name))
    # Kept: the new list, the one the published manifest names (machines are reading it
    # until the new manifest replaces it) and the newest of the others (the previous version)
    keep = {name}
    try:
        for line in open(os.path.join(releases, "osyr.img.xz.manifest")):
            if line.startswith("FILES="):
                keep.add(line.split("=", 1)[1].strip())
    except OSError:
        pass
    lists = [f for f in os.listdir(releases) if f.startswith("osyr-") and f.endswith(".files.xz")]
    others = sorted((f for f in lists if f not in keep),
                    key=lambda f: os.path.getmtime(os.path.join(releases, f)))
    if len(keep & set(lists)) < 2 and others:
        keep.add(others.pop())
    for f in others:
        os.unlink(os.path.join(releases, f))
    used = set()
    for f in keep:
        if os.path.exists(os.path.join(releases, f)):
            used |= listed_objects(os.path.join(releases, f))
    removed = total = 0
    for sub in sorted(os.listdir(dst_objects)) if os.path.isdir(dst_objects) else []:
        d = os.path.join(dst_objects, sub)
        for f in os.listdir(d):
            if f.endswith(".xz") and f[:-3] in used:
                total += os.path.getsize(os.path.join(d, f))
            else:
                os.unlink(os.path.join(d, f))
                removed += 1
        if not os.listdir(d):
            os.rmdir(d)
    return {"copied": copied, "removed": removed, "lists": sorted(keep & set(lists) | {name}),
            "removed_lists": others, "objects": len(used), "objects_bytes": total}


def main():
    p = argparse.ArgumentParser()
    s = p.add_subparsers(dest="action", required=True)
    b = s.add_parser("build")
    b.add_argument("root")
    b.add_argument("out")
    b.add_argument("--commit", required=True)
    b.add_argument("--keep", action="append", default=[], metavar="PREFIX")
    b.add_argument("--have", metavar="DIR")
    b.add_argument("--jobs", type=int)
    u = s.add_parser("publish")
    u.add_argument("out")
    u.add_argument("releases")
    u.add_argument("--commit", required=True)
    a = p.parse_args()
    if a.action == "build":
        r = build(a.root, a.out, a.commit, a.keep, a.have, a.jobs)
        print(f"{r['list']}: {r['entries']} entries, {r['list_bytes']} bytes; {r['objects']} objects, "
              f"{r['objects_bytes']} bytes ({r['new_objects']} new, {r['new_bytes']} bytes)")
    else:
        r = publish(a.out, a.releases, a.commit)
        print(f"objects: {r['copied']} copied, {r['removed']} removed, {r['objects']} kept "
              f"({r['objects_bytes']} bytes); lists: {', '.join(r['lists'])}")


if __name__ == "__main__":
    sys.exit(main())
