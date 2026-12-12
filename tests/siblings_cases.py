#!/usr/bin/env python3
"""OSYR — cases of the derivation of a solution from a sibling family's (bench/solutions_from_siblings.py): how the
values of two family files are paired, how a script is rewritten, which variant stands where the sibling's does.
No session is started here.

    python3 -B tests/siblings_cases.py
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bench"))
import families  # noqa: E402
import solutions_from_siblings as sib  # noqa: E402

FAILED = []


def check(name, ok, detail=""):
    if not ok:
        FAILED.append(name)
    print(f"{'ok  ' if ok else 'FAIL'} {name}" + (f": {detail}" if detail and not ok else ""))


EN = '''id = "files-copy-en"
category = "files"
level = 1
split = "train"
langs = ["en"]
[vars]
name = ["report.pdf", "invoice.pdf", "photo.jpg"]
[setup]
files = [ { path = "~/Documents/{name}", size = "1M" }, { path = "~/Documents/Taxes/notes.txt", size = "1K" } ]
[[turns]]
en = ["Copy {name} to the desktop.", "put {name} on the desktop", "desktop copy of {name} please", "copy {name} to my desktop"]
[expect]
state = ["exists ~/Desktop/{name}", "exists ~/Documents/Taxes/notes.txt"]
answer = [ { turn = 1, check = "mentions desktop|done" } ]
'''
FR = '''id = "files-copy-fr"
category = "files"
level = 1
split = "heldout"
measure_only = true
langs = ["fr"]
[vars]
name = ["rapport.pdf", "facture.pdf", "photo.jpg"]
[setup]
files = [ { path = "~/Documents/{name}", size = "1M" }, { path = "~/Documents/Impots/notes.txt", size = "1K" } ]
[[turns]]
fr = ["Copie {name} sur le bureau.", "mets {name} sur le bureau", "copie de {name} sur le bureau stp", "copie {name} vers mon bureau"]
[expect]
state = ["exists ~/Bureau/{name}", "exists ~/Documents/Impots/notes.txt"]
answer = [ { turn = 1, check = "mentions bureau|fait" } ]
'''


def load(text):
    with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
        f.write(text)
    try:
        return families.load(f.name)
    finally:
        os.unlink(f.name)


def main():
    en, fr = load(EN), load(FR)
    whole, words = sib.pairs(en, fr)
    check("pairs-whole-texts", ("~/Documents/Taxes/notes.txt", "~/Documents/Impots/notes.txt") in whole
          and ("exists ~/Desktop/{name}", "exists ~/Bureau/{name}") in whole, whole)
    check("pairs-slot-values-by-place", ("report.pdf", "rapport.pdf") in whole and ("invoice.pdf", "facture.pdf") in whole)
    check("equal-texts-are-not-paired", all(a != b for a, b in whole + words) and ("photo.jpg", "photo.jpg") not in whole)
    check("pairs-words", ("Desktop", "Bureau") in words and ("Taxes", "Impots") in words and ("done", "bureau") in words,
          words)   # (also the words of the texts that have as many words, paths split at '/')
    check("file-stems-are-paired-as-names", ("notes", "notes") not in words and
          sib.pairs(load(EN.replace("Taxes/notes.txt", "Taxes/shopping-list.md")),
                    load(FR.replace("Impots/notes.txt", "Impots/liste-de-courses.md")))[1].count(
              ("shopping list", "liste de courses")) >= 1)
    check("wordings-are-not-paired", all("copy" not in a.lower() for a, _ in whole + words))

    # the longest first, everything in one pass, inside a longer text
    table = sib.mapping(whole, words, False)
    check("mapping-without-words-has-no-loose", table[1] == {} and table[0]["report.pdf"] == "rapport.pdf")
    check("alternatives-go-to-the-first", sib.mapping(*sib.pairs(en, fr), True)[1].get("done") == "bureau")
    check("replace-inside-path", sib.replace_all("cp ~/Documents/report.pdf ~/Desktop/", table)
          == "cp ~/Documents/rapport.pdf ~/Desktop/")
    check("replace-longest-first", sib.replace_all("ab abc", {"ab": "X", "abc": "Y"}) == "X Y"
          and sib.replace_all("abc", {"ab": "X", "abc": "Y"}) == "Y")
    check("replace-once", sib.replace_all("a", {"a": "b", "b": "c"}) == "b")
    loose = ({"x y": "Z"}, {"noise": "larm"})
    check("replace-loose-any-case", sib.replace_all("Noise, noise and x y", loose) == "Larm, larm and Z",
          sib.replace_all("Noise, noise and x y", loose))
    check("replace-nothing", sib.replace_all("keep", {}) == "keep")

    script = [[{"call": "osyr", "args": {"command": "files copy ~/Documents/Taxes/notes.txt ~/Desktop/report.pdf"}},
               {"call": "x", "from_result": {"id": "report.pdf"}, "args": {"a": "report.pdf"}},
               {"say": "Done."}]]
    got = sib.derive(script, table)
    check("derive-args", got[0][0]["args"]["command"]
          == "files copy ~/Documents/Impots/notes.txt ~/Desktop/rapport.pdf", got[0][0])
    check("derive-keeps-from-result-and-keys", got[0][1]["from_result"] == {"id": "report.pdf"}
          and got[0][1]["args"] == {"a": "rapport.pdf"} and got[0][1]["call"] == "x")
    check("derive-does-not-change-the-original", script[0][0]["args"]["command"].startswith("files copy ~/Documents/Taxes"))
    check("derive-keeps-slots", sib.derive([[{"say": "{name} is {x.y}"}]], {"zz": "b"}) == [[{"say": "{name} is {x.y}"}]])

    # the answers are never the family's: each stays as the sibling said it, under the sibling's language, and no
    # word is added for a check (12 Dec 2026: 150 of 191 solutions said the sibling's answer, some fitted)
    got = sib.keyed([[{"call": "x", "args": {}}, {"say": "Done."}], [{"say": {"es": "Hecho."}}]], "en")
    check("answers-under-their-language", got == [[{"call": "x", "args": {}}, {"say": {"en": "Done."}}],
                                                  [{"say": {"es": "Hecho."}}]], got)
    check("calls-only", sib.calls_only([[{"call": "x", "args": {}}, {"say": "Done."}], [{"say": "b"}]])
          == [[{"call": "x", "args": {}}], []])
    check("derive-leaves-the-answer", sib.derive([[{"say": {"en": "report.pdf is on the Desktop"}}]], table)
          == [[{"say": {"en": "report.pdf is on the Desktop"}}]])
    check("no-fitting-left", not any(hasattr(sib, n) for n in ("with_answer_words", "with_needed_words")))
    ok = {"pass": False, "failed": ["answer: mentions bureau", "language: turn 1 answered in en (the person wrote in fr)"],
          "unchecked": []}
    check("calls-pass-on-answer-lines-only", sib.calls_pass(ok, []) and sib.calls_pass({"pass": True, "failed": []}, []))
    for name, verdict, unseen in (("state", dict(ok, failed=["state: exists ~/Bureau/a"]), []),
                                  ("trajectory", dict(ok, failed=ok["failed"] + ["trajectory: called osyr files copy"]), []),
                                  ("unseen", ok, ["osyr 'x': 'x' is in no text the model got"]),
                                  ("error", dict(ok, error="session: no result"), []),
                                  ("unchecked", dict(ok, unchecked=["state: image ..."]), [])):
        check(f"calls-do-not-pass-on-{name}", not sib.calls_pass(verdict, unseen))

    # the variant that stands where the sibling's does: the same value of the slot, the same wording
    for n in range(4):
        want = families.variant(en, n)
        m = sib.matching_variant(en, n, fr, 60)
        got = families.variant(fr, m)
        index = en["vars"]["name"].index(want["vars"]["name"])
        check(f"matching-variant-{n}-slot", got["vars"]["name"] == fr["vars"]["name"][index], (n, m))
        a, b = sib.wording_indexes(en, want), sib.wording_indexes(fr, got)
        check(f"matching-variant-{n}-wording-index-known", a[0] is not None and b[0] is not None)
    check("matching-variant-is-the-same-one-twice", sib.matching_variant(en, 1, fr, 60) == sib.matching_variant(en, 1, fr, 60))

    # a family with few variants does not make the scan fail
    check("some-variants-never-fails", len(sib.some_variants(fr, 300)) >= 1)

    # the tries: as it is, then the rewritten ones, none twice
    sol = {"script": script, "variant": 1, "idle_passes": None, "alt": {}, "wrong": {}}
    out = sib.tries(fr, en, sol)
    labels = [t[0] for t in out]
    check("tries-start-as-it-is", labels[0] == "as it is" and out[0][1] == sib.keyed(script, "en"), labels)
    check("tries-are-three-at-most", set(labels) <= {"as it is", "values", "values and words"}, labels)
    check("tries-keep-the-sibling's-answer", all(t[1][0][-1] == {"say": {"en": "Done."}} for t in out), out)
    check("tries-have-no-repeats", len({json.dumps(t[1], sort_keys=True) for t in out}) == len(out))
    check("tries-carry-the-matching-variant", all(t[2] == sib.matching_variant(en, 1, fr) for t in out))
    out = sib.tries(fr, en, dict(sol, variant=None))
    check("tries-without-variant", all(t[2] is None for t in out))

    # what is written: the sibling's name, a variant only when there is one, and never over a file
    body = json.loads(sib.file_text([[{"say": "ok"}]], en, None))
    check("file-without-variant", body == {"script": [[{"say": "ok"}]], "from_sibling": "files-copy-en"}, body)
    body = json.loads(sib.file_text([[{"say": "ok"}]], en, 3))
    check("file-with-variant", body["variant"] == 3 and body["from_sibling"] == "files-copy-en")
    body = json.loads(sib.file_text([[{"say": {"en": "Done."}}]], en, 3, "fr"))
    check("file-says-the-answers-are-to-write", body.get("answers") == "to write in fr", body)
    body = json.loads(sib.file_text([[{"say": {"en": "Done.", "fr": "Fait."}}], [{"call": "x", "args": {}}]], en, 3, "fr"))
    check("file-with-its-answers-says-nothing", "answers" not in body, body)

    # settle: a try whose calls pass is written with the sibling's answers under their language and reported as
    # "calls derived", never as proven; one whose calls fail is not written
    import argparse
    import solvable
    with tempfile.TemporaryDirectory() as d:
        sols, out_dir, scratch = (os.path.join(d, x) for x in ("s", "o", "t"))
        for x in (sols, os.path.join(out_dir, "runs"), scratch):
            os.makedirs(x)
        with open(os.path.join(sols, "files-copy-en.json"), "w") as f:
            json.dump({"script": script, "variant": 1}, f)
        opts = argparse.Namespace(solutions=sols, variants=1, write=False, dry_run=False)

        class Fake:
            def __init__(self, calls_fail=False):
                self.calls_fail, self.played = calls_fail, []

            def play(self, variant, played, opts):
                self.played.append(played)
                if any(isinstance(step.get("say"), dict) and variant["lang"] not in step["say"]
                       for turn in played for step in turn):
                    return {"pass": False, "failed": ["solution: no answer in 'fr' (the solution has: en)"],
                            "unchecked": []}, {}, []
                if not any("say" in step for turn in played for step in turn):   # (the calls alone)
                    failed = ["answer: mentions bureau|fait"] + (["state: exists ~/Bureau/x"] if self.calls_fail else [])
                    return {"pass": False, "failed": failed, "unchecked": []}, {"messages": []}, []
                return {"pass": True, "failed": [], "unchecked": []}, {"messages": []}, []
        player = Fake()
        row = sib.settle(fr, [en, fr], opts, player, out_dir, scratch)
        path = os.path.join(sols, "files-copy-fr.json")
        body = json.load(open(path)) if os.path.exists(path) else {}
        check("settle-calls-derived", row["state"] == "calls derived" and row["from"] == "files-copy-en"
              and body.get("answers") == "to write in fr" and body["script"][0][-1] == {"say": {"en": "Done."}}
              and "'fr'" in row["detail"][0], (row, body))
        check("settle-played-the-calls-alone", [[step for step in turn if "say" not in step] for turn in body["script"]]
              in player.played, player.played)
        row = sib.settle(fr, [en, fr], opts, Fake(), out_dir, scratch)
        check("settle-never-over-a-file", row["state"] == "has one", row)
        os.unlink(path)
        row = sib.settle(fr, [en, fr], opts, Fake(calls_fail=True), out_dir, scratch)
        check("settle-calls-fail-nothing-written", row["state"] == "FAILS" and not os.path.exists(path), row)
        # the solution written this way is not proven until its answers are written
        with open(path, "w") as f:
            json.dump(body, f)
        check("derived-file-is-not-proven", solvable.prove(fr, Fake(), opts, out_dir)["state"] == "FAILS")

    with tempfile.TemporaryDirectory() as d:
        for name, data in (("files-copy-en", [[{"say": "ok"}]]), ("files-copy-fr", [[{"say": "other"}]])):
            with open(os.path.join(d, name + ".json"), "w") as f:
                json.dump({"script": data, "variant": 0}, f)
        got = sib.siblings_with_solution(fr, [en, fr], d)
        check("a-family-is-not-its-own-sibling", [s["id"] for s, _ in got] == ["files-copy-en"], got)
        os.unlink(os.path.join(d, "files-copy-en.json"))
        check("no-sibling-no-candidate", sib.siblings_with_solution(fr, [en, fr], d) == [])

    print(f"\nsiblings cases: {'all passed' if not FAILED else 'FAILED ' + ', '.join(FAILED)}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
