"""OSYR — the people of this computer: `osyr people` (docs/MULTIUSER-PLAN.md 2.1, 2.3.4) and its root side.

Everyone may list the people and who administers (names and roles, nothing more). Adding, removing, making someone
an administrator or resetting a password are an administrator's: `osyr people` asks its questions in the terminal and
runs /usr/lib/osyr/osyr-people-root with sudo, which asks the administrator's own password (no rule without a
password: sudoers' %wheel line). They are refused from the chat (lib/cli.py, the chat's refused list), and refused
on the USB stick, which keeps its one person (install OSYR first).

The root side (osyr-people-root, and osyr-install for the first person) is in this module too, so both run the same
steps:
- add: `useradd -M` in osyr-people (and wheel for an administrator), the password set with chpasswd from stdin, no
  password ageing, then `osyr-homekey create` (the home is made encrypted while empty and the skeleton copied into
  it), then the recovery phrase is shown once and the person types two of its groups back. If that does not happen,
  nothing is kept: the new account, its home and its key file go. That password and that phrase are the
  administrator's: they work only until the person's first login, which asks for a password of their own and gives
  them a new phrase of their own (osyr-homekey passwd while must_change is set; the step is own_phrase_step here).
- remove: asked each time (D6): keep the home, still encrypted, with its key file beside it in
  /home/.osyr-removed/<name>-<date> (root's, 0700), or delete both. A key file that does not read as one but names
  them exactly is never deleted: it goes to /home/.osyr-removed too. The last administrator and yourself are refused.
- password: the administrator's reset without the phrase (`osyr-homekey reset`): the old home and its key file are
  moved together to /home/.osyr-removed (still openable with the old phrase), a new empty home is made, and the new
  phrase is shown and confirmed (temporary too, as for add).
- linger-clear (at boot, osyr-linger-clear.service): no person lingers (a lingering person's user manager would keep
  their home's programs running while nobody is logged in).

Secrets are typed in the terminal of the root side and go only to programs' standard input (chpasswd, the helper
through multiuser.call_helper): never on a command line, in the environment or in a log. The journal gets what was
done and by whom, never a password or a phrase.
"""
import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import time

from . import factorypw, yesno
from . import multiuser as mu
from .result import Result, fail

ROOT_HELPER = "/usr/lib/osyr/osyr-people-root"
INSTALL_INFO = "/etc/osyr/install.conf"
CRONTABS = "/var/spool/cron/crontabs"
SHELL = "/bin/bash"
# Every person's groups: osyr-people (the login and the everyday sudo rules follow it). Not audio, video, render,
# input or systemd-journal: the microphone, camera, sound card and GPU come with the session on screen (udev's
# uaccess, through logind), and the journal is an administrator's.
PERSON_GROUPS = (mu.GROUP,)
# By their full paths: the root side runs as root with sudo's PATH
TOOLS = {"useradd": "/usr/sbin/useradd", "userdel": "/usr/sbin/userdel", "chpasswd": "/usr/sbin/chpasswd",
         "chage": "/usr/bin/chage", "gpasswd": "/usr/bin/gpasswd"}
# chage: no minimum, maximum, warning, inactivity or expiry (2.3.3: a forced change is the key file's must_change,
# never shadow's ageing, which PAM would ask for without the helper seeing the new password)
NO_AGEING = ("-m", "-1", "-M", "-1", "-W", "-1", "-I", "-1", "-E", "-1")
CONFIRM_TRIES = 3
NAME_HELP = {
    "BAD_NAME": "A user name is lowercase letters, digits, '-' or '_', starting with a letter, at most 32 "
                "characters (for example: ana, luis, mar-2).",
    "SYSTEM_NAME": "That name belongs to the system. Choose another one.",
    "EXISTS": "There is already an account or a group with that name. Choose another one.",
}
CODE_TEXT = {
    "WEAK_PASSWORD": "The password is too easy to guess: it also locks the person's files. Use a few ordinary words "
                     f"in a row, at least {mu.PASSWORD_MIN_LEN} characters.",
    "BUSY": "That person is logged in: they must log out first.",
    "EXISTS": "There is already a home or a key for that name.",
    "NOT_A_PERSON": "That account is not one of the people of this computer.",
    "NO_KEYFILE": "That person's home has no key file.",
    "RATE_LIMITED": "Too many tries: wait a minute and try again.",
    "SAME_PASSWORD": "That is your current password: choose a different one, one that only you know.",
}
# A recovery phrase still owed to the person (in their own home, theirs to see): written before the first change of an
# administrator's password, removed once the new phrase was typed back. Left there (a power cut, Ctrl+D, a phrase
# never shown), the next login makes another one (osyr-session, the passwd wrapper, osyr-firstboot). It is the
# person's reminder, not a lock: the helper already took the administrator's phrase away in the change itself.
PHRASE_DUE = ".local/state/osyr/phrase-due"


def password_problem(password, name=""):
    """Why this password cannot lock a person's files, in a sentence, or None. The rule is factorypw's (M6: not the
    factory one, not the name, not a keyboard row or a word everyone tries) and at least mu.PASSWORD_MIN_LEN
    characters, since it is also the key to the home on the disk."""
    if not password:
        return "No password typed."
    if "\n" in password or "\r" in password:
        return "A password cannot have a line break."
    if len(password) < mu.PASSWORD_MIN_LEN:
        return (f"At least {mu.PASSWORD_MIN_LEN} characters: this password also locks the person's files. A few "
                "ordinary words in a row are easy to remember and hard to guess.")
    said = factorypw.refusal(password, name)
    return f"{said} This password also locks the person's files." if said else None


def ageing_fields(shadow_line):
    """The names of the password-ageing fields set in one /etc/shadow line (none for a person, 2.3.3): min, max,
    warn, inactive, expire, and a last-change of 0 (which forces a change at the next login)."""
    f = shadow_line.rstrip("\n").split(":")
    f += [""] * (9 - len(f))
    out = [n for n, v in zip(("min", "max", "warn", "inactive", "expire"), f[3:8]) if v.strip() not in ("", "-1")]
    if f[2].strip() == "0":
        out.insert(0, "lastchg")
    return out


def installed(install_info=INSTALL_INFO):
    """True on an installed disk; the USB stick (no install record) keeps its one person."""
    return os.path.exists(install_info)


# --- the root side ---------------------------------------------------------------------------------------------

