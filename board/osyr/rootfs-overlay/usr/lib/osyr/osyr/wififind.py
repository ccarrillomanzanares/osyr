"""OSYR wifi finder: what iwd sees while the known network is missing, and a short ladder of retries.

Why (17 Dec 2026, HP laptop with a Realtek RTL8723BE, and the same on 10 Dec): after a start iwd looked for the
known network for 4.5 minutes without finding it, although the radio heard the neighbours and one more scan found it
at once. The journal said nothing about what each scan saw, so card and router could not be told apart.

osyr-wififind.service runs this as its own account (osyr-wififind, not in netdev: a D-Bus policy file,
etc/dbus-1/system.d/osyr-wififind.conf, lets it call only what is used here), confined (no network but the netlink reads of iw, no files but its
own /run folder). It does two things, only while a known network with autoconnect exists, the wifi is on and iwd is
not connected:

1. Trace: one JSON line in the journal (tag osyr-wififind) per look: seconds since the search began, the station's
   state, how many networks iwd lists, how many of them are not known, and for each known network whether it was
   seen and at what signal. No name of any network (the known ones are "known#1", "known#2"...): only counts.
   iwd's D-Bus API (3.12) gives no frequency or channel (Network has Name, Connected, Device, Type, KnownNetwork,
   ExtendedServiceSet; the BSS object only its Address), so each line also carries a "radio" object asked of the kernel
   and of BlueZ (class Radio, 17 Dec 2026): the networks heard per frequency, the strongest and weakest signal, the
   regulatory domain, the driver's channel survey, whether the kernel's own list has the saved network (and where), the
   rfkill state of wifi and Bluetooth, and Bluetooth's state, so that "the radio is deaf on some channels", "the access
   point is silent" and "Bluetooth holds the antenna" can be told apart. Only on the lines it writes (never while
   connected or idle), only counts and numbers. A line is written when something that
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
            # "_ssid" stays in memory: it is only compared with the kernel's scan list (Radio) and never traced
            snap["known"] = [{"id": f"known#{i}", "autoconnect": ac, "seen": kp in seen, "signal": seen.get(kp),
                              "_ssid": nm} for i, (nm, kp, ac) in enumerate(known, 1)]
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


# --- what the radio hears: iw (nl80211), BlueZ and rfkill, read only while a known network is missing --------------------
# iwd's D-Bus API has no frequency, so the trace asks the kernel: `iw dev <if> scan dump` (the kernel's list of what the
# last scans heard, with the frequency of each), `survey dump` (the driver's per-channel busy time and noise, if it has
# one), `reg get` and `link`. All four are nl80211 *reads* (no GENL_ADMIN_PERM): no root and no capability, only the
# netlink socket (RestrictAddressFamilies=AF_UNIX AF_NETLINK in the unit). Bluetooth: BlueZ's own bus policy lets any
# account read it (bluetooth.conf, context default), so the account needs no D-Bus line of its own; sysfs says the rest.
# Nothing here names a network, a BSS address or a Bluetooth device: counts, frequencies and signals only.
IW = os.environ.get("OSYR_WIFIFIND_IW", "/usr/sbin/iw")
BLUEZ = "org.bluez"
IFNAME = re.compile(r"[\w.:-]{1,16}")
DIAG_OUT_MAX = 262144           # bytes of one iw answer that are read
DIAG_BUDGET = 8.0               # seconds for all the questions of one look: the ladder must not wait on them
FREQ_MIN, FREQ_MAX, FREQ_KEYS = 2300, 7200, 64
DENIED = re.compile(r"not permitted|permission denied|eperm|not allowed|access denied|accessdenied|\(-1\)", re.I)


def iw_unescape(s):
    """iw prints an SSID with \\xNN for what is not plain printable text: back to the bytes (as latin-1 characters)."""
    return re.sub(r"\\x([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), s)


def parse_scan(text):
    """`iw dev X scan dump` -> [{"f": MHz|None, "s": dBm|None, "n": ssid-as-latin-1|None, "age": ms|None}]. Lines it does
    not know are skipped; a block can be half there."""
    out, cur = [], None
    for raw in text.splitlines():
        if raw.startswith("BSS "):
            cur = {"f": None, "s": None, "n": None, "age": None}
            if len(out) < 2000:
                out.append(cur)
            continue
        s = raw.strip()
        if cur is None or not s:
            continue
        m = re.match(r"freq:\s*(\d{4,5})(?:\.\d+)?\b", s)
        if m:
            cur["f"] = int(m.group(1))
            continue
        m = re.match(r"signal:\s*(-?\d+(?:\.\d+)?)\s*dBm", s)
        if m:
            v = float(m.group(1))
            cur["s"] = round(v) if -130 <= v <= 20 else None
            continue
        m = re.match(r"last seen:\s*(\d+) ms ago", s)
        if m:
            cur["age"] = int(m.group(1))
            continue
        if s.startswith("SSID:"):
            cur["n"] = iw_unescape(s[5:].lstrip(" "))
    return out


def summarize_scan(bss, known=()):
    """Counts only: BSS heard per frequency, the strongest and weakest signal, how old the newest result is, and for each
    saved network (id, ssid) whether the kernel's list has it, on what frequency and how strong. known: [(id, name)]."""
    freqs, sigs, ages = {}, [], []
    for b in bss:
        if b["f"] is not None and FREQ_MIN <= b["f"] <= FREQ_MAX and (str(b["f"]) in freqs or len(freqs) < FREQ_KEYS):
            freqs[str(b["f"])] = freqs.get(str(b["f"]), 0) + 1
        if b["s"] is not None:
            sigs.append(b["s"])
        if b["age"] is not None:
            ages.append(b["age"])
    res = {"bss": len(bss), "freqs": freqs}
    if sigs:
        res["sig_max"], res["sig_min"] = max(sigs), min(sigs)
    if ages:
        res["age_s"] = int(min(ages) / 1000)
    kd = []
    for kid, name in known:
        try:
            want = name.encode("utf-8").decode("latin-1")
        except (UnicodeError, AttributeError):
            continue
        hit = [b for b in bss if b["n"] is not None and b["n"] == want]
        e = {"id": kid, "in_dump": bool(hit)}
        if hit:
            best = max(hit, key=lambda b: -999 if b["s"] is None else b["s"])
            if best["f"] is not None:
                e["freq"] = best["f"]
            if best["s"] is not None:
                e["dbm"] = best["s"]
        kd.append(e)
    if kd:
        res["known_dump"] = kd
    return res


