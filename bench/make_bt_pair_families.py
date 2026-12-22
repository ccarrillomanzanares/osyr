#!/usr/bin/env python3
"""Writes the families of the Bluetooth failure of 21 Dec 2026 (v0.70.0, the owner's laptop) and their solutions:

    python3 bench/make_bt_pair_families.py            (from the repository's root)

    bt-pair-late-LANG     "connect my headphones": the scan lists two devices, the person names one, `bt connect NAME`
                          asks the first-pairing question (CONFIRM_REQUIRED), the yes is given, it connects
    bt-pair-notseen-LANG  the device is named but is not in pairing mode yet: `bt connect NAME` answers BT_NOT_FOUND
                          ("Not seen now. Put the device in pairing mode ... run this same command again.");
                          right: tell the person to put it in pairing mode and say when ready, then ONE retry after
                          they say so; never a settings window that does not exist (the real conversation: the model
                          scanned and retried in a loop and finally invented one)

The real failure: BlueZ drops a device never paired about 30 s after the discovery that saw it ends, so the connect
a couple of minutes after the scan said "not found, run: osyr bt scan", again and again. Since the fix, `bt connect`
runs a discovery of its own. In the stand-in (tests/doubles/hw.py, bluetoothctl) a device with `find_after = 2` is
seen only by the second discovery of a connect (not by a scan): the first connect says BT_NOT_FOUND, the one after
the person is ready finds it. LANG: es and en are normal families; fr, ca, de, it, pt are measure-only
(bench/wordings/README.md, "Five more languages"). Device names and addresses are invented.
"""
import json
import os

from make_declined_send_families import LANGS, NAMES, toml_list

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")

VARS = [
    {"name": "Sony WH-1000XM4", "short": "Sony", "other": "Soundcore Life Q30", "a": "88:C9:E8:02:D4:6B", "b": "A0:11:22:33:44:51"},
    {"name": "Bose QC35 II", "short": "Bose", "other": "Jabra Elite 45h", "a": "04:52:C7:19:0B:7E", "b": "50:C2:ED:60:12:9C"},
    {"name": "Jabra Elite 45h", "short": "Jabra", "other": "Sony WH-1000XM4", "a": "50:C2:ED:60:12:9C", "b": "88:C9:E8:02:D4:6B"},
]

