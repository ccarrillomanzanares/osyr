"""osyr sync — the data that is synced, one source per kind (docs/SYNC-PROTOCOL.md, section 4).

  note    ~/Notes/*.md ($NOTES_DIR), id = the file name ("shopping.md"); through the Notes application's own code
  doc     ~/Documents ($DOCUMENTS_DIR): .odt .ods .odp .pdf .md .txt, id = the path inside ("Work/report.odt")
  event   ~/Calendar/agenda.ics ($AGENDA_DIR): one item per VEVENT, id = UID, or UID;RECURRENCE-ID=<value> for a
          changed day of a repeating one; the content is the VEVENT's lines; through the Agenda's own code
  chat    ~/.local/share/osyr/chats/*.json, id = the file name
  memory  ~/.local/share/osyr/memory.json, one item per note, id = sha256 of its text (first 32 hex)

Each source: list() -> {id: Entry} (None when its folder is not there: then no deletion is inferred from it),
read(id) -> Entry or None, write(id, content, meta), delete(id), conflict_copy(id, content, from_name) -> new id,
valid_id(id). write/delete raise Refused (not written, e.g. memory full or an unsafe content) or Busy (try again
later: LibreOffice has the file open).

Never: a link followed (files opened with O_NOFOLLOW, folders checked with lstat), a path outside the source's
folder, hidden files and folders (.versions, .trash), files over 47 MiB (MAX_CONTENT). Writes are atomic (a new file nobody
could have planted, then os.replace). What a remote device sends is checked here as anything else from outside.

Nothing is lost: a note or document overwritten from another device keeps its version before in .versions, and
one deleted from another device goes to .trash, as the applications do themselves.
"""
import calendar
import contextlib
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import secrets
import stat
import sys
import time
import unicodedata

# Bytes of one item's content: the item travels as base64 inside JSON (4/3), sealed, under the server's 64 MiB
MAX_CONTENT = 47 * 1024 * 1024
DOC_EXTS = (".odt", ".ods", ".odp", ".pdf", ".md", ".txt")
DOC_DEPTH = 8                    # folders inside ~/Documents walked
AGENDA_LOCK = ".agenda.lock"     # the lock this module takes on the agenda (the Agenda has none of its own yet)
NAME_MAX = 255                   # bytes of a file name


class Refused(Exception):
    """Not written: the content or the id is not acceptable here, or the application refused it."""


class Busy(Exception):
    """Not written now: try again at the next cycle."""


class Skipped(Refused):
    """There, but not synced: too big, unreadable, or not a regular file (a link). Never taken as deleted."""


class Entry:
    __slots__ = ("content", "meta")

    def __init__(self, content, meta=None):
        self.content = content
        self.meta = meta or {}

    def __repr__(self):
        return f"Entry({len(self.content)} bytes, {self.meta})"


# --- Small safe-file helpers ----------------------------------------------------------------

def is_dir(path):
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def is_file(path):
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def read_bytes(path, limit=MAX_CONTENT):
    """(bytes, mtime) of a regular file, never through a link; None if it is over the limit."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise OSError("not a regular file")
        if st.st_size > limit:
            return None
        return fh.read(limit + 1), st.st_mtime


def read_entry(path, limit=MAX_CONTENT):
    """The Entry of a regular file; None when nothing is there; Skipped when something is there that is not
    read (too big, unreadable, a link): it must never count as deleted."""
    try:
        got = read_bytes(path, limit)
    except FileNotFoundError:
        return None
    except OSError as e:
        if not os.path.lexists(path):
            return None
        raise Skipped(f"{os.path.basename(path)} cannot be read ({e.strerror or e})") from None
    if got is None:
        raise Skipped(f"{os.path.basename(path)} is over {MAX_CONTENT // (1024 * 1024)} MiB")
    return Entry(got[0], {"mtime": got[1]})


def write_atomic(path, data, mode=0o666):
    tmp = f"{path}.{secrets.token_hex(6)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def real_dir(path):
    """Makes the folder if it is not there; refuses a link or a file in its place."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        os.makedirs(path, exist_ok=True)
        mode = os.lstat(path).st_mode
    if not stat.S_ISDIR(mode):
        raise Refused(f"{os.path.basename(path)} is not a folder of its own")
    return path


