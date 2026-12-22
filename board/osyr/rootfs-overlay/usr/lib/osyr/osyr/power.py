"""Automatic power profile: on battery, power saving; plugged in, performance.

osyr-power.service applies it at boot and udev runs it again when the power
source changes (90-osyr-power.rules). It only acts if the profile changes, so
the battery's periodic events do nothing. On battery:

- CPU: energy preference (EPP) "balance_power" if the driver supports it
  (intel_pstate, amd-pstate-epp); plugged in, "balance_performance".
  Without EPP the governor is left alone: the generic ones save little or slow down a lot.
- Screen: the brightness drops to BATTERY_BRIGHTNESS if it was above it, and
  goes back to the previous level when plugged in, unless the user changed it.
- Model: fewer threads (BATTERY_LLAMA_THREADS). llama-server cannot change them
  while running: it is restarted, but only if it is not answering; if it is,
  it retries a minute later (systemd-run). While it reloads, the bar says AI LOADING.

Configuration in /etc/osyr/power.conf. State in /run/osyr/power.json.
"""
import argparse
import glob
import json
import os
import subprocess
import urllib.error

from . import llamaclient, notify, ui
from .result import Result, fail

SYSFS = os.environ.get("OSYR_SYSFS", "/sys")
CONF = os.environ.get("OSYR_POWER_CONF", "/etc/osyr/power.conf")
RUN = os.environ.get("OSYR_POWER_RUN", "/run/osyr")
STATE = os.path.join(RUN, "power.json")
LLAMA_OVERRIDE = os.path.join(RUN, "llama-power.conf")  # read by osyr-llama
LLAMA_SLOTS = llamaclient.base("llama") + "/slots"   # the model guard: ids and is_processing only
EPP = {"battery": "balance_power", "ac": "balance_performance"}
DEFAULTS = {"ENABLED": "yes", "BATTERY_BRIGHTNESS": "60", "BATTERY_LLAMA_THREADS": "auto"}


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _write(path, value):
    try:
        with open(path, "w") as f:
            f.write(value)
        return True
    except OSError:
        return False


def config():
    c = dict(DEFAULTS)
    for line in (_read(CONF) or "").splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            k, v = line.split("=", 1)
            c[k.strip()] = v.strip().strip('"')
    return c


def _charger_is_real(s, charging):
    """A USB supply is a charger for the computer only when it says it negotiates power (USB_PD...) or the battery
    is being charged by it: a plain USB port that shows as online (a phone, a hub) is not mains."""
    return "[PD" in (_read(os.path.join(s, "usb_type")) or "") or charging


def on_ac():
    """True when plugged in (or without a battery), False on battery. The battery's own status comes first
    (Discharging = on battery); supplies of scope Device (a mouse's or keyboard's battery) are not the computer's."""
    supplies = [s for s in glob.glob(os.path.join(SYSFS, "class", "power_supply", "*"))
                if _read(os.path.join(s, "scope")) != "Device"]
    bats = [s for s in supplies if _read(os.path.join(s, "type")) == "Battery"]
    if not bats:
        return True  # desktop or VM
    status = [_read(os.path.join(b, "status")) for b in bats]
    if "Discharging" in status:
        return False
    charging = any(x in ("Charging", "Full", "Not charging") for x in status)
    online = [s for s in supplies if _read(os.path.join(s, "type")) in ("Mains", "USB")
              and _read(os.path.join(s, "online")) == "1"]
    if any(_read(os.path.join(s, "type")) == "Mains" or _charger_is_real(s, charging) for s in online):
        return True
    known = [s for s in supplies if _read(os.path.join(s, "type")) in ("Mains", "USB")
             and _read(os.path.join(s, "online")) is not None]
    if known:
        return False
    # No charger visible: the battery's status said it is not discharging
    return True


def load_state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(st):
    os.makedirs(RUN, exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)


# --- CPU ---------------------------------------------------------------------------------

def set_epp(profile):
    """Sets the energy preference on every policy; returns the one set, or None."""
    want, done = EPP[profile], None
    for pol in glob.glob(os.path.join(SYSFS, "devices", "system", "cpu", "cpufreq", "policy*")):
        avail = (_read(os.path.join(pol, "energy_performance_available_preferences")) or "").split()
        if want in avail and _write(os.path.join(pol, "energy_performance_preference"), want):
            done = want
    return done


