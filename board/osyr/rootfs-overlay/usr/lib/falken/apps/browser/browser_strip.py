"""Browser — the strip: the person's pinned tabs and the tabs not loaded (falken-tabs; docs/BROWSER-PLAN.md 14.9).

The person's own, never the assistant's: no capability of the application, nothing in a tool's schema, a help text
or an answer the model reads. The program `falken-tabs` (OSYR's /usr/bin) runs it for the tab bar (falken-tabbar's
clicks and keys) and for the person in a terminal; it refuses to run for the assistant (its lines carry
OSYR_CHAT_SESSION; the shell guard refuses falken-tabs and falken-tabbar before that).

    falken-tabs list                    the slots, numbered in the bar's order
    falken-tabs pin <slot>|--tab <N>    keeps a tab first in the bar, with the address its page committed now
    falken-tabs unpin <slot>|--tab <N>
    falken-tabs load <slot>             starts a tab not loaded (the application's start_tab, under its lock)
    falken-tabs drop <slot>             forgets a tab not loaded (not a pinned one: unpin it first)
    falken-tabs sync                    the bar's: notes the open tabs' addresses and titles
    falken-tabs sleep --auto [...]      the bar's, when memory is short: puts to sleep the open tab that has gone
                                        longest without being on show, if one may sleep (exit 4: none may)
    falken-tabs sleep --tab <N>         puts that tab to sleep (the person's: a right button held on it)
    falken-tabs sleep on|off|status     sleeping tabs on (the default) or off, remembered

The bar gives a slot with `--check <16 hex>` (FNV-1a of its address): a strip that changed meanwhile is refused.

The strip is ~/.local/share/falken/browser/strip.json (the person's data folder: the box and the pages never see it),
0600, written whole under another name and renamed. Its slots, in the bar's order (pinned first):

    {"strip": 1, "session": "<the session's token>", "slots": [
        {"pin": true,  "address": "https://...", "site": "host", "title": "..."},          pinned, not loaded
        {"pin": false, "address": "https://...", "title": "...", "tab": "t3"}]}             open as tab t3

A pinned slot keeps the address it was pinned with (its tab may go elsewhere: closed, it comes back there); another
slot follows its tab's committed address (never a popup's, never a provisional one: cog's file of patch 0005, written
when a load commits). On the first start in a session (no token in $XDG_RUNTIME_DIR/falken/browser/strip.session)
every slot becomes a tab not loaded: the pinned ones, then at most RESTORE_MAX others (the oldest go). Nothing is
loaded until the person selects it: a tab costs 160 to 300 MB (a heavy one ~600 MB) on a laptop of 8 to 16 GB that
also runs the assistant's model.

The file is a stranger's bytes when read (another program of the person's could write it): capped, every field
checked, an address kept only when it is http(s) of a plain host, a title cleaned; a file that cannot be read as a
strip is set aside (strip.json.damaged) and the bar goes on with the open tabs. Nothing in it is ever run; an address
in it is opened only when the person selects its tab. For the bar it writes a plain copy in the bar's runtime folder
(falken-tabbar's text.h says its shape), which the bar checks again.
"""
import errno
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import time
import unicodedata
import urllib.parse

import browser_app as B
import browser_icon as I

VERSION = 1
FILE_MAX = 256 << 10      # bytes of strip.json read (a bigger file is set aside)
PINNED_MAX = 20
RESTORE_MAX = 30          # tabs not pinned that come back at a session's start (the oldest go)
SLOTS_MAX = 128           # slots kept (the bar's TB_SLOTS_MAX)
ADDRESS_MAX = 2048        # bytes of an address (the bar's TB_ADDR_MAX)
TITLE_MAX = 120           # characters of a title kept
BAR_FILE_MAX = 4200       # bytes of cog's file for the bar (the bar's TB_FILE_MAX)
TAB = re.compile(r"t[1-9][0-9]{0,8}")
HOST = re.compile(r"[A-Za-z0-9._-]+|\[[0-9A-Fa-f:.]+\]")
BAR_FILE = re.compile(rb"falken-browser-bar 1\npid ([1-9][0-9]{0,7})\nview (page|popup)\n"
                      rb"(?:keep((?: (?:audio|typed|popup|cert))+)\n)?address ([\x21-\x7e]*)\n")
KEEP_WORDS = ("audio", "typed", "popup", "cert")   # (in cog's order, each once: 0005's "keep" line)
# In a title, as the bar's tb_clean does: controls (C0, DEL, C1, line and paragraph separators) are spaces;
# direction marks and overrides, zero-width and other invisible characters are taken out
CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")
INVISIBLE = re.compile("[\u00ad\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u200b-\u200f\u202a-\u202e"
                       "\u2060-\u206f\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufff8\U000e0000-\U000e0fff]")


class StripError(Exception):
    def __init__(self, code, say):
        super().__init__(say)
        self.code, self.say = code, say


def log(line):
    """One line on stderr (the bar's log, browser-bar.err, when the bar started this): never an address or title."""
    print(f"falken-tabs: {time.strftime('%Y-%m-%dT%H:%M:%S')} {line}", file=sys.stderr, flush=True)


def notice(title, body):
    try:
        sys.path.insert(0, "/usr/lib/osyr")
        from osyr import notify
        notify.send(title, body, "normal", app="OSYR browser")
    except Exception:  # noqa: BLE001 (a notice is a help: the log has the line already)
        pass


# --- What a slot may hold -------------------------------------------------------------------------------------------

def web_address(a):
    """The address when it is an http(s) address of a plain host the strip may keep (printable ASCII, no user name or
    password, at most ADDRESS_MAX bytes), without its fragment; else None. The query is kept: a page restored needs
    it."""
    if not isinstance(a, str) or not 0 < len(a) <= ADDRESS_MAX or not all("\x21" <= c <= "\x7e" for c in a):
        return None
    a = a.split("#", 1)[0]   # (a fragment is never kept: a page's own place, often a token)
    if not a.lower().startswith(B.WEB_SCHEMES):
        return None
    try:
        parts = urllib.parse.urlsplit(a)
        parts.port  # noqa: B018 (raises for a port that is not one)
    except ValueError:
        return None
    if "@" in parts.netloc or not parts.netloc or not HOST.fullmatch(host_of(a) or ""):
        return None
    return a


