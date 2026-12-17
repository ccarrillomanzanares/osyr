"""OSYR wifi finder: what iwd sees while the known network is missing, and a short ladder of retries.

Why (17 Dec 2026, HP laptop with a Realtek RTL8723BE, and the same on 10 Dec): after a start iwd looked for the
known network for 4.5 minutes without finding it, although the radio heard the neighbours and one more scan found it
at once. The journal said nothing about what each scan saw, so card and router could not be told apart.

osyr-wififind.service runs this as its own account (osyr-wififind, in netdev: iwd's D-Bus policy lets root, wheel
and netdev talk to it), confined (no network, no files but its own /run folder). It does two things, only while a
known network with autoconnect exists, the wifi is on and iwd is not connected:

1. Trace: one JSON line in the journal (tag osyr-wififind) per look: seconds since the search began, the station's
   state, how many networks iwd lists, how many of them are not known, and for each known network whether it was
   seen and at what signal. No name of any network (the known ones are "known#1", "known#2"...): only counts.
   iwd's D-Bus API (3.12) gives no frequency or channel (Network has Name, Connected, Device, Type, KnownNetwork,
   ExtendedServiceSet; the BSS object only its Address), so there is none.
2. Ladder: after 30 s and 60 s without the network, ask iwd for a scan (Station.Scan; "busy" is fine); after 90 s
   switch the card off and on (Device.Powered false then true) and scan; then a scan every 60 s and at most one more
   reset per 10 minutes; at 15 minutes it stops and only traces every 5 minutes.

It never acts when the person turned wifi off (Powered false, or an rfkill block: that is how airplane mode and the
switch show), while a connection is being made (state connecting), without a known network or without autoconnect.
With a cable that has a default route it still scans but never resets the card. It writes /run/osyr-wififind/state.json
for `osyr net status` ("looking for X: not seen for N s"). Everything is read through busctl (JSON) and woken by
`gdbus monitor` (no wakeup while connected but a safety look every 10 minutes); the loop catches every error, traces
it and goes on, with a growing pause, so it never crash-loops.

Standard library only.
"""
import json
import os
import re
import select
import signal
import subprocess
import sys
import time

IWD = "net.connman.iwd"
BUSCTL = os.environ.get("OSYR_WIFIFIND_BUSCTL", "/usr/bin/busctl")
GDBUS = os.environ.get("OSYR_WIFIFIND_GDBUS", "/usr/bin/gdbus")
RUN_DIR = os.environ.get("OSYR_WIFIFIND_RUN", "/run/osyr-wififind")
ROOT = os.environ.get("OSYR_WIFIFIND_ROOT", "")      # prefix of /sys and /proc (the tests' made-up ones)
TAG = "osyr-wififind"

# Seconds. "scans" are the first two asks, "reset" the card's off and on, "every" the scan after that,
# "reset_gap" the least between two resets, "stop" the end of the ladder, "idle" the look every so often once it
# stopped, "safety" the look while connected or with nothing to look for (events normally wake it first).
LADDER = {"scans": (30, 60), "reset": 90, "every": 60, "reset_gap": 600, "stop": 900,
          "tick": 10, "idle": 300, "safety": 600, "absent": 30, "debounce": 1.5, "off_pause": 2, "up_wait": 15}
STATE_STALE = 1500          # a state file older than this (no tick for that long) is not believed
IDLE = ('iwd_absent', 'no_hardware', 'wifi_off', 'connected', 'no_known')


class IwdError(Exception):
    """iwd could not be asked: kind is absent, busy, error or bad (an answer that is not what iwd sends)."""

    def __init__(self, kind, text=""):
        super().__init__(f"{kind}: {text}"[:200])
        self.kind = kind


# --- iwd over busctl ---------------------------------------------------------------------------------------------

def unwrap(v):
    """Strips the {"type", "data"} layers of busctl's JSON."""
    if isinstance(v, dict) and set(v) == {"type", "data"}:
        return unwrap(v["data"])
    if isinstance(v, dict):
        return {k: unwrap(x) for k, x in v.items()}
    if isinstance(v, list):
        return [unwrap(x) for x in v]
    return v


