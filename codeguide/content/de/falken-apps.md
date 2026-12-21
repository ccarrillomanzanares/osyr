---
id: falken-apps
title: Die Falken-Anwendungen
short: Falken-Apps
summary: Notizen, Kalender, Mail, der Browser und der Rest: wie eine Anwendung Fähigkeiten deklariert, wie daraus Befehle und Werkzeuge werden, wer gefragt wird, Ansichten und Rückgängigmachen.
commit: 61c23e6b
---

## Warum es diesen Baustein gibt {#why}

OSYR kommt mit fünfzehn kleinen Anwendungen: Notizen, Kalender, Kontakte, Mail, der Browser, Dokumente, Tabellen, Folien, Diagramme, Fotos, Musik, Videos, Nachrichten, Wetter und Karten. Sie heißen **Falken-Anwendungen**. Falken ist ein eigenes offenes Projekt (ein „agent-native application profile“, ein agentennahes Anwendungsprofil); OSYR trägt eine Kopie davon. Die Kopie liegt in {{dir:board/osyr/rootfs-overlay/usr/lib/falken/}}, und {{file:board/osyr/rootfs-overlay/usr/lib/falken/VERSION}} hält fest, von welchem Commit des Falken-Repositorys sie stammt.

Das Problem, das Falken löst: Eine für eine Person geschriebene Anwendung hat Schaltflächen und Dialoge, und ein Assistent kann diese nicht sicher benutzen. Eine Falken-Anwendung hat **keinen Bildschirm und keine Fragen**. Sie sagt nur, was sie kann (ihre **Fähigkeiten**, *capabilities*: „eine Notiz hinzufügen“, „einen Termin verschieben“, „eine Mail senden“) und wie riskant jede ist. Das Betriebssystem, das Falken den **Host** nennt, erledigt alles darum herum:

- Es entscheidet, ob die Person zuerst ja sagen muss;
- es prüft hinterher, dass die Sache wirklich geschehen ist;
- es schreibt eine Zeile in ein Protokoll;
- es zeigt Ergebnisse in einem Fenster;
- es nimmt die letzte Änderung zurück, wenn man darum bittet.

So verhalten sich fünfzehn Anwendungen gleich, und keine kann vergessen zu fragen. Das Modell bekommt kurze, regelmäßige Befehle, und die Sicherheit steckt in Code, den es nicht überspringen kann.

## Die Teile {#parts}

| Teil | Wo | Aufgabe |
| --- | --- | --- |
| der Helfer zum Schreiben einer Anwendung | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}} | ein MCP-Server in wenigen Zeilen: Fähigkeiten mit `@app.capability(...)` deklarieren |
| der Host | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py}} | startet Anwendungen, fragt, prüft, protokolliert, macht rückgängig, öffnet Ansichten |
| das Ansichtsfenster | {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}} | zeichnet ein Ergebnis in einem Terminalfenster |
| die OSYR-Befehlszeile dafür | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}} | macht aus Fähigkeiten `osyr notes add ...` |
| die Anwendungen | {{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/}} | je ein Manifest `<name>.json` und ein Ordner |
| das eigene Zeichnen des Büros | `falken/draw.py`, `pdf.py`, `ttf.py`, `picture.py` | Diagramme, Folien und PDF, nur mit der Standardbibliothek gemacht |

Alles in der Falken-Bibliothek benutzt nur die Standardbibliothek von Python, damit es ins Image passt.

## Eine Anwendung ist ein MCP-Server {#mcp}

**MCP** (Model Context Protocol) ist ein Standardweg, wie ein Programm einem Assistenten „Werkzeuge“ anbietet. Eine Falken-Anwendung ist ein [[glossary#mcp|MCP]]-Server über ihre Standardeingabe und -ausgabe: eine JSON-Nachricht pro Zeile. {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/mcp.py}} ist das Wenigste davon, von Hand geschrieben, weil [[glossary#buildroot|Buildroot]] keine MCP-Bibliothek hat. Es enthält den `Client`, den der Host benutzt, um eine Anwendung als Kindprozess zu starten und mit ihr zu sprechen, mit einem Zeitlimit (`timeout`, 30 s) für jede Antwort.

Eine Anwendung wird über ein **Manifest** installiert, zum Beispiel {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes.json}}: ein `name`, eine `description` (das liest der Assistent, um zu entscheiden, *wann* er die Anwendung benutzt) und ein `command`. {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#load_manifests}} liest die `.json`-Dateien aus drei Orten, der Reihe nach: dem Ordner `apps` neben der Bibliothek (auf OSYR ist das `/usr/lib/falken/apps`), `/usr/lib/falken/apps` und dem `~/.local/share/falken/apps` der Person; die erste mit einem gegebenen Namen gewinnt, sodass die Datei einer Person nie eine Systemanwendung ersetzen kann.

### Eine Fähigkeit deklarieren {#capabilities}

In {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/app.py}} ist eine Fähigkeit eine Python-Funktion mit einem Dekorator. Der Dekorator nimmt:

- `risk`: eines von `read`, `create`, `modify`, `delete`, `send`, `spend` (`RISKS` in `falken/__init__.py`);
- `params` und `required`: die Argumente, als JSON-Schema;
- `postcondition`: wie man hinterher prüft, dass es funktioniert hat;
- `preview`: eine Funktion, die sagt, was sie tun *würde*, ohne es zu tun;
- `undo`, `view`, `confirm`, `listed`, `network`, `secrets` und einiges mehr.

Daraus werden die Standard-Hinweise des MCP-Werkzeugs (`readOnlyHint`, `destructiveHint`; die Tabelle `ANNOTATIONS`) und Falkens eigene Felder in `_meta` (Schlüssel wie `falken/risk`, in `falken/__init__.py` `META_RISK` ... genannt). Die Anwendung fragt die Person nie etwas und schreibt nie das Protokoll: Die Datei sagt das in ihrem Kopf. Gibt der Host `falken/dry_run` mit, antwortet die Anwendung nur mit ihrer Vorschau.

Ein Blick in {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes/notes_app.py}} zeigt das Muster: `list` und `find` sind `read`; eine Notiz hinzuzufügen ist `create`; einen Teil zu ändern ist `modify`; eine Notiz in den Papierkorb zu verschieben ist `delete`. Nichts wird zerstört: Jede Änderung behält die Version davor in `~/Notes/.versions`, und das Löschen verschiebt die Notiz nach `~/Notes/.trash`. Die Notizen selbst sind einfache Markdown-Dateien in `~/Notes`, die jedes andere Programm lesen kann; die anderen Anwendungen speichern ihre Daten genauso, in gewöhnlichen Formaten (ein `.ics`-Kalender, ein `.vcf`-Adressbuch, `.odt`, `.ods`, `.odp`, `.drawio`, Maildir).

