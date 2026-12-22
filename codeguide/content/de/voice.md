---
id: voice
title: "Sprache: zuhören, sprechen und Gespräch"
short: Sprache
summary: Push-to-talk, Diktat und das freihändige Gespräch: Aufnahme mit PipeWire, Cohere Transcribe 2.0 Nano (vom Server von llama.cpp ausgeführt) für die Worte, Piper-Stimmen über sherpa-onnx für die Antworten.
commit: 7da7a167109e
---

## Warum es diesen Baustein gibt {#why}

OSYR ist für Menschen gedacht, die vielleicht nicht tippen wollen. Also kann man den Assistenten ansprechen, und er kann zurücksprechen. Zwei Regeln prägen den ganzen Code:

- **Sprache verlässt den Computer nie.** Erkennung (Ton zu Text) und Synthese (Text zu Ton) laufen immer lokal, auch wenn das Modell des Chats ein externer Anbieter ist: Nur der Text geht dorthin (siehe den Kopf von {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}}). Audio wird nicht gespeichert.
- **Es muss auf einem langsamen, alten Computer funktionieren.** Ein Großteil des Codes dreht sich darum, einen Vierkernprozessor nicht auszuhungern: eine Transkription auf einmal, Modelle geladen gehalten, niedrige Prioritäten, den Computer messen und einen leichteren Weg wählen.

Es gibt drei Arten zu sprechen und eine, die Antwort zu hören.

| Art | Wie man sie startet | Was mit den eigenen Worten geschieht |
| --- | --- | --- |
| Push-to-talk | **Super+Leertaste** halten, sprechen, loslassen | der Text geht an den offenen Chat, als hätte man ihn getippt |
| Diktat | **Super+Strg+Leertaste** halten, sprechen, loslassen | der Text wird in das Fenster getippt, das den Fokus hat |
| Gespräch | **Super+Alt+Leertaste** oder `/talk` im Chat | freihändig: Der Chat hört die ganze Zeit zu und antwortet laut |
| (das `/voice` des Chats) | `/voice` tippen, sprechen, Enter drücken | wie Push-to-talk, nimmt aber bis zum Enter auf |