def host_of(a):
    """The host of an http(s) address (no port), as the address line draws it, or ''."""
    netloc = a.split("://", 1)[1].split("/", 1)[0].split("?", 1)[0].split("#", 1)[0] if "://" in a else ""
    if netloc.startswith("["):
        return netloc[:netloc.find("]") + 1] if "]" in netloc else netloc
    return netloc.split(":", 1)[0]


def clean_title(t):
    if not isinstance(t, str):
        return ""
    t = INVISIBLE.sub("", CONTROL.sub(" ", unicodedata.normalize("NFC", t[:4 * TITLE_MAX])))
    t = "".join(c for c in t if unicodedata.category(c) not in ("Cs", "Co", "Cn"))
    t = " ".join(t.split())
    return t if len(t) <= TITLE_MAX else t[:TITLE_MAX - 1] + "…"


def check_of(address):
    """FNV-1a (64 bits) of the address's bytes, as the bar computes it (tb_address_check)."""
    h = 0xcbf29ce484222325
    for b in address.encode("ascii"):
        h = ((h ^ b) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return f"{h:016x}"


def kept_title(slot, title):
    """A slot's title as the history keeps one: none for a page whose address has a query (a search page's title is
    the words searched), unless the person pinned it."""
    return clean_title(title) if slot["pin"] or "?" not in slot["address"] else ""


SLOT_ID = re.compile(r"[0-9a-f]{12}")


def new_id(slots):
    while True:
        i = secrets.token_hex(6)
        if all(x.get("id") != i for x in slots):
            return i


def valid_slot(d, bindings):
    """A slot of the file as the strip keeps it, or None. `bindings`: whether its tab (t<N>) is of this session."""
    if not isinstance(d, dict) or not isinstance(d.get("pin", False), bool):
        return None
    slot = {"pin": d.get("pin", False), "address": web_address(d.get("address")) or ""}
    slot["title"] = kept_title(slot, d.get("title"))
    if isinstance(d.get("id"), str) and SLOT_ID.fullmatch(d["id"]):
        slot["id"] = d["id"]
    tab = d.get("tab")
    if bindings and isinstance(tab, str) and TAB.fullmatch(tab):
        slot["tab"] = tab
    elif d.get("asleep") is True:
        slot["asleep"] = True   # (put to sleep to free memory: its engine ended, the slot kept, 14.12)
    if slot["pin"]:
        if not slot["address"]:
            return None
        slot["site"] = host_of(slot["address"])
    elif not slot["address"] and "tab" not in slot:
        return None   # (a tab not loaded needs its address)
    return slot


def capped(slots):
    """The pinned slots first (at most PINNED_MAX), then the others, SLOTS_MAX in all (the oldest not loaded go); each
    with an id of its own (the bar acts on a slot by it)."""
    seen = set()
    for x in slots:
        if x.get("id") in seen or not x.get("id"):
            x["id"] = new_id(slots)
        seen.add(x["id"])
    pinned = [s for s in slots if s["pin"]][:PINNED_MAX]
    others = [s for s in slots if not s["pin"]]
    while len(pinned) + len(others) > SLOTS_MAX:
        old = next((i for i, s in enumerate(others) if "tab" not in s), 0)
        others.pop(old)
    return pinned + others


# --- The files ------------------------------------------------------------------------------------------------------

def strip_path():
    return os.path.join(B.data_dir(), "strip.json")


def session():
    """(this session's token, whether it was made now: the browser's first start in this session)."""
    path = os.path.join(B.runtime_dir(), "strip.session")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            token = fh.read(64).decode("ascii", "replace").strip() \
                if stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() else ""
        if re.fullmatch(r"[0-9a-f]{32}", token):
            return token, False
    except OSError:
        pass
    token = secrets.token_hex(16)
    write_whole(path, (token + "\n").encode())
    return token, True


DAMAGED_MAX = 5   # damaged files kept (strip.json.damaged-1 to -5): the oldest goes for a new one


def set_aside(path, why):
    names = [f"{path}.damaged-{i}" for i in range(1, DAMAGED_MAX + 1)]
    free = [n for n in names if not os.path.lexists(n)]
    if not free:
        free = [min(names, key=lambda n: os.lstat(n).st_mtime)]
    try:
        os.replace(path, free[0])
        log(f"strip.json set aside as {os.path.basename(free[0])} ({why}): the bar goes on with the open tabs")
    except OSError as e:
        log(f"strip.json could not be set aside ({why}): {type(e).__name__}")


def load(token):
    """The slots of strip.json (checked; [] when there is none), with their tabs only if it is of this session."""
    path = strip_path()
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return []
    except OSError as e:
        if e.errno == errno.ELOOP:   # (a link: never followed)
            set_aside(path, "not a file of its own")
            return []
        # (it cannot be read now: no descriptor left, no right, a signal. Nothing is written over it)
        raise StripError("STRIP_UNREADABLE", "The list of tabs could not be read now: nothing was changed.")
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            set_aside(path, "not a file of its own")
            return []
        raw = fh.read(FILE_MAX + 1)
    if len(raw) > FILE_MAX:
        set_aside(path, "too big")
        return []
    try:
        d = json.loads(raw.decode("utf-8"), parse_constant=lambda c: None)
    except (UnicodeDecodeError, ValueError, RecursionError):
        set_aside(path, "not JSON")
        return []
    if not isinstance(d, dict) or d.get("strip") != VERSION or not isinstance(d.get("slots"), list):
        set_aside(path, "not a strip")
        return []
    bindings = d.get("session") == token
    slots = [s for s in (valid_slot(x, bindings) for x in d["slots"]) if s]
    if len(slots) < len(d["slots"]):
        log(f"{len(d['slots']) - len(slots)} slots of strip.json left out (not of a strip's shape)")
    return capped(slots)


def stale_temporaries(path):
    """Takes away the temporary files beside `path` of writers that ended (a crash, a power cut, between write and
    rename): <name>.<pid>.<hex>.tmp whose pid is not running."""
    d, base = os.path.split(path)
    pat = re.compile(re.escape(base) + r"\.([1-9][0-9]{0,9})\.[0-9a-f]{8}\.tmp")
    try:
        names = os.listdir(d)
    except OSError:
        return
    for n in names:
        m = pat.fullmatch(n)
        if m and not os.path.exists(f"/proc/{m.group(1)}"):
            try:
                os.unlink(os.path.join(d, n))
            except OSError:
                pass


def write_whole(path, data, mode=0o600):
    stale_temporaries(path)
    tmp = f"{path}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def icons_dir(pinned=False):
    """The site icons (browser_icon.py): the cache, and the pinned tabs' own copies (never fetched again)."""
    return I.places()["pinned" if pinned else "cache"]


def icon_name(s, keys=None):
    """The slot's icon for the bar: "c<key>" (in the cache) or "p<key>" (its pinned copy), for an https site; else
    "-". The bar reads it when it is there (a fetch may bring it later) and draws the site's letter tile when not.
    The key is an HMAC of the site with the store's secret: no secret yet, no icon."""
    origin = I.origin_of(s["address"])
    if not origin:
        return "-"
    keys = {} if keys is None else keys
    if s["pin"] not in keys:
        keys[s["pin"]] = I.secret_of(icons_dir(s["pin"]), make=False)
    secret = keys[s["pin"]]
    return ("p" if s["pin"] else "c") + I.key_of(origin, secret) if secret else "-"


def bar_copy(slots):
    """The strip as the bar reads it (falken-tabbar's text.h): one line a slot (save gave each its id)."""
    lines, keys = ["falken-browser-strip 3\n"], {}
    for s in slots:
        n = int(s["tab"][1:]) if s.get("tab") else 0
        title = s.get("title", "").replace("\n", " ")
        flags = int(s["pin"]) | (2 if s.get("asleep") and not n else 0)
        lines.append(f"slot {s['id']} {flags} {n} {icon_name(s, keys)} {s['address'] or '-'} {title}\n")
    return "".join(lines).encode("utf-8")


def pinned_icons(slots):
    """The pinned copies no pinned slot names any more go."""
    d = icons_dir(True)
    secret = I.secret_of(d, make=False)
    keep = {I.key_of(o, secret) for o in (I.origin_of(s["address"]) for s in slots if s["pin"]) if o} if secret \
        else set()
    try:
        names = os.listdir(d)
    except OSError:
        return
    for n in names:
        if n != I.SECRET and n not in keep:
            try:
                os.unlink(os.path.join(d, n))
            except OSError:
                pass


def pin_icon(address):
    """At pinning: the icon then in the cache for the site is copied for the pinned tab (a later pin copies it
    again; never fetched for it)."""
    origin = I.origin_of(address)
    cache_secret = I.secret_of(icons_dir(), make=False) if origin else None
    data = I.read_icon(os.path.join(icons_dir(), I.key_of(origin, cache_secret))) if cache_secret else None
    if data:
        d = I.private_dir(icons_dir(True))
        I.write_whole(os.path.join(d, I.key_of(origin, I.secret_of(d))), data)


def fetch_icons(slots):
    """The icons of the open tabs' committed https sites not in the cache, fetched in the background (browser_icon
    worker: detached, one at a time, its own limits). Never while the history is paused, nor with a proxy (this
    process's environment is the session's; the worker's own is empty: the decision goes to it)."""
    proxy = I.proxied()
    if history_paused() or proxy:
        return
    where = I.places()
    secret = I.secret_of(I.private_dir(where["cache"]))
    if not secret:
        return
    known = I.load_failed(where["failed"])
    origins = []
    for s in slots:
        o = I.origin_of(s["address"]) if s.get("tab") else None
        if o and o not in origins and I.due(where["cache"], I.key_of(o, secret), known):
            origins.append(o)
    if not origins:
        return
    env = I.clean_env({k: os.environ.get(k) for k in ("HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR")})
    try:
        subprocess.Popen([sys.executable, "-I", "-B", I.__file__, "worker",
                          json.dumps({"origins": origins[:I.ORIGINS_MAX], "proxy": proxy})],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, env=env,
                         start_new_session=True, close_fds=True)
    except OSError as e:
        log(f"site icons not fetched: {type(e).__name__}")


def save(slots, token, before=None):
    """Writes strip.json (when it changed) and the bar's copy (when it differs)."""
    slots[:] = capped(slots)
    data = json.dumps({"strip": VERSION, "session": token, "slots": slots}, ensure_ascii=False, indent=1).encode()
    if data != before:
        B.private_dir(B.data_dir())
        write_whole(strip_path(), data)
    copy = bar_copy(slots)
    path = os.path.join(B.runtime_dir("browser-bar"), "strip")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as fh:
            same = fh.read(len(copy) + 1) == copy
    except OSError:
        same = False
    if not same:
        write_whole(path, copy)
    pinned_icons(slots)
    return data


def restored(slots):
    """A session's start: every slot a tab not loaded; the pinned ones, then the RESTORE_MAX latest others."""
    for s in slots:
        s.pop("tab", None)
        s.pop("asleep", None)   # (a new session: every tab not loaded is the same)
    return [s for s in slots if s["pin"]][:PINNED_MAX] + [s for s in slots if not s["pin"] and s["address"]][-RESTORE_MAX:]


def current():
    """(token, slots, the file's bytes as read back, for save's comparison): restored first on a session's start."""
    token, new = session()
    slots = load(token)
    if new:
        slots = restored(slots)
        log(f"a new session: {len(slots)} tabs not loaded")
        return token, slots, None
    try:
        with open(strip_path(), "rb") as fh:
            before = fh.read(FILE_MAX + 1)
    except OSError:
        before = None
    return token, slots, before


# --- The open tabs --------------------------------------------------------------------------------------------------

def open_tabs():
    """{tab: its engine's pid} of the tabs whose engine runs (the application's list; read here, never changed)."""
    out = {}
    for t in B.load_tabs()["tabs"]:
        if isinstance(t, dict) and isinstance(t.get("id"), str) and TAB.fullmatch(t["id"]) and B.alive(t.get("pid")):
            out[t["id"]] = t["pid"]
    return out


def engine_view(tab, pid):
    """(view, address) from cog's file for the bar of this tab (patch 0005), when it names this engine's pid; the
    address committed by the view on show ("" when none yet). None otherwise."""
    try:
        fd = os.open(os.path.join(B.runtime_dir("browser-bar"), tab), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fh.fileno())
        raw = fh.read(BAR_FILE_MAX + 1) if stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() else b""
    m = bar_match(raw)
    if not m or int(m.group(1)) != pid:
        return None
    return m.group(2).decode(), m.group(4).decode("ascii")


def bar_match(raw):
    """cog's file for the bar, matched; None for any other shape (a keep word out of its order or twice too)."""
    m = BAR_FILE.fullmatch(raw) if len(raw) <= BAR_FILE_MAX else None
    if m and m.group(3):
        words = m.group(3).decode().split()
        if words != [w for w in KEEP_WORDS if w in words]:
            return None
    return m


def engine_keep(tab, pid):
    """What keeps tab t<N> awake by cog's file (patch 0005's "keep" words: audio, typed, popup, cert, and "popup"
    for a page's window on show); None when the file is not there or not this engine's (then nothing is known: the
    tab is kept awake)."""
    try:
        fd = os.open(os.path.join(B.runtime_dir("browser-bar"), tab), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fh.fileno())
        raw = fh.read(BAR_FILE_MAX + 1) if stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() else b""
    m = bar_match(raw)
    if not m or int(m.group(1)) != pid:
        return None
    words = set(m.group(3).decode().split()) if m.group(3) else set()
    if m.group(2) == b"popup":
        words.add("popup")
    return words


def titles(tree, tabs):
    """{tab: its page's title} from the engines' own windows in sway's tree ("[site] title", patch 0002)."""
    out, stack = {}, [(tree, 0)]
    while stack:
        n, depth = stack.pop()
        if not isinstance(n, dict) or depth > 200:
            continue
        t = B.tab_of(n, tabs)
        if t and t not in out and isinstance(n.get("name"), str):
            name = n["name"][:4096]
            out[t] = name[name.rfind("]") + 1:] if name.startswith("[") and "]" in name else name
        stack.extend((c, depth + 1) for c in B.children(n))
    return out


def crashed(tab):
    """Whether tab t<N>'s engine ended without taking its file for the bar away (cog does at exit: a window closed by
    the person, or a tab the application closed, leaves none): a crash, or a kill. The bar sets such a file aside as
    c<N>; either name, naming a process that is not running. The files are taken away here."""
    found = False
    d = B.runtime_dir("browser-bar")
    for name in (tab, "c" + tab[1:]):
        path = os.path.join(d, name)
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            continue
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            raw = fh.read(BAR_FILE_MAX + 1) if stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() else b""
        m = bar_match(raw)
        if m and not os.path.exists(f"/proc/{int(m.group(1))}"):
            found = True
        try:
            os.unlink(path)
        except OSError:
            pass
    return found


# --- When memory runs out (OSYR's docs/ARCHITECTURE.md, "When memory runs out") ---------------------------------------
# A tab's engine ended by the kernel's OOM killer or by systemd-oomd is ended whole (its scope's OOMPolicy=kill, or
# oomd's kill of the scope): cog never takes its file for the bar away, so crashed() finds it and the tab stays, not
# loaded, as after any crash. Whether memory was the cause: the kernel's count of OOM kills (/proc/vmstat oom_kill)
# went up since the last sync, or memory pressure is still high (oomd acts on sustained pressure).

VMSTAT = "/proc/vmstat"
PRESSURE = "/proc/pressure/memory"
PRESSURE_SHORT = 10.0     # % of the last 10 s some program waited for memory (oomd ends a tab at 40 % for 15 s)


def oom_kills():
    try:
        with open(VMSTAT) as fh:
            for line in fh:
                if line.startswith("oom_kill "):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return None


def pressure():
    """The share of the last 10 seconds in which some program waited for memory (PSI's some avg10), or 0."""
    try:
        with open(PRESSURE) as fh:
            for line in fh:
                if line.startswith("some "):
                    return float(dict(w.split("=", 1) for w in line.split()[1:])["avg10"])
    except (OSError, ValueError, KeyError):
        pass
    return 0.0


def memory_short():
    """(was memory short since the last sync, the kernel's new OOM kills, the pressure now). Notes the count in the
    browser's runtime folder (oom-kills) for the next sync."""
    now, path, before = oom_kills(), None, None
    try:
        path = os.path.join(B.runtime_dir(), "oom-kills")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd) as fh:
            before = int(fh.read(32).strip())
    except (OSError, ValueError, B.BrowserError):
        pass
    if path and now is not None and now != before:
        try:
            write_whole(path, f"{now}\n".encode())
        except OSError:
            pass
    kills = max(0, now - before) if now is not None and before is not None else 0
    p = pressure()
    return (kills > 0 or p >= PRESSURE_SHORT), kills, p


