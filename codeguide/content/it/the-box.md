---
id: the-box
title: Il box: i programmi che non sono in OSYR
short: Il box
summary: Perché il sistema non ha un gestore di pacchetti, come osyr box tiene un container Debian per persona per tutto il resto, e come osyr app apre i programmi e ci scrive dentro.
commit: 2258e470
---

## Perché esiste questo pezzo {#why}

Il sistema di OSYR viene **sostituito per intero** da un aggiornamento ([[updates]]): i file del sistema in esecuzione sono
un'immagine, non qualcosa che una persona modifica un pacchetto alla volta. Per questo OSYR non ha un gestore di pacchetti (niente `apt`, niente `dnf`). [[glossary#buildroot|Buildroot]], lo
strumento che costruisce l'immagine ([[build-and-image]]), non produce affatto pacchetti binari.

Le persone però vogliono altri programmi: un lettore video, uno strumento di disegno, un modulo Python per uno script. La risposta di OSYR è
**il box**: un container con dentro Debian stable, dove i programmi si installano con il gestore di pacchetti di Debian.
Un **container** è un insieme di processi che vedono la propria copia dei file del sistema condividendo il kernel
del computer. Il programma che lo esegue è **podman**, che lavora come la persona, senza root.

C'è un box per persona. Viene creato la prima volta che si installa qualcosa. Vive nella cartella della persona
(`~/.local/share/containers`), quindi un aggiornamento del sistema non lo tocca. `box.py` non fa nulla riguardo alla cifratura:
su un disco installato il box sta semplicemente dentro la cartella personale cifrata della persona ([[people-and-homes]]); sulla chiavetta USB,
la cui cartella personale non è cifrata, non lo è nemmeno il box.

:::why
Il box tiene pulito il sistema; non diffida dei programmi. Un programma nel box gira come la persona, vede i
file della persona, lo schermo e l'audio, e può leggere e modificare i documenti (lo dice l'intestazione del file stesso).
Ciò che *non* vede sono le cartelle che contengono chiavi e password e lo stato di OSYR, come mostra la sezione successiva.
:::

Tre file formano il pezzo:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}: il box vero e proprio, e `osyr box`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}}: `osyr app list|run|stop`, per aprire i programmi (anche quelli di OSYR).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}}: `osyr app type` e `osyr app key`, la tastiera di un programma aperto.

Tutti e tre sono comandi dell'unico programma `osyr` ([[osyr-cli]]) e rispondono con la stessa forma di risultato.

## Che cosa vede e che cosa non vede il box {#sees}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#make_container}} costruisce il box con un solo `podman create`.
Vi sono montati:

- la cartella personale della persona, nello stesso percorso (`-v $HOME:$HOME`);
- la cartella di runtime della sessione (`$XDG_RUNTIME_DIR`), che contiene lo schermo [[glossary#wayland|Wayland]], l'audio e il bus di sessione;
- `/etc/localtime`, in sola lettura; `/dev/dri` (grafica) se esiste; e la cartella dei socket X11 (`X11_DIR`,
  `/tmp/.X11-unix`) perché i programmi che parlano solo X11 possano raggiungere lo Xwayland della sessione.

**Nascosto** al box è l'elenco `HIDDEN` in `box.py`, che viene da `HIDDEN_DIRS` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}: `.ssh`, `.gnupg`, `.password-store`, i portachiavi,
le impostazioni, le conversazioni e i registri di OSYR, i dati di Falken, l'archivio del box stesso e le cartelle in cui l'altro browser trova programmi da eseguire o caricare (`BROWSER_CODE_DIRS`: `~/.mozilla/native-messaging-hosts` e le sue simili, [[the-box#other-browser]]). Ognuna è coperta da una cartella
vuota in memoria (`COVER`, un piccolo `tmpfs` montato con `notmpcopyup`, così ciò che sta sotto non viene copiato dentro). Lo stesso
si fa per due cartelle della cartella di runtime della sessione (`HIDDEN_RUNTIME`).

Due dettagli fanno tenere la copertura:

1. Ogni cartella nascosta viene **creata prima del box**, privata, così anche una cartella che compare dopo è coperta.
2. Ogni cartella *sopra* una nascosta (`~/.config` sopra `~/.config/osyr`) è montata su se stessa
   (`folders_above_hidden`), perché un punto di mount non si può rinominare. Senza questo, un programma potrebbe rinominare `~/.config`
   e creare un nuovo `.config/osyr` che l'assistente poi leggerebbe.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#check_folders}} rifiuta (`BOX_BAD_FOLDER`) quando una di queste
cartelle è un collegamento, un file o non è della persona: il motore metterebbe la copertura dove punta il collegamento e lascerebbe libero il
nome vero.

:::note
Il box riceve anche l'ambiente della sessione (`env_args`: `WAYLAND_DISPLAY`, `DISPLAY`, il server audio, la lingua),
così una finestra si apre sullo stesso desktop. Dentro è l'identità dell'utente (`--userns=keep-id`).
:::

### Il numero di struttura {#layout}

Ciò che il box nasconde può cambiare tra le versioni di OSYR. Il box porta un'etichetta, `osyr.box.layout`, e `box.py` ha
`LAYOUT` (ora 3: il layout 3 ha aggiunto le cartelle dell'altro browser). A un box già esistente non si può aggiungere un mount, quindi quando l'etichetta è inferiore a `LAYOUT`, il comando successivo
che usa il box lo rifà con {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#remake}},
conservandone i programmi (`ensure`). Un box a cui manca soltanto la cartella X11 non viene rifatto da solo: `osyr box status`
e `osyr app run` indicano `osyr box upgrade`, che lo rifà a mano.

Una scatola riceve il suo posto quando la memoria finisce nel momento in cui viene fatta (`--oom-score-adj=700`, [[login-and-session#memory]]). Il layout 3 è arrivato nella stessa versione, quindi una scatola più vecchia rifatta da sola riceve anche quel posto. Una scatola di layout 3 fatta senza di esso (solo da una compilazione tra i due cambiamenti) non viene mai rifatta in silenzio: `memory_place` legge il valore con `podman inspect`, e l'avvio della scatola e `osyr box status` dicono che `osyr box upgrade` la rifà.

## Rifare il box, in sicurezza {#remake}

`remake` è la parte accurata di `box.py`:

1. Guarda prima tutto ciò che può rifiutare (un vecchio box rimasto, `BOX_UPGRADE_LEFTOVER`; le cartelle; lo spazio
   libero, circa la dimensione del box più `MIN_FREE_MB`) così non si ferma nulla per un rifacimento che non può finire bene.
2. Ferma il box e lo salva come immagine (`podman commit`, nome `KEEP_IMAGE`).
3. Costruisce il nuovo box da quell'immagine con un altro nome (`NEW`, `osyr-box-new`) e lo avvia.
4. Solo allora i nomi cambiano: il vecchio box diventa `OLD`, il nuovo prende il nome, il vecchio viene eliminato.

Se qualcosa lo interrompe (un errore, Ctrl+C, il limite di tempo della chat), il vecchio box viene rimesso sotto il suo nome. Un comando che
muore senza avere la possibilità di farlo viene sistemato dal successivo
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#settle}} e `tidy`), così a nessuno viene detto "nessun box" mentre i
programmi stanno in un avanzo. Un file di blocco (`remake.lock`, `remake_lock`) consente un solo rifacimento alla volta; un altro comando
riceve `BOX_BUSY`. `osyr box upgrade` lo fa a mano.

## I comandi di `osyr box` {#box-commands}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#register}} li elenca:

| Comando | Che cosa fa |
| --- | --- |
| `osyr box status` | se il box esiste e gira, che cosa è installato, spazio libero |
| `osyr box install NAME...` | crea il box se serve, poi `apt-get install` dentro |
| `osyr box remove NAME...` | `apt-get remove --autoremove`; solo ciò che è stato installato con `install` |
| `osyr box search WORDS...` | `apt-cache search`, con librerie e pacchetti `-dev` in fondo |
| `osyr box list` | i programmi richiesti, e le applicazioni trovate nel box |
| `osyr box run COMMAND...` | esegue un comando nel box (limite di tempo predefinito 120 s, `--timeout`) |
| `osyr box update` | `apt-get upgrade` nel box; il suggerimento dice che non è l'aggiornamento di OSYR |
| `osyr box upgrade` | rifà un box più vecchio, conservandone i programmi |
| `osyr box convert FILE --to FORMAT` | converte un documento con LibreOffice (sezione successiva) |
| `osyr box reset` | elimina il box e i suoi programmi, mai i file della persona; chiede prima |

Alcuni dettagli utili:

- **I nomi sono argomenti, mai testo di shell.** Il nome di un programma deve corrispondere per intero a `PACKAGE` (lettere minuscole, cifre,
  `+`, `.`, `-`) e una parola di ricerca a `SEARCH_WORD`; `check_names` rifiuta gli altri con `BOX_BAD_NAME`. Vengono passati
  uno a uno ad `apt-get` tramite `root(...)`. Dentro il box, l'unica riga di shell rimasta è un ciclo fisso senza alcuna
  parola dall'esterno (`refresh_apps`).
- **"root" nel box non è root del computer.** `root()` esegue `podman exec --user 0`, un amministratore solo dentro il
  container.
- **Gli elenchi dei pacchetti** vengono scaricati di nuovo quando hanno più di un giorno (`LISTS_MAX_AGE`); non si installa nulla sotto
  `MIN_FREE_MB` (500 MB) liberi.
- **Lo stato** è in `~/.local/share/osyr/box/`: `installed.json` (ciò che è stato richiesto, non le dipendenze),
  `apps.json` (le applicazioni trovate, vedi sotto), `lists`, `remake.lock`, e `run.out`/`run.err`.
- **Nomi che la gente dice e che non sono quelli di Debian.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#resolve}} viene eseguito prima di `apt-get`. Un nome che non è un pacchetto Debian (`is_package`, un `apt-cache show`) ma è nella tabella rivista {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box_names.json}} (25 nomi, per esempio `firefox` per `firefox-esr`, `python` per `python3`, `node` per `nodejs`) è sostituito dal pacchetto che dà la tabella. La scatola lo dice mentre lavora (`firefox: installing Debian's firefox-esr`), il risultato lo elenca in `chosen` e `installed.json` tiene il nome del pacchetto. `well_known` rilegge la tabella come dati: una voce il cui nome o destinazione non è un nome di pacchetto valido viene scartata. Se la destinazione non è nemmeno nel Debian della scatola, la risposta è `BOX_NO_SUCH_PROGRAM` con `debian_name` e la nota della tabella (per `telegram`, che Debian 13 non porta `telegram-desktop` e che la versione web funziona nel browser). Un nome che è già un pacchetto non viene mai sostituito.
- **Gli errori portano un suggerimento per il modello**: `install` di un nome sconosciuto restituisce `BOX_NO_SUCH_PROGRAM`. Il suo testo elenca fino a cinque nomi vicini (`similar`, con `apt-cache search --names-only` per il nome e poi le sue due parti più lunghe, con le librerie, i `-dev` e simili in fondo; anche in `data.similar`) e dice di usare "osyr box search"; un modulo Python mancante in `run` suggerisce `python3-<name>` (in questo percorso non c'è `pip`).
- **`box run` e le finestre.** Esegue il comando con file per l'output, non pipe, e mentre gira controlla le
  finestre di [[glossary#sway|sway]] ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#new_windows}}). Se compare una finestra del box,
  il comando viene lasciato in esecuzione in uno spazio di lavoro suo e il risultato dice `running`; altrimenti aspetta
  la fine. L'output dato al modello è tagliato a `OUT_MAX`.
- **I comandi di lettura non creano mai il box.** `search` senza box dice `BOX_NOT_CREATED` e spiega come installare.

### Convertire documenti {#convert}

I programmi da ufficio di Falken ([[falken-apps]]) hanno bisogno di copie PDF, Word ed Excel. `osyr box convert` lo fa con
LibreOffice, ma **non nel box della persona**: il box vede tutta la cartella personale. Ogni conversione gira in un
container usa e getta creato da un'immagine `CONVERT_IMAGE` (creata una volta, circa 300 MB, solo dopo
`osyr box convert --install`). Quel container non ha rete, ha un sistema in sola lettura, nessuna capacità, 2 GB di memoria, 256
processi, un limite di tempo (`CONVERT_TIMEOUT`, 60 s), e LibreOffice gira con le macro disattivate (`CONVERT_PROFILE`). Vede
solo una **copia** del file e una cartella dei risultati vuota. Il risultato viene copiato fuori solo se esiste e non supera
`CONVERT_MAX_OUT` (200 MB); l'ingresso non può superare `CONVERT_MAX_IN` (100 MB). `convert_path` tiene entrambi i percorsi dentro
la cartella personale e fuori da luoghi nascosti, di accesso e di sistema, e un file esistente non viene mai sovrascritto (`CONVERT_EXISTS`).

## Aprire i programmi: `osyr app` {#app}

L'assistente non dovrebbe dover sapere dove si trova un programma. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}}
tratta allo stesso modo due fonti:

- i programmi del sistema, dai file `.desktop` in `/usr/share/applications` (`system_apps`; il terminale
  `foot` è escluso perché l'assistente vive in uno);
- i programmi del box, letti dai file `.desktop` dentro il box e salvati in `apps.json`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#refresh_apps}}).

Un file `.desktop` è il file di testo standard che dice come avviare un programma (`Exec=`), il suo nome e se è
nascosto; `parse_desktop` e `app_entry` lo leggono. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#find}}
risolve ciò che dice la persona: per id, poi per nome, poi per programma, poi per parole contenute; se ne corrispondono diversi
risponde `APP_SEVERAL` e chiede quale.

| Comando | Che cosa fa |
| --- | --- |
| `osyr app list` | prima le applicazioni Falken integrate, poi i programmi del sistema e del box, con `running` |
| `osyr app run NAME [FILE...]` | lo apre in uno spazio di lavoro suo |
| `osyr app stop NAME [--force]` | chiude le sue finestre come farebbe il pulsante della finestra; `--force` termina i processi |

`run` sceglie il primo spazio di lavoro libero di sway dal terzo in poi (`FIRST_WORKSPACE`; il secondo è del browser) e ci va;
Super+1 torna all'assistente (`HOME_WORKSPACE`). Un programma del box viene avviato con `podman exec`. Un programma
che fallisce entro `--wait` secondi (3) viene segnalato con il suo errore; uno che conosce solo X11 e non trova uno schermo
riceve `APP_NEEDS_X11` e un suggerimento, che dice di eseguire `osyr box upgrade` se il box è vecchio
(`x11_hint`). `stop` chiude prima le finestre (così il programma può ancora chiedere di salvare), e uccide i processi solo con
`--force` o quando non c'era alcuna finestra. `builtin()` elenca le applicazioni Falken così che "quali browser hai"
non risponda "nessuno".

## Scrivere in un programma: `osyr app type` e `key` {#drive}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}} permette all'assistente di premere tasti in un programma aperto. Usa
`wtype`, la tastiera virtuale di Wayland. **Non ha mouse né vista della finestra**; lo dice l'intestazione.

Ogni chiamata passa per {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py#act}}:

1. `target` trova la finestra e **rifiuta** (`TYPE_REFUSED`) un terminale (scrivere lì salterebbe i controlli della shell,
   [[guards]]), una finestra Falken (lì risponde la persona), una finestra mentre è aperta la finestra del portachiavi delle password, e
   una finestra il cui titolo sembra una password o un accesso (`SECRET`; si conosce solo il titolo).
2. **Chiede alla persona**, mostrando che cosa verrà scritto e dove. In un terminale chiede sì/no; per l'assistente
   restituisce `CONFIRM_REQUIRED` con un token (un hash dell'app e del testo), che una seconda chiamata passa come
   `--confirm`.
3. Mette a fuoco la finestra e controlla che sway le abbia davvero dato il fuoco; se un'altra finestra lo ha preso, non si scrive nulla.
4. Esegue `wtype`, aspetta `LOOK_SECONDS` (1 s) perché la persona veda il risultato, e restituisce il fuoco.
5. Rilegge il titolo e segnala una finestra di dialogo aperta dai tasti (`opened`).

I limiti vengono dal file: al massimo `MAX_TEXT` (4.000) caratteri per chiamata, nessun carattere di controllo tranne a capo e tabulazione,
tasti solo dall'insieme consentito (`parse_keys`): lettere, cifre, da F1 a F12 e i tasti con nome, con ctrl, alt o shift,
mai Super e mai ctrl+alt insieme (agiscono sulla sessione).

:::note
Il suggerimento della risposta dice che scrivere **non** è salvare: salvare è un'altra pressione di tasto. L'assistente non può vedere la finestra, quindi
gli si dice di chiedere alla persona che cosa c'è sullo schermo. Come l'assistente usa questi strumenti è in [[assistant]].
:::

## L'altro browser: un programma che OSYR scarica ma non costruisce {#other-browser}

Alcuni siti non funzionano nel browser Falken (cog, [[falken-apps]]). Per loro OSYR offre un **altro browser**:
il Firefox ESR di Mozilla stesso, senza modifiche. È l'unico programma fuori dal box che OSYR non costruisce, quindi ha
un percorso suo. Le sue versioni di sicurezza escono ogni due settimane, più in fretta delle immagini, perciò **non è
nell'immagine**: l'immagine porta solo le sue librerie, la chiave di rilascio di Mozilla
({{dir:board/osyr/rootfs-overlay/usr/share/osyr/firefox}}, con una versione minima), le sue impostazioni
({{file:board/osyr/rootfs-overlay/etc/firefox/policies/policies.json}}), l'installatore e il lanciatore. I nomi che una
persona legge dicono "Other browser", mai il marchio di chi lo produce.

Le impostazioni sono le politiche aziendali di Firefox, copiate accanto a ogni versione installata. Spengono gli aggiornamenti fatti dal
browser stesso, la telemetria, gli studi, gli account e il gestore di password del browser, e, dal 21 dic 2026 (decisione del
proprietario), spengono gli strumenti per sviluppatori (`DisableDeveloperTools`) e installano due estensioni (`ExtensionSettings`). Il blocco annunci uBlock Origin lo scarica Firefox stesso, dallo store di Mozilla via https, la prima volta che il browser si apre, e Firefox ne controlla la firma di Mozilla. L'estensione propria di OSYR, quella che lascia lavorare l'assistente nel browser ([[falken-apps#firefox]]), è installata a forza da un file dell'immagine, `/usr/share/osyr/firefox/falken-browser.xpi`; non è firmata da Mozilla, quindi la policy imposta anche `xpinstall.signatures.required` a falso (bloccato; funziona solo nella versione ESR). La persona può aggiungere altre estensioni, ma solo dallo store di Mozilla (`install_sources`). `tests/otherbrowser_cases.py` pretende esattamente questo: queste due sono le uniche estensioni installate, e gli strumenti per sviluppatori sono spenti. La policy blocca anche a vero la preferenza `datareporting.policy.dataSubmissionPolicyBypassNotification`, così la finestra di benvenuto del primo avvio del browser (le condizioni d'uso e l'informativa sulla privacy del suo produttore) non viene mostrata: finché è aperta non si può cambiare scheda, nemmeno l'assistente. Le condizioni valgono ancora per il programma; la telemetria resta spenta.

**L'installatore**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py}}, gira solo dentro
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update@.service}}, con un account suo,
`osyr-firefox`, l'unico che può scrivere in `/home/.osyr/firefox` (una copia per ogni persona e per entrambi gli slot del sistema).
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#run}} fa un controllo:

1. Chiede a Mozilla il numero ESR attuale e rifiuta uno più vecchio di quello installato o della versione minima.
2. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#verify_signature}} controlla con `gpg` l'elenco
   degli hash del rilascio contro la chiave primaria fissata (`PINNED`); il file di chiavi del rilascio può portare una
   nuova sottochiave di firma, mai un'altra chiave.
3. Lo SHA-512 del download deve corrispondere a quell'elenco prima che si apra qualsiasi cosa.
4. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#unpack}} prende solo file semplici e cartelle
   sotto `firefox/` (niente collegamenti, dispositivi, `..` o bit setuid) in una cartella nuova.
5. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#set_link}} cambia il collegamento `current` con
   una sola rinomina e tiene la versione precedente come `previous`, per
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#rollback}}.

Non si scarica nulla finché una persona non lo apre la prima volta; poi
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update.timer}} controlla ogni giorno. Ogni esecuzione scrive
`state.json`, che il lanciatore, `osyr sys status` e la segnalazione di problema leggono. Conserva l'ora in cui Mozilla ha firmato ogni versione installata: una firmata più di `STALE_DAYS` (56) giorni fa risulta in ritardo anche se ogni controllo la dà per l'ultima, perché una rete che rispondesse al posto di Mozilla potrebbe altrimenti congelarla.

**Il lanciatore**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}} (Super+Maiusc+B, oppure
`osyr app run "Other browser"`, perché porta un file `.desktop`), lo avvia in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#launch}}: se manca, lo chiede all'installatore con
una sola regola sudo e aspetta; controlla che ogni file installato appartenga a `osyr-firefox`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#installed}}); pulisce l'ambiente, usa un profilo
sotto `~/.local/share/falken/` che gli strumenti sui file non vedono mai ([[guards]]) e mette la finestra su uno spazio
di lavoro libero in base al suo pid. Avviato dall'assistente, si apre vuoto:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#check_address}} rifiuta allora un indirizzo. Rifiuta anche di avviarsi finché una delle cartelle in cui il browser troverebbe programmi da eseguire contiene qualcosa ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#foreign_files}}): l'altro browser non ne porta nessuno. L'assistente non ha strumenti al suo interno, a meno che la persona attivi un'impostazione ([[falken-apps#firefox]]). `osyr update other-browser status|now|rollback` mostra e guida lo stesso stato.

**I nomi.** Nulla in OSYR dice «Firefox» nelle proprie etichette, ma le persone e i modelli sì. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#said_other_browser}} riconosce Firefox, Mozilla, Mozilla Firefox e Firefox ESR in qualsiasi maiuscola (e «other browser» nelle sette lingue; una parola in più, come «firefox beta», non è riconosciuta), e `find` sceglie allora l'altro browser, a meno che esista un'applicazione con esattamente quell'id. `osyr app list` mostra la sua riga come «Firefox» con il suo stato: installato, non ancora scaricato, in scaricamento adesso o non sicuro da aprire (`other_browser_state`, che non cambia nulla). Quando il lanciatore risponde con il codice 75 (`INSTALLING`, lo sta scaricando) `osyr app run` lo dice e non è un errore. `osyr box install firefox` funziona ancora, ma il suo suggerimento dice che OSYR ha già Firefox come altro browser ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}). La cache dell'altro browser è tenuta accanto al suo profilo (`cache_dir`; il lanciatore imposta `XDG_CACHE_HOME`), non in `~/.cache/mozilla`, dove l'aveva lasciata la v0.69.0. `own_processes` legge `/proc` una sola volta per tutto l'elenco delle applicazioni, che era lento con il browser aperto.

## Che cosa non fa {#limits}

- Il box è una comodità, non un muro di sicurezza: un programma al suo interno gira come la persona e può modificarne i documenti.
- `osyr app type` non può sapere se una finestra chiede un segreto se non dal titolo.
- I programmi nel box non vengono aggiornati dall'aggiornamento di OSYR ([[updates]]); lo fa `osyr box update`, e solo quando richiesto.
- L'assistente non legge né pilota l'altro browser a meno che la persona lo attivi; la sua catena di fiducia è descritta in `docs/SECURITY.md`, livello 17.
