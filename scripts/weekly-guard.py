#!/usr/bin/env python3
"""OSYR — says whether the weekly build (scripts/weekly-build.py, docs/WEEKLY-BUILD.md) holds the build folder.

Used by scripts/publish.sh and tests/run.py so that nothing publishes or boots from the folder while the weekly build
runs, or after a weekly run died and left its mark (build/WEEKLY-BUILD-RUNNING). The weekly build's own boot check
passes the run's token (OSYR_WEEKLY_TOKEN), which its mark carries.

Usage: scripts/weekly-guard.py [TREE]   exit 0: free; 1: held (the reason is printed)
"""
import fcntl
import os
import sys

MARKER = "WEEKLY-BUILD-RUNNING"


def state_dir():
    return os.environ.get("OSYR_WEEKLY_STATE", os.path.expanduser("~/.local/state/osyr-weekly"))


def lock_held(path):
    """The lock file's text when another process holds it, else None. Never creates the file."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return None
    with os.fdopen(fd) as f:
        try:
            fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return f.read().strip() or "(unknown)"
        fcntl.flock(f, fcntl.LOCK_UN)
    return None


def blocked(tree, state=None, token=None):
    """Why the folder is not free, or None."""
    marker = os.path.join(tree, "build", MARKER)
    try:
        mark = open(marker, errors="replace").read()
    except OSError:
        mark = None
    holder = lock_held(os.path.join(state or state_dir(), "lock"))
    if mark is None and holder is None:
        return None
    if token and mark and f"token: {token}\n" in mark:
        return None   # (the weekly build's own boot check)
    if mark is not None:
        return (f"the weekly build holds the build folder ({marker}): {mark.strip().splitlines()[0][:200]}. If no "
                f"weekly build runs (scripts/weekly-build.py --status), the last one died: rebuild the folder, then "
                f"scripts/weekly-build.py --clear-broken")
    return f"the weekly build runs ({holder[:200]}): wait for its report"


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    tree = os.path.abspath(argv[0]) if argv else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    why = blocked(tree, token=os.environ.get("OSYR_WEEKLY_TOKEN"))
    if why:
        print(why, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
