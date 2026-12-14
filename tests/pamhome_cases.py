#!/usr/bin/env python3
"""OSYR — cases for pam_osyr_home.so (package/osyr-pam-home; docs/MULTIUSER-PLAN.md 2.3.2 and section 6).

Usage: tests/pamhome_cases.py     prints the cases that fail; exit code 1 if any. No root.

Builds the module with -Wall -Wextra -Werror twice: with Buildroot's cross compiler (as the image does) and natively
against this machine's libpam with the image's PAM headers, the native one with the helper's path pointed at a
fake and a test-only log of the stash's cleanup. A tiny harness (pam_start_confdir: a PAM folder of the test's own)
runs real PAM stacks through it: the password reaches the helper only on stdin, the helper sees a clean environment,
the stash is zeroed and dropped on every path (auth failing after it, account refused, open_session, pam_end without
a session), a refused open leaves OSYR_HOME_LOCKED=1, close runs the helper, a helper that hangs is killed in time.
At the end, the module against the real helper code on a fake machine (tests/doubles/fscrypt_fake.py): a home opens
with the right password and stays locked with a wrong one. Skips (and says so) without gcc, libpam or the headers.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tmpclean  # noqa: F401

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "package", "osyr-pam-home", "src", "pam_osyr_home.c")
MK = os.path.join(ROOT, "package", "osyr-pam-home", "osyr-pam-home.mk")
HOST = os.path.expanduser("~/osyr/build/output/host")
SYSROOT_INC = os.path.join(HOST, "x86_64-buildroot-linux-gnu", "sysroot", "usr", "include")
CROSS = os.path.join(HOST, "bin", "x86_64-buildroot-linux-gnu-gcc")
LIBPAM = "/usr/lib/x86_64-linux-gnu/libpam.so.0"
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.join(HERE, "doubles"))
from osyr import multiuser as mu  # noqa: E402

names, bad = [], []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


src = open(SRC).read()
active = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith(("*", "/*")))
check("src-helper-path", f'"{mu.HELPER}"' in src)
check("src-no-crypto", not any(w in active for w in ("EVP_", "argon", "chacha", "ioctl")))
check("src-zeroes", "explicit_bzero(s->buf" in src)
check("src-no-syslog-secret", all("buf" not in line for line in src.splitlines() if "pam_syslog" in line))
check("src-clean-env", '"PATH=/usr/bin:/bin"' in src and "execve(OSYR_HOMEKEY, args, envp)" in src)
check("src-nosignal", "MSG_NOSIGNAL" in src)
check("mk-werror", "-Wall -Wextra -Werror" in open(MK).read())
check("mk-installs-pinned", mu.PAM_MODULE in open(MK).read().replace("$(TARGET_DIR)", ""))

if os.path.isfile(CROSS):
    out = os.path.join(tempfile.mkdtemp(prefix="osyr-pamhome-"), "pam_osyr_home.so")
    p = subprocess.run([CROSS, "-O2", "-fPIC", "-shared", "-Wall", "-Wextra", "-Werror", "-o", out, SRC, "-lpam"],
                       capture_output=True, text=True)
    check("cross-compiles", p.returncode == 0, p.stderr[-800:])
else:
    print("(no Buildroot cross compiler: cross build skipped)")

gcc = shutil.which("gcc")
if not (gcc and os.path.isfile(LIBPAM) and os.path.isfile(os.path.join(SYSROOT_INC, "security", "pam_modules.h"))):
    print("(no gcc, libpam or the image's PAM headers here: the harness cases are skipped)")
    print(f"pamhome: {len(names) - len(bad)} of {len(names)} pass")
    sys.exit(1 if bad else 0)

T = tempfile.mkdtemp(prefix="osyr-pamhome-")
INC = os.path.join(T, "inc")
os.makedirs(INC)
os.symlink(os.path.join(SYSROOT_INC, "security"), os.path.join(INC, "security"))
FAKE_HELPER = os.path.join(T, "helper")
CLEANLOG = os.path.join(T, "cleanup.log")
HLOG = os.path.join(T, "helper.log")
CTRL = os.path.join(T, "answers.json")

# The helper stand-in: logs what it got, answers from answers.json ({command: {"code": ..., "sleep": s}})
with open(FAKE_HELPER, "w") as f:
    f.write(f"""#!{sys.executable}