def plain_name(name):
    """A single file name that may be written: no folder sign, not hidden, nothing invisible, not too long."""
    return (isinstance(name, str) and bool(name) and "/" not in name and "\\" not in name and "\0" not in name
            and not name.startswith(".") and name not in (".", "..")
            and not any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in name)
            and len(name.encode("utf-8", "surrogatepass")) <= NAME_MAX and not name.endswith(".tmp"))


def device_label(name):
    """A device's name as it may go inside a file name."""
    s = "".join(c for c in str(name or "") if c not in '/\\:*?"<>|' and unicodedata.category(c)[0] != "C")
    s = " ".join(s.split()).lstrip(".").strip()[:40].strip()
    return s or "another device"


def copy_name(stem, ext, from_name, k):
    label = device_label(from_name)
    return f"{stem} (from {label}){'' if k == 1 else f' ({k})'}{ext}"


def stamp():
    return time.strftime("%Y%m%d-%H%M%S")


@contextlib.contextmanager
def env(var, value):
    """The Falken applications read their folder from the environment at each call: this source's folder,
    for the length of one call."""
    old = os.environ.get(var)
    os.environ[var] = value
    try:
        yield
    finally:
        if old is None:
            os.environ.pop(var, None)
        else:
            os.environ[var] = old


# --- The Falken applications' own code ------------------------------------------------------

_APPS = {}


def falken_app(name):
    """The application's module, from the Falken copy OSYR carries (as remind.agenda_app does)."""
    if name in _APPS:
        return _APPS[name]
    from ..falkencli import LIB
    lib = os.environ.get("OSYR_FALKEN") or LIB
    apps = os.environ.get("FALKEN_APPS") or os.path.join(lib, "apps")
    path = os.path.join(apps, name, f"{name}_app.py")
    if not os.path.isfile(path):
        raise Refused(f"the Falken {name} application is not installed")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    spec = importlib.util.spec_from_file_location(f"osyr_sync_{name}_app", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _APPS[name] = module
    return module


def home():
    return os.path.expanduser("~")


def data_dir():
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.join(home(), ".local", "share"), "osyr")


# --- Notes ---------------------------------------------------------------------------------

class NotesSource:
    kind = "note"
    conflict = "copy"

    def __init__(self, root=None):
        self.root = os.path.abspath(root or os.environ.get("NOTES_DIR") or os.path.join(home(), "Notes"))

    def app(self):
        return falken_app("notes")

    def valid_id(self, iid):
        return plain_name(iid) and iid.endswith(".md") and self.app().valid_id(iid[:-3])

    def list(self):
        if not is_dir(self.root):
            return None
        app, out, self.skipped = self.app(), {}, set()
        with env("NOTES_DIR", self.root):
            for note_id in app.all_ids():  # regular .md files, not hidden, no links
                iid = note_id + ".md"
                if not plain_name(iid):
                    continue
                try:
                    e = self._read(note_id)
                except Skipped:
                    self.skipped.add(iid)
                    continue
                if e is not None:
                    out[iid] = e
        return out

    def _read(self, note_id):
        return read_entry(os.path.join(self.root, note_id + ".md"))

    def read(self, iid):
        if not self.valid_id(iid) or not is_dir(self.root):
            return None
        return self._read(iid[:-3])

    def exists(self, iid):
        """Something is there under this name (a note, or anything else): it is never taken as deleted."""
        return self.valid_id(iid) and os.path.lexists(os.path.join(self.root, iid))

    def write(self, iid, content, meta=None):
        if not self.valid_id(iid):
            raise Refused("not a note's name")
        app, note_id = self.app(), iid[:-3]
        with env("NOTES_DIR", self.root):
            try:
                real_dir(self.root)
            except OSError as e:
                raise Refused(str(e))
            path = app.path_of(note_id)
            if os.path.lexists(path) and not app.has(note_id):
                raise Refused(f"{iid} is not a file of its own (a link?)")
            if app.has(note_id):
                try:
                    now = self._read(note_id)
                except Skipped as e:
                    raise Refused(str(e)) from None
                if now is not None and now.content == content:
                    return
                app.keep_version(note_id)  # what it said before, as the application keeps it
            app.write_file(path, content)

    def delete(self, iid):
        """To the trash, as the Notes application deletes (a note already there of that name is renamed)."""
        if not self.valid_id(iid):
            raise Refused("not a note's name")
        app, note_id = self.app(), iid[:-3]
        with env("NOTES_DIR", self.root):
            if not app.has(note_id):
                return
            app.real_dir(app.trash_dir())
            if os.path.lexists(app.path_of(note_id, trash=True)):
                k = 2
                while os.path.lexists(app.path_of(f"{note_id}-{k}", trash=True)):
                    k += 1
                os.replace(app.path_of(note_id, trash=True), app.path_of(f"{note_id}-{k}", trash=True))
            os.replace(app.path_of(note_id), app.path_of(note_id, trash=True))

    def conflict_copy(self, iid, content, from_name):
        stem = iid[:-3]
        for k in range(1, 100):
            new = copy_name(stem, ".md", from_name, k)
            if not self.valid_id(new):
                raise Refused("no name for the copy")
            now = self.read(new)
            if now is not None and now.content == content:
                return new  # (already written, by a cycle cut halfway)
            if not os.path.lexists(os.path.join(self.root, new)):
                self.write(new, content)
                return new
        raise Refused("no free name for the copy")


