#!/usr/bin/env python3
"""OSYR — cases for the multi-user interface of v0.60.0 (docs/MULTIUSER-PLAN.md section 6, osyr/multiuser.py).

Usage: tests/multiuser_cases.py     prints the cases that fail; exit code 1 if any. No root, no kernel, no model.
Checks the pinned constants (group and gid free in the image tables, paths agree with the installer's privstate),
the account-name rule, the key-file validator and AAD, the recovery phrase and its "two groups back" rule, the model
guard's client rules, the osyr-homekey command line (every command, final argv, root only), the fake helper the other
packages test against (tests/doubles/homekey_fake.py) through call_helper, and the PAM package.
"""
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
HELPER = os.path.join(LIB, "osyr-homekey")
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.join(HERE, "doubles"))
from osyr import multiuser as mu  # noqa: E402
from osyr import privstate, backup  # noqa: E402
import homekey_fake  # noqa: E402

TMP = tempfile.mkdtemp(prefix="osyr-multiuser-")
bad, names = [], []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def write(path, text):
    with open(path, "w") as f:
        f.write(text)
    return path


# --- Constants ---------------------------------------------------------------------------------------------------

check("state-is-privstate-store", mu.STATE == privstate.STORE, mu.STATE)
check("homekeys-under-store", mu.HOMEKEYS == os.path.join(privstate.STORE, privstate.HOMEKEYS), mu.HOMEKEYS)
check("dot-folders", all(os.path.basename(p).startswith(".") for p in (mu.STATE, mu.REMOVED)))
check("kdf-floors", mu.KDF["p"] == 1 and mu.KDF["t"] >= mu.FLOORS["t"] and mu.KDF["m"] >= mu.FLOORS["m"]
      and mu.FLOORS == {"t": 2, "m": 262144, "p": 1}, mu.KDF)
check("kdf-measured", mu.KDF_MEASURED is True and mu.KDF == {"t": 2, "m": 327680, "p": 1}
      and "PLACEHOLDER" not in open(mu.__file__).read(), mu.KDF)
check("codes-unique", len(set(mu.CODES)) == len(mu.CODES))
plan_codes = ("OK NO_KEYFILE BAD_SECRET RATE_LIMITED WEAK_PASSWORD ACCOUNT_LOCKED NOT_A_PERSON KEY_MISMATCH "
              "POLICY_MISMATCH UNKNOWN_VERSION PARAMS_TOO_WEAK EXISTS BUSY IO SAME_PASSWORD").split()
check("codes-cover-plan", set(plan_codes) <= set(mu.CODES))
check("commands-plan", set(mu.COMMANDS) == {"create", "open", "check", "close", "lock", "sweep", "passwd", "recover",
                                            "recovery", "reset", "status"})
check("no-secret-args", all(not set(c.args) & {"password", "phrase", "old", "new"} for c in mu.COMMANDS.values()))
check("pam-commands-typed", all((c.caller == "pam") == bool(c.pam_type) for c in mu.COMMANDS.values()))

# The group's gid: free in the image's table and in the users tables of the tree
users_txt = os.path.join(ROOT, "board", "osyr", "users.txt")
taken = set()
for line in open(users_txt):
    f = line.split()
    if len(f) > 3 and not line.startswith("#") and f[3].lstrip("-").isdigit():
        if f[2] != mu.GROUP:
            taken.add(int(f[3]))
image_gids = set(range(0, 116)) | {970, 1000, 65534}   # the v0.59 image: system groups 100-115 (mkusers counts up)
check("gid-free", mu.GID not in taken and mu.GID not in image_gids and 900 < mu.GID < 1000, (mu.GID, taken))
check("gid-not-dynamic", not 61184 <= mu.GID <= 65519)
BUILD = os.environ.get("OSYR_BUILD_OUTPUT", os.path.expanduser("~/osyr/build/output"))   # (when there is a build)
built = os.path.join(BUILD, "target", "etc", "group")
if os.path.isfile(built):
    gids = {int(l.split(":")[2]): l.split(":")[0] for l in open(built) if l.count(":") >= 3}
    check("gid-free-built", gids.get(mu.GID) in (None, mu.GROUP), gids.get(mu.GID))