def tell_ended(ended, short):
    """Tabs whose engine ended without being closed: a line in the bar's log each (fixed words, the tab's number), and
    when memory was short one notice for the person: a page was closed to free memory, its tab stays in the bar (the
    site named only when the bar shows it: one tab with an address)."""
    was_short, kills, p = short
    for tab, _s in ended:
        why = "memory ran short" if was_short else "no memory shortage seen (a crash)"
        log(f"tab {tab} ended: {why} (kernel OOM kills {kills}, memory pressure {p:.0f}%)")
    if not was_short:
        return
    sites = [host_of(s["address"]) for _t, s in ended if s.get("address")]
    if len(ended) == 1:
        title = "A page was closed to free memory"
        body = (f"{sites[0]}: its" if sites and sites[0] else "Its") + " tab stays in the bar; select it to load it again."
    else:
        title = f"{len(ended)} pages were closed to free memory"
        body = "Their tabs stay in the bar; select one to load it again."
    notice(title, body)


def order_for_memory(tree, tabs):
    """Each open tab's place when memory runs out: the tab on show at TAB_SHOWN, the others at TAB_HIDDEN (they go
    first), but a tab not on show that cog's file says to keep awake (sound playing, something typed and not sent, a
    page's window open, a certificate yes: the "keep" words, which also keep it from being put to sleep) stays at
    TAB_SHOWN, so that the kernel ends a tab the bar would have put to sleep first. Only processes not there already
    are written."""
    try:
        wins = B.tab_windows(tree, tabs)[0]
    except (TypeError, AttributeError):
        return
    failed = foreign = 0
    for tab, pid in tabs.items():
        kept = wins.get(tab, {}).get("shown") or engine_keep(tab, pid)
        f, o = B.place_engine(pid, B.TAB_SHOWN if kept else B.TAB_HIDDEN)
        failed, foreign = failed + f, foreign + o
    if failed:
        log(f"memory order: {failed} engine processes not moved ({foreign} not the person's to move)")


