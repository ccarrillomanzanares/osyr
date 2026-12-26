---
id: falken-apps
title: Le applicazioni Falken
short: App Falken
summary: Note, Agenda, Mail, il browser e le altre: come un'applicazione dichiara le capacità, come diventano comandi e strumenti, a chi si chiede il permesso, le viste e l'annullamento.
commit: 17149501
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

Il browser ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) è l'applicazione più delicata. Il motore è `cog`
(WPE WebKit), avviato senza automazione così ai siti non viene detto che è pilotato. Ogni scheda è una finestra nello spazio di lavoro 2. L'
assistente legge e agisce tramite una **estensione web** che gira dentro ogni pagina, pacchetto
{{dir:package/falken-browser-ext/}} (codice C; `policy.c` è testato a parte da `test_policy.c`). Le regole nel codice:

- Il processo della pagina si collega a un socket della cartella della sessione, e il collegamento
  ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}}) riconosce ogni pagina dalla parola del kernel stesso per il suo processo
  (`SO_PEERCRED`), legata alla sua scheda, così una pagina può parlare solo per sé.
- L'estensione **rifiuta** i campi di password, codice monouso e carta (`falken_sensitive`, `falken_card` in
  `policy.h`): non restituisce mai i loro valori, e riempirli è rifiutato. La persona li digita nella finestra,
  oppure il portachiavi delle password li compila ([[everyday-tools]]) dopo la chiave della persona, sull'origine esatta, solo nel frame principale.
- Quando la cassaforte non trova alcuna password per il sito esatto della pagina, `browser.autofill` (`autofill` in `browser_app.py`) risponde `NO_ENTRY_FOR_SITE`. Se la cassaforte dice che ci sono voci salvate per altri indirizzi (`near_count`), il suggerimento all'assistente aggiunge solo **quante** e che la persona può vederle con `osyr passwords list` in un terminale; i nomi dei siti non vengono dati all'assistente.
- Aprire un indirizzo usa l'anteprima della capacità (`falken/address`), così il sistema può chiedere di un indirizzo che la
  persona non ha digitato prima che esca qualcosa.
- Scrivere in un campo conta come `send` (lo script della pagina lo legge subito), a meno che siano parole che la persona ha digitato in
  questa conversazione.
- Un download va in `~/Downloads` con le regole di `browser_download.py`: solo http(s), un limite di dimensione, un nome nuovo, mai un
  file eseguibile.
