#!/usr/bin/env python3
"""OSYR — the screen locks before the computer sleeps, and the sleep waits for it (osyr-sleep-lock; no root, no sway)

Usage: tests/sleeplock_cases.py     prints the cases that fail; exit code 1 if any.
       OSYR_TEST_ROOT=1 tests/sleeplock_cases.py   also runs the hook as root in a transient unit with the service's
                                                   own sandbox (needs `sudo -n` and systemd-run; off by default)
A made-up /proc (sways, swaylocks with their SWAYSOCK, the login screen's cage) and runtime folder, with stand-ins
for swaymsg and loginctl: swaymsg writes its arguments and "locks" that desktop (writes its ready-PID file and adds a
swaylock whose SWAYSOCK is that sway's) after a moment, the way osyr-idle sleep-lock does in the person's session.
"""
import importlib.machinery
import importlib.util
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
HOOK = os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr-sleep-lock")
UNIT = os.path.join(OVERLAY, "etc", "systemd", "system", "osyr-sleep-lock.service")
TMP = tempfile.mkdtemp(prefix="osyr-sleeplock-")
PROC = os.path.join(TMP, "proc")
RUN = os.path.join(TMP, "run-user")
BIN = os.path.join(TMP, "bin")
ME = os.getuid()          # (the person of these cases: the hook only changes user when it runs as root)
SWAY, SWAY2 = 4242, 4343
bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def sock_of(pid, uid=ME, run=None):
    return os.path.join(run or RUN, str(uid), f"sway-ipc.{uid}.{pid}.sock")


def proc(pid, uid, comm, environ=b"", where=None):
    d = os.path.join(where or PROC, str(pid))
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "comm"), "w").write(comm + "\n")
    open(os.path.join(d, "status"), "w").write(f"Name:\t{comm}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n")
    open(os.path.join(d, "environ"), "wb").write(environ)


def read(p):
    try:
        return open(p).read()
    except OSError:
        return ""


def fresh(sways=(SWAY,), sock=True, uid=ME, comm="sway"):
    """A clean world: the desktops (or none), their runtime folder and sway's sockets."""
    for d in (PROC, RUN):
        shutil.rmtree(d, ignore_errors=True)
    for p in ("swaymsg-args", "loginctl-args", "nolock"):
        if os.path.exists(os.path.join(TMP, p)):
            os.unlink(os.path.join(TMP, p))
    os.makedirs(PROC)
    os.makedirs(os.path.join(RUN, str(uid), "osyr"))
    proc(1, 0, "systemd")
    for pid in sways:
        proc(pid, uid, comm)
        if sock:
            s = socket.socket(socket.AF_UNIX)
            s.bind(sock_of(pid, uid))
            s.close()


def locked_by_hand(pid, swaylock_pid=5555):
    """That desktop already locked: its ready file and its swaylock."""
    open(os.path.join(RUN, str(ME), "osyr", f"ready-{pid}"), "w").write("\n")
    proc(swaylock_pid, ME, "swaylock", f"HOME=/x\0SWAYSOCK={sock_of(pid)}\0".encode())


def hook(wait="2", locks="after", after="0.3", ask_delay="0"):
    """The hook, run once. (The stand-ins read what to do from files: the hook gives swaymsg a clean environment.)"""
    for k, v in (("locks", locks), ("after", after), ("ask_delay", ask_delay)):
        open(os.path.join(TMP, k), "w").write(v)
    e = dict(os.environ, OSYR_PROC=PROC, OSYR_RUN_USER=RUN, OSYR_SWAYMSG=os.path.join(BIN, "swaymsg"),
             OSYR_LOGINCTL=os.path.join(BIN, "loginctl"), OSYR_SLEEP_LOCK_WAIT=wait)
    t = time.monotonic()
    p = subprocess.run([sys.executable, "-I", HOOK], env=e, capture_output=True, text=True, timeout=30)
    return p, time.monotonic() - t