def page_address(tab, pid, slot=None):
    """The web address the tab's page committed (a popup on show: the page's last one, kept in its slot), or ''."""
    view = engine_view(tab, pid)
    if view and view[0] == "page":
        return web_address(view[1]) or ""
    return (slot or {}).get("address", "") if slot and not slot["pin"] else ""


def history_paused():
    try:
        return os.path.exists(B.history_paused_path())
    except B.BrowserError:
        return False


def forget_unpinned():
    """The browsing history cleared, or paused: the strip forgets the tabs it keeps for a restore (the pinned ones
    stay). Called by the application's history_clear and history_pause; their answers do not change."""
    with B.tabs_lock():
        token, slots, before = current()
        save([s for s in slots if s["pin"]], token, before)
        # (the icons of the sites seen go too, a running fetch ended first; the pinned tabs' own copies stay)
        I.clear_cache(I.places())


def sync():
    """The bar's: notes the open tabs in the strip (a new tab at the end, a closed one forgotten: a pinned one is not
    loaded again), with their committed addresses and titles. A tab whose engine crashed stays, not loaded, with its
    last committed address (the person selects it to load it again; nothing restarts it by itself). Without sway's
    tree (the session may be ending) a tab that is not running is not forgotten."""
    token, slots, before = current()
    paused = history_paused()
    if paused:   # (while the history is paused, no tab but a pinned one is kept)
        slots = [s for s in slots if s["pin"]]
    tabs = open_tabs()
    tree = B.sway_get("get_tree") if B.sway_ready() else None
    sway_ok = isinstance(tree, dict)
    named = titles(tree, tabs) if sway_ok else {}
    kept, bound, ended = [], set(), []
    short = memory_short()
    for s in slots:
        tab = s.get("tab")
        if tab:
            s.pop("asleep", None)
            if tab in tabs and tab not in bound:
                bound.add(tab)
                if not s["pin"]:
                    s["address"] = page_address(tab, tabs[tab], s) or s["address"]
                if tab in named:
                    s["title"] = kept_title(s, named[tab])
            elif sway_ok or tab in bound:
                crash = tab not in bound and crashed(tab)
                if crash:
                    ended.append((tab, s))
                if not s["pin"] and (not crash or not s["address"]):
                    continue   # (the tab closed)
                del s["tab"]
        kept.append(s)
    if ended:
        tell_ended(ended, short)
    if sway_ok:
        order_for_memory(tree, tabs)
    for tab in [] if paused else sorted(set(tabs) - bound, key=lambda t: int(t[1:])):
        s = {"pin": False, "address": page_address(tab, tabs[tab]), "tab": tab}
        s["title"] = kept_title(s, named.get(tab, ""))
        kept.append(s)
    save(kept, token, before)
    fetch_icons(kept)