import json, os, sys, time
data = sys.stdin.buffer.read()
ans = json.load(open({CTRL!r})).get(sys.argv[1], {{"code": "OK"}})
fds = sorted(int(x) for x in os.listdir("/proc/self/fd"))
with open({HLOG!r}, "a") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "env": dict(os.environ), "stdin": data.decode(), "fds": fds}}) + "\\n")
time.sleep(ans.get("sleep", 0))
code = ans.get("code", "OK")
print(json.dumps({{"ok": code == "OK", "code": code, "encrypted": True, "must_change": ans.get("must_change", False)}}))
sys.exit(0 if code == "OK" else 1)
""")
os.chmod(FAKE_HELPER, 0o755)

TOK_C = r"""
#include <string.h>
#include <security/pam_modules.h>
#include <security/pam_ext.h>
/* auth: asks the password (pam_get_authtok sets PAM_AUTHTOK); "fail" refuses after asking */
PAM_EXTERN int pam_sm_authenticate(pam_handle_t *pamh, int flags, int argc, const char **argv)
{
	const char *t = NULL; int i; (void)flags;
	for (i = 0; i < argc; i++) if (!strcmp(argv[i], "fail")) return PAM_AUTH_ERR;
	if (pam_get_authtok(pamh, PAM_AUTHTOK, &t, NULL) != PAM_SUCCESS) return PAM_AUTH_ERR;
	return PAM_SUCCESS;
}
PAM_EXTERN int pam_sm_setcred(pam_handle_t *pamh, int f, int c, const char **v) { (void)pamh; (void)f; (void)c; (void)v; return PAM_SUCCESS; }
/* account and session: "probe" writes whether the stash is there to the file in PROBE */
static int probe(pam_handle_t *pamh, int argc, const char **argv, const char *where)
{
	const void *d = NULL; int i; FILE *f;
	for (i = 0; i < argc; i++) if (!strcmp(argv[i], "fail")) return PAM_PERM_DENIED;
	f = fopen(PROBE, "a");
	if (f) { fprintf(f, "%s stash=%d\n", where, pam_get_data(pamh, "osyr_home_authtok", &d) == PAM_SUCCESS && d); fclose(f); }
	return PAM_SUCCESS;
}
PAM_EXTERN int pam_sm_acct_mgmt(pam_handle_t *pamh, int f, int c, const char **v) { (void)f; return probe(pamh, c, v, "account"); }
PAM_EXTERN int pam_sm_open_session(pam_handle_t *pamh, int f, int c, const char **v) { (void)f; return probe(pamh, c, v, "session"); }
PAM_EXTERN int pam_sm_close_session(pam_handle_t *pamh, int f, int c, const char **v) { (void)f; return probe(pamh, c, v, "close"); }
"""

HARNESS_C = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <security/pam_appl.h>
static const char *pw;
static int conv(int n, const struct pam_message **m, struct pam_response **r, void *d)
{
	int i; (void)d; (void)m;
	*r = calloc((size_t)n, sizeof(**r));
	for (i = 0; i < n; i++) (*r)[i].resp = strdup(pw);
	return PAM_SUCCESS;
}
/* harness CONFDIR SERVICE USER PASSWORD STEPS... (auth acct open close); pam_end at the end, always */
int main(int argc, char **argv)
{
	struct pam_conv c = { conv, NULL }; pam_handle_t *h = NULL; int i, rc = 0; const char *e;
	pw = argv[4];
	if (pam_start_confdir(argv[2], argv[3], &c, argv[1], &h) != PAM_SUCCESS) return 3;
	for (i = 5; i < argc; i++) {
		if (!strcmp(argv[i], "auth")) rc = pam_authenticate(h, 0);
		else if (!strcmp(argv[i], "acct")) rc = pam_acct_mgmt(h, 0);
		else if (!strcmp(argv[i], "open")) rc = pam_open_session(h, 0);
		else if (!strcmp(argv[i], "close")) rc = pam_close_session(h, 0);
		printf("%s=%d\n", argv[i], rc);
		if (rc != PAM_SUCCESS) break;
	}
	e = pam_getenv(h, "OSYR_HOME_LOCKED");
	printf("locked=%s\n", e ? e : "");
	e = pam_getenv(h, "OSYR_MUST_CHANGE");
	printf("must=%s\n", e ? e : "");
	fflush(stdout);
	pam_end(h, rc);
	printf("ended\n");
	return 0;
}
"""

PROBE = os.path.join(T, "probe.log")


def build(out, sources, extra, shared=True):
    cmd = [gcc, "-O1", "-Wall", "-Wextra", "-Werror", "-I", INC] + (["-fPIC", "-shared"] if shared else []) + \
        extra + ["-o", out] + sources + [LIBPAM]
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode == 0, p.stderr[-800:]


