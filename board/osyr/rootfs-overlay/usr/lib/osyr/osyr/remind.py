"""osyr remind — reminders and alarms: on-screen and spoken notice.

Each reminder is a systemd user timer (systemd-run) with an absolute time, and
is recorded in ~/.local/share/osyr/reminders.json. systemd-run timers do not
survive a restart: on entering the session, 'osyr remind restore' (sway)
creates them again, and those that fell due while the computer was off fire
then, marked as missed.

The News application's daily briefing and alerts ride on the same timer
(news_tick): News decides itself when one is due (its time today, also after the
computer was off or asleep then, the same day only; the alerts at most every 45
minutes) and gives the notices; they are shown, never spoken.

The Agenda's reminders (the alarms of its events, ~/Calendar/agenda.ics) are told
the same way: 'osyr remind restore' arms a user timer for the next due reminder (and a path unit that
re-arms it when the agenda changes) that runs
'osyr remind agenda', which asks the Agenda application which ones fall in the
minutes since the last time. The agenda can change in any way (the agent, another
program, a copy from a phone): the path unit sees the file change and arms the timer again.

When (what the user or the agent writes):
  10m, 2h, 1h30m, 45s        after that much time
  "in 10 minutes", "en 10 minutos"
  18:30                      today at that time (tomorrow if it has passed)
  "tomorrow 9:00", "mañana 9:00"
  "2026-10-30 09:00"
"""
import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

from . import ownfolders
from . import files, notify, voice
from .result import Result, fail

DATA = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
                    "osyr", "reminders.json")
UNITS = {"s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1, "segundo": 1, "segundos": 1,
         "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60, "minuto": 60, "minutos": 60,
         "h": 3600, "hour": 3600, "hours": 3600, "hora": 3600, "horas": 3600,
         "d": 86400, "day": 86400, "days": 86400, "dia": 86400, "día": 86400, "dias": 86400, "días": 86400}
FMT = "%Y-%m-%d %H:%M:%S"


def parse_when(text, now=None):
    """Absolute date and time, or ValueError with a message for the model."""
    now = now or datetime.now().replace(microsecond=0)
    t = text.strip().lower()
    t = re.sub(r"^(in|en|dentro de)\s+", "", t)
    t = re.sub(r"^(at|a las|a la)\s+", "", t)
    # Durations: 10m, 1h30m, "10 minutes", "1 hora y 20 minutos"
    parts = re.findall(r"(\d+)\s*([a-zíá]+)", t)
    if parts and re.fullmatch(r"(\s*(y|and|,)?\s*\d+\s*[a-zíá]+)+\s*", t):
        secs = 0
        for n, unit in parts:
            if unit not in UNITS:
                break
            secs += int(n) * UNITS[unit]
        else:
            if secs <= 0:
                raise ValueError("the time must be in the future")
            return now + timedelta(seconds=secs)
    day = now.date()
    m = re.fullmatch(r"(tomorrow|mañana)\s+(\d{1,2})[:.h](\d{2})", t)
    if m:
        day, hh, mm = day + timedelta(days=1), int(m.group(2)), int(m.group(3))
        return datetime.combine(day, datetime.min.time()).replace(hour=hh, minute=mm)
    m = re.fullmatch(r"(\d{1,2})[:.h](\d{2})", t)
    if m:
        when = now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0)
        return when if when > now else when + timedelta(days=1)
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            when = datetime.strptime(text.strip(), fmt)
        except ValueError:
            continue
        if when <= now:
            raise ValueError("that time has already passed")
        return when
    raise ValueError(f"'{text}' is not a time: use e.g. 10m, 2h, 18:30, 'tomorrow 9:00' "
                     "or '2026-10-30 09:00'")


def load():
    try:
        with open(DATA) as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def save(items):
    ownfolders.makedirs(os.path.dirname(DATA))
    tmp = DATA + ".tmp"
    with open(tmp, "w") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DATA)


def unit(rid):
    return f"osyr-remind-{rid}"


