---
id: calls
title: Chiamate: SIP, chiamate private, gruppi e video
short: Chiamate
summary: Chiamate SIP con baresip, e chiamate private cifrate end-to-end tramite link: le chiavi in Python, l'aiuto multimediale in C++, il server delle chiamate, il relay e l'inoltratore di gruppo in Go.
commit: 8a9d9847
---

## Perché esiste questo pezzo {#why}

OSYR può fare due tipi di chiamata, e dentro non hanno quasi nulla in comune.

- Le **chiamate SIP** sono normali chiamate telefoniche. [[glossary#sip|SIP]] è il protocollo standard dei fornitori di telefonia via Internet. Aggiungi un
  account del tuo fornitore, e OSYR può chiamare numeri di telefono e indirizzi `sip:` e ricevere chiamate. Il lavoro lo fa
  **baresip**, un piccolo programma SIP.
- Le **chiamate private** non richiedono numero di telefono né account. Chiami una persona (o un gruppo fino a otto) con un link o un
  "squillo" sul suo OSYR. La voce è **cifrata end-to-end**: le chiavi esistono solo sui due computer, così il server delle
  chiamate nel mezzo presenta soltanto i due lati e non può sentire nulla.

Il secondo tipo è dove sta la maggior parte del codice. La regola dietro: del server non ci si fida. Tutto ciò che il server
fa passare è sigillato con chiavi che non vede mai, tutto ciò che conserva è in memoria, e una persona che riceve un link ha bisogno solo di un
browser web.

## Chi fa che cosa {#who}

| Parte | Linguaggio | Che cosa fa |
| --- | --- | --- |
| `osyr call` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/cli.py}} e gli altri file di `osyr/call/`) | Python | i comandi, l'accordo sulle chiavi, la sessione di chiamata |
| **baresip**, **libre** | C | chiamate SIP ({{dir:package/baresip/}}, {{dir:package/libre/}}) |
| `osyr-call-rtc` ({{dir:package/osyr-call-rtc/}}) | C++ | l'**aiuto multimediale**: WebRTC con **libdatachannel**, voce Opus, video VP8, sigillatura di ogni frame |
| `osyr-call-capture`, `osyr-call-view` | C | la sorgente di camera e schermo, e la finestra video ({{dir:package/osyr-call-capture/}}, {{dir:package/osyr-call-view/}}) |
| la pagina della chiamata ({{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}}) | JavaScript | ciò che un ospite apre in un browser; lo stesso protocollo del Python |
| {{file:scripts/call-server.py}} | Python | il server delle chiamate: stanze, caselle, long polling |
| `osyr-sfu` ({{dir:sfu/}}) | Go | l'inoltratore per le chiamate di gruppo |
| un relay TURN (`coturn`) | (fuori da questo repository) | fa passare il flusso multimediale di due lati che non possono raggiungersi direttamente |

**WebRTC** è il modo standard in cui i browser inviano voce e video direttamente tra due computer. **ICE** trova un percorso
tra di loro; **STUN** aiuta un computer a conoscere il proprio indirizzo pubblico; **TURN** è un relay di ultima istanza quando nessun percorso diretto
funziona. {{dir:package/libdatachannel/}} costruisce la libreria [[glossary#webrtc|WebRTC]] (versione v0.23.2, da git).

## Chiamate SIP: `osyr-calld` {#sip}

Il programma {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-calld}} esegue `daemon.main()` da
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/daemon.py}}. È un servizio utente
({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call.service}}) che parte solo se
`~/.config/osyr/call/accounts.json` esiste (`ConditionPathExists`), così una persona senza account non fa girare nulla.

- Scrive la configurazione di [[glossary#baresip|baresip]] nella cartella di runtime (`baresip_config`): in memoria, modo 0700, **senza alcun
  account dentro**. Ogni account viene dato a baresip sul suo socket di controllo con il comando `uanew`, password
  inclusa, così la password non viene mai scritta fuori da `~/.config/osyr/call/secrets/`. L'output di baresip viene buttato via perché
  può stampare numeri e indirizzi.
- Il socket di controllo è un **socket Unix**, mai una porta TCP. Il modulo originale di baresip `ctrl_tcp` ascolta solo su TCP;
  `package/baresip/0001-ctrl_tcp-listen-on-a-unix-socket.patch` aggiunge il socket Unix. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ctrl.py}} gli parla in
  JSON dentro netstring.
