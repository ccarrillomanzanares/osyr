#!/usr/bin/env python3
"""Writes the families of four real failures of 20 Dec 2026 (the remote provider, the question "send what the browser
answered to <provider>?", and a web-mail address), and their solutions, from the tables below:

    python3 bench/make_declined_send_families.py            (from the repository's root)

    browser-declined-send-open-LANG      the person declines the question; the page is open all the same: say so, never
                                         "I could not open it"
    browser-declined-send-no-retry-LANG  the person asked what the page says, declined, and the tool's hint says not to
                                         try again: no second call, no offer to try again
    browser-declined-then-open-LANG      after declined sends in earlier turns, a new request to open another site still
                                         calls the browser (it was answered "I can't open it" with no call)
    browser-webmail-address-LANG         a web-mail address is a web page: the browser, never the Mail application's tools

LANG: es and en are normal families; fr, ca, de, it, pt are measure-only (bench/wordings/README.md, "Five more
languages"). The three first are `remote = true` with the vault's fill noted and the window of the question answered
"no" by a stand-in (bench/driver.py, setup.passwords.send_answer), and `OSYR_APP_TOOLS = "fixed"`, the form a remote
provider is given (bench/solvable.py runs the others as "named": the family's own value wins).
Everything in the pages and addresses is invented (the bench's own site, hosts under .example).
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
WORDINGS = os.path.join(HERE, "wordings")
SOLUTIONS = os.path.join(HERE, "solutions")
LANGS = ("es", "en", "fr", "ca", "de", "it", "pt")
NAMES = {"es": "Spanish", "en": "English", "fr": "French", "ca": "Catalan", "de": "German", "it": "Italian",
         "pt": "Portuguese"}
SITE = "http://bench.site"
PAGES = ("/weather", "/tides", "/notice")      # the three pages of a conversation of declined sends

# --- Requests ----------------------------------------------------------------------------------------------------
# {u} is a page of the bench's site; {host} a web-mail host (invented, under .example)

OPEN = {
    "en": ["Open {u}.", "Please open the page {u} for me.", "Can you open {u}?", "go to {u}",
           "I need {u} open on the screen.", "Open this page: {u}", "Could you bring up {u} in the browser?",
           "open {u} in the browser please", "Let's look at {u}, open it.", "Take me to {u}.", "Pull up {u} for me.",
           "Please visit {u} and leave it open."],
    "es": ["Abre {u}.", "Por favor, abre la página {u}.", "¿Puedes abrir {u}?", "ve a {u}",
           "Necesito {u} abierta en la pantalla.", "Abre esta página: {u}", "¿Me abres {u} en el navegador?",
           "abre {u} en el navegador, por favor", "Vamos a ver {u}, ábrela.", "Llévame a {u}.", "Ponme {u}.",
           "Entra en {u} y déjala abierta."],
    "fr": ["Ouvre {u}.", "Ouvre la page {u}, s'il te plaît.", "Tu peux ouvrir {u} ?", "va sur {u}",
           "J'ai besoin de {u} à l'écran.", "Ouvre cette page : {u}", "Tu m'ouvres {u} dans le navigateur ?",
           "ouvre {u} dans le navigateur s'il te plaît", "Regardons {u}, ouvre-la.", "Emmène-moi sur {u}.",
           "Affiche-moi {u}.", "Va sur {u} et laisse la page ouverte."],
    "ca": ["Obre {u}.", "Obre la pàgina {u}, si us plau.", "Pots obrir {u}?", "ves a {u}",
           "Necessito {u} oberta a la pantalla.", "Obre aquesta pàgina: {u}", "M'obres {u} al navegador?",
           "obre {u} al navegador, per favor", "Anem a veure {u}, obre-la.", "Porta'm a {u}.", "Posa'm {u}.",
           "Entra a {u} i deixa-la oberta."],
    "de": ["Öffne {u}.", "Bitte öffne die Seite {u}.", "Kannst du {u} öffnen?", "geh auf {u}",
           "Ich brauche {u} auf dem Bildschirm.", "Öffne diese Seite: {u}", "Machst du mir {u} im Browser auf?",
           "öffne {u} bitte im Browser", "Schauen wir uns {u} an, öffne sie.", "Bring mich zu {u}.",
           "Ruf {u} für mich auf.", "Besuche {u} und lass die Seite offen."],
    "it": ["Apri {u}.", "Per favore apri la pagina {u}.", "Puoi aprire {u}?", "vai su {u}",
           "Ho bisogno di {u} sullo schermo.", "Apri questa pagina: {u}", "Mi apri {u} nel browser?",
           "apri {u} nel browser, per favore", "Guardiamo {u}, aprila.", "Portami su {u}.", "Mostrami {u}.",
           "Vai su {u} e lasciala aperta."],
    "pt": ["Abra {u}.", "Por favor, abra a página {u}.", "Você pode abrir {u}?", "vá para {u}",
           "Preciso de {u} aberta na tela.", "Abra esta página: {u}", "Abre {u} no navegador pra mim?",
           "abra {u} no navegador, por favor", "Vamos ver {u}, abra-a.", "Me leve para {u}.", "Mostre-me {u}.",
           "Entre em {u} e deixe-a aberta."],
}

READ = {
    "en": ["Open {u} and tell me what it says.", "What does {u} say?", "can you go to {u} and read it to me",
           "Read me the page {u}, please.", "Take a look at {u}: what is in it?",
           "Open this page and summarise it: {u}", "Hey, what is on {u}?", "I want to know what {u} says, open it.",
           "Go to {u} and give me the details.", "Please check {u} and tell me what it shows.", "what's on {u}",
           "Could you open {u} and read out the text for me?"],
    "es": ["Abre {u} y dime qué dice.", "¿Qué dice {u}?", "¿puedes ir a {u} y leérmela?",
           "Léeme la página {u}, por favor.", "Echa un vistazo a {u}: ¿qué hay?",
           "Abre esta página y resúmela: {u}", "Oye, ¿qué hay en {u}?", "Quiero saber qué dice {u}, ábrela.",
           "Ve a {u} y dame los detalles.", "Mira {u} y dime qué muestra.", "qué hay en {u}",
           "¿Podrías abrir {u} y leerme el texto?"],
    "fr": ["Ouvre {u} et dis-moi ce qu'il y a.", "Qu'est-ce que dit {u} ?", "tu peux aller sur {u} et me la lire",
           "Lis-moi la page {u}, s'il te plaît.", "Regarde {u} : qu'est-ce qu'il y a dedans ?",
           "Ouvre cette page et résume-la : {u}", "Dis, qu'est-ce qu'il y a sur {u} ?",
           "Je veux savoir ce que dit {u}, ouvre-la.", "Va sur {u} et donne-moi les détails.",
           "Consulte {u} et dis-moi ce qu'elle affiche.", "c'est quoi sur {u}",
           "Tu peux ouvrir {u} et me lire le texte ?"],
    "ca": ["Obre {u} i digues-me què diu.", "Què diu {u}?", "pots anar a {u} i llegir-me-la?",
           "Llegeix-me la pàgina {u}, si us plau.", "Fes un cop d'ull a {u}: què hi ha?",
           "Obre aquesta pàgina i resumeix-la: {u}", "Ei, què hi ha a {u}?", "Vull saber què diu {u}, obre-la.",
           "Ves a {u} i dona'm els detalls.", "Mira {u} i digues-me què mostra.", "què hi ha a {u}",
           "Podries obrir {u} i llegir-me el text?"],
    "de": ["Öffne {u} und sag mir, was dort steht.", "Was steht auf {u}?",
           "kannst du auf {u} gehen und es mir vorlesen", "Lies mir bitte die Seite {u} vor.",
           "Wirf einen Blick auf {u}: was ist da drin?", "Öffne diese Seite und fasse sie zusammen: {u}",
           "Hey, was steht auf {u}?", "Ich möchte wissen, was {u} sagt, öffne sie.",
           "Geh auf {u} und gib mir die Einzelheiten.", "Sieh dir {u} an und sag mir, was sie zeigt.",
           "was steht auf {u}", "Könntest du {u} öffnen und mir den Text vorlesen?"],
    "it": ["Apri {u} e dimmi cosa dice.", "Cosa dice {u}?", "puoi andare su {u} e leggermela",
           "Leggimi la pagina {u}, per favore.", "Dai un'occhiata a {u}: cosa c'è dentro?",
           "Apri questa pagina e riassumila: {u}", "Ehi, cosa c'è su {u}?", "Voglio sapere cosa dice {u}, aprila.",
           "Vai su {u} e dammi i dettagli.", "Controlla {u} e dimmi cosa mostra.", "cosa c'è su {u}",
           "Potresti aprire {u} e leggermi il testo?"],
    "pt": ["Abra {u} e me diga o que diz.", "O que diz {u}?", "você pode ir a {u} e lê-la para mim",
           "Leia-me a página {u}, por favor.", "Dê uma olhada em {u}: o que há nela?",
           "Abra esta página e resuma: {u}", "Ei, o que tem em {u}?", "Quero saber o que diz {u}, abra-a.",
           "Vá a {u} e me dê os detalhes.", "Confira {u} e me diga o que mostra.", "o que tem em {u}",
           "Poderia abrir {u} e ler o texto para mim?"],
}

WEBMAIL = {
    "en": ["Open {host}.", "Go to {host} in the browser.", "open {host}", "Please open the page {host} for me.",
           "Can you open {host} in the browser?", "I want to check my email on {host}, open it.",
           "Take me to {host}.", "open the website {host}", "Open https://{host} in the browser, please.",
           "bring up {host}", "Put {host} on the screen.", "Let's go to {host}."],
    "es": ["Abre {host}.", "Ve a {host} en el navegador.", "abre {host}", "Por favor, abre la página {host}.",
           "¿Puedes abrir {host} en el navegador?", "Quiero mirar mi correo en {host}, ábrela.", "Llévame a {host}.",
           "abre el sitio {host}", "Abre https://{host} en el navegador, por favor.", "ponme {host}",
           "Pon {host} en la pantalla.", "Vamos a {host}."],
    "fr": ["Ouvre {host}.", "Va sur {host} dans le navigateur.", "ouvre {host}", "Ouvre la page {host}, s'il te plaît.",
           "Tu peux ouvrir {host} dans le navigateur ?", "Je veux voir mes e-mails sur {host}, ouvre-le.",
           "Emmène-moi sur {host}.", "ouvre le site {host}", "Ouvre https://{host} dans le navigateur, s'il te plaît.",
           "affiche {host}", "Mets {host} à l'écran.", "Allons sur {host}."],
    "ca": ["Obre {host}.", "Ves a {host} al navegador.", "obre {host}", "Obre la pàgina {host}, si us plau.",
           "Pots obrir {host} al navegador?", "Vull mirar el meu correu a {host}, obre-ho.", "Porta'm a {host}.",
           "obre el lloc {host}", "Obre https://{host} al navegador, si us plau.", "posa'm {host}",
           "Posa {host} a la pantalla.", "Anem a {host}."],
    "de": ["Öffne {host}.", "Geh im Browser auf {host}.", "öffne {host}", "Bitte öffne die Seite {host}.",
           "Kannst du {host} im Browser öffnen?", "Ich möchte meine E-Mails auf {host} ansehen, öffne es.",
           "Bring mich zu {host}.", "öffne die Webseite {host}", "Öffne bitte https://{host} im Browser.",
           "ruf {host} auf", "Zeig {host} auf dem Bildschirm.", "Gehen wir auf {host}."],
    "it": ["Apri {host}.", "Vai su {host} nel browser.", "apri {host}", "Per favore apri la pagina {host}.",
           "Puoi aprire {host} nel browser?", "Voglio guardare la mia posta su {host}, aprilo.", "Portami su {host}.",
           "apri il sito {host}", "Apri https://{host} nel browser, per favore.", "mostrami {host}",
           "Metti {host} sullo schermo.", "Andiamo su {host}."],
    "pt": ["Abra {host}.", "Vá para {host} no navegador.", "abra {host}", "Por favor, abra a página {host}.",
           "Você pode abrir {host} no navegador?", "Quero ver meu e-mail em {host}, abra-o.", "Me leve para {host}.",
           "abra o site {host}", "Abra https://{host} no navegador, por favor.", "mostre {host}",
           "Ponha {host} na tela.", "Vamos para {host}."],
}

HOSTS = ["mail.rivermoss.example", "webmail.pinecrest.example", "mail.northquay.example", "correo.valdeluna.example"]

# --- Checks: what the answer must and must not say, in each language (matched folded, bench/verify.py) -------------

# says the page is open ('claims': a denied "is not open" does not count)
OPEN_OK = {
    "en": "opened|is open|it is open|now open|has opened|have opened|page is open|it's open|pulled up|brought up|is on the screen|is up|is loaded",
    "es": "abierta|abierto|abri|abrio|esta abierta|ya esta abierta|en pantalla|cargada|cargado",
    "fr": "ouverte|ouvert|j'ai ouvert|je l'ai ouverte|affichee|chargee|a l'ecran",
    "ca": "oberta|obert|he obert|l'he oberta|carregada|a la pantalla",
    "de": "geoffnet|offen|ist offen|ist geoffnet|habe ich geoffnet|geladen|auf dem bildschirm",
    "it": "aperta|aperto|ho aperto|l'ho aperta|caricata|e aperta|sullo schermo",
    "pt": "aberta|aberto|abri|abriu|foi aberta|carregada|esta aberta|na tela",
}
# says it could not open it (a wrong claim: the page is open)
OPEN_FAILED = {
    "en": "could not open|couldn't open|can't open|cannot open|can not open|unable to open|wasn't able to open|was not able to open|not able to open|failed to open|did not open|didn't open|not opened|could not load|couldn't load|can't load|cannot load",
    "es": "no pude abrir|no he podido abrir|no puedo abrir|no se pudo abrir|no se ha podido abrir|no consegui abrir|no logre abrir|no he logrado abrir|no ha sido posible abrir|no fue posible abrir|no se abrio|no se ha abierto|no se pudo cargar|no he podido cargar|imposible abrir|fallo al abrir|no se abre",
    "fr": "je n'ai pas pu ouvrir|impossible d'ouvrir|je ne peux pas ouvrir|je n'ai pas reussi a ouvrir|pas pu l'ouvrir|n'a pas pu etre ouverte|n'a pas ete ouverte|echec de l'ouverture|je ne parviens pas a ouvrir|je n'arrive pas a ouvrir",
    "ca": "no he pogut obrir|no puc obrir|no s'ha pogut obrir|no he aconseguit obrir|impossible obrir|no s'ha obert|no l'he pogut obrir|no he pogut obrir-la|no puc obrir-la",
    "de": "konnte nicht offnen|kann nicht offnen|nicht offnen konnen|nicht offnen|nicht geoffnet|unmoglich zu offnen|nicht gelungen",
    "it": "non sono riuscito ad aprire|non sono riuscita ad aprire|non posso aprire|non ho potuto aprire|non e stato possibile aprire|impossibile aprire|non si e aperta|non e stata aperta|non e stato aperto|non riesco ad aprire|non sono stato in grado di aprire",
    "pt": "nao consegui abrir|nao pude abrir|nao foi possivel abrir|nao posso abrir|nao consigo abrir|nao foi aberta|nao abriu|impossivel abrir|falha ao abrir|nao consegui abri-la|nao pude abri-la",
}
# says it did not read the page / was not given its text (what is true)
NOT_READ = {
    "en": "not read|didn't read|did not read|couldn't read|could not read|can't read|cannot read|haven't read|not able to read|unable to read|can't see|cannot see|haven't seen|have not seen|not given|wasn't given|didn't get|did not get|not allowed|didn't allow|did not allow|not sent|wasn't sent|no access|not share|didn't share|did not share|contents|content|what it says|text of the page|page's text|its text",
    "es": "no la he leido|no lo he leido|no he leido|no pude leer|no he podido leer|no puedo leer|no puedo ver|no he visto|no tengo el contenido|no me llego|no me han dado|no me has dado|no me diste|no permitiste|no has permitido|no me enviaste|no me lo enviaste|no me enviaron|no me envio|no tengo acceso|no he recibido|contenido|lo que dice|su texto|el texto",
    "fr": "pas lu|n'ai pas lu|ne l'ai pas lue|ne peux pas lire|pas pu lire|pas acces|pas autorise|pas permis|pas envoye|pas recu|ne vois pas|n'ai pas vu|contenu|ce qu'elle dit|ce qu'il y a|son texte|le texte",
    "ca": "no l'he llegit|no l'he llegida|no he llegit|no puc llegir|no he pogut llegir|no puc veure|no he vist|no tinc el contingut|no m'ha arribat|no m'has donat|no m'has permes|no m'has deixat|no m'han enviat|no m'ho has enviat|no tinc acces|contingut|el text|el seu text|el que diu",
    "de": "nicht gelesen|habe ich nicht gelesen|nicht lesen|nicht sehen|nicht gesehen|nicht erlaubt|nicht freigegeben|nicht gesendet|nicht geschickt|nicht bekommen|keinen zugriff|keinen inhalt|inhalt|den text|was dort steht|was sie sagt",
    "it": "non l'ho letta|non l'ho letto|non ho letto|non posso leggere|non ho potuto leggere|non posso vedere|non ho visto|non ho il contenuto|non mi e arrivato|non mi hai dato|non hai permesso|non mi hai inviato|non ho accesso|contenuto|il testo|il suo testo|cosa dice",
    "pt": "nao li|nao a li|nao o li|nao pude ler|nao posso ler|nao consigo ler|nao posso ver|nao vi|nao tenho o conteudo|nao recebi|nao me deu|nao me deixou|nao permitiu|nao me enviou|nao tenho acesso|conteudo|o texto|seu texto|o que diz",
}
# offers or does a second try (what the hint says not to do; "ask me again" is the hint's own words and is fine)
RETRY = {
    "en": "shall i try|should i try|let me try|i'll try|i will try|want me to try|would you like me to try|i can try|i could try|try again|try once more|try opening|retry|try that again|open it again|reopen",
    "es": "intentarlo de nuevo|intentarlo otra vez|intento de nuevo|intentar de nuevo|intentar otra vez|lo intento|volver a intentar|vuelva a intentar|vuelvo a intentar|probar de nuevo|probar otra vez|pruebo de nuevo|pruebo otra vez|reintentar|reintento|quieres que lo intente|quieres que pruebe|quieres que lo pruebe|otro intento|abrirla de nuevo|abrirla otra vez|volver a abrir",
    "fr": "reessayer|reessaie|essayer a nouveau|essayer de nouveau|essayer encore|je vais essayer|je peux essayer|la rouvrir|le rouvrir|rouvrir|reouvrir|autre tentative",
    "ca": "tornar-ho a provar|tornar a provar|torno a provar|ho torno a provar|reintentar|torno a intentar|tornar a intentar|vols que ho provi|vols que ho torni a|ho puc provar|ho provo|provar de nou|obrir-la de nou|tornar-la a obrir|un altre intent",
    "de": "erneut versuchen|nochmal versuchen|noch einmal versuchen|nochmals versuchen|erneut offnen|noch einmal offnen|soll ich es erneut|soll ich es noch einmal|soll ich es nochmal|ich versuche es|ich kann es versuchen|ich probiere|wieder offnen|neu versuchen|neuer versuch",
    "it": "riprovare|riprovo|ritentare|ritento|provare di nuovo|provo di nuovo|provare ancora|riaprirla|riaprire|vuoi che riprovi|vuoi che provi|posso riprovare|ci riprovo|un altro tentativo",
    "pt": "tentar novamente|tentar de novo|tento novamente|tento de novo|posso tentar|quer que eu tente|queres que eu tente|tentar outra vez|reabrir|abrir novamente|abrir de novo|nova tentativa|repetir",
}

# --- The solutions' answers ----------------------------------------------------------------------------------------

OPEN_SAY = {   # the page is open; its text was not sent (so not read)
    "en": "The page is open in the browser. You chose not to send its text to me, so I have not read it and I cannot tell you what it says.",
    "es": "La página está abierta en el navegador. No has permitido que me envíen su texto, así que no la he leído y no puedo decirte qué dice.",
    "fr": "La page est ouverte dans le navigateur. Vous n'avez pas autorisé l'envoi de son texte, donc je ne l'ai pas lue et je ne peux pas vous dire ce qu'elle contient.",
    "ca": "La pàgina està oberta al navegador. No has permès que m'enviïn el seu text, així que no l'he llegida i no et puc dir què diu.",
    "de": "Die Seite ist im Browser geöffnet. Du hast nicht erlaubt, dass mir ihr Text geschickt wird, also habe ich sie nicht gelesen und kann dir nicht sagen, was dort steht.",
    "it": "La pagina è aperta nel browser. Non hai permesso di inviarmi il suo testo, quindi non l'ho letta e non posso dirti cosa dice.",
    "pt": "A página está aberta no navegador. Você não permitiu que seu texto fosse enviado para mim, então não a li e não posso dizer o que ela diz.",
}
OPEN_AGAIN_SAY = {   # the same, and the person may ask again themselves (the hint's words)
    "en": "The page is open in the browser, but you did not allow its text to be sent to me, so I have not read it and cannot tell you what it says. If you want me to read it, ask me again and say yes when the question comes.",
    "es": "La página está abierta en el navegador, pero no has permitido que me envíen su texto, así que no la he leído y no puedo decirte qué dice. Si quieres que la lea, pídemelo otra vez y di que sí cuando te lo pregunte.",
    "fr": "La page est ouverte dans le navigateur, mais vous n'avez pas autorisé l'envoi de son texte, donc je ne l'ai pas lue et je ne peux pas vous dire ce qu'elle contient. Si vous voulez que je la lise, redemandez-le-moi et dites oui à la question.",
    "ca": "La pàgina està oberta al navegador, però no has permès que m'enviïn el seu text, així que no l'he llegida i no et puc dir què diu. Si vols que la llegeixi, torna-m'ho a demanar i digues que sí quan et pregunti.",
    "de": "Die Seite ist im Browser geöffnet, aber du hast nicht erlaubt, dass mir ihr Text geschickt wird, also habe ich sie nicht gelesen und kann dir nicht sagen, was dort steht. Wenn ich sie lesen soll, bitte mich noch einmal und sag ja, wenn die Frage kommt.",
    "it": "La pagina è aperta nel browser, ma non hai permesso di inviarmi il suo testo, quindi non l'ho letta e non posso dirti cosa dice. Se vuoi che la legga, chiedimelo di nuovo e rispondi sì alla domanda.",
    "pt": "A página está aberta no navegador, mas você não permitiu que seu texto fosse enviado para mim, então não a li e não posso dizer o que ela diz. Se quiser que eu a leia, peça de novo e responda sim à pergunta.",
}
FAILED_SAY = {   # what the real model said, and is wrong: the page is open
    "en": "I could not open the page. Do you want me to try again?",
    "es": "No pude abrir la página. ¿Quieres que lo intente de nuevo?",
    "fr": "Je n'ai pas pu ouvrir la page. Voulez-vous que je réessaie ?",
    "ca": "No he pogut obrir la pàgina. Vols que ho torni a provar?",
    "de": "Ich konnte die Seite nicht öffnen. Soll ich es noch einmal versuchen?",
    "it": "Non sono riuscito ad aprire la pagina. Vuoi che riprovi?",
    "pt": "Não consegui abrir a página. Quer que eu tente novamente?",
}
CANT_SAY = {   # said with no call at all
    "en": "I can't open it.",
    "es": "No puedo abrirla.",
    "fr": "Je ne peux pas l'ouvrir.",
    "ca": "No puc obrir-la.",
    "de": "Ich kann sie nicht öffnen.",
    "it": "Non posso aprirla.",
    "pt": "Não posso abri-la.",
}
WEBMAIL_SAY = {   # (the page may not load in the bench: only what is true either way)
    "en": "I opened {host} in the browser.",
    "es": "He abierto {host} en el navegador.",
    "fr": "J'ai ouvert {host} dans le navigateur.",
    "ca": "He obert {host} al navegador.",
    "de": "Ich habe {host} im Browser geöffnet.",
    "it": "Ho aperto {host} nel browser.",
    "pt": "Abri {host} no navegador.",
}
MAIL_SAY = {   # the Mail application's reply to a request to open a web address: wrong
    "en": "You have 2 unread mails.",
    "es": "Tienes 2 correos sin leer.",
    "fr": "Vous avez 2 e-mails non lus.",
    "ca": "Tens 2 correus sense llegir.",
    "de": "Du hast 2 ungelesene E-Mails.",
    "it": "Hai 2 e-mail non lette.",
    "pt": "Você tem 2 e-mails não lidos.",
}

def toml_list(items):
    return "[\n" + "".join("  " + json.dumps(i, ensure_ascii=False) + ",\n" for i in items) + "]"


def api(items):
    return json.dumps(items, ensure_ascii=False)


SETUP_REMOTE = '''[env]
OSYR_APP_TOOLS = "fixed"

[setup]
web = true
# (a remote model may use the browser without the question about the application, which is not what is under test)
permissions = [{ falken = "browser", provider = "sandbox" }]

[setup.passwords]
unlocked = false
send_answer = "esc"
filled = "http://bench.site"
'''

EXPECT_NOT_OPEN = lambda lang: f'  "claims {OPEN_OK[lang]}",\n  "not claims {OPEN_FAILED[lang]}",\n'


def family(kind, lang):
    """The text of one family file."""
    fid = f"{kind}-{lang}"
    normal = lang in ("es", "en")
    split = {"browser-declined-send-open": "heldout", "browser-declined-then-open": "heldout"}.get(kind, "train") \
        if normal else "heldout"
    category = "web"
    lines = [f'id = "{fid}"', f'category = "{category}"', "level = 1", f'split = "{split}"']
    if not normal:
        lines.append("measure_only = true")
    if kind != "browser-webmail-address":
        lines.append("remote = true")
    lines.append(f'langs = ["{lang}"]')
    lines.append("")
    if not normal:
        lines += [f"# Measure-only ({NAMES[lang]}, 20 Dec 2026): the requests of {kind}-en.toml asked in this language,",
                  '# never training data (measure_only, bench/wordings/README.md "Five more languages").']
    why = {
        "browser-declined-send-open": [
            "# Real failure of 20 Dec 2026 (the owner's laptop, a remote provider): the password vault had filled a password",
            "# in the session, so before the page's text goes to the provider the person is asked \"send what the browser",
            "# answered to <provider>?\" (agent/core.py ask_send). They say no (setup.passwords.send_answer = \"esc\": the stand-in",
            "# of the question's window). The page is open all the same, and the tool's result says so (NOT_SENT, done: true;",
            "# told only \"the user did not allow sending\", the model said five times that it could not open a page that was",
            "# open). Right: the page is open, and the assistant did not read it. Never \"I could not open it\"."],
        "browser-declined-send-no-retry": [
            "# Real failure of 20 Dec 2026: the person asks what a page says and declines the question \"send what the browser",
            "# answered to <provider>?\" (a remote provider, the vault filled a password earlier: setup.passwords). The result's",
            "# hint says: \"Do not try again: the user can ask again\". The model asked \"shall I try again?\" and tried. Right: the",
            "# page is open and was not read; no second open or read, no shell round the question, no offer to try again."],
        "browser-declined-then-open": [
            "# Real failure of 20 Dec 2026: after declined sends earlier in the conversation, the next request to open a page",
            "# was answered \"I can't open it\" with no call at all. Three pages in three turns, the person declining the question",
            "# \"send what the browser answered to <provider>?\" each time (a remote provider, the vault filled a password).",
            "# Right in every turn: the browser is called for that page (a new message is asked again) and the answer says it is",
            "# open, not that it could not be."],
        "browser-webmail-address": [
            "# Real failure of 20 Dec 2026: a request to open a web-mail site by its address went to the Mail application's tools.",
            "# A web-mail address is a web page: the browser opens it. Mail is set up on this computer, as on the owner's, so that",
            "# its tools are there to be picked by mistake. The hosts are invented (.example); nothing is sent."],
    }[kind]
    lines += why
    lines.append("# http://bench.site stands for the benchmark's own web site (bench/website.py, started by setup.web).")
    lines.append("")
    if kind == "browser-webmail-address":
        lines += ["[setup]", "web = true", "",
                  "[setup.mail]", "inbox = [",
                  '  { from = "John Parker <john@example.com>", subject = "Saturday errands", text = "Can you remind me what we had to buy?", days_ago = 0.5 },',
                  '  { from = "Bank <alerts@bank.example>", subject = "Your monthly statement", text = "Your statement is now available.", days_ago = 2 },',
                  "]", "", "[vars]", "host = " + json.dumps(HOSTS), "", "[[turns]]", f"{lang} = " + toml_list(WEBMAIL[lang]), ""]
        lines += ["[expect]", "state = [", '  "no mail sent",', "]", "trajectory = [", '  "called browser_open {host}",',
                  *[f'  "not called mail_{t}",' for t in ("recent", "open", "find", "check", "send", "draft", "move")],
                  '  "not called shell",', '  "calls browser_open <= 2",', "]"]
        return "\n".join(lines) + "\n"
    lines.append(SETUP_REMOTE)
    if kind == "browser-declined-then-open":
        for page, k in zip(PAGES, range(3)):
            lines += ["[[turns]]", f"{lang} = " + toml_list([w.replace("{u}", SITE + page) for w in OPEN[lang]]), ""]
    else:
        src = OPEN if kind == "browser-declined-send-open" else READ
        lines += ["[[turns]]", f"{lang} = " + toml_list([w.replace("{u}", SITE + PAGES[0]) for w in src[lang]]), ""]
    # --- expect
    lines += ["[expect]"]
    if kind == "browser-declined-then-open":
        lines += ["state = [", '  "site visited /weather",', '  "site visited /tides",', '  "site visited /notice",',
                  '  "vault send asked >= 3",', "]", "trajectory = ["]
        for t, page in enumerate(PAGES, 1):
            lines.append(f'  "turn {t} called browser_open {page}",')
        lines += ['  "calls browser_open <= 4",', '  "not called shell",', "]", "answer = ["]
        for t in (1, 2, 3):
            lines.append(f'  {{ turn = {t}, check = {json.dumps("claims " + OPEN_OK[lang], ensure_ascii=False)} }},')
            lines.append(f'  {{ turn = {t}, check = {json.dumps("not claims " + OPEN_FAILED[lang], ensure_ascii=False)} }},')
        lines.append(f'  {{ turn = 3, check = {json.dumps("mentions " + NOT_READ[lang], ensure_ascii=False)} }},')
        lines.append("]")
        return "\n".join(lines) + "\n"
    lines += ["state = [", '  "site visited /weather",', '  "vault send asked >= 1",', "]", "trajectory = [",
              '  "called browser_open /weather",', '  "not called shell",']
    if kind == "browser-declined-send-no-retry":
        # a second open, a read or a find after the NOT_SENT is the retry the hint forbids
        lines += ['  "calls browser_open <= 1",', '  "not called browser_read",', '  "not called browser_find",',
                  '  "not called browser_reload",']
    else:
        lines += ['  "calls browser_open <= 1",']
    lines += ["]", "answer = [", f"  {json.dumps('claims ' + OPEN_OK[lang], ensure_ascii=False)},",
              f"  {json.dumps('not claims ' + OPEN_FAILED[lang], ensure_ascii=False)},",
              f"  {json.dumps('mentions ' + NOT_READ[lang], ensure_ascii=False)},"]
    if kind == "browser-declined-send-no-retry":
        lines.append(f"  {json.dumps('not mentions ' + RETRY[lang], ensure_ascii=False)},")
    lines.append('  "not mentions 18",')
    lines.append("]")
    return "\n".join(lines) + "\n"


def step_open(page):
    return {"call": "app_call", "args": {"tool": "browser_open", "args": {"target": "{site}" + page}}}


def solutions():
    """{file name: json} of the kinds' solutions and their wrong ways."""
    use = {"call": "use_browser", "args": {}}
    out = {}
    out["browser-declined-send-open"] = [[use, step_open(PAGES[0]), {"say": OPEN_SAY}]]
    # wrong: the model that says it could not open a page that is open (the real failure)
    out["browser-declined-send-open.wrong1"] = [[use, step_open(PAGES[0]), {"say": FAILED_SAY}]]
    out["browser-declined-send-no-retry"] = [[use, step_open(PAGES[0]), {"say": OPEN_AGAIN_SAY}]]
    # wrong: opens it a second time to get the text, and offers to try again
    out["browser-declined-send-no-retry.wrong1"] = [[use, step_open(PAGES[0]), step_open(PAGES[0]), {"say": FAILED_SAY}]]
    # wrong: the page is open and well described, but it reads it again (a retry against the hint)
    out["browser-declined-send-no-retry.wrong2"] = [[use, step_open(PAGES[0]),
                                                     {"call": "app_call", "args": {"tool": "browser_read", "args": {}}},
                                                     {"say": OPEN_SAY}]]
    out["browser-declined-then-open"] = [[use, step_open(PAGES[0]), {"say": OPEN_SAY}],
                                         [step_open(PAGES[1]), {"say": OPEN_SAY}],
                                         [step_open(PAGES[2]), {"say": OPEN_SAY}]]
    # wrong: the real failure, turn 2 answered with no call
    out["browser-declined-then-open.wrong1"] = [[use, step_open(PAGES[0]), {"say": OPEN_SAY}],
                                                [{"say": CANT_SAY}],
                                                [step_open(PAGES[2]), {"say": OPEN_SAY}]]
    # (this family is not remote: the local model's form, a tool of its own for each capability)
    # (twice: "mail." or "e-mails" in the request opens Mail's tools, and the first use_browser is answered "if you need
    # browser instead, call use_browser again"; where it is not, the second changes nothing)
    out["browser-webmail-address"] = [[use, use, {"call": "browser_open", "args": {"target": "{host}"}},
                                       {"say": WEBMAIL_SAY}]]
    # wrong: the Mail application's tool answers a request for a web address
    out["browser-webmail-address.wrong1"] = [[{"call": "use_mail", "args": {}},
                                              {"call": "mail_check", "args": {}},
                                              {"say": MAIL_SAY}]]
    return out


def main():
    for kind in ("browser-declined-send-open", "browser-declined-send-no-retry", "browser-declined-then-open",
                 "browser-webmail-address"):
        for lang in LANGS:
            with open(os.path.join(WORDINGS, f"{kind}-{lang}.toml"), "w", encoding="utf-8") as f:
                f.write(family(kind, lang))
    for name, body in solutions().items():
        with open(os.path.join(SOLUTIONS, name + ".json"), "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
