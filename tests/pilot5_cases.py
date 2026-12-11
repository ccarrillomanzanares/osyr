#!/usr/bin/env python3
"""Cases for pilot 5's data path: every turn with its own request's tools (bench/sft_data.py per_turn,
bench/pilot5_turns.py, bench/pilot2_data.py --pilot5) and the hard check. No model.

Usage: tests/pilot5_cases.py     prints the cases that fail; exit code 1 if any.
"""
import json
import os
import subprocess
import sys
import tempfile
import tmpclean  # noqa: E402,F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bench"))
import pilot5_turns as P  # noqa: E402
import sft_data  # noqa: E402

bad = []


def check(name, got, want):
    if got != want:
        bad.append(f"{name}: got {got!r}, wanted {want!r}")


def tool(name):
    return {"type": "function", "function": {"name": name, "description": "d", "parameters": {"type": "object"}}}


def call(n, name):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{n}", "type": "function", "function": {"name": name, "arguments": "{}"}}]}


def result(n, res):
    return {"role": "tool", "tool_call_id": f"c{n}", "content": json.dumps(res)}


BASE = ["osyr", "use_news", "use_notes", "shell"]
NEWS = ["osyr", "news_brief", "news_add", "use_notes", "shell"]
SYS0, SYS1 = "You are OSYR.", "You are OSYR. About news: sources."
OPEN = {"ok": True, "code": "OPEN", "data": {"tools": ["news_brief", "news_add"]}}
OK = {"ok": True, "code": "OK", "data": {}}

# the chat's requests of one conversation: use_news, then news_add, then the answer
user = {"role": "user", "content": "add the BBC to my news"}
h1 = [user]
h2 = h1 + [call(0, "use_news"), result(0, OPEN)]
h3 = h2 + [call(1, "news_add"), result(1, OK)]
final = {"role": "assistant", "content": "Added."}


def body(hist, tools, system, t, slot=0):
    return {"messages": [{"role": "system", "content": system}] + hist, "tools": [tool(n) for n in tools],
            "chat_template_kwargs": {"enable_thinking": False}, "_t": t, "_slot": slot}


reqs = [body(h1, BASE, SYS0, 1), body(h2, NEWS, SYS1, 2), body(h3, NEWS, SYS1, 3)]
best = reqs[-1]
messages = [sft_data.norm(m) for m in best["messages"]] + [final]
turns, lists, systems, missing = sft_data.per_turn(messages, best, reqs)
check("per_turn: every turn found", missing, 0)
check("per_turn: the turns", [(t["at"], t["tools"], t["system"]) for t in turns], [(2, 0, 0), (4, 1, 1), (6, 1, 1)])
check("per_turn: the first turn's list has use_news", "use_news" in P.names(lists[0]), True)
check("per_turn: the system texts", systems, [SYS0, SYS1])
# another run of the same variant on another slot, later: not taken
other = body(h1, ["osyr"], SYS0, 2.5, slot=3)
turns2, lists2, _, _ = sft_data.per_turn(messages, best, reqs + [other])
check("per_turn: same slot first", P.names(lists2[turns2[0]["tools"]]), set(BASE))
# a request after the last one is never taken
late = body(h1, ["osyr"], SYS0, 9)
turns3, lists3, _, _ = sft_data.per_turn(messages, best, reqs[1:] + [late])
check("per_turn: a missing first request", (turns3[0]["tools"], missing), (None, 0))

conv = {"id": "news-add-en#0", "family": "news-add-en", "split": "train", "messages": messages, "turns": turns,
        "tool_lists": lists, "systems": systems, "tools": lists[-1]}
check("complete", P.complete(conv), True)
check("complete: not without a turn", P.complete(dict(conv, turns=turns3, tool_lists=lists3)), False)
check("unlisted: none", P.unlisted(conv), [])

# --- segments: one record per run of turns under one list ---
recs = P.segments(conv)
check("segments: two", [(r["part"], r["parts"]) for r in recs], [(0, 2), (1, 2)])
check("segments: first ends at use_news", (len(recs[0]["messages"]), recs[0]["messages"][-1]["tool_calls"][0]["function"]["name"]),
      (3, "use_news"))
check("segments: first with its own list and text", (P.names(recs[0]["tools"]), recs[0]["messages"][0]["content"]),
      (set(BASE), SYS0))
check("segments: second with the news list and text", (P.names(recs[1]["tools"]), recs[1]["messages"][0]["content"]),
      (set(NEWS), SYS1))
check("segments: earlier turns are context only", recs[1]["mask_turns"], [2])
check("segments: the whole conversation in the last", len(recs[1]["messages"]), len(messages))
check("segments: no per-turn fields left", [k for k in ("turns", "tool_lists", "systems") if k in recs[1]], [])
check("check: the records pass", P.check(recs), [])
check("segments: masked turns kept", P.segments(dict(conv, mask_turns=[4]))[1]["mask_turns"], [2, 4])

# --- the old way (the last list for every turn) fails the check ---
old = {"id": "x", "tools": lists[-1], "messages": messages}
check("check: pilot 4's record fails", P.check([old]), [("x", 2, "use_news")])