- baresip usa solo i moduli elencati in `BARESIP_MODULES` di `baresip.mk` (account, menu, ctrl_tcp, uuid, g711, opus,
  srtp, stun, ice, turn, pipewire, auconv, auresamp). Per impostazione predefinita un account usa TLS e il certificato del fornitore
  viene controllato (`sip_verify_server yes`); un account aggiunto con `--plain` usa UDP semplice, e il comando lo
  segnala con un avviso.
- Quando una chiamata SIP viene composta o risposta, il demone avvia un cancellatore d'eco per la chiamata (`mic_on`), usando
  {{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/call-echo-cancel.conf}}: lo stesso file di quello della
  modalità conversazione ([[voice]]) con altri nomi di nodo (`osyr-call-source`, `osyr-call-sink`). Se il cancellatore
  manca, la chiamata prosegue con il microfono e l'altoparlante predefiniti (con le cuffie si evita l'eco). Le chiamate private
  non avviano questo cancellatore: l'aiuto multimediale registra e riproduce tramite il microfono e l'altoparlante predefiniti.
- Una chiamata in arrivo mostra un avviso e una suoneria che il demone produce da sé; **Super+Alt+A** risponde e
  **Super+Alt+H** riaggancia. In modalità conversazione funziona anche dire "answer" (rispondi), ma solo quando nient'altro sta suonando
  (`other_audio_playing` in `cli.py`), così un video che dice la parola non può rispondere.
- Mentre una chiamata usa il microfono, la modalità conversazione lo lascia andare e torna dopo
  (`store.mic_busy`, `pause_talk`; vedi [[voice]]).

**A chi si chiede.** Comporre un numero non è mai silenzioso. Un numero di telefono costa denaro, quindi è rischio `spend`. Anche un indirizzo `sip:` è
`spend` quando può raggiungere la rete telefonica (un numero come utente, il server dello stesso account, un indirizzo dato
come numero); solo un utente non numerico su un altro dominio è `send` (`classify` in `store.py`). Entrambi chiedono ogni volta. `op_dial` controlla di nuovo che la richiesta porti il token che solo un sì nella chat o
al terminale produce (`store.token`); senza di esso la risposta è `CALL_NOT_CONFIRMED`. La password di un account
si digita a un prompt del terminale e non passa mai per un argomento o per la chat. Vedi [[guards]] per l'idea generale di a chi si
chiede, e {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/contacts.py}} per come "Ana" diventa un numero o un indirizzo (l'applicazione Contatti, o i file vCard
in `~/Contacts`).

Ciò che si conserva è descritto in cima a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/store.py}}: gli account e la cronologia stanno nella cartella della persona
(`~/.config/osyr`, `~/.local/share/osyr`), che gli strumenti dell'assistente non leggono. Il registro degli strumenti ha solo codici e
durate, mai un numero o un nome. Aggiungere una riga alla cronologia (`add_history`) avviene sotto un blocco: i due lati di una
chiamata e l'osservatore della posta possono scrivere quasi nello stesso momento, in thread di un solo processo o in due processi
della stessa persona, e il file viene riscritto intero. Perciò la lettura, la riga nuova e la scrittura stanno sotto un blocco del processo
(`_HISTORY_LOCK`) e un `flock` della cartella; dove `flock` non è disponibile c'è solo il blocco del processo.

## Chiamate private: il link {#link}

`osyr call private <contact>` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}) fa questo, in ordine:

1. Trova il contatto (deve essere esattamente uno) e sceglie la via (`route`): uno **squillo** se il contatto ha una scheda
   di chiamata OSYR, altrimenti un **link per mail** al suo indirizzo (`--ring` e `--mail` ne forzano uno; con più indirizzi la
   risposta è `CALL_AMBIGUOUS` e `--email` ne sceglie uno).
