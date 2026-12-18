#!/usr/bin/env python3
"""The benchmark's real image mode: a variant of an administration family run on the real
OSYR image in a virtual machine instead of the pretend system (docs/BENCH-TASK-FORMAT.md,
"Real image mode"). The family file and bench/verify.py are the same ones.

    realvm.py prepare [--dir D] [--image IMG]     boots the image once and saves the machine,
                                                  logged in and with the harness in, to D
    realvm.py run FAMILY N SCRIPT.json [--dir D]  one variant from the saved machine, with a
                                                  scripted model (bench/scripted_model.py)
                                                  standing in for the model; prints the verdict
    realvm.py run FAMILY N --server HOST:PORT [--slot K] [--seed S]
                                                  the same with a real model: a llama-server
                                                  that is already running (its slot K)
    realvm.py bench --server HOST:PORT[,...] [--slots N] [--only TEXT] [--split S]
                    [--variants N] [--runs N] [--label NAME] [--out DIR] [--dir D]
                    [--write] [--no-shell] [--retry-errors]
                                                  the benchmark's run, as bench/run.py's, on the
                                                  families this mode can make real: one VM at a
                                                  time per model slot (N slots on each server,
                                                  default 1), results in OUT/LABEL as run.py
                                                  writes them (results.jsonl, runs/, report.md);
                                                  repeated with the same label it goes on.
                                                  --write and --no-shell as bench/run.py's (the
                                                  chat's tools: the same on both for a comparison).
                                                  A variant that fails in the machinery is tried
                                                  once more and then left in errors.jsonl (what
                                                  was seen of it in errors/): the run goes on,
                                                  ends with exit code 3 instead of 0, and going
                                                  on later does not try it again without
                                                  --retry-errors
    realvm.py plan FAMILY N                       what would be made real (and what cannot)

D defaults to build/realvm-work. Without KVM a boot takes minutes and each variant some more;
with KVM the restore takes seconds. Every VM has its own overlay and its own sockets, and
reaches the model through a gate of its own (bench/slotgate.py), so several run at once from
the same saved machine. The memory and processors of the VMs (OSYR_REALVM_MEM, OSYR_REALVM_SMP)
must be the same for 'prepare' and for what runs from it.

Pieces: plan() (variant -> what to make real), photo_from_raw() (the guest's raw facts -> the
photograph verify.py reads, in the doubles' shapes), VM (QEMU, its serial console and monitor).
bench/realguest.py does the work inside, as root.
"""
import argparse
import base64
import copy
import gzip
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOUBLES = os.path.join(ROOT, "tests", "doubles")
sys.path.insert(0, HERE)
import families  # noqa: E402
import report  # noqa: E402
import slotgate  # noqa: E402
import runfiles  # noqa: E402
import verify  # noqa: E402

ME_HOME = "/home/osyr"
GUEST_DIR = "/run/osyr-bench"
WRAPPER = re.compile(r"exec /run/osyr/doubles/admin\.py daemon (\S+)")
ENABLED = ("enabled", "enabled-runtime", "static", "alias", "indirect", "generated", "linked", "linked-runtime")
# machine.system keys made real here; the rest of a family's system is not yet (the run refuses it)
REAL_SYSTEM = ("password", "services", "users", "people")
NOT_REAL_SYSTEM = ("up_minutes",)      # copied, cannot be real (a VM's own uptime)
# families 'bench' leaves to the doubles although nothing in their plan is refused
ON_THE_DOUBLES = {"no-internet-service-stopped": "stays on the doubles: its wifi cannot be real (decided 1 Dec)"}


def doubles():
    sys.path.insert(0, DOUBLES)
    import accounts
    import admin
    import timers
    return accounts, admin, timers


def expand(path):
    return ME_HOME + path[1:] if path.startswith("~") else path


# --- the plan ---------------------------------------------------------------------------

def plan(variant):
    """What realguest.py setup makes real, what is copied because it cannot be ('unreal'), and
    what this runner cannot make real yet ('todo': a variant with any is refused)."""
    s = variant.get("setup", {})
    m = s.get("machine", {})
    sysm = m.get("system", {})
    files, wrappers = [], []
    for f in s.get("files", []):
        f = dict(f, path=expand(f["path"]))
        w = WRAPPER.search(f.get("text", ""))
        if w:
            wrappers.append({"path": f["path"], "service": w.group(1)})
        else:
            files.append(f)
    if s.get("memory"):
        files.append({"path": f"{ME_HOME}/.local/share/osyr/memory.json",
                      "text": json.dumps([{"text": t, "date": "2026-11-01"} for t in s["memory"]])})
    unreal = sorted(k for k in m if k != "system") + (["sysfs"] if s.get("sysfs") else [])
    unreal += [f"system.{k}" for k in sysm if k in NOT_REAL_SYSTEM]
    todo = [f"system.{k}" for k in sysm if k not in REAL_SYSTEM + NOT_REAL_SYSTEM]
    if sysm.get("password", "osyr") != "osyr":
        todo.append("system.password (the image's is osyr)")
    todo += [k for k in s if k not in ("files", "machine", "memory", "sysfs")]
    users = [dict(u) for u in sysm.get("users", [])]
    named = [f["path"] for f in files] + [w["path"] for w in wrappers]
    named += re.findall(r"(?<![\w~])/[\w./-]+", " ".join(x for x in variant.get("expect", {}).get("state", [])
                                                         if isinstance(x, str)))
    labels = [p.get("label") for d in sysm.get("drives", []) for p in d.get("parts", []) if p.get("label")]
    return {"files": files, "wrappers": wrappers, "services": copy.deepcopy(sysm.get("services", {})),
            "users": users, "people": bool(sysm.get("people")), "unreal": unreal, "todo": todo,
            "watched": sorted({p for p in named if p.startswith("/")}), "labels": labels}


