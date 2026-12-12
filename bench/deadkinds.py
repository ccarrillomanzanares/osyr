#!/usr/bin/env python3
"""OSYR — after an exam, before any training: the kinds of task that no model passes, and the ones even the
best model mostly fails. Each of them is read (a few failed conversations) and named: ours (a fixture, a
check, a command the model cannot see) or the models'. While one is left without an explanation, the
numbers of that exam are not a gate and nothing is trained on them.

    bench/deadkinds.py NAME=FOLDER[,FOLDER...] ... [--dead 5] [--low 50] [--explained bench/dead-kinds.json]

NAME is a model and FOLDER a results folder of bench/run.py for it (several: its sets). A kind is a family
without its language (videos-play-es -> videos-play). Printed: the kinds where every model is at or under
--dead per cent, with the check that fails most; then the kinds where the best model is under --low; then
the kinds whose failures are mostly "the state and the answer are right, only the way is not" (the family
checks a state or an answer, and every failed check is a trajectory one): the first place to look for a check that rejects a right conversation (the zip
made with the shell was right, the check wanted another command). Exit 1 when a dead kind is not in the
--explained file ({"kind": "why it is dead and what is done about it"}).

Why (12 Dec 2026): after pilot 5, 80 kinds had been dead for every model through four pilots (a quarter of
the held-out results), and 47 of them through our own defects; nobody looked kind by kind until the gate
failed. bench/solvable.py finds most such defects before a run; this finds the rest after it.
"""
import argparse
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from rowfilter import left_out  # noqa: E402
import families  # noqa: E402


def kinds():
    """(family id -> kind, the families that check a state or an answer besides the way), for every family of
    the repository (an unknown id: its kind is the id without a two-letter ending)."""
    out, more = {}, set()
    for folder in ("tasks", "wordings"):
        for f in families.load_all(os.path.join(HERE, folder)):
            langs = f.get("langs") or []
            one = len(langs) == 1 and f["id"].endswith("-" + langs[0])
            out[f["id"]] = f["id"][:-len(langs[0]) - 1] if one else f["id"]
            if f["expect"].get("state") or f["expect"].get("answer"):
                more.add(f["id"])
    return out, more


def load(folders, kind_of, more=()):
    """kind -> {"n", "pass", "failed": Counter of the first failed check}."""
    out = collections.defaultdict(lambda: {"n": 0, "pass": 0, "way": 0, "failed": collections.Counter(),
                                           "way_checks": collections.Counter(), "errors": 0})
    for folder in folders:
        with open(os.path.join(folder, "results.jsonl")) as f:
            for line in f:
                if not line.strip():
                    continue
                r = json.loads(line)
                fam = r["family"]
                k = out[kind_of.get(fam) or re.sub(r"-(%s)$" % "|".join(families.LANGS), "", fam)]
                if r.get("error"):      # measured nothing: in no count, no rate and no failed check (12 Dec 2026)
                    k["errors"] += 1
                    continue
                k["n"] += 1
                k["pass"] += bool(r["pass"])
                if not r["pass"] and r.get("failed"):
                    k["failed"][r["failed"][0]] += 1
                    # (only where the family checks a state or an answer too: those held, the way did not)
                    if fam in more and all(x.startswith("trajectory:") for x in r["failed"]):
                        k["way"] += 1
                        k["way_checks"].update(r["failed"])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("models", nargs="+", help="NAME=FOLDER[,FOLDER...]")
    ap.add_argument("--dead", type=float, default=5.0)
    ap.add_argument("--low", type=float, default=50.0)
    ap.add_argument("--explained", default=os.path.join(HERE, "dead-kinds.json"))
    o = ap.parse_args()
    kind_of, more = kinds()
    data = {}
    for m in o.models:
        name, _, folders = m.partition("=")
        data[name] = load(folders.split(","), kind_of, more)
    explained = {}
    if os.path.exists(o.explained):
        with open(o.explained) as f:
            explained = json.load(f)
    names = list(data)
    # the kinds every model was asked and has at least one measured row for (a kind whose rows are all errors for a
    # model is not dead: nothing was measured)
    every = sorted(k for k in set.intersection(*(set(d) for d in data.values()))
                   if all(d[k]["n"] for d in data.values()))
    rate = lambda name, k: 100.0 * data[name][k]["pass"] / data[name][k]["n"]   # noqa: E731
    dead = [k for k in every if all(rate(n, k) <= o.dead for n in names)]
    low = [k for k in every if k not in dead and max(rate(n, k) for n in names) < o.low]
    total = sum(data[names[0]][k]["n"] for k in every)

    def table(ks):
        lines = ["| kind | " + " | ".join(names) + " | the check that fails most |", "|---|" + "---|" * (len(names) + 1)]
        for k in ks:
            checks = collections.Counter()
            for n in names:
                checks.update(data[n][k]["failed"])
            first = checks.most_common(1)[0][0] if checks else ""
            lines.append(f"| {k} | " + " | ".join(f"{rate(n, k):.0f} %" for n in names) + f" | {first[:90]} |")
        return "\n".join(lines)

    share = lambda ks: 100.0 * sum(data[names[0]][k]["n"] for k in ks) / total if total else 0.0   # noqa: E731
    print(f"{len(every)} kinds asked of every model ({', '.join(names)}).")
    where = {}      # kind -> rows left out, over every model
    for d in data.values():
        for k, v in d.items():
            if v["errors"]:
                where[k] = where.get(k, 0) + v["errors"]
    print(left_out(sum(where.values()), " (kinds: " + ", ".join(f"{k} {n}" for k, n in sorted(where.items())) + ")")
          or "0 rows left out (no errors)")
    print()
    print(f"## Dead: every model at or under {o.dead:g} % — {len(dead)} kinds, {share(dead):.1f} % of the results\n")
    print(table(dead) if dead else "none")
    print(f"\n## Low: the best model under {o.low:g} % — {len(low)} kinds, {share(low):.1f} % of the results\n")
    print(table(low) if low else "none")
    # Right state and answer, wrong way: the failures of a kind (all models together) that are only trajectory checks
    way = []
    for k in every:
        fails = sum(data[n][k]["n"] - data[n][k]["pass"] for n in names)
        only = sum(data[n][k]["way"] for n in names)
        if fails >= 6 and only / fails >= 0.5:
            checks = collections.Counter()
            for n in names:
                checks.update(data[n][k]["way_checks"])
            way.append((only / fails, k, fails, checks.most_common(1)[0][0]))
    print(f"\n## Only the way is wrong in at least half of the failures — {len(way)} kinds\n")
    if way:
        print("| kind | failures | only the way | the check |\n|---|---|---|---|")
        for share_, k, fails, first in sorted(way, reverse=True):
            print(f"| {k} | {fails} | {100 * share_:.0f} % | {first[:90]} |")
    else:
        print("none")
    unexplained = [k for k in dead if k not in explained]
    if unexplained:
        print(f"\nNOT EXPLAINED ({len(unexplained)}): " + ", ".join(unexplained)
              + f"\nRead a few failed conversations of each and write the cause in {os.path.relpath(o.explained)}; "
                "until then these numbers are not a gate and nothing is trained on them.")
    return 1 if unexplained else 0


if __name__ == "__main__":
    sys.exit(main())
