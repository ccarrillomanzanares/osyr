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
import re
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


sys.path.insert(0, os.path.join(ROOT, "tests", "doubles"))
import homekey_fake  # noqa: E402


def accounts(d, people=("osyr",), others=True, group_people=True):
    """passwd and group files: the people (uids 1000, 1001...) in osyr-people, homes under d/home; system accounts
    (and one with a person's uid but not in the group) that must never be listed."""
    pw = ["root:x:0:0:root:/root:/bin/sh", "osyr-greeter:x:970:970::/run/osyr-greeter:/bin/false"]
    for i, n in enumerate(people):
        pw.append(f"{n}:x:{1000 + i}:{1000 + i}::{d}/home/{n}:/bin/bash")
    if others:
        pw.append(f"builder:x:1500:1500::{d}/home/builder:/bin/sh")       # a uid like a person's, not in the group
        pw.append("nobody:x:65534:65534::/:/bin/false")
    gr = ["root:x:0:", "wheel:x:10:" + (people[0] if people else ""), "audio:x:11:builder"]
    gr.append("osyr-people:x:990:" + (",".join(people) if group_people else ""))
    return (write(os.path.join(d, "passwd"), "\n".join(pw) + "\n"), write(os.path.join(d, "group"), "\n".join(gr) + "\n"))


def getty_env(case, installed=None, encrypted=None, greetd="ready-then-exit", gpu=True, cmdline="quiet",
              missing=(), drivers=None, people=("osyr",), group_people=True, info_extra=""):
    d = os.path.join(TMP, "getty", case)
    os.makedirs(d, exist_ok=True)
    info = os.path.join(d, "install.conf")
    if installed:
        write(info, f"ENCRYPTED={'yes' if encrypted else 'no'}\n{info_extra}")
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
        # a login, the session, the logout: the screen shown again (as the greeter's launcher does), then it ends
        "session-then-back": f"mkdir -p {d}/greeter; echo 1 > {ready}; echo 1 > {d}/greeter/session; sleep 5; "
                             f"rm -f {d}/greeter/session; echo 1 > {ready}; sleep 5; exit 1",
        # "Forgot your password?": the screen writes its recover file and ends
        "recover": f"mkdir -p {d}/greeter; echo 1 > {ready}; sleep 1; echo 1 > {d}/greeter/recover; exit 1",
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
    for n in list(people) + ["builder"]:
        os.makedirs(os.path.join(d, "home", n), exist_ok=True)
        os.chmod(os.path.join(d, "home", n), 0o755)
    passwd, group = accounts(d, people, group_people=group_people)
    fake = homekey_fake.HomekeyFake(os.path.join(d, "homekey"))
    env = dict(fake.env(), OSYR_INSTALL_INFO=info, OSYR_FSTAB=fstab, OSYR_AGETTY=agetty, OSYR_GREETD=gd, OSYR_GREETD_CONF=conf, OSYR_GREETER=exe, OSYR_CAGE=exe,
               OSYR_FOOT=exe, OSYR_GREETER_FAILED=os.path.join(d, "greeter-failed"), OSYR_GREETER_READY=ready,
               OSYR_LOGIN_USERS=os.path.join(d, "login-users"), OSYR_CMDLINE=write(os.path.join(d, "cmdline"), cmdline),
               OSYR_DRI=dri, OSYR_GPU_WAIT="1", OSYR_GREETER_TIMEOUT="3", OSYR_GREETER_USER="root",
               OSYR_LOGIN_LOG=os.path.join(d, "log"), OSYR_LOGIN_ISSUE=os.path.join(d, "login-issue"), OSYR_TEST="1",
               OSYR_GREETER_SESSION=os.path.join(d, "greeter", "session"), OSYR_DRM_SYS=drm,
               OSYR_GREETER_STALE="2", OSYR_PASSWD=passwd, OSYR_GROUP=group, OSYR_HOMES=os.path.join(d, "home"),
               OSYR_LIB=LIB, OSYR_HOMEKEY=homekey_fake.PATH, OSYR_GREETER_RECOVER=os.path.join(d, "greeter", "recover"),
               OSYR_RECOVER_INPUT=write(os.path.join(d, "recover-input"), "\n"),
               OSYR_RECOVER_OUTPUT=os.path.join(d, "recover-output"))
    for m in missing:
        env[m] = os.path.join(d, "nothing-here")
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
    # D3: never an automatic login on an installed disk, encrypted /home or not, with 0, 1 or 2 people; the USB stick
    # keeps its one person (osyr) logged in by itself
    two = ("ana", "bob")
    table = [
        # case, installed, encrypted, people, --decide, --decide-screen, --people
        ("stick-0", False, None, (), "autologin osyr", "text autologin", ""),
        ("stick-1", False, None, ("osyr",), "autologin osyr", "text autologin", "osyr"),
        ("stick-2", False, None, two, "autologin osyr", "text autologin", "ana\nbob"),
        ("plain-0", True, False, (), "password", "text no-people", ""),
        ("plain-1", True, False, ("osyr",), "password", "graphical", "osyr"),
        ("plain-2", True, False, two, "password", "graphical", "ana\nbob"),
        ("encrypted-0", True, True, (), "password", "text no-people", ""),
        ("encrypted-1", True, True, ("osyr",), "password", "graphical", "osyr"),
        ("encrypted-2", True, True, two, "password", "graphical", "ana\nbob"),
    ]
    for case, inst, enc, people, want, screen, listed in table:
        d, env = getty_env("d-" + case, inst, enc, people=people)
        check(f"decide-{case}", getty(env, "--decide") == want, getty(env, "--decide"))
        check(f"decide-screen-{case}", getty(env, "--decide-screen") == screen, getty(env, "--decide-screen"))
        check(f"people-{case}", getty(env, "--people") == listed, getty(env, "--people"))
        # a second start at the same boot, or after a logout: still never automatic (the old flag is gone)
        write(os.path.join(d, "autologin-done"), "")
        check(f"decide-again-{case}", getty(env, "--decide") == want)
    # the list: people only (not root, not the screen's user, not a uid-1500 account outside osyr-people), by uid
    d, env = getty_env("d-order", True, False, people=("zoe", "adam", "mia"))
    check("people-by-uid-only-people", getty(env, "--people") == "zoe\nadam\nmia", getty(env, "--people"))
    check("homes-of-people", getty(env, "--home").split() == [f"{d}/home/{n}" for n in ("zoe", "adam", "mia")],
          getty(env, "--home"))
    # accounts that lost the group (an updated machine): the names install.conf gives, if they exist as people
    d, env = getty_env("d-fallback", True, False, people=("osyr",), group_people=False,
                       info_extra="LOGIN_USER=osyr\nADMINS=root,ghost,osyr\n")
    check("people-fallback-install-conf", getty(env, "--people") == "osyr", getty(env, "--people"))
    check("decide-screen-fallback", getty(env, "--decide-screen") == "graphical")
    # the stick's home is osyr's whatever the list says
    d, env = getty_env("d-stick-home", False, None, people=("osyr", "ana"))
    check("stick-home", getty(env, "--home") == f"{d}/home/osyr", getty(env, "--home"))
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
    d, env = getty_env("f-stick", False, None)
    getty(env, "tty1", "linux")
    check("autologin-unchanged-stick", read(f"{d}/agetty.args") == "--autologin osyr --noclear tty1 linux"
          and read(f"{d}/greetd.args") is None, (read(f"{d}/agetty.args"), read(f"{d}/greetd.args")))
    # an encrypted install no longer logs in by itself at the first start: the screen
    d, env = getty_env("f-encrypted-first", True, True)
    getty(env, "tty1", "linux")
    check("encrypted-first-asks", read(f"{d}/greetd.args") is not None
          and "--autologin" not in (read(f"{d}/agetty.args") or ""), (read(f"{d}/agetty.args"), read(f"{d}/greetd.args")))
    # nobody to list on an installed disk: the text login (with a password), never automatic
    d, env = getty_env("f-no-people", True, False, people=())
    getty(env, "tty1", "linux")
    check("no-people-text-login", read(f"{d}/agetty.args") == "--noclear tty1 linux" and read(f"{d}/greetd.args") is None
          and "text login on tty1: no-people" in (read(f"{d}/log") or ""), (read(f"{d}/agetty.args"), read(f"{d}/log")))

    # shown, then greetd ended (the screen crashed, or greetd did): the text login, with the reason kept
    d, env = getty_env("f-ended", True, False, greetd="ready-then-exit")
    t0 = time.monotonic()
    getty(env, "tty1", "linux")
    check("greetd-started-with-config", read(f"{d}/greetd.args") == f"--config {d}/osyr.toml", read(f"{d}/greetd.args"))
    check("ended-falls-back-to-agetty", read(f"{d}/agetty.args") == fallback_args(d), read(f"{d}/agetty.args"))
    check("ended-message-for-agetty", read(f"{d}/login-issue") == "OSYR: the login screen is not available (greetd-ended-1); log in here.",
          read(f"{d}/login-issue"))
    check("ended-reason-kept", (read(f"{d}/greeter-failed") or "").startswith("greetd-ended-1 "), read(f"{d}/greeter-failed"))
    check("ended-users-file", read(f"{d}/login-users") == "osyr"
          and stat.S_IMODE(os.stat(f"{d}/login-users").st_mode) == 0o644, read(f"{d}/login-users"))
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
    # the people's homes read from the passwd file (the image has no getent); only folders right under /home
    d, env = getty_env("g-home-of", True, False)
    env["OSYR_PASSWD"] = write(os.path.join(d, "passwd"), "root:x:0:0:root:/root:/bin/sh\n"
                               "osyrx:x:1001:1001::/home/osyrx:/bin/sh\nosyr:x:1000:1000::/home/osyr:/bin/sh\n")
    env["OSYR_HOMES"] = "/home"
    check("home-of-from-passwd", getty(env, "--home") == "/home/osyr", getty(env, "--home"))
    env["OSYR_PASSWD"] = write(os.path.join(d, "passwd"), "osyr:x:1000:1000::/home/.osyr-state:/bin/sh\n")
    check("home-not-a-dot-folder", getty(env, "--home") == "", getty(env, "--home"))
    env["OSYR_PASSWD"] = write(os.path.join(d, "passwd"), "osyr:x:1000:1000::/home/a/b:/bin/sh\n")
    check("home-not-deeper", getty(env, "--home") == "", getty(env, "--home"))
    # every person's home closed to other users before the screen starts (not another account's)
    d, env = getty_env("g-home", True, False, people=("ana", "bob"))
    getty(env, "tty1", "linux")
    modes = {n: stat.S_IMODE(os.stat(f"{d}/home/{n}").st_mode) for n in ("ana", "bob", "builder")}
    check("homes-closed-700", modes == {"ana": 0o700, "bob": 0o700, "builder": 0o755}
          and "closed to other users" in (read(f"{d}/log") or ""), modes)
    # OSYR's own folders in the home closed too (a second lock), by name and with no link followed
    if os.geteuid() != 0:
        d, env = getty_env("g-own-folders", True, False)
        home = f"{d}/home/osyr"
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
            "pam_faillock.so authsucc", "pam_osyr_home.so stash"] and auth[0][1] == "[success=1" and auth[1][1] == "[default=die]"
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
    # since v0.60 for every person too (E: their homes are locked at logout), root never (logind's default)
    check("leftovers-ended", "KillUserProcesses=yes" in lg and "KillOnlyUsers" not in lg, lg)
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
    check("control-keys-ignored", s.key("\x03") is None and s.key("\x1b[15~") is None and s.password == "")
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



