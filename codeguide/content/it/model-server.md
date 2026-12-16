---
id: model-server
title: Il server del modello locale e la sua guardia
short: Server del modello e guardia
summary: Come llama-server fa girare il modello locale con un account proprio, perché ogni programma lo raggiunge attraverso osyr-llama-guard e come i modelli vengono scelti, scaricati e misurati.
commit: 1bdfbf54
---

## Perché esiste questo pezzo {#why}

L'assistente ([[assistant]]) ha bisogno di un modello di linguaggio, e OSYR ne fa girare uno sul processore del portatile,
così che nulla di ciò che scrivi lasci il computer. Il modello è eseguito da **llama-server**, un programma del progetto llama.cpp.
Carica un file di modello (un file `.gguf`) e risponde via HTTP.

[[glossary#llama-server|llama-server]] è stato fatto per essere usato da una persona sulla propria macchina. Così com'è distribuito, risponde a chiunque si colleghi, e
conserva ciò che ha letto in **slot** (uno slot è una conversazione che ricorda, per non dover rileggere lo stesso
testo). La sua pagina `/slots` restituisce il testo di quelle conversazioni, e altre pagine le salvano o le caricano. Su un
computer con più persone ([[people-and-homes]]) questo è una fuga di dati: la chat di una persona, con le sue note di memoria dentro,
potrebbe essere letta da un'altra.

Perciò OSYR fa due cose. Fa girare llama-server con un account proprio, senza rete e senza vista sulla cartella personale
di nessuno, in ascolto su un socket Unix privato. E davanti mette un piccolo programma, **osyr-llama-guard**, che ne è l'unica
porta. Il resto di questo capitolo mostra entrambe le cose, poi i due server più piccoli (visione ed [[glossary#embedding|embedding]]), poi come un
modello viene scelto, scaricato e misurato.

## Avviare il server: osyr-llama {#start}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-llama}} è uno script di shell. Legge
{{file:board/osyr/rootfs-overlay/etc/osyr/llama.conf}}, ricava le opzioni e finisce eseguendo `llama-server`
(`exec`). Un solo script avvia tre server, scelti dalla sua prima parola: nessuna (il modello dell'agente), `vision` o `embed`.

Che cosa decide, in ordine:

1. **Quale modello.** `MODEL` in `llama.conf` è o un nome di file in `/usr/share/osyr/models` (il modello dell'immagine) o un
   percorso completo (uno scaricato). La funzione `resolve` lo cerca. Se il file manca, lo script lo dice e
   prende il primo `.gguf` che trova che non sia un proiettore di visione. Il proiettore (`MMPROJ`) è il file in più che
   permette a un modello di guardare le immagini.
2. **Quanto contesto.** `CTX=auto` esegue {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/gguf.py}}. Il contesto è
   quanti token (pezzi di parola) il modello riesce a tenere in vista. `gguf.py` legge solo l'intestazione del file del modello
   (`metadata`), calcola quanti byte costa ogni token nella cache (`model_info`) e sceglie ciò che sta nella RAM, dopo aver
   tenuto una riserva per il sistema (`auto_context`). È limitato a 16K token sotto i 12 GiB di RAM e a 32K sopra
   (`RESERVE`, `COMPUTE`, `cap` in quella funzione). Se la chiamata fallisce, lo script usa 16384.
3. **Quanti thread.** Scrivere la risposta è limitato dalla velocità della memoria, perciò `THREADS=auto` è il numero di core
   fisici. Leggere il prompt (`THREADS_BATCH=auto`) usa tutti i thread tranne uno, così il desktop resta reattivo. Un limite
   scelto dalla persona (`CAP_THREADS` in `/etc/osyr/llama-threads.conf`) abbassa entrambi, e il profilo a batteria
   (`/run/osyr/llama-power.conf`) può abbassarli quando il cavo è staccato.
4. **Processore o scheda grafica.** `GPU=off` (il valore predefinito) passa `--device none`. Senza questo, llama-server userebbe
   qualunque scheda trovi, e su una piccola scheda integrata può essere più lento del processore.
5. **Due slot.** Il server dell'agente gira con `-np 2 --kv-unified`: lo slot 0 è quello della chat, lo slot 1 è per tutto il resto
   (vista, diagnosi, consigli, prove dell'hardware), così una richiesta laterale non cancella il prompt della chat già letto. Si usa un
   batch di 512 token (`BATCH`) perché llama-server si accorge di una richiesta annullata solo tra un batch e l'altro; il
   commento nello script riporta la misura che sta dietro a questa scelta.
6. **Un template di chat stabile.** `stable_template` in `gguf.py` riscrive una riga del template di chat di Qwen, così che le
   risposte precedenti siano sempre mostrate nello stesso modo. Senza di esso l'inizio del prompt cambia a ogni messaggio e il
   modello rilegge l'intera conversazione.
7. **Prompt fisso salvato.** La parte fissa del prompt della chat (istruzioni e strumenti) può essere salvata su disco e
   ripristinata, così il primo messaggio non aspetta che venga letta. Lo script lo permette solo quando il computer ha
   una sola persona (`one_person`): il prompt salvato contiene le note di memoria di quella persona e vive fuori dalla sua cartella
   personale cifrata. Con più persone cancella i file salvati, non dà al server una cartella di salvataggio, e la guardia rifiuta sia
   il salvataggio sia il ripristino.

Ogni server riceve `--host <percorso del socket>` (un socket Unix, non una porta) e `--cache-ram 0`. Quest'ultimo spegne la
cache del prompt in memoria del server, che è condivisa da tutte le richieste e permetterebbe di riusare il prompt di una persona per
un'altra. Prima di agganciarsi, `fresh_socket` rimuove un socket lasciato da un server che non è terminato in modo pulito.

## L'account e la sandbox {#units}

L'unità systemd {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama.service}} esegue lo script come
`User=osyr-llama` con `DynamicUser=yes`: systemd crea l'account mentre il servizio gira e nessun file dell'account esiste
su disco. Le altre unità dei modelli usano lo stesso nome, quindi sono un solo account, e quell'account è l'unico che può
aprire i socket dei server.

Le impostazioni dell'unità rendono il server piccolo e cieco:

- `RuntimeDirectory=osyr-llama` con modalità `0700` è la cartella del socket, `/run/osyr-llama/llama.sock`. Solo quell'account
  può entrarci.
- `RestrictAddressFamilies=AF_UNIX` e `IPAddressDeny=any`: il server non ha alcuna rete.
- `ProtectSystem=strict` e `ProtectHome=tmpfs`: il sistema è in sola lettura e `/home` è nascosta. Viene mostrata solo
  `/home/.osyr/models` (i modelli scaricati), in sola lettura (`BindReadOnlyPaths`).
- `DevicePolicy=closed` con `DeviceAllow=char-drm rw`: nessun dispositivo tranne i nodi di rendering delle schede grafiche, nel caso
  `GPU=on`.
- `Nice=5` e `OOMScoreAdjust=500`: l'agente e il desktop vengono prima, e se la memoria finisce il kernel ferma il
  modello, non i tuoi file. Il servizio riparte da solo (`Restart=on-failure`).

## La guardia: osyr-llama-guard {#guard}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-llama-guard}} è un programma Python senza dipendenze oltre alla
libreria standard. Nessun altro può raggiungere llama-server, perciò ogni programma (la chat, i comandi `osyr`, l'indicizzatore
dei documenti) si collega ai socket della guardia in `/run/osyr-llama-guard/`. Quei socket hanno modalità `0666`: chiunque può
collegarsi, è la guardia a decidere che cosa può fare. Systemd li crea e vi resta in ascolto
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.socket}}) e avvia la guardia alla prima
connessione; un programma che si collega prima che la guardia giri semplicemente la aspetta.

La guardia ha una sandbox propria ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-guard.service}}): stesso
account, nessuna chiamata di sistema oltre a quelle ordinarie, `MemoryMax=512M`, nessuna capacità. Legge le richieste di ogni programma
locale, perciò le viene dato il minor potere possibile.

Che cosa fa per ogni richiesta (`Guard.route` e `Guard.take`, e `Server.handle` intorno a loro):

1. **Scopre dal kernel chi sta chiedendo.** Su un socket Unix legge `SO_PEERCRED` (`peer_uid_unix`): il kernel dice
   il numero utente del programma che si collega, e non si può falsificare. La vecchia porta TCP `127.0.0.1:8083` è ancora
   aperta in questa versione per i programmi scritti prima della v0.60; lì la guardia trova il proprietario della connessione in
   `/proc/net/tcp` (`peer_uid_tcp`), e rifiuta root e i proprietari sconosciuti. L'unità del socket dice che questa porta sparisce nella
   versione successiva.
2. **Lascia passare solo i percorsi che OSYR usa.** Gli elenchi sono in `multiuser.py` (`GUARD_PATHS`, `GUARD_GET_PATHS`): `/completion`,
   `/v1/chat/completions`, `/tokenize`, `/props`, `/health`, `/slots`, `/apply-template`, `/v1/models`. Qualunque altra cosa viene
   rifiutata. Vengono rifiutati anche i percorsi con `%`, `//` o `/.`.
3. **Sceglie lo slot da sola.** Il client dice solo di che tipo è la richiesta, nell'intestazione `X-OSYR-Slot` (`chat` o
   `side`; `slot_for` in `multiuser.py`). La guardia imposta `id_slot` ed elimina `id_slot`, `slot_id`, `n` e `n_cmpl`
   dalla richiesta, così un programma non può raggiungere un altro slot.
