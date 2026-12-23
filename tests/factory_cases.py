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

# The suite must not depend on how it is launched: whatever the runner's stdin is (a terminal, a socket or a pipe that
# never ends), this process and every child it starts read an empty one (the cases below say "stdin is empty").
_devnull = os.open(os.devnull, os.O_RDONLY)
os.dup2(_devnull, 0)
os.close(_devnull)
sys.stdin = open(os.devnull)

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
GOOD = ["correct-horse-9", "Tr0ub4dor&3x", "mi clave de casa 2026", "12345678a1234x", "qwertyuiopx9z2",
        "hunter2hunter2", "orangutan-purple-7", "Pelusa es mi gato"]
REFUSED = [("", "marcos"), ("short1", "marcos"), ("12345678901", "marcos"),  # too short (11)
           ("osyrosyrosyr", "marcos"), ("OSYR12345678", "marcos"), ("osyr", "marcos"),  # the factory one, repeated, in capitals
           ("Marcos123", "marcos123"), ("marcos123456", "marcos"), ("MarcosMarcos1", "marcos"),  # the user name
           ("qwertyuiop12", "marcos"), ("QWERTYUIOP", "marcos"), ("poiuytrewq12", "marcos"),  # keyboard rows
           ("asdfghjkl123", "marcos"), ("lkjhgfdsa", "marcos"),
           ("1234567890123", "marcos"), ("azertyuiop123", "marcos"),
           ("aaaaaaaaaaaa", "marcos"), ("abababababab", "marcos"),  # one or two characters repeated
           # the commonest passwords, in the seven languages (what the helper and the installer also refuse)
           ("password1234", "marcos"), ("P4ssw0rd!2026", "marcos"), ("contraseña2026", "marcos"),
           ("iloveyou12345", "marcos"), ("teamo1234567", "marcos"), ("motdepasse123", "marcos"),
           ("contrasenya2026", "marcos"), ("passwort12345", "marcos"), ("ciaociao12345", "marcos"),
           ("senha12345678", "marcos"), ("mamamama1234", "marcos"), ("holaholahola1", "marcos")]
for pw in GOOD:
    check(f"rule-accepts {pw!r}", factorypw.refusal(pw, "marcos") is None, str(factorypw.refusal(pw, "marcos")))
for pw, user in REFUSED:
    check(f"rule-refuses {pw!r}", factorypw.refusal(pw, user) is not None, "accepted")
# each rule answers with its own code (the helper and the callers can tell them apart)
for pw, user, code in (("short", "marcos", "LENGTH"), ("osyrosyrosyr", "marcos", "FACTORY"),
                       ("marcos123456", "marcos", "NAME"), ("qwertyuiop12", "marcos", "KEYBOARD"),
                       ("abababababab", "marcos", "REPEATED"), ("password1234", "marcos", "COMMON")):
    got = factorypw.refusal_code(pw, user)
    check(f"rule-code-{code}", got is not None and got[0] == code and got[0] in factorypw.CODES, str(got))
check("rule-code-none-when-good", factorypw.refusal_code("correct-horse-9", "marcos") is None)
check("rule-without-user-name", factorypw.refusal("correct-horse-9") is None and factorypw.refusal("marcos123456") is None)
from osyr import multiuser as mu  # noqa: E402
check("rule-min-len-is-the-interface-one", factorypw.MIN_LEN == mu.PASSWORD_MIN_LEN == 12)
check("rule-the-name-is-case-folded", factorypw.refusal("MARCOS123456", "Marcos") is not None)
check("rule-a-name-inside-a-long-phrase-is-fine", factorypw.refusal("marcos likes tea in the evening", "marcos") is None)
check("rule-sentence-is-plain", all(factorypw.refusal(pw, "u") for pw in ("short", "osyrosyr", "qwertyuiop")))

