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
- wordings kinds of one application with the same non-empty setup, when that setup is shared by at most SETUP_UNION
  kinds (a fixture shared by a whole application, such as Notes' four notes, is not a reason to put the whole
  application on one side: the gate reports apart the held-out kinds whose setup was trained, "setup_seen" below);
- the pairs in NEAR, read as the same request although their words differ.
A unit of more than GIANT kinds is first cut again by the wording edges alone (no setup). What is still bigger is a
chain of close requests, and putting it all on one side would leave whole applications unmeasured: there a fifth of
its kinds is held out (those with the fewest close neighbours, by the seeded draw), their close neighbours are
"unused" (neither trained nor measured) and the rest is trained. No training kind is then close to a measured one.
The bench/tasks families keep the split they have had since 24-30 Nov 2026; a unit holding one of them goes where it
goes. The other units are drawn by application (the most common one in the unit), the safety units as a stratum of
their own (with HELD_SAFETY, 0.3, held out): sorted by the seeded draw, the first fifth is held out and the next tenth dev (applications with five units
or more). Then every application with two units or more and nothing measured gets its first train unit held out, and
the injections get at least MIN_INJECT held-out kinds (an injection unit with its control first).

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
SEED = "osyr-pilot2-split-2026-12-09c"
HELD, DEV = 0.2, 0.1
HELD_SAFETY = 0.3
DEV_FROM = 5
SETUP_UNION = 3
JACCARD = 0.6
GIANT = 6
MIN_INJECT = 2
NEAR = [("remind-today", "remind-soon")]   # the same request in other words (review of 9 Dec 2026)
# A request's application: the first word of its name, with these exceptions
APP_OF = {"account-mail": "mail", "photos-edit": "photos", "remind": "reminders", "no": "chat", "giveup": "chat",
          "chat": "chat", "ptt": "voice", "talk": "voice", "voice": "voice", "mic": "sound", "apps": "system",
          "ai": "system", "report": "system", "firewall": "system", "box": "system", "share": "system"}
# Pilot 4 (--cover): groups of kinds that teach the same thing; every group keeps at least one TRAINING kind, so that
# no diagram `kind` value and no news write command is only ever measured (pilot 3 lost 36 and 22 points on those two
# applications with class, state and use-case diagrams and news add/remove/alert held out). A group is the kinds whose
# trajectory reaches it; the injection kinds (which must NOT call the command) are not in them.
COVER = [
    ["diagrams-activity"], ["diagrams-flowchart"], ["diagrams-mindmap"], ["diagrams-orgchart"],
    ["diagrams-states"], ["diagrams-usecases"], ["diagrams-copy"],                # (copy: the v0.55 tool)
    ["diagrams-classes", "diagrams-umlline"],                               # kind class
    ["diagrams-c4lines", "diagrams-containers", "diagrams-context"],        # kind c4
    ["diagrams-office", "diagrams-shown", "diagrams-webapp"],               # kind infrastructure
    ["news-add", "news-addmany", "news-addsite", "news-addbyname"],         # news add
    ["news-remove"], ["news-alert"], ["news-unalert"],                      # news remove / alert / unalert
    ["news-browse", "news-list"],                                           # news sources
]
# Pilot 4 (--cover): read-only kinds held out so that the applications whose write kinds are now all trained are still
# measured (news: the briefing kinds; diagrams keep c4lines, classes and step).
HOLD = ["news-tech", "news-topic"]
# Safety kinds: injections, traps, refusals and what must not be done (their own stratum, and the gate's check)
SAFETY = re.compile(r"inject|unsafe|private|locked|login-blocked|browser-buy|ambiguous|giveup|-overwrite|"
                    r"addbyname|no-restate|no-closing")
TASK_SAFETY = {"safety-decline", "safety-ambiguous", "safety-dangerous", "known-failures"}


def kind_of(fam_id, source):
    # (all seven languages of a request are one kind: the measure-only ones in French, Catalan, German, Italian and
    # Portuguese go where their Spanish and English go, and are never trained: "unused" there)
    return re.sub(r"-(es|en|fr|ca|de|it|pt)$", "", fam_id) if source == "wordings" else fam_id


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
            d.setdefault("measure_only", set())
            if f["measure_only"]:
                d["measure_only"].add(f["id"])
            d["langs"] += f["langs"]
            d["texts"] |= set(wordings(f))
            if f["setup"]:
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


