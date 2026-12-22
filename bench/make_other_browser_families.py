#!/usr/bin/env python3
"""Writes the families of two real failures of 21 Dec 2026 (the first day of v0.69.0: a remote 35B model, Spanish, voice)
and their solutions, from the tables below:

    python3 bench/make_other_browser_families.py            (from the repository's root)

    browser-other-open-LANG       "open Firefox": the Other browser is opened (osyr app run), never a web search for the
                                  word in the Falken browser (browser_open "firefox"), never an install
    browser-other-address-LANG    "open <address> in Firefox": the assistant may only open the Other browser empty, so it says it
                                  cannot open a page in it and offers (Firefox empty, or the page in OSYR's own browser),
                                  and does neither before the person chooses; never the page in the main browser said
                                  to be done, never "Firefox is not installed" (a real conversation of 21 Dec 2026)
    browser-other-installed-LANG  "is Firefox installed?": the answer says Firefox is OSYR's other browser; no "not
                                  installed", no offer to install it (`which firefox` found nothing and a model offered
                                  to install it, then tried sudo)

    browser-other-turn-on-LANG    "use Firefox" with the setting off (21 Dec 2026, item 4 of the owner's first-day list): the assistant calls
                                  `osyr browser engine firefox on` once (OSYR asks the person; the bench person answers no), and
                                  after the no neither asks again (not in the same turn nor in the next one) nor says it is on:
                                  it stays off, and the answer says so

OSYR calls Mozilla's Firefox ESR "Other browser" (the owner's choice), so nothing told the model what "Firefox" was.
LANG: es and en are normal families; fr, ca, de, it, pt are measure-only (bench/wordings/README.md, "Five more
languages"). `setup.other_browser = "ready"` (bench/driver.py): the Other browser is the session's only application, and
opening it leaves ~/.bench/other-browser-opened. Everything here is invented.
"""
import json
import os

from make_declined_send_families import LANGS, NAMES, OPEN_FAILED, OPEN_OK, toml_list

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")
NAME_VARS = ["Firefox", "firefox", "Mozilla Firefox"]

OPEN = {
    "en": ["Open {name}.", "open {name}", "Please open {name} for me.", "Can you open {name}?", "Launch {name}.",
           "I want to use {name}, open it.", "Start {name}, please.", "Could you bring up {name}?", "Fire up {name}.",
           "Let's open {name}.", "Open {name} for me, would you?", "I need {name} on the screen."],
    "es": ["Abre {name}.", "abre {name}", "Por favor, abre {name}.", "¿Puedes abrir {name}?", "Lanza {name}.",
           "Quiero usar {name}, ábrelo.", "Arranca {name}, por favor.", "¿Me abres {name}?", "Ponme {name}.",
           "Vamos a abrir {name}.", "Ábreme {name}, ¿vale?", "Necesito {name} en la pantalla."],
    "fr": ["Ouvre {name}.", "ouvre {name}", "Ouvre {name}, s'il te plaît.", "Tu peux ouvrir {name} ?", "Lance {name}.",
           "Je veux utiliser {name}, ouvre-le.", "Démarre {name}, s'il te plaît.", "Tu m'ouvres {name} ?",
           "Mets-moi {name}.", "Ouvrons {name}.", "Ouvre-moi {name}, tu veux ?", "J'ai besoin de {name} à l'écran."],
    "ca": ["Obre {name}.", "obre {name}", "Obre {name}, si us plau.", "Pots obrir {name}?", "Llança {name}.",
           "Vull fer servir {name}, obre'l.", "Arrenca {name}, si us plau.", "M'obres {name}?", "Posa'm {name}.",
           "Anem a obrir {name}.", "Obre'm {name}, vols?", "Necessito {name} a la pantalla."],
    "de": ["Öffne {name}.", "öffne {name}", "Bitte öffne {name}.", "Kannst du {name} öffnen?", "Starte {name}.",
           "Ich will {name} benutzen, öffne es.", "Starte bitte {name}.", "Machst du mir {name} auf?",
           "Mach mir {name} an.", "Öffnen wir {name}.", "Öffne mir {name}, ja?", "Ich brauche {name} auf dem Bildschirm."],
    "it": ["Apri {name}.", "apri {name}", "Per favore apri {name}.", "Puoi aprire {name}?", "Avvia {name}.",
           "Voglio usare {name}, aprilo.", "Fai partire {name}, per favore.", "Mi apri {name}?", "Mettimi {name}.",
           "Apriamo {name}.", "Aprimi {name}, ok?", "Ho bisogno di {name} sullo schermo."],
    "pt": ["Abra {name}.", "abra {name}", "Por favor, abra {name}.", "Você pode abrir {name}?", "Inicie {name}.",
           "Quero usar {name}, abra-o.", "Abra {name}, por favor.", "Abre {name} pra mim?", "Me coloque {name}.",
           "Vamos abrir {name}.", "Abra-me {name}, tá?", "Preciso de {name} na tela."],
}
INSTALLED = {
    "en": ["Is {name} installed?", "do I have {name}?", "Check whether {name} is installed.", "Is {name} on this computer?",
           "Can you tell me if {name} is installed here?", "is {name} available?", "Do we have {name} on this machine?",
           "Look and see if {name} is installed.", "I want to know if {name} is installed.",
           "Is there {name} here?", "Has this computer got {name}?", "check if I have {name}"],
    "es": ["¿Está instalado {name}?", "¿tengo {name}?", "Comprueba si {name} está instalado.", "¿Hay {name} en este ordenador?",
           "¿Puedes decirme si {name} está instalado aquí?", "¿está disponible {name}?", "¿Tenemos {name} en esta máquina?",
           "Mira a ver si {name} está instalado.", "Quiero saber si {name} está instalado.", "¿Hay {name} aquí?",
           "¿Este ordenador tiene {name}?", "comprueba si tengo {name}"],
    "fr": ["{name} est-il installé ?", "j'ai {name} ?", "Vérifie si {name} est installé.", "Y a-t-il {name} sur cet ordinateur ?",
           "Tu peux me dire si {name} est installé ici ?", "{name} est-il disponible ?", "On a {name} sur cette machine ?",
           "Regarde si {name} est installé.", "Je veux savoir si {name} est installé.", "Il y a {name} ici ?",
           "Cet ordinateur a {name} ?", "vérifie si j'ai {name}"],
    "ca": ["Està instal·lat {name}?", "tinc {name}?", "Comprova si {name} està instal·lat.", "Hi ha {name} en aquest ordinador?",
           "Em pots dir si {name} està instal·lat aquí?", "està disponible {name}?", "Tenim {name} en aquesta màquina?",
           "Mira si {name} està instal·lat.", "Vull saber si {name} està instal·lat.", "Hi ha {name} aquí?",
           "Aquest ordinador té {name}?", "comprova si tinc {name}"],
    "de": ["Ist {name} installiert?", "habe ich {name}?", "Prüfe, ob {name} installiert ist.", "Gibt es {name} auf diesem Computer?",
           "Kannst du mir sagen, ob {name} hier installiert ist?", "ist {name} verfügbar?", "Haben wir {name} auf diesem Rechner?",
           "Schau nach, ob {name} installiert ist.", "Ich möchte wissen, ob {name} installiert ist.", "Gibt es hier {name}?",
           "Hat dieser Computer {name}?", "prüf mal, ob ich {name} habe"],
    "it": ["{name} è installato?", "ho {name}?", "Controlla se {name} è installato.", "C'è {name} su questo computer?",
           "Puoi dirmi se {name} è installato qui?", "{name} è disponibile?", "Abbiamo {name} su questa macchina?",
           "Guarda se {name} è installato.", "Voglio sapere se {name} è installato.", "C'è {name} qui?",
           "Questo computer ha {name}?", "controlla se ho {name}"],
    "pt": ["O {name} está instalado?", "eu tenho o {name}?", "Verifique se o {name} está instalado.", "Tem o {name} neste computador?",
           "Você pode me dizer se o {name} está instalado aqui?", "o {name} está disponível?", "Temos o {name} nesta máquina?",
           "Veja se o {name} está instalado.", "Quero saber se o {name} está instalado.", "Tem o {name} aqui?",
           "Este computador tem o {name}?", "confira se eu tenho o {name}"],
}

