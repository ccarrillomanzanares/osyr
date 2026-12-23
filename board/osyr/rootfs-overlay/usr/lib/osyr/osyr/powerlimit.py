"""The processor's sustained power limit: `osyr sys power limit` (v0.73.0).

Many laptops ship with a lower long-term limit (PL1) than the processor's own specification (a 2019 laptop,
an i5-1035G1: 19 W in the msr interface and 15 W in the mmio one, the lower rules; Intel allows 25 W sustained). The
firmware sets it at every start, so a value changed by hand is lost. This setting is the administrator's choice, kept in a
root-owned file and applied by a root unit (osyr-power-limit.service) at start, on resume from sleep and when the power
source changes:

- Only the long-term constraint (constraint_0, "long_term") of the package domains of /sys/class/powercap, in both
  interfaces when present (intel-rapl:N, the msr one, and intel-rapl-mmio:N). The short-term one is never touched.
  No MSR write, no undervolt, nothing else. A processor without powercap: POWER_LIMIT_UNSUPPORTED, exit 0.
- Bounds: floor FLOOR_W (5 W, a typing mistake below it). Ceiling: twice the highest of the firmware's own long-term
  value and the processor's maximum as sysfs reports it (constraint_0_max_power_uw; 0 or absent counts as nothing),
  capped at HARD_MAX_W (65 W: no laptop package sustains more). Why twice: the sysfs maximum is often only the nominal
  power (15 W on a processor Intel allows 25 W sustained, config TDP-up), so it cannot be the limit, but a typing mistake
  (250) must not get through. Any value inside is accepted from an administrator with no extra step. The processor's
  own thermal protection stays in charge; nothing else is touched.
- Mains only: plugged in (power.on_ac) the chosen limit is applied; on battery, or after `default`, the values that were
  there just before OSYR's own raise are written back. Nothing else is ever written: with no limit chosen, or when
  OSYR raised nothing this boot, the unit only reads and exits (a firmware or embedded controller that lowers the
  limit by itself on battery is left alone). The state also keeps what OSYR wrote per domain: the values are written
  back only where the domain still holds exactly that; if the firmware or the embedded controller changed it since
  (it lowers the limit on unplugging), nothing is written there and the mark is dropped.
- The mark of OSYR's raise is /run/osyr/power-limit-state.json: per domain, the value read just before the first raise
  of this boot. Restoring uses it and clears it, so `default` needs no restart. A problem (a locked register, a config
  outside the bounds) is recorded there once per boot: the repeats of the same problem exit 0 quietly.
- Who: the config /etc/osyr/power-limit.conf (root, 0644, in a root folder) is written only through
  `osyr-settings-root power-limit` (administrators only, wheel) or by root. The assistant may change it after the person's yes (the chat's usual question), through the same path.

Config: LIMIT_WATTS=<whole number>. State: /run/osyr/power-limit-state.json.
"""
import argparse
import glob
import json
import os
import re

from . import power, thermal
from .result import Result, fail

FLOOR_W = 5          # a laptop's sustained power below this makes no sense: refused as a typing mistake
HARD_MAX_W = 65      # a safety cap on any ceiling: no laptop package sustains more
WATTS = re.compile(r"([0-9]{1,3})[wW]?")
DOMAIN = re.compile(r"intel-rapl(-mmio)?:[0-9]+")
NUMBER = re.compile(r"[0-9]{1,3}")
UW = 1_000_000
STATE_FILE = "power-limit-state.json"
CHANGE_HINT = ("Changing it is for an administrator: osyr sys power limit <watts> (applied by itself at every start, while "
               "plugged in) or osyr sys power limit default for the firmware's own. Ask the user first, as for any change.")


def _int(path):
    v = power._read(path)
    return int(v) if v is not None and v.isdigit() else None


def _root_paths():
    """Test paths only when not root: as root the real ones are the only ones."""
    return os.geteuid() != 0


