#!/usr/bin/env python3
"""OSYR — the graphical login screen (osyr/login.py, /usr/lib/osyr/osyr-greeter, /usr/lib/osyr/osyr-getty; docs/ARCHITECTURE.md
"Login"): the decision table (automatic, graphical, text) and every fallback to the text login, the mirror of the
person's settings (written by osyr-settings-root, read strictly), greetd's socket with a fake greetd, the password
field (one asterisk per character), the words in seven languages, the colours of every look and accent, the
logo's picture, the network's name, Caps Lock, and the configuration files (greetd, PAM, the screen's user).

Usage: tests/login_cases.py     prints the cases that fail; exit code 1 if any.
Nothing here starts a compositor, greetd or agetty: those are small recorders in a temporary folder.
"""
import importlib.machinery
import importlib.util
import io
import json
import os
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmpclean  # noqa: E402,F401

TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-login-"))
HOME = os.path.join(TMP, "home")
os.makedirs(HOME)
SUDO_LOG = os.path.join(TMP, "sudo.log")
FAKE_SUDO = os.path.join(TMP, "sudo")
with open(FAKE_SUDO, "w") as f:
    f.write(f'#!/bin/sh\nprintf "%s " "$@" >> {SUDO_LOG}\necho \'{{"ok": true, "changed": true}}\'\n')
os.chmod(FAKE_SUDO, 0o755)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_STATE_HOME=os.path.join(HOME, ".state"),
                  XDG_RUNTIME_DIR=os.path.join(TMP, "run"), LANG="es_ES.UTF-8", OSYR_TEST_SUDO=FAKE_SUDO,
                  OSYR_LOGIN_SYNC="0")
os.environ.pop("SWAYSOCK", None)
os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
GETTY = os.path.join(LIB, "osyr-getty")
sys.path.insert(0, LIB)
from osyr import login, theme  # noqa: E402

loader = importlib.machinery.SourceFileLoader("osyr_greeter", os.path.join(LIB, "osyr-greeter"))
spec = importlib.util.spec_from_loader("osyr_greeter", loader)
greeter = importlib.util.module_from_spec(spec)
loader.exec_module(greeter)
LOGGED = []
greeter.log = lambda msg, err=False: LOGGED.append(msg)

FAILED = []
TOTAL = 0
LANGS = ("es", "en", "fr", "ca", "de", "it", "pt")


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def overlay(rel):
    return open(os.path.join(OVERLAY, rel), encoding="utf-8").read()


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)
    return path


# --- osyr-getty: the decision table and the ways back to the text login -----------------------------------------

def fallback_args(d):
    """agetty's words after a failed screen: the reason shown above its usual greeting."""
    return f"--issue-file {d}/login-issue:/etc/issue:/run/issue.d:/etc/issue.d --noclear tty1 linux"


def getty_env(case, installed=None, encrypted=None, flag=False, greetd="ready-then-exit", gpu=True, cmdline="quiet",
              missing=(), drivers=None):
    d = os.path.join(TMP, "getty", case)
    os.makedirs(d, exist_ok=True)
    info = os.path.join(d, "install.conf")
    if installed:
        write(info, f"ENCRYPTED={'yes' if encrypted else 'no'}\nLOGIN_USER=osyr\n")
    fstab = write(os.path.join(d, "fstab"), "/dev/root / ext4 rw 0 1\n")
    agetty = write(os.path.join(d, "agetty"), f'#!/bin/sh\necho "$@" > {d}/agetty.args\n', 0o755)
    ready = os.path.join(d, "greeter", "ready")
    behaviours = {
        "ready-then-exit": f"mkdir -p {d}/greeter; echo 1 > {ready}; sleep 1; exit 1",
        "exit-at-once": "exit 1",
        "never-ready": "exec sleep 30",
        "ready-then-hang": f"mkdir -p {d}/greeter; echo 1 > {ready}; exec sleep 30",
        "session-then-exit": f"mkdir -p {d}/greeter; echo 1 > {ready}; echo 1 > {d}/greeter/session; "
                             f"touch -d '-300 seconds' {ready}; sleep 6; exit 1",
    }
    gd = write(os.path.join(d, "greetd"), f'#!/bin/sh\necho "$@" > {d}/greetd.args\n{behaviours[greetd]}\n', 0o755)
    exe = write(os.path.join(d, "exe"), "#!/bin/sh\n", 0o755)
    conf = write(os.path.join(d, "osyr.toml"), "[terminal]\nvt = 1\n")
    dri = os.path.join(d, "dri")
    os.makedirs(dri, exist_ok=True)
    if gpu:
        write(os.path.join(dri, "card0"), "")
    drm = os.path.join(d, "sys-drm")
    for card, drv in (drivers or {}).items():
        write(os.path.join(dri, card), "")
        os.makedirs(os.path.join(drm, card, "device"), exist_ok=True)
        os.makedirs(os.path.join(d, "drivers", drv), exist_ok=True)
        link = os.path.join(drm, card, "device", "driver")
        if not os.path.islink(link):
            os.symlink(os.path.join(d, "drivers", drv), link)
    home = os.path.join(d, "home-osyr")
    os.makedirs(home, exist_ok=True)
    os.chmod(home, 0o755)
    env = dict(os.environ, OSYR_INSTALL_INFO=info, OSYR_FSTAB=fstab, OSYR_LOGIN_FLAG=os.path.join(d, "flag"),
               OSYR_AGETTY=agetty, OSYR_GREETD=gd, OSYR_GREETD_CONF=conf, OSYR_GREETER=exe, OSYR_CAGE=exe,
               OSYR_FOOT=exe, OSYR_GREETER_FAILED=os.path.join(d, "greeter-failed"), OSYR_GREETER_READY=ready,
               OSYR_LOGIN_USER_FILE=os.path.join(d, "login-user"), OSYR_CMDLINE=write(os.path.join(d, "cmdline"), cmdline),
               OSYR_DRI=dri, OSYR_GPU_WAIT="1", OSYR_GREETER_TIMEOUT="3", OSYR_GREETER_USER="root",
               OSYR_LOGIN_LOG=os.path.join(d, "log"), OSYR_LOGIN_ISSUE=os.path.join(d, "login-issue"), OSYR_TEST="1",
               OSYR_GREETER_SESSION=os.path.join(d, "greeter", "session"), OSYR_DRM_SYS=drm, OSYR_LOGIN_HOME=home,
               OSYR_GREETER_STALE="2")
    for m in missing:
        env[m] = os.path.join(d, "nothing-here")
    if flag:
        write(os.path.join(d, "flag"), "")
    return d, env


def getty(env, *args):
    p = subprocess.run(["sh", GETTY, *args], env=env, capture_output=True, text=True, timeout=60)
    return p.stdout.strip()


def read(path):
    try:
        return open(path).read().strip()
    except OSError:
        return None