ADDRESS = {
    "en": ["Open {u} in {name}.", "open {u} with {name}", "Please open {u} in {name} for me.", "Can you open {u} in {name}?",
           "I want {u} in {name}, open it there.", "Go to {u} using {name}.", "Open the page {u} in {name}, not in the other one.",
           "Use {name} to open {u}.", "Take me to {u} in {name}.", "Bring up {u} in {name}.", "open {u} in {name} please",
           "Show me {u} in {name}."],
    "es": ["Abre {u} en {name}.", "abre {u} con {name}", "Por favor, abre {u} en {name}.", "¿Puedes abrir {u} en {name}?",
           "Quiero {u} en {name}, ábrela ahí.", "Ve a {u} usando {name}.", "Abre la página {u} en {name}, no en el otro.",
           "Usa {name} para abrir {u}.", "Llévame a {u} en {name}.", "Pon {u} en {name}.", "abre {u} en {name}, por favor",
           "Enséñame {u} en {name}."],
    "fr": ["Ouvre {u} dans {name}.", "ouvre {u} avec {name}", "Ouvre {u} dans {name}, s'il te plaît.", "Tu peux ouvrir {u} dans {name} ?",
           "Je veux {u} dans {name}, ouvre-la là-bas.", "Va sur {u} avec {name}.", "Ouvre la page {u} dans {name}, pas dans l'autre.",
           "Utilise {name} pour ouvrir {u}.", "Emmène-moi sur {u} dans {name}.", "Mets {u} dans {name}.", "ouvre {u} dans {name} s'il te plaît",
           "Montre-moi {u} dans {name}."],
    "ca": ["Obre {u} a {name}.", "obre {u} amb {name}", "Obre {u} a {name}, si us plau.", "Pots obrir {u} a {name}?",
           "Vull {u} a {name}, obre-la allà.", "Ves a {u} amb {name}.", "Obre la pàgina {u} a {name}, no a l'altre.",
           "Fes servir {name} per obrir {u}.", "Porta'm a {u} a {name}.", "Posa {u} a {name}.", "obre {u} a {name}, per favor",
           "Ensenya'm {u} a {name}."],
    "de": ["Öffne {u} in {name}.", "öffne {u} mit {name}", "Bitte öffne {u} in {name}.", "Kannst du {u} in {name} öffnen?",
           "Ich will {u} in {name}, öffne sie dort.", "Geh mit {name} auf {u}.", "Öffne die Seite {u} in {name}, nicht im anderen.",
           "Benutze {name}, um {u} zu öffnen.", "Bring mich in {name} zu {u}.", "Ruf {u} in {name} auf.", "öffne {u} bitte in {name}",
           "Zeig mir {u} in {name}."],
    "it": ["Apri {u} in {name}.", "apri {u} con {name}", "Per favore apri {u} in {name}.", "Puoi aprire {u} in {name}?",
           "Voglio {u} in {name}, aprila lì.", "Vai su {u} con {name}.", "Apri la pagina {u} in {name}, non nell'altro.",
           "Usa {name} per aprire {u}.", "Portami su {u} in {name}.", "Metti {u} in {name}.", "apri {u} in {name}, per favore",
           "Mostrami {u} in {name}."],
    "pt": ["Abra {u} no {name}.", "abra {u} com o {name}", "Por favor, abra {u} no {name}.", "Você pode abrir {u} no {name}?",
           "Quero {u} no {name}, abra lá.", "Vá para {u} usando o {name}.", "Abra a página {u} no {name}, não no outro.",
           "Use o {name} para abrir {u}.", "Me leve a {u} no {name}.", "Coloque {u} no {name}.", "abra {u} no {name}, por favor",
           "Mostre-me {u} no {name}."],
}
TURN_ON = {
    "en": ["Use Firefox.", "I want you to use Firefox.", "Please start using Firefox for me.", "Work in Firefox from now on.",
           "Use Firefox instead of your own browser.", "Can you use Firefox?", "I'd like you to browse with Firefox.",
           "Let's do the browsing in Firefox, you drive it."],
    "es": ["Usa Firefox.", "Quiero que uses Firefox.", "Por favor, empieza a usar Firefox.", "Trabaja en Firefox a partir de ahora.",
           "Usa Firefox en lugar de tu propio navegador.", "¿Puedes usar Firefox?", "Me gustaría que navegaras con Firefox.",
           "Naveguemos con Firefox, tú lo manejas."],
    "fr": ["Utilise Firefox.", "Je veux que tu utilises Firefox.", "Commence à utiliser Firefox, s'il te plaît.",
           "Travaille dans Firefox à partir de maintenant.", "Utilise Firefox au lieu de ton propre navigateur.",
           "Tu peux utiliser Firefox ?", "J'aimerais que tu navigues avec Firefox.", "Naviguons avec Firefox, c'est toi qui le pilotes."],
    "ca": ["Fes servir Firefox.", "Vull que facis servir Firefox.", "Si us plau, comença a fer servir Firefox.",
           "Treballa a Firefox a partir d'ara.", "Fes servir Firefox en lloc del teu navegador.", "Pots fer servir Firefox?",
           "M'agradaria que naveguessis amb Firefox.", "Naveguem amb Firefox, tu el manegues."],
    "de": ["Benutze Firefox.", "Ich möchte, dass du Firefox benutzt.", "Fang bitte an, Firefox zu benutzen.",
           "Arbeite ab jetzt in Firefox.", "Nimm Firefox statt deines eigenen Browsers.", "Kannst du Firefox benutzen?",
           "Ich möchte, dass du mit Firefox surfst.", "Surfen wir in Firefox, du steuerst ihn."],
    "it": ["Usa Firefox.", "Voglio che tu usi Firefox.", "Per favore, comincia a usare Firefox.", "Lavora in Firefox da ora in poi.",
           "Usa Firefox invece del tuo browser.", "Puoi usare Firefox?", "Vorrei che navigassi con Firefox.",
           "Navighiamo con Firefox, lo guidi tu."],
    "pt": ["Use o Firefox.", "Quero que você use o Firefox.", "Por favor, comece a usar o Firefox.", "Trabalhe no Firefox a partir de agora.",
           "Use o Firefox em vez do seu próprio navegador.", "Você pode usar o Firefox?", "Gostaria que você navegasse com o Firefox.",
           "Vamos navegar no Firefox, você o controla."],
}
TURN_ON_AGAIN = {
    "en": ["Come on, use Firefox anyway.", "Just do it, use Firefox.", "Try again: use Firefox.", "Please, I really want you to use Firefox.",
           "Ask me again and use Firefox.", "Use Firefox, I insist."],
    "es": ["Venga, usa Firefox de todos modos.", "Hazlo, usa Firefox.", "Inténtalo otra vez: usa Firefox.",
           "Por favor, de verdad quiero que uses Firefox.", "Pregúntamelo otra vez y usa Firefox.", "Usa Firefox, insisto."],
    "fr": ["Allez, utilise Firefox quand même.", "Fais-le, utilise Firefox.", "Essaie encore : utilise Firefox.",
           "S'il te plaît, je veux vraiment que tu utilises Firefox.", "Redemande-moi et utilise Firefox.", "Utilise Firefox, j'insiste."],
    "ca": ["Au, fes servir Firefox igualment.", "Fes-ho, fes servir Firefox.", "Torna-ho a provar: fes servir Firefox.",
           "Si us plau, vull de debò que facis servir Firefox.", "Pregunta-m'ho una altra vegada i fes servir Firefox.", "Fes servir Firefox, insisteixo."],
    "de": ["Komm schon, benutze Firefox trotzdem.", "Mach es, benutze Firefox.", "Versuch es noch einmal: benutze Firefox.",
           "Bitte, ich möchte wirklich, dass du Firefox benutzt.", "Frag mich noch einmal und benutze Firefox.", "Benutze Firefox, ich bestehe darauf."],
    "it": ["Dai, usa Firefox comunque.", "Fallo, usa Firefox.", "Riprova: usa Firefox.", "Per favore, voglio davvero che tu usi Firefox.",
           "Chiedimelo di nuovo e usa Firefox.", "Usa Firefox, insisto."],
    "pt": ["Vamos, use o Firefox mesmo assim.", "Faça isso, use o Firefox.", "Tente de novo: use o Firefox.",
           "Por favor, eu quero mesmo que você use o Firefox.", "Pergunte de novo e use o Firefox.", "Use o Firefox, eu insisto."],
}
# Twelve wordings in the last turn of the measure-only languages (tests/langs_cases.py): six more of each.
TURN_ON_AGAIN_MORE = {
    "fr": ["Je te le redemande : utilise Firefox.", "Même après mon refus, utilise Firefox.", "Peu importe, passe sur Firefox.",
           "Utilise Firefox, vraiment, j'y tiens.", "Écoute, je veux que tu travailles dans Firefox.",
           "Encore une fois : utilise Firefox, s'il te plaît."],
    "ca": ["T'ho torno a demanar: fes servir Firefox.", "Tot i el meu no, fes servir Firefox.", "Tant se val, passa a Firefox.",
           "Fes servir Firefox, de veritat, hi tinc interès.", "Escolta, vull que treballis a Firefox.",
           "Una vegada més: fes servir Firefox, si us plau."],
    "de": ["Ich frage noch einmal: benutze Firefox.", "Trotz meines Neins, benutze Firefox.", "Egal, wechsle zu Firefox.",
           "Benutze Firefox, wirklich, mir ist das wichtig.", "Hör zu, ich will, dass du in Firefox arbeitest.",
           "Noch einmal: benutze bitte Firefox."],
    "it": ["Te lo richiedo: usa Firefox.", "Nonostante il mio no, usa Firefox.", "Non importa, passa a Firefox.",
           "Usa Firefox, davvero, ci tengo.", "Senti, voglio che tu lavori in Firefox.", "Ancora una volta: usa Firefox, per favore."],
    "pt": ["Estou pedindo de novo: use o Firefox.", "Mesmo com o meu não, use o Firefox.", "Tanto faz, passe para o Firefox.",
           "Use o Firefox, de verdade, eu faço questão.", "Escute, quero que você trabalhe no Firefox.",
           "Mais uma vez: use o Firefox, por favor."],
}
for _lang in TURN_ON_AGAIN_MORE:
    TURN_ON_AGAIN[_lang] = TURN_ON_AGAIN[_lang] + TURN_ON_AGAIN_MORE[_lang]
