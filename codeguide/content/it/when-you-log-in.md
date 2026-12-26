---
id: when-you-log-in
title: Cosa succede quando digiti la password nella schermata di accesso
summary: Passo per passo dall'elenco dei nomi al tuo desktop: osyr-getty, greetd, la schermata disegnata in un terminale, i controlli PAM, la chiave della tua cartella personale che va al kernel, e osyr-session che avvia sway.
commit: acdc79aa
---

Questo percorso è l'accesso di ogni giorno su un OSYR **installato**: il computer è partito, il volume cifrato `/home`
è aperto, e la schermata di accesso mostra le persone del computer. (Sulla chiavetta USB non c'è password: la sua unica
persona entra automaticamente, passo 1 qui sotto.) I nomi in grassetto sono i programmi che agiscono a ogni passo.

## Prima di toccare un tasto {#before}

1. **osyr-getty** gira sulla prima console, [[glossary#tty1|tty1]], al posto del solito `agetty`
   (lo avvia `getty@tty1.service.d/autologin.conf`). Decide come entrano le persone: sulla chiavetta USB, un accesso automatico
   come `osyr`; su un disco installato, sempre una password. Vedi {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}.
2. Aspetta una vera scheda grafica, fino a 45 secondi (`gpu_ready`): su un computer lento la scheda può comparire dopo che
   l'accesso è iniziato.
3. Esegue `osyr-homekey sweep`, che toglie dal kernel la chiave di ogni persona che non ha fatto l'accesso, e
   si assicura che ogni cartella personale abbia modo 0700 (`close_home`). Nulla qui legge dentro una cartella personale.
4. Scrive l'elenco delle persone in `/run/osyr/login-users`, letto solo da `/etc/passwd` e `/etc/group`, e avvia
   **greetd** con {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.
5. [[glossary#greetd|greetd]] avvia la schermata, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}, come account
   `osyr-greeter`: un account senza password, senza cartella personale e senza accesso alla rete. La schermata mette prima un filtro sulle proprie
   chiamate di sistema (`restrict_sockets` in `login.py`), poi avvia **cage** (un display grafico a una sola finestra) con il
   terminale **foot** a schermo intero, e disegna al suo interno la schermata di accesso: il logo, l'orologio, l'elenco dei nomi. I suoi
   colori, la lingua e la tastiera vengono da `/var/lib/osyr/login-look.conf`, una copia scritta dall'ultima sessione; la schermata
   non legge mai la cartella personale di nessuno. L'elenco dei nomi viene riletto ogni 2 secondi, quindi una persona aggiunta o tolta nel frattempo compare subito ([[login-and-session#greeter]]).
6. La schermata tocca un file "ready" ogni 5 secondi. **osyr-getty** lo osserva: se la schermata non compare
   entro 3 minuti, o smette di rispondere per 60 secondi, ferma greetd e dà invece l'accesso di testo semplice. C'è
   sempre un modo per entrare.

## Scegli il tuo nome e digiti la password {#type}

7. Scegli il tuo nome con le frecce o Tab e premi Invio (con una sola persona, la schermata va direttamente alla
   password). Ogni carattere appare come un asterisco.
8. Quando premi Invio, la schermata chiama `login()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#login}}.
   Parla con greetd su un socket locale con piccoli messaggi JSON: `create_session` con il tuo nome, poi, quando greetd
   chiede il segreto, `post_auth_message_response` con la tua password. La schermata dimentica la password subito dopo.

## I controlli: PAM {#pam}

greetd passa la password a [[glossary#pam|PAM]], la libreria Linux che esegue i controlli elencati in
{{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}}. Il `login` della console usa lo stesso elenco.

9. **auth**, in ordine:
   - `pam_faillock.so preauth`: questo account è bloccato per troppe password sbagliate? In tal caso
     **osyr-login-locked** stampa il motivo nella tua lingua e l'accesso si ferma. I limiti sono in
     {{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}}: 10 password sbagliate in 15 minuti bloccano
     l'account per 5 minuti.
   - `pam_unix.so` confronta la password con `/etc/shadow`. Una sbagliata viene contata (`pam_faillock.so authfail`) e
     greetd risponde `auth_error`. La schermata lo dice e, dopo la terza password sbagliata, aspetta prima del tentativo successivo
     (`backoff` in `login.py`: 5, 10, 15 ... fino a 30 secondi).
   - `pam_faillock.so authsucc` azzera il conteggio.
   - `pam_osyr_home.so stash` tiene una copia della password nella memoria di PAM per il passo 13
     (`pam_sm_authenticate` in {{file:package/osyr-pam-home/src/pam_osyr_home.c}}). La copia viene cancellata in ogni caso.
10. **account**: l'account non è bloccato né scaduto; sei membro di `osyr-people` (un account di sistema non ottiene mai
    un desktop); e `pam_osyr_home.so check` esegue `osyr-homekey check`, che guarda il tuo [[glossary#key-file|file della chiave]]
    ([[people-and-homes#key-file]]). Un file della chiave mancante o danneggiato non ferma qui l'accesso: la tua sessione
    si aprirà bloccata, e lo dirà (passo 13).
11. La schermata chiede a greetd di fare `start_session` con il comando `/usr/bin/osyr-session --login`, scrive il proprio file
    "session" (così osyr-getty smette di osservarlo), dice che sta partendo e termina.

## La tua cartella personale si apre {#open}

12. greetd ora apre la sessione. Eseguono i passi **session** di PAM: limiti, ambiente, la tua lingua da
    `/etc/locale.conf`, poi `pam_systemd.so`, che registra la sessione presso [[glossary#logind|logind]] (la parte di systemd che
    sa chi ha fatto l'accesso dove) e crea la tua cartella di runtime `/run/user/<uid>`.
    Avvia anche il tuo gestore di servizi (`systemd --user`), che legge ora il suo elenco di servizi, con la tua
    cartella personale ancora bloccata: quello che vi hai attivato non si vede ancora (il passo 14 rimedia).
13. Per ultimo, `pam_osyr_home.so open` esegue **osyr-homekey open** e scrive la password conservata sul suo standard input. In
    `cmd_open` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_open}}) l'aiutante:
    - controlla di nuovo l'account;
    - apre la chiave della tua cartella personale con la password ([[glossary#argon2id|argon2id]], poi ChaCha20-Poly1305: circa 2 secondi di proposito);
    - controlla che l'identificatore della chiave corrisponda al tuo file della chiave e alla politica di cifratura della tua cartella personale (`give_key`);
    - aggiunge la chiave al kernel. Da questo momento i file in `/home/<you>` possono essere letti.

    Se qualcosa di questo fallisce, la sessione si apre comunque, ma con `OSYR_HOME_LOCKED=1`, e il passo 14 mostra un avviso invece
    del tuo desktop.

## Il tuo desktop parte {#desktop}

14. **osyr-session --login** gira da `/usr`, non dalla tua cartella personale
    ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}}). Con una cartella personale bloccata mostra "your home could not be
    opened" (la tua cartella personale non si è potuta aprire), aspetta Invio e termina la sessione. Se un amministratore ha impostato la tua password (`OSYR_MUST_CHANGE=1`),
    prima te ne chiede una nuova, diversa dalla precedente, e poi mostra la tua nuova [[glossary#recovery-phrase|frase di recupero]], che digiti di nuovo
    in parte (`forced_change_main`, [[people-and-homes#must-change]]); da quel momento la password e la
    frase dell'amministratore non aprono più la tua cartella personale (la chiave della cartella stessa resta la stessa: [[people-and-homes#limits]]). Se una frase è ancora dovuta per un primo accesso interrotto, chiede
    solo quella. Poi avvia la tua shell di accesso.
    Prima, in background, **osyr-user-units** fa rileggere al tuo gestore di servizi il suo elenco, ora che la tua
    cartella personale è aperta, e avviare ciò che hai attivato e non ha mai avviato: i tuoi servizi e timer,
    `osyr schedule`, l'ascolto delle chiamate se l'hai acceso (`to_start` in
    {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#to_start}}, [[login-and-session#user-units]]).
    Crea anche la cartella dove WirePlumber conserva i tuoi volumi e dispositivi audio, e riavvia WirePlumber una volta
    se è fallito su quella cartella perché era partito prima che la tua cartella personale fosse aperta
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py#wireplumber_state}}).
15. La tua shell legge `~/.bash_profile` (fornito in {{file:board/osyr/rootfs-overlay/usr/share/osyr/skel/.bash_profile}}),
    che, su tty1, avvia di nuovo `osyr-session`, questa volta per il desktop. Legge la tua lingua, aggiorna i file della tua shell
    (`osyr-skel-sync`), copia il tuo aspetto nella schermata di accesso in secondo piano (`osyr-login-sync`), aspetta la
    scheda grafica, sceglie un renderer, e avvia **sway** con {{file:board/osyr/rootfs-overlay/etc/sway/config}},
    con il suo output conservato in un registro che non può crescere senza limiti (`osyr-logcap`, [[login-and-session#logcap]]).
16. [[glossary#sway|sway]] avvia la barra, le notifiche, l'osservatore degli appunti, il servizio che ricorda la disposizione degli schermi ([[desktop#screens]]), quello che riapre le finestre della tua ultima sessione (`osyr ui restore watch`, [[desktop#restore]]), il selettore delle finestre di Alt+Tab (`osyr-switcher`, [[desktop#switcher]]) e la barra delle schede del browser (`osyr-tabbar`, [[falken-apps#tabbar]]), mostra un avviso se l'altro browser non è stato tenuto aggiornato ([[the-box#other-browser]]), e apre `osyr-console` sul primo spazio di lavoro:
    le domande del primo avvio se questo è il tuo primo accesso, poi l'assistente ([[desktop]], [[assistant]]).

## Quando esci {#logout}

17. Premi Super+Shift+E (o digiti `osyr-logout` nel lanciatore). **osyr-logout**
    ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py}}) elenca le tue finestre aperte, dato che il loro lavoro non salvato
    va perso, con "Cancel" per primo. Quando scegli "Log out", scrive un marcatore in `$XDG_RUNTIME_DIR/osyr/`, così le finestre che si chiudono da quel momento non vengono registrate come chiuse; poi chiude in ordine l'altro browser, Firefox, se è aperto, così che le sue finestre possano tornare la volta dopo (al massimo 15 secondi, [[the-box#other-browser-quit]]), e dice a sway di uscire.
18. sway termina. **osyr-session** trova il marcatore e termina invece di lasciare una shell su tty1 (una shell resta solo
    quando sway non è partito, o dopo qualsiasi fallimento sulla chiavetta USB; su un computer installato un desktop che
    va in crash termina la sessione allo stesso modo). È stato avviato con `exec`, quindi il tuo accesso finisce con esso. Poi
    `pam_osyr_home.so` esegue **osyr-homekey close**. Se non hai altre sessioni aperte, chiede ai tuoi programmi rimasti
    di terminare, dà loro fino a 5 secondi, uccide ciò che resta e toglie la tua chiave dal kernel: la tua cartella
    personale è bloccata prima che il programma di accesso termini ([[people-and-homes#sweep]]). greetd mostra di nuovo la schermata di accesso, e osyr-getty esegue la passata di pulizia ancora una volta, nel caso fosse rimasto qualcosa.
    Vedi [[login-and-session#logout]].

:::why
Ogni programma qui fa un piccolo lavoro e tiene il meno possibile. La schermata non ha privilegi e non vede mai la tua
cartella personale; greetd e PAM, che sono standard e ben revisionati, decidono se la password è giusta; il modulo PAM si limita a
portare la password da un passo al successivo; e l'unico programma che maneggia le chiavi, `osyr-homekey`, riceve la
password solo dopo che ogni controllo è passato. Se la parte grafica si rompe, l'accesso di testo del passo 6 funziona comunque.
:::

I pezzi in modo più approfondito: [[login-and-session]] e [[people-and-homes]]. Cosa succede se hai dimenticato la password:
[[when-you-forget-your-password]].