2. Chiede alla persona (rischio `send`), nominando il contatto e l'indirizzo. Il link non è mai nella domanda. In un
   terminale il comando chiede da sé; nella chat, chiede la chat e restituisce un token.
3. Crea una **stanza** sul server delle chiamate (`make_room` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}). Il segreto della stanza `s` è di 32
   byte casuali. Il **link** è l'indirizzo della pagina seguito da `#v1.` e da `s` in base64url. Tutto ciò che sta dopo `#`
   resta nel browser: non viene mai inviato al server.
4. Invia il link per mail tramite l'applicazione Mail (`send_link_mail`), oppure uno squillo (sotto).
5. Avvia la chiamata stessa in un **processo staccato** (`start_session`): il segreto passa per il suo input standard,
   mai per la sua riga di comando. Quel processo è `private._main_session`, che tiene una `Session` finché la chiamata non finisce.

Il server non riceve il segreto. Da `s`, entrambi i lati derivano con HKDF (`derive_link` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py#derive_link}}): l'id della **stanza**, un segreto di **ingresso** (il server conserva solo il suo SHA-256, così può distinguere un
vero ospite da uno che tira a indovinare), e una chiave pre-condivisa (`psk`) che entra nell'accordo sulle chiavi. Una stanza che nessuno apre vive al massimo
`DEFAULT_TTL` (3600 s); una volta entrati, al massimo 4 ore; e un link usato non si può usare di nuovo (il server conserva un segno, un hash).

Creare una stanza costa al chiamante una piccola **prova di lavoro**: il server dà una sfida e il chiamante trova un valore
numerico tale che lo SHA-256 di un prefisso fisso, la sfida, l'id della stanza e quel valore inizi con `POW_BITS` (16)
bit a zero (`solve_pow`). Rallenta le inondazioni; i limiti del server sono la vera difesa.

## Chiamate private: l'accordo sulle chiavi {#handshake}

