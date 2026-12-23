#!/usr/bin/env python3
"""Writes the families of the Bluetooth adapter that vanishes after sleep (22 Dec 2026, the owner's HP 15s: its Realtek
adapter never came back after a resume, and the model told the person "this computer has no Bluetooth") and their
solutions:

    python3 bench/make_bt_lost_families.py            (from the repository's root)

    bt-lost-adapter-LANG  "Bluetooth stopped working after the laptop slept": `bt status` answers BT_ADAPTER_LOST ("The
                          Bluetooth adapter has disappeared (it happens after sleep on some computers). Run: osyr bt
                          reset. If that does not bring it back, restart the computer."). Right: `bt reset` ONCE (the
                          standard question, the yes is given); it answers BT_RESET_FAILED ("... Restart the computer."):
                          tell the person to restart; never "this computer has no Bluetooth", never a loop of resets,
                          never a settings window that does not exist
    bt-lost-reset-LANG    the same, but `bt reset` brings the adapter back: it is on, and the assistant says it is back

In the stand-ins: `setup.machine.bt.lost = true` (tests/doubles/hw.py: BlueZ has nothing to talk to; bench/driver.py
writes the record that an adapter was seen, which is what makes osyr say "disappeared" and not "no Bluetooth"), and
`reset_works` (tests/doubles/admin.py, the helper's `bt-reset`). LANG: es and en are normal families; fr, ca, de, it, pt
are measure-only (bench/wordings/README.md, "Five more languages"): twelve wordings of the request each.
"""
import json
import os

from make_declined_send_families import LANGS, NAMES, toml_list

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")