4. **Cancella uno slot quando cambia chi lo usa.** Se la persona che usa lo slot non è quella che lo ha usato per ultima, la guardia
   cancella lo slot e invia la richiesta con `cache_prompt` falso, così il modello legge dall'inizio. Niente del
   prompt di A viene riusato per B, e il tempo di risposta di B non dice nulla sul testo di A. Uno slot resta con il suo ultimo utente per
   `SLOT_HOLD_SECONDS` (10) dopo una richiesta, così richieste minuscole non possono farlo cambiare continuamente.
5. **Nasconde il testo degli slot.** `GET /slots` riceve risposta dalla guardia stessa, con solo `id` e `is_processing`
   (`slots_answer`).
6. **Limita il salvataggio.** Uno slot può essere salvato o ripristinato solo su un computer con una persona, solo in un file con il nome legato al
   numero di chi chiama (`prefix-u<uid>-<hash>.bin`, `slot_file_ok`), e solo se chi chiama è stato l'ultimo a usare lo slot.
7. **Impone limiti.** `MAX_CONNECTIONS` è 64 e `MAX_PER_UID` è 16, così una persona non può prendersi tutte le connessioni.
   Una richiesta deve arrivare entro `REQUEST_SECONDS` (60), un corpo può essere al massimo `MAX_BODY` (48 MB), e un client che
   smette di leggere per `SEND_SECONDS` (30) viene scollegato; la connessione a llama-server viene chiusa, il che ferma il lavoro al
   batch successivo.
