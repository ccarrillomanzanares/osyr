#!/usr/bin/env python3
"""OSYR — cases for osyr/remind.py: the hints of `remind list` and `remind cancel` by words (12 Dec 2026, pilot 5,
remind-cancelone: the models looked for a reminder in the agenda and the notes and never called osyr remind).

Usage: tests/remind_cases.py     prints the cases that fail; exit code 1 if any. Nothing outside a temporary folder is written;
systemctl is replaced by a stand-in.
"""
import argparse
import os
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

TMP = tempfile.mkdtemp(prefix="osyr-remind-")
os.environ.update(HOME=TMP, XDG_STATE_HOME=os.path.join(TMP, "state"), XDG_DATA_HOME=os.path.join(TMP, "data"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import remind  # noqa: E402

remind.DATA = os.path.join(TMP, "reminders.json")
remind.subprocess.run = lambda *a, **kw: type("P", (), {"returncode": 0, "stderr": "", "stdout": ""})()
FAILED = []


def check(name, ok, detail=""):
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


r = remind.list_reminders(argparse.Namespace())
check("empty-list-points-to-agenda-for-appointments", r.ok and not r.data["reminders"] and "agenda_find" in r.hint
      and "osyr remind add" in r.hint, r.as_dict())
remind.save([{"id": "aaa111", "when": "2026-12-13 09:00", "text": "call mum"},
             {"id": "bbb222", "when": "2026-12-13 10:00", "text": "take the pizza out"},
             {"id": "ccc333", "when": "2026-12-13 11:00", "text": "call the dentist"}])
r = remind.list_reminders(argparse.Namespace())
check("list-says-how-to-cancel", "osyr remind cancel" in r.hint, r.as_dict())
r = remind.cancel(argparse.Namespace(id=["pizza"]))
check("cancel-by-words", r.ok and r.data["id"] == "bbb222", r.as_dict())
r = remind.cancel(argparse.Namespace(id=["call"]))
check("cancel-several-asks", r.code == "REMIND_SEVERAL" and len(r.data["reminders"]) == 2, r.as_dict())
r = remind.cancel(argparse.Namespace(id=["aaa111"]))
check("cancel-by-id", r.ok and r.data["id"] == "aaa111", r.as_dict())
r = remind.cancel(argparse.Namespace(id=["nothing", "like", "it"]))
check("cancel-unknown", r.code == "REMIND_UNKNOWN" and "osyr remind list" in r.hint, r.as_dict())
print(f"{'FAILED ' + ', '.join(FAILED) if FAILED else 'all remind cases pass'}")
sys.exit(1 if FAILED else 0)
