"""The vault's window: where the person confirms an autofill with a key (docs/PASSWORDS-PLAN.md, section 2), or
chooses whether to send a personal certificate to a site that asks for one (section 6), or, after a fill, whether
the chat sends what the browser answered to a remote model (sendask.py; there a key counts only pressed alone).

The vault (daemon.py) starts it in a terminal window of its own (foot, app id falken-passwords: sway floats it, a
web page cannot draw over another window, and `osyr app type` never types into a falken- window nor while this
window is up). It connects to the one-shot socket the vault gave it, says the token it was given (in its environment,
OSYR_VAULT_PROMPT_TOKEN: a command line is readable by every user of the computer), and is told the
site and the user names, each with a random letter. The person presses the letter of the account to fill (any
other key does nothing; Esc or q cancels). Only the letter goes back. No password ever reaches this window.

What was typed before the window came up is thrown away, and keys are not taken for the first half second, so an
Enter meant for the page cannot confirm here.
"""
import contextlib
import json
import os
import signal
import socket
import sys
import termios
import threading
import time
import tty
import unicodedata

from .. import editkeys

SETTLE = 0.5   # seconds before a key counts


def plain(text, n=80):
    """Printable characters only: a user name from an imported file cannot move the cursor or change colours."""
    return "".join(c for c in str(text or "") if c.isprintable())[:n]


HOST_SAFE = set("abcdefghijklmnopqrstuvwxyz0123456789.-:[]")   # (the daemon allows these only: punycode, IPs)
WIDTH = 100                                                    # (the window is 104 columns)


def whole(text, indent):
    """A site's name shown whole, never cut: broken over as many lines as it needs."""
    room = WIDTH - len(indent)
    return [indent + text[i:i + room] for i in range(0, len(text), room)] or [indent]


def show_certificate(question):
    """A site asks the browser for the person's digital certificate (TLS client authentication): which one to send,
    or none. Default: none (Esc, any other key, the window closed, 60 seconds). In this order, each name whole: the
    site that asks (the server the engine connected to, with its port when not 443), then the page's site when it
    is another one, with a warning."""
    site = "".join(c for c in str(question.get("site") or "").lower() if c in HOST_SAFE)
    page = "".join(c for c in str(question.get("page") or "").lower() if c in HOST_SAFE)
    if site.startswith("[") and "]" in site:   # (an IPv6 address: [addr] or [addr]:port)
        host = site[:site.index("]") + 1]
    else:
        host = site.rsplit(":", 1)[0] if ":" in site else site
    lines = ["", "  OSYR — your digital certificate", "", "  This site asks you to identify yourself with your digital certificate:"]
    lines += whole(site, "      ")
    if page == "-":   # (a page whose name is too long to show whole: the daemon never sends it cut)
        lines += ["", "  asked by a page of another site."]
    elif page and page != host:
        lines += ["", "  asked by a page of:"] + whole(page, "      ")
    if page and page != host:
        lines += ["  Careful: the site that asks is not the page you opened. Send it only if you expected this."]
    lines += ["", "  Sending it tells this site who you are (the name and ID number in the certificate).", ""]
    for c in question.get("choices") or []:
        lines.append(f"    press  {c['key']}   to send  {plain(c['user'], 110)}")
    for e in question.get("expired") or []:
        lines.append(f"    (not offered: {plain(e, 110)})")
    if not question.get("choices"):
        lines += ["", "  No certificate of yours can be sent: import a new one in a terminal with",
                  "    osyr passwords certificate import FILE.p12"]
    lines += ["", "    Esc    to send nothing (the site gets no certificate)", "",
              "  The assistant cannot press these keys for you, and never sees the certificate's key.", ""]
    sys.stdout.write("\x1b[2J\x1b[H" + "\n".join(lines))
    sys.stdout.flush()


def columns(c):
    """The columns a character takes in the terminal."""
    if unicodedata.category(c) in ("Mn", "Me"):
        return 0
    return 2 if unicodedata.east_asian_width(c) in ("W", "F") else 1


