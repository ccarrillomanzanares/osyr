---
id: guards
title: "Wächter: was der Assistent ausführen darf und welche Fragen er stellt"
short: Wächter & Fragen
summary: Der feste Code zwischen dem Modell und dem System: der Shell-Klassifizierer, die geschützten Orte, die Frage Ja/Immer/Nein, Administratorbefehle und der Weg zurück bei den Datei-Werkzeugen.
commit: be28ecde
---

## Warum es diesen Baustein gibt {#why}

Der Assistent ist ein kleines Sprachmodell. Er ist nützlich, weil er Befehle ausführen kann, und aus demselben Grund gefährlich: Er kann eine Bitte falsch verstehen, einen schädlichen Befehl von einer gelesenen Webseite übernehmen oder sich einfach irren. Deshalb stellt OSYR **festen Code** zwischen das Modell und das System. Das Modell schlägt vor; dieser Code entscheidet, und die Person hat das letzte Wort. Kein Teil dieser Entscheidung wird vom Modell getroffen, und das Modell kann sie nicht ändern.

Der Code hat drei Aufgaben:

1. Jeden Shell-Befehl vor der Ausführung **klassifizieren**: durchlassen, die Person fragen oder ablehnen.
2. **Orte schützen**: Schlüssel, Passwörter, OSYRs eigene Dateien und die bei der Anmeldung gelesenen Dateien werden nie stillschweigend berührt.
3. **Einen Weg zurück offenhalten**: Dateien, die der Assistent schreibt, werden vorher gesichert, und `osyr files undo` stellt sie wieder her.

:::why
Der Klassifizierer ist eine Liste von Mustern, und eine Liste lässt sich umgehen. Er schützt vor den *Fehlern* des Modells; er ist keine Mauer gegen einen entschlossenen Angriff. Sein eigener Kopf sagt das ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}}). Die wirklichen Grenzen kommen von anderswo: Die Shell läuft als die Person, nie als root; root braucht `sudo` und das Passwort der Person; und das Basissystem wird durch Updates als Ganzes ersetzt ([[security-hardening]]). Die eine Regel, die die Liste sicher benutzbar macht, lautet: **Was der Klassifizierer nicht versteht, wird nachgefragt, nie durchgelassen.**
:::

## Wo es läuft {#where}

