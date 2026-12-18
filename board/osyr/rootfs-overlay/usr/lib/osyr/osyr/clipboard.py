"""osyr clipboard — the history of the last text copies (Super+V picks one).

A small user service (`osyr clipboard watch`, started by sway) runs `wl-paste --watch osyr clipboard record`:
each time something is copied, `record` keeps the text, up to 30 entries, newest first.

Where: $XDG_RUNTIME_DIR/osyr/clipboard-history.json (0600, in a 0700 folder; lost at logout). Only if the person
turns on `osyr clipboard history keep on` it is ~/.local/share/osyr/clipboard-history.json instead (kept on disk).

Never kept: a copy that looks like a password, i.e. one the program that made it flags (the
`x-kde-passwordManagerHint` type KeePassXC, Bitwarden and others set, or any type whose name says password,
sensitive or secret), one made while a password manager's window has the focus, and a single word that has the
shape of a password or a key (see looks_secret: it may also skip an odd word that is not one; that is the cheaper
mistake). Images and anything that is not text are not kept either (yet).

The history is the person's: the assistant gets it only through the chat's clipboard tool, which hands over
numbers, ages and, with a local model, a 40-character preview (preview_of: never of a secret), and the text of
one entry only when the person asked for it (osyr-chat, run_clipboard). The
`osyr clipboard` commands are refused to the assistant for the same reason.

Traces (tools.log, through osyr's command line) hold the command's words and its result code, never a text;
`record` runs on every copy and is not traced unless it crashes (nothing counts the copies, least of all the
skipped passwords). Codes of `record`: OK, SKIPPED_PAUSED, SKIPPED_SENSITIVE, SKIPPED_EMPTY, SKIPPED_UNKNOWN,
SKIPPED_NOT_TEXT, SKIPPED_TOO_BIG.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time

from . import ownfolders
from . import notify, trace
from .result import Result, fail

MAX_ENTRIES = 30
MAX_CHARS = 100000          # a longer text is not kept
PREVIEW = 70
PREVIEW_SHORT = 40         # the assistant's one-line preview of an entry (preview_of)
HINT_TYPES = re.compile(r"password|sensitive|secret", re.I)   # x-kde-passwordManagerHint and its kin
# A window of a password manager (sway's app_id) has the focus: whatever it copies is not kept
MANAGERS = re.compile(r"keepass|bitwarden|1password|proton.?pass|enpass|gopass|pass[-_.]?secret|"
                      r"seahorse|gnome-?secrets|authenticator|lastpass|dashlane|nordpass|buttercup", re.I)
TEXT_TYPES = ("text/plain", "utf8_string", "string", "text")
WATCH_BACKOFF = (2, 5, 15, 30)


# --- where things are ------------------------------------------------------------------------

def run_dir():
    base = os.environ.get("XDG_RUNTIME_DIR")
    if not base or not os.path.isdir(base):
        base = os.path.join(os.path.expanduser("~"), ".cache", "osyr")
    return os.path.join(base, "osyr")


def agent_copies_path():
    return os.path.join(run_dir(), "agent-copies")


AGENT_COPIES_MAX = 16


def _copy_hash(text):
    return hashlib.sha256(text.strip().encode(errors="replace")).hexdigest()


def mark_agent_copy(text):
    """The assistant put this text on the clipboard (the chat's clipboard tool: set, history_paste). What reads a
    secret from the clipboard on the person's behalf (osyr call group join) refuses such a copy: the assistant must
    not be able to steer it (review G5.4). Only hashes are kept, the last AGENT_COPIES_MAX, 0600."""
    try:
        private_dir(run_dir())
        try:
            with open(agent_copies_path()) as f:
                old = [x for x in f.read().split() if len(x) == 64][-(AGENT_COPIES_MAX - 1):]
        except OSError:
            old = []
        fd = os.open(agent_copies_path(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write("\n".join(old + [_copy_hash(text)]) + "\n")
    except OSError:
        pass


def copied_by_agent(text):
    """Did the assistant put this very text on the clipboard lately (mark_agent_copy)?"""
    try:
        with open(agent_copies_path()) as f:
            return _copy_hash(text) in f.read().split()
    except OSError:
        return False


def data_dir():
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "osyr")


def config_path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "osyr", "clipboard.json")


def keep_on_disk():
    try:
        with open(config_path()) as f:
            return bool(json.load(f).get("keep"))
    except (OSError, ValueError, AttributeError):
        return False


def store_path():
    return os.path.join(data_dir() if keep_on_disk() else run_dir(), "clipboard-history.json")


def paused_path():
    return os.path.join(run_dir(), "clipboard-paused")


def is_paused():
    return os.path.exists(paused_path())


def private_dir(path):
    os.makedirs(path, mode=0o700, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass


class Locked:
    """The history held for one reader or writer at a time (the watcher and the commands run together).
    One lock in the runtime folder whatever the setting; the store's path is worked out once, under the
    lock, so a switch of `keep` cannot split an operation between the two places."""

    def __enter__(self):
        private_dir(run_dir())
        self.fd = os.open(os.path.join(run_dir(), "clipboard-history.lock"), os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(self.fd, fcntl.LOCK_EX)
        self.path = store_path()
        private_dir(os.path.dirname(self.path))
        return self

    def load(self):
        return load(self.path)

    def save(self, items):
        save(items, self.path)

    def __exit__(self, *exc):
        os.close(self.fd)


def entry_id(text):
    """A stable name for an entry (the picker pastes by it: the list may change while the menu is open)."""
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def load(path=None):
    """The entries, newest first: [{"t": seconds, "text": str}]."""
    try:
        with open(path or store_path()) as f:
            items = json.load(f)
    except (OSError, ValueError):
        return []
    return [{"t": int(e.get("t", 0)), "text": e["text"]} for e in items
            if isinstance(e, dict) and isinstance(e.get("text"), str)][:MAX_ENTRIES]


def save(items, path=None):
    path = path or store_path()
    tmp = f"{path}.{os.getpid()}"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(items[:MAX_ENTRIES], f, ensure_ascii=False)
    os.replace(tmp, path)


def entries():
    with Locked() as lk:
        return lk.load()


# --- what is not kept --------------------------------------------------------------------------

def looks_secret(text):
    """A private key, or a single word with the shape of a password or a key. Other text with spaces is never judged here."""
    t = text.strip()
    if re.match(r"-----BEGIN [A-Z ]*PRIVATE KEY", t):
        return True
    if not t or re.search(r"\s", t):
        return False
    if re.match(r"(sk-|sk_|pk_|ghp_|gho_|github_pat_|glpat-|xox[bap]-|AKIA|AIza|eyJ[A-Za-z0-9_-]{10,}\.)", t):
        return True
    if re.match(r"[a-z][a-z0-9+.-]*://", t, re.I) or t.startswith(("/", "~/", "./")):
        return False   # an address or a path
    if len(t) >= 32 and re.fullmatch(r"[A-Za-z0-9+/_=-]+", t) and re.search(r"\d", t) and re.search(r"[A-Za-z]", t):
        return True    # a long token, a hash, a key
    if 8 <= len(t) <= 64:
        kinds = sum(bool(re.search(p, t)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
        return kinds >= 3
    return False


def sensitive_type(types):
    return any(HINT_TYPES.search(t) for t in types)


def focused_app():
    """The app_id of the window with the focus (sway), or "" when it cannot be told."""
    try:
        p = subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True, text=True, timeout=3)
        node = json.loads(p.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return ""
    stack = [node]
    while stack:
        n = stack.pop()
        if n.get("focused") and n.get("type") in ("con", "floating_con"):
            return str(n.get("app_id") or (n.get("window_properties") or {}).get("class") or "")
        stack.extend(n.get("nodes", []) + n.get("floating_nodes", []))
    return ""


def clip_types():
    try:
        p = subprocess.run(["wl-paste", "--list-types"], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return [t.strip().lower() for t in p.stdout.splitlines() if t.strip()] if p.returncode == 0 else None


# --- the commands ------------------------------------------------------------------------------

def record(args=None, stdin=None, types=None, app=None, clock=None, state=None):
    """Keep what wl-paste --watch hands over on the standard input (the copy), unless it must not be kept.
    wl-paste 2.3.0 sets CLIPBOARD_STATE in the child: `data`, `sensitive` (the offer carries
    x-kde-passwordManagerHint), `nil` or `clear`. Anything but `data` is skipped, and so is a copy whose
    types cannot be listed (it fails closed)."""
    if is_paused():
        return Result(code="SKIPPED_PAUSED")
    state = os.environ.get("CLIPBOARD_STATE") if state is None else state
    if state == "sensitive":
        return Result(code="SKIPPED_SENSITIVE")
    if state != "data":
        return Result(code="SKIPPED_EMPTY" if state in ("nil", "clear") else "SKIPPED_UNKNOWN")
    kinds = clip_types() if types is None else types
    if not kinds:
        return Result(code="SKIPPED_UNKNOWN")
    if sensitive_type(kinds):
        return Result(code="SKIPPED_SENSITIVE")
    if not any(t in TEXT_TYPES or t.startswith("text/") for t in kinds):
        return Result(code="SKIPPED_NOT_TEXT")
    raw = (stdin if stdin is not None else sys.stdin.buffer).read(MAX_CHARS * 4 + 1)
    if len(raw) > MAX_CHARS * 4:    # (cut where it was, maybe inside a character: too big, not "not text")
        return Result(code="SKIPPED_TOO_BIG")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return Result(code="SKIPPED_NOT_TEXT")
    if not text.strip():
        return Result(code="SKIPPED_EMPTY")
    if len(text) > MAX_CHARS:
        return Result(code="SKIPPED_TOO_BIG")
    if looks_secret(text) or MANAGERS.search(focused_app() if app is None else app):
        return Result(code="SKIPPED_SENSITIVE")
    with Locked() as lk:
        items = [e for e in lk.load() if e["text"] != text]
        items.insert(0, {"t": int(clock if clock is not None else time.time()), "text": text})
        lk.save(items)
    return Result(code="OK", data={"entries": min(len(items), MAX_ENTRIES)})


def ago(seconds):
    s = max(0, int(seconds))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60} min"
    if s < 86400:
        return f"{s // 3600} h"
    return f"{s // 86400} d"


def one_line(text, n=PREVIEW):
    t = "".join(c if c.isprintable() else " " for c in " ".join(text.split()))
    t = " ".join(t.split())
    return t if len(t) <= n else t[:n - 1] + "…"


def preview_of(text, n=PREVIEW_SHORT):
    """One short line of an entry for a list the assistant reads, so that "the second one I copied" can be
    chosen by what it says (12 Dec 2026: with numbers and sizes only, the models invented the list). A text with
    the shape of a secret is never previewed, even if an older history kept it; and the person's rule for the
    remote providers (the text goes only after a yes) is the chat's to keep, so only a local one uses this."""
    if looks_secret(text):
        return "(hidden)"
    return one_line(text, n)


# For the chat's clipboard tool (osyr-chat, run_clipboard_history; 12 Dec 2026, pilot 5, clipboard-paste): a `get` on
# an empty live clipboard said nothing, so the small models told the person the clipboard was empty; and a
# `contains` with a word that is not in the text ("direccion" for "Piso 4B, calle Mayor 12") matched nothing, which
# was taken for "nothing was copied".
EMPTY_GET_HINT = "The clipboard is empty now, but earlier copies may be there: clipboard history_list."
CONTAINS_NOTE = ("contains matches the words inside the copied text, not what kind of text it is (an address, a "
                 "phone): to find which one, read the previews, or history_show an entry.")


def fold(text):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def matches(text, word):
    """Does the entry's text have this word (case and accents do not matter)? No word: every entry."""
    return not word or fold(word.strip()) in fold(text)


def entry_of(n, items):
    if not isinstance(n, int) or not 1 <= n <= len(items):
        return None
    return items[n - 1]


def list_cmd(args=None):
    items = entries()
    now = time.time()
    word = getattr(args, "contains", None) or ""
    rows = [{"n": i, "ago": ago(now - e["t"]), "characters": len(e["text"]), "preview": one_line(e["text"])}
            for i, e in enumerate(items, 1) if matches(e["text"], word)]
    text = "\n".join(f"{r['n']:>2}  {r['ago']:>6}  {r['characters']:>6} chars  {r['preview']}" for r in rows)
    state = "paused" if is_paused() else "on"
    hint = None
    if not rows:
        text = ("No copy has the word \"%s\"." % word[:40] if word and items else
                "The clipboard history is empty.") + (" (paused)" if is_paused() else "")
        hint = CONTAINS_NOTE if word and items else None
    return Result(data={"entries": rows, "state": state, "kept_on_disk": keep_on_disk()}, hint=hint, text=text)


def menu_cmd(args=None):
    """The picker's lines: 'ID: text' (the picker reads the id back: a position could move while the menu is open)."""
    items = entries()
    rows = [f"{entry_id(e['text'])}: {one_line(e['text'])}" for e in items]
    return Result(data={"count": len(rows)}, text="\n".join(rows) if rows else None)


def put(text):
    """Put a text on the clipboard (through the standard input, never on a command line)."""
    env = dict(os.environ)
    env.setdefault("WAYLAND_DISPLAY", "wayland-1")
    try:
        # (a session of its own: wl-copy stays in the background as the clipboard's owner, and must not sit in the
        # chat's terminal session, where an administrator line's cleanup looks; shell.strays)
        p = subprocess.run(["wl-copy"], input=text.encode(), capture_output=True, env=env, timeout=10,
                           start_new_session=True)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, type(e).__name__
    return p.returncode == 0, p.stderr.decode(errors="replace").strip()[:200]


def number(args):
    try:
        n = int(args.n)
    except (TypeError, ValueError):
        return None
    return n


def paste_cmd(args):
    items = entries()
    want = getattr(args, "id", None)
    if want:
        e = next((x for x in items if entry_id(x["text"]) == want), None)
    else:
        e = entry_of(number(args), items)
    label = want or args.n
    if e is None:
        return fail("CLIPBOARD_NO_ENTRY", f"There are {len(items)} entries: use a number from 1 to {len(items)}." if items
                    else "The history is empty.", {"count": len(items)}, text=f"No entry {label}.")
    ok, err = put(e["text"])
    if not ok:
        return fail("CLIPBOARD_FAILED", "The clipboard could not be set (is this a graphical session?).",
                    {"error": err}, text=err or "wl-copy failed")
    return Result(data={"pasted": label, "characters": len(e["text"])},
                  text=f"Entry {label} is on the clipboard: press Ctrl+V.")


def delete_cmd(args):
    with Locked() as lk:
        items = lk.load()
        if entry_of(number(args), items) is None:
            return fail("CLIPBOARD_NO_ENTRY", f"There are {len(items)} entries.", {"count": len(items)},
                        text=f"No entry {args.n}.")
        del items[number(args) - 1]
        lk.save(items)
    return Result(data={"entries": len(items)}, text=f"Entry {args.n} deleted ({len(items)} left).")


def clear_cmd(args=None):
    with Locked() as lk:
        lk.save([])
    return Result(data={"entries": 0}, text="The clipboard history is clear.")


def pause_cmd(args):
    want = getattr(args, "state", "on") or "on"
    private_dir(run_dir())
    if want == "off":
        try:
            os.unlink(paused_path())
        except OSError:
            pass
        return Result(data={"paused": False}, text="The clipboard history is recording again.")
    open(paused_path(), "w").close()
    return Result(data={"paused": True}, text="The clipboard history is paused: nothing new is kept.")


def keep_cmd(args):
    on = args.state == "on"
    with Locked() as lk:          # (the watcher's record waits here: a copy is never written to the place being left)
        old, was = lk.load(), lk.path
        path = config_path()
        ownfolders.makedirs(os.path.dirname(path))
        try:
            with open(path) as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            cfg = {}
        if not isinstance(cfg, dict):
            cfg = {}
        cfg["keep"] = on
        fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(cfg, f)
        os.replace(path + ".tmp", path)
        now = store_path()
        if now != was:            # the entries move with the setting: off, they leave the disk
            private_dir(os.path.dirname(now))
            save(old, now)
            try:
                os.unlink(was)
            except OSError:
                pass
    return Result(data={"keep": on}, text=("The history is kept on disk, across logins." if on else
                                          "The history is kept only until you log out."))


def status_cmd(args=None):
    n = len(entries())
    return Result(data={"entries": n, "paused": is_paused(), "kept_on_disk": keep_on_disk(), "max": MAX_ENTRIES},
                  text=f"{n} of {MAX_ENTRIES} entries; {'paused' if is_paused() else 'recording'}; "
                       f"{'kept on disk' if keep_on_disk() else 'lost at logout'}.")


def session_alive():
    """Is the Wayland socket there ($XDG_RUNTIME_DIR/$WAYLAND_DISPLAY, or the absolute path)?"""
    name = os.environ.get("WAYLAND_DISPLAY")
    if not name:
        return False
    path = name if os.path.isabs(name) else os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), name)
    return os.path.exists(path)


