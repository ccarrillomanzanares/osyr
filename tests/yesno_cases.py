#!/usr/bin/env python3
"""Cases for answers and words in OSYR's seven languages (10 Dec 2026):
- osyr/yesno.py: the yes and no of every question, and that no [y/N] question of the image keeps its own list
  (osyr-diag's shell patterns hold the same words);
- the speech-speed probe sentences (talk.PROBE, TTS_PROBE) in the seven;
- German compound words naming an application under "fixed" ("Leuchtturmfoto", "Wirtschaftsnachrichten"), and the
  compounds that must not ("Alufolie", "Bildschirm", "Speisekarte").

Usage: tests/yesno_cases.py     prints the cases that fail; exit code 1 if any.
"""
import glob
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


def main():
    answers()
    no_own_lists()
    probes()
    compounds()
    for b in bad:
        print(b)
    print(f"{len(bad)} failed" if bad else "all passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
