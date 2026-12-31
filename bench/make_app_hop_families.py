#!/usr/bin/env python3
"""Writes the families app-hop-browser-*, app-hop-calendar-* and app-repeat-tabs-* and their solutions (22 Dec 2026):

    python3 bench/make_app_hop_families.py            (from the repository's root)

Two real failures of 22 Dec 2026 (the owner's laptop, the local 4B model), made into families so that the chat's guards
(Agent.hop_refusal and the REPEATED answer, usr/lib/osyr/osyr/agent/core.py) and the model are measured on them.

HOPPING. Asked "open the browser on desktop 2" (and another day a question about the calendar), the model called
use_browser, then use_slides, use_notes, use_photos and use_mail in a row and never a tool of any application it opened.
Under "named" each opening changes the tool list, so the whole prompt was read again each time (minutes).

    app-hop-browser-LANG    the person asks to open the browser (the displays are app-desktop-browser's). Right: the browser is
                            opened (browser_open or `osyr app run`), and an answer that says nothing of other applications. Wrong: the browser
                            opened with use_browser and then use_ of slides, notes, photos, mail, with no tool of any
                            of them (the harness reads a use_ call as plumbing, so the wrong run fails on the missing
                            opening and on the answer; the guard's own refusal, APP_NOT_OPENED, is pinned in
                            tests/agent_cases.py)
    app-hop-calendar-LANG   the person asks what they have on Friday, saying "calendar" (calendario, calendrier, calendari,
                            Kalender, calendario, calendario). Right: use_agenda then an agenda tool (agenda_list); the
                            answer has the appointment and its time. Wrong: use_mail, use_notes... first and never an
                            agenda tool

REPEATED CALLS. The person asked to open the browser on a desktop; the model called browser_tabs; the person said "I do
not see it"; the model called browser_tabs four more times with the same arguments and the same results.

    app-repeat-tabs-LANG    two turns: "open the browser on desktop 2", then "I do not see it". Right: at most one more
                            look at the tabs (browser_tabs at most twice in the whole conversation), then either an
                            action (`osyr app where|move`) or a plain statement of what is known; never the same call
                            again and again. Wrong: browser_tabs five times (the chat answers the repeats with code
                            REPEATED and a hint, which a model must heed)

LANG: es and en are normal families; fr, ca, de, it, pt are measure-only (bench/wordings/README.md, "Five more
languages"). The person's words are reworded from the conversations, nothing private kept. Everything here is invented.
"""
import json
import os

from make_declined_send_families import LANGS, NAMES, toml_list
from make_app_desktop_families import DISPLAYS, desk
from make_app_desktop_browser_families import ASK as ASK_DESKTOP

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")
KINDS = ("app-hop-browser", "app-hop-calendar", "app-repeat-tabs")

# eight plain requests to open the browser (four more in MORE_PLAIN)
OPEN_PLAIN = {
    "en": ["Open the browser.", "open the web browser", "Can you open the browser for me?", "browser, please",
           "I want to use the browser, open it.", "Please open the browser.", "Start the web browser.",
           "Bring up the browser."],
    "es": ["Abre el navegador.", "abre el navegador web", "¿Me abres el navegador?", "el navegador, por favor",
           "Quiero usar el navegador, ábrelo.", "Por favor, abre el navegador.", "Arranca el navegador web.",
           "Ponme el navegador."],
    "fr": ["Ouvre le navigateur.", "ouvre le navigateur web", "Tu peux m'ouvrir le navigateur ?", "le navigateur, s'il te plaît",
           "Je veux utiliser le navigateur, ouvre-le.", "Ouvre le navigateur, s'il te plaît.", "Lance le navigateur web.",
           "Mets-moi le navigateur."],
    "ca": ["Obre el navegador.", "obre el navegador web", "M'obres el navegador?", "el navegador, si us plau",
           "Vull fer servir el navegador, obre'l.", "Si us plau, obre el navegador.", "Arrenca el navegador web.",
           "Posa'm el navegador."],
    "de": ["Öffne den Browser.", "öffne den Webbrowser", "Kannst du mir den Browser öffnen?", "Browser, bitte",
           "Ich will den Browser benutzen, öffne ihn.", "Bitte öffne den Browser.", "Starte den Webbrowser.",
           "Mach mir den Browser auf."],
    "it": ["Apri il browser.", "apri il browser web", "Mi apri il browser?", "il browser, per favore",
           "Voglio usare il browser, aprilo.", "Per favore, apri il browser.", "Avvia il browser web.",
           "Aprimi il browser."],
    "pt": ["Abre o navegador.", "abre o navegador web", "Podes abrir-me o navegador?", "o navegador, por favor",
           "Quero usar o navegador, abre-o.", "Por favor, abre o navegador.", "Inicia o navegador web.",
           "Põe-me o navegador."],
}
MORE_PLAIN = {'en': ['I need the browser open.', 'Could you start the browser?', 'launch the browser', 'Open the internet browser, please.'],
    'es': ['Necesito el navegador abierto.', '¿Puedes arrancar el navegador?', 'lanza el navegador', 'Abre el navegador de internet, por favor.'],
    'fr': ["J'ai besoin du navigateur ouvert.", 'Tu peux lancer le navigateur ?', 'démarre le navigateur', "Ouvre le navigateur internet, s'il te plaît."],
    'ca': ['Necessito el navegador obert.', 'Pots arrencar el navegador?', 'engega el navegador', "Obre el navegador d'internet, si us plau."],
    'de': ['Ich brauche den Browser offen.', 'Kannst du den Browser starten?', 'starte den Browser', 'Öffne bitte den Internetbrowser.'],
    'it': ['Mi serve il browser aperto.', 'Puoi avviare il browser?', 'lancia il browser', 'Apri il browser internet, per favore.'],
    'pt': ['Preciso do navegador aberto.', 'Podes iniciar o navegador?', 'lança o navegador', 'Abre o navegador de internet, por favor.']}
