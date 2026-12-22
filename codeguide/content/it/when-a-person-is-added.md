---
id: when-a-person-is-added
title: Cosa succede quando un amministratore aggiunge una persona
summary: Da osyr people add nel terminale al primo accesso della nuova persona: sudo, l'account, la cartella personale cifrata, la frase di recupero e l'altro slot.
commit: 2e7aa764
---

Questo percorso segue un solo comando, `osyr people add ana`, digitato da un amministratore su un OSYR **installato**, fino a quando
Ana fa l'accesso per la prima volta. (Sulla chiavetta USB il comando viene rifiutato: la chiavetta tiene una sola persona.) I nomi in
grassetto sono i programmi che agiscono a ogni passo. Cosa sono i pezzi, e perché una cartella personale è cifrata per ogni persona, è in
[[people-and-homes]]; questa pagina segue solo l'ordine degli eventi.

## Prima che qualcosa venga eseguito {#before}

1. L'amministratore apre un terminale e digita `osyr people add ana` (aggiungi `--admin` per rendere anche Ana un
   amministratore). **osyr** ([[osyr-cli]]) trova il comando in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#add}}. Rifiuta
   di proseguire senza un terminale (`NEEDS_TERMINAL`: le domande non si fanno mai nella chat, e l'assistente può
   eseguire solo `osyr people list`) e sulla chiavetta (`STICK`). Controlla anche già il nome
   (`name_refusal` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#name_refusal}}: lettere minuscole, cifre, `_` e
   `-`, fino a 32 caratteri, non un nome di sistema, non un account esistente).
2. **osyr** chiama `run_root`, che avvia l'aiutante root {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}} tramite
   `sudo`. **sudo** chiede la password **propria** dell'amministratore, in questo terminale. La regola per il gruppo `wheel`
   è `%wheel ALL=(ALL:ALL) ALL` (`/etc/sudoers.d/wheel`): di proposito non c'è alcuna regola che salti la password per
   questo aiutante. Chiunque non sia un amministratore si ferma qui (`NOT_ADMIN`).

## L'aiutante root parte {#root}

3. **osyr-people-root** controlla di girare come root, imposta la sua umask a 0077, spegne i file core e si rende "non
   scaricabile" (`undumpable`), così nessun altro programma può leggere la sua memoria mentre vi si trovano una nuova password e una [[glossary#recovery-phrase|frase di recupero]].
   Poi `root_main` in `people.py` legge il comando e chiama `root_add`.
4. `root_add` controlla, in ordine: che sia un disco installato; che il disco possa dare una cartella personale cifrata
   (`encryption_problem`: un computer installato prima della v0.60 non ha una cartella per le chiavi delle cartelle personali, o ha una `/home` fatta
   senza supporto alla cifratura, e gli viene detto di reinstallare); e di nuovo il nome, ora con i veri file degli account.
