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
check("the full note names the log file it was given", "(sway.log is full" in text and "in sway.log.tail)" in text, text[-300:])
tail = open(path + ".tail").read() if os.path.exists(path + ".tail") else ""
check("the tail has the end", tail.rstrip().endswith("THE END") and tail.count("\n") <= logcap.TAIL_LINES, tail[-100:])
check("the tail is private", os.path.exists(path + ".tail") and oct(os.stat(path + ".tail").st_mode & 0o777) == "0o600")

# the note names the file it was given, not always sway.log
other = os.path.join(TMP, "other.log")
w = logcap.Writer(other)
w.size = logcap.CAP
w.line(b"x")
w.close()
check("the full note uses the given file's name", "(other.log is full" in open(other).read() and "other.log.tail)" in open(other).read())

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


# 22 Dec review: a write that fails (disk full) stops the log, never the program; its exit code stays sway's
rc = logcap.run("/dev/full", [sys.executable, "-c", "print('x' * 100)\nfor i in range(3000): print('line', i)\nraise SystemExit(7)"], drain=0.3)
check("full-disk-keeps-the-programs-code", rc == 7, rc)
w = logcap.Writer("/dev/full")
w.line(b"a line")
check("full-disk-writer-goes-dead-quietly", w.dead)
w.close()
# the log cannot be opened: 125, and nothing was started
rc = logcap.main([os.path.join(TMP, "no", "such", "dir", "sway.log"), "--", sys.executable, "-c", "open(%r,'w').write('ran')" % os.path.join(TMP, "ran")])
check("log-not-opened-125-and-nothing-started", rc == 125 and not os.path.exists(os.path.join(TMP, "ran")), rc)
# a ready file only once the program has started
ready = os.path.join(TMP, "ready")
os.environ[logcap.READY_ENV] = ready
logcap.run(os.path.join(TMP, "r.log"), [sys.executable, "-c", "pass"], drain=0.1)
check("ready-file-made-after-start", os.path.exists(ready))
os.remove(ready)
try:
    logcap.run(os.path.join(TMP, "r.log"), ["/no/such/program"], drain=0.1)
except OSError:
    pass
check("no-ready-file-when-the-program-did-not-start", not os.path.exists(ready))
# the ready file cannot be made after the program started: its own exit code, so that the session does not start it twice
os.environ[logcap.READY_ENV] = os.path.join(TMP, "no", "such", "dir", "ready")
rc = logcap.run(os.path.join(TMP, "r.log"), [sys.executable, "-c", "open(%r,'a').write('ran')" % os.path.join(TMP, "ran2")], drain=0.1)
check("ready-file-cannot-be-made-says-the-program-ran", rc == logcap.RAN_UNMARKED == 123 and os.path.exists(os.path.join(TMP, "ran2")), rc)
del os.environ[logcap.READY_ENV]
# the repeat table is keyed on a bounded prefix; tail lines are cut
k = logcap.key_of(b"x" * 100000)
check("key-is-bounded", len(k) <= logcap.KEY_BYTES, len(k))
check("keys-differing-only-after-the-prefix-are-one-line", logcap.key_of(b"a" * 300 + b"1") == logcap.key_of(b"a" * 300 + b"2"))
w = logcap.Writer(os.path.join(TMP, "k.log"))
w.line(b"y" * 70000)
check("tail-line-is-truncated", max(len(x) for x in w.tail) <= logcap.TAIL_LINE_BYTES + 1, [len(x) for x in w.tail])
w.close()

# osyr-session: a logcap that cannot run (126/127/traceback) is not taken for sway's exit; one that started is
SESSION = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "bin", "osyr-session")
text = open(SESSION).read()
fn = text[text.index("run_sway() {"):text.index("# The session's place")]


def session(logcap_script):
    d = tempfile.mkdtemp(prefix="osyr-sess-", dir=TMP)
    bindir = os.path.join(d, "bin")
    os.makedirs(bindir)
    count = os.path.join(d, "sways")
    with open(os.path.join(bindir, "sway"), "w") as f:
        f.write(f"#!/bin/sh\necho started >> {count}\necho sway-out\nexit 4\n")
    os.chmod(os.path.join(bindir, "sway"), 0o755)
    lc = os.path.join(d, "logcap")
    with open(lc, "w") as f:
        f.write(logcap_script)
    os.chmod(lc, 0o755)
    script = f'LOG_DIR={d}\nLOGCAP={lc}\n{fn}\nrun_sway\necho "rc=$?"\n'
    out = subprocess.run(["sh", "-c", script], capture_output=True, text=True, env=dict(os.environ, PATH=bindir + ":" + os.environ["PATH"]))
    n = len(open(count).read().split()) if os.path.exists(count) else 0
    return out.stdout.strip(), n, d


out, n, d = session("#!/bin/sh\nexit 127\n")
check("session-logcap-cannot-run-falls-back-to-direct-sway", out.endswith("rc=4") and n == 1 and "sway-out" in open(os.path.join(d, "sway.log")).read(), (out, n))
out, n, d = session("#!/bin/sh\n: > \"$OSYR_LOGCAP_READY\"\nsway\nexit 4\n")
check("session-logcap-started-keeps-sways-code-and-no-second-sway", out.endswith("rc=4") and n == 1, (out, n))
out, n, d = session("#!/bin/sh\n: > \"$OSYR_LOGCAP_READY\"\nexit 1\n")
check("session-ready-then-failure-is-not-retried", out.endswith("rc=1") and n == 0, (out, n))
out, n, d = session("#!/bin/sh\nsway\nexit 123\n")
check("session-ran-unmarked-is-not-retried", out.endswith("rc=1") and n == 1, (out, n))


if FAILED:
    print(f"{len(FAILED)} of {TOTAL} failed")
    sys.exit(1)
print(f"{TOTAL}/{TOTAL} passed")
