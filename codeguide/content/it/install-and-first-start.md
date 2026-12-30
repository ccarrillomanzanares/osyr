---
id: install-and-first-start
title: Installare su disco e il primo avvio
short: Installazione e primo avvio
summary: osyr-install cancella un disco e vi prepara i due slot del sistema e una /home cifrata; osyr-firstboot poi, al primo avvio, chiede lingua, tastiera, fuso orario, password, rete e assistente.
commit: be28ecde
---

## Perché esiste questo pezzo {#why}

OSYR viene consegnato come un'unica immagine che scrivi su una chiavetta USB e avvii. Basta per provarlo, ma una chiavetta è lenta, facile da perdere e ha una persona fissa con una password che tutti conoscono. Per usare OSYR ogni giorno deve stare sul disco del computer, con i suoi account e con i file della persona cifrati. Lo fanno due programmi:

- **`osyr-install`** gira una volta, dalla chiavetta. Cancella un disco del computer e vi copia il sistema.
- **`osyr-firstboot`** è l'insieme delle domande del primo avvio. Gira la prima volta che ogni persona accede.

Il resto di questo capitolo li segue, e poi i piccoli file che li accompagnano: il controllo della [[glossary#factory-password|password di fabbrica]], i file della shell di ogni persona (`skel`) e alcuni valori predefiniti in `/etc`.

## La password di fabbrica {#factory}

L'immagine arriva con una password nota: l'account `osyr` e l'account `root` hanno entrambi la password `osyr` (`FACTORY` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}}; è impostata in {{file:board/osyr/users.txt}} e nel [[glossary#defconfig|defconfig]], vedi [[build-and-image]]). Una password nota è un buco, quindi tre posti si preoccupano di sapere se è ancora in vigore: le domande del primo avvio, l'installatore e `osyr sys status`. Usano tutti `factorypw.py`, che contiene tre cose:

1. **Il controllo.** `still_factory()` legge `/etc/shadow` (quindi bisogna essere root) e confronta l'hash di ogni account in `ACCOUNTS` con la parola `osyr`. Python 3.13 non ha il modulo `crypt`, quindi `matches()` chiama la libreria C `libcrypt`, la stessa che usa la [[glossary#pam|PAM]], tramite `ctypes`. Risponde vero, falso, o `None` quando non può saperlo.
2. **La regola per una nuova password.** `refusal(password, user)` restituisce `None` se la password è accettata, o una frase semplice. `refusal_code()` dà anche un codice (`CODES`: `LENGTH`, `FACTORY`, `NAME`, `KEYBOARD`, `REPEATED`, `COMMON`). Il minimo è `MIN_LEN = 12` caratteri; vengono rifiutati la parola di fabbrica, il nome dell'utente stesso, le file della tastiera, uno o due caratteri ripetuti e un elenco di password comuni nelle sette lingue. Il commento dice che non è un misuratore di robustezza: chiude le porte aperte a chiunque. Un test verifica che `MIN_LEN` sia uguale a `PASSWORD_MIN_LEN` in `multiuser.py`, perché la password di una persona blocca anche i suoi file.
3. **Il flag.** `update_flag()` scrive `/run/osyr/factory-password` con i *nomi* degli account che hanno ancora la password di fabbrica (mai un segreto), e un secondo file vuoto, `/run/osyr/factory-checked`, che significa "il controllo è stato fatto". `warning()` legge il flag per `osyr sys status`; gli utenti normali non possono leggere il file shadow, ma possono leggere il flag.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-factory-check}} chiama `update_flag()`. È avviato come root da {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.service}} a ogni avvio, e di nuovo da {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-factory-check.path}} ogni volta che `/etc/shadow` cambia (`PathChanged`: `passwd` e `chpasswd` sostituiscono quel file, quindi l'avviso sparisce appena la password viene cambiata).

## L'installatore: osyr-install {#install}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-install}} è un programma Python eseguito come root dalla chiavetta (`sudo osyr-install`). **Cancella l'intero disco che gli viene dato**, quindi la maggior parte del suo codice riguarda l'essere prudenti.

### Cosa rifiuta {#refuses}

- Se `/etc/osyr/install.conf` esiste già, questo è un sistema installato, e si ferma.
- Se `root` ha ancora la password di fabbrica (`factory_problem()`), si ferma, perché il sistema, compreso l'account di root, viene copiato sul disco. Dice alla persona di eseguire `osyr-firstboot --force` o `sudo usermod -L root`.
- Se manca uno strumento necessario (`sfdisk`, `mkfs.vfat`, `mkfs.ext4`, `cryptsetup`...) o i file [[glossary#grub|GRUB]] del disco non sono in `/usr/lib/osyr/boot`.
- Il disco di origine, un disco in sola lettura o uno sotto i 24 GB (`MIN_DISK`) è segnato come inutilizzabile da `disks()` e non può essere scelto. `needed_space()` rifiuta anche un disco dove il sistema non sta in uno slot o dove resterebbero meno di 2 GiB per i file.
- Nulla viene cancellato a meno che la persona riscriva il nome del disco (`--confirm` negli script).

### Le domande {#questions}

Ciò che è stato digitato o incollato prima di una semplice domanda viene scartato, non preso come risposta (`yesno.typed`). In ordine: quale disco; un riepilogo di ciò che c'è sopra e della nuova struttura; il nome del disco da confermare; **cifrare `/home`?** (sì per impostazione predefinita); in caso affermativo, la **passphrase di avvio** (`passphrase_problem()`: almeno `MIN_PASSPHRASE = 12` caratteri, non gli stessi pochi caratteri ripetuti, niente composto per lo più da "osyr", da un nome utente, da parole di password comuni, da file della tastiera o da conteggi; conta la lunghezza, non i tipi di caratteri); il nome utente e la password della **prima persona**; e, se cifrato, la **chiave di recupero**. La persona deve riscrivere un gruppo della chiave, scelto a caso (`show_recovery_key()`), prima che qualunque cosa venga cancellata. Con `--passphrase-file` la chiave viene invece scritta in un nuovo file (`--recovery-key-file`, modo 0600). La passphrase è per la famiglia: viene chiesta a ogni avvio, e ogni persona ha comunque la propria password.

### Cosa costruisce {#layout}

`partition()` scrive questa struttura con `sfdisk`, con una firma del disco casuale (così una chiavetta e un disco installato non ne condividono mai una):

| Partizione | Dimensione | Contenuto |
| --- | --- | --- |
| 1 | 256 MiB (`ESP_MIB`) | FAT32 `OSYR_EFI`: il GRUB UEFI, `grub.cfg` e lo stato degli slot ([[boot-and-slots]]) |
| 2 | un ottavo del disco, da 8 a 16 GiB (`slot_size()`) | radice A, ext4, etichetta `osyr-a` |
| 3 | la stessa | radice B, ext4, etichetta `osyr-b`, vuota fino al primo aggiornamento |
| 4 | il resto | `/home`, etichetta `osyr-home` |

### I passi di `install()` {#steps}

1. **Liberare il disco** (`free_disk()`: smontare, chiudere, spegnere lo swap) e fermarsi se qualcosa è ancora in uso, prima di toccare la tabella. Da questo punto `ERASED` è vero, così un messaggio di errore può dire che il disco non si avvia più.
2. **Partizionare** e creare i file system.
3. **Cifrare `/home`** se richiesto: `luks_format()` esegue `cryptsetup luksFormat` con le opzioni di {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} (vedi sotto), la passphrase nello slot di chiave 0 e la [[glossary#recovery-key|chiave di recupero]] nello slot 1, entrambe tramite una pipe, mai una riga di comando o un file. Il volume della cartella personale è poi creato con `mkfs.ext4 -O encrypt`, così che la cartella di ogni persona possa avere in seguito la propria chiave ([[people-and-homes]]).
4. **Montare** la nuova radice, il sistema in esecuzione (un [[glossary#bind-mount|bind mount]] vede la radice senza ciò che è montato sopra), l'[[glossary#esp|ESP]] e la cartella personale. Questo bind mount del sistema in esecuzione viene poi reso privato (`mount --make-private`), così che ciò che vi si monta sopra in seguito non copra anche il sistema in esecuzione.
5. **Nascondere ciò che la copia grande non deve prendere.** Alcune cartelle di quel mount sono coperte da `tmpfs` vuoti (file system in memoria):
   - ciò che appartiene solo a questo avvio: `/tmp`, `/var/tmp` (dove i servizi hanno le loro cartelle temporanee private)
     e il journal (`VOLATILE_PLACES`). Arrivano come cartelle vuote, `/tmp` e `/var/tmp` aperte a tutti come sempre
     (`temp_dirs()`). Copiarle fallirebbe: la cartella di un servizio sparisce quando si ferma, e journald rinomina ed
     elimina i suoi file;
   - lo stato che i servizi in esecuzione riscrivono (`LIVE_STATE`: wifi, Bluetooth, crontab, cache del modello e
     `/var/lib/osyr`), copiato a parte dopo;
   - se cifrato, i posti privati di `privstate.PLACES` (wifi, Bluetooth, crontab, journal, cache del modello), che vanno
     sul volume cifrato e mai sul disco in chiaro ([[boot-and-slots#privstate]]). Prima, `make_private_places()` crea
     quelli che nessun servizio ha ancora creato, così che siano tutti nascosti; un collegamento o un file sul loro
     percorso ferma l'installazione.
6. **Copiare il sistema** con `cp -a`, con una percentuale. La `/home` della chiavetta non viene copiata. Poi le maschere
   vengono tolte e `copy_live()` copia le cartelle di stato una a una; se cifrato, `privstate.fill()` mette quelle private
   in `/home/.osyr-state`. Così le reti wifi della chiavetta vengono conservate. In entrambi i casi, una cartella in cui
   un file è sparito o è stato sostituito durante la copia viene ricopiata, con al massimo `VANISH_TRIES` tentativi in tutto (3, in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}}). I prompt salvati del modello non vengono
   copiati: la loro cartella arriva vuota. Qualsiasi altro errore di copia ferma l'installazione.
7. **Creare la prima persona** dentro il nuovo sistema (`first_person()`, con `chroot`): rimuove l'account `osyr` della chiavetta, crea la cartella dello stato e chiama `people.create_account()` con `admin=True`. Questo crea l'account, la cartella personale cifrata e la [[glossary#recovery-phrase|frase di recupero]]. La persona ha digitato questa password da sé, quindi `must_change` del file della chiave resta spento (a differenza di `osyr people add`). La persona è un amministratore ([[people-and-homes]]).
   Poi **portare le risposte del primo avvio della chiavetta** (`carry_first_start()`, vedi [[install-and-first-start#carry|sotto]]), se il primo avvio della chiavetta era finito.
8. **Configurare la radice** (`configure_root()`): `/etc/crypttab`, una riga in `/etc/fstab` e `/etc/osyr/install.conf` (vedi sotto).
9. **Installare GRUB** (`install_grub()`): i primi 440 byte di `boot.img` nel primo settore (la tabella delle partizioni non viene toccata), il core BIOS nello spazio prima della partizione 1, `BOOTX64.EFI` sull'ESP, e il `grub.cfg` e il `grubenv` fatti da `slots.grub_cfg()` e `slots.grubenv("a")` ([[boot-and-slots]]).
10. **Sincronizzare e ripulire.** Tutto ciò che è montato viene smontato di nuovo in `finally`. Durante la copia il blocco dello schermo è sospeso (`/run/osyr/no-idle`), perché lo schermo una volta è diventato nero alla fine di una lunga copia.

Poi la persona vede la frase di recupero e ne riscrive due gruppi (`check_phrase()`, fino a cinque giri). Con `--user-phrase-file` la frase viene invece scritta in un nuovo file.

I file che scrive nella nuova radice:

| File | Contenuto |
| --- | --- |
| `/etc/crypttab` | `home UUID=... none luks,tries=0`: systemd chiede la passphrase sulla console all'avvio, e di nuovo se è sbagliata (root è bloccato, quindi la modalità di emergenza non servirebbe). Non c'è `discard`, che direbbe a chiunque abbia il disco quali blocchi sono vuoti. |
| `/etc/fstab` | `/dev/mapper/home` (o il semplice UUID) su `/home`, ext4, `defaults,nosuid,nodev` |
| `/etc/osyr/install.conf` | `DATE`, `DISK_ID` (la firma), `SLOT=a`, `MODEL`, `ENCRYPTED=yes\|no`, `ADMINS=<name>`. Modo 0644: nomi e un id, nessun segreto. Molti programmi lo leggono per sapere che "questo è un disco installato". |

Su un disco nessuno accede automaticamente: la schermata di accesso lo chiede ([[login-and-session]]).

### Le risposte della chiavetta vanno con la prima persona: carry.py {#carry}

La cartella personale della chiavetta non viene copiata, ma ciò che ha chiesto il suo primo avvio non dovrebbe essere
chiesto due volte. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/carry.py}} tiene una lista esplicita, e viene
portata solo quella lista:

| Risposta | File nella cartella personale |
| --- | --- |
| lingua | `~/.config/osyr/lang` |
| tastiera | `~/.config/sway/config.d/10-osyr-keyboard.conf` |
| aspetto | `~/.config/osyr/theme.conf` (e il file di sway fatto da esso), e `~/.config/osyr/welcome.conf`, la schermata iniziale della chat ([[desktop#welcome]]) |
| assistente | `~/.config/osyr/ai.json`: i fornitori, **con le loro chiavi API**, quello attivo e il secondo, la temperatura |

Le risposte della macchina (la sua lingua, il fuso orario, la tastiera della console, il wifi) sono già nella copia del
sistema. Nient'altro della cartella della chiavetta viene portato: né le chat, né le note, né la posta, né i dati del
browser.

L'installatore tratta la cartella della chiavetta come dati che il suo account potrebbe aver preparato.
`carry.read_file()` apre ogni file dalla cartella in giù, un nome alla volta, senza seguire nessun link, e accetta solo
un file normale sotto una dimensione massima; poi ogni file viene analizzato (una lingua e una tastiera dalle liste del
primo avvio, i nomi propri dell'aspetto, `ai.json` campo per campo, con indirizzi `http(s)` e chiavi senza caratteri di
controllo). Ciò che viene scritto è fatto dai valori che sono passati, mai dai byte letti; qualsiasi errore in `ai.json`
lascia indietro l'intero file.

Tutto ciò che `osyr ai` potrebbe aver scritto passa e tutto ciò che non potrebbe aver scritto viene rifiutato; anche un
hard link viene rifiutato. Nessun errore lì può fermare l'installazione, nemmeno un file annidato troppo in profondità
per l'analizzatore JSON.

Un fornitore a cui verrebbero inviate le conversazioni (quello attivo o il secondo), o uno segnato come insicuro, non
viene usato sul disco senza il sì della persona. Prima di cancellare qualsiasi cosa, l'installatore mostra ciascuno con
la frase che mostra `osyr ai use` («Your conversations will be sent to ...», e «senza controllare il certificato del
server» se è insicuro) e chiede una volta; Invio vuol dire sì. Con un no, o in un'installazione da script (`--user`), i
fornitori vengono portati ma il disco parte con il modello locale: `active` è `local`, `second` è `off` e nessun segno
`insecure` viene portato. La riga che dice cosa è stato portato nomina il fornitore in uso e il suo server.

Per scrivere serve la nuova cartella aperta: è cifrata con la chiave propria della persona ([[people-and-homes]]).
L'installatore controlla che la cartella abbia la sua politica di cifratura, esegue `osyr-homekey open` con la password
della persona sull'input standard (come fa il modulo PAM dell'accesso), scrive ogni file 0600 (le nuove cartelle 0700)
a nome della persona tramite un file temporaneo rinominato al suo posto, e poi toglie la chiave da sé attraverso il
kernel, qualunque cosa succeda intorno a `open` (un tempo scaduto, Ctrl+C, un errore). Non usa mai `close` o `lock`
dell'aiutante: terminano ogni processo dell'uid della persona. Tre cose tengono la sessione della chiavetta stessa fuori
dalla nuova cartella mentre la sua chiave è caricata: ogni montaggio della destinazione vive sotto la cartella
dell'installatore `/run/osyr-install`, di root e 0700 qualunque sia la umask (una cartella rimasta lì che non è di root
ferma l'installazione prima di toccare il disco); la prima persona non riceve mai l'uid dell'account della chiavetta
(`first_person()` lo segna come già dato prima di togliere l'account, quindi riceve il successivo); e
`osyr-homekey create` dà la cartella alla persona solo quando la sua chiave non c'è più. Se alla fine uno smontaggio o la
rimozione della chiave non riesce, l'installatore lo dice e chiede di spegnere il computer prima di lasciarlo.

Quando il primo avvio della chiavetta era finito, l'installatore scrive anche il flag della macchina
`/var/lib/osyr/machine-setup-done`, e il `firstboot-done` della persona quando tutto ciò che era stato risposto è stato
portato. Dice in una riga ciò che ha portato. Se qualcosa non si è potuto portare, dice cosa e perché, l'installazione
continua e il primo avvio sul disco chiede di nuovo. Se il primo avvio della chiavetta non è mai finito, non si porta
nulla.

### I parametri di cifratura: diskcrypt.py {#diskcrypt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diskcrypt.py}} è di 33 righe e contiene solo i parametri, così che nessun valore predefinito di un `cryptsetup` più recente possa cambiarli in silenzio: LUKS2, il cifrario `aes-xts-plain64` con una chiave a 512 bit (XTS la divide, quindi AES-256 per i dati) e la derivazione della chiave `argon2id`. La sua memoria e il suo tempo sono lasciati a `cryptsetup` (`PBKDF_MEMORY_KIB = None`), che misura il computer e limita la memoria in base alla sua RAM, così un computer da 4 GB del 2014 può comunque aprire il disco, in circa 2 secondi. `format_options()` e `pbkdf_options()` danno le opzioni della riga di comando; `osyr-install` e `osyr security status` le usano entrambi.

:::note
Le partizioni radice non sono cifrate: OSYR si avvia senza initramfs, quindi il kernel deve leggere la radice da solo ([[boot-and-slots]]). Solo `/home` è cifrata, e lo stato personale del sistema vi viene spostato.
:::

## Il primo avvio: osyr-firstboot {#firstboot}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-firstboot}} è avviato da `osyr-console`, la finestra sul primo spazio di lavoro, prima dell'assistente ([[desktop]]). Non fa nulla se esiste il file flag della persona `~/.local/state/osyr/firstboot-done`, a meno che sia eseguito con `--force`. Scrive quel file quando finisce bene; anche l'installatore lo scrive, per la prima persona, quando ha portato tutte le risposte del primo avvio della chiavetta ([[install-and-first-start#carry|sopra]]), così a quella persona non viene richiesto nulla.

A ogni domanda rispondono solo i tasti premuti dopo (`ask` nel programma, tramite `yesno.typed`; v0.76.0). Il
"Press Enter" del primo avviso viene chiesto di nuovo finché continuano ad arrivare tasti, e una domanda "[Y/n]" conta allora come no.

Lavora in una di due **modalità**, da `mode()`:

- **chiavetta**: nessun `install.conf`, o un account che non è in `osyr-people`. Un solo giro, con i vecchi passi.
- **persona**: un disco installato. Ci sono passi *personali* per ogni persona, e passi *della macchina* solo per un amministratore quando la macchina non è stata configurata (il flag di proprietà di root `/var/lib/osyr/machine-setup-done`).

| Modalità | Passi, in ordine |
| --- | --- |
| chiavetta | lingua, tastiera, fuso orario, password, rete, assistente |
| persona | password (solo se un amministratore l'ha scelta per lei), lingua (la sua), tastiera, aspetto, il suo assistente; poi, per un amministratore su una macchina non ancora configurata: lingua (della macchina), fuso orario, rete, assistente |

Ogni passo è una funzione. Cosa fanno:

- **Prima di iniziare:** un avviso che OSYR è in sviluppo, può sbagliare, e che non gli devi dare dati sensibili. La chat lo mostra ancora una sola volta e solo a una persona senza traccia di questo passo (nessun segno `firstboot-done`, per esempio una chat aperta prima che girasse il primo avvio), poi se lo ricorda (`welcome.disclaimer_due()`, [[desktop#welcome]]).
- **Lingua** (chiavetta, macchina): scrive `/etc/locale.conf` tramite `sudo`. La lingua di una persona va in `~/.config/osyr/lang` (`LANG=xx_YY`), letto da `osyr-session`. Le sette lingue sono in `LANGUAGES`.
- **Tastiera:** scrive `~/.config/sway/config.d/10-osyr-keyboard.conf` e avvisa sway; sulla chiavetta scrive anche `/etc/vconsole.conf`.
- **Fuso orario:** uno di dodici fusi o un nome digitato; collega `/etc/localtime` con `sudo`.
- **Password** (`set_password`, chiavetta): **non si può saltare**. Chiede una nuova password che superi `factorypw.refusal()`, la imposta con `chpasswd` (tramite `sudo -S`, la password sullo standard input) e poi **blocca root** (`usermod -L root`). Se finisce senza questo, il flag non viene scritto e la domanda torna al prossimo avvio. Ctrl+D esce; Ctrl+C chiede di nuovo.
- **Password** (`personal_password`, persona): solo quando un amministratore ha creato la prima password di questa persona (`must_change_pending()` tramite `osyr-homekey status`). Esegue `osyr-homekey passwd` con la vecchia e la nuova password sullo standard input, perché la password blocca anche i file della persona e la sua chiave deve essere ricifrata ([[people-and-homes]]). Mai `chpasswd`. La stessa password di nuovo viene rifiutata (`SAME_PASSWORD`). L'helper sostituisce anche la frase di recupero che l'amministratore ha visto, e il passo mostra quella nuova della persona stessa e ne chiede due gruppi (`people.own_phrase_step`; vedi [[people-and-homes#must-change]]). Quando non c'è nessun cambio di password dovuto ma una frase è ancora dovuta (il promemoria `phrase-due` di un primo accesso interrotto), `owed_phrase_step` chiede la password e crea una nuova frase; lasciato vuoto, torna più tardi e non blocca mai il primo avvio. Viene chiesta una sola volta per accesso: `osyr-session` la chiede prima del desktop ed esporta `OSYR_MUST_CHANGE=done`, che questo passo eredita, quindi una frase saltata lì aspetta il prossimo accesso.
- **Rete:** mostra le reti wifi (`osyr net wifi scan`), ne chiede una e si collega. La password va con `--password-stdin`.
- **Aspetto:** scuro, chiaro o classico, con `osyr ui theme`.
- **Assistente:** `osyr ai advise --measure` misura quanto veloce gira il modello locale e mostra dove dovrebbe girare ([[model-server]]). Non cambia nulla a meno che la persona lo chieda (`osyr ai pair`). Il passo dell'assistente di una persona offre solo di collegare un modello proprio; la sua chiave resta nella sua cartella personale.

I segreti non vanno mai su una riga di comando. Il programma scrive anche una riga nella traccia quando finisce (`trace.timed("firstboot")`), dicendo "finished" o quali passi sono falliti, mai ciò che è stato digitato ([[diagnostics]]). Un passo che fallisce non ripete l'intero primo avvio: stampa come eseguirlo di nuovo, e i due passi della password sono gli unici che tornano davvero.

## I file della shell: skel {#skel}

La cartella personale di ogni persona parte con due file, `.bashrc` e `.bash_profile`, da un'unica fonte: {{dir:board/osyr/rootfs-overlay/usr/share/osyr/skel/}}. `post-build.sh` li installa in `/etc/skel`, che `osyr-homekey create` copia in ogni nuova cartella personale cifrata, e in `/home/osyr` per la chiavetta ([[build-and-image#postbuild]]).

- `.bash_profile` legge `.bashrc` e, se non gira nessuna sessione grafica e il terminale è `/dev/tty1`, esegue `exec /usr/bin/osyr-session`. È così che un accesso sulla prima console diventa un desktop ([[when-you-log-in]]).
- `.bashrc` imposta un prompt colorato e due alias, `ls` con i colori e `chat` per `osyr-chat`, solo nelle shell interattive, e carica il completamento con Tab del comando `osyr` ([[osyr-cli#completion]]) e Ctrl+Z / Ctrl+Y per annullare e ripristinare ciò che digiti al prompt ([[desktop]]).

I file in una cartella personale sono della persona, e root non deve mai scriverci: un link piantato in una cartella personale potrebbe far cambiare a root qualcos'altro. Quindi gli aggiornamenti non possono cambiare questi file direttamente. Invece {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-skel-sync}} gira **come la persona**, chiamato da `osyr-session` a ogni accesso, e chiama `sync()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/skel.py}}. Segue la stessa regola a tre vie dell'aggiornatore del codice, con tre copie di ogni file: quello consegnato adesso (*new*), quello consegnato copiato l'ultima volta (*base*, conservato in `~/.local/state/osyr/skel-base`) e il file della persona (*current*):

| Caso | Risultato |
| --- | --- |
| il file della persona è uguale al nuovo | `current`: niente da fare |
| il file della persona è uguale alla base (mai modificato) | `installed`: il nuovo viene scritto |
| l'ha modificato solo la persona | `kept` |
| entrambi hanno modificato, o la base è sconosciuta | `conflict`: quello della persona viene tenuto, e il nuovo è salvato come `<file>.osyr-new` |
| la persona l'ha cancellato | `kept`: non rimesso, finché il file consegnato non è cambiato da allora; se è cambiato, il nuovo viene scritto (`installed`) |
| il file è un link, o qualcosa che non è un file | `skipped` (un link è una sistemazione propria della persona, per esempio uno strumento di dotfile) |

`osyr-skel-sync` ricostruisce anche la cache dei font della persona una volta per immagine (`osyr/fontcache.py`), e non impedisce mai alla sessione di partire.

La cartella {{dir:board/osyr/rootfs-overlay/home/osyr/}} contiene copie **congelate** degli stessi due file. Non devono mai essere modificate né rimosse: un sistema il cui aggiornatore è più vecchio di `skel/` le vedrebbe sparite dal nuovo albero e le cancellerebbe dalla cartella personale della persona, e `.bash_profile` è ciò che avvia la sessione. `FROZEN` in `skel.py` ne ha gli hash, così un file che è ancora uno di quelli conta come intatto.

## Valori predefiniti in /etc {#etc}

Tre piccoli file con cui lavorano l'installatore e il primo avvio:

- {{file:board/osyr/rootfs-overlay/etc/locale.conf}}: `LANG=es_ES.UTF-8`, così il sistema parte in spagnolo finché una persona o un amministratore sceglie un'altra lingua.
- {{file:board/osyr/rootfs-overlay/etc/vconsole.conf}}: `KEYMAP=es`, la tastiera spagnola sulle console di testo. Sulla chiavetta il primo avvio lo riscrive; su un disco installato la scelta della tastiera della persona va solo a sway.
- {{file:board/osyr/rootfs-overlay/etc/login.defs}}: ciò che leggono gli strumenti shadow (`useradd` e altri). Qui: `HOME_MODE 0700` (una nuova cartella personale è chiusa agli altri), numeri di utente e di gruppo da 1000 a 59999 (lo stesso intervallo di `FIRST_UID` e `LAST_UID` in `multiuser.py`), hash di password `SHA512`, e gli intervalli per i numeri che usano i container rootless (`SUB_UID_*`, `SUB_GID_*`, vedi [[the-box]]).

## Cosa non fa {#limits}

- Non installa su un disco accanto a un altro sistema: l'intero disco scelto viene cancellato.
- È cifrata solo `/home`. La radice del sistema installato è una copia dell'immagine pubblica.
- La passphrase di avvio appartiene alla famiglia: chi la conosce può avviare il computer, ma non aprire la cartella personale di una persona, che richiede la password di quella persona.
- Una passphrase dimenticata può essere sostituita solo dalla chiave di recupero, che OSYR non conserva.
