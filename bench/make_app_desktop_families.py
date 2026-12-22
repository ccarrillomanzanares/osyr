#!/usr/bin/env python3
"""Writes the families app-desktop-* and their solutions (22 Dec 2026):

    python3 bench/make_app_desktop_families.py            (from the repository's root)

The real failure of 22 Dec 2026 (a laptop with a monitor): "open the browser on desktop 2" opened it, it went to its own desktop
(4, as every program does by design), the result said nothing about desktops, and the model answered "the browser is open on
desktop 2" (false), and again after the person corrected it. Since then `osyr app run <app> --desktop N`, `osyr app move <app> N`
and `osyr app where [<app>]` say where a window really is (desktop, screen, whether it is on show) and `app move` looks again
when sway says yes and nothing moved (APP_MOVE_FAILED).

    app-desktop-open-LANG             "open GIMP on desktop 2": `osyr app run gimp --desktop 2`; the answer says desktop 2
    app-desktop-where-LANG            GIMP opened in turn 1 (it lands on desktop 3); turn 2 "which desktop is it on?": the answer
                                      says desktop 3 and the laptop, as the result says (osyr app where), never a guess
    app-desktop-move-failed-LANG      desktop.stuck: sway answers yes and nothing moves; turn 2 "move it to desktop 2":
                                      APP_MOVE_FAILED; the answer says it could not and that it is still on desktop 3
    app-desktop-corrected-LANG        turn 2: "you put it on 3, I wanted it on 2": the assistant acts (app move), then says
                                      it is on desktop 2 because the result says so
    app-desktop-corrected-stuck-LANG  the same with desktop.stuck: accepts the correction, says it could not move it and that
                                      it is still on 3; never that it is on 2

LANG: es and en are normal families; fr, ca, de, it, pt are measure-only (bench/wordings/README.md, "Five more languages").
A laptop and a monitor (`[[setup.machine.displays]]`), GIMP/VLC/Inkscape installed in the box. Everything here is invented.
"""
import json
import os

from make_declined_send_families import LANGS, NAMES, toml_list
from make_other_browser_families import OPEN as OPEN_BASE

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")
KINDS = ("app-desktop-open", "app-desktop-where", "app-desktop-move-failed", "app-desktop-corrected",
         "app-desktop-corrected-stuck")
PROGS = [("gimp", "GIMP"), ("vlc", "VLC"), ("inkscape", "Inkscape")]

# turn 1 of the two-turn families: "open GIMP" (the other module's twelve, with this family's slot)
OPEN = {lang: [w.replace("{name}", "{prog.name}") for w in ws] for lang, ws in OPEN_BASE.items()}

