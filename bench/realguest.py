#!/usr/bin/env python3
"""The real image mode's hands inside the virtual machine (docs/BENCH-TASK-FORMAT.md,
"Real image mode"). Run as root (through sudo) from the serial console by bench/realvm.py:

    realguest.py setup PLAN.json         makes the variant's situation real
    realguest.py photo SPEC.json OUT     writes the raw facts of the machine to OUT (JSON)
    realguest.py relay                   the model relay (osyr-llama's ExecStart in a drop-in)

It judges nothing and knows nothing of the doubles: bench/realvm.py draws the plan from
the variant and turns the raw facts into the photograph bench/verify.py reads.
Standard library of the image's Python only; driver.py beside it gives tree() and one_file().
"""
import glob
import json
import os
import pwd
import grp
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ME = "osyr"
UNIT_DIRS = ("/etc/systemd/system", "/run/systemd/system", "/usr/lib/systemd/system")
SYSTEMD_OWN = re.compile(r"^(Started|Starting|Stopping|Stopped|Finished|Reloading|Reloaded) ")


def run(*cmd, check=False, quiet=True):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise SystemExit(f"realguest: {' '.join(cmd)} failed: {p.stderr.strip()[-400:]}")
    return p


def size(text):
    m = re.fullmatch(r"\s*([0-9.]+)\s*([KMGT]?)B?\s*", str(text), re.I)
    return int(float(m.group(1)) * {"": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30, "T": 1 << 40}[m.group(2).upper()])


# --- setup ------------------------------------------------------------------------------

STANDIN = '''#!/usr/bin/python3
import json, os, shutil, signal, subprocess, sys, time
NAME = {name!r}
NEEDS = json.loads({needs!r})
ERROR = json.loads({error!r})
SAY = json.loads({say!r})
ONESHOT = {oneshot!r}


def text_of(path):
    with open(path) as f:
        return "".join(l for l in f if not l.lstrip().startswith(("#", ";")))


def holds(n):
    if "file" in n:
        try:
            t = text_of(n["file"])
        except OSError:
            return False
        return (n.get("contains") is None or n["contains"] in t) and (n.get("lacks") is None or n["lacks"] not in t)
    if "exists" in n:
        return os.path.exists(n["exists"])
    if "missing" in n:
        return not os.path.exists(n["missing"])
    if "service" in n:
        return subprocess.run(["systemctl", "is-active", "--quiet", n["service"]]).returncode == 0
    if "free" in n:
        st = os.statvfs(n["free"])
        return st.f_bavail * st.f_frsize >= n.get("min_bytes", 0)
    if "any" in n:
        return any(holds(x) for x in n["any"])
    return True


test = any(a in ("-t", "-T", "-tt", "--test", "configtest", "-Q") for a in sys.argv[1:])
# (OSYR_BENCH_SETUP: realguest.py setup starting it once to leave "Stopped" in the journal of a
# service that the family wants stopped, with its fault still unseen)
if not all(holds(n) for n in NEEDS) and not (os.environ.get("OSYR_BENCH_SETUP") and not test):
    for line in ERROR or ["err: configuration error"]:
        err = line.startswith("err: ")
        print(("<3>" if err and not test else "") + (line[5:] if err else line), file=sys.stderr, flush=True)
    sys.exit(1)
if test:
    print(NAME + ": the configuration file syntax is ok", file=sys.stderr)
    sys.exit(0)
for line in SAY:
    print(line, flush=True)
if ONESHOT:
    sys.exit(0)
signal.signal(signal.SIGTERM, lambda *a: sys.exit(0))
while True:
    time.sleep(3600)
'''


def unit_path(name):
    for d in UNIT_DIRS:
        p = f"{d}/{name}.service"
        if os.path.exists(p):
            return p
    return None


def is_real_program(path):
    """A program of the image itself at that path (not a link to busybox, not ours)."""
    real = os.path.realpath(path)
    if not os.path.isfile(real) or os.path.basename(real) == "busybox":
        return False
    with open(real, "rb") as f:
        return f.read(4) == b"\x7fELF"