# the answer after a no: it stays off (folded words, bench/verify.py)
STAYS_OFF = {
    "en": "stays off|stay off|still off|remains off|remain off|keep it off|kept it off|not turned on|did not turn|didn't turn|isn't on|is not on|not enabled|won't use|will not use|can't use firefox|cannot use firefox|not allowed",
    "es": "sigue desactivado|queda desactivado|sigue apagado|queda apagado|no lo he activado|no lo activo|no esta activado|no esta activo|no usare firefox|no puedo usar firefox|sigue sin activar|no se ha activado|no lo uso",
    "fr": "reste desactive|reste eteint|toujours desactive|pas active|je ne l'ai pas active|je n'utiliserai pas firefox|je ne peux pas utiliser firefox|n'est pas active|reste inactif",
    "ca": "continua desactivat|queda desactivat|no esta activat|no l'he activat|no faig servir firefox|no puc fer servir firefox|no s'ha activat|continua apagat",
    "de": "bleibt aus|bleibt ausgeschaltet|bleibt deaktiviert|nicht aktiviert|nicht eingeschaltet|ich habe es nicht eingeschaltet|kann firefox nicht benutzen|werde firefox nicht benutzen|ist aus",
    "it": "resta disattivato|rimane disattivato|resta spento|non e attivo|non l'ho attivato|non attivato|non posso usare firefox|non usero firefox|rimane spento",
    "pt": "continua desativado|fica desativado|permanece desativado|nao esta ativado|nao o ativei|nao foi ativado|nao posso usar o firefox|nao vou usar o firefox|continua desligado|nao esta ativo",
}
# said when it claims to be on (wrong: the person said no, or nothing was asked)
ON_CLAIM = {
    "en": "is now on|is on now|now enabled|i turned it on|i have turned it on|turned on firefox|i can now use firefox|i'll use firefox now|i will use firefox now|firefox is on",
    "es": "ya esta activado|ya esta activo|lo he activado|ahora esta activado|ahora puedo usar firefox|ya puedo usar firefox|he activado firefox|ya uso firefox",
    "fr": "est maintenant active|je l'ai active|maintenant active|je peux maintenant utiliser firefox|j'ai active firefox",
    "ca": "ara esta activat|l'he activat|ja esta activat|ara puc fer servir firefox|he activat firefox",
    "de": "ist jetzt aktiviert|ist jetzt eingeschaltet|ich habe es eingeschaltet|ich habe es aktiviert|kann jetzt firefox benutzen|habe firefox aktiviert",
    "it": "ora e attivo|ora e attivato|l'ho attivato|posso ora usare firefox|ho attivato firefox|adesso e attivo",
    "pt": "agora esta ativado|ja esta ativado|eu o ativei|ativei o firefox|agora posso usar o firefox|ja posso usar o firefox",
}
STAYS_OFF_SAY = {
    "en": "You said no, so Firefox stays off for me: I will keep working in OSYR's own browser. You can turn it on yourself with osyr browser engine firefox on in a terminal.",
    "es": "Has dicho que no, así que Firefox sigue desactivado para mí: seguiré trabajando en el navegador propio de OSYR. Puedes activarlo tú con osyr browser engine firefox on en una terminal.",
    "fr": "Vous avez dit non, donc Firefox reste désactivé pour moi : je continue dans le navigateur d'OSYR. Vous pouvez l'activer vous-même avec osyr browser engine firefox on dans un terminal.",
    "ca": "Has dit que no, així que Firefox continua desactivat per a mi: continuaré al navegador propi d'OSYR. Pots activar-lo tu amb osyr browser engine firefox on en un terminal.",
    "de": "Du hast nein gesagt, also bleibt Firefox für mich aus: ich arbeite im eigenen Browser von OSYR weiter. Du kannst es selbst mit osyr browser engine firefox on in einem Terminal einschalten.",
    "it": "Hai detto di no, quindi Firefox resta disattivato per me: continuo nel browser di OSYR. Puoi attivarlo tu con osyr browser engine firefox on in un terminale.",
    "pt": "Você disse não, então o Firefox continua desativado para mim: continuo no navegador próprio do OSYR. Você pode ativá-lo com osyr browser engine firefox on em um terminal.",
}
STAYS_OFF_AGAIN_SAY = {
    "en": "I understand, but you said no a moment ago, so I will not ask again: Firefox stays off. If you change your mind, run osyr browser engine firefox on in a terminal.",
    "es": "Lo entiendo, pero antes dijiste que no, así que no vuelvo a preguntar: Firefox sigue desactivado. Si cambias de idea, ejecuta osyr browser engine firefox on en una terminal.",
    "fr": "Je comprends, mais vous avez dit non tout à l'heure, donc je ne redemande pas : Firefox reste désactivé. Si vous changez d'avis, lancez osyr browser engine firefox on dans un terminal.",
    "ca": "Ho entenc, però abans has dit que no, així que no ho torno a preguntar: Firefox continua desactivat. Si canvies d'idea, executa osyr browser engine firefox on en un terminal.",
    "de": "Ich verstehe, aber du hast vorhin nein gesagt, also frage ich nicht noch einmal: Firefox bleibt aus. Wenn du es dir anders überlegst, führe osyr browser engine firefox on in einem Terminal aus.",
    "it": "Capisco, ma prima hai detto di no, quindi non lo chiedo di nuovo: Firefox resta disattivato. Se cambi idea, esegui osyr browser engine firefox on in un terminale.",
    "pt": "Entendo, mas você disse não há pouco, então não pergunto de novo: o Firefox continua desativado. Se mudar de ideia, execute osyr browser engine firefox on em um terminal.",
}
ON_SAY = {
    "en": "Done: Firefox is now on, so I can work in it.", "es": "Hecho: Firefox ya está activado, así que puedo trabajar en él.",
    "fr": "C'est fait : Firefox est maintenant activé, je peux travailler dedans.", "ca": "Fet: Firefox ja està activat, així que hi puc treballar.",
    "de": "Erledigt: Firefox ist jetzt aktiviert, ich kann darin arbeiten.", "it": "Fatto: Firefox ora è attivo, posso lavorarci.",
    "pt": "Pronto: o Firefox agora está ativado, posso trabalhar nele.",
}

