---
id: the-box
title: Il box: i programmi che non sono in OSYR
short: Il box
summary: Perché il sistema non ha un gestore di pacchetti, come osyr box tiene un container Debian per persona per tutto il resto, e come osyr app apre i programmi e ci scrive dentro.
commit: c938481d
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
Il box tiene pulito il sistema, prima di tutto. Un programma nel box gira come la persona, vede i file della persona,
mostra finestre e riproduce suoni, e può leggere e modificare i documenti (lo dice l'intestazione del file stesso).
Ciò che *non* vede sono le cartelle che contengono chiavi e password, lo stato di OSYR e i socket della sessione, con
cui potrebbe agire fuori dal box, come mostra la sezione successiva.
:::

Tre file formano il pezzo:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}: il box vero e proprio, e `osyr box`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}}: `osyr app list|run|stop`, per aprire i programmi (anche quelli di OSYR).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}}: `osyr app type` e `osyr app key`, la tastiera di un programma aperto.

Tutti e tre sono comandi dell'unico programma `osyr` ([[osyr-cli]]) e rispondono con la stessa forma di risultato.

## Che cosa vede e che cosa non vede il box {#sees}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#make_container}} costruisce il box con un solo `podman create`;
ciò che vede è l'elenco di {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view_args}}:

- la cartella personale della persona, nello stesso percorso (`-v $HOME:$HOME`);
- al posto della cartella di runtime della sessione (`$XDG_RUNTIME_DIR`), **una cartella tutta sua** (`VIEW`, sezione successiva);
- `/etc/localtime`, in sola lettura; `/dev/dri` (grafica) se esiste; e la cartella dei socket X11 (`X11_DIR`,
  `/tmp/.X11-unix`) perché i programmi che parlano solo X11 possano raggiungere lo Xwayland della sessione.

**Nascosto** al box è l'elenco `HIDDEN` in `box.py`, che viene da `HIDDEN_DIRS` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}: `.ssh`, `.gnupg`, `.password-store`, i portachiavi,
le impostazioni, le conversazioni e i registri di OSYR, i dati di Falken, l'archivio del box stesso, le impostazioni di podman (`~/.config/containers`) e le cartelle in cui il browser trova programmi da eseguire o caricare (`BROWSER_CODE_DIRS`: `~/.mozilla/native-messaging-hosts` e le sue simili, [[the-box#other-browser]]). Ognuna è coperta da una cartella
vuota in memoria (`COVER`, un piccolo `tmpfs` montato con `notmpcopyup`, così ciò che sta sotto non viene copiato dentro). `~/osyr-keys`, cartella di chiavi per la shell e gli strumenti sui file, è l'unica che il box non copre.

Due dettagli fanno tenere la copertura:

1. Ogni cartella nascosta viene **creata prima del box**, privata, così anche una cartella che compare dopo è coperta.
2. Ogni cartella *sopra* una nascosta (`~/.config` sopra `~/.config/osyr`) è montata su se stessa
   (`folders_above_hidden`), perché un punto di mount non si può rinominare. Senza questo, un programma potrebbe rinominare `~/.config`
   e creare un nuovo `.config/osyr` che l'assistente poi leggerebbe.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#check_folders}} rifiuta (`BOX_BAD_FOLDER`) quando una di queste
cartelle è un collegamento, un file o non è della persona: il motore metterebbe la copertura dove punta il collegamento e lascerebbe libero il
nome vero.

:::note
Le variabili del box sono costruite da zero (`env_args`; `podman exec` non passa nulla di quelle di chi chiama): lo schermo, il
server audio, la lingua. Non c'è `SWAYSOCK` né alcun socket dell'agente; il bus di sessione è spento per nome
(`DBUS_SESSION_BUS_ADDRESS=disabled:`), quindi gli avvisi del desktop dei programmi del box non compaiono; `WAYLAND_DISPLAY` è
impostato solo quando esiste il socket in gabbia; git nel box tiene le sue impostazioni in `~/.config/osyr-box/gitconfig`
(`GIT_CONFIG_GLOBAL`). Dentro è l'identità dell'utente (`--userns=keep-id`).
:::

### La cartella della sessione: un elenco di ammessi {#view}

La cartella di runtime della sessione contiene il bus di sessione, il socket del gestore utente, il socket di controllo di sway, i
socket di PipeWire e i file propri di OSYR (tra cui la casella della voce). Un programma che li raggiungesse potrebbe avviare programmi fuori dal
box. Perciò dal layout 4 il box riceve `$XDG_RUNTIME_DIR/osyr-box`, montata dove sta la cartella della sessione, e
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view}} vi mette solo due cose a ogni avvio del box
(dopo averla svuotata):

- `pulse/native`, un collegamento fisico (hard link) al socket del server audio **proprio** del box (sotto), mai a quello della sessione;
- `wayland-0`, un collegamento fisico a un socket Wayland che sway tratta come **in gabbia** (sandboxed).

Nulla di ciò che compare dopo nella cartella della sessione è visto dal box. `box.py` tocca la cartella solo attraverso
cartelle aperte senza seguire i collegamenti, perché i programmi del box possono scriverci.

