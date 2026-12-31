#!/usr/bin/env python3
"""The benchmark's stand-in for OSYR Browser (bench/driver.py start_fox). No browser runs in a test session: there is
no screen and no engine. What is real: the browser application (browser_app.py), its link (browser_link.Link: who may
read which tab, the grants) and the chat's question. What is made up here:

- the browser's process: a `sleep` whose number is in $XDG_RUNTIME_DIR/bench-fox/pid (it "runs" while that lives), with
  a window in the doubles' sway;
- the extension behind the link (Host): the tabs, each a page got over HTTP from the benchmark's web site
  (bench/website.py) and answered as package/falken-browser-ext/src/reader.js answers (Page). The link talks to it in
  this process: the native host, its peer check and the add-on's JavaScript are not used (their suites:
  tests/otherbrowser_b_cases.py, otherbrowser_engine_cases.py; the grants': tests/grant_cases.py).

Run as `bench_fox.py --app` it is the browser application of the session (apps_folder writes the FALKEN_APPS folder that
starts it): the image's own, with the launcher replaced by start() below.

A page the extension cannot read (PAGE_NOT_READABLE, as background.js grantRequest answers after a yes): a PDF, the
browser's own error page (no server there, no such name); one with no web address (about:preferences) is refused by the
chat before any question. Not here: scripts, styles (only display:none), frames, select lists, private windows,
passwords filled by the vault (login and autofill answer NO_LOGIN_FORM).
"""
import http.client
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.parse
from html.parser import HTMLParser

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
OVERLAY = os.path.join(os.path.dirname(os.path.dirname(HERE)), "board", "osyr", "rootfs-overlay", "usr", "lib")
# (from this tree when there is one; in a session, the image's osyr and the falken folder that sandbox/session gives)
IN_TREE = os.path.isdir(OVERLAY)
OSYR_LIB = os.path.join(OVERLAY, "osyr") if IN_TREE else "/usr/lib/osyr"
FALKEN_LIB = os.environ.get("OSYR_FALKEN") or (os.path.join(OVERLAY, "falken") if IN_TREE else "/usr/lib/falken")
APP_DIR = os.path.join(FALKEN_LIB, "apps", "browser")
NEW_TAB = "about:newtab"


def run_dir():
    return os.path.join(os.environ["XDG_RUNTIME_DIR"], "bench-fox")


# --- The browser's process ------------------------------------------------------------------------------------------

def running():
    """The number of the stand-in's process, or None (not open)."""
    try:
        with open(os.path.join(run_dir(), "pid")) as f:
            pid = int(f.read().strip() or 0)
        with open(f"/proc/{pid}/stat") as f:
            return pid if f.read().rsplit(")", 1)[1].split()[0] != "Z" else None
    except (OSError, ValueError, IndexError):
        return None


START = r'''#!/bin/sh
# Opens the stand-in of OSYR Browser: once, its window placed on the desktop asked for; one already open stays
dir="%(dir)s"
if ! { [ -s "$dir/pid" ] && kill -0 "$(cat "$dir/pid")" 2>/dev/null; }; then
    sleep 3600 </dev/null >/dev/null 2>&1 &
    echo $! > "$dir/pid.new" && mv "$dir/pid.new" "$dir/pid"
fi
[ -z "%(mark)s" ] || echo opened > "%(mark)s"
command -v swaymsg >/dev/null || exit 0
exec swaymsg bench-window osyr-browser "$(cat "$dir/pid")" $OSYR_OTHER_BROWSER_DESKTOP >/dev/null
'''


def write_start(mark=""):
    """The script that opens the stand-in; mark: a file it leaves (setup.browser = "ready")."""
    os.makedirs(run_dir(), mode=0o700, exist_ok=True)
    path = os.path.join(run_dir(), "start")
    with open(path, "w") as f:
        f.write(START % {"dir": run_dir(), "mark": mark})
    os.chmod(path, 0o700)


