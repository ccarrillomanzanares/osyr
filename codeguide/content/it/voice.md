---
id: voice
title: Voce: ascoltare, parlare e conversare
short: Voce
summary: Premi per parlare, dettatura e conversazione a mani libere: registrazione con PipeWire, whisper.cpp per le parole, voci Piper tramite sherpa-onnx per le risposte.
commit: 1bdfbf54
---

## Perché esiste questo pezzo {#why}

OSYR è pensato per persone che magari non vogliono scrivere. Così all'assistente si può parlare e può rispondere a voce. Due regole
danno forma a tutto il codice:

- **La voce non esce mai dal computer.** Il riconoscimento (da suono a testo) e la sintesi (da testo a suono) girano sempre in locale,
  anche quando il modello della chat è un fornitore esterno: a lui va solo il testo (vedi l'intestazione di
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}}). L'audio non viene salvato.
- **Deve funzionare su un portatile lento e vecchio.** Gran parte del codice serve a non affamare un processore a quattro core: una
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

## I pezzi {#pieces}

| Pezzo | Che cos'è |
| --- | --- |
| **PipeWire** | il server audio del sistema. Ogni registrazione e riproduzione passa da lui (`pw-record`, `pw-play`). |
| **whisper.cpp** (`whisper-cli`, `whisper-server`) | trasforma la voce in testo. Costruito da {{dir:package/whisper-cpp/}}, installato in `/opt/whisper`. |
| Voci **Piper**, eseguite da **sherpa-onnx** | trasformano il testo in voce naturale. Costruito da {{dir:package/sherpa-onnx/}}, che installa solo il programma `sherpa-onnx-offline-tts` e la sua libreria. |
| **espeak** | una piccola voce robotica: la riserva per una lingua senza voce Piper, e la voce "veloce". |
| **Cancellatore d'eco** | un modulo PipeWire che toglie la voce dell'assistente stesso da ciò che sente il microfono. |

Due pacchetti servono solo a far funzionare l'hardware: {{dir:package/sof-bin/}} installa il firmware audio di Intel (SOF) in
`/lib/firmware/intel`, e {{dir:package/alsa-ucm-conf/}} installa i profili ALSA UCM (le descrizioni che dicono
al sistema come è cablato il chip audio di un portatile). Senza di loro alcuni portatili non mostrano alcun microfono.

Il pacchetto whisper porta una patch, `0001-server-listen-on-a-unix-socket.patch`: il `whisper-server` originale
ascolta su una porta TCP che qualsiasi utente locale o pagina web potrebbe raggiungere, e ha una richiesta `/load` che potrebbe cambiare il modello.
La patch aggiunge `--unix PATH`: un socket che solo il suo proprietario può aprire, senza `/load` e senza file statici.

## Premi per parlare, passo per passo {#ptt}

Il programma {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} ha questi comandi: `start`, `stop`, `dictate`,
`talk`, `transcribe FILE` (per i test) e `serve`. Ogni pressione è un processo, avviato da sway.

