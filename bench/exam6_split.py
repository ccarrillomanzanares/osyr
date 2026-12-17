#!/usr/bin/env python3
"""OSYR — the split of exam 6 (the baseline exam of v0.63.0 on Lambda, 17 Dec 2026): pilot 5's split
(bench/split-pilot5.json) with the families added since 12 Dec 2026 placed on it by pilot 5's own method
(bench/pilot5_split.py: every kind of pilot 5 keeps its side; a new kind goes by pilot2_split.new_kind_side, or with
its measured close neighbours). So the exam's held-out, dev and trained-task sets are pilot 5's and exam 5's
(run 12120948) for every kind that existed, and today's held-out set is those plus the new kinds the rule holds out.

    bench/exam6_split.py              print what it would place, write nothing
    bench/exam6_split.py --write      write bench/split-exam6.json (refuses to overwrite)
    bench/exam6_split.py --counts     the variants of each exam set, old kinds and new kinds apart
    bench/exam6_split.py --write-newtrain   write bench/split-exam6-newtrain.json: the families of the new kinds the
                                      rule put on the train side, all named "heldout", for the exam's last set
                                      (information only: no model was ever trained on a kind added after pilot 5)

Never edited by hand. "new" in --counts and in the file's "new_kinds" is a kind that split-pilot5.json does not name.
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import families  # noqa: E402
import pilot2_split as P  # noqa: E402
import pilot5_split as P5  # noqa: E402

BASE = os.path.join(HERE, "split-pilot5.json")
OUT = os.path.join(HERE, "split-exam6.json")
NEWTRAIN = os.path.join(HERE, "split-exam6-newtrain.json")
# The exam's sets (remote/exam6.sh in ~/lambda-run): (name, folder, split, measure-only, variants, runs)
SETS = [("heldout-tasks", "tasks", "heldout", "all", families.BENCH_VARIANTS, 3),
        ("heldout-wordings", "wordings", "heldout", "skip", 12, 3),
        ("train-tasks", "tasks", "train", "all", families.BENCH_VARIANTS, 1),
        ("langs-heldout", "wordings", "heldout", "only", 12, 1),
        ("dev", "wordings", "dev", "skip", 12, 1)]
# (new-train: run with --split-file split-exam6-newtrain.json --split heldout --measure-only skip, 12 variants, 1 run)


def build(base_path):
    base = json.load(open(base_path))
    kinds = P.load_kinds()
    gone = sorted(set(base["kinds"]) - set(kinds))
    if gone:
        raise SystemExit(f"kinds of {base_path} that are no longer families: {gone}")
    split, log = P5.place(kinds, base["kinds"])
    return base, kinds, split, log


def counts(split_doc, base_doc):
    """{set: (families, variants, results, of them in new kinds: families, variants)}"""
    fam_side = split_doc["families"]
    old_kinds = set(base_doc["kinds"])
    fam_kind = {f: k for k, d in split_doc["kinds"].items() for f in d["families"]}
    out = {}
    for name, folder, side, mo, nv, runs in SETS:
        nf = nvar = nnf = nnv = 0
        for f in families.load_all(os.path.join(HERE, folder)):
            if f["id"] not in fam_side:
                continue
            if fam_side[f["id"]] != side:
                continue
            if mo != "all" and bool(f.get("measure_only")) != (mo == "only"):
                continue
            v = len(families.variants(f, nv, 0))
            nf += 1
            nvar += v
            if fam_kind.get(f["id"]) not in old_kinds:
                nnf += 1
                nnv += v
        out[name] = (nf, nvar, nvar * runs, nnf, nnv)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--counts", action="store_true")
    ap.add_argument("--write-newtrain", action="store_true")
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--out", default=OUT)
    o = ap.parse_args()
    if o.write_newtrain:
        doc = json.load(open(o.out))
        fams = {f: "heldout" for k in doc["new_kinds"] if doc["kinds"][k]["split"] == "train"
                for f in doc["kinds"][k]["families"]}
        if os.path.exists(NEWTRAIN):
            print(f"{NEWTRAIN} exists")
            return 1
        with open(NEWTRAIN, "w") as f:
            json.dump({"about": "exam 6's last set, information only: the families of the kinds added after pilot 5 that "
                                f"{os.path.basename(o.out)} puts on the train side (never trained by any model yet), "
                                "named heldout so that run.py --split heldout --split-file-only runs exactly them. "
                                "Written by bench/exam6_split.py --write-newtrain; not a split for training.",
                       "families": dict(sorted(fams.items()))}, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"written {NEWTRAIN}: {len(fams)} families")
        return 0
    if o.counts:
        doc, base = json.load(open(o.out)), json.load(open(o.base))
        print(f"{'set':18} {'families':>8} {'variants':>8} {'results':>8}   new kinds: {'families':>8} {'variants':>8}")
        for name, (nf, nv, nr, nnf, nnv) in counts(doc, base).items():
            print(f"{name:18} {nf:8} {nv:8} {nr:8}   {'':11}{nnf:8} {nnv:8}")
        sides = {}
        for k, d in doc["kinds"].items():
            sides.setdefault(d["split"], [0, 0])[0 if k in base["kinds"] else 1] += 1
        print("kinds by side (pilot 5's, new): " + ", ".join(f"{s} {a}+{b}" for s, (a, b) in sorted(sides.items())))
        return 0
    base, kinds, split, log = build(o.base)
    for line in log:
        print(line)
    if not o.write:
        return 0
    if os.path.exists(o.out):
        print(f"{o.out} exists: the split is written once")
        return 1
    nb = P5.edges(kinds)
    seen = P.setup_seen(kinds, split)
    doc = {"about": "the split of exam 6 (the baseline of v0.63.0, 17 Dec 2026): split-pilot5.json with the families "
                    "added since placed by bench/exam6_split.py (pilot 5's method, bench/pilot5_split.py: pilot 5's "
                    "kinds keep their side). Never edited by hand. A measure-only family (fr, ca, de, it, pt) of a "
                    "training kind is unused: it is never trained.",
           "seed": base["seed"], "held": base["held"], "dev": base["dev"], "jaccard": base["jaccard"],
           "setup_union": base["setup_union"], "giant": base["giant"], "near": base["near"], "unused": base["unused"],
           "history": base.get("history", []) + [{"from": os.path.basename(o.base), "placed": log}],
           "new_kinds": sorted(set(kinds) - set(base["kinds"])),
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
