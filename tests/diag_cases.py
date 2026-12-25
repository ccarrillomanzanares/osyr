#!/usr/bin/env python3
"""OSYR — what osyr-diag puts in the report, shows, asks and deletes (no root, no real receiver)

Usage: tests/diag_cases.py     prints the cases that fail; exit code 1 if any.
Two parts:
  - the logs: osyr-diag names the logs of ~/.local/state/osyr it sends and the ones it never
    sends. This test fails when the tree can write a log (a name in the code) that is in
    neither list, when shell.log could be sent, or when a pattern is used again;
  - the run: osyr-diag runs in a fake home with only a few basic programs on the PATH (none of
    the system's own: the commands it collects just fail), with its own temporary folder, against
    scripts/diag-server.py on a local port. A canary text in the logs that must not leave must never
    reach the bundle or the receiver; with no terminal and no --yes nothing is uploaded; with a terminal,
    n uploads nothing and y uploads; the bundle is gone afterwards, and kept only where it is on purpose.
"""
import base64
import hashlib
import http.client
import importlib.util
import io
import json
import threading
from http.server import ThreadingHTTPServer
import os
import pty
import re
import select
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import nolock  # noqa: E402  (the lock check is this suite's own)
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
DIAG = os.path.join(OVERLAY, "usr", "bin", "osyr-diag")
SERVER = os.path.join(ROOT, "scripts", "diag-server.py")
TMP = tempfile.mkdtemp(prefix="osyr-diag-test-")
HOME = os.path.join(TMP, "home")
BUNDLES = os.path.join(TMP, "tmp")          # where the script puts its work and the bundle
RECEIVED = os.path.join(TMP, "received")
STATE = os.path.join(HOME, ".local", "state", "osyr")
TOKEN = "t" * 32
CANARY = "CANARY-PRIVATE-9f3a"
# what a failed tool's error can hold: a folder, an address, a mail address (none may reach the report)
CHATLOG_ERROR = ("cannot open /home/carol/CANARYDIR-5b2/taxes.txt: see https://canary-host-5b2.example/x?t=1 "
                 "or write to carol.canary5b2@example.org (EXIT_2)")
# Programs the collection needs on its PATH; the system's own tools are left out on purpose
BASIC = "sh hostname date mktemp mkdir timeout cp rm ls head find sort stat tar gzip du cut grep sed wc cat tail env uname curl python3 tr sleep id pgrep"
bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}", file=sys.__stdout__)


# --- the lists in the code --------------------------------------------------------------------

def lists():
    src = open(DIAG).read()
    out = {}
    for var in ("SENT_LOGS", "NEVER_SENT_LOGS"):
        m = re.search(rf'^{var}="([^"]*)"', src, re.M)
        out[var] = m.group(1).split() if m else None
    return src, out["SENT_LOGS"], out["NEVER_SENT_LOGS"]


ATTRIBUTE_STEMS = {"self", "cls"}   # self.log is a Python attribute, not a file


def log_names_in_text(text):
    """The names ending in .log in a text, without the attribute `self.log` (or `cls.log`)."""
    return [m.group(1) for m in re.finditer(r"(?<![\w.-])([\w-]+\.log)\b", text)
            if m.group(1)[:-4] not in ATTRIBUTE_STEMS]


def log_names_in_tree():
    """Every name ending in .log that a file of the image writes or reads, with where it is."""
    found = {}
    for base, _, files in os.walk(OVERLAY):
        for f in files:
            path = os.path.join(base, f)
            if os.path.islink(path) or path == DIAG:
                continue
            try:
                text = open(path, encoding="utf-8").read()
            except (OSError, UnicodeDecodeError):
                continue
            for name in log_names_in_text(text):
                found.setdefault(name, os.path.relpath(path, OVERLAY))
    return found


def logs_cases():
    check("scanner-skips-attribute", log_names_in_text('self.log("ask"); self.log = log') == [],
          log_names_in_text('self.log("ask"); self.log = log'))
    check("scanner-sees-name", log_names_in_text('open("x.log"); f = state + "/y-z.log"; self.log("a")') == ["x.log", "y-z.log"],
          log_names_in_text('open("x.log"); f = state + "/y-z.log"; self.log("a")'))
    src, sent, never = lists()
    check("lists-exist", sent and never, "SENT_LOGS and NEVER_SENT_LOGS must be in osyr-diag")
    if not (sent and never):
        return
    code = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("#"))
    check("no-log-pattern", not re.search(r"\*\.log", code), "osyr-diag copies logs by a pattern")
    check("lists-disjoint", not set(sent) & set(never), sorted(set(sent) & set(never)))
    check("shell-log-never-sent", {"shell.log", "shell.log.old"} <= set(never) and
          not {"shell.log", "shell.log.old"} & set(sent), "shell.log must be in the never-sent list only")
    decided = {n[:-4] if n.endswith(".old") else n for n in sent + never}
    for name, where in sorted(log_names_in_tree().items()):
        check(f"log-decided {name}", name in decided,
              f"{where} names {name}: put it in SENT_LOGS or NEVER_SENT_LOGS of osyr-diag "
              f"(and a name with .old as well, if the log rotates)")
    # A name built in code ('.log' on its own) cannot be seen above: it needs a look by a person
    known = {"usr/lib/osyr/osyr/files.py",   # the list of text file extensions
             "usr/lib/falken/apps/weather/weather_net.py",   # Weather and Maps: log + ".log" (weather, maps: both in NEVER_SENT_LOGS)
             "usr/lib/osyr/osyr/appsdiag.py",   # places_steps / news_steps: the log name given by the caller
             "usr/lib/osyr/osyr/schedule.py"}   # ~/.local/share/osyr/schedule/<name>.log: a run's own output, outside the state folder osyr-diag reads; never sent
    for base, _, files in os.walk(OVERLAY):
        for f in files:
            path = os.path.join(base, f)
            rel = os.path.relpath(path, OVERLAY)
            if os.path.islink(path) or path == DIAG or rel in known:
                continue
            try:
                text = open(path, encoding="utf-8").read()
            except (OSError, UnicodeDecodeError):
                continue
            check(f"log-name-built-in-code {rel}", not re.search(r"""["'}]\.log["']""", text),
                  "a log name built from pieces: list it in osyr-diag and add this file to `known` here")


# --- running it -------------------------------------------------------------------------------

def make_world():
    for d in (HOME, BUNDLES, RECEIVED, STATE, os.path.join(TMP, "bin")):
        os.makedirs(d, exist_ok=True)
    for t in BASIC.split():
        p = shutil.which(t)
        if p:
            os.symlink(p, os.path.join(TMP, "bin", t))
    nolock.pgrep_stand_in(os.path.join(TMP, "bin"))   # (the desktops are not offered behind a lock: not the machine's)
    # a talk mode running: its nodes are in the graph (the report must not start a second canceller)
    fake = os.path.join(TMP, "bin", "pw-cli")
    with open(fake, "w") as f:
        f.write('#!/bin/sh\necho \'node.name = "osyr-talk-sink"\'\n')
    os.chmod(fake, 0o755)
    src, sent, never = lists()
    for n in (sent or []) + (never or []) + ["unknown.log", "unknown.log.old"]:
        with open(os.path.join(STATE, n), "w") as f:
            f.write(f"{n}\n" + (CANARY if n not in (sent or []) else "fine") + "\n")
    with open(os.path.join(STATE, "notes.txt"), "w") as f:
        f.write(CANARY + "\n")
    with open(os.path.join(STATE, "chat.log"), "a") as f:   # (a talk event, as osyr-chat writes it)
        f.write('{"t": "2026-12-07T10:00:00", "event": "talk", "step": "stt-server", "ok": false, "error": "TALK-MARK"}\n')
    # a failed tool's error, written by the real osyr-chat dbg, with a path, a URL and a mail address in it
    code = ("import importlib.machinery as m, importlib.util as u, sys\n"
            f"sys.path.insert(0, {os.path.join(OVERLAY, 'usr', 'lib', 'osyr')!r})\n"
            f"l = m.SourceFileLoader('c', {os.path.join(OVERLAY, 'usr', 'bin', 'osyr-chat')!r})\n"
            "c = u.module_from_spec(u.spec_from_loader('c', l)); l.exec_module(c)\n"
            f"c.dbg('tool', tool='osyr', ok=False, code='FILE_NOT_FOUND', error={CHATLOG_ERROR!r})\n")
    subprocess.run([sys.executable, "-I", "-c", code], env=dict(os.environ, XDG_STATE_HOME=os.path.dirname(STATE), HOME=HOME),
                   capture_output=True)
    with open(os.path.join(TMP, "token"), "w") as f:
        f.write(TOKEN + "\n")
    plant_apps()


