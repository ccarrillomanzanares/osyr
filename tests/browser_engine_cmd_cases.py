#!/usr/bin/env python3
"""OSYR — is OSYR Browser in the image (browser_link.firefox_on), and `osyr browser engine`, the person's old switch
between two browsers, is gone (docs/FIREFOX-MAIN-PLAN.md, stages 3 and 5): an unknown command, for anyone.

Usage: tests/browser_engine_cmd_cases.py     prints the cases that fail; exit code 1 if any.
"""
import os
import subprocess
import sys
import tempfile
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(OVERLAY, "lib", "osyr"))
sys.path.insert(0, os.path.join(OVERLAY, "lib", "falken"))
sys.path.insert(0, os.path.join(OVERLAY, "lib", "falken", "apps", "browser"))
os.environ.pop("XDG_RUNTIME_DIR", None)
home = tempfile.mkdtemp(prefix="osyr-engcmd-")
os.environ["HOME"] = home
import browser_link as L  # noqa: E402
from osyr import falkencli  # noqa: E402

FAILED, TOTAL = [], [0]


def check(name, cond, extra=None):
    TOTAL[0] += 1
    if not cond:
        FAILED.append(name)
        print(f"FAIL {name}" + (f": {extra}" if extra is not None else ""))


# the browser of the image, made up: its program, this user's (the link's uid and top pointed at it)
base = os.path.join(home, "usr", "lib", "osyr-browser")
os.makedirs(base)
for d in (home, os.path.join(home, "usr"), os.path.join(home, "usr", "lib"), base):
    os.chmod(d, 0o755)
L.FIREFOX_BASE, L.FIREFOX_TOP, L.firefox_uid = base, home, os.getuid
check("no browser in the image: not there", L.firefox_on() is False)
with open(os.path.join(base, L.FIREFOX_PROGRAM), "w") as fh:
    fh.write("x")
os.chmod(os.path.join(base, L.FIREFOX_PROGRAM), 0o755)
check("the browser in the image: there, whatever any old setting file says", L.firefox_on() is True)
os.chmod(os.path.join(base, L.FIREFOX_PROGRAM), 0o777)
check("a program anyone can write is not the image's", L.firefox_on() is False)
env = dict(os.environ, PYTHONPATH=os.path.join(OVERLAY, "lib", "osyr"),
           FALKEN_APPS=os.path.join(OVERLAY, "lib", "falken", "apps"))
p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", "browser", "engine", "firefox", "on", "--json"],
                   capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
check("`engine firefox on` is not a command", '"ok": true' not in p.stdout and p.returncode != 0,
      (p.returncode, p.stdout[-300:], p.stderr[-300:]))
p2 = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", "browser", "nosuchthing", "--json"],
                    capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
check("... like any other word that is none", p.returncode == p2.returncode, (p.returncode, p2.returncode))
check("nothing was written in the person's home", not os.path.exists(os.path.join(home, ".local", "share", "falken",
      "browser", "engine.conf")))
with open(os.path.join(OVERLAY, "bin", "osyr-chat"), encoding="utf-8") as fh:
    src = fh.read()
check("the chat neither offers it nor treats it apart", "browser engine" not in src and "engine_request" not in src)
check("no reader or writer of it is left", not hasattr(L, "engine_conf_path") and not hasattr(falkencli, "engine_firefox_on"))

print(f"{TOTAL[0] - len(FAILED)}/{TOTAL[0]} cases pass")
sys.exit(1 if FAILED else 0)
