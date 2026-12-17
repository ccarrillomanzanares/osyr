#!/usr/bin/env python3
"""OSYR — the wifi finder (osyr/wififind.py, osyr-wififind.service): the trace and the retry ladder, with a made-up iwd.

Usage: tests/wififind_cases.py     prints the cases that fail; exit code 1 if any.
A fake iwd (an object with the client's three methods, whose world changes with a fake clock), the real client
against fake busctl scripts (garbage, errors, Busy, absent) and against the hardware double's busctl, the real
monitor against a fake gdbus, the unit's and the account's lines. No iwd, no radio, no root, no D-Bus.
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
from osyr import net, wififind  # noqa: E402
from osyr.wififind import IwdError, Ladder, Service  # noqa: E402

TMP = tempfile.mkdtemp(prefix="osyr-wififind-")
bad = []
DEV = "/net/connman/iwd/0/3"


def check(name, ok, detail=""):
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def read(p):
    try:
        return open(p).read()
    except OSError:
        return ""


# --- the made-up world -------------------------------------------------------------------------------------------

class Clock:
    def __init__(self):
        self.t = 1000.0
        self.slept = 0.0
        self.extra_boot = 0.0         # time the computer spent asleep

    def mono(self):
        return self.t

    def boot(self):
        return self.t + self.extra_boot

    def wall(self):
        return 1.8e9 + self.t

    def sleep(self, s):
        self.t += s
        self.slept += s


class World:
    """iwd as the service sees it. `known_at`: seconds (since `born`) from which the known network is heard; None:
    never. NEIGHBOURS' names are what must never reach the trace."""
    NEIGHBOURS = ["Neighbour-Wifi-7", "CafeGuests", "xfinitywifi"]

    def __init__(self, clock, known=(("HomeNet", True),), known_at=None, others=4, state="disconnected"):
        self.clock = clock
        self.born = clock.t
        self.known = list(known)
        self.known_at = known_at
        self.others = others
        self.state = state
        self.powered = True
        self.device = DEV
        self.calls = []
        self.scan_answer = "ok"
        self.fail = None             # an exception (or a list of them, used one by one) for the next snapshots
        self.after_reset = {}

    def heard(self):
        return self.known_at is not None and self.clock.t - self.born >= self.known_at

    def snapshot(self):
        if self.fail:
            f = self.fail.pop(0) if isinstance(self.fail, list) else self.fail
            if f is not None:
                raise f
        if self.device is None:
            return {"device": None, "powered": False, "state": "", "scanning": False, "total": 0, "others": 0, "known": []}
        if not self.powered:
            return {"device": self.device, "powered": False, "state": "", "scanning": False, "total": 0, "others": 0,
                    "known": [{"id": f"known#{i}", "autoconnect": ac, "seen": False, "signal": None}
                              for i, (_, ac) in enumerate(self.known, 1)]}
        if self.heard() and self.state == "disconnected" and self.clock.t - self.born >= self.known_at + 3 and self.powered:
            self.state = "connected"          # iwd joins what it hears, a moment later
        heard = self.heard() or self.state == "connected"
        known = [{"id": f"known#{i}", "autoconnect": ac, "seen": heard and i == 1, "signal": -52 if heard and i == 1 else None}
                 for i, (_, ac) in enumerate(self.known, 1)]
        return {"device": self.device, "powered": True, "state": self.state, "scanning": False,
                "total": self.others + (1 if heard else 0), "others": self.others, "known": known}

    def scan(self, device):
        self.calls.append(("scan", round(self.clock.t - self.born)))
        if isinstance(self.scan_answer, Exception):
            raise self.scan_answer
        return self.scan_answer

    def set_powered(self, device, on):
        self.calls.append(("power_on" if on else "power_off", round(self.clock.t - self.born)))
        if isinstance(self.scan_answer, Exception) and False:
            raise self.scan_answer
        self.powered = on


class NoMonitor:
    def wait(self, timeout):
        self.last = timeout
        return False

    def close(self):
        pass


def build(world=None, probe=None, cfg=None, **kw):
    clock = Clock()
    world = world or World(clock, **kw)
    if world.clock is not clock:
        clock = world.clock
    run = tempfile.mkdtemp(dir=TMP)
    lines = []
    svc = Service(client=world, monitor=NoMonitor(), clock=clock, out=lines.append, run_dir=run, cfg=cfg,
                  probe=probe or (lambda: (False, False)))
    return svc, world, clock, lines


def drive(svc, clock, seconds, step=10, until=None):
    """Looks every `step` s (what the service does while it searches) for `seconds`."""
    end = clock.t + seconds
    while clock.t < end:
        svc.tick()
        if until and until():
            break
        clock.t += step
    return svc


def acts(world, kind=None):
    return [c for c in world.calls if kind is None or c[0] == kind]


def events(lines):
    return [json.loads(l) for l in lines]


# --- the cases ---------------------------------------------------------------------------------------------------

def found_at_once():
    svc, w, c, lines = build(state="connected")
    sleep = svc.tick()
    check("connected-no-action", w.calls == [], str(w.calls))
    check("connected-sleeps-long", sleep == wififind.LADDER["safety"], str(sleep))
    check("connected-one-idle-line", [e["ev"] for e in events(lines)] == ["idle"] and events(lines)[0]["why"] == "connected", str(lines))
    for _ in range(5):
        c.t += 600
        svc.tick()
    check("connected-quiet-after-first-line", len(lines) == 1, str(lines))
    check("connected-state-file-says-not-looking", json.load(open(os.path.join(svc.run_dir, "state.json")))["looking"] is False)
    check("connected-no-state-rewrites", wififind.read_state(os.path.join(svc.run_dir, "state.json"), now=c.wall()) is None)
    # heard at the first look and joined within seconds: nothing to do, nothing asked
    svc, w, c, lines = build(known_at=0)
    drive(svc, c, 20)
    check("seen-waits-for-iwd", w.calls == [], str(w.calls))
    w.state = "connected"
    svc.tick()
    check("seen-then-found-line", "found" in [e["ev"] for e in events(lines)], str(lines[-2:]))


