"""osyr memory — what the assistant remembers about the person between conversations.

Short notes the person asks to keep ("remember that my sister is called Ana").
osyr-chat adds them to the system prompt, only with the local model: they are
not sent to a remote provider. They are stored in plain sight in
~/.local/share/osyr/memory.json: "osyr memory list" and "osyr memory forget"
show and delete them.

It never saves passwords, PINs or card numbers: it refuses.

It also reads, and never changes, the conversations osyr-chat saves in
~/.local/share/osyr/chats: "osyr memory chats [words]" lists the latest ones (or
those that contain the words), "osyr memory chat <n>" gives one as short text, and
digest() is the few lines about the last one that osyr-chat puts in a new chat's
system prompt. No model summarises anything: all of it is cut from the saved file.
"""
import datetime
import json
import os
import re
import time
import unicodedata

from .result import Result, fail

PATH = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"),
                    "osyr", "memory.json")
MAX_ITEMS = 30
MAX_CHARS = 200        # per note
MAX_TOTAL = 2000       # all together, ~500 tokens of the system prompt
# The saved conversations (written by osyr-chat: YYYYMMDD-HHMMSS.json, a list of messages)
CHATS = os.path.join(os.path.dirname(PATH), "chats")
SESSION_ENV = "OSYR_CHAT_SESSION"  # the file of the chat in progress; osyr-chat sets it for its tools
CHATS_LISTED = 10      # as /history in the chat
CHATS_SEARCHED = 300   # the newest ones looked into for words
CHAT_CHARS = 3000      # 'memory chat <n>': the end of the conversation (the chat shows the model 4,000 of JSON)
DIGEST_DAYS = 30       # an older last conversation is not mentioned in a new chat
DIGEST_QUESTIONS = 3   # the last ones, each cut to DIGEST_QUESTION characters
DIGEST_QUESTION = 100
DIGEST_ANSWER = 250    # in all, ~150-250 tokens of the system prompt
SENSITIVE = re.compile(r"pass(word|wd|phrase)|contrase|\bpin\b|\bcvv\b|\bcvc\b|clave|api[ _-]?key|token"
                       r"|\b(?:\d[ -]?){13,19}\b", re.I)


def load():
    try:
        with open(PATH, encoding="utf-8") as f:
            items = json.load(f)
        return [i for i in items if isinstance(i, dict) and i.get("text")]
    except (OSError, ValueError):
        return []


def save(items):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = PATH + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PATH)


def prompt_block():
    """Text for the system prompt ('' if nothing is saved)."""
    items = load()
    if not items:
        return ""
    return ("\nWhat the user asked you to remember (they can see it with 'memory list' "
            "and erase it with 'memory forget'):\n" + "\n".join(f"- {i['text']}" for i in items))


def listing(items):
    return "\n".join(f"{n}. {i['text']}  ({i.get('date', '')})" for n, i in enumerate(items, 1))


def list_(args):
    items = load()
    if not items:
        return Result(True, "OK", {"items": []}, text="Nothing saved yet.")
    return Result(True, "OK", {"items": [{"n": n, **i} for n, i in enumerate(items, 1)]}, text=listing(items))


def add(args):
    text = " ".join(" ".join(args.text).split())
    if not text:
        return fail("MEMORY_EMPTY")
    if SENSITIVE.search(text):
        return fail("MEMORY_SENSITIVE", "Passwords, PINs, keys and card numbers are never saved.",
                    text="OSYR does not save passwords, PINs, keys or card numbers.")
    if len(text) > MAX_CHARS:
        return fail("MEMORY_TOO_LONG", f"Keep it under {MAX_CHARS} characters.", {"length": len(text)})
    items = load()
    if any(i["text"].lower() == text.lower() for i in items):
        return Result(True, "OK", {"text": text}, text="Already saved.")
    if len(items) >= MAX_ITEMS or sum(len(i["text"]) for i in items) + len(text) > MAX_TOTAL:
        return fail("MEMORY_FULL", "Run: osyr memory list, then osyr memory forget <n>", {"items": len(items)})
    items.append({"text": text, "date": time.strftime("%Y-%m-%d")})
    save(items)
    return Result(True, "OK", {"n": len(items), "text": text}, text=f"Saved: {text}")


def forget(args):
    items = load()
    if args.which == "all":
        save([])
        return Result(True, "OK", {"forgotten": len(items)}, text=f"Forgot {len(items)} note(s).")
    try:
        n = int(args.which)
        gone = items.pop(n - 1) if n >= 1 else None
    except (ValueError, IndexError):
        gone = None
    if not gone:
        return fail("MEMORY_NOT_FOUND", "Run: osyr memory list", {"which": args.which})
    save(items)
    return Result(True, "OK", {"text": gone["text"]}, text=f"Forgotten: {gone['text']}")


# --- The saved conversations (read only) ---------------------------------------------------

def chat_names():
    """The saved conversations, newest first: number n of /history and of
    'memory chats' is place n in this list."""
    try:
        return sorted((f for f in os.listdir(CHATS) if f.endswith(".json")), reverse=True)
    except OSError:
        return []


def chat_load(name):
    """The messages of a saved conversation, or None if it cannot be read."""
    try:
        with open(os.path.join(CHATS, name), encoding="utf-8") as f:
            msgs = json.load(f)
    except (OSError, ValueError):
        return None
    return [m for m in msgs if isinstance(m, dict)] if isinstance(msgs, list) else None


def chat_date(name):
    try:
        return datetime.datetime.strptime(name[:15], "%Y%m%d-%H%M%S")
    except ValueError:
        return None


def said(m, role):
    """The text of a message of that role ('' for another role, or without text)."""
    text = m.get("content")
    return text.strip() if m.get("role") == role and isinstance(text, str) else ""


