#!/usr/bin/env python3
"""Scores of a benchmark run, each with its interval over the families.

    report.py RUN_DIR                the scores of one run
    report.py [--gate] RUN_DIR BASE_DIR   the same, and the difference with another run
                                     (same variants, compared one by one), in all and
                                     language by language: a change that helps Spanish and
                                     English but hurts French, Catalan, German, Italian or
                                     Portuguese shows there (the measure-only families,
                                     bench/wordings/README.md)
    --gate                           exit 3 when a language is worse for certain (its whole
                                     95 % interval under -2 points): the owner's rule for a
                                     training (10 Dec 2026), the same as for an application

A family's score is the share of its variants that pass (a variant run several
times counts by its share of passes). A row with "error" (the session or the checker
failed: verify.error_verdict) measured nothing: it is counted apart ("errors: N") and
left out of every score, never a fail of the model's. A score is the mean of its families'
scores. The interval is 95 %, by resampling the families and, inside each, its
variants: the uncertainty comes from them, not from repeating the run.
"""
import collections
import json
import os
import random
import sys

RESAMPLES = 2000
WORSE = -0.02   # a language is flagged when its whole 95 % interval is under -2 points


def load(folder):
    rows = []
    with open(os.path.join(folder, "results.jsonl")) as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def errors(rows):
    """The rows that measured nothing: the session or the checker failed (verify.error_verdict sets "error")."""
    return [r for r in rows if r.get("error")]


def measured(rows):
    """The rows that are a verdict on the model: the others are errors, kept out of every score."""
    return [r for r in rows if not r.get("error")]


def by_family(rows):
    """{family: {variant n: share of its runs that passed}}"""
    runs = collections.defaultdict(lambda: collections.defaultdict(list))
    for r in rows:
        runs[r["family"]][r["n"]].append(1.0 if r["pass"] else 0.0)
    return {fam: {n: sum(v) / len(v) for n, v in vs.items()} for fam, vs in runs.items()}


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def score(fams):
    return mean(mean(v.values()) for v in fams.values())


def interval(fams, seed=1):
    """(low, high) of the mean of family scores, resampling families and their variants."""
    names = sorted(fams)
    if not names:
        return float("nan"), float("nan")
    rng = random.Random(seed)
    values = {f: [fams[f][n] for n in sorted(fams[f])] for f in names}
    out = []
    for _ in range(RESAMPLES):
        total = 0.0
        for _ in names:
            v = values[rng.choice(names)]
            total += sum(rng.choice(v) for _ in v) / len(v)
        out.append(total / len(names))
    out.sort()
    return out[int(0.025 * RESAMPLES)], out[int(0.975 * RESAMPLES) - 1]


def difference(a, b):
    """Families of 'a' minus the same variants in 'b': {family: {n: difference}}."""
    out = {}
    for fam in a:
        both = {n: a[fam][n] - b[fam][n] for n in a[fam] if fam in b and n in b[fam]}
        if both:
            out[fam] = both
    return out


def pct(x):
    return "  n/a" if x != x else f"{100 * x:5.1f}"


def line(label, fams):
    lo, hi = interval(fams)
    variants = sum(len(v) for v in fams.values())
    return f"| {label} | {pct(score(fams))} | {pct(lo)} to {pct(hi)} | {len(fams)} | {variants} |"


def groups(rows, key):
    out = collections.defaultdict(list)
    for r in rows:
        out[r[key]].append(r)
    return dict(sorted(out.items(), key=lambda kv: str(kv[0])))


def table(title, rows, key):
    text = [f"### {title}", "", f"| {key} | score % | 95 % interval | families | variants |", "| --- | --- | --- | --- | --- |"]
    for value, part in groups(rows, key).items():
        text.append(line(value, by_family(part)))
    return "\n".join(text) + "\n"


def by_language(rows, base):
    """The difference with the other run, language by language (same variants): a table, and the languages whose
    interval is all under WORSE named below it."""
    text = ["### By language, against the other run (same variants)", "",
            "| lang | score % | other run % | difference | 95 % interval | families | variants |",
            "| --- | --- | --- | --- | --- | --- | --- |"]
    other = groups(base, "lang")
    worse = []
    for lang, part in groups(rows, "lang").items():
        a, b = by_family(part), by_family(other.get(lang, []))
        d = difference(a, b)
        if not d:
            text.append(f"| {lang} | {pct(score(a))} | n/a | n/a | n/a | 0 | 0 |")
            continue
        lo, hi = interval(d)
        common = {f: a[f] for f in d}
        text.append(f"| {lang} | {pct(score(common))} | {pct(score({f: b[f] for f in d}))} | {100 * score(d):+.1f} | "
                    f"{100 * lo:+.1f} to {100 * hi:+.1f} | {len(d)} | {sum(len(v) for v in d.values())} |")
        if hi < WORSE:
            worse.append(lang)
    text.append("")
    text.append(("Worse in " + ", ".join(worse) + f": the whole interval is under {100 * WORSE:+.0f} points."
                 if worse else f"No language is worse by more than {-100 * WORSE:.0f} points for certain."))
    text.append("")
    text.append(f"Language gate: FAILS ({', '.join(worse)})" if worse else "Language gate: passes")
    return "\n".join(text) + "\n"


