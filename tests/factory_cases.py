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
REFUSED = [("", "carlos"), ("short1", "carlos"), ("1234567", "carlos"),  # too short
           ("osyrosyr", "carlos"), ("OSYR", "carlos"),  # the factory one, repeated or in capitals
           ("Carlos123", "carlos123"), ("carlos123", "carlos123"),  # the user name
           ("qwertyuiop", "carlos"), ("QWERTYUI", "carlos"), ("poiuytrewq", "carlos"),  # keyboard rows
           ("asdfghjkl", "carlos"), ("lkjhgfdsa", "carlos"),
           ("12345678", "carlos"), ("1234567890", "carlos"), ("azertyuiop", "carlos"),
           ("password", "carlos"), ("PASSWORD", "carlos"), ("aaaaaaaa", "carlos")]
for pw in GOOD:
    check(f"rule-accepts {pw!r}", factorypw.refusal(pw, "carlos") is None, str(factorypw.refusal(pw, "carlos")))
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
if given != open(st + "/pw").read():
    print("Sorry, try again.", file=sys.stderr)
    sys.exit(1)
if cmd[:1] == ["chpasswd"]:
    if os.path.exists(st + "/chpasswd-fails"):
        print("chpasswd: no space left", file=sys.stderr)
        sys.exit(1)
    open(st + "/pw", "w").write(sys.stdin.read().strip().split(":", 1)[1])
elif cmd[:2] == ["passwd", "-l"]:
    open(st + "/locked", "w").write(cmd[2])
sys.exit(0)
''')
os.chmod(os.path.join(BIN, "sudo"), 0o755)
os.environ["PATH"] = BIN + os.pathsep + os.environ["PATH"]
os.environ["FAKE_SUDO_STATE"] = STATE

fb = load("osyr_firstboot", os.path.join(OVERLAY, "usr", "bin", "osyr-firstboot"))
fb.security.SUDO = os.path.join(BIN, "sudo")  # the wizard calls sudo by its full path: here, the pretend one
fb.say = lambda text, delay=0: print(text)
fb.getpass.getuser = lambda: "carlos123"
fb.ask = lambda *a, **k: (_ for _ in ()).throw(AssertionError(f"asked {a}"))  # no question may be asked


def state(pw=None, fail=False):
    for f in os.listdir(STATE):
        os.remove(os.path.join(STATE, f))
    open(os.path.join(STATE, "pw"), "w").write(pw or "osyr")
    if fail:
        open(os.path.join(STATE, "chpasswd-fails"), "w").close()
    fb.SUDO_PASSWORD = "osyr"


def typed(*answers):
    """read_password answering from a list; an exception in it is raised instead."""
    it = iter(answers)

    def read(prompt):
        a = next(it, EOFError())
        if isinstance(a, BaseException):
            raise a
        return a
    return read


def drive(fn, *answers):
    fb.read_password = typed(*answers)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        res = fn()
    return res, out.getvalue()


# Enter, a short one, the factory one, the user name, a keyboard row, a mismatch... then a good one
state()
res, out = drive(fb.set_password, "", "short1", "osyrosyr", "carlos123", "qwertyuiop", "12345678",
                 "good-pass-9", "other-pass-9", "good-pass-9", "good-pass-9")
check("wizard-completes", res is True, out)
check("wizard-password-changed", open(STATE + "/pw").read() == "good-pass-9", open(STATE + "/pw").read())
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

# the password was already changed by someone (passwd before the wizard): it says so and goes on
state("mine-own-pass")
res, out = drive(fb.set_password)
check("wizard-already-own", res is True and "already" in out and "New password" not in out, out)

# chpasswd fails: it says why, and after three times where the way out is
state(fail=True)
res, out = drive(fb.set_password, *["good-pass-9", "good-pass-9"] * 3)
check("wizard-failing-chpasswd", res is False and out.count("Could not change it") == 3 and "keeps failing" in out, out)

# Ctrl+C anywhere in the step (the title, the sudo check, the change itself) does not leave it
real = {n: getattr(fb, n) for n in ("say", "password_is_factory", "sudo")}


def once(fn):
    """fn, but raising Ctrl+C the first time it is called."""
    hit = []

    def wrapper(*a, **k):
        if not hit:
            hit.append(1)
            raise KeyboardInterrupt
        return fn(*a, **k)
    return wrapper


for name, only_for in (("say", None), ("password_is_factory", None), ("sudo", "chpasswd")):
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
    fb.set_password = lambda: True
    state("mine-own-pass")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = fb.main()
    check("main-finishes-with-own-password", rc == 0 and os.path.exists(fb.FLAG), out.getvalue())
    check("main-quiet-when-already-own", "known to everyone" not in out.getvalue(), out.getvalue())
finally:
    os.system = real_system

# --- the image's files --------------------------------------------------------------------------
for name in ("system-auth", "login"):
    text = open(os.path.join(OVERLAY, "etc", "pam.d", name)).read()
    check(f"pam-{name}-no-nullok", "nullok" not in text, "an empty password would let anyone in")
sway = open(os.path.join(OVERLAY, "etc", "sway", "config")).read()
line = next(l for l in sway.splitlines() if "osyr-firstboot" in l)
check("sway-chat-only-with-the-flag", "firstboot-done" in line and "osyr-chat" in line and "&&" not in line
      and "${XDG_STATE_HOME:-$HOME/.local/state}" in line and not any(v in line for v in ("$mod", "$term"[:0] or "$mod")),
      line)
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

shutil.rmtree(TMP, ignore_errors=True)
for b in bad:
    print("FAIL", b)
print(f"{len(bad)} failed" if bad else "factory cases: all passed")
sys.exit(1 if bad else 0)
