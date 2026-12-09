#!/usr/bin/env python3
"""OSYR — scripts/check-private-names.sh: a tracked file with a listed name fails it.

Usage: tests/privatenames_cases.py     prints the cases that fail; exit code 1 if any.
Runs the script on a temporary git repository with a made-up name list (never a real name).
"""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "check-private-names.sh")
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-privnames-"))
bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def run():
    return subprocess.run([SCRIPT], capture_output=True, text=True, env=dict(os.environ, OSYR_CHECK_ROOT=TMP))


def git(*a):
    subprocess.run(["git", "-C", TMP, "-c", "user.name=t", "-c", "user.email=t@example.com", *a],
                   check=True, capture_output=True)


def write(rel, text):
    path = os.path.join(TMP, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def main():
    try:
        git("init", "-q")
        write("a.txt", "nothing private here\n")
        git("add", "a.txt")
        p = run()
        check("missing-list-warns-and-passes", p.returncode == 0 and "missing" in p.stderr, (p.returncode, p.stderr))
        write("local/private-names", "# a comment\n\nzorblax|quuxington\n")
        p = run()
        check("clean-passes", p.returncode == 0, (p.returncode, p.stderr))
        write("b.txt", "written by ZorBlax on a Monday\n")
        git("add", "b.txt")
        p = run()
        check("match-fails-any-case", p.returncode == 1 and "b.txt:1" in p.stderr, (p.returncode, p.stderr))
        git("rm", "-qf", "b.txt")
        write("c.txt", "https://github.com/ccarrillomanzanares/x\n")
        git("add", "c.txt")
        write("local/private-names", "zorblax\n")
        p = run()
        check("account-name-allowed", p.returncode == 0, (p.returncode, p.stderr))
        write("c.txt", "https://github.com/ccarrillomanzanares/x and Zorblax\n")
        git("add", "c.txt")
        p = run()
        check("account-line-with-name-fails", p.returncode == 1, (p.returncode, p.stderr))
        write("d.txt", "quuxington\n")
        write("local/private-names", "quuxington\n")
        p = run()
        check("untracked-ignored", p.returncode == 0, (p.returncode, p.stderr))
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"private names cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
