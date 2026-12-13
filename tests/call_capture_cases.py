"""osyr-call-capture and osyr-call-view, the camera, screen and video window of OSYR's private calls
(docs/VIDEO-CALLS-PLAN.md 8.2, 7.2), on this machine:

  1. units under -fsanitize=address,undefined (host gcc): YUYV, XRGB and YCbCr to I420, cropping, scaling, the
     shrink factor, the test pattern, infrared and private names, the viewer's record reader; a fuzz of that reader
     (random, truncated and huge headers, random chunking)
  2. the seccomp filters: --selftest-sandbox of both (socket(AF_INET/AF_INET6/AF_PACKET/AF_NETLINK) -> EACCES,
     AF_UNIX allowed, io_uring refused); the filter active in a running capture (/proc: Seccomp 2, NoNewPrivs 1);
     the same sandbox.c in both packages
  3. the indicator gate: nothing opened and no frame before "go <nonce>" (the test pattern's "opened" event, and
     for --camera a plain file that must not be among the process's fds), a wrong or late "go" -> exit 4; stdin
     EOF and SIGTERM stop at once
  4. the frames: 640x360 I420 at ~15 fps, the colour asked for, the square moving
  5. under a headless sway from the Buildroot target tree (skipped, and said, if it cannot start): --list-windows;
     window and whole-screen capture not black and of the right colours (ext-image-copy-capture, and
     wlr-screencopy with --screencopy); a whole-screen share turns black while an osyr-secret window is mapped
     ({"ev":"private_window"} on and off); a window share of a private window is refused (exit 3), also when the
     shared window turns private; the viewer decodes VP8 and draws both tiles (checked with grim; streams from the
     host's ffmpeg), removes a stopped one, is never offered for sharing but does not black out a whole-screen share, runs under
     Landlock, and exits 2 on bad framing. (Its decoding of hostile frames: tests/call_view_fuzz_cases.py.)

Built by scripts/call-view-hostbuild.sh (cross, Buildroot's toolchain, read-only) into build/view; the binaries run
through the target tree's own loader. Never opens a real camera. Kills only its own children.
    python3 tests/call_capture_cases.py        exit 0 = all passed
"""
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import view_tools as vt  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BR = os.environ.get("OSYR_BR_OUTPUT", os.path.expanduser("~/osyr/build/output"))
TARGET = os.path.join(BR, "target")
SYSROOT = os.path.join(BR, "host/x86_64-buildroot-linux-gnu/sysroot")
CCX = os.path.join(BR, "host/bin/x86_64-buildroot-linux-gnu-gcc")
BUILD = os.path.join(ROOT, "build/view")
CAP = os.path.join(BUILD, "osyr-call-capture")
VIEW = os.path.join(BUILD, "osyr-call-view")
LOADER = [os.path.join(TARGET, "lib/ld-linux-x86-64.so.2"), "--library-path",
          os.path.join(TARGET, "lib") + ":" + os.path.join(TARGET, "usr/lib")]
SRC_CAP = os.path.join(ROOT, "package/osyr-call-capture/src")
SRC_VIEW = os.path.join(ROOT, "package/osyr-call-view/src")
TMP = tempfile.mkdtemp(prefix="osyr-callcap-")
fails = 0
children = []


def ok(cond, msg):
    global fails
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        fails += 1


def rgb_to_yuv(r, g, b):
    c = lambda x: max(0, min(255, x))
    return (c(((66 * r + 129 * g + 25 * b + 128) >> 8) + 16), c(((-38 * r - 74 * g + 112 * b + 128) >> 8) + 128),
            c(((112 * r - 94 * g - 18 * b + 128) >> 8) + 128))


