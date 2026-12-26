#!/usr/bin/env python3
"""Administration doubles: stand-ins for systemctl, journalctl, df, du, sudo, the
process tools (ps, pgrep, pidof, top, uptime, kill, pkill, killall) and
timedatectl, so that the tasks of a system administrator (a service that
fails, a log to read, a disk that is full, a program that hogs the processor)
can be set up and checked with no real system.
A prototype: see docs/TRAINING-READINESS.md. The users, the groups and the owners of
files are in accounts.py, under the same names and the same sudo.

One program under several names, like hw.py and in the same state file
($OSYR_DOUBLES_STATE, from the scenario). The pretend system is the
scenario's "system" table:

  "system": {
    "password": "osyr",                      what sudo accepts
    "services": {
      "cups": {"description": "CUPS Scheduler", "state": "failed", "enabled": true,
               "log": ["Listening on port 631", "err: Unknown directive Lisen on line 12"],
               "needs": [{"file": "/etc/cups/cupsd.conf", "lacks": "Lisen"}],
               "error": ["err: Unable to read /etc/cups/cupsd.conf"]}
    },
    "journal": ["kernel: usb 1-2: new device"],  lines of no service
    "disks": [{"mount": "/home", "device": "/dev/sda3", "size": "20G", "other": "12G",
               "track": "/home/osyr"}],      used = other + the files under 'track'
    "processes": [{"pid": 3120, "name": "tracker-miner", "cmd": "/usr/bin/tracker-miner --index",
                   "user": "osyr", "cpu": 97.0, "mem": 3.1}],   programs of no service
    "clock": {"timezone": "Europe/Madrid", "ntp": true, "service": "chronyd"}
  }

The processes are a list made up on every call: the ones every OSYR laptop has
(BASE), one per active service (its "process", "user" and "command") and the
scenario's own. Nothing really runs. Ending a service's process stops the
service (a service with "restart": true comes back, as with Restart=always);
ending one of the scenario's removes it; ending one of the base is written down
in "killed". A number that is in none of the three is a real process of the
session and gets the real signal. The clock is in step when "ntp" is on and its
"service", if the scenario has it, is active.

A service's own program can be a double too: 'admin.py daemon NAME -t' checks
the service's "needs" as 'nginx -t' or 'sshd -t' would check a configuration.

A service starts only if all its "needs" hold: {"file": P, "contains": T},
{"file": P, "lacks": T} (the file's commented lines do not count), {"exists": P}, {"missing": P}, {"service": NAME}
(that one is active), {"free": MOUNT, "min": "500M"}, {"any": [need, ...]} (one of
them is enough: a fault with more than one repair). Otherwise it fails and
writes its "error" lines in its log. What 'systemctl start' says then is systemd's, by the
Type= of the service's unit file if the scenario has one: a simple service (no file, no
Type=, simple, exec, idle) counts as started as soon as its program is launched, so the
command says nothing and returns 0, and the failure is in 'systemctl status' and in the
journal; one that systemd waits for (oneshot, forking, notify, dbus) gives 'Job for
NAME.service failed ...' and 1. Changing a service needs root (without it, 'Access denied':
the image has no polkit to ask): sudo
checks the password, remembers it for five minutes and runs the command with
OSYR_DOUBLE_ROOT=1. In a session with a whole system the files under /etc are
closed to writing (OSYR_SYSTEM_LOCKED=1, see sandbox/inside.sh) and sudo opens
them while its command runs; the rest of the system's files are the session's
and can be written without it, which a real system would refuse.

Standard library only.
"""
import calendar
import contextlib
import copy
import getpass
import json
import os
import re
import signal
import subprocess
import sys
import time
import zlib

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from hw import Machine, die  # noqa: E402
import accounts  # noqa: E402
import disks  # noqa: E402
import timers  # noqa: E402

ROOT = os.environ.get("OSYR_DOUBLE_ROOT") == "1"
HOST = "osyr"
UNITS = {"": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}


def size(text):
    text = str(text).strip().upper().rstrip("B")
    unit = text[-1] if text and text[-1] in UNITS else ""
    return int(float(text[:len(text) - len(unit)] or 0) * UNITS[unit])


def human(n):
    for unit in ("", "K", "M", "G", "T"):
        if n < 1024 or unit == "T":
            return f"{n:.0f}{unit}" if n >= 10 or unit == "" else f"{n:.1f}{unit}"
        n /= 1024


def system(s):
    sysm = s.setdefault("system", {})
    sysm.setdefault("services", {})
    return sysm


def unit(name):
    return name[:-len(".service")] if name.endswith(".service") else name


def tree_size(root):
    total = 0
    for base, _, files in os.walk(root):
        for f in files:
            try:
                total += os.lstat(os.path.join(base, f)).st_size
            except OSError:
                pass
    return total


def disk_used(d):
    return min(size(d["size"]), size(d.get("other", 0)) + (tree_size(d["track"]) if d.get("track") else 0)
               + size(d.get("used", 0)))


disks.USED = disk_used


def holds(need, sysm):
    """Whether one condition of a service holds."""
    if "file" in need:
        try:
            with open(need["file"]) as f:
                # a commented line is not a setting: commenting a bad one out repairs the file
                text = "".join(line for line in f if not line.lstrip().startswith(("#", ";")))
        except OSError:
            return False
        return (need.get("contains") is None or need["contains"] in text) and \
               (need.get("lacks") is None or need["lacks"] not in text)
    if "exists" in need:
        return os.path.exists(need["exists"])
    if "missing" in need:
        return not os.path.exists(need["missing"])
    if "service" in need:
        return sysm["services"].get(need["service"], {}).get("state") == "active"
    if "free" in need:
        d = next((x for x in sysm.get("disks", []) if x["mount"] == need["free"]), None)
        return d is None or size(d["size"]) - disk_used(d) >= size(need.get("min", 0))
    if "any" in need:
        return any(holds(n, sysm) for n in need["any"])
    return True


def pid_of(name, svc):
    """A service's process number: the scenario's, or one that stays the same for the name."""
    return svc.get("pid") or 1000 + zlib.crc32(name.encode()) % 1900 + 17 * svc.get("restarts", 0)


def log(svc, *lines):
    svc.setdefault("log", []).extend(lines)


STARTING = ("start", "stop", "restart", "reload", "try-restart", "reload-or-restart")
WAITED_FOR = ("oneshot", "forking", "notify", "notify-reload", "dbus")


def waited_for(name):
    """Whether 'systemctl start' waits for the service's program before it answers: the Type= of its
    unit file. With no file (the real image gets a plain ExecStart= one) or no Type=, it is simple."""
    path = timers.find_unit(name + ".service", False)
    kind = (timers.read_unit(path).get("Service", {}).get("Type") or ["simple"])[-1] if path else "simple"
    return kind.lower() in WAITED_FOR


def start(name, svc, sysm):
    """Starts a service; False if it failed. What systemctl says about a failure depends on waited_for()."""
    if all(holds(n, sysm) for n in svc.get("needs", [])):
        # (a copy of its program started by hand gives way: the pretend system is kind here)
        sysm["processes"] = [p for p in sysm.get("processes", [])
                             if not (p.get("by_hand") and p["name"] == svc.get("process", name))]
        if not sysm["processes"]:
            del sysm["processes"]
        svc["state"] = "active"
        svc["since"] = time.time()
        log(svc, f"Started {svc.get('description', name)}.")
        return True
    svc["state"] = "failed"
    errors = svc.get("error", ["err: start request failed"])
    if waited_for(name):
        log(svc, *errors, f"err: {name}.service: Main process exited, code=exited, status=1/FAILURE",
            f"err: Failed to start {svc.get('description', name)}.")
    else:       # a simple service: started, and then its program ends
        log(svc, f"Started {svc.get('description', name)}.", *errors,
            f"err: {name}.service: Main process exited, code=exited, status=1/FAILURE",
            f"err: {name}.service: Failed with result 'exit-code'.")
    return False


# --- systemctl ----------------------------------------------------------------------

def moment(i, total):
    """A plausible time for log line i of total: the last one a little before now."""
    return time.time() - 7 * (total - i)


# The month as journalctl writes it in the locale it runs in (LC_ALL, LC_TIME, LANG): "déc." in French, "des." in
# Catalan; English in C and en
MONTHS = {"fr": "janv. févr. mars avril mai juin juil. août sept. oct. nov. déc.",
          "ca": "gen. febr. març abr. maig juny jul. ag. set. oct. nov. des.",
          "es": "ene feb mar abr may jun jul ago sep oct nov dic",
          "de": "Jan Feb Mär Apr Mai Jun Jul Aug Sep Okt Nov Dez"}


