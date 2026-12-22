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


def fresh():
    shutil.rmtree(TMP, ignore_errors=True)
    for d in ("sys/class/bluetooth", "sys/devices/pci0/usb1/1-10", "var/lib/osyr", "run/osyr",
              "sys/bus/usb/devices/usb1/1-0:1.0/usb1-port10"):
        os.makedirs(os.path.join(TMP, d))
    os.symlink("../../devices/pci0/usb1", os.path.join(TMP, "sys/bus/usb/devices/usb1x"))
    dev = os.path.join(TMP, "sys/devices/pci0/usb1/1-10")
    for f, v in (("idVendor", "0bda"), ("idProduct", "b00c"), ("authorized", "1")):
        open(os.path.join(dev, f), "w").write(v + "\n")
    open(os.path.join(TMP, "sys/bus/usb/devices/usb1/1-0:1.0/usb1-port10/disable"), "w").write("0\n")


def adapter(on):
    link = os.path.join(TMP, "sys/class/bluetooth/hci0")
    if os.path.lexists(link):
        os.unlink(link)
    if on:
        d = os.path.join(TMP, "sys/devices/pci0/usb1/1-10/1-10:1.0/bluetooth/hci0")
        os.makedirs(d, exist_ok=True)
        os.symlink(d, link)


def usb_listed(on):
    p = os.path.join(TMP, "sys/bus/usb/devices")
    link = os.path.join(p, USB)
    if os.path.lexists(link):
        os.unlink(link)
    if on:
        os.symlink(os.path.join(TMP, "sys/devices/pci0/usb1/1-10"), link)


class Sim:
    """The commands the program runs; `cure` is what brings the adapter back: 'reload', 'port' or None."""

    def __init__(self, cure):
        self.cure, self.cmds, self.writes = cure, [], []
        self.loaded = True

    def run(self, argv, timeout=20):
        self.cmds.append(list(argv))
        if argv[-1] == "btusb" and "-r" not in argv:
            self.loaded = True
            if self.cure == "reload" and self.reloaded:
                adapter(True)
        if argv[-2:] == ["-r", "btusb"]:
            self.loaded = False
            self.reloaded = True
        return 0, ""

    reloaded = False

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


def run_mode(mode):
    return m.main([mode])


# --- before sleep: records, and unloads btusb only where it is known to vanish
fresh()
adapter(True)
s = Sim(None)
install(s)
run_mode("pre")
seen = open(os.path.join(TMP, "run/osyr/bt-seen")).read()
check("pre: records the usb port and id in this boot's file", "usb=1-10" in seen and "id=0bda:b00c" in seen, seen)
check("pre: and the computer's file", os.path.exists(os.path.join(TMP, "var/lib/osyr/bt-adapter")))
check("pre: the id on the list: btusb unloaded", ["/usr/sbin/modprobe", "-r", "btusb"] in s.cmds, s.cmds)
check("pre: remembers it unloaded it", os.path.exists(os.path.join(TMP, "run/osyr/bt-unloaded")))

fresh()
adapter(True)
open(os.path.join(TMP, "sys/devices/pci0/usb1/1-10/idVendor"), "w").write("1234\n")
open(os.path.join(TMP, "sys/devices/pci0/usb1/1-10/idProduct"), "w").write("5678\n")
s = Sim(None)
install(s)
run_mode("pre")
check("pre: another adapter: btusb left alone", not any(c[:2] == ["/usr/sbin/modprobe", "-r"] for c in s.cmds), s.cmds)
open(os.path.join(TMP, "var/lib/osyr/bt-lost"), "w").write("id=1234:5678\n")
s = Sim(None)
install(s)
run_mode("pre")
check("pre: an adapter lost once here: btusb unloaded", ["/usr/sbin/modprobe", "-r", "btusb"] in s.cmds, s.cmds)
open(os.path.join(TMP, "var/lib/osyr/bt-lost"), "w").write("id=9999:9999\n")
s = Sim(None)
install(s)
run_mode("pre")
check("pre: the lost record is of another adapter: left alone", not any(c[:2] == ["/usr/sbin/modprobe", "-r"] for c in s.cmds))

fresh()
s = Sim(None)
install(s)
run_mode("pre")
check("pre: no adapter: nothing recorded, nothing unloaded",
      not os.path.exists(os.path.join(TMP, "run/osyr/bt-seen")) and logs(s) == ["before sleep: no adapter"], s.cmds)