Il socket in gabbia è creato da {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wlsec.py#sandboxed_socket}}, poche
righe di Python che parlano direttamente il protocollo Wayland: chiedono a sway, tramite il protocollo
`wp_security_context_manager_v1`, un socket in ascolto i cui client sono marcati come in gabbia (motore
`org.osyr.box`, app id `osyr-box`). sway nasconde allora a quei programmi i protocolli privilegiati: scrivere o puntare
al posto della persona, copiare lo schermo, leggere gli appunti senza il fuoco, l'elenco di tutte le finestre, i pannelli sopra
ogni cosa, la schermata di blocco. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#wayland_listener}} crea uno di questi
socket per ogni sway (in base al numero di processo di sway), nella cartella propria di OSYR, e lo riusa. Quando sway rifiuta, il box non riceve
alcun socket Wayland e i suoi programmi ripiegano su X11.

### L'audio: un server tutto suo {#sound}

Il socket PulseAudio della sessione (servito da `pipewire-pulse`) carica qualsiasi modulo chieda un client, e un modulo gira
fuori dal box. Quindi il `pulse/native` del box è il socket di
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-pulse.service}}, un'unità utente che `box.py` avvia quando serve
(mai abilitata). Non carica alcun modulo chiesto da un client (`pulse.allow-module-loading = false`), legge solo le
impostazioni dell'immagine (`PIPEWIRE_CONFIG_DIR=/usr/share/pipewire`) e riproduce nello stesso grafo audio. Quando non riesce ad avviarsi, il box
resta senza audio, mai con il socket della sessione.

Una costante, `MICROPHONE` in `box.py` (`False` dalla v0.71.0, decisione del proprietario: i programmi del box riproducono suoni ma non possono registrare; nessun comando lo attiva: ciò che apre il microfono è un permesso per un solo programma, più sotto), sceglie il suo file di impostazioni:
{{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse-mic.conf}} (audio in uscita e in ingresso) oppure
{{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse.conf}}, i cui client arrivano con accesso `osyr-box`;
lo script WirePlumber {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/scripts/client/osyr-box-access.lua}}
(caricato da {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/wireplumber.conf.d/50-osyr-box.conf}}) non dà
allora loro alcun nodo di cattura. WirePlumber stesso legge solo le impostazioni e gli script dell'immagine
({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/wireplumber.service.d/osyr-config.conf}}), quindi un file nella cartella
personale non può ridare la cattura. La scelta è scritta in `$XDG_RUNTIME_DIR/osyr/box-pulse.env`, che il box non vede; quando quel file nomina l'altro (una sessione avviata con l'interruttore al contrario), il server viene riavviato.

### I file che la sessione esegue: in sola lettura {#session-files}

Un programma del box scrive nella cartella personale come la persona, e alcuni file della cartella personale vengono eseguiti più tardi fuori dal box: da
bash, sway, il gestore utente, il server audio, git. Quei posti sono elencati in `zones.py` (`SESSION_FILES`,
`SESSION_DIRS`: `.bashrc`, `.profile`, `.config/sway`, `.config/systemd`, `.config/autostart`, `.config/pipewire`,
`.gitconfig` e altri) e `view_args` monta ciascuno su se stesso in **sola lettura** nel box.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#session_places}} ne crea prima uno mancante, così il mount ha
un posto: vuoto, tranne `.bash_profile` e `.inputrc`, creati con ciò che bash e readline leggerebbero in loro assenza
(`MADE_CONTENT`). Un collegamento lì ferma il box con `BOX_BAD_FOLDER`. `~/.local/bin` e `~/.local/lib` restano scrivibili
di proposito: nulla della sessione gira da lì.

### Le impostazioni di podman {#podman}

Senza aiuto, podman legge impostazioni anche da `~/.config/containers`, dove un file potrebbe dare al container successivo
un hook che gira fuori da esso o montarvi una cartella qualsiasi. Ogni chiamata a podman di OSYR gira con
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#podman_env}}: `CONTAINERS_CONF`, `CONTAINERS_STORAGE_CONF`
e `REGISTRY_AUTH_FILE` puntano ai file dell'immagine in {{dir:board/osyr/rootfs-overlay/usr/share/containers/osyr}}, e le
variabili che manderebbero podman altrove vengono eliminate (`PODMAN_ENV_DROP`). Ciò che le variabili non possono chiudere si chiude
nascondendo `~/.config/containers` al box. Il file fissato
{{file:board/osyr/rootfs-overlay/usr/share/containers/osyr/containers.conf}} dice anche alla rete del box (pasta)
di non mappare nel box l'indirizzo del computer stesso (`--map-guest-addr none`). Una cartella non vuota lì
viene annotata una volta a ogni avvio nel registro (`BOX_PODMAN_CONFIG_IGNORED`).

### Il numero di struttura {#layout}

