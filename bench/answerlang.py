"""OSYR bench — is an answer clearly in another language than the person's?

One rule of the verifier (verify.wrong_language, 12 Dec 2026): the person asks in German and gets English. Until
that day nothing read the language of an answer: in two of three families nothing read the answer at all, and in
the exam of pilot 5 about one answer in twenty of the French, Catalan, German, Italian and Portuguese families was
in another language (English mostly) and passed.

How it is judged, on purpose only where it is clear:

- Only the assistant's own wording counts (own_text): quoted text, code, paths and addresses are taken out, and so
  are the words written with a capital inside a sentence (a title, a person, a place), every run of three or more
  words that is in a value of a tool's `data` or in what the person wrote (a note read back, a page's text, the
  sentence the person asked to save), and a whole value of the tools' data of one or two words that begins with a
  capital (a title: "The Wall"). A hint or a tool's own sentence repeated word for word to a French person is not
  taken out: that is the failure.
- Evidence is counted for each pair of languages (the same day's independent review: with the words that only one
  of the seven writes, a plain Spanish answer to an English person had too few, "la", "en", "de", "tu", "nota"
  being French, Catalan, Italian or Portuguese too; three Spanish answers in ten were caught, eight English ones in
  ten). WORDS lists each language's everyday words, the ones it shares with others included: against the person's
  language counts every word that is another language's and not the person's; for it, every word that is the
  person's and not that other language's.
- other_language says a language only when the answer has at least LEAST words that are that language's and not
  the person's, DISTINCT of them different, and at most one word that is the person's and not that language's,
  under a quarter of the other's. A short answer ("Hecho.", "OK", a file name), a mixed one, or one made of names
  says nothing: it passes.

A family whose right answer is in another language (a translation said in the answer) opts out with
`answer_language = "any"` in [expect].

Keeping WORDS right: a word of language A that B also writes must be under B too, or it counts against B's own
answers (one such word says nothing; an answer needs LEAST of them and next to none of its own). `bench/answerlang.py
--gaps` reads the bench's own texts (what the person says in every family, and the written solutions' answers) and
prints, for each language, the words its texts use that WORDS has only under other languages: each is either a word
to add under that language or a foreign title in a request.
"""
import json
import re

LANGS = ("es", "en", "fr", "ca", "de", "it", "pt")
LEAST = 4       # words of the other language that are not the person's...
DISTINCT = 3    # ...of which this many different ones ("the ... of the ..." in a title is not an answer in English)
RUN = 3         # a run of this many words found in a tool's data or in the person's words is not the assistant's