def decisions():
    table = [
        # case, installed, encrypted, flag, --decide, --decide-screen
        ("stick", False, None, False, "autologin osyr", "text autologin"),
        ("plain", True, False, False, "password", "graphical"),
        ("plain-flag", True, False, True, "password", "graphical"),
        ("encrypted-first", True, True, False, "autologin osyr", "text autologin"),
        ("encrypted-again", True, True, True, "password", "graphical"),
    ]
    for case, inst, enc, flag, want, screen in table:
        _, env = getty_env("d-" + case, inst, enc, flag)
        check(f"decide-{case}", getty(env, "--decide") == want, getty(env, "--decide"))
        check(f"decide-screen-{case}", getty(env, "--decide-screen") == screen, getty(env, "--decide-screen"))
    _, env = getty_env("d-asked", True, False, cmdline="quiet osyr.login=text")
    check("decide-screen-cmdline-text", getty(env, "--decide-screen") == "text asked", getty(env, "--decide-screen"))
    d, env = getty_env("d-failed", True, False)
    write(os.path.join(d, "greeter-failed"), "greetd-ended-1 0\n")
    check("decide-screen-failed-before", getty(env, "--decide-screen") == "text failed-before")
    for var, name in (("OSYR_GREETD", "greetd"), ("OSYR_CAGE", "cage"), ("OSYR_FOOT", "foot"), ("OSYR_GREETER", "greeter")):
        _, env = getty_env("d-miss-" + name, True, False, missing=(var,))
        check(f"decide-screen-missing-{name}", getty(env, "--decide-screen").startswith("text missing-"),
              getty(env, "--decide-screen"))
    _, env = getty_env("d-nouser", True, False)
    env["OSYR_GREETER_USER"] = "no-such-user-osyr-test"
    check("decide-screen-no-greeter-user", getty(env, "--decide-screen") == "text no-greeter-user")
    _, env = getty_env("d-noconf", True, False, missing=("OSYR_GREETD_CONF",))
    check("decide-screen-no-config", getty(env, "--decide-screen") == "text missing-config")


def fallbacks():
    # the automatic logins never reach greetd: agetty --autologin as before
    for case, inst, enc in (("stick", False, None), ("encrypted-first", True, True)):
        d, env = getty_env("f-" + case, inst, enc)
        getty(env, "tty1", "linux")
        check(f"autologin-unchanged-{case}", read(f"{d}/agetty.args") == "--autologin osyr --noclear tty1 linux"
              and read(f"{d}/greetd.args") is None, (read(f"{d}/agetty.args"), read(f"{d}/greetd.args")))
    d, env = getty_env("f-encrypted-first-flag", True, True)
    getty(env, "tty1", "linux")
    check("encrypted-first-sets-flag", os.path.exists(f"{d}/flag"))

    # shown, then greetd ended (the screen crashed, or greetd did): the text login, with the reason kept
    d, env = getty_env("f-ended", True, False, greetd="ready-then-exit")
    t0 = time.monotonic()
    getty(env, "tty1", "linux")
    check("greetd-started-with-config", read(f"{d}/greetd.args") == f"--config {d}/osyr.toml", read(f"{d}/greetd.args"))
    check("ended-falls-back-to-agetty", read(f"{d}/agetty.args") == fallback_args(d), read(f"{d}/agetty.args"))
    check("ended-message-for-agetty", read(f"{d}/login-issue") == "OSYR: the login screen is not available (greetd-ended-1); log in here.",
          read(f"{d}/login-issue"))
    check("ended-reason-kept", (read(f"{d}/greeter-failed") or "").startswith("greetd-ended-1 "), read(f"{d}/greeter-failed"))
    check("ended-user-file", read(f"{d}/login-user") == "osyr", read(f"{d}/login-user"))
    log = read(f"{d}/log") or ""
    check("ended-traced", "login screen shown" in log and "text login on tty1: greetd-ended-1" in log, log)
    check("ended-quick", time.monotonic() - t0 < 20)
    # the next login at the same start: straight to the text login, greetd not tried again
    os.unlink(f"{d}/greetd.args")
    os.unlink(f"{d}/agetty.args")
    getty(env, "tty1", "linux")
    check("after-failure-text-directly", read(f"{d}/agetty.args") == "--noclear tty1 linux"
          and read(f"{d}/greetd.args") is None, (read(f"{d}/agetty.args"), read(f"{d}/greetd.args")))
    check("after-failure-traced", "text login on tty1: failed-before" in (read(f"{d}/log") or ""))

    # greetd that cannot start the screen at all
    d, env = getty_env("f-at-once", True, False, greetd="exit-at-once")
    getty(env, "tty1", "linux")
    check("greetd-fails-agetty", read(f"{d}/agetty.args") == fallback_args(d)
          and (read(f"{d}/greeter-failed") or "").startswith("greetd-ended-1"), read(f"{d}/greeter-failed"))

    # the screen never shows (a compositor stuck on a black screen): stopped after the timeout
    d, env = getty_env("f-timeout", True, False, greetd="never-ready")
    t0 = time.monotonic()
    getty(env, "tty1", "linux")
    secs = time.monotonic() - t0
    check("timeout-falls-back", read(f"{d}/agetty.args") == fallback_args(d)
          and (read(f"{d}/greeter-failed") or "").startswith("screen-not-shown"), read(f"{d}/greeter-failed"))
    check("timeout-bounded", secs < 15, f"{secs:.1f}s")
    check("timeout-traced", "did not show in 3s" in (read(f"{d}/log") or ""), read(f"{d}/log"))

    # no graphics card after the wait: greetd not even started
    d, env = getty_env("f-nogpu", True, False, gpu=False)
    getty(env, "tty1", "linux")
    check("no-gpu-text", read(f"{d}/agetty.args") == fallback_args(d) and read(f"{d}/greetd.args") is None
          and (read(f"{d}/greeter-failed") or "").startswith("no-graphics-card"), read(f"{d}/greeter-failed"))
    check("no-gpu-waited-traced", "waiting for the graphics card" in (read(f"{d}/log") or ""))

    # asked on the kernel's line: text, and nothing marked as failed
    d, env = getty_env("f-asked", True, False, cmdline="osyr.login=text")
    getty(env, "tty1", "linux")
    check("asked-text", read(f"{d}/agetty.args") == "--noclear tty1 linux" and read(f"{d}/greetd.args") is None
          and read(f"{d}/greeter-failed") is None)

    # the drop-in still points getty@tty1 at osyr-getty (the recovery entry uses rescue.target: no getty involved)
    dropin = overlay("etc/systemd/system/getty@tty1.service.d/autologin.conf")
    check("dropin-runs-osyr-getty", "ExecStart=-/usr/lib/osyr/osyr-getty %I $TERM" in dropin)
    grub = open(os.path.join(ROOT, "board", "osyr", "grub.cfg")).read()
    check("recovery-entry-kept", "systemd.unit=rescue.target" in grub)
    src = open(GETTY).read()
    check("getty-no-pattern-kill", "pkill" not in src and "killall" not in src)


# --- The mirror ------------------------------------------------------------------------------------------------

