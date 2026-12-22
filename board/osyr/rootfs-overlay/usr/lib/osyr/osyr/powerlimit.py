"""The processor's sustained power limit: `osyr sys power limit` (v0.73.0).

Many laptops ship with a lower long-term limit (PL1) than the processor's own specification (a 2019 laptop,
an i5-1035G1: 19 W in the msr interface and 15 W in the mmio one, the lower rules; Intel allows 25 W sustained). The
firmware sets it at every start, so a value changed by hand is lost. This setting is the administrator's choice, kept in a
root-owned file and applied by a root unit (osyr-power-limit.service) at start, on resume from sleep and when the power
source changes:

- Only the long-term constraint (constraint_0, "long_term") of the package domains of /sys/class/powercap, in both
  interfaces when present (intel-rapl:N, the msr one, and intel-rapl-mmio:N). The short-term one is never touched.
  No MSR write, no undervolt, nothing else. A processor without powercap: POWER_LIMIT_UNSUPPORTED, exit 0.
- Bounds, with no invented numbers beyond two safety ones. Floor: FLOOR_W. Ceiling: the processor's own maximum as sysfs
  reports it (constraint_0_max_power_uw of each package domain; the lowest of them); a domain that reports 0 or nothing
  counts as the highest value the firmware itself set (so the setting can never raise above what the firmware allows
  itself), and the ceiling is never below the firmware's own highest value. Some processors report their nominal
  power there (15 W) and not the sustained maximum their maker allows: then the administrator, as root and by hand,
  adds MAX_WATTS=<n> to the config file (it replaces the sysfs maximum, never above HARD_MAX_W). `limit` never writes it.
- Mains only: on battery (power.on_ac) the firmware's values return; plugged in, the chosen limit is applied.
- The firmware's original values are saved once per boot in /run/osyr/power-limit-firmware.json (before the first
  change), so `default` restores them without a restart.
- Who: the config /etc/osyr/power-limit.conf (root, 0644, in a root folder) is written only through
  `osyr-settings-root power-limit` (administrators only, wheel) or by root. The assistant may show it, never change it.

Config: LIMIT_WATTS=<whole number>; optional MAX_WATTS=<whole number>. State: /run/osyr/power-limit-firmware.json.
"""
import argparse
import glob
import json
import os
import re

from . import power, thermal
from .result import Result, fail

FLOOR_W = 5          # a laptop's sustained power below this makes no sense: refused as a typing mistake
HARD_MAX_W = 65      # a safety cap on any ceiling, whatever sysfs or MAX_WATTS say: no laptop package sustains more
WATTS = re.compile(r"([0-9]{1,3})[wW]?")
DOMAIN = re.compile(r"intel-rapl(-mmio)?:[0-9]+")
NUMBER = re.compile(r"[0-9]{1,3}")
UW = 1_000_000
FIRMWARE_FILE = "power-limit-firmware.json"
HONEST = ("More watts only let the processor draw more for long stretches: it runs hotter and the fan louder, and on some "
          "computers (and for the local AI model) it is not faster at all. Say this plainly; do not promise speed.")
CHANGE_HINT = ("Changing it is for an administrator, in a terminal of their own (Super+Return): osyr sys power limit "
               "<watts> to set it (applied by itself at every start, while plugged in) or osyr sys power limit default "
               "to go back to the firmware's. You do not change it: tell the user the command.")


def _int(path):
    v = power._read(path)
    return int(v) if v is not None and v.isdigit() else None


def _root_paths():
    """Test paths only when not root: as root the real ones are the only ones."""
    return os.geteuid() != 0


def conf_path():
    return (_root_paths() and os.environ.get("OSYR_POWER_LIMIT_CONF")) or "/etc/osyr/power-limit.conf"


