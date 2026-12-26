---
id: osyr-cli
title: Der Befehl osyr und seine JSON-Antworten
short: Der Befehl osyr
summary: Ein Befehl für die Person und den Assistenten: wie cli.py an jeden Bereich weiterleitet, die Form des Ergebnisses, das jeder Befehl liefert, Hilfe für das Modell und die Spur, die jeder Lauf hinterlässt.
commit: 3de4f73d
---

## Warum es diesen Baustein gibt {#why}

OSYR ist für ein kleines lokales Modell gebaut. Ein Modell mit wenigen Milliarden Parametern befolgt gut ein festes Rezept und liest schlecht die freie Ausgabe von Linux-Werkzeugen: `nmcli`, `iw`, `lsblk` und `systemctl` geben alle unterschiedlich aus, und ein Fehler beim Lesen ist eine falsche Aktion. Die Antwort des Projekts (siehe [[start-here]]) ist, das System an das Modell anzupassen: dem ganzen System **einen Befehl, `osyr`**, zu geben, dessen Antworten immer dieselbe Form haben.

Derselbe Befehl wird von der Person in einem Terminal benutzt. Eine Person, die `osyr net status` tippt, und der Assistent, der es ausführt, bekommen also dasselbe Programm, dieselben Prüfungen und, mit `--json`, dieselben Felder. Dieses Kapitel erklärt, wie dieser Befehl zusammengesetzt ist: wie er den richtigen Code für einen Befehl findet, wie jede Antwort aussieht, wie die Hilfe für das Modell funktioniert und die paar kleinen Helfer, die jeder Befehl teilt. Was jeder Befehl innen tut, gehört zum Kapitel seines Bereichs; die vollständige Liste steht in [[commands]].

## Von der Tastatur zu einem Befehl {#dispatch}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr}} hat elf Zeilen. Es benennt den Prozess `osyr` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}}), legt `/usr/lib/osyr` auf den Importpfad und ruft `main()` aus {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#main}} auf. Alles andere ist ein Python-Paket, `osyr`, in `/usr/lib/osyr/osyr/` (die `__init__.py` des Ordners ist eine einabsätzige Beschreibung des Vertrags).

### Bereiche und `register` {#register}

Ein **Bereich** (*space*) ist das erste Wort nach `osyr`: `net`, `ui`, `files`, `update` ... Jeder Bereich ist ein Modul (oder ein kleines Paket), und jedes Modul hat eine Funktion `register(sub)`. Sie fügt dem Hauptparser mit `sub.add_parser(name, help=...)` ihren eigenen Unterparser hinzu, fügt ihre Unterbefehle und Optionen hinzu und hängt mit `set_defaults(func=...)` die Funktion an, die jeden ausführt. `ui` ist ein gutes Beispiel: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/ui.py#register}} registriert `brightness`, `keyboard`, `clock` und `screenshot` selbst und bittet `idle`, `theme` und `display`, ihre hinzuzufügen ([[desktop]]). Er fügt außerdem `ui restore` hinzu, einen Befehl, der der Person allein gehört: Er wird weggelassen, wenn der Parser im Chat gebaut wird (`PERSON_COMMANDS` in `ui.py` oder `OSYR_CHAT_SESSION`).

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#build_parser}} ist die eine Stelle, an der die Liste der Bereiche existiert. Sie importiert jedes Modul und ruft dessen `register` auf, in einer festen Liste (fast alphabetisch); `people` ([[people-and-homes]]) wird getrennt geladen, und nur, wenn seine Datei existiert (ein Fehler darin wird nicht versteckt). Der Parser ist **argparse** aus der Standardbibliothek von Python, in eine kleine Klasse, `Parser`, verpackt, deren `error()` `UsageError` auslöst, statt auszugeben und zu beenden. So kann der Chat des Assistenten fragen „ist dieser Befehl gültig?“, ohne dass der Parser auf den Bildschirm schreibt.

