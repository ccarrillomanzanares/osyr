#!/usr/bin/env python3
"""OSYR — finds (and with --fix replaces) old copies of a rebuilt package in the other packages' per-package folders.

With BR2_PER_PACKAGE_DIRECTORIES each package is built in build/output/per-package/<package>/{target,host}, which
starts as a copy of its dependencies' folders. Rebuilding a package (a changed option, <pkg>-dirclean) renews its own
folder only: every package that depends on it keeps the old files, and target-finalize copies all per-package targets
into the final one in alphabetical order, so the last dependent's old copy is what reaches the image. It happened
with sqlite (v0.51.0 and v0.52.0 without FTS5) and with systemd (v0.60.0 test image of 15 Dec 2026: systemd rebuilt
with ACL support, but the image got 59 packages' copies of the build without it: no uaccess, so no sound card,
camera or GPU for the person on screen).

A copy is old when a file that exactly one package installed in the target (its .files-list.txt) is, in another
package's per-package target that did not install it itself, not that package's file (not the same inode, not the same
bytes, not the same link), or a different kind of thing (a folder where the owner has a link or a file, a link where
it has a file...). A path that goes through a link of the dependent leading out of its per-package folder is never
compared nor written through: it is listed, and the run ends with exit 1. Only the target is checked, because only the
target reaches the image. The sysroot ("staging", which in a per-package folder is host/<tuple>/sysroot: there is no
staging/ there) is not: Buildroot rewrites the per-package paths in the text files of every dependent's host/ folder
(ppd-fixup-paths), and an old header or library there matters only to the packages built against it later, which no
copy can repair (rebuild them: <package>-dirclean). A check of the sysroot stopped every build of a tree whose target
had been fixed (15 Dec 2026: 590 old systemd files in four packages' sysroots of the main build tree, none of them in
the image).

--fix puts the owner's file in its place (a new file: the per-package folders share files by hard links, and writing
through one would change the others too; the owner's files that are hard links of each other stay so in each
dependent). A read-only folder of a dependent is opened for the change and closed again. A path whose kind differs,
or that cannot be replaced, is left as it is and listed at the end; the others are still replaced, and the exit code
is 1. The packages built against the old copy are not rebuilt: right when the change is an option that keeps the
library's interface (systemd's ACL, sqlite's FTS5), not for a new version.

Usage: scripts/per-package-stale.py [--out build/output] [--fix] [--quiet] [package ...]
       (no packages: every package; exit 1 if old copies remain, so a build can stop on it)
"""
import argparse
import glob
import os
import shutil
import stat
import sys


def owners(out):
    """{path: {package, ...}} from build/*/.files-list.txt (the target's files)."""
    found = {}
    for lst in glob.glob(os.path.join(out, "build", "*", ".files-list.txt")):
        with open(lst, errors="replace") as f:
            for line in f:
                pkg, _, path = line.rstrip("\n").partition(",")
                if path:
                    found.setdefault(os.path.normpath(path), set()).add(pkg)
    return found


def kind(st):
    if stat.S_ISLNK(st.st_mode):
        return "link"
    if stat.S_ISDIR(st.st_mode):
        return "folder"
    if stat.S_ISREG(st.st_mode):
        return "file"
    return "special file"


def linked_parent(root, path):
    """The first folder of `path` that is a link under root (a dependent's folder), or None: a copy under it is not
    the dependent's own place (the link leads elsewhere, perhaps out of the per-package folder)."""
    parts = os.path.normpath(path).split(os.sep)
    for i in range(1, len(parts)):
        sub = os.path.join(root, *parts[:i])
        if os.path.islink(sub):
            return os.path.join(*parts[:i])
    return None


def escapes(root, path):
    """The real folder `path` is in, when the links on the way lead out of `root` (a dependent's per-package
    folder); None when it stays inside."""
    real, top = os.path.realpath(os.path.dirname(path)), os.path.realpath(root)
    return None if os.path.commonpath([real, top]) == top else real


def compare(a, b):
    """None when b (another package's copy) is a's file: the same link target, inode or bytes, or one is gone;
    "old" when it differs; "kind" when one is a folder, a link or a file and the other something else."""
    try:
        sa, sb = os.lstat(a), os.lstat(b)
    except FileNotFoundError:
        return None   # nothing to compare: the owner removed it, or the dependent did
    ka, kb = kind(sa), kind(sb)
    if ka != kb:
        return "kind"
    if ka == "link":
        return None if os.readlink(a) == os.readlink(b) else "old"
    if ka != "file":
        return None   # two folders, two special files: not compared
    if (sa.st_dev, sa.st_ino) == (sb.st_dev, sb.st_ino):
        return None
    if sa.st_size != sb.st_size:
        return "old"
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            x, y = fa.read(1 << 20), fb.read(1 << 20)
            if x != y:
                return "old"
            if not x:
                return None


