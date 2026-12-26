---
id: the-box
title: "Die Box: Programme, die nicht in OSYR sind"
short: Die Box
summary: Warum das System keinen Paketmanager hat und wie osyr box pro Person einen Debian-Container für alles andere hält und wie osyr app Programme öffnet und in sie tippt.
commit: acdc79aa
---

## Warum es diesen Baustein gibt {#why}

Das System von OSYR wird durch ein Update **als Ganzes ersetzt** ([[updates]]): Die Dateien des laufenden Systems sind ein Image, nichts, das eine Person Paket für Paket bearbeitet. OSYR hat also keinen Paketmanager (kein `apt`, kein `dnf`). [[glossary#buildroot|Buildroot]], das Werkzeug, das das Image baut ([[build-and-image]]), erzeugt überhaupt keine Binärpakete.

Menschen wollen trotzdem mehr Programme: einen Videoplayer, ein Zeichenwerkzeug, ein Python-Modul für ein Skript. OSYRs Antwort ist **die Box**: ein Container mit Debian stable darin, in dem Programme mit Debians eigenem Paketmanager installiert werden. Ein **Container** ist eine Menge von Prozessen, die ihre eigene Kopie der Dateien des Systems sehen, während sie sich den Kernel des Computers teilen. Das Programm, das ihn ausführt, ist **podman**, das als die Person arbeitet, ohne root.

Es gibt eine Box pro Person. Sie wird erzeugt, wenn zum ersten Mal etwas installiert wird. Sie liegt im eigenen Ordner der Person (`~/.local/share/containers`), sodass ein Systemupdate sie nicht berührt. `box.py` tut selbst nichts in Sachen Verschlüsselung: Auf einer installierten Festplatte liegt die Box einfach im verschlüsselten Home der Person ([[people-and-homes]]); auf dem USB-Stick, dessen Home nicht verschlüsselt ist, ist es auch die Box nicht.

:::why
Die Box hält zuerst das System sauber. Ein Programm in der Box läuft als die Person, sieht die Dateien der Person, zeigt Fenster und spielt Ton ab und kann die Dokumente lesen und ändern (der Kopf der Datei sagt das). Was es *nicht* sieht, sind die Ordner, die Schlüssel und Passwörter enthalten, OSYRs eigener Zustand und die eigenen Sockets der Sitzung, über die es außerhalb der Box handeln könnte, wie der nächste Abschnitt zeigt.
:::

Drei Dateien machen den Baustein:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}: die Box selbst und `osyr box`.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}}: `osyr app list|run|stop`, Programme öffnen (auch die von OSYR).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}}: `osyr app type` und `osyr app key`, die Tastatur eines offenen Programms.

Alle drei sind Befehle des einen Programms `osyr` ([[osyr-cli]]) und antworten in derselben Ergebnisform.

## Was die Box sieht und was nicht {#sees}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#make_container}} baut die Box mit einem `podman create`; was sie sieht, ist die Liste von {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view_args}}:

- der Home-Ordner der Person, unter demselben Pfad (`-v $HOME:$HOME`);
- anstelle des Laufzeitordners der Sitzung (`$XDG_RUNTIME_DIR`) **ein eigener Ordner** (`VIEW`, nächster Abschnitt);
- `/etc/localtime`, nur lesbar; `/dev/dri` (Grafik), wenn es existiert; und der Ordner der X11-Sockets (`X11_DIR`, `/tmp/.X11-unix`), damit Programme, die nur X11 sprechen, das Xwayland der Sitzung erreichen können.