:::note
`--json` wird an jeder Position akzeptiert (`osyr net status --json`). `main` nimmt es vor dem Parsen aus der Argumentliste heraus, sodass kein Befehl es deklarieren muss.
:::

### Einen Befehl ausführen {#main}

`main(argv)` tut der Reihe nach Folgendes:

1. Baut den Parser und entfernt `--json`.
2. Prüft, ob das erste Wort eine **Falken-Anwendung** ist (`falken_app`): ein Wort, das keiner der eigenen Bereiche von osyr ist, aber der Name einer installierten Anwendung, wie in `osyr notes list`. Diese Befehle stehen nicht im Parser; jede Anwendung deklariert ihre eigenen, und `falkencli.run` behandelt sie ([[falken-apps]]). Ein eigener Bereich von osyr gewinnt immer gegen eine Anwendung mit demselben Namen.
3. Sonst parst es die Argumente. Ein Fehler wird zum Ergebnis `USAGE` mit dem Hinweis „Run: osyr --help“ (Ausführen: osyr --help).
4. Führt die Funktion des Befehls aus, `args.func(args)`, die ein `Result` zurückgibt (unten).
5. Löst etwas eine Ausnahme aus, ist die Antwort trotzdem ein Ergebnis, `INTERNAL_ERROR`, mit dem Hinweis „A fault in OSYR itself, not something to try again“ (Ein Fehler in OSYR selbst, nichts, was man erneut versuchen sollte) und der Zeile, die sagt, wie man ihn meldet. Strg+C endet mit Exit-Code 130. Eine Art Fehler ist kein Fehler von OSYR: Ein `OSError` über eine Datei oder einen Ordner mit einer der Fehlernummern in `FILE_ERRNOS` (schreibgeschützter Datenträger, keine Berechtigung, voller Datenträger, kein solcher Ordner ...) wird zum Ergebnis `FILE_ERROR`, mit dem Ort und dem Grund in einfachen Worten aus `why_not` (`_WHY` in `result.py`), weil es das Problem der Person ist. Ein Befehl, der es besser weiß, hat schon in seinen eigenen Worten geantwortet (wie `osyr passwords export` es mit `CANNOT_WRITE` tut), dies ist also das Netz darunter; der Ort wird trotzdem als Absturz aufgezeichnet, damit ein Befehl gefunden wird, der es hätte abfangen sollen.
   Welcher `OSError` zählt, entscheidet `persons_file_error` in `cli.py`: Datenträgerfehler (`DISK_ERRNOS`: schreibgeschützt, voll, keine Berechtigung, Ein-/Ausgabe) zählen immer, wenn sie eine Datei nennen,
   „keine solche Datei“ und Ähnliches aber nur bei einem vollständigen Pfad außerhalb von OSYRs eigenen Orten (`SYSTEM_PLACES` und die `osyr`-Ordner der Person); ein Fehler beim Starten eines Programms oder eine fehlende eigene Datei von OSYR
   bleibt `INTERNAL_ERROR` ([[glossary#file-error]]).
   (Neu in v0.72.0.)
6. **Hinterlässt eine Spur** (`trace.record`) mit den Worten des Befehls, seinem Ergebniscode und wie lange er dauerte. Nie seine Argumente oder seine Antwort. Spuren sind das, was der Problembericht sammelt ([[diagnostics]]). Zwei Ausnahmen zeichnen nur Fehler auf: `clipboard record`, das bei jedem Kopieren läuft, und ein Ergebnis, das als `quiet` markiert ist (seit v0.73.0: eine ok-Antwort, die nichts getan hat, etwa der Lauf der Erinnerungen durch einen Timer, die nichts zu sagen hatten, `remind.py`).
7. Gibt das Ergebnis aus und endet mit 0 (`ok`) oder 1.

## Die Form jeder Antwort: Result {#result}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/result.py#Result}} ist das Einzige, was ein Befehl zurückgibt. Seine Felder:

| Feld | Bedeutung |
| --- | --- |
| `ok` | wahr oder falsch |
| `code` | ein stabiler Code auf Englisch, `OK` oder ein Fehler wie `NET_NO_LINK`; danach richten sich Skripte und das Modell |
| `data` | nur, was nötig ist, als kleines Dictionary |
| `hint` | der vorgeschlagene nächste Schritt, eine Zeile |
| `confirm` | ein Token, gesetzt, wenn der Befehl etwas Zerstörerisches verweigert, bis es bestätigt ist |
| `text` | dieselbe Antwort für eine Person (nicht Teil des JSON) |
| `say` | bei der Antwort einer Anwendung ein Satz, der gesprochen werden soll (nur dann zum JSON hinzugefügt, wenn gesetzt) |
| `quiet` | eine ok-Antwort, die keine Zeile in der Spur hinterlässt (nicht Teil des JSON) |
| `trace` | zusätzliche Zählwerte und feste Wörter für die Spurzeile (nie der Inhalt) |

`emit(as_json)` gibt es aus. Mit `--json` ist die Zeile `{"ok", "code", "data", "hint", "confirm"}` (plus `say`). Ohne es bekommt eine Person den `text` oder `ERROR <Code>`, wenn keiner da ist, dann den Hinweis; ein Fehler geht auf die Standardfehlerausgabe. `fail(code, hint, data, text)` ist der kurze Weg, ein fehlgeschlagenes Ergebnis zu bauen. `REPORT` ist ein gemeinsamer Satz („the user types /report in the chat, or runs osyr-diag“, der Benutzer tippt /report im Chat oder führt osyr-diag aus), den Hinweise nach einem Fehler anhängen, damit das Modell weiß, dass es die Diagnose nicht selbst ausführen darf.

:::why
Zwei Regeln halten das Modell aus Schwierigkeiten heraus. Der **Code** ist stabil und dokumentiert, sodass ein Rezept sagen kann „bei `NET_NO_LINK` tu X“, statt Worte zu parsen. Der **Hinweis** legt den nächsten Schritt in die Antwort, sodass das Modell ihn sich nicht merken muss. Ein Hinweis ist auch eine Anweisung, der das Modell folgen wird, deshalb werden Hinweise sorgfältig geschrieben.
:::

### Etwas Zerstörerisches bestätigen {#confirm}

Ein Befehl, der etwas löscht, ersetzt oder sendet, tut es nicht beim ersten Mal. Er gibt `ok: false`, den Code `CONFIRM_REQUIRED` und ein einmaliges Token in `confirm` zurück, mit der Frage im Hinweis (zum Beispiel in `files.py`, `archive.py`, `box.py`, `ai.py`). Der Befehl läuft erst, wenn er erneut mit `--confirm <Token>` aufgerufen wird. Im Chat fügt der Chat `--confirm` selbst hinzu, nachdem die Person ja gesagt hat; ein vom Modell geschriebener Befehl, der schon `--confirm` oder `--elevated` trägt, wird mit `USAGE` abgelehnt (in `osyr-chat`; siehe [[guards]]).

## Hilfe für das Modell: help_for und validate {#help}

Die festen Anweisungen des Assistenten nennen die Befehle, können aber nicht jede Option jedes Befehls enthalten. Also fragt der Chat `cli.py` nur bei Bedarf nach Hilfe:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#validate}} sagt, ob ein Befehl existiert und sich parsen lässt, und gibt sonst den Fehler zurück. Der Chat ruft es auf, bevor er die Person bittet, einen Befehl zu genehmigen, sodass niemand zu einem Befehl gefragt wird, der nicht existiert, und das Modell den Fehler bekommt, um sich zu korrigieren. Bei einer Falken-Anwendung akzeptiert es den Befehl: Die Anwendung prüft ihre eigenen Argumente.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_request}} sagt, ob die Worte eine Bitte um Hilfe sind (`screen record --help`). Es zählt nur, wenn jedes Wort vor `--help` der Name eines Befehls ist: In `box run du -h x` gehört das `-h` zu `du`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py#help_for}} schreibt diese Hilfe: eine Usage-Zeile, die Unterbefehle und die Optionen, jeweils mit dem Hilfetext des Parsers, bei 1.500 Zeichen abgeschnitten. Es versteckt, was das Modell nicht sehen darf: Optionen, deren Name auf `HIDDEN_OPTION` passt (`password`, `key`, `secret`, `token`, `insecure`, `yes`, `confirm`, `elevated`), und die Schritte, die das System von selbst ausführt (ein Hilfetext, der mit `(at boot)`, `(emergency` oder `(desktop start)` beginnt, oder unterdrückt ist). Der eigene Befehl des Maintainers (`release`, in `UNLISTED` in `cli.py`) steht für niemanden in einer Usage-Zeile, Auswahlliste oder Hilfe: Man erreicht ihn nur, indem man ihn eintippt. Die Shell-Vervollständigung bietet ihn weiterhin an.

Der Chat benutzt diese drei in `osyr-chat` (die `osyr_cli`-Aufrufe, siehe [[assistant]]); der Name des Werkzeugs in der Spur wird von `command_words` gebildet, das nur Namen von Unterbefehlen behält, nie ein Argument.

## Hilfe für Menschen und für das Modell: help.md {#doc}

Eine Datei enthält die Benutzerdokumentation, {{file:board/osyr/rootfs-overlay/usr/share/osyr/help.md}}. Sie ist Markdown: Jeder `##`-Abschnitt ist ein Thema. Drei Programme lesen sie:

- {{file:board/osyr/rootfs-overlay/usr/bin/osyr-help}} (Super+F1 in [[glossary#sway|sway]]) zeigt sie in einem Terminal, farbig, über `less`; mit `--plain` gibt es sie schlicht aus.
- Die Hilfeseite der Website wird daraus von `scripts/render-web.py` gemacht.
- `osyr doc` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/doc.py}}) durchsucht sie, für den Assistenten und die Person.

`osyr doc` ohne Worte listet die Themen. Mit Worten bewertet `doc` jeden Abschnitt (`score`): Worte, die im Titel stehen, zählen dreifach, Worte im Text einfach, und eine versteckte Zeile `<!-- search: ... -->` am Ende eines Abschnitts fügt weitere Worte hinzu (andere Ausdrucksweisen, auf Spanisch und in anderen Sprachen), die nie gezeigt werden; findet sich die ganze Frage als Wortfolge in diesen Worten, kommen zwei weitere hinzu. Es gibt die besten zwei Abschnitte zurück, insgesamt bei `MAX_CHARS` = 3000 Zeichen abgeschnitten. Passt nichts, ist der Code `DOC_NOT_FOUND`, und der Hinweis sagt, das zu sagen und keine Schritte zu erfinden.

### Versionen: `osyr doc changes` und `osyr version` {#version}

`osyr doc changes [vX.Y.Z]` liest {{file:board/osyr/rootfs-overlay/usr/share/osyr/changes.md}}: ein `##`-Abschnitt pro Version. Die Datei ist eine Klartextkopie des Änderungsprotokolls der Website, geschrieben von {{file:scripts/changes-md.py}}, das die neuesten `KEEP` = 6 Versionen behält (`tests/doc_cases.py` schlägt fehl, solange sich die beiden unterscheiden). Der erste Abschnitt ist die Version des installierten **Codes**, weil die Datei mit einem Code-Update ankommt.

`osyr version` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/version.py}}) gibt die Version, den Commit und das Datum des Builds, den System-Slot (A oder B, [[boot-and-slots]]), den Commit des letzten Code-Updates und das KI-Modell aus. Die Version, die es zeigt, ist `newest()` aus `changes.md`, mit der `build-info` des Images als Ersatz. `osyr version --sync` (in der Hilfe versteckt) wird bei jedem Start von `osyr-version-sync.service` als root ausgeführt: Es schreibt diese Version nach `/etc/osyr/build-info` und `/etc/os-release`, damit beide nach einem Code-Update oder einem Rollback stimmen ([[updates]]).

