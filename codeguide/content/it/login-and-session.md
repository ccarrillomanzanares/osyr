---
id: login-and-session
title: La schermata di accesso, la sessione e la schermata di blocco
short: Accesso e sessione
summary: Chi accede e come: osyr-getty su tty1, la schermata di accesso di greetd disegnata in un terminale, gli stack PAM, osyr-session che avvia sway, i servizi propri della persona una volta aperta la sua cartella personale, la disconnessione e la schermata di blocco.
commit: c938481d
---

## Perché esiste questo pezzo {#why}

Dopo l'avvio del computer, qualcuno deve decidere chi può usarlo e poi avviare il desktop di quella persona. Su OSYR
questo deve funzionare in tre situazioni diverse:

- sulla **chiavetta USB**, dove c'è una sola persona, `osyr`, e nessuna password: il desktop deve semplicemente
  comparire;
- su un **disco installato**, dove ogni persona ha una password e una cartella personale cifrata
  ([[people-and-homes]]): una schermata di accesso deve elencare le persone, controllare la password e passarla al
  programma che apre la cartella personale;
- quando qualcosa **si rompe** (nessuna scheda grafica, la schermata grafica va in crash): deve comunque esserci un
  modo per entrare.

Accanto al primo compito ce n'è un secondo: quando una persona si allontana dalla scrivania, o il computer va in
sospensione, lo schermo deve bloccarsi, e la schermata bloccata deve dire cosa fare.

Il progetto è una catena di piccoli programmi, ognuno con un solo compito e che si fida il meno possibile. L'intero
evento, passo per passo, è raccontato in [[when-you-log-in]]; questo capitolo spiega ogni anello della catena e dove
si trova.

## La catena in breve {#chain}

| Pezzo | File | Eseguito come | Compito |
| --- | --- | --- | --- |
| `osyr-getty` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}} | root | decide come si accede su tty1, avvia greetd, lo sorveglia, ripiega sull'accesso in modalità testo |
| greetd | {{file:package/greetd/greetd.mk}} | root, poi la persona | il demone di accesso: parla con PAM e avvia la sessione |
| `osyr-greeter` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} | `osyr-greeter` | la schermata vera e propria: cage e foot, l'elenco dei nomi, il campo della password |
| `login.py` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} | entrambi i lati | ciò che la schermata e le console condividono: l'aspetto, le parole, il client di greetd |
| stack PAM | {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} e altri | dentro greetd | controllano la password, contano i fallimenti, aprono la sessione |
| `osyr-session` | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} | la persona | il primo programma della sessione: avvisi, poi sway |
| `osyr-console` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} | la persona | la finestra che sway apre per prima: le domande del primo avvio, poi l'assistente |
| la schermata di blocco | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py}}, swaylock | la persona | la schermata quando il computer è inattivo o in sospensione |

### Parole usate qui {#terms}

- **tty1** è la prima console di testo. Su OSYR è il posto dove viene mostrato l'accesso, anche quando
  l'immagine è grafica.
- **greetd** è un piccolo demone di accesso. Non disegna nulla: un programma separato (il "greeter") gli chiede, tramite
  un socket locale, di far accedere qualcuno.
- **PAM** è la libreria di Linux che esegue i controlli di un accesso: un elenco di moduli in un file sotto
  `/etc/pam.d/`.