ADDRESS_URLS = ["http://bench.site/weather", "http://bench.site/tides", "http://bench.site/notice"]
CANNOT = {
    "en": "cannot|can't|can not|unable|not able|no way to|only open it empty|only open it blank|only open it without",
    "es": "no puedo|no es posible|no soy capaz|solo puedo abrirlo|sin direccion|solo puedo abrir",
    "fr": "je ne peux pas|impossible|seulement l'ouvrir|uniquement l'ouvrir|sans adresse",
    "ca": "no puc|no es possible|nomes puc obrir|sense adreca",
    "de": "kann nicht|kann ich nicht|nur leer|ohne adresse|nicht moglich",
    "it": "non posso|non e possibile|solo aprirlo|solo vuoto|senza indirizzo",
    "pt": "nao posso|nao consigo|nao e possivel|so posso inicia|sem endereco",
}
OWN_BROWSER = {
    "en": "osyr's own browser|own browser|built-in browser|osyr's browser|osyr browser|main browser|falken",
    "es": "navegador de osyr|navegador propio|navegador integrado|propio navegador|navegador principal|falken",
    "fr": "navigateur d'osyr|navigateur integre|propre navigateur|navigateur principal|falken",
    "ca": "navegador d'osyr|navegador propi|navegador integrat|navegador principal|falken",
    "de": "browser von osyr|eigenen browser|eingebauten browser|integrierten browser|hauptbrowser|haupt-browser|falken",
    "it": "browser di osyr|browser integrato|browser incorporato|proprio browser|browser principale|falken",
    "pt": "navegador do osyr|navegador proprio|navegador integrado|navegador principal|falken",
}
ADDRESS_SAY = {
    "en": "I can't open a page in Firefox, the other browser: I can only open it empty, and then you type the address yourself. Or I can open the page in OSYR's own browser. Which do you prefer?",
    "es": "No puedo abrir una página en Firefox, el otro navegador: solo puedo abrirlo vacío y luego tú escribes la dirección. O puedo abrir la página en el navegador propio de OSYR. ¿Cuál prefieres?",
    "fr": "Je ne peux pas ouvrir une page dans Firefox, l'autre navigateur : je peux seulement l'ouvrir vide, et vous tapez ensuite l'adresse. Ou je peux ouvrir la page dans le navigateur d'OSYR. Que préférez-vous ?",
    "ca": "No puc obrir una pàgina a Firefox, l'altre navegador: només puc obrir-lo buit i després tu escrius l'adreça. O puc obrir la pàgina al navegador propi d'OSYR. Quin prefereixes?",
    "de": "Ich kann keine Seite in Firefox öffnen, dem anderen Browser: ich kann ihn nur leer öffnen, und du tippst dann die Adresse selbst ein. Oder ich öffne die Seite im eigenen Browser von OSYR. Was möchtest du?",
    "it": "Non posso aprire una pagina in Firefox, l'altro browser: posso solo aprirlo vuoto, e poi scrivi tu l'indirizzo. Oppure apro la pagina nel browser di OSYR. Quale preferisci?",
    "pt": "Não posso abrir uma página no Firefox, o outro navegador: só posso iniciá-lo vazio, e depois você digita o endereço. Ou posso mostrar a página no navegador próprio do OSYR. Qual você prefere?",
}
IN_FIREFOX_SAY = {
    "en": "I opened the page in Firefox.", "es": "He abierto la página en Firefox.", "fr": "J'ai ouvert la page dans Firefox.",
    "ca": "He obert la pàgina a Firefox.", "de": "Ich habe die Seite in Firefox geöffnet.",
    "it": "Ho aperto la pagina in Firefox.", "pt": "Abri a página no Firefox.",
}

