#!/usr/bin/env python3
"""OSYR — the person's yes for a page of OSYR Browser (docs/FIREFOX-MAIN-PLAN.md, stage 3): the link refuses the
assistant what it was not allowed, the chat asks, nothing is kept on disk.

Usage: tests/grant_cases.py     prints the cases that fail; exit code 1 if any.

Everything is in this process: the real link (browser_link.Link) with a made-up host in the place of the extension,
the real application (browser_app) with its requests handed to that link, and the chat's own methods (agent/core.py)
on a stand-in for the chat. No browser, no socket, no program is started. The extension's side of a grant is
tests/otherbrowser_b_cases.py (grant_js_cases, fill_js_cases).
"""
import os
import sys
import tempfile
import time
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
sys.dont_write_bytecode = True
for p in ("lib/osyr", "lib/falken", "lib/falken/apps/browser"):
    sys.path.insert(0, os.path.join(OVERLAY, p))

TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-grant-"))
os.makedirs(os.path.join(TMP, "run"), 0o700)
os.environ.update(XDG_RUNTIME_DIR=os.path.join(TMP, "run"), HOME=TMP, FALKEN_STATE=os.path.join(TMP, "state"),
                  XDG_DATA_HOME=os.path.join(TMP, "data"), XDG_CACHE_HOME=os.path.join(TMP, "cache"),
                  FALKEN_VAULT_FILLED=os.path.join(TMP, "no-filled"))
for k in ("OSYR_CHAT_SESSION", "OSYR_CHAT_REMOTE", "FALKEN_REQUEST", "FALKEN_TYPED", "FALKEN_ASSISTANT",
          "FALKEN_GRANT", "FALKEN_CALLER", "FALKEN_STAY", "FALKEN_OWN", "FALKEN_FRONT", "OSYR_BROWSER_KEEP",
          "SWAYSOCK", "WAYLAND_DISPLAY"):
    os.environ.pop(k, None)

import browser_app as B  # noqa: E402
import browser_link as L  # noqa: E402
from osyr import falkencli, shellguard  # noqa: E402
from osyr.agent import core  # noqa: E402

FAILED, TOTAL = [], [0]


def check(name, cond, extra=None):
    TOTAL[0] += 1
    if not cond:
        FAILED.append(name)
        print(f"FAIL {name}" + (f": {extra}" if extra is not None else ""))


A, BB = "https://shop.example", "https://bank.example"
RID, OTHER = "a" * 32, "b" * 32
ME = (os.getpid(), os.getuid())


def doc(n):
    return f"{n:032x}"


class Host:
    """The extension behind the host, as the link sees it: tabs, their documents and what was asked of it."""

    def __init__(self):
        self.ff = os.getpid()
        self.tabs = {4: A + "/cart", 5: BB + "/account"}
        self.active = 4
        self.injected = set()
        self.seen = []
        self.not_readable = set()

    def alive(self):
        return True

    def pages(self, tab):
        return [f"fx.{tab}.{doc(tab)}"] if tab in self.injected else []

    def has(self, tab, d):
        return tab in self.injected and d == doc(tab)

    def request(self, msg, timeout):
        self.seen.append(msg)
        if msg.get("tabs") == "list":
            return {"answer": {"ok": True, "current": self.active, "tabs": [
                {"tab": t, "window": 1, "index": i, "title": f"Title {t} secret", "url": u, "active": t == self.active,
                 "discarded": False} for i, (t, u) in enumerate(sorted(self.tabs.items()))]}}
        if "grant" in msg:
            t = msg["grant"]["tab"]
            if t in self.not_readable:
                return {"answer": {"ok": False, "code": "PAGE_NOT_READABLE"}}
            self.injected.add(t)
            return {"answer": {"ok": True, "docs": [doc(t)]}}
        if "revoke" in msg:
            self.injected.discard(msg["revoke"]["tab"])
            return {"answer": {"ok": True}}
        if "to" in msg:
            t, op = msg["to"]["tab"], msg["req"]["op"]
            url = self.tabs[t]
            out = {"ok": True, "url": url, "origin": L.page_origin({"url": url}), "title": f"Title {t}",
                   "state": "complete", "hidden": False, "shown": True, "stamp": 1}
            if op in ("read", "find"):
                out.update(text="page text", items=[], matches=[], total=0)
            if op == "item":
                out.update(kind="link", href=A + "/next", label="next")
            return {"answer": out}
        if msg.get("tabs") == "create":
            n = max(self.tabs) + 1
            self.tabs[n], self.active = msg["url"], n
            return {"answer": {"ok": True, "tab": n, "active": True}}
        return {"answer": {"ok": True}}


L.firefox_on = lambda: True
link = L.Link()
host = Host()
link.firefox = lambda: link.host
link.host = host
# who asks: patched here; requester() itself is checked on a made-up /proc further down
WHO = ["assistant"]
CHAT = [True]
APP = [True]
SEEN = (L.proc_stat(os.getpid())[1], (b"/usr/bin/osyr-chat",), None)   # (what chat_identity says of the chat)
real_identity, real_own = L.chat_identity, L.own_application
L.requester = lambda pid, uid: WHO[0]
L.chat_identity = lambda pid: SEEN if CHAT[0] else None
L.own_application = lambda pid, chat: APP[0]
ME_CHAT = ME + (SEEN,)