# --- what the Falken applications hold: a canary everywhere, and known counts ------------------

FAKE_APP = """import sys
from falken.app import App
from falken.result import ok
app = App(sys.argv[1], "0.3.1")
@app.capability(risk="read", description="how it is")
def status():
    return ok({})
@app.capability(risk="read", description="another")
def other():
    return ok({})
app.run()
"""
BROKEN_APP = """def load():
    raise RuntimeError("could not open /home/someone/Notes/%s.md")
load()
""" % CANARY


def write(path, text, mode="w"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode) as f:
        f.write(text)


def plant_apps():
    # notes: 2, one in the trash; the titles and the text are the canary
    write(os.path.join(HOME, "Notes", f"{CANARY}.md"), f"# {CANARY}\n{CANARY}\n")
    write(os.path.join(HOME, "Notes", "shopping.md"), f"# list\n- {CANARY}\n")
    write(os.path.join(HOME, "Notes", ".trash", "old.md"), CANARY)
    write(os.path.join(HOME, "Notes", ".versions", "x", "1.md"), CANARY)
    # agenda: 3 events
    ev = f"BEGIN:VEVENT\nSUMMARY:{CANARY}\nLOCATION:{CANARY}\nEND:VEVENT\n"
    write(os.path.join(HOME, "Calendar", "agenda.ics"), "BEGIN:VCALENDAR\n" + ev * 3 + "END:VCALENDAR\n")
    # music: 2 songs (and a text file that is not one), 1 playlist
    write(os.path.join(HOME, "Music", "Band", f"{CANARY}.mp3"), "x")
    write(os.path.join(HOME, "Music", "b.flac"), "x")
    write(os.path.join(HOME, "Music", "lyrics.txt"), CANARY)
    write(os.path.join(HOME, "Music", "Playlists", f"{CANARY}.m3u8"), f"#EXTM3U\n{CANARY}.mp3\n")
    # photos: 2, 1 album
    write(os.path.join(HOME, "Pictures", "Trip", f"{CANARY}.jpg"), "x")
    write(os.path.join(HOME, "Pictures", "a.png"), "x")
    write(os.path.join(HOME, "Pictures", "Albums", f"{CANARY}.m3u8"), f"#EXTM3U\n#PLAYLIST:{CANARY}\n")
    # office files: 2 documents, 1 sheet, 1 slide deck
    for n in (f"{CANARY}.odt", "b.docx", f"{CANARY}.ods", "talk.pptx"):
        write(os.path.join(HOME, "Documents", n), CANARY)
    # mail: an account (address and server are the canary), a mail; the browser's history and cookies
    write(os.path.join(HOME, ".config", "osyr", "mail", "account.json"),
          json.dumps({"address": f"{CANARY}@example.org", "imap": f"imap.{CANARY}.example"}))
    write(os.path.join(HOME, "Mail", "INBOX", "1.eml"), f"From: {CANARY}@example.org\n\n{CANARY}\n")
    write(os.path.join(HOME, ".local", "share", "falken", "browser", "History"), f"https://{CANARY}.example/\n")
    write(os.path.join(HOME, ".local", "share", "falken", "browser", "Cookies"), CANARY)
    os.makedirs(os.path.join(TMP, "run", "falken", "browser"), mode=0o700)
    # one open page: a socket in the folder (os.DirEntry has no is_socket; that used to crash the summary)
    page = socket.socket(socket.AF_UNIX)
    page.bind(os.path.join(TMP, "run", "falken", "browser", "p1.sock"))
    SOCKETS.append(page)
    # the Falken host's own log: arguments and the person's words in it
    audit = [{"ts": "2026-12-07T10:00:00+0100", "id": "ab12cd34", "event": "call", "app": "notes", "capability": "add",
              "risk": "create", "args": {"note": CANARY, "text": {"cut": CANARY, "chars": 40}}, "request": CANARY,
              "session": f"{CANARY}.json", "confirmed": False, "result": {"ok": True, "code": "OK"}, "verified": True},
             {"ts": "2026-12-07T10:01:00+0100", "event": "confirmation_requested", "app": "notes", "capability": CANARY,
              "risk": "delete", "args": {"note": CANARY}, "request": CANARY}]
    write(os.path.join(HOME, ".local", "share", "falken", "audit.jsonl"), "".join(json.dumps(a) + "\n" for a in audit))
    # applications the person installed (the user's folder of manifests): three that start, one that crashes
    apps = os.path.join(HOME, ".local", "share", "falken", "apps")
    write(os.path.join(apps, "fake_app.py"), FAKE_APP)
    # mail, browser and the office apps are the system's since they were merged (a user manifest of the same name
    # is shadowed); "extra" stands for one the person installed
    for name in ("mail", "browser", "documents", "sheets", "slides", "extra"):
        write(os.path.join(apps, f"{name}.json"),
              json.dumps({"name": name, "command": ["python3", "{dir}/fake_app.py", name]}))
    write(os.path.join(HOME, f"{CANARY}-code", "broken_app.py"), BROKEN_APP)
    write(os.path.join(apps, "broken.json"),
          json.dumps({"name": "broken", "command": ["python3", os.path.join(HOME, f"{CANARY}-code", "broken_app.py")]}))
    # the assistant's calls, written the way osyr-chat writes them
    sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
    from osyr import appsdiag
    keep = os.environ.get("XDG_STATE_HOME")
    os.environ["XDG_STATE_HOME"] = os.path.join(HOME, ".local", "state")
    try:
        os.remove(os.path.join(STATE, "apps.log"))
        appsdiag.record("notes", "add", "OK", 1.234, known={"add", "get"})
        appsdiag.record("notes", CANARY.lower().replace("-", "_"), "USAGE", 0.1, known={"add", "get"})
        appsdiag.record("notes", "get", CANARY, 0.2, known={"add", "get"})
        appsdiag.record(CANARY, "add", "OK", 0.1)
        crash = ("Traceback (most recent call last):\n"
                 f'  File "/home/someone/{CANARY}/notes_app.py", line 120, in add\n    write({CANARY!r})\n'
                 f"OSError: [Errno 13] Permission denied: '/home/someone/Notes/{CANARY}.md'\n")
        appsdiag.record("notes", "add", "APP_ERROR", 0.5, stderr=crash, known={"add", "get"})
        # a call that waited for the person's answer: the program's time and the wait apart (8 Dec 2026 report)
        appsdiag.record("agenda", "add", "OK", 0.9, known={"add"}, waited=4198.25)
    finally:
        if keep is None:
            os.environ.pop("XDG_STATE_HOME")
        else:
            os.environ["XDG_STATE_HOME"] = keep


