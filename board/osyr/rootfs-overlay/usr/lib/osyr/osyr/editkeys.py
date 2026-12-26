"""OSYR — Ctrl+Z and Ctrl+Y (undo and redo of what is typed) where OSYR's own programs read a line in a terminal.

Copy and paste are the terminal's (foot.ini: Ctrl+C with text selected, Ctrl+V). The shell prompt has the same two
keys from /usr/share/osyr/edit-keys.bash. Here:
  - History: the undo of a line editor of ours (the floating prompt, what is typed while the chat works);
  - readline_keys(): the chat's prompt and questions (GNU readline has an undo and no redo: the line before each undo
    is kept and put back);
  - fresh(): what was typed or pasted before a question is dropped: only a key pressed after it answers it;
  - no_suspend(): the terminal turns Ctrl+Z into "suspend" before a program can read it: off while a line is read.
Nothing typed is written anywhere: it lives in this process and is forgotten with the line.
"""
import contextlib
import ctypes
import os
import select
import signal
import sys
import threading
import time

try:
    import termios
except ImportError:   # (a test machine without terminals)
    termios = None

UNDO, REDO = "\x1a", "\x19"   # Ctrl+Z, Ctrl+Y
# (never Exception: a signal's handler may raise its own while these run, and it must go on)
NOT_A_TERMINAL = (OSError, ValueError, AttributeError) + ((termios.error,) if termios else ())
KEEP = 200                    # changes kept
PASTE_START, PASTE_END = b"\x1b[200~", b"\x1b[201~"
# A paste ends at its end mark, or after this long with no byte at all (the mark is lost). Not shorter: foot sends the
# start mark at once and may wait 2 s for each piece from whoever holds the clipboard (foot, selection.c).
PASTE_QUIET = 3.0
_KEPT = []                    # what readline calls must stay alive


class History:
    """The states of one line. A state is anything that compares (a text, or a text and a cursor)."""

    def __init__(self):
        self.clear()

    def clear(self):
        self.undone, self.redone, self.typing = [], [], False

    def changed(self, before, letter=False):
        """The line is about to stop being `before`. Letters typed one after another go together (letter=True)."""
        if not (letter and self.typing):
            self.undone.append(before)
            del self.undone[:-KEEP]
        self.typing = letter
        self.redone.clear()

    def undo(self, now):
        """The state before the last change, or `now` when there is none."""
        self.typing = False
        if not self.undone:
            return now
        self.redone.append(now)
        return self.undone.pop()

    def redo(self, now):
        self.typing = False
        if not self.redone:
            return now
        self.undone.append(now)
        return self.redone.pop()


@contextlib.contextmanager
def no_suspend(fd=None):
    """While a line is read, Ctrl+Z reaches the program (the terminal's suspend key off); as it was afterwards."""
    old = None
    try:
        try:
            fd = sys.stdin.fileno() if fd is None else fd
            old = termios.tcgetattr(fd)[6][termios.VSUSP]
            _susp(fd, b"\0")
        except NOT_A_TERMINAL:
            pass
        yield
    finally:
        if old is not None:
            try:
                _susp(fd, old)
            except NOT_A_TERMINAL:
                pass


def pasting_after(was, data):
    """Is a paste open after these bytes (was: before them). Bytes as read; a mark cut by a read is seen when the
    caller keeps the last 5 bytes of what went before."""
    start, end = data.rfind(PASTE_START), data.rfind(PASTE_END)
    return was if start == end else start > end   # (equal: neither mark is there)


def fresh(fd=None, quiet=0.15, limit=5.0, taken=None, pasting=False):
    """Just before a question: drops the keys and the pasted text that are waiting, and what is still coming of a long
    paste, until the terminal is quiet. False when it does not stop within the limit: the answer is then a no.
    quiet: a held key repeats every 33 to 40 ms, and gaps of 70 to 80 ms were measured, so 50 ms took a held key for
    released; 150 ms is not noticed before a question.
    A paste whose start mark is among them (or `pasting`: the caller has read it) is dropped up to its end mark,
    however slow and long (PASTE_QUIET).
    taken: a bytearray that gets what is dropped, for a caller that must not lose all of it (the call window)."""
    old = None
    try:
        fd = sys.stdin.fileno() if fd is None else fd
        old = termios.tcgetattr(fd)
        attrs = termios.tcgetattr(fd)
        attrs[3] &= ~(termios.ICANON | termios.ECHO)   # (in line mode an unfinished line is not seen waiting)
        attrs[6][termios.VMIN], attrs[6][termios.VTIME] = 1, 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)   # (nothing flushed unread: a paste's start mark is seen)
        end = time.monotonic() + limit
        tail = b""
        while select.select([fd], [], [], PASTE_QUIET if pasting else quiet)[0]:
            if time.monotonic() > end and not pasting:
                return False
            got = os.read(fd, 1024)
            if not got:
                break
            if taken is not None:
                taken += got
            pasting = pasting_after(pasting, tail + got)
            tail = (tail + got)[-5:]
            if pasting:
                end = time.monotonic() + limit
        return True
    except NOT_A_TERMINAL:
        return True   # (nothing typed or pasted comes this way: a pipe, a test)
    finally:
        if old is not None:
            try:
                termios.tcsetattr(fd, termios.TCSAFLUSH if taken is None else termios.TCSANOW, old)
            except NOT_A_TERMINAL:
                pass