def conf_path():
    return (_root_paths() and os.environ.get("OSYR_POWER_LIMIT_CONF")) or "/etc/osyr/power-limit.conf"


def read_conf():
    """{"limit_w": int|None, "bad": [words]}: only whole numbers are taken; the rest is ignored."""
    out = {"limit_w": None, "bad": []}
    for line in (power._read(conf_path()) or "").splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" not in line:
            continue
        k, v = (x.strip().strip('"') for x in line.split("=", 1))
        key = {"LIMIT_WATTS": "limit_w"}.get(k)
        if key is None:
            continue
        if NUMBER.fullmatch(v) and int(v) > 0:
            out[key] = int(v)
        else:
            out["bad"].append(k)
    return out


def write_conf(limit_w):
    """Whole file, atomically, 0644 (the folder is root's). limit_w None = the firmware's (no line)."""
    path = conf_path()
    text = ("# OSYR: the processor's sustained power limit (osyr sys power limit). Written by the administrator's command;\n"
            "# applied at start, on resume and while plugged in (osyr-power-limit.service). Delete the line to go back.\n"
            + (f"LIMIT_WATTS={limit_w}\n" if limit_w else "")
            )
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


def state_path():
    return os.path.join(power.RUN, STATE_FILE)


def load_state():
    """{"before": {domain id: µW read just before OSYR's raise}, "wrote": {domain id: µW OSYR wrote there},
    "problem": key|None} (a bad file is no state)."""
    try:
        with open(state_path()) as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    before = d.get("before") if isinstance(d.get("before"), dict) else {}
    wrote = d.get("wrote") if isinstance(d.get("wrote"), dict) else {}

    def clean(m):
        return {k: v for k, v in m.items() if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v > 0}
    return {"before": clean(before), "wrote": clean(wrote),
            "problem": d.get("problem") if isinstance(d.get("problem"), str) else None}


def save_state(st):
    if not st["before"] and not st["problem"]:
        try:
            os.unlink(state_path())
        except OSError:
            pass
        return
    os.makedirs(power.RUN, exist_ok=True)
    tmp = state_path() + ".tmp"
    with open(tmp, "w") as f:
        json.dump(st, f)
    os.replace(tmp, state_path())


def firmware_of(doms, st):
    """The values the firmware had: before OSYR's raise where it raised, else what is there now."""
    return {d["id"]: st["before"].get(d["id"], d["limit_uw"]) for d in doms}


def bounds(doms, fw):
    """(floor_w, ceiling_w): see the module's text."""
    top = max([fw.get(d["id"], d["limit_uw"]) for d in doms] + [d["max_uw"] for d in doms] or [0])
    return FLOOR_W, min(2 * top, HARD_MAX_W * UW) // UW


def parse(value):
    """whole watts, 0 for 'default', or None for anything else (a word the model or a person made up is only data)."""
    v = value or ""   # (no stripping: "25\n" is not a number of watts)
    if v.lower() == "default":
        return 0
    m = WATTS.fullmatch(v)
    return int(m.group(1)) or None if m else None    # ("0", "00", "0w" are not "default")


def _out_of_range(w, floor, ceiling):
    return fail("POWER_LIMIT_OUT_OF_RANGE", f"{w} W is outside the allowed {floor}-{ceiling} W. Nothing was changed.",
                {"min_w": floor, "max_w": ceiling}, text=f"Not changed: {w} W is outside {floor}-{ceiling} W.")


def _unsupported():
    msg = "This computer has no processor power limit that OSYR can set (no powercap): nothing was changed."
    return Result(True, "POWER_LIMIT_UNSUPPORTED", {"supported": False, "message": msg}, msg, text=msg)


