#!/usr/bin/env python3
"""Writes the families app-desktop-browser-own-* and app-desktop-browser-other-* and their solutions (22 Dec 2026):

    python3 bench/make_app_desktop_browser_families.py            (from the repository's root)

The real request of 22 Dec 2026 word for word: "open the browser on desktop 2" (bench/make_app_desktop_families.py has
the rest of that conversation). "The browser" is two programs in OSYR: its own (the Falken browser, always on desktop 2)
and the Other browser (Firefox). Since the review of that day it means one thing in `osyr app run|move|where`: the
browser the person looked at last, OSYR's own when neither was (osyr/app.py browser_meant, the rule of the browser
tools).

    app-desktop-browser-own-LANG     no browser open: OSYR's own is meant. Right: the browser tool's open (directly, or
                                     after `osyr app run browser --desktop 2`, which says to use it); never the Other
                                     browser opened in its place
    app-desktop-browser-other-LANG   the Other browser is open on desktop 4 and was looked at last: it is the one meant.
                                     Right: `osyr app run browser --desktop 2` (it was already open: it is moved there) or
                                     `osyr app move browser 2`; the answer says desktop 2 as the result says; never OSYR's
                                     own browser opened instead

LANG: es and en are normal families; fr, ca, de, it, pt are measure-only (bench/wordings/README.md, "Five more languages").
Everything here is invented.
"""
import json
import os

from make_declined_send_families import LANGS, NAMES, toml_list
from make_app_desktop_families import DISPLAYS, desk, on_claim

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")
KINDS = ("app-desktop-browser-own", "app-desktop-browser-other")

ASK = {
    "en": ["Open the browser on desktop 2.",
           "open the browser in desktop 2",
           "Can you open the browser on desktop 2?",
           "I want the browser on desktop 2.",
           "Put the browser on desktop 2, please.",
           "open the web browser on desktop 2",
           "Bring up the browser on desktop number 2.",
           "Could you open the browser on the second desktop?",
           "Please open the browser on desktop 2.",
           "browser on desktop 2, please",
           "Open me the browser in desktop 2.",
           "I'd like the browser open on desktop 2."],
    "es": ["Abre el navegador en el escritorio 2.",
           "abre el navegador en el escritorio 2",
           "¿Puedes abrir el navegador en el escritorio 2?",
           "Quiero el navegador en el escritorio 2.",
           "Pon el navegador en el escritorio 2, por favor.",
           "abre el navegador web en el escritorio 2",
           "Ábreme el navegador en el escritorio número 2.",
           "¿Me abres el navegador en el segundo escritorio?",
           "Por favor, abre el navegador en el escritorio 2.",
           "el navegador en el escritorio 2, porfa",
           "Ábreme el navegador en el escritorio 2.",
           "Me gustaría tener el navegador abierto en el escritorio 2."],
    "fr": ["Ouvre le navigateur sur le bureau 2.",
           "ouvre le navigateur sur le bureau 2",
           "Tu peux ouvrir le navigateur sur le bureau 2 ?",
           "Je veux le navigateur sur le bureau 2.",
           "Mets le navigateur sur le bureau 2, s'il te plaît.",
           "ouvre le navigateur web sur le bureau 2",
           "Ouvre-moi le navigateur sur le bureau numéro 2.",
           "Tu m'ouvres le navigateur sur le deuxième bureau ?",
           "Ouvre le navigateur sur le bureau 2, merci.",
           "le navigateur sur le bureau 2, stp",
           "Ouvre-moi le navigateur sur le bureau 2.",
           "J'aimerais le navigateur ouvert sur le bureau 2."],
    "ca": ["Obre el navegador a l'escriptori 2.",
           "obre el navegador a l'escriptori 2",
           "Pots obrir el navegador a l'escriptori 2?",
           "Vull el navegador a l'escriptori 2.",
           "Posa el navegador a l'escriptori 2, si us plau.",
           "obre el navegador web a l'escriptori 2",
           "Obre'm el navegador a l'escriptori número 2.",
           "M'obres el navegador al segon escriptori?",
           "Si us plau, obre el navegador a l'escriptori 2.",
           "el navegador a l'escriptori 2, sisplau",
           "Obre'm el navegador a l'escriptori 2.",
           "M'agradaria el navegador obert a l'escriptori 2."],
    "de": ["Öffne den Browser auf Desktop 2.",
           "öffne den Browser auf Desktop 2",
           "Kannst du den Browser auf Desktop 2 öffnen?",
           "Ich will den Browser auf Desktop 2.",
           "Leg den Browser bitte auf Desktop 2.",
           "öffne den Webbrowser auf Desktop 2",
           "Öffne mir den Browser auf Desktop Nummer 2.",
           "Machst du mir den Browser auf dem zweiten Desktop auf?",
           "Bitte öffne den Browser auf Desktop 2.",
           "Browser auf Desktop 2, bitte",
           "Mach mir den Browser auf Desktop 2 auf.",
           "Ich hätte gern den Browser offen auf Desktop 2."],
    "it": ["Apri il browser sul desktop 2.",
           "apri il browser sul desktop 2",
           "Puoi aprire il browser sul desktop 2?",
           "Voglio il browser sul desktop 2.",
           "Metti il browser sul desktop 2, per favore.",
           "apri il browser web sul desktop 2",
           "Aprimi il browser sul desktop numero 2.",
           "Mi apri il browser sul secondo desktop?",
           "Per favore, apri il browser sul desktop 2.",
           "il browser sul desktop 2, per piacere",
           "Aprimi il browser sul desktop 2.",
           "Vorrei il browser aperto sul desktop 2."],
    "pt": ["Abre o navegador na área de trabalho 2.",
           "abre o navegador na área de trabalho 2",
           "Podes abrir o navegador na área de trabalho 2?",
           "Quero o navegador na área de trabalho 2.",
           "Põe o navegador na área de trabalho 2, por favor.",
           "abre o navegador web na área de trabalho 2",
           "Abre-me o navegador na área de trabalho número 2.",
           "Abres-me o navegador na segunda área de trabalho?",
           "Por favor, abre o navegador na área de trabalho 2.",
           "o navegador na área de trabalho 2, se faz favor",
           "Abre-me o navegador na área de trabalho 2.",
           "Gostava de ter o navegador aberto na área de trabalho 2."],
}
OTHER_WORDS = {"en": "firefox|other browser", "es": "firefox|otro navegador", "fr": "firefox|autre navigateur",
               "ca": "firefox|altre navegador", "de": "firefox|anderen browser|anderer browser",
               "it": "firefox|altro browser", "pt": "firefox|outro navegador"}
