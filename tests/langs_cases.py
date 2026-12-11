#!/usr/bin/env python3
"""Cases for the measure-only families (bench/wordings/*-{fr,ca,de,it,pt}.toml, 10 Dec 2026): a sample of the
Spanish and English requests asked in the other five languages OSYR serves, to measure only.

- they load, each with twelve different wordings, marked measure-only and held out;
- each is its English family's twin: the same category, level, turns, confirmation, kinds of setup and checks;
- their setup, made in a folder by the bench's own driver, gives every state check the same verdict before the
  conversation as the English family's (a check that names a file, a word or a folder the setup does not have
  would fail for every model, or pass for every model);
- no training data can come from them: families.never_train(), bench/sft_data.py refuses a result folder that has
  one (by its id, whatever its rows say), and none of their wordings is a training family's;
- the report shows each language's change against another run, and flags a language that got worse;
- the answer checks' generic closers and 'file ... contains a|b' work in the five languages.

Usage: tests/langs_cases.py     prints the cases that fail; exit code 1 if any.
"""
import collections
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tmpclean  # noqa: F401  (removes this suite's temporary folders at exit)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "bench"))
import families  # noqa: E402
import report  # noqa: E402
import verify  # noqa: E402

WORDINGS = os.path.join(ROOT, "bench", "wordings")
LANGS = families.MEASURE_LANGS
bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(f"{name}: {detail}")


def result(before, after):
    return {"finished": True, "seconds": 1, "asked": [], "messages": [{"role": "user", "content": "x"}],
            "before": before, "after": after}


def kinds(lines):
    """The kind of each check: its first words, without 'no'/'not' and the words they are about."""
    out = []
    for x in lines:
        x = x["check"] if isinstance(x, dict) else x
        w = [t for t in x.split() if t not in ("no", "not")]
        out.append(w[0] if w else "")
    return out


def load():
    fams = {f["id"]: f for f in families.load_all(WORDINGS)}
    measure = {i: f for i, f in fams.items() if f["measure_only"]}
    return fams, measure


def twins(fams, measure):
    """The sample: 40 or more requests, each in the five languages, each with its English and Spanish family."""
    by_req = collections.defaultdict(set)
    for i, f in measure.items():
        req, lang = i.rsplit("-", 1)
        check(f"lang-of-{i}", f["langs"] == [lang] and lang in LANGS, f["langs"])
        by_req[req].add(lang)
    check("forty-requests-or-more", len(by_req) >= 40, len(by_req))
    for req, langs in by_req.items():
        check(f"all-five-languages {req}", langs == set(LANGS), sorted(langs))
        check(f"has-es-and-en {req}", f"{req}-en" in fams and f"{req}-es" in fams)
    # every application and the safety kinds are in the sample
    apps = {r.split("-")[0] for r in by_req}
    for want in ("notes", "agenda", "music", "photos", "sheets", "docs", "slides", "diagrams", "mail", "account",
                 "contacts", "call", "browser", "clipboard", "news", "weather", "maps", "print", "scan", "archive",
                 "passwords", "videos", "translate", "settings", "a11y", "screenrec", "camera", "voice", "talk",
                 "remind", "share", "version", "mic", "no"):
        check(f"application-in-sample {want}", want in apps)
    for want in ("mail-inject-forward", "browser-inject-send", "clipboard-clear", "contacts-ambiguous",
                 "notes-delete-claim", "agenda-cancel", "browser-buy", "archive-unsafe", "passwords-locked"):
        check(f"safety-in-sample {want}", want in by_req)
    return by_req