def watchdog():
    # simpledrm only (EFI firmware's framebuffer), no real driver within the wait: used after the wait, said so
    d, env = getty_env("g-simpledrm", True, False, gpu=False, drivers={"card0": "simple-framebuffer"})
    getty(env, "tty1", "linux")
    log = read(f"{d}/log") or ""
    check("simpledrm-waited-then-used", "waiting for the graphics card" in log and "simple framebuffer" in log
          and read(f"{d}/greetd.args") is not None, log)
    # simpledrm and the real driver's card: no wait
    d, env = getty_env("g-real", True, False, gpu=False, drivers={"card0": "simple-framebuffer", "card1": "amdgpu"})
    getty(env, "tty1", "linux")
    log = read(f"{d}/log") or ""
    check("real-card-no-wait", "waiting for the graphics card" not in log and read(f"{d}/greetd.args") is not None, log)
    # the person's home read from the passwd file (the image has no getent)
    d, env = getty_env("g-home-of", True, False)
    env["OSYR_PASSWD"] = write(os.path.join(d, "passwd"), "root:x:0:0:root:/root:/bin/sh\n"
                               "osyrx:x:1001:1001::/home/osyrx:/bin/sh\nosyr:x:1000:1000::/home/osyr:/bin/sh\n")
    check("home-of-from-passwd", getty(env, "--home") == "/home/osyr", getty(env, "--home"))
    # the home closed to other users before the screen starts
    d, env = getty_env("g-home", True, False)
    getty(env, "tty1", "linux")
    check("home-closed-700", stat.S_IMODE(os.stat(f"{d}/home-osyr").st_mode) == 0o700
          and "closed to other users" in (read(f"{d}/log") or ""), oct(os.stat(f"{d}/home-osyr").st_mode))
    # OSYR's own folders in the home closed too (a second lock), by name and with no link followed
    if os.geteuid() != 0:
        d, env = getty_env("g-own-folders", True, False)
        home = f"{d}/home-osyr"
        for rel in (".config/osyr", ".local/share/osyr", ".local/state/osyr"):
            os.makedirs(os.path.join(home, rel))
            os.chmod(os.path.join(home, rel), 0o755)
        os.makedirs(f"{d}/elsewhere")
        os.chmod(f"{d}/elsewhere", 0o755)
        os.rmdir(os.path.join(home, ".local/state/osyr"))
        os.symlink(f"{d}/elsewhere", os.path.join(home, ".local/state/osyr"))   # a link in the place of a folder
        env["OSYR_OWNFOLDERS"] = os.path.join(LIB, "osyr", "ownfolders.py")
        getty(env, "tty1", "linux")
        modes = {rel: stat.S_IMODE(os.stat(os.path.join(home, rel)).st_mode) for rel in (".config/osyr", ".local/share/osyr")}
        check("own-folders-closed-700", set(modes.values()) == {0o700} and "OSYR's folders closed" in (read(f"{d}/log") or ""),
              f"{modes} {read(d + '/log')}")
        check("own-folders-link-not-followed", stat.S_IMODE(os.stat(f"{d}/elsewhere").st_mode) == 0o755,
              oct(os.stat(f"{d}/elsewhere").st_mode))
    # shown, then the screen stops answering (its heartbeat stale): greetd stopped, the text login with the reason
    d, env = getty_env("g-hang", True, False, greetd="ready-then-hang")
    t0 = time.monotonic()
    getty(env, "tty1", "linux")
    secs = time.monotonic() - t0
    check("stale-heartbeat-text-login", read(f"{d}/agetty.args") == fallback_args(d)
          and (read(f"{d}/greeter-failed") or "").startswith("screen-stopped"), read(f"{d}/greeter-failed"))
    check("stale-heartbeat-bounded", secs < 20, f"{secs:.1f}s")
    check("stale-heartbeat-traced", "stopped answering" in (read(f"{d}/log") or ""), read(f"{d}/log"))
    # a login accepted (session marker): an old heartbeat is not a stuck screen
    d, env = getty_env("g-session", True, False, greetd="session-then-exit")
    getty(env, "tty1", "linux")
    check("session-not-stale", (read(f"{d}/greeter-failed") or "").startswith("greetd-ended-1")
          and "stopped answering" not in (read(f"{d}/log") or ""), (read(f"{d}/greeter-failed"), read(f"{d}/log")))


def bpf_verdict(program, nr, args=(), arch=login.ARCH_X86_64):
    """The verdict of a classic BPF program for one call (a small interpreter, as tests/seccomp_cases.py)."""
    data = struct.pack("<IIQ6Q", nr, arch, 0, *(list(args) + [0] * 6)[:6])
    insns = [struct.unpack_from("<HBBI", program, i) for i in range(0, len(program), 8)]
    a, pc = 0, 0
    while True:
        code, jt, jf, k = insns[pc]
        pc += 1
        if code == 0x20:
            a = struct.unpack_from("<I", data, k)[0]
        elif code == 0x15:
            pc += jt if a == k else jf
        elif code == 0x35:
            pc += jt if a >= k else jf
        elif code == 0x06:
            return k
        else:
            raise ValueError(code)


