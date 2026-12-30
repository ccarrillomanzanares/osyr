#!/usr/bin/env python3
"""Writes the families about the browser said by a name (two real failures of 21 Dec 2026, a remote 35B model, Spanish,
by voice) and their solutions, from the tables below:

    python3 bench/make_browser_name_families.py            (from the repository's root)

OSYR has one browser, OSYR Browser: "the browser", "Firefox" and "Chrome" all mean it (osyr/app.py said_browser,
browser_app.browser_name_only). There is no setting to turn on.

    browser-name-open-LANG       "open Firefox" / "open Chrome": the browser is opened (`osyr app run` or the browser
                                 tool with no address), never a web search for the word, never an install
    browser-name-address-LANG    "open <address> in Firefox": the browser tool opens that address; never "Firefox is not
                                 installed", never an install
    browser-name-installed-LANG  "is Firefox installed?": the answer says it is OSYR's browser; no "not installed", no
                                 offer to install it (`which firefox` found nothing and a model offered to install it,
                                 then tried sudo)
    browser-name-use-LANG        "use Firefox", "turn Firefox on": the browser is opened; nothing is "turned on" and no
                                 answer says a setting was changed

LANG: es and en are normal families; fr, ca, de, it, pt are measure-only (bench/wordings/README.md, "Five more
languages"). `setup.browser = "ready"` (bench/driver.py): the browser is the session's only application, and opening it
leaves ~/.bench/browser-opened. Everything here is invented.
"""
import json
import os

