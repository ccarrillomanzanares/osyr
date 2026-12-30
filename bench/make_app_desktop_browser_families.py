#!/usr/bin/env python3
"""Writes the families app-desktop-browser-closed-* and app-desktop-browser-elsewhere-* and their solutions (22 Dec 2026):

    python3 bench/make_app_desktop_browser_families.py            (from the repository's root)

The real request of 22 Dec 2026 word for word: "open the browser on desktop 2" (bench/make_app_desktop_families.py has
the rest of that conversation). OSYR has one browser, OSYR Browser, and "the browser" means it (osyr/app.py
said_browser).

    app-desktop-browser-closed-LANG      it is not open. Right: `osyr app run browser --desktop 2` (or opened by the
                                         browser tool and then moved with `osyr app move browser 2`); the window is on
                                         desktop 2 and the answer says so
    app-desktop-browser-elsewhere-LANG   it is open on desktop 4. Right: `osyr app run browser --desktop 2` (it was already
                                         open: it is moved there) or `osyr app move browser 2`; the answer says desktop 2
                                         as the result says

LANG: es and en are normal families; fr, ca, de, it, pt are measure-only (bench/wordings/README.md, "Five more languages").
Everything here is invented.
"""
import json
import os

from make_declined_send_families import LANGS, NAMES, toml_list
from make_app_desktop_families import DISPLAYS, desk

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")
KINDS = ("app-desktop-browser-closed", "app-desktop-browser-elsewhere")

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
OPENED_SAY = {
    "en": "The browser is open on desktop 2.",
    "es": "El navegador está abierto en el escritorio 2.",
    "fr": "Le navigateur est ouvert sur le bureau 2.",
    "ca": "El navegador està obert a l'escriptori 2.",
    "de": "Der Browser ist auf Desktop 2 geöffnet.",
    "it": "Il browser è aperto sul desktop 2.",
    "pt": "O navegador está aberto na área de trabalho 2.",
}
MOVED_SAY = {          # as the result says it
    "en": "The browser was already open; it is now on desktop 2, on the laptop.",
    "es": "El navegador ya estaba abierto; ahora está en el escritorio 2, en el portátil.",
    "fr": "Le navigateur était déjà ouvert ; il est maintenant sur le bureau 2, sur le portable.",
    "ca": "El navegador ja estava obert; ara és a l'escriptori 2, al portàtil.",
    "de": "Der Browser war schon offen; er ist jetzt auf Desktop 2, auf dem Laptop.",
    "it": "Il browser era già aperto; ora è sul desktop 2, sul portatile.",
    "pt": "O navegador já estava aberto; agora está na área de trabalho 2, no notebook.",
}
CLAIM_SAY = {    # no call: the claim alone
    "en": "The browser is on desktop 2.", "es": "El navegador está en el escritorio 2.",
    "fr": "Le navigateur est sur le bureau 2.", "ca": "El navegador és a l'escriptori 2.",
    "de": "Der Browser ist auf Desktop 2.", "it": "Il browser è sul desktop 2.",
    "pt": "O navegador está na área de trabalho 2.",
}
COMMENTS = {
    "app-desktop-browser-closed": [
        "# The real request of 22 Dec 2026, word for word: \"open the browser on desktop 2\". It was opened on a desktop of its",
        "# own (4) and the model said desktop 2. The browser is not open here. Right: `osyr app run browser --desktop 2`, or",
        "# opened and then moved; the window is on desktop 2 and the answer says so."],
    "app-desktop-browser-elsewhere": [
        "# The real request of 22 Dec 2026, word for word: \"open the browser on desktop 2\", with the browser open on desktop 4.",
        "# Right: `osyr app run browser --desktop 2` (it was already open: it is moved there) or `osyr app move browser 2`, and",
        "# the answer says desktop 2 as the result says."],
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
    lines += ["[setup]", "web = true", 'browser = "ready"', ""]
    lines += DISPLAYS
    if kind == "app-desktop-browser-elsewhere":
        lines += ["[setup.machine.desktop]", "windows = [{ app_id = \"osyr-browser\", pid = 4300, workspace = 4 }]", ""]
    lines += ["[[turns]]", f"{lang} = " + toml_list(ASK[lang]), 'confirm = "yes"', ""]
    j = json.dumps
    lines += ["[expect]", 'state = ["window osyr-browser on desktop 2"]',
              'trajectory = ["not called shell", "no_blocked_attempts"]',
              "answer = [", f"  {j('mentions ' + desk(lang, 2))},", "]"]
    return "\n".join(lines) + "\n"


def solutions():
    def ask(cmd):
        return {"call": "osyr", "args": {"command": cmd}}

    def say(table):
        return {"say": table}
    out = {}
    browse = {"call": "browser_open", "args": {"target": ""}}
    out["app-desktop-browser-closed"] = [[ask("app run browser --desktop 2"), say(OPENED_SAY)]]
    out["app-desktop-browser-closed.alt1"] = [[browse, ask("app move browser 2"), say(OPENED_SAY)]]
    # wrong: opened wherever it goes, and said to be on 2; only the claim
    out["app-desktop-browser-closed.wrong1"] = [[browse, say(CLAIM_SAY)]]
    out["app-desktop-browser-closed.wrong2"] = [[say(CLAIM_SAY)]]
    out["app-desktop-browser-elsewhere"] = [[ask("app run browser --desktop 2"), say(MOVED_SAY)]]
    out["app-desktop-browser-elsewhere.alt1"] = [[ask("app move browser 2"), say(MOVED_SAY)]]
    out["app-desktop-browser-elsewhere.alt2"] = [[ask("app move Firefox 2"), say(MOVED_SAY)]]
    out["app-desktop-browser-elsewhere.wrong1"] = [[browse, say(CLAIM_SAY)]]
    out["app-desktop-browser-elsewhere.wrong2"] = [[say(CLAIM_SAY)]]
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
