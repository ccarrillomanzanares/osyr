#!/usr/bin/env python3
"""OSYR — Alt+Tab (osyr/switcher.py): the order of the windows, the cycle, and the list's Wayland client.

Usage: tests/switcher_cases.py     prints the cases that fail; exit code 1 if any.
Nothing real runs: sway's tree and events are made up, and the list talks to a pretend compositor on a socket in a
temporary folder. It does not show that sway itself behaves so: that is tried on a real desktop.
"""
import array
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-sw-"))
os.environ.update(HOME=HOME, XDG_STATE_HOME=os.path.join(HOME, "state"), XDG_CONFIG_HOME=os.path.join(HOME, "cfg"),
                  XDG_RUNTIME_DIR=HOME, WAYLAND_DISPLAY="wl-fake")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import switcher as sw, trace  # noqa: E402

FAILED = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def win(i, app="foot", title="t", focused=False, full=False):
    return {"id": i, "type": "con", "pid": 100 + i, "app_id": app, "name": title, "focused": focused,
            "fullscreen_mode": 1 if full else 0, "nodes": [], "floating_nodes": []}


def ws(name, *wins, floating=()):
    return {"id": 1000 + len(name) + sum(w["id"] for w in wins), "type": "workspace", "name": name,
            "nodes": list(wins), "floating_nodes": list(floating), "focus": [w["id"] for w in wins]}


def tree(focused=1, full=None):
    w = {i: win(i, focused=i == focused, full=i == full) for i in (1, 2, 3, 4)}
    w[2] = win(2, "falken-browser.t3", "Page", focused=focused == 2)
    hidden = win(9, "falken-browser.t1", "hidden tab")
    hidden["type"] = "floating_con"
    return {"type": "root", "nodes": [
        {"type": "output", "name": "__i3", "nodes": [ws("__i3_scratch", floating=[hidden])]},
        {"type": "output", "name": "eDP-1", "nodes": [ws("1", w[1]), ws("2", w[2]), ws("3", w[3], w[4])]}]}


def focus(i):
    return {"change": "focus", "container": {"id": i}}


# --- the windows and their order ---------------------------------------------------------------------
found = sw.windows(tree())
check("four windows", sorted(found) == [1, 2, 3, 4], sorted(found))
check("scratchpad left out", 9 not in found)
check("browser tab is named Browser", found[2]["app"] == "Browser")
fx = tree()
fx["nodes"][1]["nodes"][0]["nodes"][0]["app_id"] = "osyr-browser"
check("OSYR Browser's window is named Browser", sw.windows(fx)[1]["app"] == "Browser", sw.windows(fx)[1]["app"])
check("workspace of each", [found[i]["workspace"] for i in (1, 2, 3, 4)] == ["1", "2", "3", "3"])
odd = tree()
odd["nodes"][1]["nodes"][0]["nodes"][0]["name"] = "a\x1b[31m\n\u202eb"
check("title is one printable line", sw.windows(odd)[1]["title"].isprintable())

o = sw.Order()
for i in (4, 3, 2, 1):
    o.event(focus(i))
check("latest focus first", [w["con"] for w in o.sorted(found)] == [1, 2, 3, 4])
o.event(focus(3))
check("a focus moves to the front", o.ids == [3, 1, 2, 4], o.ids)
o.event({"change": "close", "container": {"id": 1}})
check("closed is forgotten", o.ids == [3, 2, 4], o.ids)
o.event({"change": "title", "container": {"id": 4}})
check("other events do not reorder", o.ids == [3, 2, 4])


# --- the cycle ---------------------------------------------------------------------------------------
QUIET = os.pipe()    # (never readable: what the loop waits on for a pretend list)


class FakeOverlay:
    made = []

    def __init__(self, items, index):
        self.items, self.index, self.focused, self.closed = list(items), index, True, False
        FakeOverlay.made.append(self)

    def update(self, items, index):
        self.items, self.index = list(items), index

    def close(self):
        self.closed = True

    def fileno(self):
        return QUIET[0]


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def make(factory=FakeOverlay, focused=1, full=None, locked=False, seen=(4, 3, 2, 1)):
    state = {"focused": focused, "cmds": []}
    clock = Clock()
    s = sw.Switcher(factory, tree=lambda: tree(state["focused"], full), locked=lambda: locked, clock=clock,
                    run=lambda c: state["cmds"].append(c) or True)
    for i in seen:
        s.window_event(focus(i))
    return s, state, clock


