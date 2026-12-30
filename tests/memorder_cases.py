#!/usr/bin/env python3
"""OSYR — the order in which programs are ended when memory runs out (osyr/memorder.py; docs/ARCHITECTURE.md "When
memory runs out"), on the build machine: no sway, no systemd of the image's, no browser.

Usage: tests/memorder_cases.py     prints the cases that fail; exit code 1 if any.
It checks: the unit files and drop-ins carry the table's values (the user manager, the user services' default, the
session's essentials, the login on tty1, the models, the pressure killer's settings, its preset and the defconfig
line); the session, the locker, the chat, the vault, the box and the diagrams editor take their place; the problem
report's oom.txt from a made-up journal (names, sizes and numbers, never a command line).
What only a booted image shows (the values on live processes) is in tests/vm-checks.sh, section [memorder].
"""
import configparser
import json
import os
import re
import subprocess
import sys
import tempfile
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
USR = os.path.join(OVERLAY, "usr")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-memorder-"))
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
    check("and it is given back while the engine starts, before the editor closes the files to itself",
          dia.index("    place_engine()") < dia.index("        abi = confine([d for d in")
          and "str(ENGINE_OOM_ADJ)" in dia.split("def place_engine():")[1].split("\ndef ")[0])
    host = read("board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host")
    check("the browser's place is given back by the extension's host, at the same value",
          f"BROWSER_PLACE = {M.TAB_SHOWN} " in host and "    placed = browser_place(os.getppid())\n" in host)
    check("the order of the table", M.TAB_SHOWN >= M.ENGINE > M.BOX > 600 > 500 > M.USER_SERVICES > 0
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


# --- oom.txt ----------------------------------------------------------------------------------------------------

JOURNAL = [
    "2026-12-20T23:14:05+0100 laptop kernel: pipewire invoked oom-killer: gfp_mask=0x140cca, order=0, oom_score_adj=200",
    "2026-12-20T23:14:05+0100 laptop kernel: Out of memory: Killed process 812 (pipewire) total-vm:98000kB, "
    "anon-rss:1200kB, file-rss:800kB, shmem-rss:0kB, UID:1000 pgtables:120kB oom_score_adj:200",
    "2026-12-20T23:14:09+0100 laptop kernel: Out of memory: Killed process 2301 (osyr-browser) total-vm:9800000kB, "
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
        ("kernel", "pipewire"), ("kernel", "osyr-browser"), ("systemd-oomd", "osyr-web-t7-0a1b2c.scope"),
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
                         ("42", "osyr-browser", "800"), ("43", "osyr-browser-bi", "800"), ("44", "secret-tool", "0")):
        os.makedirs(os.path.join(proc, pid))
        open(os.path.join(proc, pid, "comm"), "w").write(name + "\n")
        open(os.path.join(proc, pid, "oom_score_adj"), "w").write(a + "\n")
    text = M.diag_text(run=fake_run, proc=proc)
    check("oom.txt: this start's four, the start before unreadable, the places now",
          "this start: 4" in text and "kernel ended osyr-browser (659 MB, oom_score_adj 0)" in text
          and "systemd-oomd ended osyr-web-t7-0a1b2c.scope (memory pressure, pressure 63.21% > 40.00%)" in text
          and "the start before: the journal could not be read" in text and "  sway: -100" in text
          and "  swaylock: -200" in text and "  osyr-browser: 800" in text, text)
    check("oom.txt: no command line, no unwatched program, no user path",
          "rm -rf" not in text and "$(" not in text and "secret-tool" not in text and "user-1000" not in text
          and "/user.slice" not in text, text)
    check("osyr-diag collects oom.txt", "run oom.txt python3 -I -c" in read("board/osyr/rootfs-overlay/usr/bin/osyr-diag")
          and "memorder.diag_text()" in read("board/osyr/rootfs-overlay/usr/bin/osyr-diag"))


def main():
    units()
    own_place()
    places()
    report()
    print(f"memorder cases: {TOTAL[0] - len(FAILED)}/{TOTAL[0]} pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
