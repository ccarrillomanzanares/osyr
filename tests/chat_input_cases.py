#!/usr/bin/env python3
"""OSYR — typing and the status line while a turn runs (osyr/chatline.py and its use in osyr-chat).

Usage: tests/chat_input_cases.py     prints the cases that fail; exit code 1 if any.

rule of 8 Dec 2026: the person must always be able to type or speak, also while the assistant reads, thinks or
runs tools; what comes then waits and is sent right after the answer (lines of one kind joined), never cancels
the request (only Ctrl+C or /stop do); /talk off and /stop run at once; the log has counts, never words. And a
status line that says what is happening and how long is left, cleared when the answer starts.
"""
import importlib.machinery
import importlib.util
import io
import json
import os
import pty
import re
import sys
import tempfile
import tmpclean  # noqa: E402,F401  (removes this suite's temporary folders at exit)
import termios
import time
import signal
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
sys.path.insert(0, os.path.join(OVERLAY, "lib", "osyr"))
HOME = tempfile.mkdtemp(prefix="osyr-chatinput-")
os.environ.update(HOME=HOME, XDG_STATE_HOME=os.path.join(HOME, "state"), XDG_RUNTIME_DIR=HOME)
from osyr import chatline  # noqa: E402

failed, names = [], []


def check(name, ok, detail=""):
    names.append(name)
    if not ok:
        failed.append(name)
        print(f"FAIL {name}: {str(detail)[:800]}")


def queue_cases():
    traces = []
    q = chatline.Queue(trace=lambda e, **kw: traces.append((e, kw)))
    q.add("y también azúcar", "typed")
    q.add("ah, y pan", "typed")
    q.add("/talk off", "typed")
    q.add("qué hora es", "heard", "es")
    q.add("  ", "typed")
    first = q.take()
    check("queue-joins-a-run-of-typed-lines", first == ("y también azúcar\nah, y pan", "typed", None, 2), first)
    check("queue-command-alone", q.take() == ("/talk off", "typed", None, 1))
    check("queue-heard-apart", q.take() == ("qué hora es", "heard", "es", 1) and q.take() is None)
    words = json.dumps(traces, ensure_ascii=False)
    check("queue-traces-counts-not-words", "azúcar" not in words and "hora" not in words
          and [kw["what"] for e, kw in traces] == ["queued", "queued", "queued", "queued", "joined", "sent", "sent", "sent"]
          and traces[4][1]["n"] == 2, traces)
    q.add("a", "heard")
    q.add("b", "typed")
    q.clear("heard")
    check("queue-clear-one-kind", [i[0] for i in q.items] == ["b"])


def status_cases():
    t = chatline.status_text
    check("status-reading-es", t("es", "reading", pct=47.3, left_s=355) == "Leyendo las instrucciones 47%, unos 6 min")
    check("status-reading-en-under", t("en", "reading", pct=99.9, left_s=20, first=False) == "Reading 99%, under a minute")
    check("status-reading-unknown", t("es", "reading") == "Leyendo las instrucciones…")
    check("status-using-app", t("es", "using", app="notes") == "Usando Notas…" and t("en", "using", app="mail")
          == "Using Mail…" and t("fr", "using", app="x_tool") == "J'utilise x_tool…"
          and t("xx", "using", app="x_tool") == "Using x_tool…")
    check("status-writing-queued", t("es", "writing", queued=2) == "Escribiendo… · En cola: 2"
          and t("en", None, queued=1) == "Queued: 1")
    # The line itself: what the chat prints goes above it; drawn again after a finished line; cleared by hide
    out = io.StringIO()
    st = chatline.StatusLine(out, dim="<", reset=">", width=80)
    st.set("Leyendo 10%")
    st.write("[osyr notes add]\n")
    st.type("hola")
    st.hide()
    got = out.getvalue()
    check("status-line-in-place", got == "<Leyendo 10%>\r\033[K[osyr notes add]\n<Leyendo 10%>\r\033[K<Leyendo 10% · > hola>"
          "\r\033[K", repr(got))
    out = io.StringIO()
    st = chatline.StatusLine(out, dim="", reset="", width=80)
    st.write("Hola, ")
    st.set("Escribiendo…")
    check("status-not-in-the-middle-of-a-line", out.getvalue() == "Hola, ", repr(out.getvalue()))
    out = io.StringIO()
    st = chatline.StatusLine(out, dim="", reset="", width=80)
    st.set("Usando Notas…")
    st.pause()
    mark = len(out.getvalue())
    st.set("Escribiendo…")
    st.type("ho")
    st.write("Run 'ls'? [y/N] ")
    during = out.getvalue()[mark:]
    st.write("y\n")
    st.resume()
    check("status-paused-draws-nothing", during == "Run 'ls'? [y/N] " and out.getvalue().endswith("Escribiendo… · > ho"),
          repr(out.getvalue()))
    check("status-off-without-terminal", not chatline.enabled(io.StringIO(), io.StringIO(), {"TERM": "xterm"}))


