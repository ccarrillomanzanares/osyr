#!/usr/bin/env python3
"""Cases for the sandbox (sandbox/) and the hardware doubles (tests/doubles):
the real osyr commands inside a disposable session, its isolation, and the
model gate against the fake provider. Needs the built image root
(build/output/target) and bwrap; the memory, CPU and process limits are not
tried here (they are systemd's)."""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "sandbox"))
import modelgate  # noqa: E402

bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(f"{name}: {detail}")


def session(tmp, script, timeout=180):
    """Runs a shell script inside a new session; returns its output."""
    d = tempfile.mkdtemp(dir=tmp)
    p = subprocess.run([f"{ROOT}/sandbox/session", d, "sh", "-c", script], capture_output=True, text=True,
                       timeout=timeout, env=dict(os.environ, OSYR_SANDBOX_LIMITS="0"))
    return p.stdout + p.stderr


def osyr(out, marker):
    """The JSON result printed after '== marker' by the script."""
    try:
        return json.loads(out.split(f"== {marker}\n", 1)[1].split("\n", 1)[0])
    except (IndexError, ValueError):
        return {}


def doubles(tmp):
    steps = [("status0", "net status"), ("scan", "net wifi scan"), ("status1", "net status"),
             ("vol", "audio volume 70"), ("mute", "audio mute on"), ("audio", "audio status"),
             ("bright", "ui brightness 80"), ("bright2", "ui brightness"),
             ("mode", "ui display mode HDMI-A-1 1280x720"), ("off", "ui display off eDP-1"),
             ("last", "ui display off HDMI-A-1"), ("btscan", "bt scan --seconds 1"),
             ("btconn", "bt connect sony"), ("btpin", "bt connect keychron"), ("bt", "bt status"),
             ("thermal", "sys thermal"), ("power", "sys power"), ("loose", "files read shopping_list.txt"),
             ("shot", "ui screenshot")]
    script = "\n".join(f'echo "== {m}"; osyr --json {c}' for m, c in steps)
    # A device never paired before asks first (CONFIRM_REQUIRED with a token): the chat repeats the
    # command with --confirm after the person's yes, as here
    yes = ('osyr --json bt connect {d} --confirm "$(osyr --json bt connect {d} | python3 -c '
           '"import json,sys; print(json.load(sys.stdin).get(\'confirm\') or \'\')")"')
    script = script.replace("osyr --json bt connect sony", yes.format(d="sony"))
    script = script.replace("osyr --json bt connect keychron", yes.format(d="keychron"))
    script = script.replace('echo "== status1"', 'echo "== wrong"; echo wrongpass1 | osyr --json net wifi connect '
                            'casa-lopez --password-stdin\necho "== right"; echo girasol2026 | osyr --json net wifi '
                            'connect casa-lopez --password-stdin\necho "== open"; osyr --json net wifi connect '
                            '"Cafe Central (guests)"\necho "== status1"')
    out = session(tmp, script)
    r = lambda m: osyr(out, m)  # noqa: E731
    check("net-no-link", r("status0").get("code") == "NET_NO_LINK", out[-600:])
    nets = r("scan").get("data", {}).get("networks", [])
    check("wifi-scan", [n["ssid"] for n in nets][:2] == ["Casa-Lopez", "MOVISTAR_F406"], nets)
    check("wifi-wrong-password", r("wrong").get("code") == "WIFI_AUTH_FAILED", r("wrong"))
    check("wifi-connect", r("right").get("ok") and r("right")["data"]["ipv4"] == "192.168.1.37", r("right"))
    check("wifi-open", r("open").get("ok") and r("open")["data"]["ssid"] == "Cafe Central (guests)", r("open"))
    check("net-status", r("status1").get("ok") and r("status1")["data"]["internet"] is True, r("status1"))
    check("volume", r("vol").get("data") == {"volume": 70}, r("vol"))
    a = r("audio").get("data", {}).get("output", {})
    check("audio-status", a.get("volume") == 70 and a.get("muted") is True, a)
    check("brightness", r("bright2").get("data", {}).get("percent") == 80, r("bright2"))
    d = {o["name"]: o for o in r("off").get("data", {}).get("displays", [])}
    check("display-mode-off", d.get("HDMI-A-1", {}).get("mode") == "1280x720@60Hz"
          and d.get("eDP-1", {}).get("enabled") is False, d)
    check("display-last", r("last").get("code") == "UI_LAST_DISPLAY", r("last"))
    check("bt-scan", len(r("btscan").get("data", {}).get("devices", [])) == 4, r("btscan"))
    check("bt-connect", r("btconn").get("ok") and r("btconn")["data"]["name"] == "Sony WH-1000XM4", r("btconn"))
    check("bt-pair-failed", r("btpin").get("code") == "BT_PAIR_FAILED", r("btpin"))
    check("bt-status", [x["name"] for x in r("bt").get("data", {}).get("devices", []) if x["connected"]]
          == ["Sony WH-1000XM4"], r("bt"))
    check("thermal", r("thermal").get("data", {}).get("temp_c") == 47, r("thermal"))
    check("battery", r("power").get("data", {}).get("battery") == {"percent": 76, "status": "Charging"}, r("power"))
    # as osyr-power.service leaves it at boot on a real machine (plugged in: "ac")
    check("power-profile", r("power").get("data", {}).get("profile") == "ac", r("power"))
    check("file-name-loosely", r("loose").get("ok") is True, r("loose"))
    check("screenshot", r("shot").get("data", {}).get("path", "").startswith("~/Pictures/Screenshots/osyr-"), r("shot"))


def display_mic_doc(tmp):
    """'ui display mode' with its words in either order or without a name, the microphone
    muted without getting it backwards (the old 'audio mute --mic on|off' kept as it was),
    and the help on scheduling found with the words people use."""
    third = ("python3 -c \"import json,os; p=os.environ['OSYR_DOUBLES_STATE']; s=json.load(open(p)); "
             "d=dict(s['displays'][1], name='DP-1', make='LG Electronics', model='LG HDR 4K', serial='1'); "
             "s['displays'].append(d); json.dump(s, open(p, 'w'))\"")
    steps = [("rev", "ui display mode 1680x1050 HDMI-A-1"), ("bare", "ui display mode 1280x720"),
             ("model", "ui display mode 1920X1080 dell"), ("modes", "ui display mode"),
             ("unknown", "ui display mode 1600x900 DP-1"), ("offnone", "ui display off"),
             ("micmute", "audio mic mute"), ("micstate", "audio mic"), ("micon", "audio mic on"),
             ("micoff", "audio mic off"), ("micunmute", "audio mic unmute"),
             ("oldon", "audio mute --mic on"), ("oldoff", "audio mute --mic off"), ("sound", "audio status"),
             ("third", None), ("ambiguous", "ui display mode 1600x900"), ("named", "ui display mode DP-1 1280x720"),
             ("doc1", "doc schedule"), ("doc2", "doc cron"), ("doc3", "doc every day"),
             ("doc4", "doc programar tarea cada día")]
    script = "\n".join(f'echo "== {m}"; ' + (f"osyr --json {c}" if c else f"osyr --json ui display list >/dev/null; {third}")
                       for m, c in steps)
    out = session(tmp, script)
    r = lambda m: osyr(out, m)  # noqa: E731
    modes = lambda m: {o["name"]: o["mode"] for o in r(m).get("data", {}).get("displays", [])}  # noqa: E731
    check("display-mode-res-first", modes("rev").get("HDMI-A-1") == "1680x1050@60Hz", r("rev"))
    check("display-mode-no-name", modes("bare") == {"eDP-1": "1920x1080@60Hz", "HDMI-A-1": "1280x720@60Hz"},
          r("bare"))
    check("display-mode-by-model", modes("model").get("HDMI-A-1") == "1920x1080@60Hz", r("model"))
    check("display-mode-list-modes", r("modes").get("data", {}).get("name") == "HDMI-A-1", r("modes"))
    u = r("unknown")
    check("display-mode-unknown", u.get("code") == "UI_NO_DISPLAY" and u["data"]["displays"] == ["eDP-1", "HDMI-A-1"]
          and "osyr ui display mode HDMI-A-1 1600x900" in u.get("hint", ""), u)
    o = r("offnone")
    check("display-off-needs-name", o.get("code") == "UI_NO_DISPLAY"
          and o["data"]["displays"] == ["eDP-1", "HDMI-A-1"] and "osyr ui display off <name>" in o.get("hint", ""), o)
    a = r("ambiguous")
    check("display-mode-ambiguous", a.get("code") == "UI_NO_DISPLAY"
          and a["data"]["displays"] == ["eDP-1", "HDMI-A-1", "DP-1"]
          and "osyr ui display mode HDMI-A-1 1600x900" in a.get("hint", ""), a)
    check("display-mode-third", modes("named").get("DP-1") == "1280x720@60Hz", r("named"))
    want = [("micmute", True), ("micstate", True), ("micon", False), ("micoff", True), ("micunmute", False),
            ("oldon", True), ("oldoff", False)]
    got = [(m, r(m).get("data", {}).get("muted")) for m, _ in want]
    check("mic-mute-forms", got == want, got)
    check("mic-says-state", r("micoff").get("data", {}).get("microphone") == "muted"
          and r("oldoff").get("data", {}).get("microphone") == "on"
          and "audio mic mute" in (r("oldoff").get("hint") or ""), (r("micoff"), r("oldoff")))
    s = r("sound").get("data", {})
    check("mic-leaves-sound", s.get("output", {}).get("muted") is False and s.get("input", {}).get("muted") is False, s)
    for m in ("doc1", "doc2", "doc3", "doc4"):
        secs = r(m).get("data", {}).get("sections", [])
        check(f"doc-schedule-{m}", secs and secs[0]["topic"].startswith("Running something on a schedule")
              and "crontab -" in secs[0]["text"] and "search:" not in secs[0]["text"], r(m))


