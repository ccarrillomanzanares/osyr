---
id: calls
title: "Anrufe: SIP, private Anrufe, Gruppen und Video"
short: Anrufe
summary: SIP-Anrufe mit baresip und private, Ende-zu-Ende-verschlüsselte Anrufe per Link: die Schlüssel in Python, der Medienhelfer in C++, der Anrufserver, das Relay und der Gruppen-Weiterleiter in Go.
commit: 8a9d9847
---

## Warum es diesen Baustein gibt {#why}

OSYR kann zwei Arten von Anrufen machen, und sie haben innen fast nichts gemeinsam.

- **SIP-Anrufe** sind gewöhnliche Telefonanrufe. [[glossary#sip|SIP]] ist das Standardprotokoll von Internet-Telefonanbietern. Man fügt ein Konto seines Anbieters hinzu, und OSYR kann Telefonnummern und `sip:`-Adressen anrufen und Anrufe empfangen. Die Arbeit erledigt **baresip**, ein kleines SIP-Programm.
- **Private Anrufe** brauchen keine Telefonnummer und kein Konto. Man ruft eine Person (oder eine Gruppe von bis zu acht) über einen Link oder ein „Klingeln“ auf deren OSYR an. Die Stimme ist **Ende-zu-Ende-verschlüsselt**: Die Schlüssel existieren nur auf den zwei Computern, sodass der Anrufserver in der Mitte die beiden Seiten nur vorstellt und nichts hören kann.

Die zweite Art ist es, wo der meiste Code liegt. Die Regel dahinter: Dem Server wird nicht vertraut. Alles, was der Server weitergibt, ist mit Schlüsseln versiegelt, die er nie sieht, alles, was er behält, liegt im Speicher, und eine Person, die einen Link bekommt, braucht nur einen Webbrowser.

## Wer was tut {#who}

| Teil | Sprache | Was er tut |
| --- | --- | --- |
| `osyr call` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/cli.py}} und die anderen Dateien von `osyr/call/`) | Python | die Befehle, die Schlüsselvereinbarung, die Anrufsitzung |
| **baresip**, **libre** | C | SIP-Anrufe ({{dir:package/baresip/}}, {{dir:package/libre/}}) |
| `osyr-call-rtc` ({{dir:package/osyr-call-rtc/}}) | C++ | der **Medienhelfer**: WebRTC mit **libdatachannel**, Opus-Stimme, VP8-Video, jeden Frame versiegeln |
| `osyr-call-capture`, `osyr-call-view` | C | die Kamera- und Bildschirmquelle und das Videofenster ({{dir:package/osyr-call-capture/}}, {{dir:package/osyr-call-view/}}) |
| die Anrufseite ({{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}}) | JavaScript | was ein Gast im Browser öffnet; dasselbe Protokoll wie das Python |
| {{file:scripts/call-server.py}} | Python | der Anrufserver: Räume, Postfächer, Long Polling |
| `osyr-sfu` ({{dir:sfu/}}) | Go | der Weiterleiter für Gruppenanrufe |
| ein TURN-Relay (`coturn`) | (außerhalb dieses Repositorys) | gibt die Medien zweier Seiten weiter, die sich nicht direkt erreichen können |

**WebRTC** ist der Standardweg, wie Browser Sprache und Video direkt zwischen zwei Computern senden. **ICE** findet einen Weg zwischen ihnen; **STUN** hilft einem Computer, seine öffentliche Adresse zu erfahren; **TURN** ist ein Relay letzter Instanz, wenn kein direkter Weg funktioniert. {{dir:package/libdatachannel/}} baut die [[glossary#webrtc|WebRTC]]-Bibliothek (Version v0.23.2, aus git).

## SIP-Anrufe: `osyr-calld` {#sip}

Das Programm {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-calld}} führt `daemon.main()` aus {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/daemon.py}} aus. Es ist ein Benutzerdienst ({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call.service}}), der nur startet, wenn `~/.config/osyr/call/accounts.json` existiert (`ConditionPathExists`), sodass eine Person ohne Konto nichts ausführt.

