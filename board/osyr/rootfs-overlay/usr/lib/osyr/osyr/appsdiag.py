"""How the Falken applications work, for the problem report: never what they hold.

Two halves:
  - record(): osyr-chat writes one line in ~/.local/state/osyr/apps.log for every call the
    assistant makes to an application: time, application, capability, result code, seconds
    and, when the application crashed, where in its code (file names and lines, the kind of
    error). Never the arguments, the text, what the application answered or the error's message:
    a message can carry a note's title or a file name.
  - collect(): what osyr-diag puts in apps/ of the report: Falken's version; per installed
    application (found from the manifests, none named here), whether it starts and how many
    capabilities it offers; counts of what it holds (notes, events, songs, photos, albums,
    documents) and a few yes/no checks (a mail account configured, the browser's socket folder,
    LibreOffice for the office applications). Never a name, a title, an address, a text, the
    browser's history or a mail. The Falken host's own log (audit.jsonl) has arguments and the
    person's words: only its fixed fields are read from it (time, application, capability,
    event, code).
"""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time

LOG_NAME = "apps.log"
LOG_MAX = 256 * 1024
WORD = re.compile(r"[a-z][a-z0-9_]{0,39}")       # an application's or a capability's name
CODE = re.compile(r"[A-Z][A-Z0-9_]{0,39}")       # a result code
ERROR_TYPE = re.compile(r"[A-Za-z_][\w.]{0,79}")  # an exception's class (ValueError, json.JSONDecodeError)
PY_NAME = re.compile(r"[\w.-]{1,64}\.py")          # a source file's name; anything else is "?"
KIND = re.compile(r"(?:[A-Za-z_]\w{0,30}\.){0,3}[A-Z]\w{0,40}(?:Error|Exception|Warning|Exit|Interrupt)")  # a Python exception class
FRAME = re.compile(r'^\s*File "([^"]+)", line (\d+), in (\S+)')
START_TIMEOUT = 20   # seconds an application has to start and list its capabilities
WALK_MAX = 200_000   # files looked at when counting, at most (a huge disk does not stall the report)
WALK_SECONDS = 20


def state_dir():
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "osyr")


def log_path():
    return os.path.join(state_dir(), LOG_NAME)


# --- what a crash leaves, without anything of the person's -------------------------------------

def where(path):
    """A file of a traceback, without the person's folders: only the file's own name (the
    application's code is known by it; a file in the home is the person's and its folders too)."""
    name = os.path.basename(path)
    return name if PY_NAME.fullmatch(name) else "?"


def trace(stderr):
    """The last traceback in what an application wrote on stderr, as 'notes_app.py:120 add >
    ... ; OSError': the frames (file name, line, function) and the error's class. Its message is
    left out: it can hold a title, a file name or an address. '' when there is no traceback."""
    if not stderr or "Traceback (most recent call last)" not in stderr:
        return ""
    last = stderr[stderr.rindex("Traceback (most recent call last)"):]
    frames, kind = [], ""
    for line in last.splitlines()[1:]:
        m = FRAME.match(line)
        if m:
            func = m.group(3) if WORD.fullmatch(m.group(3).lower()) or m.group(3) == "<module>" else "?"
            frames.append(f"{where(m.group(1))}:{m.group(2)} {func}")
        elif line and not line[0].isspace():
            name = line.split(":", 1)[0].strip()
            kind = name if KIND.fullmatch(name) else "?"
            break
    return " > ".join(frames[-6:]) + f" ; {kind or '?'}"


def record(app, capability, code, seconds, stderr="", known=None, waited=0.0):
    """One call of the assistant to an application, in apps.log. `known`: the capabilities the
    application declares (a word the model wrote that is not one of them is kept as '?').
    seconds: what the program took; waited: the rest of the call (the person's answer to a
    question), kept apart when it is a second or more, so that the slowest is the program's."""
    if not (isinstance(app, str) and WORD.fullmatch(app)):
        return
    if not (isinstance(capability, str) and WORD.fullmatch(capability)) or \
            (known is not None and capability not in known):
        capability = "?"
    code = code if isinstance(code, str) and CODE.fullmatch(code) else "?"
    entry = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "app": app, "capability": capability, "code": code,
             "seconds": round(float(seconds), 2)}
    try:
        if float(waited) >= 1:
            entry["waited"] = round(float(waited), 1)
    except (TypeError, ValueError):
        pass
    t = trace(stderr)
    if t:
        entry["trace"] = t
    path = log_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > LOG_MAX:
            os.replace(path, path + ".old")
        with open(path, "a") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        pass


# --- counting, never naming ----------------------------------------------------------------------

def home():
    return os.path.expanduser("~")


def count_files(root, exts, recursive=True, skip=()):
    """How many regular files with these extensions are under root (hidden folders, links and
    `skip` left out). None when the folder is not there."""
    if not os.path.isdir(root) or os.path.islink(root):
        return None
    n, seen, end = 0, 0, time.monotonic() + WALK_SECONDS
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in skip
                   and not os.path.islink(os.path.join(folder, d))] if recursive else []
        for f in files:
            seen += 1
            if f.startswith(".") or os.path.splitext(f)[1].lower() not in exts:
                continue
            try:
                if stat.S_ISREG(os.lstat(os.path.join(folder, f)).st_mode):
                    n += 1
            except OSError:
                pass
        if seen > WALK_MAX or time.monotonic() > end:
            return f"{n}+"   # stopped early: at least this many
    return n


