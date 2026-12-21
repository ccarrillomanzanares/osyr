#!/usr/bin/env python3
"""osyr app list: which applications run, found with one read of /proc (own_processes) instead of a pgrep per
application. In the VM (21 Dec 2026, no KVM) the list took 89 s with Firefox closed and gave no answer within 3 minutes
with it open. Checks: the same pids as pgrep -u <uid> -x (15-character names included), the box's processes left
out, and the list asks pgrep nothing."""
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import app  # noqa: E402

FAILED, COUNT = [], [0]


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name} {detail}")


def pgrep(name):
    p = subprocess.run(["pgrep", "-u", str(os.getuid()), "-x", name[:15]], capture_output=True, text=True)
    return sorted(int(x) for x in p.stdout.split())


def main():
    tmp = tempfile.mkdtemp(prefix="osyr-applist-")
    long_name = "osyrapplisttestprogram"          # longer than 15: the system keeps 15
    prog = os.path.join(tmp, long_name)
    shutil.copy(os.path.realpath(sys.executable), prog)
    kids = [subprocess.Popen([prog, "-I", "-c", "import time; time.sleep(30)"]) for _ in range(2)]
    try:
        time.sleep(0.5)
        check("the stand-in programs run", all(k.poll() is None for k in kids))
        mine = app.own_processes()
        got = sorted(mine.get(long_name[:15], []))
        check("own_processes: the same pids as pgrep -x (15 characters)", got == pgrep(long_name)
              and set(got) == {k.pid for k in kids}, (got, pgrep(long_name)))
        check("own_processes: this program itself", os.getpid() in sum(mine.values(), []))
        check("own_processes: never another person's", all(os.stat(f"/proc/{p}").st_uid == os.getuid()
                                                             for ps in mine.values() for p in ps if os.path.exists(f"/proc/{p}")))
        fake = {"id": "t", "name": "T", "where": "system", "exec": prog}
        saved = app.binary
        app.binary = lambda a: long_name
        try:
            check("pids: with own_processes, the same as before", sorted(app.pids(fake, [], mine))
                  == sorted(app.pids(fake, [])))
            check("pids: a pid of the box's is not the system's", kids[0].pid not in
                  app.pids(fake, [(kids[0].pid, long_name[:15])], mine))
        finally:
            app.binary = saved
        # the list itself: 40 applications, no pgrep at all
        calls = []
        real_run = subprocess.run

        def run(cmd, *a, **kw):
            if cmd and os.path.basename(str(cmd[0])) == "pgrep":
                calls.append(cmd)
            return real_run(cmd, *a, **kw)
        saved = (app.all_apps, app.box_processes, app.other_browser_state, app.builtin, app.binary, subprocess.run)
        app.all_apps = lambda: [{"id": f"a{i}", "name": f"A{i}", "where": "system"} for i in range(39)] + [
            {"id": "t", "name": "T", "where": "system"}]
        app.box_processes = lambda: []
        app.other_browser_state = lambda: ("installed", False)
        app.builtin = lambda: []
        app.binary = lambda a: long_name if a["id"] == "t" else f"nosuchprog{a['id']}"
        subprocess.run = run
        try:
            r = app.listing(None)
        finally:
            app.all_apps, app.box_processes, app.other_browser_state, app.builtin, app.binary, subprocess.run = saved
        running = {a["id"]: a["running"] for a in r.data["applications"]}
        check("listing: no pgrep for 40 applications", not calls, len(calls))
        check("listing: the running one said running, the others not",
              running.get("t") is True and not any(v for k, v in running.items() if k != "t"), running)
    finally:
        for k in kids:
            k.kill()
            k.wait()
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"{COUNT[0] - len(FAILED)}/{COUNT[0]} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