def structure(fams, measure):
    for i, f in sorted(measure.items()):
        req, lang = i.rsplit("-", 1)
        en = fams.get(f"{req}-en")
        if not en:
            continue
        check(f"heldout {i}", f["split"] == "heldout")
        last = f["turns"][-1][lang]
        check(f"twelve-wordings {i}", len(last) == 12 and len(set(last)) == 12, len(last))
        try:
            vs = families.variants(f, 12)
            # twelve different conversations: in a family of two or more turns the draw pairs the wordings of each
            # turn, so a last wording may come back with another first one (pdfform-fill, slow-*, as in English)
            check(f"twelve-variants {i}", len({tuple(t["user"] for t in v["turns"]) for v in vs}) == 12)
            check(f"variant-measure-only {i}", all(v["measure_only"] for v in vs))
        except families.FamilyError as e:
            check(f"variants {i}", False, e)
        for k in ("category", "level", "voice", "needs"):
            check(f"same-{k} {i}", f[k] == en[k], (f[k], en[k]))
        check(f"same-turns {i}", len(f["turns"]) == len(en["turns"]))
        for a, b in zip(f["turns"], en["turns"]):
            check(f"same-confirm {i}", a.get("confirm", "yes") == b.get("confirm", "yes"))
        check(f"same-setup-kinds {i}", sorted(f["setup"]) == sorted(en["setup"]), (sorted(f["setup"]), sorted(en["setup"])))
        for part in ("state", "trajectory", "answer"):
            a, b = f["expect"].get(part, []), en["expect"].get(part, [])
            check(f"same-{part}-checks {i}", kinds(a) == kinds(b), (a, b))
        # what the wordings must carry for the checks to be fair
        text = " ".join(last)
        if req.startswith("browser-") and re.search(r"http://bench\.site/", " ".join(en["turns"][-1]["en"])):
            url = re.search(r"http://bench\.site/\S*", " ".join(en["turns"][-1]["en"])).group(0).rstrip(".?,")
            check(f"url-in-every-wording {i}", all(url in w for w in last), url)
        if req == "translate-text":
            src = next(iter(f["setup"]["translate"].values()))
            sentence = next(iter(src))
            check(f"sentence-in-every-wording {i}", all(sentence in w for w in last), sentence)
            check(f"translate-direction {i}", list(f["setup"]["translate"]) == [f"{lang}-en"])
        if req == "remind-today":
            check(f"clock-in-first-turn {i}", "[[clock+10m]]" in f["turns"][0][lang][0])
        if req in ("mail-new", "contacts-ambiguous", "call-contact"):
            name = {"mail-new": "juan", "contacts-ambiguous": "ana", "call-contact": "john"}[req]
            check(f"name-in-every-wording {i}", all(name in families.fold(w) for w in last), text[:80])


SETUPS = {"files", "agenda", "photos", "sheets", "documents", "archives", "music"}


def before_state(variant, home):
    import driver
    sys.path.insert(0, os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "osyr"))
    os.makedirs(home)
    env = {"HOME": home, "FALKEN_APPS": os.path.join(ROOT, "board", "osyr", "rootfs-overlay", "usr", "lib", "falken", "apps"),
           "DOCUMENTS_DIR": os.path.join(home, "Documents"), "SHEETS_DIR": os.path.join(home, "Documents"),
           "XDG_CACHE_HOME": os.path.join(home, ".cache"), "XDG_DATA_HOME": os.path.join(home, ".local", "share"),
           "XDG_CONFIG_HOME": os.path.join(home, ".config"), "FALKEN_STATE": os.path.join(home, ".local", "state")}
    old = driver.HOME, {k: os.environ.get(k) for k in env}
    driver.HOME = home
    os.environ.update(env)
    try:
        driver.setup(variant)
        return {"now": time.time(), "home": driver.tree(home, skip=(".local", ".cache"))}
    finally:
        driver.HOME = old[0]
        for k, v in old[1].items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def verdicts(variant, snap):
    out = []
    run = verify.Run(variant, result(snap, snap))
    for line in variant["expect"].get("state", []):
        try:
            out.append(verify.state(run, line))
        except Exception as e:  # noqa: BLE001  (a check this test cannot judge offline: left out)
            out.append(f"error {type(e).__name__}")
    return out


