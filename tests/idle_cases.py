#!/usr/bin/env python3
"""OSYR — osyr-idle reads ~/.config/osyr/idle.conf as data, never runs it (no root, no sway)

Usage: tests/idle_cases.py     prints the cases that fail; exit code 1 if any.
A stand-in swayidle writes the arguments it gets, so the time osyr-idle chose can be read.
A hostile idle.conf would create a marker file if the shell ran it.
"""
import os
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IDLE = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "bin", "osyr-idle")
TMP = tempfile.mkdtemp(prefix="osyr-idle-")
BIN = os.path.join(TMP, "bin")
CONF = os.path.join(TMP, "config", "osyr", "idle.conf")
MARKER = os.path.join(TMP, "marker")
ARGS = os.path.join(TMP, "args")
bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def run(conf):
    """osyr-idle with this idle.conf (None: no file). Returns what swayidle was started with."""
    for p in (MARKER, ARGS, CONF):
        if os.path.exists(p):
            os.unlink(p)
    if conf is not None:
        os.makedirs(os.path.dirname(CONF), exist_ok=True)
        with open(CONF, "w") as f:
            f.write(conf.replace("MARKER", MARKER))
    env = dict(os.environ, PATH=f"{BIN}:{os.environ['PATH']}", XDG_CONFIG_HOME=os.path.join(TMP, "config"))
    p = subprocess.run(["/bin/sh", IDLE], env=env, capture_output=True, text=True, timeout=20)
    try:
        args = open(ARGS).read().split()
    except OSError:
        args = []
    return args, p


def minutes(args):
    """The lock time swayidle got, in minutes (0: only logind's lock)."""
    if "lock-fast" not in args:
        return None
    for i in range(len(args) - 2):    # (the other timeouts: screen off, sleep on battery or plugged in)
        if args[i] == "timeout" and args[i + 2] == "osyr-idle" and args[i + 3] == "lock":
            return int(args[i + 1]) // 60
    return 0


def main():
    os.makedirs(BIN)
    with open(os.path.join(BIN, "swayidle"), "w") as f:
        f.write(f'#!/bin/sh\necho "$@" > {ARGS}\n')
    os.chmod(os.path.join(BIN, "swayidle"), 0o755)

    good = {
        "a number": ("LOCK_MINUTES=30\n", 30),
        "the line osyr ui lock writes": ("# osyr ui lock: minutes without use before locking (0 = never)\nLOCK_MINUTES=45\n", 45),
        "never": ("LOCK_MINUTES=0\n", 0),
        "the last line wins": ("LOCK_MINUTES=5\nLOCK_MINUTES=7\n", 7),
        "leading zeros are a number, not octal": ("LOCK_MINUTES=010\n", 10),
    }
    for name, (conf, want) in good.items():
        args, p = run(conf)
        check(f"value: {name}", minutes(args) == want, f"{args} {p.stderr}")

    default = {
        "no file": None,
        "empty file": "",
        "not a number": "LOCK_MINUTES=abc\n",
        "four digits": "LOCK_MINUTES=1000\n",
        "negative": "LOCK_MINUTES=-5\n",
        "space": "LOCK_MINUTES= 5\n",
        "trailing space": "LOCK_MINUTES=5 \n",
        "indented": " LOCK_MINUTES=5\n",
        "another variable": "OTHER=5\n",
    }
    for name, conf in default.items():
        args, p = run(conf)
        check(f"default: {name}", minutes(args) == 20, f"{args} {p.stderr}")

    hostile = {
        "command after the number": ("LOCK_MINUTES=5; touch MARKER\n", 20),
        "command alone": ("touch MARKER\n", 20),
        "substitution": ("LOCK_MINUTES=$(touch MARKER)\n", 20),
        "backticks": ("LOCK_MINUTES=`touch MARKER`\n", 20),
        "command before a good line": ("touch MARKER\nLOCK_MINUTES=30\n", 30),
        "command after a good line": ("LOCK_MINUTES=30\ntouch MARKER\n", 30),
        "exit": ("exit 0\n", 20),
    }
    for name, (conf, want) in hostile.items():
        args, p = run(conf)
        check(f"hostile, not run: {name}", not os.path.exists(MARKER), "the file was run")
        check(f"hostile, still starts: {name}", minutes(args) == want, f"{args} {p.stderr}")

    # osyr/idle.py (read by 'osyr security status') must read the file exactly as osyr-idle does
    sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
    from osyr import idle as idlepy
    for conf in ("LOCK_MINUTES=7\nLOCK_MINUTES=5 \n", "LOCK_MINUTES=7\nLOCK_MINUTES=5\r\n", "LOCK_MINUTES=7\n LOCK_MINUTES=5\n",
                 "LOCK_MINUTES=7\nLOCK_MINUTES=0005\n", "LOCK_MINUTES=7\nLOCK_MINUTES=1000\n", "LOCK_MINUTES=7\nLOCK_MINUTES=\u0665\n",
                 "LOCK_MINUTES=7\nLOCK_MINUTES=5\n\x0b\n", "LOCK_MINUTES=7\nLOCK_MINUTES=5"):
        args, p = run(conf)
        with open(CONF, newline="\n") as f:
            mine = idlepy.settings(idlepy.parse(f))["lock_minutes"]
        check(f"idle.py agrees with osyr-idle: {conf!r}", minutes(args) == mine, f"osyr-idle {minutes(args)} idle.py {mine}")

    print(f"idle cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
