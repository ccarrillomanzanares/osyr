---
id: diagnostics
title: Diagnose: Spuren, Selbsttests und Problemberichte
short: Diagnose
summary: Wie OSYR hilft, wenn etwas nicht stimmt: die Spur, die jedes Werkzeug hinterlässt, osyr sys und sein Hardware-Test, die Diagnose für einen langsamen Computer, osyr-hwtest sowie der Problembericht und sein Empfänger.
commit: be28ecde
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
  Zeilennummern, Funktionsnamen und die Klasse des Fehlers, nie den Text des Fehlers (er könnte einen Titel oder einen Namen enthalten). Ein Dateifehler, den `cli.py` in das Ergebnis `FILE_ERROR` ([[osyr-cli]]) verwandelt, wird trotzdem als Absturz aufgezeichnet, damit ein Befehl gefunden wird, der ihn hätte behandeln sollen (v0.72.0). Nur ein Fehler an einer eigenen Datei der Person zählt als `FILE_ERROR` (`persons_file_error` in `cli.py`): Ein fehlendes Programm, eine fehlende eigene Datei von OSYR (unter `/usr`, `/etc`, `/run` oder `~/.config/osyr`) oder ein Fehler ohne genannte Datei bleibt `INTERNAL_ERROR`, ein Fehler von OSYR selbst.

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
| `osyr sys status` | `sys.py` | was die Aufmerksamkeit der Person braucht: das Werkspasswort und der Browser, wenn er veraltet oder nicht sicher ist |
| `osyr sys selftest` | `sys.py` | testet die Hardware, eine Zeile pro Test |
| `osyr sys thermal` | `thermal.py` | CPU-Temperatur, Geschwindigkeit und Drosselung |
| `osyr sys power` | `power.py` | das automatische Profil Akku / am Netz |
| `osyr sys power limit` | `powerlimit.py` | die Dauerleistungsgrenze des Prozessors am Netz |
| `osyr sys diagnose`, `osyr sys fix` | `slow.py` | warum es langsam ist, und die Abhilfen |
| `osyr sys time` | `clock.py` | Datum, Zeitzone und Uhrensynchronisation |
| `osyr sys keyboard` | `keyswap.py` | die Tastaturen; tauscht die Alt- und die Windows-Taste einer Tastatur |

### Der Selbsttest {#selftest}

`selftest` in `sys.py` führt die Liste `TESTS` aus: `cpu`, `gpu`, `displays`, `backlight`, `battery`, `thermal`, `wifi`,
`bluetooth`, `sound`, `model` und `voice`. Jeder Test ist eine kleine Funktion, die einen Zustand (`ok`, `warn` oder
`fail`) und eine Detailzeile zurückgibt. Ein Test, der einen Fehler auslöst, wird zu einem `fail` mit Klasse und Meldung des Fehlers, sodass ein defekter
Test nie die anderen aufhält. Der Befehl gelingt, wenn kein Test durchfiel; bei Fehlern antwortet er
`SELFTEST_FAILED`, und sein Hinweis sagt dem Leser, einen Bericht zu senden (`REPORT`).

Der Test `model` (`t_model`) fragt das lokale Modell nach seinem Zustand, was das Modell lädt, wenn es ruht. Ist ein
externer KI-Anbieter gewählt, tut er das nicht: Dann wird das lokale Modell nicht gebraucht, also schaut der Test nur
nach (`local_up` in `ai.py`) und antwortet `warn` mit „not checked“, ob das Modell gerade geladen ist oder nicht.
Einmal hat der Selbsttest eines Berichts das 5-GB-Modell auf einem Computer gestartet, der einen entfernten Anbieter
nutzte.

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

