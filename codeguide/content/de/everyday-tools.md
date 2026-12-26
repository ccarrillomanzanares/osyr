---
id: everyday-tools
title: Alltagswerkzeuge: Dateien, Sicherungen, Geräte und Routinen
short: Alltagswerkzeuge
summary: Der Rest des Befehls osyr: Dateien und Dokumentensuche, Sicherungen, der Passwort-Tresor, Archive und PDF-Formulare, Netzwerk und Bluetooth, Datenträger, Drucken, Scannen, die Kamera, Besprechungen, Routinen, Zeitpläne, Erinnerungen, die Übersicht und Übersetzung.
commit: 1a440695
---

## Warum es diesen Baustein gibt {#why}

Der Befehl `osyr` ([[osyr-cli]]) hat für jede Tätigkeit einer Person einen eigenen **Bereich** (space). Die meisten Bereiche haben ein eigenes
Kapitel; dieses behandelt den Rest, nach Familien geordnet. Sie teilen sich ein paar Regeln, und wer die Regeln kennt,
liest jede Familie schnell:

- **Nur Lesen ist frei, Ändern fragt nach.** Ein Befehl, der nur liest, antwortet sofort. Ein Befehl, der etwas verbraucht
  (Papier und Tinte, eine Aufnahme, einen Download) oder etwas Wichtiges ändert, antwortet `CONFIRM_REQUIRED` mit einem Einmal-Token,
  das genau für das steht, was geschehen wird; der Chat wiederholt den Befehl nur nach dem Ja der Person mit `--confirm TOKEN`.
  [[guards]] und [[assistant]] erklären die andere Seite davon.
- **Der Assistent sieht nie ein Geheimnis.** Passwörter, Sicherungsschlüssel und [[glossary#recovery-phrase|Wiederherstellungssätze]] tippt die Person im
  eigenen Terminal. Befehle, die der Assistent ausführt, haben kein Terminal, deshalb antworten solche Befehle `USER_ONLY`.
- **Spuren sind Zahlen, nie Inhalte.** Jeder Befehl schreibt eine Zeile in `tools.log` mit seinen Wörtern und dem Ergebniscode,
  manchmal mit Zahlen (Seiten, Dateien, Zeichen). Nie ein Dateiname, ein gesuchtes Wort oder eine Textstelle ([[diagnostics]]).
- **Zuerst lokal.** Suche, Übersetzung, Notizen aus einer Besprechung und Scannen laufen alle auf dem Computer. Wo etwas
  heruntergeladen werden muss (ein Übersetzungsmodell), kommt zuerst ein Ja.

Die Abschnitte unten folgen der Reihenfolge der Tabelle.

| Familie | Befehle | Hauptdatei |
| --- | --- | --- |
| Dateien und Dokumentensuche | `osyr files ...` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}} |
| Sicherungen | `osyr backup` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} |
| Passwort-Tresor | `osyr passwords` | {{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}} |
| Archive und PDF-Formulare | `osyr files archive`, `osyr pdf` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} |
| Netzwerk und Bluetooth | `osyr net`, `osyr bt` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} |
| Datenträger | `osyr disk` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} |
| Drucken, Scannen, Kamera | `osyr print`, `osyr scan`, `osyr camera` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}} |
| Besprechungen | `osyr meeting` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} |
| Zeitgesteuerte Arbeit | `osyr routine`, `osyr schedule`, `osyr remind`, `osyr brief` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}} und weitere |
| Übersetzung | `osyr translate` | {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} |

## Dateien und Dokumentensuche {#files}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py}} ist das einfache Dateiwerkzeug: `osyr files find WORDS [--in FOLDER] [--content]`, `list`, `read [--from N]`
und `undo`. Es ist **nur lesend**. Es arbeitet im Home-Ordner, auf eingehängten Datenträgern, in `/tmp` und in `/usr/share/osyr`
(`ALLOWED`), und es liest nie die in `zones.py` aufgelisteten versteckten Orte (Schlüssel, Passwörter, OSYRs eigenen Zustand), auch wenn
es darum gebeten wird. Auch eine Datei, die wie ein privater Schlüssel beginnt, wird abgelehnt, wo immer sie liegt. Ein Lesevorgang liefert etwa `CHUNK` (3.000) Zeichen auf einmal, damit ein kleines Modell damit umgehen kann, und liest PDFs
mit `pdftotext`. Bei einem entfernten Modell-Anbieter fragt der Chat, bevor der Inhalt einer Datei hinausgeschickt wird. `files undo`
stellt die vorherige Fassung der letzten Datei wieder her, die der Assistent geändert hat (der Code, der diese Änderungen macht, `edits.py`,
steht in [[guards]]).

`osyr files search WORDS` findet Dokumente nach dem, **was sie sagen**, nicht nur nach dem Namen: „das Versicherungs-PDF vom Sommer“.
Das ist {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/docsearch.py}}, vollständig lokal. Eine Datei hält den Index, `~/.local/share/osyr/docsearch.db` (Modus 0600,
im eigenen Ordner von OSYR, den der Assistent nie liest und die Box nie zeigt, [[the-box]]). Sie kombiniert zwei
Suchen:

- **Wörter**: SQLite FTS5 (ein Volltextindex), mit eingeebneten Akzenten, sodass `factura electrica` auch `Factura eléctrica` findet;
- **Bedeutung**: ein kleines mehrsprachiges [[glossary#embedding|Embedding]]-Modell (`granite-embedding-107m-multilingual`, `DIM` = 384 Zahlen pro
  Textabschnitt), bereitgestellt vom eigenen `llama-server` des Images. Ein **Embedding** ist eine Liste von Zahlen, die einen Text nach
  Bedeutung einordnet, sodass ähnliche Texte nah beieinander liegen.

Die beiden Ergebnislisten werden nach Rang zusammengeführt (**Reciprocal Rank Fusion**, `RRF_K`), mit einem Schub für eine Datei, deren Datum zu
einem Monat, einer Jahreszeit oder einem Jahr in der Frage passt oder deren Art (PDF, Tabelle) die Frage nennt. Ein Textabschnitt muss
`SEMANTIC_MIN` (0,55) erreichen, um als „zur“ Frage gehörig zu zählen.

Was indexiert wird: Documents, Downloads, Desktop und Notes, dazu Ordner, die mit `osyr files index add` hinzugefügt wurden und streng
im Home liegen. Nie ein versteckter Ordner, ein Link oder eine Datei, deren Name sagt, dass sie Schlüssel oder Passwörter enthält
(`SECRET_NAME`). Text kommt aus PDF, ODF, Office-Dateien und einfachem Text, jeweils in einem **Kindprozess mit harten
Grenzen** für Prozessor, Uhr und Speicher gelesen (`extract_isolated`, `EXTRACT_CPU`, `EXTRACT_WALL`, `EXTRACT_MEM`), denn
eine Datei ist nicht vertrauenswürdige Eingabe. Bilder werden übersprungen: Das Image hat kein OCR-Programm.

Das Indexieren ist ein Hintergrundauftrag. {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.timer}} startet
{{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-docsearch.service}} fünf Minuten nach Beginn der Sitzung und dann 15 Minuten nach
dem Ende jedes Laufs. Der Dienst führt `osyr files index run --background` mit niedrigster CPU- und Festplattenpriorität aus (`Nice=19`,
Leerlauf-Scheduling, `MemoryMax=400M`). Der Lauf ist rücksichtsvoll: Er hält an bei Akkubetrieb, unter Last, während das Modell des Assistenten
schreibt, innerhalb von `CHAT_QUIET` (120 s) nach der letzten Chatzeile, während eines Anrufs oder einer Aufnahme und nach `RUN_BUDGET` (20
Minuten). Der nächste Lauf macht dort weiter, wo der vorige aufgehört hat, und unveränderte Dateien (nach Größe und Zeit) werden nicht erneut gelesen. Weitere
Unterbefehle: `index status|pause|resume|rebuild|forget|folders|add|remove`.

## Sicherungen {#backup}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/backup.py}} macht **verschlüsselte, inkrementelle** Kopien des ganzen Home-Ordners auf einem USB- oder externen Datenträger (oder in einem
Ordner). Befehle: `now`, `list`, `files`, `status`, `verify`, `restore`, `forget`, `schedule`, `key show|enter`.

- Alles wird mit AES-256-GCM versiegelt, mit Schlüsseln, die aus einem 256-Bit-Geheimnis abgeleitet werden, nämlich dem **Wiederherstellungssatz**.
  Der Kopf der Datei sagt, dass es rein symmetrisch ist. Der Satz wird von der Person in einem Terminal angezeigt und eingegeben (`key show`,
  `key enter`); gibt man ihn bei einer Neuinstallation ein, kann dieser Computer den alten Datenträger lesen. Ohne Terminal antworten beide `USER_ONLY`.
