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
import subprocess
import sys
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


def main():
    commands()
    tools()
    missing_description()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
