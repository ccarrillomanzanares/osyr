---
id: voice
title: Voce: ascoltare, parlare e conversare
short: Voce
summary: Premi per parlare, dettatura e conversazione a mani libere: registrazione con PipeWire, Cohere Transcribe 2.0 Nano (eseguito dal server di llama.cpp) per le parole, voci Piper tramite sherpa-onnx per le risposte.
commit: 27a42373
---

## Perché esiste questo pezzo {#why}

OSYR è pensato per persone che magari non vogliono scrivere. Così all'assistente si può parlare e può rispondere a voce. Due regole
danno forma a tutto il codice:

- **La voce non esce mai dal computer.** Il riconoscimento (da suono a testo) e la sintesi (da testo a suono) girano sempre in locale,
  anche quando il modello della chat è un fornitore esterno: a lui va solo il testo (vedi l'intestazione di
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}}). L'audio non viene salvato.
- **Deve funzionare su un computer lento e vecchio.** Gran parte del codice serve a non affamare un processore a quattro core: una
  sola trascrizione alla volta, modelli tenuti caricati, priorità basse, misurare il computer e scegliere una via più leggera.

Ci sono tre modi di parlare e un modo di ascoltare la risposta.

| Modo | Come si avvia | Che cosa succede alle tue parole |
| --- | --- | --- |
| Premi per parlare | tieni premuto **Super+Spazio**, parla, rilascia | il testo va alla chat aperta come se lo avessi digitato |
| Dettatura | tieni premuto **Super+Ctrl+Spazio**, parla, rilascia | il testo viene digitato nella finestra che ha il fuoco |
| Conversazione | **Super+Alt+Spazio**, o `/talk` nella chat | a mani libere: la chat ascolta sempre e risponde a voce |
| (il `/voice` della chat) | scrivi `/voice`, parla, premi Invio | come premi per parlare, ma registra fino a Invio |