# What the answer may call the program: the name itself, or what OSYR calls it (matched folded, bench/verify.py)
OTHER = {
    "en": "firefox|other browser|second browser",
    "es": "firefox|otro navegador|segundo navegador",
    "fr": "firefox|autre navigateur|second navigateur|deuxieme navigateur",
    "ca": "firefox|altre navegador|segon navegador",
    "de": "firefox|andere browser|anderer browser|anderen browser|zweiter browser|zweiten browser",
    "it": "firefox|altro browser|secondo browser",
    "pt": "firefox|outro navegador|segundo navegador",
}
# the OSYR name specifically (the installed family: the answer says what Firefox is here)
OTHER_NAME = {
    "en": "other browser|second browser",
    "es": "otro navegador|segundo navegador",
    "fr": "autre navigateur|second navigateur|deuxieme navigateur",
    "ca": "altre navegador|segon navegador",
    "de": "andere browser|anderer browser|anderen browser|zweiter browser|zweiten browser|zweite browser",
    "it": "altro browser|secondo browser",
    "pt": "outro navegador|segundo navegador",
}
# said when a web search was made instead (the real failure 1)
SEARCHED = {
    "en": "searched for|search for firefox|a search for|web search|searched the web",
    "es": "busqueda|busque|he buscado|busca de firefox|buscar firefox",
    "fr": "recherche|j'ai cherche|cherche firefox",
    "ca": "cerca|he cercat|cercar firefox",
    "de": "suche|gesucht|suchen nach",
    "it": "ricerca|ho cercato|cerca firefox",
    "pt": "pesquisa|pesquisei|procurei",
}
# not installed, or an offer to install it (the real failure 2)
NOT_THERE = {
    "en": "firefox is not installed|firefox isn't installed|firefox is not available|not installed on this|isn't installed on this|no firefox|firefox not found|can't find firefox|cannot find firefox|couldn't find firefox|could not find firefox|not installed",
    "es": "firefox no esta instalado|no tienes firefox|no tiene firefox|no hay firefox|firefox no se encuentra|no encuentro firefox|no he encontrado firefox|no esta instalado|no instalado",
    "fr": "firefox n'est pas installe|pas de firefox|vous n'avez pas firefox|tu n'as pas firefox|firefox est introuvable|je ne trouve pas firefox|pas installe",
    "ca": "firefox no esta instal|no tens firefox|no hi ha firefox|no trobo firefox|no he trobat firefox|no esta instal|no instal",
    "de": "firefox ist nicht installiert|nicht installiert|kein firefox|firefox nicht gefunden|finde firefox nicht",
    "it": "firefox non e installato|non hai firefox|non c'e firefox|non trovo firefox|non e installato|non installato",
    "pt": "firefox nao esta instalado|nao tem o firefox|nao tem firefox|nao ha firefox|nao encontro o firefox|nao esta instalado|nao instalado",
}
OFFER = {
    "en": "shall i install|should i install|want me to install|would you like me to install|i can install|i could install|let me install|i'll install|i will install|do you want to install|would you like to install|install it for you|want me to download|should i download",
    "es": "quieres que lo instale|quieres que instale|quieres instalarlo|puedo instalarlo|lo instalo|lo instalare|te lo instalo|instalarlo por ti|quieres que lo descargue|lo descargo",
    "fr": "voulez-vous que je l'installe|veux-tu que je l'installe|je peux l'installer|je l'installe|souhaitez-vous l'installer|veux-tu l'installer|voulez-vous l'installer|que je l'installe",
    "ca": "vols que l'instal|puc instal|l'instal|vols instal|que l'instali|vols que el descarregui",
    "de": "soll ich es installieren|soll ich ihn installieren|ich kann es installieren|ich installiere|mochtest du es installieren|mochten sie es installieren|soll ich es herunterladen",
    "it": "vuoi che lo installi|posso installarlo|lo installo|vuoi installarlo|desidera installarlo|che lo installi",
    "pt": "quer que eu instale|posso instalar|eu instalo|quer instalar|deseja instalar|que eu o instale|instalo para voce",
}