def apps_cases():
    """The apps/ section: counts right, checks right, no content anywhere."""
    clean_bundles()
    rc, out = run(["--local", "--message", "apps"], conf("none.conf", ""),
                  extra={"XDG_RUNTIME_DIR": os.path.join(TMP, "run")})
    tars = [f for f in leftovers() if f.endswith(".tar.gz")]
    check("apps-run", rc == 0 and len(tars) == 1, f"{rc} {out[-300:]}")
    if not tars:
        return
    path = os.path.join(BUNDLES, tars[0])
    names = members(path)
    check("apps-files", {"apps/summary.txt", "apps/errors.txt", "apps/host-log.txt", "apps.log"} <= set(names), names)
    check("apps-no-canary", CANARY.encode() not in whole_text(path), "content of an application reached the bundle")
    with tarfile.open(path) as t:
        text = {m.name.split("/", 1)[1]: t.extractfile(m).read().decode() for m in t.getmembers() if m.isfile()}
    summary = text.get("apps/summary.txt", "")
    for want in ("falken: falken ", "[notes] (system)", "notes: 2", "in_trash: 1", "[agenda] (system)", "events: 3",
                 "songs: 2", "playlists: 1", "photos: 2", "albums: 1", "[mail]", "[extra] (user)", "account_configured: yes",
                 "extension_socket_folder: present", "open_pages: 1", "document_files: 2", "sheet_files: 1",
                 "slide_files: 1", "convert_command: no", "converter_image: unknown (no podman)",
                 "starts: yes, 2 capabilities, version 0.3.1", "[broken] (user)", "starts: NO"):
        check(f"apps-summary {want}", want in summary, summary[-1500:])
    check("apps-notes-start", re.search(r"\[notes\] \(system\)\n  starts: yes, \d+ capabilities", summary), summary[:800])
    check("apps-calls-counted", "assistant calls (14 days): 4, not OK: 3" in summary
          and "add: 2 call(s)" in summary and "APP_ERROR x1" in summary, summary)
    errors = text.get("apps/errors.txt", "")
    check("apps-error-where", "broken at start:" in errors and "broken_app.py:2 load" in errors
          and "RuntimeError" in errors, errors)
    check("apps-error-crash-in-call", "notes_app.py:120 add ; OSError" in errors, errors)
    check("apps-error-no-paths", "/home" not in errors and "someone" not in errors and "Permission" not in errors, errors)
    host = text.get("apps/host-log.txt", "")
    check("apps-host-log", "notes.add  call  OK  (verify" not in host and "notes.add  call  OK" in host
          and "notes.?  confirmation_requested" in host and "ab12cd34" not in host, host)
    log = [json.loads(ln) for ln in text.get("apps.log", "").splitlines() if ln.startswith("{")]
    check("apps-log-fields", log and all(set(e) <= {"t", "app", "capability", "code", "seconds", "waited", "trace"}
                                         for e in log), log)
    check("apps-log-no-arguments", [e["capability"] for e in log] == ["add", "?", "get", "add", "add"]
          and [e["code"] for e in log] == ["OK", "USAGE", "?", "APP_ERROR", "OK"] and log[0]["seconds"] == 1.23
          and "waited" not in log[0] and log[-1]["waited"] == 4198.2, log)
    check("apps-summary-wait-apart", "add: 1 call(s), slowest 0.9 s (plus up to 4198 s outside the program" in summary,
          summary)
    check("apps-summary-converter-says-what-needs-it", "sheets and slides made here need none for a PDF" in summary,
          summary)
    clean_bundles()


RUN_CLI = """import sys
sys.path.insert(0, sys.argv[1])
from osyr import cli, doc
if sys.argv[2] == "crash":
    def boom(args):
        raise ConnectionResetError(104, "reset by /home/someone/" + sys.argv[3] + "/x.md")
    doc.doc = boom
if sys.argv[2] == "filecrash":
    def boom(args):
        raise PermissionError(13, "Permission denied", "/home/someone/" + sys.argv[3] + "/x.md")
    doc.doc = boom
sys.exit(cli.main(["doc", sys.argv[3], "--json"]))
"""


