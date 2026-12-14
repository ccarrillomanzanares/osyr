"""Who is at the keyboard: the person of the active session on seat0 (logind), and who is in which group.

For the system services that run as root with nobody to ask (disk mounting, notices): "the person on screen" is the
person whose session is active on seat0. When nobody is logged in the active session is the login screen's
(osyr-greeter, outside the people's uid range) and there is nobody. Reads logind and the account files only; never a
home. Tests point LOGINCTL and PASSWD at stand-ins (a module value, never the environment: root code).
"""
import re
import subprocess

from . import multiuser as mu

LOGINCTL = "/usr/bin/loginctl"
SEAT = "seat0"
PASSWD = "/etc/passwd"
GROUP_FILE = "/etc/group"
SESSION_ID = re.compile(r"[A-Za-z0-9_.:-]{1,32}\Z")


def _show(args):
    try:
        p = subprocess.run([LOGINCTL, *args], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return {}
    if p.returncode != 0:
        return {}
    return dict(line.split("=", 1) for line in p.stdout.splitlines() if "=" in line)


def account(name_or_uid):
    """(name, uid, gid, home) of an account in PASSWD, or None."""
    for f in mu._table(PASSWD):
        if len(f) > 5 and f[2].isdigit() and f[3].isdigit() and (f[0] == name_or_uid or f[2] == str(name_or_uid)):
            return f[0], int(f[2]), int(f[3]), f[5]
    return None


def is_person_uid(uid):
    return mu.FIRST_UID <= uid <= mu.LAST_UID


def active_person():
    """(name, uid) of the person on screen: the user of the active local session on seat0, or None
    (nobody logged in, the login screen, a remote session)."""
    sid = _show(["show-seat", SEAT, "-p", "ActiveSession"]).get("ActiveSession", "")
    if not SESSION_ID.match(sid):
        return None
    s = _show(["show-session", sid, "-p", "User", "-p", "Class", "-p", "Remote"])
    if s.get("Class") != "user" or s.get("Remote", "no") != "no" or not s.get("User", "").isdigit():
        return None
    acct = account(int(s["User"]))
    if acct is None or not is_person_uid(acct[1]):
        return None
    return acct[0], acct[1]


def in_group(name, group):
    """True when the account is a listed member of the group or has it as its primary group."""
    acct = account(name)
    for f in mu._table(GROUP_FILE):
        if len(f) > 3 and f[0] == group:
            if name in f[3].split(","):
                return True
            if acct is not None and f[2] == str(acct[2]):
                return True
    return False


def is_admin(name):
    return in_group(name, mu.ADMIN_GROUP)


def is_everyday(name):
    """May change the everyday settings: a person (osyr-people) or an administrator."""
    return in_group(name, mu.GROUP) or is_admin(name)