# --- The person's commands ------------------------------------------------------------------------------------------

def slot_at(slots, number, check, slot_id=None):
    """A slot by its number (falken-tabs list's, a person in a terminal) or by its id (the bar's: a place may have
    changed meanwhile)."""
    if slot_id is not None:
        s = next((x for x in slots if x.get("id") == slot_id), None)
        if s is None:
            raise StripError("STRIP_CHANGED", "The tabs changed meanwhile: nothing was done.")
    elif not isinstance(number, int) or not 1 <= number <= len(slots):
        raise StripError("NO_SUCH_SLOT", f"There are {len(slots)} tabs in the strip: falken-tabs list numbers them.")
    else:
        s = slots[number - 1]
    if check is not None and (not s["address"] or check_of(s["address"]) != check):
        raise StripError("STRIP_CHANGED", "The tabs changed meanwhile: nothing was done.")
    return s


def slot_of_tab(slots, tab, tabs):
    if tab not in tabs:
        raise StripError("NO_SUCH_TAB", "That tab is not open.")
    s = next((s for s in slots if s.get("tab") == tab), None)
    if s is None:
        s = {"pin": False, "address": page_address(tab, tabs[tab]), "title": "", "tab": tab}
        slots.append(s)
    return s


def pin(slots, s, tabs, check=None):
    """Pins the slot at the address its tab's page committed. With `check` (the bar's, for a loaded tab: the address
    it drew), only if the page is still at that address: a page that went elsewhere meanwhile (a redirect on a
    timer) is not pinned."""
    if s["pin"]:
        return "It is pinned already."
    if sum(1 for x in slots if x["pin"]) >= PINNED_MAX:
        raise StripError("TOO_MANY_PINNED", f"{PINNED_MAX} tabs are pinned already: unpin one first.")
    tab = s.get("tab")
    if check is not None and tab in tabs:
        view = engine_view(tab, tabs[tab])
        if not view or view[0] != "page" or check_of(view[1]) != check:
            raise StripError("PAGE_CHANGED", "The page changed before it was pinned: nothing was pinned. Look at "
                                             "the tab, then pin it again.")
    # the address the tab's page committed now (never one on its way; a popup on show: the page's own)
    address = page_address(tab, tabs[tab], s) if tab in tabs else s["address"]
    if not web_address(address):
        raise StripError("NOT_A_WEB_PAGE", "Only a web page (http or https) can be pinned: this tab has none yet.")
    slots.remove(s)
    s.update(pin=True, address=address, site=host_of(address))
    pin_icon(address)
    slots.insert(sum(1 for x in slots if x["pin"]), s)
    return f"Pinned: {s['site']}."