Questo gira in Python per OSYR ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}} che chiama {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}}) e in JavaScript nella pagina
({{file:board/osyr/rootfs-overlay/usr/share/osyr/call/callcrypto.js}}); i due danno gli stessi byte, e i test li confrontano. La
parte iniziale di `callcrypto.js` è la definizione esatta. I due lati sono **a** (il chiamante, che ha creato la stanza) e **b** (l'ospite).
I messaggi viaggiano attraverso il server come blob opachi, in quest'ordine:

1. **b** invia un **commit**: lo SHA-256 di un numero casuale di 32 byte `nB` (`commit_of`). Non mostra ancora `nB`.
2. **a** risponde **hello**: una nuova chiave pubblica **X-Wing** e la sua stringa delle capacità (`CAPS` è solo `codec=opus`, così nulla
   distingue OSYR da un browser). [[glossary#x-wing|X-Wing]] è uno scambio di chiavi che combina X25519 con ML-KEM-768, uno schema post-quantistico, così le chiamate registrate restano al sicuro
   anche se arriveranno i computer quantistici.
3. **b** incapsula un segreto verso quella chiave e invia **reveal**: `nB` e il testo cifrato. Invia anche il suo **confirm**.
4. **a** controlla che `nB` corrisponda al commit, decapsula, e invia il suo **confirm**.
5. Entrambi calcolano l'**hash della trascrizione** di tutto ciò che è stato detto, e dal segreto condiviso, la `psk` e la trascrizione, derivano sei valori (`key_schedule`):
   una chiave per la segnalazione (`sig`), una chiave e un salt multimediali per ogni direzione, e una chiave di conferma. Un confirm è un HMAC sulla trascrizione;
   se non corrisponde, l'accordo fallisce (`NotSecure`).

Impegnarsi su `nB` prima di vedere la chiave impedisce a entrambi i lati di pilotare il **codice di controllo**. Il codice è quattro immagini
(emoji) scelte da un hash della stanza, della chiave pubblica e di `nB` (`sas_of`, sei bit ciascuna dalle 64 di `SAS_EMOJI`). Entrambi gli
schermi le mostrano, e le due persone le dicono ad alta voce: se differiscono, qualcuno è in mezzo, e riagganciano. OSYR le
legge anche con la voce, solo su questo computer (`osyr call say-code`).

Dopo questo, tutta la segnalazione (le offerte e risposte WebRTC e i candidati di rete) è **sigillata** con AES-256-GCM
sotto `sig`, con un contatore per lato (`seal_signal`): il server vede solo altri blob opachi. I messaggi portano un primo byte, `0x01` per
l'accordo e `0x02` per uno sigillato (`_on_blob` in `rtc.py`).

## Chiamate private: l'aiuto multimediale {#helper}

Python gestisce le chiavi; un programma separato gestisce il suono. Perché: il flusso multimediale deve passare per un vero stack WebRTC, e
le chiavi devono essere tenute da un processo piccolo e rinforzato. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#RtcHelper}} avvia
`osyr-call-rtc` e gli parla con un oggetto JSON per riga sul suo input e output standard (il protocollo è scritto in
cima a `package/osyr-call-rtc/src/main.cpp`). L'aiuto non vede mai il segreto del link; riceve solo le due chiavi multimediali,
con `give_keys`, sul suo input standard. I suoi primi passi sono `no_new_privs`, nessun core dump (un dump conterrebbe le chiavi) e limiti
su descrittori e memoria.

Ogni frame di voce è sigillato con AES-256-GCM sotto la chiave della direzione prima di essere inviato (`FrameSealer` in `callcrypto.py`,
lo stesso nell'aiuto e nella pagina): un'intestazione con il contatore, poi il frame riempito fino a un multiplo di 128 byte, così ogni frame di voce ha la
stessa dimensione sul filo. La chiave viene fatta avanzare ogni `FRAME_RATCHET` (2^20) frame, e il ricevente rifiuta contatori ripetuti o vecchi
(`REPLAY_WINDOW`, 128). Un frame che non si può sigillare non viene inviato.

La **guardia**: l'aiuto sostituisce il microfono con il silenzio finché non ha sigillato e inviato alcuni frame e non ha ricevuto almeno un
frame sigillato dall'altro lato; se questo non è avvenuto 3 secondi dopo "connected" (`GUARD_MS` in `main.cpp`), la
chiamata si ferma con `no_frames`. Python lo controlla di nuovo (`GUARD_S`, 5 s). La persona vede il codice `NOT_PRIVATE`. In questo modo una build in cui la sigillatura non fa nulla in silenzio non può produrre una chiamata non protetta.

Se il percorso di rete si rompe (per esempio cambia il wifi), entrambi i lati provano a creare una nuova connessione (una **tratta**) per al massimo `RECONNECT_S`
(45 s), con le stesse chiavi e gli stessi contatori, prima che la chiamata finisca con `CONNECTION_LOST`.

## TURN {#turn}

Un percorso diretto non esiste sempre. Dopo l'accordo sulle chiavi, `Peer._start_media` chiede al server credenziali di breve durata
(`turn.cred`) e dà all'aiuto anche l'indirizzo del relay. Il relay fa passare solo frame sigillati. Il server [[glossary#stun|STUN]] predefinito è
`stun:stun.cloudflare.com:3478` (`DEFAULT_STUN`); la persona può cambiarlo in `~/.config/osyr/call/private.json` (`settings`).

## Squilli, schede e identità {#rings}

Un link per mail funziona per chiunque. Per un altro OSYR c'è una via più bella, la **scheda della chiamata** (`osyr call card`): una chiave X-Wing di lunga durata
e una **casella** sul server (un id casuale). La stringa della scheda inizia con `osyr-call-card:v1.`; la dai alle persone che possono farti squillare
(oppure viene dall'applicazione Contatti). `osyr call private` poi esegue `box.ring`: il segreto della stanza, sigillato verso la chiave della scheda
(`ring_seal`), viene lasciato nella casella. Il servizio {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call-ring.service}}
(spento finché la persona non lo abilita; `osyr-calld-ring`) tiene un long poll sulla casella (`Listener`), apre ogni squillo, ignora le ripetizioni e i vecchi squilli,
e mostra un avviso. Hai `RING_ANSWER_S` (40 s) per rispondere.

Uno squillo che prova la chiave della scheda del chiamante dà alla chiamata un **controllo dell'identità**: ogni lato invia all'altro un testo cifrato verso la sua chiave della scheda
e poi un MAC che solo chi possiede la chiave può calcolare (`_on_identity`); il flusso multimediale parte solo quando è giusto, e la chiamata finisce con
`IDENTITY_FAILED` se la prova non arriva entro `ID_S` (15 s). Una volta che la persona ha confrontato le quattro immagini con quel contatto, `osyr call verify` rende il
contatto **verificato** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/trust.py}}): la chiamata successiva con la stessa chiave non richiede confronto; se la chiave cambia, un avviso resta finché non confrontano di nuovo.

Una chiamata può anche finire prima che la prova dell'altro lato venga accettata (`close_out` in `private.py`). In uno squillo con scheda, una volta che le chiavi esistono: una prova sbagliata o in ritardo, o qualsiasi altra cosa anomala che arrivi prima (una prova malformata, un messaggio sigillato che non si apre: `NOT_SECURE`), dà l'avviso che l'altro lato non ha potuto dimostrare chi è. Una connessione persa viene segnalata insieme a "La chiamata con {who} è finita prima di essere verificata." Se riagganci tu, l'avviso è quello normale. Ogni altra fine, per esempio l'altro lato che riaggancia per primo, dà solo quella frase, senza accusare nessuno. Uno squillo per posta la dà comunque sia finita la chiamata. Una chiamata che finisce prima che le chiavi esistano riceve l'avviso consueto.

Una persona può anche avere un **link personale** (`osyr call mylink`, link `r2.`): un indirizzo stabile che chiunque può aprire in un browser per farla squillare.
La pagina crea una nuova stanza e fa squillare la casella del proprietario (`link.ring`). Il proprietario può impostare degli orari, e uno squillo che arriva fuori orario viene rifiutato.

L'assistente non vede mai un link, una scheda, un codice di controllo o un indirizzo: si mostrano solo a una persona a un terminale (e si mettono negli appunti
marcati come sensibili). L'assistente può sapere che una chiamata è iniziata, finita o fallita, con un codice.

## Modalità squillo: squillare con un invito per posta {#ring-mode}

Uno squillo di scheda richiede che chi chiama abbia la scheda di chi riceve. La **modalità squillo** dà lo stesso risultato («suona come un telefono») per un
link di chiamata che arriva **per posta**, ma solo se viene da un **contatto verificato**. È spenta finché la persona non l'accende e funziona in quattro passi. Il progetto e la sua revisione sono in
`docs/CALLS-PLAN.md`, sezione 5.10.

1. **Un segreto tra due titolari di scheda.** Alla fine di una chiamata con una scheda, i due lati possono calcolare una **chiave di squillo della coppia** (`Peer.pair_ring_key` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}): un HKDF dei due
   accordi di chiavi di quella chiamata e delle due chiavi pubbliche, così nessun altro può conoscerla ed è nuova a ogni chiamata. Una sessione la conserva solo per una scheda **verificata** (`Session.keep_pair_key`, subito se il
   contatto è già verificato, altrimenti quando la persona conferma le quattro immagini). Vive in `~/.config/osyr/call/secrets/pairkeys.json` (0600), le 3 più recenti per scheda, e sparisce quando sparisce la verifica:
   `osyr call unverify`, una chiave cambiata, una scheda sostituita (`trust.remember_pair`, tutto sotto un unico blocco, `locked` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ringkey.py}}; le chiavi si cancellano *prima* del segno).
