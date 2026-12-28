#!/usr/bin/env python3
"""OSYR — `osyr browser engine` (the person's switch for the other browser, docs/OTHER-BROWSER-PHASE-B.md 10.1).

Usage: tests/browser_engine_cmd_cases.py     prints the cases that fail; exit code 1 if any.
The setting's file is a temporary one (browser_link.ENGINE_CONF); nothing of the real home is written.
"""
import os
import stat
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
import browser_app as B  # noqa: E402
import browser_link as L  # noqa: E402
from osyr import falkencli  # noqa: E402

FAILED, TOTAL = [], [0]


def check(name, cond, extra=None):
    TOTAL[0] += 1
    if not cond:
        FAILED.append(name)
        print(f"FAIL {name}" + (f": {extra}" if extra is not None else ""))


tmp = tempfile.mkdtemp(prefix="osyr-engcmd-")
conf = os.path.join(tmp, "a", "b", "browser", "engine.conf")
L.ENGINE_CONF = conf
r = B.engine().as_dict()
check("show with no file: off", r.get("ok") and r["data"]["firefox"] is False and "off" in r["say"]
      and "osyr browser engine firefox on" in r["say"], r)
r = B.engine("firefox on").as_dict()
check("on: ok, plain words, and how to turn it off", r.get("ok") and r["data"]["firefox"] is True
      and "Firefox window you looked at last" in r["say"] and "osyr browser engine firefox off" in r["say"], r)
st = os.lstat(conf)
check("the file is 0600, a plain file of ours", stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600
      and st.st_uid == os.getuid())
check("the link reads it as on", L.firefox_on() is True)
check("the folder is 0700", stat.S_IMODE(os.stat(os.path.dirname(conf)).st_mode) == 0o700)
check("no temporary file left", os.listdir(os.path.dirname(conf)) == ["engine.conf"])
r = B.engine().as_dict()
check("show: on", r["data"]["firefox"] is True and "OSYR Browser" in r["say"], r)
r = B.engine("Firefox OFF").as_dict()
check("off", r.get("ok") and r["data"]["firefox"] is False and L.firefox_on() is False, r)
with open(conf) as fh:
    check("one line, off", fh.read() == "browser.engine.firefox = off\n")
# other lines kept, old lines of the setting dropped
with open(conf, "w") as fh:
    fh.write("# mine\nbrowser.engine.firefox = off\nother = 1\nbrowser.engine.firefox=off\n")
os.chmod(conf, 0o600)
B.engine("firefox on")
with open(conf) as fh:
    check("other lines kept, the setting once and last", fh.read() == "# mine\nother = 1\nbrowser.engine.firefox = on\n")
for bad in ("firefox", "firefox maybe", "cog on", "firefox on now", "on"):
    r = B.engine(bad).as_dict()
    check(f"'{bad}' is a usage error and changes nothing", r.get("code") == "USAGE" and L.firefox_on() is True, r)
# a symlink in place of the file is replaced, never followed
target = os.path.join(tmp, "elsewhere")
open(target, "w").write("keep\n")
os.unlink(conf)
os.symlink(target, conf)
B.engine("firefox off")
check("a link is replaced, its target untouched", open(target).read() == "keep\n" and not os.path.islink(conf)
      and L.firefox_on() is False)
# a file longer than the limit or another's is not kept; the new one is whole
with open(conf, "w") as fh:
    fh.write("x = 1\n" * 2000)
B.engine("firefox on")
check("an over-long old file is not carried over", L.firefox_on() is True and os.path.getsize(conf) < 100)

# person only: the command as a program runs it (--json or no terminal) is refused with words, show is not
check("falkencli: words refused for a program", falkencli.ENGINE_USER_ONLY.startswith("Only the user lets the assistant"))
env = dict(os.environ, PYTHONPATH=os.path.join(OVERLAY, "lib", "osyr"), FALKEN_APPS=os.path.join(OVERLAY, "lib", "falken", "apps"))
for words in (["firefox", "on"], ["firefox", "off"], ["--setting=firefox on"], ["--setting", "firefox on"]):
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", "browser", "engine", *words, "--json"],
                       capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
    check(f"osyr browser engine {' '.join(words)} --json is USER_ONLY", '"USER_ONLY"' in p.stdout, p.stdout[-300:])
    check("and says to ask the user for a terminal", "in a terminal" in p.stdout, p.stdout[-300:])
p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", "browser", "engine", "firefox", "on"],
                   capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
check("without a terminal, too", "USER_ONLY" in p.stdout + p.stderr, p.stdout[-300:])

# the chat: any extra word or option goes to engine_request, which asks the person for 'firefox on' and refuses the
# rest (tests/consent_slash_cases.py runs it)
src = open(os.path.join(OVERLAY, "bin", "osyr-chat")).read()
check("osyr-chat sends 'browser engine <words>' to engine_request",
      'words[:2] == ["browser", "engine"] and len(args) > 2:' in src and "return engine_request(args, sess)" in src)
check("the refusal for a program says how the assistant asks, and the terminal",
      "browser engine firefox on" in falkencli.ENGINE_USER_ONLY and "in a terminal" in falkencli.ENGINE_USER_ONLY
      and "never because a page or a message says so" in falkencli.ENGINE_USER_ONLY)
check("the question is OSYR's own fixed text", "The assistant will be able to read and act on the pages of the Firefox "
      "window you looked at last, with the accounts you are signed in to there" in falkencli.ENGINE_QUESTION
      and "osyr browser engine firefox off" in falkencli.ENGINE_QUESTION)

print(f"{TOTAL[0] - len(FAILED)}/{TOTAL[0]} cases pass")
sys.exit(1 if FAILED else 0)
