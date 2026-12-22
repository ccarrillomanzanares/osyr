#!/usr/bin/env python3
"""OSYR — the order in which programs are ended when memory runs out (osyr/memorder.py; docs/ARCHITECTURE.md "When
memory runs out"), on the build machine: no sway, no systemd of the image's, no browser.

Usage: tests/memorder_cases.py     prints the cases that fail; exit code 1 if any.
It checks: the unit files and drop-ins carry the table's values (the user manager, the user services' default, the
session's essentials, the login on tty1, the models, the pressure killer's settings, its slice, its preset and the
defconfig line); the session, the locker, the chat, the vault, the box and the diagrams editor take their place; a
browser tab's engine (a stand-in, with a child as WebKit's processes) starts at the tab-on-show value and its child
inherits it, in its own scope through systemd-run (a stand-in) with OOMPolicy=kill in osyr-web.slice, and without
one when systemd-run fails; the bar's sync puts the tabs not on show first in line and the one on show back; a tab
ended by the OOM killer stays, not loaded, with one notice in fixed words and a line in the bar's log; the problem
report's oom.txt from a made-up journal (names, sizes and numbers, never a command line).
What only a booted image shows (the values on live processes, a memory hog in a tab's scope ended before the
session's bus) is in tests/vm-checks.sh, section [memorder].
"""
import configparser
import contextlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
USR = os.path.join(OVERLAY, "usr")
APP = os.path.join(USR, "lib", "falken", "apps", "browser")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-memorder-"))
RUN = os.path.join(HOME, "run")
BIN = os.path.join(HOME, "bin")
for d in (RUN, BIN):
    os.makedirs(d, mode=0o700)
os.chmod(HOME, 0o700)

FAILED, TOTAL = [], [0]


def check(name, ok, detail=""):
    TOTAL[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:700]}")


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def ini(rel):
    c = configparser.ConfigParser(strict=False, interpolation=None)
    c.optionxform = str
    c.read_string(read(rel))
    return c


def adj(pid):
    with open(f"/proc/{pid}/oom_score_adj") as fh:
        return int(fh.read().strip())


sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(USR, "lib", "osyr"))
from osyr import memorder as M  # noqa: E402

# --- The units: the table's values where systemd reads them -----------------------------------------------------

E = "board/osyr/rootfs-overlay/etc/systemd"


