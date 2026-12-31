"""Alt+Tab: go through all the windows of the session, the most recently used first.

sway has no list of recently used windows and cannot tell when a modifier is let go after another key was pressed (a
`--release` binding on Alt is armed by the press of Alt and dropped by the press of Tab: sway 1.12,
sway/input/keyboard.c). So one small service per session (/usr/lib/osyr/osyr-switcher, started by sway) does both:

- it follows sway's window events and keeps the order in which the windows had the focus;
- the keys are `nop` bindings (`bindsym Mod1+Tab nop osyr-alttab next`): sway tells the service through its
  "binding" event, so a press starts no program;
- the first press opens a list of the windows (a layer surface that takes the keyboard: the overlay below, a minimal
  Wayland client), each further press moves the selection, and when Alt is let go (the compositor tells the focused
  surface its modifiers) the chosen window gets the focus, on its workspace. Escape leaves things as they were.

If the list cannot be shown, every press focuses the next window at once, and the choice settles after
FALLBACK_SECONDS without another press.

Not listed: windows in sway's scratchpad (the Falken browser's other tabs wait there) and layer surfaces (the bars,
the browser's tab bar: they are not in sway's tree). The bindings are not --locked, so nothing switches on the locked
screen; the service asks the lock as well.

Every switch and every failure leaves a line in tools.log (never a window's title).
"""
import array
import fcntl
import json
import mmap
import os
import select
import socket
import struct
import subprocess
import sys
import time

from . import trace

COMMANDS = {"nop osyr-alttab next": 1, "nop osyr-alttab prev": -1}
NO_KEYBOARD_SECONDS = 0.7   # the list did not get the keyboard: switch without it
MAX_OPEN_SECONDS = 60       # a list left open (Alt stuck): closed, nothing changes
FALLBACK_SECONDS = 1.2      # without a list: this long after the last press the choice settles
MAX_ROWS = 12
MOD_ALT = 1 << 3            # Mod1 in the depressed modifiers (xkb's fixed order of the real modifiers)
KEY_ESC = 1                 # evdev


def log(event, code, detail=None):
    trace.record("alttab", event, code, None, detail)


# --- sway --------------------------------------------------------------------------------------------