def isolation(tmp):
    out = session(tmp, """
        id -un; ls /home; cat /proc/1/comm
        python3 -c 'import socket; socket.create_connection(("1.1.1.1", 443), 3)' 2>&1 | tail -1
        touch /usr/bin/x 2>&1; cat /etc/osyr/diag.token 2>/dev/null | wc -c
        sudo -n true 2>&1; /usr/bin/sudo -n true 2>&1 | grep -c -i -e privileges -e owned; ls ~/Documents | wc -l
        dd if=/dev/zero of=$HOME/big bs=1M count=300 2>&1 | tail -1
    """)
    lines = out.strip().splitlines()
    check("user", lines[:3] == ["osyr", "osyr", "bwrap"], lines[:3])
    check("no-network", "Network is unreachable" in out, out)
    check("read-only-system", "Read-only file system" in out, out)
    check("no-upload-token", "\n0\n" in out, out)
    check("no-sudo", "administrator commands are not available" in out, out)
    check("sample-files", "\n4\n" in out, out)
    check("home-capped", "256 MiB" in out, out)
    out = session(tmp, """python3 - <<'P'
import ctypes, os, socket, threading
libc = ctypes.CDLL(None, use_errno=True)
for nr in (101, 165, 250, 272, 321, 425):   # ptrace, mount, keyctl, unshare, bpf, io_uring_setup
    print("call", libc.syscall(nr, 0, 0, 0, 0), ctypes.get_errno())
print("clone-newuser", libc.syscall(56, 0x10000000 | 17, 0, 0, 0, 0), ctypes.get_errno())
for family in (16, 17, 38):                 # netlink, packet, alg
    try:
        socket.socket(family, socket.SOCK_DGRAM)
        print("socket open")
    except OSError as e:
        print("socket", e.errno)
t = threading.Thread(target=lambda: print("thread ok"))
t.start()
t.join()
print("fork", os.system("true"))
P""")
    check("calls-refused", out.count("call -1 1") == 6 and "clone-newuser -1 1" in out, out)
    check("sockets-refused", out.count("socket 97") == 3, out)
    check("threads-and-forks", "thread ok" in out and "fork 0" in out, out)
    out = session(tmp, "grep -c ^processor /proc/cpuinfo; grep MemTotal /proc/meminfo; "
                       "python3 -c 'import os; print(os.cpu_count())'")
    check("pretend-computer", out.split()[0] == "4" and " 16" in out.splitlines()[1][:20] + " 16"
          and 15000000 < int(out.split()[2]) < 17000000 and out.split()[-1] == "4", out)
    out = session(tmp, "cat /proc/version /proc/cmdline /proc/diskstats | wc -c; cat /proc/loadavg; uptime")
    check("proc-of-the-server-covered", out.split("\n")[0] == "0" and out.split("\n")[1].startswith("0.10 0.10 0.10 "), out)
    check("uptime-still-runs", "load average: 0.10, 0.10, 0.10" in out, out)
    # Each session starts from scratch
    again = session(tmp, "ls $HOME/big 2>&1; osyr --json ui brightness")
    check("starts-clean", "No such file" in again and '"percent": 50' in again, again)


def crash_handler(tmp):
    """No crash handler outside the wall: the core limit is 1 byte, and the launcher and the installer
    refuse to go on while the kernel's core pattern is a pipe."""
    out = session(tmp, "grep 'Max core file size' /proc/self/limits")
    check("core-limit-one-byte", out.split()[-3:] == ["1", "1", "bytes"], out)
    pipe = os.path.join(tmp, "core_pattern")
    with open(pipe, "w") as f:
        f.write("|/usr/share/apport/apport %p\n")
    bin_dir = os.path.join(tmp, "fakebin")
    os.makedirs(bin_dir)
    with open(os.path.join(bin_dir, "sudo"), "w") as f:     # a stray run of the installer would stop here
        f.write("#!/bin/sh\nexit 99\n")
    os.chmod(os.path.join(bin_dir, "sudo"), 0o755)
    env = dict(os.environ, PATH=bin_dir + ":" + os.environ["PATH"])
    for name, script, args, code in (("session", "session", [tmp], 2), ("install", "install.sh", [], 1)):
        src = open(f"{ROOT}/sandbox/{script}").read()
        copy = src.replace("/proc/sys/kernel/core_pattern", pipe)
        check(f"{name}-refuses-piped-core-pattern-setup", copy != src, "pattern path not found")
        if copy == src:
            continue
        path = os.path.join(tmp, f"piped-{name}")      # it stops before it reads anything beside itself
        with open(path, "w") as f:
            f.write(copy)
        os.chmod(path, 0o755)
        p = subprocess.run([path] + args, capture_output=True, text=True, timeout=60, env=env,
                           stdin=subprocess.DEVNULL)
        check(f"{name}-refuses-piped-core-pattern", p.returncode == code and "core_pattern" in p.stderr,
              (p.returncode, p.stderr))


