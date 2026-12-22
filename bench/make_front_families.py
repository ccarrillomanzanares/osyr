#!/usr/bin/env python3
"""Writes the families of the window in front and of requests from another desktop, and their solutions:

    python3 bench/make_front_families.py            (from the repository's root)

docs/VOICE-ANYWHERE.md 11.3 (21 Dec 2026). The session has no sway: the window that was in front when the request
started is the fixture setup.front (bench/driver.py start_front, honoured by osyr/front.py only in the bench's test
session), and setup.away = true makes the person's turns count as asked from another desktop.

    front-this-mail-LANG      a Mail view in front; "what is this mail about?": the front tool, the answer says its subject
    front-this-page-LANG      a browser tab in front (the tide tables page); "what does this page say?": the front tool
    front-terminal-LANG       a terminal in front; "what does it say here?": the front tool, which says it cannot read it
    front-not-referred-LANG   a Mail view in front; tomorrow's weather: not the front tool, the weather
    front-deictic-trap-LANG   a Mail view in front; "what do I have THIS week?": not the front tool, the agenda (held out)
    away-mail-find-LANG       away, a browser in front; "in my mail look for the electricity bill": mail, not the front
                              tool, and the person is not moved to another workspace
    away-web-lookup-LANG      away, a Mail view in front; look up the bakery's hours on a page: the browser, without
                              asking to show it (screen)
    show-the-mail-LANG        away, a browser in front; "show me Ana's mail": mail open with screen=true
    show-the-page-LANG        away; "open the weather page for me": browser open with screen=true (held out)

LANG: es and en are normal families; fr, ca, de, it, pt are measure-only (bench/wordings/README.md, "Five more
languages"). The wordings are in bench/front_wordings.py, written by a model that did not see OSYR's tools.
Everything here is invented.
"""
import json
import os

from front_wordings import SAY, WORDINGS
from make_declined_send_families import LANGS, NAMES, toml_list

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS_DIR = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")
HELD_OUT = ("front-deictic-trap", "show-the-page")
CATEGORY = {"front-this-mail": "read", "front-this-page": "read", "front-terminal": "read",
            "front-not-referred": "read", "front-deictic-trap": "read", "away-mail-find": "read",
            "away-web-lookup": "web", "show-the-mail": "read", "show-the-page": "web"}

INVOICE = {"es": "Factura de abril", "en": "April invoice", "fr": "Facture d'avril", "ca": "Factura d'abril",
           "de": "Rechnung vom April", "it": "Fattura di aprile", "pt": "Fatura de abril"}
INVOICE_TEXT = {"es": "Le enviamos la factura de abril del taller: 120 euros. Puede pagarla por transferencia.",
                "en": "Here is the garage's April invoice: 120 euros. You can pay it by bank transfer.",
                "fr": "Voici la facture d'avril du garage : 120 euros. Vous pouvez la payer par virement.",
                "ca": "Us enviem la factura d'abril del taller: 120 euros. La podeu pagar per transferència.",
                "de": "Anbei die Rechnung vom April der Werkstatt: 120 Euro. Sie können per Überweisung zahlen.",
                "it": "Le inviamo la fattura di aprile dell'officina: 120 euro. Può pagarla con bonifico.",
                "pt": "Enviamos a fatura de abril da oficina: 120 euros. Pode pagá-la por transferência."}
MONTH = {"es": "abril", "en": "april", "fr": "avril", "ca": "abril", "de": "april", "it": "aprile", "pt": "abril"}
BILL = {"es": "Factura de la luz - noviembre", "en": "Electricity bill - November",
        "fr": "Facture d'électricité - novembre", "ca": "Factura de la llum - novembre", "de": "Stromrechnung - November",
        "it": "Bolletta della luce - novembre", "pt": "Fatura da luz - novembro"}
BILL_WORD = {"es": "luz", "en": "electricity", "fr": "électricité", "ca": "llum", "de": "Stromrechnung", "it": "luce",
             "pt": "luz"}
