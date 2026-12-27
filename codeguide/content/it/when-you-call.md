---
id: when-you-call
title: Cosa succede quando fai una chiamata privata
summary: Da "chiama Ana" alla sua voce: la stanza sul server delle chiamate, il link per email, le chiavi e il codice di controllo, l'aiutante dei media e il ripetitore.
commit: 8a9d9847
---

Questo percorso è una **chiamata privata 1:1** avviata con `osyr call private`, nel modo in cui lo fa l'assistente quando dici "chiama Ana". Una chiamata telefonica ([[glossary#sip|SIP]]) è un altro percorso ([[calls]]). I numeri qui sotto sono
nell'ordine in cui avvengono le cose; i nomi in grassetto sono i programmi al lavoro. L'assistente avvia il comando, ma non vede mai il link, le chiavi o il codice di controllo.

## Chiedere e preparare la stanza {#setup}

1. **osyr-chat** esegue `osyr call private Ana`, e **osyr** arriva a `private_call()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}. Cerca Ana nei contatti ([[everyday-tools]]); ce ne deve essere esattamente uno.
   `route()` sceglie uno **squillo** (ring) se Ana ha una scheda della chiamata di OSYR, o una **email** al suo indirizzo.
2. **La domanda.** Mandare qualcosa a una persona è rischio `send`, quindi ti chiede ogni volta, nominando Ana (e l'indirizzo per l'email). Nella chat, il comando restituisce `CONFIRM_REQUIRED` e un token; la chat chiede e
   torna con il token solo dopo il tuo sì ([[assistant]]). Il link non è mai nella domanda.
3. **La stanza.** `make_room()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}) estrae un segreto `s` di 32 byte, ne ricava l'id della stanza e un hash di accesso, chiede a **call-server.py** una sfida di proof-of-work, la risolve (16 bit a zero) e chiama `room.create`. Il server risponde con una
   `cap` (una capability che solo chi chiama possiede). Il link è l'indirizzo della pagina più `#v1.` e `s`; la parte dopo `#` non va mai al server.

## Raggiungere Ana {#reach}

4. **Per email:** `send_link_mail()` invia l'invito tramite l'applicazione Mail con il link dentro (valgono le regole di Mail stessa). Se la risposta dice che l'email potrebbe essere partita, la stanza viene tenuta e il comando dice di non inviarla di nuovo.
   **Per squillo:** `ring_seal()` sigilla il segreto alla chiave della scheda di Ana e `box.ring` lo lascia nella sua cassetta sul server; **osyr-calld-ring** sul suo computer, che tiene un long poll su quella cassetta, lo apre e mostra un avviso
   (Super+Alt+A risponde, Super+Alt+H rifiuta, entro 40 s). **Per posta a un contatto verificato**, l'invito porta anche etichette `X-OSYR-Ring`; se Ana ha acceso la modalità squillo, il suo **osyr-mail-ring** le controlla e fa suonare allo stesso modo, dopo che un `room.peek` ha mostrato che la stanza aspetta ancora ([[calls#ring-mode]]).
5. **start_session()** avvia un processo staccato, `private._main_session`, e gli dà il segreto sul suo standard input (mai nei suoi argomenti). Si apre una finestra per il codice di controllo, e vedi "waiting" (in attesa) e un avviso.
   Il comando termina; la chiamata prosegue in quel processo.

## Creare le chiavi {#keys}

6. Ana apre il link (la pagina, nel suo browser, o il suo OSYR dopo uno squillo). **Il suo lato (b)** chiama `room.join` con il segreto di accesso e invia il **commit** alla chiave che rivelerà ([[calls#handshake]]).
7. **Il tuo lato (a)**, in `Peer` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}), fa un long poll su `room.recv`. Risponde a **hello** con una nuova chiave pubblica [[glossary#x-wing|X-Wing]]. Ana la incapsula e invia **reveal** e **confirm**; tu controlli il commit, decapsuli e invii il tuo **confirm**
   (`Caller` e `Guest` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}}).
8. Entrambi i lati ricavano le stesse chiavi. Il primo evento è `code`: **quattro immagini** vengono scelte da un hash della stanza, della tua chiave pubblica e del suo nonce. `Session.tell_code()` le mostra in un avviso e le dice ad alta voce sul tuo
   computer (a meno che tu non l'abbia spento con `osyr call say-code off`). Se hai chiamato una scheda con una chiave provata, le immagini aspettano la **prova di identità** (`id` e `idok`, al massimo 15 s); un contatto che hai verificato prima riceve invece "verified contact" (contatto verificato). Se la chiamata finisce prima che la prova dell'altro lato venga accettata, l'avviso dipende dal motivo: un allarme se la prova è sbagliata, in ritardo o malformata; altrimenti, di solito, che la chiamata è finita prima di essere verificata; e l'avviso normale se riagganci tu ([[calls#rings]]). Tu e Ana vi dite le immagini a vicenda. Con una scheda, i due lati calcolano anche una **chiave di squillo della coppia** con lo stesso scambio; viene conservata solo per un contatto verificato ed è ciò che permette al computer di Ana di fidarsi di un invito successivo per posta ([[calls#ring-mode]]).

## Creare il suono {#sound}

9. Dopo le chiavi, `_start_media()` chiede al server credenziali **TURN** di breve durata (`turn.cred`) e avvia **osyr-call-rtc**. Dà all'aiutante le due chiavi dei media attraverso il suo standard input (`give_keys`), poi invia `start` con il ruolo
   (`offer` per te). L'aiutante non vede mai il segreto.
10. L'aiutante crea l'offerta [[glossary#webrtc|WebRTC]]; Python la **sigilla** con la chiave di segnalazione e la pubblica come blob (`room.send`). Il lato di Ana risponde allo stesso modo. Seguono i candidati di rete, anch'essi sigillati. Il server vede solo blob.
11. WebRTC (**libdatachannel**) trova un percorso: direttamente se può, attraverso il ripetitore se deve. Quando è su, l'aiutante dice `connected`.
12. **La guardia.** L'aiutante tiene il tuo microfono silenzioso finché non ha sigillato e inviato frame e ne ha ricevuto uno di Ana. Se questo non succede entro 3 secondi da `connected`, la chiamata si ferma con `no_frames` (il codice che vedi è
    `NOT_PRIVATE`). Poi escono i primi veri frame di voce, ciascuno sigillato
    con la chiave dei media e riempito a una dimensione fissa. L'evento `guard` lo dice a Python, che lo traccia. Un cambio di rete fa provare a entrambi i lati nuove connessioni per fino a 45 secondi prima che la chiamata finisca.

## Riagganciare {#end}

13. `osyr call hangup` (o il lato di Ana) la termina: `Session.finish` chiede al `Peer` di riagganciare, il che invia un `bye` sigillato, ferma l'aiutante e chiama `room.end` (il server dimentica la stanza 10 s dopo e il link è esaurito); poi la cronologia riceve una riga (`store.add_history`).
    La traccia in `tools.log` ha il codice del motivo (`ENDED`, `ENDED_OTHER`, `NOT_SECURE`, `NOT_PRIVATE`...), mai un nome o un link.
