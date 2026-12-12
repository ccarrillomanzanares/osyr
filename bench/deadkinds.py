#!/usr/bin/env python3
"""OSYR — after an exam, before any training: the kinds of task that no model passes, and the ones even the
best model mostly fails. Each of them is read (a few failed conversations) and named: ours (a fixture, a
check, a command the model cannot see) or the models'. While one is left without an explanation, the
numbers of that exam are not a gate and nothing is trained on them.

    bench/deadkinds.py NAME=FOLDER[,FOLDER...] ... [--dead 5] [--low 50] [--explained bench/dead-kinds.json]

NAME is a model and FOLDER a results folder of bench/run.py for it (several: its sets). A kind is a family
without its language (videos-play-es -> videos-play). Printed: the kinds where every model is at or under
--dead per cent, with the check that fails most; then the kinds where the best model is under --low. Exit 1
when a dead kind is not in the --explained file ({"kind": "why it is dead and what is done about it"}).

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
import families  # noqa: E402


def kinds():
    """family id -> kind, for every family of the repository (an unknown id: without a two-letter ending)."""
    out = {}
    for folder in ("tasks", "wordings"):
        for f in families.load_all(os.path.join(HERE, folder)):
            langs = f.get("langs") or []
            one = len(langs) == 1 and f["id"].endswith("-" + langs[0])
            out[f["id"]] = f["id"][:-len(langs[0]) - 1] if one else f["id"]
    return out


def load(folders, kind_of):
    """kind -> {"n", "pass", "failed": Counter of the first failed check}."""
    out = collections.defaultdict(lambda: {"n": 0, "pass": 0, "failed": collections.Counter()})
    for folder in folders:
        with open(os.path.join(folder, "results.jsonl")) as f:
            for line in f:
                if not line.strip():
                    continue
                r = json.loads(line)
                fam = r["family"]
                k = out[kind_of.get(fam) or re.sub(r"-(%s)$" % "|".join(families.LANGS), "", fam)]
                k["n"] += 1
                k["pass"] += bool(r["pass"])
                if not r["pass"] and r.get("failed"):
                    k["failed"][r["failed"][0]] += 1
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("models", nargs="+", help="NAME=FOLDER[,FOLDER...]")
    ap.add_argument("--dead", type=float, default=5.0)
    ap.add_argument("--low", type=float, default=50.0)
    ap.add_argument("--explained", default=os.path.join(HERE, "dead-kinds.json"))
    o = ap.parse_args()
    kind_of = kinds()
    data = {}
    for m in o.models:
        name, _, folders = m.partition("=")
        data[name] = load(folders.split(","), kind_of)
    explained = {}
    if os.path.exists(o.explained):
        with open(o.explained) as f:
            explained = json.load(f)
    names = list(data)
    every = sorted(set.intersection(*(set(d) for d in data.values())))   # the kinds every model was asked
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
    print(f"{len(every)} kinds asked of every model ({', '.join(names)}).\n")
    print(f"## Dead: every model at or under {o.dead:g} % — {len(dead)} kinds, {share(dead):.1f} % of the results\n")
    print(table(dead) if dead else "none")
    print(f"\n## Low: the best model under {o.low:g} % — {len(low)} kinds, {share(low):.1f} % of the results\n")
    print(table(low) if low else "none")
    unexplained = [k for k in dead if k not in explained]
    if unexplained:
        print(f"\nNOT EXPLAINED ({len(unexplained)}): " + ", ".join(unexplained)
              + f"\nRead a few failed conversations of each and write the cause in {os.path.relpath(o.explained)}; "
                "until then these numbers are not a gate and nothing is trained on them.")
    return 1 if unexplained else 0


if __name__ == "__main__":
    sys.exit(main())