## Was der Host bei jedem Aufruf tut {#host}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#call}} und das innere `_call` tun der Reihe nach Folgendes:

1. **Starten** der Anwendung und Lesen ihrer Fähigkeiten.
2. **Das Risiko ansehen.** Der Benutzer wird zuerst gefragt, wenn das Risiko in `CONFIRM_RISKS` steht (`delete`, `send`, `spend`), wenn die Fähigkeit gar kein Risiko deklariert (`unknown`) oder wenn sie `falken/confirm` trägt. Noch läuft nichts. Der Host fragt die Anwendung nach ihrer **Vorschau**, erzeugt ein zufälliges **Token** für einmalige Verwendung, speichert *nur einen Hash davon* (`_key`) in `pending.json` im Zustandsordner und antwortet `CONFIRM_REQUIRED` mit dem Token. Das Token gilt `TOKEN_TTL` (300 s).
3. Der Aufruf wird **mit `--confirm TOKEN` wiederholt**. Das Token muss dasselbe, unabgelaufen und für dieselben Argumente sein, sonst ist die Antwort `CONFIRM_INVALID`. Der Assistent darf das Token erst nach dem Ja der Person weitergeben (wie der Chat fragt, steht in [[assistant]]).
4. Es **ausführen**.
5. Es **prüfen**: Hat die Fähigkeit eine `postcondition`, ruft der Host eine *read*-Fähigkeit auf und vergleicht (`verify`, `matches`); nur eine `read`-Fähigkeit darf die Prüfung machen. Schlägt die Prüfung fehl, wird die Antwort `NOT_VERIFIED`. Konnte die Prüfung nicht einmal laufen, wird die Aktion als erledigt, aber „nicht bestätigt“ gemeldet, und der Hinweis sagt, sie *nicht zu wiederholen* (eine Mail, die wahrscheinlich gesendet wurde, darf nie zweimal gesendet werden).
6. Es **protokollieren**, im Audit-Protokoll der Person `~/.local/share/falken/audit.jsonl` (`audit`). Geheime Argumente werden durch `[secret]` ersetzt, und der freie Text der Fähigkeit (der mit `contentMediaType` markierte Parameter) behält nur seine ersten 60 Zeichen und seine Länge (`redact`, `LOG_TEXT`). Eine Anfrage, die auf ein Ja wartet, und ein abgelehntes Token werden ebenfalls protokolliert.
7. Eine Ansicht **zeigen**, wenn die Antwort eine hat (nächster Abschnitt).

Zwei Sonderfälle sind wissenswert. Eine als `risk_by_preview` markierte Fähigkeit (das „Taste drücken“ des Browsers) hat das Risiko, das ihre Vorschau meldet: Eine einfache Schaltfläche modifiziert, ein Formular, das Daten sendet, ist `send`, eine Zahlung ist `spend`; die Vorschau wird bei jedem Aufruf ohne Token zuerst gefragt und darf das Risiko erhöhen, aber nie senken. Und jeder Aufruf, der den Browser über das `call` des Hosts erreicht (auch einer, den eine andere Anwendung innerhalb ihres eigenen Aufrufs macht, wie Nachrichten, um einen Artikel zu öffnen), fügt einer Datei der Sitzung ein Byte hinzu (`note_browser_reached`). Der Chat vergleicht ihre Größe vor und nach einem Aufruf, sodass er weiß, wann ein Ergebnis den Text einer Webseite tragen kann.