5. Chiede la password di Ana, due volte (`ask_new_password`, tre tentativi). La regola (`password_problem`): almeno
   `PASSWORD_MIN_LEN` (12) caratteri, e nulla che `factorypw.refusal` rifiuti (la [[glossary#factory-password|password di fabbrica]], il
   nome, una riga della tastiera, una parola che tutti provano). Il motivo è severo: questa password è anche la chiave dei file di Ana.

## L'account e la cartella personale vengono creati {#create}

6. Prima che qualcosa cambi, `accounts_changing` chiama `accounts_note`, che scrive una riga nel file delle pendenze su
   `/home` per dire che gli account di questo slot stanno per cambiare. Entrambi gli slot di sistema vedono `/home`, quindi se la corrente manca
   a metà l'altro slot lo viene a sapere comunque ([[boot-and-slots]]).
7. `create_account` sceglie il numero utente (`next_uid`: sopra ogni numero che una persona abbia mai avuto, così il numero di una
   persona rimossa non viene mai dato a una nuova) ed esegue `useradd -M -U -u ...` con i gruppi `osyr-people` (e
   `wheel` per `--admin`). `-M` significa "non creare la cartella personale": la crea l'aiutante, cifrata fin dal primo momento.
8. Viene eseguito **osyr-homekey create** ([[people-and-homes#create]], codice in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}).
   La password arriva sul suo standard input; la nuova frase di recupero torna sul descrittore di file 3. In `make_home`
   crea la `/home/ana` vuota, estrae una chiave casuale, dà la chiave al kernel, imposta la politica di cifratura sulla
   cartella vuota, scrive il [[glossary#key-file|file della chiave]] con due [[glossary#protector|protettori]] (uno sigillato dalla password, uno dalla frase di recupero),
   copia `/etc/skel` nella cartella personale mentre la chiave è caricata, toglie di nuovo la chiave e solo allora dà la cartella ad Ana e imposta la sua password con `chpasswd`. Poiché è stato un amministratore a scegliere questa password, `create_account` lo chiama come
   `osyr-homekey create ana --must-change`, e il file della chiave viene segnato `must_change`. Poi `people.py` imposta ancora una volta la password e rimuove ogni scadenza della password (`set_password`).
9. Se qualcosa nei passi 7 o 8 fallisce, l'account viene rimosso di nuovo (`userdel`) e la nuova cartella personale e il file della chiave vengono
   cancellati: non resta nessun account in grado di fare l'accesso senza una cartella personale cifrata.

## La frase di recupero {#phrase}

10. **osyr-people-root** mostra la frase una sola volta, sul terminale: 14 gruppi di 4 caratteri (`phrase_of`). All'
    amministratore viene chiesto di scriverla su carta e poi di digitare di nuovo **due** gruppi scelti a caso
    (`confirm_phrase`, `CONFIRM_GROUPS = 2`; Invio mostra di nuovo la frase, tre tentativi sbagliati la fermano). Quando è giusta,
    lo schermo viene ripulito. Il testo dice che la frase è **temporanea** (`temporary=True`): l'amministratore la dà
    ad Ana con la password, e apre i suoi file solo fino al suo primo accesso (passo 16).
11. Se la frase non viene confermata, o l'amministratore digita `cancel`, `undo_create` rimuove di nuovo l'account e la
    cartella personale, e il risultato è `PHRASE_NOT_CONFIRMED`: nessuno viene aggiunto. OSYR non conserva copie della frase e nessun
    amministratore può aprire i file di Ana senza di essa, quindi una frase che nessuno ha scritto sarebbe peggio di nessun account.

Per le installazioni da script c'è un secondo modo: `--password-file` e `--phrase-file` insieme. La frase viene allora
scritta in un nuovo file con modo 0600 (`write_new_file`) invece di essere mostrata.

## L'altro slot, e la fine del comando {#slot}

12. `update_admins_record` aggiorna la riga `ADMINS=` di `/etc/osyr/install.conf` perché segua il gruppo
    `wheel`.
13. Quando il blocco di `accounts_changing` finisce, `accounts_carry` segna come vecchia la root dell'**altro** slot di sistema
    (`image.mark_stale`): al successivo avvio di quello slot, **osyr-accounts-merge** unisce il nuovo account prima di qualunque
    accesso (`osyr update image accounts`, {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-accounts-merge.service}}). Una persona in
    uno slot e non nell'altro è esattamente il problema che questo risolve; le regole sono in [[updates]]. Se la nota non ha potuto
    essere scritta, un'aggiunta prosegue comunque (una rimozione verrebbe rifiutata).
14. **osyr-people-root** stampa una riga JSON (`{"ok": true, ...}`); **osyr** la trasforma in "ana was added. ana logs
    in with that password on the login screen, and there chooses a password of their own and gets a recovery phrase
    of their own: yours then stop opening ana's files." (ana è stata aggiunta. ana fa l'accesso con quella password nella schermata di accesso, e lì sceglie una password propria e riceve una frase di recupero propria: le tue smettono allora di aprire i file di ana.) La parte dell'amministratore è finita.

## Il primo accesso di Ana {#first-login}

15. La prossima volta che compare la schermata di accesso, **osyr-getty** elenca di nuovo le persone da `/etc/passwd` e
    `/etc/group`, quindi il nome di Ana c'è. Il percorso da qui è [[when-you-log-in]]: password, [[glossary#pam|PAM]], e
    `osyr-homekey open` che apre la chiave.
16. L'amministratore ha scelto la prima password di Ana, quindi il suo file della chiave porta `must_change`. Quando `osyr-homekey open`
    apre la sua cartella personale lo dice, e il modulo PAM mette `OSYR_MUST_CHANGE=1` nella sua sessione. **osyr-session --login**
    le chiede allora, prima che parta il suo desktop, la sua password attuale e una nuova tutta sua
    (`forced_change_main` in `login.py`). La stessa password di nuovo viene rifiutata (`SAME_PASSWORD`). Per prima cosa scrive il
    promemoria `~/.local/state/osyr/phrase-due` nella sua cartella personale (`mark_phrase_due`); poi **osyr-homekey passwd** aggiunge la
    nuova password, e in un'ultima scrittura del file della chiave toglie la password dell'amministratore, sostituisce il protettore di recupero
    con uno fatto da una **nuova frase** e cancella il segno ([[people-and-homes#must-change]]). La nuova frase torna nella
    risposta dell'aiutante; Ana la vede una volta e digita di nuovo due gruppi (`own_phrase_step`), e il promemoria sparisce. Da
    ora in poi né la password né la frase che l'amministratore ha visto aprono la sua cartella personale (la chiave della cartella stessa resta la stessa: [[people-and-homes#limits]]). Se lascia la password
    vuota, la sessione termina e la domanda torna al successivo accesso; se si ferma prima di digitare di nuovo la frase, il suo
    accesso successivo gliene fa fare un'altra (`phrase_due_main`). Su una console di testo gli stessi passi girano da
    `/etc/profile.d/osyr-home.sh` ([[login-and-session#session]]). Un ripristino fatto da un amministratore
    (`osyr people password`) finisce allo stesso modo; vedi [[when-you-forget-your-password]].
17. La cartella personale di Ana non ha ancora un file `firstboot-done`, quindi **osyr-firstboot** gira una volta per Ana: le domande personali
    (lingua, tastiera, aspetto, e un assistente facoltativo tutto suo). La sua domanda sulla password viene saltata, perché il
    segno è stato cancellato al passo 16. Le domande sulla macchina stessa vengono
    fatte solo a un amministratore e una sola volta per macchina. Vedi [[install-and-first-start]].

:::why
Il comando è diviso in due di proposito. La parte anteriore gira come amministratore e si limita a chiedere e mostrare; l'aiutante
root fa ogni cosa pericolosa, controlla da sé ogni nome, e riceve i segreti solo sullo standard input. E
l'account non resta mai fatto a metà: ogni passo che può fallire è seguito dal suo annullamento, e l'altro slot viene avvisato
**prima** della modifica, non dopo, così un'interruzione di corrente non fa perdere nulla.
:::

## Cosa può andare storto {#fails}

| Cosa succede | Il codice di risultato |
| --- | --- |
| un nome non ammesso, o già usato | `BAD_NAME`, `SYSTEM_NAME`, `EXISTS` |
| la password è troppo corta o troppo facile | `WEAK_PASSWORD` |
| nessuna password scelta | `NO_PASSWORD` |
| la frase non è stata digitata di nuovo correttamente | `PHRASE_NOT_CONFIRMED` |
| una vecchia installazione senza chiavi delle cartelle personali | `NO_ENCRYPTION` |
| esecuzione dalla chiavetta USB | `STICK` |
| al primo accesso, la password dell'amministratore digitata di nuovo come nuova | `SAME_PASSWORD` |

I comandi delle persone sono provati senza root da `tests/people_cases.py`, con i sostituti di prova di
[[tests-and-bench]] al posto del kernel.