# --- Names, people ----------------------------------------------------------------------------------------------

pw = write(os.path.join(TMP, "passwd"), "root:x:0:0::/root:/bin/sh\nosyr:x:1000:1000::/home/osyr:/bin/bash\n"
           "ana:x:1001:1001::/home/ana:/bin/bash\nbob:x:1002:990::/home/bob:/bin/bash\n"
           "svc:x:999:999::/:/bin/false\nfar:x:60001:60001::/home/far:/bin/bash\n")
gr = write(os.path.join(TMP, "group"), "root:x:0:\nwheel:x:10:osyr\nosyr-people:x:990:osyr,ana,svc,far\n"
           "familia:x:1500:\n")
for n, want in (("ana2", None), ("_x", None), ("a-b_c", None), ("osyr2", None), ("Ana", "BAD_NAME"),
                (".osyr-state", "BAD_NAME"), ("a.b", "BAD_NAME"), ("", "BAD_NAME"), ("9ab", "BAD_NAME"),
                ("a" * 33, "BAD_NAME"), ("a b", "BAD_NAME"), (None, "BAD_NAME"), ("root", "SYSTEM_NAME"),
                ("wheel", "SYSTEM_NAME"), ("osyr-people", "SYSTEM_NAME"), ("systemd-x", "SYSTEM_NAME"),
                ("osyr-greeter", "SYSTEM_NAME"), ("ana", "EXISTS"), ("familia", "EXISTS"), ("osyr", "EXISTS")):
    got = mu.name_refusal(n, pw, gr)
    check(f"name-{n!r}", got == want, got)
check("people", mu.people(pw, gr) == [("osyr", 1000), ("ana", 1001), ("bob", 1002)], mu.people(pw, gr))
check("admins", mu.admins(pw, gr) == ["osyr"], mu.admins(pw, gr))
check("one-person-no", not mu.one_person(pw, gr))
check("one-person-yes", mu.one_person(write(os.path.join(TMP, "p1"), "osyr:x:1000:1000::/home/osyr:/bin/bash\n"),
                                      write(os.path.join(TMP, "g1"), "osyr-people:x:990:osyr\n")))
check("primary-group-counts", not mu.one_person(pw, os.path.join(TMP, "g1")))
check("one-person-missing", mu.one_person("/nonexistent", "/nonexistent"))

# --- Key file -----------------------------------------------------------------------------------------------------


def sample():
    prot = lambda kind: {"kind": kind, "kdf": {"alg": "argon2id", "t": 3, "m": 786432, "p": 1, "salt": "ab" * 16},
                         "nonce": "cd" * 12, "sealed": "ef" * 80}
    return {"v": 1, "uid": 1001, "name": "ana", "home": "/home/ana", "home_id": "01" * 16, "key_id": "23" * 16,
            "must_change": False, "protectors": [prot("password"), prot("recovery")]}


check("keyfile-ok", mu.validate_keyfile(sample()) == ("OK", ""), mu.validate_keyfile(sample()))
check("keyfile-roundtrip", mu.validate_keyfile(json.loads(mu.dump_keyfile(sample())))[0] == "OK")


def broken(name, change, want):
    d = sample()
    change(d)
    got = mu.validate_keyfile(d)[0]
    check(f"keyfile-{name}", got == want, got)