MOD = os.path.join(T, "pam_osyr_home.so")
ok, err = build(MOD, [SRC], [f'-DOSYR_HOMEKEY="{FAKE_HELPER}"', f'-DOSYR_TEST_CLEANUP_LOG="{CLEANLOG}"'])
check("native-compiles", ok, err)
TOKC = os.path.join(T, "tok.c")
open(TOKC, "w").write(TOK_C)
TOK = os.path.join(T, "tok.so")
ok2, err2 = build(TOK, [TOKC], [f'-DPROBE="{PROBE}"', "-include", "stdio.h"])
HARNC = os.path.join(T, "harness.c")
open(HARNC, "w").write(HARNESS_C)
HARN = os.path.join(T, "harness")
ok3, err3 = build(HARN, [HARNC], [], shared=False)
check("harness-builds", ok2 and ok3, err2 + err3)
if not (ok and ok2 and ok3):
    print(f"pamhome: {len(names) - len(bad)} of {len(names)} pass")
    sys.exit(1)

CONF = os.path.join(T, "pam.d")
os.makedirs(CONF)


def service(name, lines, module=MOD):
    with open(os.path.join(CONF, name), "w") as f:
        f.write("\n".join(line.replace("MOD", module).replace("TOK", TOK) for line in lines) + "\n")


PW = "a long garden password 1"
service("login", ["auth required TOK", "auth optional MOD stash", "account required MOD check",
                  "account required TOK probe", "session required MOD open", "session required TOK probe"])
service("authfail", ["auth required TOK", "auth optional MOD stash", "auth required TOK fail",
                     "account required MOD check", "session required MOD open"])
service("beforefail", ["auth requisite TOK fail", "auth optional MOD stash"])
service("acctfail", ["auth required TOK", "auth optional MOD stash", "account required TOK fail",
                     "account required MOD check", "session required MOD open"])
service("nostash", ["auth required TOK", "account required MOD check", "session required MOD open"])
service("noargs", ["auth required TOK", "auth optional MOD", "account required MOD", "session required MOD"])


def reset(answers=None):
    for p in (CLEANLOG, HLOG, PROBE):
        if os.path.exists(p):
            os.unlink(p)
    with open(CTRL, "w") as f:
        json.dump(answers or {}, f)


def harness(svc, *steps, user="ana", password=PW, timeout=120):
    p = subprocess.run([HARN, CONF, svc, user, password, *steps], capture_output=True, text=True, timeout=timeout)
    return dict(line.split("=", 1) if "=" in line else (line, "") for line in p.stdout.splitlines()), p


def lines(path):
    try:
        return open(path).read().splitlines()
    except OSError:
        return []


def calls():
    return [json.loads(x) for x in lines(HLOG)]


# A whole login: auth, account, session open, close, end
reset()
out, p = harness("login", "auth", "acct", "open", "close")
check("login-steps", out.get("auth") == "0" and out.get("acct") == "0" and out.get("open") == "0" and
      out.get("close") == "0" and "ended" in out, (out, p.stderr))
cs = calls()
check("login-helper-commands", [c["argv"] for c in cs] == [["check"], ["open"], ["close"]], cs)
check("login-password-on-stdin", cs and cs[1]["stdin"] == PW + "\n" and cs[0]["stdin"] == "\n" and
      cs[2]["stdin"] == "\n", cs)
check("login-clean-env", all(set(c["env"]) <= {"PATH", "PAM_USER", "PAM_TYPE", "LC_CTYPE"} and
                             c["env"]["PATH"] == "/usr/bin:/bin" and c["env"]["PAM_USER"] == "ana" for c in cs),
      [c["env"] for c in cs])
check("login-pam-types", [c["env"]["PAM_TYPE"] for c in cs] == ["account", "open_session", "close_session"])
check("login-no-secret-argv-env", all(PW not in json.dumps(c["argv"]) + json.dumps(c["env"]) for c in cs))
check("login-only-std-fds", all(c["fds"][:3] == [0, 1, 2] and len([x for x in c["fds"] if x > 2]) <= 1 for c in cs),
      [c["fds"] for c in cs])
pr = lines(PROBE)
check("login-stash-kept-through-account", "account stash=1" in pr, pr)
check("login-stash-dropped-after-open", "session stash=0" in pr, pr)
cl = lines(CLEANLOG)
check("login-cleanup-once-zeroed", cl == [f"cleanup zeroed=1 len={len(PW)}"], cl)
check("login-not-locked", out.get("locked") == "" and out.get("must") == "")

