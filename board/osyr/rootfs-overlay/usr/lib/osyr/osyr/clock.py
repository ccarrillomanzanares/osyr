"""osyr sys time — the date and time, the time zone, and whether the clock is set from the Internet.

osyr sys time                 the local time, the zone and the clock's sync (read only)
osyr sys time zones [words]   the zones of the image's tzdata whose name or country has the words (English)
osyr sys time zone [name]     show it, or set it: Area/City, or a city alone when only one zone fits

Setting it needs root: the helper /usr/lib/osyr/osyr-settings-root, with sudo and no password, for this
form alone (/etc/sudoers.d/zz-osyr-settings). The image has no timedated: when timedatectl answers (the bench's
pretend system) it is asked for the clock's sync; the zone is always the /etc/localtime link when it is a zone of
the tzdata (timedated keeps the zone it read at its start); without timedated, systemd-timesyncd is read directly.
"""
import os
import re
import subprocess
import time
import unicodedata

from .result import Result, fail

ZONEINFO = os.environ.get("OSYR_ZONEINFO", "/usr/share/zoneinfo")
LOCALTIME = os.environ.get("OSYR_LOCALTIME", "/etc/localtime")
SYNCED = "/run/systemd/timesync/synchronized"
LIST_MAX = 40


def fold(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[\s_]+", " ", s).strip()


def run(*args):
    try:
        p = subprocess.run(list(args), capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        return p.returncode, p.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""


def zones():
    """[(zone, country name)] from zone.tab, with UTC; the names of the files when there is no table."""
    countries, out = {}, []
    try:
        for line in open(os.path.join(ZONEINFO, "iso3166.tab"), encoding="utf-8"):
            if not line.startswith("#") and "\t" in line:
                c, name = line.rstrip("\n").split("\t", 1)
                countries[c] = name
        for line in open(os.path.join(ZONEINFO, "zone.tab"), encoding="utf-8"):
            if not line.startswith("#"):
                w = line.rstrip("\n").split("\t")
                if len(w) >= 3:
                    out.append((w[2], countries.get(w[0], "")))
    except OSError:
        for base, _, files in os.walk(ZONEINFO):
            for f in files:
                rel = os.path.relpath(os.path.join(base, f), ZONEINFO)
                if rel[0].isupper() and "/" in rel and not rel.startswith(("posix", "right", "Etc")):
                    out.append((rel, ""))
    return sorted(set(out)) + [("UTC", "")]


def link_zone():
    """The zone /etc/localtime points to (Area/City), or None: not a link, or it leaves the tzdata, or no such zone.
    The link is what the root helper writes and so the truth; timedated keeps the zone it read at its start."""
    try:
        target = os.readlink(LOCALTIME)
    except OSError:
        return None
    path = os.path.normpath(os.path.join(os.path.dirname(LOCALTIME), target))
    for base in {os.path.normpath(ZONEINFO), os.path.realpath(ZONEINFO)}:
        if path.startswith(base + os.sep):
            zone = path[len(base) + 1:]
            real = os.path.realpath(os.path.join(base, zone))   # (a link inside the tree that leaves it is no zone)
            if os.path.isfile(real) and real.startswith(os.path.realpath(base) + os.sep):
                return zone
    return None


def zone_now():
    zone = link_zone()
    rc, out = run("timedatectl", "show", "-p", "Timezone", "-p", "NTP", "-p", "NTPSynchronized")
    if rc == 0 and "Timezone=" in out:
        p = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
        return zone or p.get("Timezone") or "UTC", p.get("NTP") == "yes", p.get("NTPSynchronized") == "yes"
    if zone is None:
        try:
            real = os.path.realpath(LOCALTIME)
            base = os.path.realpath(ZONEINFO)
            zone = os.path.relpath(real, base) if real.startswith(base + os.sep) else "UTC"
        except OSError:
            zone = "UTC"
    on = run("systemctl", "is-active", "systemd-timesyncd.service")[1] == "active"
    return zone, on, on and os.path.exists(SYNCED)


def show(args):
    if hasattr(time, "tzset"):   # (not on Android: python.org's build has none)
        time.tzset()
    zone, auto, synced = zone_now()
    lt = time.localtime()
    offset = time.strftime("%z", lt)
    data = {"time": time.strftime("%Y-%m-%d %H:%M", lt), "weekday": time.strftime("%A", lt), "zone": zone,
            "utc_offset": f"{offset[:3]}:{offset[3:]}", "automatic": auto, "synchronized": synced}
    sync = ("set automatically from the Internet" + ("" if synced else " (not synchronized yet)") if auto
            else "not set automatically")
    return Result(True, "OK", data, text=f'{data["weekday"]} {data["time"]}, time zone {zone} '
                  f'(UTC{data["utc_offset"]}). The clock is {sync}.')


def matching(words):
    want = fold(" ".join(words))
    return [(z, c) for z, c in zones() if want in fold(z.replace("/", " ")) or (c and want in fold(c))]


def list_zones(args):
    if not args.words:
        regions = sorted({z.split("/")[0] for z, _ in zones()})
        return Result(True, "OK", {"regions": regions, "count": len(zones())},
                      "Give a country or city in English: osyr sys time zones <words>",
                      text="Regions: " + ", ".join(regions))
    found = matching(args.words)
    if not found:
        return fail("TIME_ZONE_NONE", "Try a country or a city in English, e.g. osyr sys time zones mexico",
                    {"words": " ".join(args.words)[:40]}, text="No time zone fits.")
    shown = [{"zone": z, "country": c} for z, c in found[:LIST_MAX]]
    r = Result(True, "OK", {"zones": shown, "more": max(0, len(found) - LIST_MAX)},
               "To change it: osyr sys time zone <Area/City>",
               text="\n".join(f"{z}  {c}".rstrip() for z, c in found[:LIST_MAX]))
    r.trace = f"found={len(found)}"
    return r


def pick(name):
    """(zone, None) or (None, the failure)."""
    name = name.strip()
    all_zones = [z for z, _ in zones()]
    exact = [z for z in all_zones if z.lower() == name.lower()]
    if exact:
        return exact[0], None
    city = [z for z in all_zones if fold(z.rsplit("/", 1)[-1]) == fold(name)]
    if len(city) == 1:
        return city[0], None
    found = city or [z for z, _ in matching([name])]
    if len(found) == 1:
        return found[0], None
    if found:
        return None, fail("TIME_ZONE_AMBIGUOUS", "Say which, with its whole name: osyr sys time zone <Area/City>",
                          {"candidates": found[:LIST_MAX]}, text="More than one zone fits: " + ", ".join(found[:12]))
    return None, fail("TIME_ZONE_UNKNOWN", "Look it up: osyr sys time zones <country or city in English>",
                      {"zone": name[:40]}, text=f"Unknown time zone: {name}")


def set_zone(args):
    if not args.name:
        zone, _, _ = zone_now()
        return Result(True, "OK", {"zone": zone}, text=f"Time zone: {zone}.")
    zone, err = pick(" ".join(args.name))
    if err:
        return err
    from . import idle
    res = idle.run_helper("timezone", zone)
    if not res.get("ok"):
        return fail(res.get("code") or "ADMIN_FAILED", "The time zone could not be changed.",
                    {"error": str(res.get("error") or "")[:200]}, text="Nothing was changed.")
    if hasattr(time, "tzset"):   # (not on Android: python.org's build has none)
        time.tzset()
    try:   # the Agenda's reminder timer is set in UTC from the old zone's wall clock: set again from the new one
        from . import remind
        if remind.agenda_app() is not None or remind.news_app() is not None:
            remind.arm()
    except Exception:  # noqa: BLE001 (the zone is changed; the hourly fallback timer arms it anyway)
        pass
    from . import voice
    voice.refresh_bar()
    now = time.strftime("%H:%M")
    r = Result(True, "OK", {"zone": zone, "time": now}, text=f"Time zone: {zone}. It is {now} there.")
    r.trace = "set"
    return r


def register(s):
    p = s.add_parser("time", help="date and time, the time zone, and whether the clock is set automatically")
    p.set_defaults(func=show)
    ts = p.add_subparsers(dest="time_action")
    z = ts.add_parser("zones", help="the time zones whose name or country has these words (English)")
    z.add_argument("words", nargs="*")
    z.set_defaults(func=list_zones)
    one = ts.add_parser("zone", help="show the time zone, or set it (Area/City, or a city)")
    one.add_argument("name", nargs="*")
    one.set_defaults(func=set_zone)
