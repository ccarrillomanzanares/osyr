#!/usr/bin/env python3
"""OSYR — the Diagrams application in OSYR: its capabilities as osyr commands and as the chat's tools.

Usage: tests/diagrams_cases.py     prints the cases that fail; exit code 1 if any.
The Diagrams application itself (its description language, layouts, draw.io files, pictures, hostile files) is tested
in the Falken repository (tests/test_diagrams.py). Here: the osyr command line with a description in --description,
the file it writes read as plain XML, the exports with no other program, and the tools the chat offers. No window
opens.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-diagrams-"))
for var in ("NOTES_DIR", "OSYR_SANDBOX", "OSYR_FALKEN_APPS", "OSYR_APP_TOOLS", "XDG_CONFIG_HOME", "XDG_STATE_HOME",
            "WAYLAND_DISPLAY", "FALKEN_CALLER", "DOCUMENTS_DIR", "DOWNLOADS_DIR", "FALKEN_CONVERT"):
    os.environ.pop(var, None)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_CACHE_HOME=os.path.join(HOME, "cache"), PHOTOS_DIR=os.path.join(HOME, "Pictures"),
                  FALKEN_APPS=os.path.join(OVERLAY, "lib", "falken", "apps"),
                  FALKEN_AUDIT=os.path.join(HOME, "audit.jsonl"), FALKEN_STATE=os.path.join(HOME, "state"),
                  FALKEN_RUNTIME=os.path.join(HOME, "run"), FALKEN_VIEW_CMD="none")
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)

FAILED = []
TOTAL = 0
DOCS = os.path.join(HOME, "Documents")


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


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


def osyr(*args):
    env = dict(os.environ, PYTHONPATH=LIB)
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args, "--json"], capture_output=True, text=True,
                       timeout=120, env=env)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "code": "NO_JSON", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}


def boxes(name):
    """The words of the boxes of a .drawio, read as plain XML (as bench/verify.py does)."""
    root = ET.parse(os.path.join(DOCS, name + ".drawio")).getroot()
    cells = list(root.iter("mxCell"))
    parents = {c.get("parent") for c in cells}
    return sorted(c.get("value") for c in cells if c.get("vertex") == "1" and c.get("value")
                  and c.get("id") not in parents and c.get("id") != "title")


def commands():
    r = osyr("diagrams", "new", "Order handling", "--description",
             "(Start) -> [Take the order]\nTake the order -> {In stock?}\nIn stock? -> [Send it]: yes\n"
             "In stock? -> [Order it]: no\nSend it -> (End)")
    check("osyr diagrams new: the description in --description, line ends kept", r.get("ok") and
          r["data"]["boxes"] == 6 and os.path.exists(os.path.join(DOCS, "order-handling.drawio")), r)
    check("the file is mxGraph XML with the boxes", r.get("ok") and boxes("order-handling") == sorted(
        ["Start", "Take the order", "In stock?", "Send it", "Order it", "End"]), boxes("order-handling") if r.get("ok") else r)
    r = osyr("diagrams", "read", "order")
    check("osyr diagrams read", r.get("ok") and "In stock?" in r["data"]["description"]
          and r["data"]["description"].startswith("<diagram-text>"), r)
    r = osyr("diagrams", "add", "order", "[Pack it]", "--after", "take the order")
    check("osyr diagrams add after a step", r.get("ok") and "Pack it" in boxes("order-handling"), r)
    r = osyr("diagrams", "change", "order", "--item", "Send it", "--to", "Ship it")
    check("osyr diagrams change", r.get("ok") and "Ship it" in boxes("order-handling")
          and "Send it" not in boxes("order-handling"), r)
    r = osyr("diagrams", "undo")
    check("undo puts the words back", r.get("ok") and "Send it" in boxes("order-handling"), r)
    # 18 Dec 2026 (exam 6): the plain arrow line both models wrote for a web application's infrastructure is an
    # infrastructure diagram with its pictures, and the hint says how to make the DMZ a zone; a flowchart that only
    # has a "Database" box stays a flowchart
    r = osyr("diagrams", "new", "Shop servers", "--description",
             "Internet -> Firewall -> DMZ (Load Balancer -> Web Server 1, Web Server 2) -> App Server -> Database")
    check("plain infrastructure words make an infrastructure diagram", r.get("ok") and r["data"]["kind"] == "infrastructure"
          and "group DMZ" in (r.get("hint") or ""), r)
    x = open(os.path.join(DOCS, "shop-servers.drawio"), encoding="utf-8").read().lower() if r.get("ok") else ""
    check("the plain Firewall box got the firewall's shape", "mxgraph.networks.firewall" in x, x[:300])
    # the false positives and misses of the review of 18 Dec 2026: a word that is also an everyday one is not enough
    for title, d in (("Restaurant service", "Client -> Host -> Server -> Router"), ("Payment", "Client -> Gateway -> Database -> Mail"),
                     ("Woodshop", "Saw -> Router -> Sander -> Storage"), ("Sales", "Client -> Switch -> Backup -> Phone"),
                     ("Train journey", "Start -> Station -> Switch -> Mobile -> Cloud")):
        r = osyr("diagrams", "new", title, "--description", d)
        check(f"not infrastructure: {d}", r.get("ok") and r["data"]["kind"] == "flowchart", r)
    for title, d in (("Web FR", "Internet -> Pare-feu -> Répartiteur de charge -> Serveur web -> Base de données"),
                     ("Web DE", "Internet -> Firewall -> Lastverteiler -> Webserver -> Datenbank"),
                     ("Web plural", "Internet -> Firewalls -> Load Balancers -> Servers -> Databases"),
                     ("Web case", "INTERNET -> FIREWALL -> LOAD BALANCER -> DATABASE"),
                     ("Web PT", "Internet -> Firewall -> Balanceador de carga -> Servidor -> Banco de dados"),
                     ("Web IT", "Internet -> Firewall -> Bilanciatore di carico -> Server -> Base di dati"),
                     ("Web CA", "Internet -> Tallafocs -> Servidor -> Base de dades"),
                     ("Web DMZ", "Internet -> DMZ -> Server -> Database")):
        r = osyr("diagrams", "new", title, "--description", d)
        check(f"infrastructure: {d}", r.get("ok") and r["data"]["kind"] == "infrastructure", r)
    r = osyr("diagrams", "new", "Login steps", "--description", "Login -> Check -> Database -> Done")
    check("a flowchart with one Database box stays a flowchart", r.get("ok") and r["data"]["kind"] == "flowchart", r)
    r = osyr("diagrams", "new", "Typed zone", "--description",
             "group DMZ: fw [firewall], web1 [server]\nInternet -> fw -> web1")
    check("typed boxes and a group still say what they say", r.get("ok") and r["data"]["kind"] in ("infrastructure", "network"), r)
    for fmt, magic in (("pdf", b"%PDF"), ("png", b"\x89PNG"), ("svg", b"<svg")):
        r = osyr("diagrams", "export", "order", "--format", fmt)
        with open(r["data"]["path"], "rb") if r.get("ok") else open(os.devnull, "rb") as fh:
            head = fh.read(4)
        check(f"osyr diagrams export {fmt}: no other program", r.get("ok") and head == magic, r)
    r = osyr("diagrams", "show", "order")
    check("osyr diagrams show without a screen says so", r.get("code") == "NO_VIEW", r)
    r = osyr("diagrams", "find", "stock")
    check("osyr diagrams find by the words of a box", r.get("ok") and r["data"]["total"] == 1, r)
    r = osyr("diagrams", "delete", "order")
    check("osyr diagrams delete asks first", r.get("code") == "CONFIRM_REQUIRED"
          and os.path.exists(os.path.join(DOCS, "order-handling.drawio")), r)


def tools():
    chat = load_chat()
    names = {t["function"]["name"] for t in chat.tools_now(True)}
    want = {"diagrams_find", "diagrams_read", "diagrams_show", "diagrams_new", "diagrams_add", "diagrams_change",
            "diagrams_remove", "diagrams_export", "diagrams_delete", "diagrams_undo", "diagrams_hide"}
    check("the chat offers the diagrams tools (undo and hide too)", want <= names, sorted(names))
    check("not its plumbing", not names & {"diagrams_state", "diagrams_revert", "diagrams_discard",
                                           "diagrams_restore", "diagrams_browse", "diagrams_exported"}, sorted(names))
    for form in ("named", "choose"):
        chat = load_chat(OSYR_APP_TOOLS=form)
        first = {t["function"]["name"] for t in chat.tools_now(True)}
        check(f"{form}: use_diagrams at first, its tools apart", "use_diagrams" in first
              and not first & {"diagrams_new"}, sorted(first))
        check(f"{form}: the application the user names", chat.apps_named("draw me a diagram of it") == {"diagrams"},
              chat.apps_named("draw me a diagram of it"))


def app_call(name, arguments):
    """One tools/call to the application itself, over its stdio (what the chat's tool call becomes)."""
    app = os.path.join(OVERLAY, "lib", "falken", "apps", "diagrams", "diagrams_app.py")
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18",
             "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": name, "arguments": arguments}}]
    p = subprocess.run([sys.executable, "-B", app], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                       capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, PYTHONPATH=os.path.join(OVERLAY, "lib", "falken")))
    out = {}
    for line in p.stdout.splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        out[m.get("id")] = m.get("result")
    res = out.get(3) or {}
    text = (res.get("structuredContent") or {}) if isinstance(res.get("structuredContent"), dict) else {}
    if not text:
        try:
            text = json.loads(res["content"][0]["text"])
        except (KeyError, IndexError, ValueError, TypeError):
            text = {"raw": res}
    return text, {t["name"]: t for t in (out.get(2) or {}).get("tools", [])}