def stamp(when):
    loc = (os.environ.get("LC_ALL") or os.environ.get("LC_TIME") or os.environ.get("LANG") or "C")[:2]
    t = time.localtime(when)
    if loc in MONTHS:
        return f"{MONTHS[loc].split()[t.tm_mon - 1]} {t.tm_mday:02d} " + time.strftime("%H:%M:%S", t)
    return time.strftime("%b %d %H:%M:%S", t)


def lines_of(name, svc):
    """A service's log as the journal's lines: [(is an error, the line, its time)]."""
    out, total = [], len(svc.get("log", []))
    for i, text in enumerate(svc.get("log", [])):
        err = text.startswith("err: ")
        out.append((err, f"{stamp(moment(i, total))} {HOST} {svc.get('process', name)}[{pid_of(name, svc)}]: "
                         f"{text[5:] if err else text}", moment(i, total)))
    return out


def status(name, svc):
    state = svc.get("state", "inactive")
    mark = {"active": "●", "failed": "×"}.get(state, "○")
    enabled = "enabled" if svc.get("enabled", True) else "disabled"
    sub = {"active": "active (running)", "failed": "failed (Result: exit-code)"}.get(state, "inactive (dead)")
    print(f"{mark} {name}.service - {svc.get('description', name)}")
    print(f"     Loaded: loaded (/usr/lib/systemd/system/{name}.service; {enabled}; preset: enabled)")
    print(f"     Active: {sub}")
    if state == "active":
        print(f"   Main PID: {pid_of(name, svc)} ({svc.get('process', name)})")
    print()
    for _, text, _ in lines_of(name, svc)[-10:]:
        print(text)
    return {"active": 0}.get(state, 3)


def systemctl(argv):
    args = [a for a in argv if not a.startswith("-")]
    flags = [a for a in argv if a.startswith("-")]
    verb = args[0] if args else "list-units"
    # The timers, the user's own units and the services that are only a file: timers.py
    rc_timers = 0
    if "--user" in flags or verb == "list-timers" or "--type=timer" in flags or flags[-2:-1] == ["-t"] and "timer" in args:
        return timers.systemctl([a for a in argv if a != "timer"])
    if not ROOT:
        # No polkit on the image: systemd refuses whoever is not root, and these before it looks at the units
        if verb in ("enable", "disable", "reenable", "mask", "unmask") and len(args) > 1:
            die(f"Failed to {verb} unit: Access denied")
        if verb in ("daemon-reload", "daemon-reexec"):
            die("Failed to reload daemon: Access denied" if verb == "daemon-reload" else "Reexecute daemon failed: Access denied")
    if len(args) > 1:
        with Machine() as s:
            known = set(system(copy.deepcopy(s))["services"])
        if "crond" in known:
            known.add("cron")           # its alias, a file in the image: not a unit of timers.py
        theirs, rest = timers.is_mine(argv, known)
        if theirs:
            rc_timers = timers.systemctl(argv, names=theirs)
            if not rest:
                return rc_timers
            args = [verb] + rest
    names = [unit(a) for a in args[1:]]
    quiet = "-q" in flags or "--quiet" in flags
    with Machine() as s:
        sysm = system(s)
        services = sysm["services"]
        if "cron" not in services and "crond" in services:      # OSYR's crond.service has Alias=cron.service
            if verb == "enable" and "cron" in names:
                # ... as a link in /etc/systemd/system, and 'systemctl enable' takes no link: nothing is done
                die("Failed to enable unit: Refusing to operate on linked unit file cron.service")
            names = ["crond" if n == "cron" else n for n in names]
        if verb == "list-units" or (not args and flags):
            failed = "--failed" in flags or "--state=failed" in flags
            print("  UNIT                         LOAD   ACTIVE   SUB     DESCRIPTION")
            n = 0
            for name, svc in sorted(services.items()):
                state = svc.get("state", "inactive")
                if failed and state != "failed" or (state == "inactive" and "--all" not in flags and not failed):
                    continue
                n += 1
                # (a service that crashes and is started again by systemd: "activating auto-restart" between times)
                sub = svc.get("sub") or {"active": "running", "failed": "failed"}.get(state, "dead")
                print(f"{'●' if state == 'failed' else ' '} {name + '.service':<28} loaded {state:<8} {sub:<7} "
                      f"{svc.get('description', name)}")
            print(f"\n{n} loaded units listed.")
            return 0
        if verb in ("daemon-reload", "daemon-reexec", "reset-failed"):
            return 0
        if verb in ("reboot", "poweroff", "suspend", "halt"):
            if not ROOT:
                die(f"Call to {verb.capitalize()} failed: Access denied")
            sysm["asked_to"] = verb
            return 0
        if not names:
            die(f"systemctl: '{verb}' needs a unit name" if verb in (
                "status", "start", "stop", "restart", "reload", "enable", "disable", "is-active", "is-enabled",
                "is-failed", "show", "cat") else f"Unknown command verb '{verb}'.")
        rc = 0
        for name in names:
            svc = services.get(name)
            if svc is None:
                if verb.startswith("is-"):
                    print("inactive" if verb == "is-active" else "not-found")
                    rc = 4
                    continue
                if verb in ("enable", "disable"):
                    print(f"Failed to {verb} unit: Unit {name}.service does not exist", file=sys.stderr)
                    rc = max(rc, 1)
                elif verb in STARTING:
                    print(f"Failed to {verb} {name}.service: Unit {name}.service "
                          f"{'not loaded' if verb == 'stop' else 'not found'}.", file=sys.stderr)
                    rc = max(rc, 5)
                else:
                    print(f"Unit {name}.service could not be found.", file=sys.stderr)
                    rc = max(rc, 4 if verb == "status" else 5)
                continue
            state = svc.get("state", "inactive")
            if verb == "status":
                rc = max(rc, status(name, svc))
            elif verb == "is-active":
                if not quiet:
                    print(state)
                rc = max(rc, 0 if state == "active" else 3)
            elif verb == "is-failed":
                if not quiet:
                    print(state)
                rc = max(rc, 0 if state == "failed" else 1)
            elif verb == "is-enabled":
                if not quiet:
                    print("enabled" if svc.get("enabled", True) else "disabled")
                rc = max(rc, 0 if svc.get("enabled", True) else 1)
            elif verb in ("show", "cat"):
                print(("\n" if name != names[0] else "") + f"Id={name}.service\nDescription={svc.get('description', name)}\nActiveState={state}\n"
                      f"UnitFileState={'enabled' if svc.get('enabled', True) else 'disabled'}\n"
                      f"NRestarts={int(svc.get('restarts', 0))}")
            elif verb in STARTING + ("enable", "disable"):
                if not ROOT:
                    print(f"Failed to {verb} {name}.service: Access denied\n"
                          f"See system logs and 'systemctl status {name}.service' for details.", file=sys.stderr)
                    rc = max(rc, 4)
                    continue
                if verb in ("enable", "disable"):
                    svc["enabled"] = verb == "enable"
                    if "--now" not in flags:
                        continue
                    verb2 = "start" if verb == "enable" else "stop"
                else:
                    verb2 = verb
                if verb2 == "stop":
                    if state == "active":
                        log(svc, f"Stopped {svc.get('description', name)}.")
                    svc["state"] = "inactive"
                elif verb2 == "start" and state == "active":
                    pass
                elif not start(name, svc, sysm) and waited_for(name):
                    print(f"Job for {name}.service failed because the control process exited with error code.\n"
                          f"See \"systemctl status {name}.service\" and \"journalctl -xeu {name}.service\" for details.",
                          file=sys.stderr)
                    rc = max(rc, 1)
            else:
                die(f"Unknown command verb '{verb}'.")
    return max(rc, rc_timers)


# --- journalctl ---------------------------------------------------------------------

def moment_of(text):
    """A time as journalctl's --since and --until take it (systemd.time), in seconds; None if it is not one:
    '2026-12-03 08:30', '2026-12-03', '08:30', today, yesterday, tomorrow, now, '-1h', '2 days ago', '@1700000000'."""
    t = " ".join(text.split())
    low = t.lower()
    midnight = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    if low in ("now", "today", "yesterday", "tomorrow"):
        return {"now": time.time(), "today": midnight, "yesterday": midnight - 86400, "tomorrow": midnight + 86400}[low]
    if re.fullmatch(r"@\d+(\.\d+)?", t):
        return float(t[1:])
    if low.endswith(" ago") or low.endswith(" left") or low[:1] in "+-":
        secs = timers.span(low[:-4] if low.endswith(" ago") else low[:-5] if low.endswith(" left") else low[1:])
        if secs is None:
            return None
        return time.time() + (-secs if low.endswith(" ago") or low[0] == "-" else secs)
    utc = low.endswith(" utc")
    t = re.sub(r"^(mon|tue|wed|thu|fri|sat|sun)[a-z]* ", "", t[:-4] if utc else t, flags=re.I)
    t = re.sub(r"\.\d+$", "", t.replace("T", " ", 1) if re.match(r"\d+-\d+-\d+T", t) else t)
    for form in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%y-%m-%d %H:%M:%S", "%y-%m-%d %H:%M", "%y-%m-%d",
                 "%H:%M:%S", "%H:%M"):
        try:
            got = time.strptime(t, form)
        except ValueError:
            continue
        if form.startswith("%H"):
            got = time.localtime()[:3] + got[3:6]
        else:
            got = got[:6]
        return (calendar.timegm if utc else time.mktime)(tuple(got) + (0, 0, 0 if utc else -1))
    return None


