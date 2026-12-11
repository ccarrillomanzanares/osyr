#!/usr/bin/env python3
"""OSYR — the training-only families added for the second pilot after its split was drawn (docs/TRAINING-PILOT2.md,
section 3): bench/split-pilot2-extra.json, next to bench/split-pilot2.json and never mixed into it.

    bench/pilot2_extra.py              print the extra kinds by application
    bench/pilot2_extra.py --write      (re)write bench/split-pilot2-extra.json from the families that say split = "train"
                                       in their own file and are not in bench/split-pilot2.json
    bench/pilot2_extra.py --check      the file against the families and the main split (exit 1 on any problem)

Every extra kind is train: these families were written for training (9 Dec 2026), not drawn. The main split is not
touched: its held-out and dev families stay what they are. Everything that reads the split (bench/run.py --split-file,
bench/sft_data.py --split-file, bench/pilot2_data.py, bench/pilot2_gate.py, bench/pilot2_split.py --check) reads
both through load_split(), which refuses an extra kind that is not train or that the main file already has.
bench/pilot2_leak.py checks that no extra wording is close to a held-out or dev one.
"""
import argparse
import collections
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import families  # noqa: E402

MAIN_FILE = os.path.join(HERE, "split-pilot2.json")
EXTRA_FILE = os.path.join(HERE, "split-pilot2-extra.json")


class SplitError(ValueError):
    pass


def extra_of(path):
    """The extra file that goes with a split file: split-pilot2.json -> split-pilot2-extra.json."""
    stem, ext = os.path.splitext(path)
    return stem + "-extra" + ext


def merge(main, extra):
    """The main split with the extra kinds added; SplitError if the extra file would move or override anything."""
    out = {**main, "kinds": dict(main["kinds"]), "families": dict(main["families"])}
    for k, d in extra.get("kinds", {}).items():
        if d.get("split") != "train":
            raise SplitError(f"extra kind {k} is {d.get('split')}: the extra file holds training kinds only")
        if k in main["kinds"]:
            raise SplitError(f"extra kind {k} is already in the main split ({main['kinds'][k]['split']})")
        out["kinds"][k] = d
    for f, s in extra.get("families", {}).items():
        if s != "train":
            raise SplitError(f"extra family {f} is {s}: the extra file holds training families only")
        if f in main["families"]:
            raise SplitError(f"extra family {f} is already in the main split ({main['families'][f]})")
        out["families"][f] = s
    return out


def load_split(path=MAIN_FILE):
    """A split file and, when it exists, its extra file, merged."""
    with open(path) as f:
        main = json.load(f)
    extra_path = extra_of(path)
    if not os.path.exists(extra_path):
        return main
    with open(extra_path) as f:
        return merge(main, json.load(f))


def current_extra(main):
    """kind -> entry for every wordings family that says train in its own file and is not in the main split."""
    import pilot2_split
    kinds = {}
    for f in families.load_all(os.path.join(HERE, "wordings")):
        if f["split"] != "train" or f["id"] in main["families"]:
            continue
        k = pilot2_split.kind_of(f["id"], "wordings")
        d = kinds.setdefault(k, {"split": "train", "app": pilot2_split.app_of(k, "wordings"),
                                 "safety": bool(pilot2_split.SAFETY.search(k)), "source": "wordings", "families": []})
        d["families"].append(f["id"])
    for d in kinds.values():
        d["families"].sort()
    return dict(sorted(kinds.items()))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    o = ap.parse_args()
    with open(MAIN_FILE) as f:
        main_split = json.load(f)
    found = current_extra(main_split)
    if o.write:
        doc = {"about": "docs/TRAINING-PILOT2.md, section 3: training-only families written for pilot 2 after the split "
                        "was drawn (9 Dec 2026). All train; bench/split-pilot2.json is not changed by them. Written by "
                        "bench/pilot2_extra.py --write.",
               "kinds": found,
               "families": {f: "train" for d in found.values() for f in d["families"]}}
        doc["families"] = dict(sorted(doc["families"].items()))
        with open(EXTRA_FILE, "w") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"written {EXTRA_FILE}")
    bad = 0
    try:
        merged = load_split(MAIN_FILE)
    except SplitError as e:
        print(f"BAD: {e}")
        return 1
    with open(EXTRA_FILE) as f:
        extra = json.load(f)
    if o.check:
        if found != extra["kinds"]:
            print("CHANGED: the extra file does not match the families (run --write)")
            for k in sorted(set(found) ^ set(extra["kinds"])):
                print(f"  {k}: {'in the families only' if k in found else 'in the file only'}")
            bad += 1
        for k, d in extra["kinds"].items():
            if len(d["families"]) != 2 or sorted(fid[-2:] for fid in d["families"]) != ["en", "es"]:
                print(f"BAD: {k} has {d['families']}: one Spanish and one English family expected")
                bad += 1
    by_app = collections.Counter(d["app"] for d in extra["kinds"].values())
    saf = sum(d["safety"] for d in extra["kinds"].values())
    train_all = sum(1 for d in merged["kinds"].values() if d["split"] == "train")
    print(f"{len(extra['kinds'])} extra kinds ({len(extra['families'])} families), {saf} of them safety; "
          f"training kinds with the main split: {train_all}")
    for app, n in sorted(by_app.items()):
        print(f"  {app:12} {n}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