**Am Netz oder nicht.** `on_ac` lässt zuerst die Quellen mit dem Geltungsbereich `Device` weg (der Akku einer Maus
oder einer Tastatur ist nicht der des Computers). Bleibt kein Akku übrig, antwortet es „am Netz“ (ein Desktop-Rechner
oder eine virtuelle Maschine). Ein Akku mit dem Status `Discharging` heißt „im Akkubetrieb“, egal was sonst
angeschlossen ist. Sonst zählt eine angeschlossene Quelle vom Typ `Mains`, und eine vom Typ `USB` nur, wenn sie sagt,
dass sie die Leistung aushandelt (`[PD` in ihrem `usb_type`), oder wenn der Akku geladen wird (`_charger_is_real`): ein
Telefon oder ein Hub an einem gewöhnlichen USB-Anschluss erscheint auch als angeschlossen und ist kein Ladegerät.

`osyr sys power` ohne Wörter ist `show`: Es sagt, ob der Computer am Netz hängt, den Akkustand und, bei einer Maschine
ohne Akku, sagt es das klar und gibt dem Modell einen Hinweis, weil ein kleines Modell einmal
„der Stand wird nicht angezeigt“ für einen Laptop antwortete, dessen Akku herausgenommen war.

### Die Leistungsgrenze des Prozessors {#power-limit}

Viele Laptops werden mit einer niedrigeren *Dauer*leistungsgrenze verkauft (Intel nennt sie PL1: wie viele Watt der
Prozessor lange Zeit ziehen darf), als der Prozessor selbst erlaubt, sodass eine lange Antwort des lokalen Modells
langsamer läuft, als sie könnte. Die Firmware setzt diese Grenze bei jedem Start neu, ein von Hand geänderter Wert geht
also verloren. `osyr sys power limit`
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/powerlimit.py}}) bewahrt die Wahl des Administrators und wendet sie
von selbst wieder an.

- **Was geschrieben wird.** Nur die Langzeitbeschränkung (`constraint_0`, mit dem Namen `long_term`) der
  Paket-Domänen des Prozessors in `/sys/class/powercap` (`domains`), in beiden Schnittstellen von Intel, wenn es sie
  gibt (`intel-rapl:N`, die msr-Schnittstelle, und `intel-rapl-mmio:N`). Die Kurzzeitgrenze wird nie angefasst, und
  sonst nichts. Ein Computer ohne powercap (eine virtuelle Maschine, ein AMD-Prozessor) antwortet
  `POWER_LIMIT_UNSUPPORTED`, und nichts ändert sich.
- **Die Grenzen** (`bounds`). Die Untergrenze ist `FLOOR_W` (5 W; weniger gilt als Tippfehler). Die Obergrenze ist das
  Doppelte des höheren Werts aus dem eigenen Wert der Firmware und dem Maximum, das der Prozessor meldet, gedeckelt bei
  `HARD_MAX_W` (65 W). Das Doppelte, weil das gemeldete Maximum oft nur die Nennleistung ist, unter dem, was der
  Prozessor dauerhaft schafft; aber ein Tippfehler wie 250 darf nicht durchkommen. Ein Wert außerhalb antwortet
  `POWER_LIMIT_OUT_OF_RANGE`.
- **Nur am Netz.** Mit einer gewählten Grenze und eingestecktem Ladegerät (`on_ac`) werden die gewählten Watt
  geschrieben. Im Akkubetrieb oder nach `osyr sys power limit default` werden die Werte zurückgeschrieben, die direkt
  vor der Anhebung durch OSYR da waren. Ohne gewählte Grenze, oder wenn OSYR in diesem Start nichts angehoben hat, wird
  gar nichts geschrieben: Eine Firmware, die die Grenze im Akkubetrieb selbst senkt, bleibt unberührt.
- **Die Markierung** ist `/run/osyr/power-limit-state.json`: je Domäne der Wert, der vor der ersten Anhebung in diesem
  Start gelesen wurde (`before`), und der Wert, den OSYR geschrieben hat (`wrote`). Ein Wert wird nur dort
  zurückgeschrieben, wo die Domäne noch genau das hält, was OSYR geschrieben hat; hat die Firmware ihn seitdem
  geändert, schreibt OSYR dort nichts und entfernt die Markierung. Ein Problem (ein Register, das der Kernel ablehnt,
  ein von Hand eingetragener Wert außerhalb der Grenzen) wird einmal pro Start gemeldet; seine Wiederholungen enden
  still mit Erfolg.

