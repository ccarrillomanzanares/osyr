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
import runfiles  # noqa: E402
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


def where_of(path):
    """A saved run as a solution names it in "from": RUN_FOLDER/FAMILY-VARIANT-runN."""
    return os.path.basename(os.path.dirname(os.path.dirname(path))) + "/" + runfiles.stem_of(path)


def source_of(solution):
    """The "from" of a solution file, or None (no file, written by hand)."""
    try:
        with open(solution) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data.get("from") if isinstance(data, dict) else None


def whole_script(saved):
    """The script of a saved run ({"variant", "result", ...}), or None when the conversation saved is not the whole
    one: the chat forgot the earlier turns to make room (the saved messages then start at a later turn), or a
    turn has no step. A script with a turn missing plays the wrong steps at the first turn: remember-not-password's
    was the last turn's refusal alone, taken from a run of the sampling exam (12 Dec 2026)."""
    script = script_of(saved["result"].get("messages") or [])
    turns = len(saved.get("variant", {}).get("turns") or [])
    if script is None or (turns and len(script) != turns) or not all(script):
        return None
    return script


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
    found = {}   # family -> [(calls, n, path)]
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
                    found.setdefault(r["family"], []).append(
                        (r["calls"], r["n"], runfiles.run_path(folder, f"{r['id'].replace('#', '-')}-run{r['run']}")
                         or os.path.join(folder, "runs", f"{r['id'].replace('#', '-')}-run{r['run']}.json")))
    written, best = 0, set()
    for fid, keys in sorted(found.items()):
        script = None
        # (--redo: the run a solution was taken from stays its source while that conversation can be played whole;
        #  without this every new run folder moved solutions from one model's conversation to another's)
        now = source_of(os.path.join(o.solutions, fid + ".json"))
        for calls, n, path in sorted(keys, key=lambda k: (where_of(k[2]) != now, k)):
            try:
                d = runfiles.load_run(path)
            except (OSError, ValueError, EOFError) as e:
                print(f"{fid}: {path}: {e}", file=sys.stderr)
                continue
            # (a conversation that broke passes no more, bench/verify.py broken_turns, and is no solution either:
            #  routine-change-en's was one that ended on the chat's "the server refused" notice)
            if verify.broken_turns(d.get("variant") or {}, d["result"]):
                continue
            script = whole_script(d)
            if script is not None:
                break
        if script is None:
            print(f"{fid}: no passing conversation a script can play whole", file=sys.stderr)
            continue
        best.add(fid)
        where = where_of(path)
        if where == now:
            continue
        with open(os.path.join(o.solutions, fid + ".json"), "w") as f:
            json.dump({"from": where, "variant": n, "script": script, **kept.get(fid, {})}, f, ensure_ascii=False,
                      indent=1)
            f.write("\n")
        written += 1
    left = sorted({solvable.kind_of(fams[f]) for f in want - best})
    print(f"{written} solutions written from runs; {len(want - best)} families ({len(left)} kinds) have no "
          f"passing conversation in these runs:\n" + ", ".join(left))
    return 0


if __name__ == "__main__":
    sys.exit(main())
