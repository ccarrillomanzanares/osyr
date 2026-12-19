"""The vault's window: where the person confirms an autofill with a key (docs/PASSWORDS-PLAN.md, section 2), or
chooses whether to send a personal certificate to a site that asks for one (section 6).

The vault (daemon.py) starts it in a terminal window of its own (foot, app id falken-passwords: sway floats it, a
web page cannot draw over another window, and `osyr app type` never types into a falken- window nor while this
window is up). It connects to the one-shot socket the vault gave it, says the token it was given (in its environment,
OSYR_VAULT_PROMPT_TOKEN: a command line is readable by every user of the computer), and is told the
site and the user names, each with a random letter. The person presses the letter of the account to fill (any
other key does nothing; Esc or q cancels). Only the letter goes back. No password ever reaches this window.

What was typed before the window came up is thrown away, and keys are not taken for the first half second, so an
Enter meant for the page cannot confirm here.
"""
import json
import os
import socket
import sys
import termios
import time
import tty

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


def show(question):
    if question.get("action") == "certificate":
        return show_certificate(question)
    site = plain(question.get("site"))
    lines = ["", "  OSYR passwords", "", f"  Fill your sign-in on  {site}", ""]
    for c in question.get("choices") or []:
        lines.append(f"    press  {c['key']}   for  {plain(c['user'])}")
    lines += ["", "    Esc    to cancel", "", "  The assistant cannot press these keys for you, and never sees the "
              "password.", ""]
    sys.stdout.write("\x1b[2J\x1b[H" + "\n".join(lines))
    sys.stdout.flush()


def wait_key(keys, fd=0):
    """The letter pressed (one of keys), or None for Esc, q, Ctrl+C or the end of input."""
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        termios.tcflush(fd, termios.TCIFLUSH)
        start = time.monotonic()
        while True:
            b = os.read(fd, 1)
            if not b or b in (b"\x1b", b"\x03", b"\x04", b"q", b"Q"):
                return None
            if time.monotonic() - start < SETTLE:
                continue
            k = b.decode("ascii", "replace").upper()
            if k in keys:
                return k
    finally:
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
        key = wait_key(keys)
        f.write(json.dumps({"key": key}).encode() + b"\n")
        f.flush()
    except (OSError, ValueError, KeyError, termios.error):
        return 1
    finally:
        s.close()
    return 0