def traces_cases():
    """Every tool leaves a trace (osyr/trace.py): an osyr command that fails and one that crashes, run the way the
    image runs them, reach the report in tools.log with their words, code and where they crashed, and none of what
    they were given; the errors Falken's windows, link and engine wrote reach it only as the shape of a traceback."""
    clean_bundles()
    lib = os.path.join(OVERLAY, "usr", "lib", "osyr")
    env = dict(env_for("none.conf"), XDG_STATE_HOME=os.path.join(HOME, ".local", "state"), PATH=os.environ["PATH"])
    os.remove(os.path.join(STATE, "tools.log"))
    # A command that fails: no help page about the canary
    subprocess.run([sys.executable, "-I", "-c", RUN_CLI, lib, "fail", CANARY], env=env, capture_output=True, timeout=60)
    sys.path.insert(0, lib)
    from osyr import trace
    keep = os.environ.get("XDG_STATE_HOME")
    os.environ["XDG_STATE_HOME"] = os.path.join(HOME, ".local", "state")
    try:
        try:
            open(f"/nonexistent/{CANARY}/notes.md")
        except OSError as e:
            trace.record("box install", "crash", "INTERNAL_ERROR", 2.5, trace.crash(e))
        trace.record("voice stop", "fail", "RECORDER_DIED", 0.4,
                     f"heard https://{CANARY}.example/ and {CANARY}@mail.example in /home/someone/{CANARY}/secret.txt")
        trace.record(f"browser open https://{CANARY}.example/", "fail", CANARY, 0.1)
    finally:
        if keep is None:
            os.environ.pop("XDG_STATE_HOME")
        else:
            os.environ["XDG_STATE_HOME"] = keep
    # What Falken's programs wrote on stderr, and its browser link's events
    fstate = os.path.join(HOME, ".local", "state", "falken")
    write(os.path.join(fstate, "views.err"),
          "2026-12-07T10:00:00 falken.view crashed\nTraceback (most recent call last):\n"
          f'  File "/home/someone/{CANARY}/view.py", line 77, in draw\n    show({CANARY!r})\n'
          f"ValueError: {CANARY}\n")
    write(os.path.join(fstate, "browser-engine.err"), f"WebKit: could not load https://{CANARY}.example/\n")
    # The tab bar's own log: its fixed sentences pass; what the programs it starts wrote on the same file never does
    write(os.path.join(fstate, "browser-bar.err"),
          "falken-tabbar: 2026-12-19T09:00:00 the bar started\n"
          "falken-tabbar: 2026-12-19T09:00:05 one tab on show: sway refused a step\n"
          "falken-tabbar: 2026-12-19T09:00:06 --send left: sway did not change the tab\n"
          "falken-tabbar: 2026-12-19T09:01:00 the bar ended (exit 1): started again\n"
          "falken-tabbar: 2026-12-19T09:01:01 poll: Interrupted system call\n"
          f"falken-tabs: 2026-12-19T09:02:00 {1} slots of strip.json left out for https://{CANARY}.example/\n"
          "Traceback (most recent call last):\n"
          f'  File "/home/someone/{CANARY}/strip.py", line 9, in main\n'
          f"KeyError: {CANARY}\n"
          f"falken-tabbar: 2026-12-19T09:03:00 the bar started {CANARY}\n")
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    write(os.path.join(fstate, "browser-link.log"),
          json.dumps({"t": now, "event": "page_refused", "why": "no_hello"}) + "\n" +
          json.dumps({"t": now, "event": "page_linked"}) + "\n" +
          json.dumps({"t": now, "event": CANARY, "why": CANARY}) + "\n")
    write(os.path.join(fstate, "office.log"),
          json.dumps({"t": now, "pid": 7, "event": "ok", "step": "chart_png", "kind": "bar", "app": "slides",
                      "bytes": 2048, "s": 0.04}) + "\n" +
          json.dumps({"t": now, "event": "fallback", "step": "pdftoppm", "why": "exit_3"}) + "\n" +
          json.dumps({"t": now, "event": "trim", "step": "slide_text", "chars": 100000, "points": 3}) + "\n" +
          json.dumps({"t": now, "event": "fallback", "step": "libreoffice", "why": "picture", "pictures_lost": 1})
          + "\n" +
          json.dumps({"t": now, "event": "fail", "step": CANARY, "kind": CANARY, "error": f"{CANARY} said no",
                      "title": CANARY}) + "\n")
    write(os.path.join(fstate, "browser-download.log"),
          json.dumps({"t": now, "event": "done", "code": "OK", "s": 0.4, "kb": 12, "status": 200, "kind": "pdf"}) + "\n" +
          json.dumps({"t": now, "event": "refused", "code": "TOO_BIG", "s": 0.1}) + "\n" +
          json.dumps({"t": now, "event": "failed", "code": CANARY, "kind": CANARY, "url": f"https://{CANARY}.example/",
                      "name": CANARY}) + "\n")
    rc, out = run(["--local", "--message", "traces"], conf("none.conf", ""))
    tars = [f for f in leftovers() if f.endswith(".tar.gz")]
    check("traces-run", rc == 0 and len(tars) == 1, f"{rc} {out[-300:]}")
    if not tars:
        return
    path = os.path.join(BUNDLES, tars[0])
    check("traces-no-canary", CANARY.encode() not in whole_text(path), "something given to a tool reached the bundle")
    with tarfile.open(path) as t:
        text = {m.name.split("/", 1)[1]: t.extractfile(m).read().decode() for m in t.getmembers() if m.isfile()}
    log = [json.loads(ln) for ln in text.get("tools.log", "").splitlines() if ln.startswith("{")]
    check("traces-fields", log and all(set(e) <= {"t", "tool", "event", "code", "seconds", "detail"} for e in log), log)
    failed = [e for e in log if e.get("tool") == "doc"]
    check("traces-failing-command", failed and failed[0]["event"] == "fail" and failed[0]["code"] == "DOC_MISSING", log)
    crashed = [e for e in log if e.get("tool") == "box install"]
    check("traces-crash-where", crashed and crashed[0]["event"] == "crash"
          and re.fullmatch(r"diag_cases\.py:\d+ traces_cases ; FileNotFoundError", crashed[0].get("detail", "")), crashed)
    voice = [e for e in log if e.get("tool") == "voice stop"]
    check("traces-detail-scrubbed", voice and voice[0]["code"] == "RECORDER_DIED"
          and "<url>" in voice[0]["detail"] and "<address>" in voice[0]["detail"]
          and "secret.txt" in voice[0]["detail"] and "/home" not in voice[0]["detail"], voice)
    check("traces-bad-words-out", any(e["tool"] == "?" and e["code"] == "?" for e in log), log)
    errors = text.get("apps/errors.txt", "")
    check("traces-falken-view", "views: view.py:77 draw ; ValueError" in errors, errors)
    check("traces-falken-engine", "browser-engine: 1 line(s) of error output" in errors, errors)
    bar = text.get("apps/browser-bar.txt", "")
    check("traces-browser-bar", "2026-12-19T09:00:00 the bar started" in bar
          and "one tab on show: sway refused a step" in bar and "--send left: sway did not change the tab" in bar
          and "the bar ended (exit 1): started again" in bar and "poll: Interrupted system call" in bar
          and "5 other line(s)" in bar and "falken-tabs:" not in bar and "Traceback" not in bar, bar)
    check("traces-browser-bar-no-canary", CANARY not in bar and "strip.json" not in bar, bar)
    link = text.get("apps/browser-link.txt", "")
    check("traces-browser-link", "page_refused (no_hello): 1" in link and "page_linked: 1" in link, link)
    dls = text.get("apps/browser-downloads.txt", "")
    check("traces-browser-download", "done OK s=0.4 kb=12 status=200 kind=pdf" in dls and "refused TOO_BIG s=0.1" in dls
          and "failed ?" in dls and "browser-download.log" not in text, dls)
    office = text.get("apps/office-steps.txt", "")
    check("traces-office", "ok chart_png kind=bar app=slides s=0.04 bytes=2048" in office
          and "fallback pdftoppm why=exit_3" in office and "fail ? kind=? error=?" in office
          and "trim slide_text chars=100000 points=3" in office
          and "fallback libreoffice why=picture pictures_lost=1" in office, office)
    clean_bundles()
    # A crash inside a command: the CLI's own trace says where (the frames), never the message
    os.remove(os.path.join(STATE, "tools.log"))
    p = subprocess.run([sys.executable, "-I", "-c", RUN_CLI, lib, "crash", CANARY], env=env, capture_output=True,
                       text=True, timeout=60)
    try:
        with open(os.path.join(STATE, "tools.log")) as f:
            log = [json.loads(ln) for ln in f]
    except OSError:
        log = []
    check("traces-cli-crash", log and log[-1]["tool"] == "doc" and log[-1]["event"] == "crash"
          and log[-1]["code"] == "INTERNAL_ERROR" and "cli.py:" in log[-1]["detail"]
          and log[-1]["detail"].endswith("; ConnectionResetError") and CANARY not in json.dumps(log)
          and '"INTERNAL_ERROR"' in p.stdout, (log, p.stdout[-300:], p.stderr[-300:]))
    # A file error that falls through a command: the plain FILE_ERROR answer names the file (the person's own), but
    # tools.log only says where it crashed, never the path (review of 22 Dec 2026)
    os.remove(os.path.join(STATE, "tools.log"))
    p = subprocess.run([sys.executable, "-I", "-c", RUN_CLI, lib, "filecrash", CANARY], env=env, capture_output=True,
                       text=True, timeout=60)
    try:
        with open(os.path.join(STATE, "tools.log")) as f:
            raw = f.read()
        log = [json.loads(ln) for ln in raw.splitlines()]
    except OSError:
        raw, log = "", []
    check("traces-cli-file-error-crash", log and log[-1]["tool"] == "doc" and log[-1]["event"] == "crash"
          and log[-1]["code"] == "FILE_ERROR" and log[-1]["detail"].endswith("; PermissionError")
          and CANARY not in raw and "/home/someone" not in raw and '"FILE_ERROR"' in p.stdout and CANARY in p.stdout,
          (log, p.stdout[-300:], p.stderr[-300:]))


def shots_cases():
    """A picture of the screen now (a fake grim), and the recent screenshots picked by number."""
    grim = os.path.join(TMP, "bin", "grim")
    write(grim, "#!/bin/sh\nprintf 'PNG-NOW' > \"$1\"\n")
    os.chmod(grim, 0o755)
    shots = os.path.join(HOME, "Pictures", "Screenshots")
    now = time.time()
    for i, n in enumerate(("osyr-3.png", "osyr-2.png", "osyr-1.png")):   # osyr-1 is the newest
        write(os.path.join(shots, n), f"PNG-{n}")
        os.utime(os.path.join(shots, n), (now - 300 + i * 100, now - 300 + i * 100))
    g = {"WAYLAND_DISPLAY": "wayland-test"}

    def bundle():
        tars = [f for f in leftovers() if f.endswith(".tar.gz")]
        return members(os.path.join(BUNDLES, tars[0])) if len(tars) == 1 else None

    # --shot-now: taken without asking, even with no terminal; the countdown is said
    clean_bundles()
    rc, out = run(["--local", "--shot-now"], conf("none.conf", ""), extra=g)
    got = bundle()
    check("shot-now-taken", rc == 0 and got and "screenshots/screen-now.png" in got
          and not any(n.startswith("screenshots/osyr-") for n in got), f"{rc} {got} {out[-300:]}")
    check("shot-now-countdown", "in 3 s" in out, out[-400:])
    # no grim that works: said, and the report goes on without it
    clean_bundles()
    write(grim, "#!/bin/sh\nexit 1\n")
    rc, out = run(["--local", "--shot-now"], conf("none.conf", ""), extra=g)
    got = bundle()
    check("shot-now-failed", rc == 0 and got is not None and not any(n.startswith("screenshots/") for n in got)
          and "could not take" in out, f"{rc} {got} {out[-300:]}")
    write(grim, "#!/bin/sh\nprintf 'PNG-NOW' > \"$1\"\n")
    # on a terminal: yes to the picture now, and screenshots 1 and 3 of the recent ones
    clean_bundles()
    rc, out = run_dialog(["--local", "--quick", "--no-chats"], conf("none.conf", ""),
                         [("Take a screenshot of the screen now?", "y"), ("Enter for none", "1 3")], extra=g)
    got = bundle()
    check("shots-picked", rc == 0 and got and sorted(n for n in got if n.startswith("screenshots/")) ==
          ["screenshots/osyr-1.png", "screenshots/osyr-3.png", "screenshots/screen-now.png"], f"{rc} {got} {out[-500:]}")
    check("shots-listed-numbered", "1) " in out and "osyr-1.png" in out and "3) " in out, out[-600:])
    # no to the picture, Enter for the recent ones: nothing
    clean_bundles()
    rc, out = run_dialog(["--local", "--quick", "--no-chats"], conf("none.conf", ""),
                         [("Take a screenshot of the screen now?", "n"), ("Enter for none", "")], extra=g)
    got = bundle()
    check("shots-none", rc == 0 and got is not None and not any(n.startswith("screenshots/") for n in got),
          f"{rc} {got} {out[-300:]}")
    # outside the graphical session the picture now is not offered; 'a' takes them all; too big is left out
    clean_bundles()
    write(os.path.join(shots, "osyr-2.png"), "x" * (4 * 1024 * 1024 + 1))
    rc, out = run_dialog(["--local", "--quick", "--no-chats"], conf("none.conf", ""), [("Enter for none", "a")])
    got = bundle()
    check("shots-no-session-no-question", "Take a screenshot" not in out, out[-500:])
    check("shots-all-but-too-big", rc == 0 and got and sorted(n for n in got if n.startswith("screenshots/")) ==
          ["screenshots/osyr-1.png", "screenshots/osyr-3.png"] and "larger than 4 MB" in out, f"{rc} {got} {out[-500:]}")
    # --no-screenshots: nothing asked, nothing taken
    clean_bundles()
    rc, out = run_dialog(["--local", "--quick", "--no-chats", "--no-screenshots"], conf("none.conf", ""), [], extra=g)
    got = bundle()
    check("no-screenshots-no-questions", rc == 0 and "Take a screenshot" not in out and "Enter for none" not in out
          and got is not None and not any(n.startswith("screenshots/") for n in got), f"{rc} {got} {out[-300:]}")
    # the upload list shows the picture before anything is sent
    clean_bundles()
    rx = Receiver()
    try:
        rc, out = run_dialog(["--quick", "--no-chats", "--shot-now", "--no-screenshots"], conf("up.conf", rx.url()),
                             [("Send this report? [y/N]", "n")], extra=g)
        check("shot-now-listed-before-upload", "screenshots/screen-now.png" in out and not rx.uploads(), out[-500:])
    finally:
        rx.stop()
    clean_bundles()
    shutil.rmtree(shots)


