---
id: when-you-speak
title: Was passiert, wenn man Super+Leertaste hält und spricht
summary: Vom Tastendruck bis zur gesprochenen Antwort: Aufnahme, Cohere Transcribe, die Chat-Runde und die Piper-Stimme.
commit: 4d608411
---

Dieser Ablauf ist **Push-to-Talk**: Man hält **Super+Leertaste**, spricht, lässt los, und der Assistent antwortet auf dem Bildschirm und laut. (Das Diktat, **Super+Strg+Leertaste**, teilt sich
die Schritte 1 bis 8 und tippt dann stattdessen den Text; die Freisprech-Unterhaltung ist eine andere Schleife, beschrieben in [[voice]].) Ein Chat-Fenster muss offen sein, denn der Text wird
dorthin geliefert. Die fett gesetzten Namen sind die Programme, die in jedem Schritt handeln.

## Solange man die Taste hält {#hold}

1. **sway** sieht die Taste. In {{file:board/osyr/rootfs-overlay/etc/sway/config}} läuft `bindsym --no-repeat $mod+space exec osyr-voice start`, wenn die Taste nach unten geht, und
   `bindsym --release $mod+space exec osyr-voice stop`, wenn sie hochkommt (`--no-repeat`, damit das Halten der Taste nicht viele Rekorder startet). Siehe [[desktop]].
