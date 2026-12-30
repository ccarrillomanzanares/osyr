#!/usr/bin/env python3
"""Super+Left and Super+Right (osyr/tabkey.py): a tab of OSYR Browser on its launcher's window, what they did before
everywhere else. Standard library only; pretend sway and wtype."""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))

from osyr import front, other_browser, shellguard, tabkey, trace  # noqa: E402

FAILED, COUNT = [], [0]


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def tree(app_id, pid, floating=False, focus=True):
    win = {"type": "con", "id": 5, "app_id": app_id, "pid": pid, "focused": focus, "nodes": []}
    ws = {"type": "workspace", "nodes": [] if floating else [win], "floating_nodes": [win] if floating else []}
    return {"type": "root", "nodes": [{"type": "output", "nodes": [ws]}]}


def binding_cases(sway):
    """sway's own line, run by sh with the real tabkey.main: a browser whose wtype fails keeps the focus."""
    with tempfile.TemporaryDirectory() as d:
        done = os.path.join(d, "done")
        for name, code in (("wtype", 1), ("swaymsg", 0)):
            with open(os.path.join(d, name), "w") as f:
                f.write(f'#!/bin/sh\necho "{name} $*" >> "{done}"\nexit {code}\n')
            os.chmod(os.path.join(d, name), 0o755)
        shim = os.path.join(d, "shim.py")
        with open(shim, "w") as f:
            f.write(f"""import sys
sys.path.insert(0, {os.path.join(OVERLAY, "usr", "lib", "osyr")!r})
from osyr import front, other_browser, tabkey, trace
front.SWAYMSG = "swaymsg"
front.sway_tree = lambda: {tree("osyr-browser", 100)!r}.copy()
other_browser.running_pid = lambda proc="/proc": 100
trace.record = lambda *a, **k: None
sys.exit(tabkey.main(sys.argv[1:]))
""".replace("true", "True"))
        line = re.search(r"^bindsym --no-repeat \$mod\+Left exec (.*)$", sway, re.M).group(1)
        line = line.replace("/usr/lib/osyr/osyr-tabkey", f"{sys.executable} -B {shim}")
        p = subprocess.run(["sh", "-c", line], env=dict(os.environ, PATH=d + ":" + os.environ["PATH"]),
                           capture_output=True, text=True, timeout=60)
        got = open(done).read().splitlines() if os.path.exists(done) else []
        check("binding-wtype-fails-focus-stays", p.returncode == 0 and got == ["wtype -M ctrl -k Prior -m ctrl"],
              (p.returncode, got, p.stderr))


def main():
    saved = front.sway_tree, other_browser.running_pid, tabkey.run, trace.record
    ran, state = [], {"tree": None, "fails": set()}
    front.sway_tree = lambda: state["tree"]
    other_browser.running_pid = lambda proc="/proc": 100
    tabkey.run = lambda argv: ran.append(argv) is None and argv[0] not in state["fails"]
    trace.record = lambda *a, **k: None
    try:
        def press(way, t, fails=()):
            ran.clear()
            state.update(tree=t, fails=set(fails))
            return tabkey.main([way]), list(ran)
        for way, key in (("left", "Prior"), ("right", "Next")):
            rc, got = press(way, tree("osyr-browser", 100))
            check(f"browser-{way}", rc == 0 and got == [["wtype", "-M", "ctrl", "-k", key, "-m", "ctrl"]], got)
        rc, got = press("left", tree("osyr-browser", 100, floating=True))
        check("browser-floating", got and got[0][0] == "wtype", got)
        before = [front.SWAYMSG, "focus", "left"]
        for name, t in (("another-program", tree("foot", 100)), ("claims-the-app-id", tree("osyr-browser", 7)),
                        ("falken-browser", tree("falken-browser.t1", 100)), ("nothing-focused", tree("osyr-browser", 100, focus=False)),
                        ("no-sway-tree", None)):
            rc, got = press("left", t)
            check(f"elsewhere-{name}", rc == 0 and got == [before], got)
        rc, got = press("right", tree("foot", 100), fails=[front.SWAYMSG])
        check("focus-not-moved", rc == 1 and got == [[front.SWAYMSG, "focus", "right"]], got)
        rc, got = press("left", tree("osyr-browser", 100), fails=["wtype"])
        check("not-typed-no-focus-move", rc == 0 and len(got) == 1, got)
        check("other-words-refused", tabkey.main(["up"]) == 2 and tabkey.main([]) == 2)
    finally:
        front.sway_tree, other_browser.running_pid, tabkey.run, trace.record = saved

    sway = open(os.path.join(OVERLAY, "etc/sway/config")).read()
    for way in ("left", "right"):
        arrow = way.capitalize()
        check(f"sway-{way}", sway.count(f"$mod+{arrow} ") == 1
              and f"bindsym --no-repeat $mod+{arrow} exec /usr/lib/osyr/osyr-tabkey {way} || swaymsg focus {way}\n" in sway)
    check("executable", os.access(os.path.join(OVERLAY, "usr/lib/osyr/osyr-tabkey"), os.X_OK))
    binding_cases(sway)
    for line in ("osyr-tabkey left", "/usr/lib/osyr/osyr-tabkey right", "python3 /usr/lib/osyr/osyr-tabkey left",
                 "python3 -I /usr/lib/osyr/osyr-tabkey left", "env -u OSYR_CHAT_SESSION osyr-tabkey left",
                 "env -i /usr/lib/osyr/osyr-tabkey left", "systemd-run --user /usr/lib/osyr/osyr-tabkey left",
                 "sh -c 'osyr-tabkey left'", "swaymsg exec osyr-tabkey left", "nohup osyr-tabkey left &",
                 "/usr/lib/osyr/osyr-tab* left", "/usr/lib/osyr/osyr-tabke? left", "python3 -m osyr.tabkey left",
                 "python3 /usr/lib/osyr/osyr/tabkey.py",
                 "python3 -c 'import sys; sys.path.insert(0, \"/usr/lib/osyr\"); from osyr import tabkey; tabkey.main([\"left\"])'",
                 "python3 -c 'import osyr.tabkey'"):
        out = shellguard.classify(line, cwd="/home/ana", home="/home/ana")
        check(f"guard {line}", out.get("class") == "block" and out.get("code") == "USER_ONLY"
              and out.get("reason") == shellguard.BROWSERS_REASON, out)
    for line in ("cat notes/tabkey.txt", "echo osyr-tabkeys"):
        out = shellguard.classify(line, cwd="/home/ana", home="/home/ana")
        check(f"guard allows {line}", out.get("class") != "block", out)
    print(f"{COUNT[0] - len(FAILED)}/{COUNT[0]} cases pass")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