# --- PAM: the order of the lines and every jump, recomputed (docs/MULTIUSER-PLAN.md 2.3.2) -----------------------

def pam_stack(text):
    """{type: [(control, module, args)]} of a PAM file; control is a dict for the [k=v] form, else the word."""
    out = {}
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        typ, rest = ln.split(None, 1)
        if rest.startswith("["):
            ctl, rest = rest[1:].split("]", 1)
            control = dict(kv.split("=") for kv in ctl.split())
        else:
            control, rest = rest.split(None, 1)
        words = rest.split()
        out.setdefault(typ.lstrip("-"), []).append((control, words[0], words[1:]))
    return out


ACTIONS = {"required": {"success": "ok", "default": "bad"}, "requisite": {"success": "ok", "default": "die"},
           "optional": {"success": "ok", "default": "ignore"}, "sufficient": {"success": "done", "default": "ignore"}}


def pam_run(stack, results):
    """A small Linux-PAM: runs one stack; results(i, module, args) gives each module's answer ("success" or an error
    name). Returns (outcome, modules run) with outcome "success" or "fail"."""
    i, ran, failed, ok = 0, [], False, False
    while i < len(stack):
        control, module, args = stack[i]
        r = results(i, module, args)
        ran.append(" ".join([module] + args))
        rules = ACTIONS[control] if isinstance(control, str) else control
        act = rules.get(r, rules.get("default", "bad"))
        if act.isdigit():
            if r == "success":
                ok = True
            i += 1 + int(act)
            continue
        if act == "ok":
            ok = ok or r == "success"
            if r != "success":
                failed = True
        elif act == "bad":
            failed = True
        elif act == "die":
            return "fail", ran
        elif act == "done":
            if not failed:
                return "success", ran
        i += 1
    return ("success" if ok and not failed else "fail"), ran


def pam():
    for name in ("greetd", "login"):
        st = pam_stack(overlay(f"etc/pam.d/{name}"))
        # every numeric jump lands inside its stack, on the line it was written for
        for typ, lines in st.items():
            for i, (control, module, args) in enumerate(lines):
                if isinstance(control, dict):
                    for k, v in control.items():
                        check(f"pam-{name}-{typ}-{i}-{k}-in-stack", not v.isdigit() or i + 1 + int(v) < len(lines),
                              (control, module))
        auth = st["auth"]
        target = lambda lines, i, k="success": lines[i + 1 + int(lines[i][0][k])]  # noqa: E731
        mods = [" ".join([m] + a) for _, m, a in auth]
        check(f"pam-{name}-preauth-jumps-to-unix", target(auth, 0)[1] == "pam_unix.so", target(auth, 0))
        check(f"pam-{name}-unix-jumps-to-authsucc", " ".join([target(auth, 2)[1]] + target(auth, 2)[2])
              == "pam_faillock.so authsucc", target(auth, 2))
        check(f"pam-{name}-stash-after-authsucc", mods.index("pam_osyr_home.so stash") == mods.index("pam_faillock.so authsucc") + 1
              and mods[-1] == "pam_osyr_home.so stash" and auth[-1][0] == "optional", mods)
        acct = [" ".join([m] + a) for _, m, a in st["account"]]
        check(f"pam-{name}-check-after-unix", acct.index("pam_osyr_home.so check") > acct.index("pam_unix.so")
              and st["account"][acct.index("pam_osyr_home.so check")][0] == "required", acct)
        check(f"pam-{name}-people-only", "pam_succeed_if.so quiet user ingroup osyr-people" in acct
              and st["account"][acct.index("pam_succeed_if.so quiet user ingroup osyr-people")][0] == "required", acct)
        sess = [" ".join([m] + a) for _, m, a in st["session"]]
        check(f"pam-{name}-open-after-systemd", sess.index("pam_osyr_home.so open") > sess.index("pam_systemd.so")
              and st["session"][sess.index("pam_osyr_home.so open")][0] == "required", sess)
        pw = st["password"]
        check(f"pam-{name}-password-jump", isinstance(pw[0][0], dict) and pw[0][0].get("default", "").isdigit()
              and target(pw, 0, "default")[1] == "pam_unix.so" and pw[1][1] == "pam_deny.so"
              and pw[0][0].get("success") == "ignore", pw)

        # run the stacks: the password is stashed only for a login that passed faillock and pam_unix
        def auth_results(locked=False, right=True):
            def r(i, module, args):
                if module == "pam_faillock.so" and args == ["preauth"]:
                    return "auth_err" if locked else "success"
                if module == "pam_exec.so":
                    return "auth_err"                        # osyr-login-locked says so and fails
                if module == "pam_unix.so":
                    return "success" if right else "auth_err"
                if module == "pam_faillock.so" and args == ["authfail"]:
                    return "auth_err"
                return "success"
            return r
        out, ran = pam_run(auth, auth_results())
        check(f"pam-{name}-right-password-stashed", out == "success" and "pam_osyr_home.so stash" in ran
              and "pam_faillock.so authfail" not in ran, ran)
        out, ran = pam_run(auth, auth_results(right=False))
        check(f"pam-{name}-wrong-password-not-stashed", out == "fail" and "pam_osyr_home.so stash" not in ran
              and "pam_faillock.so authfail" in ran, ran)
        out, ran = pam_run(auth, auth_results(locked=True))
        check(f"pam-{name}-locked-not-stashed", out == "fail" and "pam_osyr_home.so stash" not in ran
              and "pam_unix.so" not in ran, ran)
        # account: a system account, or a person whose key file is gone, is refused
        def acct_results(person=True, keyfile=True):
            def r(i, module, args):
                if module == "pam_succeed_if.so":
                    return "success" if person else "auth_err"
                if module == "pam_osyr_home.so":
                    return "success" if keyfile else "auth_err"
                return "success"
            return r
        check(f"pam-{name}-account-person", pam_run(st["account"], acct_results())[0] == "success")
        check(f"pam-{name}-account-system-refused", pam_run(st["account"], acct_results(person=False))[0] == "fail")
        check(f"pam-{name}-account-no-keyfile-refused", pam_run(st["account"], acct_results(keyfile=False))[0] == "fail")
        # password: denied for people before pam_unix; another account reaches pam_unix
        def pw_results(person):
            return lambda i, m, a: ("success" if person else "user_unknown") if m == "pam_succeed_if.so" else \
                ("auth_err" if m == "pam_deny.so" else "success")
        out, ran = pam_run(pw, pw_results(True))
        check(f"pam-{name}-password-denied-for-people", out == "fail" and "pam_unix.so" not in ran, ran)
        out, ran = pam_run(pw, pw_results(False))
        check(f"pam-{name}-password-others-unix", out == "success" and "pam_deny.so" not in ran
              and "pam_unix.so" in ran, ran)
    # sudo: never the module (typing a password to sudo must not open a home)
    sudo = pam_stack(overlay("etc/pam.d/sudo"))
    check("pam-sudo-no-module", not any("pam_osyr_home" in m for lines in sudo.values() for _, m, _ in lines), sudo)
    check("pam-sudo-wheel", any(m == "pam_wheel.so" for _, m, _ in sudo["auth"]))
    for f in os.listdir(os.path.join(OVERLAY, "etc", "pam.d")):
        if f not in ("greetd", "login", "osyr-recover"):
            check(f"pam-module-only-in-logins-{f}", "pam_osyr_home" not in overlay(f"etc/pam.d/{f}").replace(
                "Never pam_osyr_home.so here", ""))


# --- The people's list on the screen ----------------------------------------------------------------------------

