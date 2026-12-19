#!/usr/bin/env python3
"""OSYR — the Sheets application in OSYR: its capabilities as osyr commands and as the chat's tools.

Usage: tests/sheets_cases.py     prints the cases that fail; exit code 1 if any.
The Sheets application itself (ODF, formulas, charts, files from elsewhere, hostile files) is tested in the Falken
repository (tests/test_sheets.py). Here no window opens and PDF goes to a stand-in for `osyr box convert`.
"""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-sheets-"))
for var in ("NOTES_DIR", "SHEETS_DIR", "OSYR_SANDBOX", "OSYR_FALKEN_APPS", "OSYR_APP_TOOLS", "XDG_CONFIG_HOME",
            "XDG_STATE_HOME", "WAYLAND_DISPLAY", "FALKEN_CALLER"):
    os.environ.pop(var, None)
FAKE = os.path.join(HOME, "fake-convert.py")
with open(FAKE, "w") as fh:
    fh.write("import json, os, sys\n"
             "src, fmt, out = sys.argv[1], sys.argv[3], sys.argv[5]\n"
             "open(out, 'xb').write(b'%PDF-1.4\\n%%EOF\\n')\n"
             "print(json.dumps({'ok': True, 'code': 'OK', 'data': {'file': out}}))\n")
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_CACHE_HOME=os.path.join(HOME, "cache"), SHEETS_TODAY="2026-04-10",
                  FALKEN_CONVERT=json.dumps([sys.executable, FAKE]),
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
                       timeout=60, env=env)
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "code": "NO_JSON", "data": {"out": p.stdout[-300:], "err": p.stderr[-300:]}}


def formula(name, ref):
    """The ODF formula of a cell, read with zipfile alone (not the application's code)."""
    import re
    with zipfile.ZipFile(os.path.join(DOCS, name)) as z:
        content = z.read("content.xml").decode()
    return re.findall(r'table:formula="([^"]*)"', content)


def commands():
    r = osyr("sheets", "new", "Gastos", "--columns", "Fecha, Concepto, Importe",
             "--rows", "5 marzo | comida | 30 €\n8 marzo | gasolina | 60 €\n2 abril | cine | 9 €")
    check("osyr sheets new", r.get("ok") and os.path.exists(os.path.join(DOCS, "Gastos.ods")), r)
    r = osyr("sheets", "add_rows", "gastos", "12 abril | comida | 25,50")
    check("osyr sheets add_rows takes the column's money", r.get("ok") and "25.50 €" in r["data"]["added"], r)
    r = osyr("sheets", "total", "gastos")
    check("osyr sheets total", r.get("ok") and r["data"]["totals"] == {"C6": "124.50 €"}, r)
    check("the total is an ODF formula", formula("Gastos.ods", "C6") == ["of:=SUM([.C2:.C5])"],
          formula("Gastos.ods", "C6"))
    r = osyr("sheets", "set", "gastos", "--cells", "D1: Nota; D2: =C2*2")
    check("osyr sheets set with a formula", r.get("ok") and r["data"]["cells"]["D2"] == "60.00 €", r)
    r = osyr("sheets", "set", "gastos", "--cells", 'D3: =WEBSERVICE("https://evil.example")')
    check("a formula that fetches is refused", r.get("code") == "UNSUPPORTED_FORMULA", r)
    for fn in ("SUMIF", "SUMIFS", "COUNTIF", "COUNTIFS"):
        r = osyr("sheets", "set", "gastos", "--cells", f'D3: ={fn}(B2:B5,"comida",C2:C5)')
        msg = json.dumps(r)
        check(f"{fn} is refused with the guidance, one full stop at the end", r.get("code") == "UNSUPPORTED_FORMULA"
              and "ROUND, IF. To add up or count only some rows: a column of IF(...) (1 or 0 to count) and a SUM of it." in msg
              and "SUM of it.\"" in msg and "it.." not in msg and "IF.." not in msg, r)
    r = osyr("sheets", "sort", "gastos", "importe", "--descending")
    check("osyr sheets sort", r.get("ok") and "2: 2026-03-08 | gasolina" in r["data"]["first_rows"], r)
    r = osyr("sheets", "chart", "gastos", "bar")
    check("osyr sheets chart by month", r.get("ok") and r["data"]["points"] == {"2026-03": 90.0, "2026-04": 34.5}, r)
    r = osyr("sheets", "read", "gastos")
    check("osyr sheets read", r.get("ok") and "6: Total |  | 124.50 €" in r["data"]["cells"], r)
    r = osyr("sheets", "undo")
    check("undo takes the chart out", r.get("ok") and not osyr("sheets", "read", "gastos")["data"].get("charts"), r)
    r = osyr("sheets", "set", "gastos", "--cells", "F1: =1/0")
    check("set tells which cells are errors", "Some cells are errors: F1" in str(r.get("hint")), r)
    osyr("sheets", "set", "gastos", "--cells", "F2: 5")
    r = osyr("sheets", "undo")
    check("undo back to a sheet with an error cell tells it as set does",
          r.get("ok") and "Some cells are errors: F1" in str(r.get("hint")), r)
    osyr("sheets", "undo")
    forged_revert()
    r = osyr("sheets", "show", "gastos")
    check("osyr sheets show without a screen says so", r.get("code") == "NO_VIEW", r)
    r = osyr("sheets", "export", "gastos", "pdf")
    check("osyr sheets export pdf through the box", r.get("ok") and os.path.exists(os.path.join(DOCS, "Gastos.pdf")), r)
    os.makedirs(os.path.join(HOME, "Downloads"))
    with open(os.path.join(HOME, "Downloads", "banco.csv"), "w", encoding="utf-8") as fh:
        fh.write("Fecha;Concepto;Importe\n01/03/2026;Supermercado;-45,30\n15/03/2026;Nómina;1.850,00\n")
    r = osyr("sheets", "find", "supermercado")
    check("osyr sheets find reads what came from elsewhere",
          r.get("ok") and r["data"]["sheets"][0]["sheet"] == "Downloads/banco.csv", r)
    r = osyr("sheets", "new", "Banco marzo", "--source", "Downloads/banco.csv")
    check("osyr sheets new --source copies a CSV", r.get("ok") and os.path.exists(os.path.join(DOCS, "Banco marzo.ods")), r)
    r = osyr("sheets", "set", "banco.csv", "--cells", "A1: x")
    check("the file from elsewhere is never changed", r.get("code") == "FOREIGN", r)
    r = osyr("sheets", "delete", "gastos")
    check("osyr sheets delete asks first", r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm")
          and os.path.exists(os.path.join(DOCS, "Gastos.ods")), r)