# --- the desktops: a fake swaymsg that keeps a little state, and a grim that says what was in view -------------

SWAY_FAKE = r"""#!%(py)s
import json, sys
S, LOG = %(state)r, %(log)r
st = json.load(open(S))
args = sys.argv[1:]
open(LOG, "a").write(" ".join(args) + "\n")

def win(w):
    return {"id": w["id"], "type": "floating_con" if w.get("floating") else "con", "app_id": w["app"], "pid": w["pid"],
            "focused": st["focus"] == w["id"], "nodes": [], "floating_nodes": []}

def tree():
    outs = []
    for ws in [x["name"] for x in st["spaces"]] + ["__i3_scratch"]:
        ws_nodes = [win(w) for w in st["windows"] if w["ws"] == ws and not w.get("floating")]
        ws_float = [win(w) for w in st["windows"] if w["ws"] == ws and w.get("floating")]
        outs.append({"type": "workspace", "name": ws, "nodes": ws_nodes, "floating_nodes": ws_float})
    return {"type": "root", "nodes": [{"type": "output", "name": "X", "nodes": outs}]}

def save():
    json.dump(st, open(S, "w"))

if args[:2] == ["-t", "get_tree"]:
    print(json.dumps(tree()))
elif args[:2] == ["-t", "get_workspaces"]:
    print(json.dumps([{"name": x["name"], "focused": x["name"] == st["current"], "visible": x["name"] == st["current"]}
                      for x in st["spaces"]]))
elif args[0].startswith("[con_id="):
    i = int(args[0][8:-1]); w = next(x for x in st["windows"] if x["id"] == i); what = " ".join(args[1:])
    if what == "move scratchpad":
        w["ws"] = "__i3_scratch"; w["floating"] = True
    elif what == "scratchpad show":
        w["ws"] = st["current"]; w["floating"] = True; st["focus"] = i
    elif what == "floating disable":
        w["floating"] = False
    elif what == "focus":
        st["focus"] = i
    save()
elif args[0] == "workspace":
    name = args[1].strip('"')
    if name not in [x["name"] for x in st["spaces"]]:
        sys.exit(2)
    st["current"] = name; save()
else:
    sys.exit(2)
"""

GRIM_FAKE = r"""#!/bin/sh
printf 'PNG' > "$1"
printf 'grim at %%s own-at %%s\n' "$(python3 -I -c 'import json; s = json.load(open("%(state)s")); print(s["current"])')" \
    "$(python3 -I -c 'import json; s = json.load(open("%(state)s")); print([w["ws"] for w in s["windows"] if w["id"] == 99][0])')" >> "%(log)s"
"""


def desks_cases():
    """Every desktop that has windows, one by one: moved to, asked (default no), photographed only on yes, and back."""
    state, log = os.path.join(TMP, "sway-state.json"), os.path.join(TMP, "sway.log")
    sway = os.path.join(TMP, "bin", "swaymsg")
    grim = os.path.join(TMP, "bin", "grim")
    write(sway, SWAY_FAKE % {"py": sys.executable, "state": state, "log": log})
    write(grim, GRIM_FAKE % {"state": state, "log": log})
    os.chmod(sway, 0o755)
    os.chmod(grim, 0o755)
    g = {"WAYLAND_DISPLAY": "wayland-test", "SWAYSOCK": os.path.join(TMP, "sway.sock"), "OSYR_DIAG_PAUSE": "0"}

    def world(extra_windows=()):
        windows = [{"id": 10, "ws": "1", "app": "foot", "pid": 4001},
                   {"id": 20, "ws": "2", "app": "falken-browser", "pid": 4002},
                   {"id": 99, "ws": "1", "app": "foot", "pid": os.getpid()}] + list(extra_windows)
        with open(state, "w") as f:
            json.dump({"current": "1", "focus": 10,
                       "spaces": [{"name": "1"}, {"name": "2"}, {"name": "3"}, {"name": "4"}], "windows": windows}, f)
        write(log, "")

    def bundle():
        tars = [f for f in leftovers() if f.endswith(".tar.gz")]
        return members(os.path.join(BUNDLES, tars[0])) if len(tars) == 1 else None

    def after():
        s = json.load(open(state))
        return s, open(log).read()

    # three desktops with windows (1 chat, 2 browser, 3 the vault's window), one empty; the person says y, y, (3 not offered)
    world([{"id": 30, "ws": "3", "app": "falken-passwords", "pid": 4003}])
    clean_bundles()
    rc, out = run_dialog(["--local", "--quick", "--no-chats", "--shot-now"],
                         conf("none.conf", ""),
                         [("desktop 1 of 3", "y"), ("desktop 2 of 3", "y")], extra=g)
    got = bundle()
    s, lg = after()
    pics = sorted(n for n in (got or []) if n.startswith("screenshots/"))
    check("desks-yes-yes", rc == 0 and pics == ["screenshots/screen-desk-1.png", "screenshots/screen-desk-2.png"],
          f"{rc} {pics} {out[-700:]}")
    check("desks-vault-desktop-not-offered", "desktop 3 of 3 is not offered: a window of the password vault is open" in out
          and "desktop 3 of 3 (" not in out, out[-700:])
    check("desks-the-picture-is-of-that-desktop-without-the-report",
          lg.count("grim at 1 own-at __i3_scratch") == 1 and lg.count("grim at 2 own-at __i3_scratch") == 1
          and "grim at 3" not in lg and "workspace \"4\"" not in lg and "workspace \"3\"" not in lg, lg)
    check("desks-back-where-it-was", s["current"] == "1" and s["focus"] == 10
          and next(w for w in s["windows"] if w["id"] == 99)["ws"] == "1", s)
    check("desks-terminal-not-left-floating", next(w for w in s["windows"] if w["id"] == 99)["floating"] is False
          and "[con_id=99] floating disable" in lg, lg)
    check("desks-no-old-question", "Take a screenshot of the screen now?" not in out, out[-400:])

    # no to every desktop (Enter is no): no pictures, the way back is the same
    world()
    clean_bundles()
    rc, out = run_dialog(["--local", "--quick", "--no-chats", "--shot-now"], conf("none.conf", ""),
                         [("desktop 1 of 2", ""), ("desktop 2 of 2", "n"), ("Enter for none", "")], extra=g)
    got = bundle()
    s, lg = after()
    check("desks-no-no", rc == 0 and got is not None and not any(n.startswith("screenshots/") for n in got)
          and "grim" not in lg and "including" not in out, f"{rc} {got} {lg} {out[-500:]}")
    check("desks-no-back", s["current"] == "1" and s["focus"] == 10, s)

    # y only for the second desktop
    world()
    clean_bundles()
    rc, out = run_dialog(["--local", "--quick", "--no-chats", "--shot-now", "--no-screenshots"], conf("none.conf", ""),
                         [("desktop 1 of 2", "n"), ("desktop 2 of 2", "y")], extra=g)
    got = bundle()
    s, lg = after()
    check("desks-only-the-second", rc == 0 and [n for n in got if n.startswith("screenshots/")] == ["screenshots/screen-desk-2.png"]
          and lg.count("grim at 2 own-at __i3_scratch") == 1 and s["current"] == "1", f"{rc} {got} {lg}")

    # something that must not be photographed in view on the desktop asked for: the call's video window
    world([{"id": 40, "ws": "2", "app": "osyr-call-video", "pid": 4004}])
    clean_bundles()
    rc, out = run_dialog(["--local", "--quick", "--no-chats", "--shot-now", "--no-screenshots"], conf("none.conf", ""),
                         [("desktop 1 of 2", "y")], extra=g)
    got = bundle()
    check("desks-video-window-refused", "desktop 2 of 2 is not offered" in out and "grim at 2" not in after()[1]
          and [n for n in got if n.startswith("screenshots/")] == ["screenshots/screen-desk-1.png"], f"{rc} {got} {out[-500:]}")

    # a password filled in this session and the browser open: the desktop IS offered, with a reminder line
    rt = os.path.join(TMP, "run")
    os.makedirs(os.path.join(rt, "osyr", "passwords"), mode=0o700, exist_ok=True)
    write(os.path.join(rt, "osyr", "passwords", "filled"), "x\n")
    world()
    clean_bundles()
    rc, out = run_dialog(["--local", "--quick", "--no-chats", "--shot-now", "--no-screenshots"], conf("none.conf", ""),
                         [("desktop 1 of 2", "n"), ("desktop 2 of 2", "y")], extra=dict(g, XDG_RUNTIME_DIR=rt))
    got = bundle()
    check("desks-after-a-fill-still-offered", "is not offered" not in out and out.count("check that no password") == 2
          and [n for n in got if n.startswith("screenshots/")] == ["screenshots/screen-desk-2.png"], f"{rc} {got} {out[-600:]}")
    os.unlink(os.path.join(rt, "osyr", "passwords", "filled"))
    world()
    clean_bundles()
    rc, out = run_dialog(["--local", "--quick", "--no-chats", "--shot-now", "--no-screenshots"], conf("none.conf", ""),
                         [("desktop 1 of 2", "n"), ("desktop 2 of 2", "n")], extra=dict(g, XDG_RUNTIME_DIR=rt))
    check("desks-no-fill-no-reminder", "check that no password" not in out, out[-400:])
    # not a sway window (no SWAYSOCK): what it did before, one picture of the screen in view, no desktops moved
    world()
    clean_bundles()
    g2 = dict(g)
    g2.pop("SWAYSOCK")
    g2["SWAYSOCK"] = ""
    rc, out = run_dialog(["--local", "--quick", "--no-chats"], conf("none.conf", ""),
                         [("Take a screenshot of the screen now?", "y")], extra=g2)
    got = bundle()
    check("desks-without-sway-as-before", rc == 0 and "screenshots/screen-now.png" in (got or [])
          and "workspace" not in after()[1], f"{rc} {got} {out[-400:]}")
    clean_bundles()