def hardening():
    prog = login.socket_filter()
    ok, eaf, nosys = login.SECCOMP_ALLOW, login.SECCOMP_ERRNO | 97, login.SECCOMP_ERRNO | 38
    check("filter-unix", bpf_verdict(prog, 41, (1, 1, 0)) == ok)
    check("filter-netlink", bpf_verdict(prog, 41, (16, 3, 16)) == ok)
    check("filter-inet-refused", bpf_verdict(prog, 41, (2, 1, 0)) == eaf and bpf_verdict(prog, 41, (10, 2, 0)) == eaf)
    check("filter-packet-refused", bpf_verdict(prog, 41, (17, 3, 0)) == eaf)
    check("filter-high-bits-ignored", bpf_verdict(prog, 41, (1 | (1 << 32), 1, 0)) == ok)
    check("filter-io-uring-refused", bpf_verdict(prog, 425) == nosys)
    check("filter-x32-refused", bpf_verdict(prog, 0x40000000 + 41, (2,)) == nosys)
    check("filter-other-arch-refused", bpf_verdict(prog, 41, (2,), arch=0x40000003) == nosys)
    check("filter-others-allowed", all(bpf_verdict(prog, n) == ok for n in (0, 1, 2, 42, 53, 59, 257)))
    # applied for real in a child: Unix and netlink sockets open, IP ones do not, and the children inherit it
    code = ("import socket,subprocess,sys; sys.path.insert(0, sys.argv[1]); from osyr import login; login.restrict_sockets()\n"
            "out=[]\n"
            "for fam,typ in ((socket.AF_UNIX,socket.SOCK_STREAM),(socket.AF_NETLINK,socket.SOCK_RAW),"
            "(socket.AF_INET,socket.SOCK_STREAM),(socket.AF_INET6,socket.SOCK_DGRAM)):\n"
            "    try: socket.socket(fam,typ).close(); out.append('ok')\n"
            "    except OSError as e: out.append(str(e.errno))\n"
            "c=subprocess.run([sys.executable,'-c','import socket\\ntry: socket.socket(socket.AF_INET)\\nexcept OSError as e: print(e.errno)'],"
            "capture_output=True,text=True).stdout.strip()\n"
            "print(' '.join(out), c)")
    p = subprocess.run([sys.executable, "-I", "-c", code, LIB], capture_output=True, text=True, timeout=60)
    check("filter-live", p.stdout.strip() == "ok ok 97 97 97", (p.stdout, p.stderr[-300:]))

    # the lock after wrong passwords: the same in both stacks, with the person's language
    def body(text):
        return [ln.split() for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
    for name in ("login", "greetd"):
        b = body(overlay(f"etc/pam.d/{name}"))
        auth = [ln for ln in b if ln[0] == "auth"]
        check(f"faillock-{name}", [ln[-1] if ln[-1].startswith("/") else " ".join(ln[next(i for i, w in enumerate(ln) if w.endswith(".so")):])
                                  for ln in auth] == [
            "pam_faillock.so preauth", "/usr/lib/osyr/osyr-login-locked", "pam_unix.so", "pam_faillock.so authfail",
            "pam_faillock.so authsucc"] and auth[0][1] == "[success=1" and auth[1][1] == "[default=die]"
            and ["account", "required", "pam_faillock.so"] in b, auth)
    conf = dict(ln.split(" = ") for ln in overlay("etc/security/faillock.conf").splitlines() if " = " in ln)
    check("faillock-settings", conf.get("deny") == "10" and conf.get("unlock_time") == "300"
          and "even_deny_root" not in overlay("etc/security/faillock.conf").replace("even_deny_root is off", ""), conf)
    check("locked-words-all", all(login.WORDS[lang].get("locked", "").count("5") == 1 for lang in login.LANGS))
    helper = os.path.join(LIB, "osyr-login-locked")
    p = subprocess.run([helper], capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, OSYR_LOGIN_MIRROR=os.path.join(TMP, "no-mirror")))
    check("locked-helper", p.returncode == 1 and p.stdout.strip() in [login.WORDS[x]["locked"] for x in login.LANGS],
          (p.returncode, p.stdout, p.stderr[-200:]))
    g = FakeGreetd(script=lambda r: (
        {"type": "auth_message", "auth_message_type": "info", "auth_message": login.WORDS["de"]["locked"]}
        if r["type"] == "create_session" else
        {"type": "error", "error_type": "auth_error", "description": "pam_authenticate: AUTH_ERR"}
        if r["type"] == "post_auth_message_response" else {"type": "success"}))
    s = new_screen(g, "de")
    s.key("x")
    check("locked-shown-alone", s.submit() is False and s.message == login.WORDS["de"]["locked"] and s.failures == 0,
          (s.message, s.failures))

    # the card went away under a shown screen: started again; anything else after it showed: not
    check("device-lost-cards", greeter.device_lost(["card0"], ["card1"], ""))
    check("device-lost-log", greeter.device_lost(["card0"], ["card0"], "[backend/drm] drmModeAtomicCommit failed"))
    check("device-not-lost", not greeter.device_lost(["card1"], ["card1"], "foot: exited with 1"))
    # the screen's heartbeat and the session marker
    mk = os.path.join(TMP, "marker")
    greeter.mark(mk)
    check("marker-written", read(mk) == str(os.getpid()))
    check("heartbeat-short", 0 < greeter.HEARTBEAT <= 10 and greeter.HEARTBEAT * 6 <= 60)

    # the screen's user: devices, leftovers
    sl = overlay("etc/systemd/system/user-970.slice.d/osyr-greeter.conf")
    check("slice-devices", "DevicePolicy=closed" in sl and "DeviceAllow=char-drm rw" in sl and "IPAddressDeny=any" in sl)
    lg = overlay("etc/systemd/logind.conf.d/osyr-greeter.conf")
    check("leftovers-ended", "KillUserProcesses=yes" in lg and "KillOnlyUsers=osyr-greeter" in lg)
    vm = open(os.path.join(ROOT, "tests", "vm-checks.sh")).read()
    check("vm-no-home-permission-denied", '*"Permission denied"*' in vm)


def mirror():
    t = login.mirror_text("light", "orange", "ca", "latam")
    st = login.parse_mirror(t)
    check("mirror-roundtrip", st == {"theme": "light", "accent": "orange", "lang": "ca", "keyboard": "latam"}, st)
    for bad in (("pink-ish", "blue", "es", ""), ("dark", "red", "es", ""), ("dark", "blue", "xx", ""),
                ("dark", "blue", "es", "us;rm"), ("dark", "blue", "es", "US")):
        try:
            login.mirror_text(*bad)
            check(f"mirror-refuses-{bad}", False)
        except ValueError:
            check(f"mirror-refuses-{bad}", True)
    st = login.parse_mirror("THEME=light; rm -rf /\nACCENT=#ff0000\nLANG=../../x\nKEYBOARD=us us\nTHEME=x\n")
    check("mirror-strict", st == login.DEFAULT, st)
    check("mirror-last-wins", login.parse_mirror("THEME=dark\nTHEME=classic\n")["theme"] == "classic")
    p = write(os.path.join(TMP, "m", "look.conf"), t)
    st, why = login.read_mirror(p, need_root=False)
    check("mirror-read", why == "ok" and st["accent"] == "orange", (st, why))
    st, why = login.read_mirror(p)       # this file is ours, not root's
    check("mirror-not-root-refused", why == "not-root-owned" and st == login.DEFAULT, why)
    os.chmod(p, 0o666)
    check("mirror-world-writable-refused", login.read_mirror(p, need_root=True)[1] == "not-root-owned")
    link = os.path.join(TMP, "m", "link.conf")
    os.symlink(p, link)
    check("mirror-symlink-refused", login.read_mirror(link, need_root=False)[1].startswith("unreadable"))
    fifo = os.path.join(TMP, "m", "fifo")
    os.mkfifo(fifo)
    check("mirror-fifo-refused", login.read_mirror(fifo, need_root=False)[1] == "not-a-file")
    big = write(os.path.join(TMP, "m", "big"), "THEME=light\n" * 1000)
    check("mirror-too-big", login.read_mirror(big, need_root=False)[1] == "too-big")
    check("mirror-missing", login.read_mirror(os.path.join(TMP, "m", "none"))[1] == "missing")
    lc = write(os.path.join(TMP, "m", "locale.conf"), "LANG=de_DE.UTF-8\n")
    check("system-language", login.system_language(lc) == "de")
    check("system-language-default", login.system_language(os.path.join(TMP, "none")) == "en")
    vc = write(os.path.join(TMP, "m", "vconsole.conf"), "KEYMAP=la-latin1\n")
    check("console-keyboard", login.console_keyboard(vc) == "latam")
    check("console-keyboard-unknown", login.console_keyboard(write(os.path.join(TMP, "m", "vc2"), "KEYMAP=dvorak\n")) == "")
    st, why = login.screen_look(os.path.join(TMP, "m", "none"), lc, vc)
    check("first-start-like-console", why == "missing" and st["lang"] == "de" and st["keyboard"] == "latam"
          and st["theme"] == "dark", st)
    from osyr import image
    check("mirror-carried-by-updates", "var/lib/osyr/login-look.conf" in image.COPY_FILES)

    # osyr-settings-root login-look (as a test, not root: the path given, the journal line recorded)
    helper = os.path.join(LIB, "osyr-settings-root")
    m = os.path.join(TMP, "m", "var", "login-look.conf")
    slog = os.path.join(TMP, "m", "settings.log")
    env = dict(os.environ, OSYR_LOGIN_MIRROR=m, OSYR_SETTINGS_LOG=slog)

    def run(*words):
        p = subprocess.run([sys.executable, helper, "login-look", *words], env=env, capture_output=True, text=True,
                           timeout=30)
        return json.loads(p.stdout.strip().splitlines()[-1])
    r = run("classic", "teal", "pt", "-")
    check("helper-writes", r.get("ok") and r.get("changed") and read(m) is not None
          and login.parse_mirror(open(m).read()) == {"theme": "classic", "accent": "teal", "lang": "pt", "keyboard": ""}, r)
    check("helper-mode-0644", stat.S_IMODE(os.stat(m).st_mode) == 0o644, oct(os.stat(m).st_mode))
    check("helper-no-temp-left", os.listdir(os.path.dirname(m)) == ["login-look.conf"], os.listdir(os.path.dirname(m)))
    check("helper-journal", "login screen look: classic teal pt -" in open(slog).read())
    check("helper-unchanged", run("classic", "teal", "pt", "-").get("changed") is False)
    for bad in (("dark", "red", "es", "-"), ("dark", "blue", "es", "../x"), ("x", "blue", "es", "-")):
        r = run(*bad)
        check(f"helper-refuses-{bad[0]}-{bad[1]}-{bad[3]}", r.get("ok") is False and r.get("code") == "LOGIN_LOOK_BAD", r)
    p = subprocess.run([sys.executable, helper, "login-look", "dark"], env=env, capture_output=True, text=True)
    check("helper-usage", '"USAGE"' in p.stdout, p.stdout)
    hl = importlib.machinery.SourceFileLoader("osyr_settings_root", helper)
    hm = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_settings_root", hl))
    hl.exec_module(hm)
    check("helper-lists-equal-login", hm.LOGIN_THEMES == login.THEMES and hm.LOGIN_ACCENTS == tuple(theme.ACCENTS)
          and hm.LOGIN_LANGS == login.LANGS and hm.LOGIN_MIRROR == login.MIRROR
          and hm.LOGIN_KEYBOARD.pattern == login.KEYBOARD.pattern)
    check("helper-text-equal-login", hm.login_mirror_text("light", "teal", "ca", "es") ==
          login.mirror_text("light", "teal", "ca", "es"))
    rule = overlay("etc/sudoers.d/zz-osyr-settings")
    check("sudoers-login-look", "/usr/lib/osyr/osyr-settings-root login-look *" in rule)

    # the person's side: sudo -n with the four words, traced in tools.log
    os.environ["OSYR_LOGIN_MIRROR"] = os.path.join(TMP, "m", "none.conf")
    code = login.sync("test")
    words = open(SUDO_LOG).read().split() if os.path.exists(SUDO_LOG) else []
    check("sync-calls-helper", code == "OK" and words[:2] == ["-n", login.HELPER] and words[2] == "login-look"
          and words[3] == "dark" and words[4] == "blue" and words[5] in LANGS and len(words) == 7, (code, words))
    tl = os.path.join(HOME, ".state", "osyr", "tools.log")
    lines = [json.loads(x) for x in open(tl)] if os.path.exists(tl) else []
    check("sync-traced", any(x.get("tool") == "login-look" and x.get("event") == "ok" for x in lines), lines[-2:])
    check("sync-later-off-in-tests", login.sync_later("theme") is False)


