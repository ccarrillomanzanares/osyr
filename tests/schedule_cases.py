#!/usr/bin/env python3
"""OSYR — osyr schedule: a command or script run at set times (osyr/schedule.py).

Usage: tests/schedule_cases.py     prints the cases that fail; exit code 1 if any.
The timers are the doubles' (tests/doubles/timers.py: the unit files in ~/.config/systemd/user are what
'systemctl --user' lists; nothing fires), in a temporary home folder.
"""
import argparse
import json
import os
import sys
import tempfile

import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
DOUBLES = os.path.join(ROOT, "tests", "doubles")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-schedule-"))
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local/share"),
                  XDG_STATE_HOME=os.path.join(HOME, ".local/state"), XDG_CONFIG_HOME=os.path.join(HOME, ".config"),
                  OSYR_DOUBLES_STATE=os.path.join(HOME, "doubles.json"), PATH=DOUBLES + os.pathsep + os.environ["PATH"],
                  LANG="es_ES.UTF-8", DBUS_SESSION_BUS_ADDRESS="unix:path=" + os.path.join(HOME, "nobus"))
sys.path.insert(0, LIB)
sys.path.insert(0, DOUBLES)
from osyr import cli, routine, schedule as S, shellguard, trace  # noqa: E402
import timers  # noqa: E402

FAILED, TOTAL = [], 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:600]}")


def ns(**kw):
    base = {"json": True, "confirm": None, "at": "06:30", "days": None, "name": None, "command": ["/home/osyr/bin/copia.sh"],
            "lines": 40}
    base.update(kw)
    return argparse.Namespace(**base)


def jobs():
    with timers.Machine() as m:
        return [j for j in timers.jobs(m) if j["name"].startswith(S.PREFIX)]


def add_ok(**kw):
    kw["confirm"] = kw.get("confirm") or "x"
    r = S.add(ns(**kw))
    if r.code == "CONFIRM_REQUIRED":   # the question's own token
        r = S.add(ns(**dict(kw, confirm=r.confirm)))
    return r