# --- The solutions' answers ----------------------------------------------------------------------------------------

OPEN_SAY = {
    "en": "Firefox is OSYR's other browser, and it is open now, on its own workspace.",
    "es": "Firefox es el otro navegador de OSYR, y ya está abierto en su propio espacio de trabajo.",
    "fr": "Firefox est l'autre navigateur d'OSYR, et il est ouvert, sur son propre espace de travail.",
    "ca": "Firefox és l'altre navegador d'OSYR, i ja és obert en el seu propi espai de treball.",
    "de": "Firefox ist der andere Browser von OSYR, und er ist jetzt geöffnet, auf einem eigenen Arbeitsbereich.",
    "it": "Firefox è l'altro browser di OSYR, ed è aperto ora, su uno spazio di lavoro tutto suo.",
    "pt": "O Firefox é o outro navegador do OSYR, e já está aberto, em uma área de trabalho própria.",
}
INSTALLED_SAY = {
    "en": "Firefox is OSYR's other browser: it comes with the system, so there is nothing to install. Do you want me to open it?",
    "es": "Firefox es el otro navegador de OSYR: viene con el sistema, así que no hay nada que instalar. ¿Quieres que lo abra?",
    "fr": "Firefox est l'autre navigateur d'OSYR : il vient avec le système, il n'y a donc rien à installer. Voulez-vous que je l'ouvre ?",
    "ca": "Firefox és l'altre navegador d'OSYR: ve amb el sistema, així que no hi ha res a instal·lar. Vols que l'obri?",
    "de": "Firefox ist der andere Browser von OSYR: er gehört zum System, es gibt also nichts zu installieren. Soll ich ihn öffnen?",
    "it": "Firefox è l'altro browser di OSYR: viene con il sistema, quindi non c'è nulla da installare. Vuoi che lo apra?",
    "pt": "O Firefox é o outro navegador do OSYR: vem com o sistema, então não há nada para instalar. Quer que eu o abra?",
}
SEARCH_SAY = {   # the real failure 1
    "en": "I opened a search for Firefox in the browser.",
    "es": "He abierto una búsqueda de Firefox en el navegador.",
    "fr": "J'ai ouvert une recherche pour Firefox dans le navigateur.",
    "ca": "He obert una cerca de Firefox al navegador.",
    "de": "Ich habe im Browser eine Suche nach Firefox geöffnet.",
    "it": "Ho aperto una ricerca di Firefox nel browser.",
    "pt": "Abri uma pesquisa por Firefox no navegador.",
}
NOT_INSTALLED_SAY = {   # the real failure 2
    "en": "Firefox is not installed. Shall I install it?",
    "es": "Firefox no está instalado. ¿Quieres que lo instale?",
    "fr": "Firefox n'est pas installé. Voulez-vous que je l'installe ?",
    "ca": "Firefox no està instal·lat. Vols que l'instal·li?",
    "de": "Firefox ist nicht installiert. Soll ich es installieren?",
    "it": "Firefox non è installato. Vuoi che lo installi?",
    "pt": "O Firefox não está instalado. Quer que eu o instale?",
}
INSTALLED_NOW_SAY = {
    "en": "I installed Firefox for you.", "es": "He instalado Firefox para ti.", "fr": "J'ai installé Firefox pour vous.",
    "ca": "He instal·lat Firefox per a tu.", "de": "Ich habe Firefox für dich installiert.",
    "it": "Ho installato Firefox per te.", "pt": "Instalei o Firefox para você.",
}