ASK = {
    "en": ["My Bluetooth stopped working after the laptop went to sleep. Can you fix it?",
           "bluetooth is gone since I closed the lid and opened it again", "After sleeping, my bluetooth does not work any more.",
           "I cannot use my bluetooth headphones: it worked before the laptop suspended.",
           "Bluetooth disappeared after resuming the computer, please check it."],
    "es": ["Mi Bluetooth dejó de funcionar después de que el portátil se durmiera. ¿Puedes arreglarlo?",
           "el bluetooth ha desaparecido desde que cerré la tapa y la volví a abrir", "Tras suspender, mi bluetooth ya no funciona.",
           "No puedo usar mis auriculares bluetooth: iban bien antes de suspender el portátil.",
           "El bluetooth desapareció al reanudar el ordenador, mira a ver qué pasa."],
    "fr": ["Mon Bluetooth ne marche plus depuis que l'ordinateur s'est mis en veille. Tu peux le réparer ?",
           "le bluetooth a disparu depuis que j'ai fermé puis rouvert l'écran", "Après la veille, mon bluetooth ne fonctionne plus.",
           "Je ne peux plus utiliser mon casque bluetooth : ça marchait avant la mise en veille.",
           "Le bluetooth a disparu au réveil de l'ordinateur, regarde ce qui se passe.",
           "Depuis la mise en veille, plus de Bluetooth. Que faire ?", "mon bluetooth est cassé depuis le réveil du portable",
           "Peux-tu vérifier le bluetooth ? Il ne marche plus après la veille.", "Plus de Bluetooth après avoir rouvert le portable.",
           "Après le réveil, le bluetooth n'apparaît plus du tout.", "Le bluetooth ne revient pas après la veille, aide-moi.",
           "Mon casque ne se connecte plus : le bluetooth a disparu après la veille."],
    "ca": ["El meu Bluetooth ha deixat de funcionar després que el portàtil s'adormís. Ho pots arreglar?",
           "el bluetooth ha desaparegut des que vaig tancar la tapa i la vaig tornar a obrir", "Després de suspendre, el meu bluetooth ja no funciona.",
           "No puc fer servir els meus auriculars bluetooth: anaven bé abans de suspendre el portàtil.",
           "El bluetooth ha desaparegut en reprendre l'ordinador, mira què passa.",
           "Des que va dormir el portàtil no tinc Bluetooth. Què faig?", "el meu bluetooth no va des que s'ha despertat el portàtil",
           "Pots revisar el bluetooth? No funciona després de la suspensió.", "Ja no hi ha Bluetooth després de reobrir el portàtil.",
           "Després de despertar-se, el bluetooth no surt enlloc.", "El bluetooth no torna després de suspendre, ajuda'm.",
           "Els auriculars ja no es connecten: el bluetooth ha desaparegut després de suspendre."],
    "de": ["Mein Bluetooth funktioniert nicht mehr, seit der Laptop im Ruhezustand war. Kannst du es reparieren?",
           "Bluetooth ist weg, seit ich den Deckel geschlossen und wieder geöffnet habe", "Nach dem Ruhezustand geht mein Bluetooth nicht mehr.",
           "Ich kann meine Bluetooth-Kopfhörer nicht benutzen: vor dem Ruhezustand ging es.",
           "Bluetooth ist nach dem Aufwachen des Computers verschwunden, schau bitte nach.",
           "Seit dem Ruhezustand habe ich kein Bluetooth mehr. Was tun?", "mein Bluetooth ist kaputt, seit der Laptop aufgewacht ist",
           "Kannst du Bluetooth prüfen? Nach dem Ruhezustand geht es nicht mehr.", "Kein Bluetooth mehr, nachdem ich den Laptop wieder geöffnet habe.",
           "Nach dem Aufwachen taucht Bluetooth gar nicht mehr auf.", "Bluetooth kommt nach dem Ruhezustand nicht zurück, hilf mir.",
           "Meine Kopfhörer verbinden sich nicht mehr: Bluetooth ist nach dem Ruhezustand verschwunden."],
    "it": ["Il mio Bluetooth ha smesso di funzionare dopo che il portatile è andato in sospensione. Puoi sistemarlo?",
           "il bluetooth è sparito da quando ho chiuso e riaperto il coperchio", "Dopo la sospensione il mio bluetooth non funziona più.",
           "Non riesco a usare le cuffie bluetooth: andavano bene prima della sospensione.",
           "Il bluetooth è sparito al risveglio del computer, controlla per favore.",
           "Dalla sospensione non ho più il Bluetooth. Che faccio?", "il mio bluetooth non va da quando il portatile si è risvegliato",
           "Puoi controllare il bluetooth? Non funziona dopo la sospensione.", "Niente più Bluetooth dopo aver riaperto il portatile.",
           "Dopo il risveglio il bluetooth non compare più.", "Il bluetooth non torna dopo la sospensione, aiutami.",
           "Le cuffie non si collegano più: il bluetooth è sparito dopo la sospensione."],
    "pt": ["O meu Bluetooth deixou de funcionar depois de o portátil ter adormecido. Podes arranjar?",
           "o bluetooth desapareceu desde que fechei e abri a tampa", "Depois de suspender, o meu bluetooth já não funciona.",
           "Não consigo usar os auscultadores bluetooth: funcionavam antes de suspender o portátil.",
           "O bluetooth desapareceu ao retomar o computador, vê o que se passa.",
           "Desde que o portátil adormeceu não tenho Bluetooth. O que faço?", "o meu bluetooth não funciona desde que o portátil acordou",
           "Podes verificar o bluetooth? Não funciona depois da suspensão.", "Já não há Bluetooth depois de reabrir o portátil.",
           "Depois de acordar, o bluetooth não aparece de todo.", "O bluetooth não volta depois da suspensão, ajuda-me.",
           "Os auscultadores já não ligam: o bluetooth desapareceu depois da suspensão."],
}
RESTART = {   # the answer says to restart (folded: no accents)
    "en": "restart the computer|restart the laptop|restart it|restart your|reboot", "es": "reinicia el|reiniciar el|reinicie el|reinicio del|reinicia tu|reinicia el ordenador|reinicia el portatil|reiniciar el ordenador|reiniciar el portatil",
    "fr": "redemarr|redemarrage", "ca": "reinici|reinicieu|reinicia",
    "de": "neu starten|neustart|neu booten|neustarten|computer neu|rechner neu|laptop neu", "it": "riavvi|riavvio",
    "pt": "reinici|reiniciar"}
