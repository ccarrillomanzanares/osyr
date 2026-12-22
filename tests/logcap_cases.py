#!/usr/bin/env python3
"""OSYR — cases for osyr/logcap.py (the bounded sway.log, usr/bin/osyr-session).

Usage: tests/logcap_cases.py     prints the cases that fail; exit code 1 if any. Only temporary folders are written.
"""
import os
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
sys.path.insert(0, LIB)
from osyr import logcap  # noqa: E402

TMP = tempfile.mkdtemp(prefix="osyr-logcap-")
RUN = f"import sys; sys.path.insert(0, {LIB!r}); from osyr import logcap; sys.exit(logcap.main())"
FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def cap(code, drain=0.3):
    path = os.path.join(TMP, "sway.log")
    for f in (path, path + ".tail"):
        if os.path.exists(f):
            os.remove(f)
    rc = logcap.run(path, [sys.executable, "-c", code], drain=drain)
    with open(path, "rb") as f:
        return rc, f.read().decode(), path


# the real failure: two errors alternating 18,567 times
rc, text, path = cap("""
import sys
print("00:00:01.000 [wlr] first line of the session")
for i in range(18567):
    print("00:%02d:%02d.%03d [backend/drm/atomic.c:%d] Atomic commit failed: Device or resource busy" % (i % 60, i % 59, i % 1000, 400 + 0))
    print("00:%02d:%02d.%03d [backend/drm/drm.c:1] Page-flip failed: Device or resource busy" % (i % 60, i % 59, i % 1000))
print("last line", file=sys.stderr)
sys.exit(3)
""")
check("exit code is the program's", rc == 3, rc)
check("the first line is kept", "first line of the session" in text)
check("the first occurrences of each repeated line are kept", text.count("Atomic commit failed") >= 5
      and text.count("Page-flip failed") >= 5, text[:400])
check("repeats are collapsed (18,567 pairs, under 6 KB)", len(text) < 6000, len(text))
check("the repeat counts are written", "repeated" in text and "18562" in text or "1000 more" in text, text[-600:])
check("stderr is kept too", "last line" in text, text[-300:])
check("no tail file when the log is not full", not os.path.exists(path + ".tail"))
check("the log is private", oct(os.stat(path).st_mode & 0o777) == "0o600")

# different lines are all kept
rc, text, _ = cap("for i in range(300): print('line %s' % chr(97 + i % 26) * 1 + 'x' * i)")
check("different lines are not collapsed", text.count("\n") >= 250, text.count("\n"))

# the size cap, and the tail
rc, text, path = cap("""
import random
random.seed(1)
for i in range(30000):
    print("unique %s %s" % ("".join(random.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(60)), i))
print("THE END")
""")
check("capped near 1 MiB", len(text) <= logcap.CAP + 200, len(text))
check("it says it is full", "is full" in text, text[-300:])
tail = open(path + ".tail").read() if os.path.exists(path + ".tail") else ""
check("the tail has the end", tail.rstrip().endswith("THE END") and tail.count("\n") <= logcap.TAIL_LINES, tail[-100:])
check("the tail is private", os.path.exists(path + ".tail") and oct(os.stat(path + ".tail").st_mode & 0o777) == "0o600")

# a child that keeps the pipe open does not hold us for long
rc, text, _ = cap("import subprocess; subprocess.Popen(['sleep', '3']); print('done')", drain=0.3)
check("a child holding the pipe is not waited for", "done" in text and rc == 0)

# a signal that ended the program
rc, _, _ = cap("import os, signal; os.kill(os.getpid(), signal.SIGTERM)")
check("killed by a signal: 128+N", rc == 143, rc)

# the log is never followed through a link
victim = os.path.join(TMP, "victim")
open(victim, "w").write("keep")
link = os.path.join(TMP, "linked.log")
os.symlink(victim, link)
r = subprocess.run([sys.executable, "-I", "-c", RUN, link, "--", "true"], capture_output=True, text=True)
check("a link is refused (125) and not written", r.returncode == 125 and open(victim).read() == "keep", (r.returncode, r.stderr))
r = subprocess.run([sys.executable, "-I", "-c", RUN], capture_output=True, text=True)
check("usage", r.returncode == 2)

# the session script uses it, with the old way as fallback, and the report collects the tail
sess = open(os.path.join(ROOT, "board/osyr/rootfs-overlay/usr/bin/osyr-session")).read()
check("osyr-session runs sway through osyr-logcap both times", sess.count("run_sway\n") == 2 and "osyr-logcap" in sess)
check("osyr-session keeps the old way as fallback", sess.count('sway -c /etc/sway/config > "$LOG_DIR/sway.log" 2>&1') == 1)
diag = open(os.path.join(ROOT, "board/osyr/rootfs-overlay/usr/bin/osyr-diag")).read()
check("the report collects sway.log.tail", "sway.log.tail" in diag)
check("osyr-logcap is executable", os.access(os.path.join(LIB, "osyr-logcap"), os.X_OK))

if FAILED:
    print(f"{len(FAILED)} of {TOTAL} failed")
    sys.exit(1)
print(f"{TOTAL}/{TOTAL} passed")