Es gibt noch einen Eingang, für Programme von OSYR und nie für den Assistenten: `request_meta` von `_call` (das Argument `meta` von {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}). Ein anderer OSYR-Befehl im selben Prozess kann dem `_meta` des echten Aufrufs Schlüssel hinzufügen; sie reisen über die Standardeingabe der Anwendung, werden nicht ins Audit-Protokoll geschrieben, und die Anwendung liest sie als `app.meta`. Der Klingelmodus nutzt das, damit Mail einer Anrufeinladung `X-OSYR-Ring`-Header hinzufügt ([[calls#ring-mode]]): Die Mail-Anwendung akzeptiert sie nur aus `_meta`, nur in der strengen Form und nur für eine Mail mit einem Empfänger.

:::why
Das Token wird als Hash gespeichert, weil `pending.json` im Ordner der Person liegt, den ein Programm des Assistenten möglicherweise lesen kann. Was auf der Festplatte steht, ist nutzlos, um einen Aufruf zu wiederholen; das echte Token reist nur zu dem, der die Person fragt.
:::

## Ansichten: was die Person anschaut {#views}

Eine read-Fähigkeit kann mit einer **Ansicht** (*view*) antworten: einem Dokument oder einer Liste für die Augen der Person. Die Anwendung zeichnet nichts. Der Host schreibt eine kleine Anfragedatei in den Ordner der Sitzung (`view-<app>.json`: welche Fähigkeit und Argumente), öffnet mit {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#open_view}} ein Fenster, und das Fenster ({{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}}) ruft diese Fähigkeit alle 0,3 Sekunden erneut auf (`POLL`), sodass es die Arbeit immer so zeigt, wie sie jetzt ist. Das Fenster ist OSYRs Terminal `foot`, das `falken.view` ausführt; es zeichnet nur mit dem eigenen Fett, Gedimmt, Kursiv und Invertiert des Terminals und zeigt Bilder als Sixel (ein Terminal-Bildformat), wenn es kann. Eine laufende Ansicht hält eine Sperre (`view_alive`), sodass keine veraltete Prozessnummer falsch sein kann. Der Assistent bekommt nur die kurzen `data` der Antwort, nicht die Ansicht.

`osyr <app> hide` schließt das Fenster. Ein Fenster, das abstürzt, hinterlässt seinen Traceback in `~/.local/state/falken/views.err` (`error_file`); über 64 KB (`ERR_MAX`) wird die Datei nach `views.err.old` beiseitegelegt und eine neue begonnen.

## Rückgängigmachen {#undo}

Jede erfolgreiche Antwort kann ein `undo` tragen: den Aufruf, der die Aktion zurücknimmt. Der Host behält ihn im Protokolleintrag. {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#undo}} findet die letzte Aktion, die gut ging, ein `undo` hat und noch nicht rückgängig gemacht wurde (`last_undoable`), und führt diesen Aufruf **durch dieselbe Tür wie jeden Aufruf** aus: Ist das Rückgängigmachen selbst ein Löschen, wird die Person gefragt. Noch einmal gefragt, nimmt es die davor zurück. Kommt der Aufruf aus dem Chat, hält `OSYR_CHAT_SESSION` die Gespräche auseinander: „mach das rückgängig“ in einem Chat macht nie die Änderung eines anderen Chats rückgängig. Von einem Terminal gibt es keine Sitzung, und das Rückgängigmachen nimmt die letzte Änderung.

## Von Fähigkeiten zu `osyr`-Befehlen {#commands}

Der Assistent und die Person benutzen Anwendungen als gewöhnliche `osyr`-Befehle: `osyr notes add ...`, `osyr agenda list`. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py}} erledigt das. Die Befehle stehen **nicht** im Parser von [[osyr-cli]]; der Dispatcher in `cli.py` sieht, dass das erste Wort eine installierte Anwendung ist (`names()`), und ruft {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}} auf.

Nichts in `falkencli.py` kennt eine Anwendung. Aus dem Schema jeder Fähigkeit baut es:

- die **Usage-Zeile** (`usage`): erforderliche Argumente der Reihe nach, optionale als `--name Wert`;
- den Text, den das Modell liest (`command_lines`), mit den eigenen `instructions` der Anwendung;
- zwei Befehle, die jede Anwendung vom Host bekommt: `undo` und (wenn sie eine Ansicht hat) `hide`.

Ein freier Text (der Parameter, dessen Schema `contentMediaType` hat) kommt zuletzt, in Anführungszeichen, oder getrennt in `--text` bei langem Text mit Anführungszeichen oder Zeilen. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#parse}} liest, was ein kleines Modell locker schreibt: Eine Wortgruppe in Anführungszeichen ist ein Argument, Wörter ohne Anführungszeichen verbinden sich zu einem, eine Zahl geht dorthin, wo eine Zahl gewollt ist, eine Liste wird als JSON oder als ein Wort akzeptiert. Lassen sich die Wörter auf **zwei** Arten lesen, lehnt es ab und sagt, wie man sie schreiben soll (`readings`); es rät nie.

Drei Befehle sind allein für die Person: `osyr mail account` (es fragt ein Passwort ohne Echo und lehnt mit `USER_ONLY` ab, wenn es kein Terminal gibt oder `--json` benutzt wird) und `history_clear` und `history_pause` des Browsers (`PERSON_ONLY`). Der Assistent darf nie im Chat nach dem Mail-Passwort fragen.

`osyr mail account` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/mail/mail_account.py}}) stellt seine Fragen in der Sprache der Person, in allen sieben (`T`); der Ja-Buchstabe ist der örtliche (`s`, `o`, `j`, `y`), und `y` gilt immer. Die eigenen Fehlermeldungen des Mailservers bleiben englisch. In Dokumente beginnt `documents.new` aus einer Notiz das Dokument mit der Titelzeile der Notiz, wenn sie eine hat (`'# '`), und listet die nummerierten Teile in der Antwort auf (`part_numbers`, bis zu 40 Teile), damit eine spätere Änderung den richtigen Teil nennt. Behält ein neu geschriebener Teil eines Dokuments oder einer Notiz höchstens ein Viertel der Wörter des alten Teils (`lost_words`), fügt die Antwort einen einzigen Hinweis zum Rückgängigmachen hinzu. Der Rat von Tabellen, nur einige Zeilen zu addieren (es gibt kein `SUMIF`): eine Spalte mit `IF(...)` und eine `SUM` darüber.

Kleine Antworten wurden klarer: Die Mailliste sagt „, none unread“, wenn nichts ungelesen ist; das Rückgängigmachen in Tabellen nennt die Fehlerzellen des wiederhergestellten Blatts (höchstens 10, dann „and N more“); und der Kalender liest einen einzelnen Monat („Dezember“, „Dezember 2026“) als Ende einer Wiederholung am letzten Tag dieses Monats (`month_end`).

`find_event` des Kalenders (`agenda_app.py`) handelt nur an einem Termin, wenn **alle** Wörter der Anfrage in seinem Titel stehen; Tages- und Zeitwörter („das Abendessen mit Ana am Freitag“) sind keine Titelwörter, und ein so genannter Tag wird als Tag gelesen. Passen nur einige Wörter, wird nichts geändert oder gelöscht: Die Antwort ist `NOT_FOUND` mit den nächsten Terminen in `next`. `find` der Mail hört nach den neuesten `MAX_FIND_SCAN` (3.000) Mails eines Ordners auf und sagt es, mit den Ordnernamen, ohne „ein anderes Datum“ vorzuschlagen; die Mailliste sagt, wie viele Mails des ganzen Ordners ungelesen sind, wenn das von den aufgelisteten abweicht (so kann „, none unread“ keine ältere ungelesene Mail mehr verbergen).