# --- Screen --------------------------------------------------------------------------------

def set_brightness(profile, st, cfg):
    dev = ui.backlight()
    if dev is None:
        return None
    try:
        target = max(ui.MIN_PERCENT, min(100, int(cfg["BATTERY_BRIGHTNESS"])))
    except ValueError:
        return None
    if profile == "battery":
        if dev["percent"] <= target:
            return None
        st["brightness_before"], st["brightness_set"] = dev["percent"], target
        ui.set_value(dev, max(1, round(target * dev["max"] / 100)))
        return target
    before, mine = st.pop("brightness_before", None), st.pop("brightness_set", None)
    if before is None or dev["percent"] != mine:
        return None  # the user changed it on battery: leave it
    ui.set_value(dev, max(1, round(before * dev["max"] / 100)))
    return before


# --- Model ---------------------------------------------------------------------------------

def physical_cores():
    cores = set()
    for cpu in glob.glob(os.path.join(SYSFS, "devices", "system", "cpu", "cpu[0-9]*", "topology")):
        cores.add((_read(os.path.join(cpu, "physical_package_id")), _read(os.path.join(cpu, "core_id"))))
    return len(cores) or os.cpu_count() or 1


def llama_threads(cfg):
    v = cfg["BATTERY_LLAMA_THREADS"]
    if v in ("", "keep", "no"):
        return None
    if v == "auto":
        return max(1, physical_cores() // 2)
    try:
        return max(1, int(v))
    except ValueError:
        return None


def llama_busy():
    """True if it is answering or unknown; False if idle; None if it is not running."""
    try:
        with llamaclient.urlopen(LLAMA_SLOTS, timeout=3) as r:
            slots = json.load(r)
    except urllib.error.HTTPError as e:
        return None if e.code == 502 else True   # (502: the model guard has no server behind it)
    except (OSError, ValueError):
        return None
    return any(s.get("is_processing") for s in slots if isinstance(s, dict))


def set_llama(profile, cfg):
    """Writes the threads for osyr-llama; returns ('restarted'|'later'|'next-start'|None, threads)."""
    n = llama_threads(cfg) if profile == "battery" else None
    old = _read(LLAMA_OVERRIDE)
    new = f"THREADS={n}\nTHREADS_BATCH={n}\n" if n else None
    if (old or None) == new:
        return None, n
    os.makedirs(RUN, exist_ok=True)
    if new:
        _write(LLAMA_OVERRIDE, new)
    else:
        try:
            os.unlink(LLAMA_OVERRIDE)
        except OSError:
            pass
    return restart_llama_when_idle(), n


def restart_llama_when_idle():
    busy = llama_busy()
    if busy is None:
        return "next-start"  # not running: it will read it when it starts
    if busy:
        # Answering: try again in a minute, without cutting the answer short
        subprocess.run(["systemd-run", "--quiet", "--on-active=60", "--unit=osyr-power-retry",
                        "/usr/bin/osyr", "sys", "power", "llama-restart"], capture_output=True)
        return "later"
    subprocess.run(["systemctl", "restart", "--no-block", "osyr-llama.service"], capture_output=True)
    return "restarted"


# --- Commands ------------------------------------------------------------------------------

def apply(args):
    if os.geteuid() != 0 and "OSYR_POWER_RUN" not in os.environ:
        return fail("NEEDS_ROOT", "Run: sudo osyr sys power apply", text="Needs administrator rights.")
    cfg = config()
    if cfg["ENABLED"] != "yes":
        return Result(True, "POWER_DISABLED", text="Automatic power profile disabled in " + CONF)
    profile = args.profile if getattr(args, "profile", None) in ("battery", "ac") else \
        ("ac" if on_ac() else "battery")
    st = load_state()
    if st.get("profile") == profile and not getattr(args, "force", False):
        return Result(True, "OK", st, text=f"Already on the {profile} profile.")
    first = "profile" not in st
    st["profile"] = profile
    done = {"profile": profile, "epp": set_epp(profile)}
    done["brightness"] = set_brightness(profile, st, cfg)
    done["llama"], done["llama_threads"] = set_llama(profile, cfg)
    save_state(st)
    if not first:  # no notice at boot: nothing has changed for the user
        what = []
        if done["epp"]:
            what.append("CPU " + ("power saving" if profile == "battery" else "full speed"))
        if done["brightness"]:
            what.append(f'brightness {done["brightness"]}%')
        if done["llama"] in ("restarted", "later"):
            what.append("AI with " + (f'{done["llama_threads"]} threads' if done["llama_threads"] else "all threads")
                        + (" (reloading)" if done["llama"] == "restarted" else " (after this answer)"))
        notify.send_to_user("On battery: saving power" if profile == "battery" else "Plugged in: full power",
                            ", ".join(what) or "")
    return Result(True, "OK", done, text=f"{profile} profile: " + json.dumps(done))


def llama_restart(args):
    """systemd-run retry: restarts the model if it is now idle."""
    r = restart_llama_when_idle()
    return Result(True, "OK", {"llama": r}, text=f"llama: {r}")


NO_BATTERY_HINT = ("This computer has no battery: tell the user plainly there is no battery (so no charge to give) "
                   "and that it runs on mains power.")


def battery():
    """The charge of the (first) battery: {"percent", "status"}; None on a machine without one."""
    for b in sorted(glob.glob(os.path.join(SYSFS, "class", "power_supply", "BAT*"))):
        cap = _read(os.path.join(b, "capacity"))
        if cap and cap.strip().isdigit():
            return {"percent": int(cap), "status": (_read(os.path.join(b, "status")) or "").strip() or None}
    return None


def show(args):
    st = load_state()
    data = {"on_ac": on_ac(), "profile": st.get("profile"), "config": config(),
            "llama_override": _read(LLAMA_OVERRIDE)}
    epp = _read(os.path.join(SYSFS, "devices", "system", "cpu", "cpufreq", "policy0",
                             "energy_performance_preference"))
    data["epp"] = epp
    data["battery"] = battery()
    b = data["battery"]
    # A computer without a battery says so in a field of its own and a hint: with only "battery": null the
    # small model answered "the level isn't shown" (10 Dec 2026, the owner's laptop, whose battery is out)
    data["has_battery"] = b is not None
    text = (f'{"Plugged in" if data["on_ac"] else "On battery"}'
            + ((f'; battery {b["percent"]}%' + (f' ({b["status"].lower()})' if b.get("status") else ""))
               if b else "; this computer has no battery")
            + f'; profile {data["profile"] or "not applied"}'
            + (f"; CPU preference {epp}" if epp else ""))
    hint = None if b else NO_BATTERY_HINT
    return Result(True, "OK", data, hint, text=text)


def register(s):
    p = s.add_parser("power", help="automatic power profile (battery / plugged in)")
    ps = p.add_subparsers(dest="power_action")
    p.set_defaults(func=show)
    # 10 Dec 2026, the owner's laptop: the model called 'osyr sys power battery' for the battery level
    p.usage_hint = ("'osyr sys power' with no words shows the battery and the power (plugged in or not); "
                    "'apply' is only for the administrator to change the profile; 'limit' shows the processor's power limit")
    a = ps.add_parser("apply", help="apply the profile for the current power source (root)")
    a.add_argument("--profile", choices=("auto", "battery", "ac"), default="auto")
    a.add_argument("--force", action="store_true", help="apply even if it did not change")
    a.set_defaults(func=apply)
    ps.add_parser("llama-restart", help=argparse.SUPPRESS).set_defaults(func=llama_restart)
    # The processor's sustained power limit (v0.73.0, powerlimit.py): shown by anyone, changed by an administrator
    from . import powerlimit
    lim = ps.add_parser("limit", help="the processor's sustained power limit: show, set <watts>, or default (administrator)")
    lim.add_argument("value", nargs="?", metavar="WATTS|default", help="whole watts, or default for the firmware's own")
    lim.set_defaults(func=powerlimit.limit)
    la = ps.add_parser("limit-apply", help=argparse.SUPPRESS)   # the root unit and the settings helper
    la.add_argument("--set", metavar="WATTS|default")
    la.set_defaults(func=powerlimit.apply)
