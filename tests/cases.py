#!/usr/bin/env python3
"""OSYR — every tests/*_cases.py at once: the suites that need no model, no VM and no GPU.

    tests/cases.py [NAME...] [--jobs N] [--timeout SECONDS] [--list]

Runs each suite as its own process (a few at a time), and prints the ones that fail with the end of what they
said, the ones that took too long, and one line for the rest. NAME is a suite without its ending
(`tests/cases.py agent turn bench`); without names, all of them. Exit 1 when one fails or runs out of time.

tests/run.py (`make test`) runs the image's tests, and in its native phase all of these suites too, a few at a time,
with the image's libcrypto (since 18 Dec 2026; before 12 Dec only the ones it listed, and a suite nobody thought of
was not run: tests/sandbox_cases.py's help search failed for a day without anybody seeing it). Before a merge into
main: this, whole.

A work tree without a build of its own uses the image root of the main one for the suites that start a test
session (OSYR_SANDBOX_ROOT, as bench/dryrun.py does); a suite that needs something this machine lacks says so
itself and skips those cases.
"""
import argparse
import glob
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def names():
    return sorted(os.path.basename(p)[:-len("_cases.py")] for p in glob.glob(os.path.join(HERE, "*_cases.py")))


def one(name, timeout, env):
    """(name, state, seconds, the end of the output). state: ok, FAIL, TIMEOUT."""
    start = time.time()
    p = subprocess.Popen([sys.executable, "-B", os.path.join(HERE, name + "_cases.py")], stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, errors="replace", env=env,
                         cwd=ROOT, start_new_session=True)
    try:
        out, _ = p.communicate(timeout=timeout)
        state = "ok" if p.returncode == 0 else "FAIL"
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, 15)   # (its own group: the sessions and servers the suite started go with it)
        except OSError:
            pass
        try:
            out, _ = p.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, 9)
            except OSError:
                pass
            out, _ = p.communicate()
        state = "TIMEOUT"
    return name, state, time.time() - start, (out or "")[-1500:]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("names", nargs="*")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument("--list", action="store_true")
    o = ap.parse_args()
    known = names()
    if o.list:
        print("\n".join(known))
        return 0
    wanted = o.names or known
    unknown = [n for n in wanted if n not in known]
    if unknown:
        print("no such suite: " + ", ".join(unknown), file=sys.stderr)
        return 2
    env = dict(os.environ)
    main_root = os.path.expanduser("~/osyr/build/output/target")
    if not env.get("OSYR_SANDBOX_ROOT") and not os.path.isdir(os.path.join(ROOT, "build", "output", "target")) \
            and os.path.isdir(main_root):
        env["OSYR_SANDBOX_ROOT"] = main_root
    bad = 0
    with ThreadPoolExecutor(max_workers=max(1, o.jobs)) as pool:
        for name, state, seconds, tail in pool.map(lambda n: one(n, o.timeout, env), wanted):
            last = tail.strip().splitlines()[-1][:150] if tail.strip() else ""
            print(f"{state:8}{name:26}{seconds:6.0f} s  {last}", flush=True)
            if state != "ok":
                bad += 1
                print("    " + "\n    ".join(tail.strip().splitlines()[-25:]), flush=True)
    print(f"cases: {len(wanted) - bad} of {len(wanted)} suites pass" + (f", {bad} do not" if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