Alles beginnt in `run_shell` in {{file:board/osyr/rootfs-overlay/usr/bin/osyr-chat#run_shell}}, der Funktion hinter dem Werkzeug `shell` des Assistenten ([[assistant]]). Der Reihe nach:

1. `shellguard.classify()` gibt ein Urteil.
2. Eine Sperre wird dem Modell als Fehler mit einem Hinweis zurückgegeben; nichts läuft.
3. Würde der Inhalt einer Datei an einen entfernten Anbieter gehen, wird die Person zuerst gefragt.
4. Ein Urteil „confirm“ wird gegen die gespeicherten Berechtigungen geprüft; passt keine, wird die Person gefragt.
5. Benutzt ein Teil des Befehls `sudo`, wird das Passwort geprüft (`security.verify`).
6. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py#run}} führt den Befehl aus.
7. Jede Anfrage wird in eine Audit-Zeile geschrieben (`audit` in `shell.py`): Befehl, Klasse, Antwort, Exit-Code.

Die Audit-Datei ist `~/.local/state/osyr/shell.log`. Sie bleibt auf dem Computer, und `osyr-diag` sammelt sie nicht ein.

## Der Klassifizierer {#classifier}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#classify}} nimmt den Befehlstext, den aktuellen Ordner und den Home-Ordner und gibt ein Dictionary zurück. Seine `class` ist eines von drei Wörtern:

| Klasse | Bedeutung | Was der Chat tut |
| --- | --- | --- |
| `pass` | es liest nur | führt es ohne Nachfrage aus |
| `confirm` | es ändert etwas oder lässt sich nicht analysieren | fragt die Person |
| `block` | nie ausführen | führt es nicht aus; sagt dem Modell, warum |

Eine Sperre hat auch einen `code`, damit das Modell weiß, was als Nächstes zu tun ist: `BLOCKED` (gefährlich), `INTERACTIVE` (braucht eine Tastatur), `USE_OSYR_TOOL` (das Werkzeug `osyr` statt der Shell benutzen), `USER_ONLY` (nur die Person darf es tun), `TOO_WIDE` (es würde einen ganzen Ordner mit einem versteckten Ort darin lesen) und `USE_OTHER_COMMAND` (`dmesg`, das hier für gewöhnliche Konten gesperrt ist: Der Hinweis nennt `journalctl -k`). Das Dictionary listet außerdem die Dateien, deren Inhalt das Modell erreichen würde (`reads`), ob `sudo` benutzt wird (`root`), Anmeldedateien, die es schreiben würde (`login`), und Namen, die es ins Netzwerk senden würde und die die Person nicht getippt hat (`sends`).

### Die Schichten {#layers}

`classify` arbeitet in Schichten, von billig und streng zu detailliert:

1. **Form des Textes.** Mehr als 4.000 Zeichen oder ein Zeichen, das auf dem Bildschirm nicht erscheint (ein Wagenrücklauf, ein Steuerzeichen, Textrichtungsmarken), wird gesperrt: Solche Zeichen könnten einen Teil des Befehls in der Frage verbergen, die die Person liest.
2. **Rohe Muster** (`RAW_BLOCK`): eine Fork-Bombe, von `curl` oder `wget` in eine Shell oder einen Interpreter geleiteter Code und OSYRs eigene Kontroll-Sockets werden gesperrt, wo auch immer sie im Text vorkommen.
3. **Lexing** (`lex`, `scan`): Der Text wird so in einfache Befehle zerlegt, wie bash es täte, mit seinen Anführungszeichen, Backslashes, `&&`, `|` und Umleitungen. Klammerwörter wie `a{b,c}` werden aufgelöst (`braces`). Ersetzungen (`` ` ``, `$(`), Here-Documents und Schleifen machen den Befehl **undurchsichtig**: Er lässt sich nicht lesen, also fragt es. Nennt ein undurchsichtiger Befehl außerdem einen versteckten Ort oder sieht er wie ein Formatieren einer Festplatte, eine root-Shell oder `rm -rf /` aus, wird er stattdessen gesperrt.
4. **Jeder einfache Befehl** (`classify_simple`): führendes `sudo`, `env`, `nice`, `timeout` und Variablenzuweisungen werden abgeschält (`strip_wrappers`; `sudo` setzt `root`; eine Zuweisung, die keine Sprach- oder Terminal-Einstellung ist, lässt den Befehl fragen). Dann eine lange Kette von Prüfungen, darunter: Editoren und andere Programme, die eine Tastatur brauchen; Shells mit `-c` (der innere Befehl wird klassifiziert); Befehle für Personen und Synchronisation, `osyr-diag`, `osyr-tabkey` (das Programm hinter Super+Links und Super+Rechts, das in den Browser tippt) und die Kamera und Bildschirmfreigabe des Anrufs (`USER_ONLY`); das Ausführen von `osyr release sign` oder seines Skripts sowie `ssh-keygen -Y sign` (`USER_ONLY`; das Lesen des Skripts wird nicht abgelehnt); `osyr` selbst (es geht über das Werkzeug `osyr`); Paketmanager (OSYR hat kein `apt`; der Hinweis sagt, `/update` und die Box zu benutzen, [[the-box]]); die Zwischenablage und der Bildschirm (jedes hat ein eigenes Werkzeug); Festplatten, Boot und `cryptsetup`; `kill`; `systemctl`; [[glossary#setuid|setuid]]-Bits; Archive, Drucken, Scannen, PDF-Formulare und das Öffnen einer Datei (auf die `osyr`-Werkzeuge umgeleitet).
5. **Schreibvorgänge** gehen durch `check_write` (nächster Abschnitt).
6. **Lesevorgänge.** Nur ein Befehl, von dem bekannt ist, dass er liest, kann `pass` erhalten: einer auf der Liste der Leser (`READERS`, mit den genauen Optionen, die in `OPTIONS` sicher sind), oder eines der einzeln geprüften Programme (`find`, `sed`, `awk`, `journalctl`, `git`, `systemctl status`, `ip`, eine `tar`-Auflistung ...). Eine unbekannte Option, ein Pager mit Optionen, `find -exec`, `sed` oder `awk` mit einem Skript, das etwas schreiben oder ausführen könnte, ein Lesen eines Geräts: Alles wird zu `confirm`, und ebenso jedes Programm, von dem nicht bekannt ist, dass es nur liest.
7. **Die ganze Zeile.** Das schlechteste Urteil der einfachen Befehle gewinnt. Ein `&` im Hintergrund, mehrere Zeilen, ein von einem Pfad gestartetes Programm (`./ls`) oder eine unbekannte Variable senken `pass` ebenfalls auf `confirm`.

Eine Sperre ist auf einen echten Fehler vom 21. Dezember 2026 abgestimmt: Auf die Frage „ist Firefox installiert?“ führte das Modell `which firefox` aus, fand nichts und versuchte, ihn zu installieren. Der Browser von OSYR ist OSYR Browser, aus dem Code von Firefox gebaut und nicht im PATH der Shell ([[the-box#other-browser]]). Darum werden ein Befehl namens `firefox` (oder `mozilla-firefox`, `firefox-esr`, `osyr-browser`) sowie `which`, `dpkg`, `apt`, `snap` und Ähnliche, wenn sie ihn nennen, mit `USE_OSYR_TOOL` und `FIREFOX_HINT` gesperrt; dieser sagt, man öffne ihn mit dem Browser-Werkzeug und installiere keinen anderen. Derselbe Hinweis kommt hinzu, wenn `osyr` in der Shell ausgeführt wird, um ihn zu installieren oder zu suchen, und auch, wenn der Befehl nach `exec`, nach `env` mit Optionen oder nach einer Umleitung in eine Datei steht (`firefox_led`).

### Signale, die Stimme und der Desktop {#signals}

Seit v0.71.0 ist der Assistent aus jedem Fenster erreichbar ([[voice-anywhere]]), und der Chat nimmt Worte, die per Push-to-talk ankommen, als die der Person. Drei Arten von Zeilen könnten das fälschen, deshalb entscheiden `signal_check` und seine Nachbarn in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} sie, wenn die Zeile geprüft wird:

| Die Zeile | Was geschieht |
| --- | --- |
| ein Signal an den Chat oder einen Prozess um ihn (`kill`, `pkill`, `killall` mit Nummer, Name oder Muster; `skill`, `snice`) | abgelehnt, `SIGNAL_REFUSED`: `protected_pids` betrachtet den Chat selbst, den in seiner Pid-Datei genannten Chat, ihre Eltern und ihre Kinder |
| ein Signal, dessen Ziel erst beim Ausführen der Zeile gewählt wird (`kill $X`, `kill $(pgrep ...)`, `xargs kill`, `find -exec kill`, eine Schleife) oder ein Ziel, das keine einfache Zahl ist (`+PID`, eine Zahl mit Leerzeichen) | abgelehnt, `SIGNAL_REFUSED` |
| eine Zeile, die `FALKEN_FRONT` oder `FALKEN_STAY` setzt | abgelehnt: Das sind die eigenen Einstellungen des Chats für die Anwendungen, die er ausführt ([[voice-anywhere#away]]) |
| `osyr-voice` in jeder Form (auch über `setsid`, `env`, `bash -c` oder ein Muster, das es nennen kann) | abgelehnt, `USER_ONLY`: Die Sprachtasten gehören der Person |
| `swaymsg`, `i3-msg` oder `sway` mit `exec` | abgelehnt, `USE_OSYR_TOOL`: Es würde ein Programm außerhalb jeder Prüfung starten |
| `kill NUMBER` eines anderen Prozesses | gefragt, mit den Worten „it stops or signals a process; a signal to the assistant's own chat could make it take words as yours“ (`SIGNAL_SAYS`) |
| ein Tipp-Programm (`wtype`, `ydotool`, `xdotool`...) | gefragt: Es tippt oder klickt in die Fenster, als wäre es die Person |
| Code eines Interpreters oder ein Skript (`python3 -c`, `bash script.sh`) | gefragt, mit den Worten „it runs code that can do anything you can“ (`RUNS_CODE`) |

Die Dateien der Stimme (der Posteingang, die Aufnahme, die Pid-Datei des Chats) liegen im versteckten Laufzeitordner, sodass eine Zeile, die sie schreibt oder liest, von den Zonen unten abgelehnt wird ([[voice#ptt]]).

Zwei weitere Ablehnungen, beide `USE_OSYR_TOOL`, schützen die Frage nach einer Seite des Browsers ([[assistant#after-firefox]]). Die Verbindung des Browsers bedient einen von der Person getippten Befehl ohne Frage und ein Programm des Assistenten nur mit dem, was die Person erlaubt hat. Darum darf eine Zeile die Variablen, die sagen, dass sie vom Assistenten kommt, weder setzen noch leeren noch entfernen (`OSYR_CHAT_SESSION`, `FALKEN_ASSISTANT`, `FALKEN_CALLER` und die übrigen aus `MARKS`), und `osyr` wird nie über ein Programm außerhalb des Zauns oder ein von der Zeile selbst erzeugtes Terminal gestartet (`systemd-run`, `dbus-send`, `tmux`, `script`, `at`, `ssh localhost`...; `OTHER_DOOR`), wo es als von der Person getippter Befehl durchgehen könnte.

Einige Prüfungen sind auf echte Fehler abgestimmt. `git` ist nur dann schreibgeschützt, wenn die eigenen Einstellungen des Repositorys git kein Programm ausführen lassen können (`git_repo_runs`). Ein Name, den eine Abfrage oder ein Ping (`ping`, `dig`, `host`, `nslookup`, `getent`, `resolvectl`) ins Netzwerk senden würde und den die Person nie getippt hat, lässt den Befehl fragen und wird in `sends` aufgelistet (`lookup`, `sent`), weil ein Modell, das ein Geheimnis gelesen hat, es in einem Hostnamen verstecken könnte. Zahlenadressen dieses Computers oder des Heimnetzes zählen nicht.

### Die einfache Zeile {#effect}

Für schwere Befehle schreibt `effect()` einen einfachen Satz, der über der Frage gezeigt und aus den echten Dateien berechnet wird, nie vom Modell: zum Beispiel „This deletes 214 files (1.2 GB) in ~/Downloads“ (Dies löscht 214 Dateien (1,2 GB) in ~/Downloads), „This restarts the wifi: it is off for a moment“ (Dies startet das WLAN neu: Es ist einen Moment aus), „This turns the computer off“ (Dies schaltet den Computer aus) oder, für `osyr-logout` und `swaymsg exit`, „This logs you out: every window closes and anything not saved is lost“ (Dies meldet Sie ab: Jedes Fenster schließt sich, und alles Ungespeicherte geht verloren) (`LOG_OUT`). Es hört nach 200.000 Dateien oder 2 Sekunden auf zu zählen (`COUNT_LIMIT`, `COUNT_SECONDS`).

## Zonen und geschützte Orte {#zones}

Früher führte jedes Programm seine eigene Liste von „Orten, die man nicht berühren darf“, und die Listen widersprachen sich. Jetzt hält eine Datei sie: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}}. Sie wird vom Klassifizierer, dem Schreib-Werkzeug, `osyr files` und der Box ([[the-box]]) gelesen. Sie hat drei Mengen:

| Menge | Beispiele | Was geschieht |
| --- | --- | --- |
| **HIDDEN** | `~/.ssh`, `~/.gnupg`, `~/osyr-keys`, Passwortspeicher, `/etc/shadow`, `/etc/ssh`, WLAN-Schlüssel, Shell-Verläufe, OSYRs eigene Einstellungen und Gespräche (`~/.config/osyr`, `~/.local/state/osyr`), das `/run/user/<uid>/osyr` der Sitzung, die Ordner, in denen der Browser Programme zum Ausführen findet (`~/.mozilla/native-messaging-hosts` und seine Verwandten, [[the-box#other-browser]]), die eigenen Ordner des Browsers außerhalb derer von OSYR (`~/.osyr-browser`, `~/.cache/mozilla`), die Einstellungen von podman (`~/.config/containers`) | vom Assistenten nie gelesen, nie geändert |
| **LOGIN** | `~/.bashrc`, `~/.bash_profile`, die Benutzerkonfiguration von sway und systemd, `~/.local/bin`, `~/.ssh/config` und jede Datei, die die Sitzung aus dem Home ausführt (`SESSION_FILES`, `SESSION_DIRS`, in der Box auch nur lesbar, [[the-box#session-files]]) | frei lesbar; ein Schreiben fragt immer, mit einer Warnzeile |
| **SYSTEM** | `/etc/sudoers*`, `/etc/passwd`, `/etc/fstab`, `/etc/pam.d`, `/boot`, `/var/lib/osyr` | Schreiben wird gesperrt |

`hidden(path)` antwortet „keys“, „own“ oder „app“ (was eine Anwendung für sich behält, wie der Papierkorb der Notizen) oder nichts. Einiges in versteckten Ordnern darf trotzdem gelesen werden: öffentliche Schlüssel (`.pub`), `known_hosts` und die Ausgabedateien, die OSYR dem Modell selbst zu lesen sagt (`OPEN`, `OPEN_OWN`). `hidden_inside(folder)` antwortet für ein Programm, das einen ganzen Ordner durchlaufen will, sodass `grep -r` über den Home-Ordner als `TOO_WIDE` gesperrt wird und der Hinweis dem Modell sagt, einen engeren Ordner zu nennen.

Der Klassifizierer ordnet außerdem jeden Pfad einer **Zone** zu (`zone()` in `shellguard.py`):

- `user`: der Home-Ordner, die temporären Ordner und Wechselmedien (`/tmp`, `/var/tmp`, `/run/media`, `/mnt`, `/media`). Änderungen fragen.
- `config`: `/etc`, `/var`, `/proc`, `/sys`, `/run`, `/srv`, `/home`. Eine Datei fragt; diese Ordner selbst und eine rekursive Änderung oder ein Löschen nahe ihrer Spitze werden gesperrt.
- `base`: alles andere, das System selbst. Änderungen werden gesperrt, weil das System durch Updates als Ganzes ersetzt wird.
- `dev`: `/dev`. Das Schreiben auf ein Festplattengerät wird gesperrt.

`check_write()` wendet das auf jedes Ziel an. Es löst zuerst `~`, `..` und symbolische Links auf, sodass ein Link im Home-Ordner, der auf `/etc` zeigt, als `/etc` gesehen wird. Es sperrt unter anderem: die eigenen Programme und das Protokoll des Assistenten, versteckte Orte, SYSTEM-Dateien, `rm` des ganzen Home-Ordners oder von „allem in“ einem Ordner, rekursive Änderungen, die die Homes anderer Benutzer erreichen würden, und ein Verschieben oder Löschen eines Ordners, das auch einen versteckten Ort mitnehmen würde.

## Gespeicherte Berechtigungen: „Ja, immer“ {#rules}

Die Frage hat drei Antworten: ja, nein oder **a** (immer, *always*). Die Frage ist `ask()` in `osyr-chat`; sie zeigt `[y/a/N]`, wenn ein „immer“ möglich ist, und `[y/N]`, wenn nicht. Was die Person sonst tippt, ist keine Antwort: Es wird dem Modell als „was stattdessen zu tun ist“ gesendet (`declined` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/rules.py#declined}}). Die einzige Ausnahme ist ein Chat-Befehl (eine Zeile wie `/talk off`): `slash_answer` in `osyr-chat` zählt ihn als Nein, führt ihn als den Chat-Befehl aus, der er ist, und sagt dem Modell nur, dass die Person abgelehnt hat. Die Wörter für Ja und Nein sind in OSYRs sieben Sprachen dieselben (siehe [[osyr-cli]]).

Ein „immer“ wird in `~/.config/osyr/permissions.json` gespeichert (`load`, `add`, `save` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}}; die Datei hat Modus 0600). `/permissions` listet die Regeln auf, und `/permissions remove <Nummer|all>` nimmt sie zurück. Eine Regel ist absichtlich eng. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py#rule}} baut sie aus drei Dingen: dem Programm, seinem Unterbefehl und dem Ordner: „`git commit` in `~/project`“. Es weigert sich, eine Regel zu bauen, sodass die Frage jedes Mal kommt, bei:

- Administratorbefehlen (`sudo`) und allem, was sich nicht analysieren lässt;
- Zeilen, die Dinge mit mehr als einem Programm ändern;
- Programmen, deren Argumente alles ausführen oder senden können (`NO_RULE`: `sed`, `awk`, `find`, `curl`, `ssh`, `ssh-keygen`, `ssh-add`, `gpg`, `rsync`, `dd` ...);
- dem Home-Ordner selbst, allem außerhalb der Benutzerzone, versteckten oder Anmelde-Orten und `.git`-Ordnern;
- `git`-Befehlen, bei denen wegen der Einstellungen des Repositorys gefragt wird.

Später akzeptiert `allowed_by` einen Befehl nur, wenn seine Regel dasselbe Programm und denselben Unterbefehl hat und in einem gespeicherten Ordner liegt. Dieselbe Idee gilt für Dateischreibvorgänge (`{"write": folder}`) und das Senden von Dateien an einen entfernten Anbieter (`{"send": folder, "provider": ...}`). Gespeicherte Regeln werden in einer Runde ignoriert, die über das Mikrofon kam, weil ein Mikrofon den Raum hört (`saved_rules` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/agent/core.py#Agent.saved_rules}}).

Für `osyr`-Befehle gilt dieselbe Idee mit einem anderen Schlüssel (`always_key`), und einige Befehle stehen auf einer Liste, die **nie** „immer“ bekommt (`NO_ALWAYS`: Archiv entpacken und erstellen, `ai`, `update`, `box install`, `print`, `passwords`, `backup restore`, Bildschirmaufnahme ...).

## Was die Person in der Frage sieht {#question}

Vor `Run '...'?` kann der Chat bis zu vier einfache Zeilen ausgeben: „as administrator: your password may be asked“ (als Administrator: Ihr Passwort wird möglicherweise abgefragt), die Zeile `effect`, die Anmeldewarnung (`zones.login_note`: „This changes ~/.bashrc, which runs or is read every time you log in“ (Dies ändert ~/.bashrc, die bei jeder Anmeldung ausgeführt oder gelesen wird)) und „This sends a name you did not type to the network“ (Dies sendet einen Namen, den Sie nicht getippt haben, ins Netzwerk). Dann die Frage. Die Audit-Zeile hält die Antwort fest.

Eine Seite des Browsers zu lesen oder auf ihr zu handeln hat eine eigene Frage, mit von OSYR festgelegten Worten, der wirklichen Website des Tabs und ohne „immer“ ([[assistant#after-firefox]]).

## Vom Assistenten geschriebene Dateien und der Weg zurück {#edits}

Zwei Werkzeuge, `write` und `edit`, ändern Textdateien ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/edits.py}}). Sie sind **standardmäßig aus**: `osyr-chat` schaltet sie nur ein, wenn `OSYR_WRITE=1` gesetzt ist (das kleine Modell missbrauchte sie in Tests). `osyr files undo` funktioniert in beiden Fällen.

Eine Änderung geht in drei Schritten, damit die Person sie sieht, bevor sie geschieht:

1. `plan_write` / `plan_edit` prüfen den Ort mit denselben Regeln wie die Shell (`check_write`), lehnen Binärdateien, Dateien über 100.000 Zeichen und einen `old`-Text ab, der fehlt oder mehr als einmal vorkommt, und geben ein kurzes Diff zurück.
2. Der Chat zeigt das Diff und fragt `Change <file>?` oder `Create <file>?`. Ein „immer“ ist hier `{"write": folder}`, nur für gewöhnliche Ordner der Benutzerzone angeboten (`edits.rule`).
3. `apply` sichert die vorherige Version in `~/.local/state/osyr/undo/` (mit Pfad, Zeit und ob root nötig war) und schreibt dann die ganze Datei auf einmal: eine temporäre Datei mit zufälligem Namen, nie über einen Link, dann `os.replace`. Die letzten 20 Änderungen werden behalten (`KEEP`).

`osyr files undo` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/files.py#undo}}) stellt die zuletzt gesicherte Version wieder her oder löscht eine Datei, die neu war. Es fragt jedes Mal, nie „immer“, und sagt der Person, welche Datei und welche Änderung es zurücknimmt. Eine Datei, die das Konto der Person nicht schreiben kann, wird nach der Passwortprüfung mit `sudo dd ... oflag=nofollow` geschrieben und wiederhergestellt.

## Administratorbefehle: `osyr sys sudo` {#sudo}

Der Assistent hat nie das Administratorpasswort. Benutzt ein Befehl `sudo`, tippt die Person das Passwort im Terminal des Chats, **an sudo selbst**; weder das Modell noch das Chat-Programm sieht es. Nur die *Zeit, die sudo es sich merkt*, ist eine Einstellung, behandelt von {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/security.py}}:

| Wert | Das Passwort wird getippt |
| --- | --- |
| `always` | bei jedem Administratorbefehl, und sofort vergessen |
| `task` | für die Dateiwerkzeuge: einmal für jede Sache, die die Person verlangt (bis der Zug endet). Ein **Shell**-Befehl als Administrator fragt immer wieder |
| `minutes` (Standard) | für die Dateiwerkzeuge: einmal, und sudo merkt es sich 5 Minuten (`/etc/sudoers.d/00-osyr-defaults`). Ein **Shell**-Befehl als Administrator fragt immer wieder |

Der Wert steht in `/etc/osyr/security.conf` (`SUDO_PASSWORD=`). Eine fehlende Datei ergibt den Standard; ein unlesbarer oder falsch getippter Wert ergibt den **strengsten**, `always` (`parse`). Der Chat ruft `verify()` vor einem Administratorbefehl auf, `after_command()` nach jedem Werkzeugaufruf und `turn_ended()`, wenn die Runde endet.

Zwei Punkte halten das ehrlich. Erstens läuft ein Befehl, der *nicht* als Administrator genehmigt wurde, in einer neuen Sitzung ohne Terminal (`run` in `shell.py`, `admin=False`), kann also das von sudo gemerkte Passwort nicht benutzen. Zweitens ist das Ändern der Einstellung selbst bewacht: `osyr sys sudo always|task|minutes` fragt die Person immer zuerst nach dem Passwort (nach `sudo -k`), der Chat bietet dafür nie „immer“ an, und die Datei wird nur von der zweiten Hälfte des Befehls geschrieben, die unter `sudo` mit `--elevated` gestartet wird.

## Der Zaun um das Terminal und was eine Zeile zurücklässt {#fence}

Eine Tatsache verursachte zwei Risiken: Ein Befehl des Modells teilt das Terminal des Chats mit der Person. Eine Zeile konnte dort eine falsche Passwortfrage ausgeben oder getippte Tasten mitlesen, und eine Aufgabe, die eine Administratorzeile laufen ließ, konnte das Passwort benutzen, das sudo sich für dieses Terminal merkt. Seit v0.65.0 antworten vier Schichten darauf.

- **Kein Schlüsselagent.** Eine Zeile startet ohne `SSH_AUTH_SOCK` und `SSH_AGENT_PID`: Der SSH-Agent der Person würde signieren, ohne nach der Passphrase zu fragen. Sie bekommt auch nicht das Ticket der Anfrage für den Browser (`FALKEN_GRANT*`, `line_env`).
- **Eine Zeile ohne Administratorrechte wird vom Kernel eingezäunt.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence.py}} baut einen Landlock-Regelsatz, der alles erlaubt außer den Terminalgeräten (`/dev/pts`, `ptmx`, `tty` und das Konsolen- oder serielle Gerät des Chats selbst, gefunden über seine Gerätenummer); {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/fence_exec.py}} wendet ihn mit `no_new_privs` an, kurz bevor bash startet. Der Kernel beurteilt die Datei, bei der ein Pfad endet, daher umgeht ihn keine Schreibweise. Wo Landlock fehlt oder der Starter scheitert, läuft die Zeile nur, wenn die Person genau zu dieser Zeile gefragt wird, ohne „immer". Der Preis: Programme, die ein eigenes Terminal anlegen (`tmux`, `screen`, `script`, `ssh -t`), und setuid-Helfer (`swaylock` oder `podman` von Hand) funktionieren nicht aus der Shell des Assistenten; die `osyr`-Werkzeuge für Sperre und Box sind nicht eingezäunt.
- **Eine Zeile mit Administratorrechten behält das Terminal**, weil sudo es braucht; ein Zaun ist daher nicht möglich. `terminal_reach` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shellguard.py}} verweigert, was es lesen kann: ein Wort, das ein Terminalgerät ist oder sein kann (auch mit Variablen, Mustern, Links oder `$(...)` gebaut), sowie `sudo -S` und `-A`. Diese Prüfung ist nicht vollständig; die Kontrolle ist die Zustimmung der Person zu der Zeile, die ihr gezeigt wird.
- **Jede Administratorzeile läuft in einer eigenen Kontrollgruppe** (`_admin_line` und `end_line` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/shell.py}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/line_exec.py}}): Sie wird über `systemd-run --user --scope` gestartet. Endet die Zeile, läuft sie ab oder wird sie unterbrochen, lässt der Chat den Kernel alles in der Gruppe beenden (`cgroup.kill`), durchsucht die Sitzung des Terminals nach dem, was die Zeile gestartet hat (`sweep`, `strays`), und führt `sudo -k` aus. Nichts, was eine Administratorzeile hinterlässt, läuft weiter oder behält das Passwort; darum wirken `task` und `minutes` nicht mehr über zwei Administrator-Shellbefehle hinweg. Auf dem Image wird die Zeile verweigert, wenn keine Gruppe angelegt werden kann; ein Rest, der sich nicht beenden lässt, lässt die nächste Administratorzeile scheitern. Der Chat selbst ist nicht dumpbar (`protect_self`).
- **Zeilen, die ein Programm außerhalb des Zauns zum Handeln bitten** (`systemd-run --user`, `at`, ein Cron-Eintrag, `dbus-send`, Tastendrücke), fragen immer (`swaymsg exec` wird abgelehnt, [[guards#signals]]), bieten nie „immer" an und sagen warum (`outside`). Ein `swaymsg`-Befehl, der ein Fenster des Browsers nennt (`osyr-browser` und die Ids, die er früher hatte), fragt ebenfalls (`BROWSERS_REASON`), weil die Browser-Werkzeuge des Assistenten in dem Browserfenster arbeiten, das die Person zuletzt angesehen hat, und ein Fokuswechsel das ändern würde. `crontab`, `osyr-status` und `osyr-firstboot` rufen selbst `sudo -n` auf, was der Zaun stoppen würde; sie laufen daher nur in ganzen bekannten Formen (`wrapper_shape`), in einer Sitzung ohne Terminal.

Konten gehören der Person: Die Konten-Werkzeuge und die Dateien, die festlegen, wer existiert und wer verwaltet (`useradd`, `passwd`, `usermod`, `/etc/passwd`, die sudo-Regeln, `pam.d`...), werden mit `USER_ONLY` verweigert, und das Modell soll auf `osyr people` verweisen. `account_line` liest die Zeile, wie bash es tun wird, und ein Auffangnetz (`backstop`) verweigert, was es nicht vollständig lesen kann, sobald die Zeile mit den Rechten liefe.

Nicht abgedeckt: ein falsches Passwortfenster auf dem Desktop; ein Rest, der sich in eine andere Kontrollgruppe verschiebt und `setsid` aufruft; Code, den ein Interpreter ausführt; und jedes Programm, das außerhalb des Zauns gestartet wird und mit allen Rechten der Person läuft.

## Der Editor, der sich nie öffnet: `no-editor` {#no-editor}

Die Shell des Assistenten hat keine Tastatur. Ein Programm, das von selbst einen Editor öffnet (`crontab -e`, `git commit` ohne Nachricht, `systemctl edit`, `visudo`), würde bis zum Zeitlimit warten. `run` in `shell.py` setzt `EDITOR`, `VISUAL`, `GIT_EDITOR`, `SYSTEMD_EDITOR` und `FCEDIT` auf {{file:board/osyr/rootfs-overlay/usr/lib/osyr/no-editor}}, ein Skript mit fünf Zeilen, das ausgibt, was stattdessen zu tun ist („write the file with a command...“, die Datei mit einem Befehl schreiben ...), und mit einem Fehler endet. Der Klassifizierer sperrt die offensichtlichen Fälle vorab (`wants_editor`, mit Hinweisen wie `HINT_CRON` und `HINT_GIT_MESSAGE`); `no-editor` fängt die ab, die er nicht gesehen hat. `shell.py` setzt außerdem `LC_ALL=C`, keinen Pager und keine Farbe, damit die Ausgabe in jeder Sprache gleich ist, und kürzt, was das Modell sieht (2.800 Zeichen Ausgabe, 700 Fehler; das Ganze wird in einer Datei gespeichert, die neuesten 20 werden behalten).

## Was das nicht schützt {#limits}

- **Es ist eine Liste, keine Mauer.** Ein Befehl, den es falsch versteht, oder ein Programm, das es nicht kennt, wird nachgefragt; eine entschlossene Person, die zu allem Ja sagt, wird nicht aufgehalten, und ein schädlicher Befehl, den die Person genehmigt, auch nicht.
- **Das eigene Konto der Person.** Alles, was läuft, läuft als diese Person. Es kann die Dateien dieser Person löschen, sobald die Person ja sagt.
- **Lesevorgänge werden nur teilweise verfolgt.** Ein Muster mit mehr als 5.000 Treffern oder ein Pfad durch `/proc/<pid>/cwd` lässt einen Befehl fragen, statt geprüft zu werden.
- **„Immer“ ist eine Bequemlichkeit**, die ausweitet, was ohne Frage läuft; mit `/permissions` überprüft man es.
- **Die Schreib-Werkzeuge sind standardmäßig aus**, und ihre Fragen folgen denselben Regeln wie die der Shell.

Die Shell ist eine der Türen. Was eine *Anwendung* (Notizen, Mail) tun darf und wer dafür gefragt wird, ist Sache des Falken-Hosts ([[falken-apps]]); die `osyr`-Befehle haben ihre eigenen Fragen in `osyr-chat`. Der ganze Weg einer Bitte steht in [[when-you-ask]].
