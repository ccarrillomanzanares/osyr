---
id: diagnostics
title: Diagnose: Spuren, Selbsttests und Problemberichte
short: Diagnose
summary: Wie OSYR hilft, wenn etwas nicht stimmt: die Spur, die jedes Werkzeug hinterlässt, osyr sys und sein Hardware-Test, die Diagnose für einen langsamen Computer, osyr-hwtest sowie der Problembericht und sein Empfänger.
commit: a0763992
---

## Warum es diesen Baustein gibt {#why}

OSYR läuft auf gewöhnlichen Computern, die vorher niemand getestet hat: ein WLAN-Chip mit schlechtem Treiber, ein verstopfter Lüfter, ein
verschlissener Akku. Wenn etwas schiefgeht, kann der Besitzer nicht immer sagen, was, und wer es repariert,
kann die Maschine nicht sehen. Deshalb hat OSYR vier Helfer, vom kleinsten zum größten:

1. **Eine Spur.** Jedes Werkzeug schreibt über jeden Lauf eine Zeile, sodass ein späterer Bericht sagen kann, was wann fehlschlug.
2. **Selbsttests.** `osyr sys selftest` und `osyr-hwtest` prüfen die Hardware und sagen, was funktioniert.
3. **Eine Diagnose.** `osyr sys diagnose` beantwortet „Warum ist mein Computer langsam?“ und schlägt Abhilfen vor.
4. **Ein Problembericht.** `osyr-diag` packt die Logs und die Testergebnisse und sendet sie, wenn die Person zustimmt, an einen
   Empfänger, den das Projekt betreibt.

Eine Regel zieht sich durch alle vier: Was den Computer verlässt, wird **namentlich ausgewählt und geprüft**, und es enthält nie, was
die Person geschrieben, gesagt oder gespeichert hat. Jeder Abschnitt unten sagt, was das für seinen Teil bedeutet.

## Die Spur: eine Zeile pro Lauf {#trace}

Die Datei {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py}} schreibt `~/.local/state/osyr/tools.log`, eine JSON-Zeile pro Lauf eines
Werkzeugs. Eine Zeile hat die Zeit, das `tool` (die eigenen Wörter des Befehls, etwa `box install`; nie das, was ihnen folgt), ein
`event` (`ok`, `fail`, `crash`, `interrupted` ...), einen Ergebniscode `code` (etwa `NET_NO_LINK`), die Dauer `seconds` und
ein kurzes `detail`.

Wer es schreibt: `main()` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/cli.py}} hält jeden `osyr`-Befehl fest, nachdem er endet
([[osyr-cli]]), bei einem Absturz mit den Frames des Fehlers. Ein Python-Werkzeug kann seine Arbeit in die Klasse
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/trace.py#timed}} hüllen. Ein Shell-Skript ruft das kleine Programm
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-trace}} auf (`osyr-trace TOOL EVENT [CODE] [SECONDS] [DETAIL]`, das immer mit 0 endet).

Drei Regeln halten das Log harmlos:

- **Das Log prüft, was es bekommt**, wer auch immer aufruft. Ein Werkzeugname, der nicht aus einfachen Kleinbuchstaben-Wörtern besteht, ein Ereignis oder ein
  Code in falscher Form: alles wird zu `?` (`record`, mit den Mustern `TOOL`, `EVENT`, `CODE`).
- **Das Detail wird bereinigt** von `scrub`: Webadressen, Mailadressen und Ordner werden ersetzt (ein Pfad behält nur
  seinen Dateinamen), es wird eine Zeile und auf `DETAIL_MAX` (200) Zeichen gekürzt. `clean_fields` macht dasselbe für
  die Freitextfelder des eigenen Logs des Chats.
- **Ein Absturz nennt Orte, keine Meldungen.** `crash` schreibt `cli.py:71 main > box.py:412 make ; OSError`: Dateinamen,
  Zeilennummern, Funktionsnamen und die Klasse des Fehlers, nie den Text des Fehlers (er könnte einen Titel oder einen Namen enthalten). Ein Dateifehler, den `cli.py` in das Ergebnis `FILE_ERROR` ([[osyr-cli]]) verwandelt, wird trotzdem als Absturz aufgezeichnet, damit ein Befehl gefunden wird, der ihn hätte behandeln sollen (noch nicht veröffentlicht: nach v0.71.0). Nur ein Fehler an einer eigenen Datei der Person zählt als `FILE_ERROR` (`persons_file_error` in `cli.py`): Ein fehlendes Programm, eine fehlende eigene Datei von OSYR (unter `/usr`, `/etc`, `/run` oder `~/.config/osyr`) oder ein Fehler ohne genannte Datei bleibt `INTERNAL_ERROR`, ein Fehler von OSYR selbst.

