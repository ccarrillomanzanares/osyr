"""The person's own systemd user units, once their encrypted home is open (docs/MULTIUSER-PLAN.md 2.3.2, "User units
after the home opens").

Why: at login pam_systemd starts the person's user manager (user@UID.service) and waits for it, and only then does
pam_osyr_home.so open the home (the key is added about 3 s later: argon2id is slow on purpose). The manager reads its
unit folders and computes what default.target wants when it starts: with the home still locked, ~/.config/systemd/user
(the person's own services, timers, paths, drop-ins, and the `systemctl --user enable` links, even to units shipped in
/usr/lib/systemd/user) and ~/.config/environment.d cannot be read, and the conditions of the shipped units that look in
the home (osyr-call.service: ConditionPathExists=%h/...) are false. So nothing the person enabled started at login
(17 Dec 2026, a laptop on v0.60/v0.61: two enabled units ran only after a `systemctl --user restart` by hand).

What this does, run AS THE PERSON by the session once the home is open (osyr-session --login for the login screen,
/etc/profile.d/osyr-home.sh for a text console; never when the home stayed locked):

  1. `systemctl --user daemon-reload`: the manager reads its unit folders, the enable links and environment.d again,
     now readable (the generators run again too).
  2. It walks what default.target pulls in (Wants, Requires, Upholds), down through every unit that is running or
     still waiting to start, and starts, with --no-block, one by one, each unit there that this manager has NEVER started:
     inactive, no job, and InactiveExitTimestampMonotonic 0 (systemd keeps it across a reload). Those are the units
     that were invisible at its start and the ones whose condition was false then.

  3. WirePlumber's state (22 Dec 2026, a laptop on v0.72: "failed to create directory ~/.local/state/wireplumber:
     Required key not available" at login, then "could not save stream-properties/default-routes" all session, so the
     volumes, the microphone's level, the routes and the default device were forgotten at every restart): WirePlumber
     starts with the manager, before the home opens, and does not try again. Now the folder is made here, once the
     home is open, and WirePlumber is restarted ONCE when its own journal of this boot shows that failure (it has
     played nothing yet: this is the start of the login). No failure in the journal (a locked home that never was, or
     a build that logs nothing): left alone. The login screen's WirePlumber (another account) is not this program's.

Nothing starts twice: a unit that runs, ran (a oneshot that finished), failed, or was stopped by the person has a
non-zero timestamp and is left alone; a unit with a job already queued is left to it. (A plain
`systemctl --user start default.target` would not do: systemd 259, tested 17 Dec 2026, starts a oneshot that already
ran again and does not pull the new wants of timers.target, which is already active.) Runs are serialised with a lock
in $XDG_RUNTIME_DIR/osyr, so two logins at once do not both start the same unit. A unit a running unit wants is
started as at boot; drop-ins of a unit that is already running take effect at its next restart.

Never fails the login: every error is a trace line (tool "user-units") and exit 0.
"""
import contextlib
import fcntl
import os
import re
import shlex
import subprocess
import time

from . import trace

ROOT = "default.target"
# The kinds of unit a login starts; others (slices, scopes, devices, mounts) are neither walked nor started
KINDS = (".service", ".timer", ".socket", ".path", ".target")
RUNNING = ("active", "activating", "reloading", "refreshing")
PROPS = ("Id", "LoadState", "ActiveState", "InactiveExitTimestampMonotonic", "Job", "RefuseManualStart",
         "Wants", "Requires", "Upholds")
DEPS = ("Wants", "Requires", "Upholds")
MAX_UNITS = 1000          # a bound on the walk (a person's manager has a few dozen)
UNIT_NAME = re.compile(r"[A-Za-z0-9:_.\\@-]{1,255}")
TIMEOUT = 90


def systemctl(*args):
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=TIMEOUT,
                          stdin=subprocess.DEVNULL)


def show(names):
    """[{property: value}] for the units named, in systemctl's order (one block per unit, a blank line between)."""
    p = systemctl("show", "-p", ",".join(PROPS), "--", *names)
    if p.returncode != 0:
        raise RuntimeError("SHOW_FAILED")
    units, cur = [], {}
    for line in p.stdout.splitlines():
        if not line.strip():
            if cur:
                units.append(cur)
            cur = {}
            continue
        k, _, v = line.partition("=")
        cur[k] = v
    if cur:
        units.append(cur)
    return units


def names_of(value):
    """The unit names of a dependency property as `systemctl show` prints it: plain, or in double quotes with each
    backslash doubled ("tpl@a\\x2db.service", a name systemd-escape made). shlex's POSIX rules undo exactly that;
    the name keeps its own \\xNN, as systemd does. [] for a value that cannot be read."""
    try:
        return shlex.split(value)
    except ValueError:
        return []


def to_start(show_=show, stats=None):
    """The units default.target pulls in that this manager never started, in the order the walk found them.
    stats (a dict) gets "skipped": names that are not unit names, and "cut": 1 when MAX_UNITS ended the walk."""
    stats = {} if stats is None else stats
    stats.setdefault("skipped", 0)
    stats.setdefault("cut", 0)
    seen, frontier, todo = {ROOT}, [ROOT], []
    while frontier:
        found = []
        for u in show_(frontier):
            name = u.get("Id", "")
            if u.get("LoadState") != "loaded" or not name.endswith(KINDS):
                continue
            state = u.get("ActiveState", "")
            never = (state == "inactive" and u.get("InactiveExitTimestampMonotonic", "") == "0")
            if never and not u.get("Job") and u.get("RefuseManualStart") != "yes":
                todo.append(name)
            if not (never or state in RUNNING):
                continue     # ran and stopped, or failed: what it wants is not this login's business
            for prop in DEPS:
                for dep in names_of(u.get(prop, "")):
                    if dep in seen or not dep.endswith(KINDS):
                        continue
                    if not UNIT_NAME.fullmatch(dep):
                        stats["skipped"] += 1
                        continue
                    if len(seen) >= MAX_UNITS:
                        stats["cut"] = 1
                        continue
                    seen.add(dep)
                    found.append(dep)
        frontier = found
    return todo


