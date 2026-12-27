---
id: boot-and-slots
title: Avvio, GRUB e i due slot del sistema
short: Avvio e slot A/B
summary: Cosa gira tra il pulsante di accensione e l'accesso: GRUB che sceglie lo slot A o B, il kernel, systemd e i servizi che preparano il disco e lo stato della macchina.
commit: 27f25347
---

## Perché esiste questo pezzo {#why}

Tra il pulsante di accensione e la schermata di accesso, un computer passa attraverso più programmi, ciascuno dei quali avvia il successivo: il firmware, un **boot loader** ([[glossary#grub|GRUB]]), il kernel Linux e **systemd**, il programma che avvia ogni servizio. OSYR cambia tre cose in questa catena, e ciascuna ha il suo codice:

- **Due copie del sistema.** Un aggiornamento non deve mai lasciare il computer incapace di avviarsi. Per questo un disco installato contiene due sistemi completi, lo **slot A** e lo **slot B**. Uno è "buono" e l'altro riceve l'aggiornamento. GRUB sceglie quale avviare, e una nuova versione viene provata **una sola volta** prima di essere considerata affidabile.
- **Nessun initramfs.** Molti sistemi Linux avviano un piccolo primo sistema (un *[[glossary#initramfs|initramfs]]*) che trova il disco e lo sblocca. OSYR non ne ha: è il kernel stesso a montare la radice. Quindi la radice non può essere cifrata, e tutto ciò che deve restare privato (le chiavi del wifi, il journal) viene spostato sulla `/home` cifrata dopo l'avvio.
- **Un'unica immagine per ogni chiavetta e disco.** Gli stessi file sono usati sulla chiavetta USB e su un disco installato. La chiavetta si allarga fino a riempire il dispositivo, e il disco ha una sua struttura.

Questo capitolo spiega il codice di queste tre cose. Chi riempie uno slot (l'aggiornamento) è in [[updates]]; come viene creato il disco in primo luogo è in [[install-and-first-start]]; l'intero percorso in ordine, a passi, è in [[when-you-press-power]].

## I due dischi: chiavetta e installato {#layouts}

| | Chiavetta USB (e l'OVA) | Disco installato |
| --- | --- | --- |
| Partizione 1 | partizione di avvio FAT: GRUB per UEFI, `boot/bzImage` (il kernel), `boot/grub/grub.cfg` | ESP, FAT32, 256 MB: `EFI/BOOT/BOOTX64.EFI`, `osyr/grub/grub.cfg`, `osyr/grub/grubenv` |
| Partizione 2 | il sistema (ext4) | radice **A** (ext4) |
| Partizione 3 | nessuna | radice **B** (ext4) |
| Partizione 4 | nessuna | `/home`, cifrata con LUKS2 a meno che la persona abbia scelto di no |
| Dove sta il kernel | sulla partizione 1 | dentro ogni radice, come `/boot/bzImage` |
| Accesso | automatico, come la persona `osyr` | sempre con una password ([[login-and-session]]) |

La chiavetta è costruita da [[build-and-image]]; il disco installato è creato da `osyr-install` ([[install-and-first-start]]). Il codice che deve sapere su quale dei due gira cerca `/etc/osyr/install.conf`, un file che scrive solo `osyr-install`.

## GRUB: tre piccoli file {#grub}

GRUB è costruito due volte, e le due build differiscono solo per il file che cercano per trovare il proprio disco:

- {{file:board/osyr/grub-embed.cfg}} è incorporato nel GRUB della chiavetta. Cerca il file `/boot/grub/grub.cfg` e imposta `prefix` su quella cartella.
- {{file:board/osyr/grub-embed-disk.cfg}} è incorporato nel GRUB del disco installato. Cerca invece `/osyr/grub/grub.cfg`.

I nomi diversi sono voluti: con una chiavetta e un disco installato collegati nello stesso momento, ciascuno avvia il proprio sistema e non li si confonde. Il GRUB del disco è fatto da `post-build.sh` (vedi [[build-and-image#postbuild]]). "Incorporato" significa che il testo fa parte del programma GRUB stesso, così GRUB sa dove guardare prima di poter leggere qualunque disco.

Sulla chiavetta, il menu è {{file:board/osyr/grub.cfg}}. `post-image.sh` sostituisce `@ROOT@` con `PARTUUID=a105a105-02` (la firma del disco e la partizione 2). Ha `timeout=0` e un menu nascosto: il computer parte subito. Il suo commento dice di tenere premuto Shift per vedere il menu. Ci sono due voci: "OSYR" (`quiet loglevel=3`, con la console sia sulla porta seriale sia sullo schermo) e "OSYR (recovery)", che avvia `systemd.unit=rescue.target`, una modalità testo minima.

## Gli slot: slots.py {#slots}

Sul disco installato il menu non è un file fisso. È **scritto dal codice**: la funzione {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}} in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py}} restituisce il testo, e sia `osyr-install` (la prima volta) sia `osyr update image` (dopo) lo mettono in `osyr/grub/grub.cfg` sull'[[glossary#esp|ESP]]. Riceve la firma del disco e gli UUID delle due radici.

Lo stato che GRUB conserva tra un avvio e l'altro è in un piccolo file accanto, `grubenv` (1024 byte, il "blocco di ambiente" di GRUB). Ha due variabili:

| Variabile | Significato |
| --- | --- |
| `slot=a` o `b` | la radice **buona**: quella che si avvia sempre |
| `try=a` o `b` | avvia quest'**altra** radice **una volta**: quella appena aggiornata. Vuota quasi sempre. |

Cosa fa il `grub.cfg` generato a ogni avvio, in ordine:

1. Imposta `default="0"` e `fallback="1"`, un menu nascosto con `timeout="0"`.
2. `load_env` legge `slot` e `try` da `grubenv`. Parte con lo slot buono.
3. Se `try` non è vuoto, avvia invece quello slot e **svuota subito `try`** (`save_env`), prima ancora che il kernel sia caricato. Così la nuova versione è provata esattamente una volta.
4. Imposta le variabili per la radice scelta: `PARTUUID=<firma>-02` per A o `-03` per B, e l'altra come "precedente".
5. La voce di menu 0, "OSYR", trova la radice scelta dal suo UUID del filesystem, carica il `/boot/bzImage` di quella radice e lo avvia con `root=PARTUUID=...`, `rootwait rw`, `panic=10`, `quiet loglevel=3`. Se la voce 0 non riesce nemmeno a caricarsi, GRUB passa alla voce `fallback` 1, "OSYR (previous version)", che è l'altra radice. La voce 2 è "OSYR (recovery)".

`panic=10` fa riavviare il kernel dieci secondi dopo un arresto anomalo, così una nuova versione che va in panic non blocca il computer: l'avvio successivo, con `try` già svuotato, torna allo slot buono.

Come una nuova versione diventa buona è compito dell'aggiornamento. Il commento in cima a `slots.py` lo dice in un posto solo: `osyr-boot-ok` trasforma `try` in `slot` una volta che la persona ha fatto l'accesso e il desktop è partito; se qualcosa fallisce prima (il kernel non si carica, panic, modalità di emergenza, nessun desktop dopo l'accesso, un riavvio), l'avvio successivo torna a `slot`. Questo è spiegato in [[updates]] e [[when-power-fails-during-update]]. C'è un'ultima rete di sicurezza nei file di questo capitolo: {{file:board/osyr/rootfs-overlay/etc/systemd/system/emergency.service.d/osyr-fallback.conf}} esegue `osyr update image fallback` prima della modalità di emergenza di systemd. Se era un avvio di prova, lo dice, aspetta dieci secondi e riavvia nella versione precedente.

Le altre funzioni di `slots.py` sono i piccoli strumenti che l'aggiornamento usa:

| Funzione | Cosa fa |
| --- | --- |
| `grubenv(slot, try_)` e `read_grubenv` | fanno e leggono il blocco da 1024 byte (una riga di intestazione, le due variabili, poi riempimento con `#`) |
| `write_grubenv` | scrive **sul posto**, sugli stessi blocchi del file, perché il `save_env` di GRUB scrive sopra i blocchi del file (la docstring: "same blocks") |
| `running()` | dice quale slot è in esecuzione adesso: legge `root=PARTUUID=<firma>-02` o `-03` da `/proc/cmdline`. Solleva `SlotError` sulla chiavetta, o se il disco non è quello che è stato installato (`DISK_ID` in `install.conf`) |
| `part(sig, n)` | il dispositivo della partizione *n* di quel disco, tramite PARTUUID. Se mancano i link di udev (modalità di emergenza), legge la firma del disco, 4 byte all'offset 440 di ciascun disco |
| `other(slot)` | l'altra lettera |

:::why
`grubenv` è un piccolo file di dimensione fissa, 1024 byte, che GRUB legge e che GRUB stesso riscrive (`save_env`, per svuotare `try`). Un cambio di slot è quindi solo due variabili, e un aggiornamento scritto a metà non può rendere buono un sistema scritto a metà: `slot=` viene cambiato solo dopo un vero accesso (`osyr-boot-ok`) o da un `keep` esplicito o da un ripristino della versione precedente, mai dalla copia dei file.
:::

## growroot: la chiavetta prende tutto il dispositivo {#growroot}

`osyr.img` è piccola: una partizione di avvio da 64 MB e una radice da 7 GB. Una chiavetta da 32 o 64 GB sprecherebbe il resto, e la cartella personale della persona e il box ([[the-box]]) vivono dentro quella radice. Quindi a ogni avvio {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-growroot.service}} esegue {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-growroot}}, che chiama `main()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/growroot.py}}. La unit gira dopo che la radice è montata in lettura e scrittura e prima che partano le sessioni utente, e `multi-user.target.d/10-osyr-growroot.conf` fa sì che il target la voglia.

Il codice è costruito per essere sicuro, perché riscrive la tabella delle partizioni del disco da cui gira. Tutto è in `plan()`, una funzione che decide in base a ciò che c'è e non fa input né output. Non fa **nulla** a meno che tutto questo sia vero:

- la radice è la partizione 2 di un disco con tabella MBR il cui id è quello proprio dell'immagine, `0xa105a105` (`USB_DISK_ID`; l'installatore dà a ogni disco un id casuale), con esattamente due partizioni: prima l'ESP (tipo `ef`) e ultima la radice (tipo `83`);
- non c'è `/etc/osyr/install.conf`, quindi non è un disco installato;
- il dispositivo ha almeno 64 MiB in più della partizione (`MIN_GAIN`): non restringe mai nulla;
- il dispositivo è onesto sulla sua dimensione. Alcune chiavette USB false dicono 64 GB, ne contengono 8 e fanno ricominciare dall'inizio ciò che non riescono a memorizzare. `repeats()` legge 4 KiB a 8, 16, 32 GiB... e confronta ciascuno con i primi 4 KiB del disco. Se uno è uguale, o una lettura fallisce, la chiavetta **non viene allargata**, perché allargare nello spazio che si ripiega scriverebbe sopra il suo inizio.

Quando tutto va bene il piano ha fino a tre passi, in quest'ordine: `write_table` (la partizione mantiene il suo inizio, si sposta solo la fine, con `sfdisk`), `tell_kernel` (al kernel viene comunicata la nuova dimensione di una partizione montata con la chiamata `BLKPG`) e `resize2fs` (ext4 cresce mentre è montata). Ogni passo guarda ciò che c'è davvero, non un flag, così un avvio interrotto a metà viene finito dal successivo. Una riga va al journal dicendo cosa ha trovato e fatto. In caso di errore la unit termina con un errore.

## Lo stato privato: privstate.py {#privstate}

Su un disco installato è cifrata solo `/home`; la radice è una copia normale dell'immagine pubblica. Ma il sistema scrive alcune cose personali sotto `/var`: le password del wifi (`iwd`), le chiavi di accoppiamento Bluetooth, i crontab, il journal e il prompt salvato del modello locale, che contiene le note di memoria della persona. Lasciate dove sono, resterebbero in chiaro sulla radice.

Il progetto: ciascuna di quelle cartelle vive in un **archivio** (store), `STORE = /home/.osyr-state`, una cartella di root (modo 0700) sul volume cifrato. A ogni avvio il servizio fa il **bind mount** di ognuna sul suo posto abituale (un *[[glossary#bind-mount|bind mount]]* fa apparire la stessa cartella in un secondo percorso). I programmi non se ne accorgono. `PLACES` le elenca:

| Posto | Nome nell'archivio |
| --- | --- |
| `/var/lib/iwd` | `iwd` |
| `/var/lib/bluetooth` | `bluetooth` |
| `/var/spool/cron` | `cron` |
| `/var/log/journal` | `journal` |
| `/var/cache/private/osyr-llama` | `llama-cache` |

L'archivio ha anche una cartella `homekeys`, di root con 0700, per le chiavi di ciascuna persona ([[people-and-homes]]).

La unit {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-private-state.service}} avvia il programma {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-private-state}}, che chiama `main()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/privstate.py}}. Il suo ordine conta, ed è scritto nella unit: **dopo** che `/home` è aperta, **prima** che il journal si sposti da `/run` a `/var/log/journal`, e prima di `iwd`, `bluetooth`, `crond` e `osyr-llama`. Allo spegnimento si ferma dopo di essi e smonta, così `/home` può essere chiusa. `RefuseManualStop=yes` è impostato perché fermarla a mano toglierebbe le chiavi del wifi e il journal da sotto i servizi in funzione. È voluta da `sysinit.target` tramite un file drop-in (vedi la sezione "Drop-in e preset" più sotto).

Sulla chiavetta o su un'installazione non cifrata non succede nulla: l'`ExecCondition` della unit esegue `osyr-private-state --check`, che ha successo solo se `install.conf` dice `ENCRYPTED=yes` (`encrypted()`).

Cosa fa `setup()` per ogni posto:

1. Se `/home` non è montata, o l'archivio non è una vera cartella di root senza accesso per gli altri, non fa nulla e lo dice. Anche `store_problem()` ripara il modo.
2. Se il posto è già un mount dallo stesso dispositivo, viene lasciato (già fatto). Se lì è montata un'altra cosa, viene lasciato stare e contato come fallito.
3. Se il posto sulla radice contiene ancora file in chiaro (il primo avvio di un'installazione fatta prima di questa funzione, o dopo il ritorno a un sistema più vecchio), `place_one()` li copia prima **nell'**archivio: in una cartella nuova, scritta su disco (`os.sync()`), rinominata al suo posto, e solo allora la copia in chiaro viene svuotata. Se si ferma a metà, l'avvio successivo fa il resto.
4. Se l'archivio ha già la cartella ma anche la radice contiene file, ciò che manca all'archivio viene aggiunto e nulla nell'archivio viene sostituito. Se un file differisce, l'intera copia in chiaro viene anche conservata accanto alla cartella dell'archivio, come `<name>.from-clear-<date>-<time>`. Poi la copia in chiaro viene rimossa dalla radice.
5. Fa il bind mount, poi rimonta con `nosuid,nodev,noexec` (`BIND_OPTIONS`). Se journald scrive già in `/var/log/journal` (il servizio è partito tardi), prima chiede a journald di lasciare quella cartella (`journalctl --relinquish-var`) e di fare di nuovo il flush dopo.

Quando qualcosa è stato spostato, `mark_other_slot()` scrive la lettera dell'altro slot in `/var/lib/osyr/private-state-other-slot`, così `osyr security status` può dire che l'altro slot potrebbe contenere ancora copie in chiaro ([[security-hardening]]). I fallimenti vengono detti nel journal, contati, e non fermano mai l'avvio.

L'installatore usa `fill()` per creare l'archivio dal sistema della chiavetta prima del primo avvio, così nulla di sensibile tocca mai il disco in chiaro ([[install-and-first-start]]). I posti che nessun servizio ha ancora creato vengono creati prima, e la cartella del journal e i prompt salvati del modello arrivano vuoti ([[install-and-first-start#steps]]).

## zram: memoria compressa {#zram}

Il modello occupa la maggior parte della memoria di un computer da 8 GB, e non c'è nessuna partizione di swap. Senza aiuto, quando la memoria si riempie il sistema si blocca o il kernel uccide qualcosa. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-zram}} (`start`/`stop`, chiamato da {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-zram.service}}) crea **zram**: spazio di swap che vive in RAM ed è compresso (circa 2 a 1), così la memoria poco usata viene compressa invece che persa. Lo script carica il modulo `zram`, imposta la dimensione a **metà della memoria, al massimo 8 GiB**, esegue `mkswap` e `swapon -p 100`. Non fa nulla se esiste `/etc/osyr/zram.disable`. {{file:board/osyr/rootfs-overlay/etc/sysctl.d/90-osyr-zram.conf}} imposta `vm.swappiness = 150` e `vm.page-cluster = 0`: usarlo presto, una pagina alla volta, perché comprimere in RAM costa meno che leggere un disco. La unit è ordinata prima di `swap.target` e di `osyr-llama.service`. Un commento al suo interno registra un errore vero: darle `After=local-fs.target` una volta ha creato un ciclo nell'ordine di avvio, e systemd ha scartato il mount di `/tmp`.

## L'etichetta della versione {#version-sync}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-version-sync.service}} esegue `osyr version --sync` a ogni avvio. Un sistema può essere aggiornato solo con il codice ([[updates]]), e allora la versione scritta in `/etc/osyr/build-info` e in `os-release` deve seguire il codice che c'è davvero. Il `-` prima del comando significa che un fallimento è solo un avviso nel journal e non fa mai fallire l'avvio.

## Drop-in e preset {#dropins}

Due meccanismi di systemd contano per come partono i servizi.

**Drop-in.** Un aggiornamento del codice consegna *file*, ma non i link che crea `systemctl enable`. Quindi un servizio che deve partire su un sistema già installato è voluto tramite un piccolo file in una cartella `*.target.d/`, che è un file normale:

| File | Effetto |
| --- | --- |
| `sysinit.target.d/10-osyr-private-state.conf` | `Wants=osyr-private-state.service` |
| `multi-user.target.d/10-osyr-growroot.conf` | `Wants=osyr-growroot.service` |
| `multi-user.target.d/10-osyr-factory-check.conf` | `Wants` il controllo della password di fabbrica ([[install-and-first-start]]) |
| `multi-user.target.d/10-osyr-bt-note.conf` | `Wants=osyr-bt-note.service`, la registrazione dell'adattatore Bluetooth a ogni avvio ([[everyday-tools#net-bt]]) |
| `emergency.service.d/osyr-fallback.conf` | il fallback descritto sotto "Gli slot" |

**Il preset.** {{file:board/osyr/rootfs-overlay/etc/systemd/system-preset/10-osyr.preset}} dice a systemd quali servizi sono attivi in modo predefinito. Disabilita `sshd` (la persona della chiavetta ha una password nota a tutti), i servizi di sistema di [[glossary#pipewire|PipeWire]] (girano invece per persona) e il servizio proprio di CUPS (parte dal suo socket quando un programma lo chiede). Abilita il firewall, il profilo di alimentazione e il limite di potenza del processore ([[diagnostics#power-limit]]), la sincronizzazione della versione, il controllo giornaliero degli aggiornamenti, `osyr-boot-ok`, `osyr-boot-rearm` ([[updates#trial]]), il controllo della password di fabbrica, [[glossary#zram|zram]], la sorveglianza degli errori del disco (`osyr-diskwatch`), il cercatore di wifi (`osyr-wififind`, [[everyday-tools#wififind]]), la guardia del modello e i due socket proxy che avviano i server di visione e di [[glossary#embedding|embedding]] quando servono ([[model-server]]), il timer della passata di pulizia delle chiavi delle cartelle personali e l'unione degli account ([[people-and-homes]]), il controllo giornaliero dell'altro browser ([[the-box#other-browser]]), Avahi e il socket di CUPS.

## Cosa non viene fatto {#limits}

- La radice **non è cifrata**. È una copia di un'immagine pubblica; non contiene nulla di personale, perché lo stato personale è spostato su `/home`. Il modo per cifrare anche quella richiede un initramfs ed è un piano, non codice.
- Il kernel e GRUB non sono verificati all'avvio: nulla controlla che siano quelli che sono stati installati.
- `grubenv` è un file normale sull'ESP, leggibile da root, e chiunque abbia root può cambiare quale slot parte.
