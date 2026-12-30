---
id: falken-apps
title: Die Falken-Anwendungen
short: Falken-Apps
summary: Notizen, Kalender, Mail, der Browser und der Rest: wie eine Anwendung Fähigkeiten deklariert, wie daraus Befehle und Werkzeuge werden, wer gefragt wird, Ansichten und Rückgängigmachen.
commit: c938481d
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

- `risk`: eines von `read`, `create`, `modify`, `delete`, `send`, `spend`, `grant` (eine Berechtigung geben, genehmigen), `stop` (anhalten, neu starten, zurücksetzen) (`RISKS` in `falken/__init__.py`);
- `params` und `required`: die Argumente, als JSON-Schema;
- `postcondition`: wie man hinterher prüft, dass es funktioniert hat;
- `preview`: eine Funktion, die sagt, was sie tun *würde*, ohne es zu tun;
- `undo`, `view`, `confirm`, `listed`, `network`, `secrets` und einiges mehr.

Daraus werden die Standard-Hinweise des MCP-Werkzeugs (`readOnlyHint`, `destructiveHint`; die Tabelle `ANNOTATIONS`) und Falkens eigene Felder in `_meta` (Schlüssel wie `falken/risk`, in `falken/__init__.py` `META_RISK` ... genannt). Die Anwendung fragt die Person nie etwas und schreibt nie das Protokoll: Die Datei sagt das in ihrem Kopf. Gibt der Host `falken/dry_run` mit, antwortet die Anwendung nur mit ihrer Vorschau.

Ein Blick in {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/notes/notes_app.py}} zeigt das Muster: `list` und `find` sind `read`; eine Notiz hinzuzufügen ist `create`; einen Teil zu ändern ist `modify`; eine Notiz in den Papierkorb zu verschieben ist `delete`. Nichts wird zerstört: Jede Änderung behält die Version davor in `~/Notes/.versions`, und das Löschen verschiebt die Notiz nach `~/Notes/.trash`. Die Notizen selbst sind einfache Markdown-Dateien in `~/Notes`, die jedes andere Programm lesen kann; die anderen Anwendungen speichern ihre Daten genauso, in gewöhnlichen Formaten (ein `.ics`-Kalender, ein `.vcf`-Adressbuch, `.odt`, `.ods`, `.odp`, `.drawio`, Maildir).

## Was der Host bei jedem Aufruf tut {#host}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#call}} und das innere `_call` tun der Reihe nach Folgendes:

1. **Starten** der Anwendung und Lesen ihrer Fähigkeiten.
2. **Das Risiko ansehen.** Nur `read`, `create` und `modify` laufen ohne Rückfrage (`UNASKED_RISKS`). Bei jedem anderen wird der Benutzer zuerst gefragt (`delete`, `send`, `spend`, `grant`, `stop`, eine Fähigkeit, die gar kein Risiko deklariert, `unknown`, oder ein Risiko, das dieser Host nicht kennt), und ebenso, wenn die Fähigkeit `falken/confirm` trägt. Noch läuft nichts. Der Host fragt die Anwendung nach ihrer **Vorschau**, erzeugt ein zufälliges **Token** für einmalige Verwendung, speichert *nur einen Hash davon* (`_key`) in `pending.json` im Zustandsordner und antwortet `CONFIRM_REQUIRED` mit dem Token. Das Token gilt `TOKEN_TTL` (300 s).
3. Der Aufruf wird **mit `--confirm TOKEN` wiederholt**. Das Token muss dasselbe, unabgelaufen und für dieselben Argumente sein, sonst ist die Antwort `CONFIRM_INVALID`. Der Assistent darf das Token erst nach dem Ja der Person weitergeben (wie der Chat fragt, steht in [[assistant]]).
4. Es **ausführen**.
5. Es **prüfen**: Hat die Fähigkeit eine `postcondition`, ruft der Host eine *read*-Fähigkeit auf und vergleicht (`verify`, `matches`); nur eine `read`-Fähigkeit darf die Prüfung machen. Schlägt die Prüfung fehl, wird die Antwort `NOT_VERIFIED`. Konnte die Prüfung nicht einmal laufen, wird die Aktion als erledigt, aber „nicht bestätigt“ gemeldet, und der Hinweis sagt, sie *nicht zu wiederholen* (eine Mail, die wahrscheinlich gesendet wurde, darf nie zweimal gesendet werden).
6. Es **protokollieren**, im Audit-Protokoll der Person `~/.local/share/falken/audit.jsonl` (`audit`). Geheime Argumente werden durch `[secret]` ersetzt, und der freie Text der Fähigkeit (der mit `contentMediaType` markierte Parameter) behält nur seine ersten 60 Zeichen und seine Länge (`redact`, `LOG_TEXT`). Eine Anfrage, die auf ein Ja wartet, und ein abgelehntes Token werden ebenfalls protokolliert.
7. Eine Ansicht **zeigen**, wenn die Antwort eine hat (nächster Abschnitt).

