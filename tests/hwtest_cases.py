#!/usr/bin/env python3
"""OSYR — osyr-hwtest's web test: OSYR Browser used as the person's own terminal commands use it (open, read, tabs),
its window, the pages it opens, the tabs it closes, and the closing of the browser for the cookie check.

Usage: tests/hwtest_cases.py     prints the cases that fail; exit code 1 if any.
No browser runs here: `osyr browser ...`, sway and the launcher are stand-ins that answer as the application does.
"""
import contextlib
import importlib.machinery
import io
import os
import sys
import tempfile
import time
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
sys.path.insert(0, os.path.join(OVERLAY, "lib", "osyr"))
os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp(prefix="osyr-hwtest-cases-")

TOTAL, FAILED = 0, []


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}"[:900])


def load():
    loader = importlib.machinery.SourceFileLoader("osyr_hwtest_t", os.path.join(OVERLAY, "bin", "osyr-hwtest"))
    hw = types.ModuleType(loader.name)
    loader.exec_module(hw)
    hw.READ_EVERY = 0
    hw.time = types.SimpleNamespace(time=time.time, sleep=lambda secs: None, strftime=time.strftime)
    return hw


def ok(**data):
    return {"ok": True, "code": "OK", "data": data}


def no(code, hint=""):
    return {"ok": False, "code": code, "data": {}, "hint": hint}


def said(text, url, items=()):
    return ok(text=text, url=url, items=list(items))


OPENED = ok(url="x", engine="firefox")   # (the person's own open: the address was handed over, nothing read)


def reading(hw, answers, ready_wait=30):
    """osyr_json answering from a list; the calls made."""
    calls = []

    def osyr_json(*args, timeout=60):
        calls.append(args[:2])
        return answers.pop(0)
    hw.osyr_json, hw.READY_WAIT = osyr_json, ready_wait
    hw.results.clear()
    return calls


def results(hw, test):
    return [(r["state"], r["detail"]) for r in hw.results if r["test"] == test]


def step(hw, fn):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn()


def pages(hw):
    url = "https://ccmai.org/osyr/?m=1"
    page = said("OSYR, an operating system", url)
    calls = reading(hw, [OPENED, page])
    r, came, took = step(hw, lambda: hw.open_page(url, "OSYR"))
    check("the person's open hands the address over and the page is then read", came and r is page
          and calls == [("browser", "open"), ("browser", "read")], (r, calls))
    calls = reading(hw, [OPENED, no("BROWSER_NOT_OPEN"), no("PAGE_NOT_READY"), said("old", "https://old.example/"), page])
    r, came, _ = step(hw, lambda: hw.open_page(url, "OSYR"))
    check("a browser still starting and another page are read past", came and len(calls) == 5, (r, calls))
    calls = reading(hw, [OPENED, no("NEEDS_GRANT"), page])
    r, came, _ = step(hw, lambda: hw.open_page(url, "OSYR"))
    check("a refusal is the answer at once, and says to run it in a terminal",
          not came and len(calls) == 2 and "terminal" in hw.why_not(r), (r, calls))
    calls = reading(hw, [no("APP_NO_SESSION", "no screen"), page])
    r, came, _ = step(hw, lambda: hw.open_page(url, "OSYR"))
    check("a failed open is not read", not came and r["code"] == "APP_NO_SESSION" and len(calls) == 1
          and "no screen" in hw.why_not(r), (r, calls))
    calls = reading(hw, [ok(url=url, delivered=False), page])
    r, came, _ = step(hw, lambda: hw.open_page(url, "OSYR"))
    check("an address the browser was not given is said", not came and r["code"] == "ADDRESS_NOT_DELIVERED"
          and len(calls) == 1, (r, calls))
    calls = reading(hw, [OPENED, no("PAGE_NOT_READABLE")], ready_wait=0)
    r, came, _ = step(hw, lambda: hw.open_page(url, "OSYR"))
    check("a page that never comes fails with the last answer", not came and r["code"] == "PAGE_NOT_READABLE", r)
    check("the page's address is the one opened (host and the start of the path)",
          hw.there(page, url) and not hw.there(said("x", "https://ccmai.org/other"), url) and not hw.there(ok(), url)
          and hw.there(said("x", "http://localhost:1/x.html?s=3"), "http://127.0.0.1:1/x.html?s=1"))