def count_in_file(path, marker):
    try:
        with open(path, "rb") as f:
            return f.read().count(marker)
    except OSError:
        return None


def is_file(path):
    try:
        return stat.S_ISREG(os.stat(path).st_mode)
    except OSError:
        return False


VIDEOS = {".mp4", ".mkv", ".webm", ".avi", ".mov", ".m4v", ".mpg", ".mpeg", ".ts", ".m2ts", ".wmv", ".flv", ".ogv", ".3gp"}
AUDIO = {".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wav", ".wv"}
PICTURES = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".tif", ".tiff", ".bmp"}
PLAYLISTS = {".m3u8", ".m3u"}
DOCUMENTS = {".odt", ".docx", ".docm", ".doc", ".rtf", ".pdf"}
SHEETS = {".ods", ".xlsx", ".xlsm", ".xls", ".csv", ".tsv"}
SLIDES = {".odp", ".pptx", ".pptm", ".ppt"}
DIAGRAMS = {".drawio"}


def documents_dir(var=None):
    return (var and os.environ.get(var)) or os.environ.get("DOCUMENTS_DIR") or os.path.join(home(), "Documents")


def converter():
    """LibreOffice for the office applications: whether this osyr has `osyr box convert`, and
    whether its image is installed (nothing is converted)."""
    out = {}
    osyr = shutil.which("osyr")
    try:
        out["convert_command"] = "yes" if osyr and subprocess.run(
            [osyr, "box", "convert", "--help"], capture_output=True, timeout=30).returncode == 0 else "no"
    except (OSError, subprocess.TimeoutExpired):
        out["convert_command"] = "no"
    podman = shutil.which(os.environ.get("OSYR_PODMAN", "podman"))
    if not podman:
        out["converter_image"] = "unknown (no podman)"
    else:
        try:
            from . import box   # (podman's settings pinned to the image's)
            r = subprocess.run([podman, "image", "exists", os.environ.get("OSYR_CONVERT_IMAGE", "localhost/osyr-convert")],
                               capture_output=True, timeout=60, env=box.podman_env())
            out["converter_image"] = "installed" if r.returncode == 0 else "not installed"
        except (OSError, subprocess.TimeoutExpired):
            out["converter_image"] = "unknown (podman did not answer)"
    return out


def checks(app):
    """What can be counted or checked of an application, by its name. One not known here gets
    only the general checks."""
    h = home()
    if app == "notes":
        d = os.environ.get("NOTES_DIR") or os.path.join(h, "Notes")
        return {"notes": count_files(d, {".md"}, recursive=False),
                "in_trash": count_files(os.path.join(d, ".trash"), {".md"}, recursive=False)}
    if app == "agenda":
        d = os.environ.get("AGENDA_DIR") or os.path.join(h, "Calendar")
        return {"events": count_in_file(os.path.join(d, "agenda.ics"), b"BEGIN:VEVENT")}
    if app == "music":
        d = os.environ.get("MUSIC_DIR") or os.path.join(h, "Music")
        return {"songs": count_files(d, AUDIO), "playlists": count_files(os.path.join(d, "Playlists"), PLAYLISTS, False)}
    if app == "videos":
        d = os.environ.get("VIDEOS_DIR") or os.path.join(h, "Videos")
        down = os.environ.get("VIDEOS_DOWNLOADS") or os.path.join(h, "Downloads")
        return {"videos": count_files(d, VIDEOS), "videos_in_downloads": count_files(down, VIDEOS),
                "player": "mpv" if shutil.which("mpv") else "missing"}
    if app == "photos":
        d = os.path.abspath(os.environ.get("PHOTOS_DIR") or os.path.join(h, "Pictures"))
        albums = os.path.join(d, "Albums")
        return {"photos": count_files(d, PICTURES, skip=("Albums",)),
                "albums": count_files(albums, PLAYLISTS, False),
                "photos_with_edits": edit_histories(), "editing_engine": picture_engine()}
    if app == "mail":
        account = os.environ.get("MAIL_ACCOUNT") or os.path.join(h, ".config", "osyr", "mail", "account.json")
        return {"account_configured": "yes" if is_file(account) else "no"}
    if app == "browser":
        run = os.environ.get("XDG_RUNTIME_DIR")
        sock = os.path.join(run, "falken", "browser") if run else None
        present = bool(sock) and os.path.isdir(sock) and not os.path.islink(sock)
        out = {"extension_socket_folder": "present" if present else "missing"}
        if present:
            try:
                out["open_pages"] = sum(1 for e in os.scandir(sock) if is_socket(e))
            except OSError:
                pass
        return out
    if app == "documents":
        return {"document_files": count_files(documents_dir(), DOCUMENTS)}
    if app == "sheets":
        return {"sheet_files": count_files(documents_dir("SHEETS_DIR"), SHEETS)}
    if app == "slides":
        return {"slide_files": count_files(documents_dir(), SLIDES)}
    if app == "diagrams":
        return {"diagram_files": count_files(documents_dir(), DIAGRAMS),
                "font": "yes" if any(is_file(os.path.join(d, "DejaVuSans.ttf")) for d in (
                    "/usr/share/fonts/dejavu", "/usr/share/fonts/truetype/dejavu")) else "no",
                # (the draw.io editor of "open it so I can edit it": package/drawio)
                "editor": "yes" if is_file("/usr/share/drawio/index.html") else "no"}
    if app == "news":
        return news_counts()
    if app == "contacts":
        d = os.environ.get("CONTACTS_DIR") or os.path.join(h, "Contacts")
        return {"contacts": count_in_file(os.path.join(d, "contacts.vcf"), b"BEGIN:VCARD")}
    return {}