- Dateien werden in Stücke geschnitten (`PIECE`, 4 MB), und die Stücke werden in Paketen geschrieben (`PACK`, etwa 32 MB). Ein Snapshot wird
  nach Datum und Uhrzeit und einem kurzen Hex-Kennzeichen benannt (`SNAP_RE`). Die erste Sicherung erzeugt den Schlüssel.
- `NEVER` listet auf, was ausgelassen wird: `.cache`, der Papierkorb, der Speicher der Box (`.local/share/containers`), die eigenen
  Schlüssel und der Zustand der Sicherung, Sync-Daten, der Suchindex und die Aufzeichnung der Fenster der letzten Sitzung (`osyr ui restore`, [[desktop]]). Modelldateien (`MODEL_EXT`) werden ebenfalls übersprungen.
- `now`, `verify` und `restore` laufen **im Hintergrund** und enden mit einer Meldung, außer mit `--wait`.
- `restore` fragt zuerst und **löscht nichts**: Es bringt Dateien in den Home-Ordner zurück (oder mit `--to` in einen anderen Ordner). Eine
  Datei, die von der der Sicherung abweicht, wird zuerst in `~/.local/share/osyr/backup-aside` beiseitegelegt (`ASIDE`), nicht verloren.
- `schedule DISK --at HH:MM` lässt die Sicherung über `osyr schedule` (unten) wiederholen und fragt zuerst.

## Der Passwort-Tresor {#passwords}

Der Tresor ({{dir:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/}}) ist um ein Versprechen gebaut: **Der Assistent sieht nie ein Passwort.** Die Bausteine:

| Datei | Aufgabe |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/cli.py}} | der Befehl `osyr passwords` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/vault.py}} | die Tresordatei: `~/.local/share/osyr/passwords/vault.age`, Modus 0600, JSON darin |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/agefile.py}} | das Dateiformat: **age** v1, ein Passphrase-Empfänger (scrypt) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/ossl.py}} | Verschlüsselungs-Grundbausteine aus `libcrypto` von OpenSSL über `ctypes` |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/daemon.py}} | der eigene Prozess des Tresors, solange er entsperrt ist |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/prompt.py}} | das kleine Fenster, in dem die Person ein automatisches Ausfüllen mit einer Taste bestätigt |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/sendask.py}} | nach einem Ausfüllen die Frage des Chats „was der Browser geantwortet hat, an das entfernte Modell senden?“, im selben Fenster |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/secure.py}} | Eingabe nur im Terminal, Speicher, der nicht ausgelesen werden kann |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/kdbx.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/importcsv.py}} | Import und Export (KeePass `.kdbx`, Browser-CSV); ein schlechter Eintrag hält nie einen Import an: Ein Eintrag ohne Titel oder Adresse heißt „no name 1“, „no name 2“..., und das Ergebnis zählt jede Art (`import_text` in `cli.py`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/onscreen.py}} | sagt Screenshot-Werkzeugen, ob jetzt ein Passwort auf dem Bildschirm sein darf |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/pkcs12.py}} | liest die Datei `.p12` / `.pfx` eines persönlichen Zertifikats (OpenSSL über `ctypes`) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/passwords/certhelper.py}} | der Zertifikatshelfer des Browsers, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-cert}} |

Der Tresor ist eine gewöhnliche **age**-Datei: Auf jedem Computer öffnet `age -d vault.age` sie mit dem Master-Passwort, sodass die
Person nie an OSYR gebunden ist. `osyr passwords unlock` (in einem Terminal getippt) öffnet ihn und startet
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault}}, das nur den 16-Byte-Dateischlüssel im Speicher hält und sonst nichts; jede Anfrage
liest die Datei neu. Er sperrt sich selbst nach `LOCK_MINUTES` (10) ohne Nutzung, wenn der Bildschirm sich sperrt oder wenn es ihm gesagt wird.
Sein Speicher ist als nicht auslesbar markiert und im RAM festgesetzt (`harden`). Er lauscht an einem Socket in einem privaten Ordner der
Sitzung und antwortet nur den Programmen desselben Benutzers (`SO_PEERCRED`).

Welche Befehle darf der Assistent ausführen? `list` (Seiten und Benutzernamen, nie ein Passwort), `generate`, `fill`, `lock`,
`status` und `delete` (mit Nachfrage). Alles, was ein Passwort zeigt oder entgegennimmt (`show`, `copy`, `add`, `export`), braucht
das Terminal, in dem die Person getippt hat, und wird dem Assistenten deshalb mit `USER_ONLY` verweigert. `export` sieht sich den Ort an, bevor es nach dem Hauptpasswort fragt (`writable_place`): Ein Ordner, der nicht existiert, nicht beschreibbar ist oder auf einem schreibgeschützten Datenträger liegt, antwortet `CANNOT_WRITE` mit dem Grund und einem Vorschlag (`cannot_write`); die Datei wird dann ganz unter einem vorläufigen Namen geschrieben und ohne Überschreiben an ihren Platz gelegt (`write_new_file`; v0.72.0: siehe
„Wo ein Export geschrieben wird“ unten). `copy` legt das Passwort für
`COPY_SECONDS` (30) in die Zwischenablage, als Passwort markiert, sodass der Zwischenablageverlauf es überspringt.

### Wo ein Export geschrieben wird {#export-place}

*Neu in v0.72.0.* Oft wird auf einen USB-Stick exportiert, und FAT- und exFAT-Sticks kennen keine harten Links, die der erste Weg zum Ablegen der Datei braucht. `write_new_file` schreibt die Daten unter einem versteckten vorläufigen Namen im selben Ordner (`.NAME.PID.ZUFALL.tmp`, Modus 0600) und versucht dann drei Wege, ohne je eine bestehende Datei zu überschreiben:

1. ein harter Link auf den endgültigen Namen (`os.link`), danach wird der vorläufige Name entfernt;
2. wo es keine harten Links gibt (`NO_LINKS`: FAT, exFAT), `rename_noreplace`, der Systemaufruf `renameat2` mit
   `RENAME_NOREPLACE`: Das Umbenennen scheitert, wenn der Name inzwischen aufgetaucht ist;
3. wo das System oder das Dateisystem auch das nicht kann, `copy_exclusive`: Die Datei wird nur angelegt, wenn sie nicht
   existiert (`O_CREAT|O_EXCL|O_NOFOLLOW`), geschrieben und wieder entfernt, wenn das Schreiben scheitert.

Ein Export, der mittendrin abgebrochen wird, kann seine vorläufige Datei zurücklassen, die alle Passwörter im Klartext enthalten kann; darum läuft in diesem Ordner zuerst `clear_stale_temps`: Es entfernt nur Namen, die zu `TEMP_NAME` passen, reguläre Dateien dieser Person sind und deren Prozess nicht mehr existiert, und folgt nie einem Link. Liegt die Datei an ihrem Platz und lässt sich nur ihr vorläufiger Name nicht entfernen, ist das kein Fehler. Scheitert ein Export und lässt sich die vorläufige Datei nicht entfernen, fügt `cannot_write` hinzu, dass eine versteckte Datei im Ordner übrig sein kann. Die Datei ist nur für die Person lesbar (0600), aber ein FAT-, exFAT- oder NTFS-Datenträger kennt keinen Besitzer pro Datei, sodass jeder, der den Stick hält, sie lesen kann (die Hilfe sagt das und rät für einen Stick zum kdbx- oder age-Export).