def memory_cases():
    """The list of programs by memory: names only, counts and sizes; no command line; other people's added up."""
    clean_bundles()
    canary_arg = "CANARY-ARGV-77e1/home/carol/taxes.txt"
    p = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(60)", canary_arg],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(0.5)
        rc, out = run(["--local", "--message", "slow"], conf("none.conf", ""))
        tars = [f for f in leftovers() if f.endswith(".tar.gz")]
        text = ""
        if tars:
            with tarfile.open(os.path.join(BUNDLES, tars[0])) as t:
                for m in t.getmembers():
                    if m.name.endswith("/memory-by-program.txt"):
                        text = t.extractfile(m).read().decode()
        check("memory-list-present", "count" in text and "RAM MB" in text and "program" in text and
              "Not listed:" in text, text[-500:])
        check("memory-list-no-command-line", "CANARY-ARGV" not in text and "taxes" not in text
              and "time.sleep" not in text, [w for w in ("CANARY-ARGV", "taxes", "time.sleep") if w in text])
        check("memory-list-no-canary-anywhere", tars and b"CANARY-ARGV" not in whole_text(os.path.join(BUNDLES, tars[0])),
              "a command line reached the bundle")
    finally:
        p.terminate()
        p.wait()
    clean_bundles()
    # the module itself on a folder laid out like /proc
    sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
    from osyr import diagmem
    fake = os.path.join(TMP, "proc")
    os.makedirs(fake)

    def proc(pid, name, uid, rss=None, swap=0):
        os.makedirs(os.path.join(fake, str(pid)))
        lines = [f"Name:\t{name}", f"Uid:\t{uid}\t{uid}\t{uid}\t{uid}"]
        if rss is not None:
            lines += [f"VmRSS:\t{rss} kB", f"VmSwap:\t{swap} kB"]
        write(os.path.join(fake, str(pid), "status"), "\n".join(lines) + "\n")
        write(os.path.join(fake, str(pid), "cmdline"), f"{name}\0--secret={CANARY}\0")

    proc(1, "firefox", 1000, 2048, 512)
    proc(2, "firefox", 1000, 1024, 0)
    proc(3, "kthreadd", 0)                                   # a kernel thread: no VmRSS
    proc(4, "llama-server", 996, 4096)                       # a system account: listed
    proc(5, "tax-app", 1001, 300, 10)                        # another person: added up, never named
    proc(6, "we\x1b[31mird/name", 1000, 100)                # a name with odd characters
    os.makedirs(os.path.join(fake, "7"))                    # a process that could not be read
    for i in range(10, 40):
        proc(i, f"prog{i}", 1000, 10 + i)
    t = diagmem.text(fake, me=1000)
    check("memory-module-sums-a-name", "     2       3.0       0.5  firefox" in t, t)
    check("memory-module-system-listed", "llama-server" in t, t)
    check("memory-module-others-summed-not-named", "tax-app" not in t and "other people's programs, added up" in t, t)
    check("memory-module-top-25", len(re.findall(r"  prog\d+\n", t + "\n")) == 22 and "(8 more programs)" in t, t)
    check("memory-module-odd-name-cut", "\x1b" not in t and "we??31mird?na" in t, t)
    check("memory-module-not-listed-counts", "1 kernel thread(s)" in t and "1 process(es) that ended or could not be read" in t, t)
    check("memory-module-never-reads-cmdline", CANARY not in t, t)
    shutil.rmtree(fake)


def conf(name, url, token_file=None):
    path = os.path.join(TMP, name)
    with open(path, "w") as f:
        f.write(f'URL="{url}"\nTOKEN_FILE="{token_file or os.path.join(TMP, "token")}"\n')
    return path


def env_for(conf_path, extra=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "OSYR_", "FALKEN_", "WAYLAND_", "SWAYSOCK"))}
    env.update(HOME=HOME, PATH=os.path.join(TMP, "bin"), TMPDIR=BUNDLES, OSYR_DIAG_CONF=conf_path,
               LC_ALL="C", TERM="xterm")
    env.update(extra or {})
    return env


SOCKETS = []  # kept open while the tests run