- Es schreibt die Konfiguration von [[glossary#baresip|baresip]] in den Laufzeitordner (`baresip_config`): im Speicher, Modus 0700, **ohne ein Konto darin**. Jedes Konto wird baresip über seinen Kontroll-Socket mit dem Befehl `uanew` übergeben, Passwort inklusive, sodass das Passwort nie außerhalb von `~/.config/osyr/call/secrets/` geschrieben wird. Die eigene Ausgabe von baresip wird weggeworfen, weil sie Nummern und Adressen ausgeben kann.
- Der Kontroll-Socket ist ein **Unix-Socket**, nie ein TCP-Port. Das Standardmodul `ctrl_tcp` von baresip lauscht nur auf TCP; `package/baresip/0001-ctrl_tcp-listen-on-a-unix-socket.patch` fügt den Unix-Socket hinzu. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ctrl.py}} spricht mit ihm in JSON innerhalb von Netstrings.
- baresip benutzt nur die Module, die in `BARESIP_MODULES` von `baresip.mk` aufgelistet sind (account, menu, ctrl_tcp, uuid, g711, opus, srtp, stun, ice, turn, pipewire, auconv, auresamp). Standardmäßig benutzt ein Konto TLS, und das Zertifikat des Anbieters wird geprüft (`sip_verify_server yes`); ein mit `--plain` hinzugefügtes Konto benutzt schlichtes UDP, und der Befehl warnt davor.
- Wird ein SIP-Anruf gewählt oder angenommen, startet der Daemon für den Anruf eine Echo-Unterdrückung (`mic_on`) mit {{file:board/osyr/rootfs-overlay/usr/share/osyr/pipewire/call-echo-cancel.conf}}: dieselbe Datei wie die des Gesprächsmodus ([[voice]]) mit anderen Knotennamen (`osyr-call-source`, `osyr-call-sink`). Fehlt die Unterdrückung, geht der Anruf mit dem Standardmikrofon und -lautsprecher weiter (mit Kopfhörern gibt es dann kein Echo). Private Anrufe starten diese Unterdrückung nicht: Der Medienhelfer nimmt über das Standardmikrofon auf und spielt über den Standardlautsprecher.
- Ein eingehender Anruf zeigt einen Hinweis und einen Klingelton, den der Daemon selbst erzeugt; **Super+Alt+A** nimmt an und **Super+Alt+H** legt auf. Im Gesprächsmodus funktioniert auch das Sagen von „answer“ (annehmen), aber nur, wenn nichts anderes abgespielt wird (`other_audio_playing` in `cli.py`), sodass ein Video, das das Wort sagt, nicht annehmen kann.
- Solange ein Anruf das Mikrofon benutzt, lässt der Gesprächsmodus es los und kommt danach zurück (`store.mic_busy`, `pause_talk`; siehe [[voice]]).

**Wer gefragt wird.** Das Wählen ist nie still. Eine Telefonnummer kostet Geld, also hat sie das Risiko `spend`. Eine `sip:`-Adresse ist ebenfalls `spend`, wenn sie das Telefonnetz erreichen kann (eine Nummer als Benutzer, der eigene Server des Kontos, eine Adresse, die nach Nummer gegeben wird); nur ein Nicht-Nummern-Benutzer bei einer anderen Domain ist `send` (`classify` in `store.py`). Beide fragen jedes Mal. `op_dial` prüft erneut, dass die Anfrage das Token trägt, das nur ein Ja im Chat oder am Terminal erzeugt (`store.token`); ohne es ist die Antwort `CALL_NOT_CONFIRMED`. Das Passwort eines Kontos wird an einer Terminal-Eingabe getippt und geht nie durch ein Argument oder den Chat. Die allgemeine Idee, wer gefragt wird, steht in [[guards]], und wie aus „Ana“ eine Nummer oder Adresse wird, in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/contacts.py}} (die Anwendung Kontakte oder vCard-Dateien in `~/Contacts`).

Was aufbewahrt wird, beschreibt der Anfang von {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/store.py}}: Konten und der Verlauf liegen im eigenen Ordner der Person (`~/.config/osyr`, `~/.local/share/osyr`), den die Werkzeuge des Assistenten nicht lesen. Das Werkzeugprotokoll enthält nur Codes und Dauern, nie eine Nummer oder einen Namen. Eine Zeile zum Verlauf hinzuzufügen (`add_history`) geschieht unter einer Sperre: Die beiden Seiten eines Anrufs und der Postfach-Beobachter können fast gleichzeitig schreiben, in Threads eines Prozesses oder in zwei Prozessen derselben Person, und die Datei wird ganz neu geschrieben. Deshalb laufen Lesen, neue Zeile und Schreiben unter einer Sperre des Prozesses (`_HISTORY_LOCK`) und einem `flock` des Ordners; wo `flock` nicht verfügbar ist, gibt es nur die Sperre des Prozesses.

## Private Anrufe: der Link {#link}

`osyr call private <Kontakt>` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}) tut der Reihe nach Folgendes:

1. Es findet den Kontakt (es muss genau einer sein) und wählt den Weg (`route`): ein **Klingeln**, wenn der Kontakt eine OSYR-Anrufkarte hat, sonst ein **Link per Mail** an seine Adresse (`--ring` und `--mail` erzwingen einen; bei mehreren Adressen ist die Antwort `CALL_AMBIGUOUS`, und `--email` wählt eine).
2. Es fragt die Person (Risiko `send`) und nennt den Kontakt und die Adresse. Der Link steht nie in der Frage. An einem Terminal fragt der Befehl selbst; im Chat fragt der Chat und gibt ein Token zurück.
3. Es legt auf dem Anrufserver einen **Raum** an (`make_room` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}). Das Geheimnis `s` des Raums sind 32 zufällige Bytes. Der **Link** ist die Adresse der Seite, gefolgt von `#v1.` und `s` in base64url. Alles nach dem `#` bleibt im Browser: Es wird nie an den Server gesendet.
4. Es sendet den Link per Mail über die Anwendung Mail (`send_link_mail`) oder ein Klingeln (unten).
5. Es startet den Anruf selbst in einem **abgekoppelten Prozess** (`start_session`): Das Geheimnis geht über seine Standardeingabe, nie seine Befehlszeile. Dieser Prozess ist `private._main_session`, der eine `Session` hält, bis der Anruf endet.

Der Server bekommt das Geheimnis nicht. Aus `s` leiten beide Seiten mit HKDF ab (`derive_link` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py#derive_link}}): die **Raum**-Kennung, ein **Join**-Geheimnis (der Server speichert nur seine SHA-256, sodass er einen echten Gast von einem Rater unterscheiden kann) und einen vorab geteilten Schlüssel (`psk`), der in die Schlüsselvereinbarung eingeht. Ein Raum, den niemand öffnet, lebt höchstens `DEFAULT_TTL` (3600 s); einmal betreten, höchstens 4 Stunden; und ein benutzter Link kann nicht erneut benutzt werden (der Server behält eine Markierung, einen Hash).

Einen Raum anzulegen kostet den Anrufer einen kleinen **Proof of Work**: Der Server gibt eine Aufgabe, und der Anrufer findet einen Zahlenwert, sodass die SHA-256 eines festen Präfixes, der Aufgabe, der Raumkennung und dieses Wertes mit `POW_BITS` (16) Nullbits beginnt (`solve_pow`). Das bremst Fluten; die Grenzen des Servers sind die echte Verteidigung.

## Private Anrufe: die Schlüsselvereinbarung {#handshake}

Das läuft für OSYR in Python ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}} ruft {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}} auf) und in JavaScript in der Seite ({{file:board/osyr/rootfs-overlay/usr/share/osyr/call/callcrypto.js}}); beide ergeben dieselben Bytes, und die Tests vergleichen sie. Der Anfang von `callcrypto.js` ist die genaue Definition. Die zwei Seiten sind **a** (der Anrufer, der den Raum angelegt hat) und **b** (der Gast). Die Nachrichten reisen als undurchsichtige Blobs durch den Server, in dieser Reihenfolge:

1. **b** sendet ein **commit**: die SHA-256 einer zufälligen 32-Byte-Zahl `nB` (`commit_of`). Es zeigt `nB` noch nicht.
2. **a** antwortet mit **hello**: einem frischen öffentlichen **X-Wing**-Schlüssel und seiner Fähigkeiten-Zeichenkette (`CAPS` ist nur `codec=opus`, sodass nichts OSYR von einem Browser unterscheidet). [[glossary#x-wing|X-Wing]] ist ein Schlüsselaustausch, der X25519 mit ML-KEM-768 kombiniert, einem Post-Quanten-Verfahren, sodass aufgezeichnete Anrufe sicher bleiben, auch wenn Quantencomputer kommen.
3. **b** kapselt ein Geheimnis an diesen Schlüssel und sendet **reveal**: `nB` und den Chiffretext. Es sendet auch sein **confirm**.
4. **a** prüft, dass `nB` zum commit passt, entkapselt und sendet sein **confirm**.
5. Beide berechnen den **Transkript-Hash** von allem Gesagten und leiten aus dem gemeinsamen Geheimnis, dem `psk` und dem Transkript sechs Werte ab (`key_schedule`): einen Schlüssel für die Signalisierung (`sig`), einen Medienschlüssel und Salt für jede Richtung und einen Bestätigungsschlüssel. Ein confirm ist ein HMAC über das Transkript; passt er nicht, scheitert die Vereinbarung (`NotSecure`).

Sich vor dem Sehen des Schlüssels auf `nB` festzulegen, hindert jede Seite daran, den **Prüfcode** zu steuern. Der Code sind vier Bilder (Emoji), gewählt aus einem Hash von Raum, öffentlichem Schlüssel und `nB` (`sas_of`, je sechs Bit aus den 64 in `SAS_EMOJI`). Beide Bildschirme zeigen sie, und die zwei Personen sagen sie laut: Unterscheiden sie sich, steht jemand dazwischen, und sie legen auf. OSYR liest sie auch mit der Stimme vor, nur auf diesem Computer (`osyr call say-code`).

Danach wird die gesamte Signalisierung (die WebRTC-Angebote und -Antworten und die Netzwerk-Kandidaten) mit AES-256-GCM unter `sig` **versiegelt**, mit einem Zähler pro Seite (`seal_signal`): Der Server sieht nur weitere undurchsichtige Blobs. Die Nachrichten tragen ein erstes Byte, `0x01` für die Vereinbarung und `0x02` für eine versiegelte (`_on_blob` in `rtc.py`).

## Private Anrufe: der Medienhelfer {#helper}

Python erledigt die Schlüssel; ein getrenntes Programm erledigt den Ton. Warum: Die Medien müssen durch einen echten WebRTC-Stack gehen, und die Schlüssel müssen von einem kleinen, gehärteten Prozess gehalten werden. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#RtcHelper}} startet `osyr-call-rtc` und spricht mit ihm mit einem JSON-Objekt pro Zeile auf dessen Standardeingabe und -ausgabe (das Protokoll steht am Anfang von `package/osyr-call-rtc/src/main.cpp`). Der Helfer sieht nie das Link-Geheimnis; er bekommt nur die zwei Medienschlüssel, mit `give_keys`, auf seiner Standardeingabe. Seine ersten Schritte sind `no_new_privs`, kein Core-Dump (ein Dump würde die Schlüssel enthalten) und Limits für Deskriptoren und Speicher.

Jeder Sprach-Frame wird vor dem Senden mit AES-256-GCM unter dem Schlüssel der Richtung versiegelt (`FrameSealer` in `callcrypto.py`, im Helfer und in der Seite gleich): ein Header mit dem Zähler, dann der auf ein Vielfaches von 128 Bytes aufgefüllte Frame, sodass jeder Sprach-Frame auf der Leitung gleich groß ist. Der Schlüssel wird alle `FRAME_RATCHET` (2^20) Frames weitergedreht, und der Empfänger lehnt wiederholte oder alte Zähler ab (`REPLAY_WINDOW`, 128). Ein Frame, der sich nicht versiegeln lässt, wird nicht gesendet.

Der **Wächter**: Der Helfer ersetzt das Mikrofon durch Stille, bis er einige Frames versiegelt und gesendet und mindestens einen versiegelten Frame der anderen Seite empfangen hat; ist das 3 Sekunden nach „connected“ nicht geschehen (`GUARD_MS` in `main.cpp`), stoppt der Anruf mit `no_frames`. Python prüft es erneut (`GUARD_S`, 5 s). Die Person sieht den Code `NOT_PRIVATE`. So kann ein Build, in dem das Versiegeln stillschweigend nichts tut, keinen ungeschützten Anruf erzeugen.

Bricht der Netzwerkweg ab (zum Beispiel wechselt das WLAN), versuchen beide Seiten, bis zu `RECONNECT_S` (45 s) lang eine neue Verbindung (einen **Leg**) aufzubauen, mit denselben Schlüsseln und Zählern, bevor der Anruf mit `CONNECTION_LOST` endet.

## TURN {#turn}

Ein direkter Weg existiert nicht immer. Nachdem die Schlüssel vereinbart sind, fragt `Peer._start_media` den Server nach kurzlebigen Zugangsdaten (`turn.cred`) und gibt dem Helfer auch die Adresse des Relays. Das Relay gibt nur versiegelte Frames weiter. Der Standard-[[glossary#stun|STUN]]-Server ist `stun:stun.cloudflare.com:3478` (`DEFAULT_STUN`); die Person kann ihn in `~/.config/osyr/call/private.json` ändern (`settings`).

## Klingeln, Karten und Identität {#rings}

Ein Link per Mail funktioniert für jeden. Für ein anderes OSYR gibt es einen schöneren Weg, die **Anrufkarte** (`osyr call card`): ein langlebiger X-Wing-Schlüssel und ein **Postfach** auf dem Server (eine zufällige Kennung). Die Kartenzeichenkette beginnt mit `osyr-call-card:v1.`; man gibt sie Personen, die einen anklingeln dürfen (oder sie kommt aus der Anwendung Kontakte). `osyr call private` führt dann `box.ring` aus: Das Geheimnis des Raums, an den Schlüssel der Karte versiegelt (`ring_seal`), wird ins Postfach gelegt. Der Dienst {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-call-ring.service}} (aus, bis die Person ihn aktiviert; `osyr-calld-ring`) hält einen Long Poll auf das Postfach (`Listener`), öffnet jedes Klingeln, ignoriert Wiederholungen und alte Klingelzeichen und zeigt einen Hinweis. Man hat `RING_ANSWER_S` (40 s) zum Annehmen.

Ein Klingeln, das den Kartenschlüssel des Anrufers beweist, gibt dem Anruf eine **Identitätsprüfung**: Jede Seite sendet der anderen einen Chiffretext an ihren Kartenschlüssel und dann ein MAC, das nur der Besitzer des Schlüssels berechnen kann (`_on_identity`); Medien starten erst, wenn es stimmt, und der Anruf endet mit `IDENTITY_FAILED`, wenn der Beweis nicht innerhalb von `ID_S` (15 s) kommt. Hat die Person die vier Bilder mit diesem Kontakt verglichen, macht `osyr call verify` den Kontakt **verifiziert** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/trust.py}}): Der nächste Anruf mit demselben Schlüssel braucht kein Vergleichen; ändert sich der Schlüssel, bleibt eine Warnung, bis sie wieder vergleichen.

