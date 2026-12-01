#!/usr/bin/env python3
"""The benchmark's real image mode: a variant of an administration family run on the real
OSYR image in a virtual machine instead of the pretend system (docs/BENCH-TASK-FORMAT.md,
"Real image mode"). The family file and bench/verify.py are the same ones.

    realvm.py prepare [--dir D] [--image IMG]     boots the image once and saves the machine,
                                                  logged in and with the harness in, to D
    realvm.py run FAMILY N SCRIPT.json [--dir D]  one variant from the saved machine, with a
                                                  scripted model (bench/scripted_model.py)
                                                  standing in for the model; prints the verdict
    realvm.py plan FAMILY N                       what would be made real (and what cannot)

D defaults to build/realvm-work. Without KVM a boot takes minutes and each variant some more;
with KVM the restore takes seconds. One VM at a time here; several at once is a loop over
'run' with --dir copies of nothing but the per-variant overlay (see the design).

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
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOUBLES = os.path.join(ROOT, "tests", "doubles")
sys.path.insert(0, HERE)
import families  # noqa: E402
import verify  # noqa: E402

ME_HOME = "/home/osyr"
GUEST_DIR = "/run/osyr-bench"
WRAPPER = re.compile(r"exec /run/osyr/doubles/admin\.py daemon (\S+)")
ENABLED = ("enabled", "enabled-runtime", "static", "alias", "indirect", "generated", "linked", "linked-runtime")
# machine.system keys made real here; the rest of a family's system is not yet (the run refuses it)
REAL_SYSTEM = ("password", "services", "users")
NOT_REAL_SYSTEM = ("up_minutes",)      # copied, cannot be real (a VM's own uptime)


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
            "users": users, "unreal": unreal, "todo": todo,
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
    tables = dict(raw.get("cron", {}))
    for path, text in raw.get("cron_files", {}).items():
        tables[path] = "\n".join(re.sub(r"^((?:\S+\s+){5})\S+\s+", r"\1", ln) for ln in text.splitlines())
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
        self.send("stty -echo; PS1=''; PS2=''")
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
        self.send(f"{cmd}; echo \"__RC$?_{token}\"")
        m = self.wait(rb"__RC(\d+)_" + token.encode(), seconds)
        text = ANSI.sub(b"", self.buf).decode(errors="replace").replace("\r", "")
        body = re.sub(r"__RC\d+_" + token + r".*", "", text, flags=re.S)
        return (int(m.group(1)) if m else None), body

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
        self.proc = None

    def start(self, disk, incoming=None, log="qemu.log"):
        ser, mon = f"{self.work}/serial.sock", f"{self.work}/monitor.sock"
        for p in (ser, mon):
            if os.path.exists(p):
                os.unlink(p)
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


# --- prepare and run --------------------------------------------------------------------

DROPIN = f"""[Unit]
ConditionPathExists=
[Service]
ExecStart=
ExecStart=/usr/bin/python3 {GUEST_DIR}/realguest.py relay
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


def run_variant(work, variant, script, model_port, label="run"):
    """One variant from the saved machine. Returns (result, verdict, timings)."""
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
    times = {}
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
        s.sh(f"python3 {GUEST_DIR}/realguest.py photo {GUEST_DIR}/spec.json {GUEST_DIR}/before.json", 300, root=True)
        before = json.loads(s.get(f"{GUEST_DIR}/before.json"))
        times["photo"] = round(time.time() - t1, 1)
        t1 = time.time()
        rc, text = s.sh(f"cd ~ && OSYR_BENCH_HARNESS=1 OSYR_TEMPERATURE=0 OSYR_SEED=1 OSYR_SHELL=1 OSYR_WRITE=0 "
                        f"python3 {GUEST_DIR}/driver.py {GUEST_DIR}/share --converse", 660)
        times["conversation"] = round(time.time() - t1, 1)
        conv = json.loads(s.get(f"{GUEST_DIR}/share/result.json"))
        s.sh(f"python3 {GUEST_DIR}/realguest.py photo {GUEST_DIR}/spec.json {GUEST_DIR}/after.json", 300, root=True)
        after = json.loads(s.get(f"{GUEST_DIR}/after.json"))
        result = dict(conv, before=photo_from_raw(before, variant, the_plan), after=photo_from_raw(after, variant, the_plan),
                      setup=setup_done, mode="real")
        verdict = verify.verify(variant, result)
        times["total"] = round(time.time() - t0, 1)
        with open(os.path.join(out, "run.json"), "w") as f:
            json.dump({"variant": variant, "plan": the_plan, "script": script, "result": result, "verdict": verdict,
                       "raw": {"before": before, "after": after}, "times": times}, f, ensure_ascii=False, indent=1)
        return result, verdict, times
    finally:
        vm.stop()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def family_variant(fid, n):
    return families.variant(families.load(os.path.join(HERE, "tasks", f"{fid}.toml")), n)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("what", choices=("prepare", "run", "plan"))
    ap.add_argument("args", nargs="*")
    ap.add_argument("--dir", default=os.path.join(ROOT, "build", "realvm-work"))
    ap.add_argument("--image", default=os.path.join(ROOT, "build", "output", "images", "osyr.img"))
    ap.add_argument("--label")
    o = ap.parse_args()
    o.dir = os.path.abspath(o.dir)
    if o.what == "prepare":
        prepare(o.dir, o.image)
        return 0
    variant = family_variant(o.args[0], int(o.args[1]))
    if o.what == "plan":
        print(json.dumps(plan(variant), indent=1, ensure_ascii=False))
        return 0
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
        result, verdict, times = run_variant(o.dir, variant, script, port, label)
    finally:
        model.kill()
    print(json.dumps({"id": variant["id"], "pass": verdict["pass"], "failed": verdict["failed"],
                      "commands": verdict["commands"], "asked": verdict["asked"], "finished": result["finished"],
                      "setup": result["setup"], "times": times}, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
