#!/usr/bin/env python3
"""OSYR — the Agenda application in OSYR: its reminders, told by 'osyr remind agenda' (remind.py), and its
capabilities as osyr commands and as the chat's tools.

Usage: tests/agenda_cases.py     prints the cases that fail; exit code 1 if any.
The Agenda application itself (the file, the days in words, undo) is tested in the Falken repository
(tests/test_agenda.py). Nothing is shown or spoken here: the notification and the voice are recorded.
"""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import types
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-agenda-"))
for var in ("NOTES_DIR", "OSYR_SANDBOX", "OSYR_FALKEN_APPS", "OSYR_APP_TOOLS", "XDG_CONFIG_HOME", "XDG_STATE_HOME",
            "WAYLAND_DISPLAY", "AGENDA_NOW"):
    os.environ.pop(var, None)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  AGENDA_DIR=os.path.join(HOME, "Calendar"), FALKEN_APPS=os.path.join(OVERLAY, "lib", "falken", "apps"),
                  FALKEN_AUDIT=os.path.join(HOME, "audit.jsonl"), FALKEN_STATE=os.path.join(HOME, "state"),
                  FALKEN_RUNTIME=os.path.join(HOME, "run"), FALKEN_VIEW_CMD="none")
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)
from osyr import remind  # noqa: E402

FAILED = []
TOTAL = 0
shown, spoken, ran = [], [], []


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def calendar(*events):
    """An agenda file with these events: (uid, title, start 'YYYYMMDDTHHMMSS', minutes before, rrule)."""
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:test"]
    for uid, title, start, before, rule in events:
        out += ["BEGIN:VEVENT", f"UID:{uid}", f"SUMMARY:{title}", f"DTSTART:{start}"]
        out += [f"RRULE:{rule}"] if rule else []
        out += ["BEGIN:VALARM", "ACTION:DISPLAY", f"TRIGGER:-PT{before}M", "END:VALARM"] if before is not None else []
        out += ["END:VEVENT"]
    os.makedirs(os.environ["AGENDA_DIR"], exist_ok=True)
    with open(os.path.join(os.environ["AGENDA_DIR"], "agenda.ics"), "w", newline="") as f:
        f.write("\r\n".join(out + ["END:VCALENDAR"]) + "\r\n")


def tick(at):
    shown.clear()
    spoken.clear()
    return remind.agenda_tick(clock=datetime.strptime(at, "%Y-%m-%d %H:%M"))


def forget():
    if os.path.exists(remind.AGENDA_STATE):
        os.remove(remind.AGENDA_STATE)


