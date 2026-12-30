---
id: when-an-update-arrives
title: Cosa succede quando arriva un aggiornamento
summary: Il controllo giornaliero, l'avviso, la firma e la copia nell'altro slot, l'avvio di prova e il mantenimento della nuova versione o il ritorno indietro.
commit: be28ecde
---

Questo percorso segue una nuova **immagine di sistema** (non solo nuovo codice) su un OSYR installato su un disco, dal giorno in cui il
progetto la pubblica fino a quando il computer l'ha tenuta. I nomi in grassetto sono i programmi che agiscono a ogni passo. I
pezzi sono spiegati in [[updates]]; cosa succede se la corrente manca nel mezzo è in
[[when-power-fails-during-update]].

## Il computer lo scopre {#finds-out}

1. **systemd** avvia {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-update-check.timer}} 15 minuti dopo
   l'avvio e poi una volta al giorno. Se il computer era spento a quell'ora, il controllo gira quando viene acceso.
2. Il timer avvia `osyr-update-check.service`, che esegue `osyr update code notify` come root: `code_notify` in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/update.py#code_notify}}. Si ferma subito se `AUTO_CHECK` in
   `/etc/osyr/update.conf` non è `yes`.
3. Su un disco installato chiama `image_check` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/image.py#image_check}}).
   Scarica `osyr.img.xz.manifest` e il suo `.sig` da `IMAGE_URL`, controlla la firma rispetto alle chiavi in
   `/etc/osyr/update-signers` (`verify`), rifiuta un manifest oltre la sua data `EXPIRES`, e chiede a git se il commit
   che nomina è più recente di quello installato (`is_newer`). Senza rete lo dice e riprova domani.
4. Se c'è una versione più recente, **notify_once** lo dice a un amministratore una volta per versione: un avviso sul desktop
   "New OSYR version available ... type /update in the OSYR chat" (Nuova versione di OSYR disponibile ... digita /update nella chat di OSYR). Se un amministratore è davanti allo schermo lo vede subito;
   altrimenti aspetta il prossimo amministratore che fa l'accesso. Non è stato installato nulla.

## La persona dice sì {#apply}

5. Nella chat, un amministratore digita `/update`. Questo esegue `osyr update apply` (`update_apply`), che controlla di nuovo
   e chiama **image_apply**. Il comando per prima cosa rifiuta una versione che non può aprire le cartelle personali cifrate
   (`UPDATE_IMAGE_NO_HOMES`) e, dal registro della prova, un aggiornamento precedente ancora in prova (`UPDATE_IMAGE_TRIAL`). Dice
   quanto verrà scaricato e chiede "Update now?" (Aggiornare ora?). Non è ancora stato cambiato nulla.
6. Dopo il sì, `image_apply` prende il blocco dello slot e, in `_apply_to_slot`, legge `grubenv`: un keep o un rollback
   ancora in attesa di un riavvio viene rifiutato qui (`UPDATE_IMAGE_RESTART_FIRST`). Poi unisce in questo sistema le eventuali
   modifiche agli account che l'altro slot ha fatto e questo non ha visto (`image_accounts`), e rimuove il vecchio registro
   della prova. Da qui in poi, l'altro slot viene riscritto.
7. Costruisce il nuovo sistema nell'altro slot. Normalmente **file per file** (`files_update`): un file system nuovo, ogni
   file copiato dal sistema in funzione quando il suo hash corrisponde all'elenco firmato, scaricati solo i file cambiati, e
   poi tutto riletto e controllato rispetto all'elenco. Se questo fallisce, scarica e scrive invece l'immagine intera.