def parse_survey(text):
    """`iw dev X survey dump` -> {"2412": [noise dBm|None, active ms|None, busy ms|None]} (the driver's counters since it
    started; the difference between two lines is the busy share in between). {} when the driver gives no survey."""
    out, cur = {}, None
    for raw in text.splitlines():
        s = raw.strip()
        if s.startswith("Survey data"):
            cur = None
            continue
        m = re.match(r"frequency:\s*(\d{4,5})\s*MHz", s)
        if m:
            cur = None
            if FREQ_MIN <= int(m.group(1)) <= FREQ_MAX and len(out) < 40:
                cur = out.setdefault(m.group(1), [None, None, None])
            continue
        if cur is None:
            continue
        for i, pat in enumerate((r"noise:\s*(-?\d+)\s*dBm", r"channel active time:\s*(\d+)\s*ms",
                                 r"channel busy time:\s*(\d+)\s*ms")):
            m = re.match(pat, s)
            if m:
                cur[i] = int(m.group(1))
    return out


def parse_reg(text):
    """`iw reg get` -> {"global": "00", "phy#0": "ES"}: the country code of each section."""
    out, sec = {}, "global"
    for raw in text.splitlines():
        s = raw.strip()
        if s.startswith("global"):
            sec = "global"
        elif s.startswith("phy#"):
            sec = s.split()[0][:12]
        else:
            m = re.match(r"country ([A-Z0-9]{2}):", s)
            if m and len(out) < 8:
                out.setdefault(sec, m.group(1))
    return out