@contextlib.contextmanager
def runtime_lock():
    """An exclusive lock in $XDG_RUNTIME_DIR/osyr (the person's own tmpfs folder, gone with their last session)."""
    d = os.path.join(os.environ["XDG_RUNTIME_DIR"], "osyr")
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd = os.open(os.path.join(d, "user-units.lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def refresh(stats=None):
    """daemon-reload, then the never-started units, each started on its own (--no-block: only the queueing can fail,
    e.g. a unit that requires one that does not exist; that unit is counted as failed and the others still start).
    Returns the code; stats (a dict) gets started, failed, skipped and cut."""
    stats = {} if stats is None else stats
    for k in ("started", "failed", "skipped", "cut"):
        stats.setdefault(k, 0)
    if os.getuid() == 0:
        return "ROOT"
    if not os.path.realpath(__file__).startswith("/usr/lib/osyr/") and os.environ.get("OSYR_USER_UNITS_TREE") != "1":
        return "NOT_IMAGE"          # (the tree's copy, run by a test on a developer's machine: never their manager)
    if os.environ.get("OSYR_HOME_LOCKED") == "1":
        return "HOME_LOCKED"
    rt = os.environ.get("XDG_RUNTIME_DIR", "")
    if not rt or not os.path.isdir(rt):
        return "NO_MANAGER"         # (an ssh login: no logind session, no user manager of its own)
    with runtime_lock():
        p = systemctl("daemon-reload")
        if p.returncode != 0:
            return "RELOAD_FAILED"
        # A unit whose queueing fails stays never-started, so the next login tries it again and counts it again:
        # systemd keeps no mark of a refused start to tell it apart (a unit that started and then failed has its
        # time and is left alone).
        for name in to_start(stats=stats):
            if systemctl("start", "--no-block", "--", name).returncode == 0:
                stats["started"] += 1
            else:
                stats["failed"] += 1
        try:
            wp = wireplumber_state(stats)
        except Exception as e:  # noqa: BLE001 (never the login's problem)
            wp = type(e).__name__.upper()[:30]
        stats["wireplumber_state"] = wp
        return "PARTIAL" if stats["failed"] else "OK"


WP_UNIT = "wireplumber.service"
WP_FAILED = re.compile(r"failed to create directory|could not save|Required key not available", re.I)


def journal_has_failure():
    """Does the journal of the person's WirePlumber, of its current run only (its InvocationID), show it could not use
    its state folder? (Counts only: the
    text is never kept.)"""
    inv = systemctl("show", "-p", "InvocationID", "--value", WP_UNIT)
    inv_id = inv.stdout.strip() if inv.returncode == 0 else ""
    if not re.fullmatch(r"[0-9a-f]{32}", inv_id):
        return False            # (no running instance to judge)
    # only the instance running now: a later login of the same boot must not restart a healthy WirePlumber
    p = subprocess.run(["journalctl", "--user", "-o", "cat", "--no-pager", "-n", "300",
                        f"_SYSTEMD_INVOCATION_ID={inv_id}"],
                       capture_output=True, text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
    return p.returncode == 0 and bool(WP_FAILED.search(p.stdout))


def wireplumber_state(stats=None):
    """The state folder of the person's WirePlumber, once the home is open: made (0700), and WirePlumber restarted once
    when it started before the home and failed on it. Returns "NONE" (nothing to do), "MADE" (folder made, no failure
    seen), "RESTARTED" or "RESTART_FAILED"."""
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    folder = os.path.join(base, "wireplumber")
    made = not os.path.isdir(folder)
    try:
        os.makedirs(folder, mode=0o700, exist_ok=True)
    except OSError:
        return "NONE"           # (the home is not writable: nothing to mend here)
    if systemctl("is-active", "--quiet", WP_UNIT).returncode != 0:
        return "MADE" if made else "NONE"
    if not journal_has_failure():
        return "MADE" if made else "NONE"
    ok = systemctl("restart", "--no-block", WP_UNIT).returncode == 0
    if stats is not None:
        stats["wireplumber"] = 1 if ok else 0
    return "RESTARTED" if ok else "RESTART_FAILED"


def detail(stats):
    """Counts only (docs/TRACES.md): "2 started, 1 failed, 0 skipped" and ", walk cut" when MAX_UNITS ended it."""
    d = f"{stats.get('started', 0)} started, {stats.get('failed', 0)} failed, {stats.get('skipped', 0)} skipped"
    d += ", walk cut" if stats.get("cut") else ""
    wp = stats.get("wireplumber_state")
    return d + (f", wireplumber {wp.lower()}" if wp in ("RESTARTED", "RESTART_FAILED") else "")


def main():
    start = time.monotonic()
    stats = {}
    try:
        code = refresh(stats)
    except RuntimeError as e:
        code = str(e)
    except Exception as e:  # noqa: BLE001  (never the login's problem: its kind only, e.g. TIMEOUTEXPIRED)
        code = type(e).__name__.upper()[:39]
    seconds = round(time.monotonic() - start, 2)
    event = {"OK": "ok", "PARTIAL": "partial", "ROOT": "skip", "HOME_LOCKED": "skip", "NO_MANAGER": "skip",
             "NOT_IMAGE": "skip"}.get(code, "fail")
    trace.record("user-units", event, code, seconds, detail(stats))
    return 0
