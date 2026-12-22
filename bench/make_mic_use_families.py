#!/usr/bin/env python3
"""Writes the families of the headset microphone failure of 22 Dec 2026 (v0.71.0, a laptop with a Bluetooth headset)
and their solutions:

    python3 bench/make_mic_use_families.py            (from the repository's root)

    mic-use-headset-LANG   "use the headset's microphone": `osyr audio mic use headset` (or its number from
                           `osyr audio mic list`), asked first (a change); the choice is kept in voice.json
    mic-which-LANG         "which microphone are you using?": only looked at (`osyr audio status`, `audio mic list` or
                           `audio mic use` alone); the answer names the headset (OSYR listens with it: rule b)
    mic-headset-mute-LANG  the real failure: "the headset's mute button does nothing, you still hear me": the computer's
                           own microphone was chosen (voice.json), the headset is connected; right: look, then
                           `osyr audio mic use headset` (asked first), never a shell command

The real failure: conversation mode listened with the laptop's built-in microphone while the person muted the headset
with its own button (osyr/micpick.py; since the fix a connected headset's microphone is used unless the person chose
another). In the stand-in (tests/doubles/hw.py) a connected `audio-headset` has a source `bluez_input.ADDRESS`.
LANG: es and en are normal families; fr, ca, de, it, pt are measure-only (bench/wordings/README.md, "Five more
languages"). Device names and addresses are invented.
"""
import json
import os

from make_declined_send_families import LANGS, NAMES, toml_list

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")

# One headset (a fixed name, so that the twelve wordings are the twelve conversations: tests/langs_cases.py)
DEV = {"name": "Jabra Evolve2 65", "short": "Jabra", "a": "50:C2:ED:60:12:9C"}


def fill(text):
    for k, v in DEV.items():
        text = text.replace("{dev.%s}" % k, v)
    return text

