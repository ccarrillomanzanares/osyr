"""OSYR — runs a program and keeps its output (stdout and stderr together) in a log file that cannot grow without
limit; for sway.log (usr/bin/osyr-session). One resume made wlroots write the same two errors ("Atomic commit
failed: Device or resource busy", "Page-flip failed") 18,567 times, 3.7 MB in an afternoon, and every program the
desktop starts writes its stderr there too.

  osyr-logcap LOG -- PROGRAM ARGS...     runs PROGRAM; its exit code is ours (128+N when a signal N ended it; 125 only when the log could not be opened, before the program starts; a write that fails later stops the log, never the program; 123 when the program ran but the ready file of $OSYR_LOGCAP_READY could not be made: its own code is then said on stderr)

Rules, so that what matters is never lost:
  * a line is compared without its time stamp and with its numbers and addresses blanked; the first REPEAT_FIRST
    (5) times it is written as it came, afterwards it is only counted, and a line "(the next line repeated, N more
    times so far: ...)" is written when the count reaches 10, 100, 1000... and, for the others, "(a line repeated N
    more times in all: ...)" at the end; so the first occurrences stay;
  * the file stops growing at CAP bytes (1 MiB; one line says so, naming the log file); the last TAIL_LINES lines go on in LOG.tail
    (rewritten every few seconds and at the end), so the end of a long session is there too;
  * the program's output is read until it ends and, after it ended, until its children close the pipe or
    DRAIN seconds pass (a program the desktop started may still hold the pipe).
SIGTERM, SIGHUP, SIGINT and SIGQUIT are passed on to the program. Standard library only. The log is the person's own
(0600, never followed through a link)."""
import os
import re
import select
import signal
import subprocess
import sys
import time

REPEAT_FIRST = 5
CAP = 1 << 20
TAIL_LINES = 200
TAIL_EVERY = 10.0
DRAIN = 1.0
MAX_KEYS = 2000
KEY_BYTES = 256
TAIL_LINE_BYTES = 2000   # a line kept in the tail is cut here
READY_ENV = "OSYR_LOGCAP_READY"   # a file made once the program has started: before that, a failure is logcap's own
RAN_UNMARKED = 123   # the program ran but the ready file could not be made: osyr-session must not start it again
_TIME = re.compile(rb"^\d\d:\d\d:\d\d(\.\d+)? ")
_NUM = re.compile(rb"0x[0-9a-fA-F]+|\d+")


def key_of(line):
    """The line as compared: no leading time stamp, numbers and addresses blanked."""
    # (the first KEY_BYTES only: a table keyed on whole lines could hold 2000 x 64 KB)
    return _NUM.sub(b"#", _TIME.sub(b"", line[:KEY_BYTES + 32], count=1))[:KEY_BYTES]


class Writer:
    def __init__(self, path, clock=time.monotonic):
        self.path = path
        self.clock = clock
        self.dead = False     # a write failed (disk full, EIO): nothing more is written, the program still runs
        self.fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        self.size = 0
        self.full = False
        self.seen = {}        # key -> times seen
        self.tail = []
        self.tail_at = clock()
        self.tail_dirty = False

    def _put(self, data):
        if self.full or self.dead:
            return
        try:
            self._write(data)
        except OSError:
            self.dead = True

    def _write(self, data):
        if self.size + len(data) > CAP:
            name = os.path.basename(self.path).encode(errors="replace")
            note = b"(" + name + b" is full: later lines are dropped here; the end is in " + name + b".tail)\n"
            os.write(self.fd, note)
            self.full = True
            return
        os.write(self.fd, data)
        self.size += len(data)

    def line(self, raw):
        """One line (with or without its newline)."""
        raw = raw.rstrip(b"\n") + b"\n"
        self.tail.append(raw[:TAIL_LINE_BYTES].rstrip(b"\n") + b"\n")
        del self.tail[:-TAIL_LINES]
        self.tail_dirty = True
        k = key_of(raw)
        n = self.seen.get(k)
        if n is None and len(self.seen) >= MAX_KEYS:
            self._put(raw)
        else:
            n = (n or 0) + 1
            self.seen[k] = n
            if n <= REPEAT_FIRST:
                self._put(raw)
            elif n >= 10 and re.fullmatch(r"10+", str(n)):
                self._put(b"(the next line repeated, " + str(n - REPEAT_FIRST).encode() + b" more times so far: "
                          + raw[:120].rstrip(b"\n") + b")\n")
        if self.full and self.clock() - self.tail_at >= TAIL_EVERY:
            self.write_tail()

    def write_tail(self):
        self.tail_at = self.clock()
        if not (self.full and self.tail_dirty):
            return
        self.tail_dirty = False
        tmp = self.path + ".tail.tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            try:
                os.write(fd, b"".join(self.tail))
            finally:
                os.close(fd)
            os.replace(tmp, self.path + ".tail")
        except OSError:
            pass

    def close(self):
        for k, n in self.seen.items():
            if n > REPEAT_FIRST and not re.fullmatch(r"10+", str(n)):
                self._put(b"(a line repeated " + str(n - REPEAT_FIRST).encode() + b" more times in all: "
                          + k[:120].rstrip(b"\n") + b")\n")
        self.write_tail()
        try:
            os.close(self.fd)
        except OSError:
            pass


def run(path, argv, drain=None):
    drain = DRAIN if drain is None else drain
    w = Writer(path)                 # (an OSError here is "could not open the log": nothing has started yet)
    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    ready = os.environ.get(READY_ENV)
    unmarked = False
    if ready:
        try:
            os.close(os.open(ready, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600))
        except OSError:
            unmarked = True    # (the program is running and the caller cannot be told by the file: by the code, below)
    try:
        feed(w, p, drain)
    except Exception as e:           # noqa: BLE001 (the program runs on: only its log stops; always its code)
        w.dead = True
        print(f"osyr-logcap: {type(e).__name__}", file=sys.stderr)
        try:
            while p.stdout.read(65536):    # keep draining so that it never blocks on a full pipe
                pass
        except Exception:                  # noqa: BLE001
            pass
    rc = p.wait()
    rc = rc if rc >= 0 else 128 - rc
    if unmarked:
        print(f"osyr-logcap: the program ran (code {rc}) but the ready file could not be made: exit {RAN_UNMARKED}",
              file=sys.stderr)
        return RAN_UNMARKED
    return rc


def feed(w, p, drain):
    for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGQUIT):
        signal.signal(s, lambda n, _f: p.poll() is None and p.send_signal(n))
    fd = p.stdout.fileno()
    buf = b""
    ended_at = None
    while True:
        if ended_at is None and p.poll() is not None:
            ended_at = time.monotonic()
        if ended_at is not None and time.monotonic() - ended_at > drain:
            break
        try:
            ready, _, _ = select.select([fd], [], [], 0.2)
        except InterruptedError:
            continue
        if not ready:
            continue
        data = os.read(fd, 65536)
        if not data:
            break
        buf += data
        *lines, buf = buf.split(b"\n")
        for ln in lines:
            w.line(ln)
        if len(buf) > 65536:       # a line without an end: cut it
            w.line(buf)
            buf = b""
    if buf:
        w.line(buf)
    w.close()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 3 or argv[1] != "--":
        print("usage: osyr-logcap LOG -- PROGRAM [ARGS...]", file=sys.stderr)
        return 2
    try:
        return run(argv[0], argv[2:])
    except OSError as e:
        print(f"osyr-logcap: {e}", file=sys.stderr)
        return 125