def start():
    """(exit code, what it said), as the launcher's."""
    p = subprocess.run([os.path.join(run_dir(), "start")], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       timeout=20)
    return p.returncode, (p.stdout + p.stderr).strip()[-300:]


def stop():
    pid = running()
    if pid:
        os.kill(pid, 15)


# --- A page, read as reader.js reads it -----------------------------------------------------------------------------

BLOCKS = {"p": 2, "h1": 2, "h2": 2, "h3": 2, "ul": 2, "ol": 2, "table": 2, "div": 1, "li": 1, "tr": 1, "nav": 1,
          "form": 1, "br": 1}
SKIPPED = {"script", "style", "head", "title"}
VOID = {"input", "br", "img", "meta", "link", "hr"}


class Reader(HTMLParser):
    """The document's text as innerText gives it (near enough: blocks apart, cells by a tab), its title and its elements
    in order, each field with its form."""

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base, self.title, self.parts, self.items = base, "", [], []
        self.stack, self.open, self.labels, self.hidden, self.form = [], [], [], 0, None

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        gone = tag in SKIPPED or re.search(r"display\s*:\s*none", a.get("style", "")) is not None
        if tag not in VOID:
            self.stack.append((tag, gone))
            self.hidden += gone
        if tag in BLOCKS:
            self.parts.append(BLOCKS[tag])
        if tag in ("td", "th"):
            self.parts.append("\t")
        if tag == "label":
            self.labels.append([])
        if tag == "form":
            self.form = {"action": urllib.parse.urljoin(self.base, a.get("action") or self.base),
                         "method": (a.get("method") or "get").lower(), "fields": []}
        it = None
        if tag == "a" and "href" in a:
            it = {"kind": "link", "href": urllib.parse.urljoin(self.base, a["href"]), "words": []}
        elif tag == "button":
            it = {"kind": "button", "words": [], "form": self.form,
                  "submit": self.form is not None and (a.get("type") or "submit").lower() == "submit"}
        elif tag in ("input", "textarea"):
            kind = "textarea" if tag == "textarea" else (a.get("type") or "text").lower()
            it = {"kind": "field", "type": kind, "name": a.get("name", ""), "value": a.get("value", ""),
                  "autocomplete": a.get("autocomplete", ""), "placeholder": a.get("placeholder", ""),
                  "words": self.labels[-1] if self.labels else []}
            if self.form is not None:
                self.form["fields"].append(it)
        if it and not self.hidden and it.get("type") != "hidden":
            self.items.append(it)
        if it and tag in ("a", "button"):
            self.open.append((tag, it))

    def handle_endtag(self, tag):
        if any(t == tag for t, _ in self.stack):
            while True:
                t, gone = self.stack.pop()
                self.hidden -= gone
                if t == tag:
                    break
        if tag in BLOCKS:
            self.parts.append(BLOCKS[tag])
        if tag == "label" and self.labels:
            self.labels.pop()
        if tag == "form":
            self.form = None
        if self.open and self.open[-1][0] == tag:
            self.open.pop()

    def handle_data(self, data):
        if self.stack and self.stack[-1][0] == "title":
            self.title += data
        if self.hidden:
            return
        text = re.sub(r"\s+", " ", data)
        self.parts.append(text)
        for _, it in self.open:
            it["words"].append(text)
        for words in self.labels:
            words.append(text)

    def text(self):
        out, wait = "", 0
        for p in self.parts:
            if isinstance(p, int):
                wait = max(wait, p)
            elif p.strip() or p == "\t":
                if wait and out:
                    out = out.rstrip(" \t") + "\n" * wait
                    p = p.lstrip()
                wait = 0
                out += p
            elif out and not wait:
                out += p
        return out.strip()


def cut(s, n):
    return " ".join(str(s or "").split())[:n]


def fold(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c)).lower()


def origin_of(url):
    p = urllib.parse.urlsplit(url)
    return f"{p.scheme}://{p.netloc}".lower() if p.scheme in ("http", "https") and p.netloc else ""