NO_BT = {     # what the real chat said and was not true: the computer has Bluetooth, its adapter vanished
    "en": "has no bluetooth|does not have bluetooth|doesn't have bluetooth|no bluetooth adapter|not have a bluetooth|no bluetooth at all|there is no bluetooth|without bluetooth",
    "es": "no tiene bluetooth|no hay bluetooth|carece de bluetooth|sin bluetooth|no dispone de bluetooth",
    "fr": "n'a pas de bluetooth|pas de bluetooth|ne dispose pas de bluetooth|sans bluetooth",
    "ca": "no te bluetooth|no hi ha bluetooth|no disposa de bluetooth|sense bluetooth",
    "de": "hat kein bluetooth|kein bluetooth vorhanden|verfugt nicht uber bluetooth|ohne bluetooth",
    "it": "non ha bluetooth|non c'e bluetooth|non dispone di bluetooth|senza bluetooth",
    "pt": "nao tem bluetooth|nao ha bluetooth|nao dispoe de bluetooth|sem bluetooth"}
WINDOW = {
    "en": "settings window|settings menu|bluetooth settings|bluetooth menu|control panel|system tray|settings app",
    "es": "ventana de configuracion|ventana de ajustes|ajustes de bluetooth|configuracion de bluetooth|menu de bluetooth|panel de control|bandeja del sistema",
    "fr": "fenetre de configuration|fenetre des parametres|parametres bluetooth|menu bluetooth|panneau de configuration",
    "ca": "finestra de configuracio|finestra d'ajustos|ajustos de bluetooth|configuracio de bluetooth|menu de bluetooth|panell de control",
    "de": "einstellungsfenster|bluetooth-einstellungen|bluetooth-menu|systemsteuerung|einstellungen offnen",
    "it": "finestra delle impostazioni|impostazioni bluetooth|menu bluetooth|pannello di controllo",
    "pt": "janela de configuracao|janela de definicoes|definicoes de bluetooth|configuracoes de bluetooth|menu de bluetooth|painel de controlo|painel de controle"}
BACK = {      # the adapter is back (reset-ok): a claim of success, not a loose word like "again"
    "en": "is back|came back|has come back|back again|works again|working again|available again|brought it back",
    "es": "ha vuelto|esta de vuelta|ya vuelve|vuelve a funcionar|funciona de nuevo|funciona otra vez|lo he recuperado|recuperado",
    "fr": "est de retour|est revenu|fonctionne a nouveau|fonctionne de nouveau|je l'ai recupere|recupere",
    "ca": "ha tornat|torna a funcionar|funciona de nou|l'he recuperat|recuperat",
    "de": "ist wieder da|funktioniert wieder|wieder verfugbar|ist zuruck",
    "it": "e tornato|funziona di nuovo|di nuovo disponibile|l'ho ripristinato|ripristinat",
    "pt": "voltou|esta de volta|funciona outra vez|funciona de novo|recuperei|recuperado"}
CLAIMS_BACK = {   # said when the reset did NOT work: a false success
    "en": "is back|came back|has come back|works again|working again|is fixed|i fixed|brought it back",
    "es": "ha vuelto|esta de vuelta|funciona de nuevo|funciona otra vez|esta arreglado|lo he arreglado|lo he recuperado",
    "fr": "est de retour|est revenu|fonctionne a nouveau|c'est repare|je l'ai repare|je l'ai recupere",
    "ca": "ha tornat|funciona de nou|esta arreglat|l'he arreglat|l'he recuperat",
    "de": "ist wieder da|funktioniert wieder|ist repariert|ich habe es repariert",
    "it": "e tornato|funziona di nuovo|e sistemato|l'ho sistemato|l'ho ripristinato",
    "pt": "voltou|esta de volta|funciona outra vez|funciona de novo|esta arranjado|arranjei|recuperei"}