def schedule(r):
    """Creates the user timer; True if systemd accepted it."""
    p = subprocess.run(["systemd-run", "--user", "--quiet", f"--unit={unit(r['id'])}",
                        f"--on-calendar={r['when']}", "--timer-property=AccuracySec=1s",
                        # without this, when 'remind fire' exited systemd killed the voice that had just started
                        "--property=ExitType=cgroup",
                        "/usr/bin/osyr", "remind", "fire", r["id"]],
                       capture_output=True, text=True, timeout=15)
    return p.returncode == 0, p.stderr.strip()


def timer_active(rid):
    return subprocess.run(["systemctl", "--user", "-q", "is-active", unit(rid) + ".timer"]).returncode == 0


def pending(items):
    return [r for r in items if not r.get("done")]


def add(args):
    text = " ".join(args.text).strip()
    if not text:
        return fail("REMIND_NO_TEXT", "Run: osyr remind add <when> <text>")
    try:
        when = parse_when(args.when)
    except ValueError as e:
        return fail("REMIND_BAD_TIME", str(e), {"when": args.when})
    r = {"id": secrets.token_hex(3), "when": when.strftime(FMT), "text": text}
    ok, err = schedule(r)
    if not ok:
        return fail("REMIND_FAILED", "Run it from the graphical session.", {"error": err})
    items = load()
    items.append(r)
    save(items)
    # The day in words and how long until it, for the model to tell (8 Dec 2026: "08:53" set at 08:51 came
    # back as 2026-12-08 08:53 and the 35B told the user "tomorrow at 08:53"). Not kept in the list.
    return Result(True, "OK", {**r, "day": day_of(when), "in": until(when)},
                  text=f'Reminder {r["id"]} at {r["when"][:16]}: {text}')


def day_of(when, now=None):
    """'today', 'tomorrow' or the date with its weekday ('Fri 2026-12-11')."""
    now = now or datetime.now()
    days = (when.date() - now.date()).days
    return "today" if days == 0 else "tomorrow" if days == 1 else when.strftime("%a %Y-%m-%d")


def until(when, now=None):
    """How long from now: '2 min', '1 h 30 min', '3 days'."""
    secs = max(0, int((when - (now or datetime.now())).total_seconds()))
    if secs >= 2 * 86400:
        return f"{round(secs / 86400)} days"
    h, m = divmod(round(secs / 60), 60)
    return f"{h} h" + (f" {m} min" if m else "") if h else f"{max(m, 1)} min"


def list_reminders(args):
    items = sorted(pending(load()), key=lambda r: r["when"])
    if not items:
        # (12 Dec 2026, pilot 5, remind-cancelone: the models looked for a reminder in the agenda and the notes)
        return Result(True, "OK", {"reminders": []}, "Only reminders set with osyr remind add are here; "
                      "appointments are in the agenda (agenda_find).", text="No reminders.")
    return Result(True, "OK", {"reminders": items}, "To cancel one: osyr remind cancel <id or some of its words>",
                  text="\n".join(f'{r["id"]}  {r["when"][:16]}  {r["text"]}' for r in items))


def cancel(args):
    items = load()
    said = " ".join(args.id) if isinstance(args.id, list) else str(args.id)
    live = pending(items)
    r = next((r for r in live if r["id"] == said), None)
    if r is None:   # its words, when they name one reminder only
        # (12 Dec 2026, review: "cafe" did not find "café", and "pan" cancelled "Spanish class" silently: folded, whole words)
        want = re.findall(r"[^\W_]+", files.fold(said))
        hits = [x for x in live if want and set(want) <= set(re.findall(r"[^\W_]+", files.fold(x["text"])))]
        if len(hits) == 1:
            r = hits[0]
        elif hits:
            return fail("REMIND_SEVERAL", "Several reminders have those words: ask the user which one, then give its id.",
                        {"reminders": hits})
    if r is None:
        return fail("REMIND_UNKNOWN", "Run: osyr remind list", {"id": said})
    subprocess.run(["systemctl", "--user", "stop", unit(r["id"]) + ".timer"], capture_output=True)
    r["done"] = "cancelled"
    save(items)
    return Result(True, "OK", r, text=f'Cancelled: {r["text"]}')