def missing_description():
    """11 Dec 2026, pilot 3: diagrams_new sent without description (and with from empty) was told BAD_ARGS with
    the whole grammar, and the model gave up. Now the schema requires it and the hint is one short example."""
    r, listed = app_call("new", {"title": "Restaurant Booking System", "kind": "c4", "direction": "down", "from": ""})
    hint = str(r.get("hint") or "")
    check("diagrams new: description is required in the schema", "description" in
          listed["new"]["inputSchema"]["required"] and "from" not in listed["new"]["inputSchema"]["properties"],
          listed.get("new"))
    check("diagrams new without description: BAD_ARGS, short hint with a c4 example, no grammar",
          r.get("code") == "BAD_ARGS" and hint.startswith("Call diagrams_new again with description")
          and "[person]" in hint and len(hint) < 300 and "Org chart or mind map" not in hint, r)
    r, _ = app_call("new", {"title": "Team", "kind": "org chart"})
    check("the hint's example follows the kind (org chart)", "CEO" in str(r.get("hint")), r)
    r, _ = app_call("new", {"title": "Plain"})
    check("no kind: a flow example", "(Start)" in str(r.get("hint")), r)
    r, _ = app_call("new", {"title": "Empty one", "description": "  "})
    check("an empty description is the same BAD_ARGS", r.get("code") == "BAD_ARGS"
          and "Call diagrams_new again with description" in str(r.get("hint")), r)
    r, _ = app_call("new", {"title": "Restaurant Booking", "kind": "c4", "from": "",
                            "description": "Customer [person]: books\nBookings [system]: takes them\n"
                                           "Customer -> Bookings: books"})
    check("an empty from is not an error: the diagram is made", r.get("ok") is True and
          os.path.exists(os.path.join(DOCS, "restaurant-booking.drawio")), r)
    r, listed = app_call("copy", {"title": "A copy", "from": "nothing-there"})
    check("diagrams copy exists (from has its own tool) and says where it fails",
          "copy" in listed and r.get("ok") is False and r.get("code") != "BAD_ARGS", r)