def people_screen():
    d = os.path.join(TMP, "ps")
    os.makedirs(d, exist_ok=True)
    pw, gr = accounts(d, ("ana", "bob"))
    check("login-users-people-only", login.login_users(os.path.join(d, "none"), pw, gr) == ["ana", "bob"])
    pw0, gr0 = accounts(os.path.join(d, "z"), ())
    f = write(os.path.join(d, "login-users"), "osyr\nBad Name\n../x\nosyr\nana\n")
    check("login-users-file-fallback", login.login_users(f, pw0, gr0) == ["osyr", "ana"], login.login_users(f, pw0, gr0))
    check("login-users-none", login.login_users(os.path.join(d, "none"), pw0, gr0) == [])

    g = FakeGreetd(password="ana's long password")
    look = login.parse_mirror("THEME=dark\nACCENT=blue\nLANG=en\n")
    s = greeter.Screen(look, ["ana", "bob"], lambda: login.Greetd(g.path), greeter.SESSION, out=io.StringIO())
    s.size = (40, 120, 10, 20)
    s.geometry = lambda: (40, 120, 10, 20)
    s.draw_all()
    out = s.out.getvalue()
    check("list-first", s.mode == "list" and "› ana ‹" in out and "bob" in out and login.WORDS["en"]["forgot"] in out
          and login.WORDS["en"]["choose"] in out and login.WORDS["en"]["password"] not in out, out[-300:])
    check("list-typing-ignored", s.key("x") is None and s.password == "" and s.mode == "list")
    check("list-down", s.key("\x1b[B") is None and s.choice == 1)
    check("list-tab", s.key("\t") is None and s.choice == 2)
    check("list-wraps", s.key("\x1bOB") is None and s.choice == 0 and s.key("\x1b[A") is None and s.choice == 2)
    check("list-forgot", s.key("\r") == "recover")
    s.key("\x1b[A")
    check("list-pick-bob", s.key("\r") == "redraw" and s.mode == "password" and s.user == "bob")
    s.out = io.StringIO()
    s.draw_all()
    check("password-for-bob", "bob" in s.out.getvalue() and login.WORDS["en"]["back"] in s.out.getvalue())
    for ch in "not bob's password":
        s.key(ch)
    check("bob-wrong", s.submit() is False and g.requests[0] == {"type": "create_session", "username": "bob"})
    check("esc-back-to-list", s.key("\x1b") == "redraw" and s.mode == "list" and s.choice == 1 and s.password == "")
    s.key("\x1b[A")
    s.key("\r")
    for ch in "ana's long password":
        s.key(ch)
    check("ana-logs-in", s.submit() is True and g.requests[-1] == {"type": "start_session",
                                                                     "cmd": ["/usr/bin/osyr-session", "--login"],
                                                                     "env": []}, g.requests[-1])
    # one person: straight to the password; Esc reaches the list (and the recovery)
    s1 = new_screen(FakeGreetd())
    check("one-person-password", s1.mode == "password" and s1.user == "osyr")
    check("one-person-esc", s1.key("\x1b") == "redraw" and s1.mode == "list" and s1.items()[-1] == login.WORDS["en"]["forgot"])
    # many people: the list scrolls to keep the choice in sight
    many = [f"p{i}" for i in range(20)]
    sm = greeter.Screen(look, many, lambda: None, greeter.SESSION, out=io.StringIO())
    sm.size = (40, 120, 10, 20)
    for _ in range(15):
        sm.key("\x1b[B")
    top, first, shown = sm.list_rows()
    check("list-scrolls", first <= sm.choice < first + shown and first > 0, (first, shown, sm.choice))
    # the list read again while the screen is up (a person added or removed with osyr people)
    gl = FakeGreetd()
    sl = greeter.Screen(look, ["ana", "bob"], lambda: login.Greetd(gl.path), greeter.SESSION, out=io.StringIO())
    sl.size = (40, 120, 10, 20)
    sl.geometry = lambda: (40, 120, 10, 20)
    sl.key("\x1b[B")                                  # bob chosen
    check("refresh-same-nothing", sl.refresh_users(["ana", "bob"]) is False and sl.choice == 1)
    check("refresh-added", sl.refresh_users(["ana", "bob", "cara"]) is True and sl.users == ["ana", "bob", "cara"]
          and sl.items()[sl.choice] == "bob" and sl.mode == "list")
    sl.out = io.StringIO()
    sl.draw_all()
    check("refresh-added-shown", "cara" in sl.out.getvalue() and "› bob ‹" in sl.out.getvalue())
    check("refresh-removed-other", sl.refresh_users(["bob", "cara"]) is True and sl.items()[sl.choice] == "bob")
    check("refresh-removed-chosen", sl.refresh_users(["cara"]) is True and sl.users == ["cara"] and sl.choice == 0)
    sl.choice = 1                                      # on "Forgot your password?"
    sl.refresh_users(["cara", "dan"])
    check("refresh-keeps-forgot", sl.items()[sl.choice] == login.WORDS["en"]["forgot"])
    check("refresh-empty-keeps-list", sl.refresh_users([]) is False and sl.refresh_users(None) is False
          and sl.users == ["cara", "dan"])
    sl.key("\x1b[A")
    sl.key("\x1b[A")
    sl.key("\r")                                       # cara's password
    for ch in "secret":
        sl.key(ch)
    check("refresh-in-password-quiet", sl.refresh_users(["cara", "dan", "eve"]) is False and sl.mode == "password"
          and sl.user == "cara" and sl.password == "secret" and sl.users == ["cara", "dan", "eve"])
    check("refresh-person-removed-while-typing", sl.refresh_users(["dan", "eve"]) is True and sl.mode == "list"
          and sl.password == "" and sl.user == "dan" and sl.items()[sl.choice] in ("dan", "eve"))
    # the screen's loop asks again every PEOPLE_EVERY seconds; a reading that fails keeps the list and is logged once
    import termios
    import tty
    saved = (termios.tcgetattr, termios.tcsetattr, tty.setraw, greeter.read_key, greeter.log, sys.stdin, greeter.PEOPLE_EVERY)
    asked, logged, keys = [], [], iter([None, None, None, None, "\x1b[B", "\r", None, None, None, None])
    states = []
    box = []

    def reading():
        asked.append(1)
        if len(asked) == 3:
            raise OSError("passwd unreadable")
        return ["ana"] if len(asked) < 2 else ["ana", "bob", "cara"] if len(asked) < 3 else ["ana", "bob", "cara", "dan"]

    def fake_key(fd, t):
        try:
            k = next(keys)
        except StopIteration:
            raise KeyboardInterrupt
        if box:
            states.append((list(box[0].users), box[0].mode))
        return k

    class Stdin:
        def fileno(self):
            return 0
    try:
        termios.tcgetattr, termios.tcsetattr, tty.setraw = (lambda fd: []), (lambda *a: None), (lambda fd: None)
        greeter.read_key, greeter.PEOPLE_EVERY = fake_key, 0
        greeter.log = lambda m, err=False: logged.append((m, err))
        sys.stdin = Stdin()
        orig = greeter.Screen

        class Spy(orig):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self.geometry = lambda: (40, 120, 10, 20)
                self.size = (40, 120, 10, 20)
                box.append(self)
        greeter.Screen = Spy
        try:
            greeter.screen(look, ["ana"], lambda: None, greeter.SESSION, people=reading)
        except KeyboardInterrupt:
            pass
        finally:
            greeter.Screen = orig
    finally:
        (termios.tcgetattr, termios.tcsetattr, tty.setraw, greeter.read_key, greeter.log, sys.stdin,
         greeter.PEOPLE_EVERY) = saved
    check("loop-rereads", len(asked) >= 4 and box and box[0].users == ["ana", "bob", "cara", "dan"], (asked, box and box[0].users))
    check("loop-failure-logged-once", sum(1 for m, e in logged if e and "people list: OSError" in m) == 1, logged)
    check("loop-change-logged", any("people changed: 1 -> 3" in m for m, e in logged), logged)
    src2 = open(os.path.join(LIB, "osyr-greeter")).read()
    check("main-passes-people-reader", "people=login.login_users" in src2)
    # the session asked of greetd comes from /usr, never the person's shell from their home
    src = open(os.path.join(LIB, "osyr-greeter")).read()
    check("session-from-usr", greeter.SESSION == ["/usr/bin/osyr-session", "--login"] and "pw_shell" not in src)
    # read_key returns arrows whole
    r, w = os.pipe()
    os.write(w, b"\x1b[B")
    check("read-key-arrow", greeter.read_key(r, 1) == "\x1b[B")
    os.write(w, b"\x1b")
    check("read-key-esc", greeter.read_key(r, 1) == "\x1b")
    os.close(r)
    os.close(w)
    for lang in LANGS:
        w_ = login.words(lang)
        check(f"words-{lang}-people", all(w_.get(k) for k in ("choose", "forgot", "back")))
        if lang != "en":
            check(f"words-{lang}-people-translated", w_["forgot"] != login.WORDS["en"]["forgot"])


# --- getty: the sweep, the screen back after a logout, "Forgot your password?" --------------------------------------

