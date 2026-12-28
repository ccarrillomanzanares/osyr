#!/usr/bin/env python3
"""OSYR — `osyr browser engine`: the person's old switch for the other browser is gone (docs/FIREFOX-MAIN-PLAN.md,
stage 3). It shows, changes nothing and writes nothing; which browser the tools use follows what the image has.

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
import browser_app as B  # noqa: E402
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
for words in (None, "firefox on", "firefox off", "Firefox ON"):
    r = B.engine(words).as_dict()
    check(f"engine {words!r}: ok, and it only says so", r.get("ok") and B.ENGINE_GONE_TEXT in r["say"], r)
for bad in ("firefox", "cog on", "on"):
    check(f"'{bad}' is a usage error", B.engine(bad).as_dict().get("code") == "USAGE")
check("nothing was written in the person's home", not os.path.exists(os.path.join(home, ".local", "share", "falken")))
check("there is no setting's reader or writer left", not hasattr(L, "engine_conf_path") and not hasattr(B, "engine_set")
      and not hasattr(falkencli, "engine_set_firefox"))

env = dict(os.environ, PYTHONPATH=os.path.join(OVERLAY, "lib", "osyr"),
           FALKEN_APPS=os.path.join(OVERLAY, "lib", "falken", "apps"))
p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", "browser", "engine", "firefox", "on", "--json"],
                   capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
check("a program's `engine firefox on` changes nothing", '"ok": true' in p.stdout
      and not os.path.exists(os.path.join(home, ".local", "share", "falken", "browser", "engine.conf")), p.stdout[-300:])
src = open(os.path.join(OVERLAY, "bin", "osyr-chat")).read()
check("osyr-chat sends 'browser engine <words>' to engine_request",
      'words[:2] == ["browser", "engine"] and len(args) > 2:' in src and "return engine_request(args, sess)" in src)

print(f"{TOTAL[0] - len(FAILED)}/{TOTAL[0]} cases pass")
sys.exit(1 if FAILED else 0)
