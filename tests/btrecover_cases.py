#!/usr/bin/env python3
"""OSYR — the Bluetooth adapter that vanishes after sleep comes back (osyr-bt-recover; no root, no hardware).

Usage: tests/btrecover_cases.py     prints the cases that fail; exit code 1 if any.
A made-up /sys, /var/lib/osyr and /run/osyr (OSYR_BTREC_ROOT, honoured only when not root); the program's own `run`
is replaced by one that records the commands and re-creates the adapter at the step a case chooses (the "real" cure
of this laptop: a reload of btusb, or the port's power cycle).
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
PROG = os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr-bt-recover")
HOOK = os.path.join(OVERLAY, "usr", "lib", "systemd", "system-sleep", "osyr-bt-sleep")
bad = []
TOTAL = 0


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


TMP = tempfile.mkdtemp(prefix="osyr-btrec-")
os.environ["OSYR_BTREC_ROOT"] = TMP
os.environ["OSYR_BTREC_FAST"] = "1"
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
loader = importlib.machinery.SourceFileLoader("btrecover", PROG)
spec = importlib.util.spec_from_loader("btrecover", loader)
m = importlib.util.module_from_spec(spec)
loader.exec_module(m)

USB = "1-10"


def fresh(removable="fixed"):
    shutil.rmtree(TMP, ignore_errors=True)
    for d in ("sys/class/bluetooth", "sys/devices/pci0/usb1/1-10", "var/lib/osyr", "run/osyr", "sys/bus/usb/devices",
              "sys/bus/usb/devices/usb1/1-0:1.0/usb1-port10", "proc/sys/kernel/random"):
        os.makedirs(os.path.join(TMP, d))
    set_boot("boot-1")
    dev(USB, "0bda", "b00c", removable)
    open(os.path.join(TMP, "sys/bus/usb/devices/usb1/1-0:1.0/usb1-port10/disable"), "w").write("0\n")


def set_boot(b):
    open(os.path.join(TMP, "proc/sys/kernel/random/boot_id"), "w").write(b + "\n")


def dev(name, vid, pid, removable="fixed", cls="e0"):
    d = os.path.join(TMP, "sys/devices/pci0/usb1", name)
    os.makedirs(d, exist_ok=True)
    for f, v in (("idVendor", vid), ("idProduct", pid), ("authorized", "1"), ("removable", removable),
                 ("bDeviceClass", cls)):
        open(os.path.join(d, f), "w").write(v + "\n")


def listed(name, on):
    link = os.path.join(TMP, "sys/bus/usb/devices", name)
    if os.path.lexists(link):
        os.unlink(link)
    if on:
        os.symlink(os.path.join(TMP, "sys/devices/pci0/usb1", name), link)


def adapter(on, name="1-10"):
    link = os.path.join(TMP, "sys/class/bluetooth/hci0")
    if os.path.lexists(link):
        os.unlink(link)
    if on:
        d = os.path.join(TMP, "sys/devices/pci0/usb1", name, f"{name}:1.0/bluetooth/hci0")
        os.makedirs(d, exist_ok=True)
        os.symlink(d, link)
    listed(name, on)


class Sim:
    """The commands the program runs; `cure` is what brings the adapter back: 'reload', 'port' or None."""

    def __init__(self, cure):
        self.cure, self.cmds, self.writes = cure, [], []
        self.reloaded = False

    def run(self, argv, timeout=20):
        self.cmds.append(list(argv) + [f"timeout={timeout}"] if argv[-2:-1] == ["-r"] else list(argv))
        if argv[-2:] == ["-r", "btusb"]:
            self.reloaded = True
        elif argv[-1] == "btusb" and self.cure == "reload" and self.reloaded:
            adapter(True)
        return 0, ""

    def put(self, path, value):
        self.writes.append((os.path.relpath(path, TMP), value))
        if self.cure == "port" and path.endswith("/disable") and value == "0":
            adapter(True)
        return True


def install(sim):
    m.run = sim.run
    m.put = sim.put
    m.log = lambda text: sim.cmds.append(["log", text])


def logs(sim):
    return [c[1] for c in sim.cmds if c[0] == "log"]


def modprobes(s, *a):
    return any(c[:1 + len(a)] == ["/usr/sbin/modprobe", *a] for c in s.cmds)


def run_mode(mode):
    return m.main([mode])


def record(path):
    return open(os.path.join(TMP, path)).read()


def prime(vid_pid=("0bda", "b00c"), removable="fixed"):
    """An adapter seen before sleep (the records written), then gone."""
    adapter(True)
    install(Sim(None))
    run_mode("pre")
    adapter(False)


# --- before sleep: records, and unloads btusb only where it is known to vanish (with a 5 s limit)
fresh()
adapter(True)
s = Sim(None)
install(s)
run_mode("pre")
seen = record("run/osyr/bt-seen")
check("pre: records the port, id, removability and lostable in this boot's file", "dev=1-10 0bda:b00c fixed 1" in seen, seen)
check("pre: and the computer's file, with an expiry counter", "dev=1-10 0bda:b00c fixed 1" in record("var/lib/osyr/bt-adapter")
      and "missing=0" in record("var/lib/osyr/bt-adapter"))
check("pre: the id on the list: btusb unloaded, with a 5 s limit",
      ["/usr/sbin/modprobe", "-r", "btusb", "timeout=5"] in s.cmds, s.cmds)
check("pre: remembers it unloaded it", os.path.exists(os.path.join(TMP, "run/osyr/bt-unloaded")))

fresh()
adapter(True)
dev("1-10", "1234", "5678")
s = Sim(None)
install(s)
run_mode("pre")
check("pre: another adapter: btusb left alone", not modprobes(s, "-r"), s.cmds)
open(os.path.join(TMP, "var/lib/osyr/bt-lost"), "w").write("id=1234:5678\n")
s = Sim(None)
install(s)
run_mode("pre")
check("pre: an adapter lost once here: btusb unloaded", modprobes(s, "-r", "btusb"), s.cmds)
open(os.path.join(TMP, "var/lib/osyr/bt-lost"), "w").write("id=9999:9999\n")
s = Sim(None)
install(s)
run_mode("pre")
check("pre: the lost record is of another adapter: left alone, and dropped", not modprobes(s, "-r")
      and not os.path.exists(os.path.join(TMP, "var/lib/osyr/bt-lost")))

fresh()
s = Sim(None)
install(s)
run_mode("pre")
check("pre: no adapter: nothing recorded, nothing unloaded",
      not os.path.exists(os.path.join(TMP, "run/osyr/bt-seen")) and logs(s) == ["before sleep: no adapter"], s.cmds)

# --- several adapters are all recorded
fresh()
adapter(True)
dev("1-4", "0a12", "0001", "removable")
os.makedirs(os.path.join(TMP, "sys/devices/pci0/usb1/1-4/1-4:1.0/bluetooth/hci1"))
os.symlink(os.path.join(TMP, "sys/devices/pci0/usb1/1-4/1-4:1.0/bluetooth/hci1"), os.path.join(TMP, "sys/class/bluetooth/hci1"))
install(Sim(None))
run_mode("pre")
r = record("var/lib/osyr/bt-adapter")
check("two adapters: both recorded, the dongle not lostable", "dev=1-10 0bda:b00c fixed 1" in r and "dev=1-4 0a12:0001 removable 0" in r, r)

# --- after resume: the preventive unload is undone, and a vanished adapter is brought back, step by step
fresh()
prime()
s = Sim("reload")
install(s)
run_mode("post")
check("post: btusb loaded again after our unload", modprobes(s, "btusb"), s.cmds)

fresh()
dev("1-10", "1234", "5678")        # an adapter that is not on the list
adapter(True)
install(Sim(None))
run_mode("pre")
adapter(False)
s = Sim("reload")
install(s)
run_mode("post")
l = logs(s)
check("post: vanished adapter, the reload brings it back: first step only",
      any("step reload-btusb" in x for x in l) and not any("port" in x for x in l) and m.adapters() == ["hci0"], l)
check("post: an adapter lost once is recorded", record("var/lib/osyr/bt-lost").strip() == "id=1234:5678")

fresh()
dev("1-10", "1234", "5678")
adapter(True)
install(Sim(None))
run_mode("pre")
adapter(False)
listed("1-10", False)               # gone from the bus: the empty port is power-cycled
s = Sim("port")
install(s)
run_mode("post")
l = logs(s)
check("post: the reload fails, the empty port's power cycle works (disable 1 then 0)",
      s.writes == [("sys/bus/usb/devices/usb1/1-0:1.0/usb1-port10/disable", "1"),
                   ("sys/bus/usb/devices/usb1/1-0:1.0/usb1-port10/disable", "0")] and m.adapters() == ["hci0"], (s.writes, l))
check("post: each step is logged, in order",
      [x for x in l if x.startswith("step ") and "missing" not in x] == ["step reload-btusb", "step port-power-cycle"], l)

fresh()
adapter(True)
install(Sim(None))
run_mode("pre")
adapter(False)
listed("1-10", True)               # still listed with the recorded id: re-authorized first
s = Sim("port")
install(s)
run_mode("post")
check("post: the listed adapter device is re-authorized (0 then 1) before the port is cycled",
      [w[1] for w in s.writes[:2]] == ["0", "1"] and s.writes[0][0].endswith("1-10/authorized"), s.writes)

# HIGH 1: another device on the recorded port is never written to
for what, vid, pid, cls in (("a usb stick", "0951", "1666", "00"), ("a hub", "0bda", "b00c", "09"), ("a keyboard", "046d", "c31c", "00")):
    fresh()
    adapter(True)
    install(Sim(None))
    run_mode("pre")
    adapter(False)
    dev("1-10", vid, pid, "fixed", cls)
    listed("1-10", True)
    s = Sim("port")
    install(s)
    run_mode("post")
    check(f"post: {what} on the recorded port: nothing written to it, port not cycled",
          s.writes == [] and m.adapters() == [], (s.writes, logs(s)))
    check(f"post: {what}: only the btusb reload ran, and the log says why",
          modprobes(s, "-r", "btusb") and any("not touched" in x for x in logs(s)), logs(s))

# an unplugged dongle is not lost
fresh("removable")
dev("1-10", "0a12", "0001", "removable")
adapter(True)
install(Sim(None))
run_mode("pre")
adapter(False)
listed("1-10", False)
s = Sim("reload")
install(s)
run_mode("post")
check("post: a removable dongle that is gone is unplugged: nothing is tried",
      not modprobes(s, "-r") and not s.writes and any("unplugged" in x for x in logs(s)), s.cmds)
s = Sim("reload")
install(s)
check("reset: an unplugged dongle says so (BT_UNPLUGGED), nothing tried", run_mode("reset") == 1 and not s.writes
      and not modprobes(s, "-r"))
check("a dongle's record is not lostable for osyr bt", "dev=1-10 0a12:0001 removable 0" in record("var/lib/osyr/bt-adapter"))

# a non-USB adapter: only a restart helps, said clearly
fresh()
d = os.path.join(TMP, "sys/devices/platform/serial0/bluetooth/hci0")
os.makedirs(d)
os.symlink(d, os.path.join(TMP, "sys/class/bluetooth/hci0"))
install(Sim(None))
run_mode("pre")
check("a non-USB adapter is recorded as lostable", "dev=- - fixed 1" in record("var/lib/osyr/bt-adapter"))
os.unlink(os.path.join(TMP, "sys/class/bluetooth/hci0"))
s = Sim("reload")
install(s)
check("reset: a non-USB adapter: nothing tried, a failure (restart), not 'never seen'", run_mode("reset") == 1
      and not modprobes(s, "-r") and any("only a restart" in x for x in logs(s)))

fresh()
adapter(True)
install(Sim(None))
run_mode("pre")
adapter(False)
s = Sim(None)
install(s)
run_mode("post")
check("post: nothing works: ends without error and says a restart is needed",
      any("restart is needed" in x for x in logs(s)) and not os.path.exists(os.path.join(TMP, "var/lib/osyr/bt-lost")), logs(s))
check("post: nothing but the planned writes was touched (no controller, no hub)",
      all("disable" in w[0] or "authorized" in w[0] for w in s.writes) and not any("xhci" in w[0] for w in s.writes), s.writes)

fresh()
s = Sim(None)
install(s)
run_mode("post")
check("post: no adapter before and none now: no recovery tried", not modprobes(s, "-r"), s.cmds)

# --- by hand, and the lock
fresh()
adapter(True)
install(Sim(None))
run_mode("pre")
s = Sim(None)
install(s)
check("reset: the adapter is there: nothing is done", run_mode("reset") == 0 and not s.writes)
adapter(False)
s = Sim("reload")
install(s)
check("reset: a vanished adapter comes back", run_mode("reset") == 0 and m.adapters() == ["hci0"])
fresh()
s = Sim(None)
install(s)
check("reset: never seen here: refuses with BT_NEVER_SEEN", run_mode("reset") == 1)
check("reset: unknown word is a usage error", run_mode("junk") == 2 and m.main(["pre", "x"]) == 2)

fresh()
adapter(True)
install(Sim(None))
run_mode("pre")
adapter(False)
os.makedirs(os.path.join(TMP, "run/osyr"), exist_ok=True)
import fcntl  # noqa: E402
held = open(os.path.join(TMP, "run/osyr/bt-recover.lock"), "a")
fcntl.flock(held, fcntl.LOCK_EX)
s = Sim("reload")
install(s)
import io  # noqa: E402
import contextlib  # noqa: E402
out = io.StringIO()
with contextlib.redirect_stdout(out):
    rc = run_mode("reset")
check("reset while another recovery runs: BT_BUSY, nothing tried", rc == 1 and "BT_BUSY" in out.getvalue() and not s.cmds, out.getvalue())
rc = run_mode("post")
check("post while another recovery runs: does nothing", rc == 0 and not modprobes(s, "-r") and any("already running" in x for x in logs(s)))
held.close()
with contextlib.redirect_stdout(io.StringIO()):
    rc = run_mode("reset")
check("the lock is free again once it is closed", rc == 0 and m.adapters() == ["hci0"])

# a lock file that cannot be made (a directory sits on its path; no root needed): post and reset still run, and say so
for mode in ("post", "reset"):
    fresh()
    adapter(True)
    install(Sim(None))
    run_mode("pre")
    adapter(False)
    lockpath = os.path.join(TMP, "run/osyr/bt-recover.lock")
    if os.path.exists(lockpath):
        os.unlink(lockpath)
    os.makedirs(lockpath)
    s = Sim("reload")
    install(s)
    with contextlib.redirect_stdout(io.StringIO()):
        rc = run_mode(mode)
    check(f"{mode}: no lock file possible: still recovers, and logs that it runs without the lock",
          rc == 0 and m.adapters() == ["hci0"] and any("running without the lock: EISDIR" in x for x in logs(s)), logs(s))
    os.rmdir(lockpath)

# --- expiry of the record (the note, at every boot)
fresh()
adapter(True)
install(Sim(None))
run_mode("pre")
adapter(False)
for n in range(1, m.EXPIRE_BOOTS):
    set_boot(f"b{n}")
    install(Sim(None))
    run_mode("note")
    run_mode("note")        # (twice in one boot: counted once)
check("note: boots without the adapter are counted, the record stays until the limit",
      os.path.exists(os.path.join(TMP, "var/lib/osyr/bt-adapter")) and f"missing={m.EXPIRE_BOOTS - 1}" in record("var/lib/osyr/bt-adapter"),
      record("var/lib/osyr/bt-adapter"))
open(os.path.join(TMP, "var/lib/osyr/bt-lost"), "w").write("id=0bda:b00c\n")
set_boot("last")
install(Sim(None))
run_mode("note")
check("note: after the limit the record and the lost-record are forgotten",
      not os.path.exists(os.path.join(TMP, "var/lib/osyr/bt-adapter")) and not os.path.exists(os.path.join(TMP, "var/lib/osyr/bt-lost")))
fresh()
adapter(True)
install(Sim(None))
run_mode("pre")
open(os.path.join(TMP, "var/lib/osyr/bt-lost"), "w").write("id=0bda:b00c\n")
adapter(False)
dev("1-10", "0951", "1666", "removable", "00")
listed("1-10", True)
s = Sim(None)
install(s)
run_mode("note")
check("note: another device on the recorded port: the records are forgotten",
      not os.path.exists(os.path.join(TMP, "var/lib/osyr/bt-adapter")) and not os.path.exists(os.path.join(TMP, "var/lib/osyr/bt-lost"))
      and not s.writes, logs(s))
fresh()
adapter(True)
install(Sim(None))
run_mode("pre")
set_boot("b9")
run_mode("note")
check("note: the adapter is there: the counter is back to zero", "missing=0" in record("var/lib/osyr/bt-adapter"))
# --- M5: the recorded device is on its port but hci0 is not registered yet: the boot is not counted
fresh()
adapter(True)
install(Sim(None))
run_mode("pre")
adapter(False)
listed("1-10", True)    # (the USB device is there; only hci0 is not)
for n in range(1, m.EXPIRE_BOOTS + 3):
    set_boot(f"late{n}")
    install(Sim(None))
    run_mode("note")
check("note: device on its port, no hci0: never counted, the record stays",
      os.path.exists(os.path.join(TMP, "var/lib/osyr/bt-adapter")) and "missing=0" in record("var/lib/osyr/bt-adapter"),
      record("var/lib/osyr/bt-adapter"))
adapter(False)           # really gone: counted again
for n in range(1, m.EXPIRE_BOOTS + 1):
    set_boot(f"gone{n}")
    install(Sim(None))
    run_mode("note")
check("note: really gone: counted and forgotten at the limit", not os.path.exists(os.path.join(TMP, "var/lib/osyr/bt-adapter")))

# --- L1: an adapter whose removable is "unknown": reset recovers it, post leaves it as unplugged
fresh()
dev("1-10", "1234", "5678", "unknown")
adapter(True)
install(Sim(None))
run_mode("pre")
adapter(False)
s = Sim("reload")
install(s)
check("reset: removable unknown is recoverable", run_mode("reset") == 0 and modprobes(s, "-r"), logs(s))
fresh()
dev("1-10", "1234", "5678", "unknown")
adapter(True)
install(Sim(None))
run_mode("pre")
adapter(False)
s = Sim("reload")
install(s)
run_mode("post")
check("post: removable unknown stays taken as unplugged", not modprobes(s, "-r"), logs(s))
fresh()
dev("1-10", "0bda", "b00c")
adapter(True)
install(Sim(None))
run_mode("pre")
open(os.path.join(TMP, "var/lib/osyr/bt-lost"), "w").write("id=0bda:b00c\n")
dev("1-10", "1234", "5678")
install(Sim(None))
run_mode("note")
check("note: the id on the port changed: the old lost-record is dropped", not os.path.exists(os.path.join(TMP, "var/lib/osyr/bt-lost")))

# --- safety of the values read from files
fresh()
open(os.path.join(TMP, "var/lib/osyr/bt-adapter"), "w").write("dev=../../etc zz fixed 1\ndev=1-10 0bda:b00c weird 1\n")
check("a record with a path in it is ignored", m.devs(os.path.join(TMP, "var/lib/osyr/bt-adapter")) == [])
check("port_dir of a name builds only fixed paths", m.port_dir("1-10") is not None and m.port_dir("1-4.2") is None)

# --- the hook, the units
text = open(HOOK).read()
check("hook: post only starts the unit, without waiting", "start osyr-bt-recover.service" in text and "--no-block" in text)
check("hook: nothing is read but $1", "$2" not in text and "read " not in text)
p = subprocess.run(["sh", "-n", HOOK], capture_output=True, text=True)
check("hook: shell syntax", p.returncode == 0, p.stderr)
unit = open(os.path.join(OVERLAY, "etc/systemd/system/osyr-bt-recover.service")).read()
check("unit: oneshot, runs post, with its own sandbox",
      "Type=oneshot" in unit and "ExecStart=/usr/lib/osyr/osyr-bt-recover post" in unit and "NoNewPrivileges=yes" in unit)
check("unit: /run/osyr from RuntimeDirectory (kept), /sys narrowed to /sys/devices, none of /sys whole",
      "RuntimeDirectory=osyr" in unit and "RuntimeDirectoryPreserve=yes" in unit and "ReadWritePaths=-/sys/devices" in unit
      and not [l for l in unit.splitlines() if l.startswith("ReadWritePaths=") and l.rstrip().endswith(" /sys")])
note_unit = open(os.path.join(OVERLAY, "etc/systemd/system/osyr-bt-note.service")).read()
check("note unit: its own oneshot after bluetooth.service, hardened, running `note`",
      "Type=oneshot" in note_unit and "After=bluetooth.service" in note_unit and "ExecStart=/usr/lib/osyr/osyr-bt-recover note" in note_unit
      and "ProtectSystem=strict" in note_unit and "ReadWritePaths=/var/lib/osyr" in note_unit and "NoNewPrivileges=yes" in note_unit)
check("the note unit is wanted at every boot (a drop-in: updates deliver no links)",
      "Wants=osyr-bt-note.service" in open(os.path.join(OVERLAY, "etc/systemd/system/multi-user.target.d/10-osyr-bt-note.conf")).read())
check("no ExecStartPost inside bluetooth.service any more", not os.path.exists(os.path.join(OVERLAY, "etc/systemd/system/bluetooth.service.d")))
check("program: mode bits", os.access(PROG, os.X_OK) and os.access(HOOK, os.X_OK))

print(f"{TOTAL - len(bad)}/{TOTAL} btrecover cases pass")
sys.exit(1 if bad else 0)
