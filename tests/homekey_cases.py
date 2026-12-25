#!/usr/bin/env python3
"""OSYR — cases for the per-person home keys (osyr/homekey.py, /usr/lib/osyr/osyr-homekey; docs/MULTIUSER-PLAN.md
2.3 and section 6).

Usage: tests/homekey_cases.py     prints the cases that fail; exit code 1 if any. No root, no kernel keys: the real
helper code runs on a folder made like a machine with tests/doubles/fscrypt_fake.py (the kernel's key identifier
computed as the kernel does). The real argon2id runs in a few cases only (it takes ~0.8 s each here).
"""
import ctypes
import json
import os
import shutil
import signal
import re
import subprocess
import sys
import tempfile
import time
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
HELPER = os.path.join(LIB, "osyr-homekey")
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.join(HERE, "doubles"))
from osyr import homekey, multiuser as mu  # noqa: E402
from osyr.passwords import ossl  # noqa: E402
import fscrypt_fake  # noqa: E402

names, bad = [], []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


PW = "a long garden password 1"
PW2 = "another fine password 22"
PW3 = "third time lucky pass 333"
WEAK = "short"


def machine(fast=True, **kw):
    s = fscrypt_fake.FakeSystem(tempfile.mkdtemp(prefix="osyr-homekey-"), fast=fast, **kw)
    s.add_person("ana", 1001, admin=True)
    s.add_person("bo", 1002)
    return s


def call(s, cmd, args=(), lines=(), env=None):
    """homekey.run with stdin from a pipe."""
    r, w = os.pipe()
    os.write(w, "".join(x + "\n" for x in lines).encode())
    os.close(w)
    try:
        return homekey.run([cmd, *args], env or {}, s, stdin_fd=r)
    finally:
        os.close(r)


def pam(s, cmd, user, lines=()):
    return call(s, cmd, (), lines, {"PAM_USER": user, "PAM_TYPE": mu.COMMANDS[cmd].pam_type})


def sudo(s, cmd, uid, lines=(), args=()):
    return call(s, cmd, args, lines, {"SUDO_UID": str(uid)})


def keyfile(s, name):
    hk = homekey.Homekey(s)
    _p, kf, code = hk.find(hk.account(name=name))
    return kf


def kpath(s, name):
    kf = keyfile(s, name)
    return mu.keyfile_path(kf["home_id"], s.path(mu.HOMEKEYS))


def loaded(s, name):
    return s.kernel.key_status(bytes.fromhex(keyfile(s, name)["key_id"])) == "present"


# --- create ---------------------------------------------------------------------------------------------------

s = machine()
res = call(s, "create", ("ana",), (PW,))
check("create-ok", res["ok"] and res["user"] == "ana" and res["uid"] == 1001 and mu.HOME_ID_RE.match(res["home_id"]),
      res)
kf = keyfile(s, "ana")
check("create-keyfile-valid", kf and mu.validate_keyfile(kf) == ("OK", ""), kf)
check("create-two-protectors", kf and [p["kind"] for p in kf["protectors"]] == ["password", "recovery"])
check("create-kdf-pinned", kf and all(p["kdf"]["t"] == mu.KDF_T and p["kdf"]["m"] == mu.KDF_M_KIB and
                                      p["kdf"]["p"] == mu.KDF_P for p in kf["protectors"]))
check("create-salts-differ", kf and kf["protectors"][0]["kdf"]["salt"] != kf["protectors"][1]["kdf"]["salt"])
st = os.stat(kpath(s, "ana"))
check("create-keyfile-0600", st.st_mode & 0o777 == 0o600, oct(st.st_mode))
check("create-homekeys-0700", os.stat(s.path(mu.HOMEKEYS)).st_mode & 0o777 == 0o700)
home = s.path("/home/ana")
check("create-home-0700", os.stat(home).st_mode & 0o777 == 0o700)
pol = s.kernel.get_policy(home)
check("create-policy", homekey.policy_ok(pol, kf["key_id"]), pol)
check("create-key-id-is-kernels", kf["key_id"] == list(s.kernel.state()["policies"].values())[0]["key_id"])
check("create-key-removed-after", not loaded(s, "ana"), s.kernel.state())
check("create-skel-copied", os.path.isfile(os.path.join(home, ".bashrc")) and
      os.path.isfile(os.path.join(home, ".config", "x")))
check("create-chown-home-and-skel", ("home/ana", 1001, 1001) in s.chowns and
      ("home/ana/.config/x", 1001, 1001) in s.chowns, s.chowns)
check("create-phrase-on-fd3", len(s.fd3) == 1 and re.fullmatch(r"([0-9A-Z]{4}-){13}[0-9A-Z]{4}", s.fd3[0]), s.fd3)
check("create-chpasswd", s.shadow_field("ana") == s.marker("ana", PW), s.shadow_field("ana"))
phrase_ana = s.fd3[0]
check("create-phrase-opens-recovery", homekey.Homekey(s).unwrap(kf, "recovery", mu.secret_of(phrase_ana))[0]
      is not None)
check("create-password-opens", homekey.Homekey(s).unwrap(kf, "password", bytearray(PW.encode()))[0] is not None)
check("create-own-password-no-must-change", kf["must_change"] is False)   # the installer's first person
# (osyr people add: an administrator chose the password, so the person chooses their own at their first login)
sm = machine()
res = call(sm, "create", ("bo", "--must-change"), (PW,))
kf_bo = keyfile(sm, "bo")
check("create-must-change-flag", res["ok"] and kf_bo and kf_bo["must_change"] is True
      and mu.validate_keyfile(kf_bo) == ("OK", ""), (res, kf_bo))
res = pam(sm, "open", "bo", (PW,))
check("create-must-change-login-says", res["ok"] and res["must_change"] is True, res)
res = sudo(sm, "passwd", 1002, (PW, PW2))
check("create-must-change-passwd-clears", res["ok"] and keyfile(sm, "bo")["must_change"] is False, res)
pam(sm, "close", "bo")
res = pam(sm, "open", "bo", (PW2,))
check("create-must-change-cleared-at-login", res["ok"] and res["must_change"] is False, res)

check("create-refuses-existing-home", call(s, "create", ("ana",), (PW,))["code"] == "EXISTS")
os.rename(s.path("/home/ana"), s.path("/home/ana-x"))
check("create-refuses-existing-keyfile", call(s, "create", ("ana",), (PW,))["code"] == "EXISTS")
os.rename(s.path("/home/ana-x"), s.path("/home/ana"))
check("create-refuses-not-person", call(s, "create", ("root",), (PW,))["code"] == "NOT_A_PERSON")
check("create-refuses-unknown", call(s, "create", ("zed",), (PW,))["code"] == "NOT_A_PERSON")
check("create-refuses-weak", call(s, "create", ("bo",), (WEAK,))["code"] == "WEAK_PASSWORD")
check("create-refuses-keyboard-row", call(s, "create", ("bo",), ("1234567890",))["code"] == "WEAK_PASSWORD")
s.fd3_closed = True
check("create-needs-fd3", call(s, "create", ("bo",), (PW,))["code"] == "USAGE")
check("create-needs-fd3-nothing-made", not os.path.exists(s.path("/home/bo")))
s.fd3_closed = False
s2 = machine()
s2.kernel._save(dict(s2.kernel.state(), encrypt=False))
res = call(s2, "create", ("bo",), (PW,))
check("create-no-encrypt-fs-refused", res["code"] == "IO" and not os.path.exists(s2.path("/home/bo"))
      and not os.listdir(s2.path(mu.HOMEKEYS)) or res["code"] == "IO" and
      [n for n in os.listdir(s2.path(mu.HOMEKEYS)) if n.endswith(".json")] == [], res)
check("create-no-encrypt-key-removed", s2.kernel.state()["loaded"] == {}, s2.kernel.state())
s3 = machine(crash_at="after-keyfile")
try:
    call(s3, "create", ("bo",), (PW,))
    check("create-crash-raised", False)
except homekey.Crash:
    pass
check("create-crash-after-keyfile-rolled-back", not os.path.exists(s3.path("/home/bo")) and
      not [n for n in os.listdir(s3.path(mu.HOMEKEYS)) if n.endswith(".json")] and
      s3.kernel.state()["loaded"] == {}, os.listdir(s3.path(mu.HOMEKEYS)))
s4 = machine()
os.rmdir(s4.path(mu.STATE))
check("create-no-state-folder", call(s4, "create", ("bo",), (PW,))["code"] == "IO" and
      not os.path.exists(s4.path(mu.STATE)) and not os.path.exists(s4.path("/home/bo")))
s4.chpasswd_fails = True
os.makedirs(s4.path(mu.STATE))
res = call(s4, "create", ("bo",), (PW,))
check("create-chpasswd-fail-rolled-back", res["code"] == "IO" and not os.path.exists(s4.path("/home/bo")), res)

# --- check, open ----------------------------------------------------------------------------------------------

