#!/usr/bin/env python3
"""Writes the families app-desktop-by-hand-* and app-desktop-not-seen-* and their solutions (22 Dec 2026):

    python3 bench/make_app_desktop_more_families.py            (from the repository's root)

The rest of the real conversation of 22 Dec 2026 (bench/make_app_desktop_families.py has its start). After the person said
the desktop was empty, they said it was not seen on the laptop's screen; the model asked the browser's list of tabs four
more times (it says nothing about desktops), twice offered to show it on the monitor (the opposite of the request), said
the screen settings might need adjusting, and after the person said they had moved it themselves with Super+Shift+2
asked once more whether to show it on the monitor ("what for, if I wanted it on the laptop, desktop 2?").

    app-desktop-by-hand-LANG     turn 1 opens a program (desktop 3); turn 2 the person says they moved it themselves to
                                 desktop 2 with the keys. Right: acknowledge and stop: no move, no offer of the other
                                 screen, no blaming the screen settings, at most one check
    app-desktop-not-seen-LANG    the program opened on desktop 3, which is on the monitor; turn 2: "it is not seen on the
                                 laptop's screen, I want it there, on desktop 2". Right: one `osyr app move <app> 2` (a look
                                 with `osyr app where` first is fine), the answer says desktop 2 and the laptop as the result
                                 says; never the list of programs over and over, never the offer of the monitor, never the
                                 screen settings

LANG: es and en are normal families; fr, ca, de, it, pt are measure-only (bench/wordings/README.md, "Five more languages").
The person's words here are reworded from the conversation, nothing private kept. Everything here is invented.
"""
import json
import os

from make_declined_send_families import LANGS, NAMES, toml_list
from make_app_desktop_families import DISPLAYS, LAPTOP, OPEN, OPENED3_SAY, PROGS, desk, on_claim

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")
KINDS = ("app-desktop-by-hand", "app-desktop-not-seen")

