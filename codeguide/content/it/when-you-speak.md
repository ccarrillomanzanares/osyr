---
id: when-you-speak
title: Cosa succede quando tieni premuto Super+Spazio e parli
summary: Dalla pressione del tasto alla risposta parlata: registrazione, Cohere Transcribe, il turno della chat e la voce di Piper.
commit: 9db4fdde
---

Questo percorso è il **push to talk** (premi per parlare): tieni premuto **Super+Spazio**, parli, rilasci, e l'assistente risponde sullo schermo e a voce. (La dettatura, **Super+Ctrl+Spazio**, condivide
i passi da 1 a 8 e poi scrive il testo invece; la conversazione a mani libere è un altro ciclo, descritto in [[voice]].) Deve essere aperta una finestra della chat, perché il testo viene
consegnato a essa. I nomi in grassetto sono i programmi che agiscono a ogni passo.

## Mentre tieni premuto il tasto {#hold}

1. **sway** vede il tasto. In {{file:board/osyr/rootfs-overlay/etc/sway/config}}, `bindsym --no-repeat $mod+space exec osyr-voice start` viene eseguito quando il tasto va giù, e
   `bindsym --release $mod+space exec osyr-voice stop` quando risale (`--no-repeat` perché tenere premuto il tasto non avvii molti registratori). Vedi [[desktop]].
2. **osyr-voice start** ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}}) chiama `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}}). Ammette una sola registrazione alla volta. Se una registrazione più vecchia è stata avviata da un tasto più di
   `LOST_S` (120 s) fa, il suo rilascio è andato perso, e viene scartata. Invia anche alla chat `FRONT_SIGNAL`, così la chat
   registra la finestra che avevi davanti in quel momento ([[voice-anywhere#front]]).
3. `voice.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#start}}) avvia **pw-record** (16 kHz, mono, 16 bit) che scrive un WAV nella cartella nascosta `/run/user/<uid>/osyr/`, e scrive lì il suo numero di processo in un file pid; il microfono è quello che sceglie `micpick.target()`: quello che hai scelto, altrimenti quello di una cuffia collegata, altrimenti il predefinito, fissato perché la registrazione non passi mai a un altro (novità della v0.72.0: la v0.71.0 non sceglieva mai quello di una cuffia; [[voice#micpick]]). Se quello scelto non c'è, la pressione lo dice e non registra nulla.
   Solo dopo di ciò zittisce la voce stessa di OSYR (`stop_speaking`), così il microfono non può sentire l'assistente, e chiede alla barra di mostrare il segno di registrazione.
4. `ptt.ensure_server()` avvia **osyr-voice serve** in secondo piano se non c'è nessun riconoscitore caricato. Quel processo esegue **asr-server** (il server di llama.cpp con Cohere Transcribe) su un socket nella cartella di runtime, così il modello si carica mentre parli.
   Se la modalità conversazione ne ha già uno, si usa quello. Il server resta per 300 secondi dopo l'ultima pressione (`IDLE_S`).

## Quando rilasci {#release}

5. **osyr-voice stop** esegue `ptt.stop()`, che ferma il registratore con SIGINT (così il WAV viene chiuso correttamente). Una registrazione più breve di 0,6 s (`MIN_SECONDS`) viene scartata e non succede nulla.
   Se il rilascio è stato così rapido che la pressione non aveva ancora avviato il registratore, lascia un file marcatore e la pressione rinuncia (`RELEASED_FIRST`).
6. Una registrazione tagliata abbassa di un gradino il guadagno della scheda (`mic_review`, da {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}}), con un avviso.
7. **La coda.** `voice.transcribe()` prende un biglietto (`ptt.queue`): una sola trascrizione alla volta, nell'ordine richiesto. Se una è già in corso, un avviso dice "Still understanding what you said before" (Sto ancora capendo ciò che hai detto prima).
8. **asr-server** legge il suono ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#recognise}}): attraverso il server caricato se è pronto (aspetta fino a `LOAD_WAIT`, 60 s, un server ancora in caricamento), oppure attraverso un server avviato per questa sola lettura. La lingua viene dalla tua impostazione
   (`osyr audio voice language`); se non ne hai impostata una, viene indovinata dalle parole, ripiegando sull'ultima lingua sentita o su quella del sistema ([[voice]] ha le regole). Una registrazione senza voce non viene mai inviata al modello (inventerebbe una frase), e una sotto i 3 s viene letta nella lingua attesa. Il catalano non viene ascoltato: te lo dice chiaramente e non viene consegnato nulla. Il risultato è il testo e la lingua.

## Alla chat e ritorno {#chat}

9. **osyr-voice** chiama `voice.deliver()`, che scrive `{"text", "lang"}` in `chat.inbox` nella cartella nascosta `/run/user/<uid>/osyr/` e invia il segnale SIGUSR1 a **osyr-chat** (il suo pid è in `chat.pid`, lì).
   Le parole già in attesa nella casella vengono conservate: le nuove vanno dopo. Senza una chat aperta senti solo "No chat window is open." (Nessuna finestra di chat è aperta.) e il passo finisce.
10. **osyr-chat** si sveglia, legge la casella (`read_inbox`) e prende le parole come tuo messaggio successivo. Avvia un turno con la lingua parlata, come se avessi digitato la riga ([[assistant]] descrive un turno:
    il modello, gli strumenti, le guardie). Se eri in un'altra finestra, il turno è **da lontano**: non cambia alcun desktop né
    alcun fuoco, e ogni domanda che ha per te viene posta nel prompt flottante ([[voice-anywhere]]).
11. Quando la risposta è finita, `answered()` in `osyr-chat` vede che il tuo messaggio era parlato (è impostata una lingua parlata) e chiama `voice.speak()` con la risposta. (Nella modalità conversazione la risposta era già stata detta a pezzi.)

## La risposta parlata {#answer}

12. `voice.speak()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}}) per prima cosa controlla che il push to talk non stia registrando di nuovo (se lo fa, salta e il testo resta sullo schermo). Toglie i segni di markdown, sceglie il motore con `tts_engine`
    (**Piper** se la lingua ha una voce e tu non abbia scelto **espeak** e una misura ancora valida non dica che Piper è troppo lento su questo computer: [[voice#tts-engine]]), e avvia una voce nel proprio gruppo di processi.
13. Con [[glossary#piper|Piper]], **osyr-say-piper** legge la risposta frase per frase: **sherpa-onnx** scrive ogni frase come WAV mentre **pw-play** riproduce quella precedente, così la voce parte entro un paio di secondi.
14. Quando la voce finisce, **osyr-speak-done** scrive una riga nel log degli strumenti (motore, lingua, tempo e codice di uscita, mai le parole). Se la voce è fallita, la chat te lo dice una volta.

Se premi di nuovo **Super+Spazio** mentre parla, il passo 3 la interrompe subito.

## Dove guardare dopo {#next}

- [[voice]] spiega ogni pezzo in modo più approfondito: la coda, i modelli, i motori, il livello del microfono.
- [[voice-anywhere]] copre la finestra davanti, il prompt flottante (Super+A) e i turni da lontano.
- [[calls]] copre cosa succede quando il microfono serve invece per una chiamata.