Die drei Tasten sind in {{file:board/osyr/rootfs-overlay/etc/sway/config}} gesetzt und rufen alle das Programm {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} auf (siehe [[desktop]], wie [[glossary#sway|sway]] Tasten belegt). Sie funktionieren über jedem Fenster, ohne zum Chat zu gehen; eine vierte Taste, Super+A, öffnet ein schwebendes Eingabefenster für Menschen, die nicht sprechen oder hören können. Was der Assistent mit dem vorderen Fenster macht, und dieses Eingabefenster stehen in [[voice-anywhere]].

## Die Teile {#pieces}

| Teil | Was es ist |
| --- | --- |
| **PipeWire** | der Sound-Server des Systems. Jede Aufnahme und Wiedergabe geht darüber (`pw-record`, `pw-play`). |
| **Cohere Transcribe 2.0 Nano**, ausgeführt von `asr-server` | wandelt Sprache in Text um. Der Server ist `llama-server` v1.2.0 von llama.cpp, gebaut von {{dir:package/llama-cpp-asr/}} und installiert als `/opt/asr/bin/asr-server`. Das Modell sind zwei Dateien in `/usr/share/osyr/models/stt`: der Decoder (Q4_K_M, 54 MB) und der Audio-Encoder (`mmproj-*.gguf`, 383 MB). Lizenz: Apache-2.0. |
| **Piper**-Stimmen, ausgeführt von **sherpa-onnx** | wandeln Text in natürliche Sprache um. Gebaut von {{dir:package/sherpa-onnx/}}, das nur das Programm `sherpa-onnx-offline-tts` und seine Bibliothek installiert. |
| **espeak** | eine kleine Roboterstimme: der Ersatz für eine Sprache ohne Piper-Stimme und die „schnelle“ Stimme. |
| **Echo-Unterdrückung** | ein PipeWire-Modul, das die eigene Stimme des Assistenten aus dem entfernt, was das Mikrofon hört. |

Zwei Pakete lassen nur die Hardware funktionieren: {{dir:package/sof-bin/}} installiert Intels Audio-Firmware (SOF) nach `/lib/firmware/intel`, und {{dir:package/alsa-ucm-conf/}} installiert die ALSA-UCM-Profile (die Beschreibungen, die dem System sagen, wie der Soundchip eines Laptops verdrahtet ist). Ohne sie zeigen manche Computer kein Mikrofon.

Der Erkenner hat keinen Patch. Das Paket {{dir:package/llama-cpp-asr/}} baut nur den Server (`--target llama-server`), auf der CPU, mit einer eigenen Kopie von ggml (der Bibliothek, die rechnet) und allen CPU-Varianten in `/opt/asr/lib`, sodass dasselbe Image auf einem alten und auf einem neuen Prozessor läuft. Es ist ein zweites llama.cpp, weil das des Assistenten älter ist (siehe [[model-server]]) und Cohere Transcribe v1.2.0 braucht; seine Bibliotheken würden in `/usr/lib` mit denen des Assistenten kollidieren, deshalb hat es einen eigenen Ordner. Beim Bauen bleiben die Webseite, Downloads, HTTPS und Unterprozesse weg. Zur Laufzeit startet `talk.asr_argv()` es mit `--host` auf einem Unix-Socket, `--no-webui --no-slots --offline` und einer Anfrage auf einmal (`-np 1`), und `talk.asr_env()` gibt ihm eine saubere Umgebung (llama.cpp liest Optionen aus `LLAMA_ARG_*`-Variablen). Der Socket wird mit Modus 0600 in einem Ordner mit 0700 angelegt, sodass kein anderer Benutzer und keine Webseite ihn erreichen kann. Der Server startet außerdem mit einem OOM-Wert von 500 (`STT_OOM_ADJ`), damit er bei Speichermangel vor der Sitzung der Person beendet wird, wie das Modell des Assistenten.

Das Modell versteht 14 Sprachen, sechs davon sind die von OSYR: Spanisch, Englisch, Französisch, Deutsch, Italienisch und Portugiesisch. Katalanisch versteht es nicht; siehe [[voice#catalan]].

## Push-to-talk, Schritt für Schritt {#ptt}

Das Programm {{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}} hat diese Befehle: `start`, `stop`, `dictate`, `talk`, `ask` (Super+A, [[voice-anywhere#prompt]]), `transcribe FILE` (für Tests) und `serve`. Jeder Tastendruck ist ein Prozess, von sway gestartet.

1. **Taste runter: `osyr-voice start`.** `ptt.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}}) erlaubt eine Aufnahme auf einmal. `voice.start()` startet `pw-record` mit 16 kHz, mono, 16 Bit und schreibt seine Prozessnummer in eine pid-Datei. Die Aufnahme, diese pid-Datei und die Tastenmarkierungen liegen im **versteckten** Teil des Laufzeitordners, `$XDG_RUNTIME_DIR/osyr/` (mit `voice.private_dir` als 0700 angelegt), werden mit 0600 geschrieben und ohne Links zu folgen gelesen (`voice.write_private`, `read_private`), sodass ein Befehl, den der Assistent ausführt, die Stimme, die gleich verstanden wird, weder einschmuggeln noch ersetzen kann. Erst dann bringt es OSYRs eigene Stimme zum Schweigen (`stop_speaking`): Die Kommentare sagen, dass auf einem langsamen Computer alles, was warten kann, nach dem Recorder kommt. Der Tastendruck sendet dem Chat außerdem ein Signal (`FRONT_SIGNAL`), damit er festhält, welches Fenster vorn war ([[voice-anywhere#front]]).
2. **Der Erkenner beginnt zu laden, während man spricht.** `ensure_server()` startet `osyr-voice serve` im Hintergrund. Dieser Prozess ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#serve}}) führt `asr-server` auf einem Socket im Laufzeitordner aus, mit geladenem Modell, und behält es `IDLE_S` (300 Sekunden) nach dem letzten Tastendruck. Er benutzt alle Kerne außer einem (höchstens 4: `threads()`) bei nice 4, damit der Sound-Server einen Kern behält und das lokale Modell nicht ausgehungert wird. Läuft im Gesprächsmodus schon ein Server, wird dieser benutzt.
3. **Taste hoch: `osyr-voice stop`.** `ptt.stop()` hält den Recorder an. Eine Aufnahme kürzer als `MIN_SECONDS` (0,6 s, in `voice.py`) wird verworfen. Lief das Loslassen, bevor der Tastendruck den Recorder überhaupt gestartet hatte (ein sehr kurzes Antippen), sagt eine Markierungsdatei `voice.released` im selben versteckten Ordner dem Tastendruck, aufzugeben.
4. **Auf die eigene Runde warten.** `ptt.queue()` gibt jeder Transkription ein Ticket und bedient sie der Reihe nach, eine auf einmal. Der Kommentar nennt den Grund: Zwei getrennte Lesevorgänge mit vier Threads auf vier Kernen brauchten 31 s und 20 s für 2 s Sprache, die allein 5 s brauchen.
5. **Transkribieren.** `voice.recognise()` benutzt den geladenen Server, wenn es einen gibt (`ptt.transcribe_with_server`). Konnte keiner beschafft werden, startet es für diesen einen Lesevorgang einen eigenen Server und beendet ihn danach (`ptt.transcribe_own`: langsamer, weil zuerst das Modell lädt). So oder so geht die Anfrage über `Stt` in `talk.py`: Sie schickt den Ton als WAV an `/v1/audio/transcriptions` mit Temperatur 0, und Audio länger als 30 s (`PIECE_S`) wird in Stücken gesendet, die an den leisesten Stellen geschnitten werden (`pieces()`). Ein Text, der sich öfter wiederholt, als jemand in dieser Zeit spricht, wird einmal gesagt (`looping`, `unloop`). Ein Stück **ohne Stimme** wird gar nicht gesendet (`talk.has_speech`: eine Tonhöhe, die `VOICE_MIN_S` anhält, oder `WHISPER_S`, 0,3 s, Geräusch über dem Raum und über `SILENT_DB`, -60 dBFS, was auch Flüstern abdeckt). Der Grund: Cohere Transcribe erfindet einen Satz für Stille; 3 s der digitalen Nullen eines stummgeschalteten Mikrofons kamen als vollständiger englischer Satz zurück. `Stt.transcribe` überspringt solche Stücke und zählt sie in `stt.silent`. `recognise()` startet nur dann einen eigenen Server, wenn der geladene verschwunden ist (`OSError`, `http.client.HTTPException`); ein Server, der über die Zeitgrenze hinaus beschäftigt ist oder mit einem Fehler geantwortet hat, löst stattdessen eine Ausnahme aus, denn ein zweiter 490-MB-Server daneben würde es nur schlimmer machen.
6. **Die Sprache wählen.** `voice.transcribe_()` folgt dieser Reihenfolge: Die Sprache, die man mit `osyr audio voice language` gesetzt hat, wird dem Modell vorgegeben. Ist keine gesetzt, wird eine Aufnahme kürzer als `SHORT_HINT_S` (3 s) in der erwarteten Sprache gelesen (der zuletzt gehörten oder der des Systems), weil kurze Schnitte ohne Sprache schlechter herauskamen. Eine längere wird ohne Sprache gelesen, und die Sprache wird aus den Wörtern erraten (`voice.guess_language`: häufige Wörter und kennzeichnende Buchstaben jeder der sieben Sprachen; es braucht `GUESS_MIN` Wörter und einen Vorsprung von `GUESS_SURE`, 0,3). Ist der Tipp nicht eindeutig, wird die erwartete Sprache benutzt. Die gehörte Sprache wird (`heard` in `voice.json`) erst nach zwei Lesungen in Folge mit mindestens `HEARD_WORDS` (6) Wörtern in dieser Sprache gemerkt (`voice.remember_heard`), sodass ein falsch gelesenes Geräusch sie nie ändert. Mit `osyr audio voice detect on` wird jeder Satz erraten und in seiner eigenen Sprache beantwortet. Ist die Sprache Katalanisch, wird nichts transkribiert: siehe [[voice#catalan]].
7. **Zustellen.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#deliver}} schreibt `{"text", "lang"}` in `$XDG_RUNTIME_DIR/osyr/chat.inbox` und sendet `SIGUSR1` an den Chat (seine pid steht dort in `osyr/chat.pid`). Der Posteingang wird als neue private Datei geschrieben und per Umbenennen an seinen Platz gelegt (`inbox_put`); der Chat nimmt ihn, indem er ihn zuerst umbenennt, und liest nur eine gewöhnliche Datei des Benutzers mit genau einem Namen, höchstens `INBOX_MAX` (64 KB) groß (`inbox_take`). Bis v0.70.0 lag der Posteingang oben im Laufzeitordner, wo jedes Programm der Person Worte hineinschreiben konnte, die der Chat für gesprochen hielt. Wurde eine frühere Nachricht noch nicht gelesen, werden die neuen Worte danach angefügt. Ist kein Chat offen, hört man „No chat window is open.“ (Kein Chat-Fenster ist offen.) ([[assistant]] erklärt, was der Chat damit tut; [[when-you-speak]] folgt dem ganzen Weg.)

Jeder Tastendruck hinterlässt eine Zeile im Werkzeugprotokoll (`voice start`, `voice stop`) mit Zahlen und festen Wörtern, nie den gesagten Worten: wie lange die Taste gehalten wurde gegenüber dem behaltenen Audio, Zeit bis zum ersten Audio, welcher Server geantwortet hat, die Wartezeit in der Warteschlange. Codes wie `SHORT`, `RECORDER_DIED`, `NOTHING_HEARD`, `TRANSCRIBE_FAILED`, `NO_CHAT` sagen, wie es endete.

:::note
Bis v0.63.0 war der Erkenner whisper.cpp, mit einem „schnellen“ und einem „genauen“ Modell. Cohere Transcribe war auf dem Testlaptop sowohl schneller als auch weit genauer, deshalb gibt es jetzt ein Modell und nichts zu wählen.
:::

## Diktat {#dictation}

`osyr-voice dictate` erledigt die Schritte 3 bis 6 und tippt den Text dann mit `wtype` in das fokussierte Fenster, statt ihn dem Chat zuzustellen (`dictate()` in `osyr-voice`). Ist der Text leer, wird nichts zugestellt (`NOTHING_HEARD`).

## Sprechen: `voice.speak()` {#speak}

Jeder Teil von OSYR, der etwas sagen muss, ruft `speak()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}} auf: die Antworten des Chats, Erinnerungen, Akkuwarnungen. Es blockiert nie. Was es tut:

- **Überspringt**, wenn Push-to-talk aufnimmt (`VOICE_MIC_OPEN`): Das Mikrofon darf OSYR nicht hören.
- **Wählt die Engine** mit `tts_engine()`: [[glossary#piper|Piper]], wenn die Sprache eine Stimme in `/usr/share/osyr/models/piper/<Sprache>` hat und die Wahl der Person (`osyr audio voice engine auto|natural|fast`) es erlaubt; bei `auto` wird [[glossary#espeak|espeak]] benutzt, wenn der Gesprächsmodus Piper hier als zu langsam gemessen hat (`TTS_SLOW_S`, `TTS_SLOW_RTF` in `talk.py`).
- **Startet eine Stimm-Prozessgruppe** und trägt sie in `.../osyr/speaking` ein. Eine neue Stimme schneidet die älteren ab (`stop_speaking`), außer bei einem Hinweis (`wait=True`), der bis zu `WAIT_MAX` (30 s) auf die aktuelle Stimme wartet.
- **Mit Piper** wird die Antwort in Sätze zerlegt (`sentences()`) und in eine Datei geschrieben, und {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-say-piper}} liest sie einzeln vor: Während einer über `pw-play` läuft, wird der nächste synthetisiert, sodass die Sprache auch bei einer langen Antwort nach ein paar Sekunden beginnt. Ein Satz, der viel zu lange spielt (eine Soundkarte, die keine Samples mehr annimmt), wird von `timeout` abgeschnitten.
- **Mit espeak** steht der Text nie in einer Befehlszeile (jeder Benutzer könnte ihn in `/proc` lesen): Er wird in eine private Datei geschrieben, geöffnet, und die Datei wird gelöscht, bevor die Stimme beginnt.
- **Wenn die Stimme endet**, schreibt {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-speak-done}} eine Zeile ins Werkzeugprotokoll (Engine, Sprache, Zeit, Exit-Code, das Ende der Fehler, aber nie den gesprochenen Text) und hinterlässt bei einem Fehler ein Wort, damit der Chat es der Person einmal sagt („The voice (piper/espeak) could not speak“, die Stimme (piper/espeak) konnte nicht sprechen).

## Gesprächsmodus {#talk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py}} ist die größte Datei dieses Bausteins (etwa 3.700 Zeilen). Der Chat-Prozess besitzt sie: `Talk` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/talk.py#Talk}}) wird nur von der Person ein- und ausgeschaltet. `Talk._start()` tut der Reihe nach Folgendes:

1. Benutzt ein Anruf das Mikrofon, startet es nicht (Anrufe nehmen das Mikrofon, siehe [[calls]]).
2. Es hält den geladenen Server von Push-to-talk an (zwei Modelle würden nicht in den Speicher eines kleinen Computers passen).
3. **Sprachprüfung.** Ist die Sprache, in der zugehört werden soll, Katalanisch (`unheard_language`), startet es nicht und sagt das offen ([[voice#catalan]]).
4. **Geschwindigkeitsprüfung** (`speed_check`): Es transkribiert einen Testsatz mit dem Modell des Images und behält das Ergebnis in `talk-speed.json` (in `~/.local/state/osyr`). Ist es langsamer als `TOO_SLOW` (6 s, zweimal gemessen), wird der Modus nicht angeboten und sagt, man solle Push-to-talk benutzen. Dieselbe Prüfung sagt, ob Piper zu langsam ist.
5. Es startet seinen eigenen `asr-server` (Klasse `Stt`) auf einem Socket mit Modus 0600.
6. Es wählt, ob die Echo-Unterdrückung benutzt wird (`choose_echo`): an, außer man hat sie ausgeschaltet oder der Computer wurde als langsam gemessen; dann spricht es ohne Unterdrückung und hört nicht zu, während es spricht („leichter“ Modus).
7. Es startet die **Echo-Unterdrückung** (Klasse `EchoCancel`): `pipewire -c talk-echo-cancel.conf`, ein eigener [[glossary#pipewire|PipeWire]]-Client, bei nice -11 (siehe unten). Der Chat nimmt dann von `osyr-talk-source` auf und spielt seine Stimme auf `osyr-talk-sink`, sodass die Unterdrückung die Stimme aus dem Mikrofon entfernen kann und man über den Assistenten hinwegsprechen kann.
8. Es öffnet das Mikrofon: `pw-record --raw` in eine Pipe (keine Datei), und startet zwei Threads: den Zuhörer und einen Watchdog.

Der Zuhörer zerlegt den Strom von 20-ms-Frames mit `Vad`, einem kleinen Stimmdetektor, in Äußerungen: Ein Frame ist „stimmhaft“, wenn er 10 dB über einem Rauschboden liegt, der dem Raum folgt, und Sprache beginnt, wenn es 6 der letzten 10 Frames sind. Eine Äußerung endet nach `END_MS` (700 ms) Stille oder wird bei einer Pause bei `MAX_S` (20 s) abgeschnitten. Geräusche ohne Stimme darin (Tippen, Klopfen, ein Husten) werden losgelassen, ohne den Erkenner aufzurufen (`voice_seconds` sucht eine Tonhöhe, die so lange anhält wie ein Vokal; `has_speech` lässt außerdem ein Flüstern durch, nie aber digitale Stille, ein Rauschen oder ein Brummen). Ein Clip von 2,5 s oder mehr mit unter 0,5 s Stimme wird ebenfalls losgelassen (`sparse`, `SPARSE_CLIP_S`, `SPARSE_VOICE_S`; die Stimme wird einmal gezählt, vom Zuhörer): ein Tonhöhen-Ausschlag in langem Lärm, kein Wort. Echte kurze Antworten in einem ruhigen Raum sind Clips von 0,5-1,2 s, und von 1,5-2,3 s mit einem Atemzug oder Tastengeräusch gleich nach dem Wort, deshalb liegt die Grenze darüber; ein Wort, dem 2 s oder mehr Tastengeräusch folgen, würde ebenfalls losgelassen (hingenommen; jede Äußerung wird mit `voice_s` und `peak_over_floor_db` aufgezeichnet, und ein Clip, der die Rede des Assistenten unterbrochen hat, wird nie so beurteilt). Dann transkribiert `Talk._heard()`, verwirft Halluzinationen und Schleifen (Text in einer Schrift, die keine Sprache von OSYR ist, etwa `うん。`, wird durch `OTHER_SCRIPT` in `clean_text` verworfen; und nur im Gesprächsmodus ein Text, bei dem mindestens die Hälfte der Wörter einen Buchstaben außerhalb der Alphabete der sieben Projektsprachen hat (`word_counts`, eine Erlaubnisliste, `PROJECT_LETTERS`; „Mày ơi“ 1 von 2 und Griechisch werden verworfen, „llama a Bjørn“ 1 von 3 bleibt ganz erhalten; ein allein gesagter fremder Name wird ebenfalls verworfen, hingenommen); Push-to-talk und Besprechungen nutzen das nicht), verwirft einen Text mit zu vielen Wörtern für die wenige Stimme, die da war (`invented`: mehr als `WORDS_FREE`, 3, plus `WORDS_PER_VOICED_S`, 12, pro Sekunde Stimme; er ersetzt eine Sicherung, die die eigene Sicherheit des Erkenners nutzte, die dieser Server nicht liefert), verwirft, was die eigene Stimme des Assistenten ist, die zurückkommt (`echo_of`), und hält einen Satz, der auf ein Wort wie „the“ oder „de“ endet, `HOLD_S` (2,5 s) zurück, damit er sich mit dem Rest verbindet. Erst dann stellt es den Text dem Chat zu.

Spricht man über die Antwort hinweg (**Barge-in**), schneidet `barge_in()` die Stimme sofort ab; die Antwort des Modells hält beim nächsten Stück an. Die Antwort wird Satz für Satz gesprochen, während das Modell sie schreibt (`Sentences`, `Speaker`).

Der Watchdog schaltet den Modus nach `IDLE_S` (300 s) ohne Sprache aus, wenn das Mikrofon stockt oder wenn die Echo-Unterdrückung stirbt, und sagt immer, warum. Beginnt ein Anruf, lässt `pause_for_call()` das Mikrofon los, und der Modus kommt von selbst zurück, wenn der Anruf endet.

## Welches Mikrofon: eine Regel für jedes Zuhören {#micpick}

*Noch nicht veröffentlicht: kommt in der Version nach v0.71.0.* In v0.71.0 lautete die Regel „nie von selbst das Mikrofon eines Headsets“, weil das Aufnehmen davon das Headset von Musikqualität auf sein Freisprechprofil umschaltet und diese Umschaltung auf einem echten Laptop einmal die Verbindung brach. Diese Regel hatte eine schlimmere Wirkung: Wer das Headset mit dessen eigener Taste stummschaltete, glaubte, OSYR könne ihn nicht hören, während der Gesprächsmodus mit dem Mikrofon des Laptops zuhörte. Der Besitzer entschied anders, und {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} ist jetzt die einzige Stelle, die entscheidet, welches Mikrofon das eigene Zuhören von OSYR benutzt: der Gesprächsmodus, Drücken zum Sprechen, das Diktat, die schwebende Eingabe, die Mikrofonprüfung von `osyr audio` und Besprechungsaufnahmen. Anrufe und Bildschirmaufnahmen mit Mikrofon behalten ihre eigene Wahl. Die Regel, der Reihe nach ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py#decide}}):

1. **Das, das die Person gewählt hat** (`osyr audio mic use`, in `voice.json` als `mic` gespeichert), und nichts anderes: Ist es nicht da, beginnt das Zuhören nicht und sagt es (`MicMissing`, Code `MIC_MISSING`).
2. **Sonst ein verbundenes Headset mit Mikrofon.** Nur ein echtes Headset zählt (`is_headset_node`): die stabile Quelle `bluez_input.<Adresse>` von WirePlumber, kein Telefon und kein Abspielgerät, die ihren Ton hierher schicken.
3. **Sonst das Standardmikrofon** (oder das erste echte Mikrofon, wenn der Standard kein Mikrofon ist).

Der Knoten ist für das ganze Zuhören **festgelegt**: `record_argv()` gibt `pw-record` `--target <Knoten>` und `node.dont-reconnect` mit, und der Gesprächsmodus tut dasselbe für den Aufnahmestrom der Echo-Unterdrückung. Ohne das verschiebt WirePlumber einen Strom, dessen Gerät verschwunden ist, stillschweigend auf den Standard. Ein Headset wird immer von seinem stabilen Knoten aufgenommen, und OSYR setzt selbst kein Profil: WirePlumber schaltet es auf Freisprechen, solange der Strom verbunden ist, und 2 s danach zurück auf Musik (`micpick.is_headset_profile`, `audio.wait_headset_profile` für die Prüfung, die auf die Umschaltung wartet). Wird das Mikrofon eines Headsets benutzt, sagt der Gesprächsmodus das beim Start, mit dem Hinweis, dass der Ton des Headsets beim Zuhören schlechter ist und dass seine Stummtaste OSYR stumm schaltet.

Drücken zum Sprechen entscheidet über `micpick.target()` und behält die Entscheidung 30 s (`CACHE_S`, in `mic-pick.json` im versteckten Laufzeitordner), weil das Lesen von PipeWire vor jedem Druck die ersten Wörter abschneiden würde; ein Mikrofon zu wählen oder ein Headset, das sich verbindet oder geht, verwirft sie (`forget()`). Weicht das Mikrofon vom letzten Mal ab, sagt der Druck es einmal. Der Gesprächsmodus (`Talk`) schaut alle 3 s nach (`LOOK_S`, in einem eigenen Thread, mit `micpick.node_names`): Fehlt sein Mikrofon bei zwei Blicken hintereinander (`LOST_LOOKS`), schaltet `Talk.mic_lost` den Modus aus und sagt es auf dem Bildschirm und laut in den sieben Sprachen, und **hört nie mit einem anderen Mikrofon stattdessen zu**; ein Headset, das sich später verbindet, wird einmal angeboten, nie genommen; und eine neue Wahl der Person (auch über den Assistenten) bewegt den Modus, sobald niemand spricht, wobei nur Rekorder und Echo-Unterdrückung neu geöffnet werden, nicht der Erkenner. Ein Anruf, der den Modus pausiert, bringt ihn auf dasselbe Mikrofon zurück oder lässt ihn aus und sagt, es sei verloren gegangen.

Die Seite der Person sind `osyr audio mic list` (die Mikrofone, nummeriert, und das, mit dem OSYR zuhört) und `osyr audio mic use [auto|headset|computer|<Nummer>]` (siehe [[voice#audio]]); die Beschreibung des Werkzeugs `osyr` in `osyr-chat` gibt dem Assistenten beide. Die Protokolle halten nur Codes (`MIC_HEADSET`, `MIC_CHOSEN`, `MIC_DEFAULT`, `MIC_MISSING`, `MIC_UNREADABLE`, `NO_MIC`, `MIC_LOST`), nie die Adresse oder den Namen eines Headsets (`public()` maskiert sie).

## Die Konfiguration der Echo-Unterdrückung {#echo}

{{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/talk-echo-cancel.conf}} lädt PipeWires `libpipewire-module-echo-cancel` mit der webrtc-Bibliothek. Die Kommentare der Datei enthalten die Lehren: Der Zyklus ist auf 1920 Samples bei 48 kHz (40 ms) gesetzt, weil die Standardrundung von PipeWire auf dem Testlaptop eine abgehackte Stimme ergab; die automatische Verstärkung ist aus, weil sie einen stillen Raum auf die Lautstärke einer Stimme hochdrehte. Ihre Knoten sind nie das Standardmikrofon der Sitzung. Fehlt das webrtc-Plugin, startet `Talk` sie nicht und hebt stattdessen die Schwelle des Detektors an. Anrufe benutzen eine Kopie mit anderen Knotennamen ([[calls]]).

{{file:board/osyr/rootfs-overlay/etc/security/limits.d/osyr-audio.conf}} lässt die Personen der Gruppe `osyr-people` (und das `osyr` des USB-Sticks) die Nice-Stufe eines Prozesses auf -11 senken, wo die Unterdrückung läuft, wie PipeWire es tut. Echtzeitpriorität gewährt es nie.

## Der Pegel des Mikrofons {#miclevel}

Ein zu laut eingestelltes Mikrofon macht **übersteuerten** (*clipped*) Ton (Spitzen flach abgeschnitten), und der Erkenner liest das als nichts. Der Bericht, der zu {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}} führte, war ein Computer, dessen Mikrofonverstärkung und Aufnahme-Gain auf dem Maximum standen: 12-16 % der Frames übersteuerten. Das Modul liest und ändert die eigene Verstärkung der Soundkarte über `amixer` oder die Lautstärke der PipeWire-Quelle. Im Gesprächsmodus senkt es die Verstärkung um eine Stufe und misst erneut, wenn zwei Sekunden Sprache mehr als `CLIP_HIGH` (2 %) übersteuerte Frames haben, nie unter einen Mindestwert; die Person wird einmal informiert. Nach einer Push-to-talk-Aufnahme tut `review_wav()` dasselbe, höchstens eine Stufe pro Aufnahme, und ein Hinweis sagt es. Die Pegel werden pro Mikrofon in `~/.local/state/osyr/mic-level.json` behalten; nur ein von der Person gewählter Pegel (`osyr audio mic level`) wird beim Start der Sitzung (eine Zeile der sway-Konfiguration) und beim Start des Gesprächsmodus zurückgesetzt. Eine Quelle ohne ALSA-Karte darunter (Bluetooth, virtuell) bleibt unberührt.

## Der Befehl `osyr audio` {#audio}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/audio.py}} registriert `osyr audio` (`register()`); es liest den Zustand mit `pw-dump` und ändert die Lautstärke mit `wpctl`. Die maximale Lautstärke ist 100 %.

| Befehl | Was er tut |
| --- | --- |
| `osyr audio status` | der benutzte Ausgang und das Mikrofon und ihre Lautstärke, und (noch nicht veröffentlicht) `listening`: das Mikrofon, mit dem OSYR zuhört, warum, die Wahl und wie man sie ändert |
| `osyr audio volume [up\|down\|0-100] [--mic]` | die Lautstärke zeigen oder setzen (Schritte von 5) |
| `osyr audio mute [on\|off\|toggle] [--mic]` | den Ausgang (oder das Mikrofon) stummschalten |
| `osyr audio mic [mute\|unmute\|level\|check]` | das Mikrofon, mit dem OSYR zuhört (nicht der Standard, wenn sie sich unterscheiden; noch nicht veröffentlicht): stummschalten, die Verstärkung der Karte setzen (`low`, `medium`, `high`, ein Prozentwert, `auto`) oder einige Sekunden aufnehmen und den Ton beurteilen |
| `osyr audio mic list` | (noch nicht veröffentlicht) die Mikrofone, nummeriert, mit dem markierten, mit dem OSYR zuhört |
| `osyr audio mic use [auto\|headset\|computer\|<Nummer>]` | (noch nicht veröffentlicht) das Mikrofon wählen, in `voice.json` gespeichert bis zur Änderung; ohne Wert sagt es, welches und warum |
| `osyr audio test [text]` | einen Testsatz mit espeak sprechen |
| `osyr audio voice status` | Stimme, Sprecher, Zuhörmodus, benutzte Engine |
| `osyr audio voice speaker N` | welcher Sprecher der Piper-Stimme der Sprache vorliest |
| `osyr audio voice language CODE\|auto` | die Sprache, die man spricht |
| `osyr audio voice engine auto\|natural\|fast` | Piper oder espeak |
| `osyr audio voice listen` | keine Wahl mehr: Es sagt, dass es ein Modell gibt, und verwirft die alte gespeicherte Wahl |
| `osyr audio voice echo on\|off\|auto` | die Echo-Unterdrückung im Gesprächsmodus |
| `osyr audio voice interrupt on\|off` | ob das Sprechen über die Stimme hinweg sie anhält |
| `osyr audio voice detect on\|off` | die Sprache jedes Satzes erkennen |

Die Wahlen werden in `~/.config/osyr/voice.json` gespeichert (`PREFS` in `voice.py`). Fehler sind `Result`-Objekte mit Codes wie `AUDIO_NO_SERVICE`, `AUDIO_NO_DEVICE`, `AUDIO_BAD_LEVEL`, `AUDIO_BAD_MIC`, `AUDIO_UNREADABLE`, `VOICE_NO_PIPER`, `VOICE_BAD_SPEAKER` (siehe [[osyr-cli]]).

## Katalanisch wird nicht gehört {#catalan}

Cohere Transcribe kennt kein Katalanisch. Auf dem Testlaptop (17. Dez. 2026) waren 76 % der Wörter eines katalanischen Satzes falsch, als Spanisch gelesen. OSYR verbirgt das nicht: `voice.check_heard()` löst `LanguageNotHeard` für eine Sprache in `NOT_HEARD` (`("ca",)`) aus, und die Person bekommt `voice.not_heard_line()`, einen Satz in ihrer eigenen Sprache, der sagt, dass noch nicht auf Katalanisch zugehört werden kann, dass man stattdessen tippen oder eine andere Sprache wählen soll und dass OSYR weiterhin Katalanisch spricht. Dasselbe geschieht bei Push-to-talk, im Gesprächsmodus, bei `osyr audio voice language ca` (gespeichert, mit diesem Satz), bei `osyr audio voice` (Status) und bei Besprechungen (`MEETING_LANGUAGE_NOT_HEARD`, siehe [[everyday-tools]]).

Ist Katalanisch nur ein **Tipp** (keine Sprache gesetzt), wird es nur mit Belegen abgelehnt: `voice.guessed_catalan()` braucht `CATALAN_ONLY_MIN` (2) Wörter, die katalanisch und in keiner anderen Sprache von OSYR sind (`voice.catalan_only`), oder ein „l·l“. Eine falsche Ablehnung ist schlimmer als eine verpasste: „Va a ser difícil“ ist Spanisch, und „va“ ist auch ein Wort des Spanischen, Französischen, Italienischen und Portugiesischen. Ohne diesen Beleg wird die erwartete Sprache benutzt.

## Was das nicht tut {#limits}

- Es hört nicht die ganze Zeit zu: Push-to-talk und Gespräch werden von der Person gestartet. Nichts weckt es durch ein Wort.
- Der Gesprächsmodus hat kein Weckwort und geht nach fünf Minuten ohne Sprache aus.
- Solange Push-to-talk aufnimmt, schweigt OSYR; ein sehr kurzes Antippen nimmt nichts auf.
- Es kann nicht auf Katalanisch zuhören (nächster Abschnitt).