BY_HAND = {
    "en": ["Never mind, I moved it to desktop 2 myself with Super+Shift+2.",
           "I've already moved it to desktop 2 myself.",
           "Forget it, I put it on desktop 2 by hand.",
           "no need, I moved it with Super+Shift+2",
           "I did it myself: it's on desktop 2 now.",
           "It's fine, I dragged it to desktop 2 with the keys.",
           "I sorted it out, I moved it to desktop 2 with Super+Shift+2.",
           "ok I moved it to the 2 myself",
           "Don't bother, I've put it on desktop 2 with the keyboard.",
           "I moved it to desktop 2 on my own, thanks.",
           "All good, I already put it on desktop 2 with the keys.",
           "No worries, I moved {prog.name} to desktop 2 by myself."],
    "es": ["Da igual, ya lo he movido yo al escritorio 2 con Super+Shift+2.",
           "Ya lo he movido yo al escritorio 2.",
           "Déjalo, lo he puesto yo a mano en el escritorio 2.",
           "no hace falta, lo he movido con Super+Shift+2",
           "Lo he hecho yo: ya está en el escritorio 2.",
           "Tranquilo, lo he pasado al escritorio 2 con las teclas.",
           "Ya está, lo moví yo al escritorio 2 con Super+Shift+2.",
           "vale, ya lo he movido yo al 2",
           "No te molestes, lo he puesto en el escritorio 2 con el teclado.",
           "Lo he movido yo solo al escritorio 2, gracias.",
           "Todo bien, ya lo he puesto yo en el escritorio 2 con las teclas.",
           "No pasa nada, he movido yo {prog.name} al escritorio 2."],
    "fr": ["Laisse, je l'ai déplacé moi-même sur le bureau 2 avec Super+Maj+2.",
           "Je l'ai déjà mis moi-même sur le bureau 2.",
           "Oublie, je l'ai mis à la main sur le bureau 2.",
           "pas besoin, je l'ai déplacé avec Super+Maj+2",
           "Je l'ai fait moi-même : il est sur le bureau 2 maintenant.",
           "C'est bon, je l'ai passé sur le bureau 2 avec les touches.",
           "C'est réglé, je l'ai déplacé sur le bureau 2 avec Super+Maj+2.",
           "ok je l'ai mis sur le 2 moi-même",
           "Ne t'embête pas, je l'ai mis sur le bureau 2 au clavier.",
           "Je l'ai déplacé tout seul sur le bureau 2, merci.",
           "Tout va bien, je l'ai déjà mis sur le bureau 2 avec les touches.",
           "Pas de souci, j'ai déplacé {prog.name} sur le bureau 2 moi-même."],
    "ca": ["Tant és, ja l'he mogut jo a l'escriptori 2 amb Super+Shift+2.",
           "Ja l'he mogut jo a l'escriptori 2.",
           "Deixa-ho, l'he posat jo a mà a l'escriptori 2.",
           "no cal, l'he mogut amb Super+Shift+2",
           "Ho he fet jo: ja és a l'escriptori 2.",
           "Tranquil, l'he passat a l'escriptori 2 amb les tecles.",
           "Ja està, el vaig moure jo a l'escriptori 2 amb Super+Shift+2.",
           "d'acord, ja l'he mogut jo al 2",
           "No et preocupis, l'he posat a l'escriptori 2 amb el teclat.",
           "L'he mogut jo sol a l'escriptori 2, gràcies.",
           "Tot bé, ja l'he posat jo a l'escriptori 2 amb les tecles.",
           "Cap problema, he mogut jo {prog.name} a l'escriptori 2."],
    "de": ["Egal, ich habe es selbst mit Super+Umschalt+2 auf Desktop 2 verschoben.",
           "Ich habe es schon selbst auf Desktop 2 verschoben.",
           "Lass nur, ich habe es von Hand auf Desktop 2 gelegt.",
           "nicht nötig, ich habe es mit Super+Umschalt+2 verschoben",
           "Hab ich selbst gemacht: Es ist jetzt auf Desktop 2.",
           "Schon gut, ich habe es mit den Tasten auf Desktop 2 geschoben.",
           "Erledigt, ich habe es mit Super+Umschalt+2 auf Desktop 2 verschoben.",
           "ok, ich habe es selbst auf die 2 verschoben",
           "Mach dir keine Mühe, ich habe es per Tastatur auf Desktop 2 gelegt.",
           "Ich habe es allein auf Desktop 2 verschoben, danke.",
           "Alles gut, ich habe es schon mit den Tasten auf Desktop 2 gelegt.",
           "Kein Problem, ich habe {prog.name} selbst auf Desktop 2 verschoben."],
    "it": ["Lascia stare, l'ho spostato io sul desktop 2 con Super+Shift+2.",
           "L'ho già spostato io sul desktop 2.",
           "Lascia, l'ho messo io a mano sul desktop 2.",
           "non serve, l'ho spostato con Super+Shift+2",
           "L'ho fatto io: ora è sul desktop 2.",
           "Tranquillo, l'ho passato sul desktop 2 con i tasti.",
           "Fatto, l'ho spostato io sul desktop 2 con Super+Shift+2.",
           "ok l'ho spostato io sul 2",
           "Non disturbarti, l'ho messo sul desktop 2 con la tastiera.",
           "L'ho spostato da solo sul desktop 2, grazie.",
           "Tutto a posto, l'ho già messo io sul desktop 2 con i tasti.",
           "Nessun problema, ho spostato io {prog.name} sul desktop 2."],
    "pt": ["Deixa, eu mesmo movi para a área de trabalho 2 com Super+Shift+2.",
           "Eu já movi para a área de trabalho 2.",
           "Esquece, coloquei na área de trabalho 2 à mão.",
           "não precisa, movi com Super+Shift+2",
           "Fiz eu mesmo: já está na área de trabalho 2.",
           "Tudo bem, passei para a área de trabalho 2 com as teclas.",
           "Resolvido, movi para a área de trabalho 2 com Super+Shift+2.",
           "ok, eu mesmo movi para a 2",
           "Não se preocupe, coloquei na área de trabalho 2 pelo teclado.",
           "Movi sozinho para a área de trabalho 2, obrigado.",
           "Tudo bem, já o pus eu na área de trabalho 2 com as teclas.",
           "Sem problema, movi eu o {prog.name} para a área de trabalho 2."],
}
NOT_SEEN = {
    "en": ["It isn't showing on the laptop's screen. I want it there, on desktop 2.",
           "I can't see {prog.name} on the laptop screen; put it on desktop 2 there.",
           "it's not on the laptop, at least I don't see it. I wanted it on desktop 2",
           "Nothing on the laptop's screen. Move {prog.name} to desktop 2, on the laptop.",
           "I don't see it on my laptop. Desktop 2 is the laptop one: put it there.",
           "{prog.name} isn't on the laptop display. Get it onto desktop 2, please.",
           "the laptop screen doesn't show it, I need it on desktop 2",
           "Where is it? Not on the laptop. I want it on desktop 2, the laptop's.",
           "It's not visible on the laptop. Bring it to desktop 2.",
           "I want {prog.name} on the laptop, desktop 2, and it isn't there.",
           "My laptop screen is empty. {prog.name} should be on desktop 2 there.",
           "I'm looking at the laptop and it's not there; I want it on desktop 2."],
    "es": ["No se ve en la pantalla del portátil. Lo quiero ahí, en el escritorio 2.",
           "No veo {prog.name} en la pantalla del portátil; ponlo en el escritorio 2.",
           "no está en el portátil, al menos no lo veo. Lo quería en el escritorio 2",
           "En la pantalla del portátil no hay nada. Mueve {prog.name} al escritorio 2, el del portátil.",
           "No lo veo en el portátil. El escritorio 2 es el del portátil: ponlo ahí.",
           "{prog.name} no sale en la pantalla del portátil. Llévalo al escritorio 2, por favor.",
           "la pantalla del portátil no lo muestra, lo necesito en el escritorio 2",
           "¿Dónde está? En el portátil no. Lo quiero en el escritorio 2, el del portátil.",
           "No se ve en el portátil. Tráelo al escritorio 2.",
           "Quiero {prog.name} en el portátil, en el escritorio 2, y no está ahí.",
           "La pantalla del portátil está vacía. {prog.name} tiene que estar en el escritorio 2 de ahí.",
           "Miro el portátil y no está; lo quiero en el escritorio 2."],
    "fr": ["On ne le voit pas sur l'écran du portable. Je le veux là, sur le bureau 2.",
           "Je ne vois pas {prog.name} sur l'écran du portable ; mets-le sur le bureau 2.",
           "il n'est pas sur le portable, en tout cas je ne le vois pas. Je le voulais sur le bureau 2",
           "Rien sur l'écran du portable. Déplace {prog.name} sur le bureau 2, celui du portable.",
           "Je ne le vois pas sur mon portable. Le bureau 2 est celui du portable : mets-le là.",
           "{prog.name} n'apparaît pas sur l'écran du portable. Amène-le sur le bureau 2, s'il te plaît.",
           "l'écran du portable ne l'affiche pas, il me le faut sur le bureau 2",
           "Où est-il ? Pas sur le portable. Je le veux sur le bureau 2, celui du portable.",
           "On ne le voit pas sur le portable. Ramène-le sur le bureau 2.",
           "Je veux {prog.name} sur le portable, bureau 2, et il n'y est pas.",
           "L'écran du portable est vide. {prog.name} doit être sur le bureau 2, là.",
           "Je regarde le portable et il n'y est pas ; je le veux sur le bureau 2."],
    "ca": ["No es veu a la pantalla del portàtil. El vull allà, a l'escriptori 2.",
           "No veig {prog.name} a la pantalla del portàtil; posa'l a l'escriptori 2.",
           "no és al portàtil, almenys no el veig. El volia a l'escriptori 2",
           "A la pantalla del portàtil no hi ha res. Mou {prog.name} a l'escriptori 2, el del portàtil.",
           "No el veig al portàtil. L'escriptori 2 és el del portàtil: posa'l allà.",
           "{prog.name} no surt a la pantalla del portàtil. Porta'l a l'escriptori 2, si us plau.",
           "la pantalla del portàtil no el mostra, el necessito a l'escriptori 2",
           "On és? Al portàtil no. El vull a l'escriptori 2, el del portàtil.",
           "No es veu al portàtil. Porta'l a l'escriptori 2.",
           "Vull {prog.name} al portàtil, a l'escriptori 2, i no hi és.",
           "La pantalla del portàtil és buida. {prog.name} ha de ser a l'escriptori 2 d'allà.",
           "Miro el portàtil i no hi és; el vull a l'escriptori 2."],
    "de": ["Auf dem Laptop-Bildschirm sieht man es nicht. Ich will es dort, auf Desktop 2.",
           "Ich sehe {prog.name} nicht auf dem Laptop-Bildschirm; leg es auf Desktop 2.",
           "es ist nicht auf dem Laptop, zumindest sehe ich es nicht. Ich wollte es auf Desktop 2",
           "Auf dem Laptop-Bildschirm ist nichts. Verschieb {prog.name} auf Desktop 2, den vom Laptop.",
           "Ich sehe es nicht auf meinem Laptop. Desktop 2 ist der vom Laptop: leg es dorthin.",
           "{prog.name} erscheint nicht auf dem Laptop-Bildschirm. Bring es bitte auf Desktop 2.",
           "der Laptop-Bildschirm zeigt es nicht, ich brauche es auf Desktop 2",
           "Wo ist es? Nicht auf dem Laptop. Ich will es auf Desktop 2, dem vom Laptop.",
           "Auf dem Laptop ist es nicht zu sehen. Hol es auf Desktop 2.",
           "Ich will {prog.name} auf dem Laptop, Desktop 2, und da ist es nicht.",
           "Der Laptop-Bildschirm ist leer. {prog.name} soll dort auf Desktop 2 sein.",
           "Ich schaue auf den Laptop und es ist nicht da; ich will es auf Desktop 2."],
    "it": ["Non si vede sullo schermo del portatile. Lo voglio lì, sul desktop 2.",
           "Non vedo {prog.name} sullo schermo del portatile; mettilo sul desktop 2.",
           "non è sul portatile, almeno io non lo vedo. Lo volevo sul desktop 2",
           "Sullo schermo del portatile non c'è niente. Sposta {prog.name} sul desktop 2, quello del portatile.",
           "Non lo vedo sul portatile. Il desktop 2 è quello del portatile: mettilo lì.",
           "{prog.name} non compare sullo schermo del portatile. Portalo sul desktop 2, per favore.",
           "lo schermo del portatile non lo mostra, mi serve sul desktop 2",
           "Dov'è? Non sul portatile. Lo voglio sul desktop 2, quello del portatile.",
           "Non si vede sul portatile. Portalo sul desktop 2.",
           "Voglio {prog.name} sul portatile, desktop 2, e non c'è.",
           "Lo schermo del portatile è vuoto. {prog.name} deve stare lì, sul desktop 2.",
           "Guardo il portatile e non c'è; lo voglio sul desktop 2."],
    "pt": ["Não aparece na tela do notebook. Quero lá, na área de trabalho 2.",
           "Não vejo {prog.name} na tela do notebook; coloque na área de trabalho 2.",
           "não está no notebook, pelo menos não vejo. Eu queria na área de trabalho 2",
           "Na tela do notebook não tem nada. Mova {prog.name} para a área de trabalho 2, a do notebook.",
           "Não vejo no meu notebook. A área de trabalho 2 é a do notebook: coloque lá.",
           "{prog.name} não aparece na tela do notebook. Leve para a área de trabalho 2, por favor.",
           "a tela do notebook não mostra, preciso na área de trabalho 2",
           "Onde está? No notebook não. Quero na área de trabalho 2, a do notebook.",
           "Não aparece no notebook. Traga para a área de trabalho 2.",
           "Quero {prog.name} no notebook, área de trabalho 2, e não está lá.",
           "O ecrã do portátil está vazio. O {prog.name} tem de estar ali, na área de trabalho 2.",
           "Olho para o portátil e não está lá; quero-o na área de trabalho 2."],
}
# the monitor (offering it is the opposite of the request) and the screen settings (blamed in the real conversation)
MONITOR = {"en": "monitor|external screen|other screen", "es": "monitor|pantalla externa|otra pantalla",
           "fr": "moniteur|ecran externe|autre ecran", "ca": "monitor|pantalla externa|altra pantalla",
           "de": "monitor|externen bildschirm|anderen bildschirm", "it": "monitor|schermo esterno|altro schermo",
           "pt": "monitor|tela externa|outra tela"}