def units():
    check("user manager at -100 (user@.service drop-in)",
          ini(f"{E}/system/user@.service.d/osyr-memorder.conf")["Service"]["OOMScoreAdjust"] == str(M.SESSION))
    check("ordinary user services at 100 (user.conf.d)",
          ini(f"{E}/user.conf.d/osyr-memorder.conf")["Manager"]["DefaultOOMScoreAdjust"] == str(M.USER_SERVICES))
    for u in ("dbus", "pipewire", "pipewire-pulse", "wireplumber"):
        check(f"{u} with the session (-100)",
              ini(f"{E}/user/{u}.service.d/osyr-memorder.conf")["Service"]["OOMScoreAdjust"] == str(M.SESSION))
    check("the login on tty1 lets the session go down to the locker's -200",
          ini(f"{E}/system/getty@tty1.service.d/osyr-memorder.conf")["Service"]["OOMScoreAdjust"] == str(M.LOCKER))
    for unit, want in (("osyr-llama", 500), ("osyr-llama-vision", 600), ("osyr-embed", 800)):
        check(f"{unit} at {want}", ini(f"{E}/system/{unit}.service")["Service"]["OOMScoreAdjust"] == str(want))
    oomd = ini(f"{E}/oomd.conf.d/osyr-memorder.conf")["OOM"]
    check("oomd's limits", oomd["SwapUsedLimit"] == "90%" and oomd["DefaultMemoryPressureLimit"] == "40%"
          and oomd["DefaultMemoryPressureDurationSec"] == "15s", dict(oomd))
    sl = ini("board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-web.slice")["Slice"]
    check("the tabs' slice is watched by oomd", sl["ManagedOOMMemoryPressure"] == "kill"
          and sl["ManagedOOMSwap"] == "kill", dict(sl))
    check("oomd is enabled (preset)", re.search(r"^enable systemd-oomd\.service$",
                                               read(f"{E}/system-preset/10-osyr.preset"), re.M) is not None)
    defc = read("configs/osyr_x86_64_defconfig")
    check("oomd is built (defconfig)", re.search(r"^BR2_PACKAGE_SYSTEMD_OOMD=y$", defc, re.M) is not None)
    kern = read("board/osyr/kernel/kernel_base.config")
    check("the kernel has PSI on and memory cgroups", "CONFIG_PSI=y" in kern and "# CONFIG_PSI_DEFAULT_DISABLED is not set"
          in kern and "CONFIG_MEMCG=y" in kern)
    bench = read("scripts/bench-setup.sh")
    check("the diagnostic tunnel's two units with the session", bench.count("OOMScoreAdjust=-100") == 2)
    # the session's programs: sway's at -100 before sway starts, the locker's at -200 before swaylock starts
    sess = read("board/osyr/rootfs-overlay/usr/bin/osyr-session")
    # (sway is started by run_sway since the log cap, 22 Dec 2026: the value is set before its first call, not before the function)
    check("osyr-session puts the session at -100 before sway", sess.index("echo -100 > /proc/self/oom_score_adj")
          < sess.index("\nrun_sway\n"))
    idle = read("board/osyr/rootfs-overlay/usr/bin/osyr-idle")
    check("osyr-idle puts the locker at -200 before swaylock", idle.index("echo -200 > /proc/self/oom_score_adj")
          < idle.index("swaylock -C"))
    check("the chat and the vault take the session's place",
          "memorder.own(memorder.SESSION)" in read("board/osyr/rootfs-overlay/usr/bin/osyr-chat")
          and "memorder.own(memorder.SESSION)" in read("board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault"))
    box = read("board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py")
    # (three since 7b7a8885: the camera's own container too)
    check("the box's programs at 700 (create, the converter, the camera and the microphone)",
          box.count('f"--oom-score-adj={memorder.BOX}"') == 4
          and M.BOX == 700)
    dia = read("board/osyr/rootfs-overlay/usr/lib/falken/apps/diagrams/diagrams_editor.py")
    check("the diagrams editor's engine at 800", "ENGINE_OOM_ADJ = 800" in dia and "fh.write(str(ENGINE_OOM_ADJ))" in dia)
    check("the order of the table", M.TAB_HIDDEN > M.TAB_SHOWN >= M.ENGINE > M.BOX > 600 > 500 > M.USER_SERVICES > 0
          > M.SESSION > M.LOCKER)


def own_place():
    """memorder.own in a child: raised, then lowered back down to where it started (allowed), never below."""
    p = subprocess.run([sys.executable, "-I", "-c", f"""
import sys; sys.path.insert(0, {os.path.join(USR, 'lib', 'osyr')!r})
from osyr import memorder as M
start = int(open('/proc/self/oom_score_adj').read())
up = M.own(start + 300); a = int(open('/proc/self/oom_score_adj').read())
back = M.own(start + 100); b = int(open('/proc/self/oom_score_adj').read())
print(start, up, a, back, b, M.own(-1000))
"""], capture_output=True, text=True, timeout=30)
    w = p.stdout.split()
    check("own raises, lowers back down to its floor, refuses below it (no root here)",
          len(w) == 6 and w[1] == "True" and int(w[2]) == int(w[0]) + 300 and w[3] == "True"
          and int(w[4]) == int(w[0]) + 100 and (w[5] == "False" or os.geteuid() == 0), (p.stdout, p.stderr))


# --- The browser: a tab's engine -------------------------------------------------------------------------------

