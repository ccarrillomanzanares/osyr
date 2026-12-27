#!/usr/bin/env python3
"""OSYR — the same editing keys everywhere: Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+Z, Ctrl+Y (no root, no image, no screen).

Usage: tests/editkeys_cases.py     prints the cases that fail; exit code 1 if any.
Real terminals (pty): bash with /usr/share/osyr/edit-keys.bash (undo, redo, and Ctrl+Z still suspending a running
program), a line read as the chat reads it (osyr/editkeys.py), the typing and pasting during a turn (chatline.TypeAhead),
the questions that approve something (what was typed or pasted before never answers them), and the
floating prompt's editor. The osyr commands' and osyr-diag's questions follow the same rule. Read from the files: foot.ini's keys and the patches of foot and wmenu, which must apply to
the pinned sources when their downloads are here. Not here: the keys on a real desktop, foot and wmenu compiled.
"""
import contextlib
import glob
import importlib.machinery
import importlib.util
import io
import itertools
import json
import os
import pty
import re
import select
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import tty
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import termios
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
KEYS = os.path.join(OVERLAY, "usr", "share", "osyr", "edit-keys.bash")
TMP = tempfile.mkdtemp(prefix="osyr-editkeys-")
sys.path.insert(0, LIB)
from osyr import chatline, editkeys  # noqa: E402

names, failed = [], []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        failed.append(name)
        print(f"FAIL {name}: {str(detail)[-900:]}")