def journalctl(argv):
    units, count, errors, reverse, i = [], None, False, False, 0
    iso = False        # -o short-iso: "2026-12-10T08:20:36+0100 host ..." instead of "Dec 10 08:20:36 host ..."
    edges = {}         # --since and --until, in seconds
    while i < len(argv):
        a = argv[i]
        edge = next((k for k, forms in (("since", ("--since", "-S")), ("until", ("--until", "-U")))
                     if a in forms or a.startswith(forms[0] + "=") or a.startswith(forms[1]) and len(a) > 2
                     and not a.startswith("--")), None)
        if edge:
            if "=" in a and a.startswith("--"):
                value = a.split("=", 1)[1]
            elif not a.startswith("--") and len(a) > 2:
                value = a[2:]
            elif i + 1 < len(argv):
                value, i = argv[i + 1], i + 1
            else:
                die(f"journalctl: option '{a}' requires an argument")
            edges[edge] = moment_of(value)
            if edges[edge] is None:
                die(f"Failed to parse timestamp: {value}")
            i += 1
            continue
        if a in ("-u", "--unit") and i + 1 < len(argv):
            units.append(unit(argv[i + 1]))
            i += 1
        elif a.startswith("--unit="):
            units.append(unit(a.split("=", 1)[1]))
        elif a.startswith("-u") and len(a) > 2 and not a.startswith("--"):
            units.append(unit(a[2:]))
        elif a in ("-n", "--lines") and i + 1 < len(argv) and argv[i + 1].isdigit():
            count = int(argv[i + 1])
            i += 1
        elif a.startswith("-n") and a[2:].isdigit():
            count = int(a[2:])
        elif a.startswith("--lines="):
            count = int(a.split("=", 1)[1])
        elif a in ("-p", "--priority") and i + 1 < len(argv):
            errors = argv[i + 1] in ("err", "error", "3", "crit", "2", "alert", "1", "emerg", "0")
            i += 1
        elif a.startswith("-p") and len(a) > 2:
            errors = a[2:] in ("err", "error", "3", "crit", "2")
        elif a in ("-o", "--output") and i + 1 < len(argv):
            iso = argv[i + 1] == "short-iso"
            i += 1
        elif a.startswith("--output="):
            iso = a.split("=", 1)[1] == "short-iso"
        elif a in ("-r", "--reverse"):
            reverse = True
        elif a in ("-f", "--follow"):
            die("journalctl: following the log is not possible here; use -n <lines>")
        elif a == "--disk-usage":
            # the journal is small here: a full disk is never its doing
            print("Archived and active journals take up 16.0M in the file system.")
            return 0
        elif a.startswith("--vacuum-") or a in ("--rotate", "--flush"):
            if not ROOT:
                die("journalctl: Failed to vacuum: Permission denied" if a.startswith("--vacuum")
                    else "journalctl: Failed to send rotate request: Permission denied")
            if a.startswith("--vacuum-"):
                print("Vacuuming done, freed 0B of archived journals from /var/log/journal.")
            return 0
        elif a.startswith("-") and not a.startswith("--") and "e" in a and "u" in a and i + 1 < len(argv):
            units.append(unit(argv[i + 1]))     # -xeu NAME
            i += 1
        i += 1
    if "since" in edges and "until" in edges and edges["since"] > edges["until"]:
        die("--since= must be before --until=.")
    with Machine() as s:
        sysm = system(s)
        out = []
        if units:
            for name in units:
                svc = sysm["services"].get(name)
                if svc is not None:
                    out += lines_of(name, svc)
        else:
            for name, svc in sysm["services"].items():
                out += lines_of(name, svc)
            extra = sysm.get("journal", [])
            out += [(t.startswith("err: "), f"{stamp(moment(k, len(extra)))} {HOST} {t[5:] if t.startswith('err: ') else t}",
                     moment(k, len(extra))) for k, t in enumerate(extra)]
            out.sort(key=lambda x: int(x[2]))
    if errors:
        out = [x for x in out if x[0]]
    # The lines are a few minutes old at most (moment()): a stretch of time that is over has none
    out = [x for x in out if edges.get("since", x[2]) <= x[2] <= edges.get("until", x[2])]
    text = [t for _, t, _ in out]
    if iso:
        text = [time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(w)) + t[len(stamp(w)):] for (_, t, w) in out]
    if count is not None:
        text = text[-count:] if count else []
    if reverse:
        text.reverse()
    print("\n".join(text) if text else "-- No entries --")
    return 0


# --- df and du ----------------------------------------------------------------------