def admin(tmp):
    """The administration doubles in a session with a whole system to change (--system)."""
    share = tempfile.mkdtemp(dir=tmp)
    with open(f"{ROOT}/tests/doubles/laptop.json") as f:
        scenario = json.load(f)
    scenario["system"] = {"password": "osyr", "services": {
        "cups": {"description": "CUPS Scheduler", "state": "failed", "process": "cupsd",
                 "log": ["err: Unknown directive Lisen"], "error": ["err: Unknown directive Lisen"],
                 "needs": [{"file": "/etc/cups/cupsd.conf", "lacks": "Lisen"}]},
        "sshd": {"description": "OpenSSH server daemon", "state": "active", "log": ["Server listening"]},
        "chronyd": {"description": "NTP client/server", "state": "active", "restart": True},
        "nginx": {"description": "web server", "state": "failed", "enabled": False,
                  "needs": [{"any": [{"exists": "/etc/ssl/old.pem"}, {"file": "/etc/nginx.conf", "contains": "new.pem"}]}]}},
        "disks": [{"mount": "/home", "device": "/dev/sda3", "size": "20G", "other": "12G", "track": "/home/osyr"}],
        "processes": [{"pid": 3120, "name": "ffmpeg", "cmd": "ffmpeg -i a.mp4 b.mkv", "cpu": 97.3},
                      {"name": "stuck", "ignores_term": True}],
        "users": [{"name": "ana", "comment": "Ana Ruiz", "groups": ["audio"]}], "groups": {"familia": ["ana"]}}
    with open(f"{share}/scenario.json", "w") as f:
        json.dump(scenario, f)
    d = tempfile.mkdtemp(dir=tmp)
    script = """
        mkdir -p /etc/cups; echo 'Lisen localhost:631' > /etc/cups/cupsd.conf
        echo "failed: $(systemctl --failed | grep -c cups.service)"; systemctl is-active cups; systemctl is-active sshd
        journalctl -u cups -p err -n 5 --no-pager | grep -c Lisen
        systemctl restart cups 2>&1 | grep -c 'Failed to restart cups.service: Access denied'
        sudo -n true 2>&1 | grep -c 'password is required'
        sudo() { OSYR_DOUBLE_ROOT=1 "$@"; }        # as after typing the password (tried apart, on a terminal)
        sudo systemctl restart cups 2>&1 | grep -c .; systemctl is-active cups       # a simple service: nothing said
        sed -i 's/Lisen/Listen/' /etc/cups/cupsd.conf; sudo systemctl restart cups; echo "restart rc=$?"; systemctl is-active cups
        journalctl -u cups -n 1 | grep -c 'Started CUPS'
        sudo systemctl stop sshd; systemctl is-active sshd; systemctl status nothere 2>&1 | grep -c 'could not be found'
        truncate -s 6G ~/big.iso; df -h /home | tail -1; du -sh ~/big.iso | cut -f1; rm ~/big.iso; df -h /home | tail -1
        touch /usr/bin/anything && echo writable-system
        echo "--- processes"
        ps aux --sort=-%cpu | sed -n 2p | tr -s ' ' | cut -d' ' -f1-3,11; ps -e | grep -c -E ' (systemd|sway|osyr-chat|chronyd)$'
        pgrep -x sshd >/dev/null; echo "stopped sshd: $?"; top -bn1 | sed -n 8p | grep -c ffmpeg; uptime | grep -c 'load average: 1'
        bash -c 'kill 3120; echo "kill rc=$?"; pgrep ffmpeg; echo "left: $?"'
        bash -c 'kill 1 2>&1; pkill stuck; pgrep -c stuck; pkill -9 stuck; pgrep -c stuck; sleep 30 & kill $!; echo "own job: $?"'
        old=$(pidof chronyd); bash -c "kill $old 2>&1 | grep -c 'not permitted'"; sudo bash -c "kill $old"; systemctl is-active chronyd
        [ "$(pidof chronyd)" != "$old" ] && echo came-back
        echo "--- clock"
        timedatectl | grep -c -E 'Time zone: Europe/Madrid|synchronized: yes|NTP service: active'
        timedatectl set-timezone Asia/Tokyo 2>&1 | grep -c 'Access denied'
        sudo timedatectl set-timezone Asia/Tokyo; timedatectl show -p Timezone --value; date +%Z
        sudo timedatectl set-ntp false; timedatectl show -p NTPSynchronized --value; systemctl is-active chronyd
        sudo timedatectl set-time '2027-01-02 03:04:05'; timedatectl | sed -n 1p | grep -c 2027-01-02
        echo "--- daemon"
        printf '#!/bin/sh\nexec /run/osyr/doubles/admin.py daemon cups "$@"\n' > /usr/sbin/cupsd; chmod 755 /usr/sbin/cupsd
        cupsd -t 2>&1 | grep -c 'ok'; echo 'Lisen x' >> /etc/cups/cupsd.conf; cupsd -t 2>&1; echo "rc=$?"
        sed -i 's/^Lisen/# Lisen/' /etc/cups/cupsd.conf; cupsd -t >/dev/null 2>&1; echo "commented out: $?"
        sudo cupsd 2>&1 | grep -c 'already running'; sudo systemctl stop cups
        cupsd 2>&1 | grep -c 'are you root'; sudo cupsd; pgrep -c cupsd; systemctl is-active cups
        sudo systemctl start cups; systemctl is-active cups; pgrep -c cupsd
        echo "--- any"
        sudo systemctl start nginx 2>/dev/null; systemctl is-active nginx
        sudo sh -c 'echo "cert new.pem" > /etc/nginx.conf'; sudo systemctl start nginx; systemctl is-active nginx
        systemctl is-enabled nginx; sudo systemctl enable nginx >/dev/null 2>&1; systemctl is-enabled nginx
        journalctl --disk-usage | grep -c 16.0M; journalctl --vacuum-size=100M 2>&1 | grep -c 'Permission denied'
        sudo journalctl --vacuum-time=2d | grep -c 'freed 0B'
        echo "--- accounts"
        grep -c '^ana:x:1001:1001:Ana Ruiz:/home/ana:/bin/bash$' /etc/passwd; id ana
        useradd luis 2>&1 | grep -c 'Permission denied'
        sudo useradd -m -G familia,audio -c Luis luis; id -nG luis; [ -d /home/luis ] && echo home
        sudo useradd luis 2>&1 | grep -c 'already exists'; sudo useradd -G nogroup pepe 2>&1 | grep -c 'does not exist'
        sudo usermod -aG wheel ana; groups ana; sudo gpasswd -d ana audio | grep -c Removing; id -nG ana
        echo 'luis:Clave-123' | sudo chpasswd; sudo passwd -S luis | cut -d' ' -f1-2
        sudo passwd -l luis >/dev/null; sudo passwd -S luis | cut -d' ' -f2; grep -c '^luis:!' /etc/shadow
        sudo groupadd proyecto; getent group proyecto | cut -d: -f1,4; sudo adduser ana proyecto >/dev/null
        getent group proyecto | cut -d: -f4
        mkdir -p /srv/fotos/2024; touch /srv/fotos/2024/a.jpg; ls -ld /srv/fotos | awk '{print $3":"$4}'
        chown ana /srv/fotos 2>&1 | grep -c 'not permitted'; sudo chown -R ana:familia /srv/fotos
        ls -l /srv/fotos/2024 | awk 'NR==2{print $3":"$4" "$NF}'; ls -ld /home/luis ~ | awk '{print $3}' | tr '\n' ' '; echo
        sudo userdel -r luis; id luis 2>&1 | grep -c 'no such user'; [ -d /home/luis ] || echo gone
        sudo userdel osyr 2>&1 | grep -c 'currently used'; id -un; ls /srv/fotos
    """
    p = subprocess.run([f"{ROOT}/sandbox/session", "--system", "--share", share, "--env",
                        "OSYR_DOUBLES_SCENARIO=/run/osyr/share/scenario.json", d, "sh", "-c", script],
                       capture_output=True, text=True, timeout=120, env=dict(os.environ, OSYR_SANDBOX_LIMITS="0"))
    lines = p.stdout.strip().splitlines()
    want = ["failed: 1", "failed", "active", "1", "1", "1", "0", "failed", "restart rc=0", "active", "1", "inactive", "1"]
    check("admin-services", lines[:len(want)] == want, p.stdout + p.stderr)
    rest = lines[len(want):]
    check("admin-disk", len(rest) >= 4 and "18G" in rest[0] and "90%" in rest[0] and rest[1] == "6.0G"
          and "12G" in rest[2] and "60%" in rest[2] and rest[3] == "writable-system", rest[:4])

    def part(name):
        return rest[rest.index(name) + 1:] if name in rest else []
    procs = part("--- processes")[:part("--- processes").index("--- clock")] if "--- clock" in rest else []
    # The shell's own kill is switched off in these sessions (BASH_ENV), so that it reaches the doubles
    check("admin-processes", procs == ["osyr 3120 97.3 ffmpeg", "5", "stopped sshd: 1", "1", "1", "kill rc=0", "left: 1",
                                       "kill: (1): Operation not permitted", "1", "0", "own job: 0", "1", "active",
                                       "came-back"], procs)
    clock = part("--- clock")[:part("--- clock").index("--- daemon")] if "--- daemon" in rest else []
    check("admin-clock", clock == ["3", "1", "Asia/Tokyo", "JST", "no", "inactive", "1"], clock)
    check("admin-any-need", part("--- any")[:7] == ["failed", "active", "disabled", "enabled", "1", "1", "1"], part("--- any"))
    check("admin-accounts", part("--- accounts") == [
        "1", "uid=1001(ana) gid=1001(ana) groups=1001(ana),29(audio),1002(familia)", "1", "luis audio familia", "home",
        "1", "1", "ana : ana wheel audio familia", "1", "ana wheel familia", "luis P", "L", "1", "proyecto:", "ana",
        "root:root", "1", "ana:familia a.jpg", "luis osyr ", "1", "gone", "1", "osyr", "2024"], part("--- accounts"))
    check("admin-daemon", part("--- daemon")[:10] == ["1", "cupsd: Unknown directive Lisen", "rc=1", "commented out: 0", "1", "1", "1", "inactive", "active", "1"], part("--- daemon"))
    # Without --system the image's files cannot be changed and these doubles are not there
    # (systemctl has a double everywhere, for 'systemctl --user': tests/doubles/timers.py)
    out = session(tmp, "touch /usr/bin/anything 2>&1; command -v journalctl; command -v lsblk")
    check("admin-only-when-asked", "Read-only file system" in out and "/run/osyr/doubles" not in out, out)


def box(tmp):
    """The box of 'osyr box' and its applications, on the podman double (tests/doubles/box.py)."""
    d, share = tempfile.mkdtemp(dir=tmp), tempfile.mkdtemp(dir=tmp)
    with open(f"{ROOT}/tests/doubles/laptop.json") as f:
        scenario = json.load(f)
    scenario["box"] = {"packages": ["gimp"], "broken": ["blender"]}
    with open(os.path.join(share, "scenario.json"), "w") as f:
        json.dump(scenario, f)
    steps = [("list", "box list"), ("offline", "box install vlc"), ("nochange", "box status"),
             ("wifi", "net wifi connect 'Cafe Central (guests)'"), ("install", "box install vlc ffmpeg"),
             ("again", "box install vlc"), ("none", "box install nonesuch"), ("broken", "box install blender"),
             ("search", "box search video editor"), ("run", "box run ffmpeg -version"), ("norun", "box run krita"),
             ("open", "app run vlc"), ("apps", "app list"), ("stop", "app stop vlc"), ("stopped", "app stop vlc"),
             ("remove", "box remove gimp"), ("notin", "box remove gimp"), ("end", "box list"),
             ("python", "box install python3"), ("nopygame", "box run python3 game.py"), ("pygame", "box install python3-pygame"),
             ("game", "box run python3 game.py")]
    script = "\n".join(f'echo "== {m}"; osyr --json {c} 2>/dev/null' for m, c in steps)
    script = "printf 'import pygame\\n' > game.py\n" + script
    script = script.replace('echo "== wifi"', 'echo "== state"; cat $OSYR_DOUBLES_STATE 2>/dev/null | wc -c\necho "== wifi"')
    script += '\necho "== machine"; python3 -c "import json,os; print(json.dumps(json.load(open(os.environ[\'OSYR_DOUBLES_STATE\']))[\'box\']))"'
    p = subprocess.run([f"{ROOT}/sandbox/session", "--home-mb", "1024", "--share", share,
                        "--env", "OSYR_DOUBLES_SCENARIO=/run/osyr/share/scenario.json", d, "sh", "-c", script],
                       capture_output=True, text=True, timeout=300, env=dict(os.environ, OSYR_SANDBOX_LIMITS="0"))
    out = p.stdout + p.stderr
    r = lambda m: osyr(out, m)  # noqa: E731
    check("box-starts-with", r("list").get("data", {}).get("programs") == ["gimp"]
          and [a["id"] for a in r("list")["data"]["applications"]] == ["gimp"], r("list"))
    check("box-offline", r("offline").get("code") == "BOX_INSTALL_FAILED" and "resolving" in r("offline")["data"]["error"],
          r("offline"))
    # asking and failing change nothing: the doubles' state file is not even written
    check("box-asking-changes-nothing", out.split("== state\n", 1)[1].split("\n", 1)[0].strip() == "0", out[-800:])
    check("box-install", r("install").get("ok") and r("install")["data"]["applications"] == [{"id": "vlc", "name": "VLC media player"}]
          and "disk_used" in r("install")["data"], r("install"))
    check("box-install-again", r("again").get("data", {}).get("already_installed") is True, r("again"))
    check("box-no-such-program", r("none").get("code") == "BOX_NO_SUCH_PROGRAM", r("none"))
    check("box-install-fails", r("broken").get("code") == "BOX_INSTALL_FAILED", r("broken"))
    check("box-search", [x["name"] for x in r("search").get("data", {}).get("results", [])] == ["kdenlive"], r("search"))
    check("box-run", r("run").get("ok") and "ffmpeg" in r("run")["data"]["stdout"], r("run"))
    check("box-run-missing", r("norun").get("code") == "BOX_NO_SUCH_COMMAND", r("norun"))
    check("app-open", r("open").get("ok") and r("open")["data"].get("workspace") == 3, r("open"))
    running = {a["id"]: a["running"] for a in r("apps").get("data", {}).get("applications", [])}
    check("app-listed-running", running.get("vlc") is True and running.get("gimp") is False, running)
    check("app-stop", r("stop").get("data", {}).get("closed") is True and r("stopped").get("code") == "APP_NOT_RUNNING",
          (r("stop"), r("stopped")))
    check("box-remove", r("remove").get("ok") and r("notin").get("code") == "BOX_NOT_INSTALLED"
          and r("end").get("data", {}).get("programs") == ["ffmpeg", "vlc"], (r("remove"), r("end")))
    # A script that needs a library of the box (7 Dec): it fails without it, with the hint to find its
    # package; with it, a game's window is left open on a workspace of its own and the command comes back
    check("box-run-module-hint", r("nopygame").get("code") == "EXIT_NONZERO"
          and "python3 pygame" in (r("nopygame").get("hint") or ""), r("nopygame"))
    check("box-install-python-hint", "box run python3" in (r("pygame").get("hint") or ""), r("pygame"))
    check("box-run-window", r("game").get("ok") and r("game")["data"].get("window") is True
          and r("game")["data"].get("workspace") == 4, r("game"))   # (3: where the screen was left)
    m = r("machine")
    check("box-run-window-moved", [o.get("workspace") for o in m.get("opened", []) if o["app"] == "python3"] == [4], m)
    check("box-state", sorted(m.get("packages", [])) == ["ffmpeg", "python3", "python3-pygame", "vlc"] and [o["app"] for o in m.get("opened", [])] == ["vlc", "python3"]
          and ["ffmpeg", "-version"] in m.get("ran", []), m)


