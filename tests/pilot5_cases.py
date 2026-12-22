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
user = {"role": "user", "content": "add the BBC, please"}   # (names no application)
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
# named by the request (pilot 4's rule: the id) and opened again with its use_ first: the list has its tools from the
# start, no use_news, so that call is unlisted and masked, never trained
again_named = [messages[0], {"role": "user", "content": "add the BBC to my news"}, call(0, "use_news"), result(0, OPEN),
               call(1, "news_add"), result(1, OK), final]
rb = P.rebuild_turns({"tools": [tool(n) for n in NEWS], "messages": again_named}, lib, apps)
check("rebuild: named, use_ first: news listed from the start", [P.names(rb[1][t["tools"]]) for t in rb[0]],
      [set(NEWS)] * 3)
rc = {"messages": again_named, "turns": rb[0], "tool_lists": rb[1], "systems": rb[2]}
check("rebuild: named, use_ first: that call is unlisted", P.unlisted(rc), [2])
check("rebuild: named, use_ first: masked in the records", P.check(P.segments(dict(rc, mask_turns=P.unlisted(rc)))), [])
check("pilot4_named: the id and the id without s", (P.pilot4_named("a new note", apps), P.pilot4_named("noticias", apps)),
      ({"news", "notes"}, set()))
# the library keeps the whole descriptions, not a list fit() shortened
with tempfile.TemporaryDirectory() as t:
    short = [dict(tool(n), function=dict(tool(n)["function"], description="")) for n in NEWS]
    log = os.path.join(t, "gate.jsonl")
    with open(log, "w") as f:
        for tl in ([tool(n) for n in BASE], short, [tool(n) for n in NEWS]):
            f.write(json.dumps({"t": 1, "slot": 0, "body": {"messages": [{"role": "system", "content": SYS1}],
                                                             "tools": tl}}) + "\n")
    lb, _ = P.library([log])
    check("library: the longest descriptions", lb["lists"][frozenset({"news"})][0][1]["function"]["description"], "d")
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
    check("build: a source losing its requests stops", (code, rows, "request is not known" in said), (3, None, True))
    with open(src, "w") as f:   # one of 21 (under 5 %): dropped, the build goes on
        for n in range(20):
            f.write(json.dumps(dict(conv, id=f"news-add-en#{n}")) + "\n")
        f.write(json.dumps(dict(conv, id="news-add-en#20", turns=turns3, tool_lists=lists3)) + "\n")
    p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "bench", "pilot2_data.py"), out, f"teacher={src}",
                        "--split-file", sp, "--pilot5", "--min-kinds", "0", "--min-gain", "0", "--min-gain-kinds", "0",
                        "--cap-wording", "100"], capture_output=True, text=True)
    check("build: a few unknown are dropped", (p.returncode, "a turn's request not known\": 1" in p.stdout),
          (0, True))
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

# --- the "fixed" form (docs/TRAINING-ROUND-FIXED.md): one list for every request; the chat's own use_ call of an
# application the person named is context, never loss; an app_call of a tool no result listed is masked ---
FIXED = ["osyr", "use_news", "use_notes", "app_call", "shell"]
LISTING = {"ok": True, "code": "OPEN", "data": {"tools": [
    {"name": "notes_show", "description": "Show a note", "parameters": {"type": "object", "properties": {"note": {}}}}]}}


def app_call(n, tool, args=None, cid=None):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": cid or f"c{n}", "type": "function",
         "function": {"name": "app_call", "arguments": json.dumps({"tool": tool, "args": args or {}})}}]}


fuser = {"role": "user", "content": "show my shopping note"}
opened = {"role": "assistant", "content": "", "tool_calls": [
    {"id": "open_notes", "type": "function", "function": {"name": "use_notes", "arguments": "{}"}}]}
listed = {"role": "tool", "tool_call_id": "open_notes", "content": json.dumps(LISTING)}
f1 = [fuser, opened, listed]
f2 = f1 + [app_call(1, "notes_show", {"note": "Shopping"}), result(1, OK)]
freqs = [body(f1, FIXED, SYS0, 1), body(f2, FIXED, SYS0, 2)]
fmsgs = [sft_data.norm(m) for m in freqs[-1]["messages"]] + [{"role": "assistant", "content": "It is on screen."}]
fturns, flists, fsys, fmissing = sft_data.per_turn(fmsgs, freqs[-1], freqs)
check("fixed: the chat's use_ is no missing request", fmissing, 0)
check("fixed: one list for every turn", (len(flists), [t["tools"] for t in fturns]), (1, [0, 0, 0]))
check("fixed: the chat's use_ is marked", [t.get("chat", False) for t in fturns], [True, False, False])
fconv = {"id": "notes-show-en#0", "messages": fmsgs, "turns": fturns, "tool_lists": flists, "systems": fsys}
check("fixed: complete", P.complete(fconv), True)
check("fixed: chat turns", P.chat_turns(fconv), [2])
check("fixed: a listed app_call is not unlisted", P.unlisted(fconv), [])
frecs = P.segments(dict(fconv, mask_turns=P.chat_turns(fconv)))
check("fixed: one record, the chat's use_ masked", ([r["mask_turns"] for r in frecs]), [[2]])
check("fixed: the records pass", P.check(frecs), [])
# an app_call of a tool nothing listed: unlisted (masked); in the loss, the hard check refuses it
blind = json.loads(json.dumps(fconv))
blind["messages"][4] = app_call(1, "notes_delete", {"note": "Shopping"})
check("fixed: unlisted app_call", P.unlisted(blind), [4])
check("fixed: the check refuses it in the loss", P.check(P.segments(dict(blind, mask_turns=[2]))),
      [("notes-show-en#0", 4, "app_call:notes_delete")])
check("fixed: masked, it passes", P.check(P.segments(dict(blind, mask_turns=[2, 4]))), [])
# app_call's spellings as osyr/appcall.py reads them
dotted = app_call(1, "notes.show")["tool_calls"][0]
by_app = {"function": {"name": "app_call", "arguments": json.dumps({"tool": "show", "app": "notes", "args": {}})}}
check("fixed: notes.show and app=notes", (P.app_call_tool(dotted)[-1], P.app_call_tool(by_app)[-1]),
      ("notes_show", "notes_show"))
check("fixed: a tool listed by a hint's result", P.listed_before(
    [result(0, {"ok": False, "code": "NOT_FOUND", "tools": [{"name": "mail_draft"}]})], 1), {"mail_draft"})

for b in bad:
    print("FAIL", b)
sys.exit(1 if bad else 0)