2. **L'etichetta.** Quando `osyr call private` invia un link per posta a un contatto verificato, calcola anche un'intestazione `X-OSYR-Ring` per ogni scheda di quel contatto che ha una chiave di coppia (al massimo 4; `ring_tag_make`): l'id breve
   della chiave, l'ora, voce o video, e un MAC sulla stanza, l'indirizzo del destinatario e le impronte delle due schede nell'ordine mittente-destinatario (un'etichetta non si controlla mai al contrario). Le più schede vengono dalla funzione
   **più schede per contatto**: un contatto ha una scheda principale e fino a 3 altre, una per ogni altro dispositivo (`osyr call card save --device`, solo della persona, in un terminale; `trust.ring_cards` elenca quelle verificate). `card devices`, `card remove` e `card save --device` trovano il contatto con {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#contact_name}}: un nome che già identifica una scheda, un dispositivo o un segno di verifica si usa così come è scritto; altrimenti basta un nome di battesimo quando corrisponde un solo contatto, più corrispondenze vengono rifiutate (mai indovinate) e nulla di salvato viene rinominato o unito. Le etichette
   arrivano a Mail nel `_meta` della richiesta, mai come argomento, quindi né una parola di un comando né l'assistente possono mettere un'intestazione, e Mail rifiuta un'etichetta che non rispetta il modello rigoroso ([[falken-apps#host]]).
   `--video` fa lo stesso invito per una videochiamata.
3. **Il guardiano.** `osyr call mailring on` (solo della persona, in un terminale: mostra cosa succederà, chiede e offre ore di silenzio) scrive `~/.config/osyr/call/mailring.json` e abilita l'unità utente
   {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-mail-ring.service}}, che esegue {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-mail-ring}} (non scaricabile, senza file core, con un limite di memoria). È una seconda connessione IMAP all'account Mail della persona, in sola lettura su INBOX, che aspetta con IDLE e
   **non segna, non sposta e non cancella nulla**. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailringcli.py#on_cmd}} è il comando; l'assistente può eseguire `status`, `off` e tutto ciò che rende il dispositivo più silenzioso, e riceve `USER_ONLY` per ciò che lo fa squillare di più.