broken("v2", lambda d: d.update(v=2), "UNKNOWN_VERSION")
broken("v-bool", lambda d: d.update(v=True), "UNKNOWN_VERSION")
broken("v-missing", lambda d: d.pop("v"), "UNKNOWN_VERSION")
broken("alg", lambda d: d["protectors"][0]["kdf"].update(alg="scrypt"), "UNKNOWN_VERSION")
broken("t-low", lambda d: d["protectors"][1]["kdf"].update(t=1), "PARAMS_TOO_WEAK")
broken("m-low", lambda d: d["protectors"][0]["kdf"].update(m=262143), "PARAMS_TOO_WEAK")
broken("p-2", lambda d: d["protectors"][0]["kdf"].update(p=2), "PARAMS_TOO_WEAK")
broken("m-huge", lambda d: d["protectors"][0]["kdf"].update(m=1 << 30), "BAD_KEYFILE")
broken("m-str", lambda d: d["protectors"][0]["kdf"].update(m="786432"), "BAD_KEYFILE")
broken("extra-field", lambda d: d.update(x=1), "BAD_KEYFILE")
broken("extra-prot-field", lambda d: d["protectors"][0].update(x=1), "BAD_KEYFILE")
broken("kind", lambda d: d["protectors"][0].update(kind="fingerprint"), "BAD_KEYFILE")
broken("no-password", lambda d: d.update(protectors=d["protectors"][1:]), "BAD_KEYFILE")
broken("no-protectors", lambda d: d.update(protectors=[]), "BAD_KEYFILE")
broken("too-many", lambda d: d.update(protectors=d["protectors"] * 3), "BAD_KEYFILE")
broken("uid-low", lambda d: d.update(uid=999), "BAD_KEYFILE")
broken("uid-bool", lambda d: d.update(uid=True), "BAD_KEYFILE")
broken("name", lambda d: d.update(name="../x"), "BAD_KEYFILE")
broken("home", lambda d: d.update(home="/home/bob"), "BAD_KEYFILE")
broken("home-id-upper", lambda d: d.update(home_id="AB" * 16), "BAD_KEYFILE")
broken("key-id-short", lambda d: d.update(key_id="23" * 15), "BAD_KEYFILE")
broken("salt", lambda d: d["protectors"][0]["kdf"].update(salt="ab" * 8), "BAD_KEYFILE")
broken("nonce", lambda d: d["protectors"][0].update(nonce="cd" * 24), "BAD_KEYFILE")
broken("sealed", lambda d: d["protectors"][0].update(sealed="ef" * 64), "BAD_KEYFILE")
broken("must-change", lambda d: d.update(must_change=0), "BAD_KEYFILE")
check("keyfile-not-dict", mu.validate_keyfile([])[0] == "BAD_KEYFILE")
d = sample()
d["protectors"][0]["kdf"].update(t=1, m=1024)
check("keyfile-test-floors", mu.validate_keyfile(d, floors={"t": 1, "m": 1024})[0] == "OK")
check("keyfile-two-passwords", mu.validate_keyfile(dict(sample(), protectors=[sample()["protectors"][0]] * 2))[0]
      == "OK")

d = sample()
want = ("osyr-homekey|1|1001|ana|" + "01" * 16 + "|" + "23" * 16 + "|password|3|786432|1|" + "ab" * 16).encode()
check("aad-exact", mu.aad(d, d["protectors"][0]) == want, mu.aad(d, d["protectors"][0]))
check("aad-kind-differs", mu.aad(d, d["protectors"][0]) != mu.aad(d, d["protectors"][1]))
check("aad-uid-differs", mu.aad(d, d["protectors"][0]) != mu.aad(dict(d, uid=1002), d["protectors"][0]))
check("keyfile-path", mu.keyfile_path("01" * 16) == f"{mu.HOMEKEYS}/{'01' * 16}.json")
for hid in ("../x", "01" * 15, "AB" * 16, None):
    try:
        mu.keyfile_path(hid)
        check(f"keyfile-path-refused-{hid!r}", False)
    except ValueError:
        pass
check("home-id-new", bool(mu.HOME_ID_RE.match(mu.new_home_id())))
check("removed-name", mu.removed_name("ana", (2026, 12, 14, 9, 5, 7, 0, 348, 0)) == "ana-20261214-090507")

# --- Recovery phrase ----------------------------------------------------------------------------------------------

sec = mu.new_phrase_secret()
ph = mu.phrase_of(sec)
groups = ph.split("-")
check("phrase-shape", len(groups) == 14 and all(len(g) == 4 for g in groups)
      and all(c in mu.PHRASE_ALPHABET for g in groups for c in g), ph)
