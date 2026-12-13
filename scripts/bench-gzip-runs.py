#!/usr/bin/env python3
"""Compress the saved conversations of bench run folders: runs/NAME.json -> runs/NAME.json.gz.

    scripts/bench-gzip-runs.py [--dry-run] FOLDER [FOLDER ...]      (a folder holding runs/, or the folder of folders
                                                                     with --all)

Each file: written to NAME.json.gz.tmp, read back and compared with the original (json.load of both), renamed to
NAME.json.gz with the original's modification time, and only then is NAME.json deleted. A file that fails any step is
left untouched and listed at the end (exit 1). Safe to interrupt and run again (leftover .tmp files are replaced; a
.json whose .json.gz already exists and equals it is just removed). Run it niced: nice -n 15 ionice -c3.
"""
import argparse
import glob
import gzip
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bench"))
import runfiles  # noqa: E402


def one(path):
    """Returns (bytes before, bytes after); raises on any mismatch, leaving the original."""
    gz, tmp = path + ".gz", path + ".gz.tmp"
    st = os.stat(path)
    with open(path, "rb") as f:
        raw = f.read()
    original = json.loads(raw.decode("utf-8"))
    try:
        with gzip.open(tmp, "wb", compresslevel=runfiles.LEVEL) as f:
            f.write(raw)
        with gzip.open(tmp, "rt", encoding="utf-8") as f:
            back = json.load(f)
        if back != original:
            raise ValueError("read back differs from the original")
        os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
        os.replace(tmp, gz)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    os.remove(path)
    return st.st_size, os.path.getsize(gz)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--all", action="store_true", help="each FOLDER holds run folders (FOLDER/*/runs)")
    ap.add_argument("--dry-run", action="store_true")
    o = ap.parse_args()
    folders = []
    for d in o.folders:
        folders += sorted(glob.glob(os.path.join(d, "*"))) if o.all else [d]
    before = after = done = 0
    failed = []
    for d in folders:
        for path in sorted(glob.glob(os.path.join(d, "runs", "*.json"))):
            if o.dry_run:
                print(path)
                continue
            try:
                b, a = one(path)
            except Exception as e:
                failed.append((path, f"{type(e).__name__}: {e}"))
                print(f"FAILED {path}: {type(e).__name__}: {e}", file=sys.stderr)
                continue
            before, after, done = before + b, after + a, done + 1
        if not o.dry_run:
            print(f"{d}: {done} files so far, {before / 1e6:.0f} MB -> {after / 1e6:.0f} MB", flush=True)
    print(f"compressed {done} files: {before / 1e6:.0f} MB -> {after / 1e6:.0f} MB; {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