8. **Scrive una riga nel journal** per richiesta: il numero utente, il metodo, il percorso e il risultato. Mai il contenuto.
   Le richieste riuscite a `/health` e `/slots`, che i programmi fanno spesso, non vengono scritte (`QUIET`).

:::why
La guardia esiste perché il punto debole non è il modello ma il server web che lo accompagna, che non era fatto per
distinguere le persone. Rendere privato llama-server e metterci davanti un programma piccolo e rigoroso tiene la regola in codice
che OSYR possiede: il kernel dice chi chiede, e la guardia decide. La guardia continua anche a funzionare se llama-server viene sostituito
da una versione più recente.
:::

Come la raggiungono i client: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/llamaclient.py}} dà ai programmi l'URL
`http://llama.osyr-guard`, un nome che non si risolve mai. Un piccolo gestore di urllib (`GuardHandler`) invia qualunque richiesta per
quel nome al socket Unix della guardia invece che alla rete, così il codice che costruisce richieste HTTP ordinarie non ha dovuto
cambiare. `urlopen(..., kind="chat")` aggiunge l'intestazione dello slot.

## I server di visione e di embedding {#others}

Due server più piccoli girano solo quando servono. Entrambi seguono lo stesso schema: un socket in `/run/osyr-llama-guard/` su cui
systemd resta in ascolto, un processo di guardia con un ruolo, e un server dietro su un socket privato. Quando per un po' non ci sono state
connessioni, la guardia esce e il server si ferma con lei (`StopWhenUnneeded=yes`), liberando la memoria.

| | Visione | Embedding |
| --- | --- | --- |
| Usato da | `/look` e `osyr ai look`: il modello legge una schermata | la ricerca nei documenti (`osyr files search`) e il suo indicizzatore |
| Avviato da | `osyr-llama vision` | `osyr-llama embed` |
| Unità | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-llama-vision.service}}, il suo servizio proxy e il suo socket | {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-embed.service}}, il suo servizio proxy e il suo socket |
| Modello | il modello dell'agente più il suo proiettore | il primo `.gguf` in `/usr/share/osyr/models/embed` |
| Ruolo della guardia | `--role vision`, esce dopo 600 s di inattività | `--role embed`, esce dopo 300 s di inattività |
| Percorsi ammessi | `/completion`, `/v1/chat/completions`, `/health`, `/props` | `/v1/embeddings`, `/embeddings`, `/embedding`, `/tokenize`, `/health` |
| Slot | uno, contesto 8192 | nessuno; quattro brani alla volta, 2 thread, mai la scheda grafica |

Il server di visione esiste perché il server dell'agente possa restare piccolo. Con `VISION=ondemand` (il valore predefinito) il server dell'agente
gira senza il proiettore; il server di visione lo carica solo quando si usa `/look`. I due condividono il file del modello in
memoria (viene letto con `mmap`), quindi il secondo aggiunge solo il proiettore. Il servizio di visione aspetta che il server
risponda a `/health` prima di contare come avviato (`ExecStartPost`), così la guardia non passa una richiesta a un server che
sta ancora caricando.