# --- a call of a tool the turn's list did not have (a use_ of an open application, a made-up name): masked ---
again = json.loads(json.dumps(conv))
again["messages"][4]["tool_calls"][0]["function"]["name"] = "use_news"
check("unlisted: use_news with the news listed", P.unlisted(again), [4])
again["messages"][4]["tool_calls"][0]["function"]["name"] = "news_made_up"   # (use_news twice in a row: dropped)
check("unlisted: a made-up tool", P.unlisted(again), [4])

# --- rebuild: from the last list and the conversation ---
lib = {"lists": {frozenset(): ([tool(n) for n in BASE], SYS0), frozenset({"news"}): ([tool(n) for n in NEWS], SYS1)},
       "notes": {"news": " About news: sources."}}
apps = ["news", "notes"]
rb = P.rebuild_turns(dict(conv, messages=[dict(messages[0], content=SYS1)] + messages[1:]), lib, apps)
check("rebuild: lists", [P.names(rb[1][t["tools"]]) for t in rb[0]], [set(BASE), set(NEWS), set(NEWS)])
check("rebuild: system texts", [rb[2][t["system"]] for t in rb[0]], [SYS0, SYS1, SYS1])
# named from the start: a news tool called first
named = [messages[0], user, call(1, "news_add"), result(1, OK), final]
rb = P.rebuild_turns({"tools": [tool(n) for n in NEWS], "messages": named}, lib, apps)
check("rebuild: named from the start", [P.names(rb[1][t["tools"]]) for t in rb[0]], [set(NEWS), set(NEWS)])
# opened by a hint
hinted = [messages[0], user, call(0, "osyr"), result(0, dict(OK, hint="look in the news: news_brief")),
          call(1, "news_brief"), result(1, OK), final]
rb = P.rebuild_turns({"tools": [tool(n) for n in NEWS], "messages": hinted}, lib, apps)
check("rebuild: opened by a hint", [P.names(rb[1][t["tools"]]) for t in rb[0]], [set(BASE), set(NEWS), set(NEWS)])
check("rebuild: an open set no request had", P.rebuild_turns({"tools": [tool(n) for n in ["notes_find"]],
                                                             "messages": named}, lib, apps), None)

# --- pilot2_data --pilot5: writes records that pass; stops on a broken list ---
SPLIT = {"families": {"news-add-en": "train"}, "kinds": {"news-add": {"split": "train", "app": "news",
                                                                      "families": ["news-add-en"]}}}
with tempfile.TemporaryDirectory() as t:
    sp, src, out = (os.path.join(t, x) for x in ("split.json", "sft.jsonl", "mix.jsonl"))
    json.dump(SPLIT, open(sp, "w"))

    def build(c):
        with open(src, "w") as f:
            f.write(json.dumps(c) + "\n")
        p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "bench", "pilot2_data.py"), out, f"teacher={src}",
                            "--split-file", sp, "--pilot5", "--min-kinds", "0", "--min-gain", "0", "--min-gain-kinds", "0"],
                           capture_output=True, text=True)
        rows = [json.loads(x) for x in open(out)] if os.path.exists(out) else None
        return p.returncode, rows, p.stdout
    code, rows, said = build(conv)
    check("build: written", (code, len(rows or [])), (0, 2))
    check("build: the records pass", P.check(rows or []), [])
    man = json.load(open(out + ".manifest.json"))["pilot5"]
    check("build: manifest", (man["records"], man["check_failures"]), (2, 0))
    code, rows, said = build(again)
    check("build: an unlisted use_ is masked", (code, [r["mask_turns"] for r in rows or []]), (0, [[], [2, 4]]))
    code, rows, said = build(dict(conv, turns=turns3, tool_lists=lists3))
    check("build: a turn without its request is dropped", ("a turn's request not known" in said, rows), (True, []))
    # the hard check: a segmenting bug (every record given the last list) stops the build
    with open(os.path.join(t, "broken.py"), "w") as f:
        f.write("import pilot5_turns as P\no = P.segments\nP.segments = lambda c: [dict(r, tools=c['tool_lists'][-1]) "
                "for r in o(c)]\nimport runpy, sys\nsys.argv = sys.argv[1:]\nrunpy.run_path(sys.argv[0], run_name='__main__')\n")
    with open(src, "w") as f:
        f.write(json.dumps(conv) + "\n")
    p = subprocess.run([sys.executable, "-B", os.path.join(t, "broken.py"), os.path.join(ROOT, "bench", "pilot2_data.py"),
                        out, f"teacher={src}", "--split-file", sp, "--pilot5", "--min-kinds", "0", "--min-gain", "0",
                        "--min-gain-kinds", "0"], capture_output=True, text=True,
                       env=dict(os.environ, PYTHONPATH=os.path.join(ROOT, "bench")))
    check("build: the hard check stops it", (p.returncode, os.path.exists(out), "CHECK:" in p.stdout), (4, False, True))

for b in bad:
    print("FAIL", b)
sys.exit(1 if bad else 0)