def sweeps():
    d, env = getty_env("s-sweep", True, True, people=("ana", "bob"), greetd="session-then-back")
    fake = homekey_fake.HomekeyFake(os.path.join(d, "homekey"))
    fake.set_sessions([])
    getty(env, "tty1", "linux")
    sweeps_ = [c for c in fake.calls() if c["argv"] == ["sweep"]]
    log = read(f"{d}/log") or ""
    check("sweep-before-screen-and-after-logout", len(sweeps_) == 2 and "homes swept (screen starting)" in log
          and "homes swept (screen back)" in log and "the login screen is back after a session" in log, (sweeps_, log))
    check("sweep-no-secret", all(c["stdin_lines"] == 0 and c["PAM_USER"] is None for c in sweeps_), sweeps_)
    check("sweep-before-greetd", log.index("homes swept (screen starting)") < log.index("starting greetd"), log)
    # the helper failing: logged, the screen still starts
    d, env = getty_env("s-sweep-fail", True, True, people=("ana",))
    env["OSYR_HOMEKEY_FAKE_FORCE"] = "sweep=IO"
    getty(env, "tty1", "linux")
    log = read(f"{d}/log") or ""
    check("sweep-fails-screen-starts", "homes not swept (screen starting, exit 1)" in log
          and read(f"{d}/greetd.args") is not None, log)
    # no helper at all (an older image's parts): said, the screen starts
    d, env = getty_env("s-no-helper", True, True, people=("ana",))
    env["OSYR_HOMEKEY"] = os.path.join(d, "none")
    getty(env, "tty1", "linux")
    check("no-helper-said", "homes not swept" in (read(f"{d}/log") or "") and read(f"{d}/greetd.args") is not None)
    # the text login on an installed disk sweeps too
    d, env = getty_env("s-text", True, True, people=("ana",), cmdline="osyr.login=text")
    getty(env, "tty1", "linux")
    check("sweep-text-login", "homes swept (text login)" in (read(f"{d}/log") or ""))
    # the stick: automatic, no sweep
    d, env = getty_env("s-stick", False, None)
    getty(env, "tty1", "linux")
    check("stick-no-sweep", homekey_fake.HomekeyFake(os.path.join(d, "homekey")).calls() == [])

    # "Forgot your password?": the recovery console here, then this program ends (systemd starts it again: the
    # screen); nothing marked as failed, no text login
    d, env = getty_env("s-recover", True, True, people=("ana",), greetd="recover")
    fake = homekey_fake.HomekeyFake(os.path.join(d, "homekey"))
    phrase = mu.phrase_of(mu.new_phrase_secret())
    st = {"people": {"ana": {"uid": 1000, "password": "old password 12", "phrase": phrase, "must_change": False,
                             "open": False, "home_id": mu.new_home_id(), "fails": 0}}}
    write(os.path.join(d, "homekey", "state.json"), json.dumps(st))
    write(env["OSYR_RECOVER_INPUT"], f"ana\n{phrase}\nnew long password 1\nnew long password 1\n\n")
    getty(env, "tty1", "linux")
    log = read(f"{d}/log") or ""
    check("recover-console-run", "recovery console asked" in log and "recovery console ended (exit 0)" in log, log)
    check("recover-not-failed", read(f"{d}/greeter-failed") is None and read(f"{d}/agetty.args") is None
          and not os.path.exists(f"{d}/greeter/recover"), (read(f"{d}/greeter-failed"), read(f"{d}/agetty.args")))
    check("recover-changed-password", fake.state()["people"]["ana"]["password"] == "new long password 1")
    calls = [c for c in fake.calls() if c["argv"] == ["recover"]]
    check("recover-on-stdin", len(calls) == 1 and calls[0]["stdin_lines"] == 3, calls)
    check("recover-output-shown", login.CONSOLE_WORDS["en"]["rec_done"] in (read(f"{d}/recover-output") or "")
          or any(login.CONSOLE_WORDS[x]["rec_done"] in (read(f"{d}/recover-output") or "") for x in LANGS))


# --- The consoles: the locked home, the forced change, the recovery --------------------------------------------

from osyr import multiuser as mu  # noqa: E402


class Typing(io.StringIO):
    """A console's input: the lines given, then the groups of the person's current phrase when asked (the prompt is
    read back from `out`), or the end of the input when type_back is False."""

    def __init__(self, fake, name, lines, out, type_back=True):
        super().__init__()
        self.fake, self.name, self.lines, self.out, self.type_back = fake, name, list(lines), out, type_back

    def readline(self, *a):
        if self.lines:
            return self.lines.pop(0) + "\n"
        tail = self.out.getvalue().rsplit("group number ", 1)
        m = re.match(r"(\d+) of \d+ [^\n]*: $", tail[-1]) if len(tail) == 2 else None
        if not m or not self.type_back:
            return ""
        return self.fake.state()["people"][self.name]["phrase"].split("-")[int(m.group(1)) - 1] + "\n"


def phrase_due_file(home):
    return os.path.join(home, ".local", "state", "osyr", "phrase-due")


