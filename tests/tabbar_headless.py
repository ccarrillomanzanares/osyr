#!/usr/bin/env python3
"""OSYR — the browser's own tab bar (falken-tabbar, docs/BROWSER-PLAN.md section 14) in a headless sway, on the build
machine.

Usage: tests/tabbar_headless.py [--output DIR]     DIR: Buildroot's output (default: ~/osyr/build/output)

Needs a built image's tree (DIR/target: sway, foot, grim, python3; DIR/host: the image's cross compiler and
wayland-scanner; DIR/build/wlroots-*: the virtual pointer protocol) and bwrap. It:
1. builds falken-tabbar, its model test (test_sway.c) and a virtual pointer (tests/data/vpointer.c) with the image's
   compiler, in a temporary folder (the Buildroot tree is not touched);
2. runs inside bubblewrap with the image's own root, read-only, and tmpfs /home, /run and /tmp (nothing of the build
   machine's session is seen): the model test on made-up trees, compared with the application's own command
   (browser_app.show_command) on the same trees; then a headless sway with this tree's bar, cog windows played by
   foot (application ids falken-browser.t<N>, titles as cog's patch 0002 writes them), and checks: the bar shows with
   one tab and only on workspace 2, a new tab hides the one before, the keys (falken-tabbar --send) and a click
   switch, the address line goes on and off and is remembered, a popup is drawn as such, the tab after one that
   closed comes, a middle click closes, the assistant's tab follows the person's switch, hostile titles do not stop
   the bar, the bar is started again when it dies and the keys work without it.
Exit code 1 on a failure, 77 when the build machine lacks a piece (skipped).
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "package", "falken-tabbar", "src")
APPS = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "falken", "apps", "browser")
bad = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {str(detail)[:700]}"))
    if not ok:
        bad.append(name)


def sh(cmd, **kw):
    p = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if p.returncode:
        raise RuntimeError(f"{cmd[:3]} failed: {p.stdout[-1500:]} {p.stderr[-1500:]}")
    return p


def build(out, work):
    host = os.path.join(out, "host", "bin")
    cc = os.path.join(host, "x86_64-buildroot-linux-gnu-gcc")
    pc = os.path.join(host, "pkg-config")
    scanner = os.path.join(host, "wayland-scanner")
    env = dict(os.environ, PATH=host + os.pathsep + os.environ["PATH"])
    b = os.path.join(work, "build")
    os.makedirs(b)
    # (TB_TEST_HOOKS: $FALKEN_TABS, the tests' falken-tabs, and the trace of the bar's choices; never in the image)
    sh(["make", "-C", SRC, f"O={b}", f"CC={cc}", f"PKG_CONFIG={pc}", f"WAYLAND_SCANNER={scanner}",
        "CFLAGS=-O2 -Werror -DTB_TEST_HOOKS"], env=env)
    flags = sh([pc, "--cflags", "--libs", "json-c"], env=env).stdout.split()
    sh([cc, "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Werror", "-I", SRC, "-o", os.path.join(b, "test_sway"),
        os.path.join(SRC, "test_sway.c"), os.path.join(SRC, "sway.c"), os.path.join(SRC, "text.c"), *flags], env=env)
    xml = (glob.glob(os.path.join(out, "build", "wlroots-*", "protocol", "wlr-virtual-pointer-unstable-v1.xml"))
           or [None])[0]
    if not xml:
        raise FileNotFoundError("wlroots' virtual pointer protocol")
    sh([scanner, "client-header", xml, os.path.join(b, "wlr-virtual-pointer-unstable-v1-client-protocol.h")])
    sh([scanner, "private-code", xml, os.path.join(b, "vp.c")])
    wl = sh([pc, "--cflags", "--libs", "wayland-client"], env=env).stdout.split()
    sh([cc, "-std=gnu11", "-O2", "-I", b, "-o", os.path.join(b, "vpointer"), os.path.join(ROOT, "tests", "data",
                                                                                        "vpointer.c"),
        os.path.join(b, "vp.c"), *wl], env=env)
    # cog's 0002 title code (with the lookalike list it shares with the bar), for the image: GLib is there
    patch = open(os.path.join(ROOT, "package", "falken-browser-ext", "cog", "0002-window-title-and-address.patch")).read()
    code = "\n".join(l[1:] for l in patch.split("\n") if l.startswith("+") and not l.startswith("+++"))
    i = code.index("/*\n * OSYR: the Falken browser's window shows")
    j = code.index("static const char *\nosyr_view_address")
    open(os.path.join(b, "title_code.inc"), "w").write(code[i:j])
    gio = sh([pc, "--cflags", "--libs", "gio-2.0"], env=env).stdout.split()
    sh([cc, "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-I", b, "-o", os.path.join(b, "cog_title"),
        os.path.join(ROOT, "tests", "data", "cog_title_test.c"), *gio], env=env)
    return b


def cog_title(out, work):
    """The window title of cog's 0002 in the image's own GLib: a page's title cannot draw the bar's dot, a bracket
    or a bar with letters that look like them"""
    pages = [("https://a.example/", "bank.com \ua78f Sign in \u02d1 x \u30fb y \u16c1 z \u00b7 w"),
             ("https://evil.example/", "[bank.com] \u2022 Popup"), ("https://a.example/", "\u6771\u4eac \uc548\ub155")]
    want = ["[a.example] bank.com Sign in x y z w", "[evil.example] bank.com Popup", "[a.example] \u6771\u4eac \uc548\ub155"]
    open(os.path.join(work, "titles.txt"), "w").write("".join(f"{u}\t{t}\n" for u, t in pages))
    p = in_image(out, work, ["sh", "-c", "/tmp/w/build/cog_title < /tmp/w/titles.txt"], timeout=60)
    got = p.stdout.split("\n")[:len(want)]
    check("cog's window title (0002, the image's GLib) drops letters drawn like the bar's dot, a bracket or a bar",
          got == want, (got, p.stderr[-300:]))


def in_image(out, work, argv, timeout=600):
    """Runs argv inside the image's root (read-only), with tmpfs /home, /run and /tmp; work at /tmp/w, this tree at
    /tmp/src (read-only)."""
    cmd = ["bwrap", "--ro-bind", os.path.join(out, "target"), "/", "--dev", "/dev", "--proc", "/proc",
           "--tmpfs", "/tmp", "--tmpfs", "/run", "--tmpfs", "/home", "--bind", work, "/tmp/w",
           "--ro-bind", ROOT, "/tmp/src", "--dir", f"/run/user/{os.getuid()}", "--chmod", "0700",
           f"/run/user/{os.getuid()}", "--clearenv", "--setenv", "HOME", "/home/t",
           "--setenv", "XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}", "--setenv", "PATH",
           "/tmp/w/build:/usr/bin:/bin:/usr/sbin:/sbin", "--setenv", "LANG", "C.UTF-8",
           "--die-with-parent", "--unshare-pid", "--new-session", *argv]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


# --- 1. The model: the bar's command and the application's, on the same trees ---------------------------------------

PIDS = {f"t{i}": 5000 + i for i in range(1, 200)}   # (each tab's engine; a window with another pid is not the tab)


def win(tab, wid, title=None, floating=False, focused=False, app=None, pid=None):
    return {"id": wid, "type": "floating_con" if floating else "con", "app_id": app or f"falken-browser.{tab}",
            "name": title if title is not None else f"[a.example] {tab}", "nodes": [], "floating_nodes": [],
            "focus": [], "focused": focused, "scratchpad_state": "fresh" if floating else "none",
            "pid": pid or PIDS.get(tab, 4242)}


def tree_of(ws2_nodes, ws2_floating, hidden, ws2_focus, ws1_focused=True):
    ws1 = {"id": 11, "type": "workspace", "name": "1", "rect": {"width": 1280, "height": 752},
           "nodes": [{"id": 50, "type": "con", "app_id": "foot", "focused": ws1_focused, "nodes": [], "focus": []}],
           "floating_nodes": [], "focus": [50]}
    ws2 = {"id": 12, "type": "workspace", "name": "2", "rect": {"width": 1280, "height": 730}, "nodes": ws2_nodes,
           "floating_nodes": ws2_floating, "focus": ws2_focus}
    scratch = {"id": 3, "type": "workspace", "name": "__i3_scratch", "nodes": [], "floating_nodes": hidden,
               "focus": [h["id"] for h in hidden]}
    return {"id": 1, "type": "root", "name": "root", "focus": [2, 4],
            "nodes": [{"id": 2, "type": "output", "name": "HEADLESS-1", "nodes": [ws1, ws2], "focus": [11, 12]},
                      {"id": 4, "type": "output", "name": "__i3", "nodes": [scratch], "focus": [3]}]}


def workspaces(ws2_focused):
    return [{"name": "1", "focused": not ws2_focused, "visible": not ws2_focused, "output": "HEADLESS-1"},
            {"name": "2", "focused": ws2_focused, "visible": ws2_focused, "output": "HEADLESS-1"}]


def model(out, work):
    sys.path[:0] = [os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "falken"), APPS]
    import importlib.util
    spec = importlib.util.spec_from_file_location("browser_app_tb", os.path.join(APPS, "browser_app.py"))
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    split = {"id": 20, "type": "con", "layout": "splitv", "nodes": [win("t2", 102, focused=False)], "focus": [102],
             "floating_nodes": []}
    deep = win("t9", 109)
    for k in range(150):   # (a tree nested deep: read, never a crash)
        deep = {"id": 1000 + k, "type": "con", "nodes": [deep], "floating_nodes": [], "focus": [deep["id"]]}
    cases = {
        "new-tab-beside": (tree_of([win("t1", 101), split], [], [win("t3", 103, floating=True)], [20, 101], True),
                           False),
        "on-ws2": (tree_of([win("t2", 102, focused=True)], [], [win("t1", 101, floating=True),
                                                               win("t3", 103, floating=True)], [102], False), True),
        "from-scratchpad-floating": (tree_of([win("t2", 102)], [win("t1", 101, floating=True, focused=True)],
                                             [], [101, 102], False), True),
        "stranger": (tree_of([win("t2", 102), win("t1", 301, pid=777, focused=True, title="[bank.com] Sign in")], [],
                             [win("t1", 101, floating=True)], [301, 102], False), True),
        "many": (tree_of([win(f"t{i}", 100 + i) for i in range(1, 131)], [], [], [101]), True),
        "hostile": (tree_of([win("t1", 101, title="‮[bank.com] \x07\x1b[2J" + "x" * 5000),
                             win("t01", 201, app="falken-browser.t01"), win("x", 202, app="falken-browser.t1;kill"),
                             win("y", 203, app="falken-browser.t1234567890"), deep], [], [], [101]), True),
    }
    expect_tabs = {"new-tab-beside": "tabs t1:shown t2:shown t3:hidden:floating:scratch",
                   "on-ws2": "tabs t1:hidden:floating:scratch t2:shown t3:hidden:floating:scratch",
                   "from-scratchpad-floating": "tabs t1:shown:floating:scratch t2:shown",
                   "hostile": "tabs t1:shown t9:shown",
                   "stranger": "tabs t1:hidden:floating:scratch t2:shown",
                   "many": "tabs " + " ".join(f"t{i}:shown" for i in range(1, 129))}
    expect_more = {"stranger": "strangers 1 more 0", "many": "strangers 0 more 2", "hostile": "strangers 0 more 0"}
    accept = ",".join(f"{t[1:]}={p}" for t, p in PIDS.items())
    for name, (tree, ws2_focused) in cases.items():
        d = os.path.join(work, name)
        os.makedirs(d)
        json.dump(tree, open(os.path.join(d, "tree.json"), "w"))
        json.dump(workspaces(ws2_focused), open(os.path.join(d, "ws.json"), "w"))
        p = in_image(out, work, ["/tmp/w/build/test_sway", f"/tmp/w/{name}/tree.json", f"/tmp/w/{name}/ws.json",
                                 accept], timeout=60)
        lines = p.stdout.splitlines()
        check(f"model [{name}]: the tabs of workspace 2 and the scratchpad, by their numbers; nothing else is a tab "
              f"(a window with a tab's id and another pid is not)", p.returncode == 0 and lines[:1] == [expect_tabs[name]]
              and (name not in expect_more or lines[1:2] == [expect_more[name]]),
              (p.returncode, lines[:3], p.stderr[-300:]))
        if name == "many":
            continue
        for line in lines:
            if not line.startswith("show "):
                continue
            head, c_cmd = line.split(": ", 1)
            _, tab, focus = head.split()
            if focus == "0" and ws2_focused:
                continue   # (the bar does not take the focus there; the application does: not the same on purpose)
            py = app.show_command(tree, workspaces(ws2_focused), tab, focus == "1", pids=PIDS)
            check(f"model [{name}]: the bar and the application give the same command for {tab} "
                  f"({'with' if focus == '1' else 'without'} the focus)", c_cmd == (py or ""), (c_cmd, py))
    hostile = open(os.path.join(work, "hostile", "tree.json")).read()
    check("(the hostile tree is big and deep)", len(hostile) > 5000 and hostile.count('"nodes"') > 150)


# --- 2. The headless session ---------------------------------------------------------------------------------------

SCENARIO = r'''
import json, os, signal, subprocess, sys, time
R = {}
UID = os.getuid()
RUN = f"/run/user/{UID}"
os.makedirs("/home/t", exist_ok=True)
# The engine: foot, started by a stand-in named foot (/tmp/w/fakebin/foot) when the application starts a tab: it
# writes cog's file for the bar (patch 0005) with its own pid, then becomes foot. falken-tabs: this tree's.
env = dict(os.environ, WLR_BACKENDS="headless", WLR_RENDERER="pixman", WLR_LIBINPUT_NO_DEVICES="1",
           WLR_HEADLESS_OUTPUTS="1", FALKEN_STATE="/home/t/state", FALKEN_BROWSER_COG="/tmp/w/fakebin/foot",
           FALKEN_TABS="/tmp/w/falken-tabs", FALKEN_TABBAR_TRACE="1", OSYR_WEB_PROMPT="/tmp/w/fakeprompt",
           FALKEN_TABBAR_MEMINFO="/tmp/w/meminfo", FALKEN_TABBAR_PSI="/tmp/w/psi")
# (the bar's memory figures: made up here, plenty until the sleeping tabs' part)
def figures(avail_mb, swap_free_mb, psi):
    open("/tmp/w/meminfo.tmp", "w").write(f"MemTotal: {7000 * 1024} kB\nMemAvailable: {avail_mb * 1024} kB\n"
                                          f"SwapTotal: {3450 * 1024} kB\nSwapFree: {swap_free_mb * 1024} kB\n")
    os.rename("/tmp/w/meminfo.tmp", "/tmp/w/meminfo")
    open("/tmp/w/psi.tmp", "w").write(f"some avg10={psi:.2f} avg60=0.00 avg300=0.00 total=0\n")
    os.rename("/tmp/w/psi.tmp", "/tmp/w/psi")
figures(5000, 3400, 0.0)
open("/tmp/sway.conf", "w").write("""font pango:Inter 10
default_border pixel 2
output HEADLESS-1 resolution 1280x800
bar {
    position top
    height 26
    status_command while :; do echo status; sleep 600; done
}
""")
sway = subprocess.Popen(["sway", "-c", "/tmp/sway.conf"], env=env, stdout=open("/tmp/w/sway.log", "w"),
                        stderr=subprocess.STDOUT)
def until(pred, secs=10):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        try:
            v = pred()
            if v:
                return v
        except Exception:
            pass
        time.sleep(0.1)
    return None
sock = until(lambda: [f for f in os.listdir(RUN) if f.startswith("sway-ipc.")] and
             [f for f in os.listdir(RUN) if f.startswith("wayland-") and not f.endswith(".lock")])
if not sock:
    print(json.dumps({"error": "sway did not start"}))
    sys.exit(0)
env["SWAYSOCK"] = RUN + "/" + [f for f in os.listdir(RUN) if f.startswith("sway-ipc.")][0]
env["WAYLAND_DISPLAY"] = [f for f in os.listdir(RUN) if f.startswith("wayland-") and not f.endswith(".lock")][0]
os.environ.update(env)
def sw(*a):
    return subprocess.run(["swaymsg", *a], capture_output=True, text=True, timeout=10).stdout
def tree():
    return json.loads(sw("-t", "get_tree", "-r"))
def wins():
    out = {}
    def walk(n, ws):
        if n.get("type") == "workspace":
            ws = n["name"]
        a = n.get("app_id") or ""
        tab = a.split(".", 1)[1] if a.startswith("falken-browser.") else None
        if tab and tab[1:].isdigit() and ((int(tab[1:]) in FOOTS and FOOTS[int(tab[1:])].pid == n.get("pid"))
                                          or app_pids().get(tab) == n.get("pid")):
            out[tab] = {"ws": ws, "focused": n.get("focused"), "con": n["id"], "pid": n.get("pid")}
        elif tab:
            out.setdefault("strangers", []).append({"ws": ws, "focused": n.get("focused"), "con": n["id"]})
        for c in n.get("nodes", []) + n.get("floating_nodes", []):
            walk(c, ws)
    walk(tree(), None)
    return out
def ws_y(name):
    def walk(n):
        if n.get("type") == "workspace" and n.get("name") == name:
            return n["rect"]["y"]
        for c in n.get("nodes", []):
            r = walk(c)
            if r is not None:
                return r
    return walk(tree())
def shown():
    return sorted(t for t, w in wins().items() if t != "strangers" and w["ws"] == "2")
def hidden():
    return sorted(t for t, w in wins().items() if t != "strangers" and w["ws"] == "__i3_scratch")
FOOTS = {}
BAR_DIR = RUN + "/falken/browser-bar"
def app_pids():
    """The application's tabs (tabs.json): the ones falken-tabs started"""
    try:
        return {t["id"]: t["pid"] for t in json.load(open(RUN + "/falken/browser/tabs.json"))["tabs"]}
    except (OSError, ValueError, KeyError):
        return {}