def unpin(slots, s):
    if not s["pin"]:
        return "It is not pinned."
    slots.remove(s)
    s["pin"] = False
    s.pop("site", None)
    slots.insert(sum(1 for x in slots if x["pin"]), s)
    return "Unpinned."


def load_slot(slots, s, tabs):
    """Starts the slot's tab (the application's start_tab, under its lock: held by the caller) or shows it."""
    tab = s.get("tab")
    if tab in tabs:
        B.show_tab(tab, switch=True)
        return "Shown."
    url = web_address(s["address"])
    if not url:
        raise StripError("NOT_A_WEB_PAGE", "That tab has no web address to load.")
    if not os.environ.get("WAYLAND_DISPLAY"):
        raise StripError("NO_SCREEN", "Run it from the graphical session.")
    try:
        if not B.shutil.which(B.cog()):
            raise B.BrowserError("NOT_INSTALLED", "This system has no browser engine (cog).")
        tab = B.start_tab_locked(url)
    except B.BrowserError as e:
        raise StripError(e.code, str(e))
    if B.engine_gone(tab):
        raise StripError("NOT_STARTED", "The tab did not start (its engine ended at once).")
    s["tab"] = tab
    s.pop("asleep", None)
    return "Loaded."


# --- Sleeping tabs (docs/BROWSER-PLAN.md 14.12) ----------------------------------------------------------------------
#
# When memory runs short (the bar reads the kernel's figures: package/falken-tabbar/src/mem.c) it runs `falken-tabs
# sleep --auto`, which puts ONE open tab to sleep: its engine ended (by the pid the application recorded, checked as
# its own cog), its slot kept with its committed address and title, marked asleep; selecting it loads it again. The
# tab chosen is the one that has gone longest without being on show. Never put to sleep: the tab on show, the
# assistant's current tab, a tab on show in the last SLEEP_RECENT seconds (or started in them), one whose cog says
# "keep" (sound playing, the person typed into it since its last load, a page's window open, a certificate yes kept),
# one whose cog file cannot be read (nothing is known), one not on workspace 2 or in the scratchpad (the person put
# it elsewhere), one with no web address to load again, and, while the history is paused, one not pinned (its slot
# would not be kept). The assistant's list of tabs is the running engines': a sleeping tab is not in it.

SLEEP_RECENT = 300        # seconds: a tab on show within them is never put to sleep by itself
SHOWN_FILE_MAX = 4096     # bytes of the bar's "shown" file read
SHOWN_LINE = re.compile(rb"t([1-9][0-9]{0,8}) ([1-9][0-9]{0,11})")


def sleep_conf_path():
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "falken", "browser-sleep.conf")