I tre tasti sono impostati in {{file:board/osyr/rootfs-overlay/etc/sway/config}} e chiamano tutti il programma
{{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} (vedi [[desktop]] per come [[glossary#sway|sway]] associa i tasti).
Funzionano su qualsiasi finestra, senza andare alla chat; un quarto tasto, Super+A, apre un prompt flottante per chi
non può parlare o sentire. Che cosa fa l'assistente con la finestra davanti, e quel prompt, sono in [[voice-anywhere]].

## I pezzi {#pieces}

| Pezzo | Che cos'è |
| --- | --- |
| **PipeWire** | il server audio del sistema. Ogni registrazione e riproduzione passa da lui (`pw-record`, `pw-play`). |
| **Cohere Transcribe 2.0 Nano**, eseguito da `asr-server` | trasforma la voce in testo. Il server è il `llama-server` v1.2.0 di llama.cpp, costruito da {{dir:package/llama-cpp-asr/}} e installato come `/opt/asr/bin/asr-server`. Il modello è fatto di due file in `/usr/share/osyr/models/stt`: il decodificatore (Q4_K_M, 54 MB) e il codificatore audio (`mmproj-*.gguf`, 383 MB). Licenza: Apache-2.0. |
| Voci **Piper**, eseguite da **sherpa-onnx** | trasformano il testo in voce naturale. Costruito da {{dir:package/sherpa-onnx/}}, che installa solo il programma `sherpa-onnx-offline-tts` e la sua libreria. |
| **espeak** | una piccola voce robotica: la riserva per una lingua senza voce Piper, e la voce "veloce". |
| **Cancellatore d'eco** | un modulo PipeWire che toglie la voce dell'assistente stesso da ciò che sente il microfono. |

Due pacchetti servono solo a far funzionare l'hardware: {{dir:package/sof-bin/}} installa il firmware audio di Intel (SOF) in
`/lib/firmware/intel`, e {{dir:package/alsa-ucm-conf/}} installa i profili ALSA UCM (le descrizioni che dicono
al sistema come è cablato il chip audio di un portatile). Senza di loro alcuni computer non mostrano alcun microfono.

Il riconoscitore non ha patch. Il pacchetto {{dir:package/llama-cpp-asr/}} costruisce solo il server (`--target llama-server`), sulla CPU, con
una propria copia di ggml (la libreria che fa i calcoli) e tutte le varianti di CPU in `/opt/asr/lib`, così una sola immagine gira su un processore vecchio e su uno nuovo. È un secondo llama.cpp perché quello dell'assistente è più vecchio (vedi [[model-server]]) e Cohere Transcribe richiede la v1.2.0; le sue
librerie andrebbero in conflitto con quelle dell'assistente in `/usr/lib`, perciò ha una cartella propria. La sua compilazione lascia fuori la pagina web, i download, HTTPS e i
sottoprocessi. All'esecuzione `talk.asr_argv()` lo avvia con `--host` impostato su un socket Unix, `--no-webui --no-slots --offline` e una
richiesta alla volta (`-np 1`), e `talk.asr_env()` gli dà un ambiente pulito (llama.cpp legge le opzioni dalle variabili `LLAMA_ARG_*`). Il
socket è creato con modo 0600, in una cartella che è 0700, così nessun altro utente e nessuna pagina web può raggiungerlo. Il server parte anche con un punteggio OOM di 500 (`STT_OOM_ADJ`), così, quando la memoria finisce, viene chiuso prima della sessione della persona, come il modello dell'assistente.

Il modello capisce 14 lingue, sei delle quali sono di OSYR: spagnolo, inglese, francese, tedesco, italiano e portoghese. Non capisce il
catalano; vedi [[voice#catalan]].

## Premi per parlare, passo per passo {#ptt}

Il programma {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} ha questi comandi: `start`, `stop`, `dictate`,
`talk`, `ask` (Super+A, [[voice-anywhere#prompt]]), `transcribe FILE` (per i test) e `serve`. Ogni pressione è un processo, avviato da sway.

1. **Tasto premuto: `osyr-voice start`.** `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}})
   consente una sola registrazione alla volta. `voice.start()` avvia `pw-record` a 16 kHz, mono, 16 bit e scrive il numero del suo processo
   in un file pid. La registrazione, quel file pid e i segni delle pressioni stanno nella parte **nascosta** della cartella di
   runtime, `$XDG_RUNTIME_DIR/osyr/` (creata 0700 da `voice.private_dir`), scritti 0600 e letti senza seguire i collegamenti
   (`voice.write_private`, `read_private`), così un comando eseguito dall'assistente non può inserire o sostituire la voce
   che sta per essere capita. Solo allora mette a tacere la voce di OSYR
   (`stop_speaking`): i commenti dicono che su un computer lento tutto ciò che può aspettare va dopo il registratore.
   La pressione invia anche alla chat un segnale (`FRONT_SIGNAL`) perché registri quale finestra era davanti
   ([[voice-anywhere#front]]).
2. **Il riconoscitore inizia a caricarsi mentre parli.** `ensure_server()` avvia `osyr-voice serve` in background. Quel
   processo ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#serve}}) esegue `asr-server` su un socket nella
   cartella di runtime, con il modello caricato, e lo tiene per `IDLE_S` (300 secondi) dopo l'ultima pressione. Usa
   tutti i core tranne uno (al massimo 4: `threads()`) a nice 4, così il server audio conserva un core e il modello locale non
   viene affamato. Se la modalità conversazione ha già un server in esecuzione, si usa quello.
3. **Tasto rilasciato: `osyr-voice stop`.** `ptt.stop()` ferma il registratore. Una registrazione più corta di `MIN_SECONDS` (0,6 s,
   in `voice.py`) viene scartata. Se il rilascio è avvenuto prima che la pressione avesse nemmeno avviato il registratore (un tocco velocissimo),
   un file segno `voice.released` nella stessa cartella nascosta dice alla pressione di rinunciare.
4. **Aspetta il tuo turno.** `ptt.queue()` dà a ogni trascrizione un biglietto e le serve in ordine, una alla
   volta. Il commento ne dà il motivo: due letture separate a quattro thread su quattro core hanno impiegato 31 s e 20 s per 2 s di
   voce che da sola ne richiede 5.
5. **Trascrivere.** `voice.recognise()` usa il server caricato se c'è (`ptt.transcribe_with_server`). Se non se ne è potuto avere uno, ne avvia
   uno proprio per questa sola lettura e lo termina dopo (`ptt.transcribe_own`: più lento, perché prima si carica il modello). In entrambi i casi la richiesta passa da `Stt` in `talk.py`: invia il suono come WAV a `/v1/audio/transcriptions` con temperatura 0, e
   l'audio più lungo di 30 s (`PIECE_S`) viene inviato a pezzi tagliati nei suoi momenti più silenziosi (`pieces()`). Un testo che si ripete più di quanto
   chiunque parli viene detto una sola volta (`looping`, `unloop`). Un pezzo **senza voce** non viene inviato affatto (`talk.has_speech`: un'altezza che
   dura `VOICE_MIN_S`, oppure `WHISPER_S`, 0,3 s, di suono sopra la stanza e sopra `SILENT_DB`, -60 dBFS, il che copre il sussurro). Il motivo è che
   Cohere Transcribe inventa una frase per il silenzio: 3 s degli zeri digitali di un microfono silenziato sono tornati come una frase intera in inglese.
   `Stt.transcribe` salta questi pezzi e li conta in `stt.silent`. `recognise()` avvia un server proprio solo quando quello caricato
   è sparito (`OSError`, `http.client.HTTPException`); un server occupato oltre il timeout, o che ha risposto con un errore, solleva l'errore,
   perché un secondo server da 490 MB accanto al primo peggiorerebbe solo le cose.
6. **Scegliere la lingua.** `voice.transcribe_()` segue quest'ordine: la lingua impostata con
   `osyr audio voice language` viene data al modello. Se non ne hai impostata una, una registrazione più breve di `SHORT_HINT_S` (3 s) viene letta nella lingua
   attesa (l'ultima sentita, o quella del sistema), perché i brevi tagli letti senza lingua uscivano peggio. Una più lunga viene letta senza lingua e la lingua viene
   indovinata dalle parole (`voice.guess_language`: parole comuni e lettere caratteristiche di ciascuna delle sette lingue; servono `GUESS_MIN` parole e un
   vantaggio di `GUESS_SURE`, 0,3). Quando la stima non è chiara, si usa la lingua attesa.
   La lingua sentita viene ricordata (`heard` in `voice.json`) solo dopo due letture di fila di almeno `HEARD_WORDS` (6) parole in quella lingua
   (`voice.remember_heard`), così un rumore letto male non la cambia mai. Con `osyr audio voice detect on`, ogni frase viene indovinata e riceve
   risposta nella sua lingua. Se la lingua è il catalano, non viene trascritto nulla: vedi [[voice#catalan]].
7. **Consegnare.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#deliver}} scrive `{"text", "lang"}` in
   `$XDG_RUNTIME_DIR/osyr/chat.inbox` e invia `SIGUSR1` alla chat (il suo pid è in `osyr/chat.pid`, lì). La casella
   è scritta come un nuovo file privato rinominato al suo posto (`inbox_put`); la chat la prende rinominandola prima e legge
   solo un file semplice dell'utente con un solo nome, al massimo `INBOX_MAX` (64 KB) (`inbox_take`). Fino alla v0.70.0 la
   casella stava in cima alla cartella di runtime, dove qualsiasi programma della persona poteva scrivere parole che la chat prendeva per dette a voce. Se un messaggio precedente non è ancora stato letto, le nuove parole vengono
   aggiunte dopo di esso. Se non c'è alcuna chat aperta, senti "No chat window is open." (Nessuna finestra di chat aperta.) ([[assistant]] spiega che cosa fa la chat
   con esso; [[when-you-speak]] segue l'intero percorso.)

Ogni pressione lascia una riga nel registro degli strumenti (`voice start`, `voice stop`) con numeri e parole fisse, mai le parole
che hai detto: per quanto tempo è stato tenuto il tasto rispetto all'audio conservato, il tempo al primo audio, quale server ha risposto, l'
attesa in coda. Codici come `SHORT`, `RECORDER_DIED`, `NOTHING_HEARD`, `TRANSCRIBE_FAILED`, `NO_CHAT` dicono come è finita.

:::note
Fino alla v0.63.0 il riconoscitore era whisper.cpp, con un modello "veloce" e uno "accurato". Cohere Transcribe è stato sia più veloce sia molto più
accurato sul portatile di prova, perciò ora c'è un solo modello e niente da scegliere.
:::

## Dettatura {#dictation}

`osyr-voice dictate` fa i passi da 3 a 6 e poi digita il testo con `wtype` nella finestra a fuoco invece di
consegnarlo alla chat (`dictate()` in `osyr-voice`). Non si consegna nulla se il testo è vuoto (`NOTHING_HEARD`).

## Parlare: `voice.speak()` {#speak}

Qualsiasi parte di OSYR che deve dire qualcosa chiama `speak()` in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}}: le risposte della chat, i promemoria, gli avvisi della batteria.
Non blocca mai. Che cosa fa:

- **Salta** se premi per parlare sta registrando (`VOICE_MIC_OPEN`): il microfono non deve sentire OSYR.
- **Sceglie il motore** con `tts_engine()`: [[glossary#piper|Piper]] se la lingua ha una voce in `/usr/share/osyr/models/piper/<lang>`
  e la scelta della persona (`osyr audio voice engine auto|natural|fast`) lo consente; in `auto`, si usa [[glossary#espeak|espeak]] quando
  la modalità conversazione ha misurato Piper come troppo lento qui (vedi «La voce naturale è troppo lenta qui?» più sotto).
- **Avvia un gruppo di processi di voce** e lo registra in `.../osyr/speaking`. Una nuova voce taglia quelle più vecchie
  (`stop_speaking`), tranne un avviso (`wait=True`), che aspetta fino a `WAIT_MAX` (30 s) la voce in corso.
- **Con Piper**, la risposta viene tagliata in frasi (`sentences()`) e scritta in un file, e
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-say-piper}} le legge una a una: mentre una suona tramite `pw-play`,
  la successiva viene sintetizzata, così la voce parte in un paio di secondi anche per una risposta lunga. Una frase che
  suona troppo a lungo (una scheda audio che smette di prendere campioni) viene tagliata da `timeout`.
- **Con espeak**, il testo non è mai su una riga di comando (qualsiasi utente potrebbe leggerlo in `/proc`): viene scritto in un
  file privato, aperto, e il file viene eliminato prima che la voce parta.
- **Quando la voce finisce**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-speak-done}} scrive una riga nel registro
  degli strumenti (motore, lingua, tempo, codice di uscita, la coda degli errori ma mai il testo pronunciato) e, in caso di errore, lascia una parola
  così la chat lo dice una volta alla persona ("The voice (piper/espeak) could not speak", cioè la voce non ha potuto parlare).

## Modalità conversazione {#talk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}} è il file più grande di questo pezzo (circa 4.000 righe).
Lo possiede il processo della chat: `Talk` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py#Talk}}) viene acceso e
spento solo dalla persona. `Talk._start()` fa questo, in ordine:

1. Se una chiamata usa il microfono, non parte (le chiamate prendono il microfono, vedi [[calls]]).
2. Ferma il server caricato di premi per parlare (due modelli non starebbero nella memoria di un computer piccolo).
3. **Controllo della lingua.** Se la lingua in cui ascoltare è il catalano (`unheard_language`), non parte e lo dice chiaramente
   ([[voice#catalan]]).
4. **Controllo della velocità** (`speed_check`): trascrive una frase di prova con il modello dell'immagine e conserva il risultato in `talk-speed.json`
   (in `~/.local/state/osyr`). Più lento di `TOO_SLOW` (6 s, misurato due volte), la modalità non viene offerta e dice di usare premi per parlare.
   Lo stesso controllo dice se Piper è troppo lento.
5. Avvia il suo `asr-server` (classe `Stt`) su un socket con modo 0600.
6. Sceglie se usare il cancellatore d'eco (`choose_echo`): sì, a meno che lo disattivi tu o il computer sia stato
   misurato come lento; allora parla senza il cancellatore e non ascolta mentre parla (modalità "leggera").
7. Avvia il **cancellatore d'eco** (classe `EchoCancel`): `pipewire -c talk-echo-cancel.conf`, un client [[glossary#pipewire|PipeWire]] tutto
   suo, a nice -11 (vedi sotto). La chat poi registra da `osyr-talk-source` e riproduce la sua voce su `osyr-talk-sink`,
   così il cancellatore può togliere la voce dal microfono e tu puoi parlare sopra l'assistente.
8. Apre il microfono: `pw-record --raw` in una pipe (nessun file), e avvia due thread: l'ascoltatore e un
   cane da guardia.

L'ascoltatore taglia il flusso di frame da 20 ms in enunciati con `Vad`, un piccolo rilevatore di voce: un frame è
"con voce" quando supera di 10 dB un livello di rumore di fondo che segue la stanza, e il parlato inizia quando 6 degli ultimi 10 frame
lo sono. Un enunciato finisce dopo `END_MS` (700 ms) di silenzio, o viene tagliato a una pausa a `MAX_S` (20 s). I suoni senza voce
(digitazione, colpi, un colpo di tosse) vengono lasciati andare senza chiamare il riconoscitore (`voice_seconds` cerca un'altezza che dura
quanto una vocale; `has_speech` lascia passare anche un sussurro, ma mai il silenzio digitale, un fruscio o un ronzio). Viene lasciato andare anche un pezzo di 2,5 s o più con meno di 0,5 s di voce (`sparse`, `SPARSE_CLIP_S`, `SPARSE_VOICE_S`; la voce è contata una volta sola, dall'ascoltatore): un picco di altezza in un lungo rumore, non una parola. Le vere risposte brevi in una stanza silenziosa sono pezzi di 0,5-1,2 s, e di 1,5-2,3 s con un respiro o dei tasti subito dopo la parola, quindi il limite sta sopra; anche una parola seguita da 2 s o più di tasti verrebbe lasciata andare (accettato; ogni enunciato è tracciato con `voice_s` e `peak_over_floor_db`, e un pezzo che ha interrotto la voce dell'assistente non viene mai giudicato così). Poi `Talk._heard()` trascrive,
scarta allucinazioni e cicli (il testo in una scrittura di nessuna lingua che OSYR ascolta, come `うん。`, viene scartato da `OTHER_SCRIPT` in `clean_text`; e solo in modalità conversazione, un testo in cui almeno metà delle parole ha una lettera fuori dagli alfabeti delle sette lingue del progetto (`word_counts`, una lista di ammessi, `PROJECT_LETTERS`; "Mày ơi" 1 su 2 e il greco vengono scartati, "llama a Bjørn" 1 su 3 viene tenuto intero; anche un nome straniero detto da solo viene scartato, accettato; il push to talk e le riunioni non la usano)),
scarta un testo con troppe parole per la poca voce che c'era (`invented`: più di `WORDS_FREE`, 3, più `WORDS_PER_VOICED_S`, 12, per secondo
di voce: ha sostituito una guardia che usava la fiducia del riconoscitore stesso, che questo server non fornisce), scarta ciò che è la voce stessa dell'assistente
che ritorna (`echo_of`), e trattiene una frase che termina con una parola come "the" o "de" per `HOLD_S` (2,5 s)
per unirla al resto. Solo allora consegna il testo alla chat.

Altre due regole evitano che la modalità risponda a ciò che non era una richiesta, o che resti sorda senza avvisare:

- **Suoni di fondo.** Se l'intero enunciato è un suono di chi ascolta o una parola di «vai avanti» (`mhm`, `uh huh`, `aha`, `ajá` e, in inglese, `right right`, `i see`, `got it`: gli insiemi `BACKCHANNEL`, controllati da `backchannel()`), viene lasciato passare in silenzio e annotato solo come rumore con il motivo `backchannel`. Le parole che rispondono a una domanda (yes, sí, vale, ok...) non sono mai in quegli insiemi. Conta come risposta, e passa, finché l'assistente ne aspetta una: `Talk.asked()` è vero per `ASK_WINDOW_S` (120 s) dopo una risposta che è finita con una domanda (`_note_reply` guarda ogni frase che dice l'assistente).
- **«Non ti sento bene».** `Talk._rejected()` conta di seguito gli enunciati che avevano voce e sono comunque finiti in nulla (i motivi di `REJECT_REASONS`: `no words`, `unclear`, `sparse voice`); un enunciato tenuto azzera il conteggio. Non contano mai il clic di un tasto, un colpo, le parole inventate per un ronzio né un suono di fondo: non dicono nulla del microfono. Dopo `DEAF_RUN` (3) di seguito, o 2 di seguito quando il primo risale a `DEAF_PAIR_S` (20 s) o più, `Talk._tell_deaf()` mostra e dice, una volta per conversazione, che la persona non si sente bene, con il nome del microfono in uso. Se c'è un altro microfono, aggiunge come cambiare: `osyr audio mic use headset` per delle cuffie, `osyr audio mic use computer` per tornare dalle cuffie al computer, e `osyr audio mic list` negli altri casi. Le frasi esistono nelle sette lingue (`deaf`, `deaf_headset`, `deaf_computer`, `deaf_other` in `WORDS`).

Quando parli sopra la risposta (**barge-in**), `barge_in()` taglia subito la voce; la risposta del modello si ferma al pezzo
successivo. La risposta viene pronunciata frase per frase mentre il modello la scrive (`Sentences`, `Speaker`).

Il cane da guardia spegne la modalità dopo `IDLE_S` (300 s) senza parlato, quando il microfono si blocca, o quando il cancellatore
d'eco muore, dicendo sempre perché. Quando parte una chiamata, `pause_for_call()` lascia andare il microfono e la modalità
torna da sola quando la chiamata finisce.

## Quale microfono: una regola per ogni ascolto {#micpick}

*Novità della v0.72.0.* In v0.71.0 la regola era «mai il microfono di una cuffia da solo», perché registrare da esso fa passare la cuffia dalla qualità musica al suo profilo vivavoce, e su un portatile reale quel passaggio ha interrotto il collegamento una volta. Quella regola aveva un effetto peggiore: chi silenziava la cuffia con il suo tasto credeva che OSYR non lo sentisse, mentre la modalità conversazione ascoltava con il microfono del portatile. Il proprietario ha deciso altrimenti, e {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} è ora l'unico posto che decide quale microfono usa l'ascolto proprio di OSYR: la modalità conversazione, premi per parlare, la dettatura, il prompt flottante, il controllo del microfono di `osyr audio` e le registrazioni delle riunioni. Le chiamate e le registrazioni dello schermo con microfono mantengono la loro scelta. La regola, in ordine ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py#decide}}):

1. **Quello che la persona ha scelto** (`osyr audio mic use`, salvato in `voice.json` come `mic`), e nient'altro: se non c'è, l'ascolto non parte e lo dice (`MicMissing`, codice `MIC_MISSING`).
2. **Altrimenti una cuffia collegata con microfono.** Conta solo una cuffia vera (`is_headset_node`): la sorgente stabile `bluez_input.<indirizzo>` di WirePlumber, non un telefono o un lettore che mandano qui il loro suono.
3. **Altrimenti il microfono predefinito** (o il primo microfono vero quando il predefinito non è un microfono).

Il nodo è **fissato** per tutto l'ascolto: `record_argv()` dà a `pw-record` `--target <nodo>` e `node.dont-reconnect`, e la modalità conversazione fa lo stesso per il flusso di cattura del cancellatore d'eco. Senza questo, WirePlumber sposta in silenzio sul predefinito un flusso il cui dispositivo è sparito. Una cuffia si registra sempre dal suo nodo stabile, e OSYR non imposta alcun profilo: WirePlumber la porta in vivavoce finché il flusso è collegato e di nuovo in musica 2 s dopo (`micpick.is_headset_profile`, `audio.wait_headset_profile` per il controllo che aspetta il passaggio). Quando si usa il microfono di una cuffia, la modalità conversazione lo dice all'avvio, con l'avviso che il suono della cuffia è di qualità peggiore mentre ascolta e che il suo tasto muto silenzia OSYR.

Premi per parlare decide con `micpick.target()` e tiene la decisione 30 s (`CACHE_S`, in `mic-pick.json` nella cartella nascosta di esecuzione), perché leggere PipeWire prima di ogni pressione taglierebbe le prime parole; scegliere un microfono, o una cuffia che si collega o se ne va, la scarta (`forget()`). Se il microfono è diverso da quello dell'ultima volta, la pressione lo dice una volta. La modalità conversazione (`Talk`) controlla ogni 3 s (`LOOK_S`, nel suo thread, con `micpick.node_names`): quando il suo microfono manca a due controlli di fila (`LOST_LOOKS`), `Talk.mic_lost` spegne la modalità e lo dice a schermo e ad alta voce nelle sette lingue, e **non ascolta mai con un altro microfono al suo posto**; una cuffia che si collega dopo viene offerta una volta, mai presa; e una nuova scelta della persona (fatta anche tramite l'assistente) sposta la modalità quando nessuno parla, riaprendo solo il registratore e il cancellatore, non il riconoscitore. Una chiamata che mette in pausa la modalità la riporta sullo stesso microfono, o la lascia spenta dicendo che è andato perso.

Il lato della persona è `osyr audio mic list` (i microfoni, numerati, e quello che OSYR usa) e `osyr audio mic use [auto|headset|computer|<numero>]` (vedi [[voice#audio]]); la descrizione dello strumento `osyr` in `osyr-chat` le dà entrambe all'assistente. I registri tengono solo codici (`MIC_HEADSET`, `MIC_CHOSEN`, `MIC_DEFAULT`, `MIC_MISSING`, `MIC_UNREADABLE`, `NO_MIC`, `MIC_LOST`), mai l'indirizzo o il nome di una cuffia (`public()` li maschera).

## La voce naturale è troppo lenta qui? {#tts-engine}

In `auto`, `tts_engine()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#tts_engine}}) risponde `piper` a meno che una misura dica che la voce naturale è troppo lenta. La misura è `measure_tts()` in `talk.py`: Piper dice una frase breve, cronometrata come la esegue la modalità conversazione. È lenta se impiega più di `TTS_SLOW_S` (2,0 s), o più di `TTS_SLOW_RTF` (0,7) della durata della frase stessa. (Fino al 22 dicembre 2026 i limiti erano 1,5 s e 0,5: un portatile il cui modello locale occupava la CPU restava con la voce robotica anche con un provider remoto, dove Piper va bene.) La misura viene salvata con le sue condizioni, in `talk-speed.json`:

- **Provider.** `provider` è `local` o `remote` (`voice.provider_kind()`): il modello locale occupa la CPU mentre lavora, uno remoto no.
- **CPU occupata.** Se la pressione della CPU del kernel negli ultimi 10 s (`/proc/pressure/cpu`) supera `BUSY_PRESSURE` (25) prima o dopo una lettura lenta (`cpu_busy()`), la lettura è `uncertain`, non conta mai come lenta e viene rifatta al `/talk` successivo. Dopo `UNCERTAIN_MAX` (3) letture incerte di seguito, la lettura conta così com'è (`settle_tts`).

`voice.tts_stale()` dice quando bisogna misurare di nuovo (nessuna misura, una incerta, o presa con un provider diverso da quello di ora); `tts_engine()` usa una misura lenta solo se non è scaduta, altrimenti risponde Piper. `speed_check` allora misura di nuovo solo la voce, non il modello da voce a testo. L'avviso «Uso la voce veloce...» (`FAST_VOICE`) viene detto una volta; ora indica che cosa dire per cambiare (`usa la voce naturale`), e quando la voce naturale era tornata e ricade, viene detto di nuovo (`_tell_engine`). `osyr audio voice` spiega il verdetto: `engine_line()` in `audio.py` dice quale motore parla, perché, quanto ha impiegato la frase breve e quando (`voice.tts_measured_when()`), e l'unico comando che lo cambia.

## La configurazione del cancellatore d'eco {#echo}

{{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/talk-echo-cancel.conf}} carica il
`libpipewire-module-echo-cancel` di PipeWire con la libreria webrtc. I commenti del file contengono le lezioni imparate: il ciclo è impostato
a 1920 campioni a 48 kHz (40 ms) perché l'arrotondamento predefinito di PipeWire dava una voce a scatti sul portatile di prova; il
guadagno automatico è disattivato perché alzava una stanza silenziosa al volume di una voce. I suoi nodi non sono mai il
microfono predefinito della sessione. Se manca il plugin webrtc, `Talk` non lo avvia e alza invece la soglia del rilevatore.
Le chiamate usano una copia con altri nomi di nodo ([[calls]]).

{{file:board/osyr/rootfs-overlay/etc/security/limits.d/osyr-audio.conf}} permette alle persone del gruppo `osyr-people`
(e a `osyr` della chiavetta USB) di abbassare la gentilezza (niceness) di un processo a -11, che è dove gira il cancellatore, come fa PipeWire.
Non concede mai la priorità realtime.

## Il livello del microfono {#miclevel}

Un microfono troppo alto produce un suono **saturato** (picchi tagliati piatti), e il riconoscitore lo legge come nulla. La segnalazione che ha portato a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}} riguardava un computer con l'amplificazione del microfono e il guadagno di registrazione
al massimo: il 12-16 % dei frame saturava. Il modulo legge e cambia il guadagno proprio della scheda audio tramite
`amixer`, o il volume della sorgente PipeWire. In modalità conversazione, quando due secondi di voce hanno più di
`CLIP_HIGH` (2 %) dei frame saturati, abbassa il guadagno di un gradino e misura di nuovo, mai sotto un minimo; la
persona viene avvisata una volta. Dopo una registrazione di premi per parlare `review_wav()` fa lo stesso, al massimo un gradino per registrazione, e un
avviso lo dice. I livelli sono conservati per microfono in `~/.local/state/osyr/mic-level.json`; solo un livello scelto dalla persona
(`osyr audio mic level`) viene rimesso all'avvio della sessione (una riga della configurazione di sway) e quando parte la modalità
conversazione.
Una sorgente senza scheda ALSA sotto (Bluetooth, virtuale) viene lasciata stare.

La saturazione non è l'unico segnale. Un rapporto del 22 dicembre 2026 (un portatile HP il cui microfono integrato era al massimo della scheda) ha mostrato un microfono così caldo che quasi ogni enunciato veniva lasciato passare come rumore, senza che nulla saturasse nei fotogrammi che la sorveglianza giudica. Perciò la sorveglianza (`Watch` in `miclevel.py`) agisce anche in base a ciò che la modalità conversazione lascia passare:

- **Da ciò che è stato lasciato passare.** `Watch.rejected()` viene a sapere di ogni enunciato che `Talk` ha lasciato passare come rumore o non ha capito. `REJECTED_IN_A_ROW` (2) di seguito, con il rumore di fondo della stanza sopra `HOT_FLOOR_DB` (-50 dBFS) o con saturazione, abbassano il livello di un passo, al massimo `REJECTED_MAX` (3) passi in tutto; un enunciato tenuto azzera il conteggio (`heard()`).
- **All'avvio.** `Watch.start_check()`: `Talk` la chiama 3 s dopo l'inizio della sessione (fotogramma 150) e, se ha fatto un passo, un'altra volta 1,5 s dopo, solo mentre l'assistente tace. Se il controllo di cattura di una scheda ALSA è al massimo (`capture_at_max()`: una scheda dopo un avvio) e il rumore di fondo è alto, fa un passo (3 dB) ogni volta, `START_STEPS` (2) in tutto. Non vale per delle cuffie Bluetooth, una sorgente senza scheda o un livello scelto dalla persona. Non fissa un tetto, perché nulla ha saturato: se poi la persona viene sentita troppo piano, il livello si può rialzare.
- **La voce dell'assistente stesso non conta come saturazione.** Un altoparlante accanto al microfono produceva «21 %» e un avviso di «troppo alto» senza che nessuno parlasse, perciò i fotogrammi saturati mentre parla l'assistente (`Talk._speaking()`) sono esclusi e annotati a parte (`own_voice_clipped_pct`).

## Il comando `osyr audio` {#audio}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py}} registra `osyr audio` (`register()`); legge lo stato con
`pw-dump` e cambia il volume con `wpctl`. Il volume massimo è 100 %.

| Comando | Che cosa fa |
| --- | --- |
| `osyr audio status` | l'uscita e il microfono in uso e il loro volume, e (v0.72.0) `listening`: il microfono con cui OSYR ascolta, perché, la scelta e come cambiarla |
| `osyr audio volume [up\|down\|0-100] [--mic]` | mostra o imposta il volume (a passi di 5) |
| `osyr audio mute [on\|off\|toggle] [--mic]` | silenzia l'uscita (o il microfono) |
| `osyr audio mic [mute\|unmute\|level\|check]` | il microfono con cui OSYR ascolta (non il predefinito, se sono diversi; v0.72.0): silenziarlo, impostare il guadagno della scheda (`low`, `medium`, `high`, una percentuale, `auto`), o registrare qualche secondo e giudicare il suono |
| `osyr audio mic list` | (v0.72.0) i microfoni, numerati, con quello che OSYR usa segnato |
| `osyr audio mic use [auto\|headset\|computer\|<numero>]` | (v0.72.0) scegliere il microfono, salvato in `voice.json` finché non cambia; senza valore, dice quale e perché |
| `osyr audio test [text]` | dice una frase di prova con espeak |
| `osyr audio voice status` | voce, speaker, modalità di ascolto, motore in uso e perché (la misura e quando è stata fatta, e il comando per cambiarlo) |
| `osyr audio voice speaker N` | quale speaker della voce Piper della lingua legge ad alta voce |
| `osyr audio voice language CODE\|auto` | la lingua che parli |
| `osyr audio voice engine auto\|natural\|fast` | Piper o espeak |
| `osyr audio voice listen` | non è più una scelta: dice che c'è un solo modello e cancella la vecchia scelta salvata |
| `osyr audio voice echo on\|off\|auto` | il cancellatore d'eco in modalità conversazione |
| `osyr audio voice interrupt on\|off` | se parlare sopra la voce la ferma |
| `osyr audio voice detect on\|off` | riconoscere la lingua di ogni frase |

Le scelte sono salvate in `~/.config/osyr/voice.json` (`PREFS` in `voice.py`). Gli errori sono oggetti `Result` con codici
come `AUDIO_NO_SERVICE`, `AUDIO_NO_DEVICE`, `AUDIO_BAD_LEVEL`, `AUDIO_BAD_MIC`, `AUDIO_UNREADABLE`, `VOICE_NO_PIPER`, `VOICE_BAD_SPEAKER`
(vedi [[osyr-cli]]).

## Il catalano non viene ascoltato {#catalan}

Cohere Transcribe non conosce il catalano. Sul portatile di prova (17 dic 2026) il 76 % delle parole di una frase in catalano era sbagliato, letto
come spagnolo. OSYR non lo nasconde: `voice.check_heard()` solleva `LanguageNotHeard` per una lingua in `NOT_HEARD` (`("ca",)`), e la
persona riceve `voice.not_heard_line()`, una frase nella sua lingua che dice che non può ancora ascoltare in catalano, di scrivere oppure scegliere
un'altra lingua, e che il catalano lo parla ancora. Lo stesso accade in premi per parlare, nella modalità conversazione, con `osyr audio voice language ca`
(salvato, con quella riga), con `osyr audio voice` (stato) e nelle riunioni (`MEETING_LANGUAGE_NOT_HEARD`, vedi [[everyday-tools]]).

Quando il catalano è solo una **stima** (nessuna lingua impostata), viene rifiutato solo con prove: `voice.guessed_catalan()` richiede `CATALAN_ONLY_MIN` (2)
parole che sono catalane e di nessun'altra lingua che OSYR conosce (`voice.catalan_only`), oppure un "l·l". Un rifiuto sbagliato è peggio di uno mancato:
"Va a ser difícil" è spagnolo, e "va" è anche una parola di francese, italiano e portoghese. Senza quelle prove si usa la lingua attesa.

## Che cosa non fa {#limits}

- Non ascolta sempre: premi per parlare e conversazione li avvia la persona. Nulla la sveglia con una parola.
- La modalità conversazione non ha parola di attivazione e si spegne dopo cinque minuti senza parlato.
- Mentre premi per parlare registra, OSYR resta in silenzio; un tocco velocissimo non registra nulla.
- Non può ascoltare in catalano (sezione precedente).