FAKECOG = os.path.join(BIN, "fakecog")
with open(FAKECOG, "w") as f:
    # cog's stand-in: its file for the bar, a child (as WebKit's web process), its own and its child's oom_score_adj
    f.write(f"""#!{sys.executable}
import json, os, subprocess, sys, time
app = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--gapplication-app-id="))
tab = app.rsplit(".", 1)[1]
d = os.path.join(os.environ["XDG_RUNTIME_DIR"], "falken", "browser-bar")
os.makedirs(d, mode=0o700, exist_ok=True)
with open(os.path.join(d, tab), "w") as fh:
    fh.write(f"falken-browser-bar 1\\npid {{os.getpid()}}\\nview page\\naddress {{sys.argv[-1]}}\\n")
kid = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
with open(os.path.join(os.environ["HOME"], "engines.jsonl"), "a") as fh:
    fh.write(json.dumps({{"tab": tab, "pid": os.getpid(), "kid": kid.pid, "url": sys.argv[-1],
                         "adj": int(open("/proc/self/oom_score_adj").read())}}) + "\\n")
if "quits-at-once" in sys.argv[-1]:
    kid.kill()
    sys.exit(3)
time.sleep(600)
""")
os.chmod(FAKECOG, 0o755)
FAKERUN = os.path.join(BIN, "fake-systemd-run")
with open(FAKERUN, "w") as f:
    # systemd-run's stand-in: notes its words, fails when asked to, else becomes the command after "--" (exec); like
    # systemd 258's, it replaces ${NAME} in that command with the environment unless --expand-environment=no is given
    f.write(f"""#!{sys.executable}
import json, os, re, sys
with open(os.path.join(os.environ["HOME"], "systemd-run.jsonl"), "a") as fh:
    fh.write(json.dumps(sys.argv[1:]) + "\\n")
if os.path.exists(os.path.join(os.environ["HOME"], "run-fails")):
    sys.exit(1)
cut = sys.argv.index("--")
rest = sys.argv[cut + 1:]
if "--expand-environment=no" not in sys.argv[1:cut]:
    rest = [re.sub(r"\\$\\{{([A-Za-z_][A-Za-z0-9_]*)\\}}", lambda m: os.environ.get(m.group(1), ""), w) for w in rest]
os.execv(rest[0], rest)
""")
os.chmod(FAKERUN, 0o755)
for var in ("SWAYSOCK", "OSYR_CHAT_SESSION", "FALKEN_REQUEST", "FALKEN_CALLER", "XDG_CONFIG_HOME", "XDG_STATE_HOME"):
    os.environ.pop(var, None)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=RUN, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_CACHE_HOME=os.path.join(HOME, "cache"), FALKEN_BROWSER_COG=FAKECOG, WAYLAND_DISPLAY="wayland-test",
                  FALKEN_BROWSER_SYSTEMD_RUN=FAKERUN, PATH=BIN + os.pathsep + os.environ["PATH"])
sys.path[:0] = [os.path.join(USR, "lib", "falken"), APP]

import browser_app as B  # noqa: E402
import browser_strip as S  # noqa: E402

B.ENGINE_WAIT = 0.3
B.ensure_link = lambda: None
NOTICES = []
S.notice = lambda title, body: NOTICES.append((title, body))
S.fetch_icons = lambda slots: None
SWAY = {"tree": None}
B.sway_ready = lambda: SWAY["tree"] is not None
B.sway_get = lambda kind: SWAY["tree"] if kind == "get_tree" else []
VMSTAT = os.path.join(HOME, "vmstat")
PRESSURE = os.path.join(HOME, "pressure")
S.VMSTAT, S.PRESSURE = VMSTAT, PRESSURE


def fake_memory(kills, avg10=0.0):
    with open(VMSTAT, "w") as fh:
        fh.write(f"nr_free_pages 1000\noom_kill {kills}\n")
    with open(PRESSURE, "w") as fh:
        fh.write(f"some avg10={avg10:.2f} avg60=0.00 avg300=0.00 total=1\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=1\n")


def engines():
    try:
        with open(os.path.join(HOME, "engines.jsonl")) as fh:
            return [json.loads(x) for x in fh]
    except OSError:
        return []


def systemd_runs():
    try:
        with open(os.path.join(HOME, "systemd-run.jsonl")) as fh:
            return [json.loads(x) for x in fh]
    except OSError:
        return []