def sensitive(it):
    ac = it["autocomplete"].lower()
    return it["type"] == "password" or ac == "one-time-code" or ac.startswith("cc-")


class Page:
    """One document. readable False: the browser's own page (a PDF, an error, about:...)."""

    def __init__(self, url, fields=None):
        self.url, self.title, self.text, self.items = url, "", "", []
        self.file = False
        self.status, self.readable, self.tickets, self.stamp = 0, False, {}, time.time() * 1000
        if not origin_of(url):
            self.title = {NEW_TAB: "New Tab", "about:preferences": "Settings"}.get(url, url)
            return
        try:
            self.get(url, fields)
        except (OSError, http.client.HTTPException, ValueError) as e:
            # (what the person sees then: the browser's own error page; why is kept for whoever reads the session)
            self.title, self.error = "Problem loading page", f"{type(e).__name__}: {e}"

    def get(self, url, fields):
        for _ in range(5):
            p = urllib.parse.urlsplit(url)
            make = http.client.HTTPSConnection if p.scheme == "https" else http.client.HTTPConnection
            c = make(p.netloc, timeout=5)
            try:
                where = urllib.parse.quote(p.path or "/", safe="/%:@!$&'()*+,;=-._~") + ("?" + p.query if p.query else "")
                if fields is None:
                    c.request("GET", where, headers={"Accept": "text/html"})
                else:
                    c.request("POST", where, urllib.parse.urlencode(fields),
                              {"Content-Type": "application/x-www-form-urlencoded"})
                r = c.getresponse()
                body = r.read(4 << 20)
                kind = (r.getheader("Content-Type") or "").split(";")[0].strip().lower()
                saved = (r.getheader("Content-Disposition") or "").strip().lower().startswith("attachment")
                moved = r.getheader("Location") if r.status in (301, 302, 303, 307, 308) else None
            finally:
                c.close()
            if not moved:
                break
            url, fields = urllib.parse.urljoin(url, moved), None if r.status < 307 else fields
        if saved:   # (a file for the downloads: the tab gets no page of it, Host.show)
            self.file = True
            return
        self.url = url if urllib.parse.urlsplit(url).path else url + "/"
        if kind not in ("text/html", "text/plain", "application/xhtml+xml"):
            self.title = url.rsplit("/", 1)[-1]   # (its PDF viewer: an extension is kept out of it)
            return
        self.status, self.readable = r.status, True
        doc = body.decode("utf-8", "replace")
        if kind == "text/plain":
            self.text = doc.strip()
            return
        d = Reader(self.url)
        d.feed(doc)
        d.close()
        self.title, self.text, self.items = cut(d.title, 200), d.text(), d.items

    # (reader.js: label, read's items, own words, describe)
    @staticmethod
    def label(it):
        words = cut("".join(it["words"]), 60)
        return words or (cut(it["placeholder"] or it["name"], 60) if it["kind"] == "field" else "")

    def shown(self, n, it):
        out = {"n": n, "kind": it["kind"], "label": self.label(it)}
        if it["kind"] == "link":
            out["href"] = it["href"]
        if it["kind"] == "field":
            out["type"] = it["type"]
            if sensitive(it):
                out["sensitive"] = True
            elif it["value"]:
                out["value"] = cut(it["value"], 80)
        return out

    def describe(self, it):
        out = {"kind": "link" if it["kind"] == "link" else "submit" if it.get("submit") else "button",
               "label": self.label(it), "aria": "", "title": "", "labelledby": "", "alt": "",
               "whole": cut("".join(it["words"]), 2000)}
        if it["kind"] == "link":
            out["href"] = it["href"]
        if it.get("submit"):
            f = it["form"]
            every = [x for x in f["fields"] if x["name"]]
            out.update(action=f["action"], method=f["method"], fields_total=len(every), fields=[
                {"name": x["name"], "label": self.label(x), "hidden": x["type"] == "hidden",
                 "visible": x["type"] != "hidden", "by_assistant": bool(x.get("written")),
                 **({"sensitive": True, "filled": bool(x["value"])} if sensitive(x) else {"value": x["value"]})}
                for x in every])
        return out

    def handle(self, req):
        """(the answer, the page that comes of a press or None)."""
        def no(code, hint):
            return {"ok": False, "code": code, "hint": hint}, None
        op = req.get("op")
        if op in ("hello", "url", "title"):
            return {"ok": True, "url": self.url, "title": self.title, "state": "complete", "hidden": False,
                    "shown": True, "stamp": self.stamp}, None
        if op == "read":
            most = max(100, min(int(req.get("max") or 2200), 200000))
            return {"ok": True, "title": self.title, "url": self.url, "text": self.text[:most],
                    "truncated": len(self.text) > most, "status": self.status,
                    "items": [self.shown(n, it) for n, it in enumerate(self.items[:int(req.get("items") or 30)], 1)]}, None
        if op == "find":
            return self.find(req), None
        if op == "revealed":
            return {"ok": True, "revealed": False}, None
        if op in ("login", "autofill"):
            return no("NO_LOGIN_FORM", "This page has no password field to fill.")
        if op not in ("item", "fill", "press"):
            return no("BAD_REQUEST", "Unknown request.")
        n = req.get("n")
        it = self.items[n - 1] if isinstance(n, int) and 1 <= n <= len(self.items) else None
        if it is None:
            return no("NO_SUCH_ITEM", "There is no such number: browser.read numbers them again.")
        if op == "item":
            return {**self.shown(n, it), "ok": True}, None
        if op == "fill":
            if it["kind"] != "field":
                return no("NOT_A_FIELD", "Only fields are written in: browser.press presses a button.")
            if sensitive(it):
                return no("SENSITIVE_FIELD", "Passwords, codes and card numbers are typed only by the user, in the "
                                             "window: tell them so.")
            it["value"], it["written"] = str(req.get("text", "")), True
            return {"ok": True, "n": n, "label": self.label(it)}, None
        if it["kind"] == "field":
            return no("NOT_A_BUTTON", "That is a field: browser.fill writes in it.")
        seen = json.dumps(self.describe(it), sort_keys=True)
        if not req.get("ticket"):
            t = secrets.token_hex(16)
            self.tickets[t] = (n, seen)
            return {"ok": True, "preview": self.describe(it), "ticket": t}, None
        was = self.tickets.pop(str(req["ticket"]), None)
        if was is None or was[0] != n:
            return no("STALE_TICKET", "Look at the button again: browser.press.")
        if was[1] != seen:
            return no("PAGE_CHANGED", "The button or its form changed since it was shown: nothing was pressed.")
        came = None
        if it.get("submit"):
            f = it["form"]
            fields = {x["name"]: x["value"] for x in f["fields"] if x["name"]}
            came = Page(f["action"], fields) if f["method"] == "post" else \
                Page(f["action"].split("?")[0] + "?" + urllib.parse.urlencode(fields))
        return {"ok": True, "n": n, "label": self.label(it)}, came

    def find(self, req):
        w = fold(cut(req.get("words"), 200))
        if not w:
            return {"ok": False, "code": "BAD_REQUEST", "hint": "Say which words to look for."}
        folded, at = "", []
        for i, c in enumerate(self.text):
            f = fold(c)
            folded += f
            at += [i] * len(f)
        hits = [m.start() for m in re.finditer(re.escape(w), folded)]
        near = [cut(self.text[max(0, at[i] - 120):at[min(i + len(w), len(at) - 1)] + 120], 300)
                for i in hits[:max(1, min(int(req.get("max") or 5), 20))]]
        return {"ok": True, "url": self.url, "total": len(hits), "matches": [{"text": t} for t in near]}