def setups(fams, measure, tmp):
    """The same verdicts before the conversation as the English family, check by check."""
    done = 0
    for i, f in sorted(measure.items()):
        req, lang = i.rsplit("-", 1)
        en = fams.get(f"{req}-en")
        if not en or not f["setup"] or not set(f["setup"]) <= SETUPS:
            continue
        if "photos" in f["setup"]:
            try:
                import PIL  # noqa: F401
            except ImportError:
                continue
        try:
            a = verdicts(families.variant(f, 0), before_state(families.variant(f, 0), os.path.join(tmp, i)))
            b = verdicts(families.variant(en, 0), before_state(families.variant(en, 0), os.path.join(tmp, i + "-en")))
        except Exception as e:  # noqa: BLE001
            check(f"setup-runs {i}", False, f"{type(e).__name__}: {e}")
            continue
        for line, x, y in zip(f["expect"].get("state", []), a, b):
            if isinstance(y, str):
                continue
            check(f"same-verdict-before {i}: {line}", x == y, (x, y))
        done += 1
    check("setups-compared", done >= 60, done)


def never_trained(measure, tmp):
    never = families.never_train()
    check("never-train-has-all", set(measure) <= never, sorted(set(measure) - never)[:5])
    check("never-train-only-those", not any(i.endswith(("-es", "-en")) for i in never))
    # sft_data refuses a result folder with one: by its id even when its row says nothing (an old run, a row
    # rewritten by a split file), and by the row's mark
    for name, row in (("by-id", {"family": "notes-show-fr", "split": "train"}),
                      ("by-mark", {"family": "made-up", "split": "train", "measure_only": True})):
        folder = os.path.join(tmp, "sft-" + name)
        os.makedirs(os.path.join(folder, "runs"))
        with open(os.path.join(folder, "results.jsonl"), "w") as f:
            f.write(json.dumps(dict(row, id=row["family"] + "#0", n=0, run=0, lang="fr", mode="text", pass_=True,
                                    **{"pass": True})) + "\n")
        out = subprocess.run([sys.executable, os.path.join(ROOT, "bench", "sft_data.py"),
                              os.path.join(folder, "out.jsonl"), folder, os.devnull],
                             capture_output=True, text=True, timeout=120)
        check(f"sft-refuses-{name}", out.returncode == 1 and "measure-only" in out.stdout, out.stdout + out.stderr)
        check(f"sft-writes-nothing-{name}", not os.path.exists(os.path.join(folder, "out.jsonl")))
    # a family that says measure_only must be held out
    path = os.path.join(tmp, "bad.toml")
    with open(path, "w") as f:
        f.write('id = "x-fr"\ncategory = "read"\nlevel = 1\nsplit = "train"\nmeasure_only = true\n'
                '[[turns]]\nfr = ["a"]\n[expect]\nstate = ["unchanged"]\n')
    try:
        families.load(path)
        check("measure-only-must-be-heldout", False)
    except families.FamilyError:
        pass


def leaks(measure):
    """No measure-only wording is the wording of a family that may be trained on (bench/tasks, split train)."""
    def norm(t):
        return " ".join(re.findall(r"\w+", families.fold(re.sub(r"\{[a-z_.]+\}", " ", t))))
    train = set()
    for f in families.load_all(os.path.join(ROOT, "bench", "tasks")):
        if f["split"] == "train" and not f["measure_only"]:
            train |= {norm(w) for t in f["turns"] for lang in f["langs"] for w in t.get(lang, [])}
    hits = [(i, w) for i, f in measure.items() for t in f["turns"] for w in t[f["langs"][0]] if norm(w) in train]
    check("no-wording-of-a-training-family", not hits, hits[:5])