**Automatisches Ausfüllen** verbindet das mit dem Browser ([[falken-apps]]). `osyr passwords fill` bittet den Tresor, ein Anmeldeformular auszufüllen.
Der Tresor fragt die Web-Erweiterung der Seite nach dem Formular und öffnet dann sein eigenes Fenster
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-vault-prompt}}), das die Seite und die Benutzernamen zeigt, jeweils mit einem zufälligen Buchstaben. Nur wenn die
Person einen Buchstaben drückt, wird ausgefüllt; das Passwort geht direkt an die Erweiterung, und nur auf einer Seite, deren Origin
genau der des Eintrags entspricht, und nur im Hauptframe. `onscreen.py` lässt Screenshot-Werkzeuge dann ablehnen, solange eine ausgefüllte Seite
das Passwort noch zeigen könnte. Jedes Ausfüllen (das Super+P der Person, `osyr passwords fill` und das automatische Ausfüllen des Assistenten) geht zuerst durch `browser_in_front` in `daemon.py`, das den Browser entscheidet: den Falken-Browser oder den anderen Browser (Firefox) nur, solange die Person dem Assistenten erlaubt hat, dort zu arbeiten, der Link Firefox als zuletzt angesehenen Browser nennt und das Fenster vorn genau dieses Firefox ist. Lässt es sich nicht sagen, lehnt es mit `OTHER_BROWSER` ab, mit Worten für den Fall (Einstellung aus, Firefox noch nicht verbunden, ein privates Fenster oder keine Seite, unsicher), sodass ein Passwort nie in eine Seite gefüllt werden kann, die die Person nicht ansieht ([[falken-apps#firefox]]). Ein Firefox-Fenster vorn lässt nie ein Ausfüllen zum Falken-Browser gehen. In Firefox füllt der Tresor nur das oberste Dokument des aktiven Tabs, nur einen Eintrag genau der Herkunft dieses Tabs, und die Herkunft wird von der Erweiterung und vom Skript der Seite noch einmal geprüft; lässt sich das Ergebnis nicht wissen, wird der Person gesagt, die Seite könne ausgefüllt worden sein (`MAYBE_FILLED`), und eine Seite, die einen Wert wegwirft, den sie nicht getippt sah, wird unterschieden (`NOT_KEPT`). Nach einem Ausfüllen in Firefox verweigert `onscreen.py` Screenshots nur, solange ein gezeigter Firefox-Tab auf einer ausgefüllten Seite ist (`filled-fx`). Jede Ablehnung der Taste der Person zeigt eine Meldung mit dem Grund (`fill_notice` in `passwords/cli.py`); ihr eigenes Nein zeigt nichts.

*Neu in v0.72.0.* Drei Dinge haben sich beim Ausfüllen für den anderen Browser geändert.
Erstens: Ist das eigene Fenster des Tresors vorn (Super+P bei gesperrtem Tresor: Das Hauptpasswort wird darin getippt, und das Ausfüllen
folgt), nimmt `front_for_fill` in `daemon.py` das Fenster, das sway kurz davor im Fokus hatte, gefunden über
`focus_order`; die eigenen Fenster des Tresors sind die mit der App-ID `VAULT_APP_ID` (`falken-passwords`). Jedes andere Fenster
vorn wird genommen, wie es ist. Zweitens: Gibt es keinen Link, aber ein Firefox-Fenster ist offen und nicht das vordere, lautet die
Ablehnung `OTHER_BROWSER` (unsicher), nie „der Browser ist nicht offen“, was die Person in die falsche Richtung schickte
(`firefox_window_open`). Drittens trägt jedes `Refused` ein kurzes Wort `at`, das sagt, welche Prüfung abgelehnt hat; `note` schreibt es
neben den Code in `passwords.log`, sodass zwei Ablehnungen mit demselben Code unterschieden werden können (weiterhin nur feste Wörter). Auf der
Seite des Browsers verzeichnet {{file:board/osyr/rootfs-overlay/usr/lib/falken/apps/browser/falken-browser-host}} einen Link, der sofort und ohne ein Wort schließt, als ein einziges
`unlinked` mit dem Grund `refused` (der Schalter der Person ist aus) und schweigt dann, bis ein Link den Host behält,
statt alle zwei Sekunden `linked` und `unlinked` zu schreiben. Eine spätere Prüfung brachte drei weitere Regeln (ebenfalls v0.72.0). Das Fenster unter dem des Tresors wird nur genommen, wenn es auf dem eigenen Arbeitsbereich des Tresorfensters liegt (`workspace_of`, ein Fenster, das nicht zu sehen ist, ist also nie das richtige) und nur, wenn das Tresorfenster wirklich das des Tresors ist (`vault_window_ours`): Jedes Programm kann die App-ID behaupten, also muss sein Prozess der eigene dieses Tresors sein oder einer, den er selbst geöffnet hat (`PROMPTS`). Ist das Programm am Browser-Ende des Links nicht OSYRs eigenes (`link_ok` sagt nein), lautet die Verweigerung `LINK_NOT_OURS`, eine Sicherheitsverweigerung, die nie „der Browser ist nicht offen“ und nie „drücke die Taste noch einmal“ heißt: Der Tresor schickt ihm nichts, und `fill_notice` sagt der Person, den Computer neu zu starten und es zu melden, wenn es wiederkommt (`browser_in_front` lässt sie durch, welches Fenster auch vorn ist).

Der Tresor füllt Firefox nur aus, solange die Nutzung von Firefox durch den Assistenten (`browser.engine.firefox`) an ist: Es gibt keinen zweiten
Schalter. Darum wird die Person in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}} erinnert: `remind_at_launch` zeigt `VAULT_REMINDER` einmal als
Desktop-Hinweis, wenn der andere Browser zum ersten Mal öffnet, während ein Tresor existiert und der Schalter aus ist (eine Markierungsdatei
merkt es sich), und `vault_made` zeigt ihn, wenn ein Tresor angelegt oder importiert wird, während der andere Browser installiert ist.
`osyr passwords status` fügt dieselbe Zeile hinzu, solange der andere Browser installiert und der Schalter aus ist
(`firefox_line`; `firefox_switch_off` in den Daten). Neu in v0.72.0: Der Hinweis kommt nur einmal, was von beidem zuerst eintritt: `show_vault_reminder` tut nichts, wenn `reminded` sagt, dass er schon gezeigt wurde, und schreibt die Markierung (`~/.local/state/osyr/vault-firefox-reminded`), bevor es etwas zeigt. Lässt sich die Markierung nicht schreiben (voller oder schreibgeschützter Datenträger), begrenzt ein Flag in `$XDG_RUNTIME_DIR` ihn auf einmal pro Anmeldesitzung; mit keinem von beiden wird er nicht gezeigt, kommt also nie bei jedem Start. `status` sieht zuerst auf den Schalter und erst dann, billig, ob der Browser da ist (`vault_reminder_line`, `looks_installed`), weil eine volle Prüfung der Browserdateien für jedes status zu langsam ist.

**Nach einem Ausfüllen** könnte eine Seite das Passwort in einer Form zurückschreiben, die der Browser nicht verbergen
kann; deshalb bekommt ein entferntes Modell, was der Browser antwortet, erst nach dem Ja der Person
([[when-you-ask#wrong]]). `sendask.py` fragt es in derselben Art Fenster wie der Tresor, über `daemon.ask_person`
(`{"action": "send"}`): auf dem sichtbaren Arbeitsbereich, nicht im Terminal des Chats, das der Browser gerade
verdeckt hat. `show_send` aus `prompt.py` nennt die Seite und den Anbieter; ein zufälliger Buchstabe heißt „ja, dieses
Mal“, ein anderer „ja für diese Seite, bis der Tresor sperrt“, Esc heißt nein. `wait_alone` nimmt einen Buchstaben erst,
wenn das Fenster den Fokus hat (`sway_focused` oder die Fokusmeldung des Terminals) und `ARM` (2 s) ohne jede Taste
vergangen sind, und nur allein gedrückt (`ALONE`, 0,6 s): Ein für den Chat getippter Satz beantwortet nichts und lässt
das Warten neu beginnen. Geschlossen oder unbeantwortet (`PROMPT_WAIT`, 60 s) ist keine Antwort, und die sagt dem
Modell nichts. `marker_hold` hält `prompt.up`, solange ein Fenster dieser Art offen ist. `vault_id` ist der Prozess des
offenen Tresors (seine pid und Startzeit, solange er die Sperre von `vault.pid` hält): Der Chat bewahrt ein „ja für
diese Seite“ damit auf, also endet das Ja, wenn der Tresor sperrt und dieser Prozess endet.
Die Fenster des Tresors bitten das Terminal, Eingefügtes zu markieren, und markiert Eingefügtes zählt nie als die Taste.

**Persönliche Zertifikate.** Manche Seiten (meist Behörden) erkennen eine Person beim TLS-Handshake an einem Zertifikat statt an einem Passwort. Der Tresor bewahrt auch diese auf, in einer Liste `certificates` neben den Passwörtern in derselben verschlüsselten Datei, und der Browser fragt nur über das Fenster des Tresors nach einem:

1. `osyr passwords certificate import DATEI` (das der Person selbst: `USER_ONLY` für den Assistenten, wie jeder Befehl von passwords, den er nicht ausführen darf) liest die Datei mit `pkcs12.py`. Das Passwort der Datei wird im Terminal getippt (`secure.read_secret`) und nie gespeichert: Gespeichert werden das Zertifikat, die Stellen, die es ausgestellt haben (der Reihe nach), und der Schlüssel als unverschlüsseltes PKCS#8-PEM, innerhalb der age-Datei. Ein abgelaufenes Zertifikat, ein falsches Passwort oder eine Datei ohne ihren Schlüssel wird in klaren Worten abgelehnt. Alte Windows-Exporte (RC2-40) brauchen den Provider `legacy` von OpenSSL, den `pkcs12.py` lädt. `vault.py` hält neben dem Tresor eine leere Markierung `certificates.on`, solange er eines enthält, damit der Browser weiß, ob er bei gesperrtem Tresor überhaupt fragen soll.
2. Verlangt eine Seite ein Zertifikat, startet die Engine des Tabs (cog, mit dem Patch von OSYR; siehe [[falken-apps]]) `osyr-vault-cert` und schreibt Host, Port und Seite auf dessen Standardeingabe. `certhelper.py` antwortet sofort `NONE`, wenn der Tresor kein Zertifikat enthält oder der Host über 100 Buchstaben hat. Dann prüft er den Server selbst mit einer eigenen TLS-Verbindung (`probe_server`, nach bestem Bemühen, höchstens 8 Sekunden, hinter einem Proxy übersprungen): In TLS 1.3 wird die Engine gefragt, bevor sie den Server geprüft hat, sodass ein Server, dem das System nicht traut, `NONE` ohne Fenster bekommt. Er öffnet das Fenster, das nach dem Master-Passwort fragt, wenn der Tresor gesperrt ist, und sendet dann `{"op": "certificate"}` an den Tresor.
3. `daemon.py` beantwortet diese Anfrage nur, wenn der fragende Prozess das Python des Systems ist, dessen Elternprozess die Engine eines der Tabs des Browsers ist (`cert_helper_tab`: seine pid und Startzeit in `tabs.json`, sein Programm cog). Dann sagt er `{"asking": true}`, und der Helfer macht sich nicht auslesbar, bevor etwas Geheimes kommt. Er fragt die Person in seinem Fenster (`show_certificate` aus `prompt.py`: die Seite, die fragt, dann die Seite der Seite, wenn sie eine andere ist, mit einer Warnung, jeder Name vollständig; ein zufälliger Buchstabe pro Zertifikat; Esc sendet nichts; abgelaufene werden gezeigt, aber nicht angeboten; eine Sperre des Tresors beendet die Frage). Nach einem Buchstaben, und nur dann, antwortet er das PEM, das der Helfer mit dem Pfad des Tresor-Sockets an die Engine schreibt: Die Engine behält das Ja nur, solange dieser Socket derselbe ist. `passwords.log` bekommt nur feste Worte.

**Für eine andere Adresse gespeichert.** Ein Ausfüllen braucht genau den Ursprung der Seite. Gibt es keinen
Eintrag, sagt die Ablehnung `NO_ENTRY_FOR_SITE` jetzt auch, ob Einträge für eine nahe Adresse gespeichert sind (*neu in
v0.73.0*). `near_sites` in `vault.py` sucht Einträge derselben registrierten Domain (`registrable`, eine grobe Regel
ohne Liste öffentlicher Suffixe). Es nennt nur die mit demselben Host, mit oder ohne vorangestelltes `www.` (ein anderes
Schema oder ein anderer Port); Einträge anderer Hosts dieser Domain werden nur gezählt, weil `victim.github.io` und
`evil.github.io` gleich aussehen und es die Person dazu bringen würde, ein gespeichertes Passwort dort einzutippen, wenn
man das eine auf der Seite des anderen nennt. Der Dienst setzt die Namen nur dann in die Antwort, wenn der Aufrufer sie
verlangt (`"names": true`), und `fill` in `cli.py` verlangt sie nur für die Person: ihre Taste (Super+P, die Meldung)
oder ein eigenes Terminal, nie wenn der Chat es ausführt (`OSYR_CHAT_SESSION`). `near_words` zeigt dann die Namen
(bereinigt von `clean_site`: nur die Zeichen einer Adresse, höchstens 80) mit der Adresse der Seite selbst und der
Warnung „wenn die Adresse seltsam aussieht, tippe dein Passwort nicht ein“; der Assistent bekommt nur, wie viele es
sind, mit dem Rat, `osyr passwords list` in einem Terminal anzusehen. Es rät nie dazu, das Passwort für die Seite davor
hinzuzufügen: Eine ähnlich aussehende Adresse ist genau das, was Phishing ist.

`list` und `status`, die zwei Antworten des Tresors, die der Assistent lesen darf, sind unverändert: Sie zählen und listen nur Passwörter.

## Archive und PDF-Formulare {#archive-pdf}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py}} ist `osyr files archive list|test|extract|create`, für zip, tar (gz, xz, zst, bz2), 7z und rar
(ein rar kann nicht erstellt werden). Ein Archiv ist nicht vertrauenswürdige Eingabe, und der Kopf der Datei listet auf, wogegen sie sich schützt:

- Alles wird **geprüft, bevor ein Byte geschrieben wird**: kein absoluter Pfad und kein `..`, Links, die innerhalb bleiben, keine Gerätedateien,
  FIFOs oder [[glossary#setuid|setuid]]-Bits, höchstens `MAX_ENTRIES` (50.000) Einträge und eine Größengrenze (`RATIO`: das 10-Fache des Archivs,
  mindestens `FLOOR`, und stets bleibt `MARGIN` freier Platz übrig).
- Es entpackt in einen **neuen Ordner** neben dem Archiv, zuerst in einen versteckten Arbeitsordner, und verschiebt ihn erst
  nach einer zweiten Prüfung an seinen Platz. Es schreibt nie ohne Ja über eine vorhandene Datei.
- Zip und tar nutzen die eigenen Leser von Python; 7z und rar nutzen `bsdtar` (libarchive), das verschlüsselte nicht öffnen kann.
  Ein Passwort tippt die Person; es ist nie ein Argument und nie in einem Ergebnis. Das Python des Images hat die Module `lzma`, `bz2` und `zstd` für die komprimierten tar-Dateien (im defconfig gesetzt; vor v0.64.0 hatte es keines davon, und jedes `.tar.xz`, `.tar.bz2` und `.tar.zst` galt als beschädigt).
- Pythons `tarfile` vertraut den Größen und Zählern in den Headern eines Archivs. `GuardedInfo`
  ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/archive.py#GuardedInfo}}) setzt seinen Header-Lesern Grenzen: ein langer Name
  oder ein pax-Header über `HEADER_READ_MAX` (2 MB), mehr als `HEADER_CHAIN_MAX` (4) Header oder `HEADER_BYTES_MAX`
  (4 MB) vor einer Datei, ein pax-Header mit mehr als `PAX_RECORDS_MAX` Einträgen oder eine Sparse-Datei in mehr als
  `SPARSE_MAX` Stücken wird als absurd abgelehnt. Ein `.tar.zst` mit einem Fenster über `ZSTD_WINDOW_MB` (128) wird ebenfalls abgelehnt.
- `list`, `test` und `extract` lesen in einem **Kindprozess** (`in_child`): ein Fork desselben Programms mit denselben
  Rechten, dessen Speicher auf `AS_LIMIT` (1 GiB) und dessen CPU-Zeit auf `CPU_LIMIT` (600 s für `list`, 3.600 s für
  die anderen) begrenzt ist; `bsdtar` erbt die Grenzen. Die Antwort kommt als JSON über eine Pipe zurück. Ein Kind, dem
  die Mittel ausgehen oder das stirbt, antwortet `ARCHIVE_UNREADABLE` („zu groß, um es sicher zu lesen“), und der
  Elternprozess löscht seinen versteckten Arbeitsordner.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/pdfform.py}} ist `osyr pdf form fields` (die Felder eines Formulars: Nummer, Beschriftung, Art, Optionen) und
`osyr pdf form fill FILE --values JSON`. Es füllt echte **AcroForm**-Felder (Text, Kontrollkästchen, Optionsfelder, Listen)
mit `qpdf`, das als Teil des Drucksystems im Image ist. Ein flaches oder nur-XFA-Formular kann nicht ausgefüllt werden, und der
Befehl sagt das. Eine Unterschrift wird nie ausgefüllt, und nichts wird je unterschrieben oder gesendet. Das Original bleibt unberührt: Das
Ergebnis entsteht in einem privaten Ordner, wird zurückgelesen und mit dem Verlangten verglichen und dann nach
`<name>-filled.pdf` kopiert (die Endung wird übersetzt, `SUFFIX`), wobei Skripte und Aktionen entfernt werden. `fill` fragt zuerst.

Ein einziger Blick auf ein PDF entscheidet, ob es ein Formular ist (`pdf_is_form`): ein Byte-Scan der ersten 8 MB und, bei gepackten Objekten oder einer größeren Datei, `qpdf` mit Zeitlimit. Eine Anfrage, die mehrere Dateien ansieht (`osyr files find` zeigt Formulare unter den ersten drei Treffern), teilt sich ein Budget von 20 Sekunden, sodass ein langsames `qpdf` nicht die 30 Sekunden einer Anfrage aufbrauchen kann.

## Netzwerk und Bluetooth {#net-bt}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/net.py}} ist `osyr net status|firewall|wifi scan|wifi connect|wifi disconnect`. WLAN wird von **iwd** verwaltet: Der Zustand
wird über D-Bus mit `busctl` gelesen (JSON, kein Text-Parsing). Das Verbinden nutzt `iwctl`, so gesteuert, dass das Passwort nie
in einer Prozessliste erscheint. `--password` gibt es, aber seine Hilfe sagt, dass ein anderes Programm es sehen kann; besser ist es,
danach fragen zu lassen oder `--password-stdin` zu nutzen. Die Firewall ist [[glossary#nftables|nftables]]; `net firewall` **liest** sie nur, über einen einzigen passwortlosen
`sudo`-Befehl. Die Dateien, die das einrichten:

- {{file:board/osyr/rootfs-overlay/etc/iwd/main.conf}}: iwd stellt nur Verbindungen her (`EnableNetworkConfiguration=false`); `AddressRandomization=network`
  gibt in jedem Netz eine andere Hardware-Adresse, im selben Netz aber jedes Mal dieselbe; die Wartezeit
  zwischen Hintergrundsuchen wächst auf höchstens 30 s (`MaximumPeriodicScanInterval`).
- {{file:board/osyr/rootfs-overlay/etc/systemd/network/20-wired.network|die beiden .network-Dateien}} und `25-wireless.network`: DHCP, mit Vorrang
  für das Kabel (Routen-Metrik 100 gegen 600).
- {{file:board/osyr/rootfs-overlay/etc/systemd/resolved.conf.d/10-osyr.conf}}: LLMNR, Multicast-DNS und DNSSEC aus.

### Der WLAN-Sucher {#wififind}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wififind.py}} ist ein kleiner Dienst, `osyr-wififind.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-wififind.service|seine Unit}}, gestartet von
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-wififind|einem Starter aus drei Zeilen}}). Er existiert, weil iwd auf einem Computer mit Realtek-RTL8723BE-Karte nach einem Start 4,5 Minuten brauchte, um ein bekanntes Netz zu finden, obwohl das Funkgerät die Nachbarn hörte und ein weiterer Scan es sofort fand; das Journal sagte nicht, was jeder Scan sah, also ließen sich Karte und Router nicht unterscheiden. Er tut zwei Dinge, und nur solange der Computer ein WLAN-Gerät hat, iwd ein Netz mit automatischer Verbindung kennt, das WLAN eingeschaltet ist und die Station von iwd auf `disconnected` steht:

- **Eine Spur.** `Service.tick` schaut nach und schreibt eine JSON-Zeile ins Journal mit dem Etikett `osyr-wififind`: die Sekunden seit Beginn der Suche, den Zustand der Station, wie viele Netze iwd auflistet, wie viele davon nicht bekannt sind und für jedes bekannte Netz, ob es gesehen wurde und mit welchem Signal. Die bekannten Netze heißen `known#1`, `known#2`... in der Reihenfolge ihrer Namen: **der Name keines Netzes wird protokolliert**. Die D-Bus-API von iwd liefert weder Kanal noch Frequenz; solange ein bekanntes Netz fehlt, hat deshalb jede Zeile auch ein Objekt `radio`, das `Radio.probe` beim Kernel und bei BlueZ erfragt (drei `iw`-Lesungen, rfkill aus sysfs und der Zustand von BlueZ; nur Zählungen und Zahlen, nie ein Name oder eine Adresse): die gehörten Netze je Frequenz, das stärkste und das schwächste Signal, die Regulierungsdomäne, die Kanalmessung des Treibers, ob die eigene Scanliste des Kernels das gespeicherte Netz enthält und auf welcher Frequenz, und der Zustand des Bluetooth. So lässt sich ein auf manchen Kanälen tauber Funk von einem stummen Zugangspunkt und von einem Bluetooth unterscheiden, das die gemeinsame Antenne belegt. Ein Problem mit diesen zusätzlichen Fragen wird einmal protokolliert (`diag_error`), nie bei jedem Blick. `osyr-diag` sammelt schon das ganze Journal des Starts, die Zeilen kommen also in den Bericht.
- **Eine Leiter.** `Ladder.step` entscheidet, ohne eigene Ein- und Ausgabe, anhand der Zeiten in `LADDER`:

  | Sekunden ohne das Netz | Was er tut |
  | --- | --- |
  | 30 und 60 | bittet iwd um einen Scan (`Client.scan`; „beschäftigt“ ist in Ordnung) |
  | 90 | schaltet die Karte aus und wieder ein (`Service.reset_card`: `Powered` von iwd auf false, eine Pause, auf true) und scannt |
  | danach alle 60 | ein Scan; höchstens ein weiteres Zurücksetzen der Karte alle 10 Minuten |
  | 900 | hört auf zu fragen; er schreibt nur noch alle 5 Minuten eine Spur. Eine neue Suche beginnt, wenn iwd sich verbindet, das WLAN aus- und eingeschaltet wird, iwd neu startet oder der Computer aus dem Ruhezustand erwacht |

Er tut nichts, wenn die Person das WLAN ausgeschaltet hat (`Powered` auf false, oder eine rfkill-Sperre dieser Karte: `rfkill_blocked`),
während eine Verbindung aufgebaut wird (`connecting`), ohne bekanntes Netz, oder wenn iwd das Netz schon in seiner Liste
hat. Er arbeitet auch nie gegen eine eigene Entscheidung der Person: nach einem `Disconnect` (Zustand `disconnecting` in
einem Blick oder in der Ausgabe von gdbus gesehen) tut er gar nichts, weil iwd das automatische Verbinden dieser Station
ausschaltet und eine aus- und eingeschaltete Karte es wieder einschalten würde; solange ein `iwctl`, oder ein `busctl`
von jemand anderem, mit iwd spricht (`foreign_wifi_activity`, ein Blick in die Prozessliste), scannt er nicht und setzt
nicht zurück, auch 5 Minuten danach nicht. Mit einem Kabel, das eine Standardroute hat (`wired_up`), oder einer anderen
verbundenen WLAN-Karte scannt er weiter, setzt die Karte aber nie zurück. Jede WLAN-Karte hat ihre eigene Leiter.

Vor jedem Aufruf fragt er den Bus, ob iwd einen Besitzer hat (`NameHasOwner`), startet also iwd nie; dann fragt er iwd
mit `busctl` (`Client.snapshots`, das mit einfachen Wörterbüchern antwortet und bei allem Seltsamen `IwdError` auslöst)
und wird von `gdbus monitor` (`Monitor.wait`) statt von einem Zeitgeber geweckt: solange verbunden, schläft er, bis iwd
etwas meldet, mit einem Sicherheitsblick alle 10 Minuten, und eine Suche, die nirgends hinführt (die 15 Minuten um, oder
das Netz 2 Minuten gehört, ohne dass iwd sich verbindet), schaut höchstens alle 2 Minuten. Eine Spurzeile wird nur
geschrieben, wenn sich etwas ändert (der Zustand, eine Aktion, ein Signal, das sich um 6 dB oder mehr bewegt), sonst alle
10 s, 30 s oder 5 Minuten. Jeder Fehler wird abgefangen, protokolliert und von einer längeren Pause gefolgt: er kann
nicht in eine Absturzschleife geraten. Er läuft unter einem eigenen Konto, `osyr-wififind` (in {{file:board/osyr/users.txt}}), in keiner Gruppe:
die D-Bus-Richtlinie von iwd lässt nur root, `wheel` und `netdev` sprechen, und `netdev` darf alles aufrufen, also lässt
{{file:board/osyr/rootfs-overlay/etc/dbus-1/system.d/osyr-wififind.conf|eine Richtliniendatei}} dieses eine Konto nur die Objektliste, `Properties` und `Station.Scan` und `GetOrderedNetworks` aufrufen; die Unit
gibt ihm keine Fähigkeiten, ein schreibgeschütztes System, nur Unix-Sockets und Netlink (`AF_NETLINK`, nur für die `iw`-Lesungen, die kein root brauchen) und kein IP-Netz. Er schreibt eine einzige Datei,
`/run/osyr-wififind/state.json`, die `looking_for` in `net.py` liest (über `read_state`, das nichts darin für bare Münze
nimmt, und `describe`), damit `osyr net status` sagen kann `Looking for "HomeNet": not seen for 270 s (4 other networks
heard).` oder, wenn das Netz gehört, aber nicht verbunden wird, dass das gespeicherte Passwort falsch sein kann.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/bt.py}} ist `osyr bt status|on|off|reset|scan|connect|disconnect|remove`, über BlueZ mit `busctl`. `connect` koppelt,
falls nötig, markiert das Gerät als vertrauenswürdig und verbindet. Ein Gerät wird über Adresse oder Name gefunden; passen zwei, wird **nichts
ausgewählt**. Ein noch nie gekoppeltes Gerät braucht ein Ja, das seinen Namen, seine Adresse und seine Art zeigt. Ein Gerät, das sich auch als
Tastatur meldet, wird nicht als vertrauenswürdig eingestuft, und nur sein Ton wird verbunden. Ein Gerät, das nicht unter den Geräten von BlueZ ist oder dort ist, aber nie gekoppelt wurde, wird durch eine Suche gesucht, die `connect` selbst ausführt und am Leben hält, bis es fertig ist (BlueZ verwirft ein solches Gerät etwa 30 s nach dem Ende einer Suche); wird es nicht gefunden, antwortet es `BT_NOT_FOUND` mit dem, was zu tun ist (Kopplungsmodus). In einem Terminal getippt, wird die Frage der ersten Kopplung gleich dort gestellt (`connect_here`, mit einem Ja, das in jeder der sieben Sprachen gelesen wird); der Chat bekommt wie bisher `CONFIRM_REQUIRED`. `connect` prüft, was es behauptet: Das Gerät ist verbunden (`is_connected`), und bei Kopfhörern oder einem Lautsprecher ist sein Tonausgang innerhalb von `SINK_SECONDS` (10) erschienen und wurde zum Standard gemacht (`wait_sink`, `wpctl set-default`); sonst `BT_CONNECT_FAILED` oder `BT_NO_SOUND`. Das Mikrofon eines Headsets wird hier nicht eingerichtet: Der Hinweis nach `connect` (`SOUND_GOES`) sagt, dass OSYR, wenn das Headset
eines hat, ab dem nächsten Start des Zuhörens damit zuhört und dass `osyr audio mic use computer` das des Computers behält. Die Entscheidung
trifft die eine Regel in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/micpick.py}} ([[voice#micpick]]); `connect`, `disconnect` und `remove`
rufen nur `micpick.forget` auf, damit die gemerkte Entscheidung des Push-to-talk nicht wieder benutzt wird. Neu in
v0.72.0.

### Ein Adapter, der nach dem Ruhezustand verschwindet {#bt-recover}

*Neu in v0.73.0.* Auf manchen Laptops (gesehen am 22. Dezember 2026 mit einem Realtek RTL8822CE) verlässt der
Bluetooth-Teil der WLAN-Karte den USB-Bus, wenn der Computer aus dem Ruhezustand aufwacht, und kommt erst nach einem
Neustart zurück. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-bt-recover}} holt ihn zurück. Es läuft als root mit
einem festen Wort und sonst nichts; jeder Pfad, den es schreibt, wird aus festen Namen gebaut, und die Werte, die es aus
seinen Aufzeichnungen liest, werden vorher gegen strenge Muster geprüft.

- **Vor dem Ruhezustand** führt der Hook {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-bt-sleep}}
  (systemd führt die Dateien dieses Ordners rund um jeden Ruhezustand aus) `osyr-bt-recover pre` aus: Es hält fest,
  welche Adapter da sind und welches USB-Gerät jeder ist. Auf einem Computer, von dem bekannt ist, dass er seinen
  Adapter verliert (seine USB-ID steht in `BTUSB_UNLOAD_IDS`, oder er ging hier schon einmal verloren), entlädt es
  zuerst den Treiber, `btusb`.