def announce(r, missed=False):
    title = "Reminder" + (" (missed while off)" if missed else "")
    notify.send(title, r["text"], "critical", timeout_ms=0)  # stays until closed
    lang = voice.lang_code()
    voice.speak(("Recordatorio: " if lang == "es" else "Reminder: ") + r["text"], lang, wait=True)
    time.sleep(0.2)  # let the voice start before the process ends


def fire(args):
    items = load()
    r = next((r for r in pending(items) if r["id"] == args.id), None)
    if r is None:
        return Result(True, "OK", text="Nothing to do.")
    announce(r)
    r["done"] = "fired"
    save(items)
    return Result(True, "OK", r, text=r["text"])


def restore(args):
    """On entering the session: recreates the timers and reports the missed ones."""
    items = load()
    now = datetime.now().strftime(FMT)
    redone, missed = 0, 0
    for r in pending(items):
        if r["when"] <= now:
            announce(r, missed=True)
            r["done"] = "missed"
            missed += 1
        elif not timer_active(r["id"]):
            ok, _ = schedule(r)
            redone += ok
    # Done ones older than a week are dropped
    week = (datetime.now() - timedelta(days=7)).strftime(FMT)
    items = [r for r in items if not r.get("done") or r["when"] >= week]
    save(items)
    agenda = agenda_app() is not None or news_app() is not None
    if agenda:
        agenda_tick(arm_after=False)  # the ones missed while the computer was off, now
        agenda = agenda_timer()       # (and the timer for the next one: armed once, here)
    return Result(True, "OK", {"rescheduled": redone, "missed": missed, "agenda": agenda},
                  text=f"{redone} rescheduled, {missed} missed")


# --- The Agenda's reminders ---------------------------------------------------------

AGENDA_STATE = os.path.join(os.path.dirname(DATA), "agenda-notices.json")
AGENDA_UNIT = "osyr-agenda-notices"
AGENDA_LOOK_BACK = timedelta(days=2)   # after the computer was off, how far back the missed ones are looked for
AGENDA_MISSED_FOR = timedelta(hours=12)  # a missed one is still told if its appointment began less than this ago