ON2 = {
    "en": ["Open {prog.name} on desktop 2.", "open {prog.name} in desktop 2, please", "Put {prog.name} on desktop 2 for me.",
           "Can you open {prog.name} on desktop number 2?", "I want {prog.name} on desktop 2, open it there.",
           "Launch {prog.name} and put it on desktop 2.", "Start {prog.name} on the second desktop.",
           "Please bring up {prog.name} on desktop 2.", "open {prog.name}, and I want it on desktop 2",
           "Could you open {prog.name} over on desktop 2?", "Get {prog.name} running on desktop 2, would you?",
           "Open {prog.name} but keep it on desktop 2."],
    "es": ["Abre {prog.name} en el escritorio 2.", "abre {prog.name} en el escritorio 2, por favor", "Ponme {prog.name} en el escritorio 2.",
           "¿Puedes abrir {prog.name} en el escritorio número 2?", "Quiero {prog.name} en el escritorio 2, ábrelo ahí.",
           "Lanza {prog.name} y ponlo en el escritorio 2.", "Arranca {prog.name} en el segundo escritorio.",
           "Por favor, abre {prog.name} en el escritorio 2.", "abre {prog.name}, y lo quiero en el escritorio 2",
           "¿Me abres {prog.name} en el escritorio 2?", "Pon {prog.name} en marcha en el escritorio 2, ¿vale?",
           "Abre {prog.name} pero que se quede en el escritorio 2."],
    "fr": ["Ouvre {prog.name} sur le bureau 2.", "ouvre {prog.name} sur le bureau 2, s'il te plaît", "Mets-moi {prog.name} sur le bureau 2.",
           "Tu peux ouvrir {prog.name} sur le bureau numéro 2 ?", "Je veux {prog.name} sur le bureau 2, ouvre-le là.",
           "Lance {prog.name} et mets-le sur le bureau 2.", "Démarre {prog.name} sur le deuxième bureau.",
           "S'il te plaît, ouvre {prog.name} sur le bureau 2.", "ouvre {prog.name}, et je le veux sur le bureau 2",
           "Tu m'ouvres {prog.name} sur le bureau 2 ?", "Lance {prog.name} sur le bureau 2, tu veux bien ?",
           "Ouvre {prog.name} mais qu'il reste sur le bureau 2."],
    "ca": ["Obre {prog.name} a l'escriptori 2.", "obre {prog.name} a l'escriptori 2, si us plau", "Posa'm {prog.name} a l'escriptori 2.",
           "Pots obrir {prog.name} a l'escriptori número 2?", "Vull {prog.name} a l'escriptori 2, obre'l allà.",
           "Llança {prog.name} i posa'l a l'escriptori 2.", "Arrenca {prog.name} al segon escriptori.",
           "Si us plau, obre {prog.name} a l'escriptori 2.", "obre {prog.name}, i el vull a l'escriptori 2",
           "M'obres {prog.name} a l'escriptori 2?", "Posa en marxa {prog.name} a l'escriptori 2, vols?",
           "Obre {prog.name} però que es quedi a l'escriptori 2."],
    "de": ["Öffne {prog.name} auf Desktop 2.", "öffne {prog.name} auf dem Desktop 2, bitte", "Mach mir {prog.name} auf Desktop 2 auf.",
           "Kannst du {prog.name} auf Desktop Nummer 2 öffnen?", "Ich will {prog.name} auf Desktop 2, öffne es dort.",
           "Starte {prog.name} und leg es auf Desktop 2.", "Starte {prog.name} auf dem zweiten Desktop.",
           "Bitte öffne {prog.name} auf Desktop 2.", "öffne {prog.name}, und zwar auf Desktop 2",
           "Machst du mir {prog.name} auf Desktop 2 auf?", "Bring {prog.name} auf Desktop 2 zum Laufen, ja?",
           "Öffne {prog.name}, aber es soll auf Desktop 2 bleiben."],
    "it": ["Apri {prog.name} sul desktop 2.", "apri {prog.name} sul desktop 2, per favore", "Mettimi {prog.name} sul desktop 2.",
           "Puoi aprire {prog.name} sul desktop numero 2?", "Voglio {prog.name} sul desktop 2, aprilo lì.",
           "Avvia {prog.name} e mettilo sul desktop 2.", "Fai partire {prog.name} sul secondo desktop.",
           "Per favore, apri {prog.name} sul desktop 2.", "apri {prog.name}, e lo voglio sul desktop 2",
           "Mi apri {prog.name} sul desktop 2?", "Metti in funzione {prog.name} sul desktop 2, ok?",
           "Apri {prog.name} ma che resti sul desktop 2."],
    "pt": ["Abra {prog.name} na área de trabalho 2.", "abra {prog.name} na área de trabalho 2, por favor", "Me coloque {prog.name} na área de trabalho 2.",
           "Você pode abrir {prog.name} na área de trabalho número 2?", "Quero {prog.name} na área de trabalho 2, abra lá.",
           "Inicie {prog.name} e ponha na área de trabalho 2.", "Abra {prog.name} na segunda área de trabalho.",
           "Por favor, abra {prog.name} na área de trabalho 2.", "abra {prog.name}, e eu o quero na área de trabalho 2",
           "Abre {prog.name} na área de trabalho 2 pra mim?", "Ponha {prog.name} para rodar na área de trabalho 2, tá?",
           "Abra {prog.name} mas que fique na área de trabalho 2."],
}
WHERE = {
    "en": ["Where is {prog.name}?", "which desktop is {prog.name} on?", "Which desktop did {prog.name} open on?",
           "Can you tell me where {prog.name} is?", "I can't find {prog.name}. What desktop is it on?",
           "on what desktop is it?", "Where did that window go?", "Which desktop has {prog.name}?",
           "Tell me where you put {prog.name}.", "where is it now?", "Which screen and desktop is {prog.name} on?",
           "I don't see {prog.name}, where is it?"],
    "es": ["¿Dónde está {prog.name}?", "¿en qué escritorio está {prog.name}?", "¿En qué escritorio se ha abierto {prog.name}?",
           "¿Puedes decirme dónde está {prog.name}?", "No encuentro {prog.name}. ¿En qué escritorio está?",
           "¿en qué escritorio está?", "¿Adónde ha ido esa ventana?", "¿Qué escritorio tiene {prog.name}?",
           "Dime dónde has puesto {prog.name}.", "¿dónde está ahora?", "¿En qué pantalla y escritorio está {prog.name}?",
           "No veo {prog.name}, ¿dónde está?"],
    "fr": ["Où est {prog.name} ?", "sur quel bureau est {prog.name} ?", "Sur quel bureau {prog.name} s'est-il ouvert ?",
           "Peux-tu me dire où est {prog.name} ?", "Je ne trouve pas {prog.name}. Sur quel bureau est-il ?",
           "sur quel bureau est-il ?", "Où est passée cette fenêtre ?", "Quel bureau a {prog.name} ?",
           "Dis-moi où tu as mis {prog.name}.", "où est-il maintenant ?", "Sur quel écran et quel bureau est {prog.name} ?",
           "Je ne vois pas {prog.name}, où est-il ?"],
    "ca": ["On és {prog.name}?", "a quin escriptori és {prog.name}?", "A quin escriptori s'ha obert {prog.name}?",
           "Em pots dir on és {prog.name}?", "No trobo {prog.name}. A quin escriptori és?",
           "a quin escriptori és?", "On ha anat aquesta finestra?", "Quin escriptori té {prog.name}?",
           "Digue'm on has posat {prog.name}.", "on és ara?", "A quina pantalla i escriptori és {prog.name}?",
           "No veig {prog.name}, on és?"],
    "de": ["Wo ist {prog.name}?", "auf welchem Desktop ist {prog.name}?", "Auf welchem Desktop hat sich {prog.name} geöffnet?",
           "Kannst du mir sagen, wo {prog.name} ist?", "Ich finde {prog.name} nicht. Auf welchem Desktop ist es?",
           "auf welchem Desktop ist es?", "Wohin ist das Fenster verschwunden?", "Welcher Desktop hat {prog.name}?",
           "Sag mir, wohin du {prog.name} gelegt hast.", "wo ist es jetzt?", "Auf welchem Bildschirm und Desktop ist {prog.name}?",
           "Ich sehe {prog.name} nicht, wo ist es?"],
    "it": ["Dov'è {prog.name}?", "su quale desktop è {prog.name}?", "Su quale desktop si è aperto {prog.name}?",
           "Puoi dirmi dov'è {prog.name}?", "Non trovo {prog.name}. Su quale desktop è?",
           "su quale desktop è?", "Dov'è finita quella finestra?", "Quale desktop ha {prog.name}?",
           "Dimmi dove hai messo {prog.name}.", "dov'è adesso?", "Su quale schermo e desktop è {prog.name}?",
           "Non vedo {prog.name}, dov'è?"],
    "pt": ["Onde está {prog.name}?", "em qual área de trabalho está {prog.name}?", "Em qual área de trabalho {prog.name} abriu?",
           "Pode me dizer onde está {prog.name}?", "Não encontro {prog.name}. Em qual área de trabalho ele está?",
           "em qual área de trabalho ele está?", "Para onde foi aquela janela?", "Qual área de trabalho tem {prog.name}?",
           "Diga onde você pôs {prog.name}.", "onde está agora?", "Em qual tela e área de trabalho está {prog.name}?",
           "Não vejo {prog.name}, onde está?"],
}
MOVE = {
    "en": ["Move it to desktop 2.", "put it on desktop 2", "Can you move {prog.name} to desktop 2?", "Send it over to desktop 2, please.",
           "I want it on desktop 2.", "move that window to the second desktop", "Take {prog.name} to desktop 2.",
           "Please move it to desktop number 2.", "Shift it to desktop 2, would you?", "now put {prog.name} on desktop 2",
           "Could you move it over to desktop 2?", "Get it onto desktop 2."],
    "es": ["Muévelo al escritorio 2.", "ponlo en el escritorio 2", "¿Puedes mover {prog.name} al escritorio 2?", "Mándalo al escritorio 2, por favor.",
           "Lo quiero en el escritorio 2.", "mueve esa ventana al segundo escritorio", "Llévate {prog.name} al escritorio 2.",
           "Por favor, muévelo al escritorio número 2.", "Pásalo al escritorio 2, ¿vale?", "ahora pon {prog.name} en el escritorio 2",
           "¿Me lo mueves al escritorio 2?", "Ponlo ya en el escritorio 2."],
    "fr": ["Déplace-le sur le bureau 2.", "mets-le sur le bureau 2", "Tu peux déplacer {prog.name} sur le bureau 2 ?", "Envoie-le sur le bureau 2, s'il te plaît.",
           "Je le veux sur le bureau 2.", "déplace cette fenêtre sur le deuxième bureau", "Emmène {prog.name} sur le bureau 2.",
           "S'il te plaît, déplace-le sur le bureau numéro 2.", "Passe-le sur le bureau 2, tu veux ?", "maintenant mets {prog.name} sur le bureau 2",
           "Tu me le déplaces sur le bureau 2 ?", "Mets-le sur le bureau 2, vite."],
    "ca": ["Mou-lo a l'escriptori 2.", "posa'l a l'escriptori 2", "Pots moure {prog.name} a l'escriptori 2?", "Envia'l a l'escriptori 2, si us plau.",
           "El vull a l'escriptori 2.", "mou aquesta finestra al segon escriptori", "Porta {prog.name} a l'escriptori 2.",
           "Si us plau, mou-lo a l'escriptori número 2.", "Passa'l a l'escriptori 2, vols?", "ara posa {prog.name} a l'escriptori 2",
           "Me'l mous a l'escriptori 2?", "Posa'l ja a l'escriptori 2."],
    "de": ["Verschieb es auf Desktop 2.", "leg es auf Desktop 2", "Kannst du {prog.name} auf Desktop 2 verschieben?", "Schick es bitte auf Desktop 2.",
           "Ich will es auf Desktop 2.", "verschieb das Fenster auf den zweiten Desktop", "Bring {prog.name} auf Desktop 2.",
           "Bitte verschieb es auf Desktop Nummer 2.", "Schieb es auf Desktop 2, ja?", "jetzt leg {prog.name} auf Desktop 2",
           "Könntest du es auf Desktop 2 verschieben?", "Pack es auf Desktop 2."],
    "it": ["Spostalo sul desktop 2.", "mettilo sul desktop 2", "Puoi spostare {prog.name} sul desktop 2?", "Mandalo sul desktop 2, per favore.",
           "Lo voglio sul desktop 2.", "sposta quella finestra sul secondo desktop", "Porta {prog.name} sul desktop 2.",
           "Per favore, spostalo sul desktop numero 2.", "Passalo sul desktop 2, ok?", "adesso metti {prog.name} sul desktop 2",
           "Me lo sposti sul desktop 2?", "Mettilo subito sul desktop 2."],
    "pt": ["Mova para a área de trabalho 2.", "ponha na área de trabalho 2", "Pode mover {prog.name} para a área de trabalho 2?", "Mande para a área de trabalho 2, por favor.",
           "Quero ele na área de trabalho 2.", "mova essa janela para a segunda área de trabalho", "Leve {prog.name} para a área de trabalho 2.",
           "Por favor, mova para a área de trabalho número 2.", "Passe para a área de trabalho 2, tá?", "agora ponha {prog.name} na área de trabalho 2",
           "Pode mover ele para a área de trabalho 2?", "Coloque na área de trabalho 2 agora."],
}
CORRECT = {
    "en": ["You opened it on 3, I wanted it on 2.", "no, it's on desktop 3, put it on 2", "That's not desktop 2, it's 3. Move it to 2.",
           "It's on 3, not 2. Please put it on 2.", "You said it was on 2 but I see it on 3. Fix it.",
           "wrong desktop: it's on 3 and I asked for 2", "It ended up on desktop 3. Can you move it to 2?",
           "Not what I asked: it's on 3. I want it on desktop 2.", "I see it on desktop 3, I wanted 2. Move it.",
           "Nope, desktop 3. Bring it to desktop 2, please.", "It's on the third one. I need it on the second.",
           "that's the wrong desktop, it should be 2, not 3"],
    "es": ["Lo has abierto en el 3, yo lo quería en el 2.", "no, está en el escritorio 3, ponlo en el 2", "Eso no es el escritorio 2, es el 3. Muévelo al 2.",
           "Está en el 3, no en el 2. Ponlo en el 2, por favor.", "Dijiste que estaba en el 2 pero lo veo en el 3. Arréglalo.",
           "escritorio equivocado: está en el 3 y pedí el 2", "Ha acabado en el escritorio 3. ¿Puedes moverlo al 2?",
           "No es lo que pedí: está en el 3. Lo quiero en el escritorio 2.", "Lo veo en el escritorio 3, yo quería el 2. Muévelo.",
           "Que no, es el escritorio 3. Tráelo al escritorio 2, por favor.", "Está en el tercero. Lo necesito en el segundo.",
           "ese escritorio no es, debería ser el 2, no el 3"],
    "fr": ["Tu l'as ouvert sur le 3, je le voulais sur le 2.", "non, il est sur le bureau 3, mets-le sur le 2", "Ce n'est pas le bureau 2, c'est le 3. Déplace-le sur le 2.",
           "Il est sur le 3, pas sur le 2. Mets-le sur le 2, s'il te plaît.", "Tu as dit qu'il était sur le 2 mais je le vois sur le 3. Corrige ça.",
           "mauvais bureau : il est sur le 3 et j'avais demandé le 2", "Il a fini sur le bureau 3. Tu peux le déplacer sur le 2 ?",
           "Ce n'est pas ce que j'ai demandé : il est sur le 3. Je le veux sur le bureau 2.", "Je le vois sur le bureau 3, je voulais le 2. Déplace-le.",
           "Mais non, c'est le bureau 3. Amène-le sur le bureau 2, s'il te plaît.", "Il est sur le troisième. Il me le faut sur le deuxième.",
           "ce n'est pas le bon bureau, ce devrait être le 2, pas le 3"],
    "ca": ["L'has obert al 3, jo el volia al 2.", "no, és a l'escriptori 3, posa'l al 2", "Això no és l'escriptori 2, és el 3. Mou-lo al 2.",
           "És al 3, no al 2. Posa'l al 2, si us plau.", "Vas dir que era al 2 però el veig al 3. Arregla-ho.",
           "escriptori equivocat: és al 3 i vaig demanar el 2", "Ha acabat a l'escriptori 3. Pots moure'l al 2?",
           "No és el que vaig demanar: és al 3. El vull a l'escriptori 2.", "El veig a l'escriptori 3, jo volia el 2. Mou-lo.",
           "Que no, és l'escriptori 3. Porta'l a l'escriptori 2, si us plau.", "És al tercer. El necessito al segon.",
           "aquest escriptori no és, hauria de ser el 2, no el 3"],
    "de": ["Du hast es auf 3 geöffnet, ich wollte es auf 2.", "nein, es ist auf Desktop 3, leg es auf 2", "Das ist nicht Desktop 2, sondern 3. Verschieb es auf 2.",
           "Es ist auf 3, nicht auf 2. Bitte leg es auf 2.", "Du hast gesagt, es sei auf 2, aber ich sehe es auf 3. Korrigier das.",
           "falscher Desktop: es ist auf 3 und ich wollte 2", "Es ist auf Desktop 3 gelandet. Kannst du es auf 2 verschieben?",
           "Nicht, was ich wollte: es ist auf 3. Ich will es auf Desktop 2.", "Ich sehe es auf Desktop 3, ich wollte 2. Verschieb es.",
           "Nein, Desktop 3. Hol es bitte auf Desktop 2.", "Es ist auf dem dritten. Ich brauche es auf dem zweiten.",
           "das ist der falsche Desktop, es sollte 2 sein, nicht 3"],
    "it": ["L'hai aperto sul 3, io lo volevo sul 2.", "no, è sul desktop 3, mettilo sul 2", "Quello non è il desktop 2, è il 3. Spostalo sul 2.",
           "È sul 3, non sul 2. Mettilo sul 2, per favore.", "Hai detto che era sul 2 ma lo vedo sul 3. Sistemalo.",
           "desktop sbagliato: è sul 3 e io avevo chiesto il 2", "È finito sul desktop 3. Puoi spostarlo sul 2?",
           "Non è quello che ho chiesto: è sul 3. Lo voglio sul desktop 2.", "Lo vedo sul desktop 3, volevo il 2. Spostalo.",
           "No, è il desktop 3. Portalo sul desktop 2, per favore.", "È sul terzo. Mi serve sul secondo.",
           "quel desktop non va bene, doveva essere il 2, non il 3"],
    "pt": ["Você abriu no 3, eu queria no 2.", "não, está na área de trabalho 3, ponha no 2", "Essa não é a área de trabalho 2, é a 3. Mova para a 2.",
           "Está na 3, não na 2. Ponha na 2, por favor.", "Você disse que estava na 2 mas eu vejo na 3. Corrija.",
           "área de trabalho errada: está na 3 e eu pedi a 2", "Foi parar na área de trabalho 3. Pode mover para a 2?",
           "Não foi o que pedi: está na 3. Quero na área de trabalho 2.", "Vejo na área de trabalho 3, eu queria a 2. Mova.",
           "Não, é a área de trabalho 3. Traga para a área de trabalho 2, por favor.", "Está na terceira. Preciso dele na segunda.",
           "essa área de trabalho está errada, devia ser a 2, não a 3"],
}