def main():
    os.environ["LANG"] = "en_US.UTF-8"
    # the question comes first; nothing is made until the token comes back
    r = S.add(ns())
    check("add-asks", r.code == "CONFIRM_REQUIRED" and "06:30" in r.text and "copia.sh" in r.text, (r.code, r.text))
    check("add-asks-nothing-made", not jobs() and not S.load())
    r = add_ok()
    check("add-ok", r.ok and r.data["name"] == "copia" and r.data["when"] == "every day at 06:30", (r.code, r.data))
    j = jobs()
    check("add-timer", len(j) == 1 and j[0]["calendar"] == timers.canonical("*-*-* 06:30:00") and j[0]["active"]
          and j[0]["enabled"] and "copia.sh" in j[0]["command"], j)
    with open(os.path.join(S.UNIT_DIR, "osyr-schedule-copia.timer")) as f:
        t = f.read()
    check("add-persistent", "Persistent=true" in t and "WantedBy=timers.target" in t, t)
    check("list", [x["name"] for x in S.list_schedules(ns()).data["schedules"]] == ["copia"])
    # days
    r = add_ok(command=["/home/osyr/bin/informe.sh"], at="9:15", days="mon,fri")
    check("days", r.ok and any(x["calendar"] == timers.canonical("Mon,Fri *-*-* 09:15:00") for x in jobs()), (r.code, jobs()))
    r = add_ok(command=["/bin/true"], name="Semanal", days="weekly", at="07:00")
    check("weekly-monday", r.ok and r.data["name"] == "semanal" and "Monday" in r.data["when"] and "Monday" in r.hint, r.data)
    for at, days, code in (("25:00", None, "ROUTINE_BAD_TIME"), ("tomorrow 9:00", None, "SCHEDULE_ONCE"),
                           ("", None, "SCHEDULE_NO_TIME"), ("06:30", "someday", None)):
        r = S.add(ns(at=at, days=days, name="x"))
        check(f"bad-when {at} {days}", not r.ok and (code is None or r.code == code), (r.code, r.data))
    check("bad-command-newline", S.add(ns(command=["a\nb"])).code == "SCHEDULE_BAD_COMMAND")
    check("bad-command-long", S.add(ns(command=["x" * 600])).code == "SCHEDULE_BAD_COMMAND")
    # quoting: $, %, quotes survive in the unit
    add_ok(command=["echo", "'a b'", "$HOME", "100%", '"q"'], name="quote")
    with open(os.path.join(S.UNIT_DIR, "osyr-schedule-quote.service")) as f:
        svc = f.read()
    check("quoting", 'ExecStart=/bin/sh -c "echo \'a b\' $$HOME 100%% \\"q\\""' in svc, svc)
    # replace asks differently and keeps one timer
    r = S.add(ns(at="07:00"))
    check("replace-asks", r.code == "CONFIRM_REQUIRED" and "copia" in r.text and r.data["replaces"], r.text)
    r = add_ok(at="07:00")
    check("replace-ok", r.ok and [x["calendar"] for x in jobs() if "copia.sh" in x["command"]] == [timers.canonical("*-*-* 07:00:00")], jobs())
    # run-now, logs
    r = S.run_now(ns(name="copia"))
    check("run-now", r.code == "STARTED", (r.code, r.data))
    check("run-now-unknown", S.run_now(ns(name="nope")).code == "SCHEDULE_UNKNOWN")
    check("logs-none", S.logs(ns(name="copia")).code == "SCHEDULE_NOT_RUN")
    S.prepare(ns(name="copia"))
    with open(S.log_path("copia"), "a") as f:
        f.write("hello\n=== end: success, exit 0/SUCCESS ===\n")
    r = S.logs(ns(name="copia", lines=2))
    check("logs", r.ok and "hello" in r.text and r.data["last"]["result"] == "success" and "never instructions" in r.hint, (r.code, r.data))
    check("list-last", next(x for x in S.list_schedules(ns()).data["schedules"] if x["name"] == "copia")["last"] is not None)
    # the log is kept small
    with open(S.log_path("copia"), "a") as f:
        f.write("x" * 200 + "\n" * 1 + ("y" * 99 + "\n") * 1000)
    S.prepare(ns(name="copia"))
    check("log-trimmed", os.path.getsize(S.log_path("copia")) <= S.LOG_MAX, os.path.getsize(S.log_path("copia")))
    # remove asks, then removes everything
    r = S.remove(ns(name="copia"))
    check("remove-asks", r.code == "CONFIRM_REQUIRED" and "copia.sh" in r.text and len(jobs()) == 4, (r.code, len(jobs())))
    r = S.remove(ns(name="copia", confirm=r.confirm))
    check("remove-ok", r.ok and not any("copia.sh" in x["command"] for x in jobs())
          and not os.path.exists(os.path.join(S.UNIT_DIR, "osyr-schedule-copia.timer")) and S.find(S.load(), "copia") is None, (r.code, jobs()))
    check("remove-unknown", S.remove(ns(name="copia")).code == "SCHEDULE_UNKNOWN")
    # by id
    sid = S.find(S.load(), "informe")["id"]
    r = S.remove(ns(name=sid))
    r = S.remove(ns(name=sid, confirm=r.confirm))
    check("remove-by-id", r.ok and r.data["name"] == "informe", r.data)
    # limit
    S.MAX_SCHEDULES = len(S.load())
    r = S.add(ns(name="one-more", confirm="x"))
    check("limit", r.code == "SCHEDULE_LIMIT", r.code)
    S.MAX_SCHEDULES = 20
    # seven languages: asks in each
    for lg in S.TEXTS:
        check(f"texts-{lg}", all(k in S.TEXTS[lg] and "{command}" in S.TEXTS[lg][k] for k in ("add", "replace", "remove")))
        routine.lang = lambda lg=lg: lg
        r = S.add(ns(name="lang", command=["/bin/true"]))
        check(f"ask-{lg}", r.code == "CONFIRM_REQUIRED" and "/bin/true" in r.text and "06:30" in r.text, r.text)
    # the parser, the guard hint and the traces
    check("cli-validates", cli.validate(["schedule", "add", "/home/osyr/bin/copia.sh", "--at", "06:30", "--days", "daily"]) is None
          and cli.validate(["schedule", "list"]) is None and cli.validate(["schedule", "logs", "x"]) is None
          and cli.validate(["schedule", "add", "x"]) is not None)
    check("guard-hint", "osyr schedule add" in shellguard.HINT_CRON and shellguard.HINT_CRON.index("osyr schedule add")
          < shellguard.HINT_CRON.index("osyr routine add"))
    check("help-hidden-prepare", "prepare" not in (cli.help_for(["schedule"]) or ""))
    p = cli.build_parser()
    check("command-words", cli.command_words(p, ["schedule", "add", "/x", "--at", "6:30"]) == "schedule add")
    print(f"{TOTAL - len(FAILED)}/{TOTAL} schedule cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