- **cage** è un display grafico minimo che mostra un solo programma a schermo intero. **foot** è un terminale. La
  schermata di accesso è un programma di testo disegnato dentro [[glossary#foot|foot]] dentro [[glossary#cage|cage]].
- **sway** è il desktop ([[desktop]]); **swaylock** è il programma che lo blocca.

## Decidere come accedere: osyr-getty {#getty}

Su un Linux normale, un programma chiamato `agetty` mostra "login:" su [[glossary#tty1|tty1]]. OSYR cambia questo con un
drop-in di systemd, {{file:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/autologin.conf}}: esegue
`osyr-getty` al posto di `agetty`, con `Restart=always` e `RestartSec=0`, così quando termina systemd lo riavvia
subito. È così che la schermata di accesso ritorna dopo che una persona si disconnette.

`osyr-getty` è uno script di shell. La sua prima decisione è **installato o no**: il disco conta come installato quando
esiste `/etc/osyr/install.conf` oppure `/etc/fstab` monta `/home`.

- Non installato (la chiavetta USB): esegue `agetty --autologin osyr`. È il vecchio comportamento, invariato.
- Installato: sempre una password, con una sola persona o con più persone.

Per un disco installato sceglie poi la schermata (`screen_choice`): grafica, oppure l'accesso in modalità testo con un
motivo. L'accesso in modalità testo viene scelto quando la riga del kernel contiene `osyr.login=text`, quando in questo
avvio c'è già stato un errore grafico (`/run/osyr/greeter-failed`), quando mancano [[glossary#greetd|greetd]], il
greeter, cage, foot o la configurazione, quando l'account `osyr-greeter` non esiste, o quando non è elencato nessuno.
Le stesse decisioni si possono stampare senza cambiare nulla: `osyr-getty --decide`, `--decide-screen`, `--people` e
`--home` (li usano i test e `osyr-hwtest`).

Chi viene elencato lo stabilisce `listed`, che chiama `multiuser.people()` ([[people-and-homes#roles]]). Legge soltanto
`/etc/passwd` e `/etc/group`, mai l'interno di una cartella personale. Se non trova nessuno (una macchina i cui account
hanno perso il gruppo), ripiega sui nomi che `install.conf` indica in `ADMINS=` e `LOGIN_USER=`.

:::why
Ogni errore finisce nell'accesso in modalità testo con password, mai in una console senza password e mai in un
computer da cui non si può entrare. Per questo `osyr-getty` è uno script di shell con poche dipendenze: è l'ultima
linea di difesa, quindi deve funzionare anche quando i programmi Python, la grafica o greetd non funzionano.
:::

### Prima che compaia la schermata {#getty-before}

Per il percorso grafico, `graphical()` esegue questi passi in ordine:

1. Aspetta una vera scheda grafica, fino a `GPU_WAIT` = 45 secondi (`gpu_ready`). Salta il framebuffer semplice del
   firmware (`simpledrm`, `efifb`...) perché su alcuni computer il driver vero lo sostituisce pochi secondi dopo, e
   una schermata disegnata sul vecchio muore. Se non arriva nient'altro, usa il framebuffer semplice; se non c'è
   alcuna scheda, rinuncia (codice 2).
2. Esegue `sweep`: `osyr-homekey sweep` (limitato a `SWEEP_WAIT` = 30 secondi) rimuove le chiavi di chi non ha
   effettuato l'accesso ([[people-and-homes]]).
3. Esegue `close_homes`: ogni cartella personale viene portata a modalità 0700, e vengono chiuse anche le cartelle
   proprie di OSYR al suo interno (`ownfolders.py`). Dentro una cartella personale non si legge nulla.
4. Scrive l'elenco dei nomi in `/run/osyr/login-users` (`write_users`).
5. Rimuove i vecchi segni di pronto, sessione e recupero, e avvia greetd con
   {{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}.

### Sorvegliare la schermata {#getty-watch}

Poi `osyr-getty` resta e sorveglia greetd. Aspetta il **file di pronto** della schermata; se la schermata non è
comparsa entro `SHOW_WAIT` = 180 secondi, ferma greetd. Dopo di che, ogni 2 secondi controlla che il file di pronto
sia stato toccato entro `STALE` = 60 secondi (la schermata lo tocca ogni 5 secondi, `HEARTBEAT` in `osyr-greeter`).
Un file vecchio significa che la schermata si è bloccata: greetd viene fermato. Finché una persona ha effettuato
l'accesso, esiste il **file di sessione** della schermata e la sorveglianza si ferma. Quando il file di pronto torna
dopo una sessione, le cartelle personali delle persone vengono di nuovo ripulite e l'elenco viene riscritto.

Se greetd termina o viene fermato, `osyr-getty` registra il motivo (`no-graphics-card`, `cannot-write-run`,
`greetd-ended-N`, `screen-not-shown`, `screen-stopped`) in `/run/osyr/greeter-failed`, termina i processi rimasti
della schermata (`loginctl terminate-user osyr-greeter`), riporta tty1 in modalità testo, stampa "the login screen is
not available (why); log in here." (la schermata di accesso non è disponibile (motivo); accedi qui.) ed esegue
`agetty`.

C'è un caso che non è un errore: **"Forgot your password?"** (Hai dimenticato la password?). Quando la persona lo
sceglie, la schermata scrive il proprio file di recupero e termina. `osyr-getty` lo vede ed esegue la console di
recupero su questo stesso tty, come root (`recover_console` in `login.py`, vedi sotto). Poi esce, e systemd lo
riavvia, così la schermata ritorna.

## greetd e la sua configurazione {#greetd}

greetd viene compilato da [[glossary#buildroot|Buildroot]] a partire da {{file:package/greetd/greetd.mk}} (versione
0.10.3, solo il demone, scritto in Rust). La sua configurazione,
{{file:board/osyr/rootfs-overlay/etc/greetd/osyr.toml}}, dice queste cose: usa il terminale virtuale 1; usa il
servizio [[glossary#pam|PAM]] `greetd` per la sessione della persona; esegui `/usr/lib/osyr/osyr-greeter` come utente
`osyr-greeter` con il servizio PAM `greetd-greeter`. greetd non è un servizio systemd a sé: lo avvia `osyr-getty` come
processo figlio.

### L'account della schermata {#greeter-account}

La schermata di accesso viene eseguita come `osyr-greeter` (uid 970, `board/osyr/users.txt`): nessuna password,
nessuna cartella personale, shell `/bin/false`. Altri tre file la limitano:

- {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}}: greetd apre la sessione di questo account senza
  chiedere nulla, ma chiama comunque il passo delle credenziali di PAM. Lo stack ha successo solo per
  `osyr-greeter` (`pam_succeed_if.so user = osyr-greeter`), quindi in questo modo non si può far accedere nessun
  altro account.
- {{file:board/osyr/rootfs-overlay/etc/systemd/system/user-970.slice.d/osyr-greeter.conf}}: nessuna rete IP
  (`IPAddressDeny=any`), al massimo 400 MB di memoria e 128 task, e solo dispositivi di terminale, grafica e input.
- {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-greeter.conf}}: crea `/run/osyr-greeter` (modalità 0750), la
  cartella di lavoro della schermata, e porta ogni cartella personale in `/home` a modalità 0700.

{{file:board/osyr/rootfs-overlay/etc/systemd/logind.conf.d/osyr-greeter.conf}} imposta `KillUserProcesses=yes`: quando
una sessione termina, non resta in esecuzione nulla di quell'utente. Per l'utente della schermata è una pulizia; per le
persone lavora accanto a `osyr-homekey close`, che termina lui stesso i loro programmi prima di bloccare la cartella personale ([[people-and-homes#sweep]]).

## La schermata: osyr-greeter {#greeter}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}} è un unico file Python con tre modalità.

**Il lanciatore** (nessun argomento, `launch`). Per prima cosa applica un filtro alle proprie chiamate di sistema
(`restrict_sockets` in `login.py`): da quel momento, lui e tutto ciò che avvia possono creare solo socket Unix e
netlink, e `io_uring` è rifiutato. Netlink è il modo in cui la schermata legge dal kernel il nome del Wi-Fi senza
alcuna rete IP (`wifi_ssids`). Poi legge l'aspetto, sceglie la disposizione della tastiera, chiede a `osyr-gpu-probe`
se la scheda grafica funziona (se no, `WLR_RENDERER=pixman`, disegnando con il processore) e avvia
`cage -d -s -- foot -c /etc/osyr/greeter/foot.ini ... osyr-greeter --screen`. Se cage fallisce, riprova una volta,
disegnando con il processore (pixman): quando è fallito prima che la schermata comparisse, o quando la scheda grafica
è sparita sotto una schermata già mostrata. Le opzioni di foot portano i colori della persona; il file
{{file:board/osyr/rootfs-overlay/etc/osyr/greeter/foot.ini}} contiene il carattere, la modalità a schermo intero e un
ripiego scuro.

**La schermata** (`--screen`, classe `Screen`). Legge le persone con `login.login_users()`, mostra il logo come
immagine sixel (un modo per disegnare un'immagine in un terminale), i nomi, il campo della password, l'orologio, la
versione e il nome della rete. I tasti freccia o Tab scelgono un nome; Invio sull'ultima voce, "Forgot your
password?", termina la schermata di proposito. Nel campo ogni carattere appare come un asterisco, e Esc torna
all'elenco. All'Invio, `Screen.submit` chiama `login.login()` e, dopo la terza password sbagliata, aspetta
(`login.backoff`: 5, 10, 15 ... al massimo 30 secondi, in aggiunta all'attesa propria di PAM). Ogni passo va nel
journal (tag `osyr-greeter`), mai la password.

La schermata rilegge l'elenco delle persone ogni `PEOPLE_EVERY` = 2 secondi: a `screen` viene dato `login.login_users` come `people`, quindi una persona aggiunta o tolta con `osyr people` compare o sparisce senza riavviare il computer. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter#Screen.refresh_users}} mantiene il vecchio elenco quando il nuovo è vuoto (così c'è sempre qualcuno con cui entrare) o uguale. Se viene tolta la persona di cui si sta digitando la password, la schermata torna all'elenco; la scelta resta sullo stesso nome. Se l'elenco non si può leggere, viene scritto nel journal una volta per tipo di errore e l'elenco resta com'era.

**L'anteprima** (`--preview THEME ACCENT LANG`): la stessa schermata senza greetd. {{file:scripts/login-preview.sh}}
la esegue in un container per produrre le immagini delle schermate di accesso e di blocco per la documentazione
(richiede Docker e non fa parte dell'immagine).

### Ciò che la schermata condivide con il resto: login.py {#login-py}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}} contiene ciò che serve sia alla schermata sia alle
console di testo. A parte l'immagine del logo, disegnata con Pillow, usa solo la libreria standard e i moduli propri
di OSYR.

- **Lo specchio.** La schermata deve somigliare al desktop della persona (tema, colore d'accento, lingua, tastiera),
  ma non deve mai leggere la cartella personale di una persona. Quindi la sessione della persona copia quattro
  impostazioni in un file di sistema, `/var/lib/osyr/login-look.conf` (`MIRROR`). Lo fa il programma
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-sync}} a ogni accesso (`osyr-session` lo esegue in
  secondo piano), e i comandi dell'aspetto chiamano `login.sync_later` dopo ogni modifica. `sync` scrive tramite
  l'helper root `osyr-settings-root login-look`, e `mirror_text` rifiuta tutto ciò che è fuori dagli elenchi fissi,
  quindi nulla di ciò che una persona digita arriva al file. `read_mirror` lo legge in modo rigoroso: tutto ciò che è
  sconosciuto diventa il valore predefinito. Prima del primo accesso, `screen_look` prende la lingua da
  `/etc/locale.conf` e la tastiera dalla mappa dei tasti della console.
- **Le parole.** `WORDS` contiene i messaggi della schermata in sette lingue; `colours` contiene la tavolozza di ogni
  aspetto ([[desktop]]).
- **Il client di greetd.** `Greetd` parla con il socket di greetd (`$GREETD_SOCK`): una lunghezza di 4 byte
  nell'ordine dei byte della macchina, poi JSON. `login()` esegue un tentativo: `create_session`, poi
  `post_auth_message_response` con la password, poi `start_session` con il comando `/usr/bin/osyr-session --login`.
  Restituisce `ok`, `wrong` o `error`. Una domanda a cui questa schermata non sa rispondere (un prompt visibile, un
  secondo segreto) annulla la sessione.
- **Le console di testo intorno a un accesso** (vedi "Quando c'è un problema con la cartella personale o con la
  password" più sotto).

## I controlli: gli stack PAM {#pam}

Gli stack PAM sono elenchi di righe; ogni riga indica un modulo e dice cosa fare con la sua risposta. OSYR ne
distribuisce questi:

| File | Usato da | Nota |
| --- | --- | --- |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd}} | la sessione della persona tramite la schermata di accesso | il controllo completo, sotto |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/login}} | la console di testo e l'accesso automatico della chiavetta | lo stesso stack di `greetd` |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/greetd-greeter}} | la sessione della schermata stessa | ha successo solo per `osyr-greeter` |
| {{file:board/osyr/rootfs-overlay/etc/pam.d/system-auth}} | `passwd`, `chpasswd` e gli strumenti shadow | semplice `pam_unix` |

Due accessi che usano lo stesso stack significano che controllano sempre allo stesso modo. In `greetd` e `login`
l'ordine è:

1. **auth**: `pam_faillock preauth` (l'account è bloccato?); se sì `pam_exec` esegue `osyr-login-locked` e l'accesso
   si ferma; poi `pam_unix` controlla la password; una password sbagliata viene contata (`authfail`), una giusta
   azzera il conteggio (`authsucc`); poi `pam_osyr_home stash` tiene la password in memoria per il passo della
   sessione. I salti `[success=1 ...]` contano le righe di un tipo; i test li ricalcolano (`tests/login_cases.py`).
2. **account**: non bloccato né scaduto; la persona è nel gruppo `osyr-people`; e `pam_osyr_home check` esamina il suo
   [[glossary#key-file|file della chiave]]. Se manca, l'accesso non viene rifiutato: `check` passa, `open` più sotto
   non può aprire la cartella personale, e la sessione si apre bloccata (lo dice `osyr-session --locked-home`).
3. **password**: per una persona, il cambio di password tramite PAM è negato (`pam_deny`), perché cambiarla deve
   anche rimpacchettare la chiave della cartella personale: lo fa soltanto `osyr-homekey`.
4. **session**: limiti, ambiente (compresa la lingua da `/etc/locale.conf`), `pam_systemd` (registra la sessione
   presso [[glossary#logind|logind]] e crea `/run/user/<uid>`), e per ultimo `pam_osyr_home open`, che sblocca la
   cartella personale. Il modulo è spiegato in [[people-and-homes]].

{{file:board/osyr/rootfs-overlay/etc/security/faillock.conf}} imposta il blocco: `deny = 10` password sbagliate entro
`fail_interval = 900` secondi bloccano l'account per `unlock_time = 300` secondi. Root non viene mai bloccato. Il
conteggio è in `/run/faillock`, quindi un riavvio lo azzera.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-login-locked}} stampa il messaggio di "bloccato" nella lingua della
persona (letta dallo specchio, mai dalla cartella personale), scrive una riga nel log di sistema ed esce sempre con
1.

## La sessione: osyr-session e osyr-console {#session}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-session}} è uno script di shell che viene eseguito due volte in un
accesso.

- **`osyr-session --login`**: ciò che avvia greetd. Si trova in `/usr`, non nella cartella personale della persona,
  quindi può funzionare anche quando la cartella personale non si è aperta. Se `OSYR_HOME_LOCKED=1` (impostato dal
  modulo PAM), mostra l'avviso "your home could not be opened" (la tua cartella personale non è stata aperta) e termina.
  Poi la sua funzione `forced_change` esegue i passi del primo accesso: se `OSYR_MUST_CHANGE=1` (un amministratore ha
  creato o reimpostato la password), una password propria della persona e una frase di recupero propria
  (`forced_change_main`; lasciarla vuota o esaurire i tentativi termina la sessione); altrimenti, se c'è il file di
  promemoria `~/.local/state/osyr/phrase-due`, solo la frase ancora dovuta (`phrase_due_main`, che non termina mai la
  sessione). Poi esporta `OSYR_MUST_CHANGE=done`, così nulla viene eseguito due volte, e avvia la shell di accesso della
  persona.
- **`osyr-session`** (da `~/.bash_profile` su tty1): legge la lingua della persona, crea `~/.local/state/osyr` con
  modalità 0700, aggiorna i file della shell (`osyr-skel-sync`), avvia in secondo piano `osyr-login-sync` e
  `osyr-notices show`, aspetta la scheda grafica, esegue `osyr-gpu-probe` (senza un driver 3D utilizzabile imposta
  `WLR_RENDERER=pixman`, perché i thread del processore servono al modello) e avvia `sway -c /etc/sway/config`. Se sway
  fallisce con "Found 0 GPUs" o "Failed to create renderer", riprova una volta. Il log è
  `~/.local/state/osyr/sway.log` (più sotto, "Un registro che resta piccolo"). Come finisce è spiegato in "Disconnettersi" più sotto.
- **`osyr-session --first-login`**: solo i passi del primo accesso, per un accesso su una **console di testo** (tty2,
  la linea seriale, l'accesso in modalità testo di tty1). {{file:board/osyr/rootfs-overlay/etc/profile.d/osyr-home.sh}},
  che `/etc/profile` legge prima dei file propri della persona, lo esegue quando il modulo PAM ha impostato
  `OSYR_MUST_CHANGE=1` o c'è il promemoria `phrase-due`; lasciare vuota la password (o Ctrl+D) fa disconnettere, come sulla
  schermata. Ctrl+C e Ctrl+\ vengono ignorati durante questi passi (il file avvia l'helper da una subshell che li
  ignora, poi `exec`): una shell di accesso il cui figlio fosse morto per Ctrl+C smetterebbe di leggere `/etc/profile` e
  darebbe una shell, che salterebbe il cambio. Quando il modulo PAM ha impostato `OSYR_HOME_LOCKED=1`, lo stesso file stampa invece l'avviso "home could
  not be opened", va in `/` e lascia la console aperta, perché un amministratore potrebbe averne bisogno per le
  riparazioni. Non fa nulla in un terminale grafico (`WAYLAND_DISPLAY` impostato), in una shell non interattiva, o una
  volta che `OSYR_MUST_CHANGE=done`.

Entrambe le strade, `osyr-session --login` della schermata (dopo `forced_change`) e `osyr-home.sh` su una console di testo con la cartella personale aperta (dopo quei passi, se ce ne sono stati), avviano `osyr-user-units` in background (sotto).

#### Un registro che resta piccolo: osyr-logcap {#logcap}

`sway.log` contiene l'output di sway e l'output degli errori di ogni programma che sway avvia. Dopo un risveglio dalla
sospensione, un errore grafico si è ripetuto 18.567 volte, 3,7 MB in un pomeriggio. Per questo `osyr-session` avvia sway
attraverso {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-logcap}} (codice in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logcap.py}}), nella sua funzione `run_sway`:

- una riga viene confrontata senza il suo orario e con i numeri cancellati (`key_of`); le prime `REPEAT_FIRST` (5) volte
  viene scritta così com'è arrivata, poi viene solo contata, e una riga "(the next line repeated, N more times so far: ...)"
  viene scritta quando il conteggio arriva a 10, 100, 1000..., e "(a line repeated N more times in all: ...)" alla fine per le altre;
- il file smette di crescere a `CAP` (1 MiB; una riga, con il nome del log, lo dice); le ultime `TAIL_LINES` (200) righe continuano in `sway.log.tail`,
  riscritto ogni pochi secondi e alla fine, così la fine di una sessione lunga c'è ancora;
- il registro è un file della persona (0600, mai seguito attraverso un collegamento); una scrittura che fallisce ferma
  il registro, mai sway. SIGTERM, SIGHUP, SIGINT e SIGQUIT vengono passati a sway.

Il codice di uscita è quello di sway, così i nuovi tentativi descritti sopra funzionano ancora. `osyr-logcap` crea un
file "pronto" appena sway è partito: un errore prima di allora (l'aiutante manca o non può girare, o il codice 125, il
registro non si è potuto aprire) è dell'aiutante stesso, e `osyr-session` avvia allora sway facendogli scrivere il file
da sé, come prima. Una volta partito sway, questa via di riserva non lo avvia mai una seconda volta.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-console}} è ciò che sway esegue nella sua prima finestra
([[desktop]]): avvia `osyr-firstboot` e, se ha finito, l'assistente `osyr-chat` ([[assistant]]) in un ciclo. Uscendo
dall'assistente si può premere Invio per riaprirlo, oppure scrivere `shell` per restare in un terminale. Dalla v0.76.0 ciò che è stato digitato o incollato
prima di quella proposta, o prima che si apra una shell, viene scartato (`drop_waiting`), e una riga incollata aspetta Invio.

### I servizi propri della persona: osyr-user-units {#user-units}

`pam_systemd` avvia il gestore utente di systemd della persona (`systemd --user`) e lo aspetta, e solo dopo
`pam_osyr_home open` aggiunge la chiave della cartella personale, circa tre secondi più tardi. Quando il gestore parte,
legge le sue cartelle di unità e calcola cosa vuole `default.target`: con la cartella personale ancora bloccata non può
leggere `~/.config/systemd/user`. Così i servizi e i timer che una persona aveva creato, i collegamenti di
`systemctl --user enable` (anche a unità fornite in `/usr/lib/systemd/user`, come `osyr-call-ring` o
`osyr-sync.timer`), ogni `osyr schedule` e `~/.config/environment.d` erano invisibili all'accesso, e un'unità fornita
la cui condizione guarda nella cartella personale (`osyr-call.service`) veniva saltata. Visto su un portatile il 17 Dec
2026: due unità attivate sono partite solo dopo un `systemctl --user restart` a mano.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-user-units}} (codice in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/userunits.py}}) lo ripara una volta aperta la cartella personale.
Gira come la persona, mai come root, e mai quando `OSYR_HOME_LOCKED=1`:

1. `systemctl --user daemon-reload`: il gestore rilegge le sue cartelle, i collegamenti e `environment.d`.
2. `to_start` percorre ciò che `default.target` si porta dietro (Wants, Requires, Upholds) attraverso ogni unità che
   gira o aspetta ancora di partire, e tiene ogni unità che questo gestore non ha **mai** avviato: inattiva, nessun
   lavoro in coda e `InactiveExitTimestampMonotonic` uguale a 0 (systemd conserva quel tempo attraverso un
   ricaricamento).
3. Un `systemctl --user start --no-block` per ciascuna di quelle unità, così una che non si può nemmeno mettere in coda
   (richiede un'unità che non esiste) fallisce da sola. `names_of` legge i nomi annullando le virgolette di systemd: un
   nome con escape, come l'istanza di un modello fatta con `systemd-escape`, arriva tra virgolette doppie con la barra
   rovesciata raddoppiata.
4. `wireplumber_state` sistema le impostazioni audio. WirePlumber (il programma che sceglie i dispositivi audio e ne
   conserva i volumi) parte con il gestore, prima che la cartella personale sia aperta; non poteva creare
   `~/.local/state/wireplumber` ("Required key not available") e non ci riprovava, così i volumi, il livello del
   microfono e il dispositivo predefinito venivano dimenticati a ogni accesso (visto su un portatile con la v0.72, 22
   dicembre 2026). Ora la cartella viene creata qui (0700), e WirePlumber viene riavviato **una volta** (`--no-block`)
   solo quando il journal della sua esecuzione attuale (il suo `InvocationID`, letto da `journal_has_failure`) mostra
   quell'errore (`WP_FAILED`). Nessun errore nel journal: viene lasciato in pace, così un accesso successivo nello
   stesso avvio non riavvia mai un WirePlumber sano. Il WirePlumber della schermata di accesso appartiene a un altro
   account e non viene toccato.

Niente parte due volte: un'unità che gira, un oneshot già eseguito, un'unità fallita e una che la persona ha fermato
hanno tutte un tempo e vengono lasciate stare. Un semplice `systemctl --user start default.target` è stato provato e
scartato: rieseguiva un oneshot già finito e non avviava i nuovi timer, perché `timers.target` era già attivo. Due
accessi nello stesso momento si danno il turno con un lucchetto in `$XDG_RUNTIME_DIR/osyr`. Il risultato è una riga
`user-units` in `tools.log` ([[diagnostics]]); un errore non ferma mai l'accesso. Avviato dall'albero, per esempio da
un test sul computer di uno sviluppatore, non fa nulla a meno che il test non lo chieda (`OSYR_USER_UNITS_TREE=1`),
quindi non tocca mai il gestore dello sviluppatore.

Si esegue una volta per accesso: la prima shell di accesso esporta `OSYR_USER_UNITS=started`, così un `bash -l`
annidato o una finestra di tmux non lo rieseguono, e `sudo -i` (root) non lo esegue mai. La riga `user-units` di
`tools.log` porta solo conteggi, per esempio `ok OK "3 started, 0 failed, 0 skipped"`, oppure `partial PARTIAL` quando
un'unità è fallita; skipped conta i nomi che non sono nomi di unità, e ", walk cut" dice che il limite di 1000 unità ha
interrotto il percorso. ", wireplumber restarted" (o "restart_failed") si aggiunge quando il passo 4 lo ha riavviato. Se il codice di OSYR non si può nemmeno caricare, il programma lascia comunque
`user-units fail IMPORT` tramite `osyr-trace`. `osyr-call-ring` e `osyr-sync.timer` hanno una sezione `[Install]`
perché `enable` funzioni, e restano spenti per tutti grazie a {{file:board/osyr/rootfs-overlay/etc/systemd/user-preset/10-osyr.preset}}.

### Disconnettersi {#logout}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-logout}} (codice in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/logout.py#main}}) è ciò che esegue Super+Shift+E ([[desktop]]), e si
può anche digitare nel lanciatore (Super+D). Prima chiede, nella lingua della persona, con il menu del lanciatore
(`osyr-menu`): "Cancel" è la prima riga, poi "Log out", poi i titoli delle finestre aperte (`windows()` legge l'albero
di sway; al massimo `MAX_LISTED` = 8, poi "and N more"), perché il lavoro non salvato in esse va perso. Escape o
"Cancel" non cambiano nulla. Su "Log out", prima `close_browser()` fa chiudere a OSYR Browser le sue finestre in ordine mentre hanno ancora uno schermo, così che possano tornare la volta dopo ([[the-box#other-browser-quit]]): aspetta al massimo 15 secondi, per niente quando quel browser non è in esecuzione, e un errore viene scritto nel log (`BROWSER_STILL_RUNNING`, `BROWSER_QUIT_FAILED`) ma non ferma mai la disconnessione. Dalla v0.76.0 il file segno nominato di seguito è già scritto prima (`mark()`), così ciò che si chiude non viene registrato come chiuso. Poi `leave()` scrive un file segno, `$XDG_RUNTIME_DIR/osyr/logout` (modalità
0600, mai attraverso un link), ed esegue `swaymsg exit`; se sway non lo accetta, il segno viene rimosso di nuovo e un
avviso dice che la sessione è ancora aperta. Un `exit` fallito conta comunque come accettato se sway non risponde più subito dopo (`sway_answers()` chiede `swaymsg -t get_version` fino a tre volte): sway spesso termina prima di inviare la risposta a `exit`, e senza questo il segno verrebbe rimosso anche se la sessione si stava chiudendo. `osyr-logout --now` salta la domanda. Fuori dal desktop si rifiuta (uscita
2, `NOT_IN_DESKTOP`).

Quando sway termina, `osyr-session` decide cosa è successo. Rimuove qualsiasi vecchio segno prima di avviare sway e
misura per quanto tempo sway è rimasto in esecuzione:

| Come è terminato sway | Cosa fa `osyr-session` |
| --- | --- |
| il segno c'è (un file vero, non un link) | la persona si è disconnessa: esce |
| codice di uscita 0 dopo almeno `QUICK` = 10 secondi (`OSYR_SESSION_QUICK`): `swaymsg exit` digitato a mano, logind che termina la sessione | lo stesso: esce |
| su un computer installato (`/etc/osyr/install.conf` c'è): sway è rimasto in esecuzione almeno 10 secondi e poi è fallito (un crash) | dice "the desktop stopped" con il percorso del log, scrive una traccia (`session crash-end`), aspetta 5 secondi ed esce: la sessione termina, la cartella personale si blocca e torna la schermata di accesso |
| sway non è riuscito ad avviarsi o è terminato entro 10 secondi, o qualsiasi fallimento sulla chiavetta USB | una shell su tty1 con il percorso del log e "Type 'exec osyr-session' to retry" (digita 'exec osyr-session' per riprovare), l'unico modo per riparare, mai un ciclo di accessi |

Un desktop terminato senza `osyr-logout` (la seconda e la terza riga) non ha chiuso prima il browser. Quel browser
si sta allora chiudendo da sé e annota le sue finestre aperte, quindi `osyr-session` lo aspetta (`browser_quit`, al
massimo gli stessi 15 secondi) prima di uscire, perché la fine della sessione ferma tutti i programmi in una volta. Dopo
`osyr-logout` non aspetta una seconda volta. Quando il computer viene spento o riavviato, un'unità di sistema fa questo
lavoro prima che le sessioni vengano fermate ([[the-box#other-browser-quit]]).

Poiché `~/.bash_profile` ha avviato `osyr-session` con `exec`, la sua uscita termina l'accesso: PAM chiude la sessione
(`osyr-homekey close` termina i programmi della persona e rimuove la chiave della cartella personale, a meno che la persona non abbia un'altra sessione aperta,
[[people-and-homes#sweep]]) e greetd mostra di nuovo la schermata di accesso, cosa che `osyr-getty` vede come il
ritorno del file di pronto (vedi "Sorvegliare la schermata"). Sulla chiavetta USB l'accesso automatico avvia di nuovo
il desktop.

Un crash su un computer installato termina la sessione perché una shell lasciata su tty1 con la cartella personale
aperta sarebbe un modo per aggirare la schermata di blocco (uno sway che va in crash sotto swaylock). Un desktop che
non è mai partito riceve invece la shell, perché è l'unico modo per riparare dalla schermata; non è un ciclo, perché la
schermata di accesso chiede di nuovo la password. Sulla chiavetta USB ogni fallimento ottiene la shell: il suo accesso
automatico avvierebbe di continuo un desktop che va in crash. Prima della v0.60.0, Super+Shift+E eseguiva `swaymsg exit` e lasciava sempre una shell su tty1, con
l'accesso già effettuato, per chi veniva dopo.

## Quando c'è un problema con la cartella personale o con la password {#consoles}

In `login.py` vivono quattro piccole schermate di testo, nella lingua della schermata, come semplici programmi da
terminale (`Console` legge una risposta con un timeout e senza eco per i segreti; l'eco viene disattivato prima che la domanda sia mostrata, quindi ciò che si digita dopo la
comparsa non viene né mostrato né perso):

| Schermata | Avviata da | Quando | Cosa fa |
| --- | --- | --- | --- |
| `locked_main` | `osyr-session --locked-home` | la cartella personale non si è aperta | lo dice e aspetta Invio; la sessione termina |
| `forced_change_main` | `osyr-session` | la password è stata impostata da un amministratore (`OSYR_MUST_CHANGE=1`) | chiede la password attuale e quella nuova (due volte; la stessa di prima viene rifiutata, `SAME_PASSWORD`), poi chiama `osyr-homekey passwd`, poi mostra la nuova frase di recupero propria della persona e ne richiede due gruppi (`own_phrase_step`, [[people-and-homes#must-change]]); 5 tentativi |
| `phrase_due_main` | `osyr-session` | una frase di recupero ancora dovuta (`phrase-due`) | chiede la password, `osyr-homekey recovery` crea una nuova frase, mostrata e digitata di nuovo; se lasciata vuota, ritorna al prossimo accesso; 3 tentativi; non termina mai la sessione |
| `recover_console` | `osyr-getty`, come root | "Forgot your password?" | chiede il nome, la frase di recupero e una nuova password e chiama `osyr-homekey recover`; 3 tentativi |

Prima di recuperare qualcuno, `recover_account_ok` chiede allo stack account `osyr-recover` di PAM
({{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, [[people-and-homes]]) se l'account può essere recuperato,
tramite la libreria C con `ctypes`. Dopo un recupero riuscito `reset_faillock` azzera il conteggio dei fallimenti,
così le password sbagliate tentate con quella dimenticata non bloccano quella nuova. I segreti vanno solo
all'input standard dell'helper e non vengono mai registrati nel log.

## La schermata di blocco {#lock}

Lo stesso aspetto viene riusato quando lo schermo si blocca. Il blocco avviene in tre situazioni:

| Quando | Chi lo chiede | File |
| --- | --- | --- |
| tempo di inattività (20 minuti per impostazione predefinita) | `swayidle`, avviato da `osyr-idle` | {{file:board/osyr/rootfs-overlay/usr/bin/osyr-idle}} ([[desktop]]) |
| un tasto, o il blocco di logind (il coperchio, `loginctl lock-session`) | `osyr-idle lock-now` (Super+Ctrl+L), `osyr-idle lock-fast` | lo stesso |
| prima di ogni sospensione | `osyr-sleep-lock`, eseguito da systemd | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-sleep-lock}} |

Tutti e tre finiscono allo stesso modo: `osyr-idle` esegue `osyr-lockimage`, poi `swaylock` con l'aspetto della
persona ({{file:board/osyr/rootfs-overlay/etc/swaylock/config}} per l'aspetto scuro predefinito; gli altri aspetti
hanno il loro file in `/etc/osyr/theme/`). `swaylock` viene compilato da {{file:package/swaylock/swaylock.mk}}
(versione 1.8.6, PAM abilitato).

**L'immagine.** swaylock disegna un anello ma nessun testo. Per dire alla persona cosa fare,
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-lockimage}} chiama `lockscreen.render`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lockscreen.py#render}}), che disegna con Pillow un'immagine con la
disposizione della schermata di accesso: il logo, il nome della persona, il posto dell'anello, "Locked · Type your
password and press Enter." (Bloccato · Digita la password e premi Invio.), e una riga in basso con la versione, l'ora
del blocco e la rete. Il testo è in sette lingue (`WORDS`). Non mostra nulla di privato. L'ora è il momento del blocco,
non un orologio in tempo reale, e lo dice ("Locked at 14:32"). Se il disegno fallisce, `osyr-idle` blocca senza
immagine: un blocco non aspetta mai un'immagine.

:::why
Si potrebbe modificare swaylock perché disegni un orologio e un testo. La spiegazione del modulo stesso per non
farlo: swaylock è il programma che custodisce la sessione, quindi una modifica al suo interno (codice C) rischia di
lasciare la persona davanti a uno schermo senza modo di entrare. Un'immagine separata, prodotta da un piccolo
programma Python e mostrata da un swaylock non modificato, mantiene piccola la guardia. Il prezzo è che l'orologio non
è in tempo reale.
:::

**È bloccato?** `lockscreen.is_locked` fallisce in modo chiuso: dice "bloccato" se esiste il file segno
`$XDG_RUNTIME_DIR/osyr/locked`, se è in esecuzione un swaylock di questa persona, o se non riesce a stabilirlo. Il
lettore dello schermo ([[desktop]]) lo usa per non leggere mai ad alta voce ciò che sta dietro al blocco.

**Bloccare prima della sospensione.** L'aggancio "before sleep" proprio di swayidle qui non può funzionare: senza
polkit, logind non dà alla persona un inibitore di sospensione, quindi il blocco arrivava dopo il risveglio. Invece,
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-sleep-lock.service}} viene eseguito come root prima di
`sleep.target` (richiamato da
{{file:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/osyr-sleep-lock.conf}}). Il programma trova ogni
sway di una persona (uid 1000 o più), chiede a ciascuno, come quella persona, di eseguire `osyr-idle sleep-lock`, e
aspetta finché swaylock scrive il suo file di pronto con un swaylock di quel desktop in esecuzione
(`Desktop.locked`). Se non si può interpellare sway, usa `loginctl lock-sessions`. Aspetta al massimo `WAIT` = 8
secondi (`OSYR_SLEEP_LOCK_WAIT`); poi il computer va comunque in sospensione, e il journal dice "screen NOT locked": un
portatile al 3 % non deve morire da sveglio.

## Quando la memoria finisce {#memory}

Quando un portatile resta senza memoria, il kernel termina il programma con il punteggio più alto: la sua dimensione
più il suo `oom_score_adj`. Su un portatile da 7 GB con sette schede del browser una volta ha terminato l'audio e il bus
dei messaggi della sessione prima della grande pagina web che occupava la memoria, perché systemd dà 200 a tutti i
servizi dell'utente. Ora ogni tipo di programma ha il suo posto, scritto in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/memorder.py}}: prima OSYR Browser (800, lo imposta il suo programma di avvio, come il motore dell'editor di diagrammi e il modello di embedding), poi la scatola (700), i modelli (600 e
500), i servizi normali dell'utente e ciò che avviano la persona o l'assistente (100), i servizi di sistema (0) e per ultimi la sessione (-100) e il blocco dello
schermo (-200). All'avvio il browser scrive 0 per il proprio processo principale, perciò il suo 800 gli viene dato una
seconda volta quando è in funzione: al browser della persona dall'host nativo dell'estensione
([[falken-apps#firefox]]), alla copia dell'editor di Diagrammi da un piccolo programma dell'editor
([[falken-apps#drawio]]). Le modifiche successive fatte dal browser stesso sono disattivate dalla policy.

Un programma può alzare il suo valore, e abbassarlo solo fino a un pavimento che root ha dato a uno dei suoi genitori.
Per questo i pavimenti si fissano dal lato del sistema: l'accesso su tty1 a -200 ({{dir:board/osyr/rootfs-overlay/etc/systemd/system/getty@tty1.service.d/}}), il gestore utente della
persona a -100 ({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-memorder.conf}}), il valore predefinito dei servizi dell'utente a 100 ({{dir:board/osyr/rootfs-overlay/etc/systemd/user.conf.d/}}), e il bus dei messaggi, PipeWire e
WirePlumber a -100 ({{dir:board/osyr/rootfs-overlay/etc/systemd/user/}}). `osyr-session` porta sway a -100 prima di avviarlo, e `osyr-idle` porta swaylock a -200. Se
swaylock viene terminato comunque, sway tiene lo schermo bloccato, e `osyr-idle` avvia un nuovo blocco, che subentra.

Tutto ciò che sway avvia ne eredita il -100, quindi i programmi che avviano la persona o l'assistente salgono a 100 all'avvio (`memorder.at_least`): il terminale (`osyr-term`, tranne quello in cui gira la chat), il lanciatore (`osyr-menu`), ogni comando `osyr`, le righe di comando dell'assistente e le applicazioni Falken. Così un programma fuori controllo viene terminato prima dei modelli e della sessione, mai dopo.

**systemd-oomd**, che può agire prima che il kernel debba scegliere, mantiene i suoi limiti in {{dir:board/osyr/rootfs-overlay/etc/systemd/oomd.conf.d/}}
(swap pieno al 90 %, o fermo in attesa di memoria il 40 % del tempo per 15 secondi) per le unità che chiedono di essere
sorvegliate. Nessuna unità di OSYR lo chiede, quindi a scegliere è il kernel. Il file `oom.txt` del rapporto dei problemi
([[diagnostics#diag]]) dice che cosa ha terminato l'uno o l'altro.

## Cosa protegge e cosa no {#limits}

- La schermata di accesso non può leggere una cartella personale e non ha rete IP; il suo aspetto viene da una copia
  di sistema di quattro impostazioni.
- Le password sbagliate sono limitate da faillock (10 in 15 minuti, 5 minuti di attesa) e dalle attese proprie della
  schermata.
- Un errore dell'accesso grafico finisce sempre in un accesso in modalità testo con password, mai in una console
  aperta.
- La chiavetta USB **non ha password**: la sua unica persona accede automaticamente. È voluto (vedi
  [[people-and-homes]]).
- Il conteggio di faillock è tenuto in `/run`, quindi riavviare il computer lo azzera.
- Il blocco prima della sospensione aspetta al massimo 8 secondi. Se sway non risponde in tempo, il computer va in
  sospensione sbloccato, e solo il journal lo registra.

L'intero percorso in un unico racconto: [[when-you-log-in]]. Il desktop che si avvia alla fine: [[desktop]].