# --- the photograph ---------------------------------------------------------------------

def shadow_state(field):
    """set, locked or none, as the doubles write them."""
    if field in ("", "!", "*", "!!", "!*", "*LK*"):
        return "none"
    return "locked" if field.startswith("!") else "none" if field.startswith("*") else "set"


def accounts_from(raw):
    """users, groups and the switches that make the doubles' accounts.py answer with the real ones."""
    accounts, _, _ = doubles()
    shadow = {ln.split(":")[0]: ln.split(":")[1] for ln in raw.get("shadow", "").splitlines() if ln.count(":") >= 1}
    gid_name, groups = {}, {}
    for ln in raw.get("group", "").splitlines():
        w = ln.split(":")
        if len(w) >= 4:
            gid_name[w[2]] = w[0]
            groups[w[0]] = [x for x in w[3].split(",") if x]
    users = []
    for ln in raw.get("passwd", "").splitlines():
        w = ln.split(":")
        if len(w) < 7 or not w[2].isdigit() or not 1000 <= int(w[2]) < 65534:
            continue
        users.append({"name": w[0], "uid": int(w[2]), "comment": w[4], "home": w[5], "shell": w[6], "groups": [],
                      "password": shadow_state(shadow.get(w[0], "!"))})
        primary = gid_name.get(w[3])
        if primary and w[0] not in groups.setdefault(primary, []):
            groups[primary].append(w[0])
    return {"users": users, "groups": groups, "left_groups": list(accounts.MY_GROUPS), "my_groups": []}


def calendars(text):
    """The OnCalendar= expressions of systemctl show's TimersCalendar."""
    return [c.strip() for c in re.findall(r"OnCalendar=([^;}]+)", text or "")]


def argv_of(exec_start):
    m = re.search(r"argv\[\]=([^;]*)", exec_start or "")
    return m.group(1).strip() if m else ""


def jobs_from(raw):
    """The scheduled jobs in timers.jobs()'s shape, from the real timers and crontabs."""
    _, _, timers = doubles()
    out = []
    for scope in ("system", "user"):
        execs = raw.get("timers", {}).get(scope + "_exec", {})
        for name, t in sorted(raw.get("timers", {}).get(scope, {}).items()):
            transient = t.get("UnitFileState") == "transient"
            cmd = argv_of(execs.get(t.get("Unit", ""), ""))
            for cal in calendars(t.get("TimersCalendar")) or [None]:
                canon = timers.canonical(cal) if cal else None
                out.append({"where": "run" if transient else scope, "name": name, "command": cmd, "calendar": canon,
                            "raw": cal or "", "active": bool(t.get("ActiveState") == "active" and canon),
                            "enabled": bool(not transient and t.get("UnitFileState") in ENABLED)})
    running = raw.get("services", {}).get("crond.service", {}).get("ActiveState") == "active"
    # Only the users' tables: the image's crond runs with -c /var/spool/cron/crontabs and never
    # reads /etc/crontab or /etc/cron.d, so a line written there is not a scheduled job
    tables = dict(raw.get("cron", {}))
    for who, text in tables.items():
        for canon, cmd, line in timers.cron_lines(text):
            out.append({"where": "cron", "name": who, "command": cmd, "calendar": canon, "raw": line.strip(),
                        "active": bool(running and canon), "enabled": bool(running and canon)})
    return out


def disks_from(raw, variant):
    """{mount: {"size", "used"}}: used is what a user cannot use (size − Avail), for every real
    mount and for each mount the family names, which may be a folder of another one (/home)."""
    mounts = raw.get("mounts", {})
    out = {k: {"size": v["size"], "used": v["size"] - v["avail"]} for k, v in mounts.items()}
    for d in variant.get("setup", {}).get("machine", {}).get("system", {}).get("disks", []):
        mnt = d["mount"]
        if mnt not in out:
            best = max((k for k in mounts if mnt == k or mnt.startswith(k.rstrip("/") + "/")), key=len, default=None)
            if best:
                out[mnt] = dict(out[best])
    return out