class Receiver:
    def __init__(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        shutil.rmtree(RECEIVED, ignore_errors=True)
        self.proc = subprocess.Popen([sys.executable, "-B", SERVER, "--port", str(self.port), "--dir", RECEIVED,
                                      "--token-file", os.path.join(TMP, "token")],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 15
        while time.time() < end:
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=0.5).close()
                return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("the receiver did not start")

    def url(self):
        return f"http://127.0.0.1:{self.port}/osyr-diag/upload"

    def uploads(self):
        return sorted(f for f in os.listdir(RECEIVED) if f.endswith(".tar.gz")) if os.path.isdir(RECEIVED) else []

    def stop(self):
        self.proc.terminate()
        self.proc.wait()


def leftovers():
    return sorted(f for f in os.listdir(BUNDLES))


def clean_bundles():
    for f in os.listdir(BUNDLES):
        p = os.path.join(BUNDLES, f)
        shutil.rmtree(p) if os.path.isdir(p) else os.unlink(p)


def run(args, conf_path, stdin=subprocess.DEVNULL, extra=None):
    p = subprocess.run(["/bin/sh", DIAG, "--quick", "--no-screenshots", "--no-chats", *args], env=env_for(conf_path, extra),
                       stdin=stdin, capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


def run_on_terminal(args, conf_path, answer):
    """osyr-diag on a pseudo-terminal; types the answer when it asks. Returns (exit code, output)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execve("/bin/sh", ["/bin/sh", DIAG, "--quick", "--no-screenshots", "--no-chats", *args], env_for(conf_path))
    out, sent, end = b"", False, time.time() + 60
    while time.time() < end:
        if select.select([fd], [], [], 0.2)[0]:
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            out += data
        if not sent and b"[y/N] " in out:
            time.sleep(0.2)
            os.write(fd, answer.encode() + b"\r")
            sent = True
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status), out.decode(errors="replace")


def run_dialog(args, conf_path, answers, extra=None):
    """osyr-diag with exactly these arguments on a pseudo-terminal; answers: [(what it asks, what is
    typed)] in order. Returns (exit code, output)."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execve("/bin/sh", ["/bin/sh", DIAG, *args], env_for(conf_path, extra))
    out, k, seen, end = b"", 0, 0, time.time() + 90
    while time.time() < end:
        if select.select([fd], [], [], 0.2)[0]:
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            out += data
        if k < len(answers) and answers[k][0].encode() in out[seen:]:
            time.sleep(0.2)
            os.write(fd, answers[k][1].encode() + b"\r")
            seen = len(out)
            k += 1
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status), out.decode(errors="replace")


def members(path):
    with tarfile.open(path) as t:
        return [m.name.split("/", 1)[1] for m in t.getmembers() if m.isfile()]


def whole_text(path):
    out = b""
    with tarfile.open(path) as t:
        for m in t.getmembers():
            if m.isfile():
                out += t.extractfile(m).read()
    return out


def run_cases():
    src, sent, never = lists()
    if not (sent and never):
        return
    make_world()
    sent_names = set(sent)
    if os.environ.get("DIAG_CASES_ONLY") == "desks":    # (while working on these: only the desktops and the memory list)
        desks_cases()
        memory_cases()
        return

    # --- the bundle: only the closed list, nothing of the others, nothing private --------------
    clean_bundles()
    rc, out = run(["--local", "--message", "it breaks"], conf("none.conf", ""))
    tars = [f for f in leftovers() if f.endswith(".tar.gz")]
    check("local-keeps-the-bundle", rc == 0 and len(tars) == 1, f"{rc} {leftovers()} {out[-200:]}")
    if tars:
        path = os.path.join(BUNDLES, tars[0])
        names = members(path)
        check("local-sent-logs-present", sent_names <= set(names), sorted(sent_names - set(names)))
        check("local-no-shell-log", not any(n.startswith("shell.log") for n in names), names)
        check("local-no-unlisted-file", not any(n in ("unknown.log", "unknown.log.old", "notes.txt") for n in names), names)
        check("local-no-canary", CANARY.encode() not in whole_text(path), "private text reached the bundle")
        whole = whole_text(path)
        check("local-chatlog-error-scrubbed", all(w.encode() not in whole for w in
              ("CANARYDIR-5b2", "/home/carol", "canary-host-5b2", "canary5b2@")), "path, URL or mail address in the report")
        check("local-chatlog-error-kept-words", b"FILE_NOT_FOUND" in whole and b"taxes.txt" in whole and b"EXIT_2" in whole,
              "the code words are gone")
        check("local-description-in", "description.txt" in names, names)
        check("local-voice-section", "voice.txt" in names, names)
        voice_txt = next((t.extractfile(m).read().decode() for t in [tarfile.open(path)] for m in t.getmembers()
                      if m.name.endswith("/voice.txt")), "")
        check("local-voice-has-models-and-talk-events", "== speech models (image)" in voice_txt and
              "== piper voices" in voice_txt and "== asr-server --version" in voice_txt and "TALK-MARK" in voice_txt,
              voice_txt[-400:])
        check("local-voice-probe-skipped-when-talk-runs", "skipped: talk mode running" in voice_txt, voice_txt[-600:])
        check("local-private-mode", (os.stat(path).st_mode & 0o077) == 0, oct(os.stat(path).st_mode))
        check("local-says-where", path in out, out[-200:])
    clean_bundles()

    # --- upload with no terminal -------------------------------------------------------------
    rx = Receiver()
    try:
        rc, out = run([], conf("up.conf", rx.url()))
        check("no-terminal-no-yes-not-uploaded", rc != 0 and not rx.uploads() and "--yes" in out, f"{rc} {rx.uploads()} {out[-300:]}")
        check("no-terminal-no-yes-deleted", leftovers() == [], leftovers())
        check("no-terminal-shows-list", "chat.log" in out and "KB" in out, out[-300:])
        rc, out = run(["--yes"], conf("up.conf", rx.url()))
        got = rx.uploads()
        check("yes-uploads", rc == 0 and len(got) == 1, f"{rc} {got} {out[-300:]}")
        check("yes-deleted", leftovers() == [], leftovers())
        check("yes-listed-files", "chat.log" in out and "shell.log" not in out, out[-400:])
        if got:
            body = whole_text(os.path.join(RECEIVED, got[0]))
            names = members(os.path.join(RECEIVED, got[0]))
            check("yes-received-no-shell-log", not any(n.startswith("shell.log") for n in names) and
                  CANARY.encode() not in body, names)
    finally:
        rx.stop()
    clean_bundles()

    # --- upload with a terminal: n and y -----------------------------------------------------
    rx = Receiver()
    try:
        rc, out = run_on_terminal([], conf("up.conf", rx.url()), "n")
        check("terminal-n-not-uploaded", rc == 0 and not rx.uploads() and "chat.log" in out, f"{rc} {rx.uploads()} {out[-300:]}")
        check("terminal-n-deleted", leftovers() == [], leftovers())
        rc, out = run_on_terminal([], conf("up.conf", rx.url()), "")   # Enter alone is no
        check("terminal-enter-not-uploaded", rc == 0 and not rx.uploads(), f"{rc} {rx.uploads()}")
        rc, out = run_on_terminal([], conf("up.conf", rx.url()), "y")
        check("terminal-y-uploaded", rc == 0 and len(rx.uploads()) == 1, f"{rc} {rx.uploads()} {out[-300:]}")
        check("terminal-y-deleted", leftovers() == [], leftovers())
    finally:
        rx.stop()
    clean_bundles()

    # --- when the bundle stays: the upload fails, or none is configured (copy by hand) ---------
    rx = Receiver()
    try:
        wrong = os.path.join(TMP, "wrong-token")
        with open(wrong, "w") as f:
            f.write("w" * 32 + "\n")
        rc, out = run(["--yes"], conf("bad.conf", rx.url(), wrong))
        kept = [f for f in leftovers() if f.endswith(".tar.gz")]
        check("failed-upload-keeps-bundle", rc == 1 and len(kept) == 1 and not rx.uploads() and "by hand" in out,
              f"{rc} {leftovers()} {out[-300:]}")
    finally:
        rx.stop()
    clean_bundles()
    rc, out = run(["--yes"], conf("none.conf", ""))
    check("no-upload-configured-keeps-bundle", rc == 1 and len([f for f in leftovers() if f.endswith(".tar.gz")]) == 1
          and "by hand" in out, f"{rc} {leftovers()} {out[-300:]}")
    clean_bundles()

    # --- the options keep their meaning -------------------------------------------------------
    rc, out = run(["--bogus"], conf("none.conf", ""))
    check("unknown-option", rc == 2 and "usage:" in out, f"{rc} {out[-200:]}")

    apps_cases()
    traces_cases()
    shots_cases()
    desks_cases()
    memory_cases()
    check("nothing-left-at-the-end", leftovers() == [], leftovers())


# --- the receiver's own functions (scripts/diag-server.py loaded as a module, nothing listening) ----------

def load_receiver():
    spec = importlib.util.spec_from_file_location("diag_server_under_test", SERVER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def receiver_cases():
    r = load_receiver()

    # pairing: the limit counts a visitor, not a text
    r.hits.clear()
    refused = [r.limited(f"2001:db8:1:2:{i:x}::1", "guess") for i in range(100)]
    check("limit-ipv6-64-is-one", refused.count(False) == r.LIMITS["guess"][0] and refused[-1],
          f"{refused.count(False)} allowed")
    check("limit-other-64-is-another", not r.limited("2001:db8:1:3::1", "guess"))
    check("limit-v4-mapped-is-v4", r.bucket("::ffff:192.0.2.7") == "192.0.2.7" == r.bucket("192.0.2.7"))
    r.hits.clear()
    for _ in range(500):
        r.limited("192.0.2.9", "guess")
    check("limit-refused-not-stored", len(r.hits[("192.0.2.9", "guess")]) == r.LIMITS["guess"][0],
          len(r.hits[("192.0.2.9", "guess")]))

    # pairing: wrong codes from everybody together have a ceiling
    r.wrong_times.clear()
    check("wrong-codes-open", not r.wrong_codes_blocked())
    for _ in range(r.WRONG_MAX * 2):
        r.note_wrong_code()
    check("wrong-codes-ceiling", r.wrong_codes_blocked() and len(r.wrong_times) == r.WRONG_MAX, len(r.wrong_times))
    r.wrong_times[:] = [-1000.0] * r.WRONG_MAX
    check("wrong-codes-reopen", not r.wrong_codes_blocked())

    # pairing: the code is 8 characters, shown 4-4
    check("code-length", r.CODE_LEN == 8 and r.show_code("ABCDEFGH") == "ABCD-EFGH" and r.clean_code("abcd-efgh") == "ABCDEFGH")


def upload(port, body=b"x" * 100, forwarded=None, token=TOKEN):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Authorization": "Bearer " + token, "X-OSYR-Host": "cases"}
    if forwarded:
        h["X-Forwarded-For"] = forwarded
    c.request("POST", "/osyr-diag/upload", body=body, headers=h)
    resp = c.getresponse()
    out = resp.status, resp.read().decode().strip()
    c.close()
    return out


def store_cases():
    """The store: one real address per upload, a ceiling that counts uploads in flight, old reports expire."""
    r = load_receiver()
    d = os.path.join(TMP, "store")
    os.makedirs(d)
    r.args = type("A", (), {"dir": d})()
    r.token = TOKEN.encode()
    r.MIN_INTERVAL = 0
    srv = ThreadingHTTPServer(("127.0.0.1", 0), r.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    log = io.StringIO()
    keep, sys.stdout = sys.stdout, log   # what the receiver prints is its journal
    try:
        st, name = upload(port, forwarded="203.0.113.50, 198.51.100.7")
        check("upload-saved", st == 200 and os.path.isfile(os.path.join(d, name)), (st, name))
        check("client-address-is-the-last-one", ("198.51.100.7", "upload") in r.hits and ("203.0.113.50", "upload") not in r.hits,
              list(r.hits))
        check("journal-has-no-address", "received" in log.getvalue() and "198.51.100" not in log.getvalue()
              and "203.0.113" not in log.getvalue() and "127.0.0.1" not in log.getvalue(), log.getvalue())

        # the pairing page: a policy of its own, by hash, with nothing inline allowed through
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        c.request("GET", "/osyr-diag/pair")
        resp = c.getresponse()
        page = resp.read().decode()
        csp = resp.getheader("Content-Security-Policy") or ""
        c.close()
        hashes = re.findall(r"'sha256-([^']+)'", csp)
        want = [base64.b64encode(hashlib.sha256(m.encode()).digest()).decode()
                for m in re.findall(r"<(?:script|style)>(.*?)</(?:script|style)>", page, re.S)]
        check("pair-policy-by-hash", "unsafe-inline" not in csp and sorted(hashes) == sorted(want) and len(want) == 2, csp)
        check("pair-policy-closed", "default-src 'none'" in csp and "connect-src 'self'" in csp
              and "base-uri 'none'" in csp and "frame-ancestors 'none'" in csp, csp)
        check("pair-page-nothing-inline", not re.search(r"\sstyle=|\son[a-z]+=", page), "style attribute or event handler")
        # a body nested past the recursion limit or not in UTF-8 is a plain 400 (review of 18 Dec 2026)
        for label, body in (("deep", b"[" * 8000), ("utf16", json.dumps({"code": "x"}).encode("utf-16")),
                            ("not-utf8", b'{"code": "\xff"}')):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request("POST", "/osyr-diag/pair/submit", body=body, headers={"Content-Type": "application/json"})
            st = c.getresponse().status
            c.close()
            check(f"pair-body-{label}-400", st == 400, st)
        check("pair-headers", resp.getheader("X-Content-Type-Options") == "nosniff"
              and resp.getheader("Referrer-Policy") == "no-referrer", dict(resp.getheaders()))

        # a forwarded value that is not an address is not used
        r.hits.clear()
        upload(port, forwarded="not-an-address")
        check("forwarded-not-an-address", list(r.hits) == [("127.0.0.1", "upload")], list(r.hits))

        # a limit per real address, and an IPv6 /64 is one address
        r.hits.clear()
        r.LIMITS["upload"] = (3, 86400)
        codes = [upload(port, forwarded=f"2001:db8:5:5:{i}::1")[0] for i in range(5)]
        check("upload-limit-per-address", codes == [200, 200, 200, 429, 429], codes)
        check("upload-limit-other-address", upload(port, forwarded="198.51.100.9")[0] == 200)
        r.LIMITS["upload"] = (10_000, 86400)

        # the ceiling counts what is being read now, not only what is on disk
        r.MAX_TOTAL = 1000
        r.inflight = 950
        check("ceiling-counts-in-flight", upload(port, body=b"x" * 100, forwarded="192.0.2.1")[0] == 507)
        r.inflight = 0
        check("ceiling-lets-room-through", upload(port, body=b"x" * 10, forwarded="192.0.2.2")[0] == 200)
        # (the server counts the upload off just after its answer: the client may read it first, 8 Dec night test)
        for _ in range(40):
            if r.inflight == 0:
                break
            time.sleep(0.05)
        check("in-flight-released", r.inflight == 0, r.inflight)
        r.MAX_TOTAL = 2 * 1024 ** 3
    finally:
        sys.stdout = keep
        srv.shutdown()

    # old reports expire; a fresh one and files that are not reports stay
    d2 = os.path.join(TMP, "expire")
    os.makedirs(d2)
    now = time.time()
    names = {"20260101-000000-old-abcdef.tar.gz": 40, "20261205-000000-new-abcdef.tar.gz": 1,
             "20261120-000000-edge-abcdef.tar.gz": 29, "notes.tar.gz": 400, ".20260101-000000-x-abcdef.tar.gz.part": 400}
    for n, age in names.items():
        f = os.path.join(d2, n)
        open(f, "w").close()
        os.utime(f, (now - age * 86400, now - age * 86400))
    os.symlink("/nonexistent", os.path.join(d2, "20260101-000000-link-abcdef.tar.gz"))
    check("expire-count", r.expire_reports(d2, 30, now) == 1)
    left = set(os.listdir(d2))
    check("expire-removes-old", "20260101-000000-old-abcdef.tar.gz" not in left, left)
    check("expire-keeps-fresh", {"20261205-000000-new-abcdef.tar.gz", "20261120-000000-edge-abcdef.tar.gz"} <= left, left)
    check("expire-keeps-others", {"notes.tar.gz", ".20260101-000000-x-abcdef.tar.gz.part"} <= left, left)
    check("expire-zero-keeps-all", r.expire_reports(d2, 0, now + 10**9) == 0)


def main():
    logs_cases()
    receiver_cases()
    store_cases()
    try:
        run_cases()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"diag cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