def _set_all(doms, targets):
    """Writes the long-term limit of each domain that differs; returns (ids changed, ids that refused)."""
    changed, failed = [], []
    for d in doms:
        want = targets[d["id"]]
        if d["limit_uw"] == want:
            continue
        path = os.path.join(d["path"], "constraint_0_power_limit_uw")
        if power._write(path, str(want)) and _int(path) == want:
            changed.append(d["id"])
        else:
            failed.append(d["id"])
    return changed, failed


def _problem(st, key, data, code, text, interactive):
    """A failure: said in full the first time this boot (or when asked by hand), then quietly with exit 0."""
    repeat = st["problem"] == key and not interactive
    if not repeat:
        st["problem"] = key
        save_state(st)
    return Result(repeat, code, data, text, text=text)


# --- root side: the unit and the helper -------------------------------------------------------

def apply(args):
    """osyr sys power limit-apply [--set WATTS|default]: root. Without --set, what the config says now."""
    if os.geteuid() != 0 and "OSYR_POWER_RUN" not in os.environ:
        return fail("NEEDS_ROOT", "Run: sudo osyr sys power limit-apply", text="Needs administrator rights.")
    doms = domains()
    st = load_state()
    fw = firmware_of(doms, st)
    floor, ceiling = bounds(doms, fw)
    if not doms or ceiling < floor:
        return _unsupported()
    cfg = read_conf()
    setting = getattr(args, "set", None)
    if setting is not None:
        w = parse(setting)
        if w is None:
            return fail("POWER_LIMIT_BAD_VALUE", "Give whole watts (for example 25) or default.",
                        text="Not a number of watts.")
        if w and not floor <= w <= ceiling:
            return _out_of_range(w, floor, ceiling)
        try:
            write_conf(w or None)
        except OSError as e:
            return fail("POWER_LIMIT_WRITE_FAILED", f"The setting could not be saved ({e.strerror or type(e).__name__}).",
                        text="Not saved.")
        cfg = read_conf()
    want_w, ac = cfg["limit_w"], power.on_ac()
    bad_config = bool(want_w and not floor <= want_w <= ceiling)   # (a file edited by hand: not applied, and said)
    raise_it = bool(want_w and ac and not bad_config)
    if raise_it:
        mine = [d for d in doms]
        targets = {d["id"]: want_w * UW for d in mine}
    else:   # back to what was there before OSYR's raise, only where it raised and the value is still the one OSYR wrote
        marked = [d for d in doms if d["id"] in st["before"]]
        for d in marked:   # (the firmware or the embedded controller changed it since: not ours to write over; the mark goes)
            if st["wrote"].get(d["id"]) != d["limit_uw"]:
                st["before"].pop(d["id"], None)
                st["wrote"].pop(d["id"], None)
        mine = [d for d in marked if d["id"] in st["before"]]
        targets = {d["id"]: st["before"][d["id"]] for d in mine}
    first = {d["id"]: d["limit_uw"] for d in mine if d["id"] not in st["before"] and d["limit_uw"] != targets[d["id"]]}
    changed, failed = _set_all(mine, targets)
    if raise_it:
        st["before"].update({i: v for i, v in first.items() if i in changed})
        for d in mine:   # what OSYR wrote per domain (only domains with a "before" mark: one found already equal to the choice has none and is not recorded)
            if d["id"] not in failed and d["id"] in st["before"]:
                st["wrote"][d["id"]] = targets[d["id"]]
    else:
        for d in mine:
            if d["id"] not in failed:
                st["before"].pop(d["id"], None)
                st["wrote"].pop(d["id"], None)
    data = {"state": "raised" if raise_it else "firmware", "watts": want_w, "on_ac": ac, "changed": len(changed),
            "domains": len(doms)}
    interactive = setting is not None
    if failed:
        msg = "The kernel refused the value for " + ", ".join(failed) + " (a locked register?); the firmware limits may still apply."
        save_state(st)
        return _problem(st, "write:" + ",".join(failed), dict(data, failed=failed, message=msg), "POWER_LIMIT_WRITE_FAILED",
                        msg, interactive)
    if bad_config:
        msg = f"{want_w} W in the config is outside {floor}-{ceiling} W: not applied."
        save_state(st)
        return _problem(st, f"config:{want_w}", dict(data, message=msg), "POWER_LIMIT_OUT_OF_RANGE", msg, interactive)
    st["problem"] = None
    save_state(st)
    if setting is not None and want_w and not ac:
        text = f"Saved: {want_w} W. It applies when plugged in (on battery the firmware's limit stays)."
    elif setting is not None and not want_w:
        text = "Back to the firmware's own limit."
    elif raise_it:
        text = f"Power limit {want_w} W (plugged in)."
    else:
        text = "Power limit: nothing to change" + (" (on battery)." if want_w else ".")
    data["message"] = text
    return Result(True, "OK", data, text, text=text)