**Versteckt** davor ist die Liste `HIDDEN` in `box.py`, die aus `HIDDEN_DIRS` in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/zones.py}} stammt: `.ssh`, `.gnupg`, `.password-store`, die Schlüsselbunde, OSYRs Einstellungen, Gespräche und Protokolle, Falkens Aufzeichnungen, der eigene Speicher der Box, die eigenen Einstellungen von podman (`~/.config/containers`) und die Ordner, in denen der andere Browser Programme zum Ausführen oder Laden findet (`BROWSER_CODE_DIRS`: `~/.mozilla/native-messaging-hosts` und seine Verwandten, [[the-box#other-browser]]). Jeder ist von einem leeren Ordner im Speicher bedeckt (`COVER`, ein kleines `tmpfs`, mit `notmpcopyup` eingebunden, sodass das, was darunter liegt, nicht hineinkopiert wird). `~/osyr-keys`, für die Shell und die Dateiwerkzeuge ein Schlüsselordner, ist der einzige, den die Box nicht abdeckt.

Zwei Einzelheiten lassen die Abdeckung halten:

1. Jeder versteckte Ordner wird **vor der Box** angelegt, privat, sodass auch ein später erscheinender Ordner abgedeckt ist.
2. Jeder Ordner *über* einem versteckten (`~/.config` über `~/.config/osyr`) wird auf sich selbst eingebunden (`folders_above_hidden`), weil ein Mount-Punkt nicht umbenannt werden kann. Ohne das könnte ein Programm `~/.config` umbenennen und ein neues `.config/osyr` anlegen, das der Assistent dann läse.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#check_folders}} lehnt ab (`BOX_BAD_FOLDER`), wenn einer dieser Ordner ein Link, eine Datei oder nicht der Person gehört: Die Engine würde die Abdeckung dorthin legen, wohin der Link zeigt, und den echten Namen frei lassen.

:::note
Die Variablen der Box werden aus dem Nichts gebaut (`env_args`; `podman exec` gibt keine des Aufrufers weiter): der Bildschirm, der Sound-Server, die Sprache. Es gibt kein `SWAYSOCK` und keinen Agent-Socket; der Sitzungsbus ist namentlich abgeschaltet (`DBUS_SESSION_BUS_ADDRESS=disabled:`), sodass Desktop-Hinweise der Programme der Box nicht erscheinen; `WAYLAND_DISPLAY` wird nur gesetzt, wenn der abgeschirmte Socket existiert; git in der Box hält seine Einstellungen in `~/.config/osyr-box/gitconfig` (`GIT_CONFIG_GLOBAL`). Innen ist es die Identität des Benutzers (`--userns=keep-id`).
:::

### Der Ordner der Sitzung: eine Erlaubnisliste {#view}

Der Laufzeitordner der Sitzung enthält den Sitzungsbus, den Socket des Benutzer-Managers, swayss Steuer-Socket, die Sockets von PipeWire und OSYRs eigene Dateien (darunter den Posteingang der Stimme). Ein Programm, das sie erreichte, könnte Programme außerhalb der Box starten. Deshalb bekommt die Box seit Layout 4 `$XDG_RUNTIME_DIR/osyr-box`, dort eingebunden, wo der Ordner der Sitzung liegt, und {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#view}} legt bei jedem Start der Box (nach dem Leeren) nur zwei Dinge hinein:

- `pulse/native`, ein harter Link auf den Socket des **eigenen** Sound-Servers der Box (unten), nie auf den der Sitzung;
- `wayland-0`, ein harter Link auf einen Wayland-Socket, den sway als **abgeschirmt** behandelt.

Nichts, was später im Ordner der Sitzung erscheint, ist von der Box aus zu sehen. `box.py` berührt den Ordner nur über Ordner, die ohne Links zu folgen geöffnet wurden, weil die Programme der Box dort schreiben können.

Den abgeschirmten Socket macht {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/wlsec.py#sandboxed_socket}}, ein paar Zeilen Python, die das Wire-Protokoll von Wayland direkt sprechen: Sie bitten sway über das Protokoll `wp_security_context_manager_v1` um einen lauschenden Socket, dessen Clients als abgeschirmt markiert sind (Engine `org.osyr.box`, App-Id `osyr-box`). sway verbirgt diesen Programmen dann die privilegierten Protokolle: Tippen oder Zeigen für die Person, den Bildschirm kopieren, die Zwischenablage ohne Fokus lesen, die Liste aller Fenster, Leisten über allem, den Sperrbildschirm. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#wayland_listener}} legt pro sway (nach swayss Prozess-ID) einen solchen Socket in OSYRs eigenem Ordner an und verwendet ihn wieder. Lehnt sway ab, bekommt die Box gar keinen Wayland-Socket, und ihre Programme weichen auf X11 aus.

### Der Ton: ein eigener Server {#sound}

Der PulseAudio-Socket der Sitzung (von `pipewire-pulse` bedient) lädt jedes Modul, um das ein Client bittet, und ein Modul läuft außerhalb der Box. Deshalb ist das `pulse/native` der Box der Socket von {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-pulse.service}}, einer Benutzer-Unit, die `box.py` bei Bedarf startet (nie aktiviert). Sie lädt kein Modul, um das ein Client bittet (`pulse.allow-module-loading = false`), liest nur die Einstellungen des Images (`PIPEWIRE_CONFIG_DIR=/usr/share/pipewire`) und spielt in denselben Klanggraphen. Kann sie nicht starten, bekommt die Box keinen Ton, nie den Socket der Sitzung.

Eine Konstante, `MICROPHONE` in `box.py` (`False` seit v0.71.0, Entscheidung des Eigentümers: die Programme der Box spielen Ton ab, können aber nicht aufnehmen; kein Befehl schaltet sie ein: was das Mikrofon öffnet, ist eine Erlaubnis für ein Programm, unten), wählt ihre Einstellungsdatei: {{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse-mic.conf}} (Ton hinaus und herein) oder {{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-pulse.conf}}, deren Clients mit dem Zugriff `osyr-box` kommen; das WirePlumber-Skript {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/scripts/client/osyr-box-access.lua}} (geladen von {{file:board/osyr/rootfs-overlay/usr/share/wireplumber/wireplumber.conf.d/50-osyr-box.conf}}) gibt ihnen dann keinen Aufnahmeknoten. WirePlumber selbst liest nur die Einstellungen und Skripte des Images ({{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/wireplumber.service.d/osyr-config.conf}}), sodass eine Datei im Home die Aufnahme nicht zurückgeben kann. Die Wahl wird in `$XDG_RUNTIME_DIR/osyr/box-pulse.env` geschrieben, die die Box nicht sieht; nennt diese Datei die andere (eine Sitzung, die mit dem Schalter andersherum gestartet wurde), wird der Server neu gestartet.

*Neu in v0.72.0: der nächste Absatz.* Ein Programm kann das Mikrofon trotzdem bekommen, über einen zweiten Tonserver, der nicht der der Box ist: siehe „Das Terminal der Person, die Kamera und das Mikrofon“ ([[the-box#terminal]]).

### Dateien, die die Sitzung ausführt: nur lesbar {#session-files}

Ein Programm der Box schreibt im Home als die Person, und manche Dateien des Homes werden später außerhalb der Box ausgeführt: von bash, sway, dem Benutzer-Manager, dem Sound-Server, git. Diese Orte stehen in `zones.py` (`SESSION_FILES`, `SESSION_DIRS`: `.bashrc`, `.profile`, `.config/sway`, `.config/systemd`, `.config/autostart`, `.config/pipewire`, `.gitconfig` und mehr), und `view_args` bindet jeden davon **nur lesbar** auf sich selbst in die Box ein. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#session_places}} legt zuerst einen fehlenden an, damit der Mount einen Platz hat: leer, außer `.bash_profile` und `.inputrc`, die mit dem erzeugt werden, was bash und readline ohne sie lesen würden (`MADE_CONTENT`). Ein Link dort hält die Box mit `BOX_BAD_FOLDER` an. `~/.local/bin` und `~/.local/lib` bleiben absichtlich beschreibbar: Nichts aus der Sitzung läuft von dort.

### Die Einstellungen von podman {#podman}

Ohne Hilfe liest podman auch Einstellungen aus `~/.config/containers`, wo eine Datei dem nächsten Container einen Hook geben könnte, der außerhalb läuft, oder einen beliebigen Ordner in ihn einbinden. Jeder podman-Aufruf von OSYR läuft mit {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#podman_env}}: `CONTAINERS_CONF`, `CONTAINERS_STORAGE_CONF` und `REGISTRY_AUTH_FILE` zeigen auf die Dateien des Images in {{dir:board/osyr/rootfs-overlay/usr/share/containers/osyr}}, und Variablen, die podman woandershin schicken würden, werden verworfen (`PODMAN_ENV_DROP`). Was die Variablen nicht schließen können, schließt das Verstecken von `~/.config/containers` vor der Box. Die festgesteckte Datei {{file:board/osyr/rootfs-overlay/usr/share/containers/osyr/containers.conf}} sagt dem Netzwerk der Box (pasta) außerdem, die eigene Adresse des Computers nicht in die Box abzubilden (`--map-guest-addr none`). Ein Ordner, der dort nicht leer ist, wird pro Start einmal im Protokoll vermerkt (`BOX_PODMAN_CONFIG_IGNORED`).

### Die Layout-Nummer {#layout}

Was die Box versteckt, kann sich zwischen OSYR-Versionen ändern. Die Box trägt ein Label, `osyr.box.layout`, und `box.py` hat `LAYOUT` (derzeit 4: Layout 3 fügte die Ordner des anderen Browsers hinzu, Layout 4 den eigenen Laufzeitordner der Box und die nur lesbaren Dateien der Sitzung). Ein Mount lässt sich nicht zu einer bestehenden Box hinzufügen, also baut der nächste Befehl, der die Box benutzt, sie mit {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#remake}} neu, wenn das Label niedriger als `LAYOUT` ist, und behält ihre Programme (`ensure`). Eine Box, der nur der X11-Ordner fehlt, wird nicht von selbst neu gebaut: `osyr box status` und `osyr app run` verweisen auf `osyr box upgrade`, das sie von Hand neu baut.

Eine Box bekommt ihren Platz, wenn der Speicher ausgeht, beim Bauen (`--oom-score-adj=700`, [[login-and-session#memory]]). Layout 3 kam in derselben Version, also bekommt eine ältere Box, die von selbst neu gebaut wird, diesen Platz auch. Eine Box mit Layout 3 ohne ihn (nur aus einem Build zwischen den beiden Änderungen) wird nie stillschweigend neu gebaut: `memory_place` liest den Wert mit `podman inspect`, und der Start der Box und `osyr box status` sagen, dass `osyr box upgrade` sie neu baut.

## Die Box sicher neu bauen {#remake}

`remake` ist der sorgfältige Teil von `box.py`:

1. Es schaut zuerst auf alles, was ablehnen kann (eine übrig gebliebene alte Box, `BOX_UPGRADE_LEFTOVER`; die Ordner; der freie Platz, etwa die Größe der Box plus `MIN_FREE_MB`), damit nichts für ein Neubauen angehalten wird, das nicht gut enden kann.
2. Es hält die Box an und speichert sie als Image (`podman commit`, Name `KEEP_IMAGE`).
3. Es baut die neue Box aus diesem Image unter einem anderen Namen (`NEW`, `osyr-box-new`) und startet sie.
4. Erst dann wechseln die Namen: Die alte Box wird zu `OLD`, die neue nimmt den Namen, die alte wird gelöscht.

Hält irgendetwas es auf (ein Fehler, Strg+C, das Zeitlimit des Chats), wird die alte Box unter ihrem Namen zurückgelegt. Ein Befehl, der stirbt, ohne die Chance dazu zu haben, wird vom nächsten aufgeräumt ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#settle}} und `tidy`), sodass niemandem „keine Box“ gesagt wird, während die Programme in einem Überbleibsel sitzen. Eine Sperrdatei (`remake.lock`, `remake_lock`) erlaubt ein Neubauen zur Zeit; ein anderer Befehl bekommt `BOX_BUSY`. Ein Neubauen wird abgelehnt, ohne dass etwas angehalten wird, solange ein Programm der Box läuft (`BOX_PROGRAMS_OPEN`, mit seinem Namen) oder die Kamera (`BOX_CAMERA_IN_USE`) oder das Mikrofon (`BOX_MICROPHONE_IN_USE`, v0.72.0) hat. `osyr box upgrade` macht es von Hand.

## Die Befehle von `osyr box` {#box-commands}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#register}} listet sie auf:

| Befehl | Was er tut |
| --- | --- |
| `osyr box status` | ob die Box existiert und läuft, was installiert ist, freier Platz |
| `osyr box install NAME...` | legt die Box bei Bedarf an, dann `apt-get install` darin |
| `osyr box remove NAME...` | `apt-get remove --autoremove`; nur was über `install` installiert wurde |
| `osyr box search WORDS...` | `apt-cache search`, Bibliotheks- und `-dev`-Pakete zuletzt sortiert |
| `osyr box list` | die verlangten Programme und die in der Box gefundenen Anwendungen |
| `osyr box run COMMAND...` | führt einen Befehl in der Box aus (Standard-Zeitlimit 120 s, `--timeout`) |
| `osyr box shell [FOLDER]` | ein Terminal in der Box, nur für die Person (nächster Abschnitt) |
| `osyr box term PROGRAM...` | ein Programm der Box mit Terminal, nur für die Person; `--camera` gibt ihm die Kamera, `--microphone` das Mikrofon (v0.72.0); `--camera --microphone` beides in einem Container (beide Erlaubnisse sind nötig) |
| `osyr box camera [allow\|forget PROGRAM [FILE]]` | welche Programme der Box die Kamera benutzen dürfen, nur für die Person |
| `osyr box microphone [allow\|forget PROGRAM [FILE]]` | welche Programme der Box das Mikrofon benutzen dürfen, nur für die Person (v0.72.0) |
| `osyr box repair-home PATH...` | Dateien des Homes, die ein Programm der Box einem anderen Besitzer gab, wieder der Person |
| `osyr box update` | `apt-get upgrade` in der Box; sein Hinweis sagt, dass dies nicht OSYRs Update ist |
| `osyr box upgrade` | baut eine ältere Box neu, behält ihre Programme |
| `osyr box convert FILE --to FORMAT` | wandelt ein Dokument mit LibreOffice um (nächster Abschnitt) |
| `osyr box reset` | löscht die Box und ihre Programme, nie die Dateien der Person; fragt zuerst |

Einige wissenswerte Einzelheiten:

- **Namen sind Argumente, nie Shell-Text.** Ein Programmname muss vollständig auf `PACKAGE` passen (Kleinbuchstaben, Ziffern, `+`, `.`, `-`) und ein Suchwort auf `SEARCH_WORD`; `check_names` lehnt andere mit `BOX_BAD_NAME` ab. Sie werden einzeln über `root(...)` an `apt-get` übergeben. In der Box ist die einzige übrig gebliebene Shell-Zeile eine feste Schleife ohne ein Wort von außen (`refresh_apps`).
- **„root“ in der Box ist nicht root des Computers.** `root()` führt `podman exec --user 0` aus, einen Administrator nur innerhalb des Containers.
- **Paketlisten** werden erneut geladen, wenn sie älter als ein Tag sind (`LISTS_MAX_AGE`); unterhalb von `MIN_FREE_MB` (500 MB) frei wird nichts installiert.
- **Zustand** liegt in `~/.local/share/osyr/box/`: `installed.json` (was verlangt wurde, nicht die Abhängigkeiten), `apps.json` (die gefundenen Anwendungen, siehe unten), `lists`, `remake.lock` und `run.out`/`run.err`.
- **Namen, die Leute sagen und die nicht die von Debian sind.** {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#resolve}} läuft vor `apt-get`. Ein Name, der kein Debian-Paket ist (`is_package`, ein `apt-cache show`), aber in der geprüften Tabelle {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box_names.json}} steht (25 Namen, zum Beispiel `firefox` für `firefox-esr`, `python` für `python3`, `node` für `nodejs`), wird durch das Paket ersetzt, das die Tabelle nennt. Die Box sagt es bei der Arbeit (`firefox: installing Debian's firefox-esr`), das Ergebnis führt es unter `chosen` auf und `installed.json` behält den Paketnamen. `well_known` liest die Tabelle noch einmal als Daten: ein Eintrag, dessen Name oder Ziel kein gültiger Paketname ist, wird verworfen. Ist das Ziel auch im Debian der Box nicht vorhanden, lautet die Antwort `BOX_NO_SUCH_PROGRAM` mit `debian_name` und der Anmerkung der Tabelle (bei `telegram`: dass Debian 13 `telegram-desktop` nicht führt und die Webversion im Browser funktioniert). Ein Name, der schon ein Paket ist, wird nie ersetzt.
- **Fehler tragen einen Hinweis für das Modell**: `install` mit einem unbekannten Namen gibt `BOX_NO_SUCH_PROGRAM` zurück. Der Text nennt bis zu fünf ähnliche Namen (`similar`, mit `apt-cache search --names-only` für den Namen und dann seine zwei längsten Teile, Bibliotheken, `-dev` und Ähnliches zuletzt; auch in `data.similar`) und sagt, „osyr box search“ zu benutzen; ein fehlendes Python-Modul in `run` legt `python3-<Name>` nahe (auf diesem Weg gibt es kein `pip`).
- **`box run` und Fenster.** Es führt den Befehl mit Dateien für die Ausgabe aus, nicht mit Pipes, und beobachtet währenddessen die [[glossary#sway|sway]]-Fenster ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#new_windows}}). Erscheint ein Fenster der Box, wird der Befehl auf einem eigenen Arbeitsbereich weiterlaufen gelassen, und das Ergebnis sagt `running`; sonst wartet es auf das Ende. Die dem Modell gegebene Ausgabe wird bei `OUT_MAX` abgeschnitten.
- **Lesende Befehle legen nie die Box an.** `search` ohne Box sagt `BOX_NOT_CREATED` und sagt, wie man installiert.

### Das Terminal der Person, die Kamera und das Mikrofon {#terminal}

`osyr box shell` und `osyr box term` öffnen die Box im eigenen Terminal der Person: `shell` führt bash mit dem Prompt `(box)` und OSYRs Tasten für Rückgängig und Wiederherstellen aus (Strg+Z, Strg+Y, [[desktop#editkeys]]; `shell_rc` schickt ihren Text mit, weil die Box die Datei nicht sieht), `term` ein Programm (zum Beispiel ein Kommandozeilenwerkzeug, das ein Terminal will). Beide benutzen {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#terminal_session}} (`podman exec -it`, in einem Ordner im Home) und beide werden **dem Assistenten verweigert**: {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#person_only}} antwortet `USER_ONLY`, wenn die Eingabe kein Terminal ist oder die Variable `OSYR_CHAT_SESSION` des Chats gesetzt ist.

Die Box selbst hat nie die Kamera. Die Person kann sie **einem Programm** geben: `osyr box camera allow PROGRAM` trägt die Datei, auf die es in der Box aufgelöst wird (bei einem Interpreter wie `python3` die Skriptdatei, nie der Interpreter allein), in `camera.json` ein, eine Datei, die die Box nicht sieht; `osyr box term --camera PROGRAM` startet es dann. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} führt es in einem zweiten, kurzlebigen Container (`osyr-box-camera`) aus, auf den eigenen Dateien der Box, nur lesbar, ohne Netzwerk, mit dem Home nur lesbar außer dem Ordner, in dem es gestartet wurde (`camera_writable`), einem eigenen Laufzeitordner und nur der gewählten Kamera, als `/dev/video0`. Eines auf einmal (eine Sperre). Ein Desktop-Hinweis sagt, wann es beginnt und endet, die Leiste zeigt `● CAM`, und `camera.log` bekommt an beiden Enden eine Zeile. Ist das Programm beendet, sucht `box.py` jeden Prozess der Person, der die Kamera noch geöffnet hat (`camera.holders`, über das Gerät selbst), und sagt es in einem Hinweis, der stehen bleibt (`BOX_CAMERA_STILL_IN_USE`).

**Das Mikrofon, auf dieselbe Weise** (*neu in v0.72.0*). Der eigene Tonserver der Box kann nicht aufnehmen (`MICROPHONE = False`) und kann die Programme seiner Clients nicht unterscheiden, sodass eine Erlaubnis „für ein Programm“ innerhalb der Box nicht zu halten wäre. Deshalb gilt die Erlaubnis für ein Programm, das getrennt gestartet wird. `osyr box microphone allow PROGRAM` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_allow}}) trägt das Programm, bei einem Interpreter die Skriptdatei, in `microphone.json` ein (0600, vor der Box verborgen); `forget` nimmt es zurück, und `osyr box microphone` allein listet sie. Beide gehören nur der Person ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#microphone_refused}}: `USER_ONLY` für den Assistenten oder ohne Terminal, und der Chat verweigert den Befehl, bevor er läuft). `osyr box term --microphone PROGRAM` ruft dann {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#mic_session}} auf. Es baut einen Container von der Art des Kamera-Containers (`osyr-box-mic`: die Dateien der Box nur lesbar, kein Netzwerk, das Home nur lesbar außer dem Ordner, in dem es gestartet wurde, eines auf einmal durch eine Sperre, keine Kamera) mit einer eigenen Sicht auf den Ordner der Sitzung (`VIEW_MIC`, gemacht von `camera_view(..., mic=True)`). Das `pulse/native` dieser Sicht ist der Socket von {{file:board/osyr/rootfs-overlay/usr/lib/systemd/user/osyr-box-mic-pulse.service}}, einem zweiten Tonserver, der für den Lauf gestartet und beendet wird, wenn das Programm endet. Seine Einstellungen ({{file:board/osyr/rootfs-overlay/usr/share/pipewire/osyr-box-mic-pulse.conf}}) laden kein Modul, um das ein Client bittet, und lassen seine Clients mit dem Zugriff `osyr-box-mic` kommen; das WirePlumber-Skript `osyr-box-access.lua` gibt ihnen die echten Mikrofone (einen Aufnahmeknoten einer Soundkarte oder eines Bluetooth-Geräts) und verbirgt jeden anderen Aufnahmeknoten, auch virtuelle oder unklare. Dieser Socket ist nur in die Sicht dieses einen Containers verlinkt und nirgends sonst, sodass die Programme der Box nie einen Weg zu ihm haben. Ein Hinweis sagt, wann das Mikrofon gegeben wird und wann es zurück ist, `microphone.log` bekommt an jedem Ende eine Zeile (Programm und Zeiten, nie, was gehört wurde), und `osyr box status` sagt, wer es haben darf und ob es in Benutzung ist. Auf der Leiste wird es nicht gezeigt (`● TALK` und `● REC` sind OSYRs eigene Aufnahmen). Es hindert das Programm nicht daran, aufzunehmen, was die Lautsprecher spielen, wie es jedes Programm der Box schon kann, oder das Gehörte über den Ordner weiterzugeben, in den es schreiben darf. Ein Neubauen, `reset` oder ein Upgrade der Box wird abgelehnt, solange es läuft (`BOX_MICROPHONE_IN_USE`).

**Beides zusammen.** Ein Programm, das Kamera und Mikrofon braucht, etwa ein Videoanruf, bekommt beides mit `osyr box term --camera --microphone PROGRAM`. Bis v0.72.0 wurde das mit `USAGE` abgelehnt; jetzt ruft es {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#camera_session}} mit `with_mic=True` auf. Das Programm braucht **beide** Erlaubnisse, jede aus ihrer eigenen Liste: ohne die der Kamera lautet die Antwort `BOX_CAMERA_NOT_ALLOWED`, ohne die des Mikrofons `BOX_MICROPHONE_NOT_ALLOWED`, jeweils mit dem Befehl, der sie erlaubt. Beide Sperren müssen frei sein (`BOX_CAMERA_IN_USE`, `BOX_MICROPHONE_IN_USE`), es startet also nichts, wenn nicht beide frei sind. Es ist ein einziger Container (`osyr-box-camera`, der der Kamera), der den Kameraknoten und die Sicht auf den eigenen Tonserver des Mikrofons (`VIEW_MIC`) bekommt. Jede Erlaubnis behält ihre eigene Meldung, Protokollzeile (`camera.log`, `microphone.log`) und Spur, und wenn das Programm endet, wird der Tonserver des Mikrofons gestoppt und beide Markierungen werden entfernt. Kann die Sicht des Mikrofons nicht erstellt werden, wird der Server gestoppt und die Ablehnung protokolliert.

Ein Programm, das als Administrator der Box läuft, kann Dateien des Homes einem anderen Besitzer geben, sodass die Person sie nicht mehr öffnen kann; `osyr box repair-home` gibt sie zurück (`podman unshare chown`), nur innerhalb des Homes und nie den eigenen Speicher der Box.

Das Terminal selbst ist gegen das gesichert, was ein Programm darin von ihm verlangen kann: {{file:board/osyr/rootfs-overlay/etc/xdg/foot/foot.ini}} schaltet OSC 52 aus (die Zwischenablage lesen oder füllen) und lässt die eigenen Hinweise des Terminals nichts anzeigen.

### Dokumente umwandeln {#convert}

Die Büroprogramme von Falken ([[falken-apps]]) brauchen PDF-, Word- und Excel-Kopien. `osyr box convert` erledigt das mit LibreOffice, aber **nicht in der Box der Person**: Die Box sieht das ganze Home. Jede Umwandlung läuft in einem Wegwerf-Container aus einem Image `CONVERT_IMAGE` (einmal erzeugt, etwa 300 MB, erst nach `osyr box convert --install`). Dieser Container hat kein Netzwerk, ein schreibgeschütztes System, keine Capabilities, 2 GB Speicher, 256 Prozesse, ein Zeitlimit (`CONVERT_TIMEOUT`, 60 s), und LibreOffice läuft mit ausgeschalteten Makros (`CONVERT_PROFILE`). Er sieht nur eine **Kopie** der einen Datei und einen leeren Ergebnisordner. Das Ergebnis wird nur hinausgeschrieben, wenn es existiert und nicht über `CONVERT_MAX_OUT` (200 MB) liegt; die Eingabe darf `CONVERT_MAX_IN` (100 MB) nicht überschreiten. `convert_path` hält beide Pfade im Home und außerhalb versteckter, Anmelde- und Systemorte, und eine bestehende Datei wird nie überschrieben (`CONVERT_EXISTS`).

## Programme öffnen: `osyr app` {#app}

Der Assistent soll nicht wissen müssen, wo ein Programm liegt. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py}} behandelt zwei Quellen gleich:

- die eigenen Programme des Systems, aus den `.desktop`-Dateien in `/usr/share/applications` (`system_apps`; das Terminal `foot` wird ausgelassen, weil der Assistent in einem lebt);
- die Programme der Box, aus den `.desktop`-Dateien in der Box gelesen und in `apps.json` gespeichert ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py#refresh_apps}}).

Eine `.desktop`-Datei ist die Standard-Textdatei, die sagt, wie ein Programm gestartet wird (`Exec=`), seinen Namen und ob es versteckt ist; `parse_desktop` und `app_entry` lesen sie. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#find}} löst auf, was die Person sagt: nach Kennung, dann nach Name, dann nach Programm, dann nach enthaltenen Wörtern; passen mehrere, antwortet es `APP_SEVERAL` und fragt, welches.

| Befehl | Was er tut |
| --- | --- |
| `osyr app list` | zuerst die eingebauten Falken-Anwendungen, dann System- und Box-Programme, mit `running` |
| `osyr app run NAME [FILE...] [--desktop N]` | öffnet es auf einer eigenen Arbeitsfläche oder auf der genannten (`--desktop` ist v0.72.0). Ein Name aus zwei Wörtern ohne Anführungszeichen (`osyr app run Other browser`) wird wieder zu einem Namen zusammengesetzt (`name_in_words`) |
| `osyr app move APP DESKTOP` | verschiebt seine Fenster auf eine Arbeitsfläche (v0.72.0) |
| `osyr app where [APP]` | sagt, auf welcher Arbeitsfläche und welchem Bildschirm seine Fenster sind; ohne Namen alle Arbeitsflächen (v0.72.0) |
| `osyr app stop NAME [--force]` | schließt seine Fenster, wie es die eigene Schaltfläche des Fensters täte; `--force` beendet die Prozesse |

`run` wählt den ersten freien sway-Arbeitsbereich ab dem dritten (`FIRST_WORKSPACE`; der zweite gehört dem Browser) und geht dorthin; Super+1 kommt zum Assistenten zurück (`HOME_WORKSPACE`). Ein Box-Programm wird mit `podman exec` gestartet. Ein Programm, das innerhalb von `--wait` Sekunden (3) fehlschlägt, wird mit seinem Fehler gemeldet, und die Person kommt zum Arbeitsbereich zurück, auf dem sie war (`back_to`; vorher immer zu dem des Assistenten); eines, das nur X11 kennt und kein Display findet, bekommt `APP_NEEDS_X11` und einen Hinweis, der sagt, `osyr box upgrade` auszuführen, wenn die Box alt ist (`x11_hint`). `stop` schließt zuerst Fenster (damit das Programm noch zum Speichern fragen kann) und tötet Prozesse nur mit `--force` oder wenn es kein Fenster gab. `builtin()` listet die Falken-Anwendungen auf, damit „welche Browser hast du“ nicht „keine“ antwortet. In v0.72.0 sagt `run` außerdem, wo das Fenster wirklich ist, so wie {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#await_windows}} es aus sway liest (bis zu `WINDOW_WAIT`, 4 Sekunden; mit `--desktop` `DESKTOP_WAIT`, 15): siehe [[the-box#desktops]].

Ein Name aus mehreren Wörtern ohne Anführungszeichen ist eine Falle für den Befehlsparser, der jedes Wort nach dem ersten für eine Datei hält (am 22. Dezember 2026 antwortete `osyr app run Other browser` mit `APP_NO_SUCH_FILE`). Deshalb ruft `run` zuerst {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#name_in_words}} auf: Ist die erste „Datei“ weder eine Adresse noch eine vorhandene Datei, probiert es das erste Wort zusammen mit den folgenden, vom längsten zum kürzesten, und sind die Wörter zusammen „der Browser“, der Other browser oder genau die ID oder der Name einer Anwendung, werden sie zur Anwendung, und der Rest bleibt ihre Dateien. Fehlt wirklich eine Datei, sagt der Hinweis das jetzt und erklärt, wie man den Namen eines Programms angibt (seine ID aus `osyr app list` oder in Anführungszeichen).

## Wo die Fenster sind und wie man sie verschiebt {#desktops}

In v0.72.0. Eine **Arbeitsfläche** ist hier einer der Arbeitsbereiche von sway (Super+1 bis Super+5; jede Arbeitsfläche liegt auf einem Bildschirm, benannt wie `osyr screen list` ihn nennt: `laptop`, `monitor`, `monitor 2`). Sie ist **sichtbar**, wenn es die ist, die ein Bildschirm zeigt. [[glossary#desk]] ist die Nummer, die die Person nennt. Der Anlass für diesen Code ist ein echter Fehler (22. Dez. 2026): Eine Person bat um den Browser „auf Arbeitsfläche 2“, das Ergebnis sagte nichts über Arbeitsflächen, und das Modell antwortete, er sei dort, zu Unrecht und nach der Korrektur noch zweimal. Seitdem sagt jedes Ergebnis, das ein Programm öffnet, wo dessen Fenster ist, aus sway gelesen, nie angenommen.

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py}} leistet die Arbeit für die Befehle des Chats, die Falken-Anwendungen und die Browser-Werkzeuge:

- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#look}} liest den Baum, die Arbeitsbereiche und die Ausgänge von sway einmal in eine `View`; gelesen werden nur Container-ID, pid, app id, Arbeitsfläche und Bildschirm eines Fensters, nie sein Titel. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#View.where}} liefert `{"desktop", "screen", "desktop_shown"}` (ein Fenster im Scratchpad von sway liegt auf keiner Arbeitsfläche) und {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#where_pid}} den Ort eines Prozesses (von mehreren Fenstern das zuletzt angesehene, nach sways Fokusreihenfolge, nie einfach das erste im Baum).
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#target}} macht aus dem Gesagten eine Arbeitsfläche: eine Nummer von 1 bis `MAX_NUMBER` (5; eine noch nicht vorhandene wird angelegt, da die Tasten bei 5 enden), Nummer oder Name einer vorhandenen Arbeitsfläche oder der Name eines Bildschirms (die Arbeitsfläche, die er zeigt). Alles andere ist `APP_NO_DESKTOP`; ein ausgeschalteter Bildschirm sagt das.
- {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/desks.py#move}} schickt die Container auf die Arbeitsfläche und liest sway dann erneut, bis alle dort sind, höchstens `VERIFY_WAIT` (1,5 s). Sways „Erfolg“ wird nie geglaubt (auf dem Radeon-Laptop des Projekts meldete es ihn für Verschiebungen, die nicht stattfanden): das Ergebnis ist `APP_MOVE_FAILED`, mit dem Ort, an dem die Fenster wirklich sind.

`osyr app move` und `osyr app where` ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#move}}, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#where}}) nehmen, was die Person genannt hat: eine Anwendung, `chat`, `front` (das vordere Fenster) oder `browser`. Die Wörter „auf Arbeitsfläche Nummer“ vor der Zahl gehören in den sieben Sprachen nicht zum Namen (`split_move`). Die Ergebnisse tragen den Ort als Datenfelder (`desktop`, `screen`, `desktop_shown` und `windows`, wenn die Fenster auf mehreren Arbeitsflächen sind); `osyr app list` fügt einem offenen Programm `desktops` und `screens` hinzu, und die Ergebnisse der Browser-Werkzeuge tragen sie ebenfalls ([[falken-apps#browser]]). Nichts wird gemerkt: Ein verschobenes Programm bleibt für die Sitzung dort und öffnet sich beim nächsten Start wieder auf einer eigenen Arbeitsfläche. Die Fehler:

| Code | Wann |
| --- | --- |
| `APP_NO_SESSION` | kein sway, das man fragen könnte |
| `APP_NO_DESKTOP` | keine Arbeitsfläche (oder ein ausgeschalteter Bildschirm) |
| `APP_NOT_RUNNING` | das Programm hat kein Fenster |
| `APP_MOVE_FAILED` | sway hat die Fenster nicht dorthin gebracht; das Ergebnis sagt, wo sie sind |
| `APP_WINDOW_GONE` | das Fenster schloss sich während des Verschiebens |
| `APP_FRONT_GONE`, `APP_FRONT_NONE` | das vordere Fenster ist weg, oder es gibt außer dem Chat keines |
| `APP_OWN_WINDOW` | ein privates OSYR-Fenster (der Tresor, eine Frage): wird nie verschoben |
| `APP_DESKTOP_FIXED` | der Browser von OSYR sollte Arbeitsfläche 2 verlassen, wo seine Tab-Leiste lebt |

Drei Entscheidungen in `app.py` sind gut zu kennen:

- **Was „der Browser“ bedeutet.** Sobald Firefox installiert ist, ist es der Andere Browser ([[the-box#other-browser-main]]). Ohne ihn lesen `said_browser` und `browser_meant` sways Fokusreihenfolge und antworten `own` (OSYRs Browser, der Standard) oder `other`; `run`, `move` und `where` benutzen diese eine Bedeutung. OSYRs eigener Browser wird mit seinem eigenen Werkzeug geöffnet, deshalb ergibt `osyr app run browser` auf ihn `APP_BUILT_IN`, außer er hat ein Fenster.
- **Das eingefrorene vordere Fenster.** `front` und `this window` bedeuten das Fenster, das beim Beginn der Anfrage eingefroren wurde, nicht den Live-Fokus, der inzwischen das Fenster des Chats selbst sein kann. Der Chat gibt jedem `osyr app`-Befehl dieses Fenster in der Umgebungsvariablen `OSYR_FRONT_WINDOW` mit (`FRONT_ENV`; [[voice-anywhere#front-env]]), und `front_window` liest es mit `still_there` erneut: dasselbe Fenster oder `APP_FRONT_GONE`. Siehe [[glossary#front-window-freeze]].
- **Ein neues Fenster, kein altes.** `run` merkt sich die Fenster des Programms vor dem Start, damit nur ein neues Fenster das ist, das es geöffnet hat. Ein Programm, das noch kein Fenster hat, antwortet `window_seen: false` und mit dem Hinweis „nicht noch einmal öffnen“ (`not_seen`), nie mit einem erratenen Ort. [[glossary#place]] ist der Name dieser Felder.

## In ein Programm tippen: `osyr app type` und `key` {#drive}

{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py}} lässt den Assistenten in einem offenen Programm Tasten drücken. Es benutzt `wtype`, die virtuelle Tastatur von Wayland. Es hat **keine Maus und keinen Blick auf das Fenster**; der Kopf sagt das.

Jeder Aufruf geht durch {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/drive.py#act}}:

1. `target` findet das Fenster und **lehnt ab** (`TYPE_REFUSED`): ein Terminal (das Tippen dort würde die Prüfungen der Shell überspringen, [[guards]]), ein Falken-Fenster und das schwebende Eingabefenster (`osyr-ask`; dort antwortet die Person), ein Browser-Fenster (stattdessen werden die Browser-Werkzeuge benutzt), ein Fenster, solange das eigene Fenster des Passwort-Tresors offen ist, und ein Fenster, dessen Titel wie ein Passwort oder eine Anmeldung aussieht (`SECRET`; nur der Titel ist bekannt). Der Titel eines Browsers wird dem Assistenten nie genannt (`told_title`): Eine Seite setzt ihn.
2. Es **fragt die Person** und zeigt, was getippt wird und wohin. In einem Terminal fragt es ja/nein; für den Assistenten gibt es `CONFIRM_REQUIRED` mit einem Token (einem Hash aus Anwendung und Text) zurück, das ein zweiter Aufruf als `--confirm` übergibt.
3. Es fokussiert das Fenster und prüft, dass sway ihm wirklich den Fokus gegeben hat; hat ein anderes Fenster ihn genommen, wird nichts getippt.
4. Es führt `wtype` aus, wartet `LOOK_SECONDS` (1 s), damit die Person das Ergebnis sieht, und gibt den Fokus zurück.
5. Es liest den Titel erneut und meldet einen Dialog, den die Tasten geöffnet haben (`opened`).

Die Grenzen kommen aus der Datei: höchstens `MAX_TEXT` (4.000) Zeichen pro Aufruf, keine Steuerzeichen außer Zeilenumbruch und Tabulator, Tasten nur aus der erlaubten Menge (`parse_keys`): Buchstaben, Ziffern, F1 bis F12 und die benannten Tasten, mit Strg, Alt oder Umschalt, nie Super und nie Strg+Alt zusammen (die wirken auf die Sitzung).

:::note
Der Hinweis der Antwort sagt, Tippen sei **nicht** Speichern: Speichern ist ein weiterer Tastendruck. Der Assistent kann das Fenster nicht sehen, also wird ihm gesagt, die Person zu fragen, was auf dem Bildschirm ist. Wie der Assistent diese Werkzeuge benutzt, steht in [[assistant]].
:::

## Der andere Browser: ein Programm, das OSYR herunterlädt, aber nicht baut {#other-browser}

Manche Seiten funktionieren im Falken-Browser nicht (cog, [[falken-apps]]). Für sie bietet OSYR einen **anderen Browser**:
Mozillas eigenes Firefox ESR, unverändert. Es ist das eine Programm außerhalb der Box, das OSYR nicht baut, und hat
deshalb einen eigenen Weg. Seine Sicherheitsversionen erscheinen alle zwei Wochen, schneller als Images, deshalb ist er
**nicht im Image**: Das Image trägt nur seine Bibliotheken, Mozillas Release-Schlüssel
({{dir:board/osyr/rootfs-overlay/usr/share/osyr/firefox}}, mit einer Versionsuntergrenze), seine Einstellungen
({{file:board/osyr/rootfs-overlay/etc/firefox/policies/policies.json}}), den Installer und den Starter. Die Namen, die
eine Person liest, sagen „Other browser“, nie das Zeichen des Herstellers.

Die Einstellungen sind die Unternehmensrichtlinien (Policies) von Firefox, neben jede installierte Version kopiert. Sie schalten Updates durch den
Browser selbst, Telemetrie, Studien, Konten und die eigene Passwortverwaltung des Browsers ab und, seit dem 21. Dez. 2026 (Entscheidung des
Besitzers), schalten sie die Entwicklerwerkzeuge aus (`DisableDeveloperTools`) und installieren zwei Erweiterungen (`ExtensionSettings`). Den Werbeblocker uBlock Origin holt Firefox selbst aus Mozillas eigenem Store über https, wenn der Browser zum ersten Mal geöffnet wird, und Firefox prüft Mozillas Signatur. OSYRs eigene Erweiterung, die den Assistenten im Browser arbeiten lässt ([[falken-apps#firefox]]), wird zwangsweise aus einer Datei des Images installiert, `/usr/share/osyr/firefox/falken-browser.xpi`; Mozilla signiert sie nicht, deshalb setzt die Richtlinie auch `xpinstall.signatures.required` auf false (gesperrt; das wirkt nur in der ESR-Version). Weitere Erweiterungen kann die Person hinzufügen, aber nur aus Mozillas Store (`install_sources`). `tests/otherbrowser_cases.py` verlangt genau das: diese beiden sind die einzigen installierten Erweiterungen, und die Entwicklerwerkzeuge sind aus. Die Richtlinie sperrt außerdem die Einstellung `datareporting.policy.dataSubmissionPolicyBypassNotification` auf wahr, damit das Willkommensfenster des ersten Starts (Nutzungsbedingungen und Datenschutzhinweis des Herstellers) nicht erscheint: Solange es offen ist, lässt sich kein Tab wechseln, auch nicht durch den Assistenten. Die Bedingungen gelten weiter für das Programm; die Telemetrie bleibt aus.

**Der Installer**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py}}, läuft nur innerhalb von
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update@.service}}, als sein eigenes Konto
`osyr-firefox`, das allein `/home/.osyr/firefox` beschreiben darf (eine Kopie für jede Person und beide System-Slots).
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#run}} macht eine Prüfung:

1. Es fragt Mozilla nach der aktuellen ESR-Nummer und lehnt eine ab, die älter ist als die installierte oder als die Untergrenze.
2. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#verify_signature}} prüft die Hash-Liste des
   Releases mit `gpg` gegen den festgesteckten Hauptschlüssel (`PINNED`); die Schlüsseldatei des Releases darf einen
   neuen Signier-Unterschlüssel mitbringen, nie einen anderen Schlüssel.
3. Das SHA-512 des Downloads muss zu dieser Liste passen, bevor irgendetwas geöffnet wird.
4. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#unpack}} nimmt nur einfache Dateien und Ordner
   unter `firefox/` (keine Links, Geräte, `..` oder setuid-Bits) in einen frischen Ordner.
5. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#set_link}} schaltet den Link `current` mit einem
   einzigen Umbenennen um und behält die Version davor als `previous`, für
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#rollback}}.

Nichts wird heruntergeladen, bis eine Person ihn zum ersten Mal öffnet; danach prüft
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-firefox-update.timer}} täglich. Jeder Lauf schreibt
`state.json`, das der Starter, `osyr sys status` und der Problembericht lesen. Es behält die Zeit, zu der Mozilla jede installierte Version signiert hat: eine, die vor mehr als `STALE_DAYS` (56) Tagen signiert wurde, gilt als veraltet, auch wenn jede Prüfung sie für die neueste hält, denn ein Netz, das an Mozillas Stelle antwortet, könnte sie sonst einfrieren.

**Ohne Netz.** Der Timer holt seinen Lauf nach, sobald der Rechner startet oder aufwacht, oft bevor Namen aufgelöst werden können. Eine Prüfung, die nur daran scheitert (`network_down`: Namen, Route, Zeitüberschreitung, abgelehnte oder abgebrochene Verbindung; nie ein Zertifikat, eine Signatur oder ein Hash), wird vom selben Lauf wiederholt ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/firefox_update.py#run}}): der des Timers nach 20, 40, 80, 160 und 300 Sekunden, der einer Person einmal nach 5. Bis zum letzten Versuch wird kein Fehlschlag festgehalten. Dann wird der Fehler festgehalten und von `status` und `osyr sys status` gezeigt, aber die Benachrichtigung auf dem Bildschirm bleibt still, solange die letzte gelungene Prüfung weniger als `QUIET_HOURS` (48) Stunden alt ist und weniger als `QUIET_RUNS` (3) tägliche Läufe hintereinander ohne Netz endeten, außer es gab seitdem einen anderen Fehler oder der Browser ist zugleich veraltet oder alt. Nur diese Netz-Benachrichtigung wird geschlossen, sobald eine spätere Prüfung gelingt ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#watch_notice}}); jede andere bleibt, bis die Person sie wegklickt.

**Der Starter**, {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py}} (Super+Umschalt+B oder
`osyr app run "Other browser"`, weil er eine `.desktop`-Datei mitbringt), startet ihn in
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#launch}}: Fehlt er, bittet er den Installer über
eine einzige sudo-Regel und wartet; er prüft, dass jede installierte Datei `osyr-firefox` gehört
({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#installed}}); er säubert die Umgebung, nutzt ein
Profil unter `~/.local/share/falken/`, das die Dateiwerkzeuge nie sehen ([[guards]]), und setzt das Fenster anhand
seiner pid auf Arbeitsbereich 2, den des Browsers (`place`;
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#browser_desktop}} gibt eine freie Arbeitsfläche ab 3, solange ein Fenster des Falken-Browsers auf 2 liegt). Vom Assistenten gestartet, öffnet er sich leer:
{{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#check_address}} lehnt dann eine Adresse ab. Er weigert sich auch zu starten, solange einer der Ordner, in denen der Browser Programme zum Ausführen fände, etwas enthält ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#foreign_files}}): der andere Browser bringt keine mit. Der Assistent hat darin keine Werkzeuge, außer die Person schaltet eine Einstellung ein ([[falken-apps#firefox]]). `osyr update other-browser status|now|rollback` zeigt und steuert denselben Zustand.

**Ein einziger Platzierer für sein Fenster.** Neu in v0.72.0. Bei `osyr app run "Other browser" --desktop N` übergibt `app.py` die Arbeitsfläche in `OSYR_OTHER_BROWSER_DESKTOP` (`DESKTOP_ENV`), und der Starter ist der **einzige Platzierer** seines Fensters ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#asked_desktop}} liest sie; `place` verschiebt das Fenster und liest sway dann erneut, um zu vermerken, wo es ist). `run` wartet auf den Starter (`LAUNCHER_WAIT`, 25 s) und prüft nur, wo das Fenster ist: Es wird nie ein zweites Mal verschoben. Ohne `--desktop` wählt der Starter die Arbeitsfläche selbst (2 oder eine freie), und `run` wählt nicht auch noch eine (das ließ ihn einmal eine überspringen: Das Ergebnis sagte 3, das Fenster war auf 4). Eine bereits laufende Kopie wird nur nach vorn geholt (und bekommt die Adresse, falls es eine gibt: [[the-box#other-browser-main]]), und das Ergebnis von `osyr app run` sagt `already_open`. `run` gibt dem gestarteten Programm eine Umgebung ohne `OSYR_FRONT_WINDOW` und (außer für diesen Starter) ohne `OSYR_OTHER_BROWSER_DESKTOP`. Ist der Starter nach dieser Wartezeit nicht beendet und wurde ein Desktop verlangt, wird kein Ort gelesen, weil er das Fenster noch verschieben kann: die Antwort ist die „nicht gesehen“ (`window_seen` falsch, der Hinweis nennt `osyr app where`), nie `APP_MOVE_FAILED`. `place` verschiebt alle Fenster des Starter-Prozesses, nicht nur das erste; bringt der Browser die Fenster vom letzten Mal zurück, wartet es auch auf die späteren ([[the-box#other-browser-quit]]).

**Die Erinnerung des Tresors** (neu in v0.72.0). Der Passwort-Tresor füllt Firefox nur, solange die Nutzung von Firefox durch den Assistenten eingeschaltet ist, ohne zweiten Schalter; deshalb erinnert OSYR **nur ein einziges Mal, für immer**. Nachdem das Fenster platziert ist, ruft `launch` {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#remind_at_launch}} auf: Gibt es einen Tresor und ist der Schalter aus, zeigt {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#show_vault_reminder}} `VAULT_REMINDER` als Desktop-Hinweis (keine Frage), mit dem Befehl, der den Schalter einschaltet. Zuvor schreibt es die Marke `vault-firefox-reminded` in den Zustandsordner der Person; lässt sie sich nicht schreiben (voller oder schreibgeschützter Datenträger), schreibt es stattdessen ein Merkzeichen in `$XDG_RUNTIME_DIR`, sodass es einmal pro Sitzung kommt, und ohne beides wird nichts gezeigt (`reminded` liest beide). {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#vault_made}} tut dasselbe, wenn ein Tresor angelegt oder importiert wird, während der andere Browser installiert ist ([[everyday-tools#passwords]]), und `osyr passwords status` wiederholt die Zeile jedes Mal, solange der Schalter aus ist. Es prüft zuerst den Schalter und dann billig, ob eine Version bereitliegt (`looks_installed`; die vollständige Prüfung jeder Datei, `installed`, war für einen Status zu langsam). Siehe [[glossary#vault-reminder]].

**Die Namen.** Nichts in OSYR sagt in den eigenen Beschriftungen „Firefox“, aber Menschen und Modelle sagen es. {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/app.py#said_other_browser}} erkennt Firefox, Mozilla, Mozilla Firefox und Firefox ESR in jeder Schreibweise (und „other browser“ in den sieben Sprachen; ein Wort mehr, etwa „firefox beta“, wird nicht erkannt), und `find` wählt dann den anderen Browser, außer es gibt eine Anwendung mit genau dieser Id. `osyr app list` zeigt seine Zeile als „Firefox“ mit seinem Zustand: installiert, noch nicht heruntergeladen, wird gerade heruntergeladen oder nicht sicher zu öffnen (`other_browser_state`, das nichts verändert). Antwortet der Starter mit dem Code 75 (`INSTALLING`, er wird gerade geholt), sagt `osyr app run` das und es ist kein Fehler. `osyr box install firefox` funktioniert weiter, aber sein Hinweis sagt, dass OSYR Firefox schon als anderen Browser hat ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/box.py}}). Der Cache des anderen Browsers liegt neben seinem Profil (`cache_dir`; der Starter setzt `XDG_CACHE_HOME`), nicht in `~/.cache/mozilla`, wo ihn v0.69.0 ließ. `own_processes` liest `/proc` nur einmal für die ganze Anwendungsliste, die bei geöffnetem Browser langsam war.

### Firefox ist „der Browser“, sobald er installiert ist {#other-browser-main}

*Neu in v0.76.0.* {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#the_browser}} ist die eine Entscheidung darüber, welcher Browser „der Browser“ ist: Firefox, wenn
eine Version davon da ist, sonst der Falken-Browser (cog). Sie prüft nur oberflächlich; der Starter prüft weiterhin jede
Datei, bevor er etwas startet. Ist Firefox installiert, gehen „öffne den Browser“, Super+O, Super+T, ein im Terminal
gewählter Link, `osyr browser open` und die Weblinks anderer Programme an ihn und starten ihn, falls er geschlossen ist
([[falken-apps#routing]]). Was in einem Fenster des Falken-Browsers oder in seiner Tab-Leiste getippt wird, bleibt dort.

- **Links anderer Programme.** {{file:board/osyr/rootfs-overlay/etc/xdg/mimeapps.list}} nennt
  {{file:board/osyr/rootfs-overlay/usr/share/applications/osyr-link.desktop}} als Programm für `http`- und `https`-Links; es führt
  `osyr-other-browser --link ADRESSE` aus. Ist Firefox nicht installiert, tut es nichts: Ein Link startet nie einen
  Download.
- **`--open ADRESSE`** ist der Weg, auf dem die eigenen Anfragen der Person von der Seite der Browserwerkzeuge ankommen.
  Kann diese Kopie nicht benutzt werden (wird installiert, halb installiert, schließt gleich nach dem Start oder wird als
  unsicher abgelehnt), sagt der Starter warum und endet mit `UNUSABLE` (5), und der Aufrufer öffnet stattdessen den
  Falken-Browser; bei `--link` öffnet der Starter den Tab dort selbst (`open_in_falken`).
- **Eine bereits laufende Kopie** wird nach vorn geholt und bekommt die Adresse als neuen Tab über die Erweiterung von
  OSYR, weil Firefox mit `--no-remote` gestartet wird ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#hand_over}}; sie wartet bis zu `HAND_WAIT`, 8 Sekunden, auf den
  Host der Erweiterung). Das funktioniert, ob die Person dem Assistenten die Nutzung von Firefox erlaubt oder nicht
  ([[falken-apps#person-open]]). Schlägt es fehl, bittet eine Mitteilung, die Adresse in seinem Fenster einzutippen; die
  Adresse wird nie in die Zwischenablage gelegt. `--open` endet dann mit `NOT_HANDED` (4).
- **Nur ein Starter zur selben Zeit** sucht nach einer laufenden Kopie und startet eine ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#start_lock}}, eine
  Sperrdatei im Laufzeitordner der Sitzung), sonst würden zwei Links gleichzeitig zwei Kopien auf einem Profil starten.
- **Adressen.** Der Starter macht die Adresse zuerst zu reinem ASCII ({{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#ascii_url}}). Der Hostname darf einen Unterstrich
  enthalten (Namen in einem Heimnetz), und ein `@` wird nur vor dem Ende des Hosts abgelehnt, nicht später im Pfad oder in
  der Abfrage.
- **Der stille Modus** (die Person hat aus einem anderen Fenster gesprochen) setzt `OSYR_OTHER_BROWSER_STAY`: Firefox wird
  gestartet oder bekommt die Adresse, ohne die Person zu versetzen.

### Ordentlich schließen, damit die Fenster zurückkommen {#other-browser-quit}

*Neu in v0.75.0.* Firefox hat eine eigene Einstellung, „Vorherige Fenster und Tabs öffnen“. Sie funktionierte nicht, wenn die Person
sich abmeldete oder den Computer ausschaltete: Jedes Programm bekam im selben Moment SIGTERM (das Signal, das ein Programm bittet,
sich zu beenden), und Firefox ESR 153 stirbt daran sofort, ohne seine offenen Fenster aufzuschreiben. Werden seine Fenster eines nach
dem anderen geschlossen, beendet er sich selbst und speichert sie alle. OSYR schließt seine Fenster deshalb, bevor die Sitzung endet,
in {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#quit_in_order}}:

1. es findet die laufende Kopie der Person selbst (`_ours`: ihr Prozess, dieses Profil, die Programmdatei des Installers). Gibt es
   keine, kehrt es sofort zurück;
2. es liest, ob die Person gewählt hat, die letzten Fenster wieder zu öffnen (`reopens` liest die `prefs.js` des Profils und schreibt
   sie nie), und behält dann im Speicher die letzte eigene Speicherung des Browsers davon (`recovery.jsonlz4`);
3. es bittet sway, jedes Fenster dieses Prozesses zu schließen, und wartet, solange sie sich weiter schließen (ist sway schon weg,
   beendet sich Firefox von selbst, und SIGTERM kommt erst nach 5 Sekunden, `NO_SCREEN`);
4. schließt sich 3 Sekunden lang kein Fenster (`STUCK`), meist weil eine Seite fragt „Seite verlassen?“, sendet es SIGTERM, und
   {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#put_back}} legt die Speicherung aus Schritt 2 wieder an die Stelle einer
   späteren, die nur die übrigen Fenster enthält. Was nach jener Speicherung geändert wurde, fehlt. Bei einer Person, die ihre Fenster
   **nicht** wieder öffnet, bittet es vor SIGTERM ein zweites Mal, weil Firefox nach einem unsauberen Ende Fenster zurückbrächte,
   die sie nicht sehen wollte;
5. es wartet insgesamt höchstens 15 Sekunden (`QUIT_WAIT`) und sendet nie SIGKILL. Das Protokoll bekommt eine Zeile, nur mit Codes
   und Anzahlen.

Drei Momente rufen es auf:

| Wann | Wer es aufruft |
| --- | --- |
| „Log out“ (Abmelden) | `osyr-logout`, bevor sway endet ([[login-and-session#logout]]) |
| der Desktop endete auf andere Weise | `osyr-session`, bevor es sich beendet |
| der Computer wird ausgeschaltet oder neu gestartet, wie auch immer verlangt | die Unit {{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-other-browser-quit@.service}} |

Die Unit läuft als die Person, nicht als root, und tut ihre Arbeit, wenn sie **gestoppt** wird
(`ExecStop=osyr-other-browser --quit`, `TimeoutStopSec=20`). Der Benutzer-Manager jeder angemeldeten Person bringt eine mit
({{file:board/osyr/rootfs-overlay/etc/systemd/system/user@.service.d/osyr-other-browser.conf}}). Der Rest ist nur eine Reihenfolge. systemd stoppt Dinge in der
umgekehrten Reihenfolge, in der es sie startet, deshalb startet die Unit nach
{{file:board/osyr/rootfs-overlay/etc/systemd/system/osyr-session-end.target}}, und jede Anmeldesitzung
({{file:board/osyr/rootfs-overlay/etc/systemd/system/session-.scope.d/osyr-session-end.conf}}) und jede Textkonsole kommt vor diesem
Target. Beim Ausschalten wird Firefox zuerst geschlossen, solange sway noch läuft, und die Sitzungen werden danach gestoppt.

**Die Fenster wieder einsammeln.** Beim nächsten Start öffnet Firefox jedes Fenster auf dem Desktop, den die Person in diesem Moment
ansieht. `launch` fragt {{file:board/osyr/rootfs-overlay/usr/lib/osyr/osyr/other_browser.py#restores}}, bevor es den Browser startet: Kommen Fenster
zurück, wegen der Einstellung oder weil das letzte Ende unsauber war? Falls ja, macht `place` nach dem ersten Fenster weiter, bis 4
Sekunden lang keines mehr kam (`SETTLE`), insgesamt höchstens 20 Sekunden, und verschiebt jedes, einmal, auf den Desktop des Browsers.
Ein Fenster, das die Person dann woandershin bringt, bleibt dort.

OSYR schaltet die Einstellung nie ein: Das ist die Wahl der Person, und keine Richtlinie des Images rührt sie an. Die anderen Fenster
des Desktops, die von OSYR selbst, haben ihren eigenen Weg zurückzukommen ([[desktop#restore]]). Seit v0.76.0 startet `osyr ui restore` bei der Anmeldung auch Firefox, wenn er offen war; ein von der Wiederherstellung gestarteter Starter (`OSYR_OTHER_BROWSER_RESTORE`) ohne Adresse zeigt keinen Hinweis und lädt nichts herunter.

## Was das nicht tut {#limits}

- Die Box ist eine Bequemlichkeit, keine vollständige Sicherheitsmauer: Ein Programm darin läuft als die Person und kann ihre Dokumente ändern. Es erreicht weder den Bus der Sitzung noch swayss Steuer-Socket noch den Sound-Server der Sitzung, aber es kann ein Fenster öffnen, das wie OSYRs eigenes aussieht (sway zeichnet darauf keine Markierung), und X11-Programme der Box sind nicht voneinander getrennt.
- Git, außerhalb der Box in einem Ordner ausgeführt, den ein Programm der Box beschreiben konnte, führt aus, was dieses Programm in `.git/config` oder in die Hooks gelegt hat; `docs/SECURITY.md`, Abschnitt 4, hat die vollständige Liste, was die Box kann und was nicht.
- `osyr app type` kann nur über seinen Titel wissen, ob ein Fenster nach einem Geheimnis fragt.
- Programme in der Box werden nicht von OSYRs Update aktualisiert ([[updates]]); `osyr box update` tut es, und nur auf Anfrage.
- Schloss sich ein Fenster des anderen Browsers nicht rechtzeitig, kommen seine Fenster so zurück, wie sie bei der letzten Speicherung des Browsers waren,
  nicht wie in der letzten Sekunde; und beendet er sich nicht innerhalb der 15 Sekunden, wartet OSYR nicht länger.
- Der Assistent liest oder steuert den anderen Browser nicht, außer die Person schaltet das ein; seine Vertrauenskette steht in `docs/SECURITY.md`, Schicht 17.