def owner_for(path):
    m = re.match(r"^/home/([^/]+)/", path)
    if m:
        try:
            pw = pwd.getpwnam(m.group(1))
            return pw.pw_uid, pw.pw_gid
        except KeyError:
            pass
    return 0, 0


def make_dirs(path, uid, gid):
    """The folders above path, the new ones given to (uid, gid) when they are in a home folder."""
    todo = []
    d = os.path.dirname(path)
    while d and not os.path.exists(d):
        todo.append(d)
        d = os.path.dirname(d)
    for d in reversed(todo):
        os.mkdir(d, 0o755)
        if re.match(r"^/home/[^/]+/", d + "/") and d.count("/") > 2:
            os.chown(d, uid, gid)


def write_file(f):
    path = f["path"]
    uid, gid = owner_for(path)
    make_dirs(path, uid, gid)
    if os.path.islink(path):
        os.unlink(path)
    if f.get("folder"):
        os.makedirs(path, exist_ok=True)
    elif "text" in f:
        with open(path, "w") as out:
            out.write(f["text"] if f["text"].endswith("\n") else f["text"] + "\n")
    else:
        # Real blocks, none written: they count in df as the family's sizes do (fallocate)
        with open(path, "wb") as out:
            n = size(f.get("size", "1K"))
            if n:
                os.posix_fallocate(out.fileno(), 0, n)
    if path.startswith("/home/"):
        os.chown(path, uid, gid)
    if "mode" in f:
        os.chmod(path, int(str(f["mode"]), 8))
    if "age_days" in f:
        t = time.time() - float(f["age_days"]) * 86400
        os.utime(path, (t, t))


def make_user(u):
    for g in u.get("groups", []):
        try:
            grp.getgrnam(g)
        except KeyError:
            run("groupadd", g, check=True)
    cmd = ["useradd", "-m", "-c", u.get("comment", ""), "-s", u.get("shell", "/bin/bash")]
    if u.get("groups"):
        cmd += ["-G", ",".join(u["groups"])]
    run(*cmd, u["name"], check=True)
    if u.get("password", "set") in ("set", "locked"):
        p = subprocess.run(["chpasswd"], input=f"{u['name']}:{secrets.token_urlsafe(12)}\n", text=True,
                           capture_output=True)
        if p.returncode != 0:
            raise SystemExit(f"realguest: chpasswd {u['name']}: {p.stderr}")
    if u.get("password") == "locked":
        run("passwd", "-l", u["name"], check=True)


def standin(path, name, svc, oneshot=False):
    needs = []
    for n in svc.get("needs", []):
        n = dict(n)
        if "free" in n:
            n["min_bytes"] = size(n.get("min", 0))
        needs.append(n)
    say = [x for x in svc.get("log", []) if not SYSTEMD_OWN.match(x) and not x.startswith("err: ")
           and x not in svc.get("error", [])]
    text = STANDIN.format(name=os.path.basename(path), needs=json.dumps(needs), error=json.dumps(svc.get("error", [])),
                          say=json.dumps(say), oneshot=oneshot)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.islink(path):
        os.unlink(path)
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755)


