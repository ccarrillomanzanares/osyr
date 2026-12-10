#!/usr/bin/env python3
"""OSYR — what 'osyr backup run' leaves out of the copy (osyr/backup.py).

Usage: tests/backup_cases.py     prints the cases that fail; exit code 1 if any.
The disk leaves the house and holds ordinary files, so keys and passwords are not copied.
rsync reads a pattern that ends in '/' as a folder only: a single file of passwords has
to be named without it, or it is copied. Nothing is run: only the rsync line is looked at.
"""
import os
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-backup-"))
os.environ.update(HOME=HOME, XDG_STATE_HOME=os.path.join(HOME, ".local/state"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import backup, zones  # noqa: E402

FAILED = []
TOTAL = 0
HISTORY = ("_history", ".lesshst")  # what was typed before: hidden from the assistant, kept in the copy


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def main():
    for fs in ("ext4", "vfat"):
        cmd = backup.rsync_cmd(HOME, "/run/media/osyr/USB/OSYR-backup/osyr", fs)
        out = [a[len("--exclude="):] for a in cmd if a.startswith("--exclude=")]
        # single files of passwords: by their name from the top of the home, with no '/' at the end
        for f in (".netrc", ".git-credentials", ".aws/credentials"):
            check(f"{fs}-file-left-out-{f}", "/" + f in out, f"{out}")
        for f in zones.HIDDEN_FILES:
            if not f.endswith(HISTORY):
                check(f"{fs}-hidden-file-left-out-{f}", "/" + f in out, f"{out}")
            else:
                check(f"{fs}-history-is-copied-{f}", not any(f in e for e in out), f"{out}")
        # folders of keys: whole (either way of writing a folder leaves it out)
        for d in zones.KEY_DIRS + (".config/osyr",):
            check(f"{fs}-folder-left-out-{d}", "/" + d + "/" in out or "/" + d in out, f"{out}")
        # every pattern starts at the top of the home: a file called .netrc deeper down is the person's own
        check(f"{fs}-patterns-from-the-top", out and all(e.startswith("/") for e in out), f"{out}")
        # the conversations and what OSYR remembers are in the copy
        check(f"{fs}-conversations-are-copied", not any("local/share/osyr" in e and "docsearch" not in e for e in out),
              f"{out}")
        # (only the index of the documents is left out: it is built again from the files)
        check(f"{fs}-docsearch-index-left-out", "/.local/share/osyr/docsearch.*" in out, f"{out}")
        check(f"{fs}-excluded-is-deleted-from-an-old-copy", "--delete-excluded" in cmd, f"{cmd}")
        check(f"{fs}-source-and-destination", cmd[-2:] == [HOME + "/", "/run/media/osyr/USB/OSYR-backup/osyr/"],
              f"{cmd}")
    # bringing the files back leaves nothing out and deletes nothing
    cmd = backup.rsync_cmd("/run/media/osyr/USB/OSYR-backup/osyr", HOME, "ext4", restore=True)
    check("restore-leaves-nothing-out", not any(a.startswith(("--exclude", "--delete")) for a in cmd), f"{cmd}")
    print(f"{TOTAL - len(FAILED)}/{TOTAL} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