# Each language's everyday words, as answers use them: its articles, pronouns, prepositions, conjunctions, common
# verb forms and adverbs, and the bench's everyday nouns and participles. A word that several of the seven write
# is under each of them ("la", "de", "no", "he", "data"): a word counts against the person's language only
# when it is not one of its own. An elided article or pronoun is listed with its apostrophe ("l'", "qu'").
WORDS = {
    "es": (
          "los las y pero muy también aquí ahora hecho puedo puedes quieres tienes tiene hay esto estos eso archivo "
          "ningún ninguna ninguno hoy mañana has hemos desde hasta cuando donde cómo cuál quién sus mis tus nuestro "
          "siento siguiente puede pueden necesitas necesito dime listo abierto borrado añadido creado cambiado "
          "encontré he está están estoy fue ser como más sin usted quieras ya todavía aún sido hace hacer tengo "
          "quiero otra otro así solo sólo entonces mientras después antes siempre nunca cada cual ello ellos ellas "
          "nosotros vosotros esté estén sea haya podría debes debe haz avísame gracias hola guardada guardado "
          "enviado enviada eliminado eliminada quedan queda sigue siguen ningun aqui tambien luego aunque mucho "
          "alguna alguno algún mismo misma cualquier ese esa aquel yo tú él hacia según bajo tras tener decir soy "
          "eres sois fueron siendo voy van llamada correo fecha día ayer noche despues todavia esta estan sur té "
          "cerrado encendido puesto quitado bajado dos mas ordenador mensaje volumen dirección nombre imagen "
          "canción impresora contraseña el la un una unos unas lo al del este esos esas aquella aquellos aquellas "
          "mi tu su nuestra nuestros nuestras vuestro vuestra algunos algunas todo toda todos todas otros otras "
          "muchos mucha muchas poco poca pocos pocas varios varias mismos mismas tal tanto tanta tantos tantas "
          "demás ambos me te se nos os le les mí ti sí conmigo contigo que quien quienes cuales qué cuáles cuándo "
          "dónde cuánto cuánta cuántos cuántas aquello algo alguien nada nadie ella a ante con contra de durante en "
          "entre mediante para por sobre e o u ni sino porque pues si tampoco además casi solamente bien mal ahí "
          "allí allá pronto tarde quizá quizás vez veces no claro vale adiós perdona perdón favor estar haber poder "
          "querer ir ver dar saber es somos son era eras eran fui sean estás estamos estaba estaban estuvo estado "
          "ha habéis han había habían hayan hubo tienen tenemos tenía tuvo tenga tengas hago haces hacemos hacen "
          "hizo haga hagas podemos pudo podrías pueda puedas quiere queremos quieren quiera vas va vamos iba vaya "
          "digo dices dice dicen dijo diga veo ves ve vemos ven doy das da dan dio sé sabes sabe saben debo deben "
          "necesita cosa cosas nota notas carpeta carpetas foto fotos documento documentos lista página pantalla "
          "brillo batería red contacto música tiempo noticias recordatorio alarma calendario evento cita hoja "
          "presentación ajustes ventana aplicación archivos fichero copia cambios hora horas minuto minutos segundo "
          "segundos días semana mes año lunes martes miércoles jueves viernes sábado domingo enero febrero marzo "
          "abril mayo junio julio agosto septiembre octubre noviembre diciembre uno tres cuatro cinco seis siete "
          "ocho nueve diez primera primero segunda quinta sexta nuevo nueva hecha ultimo arriba gasto acaba toca "
          "mudado activé terminé retiré bateria di vi ten vídeo dentro copié copiado movido apagado encontrado "
          "conectado pausado menos tan estas acceso pagina use des dia dias desactivado activado cancelado dejado "
          "reemplazado gastado subido extraído programado actualizado instalado descargado renombrado compartido "
          "impreso escaneado traducido reproducido silenciado bloqueado desbloqueado terminado empezado iniciado "
          "detenido parado llamado colgado marcado leído escrito dicho visto tenido podido querido ido dado sabido "
          "recibido respondido configurado ajustado configuré pasa vuelve sale llega empieza termina falta faltan "
          "aparece aparecen muestra contiene incluye funciona suena existe pone viene vienen tamaño último última "
          "reciente tenías busqué puse quité abrí cerré guardé envié creé añadí borré eliminé cambié moví apagué "
          "encendí subí bajé conecté desconecté pausé paré programé cancelé actualicé instalé descargué escribí leí "
          "llamé colgué desactivé "),
    "en": (
          "the and is are was were it its it's this that these those you your i've i'm have has been will would can "
          "cannot can't not of to for with from there here done now what which if or but so any all folder sent "
          "saved added opened deleted let know please at by be do does did didn't couldn't want need i'll you're "
          "don't doesn't isn't wasn't there's that's here's could should already still yet just when where how why "
          "who they them their we our about into after before then than also only because while again each both "
          "other another some more most yes sorry sure my use used using works work may must might try tried make "
          "made see seen show shows find found tell say says said ask asked get got give take new first last next "
          "nothing something anything everything won't wouldn't haven't hasn't aren't like out up down off over "
          "between without through until since too very well even back such own same few many much every none "
          "either whether though however instead maybe hi closed created changed moved copied enabled disabled "
          "connected turned ready removed finished updated started stopped playing paused password network address "
          "week picture song screen printer a an i he she him her his hers us me mine yours ours theirs myself "
          "yourself itself whom whose in on as am being having doing shall ought gets getting makes go goes went "
          "gone going takes took taken gives gave given wants wanted lets knows knew known sees saw under upon "
          "across around during within against toward towards among behind near once twice hello thanks thank no "
          "one two three four five six seven eight nine ten set full file files note notes photo photos document "
          "documents list page brightness battery volume message contact call music weather news reminder alarm "
          "calendar event sheet slide slides settings window application name date time hour hours minute minutes "
          "second seconds day days month year monday tuesday wednesday thursday friday saturday sunday january "
          "february march april june july august september october november december data recent include sort "
          "arrive met sea dont im car come red fast state fan due per font ai plus canceled cancelled left replaced "
          "spent put lowered raised muted unmuted locked unlocked renamed shared printed translated played "
          "downloaded installed scheduled extracted read written received answered configured adjusted switched "
          "runs comes stays contains includes rings size latest newest "),
    "fr": (
          "le des du et est sont été je vous votre vos ton ta tes nous ce cette ces dans pour avec sans sur pas ne "
          "donc voici voilà c'est il elle ils aux au une fait ouvert envoyé ajouté supprimé créé trouvé enregistré "
          "fichier dossier aucun aucune maintenant aujourd'hui demain souhaitez voulez pouvez peux j'ai n'ai n'a "
          "n'est qu'il qu'elle d'un d'une l'ai déjà encore toujours jamais très aussi alors puis après avant comme "
          "quand où qui quoi dont leur leurs mon ma notre suis êtes sommes avez avons ont était peut peuvent faut "
          "veux veut dit merci désolé oui non y hier tout tous toutes fermé modifié déplacé copié activé désactivé "
          "connecté éteint allumé prêt retiré réglé terminé changé ordinateur réseau semaine appel chanson écran "
          "imprimante la les l' un de d' à cet mes sa ses nos quelque quelques chaque toute autre autres plusieurs "
          "même mêmes tel telle quel quelle quels quelles j' tu on me m' te t' se s' lui en moi toi eux elles que "
          "qu' c' ça cela ceci celui celle ceux rien personne quelqu'un sous chez vers entre contre depuis pendant "
          "jusqu' lorsqu' puisqu' selon dès ou mais ni car si lorsque puisque parce ensuite ainsi souvent trop plus "
          "moins bien mal ici là bientôt tard tôt peut-être n' bonjour salut d'accord comment combien pourquoi "
          "beaucoup peu seulement presque tant an être avoir faire pouvoir vouloir aller dire voir savoir devoir es "
          "étais étaient sera seront soit ai as a avais avait avaient eu aura ait fais faisons faites font fera "
          "pouvons pourrai pourra pourrait pu puisse voulons veulent voudrais vais vas va allons allez vont dis "
          "dites vois voit sais sait dois doit devez fichiers dossiers note notes photo photos document documents "
          "liste page luminosité batterie volume courriel message contact musique vidéo météo actualités rappel "
          "alarme calendrier événement feuille présentation réglages fenêtre application nom nombre adresse date "
          "heure heures minute minutes seconde secondes jour jours mois année temps lundi mardi mercredi jeudi "
          "vendredi samedi dimanche janvier février mars avril mai juin juillet août septembre octobre novembre "
          "décembre deux trois quatre cinq six sept huit neuf dix nouveau nouvelle son mis tenir sent annulé laissé "
          "remplacé dépensé enlevé baissé déconnecté sauvegardé effacé extrait programmé installé téléchargé "
          "renommé partagé imprimé traduit lu écrit vu reçu répondu configuré commencé arrêté appelé passe revient "
          "sort arrive commence finit manque manquent apparaît montre contient inclut fonctionne sonne existe met "
          "vient viennent taille dernier dernière récent récente "),
    "ca": (
          "com els amb és són està estan aquest aquesta aquests això però perquè també molt ja ara fet pots puc "
          "vols vull tens té hi ho què quan cap res tot tots meu meva teu teva seu seva fitxer desat enviat afegit "
          "esborrat obert creat trobat dels pel pels als uns unes avui demà gràcies s'ha he hem heu encara mai "
          "sempre després abans així doncs mentre només altre altra cada qual qui estic ets som eren pot poden cal "
          "vol diu puguis vulguis fes digues avisa'm sisplau d'acord has esta any ser hola aquí queda dit dos et "
          "just coses vaig vam soc sóc mateix mateixa llista canviat tancat engegat apagat activat desactivat "
          "connectat eliminat mogut copiat guardat posat llest llesta potser llavors ahir correu contrasenya escriu "
          "ordinador xarxa missatge volum pàgina adreça setmana trucada imatge cançó enviada guardada eliminada el "
          "la les l' un una al del aquestes aquell aquella aquells aquelles meus meves teus teves seus seves nostre "
          "nostra nostres vostre vostra algun alguna alguns algunes tota totes altres molta molts moltes poc poca "
          "pocs poques qualsevol mateixos mateixes tal tant tanta jo tu ell ella nosaltres vosaltres ells elles "
          "vostè em m' t' es s' se ens us li en n' mi que quin quina quins quines on quant allò algú ningú a de d' "
          "sense per des fins entre contra sobre sota durant segons davant darrere dins fora vers i o sinó ni si "
          "tampoc més menys tan gairebé quasi bé mal malament allà aviat tard no sí adéu estar haver tenir fer "
          "poder voler anar dir veure saber era sigui estàs estem esteu estava estat ha han havia hagi tinc tenim "
          "teniu tenen tenia tingui faig fas fa fem feu fan faci podem podeu pugui podria volem voleu volen vulgui "
          "vas va vau van vagi dic dius diuen digui veig veus veu ve sé saps sap cosa carpeta carpetes nota notes "
          "foto fotos document documents pantalla brillantor bateria música vídeo temps notícies recordatori alarma "
          "calendari esdeveniment full presentació impressora configuració finestra aplicació nom data hora hores "
          "minut minuts segon dia dies mes dilluns dimarts dimecres dijous divendres dissabte diumenge gener febrer "
          "març abril maig juny juliol agost setembre octubre novembre desembre dues tres quatre cinc sis set vuit "
          "nou deu nova fitxers toca d'un d'una fica nos primera sent so vale me lo los ne te copia peu cita para "
          "ves cancel·lat deixat substituït gastat encès tret abaixat apujat desconnectat extret programat "
          "actualitzat instal·lat baixat reanomenat compartit imprès traduït reproduït silenciat blocat bloquejat "
          "desbloquejat acabat començat aturat trucat llegit escrit vist rebut respost configurat ajustat passa "
          "torna surt arriba comença acaba falta falten apareix mostra conté inclou funciona sona existeix posa "
          "vénen mida últim última recent "),
    "de": (
          "des also der die das und ist sind war ich du sie wir ihr dein deine nicht kein keine mit für von zu auf "
          "im den dem ein eine einen wurde wurden habe hat haben kann kannst möchtest soll auch aber oder wenn "
          "jetzt hier erledigt fertig datei ordner notiz gesendet gespeichert hinzugefügt gelöscht geöffnet "
          "erstellt gefunden noch schon bereits bitte dass wie was welche dir mir dich mich aus bei nach über um "
          "einem einer eines diesem diese dieser dieses nur sehr dann denn weil ob als bis vor seit durch gibt wird "
          "werden konnte könnte muss musst willst will hast bist seid waren danke ja nein so geschlossen geändert "
          "verschoben kopiert aktiviert deaktiviert verbunden ausgeschaltet eingeschaltet entfernt eingestellt "
          "beendet passwort rechner netzwerk nachricht seite woche anruf bild lied bildschirm drucker keinen keinem "
          "keiner keines diesen jede jeder jedes jeden jedem mein meine meinen meinem meiner deinen deinem deiner "
          "sein seine seinen seinem seiner ihre ihren ihrem ihrer unser unsere unseren euer eure alle allen aller "
          "alles einige einigen mehrere manche viel viele vielen wenig wenige andere anderen anderer anderes beide "
          "beiden solche welcher welches er es uns euch ihm ihn ihnen man wer wen wem wann wo warum etwas jemand "
          "niemand in an unter zwischen gegen ohne während wegen neben hinter ab am zum zur vom beim ins sondern "
          "obwohl damit nun dort da immer oft ganz fast mehr weniger gut wieder bald heute gestern morgen "
          "vielleicht doch mal hallo können müssen sollen wollen gewesen sei habt hatte hatten gehabt werde wirst "
          "geworden worden konnten musste sollst sollte wollte möchte möchten mag darf darfst mache machst macht "
          "gemacht gehe gehst geht ging sage sagst sagt gesagt sehe siehst sieht gesehen weiß weißt gab gegeben "
          "dateien notizen foto fotos dokument dokumente liste helligkeit akku lautstärke kontakt musik wetter "
          "nachrichten erinnerung wecker kalender termin tabelle präsentation einstellungen fenster anwendung name "
          "adresse datum uhr stunde stunden minute minuten sekunde sekunden tag tage monat jahr montag dienstag "
          "mittwoch donnerstag freitag samstag sonntag januar februar märz april mai juni juli august september "
          "oktober november dezember eins zwei drei vier fünf sechs sieben acht neun zehn neue neuen alarm song per "
          "such los tu her na esse ne rede tue abgebrochen gelassen ersetzt ausgegeben gesetzt getrennt entpackt "
          "geplant aktualisiert installiert heruntergeladen umbenannt geteilt gedruckt übersetzt abgespielt "
          "stummgeschaltet gesperrt entsperrt gestartet gestoppt angerufen gelesen geschrieben empfangen "
          "geantwortet eingerichtet abgeschickt geschickt läuft kommt bleibt fehlt fehlen zeigt enthält "
          "funktioniert klingelt steht liegt heißt größe letzte letzten neueste "),
    "it": (
          "da le mentre il gli è sono ho hai abbiamo hanno non che di della dei delle nel nella sul sulla alla "
          "questo questa questi queste anche ma ora adesso fatto ecco puoi posso vuoi voglio tuo tua tuoi mio mia "
          "suo sua più già ancora nessun nessuna niente tutto tutti cartella inviato salvato aggiunto eliminato "
          "aperto creato trovato oggi domani quale quando dove perché dello degli agli dal dalla dai nei sugli "
          "siamo erano può possono deve devi vuole stato stata fare grazie prego sì allora quindi dopo prima sempre "
          "mai molto bene così solo altro altra ogni cui chi come ne ce però esse essa disse so altre chiuso "
          "cambiato spostato copiato attivato disattivato collegato spento acceso rimosso impostato modificato "
          "password rete messaggio pagina indirizzo settimana chiamata immagine canzone schermo stampante lo la i "
          "l' un uno una un' del dell' al allo ai alle all' dall' dalle dallo dagli nello negli nelle nell' sullo "
          "sui sulle sull' col quel quello quella quei quegli quelle quest' quell' miei mie tue sue nostro nostra "
          "nostri nostre vostro vostra loro alcun alcuni alcune qualche nessuno tutta tutte altri molta molti molte "
          "poco poca pochi poche stesso stessa stessi stesse tale tanto tanta io tu lui lei noi voi mi ti si ci vi "
          "li me te sé quali qual cosa quanto qualcosa qualcuno nulla a in con su per tra fra senza sopra sotto "
          "dentro fuori verso fino durante secondo contro presso e ed o né se inoltre poi spesso meno quasi "
          "soltanto male qui qua lì là ieri presto pronto tardi forse no ciao essere avere potere volere andare "
          "dire vedere sapere dovere sei siete era stati state sia siano ha avete aveva avevano avuto abbia faccio "
          "fai fa facciamo fate fanno faccia possiamo potete potrei potrebbe vogliamo volete vogliono vorrei vado "
          "vai va andiamo vanno dico dici dice dicono detto vedo vedi vede sai sa sanno devo dobbiamo devono file "
          "cartelle nota note foto documento documenti lista elenco luminosità batteria volume posta contatto "
          "musica meteo notizie promemoria sveglia calendario evento foglio presentazione impostazioni finestra "
          "applicazione nome data ore minuto minuti secondi giorno giorni mese anno tempo copia lunedì martedì "
          "mercoledì giovedì venerdì sabato domenica gennaio febbraio marzo aprile maggio giugno luglio agosto "
          "settembre ottobre novembre dicembre due tre quattro cinque sette otto nove dieci nuovo nuova d' c' dov' "
          "com' m' t' s' n' d'accordo c'è volta termina sale sera slide possa tenga vale d'un d'una annullato "
          "lasciato sostituito speso messo tolto abbassato alzato scollegato cancellato estratto programmato "
          "aggiornato installato scaricato rinominato condiviso stampato tradotto riprodotto silenziato bloccato "
          "sbloccato finito iniziato fermato chiamato letto scritto visto ricevuto risposto configurato passa torna "
          "esce arriva inizia finisce manca mancano appare mostra contiene include funziona suona esiste mette "
          "viene vengono dimensione ultimo ultima recente "),
    "pt": (
          "como com teu os um uma uns umas é são foi estão eu você não sem na nas do da dos das ao às mas também já "
          "agora feito aqui pode posso quer quero tem tenho seu sua seus suas meu minha isso isto esse essa nenhum "
          "nenhuma tudo arquivo ficheiro adicionado aberto criado hoje amanhã qual quando onde pelo pela pelos "
          "pelas num numa dele dela deles nosso nossa estou está eram podem deve disse sido fazer obrigado obrigada "
          "sim então depois antes sempre nunca muito bem assim só outro outra cada quem coisa mês em fim até há ter "
          "ele ela eles elas nós lhe foram enviei criei abri apaguei adicionei encontrei mudei guardei liguei "
          "desliguei defini fica ficou prima tens som comigo fechado ligado desligado removido alterado ainda "
          "enviado eliminado esta ser desde guardado senha rede mensagem endereço chamada imagem ecrã enviada "
          "guardada eliminada o a as no à aos este estes estas esses essas aquele aquela aqueles aquelas aquilo "
          "meus minhas tua teus tuas nossos nossas algum alguma alguns algumas todo toda todos todas outros outras "
          "muita muitos muitas pouco pouca poucos poucas vários várias qualquer mesmo mesma mesmos mesmas tal tanto "
          "tanta tu vocês me te se nos lhes mim ti si contigo que quais quanto algo alguém nada ninguém de para por "
          "sobre sob entre durante contra após segundo e ou nem porque pois enquanto além logo jamais mais menos "
          "tão quase somente apenas mal aí ali lá ontem cedo tarde talvez olá pronto claro favor estar haver poder "
          "querer ir dizer ver saber dar sou és somos era fui seja sendo estás estamos estava esteve esteja estado "
          "temos têm tinha teve tenha havia faço fazes faz fazemos fazem fez faça podes podemos pôde poderia possa "
          "queres queremos querem queira vou vais vai vamos vão digo dizes diz dizem vejo vês vê sei sabes sabe "
          "sabem dou dá dão deu devem preciso precisa ficheiros pasta pastas nota notas foto fotos documento "
          "documentos lista página tela brilho bateria volume correio contacto contato canção música vídeo tempo "
          "notícias lembrete alarme calendário evento folha apresentação impressora definições janela aplicação "
          "nome data hora horas minuto minutos segundos dia dias semana ano segunda terça quarta quinta sexta "
          "sábado domingo janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro "
          "dois duas três quatro cinco seis sete oito nove dez novo nova apagado movido copiado encontrado "
          "conectado pausado fecha passe torna acaba correu devo slide for so use slides vez copia la lo las los "
          "fora vemos ma dentro cancelado subido extraído programado instalado silenciado bloqueado desbloqueado "
          "terminado iniciado parado marcado escrito visto podido querido ido dado sabido respondido configurado "
          "ajustado ativado desativado deixado substituído gasto mudado trocado posto tirado baixado atualizado "
          "descarregado renomeado partilhado impresso traduzido reproduzido chamado lido dito recebido definido "
          "passa volta sai chega começa termina falta faltam aparece mostra contém inclui funciona toca existe põe "
          "vem tamanho último última recente cancelei ativei desativei fechei copiei movi instalei atualizei "
          "escrevi li "),
}
# a letter (or sign) that only one of the seven writes ("ü" is not one: Catalan writes "següent", "qüestió")
MARKS = {"es": "ñ¿¡", "pt": "ãõ", "de": "äöß", "fr": "œ", "ca": "·", "it": "ì"}

