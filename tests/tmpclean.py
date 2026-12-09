"""Removes the temporary folders a test suite made, when it ends.

`import tmpclean` (the tests folder is on sys.path when a suite runs) wraps tempfile.mkdtemp: every folder it
makes in this process is removed at exit, also after a failure, a SystemExit or a SIGTERM (a timeout). Before this,
the suites left their /tmp/osyr-* folders behind, thousands of them, and filled /tmp (9 Dec 2026).

Only the process that made a folder removes it: a forked child that exits does not take its parent's folders.
Folders a test made read-only are made writable first. A SIGKILL still leaves them: nothing can run then.
"""
import atexit
import os
import shutil
import signal
import stat
import tempfile

_made = []          # (pid, path)
_mkdtemp = tempfile.mkdtemp


def mkdtemp(*args, **kwargs):
    path = _mkdtemp(*args, **kwargs)
    _made.append((os.getpid(), path))
    return path


def _writable(func, path, _exc):
    try:
        os.chmod(os.path.dirname(path), stat.S_IRWXU)
        if os.path.isdir(path) and not os.path.islink(path):
            os.chmod(path, stat.S_IRWXU)
        func(path)
    except OSError:
        pass


def kill_strays():
    """Kills every process of this suite's doubles still running from a folder it made (their argv or exe is there)."""
    me = os.getpid()
    dirs = [p + os.sep for pid, p in _made if pid == me]
    for d in os.listdir("/proc"):
        if not d.isdigit() or int(d) == me:
            continue
        try:
            with open("/proc/%s/cmdline" % d, "rb") as f:
                cmd = f.read().decode(errors="replace")
        except OSError:
            continue
        if any(x in cmd for x in dirs):
            try:
                os.kill(int(d), signal.SIGKILL)
            except OSError:
                pass


def clean():
    me = os.getpid()
    kill_strays()
    for pid, path in reversed(_made):
        if pid == me and os.path.lexists(path):
            try:
                shutil.rmtree(path, onexc=_writable)
            except TypeError:   # Python before 3.12
                shutil.rmtree(path, onerror=_writable)
    _made[:] = [(pid, p) for pid, p in _made if pid != me]


_owner = os.getpid()
os.environ["OSYR_TEST_OWNER"] = str(_owner)   # the doubles exit when this process is gone (even after a SIGKILL)


def _term(signum, _frame):
    if os.getpid() != _owner:   # a forked child: die as it would have without this module
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)
        return
    raise SystemExit(128 + signum)


if getattr(tempfile.mkdtemp, "__module__", "") != __name__:
    tempfile.mkdtemp = mkdtemp
    atexit.register(clean)
    # a timeout's SIGTERM ends the suite through SystemExit, so atexit runs (a suite's own handler replaces this)
    if signal.getsignal(signal.SIGTERM) is signal.SIG_DFL:
        try:
            signal.signal(signal.SIGTERM, _term)
        except ValueError:   # not the main thread
            pass