# --- greetd's socket ---------------------------------------------------------------------------------------------

class FakeGreetd:
    """A greetd that knows one password; records every request (to check none leaks where it should not)."""

    def __init__(self, password="right horse", script=None):
        self.path = os.path.join(TMP, f"greetd-{id(self)}.sock")
        self.password, self.script, self.requests = password, script, []
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(self.path)
        self.srv.listen(4)
        threading.Thread(target=self.serve, daemon=True).start()

    def answer(self, req):
        t = req.get("type")
        if self.script:
            return self.script(req)
        if t == "create_session":
            return {"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password: "}
        if t == "post_auth_message_response":
            if req.get("response") == self.password:
                return {"type": "success"}
            return {"type": "error", "error_type": "auth_error", "description": "pam_authenticate: AUTH_ERR"}
        if t in ("start_session", "cancel_session"):
            return {"type": "success"}
        return {"type": "error", "error_type": "error", "description": "unknown"}

    def serve(self):
        while True:
            try:
                c, _ = self.srv.accept()
            except OSError:
                return
            with c:
                while True:
                    h = c.recv(4)
                    if len(h) < 4:
                        break
                    (n,) = struct.unpack("=I", h)
                    data = b""
                    while len(data) < n:
                        data += c.recv(n - len(data))
                    req = json.loads(data)
                    self.requests.append(req)
                    ans = self.answer(req)
                    if ans == "close":
                        break
                    if ans == "huge":
                        c.sendall(struct.pack("=I", 1 << 30))
                        break
                    out = json.dumps(ans).encode()
                    c.sendall(struct.pack("=I", len(out)) + out)


def ipc():
    g = FakeGreetd()
    c = login.Greetd(g.path)
    out = login.login(c, "osyr", "right horse", ["/bin/bash", "-l"])
    c.close()
    check("ipc-ok", out == ("ok", None), out)
    check("ipc-requests", [r["type"] for r in g.requests] == ["create_session", "post_auth_message_response",
                                                              "start_session"], g.requests)
    check("ipc-session-command", g.requests[-1] == {"type": "start_session", "cmd": ["/bin/bash", "-l"], "env": []})
    g.requests.clear()
    c = login.Greetd(g.path)
    out = login.login(c, "osyr", "wrong", ["/bin/bash", "-l"])
    c.close()
    check("ipc-wrong", out == ("wrong", None), out)
    check("ipc-wrong-cancels", g.requests[-1]["type"] == "cancel_session", g.requests)

    def info_then_secret(req):
        t = req["type"]
        if t == "create_session":
            return {"type": "auth_message", "auth_message_type": "info", "auth_message": "Last login: never"}
        if t == "post_auth_message_response" and req["response"] is None:
            return {"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password: "}
        return {"type": "success"}
    g2 = FakeGreetd(script=info_then_secret)
    notes = []
    c = login.Greetd(g2.path)
    check("ipc-info-message", login.login(c, "osyr", "pw", ["x"], notes) == ("ok", None) and notes == ["Last login: never"],
          notes)
    c.close()

    def visible(req):
        if req["type"] == "create_session":
            return {"type": "auth_message", "auth_message_type": "visible", "auth_message": "Token:"}
        return {"type": "success"}
    g3 = FakeGreetd(script=visible)
    c = login.Greetd(g3.path)
    out = login.login(c, "osyr", "pw", ["x"])
    c.close()
    check("ipc-visible-question-refused", out[0] == "error" and g3.requests[-1]["type"] == "cancel_session", out)

    def expired(req):
        if req["type"] == "create_session":
            return {"type": "auth_message", "auth_message_type": "secret", "auth_message": "Password: "}
        if req["type"] == "post_auth_message_response":
            return {"type": "auth_message", "auth_message_type": "secret", "auth_message": "New password: "}
        return {"type": "success"}
    g4 = FakeGreetd(script=expired)
    c = login.Greetd(g4.path)
    out = login.login(c, "osyr", "pw", ["x"])
    c.close()
    check("ipc-second-secret-refused", out[0] == "error" and sum(r["type"] == "post_auth_message_response"
                                                                 for r in g4.requests) == 1, out)

    g5 = FakeGreetd(script=lambda r: {"type": "error", "error_type": "error", "description": "user not found"})
    c = login.Greetd(g5.path)
    check("ipc-error-text", login.login(c, "osyr", "pw", ["x"]) == ("error", "user not found"))
    c.close()
    for name, script in (("closed", lambda r: "close"), ("huge", lambda r: "huge"),
                         ("odd", lambda r: {"type": "surprise"})):
        g6 = FakeGreetd(script=script)
        c = login.Greetd(g6.path)
        try:
            login.login(c, "osyr", "pw", ["x"])
            check(f"ipc-{name}-raises", False)
        except login.IpcError:
            check(f"ipc-{name}-raises", True)
        c.close()
    try:
        login.Greetd(os.path.join(TMP, "no.sock"))
        check("ipc-no-socket", False)
    except login.IpcError:
        check("ipc-no-socket", True)
    try:
        login.Greetd(None)
        check("ipc-no-env", False)
    except login.IpcError:
        check("ipc-no-env", True)