def typeahead_cases():
    lines, bufs = [], []
    ta = chatline.TypeAhead(lines.append, bufs.append, fd=-1)
    ta.BURST = 0   # (each feed is a key of its own; what comes in one read with a line break is a paste: below)
    done = ta.feed("hola qué\x7f\x7f\x7fque tal".encode()) + ta.feed(b"\r")
    done += ta.feed(b"\x1b[Aotra\x17linea\x15borrada") + ta.feed(b"\r") + ta.feed(b"medio")
    check("typeahead-keys", done == ["hola que tal", "borrada"] and ta.buf == "medio", (done, ta.buf))
    ta2 = chatline.TypeAhead(lambda line: None, fd=-1)
    ta2.feed(b"\x1bab\x1bOPx\x1b[1;5Cy\x1b[3~z")
    check("typeahead-lone-esc-keeps-keys", ta2.buf == "abxyz", ta2.buf)
    check("typeahead-utf8-split", ta.feed("\xa0".encode()[:0]) == [] and ta.feed("ñ".encode()[:1]) == []
          and ta.feed("ñ".encode()[1:]) == [] and ta.buf == "medioñ", ta.buf)
    # On a real terminal (a pty): the line typed during the turn arrives, Ctrl+C still interrupts (ISIG), and
    # paused() gives the terminal back as it was (echo and line mode) for a question
    master, slave = pty.openpty()
    got = []
    ta = chatline.TypeAhead(got.append, fd=slave)
    before = termios.tcgetattr(slave)
    ta.start()
    during = termios.tcgetattr(slave)
    os.write(master, "pon también pan".encode())
    time.sleep(0.3)
    os.write(master, b"\r")
    end = time.time() + 3
    while not got and time.time() < end:
        time.sleep(0.02)
    os.write(master, b"s")
    end = time.time() + 2
    while ta.buf != "s" and time.time() < end:
        time.sleep(0.02)
    with ta.paused():
        paused = termios.tcgetattr(slave)
    check("typeahead-pause-keeps-the-half-line-for-later", ta.buf == "s", ta.buf)
    os.write(master, b"\x7f")
    time.sleep(0.2)
    os.write(master, b"medio")
    time.sleep(0.3)
    left = ta.stop()
    after = termios.tcgetattr(slave)
    check("typeahead-pty-line", got == ["pon también pan"] and left == "medio", (got, left))
    check("typeahead-pty-modes", not during[3] & termios.ECHO and not during[3] & termios.ICANON
          and during[3] & termios.ISIG and paused[3] == before[3] and after[3] == before[3], (during[3], before[3]))
    os.close(master)
    os.close(slave)


