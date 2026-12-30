---
id: start-here
title: "Hier beginnen: OSYR auf einer Seite"
summary: Woraus OSYR besteht, wie die Teile aufeinander aufbauen, wo jeder im Repository liegt und wie dieser Leitfaden zu lesen ist.
commit: 934d8e2c
---

## Was OSYR ist {#what}

OSYR ist ein Betriebssystem für gewöhnliche Computer mit einem KI-Assistenten, der **auf dem Computer selbst** läuft, auf dessen Prozessor, auch ohne Internet. Man spricht oder schreibt mit dem Assistenten, und er erledigt Dinge auf dem Computer: sich mit dem WLAN verbinden, eine Notiz schreiben, ein Dokument finden, einen Anruf machen, das System aktualisieren.

Es ist kein Programm, das auf einem anderen System installiert wird. Das ganze System wird aus dem Quellcode mit **Buildroot** gebaut, einem Werkzeug, das einen Linux-Kernel und eine ausgewählte Menge von Programmen zu einem einzigen Festplatten-Image zusammenbaut. Dieses Image ist auf einem USB-Stick, in einer virtuellen Maschine und in den Testmaschinen dasselbe.

Dieser Leitfaden erklärt den **Code**: was jeder Teil tut, warum es ihn gibt und welche Dateien man öffnen sollte. Er setzt voraus, dass man Befehle in einem Terminal ausführen kann, nicht dass man diesen Code kennt. Jedes Kapitel wurde gegen den Code eines bestimmten Commits geprüft, der unten im Kapitel steht.

## Die Karte {#map}

Jedes Kästchen ist ein Kapitel. Von unten nach oben lesen: Jede Schicht läuft auf den Schichten darunter.

:::map
Was man benutzt | desktop, falken-apps, voice, voice-anywhere, calls, sync-and-sharing, everyday-tools, the-box
Der Assistent | assistant, guards, model-server
Die einzige Schnittstelle des Systems | osyr-cli
Wer an der Tastatur sitzt | login-and-session, people-and-homes
Aktuell und sicher halten | updates, security-hardening, diagnostics
Den Computer starten | boot-and-slots, install-and-first-start
Wo es gebaut und geprüft wird | build-and-image, tests-and-bench
Der Computer | "Prozessor, Speicher, Festplatte", "Bildschirm, Tastatur, Ton, Kamera", "Netzwerk"
:::

In Worten, von unten:

- **Das Image** wird auf einem Build-Server aus diesem Repository gebaut ([[build-and-image]]) und mit Tests und einem Benchmark geprüft ([[tests-and-bench]]).
- **Die Festplatte** hat zwei Kopien des Systems, Slot A und Slot B, und ein getrenntes `/home`. [[glossary#grub|GRUB]] startet einen Slot; eine neue Version kommt in den anderen, sodass ein schlechtes Update immer rückgängig gemacht werden kann ([[boot-and-slots]], [[updates]]). Die Installation auf die Festplatte und der erste Start stehen in [[install-and-first-start]].
- **Personen** melden sich an einem Anmeldebildschirm an; der Home-Ordner jeder Person ist mit ihrem eigenen Schlüssel verschlüsselt ([[login-and-session]], [[people-and-homes]]).
- **Der Befehl `osyr`** ist die eine Tür zum System, für die Person wie für den Assistenten: Jede Aktion ist `osyr <Bereich> <Befehl>`, und jede Antwort ist kurzes JSON mit einem stabilen Code ([[osyr-cli]]).
- **Der Assistent** ist eine Schleife um ein Sprachmodell: Er liest die Worte der Person, das Modell wählt ein Werkzeug, fester Code entscheidet, ob das laufen darf oder erst gefragt werden muss, und das Ergebnis geht zurück an das Modell ([[assistant]], [[guards]]). Das Modell selbst läuft in einem eigenen Server hinter einem Wächter ([[model-server]]).
- **Was man benutzt** liegt obenauf: der [[glossary#sway|sway]]-Desktop, die Falken-Anwendungen (Notizen, Kalender, Mail ...), der Webbrowser (OSYR Browser, OSYRs eigene Übersetzung des Firefox-Codes), Sprache (auch aus jedem Fenster, [[voice-anywhere]]), Anrufe, Synchronisation und die vielen Alltagsbefehle. Programme, die OSYR nicht mitbringt, laufen in einem Container, der Box ([[the-box]]).
- **Zwischen den Releases** prüft ein geplanter Auftrag auf dem Build-Server jedes Paket des Images und baut sonntagnachts die sicheren Basis-Updates und startet das Ergebnis; er veröffentlicht nie ([[build-and-image#weekly]], Skripte des Projekts, nicht im Image).

## Sechs Regeln hinter jeder Entscheidung {#principles}

Sie stammen aus `docs/ARCHITECTURE.md`. Wenn Code seltsam aussieht, ist meist eine davon der Grund.

1. **Das kleine Modell bestimmt.** Alles ist so entworfen, dass ein kleines Modell (4 Milliarden Parameter) auf dem Prozessor eines Computers es gut bewältigt. Was ein großes Modell braucht, ist eine Zugabe.
2. **Das System spricht in strukturierten Daten.** Der Assistent arbeitet über `osyr ... --json` und liest nie den freien Text von Linux-Werkzeugen, an dem kleine Modelle am häufigsten scheitern.
3. **Wissen steckt in den Gewichten und in der Dokumentation, nicht im Prompt.** Die festen Anweisungen an das Modell sind kurz gehalten; Einzelheiten schlägt man mit einem Werkzeug nach (`osyr doc`, das `--help` eines Befehls).
4. **Sicherheit steckt im System.** Ein schreibgeschütztes System, A/B-Slots, Rückfragen und Sperren werden vom Code erzwungen, nicht dem Modell höflich aufgetragen.
5. **Alles ist überprüfbar.** Zu jeder Funktion gehören Testfälle und eine Prüfung des Endzustands. Sie sind zugleich der Benchmark und die Trainingsdaten.
6. **Ein Image, überall.** Der Computer, [[glossary#qemu|QEMU]] und die Trainingsmaschinen führen genau dasselbe Image aus.

## Wo im Repository was liegt {#layout}

| Pfad | Was dort liegt |
| --- | --- |
| `configs/osyr_x86_64_defconfig` | Buildroots Liste dessen, was ins Image kommt |
| `package/` | unsere eigenen Buildroot-Pakete: Programme, die Buildroot nicht hat (greetd, llama-cpp-asr, die Anruf-Helfer ...) |
| `browser-build/` | das Rezept, das OSYR Browser aus dem Firefox-Code baut, getrennt von Buildroot |
| `board/osyr/` | die Kernel-Einstellungen, GRUB, das Festplatten-Layout und die Skripte, die nach dem Bau laufen |
| `board/osyr/rootfs-overlay/` | **alles, was OSYR dem System hinzufügt**: der Befehl `osyr`, der Assistent, Dienste, Einstellungen |
| `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/` | das Python-Paket hinter dem Befehl `osyr`; hier liegt der Großteil der Logik |
| `board/osyr/rootfs-overlay/usr/lib/falken/` | die Falken-Anwendungen |
| `sfu/` | der Weiterleiter für Gruppenanrufe, in Go, der auf dem Server läuft |
| `scripts/` | Veröffentlichen, Signieren, die Server für Anrufe und Synchronisation, Vorschauen |
| `tests/` | die Tests (`make test`), mit Ersatz für Hardware und Dienste in `tests/doubles/` |
| `bench/`, `sandbox/` | der Benchmark des Assistenten und seine Wegwerf-Testsitzung |
| `docs/` | Pläne und Entscheidungen; `ARCHITECTURE.md` und `SECURITY.md` sind die wichtigsten |
| `web/` | die Website unter ccmai.org/osyr |

:::note
**Wie Pfade in diesem Leitfaden geschrieben werden.** Eine Datei des Overlays wird so gezeigt, wie sie auf einem laufenden OSYR liegt: `/usr/lib/osyr/osyr/cli.py` ist im Repository `board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py` (mit dem Mauszeiger auf den Link sieht man den vollen Pfad). Jeder Dateiname ist ein Link zur Datei auf GitHub. Andere Pfade, wie `scripts/publish.sh`, gelten ab dem obersten Ordner des Repositorys.
:::

## Wörter, die überall vorkommen {#words}

- **Slot**: eine der zwei Kopien des Systems auf der Festplatte (A oder B).
- **Bereich** (englisch *space*): das erste Wort nach `osyr`, eine Gruppe von Befehlen (`osyr net`, `osyr box`, `osyr people`).
- **Werkzeug** (*tool*): etwas, das das Modell auszuführen verlangen darf: der Befehl `osyr`, die Shell, eine Fähigkeit einer Falken-Anwendung.
- **Wächter** (*guard*): fester Code, der entscheidet, ob ein Werkzeugaufruf läuft, nachfragt oder abgelehnt wird.
- **Anbieter** (*provider*): wo das Modell läuft: das lokale Modell oder ein entfernter Server, den man hinzugefügt hat.
- **Person**, **Administrator**: ein Konto des Computers; ein Administrator darf Personen hinzufügen und das System aktualisieren.

Die übrigen stehen im [[glossary]].

## Wie dieser Leitfaden zu lesen ist {#how}

- **Die Bausteine** erklären je einen Teil: warum es ihn gibt, wie er funktioniert und welche Dateien zu ihm gehören. Man liest die, die man braucht.
- **Was passiert, wenn …** folgt einem Ereignis durch mehrere Bausteine, Schritt für Schritt, und nennt bei jedem Schritt das Programm und die Datei, die handelt. Ein guter erster Einstieg: [[when-you-log-in]].
- **Nachschlagen**: jeder `osyr`-Befehl mit dem Code, der ihn umsetzt ([[commands]]), und das [[glossary]].

Der Leitfaden ersetzt nie den Code: Wenn beide sich widersprechen, hat der Code recht, und das Kapitel ist veraltet (das Datum seiner Prüfung steht unten auf jeder Seite).
