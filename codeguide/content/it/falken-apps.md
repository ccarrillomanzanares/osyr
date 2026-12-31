---
id: falken-apps
title: Le applicazioni Falken
short: App Falken
summary: Note, Agenda, Mail, il browser e le altre: come un'applicazione dichiara le capacità, come diventano comandi e strumenti, a chi si chiede il permesso, le viste e l'annullamento.
commit: c938481d
---

## Perché esiste questo pezzo {#why}

OSYR include quindici piccole applicazioni: Note, Agenda, Contatti, Mail, il browser, Documenti, Fogli, Presentazioni,
Diagrammi, Foto, Musica, Video, Notizie, Meteo e Mappe. Si chiamano **applicazioni Falken**. Falken è un progetto
aperto separato (un "profilo di applicazione nativo per agenti"); OSYR ne porta con sé una copia. La copia è in
{{dir:board/osyr/rootfs-overlay/usr/lib/falken/}}, e {{file:board/osyr/rootfs-overlay/usr/lib/falken/VERSION}} indica da quale commit del repository di Falken proviene.

Il problema che Falken risolve: un'applicazione scritta per una persona ha pulsanti e finestre di dialogo, e un
assistente non può usarli in modo sicuro. Un'applicazione Falken **non ha schermo e non fa domande**. Dice soltanto
che cosa sa fare (le sue **capacità**: "aggiungi una nota", "sposta un appuntamento", "invia una mail") e quanto è
rischiosa ciascuna. Il sistema operativo, che Falken chiama **host**, fa tutto il resto:

- decide se la persona deve prima dire di sì;
- controlla dopo che la cosa sia davvero avvenuta;
- scrive una riga in un registro;
- mostra i risultati in una finestra;
- annulla l'ultima modifica quando glielo si chiede.

Così quindici applicazioni si comportano allo stesso modo, e nessuna può dimenticare di chiedere. Il modello riceve
comandi brevi e regolari, e la sicurezza sta in codice che non può saltare.

## Le parti {#parts}

| Parte | Dove | Compito |
| --- | --- | --- |
| l'aiuto per scrivere un'applicazione | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}} | un server MCP in poche righe: si dichiarano le capacità con `@app.capability(...)` |
| l'host | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py}} | avvia le applicazioni, chiede, controlla, registra, annulla, apre le viste |
| la finestra della vista | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}} | disegna un risultato in una finestra del terminale |
| la riga di comando di OSYR per loro | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}} | trasforma le capacità in `osyr notes add ...` |
| le applicazioni | {{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/}} | un manifest `<name>.json` e una cartella ciascuna |
| il disegno proprio dell'ufficio | `falken/draw.py`, `pdf.py`, `ttf.py`, `picture.py` | grafici, presentazioni e PDF fatti solo con la libreria standard |

Tutto nella libreria Falken usa solo la libreria standard di Python, così sta nell'immagine.

## Un'applicazione è un server MCP {#mcp}