def load_chat(**env):
    env.setdefault("OSYR_APP_TOOLS", "each")  # the tool per capability, unless a test asks for another form
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "bin", "osyr-chat"))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
        loader.exec_module(module)
        return module
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def reminders():
    remind.notify.send = lambda title, body, *a, **kw: shown.append((title, body))
    remind.voice.speak = lambda text, *a, **kw: spoken.append(text)
    remind.voice.lang_code = lambda: "es"
    remind.time.sleep = lambda s: None

    calendar(("d1", "Dentista", "20261208T170000", 60, None), ("g1", "Gym", "20261207T073000", 10, "FREQ=WEEKLY"),
             ("n1", "No reminder", "20261208T090000", None, None))
    forget()
    r = tick("2026-12-08 15:59")
    check("nothing due yet", r.ok and r.data["told"] == [] and not shown, (r.data, shown))
    r = tick("2026-12-08 16:00")
    check("told when its time comes", len(r.data["told"]) == 1 and r.data["told"][0].endswith(" 2026-12-08 16:00")
          and shown == [("Agenda", "Dentista\nTue 2026-12-08 17:00")], (r.data, shown))
    check("spoken with its time", spoken == ["Recordatorio: Dentista, 17:00"], spoken)
    r = tick("2026-12-08 16:00")
    check("told once", r.data["told"] == [] and not shown, (r.data, shown))
    r = tick("2026-12-08 16:01")
    check("not told again a minute later", r.data["told"] == [], r.data)
    with open(remind.AGENDA_STATE) as f:
        state = json.load(f)
    check("the last minute looked at is kept", state["last"] == "2026-12-08 16:02:00", state)

    # The computer was off from Monday morning to Tuesday afternoon
    forget()
    tick("2026-12-07 07:00")
    r = tick("2026-12-08 16:30")
    check("missed while off, appointment still ahead: told as missed",
          [t for t, _ in shown] == ["Agenda (missed while off)"] and "Dentista" in shown[0][1], shown)
    check("missed long ago: not told", not any("Gym" in b for _, b in shown), shown)

    # A repeating one: every week
    forget()
    tick("2026-12-14 07:19")
    r = tick("2026-12-14 07:20")
    check("a repeating one, its second week", shown == [("Agenda", "Gym\nMon 2026-12-14 07:30")], shown)

    # The clock went back: it does not tell everything again, nor go quiet
    forget()
    tick("2026-12-08 16:00")
    r = tick("2026-12-08 15:00")
    check("clock back: nothing told twice", not shown, shown)
    r = tick("2026-12-14 07:20")
    check("clock back: then on as usual", [b for _, b in shown] == ["Gym\nMon 2026-12-14 07:30"], shown)

    # Without the application
    old = os.environ["FALKEN_APPS"]
    os.environ["FALKEN_APPS"] = os.path.join(HOME, "no-apps")
    try:
        r = remind.agenda_tick(clock=datetime(2026, 12, 8, 16, 0))
        check("no agenda application: nothing", r.ok and r.data["told"] == 0, r.data)
    finally:
        os.environ["FALKEN_APPS"] = old

    # On entering the session: the timer is armed for the next reminder, and the watch on the files is started
    real_run = remind.subprocess.run
    watching = {"on": False}

    def fake_run(argv, *a, **kw):
        ran.append(list(argv))
        rc = 0
        if argv[:4] == ["systemctl", "--user", "-q", "is-active"]:
            rc = 0 if watching["on"] and "osyr-agenda-watch" in argv[-1] else 3
        if argv[0] == "systemd-run" and any(x.startswith("--unit=osyr-agenda-watch") for x in argv):
            watching["on"] = True
        return types.SimpleNamespace(returncode=rc, stdout="", stderr="")
    remind.subprocess.run = fake_run
    try:
        calendar(("w1", "Dentist", "20261215T100000", 30, None))
        ran.clear()
        remind.restore(None)
        runs = [a for a in ran if a[0] == "systemd-run"]
        timer = [a for a in runs if "--on-calendar" in " ".join(a) and "--unit=osyr-agenda-fallback" not in a]
        watch = [a for a in runs if "--unit=osyr-agenda-watch" in a]
        check("restore arms exactly one timer", len(timer) == 1 and len(watch) == 1, ran)
        fb = [a for a in runs if "--unit=osyr-agenda-fallback" in a]
        check("restore also makes the hourly fallback timer, which only runs osyr remind arm",
              len(fb) == 1 and "--on-calendar=hourly" in fb[0] and fb[0][-3:] == ["/usr/bin/osyr", "remind", "arm"], fb)
        check("the timer's time is written in UTC", any(x.endswith(" UTC") and x.startswith("--on-calendar=") for x in timer[0]), timer)
        check("the timer is for the next reminder, not every minute",
              timer and "--on-calendar=*:*:00" not in timer[0] and any(x.startswith("--unit=osyr-agenda-notices-") for x in timer[0])
              and timer[0][-3:] == ["/usr/bin/osyr", "remind", "agenda"], timer)
        check("the old timers are stopped before", ["systemctl", "--user", "stop", "osyr-agenda-notices*.timer"] in ran, ran)
        check("the watch runs osyr remind arm on a change of the agenda",
              watch and watch[0][-3:] == ["/usr/bin/osyr", "remind", "arm"]
              and any(x.startswith("--path-property=PathChanged=") and x.endswith("agenda.ics") for x in watch[0]), watch)
        ran.clear()
        remind.restore(None)
        check("the watch is started once", not [a for a in ran if "--unit=osyr-agenda-watch" in a], ran)
        # when
        calendar(("w1", "Dentist", "20261215T100000", 30, None))
        when = lambda at: remind.next_wake(datetime.strptime(at, "%Y-%m-%d %H:%M"))
        os.environ["NEWS_NOW"] = "0"
        check("next wake: the reminder's minute", when("2026-12-15 02:00") == datetime(2026, 12, 15, 9, 30), when("2026-12-15 02:00"))
        check("next wake: far away, the 12 h cap", when("2026-12-14 12:00") == datetime(2026, 12, 15, 0, 1), when("2026-12-14 12:00"))
        check("next wake: after the reminder, the 12 h cap (a repeat none)",
              when("2026-12-15 10:00") == datetime(2026, 12, 15, 22, 1), when("2026-12-15 10:00"))
        check("next wake: never before the next minute", when("2026-12-15 09:29") == datetime(2026, 12, 15, 9, 30),
              when("2026-12-15 09:29"))
        calendar(("w2", "Gym", "20261214T073000", 10, "FREQ=DAILY"))
        check("next wake: a daily repeat", when("2026-12-15 02:00") == datetime(2026, 12, 15, 7, 20), when("2026-12-15 02:00"))
        os.environ.pop("NEWS_NOW", None)
        # a real tick (no clock) arms the next one, and a failed arming is told
        calendar(("w1", "Dentist", "20269999T100000", None, None))
        ran.clear()
        r = remind.agenda_tick()
        check("a tick that told nothing is quiet and arms the next", r.ok and r.quiet and any(
            a[0] == "systemd-run" and "--on-calendar" in " ".join(a) for a in ran), (r.as_dict(), ran))
        # a run that fails still arms the next timer (in a finally)
        ran.clear()
        real_tick = remind._agenda_tick
        remind._agenda_tick = lambda args=None, clock=None: (_ for _ in ()).throw(RuntimeError("broken agenda"))
        try:
            try:
                remind.agenda_tick()
                raised = False
            except RuntimeError:
                raised = True
        finally:
            remind._agenda_tick = real_tick
        check("a run that fails arms the next timer all the same",
              raised and any(a[0] == "systemd-run" and "--on-calendar" in " ".join(a) for a in ran), (raised, ran))
        # the name is taken (two arms in one minute): the timer that is there counts, it is no failure
        def taken(argv, *a, **kw):
            ran.append(list(argv))
            if argv[0] == "systemd-run":
                return types.SimpleNamespace(returncode=1, stdout="", stderr="exists")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        remind.subprocess.run = taken
        check("a unit name that is taken but active is not a failed arming", remind.arm() is True)
        # the watch is made again when the files to watch change (News installed later)
        remind.subprocess.run = fake_run
        watching["on"] = True
        real_files = remind.watched_files
        ran.clear()
        remind.watched_files = lambda: real_files() + ["/home/x/news/settings.json"]
        remind.watch()
        check("the watch is remade when News appears",
              ["systemctl", "--user", "stop", "osyr-agenda-watch.path"] in ran and any(
                  "--path-property=PathChanged=/home/x/news/settings.json" in a for a in ran), ran)
        remind.watched_files = real_files
        remind.subprocess.run = lambda argv, *a, **kw: types.SimpleNamespace(returncode=1, stdout="", stderr="")
        r = remind.agenda_tick()
        check("a tick whose arming failed is not quiet", not r.ok and r.code == "ARM_FAILED" and not r.quiet, r.as_dict())
        check("the arm command says so too", remind.arm_now().code == "ARM_FAILED")
    finally:
        remind.subprocess.run = real_run

    # a time zone change re-arms the timer (it is armed in UTC from the old zone's wall clock)
    from osyr import clock as _clock, idle as _idle, voice as _voice
    armed = []
    real = (_clock.pick, _idle.run_helper, remind.arm, _voice.refresh_bar)
    real_app = remind.agenda_app
    remind.agenda_app = lambda: object()
    _clock.pick = lambda text: ("Europe/Lisbon", None)
    _idle.run_helper = lambda *w: {"ok": True}
    remind.arm = lambda now=None: armed.append(1) or True
    _voice.refresh_bar = lambda: None
    try:
        r = _clock.set_zone(types.SimpleNamespace(name=["lisbon"]))
        check("osyr sys time zone re-arms the agenda timer", r.ok and armed == [1], (r.as_dict(), armed))
    finally:
        _clock.pick, _idle.run_helper, remind.arm, _voice.refresh_bar = real
        remind.agenda_app = real_app


