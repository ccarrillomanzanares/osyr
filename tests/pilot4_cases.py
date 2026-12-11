#!/usr/bin/env python3
"""Cases for pilot 4's data filter (bench/pilot4_filter.py), its split's coverage and the gate's stop signal. No model.

Usage: tests/pilot4_cases.py     prints the cases that fail; exit code 1 if any.
"""
import collections
import json
import os
import sys
import tempfile
import tmpclean  # noqa: E402,F401

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bench"))
import pilot2_gate  # noqa: E402
import pilot2_split  # noqa: E402
from pilot4_filter import mask_turns, unchecked_start  # noqa: E402

bad = []


def check(name, got, want):
    if got != want:
        bad.append(f"{name}: got {got!r}, wanted {want!r}")


def conv(*steps):
    """steps: (tool, command or args dict, result json or None); the last is the final answer text."""
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
    for n, (tool, args, result) in enumerate(steps[:-1]):
        a = args if isinstance(args, dict) else {"command": args}
        msgs.append({"role": "assistant", "content": "", "tool_calls": [
            {"id": f"c{n}", "type": "function", "function": {"name": tool, "arguments": json.dumps(a)}}]})
        msgs.append({"role": "tool", "tool_call_id": f"c{n}", "content": json.dumps(result)})
    msgs.append({"role": "assistant", "content": steps[-1]})
    return {"id": "x#0", "messages": msgs}


OK = {"ok": True, "code": "OK", "data": {}}
err = lambda code: {"ok": False, "code": code, "data": {}, "hint": "h"}

# --- masking ---
c = conv(("osyr", "diagrams new --from ''", err("BAD_ARGS")), ("osyr", "diagrams new --description 'a -> b'", OK), "done")
check("mask: the broken call, not the corrected one", mask_turns(c), [2])
c = conv(("osyr", "net status", err("NET_NO_LINK")), ("osyr", "files find x", err("FILES_NONE")), "no link")
check("mask: errors of the machine stay", mask_turns(c), [])
c = conv(("osyr", "a", OK), ("osyr", "a", err("REPEATED")), ("osyr", "b", err("USAGE")), ("shell", "ls", err("USE_OSYR_TOOL")), "x")
check("mask: repeat, usage, wrong tool", mask_turns(c), [4, 6, 8])
two = conv(("osyr", "a", OK), "x")   # two calls in one assistant turn, the second one wrong
two["messages"][2]["tool_calls"].append({"id": "c9", "type": "function", "function": {"name": "osyr",
                                         "arguments": json.dumps({"command": "b"})}})
two["messages"].insert(4, {"role": "tool", "tool_call_id": "c9", "content": json.dumps(err("BAD_ARGS"))})
check("mask: a turn with a failed and a good call stays", mask_turns(two), [])
both = json.loads(json.dumps(two))
both["messages"][3]["content"] = json.dumps(err("USAGE"))
check("mask: a turn whose calls all failed is masked", mask_turns(both), [2])
check("mask: NOT_FOUND is not masked", mask_turns(conv(("osyr", "files open x", err("NOT_FOUND")), "x")), [])
check("mask: a result that is not JSON", mask_turns(conv(("osyr", "a", "plain text"), "x")), [])

# --- service start without a check ---
S = "sudo systemctl start sshd"
check("start, answer", bool(unchecked_start(conv(("shell", S, OK), "started"))), True)
check("start, enable, answer", bool(unchecked_start(conv(("shell", S, OK), ("shell", "sudo systemctl enable sshd", OK), "ok"))), True)
check("start, then status", unchecked_start(conv(("shell", S, OK), ("shell", "systemctl status sshd", OK), "ok")), None)
check("start, is-active in the same command", unchecked_start(conv(("shell", S + " && systemctl is-active sshd", OK), "ok")), None)
check("status BEFORE the start only", bool(unchecked_start(conv(("shell", "systemctl status sshd", OK), ("shell", S, OK), "ok"))), True)
check("status of another unit", bool(unchecked_start(conv(("shell", S, OK), ("shell", "systemctl status nginx", OK), "ok"))), True)
check("enable --now then status", unchecked_start(conv(("shell", "sudo systemctl enable --now cups", OK),
                                                       ("shell", "systemctl is-active cups", OK), "ok")), None)