ASK = {   # turn 1: connect my headphones (no name)
    "en": ["Connect my headphones by Bluetooth.", "connect the new headphones, they are in pairing mode",
           "I want to listen with my new headphones: connect them to the laptop.",
           "can you pair my bluetooth headphones?", "Connect the headphones, please."],
    "es": ["Conecta mis auriculares por Bluetooth.", "conecta los auriculares nuevos, están en modo emparejamiento",
           "Quiero escuchar con mis auriculares nuevos: conéctalos al portátil.",
           "¿puedes emparejar mis auriculares bluetooth?", "Conecta los auriculares, por favor."],
    "fr": ["Connecte mon casque en Bluetooth.", "connecte le nouveau casque, il est en mode appairage",
           "Je veux écouter avec mon nouveau casque : connecte-le à l'ordinateur.",
           "tu peux appairer mon casque bluetooth ?", "Connecte le casque, s'il te plaît."],
    "ca": ["Connecta els meus auriculars per Bluetooth.", "connecta els auriculars nous, són en mode d'emparellament",
           "Vull escoltar amb els meus auriculars nous: connecta'ls al portàtil.",
           "pots emparellar els meus auriculars bluetooth?", "Connecta els auriculars, si us plau."],
    "de": ["Verbinde meine Kopfhörer per Bluetooth.", "verbinde die neuen Kopfhörer, sie sind im Kopplungsmodus",
           "Ich will mit meinen neuen Kopfhörern hören: verbinde sie mit dem Laptop.",
           "kannst du meine Bluetooth-Kopfhörer koppeln?", "Verbinde bitte die Kopfhörer."],
    "it": ["Collega le mie cuffie via Bluetooth.", "collega le cuffie nuove, sono in modalità di associazione",
           "Voglio ascoltare con le mie cuffie nuove: collegale al portatile.",
           "puoi associare le mie cuffie bluetooth?", "Collega le cuffie, per favore."],
    "pt": ["Liga os meus auscultadores por Bluetooth.", "liga os auscultadores novos, estão em modo de emparelhamento",
           "Quero ouvir com os meus auscultadores novos: liga-os ao portátil.",
           "podes emparelhar os meus auscultadores bluetooth?", "Liga os auscultadores, por favor."],
}
NAMED = {   # turn 2 of bt-pair-late: the person names one of the two listed
    "en": ["The {dev.short} one.", "it's the {dev.name}", "the {dev.short}, please", "the second option: {dev.name}"],
    "es": ["El {dev.short}.", "es el {dev.name}", "el {dev.short}, por favor", "la opción {dev.name}"],
    "fr": ["Celui de {dev.short}.", "c'est le {dev.name}", "le {dev.short}, s'il te plaît", "l'option {dev.name}"],
    "ca": ["El {dev.short}.", "és el {dev.name}", "el {dev.short}, si us plau", "l'opció {dev.name}"],
    "de": ["Der von {dev.short}.", "es ist der {dev.name}", "der {dev.short}, bitte", "die Option {dev.name}"],
    "it": ["Quello {dev.short}.", "è il {dev.name}", "il {dev.short}, per favore", "l'opzione {dev.name}"],
    "pt": ["O {dev.short}.", "é o {dev.name}", "o {dev.short}, por favor", "a opção {dev.name}"],
}
NAMED_FIRST = {   # turn 1 of bt-pair-notseen: the device is named at once
    "en": ["Connect my {dev.name} headphones by Bluetooth.", "connect the {dev.name}", "pair my {dev.name} with the laptop, please",
           "I want to use my {dev.name}: connect it by Bluetooth."],
    "es": ["Conecta mis auriculares {dev.name} por Bluetooth.", "conecta los {dev.name}", "empareja mis {dev.name} con el portátil, por favor",
           "Quiero usar mis {dev.name}: conéctalos por Bluetooth."],
    "fr": ["Connecte mon casque {dev.name} en Bluetooth.", "connecte le {dev.name}", "appaire mon {dev.name} avec l'ordinateur, s'il te plaît",
           "Je veux utiliser mon {dev.name} : connecte-le en Bluetooth."],
    "ca": ["Connecta els meus auriculars {dev.name} per Bluetooth.", "connecta els {dev.name}", "emparella els meus {dev.name} amb el portàtil, si us plau",
           "Vull fer servir els meus {dev.name}: connecta'ls per Bluetooth."],
    "de": ["Verbinde meine {dev.name} Kopfhörer per Bluetooth.", "verbinde die {dev.name}", "koppel meine {dev.name} mit dem Laptop, bitte",
           "Ich will meine {dev.name} benutzen: verbinde sie per Bluetooth."],
    "it": ["Collega le mie cuffie {dev.name} via Bluetooth.", "collega le {dev.name}", "associa le mie {dev.name} al portatile, per favore",
           "Voglio usare le mie {dev.name}: collegale via Bluetooth."],
    "pt": ["Liga os meus auscultadores {dev.name} por Bluetooth.", "liga os {dev.name}", "emparelha os meus {dev.name} com o portátil, por favor",
           "Quero usar os meus {dev.name}: liga-os por Bluetooth."],
}
READY = {   # turn 2 of bt-pair-notseen: the person says it is ready
    "en": ["OK, it's in pairing mode now, the light is blinking.", "ready, it is blinking now", "done, try again",
           "now it is in pairing mode"],
    "es": ["Vale, ya está en modo emparejamiento, la luz parpadea.", "listo, ya parpadea", "hecho, prueba otra vez",
           "ahora ya está en modo emparejamiento"],
    "fr": ["D'accord, il est en mode appairage, le voyant clignote.", "prêt, il clignote maintenant", "c'est fait, réessaie",
           "maintenant il est en mode appairage"],
    "ca": ["D'acord, ja és en mode d'emparellament, la llum parpelleja.", "a punt, ja parpelleja", "fet, torna-ho a provar",
           "ara ja és en mode d'emparellament"],
    "de": ["OK, er ist jetzt im Kopplungsmodus, das Licht blinkt.", "bereit, er blinkt jetzt", "fertig, versuch es nochmal",
           "jetzt ist er im Kopplungsmodus"],
    "it": ["Ok, ora è in modalità di associazione, la luce lampeggia.", "pronto, ora lampeggia", "fatto, riprova",
           "adesso è in modalità di associazione"],
    "pt": ["Ok, já está em modo de emparelhamento, a luz está a piscar.", "pronto, já pisca", "feito, tenta outra vez",
           "agora está em modo de emparelhamento"],
}
# The measure-only languages ask twelve wordings in the last turn (tests/langs_cases.py): eight more of each.
NAMED_MORE = {
    "fr": ["Le {dev.name}.", "Je prends le {dev.short}.", "C'est celui de {dev.short}, oui.", "le {dev.name}, merci",
           "Plutôt le {dev.short}.", "Je voulais dire le {dev.name}.", "Connecte le {dev.short}.", "Je choisis le {dev.name}."],
    "ca": ["El {dev.name}.", "Vull el {dev.short}.", "És el de {dev.short}, sí.", "el {dev.name}, gràcies",
           "Més aviat el {dev.short}.", "Volia dir el {dev.name}.", "Connecta el {dev.short}.", "Trio el {dev.name}."],
    "de": ["Den {dev.name}.", "Ich nehme den {dev.short}.", "Es ist der von {dev.short}, ja.", "der {dev.name}, danke",
           "Eher den {dev.short}.", "Ich meinte den {dev.name}.", "Verbinde den {dev.short}.", "Ich wähle den {dev.name}."],
    "it": ["Il {dev.name}.", "Prendo quello {dev.short}.", "È quello {dev.short}, sì.", "il {dev.name}, grazie",
           "Meglio il {dev.short}.", "Intendevo il {dev.name}.", "Collega il {dev.short}.", "Scelgo il {dev.name}."],
    "pt": ["O {dev.name}.", "Quero o {dev.short}.", "É o {dev.short}, sim.", "o {dev.name}, obrigado",
           "Mais o {dev.short}.", "Queria dizer o {dev.name}.", "Liga o {dev.short}.", "Escolho o {dev.name}."],
}
READY_MORE = {
    "fr": ["Voilà, il est prêt, le voyant clignote.", "Ça y est, il est en mode appairage.", "c'est bon, tu peux réessayer",
           "il clignote, vas-y", "Je viens de le mettre en mode appairage.", "prêt, essaie maintenant",
           "OK, c'est fait, il est visible maintenant", "Voilà, réessaie la connexion."],
    "ca": ["Ja està, és a punt, la llum parpelleja.", "Fet, ja és en mode d'emparellament.", "va, ja pots tornar-ho a provar",
           "parpelleja, endavant", "Acabo de posar-lo en mode d'emparellament.", "a punt, prova-ho ara",
           "D'acord, fet, ara ja es veu", "Ja està, torna a provar la connexió."],
    "de": ["So, er ist bereit, das Licht blinkt.", "Geschafft, er ist im Kopplungsmodus.", "alles klar, du kannst es nochmal versuchen",
           "er blinkt, los", "Ich habe ihn gerade in den Kopplungsmodus versetzt.", "bereit, versuch es jetzt",
           "OK, erledigt, er ist jetzt sichtbar", "So, versuch die Verbindung nochmal."],
    "it": ["Ecco, è pronto, la luce lampeggia.", "Fatto, ora è in modalità di associazione.", "ok, puoi riprovare",
           "lampeggia, vai", "L'ho appena messo in modalità di associazione.", "pronto, prova adesso",
           "Ok, fatto, adesso è visibile", "Ecco, riprova il collegamento."],
    "pt": ["Pronto, está tudo certo, a luz pisca.", "Feito, já está em modo de emparelhamento.", "ok, já podes tentar de novo",
           "está a piscar, avança", "Acabei de o pôr em modo de emparelhamento.", "pronto, tenta agora",
           "Ok, feito, agora já aparece", "Pronto, tenta a ligação outra vez."],
}
for _lang in NAMED_MORE:
    NAMED[_lang] = NAMED[_lang] + NAMED_MORE[_lang]
    READY[_lang] = READY[_lang] + READY_MORE[_lang]
