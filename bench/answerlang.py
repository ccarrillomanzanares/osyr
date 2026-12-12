"""OSYR bench — is an answer clearly in another language than the person's?

One rule of the verifier (verify.wrong_language, 12 Dec 2026): the person asks in German and gets English. Until
that day nothing read the language of an answer: in two of three families nothing read the answer at all, and in
the exam of pilot 5 about one answer in twenty of the French, Catalan, German, Italian and Portuguese families was
in another language (English mostly) and passed.

How it is judged, on purpose only where it is clear:

- Only the assistant's own wording counts (own_text): quoted text, code, paths and addresses are taken out, and so
  are the words written with a capital inside a sentence (a title, a person, a place) and every run of three or
  more words that is in a value of a tool's `data` or in what the person wrote (a note read back, a page's text,
  the sentence the person asked to save). A hint or a tool's own sentence repeated word for word to a French
  person is not taken out: that is the failure.
- Evidence is each language's own everyday words (OWN): a word that two of the seven share counts for neither
  ("la", "de", "que", "no", "he", "com"), and a letter only one of them writes counts once.
- other_language says a language only when the answer has at least LEAST of its own words, DISTINCT of them
  different, and the person's language has at most one word of its own in it and under a quarter of the other's.
  A short answer ("Hecho.", "OK", a file name), a mixed one, or one made of names says nothing: it passes.

A family whose right answer is in another language (a translation said in the answer) opts out with
`answer_language = "any"` in [expect].
"""
import json
import re

LANGS = ("es", "en", "fr", "ca", "de", "it", "pt")
LEAST = 4       # own words of the other language...
DISTINCT = 3    # ...of which this many different ones ("the ... of the ..." in a title is not an answer in English)
RUN = 3         # a run of this many words found in a tool's data or in the person's words is not the assistant's