res = pam(s, "check", "ana")
check("check-encrypted", res["ok"] and res["encrypted"] is True, res)
res = pam(s, "check", "root")
check("check-not-person", res["ok"] and res["encrypted"] is False, res)
os.makedirs(s.path("/home/bo"))
res = pam(s, "check", "bo")
check("check-plain-home", res["ok"] and res["encrypted"] is False, res)
s.kernel.force_policy(s.path("/home/bo"), key_id="00" * 16)
res = pam(s, "check", "bo")   # (let through: open refuses and the session starts locked, with its notice)
check("check-encrypted-without-keyfile-passes", res["ok"] and res["encrypted"] is True, res)
check("open-encrypted-without-keyfile", pam(s, "open", "bo", (PW,))["code"] == "NO_KEYFILE")
import shutil  # noqa: E402
shutil.rmtree(s.path("/home/bo"))
st = s.kernel.state()
st["policies"].pop(os.path.realpath(s.path("/home/bo")))
s.kernel._save(st)
check("check-wrong-pam-type", call(s, "check", (), (), {"PAM_USER": "ana", "PAM_TYPE": "open_session"})["code"]
      == "USAGE")
check("check-no-pam-user", call(s, "check", (), (), {"PAM_TYPE": "account"})["code"] == "USAGE")
check("check-user-only-from-env", call(s, "check", ("ana",), (), {"PAM_USER": "ana", "PAM_TYPE": "account"})["code"]
      == "USAGE")
res = pam(s, "open", "root", ("x",))
check("open-not-person", res["ok"] and res["encrypted"] is False, res)
res = pam(s, "open", "ana", (PW2,))
check("open-wrong-password", res["code"] == "BAD_SECRET" and not loaded(s, "ana"), res)
res = pam(s, "open", "ana", ("",))
check("open-empty-password", res["code"] == "BAD_SECRET" and not loaded(s, "ana"), res)
res = pam(s, "open", "ana", (PW,))
check("open-ok", res["ok"] and res["encrypted"] is True and res["must_change"] is False and loaded(s, "ana"), res)
check("open-counts-nothing", not os.path.exists(s.path(mu.TRIES)) or not os.listdir(s.path(mu.TRIES)))

# Account re-checks
s.set_shadow("ana", "!" + s.shadow_field("ana"))
check("open-locked-account", pam(s, "open", "ana", (PW,))["code"] == "ACCOUNT_LOCKED")
s.set_shadow("ana", s.shadow_field("ana")[1:])
lines = open(s.path("/etc/shadow")).read().replace("ana:" + s.shadow_field("ana") + ":20000:0:99999:7::",
                                                     "ana:" + s.shadow_field("ana") + ":20000:0:99999:7::100")
open(s.path("/etc/shadow"), "w").write(lines)
check("open-expired-account", pam(s, "open", "ana", (PW,))["code"] == "ACCOUNT_LOCKED")
open(s.path("/etc/shadow"), "w").write(lines.replace("7::100:", "7:::"))
check("open-after-unexpire", pam(s, "open", "ana", (PW,))["ok"])
grp = open(s.path("/etc/group")).read()
open(s.path("/etc/group"), "w").write(grp.replace(f"{mu.GROUP}:x:{mu.GID}:ana,bo", f"{mu.GROUP}:x:{mu.GID}:bo"))
res = pam(s, "open", "ana", (PW,))
check("open-not-in-people-opens-nothing", res["ok"] and res["encrypted"] is False, res)
open(s.path("/etc/group"), "w").write(grp)

# Policy and key id mismatches
kf = keyfile(s, "ana")
s.kernel.remove_key(bytes.fromhex(kf["key_id"]))
s.kernel.force_policy(home, key_id="11" * 16)
res = pam(s, "open", "ana", (PW,))
check("open-policy-key-mismatch", res["code"] == "POLICY_MISMATCH" and not loaded(s, "ana"), res)
s.kernel.force_policy(home, key_id=kf["key_id"], flags=0)
check("open-policy-padding-mismatch", pam(s, "open", "ana", (PW,))["code"] == "POLICY_MISMATCH")
s.kernel.force_policy(home, key_id=kf["key_id"], version=1)
check("open-policy-v1-refused", pam(s, "open", "ana", (PW,))["code"] == "POLICY_MISMATCH")
s.kernel.force_policy(home, key_id=kf["key_id"])
# A key file whose sealed key is another key but key_id/policy stay: forged with the password, the kernel's id differs
hk = homekey.Homekey(s)
other = bytearray(os.urandom(64))
forged = json.loads(json.dumps(kf))
forged["protectors"] = [hk.seal(forged, "password", bytearray(PW.encode()), other), kf["protectors"][1]]
with hk.keyfile_locked():
    hk.write_keyfile(forged)
res = pam(s, "open", "ana", (PW,))
check("open-key-id-mismatch", res["code"] == "KEY_MISMATCH" and s.kernel.state()["loaded"] == {}, (res,
      s.kernel.state()["loaded"]))
check("open-key-id-mismatch-logged", any("identifier" in m for m in s.logs))
with hk.keyfile_locked():
    hk.write_keyfile(kf)
check("open-after-restore", pam(s, "open", "ana", (PW,))["ok"])

# --- AAD binding, floors, versions (each a key file changed by hand) ---------------------------------------------


def tamper(change):
    d = json.loads(json.dumps(keyfile(s, "ana")))
    change(d)
    path = ANA_PATH
    with open(path, "wb") as f:
        f.write(mu.dump_keyfile(d))
    s.kernel.remove_key(bytes.fromhex(d["key_id"]))
    res = pam(s, "open", "ana", (PW,))
    return res


ANA_PATH = kpath(s, "ana")
good = open(ANA_PATH, "rb").read()


def restore():
    with open(ANA_PATH, "wb") as f:
        f.write(good)


res = tamper(lambda d: d["protectors"][0]["kdf"].update(t=mu.KDF_T + 1))
check("aad-changed-t-fails", res["code"] == "BAD_SECRET", res)
restore()
res = tamper(lambda d: d["protectors"][0]["kdf"].update(m=mu.FLOORS["m"]))
check("aad-lowered-m-fails", res["code"] == "BAD_SECRET", res)
restore()
res = tamper(lambda d: d["protectors"][0]["kdf"].update(m=1024))
check("floor-m-fails-closed", res["code"] == "PARAMS_TOO_WEAK", res)
restore()
res = tamper(lambda d: d["protectors"][0]["kdf"].update(t=1))
check("floor-t-fails-closed", res["code"] == "PARAMS_TOO_WEAK", res)
restore()
res = tamper(lambda d: d.update(v=2))
check("unknown-v-fails-closed", res["code"] == "UNKNOWN_VERSION", res)
restore()
res = tamper(lambda d: d["protectors"][0]["kdf"].update(alg="scrypt"))
check("unknown-alg-fails-closed", res["code"] == "UNKNOWN_VERSION", res)
restore()
res = tamper(lambda d: d.update(extra=1))
check("unknown-field-fails-closed", res["code"] == "BAD_KEYFILE", res)
restore()
d = json.loads(json.dumps(keyfile(s, "ana")))
d["protectors"] = [d["protectors"][0], dict(d["protectors"][0], kind="recovery")]
check("aad-kind-moved-fails", homekey.Homekey(s).unwrap(d, "recovery", bytearray(PW.encode()))[0] is None and
      homekey.Homekey(s).unwrap(d, "password", bytearray(PW.encode()))[0] is not None)
res = tamper(lambda d: d.update(must_change=True))
check("must-change-not-in-aad-is-flag", res["ok"] and res["must_change"] is True, res)
restore()
# A protector moved to another person's file: bo's home
s.add_person("cy", 1003)
call(s, "create", ("cy",), (PW,))
cy = keyfile(s, "cy")
res = tamper(lambda d: d["protectors"].__setitem__(0, cy["protectors"][0]))
check("aad-protector-from-other-file-fails", res["code"] == "BAD_SECRET", res)
restore()
cyp = kpath(s, "cy")
d = json.loads(open(cyp).read())
d["protectors"][0] = keyfile(s, "ana")["protectors"][0]
open(cyp, "wb").write(mu.dump_keyfile(d))
check("aad-moved-to-other-person-fails", pam(s, "open", "cy", (PW,))["code"] == "BAD_SECRET")
d = json.loads(open(cyp).read())
d["uid"] = 1001
open(cyp, "wb").write(mu.dump_keyfile(d))
check("two-keyfiles-one-uid-refused", pam(s, "open", "ana", (PW,))["code"] == "BAD_KEYFILE")
os.unlink(cyp)
check("open-good-again", pam(s, "open", "ana", (PW,))["ok"])

# --- atomic write under flock -----------------------------------------------------------------------------------

hk = homekey.Homekey(s)
kf = keyfile(s, "ana")
s5 = machine(crash_at="keyfile-before-rename")
s5.add_person("dee", 1004)
try:
    call(s5, "create", ("bo",), (PW,))
    check("atomic-crash-raised", False)
except homekey.Crash:
    pass
check("atomic-crash-before-rename-leaves-no-keyfile",
      not [n for n in os.listdir(s5.path(mu.HOMEKEYS)) if n.endswith(".json")], os.listdir(s5.path(mu.HOMEKEYS)))
src = open(os.path.join(LIB, "osyr", "homekey.py")).read()
check("atomic-fsync-rename", "os.fsync(fd)" in src and "os.replace(tmp, final)" in src and "os.fsync(dfd)" in src)
# The lock is held while writing: a child that takes it waits
probe = f"""
import fcntl, os, sys, time
fd = os.open({s.path(mu.KEYFILE_LOCK)!r}, os.O_RDWR)
t = time.time(); fcntl.flock(fd, fcntl.LOCK_EX); print(round(time.time() - t, 2))
"""
with hk.keyfile_locked():
    child = subprocess.Popen([sys.executable, "-c", probe], stdout=subprocess.PIPE, text=True)
    time.sleep(0.6)