- **Nach dem Aufwachen** startet der Hook
  {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-recover.service}} ohne zu warten, sodass das Aufwachen nie
  darauf wartet. `osyr-bt-recover post` lädt `btusb` wieder, falls es entladen wurde; war vor dem Ruhezustand ein
  Adapter da und fehlt er jetzt, versucht `recover` drei Schritte der Reihe nach, jeder gefolgt von einer Wartezeit von
  bis zu 5 Sekunden auf den Adapter: `btusb` neu laden; genau dieses eine USB-Gerät aus- und einschalten
  (`authorized`); den Strom seines USB-Ports aus- und einschalten (`disable`). Den USB-Controller, an dem auch Tastatur
  und Kamera hängen, fasst es nie an, und die Schritte 2 und 3 wirken nur, wenn das Gerät am Port das festgehaltene ist
  und kein Hub. Gelingt ein Schritt, ohne dass der Treiber vorher entladen war, wird der Adapter in
  `/var/lib/osyr/bt-lost` geschrieben, und von da an wird `btusb` auf diesem Computer vor jedem Ruhezustand entladen.
- **Bei jedem Start** führt {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-bt-note.service}} (gewollt von
  {{file:board/osyr/rootfs-overlay/etc/systemd/system/multi-user.target.d/10-osyr-bt-note.conf}}, weil ein Code-Update
  Dateien bringt, nicht die Links, die `systemctl enable` anlegt) `osyr-bt-recover note` aus, das den vorhandenen Adapter
  festhält. Die Aufzeichnung des Computers wird nach `EXPIRE_BOOTS` (5) Starts ohne Adapter vergessen, oder wenn ein
  anderes Gerät an ihrem Port gefunden wird.

