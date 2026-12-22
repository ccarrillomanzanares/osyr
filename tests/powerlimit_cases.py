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
    check("firmware-saved-once", json.load(open(os.path.join(lap.run, "power-limit-firmware.json")))
          == {"intel-rapl:0": 19_000_000, "intel-rapl-mmio:0": 15_000_000})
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
    check("firmware-not-overwritten", json.load(open(os.path.join(lap.run, "power-limit-firmware.json")))["intel-rapl-mmio:0"] == 15_000_000)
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
    check("zero-is-not-a-limit", lap.get("intel-rapl:0") == 19_000_000 or "LIMIT_WATTS" not in open(lap.conf).read())
    # a config edited by hand beyond the ceiling is not applied
    lap.apply("--set", "default")
    lap.setconf("LIMIT_WATTS=40\n")
    r = lap.apply()
    check("hand-edited-too-high-not-applied", r["code"] == "POWER_LIMIT_OUT_OF_RANGE" and lap.get("intel-rapl:0") == 19_000_000, r)
    lap2 = Laptop({"intel-rapl:0": dict(name="package-0", limit=15_000_000, max=40_000_000)})
    r = lap2.apply("--set", "66")
    check("hard-cap-65", r["code"] == "POWER_LIMIT_OUT_OF_RANGE" and r["data"]["max_w"] == 65, r)
    check("hard-cap-65-accepted", lap2.apply("--set", "65")["ok"] and lap2.get("intel-rapl:0") == 65_000_000)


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


if __name__ == "__main__":
    cases_show_and_apply()
    cases_ceiling_rules()
    cases_unsupported()
    cases_hostile_and_person()
    cases_helper_and_files()
    print(f"{count[0]} checks, {len(bad)} failed")
    sys.exit(1 if bad else 0)
