#!/usr/bin/env python3
"""OSYR — cases for what the shell tool says after a command that starts a service (osyr/shell.py, after_start).

11 Dec 2026, pilot 3 (stop-after-failing): 'systemctl start lircd' returned at once, the program died a moment later
("no device found"), and the model told the user the service was running. Now the result carries what the unit is 2 s
later and, when it is not active, the last log lines.

Usage: tests/service_cases.py     prints the cases that fail; exit code 1 if any. No model, no network.
"""
import os
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
HOME = tempfile.mkdtemp(prefix="osyr-service-")
os.environ.update(HOME=HOME, XDG_STATE_HOME=os.path.join(HOME, "state"))
from osyr import shell  # noqa: E402

failed = []
total = 0


def check(name, ok, detail=""):
    global total
    total += 1
    if not ok:
        failed.append(name)
        print(f"FAIL {name}: {detail}")


def fake(states, logs=None, types=None, results=None):
    seen = []

    def ctl(argv):
        seen.append(argv)
        if "show" in argv:
            u = argv[-1]
            return (f"ActiveState={states.get(u, 'inactive')}\nType={(types or {}).get(u, 'simple')}\n"
                    f"Result={(results or {}).get(u, 'success')}")
        if argv[0] == "journalctl":
            return (logs or {}).get(argv[argv.index("-u") + 1], "")
        return ""
    ctl.seen = seen
    return ctl


def result(code="OK", **data):
    return {"ok": code == "OK", "code": code, "data": {"exit": 0, "stdout": "", "stderr": "", **data}, "hint": None}


def main():
    for command, units in (("sudo systemctl start lircd", ["lircd"]),
                           ("systemctl restart a.service b && echo hi", ["a", "b"]),
                           ("service ssh start", ["ssh"]), ("sudo systemctl enable --now x", ["x"]),
                           ("systemctl status lircd", []), ("systemctl enable x", []), ("systemctl stop x", []),
                           ("systemctl start backup.timer", []), ("systemctl start 'a b", []), ("echo systemctl start x", []),
                           ("ls", [])):
        check(f"started_units: {command}", [u for u, _ in shell.started_units(command)] == units,
              shell.started_units(command))
    # the service dies at once: not active, with its log
    ctl = fake({"lircd": "failed"}, {"lircd": "err: /dev/lirc0: No such device\nerr: no device found, giving up"})
    r = shell.after_start("sudo systemctl start lircd", result(), wait=0, settle=0, ctl=ctl)
    check("a unit that is not active is said so, with its log", r["data"]["service"]["lircd"]["active"] == "failed"
          and "No such device" in r["data"]["service"]["lircd"]["journal"][0] and "NOT running" in r["hint"]
          and "Do not tell the user it is running" in r["hint"], r)
    # a unit that is active
    r = shell.after_start("systemctl start sshd", result(), wait=0, settle=0, ctl=fake({"sshd": "active"}))
    check("an active unit is confirmed, no log asked", r["data"]["service"] == {"sshd": {"active": "active"}}
          and "sshd is active" in r["hint"] and "NOT" not in r["hint"], r)
    # activating: one more look
    seq = iter(["activating", "active"])
    asked = []

    def slow(argv):
        asked.append(argv)
        return f"ActiveState={next(seq)}\nType=simple\nResult=success" if "show" in argv else ""
    r = shell.after_start("systemctl restart x", result(), wait=0, settle=0, ctl=slow)
    check("activating is looked at once more", r["data"]["service"]["x"]["active"] == "active" and len(asked) == 2, asked)
    # a one-shot unit that ran well is inactive afterwards: not a failure; one that failed is
    ctl = fake({"backup": "inactive", "bad": "inactive"}, {"bad": "boom"}, {"backup": "oneshot", "bad": "oneshot"},
               {"backup": "success", "bad": "exit-code"})
    r = shell.after_start("sudo systemctl start backup bad", result(), wait=0, settle=0, ctl=ctl)
    check("oneshot + success + inactive is fine, a failed oneshot is not", r["data"]["service"]["backup"] == {"active": "finished"}
          and r["data"]["service"]["bad"]["journal"] == ["boom"] and "bad is inactive" in r["hint"]
          and "backup is" not in r["hint"] and "NOT running" in r["hint"], r)
    # an active unit is looked at once, no second wait
    t = shell.time.monotonic()
    shell.after_start("systemctl start sshd", result(), wait=5, settle=0, ctl=fake({"sshd": "active"}))
    check("active at the first look: no wait", shell.time.monotonic() - t < 1, "")
    # the whole check is bounded
    slept = []
    real = shell.time.sleep
    shell.time.sleep = lambda x: slept.append(x)
    clock = [0.0]
    realm = shell.time.monotonic
    shell.time.monotonic = lambda: clock[0]
    shell.time.sleep = lambda x: (slept.append(x), clock.__setitem__(0, clock[0] + x))
    try:
        shell.after_start("systemctl start a b c d", result(), ctl=fake({}), settle=0)
    finally:
        shell.time.sleep, shell.time.monotonic = real, realm
    check("the check is bounded to the budget", sum(slept) <= shell.SERVICE_BUDGET, slept)
    # template units without an instance are left alone
    check("template unit without instance skipped", shell.started_units("systemctl start getty@ foo@.service") == [],
          shell.started_units("systemctl start getty@ foo@.service"))
    check("template unit with instance kept", [u for u, _ in shell.started_units("systemctl start getty@tty2")] == ["getty@tty2"], "")
    # a failed command is checked too (the log is what the model needs); a timeout and other commands are not
    r = shell.after_start("systemctl start x", result("EXIT_NONZERO"), wait=0, settle=0, ctl=fake({"x": "inactive"}))
    check("a non-zero exit gets the check too", "service" in r["data"] and "NOT running" in r["hint"], r)
    ctl = fake({})
    r = shell.after_start("systemctl start x", result("TIMEOUT"), wait=0, settle=0, ctl=ctl)
    check("a timeout is left as it was", "service" not in r["data"] and not ctl.seen, r)
    r = shell.after_start("ls -l", result(), wait=0, settle=0, ctl=ctl)
    check("another command is left as it was", "service" not in r["data"] and r["hint"] is None and not ctl.seen, r)
    # the existing hint stays
    res = result()
    res["hint"] = "The output was trimmed."
    r = shell.after_start("systemctl start x", res, wait=0, settle=0, ctl=fake({"x": "active"}))
    check("the earlier hint is kept", r["hint"].startswith("The output was trimmed. Checked"), r)
    print(f"{total - len(failed)}/{total} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