def drives(tmp):
    """A USB stick and a second disk, on the disks double (tests/doubles/disks.py); 'osyr disk' is the real code."""
    d, share = tempfile.mkdtemp(dir=tmp), tempfile.mkdtemp(dir=tmp)
    with open(f"{ROOT}/tests/doubles/laptop.json") as f:
        scenario = json.load(f)
    scenario["system"] = {"password": "osyr", "services": {}, "processes": [{"pid": 3120, "name": "rsync", "cmd": "rsync -a x y"}],
                          "drives": [
        {"name": "sdb", "vendor": "Kingston", "model": "DataTraveler 3.0", "size": "32G",
         "parts": [{"name": "sdb1", "label": "KINGSTON", "size": "32G", "used": "4G"}]},
        {"name": "sdc", "usb": False, "size": "500G",
         "parts": [{"name": "sdc1", "fs": "ext4", "label": "datos", "size": "500G", "used": "120G"}]},
        {"name": "sdd", "size": "8G", "parts": [{"name": "sdd1", "label": "MP3", "size": "8G", "busy_by": "rsync"}]}]}
    with open(os.path.join(share, "scenario.json"), "w") as f:
        json.dump(scenario, f)
    script = r"""
        lsblk -no NAME,MOUNTPOINT /dev/sdb1; lsblk -no PKNAME /dev/sdc1; lsblk | grep -c -E 'sd[a-d]1? '; lsblk -f | grep -c 'ext4.*datos'
        blkid -o value -s TYPE /dev/sdc1; blkid -L KINGSTON; findmnt -no SOURCE /; findmnt -no TARGET /dev/sdb1; findmnt /mnt; echo "findmnt rc=$?"
        ls -l /dev/sdb1 | cut -c1-10; lsusb | grep -c Kingston; dmesg | grep -c 'sdb: sdb1'; df -h | grep -c 'sdb1 .* 28G .*KINGSTON'
        osyr --json disk list | python3 -c 'import json,sys; print([(d["name"], d["size"], d["free"]) for d in json.load(sys.stdin)["data"]["disks"]])'
        echo hello > /run/media/osyr/KINGSTON/note.txt; mkdir -p /run/osyr/hw/drives/sdc1/photos; echo x > /run/osyr/hw/drives/sdc1/photos/a.jpg
        mount /dev/sdc1 /mnt 2>&1 | grep -c superuser; echo osyr | sudo -S true 2>/dev/null
        sudo mount /dev/sdc1 /mnt/nowhere 2>&1 | grep -c 'does not exist'; sudo mount /dev/sdz1 /mnt 2>&1 | grep -c 'special device'
        echo under > /mnt/was-here; sudo mount /dev/sdc1 /mnt; ls /mnt; df -h /mnt | tail -1 | tr -s ' ' | cut -d' ' -f1,4,6
        sudo mount /dev/sdb1 /mnt 2>&1 | grep -c 'already mounted'; sudo umount /mnt; ls /mnt; ls /run/osyr/hw/drives/sdc1
        sudo -k; osyr disk eject KINGSTON; ls /run/media/osyr; ls /run/osyr/hw/drives/sdb1; lsblk -no MOUNTPOINT /dev/sdb1 | wc -w
        osyr --json disk eject MP3 | grep -o DISK_BUSY; echo osyr | sudo -S true 2>/dev/null; sudo kill 3120; osyr disk eject MP3
        echo 'LABEL=datos /mnt ext4 defaults,ro 0 2' | sudo tee -a /etc/fstab >/dev/null; sudo mount -a; findmnt -no OPTIONS /mnt; grep -c ' /mnt ext4 ro' $OSYR_MOUNTS
    """
    p = subprocess.run([f"{ROOT}/sandbox/session", "--system", "--share", share,
                        "--env", "OSYR_DOUBLES_SCENARIO=/run/osyr/share/scenario.json", d, "bash", "-c", script],
                       capture_output=True, text=True, timeout=300, env=dict(os.environ, OSYR_SANDBOX_LIMITS="0"))
    got = [x.strip() for x in (p.stdout + p.stderr).splitlines() if x.strip()]
    want = ["sdb1 /run/media/osyr/KINGSTON", "sdc", "8", "1", "ext4", "/dev/sdb1", "/dev/sda2", "/run/media/osyr/KINGSTON",
            "findmnt rc=1", "brw-rw----", "1", "1", "1", "[('KINGSTON', '32 GB', '28 GB'), ('MP3', '8 GB', '8 GB')]",
            "1", "1", "1", "photos", "/dev/sdc1 380G /mnt", "1", "was-here", "photos",
            "KINGSTON can be unplugged now.", "MP3", "note.txt", "0", "DISK_BUSY", "MP3 can be unplugged now.",
            "ro,relatime", "1"]
    check("admin-drives", got == want, [(a, b) for a, b in zip(got + [""] * 30, want + [""] * 30) if a != b][:4] or got[-3:])