Zwei Sonderfälle sind wissenswert. Eine als `risk_by_preview` markierte Fähigkeit (das „Taste drücken“ des Browsers) hat das Risiko, das ihre Vorschau meldet (was der Browser meldet, steht in [[falken-apps#browser-asks]]); die Vorschau wird bei jedem Aufruf ohne Token zuerst gefragt und darf das Risiko erhöhen, aber nie senken. Und jeder Aufruf, der den Browser über das `call` des Hosts erreicht (auch einer, den eine andere Anwendung innerhalb ihres eigenen Aufrufs macht, wie Nachrichten, um einen Artikel zu öffnen), fügt einer Datei der Sitzung ein Byte hinzu (`note_browser_reached`). Der Chat vergleicht ihre Größe vor und nach einem Aufruf, sodass er weiß, wann ein Ergebnis den Text einer Webseite tragen kann.

Es gibt noch einen Eingang, für Programme von OSYR und nie für den Assistenten: `request_meta` von `_call` (das Argument `meta` von {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/falkencli.py#run}}). Ein anderer OSYR-Befehl im selben Prozess kann dem `_meta` des echten Aufrufs Schlüssel hinzufügen; sie reisen über die Standardeingabe der Anwendung, werden nicht ins Audit-Protokoll geschrieben, und die Anwendung liest sie als `app.meta`. Der Klingelmodus nutzt das, damit Mail einer Anrufeinladung `X-OSYR-Ring`-Header hinzufügt ([[calls#ring-mode]]): Die Mail-Anwendung akzeptiert sie nur aus `_meta`, nur in der strengen Form und nur für eine Mail mit einem Empfänger.

:::why
Das Token wird als Hash gespeichert, weil `pending.json` im Ordner der Person liegt, den ein Programm des Assistenten möglicherweise lesen kann. Was auf der Festplatte steht, ist nutzlos, um einen Aufruf zu wiederholen; das echte Token reist nur zu dem, der die Person fragt.
:::

## Ansichten: was die Person anschaut {#views}

Eine read-Fähigkeit kann mit einer **Ansicht** (*view*) antworten: einem Dokument oder einer Liste für die Augen der Person. Die Anwendung zeichnet nichts. Der Host schreibt eine kleine Anfragedatei in den Ordner der Sitzung (`view-<app>.json`: welche Fähigkeit und Argumente), öffnet mit {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#open_view}} ein Fenster, und das Fenster ({{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/view.py}}) ruft diese Fähigkeit alle 0,3 Sekunden erneut auf (`POLL`), sodass es die Arbeit immer so zeigt, wie sie jetzt ist. Das Fenster ist OSYRs Terminal `foot`, das `falken.view` ausführt; es zeichnet nur mit dem eigenen Fett, Gedimmt, Kursiv und Invertiert des Terminals und zeigt Bilder als Sixel (ein Terminal-Bildformat), wenn es kann. Eine laufende Ansicht hält eine Sperre (`view_alive`), sodass keine veraltete Prozessnummer falsch sein kann. Der Assistent bekommt nur die kurzen `data` der Antwort, nicht die Ansicht.

Neu in v0.72.0: Die `data` des Aufrufs sagen auch, wo das Fenster der Ansicht ist. Nachdem eine Ansicht geöffnet wurde, ruft der Host {{file:board/osyr/rootfs-overlay/usr/lib/falken/falken/host.py#view_place}} auf, das `desks.where_view` von OSYR fragt ([[the-box#desktops]]) und `desktop`, `screen` und `desktop_shown` hinzufügt ([[glossary#place]]); ohne sway oder ohne OSYR fügt es nichts hinzu.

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

Die Browser-Anwendung ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/}}) ist die heikelste, denn sie arbeitet im eigenen Browser der Person, OSYR Browser, mit den Konten, bei denen die Person angemeldet ist. OSYR Browser ist die Fassung des Firefox-Codes, die OSYR selbst baut; wie er installiert, gestartet, platziert und geschlossen wird, steht in [[the-box#other-browser]]. Nichts startet ihn mit Automatisierung, also erfährt keine Website, dass er gesteuert wird. Das sind die Teile zwischen dem Assistenten und einer Seite:

| Teil | Wo | Aufgabe |
| --- | --- | --- |
| die Anwendung | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py}} | die Fähigkeiten (`open`, `read`, `follow`, `fill`, `press`, `tabs`...), was jede tun würde und wie riskant sie ist |
| der Link | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py}} | ein kleines Hintergrundprogramm zwischen der Anwendung und dem Browser; es bewahrt die Erlaubnisse der Person auf und prüft jede Anfrage ([[falken-apps#firefox]]) |
| der native Host | {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} | vom Browser selbst gestartet; reicht Nachrichten zwischen der Erweiterung und dem Link weiter |
| die Erweiterung | {{dir:package/falken-browser-ext/}} | liest und handelt in einer Seite, nur in dem Tab, den der Link nennt |

Die Regeln im Code:

- **In einer Seite wird nichts gelesen oder getan ohne das Ja der Person**, das nur für eine einzige Anfrage gilt ([[falken-apps#grants]]). Eine Adresse zu öffnen braucht dieses Ja nicht, das Gekommene zu lesen schon.
- Die Erweiterung **verweigert** Felder für Passwörter, Einmalcodes und Karten: Sie gibt deren Werte nie zurück, und das Ausfüllen wird abgelehnt (`SENSITIVE_FIELD`). `policy.js` entscheidet, welche Felder das sind. Es ist eine Übertragung von `policy.c`, das als Vorbild bleibt: Die Tests geben beiden dieselben Eingaben. Die Person tippt ein solches Feld im Fenster, oder der Passwort-Tresor füllt es aus ([[everyday-tools#passwords]]), nach der Taste der Person, auf genau dem Ursprung, nur im Hauptrahmen.
- Findet der Tresor kein Passwort für die genaue Seite, antwortet `browser.autofill` (`autofill` in `browser_app.py`) mit `NO_ENTRY_FOR_SITE`. Sagt der Tresor, dass Einträge für andere Adressen gespeichert sind (`near_count`), fügt der Hinweis an den Assistenten nur **wie viele** hinzu und dass die Person sie mit `osyr passwords list` in einem Terminal sehen kann; die Namen der Seiten bekommt der Assistent nicht.
- Das Öffnen einer Adresse benutzt die Vorschau der Fähigkeit (`falken/address`), sodass das System nach einer Adresse fragen kann, die die Person nicht getippt hat, bevor etwas hinausgeht.
- Das Schreiben in ein Feld zählt als `send` (das Skript der Seite liest es sofort), außer es sind Worte, die die Person in diesem Gespräch getippt hat.
- Ein Download geht nach `~/Downloads` mit Regeln in `browser_download.py`: nur http(s), eine Größenobergrenze, ein neuer Name, nie eine ausführbare Datei.
- Die eigenen Ordner der Anwendung legt `private_dir` an und prüft sie: Ein Ordner, der ein Link ist, wird abgelehnt, und nur sein Besitzer kommt hinein (Modus 0700). Auch jeder fehlende Ordner auf dem Weg bekommt diesen Modus ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#makedirs_private}}), denn Pythons `os.makedirs` gibt ihn nur dem letzten.

`osyr-web-prompt` ({{file:board/osyr/rootfs-overlay/usr/bin/osyr-web-prompt}}) ist die Taste Super+O: ein kleines Menü, in dem die Person eine Adresse oder Worte tippt und dann `osyr browser open` ausführt, derselbe Befehl wie beim Assistenten. Mit seiner einzigen Option, `--new-tab` (Super+T), hängt es `--new-tab` an diesen Befehl. Für die Person enden beide Tasten gleich: Ein laufender Browser bekommt die Adresse in einem neuen Tab ([[falken-apps#person-open]]).

### In einer Seite lesen und handeln {#basics}

`browser read` gibt den Text der Seite, bei 2.200 Zeichen abgeschnitten (`READ_MAX`; mit `more` das Dreifache), und bis zu 30 nummerierte Links, Schaltflächen und Felder (`ITEMS_MAX`). `follow`, `fill` und `press` nehmen diese Nummern. Die Nummer gehört zu einem Dokument eines Tabs: Hat die Person den Tab gewechselt oder ist die Seite eine andere, lautet die Antwort `NO_SUCH_ITEM` („noch einmal lesen“), und nichts wird angerührt.

- **`press`** sieht zuerst nach. Die Vorschau sagt, was die Schaltfläche tun würde, mit jedem Feld, das ein Formular senden würde, und bekommt von der Seite ein *Ticket*. Der echte Druck trägt dieses Ticket, und der Leser der Seite führt ihn nur aus, wenn das Element noch das ist, was die Vorschau zeigte. Ein Formular mit mehr als 30 Feldern (`FIELDS_SHOWN`) wird mit `TOO_MANY_FIELDS` abgelehnt: Die Person drückt selbst.
- **`follow`** öffnet die Adresse, die der Person gezeigt wurde. Hat sich der Link inzwischen geändert, lautet die Antwort `PAGE_CHANGED`.
- **`open`** überschreibt nie einen Tab, in dem der Assistent nicht handeln darf: Es legt einen neuen an. Ist die Seite geöffnet, darf aber noch nicht gelesen werden, sagt die Antwort das und trägt `grant`, und der Chat fragt dann die Person.
- **`back`, `forward`, `reload`** und die Tabwechsel sind Vorgänge des Browsers selbst, nie der Seite.
- **Lesezeichen und Verlauf.** Die Lesezeichen sind `~/Bookmarks.html`, ein Format, das andere Browser importieren. Der
  Verlauf, den die Werkzeuge durchsuchen, ist eine kleine eigene Datei (`history.tsv`) mit den Seiten, zu denen ein
  Befehl gewechselt ist und die er im selben Aufruf auch lesen durfte (`open`, `follow`, `back`, `forward`, `reload`).
  Eine Seite, die die Person selbst öffnet, oder eine später mit `browser read` gelesene kommt nicht hinein. Keine
  Suchwörter, und nichts, solange die Person ihn angehalten hat. Vor `browser history` wird immer gefragt.

### Ein Aufruf, ein Zeitlimit {#call-time}

Der Host gibt einer Anwendung 30 Sekunden, um eine Anfrage zu beantworten, und ein einziger Browser-Aufruf muss womöglich mehrmals warten: auf den Link, den Browser, eine Seite, ihren Leser. Deshalb werden die Wartezeiten, die nur nachsehen, 25 Sekunden nach Beginn des Aufrufs abgeschnitten (`CALL_WAIT`). Vor etwas, das eine Seite oder den Browser verändert, prüft `room` in {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#room}}, ob seine volle Wartezeit noch vor 28 Sekunden endet (`HARD_WAIT`). Wenn nicht, wird nichts getan, und die Antwort ist die, die diese Aktion ohnehin gibt, wenn sie ohne Wirkung scheitert, etwa `PAGE_NOT_ANSWERING`.

`PAGE_NOT_READY` bedeutet etwas anderes: Die Aktion wurde ausgeführt, und ihre Seite kommt noch, der nächste Schritt ist also `browser.read`. Und wenn Zeitmangel das Warten auf eine Seite verkürzt hat, wird eine unveränderte Seite nie als die neue ausgegeben.

### Wohin ein Öffnen geht {#routing}

{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#open_}} sieht nach, wer fragt und wonach.

| Wer öffnet, und was | Was geschieht |
| --- | --- |
| jeder, ohne Adresse oder nur mit einem Namen wie „Firefox“ oder „der Browser“ | OSYR Browser wird gezeigt, bei Bedarf gestartet ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#show_firefox}}) |
| die Person (Super+O, ein Link im Terminal, `osyr browser open`, die Schaltfläche einer View), eine Adresse | `--open` des Starters ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#person_open}}): Er startet den Browser mit der Adresse oder gibt sie dem laufenden |
| der Assistent, eine Adresse | über den Link; ein geschlossener Browser wird zuerst ohne Adresse gestartet ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_started}}), und ein wiederhergestellter Tab wird nie überschrieben |

Ein Browser, den OSYR nicht hat (Chrome, Chromium, Edge, Safari), ergibt `NOT_ON_OSYR`, und nichts wird gesucht. Mehr Wörter („firefox download“) sind eine Suche. Ein Befehl gilt als der des Assistenten, wenn die Umgebungsvariablen des Chats gesetzt sind, außer er kommt von der Schaltfläche einer View. Der Starter nimmt vom Assistenten keine Adresse an. Erreicht das Öffnen der Person einen laufenden Browser, dem die Adresse nicht gegeben werden kann, sagt das Ergebnis es (`delivered: false`).

**Dort bleiben, wo die Person ist.** Hat die Person aus einem anderen Fenster gesprochen oder getippt ([[voice-anywhere#away]]), setzt der Chat `FALKEN_STAY=1` in der Umgebung der Anwendung ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#quiet}} liest es). Dann setzt `open` den Fokus nicht auf das Fenster des Browsers, und ein Browser, den es starten muss, wird platziert, ohne die Person mitzunehmen. Ein Aufruf mit wahrem `screen` (die Person wollte es sehen) nimmt sie mit wie zuvor. OSYR kann nicht wissen, ob der Browser den Bildschirm selbst gewechselt hat, deshalb sagt der Hinweis, man solle nicht behaupten, die Person sei geblieben (`FX_STAY_HINT`). Ein Tabwechsel, den der Browser nicht gemacht hat, scheitert mit `FIREFOX_NO_SWITCH`, statt als erledigt zu gelten.

**Wo das Fenster des Browsers ist.** `browser open` und `browser tabs` fügen den Daten ihres Ergebnisses den Ort des Browserfensters hinzu: `desktop`, `screen` und `desktop_shown`, von {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#desktop_fields}} aus sway gelesen (über `desks.where_pid`, [[the-box#desktops]]; von mehreren Fenstern das zuletzt angesehene). Ohne sway oder solange es kein Fenster gibt, fehlen die Felder. Der Grund ist ein echtes Gespräch vom 22. Dezember 2026, das sechsmal „Wo ist der Browser?“ fragte und kein Wort über Arbeitsflächen bekam.

### Wonach der Browser fragt {#browser-asks}

Diese Fragen kommen zur Erlaubnis hinzu, in der Seite zu handeln ([[falken-apps#grants]]). Es sind die gewöhnlichen Fragen des Hosts zu einer riskanten Aktion, und sie zeigen, was geschehen wird.

- **Nach jedem Druck wird gefragt**, ebenso nach jedem Häkchen oder jeder Auswahl in einem Formular und nach jedem Wechsel oder Schließen eines Tabs ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#preview_tabs}}), weil dort die Konten der Person angemeldet sind. Ein einfacher Druck zählt als `send`.
- **Was die Frage sagt**, kommt aus dem, was das Element der Seite über sich selbst sagt ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#press_risk}}): dass es nach einer Zahlung aussieht oder dass es etwas sendet, löscht, eine Berechtigung gibt oder etwas anhält.
- **Nur die eigenen Wörter des Elements**: sein Text, `aria-label`, `aria-labelledby`, `title` und das `alt` eines Bildes darin (`own` in `reader.js`), nie der Titel der Seite. `words_risk` vergleicht sie mit Wortlisten in den sieben Sprachen von OSYR (`PAY_WORDS`, `DELETE_WORDS`, `STOP_WORDS`, `GRANT_WORDS`, `SEND_WORDS`), ohne Groß- und Kleinschreibung, Akzente, unsichtbare Zeichen und ähnlich aussehende Buchstaben zu beachten. `judged_words` setzt die entscheidenden Wörter in die Frage, wenn es nicht die sichtbaren sind.
- **Schaltflächen und Links sind verschieden.** Auf einer Schaltfläche zählt ein Wort, wo immer es steht. Ein Link ist meist Navigation, darum zählt es dort nur als die Handlung der Beschriftung (am Anfang oder am Anfang eines Teils davon; im Deutschen auch am Ende). Manche ganzen Beschriftungen sind harmlos, etwa „continue reading“ (weiterlesen) oder das „accept all“ eines Cookie-Banners (`PLAIN_LABELS`, `LINK_PLAIN`).
- **Formulare.** Ein Kartenfeld oder eine Zahlungsadresse ist `spend`. Jedes andere Formular, das sendet, ist `send`, außer einem `get` an dieselbe Website ohne sensibles Feld, das nach den Wörtern seiner Schaltfläche beurteilt wird.
- **Links auch nach ihrer Adresse.** `path_risk` sucht Wörter wie delete, logout, confirm oder subscribe im Pfad, in einer Route nach `#` und in Werten wie `action=` (`PATH_WORDS`). `follow` fragt dann und zeigt die Adresse.
- **Tabnummern** sind die der Liste, die dem Assistenten zuletzt gezeigt wurde: Haben sich die Tabs geändert, antworten `switch` und `close` mit `TABS_CHANGED`, und nichts geschieht.

Wortlisten sind Wörter, kein Verstehen: Nach einer anders benannten Schaltfläche wird wie nach einem einfachen Druck gefragt. Was der Chat nach dem Lesen einer Seite zu Webadressen fragt, steht in [[assistant#after-firefox]].

## Der Link zu OSYR Browser {#firefox}

Der Link ist der einzige Weg des Assistenten zu einer Seite. Er lauscht auf zwei Sockets in `$XDG_RUNTIME_DIR/falken/browser`, einem Ordner, in den nur die Person kommt: `control.sock` für die Programme von OSYR (die Anwendung, den Chat, den Starter, den Tresor) und `engine.sock` für den nativen Host des Browsers.

- **Die Erweiterung** liegt in {{dir:package/falken-browser-ext/firefox/src/}}: ID `falken-browser@osyr.org`, in privaten Fenstern nicht erlaubt. `background.js` hält den nativen Port offen und einen Port für jede Seite, die es liest. **Keine Seite hat ein Skript von ihr, bevor der Link es sagt**: Dann setzt der Hintergrund `policy.js`, `reader.js` und `content.js` in diesen einen Tab, nur im Hauptrahmen, nur bei http(s). `rules.js` enthält die Prüfungen als einfache Funktionen, damit die Tests sie ausführen können. Das Paket {{dir:package/osyr-browser-ext/}} packt alles mit `firefox/pack.py` in eine einzige Datei im schreibgeschützten Ordner des Browsers selbst, `/usr/lib/osyr-browser/browser/extensions/falken-browser@osyr.org.xpi`. Eine Seite, die der Browser für „Zurück“ aufhebt, lässt ihren Port los (`pagehide`) und verbindet sich wieder, wenn sie gezeigt wird (`pageshow`).
- **Der native Host** wird vom Browser über das Manifest {{file:board/osyr/rootfs-overlay/usr/lib/mozilla/native-messaging-hosts/org.osyr.falken_browser.json}} gestartet, das nur diese Erweiterung erlaubt. Er lauscht auf nichts: Er verbindet sich nach außen mit dem Link und reicht in jede Richtung eine JSON-Nachricht weiter. Nichts, was die Erweiterung schickt, gilt als vertrauenswürdig: Nur eine bekannte Form geht durch (die Antwort auf eine noch wartende Anfrage, die Dokumentliste eines Tabs, ein Tab, der zu einer anderen Website ging), und Adressen müssen http(s) sein. Bei jedem Start setzt er außerdem die Prozesse des Browsers wieder an ihren Platz für den Fall, dass der Speicher ausgeht (800, {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host#browser_place}}), weil der Browser beim Start 0 für seinen eigenen Hauptprozess schreibt ([[login-and-session#memory]]). Werte werden nur angehoben, und das Protokoll des Hosts sagt `placed`, `place_kept` oder `place_refused`.
- **Wer sich als Host verbinden darf.** {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#host_peer}} nimmt einen Prozess nur an, wenn er der Person gehört, das Python des Systems ist, das genau die Host-Datei mit dem Manifest und der ID der Erweiterung ausführt, und sein Elternprozess der OSYR Browser der Person ist. {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#browser_process}} entscheidet das Letzte: das Programm in `/usr/lib/osyr-browser`, das root gehört und das sonst niemand schreiben kann, mit genau den Argumenten, die der Starter gibt (also ohne Schalter für Debugging oder Automatisierung), und mit einer Umgebung, die nur Namen enthält, die der Starter oder der eigene Neustart des Browsers setzt. `osyr-browser` ist ein kleiner Stub, der im selben Prozess zu `osyr-browser-bin` wird, deshalb nimmt `firefox_launched_as` beide an.
- **Welcher Tab.** Eine Seite heißt `fx.<tab>.<document>`, ihr Tab `f<number>`. Die Werkzeuge arbeiten am sichtbaren Tab des zuletzt benutzten normalen Fensters. Ein privates Fenster wird nie aufgelistet oder gelesen: Liegt eines vorn, lautet die Antwort `OTHER_BROWSER_NO_PAGE`.
- **„Nicht offen“ wird nur gesagt, wenn es stimmt.** Die Regel steht in {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_app.py#fx_view}}: Der Browser ist nur dann nicht offen, wenn kein Host verbunden ist und der Browser nicht läuft. Eine langsame, besetzte oder unlesbare Antwort ist `PAGE_NOT_ANSWERING`.
- **Ein Tab, der hinten bleibt.** Der Browser wechselt keinen Tab, solange ein eigenes Fenster von ihm über der Seite offen ist. Die Antwort zu einem neuen Tab sagt, ob er vorn ist; wenn nicht, sagt `browser open` es (`FX_BEHIND`), und das nächste Lesen sagt, dass es den sichtbaren Tab zeigt (`FX_READ_NOT_NEW`).
- **Ausgefüllte Passwörter bleiben verborgen.** Der Link bewahrt die Passwörter, die der Tresor ausgefüllt hat, nur im Arbeitsspeicher auf und ersetzt jede Kopie davon, ganz oder in Stücken ab 4 Zeichen, in jeder Antwort durch `[hidden]` (`hide_all`). Er fängt nur unveränderte Kopien: Eine Seite könnte ein Passwort noch umkodiert hinschreiben.
- **Der Tresor füllt auf demselben Weg aus**, durch die Taste der Person im Fenster des Tresors, nur im aktiven Tab des zuletzt benutzten normalen Fensters und nur einen Eintrag für genau den Ursprung dieses Tabs. Der Tresor, der Hintergrund der Erweiterung (`fillCheck` in `rules.js`) und das Skript der Seite prüfen den Ursprung jeder für sich. Der dafür eingesetzte Leser dient nur dem Anmeldeformular und gibt dem Assistenten nichts. Was der Tresor tut, steht in [[everyday-tools#passwords]].
- **Nur für das Werkzeug `front`** fügt `browser tabs` `looked_pid` hinzu, die Prozessnummer des Browsers, wenn der Chat `FALKEN_FRONT=1` setzt; der Chat gibt sie nie dem Modell ([[voice-anywhere#front-tool]]).
- **Was protokolliert wird.** Der Link schreibt feste Wörter in `browser-link.log` und der Host in `browser-host.log`, nie eine Adresse, einen Titel oder was eine Seite sagte. Ein Link, der einen Host annimmt, sagt ihm `{"linked": true}`; ein zweiter Browser bekommt `{"refused": "second_browser"}`, und der Host schreibt diesen Grund einmal auf.

**Wie lange der Link lebt.** Die Anwendung oder der Starter startet ihn, wenn er gebraucht wird (`ensure_link`), ebenso
der Passwort-Tresor für ein Ausfüllen, wenn der Browser vorn ist. Er endet von selbst.
{{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.busy}} sagt, wann er noch etwas hat,
wofür er lebt:

- der Browser, dessen Host sich zuletzt verbunden hat, läuft noch, auch in den Sekunden zwischen zwei Hosts. Die ausgefüllten Passwörter bleiben verborgen, und eine Adresse, die die Person öffnet, findet einen Link, auch wenn der Assistent nie benutzt wurde;
- eine Erlaubnis der Person gilt noch: Ein langsames Modell denkt zwischen dem Ja und der Arbeit womöglich länger nach als die Leerlaufzeit des Links;
- eine Adresse, die die Person geöffnet hat, wird gerade übergeben.

Ohne all das endet er 15 Sekunden nach der letzten Anfrage (`IDLE_END`). Ein Werkzeugaufruf, der ihn starten muss, wartet bis zu 30 Sekunden auf ihn (`LINK_WAIT`), gekürzt auf das, was dem Aufruf bleibt ([[falken-apps#call-time]]).

### Die Erlaubnis, jedes Mal erfragt {#grants}

Es gibt keine Einstellung, die den Assistenten in den Browser lässt. Braucht ein Befehl eine Seite, die er nicht sehen darf, tut die Anwendung nichts und antwortet `NEEDS_GRANT`. Der Chat, nie die Anwendung, fragt die Person, mit Worten, die OSYR festlegt, auf Englisch: „Let the assistant read the page on https://example.org in OSYR Browser, for this request only?“ (den Assistenten die Seite lesen lassen, nur für diese Anfrage?) ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#grant_question}}). Die Website darin ist die, die der Link in diesem Moment im Tab sieht. Bei einem Modell auf einem anderen Computer fügt die Frage hinzu, dass das Gelesene dorthin gesendet wird. Beantwortet wird sie nur mit der Tastatur. Ein Nein gilt für diese Website bis zum Ende der Anfrage.

| Art | Was das Ja erlaubt |
| --- | --- |
| `read` | diesen Tab zu lesen, solange er diese Website zeigt |
| `act` | zu lesen und dort auch zu drücken, zu schreiben und zwischen Seiten zu wechseln |
| `list` | Titel und Adresse aller offenen Tabs zu sehen; ohne dieses Ja gibt `browser tabs` nur ihre Zahl und die Website des vordersten (seine volle Adresse, wenn diese Anfrage den Tab schon lesen darf) |

Das Ja ist eine **Erlaubnis** (*grant*), im Arbeitsspeicher des Links und nie auf der Platte ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.grant}}). Eine Erlaubnis `read` oder `act` gilt für eine Anfrage, einen Tab und einen Ursprung (Schema, Host und Port), und der Link fragt den Browser vor jeder Benutzung erneut nach dem Ursprung des Tabs ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#Link.allowed}}). Sie endet mit der Anfrage, wenn der Tab zu einem anderen Ursprung geht, nach 10 Minuten (`GRANT_LIFE`), wenn der fragende Chat endet oder wenn der Host oder der Link geht. Die Erweiterung nimmt dann ihren Leser aus dem Tab. Ein Ja zu `list` nennt keinen Tab: Es gilt nur für die Anfrage.

**Wer gefragt wird und wer nicht.** Der Link stellt über den Kernel und `/proc` fest, wer anfragt, nie über das, was die Anfrage sagt ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#requester}}):

- **der eigene Befehl der Person**, im Vordergrund eines Terminals getippt, ohne Kennzeichen des Assistenten an ihm oder darüber, braucht keine Erlaubnis. Der Leser bleibt eine Minute in diesem Tab (`PERSON_LIFE`);
- **der Tresor** braucht auch keine, darf aber nur nach dem Anmeldeformular fragen und es ausfüllen;
- **alles andere ist der Assistent** und braucht eine Erlaubnis.

Nur der Chat kann eine Erlaubnis eintragen (`chat_identity`). Das *Ticket* der Anfrage, eine Zufallszahl, reist in einer Datei im Arbeitsspeicher, die nur die vom Chat gestarteten Programme erben (`FALKEN_GRANT_FD` enthält nur die Nummer der Datei); keine Befehlszeile zeigt es also, und es zählt nur von einer Anwendung, die dieser Chat gestartet hat (`own_application`).

:::why
Ein Ja, das andauert, würde auch Seiten und Aufgaben abdecken, an die die Person beim Antworten nicht dachte, und das mit ihren angemeldeten Konten. Deshalb fragt jede Anfrage neu, und das Ja ist an die Website gebunden, die in der Frage stand.
:::

### Eine Adresse, die die Person öffnet: „person-open“ {#person-open}

Eine Adresse, die die Person öffnet, braucht keine Erlaubnis: Sie wird zu einem neuen Tab im laufenden Browser, und nichts wird gelesen. Der Browser läuft mit `--no-remote`, also kann ihm kein anderes Programm eine Adresse geben, und der Starter geht über den Link.

Die Anfrage (`{"op": "firefox", "tabs": "person-open", "url": ...}` auf `control.sock`) wird nur dem Starter beantwortet ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/browser_link.py#launcher_peer}}): derselbe Benutzer, das Python des Systems, die genaue Befehlszeile des Starters mit eben dieser Adresse und keine Chat-Sitzung in seiner Umgebung. Jeder andere bekommt `NOT_THE_LAUNCHER`. Dann folgen eine Grenze von `OPENS_MAX` (8) Öffnungen in `OPENS_WINDOW` (10) Sekunden (`TOO_MANY`), die eigene Adressregel des Links (`BAD_ADDRESS`) und `HOST_GONE`, wenn kein Host verbunden ist (der Starter fragt bis zu 8 Sekunden lang erneut, was nicht doppelt zählt). Von der Antwort des Browsers wird nur behalten, dass es gelang, oder einer aus einer festen Liste von Codes (`OPEN_CODES`).

Die Tests: `tests/browser_cases.py`, `tests/grant_cases.py`, `tests/browser_linkwait_cases.py`, `tests/stay_cases.py`, `tests/otherbrowser_b_cases.py` und `tests/otherbrowser_engine_cases.py` sowie die Prüfungen `[other-browser-b]` und `[browser-grants]` der Suite `vm` ([[tests-and-bench]]).

## News: rechtzeitig aufgerufen werden {#news}

News ({{dir:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/}}) hat Arbeit, ohne dass jemand darum bittet: Es bereitet die tägliche Übersicht zu der von der Person gewählten Zeit vor und prüft die Alarme. OSYR ruft sein `tick()` ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#tick}}) auf, das die anzuzeigenden Hinweise zurückgibt und nie spricht. Bis v0.72.0 geschah dieser Aufruf jede Minute. Jetzt wird der Timer für die Zeit gesetzt, zu der News sagt, dass es wieder gebraucht wird: {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/news/news_app.py#next_due}} folgt denselben Regeln wie `tick` und gibt diese Zeit zurück, oder `None`, wenn News nichts zu tun hat (keine Quellen, oder weder Alarme noch tägliche Übersicht gewählt).

- **Alarme:** `ALERT_EVERY` (45 Minuten) nach der letzten Prüfung.
- **Tägliche Übersicht:** zu ihrer Zeit heute, nie vor dem Tag, ab dem sie gilt. Nach einem fehlgeschlagenen Versuch ist der nächste `READY_RETRY` (600 s) später; ist die Übersicht für den Tag fertig oder sind die `READY_TRIES` (3) Versuche aufgebraucht, ist die nächste Zeit die des Folgetags.
- Die Antwort liegt nie in der Vergangenheit.

Den Timer setzt `next_wake` in `remind.py` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py#next_wake}}, siehe [[everyday-tools#timed]]): die frühere von der nächsten Erinnerung der Agenda und der Zeit von News, nie später als `AGENDA_CAP` (12 Stunden) ab jetzt und nie vor der nächsten Minute. Ein News ohne `next_due` fällt auf jede Minute zurück.

## Der Editor für Diagramme {#drawio}

Diagramme speichert jedes Diagramm als `.drawio`-Datei. Für „öffne es, damit ich es bearbeiten kann“ liefert OSYR den draw.io-Editor, offline: {{dir:package/drawio/}}. {{file:package/drawio/drawio.mk}} lädt die Web-Dateien des Releases herunter (mit Hash-Prüfung) und **löscht**, was nicht da sein darf: Servlets, entfernte Dienste (OneDrive, Plugins, PlantUML, Exportseiten), Vorlagen und alle Sprachen außer OSYRs sieben. `PreConfig.js` und `PostConfig.js` schalten jeden entfernten Dienst aus. Der Editor wird auf 127.0.0.1 vom Helfer der Anwendung Diagramme ausgeliefert, mit einer Content-Security-Policy, die ihn nichts anderes laden lässt.

Die Seite des Editors zeigt eine zweite Kopie von OSYR Browser mit eigenem Profil und eigenem Home-Ordner, die am Ende weggeworfen werden: Vom Browser der Person wird nichts gelesen oder geschrieben ({{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/diagrams/diagrams_editor.py#engine_command}}). Der Helfer ist ihr Proxy und lehnt jede andere Website ab. Sie wird nur in einer Landlock-Domäne gestartet (einem Zaun des Kernels), die ihr per TCP nur den Port des Helfers erlaubt. Ohne diesen Zaun, oder wenn jemand anderes das Programm des Browsers ändern könnte, öffnet sich der Editor nicht. Die Leiste des Browsers ist verborgen, solange sein einziger Tab der des Editors ist. Wird der Speicher knapp, wird diese Kopie so früh beendet wie Webseiten (`ENGINE_OOM_ADJ`, 800; [[login-and-session#memory]]). Der Browser schreibt beim Start 0 für seinen eigenen Hauptprozess; bevor sich der Helfer den Zugriff auf Dateien verschließt, startet er deshalb ein kleines Programm (`place_engine`). Dieses gibt jedem Prozess der Person, der ein Programm aus dem Ordner des Browsers ausführt, die 800 zurück, einige Male während die Engine startet, etwa vier Minuten lang, und endet dann.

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
- Der Assistent liest oder handelt in einer Seite von OSYR Browser nur mit dem Ja der Person für diese Anfrage; eine Adresse zu öffnen braucht keines. Der Link unterscheidet die Programme der Person von denen des Assistenten nach dem, was der Kernel zeigt. Ein Programm der Person selbst, das den Starter, den Chat oder den Tresor nachahmt, liegt außerhalb dessen, was dies schützt.
- Eine Anwendung ist vertrauenswürdiger Code des Images. Der Host sperrt sie nicht in eine Sandbox; die Regel ist, dass sie tut, was sie deklariert.
- Das Risiko wird von jeder Anwendung deklariert; der Host glaubt es (außer bei `risk_by_preview`, wo die Vorschau entscheidet).
