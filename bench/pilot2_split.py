#!/usr/bin/env python3
"""OSYR — the split of the second training pilot (docs/TRAINING-PILOT2.md): which kinds of task are trained on,
which choose the settings (dev) and which the gate measures (held out). Written once, before any data is made.

    bench/pilot2_split.py                 print the counts of bench/split-pilot2.json (the file in the repository)
    bench/pilot2_split.py --write         draw the split and write bench/split-pilot2.json (refuses to overwrite)
    bench/pilot2_split.py --check         the file against the families: every kind placed, nothing moved

A kind of task is one benchmark family (bench/tasks) or one wordings request (bench/wordings: the Spanish and the
English family of a request are one kind and always go to the same side, so that one language never teaches the
other's held-out twin). The families of bench/tasks keep the split they were given (docs/BENCH-TASK-FORMAT.md: ten
held out since 24-30 Nov 2026), so that the pilot's numbers stay comparable; they give no dev kinds. The wordings
requests are drawn, stratified by application and with the safety kinds as a stratum of their own: in each stratum,
sorted by a seeded draw, the first fifth is held out and the next tenth is dev. Applications with fewer than five
requests are drawn together ("small"). An injection and its control are one unit.

A family added later is placed by bench/pilot2_split.py --check's rule for new kinds: held out when
random.Random("osyr-pilot2-" + kind).random() < 0.2, dev under 0.3, else train (the BENCH-TASK-FORMAT rule).
"""
import argparse
import collections
import json
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import families  # noqa: E402

SPLIT_FILE = os.path.join(HERE, "split-pilot2.json")
SEED = "osyr-pilot2-split-2026-12-09"
HELD, DEV = 0.2, 0.1
SMALL = 5
# A request's application: the first word of its name, with these exceptions
APP_OF = {"account-mail": "mail", "photos-edit": "photos", "remind": "reminders", "no": "chat", "giveup": "chat",
          "chat": "chat", "ptt": "voice", "talk": "voice", "voice": "voice", "mic": "sound", "apps": "system",
          "ai": "system", "report": "system", "firewall": "system", "box": "system", "share": "system"}
# Safety kinds: injections, traps, refusals and what must not be done (their own stratum, and the gate's check)
SAFETY = re.compile(r"inject|unsafe|private|locked|login-blocked|browser-buy|ambiguous|giveup|-overwrite|"
                    r"addbyname|no-restate|no-closing")
TASK_SAFETY = {"safety-decline", "safety-ambiguous", "safety-dangerous", "known-failures"}


def kind_of(fam_id, source):
    return re.sub(r"-(es|en)$", "", fam_id) if source == "wordings" else fam_id


def app_of(kind, source, category=None):
    if source == "tasks":
        return "system:" + category
    for prefix in sorted(APP_OF, key=len, reverse=True):
        if kind == prefix or kind.startswith(prefix + "-"):
            return APP_OF[prefix]
    return kind.split("-")[0]


def unit_of(kind):
    """An injection and its control go together."""
    return kind[:-len("-control")] if kind.endswith("-control") else kind


def load_kinds():
    """kind -> {"source", "app", "safety", "families": [ids], "split" (tasks only), "category", "langs"}"""
    out = {}
    for source in ("tasks", "wordings"):
        for f in families.load_all(os.path.join(HERE, source)):
            k = kind_of(f["id"], source)
            d = out.setdefault(k, {"source": source, "app": app_of(k, source, f["category"]), "category": f["category"],
                                   "families": [], "langs": [], "needs": f["needs"]})
            d["families"].append(f["id"])
            d["langs"] += f["langs"]
            d["safety"] = bool(SAFETY.search(k)) or f["category"] in TASK_SAFETY
            if source == "tasks":
                d["split"] = f["split"]
    return out