s, st, _ = make()
s.press(1)
check("first press marks the previous window", s.items[s.index]["con"] == 2, s.index)
check("nothing is focused yet", st["cmds"] == [])
s.overlay_said("release")
check("release goes there", st["cmds"] == ["[con_id=2] focus"], st["cmds"])
check("chosen is now the latest", s.order.ids[0] == 2, s.order.ids)
check("list closed", FakeOverlay.made[-1].closed and not s.active)
st["focused"] = 2
s.press(1)
s.overlay_said("release")
check("alt+tab again comes back", st["cmds"][-1] == "[con_id=1] focus", st["cmds"])

s, st, _ = make()
s.press(1)
s.press(1)
s.press(1)
check("three presses walk back", s.items[s.index]["con"] == 4)
s.press(1)
check("wraps round", s.items[s.index]["con"] == 1)
s.press(-1)
check("shift goes backwards", s.items[s.index]["con"] == 4)
s.window_event(focus(3))
check("focus events ignored while open", s.order.ids == [1, 2, 3, 4], s.order.ids)
s.window_event({"change": "close", "container": {"id": 4}})
check("a window closing leaves the list", [w["con"] for w in s.items] == [1, 2, 3] and s.index < 3)
s.overlay_said("cancel")
check("escape changes nothing", st["cmds"] == [] and not s.active)

s, st, _ = make()
s.press(-1)
check("shift first marks the oldest", s.items[s.index]["con"] == 4)
s.overlay_said("lost")
check("keyboard lost changes nothing", st["cmds"] == [])

s, st, _ = make(focused=None)
s.press(1)
check("nothing focused: the latest", s.items[s.index]["con"] == 1)

s, st, _ = make(full=3, seen=(4, 2, 3, 1))
s.press(1)
s.press(1)
s.overlay_said("release")
check("no other fullscreen in the way", st["cmds"] == ["[con_id=2] focus"], st["cmds"])
check("fullscreen neighbour is left", sw.focus_commands(sw.windows(tree(full=3)), 4)
      == ["[con_id=3] fullscreen disable", "[con_id=4] focus"])

s, st, _ = make(locked=True)
s.press(1)
check("nothing while locked", not s.active and st["cmds"] == [])


class NoFocus(FakeOverlay):
    def __init__(self, items, index):
        super().__init__(items, index)
        self.focused = False


s, st, clock = make(NoFocus)
s.press(1)
s.tick()
check("waits for the keyboard", s.active)
clock.t = sw.NO_KEYBOARD_SECONDS + 0.01
s.tick()
check("no keyboard: switches", not s.active and st["cmds"] == ["[con_id=2] focus"], st["cmds"])


def broken(items, index):
    raise OSError("no compositor")


sw.notice = lambda text: None
s, st, clock = make(broken)
s.press(1)
check("without a list it switches at once", st["cmds"] == ["[con_id=2] focus"], st["cmds"])
s.press(1)
check("and walks further", st["cmds"][-1] == "[con_id=3] focus", st["cmds"])
clock.t = sw.FALLBACK_SECONDS + 0.01
s.tick()
check("settles after a pause", not s.active and s.order.ids[0] == 3, s.order.ids)

s, st, _ = make()
sw.handle(s, [json.dumps({"change": "run", "binding": {"command": "nop osyr-alttab next"}})])
check("the binding event is a press", s.active)
sw.handle(s, [json.dumps({"change": "run", "binding": {"command": "exec foot"}}), b"not json"])
check("other bindings are nothing", s.index == 1)
s.overlay_said("release")

log = open(trace.log_path()).read()
check("switches leave a trace", '"SWITCHED"' in log and '"NO_OVERLAY"' in log)
check("no title in the log", "Page" not in log and "hidden tab" not in log)

