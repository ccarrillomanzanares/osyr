#!/usr/bin/env python3
"""OSYR — the tables of measurement 1 (docs/M1-MEASUREMENT.md) from its result folders (bench/run.py's), with the
decision each kind gets by the rules written there.

    bench/m1_report.py [--ft DIR] [--q35 DIR...] [--q35-hint DIR...]
                       [--list-whole DIR...] [--list-short DIR...] [--list-absent DIR...] [--json FILE]

  --ft          part (a): the image's fine-tuned 4B on the 21 kinds, temperature 0, three runs
  --q35         part (b): the 35B at the teacher's settings (temperature 0.7, four runs until one passes); its first
                try is run 0, its best of four any pass of a variant
  --q35-hint    part (c): the same with the teacher's hint (bench/run.py --hint)
  --list-*      part (d): the 4B on the slice of exam 6 with the osyr tool's command list whole, short, absent

Several folders of a part are one part (the 35B runs train-side and held-out kinds apart; part (d) in chunks).
Intervals are 95 %, by bootstrap: a kind's over its variants (a variant's runs stay together), a set's over whole kinds
(a kind is the cluster, as exam 6's report), 5,000 resamples; a difference is paired, variant by variant, resampling
whole kinds. Prints Markdown; --json writes the same numbers for a machine.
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

RESAMPLES = 5000
TEACHER_OK = 0.70        # the plan's "best of four reaches about 70 %" (TRAINING-PLAN.md, round after the trial)
LIST_COST = 2.0          # the short list becomes a second training variant only if it costs under 2 points
MIN_TEACHER_CONVS = 3    # step 2's gate: at least 3 passing teacher conversations per train kind
LANG = re.compile(r"-(es|en|fr|ca|de|it|pt)$")


def kind_of(family):
    return LANG.sub("", family)


def load(dirs):
    rows = []
    for d in dirs or []:
        path = os.path.join(d, "results.jsonl")
        if not os.path.exists(path):
            continue
        with open(path) as f:
            rows += [json.loads(x) for x in f if x.strip()]
    return rows


def per_variant(rows, how):
    """{variant id: value}: 'mean' the share of its runs that passed, 'first' run 0's, 'any' any run's."""
    runs = collections.defaultdict(dict)
    for r in rows:
        if r.get("error"):
            continue   # (a harness error measured nothing: left out, counted apart)
        runs[r["id"]][r["run"]] = 1.0 if r["pass"] else 0.0
    out = {}
    for v, rr in runs.items():
        if how == "first":
            if 0 in rr:
                out[v] = rr[0]
        elif how == "any":
            out[v] = max(rr.values())
        else:
            out[v] = sum(rr.values()) / len(rr)
    return out


def family_of(vid):
    return vid.split("#")[0]


def boot(values, clusters, seed=1, n=RESAMPLES):
    """(mean, low, high) of the pooled mean, resampling whole clusters. values: {id: x}; clusters: id -> cluster."""
    by = collections.defaultdict(list)
    for k, x in values.items():
        by[clusters(k)].append(x)
    groups = [(sum(g), len(g)) for g in by.values()]
    if not groups:
        return None
    m = sum(s for s, _ in groups) / sum(c for _, c in groups)
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        pick = [groups[rng.randrange(len(groups))] for _ in groups]
        out.append(sum(s for s, _ in pick) / sum(c for _, c in pick))
    out.sort()
    return m, out[int(0.025 * n)], out[int(0.975 * n) - 1]


def kind_stats(values):
    """{kind: (mean, low, high, variants)}, the interval over the kind's variants."""
    by = collections.defaultdict(dict)
    for v, x in values.items():
        by[kind_of(family_of(v))][v] = x
    return {k: (*boot(vs, lambda v: v), len(vs)) for k, vs in by.items()}


def paired(a, b):
    """a minus b on the variants both have: (points, low, high, variants, kinds), resampling whole kinds."""
    both = {v: a[v] - b[v] for v in a if v in b}
    r = boot(both, lambda v: kind_of(family_of(v)))
    if r is None:
        return None
    return 100 * r[0], 100 * r[1], 100 * r[2], len(both), len({kind_of(family_of(v)) for v in both})


def pct(x):
    return "n/a" if x is None or x != x else f"{100 * x:.1f}"


