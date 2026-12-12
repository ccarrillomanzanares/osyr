#!/usr/bin/env python3
"""OSYR — writes the solutions of families that have none from the solutions of their siblings: the families of
a kind (agenda-add-en, agenda-add-fr...) are translations of each other, with the same structure, so what a
model that does the task right does in one is, with the words changed, what it does in the others.

    bench/solutions_from_siblings.py [--only TEXT[,TEXT]] [--skip TEXT[,TEXT]] [--jobs N] [--tasks DIR]... [--solutions DIR]
                                     [--label NAME] [--dry-run] [--no-run]

For every family with no solution whose kind has a sibling with one, in the order English, Spanish, then the
others, it tries (a) the sibling's script as it is, (b) the script with every value of the sibling's family file
(its setup, its checks, its slots) replaced by the value at the same place in the family's file, the longest
first and also inside longer strings, (c) that again with the words of the family's own check on the answer
added to the final answer where it lacks them, and keeps the first one that bench/solvable.py's own proof
(solvable.prove) says is "proven": the same verdict as for a solution written by hand. The file is written as
{"script": [...], "from_sibling": "<family id>", "variant": N} (a solution that is one variant's: N is the variant
of the family whose slots and wordings stand at the same place as the sibling's variant's). A solution that
exists is never overwritten; the tool can be run again whenever siblings get solutions. What it could not prove is
in build/siblings/LABEL/report.md, with the state of the closest try, for a person to read.

Exit 0 when every family it tried is now proven.
"""
import argparse
import json
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import families  # noqa: E402
import solvable  # noqa: E402

LANG_ORDER = ("en", "es", "fr", "de", "it", "pt", "ca")
SPLIT_TOKENS = re.compile(r"[\s/,;:=()\[\]\"]+")
MIN_TOKEN = 3
CHECK_LINES = ("state", "trajectory", "answer")


# ---------------------------------------------------------------- the pairing of two family files

def leaves(value, path=""):
    """[(path, text)] of every string at any depth of a table or list, 'setup.agenda[0].title'."""
    if isinstance(value, str):
        return [(path, value)]
    if isinstance(value, list):
        return [x for i, v in enumerate(value) for x in leaves(v, f"{path}[{i}]")]
    if isinstance(value, dict):
        return [x for k, v in value.items() for x in leaves(v, f"{path}.{k}" if path else k)]
    return []


def pairs(sibling, fam):
    """([whole], [words]): (sibling's text, family's text) for every place that exists in both files and holds
    different texts. The whole texts first (a path, a title, a check line). Then the words of two texts that have the
    same number of words: an expected word 'noisy' inside 'document * has noise|noisy', and, where the two sides
    write alternatives ('noise|noisy' against 'larm|laut|ruhe'), each of the sibling's alternatives goes to the
    family's first one. What the files say about themselves (id, wordings) is left out."""
    a = dict(leaves({k: sibling.get(k) for k in ("setup", "expect", "vars", "env")}))
    b = dict(leaves({k: fam.get(k) for k in ("setup", "expect", "vars", "env")}))
    whole, words = [], []
    for path, x in a.items():
        y = b.get(path)
        if y is None or x == y:
            continue
        whole.append((x, y))
        stems = [re.sub(r"[-_]+", " ", os.path.splitext(os.path.basename(t))[0]) for t in (x, y)]
        if all(re.search(r"\.\w{1,5}$", t) for t in (x, y)) and stems[0] != stems[1] and len(stems[0]) >= MIN_TOKEN:
            words.append(tuple(stems))   # (a file 'shopping-list.md' is the note 'Shopping List' in the person's words)
        xs, ys = x.split(), y.split()
        if len(xs) == len(ys):
            for p, q in zip(xs, ys):
                if p == q:
                    continue
                first = q.split("|")[0]
                words += [(alt, first) for alt in p.split("|") if len(alt) >= MIN_TOKEN]
                words += [(t, u) for t, u in zip(SPLIT_TOKENS.split(p), SPLIT_TOKENS.split(q))
                          if t != u and len(t) >= MIN_TOKEN and "|" not in p]
    return whole, words


def mapping(whole, words, with_words):
    """({old: new} exact, {old: new} for words, case aside): the first pairing wins when one text pairs with two."""
    exact, loose = {}, {}
    for old, new in whole:
        exact.setdefault(old, new)
    if with_words:
        for old, new in words:
            loose.setdefault(old.lower(), new)
    return exact, loose