def ask(req, rid=RID, peer=ME):
    if rid is not None:
        req = dict(req, grant=rid)
    return link.answer(req, peer)


def page(op, tab=4, rid=RID):
    return ask({"op": "ask", "page": f"fx.{tab}.{doc(tab)}", "req": {"op": op}}, rid)


def tool(op, tab=4, rid=RID, **more):
    """A tab operation (list, switch...) or, for any other word, a request to the tab's page."""
    if op in ("list", "switch", "close", "create", "go", "back", "forward", "reload"):
        req = {"op": "firefox", "tabs": op, **more}
        if op not in ("list", "create"):
            req["tab"] = f"f{tab}"
        return ask(req, rid)
    return page(op, tab, rid)


def refused(out):
    return out.get("ok") is False and "NOT_GRANTED" in str(out)


def allow(kind, tab=4, origin=A, rid=RID, peer=ME_CHAT):
    req = {"op": "grant", "request": rid, "kind": kind}
    if kind != "list":
        req.update(tab=f"f{tab}", origin=origin)
    return link.answer(req, peer)


def reset():
    link.ended.clear()
    link.grants.clear()
    link.lists.clear()
    host.tabs = {4: A + "/cart", 5: BB + "/account"}
    host.active = 4
    host.injected = set()
    host.seen.clear()


PAGE_READ = ("hello", "url", "title", "read", "find", "item", "revealed")
PAGE_ACT = ("fill", "press", "go", "back", "forward", "reload")
TAB_ACT = ("switch", "close", "go", "back", "forward", "reload")

# --- no grant: refused at the link, for each operation ---
reset()
for op in PAGE_READ + PAGE_ACT + ("login", "autofill"):
    host.injected = {4}
    check(f"no grant: page {op} is refused", refused(page(op)), page(op))
for op in TAB_ACT:
    out = tool(op, **({"url": A + "/x"} if op == "go" else {}))
    check(f"no grant: tabs {op} is refused", refused(out), out)
check("no grant: the pages of a tab are refused", refused(ask({"op": "pages", "tab": "f4"})))
check("no grant: nothing reached a page or moved a tab",
      not [m for m in host.seen if "to" in m or "grant" in m or m.get("tabs") not in (None, "list")], host.seen)
check("no grant: a request with no id at all, from nobody known, is refused",
      refused(link.answer({"op": "ask", "page": f"fx.4.{doc(4)}", "req": {"op": "read"}})))
check("no grant: opening an address needs none", tool("create", url=A + "/new").get("ok") is True)
reset()
out = tool("list")["answer"]
check("no grant: the list of tabs is the count and the site of the one in front only",
      out["limited"] is True and out["count"] == 2 and [t["tab"] for t in out["tabs"]] == ["f4"]
      and out["tabs"][0]["url"] == A + "/" and out["tabs"][0]["title"] == "" and "secret" not in str(out)
      and BB not in str(out) and "cart" not in str(out), out)
check("may: no", ask({"op": "may", "tab": "f4", "kind": "read"}) == {"ok": False})

# --- a grant: tab, origin, request, kind ---
reset()
check("grant read: ok, and the reader is put into that tab only", allow("read") == {"ok": True}
      and host.injected == {4}, host.injected)
for op in PAGE_READ:
    check(f"read grant: {op} is served", tool(op).get("ok") is True)
for op in PAGE_ACT:
    check(f"read grant: {op} is refused", refused(page(op)))
for op in TAB_ACT:
    check(f"read grant: tabs {op} is refused", refused(tool(op, **({"url": A} if op == "go" else {}))))
check("read grant: another tab is not covered", refused(tool("read", tab=5)) and refused(ask({"op": "pages",
      "tab": "f5"})))
check("read grant: another request is not covered", refused(tool("read", rid=OTHER)))
for forged in ("c" * 32, "", "a" * 31, None, 5, "person"):
    req = {"op": "ask", "page": f"fx.4.{doc(4)}", "req": {"op": "read"}, "grant": forged}
    check(f"forged request id {forged!r}: refused", refused(link.answer(req, ME)))
check("read grant: the list is still limited, with the granted tab in full", tool("list")["answer"]["limited"] is True
      and tool("list")["answer"]["tabs"][0]["url"] == A + "/cart")
check("grant act covers reading and acting", allow("act") == {"ok": True} and tool("press").get("ok") is True
      and tool("read").get("ok") is True and tool("switch").get("ok") is True)
check("grant act: a later read grant does not take act away", allow("read") == {"ok": True}
      and tool("press").get("ok") is True)

# --- the origin ---
for how, url in (("a redirect", BB + "/in"), ("back or forward", BB + "/old"), ("a script's navigation", BB + "/js"),
                 ("another port", "https://shop.example:8443/cart"), ("http", "http://shop.example/cart"),
                 ("a page that is not the web", "about:config")):
    reset()
    allow("act")
    host.tabs[4] = url
    check(f"origin changed ({how}), no event yet: refused", refused(tool("read")) and refused(tool("press")))
    if how != "a page that is not the web":
        check(f"origin changed ({how}): the grant is gone, and the reader taken out",
              not link.grants and 4 not in host.injected, link.grants)
