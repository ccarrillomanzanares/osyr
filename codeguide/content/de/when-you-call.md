---
id: when-you-call
title: Was passiert, wenn man einen privaten Anruf führt
summary: Von „Ana anrufen“ bis zu ihrer Stimme: der Raum auf dem Anrufserver, der Link per Mail, die Schlüssel und der Prüfcode, der Medienhelfer und das Relay.
commit: 8a9d9847
---

Dieser Ablauf ist ein **privater 1:1-Anruf**, gestartet mit `osyr call private`, so wie der Assistent es tut, wenn man „Ana anrufen“ sagt. Ein Telefonanruf ([[glossary#sip|SIP]]) ist ein anderer Weg ([[calls]]). Die Nummern unten stehen in
der Reihenfolge, in der die Dinge geschehen; die fett gesetzten Namen sind die Programme bei der Arbeit. Der Assistent startet den Befehl, sieht aber nie den Link, die Schlüssel oder den Prüfcode.

## Fragen und den Raum einrichten {#setup}

1. **osyr-chat** führt `osyr call private Ana` aus, und **osyr** erreicht `private_call()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/privatecli.py#private_call}}. Es sucht Ana in den Kontakten ([[everyday-tools]]); es muss genau eine geben.
   `route()` wählt ein **Klingeln** (ring), wenn Ana eine OSYR-Anrufkarte hat, oder eine **Mail** an ihre Adresse.
2. **Die Frage.** Etwas an eine Person zu senden hat das Risiko `send`, deshalb fragt es jedes Mal, mit Nennung von Ana (und der Adresse bei Mail). Im Chat gibt der Befehl `CONFIRM_REQUIRED` und ein Token zurück; der Chat fragt und
   kommt erst nach dem Ja mit dem Token zurück ([[assistant]]). Der Link steht nie in der Frage.
3. **Der Raum.** `make_room()` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/private.py#make_room}}) zieht ein 32-Byte-Geheimnis `s`, leitet daraus die Raum-ID und einen Beitritts-Hash ab, fragt bei **call-server.py** eine Proof-of-Work-Aufgabe an, löst sie (16 Null-Bits) und ruft `room.create` auf. Der Server antwortet mit einem
   `cap` (einer Berechtigung, die nur der Anrufer hat). Der Link ist die Adresse der Seite plus `#v1.` und `s`; was nach `#` steht, geht nie zum Server.

## Ana erreichen {#reach}

4. **Per Mail:** `send_link_mail()` sendet die Einladung über die Mail-Anwendung mit dem Link darin (es gelten die eigenen Regeln von Mail). Sagt die Antwort, dass die Mail möglicherweise abgegangen ist, bleibt der Raum erhalten, und der Befehl sagt, sie nicht erneut zu senden.
   **Per Klingeln:** `ring_seal()` versiegelt das Geheimnis für den Kartenschlüssel von Ana, und `box.ring` legt es in ihren Briefkasten auf dem Server; **osyr-calld-ring** auf ihrem Computer, das den Briefkasten per Long-Poll im Blick hat, öffnet es und zeigt eine Meldung
   (Super+Alt+A nimmt an, Super+Alt+H lehnt ab, innerhalb von 40 s). **Per Mail an einen verifizierten Kontakt** trägt die Einladung außerdem `X-OSYR-Ring`-Etiketten; hat Ana den Klingelmodus eingeschaltet, prüft ihr **osyr-mail-ring** sie und lässt es genauso klingeln, nachdem ein `room.peek` gezeigt hat, dass der Raum noch wartet ([[calls#ring-mode]]).
5. **start_session()** startet einen abgekoppelten Prozess, `private._main_session`, und gibt ihm das Geheimnis auf seiner Standardeingabe (nie in seinen Argumenten). Ein Fenster für den Prüfcode öffnet sich, und man sieht „waiting“ (wartet) und eine Meldung.
   Der Befehl kehrt zurück; der Anruf läuft in diesem Prozess weiter.

## Die Schlüssel erzeugen {#keys}

6. Ana öffnet den Link (die Seite in ihrem Browser oder ihr OSYR nach einem Klingeln). **Ihre Seite (b)** ruft `room.join` mit dem Beitrittsgeheimnis auf und sendet das **Commit** auf den Schlüssel, den sie offenlegen wird ([[calls#handshake]]).
7. **Die eigene Seite (a)**, in `Peer` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/rtc.py#Peer}}), macht Long-Polling auf `room.recv`. Sie beantwortet **hello** mit einem frischen öffentlichen [[glossary#x-wing|X-Wing]]-Schlüssel. Ana kapselt ein und sendet **reveal** und **confirm**; man prüft das Commit, entkapselt und sendet sein **confirm**
   (`Caller` und `Guest` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/call/callcrypto.py}}).
8. Beide Seiten leiten dieselben Schlüssel ab. Das erste Ereignis ist `code`: **vier Bilder** werden aus einem Hash des Raums, des eigenen öffentlichen Schlüssels und ihrer Nonce gewählt. `Session.tell_code()` zeigt sie in einer Meldung und sagt sie auf dem eigenen
   Computer laut an (außer man hat das mit `osyr call say-code off` ausgeschaltet). Hat man eine Karte mit bewiesenem Schlüssel angerufen, warten die Bilder auf den **Identitätsnachweis** (`id` und `idok`, höchstens 15 s); ein zuvor verifizierter Kontakt bekommt stattdessen „verified contact“ (verifizierter Kontakt). Endet der Anruf, bevor der Nachweis der anderen Seite angenommen wurde, hängt die Meldung vom Grund ab: eine Warnung bei einem falschen, verspäteten oder fehlerhaft aufgebauten Nachweis, sonst meist, dass der Anruf endete, bevor er bestätigt war, und die gewöhnliche Meldung, wenn man selbst auflegt ([[calls#rings]]). Man sagt sich gegenseitig die Bilder. Mit einer Karte berechnen beide Seiten aus demselben Austausch außerdem einen **Paar-Klingelschlüssel**; er wird nur für einen verifizierten Kontakt gespeichert und erlaubt es Anas Computer, einer späteren Einladung per Mail zu vertrauen ([[calls#ring-mode]]).

## Den Ton erzeugen {#sound}

9. Nach den Schlüsseln fragt `_start_media()` den Server nach kurzlebigen **TURN**-Zugangsdaten (`turn.cred`) und startet **osyr-call-rtc**. Es gibt dem Helfer die beiden Medienschlüssel über dessen Standardeingabe (`give_keys`) und sendet dann `start` mit der Rolle
   (`offer` für einen selbst). Der Helfer sieht das Geheimnis nie.
10. Der Helfer erzeugt das [[glossary#webrtc|WebRTC]]-Angebot; Python **versiegelt** es mit dem Signalisierungsschlüssel und sendet es als Blob (`room.send`). Anas Seite antwortet auf dieselbe Weise. Netzwerkkandidaten folgen, ebenfalls versiegelt. Der Server sieht nur Blobs.
11. WebRTC (**libdatachannel**) findet einen Weg: direkt, wenn es geht, über das Relay, wenn es sein muss. Steht er, sagt der Helfer `connected`.
12. **Der Wächter.** Der Helfer hält das Mikrofon stumm, bis er Frames versiegelt und gesendet und einen von Ana empfangen hat. Geschieht das nicht innerhalb von 3 Sekunden nach `connected`, endet der Anruf mit `no_frames` (der Code, den man sieht, ist
    `NOT_PRIVATE`). Dann gehen die ersten echten Sprach-Frames hinaus, jeder versiegelt
    unter dem Medienschlüssel und auf eine feste Größe aufgefüllt. Das Ereignis `guard` meldet es Python, das es in die Spur schreibt. Bei einem Netzwechsel versuchen beide Seiten bis zu 45 Sekunden lang neue Verbindungen, bevor der Anruf endet.

## Auflegen {#end}

13. `osyr call hangup` (oder Anas Seite) beendet ihn: `Session.finish` bittet den `Peer`, aufzulegen, der ein versiegeltes `bye` sendet, den Helfer stoppt und `room.end` aufruft (der Server vergisst den Raum 10 s später, und der Link ist verbraucht); dann bekommt die Chronik eine Zeile (`store.add_history`).
    Die Spur in `tools.log` hat den Grundcode (`ENDED`, `ENDED_OTHER`, `NOT_SECURE`, `NOT_PRIVATE` ...), nie einen Namen oder einen Link.