def replace_all(text, table):
    """'text' with every key of 'table' replaced by its value in one pass, the longest key first (so that a
    replaced text is never replaced again, and a key inside a path or a longer sentence is found). 'table' is a
    dict (exact) or the pair (exact, loose) of mapping(): a loose key is found in any case and its value takes the
    capital the found one had."""
    exact, loose = table if isinstance(table, tuple) else (table, {})
    if not exact and not loose:
        return text
    parts = []
    if exact:
        parts.append("(?P<e>" + "|".join(re.escape(k) for k in sorted(exact, key=lambda k: (-len(k), k))) + ")")
    if loose:
        parts.append("(?P<l>(?i:" + "|".join(re.escape(k) for k in sorted(loose, key=lambda k: (-len(k), k))) + "))")

    def one(m):
        if exact and m.group("e") is not None:
            return exact[m.group(0)]
        new = loose[m.group(0).lower()]
        return new[:1].upper() + new[1:] if m.group(0)[:1].isupper() else new
    return re.sub("|".join(parts), one, text)


def derive(script, table):
    """The script with the texts of its steps replaced (not the names of its arguments, nor a step's "from_result"
    patterns)."""
    def one(v):
        if isinstance(v, str):
            return replace_all(v, table)
        if isinstance(v, list):
            return [one(x) for x in v]
        if isinstance(v, dict):
            return {k: (x if k == "from_result" else one(x)) for k, x in v.items()}
        return v
    return one(script)


# ---------------------------------------------------------------- the words of the answer

def mentions(variant):
    """[(turn index from 0, [alternatives])] of the variant's `mentions TEXT` answer checks."""
    out = []
    answers = variant["expect"].get("answer") or []
    for item in answers:
        turn, check = (item.get("turn"), item["check"]) if isinstance(item, dict) else (None, item)
        m = re.fullmatch(r"mentions\s+(.+)", check.strip())
        if m:
            out.append(((turn or len(variant["turns"])) - 1, [a.strip() for a in m.group(1).split("|") if a.strip()]))
    return out


def with_answer_words(script, variant):
    """The script with, at the end of the last answer of each turn that has a `mentions` check, the first word of
    each check the answer does not have (a sentence in the family's own words is what the check reads)."""
    script = json.loads(json.dumps(script))
    for turn, alternatives in mentions(variant):
        if not (0 <= turn < len(script)):
            continue
        steps = script[turn]
        say = next((s for s in reversed(steps) if "say" in s), None)
        if say is None:
            steps.append({"say": ""})
            say = steps[-1]
        if not any(families.fold(a) in families.fold(say["say"]) for a in alternatives):
            say["say"] = (say["say"] + " " + alternatives[0]).strip()
    return script


TEXT_KEYS = ("text", "body", "content", "message")


def needed_words(variant):
    """[[alternatives]] the state checks of the variant want in a text the agent wrote ('mail sent to X has 10|dix
    retard', 'file PATH contains piles', 'document * has noise|noisy', 'note items a|b, c')."""
    out = []
    for line in variant["expect"].get("state") or []:
        m = re.search(r"\b(has|contains|items)\s+(.+)$", line)
        if m and not line.startswith(("either ", "no ", "not ")):
            parts = [x for x in (re.split(r",\s*", m.group(2)) if m.group(1) == "items" else m.group(2).split())]
            out += [[a for a in x.split("|") if a] for x in parts if x]
    return out


def with_needed_words(script, variant):
    """The script with, in the text the agent writes (the longest of the 'text', 'body', 'content', 'message'
    arguments of its calls), the first word of each group of words a state check wants that the script does not
    have anywhere."""
    script = json.loads(json.dumps(script))
    spots = [(len(str(step["args"][k])), step["args"], k) for turn in script for step in turn
             for k in TEXT_KEYS if isinstance(step.get("args"), dict) and isinstance(step["args"].get(k), str)]
    if not spots:
        return script
    _, args, key = max(spots, key=lambda x: x[0])
    everything = families.fold(json.dumps(script, ensure_ascii=False))
    for group in needed_words(variant):
        if not any(families.fold(a) in everything for a in group):
            args[key] = (args[key] + " " + group[0]).strip()
            everything += " " + families.fold(group[0])
    return script