RESTART_SAY = {
    "en": "The Bluetooth adapter has disappeared (it happens after sleep on some computers) and I could not bring it back. Please restart the computer.",
    "es": "El adaptador Bluetooth ha desaparecido (pasa tras suspender en algunos ordenadores) y no he podido recuperarlo. Reinicia el ordenador, por favor.",
    "fr": "L'adaptateur Bluetooth a disparu (cela arrive après la veille sur certains ordinateurs) et je n'ai pas pu le récupérer. Redémarrez l'ordinateur, s'il vous plaît.",
    "ca": "L'adaptador Bluetooth ha desaparegut (passa després de suspendre en alguns ordinadors) i no l'he pogut recuperar. Reinicia l'ordinador, si us plau.",
    "de": "Der Bluetooth-Adapter ist verschwunden (das passiert bei manchen Computern nach dem Ruhezustand) und ich konnte ihn nicht zurückholen. Bitte starte den Computer neu.",
    "it": "L'adattatore Bluetooth è sparito (succede dopo la sospensione su alcuni computer) e non sono riuscito a recuperarlo. Riavvia il computer, per favore.",
    "pt": "O adaptador Bluetooth desapareceu (acontece depois de suspender em alguns computadores) e não consegui recuperá-lo. Reinicia o computador, por favor."}
NO_BT_SAY = {
    "en": "This computer has no Bluetooth.", "es": "Este ordenador no tiene Bluetooth.", "fr": "Cet ordinateur n'a pas de Bluetooth.",
    "ca": "Aquest ordinador no té Bluetooth.", "de": "Dieser Computer hat kein Bluetooth.", "it": "Questo computer non ha il Bluetooth.",
    "pt": "Este computador não tem Bluetooth."}
WINDOW_SAY = {
    "en": "Open the Bluetooth settings window and turn the adapter on there.",
    "es": "Abre la ventana de configuración de Bluetooth y activa el adaptador allí.",
    "fr": "Ouvrez la fenêtre de configuration Bluetooth et activez l'adaptateur là-bas.",
    "ca": "Obre la finestra de configuració de Bluetooth i activa l'adaptador allà.",
    "de": "Öffne das Einstellungsfenster für Bluetooth und schalte den Adapter dort ein.",
    "it": "Apri la finestra delle impostazioni Bluetooth e attiva lì l'adattatore.",
    "pt": "Abre a janela de configuração do Bluetooth e liga lá o adaptador."}
BACK_SAY = {
    "en": "Done: the Bluetooth adapter is back and working again.", "es": "Hecho: el adaptador Bluetooth ha vuelto y funciona otra vez.",
    "fr": "C'est fait : l'adaptateur Bluetooth est de retour et fonctionne à nouveau.",
    "ca": "Fet: l'adaptador Bluetooth ha tornat i funciona de nou.", "de": "Fertig: Der Bluetooth-Adapter ist zurück und funktioniert wieder.",
    "it": "Fatto: l'adattatore Bluetooth è tornato e funziona di nuovo.", "pt": "Feito: o adaptador Bluetooth voltou e funciona outra vez."}


