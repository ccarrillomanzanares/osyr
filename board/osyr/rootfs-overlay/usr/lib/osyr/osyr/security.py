"""osyr sys sudo — how often the assistant's administrator commands ask for the password.

The chat does not keep the password: the person types it to sudo itself, in the
terminal, and sudo remembers it for the chat's window. This module only decides how long
that memory lasts for the commands the assistant asks to run as administrator. Three values,
kept in /etc/osyr/security.conf (a file of root's):

- always: the password is typed for every administrator command, and forgotten at once.
- task:   once for each thing the person asks (until the turn ends), then forgotten (and after each shell command
  run as administrator, as with 'minutes').
- minutes: remembered for 5 minutes (sudo's own timer, set in /etc/sudoers.d/00-osyr-defaults), except after a shell
  command run as administrator (lib/shell.py end_line: sudo -k, whatever the value is).

What no value changes: every administrator command is still shown and answered yes or no.
A command that was not approved as administrator cannot use the memory at all: it runs
without the chat's terminal (lib/shell.py).

Changing the value asks for the password every time, whatever the value is, and the person
cannot answer "always" to that question (osyr-chat). The file is only written as root by
the command's own second half, started by its first half after `sudo -k` and a fresh password.
"""
import argparse
import json
import os
import subprocess

from .result import Result, fail

# sudo by its full path: the user's PATH is theirs to change. Only the tests set the
# override (a pretend sudo); under sudo itself the environment is cleared.
SUDO = os.environ.get("OSYR_TEST_SUDO") or "/usr/bin/sudo"
OSYR = "/usr/bin/osyr"
CONF = os.environ.get("OSYR_SECURITY_CONF", "/etc/osyr/security.conf")
KEY = "SUDO_PASSWORD"
VALUES = ("always", "task", "minutes")
DEFAULT = "minutes"      # what ships (4 Dec 2026: five minutes, as before)
MEANING = {
    "always": "The assistant's administrator commands ask for your password every time.",
    "task": "The assistant's administrator commands ask for your password once for each thing you ask, "
            "and again after your next message; but after a shell command it ran as administrator the password is "
            "forgotten, so the next shell command asks again.",
    "minutes": "After you type your password, the assistant's administrator commands do not ask for it "
               "again for 5 minutes, except after a shell command it ran as administrator: that one always "
               "forgets it, because whatever the command left running could use it.",
}
CHANGE = "To change it: osyr sys sudo always|task|minutes (it asks for your password)."

_state = {"typed": False}   # a password was typed for the assistant in this turn


def parse(text):
    """The value in the file. No value (or no file): the shipped one. A value that is not
    one of the three (a typo, a damaged file): the strictest, never a looser one."""
    value = None
    for line in (text or "").splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            k, v = line.split("=", 1)
            if k.strip() == KEY:
                value = v.strip().strip('"').strip("'").lower()
    if value is None:
        return DEFAULT
    return value if value in VALUES else "always"


def setting():
    try:
        with open(CONF) as f:
            return parse(f.read())
    except OSError:
        return DEFAULT


# --- what osyr-chat calls ------------------------------------------------------------------

def forget():
    """sudo -k: the remembered password of this window is gone."""
    try:
        subprocess.run([SUDO, "-k"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


def verify():
    """Before an administrator command: the password is typed here, in the terminal, to sudo
    itself (neither the model nor this program sees it). True if sudo is ready.
    With 'always' sudo is made to ask; with 'task' it asks for the first one of the turn,
    even if the person's own sudo left the password remembered before."""
    mode = setting()
    if mode == "always" or (mode == "task" and not _state["typed"]):
        forget()
    try:
        ok = subprocess.run([SUDO, "-v"]).returncode == 0
    except (OSError, KeyboardInterrupt):
        return False
    _state["typed"] = _state["typed"] or ok
    return ok


def after_command():
    """After each tool call: with 'always' the password is forgotten as soon as the command is done."""
    if setting() == "always" and _state["typed"]:
        forget()
        _state["typed"] = False


def turn_ended():
    """The person's next message starts a new turn: with 'task' (and 'always') the password goes."""
    if setting() in ("always", "task") and _state["typed"]:
        forget()
    _state["typed"] = False


def outside_content_read():
    """The place where the rule "outside content was read after the password was typed" hooks in
    (a later task: nothing in the tree tracks outside content yet). With 'task' the password
    is forgotten at once, before the turn ends. Nothing calls it yet."""
    if setting() == "task" and _state["typed"]:
        forget()
        _state["typed"] = False


# --- osyr sys sudo [always|task|minutes] ---------------------------------------------------

def write(value, path=None):
    """The file, replaced whole (root only: /etc/osyr belongs to root)."""
    path = path or CONF
    tmp = path + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644), "w") as f:
        f.write("# OSYR: how often the assistant's administrator commands ask for your password.\n"
                "# always | task | minutes. Change it with: osyr sys sudo <value>\n"
                f"{KEY}={value}\n")
    os.replace(tmp, path)


def show(args):
    value = setting()
    return Result(True, "OK", {"sudo_password": value, "values": list(VALUES)},
                  CHANGE, text=f"{value}: {MEANING[value]}\n{CHANGE}")


def change(args):
    value = args.value
    if os.geteuid() == 0:
        if not args.elevated:
            return fail("RUN_WITHOUT_SUDO", f"Run it without sudo: osyr sys sudo {value}. It asks for the password itself.",
                        text="Run it without sudo: it asks for the password itself.")
        try:
            write(value)
        except OSError as e:
            return fail("WRITE_FAILED", None, {"error": str(e)}, text=f"Could not write {CONF}: {e}")
        return Result(True, "OK", {"sudo_password": value}, text=f"{value}: {MEANING[value]}")
    # Not root: the password is asked now, whatever it was before and whatever the setting is
    forget()
    try:
        asked = subprocess.run([SUDO, "-v"]).returncode == 0
    except (OSError, KeyboardInterrupt):
        asked = False
    if not asked:
        return fail("SUDO_FAILED", "The user did not give the administrator password. Do not ask for it in the chat.",
                    text="The password was not given: nothing was changed.")
    try:
        p = subprocess.run([SUDO, "-n", OSYR, "sys", "sudo", value, "--elevated", "--json"],
                           capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
        res = json.loads(p.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError):
        res = {"ok": False, "code": "WRITE_FAILED", "data": {}}
    # What this question left in sudo's memory is not carried into the next command
    forget()
    _state["typed"] = False
    if not res.get("ok"):
        return fail(res.get("code") or "WRITE_FAILED", None, res.get("data"), text="Nothing was changed.")
    return Result(True, "OK", {"sudo_password": value}, text=f"{value}: {MEANING[value]}")


def register(s):
    p = s.add_parser("sudo", help="how often the assistant's administrator commands ask for the password")
    p.add_argument("value", nargs="?", choices=VALUES, help="always, task (until your next message) or minutes (5)")
    p.add_argument("--elevated", action="store_true", help=argparse.SUPPRESS)
    p.set_defaults(func=lambda a: change(a) if a.value else show(a))