# --- the person's side --------------------------------------------------------------------------

def _watts(uw):
    return round(uw / UW, 1) if uw % UW else uw // UW


def show():
    doms = domains()
    if not doms:
        return _unsupported()
    st = load_state()
    fw = firmware_of(doms, st)
    cfg = read_conf()
    floor, ceiling = bounds(doms, fw)
    if ceiling < floor:
        return _unsupported()
    temp, _, _ = thermal.cpu_temp()
    throttle = thermal.throttle_count()
    ac = power.on_ac()
    rows = [{"id": d["id"], "interface": d["interface"], "firmware_w": _watts(fw.get(d["id"], d["limit_uw"])),
             "current_w": _watts(d["limit_uw"]),
             "processor_max_w": _watts(d["max_uw"]) if d["max_uw"] else None} for d in doms]
    cur = min(d["limit_uw"] for d in doms)
    data = {"supported": True, "domains": rows, "chosen_w": cfg["limit_w"], "on_ac": ac,
            "raised_now": bool(st["before"]),
            "allowed": {"min_w": floor, "max_w": ceiling},
            "package_temp_c": round(temp) if temp is not None else None, "throttle_count": throttle,
            "config_ignored": cfg["bad"] or None}
    fwtxt = "/".join(str(r["firmware_w"]) for r in rows)
    text = (f"Processor power limit: {'/'.join(str(r['current_w']) for r in rows)} W now (firmware {fwtxt} W); "
            + (f"chosen {cfg['limit_w']} W while plugged in" if cfg["limit_w"] else "no limit chosen (the firmware's)")
            + f"; {'plugged in' if ac else 'on battery'}; allowed {floor}-{ceiling} W"
            + (f"; package {round(temp)} C" if temp is not None else "")
            + (f"; throttled {throttle} times since start" if throttle is not None else "")
            + ".")
    return Result(True, "OK", data, CHANGE_HINT, text=text)


def limit(args):
    """osyr sys power limit [WATTS|default]: shows; changing is an administrator's (the assistant asks the person first)."""
    value = getattr(args, "value", None)
    if value is None:
        return show()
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
        msg = res.get("message")   # the truth of this case: raised now, saved for the mains, or no such limit here
        return Result(True, code or "OK", {k: v for k, v in res.items() if k not in ("ok", "code")}, msg, text=msg)
    if code == "ADMIN_ONLY":
        return fail("ADMIN_ONLY", "Only an administrator changes the processor's power limit.",
                    text="Only an administrator can change this.")
    if code in ("POWER_LIMIT_OUT_OF_RANGE", "POWER_LIMIT_BAD_VALUE", "POWER_LIMIT_WRITE_FAILED", "POWER_LIMIT_UNSUPPORTED"):
        return fail(code, res.get("error"), {k: v for k, v in res.items() if k not in ("ok", "code", "error")},
                    text=res.get("error"))
    return fail("POWER_LIMIT_NOT_ALLOWED", "Only an administrator can change it (this account was not allowed).",
                {"code": code}, text="Not changed: only an administrator can change the power limit.")