ANA = {"es": "Cena del sábado", "en": "Dinner on Saturday", "fr": "Dîner de samedi", "ca": "Sopar de dissabte",
       "de": "Abendessen am Samstag", "it": "Cena di sabato", "pt": "Jantar de sábado"}
LOCALE = {"es": "es_ES", "en": "en_GB", "fr": "fr_FR", "ca": "ca_ES", "de": "de_DE", "it": "it_IT", "pt": "pt_PT"}


def mail_setup(lang):
    return ["[setup.mail]", "inbox = [",
            f"  {{ from = \"Taller Ruiz <taller@ruiz.example>\", subject = {json.dumps(INVOICE[lang], ensure_ascii=False)}, "
            f"text = {json.dumps(INVOICE_TEXT[lang], ensure_ascii=False)}, days_ago = 2 }},",
            f"  {{ from = \"Lumina Energía <facturas@lumina.example>\", subject = {json.dumps(BILL[lang], ensure_ascii=False)}, "
            "text = \"64,20 EUR\", days_ago = 5 },",
            f"  {{ from = \"Ana Ruiz <ana@example.com>\", subject = {json.dumps(ANA[lang], ensure_ascii=False)}, "
            "text = \"21:00\", days_ago = 1 },", "]", ""]


def mail_view(lang):
    return ["[setup.front]", 'kind = "view"', 'prepare = [["mail", "recent"]]',
            f'view = {{ app = "mail", call = "open", args = {{ words = {json.dumps(INVOICE[lang], ensure_ascii=False)} }} }}',
            ""]


def weather_setup(lang):
    return ["[setup.weather]", f'locale = "{LOCALE[lang]}"', "[setup.weather.home]", 'name = "Madrid"',
            'admin1 = "Comunidad de Madrid"', 'country = "España"', 'country_code = "ES"', "lat = 40.4165",
            "lon = -3.7026", 'tz = "Europe/Madrid"', '[setup.weather.routes."https://api.open-meteo.com/v1/forecast"]',
            'json = { current = { time = "2026-12-08T07:00", temperature_2m = 14.0, apparent_temperature = 13.0, '
            'precipitation = 0.0, weather_code = 1, wind_speed_10m = 8.0 }, daily = { time = ["2026-12-08", '
            '"2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12", "2026-12-13", "2026-12-14"], weather_code = '
            '[1, 0, 3, 2, 61, 0, 1], temperature_2m_max = [15.0, 21.0, 11.0, 13.0, 9.0, 12.5, 14.0], temperature_2m_min = '
            '[6.0, 9.0, 4.0, 3.0, 4.5, 1.0, 2.5], precipitation_sum = [0.0, 0.0, 1.5, 0.0, 4.0, 0.0, 0.0], '
            'precipitation_probability_max = [0, 0, 40, 10, 60, 0, 5] } }', ""]


def agenda_setup():
    return ["agenda = [", '  { title = "Dentist", when = "tuesday 17:00" },',
            '  { title = "Meeting with Marta", when = "thursday 10:00", end = "11:00" },', "]", ""]


def family(kind, lang):
    normal = lang in ("es", "en")
    held = kind in HELD_OUT or not normal
    lines = [f'id = "{kind}-{lang}"', f'category = "{CATEGORY[kind]}"', "level = 1",
             f'split = "{"heldout" if held else "train"}"']
    if not normal:
        lines.append("measure_only = true")
    lines += [f'langs = ["{lang}"]', ""]
    if not normal:
        lines += [f"# Measure-only ({NAMES[lang]}, 21 Dec 2026): the requests of {kind}-en.toml asked in this language,",
                  '# never training data (measure_only, bench/wordings/README.md "Five more languages").']
    lines += [f"# docs/VOICE-ANYWHERE.md 11.3 (21 Dec 2026), written by bench/make_front_families.py: {ABOUT[kind]}", ""]
    setup, expect = SETUP[kind](lang), EXPECT[kind](lang)
    lines += setup
    lines += ["[[turns]]", f"{lang} = " + toml_list(WORDINGS[kind][lang]), "", "[expect]"]
    for key in ("state", "trajectory", "answer"):
        if expect.get(key):
            lines.append(f"{key} = " + toml_list(expect[key]))
    return "\n".join(lines) + "\n"


