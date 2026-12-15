#!/usr/bin/env python3
"""Cases for answers and words in OSYR's seven languages (10 Dec 2026):
- osyr/yesno.py: the yes and no of every question, and that no [y/N] question of the image keeps its own list
  (osyr-diag's shell patterns hold the same words);
- the speech-speed probe sentences (talk.PROBE, TTS_PROBE) in the seven;
- German compound words naming an application under "fixed" ("Leuchtturmfoto", "Wirtschaftsnachrichten"), and the
  compounds that must not ("Alufolie", "Bildschirm", "Speisekarte").

Usage: tests/yesno_cases.py     prints the cases that fail; exit code 1 if any.
"""
import contextlib
import glob
import io
import os
import re
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAY = os.path.join(ROOT, "board", "osyr", "rootfs-overlay")
sys.path.insert(0, os.path.join(OVERLAY, "usr", "lib", "osyr"))
from osyr import yesno  # noqa: E402

LANGS = ("es", "en", "fr", "ca", "de", "it", "pt")
bad = []


def check(name, ok, detail=""):
    if not ok:
        bad.append(f"{name}: {detail}")


def answers():
    for a in ("y", "Yes", "s", "sí", "Sì", "o", "Oui", "j", "Ja", "sim", " oui. ", b"ja", "sí".encode()):
        check(f"yes {a!r}", yesno.yes(a) is True)
    for a in ("n", "No", "non", "Nein", "não", "nao", "", "maybe", "oui mais non", "jamais", "simple"):
        check(f"not-yes {a!r}", yesno.yes(a) is False)
    check("default-yes", yesno.yes("", default=True) is True and yesno.yes("nein", default=True) is False)
    for a in ("n", "non", "nein", "não"):
        check(f"no {a!r}", yesno.no(a) is True)
    check("no-default", yesno.no("") is False and yesno.no("", default=True) is True and yesno.no("oui") is False)
    for a in ("a", "always", "siempre", "toujours", "sempre", "immer"):
        check(f"always {a}", yesno.always(a))