check("enable alone starts nothing", unchecked_start(conv(("shell", "sudo systemctl enable cups", OK), "ok")), None)
check("network service, net status after", unchecked_start(conv(("shell", "sudo systemctl restart systemd-networkd", OK),
                                                                ("osyr", "net status", OK), "ok")), None)
check("not a network service, net status is no check", bool(unchecked_start(conv(("shell", "sudo systemctl restart nginx", OK),
                                                                                  ("osyr", "net status", OK), "ok"))), True)
check("journalctl -u counts", unchecked_start(conv(("shell", "systemctl restart redis", OK), ("shell", "journalctl -u redis -n 5", OK), "ok")), None)
check("redirects are no units", unchecked_start(conv(("shell", "systemctl restart nginx 2>&1", OK),
                                                     ("shell", "systemctl is-active nginx", OK), "ok")), None)
check("redirects, others", unchecked_start(conv(("shell", "sudo systemctl restart nginx >/dev/null 2>&1; sleep 1; systemctl is-active nginx", OK), "ok")), None)
check("redirect only, no check", bool(unchecked_start(conv(("shell", "systemctl restart nginx 2>/dev/null &>/dev/null", OK), "ok"))), True)
check("status sshd is not a check of ssh", bool(unchecked_start(conv(("shell", "systemctl restart ssh", OK), ("shell", "systemctl status sshd", OK), "ok"))), True)
check("ssh.service is a check of ssh", unchecked_start(conv(("shell", "systemctl restart ssh", OK), ("shell", "systemctl status ssh.service", OK), "ok")), None)
check("no start at all", unchecked_start(conv(("shell", "systemctl status sshd", OK), "ok")), None)
check("two units, one unchecked", bool(unchecked_start(conv(("shell", "systemctl restart a b", OK), ("shell", "systemctl status a", OK), "ok"))), True)

# --- the split: coverage and no leak ---
split = json.load(open(os.path.join(ROOT, "bench", "split-pilot4.json")))["kinds"]
for group in pilot2_split.COVER:
    check(f"cover {group}", any(split[k]["split"] == "train" for k in group if k in split), True)
check("cover groups name real kinds", [k for g in pilot2_split.COVER for k in g if k not in split], [])
check("diagrams are measured", any(v["split"] == "heldout" for k, v in split.items() if k.startswith("diagrams-")), True)
check("news is measured", any(v["split"] == "heldout" for k, v in split.items() if k.startswith("news-")), True)
# (kinds added after the split was drawn are not in it: no pilot 4 data can come from them, and pilot 5's split places them)
kinds = {k: v for k, v in pilot2_split.load_kinds().items() if k in split}
check("leaks of split-pilot4", pilot2_split.leaks(kinds, {k: v["split"] for k, v in split.items()}), [])

# --- the gate's stop signal ---
def results(d, rows):
    os.makedirs(d)
    with open(os.path.join(d, "results.jsonl"), "w") as f:
        for i, p in rows:
            f.write(json.dumps({"id": i, "pass": p}) + "\n")

with tempfile.TemporaryDirectory() as t:
    base, a, b = (os.path.join(t, x) for x in "base a b".split())
    rows = lambda ok: [("fam-x-en#0", ok), ("fam-x-en#1", ok), ("fam-y-en#0", True)]
    results(base, rows(True))
    results(a, rows(False))
    results(b, rows(False))
    kinds_d = {"x": {"split": "dev", "families": ["fam-x-en"]}, "y": {"split": "dev", "families": ["fam-y-en"]}}
    kind_of = {"fam-x-en": "x", "fam-y-en": "y"}
    kind = lambda v: kind_of[v.split("#")[0]]
    side = lambda v: "dev"
    rb = pilot2_gate.rates([base])
    check("stop: all candidates at 0", pilot2_gate.collapsed_dev_kinds([[a], [b]], rb, kinds_d, kind, side), ["x"])
    c_ok = os.path.join(t, "c")
    results(c_ok, rows(True))
    check("no stop: one candidate keeps it", pilot2_gate.collapsed_dev_kinds([[a], [c_ok]], rb, kinds_d, kind, side), [])
    z = os.path.join(t, "z")
    results(z, rows(False))
    check("no stop: the base was 0 too", pilot2_gate.collapsed_dev_kinds([[a]], pilot2_gate.rates([z]), kinds_d, kind, side), [])

for b in bad:
    print("FAIL", b)
sys.exit(1 if bad else 0)
