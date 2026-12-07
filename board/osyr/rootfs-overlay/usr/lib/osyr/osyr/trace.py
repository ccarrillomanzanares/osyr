"""Every tool leaves a trace (the owner's rule, 7 Dec 2026): one JSON line per run of a tool in
~/.local/state/osyr/tools.log, which osyr-diag sends with the problem report.

    {"t": "2026-12-07T18:02:11", "tool": "box install", "event": "fail", "code": "BOX_NO_SPACE",
     "seconds": 3.1, "detail": "box.py:412 make ; OSError"}

- tool: the command's own words ("osyr box install" -> "box install"), never what follows them.
- event: start, ok, fail, crash, timeout, interrupted (or another lowercase word).
- code: the result code (OK, NET_NO_LINK...), or the exit status of a program ("EXIT_1").
- seconds: how long it took.
- detail: a short text the caller writes itself (fixed words, a count, an exception's class, the
  frames of a crash from crash()), never what the person wrote, said or holds.

What is written is checked here as well, whoever calls: a tool or code that is not a plain word is
written as "?", and the detail loses any address, mail address or path (a path keeps only its
file's name) and is cut to DETAIL_MAX characters. Nothing here ever fails the caller: a log that
cannot be written is skipped. The log is moved to tools.log.old past LOG_MAX bytes, so the two
together stay under twice that.

Run by root (osyr update apply from the chat's /update, the system's timers) it writes nothing:
root's home is not the person's, and root must not write in a folder the person owns. The chat
logs its own slash commands, and the system's services are in the journal, which the report has.

From a shell script: /usr/lib/osyr/osyr-trace TOOL EVENT [CODE] [SECONDS] [DETAIL].
"""
import json
import os
import re
import stat
import time
import traceback

LOG_NAME = "tools.log"
LOG_MAX = 256 * 1024
DETAIL_MAX = 200
WORD = r"[a-z][a-z0-9_-]{0,39}"
TOOL = re.compile(rf"{WORD}( {WORD}){{0,3}}")
EVENT = re.compile(r"[a-z][a-z_]{0,19}")
CODE = re.compile(r"[A-Z][A-Z0-9_]{0,39}")
ERROR_TYPE = re.compile(r"[A-Za-z_][\w.]{0,79}")
URL = re.compile(r"\b[a-z][a-z0-9+.-]{1,15}://\S+", re.I)
MAIL = re.compile(r"[^\s@<>\"']+@[^\s@<>\"']+")
# A web address without its scheme: "site.example/x" (a dot name followed by a slash), or a dot name
# ending in a well-known domain ("www.site.com", "site.org:8080"). Not inside a path (so a file
# called notes.org keeps its name) and not a file name like taxes.txt.
TLDS = ("com|org|net|edu|gov|int|info|biz|io|ai|app|dev|xyz|online|site|cloud|me|tv|co|us|uk|de|fr|es|it|nl|"
        "eu|ch|at|be|pt|se|no|dk|fi|pl|cz|ru|cn|jp|kr|in|br|mx|ar|cl|au|nz|ca|za|example|test|local|lan|onion")
HOST = re.compile(rf"(?<![\w/.@~-])(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+(?:[a-z]{{2,24}}(?=/)|(?:{TLDS})\b)"
                  r"(?::\d+)?(?:/\S*)?", re.I)
PATH = re.compile(r"(?:~|\.{1,2})?/[^\s:;,'\"()\[\]]*")


def state_dir():
    return os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "osyr")


def log_path():
    return os.path.join(state_dir(), LOG_NAME)


def scrub(detail, limit=DETAIL_MAX):
    """The detail as it may be written: no address, mail address or folder; one line; short."""
    if detail is None:
        return None
    text = str(detail)
    text = URL.sub("<url>", text)
    text = MAIL.sub("<address>", text)
    text = HOST.sub("<url>", text)
    text = PATH.sub(lambda m: os.path.basename(m.group(0).rstrip("/")) or "/", text)
    text = " ".join(text.split())  # (line ends and control characters out)
    text = "".join(c for c in text if c.isprintable())
    return text[:limit] or None


# The free-text fields of chat.log's records (osyr-chat's dbg writes them, whoever builds the
# record): what a failed tool, a server or a helper program said, which can hold a file name, a
# path, an address or a mail address. Every other field is a code word, a number or a flag.
FREE_TEXT = ("error", "body", "hint", "line", "message", "detail", "device", "source", "target")
FREE_TEXT_MAX = 300


def clean_fields(fields):
    """The record's fields with the free text scrubbed (same rules as the detail, up to 300 characters)."""
    out = dict(fields)
    for k in FREE_TEXT:
        if isinstance(out.get(k), str):
            out[k] = scrub(out[k], FREE_TEXT_MAX) or ""
    return out


def crash(exc):
    """Where an exception happened, as 'cli.py:71 main > box.py:412 make ; OSError': the files' own
    names, lines and functions, and the error's class. Never its message (it can hold a file
    name, a title or an address)."""
    frames = []
    for fs in traceback.extract_tb(exc.__traceback__)[-6:]:
        func = fs.name if re.fullmatch(r"[A-Za-z_]\w{0,39}|<module>", fs.name or "") else "?"
        frames.append(f"{os.path.basename(fs.filename) or '?'}:{fs.lineno} {func}")
    kind = type(exc).__name__
    return " > ".join(frames) + f" ; {kind if ERROR_TYPE.fullmatch(kind) else '?'}"


def record(tool, event, code=None, seconds=None, detail=None):
    """One line in tools.log. Never raises."""
    try:
        if os.geteuid() == 0:
            return
        entry = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"),
                 "tool": tool if isinstance(tool, str) and TOOL.fullmatch(tool) else "?",
                 "event": event if isinstance(event, str) and EVENT.fullmatch(event) else "?"}
        if code is not None:
            entry["code"] = code if isinstance(code, str) and CODE.fullmatch(code) else "?"
        if seconds is not None:
            entry["seconds"] = round(float(seconds), 2)
        d = scrub(detail)
        if d:
            entry["detail"] = d
        path = log_path()
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)  # (private, as the box expects)
        try:
            if os.path.getsize(path) > LOG_MAX:
                os.replace(path, path + ".old")
        except OSError:
            pass
        # (O_NONBLOCK: a FIFO put in place of the log must not hang the tool; only a regular file is written)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return
            os.write(fd, (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    except Exception:  # (a trace never costs the tool its work)
        pass


class timed:
    """with trace.timed("voice dictate") as t: ...; t.code = "NO_CHAT"
    Writes ok (or fail when t.ok is False), crash with the frames when an exception leaves the
    block (it is raised again), interrupted on Ctrl+C."""

    def __init__(self, tool):
        self.tool, self.ok, self.code, self.detail, self.skip = tool, True, "OK", None, False

    def __enter__(self):
        self.start = time.monotonic()
        return self

    def __exit__(self, kind, exc, tb):
        took = time.monotonic() - self.start
        if exc is None:
            if self.skip:  # (the caller says there is nothing to trace)
                return False
            record(self.tool, "ok" if self.ok else "fail", self.code, took, self.detail)
        elif isinstance(exc, KeyboardInterrupt):
            record(self.tool, "interrupted", None, took)
        elif isinstance(exc, SystemExit):
            code = exc.code if isinstance(exc.code, int) else 1
            record(self.tool, "ok" if code == 0 else "fail", "OK" if code == 0 else f"EXIT_{code}", took)
        else:
            record(self.tool, "crash", "INTERNAL_ERROR", took, crash(exc))
        return False
