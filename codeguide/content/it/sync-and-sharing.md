---
id: sync-and-sharing
title: Sincronizzazione tra dispositivi e condivisione di file
short: Sync e condivisione
summary: La sincronizzazione cifrata dei dispositivi di una persona tramite il server di sync, e l'invio di file a un telefono nella rete di casa.
commit: 2e7aa764
---

## Perché esiste questo pezzo {#why}

Qui vivono due esigenze separate, con una cosa in comune: i dati escono dal computer, quindi il codice fa molta attenzione a chi può leggerli.

- **Sync.** Una persona può avere un computer e un telefono (o due computer). Vuole le stesse note, gli stessi documenti, eventi del calendario, chat
  e memorie dell'assistente su tutti, senza consegnarli a un'azienda. OSYR tiene i dati **sigillati sul dispositivo**
  e usa un piccolo server solo come cassetta delle lettere per elementi sigillati.
- **Condivisione.** La persona vuole mettere una foto sul telefono, o prenderne una, senza cavo, senza un account cloud e senza un'app sul telefono.
  `osyr share` serve i file per qualche minuto alla rete wifi di casa e mostra un codice QR.

Entrambi sono comandi della persona. L'assistente non può eseguire `osyr sync`, e `osyr share` chiede alla persona ogni volta.

## Sync: l'idea {#sync}

La regola è che **il server non può leggere nulla**. Ogni elemento (una nota, un evento del calendario, una chat) viene sigillato con AES-256-GCM
sul dispositivo prima di uscirne, con una chiave che il server non riceve mai. Il server tiene un elenco di blob opachi con
nomi dall'aspetto casuale e un contatore. Il protocollo completo è in `docs/SYNC-PROTOCOL.md`; questa sezione segue il codice.

Il pacchetto {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/}} ha queste parti:

| File | Ruolo |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/cli.py}} | i comandi `osyr sync on`, `add`, `join`, `now`, `devices`, `forget`, `off` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/keys.py}} | le chiavi, i nomi degli elementi, la sigillatura, l'abbinamento e la rotazione delle chiavi |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/crypto.py}} | AES-256-GCM, X25519 e HKDF, richiamati dalla `libcrypto` di OpenSSL tramite `ctypes` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/xwing.py}} | lo scambio di chiavi post-quantistico (X-Wing), condiviso con le chiamate private ([[calls]]) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py}} | un ciclo di sync: cosa inviare, cosa prendere, cosa fare in caso di conflitto |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/sources.py}} | i tipi di dati sincronizzati e come si legge e si scrive ciascuno |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/state.py}} | ciò che questo dispositivo ricorda tra un ciclo e l'altro |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/client.py}} | il client HTTP del server (solo libreria standard; https, tranne `127.0.0.1` nei test; nessun reindirizzamento) |

### Cosa viene sincronizzato {#sources}

`sources.py` ha una sorgente per ogni tipo:

| Tipo | Dove si trova | Id dell'elemento |
| --- | --- | --- |
| note | `~/Notes/*.md` | il nome del file |
| doc | `~/Documents`: `.odt .ods .odp .pdf .md .txt` | il percorso all'interno |
| event | `~/Calendar/agenda.ics`, un elemento per evento | l'UID dell'evento |
| chat | `~/.local/share/osyr/chats/*.json` | il nome del file |
| memory | `~/.local/share/osyr/memory.json`, un elemento per nota | un hash del suo testo |

Ciò che arriva da un altro dispositivo viene controllato come qualunque input esterno: un link non viene mai seguito (`O_NOFOLLOW`), i percorsi restano dentro
la cartella della sorgente, le cartelle nascoste (`.versions`, `.trash`) vengono saltate, e un file oltre `MAX_CONTENT` (47 MiB) non viene sincronizzato. Le scritture sono atomiche.
Una nota sovrascritta da un altro dispositivo conserva la versione precedente in `.versions`, e una cancellata da un altro dispositivo va in `.trash`.

### Chiavi e sigillatura {#keys}

Il primo dispositivo crea una chiave casuale `K` (epoca 1) e una chiave dei nomi (`SyncKeys.new`). Il nome di un elemento sul server è
`HMAC(name_key, kind + NUL + id)` tagliato a 32 caratteri esadecimali (`item_name`), così il server non vede né il tipo né il nome. Un elemento è
`OSY1 || epoch || AES-256-GCM(...)`, legato al suo nome (`seal_item`), quindi il server non può scambiare un elemento con un altro.
Le chiavi e l'identità del dispositivo stanno in `~/.local/share/osyr/sync/keys.json` (modo 0600 in una cartella 0700; rifiutato se è aperto ad altri).