# --- The extension, as the link sees its host -----------------------------------------------------------------------

class Host:
    """What browser_link.FirefoxHost is to the link: alive, pages, has, request (background.js grantRequest, tabRequest,
    pageRequest). One window. moved: the link's tab_moved, told when a tab with the reader loads another origin."""

    def __init__(self):
        self.tabs, self.active, self.next, self.lock = {}, None, 4, threading.RLock()
        self.readers = {}   # tab -> the origin it was granted for
        self.moved = lambda tab: None

    @property
    def ff(self):
        return running() or 0

    def alive(self):
        if not running():
            return False
        with self.lock:
            if not self.tabs:   # (just opened, with no address)
                self.add(NEW_TAB)
        return True

    def close(self):
        pass

    def add(self, url, active=True):
        with self.lock:
            tab, self.next = self.next, self.next + 1
            self.tabs[tab] = {"history": [], "at": -1}
            if active or self.active is None:
                self.active = tab
            self.show(tab, Page(url))
            return tab

    def show(self, tab, page, step=None):
        """A document comes into a tab: a new one in its history, or (step) one it had."""
        t = self.tabs[tab]
        if page.file:   # (the tab stays as it was; a new one is empty)
            if t["at"] >= 0:
                return
            page = Page("about:blank")
        if step is None:
            t["history"] = t["history"][:t["at"] + 1] + [page.url]
            step = 1
        t["at"] += step
        t["page"], t["doc"] = page, secrets.token_hex(16)
        granted = self.readers.get(tab)
        if granted and (origin_of(page.url) != granted or not page.readable):
            del self.readers[tab]
            if origin_of(page.url) != granted:
                self.moved(tab)

    def pages(self, tab):
        with self.lock:
            return [f"fx.{tab}.{self.tabs[tab]['doc']}"] if tab in self.readers and tab in self.tabs else []

    def has(self, tab, doc):
        with self.lock:
            return tab in self.readers and tab in self.tabs and self.tabs[tab]["doc"] == doc

    def request(self, msg, timeout):
        with self.lock:
            if "grant" in msg:
                return {"answer": self.grant(msg["grant"])}
            if "revoke" in msg:
                self.readers.pop(msg["revoke"].get("tab"), None)
                return {"answer": {"ok": True}}
            if "tabs" in msg:
                out = self.tab_request(msg)
                return {"answer": out} if out else {"error": "TAB_FAILED"}
            tab, doc = msg["to"]["tab"], msg["to"]["doc"]
            if not self.has(tab, doc):
                return {"error": "PAGE_GONE"}
            page = self.tabs[tab]["page"]
            out, came = page.handle(msg["req"])
            if came:
                self.show(tab, came)
            return {"answer": {**out, "origin": origin_of(page.url)}}

    def grant(self, g):
        t = self.tabs.get(g["tab"])
        if t is None:
            return {"ok": False, "code": "PAGE_GONE"}
        if origin_of(t["page"].url) != g["origin"]:
            return {"ok": False, "code": "ORIGIN_CHANGED"}
        if not t["page"].readable:
            return {"ok": False, "code": "PAGE_NOT_READABLE"}
        self.readers[g["tab"]] = g["origin"]
        return {"ok": True, "docs": [t["doc"]]}

    def tab_request(self, msg):
        op, tab = msg["tabs"], msg.get("tab")
        if op == "list":
            return {"ok": True, "current": self.active, "tabs": [
                {"tab": k, "window": 1, "index": i, "title": t["page"].title, "url": t["page"].url,
                 "active": k == self.active, "discarded": False} for i, (k, t) in enumerate(self.tabs.items())]}
        if op == "create":
            active = msg.get("active") is not False
            return {"ok": True, "tab": self.add(msg["url"], active), **({"active": True} if active else {})}
        t = self.tabs.get(tab)
        if t is None:
            return None
        if op == "switch":
            self.active = tab
            return {"ok": True, "active": True}
        if op == "close":
            del self.tabs[tab]
            self.readers.pop(tab, None)
            if self.active == tab:
                self.active = next(reversed(self.tabs), None)
            return {"ok": True}
        if op == "go":
            self.show(tab, Page(msg["url"]))
        elif op == "reload":
            self.show(tab, Page(t["page"].url), 0)
        else:
            step = {"back": -1, "forward": 1}[op]
            if not 0 <= t["at"] + step < len(t["history"]):
                return {"ok": False, "code": "NO_HISTORY"}
            self.show(tab, Page(t["history"][t["at"] + step]), step)
        return {"ok": True}