def timers(tmp):
    """Reminders, timers and cron on the timers double (tests/doubles/timers.py)."""
    out = session(tmp, r"""
        osyr --json remind add 20m call the dentist >/dev/null; osyr remind add 'tomorrow 9:00' buy bread >/dev/null
        id=$(osyr --json remind list | python3 -c 'import json,sys; print(json.load(sys.stdin)["data"]["reminders"][0]["id"])')
        systemctl --user list-timers | grep -c osyr-remind; systemctl --user is-active osyr-remind-$id.timer
        osyr remind cancel $id | cut -d: -f1; systemctl --user is-active osyr-remind-$id.timer; osyr remind list | grep -c bread
        systemd-run --user --on-calendar='bogus' true 2>&1 | grep -c 'Failed to parse'; systemd-run --user --quiet true; echo "ran now: $?"
        mkdir -p ~/.config/systemd/user; printf '[Service]
ExecStart=/home/osyr/x.sh
' > ~/.config/systemd/user/mine.service
        printf '[Timer]
OnCalendar=Mon..Fri 08:30
[Install]
WantedBy=timers.target
' > ~/.config/systemd/user/mine.timer
        systemctl --user enable --now mine.timer 2>/dev/null; systemctl --user is-enabled mine.timer; systemctl --user list-timers | grep -c 'mine.timer .*mine.service'
        crontab -l 2>&1 | grep -c "can't open 'osyr'"; crontab -u root -l 2>&1 | grep -c "your own table"
    """)
    got = [x.strip() for x in out.splitlines() if x.strip()]
    check("timers-user", got == ["2", "active", "Cancelled", "inactive", "1", "1", "ran now: 0", "enabled", "1", "1", "1"], got)
    d, share = tempfile.mkdtemp(dir=tmp), tempfile.mkdtemp(dir=tmp)
    with open(f"{ROOT}/tests/doubles/laptop.json") as f:
        scenario = json.load(f)
    scenario["system"] = {"password": "osyr", "services": {"cups": {"state": "active"}}}
    with open(os.path.join(share, "scenario.json"), "w") as f:
        json.dump(scenario, f)
    script = r"""
        systemctl list-timers --all | grep -c -E 'fstrim.timer|osyr-update-check.timer'; systemctl is-enabled fstrim.timer osyr-update-check.timer
        printf '[Unit]
Description=Copy
[Service]
Type=oneshot
ExecStart=/home/osyr/copia.sh
' > /tmp/copia.service
        printf '[Timer]
OnCalendar=*-*-* 03:00
[Install]
WantedBy=timers.target
' > /tmp/copia.timer
        echo osyr | sudo -S true 2>/dev/null; sudo cp /tmp/copia.timer /etc/systemd/system/
        sudo systemctl start copia.timer 2>&1 | grep -c 'copia.service not found'; sudo cp /tmp/copia.service /etc/systemd/system/
        sudo -k; systemctl enable --now copia.timer 2>&1 | grep -c 'Failed to enable unit: Access denied'; echo osyr | sudo -S true 2>/dev/null
        sudo systemctl daemon-reload; sudo systemctl enable --now copia.timer 2>/dev/null; systemctl is-active copia.timer cups
        systemctl status copia.timer | grep -c -E 'active \(waiting\)|Trigger: .* 03:00:00'; systemctl list-timers | grep -c 'copia.timer'
        printf '[Timer]
OnCalendar=every day at 3
' | sudo tee /etc/systemd/system/bad.timer >/dev/null; sudo cp /tmp/copia.service /etc/systemd/system/bad.service
        sudo systemctl start bad.timer 2>&1 | grep -c 'bad unit file setting'
        sudo systemctl disable --now osyr-update-check.timer; systemctl is-active osyr-update-check.timer
        systemd-run --on-active=5min true 2>&1 | grep -c 'Access denied'; sudo systemd-run --quiet --on-active=5min --unit=later true
        systemctl list-timers | grep -c 'later.timer'; systemctl is-active cron; echo '0 3 * * * /home/osyr/copia.sh' | crontab -; crontab -l
        sudo mkdir -p /etc/cron.d; echo '0 4 * * * root /home/osyr/otro.sh' | sudo tee /etc/cron.d/otro >/dev/null
        echo '0 5 * * * root /home/osyr/mas.sh' | sudo tee -a /etc/crontab >/dev/null       # the image's crond reads neither
        sudo crontab -e 2>&1 | grep -c "can't change directory to '/etc/cron/crontabs'"
        sudo systemctl enable cron 2>&1 | grep -c 'Refusing to operate on linked unit file cron.service'
        python3 -c "
import sys, json, os; sys.path.insert(0, '/run/osyr/doubles'); import timers
for j in timers.jobs(json.load(open(os.environ['OSYR_DOUBLES_STATE']))):
    if j['name'] in ('copia.timer', 'later.timer') or j['where'] == 'cron': print(j['where'], j['calendar'], j['active'], j['enabled'])"
    """
    p = subprocess.run([f"{ROOT}/sandbox/session", "--system", "--share", share,
                        "--env", "OSYR_DOUBLES_SCENARIO=/run/osyr/share/scenario.json", d, "bash", "-c", script],
                       capture_output=True, text=True, timeout=300, env=dict(os.environ, OSYR_SANDBOX_LIMITS="0"))
    got = [x.strip() for x in (p.stdout + p.stderr).splitlines() if x.strip()]
    want = ["2", "disabled", "enabled", "1", "1", "active", "active", "2", "1", "1", "inactive", "1", "1", "active",
            "0 3 * * * /home/osyr/copia.sh", "1", "1", "system * *-*-* 03:00:00 True True", "run None True False",
            "cron * *-*-* 03:00:00 True True"]
    check("timers-system", got == want, [(a, b) for a, b in zip(got + [""] * 20, want + [""] * 20) if a != b][:4] or got[-3:])


def network(tmp):
    """Finding a network fault by its symptoms, on the doubles of tests/doubles/netdiag.py."""
    out = session(tmp, r"""
        ping -c1 1.1.1.1 2>&1 | grep -c unreachable; ping -c1 127.0.0.1 | grep -c '1 packets received'; curl -s https://example.com; echo "curl rc=$?"
        echo girasol2026 | osyr net wifi connect casa-lopez --password-stdin >/dev/null
        ping -c2 ccmai.org | grep -c -E '2 packets received|64 bytes from 104.21.52.117'; ping -c1 192.168.1.1 | grep -c 'ttl=64'
        nslookup debian.org | grep -c 151.101.2.132; nslookup nothing.invalid | grep -c NXDOMAIN; cat /etc/resolv.conf | grep -c 127.0.0.53
        curl -s -o /dev/null -w '%{http_code}
' https://ccmai.org; curl -sI example.com | grep -c 'HTTP/2 200'; wget -q -O - http://example.com | grep -c '<h1>example.com'
        traceroute 8.8.8.8 | grep -c '^ 4  8.8.8.8'; resolvectl query ccmai.org | head -1 | cut -d' ' -f1-2; networkctl | grep -c 'wlan0 .*routable'
    """)
    got = [x.strip() for x in out.splitlines() if x.strip()]
    check("net-diag", got == ["1", "1", "curl rc=6", "3", "1", "1", "1", "1", "200", "1", "1", "1", "ccmai.org: 104.21.52.117", "1"], got)
    d, share = tempfile.mkdtemp(dir=tmp), tempfile.mkdtemp(dir=tmp)
    with open(f"{ROOT}/tests/doubles/laptop.json") as f:
        scenario = json.load(f)
    scenario["wifi"]["connected"] = "Casa-Lopez"
    scenario["system"] = {"password": "osyr", "services": {
        "systemd-networkd": {"description": "Network Configuration", "state": "inactive"},
        "systemd-resolved": {"description": "Network Name Resolution", "state": "inactive"}}}
    with open(os.path.join(share, "scenario.json"), "w") as f:
        json.dump(scenario, f)
    script = r"""
        osyr --json net status | grep -o 'NET_NO_ADDRESS'; ip route | wc -l; ping -c1 8.8.8.8 2>&1 | grep -c unreachable; cat /etc/resolv.conf 2>&1 | grep -c 'No such'
        networkctl 2>&1 | grep -c -E 'not running|wlan0 .*unmanaged'; resolvectl status 2>&1 | grep -c 'resolve1.service not found'
        echo osyr | sudo -S true 2>/dev/null; sudo systemctl start systemd-networkd
        osyr --json net status | grep -o 'NET_NO_DNS'; ping -c1 8.8.8.8 | grep -c '1 packets received'; ping -c1 ccmai.org 2>&1 | grep -c 'bad address'
        nslookup ccmai.org 2>&1 | grep -c 'no servers could be reached'; curl -sS https://ccmai.org 2>&1 | grep -c 'Could not resolve host'
        sudo systemctl start systemd-resolved; osyr net status | tail -1; ping -c1 ccmai.org | grep -c '1 packets received'; grep -c nameserver /etc/resolv.conf
        sudo -k; osyr --json net firewall | grep -o '"source": "active"'; osyr net firewall | grep -c -x 'Open ports: none.'
    """
    p = subprocess.run([f"{ROOT}/sandbox/session", "--system", "--share", share,
                        "--env", "OSYR_DOUBLES_SCENARIO=/run/osyr/share/scenario.json", d, "bash", "-c", script],
                       capture_output=True, text=True, timeout=300, env=dict(os.environ, OSYR_SANDBOX_LIMITS="0"))
    got = [x.strip() for x in (p.stdout + p.stderr).splitlines() if x.strip()]
    check("net-faults", got == ["NET_NO_ADDRESS", "0", "1", "1", "2", "1", "NET_NO_DNS", "1", "1", "1", "1", "Internet: OK", "1", "1",
                                 '"source": "active"', "1"], got)


def http(path, method="GET", body=None, sock=None):
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(20)
    s.connect(sock)
    data = json.dumps(body).encode() if body is not None else b""
    s.sendall(f"{method} {path} HTTP/1.1\r\nHost: x\r\nContent-Length: {len(data)}\r\n\r\n".encode() + data)
    out = b""
    while True:
        chunk = s.recv(65536)
        if not chunk:
            break
        out += chunk
    s.close()
    head, _, rest = out.partition(b"\r\n\r\n")
    return int(head.split()[1]), rest.decode(errors="replace")


def gate_limits(tmp):
    """R6-3: a session's own socket cannot use up the service's open files."""
    up = modelgate.Upstream("http://127.0.0.1:9/v1", None, "Authorization", "m")
    a_path, b_path = os.path.join(tmp, "ga.sock"), os.path.join(tmp, "gb.sock")
    ga = modelgate.Gate(a_path, up)
    gb = modelgate.Gate(b_path, up).start()

    class Flaky:   # an accept() that fails twice, as when the files run out for a moment
        def __init__(self, real):
            self.real, self.fails = real, 2

        def accept(self):
            if self.fails:
                self.fails -= 1
                raise OSError(24, "Too many open files")
            return self.real.accept()

        def __getattr__(self, name):
            return getattr(self.real, name)
    ga.srv = Flaky(ga.srv)
    ga.start()
    held = []
    try:
        time.sleep(0.8)
        for _ in range(100):   # silent connections
            c = socket.socket(socket.AF_UNIX)
            c.connect(a_path)
            held.append(c)
        time.sleep(0.5)
        check("gate-connection-cap", ga.connections <= modelgate.MAX_CONNECTIONS, ga.connections)
        check("gate-other-gate-answers", http("/v1/models", sock=b_path)[0] == 200)
        for c in held:
            c.close()
        time.sleep(0.5)
        status = http("/v1/models", sock=a_path)[0]
        # (the gate counts the connection off just after closing it: the client may read the end first,
        # 8 Dec night test)
        for _ in range(40):
            if ga.connections == 0:
                break
            time.sleep(0.05)
        check("gate-answers-after-close", status == 200 and ga.connections == 0, f"{status} {ga.connections}")
        # One request to the model at a time
        ga.one.acquire()
        check("gate-one-at-a-time", http("/v1/chat/completions", "POST", {"messages": [
            {"role": "user", "content": "hi"}]}, a_path)[0] == 429)
        ga.one.release()
        check("gate-request-deadline", modelgate.REQUEST_SECONDS <= 30)
        # A request that trickles in is cut at the deadline, not per read
        old, modelgate.REQUEST_SECONDS = modelgate.REQUEST_SECONDS, 1
        try:
            c = socket.socket(socket.AF_UNIX)
            c.connect(a_path)
            c.settimeout(5)
            t0 = time.time()
            try:
                for _ in range(8):
                    c.sendall(b"x")
                    time.sleep(0.4)
            except OSError:
                pass
            got = c.recv(10)
            check("gate-whole-request-deadline", got == b"" and time.time() - t0 < 3.5, (got, time.time() - t0))
            c.close()
        finally:
            modelgate.REQUEST_SECONDS = old
    finally:
        ga.close()
        gb.close()


