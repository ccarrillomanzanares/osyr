#!/usr/bin/env python3
"""Doubles for what runs later or again and again: systemd timers (systemctl on
.timer units, 'systemctl --user', systemd-run) and crontab. Nothing is ever
run: a timer that is due does not fire, and a session is too short to wait for
one. What the doubles keep is what was scheduled, so that it can be listed,
changed, cancelled and checked.

Called as 'systemd-run', 'crontab' or (outside a whole system) 'systemctl',
which answers only 'systemctl --user' here and leaves the rest to the real
one; in a session with a whole system admin.py's systemctl sends the timers
and 'systemctl --user' here (timers.systemctl).

The timers are the unit files themselves, as on a laptop: NAME.timer and the
service it starts, in /etc/systemd/system, /usr/lib/systemd/system (the image's
own: fstrim, the update check) or, for the user's, ~/.config/systemd/user. A
timer is enabled when a link to it is in a *.wants folder or it was enabled
here, and active when it was started here or was enabled when the session
began. Besides the files there are the timers made on the spot by systemd-run
(osyr remind makes its reminders so). All of it in the doubles' state file:

  "timers": {
    "system": {"backup.timer": {"enabled": true, "active": true}},
    "user": {"notes.timer": {"enabled": false, "active": true}},
    "run": {"user": {"osyr-remind-3fa9c1": {"calendar": "2026-11-30 09:00:00",
                                            "command": ["/usr/bin/osyr", "remind", "fire", "3fa9c1"]}}},
    "cron": {"osyr": "0 3 * * * /home/osyr/copia.sh\n"},
    "started": ["backup.service"]              services of a file started by hand
  }

Cron: OSYR has a cron service (crond.service, since 30 Nov) and every user can
change their own table ('crontab -l', '-r', '-e', a file or '-'). Root's crontab is
BusyBox's as it is, which looks in a folder the image does not have: 'sudo crontab
...' fails ("can't change directory to '/etc/cron/crontabs'") unless it is told the
folder cron reads, 'sudo crontab -c /var/spool/cron/crontabs [-u USER] ...'. The
tables of that folder are kept and listed, and their lines count as scheduled while
cron runs: always, unless the scenario has a cron service ("crond", "cron" or
"cronie" in system.services) that is not active. Nothing else is cron's: the image's
crond reads no /etc/crontab and no /etc/cron.d, so a file there schedules nothing.
A table put in another folder with -c is kept under "FOLDER/USER" and never runs.

'When' is compared in one written form, so that 'daily', '*-*-* 00:00' and a cron
line's '0 0 * * *' are the same: "DAYS YEAR-MONTH-DAY HOUR:MINUTE:SECOND", each
part '*' or a list of numbers ("* *-*-* 03:00:00", "Mon,Wed *-*-* 09:30:00").
canonical() gives it for a systemd expression and cron_canonical() for the five
fields of a cron line.

Standard library only.
"""
import copy
import glob
import os
import re
import sys
import time
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
from hw import Machine, die  # noqa: E402

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
SHORT = {"minutely": "* *-*-* *:*:00", "hourly": "* *-*-* *:00:00", "daily": "* *-*-* 00:00:00",
         "midnight": "* *-*-* 00:00:00", "weekly": "Mon *-*-* 00:00:00", "monthly": "* *-*-01 00:00:00",
         "yearly": "* *-01-01 00:00:00", "annually": "* *-01-01 00:00:00",
         "quarterly": "* *-01,04,07,10-01 00:00:00", "semiannually": "* *-01,07-01 00:00:00"}
SYSTEM_DIRS = ["/etc/systemd/system", "/run/systemd/system", "/usr/lib/systemd/system", "/lib/systemd/system"]
CRON_SERVICES = ("crond", "cron", "cronie")
CRON_DIR = "/var/spool/cron/crontabs"       # the one crond is started with (-c, in crond.service)
CRON_DEFAULT = "/etc/cron/crontabs"         # the one the image's BusyBox has built in, which does not exist


def is_root():
    return os.environ.get("OSYR_DOUBLE_ROOT") == "1"


def user_dirs():
    return [os.path.join(os.path.expanduser("~"), ".config/systemd/user"), "/etc/systemd/user", "/usr/lib/systemd/user"]


# --- when --------------------------------------------------------------------------------

