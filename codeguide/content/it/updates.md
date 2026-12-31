---
id: updates
title: Aggiornamenti: codice firmato e nuove immagini del sistema
short: Aggiornamenti
summary: Come arriva una nuova versione su un computer: tag git firmati per il codice, un manifest firmato per l'immagine, la copia file per file nell'altro slot, l'avvio di prova e il modo di tornare indietro.
commit: be28ecde
---

## Perché esiste questo pezzo {#why}

OSYR non ha un gestore di pacchetti ([[the-box]]). Un computer riceve una nuova versione in uno di due modi, entrambi eseguiti da `osyr update`:

- **Codice**: gli script, le impostazioni e i file Python della cartella overlay dell'immagine (`board/osyr/rootfs-overlay`). Vengono
  scaricati dal repository git del progetto e copiati sopra il sistema in funzione, di solito senza riavvio. È
  `osyr update code`.
- **Immagine**: un sistema nuovo intero, scritto nell'*altro* slot di sistema (A o B, vedi [[boot-and-slots]]) mentre
  quello attuale continua a girare. Il computer lo avvia una volta, in prova, e lo tiene solo se funziona. È
  `osyr update image`. Esiste solo su un OSYR installato su un disco; la chiavetta USB ha un solo slot.

Tre problemi danno forma al codice:

1. **Fiducia.** Un computer non deve mai installare qualcosa che il progetto non ha fatto. Ogni versione è firmata con una chiave che
   non sta sul server di build, e il computer controlla la firma con chiavi che ha già.
2. **Una versione sbagliata non deve lasciare il computer morto.** Il vecchio sistema resta intatto finché il nuovo non ha dimostrato
   di funzionare, e la strada del ritorno è automatica.
3. **Persone e password.** Dalla v0.60 più persone condividono un computer, e ogni slot tiene la propria copia dei
   file degli account. Un aggiornamento non deve perdere una persona aggiunta, o una password cambiata, nell'altro slot.

I due percorsi seguono un aggiornamento nel tempo: [[when-an-update-arrives]] e [[when-power-fails-during-update]].

## I comandi {#commands}

Sono registrati da `register` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#register}} (quelli
dell'immagine da `register` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#register}}). Quasi tutti richiedono
root; nella chat dell'assistente la persona digita `/update`.

| Comando | Cosa fa |
| --- | --- |
| `osyr update apply` | quello da ricordare: su un disco installato, una versione nuova intera se c'è (`image_apply`), altrimenti il codice (`code_apply`); vedi `update_apply` |
| `osyr update undo` | annulla l'ultimo aggiornamento: un aggiornamento del codice se ce n'è una copia di sicurezza, altrimenti quello dell'immagine (`update_undo`) |
| `osyr update code check\|apply\|rollback\|notify` | l'aggiornamento del codice, per passi |
| `osyr update image check\|apply\|rollback\|status\|keep` | l'aggiornamento dell'immagine, per passi; `keep` tiene una versione nuova che non è stata tenuta al suo primo avvio |
| `osyr update browser status\|notice` | la versione del browser e se è vecchia; il browser stesso arriva con l'immagine: [[the-box#other-browser]] |
| `osyr update image confirm\|rearm\|notice\|fallback\|accounts` | non per le persone: eseguiti dalle unità systemd e dal desktop (sotto) |

`apply` e `rollback` chiedono prima: "y/N" in un terminale. Chiamati con `--json` (come fa l'assistente) rispondono
`CONFIRM_REQUIRED` con un breve token, e il comando viene eseguito di nuovo con `--confirm TOKEN`. Il token è un hash di ciò che
succederà, quindi non può confermare qualcos'altro (`token_for` in entrambi i file).

Ogni comando `update` è avvolto da `logged` in `update.py`: i fallimenti, i crash, i rifiuti che significano solo "non ora" e
ogni `apply` riuscito vanno come una riga JSON in `/home/.osyr-update.log` e nel journal (`log_event`). `/home` è
condivisa da entrambi gli slot, quindi il log sopravvive al ritorno indietro; `osyr-diag` ne invia le ultime righe ([[diagnostics]]).

## Di chi ci si fida: chiavi e firme {#trust}

Tre piccoli file in `/etc/osyr/` decidono chi può firmare e da dove vengono le versioni:

- {{file:board/osyr/rootfs-overlay/etc/osyr/update-signers}}: le chiavi pubbliche che possono firmare, nel formato "allowed signers"
  di `ssh-keygen`, ciascuna con i suoi `namespaces`: `git` per i tag firmati, `osyr-image` per i manifest delle immagini.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update-revoked}}: chiavi ritirate; nulla di ciò che hanno firmato viene accettato. La chiave
  che ha firmato fino alla v0.40.0 è elencata qui.