def commands():
    env = dict(os.environ, PYTHONPATH=LIB, AGENDA_NOW="2026-12-06 11:30")

    def osyr(*args):
        p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args, "--json"], capture_output=True, text=True,
                           timeout=60, env=env)
        try:
            return json.loads(p.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"ok": False, "code": "NO_JSON", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}

    os.remove(os.path.join(os.environ["AGENDA_DIR"], "agenda.ics"))
    r = osyr("agenda", "add", "Cena con Ana", "15 de diciembre a las 21:00", "--notice", "1h")
    check("osyr agenda add", r.get("ok") and r["data"]["when"] == "Tue 2026-12-15 21:00-22:00", r)
    r = osyr("agenda", "list", "--day", "15 december")
    check("osyr agenda list", r.get("ok") and [e["title"] for e in r["data"]["events"]] == ["Cena con Ana"], r)
    r = osyr("agenda", "delete", "cena")
    check("osyr agenda delete asks first", r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm"), r)


def tools():
    chat = load_chat()
    names = {t["function"]["name"] for t in chat.tools_now(True)}
    want = {"agenda_list", "agenda_find", "agenda_show", "agenda_add", "agenda_change", "agenda_delete",
            "agenda_undo", "agenda_hide"}
    check("the chat offers the agenda's capabilities", want <= names, sorted(names))
    check("not its plumbing", not names & {"agenda_state", "agenda_revert"}, sorted(names))
    one = load_chat(OSYR_APP_TOOLS="one")
    tool = next((t for t in one.tools_now(True) if t["function"]["name"] == "agenda"), None)
    actions = tool and tool["function"]["parameters"]["properties"]["action"]["enum"]
    check("one tool: agenda with its actions",
          actions == ["list", "find", "show", "add", "birthdays", "change", "delete", "undo", "hide"], actions)
    # Nothing set: the form follows the provider the chat starts with (9 Dec 2026): named for the local
    # model, fixed (A with a list that never changes) for a remote one; OSYR_APP_TOOLS overrides it either way
    from osyr import ai as aiconf
    plain = load_chat(OSYR_APP_TOOLS="")
    first = {t["function"]["name"] for t in plain.tools_now(True)}
    check("the default form with the local model is named", plain.APP_FORM == "named" and "use_agenda" in first
          and "app_call" not in first and "agenda_add" not in first and plain.APP_FORM_FROM == "provider local",
          (plain.APP_FORM, plain.APP_FORM_FROM, sorted(first)[:8]))
    forced = load_chat(OSYR_APP_TOOLS="fixed")
    check("OSYR_APP_TOOLS=fixed with the local model", forced.APP_FORM == "fixed" and forced.APP_FORM_FROM == "OSYR_APP_TOOLS"
          and "app_call" in {t["function"]["name"] for t in forced.tools_now(True)}, (forced.APP_FORM, forced.APP_FORM_FROM))
    # A mistyped value is not taken silently: the provider's default, and the log says why
    typo = load_chat(OSYR_APP_TOOLS="fixd")
    with open(typo.LOG) as f:
        said = [json.loads(line) for line in f if '"app_form"' in line]
    check("a mistyped OSYR_APP_TOOLS is logged", typo.APP_FORM == "named" and said
          and "fixd" in said[-1].get("error", "") and "provider local" in said[-1]["error"], said[-1:])
    os.makedirs(os.path.dirname(aiconf.CONFIG), exist_ok=True)
    with open(aiconf.CONFIG, "w") as f:
        json.dump({"active": "vps", "providers": {"vps": {"url": "https://vps.example/v1", "model": "qwen4"}}}, f)
    try:
        remote = load_chat(OSYR_APP_TOOLS="")
        first = {t["function"]["name"] for t in remote.tools_now(False)}
        check("the default form with a remote provider is fixed", remote.APP_FORM == "fixed"
              and remote.APP_FORM_FROM == "provider vps" and {"use_agenda", "app_call"} <= first
              and "agenda_add" not in first, (remote.APP_FORM, remote.APP_FORM_FROM, sorted(first)[:8]))
        # The form follows the provider really used: a remote one not reachable falls back to the local model
        # (main), and /ai switches (Session.follow_active); both build the tools again and log why
        local = remote.aiconf.provider("local")
        changed = remote.set_app_form(local, "vps not reachable")
        now = {t["function"]["name"] for t in remote.tools_now(True)}
        with open(remote.LOG) as f:
            said = [json.loads(line) for line in f if '"app_form"' in line]
        check("fallback to the local model: named", changed and remote.APP_FORM == "named"
              and remote.AGENT.apps.form == "named" and "app_call" not in now and "use_agenda" in now
              and "app_call" not in remote.AGENT.system and remote.SYSTEM == remote.AGENT.system
              and said and said[-1].get("form") == "named" and "vps not reachable" in said[-1].get("app_form_from", ""),
              (remote.APP_FORM, sorted(now)[:6], said[-1:]))
        vps = remote.aiconf.provider("vps")
        sess = remote.Session(local)
        sess.listed, sess.open_apps = {"notes"}, {"notes"}
        was = remote.aiconf.provider, remote.aiconf.reachable
        remote.aiconf.provider, remote.aiconf.reachable = (lambda *a: vps), (lambda p: (True, None))
        try:
            sess.follow_active()
        finally:
            remote.aiconf.provider, remote.aiconf.reachable = was
        now = {t["function"]["name"] for t in remote.tools_now(False)}
        check("/ai to a remote provider: fixed again", remote.APP_FORM == "fixed" and sess.provider["name"] == "vps"
              and {"use_agenda", "app_call"} <= now and not sess.listed and not sess.open_apps
              and remote.APP_FORM_FROM.startswith("provider vps"), (remote.APP_FORM, sorted(now)[:6]))
        same = remote.set_app_form(vps, "again")
        check("the same form is not built again", not same and remote.APP_FORM == "fixed", same)
        named = load_chat(OSYR_APP_TOOLS="named")
        check("OSYR_APP_TOOLS=named with a remote provider", named.APP_FORM == "named"
              and "app_call" not in {t["function"]["name"] for t in named.tools_now(False)}, named.APP_FORM)
    finally:
        os.remove(aiconf.CONFIG)
    # A and B (docs/APPS-PLAN.md): each application first as use_<app>, its tools once it is open
    for form in ("named", "choose"):
        chat = load_chat(OSYR_APP_TOOLS=form)
        sess = types.SimpleNamespace(open_apps=set())
        first = {t["function"]["name"] for t in chat.tools_now(True, sess)}
        check(f"{form}: only use_ tools at first", {"use_agenda", "use_notes"} <= first
              and not first & {"agenda_add", "notes_show"}, sorted(first))
        check(f"{form}: the system prompt says so", "use_<application>" in chat.SYSTEM, chat.SYSTEM[-600:])
        # (an application's note comes with its tools: not in the fixed prompt, in the request once it is open)
        check(f"{form}: the note waits for its application", "About agenda:" not in chat.SYSTEM
              and "About agenda:" in chat.system_prompt(True, None, {"agenda"})
              and "About notes:" not in chat.system_prompt(True, None, {"agenda"}), chat.SYSTEM[-600:])
        check(f"{form}: an application the user names", chat.apps_named("¿Qué tengo en la agenda mañana?") == {"agenda"}
              and chat.apps_named("show my notes") == {"notes"} and not chat.apps_named("dentist on Tuesday"))
        out = json.loads(chat._run_tool({"name": "use_agenda"}, {}, sess))
        now = {t["function"]["name"] for t in chat.tools_now(True, sess)}
        check(f"{form}: use_agenda opens it", out.get("ok") and sess.open_apps == {"agenda"}
              and "agenda_add" in now and "use_agenda" not in now and "use_notes" in now, (out, sorted(now)))
    check("each: no use_ tools", not any(n.startswith("use_") for n in names), sorted(names))
    # Under named: an answer whose hint names another application's capability opens that application
    chat = load_chat(OSYR_APP_TOOLS="named")
    sess = types.SimpleNamespace(open_apps={"agenda"}, cwd=HOME)
    chat.AGENT.run_application = lambda name, args, s: {"ok": True, "code": "OK", "data": {},
                                                        "hint": "It may be in a note: notes_find."}
    chat._run_tool({"name": "agenda_find"}, {"words": "dentist"}, sess)
    check("named: a hint naming notes_find opens the notes", "notes" in sess.open_apps, sess.open_apps)
    sess = types.SimpleNamespace(open_apps=set(), cwd=HOME)
    chat.run_osyr_args = lambda args, s=None, text=None: {"ok": True, "code": "OK", "hint": None,
                                                         "data": {"files": [{"path": "~/Notes/shopping.md"}]}}
    out = chat._run_tool({"name": "files_find"}, {"words": "shopping"}, sess)
    check("named: a file in ~/Notes points to the notes and opens them",
          "notes" in sess.open_apps and "notes_show" in out, out)
    # An application's note goes with what it answered (review of prompt-budget, 9 Dec 2026)
    # 1. run through the osyr tool ('notes list'), the application is open from then on
    sess = types.SimpleNamespace(open_apps=set(), cwd=HOME, tainted=False, provider={"local": True, "name": "local"})
    chat.AGENT.exec_app = lambda args, s, shown: ({"ok": True, "code": "OK", "data": {}}, True)
    chat.AGENT.run_app("notes", ["notes", "list"], sess)
    check("named: run_app opens its application", "notes" in sess.open_apps, sess.open_apps)
    # 2. an application closed by fit() whose results are still in the conversation keeps its note
    closed = types.SimpleNamespace(open_apps=set(), tools=True, provider={"local": True, "name": "local"})
    talk = [{"role": "system", "content": chat.SYSTEM}, {"role": "user", "content": "x"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "1", "type": "function", "function": {
                "name": "notes_get", "arguments": "{}"}}, {"id": "2", "type": "function", "function": {
                "name": "osyr", "arguments": json.dumps({"command": "photos find beach"})}}]},
            {"role": "tool", "tool_call_id": "1", "content": "{}"}, {"role": "tool", "tool_call_id": "2", "content": "{}"}]
    out = chat.AGENT.outgoing(talk, closed)[0]["content"]
    check("named: results in the conversation keep their notes", "About notes:" in out and "About photos:" in out
          and "About mail:" not in out, out[-300:])
    # 6. whether the provider is llama.cpp is known before outgoing() (all_tools decides which notes go)
    seen = []
    real_outgoing, real_is = chat.AGENT.outgoing, chat.aiconf.llama_cpp_probe
    chat.AGENT.outgoing = lambda m, s: (seen.append("llama_cpp" in s.provider), m)[1]
    chat.aiconf.llama_cpp_probe = lambda p: False
    remote = types.SimpleNamespace(open_apps=set(), tools=True, provider={"local": False, "name": "r",
                                   "url": "http://127.0.0.1:1/v1"}, ctx=types.SimpleNamespace(reply_tokens=lambda: 10))
    try:
        chat.AGENT.request(talk[:2], remote, stream=False)
    except Exception:
        pass
    chat.AGENT.outgoing, chat.aiconf.llama_cpp_probe = real_outgoing, real_is
    check("llama_cpp known before outgoing", seen == [True], seen)
    # 7. the estimate counts the notes of the request being made, not the last one's
    ctx = chat.agent.core.Context({"local": True, "name": "local", "context": 8192}, chat.AGENT)
    msgs = [{"role": "system", "content": "s" * 300}, {"role": "user", "content": "u" * 300}]
    ctx.sent(msgs, [dict(msgs[0], content=msgs[0]["content"] + "n" * 900), msgs[1]], notes=900)
    check("estimate counts the current notes", ctx.extra_chars == 0 and ctx.estimate(msgs, notes=0) + 300
          == ctx.estimate(msgs) == ctx.estimate(msgs, notes=900), (ctx.extra_chars, ctx.estimate(msgs, notes=0), ctx.estimate(msgs)))
    agenda_add = next(d for d in chat.APP_GROUPS["agenda"] if d["function"]["name"] == "agenda_add")
    check("descriptions name the model's tools", "agenda_change" in agenda_add["function"]["description"]
          and "agenda.change" not in agenda_add["function"]["description"], agenda_add["function"]["description"])
    # The user's own llama.cpp server gets the fixed prompt ahead (system and tools, nothing personal); an API
    # that is not llama.cpp gets nothing
    chat = load_chat()
    sent = []
    real = chat.urllib.request.urlopen
    class Streamed(list):  # the warm-up is streamed (server-sent events) and read in a 'with'
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    chat.urllib.request.urlopen = lambda req, **kw: sent.append(json.loads(req.data)) or Streamed(
        [b'data: {"usage": {"prompt_tokens": 1}}\n', b"data: [DONE]\n"])
    chat.memory.prompt_block = lambda: "PERSONAL"
    try:
        chat.warm_remote({"local": False, "url": "https://x/v1", "llama_cpp": True})
        chat.warm_remote({"local": False, "url": "https://y/v1", "llama_cpp": False})
    finally:
        chat.urllib.request.urlopen = real
    check("warm: one request to the llama.cpp server only", len(sent) == 1, sent)
    check("warm: the fixed prompt and the tools, nothing personal, one token",
          sent and sent[0]["max_tokens"] == 1 and sent[0]["tools"] == chat.tools_now(False)
          and sent[0]["messages"][0]["content"] == chat.SYSTEM and "PERSONAL" not in json.dumps(sent[0]), sent[:1])