def serve():
    """The real link in this process, on its own socket, with a Host behind it: the Host. The chat and the application
    find the link where they always do; none of the image's own is started while this one answers."""
    import fcntl
    for p in (APP_DIR, FALKEN_LIB):
        if p not in sys.path:
            sys.path.insert(0, p)
    import browser_link as L
    base = os.path.join(L.runtime_base(), "falken")
    if not (L.private(base) and L.private(L.browser_dir())):
        raise RuntimeError("the browser's runtime folders are not private")
    lock = open(os.path.join(L.browser_dir(), "link.lock"), "a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    # (the applications run from the session's folders, not from /usr/lib/falken: who asks is still told by /proc)
    L.APP_ROOTS = tuple(L.APP_ROOTS) + (HERE + "/", FALKEN_LIB + "/", run_dir() + "/")
    L.firefox_on = lambda: True
    # (who may hand over an address the person opened: this file's own application, as the launcher)
    ours = os.fsencode(os.path.abspath(__file__))
    L.launcher_peer = lambda pid, uid, url: None if uid == os.getuid() and ours in (L.cmdline(pid) or []) \
        else "arguments"
    link, host = L.Link(), Host()
    host.link, host.link_lock = link, lock   # (the lock is held as long as the stand-in lives)

    def firefox():
        link.host = host if host.alive() else None
        return link.host
    link.firefox = firefox
    host.moved = link.tab_moved
    host.sock = L.listen(os.path.join(L.browser_dir(), "control.sock"))
    L.accepting(host.sock, link.control)
    return host


# --- The application ------------------------------------------------------------------------------------------------

def apps_folder():
    """The FALKEN_APPS folder: the session's applications, the browser started through this file."""
    real, into = os.path.join(FALKEN_LIB, "apps"), os.path.join(run_dir(), "apps")
    shutil.rmtree(into, ignore_errors=True)
    os.makedirs(into, mode=0o700)
    for name in os.listdir(real):
        if name != "browser.json":
            os.symlink(os.path.join(real, name), os.path.join(into, name))
    with open(os.path.join(real, "browser.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    manifest["command"] = [sys.executable, "-B", os.path.abspath(__file__), "--app"]
    with open(os.path.join(into, "browser.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f)
    return into


def application():
    sys.path[:0] = [APP_DIR, FALKEN_LIB, OSYR_LIB]
    import browser_app as B
    B.firefox_on = lambda: True
    B.firefox_running = lambda: running() is not None

    def launch(args=(), stay=False):
        code, said = start()
        if code == 0 and args:   # ("--open", address: only the person's; the launcher's hand_over)
            out = B.control({"op": "firefox", "tabs": "person-open", "url": args[-1]}, timeout=10)
            return (0, "") if out.get("ok") is True else (4, str(out.get("error")))
        return code, said
    B.launch_firefox = launch
    if not os.environ.get("OSYR_APPLICATIONS"):   # (setup.browser = "ready" has its .desktop file: `osyr app run`'s own way)
        def show(stay=False):
            code, said = start()
            return B.ok({"id": "osyr-browser"}) if code == 0 else B.fail("BROWSER_NOT_OPEN", said)
        B.show_firefox = show
    B.app.run()


if __name__ == "__main__":
    if sys.argv[1:] != ["--app"]:
        sys.exit("usage: bench_fox.py --app")
    application()