def the_17_dec_timeline():
    svc, w, c, lines = build(known_at=270)
    drive(svc, c, 400, until=lambda: w.state == "connected")
    # the known network turns up at 270 s: iwd joins it a moment later (the world does it)
    check("timeline-joined", w.state == "connected" and c.t - 1000 < 300, str(c.t - 1000))
    scans = [t for k, t in acts(w) if k == "scan"]
    check("timeline-first-scans-30-60", scans[:2] == [30, 60] or (scans[0] in range(30, 33) and scans[1] in range(60, 63)), str(w.calls))
    resets = [t for k, t in acts(w) if k == "power_off"]
    check("timeline-reset-at-90", len(resets) == 1 and 90 <= resets[0] <= 100, str(w.calls))
    order = [k for k, _ in w.calls]
    i = order.index("power_off")
    check("timeline-off-then-on-then-scan", order[i:i + 3] == ["power_off", "power_on", "scan"], str(order))
    later = [t for k, t in acts(w) if k == "scan" and t > 100]
    check("timeline-scan-every-60-after", all(b - a >= 55 for a, b in zip(later, later[1:])) and 2 <= len(later) <= 4, str(later))
    n = len(w.calls)
    svc.tick()
    c.t += 10
    drive(svc, c, 120)
    check("timeline-stops-when-connected", len(w.calls) == n, str(w.calls[n:]))
    ev = events(lines)
    found = [e for e in ev if e["ev"] == "found"]
    check("timeline-found-line", len(found) == 1 and 265 <= found[0]["after"] <= 295 and found[0]["resets"] == 1, str(found))
    looks = [e for e in ev if e["ev"] == "look"]
    check("timeline-looks-count-others", looks and all(e["others"] == 4 for e in looks), str(looks[:1]))
    check("timeline-trace-has-time-and-state", all("t" in e and e["state"] == "disconnected" for e in looks))
    check("timeline-known-unseen-then-seen", looks[0]["known"][0]["seen"] is False and looks[-1]["known"][0]["seen"] is True
          and looks[-1]["known"][0]["dbm"] == -52, str(looks[-1]["known"]))
    check("timeline-acts-carry-reason", any(a["do"] == "reset" and a["why"] for e in looks for a in e.get("acts", [])), str(looks))
    # nothing of the neighbours or of the known network's own name
    blob = "\n".join(lines) + read(os.path.join(svc.run_dir, "state.json"))
    check("trace-no-names", not any(n in blob for n in World.NEIGHBOURS + ["HomeNet"]), blob[:300])
    check("trace-known-by-number", '"known#1"' in blob)
    check("trace-lines-are-json-one-per-line", all("\n" not in l for l in lines) and all(json.loads(l) for l in lines))


def switched_off_by_the_person():
    # iwd's Device.Powered false (how `iwctl ... set-property Powered off` and airplane mode show)
    svc, w, c, lines = build()
    w.powered = False
    drive(svc, c, 200)
    check("off-nothing-asked", w.calls == [], str(w.calls))
    check("off-one-idle-line", [e.get("why") for e in events(lines)] == ["wifi_off"], str(lines))
    # rfkill blocked (soft or hard)
    svc, w, c, lines = build(probe=lambda: (False, True))
    drive(svc, c, 200)
    check("rfkill-nothing-asked", w.calls == [], str(w.calls))
    # turned off in the middle of a search, then on again: a new search from zero
    svc, w, c, lines = build()
    drive(svc, c, 100)
    check("midway-it-had-scanned", acts(w, "scan"))
    w.powered = False
    drive(svc, c, 300)
    n = len(w.calls)
    check("midway-off-no-more-calls", len([x for x in w.calls if x[0] == "power_on"]) == 1, str(w.calls))   # (only the reset's own)
    w.powered = True
    svc.tick()
    c.t += 10
    drive(svc, c, 15)
    check("midway-on-restarts-from-zero", len(w.calls) == n, str(w.calls[n:]))
    drive(svc, c, 30)
    check("midway-then-scans-again-at-30", len(w.calls) > n and w.calls[n][0] == "scan", str(w.calls[n:]))
    # real rfkill files
    root = os.path.join(TMP, "sysroot")
    for name, typ, soft, hard in (("rfkill0", "bluetooth", "1", "0"), ("rfkill1", "wlan", "0", "0")):
        d = os.path.join(root, "sys", "class", "rfkill", name)
        os.makedirs(d)
        for k, v in (("type", typ), ("soft", soft), ("hard", hard)):
            open(os.path.join(d, k), "w").write(v + "\n")
    check("rfkill-reads-only-wlan", wififind.rfkill_blocked(root) is False)
    open(os.path.join(root, "sys", "class", "rfkill", "rfkill1", "soft"), "w").write("1\n")
    check("rfkill-soft-block", wififind.rfkill_blocked(root) is True)
    open(os.path.join(root, "sys", "class", "rfkill", "rfkill1", "soft"), "w").write("0\n")
    open(os.path.join(root, "sys", "class", "rfkill", "rfkill1", "hard"), "w").write("1\n")
    check("rfkill-hard-block", wififind.rfkill_blocked(root) is True)
    check("rfkill-no-folder", wififind.rfkill_blocked(os.path.join(TMP, "nothing")) is False)


def no_known_networks():
    svc, w, c, lines = build(known=())
    drive(svc, c, 300)
    check("no-known-nothing-asked", w.calls == [], str(w.calls))
    check("no-known-idle-line", [e.get("why") for e in events(lines)] == ["no_known"], str(lines))
    svc, w, c, lines = build(known=(("HomeNet", False),))
    drive(svc, c, 300)
    check("autoconnect-off-nothing-asked", w.calls == [], str(w.calls))
    # no hardware: one line, long sleeps, no calls
    svc, w, c, lines = build()
    w.device = None
    sleeps = []
    for _ in range(5):
        sleeps.append(svc.tick())
        c.t += 600
    check("no-hardware-quiet", w.calls == [] and len(lines) == 1 and events(lines)[0]["why"] == "no_hardware", str(lines))
    check("no-hardware-sleeps-long", set(sleeps) == {wififind.LADDER["safety"]}, str(sleeps))