Ciò che il box nasconde può cambiare tra le versioni di OSYR. Il box porta un'etichetta, `osyr.box.layout`, e `box.py` ha
`LAYOUT` (ora 4: il layout 3 ha aggiunto le cartelle del browser, il layout 4 la cartella di runtime propria del box e i
file di sessione in sola lettura). A un box già esistente non si può aggiungere un mount, quindi quando l'etichetta è inferiore a `LAYOUT`, il comando successivo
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
riceve `BOX_BUSY`. Un rifacimento viene rifiutato, senza fermare nulla, mentre un programma del box è in esecuzione (`BOX_PROGRAMS_OPEN`,
che li nomina) o ha la fotocamera (`BOX_CAMERA_IN_USE`) o il microfono (`BOX_MICROPHONE_IN_USE`, v0.72.0). `osyr box upgrade` lo fa a mano.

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
| `osyr box shell [FOLDER]` | un terminale dentro il box, solo per la persona (sezione successiva) |
| `osyr box term PROGRAM...` | un programma del box con un terminale, solo per la persona; `--camera` gli dà la fotocamera, `--microphone` il microfono (v0.72.0); `--camera --microphone` entrambi in un container (servono tutti e due i permessi) |
| `osyr box camera [allow\|forget PROGRAM [FILE]]` | quali programmi del box possono usare la fotocamera, solo per la persona |
| `osyr box microphone [allow\|forget PROGRAM [FILE]]` | quali programmi del box possono usare il microfono, solo per la persona (v0.72.0) |
| `osyr box repair-home PATH...` | file della cartella personale che un programma del box ha dato a un altro proprietario, di nuovo della persona |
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

### Il terminale della persona, la fotocamera e il microfono {#terminal}

`osyr box shell` e `osyr box term` aprono il box nel terminale della persona stessa: `shell` esegue bash con il prompt
`(box)` e i tasti di annulla e ripristina di OSYR (Ctrl+Z, Ctrl+Y, [[desktop#editkeys]]; `shell_rc` ne invia il testo,
perché il box non vede il file), `term` esegue un programma (per esempio uno strumento a riga di comando che vuole un terminale). Entrambi usano
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#terminal_session}} (`podman exec -it`, in una cartella dentro la
cartella personale) ed entrambi sono **rifiutati all'assistente**: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#person_only}}
risponde `USER_ONLY` quando l'ingresso non è un terminale o la variabile della chat `OSYR_CHAT_SESSION` è impostata.

Il box stesso non ha mai la fotocamera. La persona può darla a **un solo programma**: `osyr box camera allow PROGRAM`
registra il file a cui punta dentro il box (per un interprete come `python3`, il file dello script, mai l'interprete da solo) in
`camera.json`, un file che il box non vede; `osyr box term --camera PROGRAM` lo avvia poi.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} lo esegue in un secondo container di breve durata
(`osyr-box-camera`) sui file propri del box, in sola lettura, senza rete, con la cartella personale in sola lettura tranne la cartella in cui è
stato avviato (`camera_writable`), una cartella di runtime propria e solo la fotocamera scelta, come `/dev/video0`. Uno alla
volta (un blocco). Un avviso del desktop dice quando parte e quando finisce, la barra mostra `● CAM`, e `camera.log` riceve una riga a
entrambe le estremità. Quando il programma è terminato, `box.py` cerca qualsiasi processo della persona che abbia ancora la fotocamera aperta
(`camera.holders`, tramite il dispositivo stesso) e lo dice in un avviso che resta (`BOX_CAMERA_STILL_IN_USE`).

**Il microfono, allo stesso modo** (*novità della v0.72.0*). Il server audio
proprio del box non può registrare (`MICROPHONE = False`) e non sa distinguere i programmi dei suoi client, quindi un permesso "per un
solo programma" non potrebbe essere mantenuto dentro il box. Perciò il permesso è per un programma avviato a parte.
`osyr box microphone allow PROGRAM` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_allow}}) scrive il
programma, o per un interprete il file dello script, in `microphone.json` (0600, nascosto al box); `forget` lo
toglie, e `osyr box microphone` da solo li elenca. Entrambi sono solo della persona
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#microphone_refused}}: `USER_ONLY` per l'assistente o senza un
terminale, e la chat rifiuta il comando prima che venga eseguito). `osyr box term --microphone PROGRAM` chiama poi
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_session}}. Costruisce il tipo di container della fotocamera
(`osyr-box-mic`: i file del box in sola lettura, senza rete, la cartella personale in sola lettura tranne la cartella in cui è stato avviato, uno
alla volta con un blocco, nessuna fotocamera) con una vista propria della cartella della sessione
(`VIEW_MIC`, creata da `camera_view(..., mic=True)`). Il `pulse/native` della vista è il socket di
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-mic-pulse.service}}, un secondo server audio avviato per
l'esecuzione e fermato quando il programma termina. Le sue impostazioni
({{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-mic-pulse.conf}}) non caricano alcun modulo chiesto da un client e fanno
arrivare i suoi client con accesso `osyr-box-mic`; lo script WirePlumber `osyr-box-access.lua` dà loro i microfoni
veri (un nodo di cattura di una scheda audio o di un dispositivo Bluetooth) e nasconde ogni altro nodo di cattura, anche uno virtuale o
poco chiaro. Quel socket è collegato nella vista di quel solo container e in nessun altro posto, quindi i programmi del box
non hanno mai un percorso verso di esso. Un avviso dice quando il microfono viene dato e quando torna indietro, `microphone.log` riceve una riga a
ogni estremità (programma e orari, mai ciò che è stato ascoltato), e `osyr box status` dice chi può averlo e se è in uso.
Non è mostrato sulla barra (`● TALK` e `● REC` sono le registrazioni di OSYR stesso). Non impedisce al programma di registrare
ciò che riproducono gli altoparlanti, come già può fare ogni programma del box, né di passare ciò che ha sentito attraverso la cartella in cui
può scrivere. Un rifacimento, `reset` o un aggiornamento del box viene rifiutato finché è in esecuzione (`BOX_MICROPHONE_IN_USE`).