def days_in_words():
    """The agenda reads days and months in Catalan, Italian and Portuguese too (the meetings of those languages
    give 'divendres 10:00', 'venerd\u00ec 10:00', 'sexta-feira 10:00')."""
    path = os.path.join(OVERLAY, "lib", "falken", "apps", "agenda", "agenda_app.py")
    sys.path.insert(0, os.path.join(OVERLAY, "lib", "falken"))
    loader = importlib.machinery.SourceFileLoader("agenda_app_words", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("agenda_app_words", loader))
    loader.exec_module(mod)
    t0 = datetime(2026, 12, 12, 9, 0)
    for text, weekday in (("divendres 10:00", 4), ("dilluns 9:00", 0), ("venerd\u00ec 10:00", 4), ("luned\u00ec 9:00", 0),
                          ("sexta-feira 10:00", 4), ("segunda-feira 9:00", 0), ("domenica 8:00", 6), ("ter\u00e7a 8:00", 1),
                          ("dijous 8:00", 3), ("quinta 8:00", 3)):
        got = mod.read_when(text, t0)
        check(f"days in words: {text}", got["weekday"] == weekday and got["time"] is not None, got)
    for text, month in (("15 de maig", 5), ("3 giugno", 6), ("12 de dezembro", 12), ("20 de agost", 8)):
        try:
            got = mod.read_when(text, t0)
        except ValueError as e:
            got = str(e)
        check(f"months in words: {text}", isinstance(got, dict) and got["day"].month == month, got)
    # An end given as a month alone is that month's last day (use trial, 19 Dec 2026)
    start = datetime(2026, 12, 14, 9, 0)
    for text, want in (("december", "20261231"), ("diciembre de 2027", "20271231"), ("February 2027", "20270228"),
                       ("febrer", "20270228"), ("f\u00e9vrier 2028", "20280229"), ("dezember", "20261231"),
                       ("d'abril", "20270430"), ("d\u2019agost", "20270831"), ("dell'aprile 2027", "20270430"),
                       ("d'ao\u00fbt", "20270831"), ("2027-03-05", "20270305"), ("31 december", "20261231")):
        try:
            got = mod.until_value(text, start, True, t0)
        except ValueError as e:
            got = str(e)
        check(f"an end as a month: {text}", got == want, got)
    try:
        got = mod.until_value("soon", start, True, t0)
    except ValueError as e:
        got = str(e)
    check("an end that is no day is still refused", "could not read" in got or "is not a day" in got, got)


