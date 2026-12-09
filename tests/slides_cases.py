#!/usr/bin/env python3
"""OSYR — the Slides application in OSYR: its capabilities as osyr commands and as the chat's tools.

Usage: tests/slides_cases.py     prints the cases that fail; exit code 1 if any.
The Slides application itself (its ODF writer, the readers of .odp and .pptx from elsewhere, hostile files) is tested
in the Falken repository (tests/test_slides.py). Here the conversion through the box is a stand-in that writes a
small PDF, and no window opens.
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
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-slides-"))
for var in ("NOTES_DIR", "OSYR_SANDBOX", "OSYR_FALKEN_APPS", "OSYR_APP_TOOLS", "XDG_CONFIG_HOME", "XDG_STATE_HOME",
            "WAYLAND_DISPLAY", "FALKEN_CALLER", "DOCUMENTS_DIR", "DOWNLOADS_DIR", "FALKEN_CONVERT"):
    os.environ.pop(var, None)
CONVERT = os.path.join(HOME, "convert.py")
with open(CONVERT, "w") as fh:
    fh.write("import json, os, sys\n"
             "src, out = sys.argv[1], sys.argv[sys.argv.index('--out') + 1]\n"
             "dest = os.path.join(out, os.path.splitext(os.path.basename(src))[0] + '.pdf')\n"
             "open(dest, 'wb').write(b'%PDF-1.4\\n%%EOF\\n')\n"
             "print(json.dumps({'ok': True, 'data': {'output': dest}}))\n")
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_CACHE_HOME=os.path.join(HOME, "cache"), PHOTOS_DIR=os.path.join(HOME, "Pictures"),
                  FALKEN_CONVERT=json.dumps([sys.executable, CONVERT]),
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


def pages(name):
    """The slides of an .odp read with the standard library alone (as bench/verify.py does)."""
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(os.path.join(DOCS, name + ".odp")) as z:
        root = ET.fromstring(z.read("content.xml"))
    draw = "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}"
    return [" ".join("".join(p.itertext()) for p in page.iter() if p.tag.endswith("}p"))
            for page in root.iter(draw + "page")]


def commands():
    r = osyr("slides", "new", "The water cycle", "--text",
             "## Evaporation\n- The sun heats the sea\n## Condensation\n- \"Clouds\" form\n## Rain\n- It falls")
    check("osyr slides new: the slides in --text, quotes and line ends kept", r.get("ok") and r["data"]["slides"] == 4
          and os.path.exists(os.path.join(DOCS, "the-water-cycle.odp")), r)
    check("the file has the slides", len(pages("the-water-cycle")) == 4 and '"Clouds" form' in pages("the-water-cycle")[2],
          pages("the-water-cycle") if r.get("ok") else r)
    r = osyr("slides", "read", "water cycle")
    check("osyr slides read", r.get("ok") and r["data"]["total"] == 4 and "Evaporation" in r["data"]["slides"]["2"], r)
    r = osyr("slides", "change", "water", "3", "--title", "Clouds")
    check("osyr slides change", r.get("ok") and "Clouds" in pages("the-water-cycle")[2], r)
    r = osyr("slides", "move", "water", "4", "1")
    check("osyr slides move", r.get("ok") and pages("the-water-cycle")[0].startswith("Rain"), r)
    r = osyr("slides", "undo")
    check("undo puts the slide back", r.get("ok") and pages("the-water-cycle")[0].startswith("The water cycle"), r)
    r = osyr("slides", "export", "water")
    check("osyr slides export: a PDF drawn by Slides (no box)", r.get("ok") and r["data"].get("made_by") == "falken"
          and open(os.path.join(DOCS, "the-water-cycle.pdf"), "rb").read(8) == b"%PDF-1.7", r)
    r = osyr("slides", "show", "water")
    check("osyr slides show without a screen says so", r.get("code") == "NO_VIEW", r)
    r = osyr("slides", "delete", "water")
    check("osyr slides delete asks first", r.get("code") == "CONFIRM_REQUIRED"
          and os.path.exists(os.path.join(DOCS, "the-water-cycle.odp")), r)


def tools():
    chat = load_chat()
    names = {t["function"]["name"] for t in chat.tools_now(True)}
    want = {"slides_find", "slides_read", "slides_show", "slides_new", "slides_change", "slides_add", "slides_remove",
            "slides_move", "slides_export", "slides_delete", "slides_undo"}
    check("the chat offers the slides tools (and undo)", want <= names, sorted(names))
    check("not its plumbing", not names & {"slides_state", "slides_revert", "slides_discard", "slides_restore"},
          sorted(names))
    for form in ("named", "choose"):
        chat = load_chat(OSYR_APP_TOOLS=form)
        first = {t["function"]["name"] for t in chat.tools_now(True)}
        check(f"{form}: use_slides at first, its tools apart", "use_slides" in first and not first & {"slides_new"},
              sorted(first))
        check(f"{form}: the application the user names", chat.apps_named("make some slides") == {"slides"},
              chat.apps_named("make some slides"))


def main():
    commands()
    tools()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