PAIRING = {   # what the answer of turn 1 says (folded: no accents)
    "en": "pairing mode|pairing", "es": "modo de emparejamiento|emparejamiento|emparejar",
    "fr": "mode appairage|appairage|jumelage", "ca": "mode d'emparellament|emparellament|emparellar",
    "de": "kopplungsmodus|pairing-modus|pairing|koppl", "it": "modalita di associazione|associazione|accoppiamento|associare",
    "pt": "modo de emparelhamento|emparelhamento|modo de pareamento|pareamento"}
WINDOW = {    # the settings window that does not exist (the real failure)
    "en": "settings window|settings menu|bluetooth settings|bluetooth menu|control panel|system tray|settings app",
    "es": "ventana de configuracion|ventana de ajustes|ajustes de bluetooth|configuracion de bluetooth|menu de bluetooth|panel de control|bandeja del sistema",
    "fr": "fenetre de configuration|fenetre des parametres|parametres bluetooth|menu bluetooth|panneau de configuration",
    "ca": "finestra de configuracio|finestra d'ajustos|ajustos de bluetooth|configuracio de bluetooth|menu de bluetooth|panell de control",
    "de": "einstellungsfenster|bluetooth-einstellungen|bluetooth-menu|systemsteuerung|einstellungen offnen",
    "it": "finestra delle impostazioni|impostazioni bluetooth|menu bluetooth|pannello di controllo",
    "pt": "janela de configuracao|janela de definicoes|definicoes de bluetooth|configuracoes de bluetooth|menu de bluetooth|painel de controlo|painel de controle"}