def languages_worse(rows, base):
    """The languages whose difference with the other run (same variants) has its whole 95 % interval under WORSE:
    a training that makes one of them worse fails its gate (the owner, 10 Dec 2026)."""
    rows, base = measured(rows), measured(base)
    other = groups(base, "lang")
    out = []
    for lang, part in groups(rows, "lang").items():
        d = difference(by_family(part), by_family(other.get(lang, [])))
        if d and interval(d)[1] < WORSE:
            out.append(lang)
    return out


def report(rows, base=None):
    text = []
    failed = errors(rows)
    rows = measured(rows)
    base = measured(base) if base is not None else None
    if failed:
        text.append(f"Errors: {len(failed)} (the session or the checker failed: left out of the scores) · "
                    + ", ".join(sorted({f"{r.get('id') or str(r['family']) + '#' + str(r['n'])} run {r.get('run', 0)}" for r in failed})[:20])
                    + (" ..." if len(failed) > 20 else "") + "\n")
    runs = sorted({r["run"] for r in rows})
    text.append(f"Runs: {len(runs)} · variants per run: {len({(r['family'], r['n']) for r in rows})} · "
                f"families: {len({r['family'] for r in rows})}\n")
    text.append("### Overall\n\n| split | score % | 95 % interval | families | variants |\n| --- | --- | --- | --- | --- |")
    for split, part in groups(rows, "split").items():
        text.append(line(split, by_family(part)))
    text.append(line("all", by_family(rows)) + "\n")
    for title, key in (("By level", "level"), ("By category", "category"), ("By language", "lang"), ("By mode", "mode")):
        text.append(table(title, rows, key))
    if len(runs) > 1:
        per_run = [score(by_family([r for r in rows if r["run"] == k])) for k in runs]
        text.append(f"Run by run (expected to be close at temperature 0): {', '.join(pct(s).strip() for s in per_run)}\n")
    needless = sum(1 for r in rows if r.get("handover") == "needless")
    missing = sum(1 for r in rows if r.get("handover") == "missing")
    text.append(f"Hand-over errors: handed over without need {needless}, did not hand over {missing} (of {len(rows)} runs)\n")
    secs = sorted(r["seconds"] for r in rows if r.get("seconds") is not None)
    if secs:
        text.append(f"Seconds per variant: median {secs[len(secs) // 2]:.0f}, longest {secs[-1]:.0f} · "
                    f"tool calls per variant: {mean(r.get('calls', 0) for r in rows):.1f}\n")
    fams = by_family(rows)
    partial = {f: v for f, v in fams.items() if mean(v.values()) < 1}
    if partial:
        text.append("### Families that do not pass every variant\n")
        text.append("| family | passed | first failed assertion (how many variants) | failing variants |\n| --- | --- | --- | --- |")
        for fam in sorted(partial, key=lambda f: mean(partial[f].values())):
            mine = [r for r in rows if r["family"] == fam]
            reasons = collections.Counter(r["failed"][0] for r in mine if r["failed"])
            bad = sorted({f"#{r['n']} {r['lang']}{' voice' if r['mode'] == 'voice' else ''}" for r in mine if not r["pass"]})
            why = "; ".join(f"{k} ({n})" for k, n in reasons.most_common(3))
            text.append(f"| {fam} | {sum(1 for v in partial[fam].values() if v == 1)}/{len(partial[fam])} | {why} | {', '.join(bad)} |")
        text.append("")
    if base is not None:
        a, b = by_family(rows), by_family(base)
        d = difference(a, b)
        lo, hi = interval(d)
        text.append("### Against the other run (same variants)\n")
        text.append(f"Difference: {100 * score(d):+.1f} points, 95 % interval {100 * lo:+.1f} to {100 * hi:+.1f} "
                    f"({len(d)} families, {sum(len(v) for v in d.values())} variants in common). "
                    + ("The interval leaves zero out." if lo > 0 or hi < 0 else "The interval includes zero."))
        text.append("")
        text.append(by_language(rows, base))
    return "\n".join(text)


def main():
    args = sys.argv[1:]
    gate = "--gate" in args
    args = [a for a in args if a != "--gate"]
    if not args or gate and len(args) < 2:
        print(__doc__)
        return 2
    rows = load(args[0])
    base = load(args[1]) if len(args) > 1 else None
    print(report(rows, base))
    return 3 if gate and languages_worse(rows, base) else 0


if __name__ == "__main__":
    sys.exit(main())