def news_counts():
    """How many sources, sections and alerts News has, and whether a daily briefing is set: counts only, never a
    source's name or an alert's words."""
    path = os.path.join(falken_state(), "news", "settings.json")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return {"sources": None}
            s = json.loads(f.read(1 << 20).decode("utf-8", "replace"))
    except (OSError, ValueError):
        return {"sources": None}
    if not isinstance(s, dict):
        return {"sources": None}
    count = lambda k: len(s[k]) if isinstance(s.get(k), list) else 0  # noqa: E731
    return {"sources": count("sources"), "sections": count("sections"), "alerts": count("alerts"),
            "daily_briefing": "yes" if s.get("daily") else "no"}


OFFICE = {"documents", "sheets", "slides"}


# --- starting each application ----------------------------------------------------------------

def falken_lib():
    return os.environ.get("OSYR_FALKEN") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "falken")


def falken_host():
    lib = falken_lib()
    if lib not in sys.path:
        sys.path.insert(0, lib)
    from falken import host
    return host


def describe(app):
    """Run in a process of its own (`osyr-diag-apps --describe APP`): starts the application
    and lists its capabilities. Prints {ok, capabilities, version} or {ok: false, error}."""
    try:
        info = falken_host().connect(falken_host().load_manifests()[app])
        try:
            n = len(info.list_tools())
            version = str(info.server_info.get("version") or "?")
        finally:
            info.close()
        print(json.dumps({"ok": True, "capabilities": n,
                          "version": version if re.fullmatch(r"[\w.+-]{1,40}", version) else "?"}))
    except Exception as e:  # what kind of failure, not its message
        print(json.dumps({"ok": False, "error": type(e).__name__}))
    return 0


def start_check(app, helper):
    try:
        p = subprocess.run([sys.executable, "-I", helper, "--describe", app], capture_output=True, text=True,
                           timeout=START_TIMEOUT, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"no answer in {START_TIMEOUT} s"}, ""
    try:
        res = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        res = {"ok": False, "error": f"exit {p.returncode}"}
    if res.get("error") and not re.fullmatch(r"[\w .]{1,60}", str(res["error"])):
        res["error"] = "?"
    return res, trace(p.stderr)


# --- the logs ------------------------------------------------------------------------------------

def actions(days=14):
    """apps.log of the last days: per application and capability, how many calls, how many
    failed (and with which codes), and the slowest."""
    lines = []
    for name in (LOG_NAME + ".old", LOG_NAME):
        try:
            with open(os.path.join(state_dir(), name)) as f:
                lines += f.readlines()
        except OSError:
            pass
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - days * 86400))
    stats, crashes = {}, []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or str(e.get("t", "")) < since:
            continue
        key = (str(e.get("app")), str(e.get("capability")))
        s = stats.setdefault(key, {"calls": 0, "codes": {}, "max_s": 0.0, "max_waited": 0.0})
        s["calls"] += 1
        if e.get("code") not in ("OK", None):
            s["codes"][str(e.get("code"))] = s["codes"].get(str(e.get("code")), 0) + 1
        try:
            s["max_s"] = max(s["max_s"], float(e.get("seconds") or 0))
            s["max_waited"] = max(s["max_waited"], float(e.get("waited") or 0))
        except (TypeError, ValueError):
            pass
        if e.get("trace"):
            crashes.append(f"{e.get('t')}  {key[0]}.{key[1]}  {e.get('code')}  {e['trace']}")
    return stats, crashes


def audit_summary(last=200):
    """The Falken host's log, only its fixed fields: never args, request or session."""
    path = os.environ.get("FALKEN_AUDIT") or os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "falken", "audit.jsonl")
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-last:]
    except OSError:
        return None
    out = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        ts = str(e.get("ts", ""))[:19]
        ts = ts if re.fullmatch(r"[\dT:-]{10,19}", ts) else "?"
        app = e.get("app") if isinstance(e.get("app"), str) and WORD.fullmatch(e["app"]) else "?"
        cap = e.get("capability") if isinstance(e.get("capability"), str) and WORD.fullmatch(e["capability"]) else "?"
        event = e.get("event") if e.get("event") in ("call", "confirmation_requested", "confirmation_rejected") else "?"
        res = e.get("result") if isinstance(e.get("result"), dict) else {}
        code = res.get("code") if isinstance(res.get("code"), str) and CODE.fullmatch(res["code"]) else (
            "OK" if res.get("ok") is True else "-")
        extra = [w for w, on in (("confirmed", e.get("confirmed") is True), ("undo", bool(e.get("undoes"))),
                                 ("verify-failed", e.get("verified") is False)) if on]
        out.append(f"{ts}  {app}.{cap}  {event}  {code}" + (f"  ({', '.join(extra)})" if extra else ""))
    return out


def falken_state():
    return os.environ.get("FALKEN_STATE") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "falken")


ERR_FILES = ("views", "browser-link", "browser-engine", "browser-download", "browser-bar", "mail", "diagrams-editor",
             "diagrams-engine")   # what Falken's programs apart write on stderr (browser-bar: falken-tabbar's)
ERR_READ = 256 * 1024
LINK_EVENTS = {"start", "end", "page_linked", "page_refused", "ask_failed"}
LINK_WHY = re.compile(r"[a-z_]{1,20}")