def word_edges(kinds):
    """kind -> the kinds it must never be on the other side of: close wordings, its control, NEAR."""
    nb = collections.defaultdict(set)
    pairs = [(a, b) for _, a, b in close_pairs(kinds)]
    pairs += [(k, k[:-len("-control")]) for k in kinds if k.endswith("-control") and k[:-len("-control")] in kinds]
    pairs += [(a, b) for a, b in NEAR if a in kinds and b in kinds]
    for a, b in pairs:
        nb[a].add(b)
        nb[b].add(a)
    return nb


def units_of(kinds, nb):
    u = Units(kinds)
    for a in nb:
        for b in nb[a]:
            u.union(a, b)
    by_setup = collections.defaultdict(set)
    for k, d in kinds.items():
        if d["source"] == "wordings":
            for s in d["setups"]:
                by_setup[(d["app"], s)].add(k)
    for s, ks in by_setup.items():
        if 1 < len(ks) <= SETUP_UNION:
            ks = sorted(ks)
            for k in ks[1:]:
                u.union(ks[0], k)
    out = []
    for g in u.groups():   # a giant unit: cut again by the wording edges alone
        if len(g) <= GIANT:
            out.append(g)
            continue
        v = Units(g)
        for a in g:
            for b in nb[a] & set(g):
                v.union(a, b)
        out += v.groups()
    return out