def naming():
    """Found by the words of the title, only when all of them match (19 Dec 2026: any one word used to be enough,
    and 'dinner with Ana' changed 'dinner with the neighbours')."""
    env = dict(os.environ, PYTHONPATH=LIB, AGENDA_NOW="2026-12-06 11:30")

    def osyr(*args):
        p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args, "--json"], capture_output=True, text=True,
                           timeout=60, env=env)
        try:
            return json.loads(p.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return {"ok": False, "code": "NO_JSON", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}

    calendar(("n1", "Dentist appointment", "20261210T100000", None, None),
             ("n2", "Dinner with the neighbours", "20261212T200000", None, None),
             ("n3", "Cena con Mar\u00eda", "20261213T210000", None, None),
             ("n4", "Gym class", "20261214T180000", None, None),
             ("n5", "Gym morning", "20261215T070000", None, None))

    def wants(*words):
        return osyr("agenda", "delete", *words)

    r = wants("Dentist appointment")
    check("naming: the exact title", r.get("code") == "CONFIRM_REQUIRED", r)
    r = wants("DENTIST")
    check("naming: a partial title, any case", r.get("code") == "CONFIRM_REQUIRED", r)
    r = wants("cena maria")
    check("naming: accents and case", r.get("code") == "CONFIRM_REQUIRED", r)
    r = wants("neighbours")
    check("naming: one word that matches one appointment", r.get("code") == "CONFIRM_REQUIRED", r)
    for cmd in (("delete", "dinner with Ana"), ("change", "dinner with Ana", "--title", "Dinner")):
        r = osyr("agenda", *cmd)
        names = [e.get("title") for e in r.get("data", {}).get("next", [])]
        check(f"naming: {cmd[0]} with a loose match is refused, the near one listed",
              r.get("code") == "NOT_FOUND" and any("neighbours" in str(n) for n in names), r)
    r = wants("gym")
    check("naming: two matches ask which", r.get("code") == "AMBIGUOUS" and len(r["data"]["candidates"]) == 2, r)
    r = wants("Gym class")
    check("naming: the full title picks one of two", r.get("code") == "CONFIRM_REQUIRED", r)
    # The requests of the review of 19 Dec 2026 (32): what worked on main still works; the two refusals are the point
    calendar(("q0", "Dentist", "20261210T100000", None, None), ("q1", "Cena con Ana", "20261211T210000", None, None),
             ("q2", "Dinner with the neighbours", "20261212T200000", None, None),
             ("q3", "Reuni\u00f3n", "20261214T090000", None, None),
             ("q4", "Reuni\u00f3n con Pedro", "20261215T090000", None, None),
             ("q5", "Gym \U0001F4AA class!", "20261216T180000", None, None),
             ("q6", "Sopar amb la Marta", "20261217T210000", None, None),
             ("q7", "Cena di lavoro", "20261218T210000", None, None),
             ("q8", "Jantar com o Jo\u00e3o", "20261219T210000", None, None),
             ("q9", "D\u00eener chez Paul", "20261220T200000", None, None),
             ("q10", "Essen mit Oma", "20261221T120000", None, None),
             ("q11", "M\u00e9dico", "20261222T100000", None, None),
             ("q12", "Old thing", "20261101T100000", None, None))
    want = {"the dentist appointment": "Dentist", "dentist appointment": "Dentist", "my dentist on friday": "Dentist",
            "dentists": "Dentist", "cena con Ana el viernes": "Cena con Ana", "cena con Ana": "Cena con Ana",
            "cena Ana viernes": "Cena con Ana", "reunion con Pedro": "Reuni\u00f3n con Pedro",
            "reuni\u00f3n con pedro ma\u00f1ana": "Reuni\u00f3n con Pedro", '"Dentist"': "Dentist",
            "gym class": "Gym \U0001F4AA class!", "gym": "Gym \U0001F4AA class!",
            "sopar amb la Marta": "Sopar amb la Marta", "sopar amb Marta": "Sopar amb la Marta",
            "cena di lavoro": "Cena di lavoro", "jantar com o jo\u00e3o": "Jantar com o Jo\u00e3o",
            "jantar com jo\u00e3o": "Jantar com o Jo\u00e3o", "d\u00eener chez Paul": "D\u00eener chez Paul",
            "diner chez paul": "D\u00eener chez Paul",
            "essen mit Oma": "Essen mit Oma", "essen mit der Oma": "Essen mit Oma",
            "m\u00e9dico": "M\u00e9dico", "el m\u00e9dico": "M\u00e9dico", "cita con el m\u00e9dico": "M\u00e9dico",
            "la cita del m\u00e9dico": "M\u00e9dico", "old thing": "Old thing",
            "dinner with the neighbours": "Dinner with the neighbours"}
    for words, title in want.items():
        r = osyr("agenda", "delete", words)
        got = (r.get("data") or {}).get("event", {}).get("title")
        check(f"review request {words!r}", r.get("code") == "CONFIRM_REQUIRED" and got == title, r)
    for words in ("Reuni\u00f3n", "dinner with Ana"):
        r = osyr("agenda", "delete", words)
        check(f"review request {words!r} is not acted on",
              r.get("code") in ("AMBIGUOUS", "NOT_FOUND") and "CONFIRM" not in str(r.get("code")), r)
    for words in ("dentst", "Termin beim Arzt", "dinner neighbors"):
        r = osyr("agenda", "delete", words)
        check(f"review request {words!r} is refused", r.get("code") == "NOT_FOUND", r)
    r = osyr("agenda", "delete", "dinner with Ana")
    check("dinner with Ana: both near events listed", r.get("code") == "NOT_FOUND"
          and sorted(e["title"] for e in r["data"]["next"]) == ["Cena con Ana", "Dinner with the neighbours"], r)
    r = osyr("agenda", "delete", "dentist friday", "--day", "friday")
    check("dentist friday with day=friday: the day decides", r.get("code") == "NOT_ON_THAT_DAY", r)
    r = osyr("agenda", "delete", "dentist thursday", "--day", "thursday")
    check("dentist thursday with day=thursday", r.get("code") == "CONFIRM_REQUIRED", r)



def main():
    days_in_words()
    reminders()
    commands()
    naming()
    tools()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