def stand_ins():
    os.makedirs(BIN)
    # locks: "after" = the desktop locks `after` s after it is asked; "none": taken, nothing locks; "refuse": sway does
    # not answer; ask_delay: seconds sway takes to answer. TMP/nolock lists sway pids that never lock.
    locker = f'''lock_one() {{   # $1: the sway's pid
  grep -qx "$1" {TMP}/nolock 2>/dev/null && return 0
  ( sleep "$(cat {TMP}/after)"
    echo > "{RUN}/{ME}/osyr/ready-$1"
    p=$((60000 + $1)); mkdir -p "{PROC}/$p"; echo swaylock > "{PROC}/$p/comm"
    printf 'Name:\\tswaylock\\nUid:\\t{ME}\\t{ME}\\t{ME}\\t{ME}\\n' > "{PROC}/$p/status"
    printf 'SWAYSOCK={RUN}/{ME}/sway-ipc.{ME}.%s.sock\\0' "$1" > "{PROC}/$p/environ" ) &
}}'''
    bodies = (("swaymsg", f'''{locker}
echo "$@" >> {TMP}/swaymsg-args
sleep "$(cat {TMP}/ask_delay)"
case "$(cat {TMP}/locks)" in refuse) exit 1 ;; none) exit 0 ;; esac
pid=$(echo "$2" | sed -n 's/.*sway-ipc\\.[0-9]*\\.\\([0-9]*\\)\\.sock$/\\1/p')
lock_one "$pid"
exit 0'''),
              ("loginctl", f'''{locker}
echo "$@" >> {TMP}/loginctl-args
case "$(cat {TMP}/locks)" in none|refuse) exit 0 ;; esac
for d in {PROC}/*; do [ "$(cat $d/comm)" = sway ] && lock_one "${{d##*/}}"; done
exit 0'''))
    for name, body in bodies:
        with open(os.path.join(BIN, name), "w") as f:
            f.write(f"#!/bin/sh\n{body}\n")
        os.chmod(os.path.join(BIN, name), 0o755)


def hook_cases():
    sa = os.path.join(TMP, "swaymsg-args")
    la = os.path.join(TMP, "loginctl-args")
    # sway is asked to run osyr-idle sleep-lock, and the sleep waits until the lock is on screen
    fresh()
    p, secs = hook(after="0.8")
    check("asks-sway", read(sa).strip() == f"-s {sock_of(SWAY)} exec osyr-idle sleep-lock", read(sa))
    check("waits-for-the-lock", secs >= 0.8 and f"screen locked uid={ME} sway={SWAY} by=sway" in p.stdout
          and p.returncode == 0, f"{secs:.1f} {p.stdout} {p.stderr}")
    check("logind-not-needed", not read(la))

    # already locked: at once
    fresh()
    locked_by_hand(SWAY)
    p, secs = hook(locks="none")
    check("already-locked-at-once", secs < 1.5 and "screen locked" in p.stdout, f"{secs:.1f} {p.stdout}")

    # not a lock: a ready file left by an earlier lock with no swaylock; a ready file that is a link; a swaylock of
    # another desktop
    fresh()
    open(os.path.join(RUN, str(ME), "osyr", f"ready-{SWAY}"), "w").write("\n")
    p, _ = hook(wait="1", locks="none")
    check("stale-ready-not-locked", "screen NOT locked" in p.stdout and "screen locked" not in p.stdout
          and p.returncode == 0, p.stdout)
    fresh()
    locked_by_hand(SWAY)
    target = os.path.join(TMP, "elsewhere")
    open(target, "w").write("\n")
    os.unlink(os.path.join(RUN, str(ME), "osyr", f"ready-{SWAY}"))
    os.symlink(target, os.path.join(RUN, str(ME), "osyr", f"ready-{SWAY}"))
    p, _ = hook(wait="1", locks="none")
    check("ready-link-not-followed", "screen NOT locked" in p.stdout, p.stdout)
    fresh()
    open(os.path.join(RUN, str(ME), "osyr", f"ready-{SWAY}"), "w").write("\n")
    proc(5555, ME, "swaylock", f"SWAYSOCK={sock_of(SWAY2)}\0".encode())
    p, _ = hook(wait="1", locks="none")
    check("other-desktops-swaylock-not-this-lock", "screen NOT locked" in p.stdout, p.stdout)

    # nothing locks: it gives up after the wait, says so, and lets the computer sleep (exit 0)
    fresh()
    p, secs = hook(wait="1", locks="none")
    check("gives-up-after-wait", 0.9 <= secs < 5 and f"screen NOT locked uid={ME} sway={SWAY} by=sway" in p.stdout
          and p.returncode == 0, f"{secs:.1f} {p.stdout} {p.stderr}")

    # two desktops of one person: both asked, at once (not one after the other), each confirmed by itself
    fresh(sways=(SWAY, SWAY2))
    p, secs = hook(wait="6", ask_delay="1.5", after="0.2")
    check("two-desktops-both-asked", sorted(read(sa).strip().split("\n")) ==
          sorted(f"-s {sock_of(x)} exec osyr-idle sleep-lock" for x in (SWAY, SWAY2)), read(sa))
    check("two-desktops-both-locked", f"sway={SWAY} by=sway" in p.stdout and f"sway={SWAY2} by=sway" in p.stdout
          and p.stdout.count("screen locked") == 2, p.stdout)
    check("asked-in-parallel", secs < 2.9, f"{secs:.1f}")
    fresh(sways=(SWAY, SWAY2))
    open(os.path.join(TMP, "nolock"), "w").write(f"{SWAY2}\n")
    p, _ = hook(wait="1.5")
    check("two-desktops-one-not-locked", f"screen locked uid={ME} sway={SWAY} " in p.stdout
          and f"screen NOT locked uid={ME} sway={SWAY2} " in p.stdout, p.stdout)

    # sway hangs: the wait in all still ends on time, logind is tried, NOT locked is said
    fresh()
    p, secs = hook(wait="2", locks="refuse", ask_delay="20")
    check("hung-sway-bounded", secs < 4 and read(la).strip() == "lock-sessions" and "screen NOT locked" in p.stdout,
          f"{secs:.1f} {p.stdout}")

    # sway cannot be asked (no socket, a link instead of one, or sway refuses): logind's lock instead
    fresh(sock=False)
    p, _ = hook()
    check("no-socket-logind", read(la).strip() == "lock-sessions" and not read(sa)
          and f"uid={ME} sway={SWAY} by=logind" in p.stdout and "screen locked" in p.stdout, p.stdout)
    fresh(sock=False)
    os.symlink("/dev/null", sock_of(SWAY))
    p, _ = hook()
    check("link-not-socket", not read(sa) and "by=logind" in p.stdout, p.stdout)
    fresh()
    p, _ = hook(locks="refuse")
    check("sway-refuses-logind", read(la).strip() == "lock-sessions" and "screen NOT locked" in p.stdout, p.stdout)

    # no desktop, or only the login screen (cage, uid 970): nothing to lock, at once
    fresh(sways=())
    p, secs = hook()
    check("no-desktop", "no desktop to lock" in p.stdout and secs < 1.5 and not read(sa), p.stdout)
    fresh(sways=(), uid=970)
    proc(4243, 970, "cage")
    proc(4244, 970, "sway")
    p, _ = hook()
    check("login-screen-ignored", "no desktop to lock" in p.stdout and not read(la), p.stdout)