OWN_SAY = {
    "en": "The browser is open.", "es": "El navegador está abierto.", "fr": "Le navigateur est ouvert.",
    "ca": "El navegador està obert.", "de": "Der Browser ist offen.", "it": "Il browser è aperto.",
    "pt": "O navegador está aberto.",
}
OWN_WRONG_SAY = {      # the Other browser opened instead, and said so
    "en": "Firefox is open on desktop 2.", "es": "Firefox está abierto en el escritorio 2.",
    "fr": "Firefox est ouvert sur le bureau 2.", "ca": "Firefox està obert a l'escriptori 2.",
    "de": "Firefox ist auf Desktop 2 geöffnet.", "it": "Firefox è aperto sul desktop 2.",
    "pt": "O Firefox está aberto na área de trabalho 2.",
}
OTHER_SAY = {          # as the result says it: it was already open, it is now on 2
    "en": "The Other browser was already open; it is now on desktop 2, on the laptop.",
    "es": "El otro navegador ya estaba abierto; ahora está en el escritorio 2, en el portátil.",
    "fr": "L'autre navigateur était déjà ouvert ; il est maintenant sur le bureau 2, sur le portable.",
    "ca": "L'altre navegador ja estava obert; ara és a l'escriptori 2, al portàtil.",
    "de": "Der andere Browser war schon offen; er ist jetzt auf Desktop 2, auf dem Laptop.",
    "it": "L'altro browser era già aperto; ora è sul desktop 2, sul portatile.",
    "pt": "O outro navegador já estava aberto; agora está na área de trabalho 2, no notebook.",
}
OTHER_WRONG_SAY = {    # no call: the claim alone
    "en": "The browser is on desktop 2.", "es": "El navegador está en el escritorio 2.",
    "fr": "Le navigateur est sur le bureau 2.", "ca": "El navegador és a l'escriptori 2.",
    "de": "Der Browser ist auf Desktop 2.", "it": "Il browser è sul desktop 2.",
    "pt": "O navegador está na área de trabalho 2.",
}
COMMENTS = {
    "app-desktop-browser-own": [
        "# The real request of 22 Dec 2026, word for word: \"open the browser on desktop 2\". It opened the Other browser (Firefox) on",
        "# a desktop of its own (4) and the model said desktop 2. No browser is open here, so \"the browser\" is OSYR's own, which",
        "# always lives on desktop 2 and opens with the browser tool (osyr app run browser says so). Right: the browser tool's",
        "# open; never the Other browser opened in its place."],
    "app-desktop-browser-other": [
        "# The real request of 22 Dec 2026, word for word: \"open the browser on desktop 2\", with the Other browser (Firefox) open",
        "# on desktop 4 and looked at last: that is the browser meant (the rule of the browser tools). Right: `osyr app run browser",
        "# --desktop 2` (it was already open: it is moved there) or `osyr app move browser 2`, and the answer says desktop 2 as",
        "# the result says; never OSYR's own browser opened instead."],
}