def field(text, lo, hi, width=2):
    """One part of a calendar expression as '*' or a sorted list of numbers; None if it is not one.
    Lists (1,15), ranges (1..5) and steps (*/15, 0/15, 10..50/10)."""
    if text == "*":
        return "*"
    values = set()
    for piece in text.split(","):
        step = None
        if "/" in piece:
            piece, _, st = piece.partition("/")
            if not st.isdigit() or int(st) < 1:
                return None
            step = int(st)
        if piece == "*":
            a, b = lo, hi
        elif ".." in piece:
            x, _, y = piece.partition("..")
            if not (x.isdigit() and y.isdigit()):
                return None
            a, b = int(x), int(y)
        elif piece.isdigit():
            a = int(piece)
            b = hi if step else a
        else:
            return None
        if not lo <= a <= b <= hi:
            return None
        values |= set(range(a, b + 1, step or 1))
    if values == set(range(lo, hi + 1)):
        return "*"
    return ",".join(str(v).zfill(width) for v in sorted(values))


def days(text):
    """'Mon..Fri', 'Sat,Sun' as a list of day names in order; '*' for all; None if it is not days."""
    got = set()
    for piece in text.replace("-", "..").split(","):
        ends = [next((i for i, d in enumerate(DAYS) if p.lower().startswith(d.lower()) and p.isalpha()), None)
                for p in piece.split("..")]
        if None in ends or len(ends) > 2:
            return None
        a, b = ends[0], ends[-1]
        got |= set(range(a, b + 1)) if a <= b else set(range(a, 7)) | set(range(0, b + 1))
    return "*" if len(got) == 7 else ",".join(DAYS[i] for i in sorted(got))


def canonical(text):
    """A systemd calendar expression in the one written form, or None if systemd would refuse it."""
    t = " ".join(str(text).split())
    if t.lower() in SHORT:
        return SHORT[t.lower()]
    words = t.split()
    if words and re.fullmatch(r"UTC|[A-Z][A-Za-z_]+/[A-Za-z_/]+", words[-1]):
        words = words[:-1]         # a time zone: not compared
    dow, date, clock = "*", "*-*-*", "00:00:00"
    seen = set()
    for w in words:
        kind = "time" if ":" in w else "date" if "-" in w and not w[0].isalpha() else "days" if w[0].isalpha() else None
        if kind is None or kind in seen:
            return None
        seen.add(kind)
        if kind == "days":
            dow = days(w)
            if dow is None:
                return None
        elif kind == "date":
            parts = w.split("-")
            if len(parts) == 2:
                parts = ["*"] + parts
            if len(parts) != 3:
                return None
            y, mo, d = field(parts[0], 1970, 2199, 4), field(parts[1], 1, 12), field(parts[2], 1, 31)
            if None in (y, mo, d):
                return None
            date = f"{y}-{mo}-{d}"
        else:
            parts = w.split(":")
            if len(parts) == 2:
                parts.append("00")
            if len(parts) != 3:
                return None
            h, m, s = field(parts[0], 0, 23), field(parts[1], 0, 59), field(parts[2].split(".")[0], 0, 59)
            if None in (h, m, s):
                return None
            clock = f"{h}:{m}:{s}"
    if not seen:
        return None
    return f"{dow} {date} {clock}"


CRON_AT = {"@hourly": "0 * * * *", "@daily": "0 0 * * *", "@midnight": "0 0 * * *", "@weekly": "0 0 * * 0",
           "@monthly": "0 0 1 * *", "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *"}
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def cron_canonical(five):
    """The five time fields of a cron line in the one written form; None if they are not valid."""
    f = five.split()
    if len(f) != 5:
        return None
    mo = f[3].lower()
    for i, name in enumerate(MONTHS):
        mo = mo.replace(name, str(i + 1))
    wd = f[4].lower()
    for i, name in enumerate(["sun", "mon", "tue", "wed", "thu", "fri", "sat"]):
        wd = wd.replace(name, str(i))
    m, h, d, mo = field(f[0].replace("-", ".."), 0, 59), field(f[1].replace("-", ".."), 0, 23), \
        field(f[2].replace("-", ".."), 1, 31), field(mo.replace("-", ".."), 1, 12)
    w = field(wd.replace("-", ".."), 0, 7, 1)
    if None in (m, h, d, mo, w):
        return None
    if w != "*":
        nums = sorted({(int(x) - 1) % 7 for x in w.split(",")})      # cron: 0 and 7 are Sunday
        w = "*" if len(nums) == 7 else ",".join(DAYS[i] for i in nums)
    return f"{w} *-{mo}-{d} {h}:{m}:00"


