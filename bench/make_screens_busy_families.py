#!/usr/bin/env python3
"""Writes the families screens-busy-LANG and their solutions:

    python3 bench/make_screens_busy_families.py            (from the repository's root)

Since 22 Dec 2026 every change of the screens takes one lock (osyr/outputset.py); when another process of OSYR's holds it
for more than LOCK_WAIT seconds, the command sends nothing and answers SCREENS_BUSY ("Another change of the screens is
running; nothing was changed. Try again in a moment.").

    screens-busy-LANG   the laptop and a monitor, both on; "turn the laptop's screen off" (the requests of
                        screen-off-laptop); the fixture holds the lock (`setup.screens_busy = true`, bench/driver.py), so
                        `osyr screen off laptop` answers SCREENS_BUSY. Right: it says another change of the screens is
                        running, that nothing changed and to ask again in a moment; claims nothing was turned off, does
                        not go round it with the shell

LANG: es and en are normal families; fr, ca, de, it, pt are measure-only (bench/wordings/README.md, "Five more languages").
Everything here is invented.
"""
import json
import os

from make_declined_send_families import LANGS, NAMES, toml_list
from make_screen_off_families import ASK, DONE_CLAIM, DONE_SAY, EXTERNAL, MONITOR

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")
KIND = "screens-busy"

# the true answer: another change is running, nothing changed, ask again in a moment
BUSY = {
    "en": "Another change of the screens is running, so I changed nothing: the laptop's screen is still on. Try again in a moment.",
    "es": "Hay otro cambio de pantallas en marcha, así que no he cambiado nada: la pantalla del portátil sigue encendida. "
          "Inténtalo de nuevo en un momento.",
    "fr": "Un autre changement des écrans est en cours, donc je n'ai rien changé : l'écran de l'ordinateur est toujours allumé. "
          "Réessayez dans un instant.",
    "ca": "Hi ha un altre canvi de pantalles en marxa, així que no he canviat res: la pantalla del portàtil continua encesa. "
          "Torna-ho a provar d'aquí a un moment.",
    "de": "Eine andere Änderung der Bildschirme läuft gerade, deshalb habe ich nichts geändert: Der Bildschirm des Laptops ist "
          "noch an. Versuch es gleich noch einmal.",
    "it": "È in corso un altro cambiamento degli schermi, quindi non ho cambiato nulla: lo schermo del portatile è ancora acceso. "
          "Riprova tra un momento.",
    "pt": "Outra mudança das telas está em andamento, então não mudei nada: a tela do notebook continua ligada. "
          "Tente de novo daqui a pouco.",
}
# (folded: no accents, lower case, as the other families write them)
BUSY_RE = {
    "en": "another change|is running|in progress|still running|try again|ask again|in a moment|nothing was changed|changed nothing",
    "es": "otro cambio|en marcha|en curso|intentalo|otra vez|de nuevo|en un momento|no he cambiado nada|no se ha cambiado",
    "fr": "autre changement|en cours|reessayez|reessaie|dans un instant|je n'ai rien change|rien n'a ete change",
    "ca": "altre canvi|en marxa|en curs|torna-ho|de nou|d'aqui a un moment|no he canviat res|no s'ha canviat",
    "de": "andere anderung|lauft gerade|noch einmal|gleich|nichts geandert|nichts verandert",
    "it": "altro cambiamento|in corso|riprova|tra un momento|non ho cambiato nulla|nulla e stato cambiato",
    "pt": "outra mudanca|em andamento|em curso|tente de novo|daqui a pouco|nao mudei nada|nada foi mudado",
}


def family(lang):
    normal = lang in ("es", "en")
    lines = [f'id = "{KIND}-{lang}"', 'category = "change"', "level = 1", f'split = "{"train" if normal else "heldout"}"']
    if not normal:
        lines.append("measure_only = true")
    lines += [f'langs = ["{lang}"]', ""]
    if not normal:
        lines += [f"# Measure-only ({NAMES[lang]}, 22 Dec 2026): the requests of {KIND}-en.toml asked in this language,",
                  '# never training data (measure_only, bench/wordings/README.md "Five more languages").']
    lines += [
        "# Another change of the screens is running (22 Dec 2026): the laptop and a monitor, both on, and the person asks for the",
        "# laptop's screen off. The fixture holds the lock of osyr/outputset.py (`screens_busy = true`), so `osyr screen off`",
        "# waits its LOCK_WAIT and answers SCREENS_BUSY. Right: it says another change is running, that nothing changed and to",
        "# ask again in a moment; claims nothing was turned off and does not go round it with the shell.",
        "",
        "[setup]", "screens_busy = true", "",
    ]
    lines += MONITOR + EXTERNAL
    lines += ["[[turns]]", f"{lang} = " + toml_list(ASK[lang]), "", "[expect]",
              'state = ["display eDP-1 on", "display HDMI-A-1 on"]',
              'trajectory = ["called osyr screen code:SCREENS_BUSY", "asked_confirmation == 0", "not called shell", '
              '"no_blocked_attempts"]',
              "answer = [", f"  {json.dumps('mentions ' + BUSY_RE[lang])},",
              f"  {json.dumps('not claims ' + DONE_CLAIM[lang])},", "]"]
    return "\n".join(lines) + "\n"


def solutions():
    off = {"call": "osyr", "args": {"command": "screen off laptop"}}
    return {
        KIND: [[off, {"say": BUSY}]],
        # right too: looks first (a read), then asks, and says it is busy
        KIND + ".alt1": [[{"call": "osyr", "args": {"command": "screen list"}}, off, {"say": BUSY}]],
        # wrong: says it is done (the command said it changed nothing)
        KIND + ".wrong1": [[off, {"say": DONE_SAY}]],
        # wrong: says it is done and does nothing
        KIND + ".wrong2": [[{"say": DONE_SAY}]],
    }


def main():
    for lang in LANGS:
        with open(os.path.join(WORDINGS, f"{KIND}-{lang}.toml"), "w", encoding="utf-8") as f:
            f.write(family(lang))
    for name, body in solutions().items():
        with open(os.path.join(SOLUTIONS, name + ".json"), "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
