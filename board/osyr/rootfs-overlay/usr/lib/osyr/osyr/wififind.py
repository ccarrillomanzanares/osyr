"""OSYR wifi finder: what iwd sees while the known network is missing, and a short ladder of retries.

Why (17 Dec 2026, HP laptop with a Realtek RTL8723BE, and the same on 10 Dec): after a start iwd looked for the
known network for 4.5 minutes without finding it, although the radio heard the neighbours and one more scan found it
at once. The journal said nothing about what each scan saw, so card and router could not be told apart.

osyr-wififind.service runs this as its own account (osyr-wififind, not in netdev: a D-Bus policy file,
etc/dbus-1/system.d/osyr-wififind.conf, lets it call only what is used here), confined (no network, no files but its
own /run folder). It does two things, only while a known network with autoconnect exists, the wifi is on and iwd is
not connected:

1. Trace: one JSON line in the journal (tag osyr-wififind) per look: seconds since the search began, the station's
   state, how many networks iwd lists, how many of them are not known, and for each known network whether it was
   seen and at what signal. No name of any network (the known ones are "known#1", "known#2"...): only counts.
   iwd's D-Bus API (3.12) gives no frequency or channel (Network has Name, Connected, Device, Type, KnownNetwork,
   ExtendedServiceSet; the BSS object only its Address), so there is none. A line is written when something that
   matters changes (state, seen or not, an action, a signal change of 6 dB or more) and otherwise every 10 s for the
   first 2 minutes, every 30 s until the ladder stops, every 5 minutes after that.
2. Ladder: after 30 s and 60 s without the network, ask iwd for a scan (Station.Scan; "in progress" is fine); after 90 s
   switch the card off and on (Device.Powered false then true) and scan; then a scan every 60 s and at most one more
   reset per 10 minutes; at 15 minutes it stops and only traces.

It never acts when the person turned wifi off (Powered false, or an rfkill block of that card: that is how airplane mode
and the switch show), while a connection is being made (state connecting), without a known network or without
autoconnect. It never resets the card:
- in a search where it saw state "disconnecting" (a person's Disconnect: iwd then turns autoconnect off for that
  station, and Powered false then true would recreate the station with autoconnect on, undoing it; a D-Bus scan does
  not re-arm it, but there is nothing to scan for either, so it does nothing at all in such a search),
- while an iwctl process, or a busctl that is not ours and talks to iwd, runs (a person joining by hand, or
  `osyr net wifi connect/scan`: the station is still "disconnected" then; the person cannot write into this
  service's /run folder, and iwd's own scans also set Scanning, so the process list is the sign that can be told) and
  for 5 minutes after one was seen or after a "connecting" ended,
- while a cable, or another wifi card, is connected with a default route.
It writes /run/osyr-wififind/state.json for `osyr net status` ("looking for X: not seen for N s").
Everything is read through busctl (JSON) and woken by `gdbus monitor`: while connected it sleeps until iwd signals a
change (plus a safety look every 10 minutes); in a long search that goes nowhere (the 15 minutes over, or the network
heard for 2 minutes without iwd joining it) it looks at most every 2 minutes. It asks the bus first whether iwd has an
owner, so it never starts iwd. The loop catches every error, traces it and goes on, with a growing pause, so it never
crash-loops.

Standard library only.
"""
import json
import math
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
# stopped, "safety" the look while connected or with nothing to look for (events normally wake it first), "slow_gap"
# the least between two looks in a search that goes nowhere (stopped, or the network seen for "seen_slow" s without
# iwd joining it), "hand_hold" how long after a person's own wifi action it does not reset the card, "recover" how
# long a switched-off card is still believed to be our doing, "quiet" the trace interval before "trace_30"/"stop".
LADDER = {"scans": (30, 60), "reset": 90, "every": 60, "reset_gap": 600, "stop": 900,
          "tick": 10, "idle": 300, "safety": 600, "absent": 30, "debounce": 1.5, "off_pause": 2, "up_wait": 15,
          "slow_gap": 120, "seen_slow": 120, "hand_hold": 300, "recover": 120, "trace_fast": 120, "trace_mid": 30,
          "dbm_step": 6}