check("phrase-roundtrip", mu.secret_of(ph) == sec)
check("phrase-forgiving", mu.secret_of(ph.lower().replace("-", " ").replace("0", "o").replace("1", "l")) == sec)
flip = ph[:-1] + ("0" if ph[-1] != "0" else "1")
for name, text in (("typo", flip), ("short", ph[:-5]), ("letters", ph.replace(ph[0], "U", 1)),
                   ("backup-phrase", backup.phrase_of(bytes(sec)))):
    try:
        mu.secret_of(text)
        check(f"phrase-refused-{name}", False, text)
    except ValueError:
        pass
picks = mu.confirm_picks(random.Random(4))
check("confirm-picks", len(picks) == 2 and picks[0] < picks[1] and all(0 <= p < 14 for p in picks), picks)
check("confirm-ok", mu.confirm_ok(ph, picks, [groups[picks[0]].lower(), " " + groups[picks[1]] + " "]))
check("confirm-wrong", not mu.confirm_ok(ph, picks, [groups[picks[0]], groups[(picks[1] + 1) % 14]])
      or groups[picks[1]] == groups[(picks[1] + 1) % 14])
check("confirm-one-group", not mu.confirm_ok(ph, picks[:1], [groups[picks[0]]]))
check("confirm-same-twice", not mu.confirm_ok(ph, [3, 3], [groups[3], groups[3]]))
check("confirm-out-of-range", not mu.confirm_ok(ph, [0, 14], [groups[0], "AAAA"]))

# --- Guard rules --------------------------------------------------------------------------------------------------

check("slot-kinds", mu.slot_for("chat") == 0 and mu.slot_for("side") == 1 and mu.slot_for("other") == 1
      and mu.slot_for(None) == 1)
raw = [{"id": 0, "is_processing": True, "prompt": "secret notes", "n_ctx": 8192}, {"id": 1, "is_processing": False}]
check("slots-reduced", mu.slots_answer(raw) == [{"id": 0, "is_processing": True}, {"id": 1, "is_processing": False}])
check("slots-no-prompt", "secret" not in json.dumps(mu.slots_answer(raw)))
from osyr import warmup  # noqa: E402
fname = warmup.slot_name("m.gguf", 1, "b1", "prefix", uid=1001)
check("slot-file-own", mu.slot_file_ok(fname, 1001), fname)
check("slot-file-other", not mu.slot_file_ok(fname, 1002))
for f in ("prefix-u1001-0123.bin", "../prefix-u1001-0123456789abcdef.bin", "u1001-0123456789abcdef.bin",
          "prefix-u1001-0123456789abcdef.bin.x", "", None, 5):
    check(f"slot-file-refused-{f!r}", not mu.slot_file_ok(f, 1001))
check("guard-sockets", all(p.startswith("/run/osyr-llama-guard/") for p in
                           (mu.GUARD_SOCKET, mu.GUARD_VISION_SOCKET, mu.GUARD_EMBED_SOCKET))
      and mu.LLAMA_SOCKET.startswith("/run/osyr-llama/") and mu.LLAMA_VISION_SOCKET.startswith("/run/osyr-llama-vision/")
      and mu.LLAMA_EMBED_SOCKET.startswith("/run/osyr-embed/"))
check("guard-paths-apply-template", "/apply-template" in mu.GUARD_PATHS)

# --- The helper's command line (the real osyr-homekey since E; its work is tests/homekey_cases.py) ------------------


def helper(*args, stdin=""):
    p = subprocess.run([sys.executable, "-I", HELPER, *args], input=stdin, capture_output=True, text=True, timeout=30)
    try:
        return p.returncode, json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return p.returncode, {"raw": p.stdout + p.stderr}


check("helper-executable", os.access(HELPER, os.X_OK) and open(HELPER).readline().strip() == "#!/usr/bin/python3 -I")
if os.geteuid() != 0:   # (as root it would do the real work: never here)
    for cmd, spec in mu.COMMANDS.items():
        args = ["ana"] * len([a for a in spec.args if not a.startswith("[")])
        rc, res = helper(cmd, *args)
        check(f"helper-{cmd}-root-only", rc == mu.EXIT_USAGE and res.get("code") == "USAGE" and res.get("ok") is False
              and "root only" in res.get("detail", ""), (rc, res))
        rc, res = helper(cmd, *args, "x", "y")
        check(f"helper-{cmd}-too-many", rc == mu.EXIT_USAGE and res.get("code") == "USAGE", (rc, res))
    for argv in ((), ("nope",), ("create",), ("lock", "--all"), ("status", "-h")):
        rc, res = helper(*argv)
        check(f"helper-usage-{'-'.join(argv) or 'none'}", rc == mu.EXIT_USAGE and res.get("code") == "USAGE",
              (rc, res))