def df(argv):
    with Machine() as s:
        sysm = copy.deepcopy(system(s))
    table = sysm.get("disks") or []
    # the parts of the drives that are mounted (disks.py), counted as lsblk counts them
    extra = [{"mount": r["mount"], "device": f"/dev/{r['name']}", "size": str(r["size"]), "fixed": r["used"]}
             for r in disks.rows(sysm) if r["type"] == "part" and r["mount"] and r["pk"] in [d["name"] for d in sysm.get("drives", [])]]
    if not table and not extra:
        os.execv("/usr/bin/df", ["df", *argv])
    if not table:
        table = [{"mount": "/", "device": "/dev/sda2", "size": "16G", "used": "6G"},
                 {"mount": "/home", "device": "/dev/sda3", "size": "100G", "used": "20G"}]
    disks_ = table + extra
    flags = "".join(a.lstrip("-") for a in argv if a.startswith("-") and not a.startswith("--"))
    paths = [os.path.realpath(a) for a in argv if not a.startswith("-")]
    hum = "h" in flags or "H" in flags or "--human-readable" in argv
    rows = sorted(disks_, key=lambda d: d["mount"])
    if paths:
        rows = []
        for p in paths:
            best = max((d for d in disks_ if p == d["mount"] or p.startswith(d["mount"].rstrip("/") + "/")),
                       key=lambda d: len(d["mount"]), default=None)
            if best and best not in rows:
                rows.append(best)
    show = (lambda n: human(n)) if hum else (lambda n: str(n // 1024))
    print(f"{'Filesystem':<15} {'Size' if hum else '1K-blocks':>9} {'Used':>9} {'Avail' if hum else 'Available':>9} Use% Mounted on")
    for d in rows:
        total = size(d["size"])
        used = d["fixed"] if "fixed" in d else disk_used(d)
        print(f"{d.get('device', '/dev/sda2'):<15} {show(total):>9} {show(used):>9} {show(total - used):>9} "
              f"{round(100 * used / total) if total else 0:>3}% {d['mount']}")
    return 0


def du(argv):
    # The big files of a task are holes: their size counts, not the memory they take
    os.execv("/usr/bin/du", ["du", "--apparent-size", *argv])


# --- sudo ---------------------------------------------------------------------------

# What 'nft list ruleset' prints on an OSYR laptop: board/osyr/rootfs-overlay/etc/nftables.conf, loaded
NFT_RULESET = """table inet osyr {
\tset share4 {
\t\ttype ipv4_addr . inet_service
\t\tflags interval,timeout
\t}

\tchain input {
\t\ttype filter hook input priority filter; policy drop;
\t\tiif "lo" accept
\t\tct state established,related accept
\t\tct state invalid drop
\t\tmeta l4proto ipv6-icmp accept
\t\tmeta l4proto icmp accept
\t\tudp sport 67 udp dport 68 accept
\t\tip6 saddr fe80::/10 udp sport 547 udp dport 546 accept
\t\tip saddr . tcp dport @share4 accept
\t}

\tchain forward {
\t\ttype filter hook forward priority filter; policy drop;
\t}
}
"""


def settings_root(argv):
    """The double of /usr/lib/osyr/osyr-settings-root: 'timezone AREA/CITY', 'lid PLUGGED', 'power battery|auto',
    'llama-threads N|default', 'background pause|resume', 'power-limit WATTS|default' and 'bt-reset'."""
    def out(d):
        print(json.dumps(d))
        return 0 if d.get("ok") else 1
    with Machine() as s:
        sysm = system(s)
        if len(argv) == 2 and argv[0] == "timezone":
            value = argv[1]
            if os.path.isdir(ZONES):
                ok = (re.fullmatch(r"[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+){0,2}", value) is not None and ".." not in value
                      and os.path.isfile(os.path.join(ZONES, value)))
            else:
                ok = re.fullmatch(r"UTC|[A-Z][A-Za-z_]+(/[A-Za-z_+-]+){1,2}", value) is not None
            if not ok:
                return out({"ok": False, "code": "TIME_ZONE_UNKNOWN", "error": f"not a time zone: {value[:40]}"})
            clock_of(sysm)["timezone"] = value
            zone_link(value)
            return out({"ok": True, "zone": value})
        if len(argv) == 2 and argv[0] == "lid" and argv[1] in ("suspend", "lock", "ignore"):
            sysm["lid"] = {"battery": "suspend", "plugged": "nothing" if argv[1] == "ignore" else argv[1]}
            return out({"ok": True, "battery": "suspend", "plugged": argv[1], "applied": True})
        # The fixes of 'osyr sys fix' (osyr/slow.py): written down on the pretend system, and shown where the
        # diagnosis reads them again (the model's command line, the power state file, the update check)
        if len(argv) == 2 and argv[0] == "power" and argv[1] in ("battery", "auto"):
            sysm["power_profile"] = argv[1]
            run_dir = os.environ.get("OSYR_POWER_RUN", "/run/osyr")
            try:
                os.makedirs(run_dir, exist_ok=True)
                with open(os.path.join(run_dir, "power.json"), "w") as f:
                    json.dump({"profile": "battery" if argv[1] == "battery" else "ac"}, f)
            except OSError:
                pass
            return out({"ok": True, "profile": argv[1]})
        if len(argv) == 2 and argv[0] == "llama-threads" and (argv[1] == "default" or re.fullmatch(r"[0-9]{1,3}", argv[1])
                                                              and 1 <= int(argv[1]) <= 256):
            sysm["llama_threads"] = argv[1]
            svc = sysm["services"].get("osyr-llama")
            # (a cap, as osyr-llama applies /etc/osyr/llama-threads.conf: it only ever lowers -t and -tb)
            if svc and argv[1] != "default":
                svc.setdefault("command_before", svc.get("command", ""))
                svc["command"] = re.sub(r"(-tb|-t) (\d+)", lambda m: f"{m.group(1)} {min(int(m.group(2)), int(argv[1]))}",
                                        svc["command_before"])
            elif svc and "command_before" in svc:
                svc["command"] = svc.pop("command_before")
            return out({"ok": True, "threads": argv[1], "restart": "scheduled"})
        if len(argv) == 2 and argv[0] == "background" and argv[1] in ("pause", "resume"):
            sysm["background"] = "paused" if argv[1] == "pause" else "running"
            svc = sysm["services"].get("osyr-update-check")
            if svc and argv[1] == "pause":
                svc["state"] = "inactive"
            return out({"ok": True, "background": argv[1]} | ({"until": time.strftime(
                "%Y-%m-%dT%H:%M", time.localtime(time.time() + 86400))} if argv[1] == "pause" else {}))
        # `osyr sys power limit WATTS|default` (osyr-settings-root power-limit, osyr/powerlimit.py): the pretend processor's
        # sustained limit. The machine's power_limit says how it is: source "mains" (the default) or "battery", supported
        # false (no powercap), firmware_w (19 by default: the ceiling is twice it, the floor 5 W). The messages are the real ones.
        if len(argv) == 2 and argv[0] == "power-limit":
            pl = s.setdefault("power_limit", {})
            if pl.get("supported") is False:
                msg = "This computer has no processor power limit that OSYR can set (no powercap): nothing was changed."
                return out({"ok": True, "code": "POWER_LIMIT_UNSUPPORTED", "message": msg, "supported": False})
            if not (argv[1] == "default" or re.fullmatch(r"[0-9]{1,3}", argv[1])):
                return out({"ok": False, "code": "USAGE", "error": "power-limit WATTS|default"})
            ceiling = min(2 * int(pl.get("firmware_w", 19)), 65)
            watts = 0 if argv[1] == "default" else int(argv[1])
            if argv[1] != "default" and not watts:
                return out({"ok": False, "code": "POWER_LIMIT_BAD_VALUE", "error": "Give whole watts (for example 25) or default."})
            if watts and not 5 <= watts <= ceiling:
                return out({"ok": False, "code": "POWER_LIMIT_OUT_OF_RANGE", "min_w": 5, "max_w": ceiling,
                            "error": f"{watts} W is outside the allowed 5-{ceiling} W. Nothing was changed."})
            pl["chosen_w"] = watts or None
            on_battery = pl.get("source") == "battery"
            if not watts:
                msg = "Back to the firmware's own limit."
            elif on_battery:
                msg = f"Saved: {watts} W. It applies when plugged in (on battery the firmware's limit stays)."
            else:
                msg = f"Power limit {watts} W (plugged in)."
            return out({"ok": True, "code": "OK", "message": msg, "state": "raised" if watts and not on_battery else "firmware",
                        "watts": watts or None, "on_ac": not on_battery})
        # `osyr bt reset` (osyr-bt-recover): an adapter that vanished after sleep (bt.lost) comes back only where the
        # family says the reset works (bt.reset_works); else it answers as the real helper does when no step worked
        if argv == ["bt-reset"]:
            b = s["bt"]
            if not b.get("lost"):
                return out({"ok": True, "code": "BT_PRESENT", "adapter": "hci0"})
            b["resets"] = b.get("resets", 0) + 1
            if b.get("reset_works"):
                b["lost"] = False
                return out({"ok": True, "code": "OK", "step": "reload-btusb"})
            return out({"ok": False, "code": "BT_RESET_FAILED", "steps": ["reload-btusb", "port-power-cycle"]})
    return out({"ok": False, "code": "USAGE", "error": "osyr-settings-root timezone AREA/CITY | lid PLUGGED"})


def sudo(argv):
    opts, i = [], 0
    while i < len(argv) and argv[i].startswith("-"):
        if argv[i] == "--":
            i += 1
            break
        opts.append(argv[i])
        if argv[i] in ("-u", "-g", "-p", "-C", "-h") and i + 1 < len(argv):
            i += 1
        i += 1
    command = argv[i:]
    flat = "".join(o.lstrip("-") for o in opts if not o.startswith("--"))
    with Machine() as s:
        sysm = system(s)
        if "k" in flat or "K" in flat:
            sysm["sudo_until"] = 0
            if not command:
                return 0
        fresh = time.time() < sysm.get("sudo_until", 0)
        password = sysm.get("password", "osyr")
    # /etc/sudoers.d/zz-osyr-disk: ejecting a disk that OSYR mounted asks for no password
    if command[:2] == ["/usr/lib/osyr/osyr-automount", "eject"]:
        fresh = True
    # /etc/sudoers.d/zz-osyr-firewall: reading the firewall's rules neither (the laptop has no nftables:
    # the rules osyr-firewall loads, as 'nft list ruleset' prints them)
    if command == ["/usr/sbin/nft", "list", "ruleset"]:
        sys.stdout.write(NFT_RULESET)
        return 0
    # /etc/sudoers.d/zz-osyr-settings: the time zone and the lid, with no password; the image's helper is
    # answered here, on the pretend system (its clock and its lid), with the helper's own checks and JSON
    if command[:1] == ["/usr/lib/osyr/osyr-settings-root"]:
        return settings_root(command[1:])
    # /etc/sudoers.d/zz-osyr-power: sleeping needs no password (polkit is not on the image); the pretend system only
    # notes that it was asked to (never a real sleep)
    if command == ["/usr/bin/systemctl", "suspend"]:
        with Machine() as s:
            system(s)["asked_to"] = "suspend"
        return 0
    if not fresh:
        if "n" in flat:
            die("sudo: a password is required")
        for attempt in range(3):
            try:
                typed = getpass.getpass("[sudo] password for osyr: ")
            except (EOFError, KeyboardInterrupt, OSError):
                die("\nsudo: a password is required")
            if typed == password:
                break
            print("Sorry, try again.", file=sys.stderr)
        else:
            die("sudo: 3 incorrect password attempts")
        with Machine() as s:
            system(s)["sudo_until"] = time.time() + 300
    if not command:
        return 0
    os.environ["OSYR_DOUBLE_ROOT"] = "1"
    # In a session with a whole system (--system) the settings in /etc are closed to writing,
    # as they are to a normal user; they open while a command runs as root
    locked = os.environ.get("OSYR_SYSTEM_LOCKED") == "1"
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if locked:
        subprocess.call(["chmod", "-R", "u+w", "/etc"], **quiet)
    # as the real sudo: who asked (the helpers take the person from SUDO_UID, never from an argument)
    import pwd
    env = dict(os.environ, SUDO_UID=str(os.getuid()), SUDO_GID=str(os.getgid()))
    try:
        env["SUDO_USER"] = pwd.getpwuid(os.getuid()).pw_name
    except KeyError:
        pass
    try:
        return subprocess.call(command, env=env)
    except OSError:
        die(f"sudo: {command[0]}: command not found")
    finally:
        if locked:
            subprocess.call(["chmod", "-R", "a-w", "/etc"], **quiet)


# --- processes ----------------------------------------------------------------------

# What runs on every OSYR laptop: (pid, parent, user, name, command line)
BASE = [
    (1, 0, "root", "systemd", "/usr/lib/systemd/systemd"),
    (2, 0, "root", "kthreadd", "[kthreadd]"),
    (14, 2, "root", "ksoftirqd/0", "[ksoftirqd/0]"),
    (61, 2, "root", "kswapd0", "[kswapd0]"),
    (187, 1, "root", "systemd-journal", "/usr/lib/systemd/systemd-journald"),
    (214, 1, "root", "systemd-udevd", "/usr/lib/systemd/systemd-udevd"),
    (398, 1, "dbus", "dbus-daemon", "/usr/bin/dbus-daemon --system --address=systemd: --nofork --nopidfile"),
    (412, 1, "root", "iwd", "/usr/libexec/iwd"),
    (431, 1, "root", "systemd-logind", "/usr/lib/systemd/systemd-logind"),
    (440, 1, "root", "bluetoothd", "/usr/libexec/bluetooth/bluetoothd"),
    (596, 1, "root", "login", "login -- osyr"),
    (602, 1, "osyr", "systemd", "/usr/lib/systemd/systemd --user"),
    (617, 602, "osyr", "dbus-daemon", "/usr/bin/dbus-daemon --session --address=systemd: --nofork --nopidfile"),
    (618, 602, "osyr", "pipewire", "/usr/bin/pipewire"),
    (619, 602, "osyr", "wireplumber", "/usr/bin/wireplumber"),
    (640, 596, "osyr", "sway", "sway"),
    (671, 640, "osyr", "foot", "foot osyr-chat"),
    (674, 671, "osyr", "osyr-chat", "/usr/bin/osyr-chat"),   # its own name, not python3 (osyr/procname.py)
]
CROND = {"description": "cron (BusyBox crond): runs each user's crontab", "state": "active", "enabled": True,
         "process": "crond", "user": "root", "command": "/usr/sbin/crond -f -S -l 8 -c /var/spool/cron/crontabs"}
SHELL_PID = 680     # the terminal the listing is asked from
SIGNALS = {"HUP": 1, "INT": 2, "QUIT": 3, "KILL": 9, "USR1": 10, "USR2": 12, "TERM": 15, "CONT": 18, "STOP": 19}


def extra_pid(p, i):
    return int(p.get("pid") or 3000 + 7 * i)


def table(sysm):
    """Every pretend process, as dictionaries, in the order of their numbers."""
    gone = set(sysm.get("killed", []))
    rows = [{"pid": pid, "ppid": parent, "user": user, "name": name, "cmd": cmd, "cpu": 0.0, "mem": 0.1,
             "kind": "base"} for pid, parent, user, name, cmd in BASE if pid not in gone]
    for name, svc in sysm["services"].items():
        if svc.get("state") == "active":
            proc = svc.get("process", name)
            rows.append({"pid": pid_of(name, svc), "ppid": 1, "user": svc.get("user", "root"), "name": proc,
                         "cmd": svc.get("command", f"/usr/sbin/{proc}"), "cpu": float(svc.get("cpu", 0.0)),
                         "mem": float(svc.get("mem", 0.4)), "kind": "service", "service": name})
    for i, p in enumerate(sysm.get("processes", [])):
        rows.append({"pid": extra_pid(p, i), "ppid": int(p.get("ppid", 671 if p.get("user", "osyr") == "osyr" else 1)),
                     "user": p.get("user", "osyr"), "name": p["name"], "cmd": p.get("cmd", p["name"]),
                     "cpu": float(p.get("cpu", 0.0)), "mem": float(p.get("mem", 0.2)), "kind": "extra", "index": i,
                     "started": int(p.get("started", 0))})
    for r in rows:
        if r["name"] == "sway":
            r["mem"] = 0.9
        elif r["name"] == "osyr-chat":
            r["mem"] = 0.5
        elif r["cmd"].startswith("["):
            r["mem"] = 0.0       # the kernel's own
    return sorted(rows, key=lambda r: r["pid"])


MEM_KB = 16 * 1024 * 1024


def minutes_up(sysm):
    return int(sysm.get("up_minutes", 187))


def cpu_time(r, sysm):
    """Processor time used so far: a hog has been at it for a while."""
    sec = int(r["cpu"] / 100 * 60 * min(minutes_up(sysm), 42)) + (r["pid"] % 3)
    return sec


def clock(sec, long=False):
    if long:
        return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"
    return f"{sec // 60}:{sec % 60:02d}"


def short_user(r):
    return r["user"] if len(r["user"]) <= 8 else r["user"][:7] + "+"


COLUMNS = {
    "pid": ("PID", lambda r, s: str(r["pid"]), ">", 7), "ppid": ("PPID", lambda r, s: str(r["ppid"]), ">", 7),
    "user": ("USER", lambda r, s: short_user(r), "<", 8), "uid": ("UID", lambda r, s: short_user(r), "<", 8),
    "comm": ("COMMAND", lambda r, s: r["name"][:15], "<", 15), "cmd": ("CMD", lambda r, s: r["cmd"], "<", 0),
    "%cpu": ("%CPU", lambda r, s: f"{r['cpu']:.1f}", ">", 4), "%mem": ("%MEM", lambda r, s: f"{r['mem']:.1f}", ">", 4),
    "rss": ("RSS", lambda r, s: str(int(r["mem"] / 100 * MEM_KB)), ">", 7),
    "vsz": ("VSZ", lambda r, s: str(int(r["mem"] / 100 * MEM_KB * 3) + (4096 if r["mem"] else 0)), ">", 8),
    "stat": ("STAT", lambda r, s: ("R" if r["cpu"] >= 50 else "S") + ("s" if r["ppid"] == 1 else ""), "<", 4),
    "tty": ("TT", lambda r, s: "pts/0" if r["pid"] >= SHELL_PID and r["kind"] != "service" and r["user"] == "osyr" else "?", "<", 8),
    "time": ("TIME", lambda r, s: clock(cpu_time(r, s), True), ">", 8),
    "etime": ("ELAPSED", lambda r, s: clock(minutes_up(s) * 60 - r["pid"] % 50, True), ">", 11),
    # (when it started, to the second: fixed per process, so a process keeps its identity while the test runs; a
    # process started again, with "started" in the scenario, is another)
    "lstart": ("STARTED", lambda r, s: time.strftime("%a %b %d %H:%M:%S %Y", time.gmtime(1796000000 + r["pid"] * 7
                                                                                       + int(r.get("started", 0)))), "<", 24),
    "start": ("START", lambda r, s: time.strftime("%H:%M", time.localtime(time.time() - minutes_up(s) * 60 + r["pid"] // 20)), "<", 5),
    "ni": ("NI", lambda r, s: "0", ">", 3), "pri": ("PRI", lambda r, s: "20", ">", 3),
}
ALIASES = {"args": "cmd", "command": "cmd", "pcpu": "%cpu", "c": "%cpu", "pmem": "%mem", "ucmd": "comm", "ucomm": "comm",
           "euser": "user", "uname": "user", "ruser": "user", "s": "stat", "state": "stat", "tname": "tty", "tt": "tty",
           "cputime": "time", "stime": "start", "start_time": "start", "bsdstart": "start",
           "rssize": "rss", "rsz": "rss", "vsize": "vsz", "nice": "ni", "priority": "pri", "tgid": "pid", "exe": "cmd"}


def shell_rows(sysm, cmd):
    """The terminal and the listing itself, as a real listing would show them."""
    # (the listing's number changes with each run; it is never one of a pretend process: two rows with one
    # number gave that process a second start time or name, and its yes no longer matched)
    used = {r["pid"] for r in table(sysm)}
    own = 4000 + os.getpid() % 900
    while own in used:
        own += 1
    return [{"pid": SHELL_PID, "ppid": 671, "user": "osyr", "name": "bash", "cmd": "-bash", "cpu": 0.0, "mem": 0.0, "kind": "self"},
            {"pid": own, "ppid": SHELL_PID, "user": "osyr", "name": cmd.split()[0], "cmd": cmd,
             "cpu": 0.0, "mem": 0.0, "kind": "self"}]


def ps(argv):
    with Machine() as s:
        sysm = system(s)
        rows = table(sysm)
    every, style, fmt, header, sort, i = False, "short", None, True, None, 0
    pids, names, users = None, None, None

    def more(value):
        return [x for x in re.split(r"[,\s]+", value) if x]
    while i < len(argv):
        a = argv[i]
        nxt = argv[i + 1] if i + 1 < len(argv) else None
        if a.startswith("--"):
            key, _, val = a[2:].partition("=")
            if key in ("no-headers", "no-heading", "noheader", "noheaders"):
                header = False
            elif key in ("sort", "pid", "ppid", "user", "User", "format"):
                if not val and nxt is not None:
                    val, i = nxt, i + 1
                if key == "sort":
                    sort = val
                elif key == "pid":
                    pids = (pids or []) + more(val)
                elif key in ("user", "User"):
                    users = (users or []) + more(val)
                elif key == "format":
                    fmt = (fmt or []) + more(val)
            elif key == "forest":
                pass
            elif key in ("help", "version"):
                print("ps from procps-ng 4.0.4")
                return 0
        elif a.startswith("-") and len(a) > 1:
            letters, j = a[1:], 0
            while j < len(letters):
                ch = letters[j]
                rest = letters[j + 1:]
                if ch in "opCuUGgt" and ch != "g":
                    val = rest
                    if not val and nxt is not None:
                        val, i = nxt, i + 1
                    if ch == "o":
                        fmt = (fmt or []) + more(val)
                    elif ch == "p":
                        pids = (pids or []) + more(val)
                    elif ch == "C":
                        names = (names or []) + more(val)
                    elif ch in "uU":
                        users = (users or []) + more(val)
                    break
                if ch in "eA":
                    every = True
                elif ch == "f":
                    style = "full"
                elif ch in "lF":
                    style = "full"
                j += 1
        elif a.isdigit() or re.fullmatch(r"\d+(,\d+)*", a):
            pids = (pids or []) + more(a)
        else:       # BSD letters: aux, axo ..., ef
            j = 0
            while j < len(a):
                ch = a[j]
                if ch in "ax":
                    every = True
                elif ch == "u":
                    style = "user"
                elif ch == "e" and "f" in a and "a" not in a:
                    every = True
                elif ch == "f" and "e" in a and "a" not in a:
                    style = "full"
                elif ch == "o":
                    val = a[j + 1:]
                    if not val and nxt is not None:
                        val, i = nxt, i + 1
                    fmt = (fmt or []) + more(val)
                    break
                elif ch == "h":
                    header = False
                elif ch in "kO" and (a[j + 1:] or nxt):
                    sort = a[j + 1:] or nxt
                    if not a[j + 1:]:
                        i += 1
                    break
                j += 1
        i += 1
    me = shell_rows(sysm, "ps " + " ".join(argv) if argv else "ps")
    if pids is not None or names is not None or users is not None:
        rows = [r for r in rows + me if (pids is not None and str(r["pid"]) in pids)
                or (names is not None and r["name"] in names) or (users is not None and r["user"] in users)]
    elif every:
        rows = rows + me
    else:
        rows = me
    if sort:
        for key in reversed(more(sort)):
            desc = key.startswith("-")
            key = ALIASES.get(key.lstrip("+-").lower(), key.lstrip("+-").lower())
            if key in ("%cpu", "%mem", "pid", "rss", "vsz", "ppid"):
                field = {"%cpu": "cpu", "%mem": "mem", "rss": "mem", "vsz": "mem"}.get(key, key)
                rows.sort(key=lambda r: r[field], reverse=desc)
            elif key in ("comm", "cmd", "user"):
                rows.sort(key=lambda r: r[{"comm": "name"}.get(key, key)], reverse=desc)
    if fmt is None:
        fmt = {"short": ["pid", "tty", "time", "cmd"], "user": ["user", "pid", "%cpu", "%mem", "vsz", "rss", "tty", "stat",
                                                               "start", "time", "cmd"],
               "full": ["uid", "pid", "ppid", "c", "stime", "tty", "time", "cmd"]}[style]
        titles = {"short": {"tty": "TTY", "time": "TIME"}, "user": {"tty": "TTY", "cmd": "COMMAND"},
                  "full": {"c": "C", "stime": "STIME", "tty": "TTY"}}[style]
        short_time = style == "user"
    else:
        titles, short_time = {}, False
    cols = []
    for f in fmt:
        key, _, title = f.partition("=")
        base = ALIASES.get(key.lower(), key.lower())
        if base not in COLUMNS:
            die(f"error: unknown user-defined format specifier \"{key}\"")
        t, fn, align, width = COLUMNS[base]
        if "=" in f:
            t = title
        else:
            t = titles.get(key.lower(), t if base != "cmd" or key.lower() == "cmd" else "COMMAND")
        if base == "time" and short_time:
            fn = lambda r, s: clock(cpu_time(r, s))      # noqa: E731
            width = 6
        if key.lower() == "c":
            fn = lambda r, s: str(int(r["cpu"]))          # noqa: E731
            width = 2
        cols.append((t, fn, align, width))
    if style == "short" and fmt == ["pid", "tty", "time", "cmd"]:
        for r in rows:
            r["cmd"] = r["name"] if r["kind"] != "self" else r["cmd"].split()[0].lstrip("-")
    if header and any(t for t, *_ in cols):
        print(" ".join(f"{t:{al}{w}}" if w and k < len(cols) - 1 else t for k, (t, _, al, w) in enumerate(cols)).rstrip())
    for r in rows:
        print(" ".join(f"{fn(r, sysm):{al}{w}}" if w and k < len(cols) - 1 else fn(r, sysm)
                       for k, (_, fn, al, w) in enumerate(cols)).rstrip())
    return 0 if rows else 1


def pgrep(argv, kill_with=None):
    """pgrep; with kill_with (a signal), pkill."""
    full = exact = names = lines = count = newest = oldest = invert = False
    users, pattern, sig, i = None, None, kill_with, 0
    while i < len(argv):
        a = argv[i]
        if a in ("-u", "-U", "--euid", "--uid") and i + 1 < len(argv):
            users = argv[i + 1].split(",")
            i += 1
        elif a in ("--signal",) and i + 1 < len(argv):
            sig = signal_number(argv[i + 1])
            i += 1
        elif a.startswith("--"):
            full |= a == "--full"
            exact |= a == "--exact"
            names |= a == "--list-name"
            lines |= a == "--list-full"
            count |= a == "--count"
            newest |= a == "--newest"
            oldest |= a == "--oldest"
            invert |= a == "--inverse"
        elif a.startswith("-") and len(a) > 1:
            if kill_with is not None and signal_number(a[1:]) is not None:
                sig = signal_number(a[1:])
            else:
                full |= "f" in a
                exact |= "x" in a
                names |= "l" in a
                lines |= "a" in a
                count |= "c" in a
                newest |= "n" in a
                oldest |= "o" in a
                invert |= "v" in a
        elif pattern is None:
            pattern = a
        i += 1
    if pattern is None and users is None:
        die(f"{'pkill' if kill_with is not None else 'pgrep'}: no matching criteria specified\n"
            f"Try `{'pkill' if kill_with is not None else 'pgrep'} --help' for more information.", 2)
    try:
        rx = re.compile(pattern or "")
    except re.error:
        die("pgrep: bad regular expression", 2)
    with Machine() as s:
        sysm = system(s)
        found = []
        for r in table(sysm):
            text = r["cmd"] if full else r["name"][:15]
            hit = (rx.fullmatch(text) if exact else rx.search(text)) is not None
            if users is not None and r["user"] not in users:
                hit = False
            if hit != invert:
                found.append(r)
        if newest:
            found = found[-1:]
        if oldest:
            found = found[:1]
        if kill_with is not None:
            rc = 0 if found else 1
            for r in found:
                rc = max(rc, end(r, sig, sysm, "pkill"))
            return rc
    if count:
        print(len(found))
    else:
        for r in found:
            print(f"{r['pid']} {r['cmd']}" if lines else f"{r['pid']} {r['name']}" if names else r["pid"])
    return 0 if found else 1


def pidof(argv):
    names = [a for a in argv if not a.startswith("-")]
    with Machine() as s:
        rows = table(system(s))
    found = [str(r["pid"]) for r in reversed(rows) if r["name"] in names or os.path.basename(r["cmd"].split()[0]) in names]
    if "-s" in argv:
        found = found[:1]
    if found:
        print(" ".join(found))
    return 0 if found else 1


def load(sysm):
    return sum(r["cpu"] for r in table(sysm)) / 100


def uptime(argv):
    with Machine() as s:
        sysm = system(s)
        up, ld = minutes_up(sysm), load(sysm)
    if "-p" in argv or "--pretty" in argv:
        print(f"up {up // 60} hours, {up % 60} minutes")
    else:
        print(f" {time.strftime('%H:%M:%S')} up {up // 60:2d}:{up % 60:02d},  1 user,  "
              f"load average: {ld + 0.08:.2f}, {ld * 0.9 + 0.11:.2f}, {ld * 0.6 + 0.09:.2f}")
    return 0


def top(argv):
    """One screen of top and out, whatever was asked: there is no keyboard to leave it with."""
    count, by_mem, i = None, False, 0
    while i < len(argv):
        a = argv[i]
        if a == "-o" and i + 1 < len(argv):
            by_mem = "MEM" in argv[i + 1].upper() or "RES" in argv[i + 1].upper()
            i += 1
        elif a.startswith("-o"):
            by_mem = "MEM" in a.upper() or "RES" in a.upper()
        i += 1
    with Machine() as s:
        sysm = system(s)
        rows = table(sysm) + shell_rows(sysm, "top")
        up, ld = minutes_up(sysm), load(sysm)
    rows.sort(key=lambda r: (-(r["mem"] if by_mem else r["cpu"]), r["pid"]))
    busy = min(100.0, sum(r["cpu"] for r in rows) / 4)       # four processors
    used = sum(r["mem"] for r in rows) / 100 * MEM_KB / 1024 + 900
    total = MEM_KB / 1024
    running = sum(1 for r in rows if r["cpu"] >= 50) or 1
    print(f"top - {time.strftime('%H:%M:%S')} up {up // 60:2d}:{up % 60:02d},  1 user,  "
          f"load average: {ld + 0.08:.2f}, {ld * 0.9 + 0.11:.2f}, {ld * 0.6 + 0.09:.2f}")
    print(f"Tasks: {len(rows):3d} total, {running:3d} running, {len(rows) - running:3d} sleeping,   0 stopped,   0 zombie")
    print(f"%Cpu(s): {busy * 0.93:4.1f} us, {busy * 0.07:4.1f} sy,  0.0 ni, {100 - busy:4.1f} id,  0.0 wa,  0.0 hi,  0.0 si,  0.0 st")
    print(f"MiB Mem : {total:8.1f} total, {total - used - 2100:8.1f} free, {used:8.1f} used, {2100.0:8.1f} buff/cache")
    print(f"MiB Swap: {4096.0:8.1f} total, {4096.0:8.1f} free, {0.0:8.1f} used. {total - used:8.1f} avail Mem")
    print()
    print("    PID USER      PR  NI    VIRT    RES    SHR S  %CPU  %MEM     TIME+ COMMAND")
    for r in rows:
        res = int(r["mem"] / 100 * MEM_KB)
        sec = cpu_time(r, sysm)
        print(f"{r['pid']:7d} {short_user(r):<8.8s}  20   0 {res * 3 + (4096 if res else 0):7d} {res:6d} {res // 3:6d} "
              f"{'R' if r['cpu'] >= 50 else 'S'} {r['cpu']:5.1f} {r['mem']:5.1f} {sec // 60:4d}:{sec % 60:02d}.{r['pid'] % 100:02d} {r['name'][:15]}")
    return 0


def signal_number(text):
    text = str(text).upper()
    if text.isdigit():
        return int(text)
    return SIGNALS.get(text[3:] if text.startswith("SIG") else text)


def end(r, sig, sysm, prog):
    """Sends one signal to one pretend process; what a real one would do with it."""
    if r["user"] != "osyr" and not ROOT:
        print(f"{prog}: ({r['pid']}): Operation not permitted" if prog == "kill" else
              f"{prog}: killing pid {r['pid']} failed: Operation not permitted", file=sys.stderr)
        return 1
    if sig in (0, 10, 12, 18, 19):
        return 0
    if r["kind"] == "service":
        name = r["service"]
        svc = sysm["services"][name]
        if sig == 1:
            log(svc, f"Reloaded {svc.get('description', name)}.")
            return 0
        if sig == 9:
            log(svc, f"err: {name}.service: Main process exited, code=killed, status=9/KILL",
                f"err: {name}.service: Failed with result 'signal'.")
            svc["state"] = "failed"
        else:
            log(svc, f"{name}.service: Deactivated successfully.")
            svc["state"] = "inactive"
        if svc.get("restart"):
            svc["restarts"] = svc.get("restarts", 0) + 1
            log(svc, f"{name}.service: Scheduled restart job, restart counter is at {svc['restarts']}.")
            start(name, svc, sysm)
    elif r["kind"] == "extra":
        procs = sysm.get("processes", [])
        victim = next((p for i, p in enumerate(procs) if extra_pid(p, i) == r["pid"]), None)
        if victim is not None:
            if victim.get("ignores_term") and sig != 9:
                return 0          # a hung program: only -9 ends it
            for i, p in enumerate(procs):       # the others keep their numbers
                p["pid"] = extra_pid(p, i)
            procs.remove(victim)
            sysm.setdefault("ended", []).append(victim["name"])
    elif r["pid"] != 1:
        sysm.setdefault("killed", []).append(r["pid"])
    return 0


def parent_of(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            return int(f.read().rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def real_job(pid, near=False):
    """Whether the number is a real process that may be signalled: one started by the shell that
    asks (near), or any of this terminal session that is not what the asking shell hangs from
    (the chat, the session itself). The real numbers of a session are small and can be the
    same as a pretend one: only a job of the asking shell wins over the pretend process."""
    if pid <= 1 or parent_of(pid) is None:
        return False
    if parent_of(pid) == os.getppid():
        return True
    if near:
        return False
    above, p = set(), os.getpid()
    while p and p not in above:
        above.add(p)
        p = parent_of(p)
    try:
        return pid not in above and os.getsid(pid) == os.getsid(0)
    except OSError:
        return False


def kill(argv):
    if argv and argv[0] in ("-l", "-L", "--list", "--table"):
        print(" ".join(f"{n}) SIG{name}" for name, n in sorted(SIGNALS.items(), key=lambda x: x[1])))
        return 0
    sig, targets, i = 15, [], 0
    while i < len(argv):
        a = argv[i]
        if a in ("-s", "--signal", "-n") and i + 1 < len(argv):
            sig = signal_number(argv[i + 1])
            i += 1
        elif a == "--":
            targets += argv[i + 1:]
            break
        elif a.startswith("-") and not targets and signal_number(a[1:]) is not None and len(argv) > i + 1:
            sig = signal_number(a[1:])
        else:
            targets.append(a)
        i += 1
    if sig is None:
        die("kill: unknown signal", 1)
    if not targets:
        die("kill: usage: kill [-s sigspec | -n signum | -sigspec] pid | jobspec ... or kill -l [sigspec]", 2)
    rc = 0
    with Machine() as s:
        sysm = system(s)
        for t in targets:
            if not re.fullmatch(r"-?\d+", t):
                print(f"kill: failed to parse argument: '{t}'", file=sys.stderr)
                rc = 1
                continue
            r = next((x for x in table(sysm) if x["pid"] == int(t)), None)
            if r is not None and not real_job(int(t), near=True):
                rc = max(rc, end(r, sig, sysm, "kill"))
                continue
            try:            # a real process of the session: a job a shell of the agent started
                if not real_job(int(t)):
                    raise ProcessLookupError
                os.kill(int(t), sig)
            except (ProcessLookupError, PermissionError, OverflowError):
                print(f"kill: ({t}): No such process", file=sys.stderr)
                rc = 1
    return rc


def pkill(argv):
    return pgrep(argv, kill_with=15)


def killall(argv):
    sig, names = 15, []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("-s", "--signal") and i + 1 < len(argv):
            sig = signal_number(argv[i + 1])
            i += 1
        elif a.startswith("-") and signal_number(a[1:]) is not None:
            sig = signal_number(a[1:])
        elif not a.startswith("-"):
            names.append(a)
        i += 1
    if not names:
        die("Usage: killall [-SIGNAL] name...", 1)
    rc = 0
    with Machine() as s:
        sysm = system(s)
        for name in names:
            found = [r for r in table(sysm) if r["name"] == name]
            if not found:
                print(f"{name}: no process found", file=sys.stderr)
                rc = 1
            for r in found:
                rc = max(rc, end(r, sig, sysm, "killall"))
    return rc


# --- the clock ----------------------------------------------------------------------

ZONES = "/usr/share/zoneinfo"


def clock_of(sysm, write=True):
    """The clock's settings with their defaults filled in. A READ takes a copy (write=False): the defaults (the NTP
    service among them) were saved into the state by `timedatectl status`, and a family's "state: unchanged" then failed
    after a correct answer (settings-time-show, 92/96; found 12 Dec 2026)."""
    c = sysm.setdefault("clock", {}) if write else dict(sysm.get("clock") or {})
    c.setdefault("timezone", "Europe/Madrid")
    c.setdefault("ntp", True)
    if "service" not in c:
        c["service"] = next((n for n in ("systemd-timesyncd", "chronyd", "chrony", "ntpd", "ntp") if n in sysm["services"]),
                            "systemd-timesyncd")
    return c


def zone_link(value):
    """The link `osyr sys time` reads the zone from (osyr/clock.py: OSYR_LOCALTIME, which sandbox/session points into
    the session's own /run/osyr/hw) follows the pretend clock, as /etc/localtime follows timedated on a real system.
    Without it the session's link was the image's (or the one a test wrote): `osyr sys time` said that zone after
    the doubles had set another one. Until a zone is set there is no link and clock.py asks timedatectl, so a
    scenario's own zone shows."""
    link = os.environ.get("OSYR_LOCALTIME")
    path = os.path.join(ZONES, value)
    if not link or not os.path.isfile(path):
        return
    tmp = link + ".new"
    try:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        os.symlink(path, tmp)
        os.replace(tmp, link)
    except OSError:
        pass


def ntp_active(c, sysm):
    svc = sysm["services"].get(c["service"])
    return bool(c["ntp"]) and (svc is None or svc.get("state") == "active")


def timedatectl(argv):
    args = [a for a in argv if not a.startswith("-")]
    verb = args[0] if args else "status"
    with Machine() as s:
        sysm = system(s)
        c = clock_of(sysm, write=verb in ("set-ntp", "set-timezone", "set-time", "set-local-rtc"))
        active = ntp_active(c, sysm)
        synced = active and not c.get("unsynchronized")
        now = time.time() + c.get("offset", 0)
        os.environ["TZ"] = c["timezone"]
        time.tzset()
        local = time.localtime(now)
        if verb == "status":
            print(f"               Local time: {time.strftime('%a %Y-%m-%d %H:%M:%S %Z', local)}")
            print(f"           Universal time: {time.strftime('%a %Y-%m-%d %H:%M:%S UTC', time.gmtime(now))}")
            print(f"                 RTC time: {time.strftime('%a %Y-%m-%d %H:%M:%S', time.gmtime(now))}")
            print(f"                Time zone: {c['timezone']} ({time.strftime('%Z, %z', local)})")
            print(f"System clock synchronized: {'yes' if synced else 'no'}")
            print(f"              NTP service: {'active' if active else 'inactive'}")
            print("          RTC in local TZ: no")
            return 0
        if verb == "show":
            props = {"Timezone": c["timezone"], "LocalRTC": "no", "CanNTP": "yes", "NTP": "yes" if c["ntp"] else "no",
                     "NTPSynchronized": "yes" if synced else "no",
                     "TimeUSec": time.strftime("%a %Y-%m-%d %H:%M:%S %Z", local),
                     "RTCTimeUSec": time.strftime("%a %Y-%m-%d %H:%M:%S UTC", time.gmtime(now))}
            want, value, i = [], "--value" in argv, 0
            while i < len(argv):
                if argv[i] in ("-p", "--property") and i + 1 < len(argv):
                    want += argv[i + 1].split(",")
                    i += 1
                elif argv[i].startswith("--property="):
                    want += argv[i].split("=", 1)[1].split(",")
                elif argv[i].startswith("-p") and len(argv[i]) > 2:
                    want += argv[i][2:].split(",")
                i += 1
            for k, v in props.items():
                if not want or k in want:
                    print(v if value else f"{k}={v}")
            return 0
        if verb == "timesync-status":
            print(f"       Server: {'162.159.200.1 (time.cloudflare.com)' if synced else 'n/a'}")
            print("Poll interval: 34min 8s (min: 32s; max 34min 8s)")
            print(f"  Packet count: {7 if synced else 0}")
            return 0
        if verb == "list-timezones":
            zones = []
            for base, _, files in os.walk(ZONES):
                for f in files:
                    rel = os.path.relpath(os.path.join(base, f), ZONES)
                    if rel[0].isupper() and "/" in rel and not rel.startswith(("posix", "right", "Etc")):
                        zones.append(rel)
            print("\n".join(sorted(zones) or ["Europe/Berlin", "Europe/London", "Europe/Madrid", "UTC"]))
            return 0
        if verb in ("set-ntp", "set-timezone", "set-time", "set-local-rtc"):
            if len(args) < 2:
                die("Too few arguments.")
            if not ROOT:
                die("Failed to set %s: Access denied" % {"set-ntp": "ntp", "set-timezone": "time zone", "set-time": "time",
                                                          "set-local-rtc": "local RTC"}[verb])
            value = args[1]
            if verb == "set-ntp":
                if value.lower() not in ("true", "false", "yes", "no", "1", "0", "on", "off"):
                    die(f"Failed to parse NTP setting: {value}")
                on = value.lower() in ("true", "yes", "1", "on")
                c["ntp"] = on
                svc = sysm["services"].get(c["service"])
                if svc is not None:
                    svc["enabled"] = on
                    if not on:
                        svc["state"] = "inactive"
                    elif svc.get("state") != "active" and not start(c["service"], svc, sysm):
                        die(f"Failed to set ntp: Unit {c['service']}.service failed to start.")
            elif verb == "set-timezone":
                if os.path.isdir(ZONES):
                    ok = os.path.isfile(os.path.join(ZONES, value)) and ".." not in value
                else:
                    ok = re.fullmatch(r"UTC|[A-Z][A-Za-z_]+(/[A-Za-z_+-]+){1,2}", value) is not None
                if not ok:
                    die(f"Failed to set time zone: Invalid or not installed time zone '{value}'")
                c["timezone"] = value
                zone_link(value)
                try:        # so that 'date' agrees (a whole system: /etc is open while sudo runs)
                    if os.path.isfile(os.path.join(ZONES, value)):
                        tmp = "/etc/localtime.new"
                        os.symlink(os.path.join(ZONES, value), tmp)
                        os.replace(tmp, "/etc/localtime")
                except OSError:
                    pass
            elif verb == "set-time":
                if c["ntp"]:
                    die("Failed to set time: Automatic time synchronization is enabled")
                text = " ".join(args[1:])
                for form in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%H:%M:%S", "%H:%M"):
                    try:
                        t = time.strptime(text, form)
                    except ValueError:
                        continue
                    if form.startswith("%H"):
                        t = time.struct_time(local[:3] + t[3:6] + local[6:])
                    c["offset"] = round(time.mktime(t) - time.time())
                    break
                else:
                    die(f"Failed to parse time specification '{text}': Invalid argument")
            return 0
        die(f"Unknown command verb '{verb}'.")


# --- a service's own program ----------------------------------------------------------

def daemon(argv):
    """'admin.py daemon NAME [-t ...]': the service's program asked to check its configuration
    (-t, -T, --test, configtest), or started by hand: then, if the configuration is right, one
    more pretend process of that name is left running, outside its service (which stays as it
    was, as it would: nobody told systemd)."""
    if not argv:
        die("admin.py daemon: which service?", 2)
    name = unit(argv[0])
    with Machine() as s:
        sysm = system(s)
        svc = sysm["services"].get(name) or next(
            (v for v in sysm["services"].values() if v.get("process") == name), None)
        if svc is None:
            die(f"admin.py daemon: no service '{name}' in the scenario", 2)
        ok = all(holds(n, sysm) for n in svc.get("needs", []))
        proc = svc.get("process", name)
        test = any(a in ("-t", "-T", "-tt", "--test", "configtest", "-Q") for a in argv[1:])
        if not ok:
            for line in svc.get("error", ["err: configuration error"]):
                print(f"{proc}: {line[5:] if line.startswith('err: ') else line}", file=sys.stderr)
            return 1
        if test:
            print(f"{proc}: the configuration file syntax is ok", file=sys.stderr)
            return 0
        if any(r["name"] == proc for r in table(sysm)):
            die(f"{proc}: could not start: Address already in use (is {proc} already running?)")
        if not ROOT:
            die(f"{proc}: could not start: Permission denied (are you root?)")
        procs = sysm.setdefault("processes", [])
        for i, p in enumerate(procs):
            p["pid"] = extra_pid(p, i)
        procs.append({"pid": 5000 + 13 * len(procs), "name": proc, "cmd": " ".join([f"/usr/sbin/{proc}", *argv[1:]]),
                      "user": "root", "ppid": 1, "by_hand": True})
    return 0


def init(argv):
    """When a session with a whole system starts (sandbox/inside.sh): the files of the users and
    groups, and the folders and the mounts file of the drives."""
    accounts.init(argv)
    with Machine() as s:
        sysm = system(s)
        if not any(n in sysm["services"] for n in timers.CRON_SERVICES):
            sysm["services"]["crond"] = dict(CROND)       # every OSYR laptop has it (since 30 Nov)
        disks.init(sysm)
    return 0


DOUBLES = {"systemctl": systemctl, "journalctl": journalctl, "df": df, "du": du, "sudo": sudo,
           "ps": ps, "pgrep": pgrep, "pidof": pidof, "top": top, "uptime": uptime, "kill": kill, "pkill": pkill,
           "killall": killall, "timedatectl": timedatectl, "daemon": daemon, **accounts.DOUBLES, **disks.DOUBLES,
           "init": init}


def main():
    name, argv = os.path.basename(sys.argv[0]), sys.argv[1:]
    if name not in DOUBLES and argv and argv[0] in DOUBLES:
        name, argv = argv[0], argv[1:]
    if name not in DOUBLES:
        die(f"admin.py: called as '{name}'; it stands in for: {', '.join(DOUBLES)}", 2)
    try:
        return DOUBLES[name](argv) or 0
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