def chat_cases():
    loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
    loader.exec_module(chat)
    logged = []
    chat.dbg = lambda event, **kw: logged.append((event, kw))
    chat.QUEUE.trace = lambda event, **kw: logged.append((event, kw))
    shown = io.StringIO()
    real = sys.stdout
    sys.stdout = shown
    try:
        chat.on_typed_line("y también azúcar")
        chat.on_typed_line("ah, y pan")
        stops = []
        chat.os = types.SimpleNamespace(**{k: getattr(os, k) for k in dir(os) if not k.startswith("__")})
        chat.os.kill = lambda pid, sig: stops.append(sig)
        chat.on_typed_line("/stop")  # (no turn running: nothing, a SIGINT at the prompt would close the chat)
        stopped_idle = list(stops)
        chat.TURN_RUNNING.append(True)
        chat.on_typed_line("/stop")
        chat.TURN_RUNNING.clear()
        halted = []
        chat.TALK = types.SimpleNamespace(on=True, halting=False, halt=lambda by: halted.append(by))
        chat.on_typed_line("/talk off")
        chat.TALK = None
        chat.on_typed_line("/clear")
    finally:
        sys.stdout = real
    import signal
    check("chat-stop-runs-at-once", stops == [signal.SIGINT] and stopped_idle == [], (stops, stopped_idle))
    check("chat-talk-off-runs-at-once", halted == ["key"] and chat.TALK_OFF == [True])
    chat.TALK_OFF.clear()
    check("chat-typed-shown-queued", "[queued (1): sent after this answer]" in shown.getvalue()
          and "y también azúcar" in shown.getvalue()
          and "[queued (2)" in shown.getvalue(), shown.getvalue())
    msg = chat.read_message()
    check("chat-queued-joined-into-one", msg == ("y también azúcar\nah, y pan", None, "queued"), msg)
    check("chat-command-after", chat.read_message() == ("/clear", None, "queued"))
    chat.talk_heard("qué tiempo hace", "es")
    check("chat-heard-same-queue", chat.read_message() == ("qué tiempo hace", "es", "heard"))
    words = json.dumps(logged, ensure_ascii=False)
    check("chat-log-has-no-words", "azúcar" not in words and "tiempo" not in words and any(
        kw.get("what") == "joined" and kw.get("n") == 2 for e, kw in logged), logged)
    # Not on a terminal (the bench's dumb pty, a pipe): the turn runs as always, no status line, no type-ahead
    with chat.during_turn():
        check("chat-no-status-without-terminal", chat.STATUS == [] and chat.TYPEAHEAD == [])
    # A Ctrl+C (or /stop) in the turn, and another SIGINT arriving while the turn's end is cleaned up: everything is
    # restored all the same (review of 8 Dec 2026), and Ctrl+C works again afterwards
    class FakeTA:
        def __init__(self, on_line, on_change=None):
            self.started = self.stopped = 0

        def start(self, buf=""):
            self.started += 1

        def stop(self):
            self.stopped += 1
            return "medio"
    real_enabled, real_ta, real_out = chatline.enabled, chatline.TypeAhead, sys.stdout
    chatline.enabled, chatline.TypeAhead = (lambda *a, **k: True), FakeTA
    real_hide = chatline.StatusLine.hide
    fired = []

    def hide_once(self):
        if not fired:
            fired.append(1)
            raise KeyboardInterrupt  # (as a signal delivered in the middle of the cleanup)
        return real_hide(self)
    chatline.StatusLine.hide = hide_once
    handler = signal.getsignal(signal.SIGINT)
    interrupted = False
    try:
        with chat.during_turn():
            inside = (chat.TURN_RUNNING == [True], isinstance(sys.stdout, chatline.StatusLine))
            raise KeyboardInterrupt
    except KeyboardInterrupt:
        interrupted = True
    finally:
        chatline.enabled, chatline.TypeAhead, chatline.StatusLine.hide = real_enabled, real_ta, real_hide
        restored = sys.stdout is real_out
        sys.stdout = real_out
    check("chat-cleanup-survives-a-sigint", interrupted and inside == (True, True) and fired and restored
          and chat.STATUS == [] and chat.TYPEAHEAD == [] and chat.TURN_RUNNING == [] and chat.PREFILL == ["medio"]
          and signal.getsignal(signal.SIGINT) is handler, (inside, restored, chat.STATUS, chat.PREFILL))
    chat.PREFILL.clear()
    # The status line's estimate: llama.cpp's own progress first, else the measured speed
    chat.WAIT.clear()
    chat.WAIT.update(unread=3300, tps=33.0, first=True, lang="es", t0=time.monotonic() - 50, progress=None)
    pct, left = chat.waiting_left()
    check("chat-estimate-from-speed", 49 < pct < 52 and 49 < left < 51, (pct, left))
    chat.WAIT["progress"] = {"total": 22000, "cache": 4096, "processed": 6144, "time_ms": 200000.0, "at": time.monotonic()}
    pct, left = chat.waiting_left()
    check("chat-estimate-from-progress", 46 < pct < 47 and 380 < left < 385, (pct, left))

    # A remote provider's "still waiting" note (Terminal.still_waiting, from the wait's timer thread): with the status
    # line it goes above it as one line and the status is drawn again under it; never over a question (paused)
    out = io.StringIO()
    st = chatline.StatusLine(out, dim="", reset="", width=80)
    real, real_status = sys.stdout, list(chat.STATUS)
    chat.STATUS[:] = [st]
    sys.stdout = st
    try:
        st.set("reading 40%")
        term = chat.Terminal()
        term.still_waiting("Still waiting for vps... 10 s so far.", "en")
        shown_free = out.getvalue()
        st.pause()
        out.seek(0)
        out.truncate()
        term.still_waiting("Still waiting for vps... 45 s so far.", "en")
        shown_paused = out.getvalue()
        st.resume()
    finally:
        sys.stdout = real
        chat.STATUS[:] = real_status
    check("chat-still-waiting-above-the-status-line", shown_free.endswith(
          f"\n{chat.DIM}[Still waiting for vps... 10 s so far.]{chat.RESET}\nreading 40%") and "\r\033[K\n" in shown_free, repr(shown_free))
    check("chat-still-waiting-never-over-a-question", "Still waiting" not in shown_paused, repr(shown_paused))

    # The status line's language is the chat's (v0.55.0 test: Spanish words in an English chat, voice.json said "es")
    chat.WAIT.clear()
    old_lang, old_usual = os.environ.get("LANG"), chat.voice.usual_language
    chat.voice.usual_language = lambda: "es"
    try:
        os.environ["LANG"] = "en_US.UTF-8"
        check("chat-status-lang-LANG-beats-voice", chat.status_lang() == "en", chat.status_lang())
        chat.WAIT.update(lang="fr")
        check("chat-status-lang-request-wins", chat.status_lang() == "fr", chat.status_lang())
        chat.WAIT.clear()
        os.environ["LANG"] = "C.UTF-8"
        check("chat-status-lang-voice-last", chat.status_lang() == "es", chat.status_lang())
        os.environ["LANG"] = "en_US.UTF-8"
        words = chatline.status_text(chat.status_lang(), "reading", first=True)
        check("chat-status-words-english", words == chatline.status_text("en", "reading", first=True) and words != chatline.status_text("es", "reading", first=True), words)
        check("chat-usual-language-is-LANG", chat.Chat.usual_language(None) == "en", chat.Chat.usual_language(None))
    finally:
        chat.voice.usual_language = old_usual
        if old_lang is None:
            os.environ.pop("LANG", None)
        else:
            os.environ["LANG"] = old_lang
    # The prompt's command lines are commands, never "name: value" that reads as one (the 35B ran `sys power: battery`)
    desc = next(t["function"]["description"] for t in chat.TOOLS if t["function"]["name"] == "osyr")
    check("chat-prompt-sys-power-real-syntax", "sys power: battery" not in desc and "| sys power: shows the battery" in desc
          and "sys power: battery" not in chat.system_prompt(), desc.count("sys power"))


def main():
    queue_cases()
    status_cases()
    typeahead_cases()
    chat_cases()
    print(f"{len(names) - len(failed)}/{len(names)} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.exit(main())