def program_errors():
    """The programs Falken starts apart (a view's window, the browser's link and engine) write their errors in
    Falken's state folder (NAME.err): of each, only the shape of its last tracebacks (trace()) and how many lines
    it has. Their text stays on the computer: an engine's message can name a page, a window's a note."""
    out = []
    for name in ERR_FILES:
        for path in (os.path.join(falken_state(), name + ".err.old"), os.path.join(falken_state(), name + ".err")):
            try:
                # (O_NONBLOCK and a regular-file check: a FIFO in place of the file must not hang the report)
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as f:
                    st = os.fstat(f.fileno())
                    if not stat.S_ISREG(st.st_mode):
                        continue
                    f.seek(max(0, st.st_size - ERR_READ))
                    text = f.read().decode("utf-8", "replace")
                when = time.strftime("%Y-%m-%dT%H:%M", time.localtime(st.st_mtime))
            except OSError:
                continue
            marker = "Traceback (most recent call last)"
            pieces = [marker + p for p in text.split(marker)[1:]][-5:]
            for p in pieces:
                out.append(f"{name}: {trace(p)}")
            if not pieces and text.strip():
                out.append(f"{name}: {len(text.splitlines())} line(s) of error output, last written {when} "
                           "(no traceback; the text stays on the computer)")
    return out


def link_events(days=14):
    """browser-link.log of the last days, counted by event and why; None when there is none."""
    lines, found = [], False
    for name in ("browser-link.log.old", "browser-link.log"):
        try:
            with open(os.path.join(falken_state(), name)) as f:
                lines += f.readlines()
            found = True
        except OSError:
            pass
    if not found:
        return None
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - days * 86400))
    counts = {}
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or str(e.get("t", "")) < since or e.get("event") not in LINK_EVENTS:
            continue
        why = e.get("why") if isinstance(e.get("why"), str) and LINK_WHY.fullmatch(e["why"]) else None
        key = e["event"] + (f" ({why})" if why else "")
        counts[key] = counts.get(key, 0) + 1
    return [f"{k}: {n}" for k, n in sorted(counts.items())]


# falken-tabbar's own log (browser-bar.err; package/falken-tabbar/src, every tb_log call read on 20 Dec 2026): a time and
# a fixed sentence, with at most a tab number, a count, a signal or exit number, a fixed key word of --send and the
# system's own text of an errno. No address, no title. The same file also takes the standard error of the programs the
# bar starts (falken-tabs: its lines and Python's tracebacks), which can name a page: only lines of exactly these
# shapes pass, the rest are counted.
BAR_WHY = ("one tab on show", "a tab from the scratchpad", "the tab after the one closed", "a click", "a middle click")
BAR_FIXED = ("the bar's surface could not be made", "sway's tree could not be read", "sway's events stopped",
             "a right click: this tab has no page address of its own to pin",
             "no private runtime folder: the address line shows the site of the title only", "sway is not there",
             "sway's events could not be followed", "no Wayland display",
             "the compositor lacks what the bar needs (wl_compositor 4, wl_shm, layer shell)", "the bar started",
             "the Wayland display failed", "--send address: the setting could not be written",
             "--send: sway's tree could not be read", "--send pin: this tab has no page address of its own to pin",
             "no private runtime folder: the bar does not start (the keys still change tab)")
BAR_LINE = re.compile(
    r"falken-tabbar: (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d) ("
    + "|".join(re.escape(x) for x in BAR_FIXED)
    + r"|falken-tabs ended with \d{1,3}"
    + r"|(?:" + "|".join(re.escape(x) for x in BAR_WHY) + r"): (?:sway did not answer|sway refused a step|the command does not fit"
    r"|held back \(too many changes at once\)|t\d{1,6} \(last seen on show: t\d{1,6}\))"
    + r"|(?:poll|falken-tabs could not be started|the bar could not be started): [A-Za-z][A-Za-z ]{0,60}"
    + r"|--send [a-z0-9-]{1,12}: (?:the tab not loaded could not be loaded|sway did not change the tab"
    r"|sway did not move the focus)"
    + r"|the bar ended \((?:exit|signal) \d{1,3}\): started again"
    + r"|the bar ended \d{1,3} times in \d{1,4} s: not started again \(the keys and osyr browser tabs still change tab\))")