- {{file:board/osyr/rootfs-overlay/etc/osyr/update.conf}}: da dove vengono le versioni (`REPO`, `BRANCH`, `IMAGE_URL`),
  il canale (`release`, quello predefinito, o `main`, non firmato e solo per lo sviluppo) e `AUTO_CHECK`. Si può aggiungere `FILE_UPDATE=no`
  per spegnere l'aggiornamento file per file.

Un indirizzo in `update.conf` deve cominciare con `https://` a meno che il sistema non sia un sistema di prova (`https_only`; un sistema
di prova ha il file `/etc/osyr/testing`, che nessuna release include).

:::note
Questi tre file **non vengono mai portati dal vecchio sistema** in un aggiornamento dell'immagine (`NOT_KEPT` in `image.py`):
altrimenti la copia modificata di una persona manterrebbe fidata per sempre una chiave ritirata. Restano solo le scelte sì/no `AUTO_CHECK` e
`FILE_UPDATE` di `update.conf` (`CONF_KEPT`, `update_conf`). Un aggiornamento del codice tratta i primi due file allo stesso modo
(`TRUST` in `update.py`).
:::

### Tag firmati: il codice {#code-trust}

`osyr update code` scarica il repository in `/var/lib/osyr/src` con git e chiama
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#verified_tag}}. Prende il tag `v*` più alto che ha una
firma valida di una chiave in `update-signers` (`git verify-tag`, con l'elenco dei revocati) e porta il proprio nome
*dentro* il testo firmato (`tag_inside`; un tag firmato servito con un altro nome viene saltato). Quel tag non deve essere
firmato prima dell'ultima release applicata, né datato più di un giorno (`CLOCK_MARGIN`) avanti rispetto all'orologio del computer;
altrimenti l'aggiornamento viene rifiutato.

Il nome e la data dell'ultima release applicata si conservano in `/var/lib/osyr/release` (`record_release`). È un pavimento:
una vecchia versione firmata offerta di nuovo viene rifiutata (`NoRelease`); un pavimento successivo all'orologio lo spiega
`floor_problem`.

### Il manifest firmato: l'immagine {#image-trust}

Un'immagine è descritta da un piccolo file di testo, `osyr.img.xz.manifest`, con la sua firma (`.manifest.sig`). `latest`
scarica entrambi e {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#verify}} controlla la firma con
`ssh-keygen -Y verify` nel namespace `osyr-image`. Il manifest contiene la versione, il commit e lo sha256 dell'immagine
compressa, della partizione root al suo interno e (per l'aggiornamento file per file) dell'elenco dei file. Una root non
viene mai tenuta a meno che ciò che è stato scritto corrisponda all'hash firmato.

Il manifest ha anche una data `EXPIRES`, 90 giorni dopo la sua creazione (`--days` in `image-manifest.py`). Un computer rifiuta
un manifest scaduto (`expired`): senza una data, un server potrebbe mostrare per sempre la stessa vecchia versione firmata. All'orologio
non ci si affida da solo: `today` prende il più recente tra l'orologio, la data di build dell'immagine in funzione e la data dell'ultima
release applicata.

La versione non torna mai indietro: `is_newer` chiede a git se il nuovo commit discende da quello installato. Le immagini costruite
prima che la storia del repository ricominciasse il 12 nov 2026 si confrontano invece per data.

## Aggiornamenti del codice: unione a tre vie {#code}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_apply}} copia i file overlay che sono cambiati. La
persona può averne modificati alcuni, quindi per ogni file `plan` confronta la **base** (il commit installato), il **nuovo** (la release)
e l'**attuale** (il file sul disco):

| Situazione | Risultato |
| --- | --- |
| l'ha cambiato solo la release | il file nuovo viene installato |
| l'ha cambiato solo la persona | viene tenuto |
| l'hanno cambiato entrambi | si tiene il file della persona, quello nuovo resta accanto come `<file>.osyr-new`; ma per `update-signers` e `update-revoked` vince quello nuovo |
| la release l'ha rimosso | rimosso se intatto, tenuto se la persona l'ha cambiato |

Prima di toccare qualunque cosa, i vecchi file vengono copiati in `/var/lib/osyr/updates/<date>/` con un `manifest.json`;
`code_rollback` li rimette com'erano (proprietario, modo, link). I file vengono scritti con un nome temporaneo e spostati
al loro posto (`write_file`), così uno script non è mai scritto a metà. Il commit a cui è il codice, `/var/lib/osyr/code-commit`
(`CURRENT`), viene sostituito allo stesso modo da `write_current`, scaricato sul disco insieme alla sua cartella, così un'interruzione di corrente lascia
il vecchio commit o il nuovo, mai un file vuoto. Nulla sotto `home/` viene letto o scritto: root non lavora mai nella
cartella di una persona (`USER_AREA`). Le modifiche che richiedono una nuova immagine (kernel, `package/`, la [[glossary#defconfig|defconfig]]) vengono solo elencate
(`IMAGE_PATHS`; lo script di firma della versione è uno di questi).

Poi `go_live` chiede a {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/live.py#plan}} cosa deve succedere perché non serva
un riavvio:

- la maggior parte dei comandi, delle librerie e delle impostazioni si legge a ogni uso: nulla da fare;
- alcuni servizi vengono riavviati (`SERVICE_FILES`: il modello, il firewall, i servizi di alimentazione...);
- parti della sessione ([[glossary#sway|sway]], la barra, il blocco per inattività, le notifiche, la chat) vengono scritte in `/run/osyr/session-reload`,
  e la chat le rilancia quando torna da `/update` (`SESSION_FILES`);
- qualunque cosa letta all'avvio (`REBOOT_PREFIXES`) **e qualunque file che non conosce** chiede un riavvio, il valore predefinito sicuro.

## Aggiornamenti dell'immagine: l'altro slot {#image}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_apply}} è lunga perché ogni passo è un punto in cui può mancare
la corrente ([[when-power-fails-during-update]]). In breve:

1. `image_check`: scarica e verifica il manifest, confronta le versioni, dice quanto verrebbe scaricato.
2. Su una macchina con cartelle personali cifrate, rifiuta una versione inferiore alla 0.60, che non può aprirle (`homekey_gap`). Dopo che lo
   slot è stato scritto, lo stesso controllo guarda al suo interno cercando `osyr-homekey`, il modulo [[glossary#pam|PAM]] e le opzioni [[glossary#fscrypt|fscrypt]] del kernel.
3. Rifiuta quando una prova non è finita (`boot_pending`, vedi [[updates#refusals]]).
4. Chiede alla persona. Poi prende il blocco dello slot e, in `_apply_to_slot`, unisce le modifiche agli account dell'altro slot in questo
   sistema ([[updates#accounts-merge]]) e **cancella il registro della prova**.
5. Costruisce il nuovo sistema nell'altro slot, file per file o dall'immagine intera (sotto).
6. Sposta lo stato del sistema al suo interno (`migrate`), porta il suo codice all'ultima release firmata (`sync_code`), abilita
   i servizi A/B (`enable_units`).
7. Alla fine, `set_boot` scrive i file di [[glossary#grub|GRUB]] e `write_trial` registra che il nuovo sistema è in prova.

Mentre gira, esiste il file `/run/osyr/no-idle`, così il computer non va in sospensione.

### File per file {#file-by-file}

Se il manifest nomina un elenco di file (`has_files`; spento con `FILE_UPDATE=no`), il nuovo sistema viene costruito a partire da quello
in funzione. L'elenco si fa al momento della pubblicazione con {{file:scripts/image-files.py#build}}: una riga per ogni voce della
root dell'immagine con tutti i suoi attributi e lo sha256, e un *oggetto* compresso per ogni contenuto di file diverso (i modelli grandi
non ne hanno: vengono copiati dal sistema in funzione). Lo sha256 dell'elenco è nel manifest firmato, quindi ogni byte e
attributo è coperto dalla firma della release.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#files_update}} controlla che il nuovo sistema entri nello slot,
crea lì un file system ext4 nuovo (`mkfs.ext4`), e `fill_tree` percorre l'elenco: un file il cui sha256 corrisponde a quello del sistema
in funzione viene copiato (`copy_verified`); gli altri vengono scaricati come oggetti (`fetch_objects`, con `curl -q`, che non legge alcun `.curlrc` della cartella personale, in
`/home/.osyr-update-objects`) e decompressi (`unpack_object`), ciascuno controllato rispetto al suo sha256. Poi lo slot viene montato
di nuovo in **sola lettura** e `verify_tree` controlla ogni voce rispetto all'elenco (tipo, modo, proprietario, data, link, attributi,
contenuto) e che non ci sia nient'altro.

Quando è cambiato poco, si scaricano solo pochi megabyte. Se gli oggetti necessari fossero più della metà dell'intero
download (`files_limit`), o più di 2.000 (`MAX_OBJECTS`), si usa invece l'immagine intera: una sola
richiesta riprendibile controllata come un solo hash. Lo stesso accade a ogni errore: `_apply_to_slot` registra un evento `fallback` e prosegue
con l'immagine intera.

### L'immagine intera {#whole-image}

`download` scarica l'immagine in `/home/.osyr-update`, riprende se interrotto, e controlla la dimensione e lo sha256. Quando
questo computer ha già i modelli della nuova versione, scarica il più piccolo `osyr-update.img.xz` (la root senza i
modelli) e vi copia i propri modelli (`plan`, `copy_models`). `write_root` trasmette la partizione root nell'altro
slot, calcolando l'hash mentre va, e confronta con `ROOT_SHA256`. Poi `e2fsck`, un nuovo UUID casuale (`tune2fs -U random`:
GRUB trova la root per UUID, e la chiavetta ha lo stesso) e `resize2fs`.

### Spostare lo stato {#migrate}

La nuova root è un'immagine pulita. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#migrate}} vi copia
ciò che fa di questo computer *questo* computer: lingua, nome host, id della macchina, fuso orario, chiavi host SSH, dati di wifi e Bluetooth,
crontab e qualche altra cosa (`COPY_FILES`, `COPY_DIRS`; non `/etc/subuid` e `/etc/subgid`, che porta l'unione degli account, e non `/etc/login.defs`, dove
la copia della nuova immagine è quella giusta), il clone del repository del codice, i file modificati dalla persona
in `/etc/osyr` (`merge_osyr_conf`, un'[[glossary#three-way-merge|unione a tre vie]] come sopra), il pavimento di `/var/lib/osyr/release`, e la riga `/home`
di `fstab`, con `nosuid,nodev` aggiunti (`home_line`). Il prompt salvato del modello viene portato solo quando c'è al
massimo una persona ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#carry_llama_slot}}): il prompt intero più recente (`prefix-...`) e la testa più recente
(`head-...`, l'inizio del prompt prima del primo strumento di un'applicazione). La testa parte anche da sola: dalla v0.73.0 la lettura anticipata salva prima la testa, e un computer lento può avere solo la testa. Ciascuno passa per `carry_one`: solo un file del
numero dell'unica persona, aperto senza seguire i collegamenti (`open_newest_slot`, perché l'account del modello potrebbe mettere collegamenti in quella cartella), copiato con un nome
temporaneo e rinominato, e solo se c'è spazio a sufficienza. Un fallimento viene detto e l'aggiornamento prosegue: è solo una cache ([[model-server#saved-prompts]]). I luoghi che vivono sul disco cifrato della cartella personale non vengono copiati in chiaro
(`privstate`, vedi [[people-and-homes]]). Anche gli account vengono uniti (sotto).

## Prova, mantenimento e ripristino {#trial}

GRUB legge due impostazioni da `/osyr/grub/grubenv` sulla partizione di avvio ([[boot-and-slots]]; lo script di GRUB viene
scritto da {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grub_cfg}}):

- `slot` è il sistema buono, quello che si avvia sempre;
- `try` significa "avvia quest'altro una volta". GRUB lo cancella mentre lo avvia.

Dopo un `apply` riuscito, `slot` è ancora il vecchio sistema e `try` è il nuovo. Quindi il nuovo parte **una volta**. Se
qualcosa va storto, l'avvio successivo è quello del vecchio, senza che nessuno faccia nulla.

**Conferma.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}} esegue
`osyr update image confirm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_confirm}}) a ogni
avvio di un sistema installato. In un avvio di prova scrive `slot=<questo>` in [[glossary#grubenv|grubenv]], ma solo dopo che `healthy` lo
dice: qualcuno ha fatto l'accesso su [[glossary#tty1|tty1]], sway risponde sul suo socket e il servizio del modello non è fallito, entrambi per 45 secondi
di fila (`STABLE`), entro 300 secondi (`HEALTH_WAIT`) dall'accesso. Fino all'accesso aspetta quanto serve,
perché un disco senza cifratura chiede la password su tty1; un'uscita dalla sessione durante il controllo la fa aspettare di nuovo un accesso. Raggiungere il multi-user target non basta: con uno stack grafico
rotto lo si raggiunge comunque, su una console di testo. Se il nuovo sistema non è sano, confirm registra
`unkept` con il motivo, avvisa un amministratore sullo schermo e lascia grubenv com'è: il riavvio successivo torna indietro. Quando il controllo è finito, l'unità avvia `osyr-old-firefox.service`. Se questa versione è quella tenuta, quel servizio rimuove la
copia del browser scaricata dalle versioni dalla v0.69.0 alla v0.76.0 ([[the-box#other-browser]]).

**Uno spegnimento ordinato durante il controllo.** Una persona può spegnere il computer mentre la nuova versione è ancora sotto controllo,
e questo non è un controllo fallito. {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-rearm.service}} non fa nulla quando parte, ma il suo `ExecStop`
esegue `osyr update image rearm` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_rearm}}) quando lo spegnimento lo ferma. L'unità è ordinata in modo da fermarsi prima di
`osyr-boot-ok` e del servizio del modello. Sotto il lock, `rearm` scrive di nuovo `try` (prima grubenv, poi il registro come `pending`)
solo se tutto questo è vero: il registro è di questo sistema, ancora `waiting` e senza problemi; c'è un job di spegnimento in coda
(`shutting_down`: un riavvio tramite `kexec` non legge mai `try`, quindi non conta); confirm non ha lasciato nessun segno di fallimento
(`FAILING`, `/run/osyr-image-failing`, scritto mentre il desktop o il modello falliscono dopo `FAIL_GRACE` secondi) e il modello funziona; e il registro conta
meno di `MAX_STARTS` (3) avvii (confirm aggiunge uno a `starts` a ogni avvio). Quindi una versione nuova costa al massimo tre
avvii. Un blocco, un crash o un'interruzione di corrente non eseguono mai l'unità: `try` è stato cancellato da GRUB, e la versione precedente parte come prima.
Un controllo fallito, un keep e un rollback vincono su un riarmo: confirm toglie di nuovo `try` (`_disarm`) quando il controllo fallisce, e
un confirm di una prova già fallita non ne avvia mai una nuova. Mentre il controllo è in corso la persona riceve un avviso
(`CHECKING`, una volta per ogni avvio), e un altro quando la versione viene tenuta (`KEPT`).

**Il registro.** `/home/.osyr-image-trial` (`TRIAL`) è un piccolo file JSON che entrambi gli slot vedono. Nomina lo slot in prova,
il commit della sua immagine, il numero di `starts` (avvii) e uno stato: `pending` (armato), `waiting` (l'avvio di prova aspetta l'accesso) o `unkept` (con il
motivo). Ogni registro ha un id casuale, e confirm scrive solo finché il registro è ancora il suo (`still`). Quando il vecchio
sistema torna dopo una prova fallita, il suo confirm segna il registro `unkept` (`NO_START` o `LATE`), e all'avvio del
desktop `osyr update image notice` mostra un avviso finché non viene chiuso (`image_notice`).

**Modalità di emergenza.** Se il sistema in prova cade nella modalità di emergenza, un drop-in di `emergency.service` esegue
`osyr update image fallback`, che aspetta 10 secondi e riavvia nel sistema precedente.

**Mantenere e ripristinare.** `image_keep` sul nuovo sistema scrive subito `slot`; dal vecchio sistema unisce gli account,
sposta di nuovo lo stato nel nuovo slot e arma un'altra prova. `image_rollback` rende di nuovo buono l'altro slot,
con lo stato attuale spostato al suo interno; se quello slot contiene una versione nuova in prova, fa ciò che fa keep,
così il controllo non viene saltato. `apply` e `rollback` rifiutano un sistema che non può aprire le cartelle personali delle persone
(`UPDATE_IMAGE_NO_HOMES`).

### Rifiuti e blocchi {#refusals}

`apply` non cambia mai ciò che la persona o il sistema hanno impostato per il prossimo avvio, e non scrive mai lo slot che GRUB avvierà
dopo:

| Codice | Quando | Cosa fare |
| --- | --- | --- |
| `UPDATE_IMAGE_TRIAL` | il sistema in funzione è una versione nuova non ancora tenuta (ancora in controllo, o `unkept`) | aspettare, tenerla, o tornare indietro |
| `UPDATE_IMAGE_RESTART_FIRST` | un keep o un rollback è armato in grubenv e il computer non si è riavviato | riavviare, poi aggiornare |
| `UPDATE_IMAGE_BUSY` | `keep` o `rollback`: un altro apply, keep o rollback tiene l'altro slot. `apply`: quello slot è montato | aspettare e riprovare |

I primi due vengono registrati come "più tardi", non come fallimenti (`LATER`). Un registro di prova rimasto di un sistema che grubenv
già avvia (la corrente è mancata subito dopo confirm) viene tolto da `settled_trial`, così non può rifiutare per sempre ogni aggiornamento.

Due file di blocco tengono separati i comandi: `/run/osyr-update.lock` (`LOCK`, brevi passi sul registro della prova e su grubenv)
e `/run/osyr-update-slot.lock` (`SLOT_LOCK`, tenuto mentre l'altro slot viene letto, scritto o vi si fanno unioni). Un secondo
`apply` lo aspetta; `keep` e `rollback` rifiutano subito. Chi cambia gli account prova entrambi i blocchi per al massimo 5
secondi (`other_slot_free`); se sono occupati, la modifica resta come nota e l'aggiornamento la porta quando il blocco si libera
(`accounts_later`).

## Account: l'unione tra gli slot {#accounts-merge}

Ogni slot ha i propri `/etc/passwd`, `/etc/shadow`, `/etc/group`, `/etc/gshadow`, `/etc/subuid` e `/etc/subgid`. Le
cartelle personali delle persone e i loro file della chiave stanno in `/home`, condivisa. Quindi quando il computer avvia l'altro slot, quello slot deve
conoscere le stesse persone ([[people-and-homes#both-slots]]). Le regole sono in `merge_accounts` in `image.py`; il lato
di scrittura è `accounts_note` e `accounts_carry` in `people.py`:

- **Una persona presente da un solo lato viene aggiunta** all'altro. Una persona presente in entrambi prende la riga del lato considerato più recente.
- **Le persone rimosse restano rimosse.** Un'unione si limita ad aggiungere, quindi una rimozione viene portata come passo a sé (`drop_account`, con l'uid
  della persona, così una nuova persona con lo stesso nome non viene toccata).
- **Amministratori.** In `wheel` e `osyr-people` (`MANAGED_GROUPS`), l'appartenenza del lato più recente sostituisce quella dell'altro
  per ogni persona che ha, così togliere a qualcuno il ruolo di amministratore vale su entrambi gli slot. Se entrambi gli slot sono cambiati da quando
  si erano accordati l'ultima volta (entrambi portano il segno di dato vecchio), una persona resta in quei gruppi solo se lo dicono entrambi i lati, a meno che ciò non lasci
  nessun amministratore (`_admins_left`).
- **Password.** In quel caso di modifica da entrambe le parti vince la riga shadow cambiata per ultima; nello stesso giorno, il lato che ha girato più
  di recente (`_newer_password`).
- **L'account di fabbrica.** L'immagine include la persona della chiavetta `osyr`, con la password di fabbrica. Se il sistema da cui si unisce
  ha persone ma non quell'account, la copia del nuovo slot viene scartata (`drop_stick_user`), così un aggiornamento non riporta mai
  indietro una password nota.
- **Intervalli di id subordinati** (usati dai container rootless) vengono uniti a meno che non si sovrappongano a quelli di un'altra persona
  (`merge_subids`). Una persona può avere più intervalli (`usermod --add-subuids` ne dà un secondo): vengono portati tutti (`_subid_lines` legge i file come liste di righe, e `_write_table` accetta per loro una semplice lista); un intervallo che si sovrappone a quello di un'altra persona viene lasciato e il nome segnalato, mentre gli altri intervalli della persona passano, e le righe di altri nomi nella destinazione restano come sono.

**Scrivere prima.** Ogni modifica agli account viene prima annotata in `/home/.osyr-accounts/pending` (`pending_add`; cartella
di root, modo 0700, aggiunta in coda e sincronizzata, e solo mentre `/home` è montata), poi fatta, poi portata all'altro slot:
quello slot riceve il segno `/var/lib/osyr/accounts-stale` (`mark_stale`) e le persone rimosse vengono tolte da esso. La nota
viene cancellata solo quando il trasferimento è finito (`pending_take`, `pending_done`). A ogni avvio, se esiste il segno o una nota,
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}} esegue `osyr update image accounts`
(`image_accounts`) prima di qualunque accesso. `apply`, `keep` e `rollback` fanno prima la stessa unione, prima di scrivere l'altro
slot.

**Scrivere i file.** Ogni file degli account viene sostituito per intero da `_write_table`: un file nuovo (mai attraverso un link),
scritto e scaricato sul disco (`fsync`), rinominato sopra il vecchio, poi la cartella scaricata sul disco. I file vengono scritti
in un ordine fisso, `ACCOUNT_FILES`: prima gli intervalli subordinati (`merge_subids`), poi `shadow`, `gshadow`, `group`,
e `passwd` **per ultimo**. Un nome esiste per l'accesso solo tramite la sua riga di `passwd`, quindi un'interruzione in qualunque punto prima dell'ultima
rinomina lascia il sistema com'era per l'accesso, più al massimo righe che nessuno può usare; e un'unione ripetuta vede ancora
il `passwd` della destinazione com'era e decide allo stesso modo. `drop_account` usa lo stesso ordine. Il segno di dato vecchio e le
note vengono rimossi solo dopo l'unione, così un'unione interrotta dalla corrente viene rieseguita al successivo avvio.

:::note
Prima della correzione della v0.60.0 l'ordine era `passwd` per primo, senza `fsync`, e un'interruzione poteva lasciare una persona appena aggiunta in
`passwd` ma non in `shadow`. `merge_accounts` ripara anche questo: una persona che entrambi i lati hanno con lo stesso uid e
gruppo, mancante dallo `shadow` della destinazione ma presente in quello della sorgente (`half`), viene trattata come aggiunta (la password
della sorgente, il proprio gruppo e le appartenenze), e il gruppo proprio di una persona trovato senza la sua riga `gshadow` la riottiene.
:::

## Pubblicare: come si fa una versione {#publishing}

Questa parte gira sul server di build e sul computer del proprietario, non sui computer.

1. **Build.** `make` costruisce `osyr.img`, da un commit pulito. La versione ha bisogno di una voce in `web/changelog.html`.
2. **Prima esecuzione: `scripts/publish.sh img vX.Y.Z`.** Invia `main` (lo script di firma scarica il commit da
   GitHub), comprime l'immagine, e {{file:scripts/image-manifest.py}} scrive il manifest (lo sha256 di tutto,
   `EXPIRES`) e la piccola immagine di aggiornamento senza modelli; con `OSYR_FILE_UPDATE=1` crea anche l'elenco dei file e
   gli oggetti (`files_build`, che chiama `scripts/image-files.py`). La chiave **non** è sul server: il manifest viene
   scritto *non firmato*; lo script annota la versione in attesa (versione, commit e lo sha256 del manifest) in
   `build/pending-release`, stampa che cosa eseguire e si ferma.
3. **Firma, sul computer del proprietario.** Su un computer con OSYR il proprietario esegue `osyr release sign`: l'immagine contiene
   lo script ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/release.py}} lo esegue, solo per una persona a un
   terminale; l'assistente non può). Altrove è `sh sign-release.sh`. Senza argomenti lo script legge quella nota dal server (tre
   righe, ciascuna controllata nella sua forma esatta); i valori si possono anche scrivere. La chiave si cerca in `~/.ssh`, (`OSYR_KEY` sceglie un altro percorso). {{file:scripts/sign-release.sh}} scarica quindi il commit da GitHub, lo mostra e
   chiede. Firma il tag `vX.Y.Z` (con "OSYR vX.Y.Z" e lo sha256 dell'immagine all'interno) e il manifest, verifica entrambi
   rispetto agli `update-signers` di quello stesso commit, e solo allora li invia al server.
4. **Seconda esecuzione, lo stesso comando.** (Entrambe le esecuzioni di `img`, `vbox` e `hyperv` chiedono prima a `scripts/weekly-guard.py`
   se la build settimanale occupa la cartella di build, e si fermano se è così: [[build-and-image#weekly]]; uno script del progetto, non nell'immagine.) Invia `main` e il tag, controlla la firma del manifest e che il tag
   nomini lo sha256 di questa immagine, poi pubblica l'immagine di aggiornamento, l'immagine, l'elenco e gli oggetti, e il manifest
   **per ultimo** (chi lo legge trova già ciò che nomina), controllando dall'esterno che il sito web serva gli stessi
   byte. Una volta che la firma è buona rimuove `build/pending-release`. `scripts/publish.sh vbox` crea poi l'`.ova` per VirtualBox. `scripts/publish.sh hyperv` crea allo stesso modo `osyr.vhdx.zip` (sperimentale, non provato su Hyper-V): un VHDX dinamico di 32 GiB, controllato con `qemu-img` e avviato in QEMU in BIOS e in UEFI, poi messo in uno zip. Prima delle immagini pubblica il pacchetto del browser (`browser_publish`, in `releases/browser/`), perché
   il codice pubblicato si possa costruire; entrambe le esecuzioni controllano prima che il pacchetto ci sia e sia quello fissato dal commit
   dell'immagine (`browser_check`).
5. **Nessuna nuova versione in 90 giorni?** {{file:scripts/renew-manifest.sh}} crea lo stesso manifest con un `EXPIRES` successivo,
   firmato allo stesso modo (`sign-release.sh renew`).

{{file:scripts/render-web.py}} riempie i modelli del sito con ciò che è pubblicato, e {{file:scripts/make-og.py}}
crea l'immagine di anteprima che mostrano i social network.
{{file:scripts/publish-prune.sh}} toglie da `build/` ciò che una pubblicazione lascia indietro, e solo file che il sito
serve già byte per byte (o più vecchi). {{file:scripts/release.sh}} firmava i tag con una chiave sul server
fino alla v0.40.0 e non si usa più dalla v0.41.0.

Le pagine che riempie sono sei: la principale, informazioni, risultati (il confronto misurato del modello con uno più grande), aiuto, il registro delle modifiche e i download; `publish.sh` copia le stesse sei.

:::why
La chiave della release non tocca mai il server di build, quindi chi vi si fosse introdotto potrebbe costruire un'immagine ma non firmarne una.
Il computer controlla altre due volte: il manifest deve nominare l'hash di ciò che scarica, e l'elenco firmato deve corrispondere a
ogni file che scrive.
:::

## Il controllo giornaliero {#check}

{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} avvia
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.service}} 15 minuti dopo l'avvio e poi ogni giorno
(`Persistent=true`, così un computer che era spento recupera; fino a 30 minuti di ritardo casuale). Il servizio esegue
`osyr update code notify` (`code_notify`) come root, con limiti systemd, e **non installa nulla**. Se `AUTO_CHECK=yes`,
cerca una nuova immagine (disco installato), poi nuovo codice, e avvisa un amministratore una volta per versione
(`notify_once`, ricordato in `/var/lib/osyr/update-notified`; `send_to_admin` in `notify.py` conserva l'avviso per il
prossimo amministratore che fa l'accesso se nessuno è davanti allo schermo). L'assenza di rete si salta in silenzio. `osyr sys fix` può mettere in pausa il controllo
fino a 24 ore ([[diagnostics]]).

## Cosa non fa {#limits}

- Nulla si installa da solo: una persona dice sempre sì.
- Un aggiornamento del codice non può cambiare il kernel né il bootloader di un sistema in funzione: arrivano con un'immagine.
- Sul canale `main` non si controlla nessuna firma, e la domanda lo dice ogni volta.
- Il codice di aggiornamento gira come root e si fida del tag firmato; non può proteggere da una chiave di firma rubata e
  non ancora ritirata.