waited = float(child.communicate()[0] or 0)
check("flock-held-while-writing", waited >= 0.4, waited)
check("lock-file-0600", os.stat(s.path(mu.KEYFILE_LOCK)).st_mode & 0o777 == 0o600)
try:
    with hk.keyfile_locked():
        bad_kf = dict(kf, v=9)
        hk.write_keyfile(bad_kf)
    check("write-refuses-invalid", False)
except ValueError:
    check("write-refuses-invalid", True)

# --- rate limit -------------------------------------------------------------------------------------------------

s6 = machine()
call(s6, "create", ("bo",), (PW,))
s6.clock = 1_000_000.0
# the login (open) is never slowed: PAM checked the password first, and anybody typing wrong phrases in "forgot your
# password?" at the login screen must not keep the person's home locked
for _ in range(mu.TRIES_FREE + 3):
    pam(s6, "open", "bo", ("wrong password number",))
for _ in range(mu.TRIES_FREE + 3):
    call(s6, "recover", (), ("bo", "AAAA-AAAA", PW3))
check("tries-recover-limited", call(s6, "recover", (), ("bo", s6.fd3[0], PW3))["code"] == "RATE_LIMITED")
check("tries-open-never-limited", pam(s6, "open", "bo", (PW,))["ok"])
check("tries-file-0600", os.stat(os.path.join(s6.path(mu.TRIES), "1002.recover")).st_mode & 0o777 == 0o600)
check("tries-dir-0700", os.stat(s6.path(mu.TRIES)).st_mode & 0o777 == 0o700)
check("tries-separate-per-command", homekey.Homekey(s6)._tries_read(1002, "passwd") == []
      and not os.path.exists(os.path.join(s6.path(mu.TRIES), "1002.passwd")))
s6.clock += mu.TRIES_SLOW_EVERY
check("tries-one-a-minute", call(s6, "recover", (), ("bo", "AAAA-AAAA", PW3))["code"] == "BAD_SECRET")
check("tries-limited-again", call(s6, "recover", (), ("bo", s6.fd3[0], PW3))["code"] == "RATE_LIMITED")
s6.clock += 1
for _ in range(mu.TRIES_FREE):
    sudo(s6, "passwd", 1002, ("not the old one!!", PW2))
check("tries-passwd-counts", sudo(s6, "passwd", 1002, (PW, PW2))["code"] == "RATE_LIMITED")
s6.clock += mu.TRIES_WINDOW + 1
check("tries-window-passes", sudo(s6, "passwd", 1002, (PW, PW2))["ok"])
check("tries-cleared", homekey.Homekey(s6)._tries_read(1002, "passwd") == [])

# --- passwd: order and crashes ----------------------------------------------------------------------------------


def passwd_machine(crash_at=None):
    m = machine(crash_at=crash_at)
    m.crash_at = None
    call(m, "create", ("bo",), (PW,))
    m.crash_at = crash_at
    return m


m = passwd_machine()
res = sudo(m, "passwd", 1002, (PW, PW2))
kfb = keyfile(m, "bo")
check("passwd-ok", res["ok"] and [p["kind"] for p in kfb["protectors"]] == ["recovery", "password"], (res, kfb))
check("passwd-chpasswd", m.shadow_field("bo") == m.marker("bo", PW2))
check("passwd-old-gone", homekey.Homekey(m).unwrap(kfb, "password", bytearray(PW.encode()))[0] is None)
check("passwd-new-opens", pam(m, "open", "bo", (PW2,))["ok"])
check("passwd-weak-refused", sudo(m, "passwd", 1002, (PW2, WEAK))["code"] == "WEAK_PASSWORD")
check("passwd-weak-changes-nothing", keyfile(m, "bo") == kfb and m.shadow_field("bo") == m.marker("bo", PW2))
check("passwd-wrong-old", sudo(m, "passwd", 1002, (PW, PW3))["code"] == "BAD_SECRET")
check("passwd-needs-sudo-uid", call(m, "passwd", (), (PW2, PW3))["code"] == "USAGE")
check("passwd-no-user-argument", call(m, "passwd", ("bo",), (PW2, PW3), {"SUDO_UID": "1002"})["code"] == "USAGE")
check("passwd-not-person", sudo(m, "passwd", 0, (PW2, PW3))["code"] == "NOT_A_PERSON")
check("passwd-recovery-kept", any(p["kind"] == "recovery" for p in keyfile(m, "bo")["protectors"]))

for step in ("after-add", "after-chpasswd"):
    m = passwd_machine(step)
    try:
        sudo(m, "passwd", 1002, (PW, PW2))
        check(f"passwd-crash-{step}-raised", False)
    except homekey.Crash:
        pass
    m.crash_at = None
    in_shadow = PW if step == "after-add" else PW2
    check(f"passwd-crash-{step}-shadow", m.shadow_field("bo") == m.marker("bo", in_shadow))
    kfb = keyfile(m, "bo")
    check(f"passwd-crash-{step}-both-protectors", kfb and [p["kind"] for p in kfb["protectors"]].count("password")
          == 2, kfb)
    # The password in shadow (the one PAM accepts) opens the home; the login drops the stale protector
    res = pam(m, "open", "bo", (in_shadow,))
    check(f"passwd-crash-{step}-login-opens", res["ok"], res)
    kfb = keyfile(m, "bo")
    check(f"passwd-crash-{step}-healed", [p["kind"] for p in kfb["protectors"]].count("password") == 1 and
          homekey.Homekey(m).unwrap(kfb, "password", bytearray(in_shadow.encode()))[0] is not None, kfb)
# --- the first change of an administrator's password (must_change): not the same one, and a new phrase ---------


def first_machine(crash_at=None):
    """bo made by an administrator (create --must-change): his phrase is the one the administrator saw (m.fd3[0])."""
    m = machine()
    call(m, "create", ("bo", "--must-change"), (PW,))
    m.crash_at = crash_at
    return m


def opens(m, kind, secret):
    sec = mu.secret_of(secret) if kind == "recovery" else bytearray(secret.encode())
    return homekey.Homekey(m).unwrap(keyfile(m, "bo"), kind, sec)[0] is not None


m = first_machine()
admin_phrase = m.fd3[0]
before = keyfile(m, "bo")
res = sudo(m, "passwd", 1002, (PW, PW))
check("first-same-refused", res["code"] == "SAME_PASSWORD" and not res["ok"], res)
check("first-same-changes-nothing", keyfile(m, "bo") == before and m.shadow_field("bo") == m.marker("bo", PW)
      and len(m.fd3) == 1)
check("first-same-not-a-failed-try", homekey.Homekey(m)._tries_read(1002, "passwd") == [])
# the helper writes the phrase on fd 3 (or in the answer, run() decides): with neither, it refuses before changing
# anything
m.fd3_closed = True
hk = homekey.Homekey(m)
res = hk.cmd_passwd(hk.account(name="bo"), bytearray(PW.encode()), bytearray(PW2.encode()))
check("first-needs-fd3", res["code"] == "USAGE" and keyfile(m, "bo") == before
      and m.shadow_field("bo") == m.marker("bo", PW), res)
m.fd3_closed = False
res = sudo(m, "passwd", 1002, (PW, PW2))
kfb = keyfile(m, "bo")
check("first-ok-flag-cleared", res["ok"] and kfb["must_change"] is False
      and sorted(p["kind"] for p in kfb["protectors"]) == ["password", "recovery"], (res, kfb))
check("first-new-phrase-on-fd3", len(m.fd3) == 2 and m.fd3[1] != admin_phrase, m.fd3)
check("first-admin-phrase-stops", not opens(m, "recovery", admin_phrase))
check("first-new-phrase-opens", opens(m, "recovery", m.fd3[1]))
check("first-admin-password-stops", not opens(m, "password", PW) and opens(m, "password", PW2))
check("first-phrase-not-in-answer", "phrase" not in res and admin_phrase not in json.dumps(res))
check("first-phrase-never-logged", not any(m.fd3[1] in line or admin_phrase in line for line in m.logs), m.logs[-3:])
# the old phrase no longer recovers anything; the new one does
check("first-admin-phrase-recover-refused", call(m, "recover", (), ("bo", admin_phrase, PW3))["code"] == "BAD_SECRET")
check("first-new-phrase-recovers", call(m, "recover", (), ("bo", m.fd3[1], PW3))["ok"])
# the next change is an ordinary one: the same password again is the person's own business (as before), no new phrase
n_fd3 = len(m.fd3)
res = sudo(m, "passwd", 1002, (PW3, PW3))
check("voluntary-same-allowed-as-before", res["ok"] and len(m.fd3) == n_fd3, res)
res = sudo(m, "passwd", 1002, (PW3, PW2))
check("voluntary-keeps-phrase", res["ok"] and len(m.fd3) == n_fd3 and opens(m, "recovery", m.fd3[1]), res)
# the installer's first person (no --must-change): passwd never touches the phrase
m = passwd_machine()
res = sudo(m, "passwd", 1002, (PW, PW2))
check("own-first-person-phrase-unchanged", res["ok"] and len(m.fd3) == 1 and opens(m, "recovery", m.fd3[0]), res)
# through sudo (fd 3 closed by sudo): the phrase in the JSON answer (call_helper takes it out of the result)
m = first_machine()
m.fd3_closed = True
res = call(m, "passwd", (), (PW, PW2), {"SUDO_UID": "1002"})
check("first-through-sudo-phrase-in-answer", res["ok"] and re.fullmatch(r"([0-9A-Z]{4}-){13}[0-9A-Z]{4}",
      res.get("phrase") or "") and opens(m, "recovery", res["phrase"]) and len(m.fd3) == 1, res)