**Wer sie ändert.** Ansehen darf sie jeder: `osyr sys power limit` ohne Wörter (`show`) zeigt die aktuelle Grenze und
die der Firmware, die gewählte, ob am Netz oder nicht, den erlaubten Bereich, die Temperatur des Pakets und den
Drosselungszähler aus `thermal.py`. Sie zu ändern (`limit`, mit ganzen Watt wie `25` oder `25W`, oder `default`) ist
Sache eines Administrators: Der Befehl ruft `osyr-settings-root power-limit` über `sudo` auf (die Regel erlaubt es nur
der Gruppe `wheel`; [[security-hardening#settings-root]]), und dieser Helfer führt als root
`osyr sys power limit-apply --set` aus, das die Grenzen prüft, `/etc/osyr/power-limit.conf` schreibt (eine Zeile,
`LIMIT_WATTS=`; `write_conf`) und sie anwendet (`apply`). Eine andere Person bekommt `ADMIN_ONLY`. Der Hinweis der
Antwort sagt dem Assistenten, zuerst die Person zu fragen, wie bei jeder Änderung.

**Wann sie angewendet wird.** {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-power-limit.service}} führt
`osyr sys power limit-apply` ohne Wert als root aus: beim Start (sie ist im Preset aktiviert und wird auch von
`osyr-power.service` gewollt, für ein System, das nur per Code aktualisiert wurde) und nach dem Aufwachen aus dem
Ruhezustand, weil die Firmware dann wieder ihre eigene Grenze setzen kann. Sie darf nur in `/run` und in sysfs schreiben
und hat kein Netz. Die udev-Regel {{file:board/osyr/rootfs-overlay/etc/udev/rules.d/90-osyr-power.rules}} startet sie in
zwei weiteren Fällen: wenn eine powercap-Domäne erscheint (ihre Kernelmodule laden manchmal erst nach dem Start) und
wenn sich die Stromquelle ändert. Für den zweiten Fall vergleicht das kleine Skript
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr-power-limit-event}} den Typ, den Anschlusszustand und den Status
der Quelle mit den zuletzt gesehenen (in `/run/osyr/power-limit-seen/` abgelegt) und startet die Unit nur, wenn sich
einer geändert hat, sodass die periodischen Ereignisse des Akkus nichts starten.

:::why
Der eigene Hitzeschutz des Prozessors behält das Sagen: Er wird weiterhin langsamer, wenn er zu heiß ist, egal was die
Grenze sagt. OSYR schreibt kein Prozessorregister direkt und ändert keine Spannung; es schreibt einen Wert über die
powercap-Dateien des Kernels, nur am Netz, und stellt genau das wieder her, was es vorgefunden hat.
:::

### Die Tastatur: Alt- und Windows-Taste {#keyboard}

Manche Tastaturen senden die Alt- und die Windows-Taste (Super) vertauscht, und die Tastenkürzel von OSYR benutzen
Super. `osyr sys keyboard` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/keyswap.py}}) listet die Tastaturen, die
sway sieht (`sway_inputs`; eine virtuelle Tastatur bleibt außen vor), unter einem kurzen Namen ohne Wörter, die wie
Seriennummern aussehen (`short_name`), und sagt für jede, ob die Tasten getauscht sind.
`osyr sys keyboard swap-alt-win on|off [keyboard]` ändert eine; der Name kann wegfallen, wenn nur eine Tastatur
angeschlossen ist.