# --- The editor's engine (docs/FIREFOX-MAIN-PLAN.md, stage 4a): fakes only, no browser runs ----------------------

APPS = os.path.join(OVERLAY, "lib", "falken", "apps")
EDITOR = os.path.join(APPS, "diagrams", "diagrams_editor.py")

# A stand-in for the browser: reads the throw-away profile's proxy, speaks to the helper through it as the browser
# would (the one-time address, the cookie, the bridge page), tries what must be refused, and writes down what it saw
FAKE_BROWSER = r'''#!@PYTHON@ -I
import http.client, json, os, re, socket, sys
profile = sys.argv[sys.argv.index("--profile") + 1]
prefs = dict((m.group(1), json.loads(m.group(2))) for m in
             re.finditer(r'user_pref\("([^"]+)", (.*)\);', open(os.path.join(profile, "user.js")).read()))
url, port = sys.argv[-1], prefs["network.proxy.http_port"]
env = dict(os.environ)
def ask(method, target, headers={}, body=None):
    c = http.client.HTTPConnection(prefs["network.proxy.http"], port, timeout=10)
    c.request(method, target, body=body, headers=dict({"Host": "127.0.0.1:%d" % port}, **headers))
    r = c.getresponse()
    return r.status, dict(r.getheaders()), r.read()
origin = "http://127.0.0.1:%d" % port
first = ask("GET", url)
cookie = {"Cookie": first[1].get("Set-Cookie", "").split(";")[0]}
page = ask("GET", origin + "/", cookie)
drawio = ask("GET", origin + "/drawio/index.html", cookie)
other = ask("GET", "http://example.org/", cookie)
tunnel = ask("CONNECT", "example.org:443")
try:
    socket.create_connection(("127.0.0.1", @OTHER@), 3).close()
    outside = "connected"
except OSError as e:
    outside = type(e).__name__
json.dump({"argv": sys.argv, "env": env, "statuses": [first[0], page[0], drawio[0], other[0], tunnel[0]],
           "bridge": b"bridge.js" in page[2], "outside": outside, "pid": os.getpid()}, open("@SEEN@", "w"))
for name in ("ready", "exit"):
    ask("POST", origin + "/event", dict(cookie, Origin=origin), json.dumps({"event": name}).encode())
import time
time.sleep(30)
'''