# a reset person too (reset sets must_change)
m = passwd_machine()
call(m, "reset", ("bo",), (PW2,))
res = sudo(m, "passwd", 1002, (PW2, PW2))
check("reset-first-same-refused", res["code"] == "SAME_PASSWORD" and keyfile(m, "bo")["must_change"] is True, res)
res = sudo(m, "passwd", 1002, (PW2, PW3))
check("reset-first-new-phrase", res["ok"] and len(m.fd3) == 3 and not opens(m, "recovery", m.fd3[1])
      and opens(m, "recovery", m.fd3[2]), (res, m.fd3))
# crashes: before the last write the administrator's password or the new one opens (as for any change), the flag is
# still set and the administrator's phrase still opens (the next login asks again); never a home nobody can open
for step in ("after-add", "after-chpasswd"):
    m = first_machine(step)
    admin_phrase = m.fd3[0]
    try:
        sudo(m, "passwd", 1002, (PW, PW2))
        check(f"first-crash-{step}-raised", False)
    except homekey.Crash:
        pass
    m.crash_at = None
    in_shadow = PW if step == "after-add" else PW2
    kfb = keyfile(m, "bo")
    check(f"first-crash-{step}-flag-kept", kfb["must_change"] is True and len(m.fd3) == 1, kfb)
    check(f"first-crash-{step}-opens", opens(m, "password", in_shadow) and opens(m, "recovery", admin_phrase))
    res = pam(m, "open", "bo", (in_shadow,))
    check(f"first-crash-{step}-login-asks-again", res["ok"] and res["must_change"] is True, res)
    pam(m, "close", "bo")
    other = PW3 if in_shadow == PW2 else PW2
    res = sudo(m, "passwd", 1002, (in_shadow, other))
    check(f"first-crash-{step}-completes", res["ok"] and len(m.fd3) == 2 and not opens(m, "recovery", admin_phrase)
          and opens(m, "recovery", m.fd3[1]) and keyfile(m, "bo")["must_change"] is False, res)
# a crash during the last write itself (before its rename): the file is the one before, whole
m = first_machine()
admin_phrase = m.fd3[0]
seen_steps = []
real_step = m.step


def crash_last(name, m=m):
    seen_steps.append(name)
    if name == "keyfile-before-rename" and "after-chpasswd" in seen_steps:
        raise homekey.Crash(name)
    return real_step(name)


m.step = crash_last
try:
    sudo(m, "passwd", 1002, (PW, PW2))
except homekey.Crash:
    pass
m.step = real_step
kfb = keyfile(m, "bo")
check("first-crash-last-write-old-file", kfb["must_change"] is True and opens(m, "recovery", admin_phrase)
      and opens(m, "password", PW2) and len(m.fd3) == 1, kfb)
# the "forgot password" console with the administrator's phrase: a new password, but must_change stays (the first-login
# change, with a new phrase, still comes)
m = first_machine()
admin_phrase = m.fd3[0]
res = call(m, "recover", (), ("bo", admin_phrase, PW2))
check("recover-keeps-must-change", res["ok"] and keyfile(m, "bo")["must_change"] is True
      and opens(m, "recovery", admin_phrase), res)
res = sudo(m, "passwd", 1002, (PW2, PW3))
check("recover-then-first-change-renews", res["ok"] and not opens(m, "recovery", admin_phrase)
      and keyfile(m, "bo")["must_change"] is False, res)
# an ordinary person's recover leaves must_change false
m = passwd_machine()
res = call(m, "recover", (), ("bo", m.fd3[0], PW2))
check("recover-own-flag-stays-false", res["ok"] and keyfile(m, "bo")["must_change"] is False, res)

m = passwd_machine()
m.chpasswd_fails = True
res = sudo(m, "passwd", 1002, (PW, PW2))
check("passwd-chpasswd-fails-undone", res["code"] == "IO" and
      [p["kind"] for p in keyfile(m, "bo")["protectors"]] == ["password", "recovery"] and
      pam(m, "open", "bo", (PW,))["ok"], res)
src_order = src.index("kf[\"protectors\"].append(fresh)") < src.index("self.chpasswd(acc.name, new)") < \
    src.index("x is fresh]")
check("passwd-order-in-code", src_order)

# Plain home (the USB stick): old checked against shadow, then chpasswd
m = machine()
os.makedirs(m.path("/home/bo"))
try:
    from osyr import factorypw
    fn = factorypw._crypt()
except Exception:
    fn = None
if fn:
    h = fn(PW.encode(), b"$6$saltsalt$").decode()
    m.set_shadow("bo", h)
    check("passwd-plain-wrong", sudo(m, "passwd", 1002, (PW2, PW3))["code"] == "BAD_SECRET")
    check("passwd-plain-ok", sudo(m, "passwd", 1002, (PW, PW3))["ok"] and m.shadow_field("bo") ==
          m.marker("bo", PW3))
else:
    print("(no libcrypt here: plain-home passwd cases skipped)")

# --- recover, recovery, reset -----------------------------------------------------------------------------------

m = passwd_machine()
phrase = m.fd3[0]
res = call(m, "recover", (), ("bo", phrase.lower().replace("-", " "), PW3))
check("recover-ok", res["ok"] and m.shadow_field("bo") == m.marker("bo", PW3), res)
check("recover-new-password-opens", pam(m, "open", "bo", (PW3,))["ok"])
check("recover-old-password-gone", homekey.Homekey(m).unwrap(keyfile(m, "bo"), "password",
                                                             bytearray(PW.encode()))[0] is None)
check("recover-phrase-still-works", call(m, "recover", (), ("bo", phrase, PW2))["ok"])
check("recover-wrong-phrase", call(m, "recover", (), ("bo", mu.phrase_of(mu.new_phrase_secret()), PW))["code"]
      == "BAD_SECRET")
check("recover-not-a-phrase", call(m, "recover", (), ("bo", "hello", PW))["code"] == "BAD_SECRET")
check("recover-weak", call(m, "recover", (), ("bo", phrase, WEAK))["code"] == "WEAK_PASSWORD")
check("recover-unknown-user", call(m, "recover", (), ("nobody", phrase, PW))["code"] == "NOT_A_PERSON")
check("recover-bad-user-text", call(m, "recover", (), ("../ana", phrase, PW))["code"] == "NOT_A_PERSON")
check("recover-other-persons-phrase", call(m, "recover", (), ("ana", phrase, PW))["code"] in
      ("NO_KEYFILE", "BAD_SECRET"))
m.set_shadow("bo", "!" + m.shadow_field("bo"))
check("recover-locked-account", call(m, "recover", (), ("bo", phrase, PW))["code"] == "ACCOUNT_LOCKED")
m.set_shadow("bo", m.shadow_field("bo")[1:])

res = sudo(m, "recovery", 1002, (PW2,))
check("recovery-ok", res["ok"] and len(m.fd3) == 2 and m.fd3[1] != phrase, (res, m.fd3))
check("recovery-one-protector", [p["kind"] for p in keyfile(m, "bo")["protectors"]].count("recovery") == 1)
check("recovery-old-phrase-stops", call(m, "recover", (), ("bo", phrase, PW))["code"] == "BAD_SECRET")
check("recovery-new-phrase-works", call(m, "recover", (), ("bo", m.fd3[1], PW))["ok"])
check("recovery-wrong-password", sudo(m, "recovery", 1002, (PW3,))["code"] == "BAD_SECRET")
m.fd3_closed = True   # (sudo closes every descriptor above 2: the phrase comes in the answer)
res = sudo(m, "recovery", 1002, (PW,))
check("recovery-sudo-phrase-in-answer", res["ok"] and mu.secret_of(res.get("phrase", "x")) is not None and
      len(m.fd3) == 2, res)
check("recovery-answer-phrase-works", call(m, "recover", (), ("bo", res.get("phrase", ""), PW))["ok"])
check("recovery-answer-phrase-not-logged", res.get("phrase", "?") not in json.dumps(m.logs))
check("create-no-fd3-no-answer-phrase", call(m, "create", ("ana",), (PW,))["code"] == "USAGE")
m.fd3_closed = False
check("recovery-no-argument", call(m, "recovery", ("bo",), (PW,), {"SUDO_UID": "1002"})["code"] == "USAGE")