STATE_STALE = 1500          # a state file older than this (no tick for that long) is not believed
STATE_MAX = 8192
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


# What busctl prints for iwd's errors (iwd's dbus.c: net.connman.iwd.InProgress "Operation already in progress",
# NotAvailable "Operation not available"...), and for a bus with no iwd on it
BUSY = re.compile(r"in progress|InProgress|\bBusy\b", re.I)
ABSENT = re.compile(r"ServiceUnknown|not provided|NameHasNoOwner|not activatable|No such file|not been activated", re.I)


class Client:
    """The questions the service asks iwd. A test double has the method snapshot() (one card), scan, set_powered."""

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
            if ABSENT.search(err):
                raise IwdError("absent", err)
            if BUSY.search(err):
                raise IwdError("busy", err)
            raise IwdError("error", err)
        try:
            return unwrap(json.loads(p.stdout)) if p.stdout.strip() else {}
        except ValueError:
            raise IwdError("bad", "not JSON")

    def _owned(self):
        """The bus has an owner for iwd's name (a call to a name nobody owns would start iwd, if it is activatable)."""
        r = self._call("call", "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                       "s", IWD)
        if r != [True]:
            raise IwdError("absent", "no owner")

    def snapshots(self):
        """What iwd shows now, one entry per station-capable card (at least one: a "no device" entry), or raises
        IwdError. An entry: {"device": path|None, "name": ifname, "powered": bool, "state": str, "scanning": bool,
        "total": int, "others": int, "known": [{"id": "known#1", "autoconnect": bool, "seen": bool, "signal": dBm|None}]}"""
        self._owned()
        r = self._call("call", IWD, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
        objs = r[0] if isinstance(r, list) and r else None
        if not isinstance(objs, dict):
            raise IwdError("bad", "no objects")
        known = []
        for path, ifaces in objs.items():
            kn = ifaces.get(IWD + ".KnownNetwork") if isinstance(ifaces, dict) else None
            if isinstance(kn, dict):
                known.append((str(kn.get("Name", "")), path, kn.get("AutoConnect") is not False))
        known.sort()       # (by name: "known#1" is the same network from one look to the next)
        out = []
        for path, ifaces in sorted(objs.items()):
            dev = ifaces.get(IWD + ".Device") if isinstance(ifaces, dict) else None
            if not isinstance(dev, dict) or dev.get("Mode") in ("ap", "ad-hoc"):
                continue
            st = ifaces.get(IWD + ".Station")
            st = st if isinstance(st, dict) else {}
            snap = {"device": path, "name": str(dev.get("Name", ""))[:16], "powered": bool(dev.get("Powered")),
                    "state": str(st.get("State", "")), "scanning": bool(st.get("Scanning")), "total": 0, "others": 0,
                    "known": []}
            ordered = None
            if st:
                try:
                    r = self._call("call", IWD, path, IWD + ".Station", "GetOrderedNetworks")
                    ordered = {}
                    for item in (r[0] if isinstance(r, list) and r and isinstance(r[0], list) else []):
                        if isinstance(item, list) and len(item) == 2 and isinstance(item[0], str) \
                                and isinstance(item[1], (int, float)) and not isinstance(item[1], bool):
                            ordered[item[0]] = round(item[1] / 100)
                except IwdError as e:
                    if e.kind == "absent":
                        raise
            if ordered is None:     # no station (card off) or the list could not be read: the network objects there are
                ordered = {p: None for p, i in objs.items() if isinstance(i, dict) and isinstance(i.get(IWD + ".Network"), dict)
                           and i[IWD + ".Network"].get("Device") == path} if st else {}
            seen = {}
            others = 0
            for p, sig in ordered.items():
                net = objs.get(p, {}).get(IWD + ".Network") if isinstance(objs.get(p), dict) else None
                kpath = net.get("KnownNetwork") if isinstance(net, dict) else None
                if isinstance(kpath, str) and kpath:
                    seen[kpath] = sig
                else:
                    others += 1
            snap["total"], snap["others"] = len(ordered), others
            snap["known"] = [{"id": f"known#{i}", "autoconnect": ac, "seen": kp in seen, "signal": seen.get(kp)}
                             for i, (_, kp, ac) in enumerate(known, 1)]
            out.append(snap)
        if not out:
            out.append({"device": None, "name": "", "powered": False, "state": "", "scanning": False, "total": 0,
                        "others": 0, "known": []})
        return out

    def snapshot(self):
        return self.snapshots()[0]

    def scan(self, device):
        """'ok', or 'busy' (iwd is scanning already: as good as ours). Anything else raises IwdError."""
        self._owned()
        try:
            self._call("call", IWD, device, IWD + ".Station", "Scan")
        except IwdError as e:
            if e.kind == "busy":
                return "busy"
            raise
        return "ok"

    def set_powered(self, device, on):
        self._owned()
        self._call("set-property", IWD, device, IWD + ".Device", "Powered", "b", "true" if on else "false")


# --- what is around iwd: the cable, rfkill, a person's own wifi commands ----------------------------------------------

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


def rfkill_blocked(root=None, ifname=None):
    """True when a wifi switch (rfkill type wlan) is blocked, by software (airplane mode, a key) or by hardware. With
    the card's interface name, only that card's switch (rfkill's name is its phy, /sys/class/net/<if>/phy80211) when
    sysfs says which one; otherwise any wifi switch."""
    root = ROOT if root is None else root
    base = f"{root}/sys/class/rfkill"
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return False
    phy = None
    if ifname and re.fullmatch(r"[\w.:-]{1,16}", ifname):
        try:
            phy = os.path.basename(os.readlink(f"{root}/sys/class/net/{ifname}/phy80211"))
        except OSError:
            phy = None
    for n in names:
        if _read(f"{base}/{n}/type") != "wlan":
            continue
        if phy and _read(f"{base}/{n}/name") not in ("", phy):
            continue
        if _read(f"{base}/{n}/soft") == "1" or _read(f"{base}/{n}/hard") == "1":
            return True
    return False


# What a person's wifi work looks like in the process list (read from osyr/net.py): `iwctl` (its passphrase prompt, run
# as "iwctl" or "iwctl --dont-ask station X connect Y") and a busctl that asks iwd to scan, disconnect or connect:
# `busctl --system --json=short -- call net.connman.iwd <path> net.connman.iwd.Station Scan` (osyr net wifi scan|connect).
# The busctl of `osyr net status` only reads (GetManagedObjects, GetOrderedNetworks): that is not a hand join.
HAND_MEMBERS = (b"Scan", b"Disconnect", b"Connect", b"ConnectHiddenNetwork")


def others_visible(root=None):
    """True when other accounts' processes can be seen: pid 1 is listed and has a readable name. (hidepid on /proc, or
    ProtectProc=invisible in the unit, would hide them and foreign_wifi_activity would never fire.)"""
    root = ROOT if root is None else root
    return os.path.isdir(f"{root}/proc/1") and _read(f"{root}/proc/1/comm") != ""


def foreign_wifi_activity(root=None, own=None):
    """True while a person (or `osyr net wifi connect|scan`) is working on the wifi: an iwctl process, or a busctl that
    is not our child and asks iwd to scan, disconnect or connect. (The station is still "disconnected" during iwctl's
    password prompt, and iwd's own scans set Scanning too, so this is the sign that can be told. Needs /proc as it is:
    no hidepid, no ProtectProc=invisible; others_visible() says whether it can see.)"""
    root = ROOT if root is None else root
    own = os.getpid() if own is None else own
    try:
        pids = [p for p in os.listdir(f"{root}/proc") if p.isdigit()]
    except OSError:
        return False
    for p in pids:
        if int(p) == own:
            continue
        comm = _read(f"{root}/proc/{p}/comm")
        if comm == "iwctl":
            return True
        if comm == "busctl":
            try:
                with open(f"{root}/proc/{p}/cmdline", "rb") as f:
                    args = f.read(4096).split(b"\0")
                with open(f"{root}/proc/{p}/stat") as f:
                    ppid = int(f.read().rsplit(")", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                continue
            if b"net.connman.iwd" in args and ppid != own and any(a in HAND_MEMBERS for a in args):
                return True
    return False


# --- the ladder (no I/O: now and what iwd shows go in, what to do comes out) --------------------------------------

class Ladder:
    def __init__(self, cfg=None):
        self.cfg = dict(LADDER, **(cfg or {}))
        self.person_off = False       # survives reset(): a person's Disconnect lasts until connected or wifi off/on
        self.last_hand = None
        self.prev_state = None
        self.reset()

    def reset(self):
        self.start = None
        self.done = set()
        self.last_scan = None
        self.last_reset = None
        self.scans = self.resets = 0
        self.seen_since = None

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

    def slow(self, now):
        """A search that goes nowhere: stopped, or the network seen for a while without iwd joining it."""
        if self.start is None:
            return False
        return self.person_off or now - self.start >= self.cfg["stop"] or (
            self.seen_since is not None and now - self.seen_since >= self.cfg["seen_slow"])

    def step(self, now, snap, blocked=False, wired=False, hand=False):
        """([("scan"|"reset", reason)...], why, t): why is the blocker or "seen", "stopped", "waiting", "hand", "scan"..."""
        c = self.cfg
        why = self.blocker(snap, blocked)
        state = snap["state"] if snap else None
        prev, self.prev_state = self.prev_state, state
        if why in IDLE:
            if why in ("connected", "wifi_off", "iwd_absent", "no_hardware"):
                self.person_off = False       # connected: autoconnect is back on; a card off and on is a new station
            self.reset()
            return [], why, None
        if state == "disconnecting":
            self.person_off = True
        if state == "connecting" or (prev == "connecting" and state == "disconnected"):
            self.last_hand = now
        if why:                       # connecting and the like: keep the clock, do nothing
            return [], why, None if self.start is None else now - self.start
        seen = any(k["seen"] for k in snap["known"] if k["autoconnect"])
        if self.start is None:
            self.start = now
        t = now - self.start
        if seen:
            if self.seen_since is None:
                self.seen_since = now
        else:
            self.seen_since = None
        if hand:
            self.last_hand = now
            return [], "hand", t
        if self.person_off:
            return [], "person_off", t
        if seen:
            return [], "seen", t       # iwd has it in its list: joining is its job
        if t >= c["stop"]:
            return [], "stopped", t
        acts = []
        due = [x for x in c["scans"] if x not in self.done and t >= x]
        if due:
            self.done.update(due)
            acts.append(("scan", f"{max(due)}s"))
        elif t >= c["reset"]:
            holding = self.last_hand is not None and now - self.last_hand < c["hand_hold"]
            want = self.last_reset is None or now - self.last_reset >= c["reset_gap"]
            if want and not wired and not holding:
                acts += [("reset", "no_network_after_%ds" % c["reset"] if self.last_reset is None else "reset_gap"),
                         ("scan", "after_reset")]
            elif self.last_scan is None or now - self.last_scan >= c["every"]:
                acts.append(("scan", "hand_hold_no_reset" if want and holding else
                             "wired_no_reset" if want else "every_%ds" % c["every"]))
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
        if self.slow(now) and why in ("stopped", "seen", "person_off"):
            return c["idle"]
        if why in ("person_off", "hand") and self.start is None:
            return c["tick"]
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
    what happened is read again through the client. `polling` is True when gdbus could not be started."""

    def __init__(self, argv=None, respawn=30):
        self.argv = argv or [GDBUS, "monitor", "--system", "--dest", IWD]
        self.respawn = respawn
        self.p = None
        self.next_try = 0
        self.polling = False
        self.disc = False          # iwd's output said "disconnecting": a Disconnect (a person's, usually)

    def _start(self):
        if self.p is not None or time.monotonic() < self.next_try:
            return
        self.next_try = time.monotonic() + self.respawn
        try:
            self.p = subprocess.Popen(self.argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, close_fds=True)
            os.set_blocking(self.p.stdout.fileno(), False)
            self.polling = False
        except OSError:
            self.p = None
            self.polling = True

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
            if b"disconnecting" in data:
                self.disc = True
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
    def __init__(self, client=None, monitor=None, clock=None, out=None, run_dir=None, cfg=None, probe=None, hand=None,
                 rfkill=None, visible=None):
        self.client = client or Client()
        self.monitor = monitor or Monitor()
        self.clock = clock or Clock()
        self.out = out or (lambda line: print(line, flush=True))
        self.run_dir = RUN_DIR if run_dir is None else run_dir
        self.cfg = cfg
        self.ladders = {}
        self.probe = probe or (lambda: (wired_up(), None))
        self.rfkill = rfkill or (lambda name: rfkill_blocked(ifname=name))
        self.hand = hand or foreign_wifi_activity
        self.visible_fn = visible or others_visible
        self.visible = None            # can other accounts' processes be seen (said once at the start)
        self.own_scan_until = 0        # until then a Scanning state is our own scan's
        self.errors = 0
        self.last = (None, None)           # (mono, boot) of the last tick
        self.stop = False
        self._state_key = None
        self._state_at = None
        self.mem = {}                      # per card: what the trace last said
        self.last_why = {}
        self.slow_now = False
        self.tick_at = None
        self.polling_said = False
        self.person_off_loaded = set()
        self.disc_seen = False
        self.loaded = False

    @property
    def ladder(self):
        """The first card's ladder (tests of one card read its numbers here)."""
        return self.ladder_for("")

    def ladder_for(self, name):
        if name not in self.ladders:
            self.ladders[name] = Ladder(self.cfg)
            if name and name in self.person_off_loaded:
                self.ladders[name].person_off = True
        return self.ladders[name]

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

    def load_person_off(self):
        """After a restart of the service (the run folder is kept, a reboot empties it): the cards where a person's
        Disconnect was in force."""
        self.loaded = True
        try:
            with open(os.path.join(self.run_dir, "state.json")) as f:
                d = json.loads(f.read(STATE_MAX))
            names = d.get("person_off")
            if isinstance(names, list):
                self.person_off_loaded = {n for n in names if isinstance(n, str)}
        except (OSError, ValueError, AttributeError):
            pass

    # -- one look
    def tick(self):
        """One look at iwd and what it needs. Returns the seconds it may sleep. Never raises: an error is traced."""
        now = self.clock.mono()
        self.tick_at = now
        try:
            return self._tick(now)
        except Exception as e:                       # (a bug or an odd answer must never end the service)
            self.errors += 1
            self.trace("error", kind=type(e).__name__, n=self.errors)
            return min(300, 10 * 2 ** min(self.errors, 5))

    def snapshots(self):
        fn = getattr(self.client, "snapshots", None)
        return fn() if fn else [self.client.snapshot()]

    def _tick(self, now):
        wall = self.clock.wall()
        boot = self.clock.boot()
        if not self.loaded:
            self.load_person_off()
        if self.last[0] is not None:
            gap = (boot - self.last[1]) - (now - self.last[0])      # time that passed while the computer slept
            if gap > 5:
                for ld in self.ladders.values():
                    ld.reset()          # (not person_off: iwd has no suspend handling, so a Disconnect stays in force
                                        # across a sleep; the mark ends on "connected" or when the card is seen off)
                self.mem.clear()
                self.last_why.clear()
                self.trace("resume", slept=int(gap))
        self.last = (now, boot)
        snaps = None
        try:
            snaps = self.snapshots()
            self.errors = 0
        except IwdError as e:
            if e.kind != "absent":
                self.errors += 1
                self.trace("error", kind=e.kind, n=self.errors)
                return min(300, 10 * 2 ** min(self.errors, 5))
        wired, rk = self.probe()
        if self.visible is None:
            self.visible = bool(self.visible_fn())
            self.trace("proc", others_visible=self.visible)
        if snaps is not None and self.recover(snaps, wall, rk):
            return 1
        wakes, shown = [], []
        if snaps is None:
            snaps = [None]
        busy = None
        self.disc_seen = bool(getattr(self.monitor, "disc", False))
        if self.disc_seen:
            self.monitor.disc = False
        for snap in snaps:
            name = snap.get("name", "") if snap else ""
            ld = self.ladder_for(name)
            if self.disc_seen:
                ld.person_off = True        # (a connected state below clears it again)
            other_up = bool(wired) or any(o is not snap and o and o["state"] == "connected" for o in snaps)
            blocked = rk if rk is not None else (self.rfkill(name) if snap else False)
            if busy is None and snap and snap["device"] and snap["state"] == "disconnected":
                busy = bool(self.hand())
            if (not self.visible and snap and snap["state"] == "disconnected" and snap["scanning"]
                    and now >= self.own_scan_until):
                ld.last_hand = now      # blind: a scan we did not ask for may be a person's join: no reset for 5 minutes
            ep = (ld.start, ld.scans, ld.resets)
            acts, why, t = ld.step(now, snap, blocked, other_up, bool(busy))
            if why == "connected" and ep[0] is not None:
                self.trace("found", dev=name, after=int(now - ep[0]), scans=ep[1], resets=ep[2])
            results = [(kind, reason, self.act(kind, snap)) for kind, reason in acts]
            if why in IDLE or t is None:
                self.idle_trace(name, why, snap, other_up, blocked)
            else:
                self.look(name, now, why, t, snap, other_up, results, ld)
            self.last_why[name] = why
            wakes.append(ld.next_wake(now, why))
            shown.append((ld, why, t, snap))
        searching = [w[0] for w in shown if w[2] is not None]
        self.slow_now = bool(searching) and all(ld.slow(now) for ld in searching)
        self.state_file(wall, now, shown)
        return min(wakes)

    def idle_trace(self, name, why, snap, wired, blocked):
        if why != self.last_why.get(name):
            self.trace("idle", dev=name, why=why, state=(snap or {}).get("state"), wired=wired, blocked=bool(blocked))

    def look(self, name, now, why, t, snap, wired, results, ld):
        c = ld.cfg
        mem = self.mem.setdefault(name, {"key": None, "at": None, "dbm": {}})
        key = (snap["state"], tuple(k["seen"] for k in snap["known"]), why, tuple(r[:2] for r in results))
        moved = False
        for k in snap["known"]:
            last = mem["dbm"].get(k["id"])
            if k["signal"] is not None and (last is None or abs(k["signal"] - last) >= c["dbm_step"]):
                moved = True
        gap = c["idle"] if ld.slow(now) else (c["tick"] if t < c["trace_fast"] else c["trace_mid"])
        if not results and not moved and key == mem["key"] and mem["at"] is not None and now - mem["at"] < gap:
            return
        mem["key"], mem["at"] = key, now
        for k in snap["known"]:
            if k["signal"] is not None:
                mem["dbm"][k["id"]] = k["signal"]
        rec = {"dev": name, "t": int(t), "state": snap["state"], "scanning": snap["scanning"], "nets": snap["total"],
               "others": snap["others"], "wired": wired, "why": why,
               "known": [{k: v for k, v in (("id", n["id"]), ("seen", n["seen"]), ("dbm", n["signal"])) if v is not None}
                         for n in snap["known"]]}
        if results:
            rec["acts"] = [{"do": k, "why": r, "res": res} for k, r, res in results]
        self.trace("look", **rec)

    def state_file(self, wall, now, shown):
        """The first card that is searching (else the first card), for osyr net status."""
        pick = next(((ld, why, t, snap) for ld, why, t, snap in shown if t is not None and snap is not None), None)
        ld, why, t, snap = pick or shown[0]
        offs = sorted(n for n, x in self.ladders.items() if x.person_off and n)
        d = {"v": 1, "t": int(wall), "looking": pick is not None, "why": why, "person_off": offs}
        if pick:
            seen = any(k["seen"] for k in snap["known"] if k["autoconnect"])
            d.update({"since": int(wall - t), "seen": seen, "others": snap["others"], "nets": snap["total"],
                      "stopped": why == "stopped", "known": sum(1 for k in snap["known"] if k["autoconnect"]),
                      "seen_since": int(wall - (now - ld.seen_since)) if seen and ld.seen_since is not None else None})
        key = json.dumps({k: v for k, v in d.items() if k not in ("t", "others", "nets")}, sort_keys=True)
        if key == self._state_key and (not pick or (self._state_at is not None and now - self._state_at < 60)):
            return                      # nothing new: no write
        self._state_key, self._state_at = key, now
        self.write_state(d)

    # -- what it does
    def act(self, kind, snap):
        dev = snap["device"]
        self.own_scan_until = self.clock.mono() + (20 if kind == "reset" else 15)
        try:
            if kind == "scan":
                return self.client.scan(dev)
            return self.reset_card(dev)
        except IwdError as e:
            return "failed_" + e.kind

    def reset_card(self, dev):
        """Card off and on (iwd's Device.Powered). A marker file (with the card's path) says it was us who switched it
        off, so that a kill in between never leaves the wifi off as if the person had done it; it goes only when the
        card is seen powered again."""
        try:
            with open(self.marker(), "w") as f:
                f.write(dev + "\n")
        except OSError:
            pass
        err = None
        try:
            try:
                self.client.set_powered(dev, False)
                self.clock.sleep(self.ladder.cfg["off_pause"])
            except IwdError as e:
                err = e
        finally:
            try:
                self.client.set_powered(dev, True)
            except IwdError:
                pass
        end = self.clock.mono() + self.ladder.cfg["up_wait"]
        seen_on = False
        while self.clock.mono() < end:
            try:
                for s in self.snapshots():
                    if s["device"] == dev and s["powered"] and s["state"]:
                        self.drop_marker()
                        seen_on = True
            except IwdError:
                pass
            if seen_on:
                break
            self.clock.sleep(0.5)
        if err:
            raise err
        return "ok" if seen_on else "no_station"

    def drop_marker(self):
        try:
            os.unlink(self.marker())
        except OSError:
            pass

    def recover(self, snaps, wall, rk):
        """A reset that a kill cut short left the card off by us (the marker names it), not by the person: switch it on,
        and drop the marker only once the card is seen on. Rules: the marker is believed for `recover` s (a kill
        between our off and on takes a moment; the service comes back in 30 s); never for a card whose rfkill switch is
        blocked, nor for one that is on again; an older marker is dropped and the card left as it is (the person may
        have switched it off since). True when it did something (look again soon)."""
        try:
            st = os.stat(self.marker())
            with open(self.marker()) as f:
                dev = f.read(200).strip()
        except OSError:
            return False
        window = LADDER["recover"] if self.cfg is None else dict(LADDER, **self.cfg)["recover"]
        mine = [s for s in snaps if s and s["device"] == dev]
        if not mine or mine[0]["powered"]:
            if mine:
                self.drop_marker()
            elif wall - st.st_mtime > window:
                self.drop_marker()
            return False
        s = mine[0]
        blocked = rk if rk is not None else self.rfkill(s["name"])
        if wall - st.st_mtime > window or blocked:
            self.drop_marker()
            self.trace("recover_skipped", why="blocked" if blocked else "too_old")
            return False
        try:
            self.client.set_powered(dev, True)
            self.trace("recovered", what="powered_on")
        except IwdError as e:
            self.trace("error", kind=e.kind, where="recover")
        return True

    # -- the loop
    def cycle(self):
        """One look, then the wait for the next: an iwd signal or the time, never two looks closer than the gap
        (1.5 s, and 2 minutes in a search that goes nowhere)."""
        sleep = self.tick()
        began = self.tick_at if self.tick_at is not None else self.clock.mono()
        self.monitor.wait(sleep)
        if getattr(self.monitor, "polling", False) and not self.polling_said:
            self.polling_said = True
            self.trace("monitor", mode="polling", why="gdbus could not be started")
        gap = self.ladder.cfg["slow_gap"] if self.slow_now else self.ladder.cfg["debounce"]
        spare = gap - (self.clock.mono() - began)
        if spare > 0 and not self.stop:
            self.clock.sleep(spare)         # a burst of signals is one look

    def run(self, max_ticks=None):
        self.trace("start", ladder=[*self.ladder.cfg["scans"], self.ladder.cfg["reset"], self.ladder.cfg["stop"]],
                   freq="not in iwd's D-Bus API")
        n = 0
        while not self.stop and (max_ticks is None or n < max_ticks):
            n += 1
            self.cycle()
        self.monitor.close()


# --- osyr net status ---------------------------------------------------------------------------------------------

def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _count(v):
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100000


def _no_constant(name):
    raise ValueError(name)          # Infinity, -Infinity, NaN are not JSON


def read_state(path=None, now=None):
    """The service's last word if it is recent, well formed and says it is looking, else None. The file is the
    service's own, but nothing in it is trusted: a regular file only (no link, no pipe), at most 8 KB, finite
    numbers, counts as integers."""
    path = path or os.path.join(RUN_DIR, "state.json")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        import stat as _st
        if not _st.S_ISREG(os.fstat(fd).st_mode):
            return None
        raw = os.read(fd, STATE_MAX + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    if len(raw) > STATE_MAX:
        return None
    try:
        d = json.loads(raw.decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, UnicodeError, RecursionError):
        return None
    now = time.time() if now is None else now
    if not isinstance(d, dict) or d.get("looking") is not True or not _num(d.get("since")) or not _num(d.get("t")):
        return None
    if now - d["t"] > STATE_STALE or d["since"] > d["t"] + 5:       # (t: the wall clock of its last look)
        return None
    for k in ("others", "nets", "known"):
        if k in d and not _count(d[k]):
            return None
    for k in ("seen", "stopped"):
        if k in d and not isinstance(d[k], bool):
            return None
    if d.get("seen_since") is not None and not _num(d.get("seen_since")):
        return None
    return d


def clean_name(n):
    """A network's name as shown to the person and the model: printable plain characters only, at most 32 (a name is
    whatever the router says; it must not carry quotes, `$` or a line of instructions)."""
    return re.sub(r"[^\w .,()#+-]", "?", str(n))[:32]


def describe(state, names, now=None):
    """The line `osyr net status` shows while the saved network is not joined, or None. names: the known networks with
    autoconnect, from iwd's own objects (the service's file carries none)."""
    if not state:
        return None
    now = time.time() if now is None else now
    secs = max(0, int(now - state["since"]))
    names = [clean_name(n) for n in names if isinstance(n, str) and n]
    one = names[0] if len(names) == 1 else None
    what = f'"{one}"' if one else "the saved wifi networks"
    n = state.get("others", 0)
    heard = f"{n} other network{'s' if n != 1 else ''} heard"
    if state.get("seen"):
        long_seen = _num(state.get("seen_since")) and now - state["seen_since"] >= 60
        if long_seen:
            if one:
                text = (f'"{one}" is in range but the computer does not join it; the saved password may be wrong: '
                        f'osyr net wifi connect "{one}" --ask')
            else:
                text = ("A saved wifi network is in range but the computer does not join it; the saved password may be "
                        "wrong: osyr net wifi connect <name> --ask")
        else:
            text = f"Looking for {what}: heard it but not joined yet."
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
