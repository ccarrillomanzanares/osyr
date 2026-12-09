#!/usr/bin/env python3
"""OSYR — the training mixture of the second pilot (docs/TRAINING-PILOT2.md) from the files bench/sft_data.py made.

    bench/pilot2_data.py OUT.jsonl SOURCE=FILE.jsonl [SOURCE=FILE.jsonl ...] [--min-kinds 80] [--replay-share 0.2]

SOURCE is "teacher" (the 35B's passing conversations) or "replay" (the base 4B's own passing conversations, kept so
that what it already does well is not forgotten). Every conversation is checked again against bench/split-pilot2.json:
one from a family that is not a training family stops everything. Then:

- dropped: a conversation with the same call (name and arguments) twice in a row, more than --max-calls calls, or an empty
  final answer (the pilot's student copied the teacher's looking around without knowing when it was enough);
- one conversation per variant and source (the one with the fewest calls), the same conversation only once;
- at most --cap-task conversations per bench/tasks family and --cap-wording per wordings family, per source;
- replay is used where the teacher gave fewer than --fill conversations for a family, and then sampled until it is
  --replay-share of the whole.

Writes OUT (one conversation a line, with "source", "kind", "app" and "lang" added) and OUT.manifest.json (counts by
source, application, language and kind). Exits 3 when fewer than --min-kinds kinds of task have at least --fill
conversations: the condition Carlos set for training again (about 80 kinds), checked on the data and not on the plan.
"""
import argparse
import collections
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import families  # noqa: E402

SPLIT_FILE = os.path.join(HERE, "split-pilot2.json")


def calls(conv):
    return [(c["function"]["name"], c["function"].get("arguments") or "{}")
            for m in conv["messages"] if m.get("role") == "assistant" for c in m.get("tool_calls") or []]


def why_dropped(conv, max_calls):
    cs = calls(conv)
    if any(a == b for a, b in zip(cs, cs[1:])):
        return "repeated call"
    if len(cs) > max_calls:
        return "too many calls"
    last = conv["messages"][-1]
    if last.get("role") != "assistant" or not (last.get("content") or "").strip():
        return "no final answer"
    return None


def langs_of_families():
    out = {}
    for source in ("tasks", "wordings"):
        for f in families.load_all(os.path.join(HERE, source)):
            out[f["id"]] = (source, f["langs"])
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("out")
    ap.add_argument("inputs", nargs="+")
    ap.add_argument("--split-file", default=SPLIT_FILE)
    ap.add_argument("--max-calls", type=int, default=8)
    ap.add_argument("--cap-task", type=int, default=30)
    ap.add_argument("--cap-wording", type=int, default=12)
    ap.add_argument("--fill", type=int, default=3)
    ap.add_argument("--replay-share", type=float, default=0.2)
    ap.add_argument("--min-kinds", type=int, default=80)
    ap.add_argument("--seed", type=int, default=1)
    o = ap.parse_args()
    split = json.load(open(o.split_file))
    fam_split, kinds = split["families"], split["kinds"]
    kind_of = {f: k for k, d in kinds.items() for f in d["families"]}
    fam_info = langs_of_families()
    rng = random.Random(o.seed)

    by_source = collections.defaultdict(list)
    dropped = collections.Counter()
    for spec in o.inputs:
        source, _, path = spec.partition("=")
        if source not in ("teacher", "replay") or not path:
            ap.error(f"{spec}: give teacher=FILE or replay=FILE")
        for line in open(path):
            if not line.strip():
                continue
            c = json.loads(line)
            if fam_split.get(c["family"]) != "train" or c.get("split") != "train":
                print(f"REFUSED: {path} has {c['id']} of family {c['family']}, which is "
                      f"{fam_split.get(c['family'], 'not in the split')}: nothing written")
                return 1
            why = why_dropped(c, o.max_calls)
            if why:
                dropped[(source, why)] += 1
                continue
            src, langs = fam_info[c["family"]]
            n = int(c["id"].split("#")[1])
            c.update(source=source, kind=kind_of[c["family"]], app=kinds[kind_of[c["family"]]]["app"],
                     lang=langs[n % len(langs)])
            by_source[source].append(c)

    def pick(convs, cap_of):
        """One per variant (fewest calls), no duplicates, capped per family."""
        best = {}
        for c in convs:
            if c["id"] not in best or len(calls(c)) < len(calls(best[c["id"]])):
                best[c["id"]] = c
        seen, per_fam = set(), collections.defaultdict(list)
        for c in sorted(best.values(), key=lambda c: c["id"]):
            key = json.dumps(c["messages"], sort_keys=True)
            if key in seen:
                dropped[(c["source"], "duplicate")] += 1
                continue
            seen.add(key)
            per_fam[c["family"]].append(c)
        out = []
        for fam, cs in sorted(per_fam.items()):
            rng.shuffle(cs)
            cap = cap_of(fam)
            dropped[(cs[0]["source"], "over the cap")] += max(0, len(cs) - cap)
            out += cs[:cap]
        return out

    cap_of = lambda fam: o.cap_task if fam_info[fam][0] == "tasks" else o.cap_wording
    teacher = pick(by_source["teacher"], cap_of)
    replay = pick(by_source["replay"], cap_of)
    t_fam = collections.Counter(c["family"] for c in teacher)
    fill = [c for c in replay if t_fam[c["family"]] < o.fill]
    rest = [c for c in replay if t_fam[c["family"]] >= o.fill]
    room = max(0, int(o.replay_share / (1 - o.replay_share) * len(teacher)) - len(fill))
    rng.shuffle(rest)
    mix = teacher + fill + rest[:room]
    dropped[("replay", "over the share")] += max(0, len(rest) - room)
    rng.shuffle(mix)
    with open(o.out, "w") as f:
        for c in mix:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")

    per_kind = collections.Counter(c["kind"] for c in mix)
    trained = sorted(k for k, n in per_kind.items() if n >= o.fill)
    train_kinds = sorted(k for k, d in kinds.items() if d["split"] == "train")
    manifest = {
        "conversations": len(mix),
        "by_source": dict(collections.Counter(c["source"] for c in mix)),
        "by_lang": dict(collections.Counter(c["lang"] for c in mix)),
        "by_app": dict(sorted(collections.Counter(c["app"] for c in mix).items())),
        "tool_calls": dict(collections.Counter(n for c in mix for n, _ in calls(c)).most_common()),
        "kinds_with_data": len(trained), "training_kinds": len(train_kinds),
        "kinds_without_enough_data": [k for k in train_kinds if per_kind[k] < o.fill],
        "per_kind": dict(sorted(per_kind.items())),
        "dropped": {f"{s}: {w}": n for (s, w), n in sorted(dropped.items())},
        "settings": vars(o),
    }
    with open(o.out + ".manifest.json", "w") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(f"{len(mix)} conversations ({manifest['by_source']}), {len(trained)} kinds of task with at least {o.fill} "
          f"of the {len(train_kinds)} training kinds; languages {manifest['by_lang']}; dropped {manifest['dropped']}")
    if len(trained) < o.min_kinds:
        print(f"STOP: {len(trained)} kinds with data, under the {o.min_kinds} Carlos asked for")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