- cog è patchato (`package/falken-browser-ext/cog/`, applicate in ordine da `external.mk`): `0001` permette al processo della
  pagina, in sandbox, di leggere la cartella del link; `0002` e `0003` danno alla finestra il suo titolo e il suo indirizzo e fanno dei
  popup di una pagina viste a sé; `0005` scrive il piccolo file che la barra delle schede legge e aggiunge i tasti delle schede ([[falken-apps#tabbar]]); `0006` aggiunge Ctrl+T, il menu degli indirizzi per una nuova scheda; `0007` segna una scheda che tiene un sì a un certificato, perché non venga addormentata; `0008`–`0010` sono le basi ([[falken-apps#basics]]); `0004` aggiunge `--client-certificate-helper`. Quando un sito chiede un certificato client TLS,
  WebKit emette `authenticate` nel processo di cog stesso (il processo della pagina non c'entra); la patch, tramite un gancio di
  emissione che copre ogni vista e ogni popup, interroga l'helper che il browser le passa (quello del vault delle password,
  [[everyday-tools]]), una richiesta alla volta, e consegna a WebKit il certificato che risponde, oppure nessuno (l'handshake
  prosegue senza). Un sì viene ricordato per quell'host e quella porta finché il vault resta sbloccato; un no o qualunque altra cosa
  per dieci minuti; al massimo cinque finestre per scheda, qualunque siano l'host o la porta. Un cog senza patch annulla un
  caricamento simile.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) è il tasto Super+O: un piccolo menu dove la persona digita un indirizzo
o delle parole, poi esegue `osyr browser open`, lo stesso punto d'ingresso dell'assistente (quale browser apre: [[falken-apps#routing]]). Quando è stato avviato da una finestra del browser Falken, imposta `OSYR_BROWSER_KEEP=cog`, e la barra delle schede fa lo stesso ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-tabbar}}): ciò che si digita lì resta lì. Con la sua unica opzione, `--new-tab` (Super+T, Ctrl+T in una finestra del browser, il "+" della barra delle schede), il menu si apre vuoto, senza nulla di alcuna finestra, e ciò che si digita si apre in una nuova scheda (`osyr browser open --new-tab`).

### Una chiamata, un limite di tempo {#call-time}

L'host dà a un'applicazione 30 secondi per rispondere a una richiesta, e una sola chiamata al browser può dover aspettare più volte: il collegamento, una finestra, una pagina, il suo lettore. Per questo le attese che si limitano a guardare sono tagliate 25 secondi dopo l'inizio della chiamata (`CALL_WAIT`). Prima di qualcosa che cambia una pagina o il browser, `room` in {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#room}} controlla che la sua attesa intera finisca ancora prima di 28 secondi (`HARD_WAIT`). Se no, non si fa nulla, e la risposta è quella che l'azione dà già quando fallisce senza effetto, come `PAGE_NOT_ANSWERING` o `BROWSER_NOT_OPEN`.

`PAGE_NOT_READY` vuol dire un'altra cosa: l'azione è stata fatta e la sua pagina sta ancora arrivando, quindi il passo successivo è `browser.read`. Anche `open`, `follow`, indietro, avanti e ricarica rispondono così quando il lettore di pagine del browser Falken non ha risposto in tempo, a meno che il motore sia terminato (`BROWSER_NOT_OPEN`). E quando la mancanza di tempo ha accorciato l'attesa di una pagina, una pagina che non è cambiata non viene mai data per quella nuova.

### A quale browser va un'apertura {#routing}

*Novità della v0.76.0.* Una volta installato, Firefox è «il browser» ([[the-box#other-browser-main]]), e
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#open_}} instrada ogni apertura. Senza Firefox,
con `OSYR_BROWSER_KEEP=cog`, o quando Firefox non si può usare, fa come prima il browser Falken.

| Chi apre, e che cosa | Dove va |
| --- | --- |
| chiunque, nessun indirizzo o solo il nome dell'altro browser | viene mostrato Firefox, avviato se serve ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_firefox}}) |
| la persona (Super+O, un link di un terminale, `osyr browser open`, il pulsante di una vista), un indirizzo | `--open` del lanciatore ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#person_open}}), in entrambi gli stati dell'impostazione qui sotto |
| l'assistente, un indirizzo, impostazione attiva | Firefox, attraverso gli strumenti; se è chiuso viene prima avviato senza indirizzo ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_started}}), e una scheda ripristinata non viene mai sovrascritta |
| l'assistente, un indirizzo, impostazione spenta | il browser Falken: Firefox non accetta alcun indirizzo dall'assistente |

Un comando conta come dell'assistente quando le variabili d'ambiente della chat sono impostate, a meno che venga dal pulsante di
una vista. Se l'apertura della persona raggiunge un Firefox in esecuzione a cui non si può dare l'indirizzo, il risultato lo dice
(`delivered: false`).

**Restare dove sta la persona.** Quando la persona ha parlato o scritto da un'altra finestra ([[voice-anywhere#away]]), la chat
imposta `FALKEN_STAY=1` nell'ambiente dell'applicazione. `quiet()` in
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#quiet}} fa allora sì che `open`, `tabs` e
`follow --new-tab` mettano una scheda nuova o cambiata nell'area di lavoro 2 senza spostare la persona (`switch=False`), e il
risultato lo dice (`STAY_HINT`). Una chiamata con `screen` vero (la persona ha chiesto di vederlo) la sposta come prima. Per Firefox
OSYR non può sapere se Firefox ha spostato lo schermo da sé, e il suggerimento dice di non affermare che la persona è rimasta dov'era. Un cambio di
scheda in Firefox che Firefox non ha fatto fallisce con `FIREFOX_NO_SWITCH` invece di dire fatto.

**Dove è la finestra del browser** (v0.72.0). `browser open` e `browser tabs` aggiungono ai dati del loro risultato il posto della finestra in vista: `desktop`, `screen` e `desktop_shown`, letti da sway da {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#desktop_fields}} (tramite `desks.where_pid`, [[the-box#desktops]]; tra più finestre di un processo, quella guardata per ultima). Una nuova scheda di cog la mette sulla scrivania 2 una regola di sway, quindi dopo un open o un cambio la finestra viene riletta fino a `PLACE_SETTLE` (1 s) finché è lì, e il posto detto è quello in cui resta. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#with_place}} lo fa per i risultati di `tabs`. Senza sway, senza ancora una finestra, o con una scheda dietro a quella in vista, i campi vengono omessi. Il motivo è una conversazione reale del 22 dic 2026 che ha chiesto sei volte «dov'è il browser?» senza ricevere una parola sulle scrivanie.

**Dove si trova la persona.** La finestra non ha una barra propria: la piattaforma Wayland di cog mantiene per sempre il titolo "Cog", quindi
una seconda patch a cog ({{file:package/falken-browser-ext/cog/0002-window-title-and-address.patch}}, applicata da
`external.mk` come la prima) imposta il titolo di ogni finestra `falken-browser.*` a partire dalla vista stessa:
`<sito> | <titolo della pagina>`. Il sito è l'host dell'indirizzo del motore stesso, sempre per primo (uno lungo viene tagliato da
sinistra, così la sua fine resta), con "(non sicuro)" dopo di esso per http semplice; il titolo della pagina viene normalizzato e ridotto a
lettere, cifre e punteggiatura semplice, poi tagliato a 60 caratteri, così una pagina non può imitare il sito o il
separatore. Una vista senza indirizzo web dice "(nessun sito)". La barra delle schede propria del browser ([[falken-apps#tabbar]]) mostra questo titolo per ogni scheda, e
sway disegna la barra del titolo; solo una pagina a
schermo intero DOM le nasconde. Indietro, avanti e ricarica sono i tasti di cog stesso (Alt+Sinistra, Alt+Destra, F5). La patch aggiunge Ctrl+L, che avvia
`osyr-web-prompt` con l'id della finestra e l'indirizzo del motore nel suo ambiente: l'etichetta del prompt è il sito
("(non sicuro)" dopo http), l'indirizzo intero è la prima voce del menu sul suo standard input (mai su una riga di
comando), e ciò che viene digitato si apre nella scheda di quella finestra. Il codice del titolo viene compilato a parte da
`tests/browser_cases.py` (`tests/data/cog_title_test.c`).

**Le finestre che apre una pagina.** cog caricava ogni nuova finestra richiesta da una pagina nella vista della pagina stessa, il che rompe i popup di
accesso: l'ultima pagina di Google invia la sua risposta a `window.opener`, e non ce n'era uno. Una terza patch
({{file:package/falken-browser-ext/cog/0003-page-opened-windows-as-related-views.patch}}) risponde al segnale `create` di WebKit
nella piattaforma Wayland di cog: una finestra aperta dallo script di una pagina diventa una vista a sé, creata con
`related-view` (la sessione, le impostazioni, i filtri di contenuto e le politiche di chi l'ha aperta), mostrata sopra nella stessa finestra,
perché un popup deve vivere nel processo di chi l'ha aperto e ogni scheda è un cog con una finestra. Ogni vista ha il proprio
exportable; i frame di una vista non in mostra vengono restituiti subito, e un exportable viene liberato solo quando WebKit e il
compositor hanno entrambi finito. `window.close()`, Ctrl+W o la chiusura della finestra mostrano di nuovo chi l'ha aperta. Nessuna finestra
si apre senza il clic o il tasto della persona, al massimo 3 per scheda, un popup nega ogni permesso, e un
link `target=_blank` si carica ancora sul posto (un modulo `target=_blank` apre un popup, quindi il suo POST arriva). Una nuova vista resta nascosta finché
non è pronta da mostrare; una non pronta in 5 secondi viene chiusa. Alle viste viene detto quando sono nascoste, quindi `document.visibilityState` è vero e
l'`hello` del lettore dice `shown`: `browser_app.pages()` mette per prima la pagina che il motore mostra, e l'assistente
agisce sul popup finché è visibile. Il titolo, i tasti, indietro, avanti e ricarica seguono la vista in mostra; un indirizzo
aperto tramite il controllo remoto di cog chiude prima i popup. Una vista che passa in mostra riceve un buffer semplice finché non
disegna; una scheda la cui pagina si chiude da sola chiude i suoi popup e termina. `tests/browser_cases.py` legge la patch; il controllo vm `browser-popup` esegue un popup
che parla con chi l'ha aperto.

### Selezionare, gli appunti, inviare file {#basics}

Tre patch fanno fare a cog ciò che fa qualsiasi browser.
`0008` ({{file:package/falken-browser-ext/cog/0008-pointer-buttons-and-modifiers.patch}}) mette i pulsanti premuti e i modificatori della tastiera in ogni evento del puntatore (l'originale
confrontava il pulsante con numeri sbagliati, quindi trascinare non selezionava mai il testo) e prende la posizione
del puntatore dal suo evento di entrata. `0009` ({{file:package/falken-browser-ext/cog/0009-desktop-clipboard.patch}}) collega la pagina agli appunti della scrivania (il
`wl_data_device` di Wayland): gli appunti propri di WebKit sono una tabella dentro il processo di cog, tenuta vuota.
Al Ctrl+V della persona, cog legge gli appunti della scrivania e li invia all'estensione web come messaggio utente;
l'estensione (`on_user_message` in `extension.c`) dà all'elemento con il focus un evento `paste` con il testo, o
un'immagine PNG come file. Una pagina può **scrivere** negli appunti solo come risultato di un clic, Invio, Spazio o tasto di copia della persona nella
scheda in vista, e solo la prima scrittura che arriva a cog entro 10 secondi da quel gesto esce (prima del 21 dicembre
2026 cog aspettava un secondo, e il pulsante "copia" di una pagina occupata diceva "copiato" mentre non usciva nulla). La copia è solo
testo, al massimo 100.000 caratteri, e mostra un avviso del desktop "Copied from <site>" senza nulla del contenuto. Il
`browser press` dell'assistente non conta mai come gesto della persona. Uno script della pagina, da solo, non li legge mai. WPE WebKit esegue
Ctrl+C e Ctrl+A solo nei campi, quindi dopo quei tasti l'estensione dice se cog deve eseguire il Copia o il Seleziona
tutto del motore stesso. `0010` ({{file:package/falken-browser-ext/cog/0010-file-chooser.patch}}) risponde al pulsante file di una pagina con `osyr-file-pick` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-file-pick}}), un menu
con l'aspetto della persona. Elenca la cartella personale e i dischi USB, mai nomi nascosti né i luoghi che nomina
`zones.hidden()`, e mostra il percorso completo di ogni file prima che parta. Stampa i percorsi scelti, e cog dà alla
pagina solo file normali. Il registro del motore dice cos'è successo con parole fisse, mai contenuti né nomi.
Il mondo isolato dell'estensione è in ogni frame, quindi ciò che si incolla va al frame che ha il focus, di qualunque
sito sia; un tasto tenuto incolla una volta. Una casella spuntata, una scelta fatta o un file dato segnano la scheda
come "typed", così non viene addormentata ([[falken-apps#tabbar]]).

### Che cosa chiede il browser {#browser-asks}

Il browser decide il rischio di una pressione o di un link da ciò che l'elemento della pagina dice di sé ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#press_risk}}).

- **Solo le parole dell'elemento stesso**: il suo testo, `aria-label`, `aria-labelledby`, `title` e l'`alt` di un'immagine al suo interno (`own` in `reader.js`), mai il titolo della pagina. `words_risk` le confronta con elenchi di parole nelle sette lingue di OSYR (`PAY_WORDS`, `DELETE_WORDS`, `STOP_WORDS`, `GRANT_WORDS`, `SEND_WORDS`), senza badare a maiuscole, accenti, caratteri invisibili e lettere dall'aspetto simile. `judged_words` aggiunge alla domanda le parole che hanno deciso quando non sono quelle in vista.
- **Pulsanti e link sono diversi.** Su un pulsante una parola conta ovunque sia. Un link è per lo più navigazione, quindi lì conta solo come azione dell'etichetta (all'inizio, o all'inizio di una sua parte; in tedesco anche alla fine). Alcune etichette intere sono innocue, come «continue reading» (continua a leggere) o l'«accept all» di un avviso sui cookie (`PLAIN_LABELS`, `LINK_PLAIN`).
- **Moduli.** Un campo carta o un indirizzo di pagamento è `spend`. Ogni altro modulo che invia è `send`, tranne un `get` allo stesso sito senza campi sensibili, che si giudica dalle parole del suo pulsante. Un pulsante senza nessuna di queste parole è `modify`.
- **I link anche dal loro indirizzo.** `path_risk` cerca parole come delete, logout, confirm o subscribe nel percorso, in una rotta dopo `#` e in valori come `action=` (`PATH_WORDS`). Allora `follow` chiede, mostrando l'indirizzo.
- **In Firefox si chiede di più**, perché lì gli account della persona hanno l'accesso fatto ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#on_firefox}}): ogni pressione, ogni casella o scelta di un modulo, e ogni cambio o chiusura di scheda ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#preview_tabs}}).
- **I numeri delle schede** sono quelli dell'ultimo elenco mostrato all'assistente: se le schede sono cambiate, `switch` e `close` rispondono `TABS_CHANGED` e non si fa nulla.

Gli elenchi di parole sono parole, non comprensione: un pulsante chiamato in altro modo è un semplice pulsante. Ciò che la chat chiede sugli indirizzi web dopo la lettura di una pagina in Firefox è in [[assistant#after-firefox]].

## L'altro browser, Firefox {#firefox}

L'assistente può lavorare anche nell'altro browser (il Firefox di Mozilla, [[the-box#other-browser]]), ma solo quando la persona lo attiva. L'impostazione è `browser.engine.firefox`, spenta di default, tenuta in `~/.local/share/falken/browser/engine.conf` (una cartella che né la scatola né gli strumenti per i file vedono). {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#firefox_on}} la considera attiva solo quando quel file è un file normale della persona stessa che nessun altro può scrivere, lungo al massimo 4.096 byte, e l'ultima riga su questa impostazione dice `on`. La persona la cambia con `osyr browser engine firefox on` oppure `off`; `osyr browser engine` da solo mostra lo stato. Questo comando è solo suo: `falkencli.py` risponde `USER_ONLY` quando arriva con `--json` o senza terminale, e `osyr-chat` rifiuta qualsiasi parola in più dopo `browser engine` ([[assistant]]), perché una pagina potrebbe convincere l'assistente ad ampliare la propria portata. Con l'impostazione spenta gli strumenti dell'assistente non toccano Firefox e funzionano come prima; l'unica cosa che resta è che un indirizzo aperto dalla persona raggiunge un Firefox in esecuzione ([[falken-apps#person-open]]).

- **L'estensione** è in {{dir:package/falken-browser-ext/firefox/src/}}: id `falken-browser@osyr.org`, niente finestre private, uno script di sfondo che tiene aperta una porta nativa e una porta per pagina. In ogni pagina con indirizzo http(s) (solo il frame principale) girano `policy.js` (un porting di `policy.c`, quindi si rifiutano gli stessi campi di password, codice e carta), `reader.js` (lo stesso file usato dall'estensione di cog) e `content.js`. `rules.js` tiene i controlli come semplici funzioni, così i test possono eseguirli. `firefox/pack.py` li impacchetta in un unico file, `/usr/share/osyr/firefox/falken-browser.xpi`, che la policy dell'altro browser installa ([[the-box#other-browser]]). Una pagina che Firefox tiene per «indietro» lascia andare la sua porta (`pagehide`) e si ricollega quando viene mostrata (`pageshow`), così una scheda non ha mai un secondo documento muto. Il `create` dello sfondo porta la scheda nuova davanti e risponde se Firefox dice che è davanti; se non lo è, `browser open` lo dice (`FX_BEHIND`). L'apertura legge la scheda nuova tramite il suo id; la lettura successiva dice che mostra la scheda in vista (`FX_READ_NOT_NEW`), e gli elementi numerati restano legati all'ultimo documento letto (`NO_SUCH_ITEM`, «leggi di nuovo»). Poiché quella finestra di benvenuto è spenta, una scheda nuova di norma passa davanti; i suggerimenti «resta dietro» sono il ripiego per qualsiasi altra finestra propria del browser.
- **L'host nativo**, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}}, è avviato da Firefox stesso tramite il manifesto {{file:board/osyr/rootfs-overlay/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json}}, che permette solo quell'estensione. Non ascolta da nessuna parte: si collega verso l'esterno al collegamento e inoltra un messaggio JSON per verso. Tutto ciò che l'estensione invia è trattato come non fidato: passano solo una forma nota, una risposta a una richiesta ancora in attesa o un elenco di documenti, e gli indirizzi devono essere http(s).
- **Il collegamento** riceve un terzo socket, `engine.sock`, nella stessa cartella privata degli altri. `host_peer` accetta un processo solo se ha l'id utente della persona, è il Python di sistema che esegue esattamente il file dell'host con il manifesto e l'id dell'estensione come argomenti, e il suo genitore è il Firefox della persona: un programma in `/home/.osyr/firefox` posseduto solo dall'account dell'installatore, avviato con esattamente gli argomenti che dà il lanciatore. Il file `firefox` di Mozilla è un piccolo stub che diventa `firefox-bin` nello stesso processo, quindi `firefox_launched_as` accetta il programma così com'è, oppure lo stub accanto al suo `firefox-bin`. Una pagina di Firefox si chiama `fx.<scheda>.<documento>`, la sua scheda `f<numero>`, e il collegamento maschera ciò che la cassaforte ha compilato come per cog. Mentre l'impostazione è spenta lo stesso host è accettato solo per aprire indirizzi ([[falken-apps#person-open]]).
- **Quale browser.** Il collegamento segue gli eventi di finestra di sway (`Link.focus_event`) per sapere quale finestra di browser la persona ha guardato per ultima. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#in_use}} sceglie il browser una volta per chiamata a uno strumento: Firefox quando è stato l'ultimo guardato, cog quando lo è stato cog e ha una scheda, altrimenti quello che ha una scheda: prima cog, oppure prima Firefox una volta che è «il browser» (v0.76.0). Una chiamata marcata `OSYR_BROWSER_KEEP=cog` ottiene sempre cog. La regola che comanda è in {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_view}}: solo due cose significano cog, l'impostazione spenta, o nessun host collegato mentre Firefox non era l'ultimo guardato. Tutto il resto (una risposta lenta, occupata o illeggibile, o Firefox guardato per ultimo senza host) fallisce con un codice come `PAGE_NOT_ANSWERING`, e lo strumento **non passa mai a cog**. Firefox davanti senza pagina di una finestra normale dà `OTHER_BROWSER_NO_PAGE`. La prima chiamata a uno strumento avvia il collegamento e lo aspetta fino a 30 secondi (`LINK_WAIT`), ridotti a quanto resta a quella chiamata ([[falken-apps#call-time]]), ma smette di aspettare appena risponde; se il collegamento sta ancora partendo quando il tempo finisce, la risposta è `PAGE_NOT_ANSWERING`, non «il collegamento non è partito».
- **Nomi.** `browser open` con solo il nome di un browser non è una ricerca sul web: `browser_name_only` risponde `OTHER_BROWSER` per Firefox e `NOT_ON_OSYR` per Chrome, Edge o Safari, e il suggerimento dice di aprirlo con `app run Other browser`. Con più parole («firefox download») resta una ricerca. Una volta che Firefox è «il browser» (v0.76.0), il solo suo nome mostra invece Firefox ([[falken-apps#routing]]).
- **L'impostazione è della persona.** `osyr browser engine firefox on|off` è rifiutato a un programma (nessun terminale). Nella chat l'assistente può chiederlo, e la persona risponde a una domanda le cui parole sono fisse in OSYR ([[assistant#tools]]); solo il suo sì scrive l'impostazione.
- **Il collegamento dice cosa ha fatto; l'host lo registra soltanto.** Novità della v0.72.0. Un collegamento che accetta un host gli manda la riga `{"linked": true}` (`HOST_LINKED`), e uno che lo rifiuta, `{"refused": WHY}` con una parola fissa (`refuse_word`; `second_browser`, ormai l'unico rifiuto che incontra il Firefox proprio della persona). L'host ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host#link_word}}, `Host.read_link`) registra `linked` quando sente `{"linked": true}` o la prima richiesta del collegamento, `refused` con il motivo (per esempio `link_second_browser`; una volta, finché un collegamento non riprende l'host) quando sente un rifiuto, e un collegamento che si chiude subito senza dire nulla (il collegamento che riparte, un programma che non è il collegamento) come un solo `dropped` con `link_closed`, mai come un rifiuto. Prima, l'host registrava `linked` e `unlinked` ogni due secondi con l'impostazione spenta, e poi un solo `unlinked` con `refused`.
- **La cassaforte compila anche lì**, con l'impostazione attiva, con il tasto della persona nella finestra della cassaforte, solo nella scheda attiva della normale finestra di Firefox guardata per ultima, nel suo documento principale, e solo una voce esattamente dell'origine di quella scheda ([[everyday-tools#passwords]]). La password va cassaforte, collegamento, host, background, script della pagina e campo solo in memoria; il percorso `fill` del collegamento e l'host passano i rifiuti come codici e mascherano ogni risposta. L'origine è controllata tre volte con fatti freschi: dalla cassaforte, dal background dell'estensione (`tabs.get`: attiva, non privata, nell'ultima finestra normale con il fuoco) e dallo script della pagina. Una finestra privata non viene mai elencata, letta o compilata: con una davanti la cassaforte rifiuta. Quando davanti c'è la finestra della cassaforte stessa (Super+P), la compilazione è per la finestra a fuoco subito prima, e un rifiuto ora porta una breve parola che dice quale controllo ha rifiutato, solo in `passwords.log` (v0.72.0; vedi [[everyday-tools#passwords]]). Dopo una compilazione valgono le stesse regole di cog (lo stesso lettore, la stessa mascheratura, la stessa domanda di invio). Novità della v0.72.0: la finestra che il riempimento segue viene cercata solo nello spazio di lavoro della finestra propria del vault, e solo se quella finestra è davvero del vault; e un collegamento che non è quello proprio di OSYR dà il rifiuto `LINK_NOT_OURS`, mai «il browser non è aperto» (dettagli in [[everyday-tools#passwords]]).
- **Solo per lo strumento `front`**, `browser tabs` aggiunge `engine`, `firefox` e `looked_pid` quando la chat imposta `FALKEN_FRONT=1`, e la chat li toglie prima che qualcosa arrivi al modello ([[voice-anywhere#front-tool]]).

### Un indirizzo aperto dalla persona: «person-open» {#person-open}

*Novità della v0.76.0.* Con l'impostazione spenta, il collegamento rifiutava l'host di Firefox. Ora lo accetta
**solo per aprire** ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#OpenOnlyHost}}), così che un indirizzo aperto dalla persona possa diventare una nuova scheda
nel Firefox già in esecuzione. L'host di sola apertura è tenuto a parte (`Link.opener`, mai `Link.host`): ogni altra
richiesta risponde come se non ci fosse alcun host, gli si può chiedere solo di creare una scheda, e di ciò che manda si
legge solo la risposta a quella richiesta, conservata come ok o come uno di un elenco fisso di codici (`OPEN_CODES`). Le
altre righe, come gli elenchi delle pagine dell'estensione con i loro indirizzi, vengono scartate senza essere analizzate.
Non tiene in vita il collegamento. Quando l'impostazione cambia, l'host viene lasciato e si ricollega nell'altra modalità.

La richiesta (`{"op": "firefox", "tabs": "person-open", "url": ...}` su `control.sock`) è servita, in entrambi gli stati
dell'impostazione, solo al lanciatore dell'altro browser
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#launcher_peer}}): stesso utente, il Python di sistema, l'esatta riga di comando del lanciatore con proprio
quell'indirizzo, e nessuna sessione di chat nel suo ambiente. Chiunque altro ottiene `NOT_THE_LAUNCHER`. Seguono un
limite di `OPENS_MAX` (8) aperture in `OPENS_WINDOW` (10) secondi (`TOO_MANY`), la regola sugli indirizzi del
collegamento stesso (`BAD_ADDRESS`), e `HOST_GONE` quando nessun host è collegato (il lanciatore richiede di nuovo, e non
viene contato due volte). Un programma dello stesso utente potrebbe imitare il lanciatore o semplicemente eseguirlo:
quello che ottiene è un indirizzo aperto, come quando Firefox è chiuso, e niente di Firefox.

## La barra delle schede del browser {#tabbar}

Il layout a schede di sway sapeva mostrare solo i titoli delle finestre, e non distingueva un popup di accesso da una pagina. Perciò il browser ha
una barra delle schede propria. Il progetto e i motivi sono in `docs/BROWSER-PLAN.md`, sezione 14. Ha quattro parti.

**Le finestre.** Lo spazio di lavoro 2 mostra una sola finestra del browser, la scheda in mostra. Le altre schede aspettano nello *scratchpad* di sway (uno
scaffale nascosto per le finestre fluttuanti). `show_command` in
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_command}} costruisce l'unico comando sway che mette una scheda in mostra
e nasconde quella di prima; la barra costruisce lo stesso comando dallo stesso albero, e un test li confronta. Sway non ha più
nessuna regola per le finestre `falken-browser.*`, perché qualsiasi programma può dare alla sua finestra quell'id di applicazione. Una finestra
conta come scheda `t<N>` solo quando l'id di processo che sway ricava dal socket Wayland è quello del motore che l'applicazione
ha avviato per quella scheda, e l'applicazione stessa sposta la finestra del suo motore sullo spazio di lavoro 2.

**La barra** ({{dir:package/falken-tabbar/}}, in C, costruita da {{file:package/falken-tabbar/falken-tabbar.mk}}) è una superficie *layer-shell* di Wayland: una striscia
che il compositor riserva in cima allo schermo, sul livello più basso così la finestra del vault resta sopra, senza focus di
tastiera. È disegnata con cairo e pango sull'uscita dello spazio di lavoro 2, solo mentre quello spazio mostra una
scheda del browser. La riga 1 ha una scheda per finestra, nell'ordine in cui sono state aperte: una tessera colorata con la prima lettera del
sito (o la sua icona), il sito in grassetto e il titolo della pagina in corsivo. Parole come "Popup", "non sicuro" e
"non caricata" sono disegnate dalla barra su etichette colorate; una pagina non può disegnarle. La riga 2 è facoltativa e mostra l'indirizzo della
pagina in mostra. Un clic sinistro mostra una scheda, il tasto centrale la chiude e il destro la fissa (tenuto 600 ms, addormenta la scheda). Dopo le schede la barra disegna un pulsante "+" (due linee, non una lettera) in uno spazio che la disposizione gli riserva, così nessuna scheda può coprirlo né spostarlo; un clic sinistro avvia `osyr-web-prompt --new-tab`. `sway.c` legge
l'albero di sway, `strip.c` ordina le schede, `text.c` taglia e pulisce ogni testo. Le sue parole vengono da due posti: il titolo della
finestra (patch `0002`) e un piccolo file che il cog patchato scrive per la scheda in mostra, `$XDG_RUNTIME_DIR/falken/browser-bar/t<N>`
(patch `0005`: il pid del motore, se la vista è una pagina o un popup, e l'indirizzo che ha confermato). La barra
legge entrambi come byte di un estraneo: solo ASCII stampabile, limiti di dimensione, una query tagliata a `?…`, e lettere che somigliano a una
parentesi o a una barra rimosse (un solo elenco, `lookalike.h`, condiviso con il codice del titolo). Non apre né esegue mai ciò che legge.
`/usr/lib/osyr/osyr-tabbar` la avvia dalla configurazione di sway nell'aspetto della persona e la tiene in funzione; i suoi errori vanno in
`browser-bar.err` nella cartella di stato di Falken. Il rapporto sui problemi conta le sue righe (`ERR_FILES` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}}) e copia quelle che hanno la forma esatta dei messaggi fissi della barra (`bar_steps`: un'ora, una frase fissa, numeri di scheda e di uscita; nessuna chiamata della barra registra un indirizzo o un titolo); le altre righe del file, come il traceback di un programma avviato dalla barra, vengono solo contate.

**I tasti.** `falken-tabbar --send WORD` (`left`, `right`, `next`, `prev`, `address`, `pin`, da `1` a `9`) funziona con la barra in funzione o
senza. La configurazione di sway ([[desktop]]) vi associa Super+Sinistra e Super+Destra (con il semplice focus come
ripiego), Super+Maiusc+O mostra o nasconde la riga 2 e Super+Maiusc+P fissa la scheda in mostra. Dentro la finestra del browser,
la patch `0005` aggiunge Ctrl+Tab, Ctrl+Maiusc+Tab, Ctrl+PgSu, Ctrl+PgGiù e da Alt+1 ad Alt+9 (la nona è l'ultima scheda). Super+T, e Ctrl+T dentro la finestra (patch `0006`, che toglie dall'ambiente del menu l'identificativo e l'indirizzo della finestra), aprono il menu vuoto per una nuova scheda.

**Schede fissate, schede non caricate, ripristino.** Le schede della persona sono conservate in `strip.json` nella cartella dei dati del browser
(`~/.local/share/falken/browser/`, nascosta al box e alle pagine). {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_strip.py}} lo legge e lo scrive
come il file di un estraneo (tetto di dimensione, un file di forma sbagliata viene messo da parte come `strip.json.damaged-N`, ogni posizione controllata
da sola). Le schede fissate vengono prima e conservano l'indirizzo che avevano quando sono state fissate. All'inizio di una sessione ogni posizione
torna **non caricata**: prima le fissate, poi al massimo `RESTORE_MAX` (30) altre. Una scheda non caricata non ha processo
e non usa memoria finché la persona non la clicca o non ci va con i tasti. Il programma per questo è
{{file:board/osyr/rootfs-overlay/usr/bin/falken-tabs}} (`list`, `pin`, `unpin`, `load`, `drop`, `sync`); è **solo della persona**.
Si rifiuta di girare con i contrassegni dell'assistente (`USER_ONLY`), e la guardia della shell rifiuta qualsiasi riga che nomini
`falken-tabs`, `falken-tabbar`, `browser_strip` o `browser_icon` ([[guards]]). L'elenco delle schede dell'assistente, i suoi strumenti e le sue
risposte non cambiano: vede solo le schede aperte, e "la seconda scheda" le conta nell'ordine in cui sono state aperte.
La striscia conserva una query (una pagina ripristinata ne ha bisogno) ma mai un frammento, conserva solo le schede fissate mentre la cronologia
è in pausa, e `history_clear` dimentica le altre.

**Schede addormentate.** Una scheda costa da 160 a 600 MB, e il portatile esegue anche il modello. Ogni 5 secondi la barra legge i numeri della memoria del kernel stesso, `/proc/meminfo` e il file di pressione `/proc/pressure/memory` (senza root). {{file:package/falken-tabbar/src/mem.c}} decide se la memoria **scarseggia**: molta attesa per la memoria, poca memoria disponibile con poco swap libero, o lo swap quasi pieno con poca memoria. Resta scarsa finché tutti i numeri di «abbastanza» non tornano a valere, così lo stato non oscilla su un bordo. Finché è scarsa, la barra esegue `falken-tabs sleep --auto`, al massimo una volta ogni 30 secondi e mai subito dopo un cambio di scheda. Sotto il lucchetto dell'applicazione, `falken-tabs` sceglie la scheda aperta che è rimasta più a lungo senza essere in mostra. Sa quando ogni scheda è stata in mostra l'ultima volta grazie a un file che la barra scrive, `browser-bar/shown`. Termina il motore di quella scheda tramite il pid che l'applicazione ha registrato e verificato, mai per nome. Lo spazio resta nella barra, segnato «asleep», e selezionarlo lo ricarica. Alcune schede non vengono mai scelte:

- la scheda in mostra, e una in mostra negli ultimi 5 minuti;
- la scheda corrente dell'assistente;
- una scheda il cui cog scrive `keep` nel suo file (patch `0005`): suona dell'audio, c'è lavoro non inviato dall'ultimo caricamento (un tasto scritto, o una casella spuntata, una scelta o un file dato, che l'estensione web o la patch `0010` comunicano a cog), è aperta una finestra di accesso, o si tiene un sì a un certificato (patch `0007`).

Una scheda addormentata perde ciò che viveva solo nel suo processo: i cookie di sessione, `sessionStorage`, la posizione di scorrimento e una pagina raggiunta inviando un modulo. La guida lo dice. La persona può addormentare una scheda a mano (il tasto destro tenuto), tranne una con lavoro non inviato o con una finestra di accesso aperta (un avviso dice perché), e `falken-tabs sleep off|on|status` spegne o riaccende il tutto. Poiché la lista dell'assistente sono i motori in funzione, una scheda addormentata non è una scheda per lui, e la sua prossima azione numerata dopo un cambio così viene rifiutata con «The page changed». Ogni scheda addormentata lascia una riga in `browser-bar.err`, solo con numeri e parole fisse.

**Le icone dei siti.** {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_icon.py}} scarica `https://<site>/favicon.ico` per un sito che una scheda
ha confermato, mai la barra. Un worker avviato da `falken-tabs sync` scarica senza cookie, solo da indirizzi pubblici (il
nome viene risolto una volta e si usa quell'indirizzo), con un limite di dimensione, di tempo e di reindirizzamenti, e niente del tutto mentre
c'è un proxy o la cronologia è in pausa. L'immagine viene decodificata in `bubblewrap` senza rete (solo ICO, PNG, GIF, JPEG o
WebP) in esattamente 4096 byte di 32x32 pixel, e messa in cache nella cartella dei dati (al massimo 500, scaricate di nuovo dopo una
settimana). La barra disegna solo un file di quella dimensione esatta, e solo quando l'origine che disegna è quella della scheda.

**Cartelle private.** Le cartelle proprie del browser le crea e le controlla `private_dir`, una in `browser_app.py` e una
in `browser_icon.py`: una cartella che è un link viene rifiutata, ed è aperta solo al suo proprietario (modalità 0700).
Dalla v0.75.0 anche ogni cartella mancante lungo il percorso viene creata con quella modalità
({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#makedirs_private}}). `os.makedirs` di Python
dà la modalità solo all'ultima cartella, quindi la prima volta che il browser creava `~/.local/share/falken`, quella
cartella restava aperta agli altri account fino all'avvio successivo.

**Una correzione nel display.** {{dir:board/osyr/patches/wpebackend-fdo/}} contiene una patch a WPEBackend-fdo, la libreria che dà al processo web
del motore il suo display, applicata da `external.mk`. Senza di essa, un processo web riusato dopo una navigazione tra siti diversi era tagliato fuori dal display e la scheda non mostrava nessuna pagina nuova.

**Quando la memoria finisce.** Le pagine web sono le prime a essere terminate ([[login-and-session#memory]]).
`browser_app.start_engine` avvia il motore di ogni scheda a 800, un valore che i processi di WebKit ereditano, e,
quando gira il gestore utente della persona, in un ambito suo (`systemd-run --user --scope` in `osyr-web.slice`,
`OOMPolicy=kill`), così systemd-oomd o il kernel terminano una scheda intera, mai mezza. La barra esegue anche
`falken-tabs sync` quando cambia la scheda in vista, e `order_for_memory` porta a 900 le schede non in vista. Una
scheda terminata così è un crash per la striscia: resta, non caricata. Quando la memoria scarseggiava (`memory_short`:
il conteggio delle terminazioni del kernel per mancanza di memoria è salito, o la pressione della memoria è alta), la
persona vede un avviso, "A page was closed to free memory", e il registro della barra riceve una riga. Anche il motore
dell'editor di diagrammi parte a 800.

`--expand-environment=no` impedisce a systemd-run di sostituire `${NAME}` nell'indirizzo della pagina con l'ambiente della persona. Una piccola shell scrive un byte su una pipe quando l'ambito è fatto, così un motore che termina subito non viene preso per un rifiuto; un rifiuto vero riavvia la scheda senza ambito. I processi della scheda si leggono dal `cgroup.procs` del suo ambito, e quelli che non si possono spostare perché non sono della persona (non scaricabili) vengono contati nel registro della barra.

I test: `tests/browser_strip_cases.py`, `tests/memorder_cases.py`, `tests/browser_icon_cases.py`, `tests/tabbar_headless.py` (il sway dell'immagine,
senza schermo, con la barra), i test in C in {{dir:package/falken-tabbar/src/}} e i controlli `[browser-bar]` e `[browser-tabs]`
della suite `vm` ([[tests-and-bench]]).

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
su 127.0.0.1 dall'aiuto dell'applicazione Diagrammi, con una Content-Security-Policy che non gli lascia caricare nient'altro.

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
- L'assistente legge e guida l'altro browser solo con l'impostazione della persona attiva; con l'impostazione spenta, l'unica cosa che raggiunge Firefox è un indirizzo aperto dalla persona. La cassaforte delle password compila lì solo con l'impostazione attiva.
- Un'applicazione è codice fidato dell'immagine. L'host non la mette in una sandbox; la regola è che fa ciò che dichiara.
- Il rischio lo dichiara ogni applicazione; l'host le crede (tranne per `risk_by_preview`, dove decide l'anteprima).