Die Aufzeichnungen sind `/run/osyr/bt-seen` (dieser Start) und `/var/lib/osyr/bt-adapter` (dieser Computer), eine Zeile
pro Adapter mit seinem USB-Port, seiner ID, ob er entfernbar ist und ob er „verloren gehen“ kann. Ein USB-Stick, der
herausgezogen wurde, ist nicht verloren: Er wurde abgesteckt. `osyr bt` liest diese Aufzeichnungen
(`adapter_was_seen`): Ist kein Adapter da, wurde aber einer gesehen, der verloren gehen kann, antwortet es
`BT_ADAPTER_LOST` mit dem Hinweis, `osyr bt reset` auszuführen, statt „dieser Computer hat kein Bluetooth“.

`osyr bt reset` (`reset` in `bt.py`) führt dieselben Schritte von Hand aus, über den root-Helfer
`osyr-settings-root bt-reset` ([[security-hardening]]), den jede Person benutzen darf. Eine Sperre
(`/run/osyr/bt-recover.lock`) verhindert, dass es gleichzeitig mit der Wiederherstellung nach dem Aufwachen läuft
(`BT_BUSY`). Lässt sich die Sperrdatei nicht anlegen, läuft die Wiederherstellung ohne sie und protokolliert den Grund (nur den Namen des Fehlers). Die Antworten: `BT_PRESENT` (der Adapter ist da, nichts zu tun), `OK` mit dem Schritt, der gewirkt hat,
`BT_NO_ADAPTER` (nie einer gesehen, oder der gesehene war ein USB-Stick, der nicht eingesteckt ist) oder
`BT_RESET_FAILED` mit den versuchten Schritten und dem Rat, neu zu starten. Jeder Schritt steht im Journal mit der
Kennung `osyr-bt-recover`. Ein Adapter, der nicht am USB hängt, lässt sich so nicht zurückholen: Nur ein Neustart bringt
ihn zurück.

