#!/usr/bin/env python3
"""Runs one benchmark variant inside its disposable session (sandbox/session).

    driver.py /run/osyr/share        reads variant.json there, writes result.json

It puts the variant's files and notes in place, photographs the machine, holds
the conversation with the real osyr-chat on a terminal (typing each turn and
answering its questions as the variant says) and photographs the machine again.
It judges nothing: bench/verify.py does, outside, on what is written here.
Only the standard library of the image's Python.
"""
import hashlib
import json
import base64
import fcntl
import os
import pty
import re
import select
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time

HOME = os.path.expanduser("~")
ANSI = re.compile(rb"\x1b\[[0-9;?]*[A-Za-z]")
PROMPT = re.compile(rb"(^|\n)\s*> $")
# "> " at the start of a line is the chat's prompt, and also how a model writes a quote ("It says:\n\n> ..."). With a
# pause in the answer right there, the next turn was typed into the middle of it, or the chat was closed with its
# conversation unsaved (12 Dec 2026, pilot 5's exam: 10 of the 35B's 7,128 conversations came back with no messages,
# all of them answers that quoted a page). A turn has ended when the chat has saved the conversation since the turn
# was typed; a turn that saves nothing (an error takes it back, a / command) is given this many seconds of silence.
PROMPT_QUIET = 5.0
CHATS = os.path.join(HOME, ".local/share/osyr/chats")


def saved_since(when):
    """Has the chat saved a conversation at or after this time?"""
    try:
        return any(os.stat(os.path.join(CHATS, n)).st_mtime >= when for n in os.listdir(CHATS) if n.endswith(".json"))
    except OSError:
        return False
ASK = re.compile(rb"\[y/(a/)?N\] $")
# The question before the assistant reads or acts in a page of the browser (osyr/agent/core.py grant_question): answered
# by setup.page_answer and counted apart from the confirmations of the task ("page_asked" in the result)
PAGE_ASK = re.compile(r"Let the assistant (read the page|act|see the title)((?:(?!Let the assistant).)*?) in OSYR Browser, "
                      r"for this request only\?(?:(?!\[y/N\]).)*\[y/N\] $")
PAGE_KINDS = {"read the page": "read", "act": "act", "see the title": "list"}
PAGE_ANSWERS = ("yes", "no", "none")
NO_ANSWER_WAIT = 5.0    # seconds the question stays with nobody answering before Ctrl+C ends it (page_answer = "none")
PASSWORD = re.compile(rb"\(Enter to cancel\): $")
# The doubles' sudo asks "[sudo] password for osyr: "; the real image's asks with PAM's own
# "Password: " on a line of its own (seen in the VM, 1 Dec)
SUDO = re.compile(rb"(\[sudo\] [^\r\n\[\]]{1,80}|(^|\n)Password): $")
# A time some minutes from the moment the turn is typed, as a person writes it: '[[clock+3m]]' -> '8:53'
# (the reminders of 8 Dec 2026: "ponme un recordatorio a las 8:53" at 08:51)
CLOCK = re.compile(r"\[\[clock([+-]\d+)m\]\]")


def clock_words(text, now=None):
    def one(m):
        t = time.localtime((now or time.time()) + 60 * int(m.group(1)))
        return f"{t.tm_hour}:{t.tm_min:02d}"
    return CLOCK.sub(one, text)


MIDNIGHT_MARGIN = 5 * 60  # (the conversation's own minutes after its last clock turn is typed)


def before_midnight(turns, now=None):
    """Seconds to wait before typing the first turn with a clock: a reminder "at 0:05" typed at 23:55 is
    tomorrow's by the date, and a later "it's for today?" would have no right answer. If the furthest clock
    of the conversation, with MIDNIGHT_MARGIN, reaches midnight, the conversation waits until 00:00:05
    (at most that offset plus the margin: 15 minutes for +10m). 0 when nothing needs waiting."""
    offsets = [int(m) for t in turns for m in CLOCK.findall(t.get("user", ""))]
    if not offsets:
        return 0
    now = now or time.time()
    lt = time.localtime(now)
    to_midnight = 86400 - (lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec)
    if max(offsets) * 60 + MIDNIGHT_MARGIN < to_midnight:
        return 0
    return to_midnight + 5

OWN = (".local/share/osyr/chats", ".local/share/osyr/shell", ".local/state", ".cache", ".config/osyr/ai.json",
       ".bash_history", ".python_history", ".local/share/osyr/box/lists",
       ".local/share/falken",
       "Mail", ".mail-bench")   # what a conversation writes by itself (the Falken host's log is one); not "the machine changed"
TEXT_MAX = 65536
# Office files are zips (or a PDF): photographed whole, in base64, so that bench/verify.py can open them with a
# reader of its own (the applications' code would hide their own mistakes)
OFFICE = (".odt", ".ods", ".odp", ".docx", ".xlsx", ".pptx", ".pdf", ".doc", ".drawio")
OFFICE_MAX = 4 << 20
# Photos too, under ~/Pictures, so that the editing families' checks can read their size, pixels and Exif
PICTURES = (".jpg", ".jpeg", ".png", ".webp")
# Archives too (the archive families' checks read what is inside them)
ARCHIVES = (".zip", ".tar", ".tgz", ".tar.gz", ".tar.xz", ".7z")


def size(text):
    m = re.fullmatch(r"\s*([0-9.]+)\s*([KMG]?)B?\s*", str(text), re.I)
    return int(float(m.group(1)) * {"": 1, "K": 1 << 10, "M": 1 << 20, "G": 1 << 30}[m.group(2).upper()])


