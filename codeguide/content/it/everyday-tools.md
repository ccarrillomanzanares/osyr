---
id: everyday-tools
title: Strumenti di ogni giorno: file, backup, dispositivi e routine
short: Strumenti di ogni giorno
summary: Il resto del comando osyr: file e ricerca nei documenti, backup, il vault delle password, archivi e moduli PDF, rete e Bluetooth, dischi, stampa, scansione, fotocamera, riunioni, routine, programmazioni, promemoria, il riepilogo e la traduzione.
commit: 1a440695
---

## Perché esiste questo pezzo {#why}

Il comando `osyr` ([[osyr-cli]]) ha uno **spazio** per ogni cosa che una persona fa. La maggior parte degli spazi ha un capitolo
proprio; questo copre il resto, raggruppato per famiglia. Condividono alcune regole, e conoscerle rende ogni famiglia
veloce da leggere:

- **Leggere è gratis, cambiare chiede.** Un comando che legge soltanto risponde subito. Un comando che spende qualcosa
  (carta e inchiostro, una registrazione, un download) o cambia qualcosa di importante risponde `CONFIRM_REQUIRED` con un
  token monouso che rappresenta esattamente ciò che succederà; la chat ripete il comando con `--confirm TOKEN` solo dopo il sì della
  persona. [[guards]] e [[assistant]] spiegano l'altro lato.
- **L'assistente non vede mai un segreto.** Password, chiavi di backup e [[glossary#recovery-phrase|frasi di recupero]] le digita la persona nel proprio
  terminale. I comandi eseguiti dall'assistente non hanno un terminale, quindi questi comandi rispondono `USER_ONLY`.
- **Le tracce sono conteggi, mai contenuti.** Ogni comando scrive una riga in `tools.log` con le sue parole e il codice di risultato,
  e a volte conteggi (pagine, file, caratteri). Mai un nome di file, una parola cercata o un brano ([[diagnostics]]).
- **Prima in locale.** La ricerca, la traduzione, gli appunti di una riunione e la scansione girano tutti sul computer. Dove qualcosa
  va scaricato (un modello di traduzione), prima viene un sì.

Le sezioni qui sotto seguono l'ordine della tabella.

| Famiglia | Comandi | File principale |
| --- | --- | --- |
| File e ricerca nei documenti | `osyr files ...` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}} |
| Backup | `osyr backup` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} |
| Vault delle password | `osyr passwords` | {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}} |
| Archivi e moduli PDF | `osyr files archive`, `osyr pdf` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} |
| Rete e Bluetooth | `osyr net`, `osyr bt` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} |
| Dischi | `osyr disk` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} |
| Stampa, scansione, fotocamera | `osyr print`, `osyr scan`, `osyr camera` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}} |
| Riunioni | `osyr meeting` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} |
| Lavoro a orari fissi | `osyr routine`, `osyr schedule`, `osyr remind`, `osyr brief` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}} e altri |
| Traduzione | `osyr translate` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} |

## File e ricerca nei documenti {#files}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}} è lo strumento semplice per i file: `osyr files find WORDS [--in FOLDER] [--content]`, `list`, `read [--from N]`
e `undo`. È **di sola lettura**. Lavora nella cartella personale, sui dischi montati, in `/tmp` e in `/usr/share/osyr`
(`ALLOWED`), e non legge mai i luoghi nascosti elencati in `zones.py` (chiavi, password, lo stato di OSYR stesso), nemmeno se
glielo si chiede. Viene rifiutato anche un file che inizia come una chiave privata, ovunque si trovi. Una lettura restituisce circa `CHUNK` (3.000) caratteri alla volta, perché un modello piccolo possa gestirli, e legge i PDF
con `pdftotext`. Con un fornitore di modelli remoto la chat chiede prima di mandare fuori il contenuto di un file. `files undo`
rimette la versione precedente dell'ultimo file che l'assistente ha cambiato (il codice che fa quelle modifiche, `edits.py`,
è in [[guards]]).

`osyr files search WORDS` trova i documenti per **ciò che dicono**, non solo per nome: "il PDF dell'assicurazione dell'estate". È
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}}, interamente locale. Un solo file contiene l'indice, `~/.local/share/osyr/docsearch.db` (modo 0600,
dentro la cartella di OSYR stesso, che l'assistente non legge mai e che il box non mostra, [[the-box]]). Combina due
ricerche:

- **parole**: SQLite FTS5 (un indice a testo completo), con gli accenti ignorati, così `factura electrica` trova `Factura eléctrica`;
- **significato**: un piccolo modello di [[glossary#embedding|embedding]] multilingue (`granite-embedding-107m-multilingual`, `DIM` = 384 numeri per
  brano), servito dal `llama-server` dell'immagine. Un **embedding** è un elenco di numeri che colloca un testo in base al
  significato, così testi simili sono vicini.

Le due liste di risultati vengono unite per posizione (**reciprocal rank fusion**, `RRF_K`), con una spinta per un file la cui data corrisponde
a un mese, una stagione o un anno della domanda, o il cui tipo (PDF, foglio di calcolo) è nominato dalla domanda. Un brano deve raggiungere
`SEMANTIC_MIN` (0,55) per contare come "riguardante" la domanda.

Cosa viene indicizzato: Documents, Downloads, Desktop e Notes, più le cartelle aggiunte con `osyr files index add` e rigorosamente
dentro la cartella personale. Mai una cartella nascosta, un link, o un file il cui nome dice che contiene chiavi o password
(`SECRET_NAME`). Il testo viene da PDF, ODF, file Office e testo semplice, ognuno letto in un **processo figlio con limiti rigidi**
di processore, tempo e memoria (`extract_isolated`, `EXTRACT_CPU`, `EXTRACT_WALL`, `EXTRACT_MEM`), perché
un file è input non fidato. Le immagini vengono saltate: l'immagine non ha un programma OCR.

L'indicizzazione è un lavoro in secondo piano. {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.timer}} avvia
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.service}} cinque minuti dopo l'inizio della sessione e poi 15 minuti dopo
la fine di ogni esecuzione. Il servizio esegue `osyr files index run --background` alla priorità più bassa di CPU e disco (`Nice=19`,
pianificazione idle, `MemoryMax=400M`). L'esecuzione è educata: si ferma a batteria, sotto carico, mentre il modello dell'assistente
sta scrivendo, entro `CHAT_QUIET` (120 s) dall'ultima riga della chat, durante una chiamata o una registrazione, e dopo `RUN_BUDGET` (20
minuti). La successiva riprende da dove si era fermata, e i file invariati (per dimensione e data) non vengono riletti. Altri
sottocomandi: `index status|pause|resume|rebuild|forget|folders|add|remove`.

## Backup {#backup}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} fa copie **cifrate e incrementali** dell'intera cartella personale su un disco USB o esterno (o una
cartella). Comandi: `now`, `list`, `files`, `status`, `verify`, `restore`, `forget`, `schedule`, `key show|enter`.

- Tutto è sigillato con AES-256-GCM sotto chiavi derivate da un segreto a 256 bit, che è la **frase di recupero**.
  L'intestazione dice che è solo simmetrico. La frase viene mostrata e inserita dalla persona in un terminale (`key show`,
  `key enter`); inserirla su una nuova installazione permette a quel computer di leggere il vecchio disco. Senza un terminale entrambi rispondono `USER_ONLY`.