Nichts davon darf ein Werkzeug seine Arbeit kosten: Ein Log, das nicht geschrieben werden kann, wird übersprungen (`record` fängt alles ab). Das
Log wird nach `LOG_MAX` (256 KiB) nach `tools.log.old` verschoben. Führt root einen Befehl aus (das Update aus dem Chat, ein
Timer), wird nichts geschrieben: Das Home von root ist nicht das der Person, und root darf nicht in einen Ordner schreiben, der der Person gehört.

:::why
Die Regel des Besitzers lautet, dass jedes Werkzeug eine Spur hinterlässt und dass Fehler angezeigt und nie verschluckt werden. Ohne die
Spur würde ein Bericht nur „es hat nicht funktioniert“ sagen. Mit ihr sieht, wer den Bericht liest, welcher
Befehl mit welchem Code nach wie vielen Sekunden fehlschlug und, bei einem Absturz, in welcher Funktion, und kann trotzdem nichts von
dem sehen, was die Person getippt hat.
:::

## Die Systembefehle: `osyr sys` {#sys}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/sys.py}} besitzt den Befehl `osyr sys` und baut seine Unterbefehle in `register`; die
schwereren liegen in den Dateien darunter. (Ein weiterer Unterbefehl, `sys sudo`, gehört zu [[guards]].)

| Befehl | Datei | Was er tut |
| --- | --- | --- |
| `osyr sys status` | `sys.py` | was die Aufmerksamkeit der Person braucht: das Werkspasswort und der andere Browser, wenn er nicht aktuell gehalten werden konnte |
| `osyr sys selftest` | `sys.py` | testet die Hardware, eine Zeile pro Test |
| `osyr sys thermal` | `thermal.py` | CPU-Temperatur, Geschwindigkeit und Drosselung |
| `osyr sys power` | `power.py` | das automatische Profil Akku / am Netz |
| `osyr sys diagnose`, `osyr sys fix` | `slow.py` | warum es langsam ist, und die Abhilfen |
| `osyr sys time` | `clock.py` | Datum, Zeitzone und Uhrensynchronisation |

### Der Selbsttest {#selftest}

`selftest` in `sys.py` führt die Liste `TESTS` aus: `cpu`, `gpu`, `displays`, `backlight`, `battery`, `thermal`, `wifi`,
`bluetooth`, `sound`, `model` und `voice`. Jeder Test ist eine kleine Funktion, die einen Zustand (`ok`, `warn` oder
`fail`) und eine Detailzeile zurückgibt. Ein Test, der einen Fehler auslöst, wird zu einem `fail` mit Klasse und Meldung des Fehlers, sodass ein defekter
Test nie die anderen aufhält. Der Befehl gelingt, wenn kein Test durchfiel; bei Fehlern antwortet er
`SELFTEST_FAILED`, und sein Hinweis sagt dem Leser, einen Bericht zu senden (`REPORT`).

Der Tontest, `t_sound`, ist der interessanteste. Er spielt einen 1000-Hz-Ton über den Lautsprecher, während er mit
dem Mikrofon aufnimmt, und sucht dann mit dem Goertzel-Verfahren nach diesem Ton in der Aufnahme (`goertzel`: der Anteil der
Energie des Signals bei einer Frequenz). Liegt der Anteil über 0,05, funktionieren Lautsprecher und Mikrofon. Hat das
Mikrofon nur Stille aufgenommen, sagt er das und nennt die wahrscheinlichen Ursachen. Die Lautstärke wird nur während des Tests erhöht
und danach so zurückgesetzt, wie sie war. Ein kurzer Piepton ist mit Absicht zu hören. Er nimmt mit Absicht vom Standardeingang auf: Er prüft, dass der Standardausgang den Standardeingang erreicht, und geht darum, anders als das Zuhören von OSYR, nicht durch die eine Mikrofonregel in `micpick.py` ([[voice#micpick]]).

### Temperatur und Drosselung {#thermal}

Das lokale Modell hält den Prozessor Minuten lang beschäftigt, und ein dünner Computer wird dann heiß und senkt seine eigene Geschwindigkeit
(*Throttling*, Drosselung), sodass Antworten ohne sichtbaren Grund langsam werden. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/thermal.py}} liest die
Zahlen aus `/sys`: die Temperatur (`cpu_temp`, vom eigenen Sensor der CPU, sonst von der Package-Zone, sonst von der heißesten
Zone), wie oft die Zähler von Intel sagen, dass die CPU seit dem Start gedrosselt wurde (`throttle_count`), und die durchschnittliche
Geschwindigkeit als Anteil des Maximums (`freq_percent`). Ab `HOT = 90` Grad warnt es. `osyr sys thermal`, die Leiste, der
Selbsttest (`selftest_check`) und die Diagnose für den langsamen Computer lesen alle dieselben Funktionen.

### Das Energieprofil {#power}

Im Akkubetrieb sollte ein Laptop Strom sparen; am Netz sollte er mit voller Geschwindigkeit laufen. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/power.py}}
macht das von selbst: `apply` wählt das Profil (`on_ac`) und ändert dann drei Dinge, nur wenn sich das Profil
wirklich geändert hat:

- die Energiepräferenz der CPU (`set_epp`: `balance_power` im Akkubetrieb, `balance_performance` am Netz), wenn der
  Treiber eine hat;
- die Bildschirmhelligkeit (`set_brightness`): auf `BATTERY_BRIGHTNESS` gesenkt, wenn sie höher war, und wiederhergestellt, wenn das
  Ladegerät zurückkehrt, außer die Person hat sie inzwischen geändert;
- die Threads des Modells (`set_llama`): weniger im Akkubetrieb. Der Modellserver kann Threads nicht ändern, während er läuft, deshalb
  startet `restart_llama_when_idle` ihn nur neu, wenn er nicht antwortet, und versucht es sonst eine Minute später erneut.

Zwei Dinge starten es: {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power.service}} beim Start, vor dem Modell, und eine udev-Regel,
{{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}}, jedes Mal, wenn sich die Stromquelle ändert. Die Einstellungen stehen in
{{file:board/osyr/rootfs-overlay/etc/osyr/power.conf}} (`ENABLED`, `BATTERY_BRIGHTNESS`, `BATTERY_LLAMA_THREADS`). Die Einheit ist
eingesperrt: Sie darf nur `/run` und sysfs schreiben und nur mit dieser Maschine sprechen. Zum Modell siehe [[model-server]].

`osyr sys power` ohne Wörter ist `show`: Es sagt, ob der Computer am Netz hängt, den Akkustand und, bei einer Maschine
ohne Akku, sagt es das klar und gibt dem Modell einen Hinweis, weil ein kleines Modell einmal
„der Stand wird nicht angezeigt“ für einen Laptop antwortete, dessen Akku herausgenommen war.

### Zeit und Zeitzone {#clock}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clock.py}} zeigt das Datum, die Zone und ob die Uhr aus dem Internet gestellt wird
(`show`), listet Zonen nach Land oder Stadt auf (`list_zones`) und setzt eine Zone (`set_zone`). Das Setzen braucht root, deshalb
läuft es über den Helfer `osyr-settings-root` mit einer Regel, die nur diese Form ohne Passwort erlaubt. Die Wahrheit über die Zone
ist der Link `/etc/localtime` (`link_zone`).

### Laptop-spezifische Einstellungen {#hardware-files}

Ein paar kleine Dateien im Image gibt es wegen echter Laptops:

- {{file:board/osyr/rootfs-overlay/etc/modprobe.d/rtl8723be.conf}} schaltet das Energiesparen des Realtek-RTL8723BE-WLAN-Chips aus (verbreitet in
  HP-Laptops von 2014-2017): Das Aufwecken seines Funkmoduls sperrte eine CPU für Minuten und fror die Maschine ein, und das eigene
  Energiesparen der Verbindung ließ sie den Zugangspunkt verlieren. Sein Kommentar sagt, wo das gemessen wurde.
- {{file:board/osyr/rootfs-overlay/usr/lib/systemd/system-sleep/osyr-resumed}} läuft nach jedem Aufwachen und schreibt die Laufzeit nach
  `/run/osyr/resumed`. Der Assistent liest sie (`since_resume` in `warmup.py`): Direkt nach dem Aufwachen wartet er eine Weile auf
  ein entferntes Modell, das das Netz noch nicht erreichen kann, statt sofort zurückzufallen, und er glaubt keiner Geschwindigkeit,
  die direkt nach dem Aufwachen gemessen wurde.