def swaymsg(*args):
    try:
        p = subprocess.run(["swaymsg", *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.decode(errors="replace") if p.returncode == 0 else None


def get_json(kind):
    out = swaymsg("-r", "-t", kind)
    try:
        return json.loads(out) if out else None
    except (ValueError, RecursionError):
        return None


def clean(text, limit=90):
    """A window's own words as one short printable line."""
    t = "".join(c if c.isprintable() else " " for c in str(text or ""))
    t = " ".join(t.split())
    return t if len(t) <= limit else t[:limit - 1] + "…"


def app_name(n):
    name = n.get("app_id") or (n.get("window_properties") or {}).get("class") or ""
    if str(name) == "osyr-browser" or str(name).startswith("falken-browser."):   # (OSYR Browser: other_browser.APP_ID)
        return "Browser"
    return clean(name, 24)


def windows(tree):
    """The windows that can be switched to, in sway's own focus order: {con: {"con", "app", "title", "workspace",
    "focused", "fullscreen"}}. The scratchpad is left out."""
    found = {}

    def walk(n, ws, depth):
        if not isinstance(n, dict) or depth > 100:
            return
        if n.get("type") == "workspace":
            ws = n.get("name")
            if ws == "__i3_scratch":
                return
        kids = [c for c in (n.get("nodes") or []) + (n.get("floating_nodes") or []) if isinstance(c, dict)]
        if not kids:
            if ws is not None and n.get("type") in ("con", "floating_con") and n.get("pid") \
                    and isinstance(n.get("id"), int):
                found[n["id"]] = {"con": n["id"], "app": app_name(n), "title": clean(n.get("name")),
                                  "workspace": ws, "focused": bool(n.get("focused")),
                                  "fullscreen": bool(n.get("fullscreen_mode"))}
            return
        order = {c: i for i, c in enumerate(n.get("focus") or [])}
        for c in sorted(kids, key=lambda c: order.get(c.get("id"), len(order))):
            walk(c, ws, depth + 1)

    walk(tree, None, 0)
    return found


class Order:
    """Which windows had the focus, the latest first."""

    def __init__(self):
        self.ids = []

    def front(self, con):
        if isinstance(con, int):
            self.ids = [con] + [i for i in self.ids if i != con]

    def forget(self, con):
        self.ids = [i for i in self.ids if i != con]

    def event(self, ev):
        """One sway window event."""
        box = ev.get("container")
        if not isinstance(box, dict):
            return
        if ev.get("change") == "focus":
            self.front(box.get("id"))
        elif ev.get("change") == "close":
            self.forget(box.get("id"))

    def sorted(self, found):
        """The windows of `found`, most recently used first; the ones never seen focused after, in sway's order. The
        one that has the focus now is always first."""
        known = [i for i in self.ids if i in found]
        rest = [i for i in found if i not in set(known)]
        out = known + rest
        now = [i for i in out if found[i]["focused"]]
        return [found[i] for i in now + [i for i in out if i not in now]]


def focus_commands(found, con):
    """What to tell sway to go to a window: another window that is full screen on its workspace would hide it."""
    target = found.get(con)
    if target is None:
        return []
    cmds = [f"[con_id={w['con']}] fullscreen disable" for w in found.values()
            if w["fullscreen"] and w["con"] != con and w["workspace"] == target["workspace"]]
    return cmds + [f"[con_id={con}] focus"]


# --- the cycle ---------------------------------------------------------------------------------------

class Switcher:
    """The state between the first press and the moment the choice settles."""

    def __init__(self, overlay_factory, tree=None, run=None, locked=None, clock=time.monotonic):
        self.order = Order()
        self.factory = overlay_factory
        self.tree = tree or (lambda: get_json("get_tree"))
        self.run = run or (lambda cmd: swaymsg(cmd) is not None)
        self.locked = locked or is_locked
        self.clock = clock
        self.items = []
        self.index = 0
        self.overlay = None
        self.deadline = None
        self.opened = 0.0

    @property
    def active(self):
        return bool(self.items)

    def seed(self):
        tree = self.tree()
        if tree:
            self.order.ids = list(windows(tree))

    def window_event(self, ev):
        if self.active:
            box = ev.get("container")
            if ev.get("change") == "close" and isinstance(box, dict):
                self.order.forget(box.get("id"))
                self.drop(box.get("id"))
            return      # (the focus moving while the list is open, or by our own steps, is not the person's use)
        self.order.event(ev)

    def drop(self, con):
        at = next((i for i, w in enumerate(self.items) if w["con"] == con), None)
        if at is None:
            return
        del self.items[at]
        if at < self.index:
            self.index -= 1
        if not self.items:
            self.end()
            return
        self.index %= len(self.items)
        if self.overlay:
            self.redraw()

    def press(self, step, more=0):
        """Tab (step 1) or Shift+Tab (-1) with Alt held; `more` is the sum of the presses that came in the same
        burst: one move and one drawing for all of them."""
        if self.locked():
            self.end()
            log("ok", "LOCKED")
            return
        if self.active:
            self.index = (self.index + step + more) % len(self.items)
            if self.overlay:
                self.redraw()
            else:
                self.go(self.items[self.index]["con"])
                self.deadline = self.clock() + FALLBACK_SECONDS
            return
        tree = self.tree()
        if not tree:
            log("fail", "NO_TREE")
            return
        items = self.order.sorted(windows(tree))
        if not items or (len(items) == 1 and items[0]["focused"]):
            return
        self.items = items
        # with nothing focused (an empty workspace) the first press goes to the latest window
        first = 1 if items[0]["focused"] else 0
        self.index = (first if step > 0 else len(items) - 1) % len(items)
        self.index = (self.index + more) % len(items)
        try:
            self.overlay = self.factory(self.items, self.index)
            # (only now is the list mapped: building it can take longer than the wait for the keyboard)
            self.opened = self.clock()
        except Exception as e:  # noqa: BLE001 (no list: still switch)
            log("fail", "NO_OVERLAY", type(e).__name__)
            notice("The list of windows could not be shown. /report sends the details.")
            self.overlay = None
            self.go(self.items[self.index]["con"])
            self.deadline = self.clock() + FALLBACK_SECONDS

    def redraw(self):
        """A list that cannot be drawn again shows a wrong choice: closed at once, nothing is switched."""
        self.overlay.update(self.items, self.index)
        if getattr(self.overlay, "result", None):
            self.end()
            log("fail", "DRAW_FAILED")

    def go(self, con):
        tree = self.tree()
        cmds = focus_commands(windows(tree), con) if tree else []
        if not cmds:
            log("fail", "WINDOW_GONE")
            return False
        for c in cmds:
            if not self.run(c):
                log("fail", "FOCUS_FAILED")
                return False
        return True

    def overlay_said(self, word):
        """What the overlay reports: "release" (Alt let go), "cancel", "lost" (it lost the keyboard or closed)."""
        if not self.active or word is None:
            return
        if word == "release":
            self.settle()
        else:
            self.end()
            log("ok", "CANCELLED" if word == "cancel" else "LOST_KEYBOARD")

    def settle(self):
        items, con = self.items, self.items[self.index]["con"]
        had = self.overlay is not None
        self.end()      # (the list first: it holds the keyboard)
        if self.locked():       # (locked while the list was open: nothing moves behind the lock)
            log("ok", "LOCKED")
            return
        if had and not self.go(con):
            return
        self.order.front(con)
        log("ok", "SWITCHED", f"{len(items)} windows")

    def end(self):
        o, self.overlay = self.overlay, None
        self.items, self.index, self.deadline = [], 0, None
        if o:
            o.close()

    def tick(self):
        if not self.active:
            return
        now = self.clock()
        if self.overlay is None:
            if self.deadline is not None and now >= self.deadline:
                self.settle()
        elif not self.overlay.focused and now - self.opened >= NO_KEYBOARD_SECONDS:
            log("fail", "NO_KEYBOARD")
            self.settle()
        elif now - self.opened >= MAX_OPEN_SECONDS:
            self.end()
            log("fail", "LEFT_OPEN")

    def wait(self):
        """Seconds until something is due, or None."""
        if not self.active:
            return None
        if self.overlay is None:
            return max(0.0, self.deadline - self.clock())
        limit = MAX_OPEN_SECONDS if self.overlay.focused else NO_KEYBOARD_SECONDS
        return max(0.0, self.opened + limit - self.clock())


def is_locked():
    from . import lockscreen
    return lockscreen.is_locked()


def notice(text):
    try:
        from . import notify
        notify.send("Alt+Tab", text, replace="alttab")
    except Exception:  # noqa: BLE001
        pass


# --- the list: a minimal Wayland client --------------------------------------------------------------

def pack_string(s):
    b = s.encode() + b"\0"
    return struct.pack("=I", len(b)) + b + b"\0" * (-len(b) % 4)


def read_string(data, at):
    n = struct.unpack_from("=I", data, at)[0]
    return data[at + 4:at + 4 + max(0, n - 1)].decode(errors="replace"), at + 4 + n + (-n % 4)


class Wayland:
    """The wire protocol, only what the list needs."""

    def __init__(self):
        name = os.environ.get("WAYLAND_DISPLAY") or "wayland-1"
        path = name if os.path.isabs(name) else os.path.join(os.environ["XDG_RUNTIME_DIR"], name)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(2)
        self.sock.connect(path)
        self.buf = b""
        self.last = 1           # (1 is wl_display)
        self.handlers = {1: self.display_event}

    def new(self, handler=None):
        self.last += 1
        if handler:
            self.handlers[self.last] = handler
        return self.last

    def send(self, obj, opcode, payload=b"", fds=()):
        msg = struct.pack("=II", obj, (8 + len(payload)) << 16 | opcode) + payload
        if fds:
            sent = self.sock.sendmsg([msg], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", fds))])
            msg = msg[sent:]
        if msg:
            self.sock.sendall(msg)

    def display_event(self, opcode, data):
        if opcode == 0:
            obj, code = struct.unpack_from("=II", data)
            raise OSError(f"wayland protocol error {code} on object {obj}")

    def receive(self):
        """Reads what is there and runs the handlers. False when the compositor is gone."""
        data, anc, _flags, _addr = self.sock.recvmsg(4096, socket.CMSG_SPACE(16 * 4))
        for level, kind, raw in anc:        # (the keymap comes as a file: not used, closed)
            if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                fds = array.array("i")
                fds.frombytes(raw[:len(raw) - len(raw) % 4])
                for fd in fds:
                    os.close(fd)
        if not data:
            return False
        self.buf += data
        while len(self.buf) >= 8:
            obj, word = struct.unpack_from("=II", self.buf)
            size = word >> 16
            if size < 8 or len(self.buf) < size:
                break
            body, self.buf = self.buf[8:size], self.buf[size:]
            h = self.handlers.get(obj)
            if h:
                h(word & 0xffff, body)
        return True

    def roundtrip(self):
        done = []
        cb = self.new(lambda op, data: done.append(1))
        self.send(1, 0, struct.pack("=I", cb))
        while not done:
            if not self.receive():
                raise OSError("the compositor closed the connection")

    def close(self):
        self.sock.close()


class Overlay:
    """The list in the middle of the screen, holding the keyboard while Alt is down. `focused` is True once it has
    the keyboard; dispatch() returns None, "release", "cancel" or "lost"."""

    WANTED = {"wl_compositor": 4, "wl_shm": 1, "wl_seat": 5, "zwlr_layer_shell_v1": 1}

    def __init__(self, items, index, draw=None, scale=None):
        self.draw = draw or draw_list
        self.scale = scale or output_scale()
        self.items, self.index = items, index
        self.focused = False
        self.result = None
        self.configured = False
        self.size = (0, 0)
        self.buffers = []
        self.globals = {}
        self.wl = Wayland()
        try:
            self.setup()
        except Exception:
            self.wl.close()
            raise

    def setup(self):
        wl = self.wl
        self.registry = wl.new(self.on_global)
        wl.send(1, 1, struct.pack("=I", self.registry))
        wl.roundtrip()
        missing = [n for n in self.WANTED if n not in self.globals]
        if missing:
            raise OSError("the compositor lacks " + " ".join(missing))
        compositor, self.shm, seat, shell = (self.bind(n) for n in self.WANTED)
        keyboard = wl.new(self.on_keyboard)
        wl.send(seat, 1, struct.pack("=I", keyboard))
        self.surface = wl.new()
        wl.send(compositor, 0, struct.pack("=I", self.surface))
        self.layer = wl.new(self.on_layer)
        wl.send(shell, 0, struct.pack("=IIII", self.layer, self.surface, 0, 3) + pack_string("osyr-switcher"))
        self.picture = self.draw(self.items, self.index, self.scale)
        w, h = self.picture[0] // self.scale, self.picture[1] // self.scale
        wl.send(self.layer, 0, struct.pack("=II", w, h))
        wl.send(self.layer, 4, struct.pack("=I", 1))        # keyboard_interactivity: exclusive
        wl.send(self.surface, 8, struct.pack("=i", self.scale))
        wl.send(self.surface, 6)
        deadline = time.monotonic() + 2
        while not self.configured:
            if self.result or time.monotonic() > deadline or not wl.receive():
                raise OSError("no configure from the compositor")
        self.commit()

    def bind(self, interface):
        name, version = self.globals[interface]
        obj = self.wl.new()
        self.wl.send(self.registry, 0, struct.pack("=I", name) + pack_string(interface)
                     + struct.pack("=II", min(version, self.WANTED[interface]), obj))
        return obj

    def on_global(self, opcode, data):
        if opcode != 0:
            return
        name = struct.unpack_from("=I", data)[0]
        interface, at = read_string(data, 4)
        self.globals.setdefault(interface, (name, struct.unpack_from("=I", data, at)[0]))

    def on_layer(self, opcode, data):
        if opcode == 0:
            serial = struct.unpack_from("=I", data)[0]
            self.wl.send(self.layer, 6, struct.pack("=I", serial))
            self.configured = True
        elif opcode == 1:
            self.result = self.result or "lost"

    def on_keyboard(self, opcode, data):
        if opcode == 1:                             # enter
            self.focused = True
        elif opcode == 2 and self.focused:          # leave
            self.result = self.result or "lost"
        elif opcode == 3:                           # key
            _serial, _time, key, state = struct.unpack_from("=IIII", data)
            if key == KEY_ESC and state == 1:
                self.result = "cancel"
        elif opcode == 4 and self.focused:          # modifiers
            depressed = struct.unpack_from("=II", data)[1]
            if not depressed & MOD_ALT:
                self.result = self.result or "release"

    def commit(self):
        width, height, pixels = self.picture
        fd = os.memfd_create("osyr-switcher", os.MFD_CLOEXEC)
        try:
            os.ftruncate(fd, len(pixels))
            with mmap.mmap(fd, len(pixels)) as m:
                m[:] = pixels
            pool = self.wl.new()
            self.wl.send(self.shm, 0, struct.pack("=Ii", pool, len(pixels)), fds=[fd])
            buffer = self.wl.new()
            self.wl.send(pool, 0, struct.pack("=IiiiiI", buffer, 0, width, height, width * 4, 0))
            self.wl.send(pool, 1)
        finally:
            os.close(fd)
        self.wl.send(self.surface, 1, struct.pack("=Iii", buffer, 0, 0))
        self.wl.send(self.surface, 9, struct.pack("=iiii", 0, 0, width, height))
        self.wl.send(self.surface, 6)

    def update(self, items, index):
        self.items, self.index = items, index
        try:
            self.picture = self.draw(items, index, self.scale)
            self.wl.send(self.layer, 0, struct.pack("=II", self.picture[0] // self.scale,
                                                    self.picture[1] // self.scale))
            self.commit()
        except (OSError, ValueError) as e:
            log("fail", "DRAW", type(e).__name__)
            self.result = self.result or "lost"

    def fileno(self):
        return self.wl.sock.fileno()

    def dispatch(self):
        try:
            if not self.wl.receive():
                self.result = self.result or "lost"
        except OSError as e:
            log("fail", "WAYLAND", type(e).__name__)
            self.result = self.result or "lost"
        return self.result

    def close(self):
        try:
            self.wl.send(self.layer, 7)
            self.wl.send(self.surface, 0)
            self.wl.roundtrip()     # (gone before the focus is moved)
        except OSError:
            pass
        self.wl.close()


def output_scale():
    """The focused screen's scale, rounded up (the list is drawn at that size and stays sharp)."""
    for o in get_json("get_outputs") or []:
        if isinstance(o, dict) and o.get("focused"):
            try:
                return max(1, min(4, int(-(-float(o.get("scale") or 1) // 1))))
            except (TypeError, ValueError):
                break
    return 1


def draw_list(items, index, scale=1):
    """(width, height, BGRA bytes) of the list, the chosen row marked, at most MAX_ROWS around it."""
    from PIL import Image, ImageDraw, ImageFont
    from . import lockscreen
    look = lockscreen.look_full()
    col = {k: lockscreen.rgb(v) for k, v in look.items() if k not in ("theme", "accent")}
    accent = col.get("accent", col["fg"])
    path = lockscreen.UI_FONT if os.path.exists(lockscreen.UI_FONT) else lockscreen.FONT
    try:
        font = ImageFont.truetype(path, 16 * scale)
    except OSError:
        font = ImageFont.load_default(16 * scale)
    width, row, pad = 640 * scale, 34 * scale, 10 * scale
    first = max(0, min(index - MAX_ROWS // 2, len(items) - MAX_ROWS))
    shown = items[first:first + MAX_ROWS]
    img = Image.new("RGB", (width, row * len(shown) + 2 * pad), col["bg"])
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, img.width - 1, img.height - 1], outline=accent, width=2 * scale)
    for n, w in enumerate(shown):
        y = pad + n * row
        chosen = first + n == index
        if chosen:
            d.rectangle([pad, y, width - pad, y + row - 1], fill=accent)
        colour = col["bg"] if chosen else col["fg"]
        text = f"{w['workspace']}   {w['app']}" + (f"  —  {w['title']}" if w["title"] else "")
        while len(text) > 4 and d.textlength(text, font=font) > width - 4 * pad:
            text = text[:-4] + "…"
        d.text((2 * pad, y + row / 2), text, font=font, fill=colour, anchor="lm")
    return img.width, img.height, img.convert("RGBA").tobytes("raw", "BGRA")


# --- the service -------------------------------------------------------------------------------------

def subscribe():
    return subprocess.Popen(["swaymsg", "-m", "-r", "-t", "subscribe", '["window","binding"]'],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def handle(sw, lines):
    """Lines of the subscription, in order. Presses that arrived together (a busy computer) are one move."""
    steps = []

    def flush():
        if steps:
            sw.press(steps[0], sum(steps[1:]))
            steps.clear()

    for line in lines:
        try:
            ev = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(ev, dict):
            continue
        binding = ev.get("binding")
        if isinstance(binding, dict):
            step = COMMANDS.get(binding.get("command"))
            if step:
                steps.append(step)
        else:
            flush()
            sw.window_event(ev)
    flush()


def guarded(sw, what, fn):
    """The service must not end for one unexpected error."""
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        log("fail", "SWITCHER_ERROR", f"{what} {trace.crash(e)}")
        try:
            sw.end()
        except Exception:  # noqa: BLE001
            sw.items, sw.overlay = [], None


def follow(sw, proc):
    """Until the subscription ends."""
    buf, fd = b"", proc.stdout.fileno()
    while True:
        fds = [fd] + ([sw.overlay] if sw.overlay else [])
        ready = select.select(fds, [], [], sw.wait())[0]
        heard = sw.overlay if sw.overlay in ready else None
        if fd in ready:     # (first: a press made before Alt was let go counts)
            data = os.read(fd, 65536)
            if not data:
                return
            buf += data
            *lines, buf = buf.split(b"\n")
            guarded(sw, "event", lambda: handle(sw, lines))
        if heard is not None and heard is sw.overlay:
            guarded(sw, "overlay", lambda: sw.overlay_said(heard.dispatch()))
        guarded(sw, "tick", sw.tick)


def serve(spawn=subscribe, retry=(1, 2, 5, 10, 30), alive=None, make=None):
    """One per session (a lock). Ends when sway is gone."""
    run = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "osyr")
    os.makedirs(run, mode=0o700, exist_ok=True)
    lock = os.open(os.path.join(run, "switcher.lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(lock)
        return 0
    alive = alive or (lambda: os.path.exists(os.environ.get("SWAYSOCK") or ""))
    sw = make() if make else Switcher(Overlay)
    tries = 0
    try:
        while True:
            started = time.monotonic()
            try:
                proc = spawn()
            except OSError as e:
                log("fail", "NO_SWAYMSG", type(e).__name__)
                return 1
            guarded(sw, "seed", sw.seed)
            try:
                follow(sw, proc)
            finally:
                sw.end()
                proc.kill()
                proc.wait()
            if not alive():
                return 0
            tries = 0 if time.monotonic() - started > 60 else tries + 1
            if tries <= 3:
                log("fail", "SUBSCRIPTION_ENDED")
            time.sleep(retry[min(tries, len(retry) - 1)])
    finally:
        os.close(lock)


def main():
    try:
        return serve()
    except Exception as e:  # noqa: BLE001
        trace.record("alttab", "crash", "INTERNAL_ERROR", None, trace.crash(e))
        print("osyr-switcher:", type(e).__name__, file=sys.stderr)
        return 1