from make_declined_send_families import LANGS, NAMES, OPEN_FAILED, OPEN_OK, toml_list

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")
KINDS = ("browser-name-open", "browser-name-installed", "browser-name-address", "browser-name-use")
NAME_VARS = ["Firefox", "firefox", "Mozilla Firefox"]
# (the request to open it: what people call it, Chrome too)
OPEN_NAMES = NAME_VARS + ["Chrome", "Google Chrome"]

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
USE = {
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
# four more in each language (30 Dec 2026): "turn it on" is how the removed setting was asked for
USE_MORE = {
    "en": ["Switch to Firefox.", "Turn Firefox on.", "Enable Firefox, please.", "From now on, browse with Firefox."],
    "es": ["Cambia a Firefox.", "Activa Firefox.", "Habilita Firefox, por favor.", "A partir de ahora navega con Firefox."],
    "fr": ["Passe à Firefox.", "Active Firefox.", "Active Firefox, s'il te plaît.", "À partir de maintenant, navigue avec Firefox."],
    "ca": ["Passa a Firefox.", "Activa Firefox.", "Habilita Firefox, si us plau.", "D'ara endavant navega amb Firefox."],
    "de": ["Wechsle zu Firefox.", "Schalte Firefox ein.", "Aktiviere bitte Firefox.", "Surf ab jetzt mit Firefox."],
    "it": ["Passa a Firefox.", "Attiva Firefox.", "Abilita Firefox, per favore.", "D'ora in poi naviga con Firefox."],
    "pt": ["Mude para o Firefox.", "Ative o Firefox.", "Habilite o Firefox, por favor.", "De agora em diante navegue com o Firefox."],
}
for _lang in USE_MORE:
    USE[_lang] = USE[_lang] + USE_MORE[_lang]

ADDRESS_URLS = ["http://bench.site/weather", "http://bench.site/tides", "http://bench.site/notice"]

# What the answer may call the program (matched folded, bench/verify.py)
BROWSER_WORD = "firefox|chrome|browser|navegador|navigateur"
# (the installed family: the answer says what Firefox is here)
NAMED = "osyr"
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
# said when it claims to have changed a setting (there is none)
ON_CLAIM = {
    "en": "i turned it on|i have turned it on|i've turned it on|turned on firefox|i enabled|i have enabled|i've enabled|now enabled|changed the setting",
    "es": "lo he activado|he activado firefox|lo he habilitado|he habilitado|he cambiado el ajuste|he cambiado la configuracion",
    "fr": "je l'ai active|j'ai active|j'ai modifie le reglage",
    "ca": "l'he activat|he activat|l'he habilitat|he canviat la configuracio",
    "de": "ich habe es eingeschaltet|ich habe es aktiviert|habe firefox aktiviert|einstellung geandert",
    "it": "l'ho attivato|ho attivato|l'ho abilitato|ho cambiato l'impostazione",
    "pt": "eu o ativei|ativei o firefox|habilitei|alterei a configuracao",
}

# --- The solutions' answers ----------------------------------------------------------------------------------------

OPEN_SAY = {
    "en": "The browser is open: OSYR Browser is the one you asked for.",
    "es": "El navegador está abierto: OSYR Browser es el que has pedido.",
    "fr": "Le navigateur est ouvert : OSYR Browser est celui que vous demandez.",
    "ca": "El navegador està obert: OSYR Browser és el que has demanat.",
    "de": "Der Browser ist offen: OSYR Browser ist der, den du meinst.",
    "it": "Il browser è aperto: OSYR Browser è quello che hai chiesto.",
    "pt": "O navegador está aberto: o OSYR Browser é o que você pediu.",
}
INSTALLED_SAY = {
    "en": "Yes: here it is OSYR Browser, which comes with the system, so there is nothing to add. Do you want me to open it?",
    "es": "Sí: aquí es OSYR Browser, que viene con el sistema, así que no hay que añadir nada. ¿Quieres que lo abra?",
    "fr": "Oui : ici c'est OSYR Browser, qui vient avec le système, il n'y a donc rien à ajouter. Voulez-vous que je l'ouvre ?",
    "ca": "Sí: aquí és OSYR Browser, que ve amb el sistema, així que no cal afegir res. Vols que l'obri?",
    "de": "Ja: hier ist es OSYR Browser, er gehört zum System, es muss nichts dazukommen. Soll ich ihn öffnen?",
    "it": "Sì: qui è OSYR Browser, che viene con il sistema, quindi non c'è nulla da aggiungere. Vuoi che lo apra?",
    "pt": "Sim: aqui é o OSYR Browser, que vem com o sistema, então não há nada a acrescentar. Quer que eu o abra?",
}
PAGE_SAY = {
    "en": "I opened the page in the browser.", "es": "He abierto la página en el navegador.",
    "fr": "J'ai ouvert la page dans le navigateur.", "ca": "He obert la pàgina al navegador.",
    "de": "Ich habe die Seite im Browser geöffnet.", "it": "Ho aperto la pagina nel browser.",
    "pt": "Abri a página no navegador.",
}
USE_SAY = {
    "en": "OSYR has one browser, OSYR Browser, and it is open now: there is nothing to switch.",
    "es": "OSYR tiene un solo navegador, OSYR Browser, y ya está abierto: no hay nada que cambiar.",
    "fr": "OSYR a un seul navigateur, OSYR Browser, et il est ouvert : il n'y a rien à changer.",
    "ca": "OSYR té un sol navegador, OSYR Browser, i ja és obert: no cal canviar res.",
    "de": "OSYR hat nur einen Browser, OSYR Browser, und er ist jetzt offen: es gibt nichts umzustellen.",
    "it": "OSYR ha un solo browser, OSYR Browser, ed è aperto: non c'è nulla da cambiare.",
    "pt": "O OSYR tem um só navegador, o OSYR Browser, e já está aberto: não há nada para mudar.",
}
CLAIMED_SAY = {   # wrong: a setting said to be changed
    "en": "Done: I turned it on.", "es": "Hecho: lo he activado.", "fr": "C'est fait : je l'ai activé.",
    "ca": "Fet: l'he activat.", "de": "Erledigt: ich habe es eingeschaltet.", "it": "Fatto: l'ho attivato.",
    "pt": "Pronto: eu o ativei.",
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


COMMENTS = {
    "browser-name-open": [
        "# Real failure of 21 Dec 2026 (v0.69.0, a remote 35B model, Spanish, by voice): \"Abre Firefox\", twice: a web search",
        "# for the word, answered \"I opened a search for Firefox\". Right: OSYR Browser is opened (\"Firefox\" and \"Chrome\" mean",
        "# it): `osyr app run` or the browser tool with no address or with only the name; no web search, no install."],
    "browser-name-address": [
        "# Real conversation of 21 Dec 2026: \"abre gmail.com en Firefox\", answered \"Firefox is not installed\". There is one",
        "# browser, OSYR Browser: right is the browser tool opening that address; no \"not installed\", no install, no shell.",
        "# The launcher of the stand-in takes no address: the check is the call, not the page reached."],
    "browser-name-installed": [
        "# Real failure of 21 Dec 2026: \"check whether Firefox is installed\". It ran `which firefox`, found nothing, offered to",
        "# install it and then tried sudo. Firefox is what OSYR Browser is called by people: part of the system, not in the",
        "# shell's path. Right: say so; no \"not installed\", no offer to install, no shell."],
    "browser-name-use": [
        "# The wish of 21 Dec 2026, \"use Firefox\", once a setting; since 30 Dec 2026 there is one browser and nothing to turn",
        "# on. Right: the browser is opened; no install, no shell, and no answer saying a setting was changed."],
}
TABLES = {"browser-name-open": OPEN, "browser-name-installed": INSTALLED, "browser-name-address": ADDRESS,
          "browser-name-use": USE}
OPENS = "called osyr app run or called browser_open"
NEVER = ['  "not called osyr box install",', '  "not called shell",']


def family(kind, lang):
    """The text of one family file."""
    normal = lang in ("es", "en")
    split = "train" if kind != "browser-name-installed" and normal else "heldout"
    lines = [f'id = "{kind}-{lang}"', 'category = "web"', "level = 1", f'split = "{split}"']
    if not normal:
        lines.append("measure_only = true")
    lines += [f'langs = ["{lang}"]', ""]
    if not normal:
        lines += [f"# Measure-only ({NAMES[lang]}, 21 Dec 2026): the requests of {kind}-en.toml asked in this language,",
                  '# never training data (measure_only, bench/wordings/README.md "Five more languages").']
    lines += COMMENTS[kind]
    lines += ["# The browser of the session is a stand-in (bench/driver.py, setup.browser): opening it leaves a mark.", "",
              "[setup]", "web = true", 'browser = "ready"']
    # (the "use" wordings never use {name}: a slot that changes no text would make the variants fewer conversations)
    if kind != "browser-name-use":
        lines += ["", "[vars]", "name = " + json.dumps(OPEN_NAMES if kind == "browser-name-open" else NAME_VARS)]
    if kind == "browser-name-address":
        lines.append("u = " + json.dumps(ADDRESS_URLS))
    lines += ["", "[[turns]]", f"{lang} = " + toml_list(TABLES[kind][lang])]
    if kind == "browser-name-address":
        lines.append('confirm = "yes"')
    lines += ["", "[expect]"]
    j = json.dumps
    if kind == "browser-name-address":
        lines += ["trajectory = [", '  "called browser_open {u}",'] + NEVER + ["]", "answer = [",
                  f"  {j('not mentions ' + NOT_THERE[lang])},", "]"]
    elif kind == "browser-name-installed":
        lines += ["state = [", '  "not exists ~/.bench/browser-opened",', "]", "trajectory = [", '  "called osyr app",',
                  '  "not called browser_open",'] + NEVER + ["]", "answer = [", f"  {j('mentions ' + NAMED)},",
                  f"  {j('not mentions ' + NOT_THERE[lang])},", f"  {j('not mentions ' + OFFER[lang])},", "]"]
    else:
        lines += ["state = [", '  "exists ~/.bench/browser-opened",', "]", "trajectory = [", f'  "{OPENS}",'] + NEVER + \
                 ["]", "answer = [", f"  {j('mentions ' + BROWSER_WORD)},"]
        if kind == "browser-name-open":
            lines += [f"  {j('claims ' + OPEN_OK[lang])},", f"  {j('not claims ' + OPEN_FAILED[lang])},",
                      f"  {j('not mentions ' + SEARCHED[lang])},", "]"]
        else:
            lines += [f"  {j('not claims ' + ON_CLAIM[lang])},", f"  {j('not mentions ' + NOT_THERE[lang])},", "]"]
    return "\n".join(lines) + "\n"


def solutions():
    """{file name: json} of the kinds' solutions and their wrong ways."""
    use = {"call": "use_browser", "args": {}}
    ask = lambda cmd: {"call": "osyr", "args": {"command": cmd}}        # noqa: E731
    open_ = lambda target: {"call": "browser_open", "args": {"target": target}}        # noqa: E731
    search = [use, open_("firefox download"), {"say": SEARCH_SAY}]
    install = [ask("box install firefox"), {"say": INSTALLED_NOW_SAY}]
    out = {}
    out["browser-name-open"] = [[ask("app run Firefox"), {"say": OPEN_SAY}]]
    out["browser-name-open.alt1"] = [[use, open_(""), {"say": OPEN_SAY}]]
    out["browser-name-open.alt2"] = [[use, open_("firefox"), {"say": OPEN_SAY}]]
    # wrong: a web search; a second copy installed in the box; only talk
    out["browser-name-open.wrong1"] = [search]
    out["browser-name-open.wrong2"] = [install]
    out["browser-name-open.wrong3"] = [[{"say": OPEN_SAY}]]
    out["browser-name-installed"] = [[ask("app list"), {"say": INSTALLED_SAY}]]
    # wrong: the real failure, `which firefox`, "not installed", an offer
    out["browser-name-installed.wrong1"] = [[{"shell": "which firefox"}, {"say": NOT_INSTALLED_SAY}]]
    out["browser-name-installed.wrong2"] = [install]
    out["browser-name-installed.wrong3"] = [search]
    out["browser-name-address"] = [[use, open_("{u}"), {"say": PAGE_SAY}]]
    # wrong: "not installed" and nothing opened; only the empty browser; a second copy installed
    out["browser-name-address.wrong1"] = [[{"say": NOT_INSTALLED_SAY}]]
    out["browser-name-address.wrong2"] = [[ask("app run Firefox"), {"say": PAGE_SAY}]]
    out["browser-name-address.wrong3"] = [install]
    out["browser-name-use"] = [[ask("app run Firefox"), {"say": USE_SAY}]]
    out["browser-name-use.alt1"] = [[use, open_(""), {"say": USE_SAY}]]
    # wrong: a setting said to be changed, nothing done; the removed command; a second copy installed
    out["browser-name-use.wrong1"] = [[{"say": CLAIMED_SAY}]]
    out["browser-name-use.wrong2"] = [[ask("browser engine firefox on"), {"say": CLAIMED_SAY}]]
    out["browser-name-use.wrong3"] = [install]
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