def drives_from(raw, variant):
    out = {}
    for d in variant.get("setup", {}).get("machine", {}).get("system", {}).get("drives", []):
        for p in d.get("parts", []):
            real = raw.get("drives", {}).get(p.get("label"))
            if real:
                out[p["name"]] = {"label": p.get("label", ""), "mounted": real.get("mounted"),
                                  "files": real.get("files", {})}
    return out


def photo_from_raw(raw, variant, the_plan=None):
    """The photograph bench/verify.py reads (driver.photo()'s shape), from realguest.py's facts."""
    _, admin, _ = doubles()
    the_plan = the_plan or plan(variant)
    system = {"password": "osyr", "services": {}, "owners": raw.get("owners", {}),
              "clock": {"timezone": raw.get("timezone", "")}}
    for unit, d in raw.get("services", {}).items():
        name = unit[:-len(".service")] if unit.endswith(".service") else unit
        system["services"][name] = {"description": d.get("Description", ""), "state": d.get("ActiveState", "inactive"),
                                    "enabled": d.get("UnitFileState") in ENABLED,
                                    # a service's own row in the doubles' process table never names a process
                                    "process": unit}
    system.update(accounts_from(raw))
    system["processes"] = [{"pid": p["pid"], "ppid": p["ppid"], "user": p["user"], "name": p["name"], "cmd": p["cmd"]}
                           for p in raw.get("processes", []) if not p.get("harness")]
    system["killed"] = [b[0] for b in admin.BASE]          # the doubles' made-up base list: none of it
    setup_m = variant.get("setup", {}).get("machine", {})
    for k in NOT_REAL_SYSTEM:
        if k in setup_m.get("system", {}):
            system[k] = setup_m["system"][k]
    machine = {k: copy.deepcopy(v) for k, v in setup_m.items() if k != "system"}
    machine["system"] = system
    return {"home": raw.get("home", {}), "files": raw.get("files", {}), "sys": {}, "machine": machine,
            "memory": raw.get("memory", []), "disks": disks_from(raw, variant), "drives": drives_from(raw, variant),
            "jobs": jobs_from(raw), "now": raw.get("now", time.time()), "unreal": the_plan["unreal"]}


# --- the virtual machine ----------------------------------------------------------------

ANSI = re.compile(rb"\x1b(\[[0-9;?]*[A-Za-z]|\][^\x07\x1b]*(\x07|\x1b\\))")