Ein Anruf kann auch enden, bevor der Beweis der anderen Seite angenommen wurde (`close_out` in `private.py`). Bei einem Klingeln über die Karte gilt, sobald die Schlüssel existieren: Ein falscher oder verspäteter Beweis, oder etwas anderes Fehlerhaftes, das vorher ankommt (ein fehlerhaft aufgebauter Beweis, eine versiegelte Nachricht, die sich nicht öffnen lässt: `NOT_SECURE`), führt zur Warnung, dass die andere Seite nicht beweisen konnte, wer sie ist. Eine verlorene Verbindung wird zusammen mit „Der Anruf mit {who} endete, bevor er bestätigt war.“ gemeldet. Legt man selbst auf, kommt die gewöhnliche Meldung. Jedes andere Ende, zum Beispiel wenn die andere Seite zuerst auflegt, ergibt nur diesen Satz, ohne jemanden zu beschuldigen. Ein Klingeln per Mail ergibt ihn, egal wie der Anruf endete. Ein Anruf, der endet, bevor die Schlüssel existieren, bekommt die übliche Meldung.

Eine Person kann auch einen **persönlichen Link** haben (`osyr call mylink`, `r2.`-Links): eine stabile Adresse, die jeder im Browser öffnen kann, um sie anzuklingeln. Die Seite legt einen frischen Raum an und klingelt das Postfach des Besitzers an (`link.ring`). Der Besitzer kann Zeiten dafür festlegen, und ein Klingeln außerhalb der Zeiten wird abgelehnt.

Der Assistent sieht nie einen Link, eine Karte, einen Prüfcode oder eine Adresse: Sie werden nur einer Person an einem Terminal gezeigt (und als sensibel markiert in die Zwischenablage gelegt). Der Assistent darf wissen, dass ein Anruf gestartet, beendet oder fehlgeschlagen ist, mit einem Code.

## Klingelmodus: Klingeln bei einer Einladung per Mail {#ring-mode}

Ein Kartenklingeln setzt voraus, dass der Anrufer die Karte des Empfängers hat. Der **Klingelmodus** liefert dasselbe Ergebnis („klingelt wie ein Telefon“) für einen
Anruflink, der **per Mail** kommt, aber nur, wenn er von einem **verifizierten Kontakt** stammt. Er ist aus, bis die Person ihn einschaltet, und arbeitet in vier Schritten. Entwurf und Prüfung stehen in
`docs/CALLS-PLAN.md`, Abschnitt 5.10.

1. **Ein Geheimnis zwischen zwei Karteninhabern.** Am Ende eines Anrufs mit einer Karte können beide Seiten einen **Paar-Klingelschlüssel** berechnen (`Peer.pair_ring_key` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}): ein HKDF aus den beiden
   Schlüsselvereinbarungen dieses Anrufs und den beiden öffentlichen Schlüsseln, sodass ihn sonst niemand kennen kann und er bei jedem Anruf neu ist. Eine Sitzung speichert ihn nur für eine **verifizierte** Karte (`Session.keep_pair_key`, sofort, wenn der
   Kontakt schon verifiziert ist, sonst wenn die Person die vier Bilder bestätigt). Er liegt in `~/.config/osyr/call/secrets/pairkeys.json` (0600), die 3 neuesten je Karte, und verschwindet, sobald die Verifizierung verschwindet:
   `osyr call unverify`, ein geänderter Schlüssel, eine ersetzte Karte (`trust.remember_pair`, alles unter einer Sperre, `locked` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/ringkey.py}}; die Schlüssel werden *vor* der Markierung gelöscht).