**MCP** (Model Context Protocol) è un modo standard in cui un programma offre "strumenti" a un assistente. Un'applicazione
Falken è un server [[glossary#mcp|MCP]] sul suo input e output standard: un messaggio JSON per riga.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/mcp.py}} è la parte più piccola, scritta a mano perché [[glossary#buildroot|Buildroot]] non ha una libreria MCP. Contiene
il `Client` che l'host usa per avviare un'applicazione come processo figlio e parlarle, con un limite di tempo
(`timeout`, 30 s) per ogni risposta.

Un'applicazione si installa con un **manifest**, per esempio {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes.json}}:
un `name`, una `description` (è ciò che l'assistente legge per decidere *quando* usare l'applicazione) e un `command`.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#load_manifests}} legge i file `.json` da tre posti, in ordine: la
cartella `apps` accanto alla libreria (su OSYR è `/usr/lib/falken/apps`), `/usr/lib/falken/apps`, e
`~/.local/share/falken/apps` della persona; vince il primo con un dato nome, così il file di una persona non può mai
sostituire un'applicazione di sistema.

### Dichiarare una capacità {#capabilities}

In {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}} una capacità è una funzione Python con un decoratore. Il decoratore accetta:

- `risk`: uno tra `read`, `create`, `modify`, `delete`, `send`, `spend`, `grant` (dare un permesso, approvare), `stop` (fermare, riavviare, reimpostare) (`RISKS` in `falken/__init__.py`);
- `params` e `required`: gli argomenti, come schema JSON;
- `postcondition`: come controllare dopo che ha funzionato;
- `preview`: una funzione che dice che cosa *farebbe*, senza farlo;
- `undo`, `view`, `confirm`, `listed`, `network`, `secrets` e qualcos'altro.

Questi diventano i suggerimenti standard dello strumento MCP (`readOnlyHint`, `destructiveHint`; la tabella `ANNOTATIONS`) e
i campi propri di Falken in `_meta` (chiavi come `falken/risk`, chiamate `META_RISK`... in `falken/__init__.py`). L'applicazione
non chiede mai nulla alla persona e non scrive mai il registro: lo dice l'intestazione del file. Quando l'host passa
`falken/dry_run`, l'applicazione risponde solo con la sua anteprima.

Un'occhiata a {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes/notes_app.py}} mostra lo schema: `list` e `find` sono `read`; aggiungere una
nota è `create`; cambiarne una parte è `modify`; spostare una nota nel cestino è `delete`. Nulla viene distrutto: ogni modifica
conserva la versione precedente in `~/Notes/.versions`, e la cancellazione sposta la nota in `~/Notes/.trash`. Le note
stesse sono semplici file Markdown in `~/Notes`, che qualsiasi altro programma può leggere; le altre applicazioni
conservano i loro dati allo stesso modo, in formati ordinari (un calendario `.ics`, una rubrica `.vcf`, `.odt`, `.ods`, `.odp`, `.drawio`,
Maildir).

## Che cosa fa l'host a ogni chiamata {#host}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#call}} e l'interna `_call` fanno questo, in ordine:

1. **Avviare** l'applicazione e leggere le sue capacità.
2. **Guardare il rischio.** Solo `read`, `create` e `modify` vengono eseguiti senza chiedere (`UNASKED_RISKS`). Per ogni altro si chiede prima all'utente (`delete`, `send`, `spend`, `grant`, `stop`, una capacità che non dichiara alcun rischio, `unknown`, o un rischio che questo host non conosce), e anche quando la capacità porta `falken/confirm`. Ancora non viene eseguito nulla. L'host
   chiede all'applicazione la sua **anteprima**, crea un **token** casuale monouso, conserva *solo un hash di esso*
   (`_key`) in `pending.json` nella cartella di stato, e risponde `CONFIRM_REQUIRED` con il token. Il token vale
   per `TOKEN_TTL` (300 s).
3. La chiamata viene **ripetuta con `--confirm TOKEN`**. Il token deve essere lo stesso, non scaduto e per gli stessi
   argomenti, altrimenti la risposta è `CONFIRM_INVALID`. L'assistente può passare il token solo dopo il sì della persona
   (come chiede la chat è in [[assistant]]).
4. **Eseguire**.
5. **Controllare**: se la capacità ha una `postcondition`, l'host chiama una capacità *read* e confronta
   (`verify`, `matches`); solo una capacità `read` può fare il controllo. Se il controllo fallisce la risposta diventa
   `NOT_VERIFIED`. Se il controllo non ha potuto nemmeno partire, l'
   azione è segnalata come fatta ma "non confermata", e il suggerimento dice di *non ripeterla* (una mail che probabilmente è stata inviata
   non deve mai essere inviata due volte).
6. **Registrare**, nel registro di controllo della persona `~/.local/share/falken/audit.jsonl` (`audit`). Gli argomenti segreti sono sostituiti da
   `[secret]`, e il testo libero della capacità (il parametro marcato `contentMediaType`) conserva solo i primi 60
   caratteri e la sua lunghezza (`redact`, `LOG_TEXT`). Si registrano anche una richiesta che aspetta un sì e un token rifiutato.
7. **Mostrare** una vista se la risposta ne ha una (sezione successiva).

Vale la pena conoscere due casi speciali. Una capacità marcata `risk_by_preview` (il "premi un pulsante" del browser) ha il
rischio che la sua anteprima segnala (ciò che il browser segnala è in [[falken-apps#browser-asks]]); l'
anteprima viene chiesta per prima a ogni chiamata che non porta un token, e può alzare il rischio ma mai abbassarlo. E ogni chiamata
che raggiunge il browser attraverso la `call` dell'host (anche quella che un'altra applicazione fa dentro la propria chiamata, come fa Notizie
per aprire un articolo) aggiunge un byte a un file della sessione (`note_browser_reached`). La chat confronta la sua dimensione prima
e dopo una chiamata, così sa quando un risultato può portare il testo di una pagina web.

Esiste un ingresso in più, per i programmi di OSYR e mai per l'assistente: `request_meta` di `_call` (l'argomento `meta` di {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}). Un altro comando di OSYR nello stesso processo può aggiungere chiavi al `_meta` della chiamata reale; viaggiano sullo standard input dell'applicazione, non vengono scritte nel registro di audit, e l'applicazione le legge come `app.meta`. La modalità squillo lo usa perché Mail aggiunga intestazioni `X-OSYR-Ring` a un invito di chiamata ([[calls#ring-mode]]): l'applicazione Mail le accetta solo da `_meta`, solo nella forma rigorosa e solo per una mail con un destinatario.

:::why
Il token è conservato come hash perché `pending.json` si trova nella cartella della persona, che un programma dell'assistente
potrebbe riuscire a leggere. Ciò che sta sul disco non serve a ripetere una chiamata; il vero token viaggia solo verso chi chiede alla persona.
:::

## Viste: ciò che la persona guarda {#views}

Una capacità di lettura può rispondere con una **vista**: un documento o un elenco pensato per gli occhi della persona. L'applicazione
non disegna nulla. L'host scrive un piccolo file di richiesta nella cartella della sessione
(`view-<app>.json`: quale capacità e quali argomenti), apre una finestra con
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#open_view}}, e la finestra ({{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}}) chiama di nuovo quella
capacità ogni 0,3 secondi (`POLL`), così mostra sempre il lavoro com'è adesso. La finestra è il terminale di OSYR,
`foot`, che esegue `falken.view`; disegna solo con il grassetto, l'attenuato, il corsivo e l'inverso del terminale, e mostra le immagini
come sixel (un formato di immagine per terminale) quando può. Una vista aperta tiene un lucchetto (`view_alive`), così nessun vecchio numero di
processo può sbagliare. L'assistente riceve solo i brevi `data` della risposta, non la vista.

Novità della v0.72.0: i `data` della chiamata dicono anche dove è la finestra della vista. Dopo che una vista si è aperta, l'host chiama {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#view_place}}, che interroga `desks.where_view` di OSYR ([[the-box#desktops]]) e aggiunge `desktop`, `screen` e `desktop_shown` ([[glossary#place]]); senza sway o senza OSYR non aggiunge nulla.

`osyr <app> hide` chiude la finestra. Una finestra che va in crash lascia il suo traceback in `~/.local/state/falken/views.err`
(`error_file`); oltre 64 KB (`ERR_MAX`) il file viene spostato in `views.err.old` e ne inizia uno nuovo.

## Annullare {#undo}

Ogni risposta riuscita può portare un `undo`: la chiamata che annulla l'azione. L'host lo conserva nella voce del registro.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#undo}} trova l'ultima azione andata bene, che ha un `undo` e non era
già stata annullata (`last_undoable`), e esegue quella chiamata **dalla stessa porta di qualsiasi chiamata**: se l'annullamento è a sua volta
una cancellazione, si chiede alla persona. Chiedere di nuovo annulla quella prima. Quando la chiamata viene dalla chat, `OSYR_CHAT_SESSION`
tiene separate le conversazioni: "annulla" in una chat non annulla mai la modifica di un'altra chat. Da un terminale non c'è
sessione, e l'annullamento prende l'ultima modifica.

## Dalle capacità ai comandi `osyr` {#commands}

L'assistente e la persona usano le applicazioni come normali comandi `osyr`: `osyr notes add ...`, `osyr agenda list`.
Lo fa {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}}. I comandi **non** sono nel parser di [[osyr-cli]]; il
dispatcher in `cli.py` vede che la prima parola è un'applicazione installata (`names()`) e chiama
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}.

Niente in `falkencli.py` conosce alcuna applicazione. Dallo schema di ogni capacità costruisce:

- la **riga d'uso** (`usage`): gli argomenti obbligatori in ordine, quelli facoltativi come `--name value`;
- il testo che il modello legge (`command_lines`), con le `instructions` proprie dell'applicazione;
- due comandi che ogni applicazione riceve dall'host: `undo` e (se ha una vista) `hide`.

Un testo libero (il parametro il cui schema ha `contentMediaType`) va per ultimo, tra virgolette, oppure a parte in `--text` per testi lunghi
con virgolette o righe. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#parse}} legge ciò che un modello piccolo scrive in modo approssimativo: una
frase tra virgolette è un solo argomento, le parole senza virgolette si uniscono in uno, un numero va dove serve un numero, un elenco è
accettato come JSON o come una sola parola. Quando le parole si possono leggere in **due** modi rifiuta e dice come scriverle
(`readings`); non tira mai a indovinare.

Tre comandi sono solo per la persona: `osyr mail account` (chiede una password senza mostrarla, e rifiuta con
`USER_ONLY` quando non c'è un terminale o si usa `--json`) e `history_clear` e `history_pause` del browser
(`PERSON_ONLY`). L'assistente non deve mai chiedere nella chat la password della mail.

`osyr mail account` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/mail/mail_account.py}}) fa le sue domande nella lingua della persona, in tutte e sette (`T`); la lettera del sì è quella locale (`s`, `o`, `j`, `y`) e `y` vale sempre. I messaggi di errore del server di posta restano in inglese. In Documenti, `documents.new` da una nota inizia il documento con la riga del titolo della nota, se ne ha una (`'# '`), ed elenca le parti numerate nella risposta (`part_numbers`, fino a 40 parti), così una modifica successiva nomina la parte giusta. Quando una parte riscritta di un documento o di una nota conserva al massimo un quarto delle parole della vecchia (`lost_words`), la risposta aggiunge un solo suggerimento per annullare. Il consiglio di Fogli per sommare solo alcune righe (non c'è `SUMIF`): una colonna di `IF(...)` e un `SUM` di essa.

Alcune risposte brevi sono state rese più chiare: l'elenco della posta dice «, none unread» quando nulla è da leggere; l'annullamento di Fogli nomina le celle in errore del foglio ripristinato (al massimo 10, poi «and N more»); e Agenda legge un mese da solo («dicembre», «dicembre 2026») come la fine di una ripetizione all'ultimo giorno di quel mese (`month_end`).

`find_event` di Agenda (`agenda_app.py`) agisce su un appuntamento solo quando **tutte** le parole della richiesta sono nel suo titolo; le parole di giorno e ora («la cena con Ana venerdì») non sono parole del titolo, e un giorno detto così è letto come il giorno. Quando coincidono solo alcune parole non si cambia né si cancella nulla: la risposta è `NOT_FOUND` con gli appuntamenti più vicini in `next`. `find` di Posta si ferma dopo le `MAX_FIND_SCAN` (3000) mail più recenti di una cartella e lo dice, nominando le cartelle, senza suggerire «un'altra data»; l'elenco della posta dice quante mail dell'intera cartella sono da leggere quando differisce da quelle elencate (così «, none unread» non può più nascondere una mail vecchia non letta).

Come queste capacità diventano gli strumenti dell'assistente in un turno di chat è in [[assistant]]; anche che cosa fa il sì/no della finestra è
lì. Questo capitolo si ferma alla risposta dell'host.

## Il browser {#browser}

L'applicazione del browser ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) è la più delicata, perché lavora nel browser della persona stessa, OSYR Browser, con gli account in cui ha fatto l'accesso. OSYR Browser è la compilazione che OSYR fa del codice di Firefox; come si installa, si avvia, si colloca e si chiude è in [[the-box#other-browser]]. Niente lo avvia con l'automazione, quindi a nessun sito viene detto che è pilotato. Questi sono i pezzi tra l'assistente e una pagina:

| Pezzo | Dove | Compito |
| --- | --- | --- |
| l'applicazione | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py}} | le capacità (`open`, `read`, `follow`, `fill`, `press`, `tabs`...), che cosa farebbe ciascuna e quanto è rischiosa |
| il collegamento | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}} | un piccolo programma in background tra l'applicazione e il browser; conserva i permessi della persona e controlla ogni richiesta ([[falken-apps#firefox]]) |
| l'host nativo | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} | avviato dal browser stesso; passa i messaggi tra l'estensione e il collegamento |
| l'estensione | {{dir:package/falken-browser-ext/}} | legge e agisce dentro una pagina, solo nella scheda che dice il collegamento |

Le regole nel codice:

- **In una pagina non si legge e non si fa nulla senza il sì della persona**, dato per una sola richiesta ([[falken-apps#grants]]). Aprire un indirizzo non ha bisogno di quel sì, leggere ciò che è arrivato invece sì.
- L'estensione **rifiuta** i campi di password, codice monouso e carta: non restituisce mai i loro valori, e riempirli è rifiutato (`SENSITIVE_FIELD`). `policy.js` decide quali campi sono. È una versione di `policy.c`, che resta come riferimento: i test danno a entrambi gli stessi dati. La persona digita un campo così nella finestra, oppure lo compila il vault delle password ([[everyday-tools#passwords]]) dopo il tasto della persona, sull'origine esatta, solo nel frame principale.
- Quando la cassaforte non trova alcuna password per il sito esatto della pagina, `browser.autofill` (`autofill` in `browser_app.py`) risponde `NO_ENTRY_FOR_SITE`. Se la cassaforte dice che ci sono voci salvate per altri indirizzi (`near_count`), il suggerimento all'assistente aggiunge solo **quante** e che la persona può vederle con `osyr passwords list` in un terminale; i nomi dei siti non vengono dati all'assistente.
- Aprire un indirizzo usa l'anteprima della capacità (`falken/address`), così il sistema può chiedere di un indirizzo che la persona non ha digitato prima che esca qualcosa.
- Scrivere in un campo conta come `send` (lo script della pagina lo legge subito), a meno che siano parole che la persona ha digitato in questa conversazione.
- Un download va in `~/Downloads` con le regole di `browser_download.py`: solo http(s), un limite di dimensione, un nome nuovo, mai un file eseguibile.
- Le cartelle proprie dell'applicazione le crea e le controlla `private_dir`: una cartella che è un link è rifiutata, e può entrarci solo il proprietario (modo 0700). Anche ogni cartella mancante lungo il percorso è creata con quel modo ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#makedirs_private}}), perché `os.makedirs` di Python dà il modo solo all'ultima.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) è il tasto Super+O: un piccolo menu dove la persona digita un indirizzo o delle parole, e poi esegue `osyr browser open`, lo stesso comando dell'assistente. Con la sua unica opzione, `--new-tab` (Super+T), aggiunge `--new-tab` a quel comando. Per la persona i due tasti finiscono allo stesso modo: un browser già in funzione riceve l'indirizzo in una scheda nuova ([[falken-apps#person-open]]).

### Leggere e agire in una pagina {#basics}

`browser read` dà il testo della pagina, tagliato a 2.200 caratteri (`READ_MAX`; il triplo con `more`), e fino a 30 link, pulsanti e campi numerati (`ITEMS_MAX`). `follow`, `fill` e `press` usano quei numeri. Il numero appartiene a un documento di una scheda: se la persona ha cambiato scheda, o la pagina è un'altra, la risposta è `NO_SUCH_ITEM` («leggi di nuovo») e non si tocca nulla.

- **`press`** guarda prima. La sua anteprima dice che cosa farebbe il pulsante, con ogni campo che un modulo invierebbe, e riceve dalla pagina un *ticket*. La pressione vera porta quel ticket, e il lettore della pagina la fa solo se l'elemento è ancora quello mostrato dall'anteprima. Un modulo con più di 30 campi (`FIELDS_SHOWN`) è rifiutato con `TOO_MANY_FIELDS`: lo preme la persona.
- **`follow`** apre l'indirizzo che è stato mostrato alla persona. Se nel frattempo il link è cambiato, la risposta è `PAGE_CHANGED`.
- **`open`** non scrive mai sopra una scheda in cui l'assistente non può agire: ne crea una nuova. Quando la pagina è stata aperta ma non si può ancora leggere, la risposta lo dice e porta `grant`, e allora la chat chiede alla persona.
- **`back`, `forward`, `reload`** e i cambi di scheda sono operazioni del browser stesso, mai della pagina.
- **Segnalibri e cronologia.** I segnalibri sono `~/Bookmarks.html`, un formato che altri browser importano. La
  cronologia in cui cercano gli strumenti è un piccolo file loro (`history.tsv`) con le pagine a cui un comando è
  passato e che ha potuto anche leggere nella stessa chiamata (`open`, `follow`, `back`, `forward`, `reload`). Una
  pagina aperta dalla persona, o letta in seguito con `browser read`, non viene aggiunta. Nessuna parola di ricerca, e
  nulla mentre la persona l'ha messa in pausa. `browser history` è sempre chiesto prima.

### Una chiamata, un limite di tempo {#call-time}

L'host dà a un'applicazione 30 secondi per rispondere a una richiesta, e una sola chiamata al browser può dover aspettare più volte: il collegamento, il browser, una pagina, il suo lettore. Per questo le attese che si limitano a guardare sono tagliate 25 secondi dopo l'inizio della chiamata (`CALL_WAIT`). Prima di qualcosa che cambia una pagina o il browser, `room` in {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#room}} controlla che la sua attesa intera finisca ancora prima di 28 secondi (`HARD_WAIT`). Se no, non si fa nulla, e la risposta è quella che l'azione dà già quando fallisce senza effetto, come `PAGE_NOT_ANSWERING`.

`PAGE_NOT_READY` vuol dire un'altra cosa: l'azione è stata fatta e la sua pagina sta ancora arrivando, quindi il passo successivo è `browser.read`. E quando la mancanza di tempo ha accorciato l'attesa di una pagina, una pagina che non è cambiata non viene mai data per quella nuova.

### Dove va un'apertura {#routing}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#open_}} guarda chi chiede e che cosa chiede.

| Chi apre, e che cosa | Che cosa succede |
| --- | --- |
| chiunque, senza indirizzo o solo con un nome come «Firefox» o «il browser» | si mostra OSYR Browser, avviato se serve ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_firefox}}) |
| la persona (Super+O, un link di un terminale, `osyr browser open`, il pulsante di una vista), un indirizzo | `--open` del lanciatore ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#person_open}}): avvia il browser con l'indirizzo, o lo dà a quello in funzione |
| l'assistente, un indirizzo | attraverso il collegamento; un browser chiuso è prima avviato senza indirizzo ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_started}}), e non si scrive mai sopra una scheda ripristinata |

Un browser che OSYR non ha (Chrome, Chromium, Edge, Safari) dà `NOT_ON_OSYR`, e non si cerca nulla. Con più parole («firefox download») è una ricerca. Un comando conta come dell'assistente quando sono impostate le variabili d'ambiente della chat, a meno che venga dal pulsante di una vista. Il lanciatore non accetta alcun indirizzo dall'assistente. Se l'apertura della persona raggiunge un browser in funzione a cui non si può dare l'indirizzo, il risultato lo dice (`delivered: false`).

**Restare dove è la persona.** Quando la persona ha parlato o scritto da un'altra finestra ([[voice-anywhere#away]]), la chat imposta `FALKEN_STAY=1` nell'ambiente dell'applicazione ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#quiet}} lo legge). Allora `open` non dà il focus alla finestra del browser, e un browser che deve avviare è collocato senza spostare la persona. Una chiamata con `screen` vero (la persona ha chiesto di vederlo) la sposta come prima. OSYR non può sapere se il browser ha cambiato schermo da sé, quindi il suggerimento dice di non affermare che la persona sia rimasta (`FX_STAY_HINT`). Un cambio di scheda che il browser non ha fatto fallisce con `FIREFOX_NO_SWITCH` invece di dirsi fatto.

**Dove è la finestra del browser.** `browser open` e `browser tabs` aggiungono ai dati del loro risultato il posto della finestra del browser: `desktop`, `screen` e `desktop_shown`, letti da sway da {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#desktop_fields}} (tramite `desks.where_pid`, [[the-box#desktops]]; tra più finestre, quella guardata per ultima). Senza sway, o se non c'è ancora una finestra, i campi mancano. Il motivo è una conversazione vera del 22 dicembre 2026 che chiese sei volte «dov'è il browser?» e non ebbe una parola sulle scrivanie.

### Che cosa chiede il browser {#browser-asks}

Queste domande si aggiungono al permesso di agire nella pagina ([[falken-apps#grants]]). Sono le normali domande dell'host su un'azione rischiosa, e mostrano che cosa succederà.

- **Ogni pressione è chiesta**, e così ogni casella o scelta di un modulo e ogni cambio o chiusura di scheda ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#preview_tabs}}), perché lì gli account della persona hanno l'accesso fatto. Una pressione semplice conta come `send`.
- **Ciò che dice la domanda** viene da ciò che l'elemento della pagina dice di sé ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#press_risk}}): che sembra un pagamento, o che invia, cancella, dà un permesso o ferma qualcosa.
- **Solo le parole dell'elemento stesso**: il suo testo, `aria-label`, `aria-labelledby`, `title` e l'`alt` di un'immagine al suo interno (`own` in `reader.js`), mai il titolo della pagina. `words_risk` le confronta con elenchi di parole nelle sette lingue di OSYR (`PAY_WORDS`, `DELETE_WORDS`, `STOP_WORDS`, `GRANT_WORDS`, `SEND_WORDS`), senza badare a maiuscole, accenti, caratteri invisibili e lettere dall'aspetto simile. `judged_words` aggiunge alla domanda le parole che hanno deciso quando non sono quelle in vista.
- **Pulsanti e link sono diversi.** Su un pulsante una parola conta ovunque sia. Un link è per lo più navigazione, quindi lì conta solo come azione dell'etichetta (all'inizio, o all'inizio di una sua parte; in tedesco anche alla fine). Alcune etichette intere sono innocue, come «continue reading» (continua a leggere) o l'«accept all» di un avviso sui cookie (`PLAIN_LABELS`, `LINK_PLAIN`).
- **Moduli.** Un campo carta o un indirizzo di pagamento è `spend`. Ogni altro modulo che invia è `send`, tranne un `get` allo stesso sito senza campi sensibili, che si giudica dalle parole del suo pulsante.
- **I link anche dal loro indirizzo.** `path_risk` cerca parole come delete, logout, confirm o subscribe nel percorso, in una rotta dopo `#` e in valori come `action=` (`PATH_WORDS`). Allora `follow` chiede, mostrando l'indirizzo.
- **I numeri delle schede** sono quelli dell'ultimo elenco mostrato all'assistente: se le schede sono cambiate, `switch` e `close` rispondono `TABS_CHANGED` e non si fa nulla.

Gli elenchi di parole sono parole, non comprensione: un pulsante chiamato in altro modo è chiesto come una pressione semplice. Ciò che la chat chiede sugli indirizzi web dopo la lettura di una pagina è in [[assistant#after-firefox]].

## Il collegamento con OSYR Browser {#firefox}

Il collegamento è l'unica via dall'assistente a una pagina. Ascolta su due socket in `$XDG_RUNTIME_DIR/falken/browser`, una cartella in cui può entrare solo la persona: `control.sock` per i programmi di OSYR (l'applicazione, la chat, il lanciatore, il vault) e `engine.sock` per l'host nativo del browser.

- **L'estensione** è in {{dir:package/falken-browser-ext/firefox/src/}}: id `falken-browser@osyr.org`, non ammessa nelle finestre private. `background.js` tiene aperta la porta nativa e una porta per ogni pagina che legge. **Nessuna pagina ha un suo script finché il collegamento non lo dice**: allora lo sfondo mette `policy.js`, `reader.js` e `content.js` in quella sola scheda, solo nel frame principale e solo in http(s). `rules.js` contiene i controlli come funzioni semplici perché i test possano eseguirli. Il pacchetto {{dir:package/osyr-browser-ext/}} impacchetta tutto con `firefox/pack.py` in un solo file nella cartella in sola lettura del browser stesso, `/usr/lib/osyr-browser/browser/extensions/falken-browser@osyr.org.xpi`. Una pagina che il browser conserva per «indietro» lascia la sua porta (`pagehide`) e si ricollega quando è mostrata di nuovo (`pageshow`).
- **L'host nativo** è avviato dal browser tramite il manifesto {{file:board/osyr/rootfs-overlay/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json}}, che ammette solo quell'estensione. Non ascolta su nulla: si connette verso il collegamento e trasmette un messaggio JSON in ogni direzione. Nulla di ciò che invia l'estensione è fidato: passa solo una forma conosciuta (la risposta a una richiesta ancora in attesa, l'elenco dei documenti di una scheda, una scheda andata su un altro sito), e gli indirizzi devono essere http(s). A ogni avvio rimette anche i processi del browser al loro posto per quando finisce la memoria (800, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host#browser_place}}), perché all'avvio il browser scrive 0 per il proprio processo principale ([[login-and-session#memory]]). I valori vengono solo alzati, e il registro dell'host dice `placed`, `place_kept` o `place_refused`.
- **Chi può collegarsi come host.** {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#host_peer}} accetta un processo solo se è della persona, è il Python del sistema che esegue esattamente il file dell'host con il manifesto e l'id dell'estensione, e il suo genitore è l'OSYR Browser della persona. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#browser_process}} decide quest'ultimo punto: il programma in `/usr/lib/osyr-browser`, di root e che nessun altro può scrivere, con esattamente gli argomenti che dà il lanciatore (quindi senza opzioni di debug o di automazione) e un ambiente con soli nomi impostati dal lanciatore o dal riavvio del browser stesso. `osyr-browser` è un piccolo stub che diventa `osyr-browser-bin` nello stesso processo, quindi `firefox_launched_as` accetta l'uno e l'altro.
- **Quale scheda.** Una pagina è nota come `fx.<tab>.<document>` e la sua scheda come `f<number>`. La scheda su cui lavorano gli strumenti è quella in vista nell'ultima finestra normale usata. Una finestra privata non è mai elencata né letta: se ce n'è una davanti la risposta è `OTHER_BROWSER_NO_PAGE`.
- **«Non è aperto» si dice solo quando è vero.** La regola è in {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_view}}: il browser non è aperto solo quando nessun host è collegato e il browser non è in funzione. Una risposta lenta, occupata o illeggibile è `PAGE_NOT_ANSWERING`.
- **Una scheda che resta dietro.** Il browser non cambia scheda finché una sua finestra è aperta sopra la pagina. La risposta di una scheda nuova dice se è davanti; se non lo è, `browser open` lo dice (`FX_BEHIND`), e la lettura successiva dice che mostra la scheda in vista (`FX_READ_NOT_NEW`).
- **Le password compilate restano nascoste.** Il collegamento conserva le password compilate dal vault, solo in memoria, e sostituisce ogni copia, intera o in pezzi di 4 caratteri o più, con `[hidden]` in ogni risposta (`hide_all`). Prende solo le copie tali e quali: una pagina potrebbe ancora scrivere una password codificata.
- **Il vault compila per la stessa via**, con il tasto della persona nella finestra del vault, solo nella scheda attiva dell'ultima finestra normale usata, e solo una voce dell'origine esatta di quella scheda. Il vault, lo sfondo dell'estensione (`fillCheck` in `rules.js`) e lo script della pagina controllano l'origine, ciascuno per conto suo. Il lettore messo per questo serve solo per il modulo di accesso e non dà nulla all'assistente. Ciò che fa il vault è in [[everyday-tools#passwords]].
- **Solo per lo strumento `front`**, `browser tabs` aggiunge `looked_pid`, il numero di processo del browser, quando la chat imposta `FALKEN_FRONT=1`; la chat non lo dà mai al modello ([[voice-anywhere#front-tool]]).
- **Che cosa si registra.** Il collegamento scrive parole fisse in `browser-link.log` e l'host in `browser-host.log`, mai un indirizzo, un titolo o ciò che ha detto una pagina. Un collegamento che accetta un host gli dice `{"linked": true}`; un secondo browser riceve `{"refused": "second_browser"}`, e l'host registra quel motivo una volta.

**Quanto vive il collegamento.** L'applicazione o il lanciatore lo avviano quando serve (`ensure_link`), e anche la
cassaforte delle password, per un riempimento con il browser davanti. Finisce da solo.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.busy}} dice quando ha ancora qualcosa
per cui vivere:

- il browser il cui host si è collegato per ultimo è ancora in funzione, anche nei secondi tra due host. Le password compilate restano nascoste, e un indirizzo aperto dalla persona trova un collegamento anche se l'assistente non è mai stato usato;
- vale ancora un permesso della persona: un modello lento può pensare più a lungo del tempo di inattività del collegamento tra il sì e il lavoro;
- si sta consegnando un indirizzo aperto dalla persona.

Senza nulla di questo finisce 15 secondi dopo l'ultima richiesta (`IDLE_END`). Una chiamata a uno strumento che deve avviarlo lo aspetta fino a 30 secondi (`LINK_WAIT`), ridotti a ciò che resta alla chiamata ([[falken-apps#call-time]]).

### Il permesso, chiesto ogni volta {#grants}

Non c'è alcuna impostazione che faccia entrare l'assistente nel browser. Quando un comando ha bisogno di una pagina che non può vedere, l'applicazione non fa nulla e risponde `NEEDS_GRANT`. La chat, mai l'applicazione, chiede alla persona con parole fissate da OSYR, in inglese: «Let the assistant read the page on https://example.org in OSYR Browser, for this request only?» (lasciare che l'assistente legga la pagina, solo per questa richiesta?) ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#grant_question}}). Il sito che vi compare è quello che il collegamento vede nella scheda in quel momento. Con un modello su un altro computer, la domanda aggiunge che ciò che si legge gli viene inviato. Si risponde solo con la tastiera. Un no vale per quel sito fino alla fine della richiesta.

| Tipo | Che cosa permette il sì |
| --- | --- |
| `read` | leggere quella scheda finché mostra quel sito |
| `act` | leggere, e anche premere, scrivere e passare da una pagina all'altra lì |
| `list` | vedere titolo e indirizzo di tutte le schede aperte; senza, `browser tabs` dice solo quante sono e il sito di quella davanti (l'indirizzo completo se questa richiesta può già leggere quella scheda) |

Il sì è un **permesso** (*grant*) tenuto nella memoria del collegamento e mai su disco ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.grant}}). Un permesso `read` o `act` vale per una richiesta, una scheda e un'origine (schema, host e porta), e il collegamento chiede di nuovo al browser l'origine della scheda prima di ogni uso ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.allowed}}). Finisce quando finisce la richiesta, quando la scheda va su un'altra origine, dopo 10 minuti (`GRANT_LIFE`), quando finisce la chat che l'ha chiesto, o quando se ne va l'host o il collegamento. Allora l'estensione toglie il suo lettore dalla scheda. Un sì `list` non nomina alcuna scheda: è solo per la richiesta.

**A chi si chiede e a chi no.** Il collegamento scopre chi chiede dal kernel e da `/proc`, mai da ciò che dice la richiesta ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#requester}}):

- **il comando della persona stessa**, scritto in primo piano in un terminale, senza alcun segno dell'assistente su di esso o sopra, non ha bisogno di permesso. Il lettore resta un minuto in quella scheda (`PERSON_LIFE`);
- **il vault** non ne ha bisogno nemmeno lui, ma può solo chiedere il modulo di accesso e compilarlo;
- **tutto il resto è l'assistente** e ha bisogno di un permesso.

Solo la chat può registrare un permesso (`chat_identity`). Il *ticket* della richiesta, un numero casuale, viaggia in un file in memoria che ereditano solo i programmi avviati dalla chat (`FALKEN_GRANT_FD` contiene solo il numero del file), quindi nessuna riga di comando lo mostra, e conta solo se viene da un'applicazione avviata da quella chat (`own_application`).

:::why
Un sì che durasse coprirebbe anche pagine e compiti a cui la persona non pensava quando ha risposto, con i suoi account aperti. Perciò ogni richiesta chiede di nuovo, e il sì è legato al sito nominato nella domanda.
:::

### Un indirizzo aperto dalla persona: «person-open» {#person-open}

Un indirizzo aperto dalla persona non ha bisogno di permesso: diventa una scheda nuova del browser in funzione, e non si legge nulla. Il browser gira con `--no-remote`, quindi nessun altro programma può dargli un indirizzo, e il lanciatore passa dal collegamento.

La richiesta (`{"op": "firefox", "tabs": "person-open", "url": ...}` su `control.sock`) è servita solo al lanciatore ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#launcher_peer}}): stesso utente, il Python del sistema, l'esatta riga di comando del lanciatore con proprio quell'indirizzo, e nessuna sessione della chat nel suo ambiente. Chiunque altro riceve `NOT_THE_LAUNCHER`. Poi vengono un limite di `OPENS_MAX` (8) aperture in `OPENS_WINDOW` (10) secondi (`TOO_MANY`), la regola degli indirizzi propria del collegamento (`BAD_ADDRESS`), e `HOST_GONE` quando nessun host è collegato (il lanciatore chiede di nuovo per 8 secondi al massimo, e questo non si conta due volte). Della risposta del browser si tiene solo che è andata bene o uno di un elenco fisso di codici (`OPEN_CODES`).

I test: `tests/browser_cases.py`, `tests/grant_cases.py`, `tests/browser_linkwait_cases.py`, `tests/stay_cases.py`, `tests/otherbrowser_b_cases.py` e `tests/otherbrowser_engine_cases.py`, e i controlli `[other-browser-b]` e `[browser-grants]` della suite `vm` ([[tests-and-bench]]).

## News: essere chiamato in tempo {#news}

News ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/}}) ha del lavoro da fare senza che nessuno lo chieda: prepara il riepilogo giornaliero all'ora scelta dalla persona e controlla gli avvisi. OSYR chiama il suo `tick()` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#tick}}), che restituisce gli avvisi da mostrare e non parla mai. Fino alla v0.72.0 quella chiamata avveniva ogni minuto. Ora il timer viene armato per l'ora in cui News dice che servirà di nuovo: {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#next_due}} segue le stesse regole di `tick` e dà quell'ora, o `None` quando News non ha nulla da fare (nessuna fonte, o né avvisi né riepilogo giornaliero scelti).

- **Avvisi:** `ALERT_EVERY` (45 minuti) dopo l'ultimo controllo.
- **Riepilogo giornaliero:** alla sua ora di oggi, mai prima del giorno da cui parte. Dopo un tentativo fallito il successivo è `READY_RETRY` (600 s) dopo; quando il riepilogo è pronto per il giorno, o i `READY_TRIES` (3) tentativi sono esauriti, l'ora successiva è quella del giorno dopo.
- La risposta non è mai nel passato.

Il timer lo arma `next_wake` in `remind.py` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py#next_wake}}, vedi [[everyday-tools#timed]]): il primo tra il prossimo promemoria di Agenda e l'ora di News, mai più tardi di `AGENDA_CAP` (12 ore) da adesso né prima del minuto successivo. Un News senza `next_due` torna a ogni minuto.

## L'editor per i diagrammi {#drawio}

Diagrammi conserva ogni diagramma come file `.drawio`. Per "aprilo così posso modificarlo" OSYR include l'editor draw.io,
offline: {{dir:package/drawio/}}. {{file:package/drawio/drawio.mk}} scarica i file web della release (con controllo dell'hash) ed
**elimina** ciò che non deve esserci: servlet, servizi remoti (OneDrive, plugin, PlantUML, pagine di esportazione), modelli e
tutte le lingue tranne le sette di OSYR. `PreConfig.js` e `PostConfig.js` disattivano ogni servizio remoto. L'editor è servito
su 127.0.0.1 dall'aiutante dell'applicazione Diagrammi, con una Content-Security-Policy che non gli lascia caricare nient'altro.

La pagina dell'editor la mostra una seconda copia di OSYR Browser con un profilo e una cartella personale suoi, buttati via alla fine: non si legge né si scrive nulla del browser della persona ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/diagrams/diagrams_editor.py#engine_command}}). L'aiutante è il suo proxy e rifiuta ogni altro sito. È avviata solo dentro un dominio Landlock (un recinto del kernel) che la lascia connettersi via TCP alla porta dell'aiutante e da nessun'altra parte. Senza quel recinto, o se qualcun altro potesse cambiare il programma del browser, l'editor non si apre. La barra del browser è nascosta finché la sua unica scheda è quella dell'editor. Quando finisce la memoria, questa copia è chiusa presto quanto le pagine web (`ENGINE_OOM_ADJ`, 800; [[login-and-session#memory]]). All'avvio il browser scrive 0 per il proprio processo principale, perciò, prima di chiudersi l'accesso ai file, l'aiutante avvia un piccolo programma (`place_engine`). Questo ridà 800 a ogni processo della persona che esegue un programma della cartella del browser, alcune volte mentre il motore si avvia, per circa quattro minuti, e poi termina.

Un diagramma scritto come semplici riquadri, senza dire di che tipo è, diventa un diagramma di infrastruttura quando i suoi riquadri si chiamano come tali: `plain_infrastructure()` in `diagrams_app.py` chiede almeno tre tipi di infrastruttura diversi, uno dei quali una parola che non significa altro (un firewall, un bilanciatore di carico o un riquadro chiamato DMZ). Router, switch o cloud da soli non bastano, perché «Sega -> Router -> Levigatrice» è un diagramma di flusso. Le parole dei tipi (`diagrams_kinds.py`) sono note nelle sette lingue, al singolare e al plurale.

Leggere o trovare un PDF che contiene un modulo (`pdf_is_form` in `documents_app.py`, che usa lo stesso esame di `osyr files`, con un solo budget di 20 secondi per tutti gli esami di una richiesta) aggiunge un'indicazione: è un modulo con caselle da compilare, quindi non si scrive un documento nuovo; la via sono `osyr pdf form fields` e `osyr pdf form fill`. Prima, un modello seguiva l'indicazione per copiare un documento, scriveva un nuovo `.odt` e diceva che il modulo era compilato.

## Tenere aggiornata la copia {#sync}

Falken è sviluppato nel suo repository. {{file:scripts/falken-sync.sh}} copia la libreria, l'host e le quindici
applicazioni che OSYR distribuisce in `usr/lib/falken`, rifiuta un checkout con modifiche non committate, e scrive `VERSION`
(commit e data). Lo script dice di committare entrambi insieme. Così i test, il benchmark e l'aggiornamento file per file
usano tutti questo albero così com'è, non un download.

## Come si controlla quando qualcosa va storto {#diag}

Quando una persona invia una segnalazione di problema ([[diagnostics]]), {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}} dice come funzionano le
applicazioni **senza mai dire che cosa contengono**. Ha due metà:

- `record` scrive una riga in `~/.local/state/osyr/apps.log` per ogni chiamata dell'assistente: ora, applicazione,
  capacità, codice di risultato, secondi e, se l'applicazione è andata in crash, i nomi dei file, le righe e il tipo di errore. Mai gli
  argomenti, il testo o il messaggio d'errore, che possono contenere un titolo o un nome di file.
- `collect` (eseguito tramite {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diag-apps}}) scrive la sezione `apps/` della segnalazione: per ogni
  applicazione installata, se parte e quante capacità ha; conteggi (note, eventi, brani, foto...);
  e alcuni controlli sì/no (un account di posta configurato, LibreOffice presente). Mai un nome, un titolo, un indirizzo o una mail.
  Il registro dell'host contiene le parole della persona, quindi si leggono solo i suoi campi fissi.

## Che cosa non fa {#limits}

- La conferma dell'host protegge dall'*assistente* che agisce da solo. Un comando della persona stessa in un terminale
  passa per lo stesso host e riceve la stessa risposta `CONFIRM_REQUIRED`, ma `falkencli.py` non fa lì alcuna domanda sì/no:
  la risposta in testo semplice mostra che cosa succederebbe, e il token è solo nel campo `confirm` della risposta
  `--json`.
- L'assistente legge o agisce in una pagina di OSYR Browser solo con il sì della persona per quella richiesta; aprire un indirizzo non ne ha bisogno. Il collegamento distingue i programmi della persona da quelli dell'assistente da ciò che mostra il kernel. Un programma della persona stessa che imiti il lanciatore, la chat o il vault è fuori da ciò che questo protegge.
- Un'applicazione è codice fidato dell'immagine. L'host non la mette in una sandbox; la regola è che fa ciò che dichiara.
- Il rischio lo dichiara ogni applicazione; l'host le crede (tranne per `risk_by_preview`, dove decide l'anteprima).