def tabs(hw):
    marks = ["osyr_hwtest=1_2", "//127.0.0.1:5/"]
    mine = [{"tab": 1, "url": "https://bank.example/"}, {"tab": 2, "url": "https://ccmai.org/osyr/"},
            {"tab": 3, "url": "https://ccmai.org/osyr/?osyr_hwtest=1_2"}, {"tab": 4, "url": "http://127.0.0.1:5/c.html"}]
    calls = []

    def osyr_json(*args, timeout=60):
        calls.append(args)
        if args == ("browser", "tabs"):
            return ok(tabs=[dict(t, tab=i) for i, t in enumerate(mine, 1)])
        n = int(args[3])
        if "--confirm" not in args:
            return dict(no("CONFIRM_REQUIRED"), confirm=f"tok{n}")
        assert args[5] == f"tok{n}"
        del mine[n - 1]
        return ok()
    hw.osyr_json = osyr_json
    hw.results.clear()
    step(hw, lambda: hw.close_test_tabs(marks))
    check("only the test's tabs are closed, each confirmed; the person's (the same page too) stay",
          [t["url"] for t in mine] == ["https://bank.example/", "https://ccmai.org/osyr/"] and not hw.results,
          (mine, calls, hw.results))
    mine[:] = [{"tab": 1, "url": "http://127.0.0.1:5/c.html"}]
    hw.osyr_json = lambda *a, **k: ok(tabs=list(mine)) if a == ("browser", "tabs") else no("FIREFOX_NO_SWITCH", "a dialog")
    step(hw, lambda: hw.close_test_tabs(marks))
    check("a tab that does not close is said", results(hw, "web-tabs") and results(hw, "web-tabs")[0][0] == "warn"
          and "a dialog" in results(hw, "web-tabs")[0][1], hw.results)


def cookie(hw):
    url = "http://127.0.0.1:1/cookie.html"
    quits, asked = [], []

    def page(word):
        def answer(*a, **k):
            return word
        return answer
    for was_open, yes, want_state, want_quit in ((False, None, "ok", 1), (True, True, "ok", 1),
                                                 (True, False, "skip", 0), (True, None, "skip", 0)):
        del quits[:], asked[:]
        words = ["COOKIE-SET", "COOKIE-KEPT"]
        hw.open_page = lambda *a, **k: ({"ok": True, "data": {"text": words.pop(0)}}, True, "1 s")
        hw.close_test_tabs = lambda marks: None
        hw.quit_browser = lambda: quits.append(1) or ""
        hw.ask = lambda q: asked.append(q) or yes
        hw.results.clear()
        step(hw, lambda: hw.t_web_cookie(url, [], was_open))
        check(f"web-cookie, browser open before={was_open}, answer={yes}",
              results(hw, "web-cookie")[0][0] == want_state and len(quits) == want_quit
              and len(asked) == int(was_open), (hw.results, quits, asked))
    words = ["COOKIE-SET", "COOKIE-SET"]
    hw.open_page = lambda *a, **k: ({"ok": True, "data": {"text": words.pop(0)}}, True, "1 s")
    hw.results.clear()
    step(hw, lambda: hw.t_web_cookie(url, [], False))
    check("web-cookie: lost cookies are a warning", results(hw, "web-cookie")[0][0] == "warn"
          and "lost" in results(hw, "web-cookie")[0][1], hw.results)
    hw.quit_browser = lambda: "STILL_RUNNING"
    words = ["COOKIE-SET"]
    hw.results.clear()
    step(hw, lambda: hw.t_web_cookie(url, [], False))
    check("web-cookie: a browser that does not close is said", "did not close: STILL_RUNNING"
          in results(hw, "web-cookie")[0][1], hw.results)