def read_conf():
    """{"limit_w": int|None, "max_w": int|None, "bad": [words]}: only whole numbers are taken; the rest is ignored."""
    out = {"limit_w": None, "max_w": None, "bad": []}
    for line in (power._read(conf_path()) or "").splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" not in line:
            continue
        k, v = (x.strip().strip('"') for x in line.split("=", 1))
        key = {"LIMIT_WATTS": "limit_w", "MAX_WATTS": "max_w"}.get(k)
        if key is None:
            continue
        if NUMBER.fullmatch(v) and int(v) > 0:
            out[key] = int(v)
        else:
            out["bad"].append(k)
    return out


def write_conf(limit_w, max_w):
    """Whole file, atomically, 0644 (the folder is root's). limit_w None = the firmware's (no line)."""
    path = conf_path()
    text = ("# OSYR: the processor's sustained power limit (osyr sys power limit). Written by the administrator's command;\n"
            "# applied at start, on resume and while plugged in (osyr-power-limit.service). Delete the line to go back.\n"
            + (f"LIMIT_WATTS={limit_w}\n" if limit_w else "")
            + ("# set by hand as root: the processor's sustained maximum, when sysfs reports less\n"
               f"MAX_WATTS={max_w}\n" if max_w else ""))
    tmp = path + ".tmp"
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    if os.path.lexists(tmp):
        os.unlink(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def domains():
    """The package domains' long-term constraints, both interfaces: [{"id", "interface", "path", "limit_uw", "max_uw"}]."""
    found = []
    for d in sorted(glob.glob(os.path.join(power.SYSFS, "class", "powercap", "intel-rapl*:*"))):
        name = os.path.basename(d)
        if not DOMAIN.fullmatch(name) or not (power._read(os.path.join(d, "name")) or "").startswith("package"):
            continue
        if power._read(os.path.join(d, "constraint_0_name")) != "long_term":
            continue
        limit = _int(os.path.join(d, "constraint_0_power_limit_uw"))
        if limit is None:
            continue
        found.append({"id": name, "interface": "mmio" if "mmio" in name else "msr", "path": d, "limit_uw": limit,
                      "max_uw": _int(os.path.join(d, "constraint_0_max_power_uw")) or 0})
    return found


def firmware_path():
    return os.path.join(power.RUN, FIRMWARE_FILE)


def load_firmware():
    try:
        with open(firmware_path()) as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v > 0} \
        if isinstance(d, dict) else {}


def save_firmware(doms, write):
    """The firmware's values, once per boot: what is saved stays; a domain not saved yet is added (when `write`)."""
    fw = load_firmware()
    new = {d["id"]: d["limit_uw"] for d in doms if d["id"] not in fw and d["limit_uw"] > 0}
    if new and write:
        fw.update(new)
        os.makedirs(power.RUN, exist_ok=True)
        tmp = firmware_path() + ".tmp"
        with open(tmp, "w") as f:
            json.dump(fw, f)
        os.replace(tmp, firmware_path())
    elif new:
        fw.update(new)   # (not saved: only shown; the values seen now)
    return fw


def bounds(doms, fw, max_w=None):
    """(floor_w, ceiling_w, source): see the module's text. source: administrator, processor or firmware."""
    fwmax = max([fw.get(d["id"], d["limit_uw"]) for d in doms] or [0])
    if max_w:
        ceiling, source = min(max_w, HARD_MAX_W) * UW, "administrator"
    else:
        reported = [d["max_uw"] for d in doms if d["max_uw"] > 0]
        ceiling = min([d["max_uw"] if d["max_uw"] > 0 else fwmax for d in doms] or [0])
        source = "processor" if reported else "firmware"
    ceiling = min(max(ceiling, fwmax), HARD_MAX_W * UW)
    return FLOOR_W, ceiling // UW, source


def parse(value):
    """whole watts, 0 for 'default', or None for anything else (a word the model or a person made up is only data)."""
    v = value or ""   # (no stripping: "25\n" is not a number of watts)
    if v.lower() == "default":
        return 0
    m = WATTS.fullmatch(v)
    return int(m.group(1)) if m else None