def bar_steps(last=120):
    """The last lines of the tab bar's own log that have the shape of a tb_log call (BAR_LINE), and how many other
    lines the file holds (counted, never shown). None when there is no log."""
    kept, other, found = [], 0, False
    for name in ("browser-bar.err.old", "browser-bar.err"):
        try:
            fd = os.open(os.path.join(falken_state(), name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                st = os.fstat(f.fileno())
                if not stat.S_ISREG(st.st_mode):
                    continue
                f.seek(max(0, st.st_size - ERR_READ))
                text = f.read().decode("utf-8", "replace")
        except OSError:
            continue
        found = True
        for line in text.splitlines():
            m = BAR_LINE.fullmatch(line)
            if m:
                kept.append(f"{m.group(1)} {m.group(2)}")
            elif line.strip():
                other += 1
    if not found:
        return None
    out = kept[-last:]
    if other:
        out.append(f"({other} other line(s), such as the output of programs the bar started: text not included)")
    return out


MAIL_STEPS = {"account", "lock", "resolve", "connect", "tls", "greeting", "login", "folders", "select", "search",
              "sizes", "fetch", "headers", "whole", "flags", "mark", "smtp_connect", "smtp_login", "sync",
              "background", "check", "sweep"}
MAIL_EVENTS = {"start", "ok", "fail", "slow", "stop", "busy", "spawn", "already", "crash"}
MAIL_RUN = re.compile(r"[a-z_]{1,20}")
MAIL_FOLDERS = {"Inbox", "Sent", "Drafts", "Archive", "Spam", "Trash"}
MAIL_WORDS = {"family": re.compile(r"ipv4|ipv6"), "tls": re.compile(r"TLSv1(\.[0-3])?"),
              "provider": re.compile(r"[a-z]{1,12}"), "where": re.compile(r"[A-Za-z0-9_.:> -]{1,120}")}
MAIL_NUMBERS = ("s", "n", "v4", "v6", "bytes", "left", "copied")


OFFICE_STEPS = {"chart_svg", "chart_png", "slide_png", "slides_pdf", "sheet_pdf", "pdftoppm", "libreoffice", "show",
                "export", "chart_ref", "slide_text"}
OFFICE_EVENTS = {"ok", "fail", "fallback", "trim", "refuse"}
OFFICE_WORD = re.compile(r"[a-z0-9_]{1,24}")
OFFICE_WORDS = ("engine", "kind", "format", "why", "app")
OFFICE_NUMBERS = ("s", "pages", "bytes", "n", "of", "chars", "points", "cells", "pictures_lost", "layout_s")


def office_steps(last=120):
    """The last lines of the office's drawing trace (Falken's office.log: charts, slides, PDFs drawn without
    LibreOffice), each field checked again here and the line rebuilt from what passes: fixed step and event names,
    short lowercase words, numbers, an error's class. None when there is none."""
    lines, found = [], False
    for name in ("office.log.old", "office.log"):
        try:
            fd = os.open(os.path.join(falken_state(), name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                    continue
                f.seek(max(0, os.fstat(f.fileno()).st_size - ERR_READ))
                lines += f.read().decode("utf-8", "replace").splitlines()
            found = True
        except OSError:
            pass
    if not found:
        return None
    out = []
    for line in lines[-last:]:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("event") not in OFFICE_EVENTS:
            continue
        t = str(e.get("t", ""))
        parts = [t if re.fullmatch(r"[0-9T:-]{19}", t) else "?", e["event"],
                 e.get("step") if e.get("step") in OFFICE_STEPS else "?"]
        for k in OFFICE_WORDS:
            v = e.get(k)
            if isinstance(v, str):
                parts.append(f"{k}={v if OFFICE_WORD.fullmatch(v) else '?'}")
        for k in OFFICE_NUMBERS:
            v = e.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                parts.append(f"{k}={v}")
        if "error" in e:
            err = e["error"]
            parts.append("error=" + (err if isinstance(err, str) and ERROR_TYPE.fullmatch(err) else "?"))
        out.append(" ".join(parts))
    return out


NEWS_STEPS = {"fetch", "parse", "brief", "add", "remove", "discover", "headlines", "open", "tick", "daily", "alert",
              "check", "section", "sources", "put_back", "prepare", "lock"}
NEWS_EVENTS = {"start", "ok", "fail", "slow", "skip", "notice", "crash"}
NEWS_WORD = re.compile(r"[a-z0-9_-]{1,24}")
NEWS_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,31}")
NEWS_WORDS = ("source", "kind", "topic", "mode")
NEWS_NUMBERS = ("s", "n", "bytes", "items", "sources", "failed", "sections", "status", "redirects", "new", "alerts",
                "notices", "waited", "days", "results")
NEWS_FLAGS = ("cached", "prepared")


PLACES_STEPS = {"geocode", "forecast", "now", "home", "morning", "line", "search", "show", "route", "open", "rate",
                "cache", "fetch", "forget"}


def places_steps(log, last=120):
    """The last lines of Weather's or Maps' trace (Falken's weather.log or maps.log), checked and rebuilt like News':
    fixed step and event names, numbers, a mode (walk, car, bike), a result code and an error's class. Never a
    place, an address or a coordinate. None when there is none."""
    return news_steps(last, log, PLACES_STEPS)


def news_steps(last=120, log="news", steps=None):
    """The last lines of News' trace (Falken's news.log), each field checked again here and the line rebuilt from
    what passes: fixed step and event names, numbers, a catalogue source's short key (or 'custom'), a result code
    and an error's class. Never a headline, an address or an alert's words. None when there is none."""
    lines, found = [], False
    steps = steps or NEWS_STEPS
    for name in (log + ".log.old", log + ".log"):
        try:
            fd = os.open(os.path.join(falken_state(), name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                    continue
                f.seek(max(0, os.fstat(f.fileno()).st_size - ERR_READ))
                lines += f.read().decode("utf-8", "replace").splitlines()
            found = True
        except OSError:
            pass
    if not found:
        return None
    out = []
    for line in lines[-last:]:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("event") not in NEWS_EVENTS:
            continue
        t = str(e.get("t", ""))
        run = e.get("run")
        parts = [t if re.fullmatch(r"[0-9T:-]{19}", t) else "?",
                 run if isinstance(run, str) and NEWS_WORD.fullmatch(run) else "?", e["event"]]
        if "step" in e:
            parts.append(e["step"] if e["step"] in steps else "?")
        for k in NEWS_WORDS:
            v = e.get(k)
            if isinstance(v, str):
                parts.append(f"{k}={v if NEWS_WORD.fullmatch(v) else '?'}")
        for k in NEWS_NUMBERS:
            v = e.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                parts.append(f"{k}={v}")
        for k in NEWS_FLAGS:
            if isinstance(e.get(k), bool):
                parts.append(f"{k}={'yes' if e[k] else 'no'}")
        if isinstance(e.get("code"), str):
            parts.append("code=" + (e["code"] if NEWS_CODE.fullmatch(e["code"]) else "?"))
        if "error" in e:
            err = e["error"]
            parts.append("error=" + (err if isinstance(err, str) and ERROR_TYPE.fullmatch(err) else "?"))
        out.append(" ".join(parts))
    return out


CONTACTS_EVENTS = {"find", "list", "get", "show", "add", "change", "delete", "merge", "duplicates", "import", "export",
                   "revert"}
CONTACTS_NUMBERS = ("s", "n", "total", "added", "updated", "same", "skipped", "emails", "phones", "groups")


def contacts_steps(last=120):
    """The last lines of Contacts' trace (Falken's contacts.log), each field checked again here and the line rebuilt
    from what passes: the call's name, its code, seconds and counts, the vCard version of an import, an error's
    class. Never a name, an address, a number or a note. None when there is none."""
    lines, found = [], False
    for name in ("contacts.log.old", "contacts.log"):
        try:
            fd = os.open(os.path.join(falken_state(), name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                    continue
                f.seek(max(0, os.fstat(f.fileno()).st_size - ERR_READ))
                lines += f.read().decode("utf-8", "replace").splitlines()
            found = True
        except OSError:
            pass
    if not found:
        return None
    out = []
    for line in lines[-last:]:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("event") not in CONTACTS_EVENTS:
            continue
        t = str(e.get("t", ""))
        parts = [t if re.fullmatch(r"[0-9T:-]{19}", t) else "?", e["event"]]
        code = e.get("code")
        parts.append("code=" + (code if isinstance(code, str) and NEWS_CODE.fullmatch(code) else "?"))
        for k in CONTACTS_NUMBERS:
            v = e.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                parts.append(f"{k}={v}")
        if e.get("format") in ("2.1", "3.0", "4.0", "?"):
            parts.append(f"format={e['format']}")
        if "error" in e:
            err = e["error"]
            parts.append("error=" + (err if isinstance(err, str) and ERROR_TYPE.fullmatch(err) else "?"))
        out.append(" ".join(parts))
    return out


def mail_steps(last=120):
    """The last lines of Mail's trace (Falken's mail.log), each field checked again here and the line rebuilt from
    what passes (fixed step and event names, numbers, an error's class): nothing else reaches the report, even from
    a file written by something else. None when there is none."""
    lines, found = [], False
    for name in ("mail.log.old", "mail.log"):
        try:
            fd = os.open(os.path.join(falken_state(), name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                    continue
                f.seek(max(0, os.fstat(f.fileno()).st_size - ERR_READ))
                lines += f.read().decode("utf-8", "replace").splitlines()
            found = True
        except OSError:
            pass
    if not found:
        return None
    out = []
    for line in lines[-last:]:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("event") not in MAIL_EVENTS:
            continue
        t = str(e.get("t", ""))
        parts = [t if re.fullmatch(r"[0-9T:-]{19}", t) else "?"]
        run = e.get("run")
        parts.append(run if isinstance(run, str) and MAIL_RUN.fullmatch(run) else "?")
        if isinstance(e.get("pid"), int) and not isinstance(e.get("pid"), bool):
            parts.append(f"pid={e['pid']}")
        parts.append(e["event"])
        if "step" in e:
            parts.append(e["step"] if e["step"] in MAIL_STEPS else "?")
        if "folder" in e:
            parts.append(e["folder"] if e["folder"] in MAIL_FOLDERS else "?")
        for k in MAIL_NUMBERS:
            v = e.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                parts.append(f"{k}={v}")
        if "error" in e:
            err = e["error"]
            parts.append("error=" + (err if isinstance(err, str) and ERROR_TYPE.fullmatch(err) else "?"))
        for k, rx in MAIL_WORDS.items():
            v = e.get(k)
            if isinstance(v, str) and rx.fullmatch(v):
                parts.append(f"{k}={v}")
        if isinstance(e.get("complete"), bool):
            parts.append(f"complete={'yes' if e['complete'] else 'no'}")
        out.append(" ".join(parts))
    return out


PHOTO_EVENTS = {"edit", "revert", "compare"}
PHOTO_OPS = {"crop", "rotate", "straighten", "flip", "light", "contrast", "saturation", "auto", "look", "blur", "text",
             "size", "format", "remove_location", "start_over", "undo"}
PHOTO_WORDS = {"format": {"jpeg", "png", "webp"}, "from_format": {"jpeg", "png", "webp", "gif", "bmp", "tiff", "mpo", "?"},
               "gps": {"kept", "removed", "none"}}
PHOTO_NUMBERS = ("s", "w", "h", "kb", "steps")
PHOTO_TEXT = {"where": re.compile(r"[A-Za-z0-9_.:> -]{1,160}"), "engine": re.compile(r"[A-Za-z0-9_. -]{1,30}")}


def photo_edits(last=120):
    """The last lines of Photos' editing trace (Falken's photos.log), rebuilt here from what passes the checks:
    the event, its code, the kinds of edit, sizes, formats, whether the location was kept, an error's kind and
    where. Never a name, a caption or a place (the application writes none; a line written by something else
    loses whatever is not one of these). None when there is none."""
    lines, found = [], False
    for name in ("photos.log.old", "photos.log"):
        try:
            fd = os.open(os.path.join(falken_state(), name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                    continue
                f.seek(max(0, os.fstat(f.fileno()).st_size - ERR_READ))
                lines += f.read().decode("utf-8", "replace").splitlines()
            found = True
        except OSError:
            pass
    if not found:
        return None
    out = []
    for line in lines[-last:]:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("event") not in PHOTO_EVENTS:
            continue
        t = str(e.get("t", ""))
        code = e.get("code")
        parts = [t if re.fullmatch(r"[0-9T:-]{19}", t) else "?", e["event"],
                 code if isinstance(code, str) and CODE.fullmatch(code) else "?"]
        ops = e.get("ops")
        if isinstance(ops, str) and ops:
            parts.append("ops=" + ",".join(o if o in PHOTO_OPS else "?" for o in ops.split(",")[:20]))
        for k in PHOTO_NUMBERS:
            v = e.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                parts.append(f"{k}={v}")
        for k, allowed in PHOTO_WORDS.items():
            if e.get(k) in allowed:
                parts.append(f"{k}={e[k]}")
        if "error" in e:
            err = e["error"]
            parts.append("error=" + (err if isinstance(err, str) and ERROR_TYPE.fullmatch(err) else "?"))
        for k, rx in PHOTO_TEXT.items():
            v = e.get(k)
            if isinstance(v, str) and rx.fullmatch(v):
                parts.append(f"{k}={v}")
        out.append(" ".join(parts))
    return out


DOWNLOAD_EVENTS = {"done", "refused", "failed"}
DOWNLOAD_KINDS = {"pdf", "document", "image", "video", "audio", "archive", "program", "page", "text", "other"}


def download_steps(last=120):
    """The last lines of the browser's downloads (Falken's browser-download.log), rebuilt here from what passes the
    checks: when, done/refused/failed, the code, seconds, the size in KB, the HTTP status, redirects and the kind of
    file. Never an address or a file's name (the application writes neither; a line written by something else loses
    whatever is not one of these). None when there is none."""
    lines, found = [], False
    for name in ("browser-download.log.old", "browser-download.log"):
        try:
            fd = os.open(os.path.join(falken_state(), name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                    continue
                f.seek(max(0, os.fstat(f.fileno()).st_size - ERR_READ))
                lines += f.read().decode("utf-8", "replace").splitlines()
            found = True
        except OSError:
            pass
    if not found:
        return None
    out = []
    for line in lines[-last:]:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("event") not in DOWNLOAD_EVENTS:
            continue
        t, code = str(e.get("t", "")), e.get("code")
        parts = [t if re.fullmatch(r"[0-9T:-]{19}", t) else "?", e["event"],
                 code if isinstance(code, str) and CODE.fullmatch(code) else "?"]
        for k in ("s", "kb", "status", "redirects"):
            v = e.get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                parts.append(f"{k}={v}")
        if e.get("kind") in DOWNLOAD_KINDS:
            parts.append(f"kind={e['kind']}")
        out.append(" ".join(parts))
    return out


def picture_engine():
    """Pillow's version, as the image's Python finds it, or 'missing' (photo editing needs it)."""
    try:
        r = subprocess.run([sys.executable, "-I", "-c", "import PIL; print(PIL.__version__)"], capture_output=True,
                           text=True, timeout=10)
        v = r.stdout.strip()
        return f"pillow {v}" if r.returncode == 0 and re.fullmatch(r"[0-9][0-9.a-z]{0,20}", v) else "missing"
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def edit_histories():
    """How many photos have edits kept (Falken's photos/edits), or None."""
    return count_files(os.path.join(falken_state(), "photos", "edits"), {".json"}, recursive=False)


# --- the section of the report ---------------------------------------------------------------------

def is_socket(entry):
    """Whether a directory entry is a socket (os.DirEntry has no is_socket); a link is not followed."""
    try:
        return stat.S_ISSOCK(entry.stat(follow_symlinks=False).st_mode)
    except OSError:
        return False


def collect(outdir, helper):
    os.makedirs(outdir, exist_ok=True)
    lib = falken_lib()
    lines = []
    try:
        with open(os.path.join(lib, "VERSION")) as f:
            lines.append("falken: " + f.readline().strip()[:120])
    except OSError:
        lines.append("falken: not installed")
    try:
        manifests = falken_host().load_manifests()
    except Exception as e:
        manifests = {}
        lines.append(f"manifests: not read ({type(e).__name__})")
    stats, crashes = actions()
    errors = []
    office_done = False
    for app in sorted(manifests):
        if not WORD.fullmatch(app):
            continue
        m = manifests[app]
        cmd = m.get("command") or []
        place = "system" if any(str(c).startswith(("/usr/", lib)) for c in cmd) else "user"
        res, tb = start_check(app, helper)
        lines.append("")
        lines.append(f"[{app}] ({place})")
        if res.get("ok"):
            lines.append(f"  starts: yes, {res.get('capabilities')} capabilities, version {res.get('version')}")
        else:
            lines.append(f"  starts: NO ({res.get('error')})")
        if tb:
            errors.append(f"{app} at start: {tb}")
        try:
            found = checks(app)
        except Exception as e:  # one application's check must not lose the whole summary
            found = {}
            lines.append(f"  checks: failed ({type(e).__name__})")
            errors.append(f"{app} in checks: {type(e).__name__}")
        for k, v in found.items():
            lines.append(f"  {k}: {'not there' if v is None else v}")
        if app in OFFICE and not office_done:
            office_done = True
            for k, v in converter().items():
                lines.append(f"  {k}: {v}  (LibreOffice: documents' PDF, Word, Excel and PowerPoint copies, "
                             "and PDFs of slides not made here; sheets and slides made here need none for a PDF)")
        mine = {cap: s for (a, cap), s in stats.items() if a == app}
        if mine:
            calls = sum(s["calls"] for s in mine.values())
            failed = sum(sum(s["codes"].values()) for s in mine.values())
            lines.append(f"  assistant calls (14 days): {calls}, not OK: {failed}")
            for cap, s in sorted(mine.items()):
                codes = ", ".join(f"{c} x{n}" for c, n in sorted(s["codes"].items()))
                waited = s.get("max_waited") or 0
                lines.append(f"    {cap}: {s['calls']} call(s), slowest {s['max_s']:.1f} s"
                             + (f" (plus up to {waited:.0f} s outside the program, such as waiting for the person's answer)"
                                if waited >= 1 else "") + (f"; {codes}" if codes else ""))
    errors += program_errors()
    with open(os.path.join(outdir, "errors.txt"), "w") as f:
        f.write("Application errors: where in the code (file:line function) and the kind of error; never its message.\n")
        f.write("\n".join(errors + crashes) + "\n" if errors or crashes else "none\n")
    link = link_events()
    if link is not None:
        with open(os.path.join(outdir, "browser-link.txt"), "w") as f:
            f.write("The browser's link (14 days), fixed words only: how many times each thing happened.\n")
            f.write("\n".join(link) + "\n" if link else "nothing\n")
    bar = bar_steps()
    if bar is not None:
        with open(os.path.join(outdir, "browser-bar.txt"), "w") as f:
            f.write("The browser's tab bar log (last 120 lines): fixed sentences with tab numbers, counts and exit "
                    "numbers only; never an address or a title. Lines of any other shape are only counted.\n")
            f.write("\n".join(bar) + "\n" if bar else "nothing\n")
    steps = mail_steps()
    if steps is not None:
        with open(os.path.join(outdir, "mail-steps.txt"), "w") as f:
            f.write("Mail's steps with the network (last 120 lines): step names, timings, counts and the kind of an "
                    "error; never an address, a server's name, a subject or a mail.\n")
            f.write("\n".join(steps) + "\n" if steps else "nothing\n")
    news = news_steps()
    if news is not None:
        with open(os.path.join(outdir, "news-steps.txt"), "w") as f:
            f.write("News' steps (last 120 lines): step names, timings, counts, a catalogue source's short key and "
                    "the kind of an error; never a headline, an address or an alert's words.\n")
            f.write("\n".join(news) + "\n" if news else "nothing\n")
    for log, title in (("weather", "Weather"), ("maps", "Maps")):
        placed = places_steps(log)
        if placed is not None:
            with open(os.path.join(outdir, f"{log}-steps.txt"), "w") as f:
                f.write(f"{title}' steps (last 120 lines): step names, timings, counts, a mode and the kind of an "
                        "error; never a place, an address or a coordinate.\n")
                f.write("\n".join(placed) + "\n" if placed else "nothing\n")
    contacts = contacts_steps()
    if contacts is not None:
        with open(os.path.join(outdir, "contacts-steps.txt"), "w") as f:
            f.write("Contacts' steps (last 120 lines): the call's name, its code, seconds and counts; never a name, "
                    "an address, a number or a note.\n")
            f.write("\n".join(contacts) + "\n" if contacts else "nothing\n")
    downloads = download_steps()
    if downloads is not None:
        with open(os.path.join(outdir, "browser-downloads.txt"), "w") as f:
            f.write("The browser's downloads (last 120 lines): done, refused or failed, the code, seconds, the size in "
                    "KB, the HTTP status and the kind of file; never an address or a file's name.\n")
            f.write("\n".join(downloads) + "\n" if downloads else "nothing\n")
    edits = photo_edits()
    if edits is not None:
        with open(os.path.join(outdir, "photo-edits.txt"), "w") as f:
            f.write("Photos' edits (last 120 lines): the kind of edit, its code, seconds, sizes and formats, whether "
                    "the location was kept; never a photo's name, a caption or a place.\n")
            f.write("\n".join(edits) + "\n" if edits else "nothing\n")
    office = office_steps()
    if office is not None:
        with open(os.path.join(outdir, "office-steps.txt"), "w") as f:
            f.write("The office's drawing (charts, slides, PDFs made without LibreOffice; last 120 lines): step names, "
                    "which engine, timings, sizes and the kind of an error; never a title, a text or a file's name.\n")
            f.write("\n".join(office) + "\n" if office else "nothing\n")
    audit = audit_summary()
    if audit is not None:
        with open(os.path.join(outdir, "host-log.txt"), "w") as f:
            f.write("The Falken host's log (last 200 events), fixed fields only: time, application.capability, "
                    "event, result code.\n")
            f.write("\n".join(audit) + "\n")
    print("\n".join(lines))
    return 0


def main(argv, helper):
    if argv[:1] == ["--describe"] and len(argv) == 2:
        return describe(argv[1])
    if len(argv) == 1:
        return collect(argv[0], helper)
    print("usage: osyr-diag-apps OUTDIR | --describe APP", file=sys.stderr)
    return 2