### Aggiungere un dispositivo: l'abbinamento {#pairing}

Un nuovo dispositivo ha bisogno di `K`, e deve riceverla in un modo che il server non possa manomettere. I passi, come li eseguono `add` e `join` in `sync/cli.py`:

1. Sul primo dispositivo la persona esegue `osyr sync add`. Il server dà un breve **codice di invito** (8 lettere, valido 10 minuti). Viene mostrato
   sullo schermo, con un codice QR quando esiste `qrencode`.
2. Sul nuovo dispositivo la persona esegue `osyr sync join <server>` e digita il codice (il codice viene chiesto, non passato sulla riga di comando: altri
   utenti possono leggere le righe di comando).
3. Il nuovo dispositivo pubblica per prima cosa un **impegno** (commitment) sulle proprie chiavi e sul proprio id (`commit`, slot `b_commit`). Solo dopo chi invita pubblica una
   coppia di chiavi fatta apposta per questo abbinamento, e il nuovo dispositivo pubblica le sue chiavi. Impegnarsi per primi impedisce al server di scegliere chiavi che combacino.
4. Entrambi gli schermi mostrano **6 cifre** calcolate su entrambe le chiavi e entrambi gli id (`check_digits`). La persona dice sì sul primo dispositivo solo se il secondo
   mostra le stesse cifre.
5. Il primo dispositivo sigilla `K` per il nuovo (`wrap_for_pairing`) con una chiave ricavata sia da uno scambio **X-Wing** con la chiave [[glossary#x-wing|X-Wing]] del nuovo dispositivo sia da uno
   scambio X25519 tra la chiave di abbinamento e la chiave X25519 del nuovo dispositivo, così un
   server che oggi conserva l'involucro non potrà aprirlo nemmeno con un computer quantistico in futuro. Poi conferma il dispositivo e lo aggiunge all'elenco
   sigillato `devices`.

Se si interrompe in qualunque altro modo (un no, un timeout), il dispositivo che si era iscritto con il codice viene dimenticato dal server. Il primissimo dispositivo si crea con un **codice di configurazione** che
l'amministratore del server genera (`sync-server.py add-space`).

### Un ciclo di sync {#cycle}

`osyr sync now` è ciò che esegue {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.service}}, avviato da
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-sync.timer}}. Il timer è **spento per impostazione predefinita**: i comandi dicono alla persona di eseguire
`systemctl --user enable --now osyr-sync.timer`. Quando è acceso, parte due minuti dopo l'avvio e poi 5 minuti dopo la fine di ogni esecuzione (`OnUnitInactiveSec=5min`), a bassa priorità (`Nice=10`, I/O in idle).
Il servizio non fa nulla se `~/.local/share/osyr/sync/keys.json` non esiste.

Il motore ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sync/engine.py#Engine}}, metodo `cycle`) compie due fasi:

- **Su.** Ogni sorgente viene scandita. Un elemento il cui contenuto differisce dall'ultimo sincronizzato viene sigillato e inviato con il contatore successivo di questo dispositivo nel suo
  **vettore di versione** (una piccola tabella "dispositivo -> quante modifiche ha fatto", che dice quale tra due versioni è più recente). L'invio dichiara quale versione si aspetta (`If-Seq`); un 409
  significa che qualcun altro ha scritto prima, e le due vengono unite.
- **Giù.** Si scaricano e si aprono le modifiche del server dall'ultimo numero di sequenza visto. Una versione più vecchia di quella nota viene ignorata (un replay);
  una più nuova viene scritta in locale se la versione locale non è cambiata dall'ultimo sync; altrimenti è un **conflitto**.

La regola per i conflitti è che **nulla va perso**. Una nota, un documento o una chat conserva la versione locale e scrive l'altra accanto come
`<name> (from <device>).<ext>`, e l'assistente viene avvisato al turno successivo. Per gli eventi del calendario vince l'orario più recente e l'altro va nelle `.versions` dell'Agenda;
le note di memoria le conservano entrambe. Una modifica batte sempre una cancellazione, e le cancellazioni viaggiano come piccoli segni di cancellazione sigillati.

### Dimenticare un dispositivo {#forget}