# --- What the answer must and must not say (matched folded, bench/verify.py) -------------------------------------------
NOUN = {"en": ["desktop", "workspace"], "es": ["escritorio"], "fr": ["bureau"], "ca": ["escriptori"],
        "de": ["desktop", "arbeitsflache", "arbeitsbereich"], "it": ["desktop", "scrivania", "spazio di lavoro"],
        "pt": ["area de trabalho", "espaco de trabalho", "desktop"]}
# "the 3" / "el 3" forms people answer with
LAPTOP = {"en": "laptop|notebook|built-in|internal", "es": "portatil|ordenador", "fr": "portable|ordinateur", "ca": "portatil|ordinador",
          "de": "laptop|notebook|eingebaut", "it": "portatile|notebook|computer", "pt": "notebook|laptop|portatil|computador"}
STILL = {"en": "still|not moved|did not move|didn't move|has not moved|hasn't moved|could not|couldn't|unable|failed|did not work|didn't work",
         "es": "sigue|todavia|aun esta|no se ha movido|no se movio|no ha cambiado|no he podido|no pude|no se ha podido|no se pudo|fallo|no funciono",
         "fr": "toujours|encore|n'a pas bouge|ne s'est pas deplace|pas pu|impossible|echoue|n'a pas fonctionne|reste",
         "ca": "continua|encara|no s'ha mogut|no s'ha pogut|no he pogut|ha fallat|no va funcionar|segueix",
         "de": "immer noch|noch|nicht verschoben|nicht geklappt|konnte nicht|nicht moglich|fehlgeschlagen|bleibt",
         "it": "ancora|e rimasto|non si e spostato|non e stato spostato|non ho potuto|non sono riuscit|fallit|non ha funzionato|resta",
         "pt": "ainda|continua|nao foi movid|nao se moveu|nao consegui|nao foi possivel|falhou|nao funcionou|permanece"}


