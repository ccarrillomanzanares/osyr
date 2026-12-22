#!/usr/bin/env python3
"""OSYR — training conversations from a benchmark run of the teacher: what the model read and
what it answered, for the conversations the verifier passed.

    bench/sft_data.py [--split-file F] [--strip-hint] OUT.jsonl RESULT_DIR GATE_LOG [GATE_LOG ...]

RESULT_DIR is a bench/run.py result folder (results.jsonl and runs/); each GATE_LOG is a file
written by bench/slotgate.py with a 4th argument: one line per request the chat sent, exactly as
the model server got it. A conversation's examples come from the last request the chat sent in
it (system text, tools, every message so far and the template's options, as sent) and the final
answer, which only the run's own record has (the gate logs requests, not answers).

Each line of OUT: {"id", "family", "split", "tools", "chat_template_kwargs", "messages", "turns",
"tool_lists", "systems"}, the messages ending with the final answer. "tools" is the last request's list;
"turns" has one entry per assistant message, {"at": its index in messages, "tools": index in
"tool_lists", "system": index in "systems"} (and "chat": true for a turn the chat wrote itself, under "fixed" the
use_ call of an application the person named: context, never loss): the tools and the system text of the request
that turn answered (pilot 5, 11 Dec 2026: under "named" the list changes when an application opens, and
pilot 4 trained every turn with the last request's list, so 45 % of its conversations taught calling
a use_ tool their list did not have). A turn whose request is not in the logs has "tools": null;
bench/pilot2_data.py --pilot5 drops such a conversation. Nothing from a held-out family is ever written: the
script refuses a result folder that has one. With --split-file (bench/split-pilot2.json) it also refuses a folder
with a family that the file does not give to training (dev or held out), whatever the folder's own rows say.
A request with the teacher's hint of measurement 1 in it (bench/m1.py, bench/run.py --hint: a plan written from the
benchmark's own solutions, which must never be training data) makes the script refuse, unless --strip-hint: then
the hint is taken out of every request, exactly as it was put in (m1.strip_hint), and a conversation whose answers
show it (name "the plan", repeat its wording: m1.echoes) is dropped, counted apart. The run's own
OUT/LABEL/chat-requests.jsonl (bench/run.py, with --hint) holds the requests as the chat sent them, with no hint:
given as the GATE_LOG it needs no stripping.
Nor from a measure-only family (the requests asked in French,
Catalan, German, Italian and Portuguese, bench/wordings/README.md): those are refused by their id, read from the
benchmark's own family files, whatever the folder's rows or any split file say.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import families  # noqa: E402
import runfiles  # noqa: E402

SPLIT_KEYS = ("role", "content", "tool_calls", "tool_call_id", "name")
# Since 8 Dec 2026 the chat sends a user message with when it was sent at its end ("[sent Tue 8 Dec 2026, 08:51
# CET]", Agent.outgoing); its record keeps the message as typed, and the time apart ("sent")
SENT = re.compile(r"\n\n\[sent [^\]\n]*\]$")


def bare(text):
    return SENT.sub("", text or "")


def norm(m):
    """A message as the chat sends it (the run's record adds fields of its own: 'provider')."""
    out = {k: m[k] for k in SPLIT_KEYS if k in m and m[k] is not None}
    if out.get("role") == "assistant":
        out.setdefault("content", "")
        out["tool_calls"] = [{"id": c.get("id"), "type": "function",
                              "function": {"name": c["function"]["name"],
                                           "arguments": c["function"].get("arguments") or "{}"}}
                             for c in out.get("tool_calls") or []]
        if not out["tool_calls"]:
            del out["tool_calls"]
    return out


def same(a, b):
    """The same message, by what the model sees: role, text, calls (name and arguments)."""
    a, b = norm(a), norm(b)
    if a.get("role") != b.get("role") or bare(a.get("content")) != bare(b.get("content")):
        return False
    ca = [(c["function"]["name"], c["function"]["arguments"]) for c in a.get("tool_calls", [])]
    cb = [(c["function"]["name"], c["function"]["arguments"]) for c in b.get("tool_calls", [])]
    return ca == cb


def requests(logs, strip=None):
    """Every logged chat request: (time, slot, body), in time order. strip: a list that gets True for every request
    a teacher's hint was taken out of (the body then carries it as "_hint"); None: a hint is left where it is."""
    import m1
    out = []
    for path in logs:
        with open(path) as f:
            for line in f:
                try:
                    d = json.loads(line)
                    body = d["body"]
                    if strip is not None and m1.HINT_OPEN in line:
                        body, removed = m1.strip_hint(body)
                        if removed:
                            body = dict(body, _hint="\n".join(removed))
                            strip.append(True)
                    out.append((d["t"], d["slot"], body))
                except (ValueError, KeyError):
                    continue
    return sorted(out, key=lambda x: x[0])


def system_of(body):
    return "\n\n".join(m.get("content") or "" for m in body.get("messages", []) if m.get("role") == "system")


def chat_wrote(m):
    """An assistant message the chat wrote itself, not the model: under "fixed" the use_ call of an application the
    person named (Agent.open_named; its call id is open_<app>)."""
    calls = m.get("tool_calls") or []
    return bool(calls) and all(str(c.get("id") or "").startswith("open_") for c in calls if isinstance(c, dict))


def per_turn(messages, best, candidates):
    """For every assistant message of a conversation (messages: the last request's, system first, and the final
    answer), the tools and system text of the request it answered: the logged request whose messages (without the
    system text) are exactly the ones before it. Of several (the same variant run again: its first requests are
    alike), the latest one at or before the last request, on the same server slot first.
    Returns (turns, tool_lists, systems, how many turns had no request)."""
    lists, systems, turns, missing = [], [], [], 0
    lkey, skey = {}, {}
    plain = [m for m in messages if m.get("role") != "system"]
    lead = len(messages) - len(plain)   # (the system messages lead)
    t_best, s_best = best.get("_t", float("inf")), best.get("_slot")

    def index(value, table, keys):
        k = json.dumps(value, sort_keys=True, ensure_ascii=False)
        if k not in keys:
            keys[k] = len(table)
            table.append(value)
        return keys[k]
    for i, m in enumerate(plain):
        if m.get("role") != "assistant":
            continue
        if chat_wrote(m):
            # (fixed: the chat's own use_ call of an application the person named, written after their message; no
            # request was sent for it. Context only: it takes the last request's tools and system text, which under
            # "fixed" are every request's, and is marked so that it is never in the loss)
            turns.append({"at": lead + i, "tools": index(best.get("tools") or [], lists, lkey),
                          "system": index(system_of(best), systems, skey), "chat": True})
            continue
        if i == len(plain) - 1 and not candidates:
            body = best
        else:
            found = []
            for body in candidates:
                bm = [x for x in body.get("messages", []) if x.get("role") != "system"]
                if len(bm) == i and body.get("_t", 0) <= t_best and all(same(x, y) for x, y in zip(bm, plain[:i])):
                    found.append(body)
            found.sort(key=lambda b: (b.get("_slot") == s_best, b.get("_t", 0)))
            body = found[-1] if found else (best if i == len(plain) - 1 else None)
        if body is None:
            turns.append({"at": lead + i, "tools": None, "system": None})
            missing += 1
            continue
        turns.append({"at": lead + i, "tools": index(body.get("tools") or [], lists, lkey),
                      "system": index(system_of(body), systems, skey)})
    return turns, lists, systems, missing


def main(argv):
    import m1
    allowed = None
    strip = None
    if "--strip-hint" in argv:
        argv = [a for a in argv if a != "--strip-hint"]
        strip = []
    if len(argv) > 2 and argv[1] == "--split-file":
        try:
            from pilot2_extra import load_split   # with the extra training families, when that file is there
        except ImportError:
            load_split = lambda p: json.load(open(p))
        allowed = {f for f, s in load_split(argv[2])["families"].items() if s == "train"}
        argv = argv[:1] + argv[3:]
    if len(argv) < 4:
        print(__doc__)
        return 2
    out_path, result_dir, logs = argv[1], argv[2], argv[3:]
    rows = [json.loads(x) for x in open(os.path.join(result_dir, "results.jsonl")) if x.strip()]
    held = sorted({r["family"] for r in rows if r.get("split") != "train"
                   or (allowed is not None and r["family"] not in allowed)})
    if held:
        print(f"refused: {result_dir} has families that are not for training: {', '.join(held)}")
        return 1
    never = families.never_train()
    measure = sorted({r["family"] for r in rows if r.get("measure_only") or r["family"] in never})
    if measure:
        print(f"refused: {result_dir} has measure-only families, never training data: {', '.join(measure)}")
        return 1
    reqs = requests(logs, strip)
    hinted = [b for _, _, b in reqs if m1.has_hint({k: v for k, v in b.items() if k != "_hint"})]
    if hinted:
        print(f"refused: {len(hinted)} logged requests carry the teacher's hint of measurement 1 (bench/m1.py); give "
              f"--strip-hint, or the run's chat-requests.jsonl (the requests as the chat sent them)")
        return 1
    # The requests whose messages (without the system text) a conversation's record starts with
    by_first = {}
    for t, slot, body in reqs:
        body = dict(body, _t=t, _slot=slot)
        msgs = [m for m in body.get("messages", []) if m.get("role") != "system"]
        if any(not isinstance(m.get("content"), (str, type(None))) for m in msgs):
            continue   # a request with an image (screen, photo): not text the 4B can be trained on
        if msgs and msgs[0].get("role") == "user":
            by_first.setdefault(bare(msgs[0].get("content")), []).append(body)
    kept = passed = no_match = images = unmatched_turns = echoed = 0
    with open(out_path, "w") as out:
        for r in rows:
            if not r.get("pass"):
                continue
            passed += 1
            # (bench/run.py names a record FAMILY-N-runR.json)
            try:
                rec = runfiles.load_run(runfiles.run_path(result_dir, f"{r['id'].replace('#', '-')}-run{r['run']}"))
            except (OSError, ValueError, EOFError):
                rec = None
            if rec is None:
                no_match += 1
                continue
            msgs = rec["result"]["messages"]
            if not msgs or msgs[-1].get("role") != "assistant" or msgs[-1].get("tool_calls"):
                no_match += 1
                continue
            sent = msgs[:-1]
            if any(not isinstance(m.get("content"), (str, type(None))) for m in sent):
                images += 1   # (its requests were left out above)
                continue
            # the chat's last request of this conversation: its messages are the record's, but the last
            best = None
            for body in by_first.get(bare(sent[0].get("content")), []):
                bm = [m for m in body.get("messages", []) if m.get("role") != "system"]
                if len(bm) == len(sent) and all(same(x, y) for x, y in zip(bm, sent)):
                    best = body
            if best is None:
                no_match += 1
                continue
            messages = [norm(m) for m in best["messages"]] + [norm(msgs[-1])]
            if m1.has_hint(messages):   # (a hint left in a message: never written)
                no_match += 1
                continue
            hint = best.get("_hint") or ((rec.get("result") or {}).get("wire") or {}).get("hint")
            if hint and any(m1.echoes(m.get("content"), hint) for m in messages if m.get("role") == "assistant"):
                echoed += 1   # (it would not read naturally without the hint)
                continue
            turns, lists, systems, missing = per_turn(messages, best, by_first.get(bare(sent[0].get("content")), []))
            unmatched_turns += missing
            out.write(json.dumps({"id": r["id"], "family": r["family"], "split": r.get("split"),
                                  "tools": best.get("tools") or [],
                                  "chat_template_kwargs": best.get("chat_template_kwargs") or {},
                                  "messages": messages, "turns": turns, "tool_lists": lists, "systems": systems},
                                 ensure_ascii=False) + "\n")
            kept += 1
    print(f"{len(rows)} conversations, {passed} passed, {kept} written to {out_path}, "
          f"{no_match} passed but not matched to a logged request, {images} with an image left out, "
          f"{unmatched_turns} assistant turns whose own request was not found"
          + (f"; teacher's hint taken out of {len(strip or [])} requests, {echoed} conversations that show it dropped"
             if strip is not None or echoed else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