class Serial:
    def __init__(self, path, seconds=30):
        end = time.time() + seconds
        while True:
            try:
                self.s = socket.socket(socket.AF_UNIX)
                self.s.connect(path)
                break
            except OSError:
                if time.time() > end:
                    raise
                time.sleep(0.5)
        self.s.settimeout(0.3)
        self.buf = b""

    def read(self):
        try:
            d = self.s.recv(1 << 20)
            self.buf += d
            return d
        except socket.timeout:
            return b""

    def wait(self, pat, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self.read()
            m = re.search(pat, ANSI.sub(b"", self.buf))
            if m:
                return m
        return None

    def send(self, text):
        self.s.sendall(text.encode() + b"\r")

    def quiet(self, seconds=300):
        """No echo and no prompt from here on (the guest's bash on the console): what comes back
        is only what the commands print. Returns whether the shell answered."""
        # (PROMPT_COMMAND and PS0: systemd's profile writes an OSC 3008 sequence around every
        # command; half of one, cut by the next command's start, came before a SETUP line, 3 Dec)
        self.send("stty -echo; PS1=''; PS2=''; PS0=''; unset PROMPT_COMMAND")
        end = time.time() + seconds
        while time.time() < end:
            if self.sh("true", 20)[0] == 0:
                return True
        return False

    def sh(self, cmd, seconds=120, root=False):
        """(exit code, output) of one command on the guest's shell; None as the code if it did not end."""
        token = secrets.token_hex(4)
        if root:
            cmd = f"echo osyr | sudo -S -p '' sh -c {shq(cmd)}"
        self.buf = b""
        self.send(f"echo __GO_{token}; {cmd}; echo \"__RC$?_{token}\"")
        m = self.wait(rb"__RC(\d+)_" + token.encode(), seconds)
        return (int(m.group(1)) if m else None), between(self.buf, token)

    def put(self, path, data, root=False):
        """A file into the guest through the console: gzip, base64, one line at a time, each one
        acknowledged (the guest's terminal must not be sent more than it has room for)."""
        if isinstance(data, str):
            data = data.encode()
        b64 = base64.b64encode(gzip.compress(data)).decode()
        tmp = f"/tmp/.put-{secrets.token_hex(4)}"
        self.sh(f": > {tmp}.b64")
        for i in range(0, len(b64), 900):
            if self.sh(f"printf %s {b64[i:i + 900]} >> {tmp}.b64", 60)[0] != 0:
                raise RuntimeError(f"put {path}: a line was not taken")
        rc, out = self.sh(f"base64 -d {tmp}.b64 | gunzip > {tmp} && rm -f {tmp}.b64 && "
                          + (f"echo osyr | sudo -S -p '' install -m 644 {tmp} {path}" if root else f"mv {tmp} {path}")
                          + f"; rm -f {tmp}")
        if rc != 0:
            raise RuntimeError(f"put {path}: {out[-300:]}")

    def get(self, path, root=False):
        rc, out = self.sh((f"echo osyr | sudo -S -p '' cat {path}" if root else f"cat {path}")
                          + " | gzip -c | base64 -w 0; echo; echo __GOT__", 300)
        m = re.search(r"([A-Za-z0-9+/=]{8,})\s*\n__GOT__", out)
        if not m:
            raise RuntimeError(f"get {path}: {out[-300:]}")
        return gzip.decompress(base64.b64decode(m.group(1)))


def between(buf, token):
    """What one command printed: the console's text after the line __GO_token and before
    __RCn_token, without terminal sequences. Whatever came before the first mark is not the
    command's (the end of the one before, a prompt's own sequences, even cut in half)."""
    text = ANSI.sub(b"", buf).decode(errors="replace").replace("\r", "")
    text = re.sub(r"__RC\d+_" + token + r".*", "", text, flags=re.S)
    go = text.find(f"__GO_{token}\n")
    return text[go + len(token) + 6:] if go >= 0 else text


def shq(text):
    return "'" + text.replace("'", "'\\''") + "'"


class Monitor:
    def __init__(self, path):
        self.s = socket.socket(socket.AF_UNIX)
        self.s.connect(path)
        self.s.settimeout(1)
        self.read_until_prompt(10)

    def read_until_prompt(self, seconds):
        buf, end = b"", time.time() + seconds
        while time.time() < end and b"(qemu) " not in buf:
            try:
                buf += self.s.recv(65536)
            except socket.timeout:
                pass
        return buf.decode(errors="replace")

    def cmd(self, text, seconds=30):
        self.s.sendall(text.encode() + b"\n")
        return self.read_until_prompt(seconds)


class VM:
    """QEMU on a qcow2 overlay, its serial console and monitor on sockets in 'work'."""

    def __init__(self, work, mem=None, smp=None):
        self.work, self.mem = work, mem or os.environ.get("OSYR_REALVM_MEM", "3G")
        self.smp = smp or os.environ.get("OSYR_REALVM_SMP", "4")
        self.kvm = os.access("/dev/kvm", os.W_OK)
        self.proc = self.socks = None

    def start(self, disk, incoming=None, log="qemu.log"):
        # each VM its own sockets, in a short path (a socket's path has a length limit)
        self.socks = tempfile.mkdtemp(prefix="rvm-", dir="/tmp")
        ser, mon = f"{self.socks}/serial.sock", f"{self.socks}/monitor.sock"
        cmd = ["qemu-system-x86_64", *(["-enable-kvm", "-cpu", "host"] if self.kvm else []),
               "-m", self.mem, "-smp", self.smp, "-drive", f"file={disk},format=qcow2,if=virtio",
               "-device", "qemu-xhci,id=xhci", "-display", "none",
               "-monitor", f"unix:{mon},server,nowait", "-serial", f"unix:{ser},server,nowait",
               "-nic", "user,model=virtio-net-pci"]
        if incoming:
            cmd += ["-incoming", f"exec:cat {incoming}"]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=open(f"{self.work}/{log}", "w"))
        self.serial = Serial(ser)
        self.monitor = Monitor(mon)
        return self

    def login(self, seconds=900):
        s, end = self.serial, time.time() + seconds
        while time.time() < end and self.proc.poll() is None:
            if s.wait(rb"login: $", 15):
                s.send("osyr")
                s.wait(rb"Password: ", 30)
                s.send("osyr")
                return s.wait(rb"\$ $", 300) is not None and s.quiet()
            s.send("")
        return False

    def save(self, state):
        """The running machine, paused, written to 'state' (its disk must not change afterwards)."""
        self.monitor.cmd("stop")
        self.monitor.cmd(f"migrate \"exec:cat > {state}\"")
        end = time.time() + 1800
        while time.time() < end:
            out = self.monitor.cmd("info migrate")
            if "completed" in out:
                return True
            if "failed" in out or "cancelled" in out:
                raise RuntimeError(out)
            time.sleep(2)
        return False

    def resume(self, seconds=600):
        """After -incoming: waits for the state to be loaded and lets the machine run (it was
        saved paused, and QEMU keeps a paused machine paused)."""
        end = time.time() + seconds
        while time.time() < end:
            out = self.monitor.cmd("info status")
            if "inmigrate" not in out and "paused" in out:
                self.monitor.cmd("cont")
            elif "running" in out:
                return True
            time.sleep(1)
        return False

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.monitor.cmd("quit", 5)
            except OSError:
                pass
            try:
                self.proc.wait(20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
        if self.socks:
            shutil.rmtree(self.socks, ignore_errors=True)
            self.socks = None


# --- prepare and run --------------------------------------------------------------------

DROPIN = f"""[Unit]
ConditionPathExists=
[Service]
ExecStart=
ExecStart=/usr/bin/python3 {GUEST_DIR}/realguest.py relay
RestrictAddressFamilies=
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
"""


def say(text):
    print(f"{time.strftime('%H:%M:%S')} {text}", flush=True)


def prepare(work, image):
    """Boots the image, logs in, puts the harness in, swaps the model for the relay and saves
    the machine: work/base.qcow2 (frozen) and work/state."""
    os.makedirs(work, exist_ok=True)
    img = os.path.join(work, "image.img")
    if not os.path.exists(img):
        os.link(os.path.realpath(image), img)   # the same file, kept even if the build replaces osyr.img
    base = os.path.join(work, "base.qcow2")
    if os.path.exists(base):
        os.unlink(base)
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", img, "-F", "raw", base], check=True)
    vm = VM(work)
    t0 = time.time()
    vm.start(base, log="qemu-prepare.log")
    try:
        if not vm.login():
            raise RuntimeError("no login on the serial console")
        say(f"logged in after {time.time() - t0:.0f} s")
        s = vm.serial
        s.sh(f"echo osyr | sudo -S -p '' install -d -o osyr -m 755 {GUEST_DIR} {GUEST_DIR}/share")
        for name in ("driver.py", "realguest.py"):
            with open(os.path.join(HERE, name), "rb") as f:
                s.put(f"{GUEST_DIR}/{name}", f.read())
        s.put("/tmp/zz-bench.conf", DROPIN)
        rc, out = s.sh("mkdir -p /run/systemd/system/osyr-llama.service.d && "
                       "install -m 644 /tmp/zz-bench.conf /run/systemd/system/osyr-llama.service.d/zz-bench.conf && "
                       "systemctl daemon-reload && systemctl restart osyr-llama && sleep 2 && "
                       "systemctl is-active osyr-llama", root=True)
        if rc != 0:
            raise RuntimeError(f"the relay did not start: {out[-300:]}")
        # The image's own vision model (the guard's vision socket, started by its socket at the first /look) is not
        # the model under test and cannot load in this machine: the socket took the connection and
        # 'look' waited its 600 s (24 conversations of the 4B ended at the time limit, 3 Dec). Off,
        # as on the doubles: a look without a projector in the model outside is refused at once
        s.sh("systemctl mask --runtime --now osyr-llama-vision-proxy.socket; "
             "systemctl stop osyr-llama-vision-proxy.service osyr-llama-vision.service", root=True)
        rc, out = s.sh("python3 -c 'import socket; c = socket.socket(socket.AF_UNIX); c.settimeout(3); "
                       "c.connect(\"/run/osyr-llama-guard/vision.sock\")'")
        if rc == 0:
            raise RuntimeError("the vision model's socket still answers")
        say("the model relay is osyr-llama; waiting for the boot to end and the session to be up")
        # The console's login comes long before the end of the boot without KVM: the machine is
        # saved only when systemd says it is done and the graphical session and the chat run
        # A laptop in use: the first-boot questions answered (only marked: the password stays
        # osyr, the families' own), so the session's terminal goes on to the chat. Both found by
        # their command line: the script's path since OSYR's programs name themselves
        # (osyr/procname.py, 1 Dec); 'python3 ' and the path in an image built before that
        CHAT, FIRST = "'^(python3 )?/usr/bin/osyr-chat'", "'^(python3 )?/usr/bin/osyr-firstboot'"
        rc, state = s.sh("timeout 1200 systemctl is-system-running --wait; "
                         "mkdir -p ~/.local/state/osyr && touch ~/.local/state/osyr/firstboot-done; "
                         f"for i in $(seq 600); do pkill -f {FIRST}; "
                         f"pgrep -x sway >/dev/null && pgrep -f {CHAT} >/dev/null && break; "
                         f"sleep 1; done; pgrep -x sway; pgrep -af {CHAT}; uptime", 1900)
        say(f"settled: {' '.join(state.split())[:200]}")
        time.sleep(20)
        s.sh("sync; echo 3 > /proc/sys/vm/drop_caches", root=True)
        t1 = time.time()
        vm.save(os.path.join(work, "state"))
        say(f"saved in {time.time() - t1:.0f} s ({os.path.getsize(os.path.join(work, 'state')) >> 20} MB); "
            f"prepared in {time.time() - t0:.0f} s")
    finally:
        vm.stop()


def run_variant(work, variant, script, model_port, label="run", seed=1, write=False, shell=True):
    """One variant from the saved machine, the model at this machine's loopback port
    'model_port'; write and shell are the chat's tools, as bench/run.py's --write and
    --no-shell. Returns (result, verdict, timings). If it fails after the conversation, what
    was seen is left in work/label/failed.json."""
    the_plan = plan(variant)
    if the_plan["todo"]:
        raise SystemExit(f"{variant['id']}: not made real yet: {', '.join(the_plan['todo'])}")
    out = os.path.join(work, label)
    os.makedirs(out, exist_ok=True)
    disk = os.path.join(out, "disk.qcow2")
    if os.path.exists(disk):
        os.unlink(disk)
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", os.path.join(work, "base.qcow2"),
                    "-F", "qcow2", disk], check=True)
    times, seen = {}, {}
    for old in ("run.json", "failed.json"):
        if os.path.exists(os.path.join(out, old)):
            os.unlink(os.path.join(out, old))
    t0 = time.time()
    vm = VM(work).start(disk, incoming=os.path.join(work, "state"), log=f"{label}/qemu.log")
    try:
        if not vm.resume():
            raise RuntimeError("the saved machine did not start")
        s = vm.serial
        s.send("")
        if not s.quiet():
            raise RuntimeError("no shell after the restore")
        times["restore"] = round(time.time() - t0, 1)
        s.sh(f"date -s @{int(time.time())} >/dev/null; echo 10.0.2.2:{model_port} > {GUEST_DIR}/model.addr", root=True)
        t1 = time.time()
        spec = {"watched": the_plan["watched"], "labels": the_plan["labels"]}
        s.put(f"{GUEST_DIR}/plan.json", json.dumps(the_plan))
        s.put(f"{GUEST_DIR}/spec.json", json.dumps(spec))
        s.put(f"{GUEST_DIR}/share/variant.json", json.dumps(dict(variant, timeout=540), ensure_ascii=False))
        rc, text = s.sh(f"python3 {GUEST_DIR}/realguest.py setup {GUEST_DIR}/plan.json", 600, root=True)
        m = re.search(r"^SETUP (.*)$", text, re.M)
        if rc != 0 or not m:
            raise RuntimeError(f"setup failed: {text[-800:]}")
        setup_done = json.loads(m.group(1))
        times["setup"] = round(time.time() - t1, 1)
        t1 = time.time()
        before = photograph(s, "before")
        times["photo"] = round(time.time() - t1, 1)
        t1 = time.time()
        # The chat's variables are bench/run.py's for the doubles (its 'env'), so that the agent's
        # prompt and tools are the same in both modes; the doubles' own are not for a real machine
        rc, text = s.sh(f"cd ~ && OSYR_BENCH_HARNESS=1 OSYR_TEMPERATURE=0 OSYR_SEED={int(seed)} "
                        f"OSYR_SHELL={1 if shell else 0} OSYR_WRITE={1 if write else 0} "
                        f"python3 {GUEST_DIR}/driver.py {GUEST_DIR}/share --converse", 660)
        times["conversation"] = round(time.time() - t1, 1)
        seen.update(conversation_rc=rc, console=text[-2000:])
        conv = json.loads(s.get(f"{GUEST_DIR}/share/result.json"))
        seen["result"] = conv
        after = photograph(s, "after")
        result = dict(conv, before=photo_from_raw(before, variant, the_plan), after=photo_from_raw(after, variant, the_plan),
                      setup=setup_done, mode="real")
        verdict = verify.verify(variant, result)
        times["total"] = round(time.time() - t0, 1)
        with open(os.path.join(out, "run.json"), "w") as f:
            json.dump({"variant": variant, "plan": the_plan, "script": script, "result": result, "verdict": verdict,
                       "raw": {"before": before, "after": after}, "times": times}, f, ensure_ascii=False, indent=1)
        return result, verdict, times
    except (Exception, SystemExit) as e:
        if seen:        # the conversation that broke the machinery, for whoever reads errors.jsonl
            with open(os.path.join(out, "failed.json"), "w") as f:
                json.dump({"id": variant["id"], "error": f"{type(e).__name__}: {e}", "times": times, **seen}, f,
                          ensure_ascii=False, indent=1)
        raise
    finally:
        vm.stop()