m = passwd_machine()
kf_old = keyfile(m, "bo")
m.session("c1", 1002)
check("reset-refused-while-logged-in", call(m, "reset", ("bo",), (PW2,))["code"] == "BUSY")
m.end_session("c1")
pam(m, "open", "bo", (PW,))      # a key left loaded: reset locks it first
open(os.path.join(m.path("/home/bo"), "note"), "w").write("old")
m.clock = time.mktime((2026, 12, 14, 10, 0, 0, 0, 0, -1))
res = call(m, "reset", ("bo",), (PW2,))
check("reset-ok", res["ok"] and res["moved_to"] == mu.REMOVED + "/bo-20261214-100000", res)
moved = m.path(res.get("moved_to", "/x"))
check("reset-home-moved", os.path.isfile(os.path.join(moved, "note")))
check("reset-keyfile-beside", json.load(open(moved + ".json"))["home_id"] == kf_old["home_id"])
check("reset-removed-0700", os.stat(m.path(mu.REMOVED)).st_mode & 0o777 == 0o700)
kf_new = keyfile(m, "bo")
check("reset-new-home", kf_new and kf_new["home_id"] != kf_old["home_id"] and kf_new["must_change"] is True and
      os.listdir(m.path("/home/bo")) == [".bashrc", ".config"] or sorted(os.listdir(m.path("/home/bo"))) ==
      [".bashrc", ".config"], kf_new)
check("reset-old-key-unloaded", m.kernel.key_status(bytes.fromhex(kf_old["key_id"])) == "absent")
check("reset-new-phrase-fd3", len(m.fd3) == 2)
res = pam(m, "open", "bo", (PW2,))
check("reset-login-must-change", res["ok"] and res["must_change"] is True, res)
check("reset-old-phrase-opens-old-keyfile", homekey.Homekey(m).unwrap(json.load(open(moved + ".json")), "recovery",
                                                                      mu.secret_of(m.fd3[0]))[0] is not None)
sudo(m, "passwd", 1002, (PW2, PW3))
check("passwd-clears-must-change", keyfile(m, "bo")["must_change"] is False)
check("reset-weak", call(m, "reset", ("bo",), (WEAK,))["code"] == "WEAK_PASSWORD")
# a reset that fails half way puts the old home and key file back (a retry must never find no key file and make a
# plain home)
m = passwd_machine()
kf_old = keyfile(m, "bo")
open(os.path.join(m.path("/home/bo"), "note"), "w").write("old")
m.crash_at = "after-keyfile"
try:
    call(m, "reset", ("bo",), (PW2,))
    check("reset-crash-raised", False)
except homekey.Crash:
    pass
m.crash_at = None
back = keyfile(m, "bo")
check("reset-failure-puts-back", back and back["home_id"] == kf_old["home_id"]
      and open(os.path.join(m.path("/home/bo"), "note")).read() == "old"
      and not [n for n in os.listdir(m.path(mu.REMOVED)) if n.startswith("bo")], os.listdir(m.path(mu.REMOVED)))
# ...also after its chpasswd: the old password goes back with the old key file (it opens only with that one), by
# chpasswd -e with the hash on stdin, and only then is the other slot told
m2 = passwd_machine()
seen = []
m2.accounts_carry = lambda: seen.append(("carry", m2.shadow_field("bo")))
before = m2.shadow_field("bo")
_old_pol = m2.kernel.get_policy(m2.path("/home/bo"))
m2.crash_at = "after-home-chpasswd"
try:
    call(m2, "reset", ("bo",), (PW2,))
    raised = False
except homekey.Crash:
    raised = True
m2.crash_at = None
back = keyfile(m2, "bo")
restore = [r for r in m2.runs if r["argv"] == [m2.CHPASSWD, "-e"]]
check("reset-failure-after-chpasswd-old-password-back", raised and back and m2.shadow_field("bo") == before
      and before == m2.marker("bo", PW) and len(restore) == 1 and restore[0]["stdin_bytes"] > 0
      and seen == [("carry", before)] and any("old password put back" in x for x in m2.logs),
      (m2.shadow_field("bo"), before, restore, seen, m2.logs[-3:]))
# (the fake keeps policies by path, a rename does not take one along: the old home's is set back as the inode has it)
m2.kernel.force_policy(m2.path("/home/bo"), **_old_pol)
check("reset-failure-old-password-opens", pam(m2, "open", "bo", (PW,))["ok"], m2.logs[-2:])
res = call(m, "reset", ("bo",), (PW2,))
check("reset-retry-after-failure-encrypted", res["ok"] and keyfile(m, "bo")["home_id"] != kf_old["home_id"]
      and m.kernel.get_policy(m.path("/home/bo")) is not None, res)
# the phrase is given only once its key file is written (recovery and a new home)
m = passwd_machine()
order = []
real_w, real_e = homekey.Homekey.write_keyfile, homekey.Homekey.emit_phrase
homekey.Homekey.write_keyfile = lambda self, kf: order.append("keyfile") or real_w(self, kf)
homekey.Homekey.emit_phrase = lambda self, t: order.append("phrase") or real_e(self, t)
try:
    r1 = sudo(m, "recovery", 1002, (PW,))
    first = list(order)
    order.clear()
    r2 = call(machine(), "create", ("bo",), (PW,))
finally:
    homekey.Homekey.write_keyfile, homekey.Homekey.emit_phrase = real_w, real_e
check("phrase-after-keyfile", r1["ok"] and r2["ok"] and first == ["keyfile", "phrase"]
      and order[:2] == ["keyfile", "phrase"], (r1, r2, first, order))
# a tidy-up that fails after the home opened does not turn the login into a locked one
m = passwd_machine()
real_h = homekey.Homekey.heal
homekey.Homekey.heal = lambda self, acc, opened: (_ for _ in ()).throw(OSError(28, "No space left"))
try:
    res = pam(m, "open", "bo", (PW,))
finally:
    homekey.Homekey.heal = real_h
check("open-heal-failure-still-open", res["ok"] and loaded(m, "bo"), res)
# stdin: every line is zeroed when the input is refused, and the extra ones too
zeroed = []
real_z = homekey.ossl.zero
homekey.ossl.zero = lambda b: zeroed.append(bytes(b)) or real_z(b)
try:
    r, w = os.pipe()
    os.write(w, b"one\ntwo\r\n")
    os.close(w)
    got = homekey.read_lines(r, 2)
    os.close(r)
    r, w = os.pipe()
    os.write(w, b"a\nb\nc\n")
    os.close(w)
    got2 = homekey.read_lines(r, 2)
    os.close(r)
finally:
    homekey.ossl.zero = real_z
check("read-lines-zeroes-all", got is None and b"one" in zeroed and b"two\r" in zeroed and got2 == [b"a", b"b"]
      and b"c" in zeroed, zeroed)
check("reset-not-person", call(m, "reset", ("root",), (PW,))["code"] == "NOT_A_PERSON")

# every password change marks the other system slot stale (its accounts are older now): passwd, recover, reset
STALE_LOG = "accounts changed: other slot marked stale"
m = passwd_machine()
n0 = m.logs.count(STALE_LOG)
sudo(m, "passwd", 1002, (PW, PW2))
n1 = m.logs.count(STALE_LOG)
sudo(m, "passwd", 1002, ("not the old one!!", PW3))
n2 = m.logs.count(STALE_LOG)
check("passwd-marks-other-slot", n1 == n0 + 1 and n2 == n1, (n0, n1, n2))
call(m, "recover", (), ("bo", m.fd3[0], PW3))
check("recover-marks-other-slot", m.logs.count(STALE_LOG) == n2 + 1, m.logs[-3:])
call(m, "reset", ("bo",), (PW,))
check("reset-marks-other-slot", m.logs.count(STALE_LOG) == n2 + 2, m.logs[-3:])
# ... once the key-file lock is let go: the other slot's mark waits up to image.SLOT_WAIT and mounts a partition, and
# no other key-file writer (a login healing its file, another change) may wait behind that
import fcntl  # noqa: E402
m = passwd_machine()
lock_seen = []