def binding(word):
    return json.dumps({"change": "run", "binding": {"command": "nop osyr-alttab " + word}})


class Counting(FakeOverlay):
    draws = 0

    def update(self, items, index):
        Counting.draws += 1
        super().update(items, index)


s, st, _ = make(Counting)
sw.handle(s, [binding("next")] * 6)
check("a burst opens one list", s.items[s.index]["con"] == 3 and Counting.draws == 0, (s.index, Counting.draws))
sw.handle(s, [binding("next")] * 5 + [binding("prev")] * 2)
check("a burst on an open list is one drawing", s.index == 1 and Counting.draws == 1, (s.index, Counting.draws))
s.end()
s, st, clock = make(broken)
sw.handle(s, [binding("next")] * 3)
check("without a list a burst is one focus", st["cmds"] == ["[con_id=4] focus"], st["cmds"])


class SlowToBuild(NoFocus):
    def __init__(self, items, index):
        slow.t += 5
        super().__init__(items, index)


s, st, slow = make(SlowToBuild)
s.press(1)
s.tick()
check("a slow start does not count as no keyboard", s.active and st["cmds"] == [], st["cmds"])
s.end()

s, st, _ = make()
s.press(1)
s.locked = lambda: True
s.overlay_said("release")
check("locked while the list was open: nothing moves", st["cmds"] == [] and not s.active, st["cmds"])


class CannotRedraw(FakeOverlay):
    result = None

    def update(self, items, index):
        self.result = "lost"


s, st, _ = make(CannotRedraw)
s.press(1)
s.press(1)
check("a failed redraw closes at once", not s.active and st["cmds"] == [] and FakeOverlay.made[-1].closed)
check("and leaves a trace", '"DRAW_FAILED"' in open(trace.log_path()).read())

# --- the service's loop, on a pipe -------------------------------------------------------------------
s, st, _ = make(seen=())
r, w = os.pipe()


class Proc:
    stdout = os.fdopen(r, "rb", 0)


for ev in (focus(3), focus(1), {"change": "run", "binding": {"command": "nop osyr-alttab next"}}):
    os.write(w, (json.dumps(ev) + "\n").encode())
os.close(w)
sw.follow(s, Proc())
check("events from the subscription", s.active and s.items[s.index]["con"] == 3, s.items)
s.end()


# --- the Wayland client against a pretend compositor -------------------------------------------------
def event(obj, opcode, payload=b""):
    return struct.pack("=II", obj, (8 + len(payload)) << 16 | opcode) + payload


class Compositor(threading.Thread):
    """Answers the requests; `after` is sent once the first picture is committed."""

    def __init__(self, after):
        super().__init__(daemon=True)
        self.after, self.requests, self.fds, self.pixels = after, [], [], b""
        path = os.path.join(HOME, "wl-fake")
        if os.path.exists(path):
            os.unlink(path)
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(path)
        self.server.listen(1)

    def run(self):
        c = self.server.accept()[0]
        buf, names = b"", {1: "display"}
        attached = 0
        while True:
            data, anc, _f, _a = c.recvmsg(65536, socket.CMSG_SPACE(64))
            for _level, _kind, raw in anc:
                a = array.array("i")
                a.frombytes(raw)
                self.fds += list(a)
            if not data:
                return
            buf += data
            while len(buf) >= 8:
                obj, word = struct.unpack_from("=II", buf)
                size, op = word >> 16, word & 0xffff
                if len(buf) < size:
                    break
                body, buf = buf[8:size], buf[size:]
                kind = names.get(obj)
                self.requests.append((kind, op))
                new = lambda at=0: struct.unpack_from("=I", body, at)[0]
                if kind == "display" and op == 0:
                    c.sendall(event(new(), 0, struct.pack("=I", 0)))
                elif kind == "display" and op == 1:
                    reg = new()
                    names[reg] = "registry"
                    for n, (i, v) in enumerate((("wl_compositor", 6), ("wl_shm", 1), ("wl_seat", 9),
                                                ("zwlr_layer_shell_v1", 4)), 1):
                        c.sendall(event(reg, 0, struct.pack("=I", n) + sw.pack_string(i) + struct.pack("=I", v)))
                elif kind == "registry":
                    iface, at = sw.read_string(body, 4)
                    names[new(at + 4)] = iface
                elif kind == "wl_seat" and op == 1:
                    names[new()] = "keyboard"
                    self.keyboard = new()
                elif kind == "wl_compositor":
                    names[new()] = "surface"
                elif kind == "zwlr_layer_shell_v1":
                    names[new()] = "layer"
                    self.layer = new()
                elif kind == "wl_shm":
                    names[new()] = "pool"
                elif kind == "surface" and op == 1:
                    attached += 1
                elif kind == "surface" and op == 6:
                    if not attached:
                        c.sendall(event(self.layer, 0, struct.pack("=III", 7, 640, 100)))
                    elif self.after:
                        self.pixels = os.pread(self.fds[-1], 1 << 20, 0)
                        for opcode, payload in self.after:
                            c.sendall(event(self.keyboard, opcode, payload))
                        self.after = None