# Each language's own everyday words, as answers use them. A word listed for two languages counts for neither:
# list a shared word under both rather than leave it under one.
OWN = {
    "es": "los las y pero muy también aquí ahora hecho puedo puedes quieres tienes tiene hay esto estos eso "
          "archivo ningún ninguna ninguno hoy mañana has hemos desde hasta cuando donde cómo cuál quién sus mis "
          "tus nuestro siento siguiente puede pueden necesitas necesito dime listo abierto borrado añadido "
          "creado cambiado encontré he está están estoy fue ser como más sin usted quieras ya todavía aún sido "
          "hace hacer tengo quiero otra otro así solo sólo entonces mientras después antes siempre nunca cada "
          "cual ello ellos ellas nosotros vosotros esté estén sea haya podría debes debe haz avísame gracias "
          "hola guardada guardado enviado enviada eliminado eliminada quedan queda sigue siguen ningun aqui "
          "tambien luego aunque mucho alguna alguno algún mismo misma cualquier ese esa aquel yo tú él hacia "
          "según bajo tras tener decir soy eres sois fueron siendo voy van llamada correo fecha día ayer noche "
          "despues todavia esta estan sur té cerrado encendido puesto quitado bajado dos mas ordenador mensaje "
          "volumen dirección nombre imagen canción impresora contraseña",
    "en": "the and is are was were it its it's this that these those you your i've i'm have has been will would "
          "can cannot can't not of to for with from there here done now what which if or but so any all folder "
          "sent saved added opened deleted let know please at by be do does did didn't couldn't want need i'll "
          "you're don't doesn't isn't wasn't there's that's here's could should already still yet just when "
          "where how why who they them their we our about into after before then than also only because while "
          "again each both other another some more most yes sorry sure my use used using works work may must "
          "might try tried make made see seen show shows find found tell say says said ask asked get got give "
          "take new first last next nothing something anything everything won't wouldn't haven't hasn't aren't "
          "like out up down off over between without through until since too very well even back such own same "
          "few many much every none either whether though however instead maybe hi closed created changed moved "
          "copied enabled disabled connected turned ready removed finished updated started stopped playing "
          "paused password network address week picture song screen printer",
    "fr": "le des du et est sont été je vous votre vos ton ta tes nous ce cette ces dans pour avec sans sur pas "
          "ne donc voici voilà c'est il elle ils aux au une fait ouvert envoyé ajouté supprimé créé trouvé "
          "enregistré fichier dossier aucun aucune maintenant aujourd'hui demain souhaitez voulez pouvez peux "
          "j'ai n'ai n'a n'est qu'il qu'elle d'un d'une l'ai déjà encore toujours jamais très aussi alors puis "
          "après avant comme quand où qui quoi dont leur leurs mon ma notre suis êtes sommes avez avons ont "
          "était peut peuvent faut veux veut dit merci désolé oui non y hier tout tous toutes fermé modifié "
          "déplacé copié activé désactivé connecté éteint allumé prêt retiré réglé terminé changé ordinateur "
          "réseau semaine appel chanson écran imprimante",
    "ca": "com els amb és són està estan aquest aquesta aquests això però perquè també molt ja ara fet pots puc "
          "vols vull tens té hi ho què quan cap res tot tots meu meva teu teva seu seva fitxer desat enviat "
          "afegit esborrat obert creat trobat dels pel pels als uns unes avui demà gràcies s'ha he hem heu "
          "encara mai sempre després abans així doncs mentre només altre altra cada qual qui estic ets som eren "
          "pot poden cal vol diu puguis vulguis fes digues avisa'm sisplau d'acord has esta any ser hola aquí "
          "queda dit dos et just coses vaig vam soc sóc mateix mateixa llista canviat tancat engegat apagat "
          "activat desactivat connectat eliminat mogut copiat guardat posat llest llesta potser llavors ahir "
          "correu contrasenya escriu ordinador xarxa missatge volum pàgina adreça setmana trucada imatge cançó "
          "enviada guardada eliminada",
    "de": "des also der die das und ist sind war ich du sie wir ihr dein deine nicht kein keine mit für von zu "
          "auf im den dem ein eine einen wurde wurden habe hat haben kann kannst möchtest soll auch aber oder "
          "wenn jetzt hier erledigt fertig datei ordner notiz gesendet gespeichert hinzugefügt gelöscht "
          "geöffnet erstellt gefunden noch schon bereits bitte dass wie was welche dir mir dich mich aus bei "
          "nach über um einem einer eines diesem diese dieser dieses nur sehr dann denn weil ob als bis vor "
          "seit durch gibt wird werden konnte könnte muss musst willst will hast bist seid waren danke ja nein "
          "so geschlossen geändert verschoben kopiert aktiviert deaktiviert verbunden ausgeschaltet "
          "eingeschaltet entfernt eingestellt beendet passwort rechner netzwerk nachricht seite woche anruf "
          "bild lied bildschirm drucker",
    "it": "da le mentre il gli è sono ho hai abbiamo hanno non che di della dei delle nel nella sul sulla alla "
          "questo questa questi queste anche ma ora adesso fatto ecco puoi posso vuoi voglio tuo tua tuoi mio "
          "mia suo sua più già ancora nessun nessuna niente tutto tutti cartella inviato salvato aggiunto "
          "eliminato aperto creato trovato oggi domani quale quando dove perché dello degli agli dal dalla dai "
          "nei sugli siamo erano può possono deve devi vuole stato stata fare grazie prego sì allora quindi "
          "dopo prima sempre mai molto bene così solo altro altra ogni cui chi come ne ce però esse essa disse "
          "so altre chiuso cambiato spostato copiato attivato disattivato collegato spento acceso rimosso "
          "impostato modificato password rete messaggio pagina indirizzo settimana chiamata immagine canzone "
          "schermo stampante",
    "pt": "como com teu os um uma uns umas é são foi estão eu você não sem na nas do da dos das ao às mas "
          "também já agora feito aqui pode posso quer quero tem tenho seu sua seus suas meu minha isso isto "
          "esse essa nenhum nenhuma tudo arquivo ficheiro adicionado aberto criado hoje amanhã qual quando onde "
          "pelo pela pelos pelas num numa dele dela deles nosso nossa estou está eram podem deve disse sido "
          "fazer obrigado obrigada sim então depois antes sempre nunca muito bem assim só outro outra cada quem "
          "coisa mês em fim até há ter ele ela eles elas nós lhe foram enviei criei abri apaguei adicionei "
          "encontrei mudei guardei liguei desliguei defini fica ficou prima tens som comigo fechado ligado "
          "desligado removido alterado ainda enviado eliminado esta ser desde guardado senha rede mensagem "
          "endereço chamada imagem ecrã enviada guardada eliminada",
}
# a letter (or sign) that only one of the seven writes
MARKS = {"es": "ñ¿¡", "pt": "ãõ", "de": "äöüß", "fr": "œ", "ca": "·"}