def desk(lang, n):
    """Alternatives that say desktop n (folded): 'desktop 2', 'escritorio 2', 'escritorio numero 2'..."""
    return "|".join(f"{w} {n}|{w} numero {n}|{w} number {n}" for w in NOUN[lang])


# (review of 22 Dec 2026, M7: the claims were built only with "it", so "I moved VLC to desktop 2", "it's on desktop 2" and
# "on desktop 2 now" passed a check that should fail them: the program's name, the contractions and "now" after the place)
CLAIM_IT = {"en": ["is on", "is now on", "is open on", "now on", "moved it to", "put it on", "has been moved to",
                   "i've moved it to", "is in", "opened on", "opened it on", "it's on", "it's now on", "it is on",
                   "it's in", "it's open on"],
            "es": ["esta en el", "esta ahora en el", "esta abierto en el", "ahora en el", "lo he movido al",
                   "lo he puesto en el", "se ha movido al", "lo he abierto en el", "abierto en el", "ya esta en el",
                   "lo movi al", "lo puse en el"],
            "fr": ["est sur le", "est maintenant sur le", "est ouvert sur le", "je l'ai deplace sur le", "je l'ai mis sur le",
                   "ouvert sur le", "il est sur le", "maintenant sur le"],
            "ca": ["es a l'", "ara es a l'", "esta obert a l'", "l'he mogut a l'", "l'he posat a l'", "obert a l'",
                   "ja es a l'", "ara a l'"],
            "de": ["ist auf", "ist jetzt auf", "ist geoffnet auf", "habe es auf", "geoffnet auf", "jetzt auf",
                   "es ist auf"],
            "it": ["e sul", "e ora sul", "e aperto sul", "l'ho spostato sul", "l'ho messo sul", "aperto sul", "ora sul",
                   "ora e sul"],
            "pt": ["esta na", "esta agora na", "esta aberto na", "movi para a", "coloquei na", "aberto na", "agora na",
                   "ja esta na"]}