def cut(text, room=78):
    """One line of at most room columns: printable characters only, every kind of space one plain space, cut with a
    mark. So a name from a certificate cannot break into another line and pose as what follows it."""
    text = " ".join("".join(c for c in str(text or "") if c.isprintable() or c.isspace()).split())
    out, used = "", 0
    for c in text:
        if used + columns(c) > room:
            while used > room - 1:
                used -= columns(out[-1])
                out = out[:-1]
            return out + "\u2026"
        out, used = out + c, used + columns(c)
    return out


def show_certificate_sign(question):
    """OSYR Browser asks to sign in with the person's certificate (its PKCS#11 module; the key never leaves the
    vault). The browser's own window names the site; here the tab in front is only a hint. Default: no (Esc, any other
    key, the window closed, 60 seconds)."""
    site = "".join(c for c in str(question.get("site") or "").lower() if c in HOST_SAFE)
    lines = ["", "  OSYR — your digital certificate", "", "  The browser asks to sign in with your certificate:", ""]
    facts = question.get("certificate") or {}
    lines += ["      Name:        " + cut(facts.get("name")), "      Issued by:   " + cut(facts.get("issuer")),
              "      Valid until: " + cut(facts.get("until"))]
    lines += ["", "  The browser's own window asked you about the site. Allow it only if you expected this."]
    if site:
        lines += ["", "  A hint, not checked: the tab in front is a page of"] + whole(site, "      ")
    lines += ["", "  Signing in with it tells the site who you are (the name and ID number in the certificate).", ""]
    for c in question.get("choices") or []:
        lines.append(f"    press  {c['key']}   to allow it until the vault locks, the browser closes or 8 hours pass")
    lines += ["    Esc    to refuse", "",
              "  The assistant cannot press these keys for you, and never sees the certificate's key.", ""]
    sys.stdout.write("\x1b[2J\x1b[H" + "\n".join(lines))
    sys.stdout.flush()


def show_send(question):
    """The chat's question after a fill of the vault (sendask.py): whether what the browser answered goes to the remote
    model. Default: no (Esc, the window closed, 60 seconds). Keys count only pressed alone (wait_alone)."""
    site = "".join(c for c in str(question.get("site") or "").lower() if c in HOST_SAFE)
    provider = plain(question.get("provider"), 60) or "the remote model"
    via = plain(question.get("via"), 30)
    what = f"the page on  {site}" if site else "what the browser answered"
    lines = ["", "  OSYR — the assistant asks", "",
             f"  Send {what}" + (f"  (through {via})" if via else ""), f"  to  {provider}  (on the internet)?", "",
             "  The password vault filled a password in this session: the page's text, title and links",
             "  could show it. If you say no, the assistant is told only whether it was done.", ""]
    keys = {c.get("user"): c.get("key") for c in question.get("choices") or []}
    if keys.get("yes"):
        lines.append(f"    press  {keys['yes']}   to send it, this time")
    if keys.get("site"):
        lines.append(f"    press  {keys['site']}   to send pages of {site} until the vault locks")
    lines += ["    Esc    not to send it", "",
              "  Keys count 2 seconds after your last key: press one key alone, typing does not answer.",
              "  The assistant cannot press these keys.", ""]
    sys.stdout.write("\x1b[2J\x1b[H" + "\n".join(lines))
    sys.stdout.flush()


def show(question):
    if question.get("action") == "certificate":
        return show_certificate(question)
    if question.get("action") == "certificate-sign":
        return show_certificate_sign(question)
    if question.get("action") == "send":
        return show_send(question)
    site = plain(question.get("site"))
    lines = ["", "  OSYR passwords", "", f"  Fill your sign-in on  {site}", ""]
    for c in question.get("choices") or []:
        lines.append(f"    press  {c['key']}   for  {plain(c['user'])}")
    lines += ["", "    Esc    to cancel", "", "  The assistant cannot press these keys for you, and never sees the "
              "password.", ""]
    sys.stdout.write("\x1b[2J\x1b[H" + "\n".join(lines))
    sys.stdout.flush()