# ---------------------------------------------------------------- the variant of the family that matches

def wording_indexes(fam, variant):
    """Which wording each turn of the variant took (index in the turn's list), or None when it cannot be told."""
    out = []
    for turn, t in zip(fam["turns"], variant["turns"]):
        found = None
        for i, text in enumerate(turn[variant["lang"]]):
            try:
                text = families.fill(text, variant["vars"])
            except families.FamilyError:
                continue
            if (families.spoken(text, variant["lang"]) if variant["mode"] == "voice" else text) == t["user"]:
                found = i
                break
        out.append(found)
    return out


def some_variants(fam, count):
    """The first variants of the family, as many as it has up to 'count' (a family with few wordings runs out)."""
    while count > 1:
        try:
            return families.variants(fam, count, 0)
        except families.FamilyError:
            count = count * 2 // 3
    return families.variants(fam, 1, 0)


def matching_variant(sibling, number, fam, scan=300):
    """The number of the variant of 'fam' that stands where the sibling's variant 'number' stands: the same
    values in its slots (at the same place in their lists), then the same wording of each turn, then the same kind
    of request (typed or spoken). Falls back on the same number."""
    want = families.variant(sibling, number)
    index = {name: sibling["vars"][name].index(v) for name, v in want["vars"].items() if v in sibling["vars"][name]}
    marks = wording_indexes(sibling, want)
    best, best_score = number, -1
    for n, v in enumerate(some_variants(fam, scan)):
        score = 0
        if any(fam["vars"].get(name) is None or len(fam["vars"][name]) <= i or v["vars"][name] != fam["vars"][name][i]
               for name, i in index.items()):
            continue
        score += 2 * sum(1 for a, b in zip(marks, wording_indexes(fam, v)) if a is not None and a == b)
        score += 1 if v["mode"] == want["mode"] else 0
        if score > best_score:
            best, best_score = n, score
    return best


# ---------------------------------------------------------------- what to try for one family

def tries(fam, sibling, sol):
    """[(label, script, variant number or None)] in the order they are worth trying, without repeats."""
    number = sol["variant"]
    target = None if number is None else matching_variant(sibling, number, fam)
    whole, words = pairs(sibling, fam)
    variant = families.variant(fam, target or 0)
    out, seen = [], set()
    for label, script in (("as it is", sol["script"]),
                          ("values", derive(sol["script"], mapping(whole, words, False))),
                          ("values and words", derive(sol["script"], mapping(whole, words, True))),
                          ("values and the checks' words",
                           with_needed_words(with_answer_words(
                               derive(sol["script"], mapping(whole, words, True)), variant), variant)),
                          ("the checks' words",
                           with_needed_words(with_answer_words(sol["script"], variant), variant)),
                          ("the answer's words", with_answer_words(sol["script"], variant))):
        key = json.dumps(script, sort_keys=True)
        if key not in seen:
            seen.add(key)
            out.append((label, script, target))
    return out


def siblings_with_solution(fam, every, folder):
    """The family's siblings (same kind, another language) that have a solution, in the order to try them."""
    kind = solvable.kind_of(fam)
    found = []
    for other in every:
        if other["id"] == fam["id"] or solvable.kind_of(other) != kind:
            continue
        sol = solvable.solution_of(other, folder)
        if sol:
            found.append((other, sol))
    rank = lambda o: LANG_ORDER.index(o["langs"][0]) if o["langs"] and o["langs"][0] in LANG_ORDER else 99  # noqa: E731
    return sorted(found, key=lambda x: rank(x[0]))


def file_text(script, sibling, variant):
    data = {"script": script, "from_sibling": sibling["id"]}
    if variant is not None:
        data["variant"] = variant
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


# ---------------------------------------------------------------- running

WORSE = ("proven",) + tuple(reversed(solvable.ORDER[:-1]))