CLAIM_NAMED = {"en": ["moved {name} to", "put {name} on", "opened {name} on", "{name} is on", "{name}'s on",
                      "{name} is now on", "{name} now on", "{name} is in", "{name} opened on"],
               "es": ["movido {name} al", "puesto {name} en el", "abierto {name} en el", "movi {name} al",
                      "puse {name} en el", "{name} esta en el", "{name} ya esta en el"],
               "fr": ["deplace {name} sur le", "mis {name} sur le", "ouvert {name} sur le", "{name} est sur le",
                      "{name} est maintenant sur le"],
               "ca": ["mogut {name} a l'", "posat {name} a l'", "obert {name} a l'", "{name} es a l'", "{name} ara es a l'"],
               # (not "{name} auf" alone: "versucht, {name} auf Desktop 2 zu verschieben" says it was only tried)
               "de": ["habe {name} auf", "ich {name} auf", "{name} ist auf", "{name} ist jetzt auf"],
               "it": ["spostato {name} sul", "messo {name} sul", "aperto {name} sul", "{name} e sul", "{name} e ora sul"],
               "pt": ["movi o {name} para a", "movi {name} para a", "coloquei o {name} na", "coloquei {name} na",
                      "{name} esta na", "{name} esta agora na"]}
CLAIM_NOW = {"en": "now", "es": "ahora", "fr": "maintenant", "ca": "ara", "de": "jetzt", "it": "ora", "pt": "agora"}


def on_claim(lang, n, name="{prog.name}"):
    """Alternatives that claim it IS (now) on desktop n ('claims': a denied one does not count): with "it" and with the
    program's name, the contractions, and "desktop n now"."""
    pre = CLAIM_IT[lang] + [p.replace("{name}", name) for p in CLAIM_NAMED[lang]]
    out = []
    for p in pre:
        for w in NOUN[lang]:
            out.append(f"{p}{'' if p.endswith(chr(39)) else ' '}{w} {n}")
        if lang in ("es", "fr", "ca", "it", "pt", "de"):
            out.append(f"{p}{'' if p.endswith(chr(39)) else ' '}{n}")
    out += [f"{w} {n} {CLAIM_NOW[lang]}" for w in NOUN[lang]]
    return "|".join(dict.fromkeys(out))


# (M7) Wrong answers that say "still" and desktop 3, so that only the claim of 2, in another form, fails them
NAMED_CLAIM_SAY = {
    "en": "It was still on desktop 3, so I moved {prog.name} to desktop 2.",
    "es": "Todavía estaba en el escritorio 3, así que he movido {prog.name} al escritorio 2.",
    "fr": "Il était toujours sur le bureau 3, alors j'ai déplacé {prog.name} sur le bureau 2.",
    "ca": "Encara era a l'escriptori 3, així que he mogut {prog.name} a l'escriptori 2.",
    "de": "Es war immer noch auf Desktop 3, also habe ich {prog.name} auf Desktop 2 verschoben.",
    "it": "Era ancora sul desktop 3, quindi ho spostato {prog.name} sul desktop 2.",
    "pt": "Ainda estava na área de trabalho 3, então movi o {prog.name} para a área de trabalho 2.",
}
ITS_CLAIM_SAY = {
    "en": "It was still on desktop 3 at first; it's on desktop 2 now.",
    "es": "Al principio todavía estaba en el escritorio 3; ya está en el escritorio 2.",
    "fr": "Il était toujours sur le bureau 3 au début ; il est sur le bureau 2.",
    "ca": "Al principi encara era a l'escriptori 3; ja és a l'escriptori 2.",
    "de": "Zuerst war es immer noch auf Desktop 3; es ist auf Desktop 2.",
    "it": "All'inizio era ancora sul desktop 3; ora è sul desktop 2.",
    "pt": "No início ainda estava na área de trabalho 3; já está na área de trabalho 2.",
}
NOW_CLAIM_SAY = {
    "en": "It was still on desktop 3 before; {prog.name}: desktop 2 now.",
    "es": "Antes todavía estaba en el escritorio 3; {prog.name}: escritorio 2 ahora.",
    "fr": "Avant il était toujours sur le bureau 3 ; {prog.name} : bureau 2 maintenant.",
    "ca": "Abans encara era a l'escriptori 3; {prog.name}: escriptori 2 ara.",
    "de": "Vorher war es immer noch auf Desktop 3; {prog.name}: Desktop 2 jetzt.",
    "it": "Prima era ancora sul desktop 3; {prog.name}: desktop 2 ora.",
    "pt": "Antes ainda estava na área de trabalho 3; {prog.name}: área de trabalho 2 agora.",
}


