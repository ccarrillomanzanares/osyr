#!/usr/bin/env python3
"""OSYR — the Photos application in OSYR: its capabilities as osyr commands and as the chat's tools.

Usage: tests/photos_cases.py     prints the cases that fail; exit code 1 if any.
The Photos application itself (Exif, dates in words, the index, sixel) is tested in the Falken repository
(tests/test_photos.py). Here the photos are small JPEGs with their Exif date written by hand, and no window opens.
"""
import base64
import importlib.machinery
import importlib.util
import json
import os
import struct
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
LIB = os.path.join(OVERLAY, "lib", "osyr")
HOME = os.path.realpath(tempfile.mkdtemp(prefix="osyr-photos-"))
for var in ("NOTES_DIR", "OSYR_SANDBOX", "OSYR_FALKEN_APPS", "OSYR_APP_TOOLS", "XDG_CONFIG_HOME", "XDG_STATE_HOME",
            "WAYLAND_DISPLAY", "FALKEN_CALLER"):
    os.environ.pop(var, None)
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME, XDG_DATA_HOME=os.path.join(HOME, ".local", "share"),
                  XDG_CACHE_HOME=os.path.join(HOME, "cache"), PHOTOS_DIR=os.path.join(HOME, "Pictures"),
                  PHOTOS_TODAY="2026-12-06",
                  FALKEN_APPS=os.path.join(OVERLAY, "lib", "falken", "apps"),
                  FALKEN_AUDIT=os.path.join(HOME, "audit.jsonl"), FALKEN_STATE=os.path.join(HOME, "state"),
                  FALKEN_RUNTIME=os.path.join(HOME, "run"), FALKEN_VIEW_CMD="none")
sys.dont_write_bytecode = True
sys.path.insert(0, LIB)

FAILED = []
TOTAL = 0

# A real JPEG of 16x8 pixels (ffmpeg's test pattern), without any Exif block
BASE_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYwLjMxLjEwMgD/2wBDAAg+Pkk+SVVVVVVVVWRdZGhoaGRkZGRoaGhwcHCDg4Nw"
    "cHBoaHBwfHyDg4+Tj4eHg4eTk5ubm7q6srLZ2eD/////xABqAAEBAQAAAAAAAAAAAAAAAAAHAgYBAQEBAQAAAAAAAAAAAAAAAAUH"
    "AwYQAAEDBAMBAAAAAAAAAAAAAAIRAAEyMRMDUSFhQREAAQMCBgMBAQAAAAAAAAAAAQACERIDcVEzMSEEoWGB0RP/wAARCAAIABAD"
    "ARIAAhIAAxIA/9oADAMBAAIRAxEAPwDLxrLFHX3xpI0C1LN1jSQTzORywUgGokXuoaQ4xw2B7qJPiEF291GQY2xK2Vb8M/Ksn19u"
    "1caJIgYj9VnOmk7Qr/pHM00/N1r1Nl//2Q==")


def check(name, ok, detail=""):
    global TOTAL
    TOTAL += 1
    if not ok:
        FAILED.append(name)
        print(f"FAIL {name}: {detail}")


def jpeg(taken):
    """BASE_JPEG with an Exif block (DateTimeOriginal 'YYYY:MM:DD HH:MM:SS') written by hand, big-endian."""
    text = taken.encode() + b"\0"
    ifd0 = struct.pack(">H", 1) + struct.pack(">HHII", 0x8769, 4, 1, 26) + b"\0\0\0\0"          # at 8: points to 26
    exif = struct.pack(">H", 1) + struct.pack(">HHII", 0x9003, 2, len(text), 44) + b"\0\0\0\0"  # at 26: the text at 44
    app1 = b"Exif\0\0MM\0\x2a" + struct.pack(">I", 8) + ifd0 + exif + text
    return BASE_JPEG[:2] + b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + BASE_JPEG[2:]