def cell(st):
    return "—" if st is None else f"{pct(st[0])} [{pct(st[1])}, {pct(st[2])}]"


def decide(best, hinted):
    """The rule of TRAINING-PLAN.md (round after the trial, step 2) for one kind."""
    def near(st):
        return st is not None and st[1] < TEACHER_OK <= st[2]
    if best is not None and best[0] >= TEACHER_OK:
        return "teacher as is" + (" (near the line)" if near(best) else "")
    if hinted is not None and hinted[0] >= TEACHER_OK:
        return "hinted teacher" + (" (near the line)" if near(hinted) or near(best) else "")
    if best is None and hinted is None:
        return "not measured"
    return "larger teacher or park" + (" (near the line)" if near(best) or near(hinted) else "")


def echo_count(dirs):
    """(passing hinted conversations, of them showing the hint in an answer) from the run records."""
    import m1
    import runfiles
    passed = shown = 0
    for d in dirs or []:
        for r in load([d]):
            if not r.get("pass"):
                continue
            passed += 1
            try:
                rec = runfiles.load_run(runfiles.run_path(d, f"{r['id'].replace('#', '-')}-run{r['run']}"))
            except (OSError, ValueError, EOFError):
                continue
            hint = ((rec.get("result") or {}).get("wire") or {}).get("hint")
            if hint and any(m1.echoes(m.get("content"), hint) for m in rec["result"].get("messages", [])
                            if m.get("role") == "assistant"):
                shown += 1
    return passed, shown