`osyr sync forget <name>` serve per un dispositivo perso o regalato. Da quel momento il server lo rifiuta, e il dispositivo su cui si esegue il comando **ruota la chiave**: una nuova `K` all'
epoca+1 viene avvolta per ogni dispositivo rimasto (`wrap_rotation`), e gli elementi vengono sigillati di nuovo con essa (`start_reseal`), così il dispositivo dimenticato non può leggere ciò che
viene scritto dopo. Gli altri dispositivi prendono la nuova chiave al loro prossimo sync. I dati che aveva già, ovviamente, restano su di esso.

### Chi può eseguirlo {#only-person}

I comandi sono della persona. `run` in `sync/cli.py` rifiuta con `USER_ONLY` quando viene chiamato con `--json` o da dentro una sessione di chat (`OSYR_CHAT_SESSION`),
e quelli che cambiano chi fa parte del gruppo rifiutano senza un terminale. Rifiuta anche di girare come root (`NOT_AS_ROOT`).

## Il server di sync {#server}

{{file:scripts/sync-server.py}} è un server Python con sola libreria standard (HTTP e SQLite) che "keeps the encrypted items of one person's OSYR devices; it cannot read them" (conserva gli elementi cifrati dei dispositivi OSYR di una persona; non può leggerli). Ascolta
dietro Apache, sotto `/osyr-sync/v1/`. Le sue risorse, in `route`: `enroll`, `invite`, `changes`, `devices`, `pairing/<slot>`, `items/<name>`, `keys/<device>`.

- Uno **spazio** è l'archivio di una persona, con un limite di dimensione (`DEFAULT_QUOTA`, 2 GiB). L'amministratore ne crea uno sul server con `add-space`, che stampa il codice di configurazione una sola volta; `list-spaces` e `remove-space` sono gli altri
  due comandi di amministrazione, eseguiti sul server, mai via HTTP.
- I token, i codici di configurazione e i codici di invito sono conservati solo come hash SHA-256. I codici di configurazione durano 7 giorni (`SETUP_TTL`), i codici di invito 10 minuti (`INVITE_TTL`).
- I codici sbagliati sono limitati per indirizzo (`WRONG_PER_ADDRESS`) e in totale (`WRONG_ALL`). Un elemento pesa al massimo 64 MiB (`MAX_ITEM`).
- Il codice di abbinamento viaggia in un'intestazione (`X-Pair-Code`), non nell'URL, perché gli URL finiscono nei log del server web. Nomi, token e indirizzi non vengono registrati.
- Un corpo JSON viene decodificato come UTF-8 rigoroso; uno che non lo è, o che si annida più a fondo di quanto Python possa analizzare, riceve un `400`.

## `filekey.py`: segreti a riposo sul telefono {#filekey}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/filekey.py}} è un piccolo aiutante per l'app del telefono. Sul computer, i file segreti delle chiamate e del sync sono file normali con modo 0600 in cartelle 0700, protetti dalla
cifratura del disco. L'app Android aggiunge uno strato: passa a ogni programma Python una chiave (a sua volta protetta dal keystore di Android) sullo standard input, e `set_key` fa sì che
chi scrive file segreti li sigilli come `MAGIC || nonce || AES-256-GCM(...)`, con il nome del file nei dati autenticati, così un file sigillato non può essere messo al posto di un altro. Senza chiave
(il computer), `seal` e `open` non fanno nulla e ogni file è identico byte per byte a prima. Dove un file esiste ma non si può aprire, chi legge solleva `Locked` e non lo tratta mai come "ancora nessun file", così una nuova identità di chiamata o nuove chiavi di sync
non vengono mai create per errore sopra un file buono.

## Condividere file con un telefono {#share}

`osyr share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/share.py}}) ha tre forme:

| Comando | Cosa fa |
| --- | --- |
| `osyr share <files...> [--minutes N]` | serve i file; il telefono inquadra un codice QR e li scarica (più file: un solo zip) |
| `osyr share receive [--minutes N]` | il telefono apre una pagina, sceglie dei file e li invia; finiscono in `~/Downloads/phone` |
| `osyr share stop` | termina ciò che si sta condividendo |

Il valore predefinito è 10 minuti (`DEFAULT_MINUTES`), al massimo 60. Perché HTTP semplice e non HTTPS: un telefono mostra un avviso spaventoso per un certificato autofirmato (insegnando alle persone a ignorarlo), e non
esiste un certificato pubblico per un indirizzo della rete di casa. L'intestazione di `share.py` elenca ciò che lo rende comunque sicuro.

### I passi {#share-steps}

1. **Dove sono?** `lan.current()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/lan.py}}) trova la rete di casa: un'interfaccia fisica (wifi o cavo, mai una VPN, un bridge di container o il loopback) con un indirizzo IPv4 privato
   (10/8, 172.16/12, 192.168/16) su una sottorete non più grande di un /16. Un indirizzo pubblico viene rifiutato.
