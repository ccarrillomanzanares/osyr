#!/usr/bin/env python3
"""OSYR — the factory password (osyr/osyr): the rule for a new one, the check of the hash, the
first-start wizard, the installer's refusal and the warning of `osyr sys status`.

Usage: python3 -B tests/factory_cases.py     prints the cases that fail; exit code 1 if any.
No root and no image: shadow files are written in a temporary folder, hashes are made by the
same libcrypt PAM uses, and a pretend `sudo` (a small script that keeps the "password" in a
file) stands in for the real one so the wizard can be driven. What needs the real image (PAM,
the units, the boot) is in tests/vm-checks.sh ([factory]) and tests/run.py (firstboot).
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
from osyr import factorypw  # noqa: E402

TMP = tempfile.mkdtemp(prefix="osyr-factory-")
bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(f"{name}: {detail}")


def load(name, path):
    """A script without .py as a module (it does not run its main)."""
    loader = importlib.machinery.SourceFileLoader(name, path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


def hash_of(password, salt="$6$abcdefgh$"):
    fn = factorypw._crypt()
    return fn(password.encode(), salt.encode()).decode()


def shadow(**accounts):
    """A shadow file in TMP with these accounts (name=hash field); returns its path."""
    path = os.path.join(TMP, "shadow")
    with open(path, "w") as f:
        for name, h in accounts.items():
            f.write(f"{name}:{h}:19000:0:99999:7:::\n")
    return path


# --- the rule for a new password ---------------------------------------------------------------
GOOD = ["correct-horse-9", "Tr0ub4dor&3x", "mi clave de casa 2026", "12345678a", "qwertyuiopx"]
REFUSED = [("", "marcos"), ("short1", "marcos"), ("1234567", "marcos"),  # too short
           ("osyrosyr", "marcos"), ("OSYR", "marcos"),  # the factory one, repeated or in capitals
           ("Marcos123", "marcos123"), ("marcos123", "marcos123"),  # the user name
           ("qwertyuiop", "marcos"), ("QWERTYUI", "marcos"), ("poiuytrewq", "marcos"),  # keyboard rows
           ("asdfghjkl", "marcos"), ("lkjhgfdsa", "marcos"),
           ("12345678", "marcos"), ("1234567890", "marcos"), ("azertyuiop", "marcos"),
           ("password", "marcos"), ("PASSWORD", "marcos"), ("aaaaaaaa", "marcos")]
for pw in GOOD:
    check(f"rule-accepts {pw!r}", factorypw.refusal(pw, "marcos") is None, str(factorypw.refusal(pw, "marcos")))
for pw, user in REFUSED:
    check(f"rule-refuses {pw!r}", factorypw.refusal(pw, user) is not None, "accepted")
check("rule-sentence-is-plain", all(factorypw.refusal(pw, "u") for pw in ("short", "osyrosyr", "qwertyuiop")))

# --- the hash ----------------------------------------------------------------------------------
check("libcrypt-loads", factorypw._crypt() is not None, "no libcrypt on this machine")
if factorypw._crypt():
    h = hash_of("osyr")
    check("hash-matches", factorypw.matches(h, "osyr") is True)
    check("hash-other-password", factorypw.matches(h, "osyr2") is False)
    if shutil.which("openssl"):  # an independent maker of the same hash
        r = subprocess.run(["openssl", "passwd", "-6", "-salt", "abcdefgh", "osyr"], capture_output=True, text=True)
        if r.returncode == 0:
            check("hash-openssl-agrees", factorypw.matches(r.stdout.strip(), "osyr") is True, r.stdout)
    check("hash-locked", factorypw.matches("!" + h, "osyr") is False and factorypw.matches("*", "osyr") is False
          and factorypw.matches("!", "osyr") is False)
    check("hash-empty", factorypw.matches("", "osyr") is False)
    check("hash-garbage", factorypw.matches("$9$zz$nonsense", "osyr") is not True)
    real = factorypw._LIBS
    factorypw._LIBS = ("libnot-there.so.9",)
    check("hash-no-libcrypt-is-unknown", factorypw.matches(h, "osyr") is None)
    factorypw._LIBS = real

    # who still has it
    path = shadow(root=hash_of("osyr"), osyr=hash_of("osyr"), daemon="*")
    check("factory-both", factorypw.still_factory(path) == ["osyr", "root"], str(factorypw.still_factory(path)))
    path = shadow(root="!", osyr=hash_of("new-password-1"))
    check("factory-none", factorypw.still_factory(path) == [], str(factorypw.still_factory(path)))
    path = shadow(root=hash_of("osyr"), osyr=hash_of("new-password-1"))
    check("factory-root-only", factorypw.still_factory(path) == ["root"])
    check("factory-unreadable", factorypw.still_factory(os.path.join(TMP, "no-such-file")) is None)

    # the flag at boot and the line of `osyr sys status`
    flag = os.path.join(TMP, "run", "osyr", "factory-password")
    path = shadow(root=hash_of("osyr"), osyr=hash_of("osyr"))
    factorypw.update_flag(flag, path)
    body = open(flag).read()
    check("flag-written", body.split() == ["osyr", "root"], body)
    check("flag-holds-no-secret", "$" not in body and "osyr\n" in body and stat.S_IMODE(os.stat(flag).st_mode) == 0o644)
    line = factorypw.warning(flag)
    check("warning-one-line", line and "\n" not in line and "osyr-firstboot --force" in line, str(line))
    path = shadow(root="!", osyr=hash_of("new-password-1"))
    factorypw.update_flag(flag, path)
    check("flag-removed-when-changed", not os.path.exists(flag) and factorypw.warning(flag) is None)
    factorypw.update_flag(flag, shadow(root=hash_of("osyr"), osyr=hash_of("x-new-pass-1")))
    line = factorypw.warning(flag)
    check("warning-root-only", line and "sudo passwd -l root" in line, str(line))
    factorypw.update_flag(flag, os.path.join(TMP, "gone"))  # cannot check: the flag is left as it was
    check("flag-kept-when-unknown", os.path.exists(flag))

    # the marker "the check was made", and what an ordinary user can tell from the two files
    marker = os.path.join(os.path.dirname(flag), "factory-checked")
    check("marker-beside-the-flag", os.path.exists(marker) and os.path.getsize(marker) == 0
          and stat.S_IMODE(os.stat(marker).st_mode) == 0o644
          and sorted(os.listdir(os.path.dirname(flag))) == ["factory-checked", "factory-password"],
          str(os.listdir(os.path.dirname(flag))))
    check("root-safe-false-when-listed", factorypw.root_safe(flag) is False)
    os.remove(marker)
    check("root-safe-false-when-listed-without-marker", factorypw.root_safe(flag) is False)
    os.remove(flag)
    check("root-safe-unknown-without-marker", factorypw.root_safe(flag) is None)
    factorypw.update_flag(flag, os.path.join(TMP, "gone"))  # cannot check: no marker either
    check("marker-not-left-when-unknown", not os.path.exists(marker) and factorypw.root_safe(flag) is None)
    factorypw.update_flag(flag, shadow(root="!", osyr=hash_of("osyr")))  # only osyr listed: root is safe
    check("root-safe-true-osyr-only", factorypw.root_safe(flag) is True and open(flag).read().split() == ["osyr"])
    factorypw.update_flag(flag, shadow(root="!", osyr=hash_of("x-new-pass-1")))
    check("root-safe-true-none-left", factorypw.root_safe(flag) is True and not os.path.exists(flag) and os.path.exists(marker))
    factorypw.update_flag(flag, os.path.join(TMP, "gone"))  # cannot check: the marker is left as it was
    check("marker-kept-when-unknown", os.path.exists(marker))
    other = os.path.join(TMP, "elsewhere-checked")  # the marker's place can be given, like the flag's
    factorypw.update_flag(flag, shadow(root=hash_of("osyr"), osyr=hash_of("x-new-pass-1")), other)
    check("marker-place-given", os.path.exists(other) and factorypw.root_safe(flag, other) is False
          and factorypw.root_safe(os.path.join(TMP, "no-flag"), other) is True
          and factorypw.root_safe(os.path.join(TMP, "no-flag"), os.path.join(TMP, "no-marker")) is None)

    # a link planted at either name is replaced, never written through
    victim = os.path.join(TMP, "victim")
    open(victim, "w").write("untouched\n")
    os.chmod(victim, 0o600)
    for name in (flag, marker):
        if os.path.lexists(name):
            os.remove(name)
        os.symlink(victim, name)
    factorypw.update_flag(flag, shadow(root=hash_of("osyr"), osyr=hash_of("osyr")))
    check("planted-link-not-followed", open(victim).read() == "untouched\n" and not os.path.islink(flag)
          and not os.path.islink(marker) and open(flag).read().split() == ["osyr", "root"]
          and stat.S_IMODE(os.stat(victim).st_mode) == 0o600, open(victim).read())
    os.symlink(victim, flag + ".link")
    os.replace(flag + ".link", flag)  # a link where the flag is taken away: the link goes, not its target
    factorypw.update_flag(flag, shadow(root="!", osyr=hash_of("x-new-pass-1")))
    check("planted-link-removed-not-target", not os.path.lexists(flag) and open(victim).read() == "untouched\n")
    factorypw.update_flag(flag, shadow(root=hash_of("osyr"), osyr=hash_of("x-new-pass-1")))  # as the cases below expect
    os.remove(marker)
    from osyr import sys as osyr_sys
    factorypw.FLAG = flag
    res = osyr_sys.status(None)
    check("status-warns", res.ok and len(res.data["warnings"]) == 1 and res.text == res.data["warnings"][0], str(res.data))
    os.remove(flag)
    res = osyr_sys.status(None)
    check("status-quiet", res.ok and res.data["warnings"] == [] and "Nothing" in res.text, str(res.text))

# --- osyr-install ------------------------------------------------------------------------------
inst = load("osyr_install", os.path.join(OVERLAY, "usr", "bin", "osyr-install"))
if factorypw._crypt():
    factorypw.SHADOW = shadow(root="!", osyr=hash_of("osyr"))
    msg = inst.factory_problem()
    check("install-names-the-way-out", msg and "osyr-firstboot --force" in msg and "again" in msg, str(msg))
    factorypw.SHADOW = shadow(root=hash_of("osyr"), osyr=hash_of("mine-own-pass"))
    msg = inst.factory_problem()
    check("install-root-factory", msg and "sudo passwd -l root" in msg, str(msg))
    factorypw.SHADOW = shadow(root="!", osyr=hash_of("mine-own-pass"))
    check("install-own-password-passes", inst.factory_problem() is None)
    factorypw.SHADOW = os.path.join(TMP, "no-shadow")
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        unknown = inst.factory_problem()
    check("install-unknown-goes-on-and-says-so", unknown is None and "Could not check" in err.getvalue(), err.getvalue())

    # main(): as root with the factory password it stops before looking at any disk
    factorypw.SHADOW = shadow(root="!", osyr=hash_of("osyr"))
    inst.disks = lambda: (_ for _ in ()).throw(AssertionError("looked at the disks"))
    inst.install = lambda *a: (_ for _ in ()).throw(AssertionError("installed"))
    real_geteuid, real_argv = os.geteuid, sys.argv
    os.geteuid = lambda: 0
    sys.argv = ["osyr-install", "--disk", "/dev/vdb", "--confirm", "vdb", "--no-encrypt"]
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = inst.main()
    except AssertionError as e:
        rc = f"went on: {e}"
    finally:
        os.geteuid, sys.argv = real_geteuid, real_argv
    check("install-refuses-factory-password", rc == 1 and "factory password" in err.getvalue(), f"{rc} {err.getvalue()}")

# --- the installer writes what the login reads (usr/lib/osyr/osyr-getty) -------------------------
for enc in (True, False):
    r = os.path.join(TMP, f"root-{'enc' if enc else 'plain'}")
    os.makedirs(os.path.join(r, "etc", "osyr"))
    open(os.path.join(r, "etc", "fstab"), "w").write("")
    inst.INSTALL_INFO = "/etc/osyr/install.conf"
    inst.configure_root(r, 0x1234, "uuid-home", {"model": "M"}, enc)
    rec = open(os.path.join(r, "etc", "osyr", "install.conf")).read()
    check(f"install-records-encryption-{enc}", f"ENCRYPTED={'yes' if enc else 'no'}\n" in rec, rec)
    check(f"install-no-autologin-file-{enc}", not os.path.exists(os.path.join(r, "etc", "systemd")))
    env = dict(os.environ, OSYR_INSTALL_INFO=os.path.join(r, "etc/osyr/install.conf"),
               OSYR_FSTAB=os.path.join(r, "etc/fstab"), OSYR_LOGIN_FLAG=os.path.join(r, "flag"))
    out = subprocess.run(["sh", os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr-getty"), "--decide"],
                         env=env, capture_output=True, text=True).stdout.strip()
    check(f"install-login-decision-{enc}", out == ("autologin osyr" if enc else "password"), out)
src = open(os.path.join(OVERLAY, "usr", "bin", "osyr-install")).read()
check("install-says-password-without-encryption", src.count("You will type your password at every start") >= 2)

# --- the first-start wizard, with a pretend sudo -----------------------------------------------
BIN = os.path.join(TMP, "bin")
STATE = os.path.join(TMP, "sudo-state")
os.makedirs(BIN)
os.makedirs(STATE)
with open(os.path.join(BIN, "sudo"), "w") as f:
    f.write('''#!/usr/bin/env python3
# A pretend sudo: the first line of input is the password, which must be the one in $FAKE_SUDO_STATE/pw.
import os, sys
st = os.environ["FAKE_SUDO_STATE"]
args, i = sys.argv[1:], 0
while i < len(args) and args[i].startswith("-"):
    i += 2 if args[i] == "-p" else 1
flags, cmd = args[:i], args[i:]
given = sys.stdin.readline().rstrip("\\n")
right = given == open(st + "/pw").read()
open(st + "/calls", "a").write(("ok " if right else "refused ") + " ".join(cmd) + "\\n")
if not right:
    print("Sorry, try again.", file=sys.stderr)
    sys.exit(1)
if cmd[:1] == ["chpasswd"]:
    if os.path.exists(st + "/chpasswd-fails"):
        print("chpasswd: no space left", file=sys.stderr)
        sys.exit(1)
    open(st + "/pw", "w").write(sys.stdin.read().strip().split(":", 1)[1])
elif cmd[:2] == ["passwd", "-l"]:
    if os.path.exists(st + "/lock-fails"):
        print("passwd: cannot lock", file=sys.stderr)
        sys.exit(1)
    open(st + "/locked", "w").write(cmd[2])
elif cmd[:1] == ["/usr/lib/osyr/osyr-factory-check"] and os.path.exists(st + "/check-says"):
    # the boot-time check, as root: "safe" or "root" is what it finds (no such file: it cannot check)
    run = os.environ["FAKE_RUN"]
    open(run + "/factory-checked", "w").close()
    if open(st + "/check-says").read() == "root":
        open(run + "/factory-password", "w").write("root\\n")
    elif os.path.exists(run + "/factory-password"):
        os.remove(run + "/factory-password")
sys.exit(0)
''')
os.chmod(os.path.join(BIN, "sudo"), 0o755)
os.environ["PATH"] = BIN + os.pathsep + os.environ["PATH"]
os.environ["FAKE_SUDO_STATE"] = STATE
RUN = os.environ["FAKE_RUN"] = os.path.join(TMP, "run", "osyr")  # where the flag and the marker are, here
os.makedirs(RUN, exist_ok=True)
factorypw.FLAG, factorypw.CHECKED = os.path.join(RUN, "factory-password"), os.path.join(RUN, "factory-checked")

fb = load("osyr_firstboot", os.path.join(OVERLAY, "usr", "bin", "osyr-firstboot"))
fb.security.SUDO = os.path.join(BIN, "sudo")  # the wizard calls sudo by its full path: here, the pretend one
fb.say = lambda text, delay=0: print(text)
real_getpwuid = fb.pwd.getpwuid
fb.pwd.getpwuid = lambda uid: types.SimpleNamespace(pw_name="marcos123")
os.environ["USER"] = os.environ["LOGNAME"] = "someone-else"  # the environment does not choose the account
fb.ask = lambda *a, **k: (_ for _ in ()).throw(AssertionError(f"asked {a}"))  # no question may be asked


def state(pw=None, fail=False, lock_fails=False, check=None, before=None):
    """A fresh pretend machine. check: what the boot-time check finds when the wizard runs it
    ("safe", "root"; None: it cannot check). before: what it left at boot, the same way."""
    for d in (STATE, RUN):
        for f in os.listdir(d):
            os.remove(os.path.join(d, f))
    open(os.path.join(STATE, "pw"), "w").write(pw or "osyr")
    if fail:
        open(os.path.join(STATE, "chpasswd-fails"), "w").close()
    if lock_fails:
        open(os.path.join(STATE, "lock-fails"), "w").close()
    if check:
        open(os.path.join(STATE, "check-says"), "w").write(check)
    if before:
        open(factorypw.CHECKED, "w").close()
        if before == "root":
            open(factorypw.FLAG, "w").write("root\n")
    fb.SUDO_PASSWORD = "osyr"


def calls():
    """What the pretend sudo was asked to run, one "ok|refused command" per call (the probe
    with the factory password, `sudo -v`, has no command)."""
    try:
        return [c.rstrip() for c in open(STATE + "/calls").read().splitlines()]
    except OSError:
        return []


PROMPTS = []  # the questions read_password was asked in the last drive()


def asked():
    return list(PROMPTS)


def typed(*answers):
    """read_password answering from a list; an exception in it is raised instead."""
    it = iter(answers)

    def read(prompt):
        PROMPTS.append(prompt)
        a = next(it, EOFError())
        if isinstance(a, BaseException):
            raise a
        return a
    return read


def drive(fn, *answers):
    PROMPTS.clear()
    fb.read_password = typed(*answers)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        res = fn()
    return res, out.getvalue()


# Enter, a short one, the factory one, the user name, a keyboard row, a mismatch... then a good one
state()
res, out = drive(fb.set_password, "", "short1", "osyrosyr", "marcos123", "qwertyuiop", "12345678",
                 "good-pass-9", "other-pass-9", "good-pass-9", "good-pass-9")
check("wizard-completes", res is True, out)
check("wizard-password-changed", open(STATE + "/pw").read() == "good-pass-9", open(STATE + "/pw").read())
check("wizard-account-not-from-environment", "someone-else" not in out and calls().count("ok chpasswd") == 1, str(calls()))
check("wizard-lock-then-check", calls()[-2:] == ["ok passwd -l root", "ok /usr/lib/osyr/osyr-factory-check"], str(calls()))
check("wizard-root-locked", os.path.exists(STATE + "/locked") and open(STATE + "/locked").read() == "root")
lines = out.splitlines()
check("wizard-said-why-each-time", lines.count("At least 8 characters.") == 2
      and sum(l.startswith("Not that one") for l in lines) == 2 and out.count("Too easy") == 2 and "do not match" in out and "Password changed" in out, out)
check("wizard-no-skip-offer", "[Y/n]" not in out and "Skipped" not in out and "Enter" not in out, out)

# Ctrl+C does not leave the step; Ctrl+D does, with the way back said
state()
res, out = drive(fb.set_password, KeyboardInterrupt(), "good-pass-9", KeyboardInterrupt(), "good-pass-9", "good-pass-9")
check("wizard-ctrl-c-stays", res is True and open(STATE + "/pw").read() == "good-pass-9" and "cannot be skipped" in out, out)
state()
res, out = drive(fb.set_password, EOFError())
check("wizard-ctrl-d-leaves", res is False and "comes back" in out and open(STATE + "/pw").read() == "osyr", out)

# the password was already changed by someone (passwd before the wizard) and the boot-time check
# says root is not on the factory password: it says so and goes on, with nothing asked
state("mine-own-pass", before="safe")
res, out = drive(fb.set_password)
check("wizard-already-own", res is True and "nothing to do here" in out and "New password" not in out, out)
check("wizard-already-own-asks-nothing", asked() == [] and calls() == ["refused"], f"{asked()} {calls()}")

# the same, but nobody knows about root (no check ran): the current password is asked once, root is
# locked, the check runs, and only then is the step done
for check_says, name in ((None, "no-check"), ("safe", "check-safe")):
    state("mine-own-pass", check=check_says)
    res, out = drive(fb.set_password, "mine-own-pass")
    check(f"wizard-own-locks-root-{name}", res is True and asked() == ["Your current password: "]
          and calls()[-2:] == ["ok passwd -l root", "ok /usr/lib/osyr/osyr-factory-check"]
          and open(STATE + "/locked").read() == "root" and "root account" in out and "factory password" in out
          and "is locked" in out and "New password" not in out, f"{res} {asked()} {calls()} {out}")
# the boot-time check listed root: the same question, even though a check has run
state("mine-own-pass", before="root", check="safe")
res, out = drive(fb.set_password, "mine-own-pass")
check("wizard-own-root-listed-locks", res is True and asked() == ["Your current password: "] and "ok passwd -l root" in calls(), out)

# a wrong current password: not done, said plainly, asked once only
state("mine-own-pass")
res, out = drive(fb.set_password, "not-my-pass")
check("wizard-own-wrong-password", res is False and asked() == ["Your current password: "] and "could not be locked" in out
      and "comes back at the next start" in out and not os.path.exists(STATE + "/locked")
      and not any(c.startswith("ok") for c in calls()), f"{res} {asked()} {calls()} {out}")

# Ctrl+D at "Your current password": not done, the way back said, no traceback; Ctrl+C starts the step again
state("mine-own-pass")
try:
    res, out = drive(fb.set_password, EOFError())
except EOFError:
    res, out = "the end of input got out", ""
check("wizard-own-ctrl-d", res is False and "not locked" in out and "comes back at the next start" in out, f"{res} {out}")
state("mine-own-pass")
res, out = drive(fb.set_password, KeyboardInterrupt(), "mine-own-pass")
check("wizard-own-ctrl-c-stays", res is True and "cannot be skipped" in out and os.path.exists(STATE + "/locked"), f"{res} {out}")

# the lock fails and the check still lists root: not done, in both branches; in the one that changes
# the password it says the password WAS changed
state(lock_fails=True, check="root")
res, out = drive(fb.set_password, "good-pass-9", "good-pass-9")
check("wizard-changed-root-not-locked", res is False and open(STATE + "/pw").read() == "good-pass-9"
      and "WAS changed" in out and "comes back at the next start" in out and "is locked" not in out, f"{res} {out}")
state("mine-own-pass", lock_fails=True, check="root")
res, out = drive(fb.set_password, "mine-own-pass")
check("wizard-own-root-not-locked", res is False and "could not be locked" in out and "is locked" not in out, f"{res} {out}")
# the lock "worked" but the check still lists root: the check's answer comes first
state(check="root")
res, out = drive(fb.set_password, "good-pass-9", "good-pass-9")
check("wizard-check-comes-first", res is False and "WAS changed" in out, f"{res} {out}")
# the lock fails and the check cannot say: not done
state(lock_fails=True)
res, out = drive(fb.set_password, "good-pass-9", "good-pass-9")
check("wizard-lock-fails-check-unknown", res is False, f"{res} {out}")
# the lock command fails but the check says root is safe (it was locked already): done
state(lock_fails=True, check="safe")
res, out = drive(fb.set_password, "good-pass-9", "good-pass-9")
check("wizard-changed-root-already-locked", res is True and "is locked" in out, f"{res} {out}")
state("mine-own-pass", lock_fails=True, check="safe")
res, out = drive(fb.set_password, "mine-own-pass")
check("wizard-own-root-already-locked", res is True and "is locked" in out and asked() == ["Your current password: "], f"{res} {out}")

# chpasswd fails: it says why, and after three times where the way out is
state(fail=True)
res, out = drive(fb.set_password, *["good-pass-9", "good-pass-9"] * 3)
check("wizard-failing-chpasswd", res is False and out.count("Could not change it") == 3 and "keeps failing" in out, out)

# Ctrl+C anywhere in the step (the title, the sudo check, the change itself) does not leave it
real = {n: getattr(fb, n) for n in ("heading", "password_is_factory", "sudo")}  # (heading: the step's title)


def once(fn):
    """fn, but raising Ctrl+C the first time it is called."""
    hit = []

    def wrapper(*a, **k):
        if not hit:
            hit.append(1)
            raise KeyboardInterrupt
        return fn(*a, **k)
    return wrapper


for name, only_for in (("heading", None), ("password_is_factory", None), ("sudo", "chpasswd")):
    state()
    fn = real[name]
    if only_for:  # only the call that changes the password is interrupted
        base, hit = fn, []

        def fn(args, *a, _b=base, _h=hit, **k):
            if args[:1] == [only_for] and not _h:
                _h.append(1)
                raise KeyboardInterrupt
            return _b(args, *a, **k)
        setattr(fb, name, fn)
    else:
        setattr(fb, name, once(fn))
    try:
        res, out = drive(fb.set_password, "good-pass-9", "good-pass-9", "good-pass-9", "good-pass-9")
    except KeyboardInterrupt:
        res, out = "the interrupt got out", ""
    for n, f in real.items():
        setattr(fb, n, f)
    check(f"wizard-ctrl-c-in-{name}", res is True and "cannot be skipped" in out, f"{res} {out}")
    check(f"wizard-ctrl-c-in-{name}-password-set", open(STATE + "/pw").read() == "good-pass-9")

# main(): the flag is written only with a password of the person's own; the sentence on screen
fb.FLAG = os.path.join(TMP, "state", "osyr", "firstboot-done")
real_set_password = fb.set_password
real_system = os.system
os.system = lambda c: 0
for name in ("set_language", "set_keyboard", "set_timezone", "network", "assistant"):
    setattr(fb, name, lambda: None)
fb.ask = lambda *a, **k: ""  # the notice before starting
try:
    state()
    fb.set_password = lambda: False
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = fb.main()
    check("main-left-without-password", rc == 1 and not os.path.exists(fb.FLAG) and "osyr-firstboot" in out.getvalue(), out.getvalue())
    check("main-sentence-fits-both", "password of your own and the root account locked" in out.getvalue(), out.getvalue())
    check("main-says-factory-on-screen", "known to everyone" in out.getvalue() and '"osyr"' in out.getvalue(), out.getvalue())
    # an interrupt (or any error) that gets out of the password step never writes the flag
    fb.set_password = lambda: (_ for _ in ()).throw(KeyboardInterrupt())
    with contextlib.redirect_stdout(io.StringIO()):
        rc = fb.main()
    check("main-ctrl-c-in-password-step-does-not-finish", rc == 1 and not os.path.exists(fb.FLAG))
    fb.set_password = lambda: (_ for _ in ()).throw(OSError("disk"))
    with contextlib.redirect_stdout(io.StringIO()):
        rc = fb.main()
    check("main-failing-password-step-does-not-finish", rc == 1 and not os.path.exists(fb.FLAG))
    # the real step: own password, nothing known about root, a wrong current password -> not finished
    fb.set_password = real_set_password
    state("mine-own-pass")
    rc, text = drive(fb.main, "not-my-pass")
    check("main-own-wrong-password-does-not-finish", rc == 1 and not os.path.exists(fb.FLAG)
          and "not finished" in text and "Traceback" not in text, f"{rc} {text}")
    state("mine-own-pass")
    try:
        rc, text = drive(fb.main, EOFError())
    except EOFError:
        rc, text = "the end of input got out", ""
    check("main-own-ctrl-d-does-not-finish", rc == 1 and not os.path.exists(fb.FLAG), f"{rc} {text}")
    state("mine-own-pass")
    rc, text = drive(fb.main, "mine-own-pass")
    check("main-own-root-locked-finishes", rc == 0 and os.path.exists(fb.FLAG) and os.path.exists(STATE + "/locked"), f"{rc} {text}")
    os.remove(fb.FLAG)
    fb.set_password = lambda: True
    state("mine-own-pass")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = fb.main()
    check("main-finishes-with-own-password", rc == 0 and os.path.exists(fb.FLAG), out.getvalue())
    check("main-quiet-when-already-own", "known to everyone" not in out.getvalue(), out.getvalue())
finally:
    os.system = real_system
    fb.pwd.getpwuid = real_getpwuid

# --- the image's files --------------------------------------------------------------------------
for name in ("system-auth", "login", "sudo"):
    text = open(os.path.join(OVERLAY, "etc", "pam.d", name)).read()
    check(f"pam-{name}-no-nullok", "nullok" not in text, "an empty password would let anyone in")
sway = open(os.path.join(OVERLAY, "etc", "sway", "config")).read()
# the start-up window runs osyr-console (since 8 Dec), which runs the wizard and then the chat only with its flag
line = next(l for l in sway.splitlines() if l.startswith("exec") and "osyr-console" in l)
console = open(os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr-console")).read()
check("sway-chat-only-with-the-flag", "&&" not in line and "$mod" not in line
      and "osyr-firstboot" in console and "firstboot-done" in console and "osyr-chat" in console
      and "${XDG_STATE_HOME:-$HOME/.local/state}" in console
      and console.index("firstboot-done") < console.index("osyr-chat"), line)
chat = open(os.path.join(OVERLAY, "usr", "bin", "osyr-chat")).read()
check("chat-shows-the-warning", "factorypw.warning()" in chat and "import factorypw" in chat)
check("check-script-isolated-python", open(os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr-factory-check")).readline().strip()
      == "#!/usr/bin/python3 -I")
check("rule-refuses-contrasena-with-n-tilde", factorypw.refusal("contraseña", "u") is not None)
preset = open(os.path.join(OVERLAY, "etc", "systemd", "system-preset", "10-osyr.preset")).read()
for unit in ("osyr-factory-check.service", "osyr-factory-check.path"):
    check(f"unit-{unit}", os.path.exists(os.path.join(OVERLAY, "etc", "systemd", "system", unit))
          and f"enable {unit}" in preset)
check("check-script-executable", os.access(os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr-factory-check"), os.X_OK))
# a code update delivers files, not links: an ordinary file asks for the two units too
dropin = os.path.join(OVERLAY, "etc", "systemd", "system", "multi-user.target.d", "10-osyr-factory-check.conf")
lines = [l.strip() for l in open(dropin)] if os.path.isfile(dropin) and not os.path.islink(dropin) else []
check("check-wanted-by-a-plain-file", [l for l in lines if l and not l.startswith("#")]
      == ["[Unit]", "Wants=osyr-factory-check.service osyr-factory-check.path"], str(lines))
check("wizard-runs-the-shipped-check", fb.CHECK == "/usr/lib/osyr/osyr-factory-check")

shutil.rmtree(TMP, ignore_errors=True)
for b in bad:
    print("FAIL", b)
print(f"{len(bad)} failed" if bad else "factory cases: all passed")
sys.exit(1 if bad else 0)