def wired_cable():
    svc, w, c, lines = build(probe=lambda: (True, False))
    drive(svc, c, 800)
    check("wired-never-resets", acts(w, "power_off") == [] and acts(w, "power_on") == [], str(w.calls))
    check("wired-still-scans", len(acts(w, "scan")) >= 5, str(w.calls))
    check("wired-still-traced", any(e["ev"] == "look" and e["wired"] for e in events(lines)))
    check("wired-reason-in-trace", any(a["why"] == "wired_no_reset" for e in events(lines) for a in e.get("acts", [])), str(lines[-3:]))
    # the cable comes out: the reset it was owed happens at once
    up = [True]
    svc, w, c, lines = build(probe=lambda: (up[0], False))
    drive(svc, c, 200)
    up[0] = False
    drive(svc, c, 40)
    check("cable-out-reset-follows", len(acts(w, "power_off")) == 1, str(w.calls))
    # the cable's own test: carrier and a default route through a card with a device, not through a wireless one
    root = os.path.join(TMP, "wiredroot")
    os.makedirs(os.path.join(root, "proc", "net"))
    for n, wl, car in (("eth0", False, "1"), ("wlan0", True, "1"), ("eth1", False, "0")):
        d = os.path.join(root, "sys", "class", "net", n)
        os.makedirs(os.path.join(d, "device"))
        if wl:
            os.makedirs(os.path.join(d, "wireless"))
        open(os.path.join(d, "carrier"), "w").write(car + "\n")
    hdr = "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\n"
    route = lambda *rows: open(os.path.join(root, "proc", "net", "route"), "w").write(hdr + "".join(rows))  # noqa: E731
    row = lambda i, d, f="0003": f"{i}\t{d}\t0100A8C0\t{f}\t0\t0\t100\t00000000\t0\t0\t0\n"  # noqa: E731
    route(row("eth0", "00000000"))
    check("wired-route-and-carrier", wififind.wired_up(root) is True)
    route(row("wlan0", "00000000"))
    check("wired-wlan-route-is-not-wired", wififind.wired_up(root) is False)
    route(row("eth1", "00000000"))
    check("wired-no-carrier", wififind.wired_up(root) is False)
    route(row("eth0", "0000A8C0"))
    check("wired-no-default-route", wififind.wired_up(root) is False)
    route("garbage\n", "x y\n")
    check("wired-garbage-route-file", wififind.wired_up(root) is False)
    check("wired-no-file", wififind.wired_up(os.path.join(TMP, "none")) is False)


def connecting_by_hand():
    svc, w, c, lines = build()
    drive(svc, c, 25)
    w.state = "connecting"
    drive(svc, c, 100)       # 25..125 s: a person is joining a network: no scan, no reset
    check("connecting-hands-off", w.calls == [], str(w.calls))
    check("connecting-traced", any(e["ev"] == "look" and e["state"] == "connecting" for e in events(lines)), str(lines[-2:]))
    w.state = "disconnected"       # it failed: the search goes on with its clock (it is long past 90 s)
    drive(svc, c, 30)
    check("connecting-failed-search-continues", acts(w, "scan") and acts(w, "power_off"), str(w.calls))
    # connecting before any search began: nothing starts
    svc, w, c, lines = build(state="connecting")
    drive(svc, c, 200)
    check("connecting-first-no-clock", w.calls == [], str(w.calls))
    # a join that works ends the search
    svc, w, c, lines = build()
    drive(svc, c, 40)
    w.state = "connecting"
    drive(svc, c, 20)
    w.state = "connected"
    drive(svc, c, 20)
    w.state = "disconnected"       # later the signal is lost: a new search from zero
    n = len(w.calls)
    drive(svc, c, 25)
    check("new-search-after-connected", len(w.calls) == n, str(w.calls[n:]))
    drive(svc, c, 20)
    check("new-search-scans-at-30", len(w.calls) == n + 1 and w.calls[-1][0] == "scan", str(w.calls[n:]))


def iwd_trouble():
    # busy: a scan answered "busy" is not an error
    svc, w, c, lines = build()
    w.scan_answer = "busy"
    drive(svc, c, 70)
    check("busy-tolerated", len(acts(w, "scan")) == 2 and not any(e["ev"] == "error" for e in events(lines)), str(lines[-3:]))
    check("busy-in-trace", any(a["res"] == "busy" for e in events(lines) for a in e.get("acts", [])))
    # a scan that fails: traced, the ladder goes on
    svc, w, c, lines = build()
    w.scan_answer = IwdError("error", "boom")
    drive(svc, c, 110)
    check("scan-fails-goes-on", acts(w, "power_off") and any(a["res"] == "failed_error" for e in events(lines) for a in e.get("acts", [])), str(lines[-4:]))
    # iwd absent, then back: idle, then a new search from zero
    svc, w, c, lines = build()
    drive(svc, c, 50)
    w.fail = IwdError("absent", "no owner")
    sleeps = []
    for _ in range(4):
        sleeps.append(svc.tick())
        c.t += 30
    check("absent-polls-slowly", set(sleeps) == {wififind.LADDER["absent"]}, str(sleeps))
    check("absent-one-idle-line", [e.get("why") for e in events(lines) if e["ev"] == "idle"] == ["iwd_absent"], str(lines))
    w.fail = None
    n = len(w.calls)
    drive(svc, c, 25)
    check("restarted-iwd-searches-from-zero", len(w.calls) == n, str(w.calls[n:]))
    drive(svc, c, 20)
    check("restarted-iwd-scans-at-30", len(w.calls) == n + 1, str(w.calls[n:]))
    # errors: a growing pause, never an exception, then it recovers and says nothing more
    svc, w, c, lines = build()
    w.fail = [IwdError("error", "x")] * 3 + [RuntimeError("bug")] * 3 + [IwdError("bad", "y")] * 4
    sleeps = [svc.tick() for _ in range(10)]
    check("errors-backoff-grows", sleeps == sorted(sleeps) and sleeps[0] == 20 and sleeps[-1] >= 160 and max(sleeps) <= 300, str(sleeps))
    check("errors-traced-not-raised", len([e for e in events(lines) if e["ev"] == "error"]) == 10, str(lines))
    w.fail = None
    check("errors-recover", svc.tick() == 10 and svc.errors == 0, str(svc.errors))
    for _ in range(40):
        w.fail = RuntimeError("again")
        s = svc.tick()
    check("errors-capped", s == 300, str(s))
    # an error inside the ladder's action
    svc, w, c, lines = build()
    w.scan_answer = RuntimeError("odd")
    drive(svc, c, 40)
    check("odd-error-in-scan-is-caught", any(e["ev"] == "error" for e in events(lines)), str(lines[-2:]))