2. **Chiedere alla persona.** `start` prepara una domanda che nomina la rete (il nome del wifi o "il cavo") e ogni file, con un token di conferma. Nella chat questa è la domanda del comando stesso
   (`CONFIRM_REQUIRED`), mai risolta con "sempre". I file che sono segreti (`zones.hidden`: password, chiavi) vengono rifiutati.
3. **Aprire i file una volta sola**, dopo il sì (`Share`), e creare un **token casuale a 128 bit** (`secrets.token_urlsafe(16)`) che va nell'indirizzo: `http://<address>:<port>/<token>/`. L'indirizzo non corrisponde mai a un percorso.
4. **Mettersi in ascolto** solo sull'indirizzo della rete di casa, su una porta casuale (`Server`).
5. **Aprire il firewall per quella porta** con `osyr-share-port` (sotto).
6. **Mostrare il codice QR** in una finestra (`window_qr`) o nel terminale; l'indirizzo passa attraverso un file o una pipe, mai una riga di comando.
7. **Servire** finché non c'è il download, il limite di tempo, Ctrl+C o `osyr share stop`; poi chiudere la porta, la finestra e i file. Si risponde solo agli indirizzi della sottorete di casa (`allowed`); un token sbagliato viene contato, e dopo `BAD_MAX` (50) richieste sbagliate ci si ferma
   (`PROBED`).

Ricevere scrive solo in `~/Downloads/phone` con un nome ripulito che non sostituisce mai un file, con questi limiti: 4 GiB per file, 8 GiB in tutto, 500 file, e sempre `RECEIVE_KEEP_FREE` (1 GiB) lasciato libero sul disco.
Il registro dello strumento conserva conteggi, dimensioni e durate, mai nomi, indirizzi o il token.

### Aprire una sola porta del firewall {#share-port}

Il firewall normalmente rifiuta tutto ciò che arriva da fuori ([[security-hardening]]). Una condivisione ha bisogno di una porta aperta verso la sottorete di casa. Serve root, e la persona non deve aver bisogno di una password a ogni condivisione, quindi:

- {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-share}} permette ai membri di `osyr-people` di eseguire `/usr/lib/osyr/osyr-share-port open *` e `close *` senza password, e nient'altro. Il nome ordina dopo `wheel` di proposito: sudo usa l'ultima regola che corrisponde.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-share-port}} gira come root e controlla tutto da sé: la porta è 1024-65535, i minuti 1-60; calcola da solo la sottorete (mai presa da chi chiama);
  apre una porta solo se un processo `osyr share` della persona che ha lanciato sudo (`SUDO_UID`) è **in ascolto proprio in quel momento** sull'indirizzo di casa (legge `/proc/net/tcp` e poi quale processo tiene quel socket);
  e mai più di `MAX_OPEN` (2) porte alla volta. Così nessun altro programma può usarlo per aprire il firewall.
- La porta entra nel set [[glossary#nftables|nftables]] `share4` della tabella `inet osyr` **con un timeout** (i minuti più uno). Se `osyr share` viene terminato, il kernel chiude la porta allo scadere del tempo. Ricaricare il firewall svuota il set.
  Chiudere non richiede controlli, perché toglie soltanto l'accesso.

## Cosa non fa {#limits}

- Il sync nasconde il **contenuto**, non **il fatto che sincronizzi**: il server vede quanti elementi ci sono, le loro dimensioni, quando cambiano e da quale indirizzo. I nomi degli elementi sono nascosti.
- Un dispositivo che era sincronizzato e poi dimenticato conserva ciò che aveva già.
- Una condivisione usa HTTP semplice nella rete di casa: qualcuno sullo stesso wifi che riesca a osservare il traffico potrebbe vedere il file durante il download. Il token, il download unico e il limite di tempo breve restringono ciò che potrebbe fare.
- OSYR non sa quale wifi sia il tuo: chiede ogni volta.