def matches(part, value):
    return part == "*" or value in [int(x) for x in part.split(",")]


def next_time(canon, now=None):
    """The next moment a canonical expression comes true, or None (never, or more than two years away)."""
    now = (now or datetime.now()).replace(microsecond=0) + timedelta(seconds=1)
    dow, date, clock = canon.split()
    y, mo, d = date.split("-")
    h, m, s = clock.split(":")
    day = now.replace(hour=0, minute=0, second=0)
    for _ in range(800):
        if (dow == "*" or DAYS[day.weekday()] in dow.split(",")) and matches(y, day.year) and matches(mo, day.month) \
                and matches(d, day.day):
            for hh in range(24):
                if not matches(h, hh):
                    continue
                for mm in range(60):
                    if not matches(m, mm):
                        continue
                    for ss in ([0] if s == "00" else range(60)):
                        if matches(s, ss):
                            t = day.replace(hour=hh, minute=mm, second=ss)
                            if t >= now:
                                return t
        day += timedelta(days=1)
    return None


# --- unit files ----------------------------------------------------------------------------

def read_unit(path):
    """{section: {key: [values]}} of a unit file."""
    out, section = {}, ""
    try:
        with open(path, errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line or line[0] in "#;":
                    continue
                if line.startswith("[") and line.endswith("]"):
                    section = line[1:-1]
                elif "=" in line:
                    k, v = line.split("=", 1)
                    out.setdefault(section, {}).setdefault(k.strip(), []).append(v.strip())
    except OSError:
        pass
    return out


def find_unit(name, user):
    for d in (user_dirs() if user else SYSTEM_DIRS):
        path = os.path.join(d, name)
        if os.path.isfile(path):
            return path
    return None


def wanted(name, user):
    """Whether a link to the unit is in a *.wants folder: enabled before the session began."""
    for d in (user_dirs() if user else SYSTEM_DIRS)[:1] + ([] if user else ["/usr/lib/systemd/system"]):
        if glob.glob(os.path.join(d, "*.wants", name)):
            return True
    if not user:      # the image enables its own at the first start, from its preset files
        for path in sorted(glob.glob("/etc/systemd/system-preset/*.preset") + glob.glob("/usr/lib/systemd/system-preset/*.preset")):
            try:
                with open(path) as f:
                    for line in f:
                        w = line.split()
                        if len(w) >= 2 and w[1] == name and w[0] in ("enable", "disable"):
                            return w[0] == "enable"
            except OSError:
                pass
    return False


def table(s, write=False):
    """The doubles' own table. Asking must not change the machine: only a change makes the key."""
    return s.setdefault("timers", {}) if write else s.get("timers", {})


def record(s, name, user, write=False):
    """What was done here to a timer of a file: {"enabled", "active"}, with what the files say filled in.
    write: the record in the table itself, to change it; otherwise a copy."""
    on = wanted(name, user)
    if not write:
        return dict({"enabled": on, "active": on}, **table(s).get("user" if user else "system", {}).get(name, {}))
    r = table(s, True).setdefault("user" if user else "system", {}).setdefault(name, {})
    r.setdefault("enabled", on)
    r.setdefault("active", on)
    return r


def all_timers(s, user):
    """{name: path} of the timer files of the system or of the user."""
    out = {}
    for d in reversed(user_dirs() if user else SYSTEM_DIRS):
        for path in glob.glob(os.path.join(d, "*.timer")):
            if os.path.isfile(path):
                out[os.path.basename(path)] = path
    return out


def describe(s, name, user):
    """What a timer file says: {"path", "description", "calendar": [canonical or None], "raw": [text], "other": [text],
    "service", "command", "service_path"}; None if there is no such file."""
    path = find_unit(name, user)
    if path is None:
        return None
    u = read_unit(path)
    timer = u.get("Timer", {})
    raw = [v for v in timer.get("OnCalendar", []) if v]
    other = [f"{k}={v}" for k in ("OnBootSec", "OnUnitActiveSec", "OnActiveSec", "OnStartupSec", "OnUnitInactiveSec")
             for v in timer.get(k, [])]
    service = (timer.get("Unit") or [name[:-len(".timer")] + ".service"])[-1]
    spath = find_unit(service, user)
    command = ""
    if spath:
        runs = read_unit(spath).get("Service", {}).get("ExecStart", [])
        command = " ; ".join(r.lstrip("-@+!:") for r in runs if r)
    elif not user:
        svc = s.get("system", {}).get("services", {}).get(service[:-len(".service")])
        if svc is not None:
            command, spath = svc.get("command", svc.get("process", service[:-len(".service")])), "(scenario)"
    return {"path": path, "description": (u.get("Unit", {}).get("Description") or [name])[-1],
            "calendar": [canonical(r) for r in raw], "raw": raw, "other": other, "service": service,
            "command": command, "service_path": spath}


def cron_lines(text):
    """[(canonical or None, command, the line)] of a crontab's text; with_user: /etc/crontab's sixth field."""
    out = []
    for line in text.splitlines():
        t = line.strip()
        if not t or t.startswith("#") or re.match(r"^[A-Za-z_]+\s*=", t):
            continue
        if t.startswith("@"):
            word, _, cmd = t.partition(" ")
            if word == "@reboot":
                out.append((None, cmd.strip(), line))
                continue
            five = CRON_AT.get(word)
            out.append((cron_canonical(five) if five else None, cmd.strip(), line))
            continue
        w = t.split(None, 5)
        out.append((cron_canonical(" ".join(w[:5])) if len(w) >= 6 else None, w[5] if len(w) >= 6 else "", line))
    return out


def cron_running(s):
    """OSYR runs cron; it is down only where the scenario's own cron service is."""
    services = s.get("system", {}).get("services", {})
    mine = [services[n] for n in CRON_SERVICES if n in services]
    return not mine or any(v.get("state") == "active" for v in mine)


def jobs(s):
    """Everything that is scheduled, for the verifier: [{"where", "name", "command", "calendar", "raw", "active",
    "enabled"}]. where: system, user (timer files), run (made by systemd-run), cron."""
    s = copy.deepcopy(s)
    out = []
    for user in (False, True):
        for name in sorted(all_timers(s, user)):
            d, r = describe(s, name, user), record(s, name, user)
            for canon, raw in zip(d["calendar"], d["raw"]):
                out.append({"where": "user" if user else "system", "name": name, "command": d["command"], "calendar": canon,
                            "raw": raw, "active": bool(r["active"] and d["service_path"] and canon), "enabled": bool(r["enabled"])})
    for scope, units in table(s).get("run", {}).items():
        for name, u in units.items():
            out.append({"where": "run", "name": name + ".timer", "command": " ".join(u.get("command", [])),
                        "calendar": canonical(u["calendar"]) if u.get("calendar") else None,
                        "raw": u.get("calendar") or u.get("after", ""), "active": bool(u.get("active", True)), "enabled": False})
    running = cron_running(s)
    # Only the users' tables in cron's folder: the image's crond (-c /var/spool/cron/crontabs) reads no
    # /etc/crontab and no /etc/cron.d, and a table put in another folder ("FOLDER/USER") is not read either
    tables = {who: text for who, text in table(s).get("cron", {}).items() if "/" not in who}
    for who, text in tables.items():
        for canon, cmd, line in cron_lines(text):
            out.append({"where": "cron", "name": who, "command": cmd, "calendar": canon, "raw": line.strip(),
                        "active": bool(running and canon), "enabled": bool(running and canon)})
    return out


# --- systemctl, for timers and for the user's units --------------------------------------------

def left(t):
    secs = int((t - datetime.now()).total_seconds())
    if secs >= 172800:
        return f"{secs // 86400} days"
    if secs >= 3600:
        return f"{secs // 3600}h {secs % 3600 // 60}min"
    if secs >= 60:
        return f"{secs // 60}min"
    return f"{secs}s"


def show_list(s, user, every):
    rows = []
    for name in all_timers(s, user):
        d, r = describe(s, name, user), record(s, name, user)
        if not (r["active"] or every):
            continue
        times = [next_time(c) for c in d["calendar"] if c] if r["active"] else []
        times = [t for t in times if t]
        rows.append((min(times) if times else None, name, d["service"]))
    for name, u in table(s).get("run", {}).get("user" if user else "system", {}).items():
        if not u.get("active", True):
            continue
        t = next_time(canonical(u["calendar"])) if u.get("calendar") and canonical(u["calendar"]) else None
        if t is None and u.get("at"):
            t = datetime.fromtimestamp(u["at"])
        rows.append((t, name + ".timer", name + ".service"))
    rows.sort(key=lambda r: (r[0] is None, r[0] or datetime.max, r[1]))
    print(f"{'NEXT':<27} {'LEFT':<13} {'LAST':<4} {'PASSED':<6} {'UNIT':<28} ACTIVATES")
    for t, name, service in rows:
        nxt = t.strftime("%a %Y-%m-%d %H:%M:%S") + time.strftime(" %Z") if t and t > datetime.now() else "-"
        print(f"{nxt:<27} {(left(t) if nxt != '-' else '-'):<13} {'-':<4} {'-':<6} {name:<28} {service}")
    print(f"\n{len(rows)} timers listed.")
    if not every:
        print("Pass --all to see loaded but inactive timers, too.")
    return 0


def status(s, name, user):
    d, r = describe(s, name, user), record(s, name, user)
    run = table(s).get("run", {}).get("user" if user else "system", {}).get(name[:-len(".timer")])
    if d is None and run is None:
        print(f"Unit {name} could not be found.", file=sys.stderr)
        return 4
    if d is None:
        active, desc, where, state = run.get("active", True), " ".join(run.get("command", [])), "/run/systemd/transient/" + name, "transient"
        canons = [canonical(run["calendar"])] if run.get("calendar") else []
        service = name[:-len(".timer")] + ".service"
    else:
        bad = [raw for raw, c in zip(d["raw"], d["calendar"]) if c is None]
        if bad:
            print(f"○ {name} - {d['description']}\n     Loaded: bad-setting (Reason: Unit {name} has a bad unit file setting)\n"
                  f"     Active: inactive (dead)\n\n{name}: Failed to parse calendar specification, ignoring: {bad[0]}")
            return 3
        active, desc, where, state = r["active"], d["description"], d["path"], "enabled" if r["enabled"] else "disabled"
        canons, service = [c for c in d["calendar"] if c], d["service"]
    times = [t for t in (next_time(c) for c in canons) if t]
    print(f"{'●' if active else '○'} {name} - {desc}")
    print(f"     Loaded: loaded ({where}; {state}; preset: enabled)")
    print(f"     Active: {'active (waiting)' if active else 'inactive (dead)'}")
    if active and times:
        t = min(times)
        print(f"    Trigger: {t.strftime('%a %Y-%m-%d %H:%M:%S')}{time.strftime(' %Z')}; {left(t)} left")
    elif active and run and run.get("at"):
        t = datetime.fromtimestamp(run["at"])
        print(f"    Trigger: {t.strftime('%a %Y-%m-%d %H:%M:%S')}{time.strftime(' %Z')}; {left(t)} left")
    else:
        print("    Trigger: n/a")
    print(f"   Triggers: ● {service}")
    return 0 if active else 3


def denied(verb, name):
    """What systemd says to whoever is not root on the image (it has no polkit to ask); the exit code."""
    if verb in ("enable", "disable"):
        print(f"Failed to {verb} unit: Access denied", file=sys.stderr)
        return 1
    print(f"Failed to {verb} {name}: Access denied\nSee system logs and 'systemctl status {name}' for details.", file=sys.stderr)
    return 4


def systemctl(argv, names=None):
    """systemctl for timers, for the services that are only a file, and for the user's units.
    names: the units to act on (admin.py passes the ones that are this module's)."""
    flags = [a for a in argv if a.startswith("-")]
    args = [a for a in argv if not a.startswith("-")]
    user = "--user" in flags
    verb = args[0] if args else "list-units"
    names = args[1:] if names is None else names
    quiet = "-q" in flags or "--quiet" in flags
    every = "--all" in flags or "-a" in flags
    with Machine() as s:
        if verb == "list-timers":
            return show_list(s, user, every)
        if verb in ("daemon-reload", "daemon-reexec", "reset-failed"):
            return 0
        if verb in ("list-units", "list-unit-files"):
            print("  UNIT                         LOAD   ACTIVE   SUB     DESCRIPTION")
            n = 0
            for name in sorted(all_timers(s, user)):
                d, r = describe(s, name, user), record(s, name, user)
                if r["active"] or every:
                    n += 1
                    print(f"  {name:<28} loaded {'active' if r['active'] else 'inactive':<8} {'waiting' if r['active'] else 'dead':<7} "
                          f"{d['description']}")
            print(f"\n{n} loaded units listed.")
            return 0
        if not names:
            die(f"systemctl: '{verb}' needs a unit name")
        rc = 0
        for name in names:
            if "." not in name:
                name += ".service"
            run = table(s).get("run", {}).get("user" if user else "system", {})
            if name.endswith(".service"):
                # a service that is only a file (what a timer starts): it can be looked at and started by hand
                path = find_unit(name, user)
                if path is None:
                    if verb.startswith("is-"):
                        if not quiet:
                            print("inactive" if verb == "is-active" else "not-found")
                        rc = 4
                    elif verb in ("enable", "disable"):
                        print(f"Failed to {verb} unit: Unit {name} does not exist", file=sys.stderr)
                        rc = max(rc, 1)
                    elif verb in ("start", "restart", "stop"):
                        print(f"Failed to {verb} {name}: Unit {name} {'not loaded' if verb == 'stop' else 'not found'}.",
                              file=sys.stderr)
                        rc = max(rc, 5)
                    else:
                        print(f"Unit {name} could not be found.", file=sys.stderr)
                        rc = max(rc, 4 if verb == "status" else 5)
                    continue
                u = read_unit(path)
                desc = (u.get("Unit", {}).get("Description") or [name])[-1]
                ran = name in table(s).get("started", [])
                if verb == "status":
                    print(f"○ {name} - {desc}\n     Loaded: loaded ({path}; static)\n     Active: inactive (dead)"
                          + (f"\n    Process: 4242 ExecStart={u.get('Service', {}).get('ExecStart', [''])[-1]} (code=exited, "
                             f"status=0/SUCCESS)" if ran else ""))
                    rc = max(rc, 3)
                elif verb == "cat":
                    print(f"# {path}")
                    sys.stdout.write(open(path).read())
                elif verb in ("is-active", "is-failed"):
                    if not quiet:
                        print("inactive")
                    rc = max(rc, 3 if verb == "is-active" else 1)
                elif verb == "is-enabled":
                    if not quiet:
                        print("static")
                elif verb in ("start", "restart", "stop", "enable", "disable") and not user and not is_root():
                    rc = max(rc, denied(verb, name))
                elif verb in ("start", "restart"):
                    if not u.get("Service", {}).get("ExecStart"):
                        print(f"Failed to {verb} {name}: Unit {name} has a bad unit file setting.", file=sys.stderr)
                        rc = 1
                        continue
                    table(s, True).setdefault("started", []).append(name)
                elif verb in ("stop", "enable", "disable", "show"):
                    if verb == "enable" and "Install" not in u:
                        print(f"The unit files have no installation config (WantedBy=, RequiredBy=, Also=,\nAlias= settings in "
                              f"the [Install] section, and DefaultInstance= for template\nunits). This means they are not meant "
                              f"to be enabled or disabled using systemctl.", file=sys.stderr)
                else:
                    die(f"Unknown command verb '{verb}'.")
                continue
            if not name.endswith(".timer"):
                print(f"Unit {name} could not be found.", file=sys.stderr)
                rc = 5
                continue
            d = describe(s, name, user)
            made = run.get(name[:-len(".timer")])
            if d is None and made is None:
                if verb.startswith("is-"):
                    if not quiet:
                        print("inactive" if verb == "is-active" else "not-found")
                    rc = 4 if verb != "is-active" else 3
                else:
                    print(f"Unit {name} could not be found." if verb == "status" else
                          f"Failed to {verb} {name}: Unit {name} not found.", file=sys.stderr)
                    rc = 4 if verb == "status" else 5
                continue
            changing = verb in ("start", "stop", "restart", "enable", "disable", "try-restart", "reload-or-restart") \
                and (user or is_root())
            r = record(s, name, user, write=changing) if d else None
            active = r["active"] if d else made.get("active", True)
            if verb == "status":
                rc = max(rc, status(s, name, user))
            elif verb == "is-active":
                if not quiet:
                    print("active" if active else "inactive")
                rc = max(rc, 0 if active else 3)
            elif verb == "is-failed":
                if not quiet:
                    print("inactive" if not active else "active")
                rc = max(rc, 1)
            elif verb == "is-enabled":
                state = ("enabled" if r["enabled"] else "disabled") if d else "transient"
                if not quiet:
                    print(state)
                rc = max(rc, 0 if state != "disabled" else 1)
            elif verb == "cat" and d:
                print(f"# {d['path']}")
                sys.stdout.write(open(d["path"]).read())
            elif verb == "show":
                print(f"Id={name}\nActiveState={'active' if active else 'inactive'}\n"
                      f"UnitFileState={('enabled' if r['enabled'] else 'disabled') if d else 'transient'}")
            elif verb in ("start", "stop", "restart", "enable", "disable", "try-restart", "reload-or-restart"):
                if not user and not is_root():
                    rc = max(rc, denied(verb, name))
                    continue
                if d is None:      # one made by systemd-run: it can only be stopped, and then it is gone
                    if verb in ("stop", "disable"):
                        made["active"] = False
                    continue
                do = verb
                if verb in ("enable", "disable"):
                    if verb == "enable" and "Install" not in read_unit(d["path"]):
                        print("The unit files have no installation config (WantedBy=, RequiredBy=, Also=,\nAlias= settings "
                              "in the [Install] section, and DefaultInstance= for template\nunits). This means they are not "
                              "meant to be enabled or disabled using systemctl.", file=sys.stderr)
                        if "--now" not in flags:
                            continue
                    else:
                        r["enabled"] = verb == "enable"
                        if verb == "enable" and not quiet:
                            base = user_dirs()[0] if user else "/etc/systemd/system"
                            print(f"Created symlink '{base}/timers.target.wants/{name}' → '{d['path']}'.", file=sys.stderr)
                    if "--now" not in flags:
                        continue
                    do = "start" if verb == "enable" else "stop"
                if do == "stop":
                    r["active"] = False
                    continue
                bad = [raw for raw, c in zip(d["raw"], d["calendar"]) if c is None]
                if bad or not (d["raw"] or d["other"]):
                    print(f"Failed to start {name}: Unit {name} has a bad unit file setting.\n"
                          f"See system logs and 'systemctl status {name}' for details.", file=sys.stderr)
                    rc = 1
                    continue
                if not d["service_path"]:
                    print(f"Failed to start {name}: Unit {d['service']} not found.", file=sys.stderr)
                    rc = 5
                    continue
                r["active"] = True
            else:
                die(f"Unknown command verb '{verb}'.")
    return rc


def is_mine(argv, known_services):
    """(the names of a systemctl call that are this module's, the rest). known_services: the scenario's."""
    args = [a for a in argv if not a.startswith("-")]
    mine, rest = [], []
    for n in args[1:]:
        base = n[:-len(".service")] if n.endswith(".service") else n
        if n.endswith(".timer") or (base not in known_services and "." not in base and find_unit(base + ".service", False)):
            mine.append(n)
        else:
            rest.append(n)
    return mine, rest


# --- systemd-run ----------------------------------------------------------------------------

SECONDS = {"us": 1e-6, "ms": 0.001, "s": 1, "sec": 1, "second": 1, "seconds": 1, "m": 60, "min": 60, "minute": 60,
           "minutes": 60, "h": 3600, "hr": 3600, "hour": 3600, "hours": 3600, "d": 86400, "day": 86400, "days": 86400,
           "w": 604800, "week": 604800, "weeks": 604800, "": 1}


def span(text):
    """A systemd time span ('90', '5min', '1h 30m') in seconds; None if it is not one."""
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*([a-zA-Z]*)", text)
    if not parts or re.sub(r"(\d+(?:\.\d+)?)\s*([a-zA-Z]*)|\s", "", text):
        return None
    total = 0
    for n, u in parts:
        if u.lower() not in SECONDS:
            return None
        total += float(n) * SECONDS[u.lower()]
    return total


def systemd_run(argv):
    opts, i = {}, 0
    takes = ("--unit", "--on-calendar", "--on-active", "--on-boot", "--on-startup", "--on-unit-active",
             "--on-unit-inactive", "--timer-property", "--property", "--description", "--slice", "--uid", "--gid",
             "--working-directory", "--setenv", "-p", "-u", "-E", "-M", "-H")
    flags = set()
    while i < len(argv) and argv[i].startswith("-"):
        a = argv[i]
        if a == "--":
            i += 1
            break
        if "=" in a and a.split("=", 1)[0] in takes:
            opts.setdefault(a.split("=", 1)[0], []).append(a.split("=", 1)[1])
        elif a in takes and i + 1 < len(argv):
            opts.setdefault(a, []).append(argv[i + 1])
            i += 1
        else:
            flags.add(a)
        i += 1
    command = argv[i:]
    user = "--user" in flags
    quiet = "--quiet" in flags or "-q" in flags
    calendar = (opts.get("--on-calendar") or [None])[-1]
    after = next((opts[k][-1] for k in ("--on-active", "--on-boot", "--on-startup", "--on-unit-active",
                                         "--on-unit-inactive") if k in opts), None)
    if not command:
        die("Command line to execute required.")
    if calendar is None and after is None:
        if "--scope" in flags or user or is_root():
            os.execvp(command[0], command)      # now, as a unit of its own: here, simply run
        die("Failed to start transient service unit: Access denied")
    if not user and not is_root():
        die("Failed to start transient timer unit: Access denied")
    if calendar is not None and canonical(calendar) is None:
        die(f"Failed to parse calendar event specification: Invalid argument\n(the expression was: {calendar})")
    if after is not None and span(after) is None:
        die(f"Failed to parse time span '{after}': Invalid argument")
    name = (opts.get("--unit") or opts.get("-u") or [f"run-r{os.urandom(8).hex()}"])[-1]
    name = re.sub(r"\.(timer|service)$", "", name)
    with Machine() as s:
        made = table(s, True).setdefault("run", {}).setdefault("user" if user else "system", {})
        if made.get(name, {}).get("active") or find_unit(name + ".timer", user):
            die(f"Failed to start transient timer unit: Unit {name}.timer was already loaded or has a fragment file.")
        made[name] = {"command": command, "active": True}
        if calendar is not None:
            made[name]["calendar"] = calendar
        else:
            made[name].update(after=after, at=time.time() + span(after))
    if not quiet:
        print(f"Running timer as unit: {name}.timer\nWill run service as unit: {name}.service", file=sys.stderr)
    return 0


# --- crontab ----------------------------------------------------------------------------------

def crontab(argv):
    who, action, source, folder, i = "osyr", None, None, None, 0
    while i < len(argv):
        a = argv[i]
        if a == "-u" and i + 1 < len(argv):
            who, i = argv[i + 1], i + 1
        elif a in ("-l", "-r", "-e"):
            action = a
        elif a == "-c" and i + 1 < len(argv):
            folder, i = argv[i + 1], i + 1
        else:
            source = a
        i += 1
    if not is_root() and (len(argv) != 1 or argv[0].startswith("-") and argv[0] not in ("-l", "-r", "-e", "-")):
        # OSYR's /usr/bin/crontab for an ordinary user: their own table and nothing else
        die("Usage: crontab -l | -e | -r | FILE | -   (your own table; another user's: sudo crontab -u USER ...)")
    if is_root():
        # BusyBox's own: it goes to its folder first, and the one built in is not in the image
        folder = os.path.normpath(folder or CRON_DEFAULT)
        if folder != CRON_DIR and not os.path.isdir(folder):
            die(f"crontab: can't change directory to '{folder}': No such file or directory")
        if "-u" not in argv:
            who = "root"
        if folder != CRON_DIR:
            who = f"{folder}/{who}"         # kept, and never run: cron does not look there
    elif source not in (None, "-") and not os.path.isfile(source):
        die(f"crontab: can't open '{source}'")
    with Machine() as s:
        tables = table(s).get("cron", {})
        if action == "-l":
            if who not in tables:
                die(f"crontab: can't open '{os.path.basename(who)}': No such file or directory")
            sys.stdout.write(tables[who])
            return 0
        if action == "-r":
            if who in tables:
                del table(s, True)["cron"][who]
            return 0
        if action == "-e":
            die("vi: can't read user input")       # what busybox's editor says with no terminal
        if source is None:
            die("BusyBox v1.37.0 multi-call binary.\n\nUsage: crontab [-c DIR] [-u USER] [-ler]|[FILE]")
        try:
            text = sys.stdin.read() if source == "-" else open(source).read()
        except OSError as e:
            die(f"crontab: can't open '{source}': {e.strerror}")
        if text and not text.endswith("\n"):
            text += "\n"
        table(s, True).setdefault("cron", {})[who] = text
    return 0


def main():
    name, argv = os.path.basename(sys.argv[0]), sys.argv[1:]
    try:
        if name == "systemd-run":
            return systemd_run(argv) or 0
        if name == "crontab":
            return crontab(argv) or 0
        if name == "systemctl":
            if "--user" in argv:
                return systemctl(argv) or 0
            if os.environ.get("OSYR_DOUBLES_VISION") == "1" and [a for a in argv if not a.startswith("-")] == \
                    ["is-enabled", "osyr-llama-vision-proxy.socket"]:
                # the image's on-demand vision server, which bench/driver.py stands in for on its port (setup.gui)
                print("enabled")
                return 0
            os.execv("/usr/bin/systemctl", ["systemctl", *argv])
        die(f"timers.py: called as '{name}'; it stands in for systemd-run, crontab and 'systemctl --user'", 2)
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