def load_editor():
    sys.path.insert(0, os.path.dirname(EDITOR))
    spec = importlib.util.spec_from_file_location("diagrams_editor", EDITOR)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def fake_browser(folder, text):
    os.makedirs(folder, mode=0o755, exist_ok=True)
    os.chmod(folder, 0o755)
    for name in ("osyr-browser", "osyr-browser-bin"):
        with open(os.path.join(folder, name), "w") as fh:
            fh.write(text)
        os.chmod(os.path.join(folder, name), 0o755)


def editor_cases():
    ED = load_editor()
    top = os.path.join(HOME, "image")
    folder = os.path.join(top, "osyr-browser")
    drawio = os.path.join(HOME, "drawio")
    os.makedirs(os.path.join(drawio, "js"))
    for f in ("index.html", "js/app.min.js"):
        with open(os.path.join(drawio, f), "w") as fh:
            fh.write("x")
    os.environ["FALKEN_DRAWIO_DIR"] = drawio
    os.environ.pop("FALKEN_DIAGRAMS_ENGINE", None)
    ED.BROWSER_DIR, ED.BROWSER_TOP, ED.BROWSER_UID = folder, top, os.getuid()
    program = os.path.join(folder, "osyr-browser")

    kind, _ = ED.engine()
    check("no browser in the system: cog", kind == "cog", ED.engine())
    fake_browser(folder, "#!/bin/sh\n")
    os.chmod(top, 0o755)
    check("the browser is there: it shows the editor", ED.engine() == ("browser", program), ED.engine())
    check("installed() accepts it", ED.installed() is None, ED.installed())
    for label, path in (("its folder", folder), ("a folder above", top), ("its program", program),
                        ("its -bin", program + "-bin")):
        os.chmod(path, 0o775)
        check(f"a browser somebody else can change ({label}): not started, and never cog instead",
              ED.engine() == ("browser", None) and "could not be started" in (ED.installed() or ""), ED.engine())
        os.chmod(path, 0o755)
    ED.BROWSER_UID = os.getuid() + 1
    check("a browser of another account's: not started", ED.engine() == ("browser", None), ED.engine())
    ED.BROWSER_UID = os.getuid()

    profile = os.path.join(HOME, "prof")
    os.mkdir(profile, 0o700)
    app_id = "falken-diagrams-editor.e00000000"
    origin, url = "http://127.0.0.1:40000", "http://127.0.0.1:40000/open/t"
    cmd = [*ED.engine_command("browser", program, app_id, origin, profile), url]
    check("the browser's command line", cmd == [program, "--profile", os.path.join(profile, "browser"), "--no-remote",
                                               "--new-instance", "--name", app_id, "--class", app_id, url], cmd)
    check("cog's command line is as before", [*ED.engine_command("cog", "cog", app_id, origin, profile), url] ==
          ["cog", f"--gapplication-app-id={app_id}", "--proxy=http://127.0.0.1:40000/",
           "--ignore-host=127.0.0.1:40000", url])

    ED.write_profile(profile, 40000, os.path.join(HOME, "My Documents"))
    with open(os.path.join(profile, "config", "gtk-3.0", "bookmarks")) as fh:
        marks = fh.read()
    check("the file dialog has a bookmark to the person's Documents", marks == f"file://{HOME}/My%20Documents\n", marks)
    with open(os.path.join(profile, "browser", "chrome", "userChrome.css")) as fh:
        css = fh.read()
    page = ED.bridge_html("x" * 400, "en").decode()
    check("the toolbar is hidden only while the one tab is the editor's",
          css.startswith(':root:has(.tabbrowser-tab[selected][label$=" - Diagrams editor"])')
          and ":not(:has(.tabbrowser-tab:not([selected]))) #navigator-toolbox" in css
          and re.search(r"<title>x{200} - Diagrams editor</title>", page), css)
    user_js = os.path.join(profile, "browser", "user.js")
    prefs = dict(re.findall(r'user_pref\("([^"]+)", (.*)\);', open(user_js).read()))
    want = {"network.proxy.type": "1", "network.proxy.http": '"127.0.0.1"', "network.proxy.http_port": "40000",
            "network.proxy.ssl": '"127.0.0.1"', "network.proxy.ssl_port": "40000",
            "network.proxy.no_proxies_on": '""', "network.proxy.allow_hijacking_localhost": "true",
            "network.proxy.failover_direct": "false", "network.proxy.allow_bypass": "false",
            "network.dns.disabled": "true", "network.trr.mode": "5", "network.http.http3.enable": "false",
            "media.peerconnection.enabled": "false", "network.webtransport.enabled": "false",
            "network.captive-portal-service.enabled": "false", "network.connectivity-service.enabled": "false",
            "services.settings.server": '"data:,#remote-settings-dummy/v1"',
            "browser.safebrowsing.malware.enabled": "false", "browser.safebrowsing.phishing.enabled": "false",
            "extensions.update.enabled": "false", "extensions.systemAddon.update.enabled": "false",
            "extensions.autoDisableScopes": "15", "browser.startup.page": "0",
            "browser.sessionstore.resume_from_crash": "false",
            "browser.startup.homepage_override.mstone": '"ignore"', "startup.homepage_welcome_url": '""',
            "browser.aboutwelcome.enabled": "false",
            "network.http.max-persistent-connections-per-proxy": "6"}
    wrong = {k: prefs.get(k) for k, v in want.items() if prefs.get(k) != v}
    check("the profile's prefs: the helper as proxy with no bypass, no lookups, no UDP, no requests, no first run",
          not wrong, wrong)
    modes = [os.stat(p).st_mode & 0o777 for p in (os.path.join(profile, "browser"), os.path.join(profile, "home"), user_js)]
    check("the profile is this user's alone", modes == [0o700, 0o700, 0o600], modes)
    os.environ.update(DBUS_SESSION_BUS_ADDRESS="unix:path=/x", SWAYSOCK="/x", MOZ_X="1", WAYLAND_DISPLAY="wayland-1")
    env = ED.engine_env(profile, "browser", app_id)
    check("the browser's environment: HOME and runtime folder of its own, no bus, its own window name",
          env["HOME"] == os.path.join(profile, "home") and env["XDG_RUNTIME_DIR"] == os.path.join(profile, "run")
          and env["MOZ_APP_REMOTINGNAME"] == app_id and env["MOZ_ENABLE_WAYLAND"] == "1"
          and not {"DBUS_SESSION_BUS_ADDRESS", "SWAYSOCK", "MOZ_X", "FALKEN_AUDIT"} & set(env), env)
    check("cog's environment is as before", ED.engine_env(profile)["HOME"] == HOME
          and "MOZ_APP_REMOTINGNAME" not in ED.engine_env(profile))
    for k in ("DBUS_SESSION_BUS_ADDRESS", "SWAYSOCK", "MOZ_X", "WAYLAND_DISPLAY"):
        os.environ.pop(k, None)
    abi, ED.landlock_abi = ED.landlock_abi, lambda: 3
    check("no Landlock ABI 4: said before anything is opened (the browser)",
          "could not be started" in (ED.installed() or ""), ED.installed())
    ED.landlock_abi = abi
    log_cases(ED)
    window_cases(app_id, cmd)
    run_cases(ED, top, folder)
    os.environ.pop("FALKEN_DRAWIO_DIR", None)


