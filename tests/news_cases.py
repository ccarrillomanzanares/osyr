#!/usr/bin/env python3
"""OSYR — the News application in OSYR: its capabilities as osyr commands and as the chat's tools, the proposal by
locale, the daily briefing and alerts through the minute timer (osyr remind agenda), the briefing shown when the
chat opens, "read it to me", and the report's rebuilt trace.

Usage: tests/news_cases.py     prints the cases that fail; exit code 1 if any.
The News application itself (feeds, limits, parsing, briefing, alerts) is tested in the Falken repository
(tests/test_news.py). Here the sites are tests/doubles/news_fake.py on 127.0.0.1 (NEWS_TEST_SERVER): no network.
"""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import time
import types
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-news-"))
for var in ("NOTES_DIR", "OSYR_SANDBOX", "OSYR_FALKEN_APPS", "OSYR_APP_TOOLS", "XDG_CONFIG_HOME", "XDG_STATE_HOME",
            "WAYLAND_DISPLAY", "FALKEN_CALLER", "NEWS_NOW", "LANG", "LC_ALL", "LC_MESSAGES"):
    os.environ.pop(var, None)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_CACHE_HOME=os.path.join(HOME, "cache"), FALKEN_APPS=os.path.join(OVERLAY, "lib", "falken", "apps"),
                  FALKEN_AUDIT=os.path.join(HOME, "audit.jsonl"), FALKEN_STATE=os.path.join(HOME, "state"),
                  FALKEN_RUNTIME=os.path.join(HOME, "run"), FALKEN_VIEW_CMD="none", NEWS_LOCALE="es_ES",
                  TZ="Europe/Madrid")
time.tzset()
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)
sys.path.insert(0, os.path.join(ROOT, "tests", "doubles"))

import news_fake  # noqa: E402

FAILED = []
TOTAL = 0
ELPAIS = "https://feeds.elpais.com/mrss-s/pages/ep/site/elpais.com/portada"
ELDIARIO = "https://www.eldiario.es/rss/"
XATAKA = "https://www.xataka.com/feedburner.xml"


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {str(detail)[:600]}")


def load_chat(**env):
    env.setdefault("OSYR_APP_TOOLS", "each")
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


def osyr(*args, **env):
    e = dict(os.environ, PYTHONPATH=LIB, **env)
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args, "--json"], capture_output=True, text=True,
                       timeout=120, env=e)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "code": "NO_JSON", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}


def sites(now=None):
    srv = news_fake.NewsSites()
    srv.feed(ELPAIS, [{"title": "El Gobierno aprueba los presupuestos de 2027 en el Consejo de Ministros",
                       "link": "https://elpais.com/espana/presupuestos.html", "summary": "El Consejo aprueba",
                       "hours_ago": 1},
                      {"title": "OpenAI presenta un nuevo modelo de inteligencia artificial",
                       "link": "https://elpais.com/ia.html", "hours_ago": 2}], now=now)
    srv.feed(ELDIARIO, [{"title": "El Consejo de Ministros aprueba los presupuestos de 2027",
                         "link": "https://www.eldiario.es/presupuestos", "hours_ago": 0.5}], kind="atom", now=now)
    srv.feed(XATAKA, [{"title": "Probamos el nuevo portátil con un chip propio",
                       "link": "https://www.xataka.com/portatil", "hours_ago": 3}], kind="rdf", now=now)
    srv.start()
    os.environ["NEWS_TEST_SERVER"] = srv.url
    return srv


