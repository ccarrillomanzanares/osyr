#!/usr/bin/env python3
"""OSYR — cases for the settings of 9 Dec 2026: the lock screen that says what to do, and the settings the
assistant can change (osyr ui lock|screen-off|suspend|lid|keyboard|clock, osyr sys time), with the root helper
/usr/lib/osyr/osyr-settings-root, its sudoers rule, osyr-idle's arguments and the chat's questions.

Usage: tests/settings_cases.py     prints the cases that fail; exit code 1 if any. No root, no sway.
What needs a real session (swaylock, logind, the real sudo) is in tests/vm-checks.sh, section [settings].
"""
import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
HELPER = os.path.join(LIB, "osyr-settings-root")
IDLE = os.path.join(OVERLAY, "usr", "bin", "osyr-idle")
TMP = tempfile.mkdtemp(prefix="osyr-settings-")
HOME = os.path.join(TMP, "home")
ETC = os.path.join(TMP, "etc")
ZONES = os.path.join(TMP, "zoneinfo")
BIN = os.path.join(TMP, "bin")
for d in (HOME, ETC, BIN):
    os.makedirs(d)

# A small tzdata: compiled zones start with TZif; one that does not, and a link that leaves the tree
for z in ("Europe/Madrid", "Europe/Lisbon", "Atlantic/Canary", "America/Mexico_City", "America/Cancun",
          "Australia/Sydney", "Australia/Perth", "UTC"):
    os.makedirs(os.path.dirname(os.path.join(ZONES, z)), exist_ok=True)
    with open(os.path.join(ZONES, z), "wb") as f:
        f.write(b"TZif2 pretend")
with open(os.path.join(ZONES, "Europe", "Fake"), "w") as f:
    f.write("not a zone")
os.symlink("/etc/passwd", os.path.join(ZONES, "Europe", "Out"))
with open(os.path.join(ZONES, "iso3166.tab"), "w") as f:
    f.write("# code\tname\nES\tSpain\nPT\tPortugal\nMX\tMexico\nAU\tAustralia\n")
with open(os.path.join(ZONES, "zone.tab"), "w") as f:
    f.write("# zones\nES\t+4024-00341\tEurope/Madrid\nES\t+2806-01524\tAtlantic/Canary\nPT\t+3843-00908\tEurope/Lisbon\n"
            "MX\t+1924-09909\tAmerica/Mexico_City\nMX\t+2105-08646\tAmerica/Cancun\n"
            "AU\t-3352+15113\tAustralia/Sydney\nAU\t-3157+11551\tAustralia/Perth\n")
RULES = os.path.join(TMP, "evdev.lst")
with open(RULES, "w") as f:
    f.write("! model\n  pc105  Generic\n\n! layout\n  us              English (US)\n  es              Spanish\n"
            "  latam           Spanish (Latin American)\n  fr              French\n\n! variant\n  intl  us: English (intl)\n")

# A pretend sudo: '-n HELPER ...' runs the tree's helper (not root: it writes under TMP); the rest fails
SUDO = os.path.join(BIN, "sudo")
with open(SUDO, "w") as f:
    f.write(f"""#!/bin/sh
echo "$*" >> {TMP}/sudo.log
[ "$1" = -k ] && exit 0
# -v: the password typed to sudo (here: the file says whether it was given)
[ "$1" = -v ] && {{ [ -e {TMP}/password-given ]; exit $?; }}
[ "$1" = -n ] && shift
# the one command /etc/sudoers.d/zz-osyr-power allows: never really suspends; the file says whether it is refused
[ "$1 $2" = "/usr/bin/systemctl suspend" ] && {{ [ -e {TMP}/suspend-refused ] && {{ echo "sudo: a password is required" >&2; exit 1; }}; exit 0; }}
[ "$1" = /usr/lib/osyr/osyr-settings-root ] || exit 1
shift
exec env OSYR_ZONEINFO={ZONES} OSYR_SETTINGS_ETC={ETC} python3 {HELPER} "$@"
""")
os.chmod(SUDO, 0o755)
os.environ.update(HOME=HOME, XDG_CONFIG_HOME=os.path.join(HOME, ".config"), XDG_RUNTIME_DIR=HOME,
                  XDG_STATE_HOME=os.path.join(HOME, ".state"), OSYR_TEST_SUDO=SUDO, OSYR_ZONEINFO=ZONES,
                  OSYR_LOCALTIME=os.path.join(ETC, "localtime"), OSYR_XKB_RULES=RULES,
                  OSYR_LID_CONF=os.path.join(ETC, "systemd", "logind.conf.d", "50-osyr-lid.conf"))
os.environ.pop("SWAYSOCK", None)
# timedatectl answers nothing here (as on the image, which has no timedated)
with open(os.path.join(BIN, "timedatectl"), "w") as f:
    f.write("#!/bin/sh\nexit 1\n")
os.chmod(os.path.join(BIN, "timedatectl"), 0o755)
os.environ["PATH"] = BIN + ":" + os.environ["PATH"]
sys.path.insert(0, LIB)
from osyr import cli, clock, idle, lockscreen, theme, ui  # noqa: E402

FAILED, COUNT = [], [0]


