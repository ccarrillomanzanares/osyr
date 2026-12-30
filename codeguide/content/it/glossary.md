---
id: glossary
title: Glossario
summary: Le parole che questa guida usa, ciascuna spiegata in una o due frasi, con il capitolo in cui conta di più.
commit: c938481d
---

Ogni termine ha un'ancora propria, così un capitolo può rimandarvi con `[[glossary#term]]`. I termini sono in ordine alfabetico
(secondo l'inglese). Alcune parole in OSYR hanno due significati (slot, spazio, manifest, token, guardia); le loro voci li dicono entrambi.

### File .osyr-new {#osyr-new}

Un file lasciato accanto a uno che la persona ha modificato, quando un aggiornamento lo ha cambiato a sua volta: la versione della persona resta al suo posto e la
nuova aspetta come `<file>.osyr-new` perché la persona le confronti. Vedi [[updates#code]].

### Unione degli account {#account-merge}

Portare le persone, le password e gli amministratori dell'altro slot di sistema nei file degli account di questo slot, così che entrambi
gli slot conoscano le stesse persone. Avviene prima di qualsiasi accesso al prossimo avvio, e prima che un aggiornamento dell'immagine scriva l'altro
slot. Vedi [[updates#accounts-merge]].

### Amministratore {#administrator}

Una persona che è anche nel gruppo `wheel`. Solo un amministratore aggiunge e rimuove persone, aggiorna il sistema e
cambia i modelli. Vedi [[people-and-homes#roles]].

### age {#age}

Un piccolo formato standard di cifratura dei file. Il portachiavi delle password di OSYR è un file age sigillato con la password principale, così
si può aprire con il normale programma `age` su qualsiasi computer. Vedi [[everyday-tools#passwords]].

### argon2id {#argon2id}

Una funzione che trasforma una password in una chiave lentamente e con molta memoria, di proposito, così che indovinare le password
costi tempo. OSYR la usa per le chiavi della cartella personale e per il disco. Vedi [[people-and-homes#key-file]].

### Turno da lontano {#away-turn}

Una richiesta fatta mentre la persona non era nella finestra della chat (premi per parlare, modalità conversazione o prompt flottante
sopra un'altra finestra). In essa le applicazioni non cambiano alcun desktop né alcun fuoco, a meno che la persona abbia chiesto di vedere qualcosa,
e le domande vanno al prompt flottante. Vedi [[voice-anywhere#away]].

### Intercalare d'ascolto {#backchannel}

Un suono di chi ascolta o una parola di «vai avanti» (`mhm`, `uh huh`, `got it`). Nella modalità conversazione, una frase fatta solo di queste parole viene lasciata cadere in silenzio, a meno che l'assistente non abbia appena fatto una domanda. Vedi [[voice#talk]].

### baresip {#baresip}

Un piccolo programma telefonico SIP. Le normali chiamate telefoniche di OSYR (`osyr call` con un account di un fornitore) passano da lui. Vedi
[[calls#sip]].

### bash {#bash}

La shell: il programma che legge i comandi digitati in un terminale e li esegue. Vedi [[desktop#editkeys]].

### Bind mount {#bind-mount}

Far apparire la stessa cartella in un secondo percorso. OSYR lo usa per mostrare le cartelle conservate nella `/home` cifrata (chiavi wifi,
associazioni Bluetooth) nei loro posti abituali sotto `/var`. Vedi [[boot-and-slots#privstate]].

### Il box {#box}

Il container di ogni persona con dentro Debian, dove i programmi aggiuntivi si installano con gli strumenti di Debian, dato che OSYR
stesso non ha un gestore di pacchetti. Vedi [[the-box]].

### Incolla delimitato {#bracketed-paste}

Il terminale segna dove un testo incollato comincia e finisce, così un programma lo distingue dalla digitazione e
un'interruzione di riga al suo interno non invia né esegue nulla. Vedi [[desktop#editkeys]].

### btusb {#btusb}

Il driver del kernel degli adattatori Bluetooth USB. Su un computer noto per perdere l'adattatore dopo la sospensione, OSYR lo scarica prima di dormire, lo ricarica dopo, e lo ricarica come primo passo di un recupero. Non ancora pubblicato. Vedi [[everyday-tools#bt-recover]].

### Buildroot {#buildroot}

Uno strumento che compila un kernel Linux e un insieme scelto di programmi in un'unica immagine disco. L'intero sistema di OSYR è costruito
con esso. Vedi [[build-and-image]].

### cage {#cage}

Un display grafico minimo che mostra un programma a tutto schermo. La schermata di accesso gira al suo interno. Vedi
[[login-and-session#terms]].

### Scheda della chiamata {#call-card}

Una chiave di lunga durata di un OSYR che un altro OSYR conserva, così i due possono chiamarsi senza inviare ogni volta un link.
Vedi [[calls]].

### Capacità {#capability}

Una cosa che un'applicazione Falken sa fare ("aggiungi una nota", "invia una mail"), dichiarata con il suo rischio (`read`, `create`,
`modify`, `delete`, `send`, `spend`). In base al rischio l'host decide se si chiede alla persona. Vedi
[[falken-apps#capabilities]].

### Codice di controllo {#check-code}

Quattro piccole immagini (emoji) che entrambi gli schermi mostrano durante una chiamata privata. Se le due persone vedono le stesse quattro, nessuno
si trova in mezzo alla chiamata. Vedi [[calls#handshake]].

### Classificatore {#classifier}

Il codice che legge un comando di shell che l'assistente vuole eseguire e lo classifica come `pass` (solo legge), `confirm` (chiedere alla
persona) o `block` (mai eseguito). Vedi [[guards#classifier]].

### Saturazione {#clipping}

Fotogrammi del microfono che raggiungono il fondo scala, così che il suono viene tagliato. Quando sono troppi, OSYR abbassa il guadagno del microfono di un passo e misura di nuovo. Vedi [[voice#miclevel]].

### Cohere Transcribe {#cohere-transcribe}

Il modello di riconoscimento vocale che usa OSYR (Cohere Transcribe 2.0 Nano), eseguito sul computer dal server di llama.cpp `asr-server`. Non capisce il catalano. Vedi [[voice#pieces]].

### Compositor {#compositor}

Il programma che dispone le finestre e disegna lo schermo in un desktop Wayland. Su OSYR è sway. Vedi
[[desktop]].

### Token di conferma {#confirmation-token}

Un breve codice che un comando dà con `CONFIRM_REQUIRED` invece di fare qualcosa che elimina, sostituisce o invia. Il
comando viene eseguito solo quando richiamato con `--confirm` e quel token, che la chat aggiunge dopo che la persona dice sì;
il modello non lo vede mai. Vedi [[osyr-cli#confirm]].

### Container {#container}

Un insieme di programmi che vedono la propria copia dei file del sistema condividendo il kernel del computer. OSYR usa i
container per il box e per le sessioni di prova del benchmark. Vedi [[the-box]].

### Contesto {#context}

Quanto testo (contato in token) un modello linguistico può accogliere in una volta: la conversazione, le istruzioni e gli
strumenti devono starci tutti. Vedi [[model-server]] e [[assistant#turn]].

### defconfig {#defconfig}

Il file di Buildroot con le opzioni scelte (`configs/osyr_x86_64_defconfig`): l'architettura, il kernel, i pacchetti e
la struttura dell'immagine. Vedi [[build-and-image#defconfig]].

### Desktop (scrivania) {#desk}

Uno degli spazi di lavoro di sway (Super+1 a Super+5), ciascuno su uno schermo. `osyr app move` e `osyr app run --desktop` indicano un desktop con il suo numero, con un altro già esistente o con il nome di uno schermo. Novità della v0.72.0. Vedi [[the-box]].

### Nota del disco {#disk-note}

Un piccolo file in `/run/osyr-disks` che il montaggio automatico scrive su una chiavetta o un disco che ha aperto, di root e di un gruppo, modo 0640, con un campo `disk`. Novità della v0.72.0. Vedi [[everyday-tools#disk]].

### Sostituti di prova {#doubles}

Piccoli programmi usati dai test che prendono il posto di quelli veri (`iwctl`, `systemctl`, la batteria...) e rispondono nello
stesso formato, così il codice si può testare senza l'hardware. Vedi [[tests-and-bench#doubles]].

### Embedding {#embedding}

Un elenco di numeri che rappresenta il significato di un pezzo di testo, così si possono trovare testi di significato simile. OSYR
esegue un piccolo modello di embedding per la sua ricerca nei documenti. Vedi [[model-server#others]].

### ESP {#esp}

La partizione di sistema EFI: la piccola partizione FAT, la prima di un disco installato, che contiene GRUB, il suo menu e
`grubenv`. Vedi [[boot-and-slots#layouts]].

### espeak {#espeak}

Un piccolo programma vocale dal suono robotico, usato quando una lingua non ha una voce Piper e per la voce veloce. Vedi
[[voice#pieces]].

### Albero esterno {#external-tree}

Il modo di Buildroot di tenere i pacchetti e le impostazioni di un progetto fuori da Buildroot (`BR2_EXTERNAL`). Questo repository ne è
uno. Vedi [[build-and-image]].

### Password di fabbrica {#factory-password}

La password nota `osyr` che l'immagine fornisce per i suoi account `osyr` e `root`. OSYR ne chiede il cambio al
primo avvio e avvisa finché è in vigore. Vedi [[install-and-first-start#factory]].

### faillock {#faillock}

Il modulo PAM che blocca un account per un po' dopo troppe password sbagliate. Vedi [[login-and-session#pam]].

### Applicazione Falken {#falken-application}

Una delle applicazioni proprie di OSYR (Note, Agenda, Mail, il browser...). Non ha schermo e non chiede nulla: dichiara
solo le sue capacità, e l'host fa le domande, i controlli e le visualizzazioni. Falken è un progetto aperto separato di cui
OSYR porta una copia. Vedi [[falken-apps]].

### Famiglia {#family}

Nel benchmark, una situazione che l'assistente deve gestire, scritta come file TOML: lo stato iniziale, ciò che dice la persona
(in più formulazioni e lingue) e ciò che deve essere vero dopo. Vedi [[tests-and-bench#family]].

### Errore di file {#file-error}

Il codice di risultato `FILE_ERROR`: un errore del sistema operativo su un file o una cartella della persona, detto in parole semplici. Un programma mancante o un file di OSYR mancante resta `INTERNAL_ERROR` (lo decide `persons_file_error`). Novità della v0.72.0. Vedi [[osyr-cli]].

### Aggiornamento file per file {#file-by-file}

Un aggiornamento dell'immagine che costruisce il nuovo sistema dai file che il computer ha già e scarica solo quelli che sono
cambiati, tutti controllati rispetto a un elenco firmato. Vedi [[updates#file-by-file]].

### Prompt flottante {#floating-prompt}

La piccola finestra che Super+A apre sopra qualsiasi altra, dove la persona scrive all'assistente e legge le sue risposte, per
quando non può parlare o sentire. È la conversazione stessa della chat, e la barra mostra `● ASK` finché è aperta. Vedi
[[voice-anywhere#prompt]].

### foot {#foot}

Un programma di terminale. OSYR lo usa per il suo terminale, per il testo della schermata di accesso e per le viste di Falken. Vedi
[[login-and-session#terms]].

### Finestra davanti fissata {#front-window-freeze}

La finestra davanti si legge una volta all'inizio di una richiesta e si passa in `OSYR_FRONT_WINDOW`, così che un programma aperto nel frattempo non venga scambiato per essa. Novità della v0.72.0. Vedi [[voice-anywhere]].

### fscrypt {#fscrypt}

La cifratura del kernel Linux per singole cartelle. La cartella personale di ogni persona è una cartella fscrypt con la sua chiave. Vedi
[[people-and-homes#two-layers]].

### genimage {#genimage}

Lo strumento che mette insieme le partizioni costruite in un'unica immagine disco, seguendo `board/osyr/genimage.cfg`. Vedi
[[build-and-image]].

### GGUF {#gguf}

Il formato di file dei modelli linguistici che llama-server carica (file `.gguf`). Vedi [[model-server]].

### greetd {#greetd}

Un piccolo programma che esegue una schermata di accesso e avvia la sessione della persona che ha effettuato l'accesso. La schermata di accesso di OSYR gira
sotto di lui. Vedi [[when-you-log-in]].

### Greeter {#greeter}

Il programma della schermata di accesso vero e proprio, che chiede a greetd di far accedere una persona. Quello di OSYR è `osyr-greeter`. Vedi
[[login-and-session#greeter]].

### GRUB {#grub}

Il boot loader: il primo programma che il computer esegue dal disco. Sceglie quale slot di sistema avviare e ne carica
il kernel. Vedi [[boot-and-slots#grub]].

### grubenv {#grubenv}

Un file di 1.024 byte accanto al menu di GRUB dove GRUB conserva le impostazioni tra un avvio e l'altro. OSYR ne tiene due: `slot`, il sistema
buono, e `try`, un sistema da avviare una volta in prova. Vedi [[boot-and-slots#grub]].

### Guardia {#guard}

Codice fisso che il modello non può saltare. Nell'assistente, le guardie decidono se una chiamata dello strumento viene eseguita, chiede alla persona
o viene rifiutata ([[guards]]). La **guardia del modello**, `osyr-llama-guard`, è l'unica porta verso il server del modello locale
([[model-server#guard]]).

### Famiglia riservata {#held-out}

Una famiglia del benchmark le cui conversazioni non sono mai usate per addestrare un modello (`split = "heldout"`), così un punteggio su di essa
misura ciò che il modello sa fare, non ciò che ricorda. Vedi [[tests-and-bench#family]].

### Suggerimento {#hint}

Il prossimo passo suggerito, in una riga, in ogni risposta di `osyr`. Il modello lo segue, quindi i suggerimenti sono scritti con cura. Vedi
[[osyr-cli#result]].

### Rifiuto del salto {#hop-refusal}

Il rifiuto dell'assistente di aprire un'altra applicazione finché una già aperta per questo messaggio non ha ancora visto chiamare nessuno dei suoi strumenti. Il risultato è `APP_NOT_OPENED`, che nomina l'applicazione aperta. Non ancora pubblicato. Vedi [[assistant#hops]].

### Host {#host}

In Falken, la parte del sistema operativo che avvia le applicazioni e fa tutto ciò che sta intorno a una capacità:
chiedere, controllare dopo, registrare, mostrare le viste e annullare. Vedi [[falken-apps#host]].

### ICE {#ice}

La parte di WebRTC che trova un percorso di rete tra due computer, provando prima gli indirizzi diretti e per ultimo un relay.
Vedi [[calls#who]].

### initramfs {#initramfs}

Un piccolo primo sistema che molte versioni di Linux avviano prima di quello vero, per trovare e sbloccare il disco. OSYR non ne ha:
il suo kernel trova da solo la partizione di root. Vedi [[boot-and-slots]].

### Disco installato {#installed-disk}

Un computer su cui `osyr-install` ha messo OSYR sul suo disco, con due slot di sistema e `/home`. Solo un disco installato
ha gli aggiornamenti dell'immagine e le cartelle personali cifrate. Confronta [[glossary#stick]]. Vedi [[install-and-first-start]].

### Codice di invito {#invite-code}

Un breve codice, valido per qualche minuto, che permette a un nuovo dispositivo di unirsi alla sincronizzazione di una persona. Vedi [[sync-and-sharing#pairing]].

### File della chiave {#key-file}

Un piccolo file JSON per persona, tenuto da root sul volume `/home` cifrato, che contiene la chiave della cartella personale della persona sigillata
dalla password e dalla frase di recupero. Vedi [[people-and-homes#key-file]].

### Frammento del kernel {#kernel-fragment}

Il breve file `board/osyr/kernel/osyr.fragment` che elenca solo le opzioni del kernel che OSYR cambia, con una motivazione accanto a
ciascuna. Vedi [[build-and-image#kernel]].

### KVM {#kvm}

Il supporto del kernel per eseguire una macchina virtuale a velocità quasi piena. Il QEMU del server di build non ce l'ha, quindi i test
dell'immagine lì sono lenti. Vedi [[tests-and-bench#qemu]].

### Superficie layer {#layer-surface}

Una superficie Wayland che non è una finestra ordinaria: un programma la mette sopra o accanto alle finestre, come una
barra o un elenco in mezzo allo schermo. Vedi [[desktop#switcher]].

### Linger {#linger}

Un'impostazione di systemd che mantiene in esecuzione i servizi di una persona dopo che ha terminato la sessione. OSYR la rimuove a ogni avvio, dato che
terrebbe aperta una cartella personale. Vedi [[people-and-homes]].

### llama-server {#llama-server}

Il programma del progetto llama.cpp che esegue un modello linguistico e risponde via HTTP. Il modello locale di OSYR gira
al suo interno, dietro la guardia del modello. Vedi [[model-server]].

### Modello locale {#local-model}

Il modello linguistico che gira sul processore stesso del computer, così nulla esce dal computer. L'altro tipo di fornitore
è uno remoto. Vedi [[assistant#providers]].

### logind {#logind}

La parte di systemd che sa chi ha effettuato l'accesso, su quale schermo, e dà alla persona attiva la tastiera, l'audio
e la scheda grafica.

### LUKS {#luks}

Il formato standard di Linux per una partizione di disco cifrata (OSYR usa la versione 2, LUKS2). Un OSYR installato può mettere
`/home` in una, aperta con la passphrase di avvio o la chiave di recupero. Vedi [[install-and-first-start#diskcrypt]].

### mako {#mako}

Il programma che mostra le notifiche sul desktop. Vedi [[desktop#notify]].

### Manifest {#manifest}

Due cose in OSYR. Il **manifest dell'immagine** è il piccolo file di testo firmato che descrive una versione pubblicata (il suo
commit, le dimensioni, gli hash e la data di scadenza); vedi [[updates#image-trust]]. Un **manifest Falken** è il file `.json` che
installa un'applicazione (il suo nome, la descrizione e il comando); vedi [[falken-apps#mcp]].

### MCP {#mcp}

Model Context Protocol: un modo standard in cui un programma offre strumenti a un assistente. Ogni applicazione Falken è un
server MCP che parla sul suo input e output standard. Vedi [[falken-apps#mcp]].

### Famiglia solo di misura {#measure-only}

Una famiglia del benchmark usata solo per misurare, mai per addestrare, qualunque cosa dica un altro file (quelle in francese, catalano, tedesco,
italiano e portoghese). È sempre riservata. Vedi [[tests-and-bench#family]].

### Aiuto multimediale {#media-helper}

`osyr-call-rtc`, il programma C++ che porta la voce e il video di una chiamata privata con WebRTC e sigilla ogni frame.
Vedi [[calls#helper]].

### micpick {#micpick}

Il modulo `micpick.py`: l'unico posto che decide da quale microfono registra ogni ascolto di OSYR (quello scelto, altrimenti una cuffia Bluetooth, altrimenti quello predefinito), fissato per tutta la sessione. Novità della v0.72.0. Vedi [[everyday-tools]].

### MTP {#mtp}

La modalità di trasferimento file di telefoni e fotocamere collegati con il cavo. OSYR non la supporta: un telefono in quella modalità non si apre come disco, e `osyr disk list` lo dice e rimanda a `osyr share` o a una chiavetta USB. Vedi [[everyday-tools#disk]].

### must_change {#must-change}

Un flag nel file della chiave di una persona, impostato quando un amministratore ha scelto la password (`osyr people add`, `osyr people
password`). Al prossimo accesso la persona deve scegliere una password diversa e ottiene una nuova frase di recupero; la stessa
scrittura cancella il flag. Vedi [[people-and-homes#must-change]].

### nftables {#nftables}

Il filtro di pacchetti di Linux. Il firewall di OSYR è un insieme di regole nftables che lascia uscire tutto e entrare solo le risposte. Vedi
[[security-hardening#firewall]].

### OSYR Browser {#osyr-browser}

Il browser web di OSYR: una compilazione propria del codice di Firefox, inclusa nel sistema (app id `osyr-browser`) e
aggiornata solo con un aggiornamento dell'immagine. Vedi [[falken-apps#firefox]] e [[the-box#other-browser]].

### Overlay {#overlay}

La cartella `board/osyr/rootfs-overlay/`: i file propri di OSYR (script, impostazioni, unità, il codice di `osyr`) copiati così
come sono sopra il sistema costruito. Gli aggiornamenti del codice sostituiscono questi file. Vedi [[build-and-image#overlay]].

### PAM {#pam}

Pluggable Authentication Modules: la libreria Linux che i programmi di accesso usano per controllare una password e aprire una sessione,
seguendo un elenco di passi scritto in `/etc/pam.d/`. Vedi [[when-you-log-in#pam]].

### PARTUUID {#partuuid}

Il nome di una partizione fatto dalla firma del disco e dal numero della partizione. Al kernel si dice di trovare la sua root con esso
(`root=PARTUUID=...-02` per lo slot A). Vedi [[boot-and-slots#grub]].

### Persona {#person}

Un account del computer nel gruppo `osyr-people`, con una cartella personale che solo lei può aprire. Vedi
[[people-and-homes#roles]].

### Posizione (place) {#place}

Il campo del risultato di un'applicazione che dice dove si trova davvero la sua finestra (desktop e schermo), letto dall'albero di sway e mai supposto. Novità della v0.72.0. Vedi [[the-box]].

### Piper {#piper}

Le voci dal suono naturale con cui parla OSYR, eseguite dal programma sherpa-onnx. Vedi [[voice#pieces]].

### PipeWire {#pipewire}

Il server audio: ogni registrazione e riproduzione passa da lui. Vedi [[voice#pieces]].

### PKCS#11 {#pkcs11}

Un'interfaccia standard con cui un programma usa una chiave tenuta da altri. OSYR Browser si identifica con un
certificato personale tramite un modulo PKCS#11 di OSYR, mentre la chiave resta nel vault delle password. Vedi
[[everyday-tools#passwords]].

### PL1 {#pl1}

Il nome che Intel dà al limite di potenza sostenuta di un processore: quanti watt può assorbire a lungo. Molti portatili lo hanno più basso di quanto il processore permetta; `osyr sys power limit` può alzarlo. Vedi [[diagnostics#power-limit]].

### podman {#podman}

Il programma che esegue i container come la persona, senza root. Il box lo usa. Vedi [[the-box]].

### powercap e RAPL {#powercap}

L'interfaccia del kernel (`/sys/class/powercap`, con i domini RAPL di Intel) per leggere e impostare i limiti di potenza di un processore. OSYR vi scrive solo il limite a lungo termine; un computer che non l'ha (una macchina virtuale, un processore AMD) risponde `POWER_LIMIT_UNSUPPORTED`. Vedi [[diagnostics#power-limit]].

### Chiamata privata {#private-call}

Una chiamata tra OSYR, o con chiunque apra un link in un browser, senza numero di telefono e senza account. È
cifrata end-to-end: il server delle chiamate presenta soltanto i due lati. Vedi [[calls]].

### Privstate {#privstate}

Le cartelle personali del sistema (chiavi wifi, associazioni Bluetooth, crontab, il journal, i prompt salvati del modello) tenute
in un archivio sulla `/home` cifrata e montate con bind mount al loro posto a ogni avvio. Vedi [[boot-and-slots#privstate]].

### Segnalazione di problema {#problem-report}

Il pacchetto di registri e risultati di test che `osyr-diag` impacchetta e, dopo che la persona dice sì, invia al ricevitore
del progetto. Esclude chiavi e password wifi, e dalle applicazioni prende solo conteggi, mai una nota o una
mail. Vedi [[diagnostics#diag]].

### Testa del prompt {#prompt-head}

L'inizio del prompt fisso della chat, fino al primo strumento di applicazione, salvato come stato a sé (`head-u<uid>-<hash>.bin`) accanto al prompt intero. Novità della v0.72.0. Vedi [[assistant#saved-states]].

### Protettore {#protector}

La chiave della cartella personale sigillata con un solo segreto (la password o la frase di recupero). Un file della chiave ne contiene uno di ciascun tipo. Vedi
[[people-and-homes#key-file]].

### Fornitore {#provider}

Un server che risponde alle richieste di chat dell'assistente: il modello locale, o un server remoto che la persona ha aggiunto. Vedi
[[assistant#providers]].

### QEMU {#qemu}

Un programma che finge di essere un intero computer. I test dell'immagine di OSYR avviano l'immagine al suo interno. Vedi
[[tests-and-bench#qemu]].

### Chiamata silenziosa {#quiet-call}

Una chiamata a uno strumento di un'applicazione che si limita a leggere e dà ogni volta la stessa risposta, e non legge né il mondo aperto né lo schermo. Non conta come una modifica, e se è ripetuta uguale al modello si dice «Same as before». Non ancora pubblicato. Vedi [[assistant#same-as-before]].

### readline {#readline}

La libreria con cui bash e altri programmi leggono una riga digitata: spostarsi al suo interno, cronologia, annulla. Vedi
[[desktop#editkeys]].

### Chiave di recupero {#recovery-key}

La seconda chiave del volume `/home` cifrato, mostrata una volta dall'installatore. Apre il disco all'avvio quando la
passphrase di avvio è andata persa. Non è la stessa cosa della frase di recupero di una persona. Vedi [[install-and-first-start]].

### Frase di recupero {#recovery-phrase}

Quattordici gruppi di quattro caratteri, mostrati una volta quando si crea una persona, che aprono la cartella personale della persona quando la password
è dimenticata. La frase che un amministratore vede quando aggiunge o reimposta una persona è temporanea: al primo
accesso della persona viene sostituita da una nuova frase tutta sua e smette di funzionare. Vedi [[people-and-homes#recovery]] e
[[people-and-homes#must-change]].

### Codice di risultato {#result-code}

La parola inglese stabile con cui risponde ogni comando `osyr`, come `OK`, `NET_NO_LINK` o `CONFIRM_REQUIRED`. Gli script e
il modello agiscono su di essa, non sulla formulazione. Vedi [[osyr-cli#result]].

### Ripristino della versione precedente (rollback) {#rollback}

Tornare al sistema nell'altro slot dopo un aggiornamento dell'immagine (`osyr update image rollback`), o rimettere a posto i
file dell'ultimo aggiornamento del codice (`osyr update code rollback`). Vedi [[updates#trial]].

### Rootless {#rootless}

Si dice dei container che girano come una persona normale, non come root. Hanno bisogno di intervalli di id utente liberi, conservati in
`/etc/subuid` e `/etc/subgid`. Vedi [[the-box]].

### Disposizione degli schermi {#screen-layout}

Ciò che OSYR ricorda di un insieme di schermi collegati: quali sono accesi, la loro modalità, scala, rotazione e posizione, e quali
desktop stanno su quale. Viene rimessa a posto all'accesso e quando uno schermo viene collegato o rimosso. Vedi [[desktop#screens]].

### Sigillato {#sealed}

Cifrato in modo che solo chi possiede una chiave possa aprirlo, e che qualsiasi modifica venga notata. Gli elementi della sincronizzazione, la segnalazione delle
chiamate e le chiavi della cartella personale sono sigillati. Vedi [[sync-and-sharing#keys]].

### seccomp {#seccomp}

Un filtro del kernel che limita quali chiamate di sistema un programma può fare. Le sessioni del benchmark e la schermata di accesso ne usano
uno. Vedi [[tests-and-bench#run]].

### Prompt salvato {#saved-prompt}

Lo stato salvato del prompt fisso della chat: un file `prefix-u<uid>-<hash>.bin` che llama-server scrive e rilegge, così che un avvio non debba rileggere tutto il prompt. Vedi [[model-server#saved-prompts]].

### Secondo modello {#second-model}

Un modello più grande a cui il modello locale può affidare un intero compito (lo strumento `ask_server`), dopo che la persona è d'accordo. Vedi
[[assistant#providers]].

### Contesto di sicurezza {#security-context}

Un protocollo Wayland con cui un compositor come sway segna come in gabbia (sandboxed) i programmi che si collegano attraverso un socket, e nasconde loro i
protocolli che agiscono su tutto il desktop (scrivere al posto della persona, copiare lo schermo,
gli appunti senza il fuoco). I programmi del box ricevono un socket così. Vedi [[the-box#view]].

### Chiavi del mittente {#sender-keys}

In una chiamata di gruppo, le chiavi con cui ogni membro sigilla la propria voce. Cambiano quando qualcuno entra o esce. Vedi
[[calls#group]].

### setuid {#setuid}

Un contrassegno su un programma che lo fa girare con i diritti del suo proprietario (di solito root) chiunque lo avvii; setgid fa lo stesso
per il gruppo. OSYR ne tiene un elenco breve e chiuso. Vedi [[security-hardening#setuid]].

### Codice di configurazione {#setup-code}

Un codice monouso che l'amministratore del server di sincronizzazione crea per lo spazio di una persona; il primo dispositivo della persona si unisce con esso.
Vedi [[sync-and-sharing#pairing]].

### SFU {#sfu}

Selective forwarding unit: un server che riceve il flusso multimediale sigillato di ogni membro in una chiamata di gruppo e lo passa agli
altri, senza alcuna chiave. Quello di OSYR è `osyr-sfu`. Vedi [[calls#group]].

### SIP {#sip}

Il protocollo standard dei fornitori di telefonia via Internet. Le normali chiamate telefoniche di OSYR lo usano. Vedi [[calls#sip]].

### Comando con barra {#slash-command}

Una riga digitata nella chat che inizia con `/` (`/update`, `/report`, `/voice`). La chat la gestisce da sé, senza il
modello. Vedi [[assistant#slash]].

### Slot {#slot}

Per lo più, una delle due copie del sistema su un disco installato, A e B: una gira, un aggiornamento viene scritto nell'
altra ([[boot-and-slots#slots]]). Si usa anche per una conversazione che llama-server tiene in memoria ([[model-server]]),
e per un posto per le chiavi di un volume LUKS ([[install-and-first-start]]).

### Spazio {#space}

Due cose in OSYR. La prima parola dopo `osyr`, un gruppo di comandi correlati come `osyr net` o `osyr people`
([[osyr-cli]]). E l'archivio di una persona sul server di sincronizzazione, con un limite di dimensione ([[sync-and-sharing#server]]).

### Segno di dato vecchio {#stale-mark}

Il file `/var/lib/osyr/accounts-stale` in uno slot di sistema: dice che l'altro slot ha account più recenti, così al prossimo avvio
di questo slot li si unisce per prima cosa. Vedi [[updates#accounts-merge]].

### Passphrase di avvio {#start-up-passphrase}

La passphrase del volume `/home` cifrato, digitata a ogni avvio di un disco installato. È il lucchetto della famiglia;
ogni persona ha comunque la propria password. Vedi [[install-and-first-start]].

### Chiavetta {#stick}

OSYR che gira dalla chiavetta USB su cui è stato scritto: un solo sistema, una persona chiamata `osyr` che accede automaticamente, nessun
aggiornamento dell'immagine. Confronta [[glossary#installed-disk]]. Vedi [[boot-and-slots]].

### STUN {#stun}

Un piccolo servizio che dice a un computer il suo indirizzo di rete pubblico, così una chiamata può provare un percorso diretto. Vedi [[calls#who]].

### sudo {#sudo}

Il programma che esegue un comando come root. Su OSYR un amministratore lo usa con la propria password; alcuni comandi esatti
possono essere eseguiti senza. Vedi [[security-hardening#sudo]].

### sway {#sway}

Il programma che disegna il desktop e le sue finestre (un compositor Wayland). Vedi [[desktop]].

### swayidle e swaylock {#swaylock}

swayidle esegue comandi dopo che il computer è rimasto inattivo; swaylock è la schermata di blocco che avvia. Vedi
[[login-and-session#lock]].

### Passata di pulizia {#sweep}

`osyr-homekey sweep`: rimuove dal kernel la chiave della cartella personale di ogni persona che non ha effettuato l'accesso. Vedi
[[people-and-homes#sweep]].

### sysctl {#sysctl}

Un'impostazione del kernel in esecuzione, come `kernel.kptr_restrict`. OSYR ne imposta un elenco a ogni avvio. Vedi
[[security-hardening#sysctl]].

### Turno contaminato {#tainted-turn}

Un turno in cui l'assistente ha letto testo che qualcun altro può aver scritto (una mail, una pagina web). In un turno contaminato
alcune azioni chiedono di nuovo alla persona anche se ha detto "sempre" prima. Vedi [[when-you-ask]].

### Unione a tre vie {#three-way-merge}

Confrontare la vecchia versione distribuita di un file, la sua nuova versione e la copia sul disco, per capire che cosa ha cambiato la release e che cosa
ha cambiato la persona. Gli aggiornamenti del codice e dell'immagine la usano per le impostazioni. Vedi [[updates#code]].

### Token {#token}

Due cose in OSYR. Un pezzo di parola, l'unità in cui un modello linguistico legge e scrive testo e in cui si
conta il suo contesto ([[model-server]]). E un token di conferma ([[glossary#confirmation-token]]).

### Strumento, chiamata dello strumento {#tool}

Uno strumento è qualcosa che il modello può chiedere di eseguire: il comando `osyr`, la shell, la capacità di un'applicazione Falken. Una chiamata
dello strumento è la richiesta del modello di eseguirne uno; una guardia decide se viene eseguita. Vedi [[assistant#tools]].

### Traccia {#trace}

La riga che ogni strumento di OSYR scrive su ogni esecuzione in `~/.local/state/osyr/tools.log`: che cosa è stato eseguito, come è finito, quanto
ha richiesto, mai ciò che la persona ha digitato. Vedi [[diagnostics#trace]].

### Prova {#trial}

Il primo avvio di una versione di sistema appena installata. Viene mantenuta solo se qualcuno accede e il desktop e il modello
funzionano; altrimenti l'avvio successivo torna alla versione precedente. Vedi [[updates#trial]].

### TURN {#turn-relay}

Un relay di ultima istanza che fa passare il flusso multimediale sigillato di una chiamata quando i due lati non possono raggiungersi direttamente. Vedi
[[calls#turn]].

### Turno {#turn}

Tutto da una domanda della persona alla risposta finale dell'assistente, con tutte le chiamate dello strumento nel mezzo. Vedi
[[assistant#turn]].

### tty1 {#tty1}

La prima console di testo del computer. Su OSYR l'accesso viene mostrato lì, anche quando l'immagine è grafica. Vedi
[[login-and-session#terms]].

### uaccess {#uaccess}

Un'etichetta su un dispositivo (audio, camera, scheda grafica) che dà accesso solo alla persona la cui sessione è attiva sullo
schermo. Vedi [[security-hardening#devices]].

### Variante {#variant}

Una conversazione concreta estratta da una famiglia del benchmark. La variante *n* è sempre la stessa estrazione, così due modelli vengono
confrontati sulle stesse conversazioni. Vedi [[tests-and-bench#family]].

### Verificatore {#verifier}

`bench/verify.py`, che giudica una conversazione del benchmark dallo stato della macchina prima e dopo di essa e dalla conversazione salvata,
mai da ciò che l'assistente afferma. Vedi [[tests-and-bench#verify]].

### Vettore di versioni {#version-vector}

Una piccola tabella "dispositivo: quante modifiche ha fatto", conservata con ogni elemento sincronizzato per capire quale di due versioni è più recente
o se sono in conflitto. Vedi [[sync-and-sharing#cycle]].

### Vista {#view}

Una finestra che mostra alla persona il documento o l'elenco di un'applicazione Falken e si aggiorna da sola; l'assistente riceve solo
un breve riassunto. Vedi [[falken-apps#views]].

### Wayland {#wayland}

Il protocollo tra i programmi e lo schermo nel desktop di OSYR. Vedi [[desktop]].

### WebRTC {#webrtc}

Il modo standard in cui i browser inviano voce e video direttamente tra due computer. Le chiamate private di OSYR lo usano. Vedi
[[calls#who]].

### Finestra davanti {#window-in-front}

La finestra che la persona aveva davanti quando è iniziata una richiesta, registrata dalla chat dagli eventi di fuoco di sway stesso,
mai nominata dal modello. Lo strumento `front` legge solo quella. Vedi [[voice-anywhere#front]].

### WirePlumber {#wireplumber}

Il programma che sceglie i dispositivi audio e ne conserva i volumi per PipeWire. Parte con il gestore della persona; OSYR ripara la sua cartella di stato all'accesso, e uno script di WirePlumber tiene la scatola lontana dal microfono. Vedi [[login-and-session#user-units]].

### X-Wing {#x-wing}

Uno scambio di chiavi che combina il classico X25519 con il post-quantistico ML-KEM-768, così il traffico registrato resta al sicuro
anche contro un futuro computer quantistico. Le chiamate private e l'associazione della sincronizzazione lo usano. Vedi [[calls#handshake]].

### Zona {#zone}

Nelle guardie, il tipo di luogo in cui si trova un percorso (per esempio un luogo nascosto, un file di accesso, un file di sistema), che decide
se l'assistente può leggerlo o scriverlo. Vedi [[guards#zones]].

### zram {#zram}

Spazio di swap che vive in memoria, compresso, così un computer senza partizione di swap può comprimere la memoria poco usata
invece di bloccarsi. Vedi [[boot-and-slots#zram]].