def log_cases(ED):
    """The browser's background requests cannot use up the log of refusals."""
    lines = []
    real, ED.log = ED.log, lambda *w: lines.append(" ".join(w))
    srv = ED.Bridge("x", "x", HOME, None, None)
    try:
        for i in range(100):
            srv.note_refused("GET: another site: settings.example", elsewhere=True)
            srv.note_refused(f"GET: another site: h{i}", elsewhere=True)
        srv.note_refused("GET: no session")
    finally:
        srv.server_close()
        ED.log = real
    check("refusals: each once, other sites apart from the rest, the total kept",
          srv.refused == 201 and len(lines) == ED.REFUSALS_LOGGED + 2 and lines[0].count("settings.example") == 1
          and lines[-1] == "refused (GET: no session)", (srv.refused, len(lines), lines[-3:]))


class FakeSway:
    """sway's IPC, enough for the helper: the workspaces, and the one a command goes to."""

    def __init__(self):
        self.path, self.on, self.commands = os.path.join(HOME, "sway.sock"), 1, []
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.path)
        self.sock.listen(4)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                c = self.sock.accept()[0]
            except OSError:
                return
            with c, c.makefile("rb") as fh:
                while len(head := fh.read(14)) == 14:
                    n, kind = struct.unpack("<II", head[6:])
                    body = fh.read(n).decode()
                    if kind == 0:
                        self.commands.append(body)
                        self.on = int(body.rsplit(" ", 1)[1])
                    out = json.dumps([{"num": self.on, "focused": True}] if kind == 1 else [{"success": True}]).encode()
                    c.sendall(b"i3-ipc" + struct.pack("<II", len(out), kind) + out)