2. **Das Etikett.** Wenn `osyr call private` einen Link per Mail an einen verifizierten Kontakt schickt, berechnet es zusätzlich einen `X-OSYR-Ring`-Header je Karte dieses Kontakts, die einen Paarschlüssel hat (höchstens 4; `ring_tag_make`): die kurze Kennung
   des Schlüssels, die Zeit, Sprache oder Video, und ein MAC über den Raum, die Adresse des Empfängers und die Fingerabdrücke beider Karten in der Reihenfolge Absender-Empfänger (ein Etikett wird nie andersherum geprüft). Die mehreren Karten stammen aus der Funktion
   **mehrere Karten pro Kontakt**: Ein Kontakt hat eine Hauptkarte und bis zu 3 weitere, eine je anderem Gerät (`osyr call card save --device`, nur Sache der Person, in einem Terminal; `trust.ring_cards` listet die verifizierten). `card devices`, `card remove` und `card save --device` finden den Kontakt mit {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#contact_name}}: Ein Name, unter dem schon eine Karte, ein Gerät oder eine Verifizierungsmarke gespeichert ist, wird so genommen, wie er getippt wurde; sonst genügt ein Vorname, wenn genau ein Kontakt passt, mehrere Treffer werden abgelehnt (nie geraten), und nichts Gespeichertes wird umbenannt oder zusammengeführt. Die Etiketten
   gehen im `_meta` der Anfrage an Mail, nie als Argument, sodass weder ein Befehlswort noch der Assistent einen Header setzen kann, und Mail lehnt ein Etikett ab, das nicht dem strengen Muster entspricht ([[falken-apps#host]]).
   `--video` macht dieselbe Einladung für einen Videoanruf.
3. **Der Wächter.** `osyr call mailring on` (nur Sache der Person, in einem Terminal: es zeigt, was geschehen wird, fragt und bietet Ruhezeiten an) schreibt `~/.config/osyr/call/mailring.json` und aktiviert die Benutzereinheit
   {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-mail-ring.service}}, die {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-mail-ring}} startet (nicht dumpbar, keine Core-Datei, Speichergrenze). Es ist eine zweite IMAP-Verbindung zum eigenen Mail-Konto der Person, nur lesend auf INBOX, wartet mit IDLE und
   **markiert, verschiebt und löscht nichts**. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailringcli.py#on_cmd}} ist der Befehl; der Assistent darf `status`, `off` und alles, was das Gerät leiser macht, ausführen und bekommt `USER_ONLY` für das, was es lauter klingeln lässt.
4. **Die Prüfungen, dann das Klingeln.** Für jede neue Mail geht `Watcher._consider` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/mailring.py#Watcher}} in fester Reihenfolge vor und hält beim ersten „Nein“ an: die Form des Etiketts; seine Schlüsselkennung unter den Paarschlüsseln dieses Geräts; genau ein Anruflink
   des konfigurierten Servers im Klartextteil; das MAC (`ring_tag_check`); die Karte ist **jetzt** eine verifizierte Karte eines Kontakts; die Zeit des Etiketts gegenüber dem Datum des Anbieters; eine dauerhafte Liste schon gesehener Räume;
   Frische (3 Minuten); Grenzen (3 je Kontakt in 10 Minuten, 12 pro Stunde insgesamt); Stummschaltung und Ruhezeiten; und erst dann **`room.peek`**, mit einem Budget, damit eine Flut alter Mails die Grenzen des Servers nicht aufbraucht.
   Ist der Raum `gone` (der Anrufer hat aufgelegt oder ein anderes Gerät der Person hat angenommen), klingelt nichts. Besteht alles, übergibt der Wächter das Klingeln über dessen Steuer-Socket (`ring_mail`) an den Kartenlauscher aus [[calls#rings]] (der Lauscher prüft
   die Benutzerkennung der Gegenseite, die Karte und die Zeit noch einmal und nimmt den Namen aus den Kontakten, nie aus der Mail) oder startet einen eigenen. Solange es klingelt, fragt er alle 3 Sekunden mit `peek`. Danach ist der Anruf ein gewöhnlicher privater Anruf und macht den
   Identitätsnachweis der Karte; nur ein Nachweis, der **falsch ankam**, löscht die Paarschlüssel. Was nicht klingelt, wird zu einer leisen Meldung „verpasster Anruf“ und einer Zeile im Verlauf.

Alles, was ein feindlicher Mailserver sendet, gilt als nicht vertrauenswürdig: Literale über 64 KB oder mehr als 4 MB für eine Antwort trennen die Verbindung (`mailring._guard`), eine nicht lesbare Mail wird übersprungen, nichts, was ein Server sagt, beendet den Wächter, und die Wartezeiten
für die Wiederverbindung wachsen von 30 Sekunden auf 15 Minuten. Bei mehreren Personen an einem Computer klingelt es nur für die angemeldete Person (es ist eine Benutzereinheit); die Einladungen der anderen bleiben Mails und werden bei deren Anmeldung zu verpassten Anrufen. Was der
Mail-Anbieter sehen kann, steht im Einwilligungstext, `MAILRING_WORDS` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py}}, und in der Hilfe.

## Der Anrufserver {#server}

{{file:scripts/call-server.py}} ist der Server. Er „stellt nur zwei Seiten vor“: ein HTTP-Server in Python aus der Standardbibliothek mit einer URL, `POST /api/v1`, der ein JSON-Objekt mit einem `op` nimmt. Kennungen erscheinen nie in einem Webserver-Protokoll. Die wichtigsten Operationen, wie in seinem Kopf aufgelistet:

| Op | Bedeutung |
| --- | --- |
| `pow.challenge` | eine frische Proof-of-Work-Aufgabe |
| `room.create`, `room.join` | einen Raum anlegen (Seite a) oder mit dem Join-Geheimnis betreten (Seite b, einmal) |
| `room.send`, `room.recv` | einen Blob an die andere Seite weitergeben; `recv` ist ein Long Poll (antwortet nach 25 s mit nichts) |
| `room.peek` | nur lesend: Wartet der Raum des Links noch auf seinen Gast (`waiting`) oder nicht (`gone`)? Vom Klingelmodus benutzt |
| `room.end` | den Raum beenden; er wird 10 s später vergessen |
| `turn.cred` | kurzlebige TURN-Zugangsdaten für die zwei Seiten eines lebenden Raums |
| `box.open`, `box.ring`, `box.wait` | Postfächer für Klingelzeichen |
| `link.set`, `link.get`, `link.ring`, `link.off` | der persönliche Link |
| `group.*` | Gruppenräume: anklopfen, zulassen, senden, empfangen, SFU-Ticket |

Alles lebt im Speicher, und nichts wird auf die Festplatte geschrieben. Byte- und Zeitlimits (`MAX_BYTES`, Limits pro Adresse) lehnen ab, bevor der Speicher ausgeht. Der Body muss striktes UTF-8 sein, und `json_depth` ({{file:scripts/call-server.py#json_depth}}) lehnt JSON, das tiefer als `MAX_DEPTH` (32) verschachtelt ist, vor dem Parsen ab: Jede Anfrage ist ein flaches Objekt, und unter Python 3.12 brachte tiefe Verschachtelung den ganzen Server im kleinen Stack eines Anfrage-Threads zum Absturz. Ein falscher Beweis bekommt `gone`, dieselbe Antwort wie ein fehlender Raum, sodass die Antwort niemandem sagt, welche Räume existieren. Wie er auf ccmai.org installiert ist, beschreiben {{file:scripts/osyr-call.service}} (eigenes Konto, kein `/home`, Speicherlimit) und {{file:scripts/osyr-call-apache.conf}} (Apache gibt `/api/` und `/sfu/` weiter); das liegt außerhalb dieses Kapitels.

## Die Seite {#page}

{{dir:board/osyr/rootfs-overlay/usr/share/osyr/call/}} ist das, was ein Gast öffnet: `call.html`, `call.js`, `callcrypto.js` und die Worker, mit den noble-Kryptografiebibliotheken in `vendor/` mitgeliefert (ihre Hashes in `vendor/HASHES`). Nichts wird von außen geladen. Das Geheimnis des Links wird nur aus dem Adressfragment gelesen. Auf die eigene Audio-Transformation von WebKit war auf OSYRs Desktop kein Verlass (der Kopf von `rtc.py` sagt, WPE WebKit habe keine funktionierende Encoded Transform), weshalb OSYR für seine eigenen Anrufe den Helfer statt der Seite benutzt.

{{file:scripts/call-page-pin.py}} fixiert die Seite: Es schreibt in `call.html` eine Import Map mit der SHA-384 jedes JavaScript-Moduls, das die Seite importiert (Modul-Worker haben keine Import Map, also werden `transform-worker.js` und was es importiert nicht abgedeckt), und schreibt `csp.txt`, den Content-Security-Policy-Header mit der SHA-256 dieser Inline-Map und ohne anderes erlaubtes Inline-Skript. Der Seitentest führt es mit `--check` aus.

## Video und Bildschirmfreigabe {#video}

Private Anrufe können eine Kamera und einen geteilten Bildschirm tragen, als VP8-Video, pro Frame versiegelt wie die Stimme. Der Helfer sendet und empfängt es, **dekodiert** aber das Video der anderen Seite **nie**: Er gibt die geöffneten, noch kodierten Frames an `osyr-call-view` weiter, das sie in seiner eigenen Sandbox dekodiert (`media.py`). `osyr-call-capture` liest die Kamera oder den Bildschirm und gibt rohe Frames über einen Dateideskriptor an den Helfer. Die Kamera ist gesperrt: Das Capture-Programm öffnet nichts, bis es ein Einmalwort bekommt, und das wird erst gegeben, nachdem die Leiste „CAM call“ gezeichnet hat (sonst `CAMERA_NO_INDICATOR`). Eine Ganzbildschirm-Freigabe sendet schwarze Frames, solange ein privates Fenster (der Passwort-Tresor) auf dem Bildschirm ist, und die Person wird informiert. Die Befehle sind `osyr call camera on|off` und `osyr call share` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/videocli.py}}); eine Kamera einzuschalten ist immer die eigene Handlung der Person.

## Das Anruffenster {#window}

`osyr call window` zeigt den Anruf, bis er endet; `h` legt auf und `m` schaltet stumm
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#window_main}}). Seit v0.76.0 zählt eine Antwort nur für die Frage, die auf dem
Bildschirm stand, als die Taste gedrückt wurde: `y` zum Verifizieren und in einer Gruppe `a` (zulassen), `d` (ablehnen),
`r N` oder `q N` (entfernen). Wechselt, nach wem oder wonach gefragt wird, gilt das vorher Getippte nicht mehr als Antwort
(es wird gelesen, nicht einfach aus dem Puffer gelöscht, damit ein Auflegen oder Stummschalten nie verloren geht), und solange weiter Tasten
ankommen, beantwortet noch nichts die neue Frage.
Eingefügter Text wird ganz verworfen und beantwortet nie die Fragen des Fensters und wirkt auch nicht als `h` oder `m`; das Fenster sagt, dass er nicht angenommen wurde.

## Gruppenanrufe {#group}

Ein privater Gruppenanruf hat bis zu 8 Personen. `osyr call group` (in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcli.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/group.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/grouppeer.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/groupcrypto.py}}) legt einen Gruppenraum an; Kontakte werden mit einem Einmal-Ticket angeklingelt, und alle anderen mit dem Gruppenlink **klopfen an** und warten in einer Lobby, bis der Gastgeber sie zulässt (`admit`, `deny`, `remove`, `lock`). Jedes Paar von Mitgliedern führt die obige Vereinbarung aus; die Stimme wird mit **Absenderschlüsseln** versiegelt, die wechseln (Epochen), wenn jemand beitritt oder geht. Hat der Anrufserver einen Weiterleiter, benutzt jede Gruppe ihn von Anfang an und geht nie zurück; bis zu `SFU_MAX` = 8 Personen. Ohne einen hat jedes Paar von Mitgliedern seine eigene Verbindung (ein „Mesh“), immer über das [[glossary#turn-relay|TURN]]-Relay, nie über einen direkten Weg (kein Relay bedeutet `no_relay`), und höchstens `MAX` = 4 passen hinein.

Der Weiterleiter, **osyr-sfu** ({{dir:sfu/}}, in Go mit der WebRTC-Bibliothek Pion geschrieben), empfängt die versiegelten Frames jedes Mitglieds und sendet sie an die anderen weiter. Er hält keinen Schlüssel und öffnet nichts; er dekodiert, mischt oder wählt keine Sprecher. Jedes Mitglied hat eine Verbindung zu ihm. Der Anrufserver gibt einem zugelassenen Mitglied ein 60-Sekunden-Ticket (`group.sfu`) und sagt dem Weiterleiter, wenn jemand geht (ein Rauswurf), oder erneuert alle zwei Minuten die Lease jedes anwesenden Mitglieds; eine nicht rechtzeitig erneuerte Verbindung wird geschlossen. In `consent.go` sendet der Weiterleiter Medien an eine Adresse nur, solange diese Adresse ihre eigenen Prüfungen weiter beantwortet, sodass ein Mitglied ihn nicht dazu bringen kann, eine Flut an einen Fremden zu senden. Die systemd-Unit des Weiterleiters ist `sfu/deploy/osyr-sfu.service`.

## Was das nicht tut {#limits}

- Der Anrufserver und das Relay sehen, **wer mit wem spricht, wann und wie viel** (Adressen und Größen), nicht, was gesagt wird.
- Der Prüfcode schützt nur, wenn die zwei Personen ihn wirklich vergleichen. Ein verifizierter Kontakt braucht ihn nicht erneut.
- Ein Klingeln oder ein SIP-Anruf kommt nur an, solange der passende Dienst läuft: `osyr-call.service` braucht ein Konto, und `osyr-call-ring.service` und `osyr-mail-ring.service` sind aus, bis die Person sie aktiviert (`osyr call mailring on` aktiviert den zweiten).
- Die Stimme ist Opus mit fester Rate, und Frames werden aufgefüllt, sodass Längen wenig verraten, aber das Timing eines Gesprächs kann das Relay trotzdem sehen.
