---
id: guards
title: Le guardie: che cosa può eseguire l'assistente e le domande che pone
short: Guardie e domande
summary: Il codice fisso tra il modello e il sistema: il classificatore della shell, i luoghi protetti, la domanda sì/sempre/no, i comandi da amministratore e la strada indietro degli strumenti per i file.
commit: cce617bf
---

## Perché esiste questo pezzo {#why}

L'assistente è un piccolo modello di linguaggio. È utile perché può eseguire comandi, ed è pericoloso per la stessa
ragione: può fraintendere una richiesta, copiare un comando dannoso da una pagina web che ha letto, o semplicemente sbagliarsi. Perciò OSYR mette
**codice fisso** tra il modello e il sistema. Il modello propone; questo codice decide, e l'ultima parola spetta alla persona. Nessuna parte di quella decisione la prende il modello, e il modello non può cambiarla.

Il codice svolge tre compiti:

1. **Classificare** ogni comando della shell prima che venga eseguito: lasciarlo passare, chiedere alla persona o rifiutarlo.
2. **Proteggere i luoghi**: chiavi, password, i file di OSYR stesso e i file letti all'accesso non vengono mai toccati in silenzio.
3. **Tenere una strada indietro**: i file che l'assistente scrive vengono prima salvati, e `osyr files undo` li rimette a posto.

:::why
Il classificatore è un elenco di schemi, e un elenco si può aggirare. Protegge dagli *errori* del modello; non è un
muro contro un attacco deciso. Lo dice la sua stessa intestazione ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}}). I limiti veri vengono da
altrove: la shell gira come la persona, mai come root; root richiede `sudo` e la password della persona; e il sistema
di base viene sostituito per intero dagli aggiornamenti ([[security-hardening]]). L'unica regola che rende sicuro usare l'elenco è: **qualunque cosa il
classificatore non capisce viene chiesta, mai lasciata passare.**
:::

## Dove gira {#where}