8. Sposta lo stato di questo computer nel nuovo sistema (`migrate`): lingua, fuso orario, wifi e Bluetooth, gli
   account (persone, password, amministratori), le impostazioni modificate dalla persona in `/etc/osyr` e, su un computer con una persona, il prompt salvato più recente del modello locale (`carry_llama_slot`: il prompt intero e la sua testa, la testa anche quando è l'unica), così la prima risposta dopo l'aggiornamento non aspetta di leggerlo. Poi `sync_code` porta il codice del nuovo sistema all'
   ultima release firmata.
9. Per ultimo, `set_boot` scrive i file di [[glossary#grub|GRUB]]: `slot=` resta il sistema **vecchio**, `try=` nomina quello **nuovo**. `write_trial`
   registra "nuovo sistema in prova" in `/home/.osyr-image-trial`. Il comando finisce con "Restart the computer to start
   it." (Riavvia il computer per avviarlo.)

## L'avvio di prova {#trial}

10. La persona riavvia. **GRUB** legge `grubenv` ([[boot-and-slots]]): `try` è impostato, quindi avvia il nuovo sistema
    **una volta** e cancella `try` prima di farlo.
11. Se gli account di questo sistema sono segnati come vecchi, o ci sono note di modifiche agli account in attesa, **osyr-accounts-merge.service**
    li unisce prima che qualcuno possa fare l'accesso ([[people-and-homes#both-slots]]).
12. **osyr-boot-ok.service** ({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-boot-ok.service}}) esegue
    `osyr update image confirm`, `image_confirm`. Vede che lo slot in funzione non è quello che `grubenv` chiama buono, quindi
    questa è una prova: scrive il registro come `waiting` e comincia a osservare.
13. La persona fa l'accesso ([[when-you-log-in]]). Confirm annota l'ora dell'accesso e controlla ogni pochi secondi che
    [[glossary#sway|sway]] risponda e che il modello non sia fallito.

## Tenuto, o indietro {#kept}

14. Quando entrambi hanno retto per 45 secondi (confirm si arrende se non sono comparsi entro 5 minuti dall'accesso), scrive `slot=` come questo sistema in
    `grubenv`, aggiorna `SLOT=` in `/etc/osyr/install.conf` e rimuove il registro della prova. Da ora in poi questo è il sistema
    buono, e il vecchio nell'altro slot è la versione precedente a cui torna `osyr update image rollback`.
    Finito il controllo, l'unità avvia anche {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-old-firefox.service}}. Solo se la versione in esecuzione è quella tenuta,
    cancella la copia del Firefox di Mozilla che le versioni fino alla v0.76.0 scaricavano in `/home/.osyr/firefox` e che lo slot precedente richiedeva.
15. Se il desktop o il modello non partono in tempo, confirm scrive `unkept` con il motivo, mostra un avviso critico
    all'amministratore e **non** cambia `grubenv`. Il riavvio successivo torna al vecchio sistema.
16. Se il nuovo sistema non raggiunge affatto confirm (il kernel non si carica, un panic, la modalità di emergenza, il computer
    si è riavviato prima dell'accesso), l'avvio successivo è comunque il vecchio sistema, perché `grubenv` non è mai cambiato. La modalità di emergenza
    in un avvio di prova riavvia da sola dopo 10 secondi (`osyr update image fallback`). Il confirm del vecchio sistema segna allora la prova
    `unkept`, e all'avvio del desktop `osyr update image notice` dice "The new OSYR version was not kept" (La nuova versione di OSYR non è stata tenuta), con come
    riprovare (`osyr update image keep`).

:::note
Una persona che spegne il computer in modo ordinato mentre la nuova versione è sotto controllo non perde la prova.
Mentre il sistema si ferma, **osyr-boot-rearm.service** esegue `osyr update image rearm`, che arma di nuovo `try` se finora nulla
è fallito e sono stati usati meno di tre avvii; l'avvio successivo è di nuovo la nuova versione. Un'interruzione di corrente o un
crash non lo eseguono, quindi quei casi finiscono ancora come dice il passo 16. Vedi [[updates#trial]]. Mentre il controllo è in corso, un avviso sul desktop lo dice,
e un altro dice quando la versione viene tenuta.
:::

:::why
Tutto ciò che precede il passo 9 può fallire senza danno: il sistema in funzione non viene mai scritto. Tutto ciò che viene dopo
lo decide un piccolo file che GRUB legge, e il valore predefinito di quel file è il vecchio sistema. Una nuova versione viene
tenuta solo quando la persona è davvero riuscita a usarla.
:::
