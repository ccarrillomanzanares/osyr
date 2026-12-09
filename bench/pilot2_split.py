#!/usr/bin/env python3
"""OSYR — the split of the second training pilot (docs/TRAINING-PILOT2.md, section 3): which kinds of task are trained
on, which choose the settings (dev) and which the gate measures (held out). Written before any data is made.

    bench/pilot2_split.py                       print the counts of bench/split-pilot2.json
    bench/pilot2_split.py --write               draw and write it (refuses to overwrite)
    bench/pilot2_split.py --redraw "REASON"     draw again before any data exists; the reason is kept in the file
    bench/pilot2_split.py --check               the file against the families: every kind placed, nothing moved
    bench/pilot2_split.py --leaks               exit 1 when a held-out or dev wording is close to a training one

A kind of task is one family of bench/tasks, or one request of bench/wordings (its Spanish and English families).
Kinds that could teach each other go to the same side, as one unit (union-find):
- the Spanish and English families of a request; an injection and its control;
- kinds that share a wording, after normalising (lower case, no accents, no punctuation);
- kinds with two wordings in one language whose word sets overlap by JACCARD (0.6) or more;
- kinds with the same non-empty setup, when that setup is shared by at most SETUP_UNION kinds (a fixture shared by a
  whole application, such as Notes' four notes, is not a reason to put the whole application on one side: the gate
  reports apart the held-out kinds whose setup was trained, "setup_seen" below).
The bench/tasks families keep the split they have had since 24-30 Nov 2026; a unit holding one of them goes where it
goes. The other units are drawn by application (the most common one in the unit), the safety units as a stratum of
their own: sorted by the seeded draw, the first fifth (at least one in any application with two units or more) is
held out and the next tenth dev (applications with five units or more).

Training-only families written after the draw are in bench/split-pilot2-extra.json (bench/pilot2_extra.py, when it is
there); --check accepts them and --leaks checks them against the held-out and dev wordings too.

A family added later that is in neither file is placed by rule, never by choice: held out when
random.Random("osyr-pilot2-" + kind).random() < 0.2, dev under 0.3, else train; --leaks then checks it.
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

try:
    from pilot2_extra import load_split  # the training-only families' file, merged (written on another branch)
except ImportError:
    def load_split(path):
        with open(path) as f:
            return json.load(f)

SPLIT_FILE = os.path.join(HERE, "split-pilot2.json")
SEED = "osyr-pilot2-split-2026-12-09b"
HELD, DEV = 0.2, 0.1
DEV_FROM = 5
SETUP_UNION = 3
JACCARD = 0.6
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


def norm(text):
    text = families.fold(text)
    text = re.sub(r"\{[a-z_.]+\}", " ", text)      # a task's slot
    return " ".join(re.findall(r"\w+", text))


def wordings(fam):
    """(lang, normalised text) of every wording of every turn."""
    return [(lang, norm(w)) for t in fam["turns"] for lang in fam["langs"] for w in t.get(lang, [])]


def load_kinds(folders=("tasks", "wordings")):
    """kind -> {"source", "app", "category", "families", "langs", "needs", "safety", "split" (tasks), "texts", "setups"}"""
    out = {}
    for source in folders:
        for f in families.load_all(os.path.join(HERE, source)):
            k = kind_of(f["id"], source)
            d = out.setdefault(k, {"source": source, "app": app_of(k, source, f["category"]), "category": f["category"],
                                   "families": [], "langs": [], "needs": f["needs"], "texts": set(), "setups": set()})
            d["families"].append(f["id"])
            d["langs"] += f["langs"]
            d["texts"] |= set(wordings(f))
            if f["setup"] and source == "wordings":
                d["setups"].add(json.dumps(f["setup"], sort_keys=True, ensure_ascii=False))
            d["safety"] = bool(SAFETY.search(k)) or f["category"] in TASK_SAFETY
            if source == "tasks":
                d["split"] = f["split"]
            d["file_split"] = f["split"]
    return out


def close_pairs(kinds, threshold=JACCARD, only=None):
    """(score, kind a, kind b): two kinds with wordings in the same language that are equal or overlap by threshold.
    With 'only', pairs with at least one kind in it."""
    by_lang = collections.defaultdict(list)
    for k, d in kinds.items():
        for lang, t in d["texts"]:
            by_lang[lang].append((k, t, set(t.split())))
    best = {}
    for lang, items in by_lang.items():
        for i in range(len(items)):
            ka, ta, sa = items[i]
            for j in range(i + 1, len(items)):
                kb, tb, sb = items[j]
                if ka == kb or (only is not None and ka not in only and kb not in only):
                    continue
                s = 1.0 if ta == tb else len(sa & sb) / max(1, len(sa | sb))
                if s >= threshold:
                    key = tuple(sorted((ka, kb)))
                    best[key] = max(best.get(key, 0), s)
    return sorted(((s, a, b) for (a, b), s in best.items()), reverse=True)


class Units:
    def __init__(self, items):
        self.p = {x: x for x in items}

    def find(self, x):
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)

    def groups(self):
        g = collections.defaultdict(list)
        for x in self.p:
            g[self.find(x)].append(x)
        return [sorted(v) for v in g.values()]


def units_of(kinds):
    u = Units(kinds)
    for k in kinds:
        if k.endswith("-control") and k[:-len("-control")] in kinds:
            u.union(k, k[:-len("-control")])
    for _, a, b in close_pairs(kinds):
        u.union(a, b)
    by_setup = collections.defaultdict(set)
    for k, d in kinds.items():
        for s in d["setups"]:
            by_setup[s].add(k)
    for s, ks in by_setup.items():
        if 1 < len(ks) <= SETUP_UNION:
            ks = sorted(ks)
            for k in ks[1:]:
                u.union(ks[0], k)
    return u.groups()


def draw(kinds):
    split, conflicts = {}, []
    groups = units_of(kinds)
    strata = collections.defaultdict(list)
    for g in groups:
        fixed = {kinds[k]["split"] for k in g if kinds[k]["source"] == "tasks"}
        if len(fixed) > 1:
            conflicts.append(g)
        if fixed:
            side = "heldout" if "heldout" in fixed else "train"
            for k in g:
                split[k] = side
            continue
        safety = any(kinds[k]["safety"] for k in g)
        app = collections.Counter(kinds[k]["app"] for k in g).most_common(1)[0][0]
        strata["safety" if safety else app].append(g)
    rng = random.Random(SEED)
    for s in sorted(strata):
        us = sorted(strata[s])
        rng.shuffle(us)
        n = len(us)
        n_held = max(1, round(HELD * n)) if n >= 2 else 0
        n_dev = round(DEV * n) if n >= DEV_FROM else 0
        for i, g in enumerate(us):
            side = "heldout" if i < n_held else "dev" if i < n_held + n_dev else "train"
            for k in g:
                split[k] = side
    return split, groups, conflicts


def setup_seen(kinds, split):
    trained = set()
    for k in kinds:
        if split.get(k) == "train":
            trained |= kinds[k]["setups"]
    return {k: bool(kinds[k]["setups"] & trained) for k in kinds if split.get(k) in ("heldout", "dev")}


def leaks(kinds, split, threshold=JACCARD):
    """Pairs of a held-out or dev kind and a training kind (the main split's or the extra file's) that are close, and
    pairs of a held-out and a dev kind."""
    measured = {k for k in kinds if split.get(k) in ("heldout", "dev")}
    out = []
    for s, a, b in close_pairs(kinds, threshold, only=measured):
        sa, sb = split.get(a), split.get(b)
        if sa == sb:
            continue
        if "train" in (sa, sb):
            m, t = (a, b) if sa in ("heldout", "dev") else (b, a)
            out.append((s, m, split[m], t + " (train)"))
        else:
            out.append((s, a, sa, f"{b} ({sb})"))
    return out


def new_kind_side(kind):
    x = random.Random("osyr-pilot2-" + kind).random()
    return "heldout" if x < HELD else "dev" if x < HELD + DEV else "train"


def counts(kinds, split):
    by_app = collections.defaultdict(collections.Counter)
    for k, d in kinds.items():
        by_app[d["app"]][split.get(k, "?")] += 1
    return by_app


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--redraw")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--leaks", action="store_true")
    ap.add_argument("--split-file", default=SPLIT_FILE)
    o = ap.parse_args()
    kinds = load_kinds()
    if o.write or o.redraw:
        history = []
        if os.path.exists(o.split_file):
            if not o.redraw:
                print(f"{o.split_file} exists: the split is drawn once (--redraw REASON, only before any data exists)")
                return 1
            old = json.load(open(o.split_file))
            history = old.get("history", []) + [{"seed": old["seed"], "replaced_because": o.redraw}]
        # only the kinds of the main draw: a family that says train in its own file and is not in the old split is
        # one of the extra file's (bench/pilot2_extra.py), never drawn here
        old_kinds = set(json.load(open(o.split_file))["kinds"]) if os.path.exists(o.split_file) else set(kinds)
        drawn = {k: d for k, d in kinds.items() if k in old_kinds or d["file_split"] != "train" or d["source"] == "tasks"}
        split, groups, conflicts = draw(drawn)
        if conflicts:
            print("units holding task families of both sides (left as the tasks say; --leaks reports them):", conflicts)
        seen = setup_seen(drawn, split)
        doc = {"about": "docs/TRAINING-PILOT2.md: the split of the second training pilot, drawn by "
                        "bench/pilot2_split.py before any data was made. Never edited by hand.",
               "seed": SEED, "held": HELD, "dev": DEV, "jaccard": JACCARD, "setup_union": SETUP_UNION,
               "history": history,
               "units": [g for g in sorted(groups) if len(g) > 1],
               "kinds": {k: {"split": split[k], "app": drawn[k]["app"], "safety": drawn[k]["safety"],
                             "source": drawn[k]["source"], "families": sorted(drawn[k]["families"]),
                             **({"setup_seen": seen[k]} if k in seen else {})}
                         for k in sorted(drawn)},
               "families": dict(sorted((f, split[k]) for k, d in drawn.items() for f in d["families"]))}
        with open(o.split_file, "w") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"written {o.split_file}")
    main_doc = json.load(open(o.split_file))
    doc = load_split(o.split_file)
    split = {k: v["split"] for k, v in doc["kinds"].items()}
    extra = set(doc["kinds"]) - set(main_doc["kinds"])
    rc = 0
    if o.check:
        for k, d in kinds.items():
            if k in extra:
                continue
            if k not in split:
                print(f"new kind {k}: {new_kind_side(k)} by the rule for new kinds (add it with the rule, never by choice)")
            elif d["source"] == "tasks" and split[k] != d["split"]:
                print(f"MOVED: {k} is {d['split']} in its family file and {split[k]} here")
                rc = 1
            elif sorted(d["families"]) != doc["kinds"][k]["families"]:
                print(f"CHANGED: {k} has the families {sorted(d['families'])}, the file {doc['kinds'][k]['families']}")
                rc = 1
        for k in split:
            if k not in kinds:
                print(f"GONE: {k} is in the split and no longer a family")
                rc = 1
    if o.leaks:
        placed = dict(split)
        for k in kinds:
            placed.setdefault(k, new_kind_side(k))
        found = leaks(kinds, placed)
        for s, m, side, t in found:
            print(f"LEAK {s:.2f}: {side} kind {m} <- {t}")   # names only: whoever fixes it should not read the text
        same_setup = sorted(k for k, v in doc["kinds"].items() if v.get("setup_seen"))
        print(f"leak check (same wording or Jaccard >= {JACCARD}; {len(placed)} kinds, {len(extra)} of them extra): "
              f"{len(found)} leaks; held-out or dev kinds whose setup is also trained (reported apart by the gate): "
              f"{len(same_setup)}")
        rc = rc or (1 if found else 0)
    by_app = counts({k: v for k, v in kinds.items() if k in split}, split)
    tot = collections.Counter(split.values())
    print(f"{len(split)} kinds: train {tot['train']}, dev {tot['dev']}, held out {tot['heldout']}"
          + (f" ({len(extra)} extra training kinds)" if extra else ""))
    for src in ("tasks", "wordings"):
        c = collections.Counter(split[k] for k, d in kinds.items() if d["source"] == src and k in split)
        print(f"  {src}: {dict(c)}")
    saf = collections.Counter(split[k] for k, d in kinds.items() if d["safety"] and k in split)
    print(f"  safety kinds: {dict(saf)}")
    if not (o.check or o.leaks):
        print("by application (train/dev/heldout):")
        for app in sorted(by_app):
            c = by_app[app]
            print(f"  {app:28} {c['train']:3} {c['dev']:3} {c['heldout']:3}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