## Kleine Helfer, die jeder Befehl teilt {#helpers}

| Datei | Was sie liefert |
| --- | --- |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/yesno.py}} | `yes()`, `no()` und `always()`: eine getippte Antwort auf eine Frage in den sieben Sprachen (`y`, `sí`, `oui`, `ja`, `sì`, `sim` ...). Eine leere Antwort ist der Standard der Frage. Geschrieben, nachdem „oui“ und „ja“ als Nein genommen wurden. `typed()` stellt die Frage eines Befehls anstelle von `input()`: Nur Tasten, die nach der Frage gedrückt werden, zählen, und ein eingefügter Text wartet auf Enter. Kommen weiter Tasten an, ist die Antwort `stuck` (leer, oder „n“, wo der Standard Ja ist) |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/term.py#read_password}} | liest ein Passwort und zeigt ein `*` pro Zeichen; Rücktaste und Strg+U funktionieren. Was vor der Abfrage getippt oder eingefügt wurde, wird verworfen, und hören die Tasten nicht auf, wird gewartet, bis Ruhe ist (v0.76.0), sodass ein einziges Einfügen nicht ein Passwort und seine Wiederholung beantworten kann |
| {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/procname.py#own}} | gibt dem Prozess in `ps`, `pgrep` und `top` einen eigenen Namen, damit `pkill python3` nie den Assistenten oder OSYRs Dienste beendet |

`procname.own` schreibt den kurzen Namen des Kernels (`/proc/self/comm`, 15 Bytes) und dann die Befehlszeile in den eigenen Speicher des Prozesses (`/proc/self/mem`), ohne zusätzliches Paket. Gelingt es nicht, lässt es den Namen, wie er war: Es kann nie verhindern, dass ein Programm startet.

## Tab-Vervollständigung {#completion}

In einem Terminal vervollständigt Tab die `osyr`-Befehle. Die Wörter kommen vom eigenen Parser des Befehls: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/completion.py}} geht durch `build_parser()` und gibt für jede Ebene ihre Unterbefehle und Optionen an, und Dateinamen nur dort, wo ein Argument eine Datei nimmt (nach seinem Namen: `file`, `path`, `folder`...). Optionen, die ein Geheimnis tragen oder eine Frage überspringen, und die Schritte beim Start bleiben weg, wie in der Hilfe des Assistenten (`cli.HIDDEN_OPTION`). Die Wörter sind **statisch**: Nichts wird aus dem Tresor, den Dateien oder dem System gelesen, wenn Tab gedrückt wird, es ist also sofort da und kann kein Geheimnis verraten.

{{file:scripts/gen-osyr-completion.py}} schreibt das Ergebnis als eigenständiges bash-Skript, {{file:board/osyr/rootfs-overlay/usr/share/osyr/osyr-completion.bash}} (das Image hat die eingebaute Vervollständigung von bash, aber nicht das Paket bash-completion), und `--check` schlägt fehl, wenn die ausgelieferte Datei nicht das ist, was der Parser jetzt liefert. Die `.bashrc` der Person lädt sie ([[install-and-first-start]]). `tests/completion_cases.py` lässt echte Vervollständigungen in bash laufen.

## Was das leistet und was nicht {#limits}

- Der Vertrag ist für alle Befehle derselbe, aber jeder Befehl füllt `data`, wie er es braucht; die Seite [[commands]] des Leitfadens listet die Befehle, nicht die Felder.
- Die Hilfe für das Modell (`help_for`) ist eine Bequemlichkeit, keine Sicherheitsmaßnahme: Was das Modell ausführen darf, entscheiden die Wächter ([[guards]]).
- `osyr doc` findet Abschnitte über gemeinsame Worte, nicht über Bedeutung, ein Thema braucht also die Worte, die Menschen benutzen (dafür sind die versteckten `search:`-Zeilen da).
