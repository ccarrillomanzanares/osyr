---
id: when-power-fails-during-update
title: Cosa succede quando manca la corrente durante un aggiornamento
summary: Perché un'interruzione in qualunque momento di un aggiornamento lascia un computer che si avvia: cosa è stato scritto dove, e cosa fa l'avvio successivo.
commit: 7da7a167109e
---

La batteria di un portatile può esaurirsi, o qualcuno può staccare la spina, in qualunque secondo di un aggiornamento dell'immagine. Questo percorso ripercorre
l'aggiornamento di [[when-an-update-arrives]] nello stesso ordine, e a ogni fase dice cosa c'è sul disco e
cosa fa l'avvio successivo. I nomi in grassetto sono i programmi che agiscono. I pezzi sono spiegati in [[updates]].

## Tre regole che lo rendono sicuro {#rules}

- **Il sistema in funzione non viene mai scritto.** Un aggiornamento scrive solo l'*altro* slot (A o B, [[boot-and-slots]]).
- **Un piccolo file decide l'avvio successivo.** [[glossary#grub|GRUB]] legge `/osyr/grub/grubenv` sulla partizione di avvio
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slots.py#grubenv}}): `slot` (il sistema buono) e `try` (avvia quest'
  altro una volta). L'aggiornamento lo cambia **per ultimo**, e il nuovo sistema cambia `slot` solo dopo aver dimostrato di funzionare.
  Fino ad allora il valore predefinito è il vecchio sistema.
- **Le cose che devono sopravvivere si scrivono in anticipo e si sostituiscono per intero.** Note, registri e file degli account vengono scritti
  in un file temporaneo e rinominati (`os.replace`), oppure aggiunti in coda e sincronizzati (`fsync`), così un'interruzione lascia il vecchio o il
  nuovo, non una metà. L'unica eccezione è `grubenv`, scritto sul posto di proposito: GRUB stesso scrive sopra i blocchi del file.

## Fase per fase {#stages}

1. **La domanda.** `image_check` e la domanda non cambiano nulla nel sistema: scrivono un file di firma in
   `/run` (vuoto dopo un riavvio) e scaricano il repository del codice nel suo clone, `/var/lib/osyr/src`, per confrontare
   le versioni. *Interruzione qui:* non è successo nulla.
