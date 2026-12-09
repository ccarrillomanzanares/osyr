#!/usr/bin/env python3
"""OSYR — the Contacts application in OSYR: its capabilities as osyr commands and as the chat's tools, the Agenda's
birthdays from the contacts, the name Mail would resolve, and the report's counts and rebuilt trace.

Usage: tests/contacts_cases.py     prints the cases that fail; exit code 1 if any.
The Contacts application itself (the file, search, merge, import, undo) is tested in the Falken repository
(tests/test_contacts.py). Nothing is shown here.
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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-contacts-"))
for var in ("NOTES_DIR", "OSYR_SANDBOX", "OSYR_FALKEN_APPS", "OSYR_APP_TOOLS", "XDG_CONFIG_HOME", "XDG_STATE_HOME",
            "WAYLAND_DISPLAY", "AGENDA_NOW", "CONTACTS_DIR"):
    os.environ.pop(var, None)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  AGENDA_DIR=os.path.join(HOME, "Calendar"), FALKEN_APPS=os.path.join(OVERLAY, "lib", "falken", "apps"),
                  FALKEN_AUDIT=os.path.join(HOME, "audit.jsonl"), FALKEN_STATE=os.path.join(HOME, "state"),
                  FALKEN_RUNTIME=os.path.join(HOME, "run"), FALKEN_VIEW_CMD="none")
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)

FAILED = []
TOTAL = 0
CARDS = os.path.join(HOME, "Contacts", "contacts.vcf")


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
    e = dict(os.environ, PYTHONPATH=LIB, AGENDA_NOW="2026-12-06 11:30", **env)
    p = subprocess.run([sys.executable, "-B", "-m", "osyr.cli", *args, "--json"], capture_output=True, text=True,
                       timeout=60, env=e)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "code": "NO_JSON", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}


def commands():
    r = osyr("contacts", "add", "Ana García López", "--email", "ana@example.com, ana.g@work.example", "--phone",
             "+34 600 111 222", "--birthday", "14 de diciembre de 1985", "--group", "family")
    check("osyr contacts add", r.get("ok") and r["data"]["exists"], r)
    r = osyr("contacts", "add", "Ana Pérez", "--email", "anap@example.com")
    check("osyr contacts add a second Ana", r.get("ok"), r)
    r = osyr("contacts", "find", "ana garcia")
    check("osyr contacts find: no accents, partial", r.get("ok") and [p["name"] for p in r["data"]["people"]]
          == ["Ana García López"] and r["data"]["people"][0]["emails"][0] == "ana@example.com", r)
    r = osyr("contacts", "get", "Ana")
    check("two Anas: AMBIGUOUS, both given, nothing chosen", r.get("code") == "AMBIGUOUS"
          and len(r["data"]["people"]) == 2, r)
    r = osyr("contacts", "delete", "Ana Pérez")
    check("osyr contacts delete asks first", r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm"), r)
    r = osyr("contacts", "find", "Pérez")
    check("and nothing was deleted", r.get("ok") and r["data"]["total"] == 1, r)
    path = os.path.join(HOME, "Downloads", "phone.vcf")
    os.makedirs(os.path.dirname(path))
    with open(path, "w", newline="") as f:
        f.write("BEGIN:VCARD\r\nVERSION:2.1\r\nN:Ruiz;Pedro;;;\r\nFN:Pedro Ruiz\r\nTEL;CELL:915 550 100\r\n"
                "EMAIL:pedro@example.org\r\nEND:VCARD\r\n")
    r = osyr("contacts", "import", "Downloads/phone.vcf")
    check("osyr contacts import a phone's file", r.get("ok") and r["data"]["added"] == 1, r)
    r = osyr("contacts", "export")
    check("osyr contacts export", r.get("ok") and r["data"]["people"] == 3 and os.path.isfile(r["data"]["file"]), r)
    r = osyr("contacts", "duplicates")
    check("osyr contacts duplicates", r.get("ok") and r["data"]["total"] == 0, r)


def agenda_birthdays():
    r = osyr("agenda", "birthdays", "--label", "Cumpleaños")
    check("osyr agenda birthdays: the one birthday saved, every year", r.get("ok") and r["data"]["added"] == 1, r)
    r = osyr("agenda", "list", "--day", "14 december")
    check("it is on its day", r.get("ok") and [e["title"] for e in r["data"]["events"]] == ["Cumpleaños: Ana García López"]
          and r["data"]["events"][0]["repeats"], r)
    r = osyr("agenda", "birthdays", "--label", "Cumpleaños")
    check("again: nothing repeated", r.get("ok") and r["data"]["added"] == 0 and r["data"]["already"] == 1, r)


def tools():
    chat = load_chat()
    names = {t["function"]["name"] for t in chat.tools_now(True)}
    want = {"contacts_find", "contacts_list", "contacts_get", "contacts_show", "contacts_add", "contacts_change",
            "contacts_delete", "contacts_merge", "contacts_duplicates", "contacts_import", "contacts_export",
            "contacts_undo", "agenda_birthdays"}
    check("the chat offers the contacts' capabilities", want <= names, sorted(n for n in names if "contact" in n))
    check("not its plumbing", not names & {"contacts_state", "contacts_revert"}, sorted(names))
    tool = next(t for t in chat.tools_now(True) if t["function"]["name"] == "contacts_add")
    props = tool["function"]["parameters"]["properties"]
    check("contacts_add: name required, emails and phones as text, another a boolean",
          tool["function"]["parameters"]["required"] == ["name"] and props["email"]["type"] == "string"
          and props["another"]["type"] == "boolean", tool)
    for form in ("named", "choose"):
        c = load_chat(OSYR_APP_TOOLS=form)
        first = {t["function"]["name"] for t in c.tools_now(True)}
        check(f"{form}: use_contacts at first, its tools apart", "use_contacts" in first and "contacts_find" not in first,
              sorted(first))
    check("the system prompt names Contacts", "contacts_find" in chat.SYSTEM, "")
    hint = chat.app_folder_hint({"ok": True, "data": {"path": "/x/Contacts/contacts.vcf"}}) if hasattr(
        chat, "app_folder_hint") else None
    check("the files tools point ~/Contacts to the application", "contacts" in json.dumps(chat.APP_FOLDERS), hint)


def report():
    from osyr import appsdiag
    old = os.environ.get("CONTACTS_DIR")
    os.environ["CONTACTS_DIR"] = os.path.join(HOME, "Contacts")
    try:
        c = appsdiag.checks("contacts")
    finally:
        os.environ.pop("CONTACTS_DIR", None) if old is None else os.environ.update(CONTACTS_DIR=old)
    check("the report counts the people", c == {"contacts": 3}, c)
    appsdiag.falken_state = lambda: os.path.join(HOME, "state")
    steps = appsdiag.contacts_steps()
    text = "\n".join(steps or [])
    check("the report's trace has the calls and their codes", steps and any(" add code=OK" in s for s in steps)
          and any(" get code=AMBIGUOUS" in s for s in steps) and any("import code=OK" in s and "format=2.1" in s
                                                                        for s in steps), steps)
    check("and no name, address or number", not any(w in text for w in ("Ana", "Garc", "example", "600", "Pedro",
                                                                           "915")), text)
    with open(os.path.join(HOME, "state", "contacts.log"), "a") as f:
        f.write(json.dumps({"t": "2026-12-08T10:00:00", "event": "add", "code": "OK", "s": 0.1, "name": "Planted Name",
                            "n": 1, "error": "bad error with spaces"}) + "\n")
        f.write(json.dumps({"t": "x", "event": "nonsense", "code": "OK"}) + "\n")
    steps = "\n".join(appsdiag.contacts_steps())
    check("a planted field never reaches the report", "Planted" not in steps and "nonsense" not in steps
          and "error=?" in steps, steps[-300:])


def main():
    commands()
    agenda_birthdays()
    tools()
    report()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