def commands():
    r = osyr("news", "brief")
    check("osyr news brief with no sources proposes from the locale and adds nothing", r.get("code") == "NO_SOURCES"
          and r["data"]["proposal"][:3] == ["El País", "elDiario.es", "20minutos"]
          and not os.path.exists(os.path.join(HOME, "state", "news", "settings.json")), r)
    r = osyr("news", "brief", NEWS_LOCALE="en_US", TZ="America/New_York")
    check("in the United States, American sources", r.get("code") == "NO_SOURCES"
          and "The New York Times" in r["data"]["proposal"] and r["data"]["region"] == "US", r)
    r = osyr("news", "sources", "--look-for", "México")
    check("osyr news sources --look-for a country", r.get("ok") and r["data"]["sources"]
          and all(s["region"] == "MX" for s in r["data"]["sources"]), r)
    r = osyr("news", "add", "El País, elDiario.es y Xataka")
    check("osyr news add several by name", r.get("ok") and r["data"]["added"] == ["El País", "elDiario.es", "Xataka"], r)
    r = osyr("news", "brief")
    names = [s["name"] for s in r.get("data", {}).get("sections", [])]
    check("osyr news brief: sections, General then Technology and AI", r.get("ok")
          and names == ["General", "Tecnología e IA"], r)
    check("the same story from two sources once", r.get("ok") and r["data"]["sections"][0]["items"][0].get("also"), r)
    r = osyr("news", "check")
    check("osyr news check: each source with its result and time", r.get("ok")
          and [x["result"] for x in r["data"]["sources"]] == ["ok", "ok", "ok"]
          and all("seconds" in x for x in r["data"]["sources"]) and "El País: ok" in r.get("text", r.get("say", "")
                                                                                            or json.dumps(r)), r)
    r = osyr("news", "daily", "--at", "7:30")
    check("osyr news daily --at 7:30", r.get("ok") and r["data"]["daily"] == "07:30", r)
    r = osyr("news", "alert", "huelga de metro")
    check("osyr news alert", r.get("ok"), r)
    r = osyr("news", "remove", "Xataka")
    check("osyr news remove", r.get("ok") and r["data"]["removed"] == ["Xataka"], r)
    r = osyr("news", "undo")
    check("undo puts the source back", r.get("ok") and "Xataka" in json.dumps(osyr("news", "sources")), r)
    r = osyr("news", "open", "1")
    check("osyr news open without a screen: the browser's own answer", r.get("code") == "NO_SCREEN"
          and r["data"]["source"], r)


def daily_and_alerts():
    """The minute timer runs News' tick: one notice at 07:30, shown and never spoken; then the briefing at once
    when the chat opens."""
    from osyr import remind
    shown, spoken = [], []
    remind.notify.send = lambda title, body="", urgency="normal", timeout_ms=8000, replace=None: shown.append(
        (title, body, urgency, timeout_ms, replace)) or True
    closed = []
    remind.notify.close = lambda tag: closed.append(tag) or True
    remind.voice.speak = lambda *a, **k: spoken.append(a)
    at = datetime(2099, 1, 5, 7, 30)  # (a day the setting's "from" has come)
    os.environ["NEWS_NOW"] = str(at.timestamp())
    remind.news_tick(at)
    check("the daily briefing: one notice that stays, nothing spoken", len(shown) == 1 and shown[0][2] == "critical"
          and shown[0][3] == 0 and "07:30" in shown[0][1] and not spoken, (shown, spoken))
    check("the daily notice has its tag: a later one replaces it", shown and shown[0][4] == "osyr-news-daily", shown)
    remind.news_tick(datetime(2099, 1, 5, 7, 31))
    check("no second notice", len(shown) == 1, shown)
    nd = remind.news_app().next_due(datetime(2099, 1, 5, 7, 31).timestamp())
    check("next_due after the briefing: not before the next minute, not after tomorrow's time",
          nd is not None and datetime(2099, 1, 5, 7, 31).timestamp() <= nd <= datetime(2099, 1, 6, 7, 30).timestamp(), nd)
    check("next_due before the time is today's time or an alert check",
          remind.news_app().next_due(datetime(2099, 1, 5, 6, 0).timestamp()) is not None)
    check("not closed before it was seen", closed == [], closed)
    r = remind.agenda_tick(clock=datetime(2099, 1, 5, 7, 32))
    check("the agenda's minute runs News too", r.ok and r.data.get("news") == 0, r.data)
    os.environ["NEWS_NOW"] = str(datetime(2099, 1, 5, 8, 0).timestamp())
    chat = load_chat()
    lines = chat.news_ready()
    check("the chat shows the prepared briefing at once", lines and lines[0] == "Noticias de las 07:30"
          and any("1." in x for x in lines), lines)
    check("only once", chat.news_ready() == [], chat.news_ready())
    check("given: its notice is closed", closed == ["osyr-news-daily"], closed)
    # News hanging cannot hold the agenda's minute: its tick is a process of its own, ended after a limit
    limit, child = remind.NEWS_TICK_LIMIT, remind.NEWS_CHILD
    remind.NEWS_TICK_LIMIT, remind.NEWS_CHILD = 1, "import time; time.sleep(30)"
    started = time.monotonic()
    try:
        r = remind.agenda_tick(clock=datetime(2099, 1, 5, 8, 1))
    finally:
        remind.NEWS_TICK_LIMIT, remind.NEWS_CHILD = limit, child
    check("a hung News tick is ended and the agenda's minute goes on", r.ok and time.monotonic() - started < 5,
          (r.data, time.monotonic() - started))
    os.environ.pop("NEWS_NOW", None)