Tutto parte da `run_shell` in {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat#run_shell}}, la funzione dietro lo
strumento `shell` dell'assistente ([[assistant]]). In ordine:

1. `shellguard.classify()` dà un verdetto.
2. Un blocco viene restituito al modello come errore con un suggerimento; non gira nulla.
3. Se il contenuto di un file andrebbe a un fornitore remoto, prima si chiede alla persona.
4. Un verdetto "confirm" viene confrontato con i permessi salvati; se nessuno corrisponde, si chiede alla persona.
5. Se una parte del comando usa `sudo`, si verifica la password (`security.verify`).
6. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py#run}} esegue il comando.
7. Ogni richiesta viene scritta in una riga di audit (`audit` in `shell.py`): comando, classe, risposta, codice di uscita.

Il file di audit è `~/.local/state/osyr/shell.log`. Resta sul computer e `osyr-diag` non lo raccoglie.

## Il classificatore {#classifier}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#classify}} prende il testo del comando, la cartella corrente e la cartella personale, e restituisce un
dizionario. Il suo `class` è una di tre parole:

| Classe | Significato | Che cosa fa la chat |
| --- | --- | --- |
| `pass` | legge soltanto | lo esegue senza chiedere |
| `confirm` | cambia qualcosa, o non si può analizzare | lo chiede alla persona |
| `block` | da non eseguire mai | non lo esegue; dice al modello perché |

Un blocco ha anche un `code`, così il modello sa che cosa fare dopo: `BLOCKED` (pericoloso), `INTERACTIVE` (serve una
tastiera), `USE_OSYR_TOOL` (usa lo strumento `osyr` invece della shell), `USER_ONLY` (solo la persona può farlo),
`TOO_WIDE` (leggerebbe un'intera cartella con un luogo nascosto dentro) e `USE_OTHER_COMMAND` (`dmesg`, che qui è chiuso
agli account ordinari: il suggerimento indica `journalctl -k`). Il dizionario elenca anche i file il cui
contenuto arriverebbe al modello (`reads`), se si usa `sudo` (`root`), i file di accesso che scriverebbe (`login`) e
i nomi che invierebbe alla rete e che la persona non ha digitato (`sends`).

### Gli strati {#layers}

`classify` lavora per strati, dal più economico e rigido al più dettagliato:

1. **Forma del testo.** Più di 4.000 caratteri, o un carattere che non si vede sullo schermo (un ritorno a capo, un carattere
   di controllo, i segni di direzione del testo) viene bloccato: caratteri così potrebbero nascondere parte del comando nella
   domanda che la persona legge.
2. **Schemi grezzi** (`RAW_BLOCK`): una fork bomb, codice passato da `curl` o `wget` a una shell o a un interprete, e
   i socket di controllo di OSYR stesso vengono bloccati ovunque compaiano nel testo.
3. **Analisi lessicale** (`lex`, `scan`): il testo viene tagliato in comandi semplici come farebbe bash, con le sue virgolette,
   i backslash, `&&`, `|` e le redirezioni. Le parole con graffe come `a{b,c}` vengono espanse (`braces`). Le sostituzioni
   (`` ` ``, `$(`), i here-document e i cicli rendono il comando **opaco**: non si può leggere, quindi chiede. Se un comando opaco
   nomina anche un luogo nascosto, o somiglia alla formattazione di un disco, a una shell di root o a `rm -rf /`, viene bloccato.
4. **Ogni comando semplice** (`classify_simple`): `sudo`, `env`, `nice`, `timeout` e le assegnazioni di variabili iniziali vengono
   tolti (`strip_wrappers`; `sudo` imposta `root`; un'assegnazione diversa da un'impostazione di lingua o di terminale fa chiedere il
   comando). Poi una lunga catena di controlli, tra cui: editor e altri
   programmi che richiedono una tastiera; shell con `-c` (il comando interno viene classificato); comandi per le persone e la sincronizzazione,
   `osyr-diag`, `osyr-tabkey` (il programma dietro Super+Sinistra e Super+Destra, che digita nel browser) e la fotocamera e la condivisione dello schermo della chiamata (`USER_ONLY`); l'esecuzione di `osyr release sign` o del suo script, e `ssh-keygen -Y sign` (`USER_ONLY`; leggere lo script non viene rifiutato); `osyr` stesso (passa dallo
   strumento `osyr`); i gestori di pacchetti (OSYR non ha `apt`; il suggerimento dice di usare `/update` e il box, [[the-box]]); gli
   appunti e lo schermo (ognuno ha il suo strumento); dischi, avvio e `cryptsetup`; `kill`; `systemctl`; i bit [[glossary#setuid|setuid]];
   archivi, stampa, scansione, moduli PDF e apertura di un file (reindirizzati agli strumenti `osyr`).
5. **Le scritture** passano da `check_write` (sezione successiva).
6. **Le letture.** Solo un comando noto per leggere può essere `pass`: uno nell'elenco dei lettori (`READERS`, con le opzioni
   esatte che sono sicure in `OPTIONS`), o uno dei programmi controllati uno per uno (`find`, `sed`, `awk`, `journalctl`, `git`,
   `systemctl status`, `ip`, un elenco di `tar`...). Un'opzione sconosciuta, un pager con opzioni, `find -exec`, `sed` o `awk`
   con uno script che potrebbe scrivere o eseguire qualcosa, la lettura di un dispositivo: tutto diventa `confirm`, e così
   qualunque programma non noto come di sola lettura.
7. **La riga intera.** Prevale il peggior verdetto tra i comandi semplici. Anche un `&` in background, più righe, un programma
   avviato da un percorso (`./ls`) o una variabile sconosciuta abbassano `pass` a `confirm`.

Un blocco è tarato su un errore reale del 21 dicembre 2026: alla domanda «Firefox è installato?», il modello eseguì `which firefox`, non trovò nulla e cercò di installarlo. Il browser di OSYR è OSYR Browser, costruito dal codice di Firefox e fuori dal PATH della shell ([[the-box#other-browser]]). Quindi un comando chiamato `firefox` (o `mozilla-firefox`, `firefox-esr`, `osyr-browser`), e `which`, `dpkg`, `apt`, `snap` e simili quando lo nominano, sono bloccati con `USE_OSYR_TOOL` e `FIREFOX_HINT`, che dice di aprirlo con lo strumento del browser e di non installarne un altro. Lo stesso suggerimento viene aggiunto quando `osyr` è eseguito nella shell per installarlo o cercarlo, e anche quando il comando viene dopo `exec`, `env` con opzioni o una redirezione verso un file (`firefox_led`).

### Segnali, la voce e il desktop {#signals}

Dalla v0.71.0 l'assistente è raggiungibile da qualsiasi finestra ([[voice-anywhere]]), e la chat prende come della persona le parole che arrivano con
premi per parlare. Tre tipi di righe potrebbero falsificarlo, quindi `signal_check` e le sue vicine in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} le decidono quando la riga viene controllata:

| La riga | Che cosa succede |
| --- | --- |
| un segnale alla chat o a un processo intorno ad essa (`kill`, `pkill`, `killall` per numero, nome o schema; `skill`, `snice`) | rifiutata, `SIGNAL_REFUSED`: `protected_pids` guarda la chat stessa, la chat nominata nel suo pidfile, i loro genitori e i loro figli |
| un segnale il cui bersaglio è scelto solo quando la riga viene eseguita (`kill $X`, `kill $(pgrep ...)`, `xargs kill`, `find -exec kill`, un ciclo), o un bersaglio che non è un semplice numero (`+PID`, un numero con spazi) | rifiutata, `SIGNAL_REFUSED` |
| una riga che imposta `FALKEN_FRONT` o `FALKEN_STAY` | rifiutata: sono impostazioni proprie della chat per le applicazioni che esegue ([[voice-anywhere#away]]) |
| `osyr-voice` in qualsiasi forma (anche tramite `setsid`, `env`, `bash -c` o uno schema che potrebbe nominarlo) | rifiutata, `USER_ONLY`: i tasti della voce sono della persona |
| `swaymsg`, `i3-msg` o `sway` con `exec` | rifiutata, `USE_OSYR_TOOL`: avvierebbe un programma fuori da ogni controllo |
| `kill NUMERO` di un altro processo | chiede, con le parole "it stops or signals a process; a signal to the assistant's own chat could make it take words as yours" (`SIGNAL_SAYS`) |
| un programma che digita (`wtype`, `ydotool`, `xdotool`...) | chiede: digita o clicca nelle finestre come se fosse la persona |
| il codice di un interprete o uno script (`python3 -c`, `bash script.sh`) | chiede, dicendo "it runs code that can do anything you can" (`RUNS_CODE`) |

I file della voce (la casella, la registrazione, il pidfile della chat) stanno nella cartella di runtime nascosta, quindi una riga che li scrive
o li legge è rifiutata dalle zone qui sotto ([[voice#ptt]]).

Altri due rifiuti, entrambi `USE_OSYR_TOOL`, proteggono la domanda su una pagina del browser ([[assistant#after-firefox]]). Il collegamento del browser serve senza chiedere un comando digitato dalla persona, e a un programma dell'assistente solo ciò che la persona ha permesso. Perciò una riga non può impostare, svuotare o togliere le variabili che dicono che è dell'assistente (`OSYR_CHAT_SESSION`, `FALKEN_ASSISTANT`, `FALKEN_CALLER` e le altre di `MARKS`), e `osyr` non viene mai eseguito attraverso un programma fuori dal recinto o un terminale creato dalla riga stessa (`systemd-run`, `dbus-send`, `tmux`, `script`, `at`, `ssh localhost`...; `OTHER_DOOR`), dove potrebbe passare per un comando digitato dalla persona.

Alcuni controlli sono tarati su fallimenti reali. `git` è di sola lettura solo se le impostazioni stesse del repository non possono
far eseguire un programma a git (`git_repo_runs`). Un nome che una ricerca o un ping (`ping`, `dig`, `host`, `nslookup`, `getent`, `resolvectl`) invierebbe alla
rete, e che la persona non ha mai digitato, fa chiedere il comando ed è elencato in `sends` (`lookup`, `sent`), perché
un modello che ha letto un segreto potrebbe nasconderlo in un nome di host. Gli indirizzi numerici di questo computer o della rete domestica non
contano.

### La riga semplice {#effect}

Per i comandi pesanti, `effect()` scrive una frase semplice che viene mostrata sopra la domanda ed è calcolata dai
file reali, mai dal modello: per esempio "This deletes 214 files (1.2 GB) in ~/Downloads" (Questo cancella 214 file (1,2 GB) in ~/Downloads), "This restarts the wifi:
it is off for a moment", "This turns the computer off", oppure, per `osyr-logout` e `swaymsg exit`, "This logs you out:
every window closes and anything not saved is lost" (`LOG_OUT`). Smette di contare dopo 200.000 file o 2 secondi
(`COUNT_LIMIT`, `COUNT_SECONDS`).

## Zone e luoghi protetti {#zones}

Prima, ogni programma teneva il proprio elenco di "luoghi da non toccare" e gli elenchi non coincidevano. Ora li contiene un solo file:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}. Lo leggono il classificatore, lo strumento di scrittura, `osyr files` e il box ([[the-box]]).
Ha tre insiemi:

| Insieme | Esempi | Che cosa succede |
| --- | --- | --- |
| **HIDDEN** | `~/.ssh`, `~/.gnupg`, `~/osyr-keys`, gli archivi di password, `/etc/shadow`, `/etc/ssh`, le chiavi del Wi-Fi, le cronologie della shell, le impostazioni e le conversazioni di OSYR stesso (`~/.config/osyr`, `~/.local/state/osyr`), il `/run/user/<uid>/osyr` della sessione, le cartelle in cui il browser trova programmi da eseguire (`~/.mozilla/native-messaging-hosts` e le sue simili, [[the-box#other-browser]]), le cartelle proprie del browser fuori da quelle di OSYR (`~/.osyr-browser`, `~/.cache/mozilla`), le impostazioni di podman (`~/.config/containers`) | mai letti, mai cambiati dall'assistente |
| **LOGIN** | `~/.bashrc`, `~/.bash_profile`, la configurazione di sway e di systemd utente, `~/.local/bin`, `~/.ssh/config`, e ogni file che la sessione esegue dalla cartella personale (`SESSION_FILES`, `SESSION_DIRS`, anche in sola lettura nel box, [[the-box#session-files]]) | letti liberamente; una scrittura chiede sempre, con una riga di avvertimento |
| **SYSTEM** | `/etc/sudoers*`, `/etc/passwd`, `/etc/fstab`, `/etc/pam.d`, `/boot`, `/var/lib/osyr` | le scritture sono bloccate |

`hidden(path)` risponde "keys", "own" o "app" (ciò che un'applicazione tiene per sé, come il cestino delle note) oppure
niente. Alcune cose dentro le cartelle nascoste si possono comunque leggere: le chiavi pubbliche (`.pub`), `known_hosts`, e i
file di output che OSYR stesso dice al modello di leggere (`OPEN`, `OPEN_OWN`). `hidden_inside(folder)` risponde per un programma
che sta per percorrere un'intera cartella, così `grep -r` sulla cartella personale viene bloccato come `TOO_WIDE` e il suggerimento dice al modello di
indicare una cartella più stretta.

Il classificatore ordina anche qualunque percorso in una **zona** (`zone()` in `shellguard.py`):

- `user`: la cartella personale, le cartelle temporanee e i supporti rimovibili (`/tmp`, `/var/tmp`, `/run/media`, `/mnt`,
  `/media`). I cambiamenti chiedono.
- `config`: `/etc`, `/var`, `/proc`, `/sys`, `/run`, `/srv`, `/home`. Un file chiede; queste cartelle stesse, e
  un cambiamento o una cancellazione ricorsiva vicino alla loro cima, sono bloccati.
- `base`: tutto il resto, il sistema stesso. I cambiamenti sono bloccati, perché il sistema viene sostituito per intero dagli aggiornamenti.
- `dev`: `/dev`. Scrivere su un dispositivo disco è bloccato.

`check_write()` applica questo a ogni destinazione. Prima risolve `~`, `..` e i collegamenti simbolici, così un collegamento nella cartella
personale che punta a `/etc` viene visto come `/etc`. Blocca, tra l'altro: i programmi e il registro dell'assistente stesso, i luoghi
nascosti, i file SYSTEM, `rm` dell'intera cartella personale o di "tutto in" una cartella, i cambiamenti ricorsivi che
raggiungerebbero le cartelle personali di altri utenti, e lo spostamento o la cancellazione di una cartella che si porterebbe dietro anche un luogo nascosto.

## Permessi salvati: "sì, sempre" {#rules}

La domanda ha tre risposte: sì, no, o **a** (sempre). La domanda è `ask()` in `osyr-chat`; mostra `[y/a/N]`
quando un "sempre" è possibile e `[y/N]` quando no. Qualunque altra cosa la persona scriva non è una risposta: viene inviata al
modello come "che cosa fare invece" (`declined` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/rules.py#declined}}). L'unica eccezione è un comando della chat (una riga come `/talk off`): `slash_answer` in `osyr-chat` lo conta come un no, lo esegue come il comando della chat che è e dice al modello solo che la persona ha rifiutato. Le parole sì e no sono le stesse nelle sette lingue di OSYR (vedi [[osyr-cli]]).

Un "sempre" viene salvato in `~/.config/osyr/permissions.json` (`load`, `add`, `save` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}}; il file ha modalità 0600). `/permissions` elenca le regole, e `/permissions remove <number|all>`
le ritira. Una regola è volutamente stretta. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#rule}} la costruisce con tre elementi: il programma,
il suo sottocomando e la cartella: "`git commit` in `~/project`". Si rifiuta di costruire una regola, e quindi la domanda torna ogni
volta, per:

- i comandi da amministratore (`sudo`) e qualunque cosa non si possa analizzare;
- le righe che cambiano cose con più di un programma;
- i programmi i cui argomenti possono eseguire o inviare qualunque cosa (`NO_RULE`: `sed`, `awk`, `find`, `curl`, `ssh`, `ssh-keygen`, `ssh-add`, `gpg`, `rsync`, `dd`...);
- la cartella personale stessa, qualunque cosa fuori dalla zona user, i luoghi nascosti o di accesso, e le cartelle `.git`;
- i comandi `git` su cui si chiede a causa delle impostazioni del repository.

In seguito, `allowed_by` accetta un comando solo se la sua regola ha lo stesso programma e sottocomando e sta dentro una cartella
salvata. La stessa idea vale per le scritture di file (`{"write": folder}`) e per l'invio di file a un fornitore remoto
(`{"send": folder, "provider": ...}`). Le regole salvate vengono ignorate in un turno arrivato dal microfono, perché un
microfono sente la stanza (`saved_rules` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.saved_rules}}).

Per i comandi `osyr` vale la stessa idea con una chiave diversa (`always_key`), e alcuni comandi stanno in un elenco di quelli per cui non c'è
**mai** un "sempre" (`NO_ALWAYS`: estrarre e creare archivi, `ai`, `update`, `box install`, `print`, `passwords`,
`backup restore`, la registrazione dello schermo...).

## Che cosa vede la persona nella domanda {#question}

Prima di `Run '...'?` la chat può stampare fino a quattro righe semplici: "as administrator: your password may be asked", la
riga `effect`, l'avvertimento di accesso (`zones.login_note`: "This changes ~/.bashrc, which runs or is read every time you
log in") e "This sends a name you did not type to the network". Poi la domanda. La riga di audit registra la
risposta.

Leggere una pagina del browser, o agirvi, ha una domanda propria, con parole fisse di OSYR, il sito reale della scheda e senza «sempre» ([[assistant#after-firefox]]).

## I file scritti dall'assistente e la strada indietro {#edits}

Due strumenti, `write` e `edit`, cambiano i file di testo ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/edits.py}}). Sono **spenti per impostazione predefinita**: `osyr-chat`
li attiva solo quando è impostato `OSYR_WRITE=1` (il piccolo modello li usava male nelle prove). `osyr files undo` funziona
in entrambi i casi.

Una modifica avviene in tre passi, così la persona la vede prima che accada:

1. `plan_write` / `plan_edit` controllano il luogo con le stesse regole della shell (`check_write`), rifiutano i file binari,
   i file oltre 100.000 caratteri, un testo `old` che manca o compare più di una volta, e restituiscono un breve diff.
2. La chat mostra il diff e chiede `Change <file>?` o `Create <file>?`. Un "sempre" qui è `{"write": folder}`,
   offerto solo per le cartelle ordinarie della zona user (`edits.rule`).
3. `apply` salva la versione precedente in `~/.local/state/osyr/undo/` (con il percorso, l'ora e se serviva
   root), poi scrive l'intero file in una volta: un file temporaneo con un nome casuale, mai attraverso un collegamento, poi
   `os.replace`. Le ultime 20 modifiche vengono conservate (`KEEP`).

`osyr files undo` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py#undo}}) rimette l'ultima versione salvata, o cancella un file che era nuovo. Lo si
chiede ogni volta, mai "sempre", e dice alla persona quale file e quale modifica annulla. Un file che l'account della persona
non può scrivere viene scritto e ripristinato con `sudo dd ... oflag=nofollow` dopo il controllo della password.

## Comandi da amministratore: `osyr sys sudo` {#sudo}

L'assistente non ha mai la password di amministratore. Quando un comando usa `sudo`, la password la digita la persona,
nel terminale della chat, **a sudo stesso**; né il modello né il programma della chat la vedono. È solo il *tempo per cui sudo
la ricorda* a essere un'impostazione, gestita da {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/security.py}}:

| Valore | La password si digita |
| --- | --- |
| `always` | per ogni comando da amministratore, e viene dimenticata subito |
| `task` | per gli strumenti dei file: una volta per ogni cosa che la persona chiede (fino alla fine del turno). Un comando di **shell** da amministratore chiede sempre di nuovo |
| `minutes` (predefinito) | per gli strumenti dei file: una volta, e sudo la ricorda per 5 minuti (`/etc/sudoers.d/00-osyr-defaults`). Un comando di **shell** da amministratore chiede sempre di nuovo |

Il valore sta in `/etc/osyr/security.conf` (`SUDO_PASSWORD=`). Un file mancante dà il predefinito; un valore illeggibile o
scritto male dà il **più severo**, `always` (`parse`). La chat chiama `verify()` prima di un comando da
amministratore, `after_command()` dopo ogni chiamata a uno strumento e `turn_ended()` quando il turno finisce.

Due punti mantengono tutto onesto. Primo, un comando che *non* è stato approvato come amministratore gira in una nuova sessione senza
terminale (`run` in `shell.py`, `admin=False`), così non può usare la password che sudo ricorda. Secondo, cambiare
l'impostazione è a sua volta protetto: `osyr sys sudo always|task|minutes` chiede sempre prima la password alla persona (dopo
`sudo -k`), la chat non offre mai "sempre" per questo, e il file viene scritto solo dalla seconda metà del comando, avviata
sotto `sudo` con `--elevated`.

## La recinzione del terminale e ciò che una riga lascia dietro di sé {#fence}

Un solo fatto causava due rischi: un comando del modello condivide con la persona il terminale della chat. Una riga poteva stampare lì una falsa domanda di password o leggere i tasti digitati, e un lavoro lasciato in esecuzione da una riga da amministratore poteva usare la password che sudo ricorda per quel terminale. Dalla v0.65.0 quattro livelli rispondono.

- **Nessun agente di chiavi.** Una riga parte senza `SSH_AUTH_SOCK` né `SSH_AGENT_PID`: l'agente SSH della persona firmerebbe senza chiedere la passphrase. Non riceve nemmeno il biglietto della richiesta per il browser (`FALKEN_GRANT*`, `line_env`).
- **Una riga senza diritti di amministratore è recintata dal kernel.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence.py}} costruisce un insieme di regole Landlock che permette tutto tranne i dispositivi del terminale (`/dev/pts`, `ptmx`, `tty` e il dispositivo di console o seriale della chat stessa, trovato dal suo numero di dispositivo); {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence_exec.py}} lo applica, con `no_new_privs`, subito prima che parta bash. Il kernel giudica il file a cui porta un percorso, quindi nessun modo di scriverlo lo aggira. Dove manca Landlock o il lanciatore fallisce, la riga non gira se non si chiede alla persona proprio di quella riga, senza «sempre». Il prezzo: i programmi che creano un terminale proprio (`tmux`, `screen`, `script`, `ssh -t`) e gli aiutanti setuid (`swaylock` o `podman` a mano) non funzionano dalla shell dell'assistente; gli strumenti `osyr` del blocco e della scatola non sono recintati.
- **Una riga con diritti di amministratore conserva il terminale**, perché sudo ne ha bisogno, quindi non si può recintare. `terminal_reach` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} rifiuta ciò che sa leggere: una parola che è o può essere un dispositivo del terminale (anche costruita con variabili, schemi, link o `$(...)`), e `sudo -S` e `-A`. Questo controllo non è completo; il controllo vero è l'approvazione della persona della riga che le viene mostrata.
- **Ogni riga da amministratore gira in un gruppo di controllo proprio** (`_admin_line` e `end_line` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/line_exec.py}}): è avviata con `systemd-run --user --scope`. Quando la riga finisce, scade o è interrotta, la chat fa terminare al kernel tutto ciò che sta nel gruppo (`cgroup.kill`), spazza la sessione del terminale per ciò che la riga ha avviato (`sweep`, `strays`) ed esegue `sudo -k`. Nulla di ciò che lascia una riga da amministratore continua a girare o conserva la password, ed è per questo che `task` e `minutes` non valgono più tra due comandi shell da amministratore. Sull'immagine, se non si può creare il gruppo la riga è rifiutata; un residuo che non si può uccidere fa rifiutare la riga da amministratore successiva. La chat stessa non è scaricabile (`protect_self`).
- **Le righe che chiedono a un programma fuori dalla recinzione di agire** (`systemd-run --user`, `at`, una voce di cron, `dbus-send`, digitare tasti) chiedono sempre (`swaymsg exec` è rifiutato, [[guards#signals]]), non offrono mai «sempre» e dicono perché (`outside`). Anche un comando `swaymsg` che nomina una finestra del browser (`osyr-browser`, e gli id che aveva prima) chiede (`BROWSERS_REASON`), perché gli strumenti browser dell'assistente lavorano sulla finestra di browser che la persona ha guardato per ultima, e spostare il focus la cambierebbe. `crontab`, `osyr-status` e `osyr-firstboot` chiamano da sé `sudo -n`, che la recinzione fermerebbe, quindi girano solo in forme intere note (`wrapper_shape`), in una sessione senza terminale.

Gli account sono della persona: gli strumenti degli account e i file che definiscono chi esiste e chi amministra (`useradd`, `passwd`, `usermod`, `/etc/passwd`, le regole di sudo, `pam.d`...) sono rifiutati con `USER_ONLY`, e al modello si dice di rimandare a `osyr people`. `account_line` legge la riga come farà bash, e una rete di sicurezza (`backstop`) rifiuta ciò che non sa leggere per intero ogni volta che la riga girerebbe con i diritti.

Non coperto: una finta finestra di password disegnata sul desktop; un residuo che si sposta in un altro gruppo di controllo e chiama `setsid`; il codice che esegue un interprete; e qualsiasi programma avviato fuori dalla recinzione, che gira con tutti i diritti della persona.

## L'editor che non si apre mai: `no-editor` {#no-editor}

La shell dell'assistente non ha tastiera. Un programma che apre da solo un editor (`crontab -e`, `git commit` senza
messaggio, `systemctl edit`, `visudo`) aspetterebbe fino al limite di tempo. `run` in `shell.py` imposta `EDITOR`, `VISUAL`,
`GIT_EDITOR`, `SYSTEMD_EDITOR` e `FCEDIT` su {{file:board/osyr/rootfs-overlay/usr/lib/osyr/no-editor}}, uno script di cinque righe
che stampa che cosa fare invece ("write the file with a command...") ed esce con un errore. Il classificatore blocca
in anticipo i casi evidenti (`wants_editor`, con suggerimenti come `HINT_CRON` e `HINT_GIT_MESSAGE`); `no-editor` prende
quelli che non ha visto. `shell.py` imposta anche `LC_ALL=C`, nessun pager e nessun colore, così l'output è lo stesso in qualunque
lingua, e riduce ciò che vede il modello (2.800 caratteri di output, 700 di errori; il tutto viene salvato in un file,
conservando gli ultimi 20).

## Che cosa questo non protegge {#limits}

- **È un elenco, non un muro.** Un comando che capisce male, o un programma che non conosce, viene chiesto; una
  persona decisa che dice sì a tutto non viene fermata, e nemmeno un comando dannoso che la persona approva.
- **L'account della persona stessa.** Tutto ciò che gira lo fa come quella persona. Può cancellare i file di quella persona una volta
  che la persona dice sì.
- **Le letture sono seguite solo in parte.** Uno schema con più di 5.000 corrispondenze, o un percorso attraverso `/proc/<pid>/cwd`, fa
  chiedere un comando invece di controllarlo.
- **"Sempre" è una comodità** che allarga ciò che gira senza una domanda; `/permissions` è il modo per rivederlo.
- **Gli strumenti di scrittura sono spenti per impostazione predefinita**, e le loro domande seguono le stesse regole di quelle della shell.

La shell è una delle porte. Che cosa può fare un'*applicazione* (Note, Posta), e a chi viene chiesto, è compito dell'host
Falken ([[falken-apps]]); i comandi `osyr` hanno le loro domande dentro `osyr-chat`. Il percorso completo di una
richiesta è in [[when-you-ask]].