def i420_flat(w, h, rgb):
    y, u, v = rgb_to_yuv(*rgb)
    return bytes([y]) * (w * h) + bytes([u]) * (w * h // 4) + bytes([v]) * (w * h // 4)


def stats(w, h, body):
    """mean Y, U, V (sampled), and whether every sampled luma is black (16)"""
    n = w * h
    ys = body[0:n:97]
    us = body[n:n + n // 4:31]
    vs = body[n + n // 4:n + n // 2:31]
    return (sum(ys) / max(1, len(ys)), sum(us) / max(1, len(us)), sum(vs) / max(1, len(vs)), all(x == 16 for x in ys))


def at(w, h, body, x, y):
    n = w * h
    return body[y * w + x], body[n + (y // 2) * (w // 2) + x // 2], body[n + n // 4 + (y // 2) * (w // 2) + x // 2]


class Proc:
    """A capture or viewer process with its stdout frames and stderr events read in threads (timestamped)."""

    def __init__(self, argv, env=None, frames=True, keep_bodies=False):
        self.p = subprocess.Popen(LOADER + argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env=env)
        children.append(self.p)
        self.frames, self.events, self.raw_err, self.bytes = [], [], [], 0
        self.keep = keep_bodies
        self.t1 = threading.Thread(target=self._out if frames else self._drain, daemon=True)
        self.t2 = threading.Thread(target=self._err, daemon=True)
        self.t1.start()
        self.t2.start()

    def _drain(self):
        while self.p.stdout.read(65536):
            pass

    def _read(self, n):
        b = b""
        while len(b) < n:
            c = self.p.stdout.read(n - len(b))
            if not c:
                return None
            b += c
        return b

    def _out(self):
        while True:
            h = self._read(8)
            if h is None:
                return
            w, hh = struct.unpack("<II", h)
            if w > 1920 or hh > 1080 or w % 2 or hh % 2 or not w or not hh:
                self.frames.append((time.monotonic(), w, hh, None, None))
                return
            body = self._read(w * hh * 3 // 2)
            if body is None:
                return
            self.bytes += 8 + len(body)
            self.frames.append((time.monotonic(), w, hh, stats(w, hh, body), body if self.keep else None))

    def _err(self):
        for line in self.p.stderr:
            line = line.decode("utf-8", "replace").strip()
            self.raw_err.append(line)
            try:
                self.events.append((time.monotonic(), json.loads(line)))
            except ValueError:
                pass

    def ev(self, name):
        return [e for _, e in self.events if e.get("ev") == name]

    def ev_time(self, name, **kw):
        for t, e in self.events:
            if e.get("ev") == name and all(e.get(k) == v for k, v in kw.items()):
                return t
        return None

    def send(self, data):
        self.p.stdin.write(data)
        self.p.stdin.flush()

    def wait(self, timeout=5):
        try:
            return self.p.wait(timeout)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()
            return "timeout"

    def finish(self, timeout=5):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        rc = self.wait(timeout)
        self.t1.join(2)
        self.t2.join(2)
        return rc


def wait_for(cond, timeout, step=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return cond()


def proc_status(pid):
    out = {}
    try:
        with open(f"/proc/{pid}/status") as f:
            for line in f:
                k, _, v = line.partition(":")
                out[k] = v.strip()
    except OSError:
        pass
    return out


def open_fds(pid):
    out = []
    try:
        for fd in os.listdir(f"/proc/{pid}/fd"):
            try:
                out.append(os.readlink(f"/proc/{pid}/fd/{fd}"))
            except OSError:
                pass
    except OSError:
        pass
    return out


# --- 0. build ------------------------------------------------------------------------------------------------------

def build():
    p = subprocess.run(["sh", os.path.join(ROOT, "scripts/call-view-hostbuild.sh")], capture_output=True, text=True)
    ok(p.returncode == 0 and os.path.exists(CAP) and os.path.exists(VIEW),
       "cross build with Buildroot's toolchain (scripts/call-view-hostbuild.sh)" +
       ("" if p.returncode == 0 else ": " + (p.stderr or p.stdout)[-600:]))
    return p.returncode == 0


# --- 1. units and fuzz ---------------------------------------------------------------------------------------------

def units():
    print("1. units and the reader's fuzz (ASan, UBSan)")
    gcc = shutil.which("gcc") or shutil.which("cc")
    if not gcc:
        ok(False, "a host C compiler (gcc) to build the unit tests")
        return
    san = ["-g", "-O1", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-D_GNU_SOURCE"]
    units_bin, fuzz_bin = os.path.join(TMP, "units"), os.path.join(TMP, "fuzz")
    p = subprocess.run([gcc] + san + ["-I" + SRC_CAP, "-I" + SRC_VIEW, "-o", units_bin,
                        os.path.join(ROOT, "tests/call_capture/units.c"), os.path.join(SRC_CAP, "yuv.c"),
                        os.path.join(SRC_CAP, "names.c"), os.path.join(SRC_VIEW, "reader.c")],
                       capture_output=True, text=True)
    ok(p.returncode == 0, "units build" + ("" if p.returncode == 0 else ": " + p.stderr[-600:]))
    if p.returncode == 0:
        r = subprocess.run([units_bin], capture_output=True, text=True, timeout=60)
        lines = r.stdout.splitlines()
        for line in lines:
            if line.startswith("  FAIL"):
                print(line)
        n = sum(1 for x in lines if x.startswith("  ok"))
        ok(r.returncode == 0 and n >= 40, f"units: {n} checks passed, none failed" +
           ("" if r.returncode == 0 else ": " + (r.stdout + r.stderr)[-800:]))
    p = subprocess.run([gcc] + san + ["-I" + SRC_VIEW, "-o", fuzz_bin, os.path.join(ROOT, "tests/call_capture/fuzz_reader.c"),
                        os.path.join(SRC_VIEW, "reader.c")], capture_output=True, text=True)
    ok(p.returncode == 0, "fuzz build" + ("" if p.returncode == 0 else ": " + p.stderr[-600:]))
    if p.returncode == 0:
        for seed in (1, 2, 3):
            r = subprocess.run([fuzz_bin, "100000", str(seed)], capture_output=True, text=True, timeout=300)
            ok(r.returncode == 0, f"fuzz seed {seed}: {r.stdout.strip()}" + ("" if r.returncode == 0 else r.stderr[-800:]))


# --- 2. sandbox ----------------------------------------------------------------------------------------------------

def sandbox():
    print("2. the seccomp filters")
    with open(os.path.join(SRC_CAP, "sandbox.c"), "rb") as a, open(os.path.join(SRC_VIEW, "sandbox.c"), "rb") as b:
        same_c = a.read() == b.read()
    with open(os.path.join(SRC_CAP, "sandbox.h"), "rb") as a, open(os.path.join(SRC_VIEW, "sandbox.h"), "rb") as b:
        same_h = a.read() == b.read()
    ok(same_c and same_h, "the same sandbox.c/.h in both packages")
    for name, binary in (("capture", CAP), ("view", VIEW)):
        r = subprocess.run(LOADER + [binary, "--selftest-sandbox"], capture_output=True, text=True, timeout=10)
        try:
            j = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            j = {}
        ok(r.returncode == 0 and j.get("seccomp") is True, f"{name}: the filter installs ({r.stdout.strip()})")
        ok(all(j.get(f) == "EACCES" for f in ("AF_INET", "AF_INET6", "AF_PACKET", "AF_NETLINK")),
           f"{name}: socket() for AF_INET, AF_INET6, AF_PACKET, AF_NETLINK refused with EACCES")
        ok(j.get("AF_UNIX") == "ok", f"{name}: AF_UNIX allowed (the Wayland socket)")
        ok(j.get("io_uring") == "ENOSYS", f"{name}: io_uring refused (it could open sockets past the filter)")
    p = Proc([CAP, "--test-pattern", "336699"])
    wait_for(lambda: p.frames, 3)
    st = proc_status(p.p.pid)
    ok(st.get("Seccomp") == "2" and st.get("NoNewPrivs") == "1",
       f"a running capture is under its filter (Seccomp {st.get('Seccomp')}, NoNewPrivs {st.get('NoNewPrivs')})")
    wait_for(lambda: p.ev("sandbox"), 5)   # (stderr is read by its own thread: under load the event can trail the first frame)
    sb = p.ev("sandbox")
    ok(bool(sb) and sb[0].get("seccomp") is True, "the capture says so on stderr ({\"ev\":\"sandbox\"})")
    p.finish()


# --- 3. the gate ---------------------------------------------------------------------------------------------------

def gate():
    print("3. the indicator gate")
    nonce = "0123456789abcdef"
    p = Proc([CAP, "--test-pattern", "ff0000", "--gate"])
    time.sleep(1.0)
    ok(not p.ev("opened") and not p.frames, "nothing opened and no frame before the nonce")
    p.send((nonce + "\n").encode())
    wait_for(lambda: p.ev("gate"), 2)
    time.sleep(1.0)
    ok(p.ev("gate") and not p.ev("opened") and not p.frames, "the nonce alone opens nothing (waits for go)")
    t_go = time.monotonic()
    p.send(f"go {nonce}\n".encode())
    ok(wait_for(lambda: len(p.frames) >= 5, 3), "after 'go <nonce>': opened and frames flow")
    t_open = p.ev_time("opened")
    ok(t_open is not None and t_open >= t_go - 0.05, "the open came after the go")
    t_close = time.monotonic()
    rc = p.finish()
    ok(rc == 0 and p.ev("closed"), f"stdin closed: stops (exit {rc})")
    ok(time.monotonic() - t_close < 1.5, "and at once (%.2f s)" % (time.monotonic() - t_close))

    for label, lines, want in (("a wrong nonce in go", f"{nonce}\ngo fedcba9876543210\n", 4),
                               ("go without the nonce", f"{nonce}\ngo\n", 4),
                               ("a nonce that is not hex", "not-a-nonce!\ngo not-a-nonce!\n", 4),
                               ("something else than go", f"{nonce}\nyes {nonce}\n", 4)):
        q = Proc([CAP, "--test-pattern", "ff0000", "--gate"])
        q.send(lines.encode())
        rc = q.wait(5)
        q.finish()
        ok(rc == want and not q.ev("opened") and not q.frames, f"{label}: exit {rc}, nothing opened, no frame")
    q = Proc([CAP, "--test-pattern", "ff0000", "--gate"])
    q.send((nonce + "\n").encode())
    rc = q.finish()
    ok(rc == 4 and not q.ev("opened"), f"stdin closed before go: exit {rc}, nothing opened")
    q = Proc([CAP, "--test-pattern", "ff0000", "--gate", "--gate-timeout", "1"])
    q.send((nonce + "\n").encode())
    t0 = time.monotonic()
    rc = q.wait(5)
    q.finish()
    ok(rc == 4 and 0.8 < time.monotonic() - t0 < 3 and not q.ev("opened"),
       f"no go within the time: exit {rc} after %.1f s, nothing opened" % (time.monotonic() - t0))

    # --camera has the gate always: a plain file stands for the camera (never a real one); it must not be open
    fake = os.path.join(TMP, "video-fake")
    with open(fake, "wb") as f:
        f.write(b"\0" * 64)
    q = Proc([CAP, "--camera", fake])
    time.sleep(0.8)
    fds_before = open_fds(q.p.pid)
    ok(q.p.poll() is None and fake not in fds_before and not q.ev("opening"),
       "--camera: not opened before the nonce (not among the process's fds)")
    q.send((nonce + "\n").encode())
    time.sleep(0.8)
    ok(fake not in open_fds(q.p.pid) and not q.ev("opening"), "--camera: not opened after the nonce alone")
    q.send(f"go {nonce}\n".encode())
    rc = q.wait(5)
    q.finish()
    errs = [e.get("why") for e in q.ev("error")]
    ok(rc == 5 and q.ev("opening") and "not a camera" in errs and not q.frames,
       f"--camera: opened only after go, and a file that is not a camera refused (exit {rc}, {errs})")
    q = Proc([CAP, "--camera", fake])
    q.send(f"{nonce}\ngo 0000000000000000\n".encode())
    rc = q.wait(5)
    q.finish()
    ok(rc == 4 and not q.ev("opening"), f"--camera with a wrong go: exit {rc}, never opened")

    q = Proc([CAP, "--test-pattern", "00ff00"])
    wait_for(lambda: len(q.frames) >= 3, 3)
    t0 = time.monotonic()
    q.p.send_signal(signal.SIGTERM)
    rc = q.wait(3)
    q.finish()
    ok(rc == 0 and time.monotonic() - t0 < 1.0 and q.ev("closed"),
       f"SIGTERM: stops at once (exit {rc}, %.2f s)" % (time.monotonic() - t0))


# --- 4. frames -----------------------------------------------------------------------------------------------------

def frames():
    print("4. the frames of the test pattern")
    p = Proc([CAP, "--test-pattern", "3366cc"], keep_bodies=True)
    time.sleep(2.2)
    rc = p.finish()
    fr = [f for f in p.frames if f[3]]
    ok(rc == 0 and fr and all(f[1] == 640 and f[2] == 360 for f in fr), f"{len(fr)} frames, all 640x360 I420")
    if len(fr) > 10:
        span = fr[-1][0] - fr[1][0]
        fps = (len(fr) - 2) / span if span > 0 else 0
        ok(12 <= fps <= 17, "about 15 frames a second (%.1f)" % fps)
        y, u, v = rgb_to_yuv(0x33, 0x66, 0xcc)
        b = fr[3][4]
        ok(at(640, 360, b, 2, 2) == (y, u, v), f"the colour asked for (corner {at(640, 360, b, 2, 2)} = {(y, u, v)})")
        ok(fr[3][4] != fr[8][4], "the square moves")


# --- 5. headless sway ----------------------------------------------------------------------------------------------

def build_client(viewgen):
    out = os.path.join(TMP, "colour_client")
    p = subprocess.run([CCX, "--sysroot=" + SYSROOT, "-O1", "-D_GNU_SOURCE", "-I" + viewgen, "-o", out,
                        os.path.join(ROOT, "tests/call_capture/colour_client.c"),
                        os.path.join(viewgen, "xdg-shell-protocol.c"), "-lwayland-client"],
                       capture_output=True, text=True)
    ok(p.returncode == 0, "the test window (cross-built)" + ("" if p.returncode == 0 else ": " + p.stderr[-500:]))
    return out if p.returncode == 0 else None


def list_windows(env):
    r = subprocess.run(LOADER + [CAP, "--list-windows"], capture_output=True, text=True, env=env, timeout=10)
    out = []
    for line in r.stdout.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            out.append({"bad": line})
    return r.returncode, out


def win_id(env, app_id):
    _, ws = list_windows(env)
    for w in ws:
        if w.get("app_id") == app_id:
            return w.get("id")
    return None


def client(env, binary, colour, app_id, after=None):
    p = subprocess.Popen(LOADER + [binary, colour, app_id] + ([after] if after else []), env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    children.append(p)
    return p


def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def capture_for(env, spec, secs, extra=()):
    p = Proc([CAP, "--screen", spec] + list(extra), env=env, keep_bodies=True)
    time.sleep(secs)
    rc = p.finish()
    return p, rc


def grim_ppm(env, path):
    grim = os.path.join(TARGET, "usr/bin/grim")
    r = subprocess.run(LOADER + [grim, "-t", "ppm", path], env=env, capture_output=True, timeout=10)
    if r.returncode != 0:
        return None
    with open(path, "rb") as f:
        data = f.read()
    parts = data.split(b"\n", 3)
    w, h = map(int, parts[1].split())
    return w, h, parts[3]


def count_near(ppm, rgb, tol=14):
    w, h, px = ppm
    n = 0
    for i in range(0, w * h * 3, 3 * 7):
        if abs(px[i] - rgb[0]) <= tol and abs(px[i + 1] - rgb[1]) <= tol and abs(px[i + 2] - rgb[2]) <= tol:
            n += 1
    return n


def sway_cases():
    print("5. under a headless sway (the Buildroot target tree)")
    sway = os.path.join(TARGET, "usr/bin/sway")
    if not os.path.exists(sway):
        print("  skip: no sway in", TARGET)
        return
    rt = os.path.join(TMP, "rt")
    os.mkdir(rt, 0o700)
    cfg = os.path.join(TMP, "sway.cfg")
    # the red band as in etc/sway/config.d/60-osyr-screenrec.conf (invisible until asked), its swaybar through the
    # target tree's loader
    status, wrap = os.path.join(TMP, "band-status.sh"), os.path.join(TMP, "swaybar.sh")
    with open(status, "w") as f:
        f.write("#!/bin/sh\nwhile true; do echo 'Sharing'; sleep 1; done\n")
    with open(wrap, "w") as f:
        f.write("#!/bin/sh\nexec " + " ".join(LOADER) + " " + os.path.join(TARGET, "usr/bin/swaybar") + ' "$@"\n')
    os.chmod(status, 0o755)
    os.chmod(wrap, 0o755)
    with open(cfg, "w") as f:
        f.write("output HEADLESS-1 resolution 1280x720\ndefault_border none\nfocus_follows_mouse no\n"
                f"bar {{\n id osyr-rec\n position top\n mode invisible\n height 26\n swaybar_command {wrap}\n"
                f" status_command {status}\n colors {{\n  background #cc0000\n }}\n}}\n")
    env = dict(os.environ, XDG_RUNTIME_DIR=rt, WLR_BACKENDS="headless", WLR_RENDERER="pixman",
               WLR_LIBINPUT_NO_DEVICES="1", HOME=TMP)
    env.pop("WAYLAND_DISPLAY", None)
    env.pop("DISPLAY", None)
    log = open(os.path.join(TMP, "sway.log"), "wb")
    sw = subprocess.Popen(LOADER + [sway, "-c", cfg], env=env, stdout=log, stderr=log)
    children.append(sw)
    sock = []
    started = wait_for(lambda: sock or sock.extend(x for x in os.listdir(rt) if x.startswith("wayland-")
                                                   and not x.endswith(".lock")), 10)
    if not started or sw.poll() is not None:
        with open(os.path.join(TMP, "sway.log"), "rb") as f:
            tail = f.read()[-800:].decode("utf-8", "replace")
        ok(False, "headless sway did not start: " + tail)
        return
    print(f"  (sway runs: {sock[0]})")
    env["WAYLAND_DISPLAY"] = sock[0]
    cl = build_client(os.path.join(BUILD, "view"))
    if not cl:
        stop(sw)
        return
    try:
        _sway_body(env, cl)
        band_overlay(env, cl, rt, sw)
    finally:
        stop(sw)


def band_overlay(env, cl, rt, sw):
    """The red band above a fullscreen window: in "dock" mode a fullscreen window hides it, in "overlay" mode (what
    osyr-recbar asks while a call shares or has the camera on, osyr/screen.py bar) it is drawn above it."""
    import glob
    socks = glob.glob(os.path.join(rt, f"sway-ipc.*.{sw.pid}.sock")) or glob.glob(os.path.join(rt, "sway-ipc.*.sock"))
    if not socks:
        ok(False, "sway's IPC socket")
        return
    env = dict(env, SWAYSOCK=socks[0])
    msg = LOADER + [os.path.join(TARGET, "usr/bin/swaymsg")]
    g = client(env, cl, "00ff00", "test-full")
    wait_for(lambda: win_id(env, "test-full"), 5)
    subprocess.run(msg + ["[app_id=test-full]", "fullscreen", "enable"], env=env, capture_output=True, timeout=10)
    seen = {}
    for mode in ("dock", "overlay", "invisible"):
        r = subprocess.run(msg + ["bar", "osyr-rec", "mode", mode], env=env, capture_output=True, text=True, timeout=10)
        time.sleep(1.5)
        ppm = grim_ppm(env, os.path.join(TMP, f"band-{mode}.ppm"))
        if r.returncode != 0 or ppm is None:
            ok(False, f"band mode {mode}: swaymsg and grim ({r.stdout[-200:]})")
            continue
        w, _, px = ppm
        seen[mode] = count_near((w, 10, px[:w * 3 * 10]), (0xcc, 0, 0), 20)
    ok(seen.get("overlay", 0) > 500 and seen.get("dock", 1) == 0 and seen.get("invisible", 1) == 0,
       f"the band shows above a fullscreen window only in overlay mode (red samples at the top: {seen})")
    stop(g)


def _sway_body(env, cl):
    red = client(env, cl, "ff0000", "test-red", "osyr-secret")
    # red maps first, then green: sway tiles in mapping order (red on the left), which two clients started together
    # do not keep when the machine is busy
    wait_for(lambda: win_id(env, "test-red"), 10)
    green = client(env, cl, "00ff00", "test-green", "osyr-secret")
    ok(wait_for(lambda: win_id(env, "test-red") and win_id(env, "test-green"), 5), "two test windows mapped")
    time.sleep(0.5)
    rc, ws = list_windows(env)
    ok(rc == 0 and all({"id", "title", "app_id"} <= set(w) for w in ws) and len(ws) == 2,
       f"--list-windows: one JSON line per window with id, title, app_id ({ws})")
    rid, gid = win_id(env, "test-red"), win_id(env, "test-green")
    ok(rid and gid and rid != gid, "distinct identifiers")

    p, rc = capture_for(env, "window:" + rid, 2.2)
    fr = [f for f in p.frames if f[3]]
    ok(rc == 0 and 7 <= len(fr) <= 14, f"window share: {len(fr)} frames in 2.2 s (5 fps)")
    ry, ru, rv = rgb_to_yuv(255, 0, 0)
    if fr:
        s = fr[-1][3]
        ok(not s[3] and abs(s[0] - ry) < 6 and abs(s[2] - rv) < 8,
           f"window share: the red window, not black (Y {s[0]:.0f} V {s[2]:.0f}; {fr[-1][1]}x{fr[-1][2]})")
        ok(fr[-1][1] < 1280, "window share: only that window (narrower than the screen)")
    p, rc = capture_for(env, "window:" + gid, 1.2)
    fr = [f for f in p.frames if f[3]]
    gy, gu, gv = rgb_to_yuv(0, 255, 0)
    ok(fr and abs(fr[-1][3][0] - gy) < 6 and abs(fr[-1][3][1] - gu) < 8, "window share: the green window")

    for extra, proto in (((), "ext-image-copy-capture"), (("--screencopy",), "wlr-screencopy")):
        p, rc = capture_for(env, "output", 1.5, extra)
        fr = [f for f in p.frames if f[3]]
        opened = p.ev("opened")
        ok(rc == 0 and fr and opened and opened[0].get("protocol") == proto,
           f"whole screen through {proto}: {len(fr)} frames")
        if fr:
            t, w, h, s, body = fr[-1]
            left, right = at(w, h, body, w // 4, h // 2), at(w, h, body, 3 * w // 4, h // 2)
            ok((w, h) == (1280, 720) and not s[3], f"whole screen: 1280x720, not black")
            ok(abs(left[2] - rv) < 10 and abs(right[1] - gu) < 10,
               f"whole screen: red on the left, green on the right ({left}, {right})")

    # a whole-screen share while a window turns osyr-secret, then closes
    p = Proc([CAP, "--screen", "output"], env=env, keep_bodies=True)
    wait_for(lambda: len(p.frames) >= 3, 3)
    green.send_signal(signal.SIGUSR1)
    ok(wait_for(lambda: p.ev_time("private_window", on=True), 3), "an osyr-secret window mapped: private_window on")
    time.sleep(1.2)
    stop(green)
    ok(wait_for(lambda: p.ev_time("private_window", on=False), 3), "it closed: private_window off")
    time.sleep(1.5)
    p.finish()
    t_on, t_off = p.ev_time("private_window", on=True), p.ev_time("private_window", on=False)
    if t_on and t_off:
        during = [f for f in p.frames if f[3] and t_on + 0.25 < f[0] < t_off]
        after = [f for f in p.frames if f[3] and f[0] > t_off + 0.6]
        before = [f for f in p.frames if f[3] and f[0] < t_on - 0.25]
        ok(before and not any(f[3][3] for f in before), f"before: not black ({len(before)} frames)")
        ok(during and all(f[3][3] and set(f[4]) <= {16, 128} for f in during),
           f"while it was mapped: every frame entirely black ({len(during)} frames)")
        ok(after and not after[-1][3][3], f"after: the screen again ({len(after)} frames)")
        sent = [f for f in p.frames if f[3]]
        if len(sent) > 5:
            ok(4 <= (len(sent) - 1) / (sent[-1][0] - sent[0][0]) <= 6, "a fixed 5 fps throughout (repeats and black)")

    # a window share of a window that turns private, and of one that is private already
    blue = client(env, cl, "0000ff", "test-blue", "osyr-secret")
    ok(wait_for(lambda: win_id(env, "test-blue"), 5), "a third test window")
    bid = win_id(env, "test-blue")
    p = Proc([CAP, "--screen", "window:" + bid], env=env)
    wait_for(lambda: len(p.frames) >= 3, 3)
    blue.send_signal(signal.SIGUSR1)
    rc = p.wait(4)
    p.finish()
    ok(rc == 3 and "private window" in [e.get("why") for e in p.ev("error")],
       f"a shared window that turns osyr-secret ends the share (exit {rc})")
    ok(p.frames and p.frames[-1][3] and p.frames[-1][3][3], "and the last frame sent is black")
    rc2 = subprocess.run(LOADER + [CAP, "--screen", "window:" + bid], env=env, capture_output=True, stdin=subprocess.PIPE,
                         timeout=10).returncode
    ok(rc2 == 3, f"a window share of an osyr-secret window is refused (exit {rc2})")
    _, ws = list_windows(env)
    ok(all(w.get("app_id") != "osyr-secret" for w in ws), "--list-windows does not offer it")
    stop(blue)
    pw = client(env, cl, "ffffff", "test-pw", "falken-passwords")
    wait_for(lambda: win_id(env, "test-pw"), 5)
    pid_ = win_id(env, "test-pw")
    pw.send_signal(signal.SIGUSR1)
    time.sleep(0.5)
    rc2 = subprocess.run(LOADER + [CAP, "--screen", "window:" + str(pid_)], env=env, capture_output=True,
                         stdin=subprocess.PIPE, timeout=10).returncode
    ok(rc2 == 3, f"nor the password vault's (falken-passwords; exit {rc2})")
    stop(pw)
    rc2 = subprocess.run(LOADER + [CAP, "--screen", "window:no-such-window"], env=env, capture_output=True,
                         stdin=subprocess.PIPE, timeout=10).returncode
    ok(rc2 == 5, f"an unknown window: exit {rc2}")

    # a password shown in a terminal (`osyr passwords show`: a shown.<pid> marker): either share is black meanwhile
    mk = os.path.join(TMP, "pwmarkers")
    os.mkdir(mk, 0o700)
    marker = os.path.join(mk, f"shown.{os.getpid()}")
    for spec in ("output", "window:" + str(win_id(env, "test-red"))):
        p = Proc([CAP, "--screen", spec, "--private-markers", mk], env=env, keep_bodies=True)
        wait_for(lambda: len(p.frames) >= 3, 3)
        open(marker, "w").close()
        on = wait_for(lambda: p.ev_time("private_window", on=True), 3)
        time.sleep(1.0)
        os.unlink(marker)
        off = wait_for(lambda: p.ev_time("private_window", on=False), 3)
        time.sleep(1.2)
        p.finish()
        ok(on and off, f"{spec.split(':')[0]} share: a password shown in a terminal turns private_window on, then off")
        t_on, t_off = p.ev_time("private_window", on=True), p.ev_time("private_window", on=False)
        if t_on and t_off:
            during = [f for f in p.frames if f[3] and t_on + 0.25 < f[0] < t_off]
            after = [f for f in p.frames if f[3] and f[0] > t_off + 0.6]
            ok(during and all(f[3][3] for f in during) and after and not after[-1][3][3],
               f"{spec.split(':')[0]} share: black while it is shown, the picture again after ({len(during)}, {len(after)})")
    os.chmod(mk, 0)
    if not os.access(mk, os.R_OK):      # (root reads anyway: then this case says nothing)
        p, rc = capture_for(env, "output", 1.0, ("--private-markers", mk))
        ok(p.ev_time("private_window", on=True) and all(f[3][3] for f in p.frames if f[3]),
           "a markers folder that cannot be read: black (fail closed)")
    os.chmod(mk, 0o700)

    # the call's control window (app id osyr-call: the check code): never shared as a window, never offered, and it
    # does not black out a whole-screen share (it is open the whole call)
    ctl = client(env, cl, "ff00ff", "osyr-call")
    time.sleep(1.5)       # (not listed, so not waited for by its id)
    ppm = grim_ppm(env, os.path.join(TMP, "ctl.ppm"))
    ok(ppm is not None and count_near(ppm, (255, 0, 255), 20) > 1000, "the control window is on screen")
    _, ws = list_windows(env)
    ok(not any(w.get("app_id") == "osyr-call" for w in ws), "the call's control window is never offered for sharing")
    p, rc = capture_for(env, "output", 1.0)
    ok(not p.ev_time("private_window", on=True) and p.frames and not all(f[3][3] for f in p.frames if f[3]),
       "the call's control window does not black out a whole-screen share")
    stop(ctl)
    stop(red)
    time.sleep(0.3)

    # the viewer: VP8 decoded, both tiles drawn, a stopped one removed, its own window private, bad framing refused
    A, B = (0x33, 0x66, 0xcc), (0xee, 0x88, 0x22)
    fa = vt.vp8_frames(0x3366cc, 640, 360, n=15, key_every=15)
    fb = vt.vp8_frames(0xee8822, 1280, 720, n=5, fps=5, key_every=5)
    if not fa or not fb:
        ok(False, "ffmpeg with libvpx made the viewer's VP8 test streams")
        return
    v = Proc([VIEW, "--title", "Test call"], env=env, frames=False)
    for i in range(15):
        v.send(vt.record(1, fa[i][1]))
        if i < 5:
            v.send(vt.record(2, fb[i][1]))
        time.sleep(0.05)
    time.sleep(0.8)
    st = proc_status(v.p.pid)
    ok(v.p.poll() is None and st.get("Seccomp") == "2" and st.get("NoNewPrivs") == "1",
       "the viewer runs, under its filter")
    sb = v.ev("sandbox")
    ok(bool(sb) and sb[0].get("landlock", 0) >= 1, f"and under Landlock, once connected ({sb})")
    ppm = grim_ppm(env, os.path.join(TMP, "shot1.ppm"))
    if ppm is None:
        ok(False, "grim (the target's) took a picture of the screen")
    else:
        na, nb = count_near(ppm, A, 20), count_near(ppm, B, 20)
        ok(na > 1000 and nb > 1000, f"the viewer decodes and draws the camera tile and the screen tile ({na}, {nb} samples)")
    _, ws = list_windows(env)
    ok(not any(w.get("app_id") == "osyr-call-video" for w in ws), "the video window is never offered for sharing")
    p, rc = capture_for(env, "output", 1.0)
    ok(not p.ev_time("private_window", on=True) and p.frames and not all(f[3][3] for f in p.frames if f[3]),
       "the call's own video window does not black out a whole-screen share (it shows only what the call sends)")
    v.send(vt.record(2, b""))
    time.sleep(0.6)
    ppm = grim_ppm(env, os.path.join(TMP, "shot2.ppm"))
    if ppm:
        na, nb = count_near(ppm, A, 20), count_near(ppm, B, 20)
        ok(na > 1000 and nb == 0, f"a stop record removes the screen tile ({na}, {nb})")
    v.send(vt.record(1, os.urandom(3000)) + vt.record(1, b"\x50\x42\x00\x9d\x01\x2a\xff\x3f\xff\x3f" + bytes(100)))
    time.sleep(0.5)
    ok(v.p.poll() is None, "garbage frames are dropped, the window stays")
    v.send(b"\x01" + struct.pack("<I", (4 << 20) + 1))
    rc = v.wait(3)
    v.finish()
    ok(rc == 2, f"a record longer than 4 MiB: the viewer exits 2 ({rc})")
    for label, data in (("a short frame", vt.record(1, fa[0][1])[:-5]),
                        ("track 3", vt.record(3, b"abc")),
                        ("a short header", b"\x01\x02")):
        v = Proc([VIEW, "--title", "Test call"], env=env, frames=False)
        time.sleep(0.3)
        v.send(data)
        rc = v.finish(3)
        ok(rc == 2, f"{label}: exit 2 ({rc})")
    v = Proc([VIEW, "--title", "Test call"], env=env, frames=False)
    v.send(vt.record(1, fa[0][1]))
    rc = v.finish(3)
    ok(rc == 0, f"stdin closed after whole frames: exit 0 ({rc})")


def main():
    if not os.path.exists(CCX) or not os.path.exists(TARGET):
        print("skip: needs the Buildroot output (OSYR_BR_OUTPUT, default ~/osyr/build/output)")
        return 0
    try:
        if build():
            units()
            sandbox()
            gate()
            frames()
            sway_cases()
    finally:
        for c in children:
            if c.poll() is None:
                c.kill()
                c.wait()
        shutil.rmtree(TMP, ignore_errors=True)
    print("all passed" if not fails else f"{fails} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