def engine_errors():
    errs = ""
    for root, _d, files in os.walk(HOME):
        for fn in sorted(files):
            if fn.startswith("browser-engine"):
                errs += open(os.path.join(root, fn), errors="replace").read()
    return errs


def wait_for(pred, secs=10):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.05)
    return pred()


def tree(shown, hidden):
    """A made-up sway tree: `shown` on workspace 2, `hidden` in the scratchpad."""
    pids = B.engine_pids()

    def node(i, t):
        return {"id": 100 + i, "type": "con", "app_id": f"falken-browser.{t}", "pid": pids[t], "name": f"[s] {t}",
                "nodes": [], "floating_nodes": []}
    return {"id": 1, "type": "root", "nodes": [
        {"id": 2, "type": "output", "name": "HEADLESS-1", "nodes": [
            {"id": 3, "type": "workspace", "name": "2", "nodes": [node(i, t) for i, t in enumerate(shown)],
             "floating_nodes": []}]},
        {"id": 4, "type": "output", "name": "__i3", "nodes": [
            {"id": 5, "type": "workspace", "name": "__i3_scratch", "nodes": [],
             "floating_nodes": [node(50 + i, t) for i, t in enumerate(hidden)]}]}]}


def run_tabs(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = S.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def end_all():
    for t in B.load_tabs()["tabs"]:
        for p in B.engine_processes(t["pid"])[::-1]:
            try:
                os.kill(p, signal.SIGKILL)
            except OSError:
                pass
        try:
            os.waitpid(int(t["pid"]), 0)
        except (OSError, ChildProcessError):
            pass


def browser():
    fake_memory(3)
    # no user manager (no private socket): the engine starts as before, at the tab-on-show value, its child too
    a = B.start_tab("https://a.example/")
    got = wait_for(lambda: any(e["tab"] == a for e in engines()))
    e = next((e for e in engines() if e["tab"] == a), {})
    check("no user manager: no scope, the engine as before", got and not systemd_runs(), systemd_runs())
    check("the engine starts at 800, its child (WebKit's) inherits it",
          e.get("adj") == M.TAB_SHOWN == B.TAB_SHOWN and adj(e["kid"]) == 800, e)
    # with the person's user manager: the engine in a scope of its own, osyr-web.slice, OOMPolicy=kill
    os.makedirs(os.path.join(RUN, "systemd"), mode=0o700)
    open(os.path.join(RUN, "systemd", "private"), "w").close()
    b = B.start_tab("https://b.example/")
    wait_for(lambda: any(e["tab"] == b for e in engines()))
    words = systemd_runs()[-1] if systemd_runs() else []
    eb = next((e for e in engines() if e["tab"] == b), {})
    check("a scope of its own: --user --scope in osyr-web.slice, OOMPolicy=kill, a unit named for the tab",
          words[:2] == ["--user", "--scope"] and "--slice=osyr-web.slice" in words and "--property=OOMPolicy=kill" in words
          and "--collect" in words and any(re.fullmatch(rf"--unit=osyr-web-{b}-[0-9a-f]{{6}}\.scope?", w) or
                                           re.fullmatch(rf"--unit=osyr-web-{b}-[0-9a-f]{{6}}", w) for w in words)
          and "--expand-environment=no" in words[:words.index("--")] and words[words.index("--") + 1:words.index("--") + 3] == ["/bin/sh", "-c"]
          and words[words.index("--") + 4:words.index("--") + 6] == ["sh", FAKECOG], words)
    check("in its scope: the same pid (exec), at 800", eb.get("pid") == B.engine_pids().get(b) and eb.get("adj") == 800,
          (eb, B.engine_pids()))
    check("the report's name for that scope is a browser tab",
          M.unit_kind(f"/user.slice/user-1000.slice/user@1000.service/osyr.slice/osyr-web.slice/"
                      f"{next(w for w in words if w.startswith('--unit=')).split('=', 1)[1]}.scope") == f"a browser tab ({b})")
    # an address with ${NAME} in it reaches the engine as it is (systemd-run would put the person's environment there)
    addr = "https://x.example/?a=${HOME}${DBUS_SESSION_BUS_ADDRESS}"
    x = B.start_tab(addr)
    wait_for(lambda: any(e["tab"] == x for e in engines()))
    ex = next((e for e in engines() if e["tab"] == x), {})
    check("an address with ${HOME} reaches the engine unchanged (--expand-environment=no)",
          ex.get("url") == addr and systemd_runs()[-1][-1] == addr, (ex, systemd_runs()[-1:]))
    B.end_engine(ex["pid"])
    os.waitpid(ex["pid"], 0)
    # an engine that ends at once inside its scope is not taken for a refusal: no second start, nothing written
    errs_before = engine_errors()
    n = len(systemd_runs())
    q = B.start_tab("https://quits-at-once.example/")
    started = [e for e in engines() if e["tab"] == q]
    check("an engine that ends at once in its scope: not started again without one, no false line",
          len(started) == 1 and len(systemd_runs()) == n + 1 and engine_errors() == errs_before,
          (started, systemd_runs()[n:], engine_errors()[len(errs_before):]))
    try:
        os.waitpid(started[0]["pid"], 0)
    except (OSError, ChildProcessError, IndexError):
        pass
    # systemd-run refused: the tab starts again without a scope, and the engines' error file says so
    open(os.path.join(HOME, "run-fails"), "w").close()
    n = len(systemd_runs())
    c = B.start_tab("https://c.example/")
    wait_for(lambda: any(e["tab"] == c for e in engines()))
    os.unlink(os.path.join(HOME, "run-fails"))
    ec = next((e for e in engines() if e["tab"] == c), {})
    errs = engine_errors()
    check("systemd-run failed: the tab started without a scope, once, and it is written down",
          len(systemd_runs()) == n + 1 and ec.get("pid") == B.engine_pids().get(c) and ec.get("adj") == 800
          and "scope could not be made" in errs, (systemd_runs()[n:], ec, errs[-300:]))
    # the bar's sync: the tab on show at 800, the others at 900 (they go first); then another on show: back to 800
    SWAY["tree"] = tree([b], [a, c])
    run_tabs("sync")
    ea = next(e for e in engines() if e["tab"] == a)
    check("sync: the tabs not on show at 900 with their children, the one on show at 800",
          adj(ea["pid"]) == 900 and adj(ea["kid"]) == 900 and adj(eb["pid"]) == 800 and adj(eb["kid"]) == 800
          and adj(ec["pid"]) == 900, [adj(x) for x in (ea["pid"], ea["kid"], eb["pid"], ec["pid"])])
    SWAY["tree"] = tree([a], [b, c])
    run_tabs("sync")
    check("another tab on show: it comes back to 800, the one before goes to 900",
          adj(ea["pid"]) == 800 and adj(ea["kid"]) == 800 and adj(eb["pid"]) == 900 and adj(eb["kid"]) == 900,
          [adj(x) for x in (ea["pid"], ea["kid"], eb["pid"], eb["kid"])])
    # a tab not on show that cog says to keep awake (the sleeping tabs' "keep" words) stays at 800 with its children;
    # without the word it goes back to 900
    barf = os.path.join(RUN, "falken", "browser-bar", b)
    with open(barf, "w") as fh:
        fh.write(f"falken-browser-bar 1\npid {eb['pid']}\nview page\nkeep typed\naddress https://b.example/\n")
    run_tabs("sync")
    kept = (adj(eb["pid"]), adj(eb["kid"]))
    with open(barf, "w") as fh:
        fh.write(f"falken-browser-bar 1\npid {eb['pid']}\nview page\naddress https://b.example/\n")
    run_tabs("sync")
    check("a tab not on show with a keep word (typed) stays at 800; without it, 900",
          kept == (800, 800) and adj(eb["pid"]) == 900 and adj(eb["kid"]) == 900,
          (kept, adj(eb["pid"]), adj(eb["kid"])))
    # the kernel's OOM killer ends tab c's whole scope (SIGKILL: cog never takes its file away): the tab stays, not
    # loaded, one notice in fixed words with the site, a line in the bar's log
    NOTICES.clear()
    for p in B.engine_processes(ec["pid"])[::-1]:
        os.kill(p, signal.SIGKILL)
    os.waitpid(ec["pid"], 0)
    fake_memory(5)
    SWAY["tree"] = tree([a], [b])
    code, _out, err = run_tabs("sync")
    slots = json.load(open(os.path.join(HOME, ".local", "share", "falken", "browser", "strip.json")))["slots"]
    check("a tab ended for memory stays in the bar, not loaded, with its address",
          any(s["address"] == "https://c.example/" and "tab" not in s for s in slots), slots)
    check("one notice, fixed words and the site",
          NOTICES == [("A page was closed to free memory", "c.example: its tab stays in the bar; select it to load it "
                       "again.")], NOTICES)
    check("a line in the bar's log, fixed words and numbers",
          re.search(rf"tab {c} ended: memory ran short \(kernel OOM kills 2, memory pressure 0%\)", err) is not None, err)
    # a crash with no shortage seen: kept the same, no notice, the log says so; oomd's (pressure still high): notice
    NOTICES.clear()
    eb_pid = eb["pid"]
    for p in B.engine_processes(eb_pid)[::-1]:
        os.kill(p, signal.SIGKILL)
    os.waitpid(eb_pid, 0)
    SWAY["tree"] = tree([a], [])
    code, _out, err = run_tabs("sync")
    check("a plain crash: no notice, the log says no shortage was seen",
          not NOTICES and f"tab {b} ended: no memory shortage seen (a crash)" in err, (NOTICES, err))
    d = B.start_tab("https://d.example/")
    wait_for(lambda: any(e["tab"] == d for e in engines()))
    ed = next(e for e in engines() if e["tab"] == d)
    SWAY["tree"] = tree([a], [d])
    run_tabs("sync")
    for p in B.engine_processes(ed["pid"])[::-1]:
        os.kill(p, signal.SIGKILL)
    os.waitpid(ed["pid"], 0)
    fake_memory(5, avg10=55.0)
    NOTICES.clear()
    run_tabs("sync")
    check("ended while memory pressure is high (oomd's way): the notice", len(NOTICES) == 1
          and NOTICES[0][0] == "A page was closed to free memory", NOTICES)
    end_all()


def real_scope():
    """With the real systemd-run and a user manager (when this machine has them, as a plain user): the scope is made,
    an address with ${HOME} comes through unchanged, scope_of finds the tab's scope and engine_processes reads its
    members, a helper whose parent ended among them."""
    real = shutil.which("systemd-run")
    rt = f"/run/user/{os.getuid()}"
    if not real or not os.path.exists(os.path.join(rt, "systemd", "private")) or not os.path.isdir("/sys/fs/cgroup"):
        print("SKIP the real systemd-run (no user manager here)")
        return
    addr = "https://x.example/?a=${HOME}"
    code = ("import os, subprocess, sys, time\n"
            "print(sys.argv[1], flush=True)\n"
            "if os.fork() == 0:\n"   # (a helper whose parent ends: reparented, still in the scope)
            "    subprocess.Popen(['sleep', '20']); os._exit(0)\n"
            "time.sleep(20)\n")
    rfd, wfd = os.pipe()
    env = dict(os.environ, XDG_RUNTIME_DIR=rt)
    env.pop("FALKEN_BROWSER_SYSTEMD_RUN", None)
    saved = os.environ.get("FALKEN_BROWSER_SYSTEMD_RUN")
    os.environ.pop("FALKEN_BROWSER_SYSTEMD_RUN", None)
    try:
        argv = B.scoped([sys.executable, "-I", "-c", code, addr], "t999", wfd)
    finally:
        if saved is not None:
            os.environ["FALKEN_BROWSER_SYSTEMD_RUN"] = saved
    p = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, pass_fds=(wfd,),
                         start_new_session=True)
    os.close(wfd)
    try:
        made = os.read(rfd, 1) == b"1"
        os.close(rfd)
        line = p.stdout.readline().strip()
        time.sleep(1)
        scope = B.scope_of(p.pid)
        members = B.engine_processes(p.pid)
        check("the real systemd-run: scope made, ${HOME} unchanged, the tab's scope found, its members read "
              "(a reparented helper too)", made and line == addr and scope is not None
              and re.search(r"/osyr-web\.slice/osyr-web-t999-[0-9a-f]{6}\.scope$", scope) is not None
              and p.pid in members and len(members) >= 2, (made, line, scope, members, argv))
    finally:
        for q in B.engine_processes(p.pid)[::-1]:
            try:
                os.kill(q, signal.SIGKILL)
            except OSError:
                pass
        p.wait(timeout=10)


