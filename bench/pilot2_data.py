#!/usr/bin/env python3
"""OSYR — the training mixture of the second pilot (docs/TRAINING-PILOT2.md, section 5) from bench/sft_data.py's files.

    bench/pilot2_data.py OUT.jsonl teacher=FILE.jsonl [...] replay=FILE.jsonl [...]
                         [--teacher-runs DIR ...] [--base-runs DIR ...] [--min-kinds 80] [--min-gain 600]

"teacher" files hold the 35B's passing conversations, "replay" files the base 4B's own (kept so that what it already
does well is not forgotten). Both were sampled best-of-k (bench/run.py --temperature 0.7 --runs 4 --until-pass).
Every conversation is checked again against the split (bench/split-pilot2.json and its extra file): one from a family
that is not a training family stops everything. Then:

- with --pilot5 (and everything of --pilot4): every turn trained with its own request's tools and system text
  (bench/pilot5_turns.py): a conversation with a turn whose request is not known is dropped, a turn that calls a tool
  its request did not list is masked, each conversation is written as one record per run of turns under the same
  list, and the build stops (exit 4, nothing written) if a turn in the loss calls a tool its record does not list;
- dropped: with --pilot4, a service started and never checked, and "mask_turns" written (bench/pilot4_filter.py);
  with --no-interactive (pilot 3), a program that waits for a keyboard (bench/pilot3_filter.py); the
  same call (name and arguments) twice in a row, more than --max-calls calls, or an empty final answer
  (the first pilot's student copied the teacher's looking around without knowing when it was enough);
- one conversation per variant and source (the one with the fewest calls), the same conversation only once;
- at most --cap-task conversations per bench/tasks family and --cap-wording per wordings family, per source;
- replay is at most --replay-share of the whole mixture: first where the teacher gave fewer than --fill conversations
  for a family, then sampled.

Two stop rules, both on the data (exit 3):
- the owner's condition: at least --min-kinds kinds of task with --fill or more TEACHER conversations (replay does not
  count: it teaches nothing the 4B does not already do);
- what the student can learn: with --teacher-runs and --base-runs (the bench/run.py folders of P1), the conversations
  of the mixture whose variant the 4B failed in every sample are counted where both ran, and estimated per kind for
  the rest; under --min-gain such conversations, or fewer than --min-gain-kinds kinds with at least one MEASURED
  teacher-pass, 4B-fail variant, there is too little
  the 4B cannot already do (the first pilot had about 320, in 42 kinds: section 2 of the plan).

Writes OUT.manifest.json always, and OUT (one conversation a line, with "source", "kind", "app" and "lang" added) only
when neither rule stops: a stopped run leaves no training file behind (an older OUT is removed).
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

try:
    from pilot2_extra import load_split
except ImportError:
    def load_split(path):
        with open(path) as f:
            return json.load(f)

SPLIT_FILE = os.path.join(HERE, "split-pilot2.json")


def calls(conv):
    return [(c["function"]["name"], c["function"].get("arguments") or "{}")
            for m in conv["messages"] if m.get("role") == "assistant" for c in m.get("tool_calls") or []]


def why_dropped(conv, max_calls, no_interactive=False, pilot4=False):
    if no_interactive:   # (pilot 3: bench/pilot3_filter.py)
        from pilot3_filter import interactive
        r = interactive(conv)
        if r:
            return "interactive"
    if pilot4:   # (bench/pilot4_filter.py)
        from pilot4_filter import unchecked_start
        if unchecked_start(conv):
            return "service started, never checked"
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


def passes(dirs):
    """variant id -> passed in any run, from bench/run.py result folders."""
    out = {}
    for d in dirs or []:
        for line in open(os.path.join(d, "results.jsonl")):
            if line.strip():
                r = json.loads(line)
                out[r["id"]] = out.get(r["id"], False) or bool(r["pass"])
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
    ap.add_argument("--teacher-runs", nargs="*")
    ap.add_argument("--base-runs", nargs="*")
    ap.add_argument("--min-gain", type=int, default=600)
    ap.add_argument("--min-gain-kinds", type=int, default=40)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--no-interactive", action="store_true",
                    help="drop conversations with a keyboard-bound command or result (bench/pilot3_filter.py)")
    ap.add_argument("--pilot4", action="store_true",
                    help="pilot 4 (bench/pilot4_filter.py): drop a service start nobody checked, and write \"mask_turns\" "
                         "(assistant turns whose call got a self-caused error) into each conversation for the trainer")
    ap.add_argument("--max-unknown", type=float, default=0.05,
                    help="--pilot5: the build stops when a source loses more than this share of its conversations to "
                         "a turn whose request is not known (a missing or wrong request log)")
    ap.add_argument("--pilot5", action="store_true",
                    help="pilot 5 (bench/pilot5_turns.py, implies --pilot4): each turn with its own request's tools and "
                         "system text, one record per run of turns under one list, and the hard check of the calls")
    o = ap.parse_args()
    if o.pilot5:
        o.pilot4 = True
    split = load_split(o.split_file)
    fam_split, kinds = split["families"], split["kinds"]
    kind_of = {f: k for k, d in kinds.items() for f in d["families"]}
    fam_info = langs_of_families()
    rng = random.Random(o.seed)

    by_source = collections.defaultdict(list)
    dropped = collections.Counter()
    read = collections.Counter()   # conversations read, per source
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
            read[source] += 1
            why = why_dropped(c, o.max_calls, o.no_interactive, o.pilot4)
            if why:
                dropped[(source, why)] += 1
                continue
            if o.pilot5:
                from pilot5_turns import chat_turns, complete, unlisted
                if not complete(c):
                    dropped[(source, "a turn's request not known")] += 1
                    continue
            if o.pilot4:
                from pilot4_filter import mask_turns
                mt = mask_turns(c)
                if o.pilot5:
                    ul = unlisted(c)
                    if ul:
                        c["unlisted_turns"] = ul
                    mt = sorted(set(mt) | set(ul) | set(chat_turns(c)))   # (fixed: the chat's own use_ calls)
                if mt:
                    c["mask_turns"] = mt
            src, langs = fam_info[c["family"]]
            n = int(c["id"].split("#")[1])
            k = kind_of[c["family"]]
            c.update(source=source, kind=k, app=kinds[k]["app"], lang=langs[n % len(langs)])
            by_source[source].append(c)

    def pick(convs):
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
            cap = o.cap_task if fam_info[fam][0] == "tasks" else o.cap_wording
            dropped[(cs[0]["source"], "over the cap")] += max(0, len(cs) - cap)
            out += cs[:cap]
        return out

    teacher = pick(by_source["teacher"])
    replay = pick(by_source["replay"])
    t_fam = collections.Counter(c["family"] for c in teacher)
    room = int(o.replay_share / (1 - o.replay_share) * len(teacher))   # replay / (teacher + replay) <= share
    fill = [c for c in replay if t_fam[c["family"]] < o.fill]
    rest = [c for c in replay if t_fam[c["family"]] >= o.fill]
    rng.shuffle(fill)
    rng.shuffle(rest)
    chosen = (fill + rest)[:room]
    dropped[("replay", "over the share")] += len(replay) - len(chosen)
    mix = teacher + chosen
    rng.shuffle(mix)

    t_kind = collections.Counter(c["kind"] for c in teacher)
    with_data = sorted(k for k, n in t_kind.items() if n >= o.fill)
    train_kinds = sorted(k for k, d in kinds.items() if d["split"] == "train")
    gain, seen_k = None, None
    if o.teacher_runs is not None and o.base_runs is not None:
        tp, bp = passes(o.teacher_runs), passes(o.base_runs)
        seen_k, gain_k = collections.Counter(), collections.Counter()
        for v, ok in tp.items():
            if ok and v in bp:
                k = kind_of.get(v.split("#")[0])
                seen_k[k] += 1
                gain_k[k] += not bp[v]
        if not seen_k:   # no variant run by both (no replay run): it cannot be measured, so it stops
            gain = {"conversations": 0, "kinds": 0, "unmeasured": "no variant was run by both the teacher and the 4B"}
    if seen_k:
        overall = sum(gain_k.values()) / max(1, sum(seen_k.values()))
        est, kinds_gain = 0.0, set()
        for c in teacher:
            if c["id"] in bp:
                g = not bp[c["id"]]
            else:
                g = gain_k[c["kind"]] / seen_k[c["kind"]] if seen_k[c["kind"]] else overall
            est += g
            if gain_k[c["kind"]]:   # a kind counts only with a measured teacher-pass, 4B-fail variant
                kinds_gain.add(c["kind"])
        gain = {"conversations": round(est), "kinds": len(kinds_gain), "variants_both_ran": sum(seen_k.values()),
                "teacher_pass_base_fail_where_both_ran": sum(gain_k.values()), "overall_rate": round(overall, 3)}
    records, seg = mix, None
    if o.pilot5:
        from pilot5_turns import check, segments
        records = [r for c in mix for r in segments(c)]
        bad = check(records)
        seg = {"records": len(records),
               "conversations_with_more_than_one_list": sum(1 for c in mix if len({t["tools"] for t in c["turns"]}) > 1),
               "unlisted_turns_masked": sum(len(c.get("unlisted_turns", [])) for c in mix),
               "conversations_with_unlisted_turns": sum(1 for c in mix if c.get("unlisted_turns")),
               "trained_turns": sum(1 for r in records for i, m in enumerate(r["messages"])
                                    if m.get("role") == "assistant" and i not in set(r["mask_turns"])),
               "check_failures": len(bad)}
    manifest = {
        "conversations": len(mix),
        "pilot5": seg,
        "by_source": dict(collections.Counter(c["source"] for c in mix)),
        "replay_share": round(len(chosen) / max(1, len(mix)), 3),
        "by_lang": dict(collections.Counter(c["lang"] for c in mix)),
        "by_app": dict(sorted(collections.Counter(c["app"] for c in mix).items())),
        "masked": {"conversations": sum(1 for c in mix if c.get("mask_turns")),
                   "turns": sum(len(c.get("mask_turns", [])) for c in mix)},
        "tool_calls": dict(collections.Counter(n for c in mix for n, _ in calls(c)).most_common()),
        "kinds_with_teacher_data": len(with_data), "training_kinds": len(train_kinds),
        "kinds_without_enough_teacher_data": [k for k in train_kinds if t_kind[k] < o.fill],
        "teacher_per_kind": dict(sorted(t_kind.items())),
        "gain": gain,
        "dropped": {f"{s}: {w}": n for (s, w), n in sorted(dropped.items())},
        "settings": vars(o),
    }
    with open(o.out + ".manifest.json", "w") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(f"{len(mix)} conversations ({manifest['by_source']}, replay {manifest['replay_share']:.0%}); "
          f"{len(with_data)} kinds with at least {o.fill} teacher conversations of {len(train_kinds)} training kinds; "
          f"gain {gain}; languages {manifest['by_lang']}; dropped {manifest['dropped']}")
    stop = []
    for src in sorted(read):   # (a source whose request logs are missing would leave a mixture of the other alone)
        lost = dropped[(src, "a turn's request not known")]
        if o.pilot5 and lost > o.max_unknown * read[src]:
            stop.append(f"{src}: {lost} of {read[src]} conversations have a turn whose request is not known "
                        f"(over {o.max_unknown:.0%}: are its request logs all there?)")
    if len(with_data) < o.min_kinds:
        stop.append(f"{len(with_data)} kinds with teacher data, under the {o.min_kinds} the owner asked for")
    if gain is not None and (gain["conversations"] < o.min_gain or gain["kinds"] < o.min_gain_kinds):
        stop.append(gain.get("unmeasured") or f"about {gain['conversations']} conversations the 4B fails, in "
                    f"{gain['kinds']} kinds (needed {o.min_gain} in {o.min_gain_kinds})")
    if o.pilot5 and bad:
        for b in bad[:20]:
            print(f"CHECK: {b[0]} turn {b[1]} calls {b[2]}, which its request did not list")
        stop.append(f"{len(bad)} calls in the loss name a tool their turn's list does not have")
    if os.path.exists(o.out):
        os.remove(o.out)
    if o.pilot5 and bad:
        print("STOP: " + "; ".join(stop))
        return 4
    if stop:   # the manifest says why; no training file is written
        print("STOP: " + "; ".join(stop))
        return 3
    with open(o.out + ".part", "w") as f:
        for c in records:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    os.replace(o.out + ".part", o.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