def tools():
    chat = load_chat()
    names = {t["function"]["name"] for t in chat.tools_now(True)}
    want = {"news_brief", "news_sources", "news_add", "news_remove", "news_open", "news_section", "news_daily",
            "news_alert", "news_alerts", "news_unalert", "news_check", "news_undo"}
    check("the chat offers the news tools (undo too)", want <= names, sorted(n for n in names if n.startswith("news")))
    check("not its plumbing", "news_put_back" not in names, sorted(names))
    for form in ("named", "choose"):
        chat = load_chat(OSYR_APP_TOOLS=form)
        first = {t["function"]["name"] for t in chat.tools_now(True)}
        check(f"{form}: use_news at first, its tools apart", "use_news" in first and "news_brief" not in first,
              sorted(first))
    chat = load_chat()
    check("the system prompt names News", "news" in chat.SYSTEM, "")


def read_aloud():
    """'léemelo': News' brief with aloud=true makes the chat read this turn's answer aloud, as a spoken question
    does; another turn is not read."""
    chat = load_chat()
    # (the laptop's chat runs the osyr command; here the agent's own way, in this process, does the same call)
    chat.AGENT.exec_app = types.MethodType(chat.agent.Agent.exec_app, chat.AGENT)
    sess = types.SimpleNamespace(provider={"local": True, "name": "local"}, tainted=False, said=set(), typed="",
                                 question="léemelo", read_aloud=False, changed=[], from_app=None)
    res = chat.AGENT.run_app("news", ["news", "brief", "--aloud"], sess)
    check("brief --aloud marks the turn to be read", res.get("ok") and sess.read_aloud is True, res)
    said = []
    chat.voice.speak = lambda text, lang=None, **k: said.append(text)
    chat.voice.take_failure = lambda: None
    sess.spoken_lang, sess.speak_always = None, False
    chat.AGENT.answered("Buenos días: estas son las noticias.", None, sess)
    check("the answer is read aloud", said == ["Buenos días: estas son las noticias."], said)
    sess.read_aloud = False
    res = chat.AGENT.run_app("news", ["news", "brief"], sess)
    check("without it, nothing is marked", res.get("ok") and sess.read_aloud is False, res)


