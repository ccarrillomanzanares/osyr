---
id: people-and-homes
title: Persone, cartelle personali cifrate e recupero
short: Persone e cartelle
summary: Come un solo computer serve più persone: account e amministratori, una cartella personale cifrata con la chiave di ciascuna persona, come l'accesso la apre, la frase di recupero, e come i due slot del sistema conservano le stesse persone.
commit: 4d608411
---

## Perché esiste questo pezzo {#why}

Fino alla versione 0.60, OSYR aveva un solo account, chiamato `osyr`, e tutto era scritto per lui. In una famiglia
spesso si condivide un computer, quindi dalla v0.60.0 un OSYR installato può avere più **persone**. Ognuna ha un
nome, una password e una cartella personale che le altre non possono leggere.

Due idee danno forma al codice:

- **Una cartella personale si apre solo con la password della sua persona.** I file in `/home/<name>` sono cifrati con
  una chiave che è conservata solo in forma sigillata. La password di accesso la dissigilla. Nessun altro ne ha una
  copia, nemmeno un amministratore.
- **L'assistente non gestisce mai le persone.** Aggiungere una persona, rimuoverla o reimpostare una password lo fa una
  persona, in un terminale, con la password di un amministratore. L'assistente può solo elencare chi usa il
  computer.

La chiavetta USB non cambia: ha ancora una sola persona, `osyr`, una cartella personale semplice (non cifrata) e un
accesso automatico. Per avere più persone serve OSYR installato su un disco ([[install-and-first-start]]).

## Persone e amministratori {#roles}

Una **persona** è un normale account Linux che è membro del gruppo `osyr-people`, con un numero utente (uid) tra 1000
e 59999 e una cartella personale in modalità 0700 (solo il proprietario può entrarvi). Un **amministratore** è una
persona che sta anche nel gruppo `wheel`. Queste regole sono scritte una volta sola, in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py}} (`GROUP`, `ADMIN_GROUP`, `FIRST_UID`, `LAST_UID`), e
ogni altro programma le legge da lì. La funzione
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#people}} elenca le persone direttamente da
`/etc/passwd` e `/etc/group`; non guarda mai dentro una cartella personale. Il numero fisso del gruppo è in
{{file:board/osyr/users.txt}}.

Solo un amministratore può aggiungere o rimuovere persone, aggiornare il sistema e cambiare i modelli. C'è sempre
almeno un amministratore: rimuovere o declassare l'ultimo viene rifiutato.

Il comando per tutto questo è `osyr people`, in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py}}:

| Comando | Chi | Cosa fa |
| --- | --- | --- |
| `osyr people list` | tutti, anche l'assistente | i nomi e chi amministra; nient'altro |
| `osyr people add NAME [--admin]` | un amministratore, in un terminale | una nuova persona con una cartella personale cifrata |
| `osyr people remove NAME` | un amministratore | chiede ogni volta: tenere da parte la cartella personale cifrata, o eliminarla |
| `osyr people admin NAME on\|off` | un amministratore | rende una persona amministratore o no |
| `osyr people password NAME` | un amministratore | una reimpostazione per chi ha perso sia la password sia la frase (i suoi vecchi file restano bloccati) |
| `osyr people recovery` | la persona | una nuova frase di recupero per sé |

### Due metà: il front end e l'helper root {#root-helper}

`osyr people` in sé viene eseguito come la persona che l'ha digitato. Per ogni modifica avvia l'helper root
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}} tramite `sudo`, e `sudo` chiede la password
**propria** dell'amministratore (volutamente non esiste alcuna regola che la salti). Il codice dell'helper vive nello
stesso file, `people.py` (`root_main`, `root_add`, `root_remove`...), così l'installer e il comando eseguono esattamente
gli stessi passi.

:::why
Un helper root chiamato con `sudo` mantiene piccola e controllata la parte pericolosa: è l'unico codice che esegue
`useradd` e `userdel`, controlla ogni nome con
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}} (minuscole, non un nome di sistema, non
iniziare con un punto), e i segreti arrivano agli altri programmi solo sul loro input standard, mai su una riga di
comando dove altri programmi potrebbero vederli. L'helper si rende anche "non dumpable" (`undumpable` in
`osyr-people-root`), così nessun altro programma può leggere la sua memoria mentre contiene una password.
:::

L'assistente non può raggiungere nulla di tutto questo. `osyr-chat` rifiuta ogni comando `osyr people` tranne `list`
prima di eseguirlo (cerca `words[:1] == ["people"]` in {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat}}), e dice
al modello di dare alla persona il comando da digitare. Per la regola generale vedi [[guards]].