@contextlib.contextmanager
def marked_pastes(out):
    """The terminal says what is a paste while a key is waited for in the vault's window; off again on every way out,
    a signal that closes the window included."""
    def gone(number, frame):
        raise SystemExit(128 + number)

    def write(text):
        try:
            out.write(text)
            out.flush()
        except (OSError, ValueError):
            pass
    was = {}
    if threading.current_thread() is threading.main_thread():
        was = {n: signal.signal(n, gone) for n in (signal.SIGTERM, signal.SIGHUP)}
    try:
        write("\x1b[?2004h")
        yield
    finally:
        write("\x1b[?2004l")
        for number, handler in was.items():
            signal.signal(number, handler)


def drop_paste(fd, got):
    """A paste that begins in `got`, waited out: (what was typed before it, what came after its end mark, whether it
    ended by time). None when Ctrl+C is pressed meanwhile, or the input ends."""
    import select
    paste = editkeys.Paste()
    paste.begin()
    start = got.find(editkeys.PASTE_START)
    before, rest = got[:start], got[start + len(editkeys.PASTE_START):]
    while True:
        end = rest.find(editkeys.PASTE_END)
        if end >= 0:
            return before, rest[end + len(editkeys.PASTE_END):], False
        if paste.expired():
            return before, b"", True
        if not select.select([fd], [], [], paste.left())[0]:
            continue
        more = os.read(fd, 1024)
        if not more or more == b"\x03":
            return None
        paste.last = time.monotonic()
        rest = rest[-5:] + more


def wait_key(keys, fd=0, out=None):
    """The letter pressed (one of keys), or None for Esc, q, Ctrl+C or the end of input. A paste is never the key."""
    old = termios.tcgetattr(fd)
    out = out or sys.stdout
    try:
        tty.setraw(fd)
        termios.tcflush(fd, termios.TCIFLUSH)
        start = time.monotonic()
        with marked_pastes(out):
            while True:
                got = os.read(fd, 1024)
                if not got:
                    return None
                typed, after, pasted = got, b"", False
                if editkeys.PASTE_START in got:
                    dropped = drop_paste(fd, got)
                    if dropped is None:
                        return None
                    typed, after, late = dropped
                    pasted = True
                for part in (typed, after):
                    for i in range(len(part)):
                        b = part[i:i + 1]
                        if b in (b"\x1b", b"\x03", b"\x04", b"q", b"Q"):
                            return None
                        if time.monotonic() - start < SETTLE:
                            continue
                        k = b.decode("ascii", "replace").upper()
                        if k in keys:
                            return k
                if pasted:
                    out.write("\r\n  " + ("The paste did not end" if late else "The pasted text was not taken")
                              + ": press the key.\r\n")
                    out.flush()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


ALONE = 0.6   # seconds with no other key, before and after, for a key to count in wait_alone
ARM = 2.0     # seconds with the focus and no key at all before wait_alone takes a letter
FOCUS_IN, FOCUS_OUT = b"\x1b[I", b"\x1b[O"   # the terminal's focus reports (DECSET 1004, which foot sends)


