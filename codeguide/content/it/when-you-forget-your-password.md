---
id: when-you-forget-your-password
title: Cosa succede quando dimentichi la password
summary: Il "Forgot your password?" della schermata di accesso, la frase di recupero su una console di testo, e cosa un amministratore può e non può fare senza la frase.
commit: 4d608411
---

Questo percorso parte dalla schermata di accesso di un OSYR **installato**, quando una persona non ricorda la sua password. Ci
sono due strade. Con la **frase di recupero** (i 14 gruppi di lettere e numeri che sono stati mostrati, una sola volta, quando l'
account è stato creato) nulla è perso. Senza di essa, un amministratore può dare alla persona una nuova password, ma i vecchi file
restano bloccati. I nomi in grassetto sono i programmi che agiscono a ogni passo. Perché i file siano legati alla password
è spiegato in [[people-and-homes]].

## Strada 1: la persona ha la frase {#phrase}

1. Nella schermata di accesso ([[when-you-log-in]]) l'elenco dei nomi ha una scelta in più alla fine, **Forgot your
   password?** (Password dimenticata?) (`self.users + [self.w["forgot"]]` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-greeter}}). La persona scende
   fino ad essa e preme Invio.
2. **osyr-greeter** scrive un piccolo file marcatore (`recover`) e termina. Questo termina **greetd**, e quindi termina di proposito la
   schermata grafica.