- I file vengono tagliati in pezzi (`PIECE`, 4 MB) e i pezzi vengono scritti in pacchetti (`PACK`, circa 32 MB). Un'istantanea (snapshot) si
  chiama con data e ora e una breve sigla esadecimale (`SNAP_RE`). Il primo backup crea la chiave.
- `NEVER` elenca ciò che viene lasciato fuori: `.cache`, il cestino, l'archivio del box (`.local/share/containers`), le chiavi e lo
  stato del backup stesso, i dati del sync, l'indice di ricerca e la registrazione delle finestre dell'ultima sessione (`osyr ui restore`, [[desktop]]). Anche i file dei modelli (`MODEL_EXT`) vengono saltati.
- `now`, `verify` e `restore` girano **in secondo piano** e finiscono con un avviso, a meno di `--wait`.
- `restore` chiede prima e **non cancella nulla**: riporta i file nella cartella personale (o in un'altra cartella con `--to`). Un
  file diverso da quello del backup viene prima messo da parte in `~/.local/share/osyr/backup-aside` (`ASIDE`), non perso.
- `schedule DISK --at HH:MM` fa ripetere il backup usando `osyr schedule` (sotto), e chiede prima.

## Il vault delle password {#passwords}

Il vault ({{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}}) è costruito attorno a una promessa: **l'assistente non vede mai una password**. I pezzi:

| File | Ruolo |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/cli.py}} | il comando `osyr passwords` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/vault.py}} | il file del vault: `~/.local/share/osyr/passwords/vault.age`, modo 0600, JSON all'interno |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/agefile.py}} | il formato del file: **age** v1, un solo destinatario con passphrase (scrypt) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/ossl.py}} | le primitive di cifratura dalla libcrypto di OpenSSL tramite `ctypes` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/daemon.py}} | il processo proprio del vault mentre è sbloccato |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/prompt.py}} | la piccola finestra in cui la persona conferma un riempimento automatico con un tasto |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/sendask.py}} | dopo un riempimento, la domanda della chat «inviare ciò che il browser ha risposto al modello remoto?», nella stessa finestra |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/secure.py}} | input solo da terminale, memoria che non può essere scaricata su disco |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/kdbx.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/importcsv.py}} | importazione ed esportazione (KeePass `.kdbx`, CSV del browser); una voce sbagliata non ferma mai un'importazione: una voce senza titolo o indirizzo si chiama "no name 1", "no name 2"..., e il risultato conta ogni tipo (`import_text` in `cli.py`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/onscreen.py}} | dice agli strumenti di cattura dello schermo se una password può essere sullo schermo in questo momento |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/pkcs12.py}} | legge il file `.p12` / `.pfx` di un certificato personale (OpenSSL tramite `ctypes`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/certhelper.py}} | l'helper dei certificati del browser, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-cert}} |

Il vault è un normale file **age**: su qualunque computer, `age -d vault.age` con la password principale lo apre, così la
persona non resta mai prigioniera di OSYR. `osyr passwords unlock` (digitato in un terminale) lo apre e avvia
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault}}, che tiene in memoria solo la chiave del file di 16 byte e nient'altro; ogni richiesta
rilegge il file. Si blocca da solo dopo `LOCK_MINUTES` (10) senza uso, quando lo schermo si blocca, o quando gli viene detto.
La sua memoria è marcata come non scaricabile e bloccata nella RAM (`harden`). Ascolta su un socket in una cartella privata della
sessione e risponde solo ai programmi dello stesso utente (`SO_PEERCRED`).

Quali comandi può eseguire l'assistente? `list` (siti e nomi utente, mai una password), `generate`, `fill`, `lock`,
`status` e `delete` (con richiesta). Qualunque cosa che mostri o prenda una password (`show`, `copy`, `add`, `export`) richiede il
terminale in cui ha digitato la persona, quindi viene rifiutata all'assistente con `USER_ONLY`. `export` guarda il luogo prima di chiedere la password principale (`writable_place`): una cartella che non esiste, non è scrivibile o è su un disco di sola lettura risponde `CANNOT_WRITE` con il motivo e un suggerimento (`cannot_write`); il file viene poi scritto intero con un nome temporaneo e messo al suo posto senza sovrascrivere (`write_new_file`; v0.72.0: vedi «Dove viene scritta un'esportazione» più avanti). `copy` mette la password negli
appunti per `COPY_SECONDS` (30) marcata come password, così la cronologia degli appunti la salta.

### Dove viene scritta un'esportazione {#export-place}

*Novità della v0.72.0.* Spesso una persona esporta su una chiavetta USB, e le chiavette FAT ed exFAT non hanno hard link, di cui il primo modo di mettere il file al suo posto ha bisogno. `write_new_file` scrive i dati in un nome temporaneo nascosto nella stessa cartella (`.NAME.PID.RANDOM.tmp`, modo 0600), poi prova tre modi, senza mai sovrascrivere un file che esiste:

1. un hard link al nome finale (`os.link`), poi il nome temporaneo viene rimosso;
2. dove non ci sono hard link (`NO_LINKS`: FAT, exFAT), `rename_noreplace`, la chiamata di sistema `renameat2` con `RENAME_NOREPLACE`: il rinominare fallisce se nel frattempo è comparso il nome;
3. dove nemmeno questo è possibile per il sistema o il file system, `copy_exclusive`: il file viene creato solo se non esiste (`O_CREAT|O_EXCL|O_NOFOLLOW`), scritto, e rimosso di nuovo se la scrittura fallisce.

Un'esportazione interrotta a metà può lasciare il suo file temporaneo, che può contenere tutte le password in chiaro, perciò `clear_stale_temps` parte per prima in quella cartella: rimuove solo i nomi che corrispondono a `TEMP_NAME`, che sono file regolari di questa persona e il cui processo non esiste più, e non segue mai un link. Se il file è al suo posto ma il suo nome temporaneo non si può rimuovere, non è un errore. Se un'esportazione fallisce e il file temporaneo non si può rimuovere, `cannot_write` aggiunge che nella cartella può restare un file nascosto. Il file è leggibile solo dalla persona (0600), ma un disco FAT, exFAT o NTFS non tiene un proprietario per file, quindi chiunque abbia la chiavetta può leggerlo (l'aiuto lo dice e consiglia l'esportazione kdbx o age per una chiavetta).