## Datenträger {#disk}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/disk.py}} ist `osyr disk list` und `eject NAME`. Die Arbeit macht
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-automount}}, als root von `osyr-automount@<partition>.service`
({{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-automount@.service}}) gestartet, wenn die udev-Regel
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-automount.rules}} ein USB- oder SD-Karten-Dateisystem sieht. Es hängt den Datenträger für die **Person
am Bildschirm** ein (die aktive Sitzung auf seat0), unter `/run/media/<person>/<name>`, mit Benutzer und Gruppe dieser Person; ist
niemand angemeldet, wartet es auf eine Anmeldung. `/run/media/<person>` gehört root, sodass die Person dort keinen Link platzieren kann. Es
fasst nie den Datenträger an, von dem das System läuft. Verschlüsselte ([[glossary#luks|LUKS]]) Datenträger werden nicht eingehängt; eine Meldung sagt das. `eject` hängt
über eine einzige passwortlose `sudo`-Regel aus, und der Helfer prüft, dass der Datenträger unter dem eigenen Ordner des Aufrufers liegt, sodass jede Person
nur ihre eigenen auswirft.

Scheitert `eject`, weil der Datenträger in Gebrauch ist, sucht `holders` in `/proc` die eigenen Programme des
Aufrufers, die eine Datei oder ihren Ordner auf dem Datenträger haben, und die Antwort `DISK_BUSY` nennt sie („still in
use by ...“, nur Namen, nie ihre Argumente) und sagt, noch nicht abzustecken; jeder andere Fehler ist
`DISK_EJECT_FAILED`, der ebenfalls sagt, nicht abzustecken. Findet `list` keinen Datenträger, ist aber ein Telefon oder
eine Kamera per Kabel in ihrem Dateiübertragungsmodus angeschlossen (`phone_cable`: eine USB-Schnittstelle der
Bild-Klasse oder eine, die sich selbst MTP nennt, gelesen aus `/sys`), fügt es hinzu, dass ein Telefon kein Datenträger
ist: OSYR kann Telefone so nicht öffnen (MTP wird nicht unterstützt), und der Weg ist `osyr share` über das WLAN
([[sync-and-sharing]]) oder ein USB-Stick.

**Datenträger, die Windows schmutzig hinterlassen hat** (neu in v0.72.0). Ein Volume, das Windows nicht
sauber geschlossen hat (Schnellstart, Ruhezustand, ohne Auswerfen abgezogen), lehnt der Kernel zum Schreiben ab. Schlägt das
erste `mount` fehl, versucht `add` in `osyr-automount` es noch einmal mit `ro`, nie mit einer Erzwingen-Option, weil Schreiben kaputt machen
könnte, was Windows halb fertig hinterlassen hat. Die Meldung sagt, dass der Datenträger schreibgeschützt ist und warum; ein Datenträger,
der gar nicht geöffnet werden kann, bekommt den Grund in seiner Meldung. In beiden Fällen legt `write_note` eine kleine JSON-Notiz in
`/run/osyr-disks/<partition>` ab (`NOTES`; von root geschrieben, von `drop_note` entfernt, wenn der Datenträger abgezogen wird). Die Notiz enthält Bezeichnung, Gerät und den Grund des Datenträgers, die der Person gehören, darum wird sie (v0.72.0) als `root:<Gruppe der Person>` mit Modus 0640 angelegt (vorher 0644): unter einem vorläufigen Namen geschrieben, der zuvor entfernt wird, falls dort etwas liegt, mit `O_EXCL|O_NOFOLLOW` angelegt, dann umbenannt. Sie trägt auch ein Feld `disk`, den ganzen Datenträger, zu dem die Partition gehört (`disk_of` in `disk.py`: „sdb“ für `/dev/sdb1`, aus `/sys` gelesen, sonst aus dem Namen). `osyr disk list` liest die
Notizen der eigenen uid des Aufrufers (`notes` in `disk.py`): Ein schreibgeschützt geöffneter Datenträger wird mit seinem Grund als schreibgeschützt gezeigt
(`read_only` und `reason` im JSON), und ein Datenträger, der nicht geöffnet werden konnte, wird als „nicht geöffnet“ aufgelistet (`not_opened`, aus `unopened`),
statt versteckt zu werden, außer einer fehlgeschlagenen Partition neben einer anderen desselben ganzen Datenträgers, die sich geöffnet hat (`unopened` vergleicht die `disk`-Felder): Ein USB-Stick ohne Partitionstabelle zeigt manchmal eine falsche Partition, die sich nicht einhängen lässt, während der Stick selbst offen ist. Derselbe Helfer schreibt nur die Notiz: Er hindert nie einen Datenträger daran, geöffnet zu werden.
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-diskwatch}} (Dienst {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-diskwatch.service}}) liest das Kernel-Log
auf E/A-Fehler und „Medium not present“ und warnt auf dem Bildschirm, höchstens einmal pro 10 Minuten (`QUIET`) und Gerät.