def window_cases(app_id, cmd):
    """The editor's window and process are never taken for the person's browser."""
    from osyr import front, other_browser
    node = {"id": 5, "type": "con", "pid": os.getpid(), "app_id": app_id, "name": "x - Diagrams editor", "nodes": []}
    check("front.py: the editor's window is OSYR's own, never read", front.classify(node)[0] == "own",
          front.classify(node))
    proc = os.path.join(HOME, "proc")
    d = os.path.join(proc, "4242")
    os.makedirs(d)
    fake = os.path.join(HOME, "image", "osyr-browser", "osyr-browser-bin")
    os.symlink(fake, os.path.join(d, "exe"))
    person = other_browser.profile_path()
    with open(os.path.join(d, "cmdline"), "wb") as fh:
        fh.write(b"".join(a.encode() + b"\0" for a in cmd))
    check("the launcher does not take the editor's copy for the person's (quit, hand-over)",
          other_browser.running(cmd[0], person, proc) is None, other_browser.running(cmd[0], person, proc))


def run_cases(ED, top, folder):
    """The whole helper with a stand-in for the browser, under its Landlock domain."""
    r = osyr("diagrams", "new", "Edit me", "--description", "A -> B")
    seen = os.path.join(HOME, "seen.json")
    other = socket.socket()
    other.bind(("127.0.0.1", 0))
    other.listen(1)
    fake_browser(folder, FAKE_BROWSER.replace("@PYTHON@", sys.executable).replace("@SEEN@", seen)
                 .replace("@OTHER@", str(other.getsockname()[1])))
    run = os.path.join(HOME, "run")
    code = ("import sys\nsys.path.insert(0, sys.argv[1])\nimport diagrams_editor as e\n"
            "e.BROWSER_DIR, e.BROWSER_TOP, e.BROWSER_UID = sys.argv[2], sys.argv[3], int(sys.argv[4])\n"
            "sys.exit(e.main(['--diagram', 'edit-me', '--lib', sys.argv[5]]))\n")
    env = dict(os.environ, FALKEN_APPS=APPS)
    sway = FakeSway()
    env["SWAYSOCK"] = sway.path
    p = subprocess.run([sys.executable, "-I", "-B", "-c", code, os.path.dirname(EDITOR), folder, top, str(os.getuid()),
                        os.path.join(OVERLAY, "lib", "falken")], capture_output=True, text=True, timeout=90, env=env)
    try:
        with open(seen) as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        got = {}
    check("the helper runs the browser and ends when it says exit", r.get("ok") and p.returncode == 0 and got,
          (r, p.returncode, p.stderr[-800:]))
    if not got:
        return
    check("a screen of its own, and back when it closes",
          sway.commands == ["workspace number 3", "workspace number 1"], sway.commands)
    check("through the proxy: the one-time address, the page, draw.io; another site and CONNECT are refused",
          got["statuses"] == [303, 200, 200, 403, 403] and got["bridge"], got["statuses"])
    abi = ED.landlock_abi()
    check("under the Landlock domain: no other port", got["outside"] == "PermissionError" or abi < 4, (abi, got["outside"]))
    profiles = [n for n in os.listdir(os.path.join(run, "diagrams-editor")) if n.startswith("profile-")]
    check("the throw-away profile is removed at exit", not profiles, profiles)
    with open(os.path.join(run, "diagrams-editor", "editor.json")) as fh:
        st = json.load(fh)
    check("the state: closed, the app id the window was given",
          st.get("phase") == "closed" and st.get("app_id") == got["env"].get("MOZ_APP_REMOTINGNAME"), st)
    # without a Landlock domain (an older kernel): the browser is not started at all
    os.unlink(seen)
    sway.on, sway.commands[:] = 1, []
    none = code.replace("sys.exit(", "e.confine_engine = lambda port: False\nsys.exit(")
    p = subprocess.run([sys.executable, "-I", "-B", "-c", none, os.path.dirname(EDITOR), folder, top, str(os.getuid()),
                        os.path.join(OVERLAY, "lib", "falken")], capture_output=True, text=True, timeout=90, env=env)
    other.close()
    with open(os.path.join(run, "diagrams-editor", "editor.json")) as fh:
        st = json.load(fh)
    check("no Landlock domain: the browser is not started, nothing is left",
          p.returncode == 1 and st.get("phase") == "failed" and not os.path.exists(seen)
          and not [n for n in os.listdir(os.path.join(run, "diagrams-editor")) if n.startswith("profile-")],
          (p.returncode, st, p.stderr[-300:]))
    check("... and the person is taken back to where they were",
          sway.commands == ["workspace number 3", "workspace number 1"], sway.commands)
    sway.commands[:] = []
    old = code.replace("sys.exit(", "e.landlock_abi = lambda: 3\nsys.exit(")
    p = subprocess.run([sys.executable, "-I", "-B", "-c", old, os.path.dirname(EDITOR), folder, top, str(os.getuid()),
                        os.path.join(OVERLAY, "lib", "falken")], capture_output=True, text=True, timeout=90, env=env)
    check("no Landlock ABI 4: no workspace is left", p.returncode == 1 and not sway.commands and not os.path.exists(seen),
          (p.returncode, sway.commands))
    sway.sock.close()


def main():
    commands()
    editor_cases()
    tools()
    missing_description()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