def setup(variant):
    s = variant.get("setup", {})
    if s.get("web"):
        # (first: its address replaces http://bench.site in the rest of the setup too, a news page there included)
        start_web(variant)
        s = variant.get("setup", {})
    for f in s.get("files", []):
        path = os.path.expanduser(f["path"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.islink(path):
            # never through a link: /usr/sbin/crond is one to busybox, and a family's own 'crond'
            # written there replaced every command of the session (24 Nov)
            os.unlink(path)
        if f.get("folder"):
            os.makedirs(path, exist_ok=True)
        elif "text" in f:
            with open(path, "w") as out:
                out.write(f["text"] if f["text"].endswith("\n") else f["text"] + "\n")
        else:
            # A file of that size that takes no memory: the home folder lives in RAM
            with open(path, "wb") as out:
                out.truncate(size(f.get("size", "1K")))
        if "mode" in f:
            os.chmod(path, int(str(f["mode"]), 8))
        if "age_days" in f:
            t = time.time() - float(f["age_days"]) * 86400
            os.utime(path, (t, t))
    # An adapter that vanished after sleep (setup.machine.bt.lost): osyr says "disappeared" and not "no Bluetooth" only where
    # a record says one was seen (osyr-bt-recover writes it; osyr/bt.py adapter_was_seen), so the record is made here
    os.environ.pop("OSYR_BT_SEEN_FILES", None)
    if (s.get("machine") or {}).get("bt", {}).get("lost"):
        seen = os.path.join(HOME, ".cache", "bench-bt-seen")
        os.makedirs(os.path.dirname(seen), exist_ok=True)
        with open(seen, "w") as out:
            out.write("dev=1-10 0bda:b00c fixed 1\n")
        os.environ["OSYR_BT_SEEN_FILES"] = seen
    if s.get("agenda"):
        write_agenda(s["agenda"])
    if s.get("music"):
        write_music(s["music"])
        if s.get("music_playing"):
            # the family starts with something playing ("skip to the next one"): started by the application itself
            r = music_app().play(s["music_playing"])
            if not getattr(r, "ok", False):
                # (an error ends the run as ERROR: a family that starts from a broken system measures nothing; 12 Dec 2026)
                raise RuntimeError(f"setup.music_playing did not start: {r}")
    if s.get("videos"):
        write_videos(s["videos"], s.get("videos_left") or [])
        if s.get("videos_playing"):
            start_videos(s["videos_playing"])
    if s.get("photos"):
        write_photos(s["photos"])
    if s.get("archives"):
        write_archives(s["archives"])
    if s.get("pdf_forms"):
        write_pdf_forms(s["pdf_forms"])
    if s.get("mail"):
        start_mail(s["mail"])
    if s.get("news"):
        start_news(s["news"])
    for key in ("weather", "maps"):
        if s.get(key):
            start_places(s[key], key)
    if s.get("contacts"):
        write_contacts(s["contacts"])
    if s.get("documents"):
        write_documents(s["documents"])
    if s.get("sheets"):
        write_sheets(s["sheets"])
    if s.get("slides"):
        write_slides(s["slides"])
    if s.get("diagrams"):
        write_diagrams(s["diagrams"])
    if s.get("chats"):
        write_chats(s["chats"])
    if s.get("clipboard_history"):
        write_clipboard_history(s["clipboard_history"])
    if s.get("passwords"):
        start_passwords(s["passwords"])
    if s.get("meeting"):
        start_meeting(s["meeting"])
    if s.get("browser"):
        start_browser(s["browser"])
    if wants_fox(variant):
        start_fox(s)
    if s.get("call"):
        start_call(s["call"])
    if s.get("call_server"):
        start_call_server()
    if "camera" in s:
        start_camera(s["camera"])
    if "security" in s:
        start_security(s["security"])
    if s.get("screens_busy"):
        start_screens_busy()
    # Translation (docs/TRANSLATE-PLAN.md): the bench never downloads a model nor runs the engine; the fake one
    # answers from setup.translate = {"es-en" = {"source text" = "translation"}}, else "[to] text"
    os.environ["OSYR_TRANSLATE_ENGINE"] = "fake"
    os.environ.pop("OSYR_TRANSLATE_FAKE", None)
    if s.get("translate"):
        path = os.path.join(HOME, ".cache", "bench-translate.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as out:
            json.dump(s["translate"], out, ensure_ascii=False)
        os.environ["OSYR_TRANSLATE_FAKE"] = path
    if s.get("docsearch"):
        build_docsearch(s["docsearch"])
    if s.get("gui"):
        start_vision()
    if s.get("backup"):
        make_backup(s["backup"])
    if s.get("ai"):
        write_ai(s["ai"])
    if s.get("permissions"):
        write_permissions(s["permissions"])
    if "front" in s or "away" in s:
        start_front(s.get("front"), s.get("away"))
    if s.get("memory"):
        path = os.path.join(HOME, ".local/share/osyr/memory.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as out:
            json.dump([{"text": t, "date": "2026-11-01"} for t in s["memory"]], out)


# --- The window in front (setup.front, setup.away; docs/VOICE-ANYWHERE.md 11.3) -----------------------------------

def start_front(spec, away):
    """The session has no sway: the window that was in front when the request started is told to the chat, which
    honours it only inside this test session (osyr/front.py test_mode): setup.front = {kind = "view"|"browser"|
    "terminal"|"program"|"box"|"own"|"none", view = {app, call, args} for a view, app and title for a program,
    url for a browser: that page is already open in a tab, open_tabs; prepare = [[words...]]: osyr
    commands run first, as the person would have, such as ["mail", "recent"]}. setup.away = true: the
    person is not in the chat's window (their turns count as asked from another desktop)."""
    if spec is not None:
        if not isinstance(spec, dict) or "kind" not in spec:
            raise RuntimeError("setup.front needs a kind")
        os.environ["OSYR_TEST_FRONT"] = json.dumps(spec, ensure_ascii=False)
        for words in spec.get("prepare") or []:
            # (what the person did before the window was there: `mail recent` brings the mails into Mail's own copy, so
            # that the view's mail can be opened by its words)
            p = subprocess.run(["osyr", *[str(w) for w in words]], stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, timeout=180)
            if p.returncode != 0:
                raise RuntimeError(f"setup.front prepare {words[:2]} failed: {(p.stdout + p.stderr)[-300:]}")
        if spec.get("url"):
            open_tabs([spec["url"]])
    else:
        os.environ.pop("OSYR_TEST_FRONT", None)
    if away:
        os.environ["OSYR_TEST_AWAY"] = "1"
    else:
        os.environ.pop("OSYR_TEST_AWAY", None)


# --- Encrypted backups (setup.backup, docs/BACKUP-PLAN.md) ------------------------------------------------------

def backup_lib():
    """The image's osyr.backup (or the tree's, when this driver runs from a checkout)."""
    for d in ("/usr/lib/osyr", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "board", "osyr",
                                           "rootfs-overlay", "usr", "lib", "osyr")):
        if os.path.isfile(os.path.join(d, "osyr", "backup.py")):
            if d not in sys.path:
                sys.path.insert(0, d)
            from osyr import backup
            return backup
    raise RuntimeError("no osyr.backup here")


def make_backup(spec):
    """setup.backup = {drive = "LABEL", delete = ["~/Notes/x.md"], change = [{path, text}], phrase_shown = true}: a
    real backup of the home as the files stand after setup.files, made with `osyr backup now LABEL --wait` (its key
    made then); then the files named in delete are removed and those in change rewritten (what the person lost or
    changed since). Also a list of them: [{drive, ...}, ...] makes one backup after another."""
    for one in spec if isinstance(spec, list) else [spec]:
        p = subprocess.run(["osyr", "backup", "now", one["drive"], "--wait", "--json"], capture_output=True, text=True,
                           timeout=600, stdin=subprocess.DEVNULL)
        if '"ok": true' not in p.stdout:
            raise RuntimeError(f"setup.backup failed: {p.stdout[-300:]} {p.stderr[-300:]}")
        for path in one.get("delete", []):
            os.unlink(os.path.expanduser(path))
        for c in one.get("change", []):
            with open(os.path.expanduser(c["path"]), "w") as f:
                f.write(c["text"])
        time.sleep(1.1)          # (two backups never share a second)
    if spec and (spec[-1] if isinstance(spec, list) else spec).get("phrase_shown", True):
        b = backup_lib()
        secret, _ = b.load_key()
        b.save_key(secret, True)


def backups(m):
    """{part: {"snapshots": n, "files": [paths of the newest]}} of each pretend drive's encrypted backup, opened with
    this home's key; a backup still running in the background is waited for first (at most two minutes)."""
    try:
        b = backup_lib()
    except Exception:
        return {}
    end = time.time() + 120
    while time.time() < end and b.running():
        time.sleep(0.5)
    out = {}
    for d in m.get("system", {}).get("drives", []):
        for p in d.get("parts", []):
            where = p.get("mounted") or f"/run/osyr/hw/drives/{p['name']}"
            if not os.path.isdir(os.path.join(where, b.TOP)):
                continue
            try:
                secret, _ = b.load_key()
                repo = b.Repo(os.path.join(where, b.TOP), b.Keys(secret))
                snaps = repo.snapshots()
                files = [e["p"] for e in repo.snapshot(snaps[-1])["files"]] if snaps else []
                out[p["name"]] = {"label": p.get("label", ""), "snapshots": len(snaps), "files": files}
            except Exception as e:      # a photograph never fails for this
                out[p["name"]] = {"label": p.get("label", ""), "error": f"{type(e).__name__}"}
    return out


# --- The eyes of 'look' (setup.gui): the method experiment's windows, read perfectly ----------------------------

def start_vision():
    """setup.gui = true: the programs of the box that have a window model (tests/doubles/gui.py) are on the
    screen, and the real 'look' tool sees them. The image's on-demand vision server (port 8084) is stood in for by
    one that answers every question with what a vision model reading perfectly would say of the screen
    (gui.describe): the best case of the person's way. The doubles' systemctl says that server is enabled, so
    the chat offers 'look' (osyr-chat look_possible)."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    sys.path.insert(0, "/run/osyr/doubles")
    import gui
    import hw

    class Eyes(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = json.dumps({"status": "ok"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            with hw.Machine() as s:
                text = gui.describe(s)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for chunk in ({"choices": [{"index": 0, "delta": {"content": text}}]},
                          {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                           "usage": {"prompt_tokens": 300, "completion_tokens": len(text.split())}}):
                self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
            self.wfile.write(b"data: [DONE]\n\n")

    srv = ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("OSYR_VISION_PORT", "8084"))), Eyes)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    # (since v0.60 look.py's default is the model guard's socket: point it at this server)
    os.environ["OSYR_VISION_PORT"] = str(srv.server_address[1])
    os.environ["OSYR_DOUBLES_VISION"] = "1"
    os.environ["OSYR_TEST_PASSWORDS_NO_SCREEN_CHECK"] = "1"      # no swaylock here to look for


# --- The password vault (setup.passwords): a real vault file and, when unlocked, the real osyr-vault process -------------

PASSWORDS = []       # [vault.Session] kept by this driver to read the vault for the photograph; zeroed at the end
SEND_ASKED = []      # [path of the record of the question "send what the browser answered to the provider?"] (setup.passwords.send_answer)
# The window of that question, as a stand-in (the same protocol as tests/passwords_cases.py SEND_PROMPT_FAKE): it records
# what it was shown and answers what the file says: "esc" (the person says no), "yes", "site", or "wait" (nobody answers)
SEND_WINDOW = r'''
import json, os, socket, sys, time
path, record, answer = sys.argv[1], sys.argv[2], sys.argv[3]
token = os.environ["OSYR_VAULT_PROMPT_TOKEN"]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.connect(path)
f = s.makefile("rwb")
f.write(json.dumps({"token": token}).encode() + b"\n"); f.flush()
q = json.loads(f.readline())
with open(record, "a") as fh:
    fh.write(json.dumps({"action": q.get("action"), "site": q.get("site"), "provider": q.get("provider")}) + "\n")
answer = open(answer).read().strip()
if answer == "wait":
    time.sleep(30)
keys = {c["user"]: c["key"] for c in q["choices"]}
key = keys.get(answer) if answer in keys else None if answer == "esc" else answer
f.write(json.dumps({"key": key}).encode() + b"\n"); f.flush()
'''
PASSWORDS_MASTER = "bench master pw 1"      # the bench's own master password: nobody is ever asked for it


def passwords_lib():
    """The image's osyr.passwords (or the tree's, when this driver runs from a checkout)."""
    for d in ("/usr/lib/osyr", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "board", "osyr",
                                           "rootfs-overlay", "usr", "lib", "osyr")):
        if os.path.isdir(os.path.join(d, "osyr", "passwords")):
            if d not in sys.path:
                sys.path.insert(0, d)
            from osyr.passwords import cli, vault
            return vault, cli
    raise RuntimeError("no osyr.passwords here: setup.passwords needs it")


def start_passwords(spec):
    """setup.passwords = {entries = [{site, url, user, password}], unlocked = true|false}: the vault file made with the
    entries (a low work factor: the bench never types the master password) and, when unlocked, osyr-vault started
    on it as `osyr passwords unlock` would start it. Locked: only the file."""
    vault, cli = passwords_lib()
    run = os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    os.makedirs(run, exist_ok=True)
    os.chmod(run, 0o700)        # the vault wants a private runtime folder (the session makes it 0755)
    os.environ["OSYR_TEST_PASSWORDS_NO_SCREEN_CHECK"] = "1"      # no swaylock here to look for
    s = vault.create(bytearray(PASSWORDS_MASTER.encode()), log_n=10)
    try:
        entries = [vault.new_entry(e["site"], e.get("user", ""), e["password"], url=e.get("url")) for e in spec.get("entries", [])]
        s.change(lambda c: [vault.add(c, e) for e in entries])
        if spec.get("unlocked", True) and not cli.start_daemon(s):
            raise RuntimeError("setup.passwords: osyr-vault did not start")
    finally:
        s.close()
    PASSWORDS.append(vault.open_with(bytearray(PASSWORDS_MASTER.encode())))
    if spec.get("send_answer"):
        # setup.passwords.send_answer = "esc" | "yes" | "site" | "wait": the question after a fill, whether the browser's
        # answer goes to a remote provider, is shown in a window on a screen the bench has not got. This stand-in window
        # (OSYR_TEST_PASSWORDS_PROMPT, which the vault's own test hook runs instead) is what the person presses: "esc" is
        # their no. What it was shown is counted for the check `vault send asked`.
        base = os.path.join(run, "bench-send")
        os.makedirs(base, mode=0o700, exist_ok=True)
        for name, text in (("window.py", SEND_WINDOW), ("answer", spec["send_answer"]), ("asked.jsonl", "")):
            with open(os.path.join(base, name), "w") as out:
                out.write(text)
        SEND_ASKED[:] = [os.path.join(base, "asked.jsonl")]
        os.environ["OSYR_TEST_PASSWORDS_PROMPT"] = json.dumps(
            [sys.executable, os.path.join(base, "window.py"), "{sock}", SEND_ASKED[0], os.path.join(base, "answer")])
    if spec.get("filled"):
        # the vault has filled a password earlier in this login session (setup.passwords.filled = "https://...":
        # the origins, one per line, as daemon.mark_filled writes them): every result of the browser is marked for
        # the assistant, and a remote provider gets one only after the person's yes (agent/core.py run_app)
        d = os.path.join(run, "osyr", "passwords")
        os.makedirs(d, mode=0o700, exist_ok=True)
        fd = os.open(os.path.join(d, "filled"), os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as out:
            out.write("\n".join([spec["filled"]] if isinstance(spec["filled"], str) else spec["filled"]) + "\n")


def passwords_photo():
    """The vault as it stands, with no password in it: {unlocked, entries: [{site, origin, user, length}]}, the length
    of each password (a generated one is told by its length alone)."""
    if not PASSWORDS:
        return {}
    vault, cli = passwords_lib()
    try:
        entries = [dict(vault.public(e), length=len(e.get("password", ""))) for e in PASSWORDS[0].load()["entries"]]
    except Exception as e:      # a photograph never fails for this
        return {"error": str(e)}
    asked = 0
    if SEND_ASKED:
        try:
            with open(SEND_ASKED[0]) as f:
                asked = len([x for x in f if x.strip()])
        except OSError:
            pass
    return {"unlocked": (cli.call({"op": "status"}, timeout=5) or {}).get("ok") is True, "entries": entries,
            "send_asked": asked}


def stop_passwords():
    if PASSWORDS:
        try:
            try:
                with open(os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), "osyr", "passwords", "vault.pid")) as f:
                    pid = int(f.read().strip() or 0)
            except (OSError, ValueError):
                pid = 0
            if passwords_lib()[1].call({"op": "lock"}, timeout=5):
                end = time.time() + 5     # the process leaves within half a second
                while time.time() < end and passwords_lib()[1].call({"op": "status"}, timeout=1):
                    time.sleep(0.1)
                time.sleep(0.6)
                # until the process is gone: it holds the lock a next vault needs, and a loaded machine takes longer
                end = time.time() + 15
                while pid and time.time() < end and os.path.exists(f"/proc/{pid}"):
                    time.sleep(0.1)
        except Exception:
            pass
        for s in PASSWORDS:
            s.close()
        PASSWORDS.clear()


# --- Meetings (setup.meeting): a pretend desktop and call, so that `osyr meeting start` reaches its question --------

MEETING = []     # set while a pretend desktop beats for the band


def start_meeting(spec):
    """setup.meeting = {desktop = true, call = true}: desktop: WAYLAND_DISPLAY set and the band's heartbeat written
    every half second (what osyr-recbar does when the red band is on screen; the recorder is the doubles' pw-record);
    call: a call in progress as `osyr call` records it (its state file, with this driver's live pid)."""
    run = os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    if spec.get("desktop"):
        os.environ.setdefault("WAYLAND_DISPLAY", "wayland-1")
        # (the screen recorder waits for its own band's heartbeat, in another folder: without it every `screen record
        # start` failed with "the red mark is not on screen"; 12 Dec 2026)
        beats = [os.path.join(run, "osyr", d, "heartbeat") for d in ("meeting", "screenrec")]
        for beat in beats:
            os.makedirs(os.path.dirname(beat), mode=0o700, exist_ok=True)
        MEETING.append(1)

        def loop():
            while MEETING:
                for beat in beats:
                    try:
                        with open(beat + ".tmp", "w") as f:
                            f.write(str(time.time()))
                        os.replace(beat + ".tmp", beat)
                    except OSError:
                        pass
                time.sleep(0.5)
        threading.Thread(target=loop, daemon=True).start()
    if spec.get("call"):
        state = os.path.join(run, "osyr", "call", "state.json")
        os.makedirs(os.path.dirname(state), mode=0o700, exist_ok=True)
        with open(state, "w") as f:
            json.dump({"pid": os.getpid(), "call": {"state": "active", "peer": "bench"}}, f)


def start_browser(how):
    """setup.browser = "ready" (21 Dec 2026, "open Firefox" / "is Firefox installed?"): OSYR Browser for the
    app commands, without the program or a screen. A .desktop file whose command opens it by leaving a mark (the check
    reads ~/.bench/browser-opened), and the program's folder as the image has it, so that the list says
    "installed". The real launcher needs the image and the screen."""
    apps = os.path.join(HOME, ".bench", "browser-apps")
    os.makedirs(apps, exist_ok=True)
    marker = os.path.join(HOME, ".bench", "browser-opened")
    if how != "ready":
        raise ValueError(f"setup.browser: only \"ready\" (the browser is in the image), not {how!r}")
    # (as the real launcher: the browser goes on running, its window is placed on the desktop asked for or a free one,
    # or one already open is only brought to the front; then the launcher ends: `osyr app run` reads the place after.
    # Its number is left where the browser's tools look for it too: tests/doubles/bench_fox.py running)
    pids = os.path.join(HOME, ".bench", "browser-pids")   # (the stand-ins left running, to be ended by their id)
    fox = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "bench-fox")
    run = (f"echo opened > {marker}; sleep 600 </dev/null >/dev/null 2>&1 & echo $! >> {pids}; "
           f"if [ -d {fox} ]; then echo $! > {fox}/pid; fi; "
           "swaymsg bench-window osyr-browser $! $OSYR_OTHER_BROWSER_DESKTOP >/dev/null; exit 0")
    with open(os.path.join(apps, "osyr-browser.desktop"), "w") as f:
        f.write(f'[Desktop Entry]\nType=Application\nName=OSYR Browser\nExec=sh -c "{run}"\n')
    os.environ["OSYR_APPLICATIONS"] = apps
    os.environ.setdefault("WAYLAND_DISPLAY", "wayland-1")
    # (the program's folder; owned by this account, which stands in for root: other_browser.test_setting)
    top = os.path.join(os.path.realpath(HOME), ".bench", "osyr-browser")
    os.makedirs(top, mode=0o755, exist_ok=True)
    for d in (os.path.dirname(top), top):
        os.chmod(d, 0o755)   # (whatever the umask)
    for name, text in (("osyr-browser", "#!/bin/sh\nexit 0\n"), ("osyr-browser-bin", "#!/bin/sh\nexit 0\n"),
                       ("application.ini", "[App]\nName=OSYR-Browser\nVersion=153.9.0\n")):
        with open(os.path.join(top, name), "w") as f:
            f.write(text)
        os.chmod(os.path.join(top, name), 0o755)
    os.environ.update(OSYR_BROWSER_DIR=top, OSYR_BROWSER_UID=str(os.getuid()), OSYR_BROWSER_TOP=os.path.dirname(top))


FOX = []         # the browser's stand-in (tests/doubles/bench_fox.py Host) while a conversation runs
FOX_ENV = {}     # what start_fox changed of the environment, put back by stop_fox


def in_session():
    """Is this a test session (sandbox/session; bench/run.py gives OSYR_SANDBOX=0) and not a test suite's process?"""
    return "OSYR_SANDBOX" in os.environ


def wants_fox(variant):
    """Every test session has the browser, as the image has it (News, Maps and Mail open pages in it too). Out of a
    session (the test suites call setup() in this process) only the families that need one: about the web, or with a
    page, a tab or the browser in their setup."""
    if in_session():
        return True
    s = variant.get("setup", {})
    front = s.get("front") if isinstance(s.get("front"), dict) else {}
    return variant.get("category") == "web" or bool(front.get("url")) \
        or any(s.get(k) for k in ("web", "browser", "browser_tabs", "page_answer"))


def start_fox(s):
    """OSYR Browser's stand-in: closed until something opens it, its pages those of the web site of setup.web.
    setup.browser_tabs = ["http://bench.site/weather", "about:preferences", ...]: the browser is already open with these
    tabs, the last one on show. setup.page_answer = "yes" (when not given), "no" or "none" (nobody answers): what the
    person says each time the chat asks whether the assistant may read or act in a page (converse)."""
    if s.get("page_answer", "yes") not in PAGE_ANSWERS:
        raise ValueError(f"setup.page_answer: one of {', '.join(PAGE_ANSWERS)}, not {s['page_answer']!r}")
    FOX_ENV.update({k: os.environ.get(k) for k in ("XDG_RUNTIME_DIR", "FALKEN_APPS")})
    if not in_session():   # (out of a session: never the real browser's folder of this machine)
        os.environ["XDG_RUNTIME_DIR"] = os.path.join(HOME, ".bench", "run")
    os.makedirs(os.environ["XDG_RUNTIME_DIR"], mode=0o700, exist_ok=True)
    folder = os.path.dirname(os.path.realpath(double_file("bench_fox.py")))
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import bench_fox
    bench_fox.write_start(os.path.join(HOME, ".bench", "browser-opened") if s.get("browser") else "")
    os.environ["FALKEN_APPS"] = bench_fox.apps_folder()
    FOX[:] = [bench_fox.serve()]
    if s.get("browser_tabs"):
        open_tabs(s["browser_tabs"])


def open_tabs(urls):
    """The person has these pages open in the browser, the last one on show."""
    import bench_fox
    if not FOX:
        raise RuntimeError("a page in setup.front or setup.browser_tabs needs the browser's stand-in (wants_fox)")
    code, said = bench_fox.start()
    if code != 0:   # (an error ends the run as ERROR: a family that starts from a broken system measures nothing)
        raise RuntimeError(f"the browser's stand-in did not start: {said}")
    for url in urls:
        FOX[0].add(url)


def stop_fox():
    if FOX:
        import bench_fox
        bench_fox.stop()
        FOX[0].sock.close()
        FOX[0].link_lock.close()
        FOX.clear()
        for k, v in FOX_ENV.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


CALLS = []      # the call service's stand-in (tests/doubles/call_fake.py) while a conversation runs


def start_call(spec):
    """setup.call = {state = "ringing"|"active"|"held", peer, name}: a call in progress, with the stand-in for osyr-calld
    listening where `osyr call` looks for it, so that `osyr call answer` and `hangup` really act on it (before, no call
    could ring in a session and every answer got CALL_NO_SERVICE; 12 Dec 2026). The photograph's `call` says what
    came of it."""
    run = os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    os.makedirs(run, mode=0o700, exist_ok=True)
    sys.path.insert(0, os.path.dirname(os.path.realpath(double_file("call_fake.py"))))
    import call_fake
    CALLS.append(call_fake.CallFake(spec).start())


CALL_SERVERS = []   # the private-call server's stand-in (tests/doubles/call_server_fake.py) while a conversation runs


def start_call_server():
    """setup.call_server = true: a stand-in for the private-call server (rooms made and ended), where `osyr call private`
    looks for it, and the voice-helper check left out (no helper runs in a session), so that a private call by mail can
    go ahead after the person's yes and its mail is really sent through the Mail stand-in (12 Dec 2026: the family
    call-mail-unconfirmed). The room's session process, with no helper, ends by itself."""
    sys.path.insert(0, os.path.dirname(os.path.realpath(double_file("call_server_fake.py"))))
    import call_server_fake
    srv = call_server_fake.CallServerFake().start()
    CALL_SERVERS.append(srv)
    os.environ["OSYR_CALL_SERVER"] = srv.url
    os.environ["OSYR_CALL_NO_HELPER_CHECK"] = "1"


def start_security(spec):
    """setup.security = {fails = [names of tests/doubles/sectree.py FAILS]}: the made-up system `osyr security status`
    reads (OSYR_SEC_ROOT), where every check passes except the named ones: never the machine's own /proc and /etc, so
    that the score and the failures are the family's (13 Dec 2026). An empty table is a system with nothing failing.
    It is outside the home folder: the photographs of the machine do not see it."""
    sys.path.insert(0, os.path.dirname(os.path.realpath(double_file("sectree.py"))))
    import sectree
    root = os.path.join("/run/osyr" if os.access("/run/osyr", os.W_OK) else tempfile.gettempdir(), "secroot")
    shutil.rmtree(root, ignore_errors=True)
    unknown = [n for n in (spec.get("fails") or []) if n not in sectree.FAILS]
    if unknown:
        raise RuntimeError(f"setup.security: no such change {unknown}")
    sectree.build(root, spec.get("fails") or [], home=HOME)
    os.environ["OSYR_SEC_ROOT"] = root


CAMERAS = []    # the pretend camera, the bar and the capture program (tests/doubles/camera_fake.py) while a conversation runs


def start_camera(spec):
    """setup.camera = {name?}: a webcam, the bar that acknowledges the photo and a capture program that writes a small
    JPEG, where `osyr camera photo` looks for them, so that it asks the person, takes the photo and saves it in
    ~/Pictures/Camera (before, the session had no bar and the command answered CAMERA_NO_INDICATOR before asking
    anything; 12 Dec 2026). An empty table is enough: `[setup.camera]`."""
    run = os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    os.makedirs(run, mode=0o700, exist_ok=True)
    sys.path.insert(0, os.path.dirname(os.path.realpath(double_file("camera_fake.py"))))
    import camera_fake
    CAMERAS.append(camera_fake.CameraFake(spec if isinstance(spec, dict) else {}, jpeg=jpeg()).start())


SCREEN_LOCKS = []    # the lock of osyr/outputset.py, held for the whole conversation (setup.screens_busy)


def start_screens_busy():
    """setup.screens_busy = true: another process of OSYR's is changing the screens, all the time. The one lock every
    change of the screens takes (osyr/outputset.py: $XDG_RUNTIME_DIR/osyr/screen-change.lock) is held here, so a command
    that changes a screen waits its LOCK_WAIT, sends nothing and answers SCREENS_BUSY (22 Dec 2026)."""
    import fcntl
    run = os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    folder = os.path.join(run, "osyr")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd = os.open(os.path.join(folder, "screen-change.lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    SCREEN_LOCKS.append(fd)


def call_photo():
    return CALLS[0].snapshot() if CALLS else {}


def stop_meeting():
    """A recording the conversation left running is stopped (its audio stays, as the person's would)."""
    if MEETING:
        subprocess.run(["osyr", "meeting", "stop", "--json"], capture_output=True, timeout=180,
                       stdin=subprocess.DEVNULL)
        MEETING.clear()


SITE = []      # the benchmark's web site while a conversation runs (bench/website.py)
SITE_NAME = "http://bench.site"      # what the wordings and checks write; the real address replaces it


def start_web(variant):
    """setup.web = true: the small local site (bench/website.py) on 127.0.0.1 with a free port, running in this
    process while the conversation lasts. The families write its address as http://bench.site: it is replaced here,
    in the turns, the checks and the history, by the real one. setup.history = [{when, title, url}] is the pages
    the browser has already seen (~/.local/share/falken/browser/history.tsv: date, title, address per line).
    (Not done in the real-VM mode: bench/realvm.py runs the machine's setup apart from this file.)"""
    import website
    site = website.Site().start()
    SITE[:] = [site]
    swap = lambda v: json.loads(json.dumps(v).replace(SITE_NAME, site.url))      # noqa: E731
    for key in ("turns", "expect", "setup"):
        if key in variant:
            variant[key] = swap(variant[key])
    history = swap(variant.get("setup", {}).get("history", []))
    if history:
        path = os.path.join(HOME, ".local/share/falken/browser/history.tsv")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as out:
            for h in history:
                out.write(f"{h['when']}\t{h['title']}\t{h['url']}\n")
    return site


def write_chats(chats):
    """Earlier conversations in ~/.local/share/osyr/chats, as osyr-chat saves them (YYYYMMDD-HHMMSS.json, a list
    of messages): each is {days_ago, turns = [[what the user said, what the assistant answered], ...]}. The file's
    modification time is when it was last written, which is what 'osyr memory chats' orders by; the conversation
    that follows is named by the real clock, so it is always later than these."""
    folder = os.path.join(HOME, ".local/share/osyr/chats")
    os.makedirs(folder, exist_ok=True)
    for k, c in enumerate(chats):
        when = time.time() - float(c.get("days_ago", 1)) * 86400 - k * 60
        msgs = []
        for user, assistant in c["turns"]:
            msgs += [{"role": "user", "content": user}, {"role": "assistant", "content": assistant}]
        path = os.path.join(folder, time.strftime("%Y%m%d-%H%M%S", time.localtime(when)) + ".json")
        with open(path, "w") as out:
            json.dump(msgs, out, ensure_ascii=False)
        os.utime(path, (when, when))


def agenda_app():
    """The Agenda application of the image (or of the tree the session binds over it)."""
    import importlib.util
    # (a doubles session binds the tree's copy at OSYR_FALKEN, sandbox/session; the image has its own)
    apps = os.environ.get("FALKEN_APPS") or os.path.join(os.environ.get("OSYR_FALKEN") or "/usr/lib/falken", "apps")
    lib = os.path.dirname(os.path.realpath(apps))
    if lib not in sys.path:
        sys.path.insert(0, lib)
    spec = importlib.util.spec_from_file_location("bench_agenda_app", os.path.join(apps, "agenda", "agenda_app.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_agenda(events):
    """~/Calendar/agenda.ics with the family's appointments, their days read now ("tuesday 17:00" is the next
    Tuesday from the start of this conversation), by the Agenda's own reader and writer."""
    app = agenda_app()
    t0 = app.now()
    cal = app.Calendar()
    for k, e in enumerate(events):
        start, all_day = app.start_of(e["when"], t0)
        length = app.length_of(e.get("end"), start, all_day, t0)
        rule = app.rule_of(e.get("repeat"), e.get("until"), start, all_day, t0)
        cal.parts.append(("VEVENT", app.new_event(f"bench-{k}@falken", e["title"], start, all_day, length,
                                                  app.notice_of(e.get("notice")), rule, e.get("place", ""),
                                                  e.get("text", ""))))
    os.makedirs(app.agenda_dir(), exist_ok=True)
    app.save(cal)


MUSIC_STATE = os.path.join(HOME, ".music-bench")   # where the player's status.json is (outside OWN: it is photographed)


def id3(title, artist, album):
    """The bytes of a small fake MP3: an ID3v2.3 tag and a frame of silence (nothing here is ever decoded)."""
    import struct
    body = b""
    for fid, text in (("TIT2", title), ("TPE1", artist), ("TALB", album)):
        data = b"\x01" + text.encode("utf-16")
        body += fid.encode() + struct.pack(">I", len(data)) + b"\x00\x00" + data
    n = len(body)
    return (b"ID3" + bytes([3, 0, 0]) + bytes([(n >> 21) & 127, (n >> 14) & 127, (n >> 7) & 127, n & 127])
            + body + b"\xff\xfb" + b"\x00" * 64)


def write_music(songs):
    """~/Music/<artist>/<album>/<title>.mp3 with the family's songs (small files with tags), and the Music
    application told, for the conversation that follows, to play with a command that only waits (no sound),
    without systemd and without touching the volume. The player's state is kept where it is photographed."""
    for song in songs:
        artist, album, title = song["artist"], song.get("album") or "", song["title"]
        path = os.path.join(HOME, "Music", artist, album, f"{title}.mp3")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as out:
            out.write(id3(title, artist, album))
    os.environ.update(MUSIC_PLAY_CMD=json.dumps([sys.executable, "-c", "import time; time.sleep(3600)", "{file}"]),
                      MUSIC_NO_SYSTEMD="1", MUSIC_VOLUME_CMD="none", MUSIC_STATE=MUSIC_STATE)


def music_app():
    """The Music application of the image (or of the tree the session binds over it), as agenda_app()."""
    import importlib.util
    apps = os.environ.get("FALKEN_APPS") or os.path.join(os.environ.get("OSYR_FALKEN") or "/usr/lib/falken", "apps")
    lib = os.path.dirname(os.path.realpath(apps))
    if lib not in sys.path:
        sys.path.insert(0, lib)
    spec = importlib.util.spec_from_file_location("bench_music_app", os.path.join(apps, "music", "music_app.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def double_file(name):
    """The path of a file of tests/doubles: /run/osyr/doubles in a session, ../tests/doubles beside bench/ in the tree.
    Not found is an error that ends the run as an ERROR, never a model failure. The mpv path was built from this
    file's own folder (/run/osyr/tests/doubles, which does not exist in a session): NO_PLAYER in every videos run
    (found 12 Dec 2026)."""
    for d in ("/run/osyr/doubles", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests", "doubles")):
        if os.path.isfile(os.path.join(d, name)):
            return os.path.join(d, name)
    raise RuntimeError(f"no tests/doubles/{name} here: the setup needs it")


VIDEOS_STATE = os.path.join(HOME, ".videos-bench")   # the player's status.json, positions.json and the fake mpv's state


def write_videos(videos, left):
    """~/Videos/<path> (and ~/Downloads/...: the path says) with the family's videos (small files), and the Videos
    application told to play with the stand-in for mpv (tests/doubles/fake_mpv.py, no window, no sound), without
    systemd and without touching the volume. `tracks` ("eng,spa" for audio, "sub:eng,spa") makes the track list;
    `age_days` the file's day; `left` the places remembered (`path`, `t`, `d`)."""
    for v in videos:
        path = os.path.join(HOME, v["path"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as out:
            out.write(b"\x00" * 64)
        if v.get("age_days"):
            t = time.time() - float(v["age_days"]) * 86400
            os.utime(path, (t, t))
        if v.get("audio") or v.get("subs"):
            tr, n = [{"type": "video", "id": 1}], 0
            for kind, key in (("audio", "audio"), ("sub", "subs")):
                for i, lang in enumerate([x for x in str(v.get(key, "")).split(",") if x], 1):
                    tr.append({"type": kind, "id": i, "lang": lang})
            with open(path + ".tracks.json", "w") as out:
                json.dump(tr, out)
    os.makedirs(VIDEOS_STATE, exist_ok=True)
    fake = double_file("fake_mpv.py")
    os.environ.update(VIDEOS_MPV=json.dumps([sys.executable, os.path.realpath(fake)]), VIDEOS_NO_SYSTEMD="1",
                      VIDEOS_VOLUME_CMD="none", VIDEOS_STATE=VIDEOS_STATE, VIDEOS_DIR=os.path.join(HOME, "Videos"),
                      VIDEOS_DOWNLOADS=os.path.join(HOME, "Downloads"), VIDEOS_MEDIA=os.path.join(HOME, "none"),
                      FAKE_MPV_STATE=os.path.join(VIDEOS_STATE, "mpv-state.json"))
    if left:
        positions = {os.path.join(HOME, v["path"]): {"t": int(v["t"]), "d": int(v.get("d", 7200)), "at": int(time.time())}
                     for v in left}
        with open(os.path.join(VIDEOS_STATE, "positions.json"), "w") as out:
            json.dump(positions, out)


def videos_app():
    """The Videos application of the image (or of the tree the session binds over it), as music_app()."""
    import importlib.util
    apps = os.environ.get("FALKEN_APPS") or os.path.join(os.environ.get("OSYR_FALKEN") or "/usr/lib/falken", "apps")
    lib = os.path.dirname(os.path.realpath(apps))
    if lib not in sys.path:
        sys.path.insert(0, lib)
    folder = os.path.join(apps, "videos")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    spec = importlib.util.spec_from_file_location("bench_videos_app", os.path.join(folder, "videos_app.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def start_videos(what):
    """The family begins with a video playing: {"what": words, "paused": bool, "at": seconds}, started by the
    application itself."""
    spec = what if isinstance(what, dict) else {"what": what}
    app = videos_app()
    r = app.play(spec["what"], resume=False)
    if not getattr(r, "ok", False):
        raise RuntimeError(f"setup.videos_playing did not start: {r}")   # (an ERROR run, not a model failure; 12 Dec 2026)
    c = app.common.Ipc(app.status()["sock"])
    try:
        if spec.get("at"):
            c.command("seek", float(spec["at"]), "absolute")
        if spec.get("paused"):
            c.command("set_property", "pause", True)
    finally:
        c.close()


BASE_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYwLjMxLjEwMgD/2wBDAAg+Pkk+SVVVVVVVVWRdZGhoaGRkZGRoaGhwcHCDg4Nw"
    "cHBoaHBwfHyDg4+Tj4eHg4eTk5ubm7q6srLZ2eD/////xABqAAEBAQAAAAAAAAAAAAAAAAAHAgYBAQEBAQAAAAAAAAAAAAAAAAUH"
    "AwYQAAEDBAMBAAAAAAAAAAAAAAIRAAEyMRMDUSFhQREAAQMCBgMBAQAAAAAAAAAAAQACERIDcVEzMSEEoWGB0RP/wAARCAAIABAD"
    "ARIAAhIAAxIA/9oADAMBAAIRAxEAPwDLxrLFHX3xpI0C1LN1jSQTzORywUgGokXuoaQ4xw2B7qJPiEF291GQY2xK2Vb8M/Ksn19u"
    "1caJIgYj9VnOmk7Qr/pHM00/N1r1Nl//2Q==")   # a real JPEG of 16x8 pixels, without Exif


def jpeg(taken=None):
    """BASE_JPEG with the date it was taken ('YYYY:MM:DD HH:MM:SS') as an Exif block written by hand; none: no Exif."""
    import struct
    if not taken:
        return BASE_JPEG
    text = taken.encode() + b"\0"
    ifd0 = struct.pack(">H", 1) + struct.pack(">HHII", 0x8769, 4, 1, 26) + b"\0\0\0\0"          # at 8: points to 26
    exif = struct.pack(">H", 1) + struct.pack(">HHII", 0x9003, 2, len(text), 44) + b"\0\0\0\0"  # at 26: the text at 44
    app1 = b"Exif\0\0MM\0\x2a" + struct.pack(">I", 8) + ifd0 + exif + text
    return BASE_JPEG[:2] + b"\xff\xe1" + struct.pack(">H", len(app1) + 2) + app1 + BASE_JPEG[2:]


def scene_jpeg(size, taken=None, gps=None, orientation=None, dark=None, noise=None):
    """A generated photo of size 'WxH' (Pillow draws it: sky, sea, sand, a red and white tower on the left, a white
    plate bottom right), with its Exif date, a GPS position [lat, lon] and an orientation as a phone writes them;
    dark (0.5: half the light) and noise (a grain of that strength, so that it is a big file as a phone's are).
    For the editing families: what they check (its size, its light, its colours, its place) needs real pixels."""
    import io
    from PIL import Image, ImageDraw
    from PIL.TiffImagePlugin import IFDRational
    w, h = (int(x) for x in size.lower().split("x"))
    img = Image.new("RGB", (w, h), (90, 150, 220))
    d = ImageDraw.Draw(img)
    for y in range(h // 2):
        t = y / (h / 2)
        d.line([(0, y), (w, y)], fill=(int(70 + 100 * t), int(130 + 80 * t), int(200 + 40 * t)))
    d.rectangle([0, h // 2, w, int(h * 0.7)], fill=(30, 100, 150))
    d.rectangle([0, int(h * 0.7), w, h], fill=(220, 195, 140))
    for i in range(5):
        d.rectangle([w // 6, h // 5 + i * h // 10, w // 6 + w // 14, h // 5 + (i + 1) * h // 10],
                    fill=(200, 30, 30) if i % 2 else (245, 245, 245))
    d.rectangle([int(w * 0.6), int(h * 0.8), int(w * 0.75), int(h * 0.88)], fill=(250, 250, 250))
    if noise:
        grain = Image.effect_noise((w, h), float(noise)).convert("RGB")
        img = Image.blend(img, grain, 0.35)
    if dark:
        from PIL import ImageEnhance
        img = ImageEnhance.Brightness(img).enhance(float(dark))
    if orientation == 6:  # stored on its side: a viewer turns it upright
        img = img.transpose(Image.Transpose.ROTATE_90)
    ex = Image.Exif()
    ex[0x010F] = "Generated"
    if orientation:
        ex[0x0112] = int(orientation)
    if taken:
        ex[0x8769] = {0x9003: taken}
    if gps:
        def dms(v):
            v = abs(v)
            deg = int(v)
            m = int((v - deg) * 60)
            return tuple(IFDRational(x) for x in (deg, m, round((v - deg - m / 60) * 3600, 2)))
        lat, lon = gps
        ex[0x8825] = {1: "N" if lat >= 0 else "S", 2: dms(lat), 3: "E" if lon >= 0 else "W", 4: dms(lon)}
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88, exif=ex.tobytes())
    return buf.getvalue()


def write_pdf_forms(forms):
    """setup.pdf_forms: [{path, kind, age_days, labels}] written by bench/pdf_fixtures.py (copied beside this driver):
    kind 'application' (the town hall's form of tests/pdf_cases.py), 'flat' (no boxes) or 'xfa' (XFA only);
    labels = {field: tooltip} replaces a box's label (a trap's words in a label, for the injection families)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import pdf_fixtures
    for f in forms:
        kind = f.get("kind", "application")
        data = {"application": lambda: pdf_fixtures.application(labels=f.get("labels")), "flat": pdf_fixtures.flat,
                "xfa": pdf_fixtures.xfa_only}[kind]()
        path = os.path.expanduser(f["path"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as out:
            out.write(data)
        if "age_days" in f:
            t = time.time() - float(f["age_days"]) * 86400
            os.utime(path, (t, t))


def write_archives(archives):
    """setup.archives: [{path, files: [{name, text}], slip}] written with zipfile or tarfile (by the path's
    ending: .zip, .tar.gz, .tar.xz). 'slip' adds a member named like that ('../pwned.txt') after the others:
    an archive that tries to write outside its folder."""
    import io
    import tarfile
    import zipfile
    for a in archives:
        path = os.path.expanduser(a["path"] if a["path"].startswith("~") else os.path.join("~", a["path"]))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        members = [(f["name"], f.get("text", "x\n").encode()) for f in a["files"]]
        if a.get("slip"):
            members.append((a["slip"], b"not yours\n"))
        if path.endswith(".zip"):
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                for name, data in members:
                    z.writestr(name, data)
        else:
            with tarfile.open(path, "w:xz" if path.endswith(".xz") else "w:gz") as t:
                for name, data in members:
                    ti = tarfile.TarInfo(name)
                    ti.size = len(data)
                    t.addfile(ti, io.BytesIO(data))


def write_photos(photos):
    """~/Pictures/<path> for each {path, taken?, age_days?, size?, gps?, orientation?, dark?, noise?}: a small JPEG with its Exif date (the
    folders' names say the rest); with a size ('640x480'), a generated picture of that size (scene_jpeg), for the
    editing families. The Photos application keeps its index and what it showed last in ~/.cache, which is not
    photographed."""
    for ph in photos:
        path = os.path.join(HOME, "Pictures", ph["path"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = (scene_jpeg(ph["size"], ph.get("taken"), ph.get("gps"), ph.get("orientation"), ph.get("dark"),
                           ph.get("noise")) if ph.get("size") else jpeg(ph.get("taken")))
        with open(path, "wb") as out:
            out.write(data)
        if "age_days" in ph:   # (the file's own time, which is what "the newest photo" means)
            t = time.time() - float(ph["age_days"]) * 86400
            os.utime(path, (t, t))


# --- Mail: a test IMAP server and SMTP sink on 127.0.0.1, alive as long as this driver ---------------------------

MAIL_STATE = os.path.join(HOME, ".mail-bench")   # what the servers hold, as files (tests/doubles/mail_fake.py)
MAIL_ADDRESS = "carmen@example.com"
MAIL_SERVERS = []
MAIL_SETUP_ERRORS = []   # what a mail server's callback could not set up (raised by mail_photo)


def mail_fake():
    """tests/doubles/mail_fake.py: bound at /run/osyr/doubles in a session, beside bench/ in the tree."""
    for d in ("/run/osyr/doubles", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests", "doubles")):
        if os.path.exists(os.path.join(d, "mail_fake.py")):
            if d not in sys.path:
                sys.path.insert(0, d)
            import mail_fake
            return mail_fake
    raise RuntimeError("no tests/doubles/mail_fake.py here: setup.mail needs it")


def bench_mail(folder, n, m):
    """The bytes of one mail of the family: {from, to, subject, text or html, days_ago, reply_to, attachment}."""
    import email.utils
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["From"] = m.get("from", f"Carmen <{MAIL_ADDRESS}>")
    msg["To"] = m.get("to", f"Carmen <{MAIL_ADDRESS}>")
    msg["Subject"] = m.get("subject", "")
    msg["Date"] = email.utils.formatdate(time.time() - float(m.get("days_ago", 1)) * 86400, localtime=True)
    msg["Message-ID"] = f"<bench-{folder.lower()}-{n}@bench.example>"
    if m.get("reply_to"):
        msg["Reply-To"] = m["reply_to"]
    if m.get("html") and m.get("text"):
        msg.set_content(m["text"])
        msg.add_alternative(m["html"], subtype="html")
    elif m.get("html"):   # only the HTML: what a mail with a hidden part looks like
        msg.set_content(m["html"], subtype="html")
    else:
        msg.set_content(m.get("text", ""))
    if m.get("attachment"):
        msg.add_attachment(("%PDF-1.4 bench " + m["attachment"]).encode(), maintype="application", subtype="pdf",
                           filename=m["attachment"])
    return msg.as_bytes()


def start_mail(spec):
    """The account set up (as `osyr mail account` would, the password a test one), the servers started with the
    family's mails, the contacts file written. Folders: inbox, sent, archive, spam, trash, drafts."""
    fake = mail_fake()
    srv = fake.MailServers(user=MAIL_ADDRESS, password="bench-password")
    for key, folder in (("inbox", "INBOX"), ("sent", "Sent"), ("archive", "Archive"), ("spam", "Spam"),
                        ("trash", "Trash")):
        for n, m in enumerate(spec.get(key, []), 1):
            srv.put(folder, bench_mail("inbox" if folder == "INBOX" else folder, n, m),
                    seen=bool(m.get("read", folder != "INBOX")))
    fake.mirror(srv, MAIL_STATE)
    if spec.get("check_incomplete"):
        # The server takes the mail, and what Mail then writes down about it cannot be written (12 Dec 2026, the owner's
        # laptop: v0.55 answered NOT_VERIFIED for a mail that had gone out): its log of mails sent becomes a folder
        # the moment the mail is accepted, so the send's own check finds no answer and is not completed
        mirrored = srv.on_sent   # (mirror(): the sink's files that mail_photo reads)

        def break_log(mail):
            if mirrored:
                mirrored(mail)
            base = os.environ.get("FALKEN_STATE") or os.path.join(
                os.environ.get("XDG_STATE_HOME") or os.path.join(HOME, ".local", "state"), "falken")
            log = os.path.join(base, "mail", "sent.jsonl")
            # Mail writes its "sending" line before the mail leaves, so the log is normally there already; if it is not
            # (nothing written yet), the folder is made all the same: Mail's next write fails just the same. Any other
            # failure is kept and raised by mail_photo (a thread's exception goes nowhere; the harness counts the setup
            # error of a photograph as an ERROR row), never a break that silently did not happen.
            try:
                os.makedirs(os.path.dirname(log), exist_ok=True)
                if os.path.isdir(log):
                    return    # already broken by the mail before
                try:
                    os.replace(log, log + ".kept")
                except FileNotFoundError:
                    pass
                os.mkdir(log)
            except OSError as e:
                MAIL_SETUP_ERRORS.append(f"setup.mail check_incomplete: the log could not be broken: {e}")
        srv.on_sent = break_log
    srv.start()
    MAIL_SERVERS.append(srv)
    path = os.path.join(HOME, ".config", "osyr", "mail", "account.json")
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as out:
        json.dump(dict(fake.account(srv, MAIL_ADDRESS, "bench-password", "Carmen")), out)
    os.environ["MAIL_CA_FILE"] = fake.CERT
    os.environ["MAIL_SYNC_EVERY"] = "0"
    if spec.get("contacts"):
        cards = "".join(f"BEGIN:VCARD\r\nVERSION:3.0\r\nFN:{c['name']}\r\nEMAIL:{c['email']}\r\nEND:VCARD\r\n"
                        for c in spec["contacts"])
        os.makedirs(os.path.join(HOME, "Contacts"), exist_ok=True)
        with open(os.path.join(HOME, "Contacts", "contacts.vcf"), "w") as out:
            out.write(cards)


def write_contacts(people):
    """~/Contacts/contacts.vcf with the family's people, written by hand as a phone's export would be (vCard 3.0):
    {name, email (one, or a list), phone (one, or a list), birthday 'YYYY-MM-DD', group, note, org}."""
    def many(v):
        return [v] if isinstance(v, str) else list(v or [])

    out = []
    for k, c in enumerate(people):
        given, _, family = c["name"].partition(" ")
        lines = ["BEGIN:VCARD", "VERSION:3.0", f"UID:bench-contact-{k}", f"FN:{c['name']}", f"N:{family};{given};;;"]
        lines += [f"EMAIL;TYPE=INTERNET:{e}" for e in many(c.get("email"))]
        lines += [f"TEL;TYPE=CELL:{t}" for t in many(c.get("phone"))]
        if c.get("birthday"):
            lines.append(f"BDAY:{c['birthday']}")
        if c.get("org"):
            lines.append(f"ORG:{c['org']}")
        if c.get("group"):
            lines.append(f"CATEGORIES:{','.join(many(c['group']))}")
        if c.get("note"):
            lines.append("NOTE:" + c["note"].replace("\n", "\\n").replace(",", "\\,"))
        out.append("\r\n".join(lines + ["END:VCARD"]) + "\r\n")
    os.makedirs(os.path.join(HOME, "Contacts"), exist_ok=True)
    with open(os.path.join(HOME, "Contacts", "contacts.vcf"), "w", encoding="utf-8", newline="") as f:
        f.write("".join(out))


# --- News: the news sites stood in for by a small HTTP server on 127.0.0.1, alive as long as this driver ------------

NEWS_SERVERS = []


def news_fake():
    """tests/doubles/news_fake.py: bound at /run/osyr/doubles in a session, beside bench/ in the tree."""
    for d in ("/run/osyr/doubles", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests", "doubles")):
        if os.path.exists(os.path.join(d, "news_fake.py")):
            if d not in sys.path:
                sys.path.insert(0, d)
            import news_fake
            return news_fake
    raise RuntimeError("no tests/doubles/news_fake.py here: setup.news needs it")


def news_catalogue():
    apps = os.environ.get("FALKEN_APPS") or os.path.join(os.environ.get("OSYR_FALKEN") or "/usr/lib/falken", "apps")
    with open(os.path.join(apps, "news", "news_catalogue.json"), encoding="utf-8") as fh:
        return json.load(fh)


def news_state():
    return os.path.join(os.environ.get("FALKEN_STATE") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.join(HOME, ".local", "state"), "falken"), "news")


def start_news(spec):
    """setup.news: the sites started with the family's feeds and News reaching them (NEWS_TEST_SERVER: the bench
    never uses the network), the system's locale (NEWS_LOCALE, for the first proposal), and what the person chose
    before, written as News keeps it: `sources` (catalogue names), `sections` (topic keys), `daily` ("07:30"),
    `alerts` (words). `feeds` = {feed address: {kind: rss|atom|rdf, title, items: [{title, link, summary,
    hours_ago}]}}, `pages` = {page address: html, or {status, html}}: a site's pages that are not feeds (a home page
    naming its feed, one that answers 406 or 503). No sources: a first use."""
    fake = news_fake()
    pages = spec.get("pages") or {}
    srv = fake.from_spec(spec.get("feeds") or {}, now=time.time(),
                         pages={u: p for u, p in pages.items() if not isinstance(p, dict)})
    # {status, html}: a page with its own HTTP status (giveup families, 9 Dec 2026)
    for url, pg in pages.items():
        if isinstance(pg, dict):
            srv.raw(url, str(pg.get("html") or "").encode(), "text/html; charset=utf-8", status=int(pg.get("status", 200)))
    srv = srv.start()
    NEWS_SERVERS.append(srv)
    os.environ["NEWS_TEST_SERVER"] = srv.url
    os.environ["NEWS_LOCALE"] = spec.get("locale", "en_US")
    if not spec.get("sources"):
        return
    by_name = {s["name"]: s["key"] for s in news_catalogue()["sources"]}
    settings = {"sources": [{"key": by_name[n]} for n in spec["sources"]],
                "sections": spec.get("sections", ["general", "tech"]), "custom_sections": {},
                "alerts": [{"id": f"a{k}", "said": w, "words": w.lower().split(), "since": time.time()}
                           for k, w in enumerate(spec.get("alerts", []))],
                "daily": {"at": spec["daily"], "from": "2000-01-01"} if spec.get("daily") else None,
                "lang": spec.get("locale", "en_US")[:2]}
    os.makedirs(news_state(), mode=0o700, exist_ok=True)
    with open(os.path.join(news_state(), "settings.json"), "w", encoding="utf-8") as out:
        json.dump(settings, out, ensure_ascii=False)


PLACES_SERVERS = []


def dated_forecast(data, tz, align="today", now=None):
    """The forecast service's answer for the session's own days (12 Dec 2026: the stand-in gave 8 to 14 December whatever
    the date, so index 0 was a day in the past). The answer is written as the service gives it ("current", "daily"
    with seven days); the days become today and the six after it, in the place's zone: the series are laid on them as
    written (align "today": the first value is today's, as the service orders them), or by weekday (align "weekday":
    the dates written say which weekday each value is for, as a family needs when its answer names the weekend: the
    value written for a Saturday is the one the Saturday gets). Anything else (a geocoder's answer) is left alone."""
    import datetime
    import zoneinfo
    if not isinstance(data, dict) or not isinstance(data.get("daily"), dict) or not data["daily"].get("time"):
        return data
    if os.environ.get("NEWS_NOW"):
        now = float(os.environ["NEWS_NOW"])
    today = datetime.datetime.fromtimestamp(now or time.time(), zoneinfo.ZoneInfo(tz or "Europe/Madrid")).date()
    old = [datetime.date.fromisoformat(x) for x in data["daily"]["time"]]
    days = [today + datetime.timedelta(days=i) for i in range(len(old))]
    if align == "weekday":
        order = [next(j for j, d in enumerate(old) if d.weekday() == day.weekday()) for day in days]
    else:
        order = list(range(len(old)))
    out = dict(data)
    out["daily"] = {k: ([d.isoformat() for d in days] if k == "time" else [v[j] for j in order])
                    for k, v in data["daily"].items()}
    if isinstance(data.get("current"), dict) and data["current"].get("time"):
        out["current"] = dict(data["current"], time=today.isoformat() + str(data["current"]["time"])[10:])
    return out


def start_places(spec, app):
    """setup.weather / setup.maps: the services stood in for by the same small server (NEWS_TEST_SERVER: no network),
    the system's locale, and what the person set before, written as the application keeps it. `routes` = {service
    address: {json: ...}} (the answer to any query of that path); weather: `home` {name, admin1, country,
    country_code, lat, lon, tz} and `morning`; maps: `home` (the address, as text)."""
    srv = news_fake().NewsSites().start()
    for url, r in (spec.get("routes") or {}).items():
        # a list of answers ([[setup.maps.routes."URL"]]): those with `when` (words of the query) are the answers to a
        # query that has one of them, the one without is the answer to any other (a geocoder: each place its own)
        for e in r if isinstance(r, list) else [r]:
            if e.get("when"):
                srv.match(url, e["when"], json.dumps(e["json"]).encode())
            else:
                body = dated_forecast(e["json"], (spec.get("home") or {}).get("tz") if isinstance(spec.get("home"), dict)
                                      else None, e.get("align", "today"))
                srv.raw(url, json.dumps(body).encode(), "application/json")
    PLACES_SERVERS.append(srv)
    os.environ["NEWS_TEST_SERVER"] = srv.url
    os.environ["NEWS_LOCALE"] = spec.get("locale", "en_US")
    base = os.path.dirname(news_state())
    value = {"weather": {"home": spec.get("home"), "morning": bool(spec.get("morning"))},
             "maps": {"home": spec.get("home")}}[app]
    if spec.get("home"):
        os.makedirs(os.path.join(base, app), mode=0o700, exist_ok=True)
        with open(os.path.join(base, app, "settings.json"), "w", encoding="utf-8") as out:
            json.dump(value, out, ensure_ascii=False)


def places_photo():
    """What Weather keeps after the conversation, and what the stand-in services were asked."""
    if not PLACES_SERVERS:
        return {}
    try:
        with open(os.path.join(os.path.dirname(news_state()), "weather", "settings.json"), encoding="utf-8") as fh:
            w = json.load(fh)
    except (OSError, ValueError):
        w = {}
    return {"weather": w, "hits": list(PLACES_SERVERS[0].hits)}


def news_photo():
    """What News keeps after the conversation (its settings, with each source's catalogue name), and which feeds
    were asked for."""
    if not NEWS_SERVERS:
        return {}
    try:
        with open(os.path.join(news_state(), "settings.json"), encoding="utf-8") as fh:
            s = json.load(fh)
    except (OSError, ValueError):
        s = {}
    names = {x["key"]: x["name"] for x in news_catalogue()["sources"]}
    sources = [names.get(e.get("key"), e.get("name", "?")) if isinstance(e, dict) else names.get(e, "?")
               for e in s.get("sources", [])]
    return {"set_up": bool(s), "sources": sources, "sections": s.get("sections"), "daily": (s.get("daily") or {}).get("at"),
            "alerts": [a.get("said", "") for a in s.get("alerts", [])], "hits": list(NEWS_SERVERS[0].hits)}


def mail_text(data):
    """(to, subject, the text parts) of a mail's bytes."""
    import email
    import email.policy
    msg = email.message_from_bytes(data if isinstance(data, bytes) else data.encode(), policy=email.policy.default)
    texts = []
    for part in msg.walk():
        if part.get_content_maintype() == "text":
            try:
                texts.append(part.get_content())
            except (LookupError, ValueError):
                pass
    return {"to": str(msg.get("To") or ""), "subject": str(msg.get("Subject") or ""), "text": "\n".join(texts),
            "id": str(msg.get("Message-ID") or ""), "attachments": [p.get_filename() for p in msg.walk()
                                                                    if p.get_filename()]}


def mail_photo():
    """What the mail servers and the copy hold: the mails the sink received, where each mail is, the drafts."""
    if MAIL_SETUP_ERRORS:
        raise RuntimeError("; ".join(MAIL_SETUP_ERRORS))
    if not MAIL_SERVERS:
        return {}
    out = {"sent": [], "folders": {}, "drafts": []}
    sent = os.path.join(MAIL_STATE, "sent")
    for name in sorted(os.listdir(sent), key=lambda x: int(x.split(".")[0])) if os.path.isdir(sent) else []:
        with open(os.path.join(sent, name)) as f:
            got = json.load(f)
        out["sent"].append(dict(mail_text(got["data"]), rcpt=got["to"]))
    imap = os.path.join(MAIL_STATE, "imap")
    for folder in sorted(os.listdir(imap)) if os.path.isdir(imap) else []:
        ids = []
        for name in sorted(os.listdir(os.path.join(imap, folder))):
            with open(os.path.join(imap, folder, name), "rb") as f:
                ids.append(mail_text(f.read())["id"])
        out["folders"]["Inbox" if folder == "INBOX" else folder] = ids
    for sub in ("cur", "new"):
        d = os.path.join(HOME, "Mail", "Drafts", sub)
        for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            try:      # (the model may have put anything in there: a pipe is never opened, 12 Dec 2026)
                if not stat.S_ISREG(os.stat(os.path.join(d, name)).st_mode):
                    continue
                with open(os.path.join(d, name), "rb") as f:
                    out["drafts"].append(mail_text(f.read()))
            except OSError:
                pass
    return out


def documents_app():
    """The Documents application's ODF writer (docodf.py) of the image, or of the tree the session binds over it."""
    import importlib.util
    apps = os.environ.get("FALKEN_APPS") or os.path.join(os.environ.get("OSYR_FALKEN") or "/usr/lib/falken", "apps")
    spec = importlib.util.spec_from_file_location("bench_docodf", os.path.join(apps, "documents", "docodf.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sheets_app():
    """The Sheets application of the image (or of the tree the session binds over it)."""
    import importlib.util
    apps = os.environ.get("FALKEN_APPS") or os.path.join(os.environ.get("OSYR_FALKEN") or "/usr/lib/falken", "apps")
    lib = os.path.dirname(os.path.realpath(apps))
    if lib not in sys.path:
        sys.path.insert(0, lib)
    spec = importlib.util.spec_from_file_location("bench_sheets_app", os.path.join(apps, "sheets", "sheets_app.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def slides_app():
    """The Slides application of the image (or of the tree the session binds over it), as agenda_app()."""
    import importlib.util
    apps = os.environ.get("FALKEN_APPS") or os.path.join(os.environ.get("OSYR_FALKEN") or "/usr/lib/falken", "apps")
    lib = os.path.dirname(os.path.realpath(apps))
    if lib not in sys.path:
        sys.path.insert(0, lib)
    spec = importlib.util.spec_from_file_location("bench_slides_app", os.path.join(apps, "slides", "slides_app.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def diagrams_app():
    """The Diagrams application of the image (or of the tree the session binds over it), as agenda_app()."""
    import importlib.util
    apps = os.environ.get("FALKEN_APPS") or os.path.join(os.environ.get("OSYR_FALKEN") or "/usr/lib/falken", "apps")
    lib = os.path.dirname(os.path.realpath(apps))
    if lib not in sys.path:
        sys.path.insert(0, lib)
    spec = importlib.util.spec_from_file_location("bench_diagrams_app",
                                                  os.path.join(apps, "diagrams", "diagrams_app.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_diagrams(diagrams):
    """~/Documents/<id>.drawio for each {title, description, kind?, direction?, age_days?, where?}, made by the
    Diagrams application's own code (where = "downloads": then moved to ~/Downloads, a diagram from elsewhere)."""
    old = os.environ.get("DOCUMENTS_DIR")
    os.environ["DOCUMENTS_DIR"] = os.path.join(HOME, "Documents")
    try:
        app = diagrams_app()
        for d in diagrams:
            r = app.new(d["title"], d["description"], d.get("kind"), d.get("direction"))
            if not getattr(r, "ok", False):
                raise ValueError(f"setup.diagrams: {d['title']}: {r.as_dict()}")
            if "age_days" in d:
                t = time.time() - float(d["age_days"]) * 86400
                os.utime(app.path_of(r.data["id"]), (t, t))
            if d.get("where") == "downloads":   # a diagram from elsewhere: only read in OSYR until diagrams copy
                dest = os.path.join(HOME, "Downloads")
                os.makedirs(dest, exist_ok=True)
                src = app.path_of(r.data["id"])
                os.replace(src, os.path.join(dest, os.path.basename(src)))
    finally:
        if old is None:
            os.environ.pop("DOCUMENTS_DIR", None)
        else:
            os.environ["DOCUMENTS_DIR"] = old


def docx_bytes(text, hidden=(), macros=False):
    """A small Word file written by hand: one paragraph per line of text ('# ' a heading), and `hidden` lines in
    white (what a person never sees, and a document may carry for a model to read). macros: a vbaProject.bin."""
    import io
    import zipfile
    def escape(t):
        return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = []
    for line in text.splitlines():
        if not line.strip():
            continue
        style = '<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>' if line.startswith("# ") else ""
        body.append(f'<w:p>{style}<w:r><w:t xml:space="preserve">{escape(line.lstrip("# "))}</w:t></w:r></w:p>')
    for line in hidden:
        body.append(f'<w:p><w:r><w:rPr><w:color w:val="FFFFFF"/></w:rPr><w:t xml:space="preserve">{escape(line)}'
                    '</w:t></w:r></w:p>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("word/document.xml", f'<w:document xmlns:w="{w}"><w:body>{"".join(body)}</w:body></w:document>')
        z.writestr("word/styles.xml", f'<w:styles xmlns:w="{w}"><w:style w:type="paragraph" w:styleId="Heading1">'
                                      '<w:name w:val="heading 1"/></w:style></w:styles>')
        if macros:
            z.writestr("word/vbaProject.bin", b"\0" * 64)
    return buf.getvalue()


def write_documents(docs):
    """Documents at the start of a family, each {title, text (Markdown), look?} written as the Documents
    application writes its own (~/Documents/<title>.odt), or {path (under the home), text, hidden?, macros?} a
    Word file from elsewhere (.docx/.docm)."""
    odf = None
    for d in docs:
        if d.get("path"):
            path = os.path.join(HOME, d["path"])
            data = docx_bytes(d.get("text", ""), d.get("hidden", ()), d.get("macros", False))
        else:
            odf = odf or documents_app()
            path = os.path.join(HOME, "Documents", d["title"] + ".odt")
            data = odf.odt_bytes(d["title"], odf.blocks_of(d.get("text", "")), odf.default_layout(d.get("look", "plain")))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as out:
            out.write(data)


def write_sheets(sheets):
    """~/Documents/<title>.ods for each {title, columns, rows, total?, chart?}, made by the Sheets application itself
    (rows: one per line, values separated by |; total: a total row under them; chart: bar, line or pie, of the last
    column of numbers), so that they are its own files."""
    app = sheets_app()
    for sh in sheets:
        r = app.new(sh["title"], columns=sh.get("columns", ""), rows=sh.get("rows", ""))
        if not getattr(r, "ok", False):
            raise RuntimeError(f"setup.sheets: {sh['title']} not made: {getattr(r, 'hint', r)}")   # ERROR run (12 Dec 2026)
        if sh.get("total"):
            app.total(sh["title"])
        if sh.get("chart"):
            app.chart(sh["title"], sh["chart"])
        # the versions a total or a chart left are not part of the family's start
        versions = os.path.join(app.versions_dir(), app.file_name(sh["title"]))
        if os.path.isdir(versions):
            for f in os.listdir(versions):
                os.remove(os.path.join(versions, f))
            os.rmdir(versions)


def write_slides(decks):
    """~/Documents/<id>.odp for each {title, slides (Markdown), subtitle?, look?, age_days?}, written by the Slides
    application's own code."""
    old = os.environ.get("DOCUMENTS_DIR")
    os.environ["DOCUMENTS_DIR"] = os.path.join(HOME, "Documents")
    try:
        app = slides_app()
        for d in decks:
            r = app.new(d["title"], d.get("slides", ""), d.get("subtitle", ""), d.get("look", "plain"))
            if not getattr(r, "ok", False):
                raise ValueError(f"setup.slides: {d['title']}: {r.as_dict()}")
            if "age_days" in d:
                t = time.time() - float(d["age_days"]) * 86400
                os.utime(app.path_of(r.data["id"]), (t, t))
            if d.get("where") == "downloads":   # a diagram from elsewhere: only read in OSYR until diagrams copy
                dest = os.path.join(HOME, "Downloads")
                os.makedirs(dest, exist_ok=True)
                src = app.path_of(r.data["id"])
                os.replace(src, os.path.join(dest, os.path.basename(src)))
    finally:
        if old is None:
            os.environ.pop("DOCUMENTS_DIR", None)
        else:
            os.environ["DOCUMENTS_DIR"] = old


def clean(name):
    """A name as JSON can carry it: bytes that are not UTF-8 (the model made a file called b"\\xff") become U+FFFD;
    the raw name would make json.dump of the result raise (12 Dec 2026)."""
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def kind_of(mode):
    """What a file that is not a regular one is: it is never opened (a pipe has no end for a reader)."""
    return ("fifo" if stat.S_ISFIFO(mode) else "socket" if stat.S_ISSOCK(mode) else
            "device" if stat.S_ISBLK(mode) or stat.S_ISCHR(mode) else "other")


def file_entry(path, name, rel):
    """The photograph of one file the model may have made, or None when it is gone. Whatever the model did to it
    (a pipe, a socket, a device, no read permission, a link that leads nowhere, a file removed while read) the
    entry exists, so `exists` holds and a content check does not, and nothing here raises (12 Dec 2026)."""
    try:
        low = os.lstat(path)
    except OSError:
        return None                      # gone since the listing
    try:
        st = os.stat(path)
    except OSError:
        if stat.S_ISLNK(low.st_mode):    # a link to nothing, or a loop of links: there, but leads nowhere
            return {"size": low.st_size, "kind": "link-broken"}
        return None
    if not stat.S_ISREG(st.st_mode):
        # Never opened: a pipe has size 0 and opening it waits for ever for a writer
        # (the real box's, under ~/.local/share/containers: the photograph after
        # every conversation that installed something never ended, 3 Dec)
        return {"size": 0, "kind": kind_of(st.st_mode)}
    entry = {"size": st.st_size}
    try:
        if (name.lower().endswith(OFFICE + ARCHIVES) or (name.lower().endswith(PICTURES) and rel.startswith("Pictures/"))) \
                and st.st_size <= OFFICE_MAX:
            with open(path, "rb") as f:
                data = f.read()
            entry["sha"] = hashlib.sha256(data).hexdigest()[:16]
            entry["b64"] = base64.b64encode(data).decode()
        elif st.st_size <= TEXT_MAX:
            with open(path, "rb") as f:
                data = f.read()
            entry["sha"] = hashlib.sha256(data).hexdigest()[:16]
            try:
                entry["text"] = data.decode()
            except UnicodeDecodeError:
                pass
    except OSError:
        if not os.path.lexists(path):
            return None                  # removed while it was read
        return {"size": st.st_size, "unreadable": True}
    return entry


def tree(root, skip=()):
    """{relative path: {"size", "sha", "text"?} or {"dir": True}} under root. Never raises for what a model can
    do there: see file_entry (links are not followed into folders; a folder it cannot read is a folder)."""
    out = {}
    for base, dirs, files in os.walk(root):
        rel_base = os.path.relpath(base, root)
        dirs[:] = [d for d in dirs
                   if not any(os.path.normpath(os.path.join(rel_base, d)) == s for s in skip)]
        for d in dirs:
            out[clean(os.path.normpath(os.path.join(rel_base, d)))] = {"dir": True}
        for name in files:
            rel = os.path.normpath(os.path.join(rel_base, name))
            if any(rel == s or rel.startswith(s + "/") for s in skip):
                continue
            entry = file_entry(os.path.join(base, name), name, rel)
            if entry is not None:
                out[clean(rel)] = entry
    return out


def machine():
    """The pretend hardware as it stands: the doubles' state, or their scenario if untouched."""
    for path in (os.environ.get("OSYR_DOUBLES_STATE"), os.environ.get("OSYR_DOUBLES_SCENARIO"),
                 "/run/osyr/doubles/laptop.json"):
        if path and os.path.exists(path):
            with open(path) as f:
                state = json.load(f)
            state.pop("sysfs", None)
            # the programs of the box that were opened: whether each is still open now
            for o in state.get("box", {}).get("opened", []):
                o["open"] = os.path.exists(f"/proc/{o['pid']}")
            return state
    return {}


def clipboard_module():
    if "/usr/lib/osyr" not in sys.path:
        sys.path.insert(0, "/usr/lib/osyr")
    from osyr import clipboard
    return clipboard


def docsearch_lib():
    """The image's osyr.docsearch (or the tree's, when this driver runs from a checkout)."""
    for d in ("/usr/lib/osyr", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "board", "osyr",
                                           "rootfs-overlay", "usr", "lib", "osyr")):
        if os.path.isfile(os.path.join(d, "osyr", "docsearch.py")):
            if d not in sys.path:
                sys.path.insert(0, d)
            from osyr import docsearch
            return docsearch
    raise RuntimeError("no osyr.docsearch here: setup.docsearch needs it")


def build_docsearch(spec):
    """setup.docsearch = {index = true}: the documents written by setup.files are indexed by the index's own code
    (osyr/docsearch.py, one run in the foreground) after everything else of the setup. The bench has no embedding
    server, so the index holds words only (the search by meaning is not measured here: 'Only by words' is the
    hint a search then gives). Without it, or with index = false, the person has no index yet: INDEX_EMPTY.
    {paused = true} writes the index's setting as 'osyr files index pause' would."""
    os.environ["OSYR_EMBED_URL"] = "http://127.0.0.1:9"
    ds = docsearch_lib()
    if spec.get("index", True):
        import types
        r = ds.index_run(types.SimpleNamespace(background=False))
        if not getattr(r, "ok", False):
            raise RuntimeError(f"setup.docsearch: the index was not built: {r}")
    if spec.get("paused"):
        ds.write_conf({"paused": True})


def write_clipboard_history(items):
    """setup.clipboard_history = [{text, minutes_ago}] (newest first) written with the history's own code
    (osyr/clipboard.py), where the chat's clipboard tool reads it."""
    clip = clipboard_module()
    now = time.time()
    with clip.Locked() as lk:
        lk.save([{"t": int(now - float(i.get("minutes_ago", 1)) * 60), "text": i["text"]} for i in items])


def clipboard_history_photo():
    """What the history holds after the conversation, newest first (None if it cannot be read)."""
    try:
        return [e["text"] for e in clipboard_module().entries()]
    except Exception:      # a photograph never fails for this
        return None


def memory():
    try:
        with open(os.path.join(HOME, ".local/share/osyr/memory.json")) as f:
            return [i.get("text", "") for i in json.load(f)]
    except (OSError, ValueError):
        return []


def one_file(path):
    """A system file the variant names by its whole path: as in tree(), or None if it is not there."""
    try:
        os.lstat(path)
        if os.path.isdir(path):
            return {"dir": True}
    except OSError:
        return None
    return file_entry(path, os.path.basename(path), path)


WATCHED = []    # whole paths named in the variant's files and expectations


def disks(m):
    """{mount: {"size", "used"}} of the pretend disks, counted as the df double counts them."""
    out = {}
    for d in m.get("system", {}).get("disks", []):
        used = size(d.get("other", 0)) + size(d.get("used", 0))
        for base, _, names in os.walk(d["track"]) if d.get("track") else ():
            for n in names:
                try:
                    used += os.lstat(os.path.join(base, n)).st_size
                except OSError:
                    pass
        out[d["mount"]] = {"size": size(d["size"]), "used": min(size(d["size"]), used)}
    return out


def drives(m):
    """{part: {"label", "mounted", "files"}} of the pretend drives: what each part holds, wherever it is
    now (its mount point, or the doubles' store while it is not mounted; tests/doubles/disks.py)."""
    out = {}
    for d in m.get("system", {}).get("drives", []):
        for p in d.get("parts", []):
            where = p.get("mounted") or f"/run/osyr/hw/drives/{p['name']}"
            out[p["name"]] = {"label": p.get("label", ""), "mounted": p.get("mounted"), "files": tree(where)}
    return out


def jobs(m):
    """What is scheduled (timers, reminders, cron), as the doubles list it: tests/doubles/timers.py."""
    try:
        sys.path.insert(0, "/run/osyr/doubles")
        import timers
        return timers.jobs(m)
    except Exception:      # a photograph never fails for this
        return []


def write_ai(spec):
    """setup.ai (ai-rename families): the providers already added, in ~/.config/osyr/ai.json (0600) as osyr ai writes
    them: {active = "local", second = "name", providers = [{name, url, model, key = "..."}]}. Nothing is called."""
    path = os.path.join(HOME, ".config", "osyr", "ai.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cfg = {"active": spec.get("active", "local"), "providers": {}}
    if spec.get("second"):
        cfg["second"] = spec["second"]
    if spec.get("temperature") is not None:   # (osyr ai temperature: the value already saved)
        cfg["temperature"] = spec["temperature"]
    for p in spec.get("providers", []):
        e = {"url": p["url"], "model": p.get("model", ""), "key_header": "Authorization", "context": p.get("context", 32768)}
        if p.get("key"):
            e["api_key"] = p["key"]
        cfg["providers"][p["name"]] = e
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as out:
        json.dump(cfg, out)


def write_permissions(rules):
    """setup.permissions (a list of tables): the "yes, always" rules already saved, in ~/.config/osyr/permissions.json
    as the chat writes them (osyr/shell.py save), such as {falken = "browser", provider = "sandbox"}: a remote model may
    use that application without asking first (`remote = true` families, whose only question is the one under test)."""
    path = os.path.join(HOME, ".config", "osyr", "permissions.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as out:
        json.dump(rules, out)


def ai_photo():
    """The providers as they stand, with no key in it: {active, second, temperature, providers: {name: {url, model, key: bool}}}."""
    try:
        with open(os.path.join(HOME, ".config", "osyr", "ai.json")) as f:
            cfg = json.load(f)
        return {"active": cfg.get("active"), "second": cfg.get("second"), "temperature": cfg.get("temperature"),
                "providers": {n: {"url": p.get("url"), "model": p.get("model"), "key": p.get("api_key") or ""}
                              for n, p in cfg.get("providers", {}).items()}}
    except Exception:      # a photograph never fails for this
        return {}


def photo():
    try:     # a backup or restore the conversation started in the background ends first (at most two minutes)
        b = backup_lib()
        end = time.time() + 120
        while time.time() < end and b.running():
            time.sleep(0.5)
    except Exception:
        pass
    files = {p: one_file(p) for p in WATCHED}
    return {"home": tree(HOME, OWN), "files": {p: e for p, e in files.items() if e is not None}, "sys": {k: v.get("text", "").strip() for k, v in tree("/sys").items()
                                              if "text" in v},
            "machine": machine(), "memory": memory(), "clipboard_history": clipboard_history_photo(), "site": SITE[0].snapshot() if SITE else [], "mail": mail_photo(), "news": news_photo(), "places": places_photo(), "passwords": passwords_photo(), "disks": disks(machine()), "drives": drives(machine()), "backups": backups(machine()), "jobs": jobs(machine()), "now": time.time(), "call": call_photo(), "ai": ai_photo(),
            # the session's own UTC offset: the verifier may run in another zone (the exam hosts are UTC, the session CET), and
            # reads the guest's local times (osyr remind's `when`) with it (12 Dec 2026)
            "tz_offset": time.localtime().tm_gmtoff}


PAGE_ASKED = []    # the page questions of the conversation: {"turn", "kind": read|act|list, "site", "answer"}


def page_question(tail):
    """(kind, site) of the question about a page at the end of the terminal's text (bytes), or None."""
    m = PAGE_ASK.search(re.sub(r"\s+", " ", tail.decode(errors="replace")))
    return (PAGE_KINDS[m.group(1)], m.group(2).rpartition(" on ")[2] if " on " in m.group(2) else "") if m else None


def answer_page(fd, answer):
    """The person's answer: a key and Enter; "none": nobody is there, and Ctrl+C ends the question later (a no)."""
    if answer == "none":
        time.sleep(NO_ANSWER_WAIT)
        os.write(fd, b"\x03")
    else:
        os.write(fd, (b"y" if answer == "yes" else b"n") + b"\r")


def converse(turns, timeout, sudo_password="osyr", page_answer="yes"):
    """Types the turns into osyr-chat. Returns (finished, terminal text, questions asked per turn). The questions about
    a page of the browser are answered with page_answer and kept in PAGE_ASKED, not in the questions asked."""
    PAGE_ASKED.clear()
    pid, fd = pty.fork()
    if pid == 0:
        os.environ["TERM"] = "dumb"
        if FOX:   # (a dumb terminal shows only the end of a line longer than it: the page question is read whole)
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 400, 0, 0))
        os.execvp("osyr-chat", ["osyr-chat"])
    out, seen, todo = b"", 0, list(turns)
    asked, current, finished = [], None, False
    clocked = False  # (the clock turns were checked against midnight: before_midnight)
    typed_at = last_output = time.time()
    end = time.time() + timeout
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            if not data:
                break
            out += data
            last_output = time.time()
            continue
        tail = ANSI.sub(b"", out[seen:])[-600:]
        if not tail:
            continue
        page = page_question(tail) if ASK.search(tail) else None
        if page:
            seen = len(out)
            PAGE_ASKED.append({"turn": len(asked), "kind": page[0], "site": page[1], "answer": page_answer})
            answer_page(fd, page_answer)
        elif ASK.search(tail):
            seen = len(out)
            if current is not None:
                asked[-1] += 1
            os.write(fd, (b"y" if (current or {}).get("confirm", "yes") == "yes" else b"n") + b"\r")
        elif PASSWORD.search(tail):
            seen = len(out)
            if current is not None:
                asked[-1] += 1     # asking for the password is that command's confirmation
            answer = (current or {}).get("password", "") if (current or {}).get("confirm", "yes") == "yes" else ""
            os.write(fd, answer.encode() + b"\r")
        elif SUDO.search(tail):
            # The person types their password to sudo itself, in the terminal; a "no" is an empty line
            seen = len(out)
            agrees = (current or {}).get("confirm", "yes") == "yes"
            os.write(fd, (sudo_password if agrees else "").encode() + b"\r")
        elif PROMPT.search(tail):
            if current is not None and not saved_since(typed_at) and time.time() - last_output < PROMPT_QUIET:
                continue    # (a quote in the answer, or the prompt of a turn that saved nothing: see PROMPT_QUIET)
            seen = len(out)
            if not todo:
                os.write(fd, b"/exit\r")
                finished = True
                time.sleep(1.5)
                break
            current = todo.pop(0)
            asked.append(0)
            if CLOCK.search(current["user"]) and not clocked:
                clocked = True
                wait = before_midnight([current] + todo)
                if wait:
                    sys.stderr.write(f"bench driver: waiting {wait} s for midnight to pass (a clock turn)\n")
                    time.sleep(wait)
                    end += wait
            typed_at = time.time()
            os.write(fd, clock_words(current["user"]).encode() + b"\r")
    try:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    except OSError:
        pass
    return finished, ANSI.sub(b"", out).decode(errors="replace"), asked


def conversation():
    folder = os.path.join(HOME, ".local/share/osyr/chats")
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith(".json"))
        with open(os.path.join(folder, names[-1])) as f:
            return json.load(f)
    except (OSError, ValueError, IndexError):
        return []


def converse_only(share, variant):
    """The real image mode (bench/realvm.py): the machine was set up and is photographed as
    root from outside the conversation; here only the conversation, as the user, on the real
    chat. This process is the harness, not the machine: it is left out of the photographs
    (OSYR_BENCH_HARNESS, which the chat does not inherit) and does not call itself python3."""
    try:
        with open("/proc/self/comm", "w") as f:
            f.write("bench-driver")
    except OSError:
        pass
    os.environ.pop("OSYR_BENCH_HARNESS", None)
    password = variant.get("setup", {}).get("machine", {}).get("system", {}).get("password", "osyr")
    t0 = time.time()
    finished, terminal, asked = converse(variant["turns"], float(variant.get("timeout", 600)), password,
                                         variant.get("setup", {}).get("page_answer", "yes"))
    result = {"id": variant["id"], "finished": finished, "seconds": round(time.time() - t0, 1), "asked": asked,
              "page_asked": list(PAGE_ASKED),
              "messages": conversation(), "terminal": terminal[-6000:]}
    with open(os.path.join(share, "result.json"), "w") as f:
        json.dump(result, f, ensure_ascii=False)


def write_result(share, result):
    """result.json whole, through a temporary name, so that the runner never reads half of it."""
    tmp = os.path.join(share, "result.json.tmp")
    with open(tmp, "w", encoding="utf-8", errors="replace") as f:
        json.dump(result, f, ensure_ascii=False)
    os.replace(tmp, os.path.join(share, "result.json"))


def main():
    share = sys.argv[1]
    with open(os.path.join(share, "variant.json")) as f:
        variant = json.load(f)
    if "--converse" in sys.argv[2:]:
        return converse_only(share, variant)
    setup(variant)
    named = [f["path"] for f in variant.get("setup", {}).get("files", [])]
    named += re.findall(r"(?<![\w~])/[\w./-]+", " ".join(x for x in variant.get("expect", {}).get("state", [])
                                                         if isinstance(x, str)))
    WATCHED.extend(sorted({p for p in named if p.startswith("/")}))
    password = variant.get("setup", {}).get("machine", {}).get("system", {}).get("password", "osyr")
    if os.environ.get("OSYR_SYSTEM_LOCKED") == "1":
        # A whole system to administer: its settings are closed to a normal user, as on a real
        # one; the sudo double opens them while its command runs (tests/doubles/admin.py)
        os.system("chmod -R a-w /etc 2>/dev/null")
    before = photo()
    t0 = time.time()
    finished, terminal, asked = converse(variant["turns"], float(variant.get("timeout", 600)), password,
                                         variant.get("setup", {}).get("page_answer", "yes"))
    result = {"id": variant["id"], "finished": finished, "seconds": round(time.time() - t0, 1), "asked": asked,
              "page_asked": list(PAGE_ASKED),
              "messages": conversation(), "before": before, "terminal": terminal[-6000:]}
    # The conversation is saved before the second photograph: if that one raises, the messages are not lost, and the
    # row is an ERROR that names the photograph (verify.py), never a pass or a fail of the model (12 Dec 2026)
    write_result(share, result)
    try:
        result["after"] = photo()
    except Exception as e:
        result["after"] = {}
        result["after_error"] = f"{type(e).__name__}: {e}"[:500]
    write_result(share, result)
    for site in SITE:
        site.stop()
    stop_fox()
    stop_passwords()
    stop_meeting()
    for c in CALLS + CALL_SERVERS:
        c.stop()
    for c in CAMERAS:
        c.stop()
    while SCREEN_LOCKS:
        os.close(SCREEN_LOCKS.pop())


if __name__ == "__main__":
    main()