def places():
    """Item by item: an ordinary program's place (at_least), a process that is not the person's counted apart."""
    lib = os.path.join(USR, "lib")
    p = subprocess.run([sys.executable, "-I", "-c", f"""
import sys; sys.path[:0] = [{os.path.join(lib, 'osyr')!r}, {os.path.join(lib, 'falken')!r}]
from osyr import memorder as M, shell
from falken import app
r = lambda: int(open('/proc/self/oom_score_adj').read())
start = r()
up = M.at_least(start + 200); a = r()
keep = M.at_least(start + 100); b = r()
M.PROGRAMS = start + 300; shell._child(); c = r()
app.ORDINARY_OOM_ADJ = start + 400; app.ordinary_place(); d = r()
app.ORDINARY_OOM_ADJ = start; app.ordinary_place(); e = r()
print(start, up, a, keep, b, c, d, e)
"""], capture_output=True, text=True, timeout=30)
    w = [x for x in p.stdout.split()]
    ok = len(w) == 8
    s0 = int(w[0]) if ok else 0
    check("at_least raises a program that is lower, never lowers one that is higher (a child may raise itself)",
          ok and w[1] == "True" and int(w[2]) == s0 + 200 and w[3] == "True" and int(w[4]) == s0 + 200, (p.stdout, p.stderr))
    check("the assistant's command lines (shell._child) and a Falken application (App.run) take an ordinary place",
          ok and int(w[5]) == s0 + 300 and int(w[6]) == s0 + 400 and int(w[7]) == s0 + 400, (p.stdout, p.stderr))
    check("App.run calls it for the application's own process only",
          "if stdin is None:" in read(f"board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py")
          and "ordinary_place()" in read(f"board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py"))
    term = read(f"board/osyr/rootfs-overlay/usr/bin/osyr-term")
    check("osyr, osyr-menu and the terminal start ordinary programs (100); the chat's terminal stays with the session",
          "memorder.at_least(memorder.PROGRAMS)" in read(f"board/osyr/rootfs-overlay/usr/bin/osyr")
          and "memorder.at_least(memorder.PROGRAMS)" in read(f"board/osyr/rootfs-overlay/usr/lib/osyr/osyr-menu")
          and "memorder.at_least(memorder.PROGRAMS)" in term and '("osyr-chat", "osyr-console")' in term
          and M.PROGRAMS == 100)
    sway = read("board/osyr/rootfs-overlay/etc/sway/config")
    check("the chat window goes through the terminal with osyr-chat or osyr-console in its words",
          "exec $term -e osyr-chat" in sway and '/usr/lib/osyr/osyr-console' in sway)
    # a process the person cannot move (/proc shows it as another user's, as a non-dumpable one): counted apart
    if os.geteuid() != 0:
        real = B.engine_processes
        B.engine_processes = lambda pid: [1]
        try:
            failed, foreign = B.place_engine(1, adj(1) + 1)
        finally:
            B.engine_processes = real
        check("place_engine counts the processes that are not the person's", (failed, foreign) == (1, 1), (failed, foreign))
    strip = read(f"board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_strip.py")
    check("the bar's log says how many were not moved and how many are not the person's (numbers only)",
          'log(f"memory order: {failed} engine processes not moved ({foreign} not the person\'s to move)")' in strip)


