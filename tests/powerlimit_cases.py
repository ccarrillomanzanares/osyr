#!/usr/bin/env python3
"""OSYR — the processor's power limit (osyr sys power limit, osyr/powerlimit.py, v0.73.0) on a fake sysfs.

Usage: tests/powerlimit_cases.py     prints the cases that fail; exit code 1 if any. No root, no real /sys.
Everything runs against a folder that stands for /sys (OSYR_SYSFS), a fake /run (OSYR_POWER_RUN) and a fake
/etc/osyr/power-limit.conf: nothing real is written. What needs the real kernel and systemd (the unit at boot, a
resume, the udev rule) is in tests/vm-checks.sh.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
HELPER = os.path.join(LIB, "osyr-settings-root")
CHAT = os.path.join(OVERLAY, "usr", "bin", "osyr-chat")
bad = []
count = [0]


def check(name, ok, detail=""):
    count[0] += 1
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {str(detail)[:500]}")


class Laptop:
    def __init__(self, domains=None, ac=True, battery=True):
        self.d = tempfile.mkdtemp(prefix="osyr-powerlimit-")
        self.sys, self.run, self.conf = (os.path.join(self.d, x) for x in ("sys", "run", "power-limit.conf"))
        os.makedirs(self.run)
        # the 2019 laptop: the msr interface 19 W and the mmio one 15 W (the lower rules); sysfs's maximum 15 W in both
        self.domains = domains if domains is not None else {
            "intel-rapl:0": dict(name="package-0", limit=19_000_000, max=15_000_000),
            "intel-rapl-mmio:0": dict(name="package-0", limit=15_000_000, max=15_000_000)}
        for dom, v in self.domains.items():
            self.make(dom, v)
        # a sub-domain (core) and the short-term constraint, which must never be touched
        self.make("intel-rapl:0:0", dict(name="core", limit=7_000_000, max=0))
        for dom in self.domains:
            self.put(dom, "constraint_1_name", "short_term")
            self.put(dom, "constraint_1_power_limit_uw", "25000000")
        if battery:
            self.put_raw("class/power_supply/AC/type", "Mains")
            self.put_raw("class/power_supply/AC/online", "1" if ac else "0")
            self.put_raw("class/power_supply/BAT0/type", "Battery")
            self.put_raw("class/power_supply/BAT0/capacity", "80")
            self.put_raw("class/power_supply/BAT0/status", "Charging" if ac else "Discharging")
        self.put_raw("class/hwmon/hwmon0/name", "coretemp")
        self.put_raw("class/hwmon/hwmon0/temp1_input", "61000")
        self.put_raw("class/hwmon/hwmon0/temp1_label", "Package id 0")
        self.put_raw("devices/system/cpu/cpu0/thermal_throttle/package_throttle_count", "3")
        self.put_raw("devices/system/cpu/cpu0/topology/physical_package_id", "0")
        self.put_raw("devices/system/cpu/cpu0/topology/core_id", "0")
        self.env = dict(os.environ, OSYR_SYSFS=self.sys, OSYR_POWER_RUN=self.run, OSYR_POWER_LIMIT_CONF=self.conf,
                        PYTHONPATH=LIB, HOME=self.d, XDG_STATE_HOME=os.path.join(self.d, "state"), LANG="en_US.UTF-8")
        self.env.pop("OSYR_CHAT_SESSION", None)

    def put_raw(self, rel, text):
        p = os.path.join(self.sys, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text + "\n")

    def put(self, dom, name, text):
        self.put_raw(f"class/powercap/{dom}/{name}", text)

    def make(self, dom, v):
        self.put(dom, "name", v["name"])
        self.put(dom, "constraint_0_name", "long_term")
        self.put(dom, "constraint_0_power_limit_uw", str(v["limit"]))
        if v["max"] is not None:
            self.put(dom, "constraint_0_max_power_uw", str(v["max"]))

    def get(self, dom, name="constraint_0_power_limit_uw"):
        with open(os.path.join(self.sys, "class/powercap", dom, name)) as f:
            return int(f.read())

    def osyr(self, *words, **env):
        p = subprocess.run([sys.executable, "-c", "import sys; from osyr.cli import main; sys.exit(main())", "--json", *words],
                           env=dict(self.env, **env), capture_output=True, text=True, timeout=60)
        try:
            return json.loads(p.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"ok": False, "code": "BAD_OUTPUT", "out": p.stdout + p.stderr}

    def apply(self, *more, **env):   # what the unit runs (a test run is "root" through OSYR_POWER_RUN)
        return self.osyr("sys", "power", "limit-apply", *more, **env)

    def setconf(self, text):
        with open(self.conf, "w") as f:
            f.write(text)


def cases_show_and_apply():
    lap = Laptop()
    r = lap.osyr("sys", "power", "limit")
    check("show-ok", r["ok"] and r["code"] == "OK" and r["data"]["supported"], r)
    rows = {x["id"]: x for x in r["data"]["domains"]}
    check("show-both-interfaces", set(rows) == {"intel-rapl:0", "intel-rapl-mmio:0"}
          and rows["intel-rapl:0"]["interface"] == "msr" and rows["intel-rapl-mmio:0"]["interface"] == "mmio", rows)
    check("show-values", rows["intel-rapl:0"]["current_w"] == 19 and rows["intel-rapl-mmio:0"]["firmware_w"] == 15, rows)
    check("show-temperature-and-throttle", r["data"]["package_temp_c"] == 61 and r["data"]["throttle_count"] == 3, r["data"])
    check("show-no-heat-lecture", "hot" not in (r["hint"] or "").lower() and "heat" not in (r["hint"] or "").lower(), r)
    check("show-says-who-changes", "osyr sys power limit <watts>" in (r["hint"] or ""), r["hint"])
    check("show-writes-nothing", not os.path.exists(os.path.join(lap.run, "power-limit-firmware.json")) and not os.path.exists(lap.conf))
    # sysfs says 15 W is the processor's maximum, the firmware 19 W: the ceiling is twice 19 = 38 W
    r = lap.osyr("sys", "power", "limit-apply", "--set", "39")
    check("above-ceiling-refused", r["code"] == "POWER_LIMIT_OUT_OF_RANGE" and r["data"]["max_w"] == 38, r)
    check("refused-nothing-written", not os.path.exists(lap.conf) and lap.get("intel-rapl:0") == 19_000_000)
    check("refusal-leaves-no-mark", not os.path.exists(os.path.join(lap.run, "power-limit-state.json")))
    # 25 W is accepted with no extra step
    r = lap.apply("--set", "25")
    check("set-25-no-extra-step", r["ok"] and r["data"]["state"] == "raised", r)
    check("both-interfaces-written", lap.get("intel-rapl:0") == 25_000_000 and lap.get("intel-rapl-mmio:0") == 25_000_000)
    check("short-term-and-subdomain-untouched", lap.get("intel-rapl:0", "constraint_1_power_limit_uw") == 25_000_000
          and lap.get("intel-rapl-mmio:0", "constraint_1_power_limit_uw") == 25_000_000 and lap.get("intel-rapl:0:0") == 7_000_000)
    conf = open(lap.conf).read()
    check("conf-has-limit", "LIMIT_WATTS=25" in conf and "MAX" not in conf, conf)
    check("conf-mode-0644", oct(os.stat(lap.conf).st_mode & 0o777) == "0o644", oct(os.stat(lap.conf).st_mode))
    r = lap.osyr("sys", "power", "limit")
    check("show-raised", r["data"]["chosen_w"] == 25 and r["data"]["raised_now"] and r["data"]["domains"][0]["firmware_w"] in (19, 15), r["data"])
    check("mark-has-values-before-raise", json.load(open(os.path.join(lap.run, "power-limit-state.json")))["before"]
          == {"intel-rapl:0": 19_000_000, "intel-rapl-mmio:0": 15_000_000})
    # on battery the firmware's values return; plugged in again, the choice comes back
    lap.put_raw("class/power_supply/AC/online", "0")
    lap.put_raw("class/power_supply/BAT0/status", "Discharging")
    r = lap.apply()
    check("battery-restores-firmware", r["ok"] and r["data"]["state"] == "firmware"
          and lap.get("intel-rapl:0") == 19_000_000 and lap.get("intel-rapl-mmio:0") == 15_000_000, r)
    lap.put_raw("class/power_supply/AC/online", "1")
    lap.put_raw("class/power_supply/BAT0/status", "Charging")
    r = lap.apply()
    check("mains-again-raises", r["data"]["state"] == "raised" and lap.get("intel-rapl-mmio:0") == 25_000_000, r)
    # firmware sets its own again after a resume: the unit puts the choice back
    lap.put("intel-rapl-mmio:0", "constraint_0_power_limit_uw", "15000000")
    check("resume-reapplies", lap.apply()["data"]["changed"] == 1 and lap.get("intel-rapl-mmio:0") == 25_000_000)
    check("idempotent", lap.apply()["data"]["changed"] == 0)
    # setting while on battery saves it without raising
    lap.put_raw("class/power_supply/AC/online", "0")
    lap.put_raw("class/power_supply/BAT0/status", "Discharging")
    r = lap.apply("--set", "22")
    check("set-on-battery-saved-not-applied", r["ok"] and "LIMIT_WATTS=22" in open(lap.conf).read()
          and lap.get("intel-rapl:0") == 19_000_000 and r["data"]["state"] == "firmware" and r["data"]["watts"] == 22, r)
    lap.put_raw("class/power_supply/AC/online", "1")
    lap.put_raw("class/power_supply/BAT0/status", "Charging")
    lap.apply()
    # default: the firmware's values without a restart
    r = lap.apply("--set", "default")
    check("default-restores", r["ok"] and lap.get("intel-rapl:0") == 19_000_000 and lap.get("intel-rapl-mmio:0") == 15_000_000
          and "LIMIT_WATTS" not in open(lap.conf).read(), r)
    # bounds
    for w, code in (("4", "POWER_LIMIT_OUT_OF_RANGE"), ("39", "POWER_LIMIT_OUT_OF_RANGE"), ("38", None), ("0", None), ("999", "POWER_LIMIT_OUT_OF_RANGE")):
        r = lap.apply("--set", w)
        check(f"bound-{w}", (r["code"] == code) if code else r["code"] in ("POWER_LIMIT_BAD_VALUE", "OK"), r)
    for z in ("0", "00", "0w", "000W"):
        before = open(lap.conf).read()
        r = lap.apply("--set", z)
        check(f"zero-is-bad-value-{z}", r["code"] == "POWER_LIMIT_BAD_VALUE" and open(lap.conf).read() == before, r)
    # a config edited by hand beyond the ceiling is not applied
    lap.apply("--set", "default")
    lap.setconf("LIMIT_WATTS=40\n")
    r = lap.apply()
    check("hand-edited-too-high-not-applied", r["code"] == "POWER_LIMIT_OUT_OF_RANGE" and lap.get("intel-rapl:0") == 19_000_000, r)
    lap2 = Laptop({"intel-rapl:0": dict(name="package-0", limit=15_000_000, max=40_000_000)})
    r = lap2.apply("--set", "66")
    check("hard-cap-65", r["code"] == "POWER_LIMIT_OUT_OF_RANGE" and r["data"]["max_w"] == 65, r)
    check("hard-cap-65-accepted", lap2.apply("--set", "65")["ok"] and lap2.get("intel-rapl:0") == 65_000_000)



def cases_embedded_controller_lowers():
    """M1: on unplugging the controller lowers the limit by itself; OSYR must not write its old value back."""
    lap = Laptop({"intel-rapl:0": dict(name="package-0", limit=19_000_000, max=15_000_000)})
    check("ec-raise", lap.apply("--set", "25")["data"]["state"] == "raised" and lap.get("intel-rapl:0") == 25_000_000)
    lap.put("intel-rapl:0", "constraint_0_power_limit_uw", "12000000")   # the controller, on unplugging
    lap.put_raw("class/power_supply/AC/online", "0")
    lap.put_raw("class/power_supply/BAT0/status", "Discharging")
    r = lap.apply()
    check("ec-lowered-not-overwritten", r["ok"] and lap.get("intel-rapl:0") == 12_000_000 and r["data"]["changed"] == 0, r)
    check("ec-mark-dropped", not os.path.exists(os.path.join(lap.run, "power-limit-state.json")))
    # unchanged by anyone: the value before the raise comes back as before
    lap.put_raw("class/power_supply/AC/online", "1")
    lap.put_raw("class/power_supply/BAT0/status", "Charging")
    lap.apply()
    check("ec-raised-again", lap.get("intel-rapl:0") == 25_000_000)
    lap.put_raw("class/power_supply/AC/online", "0")
    lap.put_raw("class/power_supply/BAT0/status", "Discharging")
    lap.apply()
    check("ec-untouched-restores", lap.get("intel-rapl:0") == 12_000_000, lap.get("intel-rapl:0"))
    lap = Laptop({"intel-rapl:0": dict(name="package-0", limit=19_000_000, max=15_000_000)})
    lap.apply("--set", "25")
    lap.put_raw("class/power_supply/AC/online", "0")
    lap.put_raw("class/power_supply/BAT0/status", "Discharging")
    lap.apply()
    check("ec-same-value-restores", lap.get("intel-rapl:0") == 19_000_000)


def cases_ceiling_rules():
    # sysfs reports 0 (or nothing): the ceiling comes from the firmware's own higher value, doubled
    lap = Laptop({"intel-rapl:0": dict(name="package-0", limit=19_000_000, max=0),
                  "intel-rapl-mmio:0": dict(name="package-0", limit=15_000_000, max=None)})
    r = lap.apply("--set", "39")
    check("no-max-ceiling-twice-firmware", r["code"] == "POWER_LIMIT_OUT_OF_RANGE" and r["data"]["max_w"] == 38, r)
    r = lap.apply("--set", "25")
    check("no-max-allows-25", r["ok"] and lap.get("intel-rapl-mmio:0") == 25_000_000, r)
    # the processor reports 28 W: 25 is fine
    lap = Laptop({"intel-rapl:0": dict(name="package-0", limit=15_000_000, max=28_000_000)})
    r = lap.apply("--set", "25")
    check("reported-max-allows", r["ok"] and lap.get("intel-rapl:0") == 25_000_000, r)
    check("reported-max-allowed", lap.osyr("sys", "power", "limit")["data"]["allowed"] == {"min_w": 5, "max_w": 56})
    check("reported-max-refuses-57", lap.apply("--set", "57")["code"] == "POWER_LIMIT_OUT_OF_RANGE")
    # one domain only (no mmio) works
    check("single-interface", lap.apply("--set", "default")["ok"] and lap.get("intel-rapl:0") == 15_000_000)
    # a second package socket is handled too
    lap = Laptop({"intel-rapl:0": dict(name="package-0", limit=15_000_000, max=25_000_000),
                  "intel-rapl:1": dict(name="package-1", limit=15_000_000, max=25_000_000)})
    lap.apply("--set", "20")
    check("two-packages", lap.get("intel-rapl:0") == 20_000_000 and lap.get("intel-rapl:1") == 20_000_000)
    # a domain that is not a package (psys), or whose first constraint is not long-term, is never written
    lap = Laptop({"intel-rapl:0": dict(name="psys", limit=30_000_000, max=60_000_000)})
    check("non-package-unsupported", lap.osyr("sys", "power", "limit")["code"] == "POWER_LIMIT_UNSUPPORTED")
    lap = Laptop({"intel-rapl:0": dict(name="package-0", limit=15_000_000, max=25_000_000)})
    lap.put("intel-rapl:0", "constraint_0_name", "short_term")
    check("not-long-term-unsupported", lap.osyr("sys", "power", "limit")["code"] == "POWER_LIMIT_UNSUPPORTED")


def cases_unsupported():
    lap = Laptop({})
    for words in (("sys", "power", "limit"), ("sys", "power", "limit-apply"), ("sys", "power", "limit-apply", "--set", "25")):
        r = lap.osyr(*words)
        check(f"unsupported-{words[-1]}", r["ok"] is True and r["code"] == "POWER_LIMIT_UNSUPPORTED", r)
    check("unsupported-writes-nothing", not os.path.exists(lap.conf))
    p = subprocess.run([sys.executable, "-c", "import sys; from osyr.cli import main; sys.exit(main())", "sys", "power", "limit-apply"],
                       env=lap.env, capture_output=True, text=True, timeout=60)
    check("unsupported-exit-0", p.returncode == 0, (p.returncode, p.stderr))
    # not root and no test environment: refused, and the real /sys is never looked at by the tests
    env = {k: v for k, v in lap.env.items() if k != "OSYR_POWER_RUN"}
    p = subprocess.run([sys.executable, "-c", "import sys; from osyr.cli import main; sys.exit(main())", "--json", "sys", "power",
                        "limit-apply", "--set", "25"], env=env, capture_output=True, text=True, timeout=60)
    check("apply-needs-root", '"NEEDS_ROOT"' in p.stdout and p.returncode != 0, p.stdout)
    # no battery at all (a desktop): counts as mains
    lap = Laptop(battery=False)
    check("desktop-is-mains", lap.apply("--set", "22")["data"]["state"] == "raised" and lap.get("intel-rapl:0") == 22_000_000)


def cases_hostile_and_person():
    lap = Laptop()
    lap.setconf("# nothing\n")
    for v in ("25; rm -rf /", "25\n", "$(reboot)", "2 5", "-5", "25.5", "1e1", "²", "٢٥", "", "../x", "25 && id", "default;id"):
        r = lap.osyr("sys", "power", "limit-apply", "--set", v)
        check(f"hostile-apply-{v!r}", r["ok"] is False and r["code"] == "POWER_LIMIT_BAD_VALUE", r)
        check(f"hostile-no-write-{v!r}", lap.get("intel-rapl:0") == 19_000_000 and open(lap.conf).read() == "# nothing\n")
    # the person's command never reaches root with a hostile word: parsing refuses it first (and never echoes it whole)
    for v in ("25; rm -rf /", "$(reboot)", "25 && id"):
        p = subprocess.run([sys.executable, "-c", "import sys; from osyr.cli import main; sys.exit(main())", "sys", "power", "limit", v],
                           env=lap.env, capture_output=True, text=True, timeout=60)
        check(f"hostile-person-{v!r}", p.returncode == 1 and "Not a number of watts" in p.stderr and v not in p.stderr, p.stderr)
    # the assistant (OSYR_CHAT_SESSION, --json) may show it, and its change goes the same way as a person's (the helper)
    check("chat-can-show", lap.osyr("sys", "power", "limit", OSYR_CHAT_SESSION="x")["code"] == "OK")
    sudo = os.path.join(lap.d, "sudo-no")
    with open(sudo, "w") as f:
        f.write("#!/bin/sh\nexit 1\n")
    os.chmod(sudo, 0o755)
    r = lap.osyr("sys", "power", "limit", "25", OSYR_CHAT_SESSION="x", OSYR_TEST_SUDO=sudo)
    check("chat-change-goes-through-the-helper", r["code"] == "POWER_LIMIT_NOT_ALLOWED" and lap.get("intel-rapl:0") == 19_000_000, r)
    check("nothing-changed-by-refusals", lap.get("intel-rapl:0") == 19_000_000 and open(lap.conf).read() == "# nothing\n")
    # a person's terminal run goes through the administrators-only helper: the pretend sudo says no
    sudo = os.path.join(lap.d, "sudo")
    with open(sudo, "w") as f:
        f.write("#!/bin/sh\necho 'a password is required' >&2\nexit 1\n")
    os.chmod(sudo, 0o755)
    p = subprocess.run([sys.executable, "-c", "import sys; from osyr.cli import main; sys.exit(main())", "sys", "power", "limit", "25"],
                       env=dict(lap.env, OSYR_TEST_SUDO=sudo), capture_output=True, text=True, timeout=60)
    check("person-without-admin-refused", p.returncode == 1 and "administrator" in p.stderr and lap.get("intel-rapl:0") == 19_000_000, p.stderr)
    # the chat's own refusal, in its source (the chat needs a whole session to run)
    src = open(CHAT).read()
    check("chat-blocks-only-the-root-step", 'words[:3] == ["sys", "power", "limit-apply"]' in src
          and 'words[:3] == ["sys", "power", "limit"]' not in src)
    check("chat-change-is-asked", '["sys", "power", "limit"], ["ui", "screen-off"]' in src and 'is_read_only' in src)
    check("chat-shows-limit-read-only", '["sys", "power", "limit"], ["ui", "screen-off"]' in src)
    check("chat-description-lists-it", "sys power limit [<watts>|default]: shows" in src)
    check("no-heat-lecture", "hotter" not in open(os.path.join(LIB, "osyr", "powerlimit.py")).read().split("def _int")[1])


def helper_run(*w, **extra):
    d = tempfile.mkdtemp(prefix="osyr-powerlimit-helper-")
    log = os.path.join(d, "log")
    etc = os.path.join(d, "etc")
    os.makedirs(os.path.join(etc))
    for name, text in (("passwd", "root:x:0:0::/root:/bin/sh\nann:x:1000:1000::/home/ann:/bin/sh\nbob:x:1001:1001::/home/bob:/bin/sh\n"),
                       ("group", "wheel:x:10:ann\nosyr-people:x:1000:ann,bob\n")):
        with open(os.path.join(etc, name), "w") as f:
            f.write(text)
    env = dict(os.environ, OSYR_SETTINGS_ETC=etc, OSYR_SETTINGS_RUN=os.path.join(d, "run"), OSYR_SETTINGS_LOG=log, **extra)
    p = subprocess.run([sys.executable, HELPER, *w], env=env, capture_output=True, text=True, timeout=30)
    try:
        res = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        res = {"crashed": p.stderr[-300:]}
    ran = [json.loads(l) for l in open(log)] if os.path.exists(log) else []
    return res, ran


def cases_helper_and_files():
    OK = json.dumps({"ok": True, "code": "OK", "data": {"state": "raised"}, "text": "done"})
    r, ran = helper_run("power-limit", "25", SUDO_UID="1000", OSYR_SETTINGS_OUTPUT=OK)
    check("helper-admin-runs-osyr", r.get("ok") is True and ran and ran[0][:5] == ["/usr/bin/osyr", "sys", "power", "limit-apply", "--set"]
          and ran[0][5] == "25", (r, ran))
    check("helper-default", helper_run("power-limit", "default", SUDO_UID="1000", OSYR_SETTINGS_OUTPUT=OK)[0].get("ok") is True)
    r, ran = helper_run("power-limit", "25", SUDO_UID="1001")
    check("helper-person-not-admin", r.get("ok") is False and r.get("code") == "ADMIN_ONLY" and not ran, (r, ran))
    r, ran = helper_run("power-limit", "25", SUDO_UID="4242")
    check("helper-unknown-caller", r.get("ok") is False and r.get("code") == "NOT_ALLOWED" and not ran, (r, ran))
    check("helper-root-may", helper_run("power-limit", "25", OSYR_SETTINGS_OUTPUT=OK)[0].get("ok") is True)
    for v in ("25; rm -rf /", "$(id)", "2.5", "1000", "-1", "²", "٢٥", "", "25 ", "25\n", "DEFAULT", "default;", "../25"):
        r, ran = helper_run("power-limit", v, SUDO_UID="1000")
        check(f"helper-hostile-{v!r}", r.get("ok") is False and not ran, (r, ran))
    r, ran = helper_run("power-limit", SUDO_UID="1000")
    check("helper-needs-the-word", r.get("ok") is False and not ran)
    r, _ = helper_run("power-limit", "99", SUDO_UID="1000", OSYR_SETTINGS_OUTPUT=json.dumps(
        {"ok": False, "code": "POWER_LIMIT_OUT_OF_RANGE", "data": {"max_w": 19, "min_w": 5, "source": "firmware"}, "hint": "too high"}))
    check("helper-relays-refusal", r.get("ok") is False and r.get("code") == "POWER_LIMIT_OUT_OF_RANGE" and r.get("max_w") == 19, r)
    # the files that make it start by itself and keep it to the administrators
    rules = [l for l in open(os.path.join(OVERLAY, "etc", "sudoers.d", "zz-osyr-settings")) if l.startswith("%")]
    check("sudoers-wheel-only", sum("power-limit" in l for l in rules) == 1 and [l for l in rules if "power-limit" in l][0].startswith("%wheel"), rules)
    unit = open(os.path.join(OVERLAY, "etc", "systemd", "system", "osyr-power-limit.service")).read()
    check("unit-runs-limit-apply", "ExecStart=/usr/bin/osyr sys power limit-apply" in unit and "Type=oneshot" in unit, unit)
    check("unit-on-resume", "suspend.target" in unit and re.search(r"WantedBy=.*suspend\.target", unit) and "After=suspend.target" in unit)
    check("unit-confined", all(x in unit for x in ("ProtectSystem=strict", "NoNewPrivileges=yes", "IPAddressDeny=any", "ReadWritePaths=/run")))
    preset = open(os.path.join(OVERLAY, "etc", "systemd", "system-preset", "10-osyr.preset")).read()
    check("unit-enabled", "enable osyr-power-limit.service" in preset)
    rules = open(os.path.join(OVERLAY, "etc", "udev", "rules.d", "90-osyr-power.rules")).read()
    check("udev-reruns-on-power-change", 'start osyr-power-limit.service' in rules and 'SUBSYSTEM=="power_supply"' in rules)
    check("conf-not-shipped-writable-by-a-person", not os.path.exists(os.path.join(OVERLAY, "etc", "osyr", "power-limit.conf")))
    src = open(os.path.join(LIB, "osyr", "powerlimit.py")).read()
    check("no-msr-no-undervolt", "/dev/cpu" not in src and "wrmsr" not in src and "undervolt" not in src.lower().replace("no undervolt", ""))
    check("write-only-constraint-0", src.count("constraint_0_power_limit_uw") >= 2 and "constraint_1_power_limit_uw" not in src)


def cases_review():
    # HIGH 1: a firmware that lowers the limit on battery. No limit chosen, nothing raised: we write nothing at all.
    lap = Laptop({"intel-rapl:0": dict(name="package-0", limit=25_000_000, max=15_000_000),
                  "intel-rapl-mmio:0": dict(name="package-0", limit=25_000_000, max=15_000_000)})
    check("nothing-chosen-nothing-written", lap.apply()["data"]["changed"] == 0 and lap.get("intel-rapl:0") == 25_000_000)
    lap.put_raw("class/power_supply/AC/online", "0")
    lap.put_raw("class/power_supply/BAT0/status", "Discharging")
    lap.put("intel-rapl:0", "constraint_0_power_limit_uw", "15000000")     # the firmware's own drop on battery
    lap.put("intel-rapl-mmio:0", "constraint_0_power_limit_uw", "15000000")
    r = lap.apply()
    check("battery-no-limit-leaves-firmware-drop", r["ok"] and r["data"]["changed"] == 0 and lap.get("intel-rapl:0") == 15_000_000
          and not os.path.exists(os.path.join(lap.run, "power-limit-state.json")), r)
    # after our raise, what was there just before comes back (not a boot snapshot), and the mark is cleared
    lap = Laptop()
    lap.put_raw("class/power_supply/AC/online", "1")
    check("raise", lap.apply("--set", "25")["data"]["state"] == "raised")
    lap.put_raw("class/power_supply/AC/online", "0")
    lap.put_raw("class/power_supply/BAT0/status", "Discharging")
    r = lap.apply()
    check("battery-restores-what-was-before", lap.get("intel-rapl:0") == 19_000_000 and lap.get("intel-rapl-mmio:0") == 15_000_000
          and not os.path.exists(os.path.join(lap.run, "power-limit-state.json")), r)
    lap.put("intel-rapl:0", "constraint_0_power_limit_uw", "12000000")   # the firmware lowers it more on battery: left alone
    check("after-restore-no-more-writes", lap.apply()["data"]["changed"] == 0 and lap.get("intel-rapl:0") == 12_000_000)
    # the mark keeps the first value across resumes (the firmware resets to 15 W after sleep, plugged in)
    lap = Laptop()
    lap.apply("--set", "25")
    lap.put("intel-rapl-mmio:0", "constraint_0_power_limit_uw", "15000000")
    lap.apply()
    lap.apply("--set", "default")
    check("default-restores-original-after-resume", lap.get("intel-rapl:0") == 19_000_000 and lap.get("intel-rapl-mmio:0") == 15_000_000)
    # MED 3: a domain that appears later (the mmio one loads after boot) is raised when the unit runs again
    lap = Laptop({"intel-rapl:0": dict(name="package-0", limit=19_000_000, max=15_000_000)})
    lap.apply("--set", "25")
    lap.make("intel-rapl-mmio:0", dict(name="package-0", limit=15_000_000, max=15_000_000))
    r = lap.apply()
    check("domain-appears-later-is-raised", r["data"]["changed"] == 1 and lap.get("intel-rapl-mmio:0") == 25_000_000, r)
    lap.put_raw("class/power_supply/AC/online", "0")
    lap.put_raw("class/power_supply/BAT0/status", "Discharging")
    lap.apply()
    check("late-domain-restored-too", lap.get("intel-rapl-mmio:0") == 15_000_000 and lap.get("intel-rapl:0") == 19_000_000)
    # LOW 9: a refusing register (a locked one): the first run says it, the repeats exit 0 quietly
    lap = Laptop()
    lap.apply("--set", "25")
    lap.put_raw("class/power_supply/AC/online", "0")
    lap.put_raw("class/power_supply/BAT0/status", "Discharging")
    lap.apply()
    lap.put_raw("class/power_supply/AC/online", "1")
    lap.put_raw("class/power_supply/BAT0/status", "Charging")
    path = os.path.join(lap.sys, "class/powercap/intel-rapl:0/constraint_0_power_limit_uw")
    os.chmod(path, 0o444)
    if os.geteuid() != 0:
        r1, r2 = lap.apply(), lap.apply()
        check("locked-register-said-once", r1["ok"] is False and r1["code"] == "POWER_LIMIT_WRITE_FAILED"
              and r2["ok"] is True and r2["code"] == "POWER_LIMIT_WRITE_FAILED", (r1, r2))
        r3 = lap.apply("--set", "25")
        check("locked-register-said-again-when-asked", r3["ok"] is False, r3)
    os.chmod(path, 0o644)
    lap = Laptop()
    lap.setconf("LIMIT_WATTS=40\n")
    r1, r2 = lap.apply(), lap.apply()
    check("bad-config-said-once", r1["ok"] is False and r2["ok"] is True and r2["code"] == "POWER_LIMIT_OUT_OF_RANGE", (r1, r2))
    # LOW 10: a ceiling under the floor is unsupported (nothing sensible to set)
    lap = Laptop({"intel-rapl:0": dict(name="package-0", limit=2_000_000, max=2_000_000)})
    check("ceiling-under-floor-unsupported", lap.apply("--set", "5")["code"] == "POWER_LIMIT_UNSUPPORTED"
          and lap.osyr("sys", "power", "limit")["code"] == "POWER_LIMIT_UNSUPPORTED")
    # MED 2: the truth of each case reaches the person (the helper's relayed answer, here a stand-in)
    lap = Laptop()
    sudo = os.path.join(lap.d, "sudo-ok")
    for name, answer, want in (
            ("battery", {"ok": True, "code": "OK", "message": "Saved: 25 W. It applies when plugged in (on battery the firmware's limit stays).", "state": "firmware"}, "applies when plugged in"),
            ("unsupported", {"ok": True, "code": "POWER_LIMIT_UNSUPPORTED", "message": "This computer has no processor power limit that OSYR can set (no powercap): nothing was changed."}, "no processor power limit")):
        with open(sudo + ".json", "w") as f:
            f.write(json.dumps(answer) + "\n")
        with open(sudo, "w") as f:
            f.write(f"#!/bin/sh\ncat {sudo}.json\n")
        os.chmod(sudo, 0o755)
        r = lap.osyr("sys", "power", "limit", "25", OSYR_TEST_SUDO=sudo)
        check(f"relay-{name}", r["ok"] and want in (r["hint"] or "") and r["code"] == answer["code"], r)
    # the real helper puts the message and the real code in its answer
    msg = json.dumps({"ok": True, "code": "POWER_LIMIT_UNSUPPORTED", "data": {"supported": False, "message": "no such limit here"}, "hint": "no such limit here"})
    r, _ = helper_run("power-limit", "25", SUDO_UID="1000", OSYR_SETTINGS_OUTPUT=msg)
    check("helper-relays-code-and-message", r.get("ok") and r.get("code") == "POWER_LIMIT_UNSUPPORTED" and r.get("message") == "no such limit here", r)
    r = Laptop().apply("--set", "25")
    check("apply-says-what-happened", r["data"]["message"] == "Power limit 25 W (plugged in).", r)
    lap = Laptop(ac=False)
    r = lap.apply("--set", "25")
    check("apply-on-battery-says-saved", "applies when plugged in" in r["data"]["message"] and lap.get("intel-rapl:0") == 19_000_000, r)
    # MED 6: on_ac
    import importlib
    sys.path.insert(0, LIB)
    from osyr import power
    lap = Laptop(battery=False)
    lap.put_raw("class/power_supply/hid-mouse/type", "Battery")
    lap.put_raw("class/power_supply/hid-mouse/scope", "Device")
    lap.put_raw("class/power_supply/hid-mouse/status", "Discharging")
    power.SYSFS = lap.sys
    check("on-ac-desktop-with-mouse-battery", power.on_ac() is True)
    lap = Laptop(battery=False)
    lap.put_raw("class/power_supply/BAT0/type", "Battery")
    lap.put_raw("class/power_supply/BAT0/status", "Discharging")
    lap.put_raw("class/power_supply/ucsi/type", "USB")
    lap.put_raw("class/power_supply/ucsi/online", "1")
    lap.put_raw("class/power_supply/ucsi/usb_type", "C [PD] PD_PPS")
    power.SYSFS = lap.sys
    check("on-ac-discharging-wins", power.on_ac() is False)
    lap.put_raw("class/power_supply/BAT0/status", "Charging")
    check("on-ac-usb-pd-charging", power.on_ac() is True)
    lap.put_raw("class/power_supply/BAT0/status", "Not charging")
    lap.put_raw("class/power_supply/ucsi/usb_type", "C [Unknown]")
    check("on-ac-plain-usb-not-charging-counts", power.on_ac() is True)
    lap.put_raw("class/power_supply/BAT0/status", "Unknown")
    check("on-ac-plain-usb-unknown-is-not-mains", power.on_ac() is False)
    lap.put_raw("class/power_supply/AC/type", "Mains")
    lap.put_raw("class/power_supply/AC/online", "1")
    check("on-ac-mains-online", power.on_ac() is True)
    # LOW 8: the udev guard starts the unit only when something changed
    bindir = os.path.join(lap.d, "bin")
    os.makedirs(bindir)
    log = os.path.join(lap.d, "systemctl.log")
    with open(os.path.join(bindir, "systemctl"), "w") as f:
        f.write(f"#!/bin/sh\necho \"$@\" >> {log}\n")
    os.chmod(os.path.join(bindir, "systemctl"), 0o755)
    guard = os.path.join(LIB, "osyr-power-limit-event")

    def event(**kv):
        env = dict(os.environ, OSYR_POWER_RUN=lap.run, SYSTEMCTL=os.path.join(bindir, "systemctl"), **kv)
        subprocess.run(["/bin/sh", guard], env=env, check=False, timeout=10)
        return len(open(log).read().splitlines()) if os.path.exists(log) else 0
    ev = dict(POWER_SUPPLY_NAME="BAT0", POWER_SUPPLY_TYPE="Battery", POWER_SUPPLY_STATUS="Discharging")
    check("udev-first-event-starts", event(**ev) == 1)
    check("udev-same-event-nothing", event(**ev) == 1 and event(**ev) == 1)
    check("udev-status-changed-starts", event(**dict(ev, POWER_SUPPLY_STATUS="Charging")) == 2)
    check("udev-charger-changed-starts", event(POWER_SUPPLY_NAME="AC", POWER_SUPPLY_TYPE="Mains", POWER_SUPPLY_ONLINE="1") == 3)
    check("udev-hostile-name-safe", event(POWER_SUPPLY_NAME="../../x", POWER_SUPPLY_TYPE="Mains", POWER_SUPPLY_ONLINE="1") == 4
          and not os.path.exists(os.path.join(lap.run, "x")))
    rules = open(os.path.join(OVERLAY, "etc", "udev", "rules.d", "90-osyr-power.rules")).read()
    check("udev-rule-guarded-and-domains", 'ENV{POWER_SUPPLY_TYPE}=="Mains|USB|Battery"' in rules and "osyr-power-limit-event" in rules
          and 'SUBSYSTEM=="powercap", ACTION=="add", KERNEL=="intel-rapl*:[0-9]*"' in rules, rules)
    check("udev-guard-executable", os.access(guard, os.X_OK))
    gtext = open(guard).read()
    check("udev-guard-root-ignores-environment", 'dir=/run/osyr/power-limit-seen' in gtext and 'systemctl=/usr/bin/systemctl' in gtext
          and re.search(r'if \[ "\$\(id -u\)" != 0 \]; then\n\s+dir=.*OSYR_POWER_RUN.*\n\s+systemctl=.*SYSTEMCTL', gtext) is not None
          and 'exec "$systemctl"' in gtext, gtext)
    # MED 3 and 4: ordering, and the unit is pulled in on systems updated by code only
    unit = open(os.path.join(OVERLAY, "etc", "systemd", "system", "osyr-power-limit.service")).read()
    check("unit-after-modules-load", re.search(r"^After=.*systemd-modules-load\.service", unit, re.M) is not None, unit)
    pw = open(os.path.join(OVERLAY, "etc", "systemd", "system", "osyr-power.service")).read()
    check("power-service-wants-the-limit-unit", "Wants=osyr-power-limit.service" in pw, pw)
    # LOW 11 and 12: the real guards of the chat
    import contextlib
    import importlib.machinery
    import importlib.util
    import io
    loader = importlib.machinery.SourceFileLoader("osyr_chat_powerlimit", CHAT)
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_powerlimit", loader))
    with contextlib.redirect_stdout(io.StringIO()):
        loader.exec_module(chat)
    check("guard-bare-is-read-only", chat.is_read_only(["sys", "power", "limit"]) is True)
    check("guard-bare-json-is-read-only", chat.is_read_only(["sys", "power", "limit", "--json"]) is True)
    for w in ("25", "default", "35", "0", "12"):
        check(f"guard-asks-{w}", chat.is_read_only(["sys", "power", "limit", w]) is False)
    check("guard-never-always", chat.always_key(["sys", "power", "limit", "25"]) == "" and chat.always_key(["sys", "power", "limit"]) == "")
    check("guard-other-power-unchanged", chat.is_read_only(["sys", "power"]) is True)
    # the shell route to the helper is asked as an administrator command (as for llama-threads)
    from osyr import shellguard
    a = shellguard.classify("sudo -n /usr/lib/osyr/osyr-settings-root power-limit 25", "/tmp", "/home/x")
    b = shellguard.classify("sudo -n /usr/lib/osyr/osyr-settings-root llama-threads 3", "/tmp", "/home/x")
    check("shell-helper-asked-like-llama-threads", a["class"] == b["class"] == "confirm" and a["root"] is True, (a, b))


if __name__ == "__main__":
    cases_show_and_apply()
    cases_ceiling_rules()
    cases_embedded_controller_lowers()
    cases_unsupported()
    cases_hostile_and_person()
    cases_helper_and_files()
    cases_review()
    print(f"{count[0]} checks, {len(bad)} failed")
    sys.exit(1 if bad else 0)