class Fixer:
    """Replaces a dependent's old copies with the owner's files: new files, never written through a shared link.
    The owner's files that are hard links of each other become new files that are hard links of each other again."""

    def __init__(self):
        self.made = {}   # (dependent's folder, owner's dev, owner's inode) -> the new file made there for it

    def replace(self, src, dst, dep_root):
        st = os.lstat(src)
        key = (dep_root, st.st_dev, st.st_ino)
        parent = os.path.dirname(dst)
        mode = stat.S_IMODE(os.stat(parent).st_mode)
        opened = not os.access(parent, os.W_OK | os.X_OK)
        if opened:   # (a read-only folder of the dependent: opened for the change, closed again)
            os.chmod(parent, mode | stat.S_IWUSR | stat.S_IXUSR)
        try:
            tmp = dst + ".osyr-refresh"
            if os.path.lexists(tmp):
                os.unlink(tmp)
            first = self.made.get(key)
            if stat.S_ISLNK(st.st_mode):
                os.symlink(os.readlink(src), tmp)
            elif first and os.path.isfile(first) and not os.path.islink(first):
                os.link(first, tmp)
            else:
                shutil.copy2(src, tmp)
            os.replace(tmp, dst)
            if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
                self.made.setdefault(key, dst)
        finally:
            if opened:
                os.chmod(parent, mode)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                  "build", "output"))
    ap.add_argument("--fix", action="store_true", help="replace the old copies with the owner's file")
    ap.add_argument("--quiet", action="store_true", help="only the summary")
    ap.add_argument("packages", nargs="*", help="only these packages' files (default: every package)")
    a = ap.parse_args()
    pp = os.path.join(a.out, "per-package")
    if not os.path.isdir(pp):
        print(f"per-package-stale: no {pp} (not a per-package build): nothing to check")
        return 0
    dirs = sorted(os.listdir(pp))
    stale, left = {}, []
    fixed = 0
    fixer = Fixer()
    sub = "target"
    by_pkg, listed = {}, owners(a.out)
    for path, pkgs in listed.items():
        if len(pkgs) == 1:   # a file that several packages installed or changed: whose is ambiguous
            by_pkg.setdefault(next(iter(pkgs)), []).append(path)
    own = {}
    for path, pkgs in listed.items():
        for p in pkgs:
            own.setdefault(p, set()).add(path)
    for pkg in sorted(a.packages or by_pkg):
        paths = sorted(p for p in by_pkg.get(pkg, []) if os.path.lexists(os.path.join(pp, pkg, sub, p)))
        if not paths:
            continue
        for dep in dirs:
            if dep == pkg:
                continue
            for path in paths:
                copy = os.path.join(pp, dep, sub, path)
                if path in own.get(dep, ()) or not os.path.lexists(copy):
                    continue
                src = os.path.join(pp, pkg, sub, path)
                via = linked_parent(os.path.join(pp, dep, sub), path)
                shown = f"per-package/{dep}/{sub}/{path[2:] if path.startswith('./') else path}"
                kind_differs = via and not linked_parent(os.path.join(pp, pkg, sub), path)
                out_of = escapes(os.path.join(pp, dep), copy) if via and not kind_differs else None
                if out_of:
                    # (a link on the way leads out of the dependent's folder: comparing or --fix would read or write
                    # somewhere else, perhaps another package's folder or the build machine's own files)
                    stale.setdefault(pkg, set()).add(dep)
                    left.append(f"{shown}: {via} is a link there that leads out of per-package/{dep} (to {out_of})")
                    if not a.quiet:
                        print(f"link out of the package's folder: {left[-1]}")
                    continue
                how = "kind" if kind_differs else compare(src, copy)
                if how is None:
                    continue
                stale.setdefault(pkg, set()).add(dep)
                if how == "kind":
                    left.append(f"{shown}: {via} is a link there, a folder in {pkg}'s" if via else
                                f"{shown}: a {kind(os.lstat(copy))} there, a {kind(os.lstat(src))} in {pkg}'s")
                    if not a.quiet:
                        print(f"different kind of {pkg}'s file: {left[-1]}")
                    continue
                if not a.quiet:
                    print(f"old {sub} copy of {pkg}: {shown}")
                if a.fix:
                    try:
                        fixer.replace(src, copy, os.path.join(pp, dep))
                        fixed += 1
                    except OSError as e:
                        left.append(f"{shown}: {e.strerror or e}")
                        print(f"per-package-stale: not replaced: {left[-1]}")
    for pkg, deps in sorted(stale.items()):
        print(f"per-package-stale: {pkg}'s {sub} files are old in {len(deps)} packages: "
              f"{', '.join(sorted(deps)[:8])}{' ...' if len(deps) > 8 else ''}")
    if a.fix:
        print(f"per-package-stale: {fixed} files replaced")
    if left:
        print(f"per-package-stale: {len(left)} paths left as they are (change them by hand, or <package>-dirclean the "
              f"package that holds them, then make):")
        for x in left:
            print(f"  {x}")
        return 1
    if a.fix:
        return 0
    if stale:
        print("per-package-stale: the final target may take an old copy; scripts/per-package-stale.py --fix "
              "puts the rebuilt package's files in their place (README.md, build notes)")
        return 1
    print("per-package-stale: no old copies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