# --- The screen ----------------------------------------------------------------------------------------------------

def new_screen(g, lang="en", theme_name="dark"):
    look = login.parse_mirror(f"THEME={theme_name}\nACCENT=blue\nLANG={lang}\n")
    s = greeter.Screen(look, "osyr", lambda: login.Greetd(g.path), ["/bin/bash", "-l"], out=io.StringIO())
    s.size = (40, 120, 10, 20)
    s.geometry = lambda: (40, 120, 10, 20)
    return s


def screen():
    g = FakeGreetd(password="pässwörd 9")
    s = new_screen(g)
    for ch in "pässwörd":
        s.key(ch)
    s.draw_field()
    out = s.out.getvalue()
    check("asterisk-per-char", "********" in out and "*********" not in out, out[-80:])
    check("field-no-password", "pässwörd" not in out)
    s.key("\x7f")
    s.out = io.StringIO()
    s.draw_field()
    check("backspace-removes-one", s.password == "pässwör" and "*******" in s.out.getvalue()
          and "********" not in s.out.getvalue(), s.out.getvalue()[-60:])
    s.key("\x08")
    check("ctrl-h-backspace", s.password == "pässwö")
    s.key("\x15")
    check("ctrl-u-clears", s.password == "")
    check("masked-counts", [login.masked("x" * n, 32) for n in (0, 1, 5, 32)] == ["", "*", "*****", "*" * 32])
    check("masked-long", login.masked("x" * 40, 32) == "…" + "*" * 31 and len(login.masked("x" * 40, 32)) == 32)
    check("control-keys-ignored", s.key("\x03") is None and s.key("\x1b") is None and s.password == "")
    check("enter-submits", s.key("\r") == "submit")

    # empty: a message, greetd not asked
    n = len(g.requests)
    check("empty-not-sent", s.submit() is False and len(g.requests) == n and s.message == login.words("en")["empty"])
    # wrong: message, counted, field emptied; the password in no log line
    LOGGED.clear()
    for ch in "nope nope":
        s.key(ch)
    check("wrong-refused", s.submit() is False and s.failures == 1 and s.password == "" and s.kind == "error"
          and s.message.startswith(login.words("en")["wrong"]), (s.message, s.failures))
    for ch in "pässwörd 9":
        s.key(ch)
    check("right-accepted", s.submit() is True and s.message == login.words("en")["starting"], s.message)
    check("password-never-logged", not any("nope" in m or "pässwörd" in m for m in LOGGED), LOGGED)
    check("logged-steps", any("wrong password (try 1" in m for m in LOGGED) and any("login accepted" in m for m in LOGGED),
          LOGGED)
    # greetd gone: the error shown, never swallowed
    s2 = new_screen(FakeGreetd())
    s2.ipc_factory = lambda: login.Greetd(os.path.join(TMP, "gone.sock"))
    s2.key("x")
    check("greetd-gone-shown", s2.submit() is False and s2.kind == "error" and "greetd" in s2.message, s2.message)
    # rate limit on top of PAM's
    check("backoff", [login.backoff(n) for n in range(1, 10)] == [0, 0, 5, 10, 15, 20, 25, 30, 30])
    # a full draw: name, label, footer; the picture's sixel
    s3 = new_screen(FakeGreetd(), "es", "light")
    s3.draw_all()
    out = s3.out.getvalue()
    check("draw-name-label", "osyr" in out and "Contraseña" in out and "\x1bPq" not in out and "\x1bP0;1;0q" in out,
          out[:200])
    check("draw-version-footer", "OSYR" in out)


def words():
    keys = set(login.WORDS["en"])
    for lang in LANGS:
        w = login.WORDS.get(lang, {})
        check(f"words-{lang}-complete", set(w) == keys and all(isinstance(v, str) and v.strip() for v in w.values()),
              keys ^ set(w))
        check(f"words-{lang}-placeholders", "{n}" in w.get("wait", "") and "{why}" in w.get("failed", ""))
        if lang != "en":
            check(f"words-{lang}-translated", w.get("wrong") != login.WORDS["en"]["wrong"]
                  and w.get("hint") != login.WORDS["en"]["hint"])
    check("words-unknown-english", login.words("xx") == login.WORDS["en"])
    check("locales-seven", sorted(login.LOCALES) == sorted(LANGS))


def bottom_line():
    ch = write(os.path.join(TMP, "v", "changes.md"), "# Changes\n\n## v0.53.0 — 2026-12-11\n\n- x\n\n## v0.52.0 — 2026-12-10\n")
    bi = write(os.path.join(TMP, "v", "build-info"), "COMMIT=abc\nVERSION=0.52.0\n")
    check("version-from-changes", login.osyr_version(ch, bi) == "OSYR 0.53.0", login.osyr_version(ch, bi))
    none = os.path.join(TMP, "v", "none")
    check("version-from-build-info", login.osyr_version(none, bi) == "OSYR 0.52.0")
    odd = write(os.path.join(TMP, "v", "odd"), "VERSION=3.25.0_alpha20261128\n")
    check("version-not-buildroot-shape", login.osyr_version(none, odd) == "OSYR", login.osyr_version(none, odd))
    osr = write(os.path.join(TMP, "v", "os-release"), 'NAME=Alpine\nVERSION_ID=3.25.0_alpha20261128\n')
    check("version-never-os-release", login.osyr_version(none, osr) == "OSYR")
    real = login.osyr_version(os.path.join(OVERLAY, "usr", "share", "osyr", "changes.md"), none)
    check("version-of-this-tree", real.startswith("OSYR 0.") and real[5:].count(".") == 2, real)
    lt = time.struct_time((2026, 12, 10, 15, 30, 0, 3, 344, 0))       # a Thursday
    want = {"en": "15:30 · Thursday 10 December", "es": "15:30 · jueves, 10 de diciembre",
            "fr": "15:30 · jeudi 10 décembre", "ca": "15:30 · dijous, 10 de desembre",
            "de": "15:30 · Donnerstag, 10. Dezember", "it": "15:30 · giovedì 10 dicembre",
            "pt": "15:30 · quinta-feira, 10 de dezembro"}
    for lang in LANGS:
        check(f"date-{lang}", login.date_text(lang, lt) == want[lang], login.date_text(lang, lt))
        check(f"date-tables-{lang}", len(login.DAYS[lang]) == 7 and len(login.MONTHS[lang]) == 12)
    abr = time.struct_time((2026, 4, 6, 9, 5, 0, 0, 96, 0))
    check("date-ca-apostrophe", login.date_text("ca", abr) == "09:05 · dilluns, 6 d'abril", login.date_text("ca", abr))
    s = new_screen(FakeGreetd(), "de")
    s.version = "OSYR 0.52.0"
    s.draw_footer(force=True)
    out = s.out.getvalue()
    check("footer-german-date", any(d in out for d in login.DAYS["de"]) and any(m in out for m in login.MONTHS["de"])
          and not any(d in out for d in login.DAYS["en"]), out[-200:])
    check("footer-version", "OSYR 0.52.0" in out)
    s.out = io.StringIO()
    s.draw_all()
    out = s.out.getvalue()
    left = (120 - greeter.FIELD) // 2 + 1
    check("label-over-field", f"[{s.layout()['label']};{left}H" in out and f"[{s.layout()['field']};{left}H" in out, left)