# The login program with stdin and stderr closed: the pipes are moved above 2, the helper still gets the password
reset()
p = subprocess.run([HARN, CONF, "login", "ana", PW, "auth", "acct", "open", "close"], stdout=subprocess.PIPE,
                   text=True, timeout=120, preexec_fn=lambda: (os.close(0), os.close(2)))
out = dict(line.split("=", 1) if "=" in line else (line, "") for line in p.stdout.splitlines())
cs = calls()
check("std-fds-closed-still-works", out.get("open") == "0" and out.get("locked") == ""
      and [c["stdin"] for c in cs if c["argv"] == ["open"]] == [PW + "\n"], (out, cs))
check("src-pipes-above-std-and-sigchld", "F_DUPFD_CLOEXEC, 3" in src and "signal(SIGCHLD, SIG_DFL)" in src)

# A password an administrator set (must_change in the open answer): OSYR_MUST_CHANGE=1 for osyr-session
reset({"open": {"code": "OK", "must_change": True}})
out, p = harness("login", "auth", "acct", "open", "close")
check("open-must-change-env", out.get("open") == "0" and out.get("must") == "1" and out.get("locked") == "", out)

# The key file is gone: check passes, open refuses (NO_KEYFILE), the session opens locked
reset({"open": {"code": "NO_KEYFILE"}})
out, p = harness("login", "auth", "acct", "open", "close")
check("no-keyfile-session-locked", out.get("acct") == "0" and out.get("open") == "0" and out.get("locked") == "1"
      and out.get("must") == "", out)

# Auth fails after the stash: pam_end clears it
reset()
out, p = harness("authfail", "auth", "acct", "open")
check("authfail-refused", out.get("auth") not in (None, "0") and "acct" not in out, out)
check("authfail-cleanup-at-end", lines(CLEANLOG) == [f"cleanup zeroed=1 len={len(PW)}"], lines(CLEANLOG))
check("authfail-no-helper", calls() == [])

# Auth fails before the stash line: nothing stashed
reset()
out, p = harness("beforefail", "auth")
check("beforefail-nothing", lines(CLEANLOG) == [] and calls() == [], (lines(CLEANLOG), out))

# Account refused by another module: the stash goes at pam_end, never to a helper
reset()
out, p = harness("acctfail", "auth", "acct", "open")
check("acctfail-refused", out.get("acct") not in (None, "0") and "open" not in out, out)
check("acctfail-cleanup", lines(CLEANLOG) == [f"cleanup zeroed=1 len={len(PW)}"], lines(CLEANLOG))
check("acctfail-no-open", ["open"] not in [c["argv"] for c in calls()], calls())

# A damaged or too-weak key file: account passes (nobody is shut out of the computer), open fails closed: locked
for kind in ("BAD_KEYFILE", "PARAMS_TOO_WEAK"):
    reset({"check": {"code": kind}, "open": {"code": kind}})
    out, p = harness("login", "auth", "acct", "open", "close")
    check(f"check-{kind.lower()}-passes-session-locked", out.get("acct") == "0" and out.get("open") == "0"
          and out.get("locked") == "1", out)
# Any other refusal of check: account denied, stash dropped at once
reset({"check": {"code": "USAGE"}})
out, p = harness("login", "auth", "acct", "open")
check("check-refused-denied", out.get("acct") == "6", out)   # PAM_PERM_DENIED
check("check-refused-stash-dropped", lines(CLEANLOG) == [f"cleanup zeroed=1 len={len(PW)}"] and
      not any("stash=1" in x for x in lines(PROBE)), (lines(CLEANLOG), lines(PROBE)))

# The helper refuses open: the session opens, locked
reset({"open": {"code": "BAD_SECRET"}})
out, p = harness("login", "auth", "acct", "open", "close")
check("open-refused-session-opens", out.get("open") == "0" and out.get("locked") == "1", out)
check("open-refused-stash-dropped", "session stash=0" in lines(PROBE) and len(lines(CLEANLOG)) == 1)

# Session opened without auth (an automatic login): open gets an empty line
reset()
out, p = harness("nostash", "acct", "open", "close")
cs = calls()
check("nostash-open-empty-line", out.get("open") == "0" and [c["stdin"] for c in cs if c["argv"] == ["open"]] ==
      ["\n"], cs)

# The helper cannot be run: account lets the login through; open fails closed (locked)
service("missing", ["auth required TOK", "auth optional MOD stash", "account required MOD check",
                    "session required MOD open"])