- {{dir:board/osyr/rootfs-overlay/etc/systemd/system/sleep.target.d/}} enthält ein Drop-in, das `sleep.target` die Einheit hineinziehen lässt, die
  den Bildschirm vor dem Ruhezustand sperrt. Die Sperre selbst wird in [[login-and-session]] erklärt.

## „Warum ist mein Computer langsam?“ {#slow}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py}} ist die längste Datei dieses Bausteins, und es gibt sie, weil die häufigste
Beschwerde bei einem alten Computer „er ist langsam“ ist. `osyr sys diagnose` schaut in wenigen Sekunden und ohne etwas zu
ändern auf das, was es gewöhnlich verursacht, und ordnet die Ursachen.

**Anschauen.** `gather` sammelt die Fakten, jeden Teil für sich, sodass einer, der fehlschlägt, vermerkt wird (eine `step_fail`-Zeile in
der Spur und eine Liste `skipped` in der Antwort) und der Rest weitergeht: die Prozesse und die CPU-Last (`processes`,
`sample`), Speicher und Swap (`memory`), freier Plattenplatz und Wartezeiten (`disks`), Temperatur und Lüfter (`thermal`, `fans`),
das Energieprofil, ausgefallene oder neu startende Dienste (`services`), Fehler der letzten Stunde im Journal (`journal`),
die eigenen Threads und der Speicher des Modells (`model`) und Hintergrundaufträge (`background`). Die Standardwerkzeuge (`ps`,
`systemctl`, `journalctl`, `df`) und `/proc` und `/sys` sind die Quellen, sodass die Tests einen ganzen Computer
durch einen vorgetäuschten ersetzen können.

**Beurteilen.** `analyse` macht aus den Fakten **Ursachen**, jede mit einer Punktzahl, Belegen in einfachen Worten und vorgeschlagenen
Abhilfen. Beispiele für Ursachen-IDs: `runaway-program`, `memory-full`, `disk-full`, `too-hot`, `model-threads`,
`power-saver-on`, `on-battery`, `service-loop`, `browser-tabs`, `background-jobs`, `log-errors`. Die besten fünf kommen
heraus, die wahrscheinlichste zuerst. Was nur eine Person tun kann (die Lüftungsschlitze reinigen, Speicher hinzufügen, einen Akku tauschen), ist ein **Rat**, nie
eine Aktion.

**Beheben.** `osyr sys fix` führt eine Abhilfe nach der anderen aus:

| `osyr sys fix ...` | Was es tut |
| --- | --- |
| `close PID [--force]` | schließt ein Programm der Person (`f_close`) |
| `stop-service NAME --user` | stoppt einen eigenen Dienst der Person |
| `clear-cache` | leert den Cache-Ordner der Person |
| `power-saver on\|off` | das Energiesparprofil |
| `model-threads N\|default` | weniger Threads für das lokale Modell |
| `pause-background` | pausiert die tägliche Update-Prüfung (bis zu 24 Stunden) und den Sync |
| `undo` | nimmt die letzte Abhilfe zurück, die sich zurücknehmen lässt |

Jede Abhilfe fragt zuerst die Person: Sie antwortet `CONFIRM_REQUIRED` mit der Frage in der Sprache der Person (`ask`),
und der Chat zeigt sie. Das Token, das sie bestätigt, wird von `token` erzeugt und mit `--confirm` übergeben, einem in der
Hilfe versteckten Flag, das, wie sein Kommentar sagt, das Ja des Chats trägt, nie das des Modells. Was getan wurde, wird in `~/.local/state/osyr/fixes.json` gespeichert, damit `undo`
es umkehren kann (`save_fix`, `f_undo`).

:::why
Der Assistent darf dem Computer nicht schaden können, während er zu helfen versucht. Deshalb werden manche Dinge **nie** geschlossen oder
gestoppt, was auch verlangt wird: die Threads des Kernels, die Prozesse des Systems und anderer Personen, der Desktop, das
Terminal, die Shells, der Ton, das Netzwerk, der Chat und jedes OSYR-Programm sowie der Modellserver (seine Threads werden
stattdessen gesenkt). Die Listen sind `NEVER_CLOSE`, `NEVER_CLOSE_PREFIX` und `NEVER_STOP` in `slow.py`. Aus Logs und
aus der Prozessliste gelesener Text wird als Daten markiert, nicht als Anweisung (`NOTE`), weil ein feindliches Programm sich
mit einem auf das Modell gerichteten Satz benennen könnte.
:::