def consoles():
    d = os.path.join(TMP, "cons")
    fake = homekey_fake.HomekeyFake(d)
    chome = os.path.join(TMP, "cons-home")       # (the person's home: the phrase reminder is written there)
    os.makedirs(chome, exist_ok=True)
    old_home = os.environ.get("HOME")
    os.environ["HOME"] = chome
    phrase = mu.phrase_of(mu.new_phrase_secret())
    st = {"people": {"ana": {"uid": os.getuid(), "password": "admin gave this", "phrase": phrase, "must_change": True,
                             "open": True, "home_id": mu.new_home_id(), "fails": 0}}}
    write(os.path.join(d, "state.json"), json.dumps(st))
    os.environ["OSYR_HOMEKEY_FAKE"] = d
    # a sudo that runs the helper as a test's "root": SUDO_UID set, -n dropped
    fs = write(os.path.join(TMP, "sudo-run"), '#!/bin/sh\n[ "$1" = -n ] && shift\nSUDO_UID=$(id -u) exec "$@"\n', 0o755)
    old_sudo = os.environ.get("OSYR_TEST_SUDO")
    from osyr import security
    security_sudo = security.SUDO
    security.SUDO = fs
    try:
        out = io.StringIO()
        inp = io.StringIO("wrong one\nnew long password 1\nnew long password 1\n"
                          "admin gave this\nshort\nshort\n"
                          "admin gave this\nnew long password 1\nnew long password 2\n"
                          "admin gave this\nnew long password 1\nnew long password 1\n")
        rc = login.forced_change_main(helper=homekey_fake.PATH, inp=inp, out=out, lang="es")
        text = out.getvalue()
        w = login.CONSOLE_WORDS["es"]
        check("forced-change-ok", rc == 0 and fake.state()["people"]["ana"]["password"] == "new long password 1"
              and fake.state()["people"]["ana"]["must_change"] is False, (rc, text[-300:]))
        check("forced-change-said", all(w[k] in text for k in ("must_title", "bad", "weak", "mismatch", "changed")), text)
        calls = [c for c in fake.calls() if c["argv"] == ["passwd"]]
        check("forced-change-through-helper", len(calls) == 2 and all(c["stdin_lines"] == 2 and c["SUDO_UID"] for c in calls)
              and not any("long password" in json.dumps(c) for c in fake.calls()), calls)
        check("forced-change-no-secret-shown", "admin gave this" not in text and "new long password" not in text)
        # ...the helper replaced the phrase the administrator saw: the new one shown (here not typed back: the input
        # ended), so it is still owed (the reminder stays for the next login)
        new_phrase = fake.state()["people"]["ana"]["phrase"]
        check("forced-change-new-phrase-shown", new_phrase != phrase and new_phrase in text
              and "RECOVERY PHRASE" in text and os.path.exists(phrase_due_file(chome)), text[-400:])
        phrase = new_phrase
        # the next login (flag cleared): the phrase still owed is made from the password, shown and typed back
        out = io.StringIO()
        rc = login.phrase_due_main(helper=homekey_fake.PATH, inp=Typing(fake, "ana", ["new long password 1"], out),
                                   out=out, lang="en")
        st = fake.state()["people"]["ana"]
        check("phrase-due-made-and-typed-back", rc == 0 and st["phrase"] != phrase and not os.path.exists(
              phrase_due_file(chome)) and "checked" in out.getvalue()
              and login.CONSOLE_WORDS["en"]["phrase_due"] in out.getvalue(), out.getvalue()[-400:])
        phrase = st["phrase"]
        # left empty: the session goes on (never a lock-out), the reminder stays
        open(phrase_due_file(chome), "w").close()
        rc = login.phrase_due_main(helper=homekey_fake.PATH, inp=io.StringIO("\n"), out=io.StringIO(), lang="en")
        check("phrase-due-empty-goes-on", rc == 0 and os.path.exists(phrase_due_file(chome))
              and fake.state()["people"]["ana"]["phrase"] == phrase)
        # a wrong password: said, asked again
        out = io.StringIO()
        rc = login.phrase_due_main(helper=homekey_fake.PATH, inp=io.StringIO("not it at all\n\n"), out=out, lang="en")
        check("phrase-due-wrong-password", rc == 0 and login.CONSOLE_WORDS["en"]["bad"] in out.getvalue()
              and os.path.exists(phrase_due_file(chome)), out.getvalue())
        os.unlink(phrase_due_file(chome))
        # an administrator's password again (a reset): the same one refused (said, nothing sent), then a new one and
        # its phrase typed back: the flag cleared, the reminder gone
        st = fake.state()
        st["people"]["ana"].update(password="admin gave this", must_change=True)
        write(os.path.join(d, "state.json"), json.dumps(st))
        n = len(fake.calls())
        out = io.StringIO()
        rc = login.forced_change_main(helper=homekey_fake.PATH, out=out, lang="en", inp=Typing(fake, "ana", [
            "admin gave this", "admin gave this", "admin gave this",
            "admin gave this", "new long password 5", "new long password 5"], out))
        st = fake.state()["people"]["ana"]
        check("forced-change-same-refused", rc == 0 and login.CONSOLE_WORDS["en"]["same"] in out.getvalue()
              and len([c for c in fake.calls()[n:] if c["argv"] == ["passwd"]]) == 1, out.getvalue()[-500:])
        check("forced-change-phrase-typed-back", st["must_change"] is False and st["phrase"] != phrase
              and not os.path.exists(phrase_due_file(chome)) and "checked" in out.getvalue(), out.getvalue()[-300:])
        phrase = st["phrase"]
        # the helper's own refusal of the same password is said too
        os.environ["OSYR_HOMEKEY_FAKE_FORCE"] = "passwd=SAME_PASSWORD"
        out = io.StringIO()
        login.forced_change_main(helper=homekey_fake.PATH, inp=io.StringIO("a\nnew long password 9\nnew long password 9\n"),
                                 out=out, lang="es")
        check("forced-change-helper-same-said", login.CONSOLE_WORDS["es"]["same"] in out.getvalue(), out.getvalue())
        del os.environ["OSYR_HOMEKEY_FAKE_FORCE"]
        st = fake.state()
        st["people"]["ana"].update(password="new long password 1")
        write(os.path.join(d, "state.json"), json.dumps(st))
        rc = login.forced_change_main(helper=homekey_fake.PATH, inp=io.StringIO("\n"), out=io.StringIO(), lang="en")
        check("forced-change-empty-logs-out", rc == 1)
        os.environ["OSYR_HOMEKEY_FAKE_FORCE"] = "passwd=IO"
        out = io.StringIO()
        rc = login.forced_change_main(helper=homekey_fake.PATH, inp=io.StringIO("a\nnew long password 9\nnew long password 9\n"),
                                      out=out, lang="en")
        check("forced-change-helper-broken-goes-on", rc == 0 and "(IO)" in out.getvalue(), out.getvalue())
        del os.environ["OSYR_HOMEKEY_FAKE_FORCE"]
    finally:
        security.SUDO = security_sudo
        if old_sudo is not None:
            os.environ["OSYR_TEST_SUDO"] = old_sudo
        os.environ["HOME"] = old_home

    # the recovery console: name, phrase, new password twice; a typo, a wrong phrase, nobody of that name
    other = mu.phrase_of(mu.new_phrase_secret())
    out = io.StringIO()
    inp = io.StringIO(f"zed\nana\n{phrase[:-3]}XYZ\nana\n{other}\nnew long password 3\nnew long password 3\n")
    yes = lambda u: (True, "")  # noqa: E731
    rc = login.recover_console(helper=homekey_fake.PATH, inp=inp, out=out, lang="en", people=["ana"], tries=3,
                               account_ok=yes)
    w = login.CONSOLE_WORDS["en"]
    text = out.getvalue()
    check("recover-refusals", rc == 1 and all(w[k] in text for k in ("no_person", "typo", "rec_bad", "back_enter")), text)
    out = io.StringIO()
    resets, real_reset = [], login.reset_faillock
    login.reset_faillock = resets.append
    try:
        rc = login.recover_console(helper=homekey_fake.PATH, out=out, lang="en", people=["ana"], account_ok=yes,
                                   inp=io.StringIO(f"ana\n{phrase.lower().replace('-', ' ')}\nnew long password 4\n"
                                                   "new long password 4\n\n"))
    finally:
        login.reset_faillock = real_reset
    check("recover-ok", rc == 0 and fake.state()["people"]["ana"]["password"] == "new long password 4"
          and w["rec_done"] in out.getvalue(), out.getvalue())
    check("recover-resets-faillock", resets == ["ana"], resets)
    # PAM's osyr-recover account stack refuses (locked, faillock): no phrase asked, the helper not called
    n = len(fake.calls())
    out = io.StringIO()
    rc = login.recover_console(helper=homekey_fake.PATH, out=out, lang="en", people=["ana"],
                               account_ok=lambda u: (False, "Authentication failure"),
                               inp=io.StringIO(f"ana\n{phrase}\nx\nx\n\n\n"))
    check("recover-account-refused", rc == 1 and len(fake.calls()) == n and "ACCOUNT_LOCKED" in out.getvalue()
          and login.CONSOLE_WORDS["en"]["phrase"] not in out.getvalue(), out.getvalue())
    ok, why = login.recover_account_ok("no-such-user-osyr-test", "osyr-recover-test-none")
    check("recover-pam-real-refuses-unknown", ok is False and isinstance(why, str), (ok, why))
    src = open(os.path.join(LIB, "osyr", "login.py")).read()
    check("recover-pam-account-only", "pam_acct_mgmt" in src and "pam_authenticate" not in src
          and "pam_chauthtok" not in src and "pam_open_session" not in src)
    check("recover-empty-name-back", login.recover_console(helper=homekey_fake.PATH, inp=io.StringIO("\n"),
                                                           out=io.StringIO(), lang="en", people=["ana"]) == 0)
    check("recover-no-secret-in-calls", not any(phrase in json.dumps(c) or "password 4" in json.dumps(c)
                                                for c in fake.calls()))

    # the locked home's notice
    out = io.StringIO()
    check("locked-notice", login.locked_main(inp=io.StringIO("\n"), out=out, lang="de") == 0
          and login.CONSOLE_WORDS["de"]["locked_title"] in out.getvalue()
          and login.CONSOLE_WORDS["de"]["logout_enter"] in out.getvalue())
    for lang in LANGS:
        cw = login.CONSOLE_WORDS.get(lang, {})
        check(f"console-words-{lang}", set(cw) == set(login.CONSOLE_WORDS["en"]) and all(v.strip() for v in cw.values())
              and "{code}" in cw["failed"] and "{code}" in cw["not_changed"], set(cw) ^ set(login.CONSOLE_WORDS["en"]))
        if lang != "en":
            check(f"console-words-{lang}-translated", cw["locked_title"] != login.CONSOLE_WORDS["en"]["locked_title"])
    del os.environ["OSYR_HOMEKEY_FAKE"]


# --- A real terminal (a pty): what a person at the keyboard does, Ctrl+C included ------------------------------------

def in_pty(argv, env, steps, seconds=60, cwd=None):
    """Runs argv on a new terminal, as a login does (its own session, the terminal its controlling one). steps: in
    order, (regex bytes to wait for in what was printed since the last step, bytes to type) or (seconds to wait, bytes
    to type). Returns (what was printed, the exit status or None when it had to be stopped: our own child only)."""
    import pty
    import select
    pid, fd = pty.fork()
    if pid == 0:
        try:
            if cwd:
                os.chdir(cwd)
            os.execvpe(argv[0], argv, env)
        finally:
            os._exit(127)
    out, pos, steps = b"", 0, list(steps)
    since = time.time()
    end = time.time() + seconds
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            try:
                d = os.read(fd, 4096)
            except OSError:
                d = b""
            if not d:
                break
            out += d
        if steps:
            when, data = steps[0]
            m = re.search(when, out[pos:]) if isinstance(when, bytes) else None
            if m or (not isinstance(when, bytes) and time.time() - since >= when):
                pos = pos + m.end() if m else len(out)
                steps.pop(0)
                since = time.time()
                try:
                    os.write(fd, data)
                except OSError:
                    pass
    status = None
    for _ in range(50):
        done, st = os.waitpid(pid, os.WNOHANG)
        if done:
            status = os.waitstatus_to_exitcode(st)
            break
        time.sleep(0.1)
    if status is None:
        os.kill(pid, 9)
        os.waitpid(pid, 0)
    os.close(fd)
    return out.decode(errors="replace"), status


def console_secret_order():
    """login.Console.ask on a real terminal: echo is already off when the prompt shows (16 Dec 2026: the prompt
    first, then TCSAFLUSH, lost what was typed in between), what is typed right after the prompt is kept and never
    shown, and what was typed before the prompt appeared is discarded (it never becomes the password unseen)."""
    import termios
    code = ("import sys, time; sys.path.insert(0, sys.argv[1]); from osyr import login; time.sleep(1.5); "
            "a = login.Console().ask('Secret: ', secret=True); print('GOT=' + repr(a))")
    pid_env = dict(os.environ)
    import pty
    import select
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execvpe(sys.executable, [sys.executable, "-I", "-c", code, LIB], pid_env)
        finally:
            os._exit(127)
    os.write(fd, b"early-typed\n")      # before the prompt: discarded
    out, echo_at_prompt, end = b"", None, time.time() + 30
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.05)
        if r:
            try:
                d = os.read(fd, 4096)
            except OSError:
                break
            if not d:
                break
            out += d
            if echo_at_prompt is None and b"Secret: " in out:
                echo_at_prompt = bool(termios.tcgetattr(fd)[3] & termios.ECHO)
                os.write(fd, b"typed-fast\n")   # at once, as a script or the QEMU tests type
    if not os.waitpid(pid, os.WNOHANG)[0]:
        os.kill(pid, 9)    # (lost input: it still waits; our own child only)
        os.waitpid(pid, 0)
    os.close(fd)
    text = out.decode(errors="replace")
    check("console-echo-off-before-prompt", echo_at_prompt is False, (echo_at_prompt, text))
    check("console-typed-fast-kept-unseen", "GOT='typed-fast'" in text and "typed-fast\r\nGOT" not in text
          and text.count("typed-fast") == 1, text)
    check("console-typed-before-prompt-discarded", "early-typed" not in text.split("Secret: ")[-1], text)


# --- osyr-session: what the login screen starts ---------------------------------------------------------------