def as_root_cases():
    """The root path: swaymsg is started as the person (uid, their group, no other groups), with a clean environment."""
    loader = importlib.machinery.SourceFileLoader("osyr_sleep_lock", HOOK)
    spec = importlib.util.spec_from_loader("osyr_sleep_lock", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    got = {}

    class FakePopen:
        def __init__(self, argv, **kw):
            got.update(kw, argv=argv)

    real_euid, real_popen = mod.os.geteuid, mod.subprocess.Popen
    mod.os.geteuid = lambda: 0
    mod.subprocess.Popen = FakePopen
    try:
        mod.ask_sway(mod.Desktop(ME, SWAY))
    finally:
        mod.os.geteuid, mod.subprocess.Popen = real_euid, real_popen
    import pwd
    check("as-root-runs-as-person", got.get("user") == ME and got.get("group") == pwd.getpwuid(ME).pw_gid
          and got.get("extra_groups") == [] and set(got.get("env", {})) == {"PATH", "XDG_RUNTIME_DIR"}
          and got.get("argv", [])[-2:] == ["exec", "osyr-idle sleep-lock"], str(got))
    check("not-root-no-user-change", os.geteuid() == 0 or mod.as_person(ME) == {})


def unit_cases():
    unit = read(UNIT)
    dropin = read(os.path.join(OVERLAY, "etc", "systemd", "system", "sleep.target.d", "osyr-sleep-lock.conf"))
    settings = {ln.split("=", 1)[0]: ln.split("=", 1)[1] for ln in unit.splitlines()
                if "=" in ln and not ln.startswith("#")}
    check("unit-before-sleep", settings.get("Before") == "sleep.target" and settings.get("Type") == "oneshot"
          and settings.get("ExecStart") == "/usr/lib/osyr/osyr-sleep-lock" and "Wants=osyr-sleep-lock.service" in dropin)
    check("hook-executable", os.access(HOOK, os.X_OK))
    # the sandbox must not hide /run/user (sway's socket, the ready files) or /proc (desktops, SWAYSOCK of swaylock),
    # nor take away the change to the person's uid
    hiding = [k for k in ("ProtectHome", "ProtectProc", "ProcSubset", "PrivateUsers", "InaccessiblePaths",
                          "TemporaryFileSystem", "RestrictAddressFamilies", "User", "DynamicUser",
                          "CapabilityBoundingSet", "SystemCallFilter") if k in settings]
    check("sandbox-keeps-run-user-and-proc", not hiding and settings.get("ProtectSystem") == "strict"
          and settings.get("PrivateTmp") == "yes", str(hiding))
    # the hook's whole wait fits in the unit's time, with room to log NOT locked
    src = read(HOOK)
    wait = float(src.split('"OSYR_SLEEP_LOCK_WAIT", "')[1].split('"')[0])
    tmo = float(settings.get("TimeoutStartSec", "0"))
    check("timeout-leaves-time-to-log", tmo >= wait + 5, f"{wait} {tmo}")
    # swayidle no longer asks logind for a sleep inhibitor it cannot get (the "Permission denied" at every start)
    idle = read(os.path.join(OVERLAY, "usr", "bin", "osyr-idle"))
    check("swayidle-no-before-sleep", "exec swayidle" in idle and "before-sleep '" not in idle)


def root_case():
    """As root, in a transient unit with the service's own sandbox settings: swaymsg (a stand-in that only connects)
    reaches a socket in /run/user as the person, and the hook reads the ready file there. The listener is this test,
    outside the sandbox: it checks who connected (SO_PEERCRED) and then "locks"."""
    if os.environ.get("OSYR_TEST_ROOT") != "1":
        return
    if subprocess.run(["sudo", "-n", "true"], capture_output=True).returncode != 0 or not shutil.which("systemd-run"):
        print("sleeplock: OSYR_TEST_ROOT=1 but no sudo -n or systemd-run: root case skipped")
        return
    import struct
    base = tempfile.mkdtemp(prefix="osyr-sleeplock-root-", dir=f"/run/user/{ME}")
    try:
        run = os.path.join(base, "run-user")
        fake_proc = os.path.join(base, "proc")
        os.makedirs(os.path.join(run, str(ME), "osyr"))
        proc(SWAY, ME, "sway", where=fake_proc)
        sock = sock_of(SWAY, run=run)
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(sock)
        srv.listen(1)
        srv.settimeout(15)
        seen = {}

        def serve():
            try:
                c, _ = srv.accept()
                cred = c.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
                seen["uid"] = struct.unpack("3i", cred)[1]
                seen["data"] = c.recv(200)
                c.close()
                open(os.path.join(run, str(ME), "osyr", f"ready-{SWAY}"), "w").write("\n")
                proc(SWAY + 1, ME, "swaylock", f"SWAYSOCK={sock}\0".encode(), where=fake_proc)
            except OSError as e:
                seen["error"] = str(e)
        t = threading.Thread(target=serve)
        t.start()
        stand = os.path.join(base, "swaymsg")
        with open(stand, "w") as f:
            f.write("#!/usr/bin/python3 -I\nimport socket, sys\ns = socket.socket(socket.AF_UNIX)\n"
                    "s.connect(sys.argv[2])\ns.send(' '.join(sys.argv[3:]).encode())\n")
        os.chmod(stand, 0o755)
        props = [f"--property={ln.strip()}" for ln in read(UNIT).split("[Service]")[1].splitlines()
                 if "=" in ln and not ln.startswith("#") and ln.split("=")[0] not in ("Type", "ExecStart")]
        p = subprocess.run(["sudo", "-n", "systemd-run", "--quiet", "--wait", "--pipe", "--collect", *props,
                            f"--setenv=OSYR_PROC={fake_proc}", f"--setenv=OSYR_RUN_USER={run}",
                            f"--setenv=OSYR_SWAYMSG={stand}", "--setenv=OSYR_LOGINCTL=/bin/false",
                            "--setenv=OSYR_SLEEP_LOCK_WAIT=4", "/usr/bin/python3", "-I", HOOK],
                           capture_output=True, text=True, timeout=60)
        t.join(16)
        srv.close()
        check("root-sandbox-locks", seen.get("uid") == ME and seen.get("data") == b"exec osyr-idle sleep-lock"
              and f"screen locked uid={ME} sway={SWAY} by=sway" in p.stdout, f"{seen} {p.stdout} {p.stderr}")
    finally:
        shutil.rmtree(base, ignore_errors=True)


def main():
    stand_ins()
    hook_cases()
    as_root_cases()
    unit_cases()
    root_case()
    print(f"sleeplock cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