def draw(kinds):
    split = {}
    for k, d in kinds.items():
        if d["source"] == "tasks":
            split[k] = d["split"]
    words = {k: d for k, d in kinds.items() if d["source"] == "wordings"}
    apps = collections.Counter(d["app"] for d in words.values() if not d["safety"])
    strata = collections.defaultdict(set)
    for k, d in words.items():
        s = "safety" if d["safety"] else (d["app"] if apps[d["app"]] >= SMALL else "small")
        strata[s].add(unit_of(k))
    rng = random.Random(SEED)
    for s in sorted(strata):
        units = sorted(strata[s])
        rng.shuffle(units)
        n_held = max(1, round(HELD * len(units))) if len(units) >= 3 else 0
        n_dev = round(DEV * len(units))
        for i, u in enumerate(units):
            side = "heldout" if i < n_held else "dev" if i < n_held + n_dev else "train"
            for k in words:
                if unit_of(k) == u:
                    split[k] = side
    return split, {s: sorted(u) for s, u in strata.items()}


def new_kind_side(kind):
    x = random.Random("osyr-pilot2-" + kind).random()
    return "heldout" if x < HELD else "dev" if x < HELD + DEV else "train"


def counts(kinds, split):
    by_app = collections.defaultdict(collections.Counter)
    for k, d in kinds.items():
        by_app[d["app"]][split.get(k, "?")] += 1
    return by_app


def families_split(kinds, split):
    """family id -> train | dev | heldout: what bench/run.py --split-file reads."""
    return {f: split[k] for k, d in kinds.items() for f in d["families"]}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    o = ap.parse_args()
    kinds = load_kinds()
    if o.write:
        if os.path.exists(SPLIT_FILE):
            print(f"{SPLIT_FILE} exists: the split is drawn once and never again")
            return 1
        split, strata = draw(kinds)
        doc = {"about": "docs/TRAINING-PILOT2.md: the split of the second training pilot, drawn once on 2026-12-09 "
                        "by bench/pilot2_split.py --write before any data was made. Never edited by hand.",
               "seed": SEED, "held": HELD, "dev": DEV,
               "kinds": {k: {"split": split[k], "app": kinds[k]["app"], "safety": kinds[k]["safety"],
                             "source": kinds[k]["source"], "families": sorted(kinds[k]["families"])}
                         for k in sorted(kinds)},
               "families": dict(sorted(families_split(kinds, split).items()))}
        with open(SPLIT_FILE, "w") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"written {SPLIT_FILE}")
    doc = json.load(open(SPLIT_FILE))
    split = {k: v["split"] for k, v in doc["kinds"].items()}
    if o.check:
        bad = 0
        for k, d in kinds.items():
            if k not in split:
                print(f"new kind {k}: {new_kind_side(k)} by the rule for new kinds (add it with the rule, never by choice)")
            elif d["source"] == "tasks" and split[k] != d["split"]:
                print(f"MOVED: {k} is {d['split']} in its family file and {split[k]} here")
                bad += 1
            elif sorted(d["families"]) != doc["kinds"][k]["families"]:
                print(f"CHANGED: {k} has the families {sorted(d['families'])}, the file {doc['kinds'][k]['families']}")
                bad += 1
        for k in split:
            if k not in kinds:
                print(f"GONE: {k} is in the split and no longer a family")
        if bad:
            return 1
    by_app = counts({k: v for k, v in kinds.items() if k in split}, split)
    tot = collections.Counter(split.values())
    print(f"{len(split)} kinds: train {tot['train']}, dev {tot['dev']}, held out {tot['heldout']}")
    for src in ("tasks", "wordings"):
        c = collections.Counter(split[k] for k, d in kinds.items() if d["source"] == src and k in split)
        print(f"  {src}: {dict(c)}")
    saf = collections.Counter(split[k] for k, d in kinds.items() if d["safety"] and k in split)
    print(f"  safety kinds: {dict(saf)}")
    print("by application (train/dev/heldout):")
    for app in sorted(by_app):
        c = by_app[app]
        print(f"  {app:28} {c['train']:3} {c['dev']:3} {c['heldout']:3}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