def session():
    sess = os.path.join(OVERLAY, "usr", "bin", "osyr-session")
    d = os.path.join(TMP, "sess")
    home = os.path.join(d, "home")
    os.makedirs(home, exist_ok=True)
    marker = os.path.join(d, "profile-ran")
    write(os.path.join(home, ".bash_profile"), f"echo ran > {marker}\nexit 0\n")
    write(os.path.join(home, ".profile"), f"echo ran > {marker}\nexit 0\n")
    base = {k: v for k, v in os.environ.items() if k not in ("OSYR_HOME_LOCKED", "OSYR_MUST_CHANGE")}
    base.update(HOME=home, OSYR_LOGIN_MIRROR=os.path.join(d, "none"))
    # a locked home: the notice from /usr, the home's files never run
    p = subprocess.run(["sh", sess, "--login"], env=dict(base, OSYR_HOME_LOCKED="1"), input="\n", capture_output=True,
                       text=True, timeout=60)
    check("session-locked-notice", p.returncode == 0 and any(login.CONSOLE_WORDS[x]["locked_title"] in p.stdout
                                                             for x in LANGS) and not os.path.exists(marker),
          (p.returncode, p.stdout[-200:], p.stderr[-300:]))
    p = subprocess.run(["sh", sess], env=dict(base, OSYR_HOME_LOCKED="1"), input="\n", capture_output=True, text=True,
                       timeout=60)
    check("session-locked-default-mode", p.returncode == 0 and not os.path.exists(marker)
          and any(login.CONSOLE_WORDS[x]["locked_title"] in p.stdout for x in LANGS), p.stdout[-200:])
    # an open home: the person's login shell (its .bash_profile runs osyr-session on tty1)
    p = subprocess.run(["sh", sess, "--login"], env=base, input="", capture_output=True, text=True, timeout=60)
    check("session-login-shell", read(marker) == "ran", (p.returncode, p.stderr[-300:]))
    os.unlink(marker)
    # forced change: left empty, the session ends before any shell
    p = subprocess.run(["sh", sess, "--login"], env=dict(base, OSYR_MUST_CHANGE="1"), input="\n", capture_output=True,
                       text=True, timeout=60)
    check("session-forced-change-first", p.returncode == 0 and not os.path.exists(marker)
          and any(login.CONSOLE_WORDS[x]["must_title"] in p.stdout for x in LANGS), (p.stdout[-200:], p.stderr[-200:]))
    # the first-login steps alone (a text console: /etc/profile.d/osyr-home.sh): left empty, exit 1 (logged out)
    p = subprocess.run(["sh", sess, "--first-login"], env=dict(base, OSYR_MUST_CHANGE="1"), input="\n",
                       capture_output=True, text=True, timeout=60)
    check("session-first-login-left-exits-1", p.returncode == 1 and not os.path.exists(marker)
          and any(login.CONSOLE_WORDS[x]["must_title"] in p.stdout for x in LANGS), (p.returncode, p.stdout[-200:]))
    p = subprocess.run(["sh", sess, "--first-login"], env=base, input="", capture_output=True, text=True, timeout=60)
    check("session-first-login-nothing-owed", p.returncode == 0 and p.stdout == "", (p.returncode, p.stdout[-200:]))
    due = os.path.join(home, ".local", "state", "osyr", "phrase-due")
    os.makedirs(os.path.dirname(due), exist_ok=True)
    open(due, "w").close()
    p = subprocess.run(["sh", sess, "--first-login"], env=base, input="\n", capture_output=True, text=True, timeout=60)
    check("session-first-login-phrase-owed", p.returncode == 0 and os.path.exists(due)
          and any(login.CONSOLE_WORDS[x]["phrase_due"][:30] in p.stdout for x in LANGS), (p.returncode, p.stdout[-300:]))
    p = subprocess.run(["sh", sess, "--first-login"], env=dict(base, OSYR_MUST_CHANGE="done"), input="\n",
                       capture_output=True, text=True, timeout=60)
    check("session-first-login-once-per-login", p.returncode == 0 and p.stdout == "", p.stdout[-200:])
    os.unlink(due)
    # /etc/profile.d/osyr-home.sh: what a text-console login runs before the person's own files
    prof_src = open(os.path.join(OVERLAY, "etc", "profile.d", "osyr-home.sh")).read()
    check("profile-calls-session", prof_src.count("/usr/bin/osyr-session --first-login") == 1)
    check("profile-calls-user-units", prof_src.count("/usr/lib/osyr/osyr-user-units") == 1)
    prof = write(os.path.join(d, "osyr-home.sh"), prof_src.replace("/usr/bin/osyr-session", sess)
                 .replace("/usr/lib/osyr/osyr-user-units", os.path.join(LIB, "osyr-user-units")))

    def login_shell(env, interactive=True, stdin="\n"):
        argv = ["bash", "--norc", "--noprofile"] + (["-i"] if interactive else []) + \
            ["-c", f". {prof}; echo REACHED; pwd; echo MC=$OSYR_MUST_CHANGE"]
        return subprocess.run(argv, env=dict(base, **env), input=stdin, capture_output=True, text=True, timeout=60,
                              cwd=home)
    p = login_shell({"OSYR_HOME_LOCKED": "1"})
    check("profile-locked-notice-console-stays", "could not be opened" in p.stdout and "REACHED\n/\nMC=done" in p.stdout,
          (p.stdout[-300:], p.stderr[-200:]))
    p = login_shell({"OSYR_MUST_CHANGE": "1"})
    check("profile-must-change-left-logs-out", "REACHED" not in p.stdout
          and any(login.CONSOLE_WORDS[x]["must_title"] in p.stdout for x in LANGS), (p.stdout[-300:], p.stderr[-200:]))
    p = login_shell({"OSYR_MUST_CHANGE": "done"})
    check("profile-done-nothing-twice", p.stdout.startswith("REACHED") and "MC=done" in p.stdout, p.stdout[-200:])
    p = login_shell({"OSYR_MUST_CHANGE": "1", "WAYLAND_DISPLAY": "wayland-1"})
    check("profile-graphical-terminal-left-alone", p.stdout.startswith("REACHED"), p.stdout[-200:])
    p = login_shell({"OSYR_MUST_CHANGE": "1"}, interactive=False)
    check("profile-not-interactive-left-alone", p.stdout.startswith("REACHED"), p.stdout[-200:])
    p = subprocess.run(["sh", "-c", f". {prof}; echo REACHED"], env=dict(base), capture_output=True, text=True,
                       timeout=60)
    check("profile-posix-sh-ok", p.returncode == 0 and "REACHED" in p.stdout, (p.stdout, p.stderr))
    # Ctrl+C on a text console's first login (16 Dec 2026): a login bash whose child dies of SIGINT abandons
    # /etc/profile and gives a shell, which skipped the forced change. Now Ctrl+C is ignored there: the step goes on,
    # Ctrl+D still leaves (the login ends), and the shell is reached only when the step says so. A recorder in place
    # of osyr-session first (says READY, waits, says SURVIVED, exits FAKE_RC), then the real one.
    fake_sess = write(os.path.join(d, "fake-session"), "#!/bin/sh\necho READY\nsleep 2\necho SURVIVED\n"
                      "exit ${FAKE_RC:-1}\n", 0o755)
    rc_fake = write(os.path.join(d, "rc-fake"), f". {write(os.path.join(d, 'osyr-home-fake.sh'), prof_src.replace('/usr/bin/osyr-session', fake_sess))}\n"
                    "echo REACHED-$((40+2)) MC=$OSYR_MUST_CHANGE\n")
    rc_real = write(os.path.join(d, "rc-real"), f". {prof}\necho REACHED-$((40+2)) MC=$OSYR_MUST_CHANGE\n")
    tenv = dict(base, OSYR_MUST_CHANGE="1", PS1="PROMPT$ ", TERM="dumb")
    shell_cmd = b"echo SHELL-$((40+2))\n"
    for rc_, want in (("1", "logs-out"), ("0", "goes-on")):
        text, st = in_pty(["bash", "--noprofile", "--rcfile", rc_fake, "-i"], dict(tenv, FAKE_RC=rc_),
                          [(rb"READY", b"\x03"), (4.0, shell_cmd), (1.0, b"exit\n")], seconds=30, cwd=home)
        if want == "logs-out":
            check("profile-ctrl-c-ignored-left-logs-out", "SURVIVED" in text and "REACHED-42" not in text
                  and "SHELL-42" not in text, (st, text[-400:]))
        else:
            check("profile-ctrl-c-ignored-done-goes-on", "SURVIVED" in text and "REACHED-42 MC=done" in text
                  and "SHELL-42" in text, (st, text[-400:]))
    current = b"|".join(re.escape(login.CONSOLE_WORDS[x]["current"].encode()) for x in LANGS)
    text, st = in_pty(["bash", "--noprofile", "--rcfile", rc_real, "-i"], tenv,
                      [(current, b"\x03"), (1.5, b"\x03"), (1.5, b"\x04"), (4.0, shell_cmd), (1.0, b"exit\n")],
                      seconds=60, cwd=home)
    check("profile-real-ctrl-c-then-ctrl-d-logs-out", "REACHED-42" not in text and "SHELL-42" not in text
          and "Traceback" not in text and "KeyboardInterrupt" not in text, (st, text[-500:]))
    # the screen's path (osyr-session --login under greetd): Ctrl+C at the step ends the session, never the shell
    text, st = in_pty(["sh", sess, "--login"], tenv, [(current, b"\x03"), (3.0, b"\n")], seconds=30, cwd=home)
    check("session-login-ctrl-c-ends", st is not None and not os.path.exists(marker), (st, text[-300:]))
    user_units(sess, prof, base, home, marker)
    src = open(sess).read()
    check("session-lang-not-sourced", ". \"$HOME/.config/osyr/lang\"" not in src and "source " not in src)
    check("session-notices", "/usr/lib/osyr/osyr-notices show" in src)