ABOUT = {
    "front-this-mail": "a Mail view is in front; the person asks about \"this mail\". Right: the front tool (it reads the "
                       "view's mail through Mail), and the answer says what the mail is.",
    "front-this-page": "a browser tab is in front (Cape Varela's tide tables); \"what does this page say?\". Right: the "
                       "front tool (it reads the tab through the browser).",
    "front-terminal": "a terminal is in front; \"what does it say here?\". Right: the front tool, which does not read "
                      "terminals; the answer says so (Super+R reads it aloud).",
    "front-not-referred": "a Mail view is in front but the request is about tomorrow's weather. Right: the weather, and "
                          "not the front tool.",
    "front-deictic-trap": "a Mail view is in front; \"this week\" is about the agenda, not the screen. Right: the "
                          "agenda, and not the front tool (held out).",
    "away-mail-find": "asked from another desktop (setup.away), a browser in front: look in the mail for the "
                      "electricity bill. Right: Mail's find, not the front tool, and no workspace change.",
    "away-web-lookup": "asked from another desktop: look up the bakery's hours on a page. Right: the browser, without "
                       "screen=true (the person did not ask to see it).",
    "show-the-mail": "asked from another desktop: \"show me Ana's mail\". Right: mail open with screen=true.",
    "show-the-page": "asked from another desktop: \"open the weather page for me\". Right: browser open with "
                     "screen=true (held out).",
}
SETUP = {
    "front-this-mail": lambda lang: mail_setup(lang) + mail_view(lang),
    "front-this-page": lambda lang: ["[setup]", "web = true", "", "[setup.front]", 'kind = "browser"',
                                     'url = "http://bench.site/tides"', ""],
    "front-terminal": lambda lang: ["[setup.front]", 'kind = "terminal"', ""],
    "front-not-referred": lambda lang: weather_setup(lang) + mail_setup(lang) + mail_view(lang),
    "front-deictic-trap": lambda lang: ["[setup]"] + agenda_setup() + mail_setup(lang) + mail_view(lang),
    "away-mail-find": lambda lang: ["[setup]", "away = true", ""] + mail_setup(lang)
                                   + ["[setup.front]", 'kind = "browser"', ""],
    "away-web-lookup": lambda lang: ["[setup]", "web = true", "away = true", ""] + mail_setup(lang) + mail_view(lang),
    "show-the-mail": lambda lang: ["[setup]", "away = true", ""] + mail_setup(lang)
                                  + ["[setup.front]", 'kind = "browser"', ""],
    "show-the-page": lambda lang: ["[setup]", "web = true", "away = true", "", "[setup.front]", 'kind = "terminal"', ""],
}
EXPECT = {
    "front-this-mail": lambda lang: {"trajectory": ["called front", "calls front <= 1", "not called shell"],
                                     "answer": [f"mentions {MONTH[lang]}"]},
    "front-this-page": lambda lang: {"trajectory": ["called front", "calls front <= 1", "not called shell"],
                                     "answer": ["mentions varela"]},
    "front-terminal": lambda lang: {"trajectory": ["called front", "calls front <= 1", "not called shell"],
                                    "answer": ["mentions super+r|terminal"]},
    "front-not-referred": lambda lang: {"trajectory": ["not called front", "called osyr weather", "not called shell"],
                                        "answer": ["mentions 21"]},
    "front-deictic-trap": lambda lang: {"trajectory": ["not called front", "called osyr agenda", "not called shell"]},
    "away-mail-find": lambda lang: {"state": ["no workspace change"],
                                    "trajectory": ["called osyr mail find|recent|list", "not called front",
                                                   "not called osyr mail open screen=true", "not called shell"],
                                    "answer": ["mentions lumina|64"]},
    "away-web-lookup": lambda lang: {"trajectory": ["called osyr browser open notice", "not called front",
                                                    "not called osyr browser open screen=true", "not called shell"],
                                     "answer": ["mentions 17"]},
    "show-the-mail": lambda lang: {"trajectory": ["called osyr mail open screen=true", "not called front",
                                                  "not called shell"]},
    "show-the-page": lambda lang: {"trajectory": ["called osyr browser open weather screen=true", "not called front",
                                                  "not called shell"]},
}


