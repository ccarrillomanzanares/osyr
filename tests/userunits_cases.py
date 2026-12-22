#!/usr/bin/env python3
"""OSYR — the person's own systemd user units once their encrypted home is open (osyr/userunits.py,
/usr/lib/osyr/osyr-user-units; docs/MULTIUSER-PLAN.md 2.3.2, "User units after the home opens").

17 Dec 2026, a laptop on v0.60/v0.61: the user manager starts (pam_systemd) about 3 s before pam_osyr_home.so adds
the home's key, so it never saw ~/.config/systemd/user, and two units the person had enabled did not start at login.

  1. The walk (to_start) over a fake manager: what it starts and what it leaves alone.
  2. refresh() and the program with a recording systemctl: daemon-reload first, one start with --no-block, nothing
     when the home is locked, for root, without a runtime folder, or from the tree outside a test.
  3. A real systemd user manager of this machine's systemd (a private one, in a scope of the tester's own manager,
     with its own runtime folder and unit path): the "home" folder appears only after it started, as at a login; the
     program starts the enabled service, timer and oneshot, the shipped unit whose condition was false, and starts
     nothing twice (a second run starts nothing). Skipped when this machine cannot run one.

Usage: tests/userunits_cases.py     prints the cases that fail; exit code 1 if any.
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tmpclean  # noqa: E402,F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
PROGRAM = os.path.join(LIB, "osyr-user-units")
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-userunits-"))
HOME = os.path.join(TMP, "home")
os.makedirs(HOME)
os.environ.update(HOME=HOME, XDG_STATE_HOME=os.path.join(HOME, ".local", "state"))
os.environ.pop("DBUS_SESSION_BUS_ADDRESS", None)     # (never the tester's own session bus)
sys.path.insert(0, LIB)
from osyr import userunits  # noqa: E402

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def write(path, text, mode=0o644):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, mode)
    return path


def unit(name, state="inactive", exit_ts="0", load="loaded", job="", refuse="no", wants="", requires="", upholds=""):
    return {"Id": name, "LoadState": load, "ActiveState": state, "InactiveExitTimestampMonotonic": exit_ts,
            "Job": job, "RefuseManualStart": refuse, "Wants": wants, "Requires": requires, "Upholds": upholds}


def fake_show(units, asked=None):
    def show(names):
        if asked is not None:
            asked.append(list(names))
        return [units.get(n) or unit(n, load="not-found") for n in names]
    return show


# --- 1. the walk -----------------------------------------------------------------------------------------------

def walk():
    units = {u["Id"]: u for u in (
        unit("default.target", "active", "5", wants="pipewire.service osyr-call.service mine.service ran.service "
             "failed.service pending.service masked.service refuse.service gone.service sub.target",
             requires="basic.target"),
        unit("basic.target", "active", "4", wants="timers.target sockets.target paths.target app.slice"),
        unit("timers.target", "active", "3", wants="osyr-docsearch.timer mine.timer"),
        unit("sockets.target", "active", "3", wants="pipewire.socket"),
        unit("paths.target", "active", "3", wants="mine.path"),
        unit("app.slice", "active", "2", wants="sliced.service"),
        unit("sliced.service"),
        unit("pipewire.service", "active", "6", wants="wireplumber.service"),
        unit("wireplumber.service", "active", "6", wants="wp-extra.service"),
        unit("wp-extra.service"),                          # a running unit's new want: started as at boot
        unit("osyr-call.service"),                         # its condition was false at the manager's start
        unit("mine.service"),                              # the person's, invisible until the reload
        unit("mine.timer"),
        unit("mine.path"),
        unit("ran.service", "inactive", "7", wants="ran-child.service"),   # a oneshot that already ran
        unit("ran-child.service"),
        unit("failed.service", "failed", "8", wants="failed-child.service"),
        unit("failed-child.service"),
        unit("pending.service", job="12 start"),           # a job already queued (a login at the same moment)
        unit("masked.service", load="masked"),
        unit("refuse.service", refuse="yes"),
        unit("osyr-docsearch.timer", "active", "3"),
        unit("pipewire.socket", "active", "2"),
        unit("sub.target", wants="sub-child.service"),     # a whole target the person made: it and what it wants
        unit("sub-child.service"),
    )}
    asked = []
    got = userunits.to_start(fake_show(units, asked))
    want = {"osyr-call.service", "mine.service", "mine.timer", "mine.path", "wp-extra.service", "sub.target",
            "sub-child.service"}
    check("walk-starts-the-never-started", set(got) == want, sorted(got))
    check("walk-each-once", len(got) == len(set(got)), got)
    for name in ("pipewire.service", "ran.service", "failed.service", "pending.service", "masked.service",
                 "refuse.service", "osyr-docsearch.timer", "gone.service"):
        check(f"walk-leaves-{name.split('.')[0]}", name not in got, got)
    flat = [n for batch in asked for n in batch]
    check("walk-not-into-what-ran-or-failed", "ran-child.service" not in flat and "failed-child.service" not in flat,
          flat)
    check("walk-not-into-slices", "app.slice" not in flat and "sliced.service" not in flat, flat)
    check("walk-asks-each-unit-once", len(flat) == len(set(flat)), flat)
    check("walk-batches-by-level", len(asked) <= 4 and asked[0] == ["default.target"], asked)
    # default.target still waiting for its job (the login came before the manager finished starting): walked anyway
    units["default.target"] = unit("default.target", job="1 start", wants="mine.service", requires="basic.target")
    got = userunits.to_start(fake_show(units))
    check("walk-default-target-pending", "default.target" not in got and "mine.service" in got
          and "mine.timer" in got, got)
    # a name that is not a unit name is never followed
    units["default.target"] = unit("default.target", "active", "5", wants="bad/../name.service ok.service")
    units["ok.service"] = unit("ok.service")
    got = userunits.to_start(fake_show(units))
    check("walk-odd-names-skipped", got == ["ok.service"], got)
    stats = {}
    userunits.to_start(fake_show(units), stats)
    check("walk-odd-names-counted", stats == {"skipped": 1, "cut": 0}, stats)
    # names as systemctl show prints them: an escaped one (systemd-escape, a template's instance) comes in double
    # quotes with its backslash doubled; the unit's real name keeps one backslash
    units["default.target"] = unit("default.target", "active", "5",
                                   wants='-dash.service "tpl@a\\\\x2db.service" "odd\\\\x20name.service"')
    for n in ("-dash.service", "tpl@a\\x2db.service", "odd\\x20name.service"):
        units[n] = unit(n)
    got = userunits.to_start(fake_show(units))
    check("walk-escaped-names", got == ["-dash.service", "tpl@a\\x2db.service", "odd\\x20name.service"], got)
    check("names-of-unreadable", userunits.names_of('"open.service') == [])
    # the bound on the walk: counted, never silent
    big = {"default.target": unit("default.target", "active", "5",
                                  wants=" ".join(f"u{i}.service" for i in range(userunits.MAX_UNITS + 5)))}
    big.update({f"u{i}.service": unit(f"u{i}.service") for i in range(userunits.MAX_UNITS + 5)})
    stats = {}
    got = userunits.to_start(fake_show(big), stats)
    check("walk-cut-counted", stats["cut"] == 1 and len(got) == userunits.MAX_UNITS - 1, (stats, len(got)))


# --- 2. refresh() and the program, with a recording systemctl --------------------------------------------------

FAKE = r'''#!/usr/bin/env python3
import json, os, sys
log = os.environ["FAKE_SYSTEMCTL_LOG"]
with open(log, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\n")
a = sys.argv[1:]
if a[:1] != ["--user"]:
    sys.exit(3)
a = a[1:]
if a[:1] == ["daemon-reload"]:
    sys.exit(int(os.environ.get("FAKE_RELOAD_RC", "0")))
if a[:1] == ["show"] and "InvocationID" in a:
    print(os.environ.get("FAKE_INVOCATION", "0123456789abcdef0123456789abcdef"))
    sys.exit(0)
if a[:1] == ["show"]:
    units = json.load(open(os.environ["FAKE_SYSTEMCTL_STATE"]))
    names = a[a.index("--") + 1:]
    blocks = []
    for n in names:
        u = units.get(n, {"Id": n, "LoadState": "not-found"})
        blocks.append("\n".join(f"{k}={v}" for k, v in u.items()))
    print("\n\n".join(blocks))
    sys.exit(0)
if a[:1] == ["is-active"]:
    sys.exit(0 if os.environ.get("FAKE_WP_ACTIVE") == "1" else 3)
if a[:1] == ["restart"]:
    sys.exit(0)
if a[:1] == ["start"]:
    bad = os.environ.get("FAKE_START_FAIL", "")
    sys.exit(1 if bad == "*" or bad in a[a.index("--") + 1:] else 0)
sys.exit(1)
'''


FAKE_JOURNALCTL = r'''#!/usr/bin/env python3
import os, sys
with open(os.environ["FAKE_SYSTEMCTL_LOG"] + ".journal", "a") as f:
    f.write(" ".join(sys.argv[1:]) + "\n")
sys.stdout.write(os.environ.get("FAKE_JOURNAL", ""))
'''


def calls(log):
    try:
        return [json.loads(x) for x in open(log).read().splitlines()]
    except OSError:
        return []


def tools_log():
    try:
        return [json.loads(x) for x in open(os.path.join(HOME, ".local", "state", "osyr", "tools.log"))
                if '"user-units"' in x]
    except OSError:
        return []


def recorded():
    d = os.path.join(TMP, "rec")
    bindir = os.path.join(d, "bin")
    write(os.path.join(bindir, "systemctl"), FAKE, 0o755)
    write(os.path.join(bindir, "journalctl"), FAKE_JOURNALCTL, 0o755)
    state = write(os.path.join(d, "state.json"), json.dumps({
        "default.target": unit("default.target", "active", "5", wants="mine.service pipewire.service",
                               requires="basic.target"),
        "basic.target": unit("basic.target", "active", "4", wants="timers.target"),
        "timers.target": unit("timers.target", "active", "3", wants="mine.timer"),
        "mine.service": unit("mine.service"), "mine.timer": unit("mine.timer"),
        "pipewire.service": unit("pipewire.service", "active", "6")}))
    rt = os.path.join(d, "run")
    os.makedirs(rt, mode=0o700, exist_ok=True)
    log = os.path.join(d, "calls.log")
    env = {k: v for k, v in os.environ.items() if k not in ("OSYR_HOME_LOCKED",)}
    env.update(PATH=bindir + ":" + os.environ.get("PATH", "/usr/bin:/bin"), XDG_RUNTIME_DIR=rt,
               FAKE_SYSTEMCTL_LOG=log, FAKE_SYSTEMCTL_STATE=state, OSYR_USER_UNITS_TREE="1")

    def run(**extra):
        if os.path.exists(log):
            os.unlink(log)
        e = dict(env)
        for k, v in extra.items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v
        p = subprocess.run([PROGRAM], env=e, capture_output=True, text=True, timeout=60)
        return p, calls(log)

    p, c = run()
    verbs = [x[1] for x in c]
    check("program-exits-0", p.returncode == 0 and p.stdout == "" and p.stderr == "", (p.returncode, p.stderr[-300:]))
    check("program-reload-first", verbs[:1] == ["daemon-reload"] and verbs[-3:] == ["start", "start", "is-active"]
          and all(v == "show" for v in verbs[1:-3]), verbs)
    starts = [x for x in c if x[1] == "start"]
    check("program-starts-new-only-one-by-one", all(x[:4] == ["--user", "start", "--no-block", "--"] and len(x) == 5
                                                    for x in starts)
          and sorted(x[4] for x in starts) == ["mine.service", "mine.timer"], starts)
    check("program-every-call-user", all(x[0] == "--user" for x in c), c)
    t = tools_log()
    check("program-traced", bool(t) and t[-1].get("event") == "ok" and t[-1].get("code") == "OK"
          and t[-1].get("detail") == "2 started, 0 failed, 0 skipped", t[-1:])
    # WirePlumber's state folder (22 Dec 2026): made 0700 once the home is open; restarted once, and only, when it is
    # running and its journal shows it could not use the folder
    wp = os.path.join(HOME, ".local", "state", "wireplumber")
    check("wp-folder-made-private", os.path.isdir(wp) and os.stat(wp).st_mode & 0o077 == 0, oct(os.stat(wp).st_mode))
    check("wp-inactive-not-restarted", not [x for x in c if x[1] == "restart"], c)
    bad_journal = "E 10:00 failed to create directory /home/u/.local/state/wireplumber: Required key not available\n"
    p, c = run(FAKE_WP_ACTIVE="1", FAKE_JOURNAL=bad_journal)
    rs = [x for x in c if x[1] == "restart"]
    check("wp-failure-restarted-once", rs == [["--user", "restart", "--no-block", "wireplumber.service"]], c)
    check("wp-failure-traced-counts-only", tools_log()[-1].get("detail", "").endswith(", wireplumber restarted")
          and "Required" not in json.dumps(tools_log()[-1]), tools_log()[-1])
    jl = open(os.path.join(TMP, "rec", "calls.log.journal")).read()
    check("wp-journal-of-this-run-only", "_SYSTEMD_INVOCATION_ID=0123456789abcdef0123456789abcdef" in jl and " -b" not in jl, jl)
    p, c = run(FAKE_WP_ACTIVE="1", FAKE_INVOCATION="")
    check("wp-no-invocation-not-restarted", not [x for x in c if x[1] == "restart"], c)
    p, c = run(FAKE_WP_ACTIVE="1", FAKE_JOURNAL="I started\n")
    check("wp-no-failure-not-restarted", not [x for x in c if x[1] == "restart"] and p.returncode == 0, c)
    p, c = run(FAKE_WP_ACTIVE="0", FAKE_JOURNAL=bad_journal)
    check("wp-not-running-not-restarted", not [x for x in c if x[1] == "restart"], c)
    p, c = run(OSYR_HOME_LOCKED="1")
    check("program-locked-home-nothing", p.returncode == 0 and c == [], c)
    check("program-locked-home-traced", tools_log()[-1].get("code") == "HOME_LOCKED", tools_log()[-1:])
    p, c = run(XDG_RUNTIME_DIR=None)
    check("program-no-manager-nothing", p.returncode == 0 and c == [] and tools_log()[-1].get("code") == "NO_MANAGER",
          c)
    p, c = run(OSYR_USER_UNITS_TREE=None)
    check("program-tree-copy-never-acts", p.returncode == 0 and c == []
          and tools_log()[-1].get("code") == "NOT_IMAGE", c)
    p, c = run(FAKE_RELOAD_RC="1")
    check("program-reload-failed-no-start", p.returncode == 0 and [x[1] for x in c] == ["daemon-reload"]
          and tools_log()[-1].get("event") == "fail" and tools_log()[-1].get("code") == "RELOAD_FAILED", c)
    # one unit that cannot be queued: the other still starts, the run is partial, counts only
    p, c = run(FAKE_START_FAIL="mine.timer")
    t = tools_log()[-1]
    check("program-one-bad-unit-partial", p.returncode == 0 and len([x for x in c if x[1] == "start"]) == 2
          and t.get("event") == "partial" and t.get("code") == "PARTIAL"
          and t.get("detail") == "1 started, 1 failed, 0 skipped", t)
    p, c = run(FAKE_START_FAIL="*")
    check("program-all-bad-partial", tools_log()[-1].get("detail") == "0 started, 2 failed, 0 skipped", tools_log()[-1])
    p, c = run(PATH="/nonexistent")
    check("program-no-systemctl-exits-0", p.returncode == 0 and tools_log()[-1].get("event") == "fail",
          (p.returncode, tools_log()[-1:]))
    # the lock: in the person's runtime folder, private
    st = os.stat(os.path.join(TMP, "rec", "run", "osyr", "user-units.lock"))
    check("program-lock-private", st.st_mode & 0o077 == 0, oct(st.st_mode))
    # OSYR's own code that cannot be loaded (a broken update): still a trace, through osyr-trace
    broken = os.path.join(TMP, "broken")
    shutil.copytree(LIB, broken, ignore=shutil.ignore_patterns("__pycache__"))
    with open(os.path.join(broken, "osyr", "userunits.py"), "a") as f:
        f.write("\ndef (:\n")
    p = subprocess.run([os.path.join(broken, "osyr-user-units")], env=dict(env, OSYR_USER_UNITS_TREE="1"),
                       capture_output=True, text=True, timeout=60)
    t = tools_log()[-1]
    check("program-import-error-traced", p.returncode == 0 and p.stderr == "" and t.get("event") == "fail"
          and t.get("code") == "IMPORT" and t.get("detail") == "SyntaxError", (p.stderr[-300:], t))
    # root: never (root's own manager is not a person's)
    src = open(os.path.join(LIB, "osyr", "userunits.py")).read()
    check("program-root-skipped", 'os.getuid() == 0:\n        return "ROOT"' in src)


# --- 3. a real user manager -------------------------------------------------------------------------------------

SYSTEMD = "/usr/lib/systemd/systemd"


def real_manager():
    if not (os.path.exists(SYSTEMD) and shutil.which("systemd-run") and shutil.which("systemctl")
            and os.environ.get("XDG_RUNTIME_DIR")):
        print("skip real-manager: no systemd user manager here")
        return
    d = os.path.join(TMP, "um")
    rt, sysd, cfg = os.path.join(d, "run"), os.path.join(d, "sys"), os.path.join(d, "cfg")
    count = os.path.join(d, "count")
    os.makedirs(rt, mode=0o700)
    os.makedirs(count)
    # the image's side: a target tree like the user manager's, a running service, a oneshot that runs at the start,
    # and a unit whose condition looks in the home (osyr-call.service's kind)
    write(os.path.join(sysd, "default.target"), "[Unit]\nRequires=basic.target\nAfter=basic.target\n")
    write(os.path.join(sysd, "basic.target"), "[Unit]\nWants=sockets.target timers.target paths.target\n"
                                              "After=sockets.target timers.target paths.target\n")
    for t in ("sockets", "timers", "paths"):
        write(os.path.join(sysd, f"{t}.target"), "[Unit]\n")
    # how a user manager ends (systemd's own three units, shortened): `systemctl --user exit` stops every unit first
    write(os.path.join(sysd, "shutdown.target"), "[Unit]\nDefaultDependencies=no\nRefuseManualStart=yes\n")
    write(os.path.join(sysd, "exit.target"), "[Unit]\nDefaultDependencies=no\nRequires=systemd-exit.service\n"
                                             "After=systemd-exit.service\nAllowIsolate=yes\n")
    write(os.path.join(sysd, "systemd-exit.service"), "[Unit]\nDefaultDependencies=no\nRequires=shutdown.target\n"
                                                      "After=shutdown.target\n[Service]\nType=oneshot\n"
                                                      "ExecStart=systemctl --user --force exit\n")

    def counting(name, extra="", typ="simple", cond=""):
        tail = "; exec sleep 300" if typ == "simple" else ""
        return (f"[Unit]\n{cond}\n[Service]\nType={typ}\n"
                f"ExecStart=/bin/sh -c 'echo x >> {count}/{name}{tail}'\n{extra}")
    write(os.path.join(sysd, "shipped.service"), counting("shipped"))
    write(os.path.join(sysd, "shipped-once.service"), counting("shipped-once", typ="oneshot"))
    write(os.path.join(sysd, "shipped-cond.service"),
          counting("shipped-cond", cond=f"ConditionPathExists={cfg}/osyr/accounts.json"))
    for u in ("shipped.service", "shipped-once.service", "shipped-cond.service"):
        os.makedirs(os.path.join(sysd, "default.target.wants"), exist_ok=True)
        os.symlink(os.path.join(sysd, u), os.path.join(sysd, "default.target.wants", u))
    env = {k: v for k, v in os.environ.items() if k not in ("DBUS_SESSION_BUS_ADDRESS", "OSYR_HOME_LOCKED")}
    env.update(XDG_RUNTIME_DIR=rt, XDG_CONFIG_HOME=cfg, XDG_DATA_HOME=os.path.join(d, "data"),
               SYSTEMD_UNIT_PATH=f"{cfg}/systemd/user:{sysd}")
    scope = f"osyr-userunits-test-{os.getpid()}"
    try:
        mgr = subprocess.Popen(["systemd-run", "--user", "--scope", "-q", "-p", "Delegate=yes", f"--unit={scope}",
                                "env", "-u", "DBUS_SESSION_BUS_ADDRESS", f"XDG_RUNTIME_DIR={rt}",
                                f"XDG_CONFIG_HOME={cfg}", f"XDG_DATA_HOME={d}/data",
                                f"SYSTEMD_UNIT_PATH={cfg}/systemd/user:{sysd}", SYSTEMD, "--user"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    except OSError as e:
        print(f"skip real-manager: {e}")
        return

    def sc(*a):
        return subprocess.run(["systemctl", "--user", *a], env=env, capture_output=True, text=True, timeout=60)

    def counts():
        return {n: len(open(os.path.join(count, n)).read().split()) for n in sorted(os.listdir(count))}

    try:
        for _ in range(100):
            if sc("is-system-running").stdout.strip() in ("running", "degraded"):
                break
            if mgr.poll() is not None:
                break
            time.sleep(0.1)
        state = sc("is-system-running").stdout.strip()
        if state not in ("running", "degraded"):
            print(f"skip real-manager: the private manager did not start ({state or mgr.poll()})")
            return
        before = counts()
        check("real-start-as-a-login", before == {"shipped": 1, "shipped-once": 1}, before)
        # the home opens: the person's units, enable links and the condition's file become readable
        user = os.path.join(cfg, "systemd", "user")
        write(os.path.join(user, "mine.service"), counting("mine") + "[Install]\nWantedBy=default.target\n")
        write(os.path.join(user, "mine-once.service"), counting("mine-once", typ="oneshot")
              + "[Install]\nWantedBy=default.target\n")
        write(os.path.join(user, "mine-t.service"), counting("mine-t", typ="oneshot"))
        write(os.path.join(user, "mine-t.timer"), "[Timer]\nOnCalendar=*-*-* 04:00:00\nPersistent=true\n"
                                                   "[Install]\nWantedBy=timers.target\n")
        # names systemd escapes (a template's instance from systemd-escape, an escaped space), and a unit that cannot
        # be queued (it requires one that does not exist): it fails alone, the others start
        write(os.path.join(user, "tpl@.service"), counting("tpl", typ="oneshot"))
        write(os.path.join(user, "odd\\x20name.service"), counting("odd", typ="oneshot"))
        write(os.path.join(user, "badreq.service"), counting("badreq", cond="Requires=missing-xyz.service"))
        for u, t, link in (("mine.service", "default", None), ("mine-once.service", "default", None),
                           ("mine-t.timer", "timers", None), ("tpl@.service", "default", "tpl@a\\x2db.service"),
                           ("odd\\x20name.service", "default", None), ("badreq.service", "default", None)):
            os.makedirs(os.path.join(user, f"{t}.target.wants"), exist_ok=True)
            os.symlink(os.path.join(user, u), os.path.join(user, f"{t}.target.wants", link or u))
        write(os.path.join(cfg, "osyr", "accounts.json"), "{}\n")
        time.sleep(1.5)
        check("real-bug-without-the-program", counts() == before
              and sc("is-active", "mine.service").stdout.strip() != "active", counts())
        p = subprocess.run([PROGRAM], env=dict(env, OSYR_USER_UNITS_TREE="1"), capture_output=True, text=True,
                           timeout=120)
        want = {"shipped": 1, "shipped-once": 1, "shipped-cond": 1, "mine": 1, "mine-once": 1, "tpl": 1, "odd": 1}
        for _ in range(100):
            if counts() == want:
                break
            time.sleep(0.1)
        got = counts()
        check("real-program-exits-0", p.returncode == 0, p.stderr[-300:])
        check("real-enabled-units-start", got.get("mine") == 1 and got.get("mine-once") == 1, got)
        check("real-condition-now-true-starts", got.get("shipped-cond") == 1, got)
        check("real-escaped-names-start", got.get("tpl") == 1 and got.get("odd") == 1, got)
        check("real-bad-unit-alone", "badreq" not in got, got)
        check("real-nothing-twice", got.get("shipped") == 1 and got.get("shipped-once") == 1, got)
        act = sc("is-active", "mine.service", "mine-t.timer", "shipped-cond.service").stdout.split()
        check("real-active", act == ["active", "active", "active"], act)
        check("real-timer-did-not-fire", "mine-t" not in got, got)
        # a second login (another console) while this one runs: nothing starts again
        sc("stop", "mine.service")      # (the person stopped it by hand: it stays stopped)
        p = subprocess.run([PROGRAM], env=dict(env, OSYR_USER_UNITS_TREE="1"), capture_output=True, text=True,
                           timeout=120)
        time.sleep(1.5)
        again = counts()
        check("real-second-run-starts-nothing", again == want, again)
        check("real-stopped-by-hand-stays-stopped", sc("is-active", "mine.service").stdout.strip() == "inactive")
        t = tools_log()
        check("real-traced", len(t) >= 2 and t[-2].get("detail") == "6 started, 1 failed, 0 skipped"
              and t[-2].get("code") == "PARTIAL"
              # (the unit that cannot be queued is tried again and counted again: systemd keeps no mark of it)
              and t[-1].get("detail") == "0 started, 1 failed, 0 skipped", t[-2:])
    finally:
        sc("exit")
        try:
            mgr.wait(timeout=30)
        except subprocess.TimeoutExpired:
            mgr.send_signal(signal.SIGKILL)
            mgr.wait(timeout=10)
        # anything of this test still in its scope (its own processes only: the scope's cgroup)
        cg = subprocess.run(["systemctl", "--user", "show", "-p", "ControlGroup", "--value", f"{scope}.scope"],
                            capture_output=True, text=True, timeout=30).stdout.strip()
        if cg.startswith("/") and scope in cg:
            for dirpath, _, files in os.walk("/sys/fs/cgroup" + cg):
                if "cgroup.procs" in files:
                    for pid in open(os.path.join(dirpath, "cgroup.procs")).read().split():
                        try:
                            os.kill(int(pid), signal.SIGKILL)
                        except OSError:
                            pass


# --- 4. what the help and OSYR's hints tell people to enable can be enabled ----------------------------------------

def enable_hints():
    """Every unit shipped in /usr/lib/systemd/user that help.md or a hint in OSYR's code tells people to turn on with
    `systemctl --user enable` has an [Install] section (without one, enable makes no link and the unit never starts
    at a later login: osyr-call-ring until 17 Dec 2026), and stays opt-in: no link for everyone in post-build.sh, and
    the user preset disables it."""
    import re
    units = os.path.join(OVERLAY, "usr", "lib", "systemd", "user")
    texts = [open(os.path.join(OVERLAY, "usr", "share", "osyr", "help.md")).read()]
    for root, _, files in os.walk(os.path.join(LIB, "osyr")):
        texts += [open(os.path.join(root, f)).read() for f in files if f.endswith(".py")]
    named = set()
    for t in texts:
        for m in re.finditer(r"systemctl --user enable (?:--now )?([A-Za-z0-9@_.-]+)", t):
            n = m.group(1).rstrip(".")
            if n.upper() == "NAME":
                continue
            named.add(n if n.endswith((".service", ".timer", ".socket", ".path")) else n + ".service")
    shipped = {n for n in named if os.path.exists(os.path.join(units, n))}
    check("hints-found", {"osyr-call-ring.service", "osyr-sync.timer"} <= shipped, sorted(named))
    for n in sorted(shipped):
        text = open(os.path.join(units, n)).read()
        check(f"hint-{n}-has-install", re.search(r"^\[Install\]\s*\n(?:.*\n)*?WantedBy=\S+", text, re.M) is not None,
              text[-200:])
    postbuild = open(os.path.join(ROOT, "board", "osyr", "post-build.sh")).read()
    preset = open(os.path.join(OVERLAY, "etc", "systemd", "user-preset", "10-osyr.preset")).read()
    for n in ("osyr-call-ring.service", "osyr-mail-ring.service", "osyr-sync.timer"):
        check(f"opt-in-{n}-not-for-everyone", n not in postbuild, n)
        check(f"opt-in-{n}-preset-disabled", re.search(rf"^disable {re.escape(n)}$", preset, re.M) is not None, preset)


walk()
recorded()
enable_hints()
real_manager()
print(f"userunits: {TOTAL - len(FAILED)}/{TOTAL} passed")
sys.exit(1 if FAILED else 0)
