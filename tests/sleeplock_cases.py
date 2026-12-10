#!/usr/bin/env python3
"""OSYR — the screen locks before the computer sleeps, and the sleep waits for it (osyr-sleep-lock; no root, no sway)

Usage: tests/sleeplock_cases.py     prints the cases that fail; exit code 1 if any.
A made-up /proc (sway, swaylock, the login screen's cage) and runtime folder, with stand-ins for swaymsg and loginctl:
swaymsg writes its arguments and, when told to, "locks" (writes swaylock's ready file and adds a swaylock process)
after a moment, the way osyr-idle sleep-lock does in the person's session.
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
HOOK = os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr-sleep-lock")
TMP = tempfile.mkdtemp(prefix="osyr-sleeplock-")
PROC = os.path.join(TMP, "proc")
RUN = os.path.join(TMP, "run-user")
BIN = os.path.join(TMP, "bin")
ME = os.getuid()          # (the person of these cases: the hook only changes user when it runs as root)
SWAY_PID = 4242
bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def proc(pid, uid, comm):
    d = os.path.join(PROC, str(pid))
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "comm"), "w").write(comm + "\n")
    open(os.path.join(d, "status"), "w").write(f"Name:\t{comm}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n")


def read(p):
    try:
        return open(p).read()
    except OSError:
        return ""


def fresh(sway=True, sock=True, uid=ME, comm="sway"):
    """A clean world: one desktop (or none), its runtime folder and sway's socket."""
    for d in (PROC, RUN):
        shutil.rmtree(d, ignore_errors=True)
    for p in ("swaymsg-args", "loginctl-args"):
        if os.path.exists(os.path.join(TMP, p)):
            os.unlink(os.path.join(TMP, p))
    os.makedirs(PROC)
    os.makedirs(os.path.join(RUN, str(uid), "osyr"))
    proc(1, 0, "systemd")
    if sway:
        proc(SWAY_PID, uid, comm)
    if sock:
        s = socket.socket(socket.AF_UNIX)
        s.bind(os.path.join(RUN, str(uid), f"sway-ipc.{uid}.{SWAY_PID}.sock"))
        s.close()


def hook(wait="2", locks="after", after="0.3"):
    """The hook, run once. (The stand-ins read what to do from files: the hook gives swaymsg a clean environment.)"""
    open(os.path.join(TMP, "locks"), "w").write(locks)
    open(os.path.join(TMP, "after"), "w").write(after)
    e = dict(os.environ, OSYR_PROC=PROC, OSYR_RUN_USER=RUN, OSYR_SWAYMSG=os.path.join(BIN, "swaymsg"),
             OSYR_LOGINCTL=os.path.join(BIN, "loginctl"), OSYR_SLEEP_LOCK_WAIT=wait)
    t = time.monotonic()
    p = subprocess.run([sys.executable, "-I", HOOK], env=e, capture_output=True, text=True, timeout=30)
    return p, time.monotonic() - t