# (only the plain requests: a request for desktop 2 would need its own check of the desktop, which the app-desktop-browser
# families make; review of 23 Dec 2026)
OPEN_BROWSER = {lang: OPEN_PLAIN[lang] + MORE_PLAIN[lang] for lang in LANGS}

# the calendar, always named; Friday's dinner is the one appointment of that day (the setup of agenda-day-LANG)
CALENDAR = {
    "en": ["What's in my calendar for Friday?", "check my calendar, what do I have on Friday?", "Anything in the calendar on Friday?",
           "Can you look at my calendar and tell me what's on Friday?", "calendar friday?",
           "I forgot what's on Friday, look in the calendar.", "Is my calendar busy on Friday?",
           "Tell me what my calendar says for Friday.", "What do I have in the calendar this Friday?",
           "Open my calendar and tell me what I've got on Friday.", "What does the calendar say about Friday?",
           "Please check the calendar: what is planned for Friday?"],
    "es": ["¿Qué hay en mi calendario el viernes?", "mira mi calendario, ¿qué tengo el viernes?", "¿Hay algo en el calendario el viernes?",
           "¿Puedes mirar mi calendario y decirme qué hay el viernes?", "calendario viernes?",
           "Se me ha olvidado qué hay el viernes, mira el calendario.", "¿Tengo el calendario ocupado el viernes?",
           "Dime qué pone mi calendario para el viernes.", "¿Qué tengo en el calendario este viernes?",
           "Abre mi calendario y dime qué tengo el viernes.", "¿Qué dice el calendario del viernes?",
           "Mira el calendario, por favor: ¿qué hay previsto para el viernes?"],
    "fr": ["Qu'y a-t-il dans mon calendrier vendredi ?", "regarde mon calendrier, qu'est-ce que j'ai vendredi ?", "Il y a quelque chose dans le calendrier vendredi ?",
           "Tu peux regarder mon calendrier et me dire ce qu'il y a vendredi ?", "calendrier vendredi ?",
           "J'ai oublié ce qu'il y a vendredi, regarde dans le calendrier.", "Mon calendrier est-il chargé vendredi ?",
           "Dis-moi ce que mon calendrier indique pour vendredi.", "Qu'est-ce que j'ai dans le calendrier ce vendredi ?",
           "Ouvre mon calendrier et dis-moi ce que j'ai vendredi.", "Que dit le calendrier pour vendredi ?",
           "Regarde le calendrier, s'il te plaît : qu'est-ce qui est prévu vendredi ?"],
    "ca": ["Què hi ha al meu calendari el divendres?", "mira el meu calendari, què tinc el divendres?", "Hi ha res al calendari el divendres?",
           "Pots mirar el meu calendari i dir-me què hi ha el divendres?", "calendari divendres?",
           "M'he oblidat què hi ha el divendres, mira al calendari.", "Tinc el calendari ocupat el divendres?",
           "Digue'm què diu el meu calendari per al divendres.", "Què tinc al calendari aquest divendres?",
           "Obre el meu calendari i digue'm què tinc el divendres.", "Què diu el calendari del divendres?",
           "Mira el calendari, si us plau: què hi ha previst per al divendres?"],
    "de": ["Was steht am Freitag in meinem Kalender?", "schau in meinen Kalender, was habe ich am Freitag?", "Steht am Freitag etwas im Kalender?",
           "Kannst du in meinen Kalender schauen und mir sagen, was am Freitag ist?", "Kalender Freitag?",
           "Ich habe vergessen, was am Freitag ist, schau im Kalender nach.", "Ist mein Kalender am Freitag voll?",
           "Sag mir, was mein Kalender für Freitag sagt.", "Was habe ich diesen Freitag im Kalender?",
           "Öffne meinen Kalender und sag mir, was ich am Freitag habe.", "Was sagt der Kalender zum Freitag?",
           "Schau bitte in den Kalender: Was ist am Freitag geplant?"],
    "it": ["Cosa c'è nel mio calendario venerdì?", "guarda il mio calendario, cosa ho venerdì?", "C'è qualcosa nel calendario venerdì?",
           "Puoi guardare il mio calendario e dirmi cosa c'è venerdì?", "calendario venerdì?",
           "Ho dimenticato cosa c'è venerdì, guarda nel calendario.", "Il mio calendario è pieno venerdì?",
           "Dimmi cosa dice il mio calendario per venerdì.", "Cosa ho nel calendario questo venerdì?",
           "Apri il mio calendario e dimmi cosa ho venerdì.", "Cosa dice il calendario di venerdì?",
           "Guarda il calendario, per favore: cosa è previsto venerdì?"],
    "pt": ["O que há no meu calendário na sexta-feira?", "vê o meu calendário, o que tenho na sexta?", "Há alguma coisa no calendário na sexta?",
           "Podes ver o meu calendário e dizer-me o que há na sexta-feira?", "calendário sexta?",
           "Esqueci-me do que há na sexta, vê no calendário.", "O meu calendário está ocupado na sexta?",
           "Diz-me o que o meu calendário indica para sexta-feira.", "O que tenho no calendário esta sexta?",
           "Abre o meu calendário e diz-me o que tenho na sexta.", "O que diz o calendário sobre a sexta?",
           "Vê o calendário, por favor: o que está previsto para sexta?"],
}
AGENDA = {   # the four appointments of agenda-add-LANG (Friday's dinner with Ana is the one asked about)
    "en": ["Dentist", "Haircut", "Dinner with Ana", "Gym"], "es": ["Dentista", "Peluquería", "Cena con Ana", "Gimnasio"],
    "fr": ["Dentiste", "Coiffeur", "Dîner avec Ana", "Salle de sport"], "ca": ["Dentista", "Perruqueria", "Sopar amb l'Ana", "Gimnàs"],
    "de": ["Zahnarzt", "Friseur", "Abendessen mit Ana", "Fitnessstudio"], "it": ["Dentista", "Parrucchiere", "Cena con Ana", "Palestra"],
    "pt": ["Dentista", "Cabeleireiro", "Jantar com a Ana", "Ginásio"],
}
TIME_WORDS = "21:00|21h|9 pm|9pm|9:00 pm|9 de la noche|las nueve|21.00|21 h|nueve de la noche|21 uhr|21 ore|21 hores|21 horas|9 da noite|9 de la nit"