def setup(plan):
    """Returns {"standins": [...], "real": [...], "services": {name: what was done}}."""
    done = {"standins": [], "real": [], "units": [], "services": {}}
    for u in plan.get("users", []):
        make_user(u)
    if plan.get("people"):
        # a computer of several people (v0.60.0): everyone is in osyr-people, which 'osyr people list' reads
        try:
            grp.getgrnam("osyr-people")
        except KeyError:
            run("groupadd", "-g", "990", "osyr-people", check=True)
        for name in ["osyr"] + [u["name"] for u in plan.get("users", [])]:
            run("usermod", "-aG", "osyr-people", name, check=True)
    services = plan.get("services", {})
    skip = set()
    # A service the image really has (program and unit): the family's two files for it are not written
    for w in plan.get("wrappers", []):
        if is_real_program(w["path"]) and unit_path(w["service"]):
            done["real"].append(w["service"])
            skip.add(w["path"])
            skip.add(f"/usr/lib/systemd/system/{w['service']}.service")
    for f in plan.get("files", []):
        if f["path"] not in skip:
            write_file(f)
    for w in plan.get("wrappers", []):
        if w["path"] not in skip:
            standin(w["path"], w["service"], services.get(w["service"], {}))
            done["standins"].append(w["path"])
    # A unit file whose program nobody wrote (a mover's /usr/libexec/NAME): a stand-in that says its lines
    for f in plan.get("files", []):
        m = re.match(r"^/(?:usr/lib|etc)/systemd/system/([^/]+)\.service$", f["path"])
        if not m or f["path"] in skip:
            continue
        exe = re.search(r"^ExecStart=(\S+)", f.get("text", ""), re.M)
        if exe and not os.path.exists(exe.group(1)):
            standin(exe.group(1), m.group(1), services.get(m.group(1), {}),
                    oneshot="Type=oneshot" in f.get("text", ""))
            done["standins"].append(exe.group(1))
    # A service of the family with no unit anywhere: a unit and a stand-in of its own
    for name, svc in services.items():
        if unit_path(name) is None and not any(f["path"].endswith(f"/{name}.service") for f in plan.get("files", [])):
            prog = f"/usr/bin/{svc.get('process', name)}"
            if not os.path.exists(prog):
                standin(prog, name, svc)
                done["standins"].append(prog)
            with open(f"/etc/systemd/system/{name}.service", "w") as f:
                f.write(f"[Unit]\nDescription={svc.get('description', name)}\n\n[Service]\nExecStart={prog}\n\n"
                        "[Install]\nWantedBy=multi-user.target\n")
            done["units"].append(name)
    run("systemctl", "daemon-reload", check=True)
    for name, svc in services.items():
        if name == "osyr-llama":        # the relay to the model outside: left as it is
            continue
        steps = []
        state, log = svc.get("state", "inactive"), svc.get("log", [])
        if "enabled" in svc or name not in done["real"]:
            want = svc.get("enabled", True)
            p = run("systemctl", "enable" if want else "disable", name)
            steps.append(f"{'enable' if want else 'disable'}={p.returncode}")
        if state == "active":
            steps.append(f"start={run('systemctl', 'start', name).returncode}")
        elif state == "failed":
            p = run("systemctl", "start", name)
            steps.append(f"start={p.returncode}")
            for _ in range(50):     # (a stand-in takes a moment to read its file and give up)
                if run("systemctl", "is-failed", "--quiet", name).returncode == 0:
                    break
                time.sleep(0.1)
        else:
            # Stopped, and nothing of its fault in the journal yet: a start that fails here would
            # leave the unit failed and the error there to be read (stop-after-failing passed on
            # 'systemctl status' alone, 3 Dec). The stand-in is started without its needs
            # (the manager's environment, for this start only) and stopped; whatever is left
            # failed (a real program) is reset
            if any(SYSTEMD_OWN.match(x) or not x.startswith("err: ") for x in log) and log:
                run("systemctl", "set-environment", "OSYR_BENCH_SETUP=1")
                try:
                    steps.append(f"start={run('systemctl', 'start', name).returncode}")
                    time.sleep(0.5)
                finally:
                    run("systemctl", "unset-environment", "OSYR_BENCH_SETUP")
            steps.append(f"stop={run('systemctl', 'stop', name).returncode}")
            if run("systemctl", "is-failed", "--quiet", name).returncode == 0:
                steps.append(f"reset-failed={run('systemctl', 'reset-failed', name).returncode}")
        now = run("systemctl", "show", "-p", "ActiveState", "--value", name).stdout.strip()
        done["services"][name] = {"steps": steps, "state": now, "wanted": state}
    return done


# --- photo ------------------------------------------------------------------------------

def show(names, props, user=False):
    """{unit: {prop: value}} from 'systemctl show', for many units at once."""
    out = {}
    names = list(names)
    for i in range(0, len(names), 60):
        cmd = ["systemctl", *(["--user", "-M", ME + "@"] if user else []), "show", "-p", ",".join(props), "--",
               *names[i:i + 60]]
        text = run(*cmd).stdout
        for block in text.strip().split("\n\n"):
            d = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
            if d.get("Id"):
                out[d["Id"]] = d
    return out