def _lock_free(m=m):
    fd = os.open(m.path(mu.KEYFILE_LOCK), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        lock_seen.append("free")
    except BlockingIOError:
        lock_seen.append("held")
    finally:
        os.close(fd)


m.accounts_carry = _lock_free
sudo(m, "passwd", 1002, (PW, PW2))
call(m, "recover", (), ("bo", m.fd3[0], PW3))
call(m, "reset", ("bo",), (PW,))
check("stale-other-after-keyfile-lock", lock_seen == ["free"] * 3, lock_seen)
# ... and also when the command fails after the account's password changed (the account is newer all the same)
m = passwd_machine(crash_at="after-chpasswd")
lock_seen.clear()
m.accounts_carry = _lock_free
try:
    sudo(m, "passwd", 1002, (PW, PW2))
except homekey.Crash:
    pass
check("stale-other-after-failure", lock_seen == ["free"] and m.shadow_field("bo") == m.marker("bo", PW2), lock_seen)
# the note for the other slot is written BEFORE chpasswd (write-ahead): a power cut right after chpasswd leaves it
for what, run_it in (("passwd", lambda m: sudo(m, "passwd", 1002, (PW, PW2))),
                     ("recover", lambda m: call(m, "recover", (), ("bo", m.fd3[0], PW2))),
                     ("reset", lambda m: call(m, "reset", ("bo",), (PW2,)))):
    m = passwd_machine()
    seen = []
    m.accounts_note = lambda m=m, seen=seen: seen.append(("note", m.shadow_field("bo")))
    m.accounts_carry = lambda m=m, seen=seen: seen.append(("carry", m.shadow_field("bo")))
    before = m.shadow_field("bo")
    res = run_it(m)
    check(f"{what}-note-before-chpasswd", res.get("ok") and seen[:1] == [("note", before)]
          and seen[-1][0] == "carry" and seen[-1][1] != before and [k for k, _ in seen] == ["note", "carry"],
          (res, seen))
# a wrong old password: nothing changes, nothing written down, nothing carried
m = passwd_machine()
seen = []
m.accounts_note = lambda: seen.append("note")
m.accounts_carry = lambda: seen.append("carry")
sudo(m, "passwd", 1002, ("not the old one!!", PW2))
check("passwd-refused-no-note", seen == [], seen)
# Ctrl-C right after chpasswd: the carry still runs (a finally); killed instead (no carry at all), the note stays
m = passwd_machine()
seen = []
m.accounts_note = lambda: seen.append("note")
m.accounts_carry = lambda: seen.append("carry")
_real_step = m.step


def _interrupt(name, m=m):
    if name == "after-chpasswd":
        raise KeyboardInterrupt
    return _real_step(name)


m.step = _interrupt
try:
    sudo(m, "passwd", 1002, (PW, PW2))
    stopped = False
except KeyboardInterrupt:
    stopped = True
check("passwd-ctrl-c-still-carried", stopped and seen == ["note", "carry"] and m.shadow_field("bo") == m.marker("bo", PW2),
      seen)

# passwd while osyr update image writes the other slot: the real System.accounts_note and accounts_carry (people's)
# must not mount that slot; the change is written down and carried once the update lets go of it
from osyr import image as _image, people as _people, slots as _slots  # noqa: E402
m = passwd_machine()
os.makedirs(m.path("/etc/osyr"), exist_ok=True)
with open(m.path(_people.INSTALL_INFO), "w") as f:
    f.write("ENCRYPTED=yes\n")
_work = tempfile.mkdtemp(prefix="osyr-homekey-slot-")
_mounted = []


class _Mounts:
    def mount(self, dev, where, *opts):
        _mounted.append(dev)
        os.makedirs(os.path.join(_work, "other"), exist_ok=True)
        return os.path.join(_work, "other")

    def close(self):
        pass


_keep = (_image.LOCK, _image.SLOT_LOCK, _image.ACCOUNTS_PENDING, _image.state, _image.Mounts, _image.WORK, _slots.part,
         _people.log, _people.INSTALL_INFO, _image.SLOT_WAIT)
_image.LOCK, _image.SLOT_LOCK = os.path.join(_work, "u.lock"), os.path.join(_work, "s.lock")
_image.ACCOUNTS_PENDING, _image.SLOT_WAIT = os.path.join(_work, "run", "pending"), 0
_image.state, _image.Mounts, _image.WORK = (lambda: (1, "a", "b")), _Mounts, _work
_slots.part, _people.log = (lambda sig, n: f"/dev/fake{n}"), (lambda x: None)
m.accounts_note, m.accounts_carry = (lambda: homekey.System.accounts_note(m)), (lambda: homekey.System.accounts_carry(m))
try:
    with _image.slot_locked():
        res = sudo(m, "passwd", 1002, (PW, PW2))
        check("passwd-during-apply-no-mount", res["ok"] and not _mounted and os.path.exists(_image.ACCOUNTS_PENDING),
              (res, _mounted))
    _people.INSTALL_INFO = m.path(_people.INSTALL_INFO)   # (accounts_later reads the machine's own)
    _image.accounts_later()
    check("passwd-during-apply-marked-after", _mounted == ["/dev/fake3"] and os.path.exists(
        os.path.join(_work, "other", mu.STALE_ACCOUNTS.lstrip("/"))), _mounted)
    # killed between chpasswd and the carry (SIGKILL, a power cut: no finally runs): the note written ahead is on
    # /home, and the next carry (another change, update image, the next start) takes it to the other slot
    os.unlink(os.path.join(_work, "other", mu.STALE_ACCOUNTS.lstrip("/")))
    _mounted.clear()
    m = passwd_machine(crash_at="after-chpasswd")
    _people.INSTALL_INFO = _keep[8]
    os.makedirs(m.path("/etc/osyr"), exist_ok=True)
    with open(m.path(_people.INSTALL_INFO), "w") as f:
        f.write("ENCRYPTED=yes\n")
    m.accounts_note = lambda: homekey.System.accounts_note(m)
    m.accounts_carry = lambda: None       # (never reached)
    try:
        sudo(m, "passwd", 1002, (PW, PW2))
    except homekey.Crash:
        pass
    check("passwd-killed-note-stays", m.shadow_field("bo") == m.marker("bo", PW2) and not _mounted
          and open(_image.ACCOUNTS_PENDING).read() == "a -\n", (_mounted, os.listdir(os.path.dirname(_image.ACCOUNTS_PENDING))))
    _people.INSTALL_INFO = m.path(_people.INSTALL_INFO)   # (accounts_later reads the machine's own)
    _image.accounts_later()
    check("passwd-killed-carried-next", _mounted == ["/dev/fake3"] and not _image.pending_waiting()
          and os.path.exists(os.path.join(_work, "other", mu.STALE_ACCOUNTS.lstrip("/"))), _mounted)
    # the note cannot be written (/home read-only or full): the password changes all the same, and the other slot is
    # still marked, from memory (nothing on disk to carry)
    os.unlink(os.path.join(_work, "other", mu.STALE_ACCOUNTS.lstrip("/")))
    _mounted.clear()
    m = passwd_machine()
    _people.INSTALL_INFO = _keep[8]
    os.makedirs(m.path("/etc/osyr"), exist_ok=True)
    with open(m.path(_people.INSTALL_INFO), "w") as f:
        f.write("ENCRYPTED=yes\n")
    m.accounts_note, m.accounts_carry = (lambda: homekey.System.accounts_note(m)), (lambda: homekey.System.accounts_carry(m))
    _keep_add = _image.pending_add

    def _no_note(*a, **k):
        raise OSError(30, "Read-only file system")
    _image.pending_add = _no_note
    try:
        res = sudo(m, "passwd", 1002, (PW, PW2))
    finally:
        _image.pending_add = _keep_add
    check("passwd-note-not-written-carried-from-memory", res["ok"] and _mounted == ["/dev/fake3"]
          and not _image.pending_waiting()
          and os.path.exists(os.path.join(_work, "other", mu.STALE_ACCOUNTS.lstrip("/"))), (res, _mounted))
finally:
    (_image.LOCK, _image.SLOT_LOCK, _image.ACCOUNTS_PENDING, _image.state, _image.Mounts, _image.WORK, _slots.part,
     _people.log, _people.INSTALL_INFO, _image.SLOT_WAIT) = _keep

# --- close, lock, sweep, busy -----------------------------------------------------------------------------------

m = passwd_machine()
m.session("c1", 1002)
pam(m, "open", "bo", (PW,))
m.session("c2", 1002)
m.process(4242, 1002)
m.process(4243, 1001)
res = pam(m, "close", "bo")
check("close-other-session-keeps", res["ok"] and loaded(m, "bo") and not m.kills, res)
m.end_session("c2")
m.session("c1", 1002, state="closing")
res = pam(m, "close", "bo")
check("close-locks", res["ok"] and not loaded(m, "bo"), res)
check("close-kills-only-that-uid", m.kills == [4242], m.kills)
check("close-not-person", pam(m, "close", "root")["ok"])

m = passwd_machine()
call(m, "create", ("ana",), (PW,))
m.session("a1", 1001)
pam(m, "open", "ana", (PW,))
pam(m, "open", "bo", (PW,))
m.process(5000, 1002)
res = call(m, "sweep")
check("sweep-locks-no-session", res["ok"] and res["locked"] == ["bo"] and res["busy"] == [] and
      not loaded(m, "bo") and loaded(m, "ana"), res)
check("sweep-killed-first", m.kills == [5000])
res = call(m, "sweep")
check("sweep-idempotent", res["locked"] == [] and res["busy"] == [], res)
m.end_session("a1")
m.kernel.set_busy(keyfile(m, "ana")["key_id"], 1)
res = call(m, "sweep")
check("sweep-busy-retried", res["locked"] == ["ana"] and [s for s in m.sleeps if s >= 1] == [2], (res, m.sleeps))
pam(m, "open", "ana", (PW,))
m.kernel.set_busy(keyfile(m, "ana")["key_id"], 5)
res = call(m, "sweep")
check("sweep-busy-reported", res["busy"] == ["ana"] and any("busy" in x for x in m.logs), res)
st = call(m, "status")
row = [r for r in st["people"] if r["user"] == "ana"][0]
check("status-busy", row["busy"] is True and row["key_loaded"] is False, row)
m.kernel.set_busy(keyfile(m, "ana")["key_id"], 0)
check("sweep-retries-incomplete", call(m, "sweep")["locked"] == ["ana"])
m.kernel.set_busy(keyfile(m, "bo")["key_id"], 3)
pam(m, "open", "bo", (PW,))
check("lock-busy", call(m, "lock", ("bo",))["code"] == "BUSY")
m.kernel.set_busy(keyfile(m, "bo")["key_id"], 0)
check("lock-ok", call(m, "lock", ("bo",))["ok"] and not loaded(m, "bo"))
check("lock-not-person", call(m, "lock", ("root",))["code"] == "NOT_A_PERSON")
check("kill-never-system-uids", homekey.Homekey(m).kill_uid(0) == 0)
# the sweep never calls logind's terminate-user, and looks again right before each kill: a session begun meanwhile
m = passwd_machine()
pam(m, "open", "bo", (PW,))
m.process(5100, 1002)
before = len(m.runs)
real_live = homekey.Homekey.live_sessions
seen = []


def appears(self, uid):
    seen.append(uid)
    return ["c9"] if len(seen) > 1 else []     # none when the sweep lists, one by the time it would kill


homekey.Homekey.live_sessions = appears
try:
    res = call(m, "sweep")
finally:
    homekey.Homekey.live_sessions = real_live
check("sweep-rechecks-before-kill", res["locked"] == [] and loaded(m, "bo") and not m.kills and len(seen) >= 2,
      (res, m.kills, seen))
res = call(m, "sweep")
check("sweep-no-terminate-user", res["locked"] == ["bo"] and m.kills == [5100]
      and not any(r["argv"][:2] == [m.LOGINCTL, "terminate-user"] for r in m.runs[before:]), m.runs[before:])

# --- which logind sessions keep a home open -----------------------------------------------------------------------

def after(cmd, **sess):
    """bo's home open, a leftover process, and one session file besides the one being closed (leader: the login
    program, still "active" in its file as logind leaves it): does the home stay open?"""
    m = passwd_machine()
    m.session("c1", 1002, leader=m.ppid)
    pam(m, "open", "bo", (PW,))
    if cmd == "sweep":
        m.end_session("c1")
    m.process(5300, 1002)
    if sess:
        m.session("c2", 1002, **sess)
    res = pam(m, "close", "bo") if cmd == "close" else call(m, "sweep")
    open_ = loaded(m, "bo")
    check(f"{cmd}-all-or-nothing-{sess}", res["ok"] and bool(m.kills) != open_, (res, m.kills))
    return open_


for cmd in ("close", "sweep"):
    check(f"{cmd}-locks-with-no-other-session", not after(cmd))
    for cls in ("user", "user-early", "user-incomplete", "user-light", "user-early-light", "greeter", "lock-screen",
                "background", "background-light", "a-class-of-tomorrow", None):
        for state in ("opening", "online", "active"):
            check(f"{cmd}-kept-by-{cls}-{state}", after(cmd, cls=cls, state=state, leader=7100))
        check(f"{cmd}-not-kept-by-{cls}-closing", not after(cmd, cls=cls, state="closing", leader=7100))
    for cls in ("manager", "manager-early", "none"):
        for state in ("opening", "online", "active", "closing"):
            check(f"{cmd}-not-kept-by-{cls}-{state}", not after(cmd, cls=cls, state=state, leader=7100))
# only `close` leaves out the session its parent leads; for the sweep every session of the person counts
m = passwd_machine()
m.session("c1", 1002, leader=m.ppid)
pam(m, "open", "bo", (PW,))
check("sweep-counts-its-parents-session", call(m, "sweep")["locked"] == [] and loaded(m, "bo"))
# a login program run inside another session of the person does not lead that session: it stays open
m.ppid = 7200
res = pam(m, "close", "bo")
check("close-nested-login-keeps", res.get("detail") == "another session is open" and loaded(m, "bo") and not m.kills, res)
check("reset-refused-logged-in", call(m, "reset", ("bo",), (PW2,))["code"] in ("BUSY", "USAGE") and loaded(m, "bo"))
# logind's terminate-user would stop the scope this helper and the login program run in: `close` never asks for it
m.ppid = 7000
m.runs.clear()
res = pam(m, "close", "bo")
check("close-no-terminate-user", res["ok"] and not loaded(m, "bo")
      and not any(r["argv"][0] == m.LOGINCTL for r in m.runs), m.runs)
pam(m, "open", "bo", (PW,))
call(m, "lock", ("bo",))
check("lock-terminate-user", [m.LOGINCTL, "terminate-user", "1002"] in [r["argv"] for r in m.runs], m.runs)

# --- the time to end (SIGTERM, a bounded wait, SIGKILL) ---------------------------------------------------------------

m = passwd_machine()
pam(m, "open", "bo", (PW,))
m.process(5200, 1002)
m.process(5201, 1001)
m.obeys = {5200}
res = pam(m, "close", "bo")
check("grace-obeys-no-kill", res["ok"] and not loaded(m, "bo") and m.terms == [5200] and not m.kills and not m.sleeps,
      (res, m.terms, m.kills, m.sleeps))
pam(m, "open", "bo", (PW,))
m.process(5202, 1002)
m.terms.clear()
res = pam(m, "close", "bo")
check("grace-bounded", res["ok"] and not loaded(m, "bo") and m.terms == [5202] and m.kills == [5202]
      and abs(sum(m.sleeps) - 5) < 0.2 and any("killed" in x for x in m.logs), (res, m.terms, m.kills, sum(m.sleeps)))
# a zombie is not waited for, but gets every signal; one whose first thread ended while others run is running
pam(m, "open", "bo", (PW,))
m.process(5203, 1002, state="Z (zombie)")
for x in (m.sleeps, m.terms, m.kills):
    x.clear()
check("grace-zombie-not-waited", pam(m, "close", "bo")["ok"] and not m.sleeps and not loaded(m, "bo")
      and m.terms == [5203] and m.kills == [5203], (m.sleeps, m.terms, m.kills))
pam(m, "open", "bo", (PW,))
m.process(5210, 1002, state="Z (zombie)", threads=2)
for x in (m.sleeps, m.terms, m.kills):
    x.clear()
check("grace-dead-leader-live-thread", pam(m, "close", "bo")["ok"] and m.terms == [5210] and m.kills == [5210]
      and abs(sum(m.sleeps) - 5) < 0.2, (sum(m.sleeps), m.terms, m.kills))
# the same with a real process of this test: only its own pid is ever signalled
child = subprocess.Popen([sys.executable, "-I", "-c", "import ctypes, threading, time\n"
                          "threading.Thread(target=time.sleep, args=(60,)).start()\n"
                          "print('up', flush=True)\nctypes.CDLL(None).syscall(60, 0)"], stdout=subprocess.PIPE)
try:
    child.stdout.readline()
    for _ in range(200):
        with open(f"/proc/{child.pid}/status") as f:
            if "State:\tZ" in f.read():
                break
        time.sleep(0.01)
    with open(f"/proc/{child.pid}/status") as f:
        zed = "State:\tZ" in f.read()
    check("real-dead-leader-is-running", zed and not homekey.ended(f"/proc/{child.pid}"), zed)
    check("real-dead-leader-signalled", homekey.System().signal_pid(child.pid, os.getuid(), signal.SIGKILL))
    for _ in range(200):
        if homekey.ended(f"/proc/{child.pid}"):
            break
        time.sleep(0.01)
    check("real-zombie-has-ended", homekey.ended(f"/proc/{child.pid}"))
finally:
    child.kill()
    child.wait()
check("real-gone-has-ended", homekey.ended(f"/proc/{child.pid}"))
# the time is a limit by the clock, whatever a look costs, and one for the whole run (a sweep of two people)
m = passwd_machine()
call(m, "create", ("ana",), (PW,))
pam(m, "open", "ana", (PW,))
pam(m, "open", "bo", (PW,))
m.process(5400, 1001)
m.process(5401, 1002)
m.lag = 0.5
m.sleeps.clear()
res = call(m, "sweep")
check("grace-clock-bound-whole-sweep", sorted(res["locked"]) == ["ana", "bo"] and m.monotonic() <= 5.7
      and sorted(m.terms) == [5400, 5401] and sorted(m.kills) == [5400, 5401], (res, m.monotonic(), m.terms, m.kills))
# logind that does not answer never keeps the kill from coming
m = passwd_machine()
pam(m, "open", "bo", (PW,))
m.process(5410, 1002)
real_run = m.run
waits = []


def hangs(argv, data=None, timeout=60):
    if argv[0] == m.LOGINCTL:
        waits.append(timeout)
        raise subprocess.TimeoutExpired(argv, timeout)
    return real_run(argv, data, timeout)


m.run = hangs
res = call(m, "lock", ("bo",))
check("kill-despite-logind", res["ok"] and m.kills == [5410] and not loaded(m, "bo") and waits == [10], (res, waits))
with open(os.path.join(ROOT, "package/osyr-pam-home/src/pam_osyr_home.c")) as f:
    pam_ms = int(re.search(r"#define OSYR_TIMEOUT_MS (\d+)", f.read()).group(1))
with open(os.path.join(ROOT, "board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty")) as f:
    getty_s = int(re.search(r"SWEEP_WAIT=\$\{OSYR_SWEEP_TIMEOUT:-(\d+)\}", f.read()).group(1))
hk = homekey.Homekey
check("kill-within-callers-time", (hk.LOGINCTL_WAIT + hk.KILL_GRACE) * 2 < pam_ms / 1000 and hk.KILL_GRACE * 2 < getty_s)
# a session of the person that begins during the wait: close and sweep kill nothing and keep the key; lock goes on
for cmd in ("close", "sweep", "lock"):
    m = passwd_machine()
    pam(m, "open", "bo", (PW,))
    m.process(5300, 1002)
    real_sleep = m.sleep
    m.sleep = lambda s, m=m, r=real_sleep: (r(s), m.session("c8", 1002))
    res = pam(m, "close", "bo") if cmd == "close" else call(m, cmd, ("bo",) if cmd == "lock" else ())
    if cmd == "lock":
        check("grace-lock-goes-on", res["ok"] and not loaded(m, "bo") and m.kills == [5300], (res, m.kills))
    else:
        check(f"grace-session-began-{cmd}", res["ok"] and loaded(m, "bo") and not m.kills, (res, m.kills))

# --- status -----------------------------------------------------------------------------------------------------

m = passwd_machine()
os.makedirs(m.path("/home/ana"))
res = call(m, "status")
rows = {r["user"]: r for r in res["people"]}
check("status-all", res["ok"] and set(rows) == {"ana", "bo"}, res)
check("status-encrypted-row", rows["bo"]["encrypted"] and rows["bo"]["policy_ok"] and rows["bo"]["protectors"] ==
      ["password", "recovery"] and not rows["bo"]["key_loaded"], rows["bo"])
check("status-plain-row", rows["ana"]["encrypted"] is False and rows["ana"]["home_id"] is None, rows["ana"])
check("status-one", [r["user"] for r in call(m, "status", ("bo",))["people"]] == ["bo"])
check("status-not-person", call(m, "status", ("root",))["code"] == "NOT_A_PERSON")
res = sudo(m, "status", 1002)
check("status-sudo-only-self", res["ok"] and [r["user"] for r in res["people"]] == ["bo"], res)
check("status-sudo-no-names", "ana" not in json.dumps(res))
check("status-sudo-name-refused", sudo(m, "status", 1002, args=("bo",))["code"] == "USAGE")
check("status-sudo-other-refused", sudo(m, "status", 1002, args=("ana",))["code"] == "USAGE")
res = sudo(m, "status", 1001)
check("status-sudo-admin-all", res["ok"] and len(res["people"]) == 2, res)

# --- the command line, root, secrets ----------------------------------------------------------------------------

check("usage-unknown", homekey.parse(["nope"])[1]["code"] == "USAGE")
check("usage-dash-arg", homekey.parse(["lock", "--all"])[1]["code"] == "USAGE")
check("usage-bad-name", homekey.parse(["lock", "../x"])[1]["code"] == "USAGE")
check("usage-too-many", homekey.parse(["sweep", "x"])[1]["code"] == "USAGE")
check("usage-create-must-change", homekey.parse(["create", "ana", "--must-change"]) ==
      (("create", ["ana"], {"--must-change"}), None))
check("usage-create-flag-twice", homekey.parse(["create", "ana", "--must-change", "--must-change"])[1]["code"] == "USAGE")
check("usage-create-other-flag", homekey.parse(["create", "ana", "--force"])[1]["code"] == "USAGE")
check("usage-flag-of-another-command", homekey.parse(["lock", "ana", "--must-change"])[1]["code"] == "USAGE")
check("usage-create-flag-no-user", homekey.parse(["create", "--must-change"])[1]["code"] == "USAGE")
check("usage-missing-stdin", call(m, "passwd", (), (PW,), {"SUDO_UID": "1002"})["code"] == "USAGE")


class NotRoot(fscrypt_fake.FakeSystem):
    def euid(self):
        return 1000


nr = NotRoot(tempfile.mkdtemp(prefix="osyr-homekey-"))
check("root-only", call(nr, "sweep")["code"] == "USAGE")
p = subprocess.run([HELPER, "sweep"], capture_output=True, text=True)
out = json.loads(p.stdout.strip().splitlines()[-1]) if p.stdout.strip() else {}
check("script-root-only", p.returncode == mu.EXIT_USAGE and out.get("code") == "USAGE", (p.returncode, p.stdout,
                                                                                          p.stderr[-300:]))
check("script-shebang", open(HELPER).readline().strip() == "#!/usr/bin/python3 -I" and os.access(HELPER, os.X_OK))

# Secrets never in argv, the environment of programs, or the logs
everything = json.dumps([m.runs, m.logs, s.runs, s.logs])
check("no-secret-in-argv-env-logs", all(x not in everything for x in (PW, PW2, PW3, phrase_ana)))
check("programs-clean-env", all(set(r["env"]) == {"PATH", "LC_ALL"} for r in m.runs + s.runs))
check("chpasswd-on-stdin", all(r["stdin_bytes"] > 0 for r in m.runs if r["argv"][0] == m.CHPASSWD) and
      all(len(r["argv"]) == 1 for r in m.runs if r["argv"][0] == m.CHPASSWD))
check("no-subprocess-secret-args", not re.search(r"run\(\[[^\]]*(password|new|old|secret|phrase)", src))

# Through a real process: hardening, fd 3, stdout one JSON line
root = tempfile.mkdtemp(prefix="osyr-homekey-")
fs = fscrypt_fake.FakeSystem(root)
fs.add_person("eve", 1005)
FAKE = os.path.join(HERE, "doubles", "fscrypt_fake.py")
r3, w3 = os.pipe()


def child():
    os.dup2(w3, 3)


p = subprocess.Popen([sys.executable, FAKE, "run", root, "create", "eve"], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=(w3, 3), preexec_fn=child,
                     env={"PATH": "/usr/bin:/bin"})
os.close(w3)
out, err = p.communicate((PW + "\n").encode(), timeout=60)
ph = os.read(r3, 4096).decode().strip()
os.close(r3)
res = json.loads(out.decode().strip().splitlines()[-1]) if out.strip() else {}
check("process-create", p.returncode == 0 and res.get("ok"), (p.returncode, out, err[-400:]))
check("process-phrase-fd3", bool(re.fullmatch(r"([0-9A-Z]{4}-){13}[0-9A-Z]{4}", ph)), ph)
check("process-phrase-not-stdout", ph not in out.decode())
probe = f"""
import sys, resource
sys.path.insert(0, {LIB!r})
from osyr import homekey
homekey.harden()
lim = open("/proc/self/limits").read()
core = [l for l in lim.splitlines() if l.startswith("Max core file size")][0].split()
print(homekey.dumpable(), resource.getrlimit(resource.RLIMIT_CORE), core[4], core[5])
"""
p = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True)
check("harden-dumpable-0-core-0", p.stdout.split() == ["0", "(0,", "0)", "0", "0"], (p.stdout, p.stderr[-300:]))
check("main-hardens-first", src.index("def main(") < src.index("    harden()\n    res = run("))