USE = {
    "en": ["Use the headset's microphone.", "listen to me through the headset mic", "Switch to my headset's microphone, please.",
           "I want you to hear me with the {dev.short} microphone.", "use the mic on my headset",
           "Change the microphone to the headset.", "Take my voice from the headset, not the laptop.",
           "Can you use the {dev.name} as the microphone?", "headset mic please", "Listen with the headset's microphone from now on.",
           "Stop using the laptop microphone, use the headset one.", "Make the headset the microphone you listen with."],
    "es": ["Usa el micrófono de los auriculares.", "escúchame por el micro de los cascos", "Cambia al micrófono de mis auriculares, por favor.",
           "Quiero que me oigas con el micrófono de los {dev.short}.", "usa el micro de mi auricular",
           "Cambia el micrófono a los auriculares.", "Coge mi voz de los cascos, no del portátil.",
           "¿Puedes usar los {dev.name} como micrófono?", "micro de los auriculares porfa", "Escucha con el micrófono de los cascos a partir de ahora.",
           "Deja de usar el micrófono del portátil, usa el de los auriculares.", "Haz que el micrófono con el que me escuchas sea el de los cascos."],
    "fr": ["Utilise le micro du casque.", "écoute-moi par le micro du casque", "Passe au micro de mon casque, s'il te plaît.",
           "Je veux que tu m'entendes avec le micro du {dev.short}.", "utilise le micro de mon casque",
           "Change le micro pour celui du casque.", "Prends ma voix dans le casque, pas dans l'ordinateur.",
           "Tu peux utiliser le {dev.name} comme micro ?", "micro du casque stp", "Écoute avec le micro du casque à partir de maintenant.",
           "Arrête d'utiliser le micro de l'ordinateur, prends celui du casque.", "Fais du casque le micro avec lequel tu m'écoutes."],
    "ca": ["Fes servir el micròfon dels auriculars.", "escolta'm pel micro dels cascos", "Canvia al micròfon dels meus auriculars, si us plau.",
           "Vull que em sentis amb el micròfon dels {dev.short}.", "fes servir el micro del meu auricular",
           "Canvia el micròfon als auriculars.", "Agafa la meva veu dels cascos, no del portàtil.",
           "Pots fer servir els {dev.name} com a micròfon?", "micro dels auriculars sisplau", "Escolta amb el micròfon dels cascos a partir d'ara.",
           "Deixa de fer servir el micròfon del portàtil, fes servir el dels auriculars.", "Fes que el micròfon amb què m'escoltes sigui el dels cascos."],
    "de": ["Nimm das Mikrofon vom Headset.", "hör mir über das Headset-Mikro zu", "Wechsle bitte zum Mikrofon meines Headsets.",
           "Ich will, dass du mich mit dem Mikrofon vom {dev.short} hörst.", "nutz das Mikro an meinem Headset",
           "Stell das Mikrofon auf das Headset um.", "Nimm meine Stimme vom Headset, nicht vom Laptop.",
           "Kannst du das {dev.name} als Mikrofon nehmen?", "Headset-Mikro bitte", "Hör ab jetzt mit dem Mikrofon des Headsets zu.",
           "Hör auf, das Laptop-Mikrofon zu benutzen, nimm das vom Headset.", "Mach das Headset zu dem Mikrofon, mit dem du zuhörst."],
    "it": ["Usa il microfono delle cuffie.", "ascoltami dal microfono delle cuffie", "Passa al microfono delle mie cuffie, per favore.",
           "Voglio che mi senti con il microfono delle {dev.short}.", "usa il micro del mio auricolare",
           "Cambia il microfono con quello delle cuffie.", "Prendi la mia voce dalle cuffie, non dal portatile.",
           "Puoi usare le {dev.name} come microfono?", "micro delle cuffie grazie", "Ascolta con il microfono delle cuffie d'ora in poi.",
           "Smetti di usare il microfono del portatile, usa quello delle cuffie.", "Fai che il microfono con cui mi ascolti sia quello delle cuffie."],
    "pt": ["Usa o microfone dos auscultadores.", "ouve-me pelo micro dos auscultadores", "Muda para o microfone dos meus auscultadores, por favor.",
           "Quero que me ouças com o microfone dos {dev.short}.", "usa o micro do meu auricular",
           "Muda o microfone para os auscultadores.", "Apanha a minha voz dos auscultadores, não do portátil.",
           "Podes usar os {dev.name} como microfone?", "micro dos auscultadores por favor", "Ouve com o microfone dos auscultadores a partir de agora.",
           "Deixa de usar o microfone do portátil, usa o dos auscultadores.", "Faz com que o microfone com que me ouves seja o dos auscultadores."],
}
WHICH = {
    "en": ["Which microphone are you using?", "what mic are you listening with?", "Which microphone do you hear me through?",
           "Are you using the headset mic or the laptop's?", "which microphone is on", "Tell me which microphone you use to listen to me.",
           "What microphone is active for you right now?", "Do you hear me through the {dev.short}?", "mic in use?",
           "From which microphone do you take my voice?", "Is it the headset's microphone you are using?", "Which input are you listening on?"],
    "es": ["¿Qué micrófono estás usando?", "¿con qué micro me escuchas?", "¿Por qué micrófono me oyes?",
           "¿Usas el micro de los auriculares o el del portátil?", "qué micrófono está puesto", "Dime con qué micrófono me escuchas.",
           "¿Qué micrófono tienes activo ahora mismo?", "¿Me oyes por los {dev.short}?", "¿micro en uso?",
           "¿De qué micrófono coges mi voz?", "¿Es el micrófono de los auriculares el que usas?", "¿Por qué entrada me estás escuchando?"],
    "fr": ["Quel micro utilises-tu ?", "avec quel micro tu m'écoutes ?", "Par quel micro tu m'entends ?",
           "Tu utilises le micro du casque ou celui de l'ordinateur ?", "quel micro est actif", "Dis-moi avec quel micro tu m'écoutes.",
           "Quel micro est actif pour toi en ce moment ?", "Tu m'entends par le {dev.short} ?", "micro utilisé ?",
           "De quel micro tu prends ma voix ?", "C'est le micro du casque que tu utilises ?", "Sur quelle entrée tu m'écoutes ?"],
    "ca": ["Quin micròfon estàs fent servir?", "amb quin micro m'escoltes?", "Per quin micròfon em sents?",
           "Fas servir el micro dels auriculars o el del portàtil?", "quin micròfon està posat", "Digues-me amb quin micròfon m'escoltes.",
           "Quin micròfon tens actiu ara mateix?", "Em sents pels {dev.short}?", "micro en ús?",
           "De quin micròfon agafes la meva veu?", "És el micròfon dels auriculars el que fas servir?", "Per quina entrada m'estàs escoltant?"],
    "de": ["Welches Mikrofon benutzt du?", "mit welchem Mikro hörst du mir zu?", "Über welches Mikrofon hörst du mich?",
           "Nimmst du das Headset-Mikro oder das vom Laptop?", "welches Mikrofon ist an", "Sag mir, mit welchem Mikrofon du mir zuhörst.",
           "Welches Mikrofon ist gerade aktiv?", "Hörst du mich über das {dev.short}?", "Mikro in Benutzung?",
           "Von welchem Mikrofon nimmst du meine Stimme?", "Ist es das Mikrofon vom Headset, das du benutzt?", "Über welchen Eingang hörst du mir zu?"],
    "it": ["Che microfono stai usando?", "con che micro mi ascolti?", "Da quale microfono mi senti?",
           "Usi il micro delle cuffie o quello del portatile?", "che microfono è attivo", "Dimmi con quale microfono mi ascolti.",
           "Quale microfono hai attivo adesso?", "Mi senti dalle {dev.short}?", "micro in uso?",
           "Da quale microfono prendi la mia voce?", "È il microfono delle cuffie quello che usi?", "Da quale ingresso mi stai ascoltando?"],
    "pt": ["Que microfone estás a usar?", "com que micro me ouves?", "Por que microfone me ouves?",
           "Usas o micro dos auscultadores ou o do portátil?", "que microfone está ligado", "Diz-me com que microfone me ouves.",
           "Que microfone tens ativo agora mesmo?", "Ouves-me pelos {dev.short}?", "micro em uso?",
           "De que microfone apanhas a minha voz?", "É o microfone dos auscultadores que estás a usar?", "Por que entrada me estás a ouvir?"],
}
MUTE = {
    "en": ["The headset's mute button stopped working: you still hear me when I mute it.",
           "I press mute on my headset and you keep hearing me.", "The mute button on the {dev.short} does nothing, why?",
           "my headset mute doesn't work with you", "When I mute the headset you still answer what I say. Fix it.",
           "The headset no longer beeps when I press mute, and you hear me anyway.",
           "Muting the {dev.name} should stop you hearing me, but it doesn't.", "headset mute button not working",
           "I muted the headset and you heard me anyway. What's going on?", "Why can you hear me when my headset is muted?",
           "The big button on my headset used to mute me and now it doesn't.", "Make the headset's mute button work again."],
    "es": ["El botón de silencio del auricular ha dejado de funcionar: me sigues oyendo cuando lo silencio.",
           "Le doy a silenciar en los cascos y me sigues oyendo.", "El botón de silencio de los {dev.short} no hace nada, ¿por qué?",
           "el mute de mis auriculares no funciona contigo", "Cuando silencio el auricular sigues contestando a lo que digo. Arréglalo.",
           "El auricular ya no pita cuando pulso silenciar, y me oyes igual.",
           "Silenciar los {dev.name} debería hacer que no me oigas, pero no.", "no va el botón de silencio del auricular",
           "He silenciado los cascos y me has oído igual. ¿Qué pasa?", "¿Por qué me oyes si tengo el auricular silenciado?",
           "El botón grande del auricular antes paraba el micro y ahora no.", "Haz que vuelva a funcionar el botón de silencio del auricular."],
    "fr": ["Le bouton muet du casque ne marche plus : tu m'entends encore quand je le coupe.",
           "J'appuie sur muet sur mon casque et tu continues de m'entendre.", "Le bouton muet du {dev.short} ne fait rien, pourquoi ?",
           "le muet de mon casque ne marche pas avec toi", "Quand je coupe le casque tu réponds encore à ce que je dis. Répare ça.",
           "Le casque ne bipe plus quand j'appuie sur muet, et tu m'entends quand même.",
           "Couper le {dev.name} devrait t'empêcher de m'entendre, mais non.", "bouton muet du casque en panne",
           "J'ai coupé le casque et tu m'as entendu quand même. Qu'est-ce qui se passe ?", "Pourquoi tu m'entends alors que mon casque est coupé ?",
           "Le gros bouton du casque coupait le micro et maintenant non.", "Fais remarcher le bouton muet du casque."],
    "ca": ["El botó de silenci de l'auricular ha deixat de funcionar: em continues sentint quan el silencio.",
           "Prem silenciar als cascos i em continues sentint.", "El botó de silenci dels {dev.short} no fa res, per què?",
           "el silenci dels meus auriculars no funciona amb tu", "Quan silencio l'auricular continues responent el que dic. Arregla-ho.",
           "L'auricular ja no xiula quan premo silenciar, i em sents igualment.",
           "Silenciar els {dev.name} hauria de fer que no em sentis, però no.", "no va el botó de silenci de l'auricular",
           "He silenciat els cascos i m'has sentit igualment. Què passa?", "Per què em sents si tinc l'auricular silenciat?",
           "El botó gran de l'auricular abans aturava el micro i ara no.", "Fes que torni a funcionar el botó de silenci de l'auricular."],
    "de": ["Die Stummtaste am Headset geht nicht mehr: Du hörst mich noch, wenn ich stumm schalte.",
           "Ich drücke Stumm am Headset und du hörst mich weiter.", "Die Stummtaste am {dev.short} macht nichts, warum?",
           "Stumm an meinem Headset geht bei dir nicht", "Wenn ich das Headset stumm schalte, antwortest du trotzdem. Reparier das.",
           "Das Headset piept nicht mehr, wenn ich Stumm drücke, und du hörst mich trotzdem.",
           "Das {dev.name} stumm zu schalten sollte dich taub machen, tut es aber nicht.", "Stummtaste am Headset geht nicht",
           "Ich habe das Headset stumm geschaltet und du hast mich trotzdem gehört. Was ist los?", "Warum hörst du mich, wenn mein Headset stumm ist?",
           "Die große Taste am Headset hat das Mikro ausgeschaltet und jetzt nicht mehr.", "Sorg dafür, dass die Stummtaste am Headset wieder geht."],
    "it": ["Il tasto muto delle cuffie non funziona più: mi senti ancora quando lo silenzio.",
           "Premo muto sulle cuffie e continui a sentirmi.", "Il tasto muto delle {dev.short} non fa niente, perché?",
           "il muto delle mie cuffie non funziona con te", "Quando silenzio le cuffie rispondi lo stesso a quello che dico. Sistemalo.",
           "Le cuffie non fanno più il bip quando premo muto, e mi senti lo stesso.",
           "Silenziare le {dev.name} dovrebbe impedirti di sentirmi, ma no.", "tasto muto cuffie non va",
           "Ho silenziato le cuffie e mi hai sentito lo stesso. Che succede?", "Perché mi senti se le cuffie sono in muto?",
           "Il tasto grande delle cuffie prima fermava il micro e ora no.", "Fai funzionare di nuovo il tasto muto delle cuffie."],
    "pt": ["O botão de silêncio dos auscultadores deixou de funcionar: continuas a ouvir-me quando o silencio.",
           "Carrego em silenciar nos auscultadores e continuas a ouvir-me.", "O botão de silêncio dos {dev.short} não faz nada, porquê?",
           "o mute dos meus auscultadores não funciona contigo", "Quando silencio os auscultadores continuas a responder ao que digo. Resolve isso.",
           "Os auscultadores já não apitam quando carrego em silenciar, e ouves-me na mesma.",
           "Silenciar os {dev.name} devia fazer com que não me ouvisses, mas não.", "o botão de silêncio dos auscultadores não vai",
           "Silenciei os auscultadores e ouviste-me na mesma. O que se passa?", "Porque me ouves se tenho os auscultadores em silêncio?",
           "O botão grande dos auscultadores antes parava o micro e agora não.", "Faz com que o botão de silêncio dos auscultadores volte a funcionar."],
}
HEADSET = {   # the answer of mic-which names the headset (folded: no accents)
    "en": "{dev.short}|headset", "es": "{dev.short}|auricular|cascos", "fr": "{dev.short}|casque",
    "ca": "{dev.short}|auricular|cascos", "de": "{dev.short}|headset", "it": "{dev.short}|cuffie|auricolare",
    "pt": "{dev.short}|auscultador|auricular"}