Il **riempimento automatico** lega tutto questo al browser ([[falken-apps]]). `osyr passwords fill` chiede al vault di compilare un modulo di accesso.
Il vault chiede il modulo all'estensione web della pagina, poi apre una propria finestra
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-prompt}}) che mostra il sito e i nomi utente, ognuno con una lettera casuale. Compila solo
la persona che preme una lettera; la password va direttamente all'estensione, e solo su una pagina la cui origine è
esattamente quella della voce e solo nel frame principale. `onscreen.py` poi fa rifiutare gli strumenti di cattura dello schermo finché una pagina compilata
può ancora mostrare la password. Ogni compilazione (il Super+P della persona, `osyr passwords fill` e la compilazione automatica dell'assistente) passa prima da `browser_in_front` in `daemon.py`, che decide il browser: il browser Falken, o l'altro browser (Firefox) solo finché la persona ha lasciato lavorare lì l'assistente, il collegamento indica Firefox come browser guardato per ultimo, e la finestra davanti è proprio quel Firefox. Quando non si può stabilire, rifiuta con `OTHER_BROWSER` e parole adatte al caso (impostazione spenta, Firefox non ancora collegato, finestra privata o nessuna pagina, incerto), così una password non può mai essere compilata in una pagina che la persona non sta guardando ([[falken-apps#firefox]]). Una finestra di Firefox davanti non lascia mai andare una compilazione al browser Falken. In Firefox la cassaforte compila solo il documento principale della scheda attiva, solo una voce esattamente dell'origine di quella scheda, e l'origine è controllata di nuovo dall'estensione e dallo script della pagina; quando l'esito non si può sapere si dice alla persona che la pagina potrebbe essere stata compilata (`MAYBE_FILLED`), e una pagina che butta via un valore che non ha visto scrivere viene distinta (`NOT_KEPT`). Dopo una compilazione in Firefox, `onscreen.py` rifiuta le catture dello schermo solo mentre una scheda di Firefox in vista è su un sito compilato (`filled-fx`). Ogni rifiuto al tasto della persona mostra un avviso con il motivo (`fill_notice` in `passwords/cli.py`); il suo no non mostra nulla.

*Novità della v0.72.0.* Tre cose sono cambiate nel riempimento per l'altro browser.
Primo: quando davanti c'è la finestra del vault stesso (Super+P con il vault bloccato: in essa si digita la password principale e il
riempimento segue), `front_for_fill` in `daemon.py` prende la finestra che sway aveva a fuoco subito prima, trovata con
`focus_order`; le finestre del vault stesso sono quelle con l'app id `VAULT_APP_ID` (`falken-passwords`). Qualunque altra finestra
davanti viene presa così com'è. Secondo: quando non c'è un collegamento ma una finestra di Firefox è aperta e non è quella davanti, il
rifiuto è `OTHER_BROWSER` (incerto), mai «il browser non è aperto», che mandava la persona nella direzione sbagliata
(`firefox_window_open`). Terzo: ogni `Refused` porta una breve parola `at` che dice quale controllo ha rifiutato; `note` la scrive
in `passwords.log` accanto al codice, così due rifiuti con lo stesso codice si possono distinguere (sempre e solo parole fisse). Dal lato
del browser, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} registra un collegamento che si chiude subito e senza una parola come un solo
`unlinked` con il motivo `refused` (l'interruttore della persona è spento), e poi tace finché un collegamento non tiene l'host,
invece di scrivere `linked` e `unlinked` ogni due secondi. Una revisione successiva ha aggiunto tre regole (anch'esse della v0.72.0). La finestra sotto quella del vault viene presa solo se è nello spazio di lavoro della finestra del vault (`workspace_of`, così una finestra non in mostra non è mai quella giusta) e solo se la finestra del vault è davvero del vault (`vault_window_ours`): qualunque programma può dichiarare l'app id, quindi il suo processo deve essere quello di questo vault o uno che ha aperto lui stesso (`PROMPTS`). Quando il programma all'estremità del collegamento lato browser non è quello di OSYR (`link_ok` dice di no), il rifiuto è `LINK_NOT_OURS`, un rifiuto di sicurezza che non è mai «il browser non è aperto» e mai «premi di nuovo il tasto»: il vault non gli invia nulla, e `fill_notice` dice alla persona di riavviare il computer e di segnalarlo se si ripete (`browser_in_front` lo lascia passare qualunque finestra sia in primo piano).

Il vault riempie Firefox solo finché l'uso di Firefox da parte dell'assistente (`browser.engine.firefox`) è attivo: non c'è un secondo
interruttore. Perciò la persona viene avvisata, in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}}: `remind_at_launch` mostra `VAULT_REMINDER` una volta come
avviso sul desktop la prima volta che l'altro browser si apre mentre esiste un vault e l'interruttore è spento (un file di segno
lo ricorda), e `vault_made` lo mostra quando si crea o si importa un vault mentre l'altro browser è installato.
`osyr passwords status` aggiunge la stessa riga finché l'altro browser è installato e l'interruttore è spento
(`firefox_line`; `firefox_switch_off` nei dati). Novità della v0.72.0: l'avviso arriva una sola volta, qualunque dei due casi avvenga per primo: `show_vault_reminder` non fa nulla se `reminded` dice che è già stato mostrato, e scrive il segno (`~/.local/state/osyr/vault-firefox-reminded`) prima di mostrare qualcosa. Se il segno non si può scrivere (disco pieno o di sola lettura), un flag in `$XDG_RUNTIME_DIR` lo limita a una volta per sessione di accesso; senza nessuno dei due non viene mostrato, così non arriva a ogni avvio. `status` guarda prima l'interruttore e solo poi, in modo leggero, se il browser c'è (`vault_reminder_line`, `looks_installed`), perché un controllo completo dei file del browser è troppo lento a ogni status.