try:
    mu.result("NOPE")
    check("result-refuses-unknown", False)
except ValueError:
    pass
check("exit-codes", mu.exit_code(mu.result("OK")) == 0 and mu.exit_code(mu.result("BUSY")) == 1
      and mu.exit_code(mu.result("USAGE")) == 2)

# --- call_helper and the fake -------------------------------------------------------------------------------------

for wrong in (("create", (), ("pw",)), ("create", ("ana",), ()), ("nope", (), ()), ("open", (), ("a\nb",))):
    try:
        mu.call_helper(*wrong, helper="/bin/false")
        check(f"call-helper-refuses-{wrong[0]}", False)
    except ValueError:
        pass
fake_sudo = os.path.join(TMP, "sudo")
write(fake_sudo, "#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$0.argv\"\necho '{\"ok\": true, \"code\": \"OK\"}'\n")
os.chmod(fake_sudo, 0o755)
from osyr import security  # noqa: E402
security.SUDO = fake_sudo   # (read once at import, from OSYR_TEST_SUDO)
res, extra = mu.call_helper("passwd", (), ("a", "b"), helper="/x/osyr-homekey", sudo=True)
check("call-helper-sudo-path", res["ok"] and open(fake_sudo + ".argv").read().split() == ["-n", "/x/osyr-homekey",
                                                                                        "passwd"])
res, extra = mu.call_helper("status", helper="/bin/true")
check("call-helper-no-answer", res["code"] == "IO" and not res["ok"] and extra is None, res)

fake = homekey_fake.HomekeyFake(os.path.join(TMP, "fake"))
PW, PW2 = "correct horse battery", "another long password"
res, phrase = fake.call("create", ("ana",), (PW,))
check("fake-create", res["ok"] and res["uid"] == 1001 and bool(mu.HOME_ID_RE.match(res["home_id"])), res)
check("fake-create-phrase-fd3", phrase is not None and len(mu.secret_of(phrase)) == 32, phrase)
check("fake-create-again", fake.call("create", ("ana",), (PW,))[0]["code"] == "EXISTS")
check("fake-create-weak", fake.call("create", ("bob",), ("short",))[0]["code"] == "WEAK_PASSWORD")
check("fake-check", fake.call("check", pam_user="ana")[0] == {"ok": True, "code": "OK", "encrypted": True})
check("fake-check-not-person", fake.call("check", pam_user="svc")[0].get("encrypted") is False)
check("fake-check-wrong-type", fake.call("check", pam_user="ana", pam_type="auth")[0]["code"] == "USAGE")
check("fake-open-bad", fake.call("open", (), ("wrong",), pam_user="ana")[0]["code"] == "BAD_SECRET")
res, _ = fake.call("open", (), (PW,), pam_user="ana")
check("fake-open", res["ok"] and res["must_change"] is False and fake.state()["people"]["ana"]["open"], res)
fake.set_sessions([])
res, _ = fake.call("sweep")
check("fake-sweep", res["locked"] == ["ana"] and not fake.state()["people"]["ana"]["open"], res)
check("fake-passwd-no-sudo-uid", fake.call("passwd", (), (PW, PW2))[0]["code"] == "USAGE")
check("fake-passwd", fake.call("passwd", (), (PW, PW2), sudo_uid=1001)[0]["ok"])
check("fake-passwd-old-gone", fake.call("open", (), (PW,), pam_user="ana")[0]["code"] == "BAD_SECRET")
res, phrase2 = fake.call("recovery", (), (PW2,), sudo_uid=1001)
check("fake-recovery", res["ok"] and phrase2 and phrase2 != phrase, (res, phrase2))
check("fake-recover-old-phrase", fake.call("recover", (), ("ana", phrase, PW))[0]["code"] == "BAD_SECRET")
check("fake-recover", fake.call("recover", (), ("ana", phrase2, PW))[0]["ok"])
for _ in range(mu.TRIES_FREE):
    fake.call("open", (), ("wrong",), pam_user="ana")
