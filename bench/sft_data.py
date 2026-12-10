#!/usr/bin/env python3
"""OSYR — training conversations from a benchmark run of the teacher: what the model read and
what it answered, for the conversations the verifier passed.

    bench/sft_data.py OUT.jsonl RESULT_DIR GATE_LOG [GATE_LOG ...]

RESULT_DIR is a bench/run.py result folder (results.jsonl and runs/); each GATE_LOG is a file
written by bench/slotgate.py with a 4th argument: one line per request the chat sent, exactly as
the model server got it. A conversation's examples come from the last request the chat sent in
it (system text, tools, every message so far and the template's options, as sent) and the final
answer, which only the run's own record has (the gate logs requests, not answers).

Each line of OUT: {"id", "family", "split", "tools", "chat_template_kwargs", "messages"}, the
messages ending with the final answer. Nothing from a held-out family is ever written: the
script refuses a result folder that has one. Nor from a measure-only family (the requests asked in French,
Catalan, German, Italian and Portuguese, bench/wordings/README.md): those are refused by their id, read from the
benchmark's own family files, whatever the folder's rows or any split file say.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import families  # noqa: E402

SPLIT_KEYS = ("role", "content", "tool_calls", "tool_call_id", "name")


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
    if a.get("role") != b.get("role") or (a.get("content") or "") != (b.get("content") or ""):
        return False
    ca = [(c["function"]["name"], c["function"]["arguments"]) for c in a.get("tool_calls", [])]
    cb = [(c["function"]["name"], c["function"]["arguments"]) for c in b.get("tool_calls", [])]
    return ca == cb


def requests(logs):
    """Every logged chat request: (time, slot, body), in time order."""
    out = []
    for path in logs:
        with open(path) as f:
            for line in f:
                try:
                    d = json.loads(line)
                    out.append((d["t"], d["slot"], d["body"]))
                except (ValueError, KeyError):
                    continue
    return sorted(out, key=lambda x: x[0])


def main(argv):
    if len(argv) < 4:
        print(__doc__)
        return 2
    out_path, result_dir, logs = argv[1], argv[2], argv[3:]
    rows = [json.loads(x) for x in open(os.path.join(result_dir, "results.jsonl")) if x.strip()]
    held = sorted({r["family"] for r in rows if r.get("split") != "train"})
    if held:
        print(f"refused: {result_dir} has families that are not for training: {', '.join(held)}")
        return 1
    never = families.never_train()
    measure = sorted({r["family"] for r in rows if r.get("measure_only") or r["family"] in never})
    if measure:
        print(f"refused: {result_dir} has measure-only families, never training data: {', '.join(measure)}")
        return 1
    reqs = requests(logs)
    # The requests whose messages (without the system text) a conversation's record starts with
    by_first = {}
    for t, slot, body in reqs:
        msgs = [m for m in body.get("messages", []) if m.get("role") != "system"]
        if msgs and msgs[0].get("role") == "user":
            by_first.setdefault(msgs[0].get("content") or "", []).append(body)
    kept = passed = no_match = 0
    with open(out_path, "w") as out:
        for r in rows:
            if not r.get("pass"):
                continue
            passed += 1
            # (bench/run.py names a record FAMILY-N-runR.json)
            try:
                rec = json.load(open(os.path.join(result_dir, "runs", f"{r['id'].replace('#', '-')}-run{r['run']}.json")))
            except (OSError, ValueError):
                rec = None
            if rec is None:
                no_match += 1
                continue
            msgs = rec["result"]["messages"]
            if not msgs or msgs[-1].get("role") != "assistant" or msgs[-1].get("tool_calls"):
                no_match += 1
                continue
            sent = msgs[:-1]
            # the chat's last request of this conversation: its messages are the record's, but the last
            best = None
            for body in by_first.get(sent[0].get("content") or "", []):
                bm = [m for m in body.get("messages", []) if m.get("role") != "system"]
                if len(bm) == len(sent) and all(same(x, y) for x, y in zip(bm, sent)):
                    best = body
            if best is None:
                no_match += 1
                continue
            out.write(json.dumps({"id": r["id"], "family": r["family"], "split": r.get("split"),
                                  "tools": best.get("tools") or [],
                                  "chat_template_kwargs": best.get("chat_template_kwargs") or {},
                                  "messages": [norm(m) for m in best["messages"]] + [norm(msgs[-1])]},
                                 ensure_ascii=False) + "\n")
            kept += 1
    print(f"{len(rows)} conversations, {passed} passed, {kept} written to {out_path}, "
          f"{no_match} passed but not matched to a logged request")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