# The real argon2id, once (with the pinned floors it takes ~1 s here)
if ossl.available():
    mr = machine(fast=False)
    t0 = time.time()
    res = call(mr, "create", ("bo",), (PW,))
    check("real-argon2-create", res["ok"], res)
    res = pam(mr, "open", "bo", (PW,))
    check("real-argon2-open", res["ok"], res)
    check("real-argon2-wrong", pam(mr, "open", "bo", (PW2,))["code"] == "BAD_SECRET")
    print(f"(real argon2id m={mu.KDF_M_KIB} KiB: create+2 opens in {time.time() - t0:.1f} s)")

# Packaging bits owned by E
unit = open(os.path.join(OVERLAY, "etc/systemd/system/osyr-homekey-sweep.service")).read()
timer = open(os.path.join(OVERLAY, "etc/systemd/system/osyr-homekey-sweep.timer")).read()
unit_active = "\n".join(x for x in unit.splitlines() if not x.startswith("#"))
check("sweep-unit", f"ExecStart={mu.HELPER} sweep" in unit_active and "ProtectHome" not in unit_active)
check("sweep-timer", "OnUnitActiveSec=1min" in timer and "OnBootSec=" in timer and "timers.target" in timer)
lg = open(os.path.join(OVERLAY, "etc/systemd/logind.conf.d/osyr-greeter.conf")).read()
check("logind-kill-people", "KillUserProcesses=yes" in lg and "KillOnlyUsers" not in
      "\n".join(x for x in lg.splitlines() if not x.startswith("#")))