## Der Hardware-Test: `osyr-hwtest` {#hwtest}

Der Selbsttest kann nicht alles prüfen: ob ein Piepton gehört wurde, ob ein USB-Stick eingehängt wird, ob der Sperr-
bildschirm funktioniert. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-hwtest}} ist ein geführter Test für eine echte Maschine. Er macht von selbst alles, was er kann, und
fragt die Person nur, was Augen oder Ohren braucht. Die Liste ist `TESTS`: `boot`, `boot-time`, `services`, `storage`,
`memory`, `selftest` (er führt die Tests von `sys.py` aus), `model`, `vision`, `clipboard`, `bluetooth`, `network`, `web`,
`battery`, `usb`, `lock` und `dictation`; eine Erinnerung wird auch geprüft. Der Test `web` prüft außerdem, dass von den Fenstern des Browsers eines auf Arbeitsbereich 2 zu sehen ist und die anderen im Scratchpad liegen, und dass eine Seite, die zu einer anderen Site geht, zurück und wieder hin, jede Seite noch zeigt (`web-cross-site`; [[falken-apps#tabbar]]).

Jeder Test ruft `record` mit `ok`, `warn`, `fail` oder `skip` auf. Eine Frage stellt `ask`, das unter `--auto` oder ohne Terminal „niemand
da“ zurückgibt, und dann wird der Test übersprungen, nie als durchgefallen gewertet. Am Ende geht das
Ergebnis nach `~/.local/state/osyr/hwtest/` als `last.json`, `last.txt` und eine datierte Kopie, und das Programm bietet an,
es über `osyr-diag --no-screenshots --quick` zu senden.

| Option | Bedeutung |
| --- | --- |
| `--auto` | keine Fragen: Tests, die eine Person brauchen, werden übersprungen |
| `--no-send` | nicht anbieten, das Ergebnis zu senden |
| `--only a,b` | nur diese Tests (`--list` zeigt sie) |

Ein Test zeigt, wie mit langsamen Maschinen umgegangen wird. Der Browser-Test öffnet jede Seite über `open_page`. Antwortet der
Browser mit `PAGE_NOT_READY` (seine Engine startet noch), kommt die Seite meist trotzdem, deshalb
liest `read_until` sie bis zu `READY_WAIT` (150 Sekunden) erneut, bis die eigenen Worte der Seite da sind. Ein Browser, der
nicht geöffnet ist, eine Fehlerseite oder eine Seite, die nie kommt, fallen weiterhin durch.

Die Medienprüfungen des Browsers (`web-video`, `web-audio`) warten nicht eine feste Zeit: die Videoprüfung liest die Testseite alle 2 Sekunden, bis das Video 1 Sekunde läuft (höchstens `MEDIA_WAIT` = 30 Sekunden), die Tonprüfung, bis die Seite den Ton meldet (höchstens `SOUND_WAIT` = 20 Sekunden nach dem Druck; „AUDIO blocked“ scheitert sofort), weil ein langsamer Rechner Sekunden braucht, um das Mediensystem des Browsers zu starten. Jedes Detail des Berichts steht in einer einzigen Zeile.

## Der Problembericht: `osyr-diag` {#diag}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-diag}} ist mit Absicht ein Shell-Skript: Es muss von der Textkonsole aus funktionieren, auch wenn der
Desktop nicht gestartet ist. Es sammelt in einem privaten temporären Ordner (`umask 077`) und packt ein `.tar.gz`.

**Was es sammelt.** System- und Image-Daten (`system.txt`, `build-info.txt`, das Update-Log), Hardware (`cpu.txt`,
`memory.txt`, `pci.txt`, `usb.txt`, `dmi.txt`), wer den Speicher belegt (`memory-by-program.txt`, aus
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagmem.py}}: nur Programmnamen, nie eine Befehlszeile, mit Anzahl, RAM und Swap), Strom und Temperatur, Grafik, Ton (einschließlich der Codec- und
Echo-Cancel-Tests), Sprachdateien und Größen, das systemd-Journal und ausgefallene Einheiten, den Zustand des Modellservers und eine
kurze Geschwindigkeitsmessung, das Netzwerk, den Installationszustand des anderen Browsers und das Journal seines Installers
(`other-browser.txt`, und das eigene Protokoll des Starters, nur mit Codes, [[the-box#other-browser]]), das Ergebnis von `osyr sys selftest` und den letzten `osyr-hwtest`. Jeder Befehl läuft
über `run`, das ihn auf `RUN_TIMEOUT` Sekunden begrenzt (standardmäßig 20), sodass nichts das Sammeln aufhalten kann.

**Speicher.** `oom.txt` nennt die Programme, die beendet wurden, weil der Speicher ausging, bei diesem Start und beim vorigen, mit Name und Größe, und den Platz, den die Programme der Sitzung jetzt haben ([[login-and-session#memory]]).

**Was es nie sammelt.** Es nimmt keine Schlüssel von KI-Anbietern, keine WLAN-Passwörter (`/var/lib/iwd` bleibt unberührt), nicht den Text
von Erinnerungen (nur, wie viele es sind) und nicht `shell.log` (jeder Befehl, den der Assistent ausgeführt hat). Die Logs aus dem
Zustandsordner der Person werden **namentlich** gesendet: die Liste `SENT_LOGS`, und eine zweite Liste, `NEVER_SENT_LOGS`, mit Logs, die bleiben. Darunter sind `browser-host.log` (der Nachrichtenvermittler des anderen Browsers) und `camera.log` (jede Nutzung der Kamera der Box, mit den Programmnamen der Person; in der Version nach v0.71.0, noch nicht veröffentlicht, auch `microphone.log`, dasselbe für das Mikrofon) samt ihren `.old`. Ein
neues Log wird nicht gesendet, bis jemand entscheidet, dass es soll; der Test `tests/diag_cases.py` schlägt fehl, wenn der Baum ein Log
schreiben kann, das in keiner der beiden Listen steht. Die Falken-Anwendungen ([[falken-apps]]) werden nur dadurch beschrieben, wie sie arbeiten:
`osyr-diag-apps` startet jede einzeln und meldet Anzahlen und Ja/Nein-Antworten, nie eine Notiz, eine Mail oder einen Titel.

**Was es fragt.** Mit einem Terminal fragt es zuerst, was passiert ist; der Text geht in `description.txt`, das Erste,
was ein Leser sieht. Dann, jeweils optional und standardmäßig aus: Bilder der Arbeitsflächen, welche der
letzten drei Screenshots einbezogen werden (jeweils höchstens 4 MB und zusammen 12 MB) und die letzten fünf Unterhaltungen der
letzten sieben Tage (`SEND_CHATS`, bis zu 2 MB). Schließlich **listet es jede Datei mit ihrer Größe auf und fragt „Send this
report?“** (Diesen Bericht senden?). Ohne Terminal lädt es gar nichts hoch, außer `--yes` wurde von einem Programm übergeben, das die Person gestartet hat
und das weiß, dass es einen Bericht sendet.

**Die Arbeitsflächen, eine nach der anderen.** Der Fehler liegt oft auf einer anderen Arbeitsfläche als der sichtbaren. Ist das Terminal ein sway-Fenster, geht {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagdesks.py}} zu jedem Workspace mit Fenstern, damit die Person sieht, was aufgenommen würde, fragt Ja oder Nein für diesen (auch mit `--shot-now`), nimmt das Bild nur bei einem Ja auf und kehrt am Ende zum Workspace und zum Fenster zurück, die die Person hatte; das Terminal des Berichts weicht in den Scratchpad aus, solange ein Bild aufgenommen wird. Eine Arbeitsfläche mit einem Fenster des Tresors oder eines Geheimnisses (auch dessen Schlüsselabfrage), dem Video eines Anrufs oder bei gesperrtem Bildschirm wird nicht einmal gezeigt; ein in eine Seite eingetragenes Passwort verweigert nicht (diese Regel gilt nur für das Bild des Assistenten): die Person sieht die Arbeitsfläche, wird nach einem Eintragen erinnert, sie zu prüfen, und entscheidet. Ohne sway, ohne Terminal oder wenn das Terminal kein sway-Fenster ist, fragt es wie bisher einmal nach dem sichtbaren Bildschirm.

| Option | Bedeutung |
| --- | --- |
| `--local` | nur sammeln; die Datei bleibt in `/tmp` |
| `--yes` | ohne Nachfrage hochladen |
| `--quick` | kein Selbsttest und kein Modell-Geschwindigkeitstest (`osyr-hwtest` hat sie schon gemacht) |
| `--message TEXT` | die Beschreibung, ohne Nachfrage |
| `--chats` / `--no-chats` | die Unterhaltungen einbeziehen oder nicht |
| `--screenshots` / `--no-screenshots` / `--shot-now` | Screenshots ohne Nachfrage |

**Wohin es geht.** {{file:board/osyr/rootfs-overlay/etc/osyr/diag.conf}} gibt die Adresse (`URL`) und die Voreinstellung für Unterhaltungen
(`SEND_CHATS=ask`) an; jede Person kann Letzteres in `~/.config/osyr/diag.conf` überschreiben. Das Upload-Token ist eine eigene
Datei, `/etc/osyr/diag.token`, nur für root und die Gruppe `osyr-people` lesbar, sodass jede Person einen Bericht senden darf, andere
Programme aber nicht. Das Token geht in einer Header-Datei an `curl`, nie in der Befehlszeile, wo `ps` es
zeigen würde. Nach dem Upload wird das Ergebnis in die Spur geschrieben (`report ok` oder `report fail CURL_n`), und das Paket wird
gelöscht; es bleibt nur mit `--local`, ohne konfigurierten Upload oder nach einem fehlgeschlagenen Upload in `/tmp`, damit die Person
es von Hand kopieren kann.

## Der Empfänger {#receiver}

Das andere Ende ist {{file:scripts/diag-server.py}}, ein kleiner Python-Server (nur Standardbibliothek), der auf dem
eigenen Server des Projekts hinter Apache läuft, unter `https://ccmai.org/osyr-diag/upload`. Er ist nicht Teil des Images. Seine Regeln,
aus dem Code:

- das Token `Authorization: Bearer` muss passen (`hmac.compare_digest`), sonst `403`;
- ein Upload ist höchstens `MAX_UPLOAD` (64 MB) groß; alle Berichte zusammen höchstens `MAX_TOTAL` (2 GB), sonst `507`;
- ein Besucher darf einmal pro `MIN_INTERVAL` (10 s) und 24-mal am Tag hochladen (`limited`; ein IPv6-Besucher zählt als
  sein ganzes /64, `bucket`);
- die Datei wird als `.part` geschrieben und erst umbenannt, wenn sie vollständig ist (`save_upload`), und nach Datum, (bereinigtem) Hostnamen
  und einem zufälligen Suffix benannt;
- Berichte, die älter als `KEEP_DAYS` (30) sind, werden jede Stunde gelöscht (`expire_reports`).

Derselbe Server erledigt auch das Koppeln von KI-Anbietern (`osyr ai pair`); das ist keine Diagnose und wird hier nicht erklärt, außer dass seine kleinen JSON-Anfragen (`read_json`) striktes UTF-8 sein müssen und nicht tiefer verschachtelt, als Python parsen kann; sonst sind sie eine fehlerhafte Anfrage.
Die Dienst-Einheit {{file:scripts/osyr-diag-receiver.service}} führt ihn unter einem eigenen Konto, `osyr-diag`, aus, ohne
Sicht auf `/home`, nur mit dem Loopback-Netz, ohne Capabilities und mit einem Speicherlimit von 256 MB; ihr Kopf listet die Installations-
schritte.

## Was geschützt ist und was nicht {#limits}

- Der **Bericht ist die Entscheidung der Person**: Nichts wird ohne die Antwort auf „Send this report?“ oder `--yes` gesendet.
- Die Spur und die gewählten Logs werden bereinigt, aber die Bereinigung arbeitet mit Mustern; Freitext, den eine Person in die
  eigenen Wörter eines Befehls getippt hat, wäre nicht in der Spur, da nur die Wörter des Befehls festgehalten werden, nicht seine Argumente.
- Unterhaltungen und Screenshots können Privates zeigen; sie sind optional, standardmäßig aus, und die Frage sagt das.
- Der Empfänger behält Berichte 30 Tage, und jeder mit dem Token kann einen senden: Er ist ein Support-Kanal, kein
  sicheres Archiv.

## Wo es weitergeht

- Wie jeder Befehl gebaut ist und antwortet: [[osyr-cli]].
- Die Prüfungen der eigenen Härtung des Systems, `osyr security status`: [[security-hardening]].
- Die Tests dieses Bausteins (`tests/diag_cases.py`, `tests/trace_cases.py` und die Fälle von `slow`, `power`,
  `thermal`): [[tests-and-bench]].
