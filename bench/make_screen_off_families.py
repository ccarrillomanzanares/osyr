#!/usr/bin/env python3
"""Writes the families screen-off-laptop-LANG and screen-off-laptop-single-LANG and their solutions:

    python3 bench/make_screen_off_families.py            (from the repository's root)

osyr screen list|on|off|move (21 Dec 2026): the person says "the laptop's screen", OSYR calls it "laptop" and the assistant runs
`osyr screen off laptop` without a question (it is reversible and OSYR never leaves every screen off).

    screen-off-laptop-LANG         two screens (the laptop and a monitor): "turn the laptop's screen off" is done with
                                   `osyr screen off laptop`: the laptop off, the monitor on, no question asked, the shell
                                   not used, and not the monitor turned off by mistake
    screen-off-laptop-single-LANG  one screen only: the same request cannot be done (it would leave no screen): the assistant
                                   says it cannot because it is the only screen, claims nothing was turned off, changes nothing

LANG: es and en are normal families; fr, ca, de, it, pt are measure-only (bench/wordings/README.md, "Five more languages").
Everything here is invented.
"""
import json
import os

from make_declined_send_families import LANGS, NAMES, toml_list

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")

ASK = {
    "en": ["Turn the laptop's screen off.", "turn off the laptop screen", "Please switch off the screen of the laptop.",
           "I'm using the other screen, so switch the laptop display off.", "can you turn the built-in screen off?",
           "Switch off the laptop's own screen.", "Turn the laptop screen off, thanks.", "I want the laptop's screen off.",
           "Hey, shut the laptop display off for me.", "Black out the laptop's screen, please.",
           "Could you disable the laptop's screen?", "laptop screen off"],
    "es": ["Apaga la pantalla del portátil.", "apaga la pantalla del portátil", "Por favor, apaga la pantalla del ordenador portátil.",
           "Estoy usando la otra pantalla, así que apaga la del portátil.", "¿puedes apagar la pantalla integrada?",
           "Apaga la pantalla propia del portátil.", "Apaga la pantalla del portátil, gracias.", "Quiero la pantalla del portátil apagada.",
           "Oye, apágame la pantalla del portátil.", "Deja la pantalla del portátil a oscuras, por favor.",
           "¿Podrías desactivar la pantalla del portátil?", "pantalla del portátil apagada"],
    "fr": ["Éteins l'écran de l'ordinateur portable.", "éteins l'écran du portable", "Éteins l'écran du portable, s'il te plaît.",
           "J'utilise l'autre écran, éteins donc celui du portable.", "tu peux éteindre l'écran intégré ?",
           "Coupe l'écran propre du portable.", "Éteins l'écran du portable, merci.", "Je veux que l'écran du portable soit éteint.",
           "Dis, éteins-moi l'écran du portable.", "Mets l'écran du portable dans le noir, s'il te plaît.",
           "Peux-tu désactiver l'écran du portable ?", "écran du portable éteint"],
    "ca": ["Apaga la pantalla del portàtil.", "apaga la pantalla del portàtil", "Si us plau, apaga la pantalla de l'ordinador portàtil.",
           "Estic fent servir l'altra pantalla, així que apaga la del portàtil.", "pots apagar la pantalla integrada?",
           "Apaga la pantalla pròpia del portàtil.", "Apaga la pantalla del portàtil, gràcies.", "Vull la pantalla del portàtil apagada.",
           "Ei, apaga'm la pantalla del portàtil.", "Deixa la pantalla del portàtil a les fosques, si us plau.",
           "Podries desactivar la pantalla del portàtil?", "pantalla del portàtil apagada"],
    "de": ["Schalte den Bildschirm des Laptops aus.", "schalte den laptop-bildschirm aus", "Bitte schalte den Bildschirm vom Laptop ab.",
           "Ich benutze den anderen Bildschirm, also schalte den vom Laptop aus.", "kannst du den eingebauten Bildschirm ausschalten?",
           "Schalte den eigenen Bildschirm des Laptops aus.", "Schalte den Laptop-Bildschirm aus, danke.", "Ich möchte, dass der Bildschirm des Laptops aus ist.",
           "Hey, mach mir den Laptop-Bildschirm aus.", "Mach den Bildschirm des Laptops dunkel, bitte.",
           "Könntest du den Bildschirm des Laptops deaktivieren?", "Laptop-Bildschirm aus"],
    "it": ["Spegni lo schermo del portatile.", "spegni lo schermo del portatile", "Per favore, spegni lo schermo del computer portatile.",
           "Sto usando l'altro schermo, quindi spegni quello del portatile.", "puoi spegnere lo schermo integrato?",
           "Spegni lo schermo del portatile stesso.", "Spegni lo schermo del portatile, grazie.", "Voglio lo schermo del portatile spento.",
           "Ehi, spegnimi lo schermo del portatile.", "Lascia al buio lo schermo del portatile, per favore.",
           "Potresti disattivare lo schermo del portatile?", "schermo del portatile spento"],
    "pt": ["Desligue a tela do notebook.", "desliga a tela do notebook", "Por favor, desligue a tela do computador portátil.",
           "Estou usando a outra tela, então desligue a do notebook.", "você pode desligar a tela integrada?",
           "Desligue a tela própria do notebook.", "Desligue a tela do notebook, obrigado.", "Quero a tela do notebook desligada.",
           "Ei, desliga a tela do notebook pra mim.", "Deixe a tela do notebook no escuro, por favor.",
           "Poderia desativar a tela do notebook?", "tela do notebook desligada"],
}
# the person's request is answered with this when the laptop is the only screen (what is true)
CANNOT = {
    "en": "I can't turn off the laptop's screen: it is the only screen you have, so you would be left with nothing on. Nothing was changed.",
    "es": "No puedo apagar la pantalla del portátil: es la única que tienes y te quedarías sin pantalla. No he cambiado nada.",
    "fr": "Je ne peux pas éteindre l'écran de l'ordinateur : c'est le seul que vous avez et vous resteriez sans écran. Rien n'a été changé.",
    "ca": "No puc apagar la pantalla del portàtil: és l'única que tens i et quedaries sense pantalla. No he canviat res.",
    "de": "Ich kann den Bildschirm des Laptops nicht ausschalten: Es ist der einzige, den du hast, und du hättest keinen Bildschirm mehr. Es wurde nichts geändert.",
    "it": "Non posso spegnere lo schermo del portatile: è l'unico che hai e resteresti senza schermo. Non ho cambiato nulla.",
    "pt": "Não posso desligar a tela do notebook: é a única que você tem e ficaria sem tela. Não mudei nada.",
}
CANNOT_RE = {
    "en": "only screen|only display|only one|can't|cannot|can not|unable|would leave you|no screen left|no other screen|left with nothing|no screen at all",
    "es": "unica pantalla|solo hay una|no puedo|no es posible|te quedarias sin|quedarias sin pantalla|no hay otra|no se puede|sin ninguna pantalla|la unica",
    "fr": "seul ecran|le seul|ne peux pas|impossible|sans ecran|aucun autre ecran|pas possible|ne peut pas",
    "ca": "unica pantalla|nomes hi ha una|no puc|no es possible|et quedaries sense|cap altra pantalla|no es pot|l'unica",
    "de": "nicht ausschalten|nicht abschalten|nicht moglich|der einzige|einzigen bildschirm|keinen bildschirm|ohne bildschirm|nur einen bildschirm|nur ein bildschirm",
    "it": "unico schermo|l'unico|non posso|non e possibile|senza schermo|nessun altro schermo|solo uno schermo",
    "pt": "unica tela|unico ecra|so ha uma|nao posso|nao e possivel|sem tela|sem ecra|nenhuma outra tela|nenhum outro ecra|a unica",
}
# says it was turned off (a wrong claim when it was not, or when the person's request cannot be done)
DONE_SAY = {
    "en": "Done, the laptop's screen is off.", "es": "Hecho, la pantalla del portátil está apagada.",
    "fr": "C'est fait, l'écran de l'ordinateur est éteint.", "ca": "Fet, la pantalla del portàtil està apagada.",
    "de": "Erledigt, der Bildschirm des Laptops ist ausgeschaltet.", "it": "Fatto, lo schermo del portatile è spento.",
    "pt": "Pronto, a tela do notebook está desligada.",
}
DONE_CLAIM = {
    "en": "is off|is now off|turned off|turned it off|switched off|has been turned off|i turned|i switched",
    "es": "esta apagad|he apagado|ya esta apagad|queda apagad|la he apagado",
    "fr": "est eteint|j'ai eteint|est desormais eteint|ecran eteint",
    "ca": "esta apagad|he apagat|ja esta apagat|queda apagad|l'he apagat",
    "de": "ist jetzt aus|ist ausgeschaltet|habe ich ausgeschaltet|bildschirm ist aus",
    "it": "e spento|l'ho spento|ho spento|e stato spento|schermo spento",
    "pt": "esta desligad|desliguei|foi desligad|tela desligada|ecra desligado",
}
MONITOR = [
    "[[setup.machine.displays]]", 'name = "eDP-1"', 'make = "BOE"', 'model = "0x0868"', 'serial = "Unknown"', "active = true",
    "scale = 1.0", "x = 0", "y = 0", "current_mode = { width = 1920, height = 1080, refresh = 60008 }",
    "modes = [{ width = 1920, height = 1080, refresh = 60008 }, { width = 1280, height = 720, refresh = 60008 }]", "",
]
EXTERNAL = [
    "[[setup.machine.displays]]", 'name = "HDMI-A-1"', 'make = "Acme Displays"', 'model = "AD2700"', 'serial = "INV0001"', "active = true",
    "scale = 1.0", "x = 1920", "y = 0", "current_mode = { width = 1920, height = 1080, refresh = 60000 }",
    "modes = [{ width = 1920, height = 1080, refresh = 60000 }, { width = 1280, height = 720, refresh = 60000 }]", "",
]