## Due livelli di cifratura {#two-layers}

Un disco installato con cifratura ha due serrature, una dentro l'altra:

1. **Il volume `/home`** ([[glossary#luks|LUKS2]], creato da `osyr-install`). Chiunque avvii il computer digita la sua
   passphrase di avvio. Protegge ciò che appartiene alla macchina: le chiavi del wifi, gli abbinamenti Bluetooth, il
   journal di sistema, i prompt salvati del modello (tenuti solo su un computer con una persona, con il nome legato al numero di quella persona: `prefix-u<uid>-...` e, nella v0.72.0, `head-u<uid>-...`, vedi `slot_file_ok` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#slot_file_ok}} e [[model-server#saved-prompts]]) e le chiavi sigillate delle persone. È la serratura della
   famiglia, non di una persona.
2. **La cartella personale di ciascuna persona**, `/home/<name>`. È una cartella cifrata dal kernel Linux stesso
   (*[[glossary#fscrypt|fscrypt]]*, policy versione 2: AES-256-XTS per i contenuti, AES-256-CTS per i nomi dei file)
   con una propria chiave casuale di 64 byte. Senza quella chiave, i file e perfino i loro nomi sono illeggibili, per
   un'altra persona, per un amministratore mentre la persona non ha effettuato l'accesso, o per chi possiede la
   [[glossary#start-up-passphrase|passphrase di avvio]] e avvia un altro sistema.

Questo capitolo riguarda il secondo livello. Il primo è in [[install-and-first-start]].

## Il file della chiave {#key-file}

La chiave della cartella personale non viene mai conservata così com'è. È tenuta in un **file della chiave**, uno per
persona, in `/home/.osyr-state/homekeys/` (cartella di root, modalità 0700; file 0600). Quella cartella è sul volume
`/home` cifrato, quindi entrambi gli slot del sistema vedono gli stessi [[glossary#key-file|file della chiave]]
([[boot-and-slots]]).

Un file della chiave è un piccolo documento JSON (`validate_keyfile` in `multiuser.py` ne controlla la forma esatta).
Contiene l'uid, il nome e la cartella personale della persona, un id casuale della cartella (che è anche il nome del
file), l'identificatore della chiave per il kernel (`key_id`) e un elenco di **protettori**. Un
[[glossary#protector|protettore]] è la chiave della cartella personale sigillata con un segreto:

- un protettore `password`, sigillato con la password di accesso;
- un protettore `recovery`, sigillato con la [[glossary#recovery-phrase|frase di recupero]] della persona.

Per sigillare, l'helper trasforma il segreto in una chiave di impacchettamento di 32 byte con **argon2id** (una
funzione volutamente lenta, in modo che indovinare le password offline costi tempo e memoria), poi cifra la chiave
della cartella personale con **ChaCha20-Poly1305**. I parametri sono costanti in `multiuser.py`: `KDF_T = 2`,
`KDF_M_KIB = 327680` (320 MiB di memoria), `KDF_P = 1`, misurati a circa 2 secondi per tentativo sul portatile di
prova più lento. Un file della chiave sotto le soglie di `FLOORS` viene rifiutato perché troppo debole
(`PARAMS_TOO_WEAK`).

Ogni sigillo autentica anche un'etichetta, costruita da
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#aad}} con la versione, l'uid, il nome, l'id della
cartella, l'id della chiave, il tipo e i parametri di [[glossary#argon2id|argon2id]]. Un protettore copiato nel file di
un'altra persona, trasformato in un altro tipo, o con parametri più deboli, quindi non si apre.

:::note
La scrittura di un file della chiave è atomica (`write_keyfile` in `homekey.py`): un file temporaneo, `fsync`,
rinomina, poi `fsync` della cartella, tutto sotto un lock (`flock` su `homekeys/.lock`). Un'interruzione di corrente
lascia o il vecchio file o il nuovo, mai metà di ciascuno.
:::

## osyr-homekey: l'unico programma che tocca le chiavi {#helper}

Tutto il lavoro sulle chiavi è fatto da un solo programma root,
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}}, il cui codice è
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}. I suoi comandi sono elencati nella sua intestazione:
`create`, `open`, `check`, `close`, `lock`, `sweep`, `passwd`, `recover`, `recovery`, `reset` e `status`.

Le sue regole, dall'inizio di `homekey.py`:

- si rende sicuro per prima cosa (`harden()`: nessun core dump, non dumpable), prima di leggere qualsiasi segreto;
- i segreti arrivano solo sull'input standard, uno per riga, e una nuova frase di recupero esce solo sul descrittore
  di file 3; sono tenuti in buffer `bytearray` e cancellati dopo l'uso;
- la chiave va al kernel con una chiamata `ioctl` fatta da questo stesso processo (`Kernel.add_key`), così nessun
  altro programma la vede mai;
- la persona per cui lavora viene dall'ambiente [[glossary#pam|PAM]] (`PAM_USER`) oppure, tramite `sudo`, da
  `SUDO_UID`, mai da un nome sulla riga di comando per quei comandi;
- risponde con una riga JSON, `{"ok": ..., "code": ...}`, come fa il comando `osyr` ([[osyr-cli]]).

Tutto ciò che tocca il sistema passa per una sola classe, `System`, così i test possono sostituire il kernel e i
programmi con dei sostituti (`tests/doubles/fscrypt_fake.py`) ed eseguire tutto senza root.

### Creare una cartella personale {#create}

`osyr people add` chiede la nuova password due volte e la controlla (`password_problem` in `people.py`: almeno 12
caratteri, non il nome utente, non una password comune o di fabbrica, la regola è in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/factorypw.py}}). Poi `create_account`:

1. esegue `useradd -M` (ancora nessuna cartella personale) con un numero utente mai assegnato prima (`next_uid`) e i
   gruppi `osyr-people` e, per un amministratore, `wheel`. L'account non può ancora accedere;
2. chiama `osyr-homekey create`, il cui `make_home` crea la cartella vuota, crea una chiave casuale, la aggiunge al
   kernel, imposta la policy di cifratura sulla cartella vuota, scrive il file della chiave con entrambi i
   protettori, copia `/etc/skel` nella cartella personale **mentre la chiave è caricata**, rimuove di nuovo la chiave e solo allora dà la cartella alla persona (nessun processo di quell'uid può entrarci mentre la chiave è caricata) e imposta la password con `chpasswd` (sul suo input standard).
   `osyr people add` lo chiama come `osyr-homekey create NAME --must-change` (`create_account(...,
   must_change=True)` in `_add`), quindi il file della chiave è segnato `must_change`: la password è
   dell'amministratore, non della persona (vedi "Password" più sotto). La prima persona dell'installer ha digitato la
   propria password, quindi l'installer lascia il segno spento;
3. imposta la password ancora una volta con `chpasswd` e azzera ogni campo di scadenza della password con `chage`,
   perché un cambio forzato in OSYR è sempre e solo il `must_change` del file della chiave, mai la scadenza del file
   shadow.

La frase di recupero viene mostrata una sola volta nel terminale (14 gruppi di 4 caratteri, `phrase_of` in
`multiuser.py`), e l'amministratore deve digitarne di nuovo due gruppi (`confirm_phrase`). Se non ci riesce, tutto
viene annullato (`undo_create`): non resta mai un account senza una cartella personale funzionante e una frase scritta
su carta. Per `add` e per una reimpostazione, `confirm_phrase(..., temporary=True)` dice che la frase è
**temporanea**: l'amministratore la dà alla persona insieme alla password, ed entrambe smettono di aprire la cartella
personale al primo accesso della persona, che crea una frase propria (vedi "Password" più sotto).

## Aprire la cartella personale all'accesso {#login-open}

I programmi di accesso (la schermata di accesso grafica e il `login` di testo) usano PAM, la libreria standard di
Linux che esegue un elenco di controlli, lo *stack*, scritto in `/etc/pam.d/greetd` e `/etc/pam.d/login`. OSYR aggiunge
un proprio piccolo modulo PAM, `pam_osyr_home.so`, scritto in C in
{{file:package/osyr-pam-home/src/pam_osyr_home.c}}. Non contiene crittografia: tiene la password per un momento ed
esegue `osyr-homekey`.

| Passo PAM | Riga | Cosa succede |
| --- | --- | --- |
| `auth` | `pam_osyr_home.so stash` | dopo che la password è stata accettata, una copia viene tenuta in memoria (`pam_sm_authenticate`) |
| `account` | `pam_osyr_home.so check` | `osyr-homekey check`: il file della chiave c'è ed è valido? Un file della chiave mancante, danneggiato o troppo debole lascia comunque passare l'accesso: la sessione si apre allora bloccata e lo dice |
| `session` | `pam_osyr_home.so open` | `osyr-homekey open` riceve la password sul suo input standard; la copia viene cancellata |
| fine della sessione | (la stessa riga) | `osyr-homekey close`: se era l'ultima sessione della persona, termina i suoi programmi e rimuove la chiave ([[people-and-homes#sweep]]) |

`cmd_open` in `homekey.py` ricontrolla l'account (non bloccato né scaduto in `/etc/shadow`), dissigilla la chiave con
la password, controlla che l'identificatore della chiave sia quello del file della chiave **e** quello indicato dalla
policy della cartella personale stessa (`give_key`), e solo allora la dà al kernel. L'intera sequenza, passo per passo,
è il percorso [[when-you-log-in]].

Se la cartella personale non si può aprire (un file della chiave mancante, una discordanza), l'accesso riesce comunque,
ma il modulo mette `OSYR_HOME_LOCKED=1` nell'ambiente della sessione. `osyr-session` allora mostra "your home could not
be opened" (la tua cartella personale non è stata aperta) e propone di disconnettersi, e non esegue mai nulla dalla
cartella personale bloccata ([[login-and-session]]).

:::why
La cartella personale si apre nel passo `session`, non in `auth`, quindi si apre solo per un accesso che PAM ha accettato
del tutto: i controlli dell'account (`account`) vengono prima. Farlo in quest'ordine significa che dopo non c'è nulla da
riparare. E il modulo stesso resta piccolo e privo di crittografia; tutto il codice delicato è in un solo helper Python
con test nativi.
:::

### Bloccare di nuovo le cartelle personali {#sweep}

`close` viene eseguito quando una sessione termina, chiamato dal modulo PAM dentro il programma di accesso che sta
terminando, e blocca la cartella personale subito, a meno che la persona non abbia un'altra sessione aperta.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.live_sessions}} lo decide dai file di logind in
`/run/systemd/sessions`. Tre tipi di sessione non contano:

- una che logind segna già come in chiusura;
- la sessione del gestore di servizi proprio della persona (`systemd --user`; le classi in `NOT_THE_PERSON`), che resta
  «active» circa 10 secondi dopo l'ultima uscita;
- per `close`, proprio la sessione che si sta chiudendo. Il file di logind dice ancora «active» finché il programma di
  accesso non termina, quindi `close` la riconosce dal suo leader: il processo che ha chiamato l'aiutante.

Ogni altra classe di sessione, anche una sconosciuta, tiene aperta la cartella personale. Fino alla v0.74.0 le ultime due
contavano, quindi `close` lasciava aperta la cartella personale e la bloccava solo la passata del minuto successivo.

Come seconda linea di difesa, `osyr-homekey sweep` rimuove la chiave di ogni persona che **non** ha una sessione logind.
Viene eseguito ogni minuto ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-homekey-sweep.timer}}), e
`osyr-getty` lo esegue ogni volta che compare la schermata di accesso.

Prima di rimuovere una chiave si terminano i programmi rimasti della persona, perché il kernel non può dimenticare del
tutto una chiave finché ci sono file aperti con essa. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.kill_uid}}
lo fa in due passi (novità della v0.75.0): prima SIGTERM, il segnale che chiede a un programma di finire, poi, dopo al
massimo 5 secondi (`KILL_GRACE`, un solo limite per l'intera esecuzione, per quante siano le persone che una passata
blocca), SIGKILL per ciò che è rimasto. Procede appena sono tutti terminati. Se durante l'attesa la persona accede di
nuovo, `close` e `sweep` non uccidono più nulla e lasciano aperta la cartella personale. Quando dopo ciò la chiave è
ancora in uso, `lock_key` aspetta 2 secondi e riprova una volta, stavolta subito con SIGKILL; se anche questo fallisce la
risposta è `BUSY`, e riprova la passata successiva.

:::why
`close` non chiede a logind di terminare le sessioni della persona (`loginctl terminate-user`): l'aiutante e il programma
di accesso girano dentro la sessione che si sta chiudendo, e systemd li terminava insieme a essa prima che la chiave
fosse rimossa. Solo i comandi `lock` e `reset`, eseguiti dall'esterno, lo chiedono prima a logind, e gli danno al massimo
10 secondi (`LOGINCTL_WAIT`).
:::

A ogni avvio, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-linger-clear.service}} rimuove qualsiasi
impostazione "linger" di una persona (il linger terrebbe in esecuzione i suoi programmi dopo la disconnessione, e
quindi aperta la sua cartella personale).

## Password {#passwords}

La password di una persona è ora anche la chiave dei suoi file. Quindi può cambiare solo tramite `osyr-homekey`, che
tiene allineati il file della chiave e l'account:

- `passwd` è un piccolo programma proprio di OSYR ({{file:board/osyr/rootfs-overlay/usr/bin/passwd}}), non quello
  setuid abituale. Chiama `sudo osyr-homekey passwd`; la regola in
  {{file:board/osyr/rootfs-overlay/etc/sudoers.d/zz-osyr-homekey}} lascia che ogni persona esegua esattamente quello
  senza password (e `recovery` e `status`, anch'essi solo per sé), e l'helper controlla da solo la vecchia password.
- Gli stack PAM negano ogni altro modo di cambiare la password di una persona (`pam_deny.so` per i membri di
  `osyr-people`).
- `change_password` aggiunge prima il nuovo protettore, poi esegue `chpasswd`, poi elimina il vecchio protettore. Un
  crash tra due passi qualsiasi lascia una password che apre ancora la cartella personale; il prossimo accesso mette
  ordine (`heal`).
- Le vecchie password sbagliate sono contate per persona e per comando (`tries_allowed`): 5 in 15 minuti, poi un
  tentativo al minuto (`TRIES_FREE`, `TRIES_WINDOW`, `TRIES_SLOW_EVERY` in `multiuser.py`).

### Il primo accesso dopo che un amministratore ha scelto la password {#must-change}

Quando un amministratore sceglie la password di una persona, il file della chiave porta `must_change`: per una persona
aggiunta con `osyr people add`, e dopo una reimpostazione con `osyr people password` (`cmd_reset` crea la nuova
cartella personale con `must_change=True`). L'amministratore ha allora visto sia la password sia la frase di recupero,
quindi al prossimo accesso la persona ottiene entrambe proprie, prima che il desktop si avvii (`forced_change_main` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py}}; su una console di testo gli stessi passi, vedi
[[login-and-session]]). `cmd_passwd` in `homekey.py`, mentre `must_change` è impostato:

1. rifiuta di nuovo la stessa password (`SAME_PASSWORD`, confrontata con `hmac.compare_digest`; non cambia nulla);
2. crea un nuovo segreto di recupero (`new_phrase_secret`) e lo sigilla **prima** che venga scritto qualsiasi cosa;
3. chiama `change_password` con quel segreto: la sua ultima scrittura del file della chiave elimina il vecchio
   protettore della password, mette il nuovo protettore di recupero al posto del vecchio **e** azzera `must_change`,
   tutto in una sola scrittura atomica. Così non c'è mai un segno azzerato con la frase dell'amministratore ancora in
   vigore;
4. dà la nuova frase una sola volta: sul descrittore di file 3 oppure, tramite `sudo` (che chiude il descrittore 3),
   come `"phrase"` nella sua risposta JSON.

Il chiamante poi mostra la frase e ne richiede due gruppi (`own_phrase_step` in `people.py`, con `show_new_phrase`: fino
a cinque giri). Prima di chiamare l'helper, il chiamante scrive un file di promemoria nella cartella personale della
persona, `~/.local/state/osyr/phrase-due` (`PHRASE_DUE`, `mark_phrase_due`), e lo rimuove solo quando la frase è stata
digitata di nuovo (`phrase_done`). Se la frase non è mai stata vista (un'interruzione di corrente, Ctrl+D), il prossimo
accesso trova il promemoria e ne crea un'altra con `osyr-homekey recovery` (`phrase_due_main` in `login.py`); questo
non termina mai la sessione. Il promemoria è solo un promemoria, non un blocco: la frase dell'amministratore aveva già
smesso di funzionare al passo 3. Ciò che cambia sono i protettori che avvolgono la chiave della cartella personale, non la
chiave stessa (vedi [[people-and-homes#limits]]).

Lo stesso primo cambio può avvenire anche in `passwd` (chiede a `osyr-homekey status` se `must_change` è impostato,
`first_change`; conta solo la riga della persona che chiama, perché lo `status` di un amministratore elenca tutti) e in `osyr-firstboot` ([[install-and-first-start]]). La prima persona dell'installer ha scelto la
propria password, quindi non gli viene chiesto di nuovo.

## Recupero {#recovery}

- **Password dimenticata, frase a portata di mano.** L'ultima scelta della schermata di accesso, "Forgot your
  password?", termina la schermata e `osyr-getty` esegue una console di testo (`recover_console` in `login.py`). Chiede
  il nome, la frase e una nuova password, e `osyr-homekey recover` (`cmd_recover`) dissigilla la chiave con la frase e
  cambia la password come sopra, ma tiene `must_change` com'era (`clear=False`): la frase usata potrebbe essere quella
  che un amministratore ha visto, quindi il cambio del primo accesso arriva comunque. Il suo servizio PAM,
  {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, è stretto di proposito: non autentica nessuno e chiede solo
  se l'account può essere recuperato. Vedi [[when-you-forget-your-password]].
- **Una nuova frase.** `osyr people recovery` chiede la tua password e sostituisce il tuo protettore di recupero
  (`cmd_recovery`): la vecchia frase smette di funzionare. Una volta digitata di nuovo, rimuove anche un promemoria
  `phrase-due`.
- **Né password né frase.** Un amministratore esegue `osyr people password NAME`. `cmd_reset` sposta la vecchia
  cartella personale **e il suo file della chiave insieme** in `/home/.osyr-removed/<name>-<date>-<time>` (ancora
  apribile se la frase salta fuori) e crea una nuova cartella personale vuota. Non esiste una copia amministrativa
  della chiave di nessuno: vanificherebbe lo scopo.

`osyr people remove` chiede ogni volta se tenere la cartella personale: quelle tenute vanno nella stessa cartella
`/home/.osyr-removed/` con il loro file della chiave accanto (`_remove_files` in `people.py`).

## Entrambi gli slot del sistema conoscono le stesse persone {#both-slots}

OSYR ha due slot del sistema, A e B ([[boot-and-slots]]). Gli account (`/etc/passwd`, `/etc/shadow`, `/etc/group`,
`/etc/subuid`, `/etc/subgid`) vivono dentro ciascuno slot, ma le cartelle personali e i file della chiave sono
condivisi. Se una persona venisse aggiunta su A e il computer poi si avviasse su B, B non la conoscerebbe, oppure
accetterebbe ancora una vecchia password.

Quindi ogni modifica agli account viene **annotata prima di essere fatta** (`accounts_changing` in `people.py`, una
nota in `/home/.osyr-accounts/pending`), poi portata sull'altro slot (`accounts_carry`). Se manca la corrente nel
mezzo, il prossimo avvio trova la nota: {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}
esegue `osyr update image accounts` prima di qualsiasi accesso e unisce gli account (`merge_accounts` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py}}). Le regole dell'unione (chi mantiene
l'amministrazione quando entrambi i lati sono cambiati, quale password vince) sono lunghe e precise; si trovano in
`docs/MULTIUSER-PLAN.md`, sezione 2.3.5, e in [[updates]].

## Cosa protegge e cosa no {#limits}

I file di una persona sono al sicuro da chiunque abbia in mano il computer mentre quella persona **non ha effettuato
l'accesso**, con o senza la passphrase di avvio. **Non** sono al sicuro da un amministratore mentre la persona ha
effettuato l'accesso (root può leggere una cartella personale aperta), né da un amministratore che cambia il sistema
per catturare la password al prossimo accesso. La sospensione mantiene le chiavi in memoria. Finché una persona
aggiunta o reimpostata da un amministratore non ha effettuato l'accesso una volta, la password e la frase che
l'amministratore ha visto aprono ancora quella cartella personale. Il primo cambio sostituisce la password e la frase che
sbloccano la chiave della cartella personale, non la chiave stessa: un amministratore che ha copiato il file della chiave
(o la chiave sbloccata: conosceva la password ed è root) prima di quel primo accesso può ancora aprire la cartella
personale dopo, senza cambiare il sistema. Una nuova chiave al primo cambio è lavoro previsto (`docs/MULTIUSER-PLAN.md`,
3.3). Un accesso via SSH non ha alcun passo per la
cartella personale (`/etc/pam.d/sshd` non ha `pam_osyr_home.so`), quindi non apre la cartella personale né chiede il
cambio del primo accesso. L'elenco completo e onesto è in `docs/SECURITY.md`, livello 16.

## Dove guardare dopo

- La schermata di accesso e la sessione: [[login-and-session]].
- I controlli che `osyr security status` esegue sulle cartelle personali (policy, protettore di recupero, nessun
  linger): [[security-hardening]].
- I test: `tests/people_cases.py`, `tests/homekey_cases.py`, `tests/pamhome_cases.py`, `tests/multiuser_cases.py`
  ([[tests-and-bench]]).