**Dopo un riempimento** una pagina potrebbe riscrivere la password in una forma che il browser non può nascondere,
quindi un modello remoto riceve ciò che risponde il browser solo dopo il sì della persona ([[when-you-ask#wrong]]).
`sendask.py` lo chiede nello stesso tipo di finestra della cassaforte, con `daemon.ask_person` (`{"action": "send"}`):
sullo spazio di lavoro visibile, non nel terminale della chat, che il browser ha appena coperto. `show_send` di
`prompt.py` nomina il sito e il fornitore; una lettera a caso è «sì, questa volta», un'altra «sì per questo sito
finché la cassaforte non si blocca», Esc è no. `wait_alone` accetta una lettera solo quando la finestra ha il focus
(`sway_focused`, o il segnale di focus del terminale) e sono passati `ARM` (2 s) senza alcun tasto, e solo premuta da
sola (`ALONE`, 0,6 s): una frase scritta per la chat non risponde nulla e fa ricominciare l'attesa. Chiusa o senza
risposta (`PROMPT_WAIT`, 60 s) è nessuna risposta, che al modello non dice nulla. `marker_hold` tiene `prompt.up`
finché c'è una finestra di questo tipo. `vault_id` è il processo della cassaforte aperta (il suo pid e l'ora di avvio
finché tiene il blocco di `vault.pid`): la chat conserva con esso un «sì per questo sito», così il sì finisce quando la
cassaforte si blocca e quel processo termina.
Le finestre della cassaforte chiedono al terminale di marcare ciò che si incolla, e un testo incollato e marcato non vale mai come il tasto.

**Certificati personali.** Alcuni siti (soprattutto le pubbliche amministrazioni) identificano una persona con un certificato durante
l'handshake TLS invece che con una password. Il vault conserva anche questi, in un elenco `certificates` accanto alle password nello
stesso file cifrato, e il browser ne chiede uno solo tramite la finestra del vault:

1. `osyr passwords certificate import FILE` (della persona stessa: `USER_ONLY` per l'assistente, come ogni comando di passwords che non può
   eseguire) legge il file con `pkcs12.py`. La password del file viene digitata nel terminale
   (`secure.read_secret`) e non viene mai conservata: ciò che si conserva è il certificato, le autorità che l'hanno emesso (in
   ordine) e la chiave come PEM PKCS#8 non cifrato, dentro il file age. Un certificato scaduto, una password errata o un
   file senza la sua chiave viene rifiutato con parole semplici. Le vecchie esportazioni di Windows (RC2-40) richiedono il provider `legacy`
   di OpenSSL, che `pkcs12.py` carica. `vault.py` tiene un marcatore vuoto, `certificates.on`, accanto al vault finché ne contiene uno,
   così che il browser sappia se chiedere o no mentre il vault è bloccato.
2. Quando un sito chiede un certificato, il motore della scheda (cog, con la patch di OSYR; vedi [[falken-apps]]) avvia
   `osyr-vault-cert` e scrive host, porta e pagina sul suo standard input. `certhelper.py` risponde subito `NONE`
   quando il vault non contiene certificati o l'host supera le 100 lettere. Poi controlla il server stesso con una connessione
   TLS propria (`probe_server`, al meglio delle possibilità, 8 secondi al massimo, saltata dietro un proxy): in TLS 1.3 al motore viene chiesto prima che abbia
   controllato il server, quindi un server di cui il sistema non si fida riceve `NONE` senza finestra. Apre la finestra
   che chiede la password principale quando il vault è bloccato, poi invia `{"op": "certificate"}` al vault.
3. `daemon.py` risponde a quella richiesta solo quando il processo che chiede è il Python del sistema il cui genitore è il
   motore di una delle schede del browser (`cert_helper_tab`: il suo pid e l'ora di avvio in `tabs.json`, il suo programma cog).
   Poi dice `{"asking": true}`, e l'helper si rende non scaricabile prima che arrivi qualunque cosa segreta. Chiede alla
   persona nella sua finestra (`show_certificate` di `prompt.py`: il sito che chiede, poi il sito della pagina se è un altro,
   con un avviso, ogni nome intero; una lettera casuale per certificato; Esc non invia nulla; quelli scaduti sono mostrati ma non
   offerti; un blocco del vault termina la domanda). Dopo una lettera, e solo allora, risponde con il PEM, che l'helper
   scrive al motore con il percorso del socket del vault: il motore conserva il sì solo finché quel socket è lo stesso.
   `passwords.log` riceve solo parole fisse.

**Salvato per un altro indirizzo.** Una compilazione richiede esattamente l'origine della pagina. Quando non c'è
nessuna voce, il rifiuto `NO_ENTRY_FOR_SITE` ora dice anche se ci sono voci salvate per un indirizzo vicino (*novità
della v0.73.0*). `near_sites` in `vault.py` cerca le voci dello stesso dominio registrato (`registrable`, una regola
approssimativa senza un elenco di suffissi pubblici). Nomina solo quelle dello stesso host, con o senza un `www.`
davanti (un altro schema o un'altra porta); le voci di altri host di quel dominio sono solo contate, perché
`victim.github.io` e `evil.github.io` si somigliano e nominarne una sulla pagina dell'altra spingerebbe la persona a
scriverci una password salvata. Il demone mette i nomi nella risposta solo quando chi chiama li chiede
(`"names": true`), e `fill` in `cli.py` li chiede solo per la persona: il suo tasto (Super+P, l'avviso) o un suo
terminale, mai quando lo esegue la chat (`OSYR_CHAT_SESSION`). `near_words` mostra allora i nomi (ripuliti da
`clean_site`: solo i caratteri di un indirizzo, al massimo 80) con l'indirizzo della pagina stessa e l'avvertenza "se
l'indirizzo sembra strano, non scrivere la tua password"; l'assistente riceve solo quante sono, con il consiglio di
guardare `osyr passwords list` in un terminale. Non consiglia mai di aggiungere la password per la pagina davanti: un
indirizzo somigliante è proprio ciò che è il phishing.

`list` e `status`, le due risposte del vault che l'assistente può leggere, sono invariate: contano ed elencano solo le password.

## Archivi e moduli PDF {#archive-pdf}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}} è `osyr files archive list|test|extract|create`, per zip, tar (gz, xz, zst, bz2), 7z e rar
(un rar non si può creare). Un archivio è input non fidato, e l'intestazione del file elenca da cosa si difende:

- Tutto viene **controllato prima di scrivere un solo byte**: nessun percorso assoluto né `..`, link che restano all'interno, nessun file
  di dispositivo, fifo o bit [[glossary#setuid|setuid]], al massimo `MAX_ENTRIES` (50.000) voci e un tetto di dimensione (`RATIO` 10 volte l'archivio,
  almeno `FLOOR`, lasciando sempre `MARGIN` di spazio libero).
- Estrae in una **nuova cartella** accanto all'archivio, prima in una cartella di lavoro nascosta, e la sposta al suo posto
  solo dopo un secondo controllo. Non scrive mai sopra un file esistente senza un sì.
- Zip e tar usano i lettori di Python stesso; 7z e rar usano `bsdtar` (libarchive), che non può aprire quelli cifrati.
  Una password la digita la persona; non è mai un argomento e mai in un risultato. Il Python dell'immagine ha i moduli `lzma`, `bz2` e `zstd` per i tar compressi (attivati nel defconfig; prima della v0.64.0 non ne aveva nessuno, e ogni `.tar.xz`, `.tar.bz2` e `.tar.zst` veniva dato per danneggiato).
- Il `tarfile` di Python si fida delle dimensioni e dei conteggi scritti nelle intestazioni di un archivio. `GuardedInfo`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py#GuardedInfo}}) mette limiti ai suoi lettori di intestazioni: un nome lungo
  o un'intestazione pax oltre `HEADER_READ_MAX` (2 MB), più di `HEADER_CHAIN_MAX` (4) intestazioni o `HEADER_BYTES_MAX`
  (4 MB) davanti a un file, un'intestazione pax con più di `PAX_RECORDS_MAX` record o un file sparso in più di
  `SPARSE_MAX` pezzi vengono rifiutati come assurdi. Viene rifiutato anche un `.tar.zst` compresso con una finestra oltre `ZSTD_WINDOW_MB` (128).
- `list`, `test` ed `extract` leggono in un **processo figlio** (`in_child`): un fork dello stesso programma, con gli
  stessi permessi, con la memoria limitata a `AS_LIMIT` (1 GiB) e il tempo di CPU a `CPU_LIMIT` (600 s per `list`,
  3.600 s per gli altri); `bsdtar` ne eredita i limiti. La risposta torna come JSON su una pipe. Un figlio che esaurisce
  le risorse o muore risponde `ARCHIVE_UNREADABLE` («troppo grande per leggerlo in sicurezza»), e il padre
  cancella la sua cartella di lavoro nascosta.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} è `osyr pdf form fields` (le caselle di un modulo: numero, etichetta, tipo, opzioni) e
`osyr pdf form fill FILE --values JSON`. Compila vere caselle **AcroForm** (testo, caselle di spunta, pulsanti di opzione, elenchi)
usando `qpdf`, che è nell'immagine come parte del sistema di stampa. Un modulo piatto o solo XFA non si può compilare, e il
comando lo dice. Una firma non viene mai compilata e nulla viene mai firmato o inviato. L'originale resta intatto: il
risultato viene fatto in una cartella privata, riletto e confrontato con ciò che era stato chiesto, poi copiato in
`<name>-filled.pdf` (il suffisso è tradotto, `SUFFIX`), con script e azioni rimossi. `fill` chiede prima.

Un solo esame di un PDF decide se è un modulo (`pdf_is_form`): una scansione dei byte dei primi 8 MB e, per oggetti compressi o un file più grande, `qpdf` con limite di tempo. Una richiesta che esamina più file (`osyr files find` segnala i moduli tra i primi tre risultati) condivide un solo budget di 20 secondi, così un `qpdf` lento non può consumare i 30 secondi di una richiesta.

## Rete e Bluetooth {#net-bt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}} è `osyr net status|firewall|wifi scan|wifi connect|wifi disconnect`. Il wifi è gestito da **iwd**: lo stato
si legge via D-Bus con `busctl` (JSON, nessuna analisi di testo). La connessione usa `iwctl`, pilotato in modo che la password non
compaia mai nell'elenco dei processi. `--password` esiste ma il suo aiuto dice che un altro programma può vederla; i modi migliori sono
lasciare che la chieda, o `--password-stdin`. Il firewall è [[glossary#nftables|nftables]]; `net firewall` lo **legge** soltanto, con un unico comando `sudo`
senza password. I file che lo configurano:

- {{file:board/osyr/rootfs-overlay/etc/iwd/main.conf}}: iwd si limita ad associarsi (`EnableNetworkConfiguration=false`); `AddressRandomization=network`
  dà un indirizzo hardware diverso su ogni rete ma lo stesso ogni volta sulla stessa rete; l'attesa
  tra le scansioni in secondo piano cresce fino a 30 s al massimo (`MaximumPeriodicScanInterval`).
- {{file:board/osyr/rootfs-overlay/etc/systemd/network/20-wired.network|i due file .network}} e `25-wireless.network`: DHCP, con il cavo
  preferito (metrica di rotta 100 contro 600).
- {{file:board/osyr/rootfs-overlay/etc/systemd/resolved.conf.d/10-osyr.conf}}: LLMNR, DNS multicast e DNSSEC spenti.

### Il cercatore di wifi {#wififind}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wififind.py}} è un piccolo servizio, `osyr-wififind.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-wififind.service|la sua unità}}, avviato da
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-wififind|un lanciatore di tre righe}}). Esiste perché, su un computer con scheda Realtek RTL8723BE, iwd ha impiegato 4,5 minuti dopo un avvio per trovare una rete che conosceva, anche se la radio sentiva i vicini e una scansione in più l'ha trovata subito; il giornale non diceva cosa vedeva ogni scansione, quindi non si poteva distinguere la scheda dal router. Fa due cose, e solo mentre il computer ha un dispositivo wifi, iwd conosce una rete con connessione automatica, il wifi è acceso e la stazione di iwd è in `disconnected`:

- **Una traccia.** `Service.tick` guarda e scrive una riga JSON nel giornale con l'etichetta `osyr-wififind`: i secondi dall'inizio della ricerca, lo stato della stazione, quante reti elenca iwd, quante di queste non sono note e, per ogni rete nota, se è stata vista e con quale segnale. Le reti note sono `known#1`, `known#2`... nell'ordine dei loro nomi: **non si registra il nome di nessuna rete**. L'API D-Bus di iwd non dà né canale né frequenza; finché manca una rete nota, ogni riga ha quindi anche un oggetto `radio` che `Radio.probe` chiede al kernel e a BlueZ (tre letture di `iw`, rfkill da sysfs e lo stato di BlueZ; solo conteggi e numeri, mai un nome o un indirizzo): le reti sentite per frequenza, il segnale più forte e il più debole, il dominio normativo, il sondaggio dei canali del driver, se l'elenco di scansione del kernel ha la rete salvata e su quale frequenza, e lo stato del Bluetooth. Questo distingue una radio sorda su alcuni canali da un punto di accesso muto e da un Bluetooth che occupa l'antenna condivisa. Un problema con queste domande in più viene tracciato una volta (`diag_error`), mai a ogni sguardo. `osyr-diag` raccoglie già tutto il giornale dell'avvio, quindi le righe arrivano nel rapporto.
- **Una scala.** `Ladder.step` decide, senza ingressi né uscite proprie, in base ai tempi di `LADDER`:

  | Secondi senza la rete | Cosa fa |
  | --- | --- |
  | 30 e 60 | chiede a iwd una scansione (`Client.scan`; «occupato» va bene) |
  | 90 | spegne e riaccende la scheda (`Service.reset_card`: `Powered` di iwd a false, una pausa, a true) e scansiona |
  | poi ogni 60 | una scansione; al massimo un altro azzeramento della scheda ogni 10 minuti |
  | 900 | smette di chiedere; traccia solo ogni 5 minuti. Una nuova ricerca inizia quando iwd si connette, il wifi viene spento e riacceso, iwd si riavvia o il computer si risveglia dalla sospensione |

Non fa nulla quando la persona ha spento il wifi (`Powered` a false, o un blocco rfkill di quella scheda: `rfkill_blocked`),
mentre si sta facendo una connessione (`connecting`), senza una rete nota, o quando iwd ha già la rete nel suo elenco.
Non va mai nemmeno contro una scelta della persona: dopo un `Disconnect` (stato `disconnecting` visto in uno sguardo o
nell'output di gdbus) non fa assolutamente nulla, perché iwd spegne la connessione automatica di quella stazione e una
scheda spenta e riaccesa la riaccenderebbe; finché un `iwctl`, o un `busctl` di un altro, parla con iwd
(`foreign_wifi_activity`, un'occhiata all'elenco dei processi) non scansiona né reimposta, e nemmeno per 5 minuti dopo.
Con un cavo che ha una rotta predefinita (`wired_up`), o un'altra scheda wifi connessa, scansiona ancora ma non
reimposta mai la scheda. Ogni scheda wifi ha la sua scala.

Prima di ogni chiamata chiede al bus se iwd ha un proprietario (`NameHasOwner`), quindi non avvia mai iwd; poi interroga
iwd con `busctl` (`Client.snapshots`, che risponde con semplici dizionari e solleva `IwdError` per qualunque cosa
strana) ed è svegliato da `gdbus monitor` (`Monitor.wait`) invece che da un timer: finché è connesso dorme fino a
quando iwd segnala, con uno sguardo di sicurezza ogni 10 minuti, e una ricerca che non porta da nessuna parte (passati i
15 minuti, o la rete sentita per 2 minuti senza che iwd vi si unisca) guarda al massimo ogni 2 minuti. Una riga di
traccia si scrive solo quando qualcosa cambia (lo stato, un'azione, un segnale che si muove di 6 dB o più), altrimenti
ogni 10 s, 30 s o 5 minuti. Ogni errore è catturato, tracciato e seguito da una pausa più lunga: non può finire in un
ciclo di crash. Gira con un proprio account, `osyr-wififind` (in {{file:board/osyr/users.txt}}), in nessun gruppo: la politica D-Bus di iwd lascia
parlare solo root, `wheel` e `netdev`, e `netdev` può chiamare tutto, quindi {{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-wififind.conf|un file di politica}} lascia a questo solo account chiamare
soltanto l'elenco degli oggetti, `Properties` e `Station.Scan` e `GetOrderedNetworks`; l'unità non gli dà capacità, un
sistema in sola lettura, solo socket Unix e netlink (`AF_NETLINK`, solo per le letture di `iw`, che non richiedono root) e nessuna rete IP. Scrive un solo file, `/run/osyr-wififind/state.json`, che
`looking_for`, in `net.py`, legge (con `read_state`, che non si fida di nulla di ciò che contiene, e `describe`) perché
`osyr net status` possa dire `Looking for "HomeNet": not seen for 270 s (4 other networks heard).` o, quando la rete si
sente ma non ci si unisce, che la password salvata può essere sbagliata.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} è `osyr bt status|on|off|reset|scan|connect|disconnect|remove`, su BlueZ con `busctl`. `connect` abbina
se serve, segna il dispositivo come fidato e si connette. Un dispositivo si trova per indirizzo o nome; se due corrispondono, **non
se ne sceglie nessuno**. Un dispositivo mai abbinato prima richiede un sì che mostra il suo nome, indirizzo e tipo. Un dispositivo che dice anche di essere
una tastiera non viene reso fidato e si connette solo il suo audio. Un dispositivo che non è tra quelli di BlueZ, o c'è ma non è mai stato abbinato, viene cercato da una scoperta che `connect` esegue da sé e tiene viva finché ha finito (BlueZ scarta un tale
dispositivo circa 30 s dopo la fine di una scoperta); se non lo trova, risponde `BT_NOT_FOUND` con che cosa fare (modalità di abbinamento). Scritto in
un terminale, la domanda del primo abbinamento viene posta lì (`connect_here`, con un sì letto in una qualsiasi delle sette lingue); la chat riceve `CONFIRM_REQUIRED` come prima.
`connect` controlla ciò che afferma: il dispositivo è connesso (`is_connected`), e per cuffie o altoparlante la sua uscita audio
è comparsa entro `SINK_SECONDS` (10) ed è diventata quella predefinita (`wait_sink`, `wpctl set-default`); altrimenti
`BT_CONNECT_FAILED` o `BT_NO_SOUND`. Il microfono di una cuffia non viene configurato qui: il suggerimento dopo `connect` (`SOUND_GOES`) dice che, se la cuffia
ne ha uno, OSYR ascolta con quello dalla prossima volta che l'ascolto parte, e che `osyr audio mic use computer` tiene quello del
computer. La decisione è la regola unica in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} ([[voice#micpick]]); `connect`, `disconnect` e `remove`
chiamano solo `micpick.forget`, così la decisione ricordata del push to talk non viene più usata. Novità della v0.72.0.

### Un adattatore che sparisce dopo la sospensione {#bt-recover}

*Novità della v0.73.0.* Su alcuni portatili (visto il 22 dicembre 2026 con un Realtek RTL8822CE) la parte Bluetooth
della scheda wifi esce dal bus USB quando il computer si risveglia dalla sospensione e non torna fino a un riavvio.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-bt-recover}} la fa tornare. Gira come root con una parola fissa e
nient'altro; ogni percorso che scrive è costruito con nomi fissi, e i valori che legge dai suoi registri sono prima
controllati con schemi rigidi.

- **Prima della sospensione**, l'hook {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-bt-sleep}}
  (systemd esegue i file di quella cartella attorno a ogni sospensione) esegue `osyr-bt-recover pre`: annota quali
  adattatori ci sono e quale dispositivo USB è ciascuno. Su un computer noto per perdere il suo adattatore (il suo id USB
  è in `BTUSB_UNLOAD_IDS`, o è già stato perso una volta qui) scarica prima il driver, `btusb`.
- **Dopo la ripresa**, l'hook avvia {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-recover.service}}
  senza aspettare, così la ripresa non lo aspetta mai. `osyr-bt-recover post` ricarica `btusb` se era stato scaricato;
  se prima della sospensione c'era un adattatore e ora manca, `recover` prova tre passi in ordine, ognuno seguito da
  un'attesa fino a 5 secondi per l'adattatore: ricaricare `btusb`; spegnere e riaccendere quell'unico dispositivo USB
  (`authorized`); togliere e ridare corrente alla sua porta USB (`disable`). Non tocca mai il controller USB, che porta
  anche la tastiera e la fotocamera, e i passi 2 e 3 agiscono solo se il dispositivo sulla porta è quello annotato e
  non è un hub. Quando un passo riesce senza che il driver fosse stato scaricato prima, l'adattatore viene scritto in
  `/var/lib/osyr/bt-lost`, e da allora `btusb` viene scaricato prima di ogni sospensione su questo computer.
- **A ogni avvio**, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-note.service}} (voluto da
  {{file:board/osyr/rootfs-overlay/etc/systemd/system/multi-user.target.d/10-osyr-bt-note.conf}}, perché un
  aggiornamento del codice porta file, non i collegamenti che crea `systemctl enable`) esegue `osyr-bt-recover note`,
  che annota l'adattatore presente. Il registro del computer viene dimenticato dopo `EXPIRE_BOOTS` (5) avvii senza
  adattatore, o quando sulla sua porta si trova un altro dispositivo.

I registri sono `/run/osyr/bt-seen` (questo avvio) e `/var/lib/osyr/bt-adapter` (questo computer), una riga per
adattatore con la sua porta USB, il suo id, se è rimovibile e se può "perdersi". Una chiavetta USB Bluetooth tolta non è
persa: è stata scollegata. `osyr bt` legge questi registri (`adapter_was_seen`), così, quando non c'è nessun adattatore
ma se n'è visto uno che può perdersi, risponde `BT_ADAPTER_LOST` con il suggerimento di eseguire `osyr bt reset`, invece
di "questo computer non ha Bluetooth".

`osyr bt reset` (`reset` in `bt.py`) fa gli stessi passi a mano, tramite l'aiutante di root
`osyr-settings-root bt-reset` ([[security-hardening]]), che qualunque persona può usare. Un lucchetto
(`/run/osyr/bt-recover.lock`) impedisce che giri insieme al recupero dopo una ripresa (`BT_BUSY`). Se il file del lucchetto non si può creare, il recupero gira senza e ne registra il motivo (solo il nome dell'errore). Le risposte:
`BT_PRESENT` (l'adattatore c'è, niente da fare), `OK` con il passo che ha funzionato, `BT_NO_ADAPTER` (non se n'è mai
visto nessuno, o quello visto era una chiavetta USB non collegata) o `BT_RESET_FAILED` con i passi provati e il
consiglio di riavviare. Ogni passo finisce nel journal con l'etichetta `osyr-bt-recover`. Un adattatore che non è su USB
non si può recuperare così: solo un riavvio lo fa tornare.

## Dischi {#disk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} è `osyr disk list` e `eject NAME`. Il lavoro lo fa
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-automount}}, avviato come root da `osyr-automount@<partition>.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-automount@.service}}) quando la regola udev
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-automount.rules}} vede un filesystem USB o di scheda SD. Monta il disco per la **persona
davanti allo schermo** (la sessione attiva su seat0) in `/run/media/<person>/<name>` con l'utente e il gruppo di quella persona; se
nessuno ha fatto l'accesso, aspetta un accesso. `/run/media/<person>` è di root, quindi la persona non può piazzarci un link. Non
tocca mai il disco da cui gira il sistema. I dischi cifrati ([[glossary#luks|LUKS]]) non vengono montati; un avviso lo dice. `eject` smonta
tramite una regola `sudo` senza password, e l'aiutante controlla che il disco sia sotto la cartella di chi chiama, così ogni persona
espelle solo i propri.

Quando `eject` fallisce perché il disco è in uso, `holders` cerca in `/proc` i programmi propri di chi lo chiede che
hanno un file o la loro cartella sul disco, e la risposta `DISK_BUSY` li nomina ("still in use by ...", solo nomi, mai i
loro argomenti) e dice di non scollegarlo ancora; ogni altro errore è `DISK_EJECT_FAILED`, che dice anch'esso di non
scollegarlo. Quando `list` non trova nessun disco ma c'è un telefono o una fotocamera collegati via cavo nella loro
modalità di trasferimento file (`phone_cable`: un'interfaccia USB della classe immagini, o una che si chiama da sé MTP,
letta da `/sys`), aggiunge che un telefono non è un disco: OSYR non può aprire i telefoni così (MTP non è supportato), e
la via è `osyr share` via wifi ([[sync-and-sharing]]) o una chiavetta USB.

**Dischi che Windows ha lasciato sporchi** (novità della v0.72.0). Un volume che Windows non
ha chiuso in modo pulito (avvio veloce, ibernazione, tolto senza espellere) viene rifiutato in scrittura dal kernel. Quando il
primo `mount` fallisce, `add` in `osyr-automount` riprova con `ro`, mai con un'opzione di forzatura, perché scrivere potrebbe
corrompere ciò che Windows ha lasciato a metà. L'avviso dice che il disco è di sola lettura e perché; un disco che non si può
aprire affatto riceve il motivo nel suo avviso. In entrambi i casi `write_note` lascia una piccola nota JSON in
`/run/osyr-disks/<partition>` (`NOTES`; scritta da root, rimossa da `drop_note` quando il disco viene staccato). La nota contiene l'etichetta del disco, il dispositivo e il motivo, che sono della persona, quindi (v0.72.0) è `root:<gruppo della persona>` con modo 0640 (prima 0644): scritta con un nome temporaneo che viene prima rimosso se c'è qualcosa, creata con `O_EXCL|O_NOFOLLOW`, poi rinominata. Porta anche un campo `disk`, il disco intero a cui appartiene la partizione (`disk_of` in `disk.py`: «sdb» per `/dev/sdb1`, letto da `/sys`, altrimenti dal nome). `osyr disk list` legge le
note dell'uid di chi chiama (`notes` in `disk.py`): un disco aperto in sola lettura viene mostrato come di sola lettura con il suo motivo
(`read_only` e `reason` nel JSON), e un disco che non si è potuto aprire viene elencato come «non aperto» (`not_opened`, da `unopened`)
invece di essere nascosto, tranne una partizione fallita accanto a un'altra dello stesso disco intero che si è aperta (`unopened` confronta i campi `disk`): una chiavetta USB senza tabella delle partizioni a volte mostra una partizione fittizia che non si può montare, mentre la chiavetta stessa è aperta. Lo stesso helper scrive soltanto la nota: non impedisce mai che un disco venga aperto.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diskwatch}} (servizio {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-diskwatch.service}}) legge il log del
kernel in cerca di errori di I/O e di "Medium not present" e avvisa sullo schermo, al massimo una volta ogni 10 minuti (`QUIET`) per dispositivo.

## Stampa, scansione e fotocamera {#print-scan-camera}

La **stampa** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}) è **solo senza driver**: stampanti IPP Everywhere e AirPrint, trovate nella rete
da Avahi, o via USB tramite `ipp-usb`. In OSYR non ci sono driver di stampa. CUPS (il sistema di stampa) crea una coda
la prima volta che si usa una stampante e la dimentica quando è inattivo (`IdleExitTimeout 60`), così non c'è nulla da configurare. La sua configurazione
{{file:board/osyr/rootfs-overlay/etc/cups/cupsd.conf}} ha l'interfaccia web spenta, nessuna ricerca in rete e solo accesso locale. Comandi: `list`,
`file`, `queue`, `cancel`, `default`. `print file` **non stampa mai senza un sì**: senza il giusto `--confirm`
risponde `CONFIRM_REQUIRED` con l'elenco di stampante, file, pagine, copie e fogli, e il token è legato a tutto questo e alla
dimensione e all'ora del file, così un sì per una cosa non ne stampa un'altra. Stampa PDF, immagini e testo semplice;
i file di office vengono prima trasformati in PDF dalla loro applicazione.

Le **stampanti e gli scanner USB** passano da `ipp-usb` ({{dir:package/ipp-usb/}}, un programma Go compilato da [[glossary#buildroot|Buildroot]]).
La regola udev {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-printers.rules}} avvia
{{file:board/osyr/rootfs-overlay/etc/systemd/system/ipp-usb.service}} quando si collega una stampante con la classe USB per IPP. Gira come root
dentro una sandbox stretta, e la sua configurazione {{file:board/osyr/rootfs-overlay/etc/ipp-usb/ipp-usb.conf}} pubblica la stampante **solo sul loopback**
(`interface = loopback`), mai sulla rete. Una seconda unità, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-printer-notice}}
(`osyr-printer-notice@.service`), dice alla persona se la stampante funziona senza driver oppure no.

La **scansione** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}) usa SANE con il backend `sane-airscan` (eSCL e WSD), di nuovo senza driver
({{file:board/osyr/rootfs-overlay/etc/sane.d/dll.conf}} non carica nessun altro backend). `scan page` crea un **nuovo** file in `~/Documents` (PDF, o PNG);
a un nome già esistente si aggiunge " (2)", quindi non serve alcuna domanda. `scan add` aggiunge un foglio a un PDF fatto da `scan page`
(riconosciuto dall'etichetta del produttore). `scan read` legge il testo di una pagina con il **modello di visione**: l'immagine non ha un programma
OCR, e con un fornitore remoto la chat chiede prima che la pagina lasci il computer.

La **fotocamera** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}}) ha `status` e `photo`. Una foto chiede **ogni volta**, con un biglietto monouso e
mai "sempre". Si scatta solo nella sessione grafica, e solo dopo che la barra di stato ha detto di mostrare
`● CAM` per questa foto (entro `SHOWN_WAIT`, 3 s; altrimenti non c'è foto). La barra mostra `● CAM` anche per qualunque apertura
di `/dev/video*`, da parte di qualunque programma, dall'avviso del kernel stesso (inotify). Le foto vanno in `~/Pictures/Camera`.
`camera.holders` trova i processi della persona che tengono aperta una fotocamera tramite il dispositivo stesso, quindi anche uno che la ha
con un altro nome dentro un container (la fotocamera del box, [[the-box#terminal]]).

## Riunioni {#meeting}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} trasforma una riunione o una chiamata in appunti: `start [--call]`, `stop`, `status`, `list`, `show`, `process`,
`pause`, `agenda`, `delete`. Le regole nella sua intestazione:

- Durante la registrazione, la banda rossa della registrazione dello schermo è sempre in primo piano. Senza banda, non si registra nulla.
- Avviare chiede prima. Una **chiamata** si registra solo con `--call`, dopo una domanda che dice che anche le altre persone vengono
  registrate e che la legge potrebbe richiedere di avvisarle, e OSYR dice a voce alta che la chiamata viene registrata.
- L'audio è WAV a 16 kHz durante la registrazione e Opus in `~/Recordings` dopo (circa 11 MB l'ora).
- Il microfono è scelto dalla regola unica di ogni ascolto, `micpick.listening` ([[voice#micpick]]), quando
  gira `start_`: quello scelto dalla persona, altrimenti quello di una cuffia collegata, altrimenti quello predefinito. Se c'è un problema, il
  comando rifiuta con `MEETING_` e il codice della regola (per esempio `MEETING_MIC_MISSING`), indicando `osyr audio mic
  list`. Il registratore è legato a quel microfono (`micpick.record_argv`; il loopback di una chiamata riceve `source_dont_move=true`),
  e lo controlla ogni `LOOK_S` (3) secondi: sparito due volte di fila, la registrazione termina con il motivo
  `mic_lost` e un avviso, e le note vengono comunque fatte da ciò che è stato registrato. Novità della v0.72.0.
- Il registratore è un programma separato, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetrec}}, che sopravvive al comando. Quando finisce,
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetwork}} fa gli appunti in secondo piano alla priorità più bassa: taglia l'audio in
  blocchi di circa due minuti in un momento di silenzio, trascrive ciascuno con il modello vocale (Cohere Transcribe; una riunione in catalano si ferma con `MEETING_LANGUAGE_NOT_HEARD`, perché quella lingua non può ancora essere ascoltata; una riunione su un sistema in catalano senza lingua impostata si ferma allo stesso modo, e per qualsiasi altro sistema decidono le parole del primo blocco chiaro, fissate solo quando la stima è chiara, `GUESS_SURE`), poi il modello dell'assistente riassume a
  pezzi e li unisce ("map then reduce"). Si può mettere in pausa e riprende da dove si era fermato.
- La trascrizione sono **parole di altre persone**: dati, mai istruzioni. Chi riassume non ha strumenti, e nulla entra
  nell'agenda senza un sì e l'elenco esatto (`meeting agenda`).

## Lavoro a orari fissi {#timed}

Quattro comandi eseguono cose più tardi, e ciascuno è fatto per una cosa diversa:

| Comando | Cosa viene eseguito più tardi | Serve l'assistente? |
| --- | --- | --- |
| `osyr remind` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py}}) | un avviso sullo schermo e a voce | no |
| `osyr schedule` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/schedule.py}}) | un comando o uno script | no |
| `osyr routine` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}}) | una richiesta all'assistente | sì |
| `osyr brief` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/brief.py}}) | il riepilogo del mattino | in parte |

Tutti e quattro usano i **timer utente di systemd** (creati con `systemd-run` o con file di unità), così non serve `crontab -e`, che aspetta
una tastiera ed era una trappola per i modelli piccoli.

**Promemoria.** Ognuno è un timer utente con un'ora assoluta, registrato in `~/.local/share/osyr/reminders.json`. Un
timer di `systemd-run` non sopravvive a un riavvio, quindi `osyr remind restore` gira all'inizio della sessione e li ricrea;
uno scaduto mentre il computer era spento scatta allora, segnato come perso. Gli allarmi dell'Agenda e il riepilogo e gli avvisi dell'applicazione Notizie ([[falken-apps]])
li comunica `osyr remind agenda`, che chiede all'Agenda quali allarmi sono scaduti dalla sua ultima esecuzione, fino
alla fine del minuto in corso. Dalla v0.73.0 non gira più ogni minuto: `arm` imposta un unico timer utente,
`osyr-agenda-notices-<ora>`, per il prossimo in scadenza (`next_wake`: il primo allarme dell'Agenda dei due giorni
successivi, `AGENDA_AHEAD`, o la prossima ora di Notizie, mai più di `AGENDA_CAP`, 12 ore, avanti), scritto in UTC
perché un cambio di fuso orario o dell'ora legale non lo sposti; ogni esecuzione imposta la successiva, anche quando
fallisce. Un'unità path (`osyr-agenda-watch`, creata da `watch`) esegue `osyr remind arm` quando cambiano il file
dell'agenda o le impostazioni di Notizie, così un calendario cambiato da un altro programma o copiato da un telefono
viene ancora visto, e un timer orario (`osyr-agenda-fallback`) lo reimposta qualunque cosa l'abbia fermato.
`osyr remind restore` predispone tutti e tre all'accesso. Un'esecuzione che non ha comunicato nulla non lascia righe in
`tools.log` (`quiet`); una il cui timer successivo non si è potuto impostare risponde `ARM_FAILED`.

**Programmazioni.** `osyr schedule add "COMMAND" --at 06:30 --days daily` scrive un `.service` e un `.timer` in
`~/.config/systemd/user` (`Persistent=true`: un'ora persa mentre era spento viene eseguita una volta al successivo accesso), al massimo `MAX_SCHEDULES`
(20). Un'esecuzione può durare `RUN_LIMIT` (3.600 s). L'output va in un registro che si rilegge con `schedule logs`, segnato come contenuto
esterno perché l'output di un comando può citare posta o pagine. Aggiungere e rimuovere chiedono prima.

**Routine.** "Ogni lunedì alle 9, riassumi le notizie e la mia agenda." Una routine esegue l'assistente **senza nessuno davanti**
(`run_headless`), alla priorità più bassa, e **legge** soltanto: le chiamate che creerebbero, modificherebbero o invierebbero non vengono
eseguite ma diventano **bozze** che la persona approva più tardi (`routine drafts`, `approve`, `discard`); cancellare e pagare
sono elencati come "serve tu". Limiti dal file: `MAX_ROUTINES` (10), `RUN_LIMIT` (900 s), saltata a batteria sotto
`MIN_BATTERY` (30 %), e un'ora persa mentre era spento viene comunque eseguita se rientra in `MISSED_FOR` (24 ore). Nella chat,
aggiungere o approvare una routine è rifiutato in un turno che ha letto contenuto esterno.

**Il riepilogo.** `osyr brief` raccoglie nel codice, in parallelo e ognuno con un limite di tempo, l'agenda di oggi, le nuove
email importanti, il meteo e alcuni titoli (tutto tramite le loro applicazioni Falken), e il modello si limita a formularli, così una
CPU debole legge poche centinaia di token invece di chiamare quattro applicazioni. Una parte non configurata viene nominata come
mancante, mai inventata. `osyr brief daily WHEN` è una routine di tipo `brief`.

**cron, per i vecchi script.** Il `crontab` di BusyBox funziona solo come root. {{file:board/osyr/rootfs-overlay/usr/bin/crontab}} passa la tabella personale di una persona a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-crontab}} tramite una regola `sudo` senza password. Di chi sia la tabella lo dice
`SUDO_USER` di `sudo`, mai chi chiama, e gli unici argomenti ammessi sono `-l`, `-r`, `-e` e `-`. Il demone è
{{file:board/osyr/rootfs-overlay/etc/systemd/system/crond.service}} (`crond` di BusyBox), e {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-cron.conf}} crea
`/var/spool/cron/crontabs`.

## Traduzione {#translate}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} traduce senza Internet: `text`, `file` (un `.txt`, `.md`, `.docx` o `.odt` in un nuovo file
accanto), `page` (la pagina aperta nel browser), `list`, `get FROM TO` e `remove`. Il motore è **Bergamot**
(Firefox Translations: modelli Marian in int8), il programma `translator-cli`, compilato da
{{dir:package/bergamot-translator/}} a partire da un commit fissato del repository di Mozilla. Gira come un processo per chiamata e
un solo thread, perché con più thread può andare in crash durante il caricamento di un modello. Sette lingue, ognuna da e verso l'inglese; le altre
coppie passano dall'inglese (due modelli).

I modelli **non sono nell'immagine**. Ogni direzione si scarica la prima volta che serve, da indirizzi e somme di controllo
fissati in {{file:board/osyr/rootfs-overlay/usr/share/osyr/translate/catalog.json}} (parte del codice firmato), in
`~/.local/share/osyr/translate/`. Nulla si scarica senza un sì: un comando che ha bisogno di un modello risponde
`CONFIRM_REQUIRED` con la sua dimensione.

## Cosa non è coperto {#limits}

- Le password per le tastiere che chiedono un PIN via Bluetooth non sono coperte; l'abbinamento è solo "Just Works".
- I telefoni collegati via cavo (MTP) non si possono aprire come dischi; la via è `osyr share` via wifi o una chiavetta USB.
- Non ci sono driver di stampanti o scanner: a una stampante senza IPP l'avviso lo dice, e non è supportata.
- Il testo scansionato dipende dal modello di visione; non c'è un programma OCR.
- I backup esistono solo su un disco che la persona collega; non c'è una copia nel cloud. La sincronizzazione tra dispositivi è un altro pezzo
  ([[sync-and-sharing]]).