def text(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


class Term:
    """A program on a terminal of its own: send keys, wait for what it prints."""

    def __init__(self, argv, env=None):
        self.out = b""
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            e = {"PATH": os.environ["PATH"], "HOME": TMP, "TERM": "xterm", "LC_ALL": "C.UTF-8", **(env or {})}
            os.execvpe(argv[0], argv, e)

    def read(self, secs):
        if select.select([self.fd], [], [], secs)[0]:
            try:
                self.out += os.read(self.fd, 65536)
            except OSError:
                return False
        return True

    def wait(self, what, secs=15):
        end = time.time() + secs
        while what not in self.out and time.time() < end:
            if not self.read(0.1):
                break
        ok = what in self.out
        self.seen, self.out = self.out, self.out.split(what, 1)[1] if ok else self.out
        return ok

    def quiet(self, secs=0.3):
        while select.select([self.fd], [], [], secs)[0] and self.read(0):
            pass

    def keys(self, *keys):
        for k in keys:
            os.write(self.fd, k)
            self.quiet(0.15)

    def end(self):
        try:
            os.kill(self.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.waitpid(self.pid, 0)
        os.close(self.fd)


Z, Y = b"\x1a", b"\x19"


def shell_cases():
    rc = os.path.join(TMP, "rc")
    with open(rc, "w") as fh:
        fh.write(f'PS1="ready> "\n. {KEYS}\n. {KEYS}\n')   # (twice: a nested read changes nothing)
    t = Term(["bash", "--noprofile", "--rcfile", rc, "-i"])
    check("shell-starts", t.wait(b"ready> "), t.out)
    t.quiet()

    def line(*keys):
        """What a line typed with these keys runs as."""
        t.keys(*keys)
        t.out = b""
        t.keys(b"\r")
        t.wait(b"ready> ")
        t.quiet()
        return "|".join(g.decode() for g in re.findall(rb"\[got:(.*?)\]", t.seen))   # (one for each word)

    show = b"printf '[got:%s]\\n' "
    check("shell-undo", line(show, b"one", b"\x17", Z) == "one", t.seen)              # Ctrl+W, then undo
    check("shell-undo-redo", line(show, b"one two", b"\x17", Z, Y) == "one", t.seen)
    check("shell-redo-two", line(show, b"a b c", b"\x17", b"\x17", Z, Z, Y, Y) == "a", t.seen)
    check("shell-undo-after-redo", line(show, b"a b", b"\x17", Z, Y, Z) == "a|b", t.seen)
    check("shell-redo-only-while-as-left", line(show, b"x y", b"\x17", Z, b"z", Y) == "x|yz", t.seen)
    t.keys(b"echo gone", b"\x15", Y, Y)
    check("shell-redo-with-nothing", line(show + b"ok") == "ok", t.seen)
    check("shell-undo-accents", line(show, "'año ñu'".encode(), b"\x17", Z, Y, Z) == "año ñu", t.seen)
    # Ctrl+Z on a running program still suspends it, and fg brings it back; Ctrl+C stops it
    t.keys(b"sleep 60\r")
    t.keys(Z)
    check("shell-running-program-suspends", t.wait(b"Stopped"), t.out)
    t.wait(b"ready> ")
    check("shell-prompt-after-suspend", line(show, b"one", b"\x17", Z) == "one", t.seen)
    t.keys(b"fg\r")
    t.keys(Z)
    check("shell-fg-suspends-again", t.wait(b"Stopped"), t.out)
    t.keys(b"fg\r", b"\x03")
    t.wait(b"ready> ")
    check("shell-interrupt", line(show + b"$(jobs | wc -l)") == "0", t.seen)
    t.keys(b"stty -a | tr ';' '\\n' | sed -n 's/^ susp = /[susp]/p'\r")
    check("shell-program-sees-suspend-key", t.wait(b"[susp]^Z"), t.out)
    # A pasted text with a line break waits for Enter (bracketed paste)
    t.quiet()
    t.out = b""
    t.keys(b"\r")
    check("shell-asks-for-bracketed-paste", t.wait(b"\x1b[?2004h"), t.out)
    t.quiet()
    t.keys(b"\x1b[200~echo pas''ted1\necho pas''ted2\n\x1b[201~")
    check("shell-paste-does-not-run", b"pasted1" not in t.out, t.out)
    t.keys(b"\r")
    check("shell-paste-runs-on-enter", t.wait(b"pasted1") and t.wait(b"pasted2"), t.out)
    t.end()
    skel = text("board/osyr/rootfs-overlay/usr/share/osyr/skel/.bashrc")
    check("shell-bashrc-reads-it", "[ -r /usr/share/osyr/edit-keys.bash ] && . /usr/share/osyr/edit-keys.bash" in skel)
    from osyr import box
    box.EDIT_KEYS = KEYS
    with_keys = box.shell_rc()
    box.EDIT_KEYS = os.path.join(TMP, "none")
    check("shell-box-gets-it", with_keys == box.BOX_RC + "\n" + open(KEYS, encoding="utf-8").read()
          and box.shell_rc() == box.BOX_RC)
    # Every interactive shell reads it from /etc (bash's patch), before a ~/.bashrc of the person's own
    etc = os.path.join(TMP, "etc-first")
    for f in ("etc/bash.bashrc", "etc/profile.d/osyr-keys.sh"):
        check(f"shell-{os.path.basename(f)}", ". /usr/share/osyr/edit-keys.bash" in text("board/osyr/rootfs-overlay", f))
    check("shell-inputrc-everywhere", "\nset enable-bracketed-paste on\n" in text("board/osyr/rootfs-overlay/etc/inputrc")
          and "\nBR2_PACKAGE_READLINE_BRACKETED_PASTE=y\n" in text("configs/osyr_x86_64_defconfig")
          and "BASH_POST_PATCH_HOOKS += BASH_OSYR_SYSTEM_BASHRC" in text("external.mk")
          and '+#define SYS_BASHRC "/etc/bash.bashrc"' in text("board/osyr/patches/bash/0001-system-bashrc.patch"))
    with open(etc, "w") as fh:
        fh.write(f'. {KEYS}\nPS1="ready> "\nPROMPT_COMMAND="echo [mine]"\nPS0="[ps0]"\n'
                 f'trap "echo \'[bye it\'\\\'\'s \'\\$?]" EXIT\n. {KEYS}\n')
    # left with Ctrl+D, in a shell that does not have the keys: its suspend key is back, and the person's trap ran
    t = Term(["bash", "--noprofile", "--norc", "-i"], {"PS1": "outer> "})
    t.wait(b"outer> ")
    t.keys(f"bash --noprofile --rcfile {etc} -i\r".encode())
    check("shell-own-bashrc-prompt-command", t.wait(b"[mine]") and t.wait(b"ready> "), t.out)
    t.quiet()
    check("shell-own-bashrc-keeps-the-keys", line(show, b"one", b"\x17", Z) == "one" and b"[ps0]" in t.seen, t.seen)
    t.keys(b"(exit 7)\r")
    t.wait(b"ready> ")
    t.quiet()
    t.keys(b"\x04")
    check("shell-own-exit-trap-still-runs", t.wait(b"[bye it's 7]"), t.out)
    t.wait(b"outer> ")
    t.keys(b"stty -a | tr ';' '\\n' | sed -n 's/^ susp = /[susp]/p'\r")
    check("shell-ctrl-d-gives-the-suspend-key-back", t.wait(b"[susp]^Z"), t.out)
    t.end()
    # vi's keys, and a ~/.inputrc that turns it off: a paste waits for Enter all the same
    vi, own = os.path.join(TMP, "vi"), os.path.join(TMP, "own-inputrc")
    with open(own, "w") as fh:
        fh.write("set enable-bracketed-paste off\n")
    with open(vi, "w") as fh:
        fh.write(f'set -o vi\nPS1="ready> "\n. {KEYS}\n')
    t = Term(["bash", "--noprofile", "--rcfile", vi, "-i"], {"INPUTRC": own})
    check("shell-vi-asks-for-bracketed-paste", t.wait(b"\x1b[?2004h") and t.wait(b"ready> "), t.out)
    t.keys(b"\x1b[200~echo pas''ted\n\x1b[201~")
    check("shell-vi-paste-does-not-run", b"\npasted" not in t.out, t.out)
    t.end()
    # not interactive: nothing at all
    p = subprocess.run(["bash", "-c", f". {KEYS}; declare -p PROMPT_COMMAND __osyr_keys"], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True)
    check("shell-script-untouched", p.returncode != 0 and "declare" not in p.stdout, p.stdout)


CHILD = r'''
import os, sys, signal
os.environ["INPUTRC"] = {rc!r}
import readline
sys.path.insert(0, {lib!r})
from osyr import editkeys
class Voice(Exception): pass
def h(*_):
    raise Voice
signal.signal(signal.SIGUSR1, h)
if {redo}:
    editkeys.readline_keys({{Voice: signal.SIGUSR1}})
print("ready")
while True:
    try:
        with editkeys.no_suspend():
            s = input("q> ")
        print("[got:" + s + "]")
    except Voice:
        print("[voice]")
'''


def chat_cases():
    inputrc = os.path.join(OVERLAY, "etc", "osyr", "inputrc")
    check("chat-inputrc-undo", '"\\C-z": undo' in text("board/osyr/rootfs-overlay/etc/osyr/inputrc"))
    import readline
    if (getattr(readline, "backend", None) or "readline") != "readline":
        print("SKIP chat's prompt: this Python has no GNU readline")
        return
    for redo in (True, False):
        path = os.path.join(TMP, f"child{redo}.py")
        with open(path, "w") as fh:
            fh.write(CHILD.format(rc=inputrc, lib=LIB, redo=redo))
        t = Term([os.environ.get("OSYR_TEST_PYTHON") or sys.executable, "-B", path])
        check(f"chat-starts-{redo}", t.wait(b"q> "), t.out)

        def line(*keys):
            t.keys(*keys)
            t.keys(b"\r")
            ok = t.wait(b"]")
            got = re.findall(rb"\[got:(.*)\]", t.seen)
            t.wait(b"q> ")
            return got[-1].decode() if ok and got else ""
        check(f"chat-undo-{redo}", line(b"one two", b"\x17", Z) == "one two", t.seen)
        if redo:
            check("chat-redo", line(b"a b c", b"\x17", b"\x17", Z, Z, Y) == "a b ", t.seen)
            check("chat-undo-after-redo", line(b"a b", b"\x17", Z, Y, Z) == "a b", t.seen)
            got = line("año b".encode(), b"\x01", b"\x0b", Z, Y, Z, b"X")
            check("chat-undo-redo-accents", got == "año bX", got)
            check("chat-redo-only-while-as-left", line(b"x y", b"\x17", Z, b"z", Y) == "x yz", t.seen)
            check("chat-redo-with-nothing", line(b"ok", Y, Y) == "ok", t.seen)
            t.keys(b"\x1b[200~one\ntwo\n\x1b[201~")
            check("chat-paste-waits-for-enter", b"[got:" not in t.out, t.out)
            t.keys(b"\r")
            check("chat-paste-is-one-message", t.wait(b"[got:one\r\ntwo"), t.out)
            t.wait(b"q> ")
            os.kill(t.pid, signal.SIGUSR1)
            check("chat-signal-wakes-the-prompt", t.wait(b"[voice]") and t.wait(b"q> "), t.out)
        t.end()
    chat = text("board/osyr/rootfs-overlay/usr/bin/osyr-chat")
    check("chat-uses-them", "editkeys.readline_keys({VoiceInput: signal.SIGUSR1, TalkKey: signal.SIGUSR2" in chat
          and chat.count("with editkeys.no_suspend():") == 2 and "\n        edit_keys()\n" in chat)
    # the terminal's suspend key is put back
    m, s = pty.openpty()
    before = termios.tcgetattr(s)[6][termios.VSUSP]
    with editkeys.no_suspend(s):
        inside = termios.tcgetattr(s)[6][termios.VSUSP]
    check("suspend-key-off-and-back", before == b"\x1a" and inside == b"\0"
          and termios.tcgetattr(s)[6][termios.VSUSP] == before, (before, inside))
    try:
        with editkeys.no_suspend(s):
            raise KeyboardInterrupt
    except KeyboardInterrupt:
        pass
    check("suspend-key-back-after-an-interrupt", termios.tcgetattr(s)[6][termios.VSUSP] == before)
    os.close(m)
    os.close(s)
    with editkeys.no_suspend(os.open(os.devnull, os.O_RDONLY)):
        pass   # (not a terminal: nothing happens)


def turn_cases():
    h = editkeys.History()
    h.changed("", letter=True)
    h.changed("a", letter=True)
    check("history-letters-together", h.undo("ab") == "" and h.redo("") == "ab" and h.redo("ab") == "ab")
    h.undo("ab")
    h.changed("")
    check("history-new-change-drops-redo", h.redo("x") == "x")
    ta = chatline.TypeAhead(lambda line: None, fd=0)
    ta.BURST = 0
    ta.feed(b"hello wor")
    ta.feed(b"\x15")
    ta.feed(Z)
    check("turn-undo", ta.buf == "hello wor", ta.buf)
    ta.feed(Z)
    check("turn-undo-word", ta.buf == "hello ", ta.buf)
    ta.feed(Y)
    check("turn-redo", ta.buf == "hello wor", ta.buf)
    got = ta.feed(b"ld") + ta.feed(b"\r")
    ta.feed(Z)
    check("turn-sent-line-does-not-come-back", got == ["hello world"] and ta.buf == "", (got, ta.buf))


PASTES = {"marked": b"\x1b[200~/stop\nrm it\r\nyes\n\x1b[201~", "unmarked": b"/stop\nrm it\r\nyes\n",
          "unmarked-one-line": b"/stop\n", "marked-one-line": b"\x1b[200~/stop\r\x1b[201~",
          "long": b"/stop\n" + b"word word\n" * 400}


def paste_cases():
    """A paste during a turn sends nothing and runs nothing; the Enter pressed after it does."""
    for name, data in PASTES.items():
        m, s = pty.openpty()
        got = []
        ta = chatline.TypeAhead(got.append, fd=s)
        ta.start()
        for i in range(0, len(data), 700):   # (as a terminal hands over a long one)
            os.write(m, data[i:i + 700])
        time.sleep(0.4)
        before, line = list(got), ta.buf
        want = " ".join(re.sub(rb"\x1b\[20[01]~", b"", data).decode().split())
        check(f"turn-paste-{name}-sends-nothing", before == [] and line.strip() == want, (before, line[:80], len(line)))
        os.write(m, b"\r")
        time.sleep(0.2)
        check(f"turn-paste-{name}-enter-sends-it", len(got) == 1 and got[0].strip() == want, got)
        ta.stop()
        out = b""
        while select.select([m], [], [], 0.1)[0]:
            out += os.read(m, 4096)
        check(f"turn-paste-{name}-mode-on-and-off", out == b"\x1b[?2004h\x1b[?2004l", out)
        os.close(m)
        os.close(s)
    # a control character in a paste is no key; the marks may be cut between two reads
    ta = chatline.TypeAhead(lambda line: None, fd=0)
    for part in (b"\x1b[20", b"0~one\x15\x7f\x17two", b"\r", b"\x1b[2", b"01~"):
        ta.feed(part)
    check("turn-paste-controls-and-cut-marks", ta.buf == "onetwo " and not ta.pasting, (ta.buf, ta.pasting))
    ta.feed(Z)
    check("turn-paste-is-one-undo", ta.buf == "", ta.buf)
    # the turn ends, or a question comes, in the middle of a paste: its rest goes with it, not to who reads next
    for how in ("stop", "paused"):
        m, s = pty.openpty()
        got = []
        ta = chatline.TypeAhead(got.append, fd=s)
        ta.start()
        os.write(m, b"\x1b[200~first\n")
        time.sleep(0.2)
        threading.Timer(0.1, os.write, (m, b"y\n\x1b[201~")).start()
        if how == "stop":
            left = ta.stop()
        else:
            with ta.paused():
                left = ta.buf
        waiting = editkeys.select.select([s], [], [], 0.2)[0]
        check(f"turn-{how}-in-a-paste", got == [] and left == "first y " and not waiting, (got, left, waiting))
        ta.stop()
        os.close(m)
        os.close(s)


ASKER = r'''
import importlib.machinery, importlib.util, sys, time
sys.path.insert(0, {lib!r})
loader = importlib.machinery.SourceFileLoader("osyr_chat", {chat!r})
chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
loader.exec_module(chat)
chat.dbg = lambda *a, **k: None
ran = []
chat.on_typed_line = lambda line: ran.append(line)
for how in ("plain", "turn"):
    for fn in (chat._ask_yes, chat._ask):
        ctx = chat.during_turn() if how == "turn" else chat.contextlib.nullcontext()
        with ctx:
            print("[now]", flush=True)
            time.sleep(0.8)
            r = fn("Remove it?")
        print(f"[answer:{{r}}:{{ran}}]", flush=True)
        chat.PREFILL.clear()
print("[now]", flush=True)
time.sleep(0.8)
print("[line:" + repr(chat.typed_line()) + "]", flush=True)
'''


class HeldKey:
    """A key held down, its gaps on a clock of the test's own: while it is in use, editkeys' clock and its wait for
    the terminal are these (the terminal and what is read from it are real). A busy machine widens no gap: with a
    thread and real sleeps, one late wake of 60 ms looked like the key let go."""

    def __init__(self, master, *gaps, first=None, key=b"y"):
        self.master, self.gaps, self.key = master, itertools.cycle(gaps), key
        self.now = self.sent = 0
        self.due = next(self.gaps) if first is None else first   # (first: a keyboard's repeat delay)

    def monotonic(self):
        return self.now

    def select(self, r, w, x, timeout):
        waiting = select.select(r, w, x, 0)
        if waiting[0]:   # (what is there already takes no time)
            return waiting
        if self.due - self.now > timeout:
            self.now += timeout
            return select.select(r, w, x, 0)
        self.now = max(self.now, self.due)
        os.write(self.master, self.key)
        self.sent += 1
        self.due = self.now + next(self.gaps)
        return select.select(r, w, x, 10)   # (until the terminal has it)

    def __enter__(self):
        self.real = editkeys.select, editkeys.time
        editkeys.select = types.SimpleNamespace(select=self.select)
        editkeys.time = types.SimpleNamespace(monotonic=self.monotonic)
        return self

    def __exit__(self, *exc):
        editkeys.select, editkeys.time = self.real


def question_cases():
    """What waits when the chat asks never answers: only the key pressed after the question is on the screen."""
    path = os.path.join(TMP, "asker.py")
    with open(path, "w") as fh:
        fh.write(ASKER.format(lib=LIB, chat=os.path.join(OVERLAY, "usr", "bin", "osyr-chat")))
    for name, data in (("typed", b"y\r"), ("half", b"y"), ("pasted", b"\x1b[200~y\n\x1b[201~"), ("lines", b"y\ny\ny\n")):
        t = Term([sys.executable, "-B", path], {"OSYR_LANG": "en"})
        for how in ("plain-yes", "plain-ask", "turn-yes", "turn-ask"):
            ok = t.wait(b"[now]", 30)
            t.keys(data)
            ok = ok and t.wait(b"Remove it? [y/N] ")
            t.quiet()
            if name == "typed":   # (the terminal is asked to mark pastes: without it "pasted" above proves nothing)
                check(f"question-asks-for-paste-marks-{how}", b"\x1b[?2004h" in t.seen, t.seen[-300:])
            waited = b"[answer:" not in t.out
            t.keys(b"\r")
            t.wait(b"]\r\n")
            said = re.findall(rb"\[answer:(.*)", t.seen)
            no = b"('no', '')" if how.endswith("ask") else b"False"
            check(f"question-{name}-{how}", ok and waited and said and said[-1].startswith(no + b":[]]"), (ok, waited, t.seen))
        # at the chat's prompt: what waited is in the line, and it is sent by Enter only
        t.wait(b"[now]")
        t.keys(data)
        t.wait(b"> ")
        t.quiet()
        if name == "typed":
            check("prompt-asks-for-paste-marks", b"\x1b[?2004h> " in t.seen[-200:], t.seen[-300:])
        waited = b"[line:" not in t.out
        t.keys(b"!", b"\r")
        ok = t.wait(b"[line:'y")
        check(f"prompt-{name}-waits-for-enter", waited and ok and t.wait(b"!']"), (waited, t.seen, t.out))
        t.end()
    # and a yes pressed after the question is a yes
    t = Term([sys.executable, "-B", path])
    t.wait(b"[now]", 30)
    t.wait(b"Remove it? [y/N] ")
    t.quiet()
    t.keys(b"y", b"\r")
    check("question-answered-after", t.wait(b"[answer:True:"), t.out)
    t.end()
    # keys that do not stop coming: a no
    m, s = pty.openpty()
    was = termios.tcgetattr(s)
    with HeldKey(m, 0.02) as key:
        held = editkeys.fresh(s, limit=0.5)
    check("question-held-key-is-a-no", held is False and key.sent >= 25 and termios.tcgetattr(s) == was
          and editkeys.fresh(s) is True, (held, key.sent))
    os.close(m)
    os.close(s)
    with open(os.devnull) as fh:
        check("question-without-a-terminal", editkeys.fresh(fh.fileno()) is True)
    chat = text("board/osyr/rootfs-overlay/usr/bin/osyr-chat")
    asks = [ln.strip() for ln in chat.splitlines() if re.search(r"(?<![\w.])input\([^)]", ln)]
    check("question-only-typed-answer-reads", len(asks) == 3 and "return input(prompt).strip()" in asks, asks)


def command_cases():
    """The questions of the osyr commands (yesno.typed) and of osyr-diag (sh): the same rule."""
    py, sh = os.path.join(TMP, "typed.py"), os.path.join(TMP, "typed.sh")
    with open(py, "w") as fh:
        fh.write(f"import sys, time\nsys.path.insert(0, {LIB!r})\nfrom osyr import yesno\nwhile True:\n"
                 "    print('[now]', flush=True)\n    time.sleep(0.6)\n"
                 "    print('[got:' + repr(yesno.typed('Go on? [y/N] ')) + ']', flush=True)\n")
    diag = text("board/osyr/rootfs-overlay/usr/bin/osyr-diag")
    funcs = diag[diag.index("drop_waiting() {"):diag.index("# --- What happened, in the person")]
    with open(sh, "w") as fh:
        fh.write(funcs + "while :; do echo '[now]'; sleep 0.6; drop_waiting; printf 'Go on? [y/N] '; read_answer; "
                 "echo \"[got:'$ans']\"; done\n")
    check("command-diag-questions", diag.count("\n    drop_waiting\n") + diag.count("        drop_waiting\n") == 4
          and len(re.findall(r"^\s*read_answer$", diag, re.M)) == 4 and diag.count("read -r ans") == 1)
    for name, argv in (("osyr", [os.environ.get("OSYR_TEST_PYTHON") or sys.executable, "-B", py]),
                       ("diag", ["bash", "--posix", sh])):
        t = Term(argv)
        for what, before, after, want in (("waiting", b"y\ny\n", b"", b"''"), ("half", b"y", b"", b"''"),
                                          ("pasted-before", b"\x1b[200~y\n\x1b[201~", b"n", b"'n'"),
                                          ("pasted-at-it", b"", b"\x1b[200~y\n\x1b[201~", None), ("yes", b"", b"y", b"'y'")):
            t.wait(b"[now]", 20)
            if before:
                t.keys(before)
            asked = t.wait(b"Go on? [y/N] ")
            t.quiet()
            if after:
                t.keys(after)
            waited = b"[got:" not in t.out
            t.keys(b"\r")
            t.wait(b"]\r\n")
            got = re.findall(rb"\[got:(.*)", t.seen, re.S)
            check(f"command-{name}-{what}", asked and waited and got and (want is None or got[-1].startswith(want + b"]")),
                  (asked, waited, t.seen))
        t.end()
    # no command reads a [y/N] with a bare input()
    bare = []
    for path in glob.glob(os.path.join(LIB, "osyr", "**", "*.py"), recursive=True):
        with open(path, encoding="utf-8") as fh:
            bare += [f"{os.path.relpath(path, LIB)}:{n}" for n, ln in enumerate(fh, 1)
                     if re.search(r"(?<![\w.`])input\((?!\))", ln) and not path.endswith("yesno.py")]
    check("command-no-bare-input", not bare, bare)


PROMPTER = r"""
import importlib.machinery, importlib.util, sys, time
sys.path.insert(0, {lib!r})
def load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), {bin!r} + "/" + name)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    sys.dont_write_bytecode = True
    loader.exec_module(mod)
    return mod
who = sys.argv[1]
mod = load("osyr-firstboot" if who == "firstboot" else "osyr-hwtest")
ask = {{"firstboot": lambda: mod.ask("Go? [y/N] "), "hwtest": lambda: mod.ask("Go?"),
       "hwtest-enter": lambda: mod.wait_enter("Go?")}}[who]
print("[now]", flush=True)
time.sleep(0.6)
print("[got:" + repr(ask()) + "]", flush=True)
"""

WINDOW = r"""
import json, os, sys
sys.path.insert(0, {lib!r})
from osyr.call import group, privatecli as pc
from osyr import editkeys
if os.environ.get("OSYR_TEST_PASTE"):
    editkeys.PASTE_QUIET, editkeys.PASTE_MAX = map(float, os.environ["OSYR_TEST_PASTE"].split(","))
pc.store.read_private = lambda run=None: json.load(open({state!r}))
pc.pv.private_pid = lambda run=None: 1
pc.pv.verify_token = lambda *a: "t"
pc.pv.request = lambda op, run=None, **k: print("[request:" + " ".join([op] + [str(k[x]) for x in ("knock", "slot", "target")
                                                                               if x in k]) + "]", flush=True)
group.op_token = lambda *a: "t"
group.render = lambda s: ("lobby " + ",".join(k["knock"] for k in s["group"]["lobby"]) + " [members "
                          + ",".join(m["name"] for m in s["group"]["members"]) + "]")
if {boom!r} and os.path.exists({boom!r}):
    def bad(*a, **k):
        raise RuntimeError("boom")
    pc.window_line = bad
pc.pv.list_windows = lambda: [{{"id": 7, "title": "Editor"}}]
pc.pv.video_token = lambda *a: "t"
import signal, termios
before = termios.tcgetattr(0)
try:
    pc.window_main()
finally:
    print("[left:" + str(termios.tcgetattr(0) == before) + "]", flush=True)
"""


def prompt_cases():
    """osyr-firstboot, osyr-hwtest, the start-up window and the call window: what waited answers no question."""
    path = os.path.join(TMP, "prompter.py")
    with open(path, "w") as fh:
        fh.write(PROMPTER.format(lib=LIB, bin=os.path.join(OVERLAY, "usr", "bin")))
    for name, prompt, stale, want in (("firstboot", b"Go? [y/N] ", b"y\ny\n", b"''"),
                                      ("hwtest", b"skip] ", b"y\ny\n", b"None"),
                                      ("hwtest-enter", b"n to skip) ", b"n\n", b"True")):
        t = Term([sys.executable, "-B", path, name])
        ok = t.wait(b"[now]", 30)
        t.keys(stale)
        ok = ok and t.wait(prompt)
        check(f"prompt-{name}-marks-pastes", ok and b"\x1b[?2004h" in t.seen, t.seen)
        t.quiet()
        waited = b"[got:" not in t.out
        t.keys(b"\r")
        t.wait(b"]\r\n")
        check(f"prompt-{name}-drops-what-waited", ok and waited and b"[got:" + want + b"]" in t.seen, (waited, t.seen))
        t.end()
    for f in ("osyr-firstboot", "osyr-hwtest"):
        src = text("board/osyr/rootfs-overlay/usr/bin", f).replace('        return input(prompt)\n', "")  # (no library)
        check(f"{f}-no-bare-input", not re.search(r"(?<![\w.`])input\((?!\))", src))
    hwtest = text("board/osyr/rootfs-overlay/usr/bin/osyr-hwtest")
    check("hwtest-send-stuck-is-a-no", 'osyr-diag now? [Y/n] ", stuck="n")' in hwtest)
    from osyr import yesno
    real, editkeys.fresh = editkeys.fresh, lambda *a, **k: False
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            got = (yesno.typed("?", stuck="n"), yesno.typed("?"))
        check("typed-stuck-answer", got == ("n", ""), got)
    finally:
        editkeys.fresh = real
    console_window_cases()
    password_cases()
    held_key_case()
    disclaimer_case()
    window_cases()


def console_window_cases():
    """The start-up window: nothing pasted before, or at, its question opens a terminal or runs in one."""
    d = os.path.join(TMP, "console")
    os.makedirs(os.path.join(d, "state", "osyr"))
    flag = os.path.join(d, "state", "osyr", "firstboot-done")
    for f, body in (("osyr-chat", "echo '[chat]'; sleep 0.6"), ("osyr-firstboot", "echo '[first]'; sleep 0.6"),
                    ("bash", 'l=; read -r -t 1 l; echo "[BASH:$l]"')):
        with open(os.path.join(d, f), "w") as fh:
            fh.write(f"#!/bin/bash\n{body}\n")
        os.chmod(os.path.join(d, f), 0o755)

    def console():   # (bash in posix mode: what /bin/sh is in the image)
        return Term([shutil.which("bash"), "--posix", os.path.join(LIB, "osyr-console")],
                    {"PATH": d + ":" + os.environ["PATH"], "XDG_STATE_HOME": os.path.join(d, "state")})

    t = console()
    ok = t.wait(b"[first]", 20)
    t.keys(b"rm x\n")
    check("console-unfinished-first-start-drops-what-waited", ok and t.wait(b"[BASH:]"), (t.seen, t.out))
    t.end()
    open(flag, "w").close()
    t = console()
    ok = t.wait(b"[chat]", 20)
    t.keys(b"shell\nrm x\n")
    ok = ok and t.wait(b"> ")
    check("console-marks-pastes", b"\x1b[?2004h" in t.seen, t.seen)
    t.quiet()
    check("console-drops-what-waited", ok and b"[BASH" not in t.out and b"[chat]" not in t.out, (t.seen, t.out))
    t.keys(b"\x1b[200~shell\ncmd\n\x1b[201~")
    t.quiet()
    check("console-paste-at-the-question-waits", b"[BASH" not in t.out and b"[chat]" not in t.out, t.out)
    t.keys(b"\r")
    check("console-paste-is-one-line-not-shell", t.wait(b"[chat]") and b"[BASH" not in t.seen, (t.seen, t.out))
    ok = t.wait(b"> ")
    t.quiet()
    t.keys(b"shell\r")
    check("console-typed-answer", ok and t.wait(b"[BASH:"), t.out)
    t.end()


def password_cases():
    path = os.path.join(TMP, "secret.py")
    with open(path, "w") as fh:
        fh.write(f"import sys, time\nsys.path.insert(0, {LIB!r})\nfrom osyr.term import read_password\n"
                 "print('[now]', flush=True)\ntime.sleep(0.6)\n"
                 "a = read_password('New password: ')\nprint('[one:' + a + ']', flush=True)\n"
                 "b = read_password('Repeat it: ')\nprint('[two:' + b + ']', flush=True)\n")
    t = Term([sys.executable, "-B", path])
    ok = t.wait(b"[now]", 30)
    t.keys(b"stale\nstale\n")
    ok = ok and t.wait(b"New password: ")
    t.quiet()
    check("password-typed-before-is-dropped", ok and b"[one:" not in t.out, t.out)
    t.keys(b"first\nsecond\n")   # two lines at the first prompt: the second does not answer the repeat
    ok = t.wait(b"Repeat it: ")
    t.quiet()
    check("password-one-paste-does-not-answer-both", ok and b"[one:first]" in t.seen and b"[two:" not in t.out,
          (t.seen, t.out))
    t.keys(b"again\r")
    check("password-typed-answer", t.wait(b"[two:again]"), t.out)
    t.end()


def held_key_case():
    """A key held down repeats about every 33 ms, and not evenly: a gap of 90 ms does not end the drop."""
    m, s = pty.openpty()
    with HeldKey(m, 0.033, 0.033, 0.033, 0.033, 0.09) as key:
        held = [editkeys.fresh(s, limit=0.6) for _ in range(3)]
    check("question-held-key-with-jitter-is-a-no", held == [False] * 3 and key.sent >= 36, (held, key.sent))
    # (and the gaps decide it: keys 200 ms apart are not a held key)
    with HeldKey(m, 0.5):
        apart = editkeys.fresh(s, limit=0.6)
    check("question-keys-far-apart-are-not-held", apart is True, apart)
    # Enter pressed just before the question and still held: nothing more until the repeat delay has passed
    delay = int(re.search(r"^\s*repeat_delay\s+(\d+)", text("board/osyr/rootfs-overlay/etc/sway/config"), re.M)[1]) / 1000
    termios.tcflush(s, termios.TCIFLUSH)
    os.write(m, b"\r")
    with HeldKey(m, 0.033, first=delay, key=b"\r") as key:
        late = editkeys.fresh(s, limit=0.6)
    check("question-key-held-since-just-before-is-a-no", late is False and key.sent >= 5, (late, key.sent))
    # every reader's wait is longer than the repeat delay set for the keyboard
    from osyr.passwords import prompt
    diag = re.findall(r"read -r -s -t ([0-9.]+) -n 1 ans", text("board/osyr/rootfs-overlay/usr/bin/osyr-diag"))
    waits = [editkeys.QUIET, *map(float, diag), prompt.SETTLE, prompt.ALONE]
    check("question-waits-exceed-the-repeat-delay", len(diag) == 1 and float(diag[0]) == editkeys.QUIET
          and editkeys.fresh.__defaults__[1] == editkeys.QUIET and min(waits) > delay, (delay, waits))
    os.close(m)
    os.close(s)


def disclaimer_case():
    loader = importlib.machinery.SourceFileLoader("fb_disc", os.path.join(OVERLAY, "usr", "bin", "osyr-firstboot"))
    fb = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    sys.dont_write_bytecode = True
    loader.exec_module(fb)
    fb.say = lambda text, delay=0: print(text)
    real = editkeys.fresh
    quiet = [False, False, True]
    asked = []
    editkeys.fresh = lambda *a, **k: quiet.pop(0)
    fb.yesno.input = lambda prompt="": asked.append(prompt) or ""
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            fb.disclaimer()
    finally:
        editkeys.fresh = real
        del fb.yesno.input
    check("disclaimer-never-passed-while-keys-come", quiet == [] and len(asked) == 1, (quiet, asked))


def window_cases():
    state, path = os.path.join(TMP, "private.json"), os.path.join(TMP, "window.py")
    with open(path, "w") as fh:
        fh.write(WINDOW.format(lib=LIB, state=state, boom=""))

    def put(data):
        with open(state + ".new", "w") as fh:
            json.dump(data, fh)
        os.replace(state + ".new", state)

    def private(code):
        return {"call": {"state": "active", "peer": "Ana", "trust": "new"}, **({"code": [1, 2, 3, 4]} if code else {})}

    def group(lobby, members=("me",)):
        return {"call": {"state": "active", "kind": "group"},
                "group": {"lobby": [{"knock": k} for k in lobby],
                          "members": [{"slot": i, "name": n} for i, n in enumerate(members)]}}

    def window(data):
        put(data)
        t = Term([sys.executable, "-B", path], {"OSYR_LANG": "en", "LANG": "en_US.UTF-8"})
        t.wait(b"\x1b[H", 30)
        return t

    # (name, state before, state after, what the new screen shows, the answer, what it asks for)
    for name, before, after, mark, key, request in (
            ("verify", private(False), private(True), b"Same emoji", b"y", b"[request:verify"),
            ("admit", group([]), group(["k1"]), b"lobby k1 ", b"a", b"[request:admit k1]"),
            ("lobby-shrinks", group(["ana", "bob"]), group(["bob"]), b"lobby bob ", b"a", b"[request:admit bob]"),
            ("lobby-reorders", group(["ana", "bob"]), group(["bob", "ana"]), b"lobby bob,ana ", b"a",
             b"[request:admit bob]"),
            ("remove", group([], ("me", "Ana", "Bob")), group([], ("me", "Bob")), b"members me,Bob]", b"r 2",
             b"[request:remove 1]")):
        t = window(before)
        t.keys(key, b"\r")   # before the question (verify, admit) or to what was there: not what is looked at
        t.quiet()
        t.out = b""
        t.keys(key)          # half typed when the screen changes
        time.sleep(0.3)
        put(after)
        ok = t.wait(mark)
        t.keys(b"\r")
        t.quiet(1.5)
        half = b"[request:" in t.out
        t.keys(key, b"\r")
        check(f"window-{name}-only-answers-what-is-shown", ok and not half and t.wait(request), (ok, half, t.seen, t.out))
        t.end()
    # hang up and mute typed as a question arrives are not lost
    for name, before, after, mark in (("private", private(False), private(True), b"Same emoji"),
                                      ("group", group([]), group(["k1"]), b"lobby k1 ")):
        for key, request in ((b"h", b"[request:hangup]"), (b"m", b"[request:mute]")):
            t = window(before)
            t.keys(key)
            time.sleep(0.3)
            put(after)
            ok = t.wait(mark)
            t.keys(b"\r")
            check(f"window-{name}-{key.decode()}-is-never-lost", ok and t.wait(request), (ok, t.seen, t.out))
            t.end()
    window_paste_cases(put, window, private, group, path, state)


def window_paste_cases(put, window, private, group, path, state):
    """A paste in the call window, however it arrives, answers nothing and works as no command."""
    START, END, NOTE = b"\x1b[200~", b"\x1b[201~", b"The pasted text was not taken"

    def at_the_question():
        t = window(group(["k1"]))
        t.wait(b"lobby k1 ")
        time.sleep(0.4)
        t.quiet()
        return t

    for name, parts in (("one-read", [START + b"a\n" + END]),
                        ("three-reads", [START[:3], START[3:] + b"a\n" + END[:2], END[2:]]),
                        ("long", [START + b"words\n" * 900, b"a\nh\n" + END]),
                        ("no-end", [START + b"a\nh\n"])):
        t = at_the_question()
        for part in parts:
            os.write(t.fd, part)
            t.quiet(0.2)
        time.sleep(3.5 if name == "no-end" else 1.5)   # (no end mark: 3 s with no byte end it)
        t.quiet()
        got = t.out
        check(f"window-paste-{name}-answers-nothing", b"[request:" not in got and NOTE in got, got[-600:])
        t.out = b""
        t.keys(b"a", b"\r")
        check(f"window-paste-{name}-then-typed-answers", t.wait(b"[request:admit k1]"), t.out)
        t.end()
    t = window(private(True))
    check("window-asks-for-paste-marks", b"\x1b[?2004h" in t.seen, t.seen)
    t.wait(b"Same emoji")
    time.sleep(0.4)
    t.keys(START + b"x\ny\n" + END)
    t.quiet(1.0)
    check("window-paste-does-not-verify", b"[request:" not in t.out and NOTE in t.out, t.out)
    t.keys(b"y", b"\r")
    check("window-typed-yes-after-a-paste-verifies", t.wait(b"[request:verify"), t.out)
    t.end()
    t = window(private(False))
    time.sleep(0.4)
    t.keys(START + b"h\nm\n\x03" + END, b"\r")
    t.quiet(1.0)
    check("window-paste-is-no-command", b"[request:" not in t.out and b"[left:" not in t.out, t.out)
    t.keys(b"x\x7fm", b"\r")
    check("window-line-editing", t.wait(b"[request:mute]"), t.out)
    t.keys(b"\x03")
    check("window-ctrl-c-restores", t.wait(b"\x1b[?2004l") and t.wait(b"[left:True]"), (t.seen, t.out))
    t.end()
    # a slow paste (foot waits up to 2 s for each piece), and a sequence left unfinished before a paste
    for name, before, want, request in (("admit", group(["k1"]), b"a\n", b"[request:admit"),
                                         ("verify", private(True), b"y\n", b"[request:verify")):
        for how, parts in (("slow", [START, want + END]), ("after-alt-bracket", [b"\x1b[", START + want + END]),
                           ("after-alt-o", [b"\x1bO", START + b"x\n" + want + END])):
            t = window(before)
            time.sleep(0.6)
            for part in parts:
                os.write(t.fd, part)
                t.quiet(1.4)
            t.quiet(1.0)
            check(f"window-paste-{how}-{name}", request not in t.out, t.out[-600:])
            t.out = b""
            t.keys(want[:1], b"\r")
            check(f"window-paste-{how}-{name}-then-typed", t.wait(request), t.out)
            t.end()
    # the notice is not glued to a half-typed line, and is still there when the window is drawn again at once
    t = window(private(False))
    time.sleep(0.4)
    t.keys(b"m")
    t.keys(START + b"z" + END)
    t.quiet(0.5)
    check("window-paste-notice-on-its-own-line", b"m\r\n" + NOTE in t.out, t.out)
    t.out = b""
    put(private(True))
    ok = t.wait(b"Same emoji")
    t.quiet(0.5)
    check("window-paste-notice-survives-a-redraw", ok and NOTE in t.out, t.out)
    t.end()
    # the share picker is a question too
    t = window(private(False))
    time.sleep(0.4)
    t.keys(b"w", b"\r")
    ok = t.wait(b"Number: ")
    t.keys(START + b"x\n0\n" + END)
    t.quiet(1.0)
    check("window-paste-does-not-pick-a-share", ok and b"[request:" not in t.out and NOTE in t.out, t.out)
    t.keys(b"1", b"\r")
    check("window-typed-number-picks", t.wait(b"[request:share window:7]"), t.out)
    t.end()
    # the mode is put back also on a failure and on a signal
    boom = os.path.join(TMP, "boom")
    with open(path, "w") as fh:
        fh.write(WINDOW.format(lib=LIB, state=state, boom=boom))
    open(boom, "w").close()
    t = window(private(False))
    time.sleep(0.4)
    t.keys(b"m", b"\r")
    check("window-exception-restores", t.wait(b"\x1b[?2004l") and t.wait(b"[left:True]"), (t.seen, t.out))
    t.end()
    os.unlink(boom)
    for number in (signal.SIGTERM, signal.SIGHUP):
        t = window(private(False))
        time.sleep(0.4)
        os.kill(t.pid, number)
        check(f"window-{number.name}-restores", t.wait(b"\x1b[?2004l") and t.wait(b"[left:True]"), (t.seen, t.out))
        t.end()
    # a paste begun as the question comes is waited for once; keys that go on do not hold a lost end mark
    for name, stream in (("one-wait", False), ("bound", True)):
        put(private(False))
        t = Term([sys.executable, "-B", path], {"OSYR_LANG": "en", "LANG": "en_US.UTF-8", "OSYR_TEST_PASTE": "2,4"})
        t.wait(b"\x1b[H", 30)
        time.sleep(0.4)
        os.write(t.fd, START)
        put(private(True))
        if stream:
            for _ in range(12):
                os.write(t.fd, b"q")
                t.quiet(0.4)
        else:
            t.quiet(3.2)
        ok = b"Same emoji" in t.out and NOTE in t.out
        t.keys(b"\x15", b"y", b"\r")
        check(f"window-paste-{name}", ok and t.wait(b"[request:verify", 1.0), t.out[-600:])
        t.end()
    put(private(False))
    t = window(private(False))
    time.sleep(0.4)
    os.write(t.fd, START)
    t.quiet(0.5)
    os.write(t.fd, b"\x03")
    check("window-paste-ctrl-c", t.wait(b"[left:True]", 2), (t.seen, t.out))
    t.end()
    # a terminal without marks (TERM dumb): as before
    put(private(True))
    t = Term([sys.executable, "-B", path], {"OSYR_LANG": "en", "LANG": "en_US.UTF-8", "TERM": "dumb"})
    ok = t.wait(b"Same emoji", 30)
    time.sleep(0.4)
    t.keys(b"y\r")
    check("window-dumb-terminal", ok and t.wait(b"[request:verify") and b"2004" not in t.seen, (t.seen, t.out))
    t.end()


SLOW = r"""
import importlib.machinery, importlib.util, sys, time, readline
sys.path.insert(0, {lib!r})
from osyr import chatline, editkeys, yesno
loader = importlib.machinery.SourceFileLoader("osyr_chat", {chat!r})
chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
loader.exec_module(chat)
chat.dbg = lambda *a, **k: None
how = sys.argv[1]
if how == "turn":
    ta = chatline.TypeAhead(lambda line: print("[sent]", flush=True))
    ta.start()
    print("[now]", flush=True)
    time.sleep(0.5)
    with ta.paused():
        print("[held:" + repr(ta.buf) + "]", flush=True)
        print("[got:" + repr(chat._ask("Remove it?")) + "]", flush=True)
elif how == "fresh":
    import tty
    tty.setcbreak(0)
    sys.stdout.write("\x1b[?2004h[now]\n")
    sys.stdout.flush()
    time.sleep(0.5)
    print("[got:" + repr(yesno.typed("Go on? [y/N] ")) + "]", flush=True)
else:
    print("[now]", flush=True)
    ask = {{"typed": lambda: yesno.typed("Go on? [y/N] "), "chat": lambda: chat.typed_answer("Go on? [y/N] "),
           "prompt": chat.typed_line}}[how]
    print("[got:" + repr(ask()) + "]", flush=True)
"""


def slow_paste_cases():
    """A paste that stalls between its marks (1.4 s; foot waits up to 2 s for each piece) answers no question."""
    START, END = b"\x1b[200~", b"\x1b[201~"
    path = os.path.join(TMP, "slow.py")
    with open(path, "w") as fh:
        fh.write(SLOW.format(lib=LIB, chat=os.path.join(OVERLAY, "usr", "bin", "osyr-chat")))
    # readline's own questions: it reads a marked paste to its end mark, however long it takes
    for how, mark in (("typed", b"Go on? [y/N] "), ("chat", b"Go on? [y/N] "), ("prompt", b"> ")):
        t = Term([sys.executable, "-B", path, how], {"OSYR_LANG": "en"})
        ok = t.wait(mark, 30)
        t.quiet()
        os.write(t.fd, START)
        t.quiet(1.4)
        os.write(t.fd, b"y\n" + END)
        t.quiet(1.0)
        check(f"slow-paste-readline-{how}", ok and b"[got:" not in t.out, t.out)
        t.keys(b"\r")
        check(f"slow-paste-readline-{how}-enter", t.wait(b"[got:'y"), t.out)
        t.end()
    # a paste already begun when a question comes (the terminal marking pastes): all of it goes
    for how in ("turn", "fresh"):
        t = Term([sys.executable, "-B", path, how], {"OSYR_LANG": "en"})
        ok = t.wait(b"[now]", 30)
        os.write(t.fd, START)
        t.quiet(1.4)
        os.write(t.fd, b"y\n" + END)
        ok = ok and t.wait(b"[y/N] ")
        t.quiet(0.5)
        check(f"slow-paste-before-a-question-{how}", ok and b"[got:" not in t.out and b"[sent]" not in t.out, t.out)
        t.keys(b"\r")
        no = b"[got:('no', '')" if how == "turn" else b"[got:''"
        check(f"slow-paste-before-a-question-{how}-is-a-no", t.wait(no), (t.seen, t.out))
        t.end()
    # the vault's key rule (the floating prompt's questions): a piece that comes late alone is not the key
    from osyr.passwords import prompt
    for name, parts, want in (("slow-paste", [START, b"y", END], None), ("typed", [b"y"], "Y")):
        m, s = pty.openpty()
        got = []
        th = threading.Thread(target=lambda: got.append(prompt.wait_alone({"Y"}, s, focused=lambda: True, arm=0.3,
                                                                          out=io.StringIO())))
        th.start()
        time.sleep(0.8)
        for part in parts:
            os.write(m, part)
            time.sleep(1.4)
        early = list(got)
        os.write(m, b"\x1b")
        th.join(10)
        check(f"wait-alone-{name}", early == ([want] if want else []) and got == [want], (early, got))
        os.close(m)
        os.close(s)
    # a sequence left unfinished hides no paste's mark: during a turn
    for name, stale in (("bracket", b"\x1b["), ("o", b"\x1bO")):
        ta = chatline.TypeAhead(lambda line: None, fd=0)
        ta.BURST = 0
        ta.feed(stale)
        done = ta.feed(b"\x1b[200~one") + ta.feed(b"\r")
        check(f"turn-paste-after-alt-{name}", done == [] and ta.pasting and ta.buf == "one ", (done, ta.buf))


@contextlib.contextmanager
def short_pastes(quiet, longest):
    was = editkeys.PASTE_QUIET, editkeys.PASTE_MAX
    editkeys.PASTE_QUIET, editkeys.PASTE_MAX = quiet, longest
    try:
        yield
    finally:
        editkeys.PASTE_QUIET, editkeys.PASTE_MAX = was


@contextlib.contextmanager
def typing(fd, data=b"k", every=0.2, secs=6.0, after=0.0):
    """Keys that keep coming, as from a person who sees nothing happen."""
    stop = threading.Event()

    def run():
        end = time.time() + secs
        if stop.wait(after):
            return
        while time.time() < end and not stop.wait(every):
            os.write(fd, data)
    th = threading.Thread(target=run)
    th.start()
    try:
        yield
    finally:
        stop.set()
        th.join()


def paste_bound_cases():
    """A paste with no end mark is waited for PASTE_MAX at most, whatever arrives; Ctrl+C ends the wait."""
    START, END, late = b"\x1b[200~", b"\x1b[201~", editkeys.PASTE_LATE
    check("paste-bounds", (editkeys.PASTE_QUIET, editkeys.PASTE_MAX) == (3.0, 6.0))
    with short_pastes(0.6, 1.5):
        # a question: shown after the bound, and the person told
        m, s = pty.openpty()
        tty.setcbreak(s)
        os.write(m, START + b"n\n")
        with typing(m):
            began = time.monotonic()
            got = editkeys.fresh(s, limit=1.0)
            took = time.monotonic() - began
        said = os.read(m, 65536)
        check("paste-bound-question", got is True and 1.3 < took < 2.6 and late.encode() in said, (got, took, said))
        os.close(m)
        os.close(s)
        # the end of a turn, and the typing during one
        m, s = pty.openpty()
        sent, out = [], io.StringIO()
        ta = chatline.TypeAhead(sent.append, fd=s)
        with contextlib.redirect_stdout(out):
            ta.start()
            os.write(m, START)
            time.sleep(0.2)
            with typing(m):
                began = time.monotonic()
                ta.stop()
                took = time.monotonic() - began
        check("paste-bound-turn-end", took < 2.6 and not ta.pasting and late in out.getvalue(), (took, out.getvalue()))
        os.close(m)
        os.close(s)
        ta = chatline.TypeAhead(sent.append, fd=0)
        ta.BURST = 0
        with contextlib.redirect_stdout(out):
            ta.feed(START + b"one")
            time.sleep(1.6)
            ta.feed(b"x")
            done = ta.feed(b"\r")
        check("paste-bound-turn-enter-again", done == ["onex"], done)
        # the floating prompt's window
        sock = type("S", (), {})()
        loader = importlib.machinery.SourceFileLoader("osyr_ask_b", os.path.join(OVERLAY, "usr", "bin", "osyr-ask"))
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        sys.dont_write_bytecode = True
        loader.exec_module(mod)
        w = mod.Window(sock)
        lines = []
        w.send = lines.append
        w.keys(START + b"one")
        time.sleep(0.8)
        w.keys(b" two")
        w.keys(b"\r")
        check("paste-bound-ask", lines == [{"t": "line", "text": "one two"}] and not w.pasting
              and ["note", w.w("paste_late")] in w.items, (lines, w.items))
        w.keys(START)
        w.keys(b"\x03")
        check("paste-bound-ask-ctrl-c", not w.pasting and lines[-1] == {"t": "line", "text": "/stop"}, lines)
    # Ctrl+C while a turn is cleaned up (which holds it off): the wait ends at once
    m, s = pty.openpty()
    ta = chatline.TypeAhead(lambda line: None, fd=s)
    ta.start()
    os.write(m, START)
    time.sleep(0.2)
    was = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        threading.Timer(0.4, os.kill, (os.getpid(), signal.SIGINT)).start()
        began = time.monotonic()
        ta.stop()
        took = time.monotonic() - began
        kept = signal.getsignal(signal.SIGINT) == signal.SIG_IGN
    finally:
        signal.signal(signal.SIGINT, was)
    check("paste-ctrl-c-turn-end", took < 1.5 and kept, (took, kept))
    os.close(m)
    os.close(s)
    # Ctrl+C at a question's wait interrupts it
    path = os.path.join(TMP, "slow.py")
    t = Term([sys.executable, "-B", path, "fresh"], {"OSYR_LANG": "en"})
    t.wait(b"[now]", 30)
    os.write(t.fd, START)
    t.quiet(1.0)
    os.write(t.fd, b"\x03")
    check("paste-ctrl-c-question", t.wait(b"KeyboardInterrupt", 1.5), t.out)
    t.end()


def vault_paste_cases():
    """The vault's windows: a paste is never the key."""
    from osyr.passwords import prompt
    START, END = b"\x1b[200~", b"\x1b[201~"

    @contextlib.contextmanager
    def waiting(fn, *args, **kw):
        m, s = pty.openpty()
        got, out = [], io.StringIO()
        th = threading.Thread(target=lambda: got.append(fn(*args, s, out=out, **kw)))
        th.start()
        time.sleep(prompt.SETTLE + 0.5)
        try:
            yield m, got, out
        finally:
            if th.is_alive():
                os.write(m, b"\x1b")
                th.join(15)
            os.close(m)
            os.close(s)

    def key(m, got, data, secs=0.5):
        os.write(m, data)
        time.sleep(secs)
        return list(got)

    with waiting(prompt.wait_key, {"K"}) as (m, got, out):
        first = key(m, got, START + b"look" + END)
        asked = out.getvalue()
        check("vault-paste-is-not-the-key", first == [] and "\x1b[?2004h" in asked and "was not taken" in asked, (first, asked))
        check("vault-typed-key", key(m, got, b"k") == ["K"] and out.getvalue().endswith("\x1b[?2004l"), (got, out.getvalue()))
    with short_pastes(0.6, 1.5):
        with waiting(prompt.wait_key, {"K"}) as (m, got, out):
            os.write(m, START)
            with typing(m, secs=1.0):
                time.sleep(1.0)
            time.sleep(1.0)
            early, told = list(got), out.getvalue()
            check("vault-paste-bound", early == [] and "did not end" in told and key(m, got, b"k") == ["K"], (early, told))
    with waiting(prompt.wait_key, {"K"}) as (m, got, out):
        key(m, got, START)
        check("vault-paste-ctrl-c", key(m, got, b"\x03") == [None], got)
    # the key pressed alone: keys that go on do not hold a lost end mark, and what is around a paste counts
    alone = {"focused": lambda: True, "arm": 0.3}
    with short_pastes(0.6, 1.5):
        with waiting(prompt.wait_alone, {"Y"}, **alone) as (m, got, out):
            os.write(m, START)
            with typing(m, secs=3.0):
                time.sleep(3.0)
            time.sleep(1.0)
            said = out.getvalue()
            check("alone-paste-bound", got == [] and "did not end" in said and key(m, got, b"y", 1.0) == ["Y"], (got, said))
    with waiting(prompt.wait_alone, {"Y"}, **alone) as (m, got, out):
        key(m, got, START + b"y" + END, 1.0)
        check("alone-paste-says-wait", got == [] and "wait..." in out.getvalue(), (got, out.getvalue()))
        check("alone-escape-after-a-paste", key(m, got, START + b"x" + END + b"\x1b", 1.0) == [None], got)
    with waiting(prompt.wait_alone, {"Y"}, focused=lambda: False, arm=0.3) as (m, got, out):
        key(m, got, START + b"x" + END + prompt.FOCUS_IN, 1.5)
        check("alone-focus-in-beside-a-paste", key(m, got, b"y", 1.0) == ["Y"], got)


def ask_cases():
    loader = importlib.machinery.SourceFileLoader("osyr_ask", os.path.join(OVERLAY, "usr", "bin", "osyr-ask"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_ask", loader))
    sys.dont_write_bytecode = True
    loader.exec_module(mod)
    w = mod.Window(None)
    sent = []
    w.send = sent.append

    def now():
        return "".join(w.text)
    w.keys(b"hello wor")
    w.keys(b"\x15")
    w.keys(Z)
    check("ask-undo", now() == "hello wor" and w.cursor == 9, now())
    w.keys(Z)
    w.keys(Y)
    check("ask-redo", now() == "hello wor", now())
    w.keys(b"\x15")
    w.keys(b"\x1b[200~first\nsec")
    w.keys(b"ond\r\x1b[20")
    w.keys(b"1~")
    check("ask-paste-is-one-line-and-is-not-sent", now() == "first second " and sent == [] and not w.pasting, (now(), sent))
    w.keys(Z)
    check("ask-paste-undone-at-once", now() == "", now())
    w.keys(Y + b"!\r")
    check("ask-enter-sends", sent == [{"t": "line", "text": "first second !"}], sent)
    w.keys(Z)
    check("ask-sent-line-does-not-come-back", now() == "", now())
    w.keys(b"\x03")
    check("ask-ctrl-c-still-stops", sent[-1] == {"t": "line", "text": "/stop"}, sent)
    w.keys(b"ab\x1b[D\x1b[3~")
    w.keys(Z)
    check("ask-undo-delete", now() == "ab" and w.cursor == 1, now())
    # a question that comes in the middle of a paste: the paste does not answer it, and Enter works afterwards
    m, s = pty.openpty()
    from osyr.passwords import prompt
    real, seen = prompt.wait_alone, []
    prompt.wait_alone = lambda *a, **k: (seen.append(select.select([s], [], [], 0.1)[0]), "")[1]
    try:
        w.fd_in, w.question = s, {"q": 1, "choices": [{"key": "k"}]}
        w.keys(b"\x15")
        w.keys(b"\x1b[200~first ")
        os.write(m, b"second\n\x1b[201~")
        threading.Timer(0.03, os.write, (m, b"k\n")).start()
        w.answer_question()
    finally:
        prompt.wait_alone = real
        os.close(m)
        os.close(s)
    w.keys(b"!")
    w.keys(b"\r")
    check("ask-question-in-a-paste", seen == [[]] and not w.pasting and sent[-1] == {"t": "line", "text": "first !"},
          (seen, sent[-2:]))
    # a paste begun, and slow, when the question is answered: all of it goes
    m, s = pty.openpty()
    real, seen = prompt.wait_alone, []
    prompt.wait_alone = lambda *a, **k: (seen.append(select.select([s], [], [], 0.1)[0]), "")[1]
    try:
        w.fd_in, w.question = s, {"q": 2, "choices": [{"key": "k"}]}
        w.keys(b"\x1b[200~")
        tty.setcbreak(s)   # (the window's terminal: what comes late is seen waiting, not held for a line)
        threading.Timer(1.4, os.write, (m, b"k\x1b[201~")).start()
        w.answer_question()
        time.sleep(1.6)
        check("ask-question-in-a-slow-paste", seen == [[]] and not select.select([s], [], [], 0.1)[0], seen)
    finally:
        prompt.wait_alone = real
        os.close(m)
        os.close(s)
    # an unfinished sequence, then a paste: it still is one, and does not send itself
    for name, stale in (("bracket", [b"\x1b["]), ("o", [b"\x1bO"]), ("esc", [b"\x1b\x1b[200~x\n\x1b[201~"])):
        w.keys(b"\x15")
        n = len(sent)
        for part in stale + [b"\x1b[200~one\ntwo\n\x1b[201~"]:
            w.keys(part)
        check(f"ask-paste-after-{name}-is-not-sent", sent[n:] == [] and not w.pasting, (sent[n:], w.text))
    src = text("board/osyr/rootfs-overlay/usr/bin/osyr-ask")
    check("ask-asks-for-bracketed-paste", "self.write(PASTE_ON)" in src and "self.write(PASTE_OFF + SHOW" in src)


def terminal_cases():
    ini = text("board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini")
    want = {"mouse": ["drag-selects=yes"], "search-bindings": ["clipboard-paste=Control+v XF86Paste"],
            "key-bindings": ["clipboard-copy=XF86Copy", "clipboard-copy-selected=Control+c",
                             "clipboard-paste=Control+v XF86Paste", "noop=Control+Shift+c Control+Shift+v",
                             "show-urls-copy=Control+Shift+y"], "security": ["osc52=disabled"]}
    have, sec = {}, ""
    for ln in ini.splitlines():
        if ln.startswith("["):
            sec = ln.strip("[]")
        elif ln and not ln.startswith("#"):
            have.setdefault(sec, []).append(ln)
    check("foot-keys", all(w in have.get(s, []) for s, ws in want.items() for w in ws), have)
    copy, drag = (text("board/osyr/patches/foot", n) for n in ("0003-copy-only-with-a-selection.patch",
                                                               "0004-mouse-drag-selects.patch"))
    check("foot-copy-needs-a-selection", '"clipboard-copy-selected"' in copy and "+            return false;" in copy
          and "+        selection_cancel(term);" in copy)
    check("foot-held-key-copies-or-pastes-once", copy.count("+                should_repeat = repeats_after(") +
          copy.count("+                    should_repeat = repeats_after(") == 3
          and "+    stop_repeater(seat, -1);" in copy, copy.count("repeats_after("))
    check("foot-drag-dropped-on-a-resize", drag.count("held_press_is_usable(term, ") == 2
          and all(f"+                tracker->held_{k} = term->{k};" in drag for k in ("grid", "rows", "cols")))
    check("foot-drag-is-off-by-default", "+            .drag_selects = false" in drag and '"drag-selects"' in drag)
    check("foot-patches-leave-osc52", not re.search(r"^[+-].*osc.?52", re.sub(r"^.*?^---$", "", copy + drag, count=1,
                                                                            flags=re.S | re.M), re.M | re.I)
          and "osc.c" not in copy + drag)
    menu = text("board/osyr/patches/wmenu/0002-same-editing-keys.patch")
    check("menu-keys", all(f"+\t\tcase XKB_KEY_{k}:" in menu for k in "xzyv") and "-\t\tcase XKB_KEY_Y:" in menu)
    check("menu-password-never-copied", menu.count("menu->passwd") == 3, menu.count("menu->passwd"))
    pick = text("board/osyr/rootfs-overlay/usr/bin/osyr-clipboard-pick")
    check("menu-history-copy-picks", 'OSYR_MENU_COPY_PICKS=1 "$MENU"' in pick)
    # the patches, on the pinned sources (from the download cache; without it this says so)
    for pkg in ("foot", "wmenu", "bash"):
        tars = [t for d in (os.environ.get("BR2_DL_DIR", ""), os.path.join(ROOT, "build", "buildroot", "dl"),
                            os.path.expanduser("~/osyr/build/buildroot/dl"), os.path.expanduser("~/osyr/build/dl"))
                if d for t in sorted(glob.glob(os.path.join(d, pkg, f"{pkg}-*.tar.gz")))]
        if not tars or not shutil.which("patch"):
            print(f"SKIP {pkg}'s patches on its source: not downloaded here")
            continue
        d = os.path.join(TMP, pkg)
        with tarfile.open(tars[0]) as tf:
            tf.extractall(d, filter="data")
        src = os.path.join(d, os.listdir(d)[0])
        bad = []
        for p in sorted(glob.glob(os.path.join(ROOT, "board", "osyr", "patches", pkg, "*.patch"))):
            for dry in (["--dry-run"], []):   # (each on top of the one before, as the build does)
                r = subprocess.run(["patch", "-p1", "-s", "-F0", *dry, "-i", p], cwd=src, stdin=subprocess.DEVNULL,
                                   capture_output=True, text=True)
                if r.returncode:
                    bad.append((os.path.basename(p), r.stdout[-300:]))
                    break
        check(f"{pkg}-patches-apply", not bad, bad)


def help_cases():
    h = text("board/osyr/rootfs-overlay/usr/share/osyr/help.md")
    part = h.split("## Copy and paste")[1].split("\n## ")[0]
    check("help-table", all(f"| **Ctrl+{k}** |" in part for k in "CXVZY"), part[:600])
    check("help-no-old-keys", not re.search(r"Ctrl\+Shift\+[CV]\b", h))


for group in (shell_cases, chat_cases, turn_cases, paste_cases, question_cases, command_cases, prompt_cases, slow_paste_cases, paste_bound_cases, vault_paste_cases, ask_cases, terminal_cases, help_cases):
    group()
print(f"{len(names) - len(failed)}/{len(names)} cases passed" + (f"; failed: {', '.join(failed)}" if failed else ""))
sys.exit(1 if failed else 0)
