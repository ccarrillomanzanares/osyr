"""What keeps the vault's secrets in the places they belong: the person's terminal, and memory nobody else reads.

- `terminal()`: the controlling terminal, or None. The assistant's commands run in a session of their own with no
  terminal (SECURITY.md, layer 3), so what needs one (typing the master password, `show`, `copy`) cannot run there.
- `read_secret(prompt)`: a line typed in that terminal with the echo off, kept in a bytearray (zeroed by the caller
  with ossl.zero), never in a str.
- `harden()`: this process's memory is not dumped and cannot be read by the user's other programs (PR_SET_DUMPABLE
  0: no core file, no ptrace, no /proc/PID/mem); what is mapped when it starts is locked in memory (mlockall).
"""
import ctypes
import os
import resource
import termios

from . import ossl

PR_SET_DUMPABLE = 4
MCL_CURRENT, MCL_FUTURE = 1, 2
LINE_MAX = 1024


def harden(lock_memory=True):
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ValueError, OSError):
        pass
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0)
    except AttributeError:
        pass
    if lock_memory:
        # Only what is mapped now (MCL_FUTURE would make later allocations fail past a small RLIMIT_MEMLOCK).
        # OSYR's swap is zram, in memory: a page that goes there is not written to a disk either.
        try:
            libc.mlockall(MCL_CURRENT)
        except AttributeError:
            pass


def dumpable():
    """PR_GET_DUMPABLE of this process (0 once harden() ran)."""
    return ctypes.CDLL(None).prctl(3, 0, 0, 0, 0)


def terminal():
    """A file descriptor of the controlling terminal (read and write), or None when there is none."""
    try:
        return os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC)
    except OSError:
        return None


def on_terminal():
    fd = terminal()
    if fd is None:
        return False
    os.close(fd)
    return True


def say(fd, text):
    os.write(fd, text.encode("utf-8"))


def read_secret(prompt, fd=None):
    """A line typed in the terminal with no echo, as a bytearray (without its line end); None when there is no
    terminal. Ctrl+C or Ctrl+D gives an empty one."""
    own = fd is None
    if own:
        fd = terminal()
        if fd is None:
            return None
    old = None
    out = bytearray()
    try:
        try:
            old = termios.tcgetattr(fd)
            new = termios.tcgetattr(fd)
            new[3] &= ~(termios.ECHO | termios.ECHONL)
            new[3] |= termios.ICANON | termios.ISIG
            termios.tcsetattr(fd, termios.TCSAFLUSH, new)  # (TCSAFLUSH: what was typed before the prompt is dropped)
        except termios.error:
            old = None
        say(fd, prompt)
        while len(out) < LINE_MAX:
            try:
                b = os.read(fd, 1)
            except KeyboardInterrupt:
                ossl.zero(out)
                out = bytearray()
                break
            if not b or b in (b"\n", b"\r"):
                break
            if b == b"\x04":
                break
            out += b
        say(fd, "\n")
        return out
    finally:
        if old is not None:
            try:
                termios.tcsetattr(fd, termios.TCSAFLUSH, old)
            except termios.error:
                pass
        if own:
            os.close(fd)


def confirm(question, fd=None):
    """yes/no typed in the terminal (False when there is none)."""
    own = fd is None
    if own:
        fd = terminal()
        if fd is None:
            return False
    try:
        say(fd, question + " [y/N] ")
        line = b""
        while len(line) < 64:
            b = os.read(fd, 1)
            if not b or b == b"\n":
                break
            line += b
        return line.strip().lower() in (b"y", b"yes", b"s", b"si", b"s\xc3\xad")
    finally:
        if own:
            os.close(fd)
