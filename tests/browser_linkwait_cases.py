#!/usr/bin/env python3
"""OSYR — the browser application waits for its link as long as a slow computer needs, and no longer than it answers
(browser_app.ensure_link; VM of 21 Dec 2026: "the browser's link did not start" with Firefox running and no KVM).

Usage: tests/browser_linkwait_cases.py     prints the cases that fail; exit code 1 if any.
Stand-in links (small Python scripts) in a temporary runtime folder; the real link is not started.
"""
import os
import sys
import tempfile
import time
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(OVERLAY, "lib", "osyr"))
sys.path.insert(0, os.path.join(OVERLAY, "lib", "falken"))
sys.path.insert(0, os.path.join(OVERLAY, "lib", "falken", "apps", "browser"))
tmp = tempfile.mkdtemp(prefix="osyr-linkwait-")
os.environ["XDG_RUNTIME_DIR"] = os.path.join(tmp, "run")
os.mkdir(os.environ["XDG_RUNTIME_DIR"], 0o700)
os.environ["FALKEN_STATE"] = os.path.join(tmp, "state")
import browser_app as B  # noqa: E402

FAILED, TOTAL = [], [0]


def check(name, cond, extra=None):
    TOTAL[0] += 1
    if not cond:
        FAILED.append(name)
        print(f"FAIL {name}" + (f": {extra}" if extra is not None else ""))


FAKE = r'''
import json, os, socket, sys, time
delay, mode = float(sys.argv[1]), sys.argv[2]
mark = os.path.join(os.environ["XDG_RUNTIME_DIR"], "starts")
with open(mark, "a") as f:
    f.write("x")
n = len(open(mark).read())
if mode == "first-ends" and n == 1:
    sys.exit(0)             # (another link held the lock: this one ends at once)
if mode == "never":
    time.sleep(60); sys.exit(0)
time.sleep(delay)
path = os.path.join(os.environ["XDG_RUNTIME_DIR"], "falken", "browser", "control.sock")
s = socket.socket(socket.AF_UNIX); s.bind(path); s.listen(8)
end = time.time() + 20
while time.time() < end:
    c, _ = s.accept(); c.recv(65536); c.sendall(b'{"ok": true, "pages": []}\n'); c.close()
'''


def run(delay, mode, wait=None):
    d = os.path.join(os.environ["XDG_RUNTIME_DIR"], "falken", "browser")
    if os.path.exists(os.path.join(d, "control.sock")):
        os.unlink(os.path.join(d, "control.sock"))
    try:
        os.unlink(os.path.join(os.environ["XDG_RUNTIME_DIR"], "starts"))
    except FileNotFoundError:
        pass
    script = os.path.join(tmp, f"fake-{mode}.py")
    with open(script, "w") as fh:
        fh.write(FAKE)
    B.LINK = script
    saved = B.subprocess.Popen

    def popen(args, **kw):
        return saved(list(args) + [str(delay), mode], **kw)
    B.subprocess.Popen = popen
    old_wait = B.LINK_WAIT
    if wait is not None:
        B.LINK_WAIT = wait
    t0 = time.monotonic()
    try:
        B.ensure_link()
        ok = True
    except B.BrowserError as e:
        ok = e.code if hasattr(e, "code") else str(e)
    finally:
        B.subprocess.Popen = saved
        B.LINK_WAIT = old_wait
    took = time.monotonic() - t0
    starts = len(open(os.path.join(os.environ["XDG_RUNTIME_DIR"], "starts")).read()) \
        if os.path.exists(os.path.join(os.environ["XDG_RUNTIME_DIR"], "starts")) else 0
    return ok, took, starts


check("the wait is long enough for a slow computer (>= 20 s)", B.LINK_WAIT >= 20, B.LINK_WAIT)
ok, took, n = run(0, "fast")
check("a link that answers at once: no wait to speak of", ok is True and took < 2.0, (ok, took))
ok, took, n = run(6, "slow")
check("a link that takes 6 s to answer (more than the old 3 s): waited for, and no longer", ok is True
      and 5.5 < took < 9, (ok, took))
ok, took, n = run(0.5, "first-ends")
check("a link that ended at once (the old one was ending): started again, and it answers", ok is True and n == 2
      and took < 5, (ok, took, n))
ok, took, n = run(0, "never", wait=2)
check("no link ever: refused at the end of the wait (NOT_INSTALLED)", ok is not True and 1.8 < took < 4, (ok, took))
print(f"{TOTAL[0] - len(FAILED)}/{TOTAL[0]} cases pass")
sys.exit(1 if FAILED else 0)
