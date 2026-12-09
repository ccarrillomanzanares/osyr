#!/usr/bin/env python3
"""OSYR — cases for the settings of 9 Dec 2026: the lock screen that says what to do, and the settings the
assistant can change (osyr ui lock|screen-off|suspend|lid|keyboard|clock, osyr sys time), with the root helper
/usr/lib/osyr/osyr-settings-root, its sudoers rule, osyr-idle's arguments and the chat's questions.

Usage: tests/settings_cases.py     prints the cases that fail; exit code 1 if any. No root, no sway.
What needs a real session (swaylock, logind, the real sudo) is in tests/vm-checks.sh, section [settings].
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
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
[ "$1" = -n ] && shift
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
from osyr import cli, clock, idle, lockscreen, ui  # noqa: E402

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


def helper(*words):
    p = subprocess.run([sys.executable, HELPER, *words], capture_output=True, text=True,
                       env=dict(os.environ, OSYR_SETTINGS_ETC=ETC))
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
    rc, r = helper("lid", "lock", "ignore")
    conf = open(os.path.join(ETC, "systemd", "logind.conf.d", "50-osyr-lid.conf")).read()
    check("helper-lid", rc == 0 and "HandleLidSwitch=lock\n" in conf and "HandleLidSwitchExternalPower=ignore\n" in conf
          and "HandleLidSwitchDocked=ignore" in conf and conf.count("[Login]") == 1, conf)
    for bad in (("lid", "ignore", "suspend"), ("lid", "poweroff", "suspend"), ("lid", "suspend", "poweroff"),
                ("lid", "suspend"), ("timezone",), ("reboot",), ("lid", "suspend", "lock", "x")):
        rc, r = helper(*bad)
        check(f"helper-refused {' '.join(bad)}", rc == 1 and not r["ok"], str(r))
    head = open(HELPER).readline().strip()
    check("helper-isolated-python", head == "#!/usr/bin/python3 -I", head)
    src = open(HELPER).read()
    check("helper-only-procname", [l.strip() for l in src.splitlines() if "from osyr" in l] == ["from osyr import procname  # noqa: E402  (its own name in ps and pgrep, not python3)"])
    rule = [l for l in open(os.path.join(OVERLAY, "etc", "sudoers.d", "zz-osyr-settings")) if not l.startswith("#")]
    check("sudoers-exact", [l.strip() for l in rule if l.strip()] == [
        "osyr ALL=(root) NOPASSWD: /usr/lib/osyr/osyr-settings-root timezone *, "
        "/usr/lib/osyr/osyr-settings-root lid *"], str(rule))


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
    r = osyr("ui", "lock", "off")
    check("lock-off-asks", r["code"] == "CONFIRM_REQUIRED" and r["confirm"] and "LOCK_MINUTES=30" in idle_conf(), str(r))
    r = osyr("ui", "lock", "off", "--confirm", "wrong")
    check("lock-off-wrong-token", r["code"] == "CONFIRM_REQUIRED" and "LOCK_MINUTES=30" in idle_conf(), str(r))
    r = osyr("ui", "lock", "off", "--confirm", idle.LOCK_OFF_TOKEN)
    check("lock-off-confirmed", r["ok"] and "LOCK_MINUTES=0" in idle_conf(), str(r))
    osyr("ui", "lock", "20")
    r = osyr("ui", "screen-off", "10")
    check("screen-off-set", r["ok"] and "SCREEN_OFF_MINUTES=10" in idle_conf() and "LOCK_MINUTES=20" in idle_conf(),
          idle_conf())
    r = osyr("ui", "screen-off", "999")
    check("screen-off-bound", r["code"] == "USAGE", str(r))
    r = osyr("ui", "suspend", "15", "--battery")
    check("suspend-battery", r["ok"] and r["data"]["battery_minutes"] == 15 and r["data"]["plugged_minutes"] == 0, str(r))
    r = osyr("ui", "suspend", "60")
    check("suspend-both", r["data"]["battery_minutes"] == 60 and r["data"]["plugged_minutes"] == 60, str(r))
    r = osyr("ui", "suspend", "off", "--plugged")
    check("suspend-plugged-off", r["data"]["battery_minutes"] == 60 and r["data"]["plugged_minutes"] == 0, str(r))
    r = osyr("ui", "suspend", "2")
    check("suspend-bound", r["code"] == "USAGE", str(r))
    r = osyr("ui", "suspend", "10", "--battery", "--plugged")
    check("suspend-one-or-the-other", r["code"] == "USAGE", str(r))
    # the file is data: a line that is not a number is ignored, the other values are kept
    with open(idle.conf_path(), "a") as f:
        f.write("LOCK_MINUTES=$(touch /tmp/x)\nSCREEN_OFF_MINUTES=abc\n")
    check("conf-junk-ignored", idle.settings()["lock_minutes"] == 20 and idle.settings()["screen_off_minutes"] == 10,
          str(idle.settings()))
    # the lid
    r = osyr("ui", "lid")
    check("lid-show-default", r["data"] == {"battery": "suspend", "plugged": "suspend"}, str(r))
    r = osyr("ui", "lid", "nothing")
    check("lid-nothing-on-battery-refused", r["code"] == "LID_NOTHING_ON_BATTERY", str(r))
    r = osyr("ui", "lid", "nothing", "--plugged")
    check("lid-plugged-nothing", r["ok"] and r["data"] == {"battery": "suspend", "plugged": "nothing", "applied": False},
          str(r))
    check("lid-shown-again", osyr("ui", "lid")["data"] == {"battery": "suspend", "plugged": "nothing"})
    r = osyr("ui", "lid", "lock")
    check("lid-battery-keeps-plugged-nothing", r["data"]["battery"] == "lock" and r["data"]["plugged"] == "nothing", str(r))
    log = open(os.path.join(TMP, "sudo.log")).read()
    check("lid-through-sudo-n", "-n /usr/lib/osyr/osyr-settings-root lid lock ignore" in log, log)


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
            check(f"lock-picture {lang}", im.size == (1366, 768) and im.getpixel((5, 5)) == (0, 0, 0)
                  and im.getpixel((683, 384)) == (0, 0, 0), str(im.size))
    check("lock-words-every-language", all(len(w) == 4 and "{t}" in w[2] for w in lockscreen.WORDS.values()))
    check("lock-words-fallback-english", lockscreen.words("xx")[1] == lockscreen.WORDS["en"])
    check("lock-spoken", lockscreen.spoken("es")[0].startswith("La pantalla está bloqueada"))


# --- osyr-idle: what swayidle is given, and every lock the same ----------------------------------------

def osyr_idle_cases():
    args = os.path.join(TMP, "idle-args")
    for name, body in (("swayidle", f'echo "$@" > {args}'),
                       ("swaylock", f'echo "$@" > {TMP}/swaylock-args'),
                       ("pgrep", "exit 1")):
        with open(os.path.join(BIN, name), "w") as f:
            f.write(f"#!/bin/sh\n{body}\n")
        os.chmod(os.path.join(BIN, name), 0o755)
    conf = os.path.join(HOME, "idle-conf")
    os.makedirs(os.path.join(conf, "osyr"), exist_ok=True)

    def run(text, *words):
        with open(os.path.join(conf, "osyr", "idle.conf"), "w") as f:
            f.write(text)
        for p in (args, f"{TMP}/swaylock-args"):
            if os.path.exists(p):
                os.unlink(p)
        subprocess.run(["/bin/sh", IDLE, *words], env=dict(os.environ, XDG_CONFIG_HOME=conf), capture_output=True,
                       timeout=30)
        try:
            return open(args).read().split()
        except OSError:
            return []
    a = " ".join(run("LOCK_MINUTES=20\n"))
    check("idle-default", "timeout 1200 osyr-idle lock" in a and "timeout 1500 osyr-idle screen-off" in a
          and "suspend" not in a.replace("before-sleep", "") and "lock osyr-idle lock-now" in a, a)
    a = " ".join(run("LOCK_MINUTES=20\nSCREEN_OFF_MINUTES=10\nSUSPEND_BATTERY_MINUTES=15\nSUSPEND_PLUGGED_MINUTES=0\n"))
    check("idle-screen-off-and-suspend", "timeout 600 osyr-idle screen-off" in a
          and "timeout 900 osyr-idle suspend battery" in a and "suspend plugged" not in a, a)
    a = " ".join(run("LOCK_MINUTES=0\n"))
    check("idle-lock-off-no-screen-off", "timeout" not in a and "before-sleep osyr-idle sleep-lock" in a, a)
    a = " ".join(run("LOCK_MINUTES=0\nSCREEN_OFF_MINUTES=7\n"))
    check("idle-screen-off-without-lock", a.count("timeout") == 1 and "timeout 420 osyr-idle screen-off" in a, a)
    # the lock: a picture (when it can be drawn) and the same swaylock for the key and the idle time
    run("", "lock-now")
    got = open(f"{TMP}/swaylock-args").read() if os.path.exists(f"{TMP}/swaylock-args") else ""
    check("lock-now-swaylock", got.startswith("-f -C /etc/swaylock/config"), got)
    sway = open(os.path.join(OVERLAY, "etc", "sway", "config")).read()
    check("key-uses-osyr-idle", "bindsym $mod+Ctrl+l exec osyr-idle lock-now" in sway
          and "exec swaylock" not in sway)
    lock = open(os.path.join(OVERLAY, "etc", "swaylock", "config")).read()
    check("indicator-always", "\nindicator-idle-visible\n" in lock)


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
    idle_cases()
    time_cases()
    ui_cases()
    osyr_idle_cases()
    chat_cases()
    print(f"settings cases: {COUNT[0] - len(FAILED)}/{COUNT[0]} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