_SETS = {lang: frozenset(text.split()) for lang, text in WORDS.items()}
_ALL = frozenset().union(*_SETS.values())
# German writes every noun, and "Sie", with a capital: a capital inside a sentence does not make them names
_GERMAN_ONLY = _SETS["de"] - frozenset().union(*(s for lang, s in _SETS.items() if lang != "de"))

WORD = re.compile(r"[^\W\d_]+(?:·[^\W\d_]+)*(?:'[^\W\d_]+(?:·[^\W\d_]+)*)?")
E_WORD = re.compile(r"\b([eE])-(?=[^\W\d_])")    # "e-mail" is one word: its "e" is not Italian's "and"
SENTENCE_START = re.compile(r"(^|[.!?:;\n¿¡•–—-])[\s*_#>()\[\]\"'«“„]*$")
# what is not the assistant's wording: quoted text, code, paths, addresses and file names
NOT_WORDING = re.compile(
    r"```.*?```|`[^`\n]*`|\"[^\"\n]*\"|“[^”\n]*”|„[^“”\n]*[“”]|«[^»\n]*»|(?<![\w])'[^'\n]{3,}?'(?![\w])|"
    r"\S*[/\\@]\S*|\S+\.[A-Za-z0-9]{2,5}\b", re.S)


def tokens(text):
    """[(word in lower case, is it a name)] of the text. A name: a word written with a capital inside a sentence
    (a title, a person, a place: "Let It Be" in a Spanish answer is not English wording), unless it is a word only
    German writes."""
    text = E_WORD.sub(r"\1", str(text or "").replace("’", "'"))
    out = []
    for m in WORD.finditer(text):
        w = m.group(0)
        low = w.lower()
        name = (w[0].isupper() and w != "I" and not w.startswith("I'") and low not in _GERMAN_ONLY
                and not SENTENCE_START.search(text[max(0, m.start() - 12):m.start()]))
        out.append((low, name))
    return out