Die Einstellung gilt je Tastatur und je Person: eine Zeile `input "<identifier>" xkb_options altwin:swap_alt_win` in
der eigenen Datei der Person `~/.config/sway/config.d/11-osyr-keyboard-swap.conf`. sway liest diesen Ordner bei der
Anmeldung und wendet die Zeile jedes Mal wieder an, wenn diese Tastatur eingesteckt wird, sodass sonst nichts laufen
muss; der Befehl schickt dieselbe Zeile auch sofort an sway (`swaymsg`). Die Tastatur behält ihr Layout und ihre
Wiederholrate. Root ist nicht nötig: Die Datei gehört der Person. Der einzige Text, der in die Datei kommt, ist die
Kennung, die sway gemeldet hat, und nur, wenn sie zu `ID_OK` passt (Buchstaben, Ziffern und wenige Zeichen): Den Namen
eines Geräts wählt, wer das Gerät gebaut hat, und ein Anführungszeichen oder ein `;` darin würde sonst einen
sway-Befehl schreiben (`KEYBOARD_ID_REFUSED`).

### Zeit und Zeitzone {#clock}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/clock.py}} zeigt das Datum, die Zone und ob die Uhr aus dem Internet gestellt wird
(`show`), listet Zonen nach Land oder Stadt auf (`list_zones`) und setzt eine Zone (`set_zone`). Das Setzen braucht root, deshalb
läuft es über den Helfer `osyr-settings-root` mit einer Regel, die nur diese Form ohne Passwort erlaubt. Die Wahrheit über die Zone
ist der Link `/etc/localtime` (`link_zone`). Nach einer Änderung stellt es den Timer der Erinnerungen neu (`arm` in `remind.py`, [[everyday-tools#timed]]), weil dieser Timer nach der Uhr der alten Zone gestellt war.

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
Terminal, die Shells, der Ton, das Netzwerk, der Chat und jedes OSYR-Programm (OSYR Browser gehört nicht dazu: Die Person darf ihn schließen wie jeden Browser) sowie der Modellserver (seine Threads werden
stattdessen gesenkt). Die Listen sind `NEVER_CLOSE`, `NEVER_CLOSE_PREFIX` und `NEVER_STOP` in `slow.py`. Aus Logs und
aus der Prozessliste gelesener Text wird als Daten markiert, nicht als Anweisung (`NOTE`), weil ein feindliches Programm sich
mit einem auf das Modell gerichteten Satz benennen könnte.
:::

## Der Hardware-Test: `osyr-hwtest` {#hwtest}

Der Selbsttest kann nicht alles prüfen: ob ein Piepton gehört wurde, ob ein USB-Stick eingehängt wird, ob der Sperr-
bildschirm funktioniert. {{file:board/osyr/rootfs-overlay/usr/bin/osyr-hwtest}} ist ein geführter Test für eine echte Maschine. Er macht von selbst alles, was er kann, und
fragt die Person nur, was Augen oder Ohren braucht. Die Liste ist `TESTS`: `boot`, `boot-time`, `services`, `storage`,
`memory`, `selftest` (er führt die Tests von `sys.py` aus), `model`, `vision`, `clipboard`, `bluetooth`, `network`, `web`,
`battery`, `usb`, `lock` und `dictation`; eine Erinnerung wird auch geprüft.

Der Test `web` benutzt OSYR Browser so, wie die Person es tut, mit `osyr browser open`, `read` und `tabs` aus ihrem eigenen Terminal, ohne ein Ja aus dem Chat zu brauchen. Der Browser gibt seine Seiten nur an eine Person vor einem Terminal heraus; aus dem Chat oder einer geplanten Aufgabe gestartet, schlägt der Test deshalb fehl und sagt das (`NEEDS_GRANT`). Er öffnet und liest die OSYR-Webseite (oder `OSYR_HWTEST_URL`), prüft, dass der Browser ein Fenster hat, auf Arbeitsbereich 2 (`web-window`), und dann mit kleinen, vom Computer selbst ausgelieferten Seiten, dass Cookies das Schließen des Browsers überleben (`web-cookie`), dass eine Seite, die zu einer anderen Site geht, zurück und wieder hin, jede Seite noch zeigt (`web-cross-site`), sowie Video und Ton. Er schließt nur die Tabs, die er geöffnet hat, erkennbar an ihrer Adresse, und lässt die der Person. Ein Browser, der schon offen war, wird (für die Cookie-Prüfung) erst nach Rückfrage geschlossen und wieder geöffnet; ohne dieses Ja wird die Prüfung übersprungen. Ein Browser, den der Test gestartet hat, wird am Ende ordentlich geschlossen.

Jeder Test ruft `record` mit `ok`, `warn`, `fail` oder `skip` auf. Eine Frage stellt `ask`, das unter `--auto` oder ohne Terminal „niemand
da“ zurückgibt, und dann wird der Test übersprungen, nie als durchgefallen gewertet. Seit v0.76.0 beantworten eine Frage nur Tasten, die nach ihr gedrückt werden, und wo
Enter Ja bedeuten würde, gelten Tasten, die nicht aufhören, als Nein. Am Ende geht das
Ergebnis nach `~/.local/state/osyr/hwtest/` als `last.json`, `last.txt` und eine datierte Kopie, und das Programm bietet an,
es über `osyr-diag --no-screenshots --quick` zu senden.

| Option | Bedeutung |
| --- | --- |
| `--auto` | keine Fragen: Tests, die eine Person brauchen, werden übersprungen |
| `--no-send` | nicht anbieten, das Ergebnis zu senden |
| `--only a,b` | nur diese Tests (`--list` zeigt sie) |

Ein Test zeigt, wie mit langsamen Maschinen umgegangen wird. Der Browser-Test öffnet jede Seite über `open_page`. Das `open` der Person übergibt dem Browser nur die Adresse, deshalb liest `read_until` die Seite, bis sie da ist, höchstens `READY_WAIT` (150 Sekunden) lang; der erste Start des Browsers nach dem Hochfahren kann langsam sein. Nur auf die Antworten einer Seite, die noch unterwegs ist, wird gewartet (`COMING`, etwa `PAGE_NOT_READY` oder `BROWSER_NOT_OPEN`); jede andere Ablehnung ist endgültig, ebenso eine Adresse, die dem schon laufenden Browser nicht übergeben werden konnte (`ADDRESS_NOT_DELIVERED`). Eine Seite zählt nur, wenn ihre Wörter da sind und ihre Adresse die geöffnete ist (`there`: derselbe Host und ein Pfad, der gleich beginnt), die vorher gezeigte Seite kann also nicht als sie durchgehen. Ein Fehlschlag von `web-open` hält auch den Hinweis der Antwort fest, die einzige Stelle, an der manche Fehler ihren Grund nennen.

Die Medienprüfungen des Browsers (`web-video`, `web-audio`) warten nicht eine feste Zeit: die Videoprüfung liest die Testseite alle 2 Sekunden, bis das Video 1 Sekunde läuft (höchstens `MEDIA_WAIT` = 30 Sekunden), die Tonprüfung bittet die Person, auf der Seite „Play sound“ anzuklicken (der Browser startet Ton nur nach einem echten Klick), wartet höchstens `CLICK_WAIT` = 90 Sekunden auf den Klick und dann höchstens `SOUND_WAIT` = 20 Sekunden auf den Ton („AUDIO blocked“ scheitert sofort; ohne Klick oder mit `--auto` ist es `skip`), weil ein langsamer Rechner Sekunden braucht, um das Mediensystem des Browsers zu starten. Jedes Detail des Berichts steht in einer einzigen Zeile.

## Der Problembericht: `osyr-diag` {#diag}

{{file:board/osyr/rootfs-overlay/usr/bin/osyr-diag}} ist mit Absicht ein Shell-Skript: Es muss von der Textkonsole aus funktionieren, auch wenn der
Desktop nicht gestartet ist. Es sammelt in einem privaten temporären Ordner (`umask 077`) und packt ein `.tar.gz`.

**Was es sammelt.** System- und Image-Daten (`system.txt`, `build-info.txt`, das Update-Log), Hardware (`cpu.txt`,
`memory.txt`, `pci.txt`, `usb.txt`, `dmi.txt`), wer den Speicher belegt (`memory-by-program.txt`, aus
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/diagmem.py}}: nur Programmnamen, nie eine Befehlszeile, mit Anzahl, RAM und Swap), Strom und Temperatur, Grafik, Ton (einschließlich der Codec- und
Echo-Cancel-Tests), Sprachdateien und Größen, das systemd-Journal und ausgefallene Einheiten, den Zustand des Modellservers und eine
kurze Geschwindigkeitsmessung, das Netzwerk, die Version des Browsers, ob er veraltet ist und was das Image über seinen Bau festhält
(`other-browser.txt`, und das eigene Protokoll des Starters, nur mit Codes, [[the-box#other-browser]]), das Ergebnis von `osyr sys selftest` und den letzten `osyr-hwtest`. Jeder Befehl läuft
über `run`, das ihn auf `RUN_TIMEOUT` Sekunden begrenzt (standardmäßig 20), sodass nichts das Sammeln aufhalten kann.

**Speicher.** `oom.txt` nennt die Programme, die beendet wurden, weil der Speicher ausging, bei diesem Start und beim vorigen, mit Name und Größe, und den Platz, den die Programme der Sitzung jetzt haben ([[login-and-session#memory]]).

**Was es nie sammelt.** Es nimmt keine Schlüssel von KI-Anbietern, keine WLAN-Passwörter (`/var/lib/iwd` bleibt unberührt), nicht den Text
von Erinnerungen (nur, wie viele es sind) und nicht `shell.log` (jeder Befehl, den der Assistent ausgeführt hat). Die Logs aus dem
Zustandsordner der Person werden **namentlich** gesendet: die Liste `SENT_LOGS` (sie enthält `sway.log` und seit v0.73.0 `sway.log.tail`, die letzten Zeilen einer langen Sitzung, die `osyr-logcap` aufbewahrt, wenn `sway.log` voll ist; [[login-and-session#logcap]]), und eine zweite Liste, `NEVER_SENT_LOGS`, mit Logs, die bleiben. Darunter sind `browser-host.log` (der Nachrichtenvermittler des Browsers) und `camera.log` (jede Nutzung der Kamera der Box, mit den Programmnamen der Person; in v0.72.0, auch `microphone.log`, dasselbe für das Mikrofon) samt ihren `.old`. Ein
neues Log wird nicht gesendet, bis jemand entscheidet, dass es soll; der Test `tests/diag_cases.py` schlägt fehl, wenn der Baum ein Log
schreiben kann, das in keiner der beiden Listen steht. Die Falken-Anwendungen ([[falken-apps]]) werden nur dadurch beschrieben, wie sie arbeiten:
`osyr-diag-apps` startet jede einzeln und meldet Anzahlen und Ja/Nein-Antworten, nie eine Notiz, eine Mail oder einen Titel. Auch die Protokolle der Verbindung und der Downloads des Browsers werden nicht kopiert: Der Bericht erhält, wie oft jedes Ereignis der Verbindung samt Grund in 14 Tagen vorkam (`apps/browser-link.txt`), und zu den Downloads Zeilen, die nur aus geprüften Feldern neu aufgebaut sind, nie eine Adresse oder einen Dateinamen (`apps/browser-downloads.txt`).

**Was es fragt.** Mit einem Terminal fragt es zuerst, was passiert ist; der Text geht in `description.txt`, das Erste,
was ein Leser sieht. Dann, jeweils optional und standardmäßig aus: Bilder der Arbeitsflächen, welche der
letzten drei Screenshots einbezogen werden (jeweils höchstens 4 MB und zusammen 12 MB) und die letzten fünf Unterhaltungen der
letzten sieben Tage (`SEND_CHATS`, bis zu 2 MB). Schließlich **listet es jede Datei mit ihrer Größe auf und fragt „Send this
report?“** (Diesen Bericht senden?). Ohne Terminal lädt es gar nichts hoch, außer `--yes` wurde von einem Programm übergeben, das die Person gestartet hat
und das weiß, dass es einen Bericht sendet. Jede dieser Fragen wird nur durch das beantwortet, was danach getippt wird: Was vorher getippt oder eingefügt wurde, wird verworfen.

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