def sway_focused():
    """Whether sway's focused window is this window (the terminal this program runs in: its process is one of this
    process's parents). None when sway cannot be asked."""
    import subprocess
    try:
        p = subprocess.run(["swaymsg", "-t", "get_tree", "-r"], capture_output=True, text=True, timeout=2)
        tree = json.loads(p.stdout) if p.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    if not isinstance(tree, dict):
        return None
    stack, pid = [tree], None
    while stack:
        n = stack.pop()
        if n.get("focused") and isinstance(n.get("pid"), int):
            pid = n["pid"]
            break
        stack.extend(c for c in (n.get("nodes") or []) + (n.get("floating_nodes") or []) if isinstance(c, dict))
    me = os.getpid()
    for _ in range(8):
        if me == pid:
            return True
        try:
            with open(f"/proc/{me}/stat") as fh:
                me = int(fh.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return False
        if me <= 1:
            return False
    return False


def wait_alone(keys, fd=0, focused=None, arm=None, out=None, other=False):
    """The letter pressed alone (one of keys), or None for Esc, Ctrl+C, Ctrl+D or the end of input. other=True (the
    assistant's floating prompt only; the vault keeps the default): a key pressed alone, armed, that is not one of
    keys returns "" (an answer of no: a letter cannot be guessed by trying them one after another).

    A letter counts only once the window is ARMED: it has the focus (focused(): sway's focused window is this one, or
    the terminal reported the focus coming in), and ARM seconds have passed since with no key at all. A key before that
    restarts the wait, and the window says so ("wait..."): keys a person was typing for the chat when the window came
    up never count. Losing the focus disarms it. Then keys come in bursts (a burst ends after ALONE seconds with no
    key): a burst of exactly one letter is an answer; a longer one is typing, answers nothing and restarts the wait. A
    key held down repeats within ALONE, so it is a burst of several and does not count: the letter must be pressed and
    let go. Esc alone is a no at any time (never part of typing); an arrow or a function key is not an Esc."""
    import select
    focused = focused or sway_focused
    arm = ARM if arm is None else arm
    old = termios.tcgetattr(fd)
    out = out or sys.stdout

    def say(text):
        try:
            out.write("\r\n  " + text + "\r\n")
            out.flush()
        except (OSError, ValueError):
            pass
    try:
        tty.setraw(fd)
        termios.tcflush(fd, termios.TCIFLUSH)
        try:
            out.write("\x1b[?1004h")   # (the terminal reports the focus: ESC [ I in, ESC [ O out)
            out.flush()
        except (OSError, ValueError):
            pass
        has_focus = bool(focused())
        quiet_since = time.monotonic()
        told = False
        while True:
            now = time.monotonic()
            if not has_focus and focused():
                has_focus, quiet_since = True, now
            if not select.select([fd], [], [], 0.25)[0]:
                continue
            burst = os.read(fd, 64)
            began = time.monotonic()
            if not burst:
                return None
            while editkeys.PASTE_START not in burst and select.select([fd], [], [], ALONE)[0]:
                more = os.read(fd, 64)
                if not more:
                    return None
                burst += more
            pasted = editkeys.PASTE_START in burst
            if pasted:   # (a paste answers nothing, nor any piece of it that comes later; what is around it counts)
                dropped = drop_paste(fd, burst)
                if dropped is None:
                    return None
                burst = dropped[0] + dropped[1]
                if dropped[2]:
                    say("the paste did not end: it was not taken; press one key alone")
                    told = True
                began = time.monotonic()
            if FOCUS_OUT in burst:
                has_focus = False
            if FOCUS_IN in burst and FOCUS_OUT not in burst.split(FOCUS_IN)[-1]:
                has_focus, quiet_since = True, began
            keys_pressed = burst.replace(FOCUS_IN, b"").replace(FOCUS_OUT, b"")
            if not keys_pressed and not pasted:
                continue
            if keys_pressed in (b"\x1b", b"\x03", b"\x04"):
                return None
            if pasted:
                keys_pressed = b""
            armed = has_focus and began - quiet_since >= arm
            if armed and len(keys_pressed) == 1 and keys_pressed.decode("ascii", "replace").upper() in keys:
                return keys_pressed.decode("ascii").upper()
            if other and armed and len(keys_pressed) == 1:
                return ""
            quiet_since = time.monotonic()   # (typing, or a key before the window was ready: the wait starts again)
            if not told:
                told = True
                say("wait... typing does not answer here: take your hands off the keys, then press one key alone")
    finally:
        try:
            out.write("\x1b[?1004l")
            out.flush()
        except (OSError, ValueError):
            pass
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


TOKEN_ENV = "OSYR_VAULT_PROMPT_TOKEN"   # (daemon.PROMPT_TOKEN_ENV: the token comes in the environment, not argv)


def main(argv):
    token = os.environ.pop(TOKEN_ENV, "")
    if len(argv) != 1 or not token:
        return 2
    path = argv[0]
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.connect(path)
        f = s.makefile("rwb")
        f.write(json.dumps({"token": token}).encode() + b"\n")
        f.flush()
        question = json.loads(f.readline(65536).decode("utf-8"))
        show(question)
        keys = {str(c["key"]) for c in question.get("choices") or []}
        if question.get("action") == "send":
            with marked_pastes(sys.stdout):
                key = wait_alone(keys)
        else:
            key = wait_key(keys)
        f.write(json.dumps({"key": key}).encode() + b"\n")
        f.flush()
    except (OSError, ValueError, KeyError, termios.error):
        return 1
    finally:
        s.close()
    return 0