class System:
    """Where the root side acts: the account files, the homes, the removed-homes folder, the key files and the
    helper. The defaults are this computer's; osyr-install gives a target root (every program run in it with
    chroot) and the tests give folders, a pretend runner and tests/doubles/homekey_fake.py."""

    def __init__(self, prefix="", run=None, helper=None, helper_env=None, chroot=None):
        self.prefix = prefix.rstrip("/")
        p = self.path
        self.passwd, self.group, self.shadow = p("/etc/passwd"), p("/etc/group"), p("/etc/shadow")
        self.home, self.removed, self.homekeys = p("/home"), p(mu.REMOVED), p(mu.HOMEKEYS)
        self.linger, self.crontabs, self.install_info = p(mu.LINGER), p(CRONTABS), p(INSTALL_INFO)
        self.helper, self.helper_env, self.chroot = helper, helper_env, chroot
        self._run = run

    def path(self, absolute):
        return self.prefix + absolute

    def run(self, argv, input=None):
        """(returncode, output) of a system tool; the secret, if any, only on its standard input."""
        if self._run:
            return self._run(list(argv), input)
        if self.chroot:
            argv = ["/usr/sbin/chroot", self.chroot, *argv]
        try:
            p = subprocess.run(argv, input=input, capture_output=True, text=True, timeout=120,
                               env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C"})
        except (OSError, subprocess.SubprocessError) as e:
            return 127, str(e)
        return p.returncode, (p.stderr or p.stdout).strip()[-400:]

    def helper_call(self, command, args=(), secrets=()):
        return mu.call_helper(command, tuple(args), tuple(secrets), helper=self.helper, env=self.helper_env)

    def people(self):
        return mu.people(self.passwd, self.group)

    def encryption_problem(self):
        """Why this computer cannot give a new person an encrypted home, or None. A system installed before v0.60
        has no state folder for the key files, or a /home made without ext4's encrypt feature."""
        if not os.path.isdir(self.path(mu.STATE)):
            return "it has no folder for the home keys"
        if not self.prefix:   # (the tests' pretend computers have no real file system to ask)
            try:
                from . import homekey
                if not homekey.Kernel(self.home).supports_encryption(self.home):
                    return "its /home was made without encryption support"
            except OSError as e:
                return f"its /home could not be checked ({e.strerror})"
        return None

    def admins(self):
        return mu.admins(self.passwd, self.group)

    def uid_of(self, name):
        return dict(self.people()).get(name)


class TermIO:
    """The root side's questions, in the terminal it was started from (sudo keeps it): text on stderr, so stdout
    carries only the one JSON line; passwords without echo. Without a terminal (a script, a test) lines are read
    from stdin."""

    def __init__(self, inp=None, out=None):
        self.inp, self.out = inp or sys.stdin, out or sys.stderr

    def say(self, text=""):
        print(text, file=self.out, flush=True)

    def ask(self, prompt):
        self.out.write(prompt)
        self.out.flush()
        line = self.inp.readline()
        if not line:
            raise EOFError
        return line.rstrip("\r\n")

    def secret(self, prompt):
        if self.inp is sys.stdin and sys.stdin.isatty():
            from .term import read_password
            old = sys.stdout
            sys.stdout = self.out   # (read_password draws its stars on stdout)
            try:
                return read_password(prompt)
            finally:
                sys.stdout = old
        return self.ask(prompt)

    def clear(self):
        if hasattr(self.out, "isatty") and self.out.isatty():
            self.out.write("\033[H\033[2J\033[3J")
            self.out.flush()


def log(what):
    """One line to the journal (authpriv): what was done, by whom; never a secret."""
    by = os.environ.get("SUDO_USER") or "root"
    try:
        import syslog
        syslog.openlog("osyr-people", 0, syslog.LOG_AUTHPRIV)
        syslog.syslog(syslog.LOG_NOTICE, f"{what} (by {by})")
        syslog.closelog()
    except (ImportError, OSError):
        pass


def read_password_file(path):
    """A password from a file (scripted installs and tests: --password-file); the first line, without its end."""
    with open(path, encoding="utf-8") as f:
        return f.readline().rstrip("\r\n")


def ask_new_password(io, name, tries=3):
    """The new password typed twice, checked; None if not given."""
    io.say(f"Choose {name}'s password. It also locks {name}'s files on the disk: use a few ordinary words in a row, "
           f"at least {mu.PASSWORD_MIN_LEN} characters. Nobody can open the files without it or the recovery phrase.")
    for _ in range(tries):
        try:
            p1 = io.secret("Password: ")
        except EOFError:
            return None
        if not p1:
            return None
        problem = password_problem(p1, name)
        if problem:
            io.say(problem)
            continue
        try:
            p2 = io.secret("Repeat it: ")
        except EOFError:
            return None
        if p1 == p2:
            return p1
        io.say("They do not match.")
    return None


def confirm_phrase(io, phrase, name, tries=CONFIRM_TRIES, rng=None, temporary=False):
    """Shows the recovery phrase and asks two of its groups back (D8). True once they are right; Enter shows it
    again; 'cancel' or too many wrong answers: False; the end of the input (Ctrl+D): None. temporary: an
    administrator's (add, reset), which works only until the person's first login."""
    groups = phrase.split("-")

    def show():
        io.say(f"\n{name}'s RECOVERY PHRASE. Write it down on paper now and keep it somewhere safe, away from the "
               "computer:")
        io.say(f"\n        {phrase}\n")
        if temporary:
            io.say(f"It is TEMPORARY: it opens {name}'s files (the login screen's \"forgot password\") only until "
                   f"{name}'s first login, where {name} chooses a password of their own and gets a new phrase of "
                   "their own; this one then stops working. Give it to them with the password. It is shown only "
                   "this once: OSYR keeps no copy.")
            return
        io.say(f"If {name} forgets the password, this phrase opens {name}'s files again (the login screen's \"forgot "
               "password\"). It is shown only this once: OSYR keeps no copy, and an administrator cannot open the "
               "files without it.")
    show()
    for _ in range(tries):
        picks = mu.confirm_picks(rng)
        answers = []
        try:
            for i in picks:
                a = io.ask(f"To check it is written down, type group number {i + 1} of {len(groups)} "
                           "(Enter to see the phrase again, 'cancel' to stop): ")
                if a.strip().lower() == "cancel":
                    return False
                if not a.strip():
                    break
                answers.append(a)
        except EOFError:
            return None
        if len(answers) == len(picks) and mu.confirm_ok(phrase, picks, answers):
            io.clear()
            io.say("Recovery phrase checked; it is off the screen now.")
            return True
        if answers:
            io.say("That is not right.")
        show()
    return False


def show_new_phrase(io, phrase, name, rounds=5):
    """A person's own new phrase (the old one no longer works): confirm_phrase, shown again until two groups are
    typed back, up to `rounds` times; Ctrl+D stops. True when checked."""
    for _ in range(rounds):
        ok = confirm_phrase(io, phrase, name)
        if ok:
            return True
        if ok is None:
            return False
        io.say("The old phrase no longer works: write this one down. It is shown again.")
    return False


def phrase_due_path(home=None):
    return os.path.join(home or os.path.expanduser("~"), PHRASE_DUE)


def phrase_is_due(home=None):
    return os.path.isfile(phrase_due_path(home))


def mark_phrase_due(home=None):
    """(as the person) Written before the first change of an administrator's password: True when it is there."""
    from . import ownfolders
    path = phrase_due_path(home)
    try:
        ownfolders.makedirs(os.path.dirname(path))
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        os.close(fd)
        return True
    except OSError:
        return False


def phrase_done(home=None):
    with contextlib.suppress(FileNotFoundError, IsADirectoryError):
        os.unlink(phrase_due_path(home))


def own_phrase_step(io, name, phrase=None, password=None, call=None):
    """The person's own recovery phrase, at the end of their first password change (2.3.3): `phrase` is the one
    osyr-homekey passwd just made (the administrator's stopped working with it); without one (a phrase still owed
    from a change that was cut short) a new one is made now from `password` (`call`, default call_recovery: the
    old one stops working). Shown once, two groups typed back (show_new_phrase); the reminder (PHRASE_DUE) goes only
    then. Returns OK, PHRASE_NOT_CONFIRMED, or the helper's code (BAD_SECRET...)."""
    if phrase is None:
        if not password:
            return "USAGE"
        res, phrase = (call or call_recovery)(password)
        code = res.get("code")
        if code == "NO_KEYFILE":     # a home with no key file (not encrypted): no phrase to make
            phrase_done()
            return "OK"
        if not res.get("ok"):
            return code or "IO"
        if not phrase:
            return "IO"
    io.say("Now your own RECOVERY PHRASE: the one the administrator saw no longer opens your files.")
    ok = show_new_phrase(io, phrase, name)
    phrase = None
    if ok:
        phrase_done()
        return "OK"
    io.say("Your new phrase is in force but was not checked: at your next login a new one is made and shown "
           "again (or run: osyr people recovery).")
    return "PHRASE_NOT_CONFIRMED"


def write_new_file(path, text):
    """A new file, 0600, never an existing one or through a link (--phrase-file)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text + "\n")


def _home_id(sys_, name):
    res, _ = sys_.helper_call("status", [name])
    for row in res.get("people") or ():
        if row.get("user") == name and isinstance(row.get("home_id"), str) and mu.HOME_ID_RE.match(row["home_id"]):
            return row["home_id"]
    return None


def clear_ageing(sys_, name):
    rc, out = sys_.run([TOOLS["chage"], *NO_AGEING, name])
    return None if rc == 0 else f"chage: {out}"


def set_password(sys_, name, password):
    """The account's password, from stdin (chpasswd), with no ageing fields."""
    rc, out = sys_.run([TOOLS["chpasswd"]], input=f"{name}:{password}\n")
    if rc != 0:
        return f"chpasswd: {out}"
    return clear_ageing(sys_, name)


LAST_UID = mu.STATE + "/last-uid"   # the highest uid ever given to a person here: never given again


def next_uid(sys_):
    """The uid for a new person: above every person's now and every one given before (a removed person's uid is never
    reused: files, crontabs or a key file left with it would go to the newcomer). None when the range is full."""
    used = [u for _n, u in sys_.people()]
    try:
        with open(sys_.path(LAST_UID)) as f:
            used.append(int(f.read().strip()))
    except (OSError, ValueError):
        pass
    try:
        with open(sys_.passwd) as f:   # (any account in the people's range, in osyr-people or not)
            used += [int(f[2]) for f in (ln.split(":") for ln in f) if len(f) > 2 and f[2].isdigit()
                     and mu.FIRST_UID <= int(f[2]) <= mu.LAST_UID]
    except OSError:
        pass
    uid = max([mu.FIRST_UID - 1] + used) + 1
    return uid if uid <= mu.LAST_UID else None


def record_uid(sys_, uid):
    path = sys_.path(LAST_UID)
    try:
        with open(path) as f:
            if int(f.read().strip()) >= uid:
                return
    except (OSError, ValueError):
        pass
    try:
        tmp = path + ".osyr-tmp"
        with open(tmp, "w") as f:
            f.write(f"{uid}\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except OSError as e:
        log(f"could not record uid {uid} as used: {e}")


def create_account(sys_, name, password, admin=False, must_change=False):
    """The account and its encrypted home. (result, phrase): result {"ok", "code", ...}; phrase the recovery phrase
    (shown once, then dropped) or None. On any failure nothing is left: the account is removed again.
    must_change: the password is an administrator's choice (osyr people add), so the person chooses their own at
    their first login (the key file's must_change, 2.3.3); False when the person typed it (the installer)."""
    refusal = mu.name_refusal(name, sys_.passwd, sys_.group)
    if refusal:
        return mu.result("USAGE", reason=refusal, detail=NAME_HELP[refusal]), None
    problem = password_problem(password, name)
    if problem:
        return mu.result("WEAK_PASSWORD", detail=problem), None
    groups = ",".join(PERSON_GROUPS + ((mu.ADMIN_GROUP,) if admin else ()))
    uid = next_uid(sys_)
    if uid is None:
        return mu.result("IO", detail="no free user number is left for a person"), None
    # -M: no home made by useradd (the helper makes it, encrypted while empty); -U: the person's own group (same
    # number as the uid when free); -u: never a number a removed person had
    rc, out = sys_.run([TOOLS["useradd"], "-M", "-U", "-u", str(uid), "-d", f"/home/{name}", "-s", SHELL, "-G", groups,
                        name])
    if rc != 0:
        return mu.result("IO", detail=f"useradd: {out}"), None
    record_uid(sys_, uid)
    # The password only once the home exists (useradd leaves the account locked until then): an account that can
    # log in never exists without its encrypted home
    res, phrase = sys_.helper_call("create", [name, *(("--must-change",) if must_change else ())], [password])
    if not res.get("ok") or not phrase:
        sys_.run([TOOLS["userdel"], name])
        if res.get("ok"):
            undo_home(sys_, name, res.get("home_id"))
            res = mu.result("IO", detail="the helper gave no recovery phrase")
        return res, None
    why = set_password(sys_, name, password)
    if why:
        sys_.helper_call("lock", [name])
        sys_.run([TOOLS["userdel"], name])
        undo_home(sys_, name, res.get("home_id"))
        return mu.result("IO", detail=why), None
    return res, phrase


def undo_home(sys_, name, home_id=None):
    """A home made a moment ago, and its key file: deleted (it holds only the skeleton)."""
    home = os.path.join(sys_.home, name)
    if os.path.isdir(home) and not os.path.islink(home):
        shutil.rmtree(home, ignore_errors=True)
    if home_id:
        try:
            os.unlink(mu.keyfile_path(home_id, sys_.homekeys))
        except (OSError, ValueError):
            pass


def undo_create(sys_, name):
    """The person made by create_account, removed again (the phrase was not confirmed)."""
    home_id = _home_id(sys_, name)
    sys_.helper_call("lock", [name])
    sys_.run([TOOLS["userdel"], name])
    undo_home(sys_, name, home_id)


def update_admins_record(sys_):
    """install.conf's ADMINS= follows wheel (the installer writes it; osyr-getty and the update read it)."""
    path = sys_.install_info
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except OSError:
        return
    lines = [ln for ln in lines if not ln.startswith("ADMINS=")] + ["ADMINS=" + ",".join(sys_.admins())]
    tmp = path + ".osyr-tmp"
    try:
        with open(tmp, "w") as f:
            f.write("\n".join(lines) + "\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError:
        pass


def accounts_note(install_info=None, removed=None, uid=None):
    """Written down AHEAD of an account change (useradd, userdel, gpasswd, chpasswd): the change is for the other
    system slot too (image.pending_add, on /home: both slots see it, synced). A power cut, a SIGKILL or Ctrl-C
    between the change and its carry (accounts_carry) then loses nothing: the next change, update image or the next
    start (osyr-accounts-merge) carries it. A note for a change that did not happen is harmless (the other slot
    merges this one's accounts, unchanged). A removal names the person and their uid (accounts_unnote takes it back
    if userdel fails). Only on an installed disk. Returns the note (slot, removed, uid), or None when nothing was
    written (the USB stick; a failure, logged: the change goes on and its carry still marks the other slot)."""
    if not installed(INSTALL_INFO if install_info is None else install_info):
        return None
    try:
        from . import image
        _sig, cur, _other = image.state()
        image.pending_add(cur, removed, uid)
        return (cur, removed, uid)
    except Exception as e:  # noqa: BLE001
        log(f"could not write down the account change for the other system: {type(e).__name__}: {e}")
        return None


def accounts_unnote(note):
    """A removal written down ahead whose userdel failed: the person is still here, so no carry may drop them on
    the other slot (image.pending_withdraw)."""
    if not note or not note[1]:
        return
    try:
        from . import image
        image.pending_withdraw(*note)
    except Exception as e:  # noqa: BLE001
        log(f"could not take back the removal of {note[1]} written down for the other system: "
            f"{type(e).__name__}: {e}")


class NoteNotWritten(Exception):
    """accounts_changing(reduces=True): the note for the other slot could not be written, so the change is refused."""


@contextlib.contextmanager
def accounts_changing(install_info=None, removed=None, uid=None, reduces=False):
    """Around the commands that change accounts (people add, remove, admin, password): the note is written before
    the block (accounts_note; yielded), the carry runs after it in a `finally`, so Ctrl-C (KeyboardInterrupt) or an
    error half way does not skip it. A carry that does not finish leaves the note for the next one.
    On an installed disk whose note could not be written (/home not mounted in a rescue start, read-only, full):
    a change that takes something away (`reduces`: people remove, admin off) raises NoteNotWritten before the block,
    nothing changed (fail closed: nothing could bring it to the other slot after a crash, where the person would keep
    their account or wheel); any other change goes on and the carry gets the note from memory (it marks the other
    slot and drops the removal although nothing is on disk)."""
    note = accounts_note(install_info, removed, uid)
    unwritten = None
    if note is None and installed(INSTALL_INFO if install_info is None else install_info):
        if reduces:
            raise NoteNotWritten()
        try:
            from . import image
            unwritten = (image.state()[1], removed, uid)
        except Exception as e:  # noqa: BLE001  (nor can the carry find the other slot then; it logs that)
            log(f"could not tell which system this is: {type(e).__name__}: {e}")
        log("the account change was not written down: it is carried to the other system from memory now")
    try:
        yield note
    finally:
        if unwritten:
            accounts_carry(install_info, unwritten=unwritten)
        else:
            accounts_carry(install_info)


NOTE_REFUSED = ("This change could not be written down for the other system (is /home mounted and writable?), so "
                "it was not made: the other system would keep the old access after a restart. Nothing was changed.")


def accounts_changed(install_info=None, removed=None, wait=None, uid=None, note=True):
    """accounts_note (unless note=False) and accounts_carry, one after the other: for a change already made. The
    commands that change accounts write the note BEFORE the change (accounts_changing)."""
    if note:
        accounts_note(install_info, removed, uid)
    return accounts_carry(install_info, wait)


def accounts_carry(install_info=None, wait=None, unwritten=None):
    """The other system slot's accounts are now older than this one's (A/B, 2.3.5 (d)): its root is mounted and
    marked (image.mark_stale), so its next start merges this slot's accounts first. A merge only adds people, so a
    person removed here (written down with their uid) is taken out of the other slot's account files at once
    (image.drop_account): otherwise an update or a rollback would bring them back, able to log in. Only on an
    installed disk; never fails the change itself (a mark or a removal that could not be written is logged).
    It carries what was written down (accounts_note) and the notes go only once carried. While `osyr update image`
    uses the other slot (apply writes it for minutes; keep and rollback merge into it) it is not mounted here: the
    update carries the change once it lets go of the slot (image.accounts_later, which calls this). Whoever gets
    the slot carries everything written down on this system; what the OTHER system wrote down and never carried
    waits for this system's next start (its merge comes before any login; merged now it would undo the change just
    made here). `unwritten`: the (slot, removed, uid) of a change accounts_changing could not write down, carried as
    if it had been. True when the other slot was marked now."""
    if not installed(INSTALL_INFO if install_info is None else install_info):
        return False
    try:
        from . import image, slots
        sig, cur, other = image.state()
        with image.other_slot_free(image.SLOT_WAIT if wait is None else wait) as free:
            if not free:
                log("the other system is in use by osyr update image: its accounts are marked stale (and the people "
                    "removed here taken out of them) once the update lets go of it")
                return False
            entries = image.pending_take()
            mine = [(n, u) for s, n, u in entries + ([unwritten] if unwritten else []) if s == cur]
            theirs = [e for e in entries if e[0] != cur]
            if mine:
                mounts = image.Mounts()
                try:
                    where = mounts.mount(slots.part(sig, slots.PART[other]), f"{image.WORK}/accounts-mark")
                    for name, u in mine:
                        if name:
                            image.drop_account(where, name, u)
                    image.mark_stale(where, cur)
                finally:
                    mounts.close()
            image.pending_done(theirs)    # (a carry cut short above leaves it all taken, for the next one)
            if theirs:
                log(f"account changes made on system {other.upper()} are not on this one yet: they are merged at "
                    f"this system's next start")
        return bool(mine)
    except Exception as e:  # noqa: BLE001
        log(f"could not mark the other system's accounts as stale: {type(e).__name__}: {e}")
        return False


def _caller(sys_):
    """The administrator running the root side (from sudo), or None for root itself."""
    uid = os.environ.get("SUDO_UID", "")
    if uid.isdigit():
        return next((n for n, u in sys_.people() if u == int(uid)), f"uid {uid}")
    return None


def root_add(sys_, io, name, admin=False, phrase_file=None, password_file=None):
    if not installed(sys_.install_info):
        return mu.result("USAGE", reason="STICK", detail="OSYR runs from the USB stick: install it first (osyr-install)")
    why = sys_.encryption_problem()
    if why:
        return mu.result("USAGE", reason="NO_ENCRYPTION",
                         detail=f"This computer was installed with a version of OSYR older than v0.60 ({why}), so a "
                                f"new person cannot get an encrypted home. Several people need OSYR installed again "
                                f"(osyr-install), after a copy of your files on a USB disk.")
    refusal = mu.name_refusal(name, sys_.passwd, sys_.group)
    if refusal:
        return mu.result("USAGE", reason=refusal, detail=NAME_HELP[refusal])
    if phrase_file and os.path.lexists(phrase_file):
        return mu.result("USAGE", detail=f"{phrase_file} already exists: the phrase goes to a new file")
    if password_file:
        try:
            password = read_password_file(password_file)
        except OSError as e:
            return mu.result("USAGE", detail=f"cannot read {password_file}: {e.strerror}")
        problem = password_problem(password, name)
        if problem:
            return mu.result("WEAK_PASSWORD", detail=problem)
    else:
        password = ask_new_password(io, name)
    if not password:
        return mu.result("USAGE", reason="NO_PASSWORD", detail="No password chosen: nobody was added.")
    # (written down before useradd: a person made here and never carried would be missing on the other system)
    with accounts_changing():
        return _add(sys_, io, name, password, admin, phrase_file)


def _add(sys_, io, name, password, admin, phrase_file):
    """root_add once the change is written down for the other slot."""
    # (an administrator typed this password: the person chooses their own at their first login)
    res, phrase = create_account(sys_, name, password, admin, must_change=True)
    del password
    if not res.get("ok"):
        log(f"add {name}: refused ({res.get('code')})")
        return res
    if phrase_file:
        try:
            write_new_file(phrase_file, phrase)
            ok = True
        except OSError as e:
            io.say(f"Could not write the phrase to {phrase_file}: {e.strerror}")
            ok = False
    else:
        try:
            ok = confirm_phrase(io, phrase, name, temporary=True)
        except KeyboardInterrupt:   # (stopped half way: nothing may stay)
            ok = False
    phrase = None
    if not ok:
        undo_create(sys_, name)
        log(f"add {name}: recovery phrase not confirmed, nothing kept")
        return mu.result("USAGE", reason="PHRASE_NOT_CONFIRMED",
                         detail="The recovery phrase was not checked: nobody was added. Try again with paper and pen "
                                "at hand.")
    log(f"add {name} (uid {res.get('uid')}{', administrator' if admin else ''})")
    update_admins_record(sys_)
    return mu.result("OK", user=name, uid=res.get("uid"), admin=bool(admin))


def keyfiles_of(sys_, name, uid, home_id=None):
    """The person's key files: (theirs, damaged). theirs: the one the helper names first, then any other whose uid or
    name is theirs, even one the helper would refuse (too weak, an older copy): none may stay for the next person.
    damaged: files that do not read as a key file but hold their name exactly as the helper writes it
    ("name":"<name>", mu.dump_keyfile). Those are never deleted, only moved away (root_remove): a damaged file is
    not surely theirs, and deleting another person's would end any chance to repair her home. A loose match (the
    name anywhere in the bytes: "al" is in base64 text and in "alba") claims nothing."""
    first = mu.keyfile_path(home_id, sys_.homekeys) if home_id else None
    out = [first] if first and os.path.exists(first) else []
    damaged = []
    try:
        names = sorted(os.listdir(sys_.homekeys))
    except OSError:
        return out, damaged
    token = b'"name":' + json.dumps(name).encode()     # (with the closing quote: "al" never matches "alba")
    for n in names:
        p = os.path.join(sys_.homekeys, n)
        if not n.endswith(".json") or p in out or os.path.islink(p) or not os.path.isfile(p):
            continue
        try:
            with open(p, "rb") as f:
                raw = f.read(1 << 20)
        except OSError:
            continue
        try:
            d = json.loads(raw.decode("utf-8"))
        except ValueError:
            d = None
        if isinstance(d, dict):
            if d.get("uid") == uid or d.get("name") == name:
                out.append(p)
        elif token in raw:
            damaged.append(p)
    return out, damaged


def root_remove(sys_, io, name, keep):
    """keep True: the home and its key file to REMOVED; False: both deleted. The front end asked which (D6)."""
    if keep is None:
        return mu.result("USAGE", detail="say --keep or --delete: the person's files are kept or deleted, asked "
                                         "each time")
    uid = sys_.uid_of(name)
    if uid is None:
        return mu.result("NOT_A_PERSON", detail=CODE_TEXT["NOT_A_PERSON"])
    me = _caller(sys_)
    if me == name:
        return mu.result("USAGE", reason="SELF", detail="You cannot remove yourself: another administrator can.")
    admins = sys_.admins()
    if name in admins and len(admins) == 1:
        return mu.result("USAGE", reason="LAST_ADMIN",
                         detail=f"{name} is the only administrator: make someone else an administrator first "
                                f"(osyr people admin NAME on).")
    home_id = _home_id(sys_, name)
    res, _ = sys_.helper_call("lock", [name])     # their programs end and their key leaves the kernel
    if not res.get("ok") and res.get("code") != "NO_KEYFILE":
        return res if res.get("code") != "BUSY" else mu.result("BUSY", detail="Some of that person's programs did not "
                                                                               "stop: try again in a minute.")
    # (written down before userdel, with the uid: a removal never carried would let the person back in on the other
    # system; taken back if userdel fails)
    try:
        with accounts_changing(removed=name, uid=uid, reduces=True) as note:
            rc, out = sys_.run([TOOLS["userdel"], name])
            if rc != 0:
                if sys_.uid_of(name) == uid:
                    accounts_unnote(note)   # (still here: nobody may drop them on the other slot)
                    return mu.result("IO", detail=f"userdel: {out}")
                # userdel failed after it had taken the account out of /etc/passwd (a later step: the group, the mail
                # spool): the removal stays written down, so the other slot drops the person too
                log(f"remove {name} (uid {uid}): userdel failed after removing the account ({out}); the removal is "
                    f"carried to the other system, the home and key file stay")
                return mu.result("IO", reason="PARTLY_REMOVED", user=name,
                                 detail=f"The account of {name} was removed, but userdel then failed ({out}): their "
                                        f"home and key file were left where they are (/home/{name}), for an "
                                        f"administrator to move away by hand.")
            return _remove_files(sys_, name, uid, keep, home_id)
    except NoteNotWritten:   # (raised before userdel: nothing changed)
        log(f"remove {name}: refused, the change could not be written down for the other system")
        # (the lock above had already ended their programs: said, since "nothing was changed" is about the account)
        return mu.result("IO", reason="NOTE_NOT_WRITTEN",
                         detail=NOTE_REFUSED + f" (The programs of {name} were closed; they can log in again.)")


def _remove_files(sys_, name, uid, keep, home_id):
    """root_remove once the account is gone: the home, key files, crontab and linger."""
    home = os.path.join(sys_.home, name)
    keyfiles, damaged = keyfiles_of(sys_, name, uid, home_id)
    crontab = os.path.join(sys_.crontabs, name)
    try:
        os.unlink(os.path.join(sys_.linger, name))
    except OSError:
        pass
    moved = None
    try:
        if keep:
            os.makedirs(sys_.removed, mode=0o700, exist_ok=True)
            os.chmod(sys_.removed, 0o700)
            moved = os.path.join(sys_.removed, mu.removed_name(name, time.localtime()))
            if os.path.lexists(moved):
                moved += f"-{os.getpid()}"
            if os.path.isdir(home) and not os.path.islink(home):
                os.rename(home, moved)
            else:
                os.makedirs(moved, mode=0o700)
            for i, kf in enumerate(keyfiles):                # the key file beside its home: together or not at all
                os.rename(kf, moved + (".json" if i == 0 else f".{i}.json"))
            for i, kf in enumerate(damaged, 1):
                os.rename(kf, f"{moved}.damaged-{i}.json")
                log(f"remove {name}: {os.path.basename(kf)} does not read as a key file but names {name}: moved "
                    f"with the home to {moved}.damaged-{i}.json")
            if os.path.isfile(crontab):
                os.rename(crontab, moved + ".crontab")
        else:
            if os.path.isdir(home) and not os.path.islink(home):
                shutil.rmtree(home)
            for f in (*keyfiles, crontab):
                if f and os.path.lexists(f):
                    os.unlink(f)
            if damaged:
                # not surely theirs (2.3.4): kept where removed homes go, root's only, for whoever repairs it
                os.makedirs(sys_.removed, mode=0o700, exist_ok=True)
                os.chmod(sys_.removed, 0o700)
                base = os.path.join(sys_.removed, mu.removed_name(name, time.localtime()))
                for i, kf in enumerate(damaged, 1):
                    dest = f"{base}.damaged-{i}.json"
                    if os.path.lexists(dest):
                        dest = f"{base}-{os.getpid()}.damaged-{i}.json"
                    os.rename(kf, dest)
                    log(f"remove {name}: {os.path.basename(kf)} does not read as a key file but names {name}: not "
                        f"deleted, moved to {dest}")
    except OSError as e:
        log(f"remove {name}: account removed, files not moved: {e}")
        return mu.result("IO", detail=f"The account was removed, but its files could not be "
                                      f"{'moved' if keep else 'deleted'}: {e}")
    log(f"remove {name} (uid {uid}): files {'kept in ' + moved if keep else 'deleted'}")
    update_admins_record(sys_)
    return mu.result("OK", user=name, kept=bool(keep), moved_to=moved)


def root_admin(sys_, io, name, on):
    if sys_.uid_of(name) is None:
        return mu.result("NOT_A_PERSON", detail=CODE_TEXT["NOT_A_PERSON"])
    admins = sys_.admins()
    if on and name in admins or not on and name not in admins:
        return mu.result("OK", user=name, admin=bool(on), changed=False)
    if not on and len(admins) == 1:
        return mu.result("USAGE", reason="LAST_ADMIN",
                         detail=f"{name} is the only administrator: make someone else an administrator first.")
    try:
        with accounts_changing(reduces=not on):   # (written down before gpasswd)
            rc, out = sys_.run([TOOLS["gpasswd"], "-a" if on else "-d", name, mu.ADMIN_GROUP])
            if rc != 0:
                return mu.result("IO", detail=f"gpasswd: {out}")
            log(f"admin {name} {'on' if on else 'off'}")
            update_admins_record(sys_)
            return mu.result("OK", user=name, admin=bool(on), changed=True)
    except NoteNotWritten:   # (raised before gpasswd: nothing changed)
        log(f"admin {name} off: refused, the change could not be written down for the other system")
        return mu.result("IO", reason="NOTE_NOT_WRITTEN", detail=NOTE_REFUSED)


def root_password(sys_, io, name, phrase_file=None):
    """The administrator's reset without the phrase (2.3.4): the old home and its key file are moved away together
    and a new empty home is made (the front end asked and said so)."""
    if sys_.uid_of(name) is None:
        return mu.result("NOT_A_PERSON", detail=CODE_TEXT["NOT_A_PERSON"])
    if _caller(sys_) == name:
        return mu.result("USAGE", reason="SELF", detail="Change your own password with: passwd")
    if phrase_file and os.path.lexists(phrase_file):
        return mu.result("USAGE", detail=f"{phrase_file} already exists: the phrase goes to a new file")
    password = ask_new_password(io, name)
    if not password:
        return mu.result("USAGE", reason="NO_PASSWORD", detail="No password chosen: nothing was changed.")
    # (written down before chpasswd, here or in the helper's reset: the other slot gets the new password too, or a
    # rollback brings back the old one)
    with accounts_changing():
        if _home_id(sys_, name) is None:
            # A plain home (from before 0.60): nothing to lose, only the account's password changes
            why = set_password(sys_, name, password)
            log(f"password {name}: reset (plain home)" + (f", failed: {why}" if why else ""))
            if why:
                return mu.result("IO", detail=why)
            return mu.result("OK", user=name, encrypted=False)
        res, phrase = sys_.helper_call("reset", [name], [password])
        if not res.get("ok"):
            log(f"password {name}: refused ({res.get('code')})")
            return res
        why = set_password(sys_, name, password)
        del password
        log(f"password {name}: reset, old home moved to {res.get('moved_to')}" + (f"; {why}" if why else ""))
    if phrase_file:
        try:
            write_new_file(phrase_file, phrase or "")
            confirmed = bool(phrase)
        except OSError:
            confirmed = False
    else:
        confirmed = bool(phrase) and bool(confirm_phrase(io, phrase, name, temporary=True))
    phrase = None
    out = mu.result("OK", user=name, moved_to=res.get("moved_to"), phrase_confirmed=confirmed)
    if why:
        out = mu.result("IO", detail=why, moved_to=res.get("moved_to"))
    return out


def clear_linger(sys_):
    """Removes every person's linger file (at boot): returns the names cleared."""
    done = []
    for name, _ in sys_.people():
        p = os.path.join(sys_.linger, name)
        try:
            os.unlink(p)
            done.append(name)
        except FileNotFoundError:
            pass
        except OSError as e:
            log(f"linger of {name} not cleared: {e}")
    if done:
        log("linger cleared: " + ", ".join(done))
    return done


def root_parser():
    p = argparse.ArgumentParser(prog="osyr-people-root", description="the root side of osyr people")
    s = p.add_subparsers(dest="cmd", required=True)
    a = s.add_parser("add")
    a.add_argument("name")
    a.add_argument("--admin", action="store_true")
    a.add_argument("--phrase-file", help="a NEW file (0600) for the recovery phrase instead of showing it "
                                         "(scripted use and tests)")
    a.add_argument("--password-file", help="the new person's password from this file instead of the terminal")
    r = s.add_parser("remove")
    r.add_argument("name")
    g = r.add_mutually_exclusive_group()
    g.add_argument("--keep", dest="keep", action="store_const", const=True)
    g.add_argument("--delete", dest="keep", action="store_const", const=False)
    ad = s.add_parser("admin")
    ad.add_argument("name")
    ad.add_argument("state", choices=("on", "off"))
    pw = s.add_parser("password")
    pw.add_argument("name")
    pw.add_argument("--phrase-file")
    s.add_parser("linger-clear")
    return p


def root_main(argv, sys_=None, io=None):
    """osyr-people-root: one JSON line on stdout (as osyr-homekey's), the questions on the terminal; exit 0 only
    when done, 2 for bad arguments, 1 for any refusal."""
    sys_ = sys_ or System(helper=mu.HELPER)
    io = io or TermIO()

    try:
        a = root_parser().parse_args(argv)
    except SystemExit:   # (argparse said why on stderr)
        res = mu.result("USAGE", detail="osyr-people-root add|remove|admin|password|linger-clear")
    else:
        if a.cmd == "add":
            res = root_add(sys_, io, a.name, a.admin, a.phrase_file, a.password_file)
        elif a.cmd == "remove":
            res = root_remove(sys_, io, a.name, a.keep)
        elif a.cmd == "admin":
            res = root_admin(sys_, io, a.name, a.state == "on")
        elif a.cmd == "password":
            res = root_password(sys_, io, a.name, a.phrase_file)
        else:
            res = mu.result("OK", cleared=clear_linger(sys_))
    print(json.dumps(res, ensure_ascii=False), flush=True)
    if res.get("code") == "USAGE" and res.get("reason"):
        return mu.EXIT_REFUSED      # (a refusal with its reason: not a bad command line)
    return mu.exit_code(res)


# --- osyr people (the person's side) ------------------------------------------------------------------------------

def ask(prompt):
    """A question in the terminal (the tests replace it)."""
    try:
        return yesno.typed(prompt)
    except EOFError:
        return ""


def run_root(argv):
    """Runs the root side through sudo (the administrator's own password, asked by sudo in this terminal); the
    terminal stays the root side's, its JSON line comes back. (rc, result dict or None)."""
    from .security import SUDO
    cmd = [ROOT_HELPER, *argv] if os.geteuid() == 0 else [SUDO, ROOT_HELPER, *argv]
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, text=True)
    except OSError as e:
        return 127, {"ok": False, "code": "IO", "detail": str(e)}
    try:
        res = json.loads(p.stdout.strip().splitlines()[-1])
        return p.returncode, res if isinstance(res, dict) else None
    except (ValueError, IndexError):
        return p.returncode, None


def _from_root(rc, res, done_text):
    if res is None:
        return fail("NOT_ADMIN", "Only an administrator can do this, with their own password. Do not ask for it in "
                                 "the chat.", text="Not done: only an administrator can do this (sudo said no).")
    if res.get("ok"):
        data = {k: v for k, v in res.items() if k not in ("ok", "code")}
        return Result(True, "OK", data, text=done_text(res))
    code = res.get("reason") or res.get("code") or "FAILED"
    detail = res.get("detail") or CODE_TEXT.get(res.get("code"), "")
    return fail(code, None, {k: v for k, v in res.items() if k not in ("ok",)}, text=f"Not done. {detail}".strip())


def _need_terminal(what, scripted=False):
    if not scripted and not sys.stdin.isatty():
        return fail("NEEDS_TERMINAL", f"Run it in a terminal: osyr people {what}. It asks its questions there "
                                      "(never in the chat).",
                    text=f"osyr people {what} asks its questions in a terminal: run it there.")
    if not installed():
        return fail("STICK", "Install OSYR on the disk first (osyr-install): the USB stick keeps one person.",
                    text="OSYR is running from the USB stick, which keeps one person. Install it first.")
    return None


def list_(args):
    admins = set(mu.admins())
    rows = [{"name": n, "uid": u, "admin": n in admins} for n, u in mu.people()]
    text = "\n".join(f"{r['name']}{'  (administrator)' if r['admin'] else ''}" for r in rows) or "No people."
    return Result(True, "OK", {"people": rows}, text=text)


def add(args):
    bad = _need_terminal(f"add {args.name}", scripted=bool(args.password_file and args.phrase_file))
    if bad:
        return bad
    refusal = mu.name_refusal(args.name)
    if refusal:
        return fail(refusal, None, {"name": args.name}, text=NAME_HELP[refusal])
    files = []
    for opt, path in (("--password-file", args.password_file), ("--phrase-file", args.phrase_file)):
        if path:
            files += [opt, os.path.abspath(path)]
    if bool(args.password_file) != bool(args.phrase_file):
        return fail("USAGE", None, text="--password-file and --phrase-file go together (scripted use).")
    rc, res = run_root(["add", args.name] + (["--admin"] if args.admin else []) + files)
    return _from_root(rc, res, lambda r: f"{args.name} was added"
                      + (" as an administrator" if args.admin else "")
                      + f". {args.name} logs in with that password on the login screen, and there chooses a password "
                        f"of their own and gets a recovery phrase of their own: yours then stop opening "
                        f"{args.name}'s files.")


def remove(args):
    bad = _need_terminal(f"remove {args.name}")
    if bad:
        return bad
    if args.name not in dict(mu.people()):
        return fail("NOT_A_PERSON", None, {"name": args.name}, text=f"{args.name} is not one of the people here.")
    if not yesno.yes(ask(f"Remove {args.name} from this computer? They will not be able to log in. [y/N] ")):
        return fail("CANCELLED", None, text="Nothing was changed.")
    print(f"{args.name}'s files: keep them, still encrypted, in a folder only administrators can open "
          f"({mu.REMOVED}; {args.name}'s recovery phrase still opens them), or delete them for good?")
    w = ask("Type keep or delete (Enter to cancel): ").strip().lower()
    if w not in ("keep", "k", "delete", "d"):
        return fail("CANCELLED", None, text="Nothing was changed.")
    keep = w in ("keep", "k")
    if not keep and not yesno.yes(ask(f"Delete {args.name}'s files for good? They cannot be brought back. [y/N] ")):
        return fail("CANCELLED", None, text="Nothing was changed.")
    rc, res = run_root(["remove", args.name, "--keep" if keep else "--delete"])
    return _from_root(rc, res, lambda r: f"{args.name} was removed; "
                      + (f"their files are kept in {r.get('moved_to')}." if keep else "their files were deleted."))


def admin(args):
    bad = _need_terminal(f"admin {args.name} {args.state}")
    if bad:
        return bad
    rc, res = run_root(["admin", args.name, args.state])
    return _from_root(rc, res, lambda r: f"{args.name} is {'now ' if r.get('changed') else ''}"
                      + ("an administrator." if args.state == "on" else "not an administrator."))


def password(args):
    bad = _need_terminal(f"password {args.name}")
    if bad:
        return bad
    print(f"A new password for {args.name}, without {args.name}'s recovery phrase: {args.name}'s files are locked "
          f"with the old password, so they are LOST to {args.name}. They are moved, still encrypted, to "
          f"{mu.REMOVED} (the old recovery phrase still opens them, if it turns up), and {args.name} starts with an "
          "empty home. If you have the recovery phrase, use the login screen's \"forgot password\" instead: nothing "
          "is lost that way.")
    if not yesno.yes(ask(f"Reset {args.name}'s password and start an empty home? [y/N] ")):
        return fail("CANCELLED", None, text="Nothing was changed.")
    rc, res = run_root(["password", args.name])
    return _from_root(rc, res, lambda r: f"{args.name}'s password was reset"
                      + (f"; the old files are in {r['moved_to']}" if r.get("moved_to") else "")
                      + f". At the next login {args.name} chooses a password of their own and gets a recovery phrase "
                        "of their own: the ones shown here then stop working.")


def recovery(args):
    """A new recovery phrase for yourself (the old one stops working): your password, typed here, goes to
    osyr-homekey on its standard input; the new phrase is shown once and two of its groups typed back."""
    if not sys.stdin.isatty():
        return fail("NEEDS_TERMINAL", "Run it in a terminal: osyr people recovery (never in the chat).",
                    text="osyr people recovery asks your password in a terminal: run it there.")
    from .term import read_password
    try:
        pw = read_password("Your password: ")
    except EOFError:
        pw = ""
    if not pw:
        return fail("CANCELLED", None, text="Nothing was changed.")
    res, phrase = call_recovery(pw)
    del pw
    if not res.get("ok"):
        return fail(res.get("code") or "FAILED", None, {"code": res.get("code")},
                    text="Not done. " + (CODE_TEXT.get(res.get("code")) or
                                         ("Wrong password." if res.get("code") == "BAD_SECRET" else "")))
    if not phrase:
        return fail("IO", None, text="The new phrase did not come back: run osyr people recovery again.")
    me = os.environ.get("USER") or "your"
    ok = show_new_phrase(TermIO(out=sys.stdout), phrase, me)
    phrase = None
    if ok:
        phrase_done()      # (a phrase still owed from a first login is given now)
    if not ok:
        return fail("PHRASE_NOT_CONFIRMED", None, text="The new phrase was not checked. Run osyr people recovery "
                                                       "again when you have paper and pen at hand.")
    return Result(True, "OK", {}, text="Your new recovery phrase is in force; the old one no longer works.")


def call_recovery(password):
    """osyr-homekey recovery through sudo (the caller from SUDO_UID); (result, the new phrase or None)."""
    return mu.call_helper("recovery", (), (password,), sudo=True)


def register(sub):
    p = sub.add_parser("people", help="the people who use this computer (list; administrators add and remove them)")
    s = p.add_subparsers(dest="action", required=True)
    s.add_parser("list", help="the people and who administers (names and roles only)").set_defaults(func=list_)
    a = s.add_parser("add", help="add a person (an administrator, in a terminal: asks their password and shows "
                                 "their recovery phrase)")
    a.add_argument("name")
    a.add_argument("--admin", action="store_true", help="the new person is an administrator too")
    a.add_argument("--password-file", help=argparse.SUPPRESS)   # scripted use (tests): the password from a file,
    a.add_argument("--phrase-file", help=argparse.SUPPRESS)     # the phrase to a NEW file, no typing back
    a.set_defaults(func=add)
    r = s.add_parser("remove", help="remove a person (asks each time: keep their files or delete them)")
    r.add_argument("name")
    r.set_defaults(func=remove)
    ad = s.add_parser("admin", help="make a person an administrator (on) or not (off); never the last one")
    ad.add_argument("name")
    ad.add_argument("state", choices=("on", "off"))
    ad.set_defaults(func=admin)
    pw = s.add_parser("password", help="reset a person's forgotten password without their phrase (their files are "
                                       "lost to them; asks first)")
    pw.add_argument("name")
    pw.set_defaults(func=password)
    s.add_parser("recovery", help="make yourself a new recovery phrase (asks your password; the old phrase stops "
                                  "working)").set_defaults(func=recovery)
