#!/usr/bin/env python3
"""OSYR — finds (and with --fix replaces) old copies of a rebuilt package in the other packages' per-package folders.

With BR2_PER_PACKAGE_DIRECTORIES each package is built in build/output/per-package/<package>/{target,staging}, which
starts as a copy of its dependencies' folders. Rebuilding a package (a changed option, <pkg>-dirclean) renews its own
folder only: every package that depends on it keeps the old files, and target-finalize copies all per-package targets
into the final one in alphabetical order, so the last dependent's old copy is what reaches the image. It happened
with sqlite (v0.51.0 and v0.52.0 without FTS5) and with systemd (v0.60.0 test image of 15 Dec 2026: systemd rebuilt
with ACL support, but the image got 59 packages' copies of the build without it: no uaccess, so no sound card,
camera or GPU for the person on screen).

A copy is old when a file that exactly one package installed (its .files-list*.txt) is, in another package's
per-package folder that did not install it itself, not that package's file (not the same inode, not the same bytes).
--fix puts the owner's file in its place (a new file: the per-package folders share files by hard links, and writing
through one would change the others too). The packages built against the old copy are not rebuilt: right when the
change is an option that keeps the library's interface (systemd's ACL, sqlite's FTS5), not for a new version.

Usage: scripts/per-package-stale.py [--out build/output] [--fix] [--quiet] [package ...]
       (no packages: every package; exit 1 if old copies remain, so a build can stop on it)
"""
import argparse
import glob
import os
import shutil
import sys


def owners(out, kind):
    """{path: [package, ...]} from build/*/.files-list.txt (kind "") or .files-list-staging.txt (kind "-staging")."""
    found = {}
    for lst in glob.glob(os.path.join(out, "build", "*", f".files-list{kind}.txt")):
        with open(lst, errors="replace") as f:
            for line in f:
                pkg, _, path = line.rstrip("\n").partition(",")
                if path:
                    found.setdefault(os.path.normpath(path), set()).add(pkg)
    return found


def same(a, b):
    """True when b (another package's copy) is a's file: the same link target, inode or bytes."""
    try:
        sa, sb = os.lstat(a), os.lstat(b)
    except FileNotFoundError:
        return True   # nothing to compare: the owner removed it, or the dependent did
    if os.path.islink(a) or os.path.islink(b):
        return os.path.islink(a) and os.path.islink(b) and os.readlink(a) == os.readlink(b)
    if not (os.path.isfile(a) and os.path.isfile(b)):
        return True   # folders and other kinds of file: not compared
    if (sa.st_dev, sa.st_ino) == (sb.st_dev, sb.st_ino):
        return True
    if sa.st_size != sb.st_size:
        return False
    with open(a, "rb") as fa, open(b, "rb") as fb:
        while True:
            x, y = fa.read(1 << 20), fb.read(1 << 20)
            if x != y:
                return False
            if not x:
                return True


def replace(src, dst):
    tmp = dst + ".osyr-refresh"
    if os.path.lexists(tmp):
        os.unlink(tmp)
    if os.path.islink(src):
        os.symlink(os.readlink(src), tmp)
    else:
        shutil.copy2(src, tmp)
    os.replace(tmp, dst)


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
    stale = {}
    fixed = 0
    for kind, sub in (("", "target"), ("-staging", "staging")):
        by_pkg, listed = {}, owners(a.out, kind)
        for path, pkgs in listed.items():
            if len(pkgs) == 1:   # a file that several packages installed or changed: whose is ambiguous
                by_pkg.setdefault(next(iter(pkgs)), []).append(path)
        own = {}
        for path, pkgs in listed.items():
            for p in pkgs:
                own.setdefault(p, set()).add(path)
        for pkg in sorted(a.packages or by_pkg):
            paths = [p for p in by_pkg.get(pkg, []) if os.path.lexists(os.path.join(pp, pkg, sub, p))]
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
                    if same(src, copy):
                        continue
                    stale.setdefault((pkg, sub), set()).add(dep)
                    if not a.quiet:
                        print(f"old {sub} copy of {pkg}: per-package/{dep}/{sub}/{path[2:] if path.startswith('./') else path}")
                    if a.fix:
                        replace(src, copy)
                        fixed += 1
    for (pkg, sub), deps in sorted(stale.items()):
        print(f"per-package-stale: {pkg}'s {sub} files are old in {len(deps)} packages: "
              f"{', '.join(sorted(deps)[:8])}{' ...' if len(deps) > 8 else ''}")
    if a.fix:
        print(f"per-package-stale: {fixed} files replaced")
        return 0
    if stale:
        print("per-package-stale: the final target may take an old copy; scripts/per-package-stale.py --fix "
              "puts the rebuilt package's files in their place (README.md, build notes)")
        return 1
    print("per-package-stale: no old copies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