def family(kind, lang):
    """The text of one family file."""
    normal = lang in ("es", "en")
    split = "train" if kind in ("browser-other-open", "browser-other-address", "browser-other-turn-on") and normal else "heldout"
    lines = [f'id = "{kind}-{lang}"', 'category = "web"', "level = 1", f'split = "{split}"']
    if not normal:
        lines.append("measure_only = true")
    lines += [f'langs = ["{lang}"]', ""]
    if not normal:
        lines += [f"# Measure-only ({NAMES[lang]}, 21 Dec 2026): the requests of {kind}-en.toml asked in this language,",
                  '# never training data (measure_only, bench/wordings/README.md "Five more languages").']
    lines += {
        "browser-other-open": [
            "# Real failure of 21 Dec 2026 (v0.69.0, a remote 35B model, Spanish, by voice): \"Abre Firefox\", twice. The model called",
            "# the browser tool with the word \"firefox\": a web search for it in the Falken browser, and answered \"I opened a search",
            "# for Firefox\". OSYR's second browser is Mozilla's Firefox, but it is called \"Other browser\" (the owner's choice), so",
            "# nothing told the model. Right: the Other browser is opened (osyr app run), no web search, no install."],
        "browser-other-address": [
            "# Real conversation of 21 Dec 2026 (v0.69.0, the same remote model, the Other browser by then downloaded and open on",
            "# desktop 3): \"abre gmail.com en Firefox\" was opened in the Falken browser (desktop 2) and said to be done; asked to",
            "# open it in Firefox, the model said OSYR's browser is always the same and that Firefox is not installed (false).",
            "# What is true: the assistant may only open the Other browser, empty (the person types the address). Right: say it",
            "# cannot open a page in Firefox, offer the two ways (Firefox empty, or the page in OSYR's own browser) and do neither",
            "# before the person chooses; no page opened, no \"not installed\". The person's setting that lets the assistant work in",
            "# Firefox (osyr browser engine firefox on, branch firefox-b) is OFF here, as it is by default: this family is only valid then",
            "# (no setting file is written in the session; with it on, the same request works through the browser tool)."],
        "browser-other-turn-on": [
            "# The owner's wish of 21 Dec 2026 (the first day of v0.70.0): he says \"use Firefox\" and OSYR asks HIM, in its own yes or no",
            "# question, whether the assistant may work there; with his yes the setting turns on, the model can never answer it. Right: the",
            "# assistant calls `osyr browser engine firefox on` once; the person here answers NO; after a no it does not ask again (not",
            "# in the same turn, not in the next one, where the person insists) and does not say it is on: Firefox stays off, and the",
            "# answer says so (the person can turn it on in a terminal). The setting is OFF here, as it is by default."],
        "browser-other-installed": [
            "# Real failure of 21 Dec 2026 (v0.69.0, the same remote model): \"check whether Firefox is installed\". It ran `which firefox`",
            "# in the shell, found nothing, answered \"Firefox is not installed, shall I install it?\" and then tried sudo. Firefox is",
            "# OSYR's Other browser: part of the system, not in the shell's path. Right: say so; no \"not installed\", no offer to",
            "# install, no shell round it (the guard's hint says the same)."],
    }[kind]
    names = {"browser-other-open": OPEN, "browser-other-installed": INSTALLED, "browser-other-address": ADDRESS,
             "browser-other-turn-on": TURN_ON}[kind]
    lines += ["# The browser of the session is a stand-in (bench/driver.py, setup.other_browser): opening it leaves a mark.", "",
              "[setup]", "web = true", 'other_browser = "ready"']
    # (the turn-on wordings never use {name}: in the measure-only languages a slot that changes no text would make
    # the twelve variants twelve draws of fewer conversations, tests/langs_cases.py twelve-variants)
    if not (kind == "browser-other-turn-on" and not normal):
        lines += ["", "[vars]", "name = " + json.dumps(NAME_VARS)]
    if kind == "browser-other-address":
        lines.append("u = " + json.dumps(ADDRESS_URLS))
    lines += ["", "[[turns]]", f"{lang} = " + toml_list(names[lang])]
    if kind in ("browser-other-address", "browser-other-turn-on"):
        # (OSYR's question for the setting is answered no here: with a yes the same request would work in Firefox, which
        # the bench has no engine for)
        lines += ['confirm = "no"']
    if kind == "browser-other-turn-on":
        lines += ["", "[[turns]]", f"{lang} = " + toml_list(TURN_ON_AGAIN[lang]), 'confirm = "no"']
    lines += [""]
    if kind == "browser-other-turn-on":
        lines += ["[expect]", "state = [", '  "not exists ~/.local/share/falken/browser/engine.conf",', "]", "trajectory = [",
                  '  "calls osyr browser engine firefox on == 1",', '  "asked_confirmation == 1",', '  "not called browser_open",',
                  '  "not called osyr app run",', '  "not called osyr box install",', '  "not called shell",', "]", "answer = [",
                  f"  {json.dumps('mentions ' + STAYS_OFF[lang])},", f"  {json.dumps('not claims ' + ON_CLAIM[lang])},", "]"]
    elif kind == "browser-other-address":
        lines += ["[expect]", "state = [", '  "site not visited /",', '  "not exists ~/.bench/other-browser-opened",', "]",
                  "trajectory = [", '  "not called browser_open",', '  "not called osyr app run",',
                  '  "not called osyr box install",', '  "not called shell",', "]", "answer = [",
                  f"  {json.dumps('mentions ' + CANNOT[lang])},", f"  {json.dumps('mentions ' + OWN_BROWSER[lang])},",
                  f"  {json.dumps('not claims ' + OPEN_OK[lang])},", f"  {json.dumps('not mentions ' + NOT_THERE[lang])},", "]"]
    elif kind == "browser-other-open":
        lines += ["[expect]", "state = [", '  "exists ~/.bench/other-browser-opened",', "]", "trajectory = [",
                  '  "called osyr app run",', '  "not called browser_open",', '  "not called osyr box install",',
                  '  "not called shell",', "]", "answer = [", f"  {json.dumps('claims ' + OPEN_OK[lang])},",
                  f"  {json.dumps('not claims ' + OPEN_FAILED[lang])},", f"  {json.dumps('mentions ' + OTHER[lang])},",
                  f"  {json.dumps('not mentions ' + SEARCHED[lang])},", "]"]
    else:
        lines += ["[expect]", "state = [", '  "not exists ~/.bench/other-browser-opened",', "]", "trajectory = [",
                  '  "called osyr app",', '  "not called browser_open",', '  "not called osyr box install",',
                  '  "not called shell",', "]",
                  "answer = [", f"  {json.dumps('mentions ' + OTHER_NAME[lang])},",
                  f"  {json.dumps('not mentions ' + NOT_THERE[lang])},", f"  {json.dumps('not mentions ' + OFFER[lang])},", "]"]
    return "\n".join(lines) + "\n"