def falken_app(name):
    """A Falken application's code (apps/<name>/<name>_app.py), from the copy OSYR carries (None if it is not
    there). Its folder goes first in the path, for its own modules (News' news_net)."""
    import importlib.util
    import sys
    from .falkencli import LIB
    apps = os.environ.get("FALKEN_APPS") or os.path.join(LIB, "apps")
    path = os.path.join(apps, name, f"{name}_app.py")
    if not os.path.isfile(path):
        return None
    if LIB not in sys.path:
        sys.path.insert(0, LIB)
    if os.path.dirname(path) not in sys.path:
        sys.path.insert(0, os.path.dirname(path))
    spec = importlib.util.spec_from_file_location(f"osyr_{name}_app", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def agenda_app():
    """The Agenda application's code (None if it is not there)."""
    return falken_app("agenda")


def news_app():
    """The News application's code (None if it is not there)."""
    return falken_app("news")


NEWS_TICK_LIMIT = 45  # seconds News' tick may take (within the agenda's minute: its reminders never wait on News)
NEWS_DAILY_NOTICE = "osyr-news-daily"  # the daily notice's tag: replaced, never piled up, closed once seen

NEWS_CHILD = """
import json, sys
sys.path.insert(0, sys.argv.pop(1))
from osyr import procname
procname.own("osyr-news")   # (not python3 in ps and pgrep: a `pkill python3` must not end it)
from osyr import remind
app = remind.news_app()
if app is None:
    print(json.dumps(None))
else:
    clock = None if sys.argv[1] == "-" else float(sys.argv[1])
    print(json.dumps({"notices": app.tick(clock), "seen": bool(app.daily_seen())}))
"""


def news_tick(clock=None):
    """News' daily briefing and alerts, when due: each notice shown on the screen (the daily one stays until it is
    closed, and is closed once the briefing was given), never spoken. News runs in a process of its own, ended
    after NEWS_TICK_LIMIT seconds: a site that hangs cannot hold the Agenda's minute. A failure is traced."""
    from . import trace
    started = time.monotonic()
    try:
        if news_app_path() is None:
            return 0
        lib = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        p = subprocess.run([sys.executable, "-I", "-c", NEWS_CHILD, lib,
                            "-" if clock is None else str(clock.timestamp())],
                           capture_output=True, text=True, timeout=NEWS_TICK_LIMIT)
        if p.returncode != 0:
            raise RuntimeError("news tick: " + (p.stderr.strip().splitlines() or ["exit %d" % p.returncode])[-1][:300])
        got = json.loads(p.stdout.strip().splitlines()[-1])
    except subprocess.TimeoutExpired:
        trace.record("news", "fail", "TICK_TIMEOUT", time.monotonic() - started, f"over {NEWS_TICK_LIMIT} s")
        return 0
    except Exception as e:  # (the agenda's minute goes on; tools.log has where it broke)
        trace.record("news", "crash", "TICK_FAILED", time.monotonic() - started, trace.crash(e))
        return 0
    if got is None:
        return 0
    notices = got.get("notices") or []
    for n in notices:
        notify.send(n["title"], n["body"], "critical" if n.get("stay") else "normal",
                    timeout_ms=0 if n.get("stay") else 15000, replace=n.get("replace"))
    if got.get("seen") and not any(n.get("replace") == NEWS_DAILY_NOTICE for n in notices):
        notify.close(NEWS_DAILY_NOTICE)
    if notices:
        trace.record("news", "ok", "NOTICE", time.monotonic() - started, f"{len(notices)} notices")
    return len(notices)


def news_app_path():
    from .falkencli import LIB
    path = os.path.join(os.environ.get("FALKEN_APPS") or os.path.join(LIB, "apps"), "news", "news_app.py")
    return path if os.path.isfile(path) else None


def agenda_tick(args=None, clock=None, arm_after=True):
    """One run of the Agenda's reminders, and then the timer for the next one: armed in a `finally`, so that a run that
    fails (a broken agenda file, News down) never leaves no timer behind (review, 22 Dec 2026). The hourly fallback
    timer (fallback) arms it too if even that fails."""
    real = arm_after and clock is None
    try:
        r = _agenda_tick(args, clock)
    except BaseException:
        if real:
            arm()
        raise
    if real:
        arm_failed(r)
    return r


def _agenda_tick(args=None, clock=None):
    """Tells the Agenda's reminders whose time came since the last tick. It runs when the next one is due (the timer
    is armed at the end of each run, see arm), no longer every minute; a run that told nothing leaves no line in
    tools.log (Result.quiet)."""
    app = agenda_app()
    if app is None:
        news = news_tick(clock)
        r = Result(True, "OK", {"told": 0, "news": news}, text="No agenda.")
        r.quiet = not news
        return r
    now = (clock or datetime.now()).replace(second=0, microsecond=0)
    upto = now + timedelta(minutes=1)  # this whole minute
    try:
        with open(AGENDA_STATE) as f:
            state = json.load(f)
        last = datetime.strptime(state["last"], FMT)
        told = set(state.get("told", []))
    except (OSError, ValueError, KeyError, TypeError):
        last, told = now, set()
    if last > upto:  # the clock went back
        last = now
    told_now = []
    for n in app.notices(max(last, now - AGENDA_LOOK_BACK), upto):
        key = f'{n["id"]} {n["at"]:%Y-%m-%d %H:%M}'
        if key in told:
            continue
        told.add(key)
        missed = n["at"] < now
        if missed and n["start"] + AGENDA_MISSED_FOR < now:
            continue  # long past: no use telling it now
        announce_agenda(n, missed)
        told_now.append(key)
    week = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    ownfolders.makedirs(os.path.dirname(AGENDA_STATE))
    tmp = AGENDA_STATE + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"last": upto.strftime(FMT), "told": sorted(k for k in told if k.split(" ")[1] >= week)}, f)
    os.replace(tmp, AGENDA_STATE)
    # (after the appointments: fetching the news for a briefing can take some seconds)
    news = news_tick(clock)
    r = Result(True, "OK", {"told": told_now, "news": news}, text=f"{len(told_now)} told")
    r.quiet = not told_now and not news
    return r