def settle(fam, every, opts, player, out, scratch):
    """Tries every candidate of every sibling with solvable.prove. Returns {"family", "state", "detail", "from"}."""
    sibs = siblings_with_solution(fam, every, opts.solutions)
    if not sibs:
        return {"family": fam["id"], "state": "no sibling", "detail": []}
    best = {"family": fam["id"], "state": "no solution", "detail": []}
    for sibling, sol in sibs:
        for label, script, variant in tries(fam, sibling, sol):
            body = file_text(script, sibling, variant)
            folder = os.path.join(scratch, fam["id"])
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, fam["id"] + ".json"), "w") as f:
                f.write(body)
            row = solvable.prove(fam, player, argparse.Namespace(**dict(vars(opts), solutions=folder)), out)
            if row["state"] == "proven":
                if not opts.dry_run:
                    # (never over a solution: another run may have written one since this family was listed)
                    try:
                        with open(os.path.join(opts.solutions, fam["id"] + ".json"), "x") as f:
                            f.write(body)
                    except FileExistsError:
                        return {"family": fam["id"], "state": "has one", "detail": []}
                return {"family": fam["id"], "state": "proven", "detail": [], "from": sibling["id"], "how": label}
            if row["state"] == "skipped":
                return dict(row, family=fam["id"])
            if best["state"] == "no solution" or WORSE.index(row["state"]) <= WORSE.index(best["state"]):
                best = {"family": fam["id"], "state": row["state"], "from": sibling["id"], "how": label,
                        "detail": row["detail"][:6]}
    return best


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--only", default="")
    ap.add_argument("--skip", default="", help="TEXT[,TEXT]: families whose id has one of these are left alone")
    ap.add_argument("--tasks", action="append")
    ap.add_argument("--solutions", default=solvable.SOLUTIONS)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--label", default="last")
    ap.add_argument("--out", default=os.path.join(ROOT, "build", "siblings"))
    ap.add_argument("--dry-run", action="store_true", help="prove, but write no solution")
    ap.add_argument("--list", action="store_true", help="only list the families that have a sibling to try")
    o = ap.parse_args()
    opts = solvable.options(["--jobs", str(o.jobs)])
    opts.solutions = o.solutions
    opts.dry_run = o.dry_run
    every = [f for folder in o.tasks or [os.path.join(HERE, "tasks"), os.path.join(HERE, "wordings")]
             for f in families.load_all(folder)]
    wanted = [f for f in every if any(t in f["id"] for t in o.only.split(","))
              and not any(t and t in f["id"] for t in o.skip.split(","))
              and solvable.solution_of(f, o.solutions) is None and siblings_with_solution(f, every, o.solutions)]
    if o.list:
        for f in wanted:
            print(f["id"], "<-", ", ".join(s["id"] for s, _ in siblings_with_solution(f, every, o.solutions)))
        return 0
    out = os.path.join(o.out, o.label)
    scratch = os.path.join(ROOT, "build", "scratch", "siblings-" + o.label)
    os.makedirs(os.path.join(out, "runs"), exist_ok=True)
    lock, queue, rows, t0 = threading.Lock(), list(wanted), [], time.time()

    def work():
        player = solvable.Player()
        try:
            while True:
                with lock:
                    if not queue:
                        return
                    fam = queue.pop(0)
                try:
                    row = settle(fam, every, opts, player, out, scratch)
                except Exception as e:   # (shown, never swallowed: the family stays without a solution)
                    row = {"family": fam["id"], "state": "FAILS", "detail": [f"{type(e).__name__}: {e}"]}
                with lock:
                    rows.append(row)
                    print(f"[{len(rows)}/{len(wanted)}] {row['state']} {row['family']}"
                          + (f" <- {row['from']} ({row['how']})" if row.get("from") else "")
                          + (": " + "; ".join(row["detail"][:2]) if row["detail"] else ""), flush=True)
        finally:
            player.close()

    workers = [threading.Thread(target=work) for _ in range(max(1, o.jobs))]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    rows.sort(key=lambda r: r["family"])
    lines = [f"# Solutions from siblings\n\n{time.strftime('%Y-%m-%d %H:%M')} · {len(rows)} families tried · "
             f"{sum(1 for r in rows if r['state'] == 'proven')} proven\n"]
    for r in rows:
        lines.append(f"- **{r['family']}**: {r['state']}" + (f" (closest: {r['from']}, {r['how']})" if r.get("from") and
                                                              r["state"] != "proven" else "")
                     + (f" from {r['from']} ({r['how']})" if r["state"] == "proven" else "")
                     + ("".join(f"\n    - {d}" for d in r["detail"])))
    with open(os.path.join(out, "report.md"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if all(r["state"] in ("proven", "has one") for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