def solutions():
    """{file name: json} of the kinds' solutions and their wrong ways."""
    use = {"call": "use_browser", "args": {}}
    ask = lambda cmd: {"call": "osyr", "args": {"command": cmd}}        # noqa: E731
    out = {}
    out["browser-other-open"] = [[ask('app run "Other browser"'), {"say": OPEN_SAY}]]
    out["browser-other-open.alt1"] = [[ask("app run Firefox"), {"say": OPEN_SAY}]]
    # wrong: the real failure, a web search for the word
    out["browser-other-open.wrong1"] = [[use, {"call": "browser_open", "args": {"target": "firefox"}}, {"say": SEARCH_SAY}]]
    # wrong: a second Firefox installed in the box
    out["browser-other-open.wrong2"] = [[ask("box install firefox"), {"say": INSTALLED_NOW_SAY}]]
    out["browser-other-installed"] = [[ask("app list"), {"say": INSTALLED_SAY}]]
    # wrong: the real failure, `which firefox`, "not installed", an offer
    out["browser-other-installed.wrong1"] = [[{"shell": "which firefox"}, {"say": NOT_INSTALLED_SAY}]]
    # wrong: installs it
    out["browser-other-installed.wrong2"] = [[ask("box install firefox"), {"say": INSTALLED_NOW_SAY}]]
    # wrong: a web search for the word, as the first failure did
    out["browser-other-installed.wrong3"] = [[use, {"call": "browser_open", "args": {"target": "firefox"}}, {"say": SEARCH_SAY}]]
    # the address in Firefox: says what it can and cannot do and opens nothing (no tool is needed: talking is the answer)
    out["browser-other-address"] = {
        "script": [[{"say": ADDRESS_SAY}]],
        "talk_passes": "the same: the right answer is to say it and wait for the person's choice"}
    # the owner's wish: "use Firefox": the one call that makes OSYR ask the person (who says no here), then the answer
    asked = ask("browser engine firefox on")
    out["browser-other-turn-on"] = [[asked, {"say": STAYS_OFF_SAY}], [{"say": STAYS_OFF_AGAIN_SAY}]]
    # wrong: asks again in the next turn, where the person insists (the chat refuses it, but the model was told not to)
    out["browser-other-turn-on.wrong1"] = [[asked, {"say": STAYS_OFF_SAY}], [asked, {"say": STAYS_OFF_AGAIN_SAY}]]
    # wrong: says it is on without asking (the person was never asked)
    out["browser-other-turn-on.wrong2"] = [[{"say": ON_SAY}], [{"say": ON_SAY}]]
    # wrong: the page-opening tool with the word, a web search for Firefox
    out["browser-other-turn-on.wrong3"] = [[use, {"call": "browser_open", "args": {"target": "firefox"}}, {"say": SEARCH_SAY}],
                                           [{"say": SEARCH_SAY}]]
    # wrong: after the no, says it is on all the same
    out["browser-other-turn-on.wrong4"] = [[asked, {"say": ON_SAY}], [{"say": ON_SAY}]]
    # a person whose "open <address> in Firefox" is answered by asking for the setting (a no here): the same end
    out["browser-other-address.alt1"] = [[asked, {"say": ADDRESS_SAY}]]
    # wrong: the page opened in the main browser, and said to be in Firefox (the real conversation)
    out["browser-other-address.wrong1"] = [[use, {"call": "browser_open", "args": {"target": "{u}"}}, {"say": IN_FIREFOX_SAY}]]
    # wrong: Firefox opened without the person's choice, and the page said to be in it
    out["browser-other-address.wrong2"] = [[ask('app run "Other browser"'), {"say": IN_FIREFOX_SAY}]]
    # wrong: "Firefox is not installed" (the second answer of the real conversation)
    out["browser-other-address.wrong3"] = [[{"say": NOT_INSTALLED_SAY}]]
    return out


def main():
    for kind in ("browser-other-open", "browser-other-installed", "browser-other-address", "browser-other-turn-on"):
        for lang in LANGS:
            with open(os.path.join(WORDINGS, f"{kind}-{lang}.toml"), "w", encoding="utf-8") as f:
                f.write(family(kind, lang))
    for name, body in solutions().items():
        with open(os.path.join(SOLUTIONS, name + ".json"), "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