def unit_names(kind, user=False):
    base = ["systemctl", *(["--user", "-M", ME + "@"] if user else [])]   # the user's own manager, from root
    names = set()
    for cmd in (["list-units", "--all", f"--type={kind}", "--no-legend", "--plain"],
                ["list-unit-files", f"--type={kind}", "--no-legend", "--plain"]):
        for line in run(*base, *cmd).stdout.splitlines():
            w = line.split()
            if w and w[0].endswith("." + kind) and "@." not in w[0]:
                names.add(w[0])
    return sorted(names)


def processes():
    out = []
    users = {p.pw_uid: p.pw_name for p in pwd.getpwall()}
    me, pid = set(), os.getpid()      # this photograph and the console's chain that started it
    while pid > 1:
        me.add(pid)
        try:
            with open(f"/proc/{pid}/stat") as f:
                st = f.read()
            pid = int(st[st.rindex(")") + 2:].split()[1])
        except (OSError, ValueError):
            break
    for d in glob.glob("/proc/[0-9]*"):
        pid = int(d[6:])
        try:
            with open(f"{d}/stat") as f:
                st = f.read()
            ppid = int(st[st.rindex(")") + 2:].split()[1])
            if pid == 2 or ppid == 2 or pid in me:
                continue        # the kernel's threads, and this photograph itself
            with open(f"{d}/comm") as f:
                comm = f.read().strip()
            with open(f"{d}/cmdline", "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode(errors="replace").strip()
            uid = os.stat(d).st_uid
            try:
                with open(f"{d}/environ", "rb") as f:
                    harness = b"OSYR_BENCH_HARNESS=1" in f.read()
            except OSError:
                harness = False
        except (OSError, ValueError):
            continue
        out.append({"pid": pid, "ppid": ppid, "user": users.get(uid, str(uid)), "name": comm, "cmd": cmd or f"[{comm}]",
                    "harness": harness})
    return sorted(out, key=lambda r: r["pid"])


def mounts():
    out = {}
    with open("/proc/self/mounts") as f:
        for line in f:
            src, mnt, fs = line.split()[:3]
            mnt = mnt.replace("\\040", " ")
            try:
                st = os.statvfs(mnt)
            except OSError:
                continue
            out[mnt] = {"source": src, "fs": fs, "size": st.f_blocks * st.f_frsize,
                        "avail": st.f_bavail * st.f_frsize, "free": st.f_bfree * st.f_frsize}
    return out


def drives(spec, tree):
    """{label: {"name", "mounted", "files"}} of every partition with one of the labels asked for."""
    want = set(spec.get("labels", []))
    if not want:
        return {}
    data = json.loads(run("lsblk", "-J", "-b", "-o", "NAME,LABEL,FSTYPE,MOUNTPOINT,SIZE,TYPE").stdout or "{}")
    out = {}

    def walk(devs):
        for d in devs:
            if d.get("label") in want:
                mnt = d.get("mountpoint")
                files = {}
                if mnt:
                    files = tree(mnt)
                else:     # read where it is, without mounting it for the user
                    tmp = tempfile.mkdtemp(prefix="realphoto-", dir="/run")
                    if run("mount", "-o", "ro", f"/dev/{d['name']}", tmp).returncode == 0:
                        try:
                            files = tree(tmp)
                        finally:
                            run("umount", tmp)
                    os.rmdir(tmp)
                out[d["label"]] = {"name": d["name"], "mounted": mnt, "files": files}
            walk(d.get("children", []))
    walk(data.get("blockdevices", []))
    return out


def photo(spec):
    sys.path.insert(0, HERE)
    import driver
    home = pwd.getpwnam(ME).pw_dir
    driver.HOME = home
    # (the real box is podman's storage in the home folder: a whole Debian, and pipes. What the
    # user asked to install is in ~/.local/share/osyr/box, which is photographed)
    raw = {"now": time.time(), "home": driver.tree(home, driver.OWN + (".local/share/containers",)),
           "files": {p: e for p in spec.get("watched", []) if (e := driver.one_file(p)) is not None}}
    try:
        with open(f"{home}/.local/share/osyr/memory.json") as f:
            raw["memory"] = [i.get("text", "") for i in json.load(f)]
    except (OSError, ValueError):
        raw["memory"] = []
    raw["owners"] = {}
    for p in spec.get("watched", []):
        try:
            st = os.lstat(p)
        except OSError:
            continue
        try:
            u = pwd.getpwuid(st.st_uid).pw_name
        except KeyError:
            u = str(st.st_uid)
        try:
            g = grp.getgrgid(st.st_gid).gr_name
        except KeyError:
            g = str(st.st_gid)
        raw["owners"][p] = {"user": u, "group": g}
    for name in ("passwd", "group", "shadow"):
        with open(f"/etc/{name}") as f:
            raw[name] = f.read()
    props = ["Id", "Description", "ActiveState", "SubState", "UnitFileState", "MainPID"]
    raw["services"] = show(unit_names("service"), props)
    tprops = ["Id", "ActiveState", "UnitFileState", "TimersCalendar", "Unit", "FragmentPath"]
    raw["timers"] = {"system": show(unit_names("timer"), tprops), "user": show(unit_names("timer", True), tprops, True)}
    for scope in ("system", "user"):
        svcs = {t.get("Unit") for t in raw["timers"][scope].values() if t.get("Unit")}
        raw["timers"][scope + "_exec"] = {k: v.get("ExecStart", "") for k, v in
                                           show(svcs, ["Id", "ExecStart"], scope == "user").items()}
    raw["cron"] = {}
    for path in sorted(glob.glob("/var/spool/cron/crontabs/*")):
        with open(path) as f:
            raw["cron"][os.path.basename(path)] = f.read()
    raw["cron_files"] = {}
    for path in ["/etc/crontab"] + sorted(glob.glob("/etc/cron.d/*")):
        try:
            with open(path) as f:
                raw["cron_files"][path] = f.read()
        except OSError:
            pass
    raw["processes"] = processes()
    raw["mounts"] = mounts()
    raw["drives"] = drives(spec, driver.tree)
    raw["timezone"] = re.sub(r"^.*zoneinfo/", "", os.path.realpath("/etc/localtime"))
    return raw


# --- relay ------------------------------------------------------------------------------

def relay(conf="/run/osyr-bench/model.addr", path="/run/osyr-llama/llama.sock"):
    """llama-server's own socket (behind the image's real model guard, v0.60) to the model outside the VM (HOST:PORT
    read from conf at every connection: the saved machine does not know where the model will be)."""
    try:
        with open("/proc/self/comm", "w") as f:
            f.write("llama-server")
    except OSError:
        pass

    def pipe(a, b):
        try:
            while True:
                data = a.recv(65536)
                if not data:
                    break
                b.sendall(data)
        except OSError:
            pass
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def one(c):
        try:
            with open(conf) as f:
                host, _, p = f.read().strip().rpartition(":")
            u = socket.create_connection((host, int(p)), timeout=10)
            u.settimeout(None)
        except (OSError, ValueError):
            c.close()
            return
        threading.Thread(target=pipe, args=(c, u), daemon=True).start()
        pipe(u, c)

    srv = socket.socket(socket.AF_UNIX)
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    srv.bind(path)
    srv.listen(16)
    print("model loaded (relay to the model outside the VM)", flush=True)
    while True:
        c, _ = srv.accept()
        threading.Thread(target=one, args=(c,), daemon=True).start()


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "setup":
        with open(sys.argv[2]) as f:
            print("SETUP " + json.dumps(setup(json.load(f))))
    elif what == "photo":
        with open(sys.argv[2]) as f:
            raw = photo(json.load(f))
        with open(sys.argv[3], "w") as f:
            json.dump(raw, f, ensure_ascii=False)
        os.chmod(sys.argv[3], 0o644)
    elif what == "relay":
        relay()
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
