#!/usr/bin/env python3
"""OSYR — `osyr screen list|on|off|move` and the hot-plug retry (osyr/screencmd.py, osyr/screenlayout.py) against a fake sway.

Usage: tests/screen_cmd_cases.py     prints the cases that fail; exit code 1 if any.
The pretend sway of tests/screenlayout_cases.py, with the 2014 laptop's failure added: a monitor plugged in with the
session open stays connected but inactive, and `output NAME enable` does nothing while another screen is lit, until the
other screens' power is off (sway's own log: "drmModePageFlip failed: Device or resource busy"). Nothing real runs; the
seconds of the power sequence are not waited. Invented screens, no serial number of a real one.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import screenlayout_cases as base  # noqa: E402  (its pretend sway, and its temporary home)
from screenlayout_cases import SWAY as _plain, check, cli_run, count, desk, reset, state, tools_log  # noqa: E402,F401
from osyr import cli, display, outputset, screencmd as sc, screenlayout as sl  # noqa: E402


class Bug(base.Sway):
    """The pretend sway with a monitor that does not come on while another screen is lit."""

    def __init__(self):
        super().__init__()
        self.stuck = {}                 # output name -> "power" (comes on once the others' power is off) or "never"
        self.power = {}
        self.log = []                   # ("enable"|"power", name, on) in order

    def lit(self, name):
        return any(o["active"] and self.power.get(o["name"], True) for o in self.outputs if o["name"] != name)

    def output(self, args):
        name = args[1]
        if args[2] == "power":
            self.power[name] = args[3] == "on"
            self.log.append(("power", name, args[3]))
            super().output(args)
            return
        if args[2] == "enable":
            self.log.append(("enable", name, None))
            how = self.stuck.get(name)
            if how == "never" or (how == "power" and self.lit(name)):
                return                  # "Backend commit failed": the command answers, nothing comes on
        if args[2] == "disable":
            self.log.append(("disable", name, None))
        super().output(args)

    def plug_dead_monitor(self, how):
        self.plug_hdmi()
        o = self.get("HDMI-A-1")
        o["active"] = False
        o.pop("current_mode", None)
        o.pop("rect", None)
        self.stuck["HDMI-A-1"] = how


BUG = Bug()
base.SWAY = BUG
sl.sway = BUG.swaymsg
display.swaymsg = BUG.swaymsg
outputset.SLEEP = lambda s: None


def fresh(laptop_only=True):
    BUG.__init__()
    for f in (sl.path(), sl.path() + ".bad"):
        try:
            os.unlink(f)
        except OSError:
            pass
    if not laptop_only:
        BUG.plug_hdmi()


def two_screens():
    """The desk: the laptop with desktop 3, the monitor with 1 and 2."""
    fresh(laptop_only=False)
    BUG.workspaces = [{"name": "1", "output": "HDMI-A-1", "focused": False}, {"name": "2", "output": "HDMI-A-1", "focused": False},
                      {"name": "3", "output": "eDP-1", "focused": True}]
    BUG.sent.clear()
    BUG.log.clear()


class A:
    def __init__(self, **k):
        self.__dict__.update(k)


def run(*words):
    return cli_run(["screen", *words])


def disables():
    return [c for c in BUG.sent if c[0] == "output" and "disable" in c]


def main():
    # --- the names
    fresh()
    s = sl.screens_now()
    check("name-laptop", sc.short_names(s) == {"eDP-1": "laptop"}, str(sc.short_names(s)))
    fresh(laptop_only=False)
    s = sl.screens_now()
    names = sc.short_names(s)
    check("name-monitor", names == {"eDP-1": "laptop", "HDMI-A-1": "monitor"}, str(names))
    BUG.outputs.append(BUG.out("DP-1", "Acme", "Z27", "SN-INVENTED-1", 2560, 1440, 3286))
    s = sl.screens_now()
    names = sc.short_names(s)
    check("name-monitor-2", names["DP-1"] == "monitor" and names["HDMI-A-1"] == "monitor 2", str(names))
    for said, want in (("laptop", "eDP-1"), ("Laptop", "eDP-1"), ("the laptop", "eDP-1"), ("built-in", "eDP-1"),
                       ("internal", "eDP-1"), ("monitor", "DP-1"), ("the monitor", "DP-1"), ("monitor 1", "DP-1"),
                       ("monitor 2", "HDMI-A-1"), ("monitor2", "HDMI-A-1"), ("Monitor 2", "HDMI-A-1"),
                       ("external monitor 2", "HDMI-A-1"), ("hdmi-a-1", "HDMI-A-1"), ("HDMI-A-1", "HDMI-A-1")):
        got = sc.resolve(said, s, names)
        check(f"resolve-{said}", got is not None and got["name"] == want, str(got and got["name"]))
    check("resolve-unknown", sc.resolve("monitor 3", s, names) is None and sc.resolve("tv", s, names) is None
          and sc.resolve("", s, names) is None)

    # --- list
    two_screens()
    r = run("list")
    d = r["data"]["screens"]
    check("list-ok", r["ok"] and [x["name"] for x in d] == ["laptop", "monitor"], json.dumps(r))
    check("list-fields", d[0]["output"] == "eDP-1" and d[0]["on"] and d[0]["size"] == "1366x768" and d[0]["desktops"] == ["3"]
          and d[1]["output"] == "HDMI-A-1" and d[1]["desktops"] == ["1", "2"] and d[1]["label"] == "Dell U2415"
          and "H4ZN" not in json.dumps(r), json.dumps(r))
    check("list-say", "2 screens" in r["say"] and "the laptop is on, with desktop 3" in r["say"]
          and "the monitor is on, with desktops 1 and 2" in r["say"], r["say"])
    check("list-no-serial", "H4ZN800123" not in sc.listing().text and "eDP-1, BOE" in sc.listing().text, sc.listing().text)
    check("list-read-only", not BUG.sent)
    BUG.swaymsg("output", "HDMI-A-1", "disable")
    r = run("list")
    check("list-off", r["data"]["screens"][1]["on"] is False and r["data"]["screens"][1]["desktops"] == []
          and "the monitor is off" in r["say"], r["say"])
    fresh()
    r = run("list")
    check("list-one", r["ok"] and "one screen" in r["say"], r["say"])
    BUG.down = True
    r = run("list")
    check("list-no-sway", not r["ok"] and r["code"] == "SCREEN_NO_SESSION", json.dumps(r))
    BUG.down = False

    # --- off
    two_screens()
    r = run("off", "monitor")
    check("off-monitor", r["ok"] and r["data"] == {"screen": "monitor", "changed": True} and "off" in r["say"]
          and not BUG.get("HDMI-A-1")["active"] and BUG.get("eDP-1")["active"], json.dumps(r))
    r = run("off", "monitor")
    check("off-twice", r["ok"] and r["data"]["changed"] is False and "already off" in r["say"])
    n = len(disables())
    r = run("off", "laptop")
    check("off-last-refused", not r["ok"] and r["code"] == "SCREEN_LAST_ON" and r["hint"] and "only screen" in r["say"]
          and BUG.get("eDP-1")["active"] and len(disables()) == n, json.dumps(r))
    check("off-last-logged", "LAST_ON" in tools_log())
    fresh()
    r = run("off", "laptop")
    check("off-only-screen", not r["ok"] and r["code"] == "SCREEN_LAST_ON" and not disables() and BUG.get("eDP-1")["active"],
          json.dumps(r))
    two_screens()
    r = run("off", "laptop")
    check("off-laptop", r["ok"] and not BUG.get("eDP-1")["active"] and BUG.get("HDMI-A-1")["active"], json.dumps(r))
    r = run("off", "HDMI-A-1")
    check("off-last-by-sway-name", not r["ok"] and r["code"] == "SCREEN_LAST_ON" and BUG.get("HDMI-A-1")["active"], json.dumps(r))
    r = run("off", "tv")
    check("off-unknown", not r["ok"] and r["code"] == "SCREEN_UNKNOWN" and "laptop" in r["hint"], json.dumps(r))
    r = run("off", "the", "laptop")
    check("off-words-joined", r["ok"] and r["data"]["screen"] == "laptop", json.dumps(r))

    # --- on
    two_screens()
    BUG.swaymsg("output", "HDMI-A-1", "disable")
    BUG.log.clear()
    r = run("on", "monitor")
    check("on-monitor", r["ok"] and r["data"]["changed"] and not r["data"]["recovered"] and BUG.get("HDMI-A-1")["active"]
          and not any(c[0] == "power" for c in BUG.log), json.dumps(r))
    r = run("on", "monitor")
    check("on-twice", r["ok"] and r["data"]["changed"] is False and "already on" in r["say"])

    # --- the person's choice and the hot-plug are told apart
    two_screens()
    w = sl.Watcher(debounce=0)
    w.key = sl.key_of(sl.screens_now())
    sl.save_now()
    run("off", "monitor")
    out = w.tick()
    two = next(x for x in state()["sets"] if len(x["screens"]) == 2)
    mon = next(k for k in two["screens"] if k.startswith("Dell"))
    check("off-is-the-persons-choice", out in ("saved", "same") and two["screens"][mon]["enabled"] is False
          and not any(c[0] == "power" for c in BUG.log), f"{out} {json.dumps(two)}")
    run("on", "monitor")
    out = w.tick()
    two = next(x for x in state()["sets"] if len(x["screens"]) == 2)
    check("on-is-the-persons-choice", two["screens"][mon]["enabled"] is True, json.dumps(two))

    # --- move
    two_screens()
    r = run("move", "3", "monitor")
    ws = {x["name"]: x["output"] for x in BUG.workspaces}
    check("move-one", r["ok"] and r["data"]["moved"] == ["3"] and ws["3"] == "HDMI-A-1" and "desktop 3 to the monitor" in r["say"],
          json.dumps(r) + str(ws))
    check("move-focus-back", next(x["name"] for x in BUG.workspaces if x["focused"]) == "3")
    r = run("move", "3", "monitor")
    check("move-already", r["ok"] and r["data"]["moved"] == [] and "Already" in r["say"])
    r = run("move", "all", "laptop")
    ws = {x["name"]: x["output"] for x in BUG.workspaces}
    check("move-all", r["ok"] and set(ws.values()) == {"eDP-1"} and r["data"]["moved"] == ["1", "2", "3"]
          and "desktops 1, 2 and 3 to the laptop" in r["say"], json.dumps(r) + str(ws))
    r = run("move", "9", "monitor")
    check("move-no-desktop", not r["ok"] and r["code"] == "SCREEN_NO_DESKTOP", json.dumps(r))
    before = len(BUG.sent)
    r = run("move", "1;exec", "monitor")
    check("move-bad-desktop", not r["ok"] and r["code"] == "SCREEN_BAD_DESKTOP" and len(BUG.sent) == before, json.dumps(r))
    r = run("move", "1", "tv")
    check("move-unknown-screen", not r["ok"] and r["code"] == "SCREEN_UNKNOWN", json.dumps(r))
    run("off", "monitor")
    before = len(BUG.sent)
    r = run("move", "1", "monitor")
    check("move-to-off-screen", not r["ok"] and r["code"] == "SCREEN_TARGET_OFF" and len(BUG.sent) == before, json.dumps(r))
    two_screens()
    run("move", "all", "HDMI-A-1")
    two = next(x for x in state()["sets"] if len(x["screens"]) == 2)
    check("move-is-remembered", set(two["workspaces"].values()) == {next(k for k in two["screens"] if k.startswith("Dell"))},
          json.dumps(two))

    # --- the retry on `screen on`
    fresh()
    BUG.plug_dead_monitor("power")
    r = run("on", "monitor")
    seq = [(c[0], c[1], c[2]) for c in BUG.log]
    check("retry-recovers", r["ok"] and r["data"]["recovered"] and BUG.get("HDMI-A-1")["active"], json.dumps(r) + str(seq))
    check("retry-sequence", seq == [("enable", "HDMI-A-1", None), ("power", "eDP-1", "off"), ("enable", "HDMI-A-1", None),
                                    ("power", "eDP-1", "on")], str(seq))
    check("retry-never-disables-others", not any(c[0] == "disable" for c in BUG.log)
          and not any(c[0] == "enable" and c[1] == "eDP-1" for c in BUG.log), str(seq))
    check("retry-logged", "ON_RETRY" in tools_log() and "ON_RECOVERED" in tools_log() and "H4ZN800123" not in tools_log())
    fresh()
    BUG.plug_dead_monitor("never")
    r = run("on", "monitor")
    seq = [(c[0], c[1], c[2]) for c in BUG.log]
    check("never-truthful", not r["ok"] and r["code"] == "SCREEN_NOT_ON" and "restart" in r["hint"]
          and "did not come on" in r["say"] and not BUG.get("HDMI-A-1")["active"], json.dumps(r))
    check("never-power-back", seq[-1] == ("power", "eDP-1", "on") and seq.count(("power", "eDP-1", "off")) == 1
          and BUG.power["eDP-1"] and BUG.get("eDP-1")["active"], str(seq))
    check("never-bounded", sum(1 for c in seq if c[0] == "enable") == 2, str(seq))
    check("never-failed-logged", "ON_FAILED" in tools_log())
    # an error in the middle of the sequence: the power still comes back
    fresh()
    BUG.plug_dead_monitor("never")

    def boom(s):
        if s == outputset.POWER_OFF_WAIT:
            raise RuntimeError("interrupted")
    outputset.SLEEP = boom
    try:
        sc.bring_on("HDMI-A-1")
    except RuntimeError:
        pass
    outputset.SLEEP = lambda s: None
    check("power-back-in-finally", BUG.power.get("eDP-1") is True and BUG.log[-1] == ("power", "eDP-1", "on"), str(BUG.log))
    # with the monitor and the laptop off nothing else is lit: no power to cycle, one more enable only, and no loop
    fresh()
    BUG.plug_dead_monitor("never")
    BUG.swaymsg("output", "eDP-1", "disable")
    BUG.log.clear()
    sc.bring_on("HDMI-A-1")
    check("no-others-no-power", not any(c[0] == "power" for c in BUG.log) and sum(1 for c in BUG.log if c[0] == "enable") == 2,
          str(BUG.log))

    # --- the watcher: once for each appearance
    def plugged(how):
        fresh()
        w = sl.Watcher(debounce=0)
        w.start()
        BUG.plug_dead_monitor(how)
        BUG.log.clear()
        return w

    w = plugged("power")
    out = w.tick()
    seq = [(c[0], c[1], c[2]) for c in BUG.log]
    check("hotplug-recovers", out.startswith("applied:") and BUG.get("HDMI-A-1")["active"]
          and seq.count(("power", "eDP-1", "off")) == 1 and seq[-1][0] in ("enable", "power") and BUG.power.get("eDP-1", True),
          f"{out} {seq}")
    check("hotplug-logged", "HOTPLUG_INACTIVE" in tools_log() and "HOTPLUG_ON_RETRY" in tools_log()
          and "HOTPLUG_ON_RECOVERED" in tools_log() and "H4ZN800123" not in tools_log(), tools_log()[-600:])
    w = plugged("never")
    w.tick()
    off1 = [c for c in BUG.log if c == ("power", "eDP-1", "off")]
    BUG.log.clear()
    out2 = w.tick()
    w.tick()
    check("hotplug-once", len(off1) == 1 and not any(c[0] == "power" for c in BUG.log), f"{off1} {BUG.log} {out2}")
    check("hotplug-failed-logged", "HOTPLUG_ON_FAILED" in tools_log() and BUG.power.get("eDP-1", True) and BUG.get("eDP-1")["active"])
    check("hotplug-failed-not-saved-as-off", out2 == "same" and not any(
        len(x["screens"]) == 2 for x in (state()["sets"] if os.path.exists(sl.path()) else [])), out2)
    # plugged again (a new appearance) is tried again, once
    BUG.unplug("HDMI-A-1")
    w.tick()
    BUG.plug_dead_monitor("never")
    BUG.log.clear()
    w.tick()
    check("hotplug-new-appearance", BUG.log.count(("power", "eDP-1", "off")) == 1, str(BUG.log))
    # remembered as off on purpose: left alone
    fresh()
    w = sl.Watcher(debounce=0)
    w.start()
    BUG.plug_dead_monitor("power")
    mon = "Dell U2415 H4ZN800123"
    base.put({"version": 1, "sets": [{"screens": {"BOE 0x07C9 0": {"enabled": True},
                                                  mon: {"enabled": False}}, "workspaces": {}}]})
    BUG.log.clear()
    w.tick()
    check("hotplug-remembered-off-left-alone", not any(c[0] == "power" for c in BUG.log) and not BUG.get("HDMI-A-1")["active"], str(BUG.log))
    # an ordinary hot-plug (sway shows it on) is not touched
    fresh()
    w = sl.Watcher(debounce=0)
    w.start()
    BUG.plug_hdmi()
    BUG.log.clear()
    w.tick()
    check("hotplug-ordinary-untouched", not any(c[0] == "power" for c in BUG.log) and BUG.get("HDMI-A-1")["active"], str(BUG.log))
    # a reload of sway's configuration is not an appearance
    fresh()
    w = sl.Watcher(debounce=0)
    w.start()
    BUG.plug_dead_monitor("power")
    w.reloaded = True
    BUG.log.clear()
    w.tick()
    check("hotplug-reload-is-not-appearance", not any(c[0] == "power" for c in BUG.log), str(BUG.log))

    # --- sway says yes and nothing changes (22 Dec 2026, radeon): `screen off` and `ui display` look again
    two_screens()
    BUG.frozen = "power"
    r = run("off", "monitor")
    seq = [(c[0], c[1], c[2]) for c in BUG.log]
    check("off-frozen-recovers", r["ok"] and not BUG.get("HDMI-A-1")["active"] and BUG.get("eDP-1")["active"]
          and seq == [("disable", "HDMI-A-1", None), ("power", "eDP-1", "off"), ("disable", "HDMI-A-1", None),
                      ("power", "eDP-1", "on")] and BUG.get("eDP-1")["power"], f"{json.dumps(r)} {seq}")
    check("off-frozen-logged", ("OFF_RETRY" in tools_log() and "OFF_RECOVERED" in tools_log()) or os.geteuid() == 0)
    two_screens()
    BUG.frozen = "never"
    r = run("off", "monitor")
    check("off-frozen-never", not r["ok"] and r["code"] == "SCREEN_NOT_OFF" and BUG.get("HDMI-A-1")["active"]
          and BUG.get("eDP-1")["power"] and BUG.log.count(("power", "eDP-1", "off")) == 1, json.dumps(r))
    outputset.drop_failed()
    # `osyr ui display extend left` (the owner's case: the monitor to the other side)
    two_screens()
    sl.save_now()
    BUG.frozen = "power"
    r = cli_run(["ui", "display", "extend", "left"])
    check("display-frozen-recovers", r["ok"] and BUG.get("HDMI-A-1")["rect"]["x"] == -1920
          and BUG.get("eDP-1")["power"] and ("DISPLAY_CHANGE_RECOVERED" in tools_log() or os.geteuid() == 0), json.dumps(r)[:300])
    two = next(x for x in state()["sets"] if len(x["screens"]) == 2)
    mon = next(k for k in two["screens"] if k.startswith("Dell"))
    check("display-frozen-recovered-saved", two["screens"][mon]["x"] == -1920, json.dumps(two))
    two_screens()
    sl.save_now()
    w = sl.Watcher(debounce=0)
    w.key = sl.key_of(sl.screens_now())
    BUG.frozen = "never"
    r = cli_run(["ui", "display", "extend", "left"])
    check("display-frozen-never", not r["ok"] and r["code"] == "SCREEN_NOT_CHANGED" and "restart" in r["hint"]
          and "did not change" in r["say"] and BUG.get("HDMI-A-1")["rect"]["x"] == 1366 and BUG.get("eDP-1")["power"],
          json.dumps(r))
    check("display-frozen-never-logged", "DISPLAY_CHANGE_FAILED" in tools_log() or os.geteuid() == 0)
    BUG.get("HDMI-A-1")["scale"] = 1.25     # (as if half of a change had taken)
    out = w.tick()
    two = next(x for x in state()["sets"] if len(x["screens"]) == 2)
    check("display-failed-not-saved", out == "kept" and two["screens"][mon]["scale"] == 1.0, f"{out} {json.dumps(two)}")
    BUG.frozen = None

    # `screen off laptop` whose sequence darkens the monitor and its power on fails silently: never no screen lit
    two_screens()
    BUG.frozen = "power"
    BUG.power_fails = {"HDMI-A-1"}
    r = run("off", "laptop")
    lit = [o["name"] for o in BUG.outputs if o["active"] and o.get("power", True)]
    check("off-never-leaves-none-lit", not r["ok"] and r["code"] == "SCREEN_NOT_OFF" and lit == ["eDP-1"]
          and ("POWER_STILL_OFF" in tools_log() or os.geteuid() == 0), f"{json.dumps(r)} {lit} {BUG.log}")
    BUG.frozen, BUG.power_fails = None, set()
    # the last screen lit is not turned off while the other is on but dark (not the idle program's blanking)
    two_screens()
    BUG.swaymsg("output", "HDMI-A-1", "power", "off")
    r = run("off", "laptop")
    check("off-last-lit-refused", not r["ok"] and r["code"] == "SCREEN_LAST_ON" and BUG.get("eDP-1")["active"], json.dumps(r))
    # another change of the screens running: `screen on` says so and sends nothing
    import fcntl
    two_screens()
    BUG.swaymsg("output", "HDMI-A-1", "disable")
    other = os.open(outputset.path("screen-change.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(other, fcntl.LOCK_EX)
    n = len(BUG.sent)
    r = run("on", "monitor")
    fcntl.flock(other, fcntl.LOCK_UN)
    os.close(other)
    check("on-busy", not r["ok"] and r["code"] == "SCREENS_BUSY" and len(BUG.sent) == n, json.dumps(r))

    # --- the parser, the help
    check("cli-valid", all(cli.validate(a) is None for a in (["screen", "list"], ["screen", "off", "laptop"],
                                                              ["screen", "on", "monitor", "2"], ["screen", "move", "2", "monitor"],
                                                              ["screen", "move", "all", "HDMI-A-1"])))
    check("cli-bad", all(cli.validate(a) is not None for a in (["screen", "off"], ["screen", "move", "2"], ["screen", "move"])))
    h = cli.help_for(["screen"]) or ""
    check("help-lists-commands", all(w in h for w in ("list", "on", "off", "move", "layout", "record")), h)


if __name__ == "__main__":
    main()
    print(f"{base.TOTAL - len(base.FAILED)}/{base.TOTAL} cases pass")
    sys.exit(1 if base.FAILED else 0)