def resume_from_suspend():
    svc, w, c, lines = build()
    drive(svc, c, 100)
    n = len(w.calls)
    c.t += 5
    c.extra_boot += 3000              # the computer slept 50 minutes
    svc.tick()
    check("resume-traced", any(e["ev"] == "resume" and e["slept"] >= 3000 for e in events(lines)), str(lines[-2:]))
    check("resume-no-instant-action", len(w.calls) == n, str(w.calls[n:]))
    c.t += 10
    drive(svc, c, 15)
    check("resume-restarts-the-ladder", len(w.calls) == n, str(w.calls[n:]))
    drive(svc, c, 20)
    check("resume-then-scan-at-30", len(w.calls) == n + 1 and w.calls[-1][0] == "scan", str(w.calls[n:]))
    # a normal long wait is not a resume
    svc, w, c, lines = build(state="connected")
    svc.tick()
    c.t += 600
    svc.tick()
    check("no-false-resume", not any(e["ev"] == "resume" for e in events(lines)))


def fifteen_minutes():
    svc, w, c, lines = build()
    drive(svc, c, 900)
    n = len(w.calls)
    check("stop-had-worked", n >= 10, str(n))
    sleeps = []
    for _ in range(12):
        c.t += 10
        sleeps.append(svc.tick())
    check("stop-no-more-calls", len(w.calls) == n, str(w.calls[n:]))
    check("stop-sleeps-5-min", set(sleeps) == {wififind.LADDER["idle"]}, str(sleeps))
    drive(svc, c, 1800, step=300)
    check("stop-still-no-calls", len(w.calls) == n, str(w.calls[n:]))
    stopped = [e for e in events(lines) if e["ev"] == "look" and e["why"] == "stopped"]
    check("stop-traces-every-5-minutes", 2 <= len(stopped) <= 9, str(len(stopped)))
    st = wififind.read_state(os.path.join(svc.run_dir, "state.json"), now=c.wall())
    check("stop-state-says-stopped", st and st["stopped"] is True, str(st))
    # wifi comes back: a new search with the whole ladder
    w.state = "connected"
    svc.tick()
    w.state = "disconnected"
    c.t += 5
    drive(svc, c, 35)
    check("stop-new-episode-works", len(w.calls) == n + 1, str(w.calls[n:]))


def reset_rate_limit():
    cfg = {"stop": 4000}
    svc, w, c, lines = build(cfg=cfg)
    drive(svc, c, 3000)
    offs = [t for k, t in acts(w, "power_off")]
    check("rate-first-reset-at-90", offs and 90 <= offs[0] <= 100, str(offs))
    check("rate-at-most-one-per-10-min", all(b - a >= 600 for a, b in zip(offs, offs[1:])), str(offs))
    check("rate-second-reset-comes", len(offs) >= 4, str(offs))
    scans = [t for k, t in acts(w, "scan")]
    check("rate-scans-every-minute-between", len(scans) >= 40, str(len(scans)))
    # 15 minutes as shipped: two resets at most
    svc, w, c, lines = build()
    drive(svc, c, 1500)
    check("shipped-two-resets-in-15-min", len(acts(w, "power_off")) == 2, str(acts(w, "power_off")))
    check("reset-always-on-again", len(acts(w, "power_on")) == len(acts(w, "power_off")))


def crash_in_the_reset():
    # switching the card off fails: it is switched on in any case, and the marker goes
    svc, w, c, lines = build()

    def boom(device, on):
        if not on:
            raise IwdError("error", "x")
        w.calls.append(("power_on", 0))
    w.set_powered = boom
    drive(svc, c, 100)
    check("reset-off-fails-power-on-anyway", ("power_on", 0) in w.calls, str(w.calls))
    check("reset-marker-removed", not os.path.exists(svc.marker()))
    # the service was killed between off and on: at the next start the marker says it was not the person
    svc, w, c, lines = build()
    w.powered = False
    open(os.path.join(svc.run_dir, "powering-off"), "w").close()
    svc.tick()
    check("marker-powers-on", ("power_on", 0) in [(k, 0) for k, _ in w.calls] and w.powered is True, str(w.calls))
    check("marker-removed", not os.path.exists(svc.marker()))
    # no marker: the person's choice stays
    svc, w, c, lines = build()
    w.powered = False
    svc.tick()
    check("no-marker-off-stays-off", w.powered is False and w.calls == [])
    # the reset waits for the station
    svc, w, c, lines = build()
    drive(svc, c, 100)
    check("reset-then-scan-in-trace", any(a["do"] == "reset" and a["res"] == "ok" for e in events(lines) for a in e.get("acts", [])), str(lines[-4:]))