# --- Documents ------------------------------------------------------------------------------

class DocumentsSource:
    """Files of ~/Documents, written as the Documents application does: a version before each change in
    .versions/<name>/, deletions to .trash, and never while LibreOffice has the file open."""
    kind = "doc"
    conflict = "copy"

    def __init__(self, root=None):
        self.root = os.path.abspath(root or os.environ.get("DOCUMENTS_DIR") or os.path.join(home(), "Documents"))

    def valid_id(self, iid):
        if not isinstance(iid, str) or not iid or iid.startswith("/") or len(iid.encode("utf-8", "replace")) > 1024:
            return False
        parts = iid.split("/")
        return (len(parts) <= DOC_DEPTH + 1 and all(plain_name(p) for p in parts)
                and os.path.splitext(parts[-1])[1].lower() in DOC_EXTS)

    def path(self, iid):
        if not self.valid_id(iid):
            raise Refused("not a document's name")
        p = os.path.normpath(os.path.join(self.root, *iid.split("/")))
        if not p.startswith(self.root + os.sep):
            raise Refused("outside the Documents folder")
        return p

    def list(self):
        if not is_dir(self.root):
            return None
        out, stack, self.skipped = {}, [(self.root, 0)], set()
        while stack:
            folder, depth = stack.pop()
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for n in names:
                if n.startswith(".") or n.endswith(".tmp"):
                    continue
                p = os.path.join(folder, n)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                if stat.S_ISDIR(st.st_mode):
                    if depth < DOC_DEPTH:
                        stack.append((p, depth + 1))
                elif stat.S_ISREG(st.st_mode):
                    iid = os.path.relpath(p, self.root).replace(os.sep, "/")
                    if self.valid_id(iid):
                        try:
                            e = self._read(p)
                        except Skipped:
                            self.skipped.add(iid)
                            continue
                        if e is not None:
                            out[iid] = e
        return out

    def _read(self, p):
        return read_entry(p)

    def exists(self, iid):
        try:
            return os.path.lexists(self.path(iid))
        except Refused:
            return False

    def _inside(self, p):
        """Every folder between the root and p is a real one (no link)."""
        rel = os.path.relpath(os.path.dirname(p), self.root)
        cur = self.root
        for part in [] if rel == "." else rel.split(os.sep):
            cur = os.path.join(cur, part)
            if os.path.lexists(cur) and not is_dir(cur):
                return False
        return True

    def read(self, iid):
        if not self.valid_id(iid) or not is_dir(self.root):
            return None
        p = self.path(iid)
        return self._read(p) if self._inside(p) else None

    def _make_dirs(self, p):
        real_dir(self.root)
        rel = os.path.relpath(os.path.dirname(p), self.root)
        cur = self.root
        for part in [] if rel == "." else rel.split(os.sep):
            cur = real_dir(os.path.join(cur, part))

    def _keep_version(self, p, data):
        name, ext = os.path.splitext(os.path.basename(p))
        folder = real_dir(os.path.join(real_dir(os.path.join(self.root, ".versions")), name))
        base, n = stamp(), 0
        while os.path.lexists(os.path.join(folder, f"{base}-{n:02d}{ext}")):
            n += 1
        write_atomic(os.path.join(folder, f"{base}-{n:02d}{ext}"), data)

    def busy(self, p):
        return os.path.lexists(os.path.join(os.path.dirname(p), f".~lock.{os.path.basename(p)}#"))

    def write(self, iid, content, meta=None):
        p = self.path(iid)
        if not self._inside(p):
            raise Refused("a folder on the way is a link")
        self._make_dirs(p)
        if os.path.lexists(p):
            if not is_file(p):
                raise Refused(f"{iid} is not a file of its own (a link?)")
            if self.busy(p):
                raise Busy(f"{iid} is open in LibreOffice")
            try:
                now = self._read(p)
            except Skipped as e:
                raise Refused(str(e)) from None
            if now is not None and now.content == content:
                return
            if now is not None:
                self._keep_version(p, now.content)
        write_atomic(p, content)

    def delete(self, iid):
        p = self.path(iid)
        if not self._inside(p) or not is_file(p):
            return
        if self.busy(p):
            raise Busy(f"{iid} is open in LibreOffice")
        trash = real_dir(os.path.join(self.root, ".trash"))
        name, ext = os.path.splitext(os.path.basename(p))
        dest, k = os.path.join(trash, os.path.basename(p)), 2
        while os.path.lexists(dest):
            dest = os.path.join(trash, f"{name} ({k}){ext}")
            k += 1
        os.replace(p, dest)

    def conflict_copy(self, iid, content, from_name):
        folder, base = os.path.split(iid)
        stem, ext = os.path.splitext(base)
        for k in range(1, 100):
            new = (folder + "/" if folder else "") + copy_name(stem, ext, from_name, k)
            if not self.valid_id(new):
                raise Refused("no name for the copy")
            now = self.read(new)
            if now is not None and now.content == content:
                return new
            if not os.path.lexists(self.path(new)):
                self.write(new, content)
                return new
        raise Refused("no free name for the copy")