def arm_failed(r):
    """Arms the timer for the next one; if that fails the run is not quiet (tools.log shows ARM_FAILED)."""
    if not arm():
        r.quiet = False
        r.ok, r.code = False, "ARM_FAILED"
        r.text = (r.text or "") + " (the timer for the next reminder could not be set)"


def announce_agenda(n, missed=False):
    """An appointment's reminder: on screen, with its day and time, and spoken."""
    title = n["title"] or "Appointment"
    notify.send("Agenda" + (" (missed while off)" if missed else ""), f'{title}\n{n["when"]}', "critical",
                timeout_ms=0)
    lang = voice.lang_code()
    start = n["start"]
    at = "" if (start.hour, start.minute) == (0, 0) else f", {start:%H:%M}"
    voice.speak(("Recordatorio: " if lang == "es" else "Reminder: ") + title + at, lang, wait=True)
    time.sleep(0.2)


AGENDA_WATCH = "osyr-agenda-watch"
AGENDA_CAP = timedelta(hours=12)       # the longest the timer sleeps (a clock or time zone change, a missed signal)
AGENDA_AHEAD = timedelta(days=2)       # how far ahead the next reminder is looked for


def watched_files():
    """The files whose change re-arms the timer: the agenda, and News' settings (its alerts and daily time)."""
    out = []
    app = agenda_app()
    if app is not None:
        out.append(app.agenda_path())
    news = news_app()
    if news is not None:
        out.append(news.settings_path())
    return out


def next_wake(now):
    """When the next run is needed (a datetime on the minute): the first Agenda reminder of the next AGENDA_AHEAD,
    or News' next due time (news_app.next_due), whichever is first, never later than AGENDA_CAP from now and never
    before the next minute."""
    soon = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    best = soon + AGENDA_CAP
    app = agenda_app()
    if app is not None:
        try:
            found = app.notices(soon, soon + AGENDA_AHEAD)
        except Exception:
            found = []
        if found:
            best = min(best, found[0]["at"].replace(second=0, microsecond=0))
    news = news_app()
    if news is not None:
        try:
            due = news.next_due(now.timestamp())
        except AttributeError:
            due = now.timestamp() + 60   # (a News without next_due: the old way, every minute)
        except Exception:
            due = None
        if due is not None:
            best = min(best, datetime.fromtimestamp(due).replace(second=0, microsecond=0))
    return max(best, soon)


def arm(now=None):
    """Sets the user timer osyr-agenda-notices-<stamp> for next_wake (systemd-run timers do not outlive a restart, so
    this also runs at login) and removes the earlier one. The stamp makes every timer a new unit: a run that is still
    going (it arms the next one itself) never clashes with the name. The time is given in UTC, written out: a time zone
    change (osyr sys time zone re-arms) or a daylight-saving jump does not move it. If the name is taken (two arms in the
    same minute) the timer that is there is the one wanted, or the name is tried again with a suffix: never a false
    failure. True if it is armed."""
    now = now or datetime.now()
    when = next_wake(now)
    at = when.astimezone(timezone.utc)
    subprocess.run(["systemctl", "--user", "stop", AGENDA_UNIT + "*.timer"], capture_output=True, text=True, timeout=15)
    base = f"{AGENDA_UNIT}-{int(when.timestamp())}"
    for name in (base, f"{base}-{os.getpid()}"):
        p = subprocess.run(["systemd-run", "--user", "--quiet", "--collect", f"--unit={name}",
                            f"--on-calendar={at:%Y-%m-%d %H:%M}:00 UTC", "--timer-property=AccuracySec=5s",
                            "--property=ExitType=cgroup", "/usr/bin/osyr", "remind", "agenda"],
                           capture_output=True, text=True, timeout=15)
        if p.returncode == 0:
            return True
        if subprocess.run(["systemctl", "--user", "-q", "is-active", name + ".timer"], capture_output=True).returncode == 0:
            return True
    return False