# --- the hash ----------------------------------------------------------------------------------
check("libcrypt-loads", factorypw._crypt() is not None, "no libcrypt on this machine")
if factorypw._crypt():
    h = hash_of("osyr")
    check("hash-matches", factorypw.matches(h, "osyr") is True)
    check("hash-other-password", factorypw.matches(h, "osyr2") is False)
    if shutil.which("openssl"):  # an independent maker of the same hash
        r = subprocess.run(["openssl", "passwd", "-6", "-salt", "abcdefgh", "osyr"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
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
    check("warning-root-only", line and "sudo usermod -L root" in line, str(line))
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
    # (v0.60: the USB's own account is not copied to the disk any more, so only root's factory password stops it)
    factorypw.SHADOW = shadow(root="!", osyr=hash_of("osyr"))
    check("install-stick-person-factory-passes", inst.factory_problem() is None)
    factorypw.SHADOW = shadow(root=hash_of("osyr"), osyr=hash_of("mine-own-pass"))
    msg = inst.factory_problem()
    check("install-root-factory", msg and "sudo usermod -L root" in msg and "osyr-firstboot --force" in msg, str(msg))
    # (v0.60: /usr/bin/passwd is OSYR's wrapper, which refuses root: the advice and the wizard must not use it)
    check("lock-root-not-the-wrapper", factorypw.LOCK_ROOT[0] != "passwd" and "passwd" not in msg.replace("password", ""), str(msg))
    factorypw.SHADOW = shadow(root="!", osyr=hash_of("mine-own-pass"))
    check("install-own-password-passes", inst.factory_problem() is None)
    factorypw.SHADOW = os.path.join(TMP, "no-shadow")
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        unknown = inst.factory_problem()
    check("install-unknown-goes-on-and-says-so", unknown is None and "Could not check" in err.getvalue(), err.getvalue())

    # main(): as root, with root's factory password, it stops before looking at any disk
    factorypw.SHADOW = shadow(root=hash_of("osyr"), osyr=hash_of("mine-own-pass"))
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
                         env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()
    check(f"install-login-decision-{enc}", out == "password", out)   # (v0.60: never an automatic login once installed)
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
elif cmd[:2] == ["usermod", "-L"]:
    if os.path.exists(st + "/lock-fails"):
        print("usermod: cannot lock", file=sys.stderr)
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
res, out = drive(fb.set_password, "", "short1", "osyrosyrosyr", "Marcos123456", "qwertyuiop12", "123456789012",
                 "good-pass-99xyz", "other-pass-9", "good-pass-99xyz", "good-pass-99xyz")
check("wizard-completes", res is True, out)
check("wizard-password-changed", open(STATE + "/pw").read() == "good-pass-99xyz", open(STATE + "/pw").read())
check("wizard-account-not-from-environment", "someone-else" not in out and calls().count("ok chpasswd") == 1, str(calls()))
check("wizard-lock-then-check", calls()[-2:] == ["ok usermod -L root", "ok /usr/lib/osyr/osyr-factory-check"], str(calls()))
check("wizard-root-locked", os.path.exists(STATE + "/locked") and open(STATE + "/locked").read() == "root")
lines = out.splitlines()
check("wizard-said-why-each-time", lines.count("At least 12 characters.") == 2
      and sum(l.startswith("Not that one") for l in lines) == 2 and out.count("Too easy") == 2 and "do not match" in out and "Password changed" in out, out)
check("wizard-no-skip-offer", "[Y/n]" not in out and "Skipped" not in out and "Enter" not in out, out)

# Ctrl+C does not leave the step; Ctrl+D does, with the way back said
state()
res, out = drive(fb.set_password, KeyboardInterrupt(), "good-pass-99xyz", KeyboardInterrupt(), "good-pass-99xyz", "good-pass-99xyz")
check("wizard-ctrl-c-stays", res is True and open(STATE + "/pw").read() == "good-pass-99xyz" and "cannot be skipped" in out, out)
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
          and calls()[-2:] == ["ok usermod -L root", "ok /usr/lib/osyr/osyr-factory-check"]
          and open(STATE + "/locked").read() == "root" and "root account" in out and "factory password" in out
          and "is locked" in out and "New password" not in out, f"{res} {asked()} {calls()} {out}")
# the boot-time check listed root: the same question, even though a check has run
state("mine-own-pass", before="root", check="safe")
res, out = drive(fb.set_password, "mine-own-pass")
check("wizard-own-root-listed-locks", res is True and asked() == ["Your current password: "] and "ok usermod -L root" in calls(), out)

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
res, out = drive(fb.set_password, "good-pass-99xyz", "good-pass-99xyz")
check("wizard-changed-root-not-locked", res is False and open(STATE + "/pw").read() == "good-pass-99xyz"
      and "WAS changed" in out and "comes back at the next start" in out and "is locked" not in out, f"{res} {out}")
state("mine-own-pass", lock_fails=True, check="root")
res, out = drive(fb.set_password, "mine-own-pass")
check("wizard-own-root-not-locked", res is False and "could not be locked" in out and "is locked" not in out, f"{res} {out}")
# the lock "worked" but the check still lists root: the check's answer comes first
state(check="root")
res, out = drive(fb.set_password, "good-pass-99xyz", "good-pass-99xyz")
check("wizard-check-comes-first", res is False and "WAS changed" in out, f"{res} {out}")
# the lock fails and the check cannot say: not done
state(lock_fails=True)
res, out = drive(fb.set_password, "good-pass-99xyz", "good-pass-99xyz")
check("wizard-lock-fails-check-unknown", res is False, f"{res} {out}")
# the lock command fails but the check says root is safe (it was locked already): done
state(lock_fails=True, check="safe")
res, out = drive(fb.set_password, "good-pass-99xyz", "good-pass-99xyz")
check("wizard-changed-root-already-locked", res is True and "is locked" in out, f"{res} {out}")
state("mine-own-pass", lock_fails=True, check="safe")
res, out = drive(fb.set_password, "mine-own-pass")
check("wizard-own-root-already-locked", res is True and "is locked" in out and asked() == ["Your current password: "], f"{res} {out}")

# chpasswd fails: it says why, and after three times where the way out is
state(fail=True)
res, out = drive(fb.set_password, *["good-pass-99xyz", "good-pass-99xyz"] * 3)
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
        res, out = drive(fb.set_password, "good-pass-99xyz", "good-pass-99xyz", "good-pass-99xyz", "good-pass-99xyz")
    except KeyboardInterrupt:
        res, out = "the interrupt got out", ""
    for n, f in real.items():
        setattr(fb, n, f)
    check(f"wizard-ctrl-c-in-{name}", res is True and "cannot be skipped" in out, f"{res} {out}")
    check(f"wizard-ctrl-c-in-{name}-password-set", open(STATE + "/pw").read() == "good-pass-99xyz")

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

# --- machine steps once, personal steps per person, must_change (M6; the helper is the fake) -----------------------
sys.path.insert(0, os.path.join(ROOT, "tests", "doubles"))
import homekey_fake  # noqa: E402
from osyr import multiuser as mu  # noqa: E402

check("helper-called-with-sudo-by-default", fb.HELPER_SUDO is True and fb.HELPER is None)
MU = os.path.join(TMP, "mu")
os.makedirs(MU, exist_ok=True)
open(os.path.join(MU, "passwd"), "w").write("ana:x:1001:990::/home/ana:/bin/sh\nbob:x:1002:990::/home/bob:/bin/sh\n"
                                          "carol:x:1003:990::/home/carol:/bin/sh\nerin:x:1004:990::/home/erin:/bin/sh\nosyr:x:1000:1000::/home/osyr:/bin/sh\n")
open(os.path.join(MU, "group"), "w").write("wheel:x:10:ana,carol\nosyr-people:x:990:ana,bob,carol,erin\n")
fb.PASSWD_FILE, fb.GROUP_FILE = os.path.join(MU, "passwd"), os.path.join(MU, "group")
INSTALL = os.path.join(MU, "install.conf")
fb.INSTALL_CONF = INSTALL
fb.MACHINE_FLAG = os.path.join(MU, "machine-setup-done")
HK = homekey_fake.HomekeyFake(os.path.join(MU, "hk"))
fb.HELPER, fb.HELPER_SUDO = homekey_fake.PATH, False
ORDER = []
for name in ("set_language", "set_keyboard", "set_timezone", "network", "assistant", "set_own_language", "set_look",
             "own_assistant", "set_password"):
    def rec(_n=name):
        ORDER.append(_n)
        return True
    rec.__name__ = name
    setattr(fb, name, rec)
real_personal_password = fb.personal_password


def rec_personal_password():
    ORDER.append("personal_password")
    return real_personal_password()


rec_personal_password.__name__ = "personal_password"
fb.personal_password = rec_personal_password
real_mark = fb.mark_machine_done


def fake_mark():
    ORDER.append("mark_machine_done")
    open(fb.MACHINE_FLAG, "w").close()
    return True


fb.mark_machine_done = fake_mark
UIDS = {"ana": 1001, "bob": 1002, "carol": 1003, "erin": 1004, "osyr": 1000}
SECRETS = ("temp-pass-1234", "good-new-pass-9", "wrong-temp-pass", "other-pass-9876")


def home_flag(name):
    return os.path.join(MU, "home", name, "firstboot-done")


def reset_flags(*names):
    for n in names:
        try:
            os.remove(home_flag(n))
        except OSError:
            pass


def as_person(name, *answers, argv=(), force=None, env_must=False, sudo_pw="mine-own-pass"):
    """Run main() as person `name`: their own home flag, the helper's environment as sudo would give it."""
    ORDER[:] = []
    fb.pwd.getpwuid = lambda u, _n=name: types.SimpleNamespace(pw_name=_n)
    fb.FLAG = home_flag(name)
    fb.HELPER_ENV = HK.env(SUDO_UID=UIDS[name], **({"OSYR_HOMEKEY_FAKE_FORCE": force} if force else {}))
    if env_must:
        os.environ["OSYR_MUST_CHANGE"] = "1"
    sys.argv = ["osyr-firstboot", *argv]
    state(sudo_pw)  # the pretend sudo: a clean list of calls
    old_home = os.environ.get("HOME")
    os.environ["HOME"] = os.path.join(MU, "home", name)   # (the phrase reminder is in the person's own home)
    try:
        return drive(fb.main, *answers)
    except EOFError:
        return "the end of input got out", ""
    finally:
        os.environ.pop("OSYR_MUST_CHANGE", None)
        os.environ["HOME"] = old_home
        sys.argv = ["osyr-firstboot"]


class TypeBack:
    """people.confirm_phrase's questions answered: the asked groups of the phrase the fake helper keeps for `name`
    (right), or EOF after `stop_after` questions (the person left: Ctrl+D)."""

    def __init__(self, name, right=True, stop_after=None):
        self.name, self.right, self.stop_after, self.asked, self.said = name, right, stop_after, 0, []

    def say(self, text=""):
        self.said.append(text)

    def ask(self, prompt):
        import re as _re
        self.asked += 1
        if self.stop_after is not None and self.asked > self.stop_after:
            raise EOFError
        i = int(_re.search(r"group number (\d+)", prompt).group(1)) - 1
        return HK.state()["people"][self.name]["phrase"].split("-")[i] if self.right else "XXXX"

    def clear(self):
        self.said.append("<clear>")


def phrase_due(name):
    return os.path.exists(os.path.join(MU, "home", name, ".local", "state", "osyr", "phrase-due"))


def must_change_again(name="bob"):
    HK.call("reset", (name,), ("temp-pass-1234",))
    reset_flags(name)


def passwd_calls_since(n):
    return [c for c in HK.calls()[n:] if "passwd" in str(c.get("argv"))]


for n in ("ana", "bob", "carol", "erin", "osyr"):
    os.makedirs(os.path.join(MU, "home", n), exist_ok=True)
os.system = lambda c: 0
fb.ask = lambda *a, **k: ""
# ana, carol and erin with passwords of their own (create without --must-change: the installer's first person, or
# people who already changed theirs); bob just added by an administrator (osyr people add: create --must-change),
# never logged in: his first start must ask for his own
for n in ("ana", "bob", "carol", "erin"):
    res, _ = HK.call("create", (n, "--must-change") if n == "bob" else (n,), ("temp-pass-1234",))
    check(f"mu-fake-creates-{n}", res["ok"], str(res))
check("mu-bob-must-change", HK.state()["people"]["bob"]["must_change"] and not HK.state()["people"]["ana"]["must_change"])

PERSONAL = ["set_own_language", "set_keyboard", "set_look", "own_assistant"]
MACHINE = ["set_language", "set_timezone", "network", "assistant"]

# the USB stick: no install.conf, one run, the steps as before, the machine flag never written
rc, out = as_person("osyr", sudo_pw="osyr")
check("mode-stick-without-install-conf", fb.mode() == "stick")
check("stick-steps-as-before", rc == 0 and ORDER == ["set_language", "set_keyboard", "set_timezone", "set_password",
                                                      "network", "assistant"] and not os.path.exists(fb.MACHINE_FLAG), f"{rc} {ORDER}")
check("stick-flag-written", os.path.exists(home_flag("osyr")))
check("stick-says-the-factory-password", "known to everyone" in out, out)
# an installed disk whose account is not a person (a machine updated from before 0.60, plain home): the stick's flow
open(INSTALL, "w").write("LOGIN_USER=osyr\n")
rc, out = as_person("osyr", argv=("--force",))
check("installed-but-not-a-person-is-stick", fb.mode() == "stick" and ORDER[3] == "set_password", str(ORDER))
reset_flags("osyr")

# a person who is not an administrator, before the machine was set up: personal steps only, the machine flag stays away
n0 = len(HK.calls())
BOB_PHRASE_BEFORE = HK.state()["people"]["bob"]["phrase"]
rc, out = as_person("bob", "temp-pass-1234", "good-new-pass-9", "good-new-pass-9")
check("mode-person-on-installed-disk", fb.mode() == "person")
check("person-not-admin-no-machine-steps", rc == 0 and ORDER == ["personal_password"] + PERSONAL
      and not os.path.exists(fb.MACHINE_FLAG), f"{rc} {ORDER} {out}")
check("person-not-admin-told-to-ask-one", "An administrator has not set up the computer" in out, out)
check("person-flag-written", os.path.exists(home_flag("bob")))
# must_change handled through the helper: the password changed in the helper's state, the flag cleared, no chpasswd
st = HK.state()["people"]["bob"]
check("must-change-through-helper", st["password"] == "good-new-pass-9" and st["must_change"] is False, str(st))
check("must-change-never-chpasswd-or-sudo", calls() == [], str(calls()))
check("must-change-helper-passwd-called-once", len(passwd_calls_since(n0)) == 1, str(HK.calls()[n0:]))
check("must-change-secrets-not-in-argv-log-or-screen", all(sv not in str(HK.calls()) and sv not in out for sv in SECRETS),
      str(HK.calls()[-2:]))
check("must-change-asked-current-new-repeat", asked() == ["Current password: ", "New password: ", "Repeat it: "], str(asked()))
# must_change is asked with `status` alone (the sudo rule allows nothing else, and a person gets only their own row)
st_calls = [c["argv"] for c in HK.calls() if c["argv"][:1] == ["status"]]
check("must-change-status-asked-without-name", st_calls and all(c == ["status"] for c in st_calls), st_calls)
# ...and his own recovery phrase: the one the administrator saw was replaced by the helper in the same change, shown
# (here nobody types it back: stdin is empty), so the reminder stays for his next login
check("must-change-new-phrase-made", HK.state()["people"]["bob"]["phrase"] != BOB_PHRASE_BEFORE)
check("must-change-phrase-owed-when-not-typed-back", phrase_due("bob") and "RECOVERY PHRASE" in out
      and HK.state()["people"]["bob"]["phrase"] in out, out[-400:])
# the next first start (flag gone, must_change cleared): the phrase still owed is made again from his password, shown
# once and typed back; the reminder goes
reset_flags("bob")
before = HK.state()["people"]["bob"]["phrase"]
real_io = fb.phrase_io
fb.phrase_io = lambda: TypeBack("bob")
try:
    rc, out = as_person("bob", "good-new-pass-9")
finally:
    fb.phrase_io = real_io
check("owed-phrase-made-next-start", rc == 0 and asked() == ["Your password: "] and not phrase_due("bob")
      and HK.state()["people"]["bob"]["phrase"] != before
      and [c["argv"] for c in HK.calls()[-3:]].count(["recovery"]) == 1, f"{rc} {asked()} {out[-300:]}")
# left empty: never blocks the first start, the reminder stays
fb.phrase_io = real_io
open(os.path.join(MU, "home", "bob", ".local", "state", "osyr", "phrase-due"), "w").close()
reset_flags("bob")
rc, out = as_person("bob", "")
check("owed-phrase-left-empty-goes-on", rc == 0 and phrase_due("bob") and ORDER == ["personal_password"] + PERSONAL,
      f"{rc} {ORDER} {out[-200:]}")
# the session already asked it in this login (osyr-session says OSYR_MUST_CHANGE=done): asked once per login, not
# again here; the reminder stays for the next login
reset_flags("bob")
os.environ["OSYR_MUST_CHANGE"] = "done"
try:
    rc, out = as_person("bob", "good-new-pass-9")
finally:
    os.environ.pop("OSYR_MUST_CHANGE", None)   # (as_person drops it already)
check("owed-phrase-once-per-login", rc == 0 and asked() == [] and phrase_due("bob"), f"{rc} {asked()} {out[-200:]}")
os.remove(os.path.join(MU, "home", "bob", ".local", "state", "osyr", "phrase-due"))
reset_flags("bob")
os.remove(home_flag("bob")) if os.path.exists(home_flag("bob")) else None
open(home_flag("bob"), "w").close()   # (bob's first start is done again, as before these cases)
# a person with no must_change is not asked for a password at all
rc, out = as_person("erin")
check("no-must-change-no-password-question", rc == 0 and asked() == [] and "Current password" not in out
      and ORDER[0] == "personal_password", f"{asked()} {out}")

# the first administrator: personal steps, then the machine steps once, then the flag
rc, out = as_person("ana")
check("admin-first-login-personal-then-machine", rc == 0
      and ORDER == ["personal_password"] + PERSONAL + MACHINE + ["mark_machine_done"], f"{rc} {ORDER}")
check("machine-flag-written", os.path.exists(fb.MACHINE_FLAG))
check("admin-told-about-machine-steps", "You are an administrator" in out, out)
check("admin-has-no-factory-password-flow", "known to everyone" not in out, out)
# the machine steps are done: a second administrator's first login runs only the personal steps
rc, out = as_person("carol")
check("second-admin-only-personal-steps", rc == 0 and ORDER == ["personal_password"] + PERSONAL, f"{rc} {ORDER}")
check("second-admin-not-told-the-machine-is-unset", "has not set up" not in out and "You are an administrator" not in out, out)
rc, out = as_person("bob")   # his flag is there already: nothing at all
check("already-done-runs-nothing", rc == 0 and ORDER == [] and out == "", f"{rc} {ORDER}")
# --force runs the machine steps again for an administrator, never for a person who is not one
rc, out = as_person("ana", argv=("--force",))
check("force-reruns-machine-for-admin", ORDER == ["personal_password"] + PERSONAL + MACHINE + ["mark_machine_done"], str(ORDER))
rc, out = as_person("bob", argv=("--force",))
check("force-never-machine-for-non-admin", ORDER == ["personal_password"] + PERSONAL, str(ORDER))
check("machine-flag-is-not-per-person", not os.path.exists(os.path.join(MU, "home", "ana", "machine-setup-done")))

# The installer carried the USB's first-start answers (osyr/carry.py writes the flag at firstboot's own place): the
# disk's first start asks nothing; --force still asks everything. A carry that left something behind: no flag, the
# first start runs (with the carried answers as what is there now)
from osyr import carry  # noqa: E402


def carried_home(tag, ai_json='{"active": "local", "providers": {}}'):
    stick = os.path.join(TMP, f"stick-{tag}")
    for rel, text in ((".local/state/osyr/firstboot-done", ""), (".config/osyr/lang", "LANG=de_DE.UTF-8\n"),
                      (".config/osyr/ai.json", ai_json)):
        os.makedirs(os.path.dirname(os.path.join(stick, rel)), exist_ok=True)
        open(os.path.join(stick, rel), "w").write(text)
    home = os.path.join(MU, "home", f"carried-{tag}")
    os.makedirs(home, mode=0o700)
    return home, carry.write(home, os.getuid(), os.getgid(), carry.collect(stick))


keep_home_flag = home_flag
home, (carried, failed) = carried_home("all")
home_flag = lambda n, _h=home: os.path.join(_h, carry.FIRSTBOOT_FLAG)   # noqa: E731
check("carried-flag-written", failed == {} and carried == ["language", "assistant"]
      and os.path.exists(home_flag("carol")), f"{carried} {failed}")
rc, out = as_person("carol")
check("carried-first-start-asks-nothing", rc == 0 and ORDER == [] and out == "", f"{rc} {ORDER} {out[-200:]}")
rc, out = as_person("carol", argv=("--force",))
check("carried-force-still-asks", rc == 0 and ORDER == ["personal_password"] + PERSONAL + MACHINE + ["mark_machine_done"],
      str(ORDER))
home, (carried, failed) = carried_home("partial", ai_json="{broken")
home_flag = lambda n, _h=home: os.path.join(_h, carry.FIRSTBOOT_FLAG)   # noqa: E731
check("carried-partial-no-flag", "assistant" in failed and carried == ["language"]
      and not os.path.exists(home_flag("carol")), f"{carried} {failed}")
rc, out = as_person("carol")
check("carried-partial-first-start-runs", rc == 0 and ORDER == ["personal_password"] + PERSONAL, f"{rc} {ORDER}")
home_flag = keep_home_flag

# a failing personal step does not stop the first start or the other steps
reset_flags("carol")
real_look = fb.set_look


def failing_look():
    raise OSError("no home")


failing_look.__name__ = "set_look"
fb.set_look = failing_look
rc, out = as_person("carol")
check("person-failing-step-skipped", rc == 0 and ORDER == ["personal_password", "set_own_language", "set_keyboard", "own_assistant"]
      and "This step failed" in out and os.path.exists(home_flag("carol")), f"{rc} {ORDER} {out}")
fb.set_look = real_look
reset_flags("carol")

# must_change: wrong current password, a weak one refused before the helper, a mismatch, then done
must_change_again()
n0 = len(HK.calls())
rc, out = as_person("bob", "wrong-temp-pass", "good-new-pass-9", "good-new-pass-9",   # wrong current -> asked again
                    "temp-pass-1234", "password1234", "good-new-pass-9", "other-pass-9876", "good-new-pass-9", "good-new-pass-9")
st = HK.state()["people"]["bob"]
check("must-change-wrong-current-then-done", rc == 0 and st["password"] == "good-new-pass-9" and st["must_change"] is False
      and "not your current password" in out and "Too easy" in out and "do not match" in out, f"{rc} {out}")
check("must-change-weak-never-reaches-the-helper", len(passwd_calls_since(n0)) == 2, str(passwd_calls_since(n0)))
# the same password again: refused before the helper and by the helper (SAME_PASSWORD), the flag kept; then a new one,
# and the new phrase typed back: the reminder goes
must_change_again()
n0 = len(HK.calls())
fb.phrase_io = lambda: TypeBack("bob")
try:
    rc, out = as_person("bob", "temp-pass-1234", "temp-pass-1234", "temp-pass-1234", "good-new-pass-9", "good-new-pass-9")
finally:
    fb.phrase_io = real_io
st = HK.state()["people"]["bob"]
check("must-change-same-refused-then-done", rc == 0 and "your current password" in out and st["must_change"] is False
      and st["password"] == "good-new-pass-9" and len(passwd_calls_since(n0)) == 1 and not phrase_due("bob"),
      f"{rc} {out[-300:]}")
must_change_again()
rc, out = as_person("bob", "temp-pass-1234", "good-new-pass-9", "good-new-pass-9", force="passwd=SAME_PASSWORD")
check("must-change-helper-same-said", "your current password" in out and HK.state()["people"]["bob"]["must_change"], out[-300:])
# Ctrl+D leaves: flag unwritten, still must_change, exit 1, the way back said, no other step ran
must_change_again()
rc, out = as_person("bob", "temp-pass-1234", EOFError())
check("must-change-ctrl-d-leaves", rc == 1 and not os.path.exists(home_flag("bob"))
      and HK.state()["people"]["bob"]["must_change"] and "comes back" in out and "not finished" in out, f"{rc} {out}")
check("must-change-leaving-runs-no-other-step", ORDER == ["personal_password"], str(ORDER))
# Ctrl+C does not leave the step
must_change_again()
rc, out = as_person("bob", "temp-pass-1234", KeyboardInterrupt(), "good-new-pass-9", "good-new-pass-9")
check("must-change-ctrl-c-stays", rc == 0 and "cannot be skipped" in out
      and HK.state()["people"]["bob"]["password"] == "good-new-pass-9", f"{rc} {out}")
# the helper says WEAK_PASSWORD (its own list may be longer): said, and the person asked again
must_change_again()
rc, out = as_person("bob", "temp-pass-1234", "good-new-pass-9", "good-new-pass-9", EOFError(), force="passwd=WEAK_PASSWORD")
check("must-change-helper-weak-said", rc == 1 and "Too easy to guess" in out and HK.state()["people"]["bob"]["must_change"], f"{rc} {out}")
# too many wrong tries: stops, comes back
must_change_again()
rc, out = as_person("bob", "temp-pass-1234", "good-new-pass-9", "good-new-pass-9", force="passwd=RATE_LIMITED")
check("must-change-rate-limited-stops", rc == 1 and "wait a minute" in out and not os.path.exists(home_flag("bob")), f"{rc} {out}")
# another failure code: named, asked again, a hint after three
must_change_again()
rc, out = as_person("bob", "temp-pass-1234", *["good-new-pass-9", "good-new-pass-9"] * 3, EOFError(), force="passwd=IO")
check("must-change-other-failure-hint", rc == 1 and out.count("Could not change it (IO)") == 3 and "keeps failing" in out, out)
# the session says OSYR_MUST_CHANGE=1 although the key file does not: asked all the same
reset_flags("carol")
HK.call("passwd", (), ("temp-pass-1234", "carol-own-pass-1"), sudo_uid=UIDS["carol"])
rc, out = as_person("carol", "carol-own-pass-1", "good-new-pass-9", "good-new-pass-9", env_must=True)
check("must-change-from-the-session-env", rc == 0 and HK.state()["people"]["carol"]["password"] == "good-new-pass-9"
      and asked() == ["Current password: ", "New password: ", "Repeat it: "], f"{rc} {asked()} {out}")

# the helper is run through multiuser.call_helper with sudo (the default), passwords as stdin lines, never arguments
seen = {}
real_call = mu.call_helper


def spy(command, args=(), secret_lines=(), **kw):
    seen.update(command=command, args=args, lines=secret_lines, kw=kw)
    return mu.result("OK")


fb.HELPER, fb.HELPER_SUDO, fb.HELPER_ENV = None, True, None
mu.call_helper = spy
try:
    fb.homekey("passwd", ("old-secret-1234", "new-secret-1234"))
finally:
    mu.call_helper = real_call
check("passwd-through-call-helper-with-sudo", seen.get("command") == "passwd" and seen["kw"].get("sudo") is True
      and seen["lines"] == ("old-secret-1234", "new-secret-1234") and seen["args"] == (), str(seen))
fb.HELPER, fb.HELPER_SUDO = homekey_fake.PATH, False

# the installed disk never tries the factory password with sudo (a failed try counts towards the lockout)
state("my-own-password-1")
PROMPTS.clear()
fb.read_password = typed("my-own-password-1")
fb.SUDO_PASSWORD = None
ok_, _e = fb.sudo(["true"], None, retry=False)
check("installed-disk-asks-for-the-password-once", ok_ and PROMPTS == ["Your password (the machine's settings need it): "]
      and fb.SUDO_PASSWORD == "my-own-password-1", f"{PROMPTS}")
check("installed-disk-main-starts-without-a-sudo-password", "SUDO_PASSWORD = None" in
      open(os.path.join(OVERLAY, "usr", "bin", "osyr-firstboot")).read())
fb.mark_machine_done = real_mark
# the real marker: root writes the flag through sudo (the pretend one runs the command as is)
state("mine")
fb.SUDO_PASSWORD = "mine"
ok_ = fb.mark_machine_done()
check("mark-machine-done-uses-sudo", "ok mkdir -p " + os.path.dirname(fb.MACHINE_FLAG) in calls(), str(calls()))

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