4. **I controlli, poi lo squillo.** Per ogni nuova mail, `Watcher._consider` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailring.py#Watcher}} segue un ordine fisso e si ferma al primo «no»: la forma dell'etichetta; il suo id di chiave tra le chiavi di coppia di questo dispositivo; esattamente un link
   di chiamata del server configurato nella parte in testo semplice; il MAC (`ring_tag_check`); la scheda è **ora** una scheda verificata di un contatto; l'ora dell'etichetta rispetto alla data del fornitore; un registro persistente delle stanze già viste;
   freschezza (3 minuti); limiti (3 per contatto in 10 minuti, 12 all'ora in tutto); silenziamento e ore di silenzio; e solo allora **`room.peek`**, con un budget, perché un'ondata di vecchie mail non consumi i limiti del server.
   Se la stanza è `gone` (chi chiamava ha riattaccato, o ha risposto un altro dispositivo della persona) non suona nulla. Se tutto passa, il guardiano consegna lo squillo all'ascoltatore di schede di [[calls#rings]] tramite il suo socket di controllo (`ring_mail`; l'ascoltatore ricontrolla
   l'id utente dell'altro lato, la scheda e l'ora, e prende il nome dai contatti, mai dalla mail), oppure ne esegue uno proprio. Mentre suona, fa `peek` ogni 3 secondi. Poi la chiamata è una normale chiamata privata e fa la prova
   di identità della scheda; solo una prova **arrivata sbagliata** cancella le chiavi di coppia. Ciò che non suona diventa un avviso discreto di «chiamata persa» e una riga nella cronologia.

Tutto ciò che invia un server di posta ostile è trattato come non fidato: i letterali sopra 64 KB o più di 4 MB per una risposta interrompono la connessione (`mailring._guard`), una mail illeggibile viene saltata, nulla di ciò che dice un server fa finire il guardiano, e le attese di
riconnessione crescono da 30 secondi a 15 minuti. Con più persone su un computer suona solo per la persona che ha fatto l'accesso (è un'unità utente); gli inviti delle altre restano mail e diventano chiamate perse quando accedono. Ciò che il
fornitore di posta può vedere è nel testo del consenso, `MAILRING_WORDS` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py}}, e nella guida.