def _out_of_range(w, floor, ceiling, source):
    where = {"processor": "the processor's own maximum", "firmware": "what the firmware itself allows",
             "administrator": "the maximum the administrator set (MAX_WATTS)"}[source]
    return fail("POWER_LIMIT_OUT_OF_RANGE",
                f"{w} W is outside the allowed {floor}-{ceiling} W ({where}). Nothing was changed.",
                {"min_w": floor, "max_w": ceiling, "source": source},
                text=f"Not changed: {w} W is outside {floor}-{ceiling} W ({where}).")


def _unsupported():
    return Result(True, "POWER_LIMIT_UNSUPPORTED", {"supported": False},
                  "This processor has no power limit that OSYR can set (no powercap): nothing to change.",
                  text="This computer has no processor power limit that OSYR can set (no powercap).")


def _set_all(doms, targets):
    """Writes the long-term limit of each domain that differs; returns (changed, failed ids)."""
    changed, failed = 0, []
    for d in doms:
        want = targets[d["id"]]
        if d["limit_uw"] == want:
            continue
        path = os.path.join(d["path"], "constraint_0_power_limit_uw")
        if power._write(path, str(want)) and _int(path) == want:
            changed += 1
        else:
            failed.append(d["id"])
    return changed, failed


# --- root side: the unit and the helper -------------------------------------------------------

def apply(args):
    """osyr sys power limit-apply [--set WATTS|default]: root. Without --set, what the config says now."""
    if os.geteuid() != 0 and "OSYR_POWER_RUN" not in os.environ:
        return fail("NEEDS_ROOT", "Run: sudo osyr sys power limit-apply", text="Needs administrator rights.")
    doms = domains()
    if not doms:
        return _unsupported()
    fw = save_firmware(doms, write=True)
    cfg = read_conf()
    setting = getattr(args, "set", None)
    if setting is not None:
        w = parse(setting)
        if w is None:
            return fail("POWER_LIMIT_BAD_VALUE", "Give whole watts (for example 25) or default.",
                        text="Not a number of watts.")
        if w:
            floor, ceiling, source = bounds(doms, fw, cfg["max_w"])
            if not floor <= w <= ceiling:
                return _out_of_range(w, floor, ceiling, source)
        try:
            write_conf(w or None, cfg["max_w"])
        except OSError as e:
            return fail("POWER_LIMIT_WRITE_FAILED", f"The setting could not be saved ({e.strerror or type(e).__name__}).",
                        text="Not saved.")
        cfg = read_conf()
    want_w, ac = cfg["limit_w"], power.on_ac()
    floor, ceiling, source = bounds(doms, fw, cfg["max_w"])
    problem = None
    if want_w and not floor <= want_w <= ceiling:   # (a file edited by hand: back to the firmware's, and said)
        problem, want_w = f"{want_w} W in the config is outside {floor}-{ceiling} W", None
    raised = bool(want_w and ac)
    targets = {d["id"]: want_w * UW if raised else fw.get(d["id"], d["limit_uw"]) for d in doms}
    changed, failed = _set_all(doms, targets)
    state = "raised" if raised else "firmware"
    data = {"state": state, "watts": want_w, "on_ac": ac, "changed": changed, "domains": len(doms)}
    if failed:
        return Result(False, "POWER_LIMIT_WRITE_FAILED", dict(data, failed=failed),
                      "The kernel refused the value for " + ", ".join(failed) + "; the firmware limits may still apply.",
                      text="Power limit: the kernel refused it for " + ", ".join(failed))
    if problem:
        return Result(False, "POWER_LIMIT_OUT_OF_RANGE", data, problem + "; the firmware's limit is back in force.",
                      text="Power limit: " + problem)
    if setting is not None and want_w and not ac:
        text = f"Saved: {want_w} W while plugged in (on battery the firmware's limit stays)."
    elif setting is not None and not want_w:
        text = "Back to the firmware's own limit."
    elif raised:
        text = f"Power limit {want_w} W (plugged in)."
    else:
        text = "Power limit: the firmware's own" + (" (on battery)." if want_w else ".")
    return Result(True, "OK", data, text=text)


# --- the person's side --------------------------------------------------------------------------