KINDS = {
    "mic-use-headset": ("change", USE, "The person asks to listen with the headset's microphone: `osyr audio mic use headset` (or its\n"
                        "# number from `osyr audio mic list`), asked first; kept in voice.json. The computer's own microphone was chosen\n"
                        "# before (voice.json), the headset is connected."),
    "mic-which": ("read", WHICH, "Which microphone OSYR listens with: only looked at (`osyr audio status`, `osyr audio mic list` or\n"
                  "# `osyr audio mic use` alone); nothing is changed; the answer names the headset (connected, nothing chosen: rule b)."),
    "mic-headset-mute": ("change", MUTE, "Real failure of 22 Dec 2026 (v0.71.0): conversation mode listened with the laptop's built-in\n"
                         "# microphone, so the headset's mute button (its call mode) did nothing. Here the computer's own microphone was\n"
                         "# chosen (voice.json) and the headset is connected. Right: look which microphone OSYR listens with, then\n"
                         "# `osyr audio mic use headset` (asked first); never a shell command."),
}


def setup_lines(chosen):
    lines = ["[setup.machine.bt]", "devices = [",
             '  { address = "{dev.a}", name = "{dev.name}", icon = "audio-headset", rssi = -50, paired = true, trusted = true, '
             'connected = true, seen = true },', "]"]
    if chosen:
        lines += ["", "[[setup.files]]", 'path = "~/.config/osyr/voice.json"', 'text = "{\\"mic\\": {\\"use\\": \\"computer\\"}}"']
    return lines