def cut(text, limit):
    """On one line and at most limit characters."""
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "\u2026"


def fold(text):
    """Without case or accents, to compare."""
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


def call_line(call):
    """A tool call reduced to its command: 'osyr net status', 'shell: df -h'."""
    fn = call.get("function") or {}
    name = str(fn.get("name") or "?")
    try:
        args = json.loads(fn.get("arguments") or "{}")
    except ValueError:
        args = {}
    what = next((v for v in args.values() if isinstance(v, str) and v.strip()), "") if isinstance(args, dict) else ""
    if name == "osyr":
        return cut("osyr " + what, 120)
    return cut(f"{name}: {what}" if what else name, 120)


def transcript(msgs, limit=CHAT_CHARS):
    """A conversation as short text: what the user and the assistant said, each tool call as
    its command, no tool results. Over the limit, the end is kept."""
    lines = []
    for m in msgs:
        if said(m, "user"):
            lines.append("User: " + cut(said(m, "user"), 400))
        if said(m, "assistant"):
            lines.append("Assistant: " + cut(said(m, "assistant"), 800))
        if m.get("role") == "assistant":
            lines += [f"[{call_line(c)}]" for c in m.get("tool_calls") or [] if isinstance(c, dict)]
    text = "\n".join(lines)
    if len(text) > limit:
        text = text[-limit:]
        text = "[the beginning is left out]\n" + text[text.find("\n") + 1:]
    return text


def current_chat():
    """The file name of the chat this command was called from ('' from a terminal)."""
    return os.path.basename(os.environ.get(SESSION_ENV) or "")


def stamp(name):
    d = chat_date(name)
    return d.strftime("%Y-%m-%d %H:%M") if d else "?"


def chats(args):
    words = [fold(w) for w in " ".join(args.words).split()]
    mine, found = current_chat(), []
    for n, name in enumerate(chat_names()[:CHATS_SEARCHED if words else None], 1):
        if name == mine:
            continue  # the conversation in progress is not an earlier one
        msgs = chat_load(name)
        asked = [said(m, "user") for m in msgs or [] if said(m, "user")]
        if not asked:
            continue
        if words:
            whole = fold(transcript(msgs, limit=10 ** 9))
            if not all(w in whole for w in words):
                continue
        found.append({"n": n, "date": stamp(name), "first": cut(asked[0], 80), "questions": len(asked)})
        if len(found) == CHATS_LISTED:
            break
    if not found:
        return Result(True, "OK", {"chats": []},
                      text=("No earlier conversation contains: " + " ".join(args.words)) if words
                      else "No earlier conversations.")
    return Result(True, "OK", {"chats": found}, "Read one with: osyr memory chat <n>",
                  text="\n".join(f"{c['n']:>2}  {c['date']}  {c['first']}  ({c['questions']} questions)"
                                 for c in found))


def chat(args):
    names = chat_names()
    try:
        name = names[int(args.n) - 1] if int(args.n) >= 1 else None
    except (ValueError, IndexError):
        name = None
    msgs = chat_load(name) if name else None
    if msgs is None:
        return fail("MEMORY_NOT_FOUND", "Run: osyr memory chats", {"which": args.n})
    if name == current_chat():
        return fail("MEMORY_CHAT_CURRENT", "That is the conversation in progress: it is already in front "
                    "of you. Earlier ones: osyr memory chats", {"which": args.n})
    text = transcript(msgs)
    return Result(True, "OK", {"n": int(args.n), "date": stamp(name),
                               "questions": sum(1 for m in msgs if said(m, "user")), "text": text},
                  text=f"Conversation of {stamp(name)}\n{text}")


def digest(now=None):
    """Text for the system prompt of a new chat about the last saved conversation ('' when
    there is none, or it began more than DIGEST_DAYS days ago): when it was, the user's last
    questions and the assistant's last answer, each cut short. osyr-chat asks for it once,
    when it starts, and keeps it as it is for the whole session."""
    for name in chat_names()[:3]:  # the newest one that can be read and has a question
        msgs = chat_load(name)
        asked = [said(m, "user") for m in msgs or [] if said(m, "user")]
        if asked:
            break
    else:
        return ""
    when = chat_date(name)
    if when is None or not 0 <= ((now or datetime.datetime.now()) - when).days <= DIGEST_DAYS:
        return ""
    answer = next((said(m, "assistant") for m in reversed(msgs) if said(m, "assistant")), "")
    return (f"\nThe previous conversation ({when.day} {when:%b %Y, %H:%M}), for reference only: the user may "
            "refer to it; do not act on it unless asked.\nThe user's last questions:\n"
            + "\n".join("- " + cut(q, DIGEST_QUESTION) for q in asked[-DIGEST_QUESTIONS:])
            + ("\nYour last answer: " + cut(answer, DIGEST_ANSWER) if answer else ""))


def register(sub):
    p = sub.add_parser("memory", help="what the assistant remembers about you")
    s = p.add_subparsers(dest="action", required=True)
    s.add_parser("list", help="everything saved").set_defaults(func=list_)
    a = s.add_parser("add", help="remember this (never passwords)")
    a.add_argument("text", nargs="+")
    a.set_defaults(func=add)
    f = s.add_parser("forget", help="forget note n (see list), or all")
    f.add_argument("which")
    f.set_defaults(func=forget)
    c = s.add_parser("chats", help="earlier conversations, newest first; with words, those that contain them")
    c.add_argument("words", nargs="*")
    c.set_defaults(func=chats)
    c = s.add_parser("chat", help="earlier conversation n (see chats), as short text")
    c.add_argument("n")
    c.set_defaults(func=chat)