## Il server delle chiamate {#server}

{{file:scripts/call-server.py}} è il server. "Presenta soltanto due lati": un server HTTP in Python con la libreria standard e un solo URL,
`POST /api/v1`, che prende un oggetto JSON con un `op`. Gli id non compaiono mai nel registro di un server web. Le operazioni principali, come elencate nella sua intestazione:

| Op | Significato |
| --- | --- |
| `pow.challenge` | una nuova sfida di prova di lavoro |
| `room.create`, `room.join` | crea una stanza (lato a), o entra con il segreto di ingresso (lato b, una volta) |
| `room.send`, `room.recv` | fa passare un blob all'altro lato; `recv` è un long poll (risponde dopo 25 s con niente) |
| `room.peek` | sola lettura: la stanza del link aspetta ancora il suo ospite (`waiting`) o no (`gone`)? Lo usa la modalità squillo |
| `room.end` | termina la stanza; viene dimenticata 10 s dopo |
| `turn.cred` | credenziali TURN di breve durata per i due lati di una stanza attiva |
| `box.open`, `box.ring`, `box.wait` | caselle per gli squilli |
| `link.set`, `link.get`, `link.ring`, `link.off` | il link personale |
| `group.*` | stanze di gruppo: bussare, ammettere, inviare, ricevere, biglietto sfu |