def the_loop_survives():
    svc, w, c, lines = build()
    w.fail = [RuntimeError("x"), IwdError("bad", "y"), None, None]
    svc.run(max_ticks=4)
    check("run-ends-and-traces-start", events(lines)[0]["ev"] == "start" and events(lines)[0]["freq"], str(lines[:1]))
    check("run-debounce-spent-on-the-clock", c.slept >= 4 * wififind.LADDER["debounce"] - 1, str(c.slept))
    # state file: written for a search, atomic, 0644
    svc, w, c, lines = build()
    drive(svc, c, 50)
    p = os.path.join(svc.run_dir, "state.json")
    st = json.load(open(p))
    check("state-file-fields", st["looking"] and st["others"] == 4 and st["seen"] is False and st["known"] == 1
          and 30 <= st["t"] - st["since"] <= 50, str(st))
    check("state-file-mode", stat.S_IMODE(os.stat(p).st_mode) == 0o644)
    check("state-file-no-names", "HomeNet" not in read(p))
    check("state-file-no-leftover", os.listdir(svc.run_dir) == ["state.json"], str(os.listdir(svc.run_dir)))
    # a run folder that cannot be written costs nothing
    svc, w, c, lines = build()
    svc.run_dir = "/proc/nonexistent/x"
    drive(svc, c, 40)
    check("unwritable-run-dir-ok", len(acts(w, "scan")) == 1 and not any(e["ev"] == "error" for e in events(lines)))


# --- the real client against stand-ins for busctl ----------------------------------------------------------------

def fake_busctl(name, body):
    p = os.path.join(TMP, name)
    open(p, "w").write("#!/bin/sh\n" + body + "\n")
    os.chmod(p, 0o755)
    return p


def v(t, d):
    return {"type": t, "data": d}


def managed(state="disconnected", powered=True, nets=(), known=(("HomeNet", True),), station=True):
    """GetManagedObjects as busctl --json=short prints it (every value in its {"type","data"} layer)."""
    dev = {"Name": v("s", "wlan0"), "Powered": v("b", powered), "Mode": v("s", "station"), "Adapter": v("o", "/net/connman/iwd/0")}
    objs = {"/net/connman/iwd/0": {"net.connman.iwd.Adapter": {"Powered": v("b", True)}},
            DEV: {"net.connman.iwd.Device": dev}}
    if station and powered:
        objs[DEV]["net.connman.iwd.Station"] = {"State": v("s", state), "Scanning": v("b", False)}
    for i, (name, ac) in enumerate(known):
        objs[f"/net/connman/iwd/k{i}_psk"] = {"net.connman.iwd.KnownNetwork": {"Name": v("s", name), "AutoConnect": v("b", ac)}}
    for i, (name, kn) in enumerate(nets):
        o = {"Name": v("s", name), "Device": v("o", DEV), "Type": v("s", "psk")}
        if kn is not None:
            o["KnownNetwork"] = v("o", f"/net/connman/iwd/k{kn}_psk")
        objs[f"{DEV}/n{i}_psk"] = {"net.connman.iwd.Network": o}
    return {"type": "a{oa{sa{sv}}}", "data": [objs]}


def ordered(nets):
    return {"type": "a(on)", "data": [[[f"{DEV}/n{i}_psk", sig] for i, sig in nets]]}