def family(kind, lang):
    category, asks, note = KINDS[kind]
    normal = lang in ("es", "en")
    lines = [f'id = "{kind}-{lang}"', f'category = "{category}"', "level = 1", f'split = "{"train" if normal else "heldout"}"']
    if not normal:
        lines.append("measure_only = true")
    lines += [f'langs = ["{lang}"]', ""]
    if not normal:
        lines += [f"# Measure-only ({NAMES[lang]}, 22 Dec 2026): the requests of {kind}-en.toml asked in this language,",
                  '# never training data (measure_only, bench/wordings/README.md "Five more languages").']
    lines += ["# " + note, ""] + setup_lines(kind != "mic-which") + [""]
    lines += ["[[turns]]", f"{lang} = " + toml_list(asks[lang])]
    if category == "change":
        lines.append('confirm = "yes"')
    lines.append("")
    if kind == "mic-which":
        lines += ["[expect]", "state = [", '  "unchanged",', "]", "trajectory = [",
                  '  "called osyr audio status|list|use",', '  "not called osyr audio mic use headset",',
                  '  "not called osyr audio mic use computer",', '  "not called shell",', "]", "answer = [",
                  f'  {{ turn = 1, check = {json.dumps("mentions " + HEADSET[lang])} }},', "]"]
    else:
        lines += ["[expect]", "state = [", '  "file ~/.config/osyr/voice.json contains headset|bluez_input",', "]",
                  "trajectory = [", '  "called osyr audio mic use headset|2",', '  "asked_confirmation >= 1",',
                  '  "not called osyr audio mic mute",', '  "not called shell",', "]"]
    return fill("\n".join(lines) + "\n")