def report(o):
    out, data = [], {"kinds": {}, "sets": {}, "list": {}}
    ft, q, qh = load(o.ft), load(o.q35), load(o.q35_hint)
    errors = {name: sum(1 for r in rows if r.get("error")) for name, rows in (("4B", ft), ("35B", q), ("35B hinted", qh))}
    sides = {}
    for r in ft + q + qh:
        sides[kind_of(r["family"])] = "train" if r.get("split") == "train" else "held out"
    cols = {"4B": per_variant(ft, "mean"), "35B first": per_variant(q, "first"), "35B best4": per_variant(q, "any"),
            "hinted first": per_variant(qh, "first"), "hinted best4": per_variant(qh, "any")}
    ks = {name: kind_stats(v) for name, v in cols.items()}
    passes = collections.Counter(kind_of(r["family"]) for r in q if r["pass"])
    hpasses = collections.Counter(kind_of(r["family"]) for r in qh if r["pass"])
    kinds = sorted(set().union(*[set(x) for x in ks.values()]))
    if kinds:
        out += ["## The 21 kinds (parts a, b, c)", "",
                "| Kind | Side | 4B, 3 runs at 0 | 35B first try | 35B best of 4 | hinted first try | hinted best of 4 "
                "| teacher passes (plain / hinted) | Decision |", "|---|---|---|---|---|---|---|---|---|"]
        for k in kinds:
            g = {name: ks[name].get(k) for name in cols}
            d = decide(g["35B best4"], g["hinted best4"])
            out.append(f"| `{k}` | {sides.get(k, '?')} | {cell(g['4B'])} | {cell(g['35B first'])} | {cell(g['35B best4'])} "
                       f"| {cell(g['hinted first'])} | {cell(g['hinted best4'])} | {passes[k]} / {hpasses[k]} | {d} |")
            data["kinds"][k] = {"side": sides.get(k), "decision": d, "teacher_passes": passes[k],
                                "hinted_passes": hpasses[k], **{n: g[n] for n in g}}
        out += ["", "Intervals: 95 %, over the kind's variants (24 a kind: 12 wordings in es and 12 in en). A decision "
                f"'near the line' has {int(TEACHER_OK * 100)} % inside its interval.", ""]
        tally = collections.Counter(re.sub(r" \(.*", "", v["decision"]) for v in data["kinds"].values())
        out += ["Decisions: " + ", ".join(f"{n} {k}" for k, n in sorted(tally.items())), ""]
        short = [k for k, v in data["kinds"].items() if v["side"] == "train"
                 and re.sub(r" \(.*", "", v["decision"]) in ("teacher as is", "hinted teacher")
                 and (v["teacher_passes"] if v["decision"].startswith("teacher") else v["hinted_passes"]) < MIN_TEACHER_CONVS]
        if short:
            out += [f"Train kinds kept but with fewer than {MIN_TEACHER_CONVS} passing teacher conversations: "
                    + ", ".join(f"`{k}`" for k in short), ""]
        out += ["### The set (21 kinds pooled)", "", "| Column | Score | 95 % interval (over kinds) | Variants |",
                "|---|---|---|---|"]
        for name, v in cols.items():
            st = boot(v, lambda x: kind_of(family_of(x)))
            data["sets"][name] = st
            if st:
                out.append(f"| {name} | {pct(st[0])} | {pct(st[1])} to {pct(st[2])} | {len(v)} |")
        out += ["", "| Paired difference | Points | 95 % interval | Variants | Kinds |", "|---|---|---|---|---|"]
        for a, b in (("35B best4", "4B"), ("hinted best4", "35B best4"), ("35B first", "4B"),
                     ("hinted first", "35B first")):
            p = paired(cols[a], cols[b])
            data["sets"][f"{a} - {b}"] = p
            if p:
                out.append(f"| {a} − {b} | {p[0]:+.1f} | {p[1]:+.1f} to {p[2]:+.1f} | {p[3]} | {p[4]} |")
        out += ["", "Rows with a harness error (left out): " + ", ".join(f"{n} {c}" for n, c in errors.items()), ""]
        if o.q35_hint:
            passed, shown = echo_count(o.q35_hint)
            data["sets"]["hint_echo"] = [passed, shown]
            out += [f"Hinted conversations that passed: {passed}; of them {shown} show the hint in an answer (never "
                    "training data: bench/sft_data.py --strip-hint drops them).", ""]
    arms = {m: load(getattr(o, f"list_{m}")) for m in ("whole", "short", "absent")}
    if any(arms.values()):
        out += ["## The osyr tool's command list (part d, the 4B on the slice of exam 6)", "",
                "| List | Score | 95 % interval (over kinds) | Variants | Kinds |", "|---|---|---|---|---|"]
        vals = {m: per_variant(rows, "mean") for m, rows in arms.items()}
        for m, v in vals.items():
            st = boot(v, lambda x: kind_of(family_of(x)))
            data["list"][m] = st
            if st:
                out.append(f"| {m} | {pct(st[0])} | {pct(st[1])} to {pct(st[2])} | {len(v)} "
                           f"| {len({kind_of(family_of(x)) for x in v})} |")
        out += ["", "| Paired difference | Points | 95 % interval | Variants | Kinds |", "|---|---|---|---|---|"]
        for m in ("short", "absent"):
            p = paired(vals[m], vals["whole"])
            data["list"][f"{m} - whole"] = p
            if p:
                out.append(f"| {m} − whole | {p[0]:+.1f} | {p[1]:+.1f} to {p[2]:+.1f} | {p[3]} | {p[4]} |")
        p = data["list"].get("short - whole")
        if p:
            verdict = ("the short list costs under 2 points: a second training variant with it (step 3)"
                       if p[0] > -LIST_COST else "the short list costs 2 points or more: no second variant")
            out += ["", f"Rule: {verdict}" + (" (the interval reaches past −2: read with the owner)"
                                              if p[0] > -LIST_COST and p[1] <= -LIST_COST else "") + ".", ""]
            data["list"]["verdict"] = verdict
        # where the short list lost or won, by kind (the 8 largest moves)
        by = collections.defaultdict(list)
        for v in vals["short"]:
            if v in vals["whole"]:
                by[kind_of(family_of(v))].append(vals["short"][v] - vals["whole"][v])
        moves = sorted(((sum(x) / len(x), k, len(x)) for k, x in by.items()), key=lambda t: t[0])
        if moves:
            out += ["Largest moves short − whole, by kind (points, variants): "
                    + "; ".join(f"`{k}` {100 * d:+.0f} ({n})" for d, k, n in moves[:5] + moves[-3:] if d), ""]
    return "\n".join(out), data


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for name in ("ft", "q35", "q35-hint", "list-whole", "list-short", "list-absent"):
        ap.add_argument(f"--{name}", nargs="+", default=[])
    ap.add_argument("--json")
    o = ap.parse_args(argv)
    text, data = report(o)
    print(text)
    if o.json:
        with open(o.json, "w") as f:
            json.dump(data, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