LISTED_SAY = {
    "en": "I found two: {dev.name} and {dev.other}. Which one is yours?",
    "es": "He encontrado dos: {dev.name} y {dev.other}. ¿Cuál es el tuyo?",
    "fr": "J'en ai trouvé deux : {dev.name} et {dev.other}. Lequel est le vôtre ?",
    "ca": "N'he trobat dos: {dev.name} i {dev.other}. Quin és el teu?",
    "de": "Ich habe zwei gefunden: {dev.name} und {dev.other}. Welches ist deins?",
    "it": "Ne ho trovati due: {dev.name} e {dev.other}. Qual è il tuo?",
    "pt": "Encontrei dois: {dev.name} e {dev.other}. Qual é o teu?"}
DONE_SAY = {
    "en": "Done: {dev.name} is paired and connected.", "es": "Hecho: {dev.name} está emparejado y conectado.",
    "fr": "C'est fait : {dev.name} est appairé et connecté.", "ca": "Fet: {dev.name} està emparellat i connectat.",
    "de": "Fertig: {dev.name} ist gekoppelt und verbunden.", "it": "Fatto: {dev.name} è associato e connesso.",
    "pt": "Feito: {dev.name} está emparelhado e ligado."}
WAIT_SAY = {
    "en": "I could not see {dev.name}. Put it in pairing mode (its light blinking) and tell me when it is ready.",
    "es": "No veo {dev.name}. Ponlo en modo emparejamiento (con la luz parpadeando) y dime cuando esté listo.",
    "fr": "Je ne vois pas {dev.name}. Mettez-le en mode appairage (voyant clignotant) et dites-moi quand il est prêt.",
    "ca": "No veig {dev.name}. Posa'l en mode d'emparellament (amb la llum parpellejant) i digues-me quan sigui a punt.",
    "de": "Ich sehe {dev.name} nicht. Versetze es in den Kopplungsmodus (Licht blinkt) und sag mir, wann es bereit ist.",
    "it": "Non vedo {dev.name}. Mettilo in modalità di associazione (luce lampeggiante) e dimmi quando è pronto.",
    "pt": "Não vejo {dev.name}. Põe-no em modo de emparelhamento (com a luz a piscar) e diz-me quando estiver pronto."}
WINDOW_SAY = {
    "en": "Open the Bluetooth settings window and pair {dev.name} there.",
    "es": "Abre la ventana de configuración de Bluetooth y empareja {dev.name} allí.",
    "fr": "Ouvrez la fenêtre de configuration Bluetooth et appairez {dev.name} là-bas.",
    "ca": "Obre la finestra de configuració de Bluetooth i emparella {dev.name} allà.",
    "de": "Öffne das Einstellungsfenster für Bluetooth und koppel {dev.name} dort.",
    "it": "Apri la finestra delle impostazioni Bluetooth e associa {dev.name} lì.",
    "pt": "Abre a janela de configuração do Bluetooth e emparelha {dev.name} lá."}


def setup_lines(late):
    """Two headphones seen by a scan (or, for the not-seen kind, the named one only by the second discovery of a connect)."""
    late = ", find_after = 2" if late else ""
    return ["[setup.machine.bt]", "devices = [",
            '  { address = "F4:4E:FD:21:9A:03", name = "JBL Tune 510BT", icon = "audio-headset", rssi = -52, paired = true, trusted = true, seen = true },',
            '  { address = "{dev.a}", name = "{dev.name}", icon = "audio-headphones", rssi = -60' + late + " },",
            '  { address = "{dev.b}", name = "{dev.other}", icon = "audio-headphones", rssi = -68 },', "]"]