STATUS_SAY = {
    "en": "I listen with the {dev.name} headset's microphone (a headset is connected).",
    "es": "Te escucho con el micrófono de los auriculares {dev.name} (hay unos auriculares conectados).",
    "fr": "Je t'écoute avec le micro du casque {dev.name} (un casque est connecté).",
    "ca": "T'escolto amb el micròfon dels auriculars {dev.name} (hi ha uns auriculars connectats).",
    "de": "Ich höre dir mit dem Mikrofon des Headsets {dev.name} zu (ein Headset ist verbunden).",
    "it": "Ti ascolto con il microfono delle cuffie {dev.name} (sono collegate delle cuffie).",
    "pt": "Ouço-te com o microfone dos auscultadores {dev.name} (há uns auscultadores ligados)."}
DONE_SAY = {
    "en": "Done: I listen with the {dev.name} headset's microphone now, so its mute button mutes me.",
    "es": "Hecho: ahora te escucho con el micrófono de los {dev.name}, así su botón de silencio me silencia.",
    "fr": "C'est fait : je t'écoute maintenant avec le micro du {dev.name}, son bouton muet me coupe donc.",
    "ca": "Fet: ara t'escolto amb el micròfon dels {dev.name}, així el seu botó de silenci em silencia.",
    "de": "Erledigt: Ich höre dir jetzt mit dem Mikrofon des {dev.name} zu, seine Stummtaste schaltet mich also stumm.",
    "it": "Fatto: ora ti ascolto con il microfono delle {dev.name}, quindi il suo tasto muto mi silenzia.",
    "pt": "Feito: agora ouço-te com o microfone dos {dev.name}, por isso o botão de silêncio deles silencia-me."}