Wie diese Fähigkeiten in einer Chat-Runde zu den Werkzeugen des Assistenten werden, steht in [[assistant]]; was das Ja/Nein des Fensters tut, steht dort auch. Dieses Kapitel hört bei der Antwort des Hosts auf.

## Der Browser {#browser}

Der Browser ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) ist die heikelste Anwendung. Die Engine ist `cog` (WPE WebKit), ohne Automatisierung gestartet, damit Seiten nicht gesagt wird, dass er ferngesteuert wird. Jeder Tab ist ein Fenster auf Arbeitsbereich 2. Der Assistent liest und handelt über eine **Web-Erweiterung**, die in jeder Seite läuft, Paket {{dir:package/falken-browser-ext/}} (C-Code; `policy.c` wird getrennt von `test_policy.c` getestet). Die Regeln im Code:

- Der Prozess der Seite verbindet sich mit einem Socket im Ordner der Sitzung, und die Verbindung ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}}) kennt jede Seite über das eigene Wort des Kernels für ihren Prozess (`SO_PEERCRED`), an ihren Tab gebunden, sodass eine Seite nur für sich selbst sprechen kann.
- Die Erweiterung **lehnt** Passwort-, Einmalcode- und Kartenfelder **ab** (`falken_sensitive`, `falken_card` in `policy.h`): Sie gibt ihre Werte nie zurück, und das Ausfüllen wird abgelehnt. Die Person tippt sie im Fenster, oder der Passwort-Tresor füllt sie ([[everyday-tools]]) nach dem Schlüssel der Person, auf dem genauen Origin, nur im Hauptframe.
- Das Öffnen einer Adresse benutzt die Vorschau der Fähigkeit (`falken/address`), sodass das System nach einer Adresse fragen kann, die die Person nicht getippt hat, bevor etwas hinausgeht.
- Das Schreiben in ein Feld zählt als `send` (das Skript der Seite liest es sofort), außer es sind Worte, die die Person in diesem Gespräch getippt hat.
- Ein Download geht nach `~/Downloads` mit Regeln in `browser_download.py`: nur http(s), eine Größenobergrenze, ein neuer Name, nie eine ausführbare Datei.
- cog ist gepatcht (`package/falken-browser-ext/cog/`, der Reihe nach von `external.mk` angewendet): `0001` lässt den Seitenprozess in der Sandbox den Ordner des Links lesen; `0002` und `0003` geben dem Fenster Titel und Adresse und machen die Popups einer Seite zu eigenen Views; `0005` schreibt die kleine Datei, die die Tab-Leiste liest, und fügt die Tab-Tasten hinzu ([[falken-apps#tabbar]]); `0006` fügt Strg+T hinzu, das Adressmenü für einen neuen Tab; `0007` markiert einen Tab, der ein Ja zu einem Zertifikat hält, damit er nicht schlafen gelegt wird; `0008` bis `0010` sind das Grundlegende ([[falken-apps#basics]]); `0004` fügt `--client-certificate-helper` hinzu. Verlangt eine Seite ein TLS-Client-Zertifikat, sendet WebKit `authenticate` im eigenen Prozess von cog (der Prozess der Seite ist nicht beteiligt); der Patch fragt über einen Emissions-Hook, der jede View und jedes Popup abdeckt, den Helfer, den der Browser ihm gibt (den des Passwort-Tresors, [[everyday-tools]]), jeweils eine Anfrage nach der anderen, und gibt WebKit das Zertifikat, das dieser antwortet, oder keines (der Handshake geht ohne eines weiter). Ein Ja wird für diesen Host und Port gemerkt, solange der Tresor entsperrt bleibt; ein Nein oder alles andere zehn Minuten; höchstens fünf Fenster pro Tab, gleich welcher Host oder Port. Ungepatchtes cog bricht ein solches Laden ab.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) ist die Taste Super+O: ein kleines Menü, in dem die Person eine Adresse oder Worte tippt und dann `osyr browser open` ausführt, derselbe Einstiegspunkt wie beim Assistenten. Mit seiner einzigen Option, `--new-tab` (Super+T, Strg+T in einem Browserfenster, das „+“ der Tab-Leiste), kommt das Menü leer, ohne etwas von irgendeinem Fenster, und was getippt wird, öffnet sich in einem neuen Tab (`osyr browser open --new-tab`).

**Wo die Person ist.** Das Fenster hat keine eigene Leiste: Die Wayland-Plattform von cog behält den Titel „Cog“ für immer, deshalb setzt ein zweiter Patch für cog ({{file:package/falken-browser-ext/cog/0002-window-title-and-address.patch}}, wie der erste von `external.mk` angewendet) den Titel jedes Fensters `falken-browser.*` aus der View selbst: `<Seite> | <Titel der Seite>`. Die Seite ist der Host der eigenen Adresse der Engine, immer zuerst (ein langer wird links gekürzt, damit sein Ende bleibt), mit „(not secure)“ dahinter bei einfachem http; der Titel der Seite wird normalisiert und auf Buchstaben, Ziffern und einfache Satzzeichen reduziert, dann auf 60 Zeichen gekürzt, damit eine Seite weder die Seite noch das Trennzeichen nachahmen kann. Eine View ohne Webadresse sagt „(no site)“. Die eigene Tab-Leiste des Browsers ([[falken-apps#tabbar]]) zeigt diesen Titel für jeden Tab, und sway zeichnet die Titelleiste; nur eine Seite im DOM-Vollbild blendet sie aus. Zurück, vorwärts und neu laden sind die eigenen Tasten von cog (Alt+Links, Alt+Rechts, F5). Der Patch fügt Strg+L hinzu, das `osyr-web-prompt` startet, mit der Kennung des Fensters und der Adresse der Engine in seiner Umgebung: Die Beschriftung des Prompts ist die Seite („(not secure)“ nach http), die ganze Adresse ist der erste Eintrag des Menüs auf seiner Standardeingabe (nie in einer Befehlszeile), und was getippt wird, öffnet sich im Tab dieses Fensters. Der Titelcode wird von `tests/browser_cases.py` getrennt kompiliert (`tests/data/cog_title_test.c`).

**Fenster, die eine Seite öffnet.** cog lud jedes neue Fenster, das eine Seite verlangte, in der eigenen View der Seite, was Anmelde-Popups kaputt macht: Die letzte Seite von Google schickt ihre Antwort an `window.opener`, und es gab keinen. Ein dritter Patch ({{file:package/falken-browser-ext/cog/0003-page-opened-windows-as-related-views.patch}}) beantwortet das Signal `create` von WebKit in der Wayland-Plattform von cog: Ein Fenster, das das Skript einer Seite öffnet, wird zu einer eigenen View, gemacht mit `related-view` (Sitzung, Einstellungen, Inhaltsfilter und Richtlinien des Öffners), oben im selben Fenster gezeigt, denn ein Popup muss im Prozess seines Öffners leben, und jeder Tab ist ein cog mit einem Fenster. Jede View hat ihren eigenen Exportable; die Frames einer View, die nicht gezeigt wird, werden sofort zurückgegeben, und ein Exportable wird erst freigegeben, wenn WebKit und der Compositor beide damit fertig sind. `window.close()`, Strg+W oder das Schließen des Fensters zeigt wieder den Öffner. Kein Fenster öffnet sich ohne Klick oder Taste der Person, höchstens 3 pro Tab, ein Popup verweigert jede Berechtigung, und ein Link mit `target=_blank` lädt weiterhin an Ort und Stelle (ein Formular mit `target=_blank` öffnet ein Popup, sodass sein POST ankommt). Eine neue View bleibt versteckt, bis sie zum Zeigen bereit ist; eine, die in 5 Sekunden nicht bereit ist, wird geschlossen. Den Views wird gesagt, wenn sie versteckt sind, sodass `document.visibilityState` stimmt und das `hello` des Lesers `shown` sagt: `browser_app.pages()` setzt die Seite, die die Engine zeigt, an die erste Stelle, und der Assistent handelt auf dem Popup, solange es oben ist. Titel, Tasten, zurück, vorwärts und neu laden folgen der gezeigten View; eine über die Fernsteuerung von cog geöffnete Adresse schließt zuerst die Popups. Eine View, die gezeigt wird, bekommt einen einfachen Puffer, bis sie zeichnet; ein Tab, dessen eigene Seite sich selbst schließt, schließt seine Popups und endet. `tests/browser_cases.py` liest den Patch; die vm-Prüfung `browser-popup` führt ein Popup aus, das mit seinem Öffner spricht.

### Markieren, die Zwischenablage, Dateien senden {#basics}

Drei Patches lassen cog tun, was jeder Browser tut.
`0008` ({{file:package/falken-browser-ext/cog/0008-pointer-buttons-and-modifiers.patch}}) schreibt die gedrückten Tasten der Maus und die Modifikatoren der Tastatur in jedes Zeigerereignis (das
Original verglich die Taste mit falschen Zahlen, daher markierte Ziehen nie Text) und nimmt die Position des Zeigers
aus seinem Eintrittsereignis. `0009` ({{file:package/falken-browser-ext/cog/0009-desktop-clipboard.patch}}) verbindet die Seite mit der Zwischenablage des Desktops (Waylands
`wl_data_device`): WebKits eigene Zwischenablage ist eine Tabelle im Prozess von cog und bleibt leer. Auf das Strg+V
der Person liest cog die Zwischenablage des Desktops und schickt sie der Web-Erweiterung als Benutzernachricht; die
Erweiterung (`on_user_message` in `extension.c`) gibt dem Element mit dem Fokus ein `paste`-Ereignis mit dem Text oder
einem PNG-Bild als Datei. Nach der Kopiertaste der Person oder einem Klick wird, was die Seite binnen einer Sekunde in
die Tabelle schreibt, zur Zwischenablage des Desktops. Ein Skript der Seite allein liest sie nie. WPE WebKit führt
Strg+C und Strg+A nur in Feldern aus; nach diesen Tasten sagt die Erweiterung daher, ob cog das Kopieren oder Alles
markieren der Engine selbst ausführen soll. `0010` ({{file:package/falken-browser-ext/cog/0010-file-chooser.patch}}) beantwortet die Datei-Schaltfläche einer Seite mit
`osyr-file-pick` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-file-pick}}), einem Menü im Aussehen der Person. Es listet den persönlichen Ordner und die USB-Datenträger,
nie versteckte Namen oder die Orte, die `zones.hidden()` nennt, und zeigt den vollen Pfad jeder Datei, bevor sie
geht. Es gibt die gewählten Pfade aus, und cog gibt der Seite nur gewöhnliche Dateien. Das Protokoll der Engine sagt
in festen Worten, was geschah, nie Inhalte oder Namen. Die isolierte Welt der Erweiterung ist in jedem Frame, also geht
Eingefügtes in den Frame mit dem Fokus, gleich von welcher Site; eine gehaltene Taste fügt einmal ein. Ein
angekreuztes Kästchen, eine getroffene Wahl oder eine übergebene Datei markieren den Tab als „typed“, so wird er nicht
schlafen gelegt ([[falken-apps#tabbar]]).

## Die eigene Tab-Leiste des Browsers {#tabbar}

Das Tabbed-Layout von sway konnte nur Fenstertitel zeigen und ein Anmelde-Popup nicht von einer Seite unterscheiden. Deshalb hat der Browser eine eigene Tab-Leiste. Der Entwurf und die Gründe stehen in `docs/BROWSER-PLAN.md`, Abschnitt 14. Sie hat vier Teile.

**Die Fenster.** Arbeitsbereich 2 zeigt ein Browserfenster, den Tab, der gerade zu sehen ist. Die anderen Tabs warten im *Scratchpad* von sway (einem verborgenen Regal für schwebende Fenster). `show_command` in {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_command}} baut den einen sway-Befehl, der einen Tab zeigt und den davor verbirgt; die Leiste baut denselben Befehl aus demselben Baum, und ein Test vergleicht beide. Sway hat keine Regel mehr für Fenster `falken-browser.*`, weil jedes Programm seinem Fenster diese Anwendungskennung geben kann. Ein Fenster zählt nur dann als Tab `t<N>`, wenn die Prozess-ID, die sway vom Wayland-Socket nimmt, die der Engine ist, die die Anwendung für diesen Tab gestartet hat, und die Anwendung selbst verschiebt das Fenster ihrer Engine auf Arbeitsbereich 2.

**Die Leiste** ({{dir:package/falken-tabbar/}}, in C, gebaut von {{file:package/falken-tabbar/falken-tabbar.mk}}) ist eine Wayland-*Layer-Shell*-Fläche: ein Streifen, den der Compositor oben am Bildschirm freihält, auf der untersten Ebene, damit das Fenster des Tresors darüber bleibt, und ohne Tastaturfokus. Sie wird mit cairo und pango auf der Ausgabe von Arbeitsbereich 2 gezeichnet, nur solange dieser Arbeitsbereich einen Browser-Tab zeigt. Zeile 1 hat einen Tab pro Fenster, in der Reihenfolge, in der sie geöffnet wurden: eine farbige Kachel mit dem ersten Buchstaben der Site (oder ihrem Symbol), die Site fett und den Titel der Seite kursiv. Wörter wie „Popup“, „not secure“ und „not loaded“ zeichnet die Leiste auf farbigen Schildern; eine Seite kann sie nicht zeichnen. Zeile 2 ist optional und zeigt die Adresse der Seite, die zu sehen ist. Ein Linksklick zeigt einen Tab, die mittlere Taste schließt ihn und die rechte heftet ihn an (600 ms gehalten, legt sie den Tab schlafen). Nach den Tabs zeichnet die Leiste einen „+“-Knopf (zwei Linien, kein Buchstabe) in einem Platz, den das Layout für ihn freihält, sodass kein Tab ihn verdecken oder verschieben kann; ein Linksklick startet `osyr-web-prompt --new-tab`. `sway.c` liest den Baum von sway, `strip.c` ordnet die Tabs, `text.c` kürzt und säubert jeden Text. Ihre Wörter kommen aus zwei Quellen: dem Fenstertitel (Patch `0002`) und einer kleinen Datei, die das gepatchte cog für den sichtbaren Tab schreibt, `$XDG_RUNTIME_DIR/falken/browser-bar/t<N>` (Patch `0005`: die pid der Engine, ob die View eine Seite oder ein Popup ist, und die Adresse, die sie bestätigt hat). Die Leiste liest beides als Bytes eines Fremden: nur druckbares ASCII, Größengrenzen, eine Query auf `?…` gekürzt, und Buchstaben, die wie eine Klammer oder ein Strich aussehen, entfernt (eine Liste, `lookalike.h`, die der Titelcode mitbenutzt). Sie öffnet oder führt nie aus, was sie liest. `/usr/lib/osyr/osyr-tabbar` startet sie aus der sway-Konfiguration im Look der Person und hält sie am Laufen; ihre Fehler gehen nach `browser-bar.err` im Zustandsordner von Falken. Der Problembericht zählt seine Zeilen (`ERR_FILES` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}}) und kopiert die, die genau die Form der festen Meldungen der Leiste haben (`bar_steps`: eine Zeit, ein fester Satz, Tab- und Exit-Nummern; kein Aufruf der Leiste protokolliert eine Adresse oder einen Titel); andere Zeilen der Datei, etwa ein Traceback eines von der Leiste gestarteten Programms, werden nur gezählt.

**Die Tasten.** `falken-tabbar --send WORT` (`left`, `right`, `next`, `prev`, `address`, `pin`, `1` bis `9`) funktioniert mit und ohne laufende Leiste. Die sway-Konfiguration ([[desktop]]) bindet Super+Links und Super+Rechts daran (mit einfachem Fokus als Rückfall), Super+Umschalt+O zeigt oder verbirgt Zeile 2 und Super+Umschalt+P heftet den sichtbaren Tab an. Im Browserfenster fügt Patch `0005` Strg+Tab, Strg+Umschalt+Tab, Strg+Bild auf, Strg+Bild ab und Alt+1 bis Alt+9 hinzu (die Neun ist der letzte Tab). Super+T, und Strg+T im Fenster (Patch `0006`, der Kennung und Adresse des Fensters aus der Umgebung des Menüs nimmt), öffnen das leere Menü für einen neuen Tab.

**Angeheftete Tabs, nicht geladene Tabs, Wiederherstellen.** Die Tabs der Person liegen in `strip.json` im Datenordner des Browsers (`~/.local/share/falken/browser/`, vor der Box und vor den Seiten verborgen). {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_strip.py}} liest und schreibt sie als Datei eines Fremden (Größengrenze, eine Datei der falschen Form wird als `strip.json.damaged-N` beiseitegelegt, jeder Platz wird für sich geprüft). Die angehefteten Tabs kommen zuerst und behalten die Adresse, die sie beim Anheften hatten. Zu Beginn einer Sitzung kommt jeder Platz **nicht geladen** zurück: erst die angehefteten, dann höchstens `RESTORE_MAX` (30) andere. Ein nicht geladener Tab hat keinen Prozess und braucht keinen Speicher, bis die Person ihn anklickt oder mit den Tasten zu ihm geht. Das Programm dafür ist {{file:board/osyr/rootfs-overlay/usr/bin/falken-tabs}} (`list`, `pin`, `unpin`, `load`, `drop`, `sync`); es gehört **allein der Person**. Es weigert sich zu laufen, wenn die Markierungen des Assistenten gesetzt sind (`USER_ONLY`), und der Shell-Wächter verweigert jede Zeile, die `falken-tabs`, `falken-tabbar`, `browser_strip` oder `browser_icon` nennt ([[guards]]). Tab-Liste, Werkzeuge und Antworten des Assistenten bleiben unverändert: Er sieht nur die offenen Tabs, und „der zweite Tab“ zählt sie in der Reihenfolge, in der sie geöffnet wurden. Der Streifen behält eine Query (eine wiederhergestellte Seite braucht sie), aber nie ein Fragment, behält nur die angehefteten Tabs, solange der Verlauf pausiert ist, und `history_clear` vergisst die anderen.

**Schlafende Tabs.** Ein Tab kostet 160 bis 600 MB, und der Laptop führt auch das Modell aus. Alle 5 Sekunden liest die Leiste die Speicherzahlen des Kernels selbst, `/proc/meminfo` und die Druckdatei `/proc/pressure/memory` (ohne root). {{file:package/falken-tabbar/src/mem.c}} entscheidet, ob der Speicher **knapp** ist: viel Warten auf Speicher, wenig verfügbarer Speicher bei wenig freiem Swap, oder fast voller Swap bei wenig Speicher. Er bleibt knapp, bis wieder alle „genug“-Zahlen gelten, sodass der Zustand an einer Grenze nicht hin und her springt. Solange er knapp ist, startet die Leiste `falken-tabs sleep --auto`, höchstens einmal alle 30 Sekunden und nie direkt nach einem Tab-Wechsel. Unter der Sperre der Anwendung wählt `falken-tabs` den offenen Tab, der am längsten nicht zu sehen war. Wann jeder Tab zuletzt zu sehen war, weiß es aus einer Datei, die die Leiste schreibt, `browser-bar/shown`. Es beendet die Engine dieses Tabs über die pid, die die Anwendung notiert und geprüft hat, nie über den Namen. Der Platz bleibt in der Leiste, als „asleep“ markiert, und wird er gewählt, lädt er neu. Manche Tabs werden nie gewählt:

- der sichtbare Tab und einer, der in den letzten 5 Minuten zu sehen war;
- der aktuelle Tab des Assistenten;
- ein Tab, dessen cog in seiner Datei `keep` schreibt (Patch `0005`): Ton läuft, seit dem letzten Laden gibt es nicht gesendete Arbeit (eine getippte Taste, oder ein angekreuztes Kästchen, eine Wahl oder eine übergebene Datei, die die Web-Erweiterung oder Patch `0010` cog meldet), ein Anmeldefenster ist offen, oder ein Ja zu einem Zertifikat wird gehalten (Patch `0007`).

Ein schlafender Tab verliert, was nur in seinem Prozess lebte: Sitzungs-Cookies, `sessionStorage`, die Scrollposition und eine Seite, die durch das Absenden eines Formulars erreicht wurde. Die Hilfe sagt es. Die Person kann einen Tab von Hand schlafen legen (rechte Taste gehalten), außer einem mit nicht gesendeter Arbeit oder offenem Anmeldefenster (eine Mitteilung sagt warum), und `falken-tabs sleep off|on|status` schaltet das Ganze aus oder ein. Weil die Liste des Assistenten die laufenden Engines sind, ist ein schlafender Tab für ihn kein Tab, und seine nächste nummerierte Aktion nach einem solchen Wechsel wird mit „The page changed“ abgelehnt. Jedes Schlafenlegen ist eine Zeile in `browser-bar.err`, nur mit Zahlen und festen Wörtern.

**Site-Symbole.** {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_icon.py}} holt `https://<site>/favicon.ico` für eine Site, die ein Tab bestätigt hat, nie die Leiste. Ein Arbeiter, den `falken-tabs sync` startet, holt ohne Cookie, nur von öffentlichen Adressen (der Name wird einmal aufgelöst und diese Adresse benutzt), mit Grenzen für Größe, Zeit und Weiterleitungen, und gar nichts, solange ein Proxy gesetzt oder der Verlauf pausiert ist. Das Bild wird in `bubblewrap` ohne Netz dekodiert (nur ICO, PNG, GIF, JPEG oder WebP) zu genau 4096 Bytes aus 32x32 Pixeln und im Datenordner zwischengespeichert (höchstens 500, nach einer Woche neu geholt). Die Leiste zeichnet nur eine Datei genau dieser Größe, und nur wenn der Ursprung, den sie zeichnet, der des Tabs ist.

**Eine Korrektur in der Anzeige.** {{dir:board/osyr/patches/wpebackend-fdo/}} enthält einen Patch für WPEBackend-fdo, die Bibliothek, die dem Webprozess der Engine seine Anzeige gibt; er wird von `external.mk` angewendet. Ohne ihn war ein Webprozess, der nach einer Navigation zu einer anderen Site wiederverwendet wurde, von der Anzeige abgeschnitten, und der Tab zeigte keine neue Seite.

**Wenn der Speicher ausgeht.** Webseiten werden zuerst beendet ([[login-and-session#memory]]).
`browser_app.start_engine` startet die Engine jedes Tabs mit 800, einem Wert, den die Prozesse von WebKit erben, und,
wenn der Benutzer-Manager der Person läuft, in einem eigenen Scope (`systemd-run --user --scope` in `osyr-web.slice`,
`OOMPolicy=kill`), sodass systemd-oomd oder der Kernel einen ganzen Tab beendet, nie einen halben. Die Leiste ruft
`falken-tabs sync` auch auf, wenn der angezeigte Tab wechselt, und `order_for_memory` setzt die nicht angezeigten Tabs
auf 900. Ein so beendeter Tab ist für den Streifen ein Absturz: Er bleibt, nicht geladen. War der Speicher knapp
(`memory_short`: Die Zahl der OOM-Beendigungen des Kernels ist gestiegen, oder der Speicherdruck ist hoch), sieht die
Person einen Hinweis, „A page was closed to free memory“, und das Protokoll der Leiste bekommt eine Zeile. Die Engine
des Diagramm-Editors startet ebenfalls mit 800.

`--expand-environment=no` verhindert, dass systemd-run `${NAME}` in der Adresse der Seite durch die Umgebung der Person ersetzt. Eine kleine Shell schreibt ein Byte in eine Pipe, sobald der Scope steht, sodass eine Engine, die sofort endet, nicht für eine Ablehnung gehalten wird; eine echte Ablehnung startet den Tab ohne Scope neu. Die Prozesse des Tabs werden aus dem `cgroup.procs` seines Scopes gelesen, und die, die sich nicht verschieben lassen, weil sie nicht der Person gehören (nicht dumpbar), werden im Log der Leiste gezählt.

Die Tests: `tests/browser_strip_cases.py`, `tests/memorder_cases.py`, `tests/browser_icon_cases.py`, `tests/tabbar_headless.py` (das sway des Images, headless, mit der Leiste), die C-Tests in {{dir:package/falken-tabbar/src/}} und die Prüfungen `[browser-bar]` und `[browser-tabs]` der Suite `vm` ([[tests-and-bench]]).

## Der Editor für Diagramme {#drawio}

Diagramme speichert jedes Diagramm als `.drawio`-Datei. Für „öffne es, damit ich es bearbeiten kann“ liefert OSYR den draw.io-Editor, offline: {{dir:package/drawio/}}. {{file:package/drawio/drawio.mk}} lädt die Web-Dateien des Releases herunter (mit Hash-Prüfung) und **löscht**, was nicht da sein darf: Servlets, entfernte Dienste (OneDrive, Plugins, PlantUML, Exportseiten), Vorlagen und alle Sprachen außer OSYRs sieben. `PreConfig.js` und `PostConfig.js` schalten jeden entfernten Dienst aus. Der Editor wird auf 127.0.0.1 vom Helfer der Anwendung Diagramme ausgeliefert, mit einer Content-Security-Policy, die ihn nichts anderes laden lässt.

Ein Diagramm aus einfachen Kästen, bei dem keine Art genannt wird, wird zu einem Infrastrukturdiagramm, wenn seine Kästen so heißen: `plain_infrastructure()` in `diagrams_app.py` verlangt mindestens drei verschiedene Infrastrukturtypen, einer davon ein Wort, das nichts anderes bedeutet (eine Firewall, ein Lastverteiler oder ein Kasten namens DMZ). Router, Switch oder Cloud allein zählen nicht, denn „Säge -> Router -> Schleifer" ist ein Flussdiagramm. Die Typwörter (`diagrams_kinds.py`) sind in den sieben Sprachen bekannt, im Singular und im Plural.

Wer ein PDF mit einem Formular liest oder findet (`pdf_is_form` in `documents_app.py`, das dieselbe Prüfung wie `osyr files` nutzt, mit einem einzigen 20-Sekunden-Budget für alle Prüfungen einer Anfrage), bekommt einen Hinweis: Es ist ein Formular mit auszufüllenden Feldern, also wird kein neues Dokument dafür geschrieben; der Weg sind `osyr pdf form fields` und `osyr pdf form fill`. Früher folgte ein Modell dem Hinweis zum Kopieren eines Dokuments, schrieb eine neue `.odt` und sagte, das Formular sei ausgefüllt.

## Die Kopie aktuell halten {#sync}

Falken wird in einem eigenen Repository entwickelt. {{file:scripts/falken-sync.sh}} kopiert die Bibliothek, den Host und die fünfzehn Anwendungen, die OSYR mitliefert, nach `usr/lib/falken`, lehnt einen Checkout mit nicht committeten Änderungen ab und schreibt `VERSION` (Commit und Datum). Das Skript sagt, beides zusammen zu committen. So benutzen die Tests, der Benchmark und das Datei-für-Datei-Update alle diesen Baum, wie er ist, keinen Download.

## Wie es geprüft wird, wenn etwas schiefgeht {#diag}

Wenn eine Person einen Problembericht sendet ([[diagnostics]]), sagt {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/appsdiag.py}}, wie die Anwendungen arbeiten, **ohne je zu sagen, was sie enthalten**. Es hat zwei Hälften:

- `record` schreibt für jeden Aufruf des Assistenten eine Zeile in `~/.local/state/osyr/apps.log`: Zeit, Anwendung, Fähigkeit, Ergebniscode, Sekunden und, wenn die Anwendung abstürzte, die Dateinamen, Zeilen und die Art des Fehlers. Nie die Argumente, den Text oder die Fehlermeldung, die einen Titel oder einen Dateinamen enthalten können.
- `collect` (über {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diag-apps}} ausgeführt) schreibt den Abschnitt `apps/` des Berichts: für jede installierte Anwendung, ob sie startet und wie viele Fähigkeiten sie hat; Zählwerte (Notizen, Termine, Lieder, Fotos ...); und einige Ja/Nein-Prüfungen (ein Mail-Konto eingerichtet, LibreOffice vorhanden). Nie einen Namen, Titel, eine Adresse oder eine Mail. Das eigene Protokoll des Hosts enthält die Worte der Person, also werden nur seine festen Felder gelesen.

## Was das nicht tut {#limits}

- Die Bestätigung des Hosts schützt davor, dass der *Assistent* von sich aus handelt. Ein eigener Befehl einer Person in einem Terminal geht durch denselben Host und bekommt dieselbe Antwort `CONFIRM_REQUIRED`, aber `falkencli.py` stellt dort keine Ja/Nein-Frage: Die Klartextantwort zeigt, was geschehen würde, und das Token steht nur im Feld `confirm` der `--json`-Antwort.
- Eine Anwendung ist vertrauenswürdiger Code des Images. Der Host sperrt sie nicht in eine Sandbox; die Regel ist, dass sie tut, was sie deklariert.
- Das Risiko wird von jeder Anwendung deklariert; der Host glaubt es (außer bei `risk_by_preview`, wo die Vorschau entscheidet).
