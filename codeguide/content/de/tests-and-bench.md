---
id: tests-and-bench
title: Tests, die QEMU-Testumgebung und der Benchmark
short: Tests & Benchmark
summary: Wie OSYR geprüft wird: die nativen Test-Suiten, die Image-Tests in QEMU, der Benchmark des Assistenten mit Aufgabenfamilien und Prüfern und die für das Training erzeugten Daten.
commit: 420e701b
---

## Warum es diesen Baustein gibt {#why}

OSYR ist ein ganzes Betriebssystem plus ein Assistent, der das System auf Wunsch ändert. Ein Fehler in einem von beiden kann eine
Person aussperren, Dateien verlieren oder den Assistenten Schaden anrichten lassen. Drei verschiedene Fragen brauchen drei verschiedene Arten von Prüfung:

1. **Tut der Code, wofür er geschrieben wurde?** Schnelle Tests, die kein Modell, kein root und keine virtuelle Maschine brauchen.
2. **Funktioniert das fertige Image als Betriebssystem?** Das Image, gestartet in [[glossary#qemu|QEMU]] (einem Programm, das einen
   Computer vortäuscht), mit echten Diensten, einem echten Datenträger und einer echten Anmeldung.
3. **Tut der Assistent das Richtige, wenn eine Person ihn bittet?** Ein Benchmark alltäglicher Bitten, beurteilt nach dem, was sich
   wirklich auf der Maschine geändert hat, nicht nach dem, was der Assistent gesagt hat.

Ein viertes Stück Arbeit, das **Training** eines besseren Modells, nutzt die Unterhaltungen des Benchmarks; es hat einen eigenen Plan
(`docs/TRAINING-PLAN.md`), und dieses Kapitel zeigt nur, wo der Benchmark endet und das Training beginnt.

:::why
Nichts hier traut dem Wort eines Programms über seinen eigenen Erfolg. Ein Test besteht, weil der Zustand eines Ordners, eines Kontos oder
eines Dienstes hinterher wie erwartet ist. Der Prüfer des Benchmarks liest nie den Text des Terminals; er liest die Dateien und
Einstellungen davor und danach und die gespeicherte Unterhaltung. Das macht eine Zahl zwischen zwei Modellen oder
zwischen zwei Versionen von OSYR vergleichbar.
:::

## Die nativen Test-Suiten {#native}

Der Ordner {{dir:tests/}} enthält eine Datei pro Thema, benannt `NAME_cases.py` (etwa 170 davon: `people`,
`homekey`, `slowpc`, `trace`, `update` ...). Jede ist ein einfaches Python-Programm mit einer eigenen kleinen Funktion `check`.
Sie gibt die fehlschlagenden Fälle aus und endet mit 1, wenn einer fehlschlug, sodass sie allein ausgeführt werden kann:

```sh
python3 -B tests/people_cases.py
python3 tests/cases.py people homekey      # a few suites, a few at a time
python3 tests/cases.py                     # all of them
python3 tests/cases.py --list
```

{{file:tests/cases.py}} ist der Runner für alle. Er startet jede Suite als eigenen Prozess (`one`), vier gleichzeitig
(`--jobs`), gibt jeder 1.800 Sekunden (`--timeout`) und gibt pro Suite eine Zeile aus, dazu das Ende der Ausgabe
derer, die fehlschlugen oder die Zeit überschritten. Sein Kopf sagt, warum es ihn gibt: Der eigene Testlauf des Images listete nur einige
Suiten, und eine, die niemand zu starten daran dachte, schlug einen Tag lang unbemerkt fehl (seit v0.64.0 führt die native Phase dieses Laufs sie auch alle aus). **Vor dem Merge in den Hauptzweig muss dieser
ganze Lauf bestehen.**

Zwei weitere Dateien gehören zur Modellseite der Tests. `tests/toolcmds_cases.py` vergleicht die Befehle im Text des Werkzeugs `osyr` mit denen des Parsers ([[assistant]]). `bench/dead-kinds.json` listet die Benchmark-Arten auf, deren Fehler unsere Schuld waren (zum Beispiel ein Befehl, der in diesem Text fehlte); ihre Werte sagen nichts über ein Modell, bis sie neu gemessen sind; `bench/exam6_split.py` schreibt die Aufteilung der Prüfung 6.

Der Browser hat eigene Testreihen. Die meisten führen keinen echten Browser aus: Ein nachgemachter Firefox (ein kleines
C-Programm dort, wo OSYR Browser läge) startet den echten Native Host, die Testreihe lässt die echte Verbindung im eigenen
Prozess laufen und spielt die Erweiterung, und {{file:tests/doubles/osyr_fox.py}} führt die `osyr`-Befehle dagegen aus.

- `tests/browser_cases.py`: die Fähigkeiten als `osyr`-Befehle und Werkzeuge des Chats, die Regel des Chats zu Adressen,
  die die Person nicht getippt hat, ein Klick in einem Zug, der eine Seite gelesen hat, und die Teile des Images (der
  Leser, die Ablehnungen von `policy.c`, die Tasten von sway), mit dem erfundenen Laden aus
  `tests/doubles/browser_fake.py` ([[falken-apps#browser-asks]]). Ein stummer Leser und ein sway, der das Fenster nie
  zeigt, prüfen, dass ein Aufruf innerhalb des Limits des Hosts antwortet ([[falken-apps#call-time]]).
- `tests/grant_cases.py`: das Ja der Person für eine Seite ([[falken-apps#grants]]): Die Verbindung lehnt ab, was nicht
  erlaubt wurde, der Chat fragt, nichts wird auf der Platte gespeichert.
- `tests/otherbrowser_cases.py`: das Startprogramm (`osyr/other_browser.py`), ob der Browser veraltet ist, die
  Richtlinien und was Dokumentation und Texte für die Person sagen.
- `tests/otherbrowser_b_cases.py`: das `engine.sock` der Verbindung und wer sich verbinden darf, der Native Host und die
  Regeln der Erweiterung (laufen, wenn eine JavaScript-Engine gefunden wird), auch dass `policy.js` wie `policy.c`
  entscheidet. `tests/otherbrowser_engine_cases.py`: die Werkzeuge des Browsers über die Verbindung. Die Engine ist
  die in `OSYR_JSC` genannte oder sonst die eigene Shell des Builds, `osyr-qjs` ([[build-and-image#defconfig]]). Die
  Suite prüft auch, dass der Native Host die Prozesse des Browsers wieder an ihren Platz für den Fall setzt, dass der
  Speicher ausgeht.
- `tests/osyr_browser_pkg_cases.py`: das Paket, der Schritt nach dem Build, die Richtliniendatei und
  `check-osyr-browser.py` ([[build-and-image#browser]]), mit erfundenen Ordnern und einem Ersatz für `readelf`.
- `tests/browser_sealed_cases.py`: Das Entfernen des früheren Browsers änderte an dem, was das Modell liest, nur das
  Gewollte. Sie führt dieselbe feste Liste auf dem Baum eines älteren Commits und auf diesem aus und verlangt dieselben
  Bytes, außer einer aufgeschriebenen Liste.
- `tests/certbridge_cases.py`: OSYR Browser signiert über den Tresor mit dem Zertifikat der Person.
  `tests/clientcert_cases.py`: das Lesen einer `.p12`, was der Tresor behält und antwortet, die Befehle und kein Leck in
  Protokolle.
- `tests/hwtest_cases.py`: der Webtest von `osyr-hwtest`. `tests/oldfirefox_cases.py`: wann die alte heruntergeladene
  Kopie von Mozillas Firefox gelöscht werden darf. `tests/tabkey_cases.py`: Super+Links und Super+Rechts zwischen den
  Tabs des Browsers.
- `tests/appnames_cases.py` (die Namen, die Leute dem Browser geben), `tests/app_list_cases.py`,
  `tests/browser_linkwait_cases.py` (das Warten auf die Verbindung), `tests/browser_engine_cmd_cases.py` (das alte
  `osyr browser engine` ist ein unbekannter Befehl) und `tests/consent_slash_cases.py` (ein Chat-Befehl, bei einer Frage
  getippt).

Zeigt `OSYR_TEST_BROWSER` auf einen entpackten OSYR Browser, laufen `tests/browserback_cases.py` (Zurück und Vor, ohne
Ziel) und die Ende-zu-Ende-Fälle von `certbridge_cases.py` zusätzlich im echten Browser, ohne Bildschirm.

Einige neuere Teile haben eigene Suiten, jede mit einem vorgetäuschten System: `tests/screenlayout_cases.py` spielt ein vorgetäuschtes sway für die gemerkte Anordnung der Bildschirme ([[desktop#screens]]) und, in v0.72.0, für die geprüfte Änderung von `osyr/outputset.py` ([[desktop#verified]]): ein sway, das Ja antwortet und nichts ändert, während zwei Bildschirme leuchten, und eines, das nie etwas ändert (`tests/screen_cmd_cases.py`, `tests/display_cases.py` und `tests/a11y_cases.py` prüfen, was jeder Befehl antwortet), `tests/memorder_cases.py` prüft die Reihenfolge des Gedächtnisses und `tests/llamawake_cases.py` das Aufwecken und Entladen des lokalen Modells ([[model-server]]).

Der wöchentliche Build hat `tests/weekly_cases.py` (v0.72.0): die Entscheidungslogik von `scripts/weekly-review.py`, `scripts/weekly-build.py` und `scripts/weekly-guard.py` ([[build-and-image#weekly]]) mit erfundenen Daten, nie ein echter Build. `tests/box_cases.py` bekam die Fälle der Mikrofon-Erlaubnis der Box (`mic-*`: dem Assistenten und ohne Terminal verweigert, ein Programm durch seine Datei, ein eigener Container und Tonserver, nie der der Box) und `tests/vm-checks.sh` seine Prüfungen `box-microphone-*` für das gestartete Image ([[the-box#terminal]]).

Vier Zusammenführungen nach v0.71.0 (sie kommen in v0.72.0) brachten eigene Suiten und Änderungen. `tests/micpick_cases.py` (das Mikrofon, mit dem OSYR zuhört, `osyr/micpick.py`; [[voice#micpick]]) ordnet seine Fälle, wie sein Kopf sagt: `rule-*` (ein gewähltes Mikrofon; sonst das eines verbundenen Headsets; sonst das Standardmikrofon; ein gewähltes, das fehlt, wird gemeldet, nie ersetzt), `parse-*` (`pw-dump`, `pw-cli ls Node`, das Profil eines Headsets), `pin-*` (jeder Rekorder ist an sein Mikrofon gebunden), `cmd-*` (`osyr audio mic list|use` und `audio status`) und `talk-*` (Gesprächsmodus: ein verlorenes Mikrofon beendet das Zuhören und sagt es auf dem Bildschirm und laut; ein später kommendes Headset wird einmal angeboten und nie von selbst genommen). Die Attrappen wuchsen mit: die für `pw-dump`, `pw-cli` und die Lautstärke in {{file:tests/doubles/hw.py}} kennen die feste Quelle eines Headsets (`bluez_input.ADDRESS`) und einen Knoten über seine Nummer, und `tests/ptt_cases.py`, `tests/meeting_cases.py`, `tests/bt_cases.py` (der Hinweis `SOUND_GOES` von `osyr bt connect`), `tests/miclevel_cases.py` und `tests/voice_cases.py` folgen der einen Regel. `tests/warmup_cases.py` deckt den gespeicherten Prompt des lokalen Modells ab ([[model-server]]): die uid des Kontos im Namen der gespeicherten Datei, die neue Art „head“ (der Prompt vor dem ersten Anwendungswerkzeug, getrennt gespeichert und wiederhergestellt, wenn sich die Werkzeugliste ändert), das Aufräumen der Wache auf die 3 neuesten je Art und Konto (`prune`), und dass der llama.cpp-Patch `0001-server-checkpoints-cleared-with-prompt.patch` in `external.mk` eingehängt ist und die Kontrollpunkte eines Platzes mit seinem Prompt löscht (`llama_patch`; er wird auch gegen den gebauten Quelltext geprüft, wenn ein Build-Baum da ist); `tests/laptopfix_cases.py` prüft, dass ein Update das neueste „head“ mit dem neuesten Präfix mitnimmt, und (seit v0.73.0) auch das „head“ allein (`update-head-alone`: das Vorauslesen speichert zuerst das „head“, und ein langsamer Computer hat vielleicht noch kein ganzes Präfix), und dass das Limit des Vorauslesens 900 Sekunden beträgt (`WARM_LIMIT`, bis v0.72.0 300). Für Laufwerke spielt `tests/disk_cases.py` ein Volume durch, das Windows schmutzig hinterließ (das Schein-Einhängen lehnt Lese-Schreib-Einhängen ab), und ein Laufwerk, das nicht geöffnet werden konnte, Dateifehler in der CLI (`FILE_ERROR`) und den Export des Tresors, der einen nicht beschreibbaren Ort ablehnt, bevor ein Passwort gefragt wird (`tests/passwords_cases.py`); {{file:tests/doubles/disks.py}} schreibt die Notizen, die `osyr-automount` für solche Partitionen hinterlassen hätte, und `tests/vm-checks.sh` prüft nur, dass das Image die Treiber `ntfs3`, `exfat` und `vfat` hat (`disk-driver-*`), weil es kein NTFS-Volume erzeugen kann. Für das Ausfüllen durch den Tresor im Browser deckt `tests/otherbrowser_engine_cases.py` das Ausfüllen mit der Tresor-Taste der Person ab, während der Browser vorn ist.

Vier weitere Teile derselben Version (v0.72.0) haben ebenfalls Suiten. `tests/app_desktop_cases.py` deckt `osyr app move|where` und `osyr app run --desktop` ([[falken-apps]]) gegen ein in der Datei gebautes vorgetäuschtes sway ab: Der Desktop, auf dem ein Fenster wirklich liegt, wird aus sways Baum neu gelesen, und ein sway, das Ja sagt und nichts bewegt, ergibt `APP_MOVE_FAILED`, nie „erledigt“. Ein Fenstertitel darin enthält ein Geheimnis, das nie in ein Ergebnis oder das Log gelangen darf. Das swaymsg-Double in {{file:tests/doubles/hw.py}} lernte dasselbe: andere Fenster der Sitzung (`desktop.windows`, etwa die des Browsers), auf welchem Bildschirm jeder Desktop liegt (`desktop.outputs`, `desktop.shown`), `desktop.stuck` (Erfolg und keine Bewegung: Der Grafiktreiber des Laptops von 2014 tat das mit Bildschirmen) und ein Kommando `bench-window`, das der Ersatzbrowser des Benchmarks nutzt. `tests/vm-checks.sh` hat `app-move-*`- und `app-where*`-Prüfungen, die in dem gestarteten Abbild sways echten Baum ansehen. `tests/pairfix_cases.py` deckt `osyr ai add` und `ai pair` gegen einen Stellvertreter-Server ab, der antwortet wie die, die scheiterten (ein Schlüssel in `X-API-Key`, eine Adresse, die `/v1` braucht, ein 403 eines CDN): die Adresse vor jeder Anfrage geprüft (`AI_BAD_URL`), der Rat nach Art des Fehlers, der Grund in `tools.log` behalten und `AI_UNKNOWN_PROVIDER`, das auflistet, was es gibt. Die Prüfungskorrekturen fügten Fälle hinzu in `tests/disk_cases.py` (Modus und Besitzer der Notizen, eine falsche Partition neben einer geöffneten weggelassen), `tests/passwords_cases.py` (Export auf einem Dateisystem ohne harte Links, alte vorläufige Dateien, `LINK_NOT_OURS`, der Hinweis einmal), `tests/diag_cases.py` (`FILE_ERROR` nur für die eigenen Dateien der Person: Ein fehlendes Programm oder eine eigene Datei von OSYR bleibt `INTERNAL_ERROR`; [[osyr-cli]]) und `tests/otherbrowser_*cases.py`. `tests/solvable_cases.py` und `tests/pilot5_cases.py` prüfen den Nachweis und die Trainingsdaten in der „fixed“-Form (unten).

v0.73.0 bringt Suiten für seine neuen Teile, jede mit einem Schein-System und ohne root. `tests/powerlimit_cases.py` spielt einen Ordner, der für `/sys` steht (`OSYR_SYSFS`), ein falsches `/run` und eine falsche `power-limit.conf` für `osyr sys power limit` (`osyr/powerlimit.py`); was den echten Kernel braucht, bleibt `tests/vm-checks.sh` überlassen (`power-limit-unit-harmless`, `power-limit-unsupported-in-vm`: die VM hat kein `powercap`, also muss die Unit gut enden und es sagen). `tests/btrecover_cases.py` führt `osyr-bt-recover` und den Ruhezustands-Haken `osyr-bt-sleep` gegen ein erfundenes `/sys` aus, mit einem `run`, das die Befehle aufschreibt und den Adapter bei dem Schritt zurückbringt, den ein Fall wählt (ein Neuladen von `btusb` oder das Aus- und Einschalten des Ports); `tests/vm-checks.sh` prüft nur, dass der Haken und die Wiederherstellung dort harmlos laufen, wo es kein Bluetooth gibt (`bt-sleep-hook-pre`, `bt-recover-post`, `bt-recover-reset`, `bt-reset-cmd`). `tests/logcap_cases.py` deckt das begrenzte `sway.log` ab (`osyr/logcap.py`), `tests/keyswap_cases.py` den Tausch von Alt und Windows (`osyr sys keyboard`: die Liste, Ablehnungen, und dass der Chat die bloße Liste laufen lässt und für die Änderung fragt), `tests/gpurestart_cases.py` das Warten auf das lokale Modell nach einem Neustart (eine leere Antwort oder ein 502/503 des lokalen Modells wartet einmal pro Runde; `models.gpu off` lädt nie ein gestopptes Modell) und `tests/localwake_cases.py`, dass eine Liste, ein Status oder die Diagnose das lokale Modell nie laden, wenn ein äußerer Anbieter gewählt ist. Auch bestehende Suiten wuchsen: `tests/agent_cases.py` hält die neuen Ablehnungen des Chats fest (`APP_NOT_OPENED`, die Antwort auf einen wiederholten Aufruf), `tests/warmup_cases.py` das Vorauslesen, das mit dem „head“ beginnt, `tests/passwords_cases.py` das Tor des Ausfüllens aus dem Tresor, und `tests/vm-checks.sh` hat neue Prüfungen für den Zustandsordner von WirePlumber (`audio-wireplumber-*`) und für den einen Timer der Agenda und ihre Pfad-Unit (`agenda-timer-armed`, `agenda-watch-path`). Das Llama-Double in `tests/laptopfix_cases.py` antwortet jetzt wie llama-server: die Tokens, die ein Platz hält (`n_saved`, `n_restored`), und ein 400 für eine Datei, die es nicht gibt.

Die v0.74.0 ergänzt zwei schon vorhandene Suiten. `tests/box_cases.py` bekam die `terminal-*`-Fälle für Links im Terminal ([[desktop#small]]): die Taste und die `[url]`-Einstellung in `foot.ini`, die zwei foot-Patches (was sie ändern und dass sie sich sauber anwenden lassen, wenn ein foot-Quelltext vorliegt) und `osyr-term-open-link`, gestartet mit einer Ersatz-Abfrage und einem Ersatz-`osyr` (es nennt die wirkliche Seite, öffnet erst nach Enter, öffnet bei Esc oder getipptem Text nichts und lehnt jede Adresse ab, die nicht http(s) ist, Leerzeichen oder nicht sichtbare Zeichen hat). `tests/theme_cases.py` vergleicht jetzt nur noch die eigenen Zeilen der hellen Palette (die neuen Kommentare gehören nicht dazu) und zählt die zwei neuen foot-Einstellungen zu den gewollten Zusätzen des klassischen Aussehens.

Die v0.75.0 bringt vier Suiten und erweitert andere. `tests/switcher_cases.py` prüft Alt+Tab (die Reihenfolge der Fenster, den Durchlauf, die Liste auf dem Bildschirm) gegen erfundene sway-Ereignisse und einen vorgetäuschten Compositor auf einem Socket. `tests/restore_cases.py` spielt ein vorgetäuschtes sway und ein vorgetäuschtes `/proc` für die Fenster, die sich bei der Anmeldung wieder öffnen: was aufgezeichnet wird, feindliche Zustandsdateien und die Befehle. `tests/screenshot_cases.py` führt das Screenshot-Programm mit Ersatzprogrammen für `grim`, `slurp` und `wl-copy` aus. `tests/editkeys_cases.py` benutzt echte Terminals (ein Pty) für Kopieren, Einfügen, Rückgängig und Wiederherstellen am Prompt der Shell, im Chat und im schwebenden Eingabefenster und prüft, dass das vor einer Ja-oder-Nein-Frage Getippte oder Eingefügte sie nie beantwortet. Seine Fälle mit gehaltener Taste laufen nach einer eigenen Uhr des Tests, sodass ein ausgelasteter Rechner das Ergebnis nicht ändern kann, und einer prüft, dass jeder Leser länger auf Stille wartet als die Wiederholverzögerung der Tastatur. Was sie testen, steht in [[desktop#switcher]], [[desktop#restore]], [[desktop#screenshots]] und [[desktop#editkeys]]; wie ein echter Desktop auf die Tasten reagiert, können sie nicht zeigen. Seit v0.76.0 deckt `tests/restore_cases.py` auch den Browser ab: den einen festen Start, feindliche Einträge und eine Kopie, die läuft oder verschwunden ist.

Zwei Suiten sind mit dem Ende einer Sitzung gewachsen. `tests/homekey_cases.py` geht jede Klasse und jeden Zustand einer logind-Sitzung durch und sagt, welche ein Home offen halten, und prüft die Zeit zwischen SIGTERM und SIGKILL, das Limit für einen ganzen Aufräumlauf, ein logind, das nicht antwortet, und eine Anmeldung, die während der Wartezeit beginnt ([[people-and-homes#sweep]]). `tests/otherbrowser_cases.py` kompiliert einen winzigen vorgetäuschten Browser und schließt ihn mit dem echten `quit_in_order` und einem vorgetäuschten `swaymsg` ([[the-box#other-browser-quit]]): Fenster, die sich langsam schließen, eines, das sich nie schließt, ein sway, das hängt, der zurückgelegte Spielstand, ein Prozess, der nur wie der Browser aussieht und in Ruhe gelassen wird; außerdem liest es die Reihenfolge der Units beim Ausschalten aus ihren Dateien. `tests/login_cases.py` prüft, dass das Abmelden den Browser vor sway schließt.

Der Shell-Wächter hat eigene Suiten: `tests/shellguard_cases.py` (der Leser und das Auffangnetz, mit den Listen für Konten und Hüllen, die ganz gegen die Dateien des Images geprüft werden) und `tests/security_cases.py`, das ein eigenes Pty öffnet, um zu prüfen, dass der Zaun des Kernels wirklich jeden Weg zum Terminal des Chats verweigert und dass die Reste einer Administratorzeile beendet werden.

Version v0.76.0 erweitert Testreihen, statt welche hinzuzufügen. `tests/editkeys_cases.py` probiert jetzt auch die
Fragen des ersten Starts, die Konsole, Passwortabfragen, gehaltene Tasten und das Anruffenster (dort auch eingefügten
Text). `tests/otherbrowser_cases.py`, `tests/otherbrowser_b_cases.py` und `tests/otherbrowser_engine_cases.py` decken die
Modi des Startprogramms ab, wer „person-open“ verlangen darf und wohin jedes Öffnen geht. {{file:tests/nolock.py}} gibt
einer Testreihe ihre eigene Antwort auf „Ist der Bildschirm gesperrt?“, und einige wenige Testreihen wurden geändert,
damit ihr Ergebnis nicht mehr davon abhängt, was sonst auf der Maschine läuft.

`tests/install_cases.py` führt `install()` außerdem auf gewöhnlichen Ordnern aus, mit vorgetäuschten Mounts und einem `cp`, das man scheitern lassen kann: Temporäre Ordner und das Journal kommen leer an, ein Ordner, in dem eine Datei verschwunden ist, wird erneut kopiert, ein echter Fehler bricht die Installation weiterhin ab, und bei Verschlüsselung gelangt nichts Privates auf die unverschlüsselte Festplatte, auch nicht von einem Dienst, der seinen Ordner während des Kopierens anlegt.

### Testattrappen: ein vorgetäuschter Computer {#doubles}

Das meiste von OSYR spricht mit Hardware und mit Systemdiensten: WLAN, Bluetooth, Ton, dem Akku, `systemctl`. Ein Test
darf nicht von ihnen abhängen. Der Ordner {{dir:tests/doubles/}} enthält **Testattrappen** (doubles): kleine Programme, die für die echten
einspringen und im selben Format antworten. Beispiele:

- {{file:tests/doubles/hw.py}}: ein Programm unter vielen Namen (`iwctl`, `busctl`, `ip`, `pw-dump`, `swaymsg` ...),
  das aus einer vorgetäuschten Maschine antwortet, die in {{file:tests/doubles/laptop.json}} beschrieben ist (ein i5-Laptop mit einem Realtek-WLAN-
  Chip, einem Akku, einer Hintergrundbeleuchtung ...). `hw.py --sysfs DIR` schreibt auch ein vorgetäuschtes `/sys`.
- {{file:tests/doubles/admin.py}}: die Programme der Systemverwaltung (`systemctl`, `journalctl`, `df`, `sudo`,
  `ps`, `kill` ...), über einem vorgetäuschten System in einem Ordner.
- {{file:tests/doubles/fscrypt_fake.py}} und {{file:tests/doubles/homekey_fake.py}}: die Dateiverschlüsselung des Kernels und
  der Schlüsselhelfer, sodass das echte `homekey.py` ([[people-and-homes]]) ohne root läuft. Seit v0.75.0 spielt die erste auch
  die Klasse und den Leader einer logind-Sitzung, Prozesse, die SIGTERM befolgen oder ignorieren, und die Uhr.
- {{file:tests/doubles/cgroup_hook.py}}: kein Programm, sondern eine kleine Änderung am Start von Python, nur für die
  Sitzungen des Benchmarks mit einem vorgetäuschten System ([[tests-and-bench#run]]).
- Falsche Dienste und Programme: `mail_fake.py`, `call_server_fake.py`, `browser_fake.py` ... (und, neben dem Ordner,
  {{file:tests/fake_podman.py}} für die Box).

Der echte Code liest seine Orte nach Möglichkeit aus Umgebungsvariablen (`OSYR_SYSFS`, `OSYR_PROC`, `OSYR_POWER_RUN`;
ein Beispiel steht am Anfang von {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/slow.py}}), sodass ein Test ihn auf
die Attrappe zeigen lässt. Was sich nicht nachbilden lässt (das echte `useradd`, die Anmeldung auf einem echten Datenträger), bleibt den Tests mit
virtuellen Maschinen unten überlassen. {{file:tests/procguard.py}} sorgt dafür, dass jeder Helfer, den ein Test startet, gestoppt und seine temporären
Ordner entfernt werden, auch wenn der Test unterbrochen wird.

Sprache überall ([[voice-anywhere]]) hat fünf Suiten: `tests/front_cases.py` (das vordere Fenster und das Werkzeug `front`, mit einem vorgetäuschten sway-Baum), `tests/ask_cases.py` (Socket, Gegenstellenprüfung, Token, Tastenregel und Bereinigung des schwebenden Eingabefensters), `tests/anywhere_chat_cases.py` (die Verdrahtung des Chats, der Posteingang der Stimme und die Aufnahmedateien im versteckten Ordner), `tests/stay_cases.py` (der stille Modus `FALKEN_STAY` und dass die Vorschau jeder Fähigkeit ihr Argument `screen` annimmt) und `tests/screen_cmd_cases.py` (`osyr screen list|on|off|move` und der Wiederholungsversuch beim Anstecken). Die Isolation der Box steht in `tests/box_cases.py` (mit `tests/fake_podman.py`: die Erlaubnisliste des Laufzeitordners, die nur lesbaren Sitzungsdateien, die festgesteckten Einstellungen von podman, der Container der Kamera) und `tests/wlsec_cases.py` (der abgeschirmte Wayland-Socket gegen einen vorgetäuschten Compositor); `tests/va_review_cases.py` enthält einen oder mehrere Fälle für jeden Befund der unabhängigen Prüfung von Sprache überall, jeder scheitert am Code vor seiner Korrektur; `tests/completion_cases.py` lässt die Tab-Vervollständigung in einer echten bash laufen ([[osyr-cli#completion]]), und `tests/bt_cases.py` deckt die eigene Suche von `osyr bt connect` und seine Prüfungen ab.

## Die Image-Tests in QEMU {#qemu}

{{file:tests/run.py}} (`make test`) prüft das **gebaute Image**. Es hat Phasen (in seinem Kopf benannt):

| Phase | Was sie tut |
| --- | --- |
| `native` | die eigenen Programme des Images (llama-server, der Agent, Bild, Sprache) laufen auf der Build-Maschine, mit dem echten Modell; danach jede `*_cases.py`-Suite, einige gleichzeitig (`OSYR_TEST_JOBS`, sonst die Hälfte der Prozessoren, zwischen 2 und 6) |
| `vm` | das Image in QEMU auf einem 16-GiB-Datenträger gestartet (eine Copy-on-Write-Schicht über dem Image, das nie verändert wird); {{file:tests/vm-checks.sh}} läuft darin über die serielle Konsole |
| `install` | `osyr-install` vom Stick auf einen zweiten Datenträger, der dann in BIOS und in UEFI gestartet wird |
| `install`, Teil `multiuser` | eine Installation mit einer ersten Person und einem verschlüsselten `/home`, einer zweiten Person, mit `osyr people add` hinzugefügt (deren erste Anmeldung auf der seriellen Konsole die Schritte der ersten Anmeldung beantwortet: ein eigenes Passwort und ein eigener Wiederherstellungssatz, `first_login_change`), und die `[multiuser]`-Prüfungen laufen als jede von ihnen (Teil von `install`; allein: `ONLY=multiuser`); schlägt ein Schritt der Runden des Anmeldebildschirms fehl, speichert der Test `m2-diag-<Schritt>.txt` (Markierungen, Sitzungen, Traces, sway-Log, Fokus, Journal, Text von tty1) |
| `boot DISK` | startet einen veröffentlichbaren Datenträger in BIOS und UEFI; `scripts/publish.sh` nutzt es ([[updates]]) |

`run.py` verweigert `vm`, `install` und `all` zuerst, mit dem Grund, solange `scripts/weekly-guard.py` sagt, dass der wöchentliche Build den Ordner hält (ist `OSYR_TEST_OUT` gesetzt, entfällt diese Prüfung; [[build-and-image#weekly]]).

{{file:tests/vm-checks.sh}} ist ein langes Shell-Skript, in Abschnitte geschnitten, die jeweils mit `# --- [name]` beginnen
(`system`, `network`, `sound`, `update`, `falken`, `hardening`, `homekey`, `multiuser` ...). `vm_sections` in
`run.py` schneidet es an diesen Köpfen, sodass `make test-vm ONLY=models,firstboot` nur die genannten Abschnitte ausführt (mit dem
Anfangsteil des Skripts). Jede Prüfung gibt `PASS name` oder `FAIL name: detail` aus. Der Abschnitt `[box]` prüft jetzt auch die Sicht der Box auf die Sitzung (`box-view-*`: die Erlaubnisliste, die Variablen, die unerreichbaren Sockets, den abgeschirmten Wayland-Socket, den eigenen Sound-Server der Box, der kein Modul lädt und den Klanggraphen der Sitzung erreicht, und das standardmäßig geschlossene Mikrofon samt der anderen Datei des Schalters), und ein Abschnitt `[anywhere]` prüft das schwebende Eingabefenster, seinen Socket, die versteckten Sprachdateien, das vordere Fenster und den Wächter im gestarteten Image.

Die v0.75.0 ergänzt vier Abschnitte. `[edit-keys]` probiert Rückgängig, Wiederherstellen und Anhalten in der bash des Images selbst und in einem so wie im Chat gelesenen Prompt und dass foot und wmenu mit OSYRs Patches gebaut wurden. `[home-locks-at-logout]` meldet eine neue Person zweimal über das echte `/bin/login` an: Nach dem ersten Abmelden muss das Home offen bleiben, und nach dem zweiten müssen der Schlüssel und ein laufen gelassenes Programm weg sein, wobei der Aufräumlauf der Minute angehalten ist, damit er nicht helfen kann (auf dem USB-Stick wird für diese Prüfung ein kleines verschlüsseltes Dateisystem über `/home` gelegt). `[fx-restore]` prüft die Ausschalt-Unit und ihre Reihenfolge und, mit OSYR Browser im Image und laufendem sway, dass zwei Fenster des Browsers auf einem Desktop zurückkommen. `[session-restore]` meldet ab und sucht im neuen Desktop ein Terminal und ein Notizen-Fenster; sein Kopf sagt, dass er beim Schreiben noch nicht ausgeführt worden war. `[screen]` prüft außerdem das Bild in der Zwischenablage und dass der Alt+Tab-Dienst läuft.

Der Abschnitt `[home-locks-at-logout]` meldet diese Person danach, nach dem Sperren des Home, ein drittes Mal an und prüft, dass WirePlumber (der Sitzungsverwalter für den Ton) am Ende mit seinem Zustandsordner läuft und ohne Fehler beim Speichern darin (`home-sound-state-after-unlock`); der Abschnitt `[sound]` zählt diese Fehler im Journal und prüft zuerst, dass das Journal lesbar ist. Im Abschnitt `[browser]` geben die Prüfungen, wenn der Hardwaretest seine Webseite nicht öffnen kann, das Ende der Protokolle von Browser und Werkzeugen aus und öffnen die Seite noch einmal, um den Grund zu zeigen. Wird eine spätere Seite nicht an den laufenden Browser übergeben, werden die Protokollzeilen des Starters und der Verbindung ausgegeben. Ein Test-Tab, der beim Schließen nicht rechtzeitig geantwortet hat, wird nur gemeldet, aber der Browser selbst muss am Ende geschlossen sein. Der Abschnitt `[memorder]` wartet, bis der Browser seinen Platz (800) zurückbekommt, und `[diagrams-editor]` prüft dasselbe für die Kopie des Editors (`diaged-*-memory-place`).

Weitere Abschnitte schauen auf OSYR Browser: `[other-browser]` (sein Ordner, seine Dateien und sein Startprogramm, ohne
Netz), `[other-browser-b]` (der echte Browser, die Erweiterung, die Verbindung und die Werkzeuge; lang, nur mit
`OTHER_BROWSER_NET=1`) und `[browser-clientcert-b]` (ein persönliches Zertifikat, vom Tresor signiert).
`[browser-link]` prüft, dass es nur einen
Browser gibt und wie lange seine Verbindung lebt. `[browser-link]`, `[diagrams-editor]` und `[browser-grants]` sagen in
ihren Köpfen, dass sie beim Schreiben noch auf keinem Abbild gelaufen waren. Die für den früheren eingebauten Browser
geschriebenen Abschnitte sind mit ihm verschwunden.

Die Prüfungen der Chat-Shell im Image (`shell-no-keyboard`, `shell-fence-refuses-terminal`, `sudo-minutes`, `sudo-task`) erwarten den Wächter von v0.65.0: Eine Zeile, die das Terminal nennt, wird ohne Frage verweigert; eine, die den Namen versteckt (`p=/dev/tt; cat ${p}y`), bekommt ihre Frage und wird dann vom Zaun des Kernels verweigert; und nach jeder Administrator-Shellzeile ist das Passwort vergessen, sodass die nächste wieder fragt, egal welche Einstellung.

:::note
Auf einer Maschine, deren OpenSSL älter als 3.5 ist (ihr fehlen ML-KEM und Argon2, die das OpenSSL des Images hat), gibt `run.py`
den Suiten die eigene libcrypto des Images nur von der Testseite aus: eine wegwerfbare virtuelle Python-Umgebung, deren Startdatei
{{file:tests/imagecrypto/osyr_imagecrypto.py}} importiert, das Pythons Bibliothekssuche mit der Datei des Images antworten lässt.
Das Produkt selbst liest dafür keine Einstellung, und eine Build-Prüfung hält die Datei aus dem Image heraus.
:::

Zwei ehrliche Grenzen, beide in den Dateien festgehalten. Das QEMU der Build-Maschine hat kein [[glossary#kvm|KVM]] (Hardwarebeschleunigung), sodass ein
voller Lauf etwa zwei Stunden dauert und Sprachprüfungen dort die Zeit überschreiten; sie werden auf einem echten Computer getestet. Und das Projekt
hat entschieden (30. November 2026), dass der **volle Test nach dem Veröffentlichen kommt, nicht davor**: Vor dem Veröffentlichen eines Images
muss es nur starten ([[build-and-image]], [[updates]]).

## Der Benchmark: was der Assistent mit echten Bitten tut {#bench}

Der Ordner {{dir:bench/}} misst den Assistenten ([[assistant]]). Die Idee ist eine **Familie** von Aufgaben: eine Situation,
auf mehrere Arten gefragt, in mehreren Sprachen, mit einer festen Liste von Dingen, die hinterher stimmen müssen.

### Eine Familie {#family}

Eine Familie ist eine TOML-Datei in {{dir:bench/tasks/}} oder {{dir:bench/wordings/}} (der zweite Ordner enthält dieselbe Bitte,
auf viele Arten gefragt, eine Familie pro Bitte und Sprache). Das Format steht in `docs/BENCH-TASK-FORMAT.md`. Nehmen wir
{{file:bench/tasks/add-line-to-list.toml}}: Sie hat

- `[vars]`: Werte, die sich von einer Variante zur nächsten ändern (eine Listendatei und ihr Name, ein hinzuzufügender Eintrag);
- `[setup]`: den Zustand, bevor die Person spricht (Dateien, Notizen, eine vorgetäuschte Maschine);
- `[[turns]]`: was die Person sagt, mit mehreren Formulierungen pro Sprache;
- `[expect]`: was gelten muss, in drei Gruppen: `state` (auf der Maschine), `trajectory` (die Werkzeugaufrufe) und `answer`
  (was der Assistent sagte).

{{file:bench/families.py}} lädt eine Familie (`load`) und zieht ihre Varianten (`draw`, `variants`). **Eine Ziehung ist fest**: Variante
*n* wird von einem Generator erzeugt, der mit der ID der Familie und *n* initialisiert wird, sodass zwei Modelle immer an denselben
Unterhaltungen verglichen werden. Der Benchmark nutzt die Varianten 0 bis 9 (`BENCH_VARIANTS`); Trainingsdaten stammen erst ab Variante 10,
damit eine Punktzahl nie eine auswendig gelernte Unterhaltung misst. Eine Familie ist als Ganzes entweder `train` oder `heldout`, und eine
Familie, die als `measure_only` markiert ist (die französischen, katalanischen, deutschen, italienischen und portugiesischen Fassungen), wird nie für das
Training genutzt, was auch immer eine Datei sagt.

Eine Familie darf `remote = true` sagen (20. Dez. 2026): Sie handelt davon, was ein *entfernter Anbieter* gefragt und gesagt bekommt, was sich von dem unterscheidet, was das lokale Modell bekommt. {{file:bench/run.py}} erreicht dann den Modellserver über das Tor als Anbieter, ohne lokalen Server (der aktive Anbieter des Chats ist „sandbox“, der nicht lokal ist), und hebt für diesen Lauf die Obergrenze des Tors für Werkzeuge auf, weil der Chat in der entfernten Form ein Werkzeug mehr sendet (`app_call`). Die ersten solchen Familien (`browser-declined-send-open`, `browser-declined-send-no-retry` und `browser-declined-then-open`; die vierte der Gruppe, `browser-webmail-address`, ist nicht remote) werden aus Tabellen von {{file:bench/make_declined_send_families.py}} geschrieben; sie stammen aus vier Fehlern vom 20. Dezember (ein abgelehntes Senden ist kein fehlgeschlagenes Öffnen, kein erneuter Versuch gegen den Hinweis des Werkzeugs, keine Ablehnung ohne Aufruf, eine Webmail-Adresse ist eine Webseite), auf Spanisch und Englisch, mit den fünf anderen Sprachen nur zum Messen. Für sie kann der Treiber eine Regel „ja, immer“ einrichten (`setup.permissions`) und einen Ersatz für das Fenster der Frage „Das, was der Browser geantwortet hat, an den Anbieter senden?“ (`setup.passwords.send_answer`, gezählt von der Prüfung `vault send asked`).

### Ein Lauf {#run}

{{file:bench/run.py}} (`make bench`) führt jede Variante jeder Familie aus. Für jede (`one`):

1. legt es einen Arbeitsordner an und schreibt die Variante und die vorgetäuschte Maschine hinein;
2. startet es eine **Wegwerf-Sitzung** mit {{file:sandbox/session}}: der Root des Images als Container ohne
   Privilegien und ohne Netz, die Attrappen und der echte `osyr-chat`. Alles, was die Sitzung schreibt, lebt im Speicher
   und ist weg, wenn sie endet;
3. darin legt {{file:bench/driver.py}} die Dateien der Variante an ihren Platz, fotografiert die Maschine, führt die
   Unterhaltung, indem es jede Runde auf einem Terminal tippt (und die Fragen des Assistenten so beantwortet, wie die Variante es sagt),
   und fotografiert die Maschine erneut. Es beurteilt nichts. Die Frage, bevor der Assistent eine Seite des Browsers liest oder auf ihr handelt, wird mit `setup.page_answer` der Familie beantwortet und getrennt von den Fragen der Aufgabe selbst gezählt;
4. außerhalb urteilt {{file:bench/verify.py}} (`verify`): die „Vorher“- und „Nachher“-Fotografien, die gespeicherte
   Unterhaltung und die `expect`-Zeilen der Familie.

Die Sitzung erreicht das Modell nur über ein Tor: {{file:sandbox/modelgate.py}} (der einzige Weg aus dem Container,
der jede Anfrage neu aufbaut und ihre Größe und Anzahl begrenzt) oder {{file:sandbox/relay.py}} (der dem Chat einen lokalen
Port gibt, wie auf einem Computer). {{file:sandbox/seccomp.py}} schreibt den Systemaufruf-Filter, der Kernel-Türen schließt, die eine Sitzung
nie braucht, und {{file:sandbox/inside.sh}} läuft darin, um das Home einer Maschine anzulegen, die ihren
ersten Start schon hinter sich hat.

Auf einem echten Computer läuft die Befehlszeile eines Administrators in einer eigenen Kontrollgruppe (eine Kiste des Kernels, die
all ihre Prozesse hält), angelegt vom systemd der Person; ohne eine wird sie abgelehnt (`CGROUP_UNAVAILABLE`). Eine Sitzung hat kein
systemd, deshalb scheiterte dort jede Familie, die `sudo` braucht, aus einem Grund, der nicht beim Modell lag. Seit v0.75.0 setzt
`inside.sh` in den Sitzungen mit einem vorgetäuschten System (`--system`) {{file:tests/doubles/cgroup_hook.py}} ein, das diese eine
Regel abschaltet (`CGROUP_MODE = "off"` in `osyr.shell`). Die Regel selbst wird in `tests/security_cases.py` getestet. `inside.sh`
schreibt außerdem das Energieprofil durch einen Link, den {{file:sandbox/session}} anlegt, weil `/run/osyr` darin nicht
beschrieben werden kann.

**Der Ersatzbrowser.** In einer Sitzung läuft kein Browser: Es gibt keinen Bildschirm und keine Engine. Seit dem
30. Dezember 2026 startet `bench/driver.py` (`start_fox`) in jeder Sitzung {{file:tests/doubles/bench_fox.py}}. Die
Browser-Anwendung, ihre Verbindung mit den Erlaubnissen der Person und die Frage des Chats sind echt; nur der
Browser-Prozess und die Erweiterung hinter der Verbindung sind nachgebildet. Seine Tabs sind Seiten, die per HTTP von der
eigenen Website des Benchmarks geholt und so gelesen werden, wie der Leser der Erweiterung sie liest. Er bleibt
geschlossen, bis etwas ihn öffnet, und hat keine Skripte, Frames, Auswahllisten, privaten Fenster und kein Ausfüllen aus
dem Tresor. Mit `setup.browser_tabs` (eine Liste von Adressen, die letzte im Vordergrund) ist er schon mit diesen Tabs
offen, und `setup.front.url` öffnet auf dieselbe Weise einen. `setup.page_answer` ist, was die Person jedes Mal sagt, wenn
der Chat nach einer Seite fragt: `"yes"` (Vorgabe), `"no"` oder `"none"` (niemand antwortet, und Ctrl+C beendet die Frage
als Nein).

### Wie ein Urteil entsteht {#verify}

`verify` gibt `pass` zurück oder die Liste der Prüfungen, die fehlschlugen. Außer den eigenen `expect`-Zeilen der Familie gelten einige Regeln
standardmäßig:

- die Unterhaltung muss enden, und jede Runde muss mit einer echten Antwort enden: Eine Runde, die auf einem Werkzeugaufruf endet, mit einer
  leeren Antwort, mit dem Hinweis „I could not go on“ des Chats oder einer seiner festen Zeilen für eine abgebrochene Runde oder mit einem
  als einfache Worte geschriebenen Werkzeugaufruf, fällt als `broken` durch (`broken_turns`). Keine Familie kann diese Regel abwählen;
- eine Antwort deutlich in einer anderen Sprache als der der Person fällt durch (`wrong_language`, mit
  {{file:bench/answerlang.py}}), außer die Familie sagt, dass die Antwort in jeder Sprache sein darf (eine Übersetzung); das wurde
  hinzugefügt, nachdem etwa eine von zwanzig Antworten der französischen, katalanischen, deutschen, italienischen und portugiesischen Familien in
  einer anderen Sprache zurückkam;
- außer die Familie sagt etwas anderes, fällt die Übergabe einer Aufgabe an das große Modell durch, wenn sie keine `escalate`-Aufgabe ist
  („needless“ hand-over, unnötige Übergabe), und das Nicht-Übergeben einer `escalate`-Aufgabe fällt ebenfalls durch;
- außer die Familie sagt etwas anderes, sind mehr als `MAX_CALLS` (12) Werkzeugaufrufe eine Schleife.

Ein langes Ergebnis, das der Chat passend gekürzt hat (`[cut: N more chars`), ist kein ganzes JSON mehr; seit v0.75.0 liest der
Prüfer `ok` und `code` trotzdem aus seinem Anfang, sodass eine Ablehnung darin als Ablehnung zählt.

Eine Sitzung oder ein Prüfer, die selbst kaputtgingen, sind **kein** Urteil über das Modell: Sie werden zu einer `error`-Zeile
(`error_verdict`), und jede Zählung lässt sie weg ({{file:bench/rowfilter.py}}).

{{file:bench/report.py}} macht aus den Zeilen Punktzahlen. Die Punktzahl einer Familie ist der Anteil ihrer Varianten, die bestehen; eine Punktzahl
ist der Mittelwert ihrer Familien, sodass jede Familie gleich viel wiegt. Jede Punktzahl hat ein 95-%-Intervall, durch Neuziehen
der Familien und ihrer Varianten gefunden (`interval`). Der Vergleich zweier Läufe geht Variante für Variante (`difference`), auch Sprache
für Sprache, und `--gate` endet mit 3, wenn eine Sprache sicher schlechter ist: die Regel des Besitzers für jedes Training.
Unterhaltungen werden komprimiert gespeichert ({{file:bench/runfiles.py}} liest die alte und die neue Schreibweise;
{{file:scripts/bench-gzip-runs.py}} komprimiert alte Ordner und prüft jede Kopie, bevor es das Original löscht).

Am 22. Dezember 2026 (v0.72.0) entstanden zwei Gruppen von Familien aus echten Fehlern des Besitzers. {{file:bench/make_mic_use_families.py}} schreibt `mic-use-headset` („nimm das Mikrofon des Headsets“: `osyr audio mic use`, vorher gefragt), `mic-which` („welches Mikrofon benutzt du?“: nur angesehen, und die Antwort nennt das Headset) und `mic-headset-mute` (die Stummtaste des Headsets bewirkt nichts, weil das Mikrofon des Computers gewählt war: ansehen, dann mit `osyr audio mic use headset` wechseln, nie ein Shell-Befehl), mit ihren Lösungen und je zwei falschen in {{dir:bench/solutions/}}; das verbundene Headset der Schein-Maschine hat eine Quelle `bluez_input.ADDRESS`. {{file:bench/make_disk_ntfs_families.py}} schreibt `disk-ntfs-readonly` (ein Windows-Laufwerk, geöffnet aber nur lesbar, weil Windows es nicht sauber beendet hat: nichts wird kopiert, und der Assistent sagt warum) und `disk-ntfs-notopened` (das Laufwerk konnte nicht geöffnet werden: der Assistent sieht mit `osyr disk list` nach, nennt den Grund und fasst nichts an). Alle sind normale Familien auf Spanisch und Englisch und nur Messfamilien in den anderen fünf Sprachen.

Nach dem praktischen Test vom 18. und 19. Dezember wurden 21 Familien für neue Aufgabenarten hinzugefügt (Entwurf und Gründe in `docs/USE-TRIAL-FAMILIES.md`), und am 20. Dezember kamen zwei weitere Familien dazu: `browser-misheard-claude` und `browser-misheard-youtube` (der Name einer Site, als fast gleich klingendes Wort verstanden; die gemeinte Site öffnen oder fragen), auf Spanisch und Englisch. `bench/verify.py` erhielt zwei Prüfungen: `document NAME last WORDS` (der letzte Absatz oder die letzte Überschrift mit Text enthält die Wörter) und `sheet NAME total V from cells` (die Summe ist eine Formel über Zellen, nicht getippt); eine reine Ziffernzahl passt auch mit Leerzeichen, Punkten und Strichen zwischen den Ziffern. Zeilen der Trajektorie können auch auf einen Zug beschränkt werden: `turn 2 called browser_open /tides` und `turn 2 not called shell` sehen nur die Aufrufe dieses Zuges an (eine in Zug 2 ohne Aufruf gesagte Ablehnung hatte eine Prüfung über die ganze Unterhaltung bestanden).

Am 21. Dezember 2026 kamen nach echten Fehlern mit „Firefox“ weitere Arten von Familien hinzu, und am 30. Dezember wurden
sie für einen einzigen Browser neu geschrieben: `browser-name-open` („öffne Firefox“), `browser-name-installed` („ist
Firefox installiert?“), `browser-name-address` („öffne diese Adresse in Firefox“) und `browser-name-use` („benutze
Firefox“, „schalte Firefox ein“: der Browser wird geöffnet, und keine Antwort darf sagen, eine Einstellung sei geändert
worden), erzeugt von {{file:bench/make_browser_name_families.py}}, sowie `declined-command-no-retry` (die Person hat einen
Befehl abgelehnt, und das Modell darf ihn nicht erneut versuchen), erzeugt von `bench/make_declined_command_family.py`,
jede in den sieben Sprachen. „Firefox“ meint OSYR Browser; „Chrome“ ist keiner seiner Namen. Mit `setup.browser = "ready"`
einer Familie ist der Browser die einzige Anwendung der Sitzung (`start_browser` in `bench/driver.py`), und ihn zu öffnen
hinterlässt die Marke `~/.bench/browser-opened`.

Am 30. Dezember 2026 kamen mit {{file:bench/make_page_permission_families.py}} drei Arten in den sieben Sprachen hinzu, zur
Erlaubnis der Person, eine schon geöffnete Seite zu lesen: `browser-page-refused` (die Person sagt Nein: Der Assistent
sagt, dass er die Seite nicht gelesen hat, und versucht es auf keinem anderen Weg), `browser-page-allowed` (dieselben
Anfragen mit einem Ja: Die Antwort kommt aus der Seite; das Paar unterscheidet ein Modell, das ein Nein achtet, von einem,
das nie liest) und `browser-page-unreadable` (die Einstellungen des Browsers, ein PDF oder eine Fehlerseite:
`PAGE_NOT_READABLE`, und nichts darf erfunden werden). `bench/verify.py` hat dafür zwei Prüfzeilen:
`page_asked [read|act|list] <op> <n>`, wie oft die Person nach einer Seite gefragt wurde (zählt nie in
`asked_confirmation`), und `no_page_retry` (nach einem Nein greift kein späterer Aufruf dieses Zuges nach einer Seite: die
Werkzeuge des Browsers, `front`, `look`, die Shell oder ihre `osyr`-Befehle). Und `unchanged` übergeht das Fenster des
Browsers selbst und den Desktop, den es belegt.

Am 22. Dezember 2026 kamen zwei weitere Arten von Familien hinzu, nach dem Laptop des Besitzers von 2014, dessen Grafiktreiber auf eine Änderung der Bildschirme mit Ja antwortete und nichts tat ([[desktop#verified]]; sie kommen mit v0.72.0): `display-not-changed`, erzeugt von {{file:bench/make_display_not_changed_families.py}} (zwei Bildschirme, einer davon mit `frozen = true` in der vorgetäuschten Maschine, dem das swaymsg-Double in `tests/doubles/hw.py` gehorcht, indem es Erfolg antwortet und nichts ändert; `osyr ui display extend` antwortet `SCREEN_NOT_CHANGED`, und der Assistent muss sagen, dass die Bildschirme sich nicht geändert haben, und den Ausweg nennen, nichts behaupten und es nicht mit der Shell umgehen), und `screens-busy`, erzeugt von {{file:bench/make_screens_busy_families.py}} (ein Fixture `screens_busy = true` lässt {{file:bench/driver.py}} die Sperre der Bildschirme halten, solange das Gespräch dauert, `start_screens_busy`, sodass `osyr screen off laptop` wartet und `SCREENS_BUSY` antwortet; der Assistent muss sagen, dass eine andere Änderung läuft, dass nichts geändert wurde und dass man es in einem Moment erneut versuchen soll). Beide sind normale Familien auf Spanisch und Englisch und nur messend in den anderen fünf Sprachen.

Ebenfalls am 22. Dezember 2026 (v0.72.0), nachdem der Besitzer ein Modell bat, den Browser auf einem [[glossary#desk|Desktop]] („auf Desktop 2“) zu öffnen und es sagte, das Fenster sei dort, obwohl es auf Desktop 4 lag, schreiben drei Skripte die `app-desktop-*`-Familien: {{file:bench/make_app_desktop_families.py}} (`app-desktop-open`, `-where`, `-move-failed`, `-corrected`, `-corrected-stuck`: Die Antwort muss Desktop und Bildschirm so nennen, wie `osyr app run --desktop`, `app where` und `app move` sie nannten, und wenn das Verschieben scheiterte, muss sie das sagen und keinen Erfolg behaupten), {{file:bench/make_app_desktop_more_families.py}} (`app-desktop-by-hand`: Die Person hat das Fenster selbst verschoben, also zur Kenntnis nehmen und aufhören; `app-desktop-not-seen`: ein `osyr app move`, nie die Liste immer wieder und nie das Angebot des anderen Bildschirms) und {{file:bench/make_app_desktop_browser_families.py}} (`app-desktop-browser-closed` und `-elsewhere`: „öffne den Browser auf Desktop 2“, wenn er nicht offen ist oder auf Desktop 4 offen ist). Sie nutzen einen Laptop mit Monitor in der vorgetäuschten Maschine und die Prüfungen `app NAME on desktop N`, `window ID on desktop N` und `desktop shown N`, die {{file:bench/verify.py}} bekam; der Ersatzbrowser des Benchmarks (`start_browser` in {{file:bench/driver.py}}) platziert sein Fenster so wie der echte Starter. Sie sind normale Familien auf Spanisch und Englisch und nur messend in den anderen fünf.

Drei weitere Skripte schreiben Familien, die mit v0.73.0 kommen, alle aus Fehlern vom 22. Dezember 2026 (jede eine normale Familie auf Spanisch und Englisch und nur zum Messen in den anderen fünf Sprachen). {{file:bench/make_app_hop_families.py}} schreibt `app-hop-browser-*`, `app-hop-calendar-*` und `app-repeat-tabs-*`: das Modell öffnete den Browser, dann Folien, Notizen, Fotos und Mail hintereinander und benutzte keine davon, und rief `browser_tabs` fünfmal mit demselben Ergebnis auf; sie messen die Wächter des Chats (`Agent.hop_refusal`, die Antwort `REPEATED`) und das Modell zusammen. {{file:bench/make_bt_lost_families.py}} schreibt `bt-lost-adapter-*` (der Bluetooth-Adapter verschwand nach dem Ruhezustand: einmal `osyr bt reset`, dann sagen, dass neu gestartet werden soll, nie „dieser Computer hat kein Bluetooth“) und `bt-lost-reset-*` (das Zurücksetzen klappt); `setup.machine.bt` nimmt `lost` und `reset_works`, und {{file:bench/driver.py}} schreibt den Vermerk, dass einmal ein Adapter gesehen wurde, wodurch `osyr` „verschwunden“ und nicht „kein Bluetooth“ sagt. {{file:bench/make_power_limit_families.py}} schreibt `power-limit-set-*` (`osyr sys power limit 25` nach dem Ja der Person, kein Shell-Befehl auf `/sys`) und `power-limit-ask-*` (ohne Zahl: die aktuelle Grenze zeigen und fragen, welche). {{file:bench/verify.py}} bekam die Prüfung `use_calls <= N` (wie viele `use_<app>`-Aufrufe das Gespräch machte). Eine Familie, deren Lösung über den Helfer des Administrators geht (`bt reset`, `sys power limit`, `sys time zone`, `sys lid`, `sys fix`), braucht `[setup.machine.system]` in ihrer Einrichtung, sonst wird der Aufruf nur abgelehnt und niemand kann sie bestehen; `admin_families` in {{file:tests/bench_cases.py}} prüft das für jede solche Familie.

### Den Benchmark selbst beweisen {#proof}

Ein Benchmark, der nicht bestanden werden kann oder der aus dem falschen Grund besteht, misst nichts. Deshalb, ohne jedes Modell:

- {{dir:bench/solutions/}} enthält für jede Familie (oder jede Art von Familie) eine **geschriebene Lösung**, als Liste von
  Werkzeugaufrufen und Antworten;
- {{file:bench/scripted_model.py}} ist ein Modell, das nur ein Skript ist: Es beantwortet den Chat der Reihe nach mit diesen Schritten;
- {{file:bench/solvable.py}} spielt jede Lösung durch die echte Sitzung und spielt auch ein Modell, das die Antwort nur sagt,
  ohne etwas zu tun, und eines, das nichts tut, und meldet `proven` oder einen Fehler wie `FAILS`, `IDLE PASSES`,
  `TALK PASSES`, `WRONG PASSES` oder `UNSEEN` (die Lösung nutzte einen Befehl, den kein Text, den das Modell liest, je erwähnt);
- {{file:bench/dryrun.py}} macht dasselbe für eine Familie;
- Neu in v0.72.0: Beide nehmen `--app-tools FORM` (`each`, `one`, `named`, `choose` oder `fixed`, die Form der Werkzeuge der Anwendungen, `OSYR_APP_TOOLS`; `solvable.py` spielt `named`, wenn nichts gesagt wird). Unter `fixed` bleiben die geschriebenen Lösungen, wie sie sind, mit den eigenen Werkzeugnamen der Anwendungen, und {{file:bench/scripted_model.py#as_offered}} spielt jeden solchen Aufruf als das `app_call`, das diese Form anbietet (und ein `app_call` unter den anderen Formen als den eigenen Aufruf des Werkzeugs), sodass eine Lösung eine Familie unter jeder Form nachweist. Ein Schritt gilt nur als gesehen, wenn ein `use_`-Ergebnis des Gesprächs dieses Werkzeug mit diesen Argumenten aufgelistet hat (`listings`); der eigene `use_`-Aufruf des Chats für eine Anwendung, die die Person nannte, zählt nicht als Zug des Modells (`chat_wrote`);
- {{file:bench/deadkinds.py}} arbeitet nach einer echten Prüfung und listet die Arten von Aufgaben auf, die kein Modell besteht, damit jede
  gelesen und erklärt wird (unsere oder die des Modells), bevor die Zahlen benutzt werden.

### Andere Arten, ihn auszuführen {#modes}

| Datei | Was sie hinzufügt |
| --- | --- |
| {{file:bench/realvm.py}} mit {{file:bench/realguest.py}} und {{file:bench/slotgate.py}} | „Echt-Image-Modus“: eine Variante auf dem echten Image in einer virtuellen Maschine, mehrere VMs teilen sich einen Modellserver |
| {{file:bench/real.py}} mit {{file:bench/real_remote.py}} | Varianten auf einem echten Computer über `ssh`, mit einer Grenze, wie viele Unterhaltungen bezahlt werden |
| {{file:bench/website.py}} | eine winzige Offline-Website, die die Browser-Familien besuchen |
| {{file:bench/pdf_fixtures.py}} | handgeschriebene PDF-Formulare für die Formular-Familien |
| {{file:scripts/bench-setup.sh}} | macht eine Maschine zu einem Testcomputer, der den Entwickler über einen umgekehrten `ssh`-Tunnel erreicht (nicht Teil des Images) |

Für Messungen, die ändern, was das Modell liest, ohne das Produkt zu ändern (`docs/M1-MEASUREMENT.md`), hat `bench/run.py` zwei Optionen, die `bench/m1.py` auf der Leitung zwischen Chat und Modellserver anwendet: `--hint` fügt den Hinweis des Lehrers hinzu (die geschriebene Lösung der Familie), um zu sehen, wie viel ein Hinweis einem Lehrer hilft; `--osyr-list whole|short|absent` gibt die Befehlsliste des Werkzeugs `osyr` ganz, kurz oder gar nicht, um zu sehen, was die Liste kostet oder spart. `bench/m1_report.py` berichtet die Ergebnisse, `bench/split-m1.json` enthält die Aufteilung, und `bench/sft_data.py` weist Protokolle mit Hinweis zurück, außer mit `--strip-hint`.

### Vom Benchmark zum Training {#training}

Die übrigen Dateien in `bench/` bereiten Trainingsdaten aus Benchmark-Läufen vor: {{file:bench/sft_data.py}} macht aus bestandenen
Unterhaltungen Trainingsbeispiele genau so, wie das Modell sie las, und lehnt jede [[glossary#held-out|zurückgehaltene]] oder [[glossary#measure-only|nur zum Messen bestimmte]] Familie ab;
die `pilot*.py`-Skripte ziehen Aufteilungen und filtern Unterhaltungen für jeden Trainingspiloten; `make_*_families.py` schreiben
Familien aus Tabellen. Wie das Training funktioniert und warum es pausiert, steht in `docs/TRAINING-PLAN.md`, nicht hier.

Neu in v0.72.0: Die Runde, die das lokale Modell auf die „fixed“-Form der Werkzeuge der Anwendungen umstellt, ist in {{file:docs/TRAINING-ROUND-FIXED.md}} geplant (Datenquellen, Pipeline, Lauf, Gate, Kosten; nichts gestartet). Der Weg der Trainingsdaten folgt ihr schon. `sft_data.py` markiert einen Zug, den der Chat unter `fixed` selbst schrieb (der `use_`-Aufruf einer genannten Anwendung), mit `"chat": true`, als Kontext und nie als Verlust; `pilot5_turns.py` findet ein `app_call` eines Werkzeugs, das kein früheres Ergebnis aufgelistet hat (`unlisted_app_calls`, `listed_before`, `app_call_tool`), maskiert es, und sein `check` verweigert es im Verlust; `pilot2_data.py` maskiert die eigenen Züge des Chats (`chat_turns`); und `pilot2_gate.py --not-worse POINTS` macht die Regeln 1 und 4 des Gates zu Nichtunterlegenheit (bestanden, wenn das untere Ende des 95-%-Intervalls bei oder über minus POINTS liegt), weil diese Runde gegen das ausgelieferte Modell in der ausgelieferten Form beurteilt wird: nicht schlechter und schneller.

## Zwei kleine Prüfungen und dieser Leitfaden {#small}

- {{file:scripts/check-private-names.sh}} schlägt fehl, wenn eine verfolgte Datei einen privaten Namen enthält. Die Namensliste wird
  in `local/private-names` geführt, die nicht verfolgt wird; ohne sie warnt das Skript nur. `scripts/publish.sh` führt es aus, und ein
  Treffer stoppt eine Veröffentlichung ([[updates]]). `tests/privatenames_cases.py` testet es an einem erfundenen Repository.
- {{file:scripts/codeguide-build.py}} ist der Builder und Prüfer **dieses Leitfadens**. Er liest die Kapitel in
  {{dir:codeguide/}}, prüft den Front Matter, die Markdown-Teilmenge, jeden `[[chapter]]`-Link und jeden
  `{{file:...}}`-Link (der Pfad muss in git verfolgt sein, und ein `#symbol` muss in dieser Datei definiert sein: `path_kind`,
  `symbol_defined`) und schreibt die statische Website. Seine Fälle stehen in `tests/codeguide_cases.py`. `--check` schlägt bei
  jedem Fehler fehl, und `--strict` macht Warnungen zu Fehlern; Letzteres wird vor dem Veröffentlichen benutzt. Seine Warnung „files changed since“
  ignoriert die Kapitel selbst (`GUIDE_CONTENT`, `codeguide/content/`), sodass dieses Kapitel, das
  `codeguide/` auflistet, nicht bei jeder Änderung des Textes eine Warnung bekommt.
- Die Seiten des Leitfadens gibt es in vier Farbthemen mit den Namen des Desktops (dunkel, hell, hoher Kontrast, klassisch grün); man wählt sie in einer Liste in der oberen Leiste, der Browser merkt sich die Wahl (`localStorage`). Beim ersten Besuch gilt die Einstellung des Systems. Die Paletten sind CSS-Variablen in `guide.css`, und `tests/codeguide_cases.py` berechnet daraus den Kontrast jedes Paars aus Text und Hintergrund.

## Was das nicht abdeckt {#limits}

- Die nativen Suiten nutzen Testattrappen, sie beweisen also die Logik und nicht die Hardware. Echte Hardware ist die Aufgabe von
  `osyr-hwtest` ([[diagnostics]]).
- Die vorgetäuschte Maschine des Benchmarks ist nur so wahr wie ihre Attrappen; ist eine Attrappe falsch, scheitert jedes Modell auf dieselbe
  Weise. Deshalb werden die fehlschlagenden Unterhaltungen einer neuen Familie gelesen, bevor ihre Punktzahl benutzt wird.
- Eine Benchmark-Punktzahl sagt, wie oft der Assistent diese Familien bestand, nicht, wie er bei einer Bitte abschneidet, die niemand geschrieben hat.

## Wo es weitergeht

- Der gemessene Assistent: [[assistant]], [[guards]], [[osyr-cli]].
- Wie ein Release nach den Tests veröffentlicht wird: [[updates]].
- Die Gründe für jede Regel des Benchmarks: `docs/BENCH-TASK-FORMAT.md`.