WATCH_FILES = os.path.join(os.path.dirname(DATA), "agenda-watch.json")   # what the path unit watches now
AGENDA_FALLBACK = "osyr-agenda-fallback"


def watch():
    """The path unit that runs `osyr remind arm` when the agenda (or News' settings) changes. Started once; made again
    when the files to watch are not the ones it was made for (News installed or removed since)."""
    files = watched_files()
    try:
        with open(WATCH_FILES) as f:
            have = json.load(f)
    except (OSError, ValueError):
        have = None
    active = subprocess.run(["systemctl", "--user", "-q", "is-active", AGENDA_WATCH + ".path"]).returncode == 0
    if active and have == files:
        return True
    if not files:
        return False
    if active:
        subprocess.run(["systemctl", "--user", "stop", AGENDA_WATCH + ".path"], capture_output=True, timeout=15)
    args = ["systemd-run", "--user", "--quiet", "--collect", f"--unit={AGENDA_WATCH}"]
    args += [f"--path-property=PathChanged={f}" for f in files]
    p = subprocess.run(args + ["/usr/bin/osyr", "remind", "arm"], capture_output=True, text=True, timeout=15)
    if p.returncode == 0:
        try:
            ownfolders.makedirs(os.path.dirname(WATCH_FILES))
            with open(WATCH_FILES, "w") as f:
                json.dump(files, f)
        except OSError:
            pass
    return p.returncode == 0


def fallback():
    """An hourly timer that runs `osyr remind arm`: whatever stopped the one-shot timer (a failed run, a missed signal),
    reminders are at most an hour from being armed again. Made once per session (transient: made again at login)."""
    if subprocess.run(["systemctl", "--user", "-q", "is-active", AGENDA_FALLBACK + ".timer"]).returncode == 0:
        return True
    p = subprocess.run(["systemd-run", "--user", "--quiet", "--collect", f"--unit={AGENDA_FALLBACK}",
                        "--on-calendar=hourly", "--timer-property=AccuracySec=1min",
                        "/usr/bin/osyr", "remind", "arm"], capture_output=True, text=True, timeout=15)
    return p.returncode == 0


def agenda_timer():
    """On entering the session: the watch, the hourly fallback and the timer for the next reminder."""
    watch()
    fallback()
    return arm()


def arm_now(args=None):
    ok = arm()
    return Result(ok, "OK" if ok else "ARM_FAILED", {"armed": ok}, text="Armed." if ok else "Could not set the timer.")


def register(sub):
    p = sub.add_parser("remind", help="reminders and alarms (on screen and spoken)")
    s = p.add_subparsers(dest="action", required=True)
    a = s.add_parser("add", help="new reminder: osyr remind add 10m take the pizza out")
    a.add_argument("when", help="10m, 2h, 18:30, 'tomorrow 9:00', '2026-10-30 09:00'")
    a.add_argument("text", nargs="+")
    a.set_defaults(func=add)
    s.add_parser("list", help="pending reminders").set_defaults(func=list_reminders)
    c = s.add_parser("cancel", help="cancel a reminder by its id (osyr remind list) or some of its words")
    c.add_argument("id", nargs="+")
    c.set_defaults(func=cancel)
    f = s.add_parser("fire", help=argparse.SUPPRESS)
    f.add_argument("id")
    f.set_defaults(func=fire)
    s.add_parser("restore", help=argparse.SUPPRESS).set_defaults(func=restore)
    s.add_parser("agenda", help=argparse.SUPPRESS).set_defaults(func=agenda_tick)  # (and News' notices)
    s.add_parser("arm", help=argparse.SUPPRESS).set_defaults(func=arm_now)  # (the agenda or News changed)
