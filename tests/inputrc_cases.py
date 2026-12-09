#!/usr/bin/env python3
"""OSYR — a ~/.inputrc cannot change what the keys type in the chat (no root, no image)

Usage: tests/inputrc_cases.py     prints the cases that fail; exit code 1 if any.
GNU readline reads ~/.inputrc when it starts, and that file can bind a key to other text
(`"n": "y"` turns the answer n into y). osyr-chat points readline at /etc/osyr/inputrc
before importing it. Two kinds of case:
  - always: the image's file exists, and every program of the tree that imports readline
    sets INPUTRC first (the others use input() without readline, which never reads the file);
  - only where this Python is built with GNU readline (libedit, the other build, ignores
    .inputrc, so the hole cannot be shown there): a real terminal runs the first lines of
    osyr-chat up to its `import readline`, in a home whose .inputrc maps n to y, and
    asks a question. A control run without the line must show the y, or the case is skipped.
The same check on the image itself is the [inputrc] section of tests/vm-checks.sh.
"""
import os
import pty
import re
import select
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
CHAT = os.path.join(OVERLAY, "usr", "bin", "osyr-chat")
INPUTRC = os.path.join(OVERLAY, "etc", "osyr", "inputrc")
IMAGE_PATH = "/etc/osyr/inputrc"
bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def backend():
    try:
        import readline
    except ImportError:
        return "none"
    name = getattr(readline, "backend", None)  # Python 3.13 and later
    if name:
        return name
    return "libedit" if "libedit" in (readline.__doc__ or "") else "readline"


def python_files():
    for base, dirs, files in os.walk(OVERLAY):
        for f in files:
            path = os.path.join(base, f)
            if os.path.islink(path):
                continue
            try:
                with open(path, encoding="utf-8") as fh:
                    first = fh.readline()
            except (OSError, UnicodeDecodeError):
                continue
            if f.endswith(".py") or "python" in first:
                yield path


def ask_in_terminal(script, home):
    """Runs the script on a pseudo-terminal, types n and Enter at its question; returns the answer
    the script printed ('GOT ...') or the whole output when there is none."""
    env = dict(os.environ, HOME=home, TERM="xterm")
    env.pop("INPUTRC", None)
    pid, fd = pty.fork()
    if pid == 0:
        os.execvpe(sys.executable, [sys.executable, "-B", script], env)
    out = b""
    sent = False
    end = time.time() + 20
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            out += data
        if not sent and b"q> " in out:
            time.sleep(0.2)
            os.write(fd, b"n\r")
            sent = True
    os.waitpid(pid, 0)
    m = re.search(rb"GOT '(.*?)'", out)
    return m.group(1).decode() if m else out.decode(errors="replace")


def main():
    # --- always -------------------------------------------------------------------------
    check("file-shipped", os.path.isfile(INPUTRC), f"{INPUTRC} is missing")
    # the defaults bind keys to readline functions, never to text
    for line in open(INPUTRC):
        m = re.match(r'\s*"[^"]*"\s*:\s*(\S+)\s*$', line)
        if m:
            check("file-binds-functions-only", re.fullmatch(r"[a-z]+(-[a-z]+)*", m.group(1)), line.strip())

    for path in python_files():
        src = open(path, encoding="utf-8", errors="replace").read()
        m = re.search(r"^\s*(import readline|from readline|import rlcompleter)\b", src, re.M)
        if not m:
            continue
        rel = os.path.relpath(path, OVERLAY)
        before = src[:m.start()]
        check(f"sets-inputrc-before-readline {rel}",
              re.search(r'os\.environ\["INPUTRC"\]\s*=\s*"' + re.escape(IMAGE_PATH) + '"', before),
              "a program that imports readline must set INPUTRC first")
    chat = open(CHAT).read()
    check("chat-imports-readline", re.search(r"^import readline\b", chat, re.M), "the test below relies on it")

    # --- with a real readline -------------------------------------------------------------
    b = backend()
    if b != "readline":
        print(f"SKIP typed-key cases: this Python's readline is '{b}', which does not read ~/.inputrc "
              f"(the same check runs on the image: [inputrc] in tests/vm-checks.sh)")
    else:
        tmp = tempfile.mkdtemp(prefix="osyr-inputrc-")
        home = os.path.join(tmp, "home")
        os.makedirs(home)
        with open(os.path.join(home, ".inputrc"), "w") as f:
            f.write('"n": "y"\n')
        ask = "\nprint('GOT', repr(input('q> ')))\n"
        # The control: the chat's first lines, without the INPUTRC line, show the hole
        lines = chat.splitlines(keepends=True)
        upto = next(i for i, ln in enumerate(lines) if ln.startswith("import readline"))
        head = lines[:upto + 1]
        control = os.path.join(tmp, "control.py")
        with open(control, "w") as f:
            f.write("".join(ln for ln in head if "INPUTRC" not in ln) + ask)
        got = ask_in_terminal(control, home)
        if got != "y":
            print(f"SKIP typed-key cases: without the INPUTRC line the answer was {got!r}, not 'y': "
                  f"this readline does not apply the ~/.inputrc binding here")
        else:
            real = os.path.join(tmp, "real.py")
            with open(real, "w") as f:
                f.write("".join(head).replace(IMAGE_PATH, INPUTRC) + ask)
            check("typed-n-stays-n", ask_in_terminal(real, home) == "n",
                  "the home's .inputrc changed what was typed at the question")
            # the programs that do not import readline are not touched by the file either
            plain = os.path.join(tmp, "plain.py")
            with open(plain, "w") as f:
                f.write(ask)
            check("without-readline-typed-n-stays-n", ask_in_terminal(plain, home) == "n",
                  "input() without readline read the file")

    print(f"inputrc cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