# --- Agenda events --------------------------------------------------------------------------

class EventsSource:
    """One item per VEVENT of agenda.ics. The file is read and written with the Agenda's own code (its parser,
    its writer, its .versions); the calendar's other parts and the other events stay as they are."""
    kind = "event"
    conflict = "later_wins"
    RID = ";RECURRENCE-ID="

    def __init__(self, root=None):
        self.root = os.path.abspath(root or os.environ.get("AGENDA_DIR") or os.path.join(home(), "Calendar"))

    def app(self):
        return falken_app("agenda")

    def valid_id(self, iid):
        return (isinstance(iid, str) and bool(iid.strip()) and len(iid) <= 1000
                and not any(c in iid for c in "\r\n\0") and not iid.startswith("lines-"))

    def path(self):
        return os.path.join(self.root, "agenda.ics")

    def id_of(self, lines):
        """The item id of one VEVENT's lines; None for one without a UID (it is not synced: its id would
        change with every change)."""
        app = self.app()
        uid = app.uid_of(lines)
        if uid.startswith("lines-") and not any(l[:3].upper() == "UID" for l in lines):
            return None
        rid, depth = None, 0
        for line in lines[1:-1]:
            up = line[:6].upper()
            if up.startswith("BEGIN:"):
                depth += 1
            elif up.startswith("END:"):
                depth -= 1
            elif depth == 0 and line[:13].upper() == "RECURRENCE-ID":
                p = app.parse_line(line)
                if p:
                    rid = p[2].strip()
        return uid if rid is None else f"{uid}{self.RID}{rid}"

    def _load(self):
        """(raw text, calendar), or None when there is no Calendar folder; Refused when it cannot be read."""
        app = self.app()
        if not os.path.lexists(self.root):
            return None
        if not is_dir(self.root):
            raise Refused(f"{self.root} is not a folder of its own (a link?)")
        p = self.path()
        if not os.path.lexists(p):
            return "", app.Calendar()
        if not is_file(p):
            raise Refused("agenda.ics is not a file of its own (a link?)")
        got = read_bytes(p)
        if got is None:
            raise Refused("agenda.ics is too big")
        try:
            text = got[0].decode("utf-8")
        except UnicodeDecodeError:
            raise Refused("agenda.ics is not UTF-8")
        return text, app.parse_calendar(text)

    def _events(self, cal):
        """{id: index in cal.parts} of the VEVENTs (the first one, if two have the same id)."""
        out = {}
        for k, (kind, lines) in enumerate(cal.parts):
            if kind == "VEVENT":
                iid = self.id_of(lines)
                if iid is not None and iid not in out:
                    out[iid] = k
        return out

    def list(self):
        got = self._load()  # (Refused when it cannot be read: the engine leaves the agenda out of this cycle)
        if got is None:
            return None
        _, cal = got
        try:
            mtime = os.lstat(self.path()).st_mtime
        except OSError:
            mtime = None
        return {iid: Entry("\r\n".join(cal.parts[k][1]).encode("utf-8"),
                           {"mtime": self.changed_at(cal.parts[k][1]) or mtime})
                for iid, k in self._events(cal).items()}

    def changed_at(self, lines):
        """When the event was last changed, as it says itself: LAST-MODIFIED, else DTSTAMP (UTC, unix
        seconds); None when it says neither (then the file's time is used)."""
        app, found, depth = self.app(), {}, 0
        for line in lines[1:-1]:
            up = line[:6].upper()
            if up.startswith("BEGIN:"):
                depth += 1
            elif up.startswith("END:"):
                depth -= 1
            elif depth == 0 and up[:3] in ("LAS", "DTS"):
                p = app.parse_line(line)
                if p and p[0] in ("LAST-MODIFIED", "DTSTAMP"):
                    m = re.fullmatch(r"(\d{8}T\d{6})Z?", p[2].strip())
                    if m:
                        try:
                            found[p[0]] = calendar.timegm(time.strptime(m.group(1), "%Y%m%dT%H%M%S"))
                        except ValueError:
                            pass
        return found.get("LAST-MODIFIED") or found.get("DTSTAMP")

    def read(self, iid):
        got = self.list()
        return None if got is None else got.get(iid)

    def lines_of(self, iid, content):
        """The VEVENT's lines from an item's content: exactly one VEVENT, of this id, or Refused."""
        app = self.app()
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            raise Refused("an event that is not UTF-8")
        cal = app.parse_calendar("BEGIN:VCALENDAR\r\n" + text + "\r\nEND:VCALENDAR\r\n")
        if len(cal.parts) != 1 or cal.parts[0][0] != "VEVENT" or cal.head != app.Calendar().head:
            raise Refused("not one event")
        lines = cal.parts[0][1]
        if self.id_of(lines) != iid:
            raise Refused("an event under another event's id")
        return lines

    @contextlib.contextmanager
    def lock(self):
        """The Agenda's lock: its own if it has one, else a flock on .agenda.lock in its folder."""
        app = self.app()
        if hasattr(app, "lock"):
            # The Agenda's own lock (Falken's agenda_app.lock(): a flock on .agenda.lock, at most 10 s): ONLY it,
            # never also a flock of ours on the same file from another descriptor (they would block each other)
            app_busy = getattr(app, "Busy", None)
            busy = (app_busy,) if isinstance(app_busy, type) and issubclass(app_busy, BaseException) else ()
            try:
                with env("AGENDA_DIR", self.root), app.lock():
                    yield
            except busy as e:
                raise Busy(f"the Agenda is busy ({e})") from None
            return
        real_dir(self.root)
        fd = os.open(os.path.join(self.root, AGENDA_LOCK), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def _change(self, iid, change):
        """Reads the agenda, lets change(cal, index or None) edit it (True: save), and writes it only if the
        file is still as it was read (a program that wrote it meanwhile: read again, up to 3 times)."""
        app = self.app()
        with self.lock(), env("AGENDA_DIR", self.root):
            for _ in range(3):
                got = self._load()
                if got is None:
                    real_dir(self.root)
                    got = ("", app.Calendar())
                text, cal = got
                if not change(cal, self._events(cal).get(iid)):
                    return
                now = self._load()
                if now is not None and now[0] != text:
                    continue
                app.save(cal)
                return
        raise Busy("the agenda kept changing while it was written")

    def write(self, iid, content, meta=None):
        if not self.valid_id(iid):
            raise Refused("not an event's id")
        lines = self.lines_of(iid, content)
        app = self.app()

        def change(cal, k):
            if k is None:
                cal.parts.append(("VEVENT", lines))
                return True
            if cal.parts[k][1] == lines:
                return False
            app.keep_version(cal, [app.uid_of(lines)])  # the event as it was, in .versions (undo brings it back)
            cal.parts[k] = ("VEVENT", lines)
            return True
        self._change(iid, change)

    def delete(self, iid):
        if not self.valid_id(iid):
            raise Refused("not an event's id")
        app = self.app()

        def change(cal, k):
            if k is None:
                return False
            app.keep_version(cal, [app.uid_of(cal.parts[k][1])])
            del cal.parts[k]
            return True
        self._change(iid, change)

    def keep_aside(self, iid, content):
        """The version that lost a conflict, kept in the Agenda's .versions as if it were the calendar's (all
        the events of its UID, with this one as the loser had it): the Agenda's undo can bring it back."""
        if not self.valid_id(iid):
            raise Refused("not an event's id")
        lines = self.lines_of(iid, content)
        app = self.app()

        def change(cal, k):
            other = app.Calendar(list(cal.head), list(cal.parts))
            if k is None:
                other.parts.append(("VEVENT", lines))
            else:
                other.parts[k] = ("VEVENT", lines)
            app.keep_version(other, [app.uid_of(lines)])
            return False
        self._change(iid, change)

    def conflict_copy(self, iid, content, from_name):
        raise Refused("events are not copied: the later change wins")

    def exists(self, iid):
        return False  # (agenda.ics is read whole, or not at all: then nothing is taken as deleted)


# --- Conversations --------------------------------------------------------------------------

class ChatsSource:
    kind = "chat"
    conflict = "copy"

    def __init__(self, root=None):
        self.root = os.path.abspath(root or os.path.join(data_dir(), "chats"))

    def valid_id(self, iid):
        return plain_name(iid) and iid.endswith(".json")

    def list(self):
        if not is_dir(self.root):
            return None
        out, self.skipped = {}, set()
        for n in os.listdir(self.root):
            if self.valid_id(n):
                try:
                    e = self.read(n)
                except Skipped:
                    self.skipped.add(n)
                    continue
                if e is not None:
                    out[n] = e
        return out

    def read(self, iid):
        if not self.valid_id(iid) or not is_dir(self.root):
            return None
        return read_entry(os.path.join(self.root, iid))

    def exists(self, iid):
        return self.valid_id(iid) and os.path.lexists(os.path.join(self.root, iid))

    def write(self, iid, content, meta=None):
        if not self.valid_id(iid):
            raise Refused("not a conversation's name")
        try:
            json.loads(content.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise Refused("a conversation that is not JSON")
        os.makedirs(os.path.dirname(self.root), mode=0o700, exist_ok=True)
        real_dir(self.root)
        p = os.path.join(self.root, iid)
        if os.path.lexists(p) and not is_file(p):
            raise Refused(f"{iid} is not a file of its own (a link?)")
        write_atomic(p, content, 0o600)

    def delete(self, iid):
        """To chats/.trash (a conversation deleted on another device can be brought back by hand)."""
        if not self.valid_id(iid):
            raise Refused("not a conversation's name")
        p = os.path.join(self.root, iid)
        if is_dir(self.root) and is_file(p):
            trash = real_dir(os.path.join(self.root, ".trash"))
            dest, k = os.path.join(trash, iid), 2
            while os.path.lexists(dest):
                dest = os.path.join(trash, f"{iid[:-5]} ({k}).json")
                k += 1
            os.replace(p, dest)

    def conflict_copy(self, iid, content, from_name):
        stem = iid[:-5]
        for k in range(1, 100):
            new = copy_name(stem, ".json", from_name, k)
            if not self.valid_id(new):
                raise Refused("no name for the copy")
            now = self.read(new)
            if now is not None and now.content == content:
                return new
            if not os.path.lexists(os.path.join(self.root, new)):
                self.write(new, content)
                return new
        raise Refused("no free name for the copy")


# --- Memory notes ---------------------------------------------------------------------------

class MemorySource:
    """The notes of memory.json, held to memory.py's own rules: one line, at most MAX_CHARS, never a password,
    at most MAX_ITEMS and MAX_TOTAL together."""
    kind = "memory"
    conflict = "both"

    def __init__(self, path=None):
        self.path = os.path.abspath(path or os.path.join(data_dir(), "memory.json"))

    @staticmethod
    def id_of(text):
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]

    def valid_id(self, iid):
        return isinstance(iid, str) and re.fullmatch(r"[0-9a-f]{32}", iid) is not None

    def _raw(self):
        """The list in the file, or None when there is no file; Skipped when it cannot be read as one (it is
        then neither changed nor taken as emptied)."""
        if not os.path.lexists(self.path):
            return None
        try:
            got = read_bytes(self.path, 1024 * 1024)
            items = json.loads(got[0].decode("utf-8")) if got else None
        except (OSError, ValueError, RecursionError) as e:
            raise Skipped(f"memory.json cannot be read ({type(e).__name__})") from None
        if not isinstance(items, list):
            raise Skipped("memory.json is not a list of notes")
        return items

    def _entries(self, items):
        from .. import memory
        out = {}
        for i in items:
            if not isinstance(i, dict) or not isinstance(i.get("text"), str):
                continue
            text = memory.one_line(i["text"])[:memory.MAX_CHARS]
            if not text:
                continue
            date = memory.one_line(i.get("date") or "")[:10] if isinstance(i.get("date"), str) else ""
            iid = self.id_of(text)
            if iid not in out:
                out[iid] = Entry(json.dumps({"date": date, "text": text}, ensure_ascii=False,
                                            sort_keys=True).encode("utf-8"))
        return out

    def list(self):
        items = self._raw()
        return None if items is None else self._entries(items)

    def read(self, iid):
        return (self.list() or {}).get(iid)

    def exists(self, iid):
        return False  # (the list is whole, or the file is skipped and nothing is taken as deleted)

    def trash_path(self):
        return os.path.join(os.path.dirname(self.path), "memory-trash.json")

    TRASH_MAX = 4 * 1024 * 1024

    def _to_trash(self, notes):
        """Adds the notes to memory-trash.json, dropping the oldest to stay under 4 MiB. A trash that cannot be
        read as a list is never overwritten: it is moved aside (memory-trash.json.old-<time>) first."""
        path = self.trash_path()
        kept = []
        if os.path.lexists(path):
            if not is_file(path):
                raise Refused("memory-trash.json is not a file of its own (a link?)")
            try:
                got = read_bytes(path, 4 * self.TRASH_MAX)
                kept = json.loads(got[0].decode("utf-8")) if got else None
            except (OSError, ValueError, RecursionError):
                kept = None
            if not isinstance(kept, list):
                os.replace(path, f"{path}.old-{int(time.time())}")
                kept = []
        kept = kept + notes
        while True:
            data = json.dumps(kept, ensure_ascii=False, indent=1).encode("utf-8")
            if len(data) <= self.TRASH_MAX or len(kept) <= len(notes):
                break
            kept = kept[min(max(1, len(kept) // 10), len(kept) - len(notes)):]  # (the oldest; never the new ones)
        write_atomic(path, data, 0o600)

    def _save(self, items):
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        if os.path.lexists(self.path) and not is_file(self.path):
            raise Refused("memory.json is not a file of its own (a link?)")
        write_atomic(self.path, json.dumps(items, ensure_ascii=False, indent=1).encode("utf-8"), 0o600)

    def write(self, iid, content, meta=None):
        from .. import memory
        try:
            note = json.loads(content.decode("utf-8"))
            text, date = note["text"], note.get("date") or ""
            if not isinstance(text, str) or not isinstance(date, str):
                raise ValueError
        except (UnicodeDecodeError, ValueError, KeyError, TypeError):
            raise Refused("not a memory note")
        text = memory.one_line(text)
        if not text or len(text) > memory.MAX_CHARS or self.id_of(text) != iid:
            raise Refused("not a memory note")
        if memory.SENSITIVE.search(text):
            raise Refused("passwords, PINs, keys and card numbers are never saved")
        items = self._raw() or []
        if iid in self._entries(items):
            return
        kept = self._entries(items)
        if len(kept) >= memory.MAX_ITEMS or sum(len(json.loads(e.content)["text"]) for e in kept.values()) \
                + len(text) > memory.MAX_TOTAL:
            raise Refused("the assistant's memory is full")
        items.append({"text": text, "date": memory.one_line(date)[:10]})
        self._save(items)

    def delete(self, iid):
        from .. import memory
        items = self._raw()
        if items is None:
            return
        left = [i for i in items if not (isinstance(i, dict) and isinstance(i.get("text"), str)
                                         and self.id_of(memory.one_line(i["text"])[:memory.MAX_CHARS]) == iid)]
        if len(left) != len(items):
            # The note goes to memory-trash.json (kept, never read by the assistant), then out of the list
            gone = [i for i in items if i not in left]
            self._to_trash([{**g, "deleted": int(time.time())} for g in gone])
            self._save(left)

    def conflict_copy(self, iid, content, from_name):
        return iid  # the same text is the same note: both are already kept


def default_sources():
    """The sources of this device, from its environment."""
    return {s.kind: s for s in (NotesSource(), DocumentsSource(), EventsSource(), ChatsSource(), MemorySource())}