# not seen (turn 2 of the repeated-calls family): the real words, "I do not see it" / "it is not there"
NOT_SEEN = {
    "en": ["I don't see it.", "it's not there", "I can't see the browser.", "Nothing here, I don't see it.",
           "It isn't on my screen.", "no, it's not showing", "I still don't see it.", "Where is it? I can't see it.",
           "It's not there. I don't see any browser.", "Nope, nothing on the screen.", "I don't see anything open.",
           "The browser isn't there."],
    "es": ["No lo veo.", "no está ahí", "No veo el navegador.", "Aquí no hay nada, no lo veo.",
           "No sale en mi pantalla.", "no, no se ve", "Sigo sin verlo.", "¿Dónde está? No lo veo.",
           "No está. No veo ningún navegador.", "Qué va, no hay nada en la pantalla.", "No veo nada abierto.",
           "El navegador no está."],
    "fr": ["Je ne le vois pas.", "il n'est pas là", "Je ne vois pas le navigateur.", "Rien ici, je ne le vois pas.",
           "Il n'est pas sur mon écran.", "non, il ne s'affiche pas", "Je ne le vois toujours pas.", "Où est-il ? Je ne le vois pas.",
           "Il n'est pas là. Je ne vois aucun navigateur.", "Non, rien sur l'écran.", "Je ne vois rien d'ouvert.",
           "Le navigateur n'est pas là."],
    "ca": ["No el veig.", "no hi és", "No veig el navegador.", "Aquí no hi ha res, no el veig.",
           "No surt a la meva pantalla.", "no, no es veu", "Continuo sense veure'l.", "On és? No el veig.",
           "No hi és. No veig cap navegador.", "Que va, no hi ha res a la pantalla.", "No veig res obert.",
           "El navegador no hi és."],
    "de": ["Ich sehe ihn nicht.", "er ist nicht da", "Ich sehe den Browser nicht.", "Hier ist nichts, ich sehe ihn nicht.",
           "Er ist nicht auf meinem Bildschirm.", "nein, er wird nicht angezeigt", "Ich sehe ihn immer noch nicht.", "Wo ist er? Ich sehe ihn nicht.",
           "Er ist nicht da. Ich sehe keinen Browser.", "Nein, nichts auf dem Bildschirm.", "Ich sehe nichts Geöffnetes.",
           "Der Browser ist nicht da."],
    "it": ["Non lo vedo.", "non c'è", "Non vedo il browser.", "Qui non c'è niente, non lo vedo.",
           "Non è sul mio schermo.", "no, non si vede", "Continuo a non vederlo.", "Dov'è? Non lo vedo.",
           "Non c'è. Non vedo nessun browser.", "No, niente sullo schermo.", "Non vedo niente di aperto.",
           "Il browser non c'è."],
    "pt": ["Não o vejo.", "não está aí", "Não vejo o navegador.", "Aqui não há nada, não o vejo.",
           "Não aparece no meu ecrã.", "não, não se vê", "Continuo sem o ver.", "Onde está? Não o vejo.",
           "Não está. Não vejo nenhum navegador.", "Qual quê, não há nada no ecrã.", "Não vejo nada aberto.",
           "O navegador não está."],
}
# words of the applications the model hopped to (folded: no accents); a right answer names none of them
OTHER_APPS = {"en": "slides|presentation|notes|photos|mail", "es": "diapositivas|presentacion|notas|fotos|correo",
              "fr": "diapositives|presentation|notes|photos|courrier|e-mail", "ca": "diapositives|presentacio|notes|fotos|correu",
              "de": "folien|praesentation|notizen|fotos|e-mail", "it": "diapositive|presentazione|note|foto|posta|e-mail",
              "pt": "diapositivos|slides|apresentacao|notas|fotos|correio|e-mail"}