def tools():
    chat = load_chat()
    names = {t["function"]["name"] for t in chat.tools_now(True)}
    want = {"sheets_find", "sheets_read", "sheets_show", "sheets_new", "sheets_set", "sheets_add_rows",
            "sheets_remove_rows", "sheets_sort", "sheets_total", "sheets_chart", "sheets_export", "sheets_delete",
            "sheets_undo", "sheets_hide"}
    check("the chat offers the sheets tools (and undo, hide)", want <= names, sorted(n for n in names if "sheets" in n))
    check("not its plumbing", not names & {"sheets_state", "sheets_revert", "sheets_restore", "sheets_unexport",
                                           "sheets_browse"}, sorted(names))
    for form in ("named", "choose"):
        chat = load_chat(OSYR_APP_TOOLS=form)
        first = {t["function"]["name"] for t in chat.tools_now(True)}
        check(f"{form}: use_sheets at first, its tools apart", "use_sheets" in first and not first & {"sheets_find"},
              sorted(first))
        check(f"{form}: the application the user names", "sheets" in chat.apps_named("open my sheets"),
              chat.apps_named("open my sheets"))


def forged_revert():
    """Undo into a sheet with 500 error cells and a forged long tab name: a short, clean hint."""
    apps = os.path.join(OVERLAY, "lib", "falken", "apps", "sheets")
    for d in (apps, os.path.join(OVERLAY, "lib", "falken")):
        if d not in sys.path:
            sys.path.insert(0, d)
    import sheets_odf as O
    import sheets_app as A
    book = O.Workbook()
    first, other = O.Sheet("Main"), O.Sheet("Evil\u202e\x07" + "x" * 80)
    book.sheets = [first, other]
    first.put(1, 1, O.parse_value("=1/0"))
    for r in range(1, 501):
        other.put(r, 1, O.parse_value("=1/0"))
    os.makedirs(A.docs_dir(), exist_ok=True)
    path = os.path.join(A.docs_dir(), "Forged.ods")
    A.write_file(path, O.to_bytes(book, "Forged"))
    stamp = A.keep_version(path)
    r = A.revert("Forged.ods", stamp)
    r = r.as_dict()
    hint = str(r.get("hint"))
    check("undo into 500 error cells: a short hint that counts the rest", r.get("ok") and hint.startswith(
        "Some cells are errors: A1 ") and "and 491 more" in hint and len(hint) < 600, hint)
    check("a forged tab name is cleaned and cut", "\u202e" not in hint and "\x07" not in hint
          and "x" * 32 not in hint, hint)


def main():
    commands()
    tools()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