Il server di embedding trasforma il testo in vettori (elenchi di numeri vicini tra loro per testi di significato simile), ed è
così che la ricerca nei documenti trova i brani. Gira con la priorità più bassa (`Nice=19`, pianificazione a riposo), così l'indicizzazione in
background non rallenta mai la persona né l'agente, e ha una lunga attesa di avvio (300 s) perché su un processore occupato
può servire qualche minuto per caricarsi. La sua guardia non cancella né sceglie slot: è senza stato, e la condivisione è voluta.

## Scegliere e scaricare un modello: osyr ai local {#models}

L'immagine contiene un solo modello piccolo. Uno più grande non sta nella partizione di sistema, perciò i modelli scaricati vivono in
`/home/.osyr/models`, che sopravvive anche agli aggiornamenti dell'immagine. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py}}
è il comando `osyr ai local`:

| Comando | Che cosa fa |
| --- | --- |
| `list` | il modello dell'immagine (chiamato `small`) e ciò che si può scaricare; `*` segna quello in uso |
| `get <id>` | scarica un modello (solo amministratore) |
| `use <id>` | scrive `MODEL` e `MMPROJ` in `llama.conf` e riavvia il servizio (solo amministratore) |
| `remove <id>` | cancella un modello scaricato che non è in uso |

L'elenco dei modelli scaricabili è la tabella `CATALOG`: oggi una sola voce, `large` (un modello Qwen da 35 miliardi di parametri,
circa 23 GB). Ogni file ha il suo indirizzo, la dimensione e lo `sha256`; l'indirizzo è fissato a una sola revisione così il file non può
cambiare sotto il checksum. `ram_gb` è la memoria a partire dalla quale il modello viene offerto.

`get` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/models.py#get}}) controlla prima lo spazio libero, poi chiede
conferma (un token `--confirm download-<id>`, così l'assistente non può avviare un download di 23 GB senza che una persona
sia d'accordo). `fetch` scarica in un file `.part`, lo riprende con una richiesta `Range` se la connessione cade (8 tentativi)
e confronta lo `sha256` prima di rinominare il file. Un checksum sbagliato cancella il file (`MODEL_BAD_CHECKSUM`). `use`
rifiuta un modello che richiede più memoria di quella del computer, a meno che sia dato `--force` (`MODEL_TOO_BIG`).

## Scheda grafica e consigli {#gpu}

`osyr ai gpu on` (`gpu_set` in `models.py`) prova la scheda grafica e la tiene solo se è più veloce:

1. Elenca le schede che llama-server può usare (`gpu_devices`, da `llama-server --list-devices`; AMD e Intel con
   Vulkan).
2. Prende la velocità salvata del processore, oppure la misura.
3. Scrive `GPU=on`, riavvia il modello e lo aspetta (`wait_ready`).
4. Misura di nuovo. Se la scheda non è più veloce per una richiesta semplice (`GPU_SLOWER`), o il modello non parte,
   torna al processore. `--keep` scavalca il primo caso.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/advise.py}} è `osyr ai advise`. `machine` legge la memoria, i
flag del processore (AVX2) e le schede. `measure` invia una richiesta di circa 200 token attraverso la guardia sullo slot
laterale e ricava la velocità di lettura e di scrittura dai tempi di llama-server stesso. `request_seconds` trasforma le velocità
nell'attesa per "una richiesta semplice" (350 token letti, 100 scritti); fino a `FAST` (15 s) è comoda e oltre
`SLOW` (30 s) si raccomanda un modello su un'altra macchina. La funzione `advise` è pura: prende la macchina e la
velocità e restituisce le opzioni (il modello piccolo, quello grande, un modello su un'altra macchina) e quella raccomandata;
non viene cambiato nulla, sceglie la persona. La velocità misurata viene salvata nell'`ai-speed.json` della persona, e la
lettura anticipata della chat ([[assistant]]) la usa.

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-gpu-probe}} è un'altra cosa: chiede se il **display** ha un
vero driver 3D (`osyr-session` lo chiama prima di avviare [[glossary#sway|sway]], vedi [[login-and-session]]), così sway non finisce
per disegnare sul processore di cui il modello ha bisogno. Non tocca il server del modello.

## Che cosa protegge, e che cosa no {#limits}

- Impedisce che i prompt di una persona arrivino a un'altra: grazie al proprietario dello slot e alla cancellazione, al socket privato, al
  testo di `/slots` nascosto e ai nomi dei prompt salvati per persona.
- Non nasconde che il modello è occupato: `is_processing` è mostrato, e la richiesta di un'altra persona aspetta lo
  slot.
- Finché la vecchia porta non sparisce, qualunque programma può ancora collegarsi a `127.0.0.1:8083`; la guardia lo distingue comunque dal
  numero utente, ma è una porta più debole del socket Unix.
