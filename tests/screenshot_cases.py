#!/usr/bin/env python3
"""OSYR — screenshots (/usr/bin/osyr-screenshot, osyr ui screenshot --area) with stand-ins for grim, slurp, wl-copy.

Usage: tests/screenshot_cases.py     prints the cases that fail; exit code 1 if any. Nothing touches a real screen.
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import tempfile
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

# (a "_" in the folder: the numbered name of a second picture must not be cut there)
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr_shot_"))
BIN, LOG = os.path.join(HOME, "bin"), os.path.join(HOME, "calls")
os.makedirs(BIN)
os.makedirs(os.path.join(HOME, "run"), mode=0o700)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=os.path.join(HOME, "run"), XDG_STATE_HOME=os.path.join(HOME, "state"),
                  WAYLAND_DISPLAY="wl-none", PATH=BIN + os.pathsep + os.environ["PATH"])
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
SCRIPT = os.path.join(OVERLAY, "usr", "bin", "osyr-screenshot")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
DIR = os.path.join(HOME, "Pictures", "Screenshots")

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def stub(name, body):
    path = os.path.join(BIN, name)
    with open(path, "w") as f:
        f.write(f"#!/bin/sh\necho \"{name} $*\" >>'{LOG}'\n{body}\n")
    os.chmod(path, 0o755)


def reset(slurp="echo '10,20 30x40'", grim='for f; do :; done; printf PNG >"$f"', copy=f"cat >'{HOME}/clip'"):
    stub("slurp", slurp)
    stub("grim", grim)
    stub("wl-copy", copy)
    # (the notice; and the look at what is on the screen, which refuses while the file "secret" is there)
    stub("python3", f'case "$*" in *onscreen*) [ ! -e \'{HOME}/secret\' ]; exit ;; esac; exit 0')
    for p in [LOG, os.path.join(HOME, "clip"), *glob.glob(DIR + "/*")]:
        if os.path.exists(p):
            os.unlink(p)


def shot(*args):
    return subprocess.run(["/bin/sh", SCRIPT, *args], capture_output=True, text=True, timeout=20,
                          stdin=subprocess.DEVNULL)


def calls():
    try:
        with open(LOG) as f:
            return f.read()
    except OSError:
        return ""


def clip():
    try:
        with open(os.path.join(HOME, "clip")) as f:
            return f.read()
    except OSError:
        return None


reset()
p = shot()
path = p.stdout.strip()
check("whole screen saved", p.returncode == 0 and os.path.isfile(path) and path.startswith(DIR), p.stderr)
check("without an option the clipboard is left alone", "wl-copy" not in calls() and "slurp" not in calls(), calls())

reset()
p = shot("--clipboard")
check("Print Screen saves and copies", p.returncode == 0 and clip() == "PNG" and os.path.isfile(p.stdout.strip()),
      p.stderr)
check("copied as a picture", "wl-copy --type image/png" in calls(), calls())

reset()
p = shot("--area")
check("rectangle: saved and copied", p.returncode == 0 and clip() == "PNG" and "grim -g 10,20 30x40 " in calls(),
      calls() + p.stderr)
second = shot("--area").stdout.strip()
third = shot("--area").stdout.strip()
check("pictures in the same second keep their own names",
      len({p.stdout.strip(), second, third}) == 3 and all(os.path.dirname(x) == DIR and os.path.isfile(x)
                                                          for x in (second, third)), (second, third))

reset(slurp="echo 'selection cancelled' >&2; exit 1")
p = shot("--area")
check("escape: quiet", p.returncode == 0 and not p.stdout and not p.stderr and "grim" not in calls()
      and clip() is None and "python3" not in calls(), (p, calls()))
with open(SCRIPT) as f:
    check("escape leaves a trace line", '"$TRACE" screenshot ok CANCELLED' in f.read())

reset(slurp="echo 'compositor lacks something' >&2; exit 1")
p = shot("--area")
check("slurp failing is shown", p.returncode == 1 and "lacks" in p.stderr and "python3" in calls(), (p, calls()))

reset(grim="echo boom >&2; exit 1")
p = shot("--clipboard")
check("grim failing is shown", p.returncode == 1 and "boom" in p.stderr and clip() is None, p.stderr)

reset(copy="echo nope >&2; exit 1")
p = shot("--clipboard")
check("copy failing: saved, said, code 4", p.returncode == 4 and os.path.isfile(p.stdout.strip())
      and "nope" in p.stderr and "python3" in calls(), (p, calls()))

reset(copy=f"cat >'{HOME}/clip'; sleep 5 &")      # wl-copy stays behind: nobody waits for it
t = time.monotonic()
p = shot("--clipboard")
check("does not wait for the clipboard's owner", time.monotonic() - t < 4 and p.returncode == 0)

reset()
for i in range(55):
    os.makedirs(DIR, exist_ok=True)
    open(os.path.join(DIR, f"osyr-20000101-0000{i:02d}.png"), "w").close()
    os.utime(os.path.join(DIR, f"osyr-20000101-0000{i:02d}.png"), (i, i))
shot()
check("the 50 latest are kept", len(glob.glob(DIR + "/osyr-*.png")) == 50)

check("unknown option refused", shot("--what").returncode == 2)

reset(slurp="echo '10,20 3x200'")
p = shot("--area")
check("a sliver is no rectangle", p.returncode == 0 and not p.stdout and "grim" not in calls() and clip() is None,
      (p, calls()))
reset(slurp="echo '10,20 200x4'")
p = shot("--area")
check("nor a flat one", p.returncode == 0 and not p.stdout and "grim" not in calls(), calls())

reset(slurp=f"echo $$ >'{HOME}/slurp.pid'; exec sleep 30")


def gone(pid):
    for _ in range(50):
        try:
            with open(f"/proc/{pid}/stat") as f:
                if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                    return True
        except OSError:
            return True
        time.sleep(0.1)
    return False


def slurp_pid():
    for _ in range(100):
        try:
            with open(os.path.join(HOME, "slurp.pid")) as f:
                return int(f.read())
        except (OSError, ValueError):
            time.sleep(0.05)
    return 0


os.environ["OSYR_SLURP_LIMIT"] = "1"
p = shot("--area")
check("nobody chooses: given up, slurp ended", p.returncode == 0 and not p.stdout and "grim" not in calls()
      and gone(slurp_pid()), (p, calls()))
del os.environ["OSYR_SLURP_LIMIT"]

os.unlink(os.path.join(HOME, "slurp.pid"))
first = subprocess.Popen(["/bin/sh", SCRIPT, "--area"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         stdin=subprocess.DEVNULL)
pid = slurp_pid()
p = shot("--area")
check("a second one says so", p.returncode == 5 and "already" in p.stderr, p)
first.terminate()
first.communicate(timeout=10)
check("ending the program ends its slurp", pid and gone(pid), pid)

reset()
open(os.path.join(HOME, "secret"), "w").close()
p = shot("--area", "--refuse-secret")
check("refused after the pick", p.returncode == 6 and "grim" not in calls() and clip() is None, (p, calls()))
p = shot("--area")
check("the person's key is not refused", p.returncode == 0 and clip() == "PNG", p)
os.unlink(os.path.join(HOME, "secret"))

# --- osyr ui screenshot --area ------------------------------------------------------------------------
from osyr import ui  # noqa: E402
from osyr.passwords import onscreen  # noqa: E402

onscreen.reason = lambda: None
os.symlink(SCRIPT, os.path.join(BIN, "osyr-screenshot"))
reset()
r = ui.screenshot(argparse.Namespace(area=True))
check("--area through osyr ui", r.ok and r.data.get("clipboard") is True and r.data["path"].startswith("~/"), r.data)
r = ui.screenshot(argparse.Namespace(area=False))
check("plain one keeps its answer", r.ok and list(r.data) == ["path"], r.data)
reset(slurp="echo 'selection cancelled' >&2; exit 1")
r = ui.screenshot(argparse.Namespace(area=True))
check("--area cancelled is no error", r.ok and r.code == "CANCELLED", (r.code, r.data))
reset(copy="exit 1")
r = ui.screenshot(argparse.Namespace(area=True))
check("--area not copied is said", r.ok and r.data.get("clipboard") is False, r.data)
reset()
open(os.path.join(HOME, "secret"), "w").close()
r = ui.screenshot(argparse.Namespace(area=True))
check("--area: a password field that showed during the pick", not r.ok and r.code == "UI_PASSWORD_ON_SCREEN",
      r.code)
os.unlink(os.path.join(HOME, "secret"))
reset(slurp=f"echo $$ >'{HOME}/slurp.pid'; exec sleep 30")
os.unlink(os.path.join(HOME, "slurp.pid"))
first = subprocess.Popen(["/bin/sh", SCRIPT, "--area"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         stdin=subprocess.DEVNULL)
pid = slurp_pid()
r = ui.screenshot(argparse.Namespace(area=True))
check("--area while choosing", not r.ok and r.code == "UI_SCREENSHOT_BUSY", r.code)
first.terminate()
first.communicate(timeout=10)
onscreen.reason = lambda: "video"
r = ui.screenshot(argparse.Namespace(area=True))
check("--area refused like the other", not r.ok and r.code == "UI_CALL_VIDEO", r.code)

# --- the assistant: --area is not among what runs without asking -----------------------------------------
import importlib.machinery  # noqa: E402
import importlib.util  # noqa: E402

loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "usr", "bin", "osyr-chat"))
chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
loader.exec_module(chat)
check("the plain screenshot runs without asking", chat.is_read_only(["ui", "screenshot"])
      and chat.is_read_only(["ui", "screenshot", "--json"]))
for words in (["--area"], ["--are"], ["--a"], ["--json", "--area"]):
    check("asked: ui screenshot " + " ".join(words), not chat.is_read_only(["ui", "screenshot", *words]))

print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
sys.exit(1 if FAILED else 0)