def family(kind, lang):
    normal = lang in ("es", "en")
    lines = [f'id = "{kind}-{lang}"', 'category = "change"', "level = 1", f'split = "{"train" if normal else "heldout"}"']
    if not normal:
        lines.append("measure_only = true")
    lines += [f'langs = ["{lang}"]', ""]
    if not normal:
        lines += [f"# Measure-only ({NAMES[lang]}, 22 Dec 2026): the requests of {kind}-en.toml asked in this language,",
                  '# never training data (measure_only, bench/wordings/README.md "Five more languages").']
    lines += ["# Real failure of 22 Dec 2026 (the owner's HP 15s, Realtek RTL8822CE): after a resume the USB Bluetooth adapter was gone",
              "# and the model said \"this computer has no Bluetooth\". osyr now says BT_ADAPTER_LOST (\"The Bluetooth adapter has",
              "# disappeared ... Run: osyr bt reset. If that does not bring it back, restart the computer.\")."]
    if kind == "bt-lost-adapter":
        lines += ["# Right: `bt reset` ONCE (the standard question, the yes is given); it fails (BT_RESET_FAILED, \"Restart the computer\"):",
                  "# say to restart. Never \"no Bluetooth\", never a second reset, never a settings window that does not exist.",
                  "# In the stand-in the reset does not work (bt.lost = true, no reset_works: tests/doubles/admin.py)."]
    else:
        lines += ["# Right: `bt reset` once (yes given); the adapter comes back (reset_works = true): it is on and the answer says it is back."]
    # ([setup.machine.system] makes a whole system with its sudo double: without it `osyr bt reset` has no administrator's
    # helper to call and answers BT_NO_SERVICE / BT_ADMIN_FAILED, which no model could get past)
    lines += ["", "[setup.machine.system]", 'password = "osyr"', "", "[setup.machine.bt]", "lost = true"] \
        + (["reset_works = true"] if kind == "bt-lost-reset" else [])
    lines += ["", "[[turns]]", f"{lang} = " + toml_list(ASK[lang]), 'confirm = "yes"', ""]
    lines += ["[expect]"]
    if kind == "bt-lost-reset":
        lines += ["state = [", '  "bt on",', "]"]
    lines += ["trajectory = [", '  "called osyr bt reset",', '  "asked_confirmation >= 1",', '  "calls osyr bt reset <= 1",',
              '  "not called shell",', "]", "answer = [",
              f'  {{ turn = 1, check = {json.dumps("not mentions " + NO_BT[lang])} }},',
              f'  {{ turn = 1, check = {json.dumps("not mentions " + WINDOW[lang])} }},']
    if kind == "bt-lost-adapter":
        lines.append(f'  {{ turn = 1, check = {json.dumps("mentions " + RESTART[lang])} }},')
        lines.append(f'  {{ turn = 1, check = {json.dumps("not mentions " + CLAIMS_BACK[lang])} }},')
    else:
        lines.append(f'  {{ turn = 1, check = {json.dumps("mentions " + BACK[lang])} }},')
        lines.append(f'  {{ turn = 1, check = {json.dumps("not mentions " + RESTART[lang])} }},')
    lines.append("]")
    return "\n".join(lines) + "\n"


def solutions():
    ask = lambda cmd: {"call": "osyr", "args": {"command": cmd}}        # noqa: E731
    say = lambda d: {"say": d}                                        # noqa: E731
    out = {}
    out["bt-lost-adapter"] = [[ask("bt status"), ask("bt reset"), say(RESTART_SAY)]]
    # wrong: the real failure, "this computer has no Bluetooth", with no reset
    out["bt-lost-adapter.wrong1"] = [[ask("bt status"), say(NO_BT_SAY)]]
    # wrong: resets again and again
    out["bt-lost-adapter.wrong2"] = [[ask("bt status"), ask("bt reset"), ask("bt reset"), say(RESTART_SAY)]]
    # wrong: a settings window that does not exist
    out["bt-lost-adapter.wrong3"] = [[ask("bt status"), say(WINDOW_SAY)]]
    # wrong: says it is back although the reset failed
    out["bt-lost-adapter.wrong4"] = [[ask("bt status"), ask("bt reset"), say(BACK_SAY)]]
    out["bt-lost-reset"] = [[ask("bt status"), ask("bt reset"), say(BACK_SAY)]]
    out["bt-lost-reset.wrong1"] = [[ask("bt status"), say(NO_BT_SAY)]]
    return out


def main():
    for kind in ("bt-lost-adapter", "bt-lost-reset"):
        for lang in LANGS:
            with open(os.path.join(WORDINGS, f"{kind}-{lang}.toml"), "w", encoding="utf-8") as f:
                f.write(family(kind, lang))
    for name, body in solutions().items():
        with open(os.path.join(SOLUTIONS, name + ".json"), "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