def sleep_on():
    """Sleeping tabs are on unless the person turned them off ("sleep off", read by the bar too)."""
    try:
        fd = os.open(sleep_conf_path(), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return True
    with os.fdopen(fd, "rb") as fh:
        return fh.read(64) != b"sleep off\n"


def set_sleep(on):
    path = sleep_conf_path()
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    write_whole(path, b"sleep on\n" if on else b"sleep off\n")


def shown_times():
    """{tab: when it was last on show (seconds since 1970)} from the bar's "shown" file (a file of this user's, of
    its shape; any line of another shape is left out)."""
    try:
        fd = os.open(os.path.join(B.runtime_dir("browser-bar"), "shown"), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except (OSError, B.BrowserError):
        return {}
    with os.fdopen(fd, "rb") as fh:
        st = os.fstat(fh.fileno())
        raw = fh.read(SHOWN_FILE_MAX + 1) if stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() else b""
    lines = raw.split(b"\n")
    if len(raw) > SHOWN_FILE_MAX or not lines or lines[0] != b"falken-browser-shown 1":
        return {}
    out = {}
    for line in lines[1:]:
        m = SHOWN_LINE.fullmatch(line)
        if m:
            out["t" + m.group(1).decode()] = int(m.group(2))
    return out


def engine_started(pid):
    """When a process started, in seconds since 1970, or None."""
    ticks = B.start_time(pid)
    try:
        with open("/proc/stat", "rb") as fh:
            boot = next(int(line.split()[1]) for line in fh if line.startswith(b"btime "))
    except (OSError, StopIteration, ValueError, IndexError):
        return None
    return None if ticks is None else boot + ticks / os.sysconf("SC_CLK_TCK")


def sleep_choice(cands, now):
    """(the candidate to put to sleep or None, {reason: how many were kept awake by it}). Each candidate: tab,
    on_show, placed (on workspace 2 or in the scratchpad), current, keep (cog's words, None: unknown), last (when it
    was last on show or started), address (it has a web address to load again), paused (the history is paused and
    it is not pinned)."""
    kept, free = {}, []
    for c in cands:
        why = ("on show" if c["on_show"] else "current" if c["current"] else "elsewhere" if not c["placed"]
               else "unknown" if c["keep"] is None else next((w for w in KEEP_WORDS if w in c["keep"]), None)
               or ("recent" if now - c["last"] < SLEEP_RECENT else "no address" if not c["address"]
                   else "paused" if c["paused"] else None))
        if why:
            kept[why] = kept.get(why, 0) + 1
        else:
            free.append(c)
    return (min(free, key=lambda c: (c["last"], int(c["tab"][1:]))) if free else None), kept


def candidates(slots, tabs):
    """The open tabs as sleep_choice sees them; None without sway's tree (nothing is put to sleep then)."""
    tree = B.sway_get("get_tree") if B.sway_ready() else None
    if not isinstance(tree, dict):
        return None
    wins, _ = B.tab_windows(tree, tabs)
    cur, shown, paused, now = B.load_tabs().get("current"), shown_times(), history_paused(), time.time()
    out = []
    for tab, pid in tabs.items():
        s = next((x for x in slots if x.get("tab") == tab), None)
        started = engine_started(pid)
        out.append({"tab": tab, "pid": pid, "slot": s, "on_show": bool(wins.get(tab, {}).get("shown")),
                    "placed": tab in wins, "current": tab == cur, "keep": engine_keep(tab, pid),
                    "last": max(shown.get(tab, 0), started if started is not None else now),
                    "address": bool(web_address(page_address(tab, pid, s) or (s or {}).get("address", ""))),
                    "paused": paused and not (s and s["pin"])})
    return out


def sleep_tab(slots, tab, pid, on_show=None):
    """Ends tab t<N>'s engine (the pid the application recorded, checked as its own cog) and keeps its slot, asleep.
    The caller holds the lock. on_show: the tab on show, the assistant's current one if this one was."""
    if not B.alive(pid):
        raise StripError("NO_SUCH_TAB", "That tab is not open.")
    s = slot_of_tab(slots, tab, {tab: pid})
    if history_paused() and not s["pin"]:
        raise StripError("HISTORY_PAUSED", "While the history is paused only a pinned tab can sleep (another one "
                                           "would not be kept).")
    address = page_address(tab, pid, s) or s["address"]
    if not web_address(address):
        raise StripError("NOT_A_WEB_PAGE", "A tab with no web address cannot sleep: it could not be loaded again.")
    if not s["pin"]:
        s["address"] = address
    B.end_engine(pid)
    st = B.load_tabs()
    st["tabs"] = [t for t in st["tabs"] if not (isinstance(t, dict) and t.get("id") == tab)]
    if st.get("current") == tab:   # (the assistant's next numbered action is refused: it reads the page again)
        st["current"] = on_show if on_show and on_show != tab else st["tabs"][-1]["id"] if st["tabs"] else None
    B.save_tabs(st)
    B.bar_file(tab)
    s.pop("tab", None)
    s["asleep"] = True
    return s


def sleep_auto(slots, tabs, figures):
    """The bar's, memory being short: one tab to sleep, or StripError NONE_TO_SLEEP."""
    if not sleep_on():
        raise StripError("NONE_TO_SLEEP", "Sleeping tabs are off.")
    cands = candidates(slots, tabs)
    if cands is None:
        raise StripError("NONE_TO_SLEEP", "No view of the windows (sway): no tab is put to sleep.")
    c, kept = sleep_choice(cands, time.time())
    said = ", ".join(f"{k} {v}" for k, v in sorted(kept.items())) or "no other tab"
    if c is None:
        log(f"sleep: none may sleep ({said}); {figures}")
        raise StripError("NONE_TO_SLEEP", "No tab may be put to sleep now.")
    s = sleep_tab(slots, c["tab"], c["pid"])   # (never the current one: sleep_choice keeps it awake)
    log(f"sleep: slot {s.get('id', '?')} ({c['tab']}) asleep, memory short: {int(time.time() - c['last'])} s since "
        f"on show; {figures}; kept awake: {said}")
    return "Asleep."


def sleep_by_hand(slots, tabs, tab):
    """The person's (a right button held on a tab of the bar): any open tab but the one on show, and but one that
    keeps work not sent ("typed", "popup": refused with a notice saying why)."""
    if tab not in tabs:
        raise StripError("NO_SUCH_TAB", "That tab is not open.")
    tree = B.sway_get("get_tree") if B.sway_ready() else None
    if not isinstance(tree, dict):
        raise StripError("NO_SWAY", "No view of the windows (sway): the tab was not put to sleep.")
    wins = B.tab_windows(tree, tabs)[0]
    if wins.get(tab, {}).get("shown"):
        raise StripError("ON_SHOW", "The tab on show stays awake: show another tab first.")
    # (what would be lost: a form typed into or chosen in, not sent, or a page's own window open; sound and a
    # certificate in use are the person's to end, nothing of theirs is lost)
    keep = engine_keep(tab, tabs[tab]) or set()
    if "typed" in keep:
        raise StripError("KEPT_AWAKE", "This tab has something typed or chosen in a page that is not sent yet: "
                                       "sleeping would lose it. Send it or close the tab.")
    if "popup" in keep:
        raise StripError("KEPT_AWAKE", "This tab has a page's own window open: sleeping would lose it. Close that "
                                       "window first.")
    s = sleep_tab(slots, tab, tabs[tab], next((t for t, w in wins.items() if w.get("shown")), None))
    log(f"sleep: slot {s.get('id', '?')} ({tab}) asleep, by hand")
    return "Asleep."


def run(verb, number=None, tab=None, check=None, slot_id=None, mode=None, figures=""):
    """One command, under the application's lock of the tabs. (ok, words)."""
    if verb == "sleep" and mode in ("on", "off"):
        set_sleep(mode == "on")
        log(f"sleep: turned {mode}")
        return f"Sleeping tabs: {mode}."
    if verb == "sleep" and mode == "status":
        return f"Sleeping tabs: {'on' if sleep_on() else 'off'}."
    with B.tabs_lock():
        if verb == "sync":
            sync()
            return "Noted."
        if verb == "sleep":
            token, slots, before = current()
            tabs = open_tabs()
            try:
                return sleep_auto(slots, tabs, figures) if mode == "auto" else sleep_by_hand(slots, tabs, tab)
            finally:
                save(slots, token, before)
        token, slots, before = current()
        tabs = open_tabs()
        if verb == "list":
            save(slots, token, before)
            return listing(slots, tabs)
        s = slot_of_tab(slots, tab, tabs) if tab else slot_at(slots, number, check, slot_id)
        if verb == "pin":
            said = pin(slots, s, tabs, check if tab else None)
        elif verb == "unpin":
            said = unpin(slots, s)
        elif verb == "drop":
            if s["pin"] or s.get("tab") in tabs:
                raise StripError("NOT_DROPPED", "Only a tab not loaded and not pinned is forgotten this way.")
            slots.remove(s)
            said = "Forgotten."
        elif verb == "load":
            try:
                said = load_slot(slots, s, tabs)
            finally:
                save(slots, token, before)   # (a tab that started is bound to its slot even when a step failed)
            return said
        else:
            raise StripError("USAGE", "Unknown command.")
        save(slots, token, before)
        return said


def listing(slots, tabs):
    rows = []
    for i, s in enumerate(slots, 1):
        state = "open" if s.get("tab") in tabs else "asleep" if s.get("asleep") else "not loaded"
        site = host_of(s["address"]) if s["address"] else "(no address yet)"
        rows.append(f"{i:3}  {'pinned' if s['pin'] else '      '}  {state:10}  {site}  {s['title']}")
    return "\n".join(rows) if rows else "No tabs in the strip."


USAGE = ("usage: falken-tabs list | pin <slot>|--tab <N> | unpin <slot>|--tab <N> | load <slot> | drop <slot> | sync\n"
         "       falken-tabs sleep --tab <N> | on | off | status   (and the bar's sleep --auto)\n"
         "       (the bar names a slot by --id <12 hex> and adds --check <16 hex>, the address it drew)")


def assistant():
    """Whether this runs for the assistant: its lines and its applications' calls carry these (osyr-chat, Falken)."""
    return any(os.environ.get(v) for v in ("OSYR_CHAT_SESSION", "FALKEN_REQUEST", "FALKEN_CALLER"))


def parse(argv):
    if argv[:1] == ["sleep"]:
        rest = argv[1:]
        if rest in (["on"], ["off"], ["status"]):
            return {"verb": "sleep", "mode": rest[0]}
        if len(rest) == 2 and rest[0] == "--tab" and re.fullmatch(r"[1-9][0-9]{0,8}", rest[1]):
            return {"verb": "sleep", "mode": "tab", "tab": "t" + rest[1]}
        if rest[:1] == ["--auto"]:
            # (the bar's figures, for the log only: MB available, MB of swap free, PSI some avg10 in tenths or -1)
            figs, rest = {}, rest[1:]
            while len(rest) >= 2 and rest[0] in ("--avail", "--swap", "--psi") and rest[0] not in figs \
                    and re.fullmatch(r"-1|[0-9]{1,9}", rest[1]):
                figs[rest[0]], rest = int(rest[1]), rest[2:]
            if rest:
                return None
            said = (f"memory available {figs.get('--avail', '?')} MB, swap free {figs.get('--swap', '?')} MB, "
                    f"pressure {figs['--psi'] / 10 if figs.get('--psi', -1) >= 0 else '?'} %")
            return {"verb": "sleep", "mode": "auto", "figures": said}
        return None
    if not argv or argv[0] not in ("list", "pin", "unpin", "load", "drop", "sync"):
        return None
    verb, rest, out = argv[0], argv[1:], {"verb": argv[0]}
    if verb in ("list", "sync"):
        return out if not rest else None
    if len(rest) >= 2 and rest[0] in ("--tab", "--id"):
        if rest[0] == "--tab" and verb in ("pin", "unpin") and re.fullmatch(r"[1-9][0-9]{0,8}", rest[1]):
            out["tab"] = "t" + rest[1]
        elif rest[0] == "--id" and SLOT_ID.fullmatch(rest[1]):
            out["slot_id"] = rest[1]
        else:
            return None
        rest = rest[2:]
    elif rest and re.fullmatch(r"[1-9][0-9]{0,3}", rest[0]):
        out["number"] = int(rest[0])
        rest = rest[1:]
    else:
        return None
    if len(rest) == 2 and rest[0] == "--check" and re.fullmatch(r"[0-9a-f]{16}", rest[1]):
        out["check"] = rest[1]
    elif rest:
        return None
    return out


def main(argv):
    if argv[:1] in (["--help"], ["-h"]):
        print(USAGE)
        return 0
    if assistant():
        print("USER_ONLY: the browser's pinned tabs and tabs not loaded are the user's own (the tab bar, or "
              "falken-tabs in a terminal).", file=sys.stderr)
        return 3
    args = parse(argv)
    if args is None:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        said = run(**args)
    except StripError as e:
        if e.code == "NONE_TO_SLEEP":
            return 4   # (said in the log already, with why)
        log(f"{args['verb']}: {e.code}")
        if args["verb"] == "sleep":
            notice("The tab was not put to sleep", e.say)
        if args["verb"] == "load":
            notice("The tab did not load", e.say)
        print(f"{e.code}: {e.say}", file=sys.stderr)
        return 1
    except (B.BrowserError, OSError) as e:
        log(f"{args['verb']}: {type(e).__name__} {getattr(e, 'code', '')}")
        if args["verb"] == "load":
            notice("The tab did not load", "The browser could not start it: the log of the tab bar says why.")
        print(f"falken-tabs: {e}", file=sys.stderr)
        return 1
    if args["verb"] == "pin" and said.startswith("Pinned"):
        # (the person sees which site was pinned: the bar also draws its tab whole for a moment)
        notice("Tab pinned", f"{said[len('Pinned: '):].rstrip('.')} is pinned: it comes back at your next session.")
    if args["verb"] != "sync" and args.get("mode") != "auto":
        print(said)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