def main():
    os.makedirs(BIN)
    # locks "after": the lock comes up that many seconds after sway is asked; "none": sway takes it, nothing locks;
    # refuse: sway does not answer
    locker = f'''( sleep "$(cat {TMP}/after)"
  echo > "{RUN}/{ME}/osyr/ready"
  mkdir -p "{PROC}/5555"; echo swaylock > "{PROC}/5555/comm"
  printf 'Name:\\tswaylock\\nUid:\\t{ME}\\t{ME}\\t{ME}\\t{ME}\\n' > "{PROC}/5555/status" ) &'''
    stand_ins = (("swaymsg", f'''echo "$@" >> {TMP}/swaymsg-args
case "$(cat {TMP}/locks)" in refuse) exit 1 ;; none) exit 0 ;; esac
{locker}
exit 0'''),
                 ("loginctl", f'''echo "$@" >> {TMP}/loginctl-args
case "$(cat {TMP}/locks)" in none|refuse) exit 0 ;; esac
{locker}
exit 0'''))
    for name, body in stand_ins:
        with open(os.path.join(BIN, name), "w") as f:
            f.write(f"#!/bin/sh\n{body}\n")
        os.chmod(os.path.join(BIN, name), 0o755)
    sock = os.path.join(RUN, str(ME), f"sway-ipc.{ME}.{SWAY_PID}.sock")

    # sway is asked to run osyr-idle sleep-lock, and the sleep waits until the lock is on screen
    fresh()
    p, secs = hook(after="0.8")
    check("asks-sway", read(os.path.join(TMP, "swaymsg-args")).strip() == f"-s {sock} exec osyr-idle sleep-lock",
          read(os.path.join(TMP, "swaymsg-args")))
    check("waits-for-the-lock", secs >= 0.8 and f"screen locked uid={ME} by=sway" in p.stdout and p.returncode == 0,
          f"{secs:.1f} {p.stdout} {p.stderr}")
    check("logind-not-needed", not read(os.path.join(TMP, "loginctl-args")))

    # already locked: at once (osyr-idle does nothing the second time)
    fresh()
    open(os.path.join(RUN, str(ME), "osyr", "ready"), "w").write("\n")
    proc(5555, ME, "swaylock")
    p, secs = hook(locks="none")
    check("already-locked-at-once", secs < 1.5 and "screen locked" in p.stdout, f"{secs:.1f} {p.stdout}")

    # a ready file left by an earlier lock, with no swaylock running, is not a lock
    fresh()
    open(os.path.join(RUN, str(ME), "osyr", "ready"), "w").write("\n")
    p, secs = hook(wait="1", locks="none")
    check("stale-ready-not-locked", "screen NOT locked" in p.stdout and "screen locked" not in p.stdout
          and p.returncode == 0, p.stdout)

    # nothing locks: it gives up after the wait, says so, and lets the computer sleep (exit 0)
    fresh()
    p, secs = hook(wait="1", locks="none")
    check("gives-up-after-wait", 0.9 <= secs < 5 and f"screen NOT locked uid={ME} by=sway" in p.stdout
          and p.returncode == 0, f"{secs:.1f} {p.stdout} {p.stderr}")

    # sway cannot be asked (no socket, a link instead of one, or sway refuses): logind's lock instead
    fresh(sock=False)
    p, _ = hook()
    check("no-socket-logind", read(os.path.join(TMP, "loginctl-args")).strip() == "lock-sessions"
          and not read(os.path.join(TMP, "swaymsg-args")) and f"uid={ME} by=logind" in p.stdout, p.stdout)
    fresh(sock=False)
    os.symlink("/dev/null", sock)
    p, _ = hook()
    check("link-not-socket", not read(os.path.join(TMP, "swaymsg-args")) and "by=logind" in p.stdout, p.stdout)
    fresh()
    p, _ = hook(locks="refuse")
    check("sway-refuses-logind", read(os.path.join(TMP, "loginctl-args")).strip() == "lock-sessions"
          and "screen NOT locked" in p.stdout, p.stdout)

    # no desktop, or only the login screen (cage, uid 970): nothing to lock, at once
    fresh(sway=False, sock=False)
    p, secs = hook()
    check("no-desktop", "no desktop to lock" in p.stdout and secs < 1.5 and not read(os.path.join(TMP, "swaymsg-args")),
          p.stdout)
    fresh(uid=970, comm="cage", sock=False)
    proc(4243, 970, "sway")
    p, secs = hook()
    check("login-screen-ignored", "no desktop to lock" in p.stdout and not read(os.path.join(TMP, "loginctl-args")),
          p.stdout)

    # the unit: part of sleep.target, finished before it, a oneshot that waits; enabled by a drop-in (code updates)
    unit = read(os.path.join(OVERLAY, "etc", "systemd", "system", "osyr-sleep-lock.service"))
    dropin = read(os.path.join(OVERLAY, "etc", "systemd", "system", "sleep.target.d", "osyr-sleep-lock.conf"))
    check("unit-before-sleep", "Before=sleep.target" in unit and "Type=oneshot" in unit
          and "ExecStart=/usr/lib/osyr/osyr-sleep-lock" in unit and "Wants=osyr-sleep-lock.service" in dropin)
    check("hook-executable", os.access(HOOK, os.X_OK))
    # swayidle no longer asks logind for a sleep inhibitor it cannot get (the "Permission denied" at every start)
    idle = read(os.path.join(OVERLAY, "usr", "bin", "osyr-idle"))
    check("swayidle-no-before-sleep", "exec swayidle" in idle and "before-sleep '" not in idle)

    print(f"sleeplock cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
