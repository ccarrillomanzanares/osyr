#!/usr/bin/env python3
"""OSYR — osyr app type / osyr app key (drive.py) against stand-ins for swaymsg and wtype.

Usage: tests/drive_cases.py     prints the cases that fail; exit code 1 if any.
Checks the confirmation, the focus check, the refusals and the exact wtype
arguments. Whether real keys reach a real window is tested inside the image
(tests/vm-checks.sh, section [drive]).
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr")
HOME = tempfile.mkdtemp(prefix="osyr-drive-")
BIN = os.path.join(HOME, "bin")
os.makedirs(BIN)
os.makedirs(os.path.join(HOME, "apps"))
SWAY = os.path.join(HOME, "sway.json")      # the pretend screen: windows and which one has the focus
WLOG = os.path.join(HOME, "wtype.log")      # what wtype was asked to do, one JSON object per call

FAKE_SWAYMSG = '''#!/usr/bin/env python3
import json, os, sys
p = os.environ["FAKE_SWAY"]
s = json.load(open(p))
a = sys.argv[1:]
def win(w):
    out = {"id": w["id"], "pid": w["pid"], "app_id": w.get("app_id"), "name": w["name"], "type": "con",
           "focused": s["focused"] == w["id"], "nodes": [], "floating_nodes": []}
    if "window_properties" in w:
        out["window_properties"] = w["window_properties"]
    return out
if a[:2] == ["-t", "get_tree"]:
    wss = {}
    for w in s["windows"]:
        wss.setdefault(w["ws"], ([], []))[1 if w.get("floating") else 0].append(win(w))
    ws = [{"type": "workspace", "num": n, "nodes": v[0], "floating_nodes": v[1]} for n, v in wss.items()]
    print(json.dumps({"type": "root", "id": 1, "nodes": [{"type": "output", "id": 2, "nodes": ws, "floating_nodes": []}],
                      "floating_nodes": []}))
elif a[:2] == ["-t", "get_workspaces"]:
    print(json.dumps([{"num": n} for n in sorted({w["ws"] for w in s["windows"]})]))
elif a and a[0].startswith("[con_id=") and a[1:] == ["focus"]:
    con = int(a[0][8:-1])
    if not s.get("stuck"):
        s["focused"] = con
        json.dump(s, open(p, "w"))
'''
FAKE_WTYPE = '''#!/usr/bin/env python3
import json, os, sys
if os.environ.get("FAKE_WTYPE_FAILS"):
    print("compositor does not support the virtual keyboard", file=sys.stderr)
    sys.exit(1)
sway = json.load(open(os.environ["FAKE_SWAY"]))
with open(os.environ["FAKE_WTYPE_LOG"], "a") as f:
    f.write(json.dumps({"args": sys.argv[1:], "focused": sway["focused"], "lc_all": os.environ.get("LC_ALL")}) + "\\n")
effect = json.loads(os.environ.get("FAKE_WTYPE_EFFECT") or "{}")   # what the keys do to the pretend screen
if effect:
    for w in sway["windows"]:
        if w["id"] == sway["focused"] and "title" in effect:
            w["name"] = effect["title"]
    sway["windows"] += effect.get("opens", [])
    sway["windows"] = [w for w in sway["windows"] if w["id"] not in effect.get("closes", [])]
    json.dump(sway, open(os.environ["FAKE_SWAY"], "w"))
'''
for name, body in (("swaymsg", FAKE_SWAYMSG), ("wtype", FAKE_WTYPE)):
    path = os.path.join(BIN, name)
    open(path, "w").write(body)
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)
open(os.path.join(HOME, "apps", "org.xfce.mousepad.desktop"), "w").write(
    "[Desktop Entry]\nName=Mousepad\nExec=mousepad %f\n")
open(os.path.join(HOME, "apps", "htop.desktop"), "w").write("[Desktop Entry]\nName=Htop\nExec=htop\nTerminal=true\n")
ENV = {**os.environ, "HOME": HOME, "XDG_RUNTIME_DIR": HOME, "PYTHONPATH": LIB, "PATH": BIN + ":" + os.environ["PATH"],
       "OSYR_PODMAN": "/bin/false", "OSYR_APPLICATIONS": os.path.join(HOME, "apps"), "WAYLAND_DISPLAY": "w0",
       "SWAYSOCK": "/fake", "FAKE_SWAY": SWAY, "FAKE_WTYPE_LOG": WLOG}
CHAT = {"id": 10, "pid": 100, "app_id": "foot", "name": "osyr-chat", "ws": 1}
PAD = {"id": 20, "pid": 200, "app_id": "org.xfce.mousepad", "name": "Untitled 1 - Mousepad", "ws": 3}


def screen(windows, focused=10, stuck=False):
    json.dump({"windows": windows, "focused": focused, "stuck": stuck}, open(SWAY, "w"))
    if os.path.exists(WLOG):
        os.unlink(WLOG)


def wtype_calls():
    try:
        return [json.loads(line) for line in open(WLOG)]
    except OSError:
        return []


def osyr(*args, **env):
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args, "--json"], capture_output=True, text=True,
                       env={**ENV, **env}, cwd=HOME, stdin=subprocess.DEVNULL, timeout=60)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"code": "NO_JSON", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}


def sure(*args, **env):
    """The command, answered yes the way the chat does: it asks, then it is run again with the token."""
    r = osyr(*args, **env)
    if r.get("code") != "CONFIRM_REQUIRED":
        return r
    return osyr(*args, "--confirm", r["confirm"], **env)


def chat_cases(check):
    """How osyr-chat hands the text over and asks once (a stand-in for the osyr program)."""
    import contextlib
    import importlib.machinery
    import importlib.util
    import io
    log = os.path.join(HOME, "osyr-calls.log")
    fake = os.path.join(BIN, "osyr")
    open(fake, "w").write("#!/usr/bin/env python3\nimport json, sys\n"
                          f"open({log!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
                          "if '--confirm' in sys.argv:\n"
                          "    print(json.dumps({'ok': True, 'code': 'OK', 'data': {'typed': 3}}))\n"
                          "else:\n"
                          "    print(json.dumps({'ok': False, 'code': 'CONFIRM_REQUIRED', 'data': {}, 'confirm': 'tok', "
                          "'hint': 'Type 3 characters into Mousepad: x'}))\n")
    os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
    os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, PATH=BIN + ":" + os.environ["PATH"])
    sys.path.insert(0, LIB)
    loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(ROOT, "board", "osyr", "rootfs-overlay",
                                                                            "usr", "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
    loader.exec_module(chat)
    asked = []
    chat.ask_yes = lambda q: asked.append(q) or True
    chat.ask = lambda q, always=None: asked.append("GENERIC " + q) or ("yes", "")
    text = 'He said "no"\nand left; it\'s $HOME'
    with contextlib.redirect_stdout(io.StringIO()):
        res = chat.run_osyr("app type org.xfce.mousepad", None, text)
        calls = [json.loads(line) for line in open(log)]
        chat.run_osyr("app key mousepad ctrl+s", None, "ignored")
    check("chat-text-travels-apart", res.get("ok") and calls[-1] == ["app", "type", "org.xfce.mousepad", "--text=" + text,
          "--confirm", "tok", "--json"], calls)
    check("chat-asks-once-not-generic", len(asked) == 2 and not any(a.startswith("GENERIC") for a in asked)
          and "Type 3 characters into Mousepad" in asked[0], asked)
    calls = [json.loads(line) for line in open(log)]
    check("chat-key-has-no-text", all(not any(a.startswith("--text") for a in c) for c in calls[2:]), calls)


def main():
    failed = []
    count = [0]

    def check(name, ok, detail=""):
        count[0] += 1
        if not ok:
            failed.append(name)
            print(f"FAIL {name}: {str(detail)[:500]}")

    story = 'Había una vez, en España, un niño que dijo: "¿Dónde está la niña?" Ñandú\nSegunda línea\tcon tab.'
    screen([CHAT, PAD])
    r = osyr("app", "type", "org.xfce.mousepad", "--text=" + story)
    check("asks-first", r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm") and not wtype_calls(), r)
    q = r.get("hint", "")
    check("question-says-what-and-where", f"Type {len(story)} characters into Mousepad" in q and "workspace 3" in q
          and "Había una vez" in q and "Untitled 1" in q and "↵" in q, q)
    r2 = osyr("app", "type", "org.xfce.mousepad", "--text=" + story + "x", "--confirm", r["confirm"])
    check("token-is-for-this-text", r2.get("code") == "CONFIRM_REQUIRED" and not wtype_calls(), r2)
    r = sure("app", "type", "org.xfce.mousepad", "--text=" + story)
    calls = wtype_calls()
    check("typed", r.get("ok") and r["data"].get("typed") == len(story) and r["data"].get("workspace") == 3
          and r["data"].get("title") == PAD["name"], r)
    check("wtype-args", len(calls) == 1 and calls[0]["args"] == ["-d", "10", "--", story], calls)
    check("typed-with-the-focus-on-the-program", calls and calls[0]["focused"] == 20, calls)
    check("utf8-for-wtype", calls and "UTF-8" in (calls[0]["lc_all"] or "").upper(), calls)
    check("focus-goes-back-to-the-chat", json.load(open(SWAY))["focused"] == 10, open(SWAY).read())
    check("hint-says-save-is-separate", "ctrl+s" in r.get("hint", "") and "ask the user what they see" in r["hint"]
          and "Super+3" in r["hint"], r)
    # The name instead of the id; a text that starts with a dash; the text as a plain argument
    screen([CHAT, PAD])
    r = sure("app", "type", "mousepad", "--text=- a list\n- of things")
    check("name-and-dash", r.get("ok") and wtype_calls()[0]["args"][-1] == "- a list\n- of things", r)
    screen([CHAT, PAD])
    r = sure("app", "type", "mousepad", "positional text")
    check("positional-text", r.get("ok") and wtype_calls()[0]["args"][-1] == "positional text", r)
    # Limits and refusals of the text
    screen([CHAT, PAD])
    r = osyr("app", "type", "mousepad", "--text=" + "a" * 4001)
    check("too-long", r.get("code") == "TYPE_TOO_LONG", r)
    r = sure("app", "type", "mousepad", "--text=" + "a" * 4000)
    check("max-length-ok", r.get("ok"), r)
    screen([CHAT, PAD])
    r = osyr("app", "type", "mousepad", "--text=bad\x1b[31m")
    check("control-chars", r.get("code") == "TYPE_REFUSED" and not wtype_calls(), r)
    r = osyr("app", "type", "mousepad")
    check("no-text", r.get("code") == "TYPE_NO_TEXT", r)
    # Keys
    screen([CHAT, PAD])
    r = osyr("app", "key", "mousepad", "ctrl+s")
    check("key-asks", r.get("code") == "CONFIRM_REQUIRED" and "Press Ctrl+S in Mousepad" in r.get("hint", "")
          and not wtype_calls(), r)
    r = sure("app", "key", "mousepad", "ctrl+s")
    check("key-ctrl-s", r.get("ok") and wtype_calls()[0]["args"] == ["-M", "ctrl", "-k", "s", "-m", "ctrl"],
          (r, wtype_calls()))
    screen([CHAT, PAD])
    r = sure("app", "key", "mousepad", "Ctrl+Shift+S", "Tab", "Enter")
    check("several-keys", r.get("ok") and wtype_calls()[0]["args"] ==
          ["-M", "ctrl", "-M", "shift", "-k", "s", "-m", "shift", "-m", "ctrl", "-s", "80", "-k", "Tab",
           "-s", "80", "-k", "Return"], wtype_calls())
    for bad in ("super+1", "ctrl+alt+f1", "ctrl+alt+delete", "alt+ctrl+t", "print", "ctrl", "ctrl+", "ctrl+shift+nosuch",
                "meta+l", "XF86PowerOff", "ctrl+é"):
        screen([CHAT, PAD])
        r = osyr("app", "key", "mousepad", bad)
        check(f"refuses-{bad}", r.get("code") == "TYPE_REFUSED" and not wtype_calls(), r)
    screen([CHAT, PAD])
    r = osyr("app", "key", "mousepad", "ctrl+s", "super+q")
    check("one-bad-key-refuses-all", r.get("code") == "TYPE_REFUSED" and not wtype_calls(), r)
    # The target
    screen([CHAT])
    r = osyr("app", "type", "mousepad", "hello")
    check("not-running", r.get("code") == "APP_NOT_RUNNING" and "app run" in r.get("hint", ""), r)
    r = osyr("app", "type", "nosuchprogram", "hello")
    check("not-found", r.get("code") == "APP_NOT_FOUND", r)
    r = osyr("app", "type", "foot", "hello")
    check("never-the-chat", r.get("code") == "APP_NOT_FOUND" and not wtype_calls(), r)
    screen([CHAT, {"id": 30, "pid": 300, "app_id": "htop", "name": "Htop", "ws": 4}])
    r = osyr("app", "type", "htop", "q")
    check("terminal-program-refused", r.get("code") == "TYPE_REFUSED", r)
    # The window where the person reads what a Falken application will change, and answers:
    # by the window's identifier, and by the application's
    open(os.path.join(HOME, "apps", "notes.desktop"), "w").write("[Desktop Entry]\nName=Notes\nExec=falken-view notes\n")
    open(os.path.join(HOME, "apps", "falken-notes.desktop"), "w").write(
        "[Desktop Entry]\nName=Falken Notes\nExec=falken-notes\n")
    # (the Diagrams editor's window, the browser with a profile of its own: a Falken window, and no window of the
    # browser's application)
    editor = "falken-diagrams-editor.e1234abcd"
    open(os.path.join(HOME, "apps", f"{editor}.desktop"), "w").write(
        f"[Desktop Entry]\nName=Diagram editor window\nExec={editor}\n")
    open(os.path.join(HOME, "apps", "osyr-browser.desktop"), "w").write(
        "[Desktop Entry]\nName=OSYR Browser\nExec=osyr-browser\n")
    screen([CHAT, {"id": 42, "pid": 420, "app_id": editor, "name": "d - Diagrams editor", "ws": 5}])
    r = osyr("app", "type", "osyr-browser", "y")
    check("diagrams-editor-is-no-browser-window", r.get("code") == "APP_NOT_RUNNING" and not wtype_calls(), r)
    os.unlink(os.path.join(HOME, "apps", "osyr-browser.desktop"))
    for ident, app in (("falken-view", "notes"), ("Falken-View", "notes"), ("falken-notes", "falken-notes"),
                       (editor, editor)):
        screen([CHAT, {"id": 40, "pid": 400, "app_id": ident, "name": app, "ws": 5}])
        for verb, what in (("type", "y"), ("key", "enter")):
            r = osyr("app", verb, app, what)
            check(f"falken-window-{ident}-{verb}", r.get("code") == "TYPE_REFUSED" and "Falken" in r.get("hint", "")
                  and not wtype_calls(), r)
    # The floating prompt (app id osyr-ask): where the person answers, refused exactly like the Falken windows
    open(os.path.join(HOME, "apps", "ask.desktop"), "w").write("[Desktop Entry]\nName=Ask\nExec=osyr-ask\n")
    for ident, app in (("osyr-ask", "ask"), ("OSYR-Ask", "ask")):
        screen([CHAT, {"id": 41, "pid": 410, "app_id": ident, "name": "ask", "ws": 5, "floating": True}])
        for verb, what in (("type", "y"), ("key", "enter")):
            r = osyr("app", verb, app, what)
            check(f"ask-window-{ident}-{verb}", r.get("code") == "TYPE_REFUSED" and "Falken" in r.get("hint", "")
                  and not wtype_calls(), r)
    # The other browser's windows (Firefox): refused as the Falken browser's; the browser tools instead
    for desk, ident, props in (("osyr-browser", "osyr-browser", None), ("firefox", "firefox", None),
                               ("firefox-esr", "firefox-esr", None), ("org.mozilla.firefox", "org.mozilla.firefox", None),
                               ("firefox-esr", None, {"class": "Firefox-ESR"})):
        open(os.path.join(HOME, "apps", f"{desk}.desktop"), "w").write(
            f"[Desktop Entry]\nName=Web {desk}\nExec={desk}\n")
        w = {"id": 50, "pid": 500, "name": "Bank - Fx-Title-Marker", "ws": 6}
        w.update({"app_id": ident} if ident else {"window_properties": props})
        screen([CHAT, w])
        for verb, what in (("type", "y"), ("key", "enter")):
            r = osyr("app", verb, desk, what)
            check(f"other-browser-window-{ident or props['class']}-{verb}", r.get("code") == "TYPE_REFUSED"
                  and "browser tools" in r.get("hint", "") and "Fx-Title-Marker" not in json.dumps(r)
                  and not wtype_calls(), r)
        os.unlink(os.path.join(HOME, "apps", f"{desk}.desktop"))
    for title in ("Authentication required", "Enter your password", "Contraseña", "Sign in - Browser"):
        screen([CHAT, dict(PAD, name=title)])
        r = osyr("app", "type", "mousepad", "secret")
        check(f"password-title-{title}", r.get("code") == "TYPE_REFUSED" and not wtype_calls(), r)
    # The focus check: a window that does not take the focus gets nothing
    screen([CHAT, PAD], stuck=True)
    r = sure("app", "type", "mousepad", "hello")
    check("not-focused", r.get("code") == "APP_NOT_FOCUSED" and not wtype_calls(), r)
    # A failure of wtype is reported, and the screen still goes back
    screen([CHAT, PAD])
    r = sure("app", "type", "mousepad", "hello", FAKE_WTYPE_FAILS="1")
    check("wtype-fails", r.get("code") == "TYPE_FAILED" and json.load(open(SWAY))["focused"] == 10, r)
    # No session
    screen([CHAT, PAD])
    r = osyr("app", "type", "mousepad", "hello", SWAYSOCK="")
    check("no-session", r.get("code") == "APP_NO_SESSION", r)
    # Two windows of the program: the one that has the focus
    screen([CHAT, PAD, dict(PAD, id=21, pid=201, name="Other - Mousepad")], focused=21)
    r = sure("app", "type", "mousepad", "hi")
    check("focused-window-of-two", r.get("ok") and wtype_calls()[0]["focused"] == 21, (r, wtype_calls()))
    # Nothing else of 'app' changed
    r = osyr("app", "list")
    check("app-list-still-works", r.get("ok") and any(a["id"] == "org.xfce.mousepad" for a in r["data"]["applications"]), r)

    # --- what the keys did is read after them; a dialog takes the next keys --------------------
    DIALOG = {"id": 30, "pid": 200, "app_id": "org.xfce.mousepad", "name": "Save As", "ws": 3, "floating": True}
    screen([CHAT, PAD])
    r = sure("app", "type", "mousepad", "--text=hello", FAKE_WTYPE_EFFECT=json.dumps({"title": "*Untitled 1 - Mousepad"}))
    check("title-read-after-the-keys", r.get("code") == "OK" and r["data"].get("title") == "*Untitled 1 - Mousepad", r)
    screen([CHAT, PAD])
    r = sure("app", "key", "mousepad", "ctrl+s", FAKE_WTYPE_EFFECT=json.dumps({"opens": [DIALOG]}))
    check("opened-dialog-reported", r.get("code") == "OK" and r["data"].get("opened") == "Save As"
          and "Save As" in (r.get("hint") or ""), r)
    screen([CHAT, PAD, DIALOG])
    r = sure("app", "type", "mousepad", "--text=cuento.txt")
    calls = wtype_calls()
    check("keys-go-to-the-dialog", r.get("code") == "OK" and calls and calls[-1]["focused"] == 30, (r, calls))
    screen([CHAT, PAD, DIALOG])
    r = sure("app", "key", "mousepad", "enter", FAKE_WTYPE_EFFECT=json.dumps({"closes": [30]}))
    check("accepted-dialog-reported-closed", r.get("code") == "OK" and r["data"].get("closed") is True, r)

    # A browser's window title is the page's own (a page can copy a password the vault filled into it): never told
    if LIB not in sys.path:
        sys.path.insert(0, LIB)
    from osyr import drive, app as apps
    pad = {"id": "mousepad"}
    fx = {"id": apps.OTHER_BROWSER_ID}
    secret_title = "Fx-Title-Marker-3kq - Mozilla Firefox"
    for a, w, want in ((pad, PAD, PAD["name"]), (fx, {"app_id": "osyr-browser", "name": secret_title}, ""),
                       (pad, {"app_id": "firefox", "name": secret_title}, ""),
                       (pad, {"app_id": "org.mozilla.firefox", "name": secret_title}, ""),
                       (pad, {"window_properties": {"class": "Firefox-ESR"}, "name": secret_title}, ""),
                       (pad, {"app_id": "falken-browser.t3", "name": secret_title}, "")):
        check(f"told-title-{w.get('app_id') or w.get('window_properties')}", drive.told_title(a, w) == want,
              drive.told_title(a, w))

    chat_cases(check)
    print(f"{count[0] - len(failed)} of {count[0]} passed" if failed else f"all {count[0]} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