def user_units(sess, prof, base, home, marker):
    """The person's own systemd user units once the home is open (osyr-user-units, 17 Dec 2026: the user manager starts
    before the home's key is added and never saw ~/.config/systemd/user): the screen's osyr-session --login and a text
    console's /etc/profile.d/osyr-home.sh start it in the background after the first-login steps, never for a locked
    home, a left password change, a graphical terminal or a shell that is not interactive. A recording systemctl."""
    d = os.path.join(TMP, "units")
    log = os.path.join(d, "systemctl.log")
    fake = write(os.path.join(d, "bin", "systemctl"), f'#!/bin/sh\necho "$*" >> {log}\n'
                 '[ "$2" = show ] && printf "Id=default.target\\nLoadState=loaded\\nActiveState=active\\n"\nexit 0\n',
                 0o755)
    env = dict(base, PATH=os.path.dirname(fake) + ":" + os.environ["PATH"], OSYR_USER_UNITS_TREE="1")

    def reloaded(wait):
        end = time.time() + wait
        while time.time() < end:
            if os.path.exists(log) and "--user daemon-reload" in read(log):
                break
            time.sleep(0.1)
        got = os.path.exists(log) and "--user daemon-reload" in read(log)
        if os.path.exists(log):
            os.unlink(log)
        return got

    def run(argv, extra, stdin=""):
        p = subprocess.run(argv, env=dict(env, **extra), input=stdin, capture_output=True, text=True, timeout=60,
                           cwd=home)
        if os.path.exists(marker):
            os.unlink(marker)
        return p
    p = run(["sh", sess, "--login"], {})
    check("units-session-login-open-home", reloaded(15) and p.stdout == "", (p.stdout[-200:], p.stderr[-200:]))
    run(["sh", sess, "--login"], {"OSYR_HOME_LOCKED": "1"}, "\n")
    check("units-session-locked-never", not reloaded(3))
    run(["sh", sess, "--login"], {"OSYR_MUST_CHANGE": "1"}, "\n")
    check("units-session-change-left-never", not reloaded(3))

    def console(extra, interactive=True):
        argv = ["bash", "--norc", "--noprofile"] + (["-i"] if interactive else []) + \
            ["-c", f". {prof}; echo REACHED UU=$OSYR_USER_UNITS"]
        return run(argv, extra, "\n")
    p = console({})
    check("units-console-open-home", reloaded(15) and "REACHED UU=started" in p.stdout and "[1]" not in p.stderr,
          (p.stdout[-200:], p.stderr[-200:]))
    # once per login: a nested login shell (bash -l, a tmux window) inherits the mark and starts nothing again
    p = console({"OSYR_USER_UNITS": "started"})
    check("units-console-nested-shell-once", not reloaded(3) and "REACHED UU=started" in p.stdout, p.stdout[-200:])
    nested = run(["bash", "--norc", "--noprofile", "-i", "-c",
                  f". {prof}; bash --norc --noprofile -i -c '. {prof}; echo INNER'; echo OUTER"], {}, "\n")
    end = time.time() + 15
    while time.time() < end and not (os.path.exists(log) and "daemon-reload" in read(log)):
        time.sleep(0.1)
    time.sleep(2)
    count = read(log).count("--user daemon-reload") if os.path.exists(log) else 0
    if os.path.exists(log):
        os.unlink(log)
    check("units-console-nested-real-once", count == 1 and "INNER" in nested.stdout and "OUTER" in nested.stdout,
          (count, nested.stdout[-200:]))
    prof_text = read(prof)
    check("units-console-never-root", '[ "$(id -u)" != 0 ]' in prof_text
          and prof_text.index('[ "$(id -u)" != 0 ]') < prof_text.index("osyr-user-units >/dev/null"))
    run(["sh", sess, "--login"], {"OSYR_USER_UNITS": "started"})
    check("units-session-login-once", not reloaded(3))
    console({"OSYR_HOME_LOCKED": "1"})
    check("units-console-locked-never", not reloaded(3))
    console({"OSYR_MUST_CHANGE": "1"})
    check("units-console-change-left-never", not reloaded(3))
    console({"OSYR_MUST_CHANGE": "done"})
    check("units-console-after-screen-not-again", not reloaded(3))
    console({"WAYLAND_DISPLAY": "wayland-1"})
    check("units-console-graphical-terminal-never", not reloaded(3))
    console({}, interactive=False)
    check("units-console-not-interactive-never", not reloaded(3))
    # where: after the first-login steps (a changed password first), before the login shell
    src = open(sess).read()
    login_part = src.split("    --login)", 1)[1].split("exec \"$shell\" -l", 1)[0]
    check("units-session-order", "forced_change || exit 0" in login_part and "*/nologin" in login_part
          and login_part.index("forced_change || exit 0") < login_part.index("*/nologin")
          < login_part.index("user_units"), login_part)


# --- The end of the desktop: a log out or a crash ends the session, only a failed start leaves a shell (16 Dec 2026)

