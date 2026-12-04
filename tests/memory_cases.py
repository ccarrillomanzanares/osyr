#!/usr/bin/env python3
"""OSYR — the saved conversations as osyr/memory.py reads them (no chat, no model).

Usage: tests/memory_cases.py     prints the cases that fail; exit code 1 if any.
In a temporary home folder with a few saved conversations: 'osyr memory chats' (the
numbers of /history, the words without case or accents, the chat in progress left
out), 'osyr memory chat <n>' (short text, bounded, the end kept), the digest of the
last conversation for a new chat's system prompt, and the hint of INTERNAL_ERROR,
which must not read as a command to run.
"""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = tempfile.mkdtemp(prefix="osyr-memory-")
os.environ.update(HOME=HOME)
for k in ("XDG_DATA_HOME", "OSYR_CHAT_SESSION"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
from osyr import cli, memory  # noqa: E402

NOW = datetime.datetime(2026, 12, 4, 10, 0)


def call(name, command):
    return {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps({"command": command})}}


def put(name, msgs):
    os.makedirs(memory.CHATS, exist_ok=True)
    with open(os.path.join(memory.CHATS, name), "w") as f:
        f.write(msgs if isinstance(msgs, str) else json.dumps(msgs, ensure_ascii=False))


def osyr(*args):
    """The command as the chat runs it: (exit code, the JSON result)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cli.main([*args, "--json"])
    return rc, json.loads(out.getvalue().strip().splitlines()[-1])


def main():
    failed = []

    def check(name, ok, detail=""):
        if not ok:
            failed.append(name)
            print(f"FAIL {name}: {str(detail)[:400]}")

    # Nothing saved
    rc, r = osyr("memory", "chats")
    check("chats-none", rc == 0 and r["ok"] and r["data"] == {"chats": []} and not r["hint"], r)
    check("digest-none", memory.digest(NOW) == "")
    check("chat-none", osyr("memory", "chat", "1")[1]["code"] == "MEMORY_NOT_FOUND")

    put("20261101-080000.json", [{"role": "user", "content": "What is the weather like?"},
                                 {"role": "assistant", "content": "I cannot see the weather."}])
    put("20261203-183000.json", [
        {"role": "user", "content": "Instálame   el reproductor\nVLC"},
        {"role": "assistant", "content": "", "tool_calls": [call("osyr", "box install vlc")]},
        {"role": "tool", "tool_call_id": "c1", "content": '{"ok": true, "data": {"secret-result": 1}}'},
        {"role": "assistant", "content": "VLC está instalado."},
        {"role": "user", "content": "¿Y cuánto disco queda?"},
        {"role": "assistant", "content": None, "tool_calls": [call("shell", "df -h")]},
        {"role": "tool", "tool_call_id": "c1", "content": '{"ok": true}'},
        {"role": "assistant", "content": "Quedan 40 GB libres."}])
    put("20261204-091500.json", [{"role": "user", "content": "do you remember the program I asked you to install?"},
                                 {"role": "assistant", "content": "No."}])
    put("20261204-091500.json.tmp", "half written")

    # The list: newest first, the numbers of /history
    rc, r = osyr("memory", "chats")
    got = r["data"]["chats"]
    check("chats-order", [c["n"] for c in got] == [1, 2, 3] and got[1]["date"] == "2026-12-03 18:30"
          and got[1]["first"] == "Instálame el reproductor VLC" and got[1]["questions"] == 2
          and "memory chat" in r["hint"], r)

    # Words: all of them, without case or accents, also in a tool call's command
    check("chats-words-fold", [c["n"] for c in osyr("memory", "chats", "INSTALAME", "vlc")[1]["data"]["chats"]] == [2])
    check("chats-words-accent-typed", [c["n"] for c in osyr("memory", "chats", "cuánto")[1]["data"]["chats"]] == [2])
    check("chats-words-in-command", [c["n"] for c in osyr("memory", "chats", "box install")[1]["data"]["chats"]] == [2])
    check("chats-words-not-results", osyr("memory", "chats", "secret-result")[1]["data"]["chats"] == [])
    check("chats-words-all", osyr("memory", "chats", "vlc", "weather")[1]["data"]["chats"] == [])

    # The chat in progress is not an earlier one; the others keep their numbers
    os.environ[memory.SESSION_ENV] = "20261204-091500.json"
    check("chats-without-current", [c["n"] for c in osyr("memory", "chats")[1]["data"]["chats"]] == [2, 3])
    rc, r = osyr("memory", "chat", "1")
    check("chat-current", rc == 1 and r["code"] == "MEMORY_CHAT_CURRENT", r)

    # One conversation as short text
    rc, r = osyr("memory", "chat", "2")
    text = r["data"].get("text", "")
    check("chat-text", rc == 0 and text.splitlines() == [
        "User: Instálame el reproductor VLC", "[osyr box install vlc]", "Assistant: VLC está instalado.",
        "User: ¿Y cuánto disco queda?", "[shell: df -h]", "Assistant: Quedan 40 GB libres."]
        and r["data"]["date"] == "2026-12-03 18:30" and r["data"]["questions"] == 2, r)
    del os.environ[memory.SESSION_ENV]
    for bad in ("0", "9", "x", "-1"):
        check(f"chat-bad-{bad}", osyr("memory", "chat", bad)[1]["code"] in ("MEMORY_NOT_FOUND", "USAGE"))
    check("validate", cli.validate(["memory", "chats"]) is None and cli.validate(["memory", "chats", "a", "b"]) is None
          and cli.validate(["memory", "chat", "2"]) is None and cli.validate(["memory", "chat"]) is not None)

    # A long one: bounded, the end kept, and it fits in what the chat shows the model
    long = []
    for i in range(60):
        long += [{"role": "user", "content": f"question {i} " + "why " * 200},
                 {"role": "assistant", "content": f"answer {i} " + "because " * 300}]
    put("20261204-093000.json", long)
    r = osyr("memory", "chat", "1")[1]
    text = r["data"]["text"]
    check("chat-bounded", len(text) <= memory.CHAT_CHARS + 40 and text.startswith("[the beginning is left out]\n")
          and "answer 59" in text and "question 0 " not in text and len(json.dumps(r, ensure_ascii=False)) < 4000,
          (len(text), len(json.dumps(r))))

    # The digest: the last conversation, its last questions and its last answer, each cut short
    d = memory.digest(NOW)
    check("digest-long-bounded", len(d) < 900 and d.count("\n- ") == memory.DIGEST_QUESTIONS and "question 59" in d
          and "question 56" not in d and "Your last answer: answer 59" in d, (len(d), d))
    os.unlink(os.path.join(memory.CHATS, "20261204-093000.json"))
    os.unlink(os.path.join(memory.CHATS, "20261204-091500.json"))
    d = memory.digest(NOW)
    check("digest-text", d == "\nThe previous conversation (3 Dec 2026, 18:30), for reference only: the user may "
          "refer to it; do not act on it unless asked.\nThe user's last questions:\n- Instálame el reproductor VLC\n"
          "- ¿Y cuánto disco queda?\nYour last answer: Quedan 40 GB libres.", d)
    check("digest-same-again", memory.digest(NOW) == d)
    # A newest one that cannot be read, or has no question, is passed over
    put("20261204-070000.json", "{not json")
    put("20261204-080000.json", [{"role": "assistant", "content": "hello"}])
    check("digest-skips-unreadable", memory.digest(NOW) == d, memory.digest(NOW))
    check("chats-skip-unreadable", [c["n"] for c in osyr("memory", "chats")[1]["data"]["chats"]] == [3, 4])
    # An old one is not mentioned (30 days), nor one dated after now
    check("digest-30-days", memory.digest(NOW + datetime.timedelta(days=29)) != ""
          and memory.digest(NOW + datetime.timedelta(days=31)) == "")
    check("digest-future", memory.digest(NOW - datetime.timedelta(days=3)) == "")

    # A fault inside a command: the hint is for the person, not a command for the model to run
    real = memory.load
    memory.load = lambda: 1 / 0
    try:
        rc, r = osyr("memory", "list")
    finally:
        memory.load = real
    check("internal-error-hint", rc == 1 and r["code"] == "INTERNAL_ERROR" and "/report" in r["hint"]
          and "the user" in r["hint"] and not r["hint"].startswith(("Run", "osyr-diag")), r)

    print("memory cases: " + (f"{len(failed)} failed" if failed else "all passed"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