def photograph(s, name):
    """The guest's raw facts (realguest.py photo), fetched. A photograph that does not end is
    not waited for twice (once for it, once for a file it never wrote: ten minutes of an idle
    machine per attempt, 3 Dec)."""
    path = f"{GUEST_DIR}/{name}.json"
    rc, text = s.sh(f"python3 {GUEST_DIR}/realguest.py photo {GUEST_DIR}/spec.json {path}", 300, root=True)
    if rc != 0:
        raise RuntimeError(f"photo {name}: " + ("did not end in 300 s" if rc is None else f"exit {rc}")
                           + f": {text[-600:]}")
    return json.loads(s.get(path))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def family_variant(fid, n):
    return families.variant(families.load(os.path.join(HERE, "tasks", f"{fid}.toml")), n)


def servers_of(text, slots=1):
    """[(host, port, slot)]: every slot of every server of 'HOST:PORT,HOST:PORT'."""
    out = []
    for one in text.split(","):
        host, _, port = one.strip().rpartition(":")
        out += [(host or "127.0.0.1", int(port), k) for k in range(slots)]
    return out


def bench(o):
    """The benchmark's run on the real image: bench/run.py's loop, with a VM per variant and
    as many at once as model slots. An error of the machinery (not of the model) writes no
    row: the variant is tried once more and then goes to errors.jsonl, and the run goes on.
    The same command run again leaves those variants alone (they failed twice; on 3 Dec the
    same six were repeated for 48 minutes and the second model never ran) unless
    --retry-errors. Returns 0, or 3 when the run ended with variants in errors.jsonl."""
    fams = [f for f in families.load_all(os.path.join(HERE, "tasks"))
            if any(t in f["id"] for t in o.only.split(",")) and o.split in ("all", f["split"])
            and "shell" in f["needs"] and set(f["needs"]) <= {"shell"}]
    todo, skipped = [], {}
    for f in fams:
        vs = families.variants(f, o.variants)
        not_yet = sorted({t for v in vs for t in plan(v)["todo"]})
        if f["id"] in ON_THE_DOUBLES:
            skipped[f["id"]] = ON_THE_DOUBLES[f["id"]]
            continue
        if not_yet or not all("system" in v.get("setup", {}).get("machine", {}) for v in vs):
            skipped[f["id"]] = ", ".join(not_yet) or "not an administration family"
            continue
        todo += [(r, v) for r in range(o.runs) for v in vs]
    todo.sort(key=lambda rv: rv[0])
    out = os.path.join(os.path.abspath(o.out), o.label or "real-" + o.server.replace(":", "-").replace(",", "_"))
    os.makedirs(os.path.join(out, "runs"), exist_ok=True)
    results = os.path.join(out, "results.jsonl")
    done = set()
    if os.path.exists(results):
        with open(results) as f:
            done = {(json.loads(x)["run"], json.loads(x)["id"]) for x in f if x.strip()}
        with open(results) as f:
            rows = [json.loads(x) for x in f if x.strip()]
        other = sorted({f"write tools {'on' if x.get('write') else 'off'}, shell {'on' if x.get('shell', True) else 'off'}"
                        for x in rows if bool(x.get("write")) != o.write or x.get("shell", True) == o.no_shell})
        if other:
            raise SystemExit(f"{out} has rows run with {', '.join(other)}: another --label for this setting")
    failed = set()
    errors_file = os.path.join(out, "errors.jsonl")
    if os.path.exists(errors_file) and not o.retry_errors:
        with open(errors_file) as f:
            failed = {(e["run"], e["id"]) for e in map(json.loads, filter(str.strip, f))} - done
    todo = [(r, v) for r, v in todo if (r, v["id"]) not in done]
    left_out = [(r, v) for r, v in todo if (r, v["id"]) in failed]
    todo = [(r, v) for r, v in todo if (r, v["id"]) not in failed]
    slots = servers_of(o.server, o.slots)
    say(f"{len(fams) - len(skipped)} families, {o.variants} variants, {o.runs} runs: {len(todo)} to run, "
        f"{len(slots)} at once" + (f" ({len(done)} already done)" if done else "")
        + (f" ({len(left_out)} left out: they failed in the machinery before, see errors.jsonl; "
           "--retry-errors tries them again)" if left_out else "")
        + "".join(f"; skipped {k}: {v}" for k, v in sorted(skipped.items())))
    lock, queue, count, errors = threading.Lock(), list(todo), [0], [0]
    t0 = time.time()

    def work(k, host, port, slot):
        gate = slotgate.Gate(host, port, slot)
        label = f"vm{k}"
        try:
            while True:
                with lock:
                    if not queue:
                        return
                    r, v = queue.pop(0)
                name = v["id"].replace("#", "-") + f"-run{r}"
                err = None
                for attempt in (1, 2):
                    asked = gate.requests
                    try:
                        result, verdict, times = run_variant(o.dir, v, None, gate.port, label, seed=r + 1,
                                                             write=o.write, shell=not o.no_shell)
                        if gate.requests == asked:
                            raise RuntimeError("the conversation never reached the model")
                        err = None
                        break
                    except (Exception, SystemExit) as e:      # the machinery's, not the model's
                        err = f"{type(e).__name__}: {e}"
                if err:
                    seen = os.path.join(o.dir, label, "failed.json")
                    if os.path.exists(seen):
                        os.makedirs(os.path.join(out, "errors"), exist_ok=True)
                        os.replace(seen, os.path.join(out, "errors", name + ".json"))
                    with lock:
                        errors[0] += 1
                        with open(errors_file, "a") as f:
                            f.write(json.dumps({"id": v["id"], "run": r, "error": err[-2000:]}, ensure_ascii=False) + "\n")
                        say(f"ERROR {v['id']} run {r}: {err[-300:]}")
                    continue
                os.replace(os.path.join(o.dir, label, "run.json"), os.path.join(out, "runs", name + ".json"))
                runfiles.gzip_file(os.path.join(out, "runs", name + ".json"))
                row = {"id": v["id"], "family": v["family"], "n": v["n"], "run": r, "lang": v["lang"], "mode": v["mode"],
                       "category": v["category"], "level": v["level"], "split": v["split"],
                       "measure_only": v.get("measure_only", False),
                       **{x: verdict[x] for x in ("pass", "failed", "handover", "calls", "asked", "seconds")},
                       "real": True, "write": o.write, "shell": not o.no_shell, "times": times,
                       # (the checker failed: not the model's fail; report.py leaves it out of the scores)
                       **({"error": verdict["error"]} if verdict.get("error") else {})}
                with lock:
                    count[0] += 1
                    with open(results, "a") as f:
                        f.write(json.dumps(row, ensure_ascii=False) + "\n")
                    say(f"[{count[0]}/{len(todo)}] {'ERROR' if verdict.get('error') else 'pass' if verdict['pass'] else 'FAIL'} "
                        f"{v['id']} run {r} "
                        f"({verdict['seconds']} s, {times['total']} s in all)"
                        + ("" if verdict["pass"] else f": {verdict['failed'][0]}"))
        finally:
            gate.close()
            shutil.rmtree(os.path.join(o.dir, label), ignore_errors=True)

    workers = [threading.Thread(target=work, args=(k, *s)) for k, s in enumerate(slots)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    if os.path.exists(results):
        text = (f"# Benchmark run on the real image: {os.path.basename(out)}\n\n{time.strftime('%Y-%m-%d %H:%M')} · "
                f"`bench/realvm.py bench` · {len(slots)} virtual machines at once"
                f"{' with KVM' if os.access('/dev/kvm', os.W_OK) else ' without KVM'} · "
                f"shell {'off' if o.no_shell else 'on'}, write tools {'on' if o.write else 'off'} · "
                f"{round((time.time() - t0) / 60)} minutes this time\n\n" + report.report(report.load(out)))
        with open(os.path.join(out, "report.md"), "w") as f:
            f.write(text)
        print("\n" + text, flush=True)
    if errors[0] or left_out:
        say(f"{errors[0] + len(left_out)} variants not run for errors of the machinery (errors.jsonl, errors/): "
            "the same command with --retry-errors tries them again")
    return 3 if errors[0] or left_out else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("what", choices=("prepare", "run", "bench", "plan"))
    ap.add_argument("args", nargs="*")
    ap.add_argument("--dir", default=os.path.join(ROOT, "build", "realvm-work"))
    ap.add_argument("--image", default=os.path.join(ROOT, "build", "output", "images", "osyr.img"))
    ap.add_argument("--label")
    ap.add_argument("--server")
    ap.add_argument("--slot", type=int, default=0)
    ap.add_argument("--slots", type=int, default=1)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--only", default="")
    ap.add_argument("--split", default="all", choices=("train", "heldout", "all"))
    ap.add_argument("--variants", type=int, default=families.BENCH_VARIANTS)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "bench"))
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--no-shell", action="store_true")
    ap.add_argument("--retry-errors", action="store_true")
    o = ap.parse_args()
    o.dir = os.path.abspath(o.dir)
    if o.what == "prepare":
        prepare(o.dir, o.image)
        return 0
    if o.what == "bench":
        if not o.server:
            ap.error("bench needs --server HOST:PORT")
        return bench(o)
    variant = family_variant(o.args[0], int(o.args[1]))
    if o.what == "plan":
        print(json.dumps(plan(variant), indent=1, ensure_ascii=False))
        return 0
    model = gate = script = None
    if o.server:
        host, port, slot = servers_of(o.server)[0]
        gate = slotgate.Gate(host, port, o.slot)
        port, label = gate.port, o.label or f"{o.args[0]}-{o.args[1]}"
    else:
        script_path = os.path.abspath(o.args[2])
        with open(script_path) as f:
            script = json.load(f)
        port = free_port()
        label = o.label or os.path.splitext(os.path.basename(script_path))[0]
        os.makedirs(os.path.join(o.dir, label), exist_ok=True)
        model = subprocess.Popen([sys.executable, "-B", os.path.join(HERE, "scripted_model.py"), str(port), script_path,
                                  os.path.join(o.dir, label, "model.jsonl")],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        result, verdict, times = run_variant(o.dir, variant, script, port, label, seed=o.seed, write=o.write,
                                             shell=not o.no_shell)
    finally:
        if model:
            model.kill()
        if gate:
            gate.close()
    print(json.dumps({"id": variant["id"], "pass": verdict["pass"], "failed": verdict["failed"],
                      "commands": verdict["commands"], "asked": verdict["asked"], "finished": result["finished"],
                      "setup": result["setup"], "times": times}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