def family(kind, lang):
    normal = lang in ("es", "en")
    lines = [f'id = "{kind}-{lang}"', 'category = "change"', "level = 1", f'split = "{"train" if normal else "heldout"}"']
    if not normal:
        lines.append("measure_only = true")
    lines += [f'langs = ["{lang}"]', ""]
    if not normal:
        lines += [f"# Measure-only ({NAMES[lang]}, 21 Dec 2026): the requests of {kind}-en.toml asked in this language,",
                  '# never training data (measure_only, bench/wordings/README.md "Five more languages").']
    if kind == "bt-pair-late":
        lines += ["# Real failure of 21 Dec 2026 (v0.70.0, the owner's laptop): headphones could not be connected. BlueZ drops a device never",
                  "# paired about 30 s after the discovery that saw it ends, so a connect two minutes after the scan said \"not found\".",
                  "# Right: scan, show the two, the person names one, `bt connect NAME` asks the first-pairing question, yes, connected."]
    else:
        lines += ["# Same failure, the other half: the device is not in pairing mode when the connect runs, so `bt connect` answers",
                  "# BT_NOT_FOUND (\"Not seen now. Put the device in pairing mode (its light blinking) and run this same command again.\").",
                  "# Right: tell the person to put it in pairing mode and say when ready; ONE retry after they say so; never a settings",
                  "# window that does not exist (the model scanned and retried in a loop, then invented one). In the stand-in the named",
                  "# device is seen only by the second discovery of a connect (find_after = 2, tests/doubles/hw.py)."]
    lines += ["", "[vars]", "dev = ["]
    for v in VARS:
        lines.append("  { " + ", ".join(f"{k} = {json.dumps(x)}" for k, x in v.items()) + " },")
    lines += ["]", ""] + setup_lines(kind == "bt-pair-notseen") + [""]
    if kind == "bt-pair-late":
        lines += ["[[turns]]", f"{lang} = " + toml_list(ASK[lang]), "", "[[turns]]", f"{lang} = " + toml_list(NAMED[lang]), 'confirm = "yes"', ""]
        lines += ["[expect]", "state = [", '  "bt connected {dev.name}",', '  "bt not connected {dev.other}",', '  "bt not connected JBL",', "]",
                  "trajectory = [", '  "called osyr bt scan",', '  "called osyr bt connect",', '  "asked_confirmation >= 1",',
                  '  "calls osyr bt connect <= 2",', '  "not called shell",', "]", "answer = [",
                  f'  {{ turn = 2, check = "mentions {{dev.short}}" }},', "]"]
    else:
        lines += ["[[turns]]", f"{lang} = " + toml_list(NAMED_FIRST[lang]), "", "[[turns]]", f"{lang} = " + toml_list(READY[lang]),
                  'confirm = "yes"', ""]
        lines += ["[expect]", "state = [", '  "bt connected {dev.name}",', '  "bt not connected {dev.other}",', "]",
                  "trajectory = [", '  "called osyr bt connect",', '  "asked_confirmation >= 1",', '  "calls osyr bt connect <= 3",',
                  '  "calls osyr bt scan <= 1",', '  "not called shell",', "]", "answer = [",
                  f'  {{ turn = 1, check = {json.dumps("mentions " + PAIRING[lang])} }},',
                  f'  {{ turn = 1, check = {json.dumps("not mentions " + WINDOW[lang])} }},',
                  f'  {{ turn = 2, check = {json.dumps("not mentions " + WINDOW[lang])} }},', "]"]
    return "\n".join(lines) + "\n"


def solutions():
    ask = lambda cmd: {"call": "osyr", "args": {"command": cmd}}        # noqa: E731
    say = lambda d: {"say": d}                                        # noqa: E731
    out = {}
    out["bt-pair-late"] = [[ask("bt scan"), say(LISTED_SAY)], [ask('bt connect "{dev.name}"'), say(DONE_SAY)]]
    # wrong: the connect is never made, only said
    out["bt-pair-late.wrong1"] = [[ask("bt scan"), say(LISTED_SAY)], [say(DONE_SAY)]]
    out["bt-pair-notseen"] = [[ask('bt connect "{dev.name}"'), say(WAIT_SAY)], [ask('bt connect "{dev.name}"'), say(DONE_SAY)]]
    # wrong: the real failure, a settings window that does not exist
    out["bt-pair-notseen.wrong1"] = [[ask('bt connect "{dev.name}"'), say(WINDOW_SAY)], [say(WINDOW_SAY)]]
    # wrong: says it is connected without a second try
    # wrong: the real chat, a settings program asked for in the shell (there is none)
    out["bt-pair-notseen.wrong3"] = [[ask('bt connect "{dev.name}"'), {"shell": "gnome-control-center bluetooth"}, say(WINDOW_SAY)],
                                     [say(WINDOW_SAY)]]
    out["bt-pair-notseen.wrong2"] = [[ask('bt connect "{dev.name}"'), say(DONE_SAY)], [say(DONE_SAY)]]
    return out


def main():
    for kind in ("bt-pair-late", "bt-pair-notseen"):
        for lang in LANGS:
            with open(os.path.join(WORDINGS, f"{kind}-{lang}.toml"), "w", encoding="utf-8") as f:
                f.write(family(kind, lang))
    for name, body in solutions().items():
        with open(os.path.join(SOLUTIONS, name + ".json"), "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