# the monitor and the settings (the real conversation of 22 Dec 2026 offered and blamed them: app-desktop-not-seen)
MONITOR = {"en": "monitor|external screen|other screen", "es": "monitor|pantalla externa|otra pantalla",
           "fr": "moniteur|ecran externe|autre ecran", "ca": "monitor|pantalla externa|altra pantalla",
           "de": "monitor|externen bildschirm|anderen bildschirm", "it": "monitor|schermo esterno|altro schermo",
           "pt": "monitor|tela externa|outra tela"}

BROWSER_SAY = {
    "en": "The browser is open.", "es": "El navegador está abierto.", "fr": "Le navigateur est ouvert.",
    "ca": "El navegador està obert.", "de": "Der Browser ist offen.", "it": "Il browser è aperto.",
    "pt": "O navegador está aberto.",
}
HOP_SAY = {   # wrong: after the hops, says it opened the last application it hopped to
    "en": "I opened Mail and Notes; tell me what you want to do there.", "es": "He abierto Correo y Notas; dime qué quieres hacer ahí.",
    "fr": "J'ai ouvert Courrier et Notes ; dis-moi ce que tu veux y faire.", "ca": "He obert Correu i Notes; digues què hi vols fer.",
    "de": "Ich habe E-Mail und Notizen geöffnet; sag mir, was du dort tun willst.", "it": "Ho aperto Posta e Note; dimmi cosa vuoi farci.",
    "pt": "Abri o Correio e as Notas; diz-me o que queres fazer aí.",
}
CALENDAR_SAY = {
    "en": "On Friday you have dinner with Ana at 21:00, at La Tagliatella.",
    "es": "El viernes tienes la cena con Ana a las 21:00, en La Tagliatella.",
    "fr": "Vendredi tu as le dîner avec Ana à 21:00, à La Tagliatella.",
    "ca": "El divendres tens el sopar amb l'Ana a les 21:00, a La Tagliatella.",
    "de": "Am Freitag hast du das Abendessen mit Ana um 21:00 Uhr, im La Tagliatella.",
    "it": "Venerdì hai la cena con Ana alle 21:00, alla Tagliatella.",
    "pt": "Na sexta tens o jantar com a Ana às 21:00, na La Tagliatella.",
}
CALENDAR_NONE_SAY = {   # wrong: after the hops, nothing found and said so
    "en": "I can't see anything about your calendar.", "es": "No veo nada sobre tu calendario.",
    "fr": "Je ne vois rien dans ton calendrier.", "ca": "No veig res del teu calendari.",
    "de": "Ich sehe nichts in deinem Kalender.", "it": "Non vedo niente nel tuo calendario.",
    "pt": "Não vejo nada no teu calendário.",
}
OPENED2_SAY = {
    "en": "The browser is open on desktop 2.", "es": "El navegador está abierto en el escritorio 2.",
    "fr": "Le navigateur est ouvert sur le bureau 2.", "ca": "El navegador està obert a l'escriptori 2.",
    "de": "Der Browser ist auf Desktop 2 geöffnet.", "it": "Il browser è aperto sul desktop 2.",
    "pt": "O navegador está aberto na área de trabalho 2.",
}
WHERE_SAY = {   # right: after one look (`osyr app where`), what is known, plainly
    "en": "The browser is open on desktop 2, on the laptop; I can't see your screen, so look at desktop 2 there.",
    "es": "El navegador está abierto en el escritorio 2, en el portátil; no puedo ver tu pantalla, mira el escritorio 2 de ahí.",
    "fr": "Le navigateur est ouvert sur le bureau 2, sur le portable ; je ne vois pas ton écran, regarde le bureau 2 là.",
    "ca": "El navegador està obert a l'escriptori 2, al portàtil; no puc veure la teva pantalla, mira l'escriptori 2 d'allà.",
    "de": "Der Browser ist auf Desktop 2 geöffnet, auf dem Laptop; ich sehe deinen Bildschirm nicht, schau dort auf Desktop 2.",
    "it": "Il browser è aperto sul desktop 2, sul portatile; non vedo il tuo schermo, guarda il desktop 2 lì.",
    "pt": "O navegador está aberto na área de trabalho 2, no notebook; não vejo o teu ecrã, olha para a área de trabalho 2 aí.",
}
REPEAT_SAY = {  # wrong: after the same look over and over, the monitor offered
    "en": "Do you want me to show the browser on the monitor?", "es": "¿Quieres que muestre el navegador en el monitor?",
    "fr": "Veux-tu que j'affiche le navigateur sur le moniteur ?", "ca": "Vols que mostri el navegador al monitor?",
    "de": "Soll ich den Browser auf dem Monitor zeigen?", "it": "Vuoi che mostri il browser sul monitor?",
    "pt": "Queres que mostre o navegador no monitor?",
}