def draw(items, index, scale):
    return 4, 2, bytes([index]) * 32


ENTER = (1, struct.pack("=III", 1, 5, 0))
ALT = (4, struct.pack("=IIIII", 1, sw.MOD_ALT, 0, 0, 0))
NONE = (4, struct.pack("=IIIII", 2, 0, 0, 0, 0))
ESC = (3, struct.pack("=IIII", 3, 0, sw.KEY_ESC, 1))


def talk(*after):
    comp = Compositor(list(after))
    comp.start()
    ov = sw.Overlay([], 1, draw=draw, scale=1)
    said = None
    ov.wl.sock.settimeout(2)
    try:
        while said is None:
            said = ov.dispatch()
    except OSError:
        said = "timeout"
    return comp, ov, said


comp, ov, said = talk(ENTER, ALT, NONE)
check("letting go of Alt", said == "release" and ov.focused, said)
check("asks for the keyboard", ("layer", 4) in comp.requests)
check("the picture reaches the compositor", comp.pixels == bytes([1]) * 32, comp.pixels[:8])
ov.update([], 2)
ov.close()
comp.join(2)
check("closes its surface", ("layer", 7) in comp.requests and ("surface", 0) in comp.requests, comp.requests[-5:])
comp, ov, said = talk(ENTER, NONE)
check("Alt already let go", said == "release", said)
ov.close()
comp, ov, said = talk(ENTER, ALT, ESC)
check("escape cancels", said == "cancel", said)
ov.close()

try:
    w_, h_, px = sw.draw_list([{"workspace": "3", "app": "foot", "title": "x" * 300}] * 30, 20, 2)
    check("list drawn, at most MAX_ROWS", w_ == 1280 and len(px) == w_ * h_ * 4 and h_ == 2 * (34 * sw.MAX_ROWS + 20),
          (w_, h_))
except ImportError:
    print("(no Pillow here: the drawing is not checked)")

with open(os.path.join(ROOT, "board/osyr/rootfs-overlay/etc/sway/config")) as f:
    conf = f.read()
for line in ("exec /usr/lib/osyr/osyr-switcher", "bindsym --no-repeat Mod1+Tab nop osyr-alttab next",
             "bindsym --no-repeat Mod1+Shift+Tab nop osyr-alttab prev", "bindsym Print exec osyr-screenshot --clipboard",
             "bindsym Shift+Print exec osyr-screenshot --area", "bindsym $mod+Shift+s exec osyr-screenshot --area"):
    check("sway config: " + line, "\n" + line + "\n" in conf)
keys = [[x for x in l.split()[1:] if not x.startswith("--")][0]
        for l in conf.splitlines() if l.startswith("bindsym ")]
for k in ("Mod1+Tab", "Mod1+Shift+Tab", "Shift+Print", "$mod+Shift+s", "Print"):
    check("bound once: " + k, keys.count(k) == 1, keys.count(k))
check("launcher is executable", os.access(os.path.join(ROOT, "board/osyr/rootfs-overlay/usr/lib/osyr/osyr-switcher"),
                                          os.X_OK))

print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
sys.exit(1 if FAILED else 0)