# --- after resume: the preventive unload is undone, and a vanished adapter is brought back, step by step
fresh()
adapter(True)
install(Sim(None))
run_mode("pre")
adapter(False)
usb_listed(False)
s = Sim("reload")
install(s)
run_mode("post")
check("post: btusb loaded again after our unload", ["/usr/sbin/modprobe", "btusb"] in s.cmds, s.cmds)

fresh()
adapter(True)
s0 = Sim(None)
install(s0)
m.remember("1-10", "1234:5678")        # (an adapter that is not on the list)
adapter(False)
usb_listed(False)
s = Sim("reload")
install(s)
run_mode("post")
l = logs(s)
check("post: vanished adapter, the reload brings it back: first step only",
      any("step reload-btusb" in x for x in l) and not any("port" in x for x in l) and m.adapters() == ["hci0"], l)
check("post: an adapter lost once is recorded", open(os.path.join(TMP, "var/lib/osyr/bt-lost")).read().strip() == "id=1234:5678")

fresh()
adapter(True)
install(Sim(None))
m.remember("1-10", "1234:5678")
adapter(False)
usb_listed(False)
s = Sim("port")
install(s)
run_mode("post")
l = logs(s)
check("post: the reload fails, the port's power cycle works (disable 1 then 0)",
      s.writes == [("sys/bus/usb/devices/usb1/1-0:1.0/usb1-port10/disable", "1"),
                   ("sys/bus/usb/devices/usb1/1-0:1.0/usb1-port10/disable", "0")] and m.adapters() == ["hci0"], (s.writes, l))
check("post: each step is logged, in order",
      [x for x in l if x.startswith("step ") and "missing" not in x] == ["step reload-btusb", "step port-power-cycle"], l)

fresh()
adapter(True)
install(Sim(None))
m.remember("1-10", "1234:5678")
adapter(False)
usb_listed(True)      # still listed: the one device is re-authorized before the port
s = Sim("port")
install(s)
run_mode("post")
check("post: a listed device is re-authorized (0 then 1) before the port is cycled",
      [w[1] for w in s.writes[:2]] == ["0", "1"] and s.writes[0][0].endswith("1-10/authorized"), s.writes)

fresh()
adapter(True)
install(Sim(None))
m.remember("1-10", "1234:5678")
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
check("post: no adapter before and none now: no recovery tried",
      not any(c[:2] == ["/usr/sbin/modprobe", "-r"] for c in s.cmds), s.cmds)

# --- by hand
fresh()
adapter(True)
install(Sim(None))
m.remember("1-10", "0bda:b00c")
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

# --- safety of the values read from files
fresh()
open(os.path.join(TMP, "var/lib/osyr/bt-adapter"), "w").write("usb=../../etc\nid=zz\n")
check("a record with a path in it is ignored", m.record(os.path.join(TMP, "var/lib/osyr/bt-adapter")) == (None, None))
check("port_dir of a name builds only fixed paths", m.port_dir("1-10") is not None and m.port_dir("1-4.2") is None)

# --- the hook: pre is synchronous, post starts the service without waiting; real shell
text = open(HOOK).read()
check("hook: post only starts the unit, without waiting", "start osyr-bt-recover.service" in text and "--no-block" in text)
check("hook: nothing is read but $1", "$2" not in text and "read " not in text)
for w in ("pre", "post"):
    p = subprocess.run(["sh", "-n", HOOK], capture_output=True, text=True)
check("hook: shell syntax", p.returncode == 0, p.stderr)
unit = open(os.path.join(OVERLAY, "etc/systemd/system/osyr-bt-recover.service")).read()
check("unit: oneshot, runs post, with its own sandbox",
      "Type=oneshot" in unit and "ExecStart=/usr/lib/osyr/osyr-bt-recover post" in unit and "NoNewPrivileges=yes" in unit)
note = open(os.path.join(OVERLAY, "etc/systemd/system/bluetooth.service.d/osyr-bt-note.conf")).read()
check("bluetooth drop-in: the note's failure never fails bluetooth", "ExecStartPost=-/usr/lib/osyr/osyr-bt-recover note" in note)
check("program: mode bits", os.access(PROG, os.X_OK) and os.access(HOOK, os.X_OK))

print(f"{TOTAL - len(bad)}/{TOTAL} btrecover cases pass")
sys.exit(1 if bad else 0)