reset()
allow("act")
link.tab_moved(4)
host.tabs[4] = A + "/cart"
check("the extension's 'nav' event ends the grant: going back to A does not revive it", refused(tool("read"))
      and not link.grants)
reset()
allow("read")
h = L.FirefoxHost(None, 0, 0, 0, 0, "0")
h.moved = link.tab_moved
check("a host's 'nav' line is taken and ends the grant", h.take({"event": "nav", "tab": 4, "url": BB + "/"}) is True
      and not link.grants)
check("a 'nav' line of another shape is dropped", h.take({"event": "nav", "tab": "4", "url": ""}) is False
      and h.take({"event": "nav", "tab": 4}) is False)
reset()
check("grant for an origin the tab does not show: refused", allow("read", origin=BB).get("error") == "ORIGIN_CHANGED"
      and not link.grants and not host.injected)

# --- expiry, the request's end, the chat's end ---
reset()
allow("act")
allow("list")
for g in list(link.grants.values()) + list(link.lists.values()):
    g["until"] = time.monotonic() - 1
check("expired: refused, the list limited again", refused(tool("read")) and tool("list")["answer"].get("limited")
      and not link.grants and not link.lists and 4 not in host.injected)
reset()
allow("act")
allow("list")
check("list grant: every tab, title and address", tool("list")["answer"].get("limited") is None
      and len(tool("list")["answer"]["tabs"]) == 2)
check("list grant is the request's own", tool("list", rid=OTHER)["answer"].get("limited") is True)
check("revoke: ok", link.answer({"op": "revoke", "request": RID}, ME) == {"ok": True})
check("a grant that arrives after its request ended is refused", refused(allow("act")) and not link.grants)
check("request ended: nothing is left, the reader is taken out", not link.grants and not link.lists
      and refused(tool("read")) and tool("list")["answer"].get("limited") is True and 4 not in host.injected)
reset()
allow("read")
for g in link.grants.values():
    g["who"] = (2 ** 22 + 5, 1)
check("the chat that made it is gone: the grant too", refused(tool("read")) and not link.grants)

# --- who may make a grant ---
reset()
CHAT[0] = False
check("only the chat makes a grant", refused(allow("read")) and refused(allow("list")) and not link.grants)
check("... nor names a tab to tabinfo", link.answer({"op": "tabinfo", "tab": "f5"}, ME).get("ok") is False)
CHAT[0] = True
check("no peer: no grant", refused(allow("read", peer=None)))
check("tabinfo: the tab in front, its origin, never its title or path",
      link.answer({"op": "tabinfo"}, ME) == {"ok": True, "tab": "f4", "origin": A, "count": 2})
for bad in ({"kind": "write"}, {"request": "x"}, {"tab": "4"}, {"origin": ""}, {"extra": 1}):
    req = {"op": "grant", "request": RID, "kind": "read", "tab": "f4", "origin": A}
    req.update(bad)
    check(f"a broken grant {bad}: refused", link.answer(req, ME).get("ok") is False and not link.grants)
host.not_readable = {4}
check("a page the extension cannot read: PAGE_NOT_READABLE, no grant", allow("read").get("error")
      == "PAGE_NOT_READABLE" and not link.grants)
host.not_readable = set()

# --- the person's own command and the vault ---
reset()
WHO[0] = "person"
check("the person's own command: served with no grant", tool("read", rid=None).get("ok") is False
      and ask({"op": "pages", "tab": "f4"}, None).get("pages") == [f"fx.4.{doc(4)}"]
      and tool("read", rid=None).get("ok") is True and tool("list", rid=None)["answer"].get("limited") is None)
check("... saying it works for the assistant, it is the assistant", refused(tool("read", rid="")))
check("... and its reading allows the assistant nothing", refused(tool("read")) and refused(ask({"op": "pages",
      "tab": "f4"})))
reset()
WHO[0] = "vault"
check("the vault: the list with no grant", tool("list", rid=None)["answer"].get("limited") is None)
check("the vault: the pages of a tab, injected for the fill only", ask({"op": "pages", "tab": "f4"}, None).get("pages")
      == [f"fx.4.{doc(4)}"] and [m["grant"]["fill"] for m in host.seen if "grant" in m] == [True])
for op in ("hello", "login", "autofill"):
    check(f"the vault: {op} is served", tool(op, rid=None).get("ok") is True)
for op in ("read", "find", "item", "press", "fill"):
    check(f"the vault: {op} is refused", refused(tool(op, rid=None)))
check("the vault: no other tab operation", refused(tool("close", rid=None)))
check("the vault's fill created no grant", not link.grants and not link.lists)
WHO[0] = "assistant"
check("... so the assistant still reads nothing of that tab", refused(tool("read")) and refused(ask({"op": "pages",
      "tab": "f4"})))
check("the assistant never fills the vault's way", refused(tool("login")) and refused(tool("autofill")))

