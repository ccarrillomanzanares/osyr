#!/usr/bin/env python3
"""OSYR — every tool leaves a trace (osyr/trace.py, tools.log): what a line holds and what it never holds.

Usage: tests/trace_cases.py     prints the cases that fail; exit code 1 if any.
The helper itself (its fields, the size cap, no private text, nothing as root, never through a
link), the osyr command line's trace of every command (its words, never its arguments), the
shell scripts' entry (osyr-trace) and push to talk (osyr-voice), all in a temporary home.
That a trace reaches the problem report is in tests/diag_cases.py (traces-*).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
LIB = os.path.join(OVERLAY, "usr", "lib", "osyr")
TMP = os.path.realpath(tempfile.mkdtemp(prefix="osyr-trace-"))
STATE = os.path.join(TMP, "state")
os.environ.update(HOME=os.path.join(TMP, "home"), XDG_STATE_HOME=STATE)
sys.path.insert(0, LIB)
from osyr import cli, trace  # noqa: E402

PRIVATE = "Hidden-Words-7c1d"
bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(name)
        print(f"FAIL {name}: {detail}")


def log():
    try:
        with open(trace.log_path()) as f:
            return [json.loads(ln) for ln in f]
    except OSError:
        return []


def reset():
    shutil.rmtree(STATE, ignore_errors=True)


def helper_cases():
    reset()
    trace.record("box install", "fail", "BOX_NO_SPACE", 3.14159, "not enough room")
    e = log()[-1]
    check("fields", set(e) == {"t", "tool", "event", "code", "seconds", "detail"}, e)
    check("values", (e["tool"], e["event"], e["code"], e["seconds"], e["detail"]) ==
          ("box install", "fail", "BOX_NO_SPACE", 3.14, "not enough room"), e)
    check("private-file", os.stat(trace.log_path()).st_mode & 0o777 == 0o600, oct(os.stat(trace.log_path()).st_mode))
    folder = os.path.dirname(trace.log_path())
    check("private-folder", os.stat(folder).st_mode & 0o777 == 0o700, oct(os.stat(folder).st_mode))  # (box_cases)
    # Nothing private in a line, whatever the caller hands over
    trace.record(f"notes add {PRIVATE}", "fail", PRIVATE, 1, None)
    e = log()[-1]
    check("tool-not-a-word", e["tool"] == "?" and e["code"] == "?", e)
    trace.record("voice stop", "Bad Event!", "OK", 0, f"https://site.example/{PRIVATE}?q=1 to me@{PRIVATE}.org "
                 f"/home/carlos/{PRIVATE}/minutes.odt ~/{PRIVATE}/x.txt\nsecond line\x1b[31m")
    e = log()[-1]
    check("event-not-a-word", e["event"] == "?", e)
    check("detail-no-private", PRIVATE not in json.dumps(e) and "carlos" not in e["detail"], e)
    check("detail-basenames", "minutes.odt" in e["detail"] and "x.txt" in e["detail"], e)
    check("detail-one-line", "\n" not in e["detail"] and "\x1b" not in e["detail"], e)
    trace.record("doc", "ok", "OK", 0, "x" * 1000)
    check("detail-short", len(log()[-1]["detail"]) == trace.DETAIL_MAX, len(log()[-1]["detail"]))
    trace.record("doc", "ok")
    check("optional-fields-left-out", set(log()[-1]) == {"t", "tool", "event"}, log()[-1])
    # crash(): where, never the message
    try:
        open(f"/nonexistent/{PRIVATE}/notes.md")
    except OSError as exc:
        where = trace.crash(exc)
    check("crash-shape", where.startswith("trace_cases.py:") and where.endswith(" helper_cases ; FileNotFoundError")
          and PRIVATE not in where, where)
    # The size cap: past LOG_MAX the log steps aside to .old, so the two stay under twice that
    reset()
    keep = trace.LOG_MAX
    trace.LOG_MAX = 2000
    try:
        for i in range(200):
            trace.record("net status", "ok", "OK", i)
    finally:
        trace.LOG_MAX = keep
    size = os.path.getsize(trace.log_path())
    old = os.path.getsize(trace.log_path() + ".old")
    check("cap-rotates", size <= 2000 + 200 and 0 < old <= 2000 + 200, (size, old))
    check("cap-no-third-file", sorted(os.listdir(os.path.dirname(trace.log_path()))) == ["tools.log", "tools.log.old"],
          os.listdir(os.path.dirname(trace.log_path())))
    # Never through a link (a planted link must not make it write elsewhere)
    reset()
    os.makedirs(os.path.dirname(trace.log_path()))
    target = os.path.join(TMP, "elsewhere")
    os.symlink(target, trace.log_path())
    trace.record("doc", "ok", "OK")
    check("no-follow", not os.path.exists(target))
    os.unlink(trace.log_path())
    # Root writes nothing: its home is not the person's
    real = os.geteuid
    os.geteuid = lambda: 0
    try:
        trace.record("update apply", "ok", "OK")
    finally:
        os.geteuid = real
    check("root-writes-nothing", not os.path.exists(trace.log_path()))
    # Never fails the caller: an unwritable folder is skipped
    reset()
    os.makedirs(STATE)
    with open(os.path.join(STATE, "osyr"), "w") as f:
        f.write("a file where the folder should be")
    trace.record("doc", "ok", "OK")
    check("unwritable-skipped", True)
    reset()
    # timed(): ok, fail, crash (raised again), interrupted, exit
    with trace.timed("voice start"):
        pass
    with trace.timed("voice stop") as t:
        t.ok, t.code = False, "RECORDER_DIED"
    try:
        with trace.timed("voice dictate"):
            raise ValueError(PRIVATE)
    except ValueError:
        pass
    try:
        with trace.timed("firstboot"):
            raise KeyboardInterrupt
    except KeyboardInterrupt:
        pass
    try:
        with trace.timed("firstboot"):
            sys.exit(3)
    except SystemExit:
        pass
    got = [(e["tool"], e["event"], e.get("code")) for e in log()]
    check("timed-events", got == [("voice start", "ok", "OK"), ("voice stop", "fail", "RECORDER_DIED"),
                                  ("voice dictate", "crash", "INTERNAL_ERROR"), ("firstboot", "interrupted", None),
                                  ("firstboot", "fail", "EXIT_3")], got)
    check("timed-crash-no-message", PRIVATE not in json.dumps(log()), log())


def cli_cases():
    """Every osyr command leaves one line: its words from the parser, never an argument."""
    p = cli.build_parser()
    for words, want in ((["box", "install", PRIVATE.lower(), "--json"], "box install"),
                        (["web", "open", f"https://{PRIVATE}.example/"], "web open"),
                        (["remind", "add", "10m", PRIVATE.lower()], "remind add"),
                        (["--json", "net", "status"], "net status"),
                        ([PRIVATE.lower()], "?")):
        check(f"words {want}", cli.command_words(p, words) == want, cli.command_words(p, words))
    reset()
    with open(os.devnull, "w") as null:
        keep, sys.stdout, sys.stderr = (sys.stdout, sys.stderr), null, null
        try:
            cli.main(["doc", PRIVATE.lower(), "--json"])
            cli.main(["memory", "add"])               # a usage error
            cli.main([PRIVATE.lower(), "now"])        # no such command
        finally:
            sys.stdout, sys.stderr = keep
    got = [(e["tool"], e["event"], e.get("code")) for e in log()]
    check("cli-lines", got == [("doc", "fail", "DOC_MISSING"), ("memory add", "fail", "USAGE"), ("?", "fail", "USAGE")],
          got)
    check("cli-no-arguments", PRIVATE.lower() not in json.dumps(log()), log())


def script_cases():
    """osyr-trace, for shell scripts: one line, and exit 0 whatever it is given."""
    reset()
    exe = os.path.join(LIB, "osyr-trace")
    env = dict(os.environ, XDG_STATE_HOME=STATE)
    r1 = subprocess.run([sys.executable, "-I", exe, "screenshot", "fail", "EXIT_1", "0.25", "grim said /home/x/y.png"],
                        env=env)
    r2 = subprocess.run([sys.executable, "-I", exe], env=env)
    r3 = subprocess.run([sys.executable, "-I", exe, "session", "fail", "EXIT_1", "not-a-number"], env=env)
    check("script-exit-0", (r1.returncode, r2.returncode, r3.returncode) == (0, 0, 0))
    got = log()
    check("script-line", got and got[0]["tool"] == "screenshot" and got[0]["code"] == "EXIT_1"
          and got[0]["seconds"] == 0.25 and got[0]["detail"] == "grim said y.png", got)
    check("script-bad-seconds", any(e["tool"] == "session" and "seconds" not in e for e in got), got)


def voice_cases():
    """Push to talk: a recorder that died is told and traced; a short press is traced as such; never the words."""
    reset()
    run = os.path.join(TMP, "run")
    os.makedirs(run, exist_ok=True)
    fake = os.path.join(TMP, "bin")
    os.makedirs(fake, exist_ok=True)
    with open(os.path.join(fake, "busctl"), "w") as f:
        f.write(f'#!/bin/sh\necho "$@" >> {TMP}/notified\n')
    os.chmod(os.path.join(fake, "busctl"), 0o755)
    env = dict(os.environ, XDG_STATE_HOME=STATE, XDG_RUNTIME_DIR=run, OSYR_LIB=LIB,
               PATH=fake + os.pathsep + os.environ["PATH"])
    voice = os.path.join(OVERLAY, "usr", "bin", "osyr-voice")
    # The recorder ended before the key was released: its pid is no process
    dead = subprocess.Popen(["true"])
    dead.wait()
    with open(os.path.join(run, "osyr-voice.pid"), "w") as f:
        f.write(str(dead.pid))
    r = subprocess.run([sys.executable, "-I", voice, "stop"], env=env, capture_output=True, text=True)
    got = log()
    check("voice-recorder-died", got and got[-1]["tool"] == "voice stop" and got[-1]["event"] == "fail"
          and got[-1]["code"] == "RECORDER_DIED", (got, r.stderr[-300:]))
    try:
        told = open(os.path.join(TMP, "notified")).read()
    except OSError:
        told = ""
    check("voice-recorder-died-told", "microphone" in told, told)
    check("voice-pidfile-cleared", not os.path.exists(os.path.join(run, "osyr-voice.pid")))
    # Released with nothing recording: traced, not told
    os.unlink(os.path.join(TMP, "notified"))
    subprocess.run([sys.executable, "-I", voice, "stop"], env=env, capture_output=True)
    got = log()
    check("voice-not-recording", got[-1]["code"] == "NOT_RECORDING" and got[-1]["event"] == "ok", got)
    check("voice-not-recording-quiet", not os.path.exists(os.path.join(TMP, "notified")))
    # The hands-free conversation keeps its own trace: none here
    n = len(log())
    subprocess.run([sys.executable, "-I", voice, "talk"], env=dict(env, PATH=fake), capture_output=True)
    check("voice-talk-not-here", len(log()) == n, log()[n:])


def schemeless_cases():
    for text, gone in (("see site.example/x now", "site.example"), ("go www.canary-host-5b2.com", "canary-host-5b2"),
                       ("at canary-host-5b2.org:8080/a/b?q=1", "canary-host-5b2"), ("x api.canary5b2.io", "canary5b2")):
        out = trace.scrub(text)
        check(f"schemeless-{gone}", gone not in out and "<url>" in out, out)
    kept = trace.scrub("cannot open /home/carol/notes.org and taxes.txt (EXIT_2, 404, v1.2.3)")
    check("schemeless-keeps-files-and-numbers", "notes.org" in kept and "taxes.txt" in kept and "EXIT_2" in kept
          and "404" in kept and "v1.2.3" in kept and "carol" not in kept, kept)


def chatlog_cases():
    """chat.log's free text (error, body, hint...) loses folders, addresses and mail addresses, written by osyr-chat's dbg
    or through the agent's trace; code words and numbers stay."""
    import importlib.machinery
    import importlib.util
    reset()
    loader = importlib.machinery.SourceFileLoader("osyr_chat_trace", os.path.join(OVERLAY, "usr", "bin", "osyr-chat"))
    chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat_trace", loader))
    loader.exec_module(chat)
    chat.LOG = os.path.join(STATE, "osyr", "chat.log")
    nasty = ("open /home/carol/CANARYDIR-5b2/taxes.txt failed: https://canary-host-5b2.example/x?t=1 "
             "mail carol.canary5b2@example.org also canary-host-5b2.net/y (EXIT_2, 404)")
    chat.dbg("tool", tool="osyr", ok=False, code="FILE_NOT_FOUND", seconds=1.5, error=nasty)
    chat.dbg("error", http=404, body=nasty * 3, hint=nasty, line=nasty, device="/dev/snd/pcm0")
    from osyr.agent import core
    agent = core.Agent.__new__(core.Agent)
    check("agent-trace-is-ui-hook", hasattr(agent, "trace"))
    chat.dbg("unreachable", name="x", error=nasty[:300])
    with open(chat.LOG) as f:
        raw = f.read()
    for w in ("CANARYDIR-5b2", "/home/carol", "canary-host-5b2", "canary5b2@", "carol.canary5b2"):
        check(f"chatlog-no-{w}", w not in raw, raw[-400:])
    rec = [json.loads(ln) for ln in raw.splitlines()]
    check("chatlog-code-words-kept", rec[0]["code"] == "FILE_NOT_FOUND" and rec[0]["seconds"] == 1.5 and
          rec[0]["tool"] == "osyr" and rec[0]["ok"] is False and rec[1]["http"] == 404, rec[:2])
    check("chatlog-file-name-kept", "taxes.txt" in rec[0]["error"] and "EXIT_2" in rec[0]["error"], rec[0])
    check("chatlog-capped", all(len(r.get("body", "")) <= 300 for r in rec), [len(r.get("body", "")) for r in rec])


def main():
    try:
        helper_cases()
        schemeless_cases()
        chatlog_cases()
        cli_cases()
        script_cases()
        voice_cases()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"trace cases: {'%d failed' % len(bad) if bad else 'all passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