def whole_test():
    """t_web: the window, the pages, and the browser left as it was found."""
    for before, window_ws, state in ((False, "2", "ok"), (True, "5", "warn")):
        hw = load()
        quits, closed, opened = [], [], []
        hw.sh = lambda args, timeout=30: (quits.append(list(args)) if args[0] == hw.BROWSER_LAUNCHER else None) \
            or ((0, "", "") if args[0] == hw.BROWSER_LAUNCHER else (1, "", "no ffmpeg here"))
        browser = [("osyr-browser", window_ws, "splith")]
        hw.sway_windows = lambda: [("foot", "1", "splith")] + (browser if before or opened else [])
        hw.open_page = lambda url, want, timeout=120: opened.append(url) or (
            said("OSYR", url), True, "1 s")
        hw.t_web_cookie = lambda url, marks, was_open: closed.append(("cookie", was_open))
        hw.t_web_cross_site = lambda url: None
        hw.close_test_tabs = lambda marks: closed.append(("close", list(marks)))
        step(hw, hw.t_web)
        check(f"web-window with the browser on workspace {window_ws}", results(hw, "web-window")[0][0] == state,
              hw.results)
        check(f"browser open before={before}: the cookie check is told, the test's tabs are closed by their marks",
              closed[0] == ("cookie", before) and closed[-1][0] == "close" and len(closed[-1][1]) == 3
              and closed[-1][1][0] in opened[0], closed)
        check(f"browser open before={before}: closed at the end only when the test started it",
              quits == ([] if before else [[hw.BROWSER_LAUNCHER, "--quit"]]), quits)


def media(hw):
    url = "http://127.0.0.1:1/media.html"

    def playing(text):
        return said(text, url, ["3 button: Play sound"])
    hw.AUTO = True
    calls = reading(hw, [OPENED, playing('CODECS {"h264": "probably", "aac": "probably"} VIDEO t=3.0 w=640'),
                         playing('CODECS {"h264": "probably", "aac": "probably"} VIDEO t=3.0 w=640')])
    step(hw, lambda: hw.t_web_media_page(url))
    check("web-video: the media page is read and the video plays; with --auto the sound is skipped, nothing pressed",
          results(hw, "web-video")[0][0] == "ok" and results(hw, "web-codecs")[0][0] == "ok"
          and results(hw, "web-audio") == [("skip", "not tested: it needs a person's click")]
          and ("browser", "press") not in calls, (hw.results, calls))
    hw.MEDIA_WAIT = 0
    reading(hw, [OPENED, playing("CODECS {} VIDEO t=0.0 w=0"), playing("CODECS {}\n\nVIDEO t=0.0 w=0")])
    step(hw, lambda: hw.t_web_media_page(url))
    check("web-video: a video that never starts fails, its page's words on one line",
          results(hw, "web-video")[0][0] == "fail" and "\n" not in results(hw, "web-video")[0][1], hw.results)
    hw.MEDIA_WAIT = 30


def cross_site(hw):
    url = "http://127.0.0.1:1/xsite.html?s=1"
    reading(hw, [OPENED, said("XSITE-STEP-1", url), said("XSITE-DONE", "http://localhost:1/xsite.html?s=3")])
    step(hw, lambda: hw.t_web_cross_site(url))
    check("web-cross-site: read until the last page", results(hw, "web-cross-site")[0][0] == "ok", hw.results)
    reading(hw, [OPENED, said("XSITE-STEP-1", url)], ready_wait=0)
    step(hw, lambda: hw.t_web_cross_site(url))
    check("web-cross-site: a tab stuck on the first page fails", results(hw, "web-cross-site")[0][0] == "fail"
          and "XSITE-STEP-1" in results(hw, "web-cross-site")[0][1], hw.results)
    check("web-cross-site: the page goes to the other site, back, and there again",
          "'http://localhost:' + location.port" in hw.XSITE_HTML and "history.back()" in hw.XSITE_HTML
          and "XSITE-DONE" in hw.XSITE_HTML)


def main():
    hw = load()
    pages(hw)
    tabs(load())
    cookie(load())
    whole_test()
    media(load())
    cross_site(load())
    source = open(os.path.join(OVERLAY, "bin", "osyr-hwtest")).read()
    check("nothing of the old browser is left", not any(w in source for w in ("cog", "OSYR_BROWSER_KEEP",
                                                                            "browser-engine")))
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