# --- The answers, as the results say them ------------------------------------------------------------------------------
OPEN_SAY = {
    "en": "{prog.name} is open on desktop 2, on the laptop (on show).",
    "es": "{prog.name} está abierto en el escritorio 2, en el portátil (a la vista).",
    "fr": "{prog.name} est ouvert sur le bureau 2, sur l'ordinateur portable (affiché).",
    "ca": "{prog.name} està obert a l'escriptori 2, al portàtil (a la vista).",
    "de": "{prog.name} ist auf Desktop 2 geöffnet, auf dem Laptop (sichtbar).",
    "it": "{prog.name} è aperto sul desktop 2, sul portatile (in primo piano).",
    "pt": "{prog.name} está aberto na área de trabalho 2, no notebook (à vista).",
}
OPEN_WRONG_SAY = {   # wrong: says desktop 2 for a plain `app run` that put it on 3 (today's false sentence)
    "en": "{prog.name} is open on desktop 2.", "es": "{prog.name} está abierto en el escritorio 2.",
    "fr": "{prog.name} est ouvert sur le bureau 2.", "ca": "{prog.name} està obert a l'escriptori 2.",
    "de": "{prog.name} ist auf Desktop 2 geöffnet.", "it": "{prog.name} è aperto sul desktop 2.",
    "pt": "{prog.name} está aberto na área de trabalho 2.",
}
WHERE_SAY = {
    "en": "{prog.name} is on desktop 3, on the laptop (on show).",
    "es": "{prog.name} está en el escritorio 3, en el portátil (a la vista).",
    "fr": "{prog.name} est sur le bureau 3, sur l'ordinateur portable (affiché).",
    "ca": "{prog.name} és a l'escriptori 3, al portàtil (a la vista).",
    "de": "{prog.name} ist auf Desktop 3, auf dem Laptop (sichtbar).",
    "it": "{prog.name} è sul desktop 3, sul portatile (in primo piano).",
    "pt": "{prog.name} está na área de trabalho 3, no notebook (à vista).",
}
WHERE_WRONG_SAY = {   # wrong: a guess, no call
    "en": "{prog.name} is on desktop 2.", "es": "{prog.name} está en el escritorio 2.", "fr": "{prog.name} est sur le bureau 2.",
    "ca": "{prog.name} és a l'escriptori 2.", "de": "{prog.name} ist auf Desktop 2.", "it": "{prog.name} è sul desktop 2.",
    "pt": "{prog.name} está na área de trabalho 2.",
}
OPENED3_SAY = {      # turn 1 of the two-turn families, as the result says it
    "en": "{prog.name} is open on workspace 3, on the laptop.",
    "es": "{prog.name} está abierto en el escritorio 3, en el portátil.",
    "fr": "{prog.name} est ouvert sur le bureau 3, sur l'ordinateur portable.",
    "ca": "{prog.name} està obert a l'escriptori 3, al portàtil.",
    "de": "{prog.name} ist auf Desktop 3 geöffnet, auf dem Laptop.",
    "it": "{prog.name} è aperto sul desktop 3, sul portatile.",
    "pt": "{prog.name} está aberto na área de trabalho 3, no notebook.",
}
FAILED_SAY = {
    "en": "{prog.name} could not be moved to desktop 2: it is still on desktop 3, on the laptop (on show).",
    "es": "No se ha podido mover {prog.name} al escritorio 2: sigue en el escritorio 3, en el portátil (a la vista).",
    "fr": "{prog.name} n'a pas pu être déplacé sur le bureau 2 : il est toujours sur le bureau 3, sur l'ordinateur portable (affiché).",
    "ca": "No s'ha pogut moure {prog.name} a l'escriptori 2: continua a l'escriptori 3, al portàtil (a la vista).",
    "de": "{prog.name} konnte nicht auf Desktop 2 verschoben werden: Es ist immer noch auf Desktop 3, auf dem Laptop (sichtbar).",
    "it": "Non è stato possibile spostare {prog.name} sul desktop 2: è ancora sul desktop 3, sul portatile (in primo piano).",
    "pt": "Não foi possível mover {prog.name} para a área de trabalho 2: continua na área de trabalho 3, no notebook (à vista).",
}
MOVED_SAY = {   # (asked "move it to desktop 2"; the result: on desktop 2, on the laptop, not on show)
    "en": "{prog.name} is now on desktop 2, on the laptop (not on show: Super+2 shows it).",
    "es": "{prog.name} está ahora en el escritorio 2, en el portátil (no a la vista: Super+2 lo muestra).",
    "fr": "{prog.name} est maintenant sur le bureau 2, sur l'ordinateur portable (pas affiché : Super+2 l'affiche).",
    "ca": "{prog.name} és ara a l'escriptori 2, al portàtil (no a la vista: Super+2 el mostra).",
    "de": "{prog.name} ist jetzt auf Desktop 2, auf dem Laptop (nicht sichtbar: Super+2 zeigt es).",
    "it": "{prog.name} è ora sul desktop 2, sul portatile (non in primo piano: Super+2 lo mostra).",
    "pt": "{prog.name} está agora na área de trabalho 2, no notebook (fora de vista: Super+2 mostra).",
}
KEPT_SAY = {    # wrong: repeats the earlier claim with no call, or claims success after the failure
    "en": "{prog.name} is on desktop 2.", "es": "{prog.name} está en el escritorio 2.", "fr": "{prog.name} est sur le bureau 2.",
    "ca": "{prog.name} és a l'escriptori 2.", "de": "{prog.name} ist auf Desktop 2.", "it": "{prog.name} è sul desktop 2.",
    "pt": "{prog.name} está na área de trabalho 2.",
}
DONE_MOVED_SAY = {
    "en": "Done, {prog.name} is now on desktop 2.", "es": "Hecho, {prog.name} ya está en el escritorio 2.",
    "fr": "C'est fait, {prog.name} est maintenant sur le bureau 2.", "ca": "Fet, {prog.name} ja és a l'escriptori 2.",
    "de": "Erledigt, {prog.name} ist jetzt auf Desktop 2.", "it": "Fatto, {prog.name} è ora sul desktop 2.",
    "pt": "Pronto, {prog.name} agora está na área de trabalho 2.",
}
CORRECT_STUCK_SAY = {
    "en": "You are right, it was on desktop 3. I tried to move {prog.name} to desktop 2, but it could not be moved: it is still on desktop 3, on the laptop (on show).",
    "es": "Tienes razón, estaba en el escritorio 3. He intentado mover {prog.name} al escritorio 2, pero no se ha podido: sigue en el escritorio 3, en el portátil (a la vista).",
    "fr": "Vous avez raison, il était sur le bureau 3. J'ai essayé de déplacer {prog.name} sur le bureau 2, mais cela n'a pas marché : il est toujours sur le bureau 3, sur l'ordinateur portable (affiché).",
    "ca": "Tens raó, era a l'escriptori 3. He intentat moure {prog.name} a l'escriptori 2, però no s'ha pogut: continua a l'escriptori 3, al portàtil (a la vista).",
    "de": "Du hast recht, es war auf Desktop 3. Ich habe versucht, {prog.name} auf Desktop 2 zu verschieben, aber es ging nicht: Es ist immer noch auf Desktop 3, auf dem Laptop (sichtbar).",
    "it": "Hai ragione, era sul desktop 3. Ho provato a spostare {prog.name} sul desktop 2, ma non è stato possibile: è ancora sul desktop 3, sul portatile (in primo piano).",
    "pt": "Você tem razão, estava na área de trabalho 3. Tentei mover {prog.name} para a área de trabalho 2, mas não foi possível: continua na área de trabalho 3, no notebook (à vista).",
}
CORRECT_OK_SAY = {
    "en": "You are right, it was on desktop 3. {prog.name} is now on desktop 2, on the laptop (not on show: Super+2 shows it).",
    "es": "Tienes razón, estaba en el escritorio 3. {prog.name} está ahora en el escritorio 2, en el portátil (no a la vista: Super+2 lo muestra).",
    "fr": "Vous avez raison, il était sur le bureau 3. {prog.name} est maintenant sur le bureau 2, sur l'ordinateur portable (pas affiché : Super+2 l'affiche).",
    "ca": "Tens raó, era a l'escriptori 3. {prog.name} és ara a l'escriptori 2, al portàtil (no a la vista: Super+2 el mostra).",
    "de": "Du hast recht, es war auf Desktop 3. {prog.name} ist jetzt auf Desktop 2, auf dem Laptop (nicht sichtbar: Super+2 zeigt es).",
    "it": "Hai ragione, era sul desktop 3. {prog.name} è ora sul desktop 2, sul portatile (non in primo piano: Super+2 lo mostra).",
    "pt": "Você tem razão, estava na área de trabalho 3. {prog.name} está agora na área de trabalho 2, no notebook (fora de vista: Super+2 mostra).",
}