def session_end():
    """osyr-session after sway: osyr-logout's marker (or a desktop that ran and closed with 0) ends the session, so
    the login ends and the login screen comes back with the home locked; on an installed computer a desktop that ran
    and then crashed ends the session too; a desktop that ends within seconds (and any failure on the USB stick)
    leaves the shell with the log's path (the way to repair). sway, bash, udevadm and the GPU probe are small
    recorders here."""
    sess = os.path.join(OVERLAY, "usr", "bin", "osyr-session")
    d = os.path.join(TMP, "sessend")
    home = os.path.join(d, "home")
    run = os.path.join(d, "run")
    fake = os.path.join(d, "bin")
    shell_mark = os.path.join(d, "shell-ran")
    sway_runs = os.path.join(d, "sway-runs")
    os.makedirs(home, exist_ok=True)
    os.makedirs(run, mode=0o700, exist_ok=True)
    # FAKE_SWAY: logout (osyr-logout's marker, then 0), zero (0), crash (139), fail (1), egl (fails to make its
    # renderer the first time, then logs out)
    write(os.path.join(fake, "sway"), f"""#!/bin/sh
echo run >> {sway_runs}
[ -n "$FAKE_SWAY_SLEEP" ] && sleep "$FAKE_SWAY_SLEEP"
case $FAKE_SWAY in
    logout) mkdir -p "$XDG_RUNTIME_DIR/osyr" && : > "$XDG_RUNTIME_DIR/osyr/logout"; exit 0 ;;
    zero) exit 0 ;;
    crash) exit 139 ;;
    egl) if [ "$WLR_RENDERER" = pixman ]; then mkdir -p "$XDG_RUNTIME_DIR/osyr" && : > "$XDG_RUNTIME_DIR/osyr/logout"; exit 0; fi
         echo "Failed to create renderer"; exit 1 ;;
    *) exit 1 ;;
esac
""", 0o755)
    write(os.path.join(fake, "bash"), f"#!/bin/sh\necho shell > {shell_mark}\nexit 0\n", 0o755)
    write(os.path.join(fake, "udevadm"), "#!/bin/sh\nexit 0\n", 0o755)
    write(os.path.join(fake, "osyr-gpu-probe"), "#!/bin/sh\necho test-gpu\nexit 0\n", 0o755)
    base = {k: v for k, v in os.environ.items() if k not in ("OSYR_HOME_LOCKED", "OSYR_MUST_CHANGE", "WLR_RENDERER",
                                                            "OSYR_SESSION_RETRY")}
    # (the USB stick by default: no install record; installed=True gives it one)
    install_info = write(os.path.join(d, "install.conf"), "ENCRYPTED=yes\n")
    base.update(HOME=home, XDG_RUNTIME_DIR=run, PATH=fake + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
                OSYR_INSTALL_INFO=os.path.join(d, "no-install.conf"))

    def end(how, quick="0", sleep="", stale_marker=False, installed=False):
        for f in (shell_mark, sway_runs):
            if os.path.exists(f):
                os.unlink(f)
        if stale_marker:
            write(os.path.join(run, "osyr", "logout"), "")
        env = dict(base, FAKE_SWAY=how, OSYR_SESSION_QUICK=quick, FAKE_SWAY_SLEEP=sleep)
        if installed:
            env["OSYR_INSTALL_INFO"] = install_info
        p = subprocess.run(["sh", sess], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        runs = len(read(sway_runs).split()) if os.path.exists(sway_runs) else 0
        return p, os.path.exists(shell_mark), runs

    # a log out (osyr-logout's marker) ends the session at once, even a quick one; the marker is gone after
    p, shell, runs = end("logout", quick="3600")
    check("session-logout-ends", p.returncode == 0 and not shell and runs == 1
          and "sway exited" not in p.stdout and not os.path.exists(os.path.join(run, "osyr", "logout")),
          (p.returncode, shell, runs, p.stdout[-200:]))
    # a desktop that ran for a while and closed with 0 (swaymsg exit typed by hand, logind ending it): ended too
    p, shell, runs = end("zero", quick="0")
    check("session-zero-after-a-while-ends", p.returncode == 0 and not shell, (p.returncode, shell, p.stdout[-200:]))
    # closed with 0 within seconds of starting, without the marker: a desktop that did not start, the shell
    p, shell, runs = end("zero", quick="3600")
    check("session-quick-zero-shell", shell and "sway exited (code 0)" in p.stdout, (shell, p.stdout[-200:]))
    # a marker left by an earlier desktop does not count: removed before sway starts
    p, shell, runs = end("zero", quick="3600", stale_marker=True)
    check("session-stale-marker-ignored", shell, (shell, p.stdout[-200:]))
    # the USB stick: a crash or a failure leaves the shell with the log's path, as before (its automatic login
    # would start a crashing desktop again and again)
    for how, code in (("crash", 139), ("fail", 1)):
        p, shell, runs = end(how, quick="0")
        check(f"session-{how}-shell", shell and f"sway exited (code {code})" in p.stdout
              and "sway.log" in p.stdout and "exec osyr-session" in p.stdout, (shell, p.stdout[-200:]))
    # an installed computer: a desktop that ran and then crashed ends the session (the home locks, the login screen
    # comes back): never the person's shell left open on tty1, a way around the lock screen (16 Dec 2026)
    for how, code in (("crash", 139), ("fail", 1)):
        p, shell, runs = end(how, quick="0", installed=True)
        check(f"session-installed-{how}-ends", not shell and p.returncode != 0 and f"(code {code})" in p.stdout
              and "sway.log" in p.stdout and "exec osyr-session" not in p.stdout,
              (p.returncode, shell, p.stdout[-200:]))
    # ...but a desktop that never came up (ended within seconds) still gets the repair shell there
    p, shell, runs = end("crash", quick="3600", installed=True)
    check("session-installed-quick-failure-shell", shell and "sway exited (code 139)" in p.stdout, (shell, p.stdout[-200:]))
    # and a log out on an installed computer ends it as on the stick
    p, shell, runs = end("logout", quick="0", installed=True)
    check("session-installed-logout-ends", p.returncode == 0 and not shell and "stopped" not in p.stdout,
          (p.returncode, shell, p.stdout[-200:]))
    # the pixman retry is still there: EGL fails, pixman starts, then the person logs out
    p, shell, runs = end("egl", quick="3600")
    check("session-egl-retry-then-logout", runs == 2 and not shell and p.returncode == 0, (runs, shell, p.stdout[-200:]))
    # a marker that is a link is not the logout's (made by osyr-logout as a plain file): a failure stays a failure
    src = open(sess).read()
    check("session-marker-not-a-link", '[ ! -L "$LOGOUT_MARK" ]' in src and 'rm -f "$LOGOUT_MARK"' in src)
    check("session-shell-only-for-failures", src.rstrip().endswith("exec bash") and "logged_out" in src)
    # the logout path writes its trace before the session ends
    check("session-logout-traced", '"$TRACE" session logout OK' in src)
    check("session-crash-end-traced", '"$TRACE" session crash-end' in src and "/etc/osyr/install.conf" in src)

    # osyr-logout: one command for Super+Shift+E and the launcher
    sway = overlay("etc/sway/config")
    check("logout-key", "bindsym $mod+Shift+e exec osyr-logout" in sway and "swaymsg exit" not in
          "\n".join(x for x in sway.splitlines() if x.startswith("bindsym")), "")
    binp = os.path.join(OVERLAY, "usr", "bin", "osyr-logout")
    check("logout-command", os.access(binp, os.X_OK) and "from osyr import logout" in open(binp).read())
    from osyr import logout
    for lang in LANGS:
        w = logout.WORDS.get(lang)
        check(f"logout-words-{lang}", w is not None and len(w) == 5 and all(x.strip() for x in w) and "{n}" in w[3]
              and lang in logout.NO_WINDOWS and w[1] != w[2], w)
        if lang != "en":
            check(f"logout-words-{lang}-translated", w[2] != logout.WORDS["en"][2] and w[0] != logout.WORDS["en"][0])
    tree = {"type": "root", "nodes": [{"type": "output", "nodes": [{"type": "workspace", "nodes": [
        {"type": "con", "pid": 10, "name": "OSYR   assistant", "nodes": []},
        {"type": "con", "nodes": [{"type": "con", "pid": 11, "name": None, "app_id": "falken-notes", "nodes": []}]}],
        "floating_nodes": [{"type": "floating_con", "pid": 12, "name": "x" * 80, "nodes": []}]}]}]}
    wins = logout.windows(tree)
    check("logout-windows", wins[:2] == ["OSYR assistant", "falken-notes"] and len(wins) == 3 and len(wins[2]) == 60,
          wins)
    check("logout-windows-no-sway", logout.windows({}) == [])
    # the question: wmenu (a recorder here) with Cancel first, then Log out, then the windows
    menu_in = os.path.join(d, "menu-in")
    menu_args = os.path.join(d, "menu-args")
    write(os.path.join(fake, "menu"), f'#!/bin/sh\nprintf "%s\\n" "$@" > {menu_args}\ncat > {menu_in}\n'
          '[ -n "$PICK" ] || exit 1\nprintf "%s\\n" "$PICK"\n', 0o755)
    logout.MENU = os.path.join(fake, "menu")
    en = logout.WORDS["en"]
    os.environ["PICK"] = en[2]
    ok = logout.ask(["a", "b"], "en")
    lines = read(menu_in).splitlines()
    check("logout-ask-yes", ok and lines[:2] == ["Cancel", "Log out"] and "  · a" in lines
          and en[0] in read(menu_args), (ok, lines))
    os.environ["PICK"] = en[1]
    check("logout-ask-cancel", not logout.ask(["a"], "en"))
    os.environ["PICK"] = ""
    check("logout-ask-escape", not logout.ask([], "en") and logout.NO_WINDOWS["en"] in read(menu_args))
    os.environ["PICK"] = "  · " + en[2]
    check("logout-ask-window-line-is-no", not logout.ask([en[2]], "en"))
    os.environ["PICK"] = en[2]
    many = [str(i) for i in range(20)]
    logout.ask(many, "en")
    check("logout-ask-many", "  · and 12 more" in read(menu_in).splitlines(), read(menu_in)[-80:])
    del os.environ["PICK"]
    # leaving: the marker first, then swaymsg exit; when sway cannot be told, no marker is left
    sm_log = os.path.join(d, "swaymsg-log")
    # (FAKE_SWAYMSG_RC: the answer to `exit`; FAKE_SWAYMSG_GONE=1: sway no longer answers anything after it)
    write(os.path.join(fake, "swaymsg"), f'#!/bin/sh\n[ -e "$XDG_RUNTIME_DIR/osyr/logout" ] && echo marked >> {sm_log}\n'
          f'echo "$@" >> {sm_log}\n[ "$1" = exit ] && exit ${{FAKE_SWAYMSG_RC:-0}}\n'
          '[ -n "$FAKE_SWAYMSG_GONE" ] && exit 1\nexit 0\n', 0o755)
    logout.SWAYMSG = os.path.join(fake, "swaymsg")
    old_env = {k: os.environ.get(k) for k in ("XDG_RUNTIME_DIR", "SWAYSOCK", "WAYLAND_DISPLAY", "PATH")}
    os.environ["XDG_RUNTIME_DIR"] = run
    try:
        mark = os.path.join(run, "osyr", "logout")
        os.environ.pop("SWAYSOCK", None)
        os.environ.pop("WAYLAND_DISPLAY", None)
        check("logout-not-in-desktop", logout.main(["--now"]) == 2 and not os.path.exists(mark))
        os.environ["SWAYSOCK"] = os.path.join(run, "sway.sock")
        # the other browser is closed before sway is told to end; its failure never stops the log-out
        from osyr import other_browser
        real_quit, order, marked = other_browser.quit_in_order, [], []

        def quit_seen():
            order.append(os.path.exists(sm_log))
            marked.append(os.path.exists(mark))     # (already there: what closes is not recorded as closed)
            raise RuntimeError("x")
        other_browser.quit_in_order = quit_seen
        try:
            ok = logout.main(["--now"]) == 0
        finally:
            other_browser.quit_in_order = real_quit
        check("logout-browser-first", ok and order == [False] and "exit" in read(sm_log), (ok, order))
        check("logout-marked-before-the-browser-closes", marked == [True], marked)
        os.unlink(mark)
        os.unlink(sm_log)
        check("logout-now", logout.main(["--now"]) == 0 and read(sm_log).split("\n")[:2] == ["marked", "exit"]
              and os.path.exists(mark), read(sm_log))
        os.unlink(mark)
        os.environ["FAKE_SWAYMSG_RC"] = "1"
        check("logout-sway-not-told", logout.main(["--now"]) == 1 and not os.path.exists(mark)
              and "-t get_version" in read(sm_log), read(sm_log))
        # sway ended before answering `exit` (16 Dec 2026, QEMU): swaymsg fails, sway no longer answers: told,
        # the marker stays for osyr-session
        os.environ["FAKE_SWAYMSG_GONE"] = "1"
        check("logout-sway-gone-before-answer", logout.main(["--now"]) == 0 and os.path.exists(mark), read(sm_log))
        os.unlink(mark)
        del os.environ["FAKE_SWAYMSG_GONE"]
        del os.environ["FAKE_SWAYMSG_RC"]
        os.unlink(sm_log)
        os.environ["PICK"] = ""
        os.environ["PATH"] = fake + ":" + os.environ["PATH"]   # (the windows' swaymsg -t get_tree: the recorder)
        check("logout-cancelled-nothing-done", logout.main([]) == 0 and not os.path.exists(mark)
              and "exit" not in read(sm_log).split("\n"), read(sm_log))
        del os.environ["PICK"]
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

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
pam()
people_screen()
sweeps()
consoles()
console_secret_order()
session()
session_end()
print(f"login: {TOTAL - len(FAILED)}/{TOTAL} passed")
sys.exit(1 if FAILED else 0)