def watch_cmd(args=None):
    """The service: wl-paste --watch, started again if it stops. One at a time per session."""
    private_dir(run_dir())
    fd = os.open(os.path.join(run_dir(), "clipboard-watch.lock"), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return Result(code="ALREADY_RUNNING")
    if not session_alive():
        return fail("CLIPBOARD_NO_SESSION", "Needs a Wayland session.", text="No Wayland session.")
    tries = 0
    while True:
        started = time.monotonic()
        try:
            code = subprocess.call(["wl-paste", "--watch", "osyr", "clipboard", "record"], stdin=subprocess.DEVNULL)
        except OSError as e:
            trace.record("clipboard watch", "fail", "NO_WL_PASTE", None, type(e).__name__)
            return fail("CLIPBOARD_FAILED", "wl-paste is not installed.", text="wl-paste is not installed.")
        if not session_alive():     # sway is gone: nothing to watch, and nothing to start again
            return Result(code="SESSION_GONE")
        trace.record("clipboard watch", "fail", f"EXIT_{code}", time.monotonic() - started)
        tries = 0 if time.monotonic() - started > 60 else tries + 1
        time.sleep(WATCH_BACKOFF[min(tries, len(WATCH_BACKOFF) - 1)])


def register(sub):
    p = sub.add_parser("clipboard", help="the history of the last 30 text copies (Super+V)")
    s = p.add_subparsers(dest="action", required=True)
    s.add_parser("record", help=argparse.SUPPRESS).set_defaults(func=record)
    s.add_parser("watch", help=argparse.SUPPRESS).set_defaults(func=watch_cmd)
    h = s.add_parser("history", help="list, paste, delete, clear or pause the history")
    a = h.add_subparsers(dest="what", required=True)
    x = a.add_parser("list", help="the entries, newest first (1 is the last copy)")
    x.add_argument("--contains", help="only copies whose text has this word (the words in the text, not its kind)")
    x.set_defaults(func=list_cmd)
    a.add_parser("menu", help=argparse.SUPPRESS).set_defaults(func=menu_cmd)
    x = a.add_parser("paste", help="put entry N back on the clipboard")
    x.add_argument("n", nargs="?")
    x.add_argument("--id", help=argparse.SUPPRESS)
    x.set_defaults(func=paste_cmd)
    x = a.add_parser("delete", help="delete entry N")
    x.add_argument("n")
    x.set_defaults(func=delete_cmd)
    a.add_parser("clear", help="delete every entry").set_defaults(func=clear_cmd)
    x = a.add_parser("pause", help="stop keeping new copies (pause off: keep them again)")
    x.add_argument("state", nargs="?", choices=["on", "off"], default="on")
    x.set_defaults(func=pause_cmd)
    a.add_parser("resume", help="keep new copies again").set_defaults(func=pause_cmd, state="off")
    x = a.add_parser("keep", help="keep the history on disk across logins (on) or only until logout (off)")
    x.add_argument("state", choices=["on", "off"])
    x.set_defaults(func=keep_cmd)
    a.add_parser("status", help="how many entries, paused or not").set_defaults(func=status_cmd)