2. **Unire le modifiche agli account nel sistema in funzione.** Se questo sistema è segnato come vecchio, o l'altro sistema ha annotato
   modifiche mai portate qui, **image_accounts** unisce gli account dell'altro slot in questo sistema (`merge_accounts`
   in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#merge_accounts}}). Scrive `/etc/subuid` e
   `/etc/subgid`, poi `/etc/shadow`, `/etc/gshadow`, `/etc/group` e `/etc/passwd` **per ultimo** (`ACCOUNT_FILES`), ciascuno
   in un nuovo file temporaneo che viene scaricato sul disco (`fsync`), rinominato sopra il vecchio, e la sua cartella scaricata sul disco
   (`_write_table`). Il [[glossary#stale-mark|segno di dato vecchio]] (`/var/lib/osyr/accounts-stale`) e le note vengono rimossi solo dopo l'unione.
   *Interruzione qui:* ogni file è il vecchio o il nuovo, intero. Finché `passwd` non è sostituito, nessuno di nuovo può fare l'accesso e
   nessuno manca, quindi il sistema è com'era per l'accesso; i file scritti prima dell'interruzione contengono al massimo righe
   che nessuno può ancora usare (una password, un gruppo o un intervallo per un nome che `passwd` non ha). Il segno e le note sono ancora
   lì, quindi al successivo avvio **osyr-accounts-merge.service** esegue di nuovo l'unione prima di qualunque accesso
   ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}); vede ancora il vecchio `passwd`,
   quindi decide lo stesso e finisce il lavoro. Un'unione interrotta da una versione più vecchia, che scriveva prima `passwd`, può aver
   lasciato una persona in `passwd` senza una riga in `shadow`; l'unione ripetuta trova una tale persona (stesso uid e gruppo su
   entrambi i lati, nessuna riga `shadow` qui) e le dà la sua password, il proprio gruppo e le appartenenze, come per una persona appena
   aggiunta ([[updates#accounts-merge]]). Questa riparazione è provata in `tests/image_cases.py`, non su una vera interruzione di corrente.
3. **Cancellare il registro della prova.** `clear_trial` rimuove `/home/.osyr-image-trial` sotto il blocco. Succede *prima* che
   l'altro slot venga toccato, così `keep` non può mai armare uno slot scritto a metà. *Interruzione qui:* nessun effetto su come parte il computer.
4. **Scrivere l'altro slot.** `mkfs.ext4`, poi i file copiati e scaricati (`fill_tree`), o l'intera immagine
   scritta (`write_root`), poi `migrate`, `sync_code` e `enable_units`. File per file, il nuovo file system viene sincronizzato (`sync`) e riletto (`verify_tree`) prima della
   fase successiva; l'immagine intera viene sottoposta a hash mentre si scrive e scaricata con `fsync`. Questo richiede minuti ed è il momento più probabile per un'interruzione. (Il prompt salvato del modello locale viene copiato nel nuovo sistema con un nome temporaneo e rinominato, quindi un'interruzione lascia al massimo un file temporaneo vagante nello slot che comunque viene riscritto.) Il file `/run/osyr/no-idle` impedisce intanto al computer di andare in sospensione.
   *Interruzione qui:* l'altro slot è un file system scritto a metà, ma `grubenv` non è stato toccato: `slot` è il sistema
   in funzione e `try` è vuoto, quindi l'avvio successivo è lo stesso sistema di prima. Si perdono due cose: la versione precedente
   in quello slot (finché l'aggiornamento non viene rieseguito, `rollback` non può tornare a essa) e i minuti spesi. I download
   non si perdono: l'immagine intera riprende da dove si era fermata (`download`, con `curl -C -`), e i file cambiati già
   scaricati in `/home/.osyr-update-objects` vengono tenuti se la loro dimensione è giusta (`fetch_objects`). Rieseguire l'aggiornamento
   riscrive lo slot dall'inizio.
5. **Scrivere i file di GRUB.** `set_boot` scrive `grub.cfg` con un nome temporaneo e lo rinomina, poi scrive `grubenv`
   sul posto (gli stessi 1.024 byte, `write_grubenv`, con `fsync`) ed esegue `sync`. *Interruzione prima della scrittura di `grubenv`:* come nella
   fase 4. *Interruzione dopo di essa:* `slot` è il vecchio sistema e `try` è il nuovo, che è esattamente lo stato finale; il
   registro della prova manca, ma il confirm del nuovo sistema ne crea uno proprio (fase 9). *Interruzione nel mezzo di quella
   singola scrittura:* le righe `slot=` e `try=` sono nei primi 40 byte del file, dentro il suo primo settore del disco; ciò che un disco conserva
   di un settore interrotto durante la scrittura dipende dal disco, e il codice di OSYR non lo controlla. `grub.cfg` imposta `slot=a`
   e un `try` vuoto prima di `load_env`, quindi se GRUB non riesce a leggere affatto il file quei valori restano (comportamento di GRUB,
   non provato su OSYR): parte il sistema A, che può essere il vecchio sistema o il nuovo.
6. **Il registro della prova.** `write_trial` scrive `/home/.osyr-image-trial` (file temporaneo, rinomina) con stato `pending`.
   *Interruzione qui:* come nella fase 5.
7. **Attesa del riavvio.** Nulla cambia sul disco. *Interruzione qui:* l'avvio successivo è l'avvio di prova, che è
   ciò che sarebbe stato il riavvio.
8. **Il primo avvio del nuovo sistema.** **GRUB** cancella `try` e lo salva (`save_env`) *prima* di caricare il kernel. Quindi
   qualunque cosa vada storta da questo punto, l'avvio successivo è `slot`, il vecchio sistema. La riga del kernel ha `panic=10`, quindi un
   kernel panic riavvia dopo 10 secondi. Se GRUB non riesce a caricare il nuovo kernel, `fallback="1"` in `grub.cfg` gli fa
   provare la voce 1, il sistema precedente. Se il nuovo sistema raggiunge la modalità di emergenza, `osyr update image fallback` riavvia
   dopo 10 secondi. *Interruzione di corrente qui:* parte il vecchio sistema. Il suo **osyr-boot-ok.service** (`image_confirm`) vede il
   registro della prova, lo segna `unkept` con il motivo "the new version did not start" (la nuova versione non è partita), e lo registra nel log. All'avvio del desktop
   **osyr update image notice** lo mostra una volta. L'avviso non sa distinguere un'interruzione di corrente da una versione difettosa; la persona può
   riprovare con `osyr update image keep`.
9. **La prova: attesa dell'accesso e del desktop.** `image_confirm` scrive il registro `waiting`.
   *Interruzione di corrente prima dell'accesso, o prima che il desktop sia rimasto attivo per 45 secondi:* l'avvio successivo è il vecchio sistema
   (`grubenv` dice ancora `slot=<old>`), e il suo confirm segna il registro `unkept` con "the computer was restarted before
   the new version could be checked" (il computer è stato riavviato prima che la nuova versione potesse essere controllata) (`LATE`; dopo diversi avvii, "restarted N times", riavviato N volte). *Uno spegnimento ordinato qui* è diverso:
   **osyr-boot-rearm.service** esegue `osyr update image rearm` mentre il sistema si ferma e arma di nuovo `try` (al massimo 3 avvii in tutto),
   a meno che il controllo non stesse già fallendo, quindi l'avvio successivo è di nuovo la nuova versione ([[updates#trial]]). Un'interruzione di corrente non lo esegue mai.
10. **Tenerlo.** Quando il nuovo sistema è sano, confirm scrive `slot=<new>` in `grubenv` (sul posto, con `fsync`),
    poi `SLOT=` in `/etc/osyr/install.conf`, poi rimuove il registro. *Interruzione dopo la scrittura di `grubenv`:* il nuovo sistema
    è quello buono. Se il registro resta, `settled_trial` vede che `grubenv` avvia già questo sistema e
    non arma nulla, rimuove il registro, e registra `trial-record-cleared`; senza quella regola un registro rimasto rifiuterebbe
    ogni aggiornamento successivo (`UPDATE_IMAGE_TRIAL`). `migrate` aveva già scritto il giusto `SLOT=` nel `install.conf` del nuovo sistema,
    quindi un'interruzione prima di quella riga non fa perdere nulla.

## Quando l'interruzione è in una modifica agli account {#accounts}

`osyr people add`, `remove`, `admin` e un cambio di password toccano i file degli account dello slot in funzione, e l'altro
slot deve saperlo ([[people-and-homes#both-slots]]). Il codice lo rende sicuro scrivendo in anticipo:

1. **accounts_changing** (`people.py`) scrive una nota in `/home/.osyr-accounts/pending` (`pending_add`: aggiunta in coda, `fsync`),
   *prima* di eseguire `useradd`, `userdel`, `gpasswd` o `chpasswd`. La nota nomina lo slot che ha fatto la modifica e, per
   una rimozione, il nome e l'uid della persona.
2. Dopo la modifica la porta avanti: monta l'altro slot, toglie una persona rimossa dai suoi file degli account e scrive
   lì il segno di dato vecchio (`accounts_carry`, `mark_stale`). La nota passa prima a `pending.taking` e viene cancellata solo
   quando il trasferimento è finito (`pending_take`, `pending_done`).
3. *Interruzione in qualunque punto intermedio:* la nota è ancora su `/home`, che entrambi gli slot vedono. Al successivo avvio
   **osyr-accounts-merge.service** (gira solo se esiste il segno di dato vecchio o una nota) esegue `image_accounts` prima di qualunque
   accesso. Le note scritte dall'**altro** sistema significano che questo è il più vecchio: gli account dell'altro slot vengono uniti in
   questo e le persone rimosse lì vengono tolte. Le note scritte da questo sistema vengono portate all'altro slot.
4. Una nota per una modifica che poi non è avvenuta è innocua: l'altro slot unisce gli account di questo, invariati. Una
   rimozione il cui `userdel` è fallito diventa una semplice nota "stale" (`pending_withdraw`) così nessuno che è ancora qui viene
   tolto.
5. Se la nota non si può scrivere (`/home` non montata, in sola lettura, piena), una modifica che toglie qualcosa
   (`people remove`, amministratore tolto) viene rifiutata prima che cambi qualunque cosa; le altre modifiche proseguono e vengono portate avanti dalla
   memoria.

Un aggiornamento del *codice* (`osyr update code apply`) è più semplice: salva i vecchi file, scrive ogni nuovo file con un nome temporaneo
e lo rinomina, e scrive per ultimo il nuovo commit (`write_current`: un file temporaneo scaricato sul disco e rinominato, così
il file del commit non è mai vuoto). Dopo un'interruzione lo stesso comando, rieseguito, finisce i file che sono
ancora vecchi.

:::why
Un'interruzione può lasciare solo uno di tre dischi: uno in cui non è cambiato nulla, uno in cui è danneggiato solo lo slot *inutilizzato*, o
uno in cui il nuovo sistema è armato per un solo tentativo. In ciascuno, `grubenv` nomina ancora il vecchio sistema come quello a cui
tornare. Il prezzo è onesto: un'interruzione durante la fase 4 costa la copia della versione precedente nel vecchio slot, non il computer.
:::
