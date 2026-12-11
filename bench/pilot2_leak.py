#!/usr/bin/env python3
"""OSYR — the leak check of the training-only families (bench/split-pilot2-extra.json, docs/TRAINING-PILOT2.md
section 3): no wording of an extra family may be close to a wording of a held-out or dev family, or the gate would
measure what was trained.

    bench/pilot2_leak.py [--split-file bench/split-pilot2.json] [--tokens 0.6] [--chars 0.6]

Every wording of every turn of an extra family is compared with every wording of every held-out and dev family
(bench/wordings and bench/tasks; the tasks' wordings with their slots as written), after normalising (lower case,
no accents, no punctuation). Flagged when the two are identical, when their word sets overlap by at least --tokens
(Jaccard: shared words over all words), or when their character 4-grams overlap by at least --chars (Jaccard).
Also flagged: an extra family with the same setup as a held-out or dev one (the same files, inbox or feeds; a setup
that only switches on a shared fixture, such as web = true, under 80 characters written out, does not count).

Prints the extra family, its wording, the held-out or dev family and the scores, never the held-out text itself
(whoever fixes a flagged wording should not read the measured one). Exit 1 when anything is flagged.
"""
import argparse
import json
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
SMALL_SETUP = 80
sys.path.insert(0, HERE)
import families  # noqa: E402
import pilot2_extra  # noqa: E402


def norm(text):
    text = unicodedata.normalize("NFKD", str(text).lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9{}_.@]+", text.replace("'", "")))


def grams(text, n=4):
    t = f" {text} "
    return {t[i:i + n] for i in range(max(1, len(t) - n + 1))}


def jaccard(a, b):
    return len(a & b) / len(a | b) if a or b else 0.0


def wordings(fam):
    out = []
    for turn in fam["turns"]:
        for lang in fam["langs"]:
            w = turn.get(lang)
            out += [(lang, x) for x in (w if isinstance(w, list) else [w]) if isinstance(x, str)]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--split-file", default=pilot2_extra.MAIN_FILE)
    ap.add_argument("--tokens", type=float, default=0.6)
    ap.add_argument("--chars", type=float, default=0.6)
    o = ap.parse_args()
    with open(o.split_file) as f:
        main_split = json.load(f)
    with open(pilot2_extra.extra_of(o.split_file)) as f:
        extra = json.load(f)
    fams = {f["id"]: f for src in ("wordings", "tasks") for f in families.load_all(os.path.join(HERE, src))}
    measured = [fams[f] for f, s in main_split["families"].items() if s in ("heldout", "dev") and f in fams]
    ref = []
    for f in measured:
        for lang, w in wordings(f):
            n = norm(w)
            ref.append((f["id"], lang, n, set(n.split()), grams(n)))
    # (a setup that only switches on a shared fixture, such as web = true for bench/website.py or the pretend machine's
    # system password, is no content of its own: under SMALL_SETUP characters written out)
    setups = {json.dumps(f["setup"], sort_keys=True, ensure_ascii=False): f["id"] for f in measured
              if len(json.dumps(f["setup"], ensure_ascii=False)) >= SMALL_SETUP}
    flagged, compared, n_new = 0, 0, 0
    for fid in sorted(extra["families"]):
        fam = fams.get(fid)
        if fam is None:
            print(f"MISSING: {fid} is in the extra file and not in bench/wordings")
            flagged += 1
            continue
        same = setups.get(json.dumps(fam["setup"], sort_keys=True, ensure_ascii=False))
        if same:
            print(f"SETUP {fid}: the same setup as {same}")
            flagged += 1
        for lang, w in wordings(fam):
            n_new += 1
            n = norm(w)
            toks, gr = set(n.split()), grams(n)
            for rid, rlang, rn, rtoks, rgr in ref:
                compared += 1
                t, c = jaccard(toks, rtoks), jaccard(gr, rgr)
                if n == rn or t >= o.tokens or c >= o.chars:
                    flagged += 1
                    why = "identical" if n == rn else f"tokens {t:.2f}, chars {c:.2f}"
                    print(f"FLAG {fid}: {w!r} ~ {rid} ({why})")
    print(f"{n_new} extra wordings against {len(ref)} held-out and dev wordings of {len(measured)} families "
          f"({compared} pairs): {flagged} flagged (tokens >= {o.tokens}, chars >= {o.chars}, identical, same setup)")
    return 1 if flagged else 0


if __name__ == "__main__":
    sys.exit(main())
