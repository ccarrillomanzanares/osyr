#!/usr/bin/env python3
"""OSYR — writes a solution (bench/solutions/, for bench/solvable.py) for every family that has none, from a
conversation of a real run that passed: its tool calls and answers, in order, become the script. A family
some model has passed needs nobody to write its solution by hand; the families left without one are the
ones no model passes, and those are written and looked at by hand.

    bench/solutions_from_runs.py RUN_FOLDER... [--tasks DIR]... [--solutions DIR] [--redo]

RUN_FOLDER is a results folder of bench/run.py (it has runs/*.json). Of the passing conversations of a
family, the one with the fewest tool calls is taken. The file says where it came from and which variant it
is a solution of ("from", "variant"): bench/solvable.py plays it on that same variant. --redo writes again
the solutions that came from runs (never one written by hand: those have no "from"), keeping every field
added to them by hand ("idle_passes"...). A conversation that broke (verify.broken_turns: the chat's notice
that it could not go on, an empty answer, a call written as words) is never taken, whatever its verdict said.
"""
import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import families  # noqa: E402
import solvable  # noqa: E402
import verify  # noqa: E402


def script_of(messages):
    """The conversation as a script: one list of steps per user turn. None when it cannot be one."""
    script = []
    for m in messages:
        if m.get("role") == "user":
            script.append([])
        elif m.get("role") == "assistant" and script:
            calls = m.get("tool_calls") or []
            for c in calls:
                f = c.get("function") or {}
                args = f.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args or "{}")
                    except ValueError:
                        return None
                if not f.get("name") or not isinstance(args, dict):
                    return None
                script[-1].append({"call": f["name"], "args": args})
            if not calls and isinstance(m.get("content"), str) and m["content"].strip():
                script[-1].append({"say": m["content"]})
    return script or None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--tasks", action="append")
    ap.add_argument("--solutions", default=solvable.SOLUTIONS)
    ap.add_argument("--redo", action="store_true")
    o = ap.parse_args()
    fams = {f["id"]: f for folder in o.tasks or [os.path.join(HERE, "tasks"), os.path.join(HERE, "wordings")]
            for f in families.load_all(folder)}
    os.makedirs(o.solutions, exist_ok=True)
    want, kept = set(), {}    # kept: the fields of a solution from a run that --redo keeps (written by hand)
    for fid, fam in fams.items():
        sol = solvable.solution_of(fam, o.solutions)
        if sol is None:
            want.add(fid)
        elif o.redo and sol["name"] == fid:
            with open(os.path.join(o.solutions, fid + ".json")) as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("from"):
                want.add(fid)
                kept[fid] = {k: v for k, v in data.items() if k not in ("from", "variant", "script")}
    best = {}   # family -> [(calls, n, path), ...], the best first
    for folder in o.runs:
        rows = os.path.join(folder, "results.jsonl")
        if not os.path.exists(rows):
            print(f"{folder}: no results.jsonl", file=sys.stderr)
            continue
        with open(rows) as f:
            for line in f:
                if not line.strip():
                    continue
                r = json.loads(line)
                if r["pass"] and r["family"] in want:
                    key = (r["calls"], r["n"], os.path.join(folder, "runs", f"{r['id'].replace('#', '-')}-run{r['run']}.json"))
                    best.setdefault(r["family"], []).append(key)
    written, done = 0, set()
    for fid, keys in sorted(best.items()):
        for calls, n, path in sorted(keys):
            try:
                with open(path) as f:
                    d = json.load(f)
            except (OSError, ValueError) as e:
                print(f"{fid}: {path}: {e}", file=sys.stderr)
                continue
            if verify.broken_turns(d.get("variant") or {}, d["result"]):
                continue
            script = script_of(d["result"].get("messages") or [])
            if script is None:
                print(f"{fid}: {path}: not a conversation a script can play", file=sys.stderr)
                continue
            where = os.path.basename(os.path.dirname(os.path.dirname(path))) + "/" + os.path.basename(path)[:-5]
            with open(os.path.join(o.solutions, fid + ".json"), "w") as f:
                json.dump({"from": where, "variant": n, "script": script, **kept.get(fid, {})}, f, ensure_ascii=False,
                          indent=1)
                f.write("\n")
            written += 1
            done.add(fid)
            break
    left = sorted({solvable.kind_of(fams[f]) for f in want - done})
    print(f"{written} solutions written from runs; {len(want - done)} families ({len(left)} kinds) have no "
          f"passing conversation in these runs:\n" + ", ".join(left))
    return 0


if __name__ == "__main__":
    sys.exit(main())