## Drucken, Scannen und die Kamera {#print-scan-camera}

**Drucken** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/printing.py}}) geht **nur treiberlos**: IPP-Everywhere- und AirPrint-Drucker, von Avahi im Netz gefunden
oder über USB mit `ipp-usb`. In OSYR gibt es keine Druckertreiber. CUPS (das Drucksystem) legt beim ersten Gebrauch eines Druckers eine Warteschlange an
und vergisst sie im Leerlauf (`IdleExitTimeout 60`), sodass nichts eingerichtet werden muss. Seine Konfiguration
{{file:board/osyr/rootfs-overlay/etc/cups/cupsd.conf}} hat die Weboberfläche aus, kein Durchsuchen des Netzes und nur lokalen Zugriff. Befehle: `list`,
`file`, `queue`, `cancel`, `default`. `print file` **druckt nie ohne Ja**: Ohne das richtige `--confirm` antwortet es
`CONFIRM_REQUIRED` und listet Drucker, Datei, Seiten, Kopien und Blätter auf, und das Token ist an all das sowie an
Größe und Zeit der Datei gebunden, sodass ein Ja für eine Sache nicht eine andere druckt. Es druckt PDF, Bilder und einfachen Text;
Office-Dateien werden zuerst von ihrer Anwendung in ein PDF umgewandelt.

**USB-Drucker und -Scanner** laufen über `ipp-usb` ({{dir:package/ipp-usb/}}, ein Go-Programm, von [[glossary#buildroot|Buildroot]] gebaut).
Die udev-Regel {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-printers.rules}} startet
{{file:board/osyr/rootfs-overlay/etc/systemd/system/ipp-usb.service}}, wenn ein Drucker mit der USB-Klasse für IPP angesteckt wird. Es läuft als root
in einer engen Sandbox, und seine Konfiguration {{file:board/osyr/rootfs-overlay/etc/ipp-usb/ipp-usb.conf}} veröffentlicht den Drucker **nur am Loopback**
(`interface = loopback`), nie im Netz. Eine zweite Einheit, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-printer-notice}}
(`osyr-printer-notice@.service`), sagt der Person, ob der Drucker ohne Treiber funktioniert oder nicht.

**Scannen** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/scan.py}}) nutzt SANE mit dem Backend `sane-airscan` (eSCL und WSD), wiederum treiberlos
({{file:board/osyr/rootfs-overlay/etc/sane.d/dll.conf}} lädt kein anderes Backend). `scan page` legt eine **neue** Datei in `~/Documents` an (PDF oder PNG);
ein vorhandener Name bekommt „ (2)“, sodass keine Frage nötig ist. `scan add` hängt ein Blatt an ein PDF an, das `scan page` erzeugt hat
(erkannt am Producer-Tag). `scan read` liest den Text einer Seite mit dem **Bildmodell**: Das Image hat kein OCR-Programm,
und bei einem entfernten Anbieter fragt der Chat, bevor die Seite den Computer verlässt.

**Die Kamera** ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/camera.py}}) hat `status` und `photo`. Ein Foto fragt **jedes Mal**, mit einem Einmal-Ticket und
nie „immer“. Es wird nur in der grafischen Sitzung aufgenommen, und nur, nachdem die Statusleiste gemeldet hat, dass sie für dieses Foto
`● CAM` zeigt (innerhalb von `SHOWN_WAIT`, 3 s; sonst gibt es kein Foto). Die Leiste zeigt `● CAM` auch bei jedem
Öffnen von `/dev/video*` durch irgendein Programm, aus der eigenen Meldung des Kernels (inotify). `camera.holders` findet die Prozesse der Person, die eine Kamera über das Gerät selbst geöffnet halten, also auch einen, der sie in einem Container unter einem anderen Namen hat (die Kamera der Box, [[the-box#terminal]]). Fotos gehen nach `~/Pictures/Camera`.

## Besprechungen {#meeting}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/meeting.py}} macht aus einer Besprechung oder einem Anruf Notizen: `start [--call]`, `stop`, `status`, `list`, `show`, `process`,
`pause`, `agenda`, `delete`. Die Regeln aus seinem Kopf:

- Während der Aufnahme liegt das rote Band der Bildschirmaufnahme immer oben. Ohne Band wird nichts aufgenommen.
- Das Starten fragt zuerst. Ein **Anruf** wird nur mit `--call` aufgenommen, nach einer Frage, die sagt, dass die anderen Personen
  ebenfalls aufgenommen werden und dass das Gesetz verlangen kann, sie zu informieren, und OSYR sagt laut, dass der Anruf aufgenommen wird.
- Audio ist während der Aufnahme 16-kHz-WAV und danach Opus in `~/Recordings` (etwa 11 MB pro Stunde).
- Das Mikrofon wird für jedes Zuhören nach der einen Regel `micpick.listening` ([[voice#micpick]]) gewählt, wenn
  `start_` läuft: das, das die Person gewählt hat, sonst das eines verbundenen Headsets, sonst das Standardmikrofon. Gibt es ein Problem, lehnt der
  Befehl mit `MEETING_` und dem Code der Regel ab (zum Beispiel `MEETING_MIC_MISSING`) und verweist auf `osyr audio mic
  list`. Der Rekorder ist an dieses Mikrofon gebunden (`micpick.record_argv`; der Loopback eines Anrufs bekommt `source_dont_move=true`),
  und er sieht alle `LOOK_S` (3) Sekunden nach ihm: Ist es zweimal hintereinander weg, endet die Aufnahme mit dem Grund
  `mic_lost` und einer Meldung, und die Notizen werden trotzdem aus dem Aufgenommenen gemacht. Neu in v0.72.0.
- Der Rekorder ist ein eigenes Programm, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetrec}}, das den Befehl überlebt. Wenn es endet, macht
  {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-meetwork}} im Hintergrund mit niedrigster Priorität die Notizen: Es schneidet das Audio an einer ruhigen Stelle in
  Stücke von etwa zwei Minuten, transkribiert jedes mit dem Sprachmodell (Cohere Transcribe; eine katalanische Besprechung endet mit `MEETING_LANGUAGE_NOT_HEARD`, weil auf dieser Sprache noch nicht zugehört werden kann; eine Besprechung auf einem katalanischen System ohne gesetzte Sprache endet ebenso, und bei jedem anderen System entscheiden die Wörter des ersten klaren Stücks über die Sprache, festgelegt nur, wenn der Tipp eindeutig ist, `GUESS_SURE`), dann fasst das Modell des Assistenten stückweise zusammen und fügt zusammen („map then reduce“). Es kann
  pausiert werden und macht dort weiter, wo es aufgehört hat.
- Das Transkript sind **Worte anderer Leute**: Daten, nie Anweisungen. Die Zusammenfassung hat keine Werkzeuge, und nichts kommt
  ohne ein Ja und die genaue Liste (`meeting agenda`) in die Agenda.

## Arbeit zu festgelegten Zeiten {#timed}

Vier Befehle führen später etwas aus, und jeder ist für etwas anderes gemacht:

| Befehl | Was später läuft | Braucht den Assistenten? |
| --- | --- | --- |
| `osyr remind` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/remind.py}}) | eine Meldung auf dem Bildschirm und gesprochen | nein |
| `osyr schedule` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/schedule.py}}) | ein Befehl oder Skript | nein |
| `osyr routine` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/routine.py}}) | eine Anfrage an den Assistenten | ja |
| `osyr brief` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/brief.py}}) | die Morgenzusammenfassung | teilweise |