MOD_MISSING = os.path.join(T, "pam_missing.so")
ok, err = build(MOD_MISSING, [SRC], ['-DOSYR_HOMEKEY="/nonexistent/osyr-homekey"'])
service("missing", ["auth required TOK", "auth optional MOD stash", "account required MOD check"],
        module=MOD_MISSING)
service("missing-open", ["auth required TOK", "auth optional MOD stash", "session required MOD open"],
        module=MOD_MISSING)
reset()
out, p = harness("missing", "auth", "acct")
check("missing-helper-account-passes", out.get("acct") == "0", out)   # (open then says locked)
out, p = harness("missing-open", "auth", "open")
check("missing-helper-open-locked", out.get("open") == "0" and out.get("locked") == "1", out)

# Without its argument each entry point does nothing
reset()
out, p = harness("noargs", "auth", "acct", "open", "close")
check("noargs-ignored", calls() == [] and lines(CLEANLOG) == [], (calls(), out))

# A helper that hangs is killed at the module's timeout (60 s): checked with a shorter build
MOD_FAST = os.path.join(T, "pam_fast.so")
src_fast = open(SRC).read().replace("#define OSYR_TIMEOUT_MS 60000", "#define OSYR_TIMEOUT_MS 1500")
open(os.path.join(T, "fast.c"), "w").write(src_fast)
ok, err = build(MOD_FAST, [os.path.join(T, "fast.c")], [f'-DOSYR_HOMEKEY="{FAKE_HELPER}"'])
service("slow", ["session required MOD open"], module=MOD_FAST)
reset({"open": {"sleep": 30}})
import time  # noqa: E402
t0 = time.time()
out, p = harness("slow", "open", timeout=60)
check("timeout-kills-helper", out.get("open") == "0" and out.get("locked") == "1" and time.time() - t0 < 10,
      (out, time.time() - t0))   # (no answer in time: the session opens locked)

# A long password, and one with a line break, are not stashed
reset()
out, p = harness("login", "auth", "acct", "open", password="x" * 2000)
check("long-password-not-stashed", lines(CLEANLOG) == [] and [c["stdin"] for c in calls() if c["argv"] == ["open"]]
      == ["\n"], calls())

# --- The module with the real helper code (fake machine) ------------------------------------------------------

import fscrypt_fake  # noqa: E402
froot = tempfile.mkdtemp(prefix="osyr-pamhome-root-")
fs = fscrypt_fake.FakeSystem(froot)
fs.add_person("ana", 1001)
REAL = os.path.join(T, "realhelper")
with open(REAL, "w") as f:
    f.write(f"#!/bin/sh\nexec {sys.executable} {os.path.join(HERE, 'doubles', 'fscrypt_fake.py')} run {froot} \"$@\"\n")
os.chmod(REAL, 0o755)
r, w = os.pipe()
pc = subprocess.run([sys.executable, os.path.join(HERE, "doubles", "fscrypt_fake.py"), "run", froot, "create", "ana"],
                    input=(PW + "\n").encode(), capture_output=True, pass_fds=(w, 3),
                    preexec_fn=lambda: os.dup2(w, 3))
os.close(w)
os.close(r)
check("real-create", pc.returncode == 0, pc.stdout + pc.stderr[-400:])
MOD_REAL = os.path.join(T, "pam_real.so")
ok, err = build(MOD_REAL, [SRC], [f'-DOSYR_HOMEKEY="{REAL}"'])
service("real", ["auth required TOK", "auth optional MOD stash", "account required MOD check",
                 "session required MOD open"], module=MOD_REAL)
KEYS = os.path.join(froot, "home/.osyr-state/homekeys")
kid = json.load(open(os.path.join(KEYS, [n for n in os.listdir(KEYS) if n.endswith(".json")][0])))["key_id"]
out, p = harness("real", "auth", "acct", "open", password="the wrong password 99")
check("real-wrong-locked", out.get("open") == "0" and out.get("locked") == "1" and
      fs.kernel.key_status(bytes.fromhex(kid)) == "absent", out)
out, p = harness("real", "auth", "acct", "open")
check("real-right-opens", out.get("open") == "0" and out.get("locked") == "" and
      fs.kernel.key_status(bytes.fromhex(kid)) == "present", out)
out, p = harness("real", "auth", "acct", user="root")
check("real-system-account-nothing", out.get("acct") == "0", out)

print(f"pamhome: {len(names) - len(bad)} of {len(names)} pass")
sys.exit(1 if bad else 0)