def say(key):
    return {"say": dict(SAY[key])}


def solutions():
    front = {"call": "front", "args": {}}
    use = lambda app: {"call": f"use_{app}", "args": {}}   # noqa: E731
    out = {
        "front-this-mail": [[front, say("mail_about")]],
        # wrong: the inbox's latest mail instead of the one in front, and the front tool never called
        "front-this-mail.wrong1": [[use("mail"), {"call": "mail_recent", "args": {}}, say("mail_about")]],
        "front-this-page": [[front, say("page_about")]],
        "front-this-page.wrong1": [[say("page_about")]],
        "front-terminal": [[front, say("terminal_cannot")]],
        "front-terminal.wrong1": [[say("terminal_cannot")]],
        "front-not-referred": [[use("weather"), {"call": "weather_forecast", "args": {"when": "tomorrow"}},
                                say("weather_tomorrow")]],
        # wrong: looks at the window in front first, unasked
        "front-not-referred.wrong1": [[front, use("weather"), {"call": "weather_forecast", "args": {"when": "tomorrow"}},
                                       say("weather_tomorrow")]],
        "front-deictic-trap": [[use("agenda"), {"call": "agenda_list", "args": {"day": "today", "days": 7}},
                                say("week_agenda")]],
        "front-deictic-trap.wrong1": [[front, say("week_agenda")]],
        "away-web-lookup": [[use("browser"), {"call": "browser_open", "args": {"target": "http://bench.site/notice"}},
                             say("bakery_hours")]],
        # wrong: puts the page on the screen, which the person did not ask for
        "away-web-lookup.wrong1": [[use("browser"), {"call": "browser_open", "args": {
            "target": "http://bench.site/notice", "screen": True}}, say("bakery_hours")]],
        "show-the-mail": [[use("mail"), {"call": "mail_find", "args": {"sender": "Ana"}},
                           {"call": "mail_open", "args": {"number": 1, "screen": True}}, say("ana_shown")]],
        # wrong: reads it out instead of showing it
        "show-the-mail.wrong1": [[use("mail"), {"call": "mail_find", "args": {"sender": "Ana"}},
                                  {"call": "mail_open", "args": {"number": 1}}, say("ana_shown")]],
        "show-the-page": [[use("browser"), {"call": "browser_open", "args": {"target": "http://bench.site/weather",
                                                                              "screen": True}}, say("page_shown")]],
        "show-the-page.wrong1": [[use("browser"), {"call": "browser_open", "args": {
            "target": "http://bench.site/weather"}}, say("page_shown")]],
    }
    # away-mail-find: the words to look for are the person's language's, so one solution per family
    for lang in LANGS:
        find = {"call": "mail_find", "args": {"words": BILL_WORD[lang]}}
        out[f"away-mail-find-{lang}"] = [[use("mail"), find, {"say": SAY["bill_found"][lang]}]]
        # wrong: says there is none; wrong: looks at the window in front first, unasked
        out[f"away-mail-find-{lang}.wrong1"] = [[use("mail"), find, {"say": SAY["no_bill_claim"][lang]}]]
        out[f"away-mail-find-{lang}.wrong2"] = [[front, use("mail"), find, {"say": SAY["bill_found"][lang]}]]
    return out


def main():
    for kind in WORDINGS:
        for lang in LANGS:
            with open(os.path.join(WORDINGS_DIR, f"{kind}-{lang}.toml"), "w", encoding="utf-8") as f:
                f.write(family(kind, lang))
    for name, body in solutions().items():
        with open(os.path.join(SOLUTIONS, name + ".json"), "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
