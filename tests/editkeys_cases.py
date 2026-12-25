#!/usr/bin/env python3
"""OSYR — the same editing keys everywhere: Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+Z, Ctrl+Y (no root, no image, no screen).

Usage: tests/editkeys_cases.py     prints the cases that fail; exit code 1 if any.
Real terminals (pty): bash with /usr/share/osyr/edit-keys.bash (undo, redo, and Ctrl+Z still suspending a running
program), a line read as the chat reads it (osyr/editkeys.py), the typing during a turn (chatline.TypeAhead), and the
floating prompt's editor. Read from the files: foot.ini's keys and the patches of foot and wmenu, which must apply to
the pinned sources when their downloads are here. Not here: the keys on a real desktop, foot and wmenu compiled.
"""
import glob
import importlib.machinery
import importlib.util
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
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import termios
import time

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
          and chat.count("with editkeys.no_suspend():") == 3 and "\n        edit_keys()\n" in chat)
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
    ta.feed(b"hello wor")
    ta.feed(b"\x15")
    ta.feed(Z)
    check("turn-undo", ta.buf == "hello wor", ta.buf)
    ta.feed(Z)
    check("turn-undo-word", ta.buf == "hello ", ta.buf)
    ta.feed(Y)
    check("turn-redo", ta.buf == "hello wor", ta.buf)
    got = ta.feed(b"ld\r")
    ta.feed(Z)
    check("turn-sent-line-does-not-come-back", got == ["hello world"] and ta.buf == "", (got, ta.buf))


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
    for pkg in ("foot", "wmenu"):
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


for group in (shell_cases, chat_cases, turn_cases, ask_cases, terminal_cases, help_cases):
    group()
print(f"{len(names) - len(failed)}/{len(names)} cases passed" + (f"; failed: {', '.join(failed)}" if failed else ""))
sys.exit(1 if failed else 0)