def words(text, names=True):
    """The text's words, lower case. names=False: without the names (tokens)."""
    return [w for w, name in tokens(text) if names or not name]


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
    and file names, without the runs of RUN or more words that are in `found` (the strings of the tools' data) or in
    `person` (what the person wrote), without a whole string of `found` of fewer words that begins with a capital
    (a title, a name), and without the names. The runs are looked for before the names are taken out: "All You Need
    Is Love" in a list of songs is the tool's, word for word (the review of 12 Dec 2026)."""
    toks = tokens(NOT_WORDING.sub(" ", str(answer or "")))
    low = [w for w, _ in toks]
    runs, titles = set(), set()
    for text in list(found) + list(person):
        w = words(text)
        runs.update(tuple(w[i:i + RUN]) for i in range(len(w) - RUN + 1))
    for text in found:
        w = words(text)
        if 0 < len(w) < RUN and str(text).strip()[:1].isupper():
            titles.add(tuple(w))
    taken = [False] * len(low)
    for i in range(len(low) - RUN + 1):
        if tuple(low[i:i + RUN]) in runs:
            taken[i:i + RUN] = [True] * RUN
    for n in range(RUN - 1, 0, -1):
        for i in range(len(low) - n + 1):
            if tuple(low[i:i + n]) in titles:
                taken[i:i + n] = [True] * n
    return [w for (w, name), t in zip(toks, taken) if not t and not name]


def pieces(word):
    """A word as WORDS has it: whole when it is listed whole ("c'est", "don't", "d'acord") or has no apostrophe;
    else the elided article or pronoun with its apostrophe and the word after it ("l'ajoute": "l'", "ajoute"; the
    "all'" of "all'aspetto" is not English's "all"); a word before a pronoun of one or two letters is that word
    ("recorda'm", "Ana's")."""
    if "'" not in word or word in _ALL:
        return [word]
    a, b = word.split("'", 1)
    if a + "'" in _ALL or len(b) > 2:
        return [a + "'", b]
    return [a]


def weigh(wording, expected):
    """(the other language with the most words in `wording` that are its own and not the expected language's,
    those words, the words that are the expected language's and not that language's); (None, [], []) when no word
    is another language's and not the expected one's. A letter only one of the seven writes counts once."""
    parts = [p for w in wording for p in pieces(w)]
    own = _SETS.get(expected, frozenset())
    low = " ".join(wording)
    best = None
    for lang in LANGS:
        if lang == expected:
            continue
        theirs = [p for p in parts if p in _SETS[lang] and p not in own]
        if any(c in low for c in MARKS.get(lang, "")):
            theirs.append("(letters)")
        key = (len(theirs), len(set(theirs)))
        if theirs and (best is None or key > best[0]):
            best = (key, lang, theirs)
    if best is None:
        return None, [], []
    _, lang, theirs = best
    mine = [p for p in parts if p in own and p not in _SETS[lang]]
    if any(c in low for c in MARKS.get(expected, "")):
        mine.append("(letters)")
    return lang, theirs, mine


def other_language(answer, expected, found=(), person=()):
    """The language the answer is clearly in when that is not `expected` (the person's), else None."""
    lang, theirs, mine = weigh(own_text(answer, found, person), expected)
    if lang is None or len(theirs) < LEAST or len(set(theirs)) < DISTINCT or len(mine) > 1 \
            or len(mine) * 4 >= len(theirs):
        return None
    return lang


def corpus(root):
    """{language: [text]}: what the person says in every family, and the answers of the written solutions."""
    import glob
    import os
    import families
    out = {lang: [] for lang in LANGS}
    fams = {}
    for folder in ("tasks", "wordings"):
        for fam in families.load_all(os.path.join(root, "bench", folder)):
            fams[fam["id"]] = fam
            for turn in fam.get("turns", []):
                for lang in LANGS:
                    out[lang] += [t for t in turn.get(lang, []) if isinstance(t, str)]
    for path in sorted(glob.glob(os.path.join(root, "bench", "solutions", "*.json"))):
        name = os.path.basename(path)[:-5]
        if ".wrong" in name:
            continue
        try:
            with open(path) as f:
                d = json.load(f)
        except ValueError:
            continue
        script = d.get("script") if isinstance(d, dict) else d
        fam = fams.get(name.split(".alt")[0])
        langs = fam.get("langs", []) if fam else []
        if not isinstance(script, list) or (fam and fam.get("expect", {}).get("answer_language") == "any"):
            continue
        n = d.get("variant") if isinstance(d, dict) else None
        for turn in script:
            for step in turn if isinstance(turn, list) else []:
                say = step.get("say") if isinstance(step, dict) else None
                if isinstance(say, dict):
                    for lang, text in say.items():
                        if lang in out:
                            out[lang].append(text)
                elif isinstance(say, str) and (len(langs) == 1 or (langs and n is not None)):
                    out[langs[(n or 0) % len(langs)]].append(say)
    return out


def gaps(root, least=2):
    """{language: [(word, times, the languages WORDS has it under)]}: the words that language's own texts use, as
    wording, that WORDS lists only under others."""
    out = {}
    for lang, texts in corpus(root).items():
        seen = {}
        for text in texts:
            for w in own_text(re.sub(r"\{[^{}]*\}", " ", text)):
                for p in pieces(w):
                    if p in _ALL and p not in _SETS[lang]:
                        seen[p] = seen.get(p, 0) + 1
        out[lang] = sorted(((w, n, [k for k in LANGS if w in _SETS[k]]) for w, n in seen.items() if n >= least),
                           key=lambda x: (-x[1], x[0]))
    return out


def main():
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if sys.argv[1:2] != ["--gaps"]:
        sys.exit("use: answerlang.py --gaps [N]   (words used N times or more, 2 by default)")
    least = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    for lang, found in gaps(root, least).items():
        print(f"{lang}: {len(found)} word(s) of its texts listed only under other languages")
        for w, n, others in found:
            print(f"  {w} x{n} ({' '.join(others)})")


if __name__ == "__main__":
    main()