def bar_note(n, view="page", address="", pid=None):
    """What cog's patch 0005 writes for tab t<n>: its pid, the view on show, the committed address"""
    os.makedirs(BAR_DIR, mode=0o700, exist_ok=True)
    os.chmod(RUN + "/falken", 0o700)
    tmp = f"{BAR_DIR}/t{n}.tmp"
    open(tmp, "w").write(f"falken-browser-bar 1\npid {pid or FOOTS[n].pid}\nview {view}\naddress {address}\n")
    os.chmod(tmp, 0o600)
    os.rename(tmp, f"{BAR_DIR}/t{n}")
def window(n, title, script="sleep 600"):
    """A tab as the application opens one: its engine (foot here) starts, writes its file, and the application moves
    its window (found by pid) to workspace 2 and shows it, with the person"""
    FOOTS[n] = subprocess.Popen(["foot", "-a", f"falken-browser.t{n}", "-T", title, "sh", "-c", script], env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    bar_note(n)
    w = until(lambda: wins().get(f"t{n}"), 15)
    if w:
        sw(f"[con_id={w['con']}] move container to workspace number 2; workspace number 2; [con_id={w['con']}] focus")
    return w
def send(word):
    return subprocess.run(["falken-tabbar", "--send", word], env=env, capture_output=True, text=True, timeout=10)
def bar_pid():
    for p in os.listdir("/proc"):
        try:
            if open(f"/proc/{p}/cmdline", "rb").read().split(b"\0")[:2] == [b"falken-tabbar", b"--bar"]:
                return int(p)
        except OSError:
            pass
def click(x, y, button):
    sw("seat", "seat0", "cursor", "set", str(x), str(y))
    sw("seat", "seat0", "cursor", "press", button)
    sw("seat", "seat0", "cursor", "release", button)
def shot(name):
    subprocess.run(["grim", "-g", "0,26 1280x44", f"/tmp/w/{name}.png"], env=env, timeout=20)
    return open(f"/tmp/w/{name}.png", "rb").read()

vp = subprocess.Popen(["vpointer"], env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
R["pointer"] = vp.stdout.readline().strip() == "ready"
look = ["-f", "Inter 9", "-N", "151922", "-n", "e4e8ef", "-S", "5b8def", "-s", "0c0f14"]
sup = subprocess.Popen(["falken-tabbar", *look], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
R["bar_started"] = bool(until(bar_pid, 10))
R["ws2_y_before"] = None
window(1, "[a.example] Page A")
R["one_tab_shown"] = until(lambda: shown() == ["t1"], 5) is not None
R["one_tab_ws2_y"] = until(lambda: ws_y("2") if ws_y("2") and ws_y("2") > 26 else None, 5)
window(2, "[b.example (not secure)] Page B")
R["new_tab_hides_before"] = until(lambda: shown() == ["t2"] and hidden() == ["t1"], 5) is not None
moves = []
for word, want in (("left", "t1"), ("right", "t2"), ("1", "t1"), ("9", "t2"), ("next", "t1"), ("prev", "t2")):
    p = send(word)
    ok = until(lambda: shown() == [want] and wins()[want]["focused"], 5) is not None
    moves.append((word, want, ok, p.returncode))
R["keys"] = moves
R["send_refuses"] = [send(w).returncode for w in ("Left", "show t1", "0", "--bar")]
# a click on tab 1 (two tabs: 220 px each; the lowest pixels of the bar, its row 1 while the address line is off)
click(110, ws_y("2") - 4, "button1")
R["click_switches"] = until(lambda: shown() == ["t1"] and wins()["t1"]["focused"], 5) is not None
# the assistant's tab follows the person's switch (browser_app, with foot as the engine)
os.makedirs(RUN + "/falken/browser", mode=0o700, exist_ok=True)
json.dump({"next": 3, "current": "t2", "tabs": [{"id": "t1", "pid": FOOTS[1].pid}, {"id": "t2", "pid": FOOTS[2].pid}]},
          open(RUN + "/falken/browser/tabs.json", "w"))
os.chmod(RUN + "/falken/browser/tabs.json", 0o600)
def current_tab():
    return subprocess.run(["python3", "-I", "-c", "import sys; sys.path[:0] = ['/tmp/src/board/osyr/rootfs-overlay/usr/lib/falken', "
                           "'/tmp/src/board/osyr/rootfs-overlay/usr/lib/falken/apps/browser']\nimport browser_app as a\n"
                           "print(a.current_tab())"], env=dict(env, FALKEN_BROWSER_COG="foot"), capture_output=True,
                          text=True, timeout=30).stdout.strip()
R["assistant_after_click"] = current_tab()
send("right")
until(lambda: shown() == ["t2"], 5)
R["assistant_after_key"] = current_tab()
# another program opens a window with tab t1's application id (and a site in its title): not a tab
fake = subprocess.Popen(["foot", "-a", "falken-browser.t1", "-T", "[bank.com] Sign in", "sh", "-c", "sleep 600"],
                        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
until(lambda: wins().get("strangers"), 15)
time.sleep(1.5)
st = wins().get("strangers") or [{}]
R["stranger"] = (st[0].get("ws"), st[0].get("focused"), shown(), hidden(), current_tab())
fake.kill()
until(lambda: not wins().get("strangers"), 5)
# a file left by an engine that ended (a crash): taken away
gone = subprocess.Popen(["true"])
gone.wait()
bar_note(77, pid=gone.pid)
R["stale_file_pruned"] = until(lambda: not os.path.exists(BAR_DIR + "/t77"), 12) is not None
# the address line: on (one row more), remembered, off again
y0 = ws_y("2")
send("address")
R["address_on"] = (y0, until(lambda: ws_y("2") if ws_y("2") != y0 else None, 5),
                   open("/home/t/.config/falken/browser-bar.conf").read())
send("address")
R["address_off"] = until(lambda: ws_y("2") == y0, 5) is not None and \
    open("/home/t/.config/falken/browser-bar.conf").read() == "address off\n"
# a popup is drawn as such: cog's file says so (patch 0005); the bar draws again when it changes
def note(view, address):
    bar_note(2, view, address)
note("page", "http://b.example/x")
send("address")
time.sleep(0.8)
shot_address = shot("bar-address")
send("address")
time.sleep(0.8)
page = shot("bar-page")
note("popup", "http://b.example/x")
time.sleep(0.6)
popup = shot("bar-popup")
note("page", "http://b.example/x")
time.sleep(0.6)
page2 = shot("bar-page2")
R["popup_drawn"] = (page != popup, page == page2)
# other workspaces have no bar
sw("workspace", "number", "1")
until(lambda: ws_y("1") == 26, 5)
R["ws1_y"] = ws_y("1")
sw("workspace", "number", "2")
# hostile titles: the bar goes on
before = bar_pid()
window(3, "‮[bank.com]\x07 \x1b[2J" + "W" * 3000)
time.sleep(1)
R["hostile_title_bar_alive"] = bar_pid() == before and before is not None
# a page that changes its title in a loop (3 s): the bar reads sway at most 10 times a second, logs nothing per change
def cpu(pid):
    f = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
    return int(f[11]) + int(f[12])
def log_lines():   # (the trace of the bar's own choices, FALKEN_TABBAR_TRACE, apart)
    return sum(1 for l in open("/home/t/state/browser-bar.err") if "last seen on show" not in l)
log_before = log_lines()
storm = 'end=$(($(date +%s)+4)); i=0; while [ $(date +%s) -lt $end ]; do printf "\\033]2;[e.example] %d\\007" $i; i=$((i+1)); done; sleep 600'
window(5, "[e.example] storm", storm)
c0 = cpu(before)
time.sleep(3)
c1 = cpu(before)
R["storm"] = (bar_pid() == before, c1 - c0, log_lines() - log_before)
FOOTS[5].kill()
until(lambda: "t5" not in wins(), 5)
# the tab on show closes: the one after it comes (t2 on show, t3 after it)
evlog = subprocess.Popen(["swaymsg", "-t", "subscribe", "-m", '["window", "workspace"]'], env=env,
                         stdout=open("/tmp/w/events.jsonl", "w"), stderr=subprocess.DEVNULL)
time.sleep(0.3)
send("2")
until(lambda: shown() == ["t2"], 5)
# (the bar reads sway's tree at most every 100 ms, a busy machine later: a tab shown and closed before the bar saw it
# on show is followed by the tab the bar last saw. A person does not close a tab in the same tenth of a second.)
time.sleep(0.5)
os.unlink(BAR_DIR + "/t2")   # (cog takes its file away at exit; foot does not)
sw(f"[con_id={wins()['t2']['con']}] kill")
R["close_shows_next"] = until(lambda: "t2" not in wins() and shown() == ["t3"], 8) is not None
time.sleep(0.5)
evlog.kill()
def ev_lines():
    out = []
    for line in open("/tmp/w/events.jsonl"):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        c = e.get("container") or e.get("current") or {}
        out.append(f'{e.get("change")} {c.get("app_id") or c.get("name")}')
    return out
R["close_detail"] = (shown(), hidden(), open("/home/t/state/browser-bar.err").read()[-1500:], ev_lines()[-30:])
# a middle click closes a tab (tab 1 of two: t1)
click(110, ws_y("2") - 4, "button2")
R["middle_click_closes"] = until(lambda: "t1" not in wins() and shown() == ["t3"], 8) is not None
# --- the strip (phase 2): pinned tabs and tabs not loaded --------------------------------------------------------
STRIP = "/home/t/.local/share/falken/browser/strip.json"
def strip():
    try:
        return json.load(open(STRIP))["slots"]
    except (OSError, ValueError, KeyError):
        return None
def loaded():
    try:
        return open("/tmp/w/loaded.txt").read().split()
    except OSError:
        return []
# t3 is the application's; a strip of the session before: a pinned tab, a tab that was open, and a hostile slot.
# Written under the application's lock of the tabs, as a session's end would leave them: a sync of the bar's running
# meanwhile would otherwise write its own strip over this one
import fcntl
lock_fd = os.open(RUN + "/falken/browser/tabs.lock", os.O_RDWR | os.O_CREAT, 0o600)
fcntl.flock(lock_fd, fcntl.LOCK_EX)
json.dump({"next": 10, "current": "t3", "tabs": [{"id": "t3", "pid": FOOTS[3].pid}]},
          open(RUN + "/falken/browser/tabs.json", "w"))
os.makedirs(os.path.dirname(STRIP), mode=0o700, exist_ok=True)
json.dump({"strip": 1, "session": "before", "slots": [
    {"pin": True, "address": "https://pinned.example/home", "site": "pinned.example", "title": "Home", "tab": "t1"},
    {"pin": False, "address": "javascript:alert(1)", "title": "evil"},
    {"pin": False, "address": "https://restored.example/page?id=7", "title": "Restored page", "tab": "t2"}]},
    open(STRIP, "w"))
os.unlink(RUN + "/falken/browser/strip.session") if os.path.exists(RUN + "/falken/browser/strip.session") else None
os.close(lock_fd)
bar_note(3, "page", "https://c.example/")   # (an address changes: the bar has falken-tabs note it, which restores)
R["restored"] = until(lambda: [(s["pin"], s["address"], s.get("tab")) for s in strip()] == [
    (True, "https://pinned.example/home", None), (False, "https://restored.example/page?id=7", None),
    (False, "https://c.example/", "t3")], 8) is not None and loaded() == [] and shown() == ["t3"]
time.sleep(0.5)
shot("bar-strip")
# the pinned tab's own icon (browser_icon.py's 4096 bytes, green): drawn in place of its letter tile, as it is
def tile_pixel(name):
    from PIL import Image
    im = Image.open(f"/tmp/w/{name}.png").convert("RGB")
    return im.getpixel((14, (ws_y("2") - 26) // 2))
import hashlib, hmac
R["tile_before"] = tile_pixel("bar-strip")
icons = "/home/t/.local/share/falken/browser/pinned-icons"
os.makedirs(icons, mode=0o700, exist_ok=True)
SECRET = "ab" * 32   # (the pinned store's secret: the icons are named by an HMAC of the site with it)
fd = os.open(icons + "/.secret", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
os.write(fd, (SECRET + "\n").encode())
os.close(fd)
def pkey(origin):
    return hmac.new(SECRET.encode(), origin.encode(), hashlib.sha256).hexdigest()[:16]
def green_icon(name):
    open(icons + "/x.tmp", "wb").write(bytes((0, 255, 0, 255)) * 1024)
    os.chmod(icons + "/x.tmp", 0o600)
    os.rename(icons + "/x.tmp", icons + "/" + name)
key = pkey("https://pinned.example")
green_icon(key)
bar_note(3, "page", "https://c.example/x")   # (an address changes: a sync writes the bar's copy again, with the names)
until(lambda: f" p{key} " in open(BAR_DIR + "/strip").read(), 8)
bar_note(3, "page", "https://c.example/")
until(lambda: [s["address"] for s in strip()][-1:] == ["https://c.example/"], 8)
R["icon_copy_named"] = f" p{key} " in open(BAR_DIR + "/strip").read()
time.sleep(6.5)   # (the bar looks at the icons again every 5 s)
shot("bar-icon")
R["tile_after"] = tile_pixel("bar-icon")
# a file of another size: the letter tile again
open(icons + "/x.tmp", "wb").write(bytes((0, 255, 0, 255)) * 1024 + b"x")
os.rename(icons + "/x.tmp", icons + "/" + key)
time.sleep(6.5)
shot("bar-icon-bad")
R["tile_bad"] = tile_pixel("bar-icon-bad")
os.unlink(icons + "/" + key)
# a click on the tab not loaded (pinned: its tile alone, 28 px; then 220 px each): loaded, on show
click(28 + 110, ws_y("2") - 4, "button1")
R["click_loads"] = until(lambda: loaded() == ["https://restored.example/page?id=7"] and
                         [t for t in shown() if t.startswith("t1") and len(t) == 3] == ["t10"], 30) is not None
# (bound when start_tab returns: after the engine's page came to the link, or 5 s; here no page ever comes)
R["click_loads_slot"] = until(lambda: strip()[1].get("tab") == "t10", 20) is not None
R["click_detail"] = (loaded(), shown(), hidden(), [(s["pin"], s.get("tab")) for s in strip()],
                     open("/home/t/state/browser-bar.err").read()[-400:])
# a key to the pinned one: Alt+1 (cog's) or falken-tabbar --send 1
send("1")
R["key_loads_pinned"] = until(lambda: loaded()[-1:] == ["https://pinned.example/home"] and shown() == ["t11"]
                              and strip()[0].get("tab") == "t11", 30) is not None
R["key_detail"] = (loaded(), shown(), hidden(), [(s["pin"], s.get("tab")) for s in strip()],
                   open("/home/t/state/browser-bar.err").read()[-400:])
# Super+Shift+P on t3: pinned with the address it committed, after the first pinned
send("3")
until(lambda: shown() == ["t3"], 5)
send("pin")
R["key_pins"] = until(lambda: [(s["pin"], s.get("tab")) for s in strip()][:2] == [(True, "t11"), (True, "t3")], 8) \
    is not None and strip()[1]["address"] == "https://c.example/" and strip()[1]["site"] == "c.example"
time.sleep(0.5)
shot("bar-pinned")
# a right click on t3 (pinned, on show: drawn whole after t11's tile) unpins it
click(28 + 110, ws_y("2") - 4, "button3")
R["right_click_unpins"] = until(lambda: [(s["pin"], s.get("tab")) for s in strip()][:2] == [(True, "t11"),
                                                                                         (False, "t3")], 8) is not None
# the pinned tab closes: not loaded again (its tile, dimmed); the restored one closes: forgotten
for t in ("t11", "t10"):
    w = wins().get(t)
    if w:
        os.unlink(f"{BAR_DIR}/{t}") if os.path.exists(f"{BAR_DIR}/{t}") else None   # (cog takes it away at exit)
        sw(f"[con_id={w['con']}] kill")
R["closed"] = until(lambda: [(s["pin"], s["address"], s.get("tab")) for s in strip()] == [
    (True, "https://pinned.example/home", None), (False, "https://c.example/", "t3")], 10) is not None
# a start that fails: the tab stays not loaded, the log says so
open("/tmp/w/fail", "w").close()
until(lambda: shown() == ["t3"], 5)
n_log = open("/home/t/state/browser-bar.err").read().count("NOT_STARTED")
click(14, ws_y("2") - 4, "button1")
R["failed_start"] = until(lambda: open("/home/t/state/browser-bar.err").read().count("NOT_STARTED") > n_log, 30) \
    is not None and "tab" not in strip()[0] and shown() == ["t3"]
os.unlink("/tmp/w/fail")
# hostile files: strip.json set aside; the bar's copy of another shape: the open tabs alone; the bar goes on
pid_before = bar_pid()
open(STRIP, "w").write("{" * 100000)
bar_note(3, "page", "https://c.example/again")
R["hostile_strip"] = until(lambda: any(f.startswith("strip.json.damaged") for f in os.listdir(os.path.dirname(STRIP)))
                           and strip() is not None, 8) is not None
open(BAR_DIR + "/strip.tmp", "w").write("falken-browser-strip 3\nslot 0123456789ab 1 0 - javascript:alert(1) x\n"
                                        + "A" * 9000)
os.rename(BAR_DIR + "/strip.tmp", BAR_DIR + "/strip")
time.sleep(1)
R["hostile_copy"] = bar_pid() == pid_before and shown() == ["t3"]
def running(pid):
    try:
        return open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] not in ("Z", "X")
    except OSError:
        return False
R["assistant_tabs"] = sorted(t for t, pid in app_pids().items() if running(pid))
# the last loaded tab closes (as cog: its file goes): workspace 2 stays in front, empty, and the bar stays on it with
# the pinned tab not loaded (windows start below it); a click on that tab loads it
sw(f"[con_id={wins()['t3']['con']}] focus")
send("pin")   # (the strip was set aside above: t3 pinned again, by the person's key)
until(lambda: (strip() or [{}])[0].get("pin") and strip()[0].get("tab") == "t3", 10)
green_icon(pkey("https://c.example"))
w3 = wins()["t3"]
os.unlink(f"{BAR_DIR}/t3")
sw(f"[con_id={w3['con']}] kill")
R["empty_ws2_bar"] = until(lambda: not shown() and [(s["pin"], s.get("tab")) for s in strip()] == [(True, None)]
                           and (ws_y("2") or 0) > 0, 10) is not None
R["empty_ws2_detail"] = (shown(), strip(), ws_y("2"))
click(14, ws_y("2") - 4, "button1")
R["empty_ws2_click_loads"] = until(lambda: (strip() or [{}])[0].get("tab") and shown() == [strip()[0]["tab"]], 30) \
    is not None
T_ON = (strip() or [{}])[0].get("tab") or "t3"
# the pinned tab loaded again, on show ("[c.example] Loaded"): its pinned icon is drawn; once its page is plain
# http (another origin), the bar draws its letter, never the https site's picture
def greens(name):
    from PIL import Image
    im = Image.open(f"/tmp/w/{name}.png").convert("RGB")
    return sum(1 for p in im.getdata() if p[1] > 230 and p[0] < 30 and p[2] < 30)
time.sleep(6.5)
shot("bar-pinned-icon")
R["pinned_icon_greens"] = greens("bar-pinned-icon")
n_on = int(T_ON[1:])
pid_on = app_pids().get(T_ON)
R["pinned_icon_detail"] = (open(BAR_DIR + "/strip").read()[-400:], sorted(os.listdir(icons)), T_ON)
bar_note(n_on, "page", "http://c.example/again", pid=pid_on)
time.sleep(1.5)
shot("bar-pinned-icon-http")
R["pinned_icon_http_greens"] = greens("bar-pinned-icon-http")
bar_note(n_on, "page", "https://c.example/again", pid=pid_on)
time.sleep(1)
# the new tab button ("+"): drawn by the bar after the tabs, in room no tab takes (t3's title is 3000 letters); a
# left click starts the person's prompt for a new tab (osyr-web-prompt --new-tab), any other button nothing
import re as _re
def button_x():
    at = _re.findall(r"the new tab button at x (-?\d+) of (\d+)", open("/home/t/state/browser-bar.err").read())
    return (int(at[-1][0]), int(at[-1][1])) if at else (None, None)
nx, bw = button_x()
shot("bar-new-tab")
def prompts():
    try:
        return open("/tmp/w/prompt.txt").read().splitlines()
    except OSError:
        return []
R["new_tab_button_at"] = (nx, bw)
if nx is not None and nx >= 0:
    from PIL import Image
    im = Image.open("/tmp/w/bar-new-tab.png").convert("RGB")
    row = (ws_y("2") - 26) // 2
    R["new_tab_button_drawn"] = max(sum(im.getpixel((nx + 14, row + d))) for d in range(-3, 4)) > 450
    R["new_tab_shown_before"] = shown()
    click(nx + 14, ws_y("2") - 4, "button3")
    click(nx + 14, ws_y("2") - 4, "button2")
    time.sleep(1)
    R["new_tab_other_buttons"] = prompts()
    click(nx + 14, ws_y("2") - 4, "button1")
    R["new_tab_click"] = until(lambda: prompts() or None, 5)
    R["new_tab_shown_after"] = shown()
# --- sleeping tabs (BROWSER-PLAN 14.12) ---------------------------------------------------------------------------
# the bar writes when each tab was last on show (falken-tabs reads it)
def shown_file():
    try:
        return open(BAR_DIR + "/shown").read()
    except OSError:
        return ""
R["shown_file"] = shown_file()
R["shown_file_ok"] = shown_file().startswith("falken-browser-shown 1\n") and f"\n{T_ON} " in shown_file()
# a second tab of the application's (the person's address prompt would start it so), then T_ON on show again
subprocess.run(["/usr/bin/python3", "-I", "-c", "import sys; sys.path[:0] = ['/tmp/src/board/osyr/rootfs-overlay/usr/lib/"
                "falken', '/tmp/src/board/osyr/rootfs-overlay/usr/lib/falken/apps/browser']; sys.dont_write_bytecode = "
                "True; import browser_app as B; B.ENGINE_WAIT = 0.5; B.ensure_link = lambda: None; "
                "B.start_tab('https://sleepy.example/')"], env=env, capture_output=True, timeout=60)
T_SL = until(lambda: next((t for t in app_pids() if t != T_ON and t in wins()), None), 20)
until(lambda: T_SL and shown() == [T_SL] and strip() and any(s.get("tab") == T_SL for s in strip()), 15)
time.sleep(1)
send("1")
R["sleepy_hidden"] = until(lambda: shown() == [T_ON] and T_SL in hidden(), 8) is not None
time.sleep(1.5)
# memory short: the bar asks falken-tabs, which keeps both awake (one on show, one started a moment ago), says why
figures(300, 100, 25.0)
R["auto_none"] = until(lambda: "sleep: none may sleep (" in open("/home/t/state/browser-bar.err").read(), 15)
R["auto_none_line"] = [l for l in open("/home/t/state/browser-bar.err").read().splitlines() if "sleep:" in l][-1:]
figures(5000, 3400, 0.0)
# a right button held on T_SL (after the pinned tab on show, drawn whole: 220 px each): it sleeps; its slot stays
sw("seat", "seat0", "cursor", "set", str(220 + 110), str(ws_y("2") - 4))
sw("seat", "seat0", "cursor", "press", "button3")
time.sleep(0.9)
sw("seat", "seat0", "cursor", "release", "button3")
R["long_press_sleeps"] = until(lambda: T_SL not in app_pids() and T_SL not in wins()
                               and any(s.get("asleep") and s["address"] == "https://sleepy.example/"
                                       for s in strip()), 10) is not None
R["long_press_copy"] = until(lambda: any(l.split()[2] == "2" and l.split()[3] == "0"
                                         for l in open(BAR_DIR + "/strip").read().splitlines()[1:]), 5) is not None
R["long_press_detail"] = (app_pids(), [(s.get("tab"), s.get("asleep")) for s in strip()],
                          open("/home/t/state/browser-bar.err").read()[-500:])
time.sleep(0.5)
shot("bar-asleep")
R["still_on_show"] = shown() == [T_ON]
# a click on the asleep tab loads it again, at its address
n_loaded = len(loaded())
click(220 + 110, ws_y("2") - 4, "button1")
R["asleep_click_loads"] = R["long_press_sleeps"] and until(
    lambda: len(loaded()) > n_loaded and loaded()[-1] == "https://sleepy.example/" and
    any(s["address"] == "https://sleepy.example/" and s.get("tab") and not s.get("asleep") for s in strip()), 30) \
    is not None
# (that tab closes again, as cog: the rest goes on with T_ON alone)
T_AG = next((s.get("tab") for s in strip() if s["address"] == "https://sleepy.example/" and s.get("tab")), None)
w = until(lambda: wins().get(T_AG), 10) if T_AG else None
if w:
    os.unlink(f"{BAR_DIR}/{T_AG}") if os.path.exists(f"{BAR_DIR}/{T_AG}") else None
    sw(f"[con_id={w['con']}] kill")
until(lambda: shown() == [T_ON] and T_AG not in app_pids(), 10)
# the bar dies: started again
old = bar_pid()
os.kill(old, signal.SIGKILL)
R["bar_restarted"] = until(lambda: bar_pid() not in (None, old), 10) is not None
# without the bar at all the keys still change tab
sup.terminate()
os.kill(bar_pid(), signal.SIGTERM)
until(lambda: bar_pid() is None, 5)
window(4, "[d.example] Page D")
time.sleep(0.5)
R["without_bar_both_shown"] = shown()
p = send("left")
R["without_bar_keys"] = until(lambda: shown() == [T_ON] and "t4" in hidden(), 5) is not None
# A new session (a reboot): no engine, the runtime folders empty, workspace 2 empty; the bar started fresh restores
# the tabs not loaded, and a click on the pinned one loads it (20 Dec 2026, the vm: a click did nothing, a key did)
import shutil
for pid in app_pids().values():
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
FOOTS[4].kill()
until(lambda: not shown() and not hidden(), 10)
shutil.rmtree(RUN + "/falken/browser", ignore_errors=True)
shutil.rmtree(BAR_DIR, ignore_errors=True)
sw("workspace number 2")
sup = subprocess.Popen(["falken-tabbar", *look], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
R["fresh_restored"] = until(lambda: bar_pid() and strip() and strip()[0].get("pin") and not any(
    s.get("tab") for s in strip()) and (ws_y("2") or 0) > 26, 15) is not None
time.sleep(1)
shot("bar-fresh")
click(14, ws_y("2") - 4, "button1")
R["fresh_click_loads"] = until(lambda: (strip() or [{}])[0].get("tab") and shown() == [strip()[0]["tab"]], 30) \
    is not None
R["fresh_detail"] = (shown(), [(s["pin"], s.get("tab")) for s in strip()], ws_y("2"),
                     open("/home/t/state/browser-bar.err").read()[-300:])
sup.terminate()
if bar_pid():
    os.kill(bar_pid(), signal.SIGTERM)
log = open("/home/t/state/browser-bar.err").read()
R["log"] = log[-600:]
R["log_has_no_titles"] = not any(w in log for w in ("Page", "bank", "a.example", "b.example", "pinned.example",
                                                    "restored", "javascript"))
print(json.dumps(R))
for f in FOOTS.values():
    f.kill()
for pid in app_pids().values():
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
vp.kill()
sway.terminate()
'''


FAKE_FOOT = r'''#!/usr/bin/python3 -I
"""cog's stand-in for the application's start_tab: cog's file for the bar with its own pid, then foot (same pid)"""
import os, sys
if os.path.exists("/tmp/w/fail"):
    sys.exit(1)
app = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--gapplication-app-id="))
url = sys.argv[-1]
d = os.environ["XDG_RUNTIME_DIR"] + "/falken/browser-bar"
open(d + "/x.tmp", "w").write(f"falken-browser-bar 1\npid {os.getpid()}\nview page\naddress {url}\n")
os.chmod(d + "/x.tmp", 0o600)
os.rename(d + "/x.tmp", d + "/" + app.rsplit(".", 1)[1])
open("/tmp/w/loaded.txt", "a").write(url + "\n")
host = url.split("/")[2]
os.execv("/usr/bin/foot", ["foot", "-a", app, "-T", f"[{host}] Loaded", "sh", "-c", "sleep 600"])
'''

FAKE_PROMPT = """#!/bin/sh
printf '%s\\n' "$*" >>/tmp/w/prompt.txt
"""

FALKEN_TABS = r'''#!/usr/bin/python3 -I
import sys
sys.path[:0] = ["/tmp/src/board/osyr/rootfs-overlay/usr/lib/falken",
                "/tmp/src/board/osyr/rootfs-overlay/usr/lib/falken/apps/browser"]
sys.dont_write_bytecode = True
import browser_strip
sys.exit(browser_strip.main(sys.argv[1:]))
'''


def session(out, work):
    open(os.path.join(work, "scenario.py"), "w").write(SCENARIO)
    os.makedirs(os.path.join(work, "fakebin"))
    for path, text in ((os.path.join(work, "fakebin", "foot"), FAKE_FOOT), (os.path.join(work, "falken-tabs"),
                                                                           FALKEN_TABS),
                       (os.path.join(work, "fakeprompt"), FAKE_PROMPT)):
        open(path, "w").write(text)
        os.chmod(path, 0o755)
    p = in_image(out, work, ["python3", "-I", "/tmp/w/scenario.py"], timeout=480)
    try:
        r = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        check("the headless session ran", False, p.stdout[-800:] + p.stderr[-800:])
        return
    if "error" in r:
        check("sway started headless", False, r["error"] + open(os.path.join(work, "sway.log")).read()[-500:])
        return
    check("a virtual pointer for the seat", r["pointer"])
    check("the bar starts (falken-tabbar keeps it running)", r["bar_started"])
    check("one tab: the bar shows on workspace 2 (the workspace starts under swaybar and the bar)",
          r["one_tab_shown"] and (r["one_tab_ws2_y"] or 0) >= 26 + 22, r)
    check("a new tab hides the one before in the scratchpad", r["new_tab_hides_before"])
    check("the keys switch (falken-tabbar --send left, right, 1, 9, next, prev), with the focus",
          all(ok and rc == 0 for _, _, ok, rc in r["keys"]), r["keys"])
    check("--send refuses any other word", r["send_refuses"] == [2, 2, 2, 2], r["send_refuses"])
    check("a click on a tab switches to it", r["click_switches"], r["log"])
    check("the assistant's current tab follows the person's switch by the bar and by the keys",
          r["assistant_after_click"] == "t1" and r["assistant_after_key"] == "t2",
          (r["assistant_after_click"], r["assistant_after_key"]))
    y0, y1, conf = r["address_on"]
    check("Super+Shift+O: the address line comes (one row more) and is remembered; again, it goes",
          y1 and y1 >= y0 + 18 and conf == "address on\n" and r["address_off"], r["address_on"])
    check("a popup is drawn as such (the bar draws again from cog's file), and back", r["popup_drawn"] == [True, True],
          r["popup_drawn"])
    check("other workspaces have no bar", r["ws1_y"] == 26, r["ws1_y"])
    nx, bw = r["new_tab_button_at"]
    check("the new tab button is drawn after the tabs, inside the bar, whatever a tab's title (one of 3000 letters)",
          nx is not None and 0 < nx and nx + 28 <= bw and r.get("new_tab_button_drawn"), r["new_tab_button_at"])
    check("a left click on it starts the person's prompt for a new tab (osyr-web-prompt --new-tab, nothing else); "
          "a right or middle click does nothing, and the tab on show stays",
          r.get("new_tab_other_buttons") == [] and r.get("new_tab_click") == ["--new-tab"]
          and r.get("new_tab_shown_after") == r.get("new_tab_shown_before") and r.get("new_tab_shown_before"),
          (r.get("new_tab_other_buttons"), r.get("new_tab_click"), r.get("new_tab_shown_after")))
    check("a hostile title does not stop the bar", r["hostile_title_bar_alive"])
    alive, ticks, lines = r["storm"]
    check("a page that changes its title in a loop: the bar keeps up without spinning (sway read at most 10 times a "
          "second) and logs nothing for it", alive and ticks < 150 and lines <= 1, r["storm"])
    ws, focused, shown_, hidden_, cur = r["stranger"]
    check("another program's window with a tab's application id is not a tab: left where it opened, not hidden, "
          "not counted, never the assistant's tab though it has the focus", ws == "2" and focused
          and shown_ == ["t2"] and hidden_ == ["t1"] and cur == "t2", r["stranger"])
    check("a file left by an engine that ended is taken away", r["stale_file_pruned"])
    check("closing the tab on show shows the one after it", r["close_shows_next"], r["close_detail"])
    check("strip: a new session restores the pinned tab and the tab that was open, not loaded (a hostile slot left "
          "out); nothing starts", r["restored"])
    check("strip: a click on a tab not loaded loads it (the application's start_tab), on show, bound to its slot",
          r["click_loads"] and r["click_loads_slot"], r["click_detail"])
    check("strip: a key to the pinned tab not loaded loads it", r["key_loads_pinned"], r["key_detail"])
    check("strip: Super+Shift+P pins the tab on show with the address it committed", r["key_pins"])
    check("strip: a right click unpins", r["right_click_unpins"])
    check("strip: a pinned tab that closes is not loaded again; another is forgotten", r["closed"])
    check("strip: a start that fails leaves the tab not loaded and says so in the log", r["failed_start"])
    check("sleep: the bar writes when the tab on show was shown (the shown file)", r.get("shown_file_ok"),
          r.get("shown_file"))
    check("sleep: memory short (made-up figures), the bar asks falken-tabs, which keeps the tabs on show and just "
          "started awake and says why", r.get("auto_none"), r.get("auto_none_line"))
    check("sleep: a right button held on a tab puts it to sleep (engine ended, slot kept asleep, flag 2 in the "
          "bar's copy), the tab on show stays", r.get("long_press_sleeps") and r.get("long_press_copy")
          and r.get("still_on_show") and r.get("sleepy_hidden"), r.get("long_press_detail"))
    check("sleep: a click on the asleep tab loads it again at its address", r.get("asleep_click_loads"))
    check("strip: a hostile strip.json is set aside, a hostile copy for the bar ignored; the bar goes on",
          r["hostile_strip"] and r["hostile_copy"])
    check("strip: the assistant's tabs are the loaded ones only", r["assistant_tabs"] == ["t3"], r["assistant_tabs"])
    g = r["tile_after"]
    check("icons: a pinned tab's icon (4096 bytes) is drawn in place of its letter tile, dimmed as not loaded",
          r["icon_copy_named"] and g[1] > 90 and g[0] < 60 and g[2] < 60 and r["tile_before"] != g,
          (r["tile_before"], g))
    check("icons: a file of another size is not drawn: the letter tile again", r["tile_bad"] == r["tile_before"],
          (r["tile_before"], r["tile_bad"]))
    check("icons: a pinned https site's icon is drawn on its tab, never once the page is plain http (another origin)",
          r["pinned_icon_greens"] > 150 and r["pinned_icon_http_greens"] == 0,
          (r["pinned_icon_greens"], r["pinned_icon_http_greens"], r["pinned_icon_detail"]))
    check("strip: with no tab loaded the bar stays on workspace 2 with the pinned tab", r["empty_ws2_bar"],
          r["empty_ws2_detail"])
    check("strip: on an empty workspace 2 a click on a tab not loaded loads it", r["empty_ws2_click_loads"],
          r["empty_ws2_detail"])
    check("a middle click closes a tab", r["middle_click_closes"])
    check("the bar is started again when it dies", r["bar_restarted"] and "started again" in r["log"], r["log"])
    check("without the bar the keys still change tab", r["without_bar_keys"], r["without_bar_both_shown"])
    check("strip: a new session's fresh bar, with only tabs not loaded on an empty workspace 2: a click loads one",
          r["fresh_restored"] and r["fresh_click_loads"], r["fresh_detail"])
    check("the bar's log names no page (titles and addresses stay out of it)", r["log_has_no_titles"], r["log"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default=os.path.expanduser("~/osyr/build/output"))
    a = ap.parse_args()
    out = a.output
    need = [os.path.join(out, "target", "usr", "bin", p) for p in ("sway", "foot", "grim", "python3")]
    if not shutil.which("bwrap") or not all(os.path.exists(p) for p in need) or not os.path.exists(
            os.path.join(out, "host", "bin", "x86_64-buildroot-linux-gnu-gcc")):
        print("skipped: needs bwrap and a built image's tree (target and host)")
        return 77
    with tempfile.TemporaryDirectory(prefix="osyr-tabbar-") as work:
        try:
            build(out, work)
        except (RuntimeError, FileNotFoundError) as e:
            print(f"skipped: could not build here: {str(e)[:600]}")
            return 77
        model(out, work)
        cog_title(out, work)
        session(out, work)
        keep = os.environ.get("TABBAR_SHOTS")   # (a folder to keep the bar's pictures in, to look at them)
        if keep:
            os.makedirs(keep, exist_ok=True)
            for f in glob.glob(os.path.join(work, "*.png")):
                shutil.copy(f, keep)
    print(f"{'FAILED: ' + ', '.join(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