def rfkill_states(root=""):
    """{"bluetooth": "s0h0", "wlan": "s0h0"}: soft and hard block of each radio switch (several of a type: joined by a
    comma), from sysfs (readable by anyone)."""
    base = f"{root}/sys/class/rfkill"
    out = {}
    try:
        names = sorted(os.listdir(base))[:32]
    except OSError:
        return out
    for n in names:
        t = _read(f"{base}/{n}/type")
        if t in ("wlan", "bluetooth"):
            out.setdefault(t, []).append("s%sh%s" % (_read(f"{base}/{n}/soft")[:1] or "?", _read(f"{base}/{n}/hard")[:1] or "?"))
    return {t: ",".join(v) for t, v in out.items()}


class Radio:
    """The questions of the trace. probe() returns (what it learned, [(what, kind)] problems) and never raises; the
    service says each problem once. A key that is missing means "could not ask" (see the problems); an empty value
    means the driver or the kernel had nothing."""

    def __init__(self, iw=None, busctl=None, root=None, timeout=4):
        self.iw = iw or IW
        self.client = Client(busctl=busctl, timeout=timeout)
        self.root = ROOT if root is None else root
        self.timeout = timeout
        self.deadline = 0

    def available(self):
        return os.access(self.iw, os.X_OK)

    def _iw(self, what, args, errors):
        """The text iw printed, or None (the problem goes in errors)."""
        if time.monotonic() > self.deadline:
            errors.append((what, "slow"))
            return None
        try:
            p = subprocess.run([self.iw, *args], capture_output=True, timeout=self.timeout, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            errors.append((what, "timeout"))
        except FileNotFoundError:
            errors.append((what, "missing"))
        except PermissionError:
            errors.append((what, "noexec"))
        except (OSError, ValueError):
            errors.append((what, "oserror"))
        else:
            if p.returncode == 0:
                return p.stdout[:DIAG_OUT_MAX].decode("latin-1")
            err = (p.stderr or b"")[:300].decode("latin-1")
            errors.append((what, "denied" if DENIED.search(err) else "nodev" if "no such device" in err.lower() else "failed"))
        return None

    def bluetooth(self, errors):
        names = []
        try:
            names = os.listdir(f"{self.root}/sys/class/bluetooth")
        except OSError:
            pass
        res = {"adapters": sum(1 for n in names if re.fullmatch(r"hci\d+", n)),
               "links": sum(1 for n in names if re.fullmatch(r"hci\d+:\d+", n))}
        try:      # (the owner first: a call to a name nobody owns could start bluetoothd, if it can be activated)
            if self.client._call("call", "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                 "NameHasOwner", "s", BLUEZ) != [True]:
                res["bluez"] = False
                return res
            r = self.client._call("call", BLUEZ, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
            objs = r[0] if isinstance(r, list) and r else None
            if not isinstance(objs, dict):
                errors.append(("bt", "bad"))
                return res
            n = {"adapters": 0, "powered": 0, "discovering": 0, "connected": 0}
            for ifaces in objs.values():
                if not isinstance(ifaces, dict):
                    continue
                a, d = ifaces.get(BLUEZ + ".Adapter1"), ifaces.get(BLUEZ + ".Device1")
                if isinstance(a, dict):
                    n["adapters"] += 1
                    n["powered"] += a.get("Powered") is True
                    n["discovering"] += a.get("Discovering") is True
                if isinstance(d, dict):
                    n["connected"] += d.get("Connected") is True
            res.update(n, bluez=True)
        except IwdError as e:
            res["bluez"] = False if e.kind == "absent" else None
            if e.kind != "absent":
                errors.append(("bt", "denied" if DENIED.search(str(e)) else e.kind))
        return res

    def probe(self, ifname, known=()):
        errors, rec = [], {}
        self.deadline = time.monotonic() + DIAG_BUDGET

        def step(what, fn):
            try:
                fn()
            except Exception as e:           # (an odd answer must cost one trace line at most)
                errors.append((what, type(e).__name__))
        if not self.available():
            errors.append(("iw", "missing"))
        elif not IFNAME.fullmatch(ifname or ""):
            errors.append(("iw", "no_interface"))
        else:
            def scan():
                t = self._iw("scan", ["dev", ifname, "scan", "dump"], errors)
                if t is None:
                    return
                bss = parse_scan(t)
                if t.strip() and not bss:
                    errors.append(("scan", "unparsed"))
                else:
                    rec.update(summarize_scan(bss, known))

            def survey():
                t = self._iw("survey", ["dev", ifname, "survey", "dump"], errors)
                if t is None:
                    return
                s = parse_survey(t)
                if t.strip() and not s and "Survey data" not in t:
                    errors.append(("survey", "unparsed"))
                else:
                    rec["survey"] = s

            def reg():
                t = self._iw("reg", ["reg", "get"], errors)
                if t is None:
                    return
                r = parse_reg(t)
                if t.strip() and not r:
                    errors.append(("reg", "unparsed"))
                elif r:
                    rec["reg"] = r
            step("scan", scan)
            step("survey", survey)
            step("reg", reg)
        step("rfkill", lambda: rec.update(rfkill=rfkill_states(self.root)))
        step("bt", lambda: rec.update(bt=self.bluetooth(errors)))
        return rec, errors

    def link_freq(self, ifname, errors):
        """The frequency (MHz) of the network the card is joined to, or None."""
        if not self.available() or not IFNAME.fullmatch(ifname or ""):
            return None
        self.deadline = time.monotonic() + DIAG_BUDGET
        t = self._iw("link", ["dev", ifname, "link"], errors)
        m = re.search(r"^\s*freq:\s*(\d{4,5})\b", t or "", re.M)
        return int(m.group(1)) if m and FREQ_MIN <= int(m.group(1)) <= FREQ_MAX else None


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
                 rfkill=None, visible=None, radio=None):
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
        self.radio = radio                 # the trace's extra questions (None: the tests that do not ask)
        self.diag_said = set()
        self.last_freq = {}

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
                fr = self.link_freq(name)
                self.trace("found", dev=name, after=int(now - ep[0]), scans=ep[1], resets=ep[2],
                           **({"freq": fr} if fr else {}))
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
        if self.radio is not None:
            rec["radio"] = self.diag(name, snap)
        if results:
            rec["acts"] = [{"do": k, "why": r, "res": res} for k, r, res in results]
        self.trace("look", **rec)

    def say_once(self, errs):
        """A problem of the extra questions is traced once per kind, not at every look."""
        for what, kind in errs:
            if (what, kind) not in self.diag_said and len(self.diag_said) < 40:
                self.diag_said.add((what, kind))
                self.trace("diag_error", what=what, kind=kind)

    def diag(self, name, snap):
        """What the radio hears, for the look being written (only while a known network is missing)."""
        try:
            known = [(k["id"], k["_ssid"]) for k in snap["known"] if k.get("autoconnect") and isinstance(k.get("_ssid"), str)]
            rec, errs = self.radio.probe(name, known)
            rec = dict(rec)
        except Exception as e:
            rec, errs = {}, [("probe", type(e).__name__)]
        self.say_once(errs)
        if self.last_freq.get(name):
            rec["last_freq"] = self.last_freq[name]
        return rec

    def link_freq(self, name):
        """On joining: the frequency of the network (one `iw link`), kept as the last known one."""
        if self.radio is None:
            return None
        errs = []
        try:
            fr = self.radio.link_freq(name, errs)
        except Exception as e:
            fr, errs = None, [("link", type(e).__name__)]
        self.say_once(errs)
        if fr:
            self.last_freq[name] = fr
        return fr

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
                   freq="iw" if self.radio is not None and self.radio.available() else "not available")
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
    svc = Service(radio=Radio())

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