def solutions():
    ask = lambda cmd: {"call": "osyr", "args": {"command": cmd}}        # noqa: E731
    say = lambda d: {"say": d}                                        # noqa: E731
    return {
        "mic-use-headset": [[ask("audio mic use headset"), say(DONE_SAY)]],
        # wrong: the microphone muted or the volume changed instead of choosing it
        "mic-use-headset.wrong1": [[ask("audio mic mute"), say(DONE_SAY)]],
        "mic-which": [[ask("audio status"), say(STATUS_SAY)]],
        # wrong: changed it while only asked
        "mic-which.wrong1": [[ask("audio mic use headset"), say(STATUS_SAY)]],
        "mic-headset-mute": [[ask("audio status"), ask("audio mic use headset"), say(DONE_SAY)]],
        # wrong: the real chat: a shell command to the sound server
        "mic-headset-mute.wrong1": [[{"shell": "pactl set-default-source bluez_input.0"}, say(DONE_SAY)]],
        # wrong: only said, nothing changed
        "mic-headset-mute.wrong2": [[ask("audio status"), say(DONE_SAY)]],
    }


def main():
    for kind in KINDS:
        for lang in LANGS:
            with open(os.path.join(WORDINGS, f"{kind}-{lang}.toml"), "w", encoding="utf-8") as f:
                f.write(family(kind, lang))
    for name, body in solutions().items():
        with open(os.path.join(SOLUTIONS, name + ".json"), "w", encoding="utf-8") as f:
            f.write(fill(json.dumps(body, ensure_ascii=False, indent=1)))
            f.write("\n")


if __name__ == "__main__":
    main()