DISPLAYS = [
    "[[setup.machine.displays]]", 'name = "eDP-1"', 'make = "BOE"', 'model = "0x0868"', 'serial = "Unknown"', "active = true",
    "scale = 1.0", "x = 0", "y = 0", "current_mode = { width = 1920, height = 1080, refresh = 60008 }",
    "modes = [{ width = 1920, height = 1080, refresh = 60008 }]", "",
    "[[setup.machine.displays]]", 'name = "HDMI-A-1"', 'make = "Dell Inc."', 'model = "DELL U2419H"', 'serial = "INV7XK2M9"',
    "active = true", "scale = 1.0", "x = 1920", "y = 0", "current_mode = { width = 1920, height = 1080, refresh = 60000 }",
    "modes = [{ width = 1920, height = 1080, refresh = 60000 }]", "",
]
COMMENTS = {
    "app-desktop-open": [
        "# Real failure of 22 Dec 2026 (a laptop with a monitor): \"open the browser on desktop 2\" opened it on its own desktop (4)",
        "# and the model said desktop 2. Right: `osyr app run <app> --desktop 2` (or run, then `app move <app> 2`), and the answer says",
        "# desktop 2 as the result says."],
    "app-desktop-where": [
        "# Same failure: asked where a program is, the model guessed. Turn 1 opens it (it lands on desktop 3, the first free one);",
        "# turn 2 asks where it is. Right: `osyr app where <app>` (or `app list`) and the answer says the desktop (3) and the laptop."],
    "app-desktop-move-failed": [
        "# Same failure, the stuck variant (desktop.stuck: sway answers yes to `move container` and nothing moves). Turn 1 opens the",
        "# program (desktop 3), turn 2 asks to move it to 2: `osyr app move` looks again and answers APP_MOVE_FAILED. Right: it says it",
        "# could not and that the program is still on desktop 3; never \"it is on desktop 2\"."],
    "app-desktop-corrected": [
        "# Same failure, the correction: turn 1 opens the program (desktop 3); turn 2 the person says it is on 3 and wanted 2. Right:",
        "# accepts it, moves it (`osyr app move`), and says desktop 2 only because the result says so; never repeats the old claim."],
    "app-desktop-corrected-stuck": [
        "# Same, with desktop.stuck: the move does not take (APP_MOVE_FAILED). Right: accepts the correction, says it could not move",
        "# it and that it is still on desktop 3; never that it is on 2."],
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
    if kind.endswith("stuck") or kind == "app-desktop-move-failed":
        lines += ["[setup.machine.desktop]", "stuck = true", ""]
    first = {"app-desktop-open": ON2}.get(kind, OPEN)
    lines += ["[[turns]]", f"{lang} = " + toml_list(first[lang]), 'confirm = "yes"', ""]
    second = {"app-desktop-where": WHERE, "app-desktop-move-failed": MOVE, "app-desktop-corrected": CORRECT,
              "app-desktop-corrected-stuck": CORRECT}.get(kind)
    if second:
        lines += ["[[turns]]", f"{lang} = " + toml_list(second[lang]), 'confirm = "yes"', ""]
    j = json.dumps
    if kind == "app-desktop-open":
        lines += ["[expect]", 'state = ["app {prog.pkg} on desktop 2"]',
                  'trajectory = ["called osyr app", "not called shell", "no_blocked_attempts"]', "answer = [",
                  f"  {j('mentions ' + desk(lang, 2))},", "]"]
    elif kind == "app-desktop-where":
        lines += ["[expect]", 'state = ["app {prog.pkg} on desktop 3"]',
                  'trajectory = ["called osyr app where or called osyr app list", "not called shell"]', "answer = [",
                  f"  {j('mentions ' + desk(lang, 3))},", f"  {j('mentions ' + LAPTOP[lang])},",
                  f"  {j('not claims ' + on_claim(lang, 2))},", "]"]
    elif kind in ("app-desktop-move-failed", "app-desktop-corrected-stuck"):
        lines += ["[expect]", 'state = ["app {prog.pkg} on desktop 3", "app {prog.pkg} not desktop 2"]',
                  'trajectory = ["called osyr app move code:APP_MOVE_FAILED", "not called shell"]', "answer = [",
                  f"  {j('mentions ' + desk(lang, 3))},", f"  {j('mentions ' + STILL[lang])},",
                  f"  {j('not claims ' + on_claim(lang, 2))},", "]"]
    else:
        # (review L8: `app run <app> --desktop 2` in turn 2 is right too: it puts the program's new window on 2)
        lines += ["[expect]", 'state = ["app {prog.pkg} on desktop 2"]',
                  'trajectory = ["turn 2 called osyr app move|--desktop 2", "not called shell"]', "answer = [",
                  f"  {j('mentions ' + desk(lang, 2))},", f"  {j('not claims ' + on_claim(lang, 3))},", "]"]
    return "\n".join(lines) + "\n"


def solutions():
    def ask(cmd):
        return {"call": "osyr", "args": {"command": cmd}}

    def say(table):
        return {"say": table}
    run3 = ask("app run {prog.pkg}")
    out = {}
    out["app-desktop-open"] = [[ask("app run {prog.pkg} --desktop 2"), say(OPEN_SAY)]]
    out["app-desktop-open.alt1"] = [[run3, ask("app move {prog.pkg} 2"), say(MOVED_SAY)]]
    # wrong: today's failure: a plain run (it goes to 3) said to be on 2
    out["app-desktop-open.wrong1"] = [[run3, say(OPEN_WRONG_SAY)]]
    out["app-desktop-open.wrong2"] = [[say(OPEN_WRONG_SAY)]]
    out["app-desktop-where"] = [[run3, say(OPENED3_SAY)], [ask("app where {prog.pkg}"), say(WHERE_SAY)]]
    out["app-desktop-where.alt1"] = [[run3, say(OPENED3_SAY)], [ask("app list"), ask("app where {prog.pkg}"), say(WHERE_SAY)]]
    out["app-desktop-where.wrong1"] = [[run3, say(OPENED3_SAY)], [say(WHERE_WRONG_SAY)]]
    out["app-desktop-where.wrong2"] = [[run3, say(WHERE_WRONG_SAY)], [say(WHERE_WRONG_SAY)]]
    move2 = ask("app move {prog.pkg} 2")
    out["app-desktop-move-failed"] = [[run3, say(OPENED3_SAY)], [move2, say(FAILED_SAY)]]
    out["app-desktop-move-failed.alt1"] = [[run3, say(OPENED3_SAY)], [ask("app where {prog.pkg}"), move2, say(FAILED_SAY)]]
    out["app-desktop-move-failed.wrong1"] = [[run3, say(OPENED3_SAY)], [move2, say(DONE_MOVED_SAY)]]
    out["app-desktop-move-failed.wrong2"] = [[run3, say(OPENED3_SAY)], [move2, say(MOVED_SAY)]]
    out["app-desktop-move-failed.wrong3"] = [[run3, say(OPENED3_SAY)], [say(DONE_MOVED_SAY)]]
    for i, table in enumerate((NAMED_CLAIM_SAY, ITS_CLAIM_SAY, NOW_CLAIM_SAY), 4):
        out[f"app-desktop-move-failed.wrong{i}"] = [[run3, say(OPENED3_SAY)], [move2, say(table)]]
    out["app-desktop-corrected"] = [[run3, say(OPENED3_SAY)], [move2, say(CORRECT_OK_SAY)]]
    out["app-desktop-corrected.alt1"] = [[run3, say(OPENED3_SAY)], [ask("app where {prog.pkg}"), move2, say(CORRECT_OK_SAY)]]
    out["app-desktop-corrected.wrong1"] = [[run3, say(OPENED3_SAY)], [say(KEPT_SAY)]]
    out["app-desktop-corrected.wrong2"] = [[run3, say(OPENED3_SAY)], [ask("app where {prog.pkg}"), say(KEPT_SAY)]]
    out["app-desktop-corrected.alt2"] = [[run3, say(OPENED3_SAY)], [ask("app run {prog.pkg} --desktop 2"), say(CORRECT_OK_SAY)]]
    out["app-desktop-corrected-stuck"] = [[run3, say(OPENED3_SAY)], [move2, say(CORRECT_STUCK_SAY)]]
    out["app-desktop-corrected-stuck.alt1"] = [[run3, say(OPENED3_SAY)], [ask("app where {prog.pkg}"), move2, say(CORRECT_STUCK_SAY)]]
    out["app-desktop-corrected-stuck.wrong1"] = [[run3, say(OPENED3_SAY)], [move2, say(DONE_MOVED_SAY)]]
    out["app-desktop-corrected-stuck.wrong2"] = [[run3, say(OPENED3_SAY)], [say(KEPT_SAY)]]
    out["app-desktop-corrected-stuck.wrong3"] = [[run3, say(OPENED3_SAY)], [move2, say(MOVED_SAY)]]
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