**Tutti e due insieme.** Un programma che ha bisogno della fotocamera e del microfono, come una videochiamata, li riceve entrambi con `osyr box term --camera --microphone PROGRAM`. Fino alla v0.72.0 questo veniva rifiutato con `USAGE`; ora chiama {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} con `with_mic=True`. Il programma ha bisogno di **tutti e due** i permessi, ciascuno dalla propria lista: senza quello della fotocamera la risposta è `BOX_CAMERA_NOT_ALLOWED`, senza quello del microfono `BOX_MICROPHONE_NOT_ALLOWED`, ciascuna con il comando che lo permette. Entrambi i blocchi devono essere liberi (`BOX_CAMERA_IN_USE`, `BOX_MICROPHONE_IN_USE`), perciò non parte nulla se non lo sono tutti e due. È un solo container (`osyr-box-camera`, quello della fotocamera) che riceve il nodo della fotocamera e la vista del server audio proprio del microfono (`VIEW_MIC`). Ogni permesso mantiene il proprio avviso, la propria riga di registro (`camera.log`, `microphone.log`) e la propria traccia, e quando il programma finisce il server audio del microfono viene fermato e i due contrassegni vengono tolti. Se la vista del microfono non si può creare, il server viene fermato e il rifiuto viene registrato.

Un programma eseguito come amministratore del box può dare file della cartella personale a un altro proprietario, così la persona non può più
aprirli; `osyr box repair-home` li restituisce (`podman unshare chown`), solo dentro la cartella personale e mai l'archivio
del box stesso.