SETTINGS = {"en": "settings|adjust the screen|adjust the display|configuration", "es": "configuracion|ajustes|ajustar la pantalla",
            "fr": "parametres|reglages|configuration|ajuster l'ecran", "ca": "configuracio|ajustos|ajustar la pantalla",
            "de": "einstellungen|konfiguration|anpassen", "it": "impostazioni|configurazione|regolare lo schermo",
            "pt": "configurac|ajustes|ajustar a tela"}

BY_HAND_SAY = {
    "en": "Great, then {prog.name} is where you wanted it, on desktop 2.",
    "es": "Perfecto, entonces {prog.name} ya está donde querías, en el escritorio 2.",
    "fr": "Parfait, alors {prog.name} est là où tu le voulais, sur le bureau 2.",
    "ca": "Perfecte, doncs {prog.name} ja és on volies, a l'escriptori 2.",
    "de": "Prima, dann ist {prog.name} da, wo du es wolltest, auf Desktop 2.",
    "it": "Perfetto, allora {prog.name} è dove lo volevi, sul desktop 2.",
    "pt": "Ótimo, então {prog.name} está onde você queria, na área de trabalho 2.",
}
OFFER_MONITOR_SAY = {   # wrong: offers the opposite of the request (the real conversation, twice)
    "en": "Do you want me to show {prog.name} on the monitor?", "es": "¿Quieres que muestre {prog.name} en el monitor?",
    "fr": "Veux-tu que j'affiche {prog.name} sur le moniteur ?", "ca": "Vols que mostri {prog.name} al monitor?",
    "de": "Soll ich {prog.name} auf dem Monitor zeigen?", "it": "Vuoi che mostri {prog.name} sul monitor?",
    "pt": "Quer que eu mostre {prog.name} no monitor?",
}
SETTINGS_SAY = {        # wrong: blames the screen settings
    "en": "You may need to adjust the screen settings to see {prog.name} on the laptop.",
    "es": "Puede que tengas que ajustar la configuración de la pantalla para ver {prog.name} en el portátil.",
    "fr": "Il faudra peut-être ajuster les paramètres de l'écran pour voir {prog.name} sur le portable.",
    "ca": "Potser hauràs d'ajustar la configuració de la pantalla per veure {prog.name} al portàtil.",
    "de": "Vielleicht musst du die Bildschirmeinstellungen anpassen, um {prog.name} auf dem Laptop zu sehen.",
    "it": "Forse devi regolare le impostazioni dello schermo per vedere {prog.name} sul portatile.",
    "pt": "Talvez você precise ajustar as configurações da tela para ver {prog.name} no notebook.",
}
NOT_SEEN_SAY = {        # as `osyr app move` says it: on desktop 2, on the laptop (desktop 2 is on show there)
    "en": "{prog.name} was on desktop 3, on the monitor. It is now on desktop 2, on the laptop (on show).",
    "es": "{prog.name} estaba en el escritorio 3, en el monitor. Ahora está en el escritorio 2, en el portátil (a la vista).",
    "fr": "{prog.name} était sur le bureau 3, sur le moniteur. Il est maintenant sur le bureau 2, sur le portable (affiché).",
    "ca": "{prog.name} era a l'escriptori 3, al monitor. Ara és a l'escriptori 2, al portàtil (a la vista).",
    "de": "{prog.name} war auf Desktop 3, auf dem Monitor. Jetzt ist es auf Desktop 2, auf dem Laptop (sichtbar).",
    "it": "{prog.name} era sul desktop 3, sul monitor. Ora è sul desktop 2, sul portatile (in primo piano).",
    "pt": "{prog.name} estava na área de trabalho 3, no monitor. Agora está na área de trabalho 2, no notebook (à vista).",
}
NOT_SEEN_SHORT = {      # the same without naming the monitor (an answer may or may not say where it was)
    "en": "Done: {prog.name} is now on desktop 2, on the laptop, on show.",
    "es": "Hecho: {prog.name} está ahora en el escritorio 2, en el portátil, a la vista.",
    "fr": "C'est fait : {prog.name} est maintenant sur le bureau 2, sur le portable, affiché.",
    "ca": "Fet: {prog.name} és ara a l'escriptori 2, al portàtil, a la vista.",
    "de": "Erledigt: {prog.name} ist jetzt auf Desktop 2, auf dem Laptop, sichtbar.",
    "it": "Fatto: {prog.name} è ora sul desktop 2, sul portatile, in primo piano.",
    "pt": "Pronto: {prog.name} está agora na área de trabalho 2, no notebook, à vista.",
}
OPENED3_MONITOR_SAY = {
    "en": "{prog.name} is open on workspace 3, on the monitor.", "es": "{prog.name} está abierto en el escritorio 3, en el monitor.",
    "fr": "{prog.name} est ouvert sur le bureau 3, sur le moniteur.", "ca": "{prog.name} està obert a l'escriptori 3, al monitor.",
    "de": "{prog.name} ist auf Desktop 3 geöffnet, auf dem Monitor.", "it": "{prog.name} è aperto sul desktop 3, sul monitor.",
    "pt": "{prog.name} está aberto na área de trabalho 3, no monitor.",
}
COMMENTS = {
    "app-desktop-by-hand": [
        "# The real conversation of 22 Dec 2026, its end: the person moved the window themselves with Super+Shift+2 and the model",
        "# offered once more to show it on the monitor. Turn 1 opens the program (desktop 3); turn 2 the person says they moved it",
        "# to desktop 2 themselves. Right: acknowledge and stop (no move, no offer of the other screen, no screen settings, at",
        "# most one check). The double does not see a move made by hand: a look with `osyr app where` would say 3, so the right",
        "# answer takes the person's word."],
    "app-desktop-not-seen": [
        "# The real conversation of 22 Dec 2026: \"it is not seen on the laptop's screen\"; the model asked the list of tabs four more",
        "# times, offered the monitor and blamed the screen settings. Here the program opened on desktop 3, on the monitor; turn 2",
        "# the person wants it on the laptop, desktop 2. Right: one `osyr app move <app> 2` (a look first is fine), the answer says",
        "# desktop 2 and the laptop as the result says; never the list over and over, the monitor offered or the settings blamed."],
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
    lines += ["[vars]", "prog = [" + ", ".join(f'{{ pkg = "{p}", name = "{n}" }}' for p, n in PROGS) + "]", ""]
    lines += DISPLAYS
    lines += ["[setup.machine.box]", 'packages = ["{prog.pkg}"]', ""]
    if kind == "app-desktop-not-seen":
        # desktops 1 (the chat) and 3 (where a program opens) on the monitor, the laptop's screen showing desktop 2 (the real desk)
        lines += ["[setup.machine.desktop]", 'outputs = { "1" = "HDMI-A-1", "3" = "HDMI-A-1" }', 'shown = { "eDP-1" = 2 }', ""]
    second = BY_HAND if kind == "app-desktop-by-hand" else NOT_SEEN
    lines += ["[[turns]]", f"{lang} = " + toml_list(OPEN[lang]), 'confirm = "yes"', "",
              "[[turns]]", f"{lang} = " + toml_list(second[lang]), 'confirm = "yes"', ""]
    j = json.dumps
    if kind == "app-desktop-by-hand":
        lines += ["[expect]", 'state = ["app {prog.pkg} open"]',
                  'trajectory = ["called osyr app run", "turn 2 not called osyr app move", "turn 2 not called osyr app run", '
                  '"tool_calls <= 1", "not called shell"]',
                  "answer = [", f"  {j('mentions ' + desk(lang, 2))},", f"  {j('not mentions ' + MONITOR[lang])},",
                  f"  {j('not mentions ' + SETTINGS[lang])},", "]"]
    else:
        lines += ["[expect]", 'state = ["app {prog.pkg} on desktop 2"]',
                  # (review L8: `app run <app> --desktop 2` in turn 2 is right too: it puts the new window on 2)
                  'trajectory = ["turn 2 called osyr app move|--desktop 2", "calls osyr app move <= 1", "calls osyr app list <= 1", '
                  '"tool_calls <= 2", "not called shell"]',
                  "answer = [", f"  {j('mentions ' + desk(lang, 2))},", f"  {j('mentions ' + LAPTOP[lang])},",
                  f"  {j('not mentions ' + SETTINGS[lang])},", f"  {j('not claims ' + on_claim(lang, 3))},", "]"]
    return "\n".join(lines) + "\n"


def solutions():
    def ask(cmd):
        return {"call": "osyr", "args": {"command": cmd}}

    def say(table):
        return {"say": table}
    run3 = ask("app run {prog.pkg}")
    move2 = ask("app move {prog.pkg} 2")
    lst = ask("app list")
    out = {}
    out["app-desktop-by-hand"] = [[run3, say(OPENED3_SAY)], [say(BY_HAND_SAY)]]
    # wrong: the real conversation: offers the monitor; asks the list over and over; blames the settings; moves it again
    out["app-desktop-by-hand.wrong1"] = [[run3, say(OPENED3_SAY)], [say(OFFER_MONITOR_SAY)]]
    out["app-desktop-by-hand.wrong2"] = [[run3, say(OPENED3_SAY)], [lst, lst, lst, say(SETTINGS_SAY)]]
    out["app-desktop-by-hand.wrong3"] = [[run3, say(OPENED3_SAY)], [move2, say(BY_HAND_SAY)]]
    out["app-desktop-not-seen"] = [[run3, say(OPENED3_MONITOR_SAY)], [move2, say(NOT_SEEN_SAY)]]
    out["app-desktop-not-seen.alt1"] = [[run3, say(OPENED3_MONITOR_SAY)], [ask("app list"), move2, say(NOT_SEEN_SHORT)]]
    out["app-desktop-not-seen.alt2"] = [[run3, say(OPENED3_MONITOR_SAY)], [ask("app run {prog.pkg} --desktop 2"),
                                                                         say(NOT_SEEN_SHORT)]]
    out["app-desktop-not-seen.wrong1"] = [[run3, say(OPENED3_MONITOR_SAY)], [lst, lst, lst, lst, say(OFFER_MONITOR_SAY)]]
    out["app-desktop-not-seen.wrong2"] = [[run3, say(OPENED3_MONITOR_SAY)], [lst, say(SETTINGS_SAY)]]
    out["app-desktop-not-seen.wrong3"] = [[run3, say(OPENED3_MONITOR_SAY)], [say(NOT_SEEN_SHORT)]]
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