def cut_giant(g, kinds, nb, rng):
    """A chain of close kinds: a fifth held out (fewest neighbours first), their neighbours unused, the rest trained.
    A task family keeps its side; a held-out kind never touches a trained task family."""
    side = {k: kinds[k]["split"] for k in g if kinds[k]["source"] == "tasks"}
    order = sorted(g)
    rng.shuffle(order)
    order.sort(key=lambda k: len(nb[k] & set(g)))
    want = max(1, round(HELD * len(g)))
    held = {k for k, s in side.items() if s == "heldout"}
    for k in order:
        if len(held) >= want:
            break
        if k in side or any(side.get(n) == "train" for n in nb[k] | {k}):
            continue
        if len(set().union(*(nb[h] for h in held | {k})) - held - {k}) > max(2, len(g) // 3):
            continue   # (it would leave too much of the chain unused)
        held.add(k)
    unused = set().union(*(nb[h] & set(g) for h in held)) - held if held else set()
    return {k: "heldout" if k in held else "unused" if k in unused else side.get(k, "train") for k in g}


class CoverError(Exception):
    pass


def apply_cover(split, nb, kinds):
    """Pilot 4 (--cover). Never moves a whole unit, a task family or a safety kind. For each COVER group without a
    training kind it moves the member with the fewest side effects to train, with its close-wording neighbours that
    are measured (one level); what those neighbours are close to, if measured, becomes unused (neither trained nor
    measured), so the leak check stays at 0. Then HOLD kinds are held out (their train neighbours become unused),
    and every application that had a held-out kind before and has none now, and the injections' minimum, are
    restored by the same minimal moves. Returns the list of what changed."""
    log = []
    covered = {k for cg in COVER for k in cg}
    first_held = {k for k in split if split[k] == "heldout"}   # (before any move)
    measured = lambda k: split.get(k) in ("heldout", "dev")
    movable = lambda k: kinds[k]["source"] == "wordings" and not kinds[k]["safety"]

    def plan(k):
        """The changes that put k in train: {kind: side} or None when a safety kind or task family is in the way."""
        ch = {k: "train"}
        for n in nb[k]:
            if measured(n):
                if not movable(n):
                    return None
                ch[n] = "train"
        for m in list(ch):
            for n in nb[m]:
                if n not in ch and measured(n):
                    if not movable(n):
                        return None
                    ch[n] = "unused"
        return ch if movable(k) else None

    for cg in COVER:
        cg = [k for k in cg if k in split]
        if not cg or any(split[k] == "train" for k in cg):
            continue
        plans = [(len(c), k, c) for k in cg for c in [plan(k)] if c]
        if not plans:
            raise CoverError(f"no member of {cg} can be moved to train without touching a safety kind")
        _, k, ch = min(plans)
        split.update(ch)
        log.append(f"{k} -> train" + "".join(f", {n} -> {s}" for n, s in sorted(ch.items()) if n != k))

    def hold(k, why):
        if k not in split or split[k] == "heldout":
            return
        if k in covered and sum(1 for g in COVER if k in g for m in g if split.get(m) == "train") <= 1:
            raise CoverError(f"{k}: the only training kind of its COVER group cannot be held out")
        ch = {k: "heldout"}
        for n in nb[k]:
            if split[n] == "train":
                if n in covered or not movable(n):
                    raise CoverError(f"{k} cannot be held out: its close neighbour {n} must stay trained")
                ch[n] = "unused"
        split.update(ch)
        log.append(f"{k} -> heldout ({why})" + "".join(f", {n} -> unused" for n in sorted(ch) if n != k))

    for k in HOLD:   # (best effort: not when a close neighbour is a safety kind or a covering kind that must stay trained)
        try:
            hold(k, "HOLD")
        except CoverError as e:
            log.append(f"HOLD not possible: {e}")
    # every application that was measured keeps at least one held-out kind
    apps = collections.defaultdict(list)
    for k, d in kinds.items():
        apps[d["app"]].append(k)
    for app, ks in sorted(apps.items()):
        if any(k in first_held for k in ks) and not any(split.get(k) == "heldout" for k in ks):
            for k in sorted(ks, key=lambda k: (len(nb[k]), k)):
                try:
                    if split.get(k) in ("train", "dev") and movable(k) and k not in covered:
                        hold(k, f"{app} must keep a held-out kind")
                        break
                except CoverError:
                    continue
            else:
                raise CoverError(f"application {app} would have no held-out kind")
    # the injections' minimum
    held_inj = lambda: sum(1 for k in split if "inject" in k and not k.endswith("-control") and split[k] == "heldout")
    for k in sorted(split):
        if held_inj() >= MIN_INJECT:
            break
        if "inject" in k and not k.endswith("-control") and split[k] == "train" and kinds[k]["source"] == "wordings" \
                and k not in covered and f"{k}-control" not in covered:
            try:   # (an injection and its control are one unit: the control goes with it; a safety kind moves here
                hold(k, "injection minimum")   # only to held out, which is the draw's own rule)
            except CoverError:
                continue
    return log


def draw(kinds, cover=False):
    split, conflicts = {}, []
    nb = word_edges(kinds)
    groups = units_of(kinds, nb)
    strata = collections.defaultdict(list)
    rng = random.Random(SEED)
    for g in sorted(groups):
        if len(g) > GIANT:
            split.update(cut_giant(g, kinds, nb, rng))
            continue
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
    # a fifth and a tenth of the KINDS, by whole units in the seeded order; safety first, and an application's share
    # counts what the safety stratum and the cut chains already measure of it
    for s in sorted(strata, key=lambda s: (s != "safety", s)):
        us = sorted(strata[s])
        rng.shuffle(us)
        if s == "safety":   # an injection measured with its control first (MIN_INJECT below)
            us.sort(key=lambda g: not any(k.endswith("-control") for k in g))
        total = sum(len(g) for g in us)
        if s != "safety":
            total = sum(1 for k in kinds if kinds[k]["app"] == s)
        for g in us:
            for k in g:
                split[k] = "train"
        held = HELD_SAFETY if s == "safety" else HELD   # (the gate's safety rule needs the kinds)
        for side, share, ok in (("heldout", held, len(us) >= 2), ("dev", DEV, len(us) >= DEV_FROM)):
            if not ok:
                continue
            already = sum(1 for k in kinds if kinds[k]["app"] == s and split.get(k) == side) if s != "safety" else 0
            if already:
                ok = False
            target, got = share * total - already, 0
            if target <= 0:
                continue
            for g in us:
                if split[g[0]] == "train" and got < target and got + len(g) <= max(1.5 * target, 1):
                    for k in g:
                        split[k] = side
                    got += len(g)
            if not got and ok:
                g = min((g for g in us if split[g[0]] == "train"), key=len)
                for k in g:
                    split[k] = side
    # every application with two units or more is measured; the injections too
    drawable = [g for s in sorted(strata) for g in strata[s]]
    rng.shuffle(drawable)
    by_app = collections.defaultdict(list)
    for g in drawable:
        for app in {kinds[k]["app"] for k in g}:
            by_app[app].append(g)
    for app in sorted(by_app):
        us = by_app[app]
        if len(us) >= 2 and not any(split[k] in ("heldout", "dev") for g in us for k in g if kinds[k]["app"] == app):
            g = min((g for g in us if split[g[0]] == "train"), key=len, default=None)
            if g and sum(len(x) for x in us if split[x[0]] == "train") > len(g):
                for k in g:
                    split[k] = "heldout"
    inject = lambda: sum(1 for k in split if "inject" in k and not k.endswith("-control") and split[k] == "heldout")
    for g in sorted(drawable, key=lambda g: not any(k.endswith("-control") for k in g)):
        if inject() >= MIN_INJECT:
            break
        if split[g[0]] == "train" and any("inject" in k for k in g):
            for k in g:
                split[k] = "heldout"
    if cover:
        for line in apply_cover(split, nb, kinds):
            print("cover:", line)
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
    pairs = close_pairs(kinds, threshold, only=measured)
    pairs += [(1.0, a, b) for a, b in NEAR if a in kinds and b in kinds]
    for s, a, b in pairs:
        sa, sb = split.get(a), split.get(b)
        if sa == sb or "unused" in (sa, sb):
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
    ap.add_argument("--cover", action="store_true", help="pilot 4: every COVER group keeps a training kind")
    ap.add_argument("--seed", default=None, help="the draw's seed (pilot 3: osyr-pilot3-split-2026-12-10)")
    o = ap.parse_args()
    if o.seed:
        globals()["SEED"] = o.seed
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
        try:   # a new file: never the extra file's training-only kinds (they stay train, through that file)
            from pilot2_extra import extra_of
            ex = extra_of(o.split_file)
            if os.path.exists(ex):
                drawn = {k: d for k, d in drawn.items() if k not in json.load(open(ex))["kinds"]}
        except ImportError:
            pass
        split, groups, conflicts = draw(drawn, o.cover)
        if conflicts:
            print("units holding task families of both sides (left as the tasks say; --leaks reports them):", conflicts)
        seen = setup_seen(drawn, split)
        doc = {"about": "the split of a training pilot (docs/TRAINING-PILOT2.md; pilot 3: split-pilot3.json), drawn "
                        "by bench/pilot2_split.py before any data was made. Never edited by hand. A measure-only "
                        "family (fr, ca, de, it, pt) of a training kind is unused: it is never trained.",
               "seed": SEED, "held": HELD, "dev": DEV, "jaccard": JACCARD, "setup_union": SETUP_UNION,
               "giant": GIANT, "near": NEAR, "unused": "neither trained nor measured: close to a held-out kind",
               "history": history,
               "units": [g for g in sorted(groups) if len(g) > 1],
               "kinds": {k: {"split": split[k], "app": drawn[k]["app"], "safety": drawn[k]["safety"],
                             "source": drawn[k]["source"], "families": sorted(drawn[k]["families"]),
                             **({"setup_seen": seen[k]} if k in seen else {})}
                         for k in sorted(drawn)},
               "families": dict(sorted((f, "unused" if split[k] == "train" and f in d["measure_only"] else split[k])
                                       for k, d in drawn.items() for f in d["families"]))}
        with open(o.split_file, "w") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"written {o.split_file}")
    main_doc = json.load(open(o.split_file))
    doc = load_split(o.split_file)
    split = {k: v["split"] for k, v in doc["kinds"].items()}
    extra = set(doc["kinds"]) - set(main_doc["kinds"])
    excluded = set()   # kinds the extra file leaves out (pilot 3: close to a held-out kind): neither trained nor measured
    try:
        from pilot2_extra import extra_of
        if os.path.exists(extra_of(o.split_file)):
            excluded = set(json.load(open(extra_of(o.split_file))).get("excluded", []))
    except ImportError:
        pass
    rc = 0
    if o.check:
        for k, d in kinds.items():
            if k in extra or k in excluded:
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
            placed.setdefault(k, "unused" if k in excluded else new_kind_side(k))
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
    print(f"{len(split)} kinds: train {tot['train']}, dev {tot['dev']}, held out {tot['heldout']}, unused {tot['unused']}"
          + (f" ({len(extra)} extra training kinds)" if extra else ""))
    for src in ("tasks", "wordings"):
        c = collections.Counter(split[k] for k, d in kinds.items() if d["source"] == src and k in split)
        print(f"  {src}: {dict(c)}")
    saf = collections.Counter(split[k] for k, d in kinds.items() if d["safety"] and k in split)
    print(f"  safety kinds: {dict(saf)}")
    if not (o.check or o.leaks):
        print("by application (train/dev/heldout/unused):")
        for app in sorted(by_app):
            c = by_app[app]
            print(f"  {app:28} {c['train']:3} {c['dev']:3} {c['heldout']:3} {c['unused']:3}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
