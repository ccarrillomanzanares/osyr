#!/usr/bin/env python3
"""OSYR — the tool loop of osyr-chat with a scripted model (no server).

Usage: tests/turn_cases.py     prints the cases that fail; exit code 1 if any.
The model is replaced by a list of replies; the shell tool is the real one, in a
temporary home folder. Checks how a turn ends: a normal answer, a model that
repeats the same call, one that never stops asking for tools and one that looks
at the screen twice; the tokens of each answer and each look, as the server counts
them; and the throttling count that goes into the chat log.
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr")
HOME = tempfile.mkdtemp(prefix="osyr-turn-")
os.environ.update(HOME=HOME, XDG_RUNTIME_DIR=HOME)
sys.path.insert(0, os.path.join(OVERLAY, "lib", "osyr"))
loader = importlib.machinery.SourceFileLoader("osyr_chat", os.path.join(OVERLAY, "bin", "osyr-chat"))
chat = importlib.util.module_from_spec(importlib.util.spec_from_loader("osyr_chat", loader))
loader.exec_module(chat)


def shell(command):
    return {"id": "", "name": "shell", "arguments": json.dumps({"command": command})}


def run(model):
    """Plays one turn: (messages, terminal text, replies used). The model is a list of
    replies (the last one repeats for ever) or a function of the reply number."""
    used = [0]

    def complete(messages, sess):
        used[0] += 1
        return model(used[0]) if callable(model) else model[min(used[0], len(model)) - 1]

    chat.complete = complete
    sess = types.SimpleNamespace(
        cwd=HOME, provider={"local": True, "name": "local"}, tools=True, speak_always=False,
        ctx=types.SimpleNamespace(trim=lambda messages, force=False: False), wait_warm=lambda: None)
    messages = [{"role": "system", "content": "test"}]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        chat.turn(messages, sess, "question")
    return messages, out.getvalue(), used[0]


def main():
    failed, names = [], []
    complete = chat.complete  # the real one: run() puts a scripted model in its place

    def check(name, ok, detail=""):
        names.append(name)
        if not ok:
            failed.append(name)
            print(f"FAIL {name}: {detail}")

    open(os.path.join(HOME, "a.txt"), "w").close()

    # A read, then the answer: two replies, no warning
    messages, out, used = run([("", [shell("ls")]), ("It has a.txt.", [])])
    check("answer-after-tool", used == 2 and "stopped" not in out and messages[-1]["content"] == "It has a.txt.", out)

    # The same read again: the second time it is told so; the third ends the turn
    messages, out, used = run([("", [shell("ls")])])
    tools = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
    check("repeat-told", len(tools) >= 2 and tools[0].get("ok") and tools[1].get("code") == "REPEATED", str(tools)[:300])
    check("repeat-stops", used == 3 and "kept repeating" in out, f"{used} replies; {out[-200:]}")

    # Told once, the model answers: the turn ends normally
    messages, out, used = run([("", [shell("ls")]), ("", [shell("ls")]), ("It has a.txt.", [])])
    check("repeat-then-answer", used == 3 and "stopped" not in out and messages[-1]["content"] == "It has a.txt.", out)

    # The same call with a different result is not a repeat (the folder changes in between)
    def changing(n):
        open(os.path.join(HOME, f"new{n}.txt"), "w").close()
        return ("", [shell("ls")]) if n < 4 else ("Done.", [])

    messages, out, used = run(changing)
    codes = [json.loads(m["content"]).get("code") for m in messages if m["role"] == "tool"]
    check("changed-result-not-a-repeat", "REPEATED" not in codes and messages[-1]["content"] == "Done.", str(codes))

    # A model that never stops, with a different read each time: cut at MAX_STEPS, with a notice
    messages, out, used = run(lambda n: ("", [shell(f"echo {n}")]))
    check("steps-limit", used == chat.MAX_STEPS and f"stopped after {chat.MAX_STEPS} steps" in out,
          f"{used} replies; {out[-200:]}")

    # The screen is looked at once per turn: the answer differs every time, so the repeat
    # check alone would let the model look again and again (minutes each on a laptop)
    looks = [0]

    def fake_look(question, sess, used=None):
        looks[0] += 1
        return {"ok": True, "data": {"answer": f"a terminal, seen {looks[0]}"}}

    chat._run_look = fake_look
    look = {"id": "", "name": "look", "arguments": json.dumps({"question": "what is there?"})}
    messages, out, used = run([("", [look]), ("", [look]), ("A terminal.", [])])
    tools = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
    check("look-once-per-turn", looks[0] == 1 and len(tools) == 2 and tools[1].get("code") == "REPEATED"
          and messages[-1]["content"] == "A terminal.", f"{looks[0]} looks; {str(tools)[:300]}")
    messages, out, used = run([("", [look]), ("A terminal.", [])])  # a new turn looks again
    check("look-next-turn", looks[0] == 2, f"{looks[0]} looks")

    # Handing the task to the second model (ask_server)
    hand = {"id": "", "name": "ask_server", "arguments": json.dumps({"task": "find why the printer service fails"})}
    messages, out, used = run([("", [hand]), ("I could not hand it over.", [])])
    tools = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
    check("handover-no-server", tools[0].get("code") == "NO_SERVER" and "ask_server" not in
          [t["function"]["name"] for t in chat.tools_now()], str(tools)[:300])

    os.makedirs(os.path.join(HOME, ".config", "osyr"), exist_ok=True)
    with open(chat.aiconf.CONFIG, "w") as f:
        json.dump({"active": "local", "providers": {"home-server": {"url": "https://server.example/v1",
                                                                    "context": 32768}}}, f)
    check("handover-tool-offered", [t["function"]["name"] for t in chat.tools_now()][-1] == "ask_server"
          and "ask_server" not in [t["function"]["name"] for t in chat.tools_now(local=False)])
    chat.aiconf.reachable = lambda p: (True, None)
    asked = []

    def answer(reply):
        def ask(question, always=None):
            asked.append((question, always))
            if reply == "always":
                chat.oshell.add(always)
            return reply, ""
        return ask

    seen_by = []

    def run_watching(model):
        """As run(), noting which provider each reply was asked from."""
        def complete(messages, sess):
            seen_by.append(sess.provider["name"])
            return model[min(len(seen_by), len(model)) - 1]
        chat.complete = complete
        sess = types.SimpleNamespace(
            cwd=HOME, provider={"local": True, "name": "local"}, tools=True, speak_always=False,
            ctx=types.SimpleNamespace(trim=lambda messages, force=False: False), wait_warm=lambda: None)
        messages = [{"role": "system", "content": "test"}]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            chat.turn(messages, sess, "question")
        return messages, out.getvalue(), sess

    chat.ask = answer("no")
    messages, out, sess = run_watching([("", [hand]), ("It was not handed over.", [])])
    tools = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
    check("handover-declined", tools[0].get("code") == "USER_DECLINED" and seen_by == ["local", "local"]
          and "leaves this computer" in asked[0][0], f"{tools} {seen_by}")

    del seen_by[:], asked[:]
    chat.ask = answer("always")
    messages, out, sess = run_watching([("", [hand]), ("", [shell("ls")]), ("The cause is X.", [])])
    tools = [json.loads(m["content"]) for m in messages if m["role"] == "tool"]
    check("handover-goes-on-there", tools[0].get("code") == "HANDED_OVER" and seen_by == ["local", "home-server", "home-server"]
          and messages[-1]["content"] == "The cause is X." and "home-server goes on with it" in out, f"{tools} {seen_by} {out}")
    check("handover-back-to-local", sess.provider["name"] == "local" and sess.handover is None)
    view = chat.handover_view(messages, "find why the printer service fails")
    in_view = [c["function"]["name"] for m in view for c in m.get("tool_calls") or []]
    check("handover-view", in_view == ["shell"] and "handed it to you: find why the printer service fails" in view[0]["content"]
          and len(view) == len(messages) - 2 and "HANDED_OVER" in json.dumps(messages), in_view)

    del seen_by[:], asked[:]
    messages, out, sess = run_watching([("", [hand]), ("Done.", [])])
    check("handover-always-not-asked-again", asked == [] and seen_by == ["local", "home-server"], f"{asked} {seen_by}")
    check("handover-rule-listed", "handing tasks to home-server" in [chat.oshell.describe(r) for r in chat.oshell.load()])
    os.remove(chat.aiconf.CONFIG)

    # The commands as the models write them (1 Dec): the microphone without getting it backwards,
    # a display's mode with its words in either order; the description gives the clear form
    valid = chat.osyr_cli.validate
    check("mic-commands", valid(["audio", "mic", "mute"]) is None and valid(["audio", "mic", "unmute"]) is None
          and valid(["audio", "mic", "off"]) is None and valid(["audio", "mic", "loud"]) is not None
          and valid(["audio", "mute", "--mic", "off"]) is None)
    check("mic-state-is-a-query", chat.is_read_only(["audio", "mic"]) and not chat.is_read_only(["audio", "mic", "mute"]))
    check("display-mode-either-order", valid(["ui", "display", "mode", "1600x900", "DP-1"]) is None
          and valid(["ui", "display", "mode", "1600x900"]) is None)
    desc = next(t for t in chat.TOOLS if t["function"]["name"] == "osyr")["function"]["description"]
    check("mic-described", "audio mic mute|unmute" in desc and "--mic for the microphone" not in desc, desc[:400])

    # The tokens of each answer are the server's (1 Dec: an answer that only called a tool
    # was logged with 0 output tokens, and a remote model's text by the pieces streamed)
    def stream(*chunks):
        @contextlib.contextmanager
        def request(messages, sess):
            yield [b"data: " + json.dumps(c).encode() + b"\n" for c in chunks] + [b"data: [DONE]\n"]
        return request

    call = {"index": 0, "id": "toolu_1", "function": {"name": "osyr", "arguments": '{"command": "ai usage"}'}}
    chat.request = stream({"choices": [{"delta": {"tool_calls": [call]}}]},
                          {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
                          {"choices": [], "usage": {"prompt_tokens": 2782, "completion_tokens": 57}})
    sess = types.SimpleNamespace(ctx=types.SimpleNamespace(calibrate=lambda m, n: None))
    with contextlib.redirect_stdout(io.StringIO()):
        text, calls = complete([{"role": "user", "content": "q"}], sess)
    check("tool-call-tokens", calls[0]["name"] == "osyr" and sess.last["tokens"] == 57
          and sess.last["prompt_tokens"] == 2782 and sess.last["exact"] is True, sess.last)
    chat.request = stream({"choices": [{"delta": {"content": "Four tokens "}}]},
                          {"choices": [{"delta": {"content": "in two pieces."}}]},
                          {"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 4}})
    with contextlib.redirect_stdout(io.StringIO()):
        complete([{"role": "user", "content": "q"}], sess)
    check("text-tokens-from-usage", sess.last["tokens"] == 4 and sess.last["exact"] is True, sess.last)
    chat.request = stream({"choices": [{"delta": {"content": "No "}}]}, {"choices": [{"delta": {"content": "usage"}}]})
    with contextlib.redirect_stdout(io.StringIO()):
        complete([{"role": "user", "content": "q"}], sess)
    check("tokens-without-usage", sess.last["tokens"] == 2 and sess.last["exact"] is False, sess.last)

    # A look at the screen logs the tokens it used (they count in 'osyr ai usage')
    def looked(question, sess, used=None):
        used.update(prompt_tokens=1200, completion_tokens=33)
        return {"ok": True, "data": {"answer": "a terminal"}}

    chat._run_look = looked
    with contextlib.redirect_stdout(io.StringIO()):
        chat.run_look("what is there?", types.SimpleNamespace(provider={"name": "claude", "model": "m", "local": False,
                                                                        "url": "https://api.anthropic.com/v1"}))
    last = json.loads(open(chat.LOG).read().splitlines()[-1])
    check("look-tokens-logged", last["event"] == "look" and last["prompt_tokens"] == 1200 and last["tokens"] == 33
          and last["exact"] is True, last)

    # The same logging adds the model's tokens to the daily summary next to the log (usage.json):
    # the look above and the local model's replies of the turns before; other events do not
    summary = os.path.join(os.path.dirname(chat.LOG), "usage.json")
    s = json.load(open(summary))
    rows = s["days"][last["t"][:10]]
    look_row = next((r for r in rows if r["provider"] == "claude"), None)
    local_row = next((r for r in rows if r["local"]), None)
    requests = sum(1 for line in open(chat.LOG) if json.loads(line)["event"] in ("reply", "look"))
    check("summary-from-chat-log", look_row == {"provider": "claude", "model": "m", "local": False, "requests": 1,
                                                 "input_tokens": 1200, "output_tokens": 33, "exact": 1, "approximate": 0}
          and local_row and sum(r["requests"] for r in rows) == requests > 1, rows)
    before = open(summary).read()
    chat.dbg("tool", tool="shell", code="OK")
    check("summary-only-model-events", open(summary).read() == before)

    # Throttling: a core's counter is the same on its two threads and counts once
    sysfs = os.path.join(HOME, "sys")
    for cpu, core, n in ((0, 0, 5), (1, 1, 7), (2, 0, 5), (3, 1, 7)):
        d = os.path.join(sysfs, "devices", "system", "cpu", f"cpu{cpu}")
        os.makedirs(os.path.join(d, "thermal_throttle"))
        os.makedirs(os.path.join(d, "topology"))
        for name, value in (("thermal_throttle/core_throttle_count", n), ("thermal_throttle/package_throttle_count", 9),
                            ("topology/core_id", core), ("topology/physical_package_id", 0)):
            open(os.path.join(d, name), "w").write(f"{value}\n")
    chat.thermal.SYSFS = sysfs
    check("throttle-count-per-core", chat.thermal.throttle_count() == 5 + 7 + 9, str(chat.thermal.throttle_count()))
    check("heat-in-log", chat.heat().get("throttles") == 21, str(chat.heat()))

    print(f"{len(names) - len(failed)}/{len(names)} cases pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