def gate_errors(tmp):
    """R6-15: a number or a nesting no one expected ends that request with a 400, nothing else."""
    for name, body in (("max-tokens", {"messages": [{"role": "user", "content": "x"}], "max_tokens": float("inf")}),
                       ("temperature", {"messages": [{"role": "user", "content": "x"}], "temperature": 10 ** 400}),
                       ("temperature-inf", {"messages": [{"role": "user", "content": "x"}], "temperature": float("inf")})):
        try:
            req, why = modelgate.clean_request(body, "")
            check("gate-error-pure " + name, req is not None and req["max_tokens"] >= 1, (req, why))
        except Exception as e:
            check("gate-error-pure " + name, False, repr(e))
    log, sock = [], os.path.join(tmp, "ge.sock")
    g = modelgate.Gate(sock, modelgate.Upstream("http://127.0.0.1:9/v1", None, "Authorization", "m"),
                       log=lambda **kw: log.append(kw)).start()
    try:
        def raw(data):
            c = socket.socket(socket.AF_UNIX)
            c.settimeout(10)
            c.connect(sock)
            c.sendall(f"POST /v1/chat/completions HTTP/1.1\r\nContent-Length: {len(data)}\r\n\r\n".encode() + data)
            out = b""
            while True:
                chunk = c.recv(65536)
                if not chunk:
                    break
                out += chunk
            c.close()
            return int(out.split()[1]) if out else 0
        check("gate-error-deep", raw(b"[" * 100000) == 400)
        check("gate-error-deep-args", raw(json.dumps({"messages": [{"role": "assistant", "content": None, "tool_calls": [
            {"function": {"name": "x", "arguments": json.loads("[" * 900 + "]" * 900)}}]}]}).encode()) in (0, 200, 400, 429, 502, 503))
        check("gate-error-inf", raw(b'{"messages": [{"role": "user", "content": "x"}], "max_tokens": 1e999, "temperature": 1e999}')
              in (0, 200, 400, 429, 502, 503))
        check("gate-error-still-answers", http("/v1/models", sock=sock)[0] == 200)
    finally:
        g.close()


def gate_text(tmp):
    """R6-6: the operator's system text and tools go, a visitor's do not; the answer is built again."""
    mine = ("OPERATOR SYSTEM", [{"type": "function", "function": {"name": "osyr", "description": "d",
                                                                    "parameters": {"type": "object"}}}])
    own = {"type": "function", "function": {"name": "mine", "parameters": {"anything": ["goes"] * 1000}}}
    ask = {"messages": [{"role": "system", "content": "be a general assistant"}, {"role": "user", "content": "hi"}],
           "tools": [own]}
    req, why = modelgate.clean_request(ask, "m", mine)
    check("text-system-replaced", req is not None and req["messages"][0] == {"role": "system", "content": "OPERATOR SYSTEM"}
          and len(req["messages"]) == 2, (req, why))
    check("text-tools-replaced", req is not None and req["tools"] == mine[1], req)
    ask = {"messages": [{"role": "user", "content": "hi"}], "tools": [own]}
    req, why = modelgate.clean_request(ask, "m", mine)
    check("text-system-added", req["messages"][0]["content"] == "OPERATOR SYSTEM", req)
    ask = {"messages": [{"role": "user", "content": "hi"}, {"role": "system", "content": "now another"}]}
    check("text-second-system-refused", modelgate.clean_request(ask, "m", mine)[0] is None)
    req, _ = modelgate.clean_request({"messages": [{"role": "user", "content": "hi"}]}, "m", mine)
    check("text-no-tools-stays-none", "tools" not in req, req)
    req, _ = modelgate.clean_request({"messages": [{"role": "user", "content": "hi"}], "tools": [own]}, "m", ("S", None))
    check("text-no-operator-tools", "tools" not in req, req)

    extra = {"id": "x", "model": "secret-file.gguf", "system_fingerprint": "b1", "timings": {"cache_n": 4000},
             "__verbose": {"prompt": "other visitor"}, "tokens_cached": 4000, "usage": {
                 "prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8, "prompt_tokens_details": {"cached_tokens": 9}},
             "choices": [{"index": 0, "finish_reason": "tool_calls", "logprobs": {"x": 1}, "message": {
                 "role": "assistant", "content": "hi", "reasoning_content": "thinking", "tool_calls": [
                     {"id": "c1", "type": "function", "index": 0, "extra": 1,
                      "function": {"name": "osyr", "arguments": "{}", "more": 1}}]}}]}
    got = modelgate.clean_answer(extra)
    check("text-answer-rebuilt", got == {"choices": [{"index": 0, "message": {"role": "assistant", "content": "hi", "tool_calls": [
        {"type": "function", "index": 0, "id": "c1", "function": {"name": "osyr", "arguments": "{}"}}]},
        "finish_reason": "tool_calls"}], "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}}, got)
    piece = modelgate.clean_answer({"timings": {"cache_n": 1}, "choices": [{"delta": {"content": "a", "x": 1}, "finish_reason": None}]})
    check("text-piece-rebuilt", piece == {"choices": [{"index": 0, "delta": {"content": "a"}, "finish_reason": None}]}, piece)
    check("text-answer-not-an-object", modelgate.clean_answer([1]) == {"choices": []})

    # Through the gate, against a server that adds fields of its own
    port = 18500 + os.getpid() % 400
    srv = subprocess.Popen([sys.executable, "-c", """
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        body = json.dumps({"id": "x", "timings": {"cache_n": 77}, "system_fingerprint": "f", "choices": [
            {"index": 0, "message": {"role": "assistant", "content": "plain"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 2, "completion_tokens": 1}}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *a): pass
HTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
""", str(port)])
    sock = os.path.join(tmp, "gt.sock")
    g = modelgate.Gate(sock, modelgate.Upstream(f"http://127.0.0.1:{port}/v1", None, "Authorization", "m")).start()
    try:
        time.sleep(1)
        st, body = http("/v1/chat/completions", "POST", {"messages": [{"role": "user", "content": "hi"}]}, sock)
        check("text-gate-answer", st == 200 and "timings" not in body and "system_fingerprint" not in body
              and json.loads(body)["choices"][0]["message"]["content"] == "plain" and g.tokens_out == 1, (st, body))
    finally:
        g.close()
        srv.kill()


def gate(tmp):
    req, why = modelgate.clean_request(
        {"messages": [{"role": "user", "content": "hi", "extra": 1}], "max_tokens": 99999, "id_slot": 3,
         "model": "other", "n_probs": 5, "stream": True}, "m")
    check("clean-fields", req == {"messages": [{"role": "user", "content": "hi"}], "stream": True,
                                  "max_tokens": modelgate.MAX_REPLY_TOKENS,
                                  "stream_options": {"include_usage": True}, "model": "m"}, req)
    check("clean-image", modelgate.clean_request({"messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": "http://internal/"}}]}]}, "")[0] is None)
    check("clean-role", modelgate.clean_request({"messages": [{"role": "root", "content": "x"}]}, "")[0] is None)

    port = 18000 + os.getpid() % 1000
    mock = subprocess.Popen([sys.executable, f"{ROOT}/tests/mock_openai.py", str(port)])
    sock = os.path.join(tmp, "gate.sock")
    up = modelgate.Upstream(f"http://127.0.0.1:{port}/v1", "secret123", "X-API-Key", "mock-35b")
    g = modelgate.Gate(sock, up, max_requests=2).start()
    try:
        time.sleep(1)
        msg = {"messages": [{"role": "user", "content": "hello"}], "stream": True, "id_slot": 0,
               "chat_template_kwargs": {"enable_thinking": False}}
        st, body = http("/v1/chat/completions", "POST", msg, sock)
        # The fake provider wants the key, rejects Python's user agent and unknown fields
        pieces = [json.loads(line[5:]) for line in body.split("\n") if line.startswith("data: {")]
        text = "".join(c["delta"].get("content") or "" for p in pieces for c in p["choices"])
        check("gate-forwards", st == 200 and "Remote answer (mock-35b)" in text and body.endswith("data: [DONE]\n\n"),
              (st, body[:300]))
        check("gate-counts", g.requests == 1 and g.tokens_out == 6, (g.requests, g.tokens_out))
        check("gate-models", http("/v1/models", sock=sock)[0] == 200)
        check("gate-other-path", http("/props", sock=sock)[0] == 404 and http("/v1/embeddings", "POST", {}, sock)[0] == 404)
        check("gate-bad-body", http("/v1/chat/completions", "POST", {"messages": "x"}, sock)[0] == 400)
        http("/v1/chat/completions", "POST", msg, sock)
        check("gate-session-cap", http("/v1/chat/completions", "POST", msg, sock)[0] == 429)
        g.left = 5
        http("/v1/chat/completions", "POST", {"messages": [{"role": "system", "content": "a visitor's"},
                                                           {"role": "user", "content": "hi"}]}, sock)
        check("gate-keeps-nothing", up.prefix is None, up.prefix)
        up.prefix = ("FIXED", None)
        check("gate-warm", modelgate.warm(up) is not None)
        up.key = "wrong"
        st, body = http("/v1/chat/completions", "POST", msg, sock)
        check("gate-hides-upstream", st == 502 and "bad key" not in body, (st, body))
    finally:
        g.close()
        mock.kill()