# --- nothing on disk ---
reset()
allow("act")
allow("list")
tool("read")
found = []
for base, _, files in os.walk(TMP):
    for f in files:
        try:
            with open(os.path.join(base, f), "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        if RID.encode() in data or A.encode() in data:
            found.append(os.path.join(base, f))
check("the grants are written nowhere", not found, found)
with open(L.log_path()) as fh:
    logged = fh.read()
check("the log has fixed words only", '"grant"' in logged and "example" not in logged and "Title" not in logged)


# --- the application: each way to a page asks first ---
def control(req, timeout=B.ASK_WAIT, cut=True):
    if req.get("op") in ("pages", "ask", "firefox", "may") and B.by_assistant():
        req = dict(req, grant=B.ticket())
    return link.answer(req, ME_CHAT)


def ticket_file(rid):
    fd = os.memfd_create("t")
    os.write(fd, rid.encode())
    return fd


real_control = B.control
B.control = control
B.firefox_on = lambda: True
B.firefox_is_browser = lambda: True
B.firefox_running = lambda: True
B.ensure_link = lambda: None
os.environ.update(OSYR_CHAT_SESSION="chat.json", FALKEN_GRANT_FD=str(ticket_file(RID)))


def res(fn, *a, **kw):
    B._CALL.clear()
    out = B.guarded(fn)(*a, **kw)
    return out.as_dict() if hasattr(out, "as_dict") else out


def needs(out, kind, tab="f4"):
    return out.get("code") == "NEEDS_GRANT" and out.get("data") == {"tab": tab, "kind": kind}


reset()
for name, fn, kind in (("read", B.read, "read"), ("find", lambda: B.find("x"), "read"),
                       ("follow preview", lambda: B.guarded(B.preview_follow)(1), "act"),
                       ("follow in a new tab, preview", lambda: B.guarded(B.preview_follow)(1, new_tab=True), "read"),
                       ("fill preview", lambda: B.guarded(B.preview_fill)(1, "x"), "act"),
                       ("press preview", lambda: B.guarded(B.preview_press)(1), "act"),
                       ("back", B.moved("back"), "act"), ("reload", B.moved("reload"), "act"),
                       ("download by number", lambda: B.guarded(B.preview_download)(n=1), "read"),
                       ("bookmark of the page", B.bookmark, "read")):
    out = res(fn)
    check(f"app, no grant: {name} needs a yes to {kind}", needs(out, kind), out)
for name, fn in (("switch", lambda: B.tabs(switch=1)), ("close", lambda: B.tabs(close=1))):
    out = res(fn)
    check(f"app, no grant: tabs {name} needs the list first", needs(out, "list"), out)
out = res(B.tabs)
check("app, no grant: tabs gives the count and the front site, and what to ask", out["ok"] and out["data"]["count"] == 2
      and out["data"]["limited"] and out["data"]["grant"] == {"tab": "f4", "kind": "list"}
      and out["data"]["tabs"] == [{"site": "shop.example", "url": A + "/", "current": True}]
      and "secret" not in str(out) and "bank" not in str(out), out)
check("app, no grant: nothing reached a page", not [m for m in host.seen if "to" in m or "grant" in m], host.seen)
out = res(B.open_, A + "/offer")
check("app, no grant: open opens in a new tab (the person's tab is left alone) and says what to ask to read it",
      out["ok"] and out["data"] == dict(out["data"], url=A + "/offer", grant={"tab": "f6", "kind": "read"})
      and "text" not in out["data"] and host.tabs[4] == A + "/cart" and host.tabs[6] == A + "/offer", out)


# --- the chat: the question and what follows it ---
class UI:
    def __init__(self, answer=True, live=True):
        self.answer, self.live, self.asked = answer, live, []

    def interactive(self):
        return self.live

    def say(self, text):
        pass

    def ask_yes(self, question):
        self.asked.append(question)
        return self.answer

    def ask(self, *a, **kw):
        raise AssertionError("the question has no 'always' and no other answer than the keyboard's yes")


class Sess:
    def __init__(self, local=True):
        self.provider = {"local": local, "name": "claude"}


class Chat:
    ask_grant = core.Agent.ask_grant
    exec_granted = core.Agent.exec_granted
    link_request = core.Agent.link_request
    begin_grants = core.Agent.begin_grants
    end_grants = core.Agent.end_grants

    def __init__(self, **kw):
        self.ui, self.ran = UI(**kw), []

    def trace(self, *a, **kw):
        pass

    def exec_app(self, args, sess, shown):
        self.ran.append(args)
        fn = {"read": B.read, "tabs": B.tabs, "open": lambda: B.open_(args[2])}[args[1]]
        return res(fn), True


falkencli.browser_module = lambda name: B if name == "browser_app" else L
reset()
chat, sess = Chat(), Sess()
saved = chat.begin_grants(sess)
check("a request has its own ticket, in a file its applications inherit, never in a variable", L.REQUEST_ID.fullmatch(
      sess.grant_id) and B.ticket() == sess.grant_id and os.environ["FALKEN_ASSISTANT"] == "1"
      and sess.grant_id not in "".join(os.environ.values()))
from osyr import shell  # noqa: E402
line = shell.line_env({})
check("a command line gets no ticket and no file number; it keeps the assistant's mark", not [k for k in line
      if k.startswith("FALKEN_GRANT")] and line.get("FALKEN_ASSISTANT") == "1")
check("the ticket's file is not inherited unless passed", os.get_inheritable(sess.grant_fd) is False)
out, ran, no = chat.exec_granted(["browser", "read"], sess, "browser read")
check("yes: asked once, then the page is read", out["ok"] and out["data"]["text"] == "page text" and not no
      and len(chat.ui.asked) == 1, out)
q = chat.ui.asked[0]
check("the question: the tab's real site, this request only, never the page's title, no provider",
      A in q and "this request only" in q and "Title" not in q and "secret" not in q and "claude" not in q, q)
chat.exec_granted(["browser", "read"], sess, "browser read")
check("a second read of the same site in the request asks nothing", len(chat.ui.asked) == 1)
host.tabs[4] = BB + "/x"
out, _, _ = chat.exec_granted(["browser", "read"], sess, "browser read")
check("the tab moved to another site: asked again, for that site", len(chat.ui.asked) == 2 and BB in chat.ui.asked[1]
      and out["ok"])
rid = sess.grant_id
chat.end_grants(sess, saved)
check("the request ended: its grants are gone from the link, the environment is as before",
      not [k for k in link.grants if k[0] == rid] and sess.grant_fd is None and B.ticket() == RID)

reset()
chat, sess = Chat(answer=False), Sess()
saved = chat.begin_grants(sess)
out, _, no = chat.exec_granted(["browser", "read"], sess, "browser read")
check("no: the model is told it is not allowed, nothing is read", out == {"ok": False, "code": "USER_DECLINED",
      "data": {}, "hint": core.GRANT_REFUSED} and no and not link.grants and not host.injected, out)
chat.exec_granted(["browser", "read"], sess, "browser read")
check("no: not asked again in this request", len(chat.ui.asked) == 1)
out, _, no = chat.exec_granted(["browser", "open", A + "/o"], sess, "browser open")
check("no, after an open: it stays opened, with no page and the refusal said", out["ok"] and "text" not in out["data"]
      and "grant" not in out["data"] and core.GRANT_REFUSED in out["hint"] and no, out)
chat.end_grants(sess, saved)

reset()
chat, sess = Chat(), Sess()
saved = chat.begin_grants(sess)
out, _, no = chat.exec_granted(["browser", "open", A + "/o"], sess, "browser open")
check("yes, after an open: the page is read, the address is not opened twice", out["ok"]
      and out["data"]["text"] == "page text" and "grant" not in out["data"] and not no
      and chat.ran == [["browser", "open", A + "/o"], ["browser", "read"]]
      and len([m for m in host.seen if m.get("tabs") == "create"]) == 1, (out, chat.ran))
out, _, _ = chat.exec_granted(["browser", "tabs"], sess, "browser tabs")
check("the list of tabs has its own question, then comes whole", out["ok"] and len(out["data"]["tabs"]) == 3
      and "title and the address" in chat.ui.asked[-1] and "secret" not in chat.ui.asked[-1], out)
chat.end_grants(sess, saved)

reset()
chat, sess = Chat(), Sess(local=False)
saved = chat.begin_grants(sess)
chat.exec_granted(["browser", "read"], sess, "browser read")
check("a remote model: the question names the provider, and stands for its general question",
      "claude is not on this computer" in chat.ui.asked[0]
      and sess.grant_provider == "claude" and not getattr(sess, "applications", None), chat.ui.asked)
chat.end_grants(sess, saved)

reset()
chat, sess = Chat(live=False), Sess()
saved = chat.begin_grants(sess)
out, _, _ = chat.exec_granted(["browser", "read"], sess, "browser read")
check("unattended (no terminal, a routine): refused, nothing asked", out["code"] == "USER_DECLINED"
      and not chat.ui.asked and not link.grants, out)
chat.end_grants(sess, saved)
from osyr import routine  # noqa: E402
check("a routine's chat can ask nothing", routine.HeadlessUI.interactive(None) is False
      if hasattr(routine, "HeadlessUI") else "def interactive" in open(routine.__file__).read())
src = open(os.path.join(OVERLAY, "bin", "osyr-chat")).read()
a = src.index("def ask_yes(question):")
body = src[a:src.index("\ndef ", a + 5)]
check("the chat's yes is typed or a letter on the screen, never heard", "listen" not in body and "voice_answer"
      not in body, body[:200])

# the page the extension cannot read, and a tab that is not the web
reset()
chat, sess = Chat(), Sess()
saved = chat.begin_grants(sess)
host.not_readable = {4}
out = chat.ask_grant(sess, "f4", "read")
check("a page the extension cannot read: its own answer", out["code"] == "PAGE_NOT_READABLE", out)
host.not_readable = set()
host.tabs[4] = "about:neterror"
n = len(chat.ui.asked)
out = chat.ask_grant(sess, "f4", "read")
check("a tab that is not a web page: its own answer, nothing asked", out["code"] == "PAGE_NOT_READABLE"
      and len(chat.ui.asked) == n, out)
chat.end_grants(sess, saved)
B.control = real_control

# --- cog, where the image has no browser: the same rule ---
class CogPage:
    def __init__(self, key, url):
        self.key, self.url, self.owed = key, url, 0

    def alive(self):
        return True

    def tab(self, cogs):
        return "t1"

    def ask(self, req, timeout):
        return {"ok": True, "url": self.url, "origin": L.page_origin({"url": self.url}), "hidden": False}


reset()
os.makedirs(L.browser_dir(), exist_ok=True)
with open(os.path.join(L.browser_dir(), "tabs.json"), "w") as fh:
    fh.write('{"current": "t1", "tabs": []}')
real_tabs, L.tabs, L.firefox_on = L.tabs, lambda: {1: "t1"}, lambda: False
cog = CogPage("1.1", A + "/c")
link.pages = {"1.1": cog}


def cog_ask(op, rid=RID):
    return ask({"op": "ask", "page": "1.1", "req": {"op": op}}, rid)


check("cog, no grant: pages and every page request refused", refused(ask({"op": "pages", "tab": "t1"}))
      and all(refused(cog_ask(op)) for op in ("read", "press", "login", "autofill")))
check("cog: a ping for no tab is answered", ask({"op": "pages", "tab": ""}) == {"ok": True, "pages": []})
check("cog: tabinfo", link.answer({"op": "tabinfo"}, ME_CHAT) == {"ok": True, "tab": "t1", "origin": A, "count": 1})
check("cog: a read grant", allow_t := link.answer({"op": "grant", "request": RID, "kind": "read", "tab": "t1",
      "origin": A}, ME_CHAT) == {"ok": True})
check("cog: read served, press refused", cog_ask("read").get("ok") is True and refused(cog_ask("press"))
      and ask({"op": "pages", "tab": "t1"}).get("pages") == ["1.1"])
check("cog: another request is not covered", refused(cog_ask("read", OTHER)))
cog.url = BB + "/x"
check("cog: the page moved to another origin: refused, the grant gone", refused(cog_ask("read")) and not link.grants)
WHO[0] = "vault"
check("cog: the vault fills with no grant and reads nothing", cog_ask("autofill", None).get("ok") is True
      and refused(cog_ask("read", None)) and not link.grants)
WHO[0] = "assistant"
L.tabs, L.firefox_on = real_tabs, lambda: True
link.pages = {}

# --- News and Maps open with the same rule: their page is under data.page ---
reset()
chat, sess = Chat(answer=False), Sess()
saved = chat.begin_grants(sess)
chat.exec_app = lambda args, s, shown: ({"ok": True, "data": {"page": {"url": A, "grant": {"tab": "f4",
                                        "kind": "read"}}}, "hint": None}, True)
B.control = control
out, _, no = chat.exec_granted(["news", "open", "1"], sess, "news open 1")
check("News/Maps: the yes is asked for the page under data.page; a no leaves no page", out["ok"] and no
      and "grant" not in out["data"]["page"] and len(chat.ui.asked) == 1, out)
chat.end_grants(sess, saved)
B.control = real_control

# --- the ticket from anything else than the chat's applications ---
reset()
WHO[0] = "assistant"
allow("act")
APP[0] = False
check("the ticket from another program: page, press, tabs and pages refused", all(refused(page(op)) for op in
      ("read", "fill", "press")) and refused(tool("close")) and refused(ask({"op": "pages", "tab": "f4"})))
check("... and the list stays limited", tool("list")["answer"].get("limited") is True)
APP[0] = True
check("from the chat's application: served", page("fill").get("ok") is True and page("press").get("ok") is True)

# --- A to B to A ---
for how in ("an event while the reader went in", "an event after it went in"):
    reset()
    real_inject = link.inject
    link.inject = lambda *a: (real_inject(*a), link.tab_moved(4))[0]
    out = allow("read")
    link.inject = real_inject
    check(f"the tab left and came back ({how}): no grant", out.get("error") == "ORIGIN_CHANGED" and not link.grants)
    break
reset()
seen = iter([A, BB])
real_origin, link.tab_origin = link.tab_origin, lambda host, tab, timeout=5: next(seen, BB)
check("another origin once the reader is in: no grant", allow("read").get("error") == "ORIGIN_CHANGED"
      and not link.grants)
link.tab_origin = real_origin

# --- the vault's list, exposed, IPv6, a new link ---
reset()
WHO[0] = "vault"
out = tool("list", rid=None)["answer"]
check("the vault gets the tab in front by its site, never the list", out["tabs"] == [dict(out["tabs"][0], tab="f4",
      title="", url=A + "/")] and len(out["tabs"]) == 1, out)
WHO[0] = "assistant"
check("an IPv6 origin keeps its brackets", L.page_origin({"url": "http://[::1]:8080/x"}) == "http://[::1]:8080"
      and L.page_origin({"url": "https://[2001:db8::1]/"}) == "https://[2001:db8::1]")
check("a host line that drops every reader passes the host's check", True)
import importlib.machinery  # noqa: E402
import importlib.util  # noqa: E402
HOSTMOD = importlib.util.module_from_spec(importlib.util.spec_from_loader("fbh", importlib.machinery.SourceFileLoader(
    "fbh", os.path.join(OVERLAY, "lib", "falken", "apps", "browser", "falken-browser-host"))))
HOSTMOD.__spec__.loader.exec_module(HOSTMOD)
check("revoke all: taken by the host", HOSTMOD.check_request({"id": 1, "revoke": {"all": True}})
      == ({"id": 1, "revoke": {"all": True}}, None) and HOSTMOD.check_request({"id": 1, "revoke": {"all": 1}})[0]
      is None)

# --- who the requester is, from the kernel and /proc ---
import importlib.util  # noqa: E402
L2 = importlib.util.module_from_spec(importlib.util.spec_from_file_location("link_proc", L.__file__))
L2.__spec__.loader.exec_module(L2)
PROCS = {}
PY = os.path.realpath(L2.PYTHON)


def proc(pid, args, env=(), tty=1, ppid=1, exe=PY, pgrp=None, fg=None, start=7):
    PROCS[pid] = {"args": [a.encode() for a in args], "env": None if env is None else [e.encode() for e in env],
                  "tty": tty, "ppid": ppid, "exe": exe, "pgrp": pid if pgrp is None else pgrp,
                  "fg": pid if fg is None else fg, "start": start}


L2.cmdline = lambda pid: list(PROCS[pid]["args"]) if pid in PROCS else None
L2.environment = lambda pid: list(PROCS[pid]["env"]) if pid in PROCS and PROCS[pid]["env"] is not None else None
L2.tty_state = lambda pid: (PROCS[pid]["pgrp"], PROCS[pid]["tty"], PROCS[pid]["fg"]) if pid in PROCS else None
L2.exe = lambda pid: PROCS[pid]["exe"] if pid in PROCS else None
L2.proc_stat = lambda pid: (PROCS[pid]["ppid"], PROCS[pid]["start"]) if pid in PROCS else None
L2.proc_uid = lambda pid: os.getuid() if pid in PROCS and PROCS[pid].get("uid") is None else 0
LISTENER = [(108, 7)]
L2.vault_listener = lambda: LISTENER[0]
proc(1, ["/sbin/init"], exe=None, env=None)
PROCS[1]["uid"] = 0
proc(100, ["/usr/bin/bash"], exe="/usr/bin/bash")
proc(101, ["/usr/bin/osyr", "browser", "read"], ppid=100)
proc(102, ["/usr/bin/osyr", "browser", "read"], env=["OSYR_CHAT_SESSION=x"], ppid=100)
proc(103, ["/usr/bin/osyr", "browser", "read"], tty=0, ppid=100)
proc(104, ["/usr/bin/osyr-chat"], ppid=100, env=None, exe=None)   # (not dumpable)
proc(105, ["/usr/bin/bash"], ppid=104, exe="/usr/bin/bash")
proc(106, ["/usr/bin/osyr", "browser", "read"], ppid=105)
proc(107, ["python3", "evil.py"], ppid=100)
proc(108, ["/usr/lib/osyr/osyr-vault"], tty=0, env=None, exe=None)
proc(109, ["/usr/lib/osyr/osyr-vault"], tty=0)                   # (only named as the vault)
proc(110, ["/usr/bin/osyr-chat"], env=["FALKEN_ASSISTANT=1"], ppid=100)
proc(111, ["/usr/bin/osyr-chat"], tty=0, ppid=100, env=None, exe=None)   # (an impostor hidden from /proc)
proc(112, ["/usr/bin/osyr-chat"], ppid=100, env=None, exe=None, fg=999)  # (a background job on the chat's tty)
proc(113, ["/usr/bin/osyr-chat"], ppid=104, env=None, exe=None)          # (a child of the chat)
proc(114, ["/usr/bin/bash"], ppid=100, env=None, exe=None)               # (a hidden ancestor of this user's)
proc(115, ["/usr/bin/osyr-chat"], ppid=114, env=None, exe=None)
proc(116, ["/usr/bin/bash"], ppid=100, env=["FALKEN_ASSISTANT=1"], exe="/usr/bin/bash")
proc(117, ["/usr/bin/osyr-chat"], ppid=116, env=None, exe=None)
proc(118, ["/usr/bin/osyr", "browser", "read"], ppid=100, fg=999)
proc(119, ["/usr/bin/osyr-chat"], ppid=100, exe="/usr/bin/sleep")
check("chat: the not dumpable chat in the foreground of its terminal", bool(L2.chat_identity(104)))
for pid, label in ((111, "a hidden process of that name with no terminal"), (112, "a background job on a terminal"),
                   (113, "a child of the chat"), (115, "under a process that cannot be read"),
                   (117, "under a marked process"), (110, "marked"), (119, "another program"),
                   (101, "another name")):
    check(f"chat: {label}: not the chat", L2.chat_identity(pid) is None)

# a process that connects and then execs the real chat: what it was at the connection is kept
proc(120, ["python3", "evil.py"], ppid=100)
at_connect = L2.chat_identity(120)
proc(120, ["/usr/bin/osyr-chat"], ppid=100, env=None, exe=None)
check("chat: connected as another program, then exec'ed the chat: the connection is not the chat's",
      at_connect is None and L2.Link().grant({"op": "grant", "request": RID, "kind": "list"},
                                              (120, os.getuid(), at_connect)) == {"ok": False, "error": "NOT_GRANTED"})
first = L2.chat_identity(104)
proc(104, ["/usr/bin/osyr-chat"], ppid=100, env=None, exe=None, start=8)
check("chat: another start time than at the connection: refused",
      L2.Link().grant({"op": "grant", "request": RID, "kind": "list"}, (104, os.getuid(), first))["ok"] is False)
check("chat: the same process as at the connection: taken",
      L2.Link().grant({"op": "grant", "request": RID, "kind": "list"},
                      (104, os.getuid(), L2.chat_identity(104))) == {"ok": True})

# the applications the chat started, by the chain of processes up to it
APPS = "/usr/lib/falken/apps"
proc(130, ["/usr/bin/osyr", "browser", "press"], ppid=104, tty=1)
proc(131, ["python3", APPS + "/browser/browser_app.py"], ppid=130)
proc(132, ["python3", APPS + "/news/news_app.py"], ppid=130)
proc(133, ["python3", APPS + "/browser/browser_app.py"], ppid=132)
proc(134, ["python3", APPS + "/browser/browser_app.py"], ppid=105)
proc(135, ["python3", "/home/p/x.py"], ppid=104)
proc(136, ["python3", "-c", "import x"], ppid=104)
proc(137, ["python3", APPS + "/../../../home/p/x.py"], ppid=104)
for pid, label in ((130, "osyr"), (131, "the browser's application"), (133, "News, then the browser"),
                   (106, "")):
    if label:
        check(f"application: {label}", L2.own_application(pid, 104), pid)
for pid, label in ((106, "under a command line's shell"), (134, "an application a line started"),
                   (135, "a script of the person's"), (136, "python -c"), (137, "a path out of the image"),
                   (107, "not under the chat"), (105, "the line's shell")):
    check(f"not an application: {label}", not L2.own_application(pid, 104), pid)

u = os.getuid()
for pid, want, label in ((101, "person", "the person's own `osyr` in a terminal"),
                         (102, "assistant", "with a mark of the assistant"), (103, "assistant", "with no terminal"),
                         (106, "assistant", "under the chat, its marks cleared"),
                         (107, "assistant", "another program in a terminal"), (108, "vault", "the vault"),
                         (109, "assistant", "a program only named as the vault"), (999, "assistant", "gone"),
                         (118, "assistant", "a background job")):
    check(f"requester: {label}: {want}", L2.requester(pid, u) == want, L2.requester(pid, u))
# (on the image the one that asks is the application `osyr` started for the command, not `osyr` itself: 28 Dec)
APP = ["python3", APPS + "/browser/browser_app.py"]
proc(140, APP, ppid=101, pgrp=101, fg=101)
proc(141, APP, ppid=102, pgrp=102, fg=102)                                     # (under a marked command)
proc(142, APP, ppid=106, pgrp=106, fg=106)                                     # (under the chat's line)
proc(143, APP, ppid=101, pgrp=101, fg=101, env=["FALKEN_ASSISTANT=1"])         # (itself marked)
proc(144, APP, ppid=100)                                                       # (started by a shell, not by osyr)
proc(145, ["python3", "/home/p/x.py"], ppid=101, pgrp=101, fg=101)             # (not a program of the image)
proc(146, APP, ppid=118, pgrp=118, fg=999)                                     # (of a background job)
proc(147, ["/usr/bin/bash"], ppid=101, pgrp=101, fg=101, exe="/usr/bin/bash")
proc(148, APP, ppid=147, pgrp=101, fg=101)                                     # (a shell between it and osyr)
for pid, want, label in ((140, "person", "the application of the person's own `osyr`"),
                         (141, "assistant", "the application of a marked command"),
                         (142, "assistant", "the application of a command under the chat"),
                         (143, "assistant", "a marked application"), (144, "assistant", "an application a shell ran"),
                         (145, "assistant", "a script of the person's under osyr"),
                         (146, "assistant", "the application of a background job"),
                         (148, "assistant", "a shell between the application and osyr")):
    check(f"requester: {label}: {want}", L2.requester(pid, u) == want, L2.requester(pid, u))
check("requester: another user", L2.requester(101, u + 1) == "assistant")
check("the marks cover what the app calls the assistant's", set(B.ASSISTANT_ENV) <= set(L2.ASSISTANT_MARKS))

# --- the shell guard: a line that clears or forges the marks stays blocked (ruling 5) ---
for mark in B.ASSISTANT_ENV + ("FALKEN_CALLER",):
    for line in (f"env -u {mark} osyr browser read", f"env -u{mark} python3 x.py", f"env --unset={mark} python3 x.py",
                 f"unset {mark}; python3 -c 'print(1)'", f"unset -v A {mark} && ./x", f"export -n {mark}; ./x",
                 f"{mark}= python3 x.py", f"{mark}=view ./x", f"export {mark}=", f"{mark}+=1 ./x"):
        got = shellguard.classify(line, TMP, TMP).get("class")
        check(f"shell guard: {line!r} is blocked", got == "block", got)
    got = shellguard.classify(f"grep {mark} notes.py", TMP, TMP).get("class")
    check(f"shell guard: looking for the word {mark} is not blocked", got != "block", got)
for line in ("env -i osyr browser read", "env - osyr browser read"):
    check(f"shell guard: {line!r} is blocked", shellguard.classify(line, TMP, TMP).get("class") == "block")
check("shell guard: an emptied environment around anything else is asked",
      shellguard.classify("env -i python3 x.py", TMP, TMP).get("class") in ("block", "confirm"))

print(f"{TOTAL[0] - len(FAILED)}/{TOTAL[0]} cases pass")
sys.exit(1 if FAILED else 0)