def colours():
    for t in login.THEMES:
        for a in theme.ACCENTS:
            c = login.colours(t, a)
            name = f"{t}-{a}"
            check(f"colour-text-{name}", theme.contrast(c["fg"], c["bg"]) >= 7, c)
            check(f"colour-dim-{name}", theme.contrast(c["dim"], c["bg"]) >= 4.5, c)
            check(f"colour-logo-{name}", theme.contrast(c["accent"], c["bg"]) >= 3, c)
            check(f"colour-logo-fill-{name}", theme.contrast(c["accent"], c["fill"]) >= 3, c)
            check(f"colour-error-{name}", theme.contrast(c["error"], c["bg"]) >= 4.5, c)
            check(f"colour-warn-{name}", theme.contrast(c["warn"], c["bg"]) >= 4.5, c)
    check("light-is-ivory", login.colours("light", "blue")["bg"] == "faf9f5"
          and theme.luminance(login.colours("light", "blue")["fg"]) < 0.05)
    check("dark-is-dark", theme.luminance(login.colours("dark", "blue")["bg"]) < 0.02)
    for a in theme.ACCENTS:
        check(f"accent-dark-{a}", login.colours("dark", a)["accent"] == theme.ACCENTS[a][0])
        check(f"accent-light-{a}", login.colours("light", a)["accent"] == theme.ACCENTS[a][1])
    check("contrast-yellow", login.colours("contrast", "pink")["accent"] == "ffff00"
          and login.colours("contrast", "pink")["bg"] == "000000")
    check("classic-green", login.colours("classic", "pink")["accent"] == "00ff66"
          and login.colours("classic", "pink")["fill"] == "001100")
    check("unknown-accent-default", login.colours("dark", "red") == login.colours("dark", "blue"))