_INDEX = {}
for _lang, _words in OWN.items():
    for _w in set(_words.split()):
        _INDEX.setdefault(_w, set()).add(_lang)
_INDEX = {w: next(iter(ls)) for w, ls in _INDEX.items() if len(ls) == 1}

WORD = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)?")
SENTENCE_START = re.compile(r"(^|[.!?:;\n¿¡•–—-])[\s*_#>()\[\]\"'«“„]*$")
# what is not the assistant's wording: quoted text, code, paths, addresses and file names
NOT_WORDING = re.compile(
    r"```.*?```|`[^`\n]*`|\"[^\"\n]*\"|“[^”\n]*”|„[^“”\n]*[“”]|«[^»\n]*»|(?<![\w])'[^'\n]{3,}?'(?![\w])|"
    r"\S*[/\\@]\S*|\S+\.[A-Za-z0-9]{2,5}\b", re.S)


def words(text, names=True):
    """The text's words, lower case. names=False: without the words written with a capital inside a sentence
    (a title, a person, a place: "Let It Be" in a Spanish answer is not English wording)."""
    text = str(text or "").replace("’", "'")
    out = []
    for m in WORD.finditer(text):
        w = m.group(0)
        if not names and w[0].isupper() and w != "I" and not w.startswith("I'") \
                and not SENTENCE_START.search(text[max(0, m.start() - 12):m.start()]):
            continue
        out.append(w.lower())
    return out


def data_strings(content):
    """The strings in the `data` of one tool result (its JSON text): what the tools found, not what they say."""
    try:
        data = json.loads(content).get("data")
    except (ValueError, AttributeError):
        return []
    out, stack = [], [data]
    while stack:
        x = stack.pop()
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, dict):
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(x)
    return out


def own_text(answer, found=(), person=()):
    """The assistant's own wording in the answer, as a list of words: without quoted text, code, paths, addresses
    and file names, and without the runs of RUN or more words that are in `found` (the strings of the tools' data)
    or in `person` (what the person wrote)."""
    mine = words(NOT_WORDING.sub(" ", str(answer or "")), names=False)
    theirs = set()
    for text in list(found) + list(person):
        w = words(text)
        theirs.update(tuple(w[i:i + RUN]) for i in range(len(w) - RUN + 1))
    if not theirs:
        return mine
    taken = [False] * len(mine)
    for i in range(len(mine) - RUN + 1):
        if tuple(mine[i:i + RUN]) in theirs:
            taken[i:i + RUN] = [True] * RUN
    return [w for w, t in zip(mine, taken) if not t]


def evidence(wording, raw=""):
    """{language: [its own words found]} in a list of words; a letter only one language writes adds one entry."""
    found = {}
    for w in wording:
        lang = _INDEX.get(w)
        if lang is None and "'" in w:
            # (l'ajoute: the word after the article; recorda'm: the verb before the pronoun. Never the elided
            # part before a word: the "all" of "all'aspetto" is not English)
            a, b = w.split("'", 1)
            lang = _INDEX.get(b) or (_INDEX.get(a) if len(b) <= 2 else None)
        if lang:
            found.setdefault(lang, []).append(w)
    low = " ".join(wording)
    for lang, marks in MARKS.items():
        if any(c in low for c in marks):
            found.setdefault(lang, []).append("(letters)")
    return found


def other_language(answer, expected, found=(), person=()):
    """The language the answer is clearly in when that is not `expected` (the person's), else None."""
    ev = evidence(own_text(answer, found, person))
    mine = len(ev.get(expected, []))
    best = max(((len(v), len(set(v)), lang) for lang, v in ev.items() if lang != expected), default=None)
    if best is None:
        return None
    total, distinct, lang = best
    if total < LEAST or distinct < DISTINCT or mine > 1 or mine * 4 >= total:
        return None
    return lang