1. **Tasto premuto: `osyr-voice start`.** `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}})
   consente una sola registrazione alla volta. `voice.start()` avvia `pw-record` a 16 kHz, mono, 16 bit e scrive il numero del suo processo
   in un file pid nella cartella di runtime (`/run/user/<uid>`). Solo allora mette a tacere la voce di OSYR
   (`stop_speaking`): i commenti dicono che su un portatile lento tutto ciò che può aspettare va dopo il registratore.
2. **Whisper inizia a caricarsi mentre parli.** `ensure_server()` avvia `osyr-voice serve` in background. Quel
   processo ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#serve}}) esegue `whisper-server` su un socket nella
   cartella di runtime, con il modello caricato, e lo tiene per `IDLE_S` (300 secondi) dopo l'ultima pressione. Usa
   tutti i core tranne uno (al massimo 4: `threads()`) a nice 4, così il server audio conserva un core e il modello locale non
   viene affamato. Se la modalità conversazione ha già un server in esecuzione, si usa quello.
3. **Tasto rilasciato: `osyr-voice stop`.** `ptt.stop()` ferma il registratore. Una registrazione più corta di `MIN_SECONDS` (0,6 s,
   in `voice.py`) viene scartata. Se il rilascio è avvenuto prima che la pressione avesse nemmeno avviato il registratore (un tocco velocissimo),
   un file segno `osyr-voice.released` dice alla pressione di rinunciare.
4. **Aspetta il tuo turno.** `ptt.queue()` dà a ogni trascrizione un biglietto e le serve in ordine, una alla
   volta. Il commento ne dà il motivo: due `whisper-cli` a quattro thread su quattro core hanno impiegato 31 s e 20 s per 2 s di
   voce che da sola ne richiede 5.
5. **Trascrivere.** `voice.whisper()` usa il server caricato se c'è, altrimenti esegue `whisper-cli` (che carica il
   modello ogni volta). Taglia il contesto audio di whisper alla lunghezza della clip (`fit_ctx` in `talk.py`; whisper
   altrimenti codifica sempre 30 secondi) e disattiva il suo ripiego sulla temperatura, che trasformava un ciclo in 36-56 s.
6. **Scegliere la lingua.** `voice.transcribe_()` segue quest'ordine: la lingua impostata con
   `osyr audio voice language`; altrimenti quella di cui whisper era stato certo l'ultima volta (`heard` in `voice.json`) o quella del sistema; per una
   clip più corta di `SHORT` (5 s), o su un computer misurato come lento, quella lingua viene data direttamente. Una clip più lunga viene riconosciuta, e riletta nella
   lingua attesa quando whisper non è sicuro di un'altra. Con `osyr audio voice detect on`, ogni frase viene
   riconosciuta e riceve risposta nella sua lingua.
7. **Consegnare.** `voice.deliver()` scrive `{"text", "lang"}` in `osyr-chat.inbox` nella cartella di runtime e invia
   `SIGUSR1` alla chat (il suo pid è in `osyr-chat.pid`). Se un messaggio precedente non è ancora stato letto, le nuove parole vengono
   aggiunte dopo di esso. Se non c'è alcuna chat aperta, senti "No chat window is open." (Nessuna finestra di chat aperta.) ([[assistant]] spiega che cosa fa la chat
   con esso; [[when-you-speak]] segue l'intero percorso.)

Ogni pressione lascia una riga nel registro degli strumenti (`voice start`, `voice stop`) con numeri e parole fisse, mai le parole
che hai detto: per quanto tempo è stato tenuto il tasto rispetto all'audio conservato, il tempo al primo audio, quale whisper ha risposto, l'
attesa in coda. Codici come `SHORT`, `RECORDER_DIED`, `NOTHING_HEARD`, `TRANSCRIBE_FAILED`, `NO_CHAT` dicono come è finita.

:::note
Se la trascrizione ha richiesto più di `SLOW` (15 s, in `voice.py`), un avviso ti dice una sola volta che esiste `osyr audio voice listen fast`:
il modello "veloce" (whisper base, 60 MB, scaricato nella tua cartella e controllato con SHA-256) è circa due volte più
veloce con più errori. Il predefinito è il modello nell'immagine (whisper small).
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
  la modalità conversazione ha misurato Piper come troppo lento qui (`TTS_SLOW_S`, `TTS_SLOW_RTF` in `talk.py`).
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

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}} è il file più grande di questo pezzo (circa 3.300 righe).
Lo possiede il processo della chat: `Talk` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py#Talk}}) viene acceso e
spento solo dalla persona. `Talk._start()` fa questo, in ordine:

1. Se una chiamata usa il microfono, non parte (le chiamate prendono il microfono, vedi [[calls]]).
2. Ferma il whisper caricato di premi per parlare (due modelli non starebbero nella memoria di un portatile piccolo).
3. **Controllo della velocità** (`speed_check`): trascrive una frase di prova e conserva il risultato in `talk-speed.json`
   (in `~/.local/state/osyr`). Fino a `FAST_ENOUGH` (3,5 s) si usa il modello dell'immagine; più lento di `TOO_SLOW` (6 s)
   con ogni modello, la modalità non viene offerta e dice di usare premi per parlare. La stessa misura sceglie il modello
   per premi per parlare (`voice.chosen_model()`) e dice se Piper è troppo lento.
4. Avvia il suo `whisper-server` (classe `Stt`) su un socket con modo 0600.
5. Sceglie se usare il cancellatore d'eco (`choose_echo`): sì, a meno che lo disattivi tu o il computer sia stato
   misurato come lento; allora parla senza il cancellatore e non ascolta mentre parla (modalità "leggera").
6. Avvia il **cancellatore d'eco** (classe `EchoCancel`): `pipewire -c talk-echo-cancel.conf`, un client [[glossary#pipewire|PipeWire]] tutto
   suo, a nice -11 (vedi sotto). La chat poi registra da `osyr-talk-source` e riproduce la sua voce su `osyr-talk-sink`,
   così il cancellatore può togliere la voce dal microfono e tu puoi parlare sopra l'assistente.
7. Apre il microfono: `pw-record --raw` in una pipe (nessun file), e avvia due thread: l'ascoltatore e un
   cane da guardia.

L'ascoltatore taglia il flusso di frame da 20 ms in enunciati con `Vad`, un piccolo rilevatore di voce: un frame è
"con voce" quando supera di 10 dB un livello di rumore di fondo che segue la stanza, e il parlato inizia quando 6 degli ultimi 10 frame
lo sono. Un enunciato finisce dopo `END_MS` (700 ms) di silenzio, o viene tagliato a una pausa a `MAX_S` (20 s). I suoni senza voce
(digitazione, colpi, un colpo di tosse) vengono lasciati andare senza chiamare whisper (`voice_seconds` cerca un'altezza che dura
quanto una vocale). Poi `Talk._heard()` trascrive, scarta allucinazioni e cicli, scarta ciò che è la voce stessa dell'assistente
che ritorna (`echo_of`), e trattiene una frase che termina con una parola come "the" o "de" per `HOLD_S` (2,5 s)
per unirla al resto. Solo allora consegna il testo alla chat.

Quando parli sopra la risposta (**barge-in**), `barge_in()` taglia subito la voce; la risposta del modello si ferma al pezzo
successivo. La risposta viene pronunciata frase per frase mentre il modello la scrive (`Sentences`, `Speaker`).

Il cane da guardia spegne la modalità dopo `IDLE_S` (300 s) senza parlato, quando il microfono si blocca, o quando il cancellatore
d'eco muore, dicendo sempre perché. Quando parte una chiamata, `pause_for_call()` lascia andare il microfono e la modalità
torna da sola quando la chiamata finisce.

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

Un microfono troppo alto produce un suono **saturato** (picchi tagliati piatti), e whisper lo legge come nulla. La segnalazione che ha portato a
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}} riguardava un portatile con l'amplificazione del microfono e il guadagno di registrazione
al massimo: il 12-16 % dei frame saturava. Il modulo legge e cambia il guadagno proprio della scheda audio tramite
`amixer`, o il volume della sorgente PipeWire. In modalità conversazione, quando due secondi di voce hanno più di
`CLIP_HIGH` (2 %) dei frame saturati, abbassa il guadagno di un gradino e misura di nuovo, mai sotto un minimo; la
persona viene avvisata una volta. Dopo una registrazione di premi per parlare `review_wav()` fa lo stesso, al massimo un gradino per registrazione, e un
avviso lo dice. I livelli sono conservati per microfono in `~/.local/state/osyr/mic-level.json`; solo un livello scelto dalla persona
(`osyr audio mic level`) viene rimesso all'avvio della sessione (una riga della configurazione di sway) e quando parte la modalità
conversazione.
Una sorgente senza scheda ALSA sotto (Bluetooth, virtuale) viene lasciata stare.

## Il comando `osyr audio` {#audio}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py}} registra `osyr audio` (`register()`); legge lo stato con
`pw-dump` e cambia il volume con `wpctl`. Il volume massimo è 100 %.

| Comando | Che cosa fa |
| --- | --- |
| `osyr audio status` | l'uscita e il microfono in uso e il loro volume |
| `osyr audio volume [up\|down\|0-100] [--mic]` | mostra o imposta il volume (a passi di 5) |
| `osyr audio mute [on\|off\|toggle] [--mic]` | silenzia l'uscita (o il microfono) |
| `osyr audio mic [mute\|unmute\|level\|check]` | il microfono: silenziarlo, impostare il guadagno della scheda (`low`, `medium`, `high`, una percentuale, `auto`), o registrare qualche secondo e giudicare il suono |
| `osyr audio test [text]` | dice una frase di prova con espeak |
| `osyr audio voice status` | voce, speaker, modalità di ascolto, motore in uso |
| `osyr audio voice speaker N` | quale speaker della voce Piper della lingua legge ad alta voce |
| `osyr audio voice language CODE\|auto` | la lingua che parli |
| `osyr audio voice engine auto\|natural\|fast` | Piper o espeak |
| `osyr audio voice listen fast\|accurate` | whisper base (scaricato) o small |
| `osyr audio voice echo on\|off\|auto` | il cancellatore d'eco in modalità conversazione |
| `osyr audio voice interrupt on\|off` | se parlare sopra la voce la ferma |
| `osyr audio voice detect on\|off` | riconoscere la lingua di ogni frase |

Le scelte sono salvate in `~/.config/osyr/voice.json` (`PREFS` in `voice.py`). Gli errori sono oggetti `Result` con codici
come `AUDIO_NO_SERVICE`, `AUDIO_NO_DEVICE`, `AUDIO_BAD_LEVEL`, `VOICE_NO_PIPER`, `VOICE_BAD_SPEAKER`,
`VOICE_DOWNLOAD_FAILED` (vedi [[osyr-cli]]).

## Che cosa non fa {#limits}

- Non ascolta sempre: premi per parlare e conversazione li avvia la persona. Nulla la sveglia con una parola.
- La modalità conversazione non ha parola di attivazione e si spegne dopo cinque minuti senza parlato.
- Mentre premi per parlare registra, OSYR resta in silenzio; un tocco velocissimo non registra nulla.
- La qualità del riconoscimento dipende dal modello: il modello "veloce" fa più errori.