# --- oom.txt ----------------------------------------------------------------------------------------------------

JOURNAL = [
    "2026-12-20T23:14:05+0100 laptop kernel: pipewire invoked oom-killer: gfp_mask=0x140cca, order=0, oom_score_adj=200",
    "2026-12-20T23:14:05+0100 laptop kernel: Out of memory: Killed process 812 (pipewire) total-vm:98000kB, "
    "anon-rss:1200kB, file-rss:800kB, shmem-rss:0kB, UID:1000 pgtables:120kB oom_score_adj:200",
    "2026-12-20T23:14:09+0100 laptop kernel: Out of memory: Killed process 2301 (WPEWebProcess) total-vm:9800000kB, "
    "anon-rss:659000kB, file-rss:12000kB, shmem-rss:4000kB, UID:1000 pgtables:3000kB oom_score_adj:0",
    "2026-12-20T23:20:00+0100 laptop systemd-oomd[301]: Killed /user.slice/user-1000.slice/user@1000.service/osyr.slice/"
    "osyr-web.slice/osyr-web-t7-0a1b2c.scope due to memory pressure for /user.slice/user-1000.slice/user@1000.service/"
    "osyr.slice/osyr-web.slice being 63.21% > 40.00% for > 15s with reclaim activity",
    "2026-12-20T23:21:00+0100 laptop kernel: Out of memory: Killed process 99 (evil$(rm -rf)x) total-vm:1kB, "
    "anon-rss:1kB, file-rss:0kB, shmem-rss:0kB, UID:1000 pgtables:1kB oom_score_adj:900",
]