def real_client_cases():
    # the right shapes, as busctl prints them
    good = fake_busctl("busctl-good", f"""case "$*" in
*GetManagedObjects*) cat <<'EOF'
{json.dumps(managed(nets=[("Neighbour-Wifi-7", None), ("HomeNet", 0), ("CafeGuests", None)]))}
EOF
;;
*GetOrderedNetworks*) cat <<'EOF'
{json.dumps(ordered([(1, -5200), (0, -7100), (2, -8000)]))}
EOF
;;
*Station*Scan*) echo '{{"type":"","data":[]}}' ;;
*set-property*) echo "$@" >> {TMP}/props ;;
esac""")
    s = wififind.Client(busctl=good).snapshot()
    check("client-snapshot", s["device"] == DEV and s["powered"] and s["state"] == "disconnected" and s["total"] == 3
          and s["others"] == 2 and s["known"] == [{"id": "known#1", "autoconnect": True, "seen": True, "signal": -52}], str(s))
    check("client-scan-ok", wififind.Client(busctl=good).scan(DEV) == "ok")
    wififind.Client(busctl=good).set_powered(DEV, False)
    check("client-powered-argv", "Powered b false" in read(os.path.join(TMP, "props")), read(os.path.join(TMP, "props")))
    # the known network is not in the list
    other = fake_busctl("busctl-unseen", f"""case "$*" in
*GetManagedObjects*) cat <<'EOF'
{json.dumps(managed(nets=[("Neighbour-Wifi-7", None)]))}
EOF
;;
*GetOrderedNetworks*) cat <<'EOF'
{json.dumps(ordered([(0, -6000)]))}
EOF
;;
esac""")
    s = wififind.Client(busctl=other).snapshot()
    check("client-unseen", s["known"][0]["seen"] is False and s["others"] == 1, str(s))
    # card off: no Station
    off = fake_busctl("busctl-off", f"cat <<'EOF'\n{json.dumps(managed(powered=False))}\nEOF")
    s = wififind.Client(busctl=off).snapshot()
    check("client-card-off", s["device"] == DEV and s["powered"] is False and s["state"] == "", str(s))
    # no device at all (a computer with no wifi)
    nodev = fake_busctl("busctl-nodev", """echo '{"type":"a{oa{sa{sv}}}","data":[{"/net/connman/iwd":{}}]}'""")
    s = wififind.Client(busctl=nodev).snapshot()
    check("client-no-device", s["device"] is None, str(s))
    # errors by kind
    for name, script, kind in (("absent", "echo \"Call failed: The name net.connman.iwd was not provided by any .service files\" >&2; exit 1", "absent"),
                               ("noowner", "echo 'Failed to connect: No such file or directory' >&2; exit 1", "absent"),
                               ("busy", "echo 'Call failed: Operation already in progress (net.connman.iwd.Busy)' >&2; exit 1", "busy"),
                               ("other", "echo 'Call failed: boom' >&2; exit 1", "error"),
                               ("notjson", "echo 'hello'", "bad"),
                               ("empty", "true", "bad"),
                               ("trunc", "printf '{\"type\":\"a{oa{sa{sv}}}\",\"data\":[{\"/net/conn'", "bad"),
                               ("shape1", "echo '{\"type\":\"s\",\"data\":[\"x\"]}'", "bad"),
                               ("shape2", "echo '[1,2,3]'", "bad"),
                               ("shape3", "echo '{\"type\":\"x\",\"data\":[{\"/a\":5}]}'", None),
                               ("nul", "printf '\\000\\377{'", "error")):
        b = fake_busctl("busctl-" + name, script)
        try:
            r = wififind.Client(busctl=b).snapshot()
            got = None if kind is None else "no error"
            if kind is None:
                got = None
        except IwdError as e:
            got = e.kind
        except Exception as e:      # the snapshot may only raise IwdError
            got = "RAISED " + repr(e)
        check(f"client-{name}", got == kind, f"{got!r} wanted {kind!r}")
    b = fake_busctl("busctl-busy", "echo 'Call failed: Operation already in progress (net.connman.iwd.Busy)' >&2; exit 1")
    check("client-scan-busy-is-busy", wififind.Client(busctl=b).scan(DEV) == "busy")
    b = fake_busctl("busctl-scanfail", "echo 'Call failed: boom' >&2; exit 1")
    try:
        wififind.Client(busctl=b).scan(DEV)
        check("client-scan-error-raises", False)
    except IwdError as e:
        check("client-scan-error-raises", e.kind == "error")
    check("client-missing-binary", _kind(wififind.Client(busctl=os.path.join(TMP, "none")).snapshot) == "error")
    b = fake_busctl("busctl-slow", "sleep 5")
    check("client-timeout", _kind(wififind.Client(busctl=b, timeout=0.5).snapshot) == "error")
    # the list of networks fails (iwd busy scanning): the objects still say what is there
    half = fake_busctl("busctl-half", f"""case "$*" in
*GetManagedObjects*) cat <<'EOF'
{json.dumps(managed(nets=[("HomeNet", 0), ("Other", None)]))}
EOF
;;
*) echo 'Call failed: boom' >&2; exit 1 ;;
esac""")
    s = wififind.Client(busctl=half).snapshot()
    check("client-list-fails-objects-used", s["known"][0]["seen"] is True and s["others"] == 1 and s["known"][0]["signal"] is None, str(s))
    # garbage inside the objects never crashes the service (it traces and goes on)
    for name, body in (("g1", {"type": "a{oa{sa{sv}}}", "data": [{DEV: {"net.connman.iwd.Device": 5}}]}),
                       ("g2", {"type": "a{oa{sa{sv}}}", "data": [{DEV: 7}]}),
                       ("g3", {"type": "a{oa{sa{sv}}}", "data": [{DEV: {"net.connman.iwd.Device": {"Powered": v("b", True)},
                                                                       "net.connman.iwd.Station": {"State": 3}},
                                                           "/k": {"net.connman.iwd.KnownNetwork": "x"},
                                                           "/n": {"net.connman.iwd.Network": []}}]})):
        b = fake_busctl("busctl-" + name, f"cat <<'EOF'\n{json.dumps(body)}\nEOF")
        lines = []
        svc = Service(client=wififind.Client(busctl=b), monitor=NoMonitor(), clock=Clock(), out=lines.append,
                      run_dir=tempfile.mkdtemp(dir=TMP), probe=lambda: (False, False))
        try:
            for _ in range(3):
                svc.tick()
            ok = True
        except Exception as e:
            ok = False
            print("RAISED", repr(e))
        check(f"service-survives-{name}", ok)
    for name in ("notjson", "empty", "trunc", "shape1", "shape2", "nul", "absent", "other"):
        lines = []
        svc = Service(client=wififind.Client(busctl=os.path.join(TMP, "busctl-" + name)), monitor=NoMonitor(), clock=Clock(),
                      out=lines.append, run_dir=tempfile.mkdtemp(dir=TMP), probe=lambda: (False, False))
        try:
            s = [svc.tick() for _ in range(3)]
            ok = all(isinstance(x, (int, float)) and x > 0 for x in s)
        except Exception as e:
            ok = False
            print("RAISED", repr(e))
        check(f"service-survives-output-{name}", ok)
    # the hardware double's busctl (the format `osyr net` is tested against): a known network not heard until a scan
    state = os.path.join(TMP, "doubles.json")
    sc = json.load(open(os.path.join(ROOT, "tests", "doubles", "laptop.json")))
    for n in sc["wifi"]["networks"]:
        n["known"] = n["ssid"] == "Casa-Lopez"
    scen = os.path.join(TMP, "scenario.json")
    json.dump(sc, open(scen, "w"))
    os.environ["OSYR_DOUBLES_STATE"], os.environ["OSYR_DOUBLES_SCENARIO"] = state, scen
    try:
        c = wififind.Client(busctl=os.path.join(ROOT, "tests", "doubles", "busctl"))
        s = c.snapshot()
        check("double-known-not-heard-yet", s["device"] and s["powered"] and s["state"] == "disconnected"
              and len(s["known"]) == 1 and s["known"][0]["seen"] is False, str(s))
        check("double-scan", c.scan(s["device"]) == "ok")
        s = c.snapshot()
        check("double-heard-after-scan", s["known"][0]["seen"] is True and s["known"][0]["signal"] == -48 and s["others"] == 4, str(s))
        c.set_powered(s["device"], False)
        s = c.snapshot()
        check("double-powered-off", s["powered"] is False and s["state"] == "", str(s))
        c.set_powered(s["device"], True)
        check("double-powered-on", c.snapshot()["powered"] is True)
    finally:
        os.environ.pop("OSYR_DOUBLES_STATE", None)
        os.environ.pop("OSYR_DOUBLES_SCENARIO", None)


def _kind(fn):
    try:
        fn()
    except IwdError as e:
        return e.kind
    except Exception as e:
        return "RAISED " + repr(e)
    return None