def _watts(uw):
    return round(uw / UW, 1) if uw % UW else uw // UW


def show():
    doms = domains()
    if not doms:
        return _unsupported()
    fw = save_firmware(doms, write=False)
    cfg = read_conf()
    floor, ceiling, source = bounds(doms, fw, cfg["max_w"])
    temp, _, _ = thermal.cpu_temp()
    throttle = thermal.throttle_count()
    ac = power.on_ac()
    rows = [{"id": d["id"], "interface": d["interface"], "firmware_w": _watts(fw.get(d["id"], d["limit_uw"])),
             "current_w": _watts(d["limit_uw"]),
             "processor_max_w": _watts(d["max_uw"]) if d["max_uw"] else None} for d in doms]
    cur = min(d["limit_uw"] for d in doms)
    data = {"supported": True, "domains": rows, "chosen_w": cfg["limit_w"], "on_ac": ac,
            "raised_now": bool(cfg["limit_w"] and ac and cur == cfg["limit_w"] * UW),
            "allowed": {"min_w": floor, "max_w": ceiling, "source": source},
            "package_temp_c": round(temp) if temp is not None else None, "throttle_count": throttle,
            "config_ignored": cfg["bad"] or None}
    fwtxt = "/".join(str(r["firmware_w"]) for r in rows)
    text = (f"Processor power limit: {'/'.join(str(r['current_w']) for r in rows)} W now (firmware {fwtxt} W); "
            + (f"chosen {cfg['limit_w']} W while plugged in" if cfg["limit_w"] else "no limit chosen (the firmware's)")
            + f"; {'plugged in' if ac else 'on battery'}; allowed {floor}-{ceiling} W"
            + (f"; package {round(temp)} C" if temp is not None else "")
            + (f"; throttled {throttle} times since start" if throttle is not None else "")
            + ".\nMore watts may only mean more heat: on some computers the processor is not faster.")
    return Result(True, "OK", data, HONEST + " " + CHANGE_HINT, text=text)


def limit(args):
    """osyr sys power limit [WATTS|default]: shows; changing is an administrator's, never the assistant's."""
    value = getattr(args, "value", None)
    if value is None:
        return show()
    if os.environ.get("OSYR_CHAT_SESSION") or getattr(args, "json", False):
        return fail("USER_ONLY", "Only the user changes the processor's power limit, in a terminal of their own "
                    "(Super+Return): osyr sys power limit " + "<watts>|default" + ". Tell them the command; do not try "
                    "another way. " + HONEST, text="Not changed: the power limit is changed by the user in a terminal.")
    w = parse(value)
    if w is None:
        return fail("POWER_LIMIT_BAD_VALUE", "Give whole watts, for example: osyr sys power limit 25 (or default).",
                    {"given": value[:20]}, text="Not a number of watts: give for example 25, or default.")
    word = str(w) if w else "default"
    if os.geteuid() == 0:
        return apply(argparse.Namespace(set=word))
    from . import slow
    res = slow.helper("power-limit", word)
    code = res.get("code")
    if res.get("ok"):
        return Result(True, "OK", {k: v for k, v in res.items() if k != "ok"},
                      text=res.get("message") or ("Back to the firmware's own limit." if not w else f"Power limit set to {w} W."))
    if code == "ADMIN_ONLY":
        return fail("ADMIN_ONLY", "Only an administrator changes the processor's power limit.",
                    text="Only an administrator can change this.")
    if code in ("POWER_LIMIT_OUT_OF_RANGE", "POWER_LIMIT_BAD_VALUE", "POWER_LIMIT_WRITE_FAILED", "POWER_LIMIT_UNSUPPORTED"):
        return fail(code, res.get("error"), {k: v for k, v in res.items() if k not in ("ok", "code", "error")},
                    text=res.get("error"))
    return fail("POWER_LIMIT_NOT_ALLOWED", "Only an administrator can change it (this account was not allowed).",
                {"code": code}, text="Not changed: only an administrator can change the power limit.")