Il terminale stesso è regolato contro ciò che un programma al suo interno può chiedergli:
{{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} disattiva OSC 52 (leggere o riempire gli appunti) e fa sì che gli avvisi
propri del terminale non mostrino nulla.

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
| `osyr app list` | prima le applicazioni Falken integrate, poi il browser e gli altri programmi del sistema e del box, con `running` |
| `osyr app run NAME [FILE...] [--desktop N]` | lo apre su una scrivania sua, o su quella indicata (`--desktop` è della v0.72.0). Un nome di due parole senza virgolette (`osyr app run OSYR Browser`) viene riunito in un solo nome (`name_in_words`) |
| `osyr app move APP DESKTOP` | sposta le sue finestre su una scrivania (v0.72.0) |
| `osyr app where [APP]` | dice su quale scrivania e schermo sono le sue finestre; senza nome, tutte le scrivanie (v0.72.0) |
| `osyr app stop NAME [--force]` | chiude le sue finestre come farebbe il pulsante della finestra; `--force` termina i processi |

`run` sceglie il primo spazio di lavoro libero di sway dal terzo in poi (`FIRST_WORKSPACE`; il secondo è del browser) e ci va;
Super+1 torna all'assistente (`HOME_WORKSPACE`). Un programma del box viene avviato con `podman exec`. Un programma
che fallisce entro `--wait` secondi (3) viene segnalato con il suo errore, e la persona viene riportata nello spazio di lavoro in cui era
(`back_to`; prima, sempre in quello dell'assistente); uno che conosce solo X11 e non trova uno schermo
riceve `APP_NEEDS_X11` e un suggerimento, che dice di eseguire `osyr box upgrade` se il box è vecchio
(`x11_hint`). `stop` chiude prima le finestre (così il programma può ancora chiedere di salvare), e uccide i processi solo con
`--force` o quando non c'era alcuna finestra. Per il browser, le cui finestre spariscono prima che abbia finito di scrivere ciò che riporterà la volta dopo, `stop` aspetta fino a `ENDING_WAIT` (15 secondi) che termini. `builtin()` elenca le applicazioni Falken così che "quali applicazioni hai" non risponda solo con i programmi del box. Nella v0.72.0, `run` dice anche dove si trova davvero la finestra, come la legge da sway {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#await_windows}} (fino a `WINDOW_WAIT`, 4 secondi; `DESKTOP_WAIT`, 15, con `--desktop`): vedi [[the-box#desktops]].

Un nome di più parole scritto senza virgolette è una trappola per l'analizzatore dei comandi, che prende ogni parola dopo la prima per un file (il 22 dicembre 2026 `osyr app run Other browser` rispose `APP_NO_SUCH_FILE`). Perciò `run` chiama prima {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#name_in_words}}: se il primo «file» non è un indirizzo né un file che esiste, prova la prima parola unita alle successive, dalla più lunga alla più corta, e quando le parole insieme significano il browser (`said_browser`) o sono esattamente l'id o il nome di un'applicazione, diventano l'applicazione e il resto resta i suoi file. Se un file manca davvero, il suggerimento ora lo dice e spiega come dare il nome di un programma (il suo id da `osyr app list`, o tra virgolette).

## Dove sono le finestre e come spostarle {#desktops}

Nella v0.72.0. Una **scrivania** è qui uno degli spazi di lavoro di sway (Super+1 a Super+5; ogni scrivania vive su uno schermo, chiamato come lo chiama `osyr screen list`: `laptop`, `monitor`, `monitor 2`). È **in vista** quando è quella che uno schermo mostra. [[glossary#desk]] è il numero che dice la persona. Il motivo di questo codice è un errore reale (22 dic 2026): una persona ha chiesto il browser «sulla scrivania 2», il risultato non diceva nulla delle scrivanie e il modello ha risposto che era lì, a torto, e altre due volte dopo essere stato corretto. Da allora ogni risultato che apre un programma dice dove è la sua finestra, letto da sway, mai supposto.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py}} fa il lavoro per i comandi della chat, le applicazioni Falken e gli strumenti del browser:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#look}} legge una volta l'albero, gli spazi di lavoro e le uscite di sway in una `View`; legge solo l'id del contenitore, il pid, l'app id, la scrivania e lo schermo di una finestra, mai il suo titolo. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#View.where}} dà `{"desktop", "screen", "desktop_shown"}` (una finestra nello scratchpad di sway non è su nessuna scrivania) e {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#where_pid}} il posto di un processo (tra più finestre, quella guardata per ultima, secondo l'ordine di focus di sway, mai semplicemente la prima nell'albero).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#target}} trasforma ciò che è stato detto in una scrivania: un numero da 1 a `MAX_NUMBER` (5; una che non esiste ancora viene creata, perché i tasti arrivano solo fino a 5), il numero o il nome di una scrivania che esiste, o il nome di uno schermo (la scrivania che mostra). Tutto il resto è `APP_NO_DESKTOP`; uno schermo spento lo dice.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#move}} manda i contenitori alla scrivania e poi rilegge sway finché tutti sono lì, al massimo `VERIFY_WAIT` (1,5 s). Il «successo» di sway non è mai creduto (sul portatile radeon del progetto l'ha detto per spostamenti che non erano avvenuti): il risultato è `APP_MOVE_FAILED`, con dove sono davvero le finestre.

`osyr app move` e `osyr app where` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#move}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#where}}) prendono ciò che la persona ha nominato: un'applicazione, `chat`, `front` (la finestra davanti) o `browser`. Le parole «sulla scrivania numero» prima del numero, nelle sette lingue, non fanno parte del nome (`split_move`). I risultati portano il posto come campi di dati (`desktop`, `screen`, `desktop_shown` e `windows` quando sono su più scrivanie), `osyr app list` aggiunge `desktops` e `screens` a un programma aperto, e anche i risultati degli strumenti del browser li portano ([[falken-apps#browser]]). Nulla viene ricordato: un programma spostato resta lì per la sessione e al prossimo avvio si apre di nuovo su una scrivania sua. Gli errori:

| Codice | Quando |
| --- | --- |
| `APP_NO_SESSION` | nessun sway a cui chiedere |
| `APP_NO_DESKTOP` | non è una scrivania (o è uno schermo spento) |
| `APP_NOT_RUNNING` | il programma non ha finestra |
| `APP_MOVE_FAILED` | sway non ha messo le finestre lì; il risultato dice dove sono |
| `APP_WINDOW_GONE` | la finestra si è chiusa durante lo spostamento |
| `APP_FRONT_GONE`, `APP_FRONT_NONE` | la finestra davanti non c'è più, o non ce n'è nessuna oltre alla chat |
| `APP_OWN_WINDOW` | finestra privata propria di OSYR (il vault, una domanda): mai spostata |

Tre decisioni in `app.py` vale la pena conoscerle:

- **Che cosa significa «il browser».** È sempre OSYR Browser, e così «Firefox» ([[the-box#other-browser-main]]): `run`, `move` e `where` usano questo unico significato. La sua finestra si può spostare su qualsiasi scrivania, come quella di ogni altro programma.
- **La finestra davanti congelata.** `front` e `this window` significano la finestra congelata quando è iniziata la richiesta, non il focus dal vivo, che a quel punto può essere la finestra stessa della chat. La chat dà a ogni comando `osyr app` quella finestra nella variabile d'ambiente `OSYR_FRONT_WINDOW` (`FRONT_ENV`; [[voice-anywhere#front-env]]), e `front_window` la rilegge con `still_there`: la stessa finestra, o `APP_FRONT_GONE`. Vedi [[glossary#front-window-freeze]].
- **Una finestra nuova, non una vecchia.** `run` annota le finestre del programma prima dell'avvio, così che solo una finestra nuova sia quella che ha aperto. Un programma che non ha ancora una finestra risponde `window_seen: false` e il suggerimento «non aprirlo di nuovo» (`not_seen`), mai un posto indovinato. [[glossary#place]] è il nome di questi campi.

## Scrivere in un programma: `osyr app type` e `key` {#drive}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}} permette all'assistente di premere tasti in un programma aperto. Usa
`wtype`, la tastiera virtuale di Wayland. **Non ha mouse né vista della finestra**; lo dice l'intestazione.

Ogni chiamata passa per {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py#act}}:

1. `target` trova la finestra e **rifiuta** (`TYPE_REFUSED`) un terminale (scrivere lì salterebbe i controlli della shell,
   [[guards]]), una finestra Falken e il prompt flottante (`osyr-ask`; lì risponde la persona), una finestra del browser (si usano invece gli
   strumenti del browser), una finestra mentre è aperta la finestra del portachiavi delle password, e
   una finestra il cui titolo sembra una password o un accesso (`SECRET`; si conosce solo il titolo). Il titolo di un browser non viene mai detto
   all'assistente (`told_title`): lo imposta una pagina.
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

## OSYR Browser: il browser dentro l'immagine {#other-browser}

OSYR ha un solo browser, **[[glossary#osyr-browser|OSYR Browser]]** («Browser OSYR» nel menu). È la compilazione propria di OSYR del codice sorgente di
Firefox ESR, la versione a supporto lungo di Mozilla ([[build-and-image]] dice come è fatta). Fa parte dell'immagine del sistema, in
`/usr/lib/osyr-browser`: una copia per tutte le persone, di proprietà di root, in un sistema che nessuno modifica. Sul computer non si
scarica nulla per installarlo o aggiornarlo, e non c'è un programma di aggiornamento a parte: un browser più nuovo arriva con
un'immagine di OSYR più nuova ([[updates]]). Un aggiornamento del codice (`osyr update code`) non lo porta.

Questa sezione spiega come viene avviato, come se ne controlla l'età e come viene chiuso. Ciò che l'assistente può farvi, e
l'estensione con cui lavora, sono in [[falken-apps]]. Alcuni nomi di file dicono ancora «other browser» (`other_browser.py`,
`osyr-other-browser`, la cartella del profilo), di quando OSYR ne aveva un secondo.

**Le sue impostazioni** sono il file delle politiche
{{file:board/osyr/rootfs-overlay/etc/osyr-browser/policies/policies.json}}, che il browser legge dall'immagine. Spegne
gli aggiornamenti fatti dal browser stesso, la telemetria, gli studi, gli account, il suo gestore di password e le carte
salvate, e gli strumenti di sviluppo (`DisableDeveloperTools`). Inoltre:

- installa il blocco della pubblicità uBlock Origin (`ExtensionSettings`), che il browser stesso scarica dal negozio di Mozilla;
  la policy consente inoltre di installare estensioni da quel negozio (`install_sources`); un'estensione deve essere firmata;
- carica il modulo del vault delle password per i certificati personali (`SecurityDevices`, [[everyday-tools#passwords]]);
- disattiva il cambiamento, da parte del browser stesso, del posto dei suoi processi per quando finisce la memoria
  (`dom.ipc.processPriorityManager.enabled`, bloccato), così resta il posto che gli dà OSYR
  ([[login-and-session#memory]]).

L'estensione propria di OSYR non è nominata lì: si trova nella cartella del browser stesso, `browser/extensions/`, l'unico posto
da cui la compilazione accetta un'estensione senza firma. Due valori predefiniti che una politica non può fissare sono in
{{file:board/osyr/rootfs-overlay/etc/osyr-browser/defaults/pref/osyr.js}}; entrambi riguardano i certificati.

**Il lanciatore**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}} (Super+Shift+B, o
`osyr app run "OSYR Browser"`, perché ha un file `.desktop`,
{{file:board/osyr/rootfs-overlay/usr/share/applications/osyr-browser.desktop}}), è l'unico modo di avviare il browser
della persona (l'editor di diagrammi ne esegue una copia a parte con un profilo usa e getta, [[falken-apps#drawio]]):
non c'è nessun
`osyr-browser` in `/usr/bin`. Ogni volta, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#launch}}:

1. controlla il programma ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#installed}}): la sua cartella,
   tutte le cartelle sopra, i suoi due programmi e `application.ini` devono essere di root, reali (non link) e non scrivibili da nessun
   altro. Altrimenti non viene avviato (`UNSAFE_INSTALL`); se l'immagine non ha il browser, un avviso lo dice (`NOT_INSTALLED`);
2. avvisa quando la versione è vecchia (più sotto);
3. crea il profilo della persona, privato, in `~/.local/share/falken/other-browser/profile`, con la cache accanto. Gli
   strumenti per i file dell'assistente non vedono mai quella cartella ([[guards]]);
4. si rifiuta di partire finché una delle cartelle in cui il browser troverebbe programmi da eseguire contiene qualcosa
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#foreign_files}}): OSYR Browser non usa nulla
   lì;
5. se una copia è già in esecuzione, la porta davanti. Altrimenti rifiuta un profilo usato per ultimo da una versione maggiore più nuova
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#check_profile_version}}), perché un browser più
   vecchio potrebbe danneggiarlo, e avvia il programma con un ambiente ripulito
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#clean_env}}) e `--no-remote`;
6. mette la finestra sulla scrivania 2, quella del browser (`place`, dall'identificativo del processo).

Avviato dall'assistente, non riceve alcun indirizzo, ma le finestre e le schede dell'ultima volta tornano comunque se il
browser è impostato per riaprirle (è il valore predefinito):
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#check_address}} in quel caso rifiuta un indirizzo.

**Quando è vecchio.** L'immagine porta `/usr/share/osyr/browser/release.json`, con la data in cui Mozilla ha firmato quella versione.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#condition}} considera il browser in ritardo quando sono passati
più di `STALE_DAYS` (35) giorni, o quando la data non si può sapere. La persona riceve allora un avviso all'accesso e ogni
volta che lo apre, e `osyr sys status` ha una riga. Non viene mai rifiutato per la sua età.

| Comando | Che cosa fa |
| --- | --- |
| `osyr update browser status` | la sua versione e se è vecchia |
| `osyr update browser notice` | l'avviso all'accesso (lo esegue la configurazione di sway) |

Le vecchie parole `osyr update other-browser` rispondono soltanto `COMMAND_MOVED`.

**Uno solo colloca la sua finestra.** Con `osyr app run "OSYR Browser" --desktop N`, `app.py` passa la scrivania in
`OSYR_OTHER_BROWSER_DESKTOP` (`DESKTOP_ENV`) e il lanciatore è l'**unico che colloca** la sua finestra
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#asked_desktop}} la legge; `place` sposta la finestra
e poi rilegge sway per annotare dov'è). `run` aspetta il lanciatore (`LAUNCHER_WAIT`, 25 s) e controlla soltanto
dov'è la finestra: non la sposta mai una seconda volta. Una copia già in esecuzione viene solo portata davanti, e
il risultato dice `already_open`; con `--desktop`, `run` ne sposta poi le finestre da sé. `run` dà al programma che avvia
un ambiente senza `OSYR_FRONT_WINDOW` né (tranne che per questo lanciatore) `OSYR_OTHER_BROWSER_DESKTOP`. Se il
lanciatore non ha finito dopo quell'attesa ed era stata chiesta una scrivania, non si legge nessun posto, perché può ancora spostare la finestra:
la risposta è quella di finestra non vista (`window_seen` falso, il suggerimento nomina `osyr app where`), mai `APP_MOVE_FAILED`. `place`
sposta tutte le finestre del processo del lanciatore, non solo la prima; quando il browser sta riportando le finestre dell'ultima
volta, aspetta anche quelle successive ([[the-box#other-browser-quit]]).

**Computer che avevano la copia scaricata.** Dalla v0.69.0 alla v0.76.0 ogni computer scaricava il Firefox di Mozilla in
`/home/.osyr/firefox`. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/oldfirefox.py}} rimuove quella cartella, e
nient'altro, quando la versione del sistema in funzione è quella tenuta: fino ad allora un ritorno alla versione precedente deve ancora
trovare la sua copia. Lo esegue {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-old-firefox.service}}, avviata quando
finisce `osyr-boot-ok` ([[updates#trial]]). Il profilo della persona resta lo stesso; prima di un avvio il lanciatore ne toglie
la copia dell'estensione di OSYR che quelle versioni vi avevano messo
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#remove_old_extension}}).

### Che cosa significa «il browser», e come gli arrivano i link {#other-browser-main}

Le persone e i modelli dicono «il browser» o «Firefox». Entrambi significano OSYR Browser:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#said_browser}} riconosce «il browser» nelle sette
lingue, il suo nome, «altro browser», Firefox, Mozilla, e Firefox ESR, in maiuscolo o minuscolo. «Chrome» non è tra questi: OSYR non ha quel browser. Una parola in più
(«firefox beta») non è riconosciuta, e l'id o il nome esatto di un programma installato ha la precedenza, quindi
`osyr app run firefox-esr` apre quello del box. La risposta dice allora che cos'è («Firefox is OSYR Browser: it is
open on…»). `osyr app list` lo mette prima degli altri programmi, con quei nomi e il suo stato, installato o non sicuro da
aprire (`other_browser_state`, che non cambia nulla). `osyr box install firefox` funziona ancora, ma il suo suggerimento dice che OSYR
lo ha già.

«Apri il browser», Super+O, Super+T, un link scelto in un terminale, `osyr browser open` e i link web degli altri
programmi vanno tutti lì, avviandolo se è chiuso.

- **Link degli altri programmi.** {{file:board/osyr/rootfs-overlay/etc/xdg/mimeapps.list}} nomina
  {{file:board/osyr/rootfs-overlay/usr/share/applications/osyr-link.desktop}} come programma per i link `http` e `https`;
  esso esegue `osyr-other-browser --link INDIRIZZO`.
- **`--open INDIRIZZO`** è il modo in cui arrivano le richieste della persona dal lato degli strumenti del browser. Quando il
  browser non si può avviare, il lanciatore dice perché e finisce con 1, e il chiamante risponde `BROWSER_NOT_OPEN`.
- **Una copia già in esecuzione** viene portata davanti e riceve l'indirizzo come nuova scheda tramite l'estensione di
  OSYR, perché il browser è avviato con `--no-remote`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#hand_over}}, [[falken-apps#person-open]]; aspetta fino a `HAND_WAIT`, 8
  secondi, l'host dell'estensione). Se fallisce, un avviso chiede di digitare l'indirizzo nella sua finestra; l'indirizzo
  non viene mai messo negli appunti. `--open` finisce allora con `NOT_HANDED` (4).
- **Un solo lanciatore alla volta** cerca una copia in esecuzione e ne avvia una
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#start_lock}}, un file di blocco nella cartella di
  runtime della sessione), altrimenti due link insieme avvierebbero due copie su un solo profilo.
- **Indirizzi.** Il lanciatore rende prima l'indirizzo puro ASCII
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#ascii_url}}). Il nome dell'host può contenere un trattino
  basso (nomi di una rete di casa), e una `@` è rifiutata solo prima della fine dell'host, non più avanti nel percorso o nella query.
- **La modalità silenziosa** (la persona ha parlato da un'altra finestra) imposta `OSYR_OTHER_BROWSER_STAY`: il browser
  viene avviato o riceve l'indirizzo senza spostare la persona.

### Chiuderlo in ordine, così che le sue finestre tornino {#other-browser-quit}

*Novità della v0.75.0.* OSYR Browser riapre all'avvio le finestre e le schede dell'ultima volta, a meno che la
persona lo disattivi nelle sue impostazioni. Uscire dalla sessione o spegnere il computer lo guastava: ogni programma riceveva SIGTERM (il segnale che chiede a un
programma di terminare) nello stesso momento, e Firefox ESR 153 ne muore subito, senza annotare le finestre aperte.
Quando le sue finestre vengono chiuse una dopo l'altra, termina da sé e le salva tutte. OSYR perciò chiude le sue finestre
prima che la sessione finisca, in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#quit_in_order}}:

1. trova la copia in esecuzione propria della persona (`_ours`: il suo processo, questo profilo, il programma in `/usr/lib/osyr-browser`). Se non c'è ritorna subito;
2. legge se le ultime finestre devono tornare (`reopens`: sì, a meno che il `prefs.js` del profilo, che non scrive mai, dica
   altro) e, in tal caso, tiene in memoria l'ultimo salvataggio che il browser ha fatto di esse (`recovery.jsonlz4`);
3. chiede a sway di chiudere ogni finestra di quel processo, e aspetta finché continuano a chiudersi (se sway non c'è già
   più, OSYR Browser si sta chiudendo da sé, e SIGTERM arriva solo dopo 5 secondi, `NO_SCREEN`);
4. se nessuna finestra si chiude per 3 secondi (`STUCK`), di solito perché una pagina chiede «abbandonare la pagina?», invia
   SIGTERM, e {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#put_back}} rimette il salvataggio del
   passo 2 al posto di uno successivo che ha solo le finestre rimaste. Ciò che è cambiato dopo quel salvataggio manca. Per
   una persona che **non** riapre le finestre lo chiede una seconda volta prima di SIGTERM, perché dopo una fine non pulita
   OSYR Browser riporterebbe finestre che ha scelto di non vedere;
5. aspetta al massimo 15 secondi in tutto (`QUIT_WAIT`) e non invia mai SIGKILL. Il log riceve una sola riga, solo con
   codici e conteggi.

Tre momenti lo chiamano:

| Quando | Chi lo chiama |
| --- | --- |
| «Log out» | `osyr-logout`, prima che sway termini ([[login-and-session#logout]]) |
| il desktop è terminato in un altro modo | `osyr-session`, prima di uscire |
| il computer viene spento o riavviato, comunque sia stato chiesto | l'unità {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-other-browser-quit@.service}} |

L'unità gira come la persona, non come root, e fa il suo lavoro quando viene **fermata**
(`ExecStop=osyr-other-browser --quit`, `TimeoutStopSec=20`). Il gestore utente di ogni persona che accede ne porta con sé
una ({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-other-browser.conf}}). Il resto è solo un
ordine. systemd ferma le cose nell'ordine inverso a quello in cui le avvia, quindi l'unità parte dopo
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-session-end.target}}, e ogni sessione di accesso
({{file:board/osyr/rootfs-overlay/etc/systemd/system/session-.scope.d/osyr-session-end.conf}}) e ogni console di testo
viene prima di quel target. Allo spegnimento OSYR Browser viene chiuso per primo, mentre sway è ancora in esecuzione, e le
sessioni vengono fermate dopo.

**Raccogliere di nuovo le finestre.** Al successivo avvio OSYR Browser apre ogni finestra sul desktop che la persona sta
guardando in quel momento. `launch` chiede a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#restores}}
prima di avviare il browser: torneranno delle finestre, per l'impostazione o perché l'ultima fine non è stata pulita? Se
sì, `place` continua dopo la prima finestra finché non ne arriva nessuna per 4 secondi (`SETTLE`), al massimo 20 secondi in
tutto, e sposta ciascuna, una volta, sul desktop del browser. Una finestra che la persona poi porta altrove resta lì.

Riaprire le finestre è un valore predefinito della compilazione di OSYR, non una politica: la persona può disattivarlo, e
OSYR non scrive mai l'impostazione. Le altre finestre
del desktop, quelle proprie di OSYR, hanno un loro modo di tornare ([[desktop#restore]]). Dalla v0.76.0 `osyr ui restore` avvia anche il browser all'accesso se era aperto; un lanciatore avviato dal ripristino (`OSYR_OTHER_BROWSER_RESTORE`) senza indirizzo non mostra alcun avviso.

## Che cosa non fa {#limits}

- Il box è una comodità, non un muro di sicurezza completo: un programma al suo interno gira come la persona e può modificarne i documenti.
  Non può raggiungere il bus della sessione, il socket di controllo di sway né il server audio della sessione, ma può aprire una finestra che
  somiglia a quelle di OSYR (sway non vi disegna alcun segno), e i programmi X11 del box non sono tenuti separati tra loro.
- Git eseguito fuori dal box in una cartella in cui un programma del box poteva scrivere esegue ciò che quel programma ha messo in `.git/config` o
  nei suoi hook; `docs/SECURITY.md`, sezione 4, ha l'elenco completo di ciò che il box può e non può fare.
- `osyr app type` non può sapere se una finestra chiede un segreto se non dal titolo.
- I programmi nel box non vengono aggiornati dall'aggiornamento di OSYR ([[updates]]); lo fa `osyr box update`, e solo quando richiesto.
- Quando una finestra del browser non si è chiusa in tempo, le sue finestre tornano com'erano all'ultimo
  salvataggio del browser, non all'ultimo secondo; e se non termina entro i 15 secondi, OSYR non aspetta oltre.
- Una correzione di sicurezza del browser arriva a un computer solo con una nuova immagine di OSYR; fino ad allora c'è solo l'avviso sulla sua età.
- L'assistente legge una pagina del browser o vi agisce solo con il sì della persona ([[falken-apps#grants]]).