class Client:
    """The questions the service asks iwd. A test double has the same four methods."""

    def __init__(self, busctl=None, timeout=10):
        self.busctl = busctl or BUSCTL
        self.timeout = timeout

    def _call(self, *args):
        try:
            p = subprocess.run([self.busctl, "--system", "--json=short", "--", *args], capture_output=True,
                               text=True, timeout=self.timeout, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired, UnicodeError, ValueError) as e:
            raise IwdError("error", type(e).__name__)
        if p.returncode != 0:
            err = (p.stderr or "")[:200]
            if re.search(r"ServiceUnknown|not provided|NameHasNoOwner|not activatable|No such file", err):
                raise IwdError("absent", err)
            if re.search(r"\bBusy\b|InProgress", err):
                raise IwdError("busy", err)
            raise IwdError("error", err)
        try:
            return unwrap(json.loads(p.stdout)) if p.stdout.strip() else {}
        except ValueError:
            raise IwdError("bad", "not JSON")

    def snapshot(self):
        """What iwd shows now, or raises IwdError:
        {"device": path|None, "powered": bool, "state": str, "scanning": bool, "total": int, "others": int,
         "known": [{"id": "known#1", "autoconnect": bool, "seen": bool, "signal": dBm|None}]}"""
        r = self._call("call", IWD, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
        objs = r[0] if isinstance(r, list) and r else None
        if not isinstance(objs, dict):
            raise IwdError("bad", "no objects")
        dev_path, dev, station = None, None, {}
        for path, ifaces in sorted(objs.items()):
            if not isinstance(ifaces, dict) or not isinstance(ifaces.get(IWD + ".Device"), dict):
                continue
            st = ifaces.get(IWD + ".Station")
            st = st if isinstance(st, dict) else {}
            if dev_path is None or (st and not station):      # the first device, a station before any other
                dev_path, dev, station = path, ifaces[IWD + ".Device"], st
        snap = {"device": dev_path, "powered": bool(dev and dev.get("Powered")), "state": str(station.get("State", "")),
                "scanning": bool(station.get("Scanning")), "total": 0, "others": 0, "known": []}
        if dev_path is None:
            return snap
        known = []
        for path, ifaces in objs.items():
            kn = ifaces.get(IWD + ".KnownNetwork") if isinstance(ifaces, dict) else None
            if isinstance(kn, dict):
                known.append((str(kn.get("Name", "")), path, kn.get("AutoConnect") is not False))
        known.sort()       # (by name: "known#1" is the same network from one look to the next)
        ordered = None
        if station:
            try:
                r = self._call("call", IWD, dev_path, IWD + ".Station", "GetOrderedNetworks")
                ordered = {}
                for item in (r[0] if isinstance(r, list) and r and isinstance(r[0], list) else []):
                    if isinstance(item, list) and len(item) == 2 and isinstance(item[0], str) \
                            and isinstance(item[1], (int, float)):
                        ordered[item[0]] = round(item[1] / 100)
            except IwdError as e:
                if e.kind == "absent":
                    raise
        if ordered is None:       # no station (card off) or the list could not be read: the network objects there are
            ordered = {p: None for p, i in objs.items() if isinstance(i, dict) and isinstance(i.get(IWD + ".Network"), dict)
                       and i[IWD + ".Network"].get("Device") == dev_path} if station else {}
        seen = {}
        others = 0
        for p, sig in ordered.items():
            net = (objs.get(p) or {}).get(IWD + ".Network") if isinstance(objs.get(p), dict) else None
            kpath = net.get("KnownNetwork") if isinstance(net, dict) else None
            if isinstance(kpath, str) and kpath:
                seen[kpath] = sig
            else:
                others += 1
        snap["total"] = len(ordered)
        snap["others"] = others
        snap["known"] = [{"id": f"known#{i}", "autoconnect": ac, "seen": kp in seen, "signal": seen.get(kp)}
                         for i, (_, kp, ac) in enumerate(known, 1)]
        return snap

    def scan(self, device):
        """'ok', or 'busy' (iwd is scanning already: as good as ours). Anything else raises IwdError."""
        try:
            self._call("call", IWD, device, IWD + ".Station", "Scan")
        except IwdError as e:
            if e.kind == "busy":
                return "busy"
            raise
        return "ok"

    def set_powered(self, device, on):
        self._call("set-property", IWD, device, IWD + ".Device", "Powered", "b", "true" if on else "false")


# --- what is around iwd: the cable, rfkill ------------------------------------------------------------------------

def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def wired_up(root=None):
    """True when a cable's interface has carrier and the default route goes out through it."""
    root = ROOT if root is None else root
    for line in _read(f"{root}/proc/net/route").splitlines()[1:]:
        f = line.split()
        if len(f) < 4 or f[1] != "00000000":
            continue
        try:
            up = int(f[3], 16) & 1
        except ValueError:
            continue
        base = f"{root}/sys/class/net/{f[0]}"
        if up and os.path.exists(base + "/device") and not os.path.exists(base + "/wireless") \
                and _read(base + "/carrier") == "1":
            return True
    return False


def rfkill_blocked(root=None):
    """True when a wifi switch (rfkill type wlan) is blocked, by software (airplane mode, a key) or by hardware."""
    root = ROOT if root is None else root
    base = f"{root}/sys/class/rfkill"
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return False
    return any(_read(f"{base}/{n}/type") == "wlan" and (_read(f"{base}/{n}/soft") == "1" or _read(f"{base}/{n}/hard") == "1")
               for n in names)


# --- the ladder (no I/O: now and what iwd shows go in, what to do comes out) --------------------------------------

class Ladder:
    def __init__(self, cfg=None):
        self.cfg = dict(LADDER, **(cfg or {}))
        self.reset()

    def reset(self):
        self.start = None
        self.done = set()
        self.last_scan = None
        self.last_reset = None
        self.scans = self.resets = 0

    @staticmethod
    def blocker(snap, blocked):
        """Why there is nothing to look for (None: iwd is looking for a known network and has not found one)."""
        if snap is None:
            return "iwd_absent"
        if snap["device"] is None:
            return "no_hardware"
        if not snap["powered"] or blocked:
            return "wifi_off"
        if snap["state"] == "connected":
            return "connected"
        if not any(k["autoconnect"] for k in snap["known"]):
            return "no_known"
        if snap["state"] != "disconnected":
            return "state_" + (snap["state"] or "unknown")      # connecting: someone is joining by hand, or iwd is
        return None

    def step(self, now, snap, blocked=False, wired=False):
        """([("scan"|"reset", reason)...], why, t): why is the blocker or "seen", "stopped", "waiting", "scan..."."""
        c = self.cfg
        why = self.blocker(snap, blocked)
        if why in IDLE:
            self.reset()
            return [], why, None
        if why:                       # connecting and the like: keep the clock, do nothing
            return [], why, None if self.start is None else now - self.start
        if self.start is None:
            self.start = now
        t = now - self.start
        if any(k["seen"] for k in snap["known"] if k["autoconnect"]):
            return [], "seen", t       # iwd has it in its list: joining is its job
        if t >= c["stop"]:
            return [], "stopped", t
        acts = []
        due = [x for x in c["scans"] if x not in self.done and t >= x]
        if due:
            self.done.update(due)
            acts.append(("scan", f"{max(due)}s"))
        elif t >= c["reset"]:
            want = self.last_reset is None or now - self.last_reset >= c["reset_gap"]
            if want and not wired:
                acts += [("reset", "no_network_after_%ds" % c["reset"] if self.last_reset is None else "reset_gap"),
                         ("scan", "after_reset")]
            elif self.last_scan is None or now - self.last_scan >= c["every"]:
                acts.append(("scan", "wired_no_reset" if want else "every_%ds" % c["every"]))
        for kind, _ in acts:
            if kind == "scan":
                self.last_scan, self.scans = now, self.scans + 1
            else:
                self.last_reset, self.resets = now, self.resets + 1
        return acts, ("waiting" if not acts else acts[0][0]), t

    def next_wake(self, now, why):
        """Seconds until it has to look again whatever happens (events wake it sooner)."""
        c = self.cfg
        if why == "iwd_absent":
            return c["absent"]
        if why in IDLE:
            return c["safety"]
        if why == "stopped":
            return c["idle"]
        t = c["tick"]
        if self.start is not None:
            ahead = [self.start + x - now for x in (*c["scans"], c["reset"], c["stop"]) if self.start + x - now > 0]
            if ahead:
                t = min(t, max(1, min(ahead)))
        return t


# --- the service -----------------------------------------------------------------------------------------------

class Clock:
    @staticmethod
    def mono():
        return time.monotonic()

    @staticmethod
    def boot():
        try:
            return time.clock_gettime(time.CLOCK_BOOTTIME)
        except (AttributeError, OSError):
            return time.monotonic()

    @staticmethod
    def wall():
        return time.time()

    @staticmethod
    def sleep(s):
        time.sleep(s)


class Monitor:
    """Blocks until iwd says something (`gdbus monitor` on iwd's name) or the time is up. gdbus is only the alarm:
    what happened is read again through the client."""

    def __init__(self, argv=None, respawn=30):
        self.argv = argv or [GDBUS, "monitor", "--system", "--dest", IWD]
        self.respawn = respawn
        self.p = None
        self.next_try = 0

    def _start(self):
        if self.p is not None or time.monotonic() < self.next_try:
            return
        self.next_try = time.monotonic() + self.respawn
        try:
            self.p = subprocess.Popen(self.argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, close_fds=True)
            os.set_blocking(self.p.stdout.fileno(), False)
        except OSError:
            self.p = None

    def wait(self, timeout):
        """True if iwd signalled (or the monitor ended), False on the timeout."""
        self._start()
        if self.p is None:
            time.sleep(min(timeout, self.respawn))      # no alarm to wait on: look every so often instead
            return False
        end = time.monotonic() + timeout
        fd = self.p.stdout.fileno()
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return False
            try:
                ready = select.select([fd], [], [], left)[0]
            except (OSError, ValueError):
                self.close()
                return True
            if not ready:
                return False
            try:
                data = os.read(fd, 65536)
            except BlockingIOError:
                continue
            except OSError:
                data = b""
            if not data:          # gdbus ended: iwd is gone, or never was
                self.close()
                return True
            return True

    def close(self):
        p, self.p = self.p, None
        if p is not None:
            try:
                p.kill()
                p.wait(timeout=5)
            except (OSError, subprocess.SubprocessError):
                pass
            try:
                p.stdout.close()
            except OSError:
                pass


class Service:
    def __init__(self, client=None, monitor=None, clock=None, out=None, run_dir=None, cfg=None, probe=None):
        self.client = client or Client()
        self.monitor = monitor or Monitor()
        self.clock = clock or Clock()
        self.out = out or (lambda line: print(line, flush=True))
        self.run_dir = RUN_DIR if run_dir is None else run_dir
        self.ladder = Ladder(cfg)
        self.probe = probe or (lambda: (wired_up(), rfkill_blocked()))
        self.errors = 0
        self.last_trace = None
        self.last_key = None
        self.last_why = None
        self.last = (None, None)           # (mono, boot) of the last tick
        self.stop = False
        self._state_key = None

    # -- tracing
    def trace(self, ev, **f):
        try:
            self.out(json.dumps({"ev": ev, **f}, separators=(",", ":"), sort_keys=True))
        except (OSError, ValueError, TypeError):
            pass

    def write_state(self, d):
        try:
            os.makedirs(self.run_dir, exist_ok=True)
            tmp = os.path.join(self.run_dir, ".state.tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
            with os.fdopen(fd, "w") as f:
                json.dump(d, f)
            os.replace(tmp, os.path.join(self.run_dir, "state.json"))
        except OSError:
            pass

    def marker(self):
        return os.path.join(self.run_dir, "powering-off")

    # -- one look
    def tick(self):
        """One look at iwd and what it needs. Returns the seconds it may sleep. Never raises: an error is traced."""
        now = self.clock.mono()
        try:
            return self._tick(now)
        except Exception as e:                       # (a bug or an odd answer must never end the service)
            self.errors += 1
            self.trace("error", kind=type(e).__name__, n=self.errors)
            return min(300, 10 * 2 ** min(self.errors, 5))

    def _tick(self, now):
        wall = self.clock.wall()
        boot = self.clock.boot()
        if self.last[0] is not None:
            gap = (boot - self.last[1]) - (now - self.last[0])      # time that passed while the computer slept
            if gap > 5:
                self.ladder.reset()
                self.last_key = self.last_why = None
                self.trace("resume", slept=int(gap))
        self.last = (now, boot)
        snap = None
        try:
            snap = self.client.snapshot()
            self.errors = 0
        except IwdError as e:
            if e.kind != "absent":
                self.errors += 1
                self.trace("error", kind=e.kind, n=self.errors)
                return min(300, 10 * 2 ** min(self.errors, 5))
        wired, blocked = self.probe()
        if snap is not None and self.recover(snap):
            return 1
        ep = (self.ladder.start, self.ladder.scans, self.ladder.resets)
        acts, why, t = self.ladder.step(now, snap, blocked, wired)
        if why == "connected" and ep[0] is not None:
            self.trace("found", after=int(now - ep[0]), scans=ep[1], resets=ep[2])
        results = [(kind, reason, self.act(kind, snap)) for kind, reason in acts]
        if why in IDLE or t is None:
            self.idle_trace(why, snap, wired, blocked)
        else:
            self.look(now, why, t, snap, wired, results)
        self.state_file(wall, why, t, snap)
        self.last_why = why
        return self.ladder.next_wake(now, why)

    def idle_trace(self, why, snap, wired, blocked):
        if why != self.last_why:
            self.trace("idle", why=why, state=(snap or {}).get("state"), wired=wired, blocked=blocked)

    def look(self, now, why, t, snap, wired, results):
        key = (snap["state"], snap["scanning"], snap["total"], snap["others"],
               tuple((k["seen"], k["signal"]) for k in snap["known"]), why, tuple(r[:2] for r in results))
        gap = self.ladder.cfg["idle"] if why == "stopped" else self.ladder.cfg["tick"]
        if not results and key == self.last_key and self.last_trace is not None and now - self.last_trace < gap:
            return
        self.last_key, self.last_trace = key, now
        rec = {"t": int(t), "state": snap["state"], "scanning": snap["scanning"], "nets": snap["total"],
               "others": snap["others"], "wired": wired, "why": why,
               "known": [{k: v for k, v in (("id", n["id"]), ("seen", n["seen"]), ("dbm", n["signal"])) if v is not None}
                         for n in snap["known"]]}
        if results:
            rec["acts"] = [{"do": k, "why": r, "res": res} for k, r, res in results]
        self.trace("look", **rec)

    def state_file(self, wall, why, t, snap):
        d = {"v": 1, "t": int(wall), "looking": t is not None, "why": why}
        if t is not None and snap is not None:
            d.update({"since": int(wall - t), "seen": any(k["seen"] for k in snap["known"] if k["autoconnect"]),
                      "others": snap["others"], "nets": snap["total"], "stopped": why == "stopped",
                      "known": sum(1 for k in snap["known"] if k["autoconnect"])})
        key = json.dumps({k: v for k, v in d.items() if k != "t"}, sort_keys=True)
        if t is None and key == self._state_key:
            return                      # nothing new while idle: no write
        self._state_key = key
        self.write_state(d)

    # -- what it does
    def act(self, kind, snap):
        dev = snap["device"]
        try:
            if kind == "scan":
                return self.client.scan(dev)
            return self.reset_card(dev)
        except IwdError as e:
            return "failed_" + e.kind

    def reset_card(self, dev):
        """Card off and on (iwd's Device.Powered). A marker file says it was us who switched it off, so that a
        crash in between never leaves the wifi off as if the person had done it."""
        try:
            open(self.marker(), "w").close()
        except OSError:
            pass
        try:
            self.client.set_powered(dev, False)
            self.clock.sleep(self.ladder.cfg["off_pause"])
        finally:
            try:
                self.client.set_powered(dev, True)
            finally:
                try:
                    os.unlink(self.marker())
                except OSError:
                    pass
        end = self.clock.mono() + self.ladder.cfg["up_wait"]
        while self.clock.mono() < end:
            try:
                s = self.client.snapshot()
                if s["device"] == dev and s["powered"] and s["state"]:
                    return "ok"
            except IwdError:
                pass
            self.clock.sleep(0.5)
        return "no_station"

    def recover(self, snap):
        """A reset that a crash cut short left the card off by us (marker), not by the person: switch it on.
        True when it did something (look again soon)."""
        if not os.path.exists(self.marker()):
            return False
        try:
            if snap["device"] and not snap["powered"]:
                self.client.set_powered(snap["device"], True)
                self.trace("recovered", what="powered_on")
        except IwdError as e:
            self.trace("error", kind=e.kind, where="recover")
        try:
            os.unlink(self.marker())
        except OSError:
            pass
        return True

    # -- the loop
    def run(self, max_ticks=None):
        self.trace("start", ladder=[*self.ladder.cfg["scans"], self.ladder.cfg["reset"], self.ladder.cfg["stop"]],
                   freq="not in iwd's D-Bus API")
        n = 0
        while not self.stop and (max_ticks is None or n < max_ticks):
            n += 1
            sleep = self.tick()
            began = self.clock.mono()
            self.monitor.wait(sleep)
            spare = self.ladder.cfg["debounce"] - (self.clock.mono() - began)
            if spare > 0 and not self.stop:
                self.clock.sleep(spare)         # a burst of signals is one look
        self.monitor.close()


# --- osyr net status ---------------------------------------------------------------------------------------------

def read_state(path=None, now=None):
    """The service's last word if it is recent and says it is looking, else None."""
    path = path or os.path.join(RUN_DIR, "state.json")
    try:
        with open(path) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    now = time.time() if now is None else now
    if not isinstance(d, dict) or not d.get("looking") or not isinstance(d.get("since"), (int, float)) \
            or not isinstance(d.get("t"), (int, float)):
        return None
    if now - d["t"] > STATE_STALE:       # (t: the wall clock of its last look)
        return None
    return d


def describe(state, names, now=None):
    """'Looking for "HomeNet": not seen for 270 s (4 other networks heard).' (names: the known networks with
    autoconnect, from iwd's own objects: the service's file carries none) or None."""
    if not state:
        return None
    now = time.time() if now is None else now
    secs = max(0, int(now - state["since"]))
    names = [n for n in names if isinstance(n, str) and n]
    what = f'"{names[0]}"' if len(names) == 1 else "the saved wifi networks"
    n = state.get("others", 0)
    heard = f"{n} other network{'s' if n != 1 else ''} heard"
    if state.get("seen"):
        text = f"Looking for {what}: heard it, iwd should join it now ({heard})."
    else:
        text = f"Looking for {what}: not seen for {secs} s ({heard})."
    if state.get("stopped"):
        text += " OSYR stopped asking for new scans after 15 minutes."
    return text


def main():
    svc = Service()

    def bye(*_):
        svc.stop = True
        raise SystemExit(0)           # (the card's off-and-on finishes in its finally)

    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    try:
        svc.run()
    finally:
        svc.monitor.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