def _susp(fd, char):
    attrs = termios.tcgetattr(fd)
    attrs[6][termios.VSUSP] = char
    termios.tcsetattr(fd, termios.TCSANOW, attrs)


def mark_pastes(readline):
    """Python's readline (the module, imported by the caller with INPUTRC set) asks the terminal to say what is a
    paste, so a pasted line break ends nothing: the line waits for Enter. Python's module turns this off each time it
    reads the init file (its own prompt cannot take it), so the line of /etc/osyr/inputrc is not enough for input().
    Not on a terminal that knows no escape sequences (TERM dumb or unset): it would show them."""
    if os.environ.get("TERM", "dumb") in ("dumb", ""):
        return
    try:
        readline.parse_and_bind("set enable-bracketed-paste on")
    except (OSError, ValueError, AttributeError):
        pass


def readline_keys(again=None):
    """Ctrl+Z undoes and Ctrl+Y redoes in every line read with input() from now on. Raises OSError, AttributeError or
    ValueError when this Python's readline cannot take them (the caller says so in its log; /etc/osyr/inputrc still
    gives the undo).
    again: {exception class: signal}. A signal's handler may raise its exception while one of these two functions
    runs, where Python can only drop it: the signal is sent once more, a moment later, so it is not lost."""
    os.environ["INPUTRC"] = "/etc/osyr/inputrc"   # (never the home's: tests/inputrc_cases.py)
    import readline
    if (getattr(readline, "backend", None) or "readline") != "readline":
        raise ValueError("not GNU readline")
    mark_pastes(readline)
    lib = ctypes.CDLL("libreadline.so.8")   # (the one Python's module has loaded already)
    func = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_int, ctypes.c_int)
    line = ctypes.c_char_p.in_dll(lib, "rl_line_buffer")
    point, end = ctypes.c_int.in_dll(lib, "rl_point"), ctypes.c_int.in_dll(lib, "rl_end")
    lib.rl_insert_text.argtypes = [ctypes.c_char_p]
    lib.rl_undo_command.argtypes = lib.rl_delete_text.argtypes = [ctypes.c_int, ctypes.c_int]
    lib.rl_add_defun.argtypes = [ctypes.c_char_p, func, ctypes.c_int]
    redone, left = [], [None]   # (line, cursor) before each undo; the line the last undo or redo left

    def undo(count, key):
        was = (line.value, point.value)
        lib.rl_undo_command(1, key)
        if line.value != was[0]:
            if was[0] != left[0]:
                redone.clear()
            redone.append(was)
            left[0] = line.value
        return 0

    def redo(count, key):
        if redone and line.value == left[0]:
            text, at = redone.pop()
            lib.rl_begin_undo_group()
            lib.rl_delete_text(0, end.value)
            point.value = 0
            lib.rl_insert_text(text)
            lib.rl_end_undo_group()
            point.value = at
            left[0] = text
        return 0

    def kept(fn):
        def run(count, key):
            try:
                return fn(count, key)
            except BaseException as e:  # noqa: BLE001 (it cannot go through readline)
                sig = next((s for c, s in (again or {}).items() if isinstance(e, c)), None)
                if sig is not None:
                    threading.Timer(0.05, signal.pthread_kill, (threading.main_thread().ident, sig)).start()
                return 0
        return func(run)

    for name, fn, key in ((b"osyr-undo", undo, UNDO), (b"osyr-redo", redo, REDO)):
        call = kept(fn)
        _KEPT.append(call)
        lib.rl_add_defun(name, call, ord(key))