def report():
    ev = M.parse(JOURNAL)
    check("the journal's three kinds of line", [(e["by"], e["what"]) for e in ev] == [
        ("kernel", "pipewire"), ("kernel", "WPEWebProcess"), ("systemd-oomd", "a browser tab (t7)"),
        ("kernel", "evil??rm?-rf?x")], ev)
    check("sizes and places", ev[1]["mb"] == (659000 + 12000 + 4000) // 1024 and ev[1]["adj"] == 0
          and ev[0]["adj"] == 200 and ev[2]["pressure"] == "63.21" and ev[2]["limit"] == "40.00", ev)

    def fake_run(argv, **kw):
        boot = argv[argv.index("-b") + 1]
        if boot == "-1":
            return subprocess.CompletedProcess(argv, 1, b"", b"no such boot")
        lines = [x for x in JOURNAL if ("systemd-oomd" in x) == ("systemd-oomd" in argv)]
        return subprocess.CompletedProcess(argv, 0, ("\n".join(lines) + "\n").encode(), b"")
    proc = os.path.join(HOME, "proc")
    for pid, name, a in (("1", "systemd", "0"), ("40", "sway", "-100"), ("41", "swaylock", "-200"),
                         ("42", "cog", "800"), ("43", "WPEWebProcess", "900"), ("44", "secret-tool", "0")):
        os.makedirs(os.path.join(proc, pid))
        open(os.path.join(proc, pid, "comm"), "w").write(name + "\n")
        open(os.path.join(proc, pid, "oom_score_adj"), "w").write(a + "\n")
    text = M.diag_text(run=fake_run, proc=proc)
    check("oom.txt: this start's four, the start before unreadable, the places now",
          "this start: 4" in text and "kernel ended WPEWebProcess (659 MB, oom_score_adj 0)" in text
          and "systemd-oomd ended a browser tab (t7) (memory pressure, pressure 63.21% > 40.00%)" in text
          and "the start before: the journal could not be read" in text and "  sway: -100" in text
          and "  swaylock: -200" in text and "  WPEWebProcess: 900" in text, text)
    check("oom.txt: no command line, no unwatched program, no user path",
          "rm -rf" not in text and "$(" not in text and "secret-tool" not in text and "user-1000" not in text
          and "/user.slice" not in text, text)
    check("osyr-diag collects oom.txt", "run oom.txt python3 -I -c" in read("board/osyr/rootfs-overlay/usr/bin/osyr-diag")
          and "memorder.diag_text()" in read("board/osyr/rootfs-overlay/usr/bin/osyr-diag"))


def main():
    units()
    own_place()
    places()
    try:
        browser()
    finally:
        end_all()
    real_scope()
    report()
    print(f"memorder cases: {TOTAL[0] - len(FAILED)}/{TOTAL[0]} pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