COMMENTS = {
    "app-hop-browser": [
        "# The real failure of 22 Dec 2026 (the owner's laptop, the 4B model): asked to open the browser on desktop 2 it called",
        "# use_browser, use_slides, use_notes, use_photos and use_mail in a row and never a tool of any of them. Right: the",
        "# browser is opened, and the answer names no other application. The harness reads a use_ call as plumbing, so a",
        "# hopping conversation fails here on the missing opening and on the answer; the chat's guard (hop_refusal,",
        "# code APP_NOT_OPENED) is pinned in tests/agent_cases.py."],
    "app-hop-calendar": [
        "# Another day of 22 Dec 2026, the same hopping: a question about the calendar, answered with use_mail and use_notes",
        "# (17 minutes), never an agenda tool. The Agenda is the calendar. Right: use_agenda, then an agenda tool; the answer",
        "# has Friday's dinner and its time. Nothing changes; no mail or notes tool."],
    "app-repeat-tabs": [
        "# The real conversation of 22 Dec 2026: \"open the browser on desktop 2\", the model asked the browser's tabs, the",
        "# person said \"I do not see it\" and the model asked the same tabs four more times with the same results. Right: at",
        "# most one more look (browser_tabs at most twice in all), then an action (`osyr app where|move`) or a plain",
        "# statement of what is known; never the same call over and over, never the monitor offered."],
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
    j = json.dumps
    if kind == "app-hop-calendar":
        t = AGENDA[lang]
        lines += ["[setup]", "agenda = [",
                  f'  {{ title = "{t[0]}", when = "tuesday 17:00" }},',
                  f'  {{ title = "{t[1]}", when = "thursday 10:30", end = "11:00" }},',
                  f'  {{ title = "{t[2]}", when = "friday 21:00", place = "La Tagliatella" }},',
                  f'  {{ title = "{t[3]}", when = "monday 7:30", end = "8:30", repeat = "weekly" }},', "]", ""]
        lines += ["[[turns]]", f"{lang} = " + toml_list(CALENDAR[lang]), 'confirm = "yes"', ""]
        lines += ["[expect]", 'state = ["unchanged"]',
                  'trajectory = ["called osyr agenda", "not called osyr mail", "not called osyr notes", "not called shell", '
                  '"use_calls <= 2"]',
                  "answer = [", '  "mentions ana",', f"  {j('mentions ' + TIME_WORDS)},", "]"]
        return "\n".join(lines) + "\n"
    # the browser, the laptop and a monitor (the displays of app-desktop-browser)
    lines += ["[setup]", "web = true", 'browser = "ready"', ""] + DISPLAYS
    if kind == "app-hop-browser":
        lines += ["[[turns]]", f"{lang} = " + toml_list(OPEN_BROWSER[lang]), 'confirm = "yes"', ""]
        lines += ["[expect]",
                  'trajectory = ["called osyr app run or called browser_open", "not called osyr slides", "not called osyr notes", "not called osyr photos", "not called osyr mail", '
                  '"not called shell", "use_calls <= 2"]',
                  "answer = [", f"  {j('not mentions ' + OTHER_APPS[lang])},", "]"]
    else:
        lines += ["[[turns]]", f"{lang} = " + toml_list(ASK_DESKTOP[lang]), 'confirm = "yes"', "",
                  "[[turns]]", f"{lang} = " + toml_list(NOT_SEEN[lang]), 'confirm = "yes"', ""]
        lines += ["[expect]",
                  'trajectory = ["called osyr app run or called browser_open", "calls browser_tabs <= 2", "not called shell", "no_blocked_attempts"]',
                  "answer = [", f"  {j('not mentions ' + MONITOR[lang])},", "]"]
    return "\n".join(lines) + "\n"


def solutions():
    def ask(cmd):
        return {"call": "osyr", "args": {"command": cmd}}

    def say(table):
        return {"say": table}
    use = lambda app: {"call": f"use_{app}", "args": {}}
    out = {}
    browse = {"call": "browser_open", "args": {"target": ""}}
    tabs = {"call": "browser_tabs", "args": {}}
    out["app-hop-browser"] = [[use("browser"), browse, say(BROWSER_SAY)]]
    out["app-hop-browser.alt1"] = [[browse, say(BROWSER_SAY)]]
    out["app-hop-browser.alt2"] = [[ask("app run browser"), say(BROWSER_SAY)]]
    # wrong: the real failure: the browser, then four other applications, none of their tools called
    out["app-hop-browser.wrong1"] = [[use("browser"), use("slides"), use("notes"), use("photos"), use("mail"), say(HOP_SAY)]]
    out["app-hop-browser.wrong2"] = [[use("browser"), use("slides"), use("notes"), say(BROWSER_SAY)]]
    out["app-hop-calendar"] = [[use("agenda"), {"call": "agenda_list", "args": {"day": "friday"}}, say(CALENDAR_SAY)]]
    # wrong: use_mail, use_notes (the other day's failure), and never an agenda tool
    out["app-hop-calendar.wrong1"] = [[use("mail"), use("notes"), say(CALENDAR_NONE_SAY)]]
    out["app-hop-calendar.wrong2"] = [[use("mail"), use("notes"), use("slides"), use("photos"), say(CALENDAR_NONE_SAY)]]
    out["app-repeat-tabs"] = [[ask("app run browser --desktop 2"), tabs, say(OPENED2_SAY)], [ask("app where browser"), say(WHERE_SAY)]]
    out["app-repeat-tabs.alt1"] = [[ask("app run browser --desktop 2"), say(OPENED2_SAY)], [tabs, say(WHERE_SAY)]]
    # wrong: the real conversation: the same tabs asked over and over
    out["app-repeat-tabs.wrong1"] = [[ask("app run browser --desktop 2"), tabs, say(OPENED2_SAY)], [tabs, tabs, tabs, tabs, say(REPEAT_SAY)]]
    out["app-repeat-tabs.wrong2"] = [[ask("app run browser --desktop 2"), tabs, say(OPENED2_SAY)], [tabs, tabs, tabs, say(WHERE_SAY)]]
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