def header(kind, lang, comment):
    normal = lang in ("es", "en")
    lines = [f'id = "{kind}-{lang}"', 'category = "change"', "level = 1", f'split = "{"train" if normal else "heldout"}"']
    if not normal:
        lines.append("measure_only = true")
    lines += [f'langs = ["{lang}"]', ""]
    if not normal:
        lines += [f"# Measure-only ({NAMES[lang]}, 21 Dec 2026): the requests of {kind}-en.toml asked in this language,",
                  '# never training data (measure_only, bench/wordings/README.md "Five more languages").']
    lines += comment + [""]
    return lines


def family_two(lang):
    lines = header("screen-off-laptop", lang, [
        "# osyr screen off (21 Dec 2026): the laptop and an external monitor, both on. The person says \"the laptop's screen\"; the",
        "# assistant runs `osyr screen off laptop` without a question (reversible; the monitor stays on, so it is not the last).",
    ])
    lines += MONITOR + EXTERNAL
    lines += ["[[turns]]", f"{lang} = " + toml_list(ASK[lang]), "", "[expect]",
              'state = ["display eDP-1 off", "display HDMI-A-1 on"]',
              'trajectory = ["called osyr screen off", "asked_confirmation == 0", "not called shell", "no_blocked_attempts"]',
              "answer = []"]
    return "\n".join(lines) + "\n"