def monitor_cases():
    # a fake gdbus that says one line after a moment, then another, then ends
    g = fake_busctl("gdbus-talk", "sleep 0.3; echo 'a signal'; sleep 0.3; echo 'another'; sleep 0.3")
    m = wififind.Monitor(argv=[g], respawn=1)
    t = time.monotonic()
    got = m.wait(5)
    check("monitor-wakes-on-a-line", got is True and time.monotonic() - t < 2, f"{got} {time.monotonic() - t:.2f}")
    m.wait(5)
    got = m.wait(5)
    check("monitor-wakes-when-it-ends", got is True and m.p is None, str(got))
    m.close()
    # silent: the timeout is the answer, and nothing is spawned again and again
    g = fake_busctl("gdbus-silent", f"echo started >> {TMP}/spawns; sleep 30")
    m = wififind.Monitor(argv=[g], respawn=30)
    t = time.monotonic()
    got = m.wait(0.5)
    check("monitor-times-out", got is False and 0.4 < time.monotonic() - t < 3, f"{got} {time.monotonic() - t:.2f}")
    m.wait(0.3)
    check("monitor-not-respawned-while-alive", read(os.path.join(TMP, "spawns")).count("started") == 1)
    m.close()
    check("monitor-close-ends-it", m.p is None)
    # one that dies at once (iwd absent): True, then it is not started again before `respawn`
    g = fake_busctl("gdbus-dies", f"echo x >> {TMP}/dies; exit 1")
    m = wififind.Monitor(argv=[g], respawn=2)
    check("monitor-dies-is-an-event", m.wait(3) is True)
    t = time.monotonic()
    m.wait(0.4)
    check("monitor-respawn-spaced", read(os.path.join(TMP, "dies")).count("x") == 1, read(os.path.join(TMP, "dies")))
    check("monitor-no-spawn-sleeps-not-spins", time.monotonic() - t >= 0.35)
    m.close()
    # a program that is not there
    m = wififind.Monitor(argv=[os.path.join(TMP, "nogdbus")], respawn=1)
    t = time.monotonic()
    check("monitor-missing-binary", m.wait(0.5) is False and time.monotonic() - t >= 0.4)
    m.close()
    # a burst of lines is one wake
    g = fake_busctl("gdbus-burst", "for i in 1 2 3 4 5 6 7 8 9 10; do echo $i; done; sleep 30")
    m = wififind.Monitor(argv=[g], respawn=30)
    check("monitor-burst", m.wait(3) is True)
    m.close()


# --- osyr net status ---------------------------------------------------------------------------------------------

def status_cases():
    d = tempfile.mkdtemp(dir=TMP)
    p = os.path.join(d, "state.json")
    now = 1.8e9
    base = {"v": 1, "t": now - 5, "looking": True, "why": "waiting", "since": now - 270, "seen": False, "others": 4,
            "nets": 4, "stopped": False, "known": 1}
    json.dump(base, open(p, "w"))
    st = wififind.read_state(p, now=now)
    check("state-read", st and st["others"] == 4)
    check("describe-one-network", wififind.describe(st, ["HomeNet"], now=now) == 'Looking for "HomeNet": not seen for 270 s (4 other networks heard).',
          wififind.describe(st, ["HomeNet"], now=now))
    check("describe-several", wififind.describe(st, ["A", "B"], now=now).startswith("Looking for the saved wifi networks: not seen for 270 s"))
    check("describe-no-names", wififind.describe(st, [], now=now).startswith("Looking for the saved wifi networks"))
    one = dict(base, others=1)
    check("describe-singular", "(1 other network heard)" in wififind.describe(one, ["X"], now=now))
    check("describe-seen", "heard it" in wififind.describe(dict(base, seen=True), ["X"], now=now))
    check("describe-stopped", "stopped asking for new scans after 15 minutes" in wififind.describe(dict(base, stopped=True), ["X"], now=now))
    check("describe-no-state", wififind.describe(None, ["X"]) is None)
    check("describe-no-laptop-word", "laptop" not in wififind.describe(st, ["X"], now=now).lower())
    json.dump(dict(base, t=now - 5000), open(p, "w"))
    check("state-stale-not-believed", wififind.read_state(p, now=now) is None)
    json.dump(dict(base, looking=False), open(p, "w"))
    check("state-not-looking", wififind.read_state(p, now=now) is None)
    for junk in ("", "{", "[1]", '{"looking":true}', '{"looking":true,"since":"x"}'):
        open(p, "w").write(junk)
        check(f"state-junk-{junk[:6]!r}", wififind.read_state(p, now=now) is None)
    check("state-missing", wififind.read_state(os.path.join(d, "none"), now=now) is None)
    # osyr net status says it where there is no link
    json.dump(dict(base, t=time.time(), since=time.time() - 120), open(p, "w"))
    saved = (wififind.RUN_DIR, net.iface_list, net.ip_json, net.iwd_objects)
    wififind.RUN_DIR = d
    os.rename(p, os.path.join(d, "state.json"))
    net.iface_list = lambda: [{"name": "wlan0", "type": "wifi", "state": "down", "mac": None, "ipv4": []}]
    net.ip_json = lambda *a: []
    objs = {DEV: {"net.connman.iwd.Device": {"Name": "wlan0", "Powered": True, "Mode": "station"},
                  "net.connman.iwd.Station": {"State": "disconnected", "Scanning": False}},
            "/net/connman/iwd/k0_psk": {"net.connman.iwd.KnownNetwork": {"Name": "HomeNet", "AutoConnect": True}}}
    net.iwd_objects = lambda: objs
    try:
        r = net.status(check_internet=False)
        check("net-status-no-link", r.code == "NET_NO_LINK" and "Not connected." in r.text, r.code)
        check("net-status-says-looking", 'Looking for "HomeNet": not seen for 12' in r.text and "(4 other networks heard)" in r.text, r.text)
        check("net-status-data", r.data.get("wifi_search", {}).get("others") == 4, str(r.data))
        check("net-status-hint-kept", r.hint == "Run: osyr net wifi scan", str(r.hint))
        os.unlink(os.path.join(d, "state.json"))
        r = net.status(check_internet=False)
        check("net-status-quiet-without-the-service", "Looking for" not in r.text and r.code == "NET_NO_LINK", r.text)
    finally:
        wififind.RUN_DIR, net.iface_list, net.ip_json, net.iwd_objects = saved


# --- what ships --------------------------------------------------------------------------------------------------

def unit_keys(text):
    out = {}
    for ln in text.splitlines():
        ln = ln.strip()
        if ln and not ln.startswith(("#", "[")) and "=" in ln:
            k, val = ln.split("=", 1)
            out.setdefault(k, []).append(val)
    return out