def check(name, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def osyr(*words):
    """The command as the chat runs it: its JSON (stdin not a terminal)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        cli.main([*words, "--json"])
    return json.loads(out.getvalue().strip().splitlines()[-1])


def helper(*words, **env):
    p = subprocess.run([sys.executable, HELPER, *words], capture_output=True, text=True,
                       env=dict(os.environ, OSYR_SETTINGS_ETC=ETC, **env))
    return p.returncode, json.loads(p.stdout.strip().splitlines()[-1])


def idle_conf():
    try:
        return open(idle.conf_path()).read()
    except OSError:
        return ""


# --- the root helper -------------------------------------------------------------------------------

def helper_cases():
    rc, r = helper("timezone", "Europe/Lisbon")
    link = os.path.join(ETC, "localtime")
    check("helper-zone-set", rc == 0 and r["ok"] and os.path.realpath(link) == os.path.join(ZONES, "Europe/Lisbon"),
          f"{r} {os.path.realpath(link)}")
    for bad in ("Europe/Fake", "Europe/Out", "../etc/passwd", "Europe/../../etc/passwd", "posix/Europe/Madrid",
                "Europe/Madrid; rm -rf /", "/etc/passwd", "Nowhere/City", ""):
        rc, r = helper("timezone", bad)
        check(f"helper-zone-refused {bad!r}", rc == 1 and r["code"] == "TIME_ZONE_UNKNOWN", str(r))
    check("helper-zone-unchanged", os.path.realpath(link) == os.path.join(ZONES, "Europe/Lisbon"))
    rc, r = helper("lid", "ignore")
    conf = open(os.path.join(ETC, "systemd", "logind.conf.d", "50-osyr-lid.conf")).read()
    check("helper-lid", rc == 0 and "HandleLidSwitch=suspend\n" in conf and "HandleLidSwitchExternalPower=ignore\n" in conf
          and "HandleLidSwitchDocked=ignore" in conf and conf.count("[Login]") == 1 and r["battery"] == "suspend", conf)
    for bad in (("lid", "poweroff"), ("lid", "lock", "ignore"), ("lid", "suspend", "suspend"), ("lid",),
                ("timezone",), ("reboot",), ("lid", "hibernate")):
        rc, r = helper(*bad)
        check(f"helper-refused {' '.join(bad)}", rc == 1 and not r["ok"], str(r))
    head = open(HELPER).readline().strip()
    check("helper-isolated-python", head == "#!/usr/bin/python3 -I", head)
    src = open(HELPER).read()
    check("helper-only-procname", [l.strip() for l in src.splitlines() if "from osyr" in l] == ["from osyr import procname  # noqa: E402  (its own name in ps and pgrep, not python3)"])
    rule = [l for l in open(os.path.join(OVERLAY, "etc", "sudoers.d", "zz-osyr-settings")) if not l.startswith("#")]
    src_reload = src.replace(" ", "")
    check("helper-lid-hup-and-read-back", '"kill","-s","HUP","systemd-logind.service"' in src_reload
          and '"HandleLidSwitchExternalPower"' in src_reload and "busctl" in src, "")
    rules = sudoers_rules()
    settings = [r for r in rules if r[0] == "zz-osyr-settings"]
    people = " ".join(r[3] for r in settings if r[1] == "%osyr-people")
    wheel = " ".join(r[3] for r in settings if r[1] == "%wheel")
    H = "/usr/lib/osyr/osyr-settings-root "
    check("sudoers-settings-people", people == ", ".join([H + w + " *" for w in ("timezone", "lid", "power", "login-look")] + [H + "bt-reset"]), people)
    check("sudoers-settings-wheel", wheel == ", ".join(H + w + " *" for w in ("llama-threads", "power-limit", "background")), wheel)
    check("sudoers-settings-two-rules", len(settings) == 2, str(settings))


def bt_reset_cases():
    log = os.path.join(TMP, "btreset.log")
    good = json.dumps({"ok": True, "code": "OK", "step": "reload-btusb", "steps": ["reload-btusb"], "evil": "x"})
    rc, r = helper("bt-reset", SUDO_UID="1001", OSYR_SETTINGS_OUTPUT=good, OSYR_SETTINGS_LOG=log)
    check("bt-reset: a person may; the program's answer is passed on, only its known keys",
          rc == 0 and r["ok"] and r["step"] == "reload-btusb" and "evil" not in r, str(r))
    ran = [json.loads(l) for l in open(log)]
    check("bt-reset: runs the recovery program by absolute path, with the one word reset",
          ["/usr/lib/osyr/osyr-bt-recover", "reset"] in ran, str(ran))
    bad = json.dumps({"ok": False, "code": "BT_RESET_FAILED", "steps": ["reload-btusb", "port-power-cycle"]})
    rc, r = helper("bt-reset", SUDO_UID="1001", OSYR_SETTINGS_OUTPUT=bad, OSYR_SETTINGS_LOG=log)
    check("bt-reset: a failure is passed on", rc == 1 and r["code"] == "BT_RESET_FAILED" and len(r["steps"]) == 2, str(r))
    rc, r = helper("bt-reset", SUDO_UID="1001", OSYR_SETTINGS_OUTPUT="garbage", OSYR_SETTINGS_LOG=log)
    check("bt-reset: no valid answer is a failure", rc == 1 and r["code"] == "BT_RESET_FAILED", str(r))
    busy = json.dumps({"ok": False, "code": "BT_BUSY", "error": "a recovery is already running"})
    rc, r = helper("bt-reset", SUDO_UID="1001", OSYR_SETTINGS_OUTPUT=busy, OSYR_SETTINGS_LOG=log)
    check("bt-reset: a busy recovery is passed on as BT_BUSY", rc == 1 and r["code"] == "BT_BUSY", str(r))
    rc, r = helper("bt-reset", "x", SUDO_UID="1001", OSYR_SETTINGS_OUTPUT=good, OSYR_SETTINGS_LOG=log)
    check("bt-reset: an argument is refused", rc == 1 and r["code"] == "USAGE", str(r))
    rc, r = helper("bt-reset", SUDO_UID="4242", OSYR_SETTINGS_OUTPUT=good, OSYR_SETTINGS_LOG=log)
    check("bt-reset: a stranger is refused", rc == 1 and r["code"] == "NOT_ALLOWED", str(r))


def sudoers_rules():
    """[(file, who, hosts=(runas), tag-and-commands)] of every rule line of the tree's zz-osyr-* files."""
    out = []
    folder = os.path.join(OVERLAY, "etc", "sudoers.d")
    for name in sorted(os.listdir(folder)):
        if not name.startswith("zz-osyr-"):
            continue
        for line in open(os.path.join(folder, name)):
            line = line.strip()
            if line and not line.startswith("#"):
                who, rest = line.split(None, 1)
                spec, _, cmds = rest.partition(" NOPASSWD: ")
                out.append((name, who, spec, cmds))
    return out


def sudoers_cases():
    rules = sudoers_rules()
    check("sudoers-files", {r[0] for r in rules} == {"zz-osyr-cron", "zz-osyr-disk", "zz-osyr-firefox", "zz-osyr-firewall",
                                                        "zz-osyr-homekey", "zz-osyr-power", "zz-osyr-settings", "zz-osyr-share"}, str(rules))
    check("sudoers-groups-only", all(r[1] in ("%osyr-people", "%wheel") for r in rules), str([r[1] for r in rules]))
    check("sudoers-no-user-name", not any(r[1] == "osyr" or not r[1].startswith("%") for r in rules))
    check("sudoers-nopasswd-root-only", all(r[2] == "ALL=(root)" and r[3] for r in rules), str(rules))
    check("sudoers-admin-only-by-wheel", all(r[1] == "%osyr-people" for r in rules if r[0] != "zz-osyr-settings")
          and not any(w in r[3] for r in rules if r[1] == "%osyr-people" for w in ("llama-threads", "background")))
    home = [r for r in rules if r[0] == "zz-osyr-homekey"]
    check("sudoers-homekey-exact", home == [("zz-osyr-homekey", "%osyr-people", "ALL=(root)", "/usr/lib/osyr/osyr-homekey passwd, /usr/lib/osyr/osyr-homekey recovery, /usr/lib/osyr/osyr-homekey status")], str(home))
    # the names in the files are the interface's (M0): a renamed group would silently open nothing
    from osyr import multiuser as mu
    check("sudoers-group-is-mu-group", mu.GROUP == "osyr-people" and mu.ADMIN_GROUP == "wheel")
    helper_src = open(HELPER).read()
    check("helper-group-names-are-mu", f'PEOPLE_GROUP = "{mu.GROUP}"' in helper_src and f'ADMIN_GROUP = "{mu.ADMIN_GROUP}"' in helper_src)
    # syntax, when the host has visudo (read-only: -c -f checks the file and writes nothing)
    visudo = next((os.path.join(d, "visudo") for d in ("/usr/sbin", "/sbin", "/usr/bin") if os.access(os.path.join(d, "visudo"), os.X_OK)), None)
    if visudo:
        folder = os.path.join(OVERLAY, "etc", "sudoers.d")
        for name in sorted(n for n in os.listdir(folder) if n.startswith("zz-osyr-")):   # (00-osyr-defaults has settings the host's sudo may not know)
            p = subprocess.run([visudo, "-c", "-q", "-f", os.path.join(folder, name)], capture_output=True, text=True)
            check(f"visudo {name}", p.returncode == 0, p.stderr.strip()[-200:])


def who_cases():
    """Who may change what: the helper reads the caller from SUDO_UID and the account files in /etc, not from words."""
    with open(os.path.join(ETC, "passwd"), "w") as f:
        f.write("root:x:0:0::/root:/bin/sh\nalice:x:1001:990::/home/alice:/bin/sh\nbob:x:1002:990::/home/bob:/bin/sh\n"
                "carl:x:1003:1003::/home/carl:/bin/sh\ndora:x:1004:100::/home/dora:/bin/sh\n")
    with open(os.path.join(ETC, "group"), "w") as f:
        f.write("wheel:x:10:bob,dora\nosyr-people:x:990:\ncarl:x:1003:\nusers:x:100:\n")
    mirror = os.path.join(TMP, "login-look.conf")
    look = ("login-look", "dark", "blue", "es", "us")
    threads = os.path.join(ETC, "osyr", "llama-threads.conf")
    # an ordinary person (primary group osyr-people): the everyday settings, never the others
    for words in (("timezone", "Europe/Madrid"), ("lid", "lock"), ("power", "auto")):
        rc, r = helper(*words, SUDO_UID="1001")
        check(f"person-allowed {words[0]}", rc == 0 and r["ok"], str(r))
    for words in (("llama-threads", "4"), ("llama-threads", "default"), ("background", "pause"), ("background", "resume")):
        rc, r = helper(*words, SUDO_UID="1001")
        check(f"person-refused {words[0]} {words[1]}", rc == 1 and r.get("code") == "ADMIN_ONLY", str(r))
    check("person-refused-wrote-nothing", not os.path.exists(threads))
    rc, r = helper(*look, SUDO_UID="1001", OSYR_LOGIN_MIRROR=mirror)
    check("person-login-look-does-nothing", rc == 0 and r["ok"] and r["changed"] is False and "administrator" in r["skipped"]
          and not os.path.exists(mirror), str(r))
    # an administrator (wheel) who is also a person, and one who is in wheel only (not in osyr-people)
    for uid in ("1002", "1004"):
        rc, r = helper("llama-threads", "4", SUDO_UID=uid)
        check(f"admin-threads {uid}", rc == 0 and r["ok"] and "CAP_THREADS=4" in open(threads).read(), str(r))
        rc, r = helper("background", "resume", SUDO_UID=uid)
        check(f"admin-background {uid}", rc == 0 and r["ok"], str(r))
        rc, r = helper("timezone", "Europe/Lisbon", SUDO_UID=uid)
        check(f"admin-timezone {uid}", rc == 0 and r["ok"], str(r))
    rc, r = helper(*look, SUDO_UID="1002", OSYR_LOGIN_MIRROR=mirror)
    check("admin-login-look-written", rc == 0 and r["ok"] and r["changed"] is True and "THEME=dark" in open(mirror).read(), str(r))
    # not a person at all: an account outside osyr-people and wheel, an unknown uid, a junk SUDO_UID
    for uid in ("1003", "4242", "abc", "-1", ""):
        for words in (("timezone", "Europe/Madrid"), ("lid", "lock"), ("llama-threads", "4"), look):
            rc, r = helper(*words, SUDO_UID=uid, OSYR_LOGIN_MIRROR=mirror)
            check(f"stranger-refused {uid!r} {words[0]}", rc == 1 and r.get("code") == "NOT_ALLOWED", str(r))
    # words on the line never name the caller; a wrong word is still refused for an admin
    rc, r = helper("llama-threads", "999", SUDO_UID="1002")
    check("admin-bad-word-refused", rc == 1 and r["code"] == "USAGE", str(r))
    # the root shell (SUDO_UID 0) is an administrator
    rc, r = helper("background", "resume", SUDO_UID="0")
    check("root-allowed", rc == 0 and r["ok"], str(r))
    os.unlink(threads)


# --- osyr ui lock | screen-off | suspend | lid --------------------------------------------------------

def idle_cases():
    os.unlink(os.environ["OSYR_LID_CONF"])   # (the helper's cases wrote one)
    r = osyr("ui", "lock")
    check("lock-show-default", r["ok"] and r["data"]["lock_minutes"] == 20, str(r))
    r = osyr("ui", "screen-off")
    check("screen-off-default-after-lock", r["data"]["screen_off_minutes"] == 25, str(r))
    r = osyr("ui", "lock", "30")
    check("lock-set", r["ok"] and "LOCK_MINUTES=30" in idle_conf(), str(r))
    r = osyr("ui", "lock", "0.5")
    check("lock-under-a-minute-refused", r["code"] == "USAGE", str(r))
    # turning the lock off: the administrator password, typed to sudo itself (sudo -k, then sudo -v)
    open(os.path.join(TMP, "sudo.log"), "a").close()
    before = open(os.path.join(TMP, "sudo.log")).read()
    r = osyr("ui", "lock", "off")
    asked = open(os.path.join(TMP, "sudo.log")).read()[len(before):].split("\n")
    check("lock-off-password-not-given", r["code"] == "SUDO_FAILED" and "LOCK_MINUTES=30" in idle_conf(), str(r))
    check("lock-off-forgets-then-asks", asked[:2] == ["-k", "-v"], str(asked))
    r = osyr("ui", "lock", "off", "--confirm", "x")
    check("lock-off-no-token-way", r["code"] == "USAGE" and "LOCK_MINUTES=30" in idle_conf(), str(r))
    open(os.path.join(TMP, "password-given"), "w").close()
    r = osyr("ui", "lock", "off")
    os.unlink(os.path.join(TMP, "password-given"))
    check("lock-off-with-password", r["ok"] and "LOCK_MINUTES=0" in idle_conf(), str(r))
    r = osyr("ui", "lock", "off")
    check("lock-off-again-no-question", r["ok"], str(r))
    osyr("ui", "lock", "20")
    r = osyr("ui", "screen-off", "10")
    check("screen-off-set", r["ok"] and "SCREEN_OFF_MINUTES=10" in idle_conf() and "LOCK_MINUTES=20" in idle_conf(),
          idle_conf())
    r = osyr("ui", "screen-off", "999")
    check("screen-off-bound", r["code"] == "USAGE", str(r))
    r = osyr("ui", "suspend")
    check("suspend-default-30", r["data"]["battery_minutes"] == 30 and r["data"]["plugged_minutes"] == 30, str(r))
    r = osyr("ui", "suspend", "15", "--battery")
    check("suspend-battery", r["ok"] and r["data"]["battery_minutes"] == 15 and r["data"]["plugged_minutes"] == 30, str(r))
    r = osyr("ui", "suspend", "60")
    check("suspend-both", r["data"]["battery_minutes"] == 60 and r["data"]["plugged_minutes"] == 60, str(r))
    r = osyr("ui", "suspend", "off", "--plugged")
    check("suspend-plugged-off", r["data"]["battery_minutes"] == 60 and r["data"]["plugged_minutes"] == 0, str(r))
    r = osyr("ui", "suspend", "2")
    check("suspend-bound", r["code"] == "USAGE", str(r))
    r = osyr("ui", "suspend", "10", "--battery", "--plugged")
    check("suspend-one-or-the-other", r["code"] == "USAGE", str(r))
    # osyr ui suspend now: sudo -n /usr/bin/systemctl suspend (the pretend sudo; never a real sleep)
    before = idle_conf()
    open(os.path.join(TMP, "sudo.log"), "w").close()
    r = osyr("ui", "suspend", "now")
    log = open(os.path.join(TMP, "sudo.log")).read()
    check("suspend-now", r["ok"] and r["data"] == {"suspended": True} and log == "-n /usr/bin/systemctl suspend\n"
          and idle_conf() == before, f"{r} {log!r}")
    check("suspend-now-trace", idle.suspend_now(argparse.Namespace(battery=False, plugged=False)).trace == "now=true rc=0")
    open(os.path.join(TMP, "sudo.log"), "w").close()
    r = osyr("ui", "suspend", "now", "--battery")
    check("suspend-now-no-flags", r["code"] == "USAGE" and open(os.path.join(TMP, "sudo.log")).read() == "", str(r))
    open(os.path.join(TMP, "suspend-refused"), "w").close()
    r = osyr("ui", "suspend", "now")
    os.unlink(os.path.join(TMP, "suspend-refused"))
    check("suspend-now-refused-shown", not r["ok"] and r["code"] == "SUSPEND_FAILED" and "password is required" in str(r), str(r))
    check("suspend-still-shows", osyr("ui", "suspend")["data"]["plugged_minutes"] == 0 and idle_conf() == before)
    check("suspend-word-bound", osyr("ui", "suspend", "later")["code"] == "USAGE")
    # the file is data: a line that is not a number is ignored, the other values are kept
    with open(idle.conf_path(), "a") as f:
        f.write("LOCK_MINUTES=$(touch /tmp/x)\nSCREEN_OFF_MINUTES=abc\n")
    check("conf-junk-ignored", idle.settings()["lock_minutes"] == 20 and idle.settings()["screen_off_minutes"] == 10,
          str(idle.settings()))
    # the lid
    r = osyr("ui", "lid")
    check("lid-show-default", r["data"] == {"battery": "suspend", "plugged": "suspend"}, str(r))
    for w in ("nothing", "lock"):
        r = osyr("ui", "lid", w)
        check(f"lid-{w}-on-battery-refused", r["code"] == "LID_BATTERY_SUSPENDS", str(r))
    r = osyr("ui", "lid", "nothing", "--plugged")
    check("lid-plugged-nothing", r["ok"] and r["data"] == {"battery": "suspend", "plugged": "nothing", "applied": False},
          str(r))
    check("lid-shown-again", osyr("ui", "lid")["data"] == {"battery": "suspend", "plugged": "nothing"})
    r = osyr("ui", "lid", "suspend")
    check("lid-battery-suspend-changes-nothing", r["ok"] and r["data"]["plugged"] == "nothing"
          and osyr("ui", "lid")["data"] == {"battery": "suspend", "plugged": "nothing"}, str(r))
    log = open(os.path.join(TMP, "sudo.log")).read()
    check("lid-through-sudo-n", "-n /usr/lib/osyr/osyr-settings-root lid ignore" in log
          and "lid suspend" not in log, log)


# --- osyr sys time ---------------------------------------------------------------------------------

def time_cases():
    os.symlink(os.path.join(ZONES, "Europe/Madrid"), os.path.join(ETC, "localtime.new"))
    os.replace(os.path.join(ETC, "localtime.new"), os.path.join(ETC, "localtime"))
    r = osyr("sys", "time")
    check("time-show", r["ok"] and r["data"]["zone"] == "Europe/Madrid" and "automatic" in r["data"], str(r))
    r = osyr("sys", "time", "zones", "australia")
    zs = [z["zone"] for z in r["data"].get("zones", [])]
    check("zones-by-country", zs == ["Australia/Perth", "Australia/Sydney"], str(r))
    r = osyr("sys", "time", "zones", "mexico")
    check("zones-by-country-name-not-in-path", "America/Cancun" in [z["zone"] for z in r["data"]["zones"]], str(r))
    check("zones-none", osyr("sys", "time", "zones", "atlantis")["code"] == "TIME_ZONE_NONE")
    r = osyr("sys", "time", "zone", "lisbon")
    check("zone-by-city", r["ok"] and r["data"]["zone"] == "Europe/Lisbon"
          and os.path.realpath(os.path.join(ETC, "localtime")) == os.path.join(ZONES, "Europe/Lisbon"), str(r))
    r = osyr("sys", "time", "zone", "Mexico", "City")
    check("zone-two-words", r["ok"] and r["data"]["zone"] == "America/Mexico_City", str(r))
    r = osyr("sys", "time", "zone", "america")
    check("zone-ambiguous", r["code"] == "TIME_ZONE_AMBIGUOUS", str(r))
    r = osyr("sys", "time", "zone", "Narnia")
    check("zone-unknown", r["code"] == "TIME_ZONE_UNKNOWN", str(r))
    r = osyr("sys", "time", "zone")
    check("zone-show", r["data"]["zone"] == "America/Mexico_City", str(r))
    # the link is the truth: a timedated that is already running answers with the zone it read at its start
    stale = os.path.join(BIN, "timedatectl")
    with open(stale, "w") as f:
        f.write("#!/bin/sh\necho Timezone=Asia/Tokyo; echo NTP=yes; echo NTPSynchronized=yes\n")
    link = os.path.join(ETC, "localtime")

    def point(target):
        if os.path.lexists(link):
            os.unlink(link)
        if target is not None:
            os.symlink(target, link)
    try:
        point(os.path.join(ZONES, "Europe/Lisbon"))
        check("zone-link-beats-stale-timedated", clock.zone_now()[0] == "Europe/Lisbon", str(clock.zone_now()))
        check("zone-show-ignores-stale", osyr("sys", "time", "zone")["data"]["zone"] == "Europe/Lisbon")
        check("time-show-ignores-stale", osyr("sys", "time")["data"]["zone"] == "Europe/Lisbon")
        check("zone-link-ntp-still-asked", clock.zone_now()[1:] == (True, True), str(clock.zone_now()))
        point(os.path.relpath(os.path.join(ZONES, "Europe/Madrid"), ETC))
        check("zone-link-relative", clock.zone_now()[0] == "Europe/Madrid", str(clock.zone_now()))
        point(os.path.join("..", os.path.relpath(ZONES, os.path.dirname(ETC)), "Atlantic", "..", "Atlantic/Canary"))
        check("zone-link-dotdot-normalised", clock.zone_now()[0] == "Atlantic/Canary", str(clock.zone_now()))
        point("/etc/passwd")
        check("zone-link-outside-not-trusted", clock.zone_now()[0] == "Asia/Tokyo", str(clock.zone_now()))
        point(os.path.join(ZONES, "Europe/Nowhere"))
        check("zone-link-unknown-not-trusted", clock.zone_now()[0] == "Asia/Tokyo", str(clock.zone_now()))
        point(None)
        check("zone-link-missing-falls-back", clock.zone_now()[0] == "Asia/Tokyo", str(clock.zone_now()))
        with open(link, "w") as f:
            f.write("TZif2 pretend")
        check("zone-regular-file-falls-back", clock.zone_now()[0] == "Asia/Tokyo", str(clock.zone_now()))
        with open(stale, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        check("zone-regular-file-utc", clock.zone_now()[0] == "UTC", str(clock.zone_now()))
        point(os.path.join(ZONES, "Europe/Out"))
        check("zone-link-via-outside-link-utc", clock.zone_now()[0] == "UTC", str(clock.zone_now()))
    finally:
        with open(stale, "w") as f:
            f.write("#!/bin/sh\nexit 1\n")
        point(os.path.join(ZONES, "America/Mexico_City"))


# --- keyboard, clock, lock screen --------------------------------------------------------------------

def ui_cases():
    check("keyboard-default", osyr("ui", "keyboard")["data"]["layout"] == "es")
    r = osyr("ui", "keyboard", "us")
    conf = open(ui.keyboard_conf()).read()
    check("keyboard-set", r["ok"] and "xkb_layout us\n" in conf, conf)
    check("keyboard-by-name", osyr("ui", "keyboard", "French")["data"]["layout"] == "fr")
    r = osyr("ui", "keyboard", "us; exec rm")
    check("keyboard-unknown", r["code"] == "UI_KEYBOARD_UNKNOWN" and "xkb_layout fr" in open(ui.keyboard_conf()).read(),
          str(r))
    check("clock-default", osyr("ui", "clock")["data"]["hours"] == 24 and ui.clock_format() == "%H:%M")
    r = osyr("ui", "clock", "12")
    check("clock-12", r["ok"] and ui.clock_format() == "%I:%M %p", str(r))
    check("clock-bad", osyr("ui", "clock", "13")["code"] == "USAGE")
    osyr("ui", "clock", "24")
    # the picture: fixed words in the person's language, the size asked, nothing else
    try:
        import PIL  # noqa: F401
    except ImportError:
        print("(no Pillow here: the lock picture is checked in the image)")
        return
    font = next((f for f in ("/usr/share/fonts/dejavu/DejaVuSansMono.ttf",
                             "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf") if os.path.exists(f)), None)
    if font:
        lockscreen.FONT = font
        from PIL import Image
        for lang in ("es", "en", "fr", "de", "it", "pt", "ca", "xx"):
            path = os.path.join(TMP, f"lock-{lang}.png")
            lockscreen.render(path, lang=lang, size=(1366, 768, 1.0))
            im = Image.open(path)
            ground = tuple(int(theme.PALETTES["dark"]["ground"][i:i + 2], 16) for i in (0, 2, 4))  # (the default look)
            check(f"lock-picture {lang}", im.size == (1366, 768) and im.getpixel((5, 5)) == ground
                  and im.getpixel((683, 384)) == ground, str(im.size))
    check("lock-words-every-language", all(len(w) == 4 and "{t}" in w[2] for w in lockscreen.WORDS.values()))
    check("lock-words-fallback-english", lockscreen.words("xx")[1] == lockscreen.WORDS["en"])
    check("lock-spoken", lockscreen.spoken("es")[0].startswith("La pantalla está bloqueada"))


# --- osyr-idle: what swayidle is given, and every lock the same ----------------------------------------

def osyr_idle_cases():
    args = os.path.join(TMP, "idle-args")
    traces = os.path.join(TMP, "idle-traces")
    run_dir = os.path.join(TMP, "run")
    marker = os.path.join(run_dir, "osyr", "locked")
    sysfs = os.path.join(TMP, "sys")
    # swaylock stand-in: SWAYLOCK=ok (locks, then unlocked: exit 0), hold (stays locked 3 s), fail (exit 1 at once),
    # fail-image (fails only with a picture), killed (locks, then dies: exit 143), hang-image (with a picture it never
    # locks nor ends: osyr-idle has to end it). While locked it is visible to the pgrep stand-in (TMP/swaylock-up).
    stand_ins = (("swayidle", f'echo "$@" > {args}'),
                 ("swaylock", f'''echo "$@" >> {TMP}/swaylock-args
case "$SWAYLOCK" in
  fail) exit 1 ;;
  fail-image) case "$*" in *" -i "*) exit 1 ;; esac ;;
  hang-image) case "$*" in *" -i "*) echo $$ > {TMP}/hung-pid; exec sleep 30 ;; esac ;;
esac
echo >&3
touch {TMP}/swaylock-up
case "$SWAYLOCK" in hold) sleep 3 ;; killed) rm -f {TMP}/swaylock-up; exit 143 ;; esac
rm -f {TMP}/swaylock-up
exit 0'''),
                 ("pgrep", f'[ -e {TMP}/swaylock-up ] && {{ echo 1; exit 0; }}; exit 1'),
                 # (never the real pkill: sleep-lock's would end the vaults other suites are running on this machine)
                 ("pkill", f'echo "$*" >> {TMP}/pkill-args'),
                 ("swaymsg", f'echo "$@" >> {TMP}/swaymsg-args'),
                 ("systemd-detect-virt", "exit 1"),
                 ("osyr", f'echo "$*" >> {TMP}/osyr-args; echo "${{BUSY-NONE}}"'),
                 ("lockimage", '[ -n "$LOCKSLOW" ] && sleep "$LOCKSLOW"; echo picture > "$1"'),
                 ("trace", f'echo "$*" >> {traces}'),
                 ("suspend-sudo", f'echo "$*" >> {TMP}/suspended'))
    for name, body in stand_ins:
        with open(os.path.join(BIN, name), "w") as f:
            f.write(f"#!/bin/sh\n{body}\n")
        os.chmod(os.path.join(BIN, name), 0o755)
    conf = os.path.join(HOME, "idle-conf")
    os.makedirs(os.path.join(conf, "osyr"), exist_ok=True)
    os.makedirs(run_dir, exist_ok=True)

    def power(ac, battery=True):
        import shutil
        shutil.rmtree(sysfs, ignore_errors=True)
        for name, kind, online in (("AC", "Mains", "1" if ac else "0"), ("BAT0", "Battery", None)):
            if kind == "Battery" and not battery:
                continue
            d = os.path.join(sysfs, "class", "power_supply", name)
            os.makedirs(d)
            open(os.path.join(d, "type"), "w").write(kind + "\n")
            if online:
                open(os.path.join(d, "online"), "w").write(online + "\n")

    def idle_env(**env):
        return dict(os.environ, XDG_CONFIG_HOME=conf, XDG_RUNTIME_DIR=run_dir, OSYR_TRACE=os.path.join(BIN, "trace"),
                    OSYR_LOCKIMAGE=os.path.join(BIN, "lockimage"), OSYR_TEST_SUDO=os.path.join(BIN, "suspend-sudo"),
                    OSYR_SYSFS=sysfs, OSYR_NO_IDLE=os.path.join(TMP, "no-idle"), **env)

    def run(text, *words, **env):
        with open(os.path.join(conf, "osyr", "idle.conf"), "w") as f:
            f.write(text)
        for p in (args, f"{TMP}/swaylock-args", traces, f"{TMP}/suspended", f"{TMP}/swaymsg-args"):
            if os.path.exists(p):
                os.unlink(p)
        subprocess.run(["/bin/sh", IDLE, *words], env=idle_env(**env), capture_output=True, timeout=60)
        try:
            return open(args).read().split()
        except OSError:
            return []

    def read(p):
        try:
            return open(p).read()
        except OSError:
            return ""

    a = " ".join(run("LOCK_MINUTES=20\n"))
    check("idle-default", "timeout 1200 osyr-idle lock" in a and "timeout 1500 osyr-idle screen-off" in a
          and "timeout 1800 osyr-idle suspend battery" in a and "timeout 1800 osyr-idle suspend plugged" in a
          and "before-sleep" not in a and "lock osyr-idle lock-fast" in a, a)
    a = " ".join(run("LOCK_MINUTES=20\nSCREEN_OFF_MINUTES=30\nSUSPEND_BATTERY_MINUTES=15\nSUSPEND_PLUGGED_MINUTES=0\n"))
    check("idle-screen-off-and-suspend", "timeout 1800 osyr-idle screen-off" in a
          and "timeout 900 osyr-idle suspend battery" in a and "suspend plugged" not in a, a)
    a = " ".join(run("LOCK_MINUTES=20\nSCREEN_OFF_MINUTES=10\n"))
    check("idle-screen-off-before-lock-locks", "timeout 600 osyr-idle lock-off" in a
          and "osyr-idle screen-off" not in a, a)
    a = " ".join(run("LOCK_MINUTES=0\nSUSPEND_BATTERY_MINUTES=0\nSUSPEND_PLUGGED_MINUTES=0\n"))
    check("idle-lock-off-no-screen-off", "timeout" not in a and "lock osyr-idle lock-fast" in a, a)
    a = " ".join(run("LOCK_MINUTES=0\nSCREEN_OFF_MINUTES=7\nSUSPEND_BATTERY_MINUTES=0\nSUSPEND_PLUGGED_MINUTES=0\n"))
    check("idle-screen-off-without-lock", a.count("timeout") == 1 and "timeout 420 osyr-idle screen-off" in a, a)

    # the lock: a picture, swaylock watched (not -f), the marker until it is unlocked
    run("", "lock-now", SWAYLOCK="ok")
    got, tr = read(f"{TMP}/swaylock-args"), read(traces)
    check("lock-now-picture", got.startswith("-C /etc/swaylock/config --key-hl-color 5b8def --ring-ver-color 5b8def "
                                             "--ring-clear-color 5b8def -i ") and " -s center --ready-fd 3" in got
          and "-f" not in got.split() and "by=key image=yes" in tr, got + tr)
    time.sleep(0.5)
    check("lock-marker-gone-after-unlock", not os.path.exists(marker))
    run("", "lock-now", SWAYLOCK="hold")
    check("lock-marker-while-locked", os.path.exists(marker))
    time.sleep(4)
    check("lock-marker-gone-after-hold", not os.path.exists(marker))
    run("", "lock-now", SWAYLOCK="killed")
    time.sleep(0.5)
    check("lock-marker-kept-when-killed", os.path.exists(marker))
    os.unlink(marker)
    run("", "lock-now", SWAYLOCK="fail-image")
    got, tr = read(f"{TMP}/swaylock-args").splitlines(), read(traces)
    check("lock-retry-without-picture", len(got) == 2 and " -i " in got[0] and " -i " not in got[1]
          and "retry=plain" in tr and "OK  by=key image=no" in tr.replace("ok OK", "OK"), str(got) + tr)
    run("", "lock-now", SWAYLOCK="fail")
    tr = read(traces)
    check("lock-failure-traced", "fail EXIT_1" in tr and os.path.exists(marker), tr)
    os.unlink(marker)
    # the locks that cannot wait: the picture drawn last minute, never a new one
    ready = os.path.join(run_dir, "osyr", "lock-ready.png")
    open(ready, "w").write("ready")
    run("", "sleep-lock", SWAYLOCK="ok")
    got, tr = read(f"{TMP}/swaylock-args"), read(traces)
    check("sleep-lock-ready-picture", f"-i {ready} " in got and "by=sleep image=yes" in tr, got + tr)
    check("sleep-lock-locks-the-vault", read(f"{TMP}/pkill-args").strip() == f"-TERM -x -u {os.getuid()} osyr-vault",
          read(f"{TMP}/pkill-args"))
    run("", "lock-fast", SWAYLOCK="ok")
    check("logind-lock-ready-picture", f"-i {ready} " in read(f"{TMP}/swaylock-args") and "by=logind" in read(traces))
    os.unlink(ready)
    run("", "sleep-lock", SWAYLOCK="ok")
    got, tr = read(f"{TMP}/swaylock-args"), read(traces)
    check("sleep-lock-no-picture-no-wait", " -i " not in got and "by=sleep image=no" in tr, got + tr)
    # one lock at a time (10 Dec 2026: one Super+Ctrl+L gave 7 locks in a second, 6 of them failing): calls made while
    # one is drawing its picture do nothing (ALREADY_LOCKING), calls while the screen is locked do nothing
    # (ALREADY_LOCKED); the locks that cannot wait (logind's, before sleeping) wait for the one being drawn and are done
    # when it is on screen; once unlocked, a new one locks
    run("", "lock-now", SWAYLOCK="ok")      # (clears the files)
    time.sleep(0.5)
    os.unlink(f"{TMP}/swaylock-args"); os.unlink(traces)
    first = subprocess.Popen(["/bin/sh", IDLE, "lock-now"], env=idle_env(SWAYLOCK="hold", LOCKSLOW="1.5"),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.3)
    t0 = time.monotonic()
    others = [subprocess.Popen(["/bin/sh", IDLE, w], env=idle_env(SWAYLOCK="hold"), stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL) for w in ("lock-now", "lock-now", "lock")]
    for p in [first] + others:
        p.wait(timeout=30)
    got, tr = read(f"{TMP}/swaylock-args").splitlines(), read(traces)
    check("lock-once-while-locking", len(got) == 1 and tr.count("ALREADY_LOCKING") == 3
          and tr.count("idle lock ok OK") == 1 and "fail" not in tr and time.monotonic() - t0 < 2.5, str(got) + tr)
    time.sleep(4)
    os.unlink(f"{TMP}/swaylock-args"); os.unlink(traces)
    first = subprocess.Popen(["/bin/sh", IDLE, "lock-now"], env=idle_env(SWAYLOCK="hold", LOCKSLOW="1.5"),
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.3)
    t0 = time.monotonic()
    subprocess.run(["/bin/sh", IDLE, "lock-fast"], env=idle_env(SWAYLOCK="hold"), capture_output=True, timeout=30)
    waited = time.monotonic() - t0
    first.wait(timeout=30)
    got, tr = read(f"{TMP}/swaylock-args").splitlines(), read(traces)
    check("fast-lock-waits-for-the-one-drawn", len(got) == 1 and "ALREADY_LOCKED  by=logind" in tr
          and "ALREADY_LOCKING" not in tr and 1.0 < waited < 4, f"{waited:.1f} {got} {tr}")
    os.unlink(traces)
    run("", "lock-now", SWAYLOCK="hold")
    check("lock-once-while-locked", len(read(f"{TMP}/swaylock-args").splitlines()) == 0
          and "ALREADY_LOCKED  by=key" in read(traces) and "ALREADY_LOCKING" not in read(traces), read(traces))
    time.sleep(4)
    run("", "lock-now", SWAYLOCK="ok")
    check("lock-again-after-unlock", len(read(f"{TMP}/swaylock-args").splitlines()) == 1
          and "idle lock ok OK" in read(traces), read(traces))
    time.sleep(0.5)
    # a swaylock that hangs without locking does not keep the lock file: ended (its own pid) after the wait, then
    # a plain one locks (fast: 3 s per try)
    ready_pic = os.path.join(run_dir, "osyr", "lock-ready.png")
    open(ready_pic, "w").write("ready")
    t0 = time.monotonic()
    run("", "lock-fast", SWAYLOCK="hang-image")
    took = time.monotonic() - t0
    got, tr = read(f"{TMP}/swaylock-args").splitlines(), read(traces)
    hung = read(f"{TMP}/hung-pid").strip()
    time.sleep(0.3)
    check("hung-swaylock-ended-then-plain", len(got) == 2 and " -i " in got[0] and " -i " not in got[1]
          and "EXIT_timeout  by=logind image=yes retry=plain" in tr and "idle lock ok OK  by=logind image=no" in tr
          and 2.5 < took < 6 and hung and not os.path.exists(f"/proc/{hung}"), f"{took:.1f} {got} {tr}")
    os.unlink(ready_pic)
    time.sleep(0.5)
    # each desktop its own files (a person with two sways): ready-PID and lock-PID.flock from SWAYSOCK
    run("", "lock-now", SWAYLOCK="ok", SWAYSOCK=os.path.join(run_dir, "sway-ipc.1000.777.sock"))
    check("per-desktop-files", os.path.exists(os.path.join(run_dir, "osyr", "ready-777"))
          and os.path.exists(os.path.join(run_dir, "osyr", "lock-777.flock")) and "idle lock ok OK" in read(traces),
          read(traces))
    time.sleep(0.5)
    # a lock file that cannot be made does not stop the lock (fails closed)
    flock_file = os.path.join(run_dir, "osyr", "lock.flock")
    os.unlink(flock_file); os.mkdir(flock_file)
    run("", "lock-now", SWAYLOCK="ok")
    check("lock-without-lock-file", "idle lock ok OK" in read(traces), read(traces))
    os.rmdir(flock_file)
    time.sleep(0.5)
    # a screen-off time below the lock time: it locks, then the screen turns off
    run("", "lock-off", SWAYLOCK="ok")
    check("lock-off-locks-then-dark", "by=idle image=yes" in read(traces) and "output * power off" in read(f"{TMP}/swaymsg-args"))

    # automatic sleep: only on its power source, not paused, not busy
    power(ac=False)
    run("", "suspend", "battery")
    check("suspend-battery-sleeps", read(f"{TMP}/suspended").strip() == "-n /usr/bin/systemctl suspend"
          and "idle suspend ok OK  on=battery" in read(traces), read(traces))
    run("", "suspend", "plugged")
    check("suspend-other-power", not read(f"{TMP}/suspended") and "OTHER_POWER" in read(traces), read(traces))
    power(ac=True)
    run("", "suspend", "plugged")
    check("suspend-plugged-sleeps", read(f"{TMP}/suspended") and "on=plugged" in read(traces), read(traces))
    power(ac=False, battery=False)
    run("", "suspend", "battery")
    check("suspend-desktop-is-plugged", not read(f"{TMP}/suspended") and "on=plugged set=battery" in read(traces))
    power(ac=False)
    for busy in ("IN_CALL", "RECORDING_SCREEN", "RECORDING_VOICE", "UPDATING", "INHIBITED"):
        run("", "suspend", "battery", BUSY=busy)
        check(f"suspend-not-while-{busy}", not read(f"{TMP}/suspended") and f"ok {busy}" in read(traces), read(traces))
    run("", "suspend", "battery", BUSY="")
    check("suspend-unknown-busy-stays-awake", not read(f"{TMP}/suspended") and "BUSY_UNKNOWN" in read(traces))
    open(os.path.join(TMP, "no-idle"), "w").close()
    run("", "suspend", "battery")
    check("suspend-paused", not read(f"{TMP}/suspended") and "PAUSED" in read(traces), read(traces))
    os.unlink(os.path.join(TMP, "no-idle"))

    sway = open(os.path.join(OVERLAY, "etc", "sway", "config")).read()
    check("key-uses-osyr-idle", "bindsym $mod+Ctrl+l exec osyr-idle lock-now" in sway
          and "exec swaylock" not in sway)
    lock = open(os.path.join(OVERLAY, "etc", "swaylock", "config")).read()
    check("indicator-always", "\nindicator-idle-visible\n" in lock)


# --- may it sleep now; is the screen locked (fails closed) ----------------------------------------------

def busy_cases():
    names = ("_in_call", "_recording_screen", "_recording_voice", "_updating", "_inhibited")
    saved = {n: getattr(idle, n) for n in names}
    try:
        for n in names:
            setattr(idle, n, lambda: False)
        check("busy-none", idle.busy() is None)
        for n, code in zip(names, ("IN_CALL", "RECORDING_SCREEN", "RECORDING_VOICE", "UPDATING", "INHIBITED")):
            setattr(idle, n, lambda: True)
            check(f"busy-{code}", idle.busy() == code)
            setattr(idle, n, lambda: False)

        def broken():
            raise OSError("cannot tell")
        idle._updating = broken
        check("busy-unknown-is-busy", idle.busy() == "UPDATING")
    finally:
        for n, f in saved.items():
            setattr(idle, n, f)
    inh = os.path.join(BIN, "systemd-inhibit")
    for listing, want in (("osyr 1000 osyr 42 osyr-screenrec sleep:idle Recording block\n", True),
                          ("swayidle 1000 osyr 7 swayidle sleep Lock delay\n", False), ("", False)):
        open(inh, "w").write(f"#!/bin/sh\nprintf '%s' '{listing}'\n")
        os.chmod(inh, 0o755)
        check(f"inhibited {listing.split(' ')[0] or 'none'}", idle._inhibited() == want)
    os.unlink(inh)
    r = osyr("ui", "idle-busy")
    check("idle-busy-command", r["ok"] and "busy" in r["data"], str(r))

    # is_locked: the marker, a swaylock, and anything that cannot be told
    m = lockscreen.marker()
    os.makedirs(os.path.dirname(m), exist_ok=True)
    pg = os.path.join(BIN, "pgrep")
    for body, want in (("exit 1", False), ("exit 0", True), ("exit 3", True), ("sleep 30", True)):
        open(pg, "w").write(f"#!/bin/sh\n{body}\n")
        check(f"is-locked pgrep {body}", lockscreen.is_locked() == want)
    open(pg, "w").write("#!/bin/sh\nexit 1\n")
    open(m, "w").close()
    check("is-locked-marker", lockscreen.is_locked())
    os.unlink(m)
    os.unlink(pg)
    saved_path = os.environ["PATH"]
    os.environ["PATH"] = BIN    # no pgrep at all
    try:
        check("is-locked-no-pgrep", lockscreen.is_locked())
    finally:
        os.environ["PATH"] = saved_path
    # the screen reader while locked: says it is locked, reads nothing else
    from osyr import voice
    open(m, "w").close()
    spoken, saved_speak = [], voice.speak
    voice.speak = lambda words, lang=None, *a, **k: spoken.append(words) or 0
    try:
        r = osyr("a11y", "read")
        check("a11y-read-while-locked", r["ok"] and r["data"].get("source") == "lock"
              and spoken == [lockscreen.spoken()[0]], str(r) + str(spoken))
    finally:
        voice.speak = saved_speak
        os.unlink(m)
    # the picture's words, in the person's language
    t, line, stamp = lockscreen.lines(0, "es")
    check("lock-words-es", t == lockscreen.WORDS["es"][0] and "contraseña" in line.lower() and "Intro" in line, line)
    t, line, stamp = lockscreen.lines(0, "en")
    check("lock-words-en", line == "Type your password and press Enter." and stamp.startswith("Locked at "), line + stamp)


# --- the chat: what it asks, and what the model is told -------------------------------------------------

def chat_cases():
    loader = importlib.machinery.SourceFileLoader("osyr_chat_settings", os.path.join(OVERLAY, "usr", "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_settings", loader))
    with contextlib.redirect_stdout(io.StringIO()):
        loader.exec_module(chat)
    for words in (["ui", "screen-off"], ["ui", "suspend"], ["ui", "suspend", "--battery"], ["ui", "lid"],
                  ["ui", "lid", "--plugged"], ["ui", "keyboard"], ["ui", "clock"], ["sys", "time"],
                  ["sys", "time", "zones", "spain"], ["sys", "time", "zone"], ["ui", "lock"]):
        check(f"read-only {' '.join(words)}", chat.is_read_only(words))
    for words in (["ui", "screen-off", "5"], ["ui", "suspend", "30"], ["ui", "lid", "lock"], ["ui", "keyboard", "us"],
                  ["ui", "clock", "12"], ["sys", "time", "zone", "Europe/Lisbon"], ["ui", "lock", "30"],
                  ["ui", "lid", "nothing", "--plugged"]):
        check(f"asks {' '.join(words)}", not chat.is_read_only(words))
    for words, want in ((["ui", "lock", "off"], True), (["ui", "lock", "never"], True), (["ui", "lock", "0"], True),
                        (["ui", "lock", "30"], False), (["ui", "lock"], False), (["ui", "brightness", "0"], False)):
        check(f"lock-off {' '.join(words)}", chat.lock_off(words) == want)
    desc = chat.TOOLS[0]["function"]["description"]
    for piece in ("ui lock|screen-off|suspend", "ui lid suspend|lock|nothing", "ui keyboard", "ui clock 24|12",
                  "sys time zone <Area/City>"):
        check(f"described {piece}", piece in desc)
    # every command the description names exists
    for cmd in (["ui", "screen-off", "10"], ["ui", "suspend", "15", "--battery"], ["ui", "lid", "nothing", "--plugged"],
                ["ui", "keyboard", "us"], ["ui", "clock", "12"], ["sys", "time"], ["sys", "time", "zones", "spain"],
                ["sys", "time", "zone", "Europe/Madrid"]):
        check(f"valid {' '.join(cmd)}", cli.validate(cmd) is None, str(cli.validate(cmd)))


def main():
    helper_cases()
    sudoers_cases()
    who_cases()
    bt_reset_cases()
    idle_cases()
    time_cases()
    ui_cases()
    osyr_idle_cases()
    busy_cases()
    chat_cases()
    print(f"settings cases: {COUNT[0] - len(FAILED)}/{COUNT[0]} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