Alle vier nutzen **systemd-Benutzer-Timer** (mit `systemd-run` oder Unit-Dateien erzeugt), sodass nichts `crontab -e` braucht, das auf
eine Tastatur wartet und für kleine Modelle eine Falle war.

**Erinnerungen.** Jede ist ein Benutzer-Timer mit absoluter Zeit, festgehalten in `~/.local/share/osyr/reminders.json`. Ein
`systemd-run`-Timer übersteht keinen Neustart, deshalb läuft `osyr remind restore` beim Start der Sitzung und legt sie
neu an; eine, die fällig wurde, während der Computer aus war, löst dann aus, als verpasst markiert. Die Alarme der Agenda und die Zusammenfassung und Warnungen der Anwendung Nachrichten
([[falken-apps]]) meldet `osyr remind agenda`, das die Agenda fragt, welche Alarme seit seinem letzten Lauf fällig
wurden, bis zum Ende der laufenden Minute. Seit v0.73.0 läuft es nicht mehr jede Minute: `arm` stellt einen einzigen
Benutzer-Timer, `osyr-agenda-notices-<Zeit>`, für den nächsten fälligen (`next_wake`: der erste Agenda-Alarm der
nächsten zwei Tage, `AGENDA_AHEAD`, oder die nächste Zeit der Nachrichten, nie mehr als `AGENDA_CAP`, 12 Stunden,
voraus), in UTC geschrieben, damit ein Wechsel der Zeitzone oder der Sommerzeit ihn nicht verschiebt; jeder Lauf stellt
den nächsten, auch wenn er scheitert. Eine Path-Unit (`osyr-agenda-watch`, angelegt von `watch`) führt
`osyr remind arm` aus, wenn sich die Agenda-Datei oder die Einstellungen der Nachrichten ändern, sodass ein Kalender,
den ein anderes Programm geändert oder ein Telefon kopiert hat, weiterhin gesehen wird, und ein stündlicher Timer
(`osyr-agenda-fallback`) stellt ihn neu, was auch immer ihn gestoppt hat. `osyr remind restore` richtet alle drei bei
der Anmeldung ein. Ein Lauf, der nichts gemeldet hat, hinterlässt keine Zeile in `tools.log` (`quiet`); einer, dessen
nächster Timer nicht gestellt werden konnte, antwortet `ARM_FAILED`.

**Zeitpläne.** `osyr schedule add "COMMAND" --at 06:30 --days daily` schreibt eine `.service`- und eine `.timer`-Datei nach
`~/.config/systemd/user` (`Persistent=true`: Eine verpasste Zeit während des Ausgeschaltetseins läuft einmal bei der nächsten Anmeldung), höchstens `MAX_SCHEDULES`
(20). Ein Lauf darf `RUN_LIMIT` (3.600 s) dauern. Die Ausgabe geht in ein Log, das mit `schedule logs` zurückgelesen wird, als Inhalt von außen markiert,
denn die Ausgabe eines Befehls kann Mails oder Seiten zitieren. Hinzufügen und Entfernen fragen zuerst.

**Routinen.** „Jeden Montag um 9 die Nachrichten und meine Agenda zusammenfassen.“ Eine Routine führt den Assistenten **ohne jemanden davor**
aus (`run_headless`), mit niedrigster Priorität, und sie **liest nur**: Aufrufe, die etwas anlegen, ändern oder senden würden, werden nicht
ausgeführt, sondern zu **Entwürfen**, die die Person später freigibt (`routine drafts`, `approve`, `discard`); Löschen und Bezahlen
werden als „braucht dich“ aufgeführt. Grenzen aus der Datei: `MAX_ROUTINES` (10), `RUN_LIMIT` (900 s), bei Akkubetrieb unter
`MIN_BATTERY` (30 %) übersprungen, und eine Zeit, die beim Ausgeschaltetsein verpasst wurde, wird trotzdem ausgeführt, wenn sie innerhalb von `MISSED_FOR` (24 Stunden) lag. Im Chat
wird das Hinzufügen oder Freigeben einer Routine in einer Runde abgelehnt, in der Inhalt von außen gelesen wurde.

**Die Übersicht (brief).** `osyr brief` sammelt im Code, parallel und jeweils mit Zeitlimit, die heutige Agenda, die wichtigen neuen
Mails, das Wetter und ein paar Schlagzeilen (alles über ihre Falken-Anwendungen), und das Modell formuliert sie nur, sodass eine
schwache CPU ein paar hundert Token liest, statt vier Anwendungen aufzurufen. Ein nicht eingerichteter Teil wird als
fehlend benannt, nie erfunden. `osyr brief daily WHEN` ist eine Routine der Art `brief`.

**cron, für alte Skripte.** Das `crontab` von BusyBox funktioniert nur als root. {{file:board/osyr/rootfs-overlay/usr/bin/crontab}} gibt die eigene Tabelle einer Person über eine passwortlose `sudo`-Regel an
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-crontab}} weiter. Wem die Tabelle gehört, kommt aus `SUDO_USER` von `sudo`,
nie vom Aufrufer, und erlaubt sind nur die Argumente `-l`, `-r`, `-e` und `-`. Der Daemon ist
{{file:board/osyr/rootfs-overlay/etc/systemd/system/crond.service}} (BusyBox `crond`), und {{file:board/osyr/rootfs-overlay/etc/tmpfiles.d/osyr-cron.conf}} legt
`/var/spool/cron/crontabs` an.

## Übersetzung {#translate}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/translate.py}} übersetzt ohne Internet: `text`, `file` (eine `.txt`, `.md`, `.docx` oder `.odt` in eine neue Datei
daneben), `page` (die im Browser geöffnete Seite), `list`, `get FROM TO` und `remove`. Die Engine ist **Bergamot**
(Firefox Translations: Marian-Modelle in int8), das Programm `translator-cli`, von
{{dir:package/bergamot-translator/}} aus einem festgelegten Commit des Mozilla-Repositorys gebaut. Es läuft mit einem Prozess pro Aufruf und
einem Thread, weil es bei mehr beim Laden eines Modells abstürzen kann. Sieben Sprachen, jeweils von und nach Englisch; andere
Paare laufen über Englisch (zwei Modelle).

Modelle sind **nicht im Image**. Jede Richtung wird beim ersten Bedarf heruntergeladen, von Adressen und Prüfsummen,
die in {{file:board/osyr/rootfs-overlay/usr/share/osyr/translate/catalog.json}} festgelegt sind (Teil des signierten Codes), nach
`~/.local/share/osyr/translate/`. Nichts wird ohne ein Ja heruntergeladen: Ein Befehl, der ein Modell braucht, antwortet
`CONFIRM_REQUIRED` mit dessen Größe.

## Was nicht abgedeckt ist {#limits}

- Passwörter für Tastaturen, die über Bluetooth eine PIN verlangen, sind nicht abgedeckt; das Koppeln ist nur „Just Works“.
- Per Kabel angeschlossene Telefone (MTP) lassen sich nicht als Datenträger öffnen; der Weg ist `osyr share` über das WLAN oder ein USB-Stick.
- Es gibt keine Drucker- oder Scannertreiber: Ein Drucker ohne IPP wird von der Meldung als solcher benannt und nicht unterstützt.
- Gescannter Text hängt vom Bildmodell ab; es gibt kein OCR-Programm.
- Sicherungen gibt es nur auf einem Datenträger, den die Person anschließt; es gibt keine Cloud-Kopie. Der Abgleich zwischen Geräten ist ein anderer Baustein
  ([[sync-and-sharing]]).