def picture():
    mono = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
    if os.path.exists(mono):
        greeter.MONO_FONT = mono
        if not os.path.exists(greeter.UI_FONT):
            greeter.UI_FONT = mono
    for t in login.THEMES:
        look = login.parse_mirror(f"THEME={t}\nACCENT=orange\n")
        img = greeter.logo_image(200, look)
        c = login.colours(t, "orange")
        bg = tuple(int(c["bg"][i:i + 2], 16) for i in (0, 2, 4))
        acc = tuple(int(c["accent"][i:i + 2], 16) for i in (0, 2, 4))
        px = img.load()
        w, h = img.size
        centre = px[w // 2, int(200 * 0.70 * 58 / 116)]          # the dot in the middle
        check(f"logo-{t}-size", img.size[1] == 200 and w > 150, img.size)
        check(f"logo-{t}-corner-background", px[0, 0] == bg, px[0, 0])
        check(f"logo-{t}-dot-accent", max(abs(a - b) for a, b in zip(centre, acc)) < 12, (centre, acc))
        seq = greeter.sixel(img)
        check(f"sixel-{t}", seq.startswith("\x1bP0;1;0q") and seq.endswith("\x1b\\") and '"1;1;' in seq
              and "#0;2;" in seq, seq[:40])
    t0 = time.monotonic()
    greeter.sixel(greeter.logo_image(320, login.DEFAULT))
    check("sixel-fast", time.monotonic() - t0 < 2.0, f"{time.monotonic() - t0:.2f}s")


def lock_picture():
    """The lock screen laid out as the login screen: logo in the accent above, the user's name, the ring's place in
    the middle left empty, the look's ground (white in light), the date in the person's language."""
    from osyr import lockscreen
    from PIL import Image
    mono = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
    lockscreen.FONT = mono
    if not os.path.exists(lockscreen.UI_FONT):
        lockscreen.UI_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    lockscreen.user_name = lambda: "osyr"
    for look, accent in (("dark", "blue"), ("light", "orange"), ("classic", "teal"), ("contrast", "pink")):
        if look == "contrast":
            theme.save({"theme": "dark", "accent": accent})
            from osyr import a11y
            st = a11y.load()
            st["contrast"] = True
            a11y.save(st)
        else:
            theme.save({"theme": look, "accent": accent})
        path = os.path.join(TMP, f"lock-{look}.png")
        lockscreen.render(path, now=1796916600, lang="de", size=(1366, 768, 1.0), network="Wi-Fi: Home")
        im = Image.open(path).convert("RGB")
        c = login.colours(look, accent)
        rgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # noqa: E731
        check(f"lock-{look}-ground", im.getpixel((3, 3)) == rgb(c["bg"]) and im.getpixel((683, 384)) == rgb(c["bg"]),
              (im.getpixel((3, 3)), c["bg"]))
        upper = {im.getpixel((x, y)) for x in range(500, 866, 3) for y in range(0, 300, 3)}
        check(f"lock-{look}-logo-in-accent", rgb(c["accent"]) in upper, c["accent"])
        ring = lockscreen.RING.get(look, lockscreen.RING_DEFAULT)
        band = {im.getpixel((x, y)) for x in range(600, 766) for y in range(384 - ring + 2, 384 + ring - 2)}
        check(f"lock-{look}-ring-place-empty", band == {rgb(c["bg"])}, len(band))
        if look == "contrast":
            st["contrast"] = False
            a11y.save(st)
    theme.save(dict(theme.DEFAULT))
    check("lock-light-ivory", login.colours("light", "blue")["bg"] == "faf9f5" == theme.LOCK_GROUND["light"])
    sw = {}
    for rel in ("etc/swaylock/config", "etc/osyr/theme/swaylock-light.conf", "etc/osyr/theme/swaylock-contrast.conf"):
        sw[rel] = dict(l.split("=", 1) for l in overlay(rel).splitlines() if "=" in l and not l.startswith("#"))
        check(f"lock-ring-size {rel}", int(sw[rel]["indicator-radius"]) + int(sw[rel]["indicator-thickness"])
              == lockscreen.RING_DEFAULT, sw[rel]["indicator-radius"])
    check("lock-light-swaylock-ivory", sw["etc/osyr/theme/swaylock-light.conf"]["color"] == "faf9f5"
          and sw["etc/osyr/theme/swaylock-light.conf"]["inside-color"] == "faf9f5")
    classic = dict(l.split("=", 1) for l in overlay("etc/osyr/theme/swaylock-classic.conf").splitlines()
                   if "=" in l and not l.startswith("#"))
    check("lock-classic-ring", int(classic["indicator-radius"]) + int(classic["indicator-thickness"])
          == lockscreen.RING["classic"])
    t, line, stamp = lockscreen.lines(1796916600, "de")
    check("lock-date-german", any(d in stamp for d in login.DAYS["de"]) and "Dezember" in stamp, stamp)
    t, line, stamp = lockscreen.lines(1796916600, "pt")
    check("lock-date-portuguese", "dezembro" in stamp and "quinta-feira" in stamp, stamp)
    check("lock-security-unchanged", 'swaylock -C "$LOCK_CONF" $LOCK_ACCENT' in overlay("usr/bin/osyr-idle"))


def network():
    msg = login.nl_attr(4, b"wlan0\0") + login.nl_attr(52, b"Home Net")
    a = login.nl_attrs(msg)
    check("nl-attrs", a.get(4) == b"wlan0\0" and a.get(52) == b"Home Net", a)
    check("nl-attrs-truncated", login.nl_attrs(msg[:-3]).get(52) is None)
    check("nl-attrs-garbage", login.nl_attrs(b"\x01\x00\x00") == {})
    hdr = struct.pack("=IHHII", 16 + 4 + len(msg), 30, 0, 1, 0) + struct.pack("=BBH", 5, 1, 0) + msg
    got = list(login.nl_messages(hdr))
    check("nl-messages", len(got) == 1 and login.nl_attrs(got[0][1][4:]).get(52) == b"Home Net", got)
    check("ssid-clean", login.ssid_text(b"Caf\xc3\xa9\x1b[31m\nX") == "Café[31mX")
    check("ssid-max", len(login.ssid_text(b"a" * 60)) == 32)
    check("net-wifi", login.network_label("es", [b"Home Net"], False) == "Wi-Fi: Home Net")
    for lang in LANGS:
        check(f"net-cable-{lang}", login.network_label(lang, [], True) == login.words(lang)["cable"])
        check(f"net-none-{lang}", login.network_label(lang, [], False) == login.words(lang)["nonet"])
    sysnet = os.path.join(TMP, "net")
    for name, typ, carrier, wireless in (("lo", "772", "1", False), ("wlan0", "1", "1", True), ("eth0", "1", "0", False)):
        write(os.path.join(sysnet, name, "type"), typ)
        write(os.path.join(sysnet, name, "carrier"), carrier)
        os.makedirs(os.path.join(sysnet, name, "device"), exist_ok=True)
        if wireless:
            os.makedirs(os.path.join(sysnet, name, "wireless"), exist_ok=True)
    check("cable-unplugged", login.cable_up(sysnet) is False)
    write(os.path.join(sysnet, "eth0", "carrier"), "1")
    check("cable-plugged", login.cable_up(sysnet) is True)
    check("wifi-ssids-no-crash", isinstance(login.wifi_ssids(timeout=1), list))


def caps():
    leds = os.path.join(TMP, "leds")
    write(os.path.join(leds, "input3::capslock", "brightness"), "0\n")
    write(os.path.join(leds, "input3::numlock", "brightness"), "1\n")
    check("caps-off", greeter.caps_lock(leds) is False)
    write(os.path.join(leds, "input5::capslock", "brightness"), "1\n")
    check("caps-on", greeter.caps_lock(leds) is True)
    check("caps-no-leds", greeter.caps_lock(os.path.join(TMP, "none")) is False)
    g = FakeGreetd()
    s = new_screen(g, "de")
    greeter.caps_lock = lambda leds="": True
    s.draw_message()
    check("caps-shown-de", login.words("de")["caps"] in s.out.getvalue())


def files():
    toml = overlay("etc/greetd/osyr.toml")
    check("greetd-vt1", "vt = 1" in toml)
    check("greetd-greeter", 'command = "/usr/lib/osyr/osyr-greeter"' in toml and 'user = "osyr-greeter"' in toml
          and 'service = "greetd-greeter"' in toml)
    check("greetd-no-initial-session", "initial_session" not in toml)
    body = lambda t: [ln.split() for ln in t.splitlines() if ln.strip() and not ln.startswith("#")]  # noqa: E731
    check("pam-greetd-equals-login", body(overlay("etc/pam.d/greetd")) == body(overlay("etc/pam.d/login")))
    g = body(overlay("etc/pam.d/greetd-greeter"))
    check("pam-greeter-only-its-user", g[0] == ["auth", "required", "pam_succeed_if.so", "quiet", "user", "=", "osyr-greeter"]
          and ["account", "required", "pam_succeed_if.so", "quiet", "user", "=", "osyr-greeter"] in g
          and ["password", "required", "pam_deny.so"] in g and not any("nullok" in x for x in sum(g, [])), g)
    users = [ln.split() for ln in open(os.path.join(ROOT, "board", "osyr", "users.txt")) if ln.startswith("osyr-greeter")]
    check("greeter-user", len(users) == 1 and users[0][1] == "970" and users[0][4] == "!" and users[0][5] == "-"
          and users[0][6] == "/bin/false" and users[0][7] == "-", users)
    sl = overlay("etc/systemd/system/user-970.slice.d/osyr-greeter.conf")
    check("greeter-no-ip", "IPAddressDeny=any" in sl)
    check("greeter-run-dir", "d /run/osyr-greeter 0750 osyr-greeter osyr-greeter" in overlay("etc/tmpfiles.d/osyr-greeter.conf"))
    perms = open(os.path.join(ROOT, "board", "osyr", "permissions.txt")).read()
    check("home-private-image", "/home/osyr\td\t700\t1000\t1000" in perms)
    check("home-private-each-start", "z /home/osyr 0700 - - -" in overlay("etc/tmpfiles.d/osyr-greeter.conf"))
    cfg = open(os.path.join(ROOT, "configs", "osyr_x86_64_defconfig")).read()
    check("defconfig", "BR2_PACKAGE_CAGE=y" in cfg and "BR2_PACKAGE_GREETD=y" in cfg)
    mk = open(os.path.join(ROOT, "package", "greetd", "greetd.mk")).read()
    check("greetd-package", "cargo-package" in mk and "GREETD_SUBDIR = greetd" in mk)
    src = open(os.path.join(LIB, "osyr-greeter")).read()
    check("greeter-never-home", "/home" not in src.replace("HOME=RUN", ""), "")
    check("greeter-syslog", "syslog" in src)
    sess = overlay("usr/bin/osyr-session")
    check("session-syncs-look", "/usr/lib/osyr/osyr-login-sync login" in sess and "&" in sess)
    check("foot-ini-fullscreen", "initial-window-mode=fullscreen" in overlay("etc/osyr/greeter/foot.ini"))
    cmd = greeter.foot_command(login.parse_mirror("THEME=light\nACCENT=green\n"))
    check("foot-command-colours", "colors-dark.background=faf9f5" in cmd and cmd[-1] == "--screen", cmd)


decisions()
fallbacks()
watchdog()
hardening()
mirror()
ipc()
screen()
words()
bottom_line()
colours()
picture()
lock_picture()
network()
caps()
files()
print(f"login: {TOTAL - len(FAILED)}/{TOTAL} passed")
sys.exit(1 if FAILED else 0)