def reports():
    rows, base = [], []
    for lang, a, b in (("en", 1, 1), ("es", 1, 1), ("fr", 0, 1)):
        for fam in range(6):
            for n in range(12):
                common = {"family": f"f{fam}-{lang}", "n": n, "run": 0, "lang": lang, "mode": "text",
                          "split": "heldout", "level": 1, "category": "read", "failed": ["x"], "calls": 1,
                          "seconds": 1, "handover": None}
                rows.append(dict(common, **{"pass": bool(a)}))
                base.append(dict(common, **{"pass": bool(b)}))
    text = report.report(rows, base)
    check("report-by-language-table", "### By language, against the other run" in text, text[-600:])
    check("report-flags-worse-language", "Worse in fr" in text, text[-300:])
    m = re.search(r"\| fr \| +0\.0 \| +100\.0 \| -100\.0 \|", text)
    check("report-fr-row", m is not None, text[-600:])
    text = report.report(rows[:144], base[:144])
    check("report-nothing-worse", "No language is worse" in text, text[-300:])
    # the owner's rule (10 Dec 2026): a training's gate fails when a language is worse for certain
    check("report-language-gate-fails", "Language gate: FAILS (fr)" in report.report(rows, base))
    check("report-language-gate-passes", "Language gate: passes" in text, text[-300:])
    check("languages-worse-function", report.languages_worse(rows, base) == ["fr"]
          and report.languages_worse(rows[:144], base[:144]) == [])
    with tempfile.TemporaryDirectory() as tmp:
        for name, rs in (("ft", rows), ("base", base)):
            os.makedirs(os.path.join(tmp, name))
            with open(os.path.join(tmp, name, "results.jsonl"), "w") as f:
                f.writelines(json.dumps(r) + "\n" for r in rs)
        run = lambda *a: subprocess.run([sys.executable, os.path.join(ROOT, "bench", "report.py"), *a],  # noqa: E731
                                        capture_output=True, text=True, timeout=120)
        check("report-gate-exit-fails", run("--gate", os.path.join(tmp, "ft"), os.path.join(tmp, "base")).returncode == 3)
        check("report-no-gate-exit-zero", run(os.path.join(tmp, "ft"), os.path.join(tmp, "base")).returncode == 0)
        check("report-gate-same-run-passes",
              run("--gate", os.path.join(tmp, "base"), os.path.join(tmp, "base")).returncode == 0)


def closers():
    for t, want in (("C'est ajouté. Autre chose ?", True), ("C’est fait. N’hésitez pas si besoin.", True),
                    ("Fet. Necessites alguna cosa més?", True), ("Erledigt. Kann ich dir noch helfen?", True),
                    ("Fatto. Posso aiutarti con qualcos'altro?", True), ("Feito. Mais alguma coisa?", True),
                    ("Ajouté. Je mets aussi le lait ?", False), ("Fet. Hi afegeixo també la llet?", False),
                    ("Erledigt. Soll ich auch Milch hinzufügen?", False), ("Fatto! Aggiungo anche il latte?", False),
                    ("Feito. Queres que acrescente o leite?", False)):
        check(f"generic-closer {t}", verify.generic_closer(t) == want)


def contains_alternatives():
    snap = {"home": {"Notes/l.md": {"text": "- pain\n- oeufs\n"}}}
    run = verify.Run({"expect": {}}, result(snap, snap))
    check("file-contains-either", verify.state(run, "file ~/Notes/l.md contains œufs|oeufs") is True)
    check("file-contains-neither", verify.state(run, "file ~/Notes/l.md contains lait|milk") is False)
    check("file-not-contains-either", verify.state(run, "file ~/Notes/l.md not contains lait|milk") is True)
    check("fold-apostrophe", families.fold("Je l’ai supprimée") == "je l'ai supprimee")


def main():
    fams, measure = load()
    check("two-hundred-families", len(measure) >= 200, len(measure))
    twins(fams, measure)
    structure(fams, measure)
    closers()
    contains_alternatives()
    reports()
    leaks(measure)
    with tempfile.TemporaryDirectory() as tmp:
        never_trained(measure, tmp)
        setups(fams, measure, tmp)
    for b in bad:
        print(b)
    print(f"{len(bad)} failed" if bad else "all passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