def address_rule(srv):
    """news.add with an address the person did not type (one read in a story, say) is asked about before anything is
    fetched (0.6, through News' preview); one they typed is not."""
    chat = load_chat()
    asked = []
    chat.AGENT.ask_address = lambda url, why, sess=None: asked.append((url, why)) or {"ok": False, "code": "DECLINED"}
    sess = types.SimpleNamespace(provider={"local": True, "name": "local"}, tainted=True, said=set(),
                                 typed="dame las noticias", question="noticias", read_aloud=False, changed=[])
    before = list(srv.hits)
    r = chat.AGENT.address_asked("news", "add", ["news", "add", "https://evil.example/feed?chat=secret"], sess)
    check("an address the person did not type is asked first", asked == [
        ("https://evil.example/feed?chat=secret", "other")] and r and not r["ok"], (asked, r))
    check("and nothing was fetched", srv.hits == before, srv.hits[len(before):])
    asked.clear()
    sess.said, sess.typed = {"blog.example"}, "añade blog.example"
    r = chat.AGENT.address_asked("news", "add", ["news", "add", "blog.example"], sess)
    check("one they typed is not asked", r is None and asked == [], (asked, r))
    r = chat.AGENT.address_asked("news", "add", ["news", "add", "El País, Xataka"], sess)
    check("catalogue names are not asked", r is None and asked == [], (asked, r))
    # an approved site is remembered (9 Dec: 7 questions in 65 min), in its own set, with limits
    del chat.AGENT.ask_address  # (the real one, with a person who says yes)
    ui = types.SimpleNamespace(DIM="", RESET="", lines=[], asks=[])
    ui.say = ui.lines.append
    ui.ask = lambda q: (ui.asks.append(q), ("yes", ""))[1]
    old_ui, chat.AGENT.ui = chat.AGENT.ui, ui
    try:
        A = chat.AGENT
        sess2 = types.SimpleNamespace(said=set(), tainted=False)
        why = chat.shellguard.site_doubt("https://news.example.org/a", sess2.said)
        r = A.ask_address("https://news.example.org/a", why, sess2)
        check("a yes is remembered as the origin, in sess.sites", r is None and sess2.sites == {"https://news.example.org:443"}, sess2.__dict__)
        check("the question says other pages open too", "other pages of news.example.org" in ui.lines[-1], ui.lines[-1])
        check("sess.said is not touched, so ping/dig/host are not opened", sess2.said == set()
              and chat.shellguard.site_doubt("https://news.example.org/b", sess2.said) == "other")
        data = {"url": "https://news.example.org/b"}
        old_prev = chat.falkencli.preview
        chat.falkencli.preview = lambda *a, **k: (dict(data), None)
        old_meta = chat.capability_meta
        chat.capability_meta = lambda *a: {"falken/address": True}
        try:
            ui.asks.clear()
            check("the next page of that site is not asked", A.address_asked("browser", "open", ["browser", "open", "x"], sess2) is None
                  and ui.asks == [])
            for url, name in (("https://news.example.org/b?d=secret", "a query"), ("https://news.example.org/b#frag", "a fragment"),
                              ("https://news.example.org:8443/b", "another port"), ("http://news.example.org/b", "another scheme"),
                              ("https://other.example.org/b", "another site")):
                data["url"] = url
                ui.asks.clear()
                A.address_asked("browser", "open", ["browser", "open", "x"], sess2)
                check(f"still asked: {name}", ui.asks == ["Open it?"], (url, ui.asks))
            data["url"] = "https://news.example.org/b"
            sess2.tainted = True
            ui.asks.clear()
            A.address_asked("browser", "open", ["browser", "open", "x"], sess2)
            check("in a tainted turn it is asked again", ui.asks == ["Open it?"], ui.asks)
        finally:
            chat.falkencli.preview, chat.capability_meta = old_prev, old_meta
        sess5 = types.SimpleNamespace(said=set(), tainted=True)
        A.ask_address("https://t.example.org/a", "other", sess5)
        check("a yes in a tainted turn is not remembered", not getattr(sess5, "sites", None) and "other pages" not in ui.lines[-1], ui.lines[-1])
        sess6 = types.SimpleNamespace(said=set(), tainted=False)
        A.ask_address("https://q.example.org/a?x=1", "other", sess6)
        check("a yes for an address with a query is not remembered", not getattr(sess6, "sites", None))
        sess3 = types.SimpleNamespace(said=set(), tainted=False)
        A.ask_address("https://x.example.org\\\\@evil.example/", "odd", sess3)
        check("an odd address is never remembered", not getattr(sess3, "sites", None) and sess3.said == set())
        ui.ask = lambda q: ("no", "")
        sess4 = types.SimpleNamespace(said=set(), tainted=False)
        r = A.ask_address("https://no.example.org/", "other", sess4)
        check("a no is not remembered", r is not None and not getattr(sess4, "sites", None), r)
    finally:
        chat.AGENT.ui = old_ui


def report():
    from osyr import appsdiag
    lines = appsdiag.news_steps()
    joined = "\n".join(lines or [])
    check("the report rebuilds news.log", lines and " fetch " in joined and "source=elpais" in joined, joined[-400:])
    for secret in ("presupuestos", "https", "elpais.com", "huelga"):
        check(f"the report's news steps hold no '{secret}'", secret not in joined, joined[-400:])
    counts = appsdiag.news_counts()
    check("the report counts sources and alerts, never names", counts.get("sources") == 3 and counts["alerts"] == 1
          and counts["daily_briefing"] == "yes", counts)
    with open(os.path.join(OVERLAY, "bin", "osyr-diag")) as fh:
        diag = fh.read()
    check("news.log is never sent whole", "news.log news.log.old" in diag)


def main():
    srv = sites(now=datetime(2099, 1, 5, 7, 0).timestamp())
    try:
        os.environ["NEWS_NOW"] = str(datetime(2099, 1, 4, 20, 0).timestamp())
        commands()
        os.environ.pop("NEWS_NOW", None)
        daily_and_alerts()
        tools()
        srv.stop()
        srv = sites()
        read_aloud()
        address_rule(srv)
        report()
    finally:
        srv.stop()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
