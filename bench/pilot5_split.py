#!/usr/bin/env python3
"""OSYR — the split of training pilot 5 (docs/TRAINING-PILOT5.md): pilot 4's split (bench/split-pilot4.json, drawn
by bench/pilot2_split.py --cover with the seed osyr-pilot4-split-2026-12-11) with the families added since placed
on it, so that pilot 5's gain can be compared with pilot 4's on the same held-out kinds.

    bench/pilot5_split.py --write     write bench/split-pilot5.json (refuses to overwrite)
    bench/pilot5_split.py             print what it would place, write nothing

Why not a new draw: a draw over 448 kinds instead of 446 shifts the seeded order, and the same seed then moves about
a hundred kinds between train, dev and held out (tried on 11 Dec 2026): pilot 4 and pilot 5 would measure different
things. So every kind of pilot 4 keeps its side, and a kind it does not know is placed:
- by the rule for new kinds (pilot2_split.new_kind_side, never by choice), when it has no close-wording neighbour
  that is measured (held out or dev);
- with its measured neighbours when it has some (close wordings, or NEAR5 below) (a measured kind must never be close to a trained one): held out when
  any of them is held out, else dev. A dev neighbour of a kind placed held out goes to held out with it (a held-out
  kind must not be close to a dev one either); a train neighbour of it would become unused (none here).
The COVER groups, HOLD and the injection minimum of pilot 4 are untouched (no pilot 4 kind is trained less). Then
--check and --leaks of pilot2_split.py, and the setup_seen marks are computed again for the new training set.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pilot2_split as P  # noqa: E402

BASE = os.path.join(HERE, "split-pilot4.json")
# The same request in other words, below the Jaccard threshold (like pilot2_split.NEAR): "Make a new presentation about
# volcanoes for my class, five slides" is "Make me eight slides on the water cycle for my class". Training the new
# family would teach the held-out slides-new and make pilot 5's gain on it not comparable with pilot 4's.
NEAR5 = [("slides-new-named", "slides-new")]
OUT = os.path.join(HERE, "split-pilot5.json")


def edges(kinds):
    """pilot2_split's close-wording edges, with NEAR5."""
    nb = P.word_edges(kinds)
    for a, b in NEAR5:
        if a in kinds and b in kinds:
            nb[a].add(b)
            nb[b].add(a)
    return nb


def place(kinds, old):
    """{kind: side} over every kind, and the log of what was placed or moved."""
    nb = edges(kinds)
    split = {k: v["split"] for k, v in old.items() if k in kinds}
    log = []
    for k in sorted(set(kinds) - set(split)):
        if kinds[k]["source"] == "tasks":     # (a task family carries its own split)
            split[k] = kinds[k]["split"]
            log.append(f"{k}: {split[k]} (its family file)")
            continue
        sides = {split.get(n) for n in nb[k]} - {None, "unused", "train"}
        if not sides:
            split[k] = P.new_kind_side(k)
            log.append(f"{k}: {split[k]} by the rule for new kinds (no measured close neighbour)")
            continue
        side = "heldout" if "heldout" in sides else "dev"
        split[k] = side
        log.append(f"{k}: {side} with its close neighbours "
                   + ", ".join(f"{n} ({split.get(n, 'new')})" for n in sorted(nb[k])))
        for n in sorted(nb[k]):
            if n not in split:
                continue
            if side == "heldout" and split[n] == "dev":
                if kinds[n]["safety"] or kinds[n]["source"] == "tasks":
                    raise SystemExit(f"{n}: a safety kind or task family would move: decide by hand")
                split[n] = "heldout"
                log.append(f"  {n}: dev -> heldout (close to {k}, held out)")
            elif split[n] == "train":
                if any(n in cg for cg in P.COVER):
                    raise SystemExit(f"{n}: a COVER kind would stop being trained: decide by hand")
                split[n] = "unused"
                log.append(f"  {n}: train -> unused (close to {k}, measured)")
    return split, log


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--out", default=OUT)
    o = ap.parse_args()
    base = json.load(open(o.base))
    kinds = P.load_kinds()
    gone = sorted(set(base["kinds"]) - set(kinds))
    if gone:
        raise SystemExit(f"kinds of {o.base} that are no longer families: {gone}")
    split, log = place(kinds, base["kinds"])
    for line in log:
        print(line)
    if not o.write:
        return 0
    if os.path.exists(o.out):
        print(f"{o.out} exists: the split is written once")
        return 1
    nb = edges(kinds)
    seen = P.setup_seen(kinds, split)
    doc = {"about": "the split of training pilot 5 (docs/TRAINING-PILOT5.md): split-pilot4.json with the families "
                    "added since placed by bench/pilot5_split.py (pilot 4's kinds keep their side, so the two pilots' "
                    "gains compare on the same held-out kinds). Never edited by hand. A measure-only family (fr, ca, "
                    "de, it, pt) of a training kind is unused: it is never trained.",
           "seed": base["seed"], "held": base["held"], "dev": base["dev"], "jaccard": base["jaccard"],
           "setup_union": base["setup_union"], "giant": base["giant"], "near": base["near"] + [list(x) for x in NEAR5], "unused": base["unused"],
           "history": base.get("history", []) + [{"from": os.path.basename(o.base), "placed": log}],
           "units": [g for g in sorted(P.units_of(kinds, nb)) if len(g) > 1],
           "kinds": {k: {"split": split[k], "app": kinds[k]["app"], "safety": kinds[k]["safety"],
                         "source": kinds[k]["source"], "families": sorted(kinds[k]["families"]),
                         **({"setup_seen": seen[k]} if k in seen else {})}
                     for k in sorted(kinds)},
           "families": dict(sorted((f, "unused" if split[k] == "train" and f in d["measure_only"] else split[k])
                                   for k, d in kinds.items() for f in d["families"]))}
    with open(o.out, "w") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(f"written {o.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