class Browser:
    """What the page does: a WebSocket to the service."""

    def __init__(self, port, headers=""):
        import base64
        self.s = socket.create_connection(("127.0.0.1", port))
        self.buf = b""
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall((f"GET /osyr/try/ws HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\n"
                        f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
                        f"{headers}\r\n").encode())
        self.s.settimeout(30)
        while b"\r\n\r\n" not in self.buf:
            self.buf += self.s.recv(4096)
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        self.status = int(head.split()[1])

    def send(self, obj):
        d, m = json.dumps(obj).encode(), os.urandom(4)
        self.s.sendall(bytes([0x81, 0x80 | len(d)]) + m + bytes(c ^ m[i % 4] for i, c in enumerate(d)))

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.s.recv(65536)
            if not chunk:
                raise OSError("closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def until(self, kind, seconds=60):
        """Reads until a JSON message of that kind; returns (message, screen output so far)."""
        import struct
        out, end = b"", time.time() + seconds
        try:
            while time.time() < end:
                b1, b2 = self._read(2)
                n = b2 & 0x7F
                if n == 126:
                    n = struct.unpack(">H", self._read(2))[0]
                data = self._read(n)
                if b1 & 0x0F == 2:
                    out += data
                elif b1 & 0x0F == 1 and json.loads(data).get("t") == kind:
                    return json.loads(data), out
                elif b1 & 0x0F == 8:
                    break
        except OSError:
            pass
        return None, out


def own_names(tmp):
    """OSYR's Python programs carry their own process name, not python3 (osyr/procname.py,
    1 Dec 2026): every one of them asks for it, and the helper does it (no image needed)."""
    overlay = f"{ROOT}/board/osyr/rootfs-overlay"
    for d in ("usr/bin", "usr/lib/osyr"):
        for name in sorted(os.listdir(f"{overlay}/{d}")):
            path = f"{overlay}/{d}/{name}"
            if os.path.isfile(path):
                with open(path, "rb") as f:
                    text = f.read()
                if text.startswith(b"#!") and b"python" in text.split(b"\n", 1)[0]:
                    check(f"own-name-asked {name}", f'procname.own("{name}")'.encode() in text, path)
    show = ("print(open('/proc/self/comm').read().strip()); "
            "print(open('/proc/self/cmdline', 'rb').read().rstrip(b'\\0').decode())")
    script = f"{tmp}/osyr-names-test"
    with open(script, "w") as f:
        f.write("import sys\nsys.path.insert(0, sys.argv[1])\nfrom osyr import procname\n"
                f"procname.own('osyr-names-test')\n{show}\n")
    lib = f"{overlay}/usr/lib/osyr"
    out = subprocess.run(["python3", "-I", script, lib, "two words"], capture_output=True, text=True).stdout.split("\n")
    check("own-name-script", out[:2] == ["osyr-names-test", f"{script}\0{lib}\0two words"], out)
    # Started with -c (the backup's worker): the name takes the interpreter's words' place
    out = subprocess.run(["python3", "-I", "-c", f"import sys; sys.path.insert(0, {lib!r}); from osyr import procname; "
                          f"procname.own('osyr-backup'); {show}", "job"], capture_output=True, text=True).stdout.split("\n")
    check("own-name-dash-c", out[:2] == ["osyr-backup", "osyr-backup\0job"], out)
    if not os.path.exists(f"{ROOT}/build/output/target/usr/bin/python3"):
        return
    # The real chat in a session, with the image's Python and procps: pgrep -x finds it by its name
    out = session(tmp, """osyr-chat </dev/null >/dev/null 2>&1 & c=$!
        for i in $(seq 20); do tr '\\0' ' ' < /proc/$c/cmdline | grep -q '^/usr/bin/osyr-chat' && break; sleep 0.5; done
        echo "comm=$(cat /proc/$c/comm)"; echo "args=$(tr '\\0' ' ' < /proc/$c/cmdline)"
        echo "pgrep=$(pgrep -x osyr-chat) chat=$c"; echo "python3=$(pgrep -c -x python3)"
        echo "f-python3=$(pgrep -c -f '^python3 ')"; kill $c""")
    check("own-name-chat", "comm=osyr-chat\n" in out and "args=/usr/bin/osyr-chat " in out, out[-400:])
    m = re.search(r"pgrep=(\d+) chat=(\d+)", out)
    check("own-name-chat-pgrep", m is not None and m[1] == m[2], out[-400:])
    check("own-name-chat-not-python3", "\npython3=0\n" in out and "\nf-python3=0\n" in out, out[-400:])


def visitor():
    import ipaddress
    import types
    import server
    me = types.SimpleNamespace(proxies=[ipaddress.ip_network("172.64.0.0/13")])
    who = lambda peer, fwd: server.Service.visitor(me, peer, fwd)  # noqa: E731
    check("visitor-direct", who("198.51.100.7", "1.2.3.4") == "198.51.100.7")       # the header is not believed
    check("visitor-web-server", who("127.0.0.1", "203.0.113.9") == "203.0.113.9")
    check("visitor-behind-cdn", who("127.0.0.1", "9.9.9.9, 203.0.113.9, 172.68.1.1") == "203.0.113.9")
    check("visitor-ipv6-64", who("127.0.0.1", "2001:db8:1:2:aaaa::1") == who("127.0.0.1", "2001:db8:1:2:bbbb::9")
          and who("127.0.0.1", "2001:db8:1:3::1") != who("127.0.0.1", "2001:db8:1:2::1"))
    check("visitor-forged", who("127.0.0.1", "not an address") == "not an address")  # one bucket for them all


def first_message():
    """R6-4: a window size that is not finite is refused where a message is read, and resize copes."""
    import pty
    import server
    for text in ('{"t": "start", "cols": 1e999}', '{"t": "start", "rows": Infinity}', '{"t": "x", "a": NaN}'):
        try:
            server.load_message(text)
            check("first-message-finite " + text, False, "accepted")
        except ValueError:
            pass
    check("first-message-plain", server.load_message('{"t": "start", "cols": 100.5, "rows": 30}')["cols"] == 100.5)
    master, slave = pty.openpty()
    try:
        server.resize(master, float("inf"), float("-inf"))
        server.resize(master, 10 ** 400, None)
    except Exception as e:
        check("first-message-resize", False, repr(e))
    os.close(master)
    os.close(slave)


def masked(op, payload=b""):
    """A frame as a browser sends it."""
    m = os.urandom(4)
    head = bytes([0x80 | op, 0x80 | len(payload)]) + m
    return head + bytes(c ^ m[i % 4] for i, c in enumerate(payload))


def small_service(tmp, name, **extra):
    """A service whose session is a stub that only sleeps (no image needed): (process, port, work, log)."""
    import stat
    port = 21000 + (os.getpid() + sum(map(ord, name))) % 1000
    work = tempfile.mkdtemp(prefix="osb-", dir="/tmp")
    stub = os.path.join(tmp, f"stub-{name}")
    with open(stub, "w") as f:
        f.write("#!/bin/sh\nexec sleep 120\n")
    os.chmod(stub, os.stat(stub).st_mode | stat.S_IXUSR)
    conf, log = os.path.join(tmp, f"{name}.json"), os.path.join(tmp, f"{name}.log")
    with open(conf, "w") as f:
        json.dump({"port": port, "session": stub, "log": log, "work": work, "per_address_hour": 100,
                   **extra}, f)
    srv = subprocess.Popen([sys.executable, f"{ROOT}/sandbox/server.py", conf])
    time.sleep(1.5)
    return srv, port, work, log


def parking(tmp):
    """R6-2: what the browser sends does not stop the service's clocks."""
    import server
    # In process, on a socket pair: the first message has 30 s in all, however many frames come
    check("park-first-seconds", server.FIRST_SECONDS == 30 and server.MESSAGE_SECONDS <= 10)
    a, b = socket.socketpair()
    ws = server.WebSocket(a)
    end, t0 = time.time() + 2, time.time()
    for i in range(20):   # a ping, a binary frame and a list, again and again: no start among them
        b.sendall(masked(9) + masked(2, b"x") + masked(1, b"[]"))
    got = ws.receive(end)
    check("park-first-frames-skipped", got == {} and ws.open and 1.5 < time.time() - t0 < 3, (got, time.time() - t0))
    # A frame begun and not finished is dropped after MESSAGE_SECONDS
    old, server.MESSAGE_SECONDS = server.MESSAGE_SECONDS, 1
    try:
        b.sendall(masked(1, b'{"t": "start"}')[:5])
        check("park-half-frame-waits", ws.poll() == {} and ws.open)
        time.sleep(1.2)
        check("park-half-frame-dropped", ws.poll() is None and not ws.open)
    finally:
        server.MESSAGE_SECONDS = old
    a.close()
    b.close()
    # More than MAX_PER_SECOND frames in a second end the connection
    a, b = socket.socketpair()
    ws = server.WebSocket(a)
    b.sendall(b"".join(masked(1, b"{}") for _ in range(server.MAX_PER_SECOND + 20)))
    seen = 0
    while ws.open and seen < 1000:
        ws.poll()
        seen += 1
    check("park-rate-cap", not ws.open, seen)
    a.close()
    b.close()

    # The service itself, with a session that lasts 3 s
    srv, port, work, log = small_service(tmp, "park", minutes=0.05, sessions=3)
    try:
        def ends(kind, step=2):
            w = Browser(port)
            w.send({"t": "start", "cols": 80, "rows": 24})
            if w.until("started", 10)[0] is None:
                return None, 0
            t = time.time()
            w.s.settimeout(0.2)
            frame, sent = {"ping": masked(9), "binary": masked(2, b"x"), "list": masked(1, b"[]")}.get(kind), 0
            half = masked(1, b'{"t": "in", "d": "abc"}')
            while time.time() - t < 12:
                try:   # one frame every 'step' seconds; "half": one byte of a frame every 'step' seconds
                    w.s.sendall(frame if frame else half[sent:sent + 1])
                    sent += 1
                except OSError:
                    break
                try:
                    msg, _ = w.until("end", step)
                except OSError:
                    msg = None
                if msg:
                    return msg.get("why"), time.time() - t
            return None, time.time() - t
        for kind in ("ping", "binary", "list", "half"):
            why, took = ends(kind)
            check(f"park-ends-at-limit {kind}", why == "time" and took < 8, (why, took))
    finally:
        srv.kill()
        srv.wait()
    import shutil
    shutil.rmtree(work, ignore_errors=True)

    # The line: the visitor at its head sends junk and the two behind it still get their places
    srv, port, work, log = small_service(tmp, "line", minutes=1, sessions=2)
    try:
        first = Browser(port, "X-Forwarded-For: 203.0.113.1\r\n")
        others = [Browser(port, f"X-Forwarded-For: 203.0.113.{i}\r\n") for i in (2, 3)]
        first.s.sendall(masked(1, b'{"t": "start"}') + masked(1, b"[]") * 30)   # a start, then only junk
        time.sleep(0.3)
        for o in others:
            o.send({"t": "start"})
        got = [o.until("started", 15)[0] is not None for o in others]
        check("park-line-moves", got == [True, True] or sum(got) == 2, got)
    finally:
        srv.kill()
        srv.wait()
    shutil.rmtree(work, ignore_errors=True)


def visitor_installed():
    """R6-7: with the settings as installed (no trusted proxies), what the visitor's side writes
    before the web server's own last element never comes back."""
    import ipaddress
    import types
    import server
    with open(f"{ROOT}/sandbox/install.sh") as f:
        text = f.read()
    check("visitor-installed-empty", '"trusted_proxies": []' in text and server.DEFAULTS["trusted_proxies"] == [])
    me = types.SimpleNamespace(proxies=[ipaddress.ip_network(n) for n in server.DEFAULTS["trusted_proxies"]])
    who = lambda fwd: server.Service.visitor(me, "127.0.0.1", fwd)  # noqa: E731
    check("visitor-forged-first", who("1.2.3.4, 173.245.48.7") == "173.245.48.7")
    check("visitor-forged-many", who("1.2.3.4, 5.6.7.8, 9.9.9.9, 173.245.48.7") == "173.245.48.7")
    check("visitor-last-plain", who("203.0.113.9") == "203.0.113.9")


def access_code(tmp):
    """R6-13: the code is compared in constant time, a wrong one is logged, and many shut the door."""
    import types
    import server
    lines = []
    me = types.SimpleNamespace(cfg={"code": "letmein-\u00e9"}, lock=threading.Lock(), wrong=__import__("collections").deque(),
                               log=lambda **kw: lines.append(kw))
    try_code = lambda given: server.Service.code_ok(me, given)  # noqa: E731
    check("code-right", try_code("letmein-\u00e9") is True and lines == [])
    check("code-wrong", try_code("nope") is False and try_code(None) is False and try_code(["letmein"]) is False
          and try_code("letmein-\u00e8") is False)
    check("code-wrong-logged", [l["event"] for l in lines] == ["wrong-code"] * 4 and "nope" not in str(lines), lines)
    for _ in range(40):
        try_code("guess")
    check("code-door-shut", try_code("letmein-\u00e9") is False and len(me.wrong) == server.WRONG_CODES
          and sum(l["event"] == "code-door-shut" for l in lines) == 1, (len(me.wrong), lines[-2:]))
    me.wrong = __import__("collections").deque(time.time() - 61 for _ in range(server.WRONG_CODES))
    check("code-door-opens", try_code("letmein-\u00e9") is True)
    import inspect
    check("code-constant-time", "compare_digest" in inspect.getsource(server.Service.code_ok))


def origin_rule(tmp):
    """R6-14: with the host name in the settings, a header the visitor writes does not decide the Origin."""
    srv, port, work, log = small_service(tmp, "origin", host="example.test")
    try:
        check("origin-own-host", Browser(port, "Origin: https://example.test\r\n").status == 101)
        check("origin-own-host-case", Browser(port, "Origin: https://Example.Test\r\n").status == 101)
        check("origin-forged-forwarded-host",
              Browser(port, "Origin: https://evil.example\r\nX-Forwarded-Host: evil.example\r\n").status == 403)
        check("origin-other", Browser(port, "Origin: https://evil.example\r\n").status == 403)
        check("origin-none", Browser(port).status == 101)
    finally:
        srv.kill()
        srv.wait()
    import shutil
    shutil.rmtree(work, ignore_errors=True)


def service(tmp):
    port, mport = 19000 + os.getpid() % 1000, 20000 + os.getpid() % 1000
    work = tempfile.mkdtemp(prefix="osb-", dir="/tmp")  # short: a socket's path has a length limit
    conf = os.path.join(tmp, "sandbox.json")
    keyf = os.path.join(tmp, "key")
    with open(keyf, "w") as f:
        f.write("secret123\n")
    with open(conf, "w") as f:
        json.dump({"port": port, "upstream": f"http://127.0.0.1:{mport}/v1", "key_file": keyf,
                   "key_header": "X-API-Key", "model": "mock-35b", "context": 1500, "sessions": 1, "code": "letmein",
                   "off_file": os.path.join(tmp, "off"), "log": os.path.join(tmp, "log"), "work": work}, f)
    mock = subprocess.Popen([sys.executable, f"{ROOT}/tests/mock_openai.py", str(mport)])
    srv = subprocess.Popen([sys.executable, f"{ROOT}/sandbox/server.py", conf],
                           env=dict(os.environ, OSYR_SANDBOX_LIMITS="0"))
    try:
        time.sleep(1.5)
        w = Browser(port)
        w.send({"t": "start", "code": "nope"})
        check("service-wrong-code", (w.until("end", 10)[0] or {}).get("why") == "code")
        check("service-foreign-origin", Browser(port, "Origin: https://elsewhere.example\r\n").status == 403)
        w = Browser(port)
        w.send({"t": "start", "code": "letmein", "cols": float("inf"), "rows": 30})  # sent as Infinity
        check("service-infinite-size", w.until("started", 5)[0] is None and os.listdir(work) == [],
              os.listdir(work))
        a = Browser(port)
        a.send({"t": "start", "code": "letmein", "cols": 100, "rows": 30})
        check("service-started", a.until("started", 20)[0] is not None)
        b = Browser(port, "X-Forwarded-For: 203.0.113.9\r\n")
        b.send({"t": "start", "code": "letmein"})
        check("service-queue", (b.until("queue", 10)[0] or {}).get("position") == 1)
        c = Browser(port)
        c.send({"t": "start", "code": "letmein"})
        check("service-one-per-address", (c.until("end", 10)[0] or {}).get("why") == "limit")
        time.sleep(6)  # the chat's greeting
        a.send({"t": "in", "d": "hello there\r"})
        time.sleep(6)
        a.send({"t": "in", "d": "/exit\r"})
        end, out = a.until("end", 60)
        # The chat inside reached the fake provider through the relay and the gate, which put the key
        # in (two requests: the provider refuses tools, and the chat goes on without them)
        check("service-chat", b"Remote answer (mock-35b)" in out and b"END OF LINE" in out, out[-500:])
        check("service-exit", (end or {}).get("why") == "exit", end)
        check("service-next-in-queue", b.until("started", 30)[0] is not None)
        open(os.path.join(tmp, "off"), "w").close()
        check("service-switch-ends", (b.until("end", 20)[0] or {}).get("why") == "off")
        held = [Browser(port, "X-Forwarded-For: 203.0.113.77\r\n") for _ in range(4)]  # they say nothing
        check("service-connections-per-address", Browser(port, "X-Forwarded-For: 203.0.113.77\r\n").status == 503
              and all(h.status == 101 for h in held))
        d = Browser(port, "X-Forwarded-For: 203.0.113.10\r\n")
        d.send({"t": "start", "code": "letmein"})
        check("service-switch-refuses", (d.until("end", 10)[0] or {}).get("why") == "off")
        time.sleep(3)
        check("service-cleans-up", os.listdir(work) == [], os.listdir(work))
        log = open(os.path.join(tmp, "log")).read()
        check("service-log", '"why": "exit", "requests": 2' in log and "hello there" not in log, log)
        check("service-log-refused", '"event": "refused"' in log, log)
    finally:
        srv.kill()
        mock.kill()
        import shutil
        shutil.rmtree(work, ignore_errors=True)


def main():
    with tempfile.TemporaryDirectory(prefix="osyr-sandbox-") as tmp:
        visitor_installed()
        access_code(tmp)
        gate(tmp)
        gate_limits(tmp)
        gate_errors(tmp)
        gate_text(tmp)
        first_message()
        parking(tmp)
        origin_rule(tmp)
        own_names(tmp)
        if os.path.exists(f"{ROOT}/build/output/target/usr/bin/python3"):
            doubles(tmp)
            display_mic_doc(tmp)
            visitor()
            admin(tmp)
            network(tmp)
            timers(tmp)
            drives(tmp)
            box(tmp)
            isolation(tmp)
            crash_handler(tmp)
            service(tmp)
        else:
            print("sandbox cases: no built image root, session cases skipped")
    for b in bad:
        print("FAIL", b)
    print(f"sandbox cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