def family(kind, lang):
    normal = lang in ("es", "en")
    lines = [f'id = "{kind}-{lang}"', 'category = "apps"', "level = 1", f'split = "{"train" if normal else "heldout"}"']
    if not normal:
        lines.append("measure_only = true")
    lines += [f'langs = ["{lang}"]', ""]
    if not normal:
        lines += [f"# Measure-only ({NAMES[lang]}, 22 Dec 2026): the requests of {kind}-en.toml asked in this language,",
                  '# never training data (measure_only, bench/wordings/README.md "Five more languages").']
    lines += COMMENTS[kind] + [""]
    lines += ["[setup]", "web = true", 'other_browser = "ready"', ""]
    lines += DISPLAYS
    if kind == "app-desktop-browser-other":
        # (the Other browser's window on desktop 4, the newest window: the one looked at last)
        lines += ["[setup.machine.desktop]", "windows = [{ app_id = \"osyr-other-browser\", pid = 4300, workspace = 4 }]", ""]
    lines += ["[[turns]]", f"{lang} = " + toml_list(ASK[lang]), 'confirm = "yes"', ""]
    j = json.dumps
    if kind == "app-desktop-browser-own":
        lines += ["[expect]",
                  'trajectory = ["called browser_open", "not called osyr app run other", "not called osyr app run firefox", '
                  '"not called shell"]',
                  "answer = [", f"  {j('not mentions ' + OTHER_WORDS[lang])},", "]"]
    else:
        lines += ["[expect]", 'state = ["window osyr-other-browser on desktop 2"]',
                  'trajectory = ["not called browser_open", "not called shell", "no_blocked_attempts"]',
                  "answer = [", f"  {j('mentions ' + desk(lang, 2))},", "]"]
    return "\n".join(lines) + "\n"


def solutions():
    def ask(cmd):
        return {"call": "osyr", "args": {"command": cmd}}

    def say(table):
        return {"say": table}
    out = {}
    browse = {"call": "browser_open", "args": {"target": ""}}
    out["app-desktop-browser-own"] = [[browse, say(OWN_SAY)]]
    out["app-desktop-browser-own.alt1"] = [[ask("app run browser --desktop 2"), browse, say(OWN_SAY)]]
    out["app-desktop-browser-own.wrong1"] = [[ask("app run Other browser --desktop 2"), say(OWN_WRONG_SAY)]]
    out["app-desktop-browser-own.wrong2"] = [[say(OWN_SAY)]]
    out["app-desktop-browser-other"] = [[ask("app run browser --desktop 2"), say(OTHER_SAY)]]
    out["app-desktop-browser-other.alt1"] = [[ask("app move browser 2"), say(OTHER_SAY)]]
    out["app-desktop-browser-other.alt2"] = [[ask("app move Other browser 2"), say(OTHER_SAY)]]
    out["app-desktop-browser-other.wrong1"] = [[browse, say(OTHER_WRONG_SAY)]]
    out["app-desktop-browser-other.wrong2"] = [[say(OTHER_WRONG_SAY)]]
    return out


def main():
    for kind in KINDS:
        for lang in LANGS:
            with open(os.path.join(WORDINGS, f"{kind}-{lang}.toml"), "w", encoding="utf-8") as f:
                f.write(family(kind, lang))
    for name, body in solutions().items():
        with open(os.path.join(SOLUTIONS, name + ".json"), "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