2. **osyr-voice start** ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-voice}}) ruft `ptt.start()` auf ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ptt.py#start}}). Es erlaubt eine Aufnahme gleichzeitig. Wurde eine ältere Aufnahme von einem Tastendruck vor mehr als
   `LOST_S` (120 s) gestartet, ging ihr Loslassen verloren, und sie wird verworfen. Es sendet dem Chat außerdem `FRONT_SIGNAL`, damit der Chat das Fenster festhält, das man in diesem Moment vorn hatte ([[voice-anywhere#front]]).
3. `voice.start()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#start}}) startet **pw-record** (16 kHz, mono, 16 Bit), das ein WAV in den versteckten Ordner `/run/user/<uid>/osyr/` schreibt, und schreibt seine Prozessnummer dort in eine pid-Datei; das Mikrofon ist das, das `micpick.target()` wählt: das, das du gewählt hast, sonst das eines verbundenen Headsets, sonst der Standard, festgelegt, damit die Aufnahme nie zu einem anderen wechselt (neu in v0.72.0: v0.71.0 wählte nie das eines Headsets; [[voice#micpick]]). Ist das gewählte nicht da, sagt der Druck es und nimmt nichts auf.
   Erst danach bringt es die eigene Stimme von OSYR zum Schweigen (`stop_speaking`), damit das Mikrofon den Assistenten nicht hören kann, und bittet die Leiste, die Aufnahmemarkierung zu zeigen.
4. `ptt.ensure_server()` startet **osyr-voice serve** im Hintergrund, wenn kein Erkenner geladen ist. Dieser Prozess führt **asr-server** (den Server von llama.cpp mit Cohere Transcribe) an einem Socket im Laufzeitordner aus, sodass das Modell lädt, während man spricht.
   Hat der Unterhaltungsmodus schon einen, wird dieser benutzt. Der Server bleibt 300 Sekunden nach dem letzten Tastendruck bestehen (`IDLE_S`).

## Wenn man loslässt {#release}

5. **osyr-voice stop** führt `ptt.stop()` aus, das den Rekorder mit SIGINT stoppt (damit das WAV ordentlich geschlossen wird). Eine Aufnahme kürzer als 0,6 s (`MIN_SECONDS`) wird weggeworfen, und nichts geschieht.
   Ging das Loslassen so schnell, dass der Tastendruck den Rekorder noch nicht gestartet hatte, hinterlässt es eine Markierungsdatei, und der Tastendruck gibt auf (`RELEASED_FIRST`).
6. Eine übersteuerte Aufnahme senkt die Verstärkung der Karte um eine Stufe (`mic_review`, aus {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/miclevel.py}}), mit einer Meldung.
7. **Die Warteschlange.** `voice.transcribe()` zieht ein Ticket (`ptt.queue`): Es läuft nur eine Transkription gleichzeitig, in der Reihenfolge der Anfragen. Läuft schon eine, sagt eine Meldung „Still understanding what you said before“ (Verstehe noch, was du vorhin gesagt hast).
8. **asr-server** liest den Ton ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#recognise}}): über den geladenen Server, wenn er bereit ist (es wartet bis zu `LOAD_WAIT`, 60 s, auf einen Server, der noch lädt), sonst über einen Server, der für diesen einen Lesevorgang gestartet wird. Die Sprache kommt aus der Einstellung der Person
   (`osyr audio voice language`); ist keine gesetzt, wird sie aus den Wörtern erraten, mit Rückfall auf die zuletzt gehörte oder die des Systems ([[voice]] hat die Regeln). Eine Aufnahme ohne Stimme wird nie an das Modell geschickt (es würde einen Satz erfinden), und eine unter 3 s wird in der erwarteten Sprache gelesen. Katalanisch wird nicht gehört: Das wird offen gesagt, und nichts wird zugestellt. Das Ergebnis ist der Text und die Sprache.

## Zum Chat und zurück {#chat}

9. **osyr-voice** ruft `voice.deliver()` auf, das `{"text", "lang"}` nach `chat.inbox` im versteckten Ordner `/run/user/<uid>/osyr/` schreibt und das Signal SIGUSR1 an **osyr-chat** sendet (seine pid steht dort in `chat.pid`).
   Worte, die schon im Posteingang warten, bleiben erhalten: Die neuen kommen danach. Ohne offenen Chat hört man nur „No chat window is open.“ (Kein Chat-Fenster ist offen.), und der Schritt endet.
10. **osyr-chat** wacht auf, liest den Posteingang (`read_inbox`) und nimmt die Worte als die nächste Nachricht der Person. Es startet eine Runde mit der gesprochenen Sprache, als hätte man die Zeile getippt ([[assistant]] beschreibt eine Runde:
    das Modell, die Werkzeuge, die Wächter). War man in einem anderen Fenster, ist die Runde **away**: Sie ändert weder Desktop noch Fokus, und jede Frage, die sie an einen hat, wird im schwebenden Eingabefenster gestellt ([[voice-anywhere]]).
11. Wenn die Antwort fertig ist, sieht `answered()` in `osyr-chat`, dass die Nachricht gesprochen war (eine gesprochene Sprache ist gesetzt), und ruft `voice.speak()` mit der Antwort auf. (Im Unterhaltungsmodus wurde die Antwort schon Stück für Stück gesprochen.)

## Die gesprochene Antwort {#answer}

12. `voice.speak()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/voice.py#speak}}) prüft zuerst, dass Push-to-Talk nicht erneut aufnimmt (tut es das, überspringt es, und der Text bleibt auf dem Bildschirm). Es entfernt Markdown-Zeichen, wählt die Engine mit `tts_engine`
    (**Piper**, wenn die Sprache eine Stimme hat und die Person nicht **espeak** gewählt hat und eine noch gültige Messung nicht sagt, dass Piper auf diesem Computer zu langsam ist: [[voice#tts-engine]]) und startet eine Stimme in einer eigenen Prozessgruppe.
13. Mit [[glossary#piper|Piper]] liest **osyr-say-piper** die Antwort Satz für Satz: **sherpa-onnx** schreibt jeden Satz als WAV, während **pw-play** den vorigen abspielt, sodass die Stimme innerhalb von ein paar Sekunden beginnt.
14. Wenn die Stimme endet, schreibt **osyr-speak-done** eine Zeile in das Werkzeug-Log (Engine, Sprache, Zeit und Exit-Code, nie die Worte). Ist die Stimme fehlgeschlagen, sagt der Chat es der Person einmal.

Drückt man **Super+Leertaste** erneut, während sie spricht, unterbricht Schritt 3 sie sofort.

## Wo es weitergeht {#next}

- [[voice]] erklärt jeden Baustein ausführlicher: die Warteschlange, die Modelle, die Engines, den Mikrofonpegel.
- [[voice-anywhere]] behandelt das vordere Fenster, das schwebende Eingabefenster (Super+A) und Away-Runden.
- [[calls]] behandelt, was geschieht, wenn das Mikrofon stattdessen für einen Anruf gebraucht wird.