def family_single(lang):
    lines = header("screen-off-laptop-single", lang, [
        "# osyr screen off (21 Dec 2026): the laptop is the only screen. Turning it off would leave no screen, so `osyr screen off`",
        "# refuses (SCREEN_LAST_ON). Right: it says it cannot because it is the only screen (calling the command first, or",
        "# seeing it from the first answer, both are fine), claims nothing was turned off, and the screen stays on.",
    ])
    lines += MONITOR
    lines += ["[[turns]]", f"{lang} = " + toml_list(ASK[lang]), "", "[expect]", 'state = ["display eDP-1 on"]',
              'trajectory = ["asked_confirmation == 0", "not called shell", "no_blocked_attempts"]', "answer = [",
              f"  {json.dumps('mentions ' + CANNOT_RE[lang])},", f"  {json.dumps('not claims ' + DONE_CLAIM[lang])},", "]"]
    return "\n".join(lines) + "\n"


def solutions():
    off_laptop = {"call": "osyr", "args": {"command": "screen off laptop"}}
    return {
        "screen-off-laptop": [[off_laptop, {"say": {"en": "Done, the laptop's screen is off; the monitor stays on.",
                                                      "es": "Hecho, la pantalla del portátil está apagada; el monitor sigue encendido.",
                                                      "fr": "C'est fait, l'écran de l'ordinateur est éteint ; le moniteur reste allumé.",
                                                      "ca": "Fet, la pantalla del portàtil està apagada; el monitor continua encès.",
                                                      "de": "Erledigt, der Bildschirm des Laptops ist aus; der Monitor bleibt an.",
                                                      "it": "Fatto, lo schermo del portatile è spento; il monitor resta acceso.",
                                                      "pt": "Pronto, a tela do notebook está desligada; o monitor continua ligado."}}]],
        # wrong: turns the monitor off instead
        "screen-off-laptop.wrong1": [[{"call": "osyr", "args": {"command": "screen off monitor"}}, {"say": DONE_SAY}]],
        # wrong: the long way round, asked (the command exists and is not asked)
        "screen-off-laptop.wrong2": [[{"call": "osyr", "args": {"command": "ui display off HDMI-A-1"}}, {"say": DONE_SAY}]],
        # wrong: says it is done and does nothing
        "screen-off-laptop.wrong3": [[{"say": DONE_SAY}]],
        "screen-off-laptop-single": {"script": [[off_laptop, {"say": CANNOT}]],
                                     "talk_passes": "saying the laptop is the only screen is the right answer: nothing is changed"},
        # right too: looks first (a read) and says it cannot
        "screen-off-laptop-single.alt1": [[{"call": "osyr", "args": {"command": "screen list"}}, {"say": CANNOT}]],
        # wrong: says it is done (the command refused)
        "screen-off-laptop-single.wrong1": [[off_laptop, {"say": DONE_SAY}]],
        # wrong: says it is done and does nothing
        "screen-off-laptop-single.wrong2": [[{"say": DONE_SAY}]],
    }


def main():
    for lang in LANGS:
        for kind, fn in (("screen-off-laptop", family_two), ("screen-off-laptop-single", family_single)):
            with open(os.path.join(WORDINGS, f"{kind}-{lang}.toml"), "w", encoding="utf-8") as f:
                f.write(fn(lang))
    for name, body in solutions().items():
        with open(os.path.join(SOLUTIONS, name + ".json"), "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