3. **osyr-getty** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-getty}}) vede che [[glossary#greetd|greetd]] è terminato e che il marcatore esiste. Non è
   un fallimento, quindi non ripiega sull'accesso di testo con il suo messaggio "screen not available" (schermata non disponibile). Ferma la
   sessione utente della schermata, porta la prima console al testo, la ripulisce ed esegue la console di recupero come root,
   leggendo e scrivendo su quella stessa console.
4. La console è `recover_console` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/login.py#recover_console}}. Stampa un titolo e
   una breve spiegazione nella lingua della schermata di accesso (le sette lingue di OSYR sono in `console_words`) e chiede il
   **nome utente**. Una risposta vuota la termina; un nome che non è nell'elenco delle persone viene rifiutato (`no_person`).
5. Prima di chiedere la frase, la console chiede a [[glossary#pam|PAM]] se questo account può essere recuperato (`recover_account_ok`). Il servizio PAM
   usato è {{file:board/osyr/rootfs-overlay/etc/pam.d/osyr-recover}}, stretto di proposito:
   - `auth` è `pam_deny.so`: **nessuno si autentica attraverso di esso**, la prova è la frase;
   - `account` chiede solo che la persona sia in `osyr-people`, non sia bloccata da `pam_faillock.so`, e non sia bloccata né
     scaduta in `/etc/shadow` (`pam_unix.so`);
   - anche `password` e `session` sono `pam_deny.so`: questo servizio non può cambiare una password tramite PAM e non apre mai
     una sessione, e non carica mai `pam_osyr_home.so`.

   Se l'account viene rifiutato, la persona vede `ACCOUNT_LOCKED` e può provare un altro nome.
6. La console chiede la **frase di recupero** (digitata nascosta). `secret_of` in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/multiuser.py#secret_of}} per prima cosa controlla la sua forma: spazi, trattini e maiuscole
   non contano, `O`, `I` e `L` sono lette come `0`, `1` e `1`, devono esserci 14 gruppi da 4, e un piccolo valore di controllo dentro
   la frase scopre un errore di digitazione. Una frase con un errore viene rifiutata qui ("check the 14 groups and type it
   again", controlla i 14 gruppi e digitala di nuovo) e **non viene contata** nel limite di frequenza del passo 8 (l'aiutante non viene nemmeno chiamato).
7. Chiede la **nuova password** due volte (`_new_password`; almeno 12 caratteri; l'aiutante poi ne rifiuta una debole). La
   console si arrende dopo tre giri (`tries=3`) o dopo 300 secondi di silenzio (`timeout`).
8. La console avvia **osyr-homekey recover** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-homekey}}, codice in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py}}) e scrive il nome, la frase e la nuova password sul suo standard
   input, mai su una riga di comando. `Homekey.cmd_recover` dell'aiutante
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/homekey.py#Homekey.cmd_recover}}):
   - controlla ancora una volta che il nome sia una persona e che l'account non sia bloccato (`account_refusal`);
   - applica il limite di frequenza per questa persona e questo tipo di tentativo (`tries_allowed`): 5 tentativi sbagliati in 15 minuti, poi
     uno al minuto. Oltre, la risposta è `RATE_LIMITED` e la console smette di chiedere;
   - apre il **protettore di recupero** del [[glossary#key-file|file della chiave]] con la frase (`unwrap`, [[glossary#argon2id|argon2id]] e ChaCha20-Poly1305,
     circa 2 secondi di proposito). Una frase sbagliata è `BAD_SECRET` e viene contata;
   - controlla che la nuova password sia abbastanza forte, poi chiama `Homekey.change_password`: aggiunge un nuovo [[glossary#protector|protettore]] di password
     sigillato con la nuova password, esegue `chpasswd`, e solo allora scarta il vecchio protettore di password. Un'interruzione di corrente nel
     mezzo lascia sempre una password che apre la cartella personale. Mantiene il `must_change` del file della chiave com'era
     (`clear=False`): la frase usata può essere quella che un amministratore ha visto, quindi una persona che doveva ancora scegliere la
     propria password e la propria frase viene interpellata al successivo accesso come prima ([[people-and-homes#must-change]]).
9. La chiave della cartella personale stessa non cambia mai, quindi **nulla nella cartella personale viene ricifrato** e nessun file va perso. La vecchia password
   semplicemente smette di aprirla. Come per ogni cambio di password, la modifica viene annotata per l'altro slot di sistema
   prima che `chpasswd` giri, e portata a quello slot dopo, così non continua ad accettare la vecchia password dopo un
   riavvio (`then_stale_other`; vedi [[updates]]).
10. In caso di successo la console azzera il conteggio degli accessi falliti della persona (`reset_faillock`: `faillock --user NAME --reset`).
    Senza questo, i tentativi sbagliati fatti con la password dimenticata potrebbero bloccare fuori quella nuova. Dice "Your new
    password is ready" (La tua nuova password è pronta) e aspetta Invio.
11. **osyr-getty** termina e systemd lo avvia di nuovo: torna la schermata di accesso, e la persona fa l'accesso con la nuova
    password come in [[when-you-log-in]].

La frase resta valida. Se una persona ne vuole una nuova, `osyr people recovery` la sostituisce (è `cmd_recovery`; dopo
questo la vecchia frase smette di funzionare).

:::why
Il recupero gira in una console di testo, come root, avviata da `osyr-getty`, e non dentro la schermata grafica. La
schermata non ha privilegi di proposito: è un account senza password, senza cartella personale e senza rete. Un passo che richiede
root e maneggia una [[glossary#recovery-phrase|frase di recupero]] non appartiene a essa. Il costo è che la schermata termina per un momento; il vantaggio è
che il codice sulla schermata non vede mai una frase.
:::

## Strada 2: nessuna frase, un amministratore ripristina {#reset}

Se anche la frase è perduta, i file non possono essere aperti da nessuno: la chiave che li apre è sigillata solo dalla
password e dalla frase, e non c'è una copia dell'amministratore ([[people-and-homes#recovery]]). Ciò che un amministratore
può fare è far ricominciare la persona.

1. Un amministratore, in un terminale, esegue `osyr people password NAME` (`password` in
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/people.py#password}}). Stampa chiaramente che i file della persona sono persi per lei,
   che vengono messi da parte **ancora cifrati**, e che il "forgot password" della schermata di accesso è meglio se la frase
   esiste. Chiede `[y/N]`.
2. **osyr** avvia **osyr-people-root** con `sudo`; sudo chiede la password propria dell'amministratore
   ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-people-root}}). `root_password` rifiuta di ripristinare **se stessi** (`SELF`: usa `passwd`)
   e chiede la nuova password due volte.
3. Dentro la modifica che viene annotata per l'altro slot (`accounts_changing`), l'aiutante
   **osyr-homekey reset** (`Homekey.cmd_reset`) rifiuta mentre la persona ha fatto l'accesso (`BUSY`), poi termina eventuali suoi
   programmi e toglie la chiave se è ancora nel kernel ([[people-and-homes#sweep]]), e sposta la vecchia cartella personale **insieme al suo file della chiave** in `/home/.osyr-removed/NAME-DATE-TIME`. Se la frase
   salta fuori più tardi, quella cartella si può ancora aprire con essa.
4. `cmd_reset` poi chiama `make_home` come per una nuova persona: una cartella personale nuova, vuota e cifrata, un nuovo file della chiave con una nuova
   frase di recupero, e `must_change=True`, come per una persona aggiunta da un amministratore: la password è stata scelta da un
   amministratore, non dalla persona.
5. La nuova frase viene mostrata e due suoi gruppi vengono controllati (`confirm_phrase`, con `temporary=True`), come in
   [[when-a-person-is-added]]: è temporanea, e **osyr** lo dice: "At the next login NAME chooses a password of
   their own and gets a recovery phrase of their own: the ones shown here then stop working." (Al prossimo accesso NAME sceglie una password propria e riceve una frase di recupero propria: quelle mostrate qui smettono allora di funzionare.)
6. La persona fa l'accesso con la password scelta dall'amministratore. **osyr-homekey open** segnala `must_change`, quindi
   **osyr-session** avvia `forced_change_main` prima del desktop: la persona deve scegliere una password propria,
   non la stessa di nuovo (`SAME_PASSWORD`). `osyr-homekey passwd` poi sostituisce anche la frase di recupero e cancella
   il segno nella stessa scrittura, e la persona vede la propria nuova frase una volta e digita di nuovo due gruppi. Se lascia
   la password vuota o sbaglia cinque volte, la sessione termina.

Una persona la cui cartella personale è stata creata prima della v0.60 (una cartella personale semplice, senza file della chiave) è più semplice: cambia solo la password dell'account,
nulla viene spostato, e `osyr people password` lo dice nel suo risultato.

## Cosa un amministratore non può fare {#limits}

- Un amministratore **non può** leggere i file di una persona, né ridare la vecchia password: non esiste una copia della chiave fuori dai
  due protettori sigillati.
- Un amministratore **non può** ripristinare la propria password con il comando; ha bisogno della frase, o di un altro
  amministratore.
- Una persona che non ha né la password né la frase perde i suoi file. Il ripristino conserva la copia cifrata solo perché
  una frase trovata più tardi funzioni ancora.

I test di entrambe le strade sono in `tests/login_cases.py` (la console) e `tests/homekey_cases.py` (`recover`,
`reset`), eseguiti con il finto kernel descritto in [[tests-and-bench]].