check("fake-rate-limited", fake.call("open", (), ("wrong",), pam_user="ana")[0]["code"] == "RATE_LIMITED")
res, phrase3 = fake.call("reset", ("ana",), (PW2,))
check("fake-reset", res["ok"] and res["moved_to"].startswith(mu.REMOVED + "/ana-") and phrase3, res)
check("fake-reset-must-change", fake.call("open", (), (PW2,), pam_user="ana")[0]["must_change"] is True)
check("fake-status", [r["user"] for r in fake.call("status")[0]["people"]] == ["ana"])
check("fake-status-unknown", fake.call("status", ("zoe",))[0]["code"] == "NO_KEYFILE")
check("fake-force", fake.call("lock", ("ana",), force="lock=BUSY")[0]["code"] == "BUSY")
calls = fake.calls()
blob = json.dumps(calls)
check("fake-log", len(calls) > 20 and all("argv" in c and "code" in c for c in calls), len(calls))
check("fake-no-secret-logged-or-argv", all(s not in blob for s in (PW, PW2, phrase, phrase2, phrase3)))

# --- The PAM package skeleton -------------------------------------------------------------------------------------

pkg = os.path.join(ROOT, "package", "osyr-pam-home")
src = open(os.path.join(pkg, "src", "pam_osyr_home.c")).read()
for fn in ("pam_sm_authenticate", "pam_sm_setcred", "pam_sm_acct_mgmt", "pam_sm_open_session",
           "pam_sm_close_session", "pam_sm_chauthtok"):
    check(f"pam-entry-{fn}", re.search(rf"PAM_EXTERN int {fn}\(pam_handle_t \*pamh, int flags, int argc, "
                                       r"const char \*\*argv\)", src) is not None)
check("pam-helper-path", f'"{mu.HELPER}"' in src)
check("pam-config-sourced", 'package/osyr-pam-home/Config.in"' in open(os.path.join(ROOT, "Config.in")).read())
check("pam-installs-pinned-path", mu.PAM_MODULE in open(os.path.join(pkg, "osyr-pam-home.mk")).read().replace(
    "$(TARGET_DIR)", ""))
check("pam-enabled", "BR2_PACKAGE_OSYR_PAM_HOME=y" in
      open(os.path.join(ROOT, "configs", "osyr_x86_64_defconfig")).read().splitlines())
# People get the sound card, camera and render node only by logind's uaccess (no audio/video/render groups): systemd
# must be built with access lists (BR2_PACKAGE_ACL), or the tag does nothing (QEMU, 15 Dec 2026: no sound at all)
defc = open(os.path.join(ROOT, "configs", "osyr_x86_64_defconfig")).read().splitlines()
check("uaccess-needs-acl", "BR2_PACKAGE_ACL=y" in defc and os.path.isfile(os.path.join(
    ROOT, "board", "osyr", "rootfs-overlay", "etc", "udev", "rules.d", "71-osyr-uaccess.rules")))
target_rules = os.path.join(BUILD, "target", "usr", "lib", "udev", "rules.d")
if os.path.isdir(target_rules):
    check("uaccess-rules-built", os.path.isfile(os.path.join(target_rules, "70-uaccess.rules")), "systemd without acl")
inc = os.path.join(BUILD, "staging", "usr", "include")
cc = shutil.which("gcc")
if cc and os.path.isfile(os.path.join(inc, "security", "pam_modules.h")):
    p = subprocess.run([cc, "-fsyntax-only", "-Wall", "-Wextra", "-Werror", "-I", inc,
                        os.path.join(pkg, "src", "pam_osyr_home.c")], capture_output=True, text=True)
    check("pam-compiles", p.returncode == 0, p.stderr)

print(f"multiuser: {len(names) - len(bad)} of {len(names)} pass")
sys.exit(1 if bad else 0)
