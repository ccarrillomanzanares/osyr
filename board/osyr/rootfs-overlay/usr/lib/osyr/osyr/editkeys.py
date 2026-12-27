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
# ...and at most this long after its start mark, whatever arrives: every byte restarts the silence, so keys pressed
# after a lost end mark would never count. A real paste is over well before; what comes later is typed keys.
PASTE_MAX = 6.0
PASTE_LATE = "[the paste did not end: it was not taken; what you type counts now]"
# The silence fresh() takes for "no key is held". It must be longer than the keyboard's repeat delay (repeat_delay 300
# in etc/sway/config; the console's is 250 ms): a key pressed just before a question and still held says nothing until
# its first repeat. 50 ms more for a terminal that is late. osyr-diag's drop_waiting has the same number.
QUIET = 0.35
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


class Paste:
    """A paste being waited out: from its start mark to its end mark, or until PASTE_QUIET with no byte or PASTE_MAX
    since the start (then `late` is set, and the person is told)."""

    def __init__(self):
        self.open, self.late = False, False
        self.began = self.last = 0.0
        self.tail = b""

    def begin(self):
        self.open = True
        self.began = self.last = time.monotonic()

    def end(self):
        self.open, self.tail = False, b""

    def see(self, data):
        """Follows the marks in bytes as they were read."""
        data = self.tail + data
        start, end = data.rfind(PASTE_START), data.rfind(PASTE_END)
        self.tail = data[-5:]   # (a mark cut by the read; too short to hold a whole one, which would count twice)
        self.last = time.monotonic()
        if start > end:
            self.begin()
        elif end > start:
            self.open = False

    def left(self):
        """Seconds it is still waited for."""
        return max(0.0, min(self.last + PASTE_QUIET, self.began + PASTE_MAX) - time.monotonic())

    def expired(self):
        """True once, when an open paste's time is over."""
        if self.open and self.left() <= 0:
            self.open, self.late, self.tail = False, True, b""
            return True
        return False


def fresh(fd=None, quiet=QUIET, limit=5.0, taken=None, paste=None):
    """Just before a question: drops the keys and the pasted text that are waiting, and what is still coming of a long
    paste, until the terminal is quiet. False when it does not stop within the limit: the answer is then a no.
    quiet: see QUIET (a held key then repeats every 33 to 40 ms, with gaps of 70 to 80 ms measured).
    A paste whose start mark is among them is dropped up to its end mark, or until its time is over (Paste). paste: the
    caller's, which may be open already; the caller then says when it ended by time (paste.late), else this does.
    Ctrl+C stops the wait as it stops anything else.
    taken: a bytearray that gets what is dropped, for a caller that must not lose all of it (the call window)."""
    old = None
    own = paste is None
    paste = paste or Paste()
    try:
        fd = sys.stdin.fileno() if fd is None else fd
        old = termios.tcgetattr(fd)
        attrs = termios.tcgetattr(fd)
        attrs[3] &= ~(termios.ICANON | termios.ECHO)   # (in line mode an unfinished line is not seen waiting)
        attrs[6][termios.VMIN], attrs[6][termios.VTIME] = 1, 0
        termios.tcsetattr(fd, termios.TCSANOW, attrs)   # (nothing flushed unread: a paste's start mark is seen)
        end = time.monotonic() + limit
        while not paste.expired():
            if not select.select([fd], [], [], paste.left() if paste.open else quiet)[0]:
                if paste.open:
                    continue
                break
            if time.monotonic() > end and not paste.open:
                return False
            got = os.read(fd, 1024)
            if not got:
                break
            if paste.open and got == b"\x03":   # (a terminal that does not make it a signal: the call window's)
                raise KeyboardInterrupt
            if taken is not None:
                taken += got
            paste.see(got)
            if paste.open:
                end = time.monotonic() + limit
        if own and paste.late:
            try:
                os.write(fd, f"\r\n{PASTE_LATE}\r\n".encode())
            except OSError:
                print(PASTE_LATE, file=sys.stderr)
        return True
    except NOT_A_TERMINAL:
        return True   # (nothing typed or pasted comes this way: a pipe, a test)
    finally:
        if old is not None:
            try:   # (after a paste that ended by time, what waits is the person's: not flushed)
                how = termios.TCSAFLUSH if taken is None and not paste.late else termios.TCSANOW
                termios.tcsetattr(fd, how, old)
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