Tutto vive in memoria e nulla viene scritto su disco. I limiti di byte e di tempo (`MAX_BYTES`, limiti per indirizzo) rifiutano prima che la memoria
finisca. Il corpo deve essere UTF-8 rigoroso, e `json_depth` ({{file:scripts/call-server.py#json_depth}}) rifiuta un JSON annidato oltre `MAX_DEPTH` (32) livelli prima di analizzarlo: ogni richiesta è un oggetto piatto, e con Python 3.12 un annidamento profondo faceva cadere l'intero server nello stack piccolo di un thread di richiesta. Una prova sbagliata riceve `gone`, la stessa risposta di una stanza mancante, così la risposta non dice a nessuno quali stanze esistano. Come viene installato su ccmai.org è
descritto da {{file:scripts/osyr-call.service}} (account proprio, niente `/home`, limite di memoria) e {{file:scripts/osyr-call-apache.conf}}
(Apache passa `/api/` e `/sfu/`); è fuori da questo capitolo.

## La pagina {#page}

{{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}} è ciò che apre un ospite: `call.html`, `call.js`, `callcrypto.js` e i worker, con le librerie
di crittografia noble incluse in `vendor/` (i loro hash in `vendor/HASHES`). Nulla viene caricato dall'esterno. Il segreto del link viene
letto solo dal frammento dell'indirizzo. La trasformazione audio propria di WebKit non era affidabile sul desktop di OSYR (l'intestazione di `rtc.py` dice che WPE WebKit non ha un Encoded
Transform funzionante), ed è per questo che OSYR usa l'aiuto invece della pagina per le proprie chiamate.

{{file:scripts/call-page-pin.py}} fissa la pagina: scrive in `call.html` una import map con lo SHA-384 di ogni modulo JavaScript che la
pagina importa (i module worker non hanno import map, quindi `transform-worker.js` e ciò che importa non sono coperti), e scrive `csp.txt`, l'intestazione
Content-Security-Policy con lo SHA-256 di quella mappa inline e nessun altro script inline consentito. Il test della pagina lo esegue con `--check`.

## Video e condivisione dello schermo {#video}

Le chiamate private possono portare una camera e uno schermo condiviso, come video VP8, sigillati per frame come la voce. L'aiuto li invia e li riceve
ma **non decodifica mai** il video dell'altro lato: passa i frame aperti, ancora codificati, a `osyr-call-view`, che li decodifica nella propria sandbox
(`media.py`). `osyr-call-capture` legge la camera o lo schermo e dà frame grezzi all'aiuto tramite un descrittore di file.
La camera è controllata: il programma di cattura non apre nulla finché non riceve una parola monouso, e questa viene data solo dopo che la barra ha disegnato "CAM call"
(altrimenti `CAMERA_NO_INDICATOR`). Una condivisione a schermo intero invia frame neri mentre una finestra privata (il portachiavi delle password) è sullo schermo, e la persona viene avvisata.
I comandi sono `osyr call camera on|off` e `osyr call share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/videocli.py}}); accendere una camera è sempre un atto della persona stessa.

## La finestra della chiamata {#window}

`osyr call window` mostra la chiamata finché non finisce; `h` riattacca e `m` silenzia il microfono
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#window_main}}). Dalla v0.76.0 una risposta vale solo
per la domanda che era sullo schermo quando il tasto è stato premuto: `y` per verificare e, in un gruppo, `a` (ammettere),
`d` (negare), `r N` o `q N` (rimuovere). Quando cambia la persona o la cosa di cui si chiede, ciò che era stato digitato
prima viene scartato come risposta (viene letto, non buttato via, così un riattacco o un silenziamento non si perdono mai),
e finché continuano ad arrivare tasti nulla risponde ancora alla nuova domanda.
Un testo incollato viene scartato per intero e non risponde mai alle domande della finestra né vale come `h` o `m`; la finestra dice che non è stato preso.

## Chiamate di gruppo {#group}

Una chiamata di gruppo privata ha fino a 8 persone. `osyr call group` (in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcli.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/group.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/grouppeer.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcrypto.py}})
crea una stanza di gruppo; i contatti vengono fatti squillare con un biglietto monouso, e chiunque altro con il link del gruppo **bussa** e aspetta in una sala d'attesa finché l'organizzatore lo ammette (`admit`, `deny`, `remove`, `lock`).
Ogni coppia di membri esegue l'accordo sopra; la voce è sigillata con **chiavi del mittente** che cambiano (epoche) quando qualcuno entra o esce.
Quando il server delle chiamate ha un inoltratore, ogni gruppo lo usa fin dall'inizio e non torna indietro; fino a `SFU_MAX` = 8 persone. Senza, ogni
coppia di membri ha la propria connessione (una "mesh"), sempre tramite il relay [[glossary#turn-relay|TURN]], mai un percorso diretto (nessun relay significa `no_relay`), e ne
stanno al massimo `MAX` = 4.

L'inoltratore, **osyr-sfu** ({{dir:sfu/}}, scritto in Go con la libreria WebRTC Pion), riceve i frame sigillati di ogni membro e li manda agli altri. Non ha chiavi e non apre nulla; non
decodifica, non mixa e non sceglie chi parla. Ogni membro ha una connessione con lui. Il server delle chiamate dà a un membro ammesso un biglietto di 60 secondi (`group.sfu`) e dice all'inoltratore quando
qualcuno esce (un'espulsione) oppure rinnova ogni due minuti il contratto di ogni membro presente; una connessione non rinnovata in tempo viene chiusa. In `consent.go`, l'inoltratore invia il flusso multimediale a un indirizzo solo finché quell'indirizzo continua a rispondere ai propri controlli, così un membro
non può fargli inviare un'inondazione a un estraneo. L'unità systemd dell'inoltratore è `sfu/deploy/osyr-sfu.service`.

## Che cosa non fa {#limits}

- Il server delle chiamate e il relay vedono **chi parla con chi, quando e quanto** (indirizzi e dimensioni), non che cosa si dice.
- Il codice di controllo protegge solo se le due persone lo confrontano davvero. Un contatto verificato non ne ha più bisogno.
- Uno squillo o una chiamata SIP arriva solo mentre gira il servizio corrispondente: `osyr-call.service` richiede un account, e `osyr-call-ring.service` e `osyr-mail-ring.service` sono spenti finché la persona non li abilita (`osyr call mailring on` abilita il secondo).
- La voce è Opus a velocità fissa e i frame sono riempiti, quindi le lunghezze dicono poco, ma i tempi di una conversazione possono comunque essere visti dal relay.