def shipped_cases():
    unit = read(os.path.join(OVERLAY, "etc", "systemd", "system", "osyr-wififind.service"))
    u = unit_keys(unit)
    check("unit-own-account", u.get("User") == ["osyr-wififind"] and u.get("Group") == ["osyr-wififind"], str(u.get("User")))
    check("unit-after-and-part-of-iwd", u.get("After") == ["iwd.service"] and u.get("PartOf") == ["iwd.service"]
          and u.get("Wants") == ["iwd.service"], str(u))
    for k, val in (("NoNewPrivileges", "yes"), ("ProtectSystem", "strict"), ("ProtectHome", "yes"), ("PrivateTmp", "yes"),
                   ("PrivateDevices", "yes"), ("ProtectKernelTunables", "yes"), ("ProtectKernelModules", "yes"),
                   ("ProtectKernelLogs", "yes"), ("ProtectControlGroups", "yes"), ("RestrictRealtime", "yes"),
                   ("LockPersonality", "yes"), ("RestrictAddressFamilies", "AF_UNIX"), ("IPAddressDeny", "any"),
                   ("CapabilityBoundingSet", ""), ("RuntimeDirectory", "osyr-wififind"), ("SyslogIdentifier", "osyr-wififind")):
        check(f"unit-{k}", u.get(k) == [val], str(u.get(k)))
    check("unit-restart-spaced", u.get("Restart") == ["on-failure"] and int(u.get("RestartSec", ["0"])[0].rstrip("s")) >= 10, str(u.get("RestartSec")))
    check("unit-no-root-no-writes", "ReadWritePaths" not in u and "User" in u)
    check("unit-starts", u.get("ExecStart") == ["/usr/lib/osyr/osyr-wififind"] and "WantedBy=multi-user.target" in unit)
    launcher = os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr-wififind")
    check("launcher-isolated-python", read(launcher).splitlines()[0] == "#!/usr/bin/python3 -I" and os.access(launcher, os.X_OK))
    users = [ln.split() for ln in read(os.path.join(ROOT, "board", "osyr", "users.txt")).splitlines() if ln.startswith("osyr-wififind")]
    check("account-system-netdev-no-login", users and users[0][:8] == ["osyr-wififind", "-1", "osyr-wififind", "-1", "!", "-", "/bin/false", "netdev"], str(users))
    check("preset-enables-it", "enable osyr-wififind.service" in read(os.path.join(OVERLAY, "etc", "systemd", "system-preset", "10-osyr.preset")))
    from osyr import live
    check("live-update-restarts-it", "osyr-wififind.service" in live.SERVICE_FILES.get("usr/lib/osyr/osyr-wififind", [])
          and "osyr-wififind.service" in live.SERVICE_FILES.get(live.LIB + "wififind.py", []))
    # iwd's own policy lets netdev (and not "everybody") call it
    pol = [os.path.join(os.path.expanduser("~/osyr/build/output/target"), "usr/share/dbus-1/system.d/iwd-dbus.conf")]
    for p in pol:
        if os.path.exists(p):
            check("iwd-policy-lets-netdev-in", 'group="netdev"' in read(p) and 'context="default"' in read(p))
    # the report collects the journal of the boot: the tag is in it, with no per-tag filter to add
    diag = read(os.path.join(OVERLAY, "usr", "bin", "osyr-diag"))
    check("diag-collects-the-whole-journal", "journalctl -b --no-pager -o short-monotonic" in diag and "journal-boot.txt" in diag)
    # the main.conf comment names the finder
    check("main-conf-comment", "osyr-wififind" in read(os.path.join(OVERLAY, "etc", "iwd", "main.conf")))
    # source rules: standard library only, no shell, no network, no secrets on a command line, no word 'laptop' in output
    src = read(os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr", "wififind.py"))
    check("no-shell-no-network", "shell=True" not in src and "import socket" not in src and "urllib" not in src)
    check("no-iw-no-rfkill-program", '"iw"' not in src and "'iw'" not in src and '"rfkill"' not in src)


def name_leak_cases():
    """Whatever iwd shows, the lines hold no network's name: a real busctl-shaped answer with names with odd characters."""
    names = ['Evil"Name\\n{"ev":"x"}', "café-wifi", "'; DROP", "HomeNet"]
    b = fake_busctl("busctl-names", f"""case "$*" in
*GetManagedObjects*) cat <<'EOF'
{json.dumps(managed(nets=[(names[0], None), (names[1], None), (names[2], None), (names[3], 0)], known=((names[3], True),)))}
EOF
;;
*GetOrderedNetworks*) cat <<'EOF'
{json.dumps(ordered([(0, -4000), (1, -5000), (2, -9000), (3, -5100)]))}
EOF
;;
esac""")
    lines = []
    clock = Clock()
    run = tempfile.mkdtemp(dir=TMP)
    svc = Service(client=wififind.Client(busctl=b), monitor=NoMonitor(), clock=clock, out=lines.append, run_dir=run,
                  probe=lambda: (False, False))
    for _ in range(12):
        svc.tick()
        clock.t += 10
    blob = "\n".join(lines) + read(os.path.join(run, "state.json"))
    check("names-none-in-trace", not any(n in blob for n in names) and "DROP" not in blob and "caf" not in blob, blob[:300])
    check("names-lines-parse", all(json.loads(l)["ev"] for l in lines))


for fn in (found_at_once, the_17_dec_timeline, switched_off_by_the_person, no_known_networks, wired_cable, connecting_by_hand,
           iwd_trouble, resume_from_suspend, fifteen_minutes, reset_rate_limit, crash_in_the_reset, the_loop_survives,
           real_client_cases, monitor_cases, status_cases, shipped_cases, name_leak_cases):
    try:
        fn()
    except Exception as e:           # a case that cannot run is a failure, not a crash
        import traceback
        traceback.print_exc()
        check(fn.__name__, False, repr(e))

shutil.rmtree(TMP, ignore_errors=True)
if bad:
    print(f"{len(bad)} failed: {', '.join(bad)}")
    sys.exit(1)
print("wififind cases: ok")