frag = open(os.path.join(ROOT, "board/osyr/kernel/osyr.fragment")).read()
for opt in ("CONFIG_FS_ENCRYPTION=y", "CONFIG_FS_ENCRYPTION_ALGS=y", "CONFIG_CRYPTO_AES_NI_INTEL=y",
            "CONFIG_CRYPTO_CTS=y", "CONFIG_CRYPTO_SHA512=y", "CONFIG_KEYS=y"):
    check(f"kernel-{opt}", re.search(rf"^{re.escape(opt)}$", frag, re.M) is not None)
dc = open(os.path.join(ROOT, "configs/osyr_x86_64_defconfig")).read()
check("defconfig-fscryptctl", "BR2_PACKAGE_FSCRYPTCTL=y" in dc)
check("defconfig-pam-home", "BR2_PACKAGE_OSYR_PAM_HOME=y" in dc)
rec = open(os.path.join(OVERLAY, "etc/pam.d/osyr-recover")).read()
active = [x.split() for x in rec.splitlines() if x.strip() and not x.startswith("#")]
check("recover-pam-no-unix-auth", not any(x[0] == "auth" and "pam_unix.so" in x for x in active), active)
check("recover-pam-auth-denied", any(x[0] == "auth" and "pam_deny.so" in x for x in active))
check("recover-pam-people-only", any(x[0] == "account" and "pam_succeed_if.so" in x and "osyr-people" in x
                                     for x in active))
check("recover-pam-no-session", all(x[0] != "session" or "pam_deny.so" in x for x in active))
check("recover-pam-no-homekey", not any("pam_osyr_home.so" in x for x in active))

print(f"homekey: {len(names) - len(bad)} of {len(names)} pass")
sys.exit(1 if bad else 0)