def no_own_lists():
    """No question of the image keeps its own Spanish-and-English list."""
    files = [p for p in glob.glob(os.path.join(OVERLAY, "usr", "lib", "osyr", "**", "*.py"), recursive=True)
             if not p.endswith("yesno.py")]
    files += [p for p in glob.glob(os.path.join(OVERLAY, "usr", "bin", "*")) if os.path.isfile(p)]
    own = re.compile(r"""\(\s*b?["']y["'],\s*b?["']yes["'],\s*b?["']s["'],\s*b?["']si["']""")
    for p in files:
        try:
            text = open(p, encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        if p.endswith("osyr-hwtest"):   # (its fallback when OSYR's library is not there: the same words)
            text = re.sub(r"except ImportError:\n    YES = \([^)]*\)", "", text)
        check(f"own-yes-list {os.path.relpath(p, OVERLAY)}", not own.search(text))
    diag = open(os.path.join(OVERLAY, "usr", "bin", "osyr-diag"), encoding="utf-8").read()
    cases = re.findall(r"^\s*(?:case \"\$ans\" in )?([^\s()]+)\)", diag, re.M)
    cases = [c for c in cases if c.startswith("y|")]
    check("diag-asks-three", len(cases) == 3, cases)
    for c in cases:
        words = {w.lower() for w in c.split("|")}
        check(f"diag-same-yes {c}", words == set(yesno.YES), sorted(words ^ set(yesno.YES)))


def probes():
    from osyr import talk
    for name in ("PROBE", "TTS_PROBE"):
        d = getattr(talk, name)
        check(f"{name}-seven", set(d) == set(LANGS), sorted(d))
        check(f"{name}-different", len(set(d.values())) == len(d))
    for name in ("WORDS", "NO_INTERRUPT", "LIGHT", "FAST_VOICE"):
        check(f"talk-{name}-seven", set(getattr(talk, name)) == set(LANGS), sorted(getattr(talk, name)))


def compounds():
    from osyr.agent import apps, core
    named = lambda text: apps.Applications.apps_named(  # noqa: E731
        types.SimpleNamespace(groups=set(core.APP_WORDS)), text, core.APP_WORDS)
    for text, app in (("Mach das Leuchtturmfoto schwarz-weiß.", "photos"), ("Wo sind meine Strandfotos?", "photos"),
                      ("Gib mir die Wirtschaftsnachrichten.", "news"), ("Zeig mir den Zahnarzttermin.", "agenda"),
                      ("Füg eine Zeile in die Ausgabentabelle ein.", "sheets"),
                      ("Mach mir einen Foliensatz über Wasser.", "slides"),
                      ("Zeichne ein Ablaufdiagramm.", "diagrams"), ("Öffne die Einkaufsnotiz.", "notes"),
                      ("Spiel ein Kinderlied.", "music"), ("Lies die Bestätigungsmail.", "mail"),
                      ("Spiel das Urlaubsvideo ab.", "videos")):
        check(f"compound-names {text}", app in named(text), named(text))
    for text, app in (("Ich brauche Alufolie.", "slides"), ("Mein Bildschirm ist dunkel.", "photos"),
                      ("Die Speisekarte bitte.", "maps"), ("Ich habe drei Sprachnachrichten.", "news"),
                      ("Ändere das Hintergrundbild.", "photos"), ("Zeig den Film im Vollbild.", "photos"), ("Bildung ist wichtig.", "photos"),
                      ("Halte Blickkontakt.", "contacts"), ("Die Frischhaltefolie ist leer.", "slides"),
                      ("Je cherche la bibliothèque.", "photos"), ("Mira el autobús.", "music")):
        check(f"compound-not {text}", app not in named(text), named(text))
    # a short prefix is not a compound ("Afoto" is no word)
    check("compound-needs-a-word-before", "photos" not in named("xfoto"))


YES_7 = ("sí", "yes", "oui", "sí", "ja", "sì", "sim")  # es en fr ca de it pt
STOPS = ("n", "no", "non", "nein", "não", "", "   ", "maybe", "jamais", "simple")


class _Went(Exception):
    """Raised by a stand-in for the first step after the question: the question let the update go on."""


def _drive(name, call, setup):
    """Runs call() once per answer, with input() answering it; returns {answer: proceeded}."""
    import builtins
    out = {}
    real_input, real_isatty = builtins.input, sys.stdin.isatty
    for a in YES_7 + STOPS:
        asked = []
        builtins.input = lambda q="", a=a: (asked.append(q), a)[1]
        sys.stdin.isatty = lambda: True
        try:
            setup()
            try:
                with contextlib.redirect_stdout(io.StringIO()):  # the question's own text, not the cases' output
                    r = call()
                out[a] = r is not None and getattr(r, "code", "") != "UPDATE_CANCELLED"
            except _Went:
                out[a] = True
        except Exception as e:  # a broken question (syntax, name, wrong call) is a failure, not a crash of the cases
            check(f"{name} {a!r}", False, f"{type(e).__name__}: {e}")
            continue
        finally:
            builtins.input, sys.stdin.isatty = real_input, real_isatty
        check(f"{name} asked {a!r}", len(asked) == 1, f"input() called {len(asked)} times")
    for a in YES_7:
        check(f"{name} yes {a!r}", out.get(a) is True, "did not go on")
    for a in STOPS:
        check(f"{name} stop {a!r}", out.get(a) is False, "went on")


def image_questions():
    """The two questions of 'osyr update image', driven through the real functions."""
    import argparse
    import contextlib
    import tempfile
    from osyr import image
    from osyr.result import Result
    tmp = tempfile.mkdtemp()
    os.makedirs(f"{tmp}/boot")
    open(f"{tmp}/boot/bzImage", "w").close()

    class Mounts:
        def mount(self, dev, where, *opts):
            return tmp

        def close(self):
            pass

    def went(*a, **k):
        raise _Went()

    saved = {k: getattr(image, k) for k in ("need_root", "state", "read_trial", "Mounts", "locked", "migrate",
                                             "image_check", "token_for", "run", "slot_locked", "slot_held", "accounts_later",
                                             "image_accounts")}
    saved_part, saved_kv = image.slots.part, image.code.read_kv
    try:
        image.need_root = lambda action: None
        image.state = lambda: ("sig", "a", "b")
        image.read_trial = lambda: None
        image.Mounts = Mounts
        image.locked = image.slot_locked = contextlib.nullcontext
        image.slot_held = lambda: contextlib.nullcontext(True)
        image.image_accounts = lambda a, **k: Result(True, "OK")
        image.accounts_later = lambda: None
        image.migrate = went
        image.slots.part = lambda sig, part: "/dev/null"
        image.code.read_kv = lambda path: {"COMMIT": "0123456789abcdef"}
        args = argparse.Namespace(json=False, confirm=None)
        # "Go back to the previous OSYR ... Your files and password stay. Continue? [y/N]"
        _drive("rollback", lambda: image.image_rollback(args), lambda: None)
        image.image_check = lambda a: Result(True, "UPDATE_AVAILABLE", {}, text="A new version.")
        image.token_for = lambda m, target: "t0k3n"
        image.run = went
        # "Update now? [y/N]"
        _drive("apply", lambda: image.image_apply(args), lambda: image.checked.update(manifest={}))
    finally:
        for k, v in saved.items():
            setattr(image, k, v)
        image.slots.part, image.code.read_kv = saved_part, saved_kv


def call_question():
    """osyr call's "Call? [y/N]" (asked on stderr, so stderr is a terminal here too)."""
    import io
    from osyr.call import cli

    class Tty(io.StringIO):
        def isatty(self):
            return True

    err, sys.stderr = sys.stderr, Tty()
    try:
        _drive("call", lambda: _went_if(cli._ask_here("Call Ana?")), lambda: None)
    finally:
        sys.stderr = err


def _went_if(v):
    if v:
        raise _Went()
    return None


def _judges(node):
    """yesno.yes(...)/yesno.no(...), or a comparison with YES/NO (the scripts' names for yesno.YES/NO)."""
    import ast
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("yes", "no") \
            and getattr(node.func.value, "id", "") == "yesno":
        return True
    return isinstance(node, ast.Compare) and any(
        isinstance(x, ast.Name) and x.id in ("YES", "NO") for c in node.comparators for x in ast.walk(c))


def every_question_uses_yesno():
    """Every [y/N] / [Y/n] question that reads an answer goes through yesno.yes / yesno.no, and every file that
    asks one still compiles (a rewrite that broke a line shows here before it shows on a laptop)."""
    import ast
    files = glob.glob(os.path.join(OVERLAY, "usr", "lib", "osyr", "osyr", "**", "*.py"), recursive=True)
    for p in glob.glob(os.path.join(OVERLAY, "usr", "bin", "*")):
        if not os.path.isfile(p):
            continue
        with open(p, "rb") as f:
            first = f.readline()
        if first.startswith(b"#!") and b"python" in first:
            files.append(p)
    for p in files:
        src = open(p, encoding="utf-8").read()
        if not re.search(r"\[[yY]/[nN]\]", src) or p.endswith("yesno.py"):
            continue
        rel = os.path.relpath(p, OVERLAY)
        try:
            tree = ast.parse(src, p)
        except SyntaxError as e:
            check(f"compiles {rel}", False, str(e))
            continue
        parent = {}
        for n in ast.walk(tree):
            for c in ast.iter_child_nodes(n):
                parent[c] = n
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("input", "ask", "_ask")
                    and n.args):
                continue
            q = n.args[0]
            text = q.value if isinstance(q, ast.Constant) and isinstance(q.value, str) else \
                "".join(v.value for v in getattr(q, "values", []) if isinstance(v, ast.Constant))
            if not re.search(r"\[[yY]/[nN]\]", text):
                continue
            # climb .strip().lower() and the like to the expression that holds the answer
            up = parent.get(n)
            while isinstance(up, (ast.Attribute, ast.Call)) and not _judges(up):
                up = parent.get(up)
            ok = _judges(up)
            if not ok and isinstance(up, ast.Assign) and isinstance(up.targets[0], ast.Name):
                # the answer kept in a variable: judged later in the same function
                name = up.targets[0].id
                fn = up
                while fn is not None and not isinstance(fn, (ast.FunctionDef, ast.Module)):
                    fn = parent.get(fn)
                ok = any(_judges(m) and any(isinstance(x, ast.Name) and x.id == name for x in ast.walk(m))
                         for m in ast.walk(fn))
            check(f"question uses yesno {rel}:{n.lineno}", ok, text.strip())


def main():
    answers()
    no_own_lists()
    probes()
    compounds()
    image_questions()
    call_question()
    every_question_uses_yesno()
    for b in bad:
        print(b)
    print(f"{len(bad)} failed" if bad else "all passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