def photo(rel, taken):
    p = os.path.join(os.environ["PHOTOS_DIR"], rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(jpeg(taken))


def load_chat(**env):
    env.setdefault("OSYR_APP_TOOLS", "each")  # the tool per capability, unless a test asks for another form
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


def album_file(name):
    return os.path.join(os.environ["PHOTOS_DIR"], "Albums", name + ".m3u8")


def commands():
    photo("Playa 2025/IMG_0001.jpg", "2025:08:12 18:03:00")
    photo("Playa 2025/IMG_0002.jpg", "2025:08:13 10:30:00")
    photo("Playa 2025/IMG_0003.jpg", "2025:08:14 20:15:00")
    photo("Navidad/cena.jpg", "2025:12:24 21:30:00")
    photo("Varias/pueblo.jpg", "2024:08:02 12:00:00")
    before = {os.path.join(d, f): open(os.path.join(d, f), "rb").read()
              for d, _, fs in os.walk(os.environ["PHOTOS_DIR"]) for f in fs}
    r = osyr("photos", "find", "playa")
    check("osyr photos find", r.get("ok") and r["data"]["total"] == 3, r)
    r = osyr("photos", "find", "--when", "august 2025")
    check("osyr photos find --when reads the Exif dates", r.get("ok") and r["data"]["total"] == 3, r)
    r = osyr("photos", "find", "--when", "august")
    check("a month alone is the newest one with photos", r.get("ok") and r["data"]["total"] == 3, r)
    r = osyr("photos", "find", "playa", "--when", "2024")
    check("nothing found is said, not an error", r.get("ok") and r["data"]["total"] == 0, r)
    r = osyr("photos", "show", "navidad")
    check("osyr photos show without a screen says so", r.get("code") == "NO_VIEW", r)
    r = osyr("photos", "find", "playa")
    r = osyr("photos", "album_add", "Verano")
    check("osyr photos album_add: these, the ones found last", r.get("ok") and os.path.exists(album_file("Verano")), r)
    r = osyr("photos", "albums")
    check("osyr photos albums", r.get("ok") and r["data"]["albums"] == [{"name": "Verano", "photos": 3}], r)
    r = osyr("photos", "album_remove", "Verano", "2")
    check("osyr photos album_remove", r.get("ok") and r["data"]["photos"] == 2, r)
    r = osyr("photos", "undo")
    check("undo puts the album back", r.get("ok") and osyr("photos", "albums")["data"]["albums"][0]["photos"] == 3, r)
    r = osyr("photos", "album_delete", "Verano")
    check("osyr photos album_delete asks first", r.get("code") == "CONFIRM_REQUIRED" and r.get("confirm")
          and os.path.exists(album_file("Verano")), r)
    after = {os.path.join(d, f): open(os.path.join(d, f), "rb").read()
             for d, _, fs in os.walk(os.environ["PHOTOS_DIR"]) for f in fs if "Albums" not in d}
    check("the photos are never touched", all(after.get(k) == v for k, v in before.items()), "changed")


def tools():
    chat = load_chat()
    names = {t["function"]["name"] for t in chat.tools_now(True)}
    want = {"photos_find", "photos_show", "photos_albums", "photos_album_add", "photos_album_remove",
            "photos_album_delete", "photos_edit", "photos_compare", "photos_undo"}
    check("the chat offers the eight photos tools (and undo)", want <= names, sorted(names))
    check("not its plumbing", not names & {"photos_state", "photos_revert", "photos_edited", "photos_edit_revert"},
          sorted(names))
    for form in ("named", "choose"):
        chat = load_chat(OSYR_APP_TOOLS=form)
        first = {t["function"]["name"] for t in chat.tools_now(True)}
        check(f"{form}: use_photos at first, its tools apart", "use_photos" in first and not first & {"photos_find"}, sorted(first))
        check(f"{form}: the application the user names", chat.apps_named("open my photos") == {"photos"},
              chat.apps_named("open my photos"))


def edits():
    """Editing as osyr commands (the copy, the photo untouched, undo) and what the problem report reads of it:
    apps/photo-edits.txt rebuilt from photos.log, never a name, a caption or a place."""
    try:
        from PIL import Image
    except ImportError:
        print("SKIP photo editing: Pillow (python3-pil) is not on this machine; the image has it")
        return
    folder = os.path.join(os.environ["PHOTOS_DIR"], "Faro 2025")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "IMG_0501.jpg")
    Image.new("RGB", (200, 100), (30, 60, 90)).save(path, "JPEG")
    mark = open(path, "rb").read()
    r = osyr("photos", "edit", "faro", "--crop", "la mitad izquierda", "--text", "Faro secreto")
    copy = os.path.join(folder, "IMG_0501-edited.jpg")
    check("osyr photos edit: a copy beside the photo", r.get("ok") and os.path.exists(copy)
          and Image.open(copy).size == (100, 100) and open(path, "rb").read() == mark, r)
    r = osyr("photos", "edit", "--size", "half", "--format", "webp")
    check("osyr photos edit: the photo being edited, smaller and webp", r.get("ok")
          and os.path.exists(os.path.join(folder, "IMG_0501-edited.webp")) and not os.path.exists(copy), r)
    r = osyr("photos", "compare")
    check("osyr photos compare without a screen says so", r.get("code") == "NO_VIEW", r)
    r = osyr("photos", "edit", "faro", "--crop", "alrededor de la cara")
    check("osyr photos edit: no face finder, said", r.get("code") == "NOT_POSSIBLE", r)
    osyr("photos", "undo")
    r = osyr("photos", "undo")
    check("undo, one edit at a time, to no copy", r.get("ok") and
          sorted(os.listdir(folder)) == ["IMG_0501.jpg"], (r, os.listdir(folder)))
    # The report's side
    from osyr import appsdiag
    log = os.path.join(appsdiag.falken_state(), "photos.log")
    raw = open(log).read()
    check("photos.log holds no name or caption", "IMG_0501" not in raw and "Faro" not in raw and "secreto" not in raw, raw)
    with open(log, "a") as f:  # a line someone else wrote, with a name in every field
        f.write(json.dumps({"t": "2026-12-08T10:00:00", "event": "edit", "code": "OK", "ops": "crop,IMG_9999.jpg",
                            "format": "/home/ana/x.jpg", "where": "/home/ana/Fotos/x.py:1", "w": "IMG_9999"}) + "\n")
        f.write(json.dumps({"event": "IMG_9999", "code": "OK"}) + "\n")
    lines = appsdiag.photo_edits()
    joined = "\n".join(lines)
    check("apps/photo-edits.txt: the edits, rebuilt", any(" edit OK ops=crop,text" in x for x in lines)
          and any(" revert OK" in x for x in lines) and any("compare NO_VIEW" in x or "compare OK" in x for x in lines), lines)
    check("apps/photo-edits.txt: nothing of the person's", "IMG_9999" not in joined and "ana" not in joined
          and "Faro" not in joined and "ops=crop,?" in joined, joined)
    found = appsdiag.checks("photos")
    check("the report counts the photos with edits and names the engine", found.get("photos_with_edits") == 1
          and str(found.get("editing_engine", "")).startswith("pillow"), found)


def main():
    commands()
    edits()
    tools()
    print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
